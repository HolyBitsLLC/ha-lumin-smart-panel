"""Sensor platform for Lumin Smart Panel.

Provides three sensor types per circuit:
  - Live Power (W): Real-time wattage from WebSocket stream.
  - Energy (kWh): Accumulated energy via trapezoidal integration of power.
  - Peak Power (W): Historical max power from REST API.

Plus panel-level aggregate sensors:
  - Total Power (W): Whole-panel power, using the same precedence Lumin's own
    portal uses (the main circuit plus its paired leg when one exists,
    otherwise each logical circuit counted once).
  - Total Energy (kWh): Accumulated from that same whole-panel power.

A two-pole load is reported by the panel as one leg per circuit and reunited via
the `pair` object in the panel's circuit metadata. Pairing is read from the
panel, never configured here, so pairs created in the Lumin app need no
duplicate setup in Home Assistant. The `multiplier` field is a sign for the
"Everything Else" aggregate, not a scale factor for an individual circuit.

The Energy sensors use state_class TOTAL_INCREASING so they appear in
Home Assistant's Energy dashboard for grid consumption and per-device tracking.

Both integrators only accumulate while the panel is actually delivering
readings, and they forget their baseline across a gap. A quiet WebSocket is
therefore a gap in the statistics, never a frozen wattage counted as load.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import LuminDataCoordinator
from .off_grid import (
    battery_label,
    battery_summary,
    build_mode_summary,
    is_demo_mode,
    mode_name,
    panel_attributes,
)

_LOGGER = logging.getLogger(__name__)

# Longest interval the energy integrators will average over, in seconds.
#
# dt is otherwise unbounded: when callbacks stop for a while (a stalled
# WebSocket, a busy event loop, a suspended host) the next update would
# integrate the entire gap at one power value. A gap longer than this is not a
# valid interval — it is unknown load — so it is skipped entirely and the
# baseline is reset instead of averaged across.
MAX_INTEGRATION_INTERVAL_SECONDS = 120


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Lumin sensors."""
    coordinator: LuminDataCoordinator = entry.runtime_data
    entities: list[SensorEntity] = []

    for guid, panel in coordinator.client.panels.items():
        circuits = coordinator.get_circuits(guid)

        for circuit in circuits:
            if coordinator.is_pair_leg(circuit["id"]):
                # The second leg of a paired load. Its reading is folded into
                # the primary circuit's entities, so creating its own would
                # show the same physical load twice and let the Energy
                # dashboard double-count it.
                continue

            # Live power sensor for every circuit (fed by WebSocket)
            entities.append(
                LuminCircuitPowerSensor(coordinator, panel, circuit)
            )

            # Energy sensor — integrates power to kWh (for Energy dashboard)
            entities.append(
                LuminCircuitEnergySensor(coordinator, panel, circuit)
            )

            # Max-power sensor for circuits that have monitoring
            if circuit.get("max_power", 0) > 0 or circuit.get("spm_monitor"):
                entities.append(
                    LuminCircuitMaxPowerSensor(coordinator, panel, circuit)
                )

        # Panel-level aggregate sensors
        entities.append(LuminPanelTotalPowerSensor(coordinator, panel))
        entities.append(LuminPanelTotalEnergySensor(coordinator, panel))

        # Off-grid manager / Smart Power Mode status and settings summary
        for mode in coordinator.get_modes(guid):
            if mode.get("id") is None or is_demo_mode(mode):
                continue
            entities.append(LuminModeStatusSensor(coordinator, panel, mode))

        # Battery/storage state of charge reported by Lumin storage integrations
        for storage in coordinator.get_batteries(guid):
            if storage.get("uuid") is None:
                continue
            entities.append(LuminBatterySocSensor(coordinator, panel, storage))

    async_add_entities(entities)


