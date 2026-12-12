"""Unit tests for DTEK slot conversion and multi-line consensus."""

from __future__ import annotations

from custom_components.dtek_kyiv_monitor.dtek_source import (
    consensus_slot_map,
    dtek_slots_to_schedule_slots,
    normalize_dtek_slot_map,
)


def _slots(default: str = "yes") -> dict[str, str]:
    return {str(index): default for index in range(1, 49)}


def test_normalize_requires_all_48_slots() -> None:
    raw = _slots()
    assert normalize_dtek_slot_map(raw) == raw
    del raw["48"]
    assert normalize_dtek_slot_map(raw) is None


def test_slot_status_conversion() -> None:
    raw = _slots()
    raw.update({"1": "no", "2": "first", "3": "second", "4": "maybe", "5": "mfirst", "6": "msecond"})
    normalized = normalize_dtek_slot_map(raw)
    assert normalized is not None

    converted = dtek_slots_to_schedule_slots(normalized)
    assert [slot["type"] for slot in converted[:6]] == [
        "Definite",
        "Definite",
        "Definite",
        "Possible",
        "Possible",
        "Possible",
    ]
    assert converted[6]["type"] == "NotPlanned"
    assert len(converted) == 48


def test_consensus_accepts_identical_complete_lines() -> None:
    first = _slots()
    second = _slots()
    schedule, reason = consensus_slot_map([first, second])
    assert schedule == first
    assert reason is None


def test_consensus_rejects_missing_or_incomplete_line() -> None:
    first = _slots()
    incomplete = _slots()
    del incomplete["17"]

    assert consensus_slot_map([first, None]) == (None, "missing_or_incomplete_line_schedule")
    assert consensus_slot_map([first, incomplete]) == (
        None,
        "missing_or_incomplete_line_schedule",
    )


def test_consensus_rejects_conflicting_lines() -> None:
    first = _slots()
    second = _slots()
    second["24"] = "no"

    assert consensus_slot_map([first, second]) == (
        None,
        "conflicting_line_schedules",
    )


def test_consensus_rejects_empty_assignments() -> None:
    assert consensus_slot_map([]) == (None, "no_line_assignments")
