"""Regressionstests zu den Befunden der unabhängigen Prüfung."""

from __future__ import annotations

from datetime import timedelta

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState, ConfigFlow
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    async_fire_time_changed,
    mock_config_flow,
    mock_integration,
    mock_platform,
)

from custom_components.stoermelder.const import BATCH_WINDOW_SECONDS, DOMAIN, Category
from custom_components.stoermelder.models import Issue

from .conftest import add_entity

TOTAL = "sensor.stoermelder_offene_probleme"


async def _advance(hass: HomeAssistant, freezer, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


class _Flow(ConfigFlow):
    VERSION = 1


class _ReauthFlow(ConfigFlow):
    VERSION = 1

    async def async_step_reauth(self, data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        return self.async_show_form(step_id="reauth_confirm")


async def test_setup_retry_does_not_flap(
    hass: HomeAssistant, freezer, setup_integration, notify_calls
) -> None:
    """Befund 1: Neuversuche erzeugen genau eine Nachricht, keine Entwarnungen."""

    async def _not_ready(hass, entry):
        raise ConfigEntryNotReady("offline")

    mock_integration(hass, MockModule("flaky", async_setup_entry=_not_ready))
    mock_platform(hass, "flaky.config_flow", None)
    with mock_config_flow("flaky", _Flow):
        flaky = MockConfigEntry(domain="flaky", title="Flaky", entry_id="flaky_entry")
        flaky.add_to_hass(hass)
        await setup_integration(entries=["shelly_entry", "flaky_entry"])
        await hass.config_entries.async_setup(flaky.entry_id)
        await hass.async_block_till_done()
        assert flaky.state is ConfigEntryState.SETUP_RETRY
        for _ in range(60):
            await _advance(hass, freezer, 30)
    assert len(notify_calls) == 1
    assert notify_calls[0].data["message"] == "Flaky: Wartet auf Neuversuch (offline)"
    assert hass.states.get(TOTAL).state == "1"


async def test_ignored_entries_are_not_offered_or_watched(
    hass: HomeAssistant, freezer, monitored, notify_calls
) -> None:
    """Befund 2: Ignorierte Discovery-Einträge tauchen nirgends auf."""
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "repairs", {})
    ignored = MockConfigEntry(
        domain="hue",
        title="Hue Bridge",
        entry_id="ign",
        source=config_entries.SOURCE_IGNORE,
    )
    ignored.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    default = next(k for k in result["data_schema"].schema if str(k) == "entries")
    assert default.default() == ["shelly_entry"]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"entries": ["shelly_entry"]}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "notify_services": ["mobile_app_phone"],
            "digest_time": "19:00:00",
            "dashboard_path": "/lovelace/0",
        },
    )
    await hass.async_block_till_done()
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert hass.states.get(TOTAL).state == "0"
    assert notify_calls == []

    # Auch eine später ignorierte Discovery erzeugt keine Nachfrage
    MockConfigEntry(
        domain="hue",
        title="Hue 2",
        entry_id="ign2",
        source=config_entries.SOURCE_IGNORE,
    ).add_to_hass(hass)
    await _advance(hass, freezer, 2)
    issues = [k for k in ir.async_get(hass).issues if k[0] == DOMAIN]
    assert issues == []


async def test_mute_expired_during_downtime_renotifies(
    hass: HomeAssistant, freezer, setup_integration, monitored, notify_calls
) -> None:
    """Befund 3a: Läuft die Stummschaltung ab, während HA aus ist, kommt die Meldung wieder."""
    entry = await setup_integration()
    monitored.mock_state(hass, ConfigEntryState.SETUP_ERROR)
    await hass.async_block_till_done()
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    action = notify_calls[0].data["data"]["actions"][0]["action"]
    hass.bus.async_fire("mobile_app_notification_action", {"action": action})
    await hass.async_block_till_done()
    count = len(notify_calls)

    await hass.config_entries.async_unload(entry.entry_id)
    freezer.tick(timedelta(hours=25))
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert len(notify_calls) == count + 1
    assert notify_calls[-1].data["title"] == "Integration: Shelly"