class LuminCircuitPowerSensor(
    CoordinatorEntity[LuminDataCoordinator], SensorEntity
):
    """Real-time power draw for a circuit, updated via WebSocket."""

    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_has_entity_name = True
    _attr_icon = "mdi:flash"
    _attr_suggested_display_precision = 1

    def __init__(
        self,
        coordinator: LuminDataCoordinator,
        panel: Any,
        circuit: dict[str, Any],
    ) -> None:
        super().__init__(coordinator)
        self._panel = panel
        self._circuit_id: int = circuit["id"]
        self._circuit_num: int = circuit.get("num", 0)
        circuit_name = circuit.get("name", f"Circuit {self._circuit_num}")
        self._attr_unique_id = f"lumin_{panel.guid}_{self._circuit_id}_power"
        self._attr_name = f"{circuit_name} Power"
        # Hidden circuits are panel-internal (an auxiliary CT, an unused line).
        # They are registered but disabled by default: the entity exists if a
        # user enables it, nothing is deleted from the registry, and they stay
        # out of the Energy dashboard's "individual devices" list. Skipping
        # creation instead would orphan an already-registered entity and could
        # never create one if the circuit is later unhidden without a reload.
        self._attr_entity_registry_enabled_default = not circuit.get("hidden", False)
        self._attr_native_value = coordinator.get_circuit_power(
            panel.guid, self._circuit_id
        )

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._panel.guid)},
            name=self._panel.name,
            manufacturer="Lumin",
            model="Smart Panel",
            sw_version=self._panel.firmware_version,
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        power = self.coordinator.get_circuit_power(
            self._panel.guid, self._circuit_id
        )
        # None when the reading has gone stale (see
        # `POWER_READING_STALE_SECONDS`). Writing it through turns the entity
        # into `unknown` instead of leaving the last value frozen on screen.
        self._attr_native_value = None if power is None else round(power, 1)
        circuit = self.coordinator.get_circuit(self._panel.guid, self._circuit_id)
        if circuit:
            circuit_name = circuit.get("name", f"Circuit {self._circuit_num}")
            self._attr_name = f"{circuit_name} Power"
        self.async_write_ha_state()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        circuit = (
            self.coordinator.get_circuit(self._panel.guid, self._circuit_id) or {}
        )
        return {
            "lumin_kind": "circuit_power",
            **panel_attributes(self._panel),
            "circuit_id": self._circuit_id,
            "circuit_num": circuit.get("num", self._circuit_num),
            "circuit_name": circuit.get(
                "name", f"Circuit {self._circuit_num}"
            ),
            "power_on": circuit.get("power_on", False),
            "active": circuit.get("active", False),
            "main": circuit.get("main", False),
            "paired": bool(circuit.get("pair")),
            "spm_control_pref": circuit.get("spm_control_pref", ""),
        }

    @property
    def available(self) -> bool:
        # A circuit paired from the Lumin app while Home Assistant is running
        # becomes a leg without a reload; it must stop reporting its half.
        if self.coordinator.is_pair_leg(self._circuit_id):
            return False
        return self.coordinator.is_panel_available(self._panel.guid)


class LuminCircuitMaxPowerSensor(
    CoordinatorEntity[LuminDataCoordinator], SensorEntity
):
    """Peak (historical max) power sensor for an individual circuit.

    This is the highest wattage the Lumin panel has ever observed on this
    circuit.  It updates when a new peak is recorded, which is useful for
    sizing and capacity planning.
    """

    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_has_entity_name = True
    _attr_icon = "mdi:flash-triangle"

    def __init__(
        self,
        coordinator: LuminDataCoordinator,
        panel: Any,
        circuit: dict[str, Any],
    ) -> None:
        super().__init__(coordinator)
        self._panel = panel
        self._circuit_id: int = circuit["id"]
        self._circuit_num: int = circuit.get("num", 0)
        circuit_name = circuit.get("name", f"Circuit {self._circuit_num}")
        self._attr_unique_id = f"lumin_{panel.guid}_{self._circuit_id}_max_power"
        self._attr_name = f"{circuit_name} Peak Power"
        self._attr_native_value = circuit.get("max_power", 0)

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._panel.guid)},
            name=self._panel.name,
            manufacturer="Lumin",
            model="Smart Panel",
            sw_version=self._panel.firmware_version,
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        circuit = self.coordinator.get_circuit(self._panel.guid, self._circuit_id)
        if circuit:
            self._attr_native_value = circuit.get("max_power", 0)
            circuit_name = circuit.get("name", f"Circuit {self._circuit_num}")
            self._attr_name = f"{circuit_name} Peak Power"
        self.async_write_ha_state()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        circuit = (
            self.coordinator.get_circuit(self._panel.guid, self._circuit_id) or {}
        )
        return {
            "lumin_kind": "circuit_max_power",
            **panel_attributes(self._panel),
            "circuit_id": self._circuit_id,
            "circuit_num": circuit.get("num", self._circuit_num),
            "circuit_name": circuit.get(
                "name", f"Circuit {self._circuit_num}"
            ),
            "active": circuit.get("active", False),
            "power_on": circuit.get("power_on", False),
            "main": circuit.get("main", False),
            "spm_control_pref": circuit.get("spm_control_pref", ""),
            "sem_shed_threshold": circuit.get("sem_shed_threshold"),
        }

    @property
    def available(self) -> bool:
        if self.coordinator.is_pair_leg(self._circuit_id):
            return False
        return self.coordinator.is_panel_available(self._panel.guid)


