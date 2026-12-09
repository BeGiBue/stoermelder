"""Datenmodell einer Meldung."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from homeassistant.util import dt as dt_util

from .const import DAILY_CATEGORIES, Category


@dataclass(slots=True)
class Issue:
    """Eine offene Meldung."""

    category: Category
    ref: str
    title: str
    detail: str = ""
    entry_id: str | None = None
    domain: str | None = None
    integration_title: str | None = None
    device_id: str | None = None
    entity_id: str | None = None
    link: str = ""
    since: datetime = field(default_factory=dt_util.utcnow)

    @property
    def key(self) -> str:
        """Fester Schlüssel <kategorie>:<referenz>."""
        return f"{self.category}:{self.ref}"

    @property
    def daily(self) -> bool:
        """True, wenn die Meldung in die Tageszusammenfassung gehört."""
        return self.category in DAILY_CATEGORIES

    def same_content(self, other: Issue) -> bool:
        """Vergleicht alles außer dem Zeitpunkt."""
        return (
            self.title == other.title
            and self.detail == other.detail
            and self.integration_title == other.integration_title
            and self.link == other.link
            and self.device_id == other.device_id
        )

    def as_storage(self) -> dict[str, Any]:
        """Für den Store serialisieren."""
        data = asdict(self)
        data["category"] = str(self.category)
        data["since"] = self.since.isoformat()
        return data

    @classmethod
    def from_storage(cls, data: dict[str, Any]) -> Issue | None:
        """Aus dem Store lesen; None bei kaputten Daten."""
        try:
            since = dt_util.parse_datetime(data["since"]) or dt_util.utcnow()
            return cls(
                category=Category(data["category"]),
                ref=data["ref"],
                title=data["title"],
                detail=data.get("detail", ""),
                entry_id=data.get("entry_id"),
                domain=data.get("domain"),
                integration_title=data.get("integration_title"),
                device_id=data.get("device_id"),
                entity_id=data.get("entity_id"),
                link=data.get("link", ""),
                since=since,
            )
        except (KeyError, ValueError, TypeError):
            return None

    def as_api(self, muted_until: datetime | None) -> dict[str, Any]:
        """Format der WebSocket-API."""
        return {
            "key": self.key,
            "category": str(self.category),
            "priority": "daily" if self.daily else "immediate",
            "title": self.title,
            "integration": (
                {
                    "entry_id": self.entry_id,
                    "domain": self.domain,
                    "title": self.integration_title,
                }
                if self.entry_id or self.domain
                else None
            ),
            "device_id": self.device_id,
            "entity_id": self.entity_id,
            "detail": self.detail,
            "since": self.since.isoformat(),
            "muted_until": muted_until.isoformat() if muted_until else None,
            "link": self.link,
        }
