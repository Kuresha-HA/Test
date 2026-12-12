"""DST-safe schedule parsing, cross-midnight merging and snapshot computation."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import math
from typing import Any

from .const import (
    API_STATUS_EMERGENCY_SHUTDOWNS,
    API_STATUS_WAITING_FOR_SCHEDULE,
    API_TO_DAY_STATUS,
    EVENT_DEFINITE,
    EVENT_NOT_PLANNED,
    STATE_ELECTRICITY_EMERGENCY,
    STATE_ELECTRICITY_NO_OUTAGES,
    STATE_ELECTRICITY_NORMAL,
    STATE_ELECTRICITY_OUTAGE,
    STATE_ELECTRICITY_UNKNOWN,
    STATE_STATUS_EMERGENCY_SHUTDOWNS,
    STATE_STATUS_NO_OUTAGES,
    STATE_STATUS_SCHEDULE_APPLIES,
    STATE_STATUS_UNKNOWN,
    STATE_STATUS_WAITING_FOR_SCHEDULE,
    UA_TZ,
)
from .i18n import tr
from .models import OutageEvent, OutageSlot, OutageSource, ScheduleSnapshot


def to_ua_time(value: datetime) -> datetime:
    """Convert an aware or naive datetime to Europe/Kyiv time."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UA_TZ)
    return value.astimezone(UA_TZ)


def _extract_block_date(block: dict[str, Any] | None) -> date | None:
    """Parse ISO date from a Yasno API day block."""
    if not isinstance(block, dict):
        return None
    raw_date = block.get("date")
    if not raw_date:
        return None
    try:
        return datetime.fromisoformat(str(raw_date)).date()
    except ValueError:
        return None


