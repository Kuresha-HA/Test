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


def test_known_waf_interstitials_are_detected() -> None:
    assert transport._is_challenge("<script>_Incapsula_Resource</script>")
    assert transport._is_challenge("Request unsuccessful. Incapsula incident ID")
    assert not transport._is_challenge('{"result": true, "streets": []}')


def test_transport_errors_remain_compatible_with_dtek_client_errors() -> None:
    assert issubclass(transport.DtekTransportError, DtekClientError)
