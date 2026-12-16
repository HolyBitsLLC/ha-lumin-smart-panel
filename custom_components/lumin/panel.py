"""Register the built-in Lumin dashboard sidebar panel.

The panel is registered once per Home Assistant runtime and served as a static
module from this integration package (no build step, no external dependencies).
Registration is idempotent across multiple config entries and config-entry
reloads; the panel is only removed when the last Lumin config entry is removed
from Home Assistant.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

PANEL_URL_PATH = "lumin"
PANEL_TITLE = "Lumin"
PANEL_ICON = "mdi:transmission-tower"
PANEL_ELEMENT = "lumin-panel"
PANEL_STATIC_URL = "/lumin-panel"
PANEL_JS_NAME = "lumin-panel.js"
PANEL_FRONTEND_DIR = Path(__file__).parent / "frontend"
PANEL_JS_PATH = PANEL_FRONTEND_DIR / PANEL_JS_NAME
DATA_PANEL_STATE = f"{DOMAIN}_panel_state"


def _manifest_version() -> str:
    """Read the integration version for browser cache busting."""
    try:
        manifest = json.loads(
            (Path(__file__).parent / "manifest.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError, TypeError):
        return "0"
    version = manifest.get("version") if isinstance(manifest, dict) else None
    return str(version) if version else "0"


def panel_module_url() -> str:
    """Return the cache-busted module URL for the panel web component."""
    return f"{PANEL_STATIC_URL}/{PANEL_JS_NAME}?v={_manifest_version()}"


def _get_state(hass: Any) -> dict[str, Any] | None:
    data = getattr(hass, "data", None)
    if not isinstance(data, dict):
        return None
    state = data.get(DATA_PANEL_STATE)
    if not isinstance(state, dict):
        state = {}
    state.setdefault("registered", False)
    state.setdefault("static_registered", False)
    state.setdefault("entries", set())
    state.setdefault("lock", asyncio.Lock())
    data[DATA_PANEL_STATE] = state
    return state


def _load_panel_apis():
    """Import Home Assistant panel/frontend APIs lazily (easier unit stubs)."""
    from homeassistant.components import frontend, panel_custom
    from homeassistant.components.http import StaticPathConfig

    return frontend, panel_custom, StaticPathConfig


async def _async_ensure_registered(hass: Any, state: dict[str, Any]) -> None:
    if state.get("registered") and state.get("static_registered"):
        return

    http = getattr(hass, "http", None)
    if http is None:
        raise RuntimeError("Home Assistant HTTP component is not available")

    frontend, panel_custom, static_path_config = _load_panel_apis()

    if not state.get("static_registered"):
        await http.async_register_static_paths(
            [
                static_path_config(
                    PANEL_STATIC_URL,
                    str(PANEL_FRONTEND_DIR),
                    cache_headers=False,
                )
            ]
        )
        state["static_registered"] = True

    if state.get("registered"):
        return

    exists = getattr(frontend, "async_panel_exists", None)
    if callable(exists) and exists(hass, PANEL_URL_PATH):
        state["registered"] = True
        return

    await panel_custom.async_register_panel(
        hass=hass,
        webcomponent_name=PANEL_ELEMENT,
        frontend_url_path=PANEL_URL_PATH,
        sidebar_title=PANEL_TITLE,
        sidebar_icon=PANEL_ICON,
        module_url=panel_module_url(),
        embed_iframe=False,
        trust_external=False,
        require_admin=False,
        config={},
    )
    state["registered"] = True


async def async_register_panel_for_entry(hass: Any, entry: Any) -> None:
    """Register the Lumin dashboard panel for a config entry.

    Safe to call for every entry setup and on reloads: static path and panel
    registration happen once, and failures are logged without blocking the
    integration's entities.
    """
    state = _get_state(hass)
    if state is None:
        return

    entry_id = getattr(entry, "entry_id", None)
    if entry_id is not None:
        state["entries"].add(entry_id)

    try:
        async with state["lock"]:
            await _async_ensure_registered(hass, state)
    except Exception as err:  # noqa: BLE001 - panel must not break entity setup
        _LOGGER.warning("Could not register Lumin dashboard panel: %s", err)


async def async_unregister_panel_for_entry(hass: Any, entry: Any) -> None:
    """Remove the Lumin panel when the last config entry is deleted.

    Normal config-entry unload/reload keeps the panel registered so the sidebar
    entry does not flicker or disappear; this hook is only called from
    ``async_remove_entry`` when an entry is permanently removed.
    """
    data = getattr(hass, "data", None)
    if not isinstance(data, dict):
        return
    state = data.get(DATA_PANEL_STATE)
    if not isinstance(state, dict):
        return

    entry_id = getattr(entry, "entry_id", None)
    entries = state.get("entries")
    if isinstance(entries, set) and entry_id is not None:
        entries.discard(entry_id)

    config_entries = getattr(hass, "config_entries", None)
    remaining: list[Any] = []
    async_entries = getattr(config_entries, "async_entries", None)
    if callable(async_entries):
        try:
            remaining = [
                other
                for other in async_entries(DOMAIN)
                if getattr(other, "entry_id", None) != entry_id
            ]
        except Exception:  # noqa: BLE001 - best-effort cleanup
            remaining = []
    if remaining:
        return
    if isinstance(entries, set) and entries:
        # Another config entry is still tracked as loaded.
        return

    try:
        frontend, _, _ = _load_panel_apis()
        remove = getattr(frontend, "async_remove_panel", None)
        if callable(remove):
            remove(hass, PANEL_URL_PATH, warn_if_unknown=False)
    except Exception as err:  # noqa: BLE001 - cleanup must not fail removal
        _LOGGER.debug("Could not remove Lumin dashboard panel: %s", err)
    finally:
        state["registered"] = False
        # The static path stays registered for the life of the HA process;
        # re-registering a panel later reuses it without adding a duplicate
        # aiohttp route.
