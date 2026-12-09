"""Koordinator: hält alle offenen Meldungen und verbindet Detektoren mit den Ausgaben."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.const import EVENT_STATE_CHANGED, STATE_UNAVAILABLE
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers.event import async_call_later, async_track_point_in_utc_time
from homeassistant.helpers.translation import async_load_integrations
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BATTERY_THRESHOLD,
    CONF_DECLINED_ENTRIES,
    CONF_ENTRIES,
    CONF_EXCLUDED_DEVICES,
    CONF_UNAVAILABLE_MINUTES,
    DEFAULT_BATTERY_THRESHOLD,
    DEFAULT_UNAVAILABLE_MINUTES,
    DOMAIN,
    IMMEDIATE_CATEGORIES,
    MUTE_HOURS,
    SIGNAL_ISSUES_UPDATED,
    Category,
    Severity,
)
from .detectors import (
    entities as entity_detector,
    integrations as integration_detector,
    repairs as repair_detector,
)
from .detectors.scope import ScopeResolver
from .models import Issue
from .store import StoermelderStore
from .util import is_watchable

if TYPE_CHECKING:
    from .notify import Notifier

_LOGGER = logging.getLogger(__name__)

# Ab wann die Wartezeit für „nicht verfügbar“ zählt: der erste Start in diesem
# HA-Lauf, nicht jedes Neuladen nach einer Optionsänderung.
DATA_FIRST_START = f"{DOMAIN}_first_start"

ENTITY_CATEGORIES = (
    Category.PROBLEM,
    Category.UNAVAILABLE,
    Category.BATTERY,
    Category.UPDATE,
)


class StoermelderCoordinator:
    """Zentrale Meldungsliste."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, store: StoermelderStore
    ) -> None:
        """Initialisieren."""
        self.hass = hass
        self.entry = entry
        self.store = store
        self.notifier: Notifier | None = None
        self.issues: dict[str, Issue] = {}
        self.scope = ScopeResolver(hass, entry)
        self.started = False
        self._start_time = dt_util.utcnow()
        self._pending_unavailable: dict[str, CALLBACK_TYPE] = {}
        self._mute_timers: dict[str, CALLBACK_TYPE] = {}
        self._unsubs: list[CALLBACK_TYPE] = []
        self._scan_seen: set[str] | None = None
        self._dirty = False
        self._rescan_unsub: CALLBACK_TYPE | None = None
        self._translations_requested: set[str] = set()
        # Folgemeldungen einer ausgefallenen Integration: intern behalten,
        # aber weder zählen noch melden.
        self._suppressed: set[str] = set()
        store.issues_provider = self._issues_for_storage

    # ------------------------------------------------------------------ Optionen

    @property
    def options(self) -> dict[str, Any]:
        """Optionen des Config Entries."""
        return dict(self.entry.options)

    @property
    def selected_entries(self) -> set[str]:
        """Ausgewählte Config Entries."""
        return set(self.entry.options.get(CONF_ENTRIES, []))

    @property
    def excluded_devices(self) -> set[str]:
        """Ausgeschlossene Geräte."""
        return set(self.entry.options.get(CONF_EXCLUDED_DEVICES, []))

    @property
    def unavailable_delay(self) -> timedelta:
        """Wartezeit für nicht verfügbare Entitäten."""
        return timedelta(
            minutes=self.entry.options.get(
                CONF_UNAVAILABLE_MINUTES, DEFAULT_UNAVAILABLE_MINUTES
            )
        )

    @property
    def battery_threshold(self) -> float:
        """Batterie-Schwelle in Prozent."""
        return float(
            self.entry.options.get(CONF_BATTERY_THRESHOLD, DEFAULT_BATTERY_THRESHOLD)
        )

    # ------------------------------------------------------------------ Lebenszyklus

    @callback
    def async_restore(self) -> None:
        """Gespeicherte Meldungen übernehmen (vor dem HA-Start sichtbar)."""
        for data in self.store.data["issues"].values():
            if (issue := Issue.from_storage(data)) is not None:
                self.issues[issue.key] = issue
        for key in self.store.muted_keys():
            self._schedule_mute_expiry(key)

    async def async_start(self) -> None:
        """Nach vollständigem HA-Start: Listener registrieren, einmal voll prüfen."""
        if self.started:
            return
        self.started = True
        self._start_time = self.hass.data.setdefault(DATA_FIRST_START, dt_util.utcnow())
        hass = self.hass
        self._unsubs.append(
            hass.bus.async_listen(
                EVENT_STATE_CHANGED,
                self._handle_state_changed,
                event_filter=self._filter_state_changed,
            )
        )
        self._unsubs.append(
            async_dispatcher_connect(
                hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._handle_entry_changed
            )
        )
        self._unsubs.append(
            hass.config_entries.flow.async_subscribe_flow(self._handle_flow_changed)
        )
        self._unsubs.append(
            hass.bus.async_listen(
                er.EVENT_ENTITY_REGISTRY_UPDATED, self._handle_entity_registry
            )
        )
        self._unsubs.append(
            hass.bus.async_listen(
                dr.EVENT_DEVICE_REGISTRY_UPDATED, self._handle_device_registry
            )
        )
        self._unsubs.append(
            hass.bus.async_listen(
                ir.EVENT_REPAIRS_ISSUE_REGISTRY_UPDATED, self._handle_repairs
            )
        )
        self.async_full_scan()

    async def async_shutdown(self) -> None:
        """Alle Listener und Timer beenden, Zustand speichern."""
        self.started = False
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        for cancel in self._pending_unavailable.values():
            cancel()
        self._pending_unavailable.clear()
        for cancel in self._mute_timers.values():
            cancel()
        self._mute_timers.clear()
        if self._rescan_unsub:
            self._rescan_unsub()
            self._rescan_unsub = None
        await self.store.async_save_now()

    # ------------------------------------------------------------------ Prüfen

    @callback
    def async_full_scan(self) -> None:
        """Alles neu bewerten; was nicht mehr zutrifft, gilt als behoben."""
        self._scan_seen = set()
        self._dirty = False
        try:
            self.scope.rebuild(self.selected_entries, self.excluded_devices)
            for entry_id in self.selected_entries:
                self._evaluate_config_entry(entry_id)
            for entity_id in list(self.scope.entities):
                self._evaluate_entity(entity_id)
            self._evaluate_repairs()
            stale = set(self.issues) - self._scan_seen
        finally:
            self._scan_seen = None
        for key in stale:
            issue = self.issues.get(key)
            if issue is not None:
                # Nicht mehr im Zuständigkeitsbereich: zurückziehen, nicht „behoben“.
                self._clear(key, silent=self._out_of_scope(issue))
        for entity_id in list(self._pending_unavailable):
            if entity_id not in self.scope.entities:
                self._pending_unavailable.pop(entity_id)()
        if self._dirty or stale:
            self._changed()

    def _out_of_scope(self, issue: Issue) -> bool:
        """True, wenn Störmelder für diese Meldung nicht mehr zuständig ist."""
        if issue.category is Category.INTEGRATION:
            return issue.entry_id not in self.selected_entries
        if issue.category is Category.REPAIR:
            return issue.domain not in repair_detector.watched_domains(self)
        if issue.entity_id is None:
            return True
        return issue.category not in self.scope.entities.get(
            issue.entity_id, frozenset()
        )

    @callback
    def _schedule_full_scan(self) -> None:
        """Mehrere Registry-Änderungen zu einem Durchlauf zusammenfassen."""
        if self._rescan_unsub is not None:
            return

        @callback
        def _run(_now: datetime) -> None:
            self._rescan_unsub = None
            self.async_full_scan()

        self._rescan_unsub = async_call_later(self.hass, 1, _run)

    @callback
    def _evaluate_config_entry(self, entry_id: str) -> None:
        key = f"{Category.INTEGRATION}:{entry_id}"
        config_entry = self.hass.config_entries.async_get_entry(entry_id)
        if (
            config_entry is None
            or entry_id not in self.selected_entries
            or not is_watchable(config_entry)
        ):
            self._clear(key, silent=True)
            return
        if config_entry.state in integration_detector.TRANSIENT_STATES:
            # Neuversuch oder Neuladen läuft: bisherigen Befund behalten.
            self._keep(key)
            return
        issue = integration_detector.evaluate(self.hass, config_entry)
        if issue is None:
            self._clear(key)
        else:
            self._report(issue)

    @callback
    def _evaluate_entity(self, entity_id: str) -> None:
        categories = self.scope.entities.get(entity_id, frozenset())
        if not categories:
            if (cancel := self._pending_unavailable.pop(entity_id, None)) is not None:
                cancel()
            for category in ENTITY_CATEGORIES:
                self._clear(f"{category}:{entity_id}", silent=True)
            return
        state = self.hass.states.get(entity_id)
        if state is None:
            # Entität entfernt: Meldungen zurückziehen, nicht „behoben“.
            if (cancel := self._pending_unavailable.pop(entity_id, None)) is not None:
                cancel()
            for category in ENTITY_CATEGORIES:
                self._clear(f"{category}:{entity_id}", silent=True)
            return
        found = entity_detector.evaluate(self, entity_id, state, categories)
        for category in ENTITY_CATEGORIES:
            key = f"{category}:{entity_id}"
            if category not in categories:
                self._clear(key, silent=True)
            elif category is Category.UNAVAILABLE:
                self._handle_unavailable(entity_id, key, state, found.get(category))
            elif (issue := found.get(category)) is not None:
                self._report(issue)
            else:
                self._clear(key)

    @callback
    def _handle_unavailable(
        self, entity_id: str, key: str, state: Any, issue: Issue | None
    ) -> None:
        if (
            issue is None
            and state is not None
            and state.state == STATE_UNAVAILABLE
            and not self.entry_is_loaded(self.scope.entry_of(entity_id))
        ):
            # Die Integration lädt gerade neu oder ist ausgefallen: Die Entität ist
            # weiterhin nicht verfügbar, nur meldet das jetzt die Integration.
            if (cancel := self._pending_unavailable.pop(entity_id, None)) is not None:
                cancel()
            self._keep(key)
            if key in self.issues and key not in self._suppressed:
                self._suppressed.add(key)
                self._changed()
            return
        if issue is None:
            if (cancel := self._pending_unavailable.pop(entity_id, None)) is not None:
                cancel()
            self._clear(key)
            return
        if key in self.issues:
            self._report(issue)
            return
        if entity_id in self._pending_unavailable:
            return
        # Die Wartezeit zählt ab der Zustandsänderung, frühestens ab dem HA-Start.
        counted_from = max(issue.since, self._start_time)
        remaining = self.unavailable_delay - (dt_util.utcnow() - counted_from)
        remaining_s = max(remaining.total_seconds(), 0)

        @callback
        def _due(_now: datetime) -> None:
            self._pending_unavailable.pop(entity_id, None)
            categories = self.scope.entities.get(entity_id, frozenset())
            current_state = self.hass.states.get(entity_id)
            if current_state is None or Category.UNAVAILABLE not in categories:
                return
            found = entity_detector.evaluate(self, entity_id, current_state, categories)
            if (current := found.get(Category.UNAVAILABLE)) is not None:
                self._report(current)

        self._pending_unavailable[entity_id] = async_call_later(
            self.hass, remaining_s, _due
        )

    @callback
    def _evaluate_repairs(self) -> None:
        found = repair_detector.collect(self)
        for issue in found.values():
            self._report(issue)
        watched = repair_detector.watched_domains(self)
        for key, issue in list(self.issues.items()):
            if issue.category is Category.REPAIR and key not in found:
                self._clear(key, silent=issue.domain not in watched)

    @callback
    def async_load_translations(self, domains: set[str]) -> None:
        """Fehlende Übersetzungen für Repairs-Titel einmalig nachladen."""
        domains = domains - self._translations_requested
        if not domains:
            return
        self._translations_requested |= domains

        async def _load() -> None:
            await async_load_integrations(self.hass, domains)
            if self.started:
                self._evaluate_repairs()

        self.entry.async_create_background_task(
            self.hass, _load(), f"{DOMAIN}_translations"
        )

    # ------------------------------------------------------------------ Event-Handler

    @callback
    def _filter_state_changed(self, event_data: EventStateChangedData) -> bool:
        return event_data["entity_id"] in self.scope.entities

    @callback
    def _handle_state_changed(self, event: Event[EventStateChangedData]) -> None:
        self._evaluate_entity(event.data["entity_id"])

    @callback
    def _handle_entry_changed(
        self, change: ConfigEntryChange, config_entry: ConfigEntry
    ) -> None:
        if config_entry.domain == DOMAIN:
            return
        if change is ConfigEntryChange.UPDATED:
            if config_entry.entry_id in self.selected_entries:
                self._evaluate_config_entry(config_entry.entry_id)
                for entity_id in self.scope.entities_of_entry(config_entry.entry_id):
                    self._evaluate_entity(entity_id)
            return
        if change is ConfigEntryChange.REMOVED:
            self._forget_entry(config_entry.entry_id)
        self._schedule_full_scan()

    @callback
    def _forget_entry(self, entry_id: str) -> None:
        """Gelöschte Integration aus den Optionen nehmen (lädt Störmelder neu)."""
        options = dict(self.entry.options)
        changed = False
        for option in (CONF_ENTRIES, CONF_DECLINED_ENTRIES):
            values = list(options.get(option, []))
            if entry_id in values:
                values.remove(entry_id)
                options[option] = values
                changed = True
        if changed:
            self.hass.config_entries.async_update_entry(self.entry, options=options)

    @callback
    def _handle_flow_changed(self, _event: str, _flow_id: str) -> None:
        """Re-Auth-Flows starten oder enden."""
        for entry_id in self.selected_entries:
            self._evaluate_config_entry(entry_id)

    @callback
    def _handle_entity_registry(
        self, event: Event[er.EventEntityRegistryUpdatedData]
    ) -> None:
        self._schedule_full_scan()

    @callback
    def _handle_device_registry(
        self, event: Event[dr.EventDeviceRegistryUpdatedData]
    ) -> None:
        self._schedule_full_scan()

    @callback
    def _handle_repairs(self, event: Event[ir.EventIssueRegistryUpdatedData]) -> None:
        if event.data["domain"] == DOMAIN:
            return
        self._evaluate_repairs()

    # ------------------------------------------------------------------ Grundoperationen

    @callback
    def _keep(self, key: str) -> None:
        """Bestehende Meldung unverändert lassen (zählt im Scan als gesehen)."""
        if self._scan_seen is not None and key in self.issues:
            self._scan_seen.add(key)

    @callback
    def _report(self, issue: Issue) -> None:
        key = issue.key
        if self._scan_seen is not None:
            self._scan_seen.add(key)
        existing = self.issues.get(key)
        if existing is not None:
            if key in self._suppressed:
                # Integration läuft wieder, die Entität ist weiterhin betroffen.
                self._suppressed.discard(key)
                self._changed()
                if self.notifier is not None:
                    self.notifier.on_new(self.issues[key])
            if not existing.same_content(issue):
                issue.since = existing.since
                self.issues[key] = issue
                self._changed()
            return
        self.issues[key] = issue
        self._changed()
        if self.notifier is not None:
            self.notifier.on_new(issue)

    @callback
    def _clear(self, key: str, silent: bool = False) -> None:
        """Meldung entfernen.

        silent: Störmelder ist nicht mehr zuständig (abgewählt, ausgeschlossen,
        entfernt). Dann wird die Push-Nachricht nur gelöscht, ohne „Behoben“.
        Eine Stummschaltung bleibt bis zu ihrem Ablauf bestehen, damit ein
        flatterndes Problem stumm bleibt.
        """
        issue = self.issues.pop(key, None)
        if issue is None:
            return
        if key in self._suppressed:
            self._suppressed.discard(key)
            silent = True
        was_muted = self.store.muted_until(key) is not None
        self._changed()
        if self.notifier is None:
            return
        if silent:
            self.notifier.on_withdrawn(issue)
        else:
            self.notifier.on_resolved(issue, was_muted)

    @callback
    def _changed(self) -> None:
        if self._scan_seen is not None:
            self._dirty = True
            return
        self.store.schedule_save()
        async_dispatcher_send(self.hass, SIGNAL_ISSUES_UPDATED)

    def _issues_for_storage(self) -> dict[str, dict[str, Any]]:
        return {key: issue.as_storage() for key, issue in self.issues.items()}

    # ------------------------------------------------------------------ Stummschalten

    @callback
    def async_mute(self, keys: list[str], hours: float = MUTE_HOURS) -> None:
        """Meldungen stummschalten."""
        until = dt_util.utcnow() + timedelta(hours=hours)
        for key in keys:
            self.store.set_muted(key, until)
            self._schedule_mute_expiry(key)
        if self.notifier is not None:
            self.notifier.on_muted(keys)
        self._changed()

    @callback
    def async_unmute(self, key: str) -> None:
        """Stummschaltung aufheben; aktive Sofort-Meldungen werden erneut gemeldet."""
        if self.store.muted_until(key) is None:
            return
        self._cancel_mute(key)
        self._renotify(key)
        self._changed()

    @callback
    def _cancel_mute(self, key: str) -> None:
        self.store.clear_muted(key)
        if (cancel := self._mute_timers.pop(key, None)) is not None:
            cancel()

    @callback
    def _schedule_mute_expiry(self, key: str) -> None:
        until = self.store.muted_until(key)
        if (cancel := self._mute_timers.pop(key, None)) is not None:
            cancel()
        if until is None:
            self.store.clear_muted(key)
            return

        @callback
        def _expired(_now: datetime) -> None:
            self._mute_timers.pop(key, None)
            self.store.clear_muted(key)
            self._renotify(key)
            self._changed()

        self._mute_timers[key] = async_track_point_in_utc_time(
            self.hass, _expired, until
        )

    @callback
    def _renotify(self, key: str) -> None:
        issue = self.issues.get(key)
        if (
            issue is not None
            and issue.category in IMMEDIATE_CATEGORIES
            and self.notifier is not None
        ):
            self.notifier.on_new(issue)

    # ------------------------------------------------------------------ Auswertung

    def is_muted(self, key: str) -> bool:
        """True, wenn die Meldung stummgeschaltet ist."""
        return self.store.muted_until(key) is not None

    def is_suppressed(self, key: str) -> bool:
        """True, wenn die Meldung wegen einer ausgefallenen Integration ruht."""
        return key in self._suppressed

    def is_quiet(self, key: str) -> bool:
        """True, wenn für die Meldung keine Nachricht rausgehen soll."""
        return key in self._suppressed or self.is_muted(key)

    def visible_issues(self) -> dict[str, Issue]:
        """Alle Meldungen außer den ruhenden Folgemeldungen."""
        return {k: i for k, i in self.issues.items() if k not in self._suppressed}

    def active_issues(self) -> list[Issue]:
        """Sichtbare, nicht stummgeschaltete Meldungen."""
        return [i for k, i in self.visible_issues().items() if not self.is_muted(k)]

    def counts(self) -> dict[str, int]:
        """Anzahl nicht stummgeschalteter Meldungen je Kategorie."""
        result = {str(c): 0 for c in Category}
        for issue in self.active_issues():
            result[str(issue.category)] += 1
        return result

    def muted_counts(self) -> dict[str, int]:
        """Anzahl stummgeschalteter Meldungen je Kategorie."""
        result = {str(c): 0 for c in Category}
        for key, issue in self.visible_issues().items():
            if self.is_muted(key):
                result[str(issue.category)] += 1
        return result

    def severity(self) -> Severity:
        """Schwere für Badge und Sammelsensor."""
        active = self.active_issues()
        if any(i.category is Category.INTEGRATION for i in active):
            return Severity.CRITICAL
        if any(i.category in IMMEDIATE_CATEGORIES for i in active):
            return Severity.WARNING
        if active:
            return Severity.INFO
        return Severity.OK

    def issues_for_entry(self, entry_id: str) -> list[Issue]:
        """Nicht stummgeschaltete Meldungen einer Integration."""
        return [i for i in self.active_issues() if i.entry_id == entry_id]

    def api_list(self) -> list[dict[str, Any]]:
        """Liste für die WebSocket-API."""
        return [
            issue.as_api(self.store.muted_until(key))
            for key, issue in sorted(
                self.visible_issues().items(), key=lambda item: item[1].since
            )
        ]

    def entry_is_loaded(self, entry_id: str | None) -> bool:
        """True, wenn der Config Entry geladen ist."""
        if entry_id is None:
            return True
        config_entry = self.hass.config_entries.async_get_entry(entry_id)
        return (
            config_entry is not None and config_entry.state is ConfigEntryState.LOADED
        )
