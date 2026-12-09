"""Integration im Fehlerzustand."""

from __future__ import annotations

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant

from ..const import Category
from ..models import Issue
from ..util import is_watchable

STATE_TEXT: dict[ConfigEntryState, str] = {
    ConfigEntryState.SETUP_ERROR: "Einrichtung fehlgeschlagen",
    ConfigEntryState.SETUP_RETRY: "Wartet auf Neuversuch",
    ConfigEntryState.MIGRATION_ERROR: "Migration fehlgeschlagen",
    ConfigEntryState.FAILED_UNLOAD: "Entladen fehlgeschlagen",
    ConfigEntryState.NOT_LOADED: "Nicht geladen",
}

# Zwischenzustände bei jedem Neuversuch und Neuladen: am Befund ändert sich nichts.
TRANSIENT_STATES = frozenset(
    {ConfigEntryState.SETUP_IN_PROGRESS, ConfigEntryState.UNLOAD_IN_PROGRESS}
)


def evaluate(hass: HomeAssistant, entry: ConfigEntry) -> Issue | None:
    """Meldung für einen Config Entry oder None."""
    if not is_watchable(entry):
        return None
    if any(entry.async_get_active_flows(hass, {SOURCE_REAUTH})):
        text = "Neue Anmeldung nötig"
    elif entry.state in STATE_TEXT:
        text = STATE_TEXT[entry.state]
    else:
        return None
    return Issue(
        category=Category.INTEGRATION,
        ref=entry.entry_id,
        title=f"{entry.title}: {text}",
        detail=entry.reason or "",
        entry_id=entry.entry_id,
        domain=entry.domain,
        integration_title=entry.title,
        link=f"/config/integrations/integration/{entry.domain}",
    )
