"""WebSocket-API und Frontend-Registrierung."""

from __future__ import annotations

from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from custom_components.stoermelder.const import FRONTEND_URL


async def test_subscribe_mute_unmute(
    hass: HomeAssistant, hass_ws_client, setup_integration, monitored, notify_calls
) -> None:
    """Abo liefert die Liste und jede Änderung; Stummschalten wirkt."""
    await setup_integration()
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({"type": "stoermelder/subscribe"})
    result = await client.receive_json()
    assert result["success"]
    event = await client.receive_json()
    assert event["event"] == {"issues": [], "severity": "ok", "loaded": True}

    monitored.mock_state(hass, ConfigEntryState.SETUP_ERROR)
    await hass.async_block_till_done()
    event = await client.receive_json()
    issues = event["event"]["issues"]
    assert len(issues) == 1
    item = issues[0]
    assert item["key"] == "integration:shelly_entry"
    assert item["category"] == "integration"
    assert item["priority"] == "immediate"
    assert item["link"] == "/config/integrations/integration/shelly"
    assert item["integration"]["title"] == "Shelly"
    assert item["muted_until"] is None
    assert event["event"]["severity"] == "critical"

    await client.send_json_auto_id(
        {"type": "stoermelder/mute", "key": "integration:shelly_entry"}
    )
    messages = [await client.receive_json(), await client.receive_json()]
    result = next(m for m in messages if m["type"] == "result")
    assert result["success"]
    event = next(m for m in messages if m["type"] == "event")
    assert event["event"]["issues"][0]["muted_until"] is not None
    assert event["event"]["severity"] == "ok"

    await client.send_json_auto_id(
        {"type": "stoermelder/unmute", "key": "integration:shelly_entry"}
    )
    messages = [await client.receive_json(), await client.receive_json()]
    event = next(m for m in messages if m["type"] == "event")
    assert event["event"]["issues"][0]["muted_until"] is None

    await client.send_json_auto_id({"type": "stoermelder/mute", "key": "gibt:esnicht"})
    result = await client.receive_json()
    assert not result["success"]
    assert result["error"]["code"] == "not_found"


async def test_frontend_registered(hass: HomeAssistant, setup_integration) -> None:
    """Das Badge-Modul wird ohne manuelle Ressource geladen."""
    await setup_integration()
    urls = hass.data[DATA_EXTRA_MODULE_URL].urls
    assert any(url.startswith(FRONTEND_URL) for url in urls)
