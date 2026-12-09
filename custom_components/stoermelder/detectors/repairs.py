"""Offene Repairs-Einträge der überwachten Integrationen."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.translation import async_get_cached_translations

from ..const import DOMAIN, Category
from ..models import Issue

if TYPE_CHECKING:
    from ..coordinator import StoermelderCoordinator

ALWAYS_WATCHED = frozenset({"homeassistant"})
_IGNORED = frozenset({DOMAIN})
# Re-Auth meldet bereits die Kategorie „Integration“.
_COVERED_ELSEWHERE = frozenset({"config_entry_reauth"})


def _entries_by_domain(coordinator: StoermelderCoordinator) -> dict[str, list]:
    hass = coordinator.hass
    result: dict[str, list] = {}
    for entry_id in coordinator.selected_entries:
        if (entry := hass.config_entries.async_get_entry(entry_id)) is not None:
            result.setdefault(entry.domain, []).append(entry)
    return result


def watched_domains(coordinator: StoermelderCoordinator) -> set[str]:
    """Domains, deren Repairs-Einträge gemeldet werden."""
    return set(_entries_by_domain(coordinator)) | ALWAYS_WATCHED


def collect(coordinator: StoermelderCoordinator) -> dict[str, Issue]:
    """Alle relevanten Repairs-Einträge als Meldungen."""
    hass = coordinator.hass
    entries_by_domain = _entries_by_domain(coordinator)
    watched = set(entries_by_domain) | ALWAYS_WATCHED

    found: dict[str, Issue] = {}
    missing_translations: set[str] = set()
    for (domain, issue_id), entry in ir.async_get(hass).issues.items():
        owner = entry.issue_domain or domain
        if domain in _IGNORED or owner not in watched:
            continue
        if not entry.active or entry.dismissed_version is not None:
            continue
        if entry.translation_key in _COVERED_ELSEWHERE:
            continue
        title = _title(hass, domain, entry, missing_translations)
        config_entries = entries_by_domain.get(owner, [])
        single = config_entries[0] if len(config_entries) == 1 else None
        issue = Issue(
            category=Category.REPAIR,
            ref=f"{domain}:{issue_id}",
            title=title,
            detail=f"Schwere: {entry.severity}" if entry.severity else "",
            entry_id=single.entry_id if single else None,
            domain=owner,
            integration_title=single.title if single else owner,
            link="/config/repairs",
            since=entry.created,
        )
        found[issue.key] = issue
    if missing_translations:
        coordinator.async_load_translations(missing_translations)
    return found


def _title(hass, domain: str, entry: ir.IssueEntry, missing: set[str]) -> str:
    fallback = f"{domain}: {entry.issue_id}"
    if not entry.translation_key:
        return fallback
    translations = async_get_cached_translations(
        hass, hass.config.language, "issues", domain
    )
    if not translations:
        missing.add(domain)
        return fallback
    template = translations.get(
        f"component.{domain}.issues.{entry.translation_key}.title"
    )
    if not template:
        return fallback
    try:
        return template.format(**(entry.translation_placeholders or {}))
    except (KeyError, IndexError, ValueError):
        return template
