"""Number platform for Lumin Off-Grid Manager / Smart Power Mode settings."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.number import NumberEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import LuminAuthError, LuminConnectionError, LuminReauthRequired
from .const import DOMAIN
from .coordinator import LuminDataCoordinator
from .off_grid import (
    DEFAULT_SHED_SOC,
    get_shed_threshold,
    is_smart_power_mode,
    mode_category,
    mode_name,
    panel_attributes,
    set_power_limit,
    set_shed_threshold,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create power-limit and battery-shed-SOC number entities.

    Shed-SOC numbers are created for every controllable, non-main, non-hidden
    circuit of each Smart Power Mode even when no battery storage or explicit
    threshold map is present yet.  Lumin's UI defaults unset thresholds to
    ``DEFAULT_SHED_SOC`` (50%); the entity reports that default and the first
    write creates/populates ``sem_shed_thresholds`` on the mode.
    """
    coordinator: LuminDataCoordinator = entry.runtime_data
    entities: list[NumberEntity] = []

    for guid, panel in coordinator.client.panels.items():
        circuits = coordinator.get_circuits(guid)
        for mode in coordinator.get_modes(guid):
            if mode.get("id") is None or not is_smart_power_mode(mode):
                continue
            entities.append(LuminModePowerLimitNumber(coordinator, panel, mode))

            for circuit in circuits:
                circuit_id = circuit.get("id")
                if circuit_id is None:
                    continue
                if (
                    circuit.get("main", False)
                    or circuit.get("hidden", False)
                    or not circuit.get("controllable", False)
                ):
                    continue
                entities.append(
                    LuminCircuitShedSocNumber(
                        coordinator, panel, mode, circuit
                    )
                )

    async_add_entities(entities)


class LuminModePowerLimitNumber(
    CoordinatorEntity[LuminDataCoordinator], NumberEntity
):
    """Smart Power Mode power limit (W)."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:flash"
    _attr_native_min_value = 0
    _attr_native_max_value = 100000
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfPower.WATT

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
            f"lumin_{panel.guid}_mode_{self._mode_id}_power_limit"
        )
        name = mode_name(mode) or f"Mode {self._mode_id}"
        self._attr_name = f"{name} Power Limit"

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
    def native_value(self) -> float | None:
        mode = self._mode()
        if mode is None:
            return None
        value = mode.get("limit_power")
        try:
            return float(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        mode = self._mode()
        if mode is None:
            return {}
        return {
            "lumin_kind": "mode_power_limit",
            **panel_attributes(self._panel, mode),
            "mode_id": self._mode_id,
            "mode_name": mode_name(mode),
            "enabled": bool(mode.get("power_on", False)),
            "active": bool(mode.get("active", False)),
            "monitor_circuits": mode.get("spm_monitor_circuit_ids", []),
        }

    async def async_set_native_value(self, value: float) -> None:
        """Set the Smart Power Mode power limit."""
        mode = self._mode()
        if mode is None:
            raise HomeAssistantError("Off-Grid mode is not available")
        try:
            updated_mode = set_power_limit(mode, value)
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        if not updated_mode.get("limit_power"):
            raise HomeAssistantError(
                "Power limit must be greater than 0 watts"
            )
        try:
            result = await self.coordinator.client.update_mode(
                self._panel, self._mode_id, updated_mode
            )
        except LuminReauthRequired as err:
            raise HomeAssistantError(
                "Lumin re-authentication required: the stored refresh token is "
                "no longer valid"
            ) from err
        except (LuminConnectionError, LuminAuthError) as err:
            raise HomeAssistantError(
                f"Could not update power limit: {err}"
            ) from err
        if not isinstance(result, dict):
            raise HomeAssistantError("Lumin API returned no mode in response")
        self.coordinator.update_cached_mode(self._panel.guid, result)
        await self.coordinator.async_request_refresh()


class LuminCircuitShedSocNumber(
    CoordinatorEntity[LuminDataCoordinator], NumberEntity
):
    """Battery state-of-charge percentage at which a circuit is shed."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:battery-arrow-down"
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = "%"

    def __init__(
        self,
        coordinator: LuminDataCoordinator,
        panel: Any,
        mode: dict[str, Any],
        circuit: dict[str, Any],
    ) -> None:
        super().__init__(coordinator)
        self._panel = panel
        self._mode_id = mode["id"]
        self._circuit_id: int = circuit["id"]
        self._circuit_num: int = circuit.get("num", 0)
        circuit_name = circuit.get("name", f"Circuit {self._circuit_num}")
        self._attr_unique_id = (
            f"lumin_{panel.guid}_{self._circuit_id}_off_grid_shed_soc_"
            f"{self._mode_id}"
        )
        self._attr_name = f"{circuit_name} Off-Grid Shed SOC"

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

    def _circuit(self) -> dict[str, Any] | None:
        return self.coordinator.get_circuit(self._panel.guid, self._circuit_id)

    @property
    def available(self) -> bool:
        return (
            self.coordinator.is_panel_available(self._panel.guid)
            and self._mode() is not None
            and self._circuit() is not None
        )

    @property
    def native_value(self) -> float | None:
        mode = self._mode()
        if mode is None:
            return None
        threshold = get_shed_threshold(
            mode, self._circuit_id, self._circuit()
        )
        if threshold is None:
            # Lumin's UI shows 50% for optional circuits until a cut-off is
            # saved explicitly; mirror that default here.
            return float(DEFAULT_SHED_SOC)
        return float(threshold)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        mode = self._mode()
        if mode is None:
            return {}
        circuit = self._circuit()
        explicit = get_shed_threshold(mode, self._circuit_id, circuit)
        return {
            "lumin_kind": "circuit_off_grid_shed_soc",
            **panel_attributes(self._panel, mode),
            "mode_id": self._mode_id,
            "mode_name": mode_name(mode),
            "circuit_id": self._circuit_id,
            "circuit_num": circuit.get("num", self._circuit_num)
            if circuit
            else self._circuit_num,
            "circuit_name": circuit.get(
                "name", f"Circuit {self._circuit_num}"
            )
            if circuit
            else f"Circuit {self._circuit_num}",
            "category": mode_category(mode, self._circuit_id),
            "explicitly_set": explicit is not None,
            "default_soc": DEFAULT_SHED_SOC,
        }

    async def async_set_native_value(self, value: float) -> None:
        """Set the battery SOC threshold for shedding this circuit."""
        mode = self._mode()
        if mode is None:
            raise HomeAssistantError("Off-Grid mode is not available")
        try:
            updated_mode = set_shed_threshold(
                mode, self._circuit_id, value
            )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        try:
            result = await self.coordinator.client.update_mode(
                self._panel, self._mode_id, updated_mode
            )
        except LuminReauthRequired as err:
            raise HomeAssistantError(
                "Lumin re-authentication required: the stored refresh token is "
                "no longer valid"
            ) from err
        except (LuminConnectionError, LuminAuthError) as err:
            raise HomeAssistantError(
                f"Could not update Off-Grid shed SOC: {err}"
            ) from err
        if not isinstance(result, dict):
            raise HomeAssistantError("Lumin API returned no mode in response")
        self.coordinator.update_cached_mode(self._panel.guid, result)
        await self.coordinator.async_request_refresh()
