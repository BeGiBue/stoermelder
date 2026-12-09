"""Gemeinsame Fixtures."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    async_mock_service,
    mock_integration,
)

from custom_components.stoermelder.const import (
    CONF_BATTERY_THRESHOLD,
    CONF_DASHBOARD_PATH,
    CONF_DECLINED_ENTRIES,
    CONF_DECLINED_UPDATE_SOURCES,
    CONF_DIGEST_TIME,
    CONF_ENTRIES,
    CONF_EXCLUDED_DEVICES,
    CONF_NOTIFY_SERVICES,
    CONF_UNAVAILABLE_MINUTES,
    CONF_UPDATE_ADDONS,
    CONF_UPDATE_CORE,
    CONF_UPDATE_FIRMWARE,
    CONF_UPDATE_HACS,
    CONF_UPDATE_SOURCES,
    DOMAIN,
)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Custom Integrations in allen Tests erlauben."""
    return


@pytest.fixture
def notify_calls(hass: HomeAssistant) -> list[ServiceCall]:
    """Gemockter Companion-App-Dienst."""
    return async_mock_service(hass, "notify", "mobile_app_phone")


async def _true(*_args: Any) -> bool:
    return True


@pytest.fixture
def monitored(hass: HomeAssistant) -> MockConfigEntry:
    """Eine überwachte, geladene Integration."""
    mock_integration(
        hass,
        MockModule("shelly", async_setup_entry=_true, async_unload_entry=_true),
    )
    entry = MockConfigEntry(domain="shelly", title="Shelly", entry_id="shelly_entry")
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    return entry


@pytest.fixture
def device(hass: HomeAssistant, monitored: MockConfigEntry) -> dr.DeviceEntry:
    """Ein Gerät der überwachten Integration."""
    return dr.async_get(hass).async_get_or_create(
        config_entry_id=monitored.entry_id,
        identifiers={("shelly", "dev1")},
        name="Küche Plug",
    )


def base_options(**changes: Any) -> dict[str, Any]:
    """Optionen wie nach dem Config Flow."""
    options = {
        CONF_ENTRIES: ["shelly_entry"],
        CONF_DECLINED_ENTRIES: [],
        CONF_NOTIFY_SERVICES: ["mobile_app_phone"],
        CONF_DIGEST_TIME: "19:00:00",
        CONF_DASHBOARD_PATH: "/lovelace/0",
        CONF_EXCLUDED_DEVICES: [],
        CONF_UNAVAILABLE_MINUTES: 15,
        CONF_BATTERY_THRESHOLD: 20,
        CONF_UPDATE_CORE: True,
        CONF_UPDATE_ADDONS: True,
        CONF_UPDATE_HACS: True,
        CONF_UPDATE_FIRMWARE: True,
        CONF_UPDATE_SOURCES: [],
        CONF_DECLINED_UPDATE_SOURCES: [],
    }
    options.update(changes)
    return options


@pytest.fixture
def setup_integration(
    hass: HomeAssistant, monitored: MockConfigEntry
) -> Callable[..., Awaitable[MockConfigEntry]]:
    """Störmelder mit Optionen einrichten."""

    async def _setup(**changes: Any) -> MockConfigEntry:
        assert await async_setup_component(hass, "http", {})
        entry = MockConfigEntry(
            domain=DOMAIN, title="Störmelder", options=base_options(**changes)
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry

    return _setup


def add_entity(
    hass: HomeAssistant,
    monitored: MockConfigEntry,
    domain: str,
    object_id: str,
    device_id: str | None = None,
    **kwargs: Any,
) -> str:
    """Entität in der Registry der überwachten Integration anlegen."""
    reg_entry = er.async_get(hass).async_get_or_create(
        domain,
        "shelly",
        object_id,
        suggested_object_id=object_id,
        config_entry=monitored,
        device_id=device_id,
        **kwargs,
    )
    return reg_entry.entity_id
