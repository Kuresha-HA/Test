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



def test_page_schedule_parser_reads_fact_and_preset_objects() -> None:
    html = r"""
    <script>
      DisconSchedule.fact = {
        "today": 1792184400,
        "update": "12.12.2026 15:31",
        "data": {
          "1792184400": {
            "GPV1.1": {"1": "no", "2": "first", "3": "yes"}
          }
        },
        "note": "a closing brace } and escaped quote \" remain inside this string"
      };
      DisconSchedule.preset = {
        "updateFact": "12.12.2026 15:31",
        "data": {"GPV1.1": {"6": {"1": "no", "2": "yes"}}}
      };
    </script>
    """
    parsed = transport._parse_schedule_from_html(html)
    assert parsed is not None
    assert set(parsed) == {"fact", "preset"}
    assert parsed["fact"]["update"] == "12.12.2026 15:31"
    assert parsed["fact"]["data"]["1792184400"]["GPV1.1"]["2"] == "first"
    assert parsed["preset"]["data"]["GPV1.1"]["6"]["1"] == "no"


def test_exact_house_form_contains_house_num_not_only_street() -> None:
    form = transport.DtekKyivClient._build_home_form(
        "",
        "просп. Григоренка Петра",
        "16",
        "",
    )
    assert form == {
        "method": "getHomeNum",
        "data[0][name]": "city",
        "data[0][value]": "",
        "data[1][name]": "street",
        "data[1][value]": "просп. Григоренка Петра",
        "data[2][name]": "house_num",
        "data[2][value]": "16",
        "data[3][name]": "updateFact",
        "data[3][value]": "",
    }


def test_schedule_parser_requires_both_embedded_blocks_when_present() -> None:
    html = """
    <script>
      DisconSchedule.fact = {"update": "12.12.2026 15:31", "data": {}};
    </script>
    """
    parsed = transport._parse_schedule_from_html(html)
    assert parsed == {
        "fact": {"update": "12.12.2026 15:31", "data": {}}
    }


def test_check_update_merges_only_returned_schedule_blocks() -> None:
    import asyncio

    async def run() -> None:
        client = transport.DtekKyivClient()
        calls = []

        async def fake_post(form, *, require_result=True):
            calls.append((form, require_result))
            return {
                "result": True,
                "fact": {"update": "12.12.2026 18:03", "data": {"new": {}}},
            }

        client._post = fake_post
        delta = await client.check_update("12.12.2026 15:31")

        assert calls == [
            (
                {"method": "checkDisconUpdate", "update": "12.12.2026 15:31"},
                False,
            )
        ]
        assert delta == {
            "fact": {"update": "12.12.2026 18:03", "data": {"new": {}}}
        }
        assert client.get_schedule_data() == delta
        assert client.consume_schedule_update() == delta
        assert client.consume_schedule_update() is None

    asyncio.run(run())



def test_check_update_propagates_publication_flags_without_caching_them_as_schedule() -> None:
    import asyncio

    async def run() -> None:
        client = transport.DtekKyivClient()

        async def fake_post(form, *, require_result=True):
            return {
                "result": True,
                "fact": {"update": "12.12.2026 18:03", "data": {}},
                "showTableFact": False,
            }

        client._post = fake_post
        delta = await client.check_update("12.12.2026 15:31")

        assert delta is not None
        assert delta["showTableFact"] is False
        assert client.get_schedule_data() == {
            "fact": {"update": "12.12.2026 18:03", "data": {}}
        }

    asyncio.run(run())



def test_check_update_returns_none_when_dtek_reports_no_change() -> None:
    import asyncio

    async def run() -> None:
        client = transport.DtekKyivClient()
        calls = []

        async def fake_post(form, *, require_result=True):
            calls.append((form, require_result))
            return {"result": False}

        client._post = fake_post
        delta = await client.check_update("12.12.2026 15:31")

        assert delta is None
        assert calls == [
            (
                {"method": "checkDisconUpdate", "update": "12.12.2026 15:31"},
                False,
            )
        ]
        assert client.get_schedule_data() is None
        assert client.consume_schedule_update() is None

    asyncio.run(run())
