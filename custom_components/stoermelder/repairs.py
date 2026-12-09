"""Fix-Flows für die Nachfragen von Störmelder."""

from __future__ import annotations

from typing import Any

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult

from .const import (
    CONF_DECLINED_ENTRIES,
    CONF_DECLINED_UPDATE_SOURCES,
    CONF_ENTRIES,
    CONF_UPDATE_SOURCES,
    DOMAIN,
    ISSUE_NEW_INTEGRATION,
)


class DecisionFlow(RepairsFlow):
    """Überwachen oder nicht: eine Frage mit zwei Antworten."""

    def __init__(self, issue_id: str, data: dict[str, Any] | None) -> None:
        """Initialisieren."""
        self._issue_id = issue_id
        self._data = data or {}
        if issue_id.startswith(ISSUE_NEW_INTEGRATION):
            self._accept_key, self._decline_key = CONF_ENTRIES, CONF_DECLINED_ENTRIES
            self._value = str(self._data.get("entry_id", ""))
        else:
            self._accept_key = CONF_UPDATE_SOURCES
            self._decline_key = CONF_DECLINED_UPDATE_SOURCES
            self._value = str(self._data.get("entity_id", ""))

    async def async_step_init(
        self, user_input: dict[str, str] | None = None
    ) -> FlowResult:
        """Auswahl anzeigen."""
        return self.async_show_menu(step_id="init", menu_options=["accept", "decline"])

    async def async_step_accept(
        self, user_input: dict[str, str] | None = None
    ) -> FlowResult:
        """Übernehmen."""
        return self._store(accept=True)

    async def async_step_decline(
        self, user_input: dict[str, str] | None = None
    ) -> FlowResult:
        """Ablehnen."""
        return self._store(accept=False)

    def _store(self, accept: bool) -> FlowResult:
        entries = self.hass.config_entries.async_entries(DOMAIN)
        if not entries or not self._value:
            return self.async_abort(reason="not_configured")
        entry = entries[0]
        options = dict(entry.options)
        add_to, remove_from = (
            (self._accept_key, self._decline_key)
            if accept
            else (self._decline_key, self._accept_key)
        )
        options[add_to] = sorted({*options.get(add_to, []), self._value})
        options[remove_from] = [
            v for v in options.get(remove_from, []) if v != self._value
        ]
        self.hass.config_entries.async_update_entry(entry, options=options)
        return self.async_create_entry(data={})


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None
) -> RepairsFlow:
    """Fix-Flow für einen Repairs-Eintrag von Störmelder."""
    return DecisionFlow(issue_id, data)
