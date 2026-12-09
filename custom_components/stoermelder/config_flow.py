"""Config Flow und Options Flow für Störmelder."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TimeSelector,
)
import voluptuous as vol

from .const import (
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
    DEFAULT_BATTERY_THRESHOLD,
    DEFAULT_DASHBOARD_PATH,
    DEFAULT_DIGEST_TIME,
    DEFAULT_UNAVAILABLE_MINUTES,
    DOMAIN,
    NAME,
)
from .util import is_watchable


def _entry_options(hass: HomeAssistant) -> list[SelectOptionDict]:
    entries = [e for e in hass.config_entries.async_entries() if is_watchable(e)]
    entries.sort(key=lambda e: (e.title.lower(), e.domain))
    return [
        SelectOptionDict(value=e.entry_id, label=f"{e.title} ({e.domain})")
        for e in entries
    ]


def _notify_options(hass: HomeAssistant) -> list[SelectOptionDict]:
    services = hass.services.async_services_for_domain("notify")
    return [
        SelectOptionDict(value=name, label=f"notify.{name}")
        for name in sorted(services)
        if name.startswith("mobile_app_")
    ]


def _entries_schema(hass: HomeAssistant, default: list[str]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_ENTRIES, default=default): SelectSelector(
                SelectSelectorConfig(
                    options=_entry_options(hass),
                    multiple=True,
                    mode=SelectSelectorMode.LIST,
                )
            )
        }
    )


def _notify_schema(hass: HomeAssistant, current: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional(
                CONF_NOTIFY_SERVICES,
                default=current.get(CONF_NOTIFY_SERVICES, []),
            ): SelectSelector(
                SelectSelectorConfig(
                    options=_notify_options(hass),
                    multiple=True,
                    custom_value=True,
                )
            ),
            vol.Required(
                CONF_DIGEST_TIME,
                default=current.get(CONF_DIGEST_TIME, DEFAULT_DIGEST_TIME),
            ): TimeSelector(),
            vol.Required(
                CONF_DASHBOARD_PATH,
                default=current.get(CONF_DASHBOARD_PATH, DEFAULT_DASHBOARD_PATH),
            ): TextSelector(),
        }
    )


def _with_declined(hass: HomeAssistant, options: dict[str, Any]) -> dict[str, Any]:
    """Nicht ausgewählte Integrationen gelten als abgelehnt."""
    selected = set(options.get(CONF_ENTRIES, []))
    options[CONF_DECLINED_ENTRIES] = sorted(
        e.entry_id
        for e in hass.config_entries.async_entries()
        if is_watchable(e) and e.entry_id not in selected
    )
    return options


def _normalize_path(path: str) -> str:
    path = path.strip() or DEFAULT_DASHBOARD_PATH
    return path if path.startswith("/") else f"/{path}"


class StoermelderConfigFlow(ConfigFlow, domain=DOMAIN):
    """Einmalige Einrichtung."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialisieren."""
        self._options: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Integrationen wählen."""
        if user_input is not None:
            self._options[CONF_ENTRIES] = list(user_input[CONF_ENTRIES])
            return await self.async_step_notify()
        default = [o["value"] for o in _entry_options(self.hass)]
        return self.async_show_form(
            step_id="user", data_schema=_entries_schema(self.hass, default)
        )

    async def async_step_notify(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Benachrichtigung und Dashboard."""
        if user_input is not None:
            options = {
                **self._options,
                CONF_NOTIFY_SERVICES: list(user_input.get(CONF_NOTIFY_SERVICES, [])),
                CONF_DIGEST_TIME: user_input[CONF_DIGEST_TIME],
                CONF_DASHBOARD_PATH: _normalize_path(user_input[CONF_DASHBOARD_PATH]),
                CONF_EXCLUDED_DEVICES: [],
                CONF_UNAVAILABLE_MINUTES: DEFAULT_UNAVAILABLE_MINUTES,
                CONF_BATTERY_THRESHOLD: DEFAULT_BATTERY_THRESHOLD,
                CONF_UPDATE_CORE: True,
                CONF_UPDATE_ADDONS: True,
                CONF_UPDATE_HACS: True,
                CONF_UPDATE_FIRMWARE: True,
                CONF_UPDATE_SOURCES: [],
                CONF_DECLINED_UPDATE_SOURCES: [],
            }
            return self.async_create_entry(
                title=NAME, data={}, options=_with_declined(self.hass, options)
            )
        return self.async_show_form(
            step_id="notify", data_schema=_notify_schema(self.hass, {})
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Options Flow."""
        return StoermelderOptionsFlow()


class StoermelderOptionsFlow(OptionsFlow):
    """Einstellungen ändern."""

    def _save(self, changes: dict[str, Any]) -> ConfigFlowResult:
        options = {**self.config_entry.options, **changes}
        if CONF_ENTRIES in changes:
            # Wer die Liste bewusst speichert, lehnt die übrigen ab.
            options = _with_declined(self.hass, options)
        return self.async_create_entry(data=options)

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Menü."""
        return self.async_show_menu(
            step_id="init",
            menu_options=["entries", "devices", "thresholds", "updates", "notify"],
        )

    async def async_step_entries(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Integrationen."""
        if user_input is not None:
            return self._save({CONF_ENTRIES: list(user_input[CONF_ENTRIES])})
        known = {o["value"] for o in _entry_options(self.hass)}
        default = [
            e for e in self.config_entry.options.get(CONF_ENTRIES, []) if e in known
        ]
        return self.async_show_form(
            step_id="entries", data_schema=_entries_schema(self.hass, default)
        )

    async def async_step_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Geräte ausschließen."""
        if user_input is not None:
            return self._save(
                {CONF_EXCLUDED_DEVICES: list(user_input[CONF_EXCLUDED_DEVICES])}
            )
        selected = set(self.config_entry.options.get(CONF_ENTRIES, []))
        dev_reg = dr.async_get(self.hass)
        devices = [d for d in dev_reg.devices.values() if d.config_entries & selected]
        devices.sort(key=lambda d: (d.name_by_user or d.name or "").lower())
        options = [
            SelectOptionDict(value=d.id, label=d.name_by_user or d.name or d.id)
            for d in devices
        ]
        known = {d.id for d in devices}
        default = [
            d
            for d in self.config_entry.options.get(CONF_EXCLUDED_DEVICES, [])
            if d in known
        ]
        schema = vol.Schema(
            {
                vol.Optional(CONF_EXCLUDED_DEVICES, default=default): SelectSelector(
                    SelectSelectorConfig(options=options, multiple=True)
                )
            }
        )
        return self.async_show_form(step_id="devices", data_schema=schema)

    async def async_step_thresholds(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Wartezeit und Batterie-Schwelle."""
        if user_input is not None:
            return self._save(
                {
                    CONF_UNAVAILABLE_MINUTES: int(user_input[CONF_UNAVAILABLE_MINUTES]),
                    CONF_BATTERY_THRESHOLD: int(user_input[CONF_BATTERY_THRESHOLD]),
                }
            )
        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_UNAVAILABLE_MINUTES,
                    default=options.get(
                        CONF_UNAVAILABLE_MINUTES, DEFAULT_UNAVAILABLE_MINUTES
                    ),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=0,
                        max=1440,
                        step=1,
                        unit_of_measurement="min",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(
                    CONF_BATTERY_THRESHOLD,
                    default=options.get(
                        CONF_BATTERY_THRESHOLD, DEFAULT_BATTERY_THRESHOLD
                    ),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=1,
                        max=99,
                        step=1,
                        unit_of_measurement="%",
                        mode=NumberSelectorMode.SLIDER,
                    )
                ),
            }
        )
        return self.async_show_form(step_id="thresholds", data_schema=schema)

    async def async_step_updates(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Update-Quellen."""
        options = self.config_entry.options
        if user_input is not None:
            confirmed = list(user_input.get(CONF_UPDATE_SOURCES, []))
            previous = set(options.get(CONF_UPDATE_SOURCES, []))
            declined = (
                set(options.get(CONF_DECLINED_UPDATE_SOURCES, []))
                | (previous - set(confirmed))
            ) - set(confirmed)
            return self._save(
                {
                    CONF_UPDATE_CORE: user_input[CONF_UPDATE_CORE],
                    CONF_UPDATE_ADDONS: user_input[CONF_UPDATE_ADDONS],
                    CONF_UPDATE_HACS: user_input[CONF_UPDATE_HACS],
                    CONF_UPDATE_FIRMWARE: user_input[CONF_UPDATE_FIRMWARE],
                    CONF_UPDATE_SOURCES: confirmed,
                    CONF_DECLINED_UPDATE_SOURCES: sorted(declined),
                }
            )
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_UPDATE_CORE, default=options.get(CONF_UPDATE_CORE, True)
                ): BooleanSelector(),
                vol.Required(
                    CONF_UPDATE_ADDONS, default=options.get(CONF_UPDATE_ADDONS, True)
                ): BooleanSelector(),
                vol.Required(
                    CONF_UPDATE_HACS, default=options.get(CONF_UPDATE_HACS, True)
                ): BooleanSelector(),
                vol.Required(
                    CONF_UPDATE_FIRMWARE,
                    default=options.get(CONF_UPDATE_FIRMWARE, True),
                ): BooleanSelector(),
                vol.Optional(
                    CONF_UPDATE_SOURCES,
                    default=options.get(CONF_UPDATE_SOURCES, []),
                ): EntitySelector(EntitySelectorConfig(domain="sensor", multiple=True)),
            }
        )
        return self.async_show_form(step_id="updates", data_schema=schema)

    async def async_step_notify(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Benachrichtigung."""
        if user_input is not None:
            return self._save(
                {
                    CONF_NOTIFY_SERVICES: list(
                        user_input.get(CONF_NOTIFY_SERVICES, [])
                    ),
                    CONF_DIGEST_TIME: user_input[CONF_DIGEST_TIME],
                    CONF_DASHBOARD_PATH: _normalize_path(
                        user_input[CONF_DASHBOARD_PATH]
                    ),
                }
            )
        return self.async_show_form(
            step_id="notify",
            data_schema=_notify_schema(self.hass, dict(self.config_entry.options)),
        )
