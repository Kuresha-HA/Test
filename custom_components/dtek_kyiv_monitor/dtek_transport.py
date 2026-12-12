"""Browser-compatible asynchronous transport for the public DTEK Kyiv API.

The DTEK site serves its AJAX endpoint behind a browser/WAF session.  This
module keeps the transport isolated from Home Assistant entities and uses the
same public website endpoints as the supported DTEK client.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any
from urllib.parse import unquote

from curl_cffi.requests import AsyncSession
from dtek_client import DtekClientError
from dtek_client.const import FORCE_UPDATE_FACT
from dtek_client.models import HomeNumResponse, StreetSuggestion

_LOGGER = logging.getLogger(__name__)

_BASE_URL = "https://www.dtek-kem.com.ua"
_PAGE_URL = f"{_BASE_URL}/ua/shutdowns"
_AJAX_URL = f"{_BASE_URL}/ua/ajax"
_TIMEOUT = 20
_WAF_MARKERS = (
    "_Incapsula_Resource",
    "Request unsuccessful",
    "Incapsula incident ID",
    "Pardon our interruption",
    "DDoS-Guard",
)
_CSRF_META = re.compile(
    r"<meta\\b[^>]*(?:name=['\\"]csrf-token['\\"]|csrf-token)[^>]*>",
    re.IGNORECASE,
)
_CSRF_CONTENT = re.compile(r"content=['\\"]([^'\\"]+)['\\"]", re.IGNORECASE)
_CSRF_INPUT = re.compile(
    r"<input\\b(?=[^>]*name=['\\"]_token['\\"])(?=[^>]*value=['\\"]([^'\\"]+)['\\"])[^>]*>",
    re.IGNORECASE,
)
_CSRF_JS = re.compile(
    r"(?:csrfToken|csrf_token|_token)\\s*[:=]\\s*['\\"]([^'\\"]+)['\\"]",
    re.IGNORECASE,
)


class DtekTransportError(DtekClientError):
    """DTEK website transport, WAF, or response error."""


def _csrf_from_html(html: str) -> str | None:
    """Extract a CSRF token from common Yii2 page markup."""
    for match in _CSRF_META.finditer(html):
        content = _CSRF_CONTENT.search(match.group(0))
        if content:
            return content.group(1)
    for pattern in (_CSRF_INPUT, _CSRF_JS):
        match = pattern.search(html)
        if match:
            return match.group(1)
    return None


def _is_challenge(text: str) -> bool:
    lowered = text.casefold()
    return any(marker.casefold() in lowered for marker in _WAF_MARKERS)


class DtekKyivClient:
    """Small DTEK API client with Chrome TLS fingerprint and persistent cookies."""

    def __init__(self) -> None:
        self._session: AsyncSession | None = None
        self._csrf: str | None = None
        self._streets: list[StreetSuggestion] | None = None
        self._home_cache: dict[str, HomeNumResponse] = {}

    async def _get_session(self) -> AsyncSession:
        if self._session is None:
            self._session = AsyncSession(
                impersonate="chrome",
                headers={
                    "Accept-Language": "uk-UA,uk;q=0.9,en-US;q=0.8,en;q=0.7",
                },
            )
        return self._session

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None
        self._csrf = None

    async def _refresh_page_session(self) -> None:
        """Load the public shutdowns page and refresh browser cookies/CSRF."""
        session = await self._get_session()
        last_text = ""
        for attempt, delay in enumerate((0, 2, 6), start=1):
            if delay:
                await asyncio.sleep(delay)
            try:
                response = await session.get(
                    _PAGE_URL,
                    headers={"Accept": "text/html,application/xhtml+xml"},
                    timeout=_TIMEOUT,
                    allow_redirects=True,
                )
            except Exception as err:
                raise DtekTransportError(
                    f"Could not load DTEK session page: {type(err).__name__}: {err}"
                ) from err
            last_text = response.text
            if response.status_code == 200 and not _is_challenge(last_text):
                token = _csrf_from_html(last_text)
                if token:
                    self._csrf = token
                    return
                # Some Yii2 builds expose the token only through the cookie.
                for cookie in session.cookies.jar:
                    name = getattr(cookie, "name", getattr(cookie, "key", ""))
                    value = getattr(cookie, "value", "")
                    if str(name).startswith("_csrf"):
                        match = re.search(r'i:1;s:\\d+:"([^"]+)"', unquote(str(value)))
                        if match:
                            self._csrf = match.group(1)
                            return
                raise DtekTransportError(
                    "DTEK session page loaded but no Yii2 CSRF token was found"
                )
            _LOGGER.debug(
                "DTEK session page challenge/status=%s attempt=%s/3",
                response.status_code,
                attempt,
            )
        raise DtekTransportError(
            "DTEK browser session is still blocked by anti-bot protection "
            f"after 3 attempts (HTTP response body length: {len(last_text)})"
        )

    async def _post(self, form: dict[str, str], *, retry_auth: bool = True) -> dict[str, Any]:
        session = await self._get_session()
        if not self._csrf:
            await self._refresh_page_session()

        headers = {
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "X-Requested-With": "XMLHttpRequest",
            "Origin": _BASE_URL,
            "Referer": _PAGE_URL,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "X-CSRF-Token": self._csrf or "",
            "Sec-Fetch-Site": "same-origin",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Dest": "empty",
        }
        try:
            response = await session.post(
                _AJAX_URL,
                data=form,
                headers=headers,
                timeout=_TIMEOUT,
            )
        except Exception as err:
            raise DtekTransportError(
                f"DTEK AJAX network error: {type(err).__name__}: {err}"
            ) from err

        body = response.text
        if _is_challenge(body):
            _LOGGER.warning(
                "DTEK AJAX returned an anti-bot challenge (HTTP %s); refreshing browser session",
                response.status_code,
            )
            self._csrf = None
            if retry_auth:
                await self._refresh_page_session()
                return await self._post(form, retry_auth=False)
            raise DtekTransportError(
                "DTEK AJAX endpoint continues to return an anti-bot challenge"
            )

        if response.status_code == 400 and retry_auth:
            self._csrf = None
            await self._refresh_page_session()
            return await self._post(form, retry_auth=False)
        if response.status_code == 429:
            raise DtekTransportError(
                "DTEK rate-limited the request (HTTP 429); wait before retrying"
            )
        if response.status_code >= 400:
            raise DtekTransportError(
                f"DTEK AJAX returned HTTP {response.status_code}"
            )
        try:
            payload = response.json()
        except (ValueError, json.JSONDecodeError) as err:
            raise DtekTransportError(
                f"DTEK AJAX returned non-JSON content (HTTP {response.status_code}, {len(body)} bytes)"
            ) from err
        if not isinstance(payload, dict) or payload.get("result") is False:
            raise DtekTransportError("DTEK AJAX returned an invalid or unsuccessful payload")
        return payload

    async def get_streets(self) -> list[StreetSuggestion]:
        if self._streets is None:
            payload = await self._post({"method": "getStreets"})
            raw = payload.get("streets", payload.get("data", {}))
            if isinstance(raw, list):
                names = raw
            elif isinstance(raw, dict):
                names = [
                    street
                    for values in raw.values()
                    if isinstance(values, list)
                    for street in values
                ]
            else:
                raise DtekTransportError("DTEK returned an unsupported street directory format")
            self._streets = [
                StreetSuggestion(name=name)
                for name in sorted({str(item).strip() for item in names if str(item).strip()}, key=str.casefold)
            ]
        return self._streets

    async def get_home_num(self, city: str, street: str) -> HomeNumResponse:
        cache_key = f"{city}\\0{street}"
        if cache_key not in self._home_cache:
            fields = [("city", city), ("street", street), ("updateFact", FORCE_UPDATE_FACT)]
            form: dict[str, str] = {"method": "getHomeNum"}
            for index, (name, value) in enumerate(fields):
                form[f"data[{index}][name]"] = name
                form[f"data[{index}][value]"] = value
            payload = await self._post(form)
            try:
                self._home_cache[cache_key] = HomeNumResponse.model_validate(payload)
            except Exception as err:
                raise DtekTransportError(
                    f"DTEK returned an invalid house/schedule payload: {err}"
                ) from err
        return self._home_cache[cache_key]