class LuminCircuitEnergySensor(
    CoordinatorEntity[LuminDataCoordinator], RestoreEntity, SensorEntity
):
    """Accumulated energy consumption for a circuit (kWh).

    Integrates instantaneous power readings over time using trapezoidal
    integration. Persists total across HA restarts via RestoreEntity.

    Eligible for the Energy dashboard as an individual device sensor
    (state_class: TOTAL_INCREASING, device_class: ENERGY).
    """

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_has_entity_name = True
    _attr_icon = "mdi:lightning-bolt"
    _attr_suggested_display_precision = 3

    def __init__(
        self,
        coordinator: LuminDataCoordinator,
        panel: Any,
        circuit: dict[str, Any],
    ) -> None:
        super().__init__(coordinator)
        self._panel = panel
        self._circuit_id: int = circuit["id"]
        self._circuit_num: int = circuit.get("num", 0)
        circuit_name = circuit.get("name", f"Circuit {self._circuit_num}")
        self._attr_unique_id = f"lumin_{panel.guid}_{self._circuit_id}_energy"
        self._attr_name = f"{circuit_name} Energy"
        # Hidden circuits are not real loads; see LuminCircuitPowerSensor.
        self._attr_entity_registry_enabled_default = not circuit.get("hidden", False)
        self._total_energy: float = 0.0
        self._last_power: float | None = None
        self._last_update: float | None = None

    async def async_added_to_hass(self) -> None:
        """Restore previous energy total on startup."""
        await super().async_added_to_hass()
        if (last_state := await self.async_get_last_state()) is not None:
            try:
                self._total_energy = float(last_state.state)
            except (ValueError, TypeError):
                self._total_energy = 0.0
        self._attr_native_value = round(self._total_energy, 3)

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._panel.guid)},
            name=self._panel.name,
            manufacturer="Lumin",
            model="Smart Panel",
            sw_version=self._panel.firmware_version,
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        if self.coordinator.is_pair_leg(self._circuit_id):
            # Paired in the Lumin app while Home Assistant is running: the
            # primary circuit now carries both legs, so integrating here as
            # well would count the same load twice. Drop the sample and clear
            # the integrator so unpairing later does not jump the total.
            self._last_power = None
            self._last_update = None
            self._update_name()
            self.async_write_ha_state()
            return

        power = self.coordinator.get_circuit_power(
            self._panel.guid, self._circuit_id
        )
        if power is None:
            # No usable reading: the circuit has never streamed or its reading
            # has gone stale. Skip the interval and forget the baseline, so the
            # gap is never back-filled with the last value on recovery.
            self._last_power = None
            self._last_update = None
            self._update_name()
            self.async_write_ha_state()
            return

        now = time.monotonic()
        if self._last_power is not None and self._last_update is not None:
            dt = now - self._last_update
            if dt <= MAX_INTEGRATION_INTERVAL_SECONDS:
                # A leg can report a negative wattage: CT noise around zero, or
                # a reversed CT. That is not negative consumption, so each
                # sample is clamped to zero. The baseline is advanced below in
                # every case — skipping the update on a negative sample would
                # make the next positive one integrate this whole interval at
                # the old value.
                avg_power = (max(self._last_power, 0.0) + max(power, 0.0)) / 2.0
                self._total_energy += avg_power * dt / 3600.0 / 1000.0
            # dt > cap: too long to average across, so the interval is skipped.

        self._last_power = power
        self._last_update = now
        self._attr_native_value = round(self._total_energy, 3)
        self._update_name()
        self.async_write_ha_state()

    def _update_name(self) -> None:
        """Track a circuit rename without a reload."""
        circuit = self.coordinator.get_circuit(
            self._panel.guid, self._circuit_id
        )
        if circuit:
            circuit_name = circuit.get("name", f"Circuit {self._circuit_num}")
            self._attr_name = f"{circuit_name} Energy"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        circuit = (
            self.coordinator.get_circuit(self._panel.guid, self._circuit_id) or {}
        )
        return {
            "lumin_kind": "circuit_energy",
            **panel_attributes(self._panel),
            "circuit_id": self._circuit_id,
            "circuit_num": circuit.get("num", self._circuit_num),
            "circuit_name": circuit.get(
                "name", f"Circuit {self._circuit_num}"
            ),
            "power_on": circuit.get("power_on", False),
            "active": circuit.get("active", False),
            "main": circuit.get("main", False),
        }

    @property
    def available(self) -> bool:
        if self.coordinator.is_pair_leg(self._circuit_id):
            return False
        return self.coordinator.is_panel_available(self._panel.guid)


