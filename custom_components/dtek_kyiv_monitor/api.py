"""Async client for Yasno public blackout JSON API with self-healing lookup."""

from __future__ import annotations

import asyncio
import re
from typing import Any

import aiohttp

from .const import (
    CITIES_ENDPOINT,
    GROUP_BY_ADDRESS_ENDPOINT,
    HOUSES_ENDPOINT,
    PLANNED_OUTAGES_ENDPOINT,
    PROBABLE_OUTAGES_ENDPOINT,
    REGIONS_ENDPOINT,
    REQUEST_TIMEOUT_SECONDS,
    STREETS_ENDPOINT,
)
from .models import ResolvedAddress, YasnoApiError, YasnoNotFoundError

_SPACE_RE = re.compile(r"\s+")
_APOSTROPHE_RE = re.compile(r"[’'`ʼ\"]")


def _norm(value: str) -> str:
    """Normalize Ukrainian/Russian street or city names for resilient matching."""
    cleaned = _APOSTROPHE_RE.sub("'", value.strip().casefold())
    return _SPACE_RE.sub(" ", cleaned)


def _match_by_name(
    items: list[dict[str, Any]],
    target: str,
    *,
    strict_exact_only: bool = False,
) -> dict[str, Any] | None:
    """Match an API item list against a target name without false house prefixes."""
    target_cf = target.strip().casefold()
    for item in items:
        val = str(item.get("value", "")).strip()
        if val.casefold() == target_cf:
            return item

    target_norm = _norm(target)
    for item in items:
        val = str(item.get("value", ""))
        if _norm(val) == target_norm:
            return item

    if strict_exact_only:
        return None

    # Fallback only if exactly one candidate contains all words of target
    words = [w for w in target_norm.replace(".", " ").split() if len(w) > 2]
    if words:
        matches = [
            item
            for item in items
            if all(w in _norm(str(item.get("value", ""))) for w in words)
        ]
        if len(matches) == 1:
            return matches[0]
    return None


