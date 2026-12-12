"""Helpers for converting DTEK 30-minute slots to the integration schedule model."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from typing import Any

from .const import EVENT_DEFINITE, EVENT_NOT_PLANNED, EVENT_POSSIBLE


def _status_value(value: Any) -> str:
    """Return the plain string value from an enum or raw DTEK payload."""
    return str(getattr(value, "value", value)).strip().lower()


def normalize_dtek_slot_map(
    slot_map: Mapping[str | int, Any] | None,
) -> dict[str, str] | None:
    """Validate and normalize a complete DTEK day (24 hourly cells).

    DTEK's API returns 24 one-hour cells. Values FIRST/SECOND (and
    MFIRST/MSECOND) describe only the first or second 30 minutes within
    that hour; they are not separate array cells.
    """
    if not isinstance(slot_map, Mapping):
        return None

    normalized: dict[str, str] = {}
    for index in range(1, 25):
        value = slot_map.get(str(index), slot_map.get(index))
        if value is None:
            return None
        status = _status_value(value)
        if status not in {"yes", "no", "maybe", "first", "second", "mfirst", "msecond"}:
            return None
        normalized[str(index)] = status
    return normalized


def consensus_slot_map(
    slot_maps: Sequence[Mapping[str | int, Any] | None],
) -> tuple[dict[str, str] | None, str | None]:
    """Return a schedule only when every assigned DTEK line agrees exactly."""
    if not slot_maps:
        return None, "no_line_assignments"

    normalized: list[dict[str, str]] = []
    for raw in slot_maps:
        item = normalize_dtek_slot_map(raw)
        if item is None:
            return None, "missing_or_incomplete_line_schedule"
        normalized.append(item)

    first = normalized[0]
    if any(item != first for item in normalized[1:]):
        return None, "conflicting_line_schedules"
    return first, None


def dtek_slots_to_schedule_slots(
    slot_map: Mapping[str, str],
) -> list[dict[str, Any]]:
    """Convert DTEK's 24 hourly cells to minute intervals.

    Status semantics match DTEK Monitor:
      yes      -> full hour, no outage
      no       -> full-hour definite outage
      maybe    -> full-hour possible outage
      first    -> definite outage in the first half-hour
      second   -> definite outage in the second half-hour
      mfirst   -> possible outage in the first half-hour
      msecond  -> possible outage in the second half-hour
    """
    status_map = {
        "yes": (EVENT_NOT_PLANNED, 0, 60),
        "no": (EVENT_DEFINITE, 0, 60),
        "maybe": (EVENT_POSSIBLE, 0, 60),
        "first": (EVENT_DEFINITE, 0, 30),
        "second": (EVENT_DEFINITE, 30, 60),
        "mfirst": (EVENT_POSSIBLE, 0, 30),
        "msecond": (EVENT_POSSIBLE, 30, 60),
    }
    result: list[dict[str, Any]] = []
    for index in range(1, 25):
        mapped = status_map[slot_map[str(index)]]
        slot_type, offset_start, offset_end = mapped
        hour_start = (index - 1) * 60
        result.append(
            {
                "start": hour_start + offset_start,
                "end": hour_start + offset_end,
                "type": slot_type,
            }
        )
    return result


def dtek_day_status(slot_map: Mapping[str, str]) -> str:
    """Map a complete DTEK schedule to the existing day-status vocabulary."""
    if any(value != "yes" for value in slot_map.values()):
        return "ScheduleApplies"
    return "NoOutages"



def merge_schedule_payloads(
    base: Mapping[str, Any] | None,
    *updates: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Merge DTEK fact/preset blocks, replacing only blocks actually supplied."""
    merged: dict[str, Any] = deepcopy(dict(base)) if isinstance(base, Mapping) else {}
    for update in updates:
        if not isinstance(update, Mapping):
            continue
        for key in ("fact", "preset"):
            value = update.get(key)
            if isinstance(value, Mapping):
                merged[key] = deepcopy(dict(value))
    return merged


def schedule_update_timestamp(schedule_payload: Mapping[str, Any] | None) -> str | None:
    """Return the source revision used by DTEK's checkDisconUpdate endpoint."""
    if not isinstance(schedule_payload, Mapping):
        return None
    fact = schedule_payload.get("fact")
    preset = schedule_payload.get("preset")
    for raw in (
        fact.get("update") if isinstance(fact, Mapping) else None,
        preset.get("updateFact") if isinstance(preset, Mapping) else None,
    ):
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


def build_published_house_payload(
    address_payload: Mapping[str, Any],
    schedule_payload: Mapping[str, Any] | None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Combine an exact-house response with website schedule data and publication flags.

    Address-specific flags always come from getHomeNum(house_num=...). The
    schedule blocks come from the same page's DisconSchedule objects or the
    subsequent checkDisconUpdate delta. Hidden/unpublished blocks are removed.
    """
    result: dict[str, Any] = deepcopy(dict(address_payload))
    if isinstance(schedule_payload, Mapping):
        for key in ("fact", "preset"):
            value = schedule_payload.get(key)
            if isinstance(value, Mapping):
                result[key] = deepcopy(dict(value))
    ambiguities: dict[str, str] = {}

    if result.get("showCurSchedule") is not True or result.get("showTableSchedule") is not True:
        result.pop("fact", None)
        result.pop("preset", None)
        ambiguities["publication"] = (
            "schedule_unpublished"
            if result.get("showTableSchedule") is False or result.get("showCurSchedule") is False
            else "schedule_publication_unverified"
        )
        return result, ambiguities

    if result.get("showTableFact") is not True:
        result.pop("fact", None)
        ambiguities["fact_publication"] = (
            "daily_schedule_unpublished"
            if result.get("showTableFact") is False
            else "daily_schedule_publication_unverified"
        )

    if result.get("showTablePlan") is not True:
        result.pop("preset", None)
        ambiguities["preset_publication"] = (
            "weekly_schedule_unpublished"
            if result.get("showTablePlan") is False
            else "weekly_schedule_publication_unverified"
        )

    return result, ambiguities
