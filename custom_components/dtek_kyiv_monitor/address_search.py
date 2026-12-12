"""Pure helpers for searching DTEK address directory values."""

from __future__ import annotations


def normalize_search_text(value: str) -> str:
    """Normalize text while preserving meaningful address punctuation."""
    return " ".join(value.casefold().replace("ё", "е").split())


def filter_substring_matches(values: list[str], query: str) -> list[str]:
    """Return every value containing the query, including matches in the middle."""
    normalized_query = normalize_search_text(query)
    if not normalized_query:
        return []
    return sorted(
        {value for value in values if normalized_query in normalize_search_text(value)},
        key=str.casefold,
    )
