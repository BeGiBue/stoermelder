"""Störmelder: sammelt Statusmeldungen aus Home Assistant und meldet sie per Push."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType

from . import websocket
from .const import DOMAIN, FRONTEND_URL, SIGNAL_ISSUES_UPDATED, VERSION
from .coordinator import StoermelderCoordinator
from .discovery import Discovery
from .notify import Notifier
from .store import StoermelderStore

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

DATA_GLOBAL = f"{DOMAIN}_global"


@dataclass
class StoermelderData:
    """Laufzeitdaten eines Config Entries."""

    coordinator: StoermelderCoordinator
    notifier: Notifier
    discovery: Discovery


type StoermelderConfigEntry = ConfigEntry[StoermelderData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """WebSocket-API und Frontend einmal pro HA-Lauf registrieren."""
    websocket.async_register(hass)
    await _async_register_frontend(hass)
    return True


async def _async_register_frontend(hass: HomeAssistant) -> None:
    if hass.data.get(DATA_GLOBAL):
        return
    hass.data[DATA_GLOBAL] = True
    path = Path(__file__).parent / "frontend" / "stoermelder-badge.js"
    if "http" in hass.config.components and hass.http is not None:
        await hass.http.async_register_static_paths(
            [StaticPathConfig(FRONTEND_URL, str(path), cache_headers=False)]
        )
    add_extra_js_url(hass, f"{FRONTEND_URL}?v={VERSION}")


async def async_setup_entry(hass: HomeAssistant, entry: StoermelderConfigEntry) -> bool:
    """Config Entry einrichten."""
    store = StoermelderStore(hass)
    await store.async_load()
    coordinator = StoermelderCoordinator(hass, entry, store)
    coordinator.async_restore()
    notifier = Notifier(hass, coordinator)
    coordinator.notifier = notifier
    discovery = Discovery(hass, entry)
    entry.runtime_data = StoermelderData(coordinator, notifier, discovery)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def _start(_hass: HomeAssistant) -> None:
        await coordinator.async_start()
        notifier.async_start()
        discovery.async_start()
        async_dispatcher_send(hass, SIGNAL_ISSUES_UPDATED)

    entry.async_on_unload(async_at_started(hass, _start))
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    async_dispatcher_send(hass, SIGNAL_ISSUES_UPDATED)
    return True


async def _async_options_updated(
    hass: HomeAssistant, entry: StoermelderConfigEntry
) -> None:
    """Optionen geändert: neu laden."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(
    hass: HomeAssistant, entry: StoermelderConfigEntry
) -> bool:
    """Config Entry entladen."""
    data = entry.runtime_data
    data.discovery.async_stop()
    data.notifier.async_stop()
    await data.coordinator.async_shutdown()
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    async_dispatcher_send(hass, SIGNAL_ISSUES_UPDATED)
    return unloaded


async def async_remove_entry(
    hass: HomeAssistant, entry: StoermelderConfigEntry
) -> None:
    """Beim Löschen Store-Datei und offene Nachfragen entfernen."""
    await StoermelderStore(hass).async_remove()
    for domain, issue_id in list(ir.async_get(hass).issues):
        if domain == DOMAIN:
            ir.async_delete_issue(hass, DOMAIN, issue_id)
