"""Switch platform for Lumin Smart Panel - circuit relay control."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import LuminAuthError, LuminConnectionError, LuminReauthRequired
from .const import DOMAIN
from .coordinator import LuminDataCoordinator
from .off_grid import (
    build_mode_summary,
    is_demo_mode,
    is_legacy_off_grid_mode,
    is_smart_power_mode,
    mode_name,
    panel_attributes,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Lumin circuit switches.

    Only creates switches for circuits where controllable=True and main=False.
    Main circuits (e.g. "Everything Else") are metering-only and cannot be toggled.
    """
    coordinator: LuminDataCoordinator = entry.runtime_data
    entities: list[LuminCircuitSwitch] = []

    for guid, panel in coordinator.client.panels.items():
        circuits = coordinator.get_circuits(guid)
        for circuit in circuits:
            if circuit.get("controllable", False) and not circuit.get("main", False):
                entities.append(
                    LuminCircuitSwitch(coordinator, panel, circuit)
                )

        modes = coordinator.get_modes(guid)
        for mode in modes:
            mode_id = mode.get("id")
            if mode_id is None or is_demo_mode(mode):
                continue
            entities.append(LuminModeSwitch(coordinator, panel, mode))

        if any(is_legacy_off_grid_mode(mode) for mode in modes):
            for circuit in circuits:
                if circuit.get("controllable", False) and not circuit.get("main", False):
                    entities.append(
                        LuminCircuitProtectedSwitch(coordinator, panel, circuit)
                    )

    async_add_entities(entities)


class LuminCircuitSwitch(CoordinatorEntity[LuminDataCoordinator], SwitchEntity):
    """A switch entity representing a Lumin circuit relay."""

    _attr_device_class = SwitchDeviceClass.SWITCH
    _attr_has_entity_name = True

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
        self._attr_unique_id = f"lumin_{panel.guid}_{self._circuit_id}_switch"
        self._attr_name = circuit.get("name", f"Circuit {self._circuit_num}")
        self._attr_is_on = circuit.get("power_on", False)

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
            self._attr_is_on = circuit.get("power_on", False)
            self._attr_name = circuit.get("name", f"Circuit {self._circuit_num}")
        self.async_write_ha_state()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        circuit = (
            self.coordinator.get_circuit(self._panel.guid, self._circuit_id) or {}
        )
        return {
            **panel_attributes(self._panel),
            "lumin_kind": "circuit_switch",
            "circuit_id": self._circuit_id,
            "circuit_num": circuit.get("num", self._circuit_num),
            "circuit_name": circuit.get(
                "name", f"Circuit {self._circuit_num}"
            ),
            "locked": circuit.get("locked", False),
            "protected": circuit.get("protected", False),
            "active": circuit.get("active", False),
            "manual_on": circuit.get("manual_on", False),
            "max_power_w": circuit.get("max_power", 0),
            "spm_control_pref": circuit.get("spm_control_pref", ""),
            "spm_monitor": circuit.get("spm_monitor", False),
            "sem_shed_threshold": circuit.get("sem_shed_threshold"),
            "phase": circuit.get("phase"),
            "lsp_id": circuit.get("lsp_id") or self._panel.lsp_id,
        }

    @property
    def available(self) -> bool:
        return self.coordinator.is_panel_available(self._panel.guid)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_switch(True)
        self._attr_is_on = True
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_switch(False)
        self._attr_is_on = False
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()

    async def _async_switch(self, turn_on: bool) -> None:
        try:
            await self.coordinator.client.switch_circuit(
                self._panel, self._circuit_id, turn_on
            )
        except LuminReauthRequired as err:
            # Surface it instead of silently doing nothing; HA will also have
            # started a reauth flow from the coordinator's ConfigEntryAuthFailed.
            raise HomeAssistantError(
                "Lumin re-authentication required: the stored refresh token is "
                "no longer valid"
            ) from err


