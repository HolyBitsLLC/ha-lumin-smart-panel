"""Synthetic Lumin panel payload: schema and structure only, no site data.

SYNTHETIC — NOT A CAPTURED PAYLOAD
==================================
This module is a **synthetic** fixture. It was built by hand to mirror the
*shape* of a real Lumin panel's circuit-metadata payload and its WebSocket
power-readings payload — the same field names, types and cardinality — so the
tests exercise the real aggregation math. It is **not** a capture from any
panel, and every circuit id, panel id, name, colour and reading below is
invented.

Do **not** replace it with real captured data "for realism". This repository is
public, and ``rules/12-no-site-pii-in-public-repos.md`` forbids real place,
room and circuit names, panel and circuit identifiers, MAC-derived ids, and
derived facts about a real installation (whole-home load, usage patterns,
topology) in a public repository. A real panel's payload is site data even when
it "looks harmless": the load profile and the topology conclusion leak just as
surely as an identifier. If a test needs an arrangement this fixture does not
have, add another clearly-synthetic fixture instead of a capture.

WHAT IS PRESERVED (the structural properties the tests assert)
=============================================================
- 14 circuit objects.
- 16 streamed reading ids.
- Exactly 2 paired circuits, and both pair targets are absent from the circuit
  list: ``9000014`` (paired by main ``9000013``) and ``9000016`` (paired by
  ``9000015``). A two-pole load is reported as one leg per circuit and reunited
  through ``pair``, so an integration that ignores ``pair`` sees each leg as an
  unrelated load and shows half the true draw. See ``PAIR_LEG_IDS``.
- One ``main: true`` circuit with ``multiplier: 1``.
- Hidden circuits, one of them paired.

``READINGS`` is internally consistent (``power == voltage * current *
power_factor``, rounded to the stored precision) with plausible line-to-neutral
voltages (~120 V) and invented currents. It is deliberately not a measurement of
any house and does not reproduce a real demand curve.

The three site-chosen labels that a real payload carried are generic
placeholders here: ``Circuit Example A/B/C``. The ``Line N`` names are the
vendor's defaults and are not identifying.

GOLDEN VALUES
=============
``GOLDEN`` holds the four figures Lumin's own formulas produce from this exact
synthetic snapshot. They pin the formula so a refactor cannot silently drift
back to double-counting, and they say nothing about any installation.
"""

PANEL_LSP_ID = 900001

