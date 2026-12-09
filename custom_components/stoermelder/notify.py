"""Push-Nachrichten über die Companion App."""

from __future__ import annotations

from datetime import datetime, time, timedelta
import hashlib
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.util import dt as dt_util

from .const import (
    ACTION_MUTE_PREFIX,
    BATCH_THRESHOLD,
    BATCH_WINDOW_SECONDS,
    CATEGORY_LABELS,
    CONF_DASHBOARD_PATH,
    CONF_DIGEST_TIME,
    CONF_NOTIFY_SERVICES,
    DAILY_CATEGORIES,
    DEFAULT_DASHBOARD_PATH,
    DEFAULT_DIGEST_TIME,
    DIGEST_TAG,
    DOMAIN,
    IMMEDIATE_CATEGORIES,
    NOTIFY_GROUP,
    URL_PARAM,
    Category,
)
from .models import Issue

if TYPE_CHECKING:
    from .coordinator import StoermelderCoordinator

_LOGGER = logging.getLogger(__name__)

EVENT_ACTION = "mobile_app_notification_action"
DIGEST_ITEMS_PER_CATEGORY = 5


def short_hash(text: str) -> str:
    """Kurzer, stabiler Hash für Tags und Aktionen."""
    return hashlib.sha1(text.encode()).hexdigest()[:10]


def parse_time(value: str) -> time:
    """HH:MM[:SS] lesen, bei Fehlern den Standard nehmen."""
    parsed = dt_util.parse_time(value) or dt_util.parse_time(DEFAULT_DIGEST_TIME)
    assert parsed is not None
    return parsed


