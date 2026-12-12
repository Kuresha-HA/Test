"""Helpers for converting DTEK 30-minute slots to the integration schedule model."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import datetime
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


def classify_schedule_update(
    previous_revision: str | None,
    current_revision: str | None,
    has_delta: bool,
) -> str:
    """Classify the last successful schedule freshness check."""
    if has_delta:
        return "updated"
    if not current_revision:
        return "unknown"
    if previous_revision is None:
        return "initialized"
    if current_revision != previous_revision:
        return "updated"
    return "no_change"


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



def combine_dtek_slot_maps(
    slot_maps: Sequence[Mapping[str | int, Any] | None],
) -> tuple[list[str] | None, str | None]:
    """Combine all feeder maps for an address into its 48 half-hour states.

    A confirmed outage on any assigned feeder means no power for that half-hour.
    Otherwise a possible outage on any feeder is marked possible; only when all
    feeders report yes is power considered available. This matches the
    address-level union used by DTEK Monitor and does not require feeder maps
    to be byte-for-byte identical.
    """
    if not slot_maps:
        return None, "no_line_assignments"

    normalized: list[dict[str, str]] = []
    for raw in slot_maps:
        slots = normalize_dtek_slot_map(raw)
        if slots is None:
            return None, "missing_or_incomplete_line_schedule"
        normalized.append(slots)

    state_pairs = {
        "yes": ("on", "on"),
        "no": ("off", "off"),
        "maybe": ("possible", "possible"),
        "first": ("off", "on"),
        "second": ("on", "off"),
        "mfirst": ("possible", "on"),
        "msecond": ("on", "possible"),
    }
    combined: list[str] = []
    for hour in range(1, 25):
        feeder_pairs = [state_pairs[item[str(hour)]] for item in normalized]
        for half_index in (0, 1):
            half_states = [pair[half_index] for pair in feeder_pairs]
            if "off" in half_states:
                combined.append("off")
            elif "possible" in half_states:
                combined.append("possible")
            else:
                combined.append("on")
    return combined, None


def dtek_half_hour_states_to_schedule_slots(
    states: Sequence[str],
) -> list[dict[str, Any]]:
    """Convert 48 address-level half-hour states into merged schedule intervals."""
    if len(states) != 48 or any(state not in {"on", "off", "possible"} for state in states):
        return []

    result: list[dict[str, Any]] = []
    index = 0
    while index < 48:
        state = states[index]
        end_index = index + 1
        while end_index < 48 and states[end_index] == state:
            end_index += 1
        if state != "on":
            result.append(
                {
                    "start": index * 30,
                    "end": end_index * 30,
                    "type": EVENT_DEFINITE if state == "off" else EVENT_POSSIBLE,
                }
            )
        index = end_index
    return result


def dtek_half_hour_day_status(states: Sequence[str]) -> str:
    """Map combined address-level half-hours to the integration day status."""
    if len(states) != 48:
        return "WaitingForSchedule"
    return "ScheduleApplies" if any(state != "on" for state in states) else "NoOutages"



def is_valid_schedule_timestamp(value: Any) -> bool:
    """Return whether a DTEK fact/preset revision can be parsed unambiguously."""
    if not isinstance(value, str) or not value.strip():
        return False
    value = value.strip()
    for fmt in ("%d.%m.%Y %H:%M", "%H:%M %d.%m.%Y"):
        try:
            datetime.strptime(value, fmt)
            return True
        except ValueError:
            continue
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False
