"""Pure helpers for Lumin Off-Grid Manager / Smart Power Mode settings.

The Lumin cloud/local v2 API exposes Off-Grid Manager and Smart Power Mode
configuration as "modes" at ``/v2/lsps/{lsp_id}/modes``.  A mode carries the
enabled flag (``power_on``), runtime state (``active``) and, for Smart Power
Mode, the circuit priority lists and battery state-of-charge thresholds.

Keeping the parsing and copy-on-write transformations here (instead of in the
entity classes) makes them testable without Home Assistant installed and keeps
every mode update lossless: unknown fields returned by the API are preserved
verbatim when one setting is changed.
"""

from __future__ import annotations

import copy
from typing import Any

# Circuit priority lists on a Smart Power Mode mode object.
CATEGORY_KEYS: dict[str, str] = {
    "essential": "spm_essential_circuit_ids",
    "optional": "spm_optional_circuit_ids",
    "undesired": "spm_undesired_circuit_ids",
}
CATEGORY_OPTIONS: tuple[str, ...] = ("essential", "optional", "undesired")

# Smart Power Mode writes the threshold map keyed by circuit id.  Lumin's own
# UI defaults an unset threshold to 50%.
DEFAULT_SHED_SOC = 50

# Modes that are not useful to expose as controls.
LEGACY_OFF_GRID_NAMES = frozenset({"off-grid mode", "off grid mode"})
SMART_POWER_MODE_KEYS = frozenset(
    {
        "limit_power",
        "sem_shed_thresholds",
        "spm_monitor_circuit_ids",
        "spm_essential_circuit_ids",
        "spm_optional_circuit_ids",
        "spm_undesired_circuit_ids",
    }
)


def _same_id(left: Any, right: Any) -> bool:
    """Circuit/mode ids cross JSON as ints or strings; compare canonically."""
    return str(left) == str(right)


def mode_name(mode: dict[str, Any]) -> str:
    """Human-readable mode name, or an empty string if missing."""
    name = mode.get("name")
    return name.strip() if isinstance(name, str) else ""


def is_demo_mode(mode: dict[str, Any]) -> bool:
    """True for the vendor's demo mode, which is not a user configuration."""
    return mode_name(mode).casefold() == "demo mode"


def is_legacy_off_grid_mode(mode: dict[str, Any]) -> bool:
    """True for the original Off-Grid Mode (uses circuit ``protected``)."""
    if is_demo_mode(mode):
        return False
    name = mode_name(mode).casefold()
    return name in LEGACY_OFF_GRID_NAMES and "smart" not in name


def is_smart_power_mode(mode: dict[str, Any]) -> bool:
    """True for a Smart Power Mode / modern Off-Grid Manager mode.

    The vendor currently calls this "Smart Power Mode" (and in newer firmware
    "Smart Off-Grid Mode"); fields are checked as a fallback in case the mode
    is renamed.
    """
    if is_demo_mode(mode) or is_legacy_off_grid_mode(mode):
        return False
    name = mode_name(mode).casefold()
    if "smart" in name:
        return True
    return any(key in mode for key in SMART_POWER_MODE_KEYS)


