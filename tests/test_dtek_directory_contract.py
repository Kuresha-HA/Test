"""Offline contract checks for the DTEK address-directory client."""

import asyncio

from dtek_client.models import HomeNumResponse, StreetSuggestion
from dtek_client.stub_client import StubDtekClient


def test_kyiv_street_lookup_returns_named_directory_entries() -> None:
    async def run() -> None:
        async with StubDtekClient("kem") as client:
            streets = await client.get_streets()
        assert streets
        assert all(isinstance(item, StreetSuggestion) for item in streets)
        names = [item.name for item in streets]
        assert names == sorted(set(names))
        assert all(name.strip() for name in names)

    asyncio.run(run())


def test_house_lookup_returns_exact_house_keys_and_group_metadata() -> None:
    async def run() -> None:
        async with StubDtekClient("kem") as client:
            response = await client.get_home_num("м. Українка", "вул. Юності")
        assert isinstance(response, HomeNumResponse)
        assert {"1", "11", "12"}.issubset(response.houses)
        assert response.houses["1"].house_number == "1"
        assert response.houses["11"].house_number == "11"
        assert response.houses["1"].group_ids

    asyncio.run(run())


def test_house_lookup_preserves_suffix_and_fractional_number_notation() -> None:
    async def run() -> None:
        async with StubDtekClient("kem") as client:
            response = await client.get_home_num("м. Українка", "вул. Садова")
        assert {"1", "1А", "2", "2А"}.issubset(response.houses)
        assert response.houses["1А"].house_number == "1А"

    asyncio.run(run())
