"""Tests for ``ElectrolinerasClient`` (HTTP layer, mocked with respx)."""

from __future__ import annotations

import json

import httpx
import pytest
import pytest_asyncio
import respx
from httpx import Response

from electrolineras_mcp.client import ElectrolinerasClient
from electrolineras_mcp.errors import (
    ElectrolinerasAPIError,
    ElectrolinerasHTTPError,
    ElectrolinerasNetworkError,
    ElectrolinerasNotFoundError,
    ElectrolinerasRateLimitError,
    ElectrolinerasResponseError,
    ElectrolinerasTimeoutError,
)
from electrolineras_mcp.models import GeoPoint

BASE_URL = "https://test.electrolineras.local/api/v1"


def _slot(day: int, hour: int) -> dict:
    return {
        "dayOfWeek": day,
        "hourOfDay": hour,
        "totalObservations": 0,
        "availableCount": 0,
        "chargingCount": 0,
        "unavailableCount": 0,
        "faultedCount": 0,
        "unknownCount": 0,
        "occupationPct": None,
    }


def _full_slots() -> list[dict]:
    return [_slot(d, h) for d in range(7) for h in range(24)]


def _stats_payload(station_id: int = 1234) -> dict:
    return {
        "stationId": station_id,
        "stationName": f"Station {station_id}",
        "stationCity": "Bogotá",
        "providerId": "terpel",
        "totalConnectors": 2,
        "windowStart": "2026-04-16T00:00:00.000Z",
        "windowEnd": "2026-05-16T00:00:00.000Z",
        "computedAt": "2026-05-16T12:00:00.000Z",
        "slots": _full_slots(),
    }


@pytest_asyncio.fixture
async def client():
    c = ElectrolinerasClient(base_url=BASE_URL)
    try:
        yield c
    finally:
        await c.aclose()


# ---------------------------------------------------------------------------
# nearby_batch
# ---------------------------------------------------------------------------


@respx.mock
async def test_nearby_batch_sends_correct_post_body(client):
    route = respx.post(f"{BASE_URL}/stations/nearby/batch").mock(
        return_value=Response(
            200,
            json={
                "stations": [],
                "perPoint": [],
                "total": 0,
                "providerSyncTimes": {},
                "providerStationCounts": {},
            },
        )
    )
    await client.nearby_batch(
        points=[GeoPoint(lat=1.0, lng=2.0), GeoPoint(lat=3.5, lng=-4.5)],
        limit_per_point=7,
        min_power_watts=22000,
        dedupe=True,
        skip_sync=True,
    )
    assert route.called
    sent = json.loads(route.calls.last.request.content)
    assert sent == {
        "points": [{"lat": 1.0, "lng": 2.0}, {"lat": 3.5, "lng": -4.5}],
        "limitPerPoint": 7,
        "minPowerWatts": 22000,
        "dedupe": True,
        "skipSync": True,
    }


@respx.mock
async def test_nearby_batch_dedupe_true_returns_stations(client):
    payload = {
        "stations": [
            {"id": 1, "providerId": "terpel", "name": "X", "nearestPointIndex": 0}
        ],
        "perPoint": [{"lat": 4.65, "lng": -74.05, "matchedStationIds": [1]}],
        "total": 1,
        "providerSyncTimes": {"terpel": "2026-05-16T14:20:00.000Z"},
        "providerStationCounts": {"terpel": 1},
    }
    respx.post(f"{BASE_URL}/stations/nearby/batch").mock(return_value=Response(200, json=payload))
    result = await client.nearby_batch(points=[GeoPoint(lat=4.65, lng=-74.05)])
    assert result["stations"][0]["id"] == 1
    assert "perPoint" in result
    assert "results" not in result


@respx.mock
async def test_nearby_batch_dedupe_false_returns_results(client):
    payload = {
        "results": [
            {"lat": 4.65, "lng": -74.05, "stations": []},
            {"lat": 3.45, "lng": -76.53, "stations": []},
        ],
        "total": 0,
        "providerSyncTimes": {},
        "providerStationCounts": {},
    }
    respx.post(f"{BASE_URL}/stations/nearby/batch").mock(return_value=Response(200, json=payload))
    result = await client.nearby_batch(
        points=[GeoPoint(lat=4.65, lng=-74.05), GeoPoint(lat=3.45, lng=-76.53)],
        dedupe=False,
    )
    assert "results" in result
    assert len(result["results"]) == 2
    assert "stations" not in result


