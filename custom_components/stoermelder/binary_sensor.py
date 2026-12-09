"""Problem-Sensor je überwachter Integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import slugify

from .const import DOMAIN, Category
from .coordinator import StoermelderCoordinator
from .entity import StoermelderEntity


def unique_id_for(entry: ConfigEntry, monitored_entry_id: str) -> str:
    """Unique ID des Problem-Sensors einer Integration."""
    return f"{entry.entry_id}_entry_{monitored_entry_id}"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Je ausgewählter Integration einen Sensor; verwaiste entfernen."""
    coordinator: StoermelderCoordinator = entry.runtime_data.coordinator
    entities = []
    wanted: set[str] = set()
    for monitored_id in sorted(coordinator.selected_entries):
        monitored = hass.config_entries.async_get_entry(monitored_id)
        if monitored is None:
            continue
        wanted.add(unique_id_for(entry, monitored_id))
        entities.append(IntegrationProblemSensor(coordinator, monitored))

    ent_reg = er.async_get(hass)
    for reg_entry in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if reg_entry.domain == "binary_sensor" and reg_entry.unique_id not in wanted:
            ent_reg.async_remove(reg_entry.entity_id)

    async_add_entities(entities)


class IntegrationProblemSensor(StoermelderEntity, BinarySensorEntity):
    """An, wenn die Integration oder eine ihrer Entitäten eine offene Meldung hat."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _unrecorded_attributes = frozenset({"entry_id", *(str(c) for c in Category)})

    def __init__(
        self, coordinator: StoermelderCoordinator, monitored: ConfigEntry
    ) -> None:
        """Initialisieren."""
        super().__init__(coordinator)
        self.monitored_entry_id = monitored.entry_id
        self._attr_name = monitored.title
        self._attr_unique_id = unique_id_for(coordinator.entry, monitored.entry_id)
        self.entity_id = (
            f"binary_sensor.{DOMAIN}_{slugify(monitored.title) or monitored.domain}"
        )

    @property
    def is_on(self) -> bool:
        """Offene Meldungen vorhanden."""
        return bool(self.coordinator.issues_for_entry(self.monitored_entry_id))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Anzahl je Kategorie."""
        counts = {str(c): 0 for c in Category}
        for issue in self.coordinator.issues_for_entry(self.monitored_entry_id):
            counts[str(issue.category)] += 1
        return {"entry_id": self.monitored_entry_id, **counts}