class LuminPanelTotalPowerSensor(
    CoordinatorEntity[LuminDataCoordinator], SensorEntity
):
    """Total instantaneous power across all circuits in a panel (W).

    Useful as a real-time whole-home power gauge.
    """

    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_has_entity_name = True
    _attr_icon = "mdi:home-lightning-bolt"
    _attr_suggested_display_precision = 0

    def __init__(
        self,
        coordinator: LuminDataCoordinator,
        panel: Any,
    ) -> None:
        super().__init__(coordinator)
        self._panel = panel
        self._attr_unique_id = f"lumin_{panel.guid}_total_power"
        self._attr_name = f"{panel.name} Total Power"

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._panel.guid)},
            name=self._panel.name,
            manufacturer="Lumin",
            model="Smart Panel",
            sw_version=self._panel.firmware_version,
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        if not self.coordinator.panel_is_fresh(self._panel.guid):
            # A quiet WebSocket is unknown load, not the last number again.
            self._attr_native_value = None
            self.async_write_ha_state()
            return
        total = self.coordinator.get_panel_power(self._panel.guid)
        self._attr_native_value = None if total is None else round(total, 0)
        self.async_write_ha_state()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "lumin_kind": "panel_total_power",
            **panel_attributes(self._panel),
        }

    @property
    def available(self) -> bool:
        return (
            self.coordinator.is_panel_available(self._panel.guid)
            and self.coordinator.panel_is_fresh(self._panel.guid)
        )


class LuminPanelTotalEnergySensor(
    CoordinatorEntity[LuminDataCoordinator], RestoreEntity, SensorEntity
):
    """Total accumulated energy across all circuits in a panel (kWh).

    This is the sensor to use for the Energy dashboard's "Grid consumption"
    if the Lumin panel covers the whole home's electrical panel.
    """

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_has_entity_name = True
    _attr_icon = "mdi:home-lightning-bolt"
    _attr_suggested_display_precision = 3

    def __init__(
        self,
        coordinator: LuminDataCoordinator,
        panel: Any,
    ) -> None:
        super().__init__(coordinator)
        self._panel = panel
        self._attr_unique_id = f"lumin_{panel.guid}_total_energy"
        self._attr_name = f"{panel.name} Total Energy"
        self._total_energy: float = 0.0
        self._last_total_power: float | None = None
        self._last_update: float | None = None

    async def async_added_to_hass(self) -> None:
        """Restore previous energy total on startup."""
        await super().async_added_to_hass()
        if (last_state := await self.async_get_last_state()) is not None:
            try:
                self._total_energy = float(last_state.state)
            except (ValueError, TypeError):
                self._total_energy = 0.0
        self._attr_native_value = round(self._total_energy, 3)

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._panel.guid)},
            name=self._panel.name,
            manufacturer="Lumin",
            model="Smart Panel",
            sw_version=self._panel.firmware_version,
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        # Integrate the same quantity the Total Power sensor displays, so the
        # two panel-level entities always agree. Only integrate while the panel
        # is actually reporting: `_handle_power_readings()` publishes updates
        # for EVERY panel, so another panel's traffic alone would otherwise
        # keep accruing energy for this one at its last value.
        if not self.coordinator.panel_is_fresh(self._panel.guid):
            self._last_total_power = None
            self._last_update = None
            self.async_write_ha_state()
            return

        total_power = self.coordinator.get_panel_power(self._panel.guid)
        if total_power is None:
            self._last_total_power = None
            self._last_update = None
            self.async_write_ha_state()
            return

        now = time.monotonic()
        if (
            self._last_total_power is not None
            and self._last_update is not None
        ):
            dt = now - self._last_update
            if dt <= MAX_INTEGRATION_INTERVAL_SECONDS:
                # Clamp the average explicitly: a panel total can read slightly
                # negative (CT noise, or a leg reversed at install) and that is
                # never negative consumption. Stating the clamp is clearer than
                # discarding the interval after the trapezoid.
                avg_power = max(
                    (self._last_total_power + total_power) / 2.0, 0.0
                )
                self._total_energy += avg_power * dt / 3600.0 / 1000.0
            # dt > cap: a gap this long is not a valid interval; skip it.

        self._last_total_power = total_power
        self._last_update = now
        self._attr_native_value = round(self._total_energy, 3)
        self.async_write_ha_state()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "lumin_kind": "panel_total_energy",
            **panel_attributes(self._panel),
        }

    @property
    def available(self) -> bool:
        return (
            self.coordinator.is_panel_available(self._panel.guid)
            and self.coordinator.panel_is_fresh(self._panel.guid)
        )


