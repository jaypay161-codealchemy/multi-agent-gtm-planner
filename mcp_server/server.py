"""Capstone Project — Lightweight Python FastMCP Research Server.

Exposes:
- MCP SSE endpoint:   GET  /sse  (and POST /messages/)  <-- wired to n8n MCP Client Tool
- Health check:       GET  /health
- REST tool tester:   POST /api/tools/{tool_name}       <-- convenient curl testing
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from mcp.server.fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

from cache import ResponseCache, utc_now_iso
from tools import fetch_page_snapshot_impl, serpapi_search_impl, verify_links_impl

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("capstone_mcp.server")

HOST = os.getenv("MCP_HOST", "0.0.0.0")
PORT = int(os.getenv("MCP_PORT", "8000"))

cache = ResponseCache()
mcp = FastMCP("capstone-research-mcp", host=HOST, port=PORT)


@mcp.tool()
async def serpapi_search(
    query: str,
    num_results: int = 8,
    gl: str = "us",
    hl: str = "en",
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Search Google via SerpAPI and return cached, timestamped JSON citations with Evidence IDs."""
    return await serpapi_search_impl(
        query=query,
        num_results=num_results,
        gl=gl,
        hl=hl,
        force_refresh=force_refresh,
        cache=cache,
    )


@mcp.tool()
async def fetch_page_snapshot(
    url: str,
    max_chars: int = 8000,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Fetch a webpage, store a timestamped snapshot on disk, and return clean text + Evidence ID."""
    return await fetch_page_snapshot_impl(
        url=url,
        max_chars=max_chars,
        force_refresh=force_refresh,
        cache=cache,
    )


@mcp.tool()
async def verify_links(
    urls: list[str],
    timeout_seconds: float = 10.0,
) -> dict[str, Any]:
    """Verify a list of citation URLs concurrently and report broken-link KPI status."""
    return await verify_links_impl(urls=urls, timeout_seconds=timeout_seconds)


@mcp.custom_route("/health", methods=["GET"])
async def health_check(_request: Request) -> JSONResponse:
    return JSONResponse(
        {
            "status": "ok",
            "service": "capstone-research-mcp",
            "timestamp": utc_now_iso(),
            "transport": "sse",
            "sse_endpoint": "/sse",
            "mock_mode": os.getenv("MCP_MOCK_MODE", "false").lower() in {"1", "true", "yes"},
            "tools": ["serpapi_search", "fetch_page_snapshot", "verify_links"],
        }
    )


@mcp.custom_route("/api/tools/{tool_name}", methods=["POST"])
async def rest_tool_bridge(request: Request) -> JSONResponse:
    """Direct HTTP JSON endpoint for quick curl smoke testing of MCP tools."""
    tool_name = request.path_params.get("tool_name", "")
    try:
        body = await request.json()
        if not isinstance(body, dict):
            return JSONResponse({"error": "Request body must be a JSON object."}, status_code=400)
    except json.JSONDecodeError:
        return JSONResponse({"error": "Invalid JSON body."}, status_code=400)

    if tool_name == "serpapi_search":
        if "query" not in body:
            return JSONResponse({"error": "Missing required field: 'query'"}, status_code=400)
        result = await serpapi_search(**body)
        return JSONResponse(result)

    if tool_name == "fetch_page_snapshot":
        if "url" not in body:
            return JSONResponse({"error": "Missing required field: 'url'"}, status_code=400)
        result = await fetch_page_snapshot(**body)
        return JSONResponse(result)

    if tool_name == "verify_links":
        if "urls" not in body or not isinstance(body["urls"], list):
            return JSONResponse({"error": "Missing required field: 'urls' (list)"}, status_code=400)
        result = await verify_links(**body)
        return JSONResponse(result)

    return JSONResponse(
        {
            "error": f"Unknown tool '{tool_name}'",
            "available_tools": ["serpapi_search", "fetch_page_snapshot", "verify_links"],
        },
        status_code=404,
    )


if __name__ == "__main__":
    logger.info("Starting Capstone FastMCP server on %s:%s (SSE at /sse)", HOST, PORT)
    mcp.run(transport="sse")
