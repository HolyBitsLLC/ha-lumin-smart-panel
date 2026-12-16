"""Tests for the auto-registered Lumin dashboard panel.

The panel registration helper is loaded with minimal Home Assistant stubs so
the unit-test job (which installs only pytest + aiohttp) can exercise the
panel/frontend/static-path contract.  The panel itself is a plain JS module;
structural assertions guard the important discovery/control/history hooks.
"""

from __future__ import annotations

import asyncio
import importlib.util
import pathlib
import sys
import types

from fixtures.ha_stub import load

ROOT = pathlib.Path(__file__).resolve().parents[1]
PKG_DIR = ROOT / "custom_components" / "lumin"
JS_PATH = PKG_DIR / "frontend" / "lumin-panel.js"


def _load_module(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _load_panel_module(pkgname="lumin_panel_under_test"):
    for key in list(sys.modules):
        if key == pkgname or key.startswith(f"{pkgname}."):
            del sys.modules[key]
    pkg = types.ModuleType(pkgname)
    pkg.__path__ = [str(PKG_DIR)]
    sys.modules[pkgname] = pkg
    const = _load_module(f"{pkgname}.const", PKG_DIR / "const.py")
    pkg.const = const
    panel = _load_module(f"{pkgname}.panel", PKG_DIR / "panel.py")
    pkg.panel = panel
    return panel


class _StaticPathConfig:
    def __init__(self, url_path, path, cache_headers=True):
        self.url_path = url_path
        self.path = path
        self.cache_headers = cache_headers


class _FakeHttp:
    def __init__(self):
        self.registered = []
        self.calls = 0

    async def async_register_static_paths(self, configs):
        self.calls += 1
        if self.calls > 1:
            raise RuntimeError("duplicate static path registration")
        self.registered.extend(configs)


class _FakeConfigEntries:
    def __init__(self, entries):
        self.entries = list(entries)

    def async_entries(self, domain):
        return list(self.entries) if domain == "lumin" else []


class _FakeHass:
    def __init__(self, entries):
        self.data = {}
        self.http = _FakeHttp()
        self.config_entries = _FakeConfigEntries(entries)
        self.bus = types.SimpleNamespace(async_fire=lambda *args, **kwargs: None)


class _Entry:
    def __init__(self, entry_id):
        self.entry_id = entry_id
        self.data = {}


def _install_fake_ha_modules():
    """Install fake frontend/panel_custom/http modules and return recorders."""
    records = {
        "panel_calls": [],
        "removed": [],
    }

    frontend = types.ModuleType("homeassistant.components.frontend")

    def async_panel_exists(hass, frontend_url_path):
        return frontend_url_path in hass.data.get("frontend_panels", {})

    def async_remove_panel(hass, frontend_url_path, warn_if_unknown=True):
        records["removed"].append((frontend_url_path, warn_if_unknown))
        hass.data.get("frontend_panels", {}).pop(frontend_url_path, None)

    frontend.async_panel_exists = async_panel_exists
    frontend.async_remove_panel = async_remove_panel

    panel_custom = types.ModuleType("homeassistant.components.panel_custom")

    async def async_register_panel(hass, **kwargs):
        records["panel_calls"].append(kwargs)
        panels = hass.data.setdefault("frontend_panels", {})
        if kwargs["frontend_url_path"] in panels:
            raise ValueError("already registered")
        panels[kwargs["frontend_url_path"]] = kwargs

    panel_custom.async_register_panel = async_register_panel

    http = types.ModuleType("homeassistant.components.http")
    http.StaticPathConfig = _StaticPathConfig

    components = types.ModuleType("homeassistant.components")
    components.frontend = frontend
    components.panel_custom = panel_custom
    components.http = http
    homeassistant = types.ModuleType("homeassistant")
    homeassistant.components = components

    sys.modules["homeassistant"] = homeassistant
    sys.modules["homeassistant.components"] = components
    sys.modules["homeassistant.components.frontend"] = frontend
    sys.modules["homeassistant.components.panel_custom"] = panel_custom
    sys.modules["homeassistant.components.http"] = http
    return records


def _cleanup_fake_ha_modules(pkgname="lumin_panel_under_test"):
    for key in list(sys.modules):
        if key.startswith(("homeassistant", f"{pkgname}.")) or key == pkgname:
            del sys.modules[key]


def test_panel_module_url_and_static_file_exist():
    panel = _load_panel_module("lumin_panel_url_test")
    try:
        assert JS_PATH.is_file()
        url = panel.panel_module_url()
        assert url.startswith("/lumin-panel/lumin-panel.js?v=")
        assert url.endswith(panel._manifest_version())
        assert panel.PANEL_STATIC_URL == "/lumin-panel"
        assert panel.PANEL_URL_PATH == "lumin"
        assert panel.PANEL_TITLE == "Lumin"
        assert panel.PANEL_ICON == "mdi:transmission-tower"
        assert panel.PANEL_ELEMENT == "lumin-panel"
    finally:
        _cleanup_fake_ha_modules("lumin_panel_url_test")


def test_panel_registration_is_idempotent_across_entries_and_reloads():
    panel = _load_panel_module("lumin_panel_register_test")
    records = _install_fake_ha_modules()
    entry1, entry2 = _Entry("entry-1"), _Entry("entry-2")
    hass = _FakeHass([entry1, entry2])
    try:
        asyncio.run(panel.async_register_panel_for_entry(hass, entry1))
        asyncio.run(panel.async_register_panel_for_entry(hass, entry1))
        asyncio.run(panel.async_register_panel_for_entry(hass, entry2))

        assert len(records["panel_calls"]) == 1
        call = records["panel_calls"][0]
        assert call["webcomponent_name"] == "lumin-panel"
        assert call["frontend_url_path"] == "lumin"
        assert call["sidebar_title"] == "Lumin"
        assert call["sidebar_icon"] == "mdi:transmission-tower"
        assert call["module_url"] == panel.panel_module_url()
        assert call["embed_iframe"] is False
        assert call["require_admin"] is False
        assert call["config"] == {}
        assert "lumin" in hass.data["frontend_panels"]

        assert hass.http.calls == 1
        assert len(hass.http.registered) == 1
        static = hass.http.registered[0]
        assert static.url_path == "/lumin-panel"
        assert pathlib.Path(static.path) == PKG_DIR / "frontend"
        assert static.cache_headers is False
        assert (pathlib.Path(static.path) / "lumin-panel.js").is_file()
    finally:
        _cleanup_fake_ha_modules("lumin_panel_register_test")


def test_panel_registration_skips_existing_panel_but_adds_static_path():
    panel = _load_panel_module("lumin_panel_existing_test")
    records = _install_fake_ha_modules()
    entry = _Entry("entry-1")
    hass = _FakeHass([entry])
    hass.data["frontend_panels"] = {"lumin": {"existing": True}}
    try:
        asyncio.run(panel.async_register_panel_for_entry(hass, entry))
        assert records["panel_calls"] == []
        assert hass.http.calls == 1
        assert hass.data["frontend_panels"]["lumin"] == {"existing": True}
    finally:
        _cleanup_fake_ha_modules("lumin_panel_existing_test")


def test_panel_unregister_only_on_last_entry_and_reregisters_without_route_duplication():
    panel = _load_panel_module("lumin_panel_unregister_test")
    records = _install_fake_ha_modules()
    entry1, entry2 = _Entry("entry-1"), _Entry("entry-2")
    hass = _FakeHass([entry1, entry2])
    try:
        asyncio.run(panel.async_register_panel_for_entry(hass, entry1))
        asyncio.run(panel.async_register_panel_for_entry(hass, entry2))

        # Removing one of two entries must keep the panel in the sidebar.
        hass.config_entries.entries = [entry2]
        asyncio.run(panel.async_unregister_panel_for_entry(hass, entry1))
        assert records["removed"] == []
        assert "lumin" in hass.data["frontend_panels"]

        # Removing the last entry removes the panel.
        hass.config_entries.entries = []
        asyncio.run(panel.async_unregister_panel_for_entry(hass, entry2))
        assert records["removed"] == [("lumin", False)]
        assert "lumin" not in hass.data["frontend_panels"]

        # Re-adding an entry after removal re-registers the panel but reuses
        # the static path registered for the lifetime of the process.
        hass.config_entries.entries = [entry1]
        asyncio.run(panel.async_register_panel_for_entry(hass, entry1))
        assert hass.http.calls == 1
        assert len(records["panel_calls"]) == 2
        assert "lumin" in hass.data["frontend_panels"]
    finally:
        _cleanup_fake_ha_modules("lumin_panel_unregister_test")


def test_setup_entry_registers_panel_and_remove_entry_unregisters(monkeypatch):
    pkgname = "lumin_panel_setup_test"
    pkg = load(ROOT, pkgname)
    registered = []
    unregistered = []

    async def fake_register(hass, entry):
        registered.append(entry.entry_id)

    async def fake_unregister(hass, entry):
        unregistered.append(entry.entry_id)

    monkeypatch.setattr(pkg, "async_register_panel_for_entry", fake_register)
    monkeypatch.setattr(
        pkg, "async_unregister_panel_for_entry", fake_unregister
    )

    api = sys.modules[f"{pkgname}.api"]
    coordinator_mod = sys.modules[f"{pkgname}.coordinator"]
    token_manager_mod = sys.modules[f"{pkgname}.api"]

    async def no_refresh(self):
        pass

    async def noop(self, *args, **kwargs):
        pass

    monkeypatch.setattr(
        token_manager_mod.LuminTokenManager,
        "async_startup_refresh",
        no_refresh,
    )
    monkeypatch.setattr(
        coordinator_mod.LuminDataCoordinator,
        "async_config_entry_first_refresh",
        noop,
    )
    monkeypatch.setattr(
        coordinator_mod.LuminDataCoordinator,
        "async_setup_websockets",
        noop,
    )

    entry_cls = sys.modules["homeassistant.config_entries"].ConfigEntry
    entry = entry_cls()
    entry.entry_id = "entry-1"
    entry.data = {
        "access_token": "token",
        "refresh_token": "",
        "panels": [
            {
                "panel_guid": "TEST-GUID",
                "panel_ip": "",
                "lsp_id": 123,
                "panel_name": "Test Panel",
            }
        ],
        "use_cloud_fallback": True,
    }

    class _ConfigEntries:
        async def async_update_entry(self, entry, data):
            entry.data = data

        async def async_forward_entry_setups(self, entry, platforms):
            return None

    hass = types.SimpleNamespace(
        session=object(),
        data={},
        config_entries=_ConfigEntries(),
    )
    assert asyncio.run(pkg.async_setup_entry(hass, entry)) is True
    assert registered == ["entry-1"]

    asyncio.run(pkg.async_remove_entry(hass, entry))
    assert unregistered == ["entry-1"]
    assert api.LuminApiClient is not None


def test_panel_js_implements_controls_history_and_custom_element():
    js = JS_PATH.read_text(encoding="utf-8")
    for required in (
        'customElements.define("lumin-panel"',
        "attachShadow",
        "callService",
        '"switch"',
        '"turn_on"',
        '"turn_off"',
        '"select"',
        '"select_option"',
        '"number"',
        '"set_value"',
        "recorder/statistics_during_period",
        "history/history_during_period",
        "history_during_period",
        "period: \"5minute\"",
        "HISTORY_WINDOW_MS = 24 * 60 * 60 * 1000",
        "sparkline",
        "lumin_kind",
        "circuit_power",
        "circuit_off_grid_category",
        "circuit_off_grid_shed_soc",
        "mode_power_limit",
        "Power history (24h)",
        "Raw mode details",
        "Off-grid category",
        "Battery shed SOC",
        "Power limit",
        "Essential",
        "Optional",
        "Undesired",
        "setInterval",
    ):
        assert required in js, f"lumin-panel.js missing {required!r}"
    # No external dependencies or scripts.
    assert "import " not in js
    assert "<script" not in js
