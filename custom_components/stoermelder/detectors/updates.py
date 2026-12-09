"""Updates: update.*-Entitäten und bestätigte Zählsensoren."""

from __future__ import annotations

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import State

from ..const import Category
from ..models import Issue


def evaluate(state: State, base: dict, link: str, is_counter: bool) -> Issue | None:
    """Update-Meldung oder None."""
    name = state.name
    if state.domain == "update":
        if state.state != STATE_ON:
            return None
        installed = state.attributes.get("installed_version")
        latest = state.attributes.get("latest_version")
        detail = f"{installed} → {latest}" if installed and latest else ""
        title = state.attributes.get("title") or name
        return Issue(
            category=Category.UPDATE,
            ref=state.entity_id,
            title=f"Update: {title}",
            detail=detail,
            link="/config/updates",
            **base,
        )
    if not is_counter or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    try:
        count = float(state.state)
    except ValueError:
        # Nicht-numerisch: jeder nicht leere Wert zählt als Update
        if not state.state.strip() or state.state.strip() in ("0", "none", "None"):
            return None
        detail = state.state
    else:
        if count <= 0:
            return None
        unit = state.attributes.get("unit_of_measurement") or ""
        detail = f"{count:g} {unit}".strip()
    return Issue(
        category=Category.UPDATE,
        ref=state.entity_id,
        title=f"Update: {name}",
        detail=detail,
        link=link,
        **base,
    )
