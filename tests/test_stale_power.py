"""Stale WebSocket readings and integration-interval correctness.

FIXTURE PROVENANCE — READ THIS BEFORE CHANGING A NUMBER
======================================================
Everything here is **synthetic**. It is not captured from a panel and it does
not describe any installation. A real panel whose WebSocket has stalled cannot
be replayed from a captured snapshot, because the defect is about *time*: the
last value must stop counting once it is old. The synthetic panel therefore
exists to drive the clock, and the numbers (a 2200 W main + a 68 W paired leg =
2268 W, the frozen figure from the real incident) are chosen to be obvious,
not authoritative. The captured-panel golden parity lives in
`test_pair_power_real_panel.py`; the installation-independent formulas live in
`test_pair_power.py`.

`_Clock` replaces the `time` module inside `coordinator` and `sensor`, so every
staleness threshold and integration interval below is exact rather than racy.

Loads the real modules with Home Assistant stubbed (see `fixtures/ha_stub.py`).
"""

import asyncio
import importlib
import pathlib
import types

import pytest
from fixtures.ha_stub import load

GUID = "TEST-GUID"
PACKAGE = "lumin_stale_under_test"


def submodule(name):
    return importlib.import_module(f"{PACKAGE}.{name}")


@pytest.fixture(scope="module")
def pkg():
    root = pathlib.Path(__file__).resolve().parents[1]
    return load(root, PACKAGE)


