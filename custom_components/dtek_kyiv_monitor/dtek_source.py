"""Helpers for converting DTEK 30-minute slots to the integration schedule model."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .const import EVENT_DEFINITE, EVENT_NOT_PLANNED, EVENT_POSSIBLE


def _status_value(value: Any) -> str:
    """Return the plain string value from an enum or raw DTEK payload."""
    return str(getattr(value, "value", value)).strip().lower()


def normalize_dtek_slot_map(
    slot_map: Mapping[str | int, Any] | None,
) -> dict[str, str] | None:
    """Validate and normalize a complete DTEK day (48 half-hour slots).

    DTEK uses 1-based slot indexes. Incomplete schedules are rejected instead
    of silently assuming that missing periods have power.
    """
    if not isinstance(slot_map, Mapping):
        return None

    normalized: dict[str, str] = {}
    for index in range(1, 49):
        value = slot_map.get(str(index), slot_map.get(index))
        if value is None:
            return None
        normalized[str(index)] = _status_value(value)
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
    """Convert 48 DTEK slots to the integration's normalized minute intervals.

    DTEK NO/FIRST/SECOND values are treated as definite outage markers.
    MAYBE/MFIRST/MSECOND/UNKNOWN are retained as possible outage markers.
    """
    result: list[dict[str, Any]] = []
    for index in range(1, 49):
        status = slot_map[str(index)]
        if status in {"no", "first", "second"}:
            slot_type = EVENT_DEFINITE
        elif status == "yes":
            slot_type = EVENT_NOT_PLANNED
        else:
            slot_type = EVENT_POSSIBLE
        result.append(
            {
                "start": (index - 1) * 30,
                "end": index * 30,
                "type": slot_type,
            }
        )
    return result


def dtek_day_status(slot_map: Mapping[str, str]) -> str:
    """Map a complete DTEK schedule to the existing day-status vocabulary."""
    if any(value != "yes" for value in slot_map.values()):
        return "ScheduleApplies"
    return "NoOutages"