@respx.mock
async def test_nearby_batch_omits_min_power_watts_when_none(client):
    route = respx.post(f"{BASE_URL}/stations/nearby/batch").mock(
        return_value=Response(
            200,
            json={
                "stations": [],
                "perPoint": [],
                "total": 0,
                "providerSyncTimes": {},
                "providerStationCounts": {},
            },
        )
    )
    await client.nearby_batch(
        points=[GeoPoint(lat=0.0, lng=0.0)],
        min_power_watts=None,
    )
    sent = json.loads(route.calls.last.request.content)
    assert "minPowerWatts" not in sent


# ---------------------------------------------------------------------------
# station_statistics (single)
# ---------------------------------------------------------------------------


@respx.mock
async def test_station_statistics_parses_normal_response(client):
    respx.get(f"{BASE_URL}/stations/1234/statistics").mock(
        return_value=Response(200, json=_stats_payload(1234))
    )
    stats = await client.station_statistics(1234)
    assert stats.stationId == 1234
    assert stats.providerId == "terpel"


@respx.mock
async def test_station_statistics_has_168_slots(client):
    respx.get(f"{BASE_URL}/stations/1234/statistics").mock(
        return_value=Response(200, json=_stats_payload(1234))
    )
    stats = await client.station_statistics(1234)
    assert len(stats.slots) == 168


@respx.mock
async def test_station_statistics_handles_null_occupation_pct(client):
    payload = _stats_payload(1234)
    payload["slots"][0]["occupationPct"] = None
    payload["slots"][1]["occupationPct"] = 0.5
    respx.get(f"{BASE_URL}/stations/1234/statistics").mock(
        return_value=Response(200, json=payload)
    )
    stats = await client.station_statistics(1234)
    assert stats.slots[0].occupationPct is None
    assert stats.slots[1].occupationPct == 0.5


# ---------------------------------------------------------------------------
# station_statistics_bulk
# ---------------------------------------------------------------------------


@respx.mock
async def test_bulk_deduplicates_station_ids(client):
    route = respx.get(f"{BASE_URL}/stations/1234/statistics").mock(
        return_value=Response(200, json=_stats_payload(1234))
    )
    result = await client.station_statistics_bulk([1234, 1234, 1234])
    assert route.call_count == 1
    assert len(result.statistics) == 1
    assert result.errors == []


@respx.mock
async def test_bulk_returns_partial_success_and_errors(client):
    respx.get(f"{BASE_URL}/stations/1234/statistics").mock(
        return_value=Response(200, json=_stats_payload(1234))
    )
    respx.get(f"{BASE_URL}/stations/9999/statistics").mock(
        return_value=Response(404, json={"error": "Station not found"})
    )
    result = await client.station_statistics_bulk([1234, 9999])
    assert [s.stationId for s in result.statistics] == [1234]
    assert [e.stationId for e in result.errors] == [9999]
    assert result.errors[0].statusCode == 404


@respx.mock
async def test_bulk_captures_404_in_errors_list(client):
    respx.get(f"{BASE_URL}/stations/9999/statistics").mock(
        return_value=Response(404, json={"error": "Station not found"})
    )
    result = await client.station_statistics_bulk([9999])
    assert result.statistics == []
    assert len(result.errors) == 1
    assert result.errors[0].statusCode == 404
    assert "not found" in result.errors[0].error.lower()


@respx.mock
async def test_bulk_handles_429_cleanly(client):
    respx.get(f"{BASE_URL}/stations/1/statistics").mock(
        return_value=Response(429, json={"error": "rate_limited"})
    )
    result = await client.station_statistics_bulk([1])
    assert result.statistics == []
    assert result.errors[0].statusCode == 429


@respx.mock
async def test_bulk_handles_500_cleanly(client):
    respx.get(f"{BASE_URL}/stations/1/statistics").mock(
        return_value=Response(500, json={"error": "server down"})
    )
    result = await client.station_statistics_bulk([1])
    assert result.statistics == []
    assert result.errors[0].statusCode == 500


@respx.mock
async def test_bulk_handles_timeout(client):
    respx.get(f"{BASE_URL}/stations/1/statistics").mock(
        side_effect=httpx.TimeoutException("read timeout")
    )
    result = await client.station_statistics_bulk([1])
    assert result.statistics == []
    assert len(result.errors) == 1
    assert result.errors[0].statusCode is None