CIRCUITS = [
    {'id': 9000001, 'lsp_id': 0, 'num': 1, 'name': 'Line 1', 'line': {'id': 9000001, 'num': 1, 'guid': '<redacted-mac>'}, 'pair': None, 'schedules': None, 'type_id': 100, 'phase': -1, 'index': 1, 'controllable': True, 'main': False, 'protected': False, 'power_on': True, 'manual_on': True, 'multiplier': -1, 'color': '#112233', 'active': False, 'max_power': 0, 'locked': False, 'hidden': False, 'metadata': None, 'spm_monitor': True, 'spm_monitor_idx': 5, 'spm_control_pref': 'essential', 'spm_ctl_idx': 13, 'sem_shed_threshold': None},
    {'id': 9000002, 'lsp_id': 0, 'num': 2, 'name': 'Line 2', 'line': {'id': 9000002, 'num': 2, 'guid': '<redacted-mac>'}, 'pair': None, 'schedules': None, 'type_id': 100, 'phase': -1, 'index': 2, 'controllable': True, 'main': False, 'protected': False, 'power_on': True, 'manual_on': True, 'multiplier': -1, 'color': '#223344', 'active': False, 'max_power': 0, 'locked': False, 'hidden': False, 'metadata': None, 'spm_monitor': True, 'spm_monitor_idx': 6, 'spm_control_pref': 'essential', 'spm_ctl_idx': 12, 'sem_shed_threshold': None},
    {'id': 9000003, 'lsp_id': 0, 'num': 3, 'name': 'Line 3', 'line': {'id': 9000003, 'num': 3, 'guid': '<redacted-mac>'}, 'pair': None, 'schedules': None, 'type_id': 100, 'phase': 1, 'index': 3, 'controllable': True, 'main': False, 'protected': False, 'power_on': True, 'manual_on': True, 'multiplier': -1, 'color': '#334455', 'active': False, 'max_power': 0, 'locked': False, 'hidden': False, 'metadata': None, 'spm_monitor': True, 'spm_monitor_idx': 1, 'spm_control_pref': 'essential', 'spm_ctl_idx': 11, 'sem_shed_threshold': None},
    {'id': 9000004, 'lsp_id': 0, 'num': 4, 'name': 'Line 4', 'line': {'id': 9000004, 'num': 4, 'guid': '<redacted-mac>'}, 'pair': None, 'schedules': None, 'type_id': 100, 'phase': 1, 'index': 4, 'controllable': True, 'main': False, 'protected': False, 'power_on': True, 'manual_on': True, 'multiplier': -1, 'color': '#445566', 'active': False, 'max_power': 0, 'locked': False, 'hidden': False, 'metadata': None, 'spm_monitor': True, 'spm_monitor_idx': 4, 'spm_control_pref': 'essential', 'spm_ctl_idx': 10, 'sem_shed_threshold': None},
    {'id': 9000005, 'lsp_id': 0, 'num': 5, 'name': 'Circuit Example A', 'line': {'id': 9000005, 'num': 5, 'guid': '<redacted-mac>'}, 'pair': None, 'schedules': None, 'type_id': 100, 'phase': 0, 'index': 5, 'controllable': True, 'main': False, 'protected': False, 'power_on': True, 'manual_on': True, 'multiplier': -1, 'color': '#556677', 'active': False, 'max_power': 0, 'locked': False, 'hidden': False, 'metadata': None, 'spm_monitor': False, 'spm_monitor_idx': 0, 'spm_control_pref': 'essential', 'spm_ctl_idx': 9, 'sem_shed_threshold': None},
    {'id': 9000006, 'lsp_id': 0, 'num': 6, 'name': 'Line 6', 'line': {'id': 9000006, 'num': 6, 'guid': '<redacted-mac>'}, 'pair': None, 'schedules': None, 'type_id': 100, 'phase': -1, 'index': 6, 'controllable': True, 'main': False, 'protected': False, 'power_on': True, 'manual_on': True, 'multiplier': -1, 'color': '#667788', 'active': False, 'max_power': 0, 'locked': False, 'hidden': False, 'metadata': None, 'spm_monitor': True, 'spm_monitor_idx': 3, 'spm_control_pref': 'essential', 'spm_ctl_idx': 8, 'sem_shed_threshold': None},
    {'id': 9000007, 'lsp_id': 0, 'num': 7, 'name': 'Line 7', 'line': {'id': 9000007, 'num': 7, 'guid': '<redacted-mac>'}, 'pair': None, 'schedules': None, 'type_id': 100, 'phase': -1, 'index': 7, 'controllable': True, 'main': False, 'protected': False, 'power_on': True, 'manual_on': True, 'multiplier': -1, 'color': '#778899', 'active': False, 'max_power': 0, 'locked': False, 'hidden': False, 'metadata': None, 'spm_monitor': True, 'spm_monitor_idx': 7, 'spm_control_pref': 'essential', 'spm_ctl_idx': 7, 'sem_shed_threshold': None},
    {'id': 9000008, 'lsp_id': 0, 'num': 8, 'name': 'Line 8', 'line': {'id': 9000008, 'num': 8, 'guid': '<redacted-mac>'}, 'pair': None, 'schedules': None, 'type_id': 100, 'phase': -1, 'index': 8, 'controllable': True, 'main': False, 'protected': False, 'power_on': True, 'manual_on': True, 'multiplier': -1, 'color': '#8899aa', 'active': False, 'max_power': 0, 'locked': False, 'hidden': False, 'metadata': None, 'spm_monitor': True, 'spm_monitor_idx': 2, 'spm_control_pref': 'essential', 'spm_ctl_idx': 6, 'sem_shed_threshold': None},
    {'id': 9000009, 'lsp_id': 0, 'num': 9, 'name': 'Line 9', 'line': {'id': 9000009, 'num': 9, 'guid': '<redacted-mac>'}, 'pair': None, 'schedules': None, 'type_id': 100, 'phase': -1, 'index': 9, 'controllable': True, 'main': False, 'protected': False, 'power_on': True, 'manual_on': True, 'multiplier': -1, 'color': '#99aabb', 'active': False, 'max_power': 0, 'locked': False, 'hidden': False, 'metadata': None, 'spm_monitor': True, 'spm_monitor_idx': 8, 'spm_control_pref': 'essential', 'spm_ctl_idx': 5, 'sem_shed_threshold': None},
    {'id': 9000010, 'lsp_id': 0, 'num': 10, 'name': 'Line 10', 'line': {'id': 9000010, 'num': 10, 'guid': '<redacted-mac>'}, 'pair': None, 'schedules': None, 'type_id': 100, 'phase': 0, 'index': 10, 'controllable': True, 'main': False, 'protected': False, 'power_on': True, 'manual_on': True, 'multiplier': -1, 'color': '#aabbcc', 'active': False, 'max_power': 0, 'locked': False, 'hidden': True, 'metadata': None, 'spm_monitor': True, 'spm_monitor_idx': 9, 'spm_control_pref': 'essential', 'spm_ctl_idx': 4, 'sem_shed_threshold': None},
    {'id': 9000011, 'lsp_id': 0, 'num': 11, 'name': 'Line 11', 'line': {'id': 9000011, 'num': 11, 'guid': '<redacted-mac>'}, 'pair': None, 'schedules': None, 'type_id': 100, 'phase': -1, 'index': 11, 'controllable': True, 'main': False, 'protected': False, 'power_on': True, 'manual_on': True, 'multiplier': -1, 'color': '#bbccdd', 'active': False, 'max_power': 0, 'locked': False, 'hidden': False, 'metadata': None, 'spm_monitor': True, 'spm_monitor_idx': 10, 'spm_control_pref': 'essential', 'spm_ctl_idx': 3, 'sem_shed_threshold': None},
    {'id': 9000012, 'lsp_id': 0, 'num': 12, 'name': 'Line 12', 'line': {'id': 9000012, 'num': 12, 'guid': '<redacted-mac>'}, 'pair': None, 'schedules': None, 'type_id': 100, 'phase': 0, 'index': 12, 'controllable': True, 'main': False, 'protected': False, 'power_on': True, 'manual_on': True, 'multiplier': -1, 'color': '#ccddee', 'active': False, 'max_power': 0, 'locked': False, 'hidden': True, 'metadata': None, 'spm_monitor': True, 'spm_monitor_idx': 11, 'spm_control_pref': 'essential', 'spm_ctl_idx': 2, 'sem_shed_threshold': None},
    {'id': 9000013, 'lsp_id': 0, 'num': 13, 'name': 'Circuit Example B', 'line': {'id': 9000013, 'num': 13, 'guid': '<redacted-mac>'}, 'pair': {'id': 9000014, 'num': 14, 'guid': '<redacted-mac>'}, 'schedules': None, 'type_id': 100, 'phase': 0, 'index': 79, 'controllable': False, 'main': True, 'protected': False, 'power_on': True, 'manual_on': True, 'multiplier': 1, 'color': '#ddeeff', 'active': False, 'max_power': 0, 'locked': False, 'hidden': False, 'metadata': None, 'spm_monitor': True, 'spm_monitor_idx': 0, 'spm_control_pref': 'essential', 'spm_ctl_idx': 0, 'sem_shed_threshold': None},
    {'id': 9000015, 'lsp_id': 0, 'num': 15, 'name': 'Circuit Example C', 'line': {'id': 9000015, 'num': 15, 'guid': '<redacted-mac>'}, 'pair': {'id': 9000016, 'num': 16, 'guid': '<redacted-mac>'}, 'schedules': None, 'type_id': 100, 'phase': 0, 'index': 81, 'controllable': False, 'main': False, 'protected': False, 'power_on': True, 'manual_on': True, 'multiplier': -1, 'color': '#eef0ff', 'active': False, 'max_power': 0, 'locked': False, 'hidden': True, 'metadata': None, 'spm_monitor': False, 'spm_monitor_idx': 0, 'spm_control_pref': 'essential', 'spm_ctl_idx': 1, 'sem_shed_threshold': None},
]

