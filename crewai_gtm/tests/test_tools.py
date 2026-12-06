"""Unit tests for MCP + SerpAPI research tools, retries, caching, and deterministic EV IDs."""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx

from crewai_gtm.config import Settings
from crewai_gtm.logging_utils import make_evidence_id, retry_sync_with_backoff
from crewai_gtm.tools.mcp_client import EvidenceLedger, MCPResearchClient
from crewai_gtm.tools.research_tools import build_research_tools


def test_make_evidence_id_matches_scope1_format() -> None:
    ev1 = make_evidence_id("https://www.datadoghq.com/pricing/")
    ev2 = make_evidence_id("  HTTPS://WWW.DATADOGHQ.COM/PRICING/ ")
    assert ev1 == ev2
    assert re.match(r"^EV-[A-F0-9]{8}$", ev1)


def test_retry_sync_with_backoff_recovers_on_transient_failure() -> None:
    attempts = {"count": 0}
    sleeps: list[float] = []

    def flaky() -> str:
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise TimeoutError("transient rate limit")
        return "recovered"

    result = retry_sync_with_backoff(
        flaky,
        operation="flaky_test",
        max_retries=3,
        base_delay=0.1,
        retry_exceptions=(TimeoutError,),
        sleep_fn=sleeps.append,
    )
    assert result == "recovered"
    assert attempts["count"] == 3
    assert len(sleeps) == 2
    assert sleeps[1] > sleeps[0] * 0.5  # exponential growth


def test_mcp_client_rest_transport_with_retry_on_429(tmp_path: Path) -> None:
    call_counter = {"serpapi": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok", "tools": ["serpapi_search"]})
        if request.url.path == "/api/tools/serpapi_search":
            call_counter["serpapi"] += 1
            if call_counter["serpapi"] == 1:
                return httpx.Response(429, json={"error": "rate limited"})
            url = "https://www.datadoghq.com/pricing/"
            return httpx.Response(
                200,
                json={
                    "tool": "serpapi_search",
                    "query": "Datadog pricing",
                    "cache_hit": False,
                    "retrieved_at": "2026-12-06T12:00:00Z",
                    "citations": [
                        {
                            "evidence_id": make_evidence_id(url),
                            "title": "Datadog Pricing",
                            "url": url,
                            "source_tier": "primary",
                            "snippet": "Infrastructure Pro starts at $15/host/mo",
                            "retrieved_at": "2026-12-06T12:00:00Z",
                        }
                    ],
                },
            )
        if request.url.path == "/api/tools/verify_links":
            body = json.loads(request.content.decode("utf-8"))
            urls = body["urls"]
            return httpx.Response(
                200,
                json={
                    "tool": "verify_links",
                    "total": len(urls),
                    "valid_count": len(urls),
                    "broken_count": 0,
                    "kpi_zero_broken_links_passed": True,
                    "results": [
                        {
                            "evidence_id": make_evidence_id(u),
                            "url": u,
                            "is_valid": True,
                            "status_code": 200,
                        }
                        for u in urls
                    ],
                },
            )
        return httpx.Response(404)

    settings = Settings(
        cache_dir=tmp_path / "cache",
        outputs_dir=tmp_path / "outputs",
        mcp_base_url="http://localhost:8000",
        mcp_sse_url="http://localhost:8000/sse",
        retry_base_delay_seconds=0.01,
    )
    ledger = EvidenceLedger()
    client = MCPResearchClient(
        settings=settings,
        mock_mode=False,
        prefer_sse=False,
        ledger=ledger,
        http_transport=httpx.MockTransport(handler),
    )

    health = client.health_check()
    assert health["status"] == "ok"

    search_res = client.serpapi_search("Datadog pricing", num_results=3)
    assert call_counter["serpapi"] == 2
    assert len(search_res["citations"]) == 1
    ev_id = search_res["citations"][0]["evidence_id"]
    assert ev_id in ledger.citations_by_id

    verify_res = client.verify_links(["https://www.datadoghq.com/pricing/"])
    assert verify_res["broken_count"] == 0
    assert verify_res["kpi_zero_broken_links_passed"] is True
    assert ledger.verified_urls["https://www.datadoghq.com/pricing/"] is True


def test_crewai_research_tools_wrappers_mock_mode(tmp_path: Path) -> None:
    settings = Settings(cache_dir=tmp_path / "cache", outputs_dir=tmp_path / "outputs")
    client = MCPResearchClient(settings=settings, mock_mode=True)
    tools = build_research_tools(client)
    assert [t.name for t in tools] == ["serpapi_search", "fetch_page_snapshot", "verify_links"]

    search_tool, snap_tool, verify_tool = tools
    s_json = json.loads(search_tool._run(query="Datadog vs Grafana Cloud pricing", num_results=3))
    assert s_json["result_count"] >= 2
    first_url = s_json["citations"][0]["url"]

    snap_json = json.loads(snap_tool._run(url=first_url, max_chars=1500))
    assert snap_json["status_code"] == 200
    assert Path(snap_json["snapshot_path"]).exists()

    v_json = json.loads(verify_tool._run(urls=[c["url"] for c in s_json["citations"]]))
    assert v_json["broken_count"] == 0
    assert v_json["kpi_zero_broken_links_passed"] is True


def test_direct_serpapi_fallback_and_cache(tmp_path: Path) -> None:
    hits = {"serpapi": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "localhost":
            raise httpx.ConnectError("MCP offline")
        if request.url.host == "serpapi.com":
            hits["serpapi"] += 1
            return httpx.Response(
                200,
                json={
                    "organic_results": [
                        {
                            "position": 1,
                            "title": "New Relic Pricing",
                            "link": "https://newrelic.com/pricing",
                            "snippet": "$99-$349/user/mo + $0.30/GB",
                        }
                    ]
                },
            )
        return httpx.Response(404)

    settings = Settings(
        cache_dir=tmp_path / "cache",
        outputs_dir=tmp_path / "outputs",
        serpapi_api_key="test-serpapi-key",
        max_retries=1,
        retry_base_delay_seconds=0.01,
    )
    client = MCPResearchClient(
        settings=settings,
        mock_mode=False,
        prefer_sse=False,
        http_transport=httpx.MockTransport(handler),
    )

    first = client.serpapi_search("New Relic pricing", num_results=3)
    assert first["transport"] == "direct_serpapi"
    assert first["cache_hit"] is False
    assert first["citations"][0]["source_tier"] == "primary"

    second = client.serpapi_search("New Relic pricing", num_results=3)
    assert second["cache_hit"] is True
    assert hits["serpapi"] == 1
