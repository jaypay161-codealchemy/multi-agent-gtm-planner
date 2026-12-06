"""Unit tests for the Capstone MCP research tools (offline mock mode)."""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cache import ResponseCache, make_evidence_id  # noqa: E402
from tools import (  # noqa: E402
    fetch_page_snapshot_impl,
    serpapi_search_impl,
    verify_links_impl,
)


def test_evidence_id_deterministic() -> None:
    id1 = make_evidence_id("https://Example.com/Pricing")
    id2 = make_evidence_id("https://example.com/pricing")
    assert id1 == id2
    assert id1.startswith("EV-")
    assert len(id1) == 11


def test_serpapi_search_mock_and_cache() -> None:
    os.environ["MCP_MOCK_MODE"] = "true"
    with tempfile.TemporaryDirectory() as tmp:
        cache = ResponseCache(cache_dir=tmp, ttl_seconds=3600)
        first = asyncio.run(serpapi_search_impl("AI observability SaaS pricing", cache=cache))
        assert first["mock_mode"] is True
        assert first["cache_hit"] is False
        assert first["result_count"] >= 1
        assert all(c["evidence_id"].startswith("EV-") for c in first["citations"])
        assert all("retrieved_at" in c for c in first["citations"])

        second = asyncio.run(serpapi_search_impl("AI observability SaaS pricing", cache=cache))
        assert second["cache_hit"] is True
        assert second["citations"] == first["citations"]


def test_fetch_page_snapshot_mock_and_disk_persistence() -> None:
    os.environ["MCP_MOCK_MODE"] = "true"
    with tempfile.TemporaryDirectory() as tmp:
        cache = ResponseCache(cache_dir=tmp, ttl_seconds=3600)
        res = asyncio.run(
            fetch_page_snapshot_impl("https://example.com/pricing/ai-ops", cache=cache)
        )
        assert res["evidence_id"].startswith("EV-")
        assert res["status_code"] == 200
        assert Path(res["snapshot_path"]).exists()
        assert len(res["content_sha256"]) == 64


def test_verify_links_mock() -> None:
    os.environ["MCP_MOCK_MODE"] = "true"
    urls = ["https://www.gartner.com", "https://www.g2.com", "https://www.gartner.com"]
    res = asyncio.run(verify_links_impl(urls))
    assert res["total"] == 2  # deduplicated
    assert res["broken_count"] == 0
    assert res["kpi_zero_broken_links_passed"] is True


if __name__ == "__main__":
    test_evidence_id_deterministic()
    test_serpapi_search_mock_and_cache()
    test_fetch_page_snapshot_mock_and_disk_persistence()
    test_verify_links_mock()
    print("All MCP tool unit tests passed!")