async def test_issue_without_message_is_sent_after_start(
    hass: HomeAssistant,
    freezer,
    setup_integration,
    monitored,
    notify_calls,
    hass_storage,
) -> None:
    """Befund 3b: Lag die Meldung beim Stoppen noch im Sammelfenster, kommt sie nach dem Start."""
    monitored.mock_state(hass, ConfigEntryState.SETUP_ERROR)
    issue = Issue(
        category=Category.INTEGRATION,
        ref="shelly_entry",
        title="Shelly: Einrichtung fehlgeschlagen",
        entry_id="shelly_entry",
        domain="shelly",
        integration_title="Shelly",
        link="/config/integrations/integration/shelly",
    )
    hass_storage[DOMAIN] = {
        "version": 1,
        "minor_version": 1,
        "key": DOMAIN,
        "data": {
            "issues": {issue.key: issue.as_storage()},
            "muted": {},
            "messages": {},
            "last_digest": None,
        },
    }
    await setup_integration()
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert len(notify_calls) == 1
    assert notify_calls[0].data["message"] == "Shelly: Einrichtung fehlgeschlagen"


async def test_bundle_resolution_sends_one_push(
    hass: HomeAssistant, freezer, setup_integration, monitored, device, notify_calls
) -> None:
    """Befund 4: Zehn gebündelte Entitäten kommen zurück, es gibt eine Entwarnung."""
    ids = [add_entity(hass, monitored, "sensor", f"s{i}", device.id) for i in range(10)]
    for entity_id in ids:
        hass.states.async_set(entity_id, "1")
    await setup_integration(unavailable_minutes=0)
    for entity_id in ids:
        hass.states.async_set(entity_id, "unavailable")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 1)
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    count = len(notify_calls)
    for entity_id in ids:
        hass.states.async_set(entity_id, "1")
    await hass.async_block_till_done()
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert len(notify_calls) - count == 1


async def test_reload_of_watched_integration_is_quiet(
    hass: HomeAssistant, freezer, setup_integration, device, notify_calls
) -> None:
    """Befund 5: Neuladen einer überwachten Integration erzeugt weder Entwarnung noch neue Meldung."""
    monitored = hass.config_entries.async_get_entry("shelly_entry")
    mock_platform(hass, "shelly.config_flow", None)
    with mock_config_flow("shelly", _Flow):
        entity_id = add_entity(hass, monitored, "sensor", "temp", device.id)
        hass.states.async_set(entity_id, "1")
        await setup_integration()
        hass.states.async_set(entity_id, "unavailable")
        await hass.async_block_till_done()
        await _advance(hass, freezer, 16 * 60)
        await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
        count = len(notify_calls)
        assert count == 1

        hass.config.components.add("shelly")
        assert await hass.config_entries.async_reload(monitored.entry_id)
        await hass.async_block_till_done()
        hass.states.async_set(entity_id, "unavailable", {"x": 1})
        await hass.async_block_till_done()
        await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
        await _advance(hass, freezer, 16 * 60)
        await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert len(notify_calls) == count
    assert hass.states.get("sensor.stoermelder_nicht_verfuegbar").state == "1"


async def test_mute_survives_flapping(
    hass: HomeAssistant, freezer, setup_integration, monitored, device, notify_calls
) -> None:
    """Befund 6: Kurz behoben und wieder da: die Stummschaltung gilt weiter."""
    fault = add_entity(hass, monitored, "binary_sensor", "fault", device.id)
    hass.states.async_set(fault, "off", {"device_class": "problem"})
    await setup_integration()
    hass.states.async_set(fault, "on", {"device_class": "problem"})
    await hass.async_block_till_done()
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    action = notify_calls[0].data["data"]["actions"][0]["action"]
    hass.bus.async_fire("mobile_app_notification_action", {"action": action})
    await hass.async_block_till_done()
    count = len(notify_calls)
    hass.states.async_set(fault, "off", {"device_class": "problem"})
    await hass.async_block_till_done()
    await _advance(hass, freezer, 60)
    hass.states.async_set(fault, "on", {"device_class": "problem"})
    await hass.async_block_till_done()
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert len(notify_calls) == count
    assert hass.states.get("sensor.stoermelder_geraetefehler").attributes["muted"] == 1