CIRCUIT_IDS = [circuit["id"] for circuit in CIRCUITS]

# Streamed reading ids that have no circuit object of their own.
PAIR_LEG_IDS = [
    circuit["pair"]["id"] for circuit in CIRCUITS if circuit.get("pair")
]

# Merged WebSocket snapshot: last reading seen per circuit id. 16 ids for 14
# circuits - the extra two are PAIR_LEG_IDS, which have no circuit object.
# power = voltage * current * power_factor, at the stored precision.
READINGS = {
    9000001: {
        "voltage": 120.0,
        "current": 0.50,
        "power": 54.0,
        "power_factor": 0.90,
    },
    9000002: {
        "voltage": 120.0,
        "current": 0.10,
        "power": 12.0,
        "power_factor": 1.00,
    },
    9000003: {
        "voltage": 120.2,
        "current": 0.25,
        "power": 24.04,
        "power_factor": 0.80,
    },
    9000004: {
        "voltage": 120.2,
        "current": 0.05,
        "power": 3.005,
        "power_factor": 0.50,
    },
    9000005: {
        "voltage": 120.0,
        "current": 1.20,
        "power": 108.0,
        "power_factor": 0.75,
    },
    9000006: {
        "voltage": 120.0,
        "current": 0.02,
        "power": 0.96,
        "power_factor": 0.40,
    },
    9000007: {
        "voltage": 120.0,
        "current": 0.15,
        "power": 10.8,
        "power_factor": 0.60,
    },
    9000008: {
        "voltage": 120.0,
        "current": 0.08,
        "power": 9.12,
        "power_factor": 0.95,
    },
    9000009: {
        "voltage": 0,
        "current": 0,
        "power": 0,
        "power_factor": 0,
    },
    9000010: {
        "voltage": 120.0,
        "current": 0.03,
        "power": 1.08,
        "power_factor": 0.30,
    },
    9000011: {
        "voltage": 120.2,
        "current": 0.06,
        "power": 6.1302,
        "power_factor": 0.85,
    },
    9000012: {
        "voltage": 120.0,
        "current": 0.04,
        "power": 3.36,
        "power_factor": 0.70,
    },
    9000013: {
        "voltage": 120.0,
        "current": 8.00,
        "power": 864.0,
        "power_factor": 0.90,
    },
    9000014: {
        "voltage": 120.4,
        "current": 2.00,
        "power": 192.64,
        "power_factor": 0.80,
    },
    9000015: {
        "voltage": 120.0,
        "current": 0.35,
        "power": 27.3,
        "power_factor": 0.65,
    },
    9000016: {
        "voltage": 120.4,
        "current": 0.15,
        "power": 9.933,
        "power_factor": 0.55,
    },
}