class YasnoApiClient:
    """HTTP client for Yasno blackout-service public endpoints."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session

    async def _get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """Execute a GET request and return decoded JSON."""
        clean_params = (
            {k: v for k, v in params.items() if v is not None} if params else None
        )
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT_SECONDS):
                async with self._session.get(url, params=clean_params) as resp:
                    if resp.status == 404:
                        text = await resp.text()
                        raise YasnoNotFoundError(f"HTTP 404 from {url}: {text[:200]}")
                    if resp.status != 200:
                        text = await resp.text()
                        raise YasnoApiError(
                            f"HTTP {resp.status} from {url}: {text[:200]}"
                        )
                    return await resp.json(content_type=None)
        except YasnoApiError:
            raise
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            raise YasnoApiError(f"Request error for {url}: {err}") from err

    async def fetch_regions(self) -> list[dict[str, Any]]:
        """Fetch all supported regions and their providers (DSOs)."""
        data = await self._get_json(REGIONS_ENDPOINT)
        if not isinstance(data, list):
            raise YasnoApiError("Unexpected regions response format")
        return data

    async def fetch_cities(
        self,
        region_id: int,
        provider_id: int,
        query: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch settlements for regions where hasCities is True."""
        params: dict[str, Any] = {"regionId": region_id, "dsoId": provider_id}
        if query:
            params["query"] = query
        data = await self._get_json(CITIES_ENDPOINT, params=params)
        if not isinstance(data, list):
            raise YasnoApiError("Unexpected cities response format")
        return data

    async def fetch_streets(
        self,
        region_id: int,
        provider_id: int,
        query: str,
        *,
        city_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """Search streets matching query text."""
        params: dict[str, Any] = {
            "regionId": region_id,
            "dsoId": provider_id,
            "query": query,
            "cityId": city_id,
        }
        data = await self._get_json(STREETS_ENDPOINT, params=params)
        if not isinstance(data, list):
            raise YasnoApiError("Unexpected streets response format")
        return data

    async def fetch_houses(
        self,
        region_id: int,
        provider_id: int,
        street_id: int,
        query: str,
        *,
        city_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """Search houses on a street matching query text."""
        params: dict[str, Any] = {
            "regionId": region_id,
            "dsoId": provider_id,
            "streetId": street_id,
            "query": query,
            "cityId": city_id,
        }
        data = await self._get_json(HOUSES_ENDPOINT, params=params)
        if not isinstance(data, list):
            raise YasnoApiError("Unexpected houses response format")
        return data

    async def fetch_group_by_ids(
        self,
        region_id: int,
        provider_id: int,
        street_id: int,
        house_id: int,
        *,
        city_id: int | None = None,
    ) -> str:
        """Resolve outage group ('X.Y') from numeric Yasno address IDs."""
        params: dict[str, Any] = {
            "regionId": region_id,
            "dsoId": provider_id,
            "streetId": street_id,
            "houseId": house_id,
            "cityId": city_id,
        }
        data = await self._get_json(GROUP_BY_ADDRESS_ENDPOINT, params=params)
        if not isinstance(data, dict) or "group" not in data or "subgroup" not in data:
            raise YasnoApiError(f"Unexpected group response: {data}")
        return f"{data['group']}.{data['subgroup']}"

    async def resolve_address(
        self,
        *,
        region_id: int,
        provider_id: int,
        street_name: str,
        house_name: str,
        has_cities: bool = False,
        city_name: str | None = None,
        city_id: int | None = None,
        street_id: int | None = None,
        house_id: int | None = None,
        force_text_lookup: bool = False,
    ) -> ResolvedAddress:
        """Resolve an address to its current Yasno IDs and group, self-healing on 404."""
        if (
            not force_text_lookup
            and street_id is not None
            and house_id is not None
            and (not has_cities or city_id is not None)
        ):
            try:
                group = await self.fetch_group_by_ids(
                    region_id,
                    provider_id,
                    street_id,
                    house_id,
                    city_id=city_id if has_cities else None,
                )
                return ResolvedAddress(
                    region_id=region_id,
                    provider_id=provider_id,
                    city_id=city_id if has_cities else None,
                    city_name=city_name if has_cities else None,
                    street_id=street_id,
                    street_name=street_name,
                    house_id=house_id,
                    house_name=house_name,
                    group=group,
                    healed=False,
                )
            except YasnoNotFoundError:
                pass  # Cached streetId/houseId/cityId expired -> fall through to text healing

        # Self-healing text resolution
        resolved_city_id: int | None = None
        resolved_city_name = city_name
        if has_cities:
            if not city_name:
                raise YasnoNotFoundError("City name is required for this region")
            cities = await self.fetch_cities(region_id, provider_id, query=city_name)
            city_match = _match_by_name(cities, city_name)
            if not city_match:
                last_word = city_name.split()[-1]
                cities = await self.fetch_cities(
                    region_id, provider_id, query=last_word
                )
                city_match = _match_by_name(cities, city_name)
            if not city_match:
                raise YasnoNotFoundError(f"Settlement not found by name: {city_name}")
            resolved_city_id = int(city_match["id"])
            resolved_city_name = str(city_match["value"])

        # Try full street name, then individual significant words
        streets = await self.fetch_streets(
            region_id,
            provider_id,
            street_name,
            city_id=resolved_city_id,
        )
        street_match = _match_by_name(streets, street_name)
        if not street_match:
            candidates = sorted(
                (w.strip(".,\"'") for w in street_name.split() if len(w) >= 3),
                key=len,
                reverse=True,
            )
            for token in candidates:
                streets = await self.fetch_streets(
                    region_id,
                    provider_id,
                    token,
                    city_id=resolved_city_id,
                )
                street_match = _match_by_name(streets, street_name)
                if street_match:
                    break
        if not street_match:
            raise YasnoNotFoundError(f"Street not found by name: {street_name}")

        resolved_street_id = int(street_match["id"])
        resolved_street_name = str(street_match["value"])

        # Strict exact house match so "16" never matches "16А"
        houses = await self.fetch_houses(
            region_id,
            provider_id,
            resolved_street_id,
            house_name,
            city_id=resolved_city_id,
        )
        house_match = _match_by_name(houses, house_name, strict_exact_only=True)
        if not house_match:
            raise YasnoNotFoundError(
                f"House '{house_name}' not found on street '{resolved_street_name}'"
            )

        resolved_house_id = int(house_match["id"])
        resolved_house_name = str(house_match["value"])

        group = await self.fetch_group_by_ids(
            region_id,
            provider_id,
            resolved_street_id,
            resolved_house_id,
            city_id=resolved_city_id,
        )
        healed = (
            resolved_city_id != city_id
            or resolved_street_id != street_id
            or resolved_house_id != house_id
        )
        return ResolvedAddress(
            region_id=region_id,
            provider_id=provider_id,
            city_id=resolved_city_id,
            city_name=resolved_city_name,
            street_id=resolved_street_id,
            street_name=resolved_street_name,
            house_id=resolved_house_id,
            house_name=resolved_house_name,
            group=group,
            healed=healed,
        )

    async def fetch_planned_outages(
        self,
        region_id: int,
        provider_id: int,
    ) -> dict[str, Any]:
        """Fetch planned outage schedules for all groups of a provider."""
        url = PLANNED_OUTAGES_ENDPOINT.format(
            region_id=region_id,
            dso_id=provider_id,
        )
        data = await self._get_json(url)
        if not isinstance(data, dict):
            raise YasnoApiError("Unexpected planned outages response format")
        return data

    async def fetch_probable_outages(
        self,
        region_id: int,
        provider_id: int,
    ) -> dict[str, Any]:
        """Fetch weekly probable outage templates."""
        data = await self._get_json(
            PROBABLE_OUTAGES_ENDPOINT,
            params={"regionId": region_id, "dsoId": provider_id},
        )
        if not isinstance(data, dict):
            raise YasnoApiError("Unexpected probable outages response format")
        return data
