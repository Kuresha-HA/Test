"""Image platform and shared PNG rendering helpers for Yasno Monitor."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import YasnoMonitorConfigEntry
from .const import STATE_STATUS_EMERGENCY_SHUTDOWNS, STATE_STATUS_WAITING_FOR_SCHEDULE
from .coordinator import YasnoMonitorCoordinator
from .entity import YasnoMonitorEntity
from .render import render_schedule_png
from .schedule import build_probable_half_hours, to_ua_time

DAY_TODAY = "today"
DAY_TOMORROW = "tomorrow"


def build_schedule_image_meta(
    coordinator: YasnoMonitorCoordinator,
    day: str,
) -> dict[str, Any]:
    """Build normalized metadata and 48 half-hour slots for today/tomorrow image rendering."""
    snap = coordinator.data
    now_ua = to_ua_time(dt_util.utcnow())
    is_today = day != DAY_TOMORROW

    if snap is None:
        day_date = now_ua.date() if is_today else (now_ua.date() + timedelta(days=1))
        return {
            "day": DAY_TODAY if is_today else DAY_TOMORROW,
            "day_date": day_date,
            "date": day_date.isoformat(),
            "is_today": is_today,
            "group": coordinator.group,
            "status": "unknown",
            "is_emergency": False,
            "half_hours": [],
            "slots": [],
            "slots_text": None,
            "total_outage_hours": None,
            "current_hour": now_ua.hour if is_today else None,
            "updated_on": None,
            "updated_text": None,
            "schedule_signature": f"{day_date.isoformat()}|unknown|0|",
        }

    day_date = (
        (snap.today_date or now_ua.date())
        if is_today
        else (snap.tomorrow_date or (now_ua.date() + timedelta(days=1)))
    )

    if is_today:
        status = snap.status_today
        is_emergency = bool(
            snap.emergency_outages or status == STATE_STATUS_EMERGENCY_SHUTDOWNS
        )
        half_hours = list(snap.half_hours_today_48)
        slots = list(snap.slots_today_formatted)
        total_hours = snap.total_outage_today_hours
        current_hour: int | None = now_ua.hour
    else:
        status = snap.status_tomorrow
        is_emergency = bool(status == STATE_STATUS_EMERGENCY_SHUTDOWNS)
        half_hours = list(snap.half_hours_tomorrow_48)
        slots = list(snap.slots_tomorrow_formatted)
        total_hours = snap.total_outage_tomorrow_hours
        current_hour = None

    if not half_hours and status == STATE_STATUS_WAITING_FOR_SCHEDULE:
        half_hours = build_probable_half_hours(
            coordinator.probable_raw,
            coordinator.region_id,
            coordinator.provider_id,
            coordinator.group,
            day_date,
        )

    updated_on_iso: str | None = None
    updated_text: str | None = None
    if snap.schedule_updated_on is not None:
        upd_ua = to_ua_time(snap.schedule_updated_on)
        updated_on_iso = upd_ua.isoformat()
        updated_text = upd_ua.strftime("%H:%M")

    slots_text = ", ".join(slots) if slots else None
    schedule_signature = (
        f"{day_date.isoformat()}|{status}|{int(is_emergency)}|{','.join(half_hours)}"
    )

    return {
        "day": DAY_TODAY if is_today else DAY_TOMORROW,
        "day_date": day_date,
        "date": day_date.isoformat(),
        "is_today": is_today,
        "group": snap.group or coordinator.group,
        "status": status,
        "is_emergency": is_emergency,
        "half_hours": half_hours,
        "slots": slots,
        "slots_text": slots_text,
        "total_outage_hours": total_hours,
        "current_hour": current_hour,
        "updated_on": updated_on_iso,
        "updated_text": updated_text,
        "schedule_signature": schedule_signature,
    }


async def async_render_schedule_image_bytes(
    hass: HomeAssistant,
    coordinator: YasnoMonitorCoordinator,
    day: str,
) -> tuple[bytes, dict[str, Any]]:
    """Render the schedule PNG bytes off the event loop and return (png_bytes, meta)."""
    meta = build_schedule_image_meta(coordinator, day)
    png_bytes = await hass.async_add_executor_job(
        lambda: render_schedule_png(
            half_hours_48=meta["half_hours"],
            day_date=meta["day_date"],
            group=meta["group"],
            is_today=meta["is_today"],
            is_emergency=meta["is_emergency"],
            current_hour=meta["current_hour"],
            updated_text=meta["updated_text"],
            slots_text=meta["slots_text"],
            total_outage_hours=meta["total_outage_hours"],
            lang="uk",
        )
    )
    return png_bytes, meta


async def async_setup_entry(
    hass: HomeAssistant,
    entry: YasnoMonitorConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Yasno Monitor schedule image entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            YasnoMonitorImageEntity(
                hass,
                coordinator,
                key="schedule_today_image",
                translation_key="schedule_today_image",
                day=DAY_TODAY,
            ),
            YasnoMonitorImageEntity(
                hass,
                coordinator,
                key="schedule_tomorrow_image",
                translation_key="schedule_tomorrow_image",
                day=DAY_TOMORROW,
            ),
        ]
    )


class YasnoMonitorImageEntity(YasnoMonitorEntity, ImageEntity):
    """Rendered PNG schedule entity (Ukrainian UI) for dashboard and notifications."""

    _attr_content_type = "image/png"

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: YasnoMonitorCoordinator,
        *,
        key: str,
        translation_key: str,
        day: str,
    ) -> None:
        YasnoMonitorEntity.__init__(self, coordinator, key)
        ImageEntity.__init__(self, hass)
        self._attr_translation_key = translation_key
        self._day = day
        self._cached_key: tuple[str, int | None, str | None] | None = None
        self._cached_bytes: bytes | None = None
        self._attr_image_last_updated = dt_util.utcnow()

    @property
    def available(self) -> bool:
        return self.coordinator.data is not None

    def _compute_cache_key(
        self, meta: dict[str, Any]
    ) -> tuple[str, int | None, str | None]:
        return (
            meta["schedule_signature"],
            meta["current_hour"],
            meta["updated_text"],
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Invalidate cached PNG only when schedule data or current hour changes."""
        if self.coordinator.data is not None:
            meta = build_schedule_image_meta(self.coordinator, self._day)
            new_key = self._compute_cache_key(meta)
            if new_key != self._cached_key:
                self._cached_key = new_key
                self._cached_bytes = None
                self._attr_image_last_updated = dt_util.utcnow()
        super()._handle_coordinator_update()

    async def async_image(self) -> bytes | None:
        """Return rendered PNG bytes for this day's schedule."""
        if self.coordinator.data is None:
            return None
        meta = build_schedule_image_meta(self.coordinator, self._day)
        cache_key = self._compute_cache_key(meta)
        if self._cached_bytes is not None and self._cached_key == cache_key:
            return self._cached_bytes

        png_bytes, _ = await async_render_schedule_image_bytes(
            self.hass, self.coordinator, self._day
        )
        self._cached_bytes = png_bytes
        self._cached_key = cache_key
        return png_bytes

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.coordinator.data is None:
            return None
        meta = build_schedule_image_meta(self.coordinator, self._day)
        return {
            "day": meta["day"],
            "date": meta["date"],
            "group": meta["group"],
            "status": meta["status"],
            "is_emergency": meta["is_emergency"],
            "slots": meta["slots"],
            "total_outage_hours": meta["total_outage_hours"],
            "updated_on": meta["updated_on"],
            "schedule_signature": meta["schedule_signature"],
        }
