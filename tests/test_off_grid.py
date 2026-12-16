"""Off-Grid Manager / Smart Power Mode support.

Covers the pure mode helpers, the v2 API calls (local and cloud), the
coordinator's failure isolation and the new HA entities using synthetic data
only.  No captured panel data or site identifiers are used here.
"""

from __future__ import annotations

import asyncio
import copy
import importlib
import importlib.util
import pathlib
import sys

import pytest
from fixtures.ha_stub import load

ROOT = pathlib.Path(__file__).resolve().parents[1]
GUID = "TEST-GUID"
PACKAGE = "lumin_offgrid_under_test"


def _load_api():
    spec = importlib.util.spec_from_file_location(
        "lumin_offgrid_api", ROOT / "custom_components" / "lumin" / "api.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


api = _load_api()


def _load_off_grid():
    spec = importlib.util.spec_from_file_location(
        "lumin_off_grid_helpers",
        ROOT / "custom_components" / "lumin" / "off_grid.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


off_grid = _load_off_grid()


class _FakeResponse:
    def __init__(
        self,
        status: int = 200,
        payload: object = None,
        *,
        json_error: bool = False,
    ) -> None:
        self.status = status
        self._payload = payload
        self._json_error = json_error

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info: object) -> bool:
        return False

    def raise_for_status(self) -> None:
        return None

    async def json(self, content_type: str | None = None) -> object:
        if self._json_error:
            raise ValueError("not JSON (setup wizard HTML)")
        return self._payload

    async def text(self) -> str:
        return ""


class _RecordingSession:
    def __init__(self, responses: list[_FakeResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, object]] = []

    def request(self, method: str, url: str, **kwargs: object) -> _FakeResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        if len(self._responses) > 1:
            return self._responses.pop(0)
        return self._responses[0]


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------

CIRCUITS = [
    {"id": 100, "num": 1, "name": "Main", "main": True, "hidden": False},
    {
        "id": 101,
        "num": 2,
        "name": "Load A",
        "main": False,
        "hidden": False,
        "controllable": True,
        "protected": False,
    },
    {
        "id": 102,
        "num": 3,
        "name": "Load B",
        "main": False,
        "hidden": False,
        "controllable": True,
        "protected": True,
    },
    {
        "id": 103,
        "num": 4,
        "name": "Load C",
        "main": False,
        "hidden": False,
        "controllable": True,
        "protected": False,
    },
    {
        "id": 104,
        "num": 5,
        "name": "Aux CT",
        "main": False,
        "hidden": True,
        "controllable": True,
        "protected": False,
    },
]

SPM_MODE = {
    "id": "mode-spm",
    "lsp_id": 1,
    "name": "Smart Power Mode",
    "power_on": True,
    "active": False,
    "limit_power": 4000,
    "spm_monitor_circuit_ids": [100],
    "spm_essential_circuit_ids": [101],
    "spm_optional_circuit_ids": [102, 103],
    "spm_undesired_circuit_ids": [],
    "sem_shed_thresholds": {"102": 40, "103": 25},
    "unknown_field": {"keep": ["me"]},
}

LEGACY_MODE = {
    "id": "mode-legacy",
    "lsp_id": 1,
    "name": "Off-Grid Mode",
    "power_on": True,
    "active": True,
}

BATTERY = {
    "uuid": "bat-1",
    "lsp_id": 1,
    "integration": {"id": 7, "name": "VendorBattery"},
    "integration_status": "connected",
    "state_of_charge": 73.5,
    "capacity_wh": 10000,
}


def test_mode_classification() -> None:
    assert off_grid.is_smart_power_mode(SPM_MODE) is True
    assert off_grid.is_legacy_off_grid_mode(LEGACY_MODE) is True
    assert off_grid.is_smart_power_mode(LEGACY_MODE) is False
    assert off_grid.is_legacy_off_grid_mode(SPM_MODE) is False
    assert off_grid.is_demo_mode({"name": "Demo mode"}) is True
    assert off_grid.is_smart_power_mode({"name": "Demo mode"}) is False
    assert off_grid.is_smart_power_mode(
        {"name": "Something New", "limit_power": 100}
    )


def test_category_mapping_and_update_preserve_other_fields() -> None:
    assert off_grid.mode_category(SPM_MODE, "101") == "essential"
    assert off_grid.mode_category(SPM_MODE, 102) == "optional"
    assert off_grid.mode_category(SPM_MODE, 999) is None

    updated = off_grid.set_mode_category(SPM_MODE, 103, "undesired")
    assert updated is not SPM_MODE
    assert updated["spm_undesired_circuit_ids"] == [103]
    assert updated["spm_optional_circuit_ids"] == [102]
    assert updated["spm_essential_circuit_ids"] == [101]
    assert updated["unknown_field"] == {"keep": ["me"]}

    moved = off_grid.set_mode_category(SPM_MODE, 102, "essential")
    assert moved["spm_essential_circuit_ids"] == [101, 102]
    assert moved["spm_optional_circuit_ids"] == [103]
    # The original object is never mutated in place.
    assert SPM_MODE["spm_optional_circuit_ids"] == [102, 103]


def test_category_update_rejects_unknown_category_and_handles_missing_lists() -> None:
    with pytest.raises(ValueError):
        off_grid.set_mode_category(SPM_MODE, 101, "sometimes")

    minimal = {"id": "m", "name": "Smart Power Mode"}
    updated = off_grid.set_mode_category(minimal, 101, "optional")
    assert updated["spm_optional_circuit_ids"] == [101]
    assert updated["spm_essential_circuit_ids"] == []
    assert updated["spm_undesired_circuit_ids"] == []


def test_shed_threshold_read_and_write() -> None:
    assert off_grid.get_shed_threshold(SPM_MODE, "102") == 40
    assert off_grid.get_shed_threshold(SPM_MODE, 103) == 25
    # Falls back to the circuit's mirrored field or None.
    assert (
        off_grid.get_shed_threshold(
            {}, 101, {"id": 101, "sem_shed_threshold": 55}
        )
        == 55
    )
    assert off_grid.get_shed_threshold({}, 101, {"id": 101}) is None

    updated = off_grid.set_shed_threshold(SPM_MODE, "103", 30)
    assert updated["sem_shed_thresholds"]["103"] == 30
    assert updated["sem_shed_thresholds"]["102"] == 40
    assert updated["unknown_field"] == {"keep": ["me"]}
    assert SPM_MODE["sem_shed_thresholds"]["103"] == 25

    with pytest.raises(ValueError):
        off_grid.set_shed_threshold(SPM_MODE, 103, 101)
    with pytest.raises(ValueError):
        off_grid.set_shed_threshold(SPM_MODE, 103, -1)


def test_power_limit_validation() -> None:
    updated = off_grid.set_power_limit(SPM_MODE, 6500.4)
    assert updated["limit_power"] == 6500
    assert updated["unknown_field"] == {"keep": ["me"]}
    with pytest.raises(ValueError):
        off_grid.set_power_limit(SPM_MODE, -1)
    with pytest.raises(ValueError):
        off_grid.set_power_limit(SPM_MODE, 100001)


def test_build_mode_summary_maps_categories_order_and_batteries() -> None:
    summary = off_grid.build_mode_summary(
        SPM_MODE, CIRCUITS, [BATTERY]
    )
    assert summary["mode_id"] == "mode-spm"
    assert summary["enabled"] is True
    assert summary["active"] is False
    assert summary["smart_power_mode"] is True
    assert summary["power_limit_w"] == 4000
    assert summary["essential_circuits"] == [{"id": 101, "name": "Load A"}]
    assert summary["optional_circuits"] == [
        {"id": 102, "name": "Load B", "priority": 1, "shed_at_soc": 40},
        {"id": 103, "name": "Load C", "priority": 2, "shed_at_soc": 25},
    ]
    assert summary["undesired_circuits"] == []
    assert summary["monitor_circuits"] == [{"id": 100, "name": "Main"}]
    assert summary["protected_circuits"] == [{"id": 102, "name": "Load B"}]
    assert summary["shed_circuits"] == []
    assert summary["soc_thresholds"] == {"Load B": 40, "Load C": 25}
    assert summary["batteries"][0]["state_of_charge"] == 73.5
    assert summary["batteries"][0]["energy_available_wh"] == 7350.0
    by_id = {item["id"]: item for item in summary["circuits"]}
    assert by_id[101]["category"] == "essential"
    assert by_id[102]["category"] == "optional"
    assert by_id[102]["monitor"] is False
    assert by_id[103]["shed_at_soc"] == 25
    assert "raw_mode" in summary
    assert summary["raw_mode"]["unknown_field"] == {"keep": ["me"]}


def test_build_mode_summary_legacy_protected_and_shed_lists() -> None:
    summary = off_grid.build_mode_summary(LEGACY_MODE, CIRCUITS, [])
    assert summary["off_grid_mode"] is True
    assert summary["smart_power_mode"] is False
    assert summary["protected_circuits"] == [{"id": 102, "name": "Load B"}]
    assert summary["shed_circuits"] == [
        {"id": 101, "name": "Load A"},
        {"id": 103, "name": "Load C"},
    ]


def test_battery_summary_enphase_suppresses_energy_estimate() -> None:
    storage = {
        "uuid": "bat-e",
        "state_of_charge": 50,
        "capacity_wh": 10000,
        "integration": {"name": "Enphase"},
        "integration_status": "connected",
    }
    summary = off_grid.battery_summary(storage)
    assert summary["label"] == "Enphase"
    assert summary["capacity_wh"] == 10000
    assert summary["energy_available_wh"] is None


# ---------------------------------------------------------------------------
# API clients
# ---------------------------------------------------------------------------

MODE_PAYLOAD = {"mode": copy.deepcopy(SPM_MODE)}
MODES_PAYLOAD = {"modes": [copy.deepcopy(SPM_MODE)]}
STORAGES_PAYLOAD = {"storages": [copy.deepcopy(BATTERY)]}


def test_cloud_client_reads_modes_batteries_and_updates_mode() -> None:
    session = _RecordingSession(
        [
            _FakeResponse(200, MODES_PAYLOAD),
            _FakeResponse(200, MODE_PAYLOAD),
            _FakeResponse(200, {"mode": {**SPM_MODE, "power_on": False}}),
            _FakeResponse(200, STORAGES_PAYLOAD),
            _FakeResponse(200, {"circuit": {"id": 101, "protected": True}}),
        ]
    )
    client = api.LuminCloudClient(
        session, access_token="tok", cloud_base="https://cloud.example.test"
    )

    modes = asyncio.run(client.get_modes(123))
    assert modes == [SPM_MODE]

    updated = asyncio.run(
        client.update_mode(123, "mode-spm", {**SPM_MODE, "limit_power": 5000})
    )
    assert updated["id"] == "mode-spm"

    toggled = asyncio.run(client.toggle_mode(123, "mode-spm", False))
    assert toggled["power_on"] is False

    batteries = asyncio.run(client.get_batteries(123))
    assert batteries == [BATTERY]

    asyncio.run(
        client.update_circuit(123, 101, {"protected": True})
    )

    urls = [(call["method"], call["url"]) for call in session.calls]
    assert urls == [
        ("GET", "https://cloud.example.test/v2/lsps/123/modes"),
        ("PUT", "https://cloud.example.test/v2/lsps/123/modes/mode-spm"),
        (
            "PUT",
            "https://cloud.example.test/v2/lsps/123/modes/mode-spm/toggle?v=off",
        ),
        ("GET", "https://cloud.example.test/v2/lsps/123/batteries"),
        ("PUT", "https://cloud.example.test/v2/lsps/123/circuits/101"),
    ]
    assert session.calls[1]["json"]["limit_power"] == 5000
    assert session.calls[1]["json"]["unknown_field"] == {"keep": ["me"]}
    assert session.calls[4]["json"] == {"protected": True}
    assert session.calls[0]["headers"]["Authorization"] == "Bearer tok"


def test_batteries_parsing_accepts_alternate_keys_and_shapes() -> None:
    session = _RecordingSession(
        [
            _FakeResponse(200, {"batteries": [copy.deepcopy(BATTERY)]}),
            _FakeResponse(200, [copy.deepcopy(BATTERY)]),
            _FakeResponse(
                200, {"data": {"batteries": [copy.deepcopy(BATTERY)]}}
            ),
            _FakeResponse(200, {"storage": copy.deepcopy(BATTERY)}),
            _FakeResponse(200, {"storages": None}),
            _FakeResponse(200, {"unexpected": {}}),
        ]
    )
    client = api.LuminCloudClient(session, "tok")

    for _ in range(4):
        assert asyncio.run(client.get_batteries(123)) == [BATTERY]
    assert asyncio.run(client.get_batteries(123)) == []
    assert asyncio.run(client.get_batteries(123)) == []


def test_local_batteries_parsing_accepts_batteries_key() -> None:
    session = _RecordingSession(
        [_FakeResponse(200, {"batteries": [copy.deepcopy(BATTERY)]})]
    )
    panel = api.LuminPanel("192.0.2.10", GUID, "Test Panel", 456)
    client = api.LuminLocalClient(session, panel, "tok")
    assert asyncio.run(client.get_batteries()) == [BATTERY]


def test_cloud_client_toggle_on_uses_on_value_and_missing_mode_fails() -> None:
    session = _RecordingSession(
        [
            _FakeResponse(200, {"mode": {**SPM_MODE, "power_on": True}}),
            _FakeResponse(200, {"success": True}),
        ]
    )
    client = api.LuminCloudClient(session, "tok")
    asyncio.run(client.toggle_mode(1, "m", True))
    assert session.calls[0]["url"].endswith("/modes/m/toggle?v=on")
    with pytest.raises(api.LuminConnectionError):
        asyncio.run(client.update_mode(1, "m", SPM_MODE))


def test_cloud_client_401_raises_auth_error() -> None:
    client = api.LuminCloudClient(_RecordingSession([_FakeResponse(401, {})]), "tok")
    with pytest.raises(api.LuminAuthError):
        asyncio.run(client.get_modes(1))


def test_local_client_mode_and_battery_paths() -> None:
    session = _RecordingSession(
        [
            _FakeResponse(200, MODES_PAYLOAD),
            _FakeResponse(200, MODE_PAYLOAD),
            _FakeResponse(200, {"mode": {**SPM_MODE, "power_on": False}}),
            _FakeResponse(200, STORAGES_PAYLOAD),
            _FakeResponse(200, {"circuit": {"id": 101}}),
        ]
    )
    panel = api.LuminPanel("192.0.2.10", GUID, "Test Panel", 456)
    client = api.LuminLocalClient(session, panel, "tok")

    assert asyncio.run(client.get_modes()) == [SPM_MODE]
    asyncio.run(client.update_mode("mode-spm", SPM_MODE))
    asyncio.run(client.toggle_mode("mode-spm", False))
    assert asyncio.run(client.get_batteries()) == [BATTERY]
    asyncio.run(client.update_circuit(101, {"protected": True}))

    urls = [(call["method"], call["url"]) for call in session.calls]
    assert urls == [
        ("GET", "https://192.0.2.10/v2/lsps/456/modes"),
        ("PUT", "https://192.0.2.10/v2/lsps/456/modes/mode-spm"),
        ("PUT", "https://192.0.2.10/v2/lsps/456/modes/mode-spm/toggle?v=off"),
        ("GET", "https://192.0.2.10/v2/lsps/456/batteries"),
        ("PUT", "https://192.0.2.10/v2/lsps/456/circuits/101"),
    ]
    assert session.calls[0]["ssl"] is not None
    assert session.calls[4]["json"] == {"protected": True}


def test_local_html_response_falls_back_to_cloud() -> None:
    session = _RecordingSession(
        [
            _FakeResponse(200, json_error=True),
            _FakeResponse(200, MODES_PAYLOAD),
        ]
    )
    panel = api.LuminPanel("192.0.2.10", GUID, "Test Panel", 456)
    client = api.LuminApiClient(
        session, "tok", [panel], use_cloud_fallback=True
    )

    modes = asyncio.run(client.get_modes(panel))
    assert modes == [SPM_MODE]
    assert len(session.calls) == 2
    assert session.calls[0]["url"].startswith("https://192.0.2.10/")
    assert session.calls[1]["url"].startswith(
        "https://api.luminsmart.com/v2/lsps/456/modes"
    )


def test_write_falls_back_to_cloud_and_raises_when_all_paths_fail() -> None:
    session = _RecordingSession(
        [
            _FakeResponse(200, json_error=True),
            _FakeResponse(200, {"mode": {**SPM_MODE, "power_on": False}}),
        ]
    )
    panel = api.LuminPanel("192.0.2.10", GUID, "Test Panel", 456)
    client = api.LuminApiClient(session, "tok", [panel], use_cloud_fallback=True)

    result = asyncio.run(client.toggle_mode(panel, "mode-spm", False))
    assert result["power_on"] is False
    assert session.calls[1]["url"].startswith("https://api.luminsmart.com/")

    offline = api.LuminApiClient(
        _RecordingSession([_FakeResponse(200, json_error=True)]),
        "tok",
        [panel],
        use_cloud_fallback=False,
    )
    with pytest.raises(api.LuminConnectionError):
        asyncio.run(offline.toggle_mode(panel, "mode-spm", True))


# ---------------------------------------------------------------------------
# Coordinator
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def pkg():
    return load(ROOT, PACKAGE)


def submodule(name):
    return importlib.import_module(f"{PACKAGE}.{name}")


class _Panel:
    def __init__(self, guid: str = GUID) -> None:
        self.guid = guid
        self.lsp_id = 456
        self.ip_address = "192.0.2.10"
        self.online = True
        self.name = "Test Panel"
        self.firmware_version = "0"
        self.circuits = []
        self.available = True


class _FakeClient:
    def __init__(
        self,
        panel: _Panel,
        circuits: list[dict] | None = None,
        modes: list[dict] | None = None,
        batteries: list[dict] | None = None,
    ) -> None:
        self.panels = {panel.guid: panel}
        self.circuits = copy.deepcopy(CIRCUITS if circuits is None else circuits)
        self.modes = copy.deepcopy([SPM_MODE] if modes is None else modes)
        self.batteries = copy.deepcopy([BATTERY] if batteries is None else batteries)
        self.mode_error: Exception | None = None
        self.battery_error: Exception | None = None
        self.calls: list[tuple] = []

    async def get_circuits(self, panel):
        return copy.deepcopy(self.circuits)

    async def get_modes(self, panel):
        if self.mode_error is not None:
            raise self.mode_error
        return copy.deepcopy(self.modes)

    async def get_batteries(self, panel):
        if self.battery_error is not None:
            raise self.battery_error
        return copy.deepcopy(self.batteries)

    async def update_mode(self, panel, mode_id, mode):
        self.calls.append(("update_mode", mode_id, copy.deepcopy(mode)))
        for index, existing in enumerate(self.modes):
            if str(existing.get("id")) == str(mode_id):
                self.modes[index] = copy.deepcopy(mode)
                break
        return copy.deepcopy(mode)

    async def toggle_mode(self, panel, mode_id, turn_on):
        self.calls.append(("toggle_mode", mode_id, turn_on))
        for index, existing in enumerate(self.modes):
            if str(existing.get("id")) == str(mode_id):
                self.modes[index] = {
                    **existing,
                    "power_on": turn_on,
                }
                return copy.deepcopy(self.modes[index])
        raise AssertionError("unknown mode")

    async def set_circuit_protected(self, panel, circuit_id, protected):
        self.calls.append(("set_circuit_protected", circuit_id, protected))
        for index, circuit in enumerate(self.circuits):
            if circuit.get("id") == circuit_id:
                self.circuits[index] = {
                    **circuit,
                    "protected": protected,
                }
                return {"circuit": copy.deepcopy(self.circuits[index])}
        raise AssertionError("unknown circuit")


def _make_coordinator(pkg, client):
    coordinator_mod = submodule("coordinator")
    coordinator = coordinator_mod.LuminDataCoordinator(
        hass=object(), client=client
    )
    panel = next(iter(client.panels.values()))
    coordinator.client.panels = {panel.guid: panel}
    return coordinator


def test_coordinator_fetches_modes_batteries_and_isolates_failures(pkg) -> None:
    panel = _Panel()
    client = _FakeClient(panel)
    coordinator = _make_coordinator(pkg, client)

    data = asyncio.run(coordinator._async_update_data())
    coordinator.data = data
    panel_data = data["panels"][GUID]
    assert panel_data["available"] is True
    assert panel_data["modes"] == [SPM_MODE]
    assert panel_data["batteries"] == [BATTERY]
    assert coordinator.get_mode(GUID, "mode-spm")["limit_power"] == 4000
    assert coordinator.get_battery(GUID, "bat-1")["state_of_charge"] == 73.5

    # A failing modes/batteries endpoint keeps cached settings and does not
    # fail the panel's circuits poll.
    client.mode_error = submodule("api").LuminConnectionError("modes down")
    client.battery_error = submodule("api").LuminAuthError("batteries 401")
    data2 = asyncio.run(coordinator._async_update_data())
    coordinator.data = data2
    panel_data2 = data2["panels"][GUID]
    assert panel_data2["available"] is True
    assert panel_data2["circuits"]
    assert panel_data2["modes"] == [SPM_MODE]
    assert panel_data2["batteries"] == [BATTERY]


def test_coordinator_reauth_required_in_modes_propagates(pkg) -> None:
    panel = _Panel()
    client = _FakeClient(panel)
    client.mode_error = submodule("api").LuminReauthRequired("dead grant")
    coordinator = _make_coordinator(pkg, client)
    auth_failed = sys.modules["homeassistant.exceptions"].ConfigEntryAuthFailed

    with pytest.raises(auth_failed):
        asyncio.run(coordinator._async_update_data())


def test_coordinator_update_cached_mode_replaces_and_appends(pkg) -> None:
    panel = _Panel()
    client = _FakeClient(panel)
    coordinator = _make_coordinator(pkg, client)
    coordinator.data = asyncio.run(coordinator._async_update_data())

    updated = {**SPM_MODE, "limit_power": 9000, "unknown_field": "kept"}
    coordinator.update_cached_mode(GUID, updated)
    assert coordinator.get_mode(GUID, "mode-spm")["limit_power"] == 9000
    assert coordinator.get_mode(GUID, "mode-spm")["unknown_field"] == "kept"

    extra = {**LEGACY_MODE}
    coordinator.update_cached_mode(GUID, extra)
    assert coordinator.get_mode(GUID, "mode-legacy")["name"] == "Off-Grid Mode"


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------

@pytest.fixture()
def env(pkg):
    """A coordinator backed by synthetic modes, circuits and a battery."""
    panel = _Panel()
    client = _FakeClient(panel)
    coordinator = _make_coordinator(pkg, client)
    coordinator.data = asyncio.run(coordinator._async_update_data())
    hass_errors = sys.modules["homeassistant.exceptions"]
    return coordinator, panel, client, hass_errors


def test_switch_reads_and_toggles_mode(env) -> None:
    coordinator, panel, client, _hass_errors = env
    switch_mod = submodule("switch")
    entity = switch_mod.LuminModeSwitch(coordinator, panel, SPM_MODE)

    assert entity.unique_id == f"lumin_{GUID}_mode_mode-spm_switch"
    assert entity.is_on is True
    attrs = entity.extra_state_attributes
    assert attrs["power_limit_w"] == 4000
    assert attrs["optional_circuits"][0]["name"] == "Load B"
    assert attrs["essential_circuits"] == [{"id": 101, "name": "Load A"}]

    asyncio.run(entity.async_turn_off())
    assert client.calls[-1] == ("toggle_mode", "mode-spm", False)
    assert entity.is_on is False

    asyncio.run(entity.async_turn_on())
    assert client.calls[-1] == ("toggle_mode", "mode-spm", True)
    assert entity.is_on is True


def test_switch_refuses_to_enable_smart_mode_without_power_limit(env) -> None:
    coordinator, panel, client, hass_errors = env
    switch_mod = submodule("switch")
    bad_mode = {**SPM_MODE, "id": "mode-zero", "limit_power": 0, "power_on": False}
    client.modes.append(copy.deepcopy(bad_mode))
    coordinator.data["panels"][GUID]["modes"].append(copy.deepcopy(bad_mode))
    entity = switch_mod.LuminModeSwitch(coordinator, panel, bad_mode)

    with pytest.raises(hass_errors.HomeAssistantError):
        asyncio.run(entity.async_turn_on())
    assert client.calls == []


def test_mode_switch_reports_api_failure_as_home_assistant_error(env) -> None:
    coordinator, panel, client, hass_errors = env
    switch_mod = submodule("switch")
    entity = switch_mod.LuminModeSwitch(coordinator, panel, SPM_MODE)

    async def _boom(*args, **kwargs):
        raise submodule("api").LuminConnectionError("offline")

    client.toggle_mode = _boom
    with pytest.raises(hass_errors.HomeAssistantError):
        asyncio.run(entity.async_turn_off())


def test_select_category_updates_mode_and_preserves_order(env) -> None:
    coordinator, panel, client, _hass_errors = env
    select_mod = submodule("select")
    circuit = next(item for item in CIRCUITS if item["id"] == 103)
    entity = select_mod.LuminCircuitCategorySelect(
        coordinator, panel, SPM_MODE, circuit
    )

    assert entity.current_option == "optional"
    assert entity.extra_state_attributes["shed_at_soc"] == 25
    assert entity.extra_state_attributes["mode_name"] == "Smart Power Mode"

    asyncio.run(entity.async_select_option("undesired"))
    assert entity.current_option == "undesired"
    call = client.calls[-1]
    assert call[0] == "update_mode"
    sent_mode = call[2]
    assert sent_mode["spm_undesired_circuit_ids"] == [103]
    assert sent_mode["spm_optional_circuit_ids"] == [102]
    assert sent_mode["spm_essential_circuit_ids"] == [101]
    assert sent_mode["unknown_field"] == {"keep": ["me"]}

    # Selecting the current category is a no-op.
    before = len(client.calls)
    asyncio.run(entity.async_select_option("undesired"))
    assert len(client.calls) == before

    # Circuit 102 moves from optional to essential, which appends to the end.
    circuit_b = next(item for item in CIRCUITS if item["id"] == 102)
    entity_b = select_mod.LuminCircuitCategorySelect(
        coordinator, panel, SPM_MODE, circuit_b
    )
    asyncio.run(entity_b.async_select_option("essential"))
    assert client.calls[-1][2]["spm_essential_circuit_ids"] == [101, 102]
    assert client.calls[-1][2]["spm_optional_circuit_ids"] == []
    assert client.calls[-1][2]["spm_undesired_circuit_ids"] == [103]


def test_power_limit_number_reads_and_writes(env) -> None:
    coordinator, panel, client, hass_errors = env
    number_mod = submodule("number")
    entity = number_mod.LuminModePowerLimitNumber(
        coordinator, panel, SPM_MODE
    )

    assert entity.native_value == 4000
    assert entity.extra_state_attributes["enabled"] is True

    asyncio.run(entity.async_set_native_value(6500))
    assert entity.native_value == 6500
    assert client.calls[-1][2]["limit_power"] == 6500
    assert client.calls[-1][2]["unknown_field"] == {"keep": ["me"]}

    before = len(client.calls)
    with pytest.raises(hass_errors.HomeAssistantError):
        asyncio.run(entity.async_set_native_value(0))
    with pytest.raises(hass_errors.HomeAssistantError):
        asyncio.run(entity.async_set_native_value(100001))
    assert len(client.calls) == before


def test_shed_soc_number_defaults_and_writes(env) -> None:
    coordinator, panel, client, hass_errors = env
    number_mod = submodule("number")
    circuit_a = next(item for item in CIRCUITS if item["id"] == 101)
    circuit_b = next(item for item in CIRCUITS if item["id"] == 102)
    entity_a = number_mod.LuminCircuitShedSocNumber(
        coordinator, panel, SPM_MODE, circuit_a
    )
    entity_b = number_mod.LuminCircuitShedSocNumber(
        coordinator, panel, SPM_MODE, circuit_b
    )

    assert entity_a.native_value == 50.0
    assert entity_a.extra_state_attributes["explicitly_set"] is False
    assert entity_b.native_value == 40.0
    assert entity_b.extra_state_attributes["explicitly_set"] is True

    asyncio.run(entity_a.async_set_native_value(35))
    assert entity_a.native_value == 35.0
    thresholds = client.calls[-1][2]["sem_shed_thresholds"]
    assert thresholds == {"102": 40, "103": 25, "101": 35}
    assert client.calls[-1][2]["unknown_field"] == {"keep": ["me"]}

    with pytest.raises(hass_errors.HomeAssistantError):
        asyncio.run(entity_a.async_set_native_value(101))


def test_protected_switch_and_legacy_summary(env) -> None:
    coordinator, panel, client, _hass_errors = env
    client.modes.append(copy.deepcopy(LEGACY_MODE))
    coordinator.data["panels"][GUID]["modes"].append(copy.deepcopy(LEGACY_MODE))

    switch_mod = submodule("switch")
    circuit = next(item for item in CIRCUITS if item["id"] == 101)
    protected = switch_mod.LuminCircuitProtectedSwitch(
        coordinator, panel, circuit
    )
    assert protected.is_on is False
    asyncio.run(protected.async_turn_on())
    assert client.calls[-1] == ("set_circuit_protected", 101, True)
    assert protected.is_on is True

    sensor_mod = submodule("sensor")
    sensor = sensor_mod.LuminModeStatusSensor(coordinator, panel, LEGACY_MODE)
    assert sensor.native_value == "active"
    attrs = sensor.extra_state_attributes
    assert attrs["off_grid_mode"] is True
    assert attrs["protected_circuits"] == [
        {"id": 101, "name": "Load A"},
        {"id": 102, "name": "Load B"},
    ]
    assert attrs["shed_circuits"] == [{"id": 103, "name": "Load C"}]


def test_mode_status_sensor_and_active_binary_sensor(env) -> None:
    coordinator, panel, _client, _hass_errors = env
    sensor_mod = submodule("sensor")
    binary_mod = submodule("binary_sensor")

    sensor = sensor_mod.LuminModeStatusSensor(coordinator, panel, SPM_MODE)
    assert sensor.native_value == "inactive"
    assert sensor.extra_state_attributes["optional_circuits"][1] == {
        "id": 103,
        "name": "Load C",
        "priority": 2,
        "shed_at_soc": 25,
    }

    active_sensor = binary_mod.LuminModeActive(coordinator, panel, SPM_MODE)
    assert active_sensor.is_on is False
    assert active_sensor.extra_state_attributes["mode_id"] == "mode-spm"

    # Flip active in the cached mode and verify both entities track it.
    active_mode = {**SPM_MODE, "active": True}
    coordinator.update_cached_mode(GUID, active_mode)
    assert sensor.native_value == "active"
    assert active_sensor.is_on is True


def test_battery_soc_sensor(env) -> None:
    coordinator, panel, _client, _hass_errors = env
    sensor_mod = submodule("sensor")
    sensor = sensor_mod.LuminBatterySocSensor(coordinator, panel, BATTERY)

    assert sensor.native_value == 73.5
    attrs = sensor.extra_state_attributes
    assert attrs["label"] == "VendorBattery"
    assert attrs["integration_name"] == "VendorBattery"
    assert attrs["integration_status"] == "connected"
    assert attrs["capacity_wh"] == 10000
    assert attrs["energy_available_wh"] == 7350.0


def test_entities_expose_dashboard_discovery_metadata(env) -> None:
    coordinator, panel, _client, _hass_errors = env
    sensor_mod = submodule("sensor")
    switch_mod = submodule("switch")
    select_mod = submodule("select")
    number_mod = submodule("number")
    binary_mod = submodule("binary_sensor")
    circuit_a = next(item for item in CIRCUITS if item["id"] == 101)
    circuit_b = next(item for item in CIRCUITS if item["id"] == 102)

    mode_status = sensor_mod.LuminModeStatusSensor(
        coordinator, panel, SPM_MODE
    )
    attrs = mode_status.extra_state_attributes
    assert attrs["lumin_kind"] == "mode_status"
    assert attrs["panel_name"] == "Test Panel"
    assert attrs["panel_guid"] == GUID
    assert attrs["lsp_id"] == 1

    mode_switch = switch_mod.LuminModeSwitch(coordinator, panel, SPM_MODE)
    attrs = mode_switch.extra_state_attributes
    assert attrs["lumin_kind"] == "mode_switch"
    assert attrs["panel_name"] == "Test Panel"
    assert attrs["mode_name"] == "Smart Power Mode"

    power_limit = number_mod.LuminModePowerLimitNumber(
        coordinator, panel, SPM_MODE
    )
    attrs = power_limit.extra_state_attributes
    assert attrs["lumin_kind"] == "mode_power_limit"
    assert attrs["panel_name"] == "Test Panel"
    assert attrs["lsp_id"] == 1

    category = select_mod.LuminCircuitCategorySelect(
        coordinator, panel, SPM_MODE, circuit_b
    )
    attrs = category.extra_state_attributes
    assert attrs["lumin_kind"] == "circuit_off_grid_category"
    assert attrs["panel_name"] == "Test Panel"
    assert attrs["panel_guid"] == GUID
    assert attrs["circuit_id"] == 102
    assert attrs["circuit_name"] == "Load B"

    shed_soc = number_mod.LuminCircuitShedSocNumber(
        coordinator, panel, SPM_MODE, circuit_a
    )
    attrs = shed_soc.extra_state_attributes
    assert attrs["lumin_kind"] == "circuit_off_grid_shed_soc"
    assert attrs["panel_name"] == "Test Panel"
    assert attrs["circuit_id"] == 101
    assert attrs["circuit_name"] == "Load A"

    relay = switch_mod.LuminCircuitSwitch(coordinator, panel, circuit_a)
    attrs = relay.extra_state_attributes
    assert attrs["lumin_kind"] == "circuit_switch"
    assert attrs["panel_name"] == "Test Panel"
    assert attrs["circuit_id"] == 101
    assert attrs["circuit_name"] == "Load A"
    assert attrs["lsp_id"] == 456

    protected = switch_mod.LuminCircuitProtectedSwitch(
        coordinator, panel, circuit_a
    )
    attrs = protected.extra_state_attributes
    assert attrs["lumin_kind"] == "circuit_off_grid_protected"
    assert attrs["circuit_id"] == 101
    assert attrs["panel_name"] == "Test Panel"

    power_sensor = sensor_mod.LuminCircuitPowerSensor(
        coordinator, panel, circuit_a
    )
    attrs = power_sensor.extra_state_attributes
    assert attrs["lumin_kind"] == "circuit_power"
    assert attrs["panel_name"] == "Test Panel"
    assert attrs["panel_guid"] == GUID
    assert attrs["circuit_id"] == 101
    assert attrs["circuit_name"] == "Load A"
    assert attrs["lsp_id"] == 456

    total_power = sensor_mod.LuminPanelTotalPowerSensor(coordinator, panel)
    attrs = total_power.extra_state_attributes
    assert attrs["lumin_kind"] == "panel_total_power"
    assert attrs["panel_name"] == "Test Panel"
    assert attrs["lsp_id"] == 456

    battery_sensor = sensor_mod.LuminBatterySocSensor(
        coordinator, panel, BATTERY
    )
    attrs = battery_sensor.extra_state_attributes
    assert attrs["lumin_kind"] == "battery_soc"
    assert attrs["panel_name"] == "Test Panel"

    mode_active = binary_mod.LuminModeActive(
        coordinator, panel, SPM_MODE
    )
    attrs = mode_active.extra_state_attributes
    assert attrs["lumin_kind"] == "mode_active"
    assert attrs["panel_name"] == "Test Panel"
    assert attrs["lsp_id"] == 1

    connectivity = binary_mod.LuminPanelConnectivity(coordinator, panel)
    attrs = connectivity.extra_state_attributes
    assert attrs["lumin_kind"] == "panel_connectivity"
    assert attrs["panel_name"] == "Test Panel"
    assert attrs["lsp_id"] == 456


def test_shed_soc_entities_created_without_batteries_or_thresholds(pkg) -> None:
    panel = _Panel()
    bare_mode = {
        key: value
        for key, value in SPM_MODE.items()
        if key != "sem_shed_thresholds"
    }
    client = _FakeClient(panel, modes=[bare_mode], batteries=[])
    coordinator = _make_coordinator(pkg, client)
    coordinator.data = asyncio.run(coordinator._async_update_data())
    assert coordinator.get_batteries(GUID) == []
    assert "sem_shed_thresholds" not in coordinator.get_mode(GUID, "mode-spm")

    entry = sys.modules["homeassistant.config_entries"].ConfigEntry()
    entry.runtime_data = coordinator

    number_entities: list = []
    asyncio.run(
        submodule("number").async_setup_entry(
            object(), entry, number_entities.extend
        )
    )
    by_id = {entity.unique_id: entity for entity in number_entities}
    # Controllable non-main non-hidden circuits 101, 102, 103 only.
    for circuit_id in (101, 102, 103):
        assert (
            f"lumin_{GUID}_{circuit_id}_off_grid_shed_soc_mode-spm" in by_id
        )
    assert f"lumin_{GUID}_100_off_grid_shed_soc_mode-spm" not in by_id
    assert f"lumin_{GUID}_104_off_grid_shed_soc_mode-spm" not in by_id
    assert f"lumin_{GUID}_mode_mode-spm_power_limit" in by_id

    shed_entity = by_id[f"lumin_{GUID}_101_off_grid_shed_soc_mode-spm"]
    assert shed_entity.native_value == 50.0
    assert shed_entity.extra_state_attributes["explicitly_set"] is False
    assert shed_entity.extra_state_attributes["default_soc"] == 50

    # Select still reads the existing category on the same bare mode.
    select_entities: list = []
    asyncio.run(
        submodule("select").async_setup_entry(
            object(), entry, select_entities.extend
        )
    )
    select_by_id = {entity.unique_id: entity for entity in select_entities}
    select_entity = select_by_id[
        f"lumin_{GUID}_102_off_grid_category_mode-spm"
    ]
    assert select_entity.current_option == "optional"

    asyncio.run(shed_entity.async_set_native_value(35))
    assert shed_entity.native_value == 35.0
    assert shed_entity.extra_state_attributes["explicitly_set"] is True
    sent_mode = client.calls[-1][2]
    assert sent_mode["sem_shed_thresholds"] == {"101": 35}
    assert sent_mode["spm_essential_circuit_ids"] == [101]
    assert sent_mode["spm_optional_circuit_ids"] == [102, 103]
    assert sent_mode["unknown_field"] == {"keep": ["me"]}
    assert "sem_shed_thresholds" not in bare_mode


def test_platform_setups_create_new_entities(pkg, env) -> None:
    coordinator, _panel, client, _hass_errors = env
    client.modes.append(copy.deepcopy(LEGACY_MODE))
    coordinator.data["panels"][GUID]["modes"].append(copy.deepcopy(LEGACY_MODE))

    entry = sys.modules["homeassistant.config_entries"].ConfigEntry()
    entry.runtime_data = coordinator

    switch_entities: list = []
    asyncio.run(
        submodule("switch").async_setup_entry(
            object(), entry, switch_entities.extend
        )
    )
    switch_ids = {entity.unique_id for entity in switch_entities}
    assert f"lumin_{GUID}_mode_mode-spm_switch" in switch_ids
    assert f"lumin_{GUID}_mode_mode-legacy_switch" in switch_ids
    assert f"lumin_{GUID}_101_off_grid_protected" in switch_ids

    sensor_entities: list = []
    asyncio.run(
        submodule("sensor").async_setup_entry(
            object(), entry, sensor_entities.extend
        )
    )
    sensor_ids = {entity.unique_id for entity in sensor_entities}
    assert f"lumin_{GUID}_mode_mode-spm_status" in sensor_ids
    assert f"lumin_{GUID}_battery_bat-1_soc" in sensor_ids

    binary_entities: list = []
    asyncio.run(
        submodule("binary_sensor").async_setup_entry(
            object(), entry, binary_entities.extend
        )
    )
    binary_ids = {entity.unique_id for entity in binary_entities}
    assert f"lumin_{GUID}_mode_mode-spm_active" in binary_ids

    select_entities: list = []
    asyncio.run(
        submodule("select").async_setup_entry(
            object(), entry, select_entities.extend
        )
    )
    select_ids = {entity.unique_id for entity in select_entities}
    assert f"lumin_{GUID}_101_off_grid_category_mode-spm" in select_ids

    number_entities: list = []
    asyncio.run(
        submodule("number").async_setup_entry(
            object(), entry, number_entities.extend
        )
    )
    number_ids = {entity.unique_id for entity in number_entities}
    assert f"lumin_{GUID}_mode_mode-spm_power_limit" in number_ids
    assert f"lumin_{GUID}_101_off_grid_shed_soc_mode-spm" in number_ids
