"""Browser-compatible asynchronous transport for the public DTEK Kyiv API.

The DTEK site serves its AJAX endpoint behind a browser/WAF session.  This
module keeps the transport isolated from Home Assistant entities and uses the
same public website endpoints as the supported DTEK client.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
from typing import Any
from urllib.parse import unquote

from curl_cffi.requests import AsyncSession

try:
    from curl_cffi import BrowserType
except ImportError:  # pragma: no cover - compatibility with older curl_cffi layouts
    try:
        from curl_cffi.requests import BrowserType
    except ImportError:  # pragma: no cover
        BrowserType = None
from dtek_client import DtekClientError
from dtek_client.const import FORCE_UPDATE_FACT
from dtek_client.models import HomeNumResponse, StreetSuggestion

_LOGGER = logging.getLogger(__name__)

_BASE_URL = "https://www.dtek-kem.com.ua"
_PAGE_URL = f"{_BASE_URL}/ua/shutdowns"
_AJAX_URL = f"{_BASE_URL}/ua/ajax"
_TIMEOUT = 20
_PREFERRED_TARGETS = ("chrome136", "chrome131", "chrome124", "chrome120")
_IMPERSONATE_FALLBACK = "chrome120"
_PAGE_RETRY_DELAYS = (0.0, 2.0, 8.0)
_RETRY_JITTER = 0.5
_CSRF_META = re.compile(
    r"<meta\b[^>]*(?:name=['\"]csrf-token['\"]|csrf-token)[^>]*>",
    re.IGNORECASE,
)
_CSRF_CONTENT = re.compile(r"content=['\"]([^'\"]+)['\"]", re.IGNORECASE)
_CSRF_INPUT = re.compile(
    r"<input\b(?=[^>]*name=['\"]_token['\"])(?=[^>]*value=['\"]([^'\"]+)['\"])[^>]*>",
    re.IGNORECASE,
)
_CSRF_JS = re.compile(
    r"(?:csrfToken|csrf_token|_token)\s*[:=]\s*['\"]([^'\"]+)['\"]",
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


def _looks_like_real_page(html: str) -> bool:
    """A real DTEK page may itself contain Incapsula scripts."""
    return "DisconSchedule" in html or _csrf_from_html(html) is not None


def _is_protection_page(html: str) -> bool:
    """Detect a WAF interstitial without misclassifying the real DTEK page."""
    # DTEK Monitor checks for real-page markers before generic WAF strings.
    if _looks_like_real_page(html):
        return False
    lowered = html.casefold()
    compact = lowered.replace(" ", "")
    if "incapsula" in lowered or "_incapsula_resource" in lowered:
        return True
    if "ddos-guard" in lowered or "check.ddos-guard.net" in lowered:
        return True
    if "noindex" in lowered and "nofollow" in lowered and "height:100%" in compact:
        return True
    if "request unsuccessful" in lowered and "incident id" in lowered:
        return True
    if "pardon our interruption" in lowered:
        return True
    return False


def _supported_browser_targets() -> set[str]:
    """Return Chrome impersonation profiles supported by installed curl_cffi."""
    if BrowserType is None:
        return {_IMPERSONATE_FALLBACK}
    return {
        str(browser.value)
        for browser in BrowserType
        if re.fullmatch(r"chrome\\d+", str(browser.value))
    }


def _candidate_browser_targets() -> list[str]:
    """Prefer recent Chrome profiles while respecting installed curl_cffi."""
    supported = _supported_browser_targets()
    targets = [target for target in _PREFERRED_TARGETS if target in supported]
    return targets or [_IMPERSONATE_FALLBACK]


class DtekKyivClient:
    """Small DTEK API client with Chrome TLS fingerprint and persistent cookies."""

    def __init__(self) -> None:
        self._session: AsyncSession | None = None
        self._csrf: str | None = None
        self._browser_targets = _candidate_browser_targets()
        self._browser_target_index = 0
        self._streets: list[StreetSuggestion] | None = None
        self._home_cache: dict[str, HomeNumResponse] = {}

    @property
    def impersonate_target(self) -> str:
        """Current browser TLS/HTTP fingerprint."""
        return self._browser_targets[self._browser_target_index]

    async def _get_session(self) -> AsyncSession:
        if self._session is None:
            self._session = AsyncSession(
                impersonate=self.impersonate_target,
                headers={
                    "Accept-Language": "uk-UA,uk;q=0.9,en-US;q=0.8,en;q=0.7",
                },
            )
        return self._session

    async def _recycle_connection(self) -> AsyncSession:
        """Reconnect while retaining cookies from the WAF/browser handshake."""
        cookies = list(self._session.cookies.jar) if self._session is not None else []
        if self._session is not None:
            await self._session.close()
            self._session = None
        session = await self._get_session()
        for cookie in cookies:
            session.cookies.jar.set_cookie(cookie)
        return session

    async def _switch_browser_target(self) -> bool:
        """Try another supported Chrome fingerprint after a transport failure."""
        if self._browser_target_index + 1 >= len(self._browser_targets):
            return False
        cookies = list(self._session.cookies.jar) if self._session is not None else []
        if self._session is not None:
            await self._session.close()
            self._session = None
        self._browser_target_index += 1
        session = await self._get_session()
        for cookie in cookies:
            session.cookies.jar.set_cookie(cookie)
        _LOGGER.warning(
            "DTEK transport error; switched browser profile to %s",
            self.impersonate_target,
        )
        return True

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None
        self._csrf = None

    async def _refresh_page_session(self) -> None:
        """Load DTEK's shutdowns page, retaining WAF cookies between retries."""
        session = await self._get_session()
        last_text = ""
        for attempt, base_delay in enumerate(_PAGE_RETRY_DELAYS, start=1):
            if base_delay:
                await asyncio.sleep(
                    base_delay * random.uniform(1 - _RETRY_JITTER, 1 + _RETRY_JITTER)
                )
            headers = {"Accept": "text/html,application/xhtml+xml"}
            if attempt > 1:
                headers["Sec-Fetch-Site"] = "same-origin"
                headers["Referer"] = _PAGE_URL
            try:
                response = await session.get(
                    _PAGE_URL,
                    headers=headers,
                    timeout=_TIMEOUT,
                    allow_redirects=True,
                )
            except Exception as err:
                if attempt < len(_PAGE_RETRY_DELAYS):
                    if not await self._switch_browser_target():
                        session = await self._recycle_connection()
                    else:
                        session = await self._get_session()
                    continue
                raise DtekTransportError(
                    f"Could not load DTEK session page: {type(err).__name__}: {err}"
                ) from err

            last_text = response.text
            if response.status_code == 429 or response.status_code >= 500:
                raise DtekTransportError(
                    f"DTEK shutdowns page returned HTTP {response.status_code}"
                )

            # A real DTEK page can embed _Incapsula_Resource. Check for
            # DisconSchedule/CSRF first; only then classify it as a WAF page.
            if not _is_protection_page(last_text) and response.status_code == 200:
                token = _csrf_from_html(last_text)
                if token:
                    self._csrf = token
                    return

                # Some Yii2 builds expose the token only through the signed cookie.
                for cookie in session.cookies.jar:
                    name = getattr(cookie, "name", getattr(cookie, "key", ""))
                    value = getattr(cookie, "value", "")
                    if str(name).startswith("_csrf"):
                        match = re.search(r'i:1;s:\\d+:"([^"]+)"', unquote(str(value)))
                        if match:
                            self._csrf = match.group(1)
                            return

                raise DtekTransportError(
                    "DTEK shutdowns page loaded but no Yii2 CSRF token was found "
                    f"(body length: {len(last_text)})"
                )

            _LOGGER.debug(
                "DTEK WAF challenge (HTTP %s, attempt %s/%s, bytes=%s, profile=%s)",
                response.status_code,
                attempt,
                len(_PAGE_RETRY_DELAYS),
                len(last_text),
                self.impersonate_target,
            )
            if attempt < len(_PAGE_RETRY_DELAYS):
                session = await self._recycle_connection()

        lowered = last_text.casefold()
        if "incident id" in lowered or "request unsuccessful" in lowered:
            if self._session is not None:
                await self._session.close()
                self._session = None
        raise DtekTransportError(
            "DTEK browser session is still blocked by anti-bot protection "
            f"after {len(_PAGE_RETRY_DELAYS)} attempts "
            f"(HTTP response body length: {len(last_text)})"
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
        if _is_protection_page(body):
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
        cache_key = f"{city}\0{street}"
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
