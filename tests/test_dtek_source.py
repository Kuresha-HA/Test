"""Unit tests for DTEK hourly-slot conversion and multi-line consensus."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
from pathlib import Path

from dtek_client import StubDtekClient

PACKAGE_DIR = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "dtek_kyiv_monitor"
)
_PACKAGE_NAME = "_dtek_kyiv_monitor_test_package"

# Load the pure helper modules without importing Home Assistant.
_test_package = types.ModuleType(_PACKAGE_NAME)
_test_package.__path__ = [str(PACKAGE_DIR)]
sys.modules[_PACKAGE_NAME] = _test_package


def _load_module(module_name: str):
    module_path = PACKAGE_DIR / f"{module_name}.py"
    spec = importlib.util.spec_from_file_location(
        f"{_PACKAGE_NAME}.{module_name}",
        module_path,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_load_module("const")
_load_module("i18n")
_load_module("models")
schedule = _load_module("schedule")
dtek_source = _load_module("dtek_source")

build_published_house_payload = dtek_source.build_published_house_payload
combine_dtek_slot_maps = dtek_source.combine_dtek_slot_maps
consensus_slot_map = dtek_source.consensus_slot_map
dtek_slots_to_schedule_slots = dtek_source.dtek_slots_to_schedule_slots
dtek_half_hour_day_status = dtek_source.dtek_half_hour_day_status
dtek_half_hour_states_to_schedule_slots = dtek_source.dtek_half_hour_states_to_schedule_slots
is_valid_schedule_timestamp = dtek_source.is_valid_schedule_timestamp
merge_schedule_payloads = dtek_source.merge_schedule_payloads
normalize_dtek_slot_map = dtek_source.normalize_dtek_slot_map
schedule_update_timestamp = dtek_source.schedule_update_timestamp
classify_schedule_update = dtek_source.classify_schedule_update


def _slots(default: str = "yes") -> dict[str, str]:
    """DTEK returns 24 hourly cells, not 48 half-hour cells."""
    return {str(index): default for index in range(1, 25)}


def test_normalize_requires_all_24_hourly_cells() -> None:
    raw = _slots()
    assert normalize_dtek_slot_map(raw) == raw
    del raw["24"]
    assert normalize_dtek_slot_map(raw) is None


def test_normalize_rejects_unknown_status_values() -> None:
    raw = _slots()
    raw["7"] = "unexpected"
    assert normalize_dtek_slot_map(raw) is None


def test_all_seven_dtek_statuses_map_to_correct_minute_ranges() -> None:
    raw = _slots()
    raw.update(
        {
            "1": "no",
            "2": "first",
            "3": "second",
            "4": "maybe",
            "5": "mfirst",
            "6": "msecond",
            "7": "yes",
        }
    )
    normalized = normalize_dtek_slot_map(raw)
    assert normalized is not None

    converted = dtek_slots_to_schedule_slots(normalized)
    assert converted[:7] == [
        {"start": 0, "end": 60, "type": "Definite"},
        {"start": 60, "end": 90, "type": "Definite"},
        {"start": 150, "end": 180, "type": "Definite"},
        {"start": 180, "end": 240, "type": "Possible"},
        {"start": 240, "end": 270, "type": "Possible"},
        {"start": 330, "end": 360, "type": "Possible"},
        {"start": 360, "end": 420, "type": "NotPlanned"},
    ]
    assert len(converted) == 24
    assert converted[-1] == {
        "start": 1380,
        "end": 1440,
        "type": "NotPlanned",
    }


def test_consensus_accepts_identical_complete_24_cell_lines() -> None:
    first = _slots()
    second = _slots()
    schedule, reason = consensus_slot_map([first, second])
    assert schedule == first
    assert reason is None


def test_consensus_rejects_missing_or_incomplete_line() -> None:
    first = _slots()
    incomplete = _slots()
    del incomplete["17"]

    assert consensus_slot_map([first, None]) == (
        None,
        "missing_or_incomplete_line_schedule",
    )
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



def test_dtek_client_stub_fact_and_preset_use_24_cell_schedule_contract() -> None:
    async def run() -> None:
        async with StubDtekClient("kem") as client:
            response = await client.get_home_num("м. Українка", "вул. Юності")

        house = response.find_house("1")
        assert house is not None and house.primary_group
        assert response.fact is not None
        assert response.preset is not None

        fact_slots = response.fact.get_group_today(house.primary_group)
        fact_normalized, fact_error = consensus_slot_map([fact_slots])
        assert fact_error is None
        assert fact_normalized is not None
        assert len(dtek_slots_to_schedule_slots(fact_normalized)) == 24

        weekday = response.fact.today_date.isoweekday()
        preset_group = response.preset.groups[house.primary_group]
        preset_day = preset_group.get_day(weekday)
        assert preset_day is not None
        preset_normalized, preset_error = consensus_slot_map([preset_day.slots])
        assert preset_error is None
        assert preset_normalized is not None
        assert len(dtek_slots_to_schedule_slots(preset_normalized)) == 24

    asyncio.run(run())



def test_day_summary_merges_adjacent_definite_outages_into_continuous_ranges() -> None:
    slots = [
        (90, 120), (120, 180), (180, 240), (240, 300), (300, 330),
        (630, 660), (660, 720), (720, 780), (780, 840), (840, 900),
        (900, 960), (960, 1020),
        (1230, 1260), (1260, 1320), (1320, 1380), (1380, 1440),
    ]
    day_data = {
        "date": "2026-12-12",
        "slots": [
            {"start": start, "end": end, "type": "Definite"}
            for start, end in slots
        ],
    }

    text, formatted, total_hours, half_hours = schedule._build_day_summary(
        day_data,
        "schedule_applies",
        "ru",
    )

    expected = [
        "01:30–05:30",
        "10:30–17:00",
        "20:30–00:00",
    ]
    assert formatted == expected
    assert text == ", ".join(expected)
    assert total_hours == 14.0
    assert len(half_hours) == 48


def test_day_summary_does_not_merge_across_power_or_possible_outage_gaps() -> None:
    day_data = {
        "date": "2026-12-12",
        "slots": [
            {"start": 600, "end": 630, "type": "Definite"},
            {"start": 630, "end": 660, "type": "Possible"},
            {"start": 660, "end": 690, "type": "Definite"},
            {"start": 720, "end": 750, "type": "Definite"},
        ],
    }

    _, formatted, total_hours, _ = schedule._build_day_summary(
        day_data,
        "schedule_applies",
        "ru",
    )

    assert formatted == ["10:00–10:30", "11:00–11:30", "12:00–12:30"]
    assert total_hours == 1.5


def test_day_summary_merges_only_exactly_adjacent_slots_of_same_type() -> None:
    day_data = {
        "date": "2026-12-12",
        "slots": [
            {"start": 60, "end": 90, "type": "Definite"},
            {"start": 90, "end": 120, "type": "Definite"},
            {"start": 120, "end": 150, "type": "Possible"},
            {"start": 150, "end": 180, "type": "Definite"},
        ],
    }

    _, formatted, _, _ = schedule._build_day_summary(
        day_data,
        "schedule_applies",
        "ru",
    )

    assert formatted == ["01:00–02:00", "02:30–03:00"]



def test_house_response_is_combined_with_page_schedule_without_losing_address_data() -> None:
    address_payload = {
        "result": True,
        "data": {
            "16": {
                "sub_type": "",
                "sub_type_reason": ["GPV1.1"],
                "type": "0",
            }
        },
        "showCurSchedule": True,
        "showTableSchedule": True,
        "showTableFact": True,
        "showTablePlan": False,
        "showUserGroup": False,
        "updateTimestamp": "12.12.2026 15:31",
    }
    page_schedule = {
        "fact": {
            "today": 1792184400,
            "update": "12.12.2026 15:31",
            "data": {
                "1792184400": {
                    "GPV1.1": {str(hour): ("no" if hour in (1, 2) else "yes") for hour in range(1, 25)}
                }
            },
        },
        "preset": {
            "updateFact": "12.12.2026 15:31",
            "data": {"GPV1.1": {"6": _slots()}},
        },
    }

    combined, ambiguities = build_published_house_payload(address_payload, page_schedule)

    assert combined["data"] == address_payload["data"]
    assert combined["showCurSchedule"] is True
    assert combined["fact"] == page_schedule["fact"]
    # DTEK says the weekly plan table is not published. Do not expose it
    # merely because it was embedded in page JavaScript.
    assert "preset" not in combined
    assert ambiguities == {"preset_publication": "weekly_schedule_unpublished"}

    from dtek_client.models import HomeNumResponse

    response = HomeNumResponse.model_validate(combined)
    house = response.find_house("16")
    assert house is not None
    assert house.group_ids == ["GPV1.1"]
    assert response.fact is not None
    assert response.fact.get_group_for_date(response.fact.today_date, "GPV1.1") is not None
    assert response.preset is None


def test_unpublished_dtek_schedule_is_not_presented_as_current() -> None:
    address_payload = {
        "result": True,
        "data": {"16": {"sub_type_reason": ["GPV1.1"]}},
        "showCurSchedule": False,
        "showTableSchedule": False,
        "showTableFact": True,
        "showTablePlan": True,
    }
    page_schedule = {
        "fact": {"update": "12.12.2026 15:31", "data": {"day": {}}},
        "preset": {"updateFact": "12.12.2026 15:31", "data": {"GPV1.1": {}}},
    }

    combined, ambiguities = build_published_house_payload(address_payload, page_schedule)

    assert combined["data"] == address_payload["data"]
    assert "fact" not in combined
    assert "preset" not in combined
    assert ambiguities == {"publication": "schedule_unpublished"}


def test_unknown_publication_flags_fail_closed() -> None:
    address_payload = {
        "result": True,
        "data": {"16": {"sub_type_reason": ["GPV1.1"]}},
    }
    combined, ambiguities = build_published_house_payload(
        address_payload,
        {"fact": {"data": {}}, "preset": {"data": {}}},
    )
    assert "fact" not in combined
    assert "preset" not in combined
    assert ambiguities == {"publication": "schedule_publication_unverified"}


def test_schedule_delta_replaces_only_the_blocks_returned_by_dtek() -> None:
    original = {
        "fact": {"update": "12.12.2026 15:31", "data": {"old": {}}},
        "preset": {"updateFact": "12.12.2026 15:31", "data": {"weekly": {}}},
    }
    delta = {"fact": {"update": "12.12.2026 18:03", "data": {"new": {}}}}
    merged = merge_schedule_payloads(original, delta)

    assert merged["fact"] == delta["fact"]
    assert merged["preset"] == original["preset"]
    assert schedule_update_timestamp(merged) == "12.12.2026 18:03"


def test_fact_update_timestamp_has_priority_over_preset_update_fact() -> None:
    assert schedule_update_timestamp(
        {
            "fact": {"update": "12.12.2026 18:03"},
            "preset": {"updateFact": "12.12.2026 15:31"},
        }
    ) == "12.12.2026 18:03"



def test_multiple_assigned_feeder_maps_are_unioned_not_rejected_for_differences() -> None:
    first = _slots()
    second = _slots()
    first["1"] = "no"
    second["2"] = "first"

    states, reason = combine_dtek_slot_maps([first, second])

    assert reason is None
    assert states is not None
    assert len(states) == 48
    assert states[:4] == ["off", "off", "off", "on"]
    converted = dtek_half_hour_states_to_schedule_slots(states)
    assert converted[:1] == [
        {"start": 0, "end": 90, "type": "Definite"},
    ]


def test_address_feeder_union_prioritizes_definite_then_possible_then_on() -> None:
    definite = _slots()
    possible = _slots()
    definite["1"] = "first"
    possible["1"] = "msecond"
    definite["2"] = "yes"
    possible["2"] = "mfirst"
    definite["3"] = "yes"
    possible["3"] = "yes"

    states, reason = combine_dtek_slot_maps([definite, possible])

    assert reason is None
    assert states is not None
    assert states[:6] == ["off", "possible", "possible", "on", "on", "on"]
    assert dtek_half_hour_day_status(states) == "ScheduleApplies"
    assert dtek_half_hour_states_to_schedule_slots(states)[:2] == [
        {"start": 0, "end": 30, "type": "Definite"},
        {"start": 30, "end": 90, "type": "Possible"},
    ]



def test_official_kem_mobile_schedule_screenshot_maps_to_the_visible_outage_ranges() -> None:
    """Golden case transcribed from the DTEK Kyiv page shown by the user."""
    dtek = _slots()
    dtek.update(
        {
            "1": "no",
            "2": "no",
            "9": "second",
            "10": "no",
            "11": "no",
            "12": "no",
            "13": "no",
            "14": "first",
            "18": "second",
            "19": "no",
            "20": "no",
            "21": "no",
            "22": "no",
            "23": "no",
            "24": "no",
        }
    )

    states, reason = combine_dtek_slot_maps([dtek])
    assert reason is None
    assert states is not None
    assert dtek_half_hour_day_status(states) == "ScheduleApplies"

    assert dtek_half_hour_states_to_schedule_slots(states) == [
        {"start": 0, "end": 120, "type": "Definite"},
        {"start": 510, "end": 810, "type": "Definite"},
        {"start": 1050, "end": 1440, "type": "Definite"},
    ]



def test_schedule_freshness_requires_a_valid_dtek_source_timestamp() -> None:
    assert is_valid_schedule_timestamp("12.12.2026 15:31")
    assert is_valid_schedule_timestamp("15:31 12.12.2026")
    assert is_valid_schedule_timestamp("2026-12-12T15:31:00+02:00")
    assert not is_valid_schedule_timestamp(None)
    assert not is_valid_schedule_timestamp("")
    assert not is_valid_schedule_timestamp("yesterday")



def test_schedule_update_result_classification() -> None:
    assert classify_schedule_update(None, "12.12.2026 15:31", False) == "initialized"
    assert classify_schedule_update("12.12.2026 15:31", "12.12.2026 15:31", False) == "no_change"
    assert classify_schedule_update("12.12.2026 15:31", "12.12.2026 18:03", False) == "updated"
    assert classify_schedule_update("12.12.2026 15:31", "12.12.2026 15:31", True) == "updated"
    assert classify_schedule_update("12.12.2026 15:31", None, False) == "unknown"