async def test_push_uses_current_text(
    hass: HomeAssistant, freezer, setup_integration, monitored, notify_calls
) -> None:
    """Befund 7: Ändert sich die Meldung im Sammelfenster, geht der neue Text raus."""
    await setup_integration()
    monitored.mock_state(hass, ConfigEntryState.SETUP_RETRY, "erster Grund")
    await hass.async_block_till_done()
    monitored.mock_state(hass, ConfigEntryState.SETUP_RETRY, "zweiter Grund")
    await hass.async_block_till_done()
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert (
        notify_calls[0].data["message"]
        == "Shelly: Wartet auf Neuversuch (zweiter Grund)"
    )


async def test_reauth_counts_once(
    hass: HomeAssistant, freezer, setup_integration, monitored, notify_calls
) -> None:
    """Befund 8: Re-Auth ergibt eine Meldung, nicht zusätzlich einen Repair."""
    mock_platform(hass, "shelly.config_flow", None)
    with mock_config_flow("shelly", _ReauthFlow):
        entry = await setup_integration()
        monitored.async_start_reauth(hass)
        await hass.async_block_till_done()
        await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
        keys = sorted(entry.runtime_data.coordinator.issues)
        assert keys == ["integration:shelly_entry"]
        assert len(notify_calls) == 1
        assert "Neue Anmeldung nötig" in notify_calls[0].data["message"]

        flows = hass.config_entries.flow.async_progress()
        hass.config_entries.flow.async_abort(flows[0]["flow_id"])
        await hass.async_block_till_done()
        assert entry.runtime_data.coordinator.issues == {}


async def test_remove_entry_deletes_questions(
    hass: HomeAssistant, setup_integration
) -> None:
    """Befund 10: Beim Löschen von Störmelder verschwinden seine Nachfragen."""
    assert await async_setup_component(hass, "repairs", {})
    entry = await setup_integration()
    MockConfigEntry(domain="zha", title="Zigbee", entry_id="zha_entry").add_to_hass(
        hass
    )
    entry.runtime_data.discovery.async_check()
    assert [k for k in ir.async_get(hass).issues if k[0] == DOMAIN]
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert [k for k in ir.async_get(hass).issues if k[0] == DOMAIN] == []


async def test_options_reload_keeps_waiting_time(
    hass: HomeAssistant, freezer, setup_integration, monitored, device, notify_calls
) -> None:
    """Befund 11: Neuladen nach einer Optionsänderung startet die Wartezeit nicht neu."""
    entity_id = add_entity(hass, monitored, "sensor", "temp", device.id)
    hass.states.async_set(entity_id, "1")
    entry = await setup_integration()
    hass.states.async_set(entity_id, "unavailable")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 10 * 60)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "battery_threshold": 15}
    )
    await hass.async_block_till_done()
    await _advance(hass, freezer, 6 * 60)
    assert hass.states.get("sensor.stoermelder_nicht_verfuegbar").state == "1"


async def test_deselecting_integration_sends_no_all_clear(
    hass: HomeAssistant, freezer, setup_integration, monitored, device, notify_calls
) -> None:
    """Befund 12: Abwählen zieht die Nachricht zurück, ohne „Behoben“."""
    fault = add_entity(hass, monitored, "binary_sensor", "fault", device.id)
    hass.states.async_set(fault, "on", {"device_class": "problem"})
    entry = await setup_integration()
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    tag = notify_calls[0].data["data"]["tag"]
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "entries": []}
    )
    await hass.async_block_till_done()
    assert notify_calls[-1].data == {
        "message": "clear_notification",
        "data": {"group": "stoermelder", "tag": tag},
    }
    assert not any(
        str(c.data.get("title", "")).startswith("Behoben") for c in notify_calls
    )