class Notifier:
    """Sammelt, bündelt und verschickt Push-Nachrichten."""

    def __init__(
        self, hass: HomeAssistant, coordinator: StoermelderCoordinator
    ) -> None:
        """Initialisieren."""
        self.hass = hass
        self.coordinator = coordinator
        self.store = coordinator.store
        # Nur Schlüssel: beim Senden zählt der aktuelle Stand der Meldung.
        self._buffer: dict[str, None] = {}
        # Gebündelte Nachrichten, deren Inhalt sich geändert hat.
        self._dirty_tags: set[str] = set()
        self._flush_unsub: CALLBACK_TYPE | None = None
        self._unsubs: list[CALLBACK_TYPE] = []

    # ------------------------------------------------------------------ Lebenszyklus

    @callback
    def async_start(self) -> None:
        """Aktionen abonnieren, Zusammenfassung planen, Verpasstes nachholen."""
        self._unsubs.append(
            self.hass.bus.async_listen(EVENT_ACTION, self._handle_action)
        )
        digest_at = parse_time(
            self.coordinator.options.get(CONF_DIGEST_TIME, DEFAULT_DIGEST_TIME)
        )
        self._unsubs.append(
            async_track_time_change(
                self.hass,
                self._digest_due,
                hour=digest_at.hour,
                minute=digest_at.minute,
                second=digest_at.second,
            )
        )
        self._resend_unnotified()
        last = self.store.data["last_digest"]
        last_dt = dt_util.parse_datetime(last) if last else None
        if last_dt is None:
            self._mark_digest()
        elif dt_util.utcnow() - last_dt > timedelta(hours=24):
            self.send_digest()

    @callback
    def _resend_unnotified(self) -> None:
        """Aktive Sofort-Meldungen ohne Nachricht melden.

        Das betrifft Meldungen, deren Stummschaltung abgelaufen ist, während HA
        aus war, und Meldungen, die beim Stoppen noch im Sammelfenster lagen.
        """
        for key, issue in self.coordinator.issues.items():
            if issue.category in IMMEDIATE_CATEGORIES and not self.coordinator.is_muted(
                key
            ):
                self.on_new(issue)

    @callback
    def async_stop(self) -> None:
        """Listener beenden; ausstehende Nachrichten noch senden."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._flush_unsub is not None:
            self._flush_unsub()
            self._flush_unsub = None
        if self._buffer or self._dirty_tags:
            self._flush()

    # ------------------------------------------------------------------ Einstieg vom Koordinator

    @callback
    def on_new(self, issue: Issue) -> None:
        """Neue aktive Meldung."""
        if issue.category not in IMMEDIATE_CATEGORIES:
            return
        if self.coordinator.is_muted(issue.key):
            return
        if self.store.tag_for_key(issue.key) is not None:
            return
        self._buffer[issue.key] = None
        self._schedule_flush()

    @callback
    def on_resolved(self, issue: Issue, was_muted: bool) -> None:
        """Meldung behoben: Entwarnung, bei Bündeln erst wenn alle behoben sind."""
        if issue.key in self._buffer:
            del self._buffer[issue.key]
            return
        if (tag := self.store.tag_for_key(issue.key)) is None:
            return
        if self._remove_from_message(tag, issue.key):
            self._mark_dirty(tag)
            return
        self._dirty_tags.discard(tag)
        if was_muted:
            return
        owner = issue.integration_title or issue.domain or ""
        if tag == f"{DOMAIN}_{short_hash(issue.key)}":
            title, message = f"Behoben: {issue.title}", owner
        else:
            label = CATEGORY_LABELS[issue.category]
            title = f"Behoben: {label} {owner}".strip()
            message = "Alle Meldungen sind behoben."
        self._send(title=title, message=message, data={"tag": tag})

    @callback
    def on_withdrawn(self, issue: Issue) -> None:
        """Nicht mehr zuständig: Nachricht ohne Entwarnung entfernen."""
        if issue.key in self._buffer:
            del self._buffer[issue.key]
            return
        if (tag := self.store.tag_for_key(issue.key)) is None:
            return
        if self._remove_from_message(tag, issue.key):
            self._mark_dirty(tag)
            return
        self._dirty_tags.discard(tag)
        self._clear(tag)

    @callback
    def on_muted(self, keys: list[str]) -> None:
        """Meldungen wurden stummgeschaltet: Nachrichten entfernen oder kürzen."""
        touched: set[str] = set()
        for key in keys:
            self._buffer.pop(key, None)
            if (tag := self.store.tag_for_key(key)) is not None:
                self._remove_from_message(tag, key)
                touched.add(tag)
        for tag in touched:
            if self.store.data["messages"].get(tag):
                self._mark_dirty(tag)
            else:
                self._dirty_tags.discard(tag)
                self._clear(tag)

    # ------------------------------------------------------------------ Bündeln und Senden

    @callback
    def _schedule_flush(self) -> None:
        if self._flush_unsub is None:
            self._flush_unsub = async_call_later(
                self.hass, BATCH_WINDOW_SECONDS, self._flush_later
            )

    @callback
    def _mark_dirty(self, tag: str) -> None:
        self._dirty_tags.add(tag)
        self._schedule_flush()

    @callback
    def _flush_later(self, _now: datetime) -> None:
        self._flush_unsub = None
        self._flush()

    @callback
    def _flush(self) -> None:
        # Geänderte Bündel still aktualisieren
        for tag in sorted(self._dirty_tags):
            if keys := self.store.data["messages"].get(tag):
                self._send_bundle(tag, keys, quiet=True)
        self._dirty_tags.clear()

        issues = [
            issue
            for key in self._buffer
            if (issue := self.coordinator.issues.get(key)) is not None
            and not self.coordinator.is_muted(key)
        ]
        self._buffer.clear()
        groups: dict[tuple[str, str], list[Issue]] = {}
        for issue in issues:
            owner = issue.entry_id or issue.domain or issue.key
            groups.setdefault((owner, str(issue.category)), []).append(issue)
        for (owner, category), group in groups.items():
            if len(group) > BATCH_THRESHOLD:
                tag = f"{DOMAIN}_{short_hash(f'{owner}|{category}')}"
                existing = self.store.data["messages"].get(tag, [])
                keys = list(dict.fromkeys([*existing, *(i.key for i in group)]))
                self.store.data["messages"][tag] = keys
                self._send_bundle(tag, keys)
            else:
                for issue in group:
                    tag = f"{DOMAIN}_{short_hash(issue.key)}"
                    self.store.data["messages"][tag] = [issue.key]
                    self._send_single(tag, issue)
        self.store.schedule_save()

    def _remove_from_message(self, tag: str, key: str) -> list[str]:
        keys = [k for k in self.store.data["messages"].get(tag, []) if k != key]
        if keys:
            self.store.data["messages"][tag] = keys
        else:
            self.store.data["messages"].pop(tag, None)
        self.store.schedule_save()
        return keys

    def _actions(self, tag: str) -> list[dict[str, str]]:
        return [
            {
                "action": f"{ACTION_MUTE_PREFIX}{tag.removeprefix(f'{DOMAIN}_')}",
                "title": "24 h stummschalten",
            },
            self._open_action(),
        ]

    def _open_action(self) -> dict[str, str]:
        path = self.coordinator.options.get(CONF_DASHBOARD_PATH, DEFAULT_DASHBOARD_PATH)
        separator = "&" if "?" in path else "?"
        return {
            "action": "URI",
            "title": "Home Assistant öffnen",
            "uri": f"{path}{separator}{URL_PARAM}",
        }

    @callback
    def _send_single(self, tag: str, issue: Issue) -> None:
        label = CATEGORY_LABELS[issue.category]
        owner = issue.integration_title or issue.domain
        message = issue.title if not issue.detail else f"{issue.title} ({issue.detail})"
        self._send(
            title=f"{label}: {owner}" if owner else label,
            message=message,
            data={"tag": tag, "actions": self._actions(tag)},
        )

    @callback
    def _send_bundle(self, tag: str, keys: list[str], quiet: bool = False) -> None:
        issues = [i for k in keys if (i := self.coordinator.issues.get(k)) is not None]
        if not issues:
            return
        first = issues[0]
        label = CATEGORY_LABELS[first.category]
        owner = first.integration_title or first.domain or ""
        if first.category is Category.UNAVAILABLE:
            headline = f"{len(issues)} Entitäten nicht verfügbar"
        else:
            headline = f"{len(issues)} Meldungen"
        names = ", ".join(i.title for i in issues[:3])
        more = " …" if len(issues) > 3 else ""
        data: dict[str, Any] = {"tag": tag, "actions": self._actions(tag)}
        if quiet:
            # Aktualisierung einer bestehenden Nachricht: ohne Ton und Vibration
            data["alert_once"] = True
            data["push"] = {"interruption-level": "passive"}
        self._send(
            title=f"{label}: {owner}" if owner else label,
            message=f"{headline}: {names}{more}",
            data=data,
        )

    @callback
    def _clear(self, tag: str) -> None:
        self._send(message="clear_notification", data={"tag": tag})

    @callback
    def _send(
        self, message: str, data: dict[str, Any], title: str | None = None
    ) -> None:
        payload: dict[str, Any] = {
            "message": message,
            "data": {"group": NOTIFY_GROUP, **data},
        }
        if title:
            payload["title"] = title
        for service in self.coordinator.options.get(CONF_NOTIFY_SERVICES, []):
            if not self.hass.services.has_service("notify", service):
                _LOGGER.warning("Benachrichtigungsdienst notify.%s fehlt", service)
                continue
            self.hass.async_create_task(
                self.hass.services.async_call("notify", service, payload),
                f"{DOMAIN}_notify_{service}",
            )

    # ------------------------------------------------------------------ Aktionen

    @callback
    def _handle_action(self, event: Event) -> None:
        action = event.data.get("action", "")
        if not isinstance(action, str) or not action.startswith(ACTION_MUTE_PREFIX):
            return
        tag = f"{DOMAIN}_{action.removeprefix(ACTION_MUTE_PREFIX)}"
        keys = list(self.store.data["messages"].get(tag, []))
        if keys:
            self.coordinator.async_mute(keys)

    # ------------------------------------------------------------------ Tageszusammenfassung

    @callback
    def _digest_due(self, _now: datetime) -> None:
        self.send_digest()

    @callback
    def _mark_digest(self) -> None:
        self.store.data["last_digest"] = dt_util.utcnow().isoformat()
        self.store.schedule_save()

    @callback
    def send_digest(self) -> None:
        """Batterie- und Update-Meldungen zusammengefasst senden."""
        self._mark_digest()
        issues = [
            i
            for i in self.coordinator.active_issues()
            if i.category in DAILY_CATEGORIES
        ]
        if not issues:
            return
        by_category: dict[Category, list[Issue]] = {}
        for issue in sorted(issues, key=lambda i: i.since):
            by_category.setdefault(issue.category, []).append(issue)
        parts: list[str] = []
        lines: list[str] = []
        battery = by_category.get(Category.BATTERY, [])
        updates = by_category.get(Category.UPDATE, [])
        if battery:
            word = "Batterie" if len(battery) == 1 else "Batterien"
            parts.append(f"{len(battery)} {word} schwach")
        if updates:
            word = "Update" if len(updates) == 1 else "Updates"
            parts.append(f"{len(updates)} {word}")
        for group in (battery, updates):
            for issue in group[:DIGEST_ITEMS_PER_CATEGORY]:
                suffix = f" ({issue.detail})" if issue.detail else ""
                lines.append(f"• {issue.title}{suffix}")
            if len(group) > DIGEST_ITEMS_PER_CATEGORY:
                lines.append(
                    f"• … und {len(group) - DIGEST_ITEMS_PER_CATEGORY} weitere"
                )
        self._send(
            title=f"Störmelder: {', '.join(parts)}",
            message="\n".join(lines),
            data={"tag": DIGEST_TAG, "actions": [self._open_action()]},
        )