def minutes_to_dt(minutes: int, target_date: date) -> datetime:
    """Convert minutes from midnight (0..1440) to a Kyiv-aware datetime."""
    days, rem = divmod(int(minutes), 1440)
    return datetime.combine(
        target_date + timedelta(days=days),
        time(rem // 60, rem % 60),
        tzinfo=UA_TZ,
    )


def _fmt_min(minutes: int) -> str:
    """Format 0..1440 minute offsets as HH:MM (1440 -> 00:00)."""
    _, rem = divmod(int(minutes), 1440)
    if int(minutes) == 1440:
        return "00:00"
    return f"{rem // 60:02d}:{rem % 60:02d}"


def _parse_slots(raw_slots: list[dict[str, Any]] | None) -> list[OutageSlot]:
    """Parse raw slot dicts into sorted OutageSlot objects."""
    if not isinstance(raw_slots, list):
        return []
    parsed: list[OutageSlot] = []
    for item in raw_slots:
        if not isinstance(item, dict):
            continue
        start = item.get("start")
        end = item.get("end")
        slot_type = item.get("type")
        if isinstance(start, (int, float)) and isinstance(end, (int, float)) and slot_type:
            parsed.append(OutageSlot(int(start), int(end), str(slot_type)))
    return sorted(parsed, key=lambda s: s.start_min)


def _slots_to_half_hours(slots: list[OutageSlot]) -> list[str]:
    """Build 48 half-hour power status flags ('on'/'off'/'possible') matching Kyiv day slots."""
    if not slots:
        return []
    half_hours = ["on"] * 48
    for idx in range(48):
        midpoint = idx * 30 + 15
        for slot in slots:
            if slot.start_min <= midpoint < slot.end_min:
                if slot.slot_type == EVENT_DEFINITE:
                    half_hours[idx] = "off"
                elif slot.slot_type == EVENT_NOT_PLANNED:
                    half_hours[idx] = "on"
                else:
                    half_hours[idx] = "possible"
                break
    return half_hours


def build_probable_half_hours(
    probable_raw: dict[str, Any] | None,
    region_id: int,
    provider_id: int,
    group: str,
    target_date: date,
) -> list[str]:
    """Build 48 half-hour gray-zone flags ('on'/'possible') from weekly probable outages."""
    if not isinstance(probable_raw, dict):
        return []
    slots_by_wd = (
        probable_raw.get(str(region_id), {})
        .get("dsos", {})
        .get(str(provider_id), {})
        .get("groups", {})
        .get(group, {})
        .get("slots", {})
    )
    if not isinstance(slots_by_wd, dict):
        return []
    wd_slots = _parse_slots(slots_by_wd.get(str(target_date.weekday())))
    if not wd_slots:
        return []
    half_hours = ["on"] * 48
    for idx in range(48):
        midpoint = idx * 30 + 15
        for slot in wd_slots:
            if slot.start_min <= midpoint < slot.end_min:
                if slot.slot_type != EVENT_NOT_PLANNED:
                    half_hours[idx] = "possible"
                break
    return half_hours


def _merge_adjacent_events(events: list[OutageEvent]) -> list[OutageEvent]:
    """Merge back-to-back outage events of the same type (including across midnight)."""
    if not events:
        return []
    ordered = sorted(events, key=lambda e: e.start)
    merged: list[OutageEvent] = [ordered[0]]
    for ev in ordered[1:]:
        prev = merged[-1]
        if (
            prev.event_type == ev.event_type
            and prev.source == ev.source
            and prev.end == ev.start
        ):
            merged[-1] = OutageEvent(
                event_type=prev.event_type,
                start=prev.start,
                end=ev.end,
                source=prev.source,
            )
        else:
            merged.append(ev)
    return merged


def _merge_adjacent_slots(slots: list[OutageSlot]) -> list[OutageSlot]:
    """Merge contiguous intervals of the same type into one continuous range."""
    if not slots:
        return []

    ordered = sorted(slots, key=lambda slot: (slot.start_min, slot.end_min))
    merged: list[OutageSlot] = [ordered[0]]
    for slot in ordered[1:]:
        previous = merged[-1]
        if (
            previous.slot_type == slot.slot_type
            and previous.end_min == slot.start_min
        ):
            merged[-1] = OutageSlot(
                start_min=previous.start_min,
                end_min=slot.end_min,
                slot_type=previous.slot_type,
            )
        else:
            merged.append(slot)
    return merged


def _build_day_summary(
    day_data: dict[str, Any] | None,
    day_status: str,
    lang: str = "en",
) -> tuple[str, list[str], float | None, list[str]]:
    """Build readable schedule string, slot strings, outage hours and 48-slot array."""
    if day_status == STATE_STATUS_WAITING_FOR_SCHEDULE or not isinstance(day_data, dict):
        return tr(lang, "waiting_for_schedule"), [], None, []

    slots = _parse_slots(day_data.get("slots"))
    definite = [s for s in slots if s.slot_type == EVENT_DEFINITE]
    total_hours = round(
        sum(max(0, s.end_min - s.start_min) for s in definite) / 60.0,
        1,
    )
    merged_definite = _merge_adjacent_slots(definite)
    formatted = [
        f"{_fmt_min(s.start_min)}–{_fmt_min(s.end_min)}"
        for s in merged_definite
    ]
    half_hours = _slots_to_half_hours(slots)

    if day_status == STATE_STATUS_EMERGENCY_SHUTDOWNS and not definite:
        return tr(lang, "emergency_shutdowns"), [], None, []
    if not definite and any(s.slot_type == EVENT_POSSIBLE for s in slots):
        return tr(lang, "possible_outages"), [], 0.0, half_hours or (["on"] * 48)
    if day_status == STATE_STATUS_NO_OUTAGES or not definite:
        return tr(lang, "no_outages"), [], 0.0, half_hours or (["on"] * 48)

    text = ", ".join(formatted)
    if day_status == STATE_STATUS_EMERGENCY_SHUTDOWNS:
        text = f"⚠️ {text}"
    return text[:255], formatted, total_hours, half_hours


def extract_probable_events(
    probable_raw: dict[str, Any] | None,
    region_id: int,
    provider_id: int,
    group: str,
    start_dt: datetime,
    end_dt: datetime,
) -> list[OutageEvent]:
    """Build timezone-aware probable outage events within [start_dt, end_dt]."""
    if not isinstance(probable_raw, dict):
        return []
    slots_by_wd = (
        probable_raw.get(str(region_id), {})
        .get("dsos", {})
        .get(str(provider_id), {})
        .get("groups", {})
        .get(group, {})
        .get("slots", {})
    )
    if not isinstance(slots_by_wd, dict):
        return []

    start_ua = to_ua_time(start_dt)
    end_ua = to_ua_time(end_dt)
    cur_date = start_ua.date() - timedelta(days=1)
    end_date = end_ua.date() + timedelta(days=1)

    events: list[OutageEvent] = []
    while cur_date <= end_date:
        wd_slots = _parse_slots(slots_by_wd.get(str(cur_date.weekday())))
        for slot in wd_slots:
            if slot.slot_type != EVENT_DEFINITE:
                continue
            ev_start = minutes_to_dt(slot.start_min, cur_date)
            ev_end = minutes_to_dt(slot.end_min, cur_date)
            if ev_end <= start_ua or ev_start >= end_ua:
                continue
            events.append(
                OutageEvent(
                    event_type=slot.slot_type,
                    start=ev_start,
                    end=ev_end,
                    source=OutageSource.PROBABLE,
                )
            )
        cur_date += timedelta(days=1)
    return _merge_adjacent_events(events)


def compute_snapshot(
    *,
    group: str,
    group_data: dict[str, Any] | None,
    last_good_group_data: dict[str, Any] | None,
    probable_raw: dict[str, Any] | None,
    region_id: int,
    provider_id: int,
    preserve_schedule_on_emergency: bool,
    now_dt: datetime,
    lang: str = "en",
) -> ScheduleSnapshot:
    """Compute a complete, consistent ScheduleSnapshot at a given UTC/local instant."""
    now_ua = to_ua_time(now_dt)

    if not isinstance(group_data, dict):
        no_data_text = tr(lang, "no_data")
        local_today = now_ua.date()
        return ScheduleSnapshot(
            group=group,
            electricity_state=STATE_ELECTRICITY_UNKNOWN,
            power_scheduled=None,
            emergency_outages=False,
            status_today=STATE_STATUS_UNKNOWN,
            status_tomorrow=STATE_STATUS_UNKNOWN,
            schedule_today_text=no_data_text,
            schedule_tomorrow_text=no_data_text,
            total_outage_today_hours=None,
            total_outage_tomorrow_hours=None,
            today_date=local_today,
            tomorrow_date=local_today + timedelta(days=1),
        )

    local_today = now_ua.date()
    local_tomorrow = local_today + timedelta(days=1)

    today_raw = group_data.get("today") if isinstance(group_data.get("today"), dict) else None
    tomorrow_raw = (
        group_data.get("tomorrow") if isinstance(group_data.get("tomorrow"), dict) else None
    )

    api_today_date = _extract_block_date(today_raw)
    api_tomorrow_date = _extract_block_date(tomorrow_raw)

    if api_today_date is not None and api_today_date < local_today:
        if api_tomorrow_date == local_today:
            today_raw = tomorrow_raw
            api_today_date = api_tomorrow_date
            tomorrow_raw = {
                "status": API_STATUS_WAITING_FOR_SCHEDULE,
                "date": local_tomorrow.isoformat(),
                "slots": [],
            }
            api_tomorrow_date = local_tomorrow
        else:
            today_raw = {
                "status": API_STATUS_WAITING_FOR_SCHEDULE,
                "date": local_today.isoformat(),
                "slots": [],
            }
            api_today_date = local_today
            tomorrow_raw = {
                "status": API_STATUS_WAITING_FOR_SCHEDULE,
                "date": local_tomorrow.isoformat(),
                "slots": [],
            }
            api_tomorrow_date = local_tomorrow

    resolved_today_date = api_today_date or local_today
    resolved_tomorrow_date = api_tomorrow_date or (resolved_today_date + timedelta(days=1))
    effective_group_data = {**group_data, "today": today_raw, "tomorrow": tomorrow_raw}

    raw_today_status = (today_raw or {}).get("status")
    raw_tomorrow_status = (tomorrow_raw or {}).get("status")
    status_today = API_TO_DAY_STATUS.get(str(raw_today_status), STATE_STATUS_UNKNOWN)
    status_tomorrow = API_TO_DAY_STATUS.get(str(raw_tomorrow_status), STATE_STATUS_UNKNOWN)

    is_emergency = raw_today_status == API_STATUS_EMERGENCY_SHUTDOWNS

    updated_on: datetime | None = None
    if raw_upd := group_data.get("updatedOn"):
        try:
            updated_on = datetime.fromisoformat(str(raw_upd))
        except ValueError:
            updated_on = None

    # Determine which schedule dict supplies slot events (handle emergency preservation)
    slot_source_data = effective_group_data
    if is_emergency:
        if not preserve_schedule_on_emergency:
            slot_source_data = {}
        elif (
            not _parse_slots((today_raw or {}).get("slots"))
            and isinstance(last_good_group_data, dict)
        ):
            matched_block = None
            for candidate_key in ("today", "tomorrow"):
                candidate = last_good_group_data.get(candidate_key)
                if (
                    isinstance(candidate, dict)
                    and _extract_block_date(candidate) == local_today
                ):
                    matched_block = candidate
                    break
            if matched_block is not None:
                slot_source_data = {"today": matched_block, "tomorrow": tomorrow_raw}

    today_slot_block = (
        slot_source_data.get("today")
        if isinstance(slot_source_data.get("today"), dict)
        else None
    )
    tomorrow_slot_block = (
        slot_source_data.get("tomorrow")
        if isinstance(slot_source_data.get("tomorrow"), dict)
        else None
    )

    today_text, today_fmt, today_hours, today_48 = _build_day_summary(
        today_slot_block if is_emergency else today_raw,
        status_today,
        lang,
    )
    tomorrow_text, tomorrow_fmt, tomorrow_hours, tomorrow_48 = _build_day_summary(
        tomorrow_slot_block if is_emergency else tomorrow_raw,
        status_tomorrow,
        lang,
    )

    # Extract Definite outage events across today & tomorrow and merge across midnight
    raw_events: list[OutageEvent] = []
    for block in (today_slot_block, tomorrow_slot_block):
        if not isinstance(block, dict) or "date" not in block:
            continue
        try:
            block_date = datetime.fromisoformat(str(block["date"])).date()
        except ValueError:
            continue
        for slot in _parse_slots(block.get("slots")):
            if slot.slot_type != EVENT_DEFINITE:
                continue
            raw_events.append(
                OutageEvent(
                    event_type=EVENT_DEFINITE,
                    start=minutes_to_dt(slot.start_min, block_date),
                    end=minutes_to_dt(slot.end_min, block_date),
                    source=OutageSource.PLANNED,
                )
            )

    planned_events = _merge_adjacent_events(raw_events)

    current_planned: OutageEvent | None = None
    next_outage: datetime | None = None
    next_connectivity: datetime | None = None

    for ev in planned_events:
        if ev.start <= now_ua < ev.end:
            current_planned = ev
            next_connectivity = ev.end
        elif ev.start > now_ua:
            if next_outage is None:
                next_outage = ev.start
            if next_connectivity is None:
                # End of the upcoming outage window = next time power is expected back
                next_connectivity = ev.end

    # Electricity & binary power status
    has_slots = bool(_parse_slots((today_slot_block or {}).get("slots")))
    current_slot_index = now_ua.hour * 2 + (now_ua.minute // 30)
    current_slot_possible = (
        len(today_48) == 48 and today_48[current_slot_index] == "possible"
    )
    if is_emergency:
        electricity_state = STATE_ELECTRICITY_EMERGENCY
        power_scheduled: bool | None = (current_planned is None) if has_slots else None
    elif current_planned is not None:
        electricity_state = STATE_ELECTRICITY_OUTAGE
        power_scheduled = False
    elif current_slot_possible:
        # A possible/uncertain slot is not proof that power is available.
        electricity_state = STATE_ELECTRICITY_UNKNOWN
        power_scheduled = None
    elif status_today == STATE_STATUS_NO_OUTAGES:
        electricity_state = STATE_ELECTRICITY_NO_OUTAGES
        power_scheduled = True
    elif status_today == STATE_STATUS_SCHEDULE_APPLIES:
        electricity_state = STATE_ELECTRICITY_NORMAL
        power_scheduled = True
    else:
        electricity_state = STATE_ELECTRICITY_UNKNOWN
        power_scheduled = None

    minutes_to_outage = (
        max(0, math.ceil((next_outage - now_ua).total_seconds() / 60.0))
        if next_outage is not None
        else None
    )
    minutes_to_connectivity = (
        max(0, math.ceil((next_connectivity - now_ua).total_seconds() / 60.0))
        if next_connectivity is not None
        else None
    )

    probable_events = extract_probable_events(
        probable_raw,
        region_id,
        provider_id,
        group,
        now_ua,
        now_ua + timedelta(days=7),
    )
    current_probable: OutageEvent | None = None
    next_probable: datetime | None = None
    for ev in probable_events:
        if ev.start <= now_ua < ev.end:
            current_probable = ev
        elif ev.start > now_ua and next_probable is None:
            next_probable = ev.start

    return ScheduleSnapshot(
        group=group,
        electricity_state=electricity_state,
        power_scheduled=power_scheduled,
        emergency_outages=is_emergency,
        status_today=status_today,
        status_tomorrow=status_tomorrow,
        schedule_today_text=today_text,
        schedule_tomorrow_text=tomorrow_text,
        total_outage_today_hours=today_hours,
        total_outage_tomorrow_hours=tomorrow_hours,
        slots_today_formatted=today_fmt,
        slots_tomorrow_formatted=tomorrow_fmt,
        half_hours_today_48=today_48,
        half_hours_tomorrow_48=tomorrow_48,
        next_planned_outage=next_outage,
        next_connectivity=next_connectivity,
        next_probable_outage=next_probable,
        minutes_to_outage=minutes_to_outage,
        minutes_to_connectivity=minutes_to_connectivity,
        schedule_updated_on=updated_on,
        today_date=resolved_today_date,
        tomorrow_date=resolved_tomorrow_date,
        current_planned_event=current_planned,
        current_probable_event=current_probable,
        planned_events=planned_events,
        probable_events_sample=probable_events,
    )