class _Clock:
    """Controllable monotonic clock."""

    def __init__(self, now=1000.0):
        self.now = now

    def monotonic(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


@pytest.fixture()
def clock(pkg, monkeypatch):
    """Replace `time` in both modules with a clock the test controls."""
    fake = _Clock()
    monkeypatch.setattr(submodule("coordinator"), "time", fake)
    monkeypatch.setattr(submodule("sensor"), "time", fake)
    return fake


class _Panel:
    """Panel stand-in with only the attributes the platforms read."""

    def __init__(self, guid=GUID):
        self.guid = guid
        self.lsp_id = 1
        self.ip_address = "127.0.0.1"
        self.online = True
        self.name = "Test Panel"
        self.firmware_version = "0"
        self.circuits = []
        self.available = True


# --------------------------------------------------------------------------
# Synthetic panel
#
# 101 is the main metering CT and 102 its paired leg (so the panel total is
# their sum, like a real split-phase main). 103 is an ordinary branch circuit.
# 104 is a hidden circuit, the shape of a panel-internal auxiliary CT.
# --------------------------------------------------------------------------

MAIN_CIRCUIT = {
    "id": 101,
    "num": 1,
    "name": "Main",
    "main": True,
    "hidden": False,
    "pair": {"id": 102},
    "multiplier": 1,
    "max_power": 0,
}
BRANCH_CIRCUIT = {
    "id": 103,
    "num": 3,
    "name": "Branch",
    "main": False,
    "hidden": False,
    "pair": None,
    "multiplier": -1,
    "max_power": 0,
}
HIDDEN_CIRCUIT = {
    "id": 104,
    "num": 4,
    "name": "Auxiliary CT",
    "main": False,
    "hidden": True,
    "pair": None,
    "multiplier": -1,
    "max_power": 0,
}

READINGS = {"101": 2200.0, "102": 68.0, "103": 100.0, "104": 7.0}
PANEL_TOTAL_W = 2268.0


def circuits_with_main():
    return [MAIN_CIRCUIT, BRANCH_CIRCUIT, HIDDEN_CIRCUIT]


def circuits_without_main():
    return [BRANCH_CIRCUIT, HIDDEN_CIRCUIT]


def make_coordinator(pkg):
    return submodule("coordinator").LuminDataCoordinator(hass=object(), client=None)


def prime(coordinator, circuits, readings, now):
    """Give the coordinator cached circuits and readings that arrived at `now`."""
    coordinator.data = {
        "panels": {GUID: {"circuits": circuits, "available": True}}
    }
    coordinator.client = types.SimpleNamespace(panels={GUID: _Panel(GUID)})
    coordinator._live_power = dict(readings)
    coordinator._live_power_at = {
        str(circuit_id): now for circuit_id in readings
    }
    coordinator._rebuild_pair_map(circuits)
    return coordinator


def fresh_panel(pkg, clock, readings=None, circuits=None):
    return prime(
        make_coordinator(pkg),
        circuits if circuits is not None else circuits_with_main(),
        READINGS if readings is None else readings,
        clock.now,
    )


# --------------------------------------------------------------------------
# 1. A reading is only usable while it is recent
# --------------------------------------------------------------------------


def test_power_readings_record_their_arrival_time(pkg, clock):
    coordinator = make_coordinator(pkg)

    coordinator._handle_power_readings({"101": 1.0, "102": 2.0})

    assert coordinator._live_power_at == {"101": clock.now, "102": clock.now}


def test_fresh_reading_returns_the_value(pkg, clock):
    coordinator = fresh_panel(pkg, clock)

    assert coordinator._own_power(101) == pytest.approx(2200.0)
    assert coordinator.get_live_power(101) == pytest.approx(PANEL_TOTAL_W)


def test_reading_goes_unknown_after_the_threshold(pkg, clock):
    coordinator = fresh_panel(pkg, clock)
    threshold = submodule("coordinator").POWER_READING_STALE_SECONDS

    # Exactly at the threshold it is still current; "older than" is what fails.
    clock.advance(threshold)
    assert coordinator._own_power(101) == pytest.approx(2200.0)

    clock.advance(1)
    assert coordinator._own_power(101) is None
    assert coordinator.get_live_power(101) is None


def test_a_stale_paired_leg_drops_out_of_the_sum(pkg, clock):
    coordinator = fresh_panel(pkg, clock)
    threshold = submodule("coordinator").POWER_READING_STALE_SECONDS

    # Only the main keeps reporting: the pair leg's old value must not be added.
    clock.advance(threshold + 1)
    coordinator._handle_power_readings({"101": 2100.0})

    assert coordinator.get_live_power(101) == pytest.approx(2100.0)


# --------------------------------------------------------------------------
# 2. Panel freshness
# --------------------------------------------------------------------------


def test_panel_is_fresh_while_the_main_reports(pkg, clock):
    coordinator = fresh_panel(pkg, clock)

    assert coordinator.panel_is_fresh(GUID) is True


def test_panel_goes_stale_when_the_main_stops(pkg, clock):
    coordinator = fresh_panel(pkg, clock)
    threshold = submodule("coordinator").POWER_READING_STALE_SECONDS

    clock.advance(threshold + 1)

    assert coordinator.panel_is_fresh(GUID) is False


def test_a_fresh_branch_does_not_mask_a_dead_main(pkg, clock):
    """The exact incident: some ids keep arriving, the main does not."""
    coordinator = fresh_panel(pkg, clock)
    threshold = submodule("coordinator").POWER_READING_STALE_SECONDS
    clock.advance(threshold + 1)

    coordinator._handle_power_readings({"103": 120.0})

    assert coordinator.get_live_power(103) == pytest.approx(120.0)
    assert coordinator.panel_is_fresh(GUID) is False


def test_a_dead_main_pair_leg_makes_the_panel_stale(pkg, clock):
    """The total sums the main and its leg, so a stale leg understates it."""
    coordinator = fresh_panel(pkg, clock)
    threshold = submodule("coordinator").POWER_READING_STALE_SECONDS
    clock.advance(threshold + 1)

    coordinator._handle_power_readings({"101": 2210.0})

    assert coordinator.panel_is_fresh(GUID) is False


def test_a_main_pair_leg_that_never_reported_is_not_stale(pkg, clock):
    """No CT on the leg means it contributes 0 W, not that the panel is dead."""
    coordinator = fresh_panel(
        pkg, clock, readings={"101": 2200.0, "103": 100.0, "104": 7.0}
    )

    assert coordinator.panel_is_fresh(GUID) is True


def test_panel_without_main_is_fresh_while_its_circuits_report(pkg, clock):
    coordinator = fresh_panel(pkg, clock, circuits=circuits_without_main())
    threshold = submodule("coordinator").POWER_READING_STALE_SECONDS

    assert coordinator.panel_is_fresh(GUID) is True

    clock.advance(threshold + 1)
    assert coordinator.panel_is_fresh(GUID) is False


def test_panel_that_never_reported_is_not_fresh(pkg, clock):
    coordinator = fresh_panel(pkg, clock, readings={})

    assert coordinator.panel_is_fresh(GUID) is False


def test_main_tile_is_unknown_when_the_stream_is_stale(pkg, clock):
    coordinator = fresh_panel(pkg, clock)
    threshold = submodule("coordinator").POWER_READING_STALE_SECONDS

    assert coordinator.get_circuit_power(GUID, 101) == pytest.approx(
        coordinator.get_everything_else(GUID)
    )

    clock.advance(threshold + 1)
    assert coordinator.get_circuit_power(GUID, 101) is None


# --------------------------------------------------------------------------
# 3. Panel total entities stop reporting a frozen number
# --------------------------------------------------------------------------


def test_total_power_entity_is_unavailable_when_stale(pkg, clock):
    coordinator = fresh_panel(pkg, clock)
    sensor = submodule("sensor")
    entity = sensor.LuminPanelTotalPowerSensor(coordinator, _Panel())
    threshold = submodule("coordinator").POWER_READING_STALE_SECONDS

    entity._handle_coordinator_update()
    assert entity._attr_native_value == PANEL_TOTAL_W
    assert entity.available is True

    clock.advance(threshold + 1)
    entity._handle_coordinator_update()
    assert entity._attr_native_value is None
    assert entity.available is False


# --------------------------------------------------------------------------
# 4. Energy does not accrue for a dead stream, and the gap is not back-filled
# --------------------------------------------------------------------------


def _panel_energy(pkg, coordinator):
    return submodule("sensor").LuminPanelTotalEnergySensor(coordinator, _Panel())


def test_total_energy_stops_accruing_while_stale(pkg, clock):
    coordinator = fresh_panel(pkg, clock)
    entity = _panel_energy(pkg, coordinator)

    entity._handle_coordinator_update()  # baseline only

    clock.advance(60)
    coordinator._handle_power_readings(READINGS)
    entity._handle_coordinator_update()
    accrued = entity._total_energy
    assert accrued == pytest.approx(PANEL_TOTAL_W * 60 / 3600 / 1000)

    # The panel's stream goes quiet for 17 minutes. The other panel's traffic
    # keeps calling this handler; none of it may add energy here.
    clock.advance(17 * 60)
    entity._handle_coordinator_update()

    assert entity._total_energy == pytest.approx(accrued)
    assert entity._last_update is None
    assert entity._last_total_power is None
    assert entity.available is False


def test_total_energy_does_not_back_fill_the_gap_on_recovery(pkg, clock):
    coordinator = fresh_panel(pkg, clock)
    entity = _panel_energy(pkg, coordinator)

    entity._handle_coordinator_update()
    clock.advance(60)
    coordinator._handle_power_readings(READINGS)
    entity._handle_coordinator_update()
    accrued = entity._total_energy

    # Stall and recover.
    clock.advance(17 * 60)
    entity._handle_coordinator_update()
    coordinator._handle_power_readings(READINGS)
    entity._handle_coordinator_update()  # recovery: new baseline, no energy

    assert entity._total_energy == pytest.approx(accrued)
    assert entity._last_update == clock.now

    # Only the interval after recovery counts.
    clock.advance(60)
    coordinator._handle_power_readings(READINGS)
    entity._handle_coordinator_update()

    expected = accrued + PANEL_TOTAL_W * 60 / 3600 / 1000
    assert entity._total_energy == pytest.approx(expected)
    assert entity._last_update == clock.now


def test_oversized_interval_is_skipped(pkg, clock):
    coordinator = fresh_panel(pkg, clock)
    entity = _panel_energy(pkg, coordinator)
    sensor = submodule("sensor")
    cap = sensor.MAX_INTEGRATION_INTERVAL_SECONDS

    entity._handle_coordinator_update()

    # Readings are current, but the callback itself was late: the interval is
    # too long to average one value across, so nothing is integrated.
    clock.advance(cap + 1)
    coordinator._handle_power_readings(READINGS)
    entity._handle_coordinator_update()
    assert entity._total_energy == pytest.approx(0.0)

    # The baseline advanced, so the next normal interval is integrated.
    clock.advance(60)
    coordinator._handle_power_readings(READINGS)
    entity._handle_coordinator_update()
    assert entity._total_energy == pytest.approx(
        PANEL_TOTAL_W * 60 / 3600 / 1000
    )


def test_total_energy_clamps_a_negative_average(pkg, clock):
    """D5: a negative average is clamped explicitly, not silently discarded."""
    coordinator = fresh_panel(
        pkg, clock, readings={"101": -100.0, "102": 0.0, "103": 0.0, "104": 0.0}
    )
    entity = _panel_energy(pkg, coordinator)

    entity._handle_coordinator_update()
    clock.advance(60)
    coordinator._handle_power_readings({"101": 100.0})
    entity._handle_coordinator_update()

    # avg(-100, 100) == 0 -> clamped to 0, nothing added, but the clock advances.
    assert entity._total_energy == pytest.approx(0.0)
    assert entity._last_update == clock.now


# --------------------------------------------------------------------------
# 5. Per-circuit energy: same guards, plus the negative-sample clock fix
# --------------------------------------------------------------------------


def test_circuit_energy_skips_a_stale_reading(pkg, clock):
    coordinator = fresh_panel(pkg, clock)
    entity = submodule("sensor").LuminCircuitEnergySensor(
        coordinator, _Panel(), BRANCH_CIRCUIT
    )
    threshold = submodule("coordinator").POWER_READING_STALE_SECONDS

    entity._handle_coordinator_update()
    clock.advance(threshold + 1)
    entity._handle_coordinator_update()

    assert entity._total_energy == pytest.approx(0.0)
    assert entity._last_update is None
    assert entity._last_power is None


def test_negative_sample_advances_the_baseline_and_clamps(pkg, clock):
    """D3: a negative leg reading must not freeze the integrator clock."""
    coordinator = fresh_panel(pkg, clock)
    entity = submodule("sensor").LuminCircuitEnergySensor(
        coordinator, _Panel(), BRANCH_CIRCUIT
    )

    entity._handle_coordinator_update()  # baseline at 100 W

    clock.advance(10)
    coordinator._handle_power_readings({"103": -5.0})
    entity._handle_coordinator_update()

    # Trapezoid with the sample clamped to 0: avg(100, 0) over 10 s.
    assert entity._total_energy == pytest.approx(50.0 * 10 / 3600 / 1000)
    assert entity._last_power == pytest.approx(-5.0)
    assert entity._last_update == clock.now  # the clock advanced

    clock.advance(10)
    coordinator._handle_power_readings({"103": 100.0})
    entity._handle_coordinator_update()

    # The pre-fix bug integrated this 20 s interval at the old 100 W value.
    expected = (50.0 * 10 + 50.0 * 10) / 3600 / 1000
    assert entity._total_energy == pytest.approx(expected)


# --------------------------------------------------------------------------
# 6. Hidden circuits: registered but disabled by default
# --------------------------------------------------------------------------


def test_hidden_circuits_are_disabled_by_default(pkg, clock):
    coordinator = fresh_panel(pkg, clock)
    sensor = submodule("sensor")
    created = []
    entry = types.SimpleNamespace(runtime_data=coordinator)

    asyncio.run(sensor.async_setup_entry(object(), entry, created.extend))
    by_id = {entity._attr_unique_id: entity for entity in created}

    # Still created (non-destructive), just off until a user asks for them.
    for suffix in ("power", "energy"):
        hidden = by_id[f"lumin_{GUID}_104_{suffix}"]
        assert hidden._attr_entity_registry_enabled_default is False
        assert by_id[f"lumin_{GUID}_103_{suffix}"]._attr_entity_registry_enabled_default


def test_hidden_circuit_is_excluded_from_the_energy_dashboard_list(pkg, clock):
    """The reason for disabling: hidden circuits are not real loads."""
    coordinator = fresh_panel(pkg, clock)
    sensor = submodule("sensor")
    created = []
    entry = types.SimpleNamespace(runtime_data=coordinator)

    asyncio.run(sensor.async_setup_entry(object(), entry, created.extend))
    enabled_energy = {
        entity._attr_unique_id
        for entity in created
        if getattr(entity, "_attr_entity_registry_enabled_default", True)
        and entity._attr_unique_id.endswith("_energy")
    }

    assert f"lumin_{GUID}_104_energy" not in enabled_energy
    assert f"lumin_{GUID}_101_energy" in enabled_energy
