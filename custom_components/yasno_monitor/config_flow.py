"""Config flow, Reconfigure flow and Options flow for Yasno Monitor."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .api import YasnoApiClient, _norm
from .const import (
    CONF_ADDRESS_CHECK_INTERVAL,
    CONF_CITY_ID,
    CONF_CITY_NAME,
    CONF_GROUP,
    CONF_HAS_CITIES,
    CONF_HOUSE_ID,
    CONF_HOUSE_NAME,
    CONF_MODE,
    CONF_NOTIFY_GROUP_CHANGE,
    CONF_PRESERVE_SCHEDULE_ON_EMERGENCY,
    CONF_PROVIDER_ID,
    CONF_PROVIDER_NAME,
    CONF_REGION_ID,
    CONF_REGION_NAME,
    CONF_SCAN_INTERVAL,
    CONF_STREET_ID,
    CONF_STREET_NAME,
    DEFAULT_ADDRESS_CHECK_HOURS,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    MAX_ADDRESS_CHECK_HOURS,
    MAX_SCAN_INTERVAL_MINUTES,
    MIN_ADDRESS_CHECK_HOURS,
    MIN_SCAN_INTERVAL_MINUTES,
    MODE_ADDRESS,
    MODE_GROUP,
)
from .models import YasnoApiError

_LOGGER = logging.getLogger(__name__)


def _group_sort_key(group: str) -> tuple[int, int, str]:
    """Sort queue keys naturally (e.g. '2.1' before '10.1')."""
    parts = group.split(".", 1)
    try:
        return (int(parts[0]), int(parts[1]) if len(parts) > 1 else 0, group)
    except ValueError:
        return (999, 999, group)


class YasnoMonitorConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle config & reconfigure flows for Yasno Monitor."""

    VERSION = 1

    def __init__(self) -> None:
        self._regions: list[dict[str, Any]] = []
        self._data: dict[str, Any] = {}
        self._cities: list[dict[str, Any]] = []
        self._streets: list[dict[str, Any]] = []
        self._houses: list[dict[str, Any]] = []

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Create the options flow."""
        return YasnoMonitorOptionsFlow()

    def _api(self) -> YasnoApiClient:
        return YasnoApiClient(async_get_clientsession(self.hass))

    async def async_step_reconfigure(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Allow reconfiguring location/mode while keeping entity IDs intact."""
        entry = self._get_reconfigure_entry()
        self._data = dict(entry.data)
        return await self.async_step_user()

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Step 1: select region."""
        errors: dict[str, str] = {}
        if not self._regions:
            try:
                self._regions = await self._api().fetch_regions()
            except YasnoApiError as err:
                _LOGGER.warning("Failed to fetch Yasno regions: %s", err)
                return self.async_abort(reason="cannot_connect")

        if user_input is not None:
            region_id = int(user_input[CONF_REGION_ID])
            region = next(
                (r for r in self._regions if int(r["id"]) == region_id),
                None,
            )
            if region is None:
                errors["base"] = "unknown"
            else:
                if self._data.get(CONF_REGION_ID) != region_id:
                    for stale_key in (
                        CONF_PROVIDER_ID,
                        CONF_PROVIDER_NAME,
                        CONF_CITY_ID,
                        CONF_CITY_NAME,
                        CONF_STREET_ID,
                        CONF_STREET_NAME,
                        CONF_HOUSE_ID,
                        CONF_HOUSE_NAME,
                        CONF_GROUP,
                    ):
                        self._data.pop(stale_key, None)
                self._data[CONF_REGION_ID] = region_id
                self._data[CONF_REGION_NAME] = str(region["value"])
                self._data[CONF_HAS_CITIES] = bool(region.get("hasCities", False))
                dsos = region.get("dsos") or []
                if len(dsos) == 1:
                    self._data[CONF_PROVIDER_ID] = int(dsos[0]["id"])
                    self._data[CONF_PROVIDER_NAME] = str(dsos[0]["name"])
                    return await self.async_step_mode()
                return await self.async_step_provider()

        options = [
            SelectOptionDict(value=str(r["id"]), label=str(r["value"]))
            for r in self._regions
        ]
        default_reg = str(self._data.get(CONF_REGION_ID, options[0]["value"] if options else ""))
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_REGION_ID, default=default_reg): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_provider(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Step 2 (if multiple DSOs): select electricity provider."""
        region_id = self._data[CONF_REGION_ID]
        region = next((r for r in self._regions if int(r["id"]) == region_id), {})
        dsos = region.get("dsos") or []

        if user_input is not None:
            provider_id = int(user_input[CONF_PROVIDER_ID])
            dso = next((d for d in dsos if int(d["id"]) == provider_id), None)
            if dso is not None:
                if self._data.get(CONF_PROVIDER_ID) != provider_id:
                    for stale_key in (
                        CONF_CITY_ID,
                        CONF_CITY_NAME,
                        CONF_STREET_ID,
                        CONF_STREET_NAME,
                        CONF_HOUSE_ID,
                        CONF_HOUSE_NAME,
                        CONF_GROUP,
                    ):
                        self._data.pop(stale_key, None)
                self._data[CONF_PROVIDER_ID] = provider_id
                self._data[CONF_PROVIDER_NAME] = str(dso["name"])
                return await self.async_step_mode()

        options = [
            SelectOptionDict(value=str(d["id"]), label=str(d["name"])) for d in dsos
        ]
        default_prov = str(self._data.get(CONF_PROVIDER_ID, options[0]["value"] if options else ""))
        return self.async_show_form(
            step_id="provider",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PROVIDER_ID, default=default_prov): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    async def async_step_mode(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Step 3: choose Address (auto-healing) or Group mode."""
        if user_input is not None:
            mode = str(user_input[CONF_MODE])
            self._data[CONF_MODE] = mode
            if mode == MODE_ADDRESS:
                if self._data.get(CONF_HAS_CITIES):
                    return await self.async_step_city_search()
                self._data.pop(CONF_CITY_ID, None)
                self._data.pop(CONF_CITY_NAME, None)
                return await self.async_step_street_search()
            return await self.async_step_group()

        default_mode = str(self._data.get(CONF_MODE, MODE_ADDRESS))
        return self.async_show_form(
            step_id="mode",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_MODE, default=default_mode): SelectSelector(
                        SelectSelectorConfig(
                            options=[MODE_ADDRESS, MODE_GROUP],
                            mode=SelectSelectorMode.LIST,
                            translation_key="mode",
                        )
                    )
                }
            ),
        )

    async def async_step_city_search(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Search settlement when region hasCities == True."""
        errors: dict[str, str] = {}
        if user_input is not None:
            query = str(user_input["city_query"]).strip()
            try:
                self._cities = await self._api().fetch_cities(
                    self._data[CONF_REGION_ID],
                    self._data[CONF_PROVIDER_ID],
                    query=query,
                )
            except YasnoApiError:
                errors["base"] = "cannot_connect"
            else:
                if not self._cities:
                    errors["base"] = "city_not_found"
                else:
                    return await self.async_step_city_select()

        default_city = str(self._data.get(CONF_CITY_NAME, ""))
        return self.async_show_form(
            step_id="city_search",
            data_schema=vol.Schema(
                {
                    vol.Required("city_query", default=default_city): TextSelector()
                }
            ),
            errors=errors,
        )

    async def async_step_city_select(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Pick exact settlement from search results."""
        if user_input is not None:
            city_id = int(user_input[CONF_CITY_ID])
            city = next((c for c in self._cities if int(c["id"]) == city_id), None)
            if city is not None:
                self._data[CONF_CITY_ID] = city_id
                self._data[CONF_CITY_NAME] = str(city["value"])
                return await self.async_step_street_search()

        options = [
            SelectOptionDict(value=str(c["id"]), label=str(c["value"]))
            for c in self._cities[:50]
        ]
        return self.async_show_form(
            step_id="city_select",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_CITY_ID): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    async def async_step_street_search(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Search street by text fragment."""
        errors: dict[str, str] = {}
        if user_input is not None:
            query = str(user_input["street_query"]).strip()
            try:
                self._streets = await self._api().fetch_streets(
                    self._data[CONF_REGION_ID],
                    self._data[CONF_PROVIDER_ID],
                    query,
                    city_id=self._data.get(CONF_CITY_ID),
                )
            except YasnoApiError:
                errors["base"] = "cannot_connect"
            else:
                if not self._streets:
                    errors["base"] = "street_not_found"
                else:
                    return await self.async_step_street_select()

        default_street = str(self._data.get(CONF_STREET_NAME, ""))
        return self.async_show_form(
            step_id="street_search",
            data_schema=vol.Schema(
                {
                    vol.Required("street_query", default=default_street): TextSelector()
                }
            ),
            errors=errors,
        )

    async def async_step_street_select(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Select exact street from matching items."""
        if user_input is not None:
            street_id = int(user_input[CONF_STREET_ID])
            street = next(
                (s for s in self._streets if int(s["id"]) == street_id), None
            )
            if street is not None:
                self._data[CONF_STREET_ID] = street_id
                self._data[CONF_STREET_NAME] = str(street["value"])
                return await self.async_step_house_search()

        options = [
            SelectOptionDict(value=str(s["id"]), label=str(s["value"]))
            for s in self._streets[:50]
        ]
        return self.async_show_form(
            step_id="street_select",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_STREET_ID): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    async def async_step_house_search(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Search house number on the selected street."""
        errors: dict[str, str] = {}
        if user_input is not None:
            query = str(user_input["house_query"]).strip()
            try:
                self._houses = await self._api().fetch_houses(
                    self._data[CONF_REGION_ID],
                    self._data[CONF_PROVIDER_ID],
                    self._data[CONF_STREET_ID],
                    query,
                    city_id=self._data.get(CONF_CITY_ID),
                )
            except YasnoApiError:
                errors["base"] = "cannot_connect"
            else:
                if not self._houses:
                    errors["base"] = "house_not_found"
                else:
                    q_cf = query.casefold()
                    self._houses.sort(
                        key=lambda h: (
                            str(h.get("value", "")).strip().casefold() != q_cf,
                            len(str(h.get("value", ""))),
                            str(h.get("value", "")),
                        )
                    )
                    return await self.async_step_house_select()

        default_house = str(self._data.get(CONF_HOUSE_NAME, ""))
        return self.async_show_form(
            step_id="house_search",
            data_schema=vol.Schema(
                {
                    vol.Required("house_query", default=default_house): TextSelector()
                }
            ),
            errors=errors,
            description_placeholders={"street": str(self._data.get(CONF_STREET_NAME, ""))},
        )

    async def async_step_house_select(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Select exact house number and resolve its outage group."""
        errors: dict[str, str] = {}
        if user_input is not None:
            house_id = int(user_input[CONF_HOUSE_ID])
            house = next((h for h in self._houses if int(h["id"]) == house_id), None)
            if house is not None:
                try:
                    group = await self._api().fetch_group_by_ids(
                        self._data[CONF_REGION_ID],
                        self._data[CONF_PROVIDER_ID],
                        self._data[CONF_STREET_ID],
                        house_id,
                        city_id=self._data.get(CONF_CITY_ID),
                    )
                except YasnoApiError:
                    errors["base"] = "cannot_connect"
                else:
                    self._data[CONF_HOUSE_ID] = house_id
                    self._data[CONF_HOUSE_NAME] = str(house["value"])
                    self._data[CONF_GROUP] = group
                    return await self.async_step_confirm()

        options = [
            SelectOptionDict(value=str(h["id"]), label=str(h["value"]))
            for h in self._houses[:50]
        ]
        return self.async_show_form(
            step_id="house_select",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOUSE_ID): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
            errors=errors,
            description_placeholders={"street": str(self._data.get(CONF_STREET_NAME, ""))},
        )

    async def async_step_confirm(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Confirm resolved address & group and allow custom title."""
        city_part = f"{self._data[CONF_CITY_NAME]}, " if self._data.get(CONF_CITY_NAME) else ""
        default_title = (
            f"{city_part}{self._data[CONF_STREET_NAME]}, {self._data[CONF_HOUSE_NAME]}"
        )
        if user_input is not None:
            title = str(user_input.get("title", default_title)).strip() or default_title
            return await self._finish_flow(title)

        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema(
                {vol.Required("title", default=default_title): TextSelector()}
            ),
            description_placeholders={
                "address": default_title,
                "group": str(self._data[CONF_GROUP]),
                "provider": str(self._data[CONF_PROVIDER_NAME]),
            },
        )

    async def async_step_group(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Select outage queue directly when in group mode."""
        errors: dict[str, str] = {}
        try:
            planned = await self._api().fetch_planned_outages(
                self._data[CONF_REGION_ID],
                self._data[CONF_PROVIDER_ID],
            )
        except YasnoApiError:
            return self.async_abort(reason="cannot_connect")

        groups = sorted(planned.keys(), key=_group_sort_key)
        if not groups:
            return self.async_abort(reason="no_groups")

        if user_input is not None:
            group = str(user_input[CONF_GROUP])
            self._data[CONF_GROUP] = group
            for key in (
                CONF_CITY_ID,
                CONF_CITY_NAME,
                CONF_STREET_ID,
                CONF_STREET_NAME,
                CONF_HOUSE_ID,
                CONF_HOUSE_NAME,
            ):
                self._data.pop(key, None)
            default_title = f"Yasno {self._data[CONF_REGION_NAME]} {group}"
            title = str(user_input.get("title", default_title)).strip() or default_title
            return await self._finish_flow(title)

        options = [SelectOptionDict(value=g, label=g) for g in groups]
        default_group = str(self._data.get(CONF_GROUP, groups[0]))
        if default_group not in groups:
            default_group = groups[0]
        return self.async_show_form(
            step_id="group",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_GROUP, default=default_group): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Optional(
                        "title",
                        default=f"Yasno {self._data[CONF_REGION_NAME]} {default_group}",
                    ): TextSelector(),
                }
            ),
            errors=errors,
        )

    async def _finish_flow(self, title: str) -> ConfigFlowResult:
        """Create or update config entry with stable text-based unique_id."""
        if self._data.get(CONF_MODE) == MODE_ADDRESS:
            uid = (
                f"addr_{self._data[CONF_REGION_ID]}_{self._data[CONF_PROVIDER_ID]}_"
                f"{_norm(str(self._data.get(CONF_CITY_NAME, '')))}_"
                f"{_norm(str(self._data[CONF_STREET_NAME]))}_"
                f"{_norm(str(self._data[CONF_HOUSE_NAME]))}"
            )
        else:
            uid = (
                f"grp_{self._data[CONF_REGION_ID]}_{self._data[CONF_PROVIDER_ID]}_"
                f"{self._data[CONF_GROUP]}"
            )

        if self.source == SOURCE_RECONFIGURE:
            entry = self._get_reconfigure_entry()
            return self.async_update_reload_and_abort(
                entry,
                unique_id=uid,
                title=title,
                data=self._data,
            )

        await self.async_set_unique_id(uid)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=title, data=self._data)


class YasnoMonitorOptionsFlow(OptionsFlow):
    """Handle options for Yasno Monitor."""

    async def async_step_init(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Manage polling, address check and notification options."""
        if user_input is not None:
            clean = {
                CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                CONF_ADDRESS_CHECK_INTERVAL: int(user_input[CONF_ADDRESS_CHECK_INTERVAL]),
                CONF_PRESERVE_SCHEDULE_ON_EMERGENCY: bool(
                    user_input[CONF_PRESERVE_SCHEDULE_ON_EMERGENCY]
                ),
                CONF_NOTIFY_GROUP_CHANGE: bool(user_input[CONF_NOTIFY_GROUP_CHANGE]),
            }
            return self.async_create_entry(title="", data=clean)

        opts = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=int(
                            opts.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES)
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_SCAN_INTERVAL_MINUTES,
                            max=MAX_SCAN_INTERVAL_MINUTES,
                            step=1,
                            mode=NumberSelectorMode.BOX,
                            unit_of_measurement="min",
                        )
                    ),
                    vol.Required(
                        CONF_ADDRESS_CHECK_INTERVAL,
                        default=int(
                            opts.get(
                                CONF_ADDRESS_CHECK_INTERVAL, DEFAULT_ADDRESS_CHECK_HOURS
                            )
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_ADDRESS_CHECK_HOURS,
                            max=MAX_ADDRESS_CHECK_HOURS,
                            step=1,
                            mode=NumberSelectorMode.BOX,
                            unit_of_measurement="h",
                        )
                    ),
                    vol.Required(
                        CONF_PRESERVE_SCHEDULE_ON_EMERGENCY,
                        default=bool(
                            opts.get(CONF_PRESERVE_SCHEDULE_ON_EMERGENCY, True)
                        ),
                    ): BooleanSelector(),
                    vol.Required(
                        CONF_NOTIFY_GROUP_CHANGE,
                        default=bool(opts.get(CONF_NOTIFY_GROUP_CHANGE, True)),
                    ): BooleanSelector(),
                }
            ),
        )
