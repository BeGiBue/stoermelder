"""Entitäts-Kategorien: nicht verfügbar, Problem-Sensor, Batterie, Update."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.const import PERCENTAGE, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import State
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from ..const import Category
from ..models import Issue
from . import updates

if TYPE_CHECKING:
    from ..coordinator import StoermelderCoordinator


def _local(when) -> str:
    return dt_util.as_local(when).strftime("%d.%m. %H:%M")


def evaluate(
    coordinator: StoermelderCoordinator,
    entity_id: str,
    state: State,
    categories: frozenset[Category],
) -> dict[Category, Issue]:
    """Alle zutreffenden Meldungen einer Entität."""
    hass = coordinator.hass
    reg_entry = er.async_get(hass).async_get(entity_id)
    entry_id = reg_entry.config_entry_id if reg_entry else None
    config_entry = hass.config_entries.async_get_entry(entry_id) if entry_id else None
    device_id = reg_entry.device_id if reg_entry else None
    base = {
        "entry_id": entry_id,
        "domain": config_entry.domain if config_entry else None,
        "integration_title": config_entry.title if config_entry else None,
        "device_id": device_id,
        "entity_id": entity_id,
    }
    link = f"/config/devices/device/{device_id}" if device_id else "/config/entities"
    device_class = state.attributes.get("device_class")
    name = state.name
    found: dict[Category, Issue] = {}

    if (
        Category.UNAVAILABLE in categories
        and state.state == STATE_UNAVAILABLE
        and not state.attributes.get("restored")
        and coordinator.entry_is_loaded(entry_id)
    ):
        found[Category.UNAVAILABLE] = Issue(
            category=Category.UNAVAILABLE,
            ref=entity_id,
            title=f"{name} nicht verfügbar",
            detail=f"seit {_local(state.last_changed)}",
            link=link,
            since=state.last_changed,
            **base,
        )

    if (
        Category.PROBLEM in categories
        and state.domain == "binary_sensor"
        and device_class == "problem"
        and state.state == STATE_ON
    ):
        found[Category.PROBLEM] = Issue(
            category=Category.PROBLEM,
            ref=entity_id,
            title=f"Gerätefehler: {name}",
            detail=f"seit {_local(state.last_changed)}",
            link=link,
            **base,
        )

    if Category.BATTERY in categories and device_class == "battery":
        issue: Issue | None = None
        if state.domain == "binary_sensor" and state.state == STATE_ON:
            issue = Issue(
                category=Category.BATTERY,
                ref=entity_id,
                title=f"Batterie schwach: {name}",
                link=link,
                **base,
            )
        elif (
            state.domain == "sensor"
            and state.attributes.get("unit_of_measurement") == PERCENTAGE
        ):
            try:
                level = float(state.state)
            except ValueError:
                level = None
            if level is not None and level < coordinator.battery_threshold:
                issue = Issue(
                    category=Category.BATTERY,
                    ref=entity_id,
                    title=f"Batterie {name}: {level:g} %",
                    detail=f"unter {coordinator.battery_threshold:g} %",
                    link=link,
                    **base,
                )
        if issue is not None:
            found[Category.BATTERY] = issue

    if Category.UPDATE in categories:
        is_counter = state.domain != "update"
        if (issue := updates.evaluate(state, base, link, is_counter)) is not None:
            found[Category.UPDATE] = issue

    return found