@respx.mock
async def test_bulk_handles_network_error(client):
    respx.get(f"{BASE_URL}/stations/1/statistics").mock(
        side_effect=httpx.ConnectError("connection refused")
    )
    result = await client.station_statistics_bulk([1])
    assert result.statistics == []
    assert len(result.errors) == 1
    assert result.errors[0].statusCode is None


# ---------------------------------------------------------------------------
# Single-request error mapping (for the nearby endpoint)
# ---------------------------------------------------------------------------


@respx.mock
async def test_non_json_response_raises_response_error(client):
    respx.post(f"{BASE_URL}/stations/nearby/batch").mock(
        return_value=Response(
            200,
            content=b"not json at all",
            headers={"content-type": "text/plain"},
        )
    )
    with pytest.raises(ElectrolinerasResponseError):
        await client.nearby_batch(points=[GeoPoint(lat=0.0, lng=0.0)])


@respx.mock
async def test_404_raises_not_found_error(client):
    respx.post(f"{BASE_URL}/stations/nearby/batch").mock(
        return_value=Response(404, json={"error": "nope"})
    )
    with pytest.raises(ElectrolinerasNotFoundError):
        await client.nearby_batch(points=[GeoPoint(lat=0.0, lng=0.0)])


@respx.mock
async def test_429_raises_rate_limit_error(client):
    respx.post(f"{BASE_URL}/stations/nearby/batch").mock(
        return_value=Response(429, json={"error": "rate_limited"})
    )
    with pytest.raises(ElectrolinerasRateLimitError):
        await client.nearby_batch(points=[GeoPoint(lat=0.0, lng=0.0)])


@respx.mock
async def test_400_raises_api_error(client):
    respx.post(f"{BASE_URL}/stations/nearby/batch").mock(
        return_value=Response(400, json={"error": "bad input"})
    )
    with pytest.raises(ElectrolinerasAPIError):
        await client.nearby_batch(points=[GeoPoint(lat=0.0, lng=0.0)])


@respx.mock
async def test_500_raises_http_error(client):
    respx.post(f"{BASE_URL}/stations/nearby/batch").mock(
        return_value=Response(500, json={"error": "boom"})
    )
    with pytest.raises(ElectrolinerasHTTPError):
        await client.nearby_batch(points=[GeoPoint(lat=0.0, lng=0.0)])


@respx.mock
async def test_timeout_raises_timeout_error(client):
    respx.post(f"{BASE_URL}/stations/nearby/batch").mock(
        side_effect=httpx.TimeoutException("read timeout")
    )
    with pytest.raises(ElectrolinerasTimeoutError):
        await client.nearby_batch(points=[GeoPoint(lat=0.0, lng=0.0)])


@respx.mock
async def test_network_error_raises_network_error(client):
    respx.post(f"{BASE_URL}/stations/nearby/batch").mock(
        side_effect=httpx.ConnectError("connection refused")
    )
    with pytest.raises(ElectrolinerasNetworkError):
        await client.nearby_batch(points=[GeoPoint(lat=0.0, lng=0.0)])


@respx.mock
async def test_non_object_json_response_raises_response_error(client):
    respx.post(f"{BASE_URL}/stations/nearby/batch").mock(
        return_value=Response(200, json=["unexpected", "list"])
    )
    with pytest.raises(ElectrolinerasResponseError):
        await client.nearby_batch(points=[GeoPoint(lat=0.0, lng=0.0)])


@respx.mock
async def test_malformed_statistics_payload_is_wrapped_as_response_error(client):
    # Server returns 200 but with a payload that doesn't match StationStatistics.
    respx.get(f"{BASE_URL}/stations/1/statistics").mock(
        return_value=Response(200, json={"stationId": 1, "this_is": "missing fields"})
    )
    with pytest.raises(ElectrolinerasResponseError):
        await client.station_statistics(1)


@respx.mock
async def test_bulk_captures_malformed_payload_in_errors(client):
    # The single-station call would raise ValidationError; bulk must catch it.
    respx.get(f"{BASE_URL}/stations/1/statistics").mock(
        return_value=Response(200, json={"stationId": 1, "this_is": "missing fields"})
    )
    result = await client.station_statistics_bulk([1])
    assert result.statistics == []
    assert len(result.errors) == 1
    assert result.errors[0].stationId == 1
