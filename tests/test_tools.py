"""Tests for the MCP tool implementations (input validation + end-to-end flow)."""

from __future__ import annotations

import pytest
import pytest_asyncio
import respx
from httpx import Response
from pydantic import ValidationError

from electrolineras_mcp.client import ElectrolinerasClient
from electrolineras_mcp.models import NearbyBatchRequest, StationStatisticsRequest
from electrolineras_mcp.server import (
    _find_stations_near_points,
    _get_station_occupation_statistics,
)

BASE_URL = "https://test.electrolineras.local/api/v1"


def _full_slots() -> list[dict]:
    return [
        {
            "dayOfWeek": d,
            "hourOfDay": h,
            "totalObservations": 0,
            "availableCount": 0,
            "chargingCount": 0,
            "unavailableCount": 0,
            "faultedCount": 0,
            "unknownCount": 0,
            "occupationPct": None,
        }
        for d in range(7)
        for h in range(24)
    ]


@pytest_asyncio.fixture
async def client():
    c = ElectrolinerasClient(base_url=BASE_URL)
    try:
        yield c
    finally:
        await c.aclose()


# ---------------------------------------------------------------------------
# Input validation (Pydantic request models)
# ---------------------------------------------------------------------------


def test_rejects_more_than_20_points():
    with pytest.raises(ValidationError):
        NearbyBatchRequest(points=[{"lat": 0.0, "lng": 0.0} for _ in range(21)])


def test_rejects_invalid_latitude():
    with pytest.raises(ValidationError):
        NearbyBatchRequest(points=[{"lat": 100.0, "lng": 0.0}])
    with pytest.raises(ValidationError):
        NearbyBatchRequest(points=[{"lat": -91.0, "lng": 0.0}])


def test_rejects_invalid_longitude():
    with pytest.raises(ValidationError):
        NearbyBatchRequest(points=[{"lat": 0.0, "lng": 181.0}])
    with pytest.raises(ValidationError):
        NearbyBatchRequest(points=[{"lat": 0.0, "lng": -200.0}])


def test_rejects_limit_per_point_above_50():
    with pytest.raises(ValidationError):
        NearbyBatchRequest(points=[{"lat": 0.0, "lng": 0.0}], limit_per_point=51)


def test_rejects_more_than_50_station_ids():
    with pytest.raises(ValidationError):
        StationStatisticsRequest(station_ids=list(range(1, 52)))


def test_rejects_non_positive_station_ids():
    with pytest.raises(ValidationError):
        StationStatisticsRequest(station_ids=[1, 0, 2])
    with pytest.raises(ValidationError):
        StationStatisticsRequest(station_ids=[-1])


# ---------------------------------------------------------------------------
# Tool helpers surface invalid input as a clean ValueError, not ValidationError
# (so MCP clients see a useful error instead of an internal Pydantic dump).
# ---------------------------------------------------------------------------


async def test_find_stations_near_points_wraps_invalid_lat(client):
    with pytest.raises(ValueError) as excinfo:
        await _find_stations_near_points(client, points=[{"lat": 999.0, "lng": 0.0}])
    assert not isinstance(excinfo.value, ValidationError)
    assert "find_stations_near_points" in str(excinfo.value)


async def test_find_stations_near_points_wraps_too_many_points(client):
    with pytest.raises(ValueError) as excinfo:
        await _find_stations_near_points(
            client, points=[{"lat": 0.0, "lng": 0.0} for _ in range(21)]
        )
    assert not isinstance(excinfo.value, ValidationError)


async def test_get_station_occupation_statistics_wraps_bad_input(client):
    with pytest.raises(ValueError) as excinfo:
        await _get_station_occupation_statistics(client, station_ids=[0])
    assert not isinstance(excinfo.value, ValidationError)
    assert "get_station_occupation_statistics" in str(excinfo.value)


# ---------------------------------------------------------------------------
# End-to-end tool behavior (mocked HTTP)
# ---------------------------------------------------------------------------


@respx.mock
async def test_find_stations_near_points_returns_valid_result(client):
    respx.post(f"{BASE_URL}/stations/nearby/batch").mock(
        return_value=Response(
            200,
            json={
                "stations": [
                    {
                        "id": 1,
                        "providerId": "terpel",
                        "name": "Terpel X",
                        "latitude": 4.0,
                        "longitude": -74.0,
                        "distanceKm": 0.4,
                        "nearestPointIndex": 0,
                        "connectors": [],
                    }
                ],
                "perPoint": [{"lat": 4.0, "lng": -74.0, "matchedStationIds": [1]}],
                "total": 1,
                "providerSyncTimes": {},
                "providerStationCounts": {"terpel": 1},
            },
        )
    )
    result = await _find_stations_near_points(
        client,
        points=[{"lat": 4.0, "lng": -74.0}],
        limit_per_point=5,
        dedupe=True,
        skip_sync=True,
    )
    assert result["total"] == 1
    assert len(result["stations"]) == 1
    assert result["stations"][0]["id"] == 1


@respx.mock
async def test_get_station_occupation_statistics_returns_mixed_results(client):
    respx.get(f"{BASE_URL}/stations/1234/statistics").mock(
        return_value=Response(
            200,
            json={
                "stationId": 1234,
                "stationName": "Terpel Calle 100",
                "stationCity": "Bogotá",
                "providerId": "terpel",
                "totalConnectors": 2,
                "windowStart": "2026-04-16T00:00:00.000Z",
                "windowEnd": "2026-05-16T00:00:00.000Z",
                "computedAt": "2026-05-16T12:00:00.000Z",
                "slots": _full_slots(),
            },
        )
    )
    respx.get(f"{BASE_URL}/stations/9999/statistics").mock(
        return_value=Response(404, json={"error": "Station not found"})
    )

    result = await _get_station_occupation_statistics(
        client,
        station_ids=[1234, 9999],
    )

    assert len(result["statistics"]) == 1
    assert result["statistics"][0]["stationId"] == 1234
    assert len(result["statistics"][0]["slots"]) == 168

    assert len(result["errors"]) == 1
    assert result["errors"][0]["stationId"] == 9999
    assert result["errors"][0]["statusCode"] == 404
