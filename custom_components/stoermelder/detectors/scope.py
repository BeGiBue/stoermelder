"""Welche Entität wird auf welche Kategorien geprüft?"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er

from ..const import (
    CONF_UPDATE_ADDONS,
    CONF_UPDATE_CORE,
    CONF_UPDATE_FIRMWARE,
    CONF_UPDATE_HACS,
    CONF_UPDATE_SOURCES,
    HACS_DOMAIN,
    HASSIO_DOMAIN,
    Category,
)

HASSIO_CORE_IDS = frozenset({"core", "supervisor", "OS", "host"})
ENTITY_BASE = frozenset({Category.PROBLEM, Category.UNAVAILABLE, Category.BATTERY})


class ScopeResolver:
    """Berechnet die überwachten Entitäten aus Optionen und Registries."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialisieren."""
        self.hass = hass
        self.entry = entry
        self.entities: dict[str, frozenset[Category]] = {}
        self._by_entry: dict[str, set[str]] = {}
        self._entry_of: dict[str, str] = {}

    @callback
    def rebuild(self, selected: set[str], excluded_devices: set[str]) -> None:
        """Zuständigkeiten neu berechnen."""
        ent_reg = er.async_get(self.hass)
        dev_reg = dr.async_get(self.hass)
        confirmed = set(self.entry.options.get(CONF_UPDATE_SOURCES, []))
        entities: dict[str, frozenset[Category]] = {}
        by_entry: dict[str, set[str]] = {}
        entry_of: dict[str, str] = {}
        for reg_entry in ent_reg.entities.values():
            categories = self._categories(
                reg_entry, selected, excluded_devices, confirmed, dev_reg
            )
            if not categories:
                continue
            entities[reg_entry.entity_id] = categories
            if reg_entry.config_entry_id:
                by_entry.setdefault(reg_entry.config_entry_id, set()).add(
                    reg_entry.entity_id
                )
                entry_of[reg_entry.entity_id] = reg_entry.config_entry_id
        self.entities = entities
        self._by_entry = by_entry
        self._entry_of = entry_of

    def entities_of_entry(self, entry_id: str) -> set[str]:
        """Überwachte Entitäten eines Config Entries."""
        return set(self._by_entry.get(entry_id, set()))

    def entry_of(self, entity_id: str) -> str | None:
        """Config Entry einer überwachten Entität."""
        return self._entry_of.get(entity_id)

    def _categories(
        self,
        reg_entry: er.RegistryEntry,
        selected: set[str],
        excluded_devices: set[str],
        confirmed: set[str],
        dev_reg: dr.DeviceRegistry,
    ) -> frozenset[Category]:
        if reg_entry.disabled_by is not None:
            return frozenset()
        if reg_entry.device_id and reg_entry.device_id in excluded_devices:
            return frozenset()
        categories: set[Category] = set()
        if reg_entry.entity_id in confirmed:
            categories.add(Category.UPDATE)
        entry_id = reg_entry.config_entry_id
        if entry_id is None:
            return frozenset(categories)
        config_entry = self.hass.config_entries.async_get_entry(entry_id)
        if config_entry is None:
            return frozenset(categories)
        is_selected = entry_id in selected
        if is_selected:
            categories |= ENTITY_BASE
        if reg_entry.domain == "update" and self._update_allowed(
            config_entry.domain, reg_entry, dev_reg, is_selected
        ):
            categories.add(Category.UPDATE)
        return frozenset(categories)

    def _update_allowed(
        self,
        integration_domain: str,
        reg_entry: er.RegistryEntry,
        dev_reg: dr.DeviceRegistry,
        is_selected: bool,
    ) -> bool:
        options = self.entry.options
        if integration_domain == HASSIO_DOMAIN:
            if self._is_hassio_core(reg_entry, dev_reg):
                return bool(options.get(CONF_UPDATE_CORE, True))
            return bool(options.get(CONF_UPDATE_ADDONS, True))
        if integration_domain == HACS_DOMAIN:
            return bool(options.get(CONF_UPDATE_HACS, True))
        return is_selected and bool(options.get(CONF_UPDATE_FIRMWARE, True))

    @staticmethod
    def _is_hassio_core(
        reg_entry: er.RegistryEntry, dev_reg: dr.DeviceRegistry
    ) -> bool:
        if reg_entry.device_id is None:
            return False
        device = dev_reg.async_get(reg_entry.device_id)
        if device is None:
            return False
        return any(
            domain == HASSIO_DOMAIN and ident in HASSIO_CORE_IDS
            for domain, ident in device.identifiers
        )
