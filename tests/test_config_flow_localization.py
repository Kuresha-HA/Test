"""Regression tests for localized searchable DTEK address selectors."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / "dtek_kyiv_monitor"
TRANSLATION_FILES = {
    "en": INTEGRATION / "strings.json",
    "ru": INTEGRATION / "translations" / "ru.json",
    "uk": INTEGRATION / "translations" / "uk.json",
}


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_all_languages_translate_the_actual_config_flow_fields() -> None:
    for language, path in TRANSLATION_FILES.items():
        translations = _load(path)
        steps = translations["config"]["step"]
        assert steps["user"]["data"]["street"], language
        assert steps["house"]["data"]["house"], language
        assert "street_query" not in steps["user"]["data"], language
        assert "house_query" not in steps["house"]["data"], language
        assert translations["config"]["error"]["cannot_connect"], language
        assert translations["config"]["abort"]["already_configured"], language


def test_config_flow_uses_searchable_directory_combos_for_both_steps() -> None:
    source = (INTEGRATION / "config_flow.py").read_text(encoding="utf-8")
    assert "await self._client().get_streets()" in source
    assert 'await self._client().get_home_num("", self._street)' in source
    assert "SelectSelectorMode.DROPDOWN" in source
    assert "custom_value=True" in source
    assert "self._combo_select(streets)" in source
    assert "self._combo_select(self._house_candidates)" in source
    assert 'street = str(user_input["street"]).strip()' in source
    assert 'house_number = str(user_input["house"]).strip()' in source
