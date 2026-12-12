"""Tests for DTEK street and house substring search."""

import importlib.util
from pathlib import Path

MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "dtek_kyiv_monitor"
    / "address_search.py"
)
SPEC = importlib.util.spec_from_file_location("dtek_address_search", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

filter_substring_matches = MODULE.filter_substring_matches
normalize_search_text = MODULE.normalize_search_text


def test_street_search_matches_middle_of_cyrillic_word() -> None:
    streets = [
        "просп. Петра Григоренка",
        "вул. Григорія Сковороди",
        "вул. Хрещатик",
    ]
    assert filter_substring_matches(streets, "Григор") == [
        "вул. Григорія Сковороди",
        "просп. Петра Григоренка",
    ]


def test_search_is_case_insensitive_and_ignores_extra_spaces() -> None:
    streets = ["просп. Петра Григоренка", "вул. Хрещатик"]
    assert filter_substring_matches(streets, "  ГРИГОР  ") == [
        "просп. Петра Григоренка"
    ]


def test_house_search_returns_all_substring_matches_and_preserves_notation() -> None:
    houses = ["1", "11", "16", "9/16", "16А", "2", "1/2"]
    assert filter_substring_matches(houses, "1") == [
        "1",
        "1/2",
        "11",
        "16",
        "16А",
        "9/16",
    ]


def test_house_search_can_match_middle_of_compound_number() -> None:
    houses = ["9/16", "16", "116", "6"]
    assert filter_substring_matches(houses, "16") == [
        "116",
        "16",
        "9/16",
    ]


def test_empty_search_returns_no_matches() -> None:
    assert filter_substring_matches(["Хрещатик"], "") == []
