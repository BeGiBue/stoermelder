"""Persistenter Zustand von Störmelder."""

from __future__ import annotations

from collections.abc import Callable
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
    """Hülle um den HA-Store; serialisiert erst beim tatsächlichen Speichern."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialisieren."""
        self._store: Store[StoredData] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.data: StoredData = _empty()
        self._muted: dict[str, datetime] = {}
        # Liefert beim Speichern den aktuellen Stand der Meldungen.
        self.issues_provider: Callable[[], dict[str, dict[str, Any]]] | None = None

    async def async_load(self) -> None:
        """Gespeicherten Zustand laden; abgelaufene Stummschaltungen verwerfen."""
        loaded = await self._store.async_load()
        data = _empty()
        if isinstance(loaded, dict):
            for key in data:
                if key in loaded and loaded[key] is not None:
                    data[key] = loaded[key]  # type: ignore[literal-required]
        now = dt_util.utcnow()
        self._muted = {}
        for key, until in data["muted"].items():
            parsed = dt_util.parse_datetime(until)
            if parsed is not None and parsed > now:
                self._muted[key] = parsed
        self.data = data

    def _snapshot(self) -> StoredData:
        issues = (
            self.issues_provider()
            if self.issues_provider is not None
            else self.data["issues"]
        )
        return {
            "issues": issues,
            "muted": {key: until.isoformat() for key, until in self._muted.items()},
            "messages": {
                tag: list(keys) for tag, keys in self.data["messages"].items()
            },
            "last_digest": self.data["last_digest"],
        }

    def schedule_save(self) -> None:
        """Speichern nach kurzer Verzögerung einplanen."""
        self._store.async_delay_save(self._snapshot, SAVE_DELAY)

    async def async_save_now(self) -> None:
        """Sofort speichern (beim Entladen)."""
        await self._store.async_save(self._snapshot())

    async def async_remove(self) -> None:
        """Store-Datei löschen."""
        await self._store.async_remove()

    # Stummschalten

    def muted_until(self, key: str) -> datetime | None:
        """Ende der Stummschaltung oder None."""
        until = self._muted.get(key)
        if until is None or until <= dt_util.utcnow():
            return None
        return until

    def muted_keys(self) -> list[str]:
        """Alle Schlüssel mit (ggf. abgelaufener) Stummschaltung."""
        return list(self._muted)

    def set_muted(self, key: str, until: datetime) -> None:
        """Meldung bis zu einem Zeitpunkt stummschalten."""
        self._muted[key] = until
        self.schedule_save()

    def clear_muted(self, key: str) -> None:
        """Stummschaltung aufheben."""
        if self._muted.pop(key, None) is not None:
            self.schedule_save()

    # Push-Nachrichten: tag -> Schlüssel der enthaltenen Meldungen

    def tag_for_key(self, key: str) -> str | None:
        """Tag der Nachricht, in der eine Meldung steckt."""
        for tag, keys in self.data["messages"].items():
            if key in keys:
                return tag
        return None