class LuminModeStatusSensor(
    CoordinatorEntity[LuminDataCoordinator], SensorEntity
):
    """Runtime status (active/inactive) and full settings for a Lumin mode.

    This is the read-only view of Off-Grid Manager / Smart Power Mode state.
    Attributes expose the power limit, monitor circuits, Essential/Optional/
    Undesired circuit lists (with optional priority order and SOC shed
    thresholds), protected circuits, batteries and the raw API object.
    """

    _attr_has_entity_name = True
    _attr_icon = "mdi:transmission-tower"

    def __init__(
        self,
        coordinator: LuminDataCoordinator,
        panel: Any,
        mode: dict[str, Any],
    ) -> None:
        super().__init__(coordinator)
        self._panel = panel
        self._mode_id = mode["id"]
        self._attr_unique_id = (
            f"lumin_{panel.guid}_mode_{self._mode_id}_status"
        )
        name = mode_name(mode) or f"Mode {self._mode_id}"
        self._attr_name = f"{name} Status"

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._panel.guid)},
            name=self._panel.name,
            manufacturer="Lumin",
            model="Smart Panel",
            sw_version=self._panel.firmware_version,
        )

    def _mode(self) -> dict[str, Any] | None:
        return self.coordinator.get_mode(self._panel.guid, self._mode_id)

    @property
    def available(self) -> bool:
        return (
            self.coordinator.is_panel_available(self._panel.guid)
            and self._mode() is not None
        )

    @property
    def native_value(self) -> str | None:
        mode = self._mode()
        if mode is None:
            return None
        return "active" if mode.get("active") else "inactive"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        mode = self._mode()
        if mode is None:
            return {}
        return {
            "lumin_kind": "mode_status",
            **build_mode_summary(
                mode,
                self.coordinator.get_circuits(self._panel.guid),
                self.coordinator.get_batteries(self._panel.guid),
            ),
            **panel_attributes(self._panel, mode),
        }


class LuminBatterySocSensor(
    CoordinatorEntity[LuminDataCoordinator], SensorEntity
):
    """State of charge reported by a Lumin battery/storage integration."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "%"
    _attr_icon = "mdi:battery"

    def __init__(
        self,
        coordinator: LuminDataCoordinator,
        panel: Any,
        storage: dict[str, Any],
    ) -> None:
        super().__init__(coordinator)
        self._panel = panel
        self._uuid = storage["uuid"]
        self._attr_unique_id = (
            f"lumin_{panel.guid}_battery_{self._uuid}_soc"
        )
        self._attr_name = (
            f"{battery_label(storage)} Battery State of Charge"
        )

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._panel.guid)},
            name=self._panel.name,
            manufacturer="Lumin",
            model="Smart Panel",
            sw_version=self._panel.firmware_version,
        )

    def _storage(self) -> dict[str, Any] | None:
        return self.coordinator.get_battery(self._panel.guid, self._uuid)

    @property
    def available(self) -> bool:
        return (
            self.coordinator.is_panel_available(self._panel.guid)
            and self._storage() is not None
        )

    @property
    def native_value(self) -> float | None:
        storage = self._storage()
        if storage is None:
            return None
        summary = battery_summary(storage)
        value = summary.get("state_of_charge")
        return float(value) if value is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        storage = self._storage()
        if storage is None:
            return {}
        return {
            **battery_summary(storage),
            **panel_attributes(self._panel),
            "lumin_kind": "battery_soc",
        }