def _as_number(value: Any) -> int | float | None:
    """Coerce a JSON numeric value, returning None for missing/garbage data."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number_float = float(value)
        return int(number_float) if number_float.is_integer() else number_float
    try:
        number_float = float(value)
    except (TypeError, ValueError):
        return None
    return int(number_float) if number_float.is_integer() else number_float


def _id_list(mode: dict[str, Any], key: str) -> list[Any]:
    """Return a list-valued mode field safely."""
    value = mode.get(key)
    return list(value) if isinstance(value, list) else []


def mode_category(mode: dict[str, Any], circuit_id: Any) -> str | None:
    """Return the Smart Power Mode category for a circuit, or None."""
    for category in CATEGORY_OPTIONS:
        if any(_same_id(item, circuit_id) for item in _id_list(mode, CATEGORY_KEYS[category])):
            return category
    return None


def set_mode_category(
    mode: dict[str, Any], circuit_id: Any, category: str
) -> dict[str, Any]:
    """Return a copy of ``mode`` with a circuit moved to ``category``.

    The other lists keep their existing order.  Essential circuits are never
    shed, optional circuits are shed in reverse order of the list if the power
    limit is exceeded, and undesired circuits are shed immediately on outage.
    """
    if category not in CATEGORY_KEYS:
        raise ValueError(f"Unknown off-grid category: {category!r}")

    updated = copy.deepcopy(mode)
    for key in CATEGORY_KEYS.values():
        existing = updated.get(key)
        if not isinstance(existing, list):
            existing = []
        updated[key] = [item for item in existing if not _same_id(item, circuit_id)]
    updated[CATEGORY_KEYS[category]].append(circuit_id)
    return updated


def get_shed_threshold(
    mode: dict[str, Any],
    circuit_id: Any,
    circuit: dict[str, Any] | None = None,
) -> int | float | None:
    """Read a circuit's battery state-of-charge shed threshold.

    The mode's ``sem_shed_thresholds`` map is authoritative; the circuit's
    mirrored ``sem_shed_threshold`` field is used as a fallback when the map
    has not been populated.
    """
    thresholds = mode.get("sem_shed_thresholds")
    if isinstance(thresholds, dict):
        for key, value in thresholds.items():
            if _same_id(key, circuit_id):
                number = _as_number(value)
                if number is not None:
                    return number
    if isinstance(circuit, dict):
        return _as_number(circuit.get("sem_shed_threshold"))
    return None


def set_shed_threshold(
    mode: dict[str, Any], circuit_id: Any, value: float
) -> dict[str, Any]:
    """Return a copy of ``mode`` with a circuit's SOC shed threshold set."""
    number = _as_number(value)
    if number is None or not 0 <= number <= 100:
        raise ValueError("Battery shed SOC threshold must be between 0 and 100")

    updated = copy.deepcopy(mode)
    thresholds = updated.get("sem_shed_thresholds")
    thresholds = dict(thresholds) if isinstance(thresholds, dict) else {}
    for key in list(thresholds):
        if _same_id(key, circuit_id):
            del thresholds[key]
    thresholds[str(circuit_id)] = number
    updated["sem_shed_thresholds"] = thresholds
    return updated


def set_power_limit(mode: dict[str, Any], value: float) -> dict[str, Any]:
    """Return a copy of ``mode`` with ``limit_power`` set (watts)."""
    number = _as_number(value)
    if number is None or number < 0 or number > 100000:
        raise ValueError("Power limit must be between 0 and 100000 watts")
    updated = copy.deepcopy(mode)
    updated["limit_power"] = int(number)
    return updated


def circuit_name(circuits: list[dict[str, Any]], circuit_id: Any) -> str:
    """Find a circuit's display name, falling back to a readable id."""
    for circuit in circuits:
        if _same_id(circuit.get("id"), circuit_id):
            name = circuit.get("name")
            if isinstance(name, str) and name:
                return name
            num = circuit.get("num")
            if num is not None:
                return f"Circuit {num}"
            break
    return f"Circuit {circuit_id}"


def _circuit_ref(circuits: list[dict[str, Any]], circuit_id: Any) -> dict[str, Any]:
    return {"id": circuit_id, "name": circuit_name(circuits, circuit_id)}


