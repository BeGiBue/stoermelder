"""Gemeinsame Basis der Entitäten."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, NAME, SIGNAL_ISSUES_UPDATED, VERSION
from .coordinator import StoermelderCoordinator


class StoermelderEntity(Entity):
    """Hängt am Dienst-Gerät und aktualisiert sich bei jeder Änderung."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, coordinator: StoermelderCoordinator) -> None:
        """Initialisieren."""
        self.coordinator = coordinator
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.entry_id)},
            name=NAME,
            manufacturer="Störmelder",
            sw_version=VERSION,
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        """Änderungen abonnieren."""
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_ISSUES_UPDATED, self.async_write_ha_state
            )
        )
