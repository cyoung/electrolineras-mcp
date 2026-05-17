"""Configuration loaded from environment variables."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve .env relative to the package root (src/electrolineras_mcp/ -> repo root)
# so launching the MCP server from any cwd still picks up local-dev overrides.
_ENV_FILE = Path(__file__).resolve().parent.parent.parent / ".env"


class Settings(BaseSettings):
    """Runtime settings for the Electrolineras MCP server.

    All values are read from environment variables (or a local ``.env`` file
    when running outside of an MCP host).
    """

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    api_base_url: str = Field(
        default="https://electrolineras.co/api/v1",
        alias="ELECTROLINERAS_API_BASE_URL",
        description="Base URL for the Electrolineras public API v1.",
    )
    timeout_seconds: float = Field(
        default=20.0,
        alias="ELECTROLINERAS_TIMEOUT_SECONDS",
        description="HTTP timeout per request, in seconds.",
    )
    statistics_concurrency: int = Field(
        default=5,
        alias="ELECTROLINERAS_STATISTICS_CONCURRENCY",
        description="Max concurrent station-statistics requests in a bulk lookup.",
    )

    @field_validator("api_base_url")
    @classmethod
    def _validate_base_url(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("ELECTROLINERAS_API_BASE_URL must be non-empty")
        return stripped.rstrip("/")

    @field_validator("timeout_seconds")
    @classmethod
    def _validate_timeout(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("ELECTROLINERAS_TIMEOUT_SECONDS must be > 0")
        return v

    @field_validator("statistics_concurrency")
    @classmethod
    def _validate_concurrency(cls, v: int) -> int:
        if not 1 <= v <= 20:
            raise ValueError("ELECTROLINERAS_STATISTICS_CONCURRENCY must be between 1 and 20")
        return v


def get_settings() -> Settings:
    """Return a fresh ``Settings`` instance loaded from the current environment."""

    return Settings()
