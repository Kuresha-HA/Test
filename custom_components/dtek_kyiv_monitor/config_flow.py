"""Config flow for the address-based DTEK Kyiv integration."""

from __future__ import annotations

import logging
import re
from typing import Any

import aiohttp
import voluptuous as vol
from dtek_client import DtekClient, DtekClientError
from dtek_client.models import HomeNumResponse, normalize_house_key

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
)

from .const import (
    CONF_CITY_NAME,
    CONF_GROUP,
    CONF_HAS_CITIES,
    CONF_HOUSE_NAME,
    CONF_MODE,
    CONF_PRESERVE_SCHEDULE_ON_EMERGENCY,
    CONF_PROVIDER_ID,
    CONF_PROVIDER_NAME,
    CONF_REGION_ID,
    CONF_REGION_NAME,
    CONF_SCAN_INTERVAL,
    CONF_STREET_NAME,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    MAX_SCAN_INTERVAL_MINUTES,
    MIN_SCAN_INTERVAL_MINUTES,
    MODE_ADDRESS,
)

_LOGGER = logging.getLogger(__name__)

DTEK_SITE_KEY = "kem"
DTEK_REGION_ID = 25
DTEK_PROVIDER_ID = 902
DTEK_PROVIDER_NAME = "ДТЕК Київські електромережі"


def _normal_text(value: str) -> str:
    """Normalize address text for case- and whitespace-insensitive matching."""
    return " ".join(value.casefold().replace("ё", "е").split())


def _find_house(response: HomeNumResponse, house_number: str):
    """Resolve an exact or unique normalized house number."""
    exact = response.houses.get(house_number)
    if exact is not None:
        return exact
    wanted = normalize_house_key(house_number)
    matches = [
        item
        for key, item in response.houses.items()
        if normalize_house_key(key) == wanted
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ValueError("house_ambiguous")
    raise ValueError("house_not_found")


class DtekKyivMonitorConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up one Kyiv building using the DTEK address directory."""

    VERSION = 1

    def __init__(self) -> None:
        self._street = ""
        self._house = ""
        self._line_ids: list[str] = []
        self._title = ""

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return DtekKyivMonitorOptionsFlow()

    def _client(self) -> DtekClient:
        """Create a DTEK client with a Home Assistant-managed cookie session."""
        session = async_create_clientsession(
            self.hass,
            cookie_jar=aiohttp.CookieJar(),
        )
        return DtekClient(DTEK_SITE_KEY, session=session)

    async def async_step_reconfigure(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Reconfigure street and house without touching the original integration."""
        entry = self._get_reconfigure_entry()
        self._street = str(entry.data.get(CONF_STREET_NAME, ""))
        self._house = str(entry.data.get(CONF_HOUSE_NAME, ""))
        self._title = entry.title
        return await self.async_step_user(user_input)

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Ask for the street and building number, then validate against DTEK."""
        errors: dict[str, str] = {}
        if user_input is not None:
            street_query = str(user_input["street"]).strip()
            house_query = str(user_input["house"]).strip()
            if not street_query or not house_query:
                errors["base"] = "invalid_address"
            else:
                try:
                    client = self._client()
                    streets = await client.get_streets()
                    street_names = [item.name for item in streets]
                    exact = [
                        name
                        for name in street_names
                        if _normal_text(name) == _normal_text(street_query)
                    ]
                    if len(exact) == 1:
                        canonical_street = exact[0]
                    elif len(exact) > 1:
                        errors["base"] = "street_ambiguous"
                        canonical_street = ""
                    else:
                        partial = [
                            name
                            for name in street_names
                            if _normal_text(street_query) in _normal_text(name)
                        ]
                        if len(partial) == 1:
                            canonical_street = partial[0]
                        elif len(partial) > 1:
                            errors["base"] = "street_ambiguous"
                            canonical_street = ""
                        else:
                            errors["base"] = "street_not_found"
                            canonical_street = ""

                    if canonical_street:
                        response = await client.get_home_num("", canonical_street)
                        house = _find_house(response, house_query)
                        if not house.group_ids:
                            errors["base"] = "house_not_scheduled"
                        else:
                            self._street = canonical_street
                            self._house = house.house_number
                            self._line_ids = list(house.group_ids)
                            default_title = f"{self._street}, {self._house}"
                            self._title = default_title
                            return await self.async_step_confirm()
                except ValueError as err:
                    errors["base"] = str(err)
                except DtekClientError as err:
                    _LOGGER.warning("DTEK address validation failed: %s", err)
                    errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required("street", default=self._street): TextSelector(),
                    vol.Required("house", default=self._house): TextSelector(),
                }
            ),
            errors=errors,
            description_placeholders={"street": self._street},
        )

    async def async_step_confirm(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Confirm the resolved address and DTEK line assignment."""
        default_title = self._title or f"{self._street}, {self._house}"
        if user_input is not None:
            title = str(user_input.get("title", default_title)).strip() or default_title
            return await self._finish_flow(title)

        line_note = (
            "Several supply lines are assigned to this building. The integration "
            "will publish a schedule only when all listed lines agree."
            if len(self._line_ids) > 1
            else "One DTEK supply line is assigned to this building."
        )
        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema(
                {
                    vol.Required("title", default=default_title): TextSelector(),
                }
            ),
            description_placeholders={
                "address": f"м. Київ, {self._street}, {self._house}",
                "lines": ", ".join(self._line_ids),
                "line_note": line_note,
            },
        )

    async def _finish_flow(self, title: str) -> ConfigFlowResult:
        """Create or update a standalone DTEK config entry."""
        self._data = {
            CONF_MODE: MODE_ADDRESS,
            CONF_REGION_ID: DTEK_REGION_ID,
            CONF_REGION_NAME: "м. Київ",
            CONF_PROVIDER_ID: DTEK_PROVIDER_ID,
            CONF_PROVIDER_NAME: DTEK_PROVIDER_NAME,
            CONF_HAS_CITIES: False,
            CONF_CITY_NAME: "м. Київ",
            CONF_STREET_NAME: self._street,
            CONF_HOUSE_NAME: self._house,
            CONF_GROUP: "DTEK",
        }
        unique_id = (
            f"kem_{_normal_text(self._street)}_{_normal_text(self._house)}"
        )
        unique_id = re.sub(r"\s+", "_", unique_id)

        if self.source == SOURCE_RECONFIGURE:
            entry = self._get_reconfigure_entry()
            return self.async_update_reload_and_abort(
                entry,
                unique_id=unique_id,
                title=title,
                data=self._data,
            )

        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=title, data=self._data)


class DtekKyivMonitorOptionsFlow(OptionsFlow):
    """Manage polling and the emergency schedule fallback option."""

    async def async_step_init(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    CONF_PRESERVE_SCHEDULE_ON_EMERGENCY: bool(
                        user_input[CONF_PRESERVE_SCHEDULE_ON_EMERGENCY]
                    ),
                },
            )

        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=int(
                            options.get(
                                CONF_SCAN_INTERVAL,
                                DEFAULT_SCAN_INTERVAL_MINUTES,
                            )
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
                        CONF_PRESERVE_SCHEDULE_ON_EMERGENCY,
                        default=bool(
                            options.get(CONF_PRESERVE_SCHEDULE_ON_EMERGENCY, True)
                        ),
                    ): BooleanSelector(),
                }
            ),
        )