class LuminModeSwitch(CoordinatorEntity[LuminDataCoordinator], SwitchEntity):
    """Enable/disable an Off-Grid Manager or Smart Power Mode mode."""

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
            f"lumin_{panel.guid}_mode_{self._mode_id}_switch"
        )
        self._attr_name = mode_name(mode) or f"Mode {self._mode_id}"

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
    def is_on(self) -> bool | None:
        mode = self._mode()
        if mode is None:
            return None
        return bool(mode.get("power_on", False))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        mode = self._mode()
        if mode is None:
            return {}
        return {
            "lumin_kind": "mode_switch",
            **build_mode_summary(
                mode,
                self.coordinator.get_circuits(self._panel.guid),
                self.coordinator.get_batteries(self._panel.guid),
            ),
            **panel_attributes(self._panel, mode),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_toggle(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_toggle(False)

    async def _async_toggle(self, turn_on: bool) -> None:
        mode = self._mode()
        if (
            turn_on
            and mode is not None
            and is_smart_power_mode(mode)
            and float(mode.get("limit_power") or 0) <= 0
        ):
            raise HomeAssistantError(
                "Set a power limit greater than 0 before enabling Smart Power Mode"
            )
        try:
            updated = await self.coordinator.client.toggle_mode(
                self._panel, self._mode_id, turn_on
            )
        except LuminReauthRequired as err:
            raise HomeAssistantError(
                "Lumin re-authentication required: the stored refresh token is "
                "no longer valid"
            ) from err
        except (LuminConnectionError, LuminAuthError) as err:
            raise HomeAssistantError(
                f"Could not update Lumin mode: {err}"
            ) from err
        if not isinstance(updated, dict):
            raise HomeAssistantError("Lumin API returned no mode in response")
        self.coordinator.update_cached_mode(self._panel.guid, updated)
        await self.coordinator.async_request_refresh()


class LuminCircuitProtectedSwitch(
    CoordinatorEntity[LuminDataCoordinator], SwitchEntity
):
    """Protect a circuit from being shed by the legacy Off-Grid Mode."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:shield-home"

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
        self._attr_unique_id = (
            f"lumin_{panel.guid}_{self._circuit_id}_off_grid_protected"
        )
        self._attr_name = f"{circuit_name} Off-Grid Protected"

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._panel.guid)},
            name=self._panel.name,
            manufacturer="Lumin",
            model="Smart Panel",
            sw_version=self._panel.firmware_version,
        )

    def _circuit(self) -> dict[str, Any] | None:
        return self.coordinator.get_circuit(self._panel.guid, self._circuit_id)

    @property
    def available(self) -> bool:
        return (
            self.coordinator.is_panel_available(self._panel.guid)
            and self._circuit() is not None
        )

    @property
    def is_on(self) -> bool | None:
        circuit = self._circuit()
        if circuit is None:
            return None
        return bool(circuit.get("protected", False))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        circuit = self._circuit()
        if circuit is None:
            return {}
        return {
            "lumin_kind": "circuit_off_grid_protected",
            **panel_attributes(self._panel),
            "circuit_id": self._circuit_id,
            "circuit_num": circuit.get("num", self._circuit_num),
            "circuit_name": circuit.get(
                "name", f"Circuit {self._circuit_num}"
            ),
            "protected": bool(circuit.get("protected", False)),
            "locked": circuit.get("locked", False),
            "spm_control_pref": circuit.get("spm_control_pref", ""),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_set_protected(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set_protected(False)

    async def _async_set_protected(self, protected: bool) -> None:
        try:
            await self.coordinator.client.set_circuit_protected(
                self._panel, self._circuit_id, protected
            )
        except LuminReauthRequired as err:
            raise HomeAssistantError(
                "Lumin re-authentication required: the stored refresh token is "
                "no longer valid"
            ) from err
        except (LuminConnectionError, LuminAuthError) as err:
            raise HomeAssistantError(
                f"Could not update circuit protection: {err}"
            ) from err
        await self.coordinator.async_request_refresh()
