"""Data models for Yasno Monitor."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum


class YasnoApiError(Exception):
    """Raised when the Yasno API fails or returns an invalid payload."""


class YasnoNotFoundError(YasnoApiError):
    """Raised when the Yasno API returns HTTP 404 for an address or ID."""


class OutageSource(StrEnum):
    """Origin of an outage event."""

    PLANNED = "planned"
    PROBABLE = "probable"


@dataclass(frozen=True)
class OutageSlot:
    """Single wall-clock slot within a day (minutes from midnight)."""

    start_min: int
    end_min: int
    slot_type: str


@dataclass(frozen=True)
class OutageEvent:
    """Resolved timezone-aware outage or connectivity interval."""

    event_type: str
    start: datetime
    end: datetime
    source: OutageSource


@dataclass(frozen=True)
class ResolvedAddress:
    """Result of resolving a street and house to Yasno IDs and group."""

    region_id: int
    provider_id: int
    city_id: int | None
    city_name: str | None
    street_id: int
    street_name: str
    house_id: int
    house_name: str
    group: str
    healed: bool = False


@dataclass
class ScheduleSnapshot:
    """Normalized snapshot computed for the current wall-clock instant."""

    group: str
    electricity_state: str
    power_scheduled: bool | None
    emergency_outages: bool
    status_today: str
    status_tomorrow: str
    schedule_today_text: str
    schedule_tomorrow_text: str
    total_outage_today_hours: float | None
    total_outage_tomorrow_hours: float | None
    slots_today_formatted: list[str] = field(default_factory=list)
    slots_tomorrow_formatted: list[str] = field(default_factory=list)
    half_hours_today_48: list[str] = field(default_factory=list)
    half_hours_tomorrow_48: list[str] = field(default_factory=list)
    next_planned_outage: datetime | None = None
    next_connectivity: datetime | None = None
    next_probable_outage: datetime | None = None
    minutes_to_outage: int | None = None
    minutes_to_connectivity: int | None = None
    schedule_updated_on: datetime | None = None
    today_date: date | None = None
    tomorrow_date: date | None = None
    current_planned_event: OutageEvent | None = None
    current_probable_event: OutageEvent | None = None
    planned_events: list[OutageEvent] = field(default_factory=list)
    probable_events_sample: list[OutageEvent] = field(default_factory=list)
