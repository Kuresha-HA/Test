"""Regression tests that keep internal DTEK feeder IDs out of user-facing mode."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / "dtek_kyiv_monitor"


def test_address_mode_sensor_does_not_display_internal_line_ids_as_a_queue() -> None:
    source = (INTEGRATION / "sensor.py").read_text(encoding="utf-8")
    group_block = source.split('key="group",', 1)[1].split("    ),", 1)[0]

    assert 'entity_category=EntityCategory.DIAGNOSTIC' in group_block
    assert 'tr(c.lang, "address_schedule_source")' in group_block
    assert '", ".join(c.house_group_ids)' not in group_block


def test_address_mode_label_is_localized_in_all_supported_languages() -> None:
    expected = {
        "strings.json": "Schedule source",
        "translations/en.json": "Schedule source",
        "translations/ru.json": "Источник графика",
        "translations/uk.json": "Джерело графіка",
    }
    for relative_path, expected_name in expected.items():
        translations = json.loads(
            (INTEGRATION / relative_path).read_text(encoding="utf-8")
        )
        assert translations["entity"]["sensor"]["group"]["name"] == expected_name


def test_internal_feeder_mapping_remains_available_for_diagnostics() -> None:
    source = (INTEGRATION / "sensor.py").read_text(encoding="utf-8")
    group_attrs = source.split("def _group_attrs(", 1)[1].split("\ndef _schedule_today_attrs", 1)[0]

    # Keep the resolved DTEK feeder ID for troubleshooting/API diagnostics,
    # but do not render it as the integration's visible schedule group.
    assert '"dtek_line_ids": list(coordinator.house_group_ids)' in group_attrs
    assert 'entity_category=EntityCategory.DIAGNOSTIC' in source
