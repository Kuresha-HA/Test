"""DTEK Kyiv coordinator with address-based line resolution and anti-flicker caching."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any

from dtek_client import DtekClientError
from dtek_client.models import HomeNumResponse, normalize_house_key

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CITY_NAME,
    CONF_HOUSE_NAME,
    CONF_PROVIDER_ID,
    CONF_PROVIDER_NAME,
    CONF_REGION_ID,
    CONF_REGION_NAME,
    CONF_STREET_NAME,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    STATE_CONNECTION_DEGRADED,
    STATE_CONNECTION_ERROR,
    STATE_CONNECTION_OK,
    UA_TZ,
)
from .dtek_transport import DtekKyivClient, DtekTransportError
from .dtek_source import (
    build_published_house_payload,
    classify_schedule_update,
    combine_dtek_slot_maps,
    dtek_half_hour_day_status,
    dtek_half_hour_states_to_schedule_slots,
    is_valid_schedule_timestamp,
    merge_schedule_payloads,
    schedule_update_timestamp,
)
from .i18n import resolve_lang
from .models import OutageEvent, ScheduleSnapshot
from .schedule import compute_snapshot, extract_probable_events, to_ua_time

_LOGGER = logging.getLogger(__name__)

DTEK_SITE_KEY = "kem"
DTEK_GROUP_LABEL = "DTEK"


class DtekAddressError(Exception):
    """Raised when the configured street/house cannot be resolved unambiguously."""


class YasnoMonitorCoordinator(DataUpdateCoordinator[ScheduleSnapshot]):
    """Coordinate address-based DTEK schedule polling and local clock ticks."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.config_entry = entry
        scan_minutes = int(
            entry.options.get("scan_interval", DEFAULT_SCAN_INTERVAL_MINUTES)
        )
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(minutes=scan_minutes),
            config_entry=entry,
        )

        # DTEK currently challenges ordinary aiohttp requests. Use the
        # browser-compatible transport with a persistent cookie/CSRF session.
        self.api = DtekKyivClient()

        self._planned_raw: dict[str, Any] | None = None
        self._probable_raw: dict[str, Any] | None = None
        self._last_good_group_data: dict[str, Any] | None = None
        self._last_response: HomeNumResponse | None = None
        self._schedule_raw: dict[str, Any] = {}
        self._house_group_ids: tuple[str, ...] = ()
        self._last_probable_fetch: datetime | None = None
        self._force_address_check = False

        self.connection_status = STATE_CONNECTION_OK
        self.consecutive_failures = 0
        self.last_error: str | None = None
        self.last_success: datetime | None = None
        self.last_address_check: datetime | None = None
        self.previous_group: str | None = None
        self.address_auto_heals = 0
        self.poll_count = 0
        self.update_check_count = 0
        self.last_update_check: datetime | None = None
        self.last_update_result = "not_checked"
        self.last_update_error: str | None = None
        self.last_schedule_revision: str | None = None
        self.last_schedule_revision_received: datetime | None = None
        self.schedule_ambiguities: dict[str, str] = {}

        self._unsub_tick: CALLBACK_TYPE | None = None

    async def async_close(self) -> None:
        """Close the persistent DTEK HTTP session."""
        await self.api.close()

    @property
    def mode(self) -> str:
        """DTEK integration always resolves a building address."""
        return "address"

    @property
    def region_id(self) -> int:
        return int(self.config_entry.data.get(CONF_REGION_ID, 25))

    @property
    def region_name(self) -> str:
        return str(self.config_entry.data.get(CONF_REGION_NAME, "м. Київ"))

    @property
    def provider_id(self) -> int:
        return int(self.config_entry.data.get(CONF_PROVIDER_ID, 902))

    @property
    def provider_name(self) -> str:
        return str(
            self.config_entry.data.get(
                CONF_PROVIDER_NAME, "ДТЕК Київські електромережі"
            )
        )

    @property
    def group(self) -> str:
        """Stable display label; never expose a stale YASNO queue number."""
        return DTEK_GROUP_LABEL

    @property
    def house_group_ids(self) -> tuple[str, ...]:
        """Current DTEK line identifiers assigned to the configured building."""
        return self._house_group_ids

    @property
    def source_name(self) -> str:
        return "DTEK Kyiv (address)"

    @property
    def lang(self) -> str:
        """Resolved HA UI language ('ru', 'uk', or 'en')."""
        return resolve_lang(self.hass.config.language)

    @property
    def formatted_address(self) -> str:
        """Human-readable Kyiv address."""
        data = self.config_entry.data
        parts = [
            data.get(CONF_CITY_NAME, "м. Київ"),
            data.get(CONF_STREET_NAME),
            data.get(CONF_HOUSE_NAME),
        ]
        return ", ".join(str(part) for part in parts if part)

    @property
    def preserve_schedule_on_emergency(self) -> bool:
        return bool(self.config_entry.options.get("preserve_schedule_on_emergency", True))

    @property
    def probable_raw(self) -> dict[str, Any] | None:
        """Return the converted weekly DTEK preset schedule."""
        return self._probable_raw

    def consume_reload_suppression(self) -> bool:
        """Compatibility hook for the config-entry update listener."""
        return False

    async def async_recheck_address_now(self) -> None:
        """Force a fresh DTEK lookup for the configured building."""
        self._force_address_check = True
        await self.async_request_refresh()

    @staticmethod
    def _find_house(response: HomeNumResponse, house_number: str):
        """Find an exact or uniquely normalized house number; never pick an arbitrary match."""
        if house_number in response.houses:
            return response.houses[house_number]

        wanted = normalize_house_key(house_number)
        matches = [
            item
            for key, item in response.houses.items()
            if normalize_house_key(key) == wanted
        ]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise DtekAddressError(
                f"House number {house_number!r} matches multiple DTEK entries: "
                + ", ".join(sorted(item.house_number for item in matches))
            )
        raise DtekAddressError(
            f"House {house_number!r} was not found on "
            f"{str(response.available_houses[:20])}"
        )

    def _fact_slots_for_date(
        self,
        response: HomeNumResponse,
        target_date: date,
    ) -> tuple[list[str] | None, str | None]:
        """Combine the dated fact maps for every DTEK feeder assigned to the home."""
        if response.fact is None:
            return None, "fact_schedule_unavailable"
        maps = [
            response.fact.get_group_for_date(target_date, group_id)
            for group_id in self._house_group_ids
        ]
        return combine_dtek_slot_maps(maps)

    def _preset_slots_for_weekday(
        self,
        response: HomeNumResponse,
        dtek_weekday: int,
    ) -> tuple[list[str] | None, str | None]:
        """Combine the weekly preset maps for every feeder assigned to the home."""
        if response.preset is None:
            return None, "preset_schedule_unavailable"
        maps = []
        for group_id in self._house_group_ids:
            group = response.preset.groups.get(group_id)
            day = group.days.get(dtek_weekday) if group is not None else None
            maps.append(day.slots if day is not None else None)
        return combine_dtek_slot_maps(maps)

    @staticmethod
    def _updated_on(response: HomeNumResponse) -> str | None:
        """Return DTEK's schedule-source timestamp as an ISO-aware datetime."""
        raw: Any = response.fact.update if response.fact is not None else None
        raw = raw or response.update_timestamp
        if raw is None or raw == "":
            return None
        if isinstance(raw, (int, float)) or str(raw).isdigit():
            try:
                return dt_util.utc_from_timestamp(float(raw)).isoformat()
            except (ValueError, TypeError, OverflowError):
                return None
        if isinstance(raw, str):
            for fmt in ("%d.%m.%Y %H:%M", "%H:%M %d.%m.%Y"):
                try:
                    return datetime.strptime(raw.strip(), fmt).replace(
                        tzinfo=UA_TZ
                    ).isoformat()
                except ValueError:
                    continue
            try:
                return datetime.fromisoformat(raw.replace("Z", "+00:00")).isoformat()
            except ValueError:
                return None
        return None

    def _build_fact_day(
        self,
        response: HomeNumResponse,
        target_date: date,
    ) -> dict[str, Any]:
        """Convert one date's DTEK fact schedule to the normalized day model."""
        slots, reason = self._fact_slots_for_date(response, target_date)
        if slots is None:
            if reason:
                self.schedule_ambiguities[f"fact:{target_date.isoformat()}"] = reason
            return {
                "date": target_date.isoformat(),
                "status": "WaitingForSchedule",
                "slots": [],
            }

        self.schedule_ambiguities.pop(f"fact:{target_date.isoformat()}", None)
        return {
            "date": target_date.isoformat(),
            "status": dtek_half_hour_day_status(slots),
            "slots": dtek_half_hour_states_to_schedule_slots(slots),
        }

    def _build_fact_payload(self, response: HomeNumResponse, now_ua: datetime) -> dict[str, Any]:
        """Build today's and tomorrow's confirmed fact payload."""
        self.schedule_ambiguities = {
            key: value
            for key, value in self.schedule_ambiguities.items()
            if key.startswith("preset:") or key.endswith("_publication") or key == "publication"
        }
        today = now_ua.date()
        tomorrow = today + timedelta(days=1)
        return {
            "today": self._build_fact_day(response, today),
            "tomorrow": self._build_fact_day(response, tomorrow),
            "updatedOn": self._updated_on(response),
        }

    def _build_probable_payload(
        self,
        response: HomeNumResponse,
    ) -> dict[str, Any] | None:
        """Convert the DTEK weekly preset into the integration's probable-outage schema."""
        weekday_slots: dict[str, list[dict[str, Any]]] = {}
        for weekday in range(7):
            slots, reason = self._preset_slots_for_weekday(response, weekday + 1)
            key = f"preset:weekday_{weekday + 1}"
            if slots is None:
                if reason:
                    self.schedule_ambiguities[key] = reason
                continue
            self.schedule_ambiguities.pop(key, None)
            # Weekly preset cells are forecasts, not confirmed outages.
            # Store each non-on interval so the renderer/calendar can expose
            # it as the possible (grey-zone) schedule.
            weekly_ranges = dtek_half_hour_states_to_schedule_slots(slots)
            for item in weekly_ranges:
                item["type"] = "Definite"
            weekday_slots[str(weekday)] = weekly_ranges

        if not weekday_slots:
            return None

        return {
            str(self.region_id): {
                "dsos": {
                    str(self.provider_id): {
                        "groups": {
                            DTEK_GROUP_LABEL: {
                                "slots": weekday_slots,
                            }
                        }
                    }
                }
            }
        }

    def _build_snapshot(self, now_utc: datetime | None = None) -> ScheduleSnapshot:
        """Compute snapshot from the latest converted DTEK fact and preset payloads."""
        ref_now = now_utc or dt_util.utcnow()
        return compute_snapshot(
            group=DTEK_GROUP_LABEL,
            group_data=self._planned_raw,
            last_good_group_data=self._last_good_group_data,
            probable_raw=self._probable_raw,
            region_id=self.region_id,
            provider_id=self.provider_id,
            preserve_schedule_on_emergency=self.preserve_schedule_on_emergency,
            now_dt=ref_now,
            lang=self.lang,
        )

    @callback
    def _schedule_next_tick(self) -> None:
        """Schedule a zero-network local state recalculation on next minute :00."""
        self.async_cancel_tick()
        now_utc = dt_util.utcnow()
        next_minute = (now_utc + timedelta(minutes=1)).replace(
            second=0, microsecond=50000
        )
        self._unsub_tick = async_track_point_in_utc_time(
            self.hass,
            self._handle_local_tick,
            next_minute,
        )

    @callback
    def async_cancel_tick(self) -> None:
        """Cancel pending local wall-clock timer."""
        if self._unsub_tick is not None:
            self._unsub_tick()
            self._unsub_tick = None

    @callback
    def _handle_local_tick(self, _now: datetime) -> None:
        """Refresh time-sensitive sensors locally without making another network request."""
        if self._planned_raw is not None:
            self.data = self._build_snapshot(dt_util.utcnow())
            self.async_update_listeners()
        self._schedule_next_tick()

    async def _async_update_data(self) -> ScheduleSnapshot:
        """Fetch the DTEK address record and both fact/preset schedules."""
        now_utc = dt_util.utcnow()
        now_ua = to_ua_time(now_utc)
        try:
            street = str(self.config_entry.data.get(CONF_STREET_NAME, "")).strip()
            house_number = str(self.config_entry.data.get(CONF_HOUSE_NAME, "")).strip()
            if not street or not house_number:
                raise DtekAddressError("Street and house number must be configured.")

            # Resolve the exact selected building first. DTEK's webpage keeps
            # fact/preset globally in DisconSchedule and address flags/groups in
            # getHomeNum(house_num=...). These two sources must be combined.
            address_payload = await self.api.get_home_status(
                "", street, house_number, update_fact=""
            )
            if not isinstance(address_payload, dict):
                raise DtekAddressError("DTEK returned a malformed house response.")

            page_update = self.api.consume_schedule_update()
            if page_update is None:
                page_update = self.api.get_schedule_data()
            candidate_schedule = merge_schedule_payloads(
                self._schedule_raw,
                page_update,
                address_payload,
            )

            source_timestamp = schedule_update_timestamp(candidate_schedule)
            if not is_valid_schedule_timestamp(source_timestamp):
                raise DtekTransportError(
                    "DTEK schedule timestamp is missing or invalid; "
                    "freshness cannot be verified"
                )

            previous_schedule_revision = self.last_schedule_revision
            self.last_update_check = now_utc
            self.update_check_count += 1
            try:
                delta = await self.api.check_update(source_timestamp)
            except DtekClientError as err:
                self.last_update_result = "error"
                self.last_update_error = str(err)
                raise
            self.last_update_error = None

            if delta:
                candidate_schedule = merge_schedule_payloads(
                    candidate_schedule,
                    delta,
                )
                for key, value in delta.items():
                    if key.startswith("show"):
                        address_payload[key] = value

            merged_payload, publication_ambiguities = build_published_house_payload(
                address_payload,
                candidate_schedule,
            )
            response = HomeNumResponse.model_validate(merged_payload)
            house = self._find_house(response, house_number)
            if not house.group_ids:
                raise DtekAddressError(
                    f"DTEK lists {self.formatted_address} but assigns no outage line."
                )

            new_group_ids = tuple(house.group_ids)
            if self._house_group_ids and new_group_ids != self._house_group_ids:
                _LOGGER.warning(
                    "DTEK line assignment changed for %s: %s -> %s",
                    self.formatted_address,
                    self._house_group_ids,
                    new_group_ids,
                )
            self._house_group_ids = new_group_ids
            self._last_response = response
            self._schedule_raw = candidate_schedule

            current_schedule_revision = schedule_update_timestamp(candidate_schedule)
            self.last_update_result = classify_schedule_update(
                previous_schedule_revision,
                current_schedule_revision,
                bool(delta),
            )
            if current_schedule_revision != previous_schedule_revision:
                self.last_schedule_revision_received = now_utc
            self.last_schedule_revision = current_schedule_revision
            if self.last_update_result == "updated":
                _LOGGER.info(
                    "DTEK published a new schedule revision for %s: %s",
                    self.formatted_address,
                    current_schedule_revision,
                )
            else:
                _LOGGER.debug(
                    "DTEK schedule check for %s: %s (revision=%s)",
                    self.formatted_address,
                    self.last_update_result,
                    current_schedule_revision,
                )

            self.schedule_ambiguities = publication_ambiguities
            if response.fact is None and "fact_publication" not in self.schedule_ambiguities:
                self.schedule_ambiguities["fact"] = "daily_schedule_payload_missing"
            if response.preset is None and "preset_publication" not in self.schedule_ambiguities:
                self.schedule_ambiguities["preset"] = "weekly_schedule_payload_missing"

            self._planned_raw = self._build_fact_payload(response, now_ua)
            self._probable_raw = self._build_probable_payload(response)
            if any(
                isinstance(day, dict)
                and day.get("status") in {"ScheduleApplies", "NoOutages"}
                for day in self._planned_raw.values()
            ):
                # An explicit all-clear day is a valid schedule too; it must
                # replace an older outage snapshot used during emergencies.
                self._last_good_group_data = self._planned_raw
            self._last_probable_fetch = now_utc
            self._force_address_check = False
            self.last_address_check = now_utc

            self.connection_status = STATE_CONNECTION_OK
            self.consecutive_failures = 0
            self.last_error = None
            self.last_success = now_utc
            self.poll_count += 1

        except (DtekClientError, DtekTransportError, DtekAddressError) as err:
            self.consecutive_failures += 1
            self.last_error = str(err)
            self.connection_status = (
                STATE_CONNECTION_DEGRADED
                if self.consecutive_failures < 3
                else STATE_CONNECTION_ERROR
            )
            _LOGGER.warning(
                "DTEK request failed for %s (%s, failures=%d): %s",
                self.formatted_address,
                self.connection_status,
                self.consecutive_failures,
                err,
            )
            if self._planned_raw is None:
                raise UpdateFailed(f"Initial DTEK schedule fetch failed: {err}") from err

        snapshot = self._build_snapshot(now_utc)
        self._schedule_next_tick()
        return snapshot

    def get_planned_events_between(
        self,
        start_dt: datetime,
        end_dt: datetime,
    ) -> list[OutageEvent]:
        """Return confirmed outage events intersecting [start_dt, end_dt]."""
        if self.data is None:
            return []
        start_ua = to_ua_time(start_dt)
        end_ua = to_ua_time(end_dt)
        return [
            event
            for event in self.data.planned_events
            if event.end > start_ua and event.start < end_ua
        ]

    def get_probable_events_between(
        self,
        start_dt: datetime,
        end_dt: datetime,
    ) -> list[OutageEvent]:
        """Return weekly DTEK preset events intersecting [start_dt, end_dt]."""
        return extract_probable_events(
            self._probable_raw,
            self.region_id,
            self.provider_id,
            DTEK_GROUP_LABEL,
            start_dt,
            end_dt,
        )

    @property
    def ua_tz(self):
        return UA_TZ
