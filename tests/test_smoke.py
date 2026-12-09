"""Smoke-Test."""

from homeassistant.core import HomeAssistant


async def test_setup(hass: HomeAssistant, setup_integration, notify_calls) -> None:
    """Einrichten klappt, Sensoren existieren."""
    await setup_integration()
    state = hass.states.get("sensor.stoermelder_offene_probleme")
    assert state is not None
    assert state.state == "0"
    assert state.attributes["severity"] == "ok"
