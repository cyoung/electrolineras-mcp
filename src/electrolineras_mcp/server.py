"""MCP server entry point.

Registers two tools backed by the Electrolineras public API v1:

- ``find_stations_near_points``       → ``POST /api/v1/stations/nearby/batch``
- ``get_station_occupation_statistics`` → ``GET  /api/v1/stations/:id/statistics`` (bulk)
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from pydantic import Field, ValidationError

from .client import ElectrolinerasClient
from .config import Settings, get_settings
from .errors import ElectrolinerasError
from .models import GeoPoint, NearbyBatchRequest, StationStatisticsRequest

# ---------------------------------------------------------------------------
# Tool implementations (module-level so tests can import them with a mock client)
# ---------------------------------------------------------------------------


async def _find_stations_near_points(
    client: ElectrolinerasClient,
    points: list[GeoPoint] | list[dict[str, Any]],
    limit_per_point: int = 10,
    min_power_watts: int | None = None,
    dedupe: bool = True,
    skip_sync: bool = False,
) -> dict[str, Any]:
    """Tool body: validate input, call the batch nearby endpoint, return JSON.

    The return shape depends on ``dedupe``:

    * ``dedupe=True``  → ``{ "stations": [...], "perPoint": [...], ... }``
    * ``dedupe=False`` → ``{ "results": [...], ... }``
    """

    try:
        request = NearbyBatchRequest(
            points=[p if isinstance(p, GeoPoint) else GeoPoint.model_validate(p) for p in points],
            limit_per_point=limit_per_point,
            min_power_watts=min_power_watts,
            dedupe=dedupe,
            skip_sync=skip_sync,
        )
    except ValidationError as exc:
        raise ValueError(f"Invalid input for find_stations_near_points: {exc}") from exc

    try:
        return await client.nearby_batch(
            points=request.points,
            limit_per_point=request.limit_per_point,
            min_power_watts=request.min_power_watts,
            dedupe=request.dedupe,
            skip_sync=request.skip_sync,
        )
    except ElectrolinerasError as exc:
        status = getattr(exc, "status_code", None)
        suffix = f" (HTTP {status})" if status else ""
        raise RuntimeError(f"Electrolineras API error: {exc}{suffix}") from exc


async def _get_station_occupation_statistics(
    client: ElectrolinerasClient,
    station_ids: list[int],
    concurrency: int = 5,
) -> dict[str, Any]:
    """Tool body: validate input, fan out to the per-station statistics endpoint.

    Per-station 404/429/5xx/network errors are returned in ``errors`` rather
    than failing the whole call.
    """

    try:
        request = StationStatisticsRequest(station_ids=station_ids)
    except ValidationError as exc:
        raise ValueError(f"Invalid input for get_station_occupation_statistics: {exc}") from exc

    result = await client.station_statistics_bulk(
        station_ids=request.station_ids,
        concurrency=concurrency,
    )
    return result.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Server wiring
# ---------------------------------------------------------------------------


def build_server(
    settings: Settings | None = None,
) -> tuple[FastMCP, ElectrolinerasClient, Settings]:
    """Construct a ``FastMCP`` instance with both tools registered.

    Returns the MCP server, the underlying API client (so callers can ``aclose``
    it on shutdown), and the effective settings.
    """

    settings = settings or get_settings()
    client = ElectrolinerasClient(
        base_url=settings.api_base_url,
        timeout_seconds=settings.timeout_seconds,
    )

    @asynccontextmanager
    async def lifespan(_server: FastMCP) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await client.aclose()

    mcp = FastMCP("electrolineras-mcp", lifespan=lifespan)

    @mcp.tool(
        name="find_stations_near_points",
        description=(
            "Find nearby EV charging stations for up to 20 latitude/longitude points "
            "using the Electrolineras public API. Returns either a deduplicated union "
            "of nearby stations (dedupe=true, default) or per-point station lists "
            "(dedupe=false)."
        ),
    )
    async def find_stations_near_points(
        points: Annotated[
            list[GeoPoint],
            Field(min_length=1, max_length=20, description="1..20 lat/lng points to look up."),
        ],
        limit_per_point: Annotated[
            int,
            Field(ge=1, le=50, description="Max stations returned per input point (1..50)."),
        ] = 10,
        min_power_watts: Annotated[
            int | None,
            Field(ge=0, description="Filter: only stations with at least this connector power."),
        ] = None,
        dedupe: bool = True,
        skip_sync: bool = False,
    ) -> dict[str, Any]:
        return await _find_stations_near_points(
            client,
            points=points,
            limit_per_point=limit_per_point,
            min_power_watts=min_power_watts,
            dedupe=dedupe,
            skip_sync=skip_sync,
        )

    @mcp.tool(
        name="get_station_occupation_statistics",
        description=(
            "Get 7x24 occupation statistics for one or more Electrolineras charging "
            "station IDs (up to 50 per call). Returns successful station statistics "
            "and per-station errors for any unavailable statistics (e.g., 404s)."
        ),
    )
    async def get_station_occupation_statistics(
        station_ids: Annotated[
            list[Annotated[int, Field(gt=0)]],
            Field(min_length=1, max_length=50, description="1..50 positive station IDs."),
        ],
    ) -> dict[str, Any]:
        return await _get_station_occupation_statistics(
            client,
            station_ids=station_ids,
            concurrency=settings.statistics_concurrency,
        )

    return mcp, client, settings


def main() -> None:
    """Console-script entry point: start the MCP server on stdio."""

    mcp, _client, _ = build_server()
    mcp.run()


if __name__ == "__main__":
    main()
