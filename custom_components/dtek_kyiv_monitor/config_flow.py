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
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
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


def _normal_text(value: str) -> str:
    """Normalize address text for stable identifiers."""
    return " ".join(value.casefold().replace("ё", "е").split())


DTEK_SITE_KEY = "kem"
DTEK_REGION_ID = 25
DTEK_PROVIDER_ID = 902
DTEK_PROVIDER_NAME = "ДТЕК Київські електромережі"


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
        self._street_candidates: list[str] = []
        self._house_candidates: list[str] = []
        self._house_response: HomeNumResponse | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return DtekKyivMonitorOptionsFlow()

    def _create_session(self) -> aiohttp.ClientSession:
        """Create a Home Assistant-managed session for DTEK requests."""
        return async_create_clientsession(
            self.hass,
            cookie_jar=aiohttp.CookieJar(),
        )

    def _client(self) -> DtekClient:
        """Create a DTEK client with a renewable Home Assistant session."""
        return DtekClient(
            DTEK_SITE_KEY,
            session=self._create_session(),
            session_factory=self._create_session,
        )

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

    @staticmethod
    def _combo_select(options: list[str]) -> SelectSelector:
        """Create Home Assistant's searchable combo box.

        The frontend filters the complete DTEK directory as the user types,
        including fragments from the middle of a street or house number.
        """
        return SelectSelector(
            SelectSelectorConfig(
                options=[
                    SelectOptionDict(value=value, label=value)
                    for value in options
                ],
                mode=SelectSelectorMode.DROPDOWN,
                custom_value=True,
                sort=False,
            )
        )

    async def _fetch_streets(self) -> list[str]:
        """Fetch and cache the complete official Kyiv street directory."""
        if not self._street_candidates:
            streets = await self._client().get_streets()
            self._street_candidates = sorted(
                {street.name for street in streets},
                key=str.casefold,
            )
        return self._street_candidates

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Choose a street from the searchable complete DTEK directory."""
        errors: dict[str, str] = {}
        try:
            streets = await self._fetch_streets()
        except DtekClientError as err:
            _LOGGER.warning("DTEK Kyiv street directory request failed: %s", err)
            return self.async_show_form(
                step_id="user",
                data_schema=vol.Schema({}),
                errors={"base": "cannot_connect"},
            )

        if not streets:
            return self.async_show_form(
                step_id="user",
                data_schema=vol.Schema({}),
                errors={"base": "no_streets"},
            )

        if user_input is not None:
            street = str(user_input["street"]).strip()
            if street not in streets:
                errors["street"] = "invalid_street"
            else:
                self._street = street
                self._house_response = None
                self._house_candidates = []
                return await self.async_step_house()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "street",
                        **(
                            {"default": self._street}
                            if self._street in streets
                            else {}
                        ),
                    ): self._combo_select(streets),
                }
            ),
            errors=errors,
        )

    async def async_step_house(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Choose a house from the searchable DTEK list for the selected street."""
        errors: dict[str, str] = {}
        try:
            if self._house_response is None:
                self._house_response = await self._client().get_home_num(
                    "", self._street
                )
            houses = self._house_response.houses
            self._house_candidates = sorted(
                houses,
                key=normalize_house_key,
            )
        except DtekClientError as err:
            _LOGGER.warning(
                "DTEK Kyiv house directory request failed for %s: %s",
                self._street,
                err,
            )
            return self.async_show_form(
                step_id="house",
                data_schema=vol.Schema({}),
                errors={"base": "cannot_connect"},
                description_placeholders={"street": self._street},
            )

        if not self._house_candidates:
            return self.async_show_form(
                step_id="house",
                data_schema=vol.Schema({}),
                errors={"base": "no_houses"},
                description_placeholders={"street": self._street},
            )

        if user_input is not None:
            house_number = str(user_input["house"]).strip()
            if house_number not in houses:
                errors["house"] = "invalid_house"
            else:
                house = _find_house(self._house_response, house_number)
                if not house.group_ids:
                    errors["base"] = "house_not_scheduled"
                else:
                    self._house = house.house_number
                    self._line_ids = list(house.group_ids)
                    self._title = f"{self._street}, {self._house}"
                    return await self.async_step_confirm()

        return self.async_show_form(
            step_id="house",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "house",
                        **(
                            {"default": self._house}
                            if self._house in houses
                            else {}
                        ),
                    ): self._combo_select(self._house_candidates),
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