def panel_attributes(
    panel: Any, mode: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Stable panel identity attributes for the Lumin dashboard frontend."""
    lsp_id = None
    if isinstance(mode, dict):
        lsp_id = mode.get("lsp_id")
    if lsp_id in (None, "", 0):
        lsp_id = getattr(panel, "lsp_id", None)
    attrs: dict[str, Any] = {
        "panel_name": getattr(panel, "name", None),
        "panel_guid": getattr(panel, "guid", None),
    }
    if lsp_id is not None:
        attrs["lsp_id"] = lsp_id
    return attrs


def battery_label(storage: dict[str, Any]) -> str:
    """Display label for a battery/storage record from /batteries."""
    integration = storage.get("integration")
    if isinstance(integration, dict):
        name = integration.get("name")
        if isinstance(name, str) and name:
            return name
    name = storage.get("name")
    if isinstance(name, str) and name:
        return name
    return "Battery"


def battery_summary(storage: dict[str, Any]) -> dict[str, Any]:
    """Mapped battery/storage fields for sensor attributes."""
    integration = storage.get("integration")
    integration = integration if isinstance(integration, dict) else {}
    soc = _as_number(storage.get("state_of_charge"))
    capacity = _as_number(storage.get("capacity_wh"))
    label = battery_label(storage)
    energy_available = None
    # Lumin's portal suppresses the remaining-energy estimate for Enphase
    # (it only shows state of charge there); mirror that rather than inventing
    # an estimate from a capacity value Enphase does not fully populate.
    if soc is not None and capacity is not None and label != "Enphase":
        energy_available = round(soc * capacity / 100.0, 1)
    return {
        "uuid": storage.get("uuid"),
        "label": label,
        "lsp_id": storage.get("lsp_id"),
        "integration_id": integration.get("id"),
        "integration_name": integration.get("name"),
        "integration_status": storage.get("integration_status"),
        "state_of_charge": soc,
        "capacity_wh": capacity,
        "energy_available_wh": energy_available,
    }


def build_mode_summary(
    mode: dict[str, Any],
    circuits: list[dict[str, Any]],
    batteries: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build dashboard-friendly attributes describing one mode."""
    circuit_by_id = {
        str(circuit.get("id")): circuit
        for circuit in circuits
        if isinstance(circuit, dict) and circuit.get("id") is not None
    }
    controlled = [
        circuit
        for circuit in circuits
        if isinstance(circuit, dict)
        and circuit.get("id") is not None
        and not circuit.get("main", False)
        and not circuit.get("hidden", False)
    ]

    def _threshold(circuit_id: Any, circuit: dict[str, Any] | None = None) -> Any:
        if circuit is None:
            circuit = circuit_by_id.get(str(circuit_id))
        return get_shed_threshold(mode, circuit_id, circuit)

    monitor_ids = _id_list(mode, "spm_monitor_circuit_ids")
    essential_ids = _id_list(mode, "spm_essential_circuit_ids")
    optional_ids = _id_list(mode, "spm_optional_circuit_ids")
    undesired_ids = _id_list(mode, "spm_undesired_circuit_ids")

    optional_circuits = []
    for index, circuit_id in enumerate(optional_ids):
        ref = _circuit_ref(circuits, circuit_id)
        ref["priority"] = index + 1
        ref["shed_at_soc"] = _threshold(circuit_id)
        optional_circuits.append(ref)

    protected_circuits = [
        _circuit_ref(circuits, circuit.get("id"))
        for circuit in controlled
        if circuit.get("protected")
    ]
    shed_circuits = [
        _circuit_ref(circuits, circuit.get("id"))
        for circuit in controlled
        if not circuit.get("protected")
    ]

    circuit_states = []
    for circuit in controlled:
        circuit_id = circuit.get("id")
        circuit_states.append(
            {
                "id": circuit_id,
                "name": circuit_name(circuits, circuit_id),
                "category": mode_category(mode, circuit_id),
                "monitor": any(_same_id(circuit_id, item) for item in monitor_ids),
                "protected": bool(circuit.get("protected", False)),
                "shed_at_soc": _threshold(circuit_id, circuit),
            }
        )

    thresholds = mode.get("sem_shed_thresholds")
    soc_thresholds = {}
    if isinstance(thresholds, dict):
        for key, value in thresholds.items():
            number = _as_number(value)
            if number is not None:
                soc_thresholds[circuit_name(circuits, key)] = number

    return {
        "mode_id": mode.get("id"),
        "mode_name": mode_name(mode),
        "enabled": bool(mode.get("power_on", False)),
        "active": bool(mode.get("active", False)),
        "smart_power_mode": is_smart_power_mode(mode),
        "off_grid_mode": is_legacy_off_grid_mode(mode),
        "power_limit_w": _as_number(mode.get("limit_power")),
        "monitor_circuits": [
            _circuit_ref(circuits, circuit_id) for circuit_id in monitor_ids
        ],
        "essential_circuits": [
            _circuit_ref(circuits, circuit_id) for circuit_id in essential_ids
        ],
        "optional_circuits": optional_circuits,
        "undesired_circuits": [
            _circuit_ref(circuits, circuit_id) for circuit_id in undesired_ids
        ],
        "protected_circuits": protected_circuits,
        "shed_circuits": shed_circuits if is_legacy_off_grid_mode(mode) else [],
        "soc_thresholds": soc_thresholds,
        "circuits": circuit_states,
        "batteries": [battery_summary(storage) for storage in batteries],
        "raw_mode": copy.deepcopy(mode),
    }
