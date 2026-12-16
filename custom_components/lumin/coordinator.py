"""Data coordinator for Lumin Smart Panel."""

from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    LuminApiClient,
    LuminAuthError,
    LuminConnectionError,
    LuminReauthRequired,
)
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN
from .websocket import LuminWebSocketClient

_LOGGER = logging.getLogger(__name__)

# How long a WebSocket reading stays usable, in seconds.
#
# The panel streams power every 1-2 seconds, so a reading that has not been
# refreshed for a full minute is not "the current draw" any more. It must read
# as unknown rather than as its last value: a stalled stream was observed for
# far longer than that on a real panel, during which the integration published a
# frozen reading as available and integrated it into permanent energy
# statistics. 60 s is long enough to ride out a lost/retransmitted frame or a
# reconnect backoff hop, and short enough that a dead stream stops counting
# within a minute.
POWER_READING_STALE_SECONDS = 60


class LuminDataCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator to manage data fetching from Lumin panels.

    Fetches circuit data (including relay state, active status, max_power)
    for each panel via REST polling. Additionally maintains WebSocket
    connections for real-time power readings per circuit.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        client: LuminApiClient,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL),
        )
        self.client = client
        # Live power readings: {circuit_id_str: watts}
        self._live_power: dict[str, float] = {}
        # When each reading arrived, on the monotonic clock:
        # {circuit_id_str: time.monotonic()}. Kept beside `_live_power` so a
        # stalled WebSocket can be told apart from a genuinely steady load.
        self._live_power_at: dict[str, float] = {}
        self._ws_clients: list[LuminWebSocketClient] = []
        # Pairing, taken from the panel's own circuit metadata (the `pair`
        # object on each circuit). Never configured in Home Assistant: a pair
        # created or removed in the Lumin app is picked up by the next poll.
        # {primary_circuit_id: paired_leg_circuit_id}
        self._pair_of: dict[str, str] = {}
        # Ids that are only ever the second leg of a pair.
        self._pair_legs: set[str] = set()

    async def async_setup_websockets(self) -> None:
        """Start WebSocket connections for all panels."""
        session = self.client._session
        token = self.client._token

        for guid, panel in self.client.panels.items():
            if not panel.lsp_id:
                continue
            ws = LuminWebSocketClient(
                session=session,
                panel_ip=panel.ip_address or None,
                lsp_id=panel.lsp_id,
                access_token=token,
                on_power_readings=self._handle_power_readings,
                on_circuit_event=self._handle_circuit_event,
            )
            self._ws_clients.append(ws)
            await ws.start()
            _LOGGER.debug("Started WS for panel %s (lsp_id=%d)", guid, panel.lsp_id)

    def update_ws_tokens(self, new_token: str) -> None:
        """Push a refreshed access token to all WebSocket clients."""
        for ws in self._ws_clients:
            ws.update_token(new_token)

    async def async_shutdown_websockets(self) -> None:
        """Stop all WebSocket connections."""
        for ws in self._ws_clients:
            await ws.stop()
        self._ws_clients.clear()

    def _rebuild_pair_map(self, circuits: list[dict[str, Any]]) -> None:
        """Rebuild the circuit -> paired-leg map from a circuits payload.

        The panel is the only source of pairing. A two-pole load is reported as
        one leg per circuit, and the `pair` object names the leg that belongs to
        the same physical load, so the two halves are reunited here rather than
        by asking the user to configure anything in Home Assistant.
        """
        pair_of: dict[str, str] = {}
        for circuit in circuits:
            circuit_id = circuit.get("id")
            pair = circuit.get("pair")
            pair_id = pair.get("id") if isinstance(pair, dict) else None
            if circuit_id is None or pair_id is None:
                continue
            primary, leg = str(circuit_id), str(pair_id)
            if primary == leg:
                # A circuit is never its own pair.
                continue
            pair_of[primary] = leg

        # A well-formed payload carries one directed edge per pair. If a panel
        # ever reported both directions, the two circuits would each sum the
        # other's reading and the load would be counted twice; keep the lower id
        # as the primary so every physical load is attributed exactly once.
        for primary in list(pair_of):
            leg = pair_of[primary]
            if pair_of.get(leg) == primary and primary > leg:
                del pair_of[primary]

        self._pair_of = pair_of
        self._pair_legs = set(pair_of.values()) - set(pair_of)

    def is_pair_leg(self, circuit_id: int) -> bool:
        """True when this id is only the second leg of a paired load."""
        return str(circuit_id) in self._pair_legs

    @callback
    def _handle_power_readings(self, readings: dict[str, float]) -> None:
        """Called when a WS power reading arrives."""
        now = time.monotonic()
        self._live_power.update(readings)
        for circuit_id in readings:
            self._live_power_at[circuit_id] = now
        self.async_set_updated_data(self.data)

    @callback
    def _handle_circuit_event(
        self, circuit_id: int, event_type: str, value: Any
    ) -> None:
        """Called when a WS circuit event (switch/active) arrives."""
        # Trigger a coordinator update so entities refresh
        self.async_set_updated_data(self.data)

    def _fresh_reading(
        self, circuit_id: int | str, now: float | None = None
    ) -> float | None:
        """Latest reading for one leg, or None when it is too old to trust.

        A reading that has not arrived within `POWER_READING_STALE_SECONDS` is
        unknown, not last-known. Returning the last value forever is what let a
        quiet panel publish a frozen wattage as available and integrate it into
        permanent energy statistics.
        """
        circuit_id = str(circuit_id)
        value = self._live_power.get(circuit_id)
        if value is None:
            return None
        seen_at = self._live_power_at.get(circuit_id)
        if seen_at is None:
            return None
        if now is None:
            now = time.monotonic()
        if (now - seen_at) > POWER_READING_STALE_SECONDS:
            return None
        return value

    def _own_power(self, circuit_id: int | str) -> float | None:
        """Latest raw reading for one leg, without its paired leg."""
        return self._fresh_reading(circuit_id)

    def panel_is_fresh(self, guid: str) -> bool:
        """True when this panel is still delivering usable readings.

        Freshness is judged from the circuits that carry the panel total: its
        main circuit(s) when it has one (plus each main's paired leg, because
        the total sums the two), otherwise every logical circuit. A circuit
        that has never reported at all is only fatal for a main — a branch
        circuit with no CT contributes 0 W and no reading is due. A circuit
        that reported and then went quiet makes the panel stale.
        """
        circuits = self.get_circuits(guid)
        if not circuits:
            return False

        now = time.monotonic()
        mains = [circuit for circuit in circuits if circuit.get("main")]
        if mains:
            for circuit in mains:
                if self._fresh_reading(circuit["id"], now) is None:
                    return False
                pair_id = self._pair_of.get(str(circuit["id"]))
                if pair_id is not None and self._stale_leg(pair_id, now):
                    return False
            return True

        seen_any = False
        for circuit in circuits:
            if self.is_pair_leg(circuit["id"]):
                continue
            circuit_id = str(circuit["id"])
            if self._fresh_reading(circuit_id, now) is not None:
                seen_any = True
            elif circuit_id in self._live_power_at:
                return False
            pair_id = self._pair_of.get(circuit_id)
            if pair_id is not None:
                if self._fresh_reading(pair_id, now) is not None:
                    seen_any = True
                elif self._stale_leg(pair_id, now):
                    return False
        return seen_any

    def _stale_leg(self, circuit_id: str, now: float) -> bool:
        """True when a leg has reported before and has now gone quiet."""
        return (
            circuit_id in self._live_power_at
            and self._fresh_reading(circuit_id, now) is None
        )

    def get_live_power(self, circuit_id: int) -> float | None:
        """Latest live power for a circuit, summing its paired leg.

        A two-pole load reports one leg per circuit, and the panel's `pair`
        object reunites them. This is the same quantity Lumin's own per-circuit
        display shows. The `multiplier` field is deliberately NOT applied here:
        it scales the "everything else" aggregate, not an individual circuit.
        """
        own = self._own_power(circuit_id)
        if own is None:
            return None
        pair_id = self._pair_of.get(str(circuit_id))
        if pair_id is not None:
            leg = self._fresh_reading(pair_id)
            if leg is not None:
                own += leg
        return own

    def get_panel_power(self, guid: str) -> float | None:
        """Whole-panel power, using Lumin's own precedence.

        When the panel has a main circuit, the total is that circuit plus its
        paired leg — the meter already covers everything downstream, so adding
        the individual circuits would double-count. Only a panel without a main
        circuit falls back to summing each logical circuit once (primary plus
        its pair, never the pair on its own).
        """
        circuits = self.get_circuits(guid)
        if not circuits:
            return None

        mains = [circuit for circuit in circuits if circuit.get("main")]
        if mains:
            total = 0.0
            for circuit in mains:
                total += self._own_power(circuit["id"]) or 0.0
                pair_id = self._pair_of.get(str(circuit["id"]))
                if pair_id is not None:
                    total += self._fresh_reading(pair_id) or 0.0
            return total

        total = 0.0
        for circuit in circuits:
            if self.is_pair_leg(circuit["id"]):
                continue
            power = self.get_live_power(circuit["id"])
            if power is not None:
                total += power
        return total

    def get_everything_else(self, guid: str) -> float:
        """Lumin's "Everything Else" figure: the unmonitored remainder.

        Mirrors the panel's own aggregate: a visible circuit with a multiplier
        contributes `multiplier * power`, and its paired leg contributes
        `multiplier * leg`. The multiplier carries the sign that subtracts
        monitored load from the main meter, which is why it belongs only to this
        aggregate and never to a circuit's own reading.
        """
        total = 0.0
        for circuit in self.get_circuits(guid):
            if circuit.get("hidden"):
                continue
            multiplier = circuit.get("multiplier")
            if not multiplier:
                continue
            total += multiplier * (self._own_power(circuit["id"]) or 0.0)
            pair_id = self._pair_of.get(str(circuit["id"]))
            if pair_id is not None:
                total += multiplier * (self._fresh_reading(pair_id) or 0.0)
        return total

    def get_circuit_power(self, guid: str, circuit_id: int) -> float | None:
        """Power to display for one circuit tile.

        A main (metering-only) circuit shows the same "Everything Else"
        aggregate the Lumin app shows for it; every other circuit shows its own
        reading plus its paired leg.
        """
        circuit = self.get_circuit(guid, circuit_id)
        if circuit is not None and circuit.get("main"):
            # Nothing is streaming: report unknown rather than a confident 0 W
            # from an empty aggregate, or a frozen number from a dead stream.
            if not self.panel_is_fresh(guid):
                return None
            return self.get_everything_else(guid)
        return self.get_live_power(circuit_id)

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch circuit, off-grid mode and battery data from all panels."""
        data: dict[str, Any] = {"panels": {}}
        # Pairing is rebuilt from every card of circuits this poll returned. It
        # is accumulated across panels and only replaced when at least one panel
        # answered, so a single failed or empty poll never silently un-pairs.
        pair_circuits: list[dict[str, Any]] = []
        previous_panels = (self.data or {}).get("panels", {})

        for guid, panel in self.client.panels.items():
            previous = previous_panels.get(guid, {})
            panel_data: dict[str, Any] = {
                "circuits": [],
                "modes": list(previous.get("modes", [])),
                "batteries": list(previous.get("batteries", [])),
                "available": False,
                "online": panel.online,
            }

            try:
                circuits = await self.client.get_circuits(panel)
                panel_data["circuits"] = circuits
                panel_data["available"] = True
                panel.circuits = circuits
                panel.available = True
                pair_circuits.extend(circuits)
            except LuminReauthRequired as err:
                # The refresh token is dead. Stop polling a grant that cannot
                # succeed and let Home Assistant start a reauth flow.
                raise ConfigEntryAuthFailed(
                    "The Lumin refresh token is no longer valid; "
                    "fresh token data is required"
                ) from err
            except (LuminConnectionError, LuminAuthError) as err:
                panel.available = False
                _LOGGER.debug("Update failed for panel %s: %s", guid, err)
                # Return stale data rather than failing entirely
                if panel.circuits:
                    panel_data["circuits"] = panel.circuits
                    pair_circuits.extend(panel.circuits)

            # Off-grid settings and battery status are supplementary: a missing
            # or unsupported endpoint must never take down the panel's power
            # and energy entities. Keep the last good values on a failed poll.
            get_modes = getattr(self.client, "get_modes", None)
            if get_modes is not None:
                try:
                    panel_data["modes"] = await get_modes(panel)
                except LuminReauthRequired as err:
                    raise ConfigEntryAuthFailed(
                        "The Lumin refresh token is no longer valid; "
                        "fresh token data is required"
                    ) from err
                except Exception as err:  # noqa: BLE001 - supplementary endpoint
                    _LOGGER.debug(
                        "Mode fetch failed for panel %s: %s", guid, err
                    )

            get_batteries = getattr(self.client, "get_batteries", None)
            if get_batteries is not None:
                try:
                    panel_data["batteries"] = await get_batteries(panel)
                except LuminReauthRequired as err:
                    raise ConfigEntryAuthFailed(
                        "The Lumin refresh token is no longer valid; "
                        "fresh token data is required"
                    ) from err
                except Exception as err:  # noqa: BLE001 - supplementary endpoint
                    _LOGGER.debug(
                        "Battery fetch failed for panel %s: %s", guid, err
                    )

            data["panels"][guid] = panel_data

        if not any(p.get("available") or p.get("circuits") for p in data["panels"].values()):
            raise UpdateFailed("All panels unreachable and no cached data")

        if pair_circuits:
            self._rebuild_pair_map(pair_circuits)

        return data

    def get_circuit(self, guid: str, circuit_id: int) -> dict[str, Any] | None:
        """Get a specific circuit from cached data."""
        if not self.data:
            return None
        panel_data = self.data.get("panels", {}).get(guid, {})
        for circuit in panel_data.get("circuits", []):
            if circuit.get("id") == circuit_id:
                return circuit
        return None

    def get_circuits(self, guid: str) -> list[dict[str, Any]]:
        """Get all circuits for a panel."""
        if not self.data:
            return []
        return self.data.get("panels", {}).get(guid, {}).get("circuits", [])

    def get_modes(self, guid: str) -> list[dict[str, Any]]:
        """Get cached Off-Grid Manager / Smart Power Mode modes for a panel."""
        if not self.data:
            return []
        return self.data.get("panels", {}).get(guid, {}).get("modes", [])

    def get_mode(self, guid: str, mode_id: Any) -> dict[str, Any] | None:
        """Get one cached mode by id."""
        for mode in self.get_modes(guid):
            if str(mode.get("id")) == str(mode_id):
                return mode
        return None

    def get_batteries(self, guid: str) -> list[dict[str, Any]]:
        """Get cached battery/storage records for a panel."""
        if not self.data:
            return []
        return self.data.get("panels", {}).get(guid, {}).get("batteries", [])

    def get_battery(self, guid: str, uuid: Any) -> dict[str, Any] | None:
        """Get one cached battery/storage record by uuid."""
        for battery in self.get_batteries(guid):
            if str(battery.get("uuid", "")) == str(uuid):
                return battery
        return None

    def update_cached_mode(self, guid: str, mode: dict[str, Any]) -> None:
        """Apply an updated mode to the coordinator cache immediately."""
        if not self.data:
            return
        panel_data = self.data.setdefault("panels", {}).setdefault(guid, {})
        modes = list(panel_data.get("modes", []))
        for index, existing in enumerate(modes):
            if str(existing.get("id")) == str(mode.get("id")):
                modes[index] = mode
                break
        else:
            modes.append(mode)
        panel_data["modes"] = modes
        self.async_set_updated_data(self.data)

    def is_panel_available(self, guid: str) -> bool:
        """Check if a panel is available (local or cloud reached)."""
        if not self.data:
            return False
        return self.data.get("panels", {}).get(guid, {}).get("available", False)
