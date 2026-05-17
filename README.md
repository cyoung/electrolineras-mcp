# electrolineras-mcp

An [MCP](https://modelcontextprotocol.io) server that exposes the
[Electrolineras](https://electrolineras.co) public API v1 — Colombia's EV
charging-station network data — to LLM clients like Claude Desktop, Claude
Code, or any other MCP host.

## Tools

| Tool | What it does | Backed by |
|---|---|---|
| `find_stations_near_points` | Bulk lookup of nearby EV charging stations for up to 20 lat/lng points. | `POST /api/v1/stations/nearby/batch` |
| `get_station_occupation_statistics` | Bulk lookup of 7×24 occupation statistics for up to 50 station IDs (concurrent, partial-failure tolerant). | `GET /api/v1/stations/:id/statistics` |

The Electrolineras API is **public** — no key, no auth.

## Install

This project is packaged with [`uv`](https://docs.astral.sh/uv/) but works with
any standard Python tooling.

```bash
# Clone and install
git clone <your-fork> electrolineras-mcp
cd electrolineras-mcp
uv sync
```

Or with `pip` (runtime only — dev tools live in a `uv` dependency-group, see [Development](#development)):

```bash
pip install -e .
```

Python 3.11+ is required.

## Run locally

```bash
uv run electrolineras-mcp
```

The server speaks MCP over stdio. To poke at it interactively, use the
[`mcp` CLI](https://github.com/modelcontextprotocol/inspector) or wire it into
an MCP host (see below).

## Environment variables

| Variable | Default | Notes |
|---|---|---|
| `ELECTROLINERAS_API_BASE_URL` | `https://electrolineras.co/api/v1` | Set to `http://localhost:3000/api/v1` for local dev. |
| `ELECTROLINERAS_TIMEOUT_SECONDS` | `20` | Per-request HTTP timeout. |
| `ELECTROLINERAS_STATISTICS_CONCURRENCY` | `5` | Max concurrent statistics requests in a bulk call (1–20). |

Copy `.env.example` → `.env` for local development.

## Claude Desktop config

Drop this into `~/Library/Application Support/Claude/claude_desktop_config.json`
(macOS) — replace the path with your absolute checkout path:

```json
{
  "mcpServers": {
    "electrolineras": {
      "command": "uv",
      "args": [
        "--directory",
        "/absolute/path/to/electrolineras-mcp",
        "run",
        "electrolineras-mcp"
      ],
      "env": {
        "ELECTROLINERAS_API_BASE_URL": "https://electrolineras.co/api/v1"
      }
    }
  }
}
```

## Example tool calls

### `find_stations_near_points`

A three-waypoint Bogotá → Ibagué → Cali road trip:

```json
{
  "points": [
    { "lat": 4.6097, "lng": -74.0817 },
    { "lat": 4.4389, "lng": -75.2322 },
    { "lat": 3.4516, "lng": -76.5320 }
  ],
  "limit_per_point": 5,
  "dedupe": true,
  "skip_sync": true
}
```

With `dedupe: true` (default), the result is a deduplicated `stations` array
plus a `perPoint` index telling you which input point each station matched.
With `dedupe: false`, you get per-point `results` arrays preserving the
input order.

### `get_station_occupation_statistics`

```json
{
  "station_ids": [1234, 5678, 9999]
}
```

Returns:

```json
{
  "statistics": [
    {
      "stationId": 1234,
      "stationName": "Terpel Calle 100",
      "stationCity": "Bogotá",
      "providerId": "terpel",
      "totalConnectors": 2,
      "windowStart": "...",
      "windowEnd": "...",
      "computedAt": "...",
      "slots": [ /* 168 entries: 7 days × 24 hours */ ]
    }
  ],
  "errors": [
    {
      "stationId": 9999,
      "statusCode": 404,
      "error": "Station not found"
    }
  ]
}
```

**Note on `occupationPct`**: it's a fraction in `[0, 1]`, not a percentage.
Multiply by 100 to display. `null` means there was no `available + charging`
signal for that slot. Denominator excludes faulted / unavailable / unknown.

## Development

```bash
uv sync                 # install runtime + dev dependencies
uv run pytest           # run the test suite
uv run ruff check .     # lint
uv run ruff format .    # format
uv run electrolineras-mcp   # run the MCP server on stdio
```

### Layout

```
electrolineras-mcp/
  pyproject.toml
  README.md
  .env.example
  src/electrolineras_mcp/
    __init__.py
    server.py     # MCP server + tool registration
    client.py    # async httpx wrapper around the API
    models.py    # Pydantic models for input validation + responses
    errors.py    # Custom exception hierarchy
    config.py    # pydantic-settings-based env config
  tests/
    test_client.py
    test_tools.py
```
