"""Nachfragen per Repairs: neue Integrationen und mögliche Update-Sensoren."""

from __future__ import annotations

from datetime import datetime
import re

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
)
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later

from .const import (
    CONF_DECLINED_ENTRIES,
    CONF_DECLINED_UPDATE_SOURCES,
    CONF_ENTRIES,
    CONF_UPDATE_SOURCES,
    DOMAIN,
    ISSUE_NEW_INTEGRATION,
    ISSUE_UPDATE_SOURCE,
    UPDATE_SENSOR_PATTERN,
)

_PATTERN = re.compile(UPDATE_SENSOR_PATTERN, re.IGNORECASE)
_EXCLUDED_DEVICE_CLASSES = frozenset({"timestamp", "date"})


def is_update_candidate(hass: HomeAssistant, reg_entry: er.RegistryEntry) -> bool:
    """True, wenn ein Sensor wie ein Zähler verfügbarer Updates aussieht."""
    if reg_entry.domain != "sensor" or reg_entry.disabled_by is not None:
        return False
    names = " ".join(
        filter(None, [reg_entry.entity_id, reg_entry.original_name, reg_entry.name])
    )
    if not _PATTERN.search(names):
        return False
    device_class = reg_entry.device_class or reg_entry.original_device_class
    if device_class in _EXCLUDED_DEVICE_CLASSES:
        return False
    state = hass.states.get(reg_entry.entity_id)
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return True
    if state.attributes.get("device_class") in _EXCLUDED_DEVICE_CLASSES:
        return False
    try:
        float(state.state)
    except ValueError:
        return False
    return True


class Discovery:
    """Legt Repairs-Einträge für offene Fragen an und räumt sie wieder auf."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialisieren."""
        self.hass = hass
        self.entry = entry
        self._unsubs: list[CALLBACK_TYPE] = []
        self._pending: CALLBACK_TYPE | None = None

    @callback
    def async_start(self) -> None:
        """Listener registrieren und einmal prüfen."""
        self._unsubs.append(
            async_dispatcher_connect(
                self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._handle_entry_changed
            )
        )
        self._unsubs.append(
            self.hass.bus.async_listen(
                er.EVENT_ENTITY_REGISTRY_UPDATED, self._handle_entity_registry
            )
        )
        self.async_check()

    @callback
    def async_stop(self) -> None:
        """Listener beenden."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._pending is not None:
            self._pending()
            self._pending = None

    @callback
    def _handle_entry_changed(
        self, change: ConfigEntryChange, config_entry: ConfigEntry
    ) -> None:
        if change is not ConfigEntryChange.UPDATED and config_entry.domain != DOMAIN:
            self._schedule()

    @callback
    def _handle_entity_registry(
        self, event: Event[er.EventEntityRegistryUpdatedData]
    ) -> None:
        if event.data["action"] in ("create", "remove"):
            self._schedule()

    @callback
    def _schedule(self) -> None:
        if self._pending is not None:
            return

        @callback
        def _run(_now: datetime) -> None:
            self._pending = None
            self.async_check()

        self._pending = async_call_later(self.hass, 1, _run)

    @callback
    def async_check(self) -> None:
        """Nachfragen anlegen und veraltete entfernen."""
        wanted: dict[str, tuple[str, dict[str, str], dict[str, str]]] = {}
        options = self.entry.options
        known = set(options.get(CONF_ENTRIES, [])) | set(
            options.get(CONF_DECLINED_ENTRIES, [])
        )
        for config_entry in self.hass.config_entries.async_entries():
            if config_entry.domain == DOMAIN or config_entry.entry_id in known:
                continue
            if config_entry.disabled_by is not None:
                continue
            wanted[f"{ISSUE_NEW_INTEGRATION}{config_entry.entry_id}"] = (
                "new_integration",
                {"title": config_entry.title, "domain": config_entry.domain},
                {"entry_id": config_entry.entry_id},
            )

        selected = set(options.get(CONF_ENTRIES, []))
        decided = set(options.get(CONF_UPDATE_SOURCES, [])) | set(
            options.get(CONF_DECLINED_UPDATE_SOURCES, [])
        )
        for reg_entry in er.async_get(self.hass).entities.values():
            if reg_entry.config_entry_id not in selected:
                continue
            if reg_entry.entity_id in decided:
                continue
            if not is_update_candidate(self.hass, reg_entry):
                continue
            name = reg_entry.name or reg_entry.original_name or reg_entry.entity_id
            wanted[f"{ISSUE_UPDATE_SOURCE}{reg_entry.entity_id}"] = (
                "update_source",
                {"name": str(name), "entity_id": reg_entry.entity_id},
                {"entity_id": reg_entry.entity_id},
            )

        registry = ir.async_get(self.hass)
        for domain, issue_id in list(registry.issues):
            if domain != DOMAIN:
                continue
            if issue_id.startswith((ISSUE_NEW_INTEGRATION, ISSUE_UPDATE_SOURCE)) and (
                issue_id not in wanted
            ):
                ir.async_delete_issue(self.hass, DOMAIN, issue_id)

        for issue_id, (translation_key, placeholders, data) in wanted.items():
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=True,
                is_persistent=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=translation_key,
                translation_placeholders=placeholders,
                data=data,
            )
