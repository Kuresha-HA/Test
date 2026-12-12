"""Offline tests for the browser-compatible DTEK transport helpers."""

import importlib.util
from pathlib import Path

from dtek_client import DtekClientError

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "custom_components" / "dtek_kyiv_monitor" / "dtek_transport.py"
SPEC = importlib.util.spec_from_file_location("dtek_transport_under_test", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
transport = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(transport)


def test_csrf_token_is_extracted_from_yii_meta_tag() -> None:
    html = '<html><head><meta name="csrf-token" content="token-123"></head></html>'
    assert transport._csrf_from_html(html) == "token-123"


def test_csrf_token_is_extracted_from_yii_hidden_input() -> None:
    html = '<form><input type="hidden" name="_token" value="token-456"></form>'
    assert transport._csrf_from_html(html) == "token-456"


def test_csrf_token_is_extracted_from_javascript_assignment() -> None:
    html = "<script>var csrfToken = 'token-789';</script>"
    assert transport._csrf_from_html(html) == "token-789"


def test_real_dtek_page_with_incapsula_script_is_not_misclassified() -> None:
    html = (
        '<html><head><meta name="csrf-token" content="token-123"></head>'
        '<script src="/_Incapsula_Resource"></script>'
        '<div id="DisconSchedule"></div></html>'
    )
    assert transport._looks_like_real_page(html)
    assert not transport._is_protection_page(html)


def test_real_dtek_page_with_schedule_marker_is_not_misclassified() -> None:
    html = (
        "<html><script src='/_Incapsula_Resource'></script>"
        "<div id='DisconSchedule'>schedule</div></html>"
    )
    assert transport._looks_like_real_page(html)
    assert not transport._is_protection_page(html)


def test_incapsula_interstitial_without_real_page_markers_is_detected() -> None:
    html = "<html><script>_Incapsula_Resource</script><body>checking</body></html>"
    assert not transport._looks_like_real_page(html)
    assert transport._is_protection_page(html)


def test_hard_incident_page_is_detected() -> None:
    html = "Request unsuccessful. Incapsula incident ID: abc123"
    assert transport._is_protection_page(html)


def test_non_html_ajax_payload_is_not_misclassified() -> None:
    assert not transport._is_protection_page('{"result": true, "streets": []}')


def test_chrome_targets_match_supported_curl_profiles() -> None:
    assert transport._candidate_browser_targets()
    assert all(
        target.startswith("chrome")
        for target in transport._candidate_browser_targets()
    )


def test_transport_errors_remain_compatible_with_dtek_client_errors() -> None:
    assert issubclass(transport.DtekTransportError, DtekClientError)
