"""Hilfsfunktionen."""

from __future__ import annotations

from homeassistant.config_entries import SOURCE_IGNORE, ConfigEntry

from .const import DOMAIN


def is_watchable(entry: ConfigEntry) -> bool:
    """True für Integrationen, die sich überwachen lassen.

    Ignorierte Discovery-Einträge und deaktivierte Integrationen laufen nie,
    sie würden sonst dauerhaft als „nicht geladen“ gelten.
    """
    return (
        entry.domain != DOMAIN
        and entry.source != SOURCE_IGNORE
        and entry.disabled_by is None
    )
