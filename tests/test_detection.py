"""Erkennung, Entprellung, Bündelung und Push-Nachrichten."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.stoermelder.const import (
    ACTION_MUTE_PREFIX,
    BATCH_WINDOW_SECONDS,
    DOMAIN,
)

from .conftest import add_entity

TOTAL = "sensor.stoermelder_offene_probleme"


async def _advance(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float
) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def _messages(calls) -> list[dict]:
    return [c.data for c in calls if c.data.get("message") != "clear_notification"]


async def test_integration_error_notifies_and_resolves(
    hass: HomeAssistant, freezer, setup_integration, monitored, notify_calls
) -> None:
    """Integrationsfehler: Push mit Buttons, danach Entwarnung mit gleichem Tag."""
    await setup_integration()
    monitored.mock_state(hass, ConfigEntryState.SETUP_RETRY, "Gerät antwortet nicht")
    await hass.async_block_till_done()

    state = hass.states.get(TOTAL)
    assert state.state == "1"
    assert state.attributes["severity"] == "critical"
    assert hass.states.get("binary_sensor.stoermelder_shelly").state == "on"
    assert notify_calls == []  # Sammelfenster läuft noch

    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert len(notify_calls) == 1
    data = notify_calls[0].data
    assert data["title"] == "Integration: Shelly"
    assert "Wartet auf Neuversuch" in data["message"]
    actions = data["data"]["actions"]
    assert actions[0]["action"].startswith(ACTION_MUTE_PREFIX)
    assert actions[1] == {
        "action": "URI",
        "title": "Home Assistant öffnen",
        "uri": "/lovelace/0?stoermelder=open",
    }
    tag = data["data"]["tag"]

    monitored.mock_state(hass, ConfigEntryState.LOADED)
    await hass.async_block_till_done()
    assert hass.states.get(TOTAL).state == "0"
    assert len(notify_calls) == 2
    resolved = notify_calls[1].data
    assert resolved["title"].startswith("Behoben:")
    assert resolved["data"]["tag"] == tag
    assert "actions" not in resolved["data"]


async def test_unavailable_waits_for_delay(
    hass: HomeAssistant, freezer, setup_integration, monitored, device, notify_calls
) -> None:
    """Kurze Aussetzer melden nichts; nach der Wartezeit schon."""
    entity_id = add_entity(hass, monitored, "sensor", "temp", device.id)
    hass.states.async_set(entity_id, "21.5")
    await setup_integration()

    hass.states.async_set(entity_id, "unavailable")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 10 * 60)
    assert hass.states.get(TOTAL).state == "0"

    hass.states.async_set(entity_id, "21.7")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 10 * 60)
    assert hass.states.get(TOTAL).state == "0"
    assert notify_calls == []

    hass.states.async_set(entity_id, "unavailable")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 15 * 60 + 1)
    assert hass.states.get("sensor.stoermelder_nicht_verfuegbar").state == "1"
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert len(_messages(notify_calls)) == 1
    assert "nicht verfügbar" in notify_calls[0].data["message"]


async def test_unavailable_suppressed_while_integration_down(
    hass: HomeAssistant, freezer, setup_integration, monitored, device, notify_calls
) -> None:
    """Fällt die Integration aus, kommen ihre Entitäten nicht zusätzlich."""
    entity_id = add_entity(hass, monitored, "sensor", "temp", device.id)
    hass.states.async_set(entity_id, "21.5")
    await setup_integration()

    monitored.mock_state(hass, ConfigEntryState.SETUP_ERROR)
    hass.states.async_set(entity_id, "unavailable")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 20 * 60)
    assert hass.states.get("sensor.stoermelder_integrationen").state == "1"
    assert hass.states.get("sensor.stoermelder_nicht_verfuegbar").state == "0"


async def test_many_unavailable_are_bundled(
    hass: HomeAssistant, freezer, setup_integration, monitored, device, notify_calls
) -> None:
    """Mehr als 3 Meldungen einer Integration ergeben eine Nachricht."""
    entity_ids = [
        add_entity(hass, monitored, "sensor", f"s{i}", device.id) for i in range(5)
    ]
    for entity_id in entity_ids:
        hass.states.async_set(entity_id, "1")
    await setup_integration(unavailable_minutes=0)

    for entity_id in entity_ids:
        hass.states.async_set(entity_id, "unavailable")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 1)
    assert hass.states.get("sensor.stoermelder_nicht_verfuegbar").state == "5"
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)

    messages = _messages(notify_calls)
    assert len(messages) == 1
    assert messages[0]["message"].startswith("5 Entitäten nicht verfügbar")
    tag = messages[0]["data"]["tag"]

    # Eine kommt zurück: nach dem Sammelfenster eine stille Aktualisierung
    count = len(notify_calls)
    hass.states.async_set(entity_ids[0], "1")
    await hass.async_block_till_done()
    assert len(notify_calls) == count
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert len(notify_calls) == count + 1
    update = notify_calls[-1].data
    assert update["data"]["tag"] == tag
    assert update["message"].startswith("4 Entitäten")
    assert update["data"]["alert_once"] is True

    # Alle übrigen kommen zurück: genau eine Entwarnung
    count = len(notify_calls)
    for entity_id in entity_ids[1:]:
        hass.states.async_set(entity_id, "1")
    await hass.async_block_till_done()
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert len(notify_calls) == count + 1
    assert notify_calls[-1].data["title"].startswith("Behoben:")
    assert notify_calls[-1].data["message"] == "Alle Meldungen sind behoben."


async def test_problem_sensor(
    hass: HomeAssistant, freezer, setup_integration, monitored, device, notify_calls
) -> None:
    """binary_sensor mit Geräteklasse problem."""
    entity_id = add_entity(hass, monitored, "binary_sensor", "fault", device.id)
    hass.states.async_set(entity_id, "off", {"device_class": "problem"})
    await setup_integration()
    hass.states.async_set(entity_id, "on", {"device_class": "problem"})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.stoermelder_geraetefehler").state == "1"
    assert hass.states.get(TOTAL).attributes["severity"] == "warning"


async def test_excluded_device_is_ignored(
    hass: HomeAssistant, setup_integration, monitored, device, notify_calls
) -> None:
    """Ausgeschlossene Geräte erzeugen keine Meldung."""
    entity_id = add_entity(hass, monitored, "binary_sensor", "fault", device.id)
    hass.states.async_set(entity_id, "on", {"device_class": "problem"})
    await setup_integration(excluded_devices=[device.id])
    assert hass.states.get(TOTAL).state == "0"


async def test_battery_and_update_go_to_digest(
    hass: HomeAssistant, freezer, setup_integration, monitored, device, notify_calls
) -> None:
    """Batterie und Updates kommen nicht sofort, sondern in der Zusammenfassung."""
    battery = add_entity(hass, monitored, "sensor", "battery", device.id)
    update = add_entity(hass, monitored, "update", "firmware", device.id)
    hass.states.async_set(
        battery, "12", {"device_class": "battery", "unit_of_measurement": "%"}
    )
    hass.states.async_set(
        update,
        "on",
        {"installed_version": "1.2", "latest_version": "1.3", "title": "Plug Firmware"},
    )
    await setup_integration()
    assert hass.states.get("sensor.stoermelder_batterie").state == "1"
    assert hass.states.get("sensor.stoermelder_updates").state == "1"
    assert hass.states.get(TOTAL).attributes["severity"] == "info"

    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert notify_calls == []

    entry = hass.config_entries.async_entries(DOMAIN)[0]
    entry.runtime_data.notifier.send_digest()
    await hass.async_block_till_done()
    assert len(notify_calls) == 1
    digest = notify_calls[0].data
    assert digest["title"] == "Störmelder: 1 Batterie schwach, 1 Update"
    assert "Batterie" in digest["message"]
    assert "Update: Plug Firmware" in digest["message"]
    assert digest["data"]["tag"] == "stoermelder_digest"


async def test_battery_above_threshold(
    hass: HomeAssistant, setup_integration, monitored, device, notify_calls
) -> None:
    """Über der Schwelle keine Meldung."""
    battery = add_entity(hass, monitored, "sensor", "battery", device.id)
    hass.states.async_set(
        battery, "55", {"device_class": "battery", "unit_of_measurement": "%"}
    )
    await setup_integration()
    assert hass.states.get("sensor.stoermelder_batterie").state == "0"


async def test_update_counter_sensor(
    hass: HomeAssistant, setup_integration, monitored, device, notify_calls
) -> None:
    """Bestätigter Zählsensor (z. B. TouchKio-Pakete) meldet Updates über 0."""
    counter = add_entity(hass, monitored, "sensor", "package_upgrades", device.id)
    hass.states.async_set(counter, "7")
    await setup_integration(update_sources=[counter])
    assert hass.states.get("sensor.stoermelder_updates").state == "1"
    hass.states.async_set(counter, "0")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.stoermelder_updates").state == "0"


async def test_repairs_of_watched_integration(
    hass: HomeAssistant, setup_integration, monitored, notify_calls
) -> None:
    """Repairs-Einträge der überwachten Integration zählen, fremde nicht."""
    await setup_integration()
    ir.async_create_issue(
        hass,
        "shelly",
        "firmware_old",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="firmware_old",
    )
    ir.async_create_issue(
        hass,
        "other",
        "x",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="x",
    )
    await hass.async_block_till_done()
    assert hass.states.get("sensor.stoermelder_reparaturen").state == "1"
    ir.async_delete_issue(hass, "shelly", "firmware_old")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.stoermelder_reparaturen").state == "0"


async def test_mute_action_from_phone(
    hass: HomeAssistant, freezer, setup_integration, monitored, notify_calls
) -> None:
    """Button „24 h stummschalten“ entfernt die Nachricht; nach Ablauf kommt sie wieder."""
    await setup_integration()
    monitored.mock_state(hass, ConfigEntryState.SETUP_ERROR)
    await hass.async_block_till_done()
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    action = notify_calls[0].data["data"]["actions"][0]["action"]
    tag = notify_calls[0].data["data"]["tag"]

    hass.bus.async_fire("mobile_app_notification_action", {"action": action})
    await hass.async_block_till_done()
    assert notify_calls[-1].data == {
        "message": "clear_notification",
        "data": {"group": "stoermelder", "tag": tag},
    }
    assert hass.states.get(TOTAL).state == "0"
    assert hass.states.get("sensor.stoermelder_integrationen").attributes["muted"] == 1

    count = len(notify_calls)
    await _advance(hass, freezer, 24 * 3600 + 1)
    assert hass.states.get(TOTAL).state == "1"
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert len(notify_calls) == count + 1


async def test_restart_does_not_renotify(
    hass: HomeAssistant, freezer, setup_integration, monitored, device, notify_calls
) -> None:
    """Nach einem Neuladen werden gemeldete Probleme nicht erneut gemeldet."""
    fault = add_entity(hass, monitored, "binary_sensor", "fault", device.id)
    hass.states.async_set(fault, "on", {"device_class": "problem"})
    entry = await setup_integration()
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert len(notify_calls) == 1

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert len(notify_calls) == 1
    assert hass.states.get("sensor.stoermelder_geraetefehler").state == "1"

    # Während des Neuladens behoben: Entwarnung
    await hass.config_entries.async_unload(entry.entry_id)
    hass.states.async_set(fault, "off", {"device_class": "problem"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert notify_calls[-1].data["title"].startswith("Behoben:")
