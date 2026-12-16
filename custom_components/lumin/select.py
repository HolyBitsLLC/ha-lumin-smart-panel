"""Select platform for Lumin Smart Panel Off-Grid Manager circuit categories."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import LuminAuthError, LuminConnectionError, LuminReauthRequired
from .const import DOMAIN
from .coordinator import LuminDataCoordinator
from .off_grid import (
    CATEGORY_OPTIONS,
    get_shed_threshold,
    is_smart_power_mode,
    mode_category,
    mode_name,
    panel_attributes,
    set_mode_category,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create per-circuit Smart Power Mode category selects."""
    coordinator: LuminDataCoordinator = entry.runtime_data
    entities: list[SelectEntity] = []

    for guid, panel in coordinator.client.panels.items():
        circuits = coordinator.get_circuits(guid)
        for mode in coordinator.get_modes(guid):
            if mode.get("id") is None or not is_smart_power_mode(mode):
                continue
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
                    LuminCircuitCategorySelect(
                        coordinator, panel, mode, circuit
                    )
                )

    async_add_entities(entities)


class LuminCircuitCategorySelect(
    CoordinatorEntity[LuminDataCoordinator], SelectEntity
):
    """Smart Power Mode category (Essential/Optional/Undesired) per circuit."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:home-automation"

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
            f"lumin_{panel.guid}_{self._circuit_id}_off_grid_category_"
            f"{self._mode_id}"
        )
        self._attr_name = f"{circuit_name} Off-Grid Category"
        self._attr_options = list(CATEGORY_OPTIONS)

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
            and self.coordinator.get_circuit(
                self._panel.guid, self._circuit_id
            )
            is not None
        )

    @property
    def current_option(self) -> str | None:
        mode = self._mode()
        if mode is None:
            return None
        category = mode_category(mode, self._circuit_id)
        if category in CATEGORY_OPTIONS:
            return category
        circuit = self.coordinator.get_circuit(
            self._panel.guid, self._circuit_id
        )
        if circuit is not None:
            pref = circuit.get("spm_control_pref")
            if pref in CATEGORY_OPTIONS:
                return pref
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        mode = self._mode()
        if mode is None:
            return {}
        circuit = self.coordinator.get_circuit(
            self._panel.guid, self._circuit_id
        )
        return {
            "lumin_kind": "circuit_off_grid_category",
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
            "category": self.current_option,
            "shed_at_soc": get_shed_threshold(
                mode, self._circuit_id, circuit
            ),
        }

    async def async_select_option(self, option: str) -> None:
        """Move this circuit into the selected Smart Power Mode category."""
        if option not in CATEGORY_OPTIONS:
            raise HomeAssistantError(
                f"Unknown Off-Grid category: {option!r}"
            )
        mode = self._mode()
        if mode is None:
            raise HomeAssistantError("Off-Grid mode is not available")
        if mode_category(mode, self._circuit_id) == option:
            return
        updated_mode = set_mode_category(mode, self._circuit_id, option)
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
                f"Could not update Off-Grid category: {err}"
            ) from err
        if not isinstance(result, dict):
            raise HomeAssistantError("Lumin API returned no mode in response")
        self.coordinator.update_cached_mode(self._panel.guid, result)
        await self.coordinator.async_request_refresh()
