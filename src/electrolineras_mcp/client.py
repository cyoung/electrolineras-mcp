"""Async HTTP client for the Electrolineras public API v1."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
from pydantic import ValidationError

from .errors import (
    ElectrolinerasAPIError,
    ElectrolinerasError,
    ElectrolinerasHTTPError,
    ElectrolinerasNetworkError,
    ElectrolinerasNotFoundError,
    ElectrolinerasRateLimitError,
    ElectrolinerasResponseError,
    ElectrolinerasTimeoutError,
)
from .models import (
    BulkStationStatisticsResult,
    GeoPoint,
    StationStatistics,
    StationStatisticsError,
)


class ElectrolinerasClient:
    """Async client wrapping the Electrolineras v1 endpoints used by this MCP.

    Owns a single ``httpx.AsyncClient`` for its lifetime. Always call
    :meth:`aclose` (or use ``async with``) to release the underlying
    connection pool.
    """

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 20.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url=self._base_url,
            timeout=timeout_seconds,
            headers={
                "Accept": "application/json",
                "User-Agent": "electrolineras-mcp/0.1.0",
            },
        )

    async def __aenter__(self) -> ElectrolinerasClient:
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the underlying ``httpx.AsyncClient`` if this object owns it."""

        if self._owns_client:
            await self._client.aclose()

    async def nearby_batch(
        self,
        points: list[GeoPoint] | list[dict[str, float]],
        *,
        limit_per_point: int = 10,
        min_power_watts: int | None = None,
        dedupe: bool = True,
        skip_sync: bool = False,
    ) -> dict[str, Any]:
        """Call ``POST /api/v1/stations/nearby/batch``.

        Returns the raw JSON response as a dict. The caller is responsible for
        knowing whether the response will contain ``stations`` (dedupe=True) or
        ``results`` (dedupe=False).
        """

        normalized_points: list[dict[str, float]] = []
        for p in points:
            if isinstance(p, GeoPoint):
                normalized_points.append({"lat": p.lat, "lng": p.lng})
            else:
                normalized_points.append({"lat": float(p["lat"]), "lng": float(p["lng"])})

        body: dict[str, Any] = {
            "points": normalized_points,
            "limitPerPoint": limit_per_point,
            "dedupe": dedupe,
            "skipSync": skip_sync,
        }
        if min_power_watts is not None:
            body["minPowerWatts"] = min_power_watts

        return await self._request("POST", "/stations/nearby/batch", json_body=body)

    async def station_statistics(self, station_id: int) -> StationStatistics:
        """Call ``GET /api/v1/stations/:id/statistics`` for one station."""

        data = await self._request("GET", f"/stations/{station_id}/statistics")
        try:
            return StationStatistics.model_validate(data)
        except ValidationError as exc:
            raise ElectrolinerasResponseError(
                f"unexpected statistics payload for station {station_id}: {exc}"
            ) from exc

    async def station_statistics_bulk(
        self,
        station_ids: list[int],
        *,
        concurrency: int = 5,
    ) -> BulkStationStatisticsResult:
        """Fetch statistics for many stations concurrently.

        - Deduplicates ``station_ids`` while preserving first-seen order.
        - Caps concurrency with an ``asyncio.Semaphore``.
        - Per-station failures are collected into ``errors`` instead of
          propagating.
        """

        seen: set[int] = set()
        ordered_ids: list[int] = []
        for sid in station_ids:
            if sid not in seen:
                seen.add(sid)
                ordered_ids.append(sid)

        semaphore = asyncio.Semaphore(max(1, concurrency))

        async def fetch_one(sid: int) -> tuple[str, Any]:
            async with semaphore:
                try:
                    stats = await self.station_statistics(sid)
                    return ("ok", stats)
                except ElectrolinerasError as exc:
                    status = getattr(exc, "status_code", None)
                    return (
                        "err",
                        StationStatisticsError(
                            stationId=sid,
                            statusCode=status,
                            error=str(exc) or type(exc).__name__,
                        ),
                    )

        results = await asyncio.gather(*(fetch_one(sid) for sid in ordered_ids))

        successes: list[StationStatistics] = []
        errors: list[StationStatisticsError] = []
        for kind, payload in results:
            if kind == "ok":
                successes.append(payload)
            else:
                errors.append(payload)

        return BulkStationStatisticsResult(statistics=successes, errors=errors)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Single point of HTTP entry — wraps low-level errors into our domain types."""

        try:
            response = await self._client.request(method, path, json=json_body)
        except httpx.TimeoutException as exc:
            raise ElectrolinerasTimeoutError(f"timeout calling {method} {path}") from exc
        except httpx.HTTPError as exc:
            raise ElectrolinerasNetworkError(
                f"network error calling {method} {path}: {exc}"
            ) from exc

        if response.status_code >= 400:
            self._raise_for_status(response, path)

        try:
            payload = response.json()
        except (json.JSONDecodeError, ValueError) as exc:
            raise ElectrolinerasResponseError(
                f"non-JSON response from {method} {path}"
            ) from exc
        if not isinstance(payload, dict):
            raise ElectrolinerasResponseError(
                f"unexpected non-object JSON response from {method} {path}"
            )
        return payload

    @staticmethod
    def _raise_for_status(response: httpx.Response, path: str) -> None:
        status = response.status_code
        message: str | None = None
        try:
            payload = response.json()
            if isinstance(payload, dict):
                err = payload.get("error")
                if isinstance(err, str) and err.strip():
                    message = err
        except (json.JSONDecodeError, ValueError):
            pass
        if not message:
            message = f"HTTP {status} from {path}"

        if status == 404:
            raise ElectrolinerasNotFoundError(message, status_code=status)
        if status == 429:
            raise ElectrolinerasRateLimitError(message, status_code=status)
        if 400 <= status < 500:
            raise ElectrolinerasAPIError(message, status_code=status)
        raise ElectrolinerasHTTPError(message, status_code=status)
