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
dtek_source = _load_module("dtek_source")

consensus_slot_map = dtek_source.consensus_slot_map
dtek_slots_to_schedule_slots = dtek_source.dtek_slots_to_schedule_slots
normalize_dtek_slot_map = dtek_source.normalize_dtek_slot_map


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
