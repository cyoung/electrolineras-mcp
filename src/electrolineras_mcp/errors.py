"""Custom exceptions for the Electrolineras MCP server."""

from __future__ import annotations


class ElectrolinerasError(Exception):
    """Base exception for the Electrolineras MCP."""


class ElectrolinerasAPIError(ElectrolinerasError):
    """API-side validation/business error (e.g., 400 with an ``{"error": ...}`` payload)."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class ElectrolinerasHTTPError(ElectrolinerasError):
    """HTTP-layer error from the upstream API (typically 5xx, or unmapped 4xx)."""

    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


class ElectrolinerasRateLimitError(ElectrolinerasHTTPError):
    """The API returned HTTP 429."""


class ElectrolinerasNotFoundError(ElectrolinerasHTTPError):
    """The API returned HTTP 404."""


class ElectrolinerasTimeoutError(ElectrolinerasError):
    """The HTTP request timed out."""


class ElectrolinerasNetworkError(ElectrolinerasError):
    """A low-level network/connection error occurred."""


class ElectrolinerasResponseError(ElectrolinerasError):
    """The response was not valid JSON, or had an unexpected shape."""
