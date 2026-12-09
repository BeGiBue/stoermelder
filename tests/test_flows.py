"""Config Flow, Options Flow und Nachfragen über Repairs."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.components.repairs import DOMAIN as REPAIRS_DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.stoermelder.const import (
    CONF_DECLINED_ENTRIES,
    CONF_DECLINED_UPDATE_SOURCES,
    CONF_ENTRIES,
    CONF_UPDATE_SOURCES,
    DOMAIN,
)

from .conftest import add_entity


async def test_config_flow(hass: HomeAssistant, monitored, notify_calls) -> None:
    """Auswahl und Benachrichtigung; nicht gewählte gelten als abgelehnt."""
    other = MockConfigEntry(domain="hue", title="Hue", entry_id="hue_entry")
    other.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ENTRIES: ["shelly_entry"]}
    )
    assert result["step_id"] == "notify"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "notify_services": ["mobile_app_phone"],
            "digest_time": "08:30:00",
            "dashboard_path": "lovelace/home",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    options = result["options"]
    assert options[CONF_ENTRIES] == ["shelly_entry"]
    assert options[CONF_DECLINED_ENTRIES] == ["hue_entry"]
    assert options["dashboard_path"] == "/lovelace/home"
    assert options["unavailable_minutes"] == 15
    assert options["battery_threshold"] == 20


async def test_single_instance(hass: HomeAssistant, setup_integration) -> None:
    """Nur eine Instanz."""
    await setup_integration()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


async def test_options_thresholds(hass: HomeAssistant, setup_integration) -> None:
    """Schwellen ändern lädt neu und übernimmt die Werte."""
    entry = await setup_integration()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "thresholds"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"unavailable_minutes": 30, "battery_threshold": 15}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["unavailable_minutes"] == 30
    assert entry.options["battery_threshold"] == 15
    assert entry.options[CONF_ENTRIES] == ["shelly_entry"]


async def _fix(hass: HomeAssistant, issue_id: str, choice: str) -> None:
    flow_manager = hass.data[REPAIRS_DOMAIN]["flow_manager"]
    result = await flow_manager.async_init(DOMAIN, data={"issue_id": issue_id})
    assert result["type"] is FlowResultType.MENU
    result = await flow_manager.async_configure(
        result["flow_id"], {"next_step_id": choice}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


async def test_new_integration_question(hass: HomeAssistant, setup_integration) -> None:
    """Eine neue Integration erzeugt eine Nachfrage; Annehmen nimmt sie auf."""
    assert await async_setup_component(hass, REPAIRS_DOMAIN, {})
    entry = await setup_integration()
    new = MockConfigEntry(domain="zha", title="Zigbee", entry_id="zha_entry")
    new.add_to_hass(hass)
    await hass.async_block_till_done()
    registry = ir.async_get(hass)
    # Discovery fasst Änderungen eine Sekunde zusammen
    entry.runtime_data.discovery.async_check()
    issue = registry.async_get_issue(DOMAIN, "new_integration_zha_entry")
    assert issue is not None
    assert issue.translation_placeholders == {"title": "Zigbee", "domain": "zha"}

    await _fix(hass, "new_integration_zha_entry", "accept")
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert "zha_entry" in entry.options[CONF_ENTRIES]
    assert registry.async_get_issue(DOMAIN, "new_integration_zha_entry") is None


async def test_declined_integration_is_not_asked_again(
    hass: HomeAssistant, setup_integration
) -> None:
    """Abgelehnte Integrationen erzeugen keine Nachfrage mehr."""
    assert await async_setup_component(hass, REPAIRS_DOMAIN, {})
    await setup_integration()
    new = MockConfigEntry(domain="zha", title="Zigbee", entry_id="zha_entry")
    new.add_to_hass(hass)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    entry.runtime_data.discovery.async_check()
    await _fix(hass, "new_integration_zha_entry", "decline")
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert "zha_entry" in entry.options[CONF_DECLINED_ENTRIES]
    entry.runtime_data.discovery.async_check()
    assert (
        ir.async_get(hass).async_get_issue(DOMAIN, "new_integration_zha_entry") is None
    )


async def test_update_source_suggestion(
    hass: HomeAssistant, setup_integration, monitored, device
) -> None:
    """Ein Zählsensor wird vorgeschlagen und nach Bestätigung überwacht."""
    assert await async_setup_component(hass, REPAIRS_DOMAIN, {})
    counter = add_entity(
        hass,
        monitored,
        "sensor",
        "package_upgrades",
        device.id,
        original_name="Package Upgrades",
    )
    last = add_entity(
        hass,
        monitored,
        "sensor",
        "last_update",
        device.id,
        original_device_class="timestamp",
    )
    hass.states.async_set(counter, "3")
    hass.states.async_set(
        last, "2026-12-09T10:00:00+00:00", {"device_class": "timestamp"}
    )
    await setup_integration()

    registry = ir.async_get(hass)
    assert registry.async_get_issue(DOMAIN, f"update_source_{counter}") is not None
    assert registry.async_get_issue(DOMAIN, f"update_source_{last}") is None

    await _fix(hass, f"update_source_{counter}", "accept")
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.options[CONF_UPDATE_SOURCES] == [counter]
    assert counter not in entry.options[CONF_DECLINED_UPDATE_SOURCES]
    assert hass.states.get("sensor.stoermelder_updates").state == "1"
