"""Konstanten für Störmelder."""

from __future__ import annotations

from enum import StrEnum
from typing import Final

DOMAIN: Final = "stoermelder"
NAME: Final = "Störmelder"
VERSION: Final = "0.1.0"

# Optionen
CONF_ENTRIES: Final = "entries"
CONF_EXCLUDED_DEVICES: Final = "excluded_devices"
CONF_UNAVAILABLE_MINUTES: Final = "unavailable_minutes"
CONF_BATTERY_THRESHOLD: Final = "battery_threshold"
CONF_NOTIFY_SERVICES: Final = "notify_services"
CONF_DIGEST_TIME: Final = "digest_time"
CONF_DASHBOARD_PATH: Final = "dashboard_path"
CONF_UPDATE_CORE: Final = "update_core"
CONF_UPDATE_ADDONS: Final = "update_addons"
CONF_UPDATE_HACS: Final = "update_hacs"
CONF_UPDATE_FIRMWARE: Final = "update_firmware"
CONF_UPDATE_SOURCES: Final = "update_sources"
CONF_DECLINED_ENTRIES: Final = "declined_entries"
CONF_DECLINED_UPDATE_SOURCES: Final = "declined_update_sources"

DEFAULT_UNAVAILABLE_MINUTES: Final = 15
DEFAULT_BATTERY_THRESHOLD: Final = 20
DEFAULT_DIGEST_TIME: Final = "19:00:00"
DEFAULT_DASHBOARD_PATH: Final = "/lovelace/0"

MUTE_HOURS: Final = 24
BATCH_WINDOW_SECONDS: Final = 30
BATCH_THRESHOLD: Final = 3  # mehr als 3 Meldungen einer Integration -> gebündelt
SAVE_DELAY: Final = 10

STORAGE_KEY: Final = DOMAIN
STORAGE_VERSION: Final = 1

URL_PARAM: Final = "stoermelder=open"
FRONTEND_URL: Final = f"/{DOMAIN}/stoermelder-badge.js"
ACTION_MUTE_PREFIX: Final = "STOERMELDER_MUTE_"
NOTIFY_GROUP: Final = DOMAIN
DIGEST_TAG: Final = f"{DOMAIN}_digest"

SIGNAL_ISSUES_UPDATED: Final = f"{DOMAIN}_issues_updated"

# Repairs-Issue-Präfixe für Nachfragen
ISSUE_NEW_INTEGRATION: Final = "new_integration_"
ISSUE_UPDATE_SOURCE: Final = "update_source_"

UPDATE_SENSOR_PATTERN: Final = r"(upgrade|update|aktualisierung)"

HASSIO_DOMAIN: Final = "hassio"
HACS_DOMAIN: Final = "hacs"


class Category(StrEnum):
    """Kategorien einer Meldung."""

    INTEGRATION = "integration"
    PROBLEM = "problem"
    REPAIR = "repair"
    UNAVAILABLE = "unavailable"
    BATTERY = "battery"
    UPDATE = "update"


IMMEDIATE_CATEGORIES: Final = frozenset(
    {Category.INTEGRATION, Category.PROBLEM, Category.REPAIR, Category.UNAVAILABLE}
)
DAILY_CATEGORIES: Final = frozenset({Category.BATTERY, Category.UPDATE})

CATEGORY_LABELS: Final = {
    Category.INTEGRATION: "Integration",
    Category.PROBLEM: "Gerätefehler",
    Category.REPAIR: "Reparatur",
    Category.UNAVAILABLE: "Nicht verfügbar",
    Category.BATTERY: "Batterie",
    Category.UPDATE: "Update",
}


class Severity(StrEnum):
    """Schwere für Badge und Sammelsensor."""

    OK = "ok"
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"
