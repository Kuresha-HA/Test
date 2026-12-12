"""Coordinator with anti-flicker caching and self-healing address resolution."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import YasnoApiClient
from .const import (
    API_STATUS_EMERGENCY_SHUTDOWNS,
    CONF_ADDRESS_CHECK_INTERVAL,
    CONF_CITY_ID,
    CONF_CITY_NAME,
    CONF_GROUP,
    CONF_HAS_CITIES,
    CONF_HOUSE_ID,
    CONF_HOUSE_NAME,
    CONF_MODE,
    CONF_NOTIFY_GROUP_CHANGE,
    CONF_PROVIDER_ID,
    CONF_PROVIDER_NAME,
    CONF_REGION_ID,
    CONF_REGION_NAME,
    CONF_PRESERVE_SCHEDULE_ON_EMERGENCY,
    CONF_SCAN_INTERVAL,
    CONF_STREET_ID,
    CONF_STREET_NAME,
    DEFAULT_ADDRESS_CHECK_HOURS,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    EVENT_GROUP_CHANGED,
    MODE_ADDRESS,
    PROBABLE_REFRESH_SECONDS,
    STATE_CONNECTION_DEGRADED,
    STATE_CONNECTION_ERROR,
    STATE_CONNECTION_OK,
    UA_TZ,
)
from .i18n import resolve_lang, tr
from .models import OutageEvent, ScheduleSnapshot, YasnoApiError
from .schedule import compute_snapshot, extract_probable_events, to_ua_time

_LOGGER = logging.getLogger(__name__)


class YasnoMonitorCoordinator(DataUpdateCoordinator[ScheduleSnapshot]):
    """Coordinate Yasno schedule polling, address healing and wall-clock ticks."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.config_entry = entry
        self.api = YasnoApiClient(async_get_clientsession(hass))

        scan_minutes = int(
            entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES)
        )
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(minutes=scan_minutes),
            config_entry=entry,
        )

        # Network & cache state
        self._planned_raw: dict[str, Any] | None = None
        self._probable_raw: dict[str, Any] | None = None
        self._last_good_group_data: dict[str, Any] | None = None
        self._last_probable_fetch: datetime | None = None
        self._last_address_check: datetime | None = None
        self._force_address_check: bool = False

        # Diagnostics
        self.connection_status: str = STATE_CONNECTION_OK
        self.consecutive_failures: int = 0
        self.last_error: str | None = None
        self.last_success: datetime | None = None
        self.last_address_check: datetime | None = None
        self.previous_group: str | None = None
        self.address_auto_heals: int = 0
        self.poll_count: int = 0

        # Local boundary timer & in-place reload guard
        self._unsub_tick: CALLBACK_TYPE | None = None
        self._suppress_reload_once: bool = False

    def consume_reload_suppression(self) -> bool:
        """Consume flag preventing reload after silent in-place self-healing."""
        if self._suppress_reload_once:
            self._suppress_reload_once = False
            return True
        return False

    @property
    def mode(self) -> str:
        return str(self.config_entry.data.get(CONF_MODE, MODE_ADDRESS))

    @property
    def region_id(self) -> int:
        return int(self.config_entry.data[CONF_REGION_ID])

    @property
    def region_name(self) -> str:
        return str(self.config_entry.data.get(CONF_REGION_NAME, ""))

    @property
    def provider_id(self) -> int:
        return int(self.config_entry.data[CONF_PROVIDER_ID])

    @property
    def provider_name(self) -> str:
        return str(self.config_entry.data.get(CONF_PROVIDER_NAME, ""))

    @property
    def group(self) -> str:
        return str(self.config_entry.data.get(CONF_GROUP, ""))

    @property
    def lang(self) -> str:
        """Resolved HA UI language ('ru', 'uk', or 'en')."""
        return resolve_lang(self.hass.config.language)

    @property
    def formatted_address(self) -> str:
        """Human-readable address or group string."""
        data = self.config_entry.data
        if self.mode != MODE_ADDRESS:
            return tr(self.lang, "group_label", group=self.group)
        parts = [
            data.get(CONF_REGION_NAME),
            data.get(CONF_CITY_NAME),
            data.get(CONF_STREET_NAME),
            data.get(CONF_HOUSE_NAME),
        ]
        return ", ".join(str(p) for p in parts if p)

    @property
    def preserve_schedule_on_emergency(self) -> bool:
        return bool(
            self.config_entry.options.get(CONF_PRESERVE_SCHEDULE_ON_EMERGENCY, True)
        )

    @property
    def address_check_interval(self) -> timedelta:
        hours = int(
            self.config_entry.options.get(
                CONF_ADDRESS_CHECK_INTERVAL, DEFAULT_ADDRESS_CHECK_HOURS
            )
        )
        return timedelta(hours=hours)

    @property
    def notify_group_change(self) -> bool:
        return bool(self.config_entry.options.get(CONF_NOTIFY_GROUP_CHANGE, True))

    @property
    def probable_raw(self) -> dict[str, Any] | None:
        """Return cached weekly probable-outages payload if available."""
        return self._probable_raw

    async def async_recheck_address_now(self) -> None:
        """Force immediate address/group verification and schedule refresh."""
        self._force_address_check = True
        await self.async_request_refresh()

    async def _maybe_resolve_address(self, now_utc: datetime) -> None:
        """Verify cached address IDs & group; self-heal transparently on 404/change."""
        if self.mode != MODE_ADDRESS:
            return

        due = (
            self._force_address_check
            or self._last_address_check is None
            or (now_utc - self._last_address_check) >= self.address_check_interval
        )
        if not due:
            return

        data = self.config_entry.data
        resolved = await self.api.resolve_address(
            region_id=self.region_id,
            provider_id=self.provider_id,
            street_name=str(data.get(CONF_STREET_NAME, "")),
            house_name=str(data.get(CONF_HOUSE_NAME, "")),
            has_cities=bool(data.get(CONF_HAS_CITIES, False)),
            city_name=data.get(CONF_CITY_NAME),
            city_id=data.get(CONF_CITY_ID),
            street_id=data.get(CONF_STREET_ID),
            house_id=data.get(CONF_HOUSE_ID),
            force_text_lookup=self._force_address_check,
        )
        self._force_address_check = False
        self._last_address_check = now_utc
        self.last_address_check = now_utc

        old_group = self.group
        ids_changed = (
            resolved.city_id != data.get(CONF_CITY_ID)
            or resolved.street_id != data.get(CONF_STREET_ID)
            or resolved.house_id != data.get(CONF_HOUSE_ID)
        )
        group_changed = bool(old_group) and resolved.group != old_group

        if resolved.healed or ids_changed or group_changed:
            new_data = dict(data)
            new_data[CONF_CITY_ID] = resolved.city_id
            if resolved.city_name:
                new_data[CONF_CITY_NAME] = resolved.city_name
            new_data[CONF_STREET_ID] = resolved.street_id
            new_data[CONF_STREET_NAME] = resolved.street_name
            new_data[CONF_HOUSE_ID] = resolved.house_id
            new_data[CONF_HOUSE_NAME] = resolved.house_name
            new_data[CONF_GROUP] = resolved.group

            self._suppress_reload_once = True
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data=new_data,
            )

            if resolved.healed or ids_changed:
                self.address_auto_heals += 1
                _LOGGER.info(
                    "Self-healed Yasno IDs for %s: street=%s house=%s group=%s",
                    self.formatted_address,
                    resolved.street_id,
                    resolved.house_id,
                    resolved.group,
                )

            if group_changed:
                self.previous_group = old_group
                _LOGGER.warning(
                    "Yasno group changed for %s: %s -> %s",
                    self.formatted_address,
                    old_group,
                    resolved.group,
                )
                self.hass.bus.async_fire(
                    EVENT_GROUP_CHANGED,
                    {
                        "entry_id": self.config_entry.entry_id,
                        "title": self.config_entry.title,
                        "address": self.formatted_address,
                        "old_group": old_group,
                        "new_group": resolved.group,
                    },
                )
                if self.notify_group_change:
                    persistent_notification.async_create(
                        self.hass,
                        tr(
                            self.lang,
                            "notify_group_body",
                            address=self.formatted_address,
                            old_group=old_group,
                            new_group=resolved.group,
                        ),
                        title=tr(self.lang, "notify_group_title"),
                        notification_id=f"{DOMAIN}_group_{self.config_entry.entry_id}",
                    )

    def _build_snapshot(self, now_utc: datetime | None = None) -> ScheduleSnapshot:
        """Compute snapshot from currently cached API payloads."""
        ref_now = now_utc or dt_util.utcnow()
        group_data = (
            self._planned_raw.get(self.group)
            if isinstance(self._planned_raw, dict)
            else None
        )
        return compute_snapshot(
            group=self.group,
            group_data=group_data,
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
        next_minute = (now_utc + timedelta(minutes=1)).replace(second=0, microsecond=50000)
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
        """Refresh time-sensitive sensors locally WITHOUT resetting update_interval."""
        if self._planned_raw is not None:
            self.data = self._build_snapshot(dt_util.utcnow())
            self.async_update_listeners()
        self._schedule_next_tick()

    async def _async_update_data(self) -> ScheduleSnapshot:
        """Poll Yasno API with address self-healing and anti-flicker cache fallback."""
        now_utc = dt_util.utcnow()
        try:
            try:
                await self._maybe_resolve_address(now_utc)
            except YasnoApiError as addr_err:
                if not self.group:
                    raise
                _LOGGER.warning(
                    "Yasno address recheck failed (keeping group %s): %s",
                    self.group,
                    addr_err,
                )
            planned = await self.api.fetch_planned_outages(
                self.region_id,
                self.provider_id,
            )
            self._planned_raw = planned

            group_data = planned.get(self.group)
            if isinstance(group_data, dict):
                today_status = (group_data.get("today") or {}).get("status")
                if today_status != API_STATUS_EMERGENCY_SHUTDOWNS:
                    self._last_good_group_data = group_data

            if (
                self._probable_raw is None
                or self._last_probable_fetch is None
                or (now_utc - self._last_probable_fetch).total_seconds()
                >= PROBABLE_REFRESH_SECONDS
            ):
                try:
                    self._probable_raw = await self.api.fetch_probable_outages(
                        self.region_id,
                        self.provider_id,
                    )
                    self._last_probable_fetch = now_utc
                except YasnoApiError as prob_err:
                    _LOGGER.debug("Probable outages fetch skipped: %s", prob_err)

            self.connection_status = STATE_CONNECTION_OK
            self.consecutive_failures = 0
            self.last_error = None
            self.last_success = now_utc
            self.poll_count += 1

        except YasnoApiError as err:
            self.consecutive_failures += 1
            self.last_error = str(err)
            self.connection_status = (
                STATE_CONNECTION_DEGRADED
                if self.consecutive_failures < 3
                else STATE_CONNECTION_ERROR
            )
            _LOGGER.warning(
                "Yasno API temporary error for %s (%s, failures=%d): %s",
                self.formatted_address,
                self.connection_status,
                self.consecutive_failures,
                err,
            )
            if self._planned_raw is None:
                raise UpdateFailed(f"Initial Yasno API fetch failed: {err}") from err

        snapshot = self._build_snapshot(now_utc)
        self._schedule_next_tick()
        return snapshot

    def get_planned_events_between(
        self,
        start_dt: datetime,
        end_dt: datetime,
    ) -> list[OutageEvent]:
        """Return planned outage events intersecting [start_dt, end_dt]."""
        if self.data is None:
            return []
        start_ua = to_ua_time(start_dt)
        end_ua = to_ua_time(end_dt)
        return [
            ev
            for ev in self.data.planned_events
            if ev.end > start_ua and ev.start < end_ua
        ]

    def get_probable_events_between(
        self,
        start_dt: datetime,
        end_dt: datetime,
    ) -> list[OutageEvent]:
        """Return weekly probable outage events intersecting [start_dt, end_dt]."""
        return extract_probable_events(
            self._probable_raw,
            self.region_id,
            self.provider_id,
            self.group,
            start_dt,
            end_dt,
        )

    @property
    def ua_tz(self):
        return UA_TZ
