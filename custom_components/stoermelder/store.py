"""Persistenter Zustand von Störmelder."""

from __future__ import annotations

from datetime import datetime
from typing import Any, TypedDict

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import SAVE_DELAY, STORAGE_KEY, STORAGE_VERSION


class StoredData(TypedDict):
    """Inhalt der Store-Datei."""

    issues: dict[str, dict[str, Any]]
    muted: dict[str, str]
    messages: dict[str, list[str]]
    last_digest: str | None


def _empty() -> StoredData:
    return {"issues": {}, "muted": {}, "messages": {}, "last_digest": None}


class StoermelderStore:
    """Dünne Hülle um den HA-Store mit verzögertem Speichern."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialisieren."""
        self._store: Store[StoredData] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.data: StoredData = _empty()

    async def async_load(self) -> None:
        """Gespeicherten Zustand laden und abgelaufene Stummschaltungen entfernen."""
        loaded = await self._store.async_load()
        data = _empty()
        if isinstance(loaded, dict):
            for key in data:
                if key in loaded and loaded[key] is not None:
                    data[key] = loaded[key]  # type: ignore[literal-required]
        now = dt_util.utcnow()
        data["muted"] = {
            key: until
            for key, until in data["muted"].items()
            if (parsed := dt_util.parse_datetime(until)) is not None and parsed > now
        }
        self.data = data

    def schedule_save(self) -> None:
        """Speichern nach kurzer Verzögerung einplanen."""
        self._store.async_delay_save(lambda: self.data, SAVE_DELAY)

    async def async_save_now(self) -> None:
        """Sofort speichern (beim Entladen)."""
        await self._store.async_save(self.data)

    async def async_remove(self) -> None:
        """Store-Datei löschen."""
        await self._store.async_remove()

    # Stummschalten

    def muted_until(self, key: str) -> datetime | None:
        """Ende der Stummschaltung oder None."""
        if (until := self.data["muted"].get(key)) is None:
            return None
        parsed = dt_util.parse_datetime(until)
        if parsed is None or parsed <= dt_util.utcnow():
            return None
        return parsed

    def set_muted(self, key: str, until: datetime) -> None:
        """Meldung bis zu einem Zeitpunkt stummschalten."""
        self.data["muted"][key] = until.isoformat()
        self.schedule_save()

    def clear_muted(self, key: str) -> None:
        """Stummschaltung aufheben."""
        if self.data["muted"].pop(key, None) is not None:
            self.schedule_save()

    # Push-Nachrichten: tag -> Schlüssel der enthaltenen Meldungen

    def tag_for_key(self, key: str) -> str | None:
        """Tag der Nachricht, in der eine Meldung steckt."""
        for tag, keys in self.data["messages"].items():
            if key in keys:
                return tag
        return None