async def test_removed_integration_is_forgotten(
    hass: HomeAssistant, freezer, setup_integration, monitored
) -> None:
    """Befund 14: Eine gelöschte Integration verschwindet aus Optionen und Sensoren."""
    entry = await setup_integration()
    assert hass.states.get("binary_sensor.stoermelder_shelly") is not None
    await hass.config_entries.async_remove(monitored.entry_id)
    await hass.async_block_till_done()
    await _advance(hass, freezer, 2)
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    assert "shelly_entry" not in entry.options["entries"]
    assert hass.states.get("binary_sensor.stoermelder_shelly") is None


async def test_unavailable_hidden_while_integration_down(
    hass: HomeAssistant, freezer, setup_integration, monitored, device, notify_calls
) -> None:
    """N1: Fällt die Integration aus, zählt ihre Folgemeldung nicht mit."""
    entity_id = add_entity(hass, monitored, "sensor", "temp", device.id)
    hass.states.async_set(entity_id, "1")
    await setup_integration()
    hass.states.async_set(entity_id, "unavailable")
    await hass.async_block_till_done()
    await _advance(hass, freezer, 16 * 60)
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert hass.states.get("sensor.stoermelder_nicht_verfuegbar").state == "1"
    count = len(notify_calls)

    monitored.mock_state(hass, ConfigEntryState.SETUP_ERROR)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.stoermelder_nicht_verfuegbar").state == "0"
    assert hass.states.get(TOTAL).state == "1"
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)

    monitored.mock_state(hass, ConfigEntryState.LOADED)
    await hass.async_block_till_done()
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    assert hass.states.get("sensor.stoermelder_nicht_verfuegbar").state == "1"
    # Integrationsfehler gemeldet und behoben; die Folgemeldung kommt nicht erneut
    titles = [c.data.get("title", "") for c in notify_calls[count:]]
    assert titles == [
        "Integration: Shelly",
        "Behoben: Shelly: Einrichtung fehlgeschlagen",
    ]


async def test_deleted_entity_sends_no_all_clear(
    hass: HomeAssistant, freezer, setup_integration, monitored, device, notify_calls
) -> None:
    """N2: Wird eine Entität gelöscht, verschwindet die Nachricht ohne „Behoben“."""
    entity_id = add_entity(hass, monitored, "binary_sensor", "fault", device.id)
    hass.states.async_set(entity_id, "on", {"device_class": "problem"})
    await setup_integration()
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    count = len(notify_calls)
    hass.states.async_remove(entity_id)
    er.async_get(hass).async_remove(entity_id)
    await hass.async_block_till_done()
    await _advance(hass, freezer, 2)
    new = [c.data for c in notify_calls[count:]]
    assert len(new) == 1
    assert new[0]["message"] == "clear_notification"


async def test_disabling_failed_integration_sends_no_all_clear(
    hass: HomeAssistant, freezer, setup_integration, monitored, notify_calls
) -> None:
    """N3: Deaktivieren einer fehlerhaften Integration zieht die Nachricht zurück."""
    await setup_integration()
    monitored.mock_state(hass, ConfigEntryState.SETUP_ERROR)
    await hass.async_block_till_done()
    await _advance(hass, freezer, BATCH_WINDOW_SECONDS + 1)
    count = len(notify_calls)
    await hass.config_entries.async_set_disabled_by(
        monitored.entry_id, config_entries.ConfigEntryDisabler.USER
    )
    # Beim Deaktivieren entlädt HA den Eintrag und setzt NOT_LOADED.
    monitored.mock_state(hass, ConfigEntryState.NOT_LOADED)
    await hass.async_block_till_done()
    new = [c.data for c in notify_calls[count:]]
    assert len(new) == 1
    assert new[0]["message"] == "clear_notification"
    assert hass.states.get(TOTAL).state == "0"
