"""Pydantic models for MCP tool input validation and API response parsing.

Request models (``NearbyBatchRequest``, ``StationStatisticsRequest``,
``GeoPoint``) are strict — they enforce bounds and types.

Response models (``OccupationSlot``, ``StationStatistics``) extend
``APIModel`` so unknown fields added by the server are tolerated.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator


class APIModel(BaseModel):
    """Base for API response models — tolerates new server-added fields."""

    model_config = ConfigDict(extra="allow")


class GeoPoint(BaseModel):
    """A single latitude/longitude pair."""

    lat: float = Field(ge=-90, le=90, description="Latitude, -90..90.")
    lng: float = Field(ge=-180, le=180, description="Longitude, -180..180.")


class NearbyBatchRequest(BaseModel):
    """Validated input for the ``find_stations_near_points`` MCP tool."""

    points: list[GeoPoint] = Field(min_length=1, max_length=20)
    limit_per_point: int = Field(default=10, ge=1, le=50)
    min_power_watts: int | None = Field(default=None, ge=0)
    dedupe: bool = True
    skip_sync: bool = False


class StationStatisticsRequest(BaseModel):
    """Validated input for the ``get_station_occupation_statistics`` MCP tool."""

    station_ids: list[int] = Field(min_length=1, max_length=50)

    @field_validator("station_ids")
    @classmethod
    def _all_positive(cls, v: list[int]) -> list[int]:
        for sid in v:
            if sid <= 0:
                raise ValueError("station_ids must all be positive integers")
        return v


class OccupationSlot(APIModel):
    """One slot in the 7x24 occupation grid for a station."""

    dayOfWeek: int = Field(ge=0, le=6)
    hourOfDay: int = Field(ge=0, le=23)
    totalObservations: int = Field(ge=0)
    availableCount: int = Field(ge=0)
    chargingCount: int = Field(ge=0)
    unavailableCount: int = Field(ge=0)
    faultedCount: int = Field(ge=0)
    unknownCount: int = Field(ge=0)
    occupationPct: float | None = None


class StationStatistics(APIModel):
    """Per-station occupation statistics (always 168 slots when present)."""

    stationId: int
    stationName: str
    stationCity: str | None = None
    providerId: str
    totalConnectors: int
    windowStart: str
    windowEnd: str
    computedAt: str
    slots: list[OccupationSlot]


class StationStatisticsError(BaseModel):
    """Per-station failure inside a bulk statistics lookup."""

    stationId: int
    statusCode: int | None = None
    error: str


class BulkStationStatisticsResult(BaseModel):
    """The return shape of ``get_station_occupation_statistics``."""

    statistics: list[StationStatistics]
    errors: list[StationStatisticsError]