def live_power():
    """The coordinator's `_live_power` map: circuit id string -> watts."""
    return {str(cid): reading["power"] for cid, reading in READINGS.items()}


GOLDEN = {
    # getGridPower: the main circuit plus its paired leg. The main meter
    # already covers everything downstream, so this is the true whole-panel
    # draw and what the panel total must report.
    "grid_power": 1056.64,
    # getEverythingElse: sum of multiplier * (own + pair) over visible
    # circuits with a truthy multiplier. This is what a main circuit's own
    # tile shows in Lumin's app.
    "everything_else": 828.5848,
    # What the integration reported before this fix: the plain sum of the 14
    # circuit objects, low by the main meter's paired leg.
    "legacy_total": 1123.7952,
    # What a pair fix WITHOUT the total correction would report: every
    # circuit plus its pair, so the main's leg is counted twice.
    "naive_total": 1326.3682,
}


def legacy_total():
    """Sum of the circuit objects only - the pre-fix panel total."""
    return sum(READINGS[circuit_id]["power"] for circuit_id in CIRCUIT_IDS)


def naive_total():
    """Every circuit plus its pair, with no dedup - the double-counting bug."""
    total = 0.0
    for circuit in CIRCUITS:
        total += READINGS[circuit["id"]]["power"]
        if circuit.get("pair"):
            total += READINGS[circuit["pair"]["id"]]["power"]
    return total
