"""WebSocket-API für Badge und Popup."""

from __future__ import annotations

from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
import voluptuous as vol

from .const import DOMAIN, MUTE_HOURS, SIGNAL_ISSUES_UPDATED
from .coordinator import StoermelderCoordinator


@callback
def async_register(hass: HomeAssistant) -> None:
    """Befehle registrieren (einmal pro HA-Lauf)."""
    websocket_api.async_register_command(hass, ws_subscribe)
    websocket_api.async_register_command(hass, ws_mute)
    websocket_api.async_register_command(hass, ws_unmute)


def _coordinator(hass: HomeAssistant) -> StoermelderCoordinator | None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        return None
    return entries[0].runtime_data.coordinator


def _payload(coordinator: StoermelderCoordinator | None) -> dict[str, Any]:
    if coordinator is None:
        return {"issues": [], "severity": "ok", "loaded": False}
    return {
        "issues": coordinator.api_list(),
        "severity": str(coordinator.severity()),
        "loaded": True,
    }


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@callback
def ws_subscribe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Liste sofort senden, danach bei jeder Änderung."""
    msg_id = msg["id"]

    @callback
    def _send() -> None:
        connection.send_message(
            websocket_api.event_message(msg_id, _payload(_coordinator(hass)))
        )

    connection.subscriptions[msg_id] = async_dispatcher_connect(
        hass, SIGNAL_ISSUES_UPDATED, _send
    )
    connection.send_result(msg_id)
    _send()


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/mute",
        vol.Required("key"): str,
        vol.Optional("hours", default=MUTE_HOURS): vol.All(
            vol.Coerce(float), vol.Range(min=0.1, max=24 * 365)
        ),
    }
)
@websocket_api.require_admin
@callback
def ws_mute(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Meldung stummschalten."""
    coordinator = _coordinator(hass)
    if coordinator is None or msg["key"] not in coordinator.issues:
        connection.send_error(msg["id"], "not_found", "Meldung nicht gefunden")
        return
    coordinator.async_mute([msg["key"]], msg["hours"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/unmute", vol.Required("key"): str}
)
@websocket_api.require_admin
@callback
def ws_unmute(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Stummschaltung aufheben."""
    coordinator = _coordinator(hass)
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", "Störmelder nicht geladen")
        return
    coordinator.async_unmute(msg["key"])
    connection.send_result(msg["id"])
