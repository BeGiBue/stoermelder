"""Sammelsensoren."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, Category, Severity
from .coordinator import StoermelderCoordinator
from .entity import StoermelderEntity

SEVERITY_ICONS = {
    Severity.CRITICAL: "mdi:alert-octagon",
    Severity.WARNING: "mdi:alert",
    Severity.INFO: "mdi:information",
    Severity.OK: "mdi:check-circle",
}

CATEGORY_OBJECT_IDS = {
    Category.INTEGRATION: "integrationen",
    Category.PROBLEM: "geraetefehler",
    Category.REPAIR: "reparaturen",
    Category.UNAVAILABLE: "nicht_verfuegbar",
    Category.BATTERY: "batterie",
    Category.UPDATE: "updates",
}

CATEGORY_ICONS = {
    Category.INTEGRATION: "mdi:puzzle-remove",
    Category.PROBLEM: "mdi:alert-circle",
    Category.REPAIR: "mdi:wrench",
    Category.UNAVAILABLE: "mdi:lan-disconnect",
    Category.BATTERY: "mdi:battery-alert",
    Category.UPDATE: "mdi:package-up",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sensoren anlegen."""
    coordinator: StoermelderCoordinator = entry.runtime_data.coordinator
    entities: list[SensorEntity] = [TotalSensor(coordinator)]
    entities.extend(CategorySensor(coordinator, category) for category in Category)
    async_add_entities(entities)


class TotalSensor(StoermelderEntity, SensorEntity):
    """Anzahl aller offenen, nicht stummgeschalteten Meldungen."""

    _attr_translation_key = "total"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = None
    _unrecorded_attributes = frozenset({"severity", *(str(c) for c in Category)})

    def __init__(self, coordinator: StoermelderCoordinator) -> None:
        """Initialisieren."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_total"
        self.entity_id = f"sensor.{DOMAIN}_offene_probleme"

    @property
    def native_value(self) -> int:
        """Anzahl."""
        return len(self.coordinator.active_issues())

    @property
    def icon(self) -> str:
        """Icon nach Schwere."""
        return SEVERITY_ICONS[self.coordinator.severity()]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Schwere und Anzahl je Kategorie."""
        return {
            "severity": str(self.coordinator.severity()),
            **self.coordinator.counts(),
        }


class CategorySensor(StoermelderEntity, SensorEntity):
    """Anzahl offener Meldungen einer Kategorie."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"muted"})

    def __init__(self, coordinator: StoermelderCoordinator, category: Category) -> None:
        """Initialisieren."""
        super().__init__(coordinator)
        self.category = category
        self._attr_translation_key = str(category)
        self._attr_icon = CATEGORY_ICONS[category]
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{category}"
        self.entity_id = f"sensor.{DOMAIN}_{CATEGORY_OBJECT_IDS[category]}"

    @property
    def native_value(self) -> int:
        """Anzahl."""
        return self.coordinator.counts()[str(self.category)]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Anzahl stummgeschaltet."""
        return {"muted": self.coordinator.muted_counts()[str(self.category)]}
