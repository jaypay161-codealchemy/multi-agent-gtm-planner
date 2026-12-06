"""Core async research tools for the Capstone MCP server.

Reusable across Scope 1 (n8n via MCP SSE) and Scope 2 (CrewAI).
Implements:
- serpapi_search: Web search via SerpAPI with caching, backoff, key rotation, and Evidence IDs.
- fetch_page_snapshot: Fetches and cleans web pages, persists timestamped snapshots.
- verify_links: Concurrent link verification to enforce 0% broken links KPI.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import re
import time
from typing import Any
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from cache import ResponseCache, make_evidence_id, utc_now_iso

logger = logging.getLogger("capstone_mcp.tools")

DEFAULT_USER_AGENT = (
    "CapstoneResearchBot/1.0 (+https://localhost/capstone-research; Python httpx)"
)

TOP_TIER_DOMAINS = {
    "gartner.com",
    "forrester.com",
    "mckinsey.com",
    "bain.com",
    "bcg.com",
    "hbr.org",
    "techcrunch.com",
    "reuters.com",
    "bloomberg.com",
    "wsj.com",
    "ft.com",
    "sec.gov",
    "statista.com",
    "g2.com",
    "capterra.com",
    "github.com",
    "arxiv.org",
    "nature.com",
    "ieee.org",
    "acm.org",
    "cncf.io",
}


def classify_source_tier(url: str) -> str:
    """Classify a source URL into primary, top_tier, or general."""
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]

    if host.endswith((".gov", ".edu")) or host in {"sec.gov", "arxiv.org"}:
        return "primary"
    for domain in TOP_TIER_DOMAINS:
        if host == domain or host.endswith(f".{domain}"):
            return "top_tier"
    if any(token in url.lower() for token in ("/pricing", "/docs", "/documentation", "/blog", "/customers")):
        return "primary"
    return "general"


def _get_serpapi_keys() -> list[str]:
    keys: list[str] = []
    primary = os.getenv("SERPAPI_API_KEY", "").strip()
    if primary and not primary.startswith("replace-with"):
        keys.append(primary)
    fallbacks = os.getenv("SERPAPI_FALLBACK_KEYS", "").strip()
    if fallbacks:
        for k in fallbacks.split(","):
            k = k.strip()
            if k and k not in keys:
                keys.append(k)
    return keys


def _is_mock_mode() -> bool:
    return os.getenv("MCP_MOCK_MODE", "false").strip().lower() in {"1", "true", "yes"}


async def _request_with_backoff(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    max_retries: int = 3,
    base_delay: float = 1.0,
) -> httpx.Response:
    """Execute an HTTP request with exponential backoff + jitter on 429/5xx/network errors."""
    last_exc: Exception | None = None
    for attempt in range(max_retries):
        try:
            resp = await client.request(method, url, params=params)
            if resp.status_code in {429, 500, 502, 503, 504} and attempt < max_retries - 1:
                delay = base_delay * (2**attempt) + random.uniform(0.1, 0.5)
                logger.warning(
                    "HTTP %s from %s (attempt %d/%d); retrying in %.2fs",
                    resp.status_code,
                    url,
                    attempt + 1,
                    max_retries,
                    delay,
                )
                await asyncio.sleep(delay)
                continue
            return resp
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
            if attempt < max_retries - 1:
                delay = base_delay * (2**attempt) + random.uniform(0.1, 0.5)
                logger.warning(
                    "Transport error for %s (%s, attempt %d/%d); retrying in %.2fs",
                    url,
                    exc,
                    attempt + 1,
                    max_retries,
                    delay,
                )
                await asyncio.sleep(delay)
            else:
                raise
    if last_exc:
        raise last_exc
    raise RuntimeError(f"Exhausted retries for {url}")


def _build_mock_serpapi_response(query: str, num_results: int) -> dict[str, Any]:
    """Deterministic mock response for offline unit and scenario tests."""
    now = utc_now_iso()
    slug = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-")[:40] or "market-research"
    mock_items = [
        {
            "title": f"Gartner Market Guide: {query} (2026)",
            "url": f"https://www.gartner.com/en/documents/{slug}-2026",
            "snippet": f"Enterprise adoption and vendor landscape overview for {query}, including pricing models and buyer criteria.",
            "position": 1,
        },
        {
            "title": f"Pricing & Feature Comparison for {query} — G2 Grid",
            "url": f"https://www.g2.com/categories/{slug}",
            "snippet": f"Verified user reviews, seat-based vs usage-based pricing tiers, and competitive benchmarks for {query}.",
            "position": 2,
        },
        {
            "title": f"Official Documentation & Pricing — Leading Vendor ({query})",
            "url": f"https://example.com/pricing/{slug}",
            "snippet": "Starter tier at $29/seat/mo, Pro tier at $79/seat/mo, and custom Enterprise SLAs with SOC 2 Type II.",
            "position": 3,
        },
    ][: max(1, min(num_results, 3))]

    citations = []
    for item in mock_items:
        citations.append(
            {
                "evidence_id": make_evidence_id(item["url"]),
                "title": item["title"],
                "url": item["url"],
                "domain": (urlparse(item["url"]).hostname or "").lower(),
                "snippet": item["snippet"],
                "position": item["position"],
                "source_tier": classify_source_tier(item["url"]),
                "retrieved_at": now,
            }
        )

    return {
        "tool": "serpapi_search",
        "query": query,
        "mock_mode": True,
        "cache_hit": False,
        "retrieved_at": now,
        "latency_ms": 5,
        "result_count": len(citations),
        "citations": citations,
    }


async def serpapi_search_impl(
    query: str,
    num_results: int = 8,
    gl: str = "us",
    hl: str = "en",
    force_refresh: bool = False,
    cache: ResponseCache | None = None,
) -> dict[str, Any]:
    """Query SerpAPI Google Search with caching, backoff, and structured Evidence IDs."""
    start = time.perf_counter()
    cache = cache or ResponseCache()
    num_results = max(1, min(int(num_results), 20))
    cache_payload = {"query": query.strip(), "num_results": num_results, "gl": gl, "hl": hl}

    if not force_refresh:
        cached = cache.get("serpapi_search", cache_payload)
        if cached is not None:
            result = dict(cached)
            result["cache_hit"] = True
            result["latency_ms"] = round((time.perf_counter() - start) * 1000, 2)
            return result

    if _is_mock_mode():
        mock_res = _build_mock_serpapi_response(query, num_results)
        cache.set("serpapi_search", cache_payload, mock_res)
        return mock_res

    keys = _get_serpapi_keys()
    if not keys:
        return {
            "tool": "serpapi_search",
            "query": query,
            "error": "SERPAPI_API_KEY is not configured. Set SERPAPI_API_KEY in .env or enable MCP_MOCK_MODE=true for offline testing.",
            "retrieved_at": utc_now_iso(),
            "cache_hit": False,
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
            "result_count": 0,
            "citations": [],
        }

    last_error = ""
    raw_json: dict[str, Any] | None = None

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(20.0),
        headers={"User-Agent": DEFAULT_USER_AGENT},
    ) as client:
        for idx, api_key in enumerate(keys):
            params = {
                "engine": "google",
                "q": query,
                "num": num_results,
                "gl": gl,
                "hl": hl,
                "api_key": api_key,
            }
            try:
                resp = await _request_with_backoff(
                    client, "GET", "https://serpapi.com/search.json", params=params
                )
                if resp.status_code == 200:
                    raw_json = resp.json()
                    break
                last_error = f"SerpAPI HTTP {resp.status_code}: {resp.text[:250]}"
                if resp.status_code in {401, 403, 429} and idx < len(keys) - 1:
                    logger.warning("Rotating to fallback SerpAPI key #%d after HTTP %s", idx + 2, resp.status_code)
                    continue
            except Exception as exc:
                last_error = str(exc)

    if raw_json is None:
        return {
            "tool": "serpapi_search",
            "query": query,
            "error": last_error or "Unknown SerpAPI error",
            "retrieved_at": utc_now_iso(),
            "cache_hit": False,
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
            "result_count": 0,
            "citations": [],
        }

    now = utc_now_iso()
    citations: list[dict[str, Any]] = []
    for item in raw_json.get("organic_results", [])[:num_results]:
        url = item.get("link") or ""
        if not url:
            continue
        citations.append(
            {
                "evidence_id": make_evidence_id(url),
                "title": item.get("title", ""),
                "url": url,
                "domain": (urlparse(url).hostname or "").lower(),
                "snippet": item.get("snippet", ""),
                "position": item.get("position"),
                "date": item.get("date"),
                "source_tier": classify_source_tier(url),
                "retrieved_at": now,
            }
        )

    result = {
        "tool": "serpapi_search",
        "query": query,
        "mock_mode": False,
        "cache_hit": False,
        "retrieved_at": now,
        "latency_ms": round((time.perf_counter() - start) * 1000, 2),
        "result_count": len(citations),
        "citations": citations,
    }
    cache.set("serpapi_search", cache_payload, result)
    return result


def _extract_clean_text(html: str) -> tuple[str, str, str]:
    """Return (title, meta_description, clean_body_text) from raw HTML."""
    soup = BeautifulSoup(html, "html.parser")
    title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
    meta_desc = ""
    meta_tag = soup.find("meta", attrs={"name": "description"}) or soup.find(
        "meta", attrs={"property": "og:description"}
    )
    if meta_tag and meta_tag.get("content"):
        meta_desc = str(meta_tag["content"]).strip()

    for tag in soup(["script", "style", "noscript", "svg", "iframe", "header", "footer", "nav"]):
        tag.decompose()

    text = soup.get_text(separator="\n")
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    clean_text = "\n".join(line for line in lines if line)
    return title, meta_desc, clean_text


async def fetch_page_snapshot_impl(
    url: str,
    max_chars: int = 8000,
    force_refresh: bool = False,
    cache: ResponseCache | None = None,
) -> dict[str, Any]:
    """Fetch a webpage, extract clean text, store a timestamped snapshot, and return structured JSON."""
    start = time.perf_counter()
    cache = cache or ResponseCache()
    max_chars = max(500, min(int(max_chars), 25000))
    evidence_id = make_evidence_id(url)
    cache_payload = {"url": url.strip(), "max_chars": max_chars}

    if not force_refresh:
        cached = cache.get("fetch_page_snapshot", cache_payload)
        if cached is not None:
            res = dict(cached)
            res["cache_hit"] = True
            res["latency_ms"] = round((time.perf_counter() - start) * 1000, 2)
            return res

    if _is_mock_mode():
        now = utc_now_iso()
        mock_text = (
            f"Mock snapshot for {url}. Pricing starts at $29/seat/mo (Starter), "
            "$79/seat/mo (Pro), and custom Enterprise plans with SOC 2 Type II compliance, "
            "SSO, and 99.95% SLA."
        )
        snapshot_path, content_sha256 = cache.save_snapshot(evidence_id, url, mock_text)
        res = {
            "tool": "fetch_page_snapshot",
            "evidence_id": evidence_id,
            "url": url,
            "final_url": url,
            "status_code": 200,
            "title": f"Mock Snapshot — {urlparse(url).hostname or 'example.com'}",
            "meta_description": "Mock page snapshot for offline testing.",
            "excerpt": mock_text[:max_chars],
            "word_count": len(mock_text.split()),
            "source_tier": classify_source_tier(url),
            "snapshot_path": snapshot_path,
            "content_sha256": content_sha256,
            "retrieved_at": now,
            "mock_mode": True,
            "cache_hit": False,
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
        }
        cache.set("fetch_page_snapshot", cache_payload, res)
        return res

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20.0),
            follow_redirects=True,
            headers={"User-Agent": DEFAULT_USER_AGENT},
        ) as client:
            resp = await _request_with_backoff(client, "GET", url)
    except Exception as exc:
        return {
            "tool": "fetch_page_snapshot",
            "evidence_id": evidence_id,
            "url": url,
            "error": str(exc),
            "status_code": None,
            "retrieved_at": utc_now_iso(),
            "cache_hit": False,
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
        }

    content_type = resp.headers.get("content-type", "").lower()
    if "html" in content_type or not content_type:
        title, meta_desc, clean_text = _extract_clean_text(resp.text)
    else:
        title, meta_desc, clean_text = "", "", resp.text[:max_chars]

    excerpt = clean_text[:max_chars]
    snapshot_path, content_sha256 = cache.save_snapshot(evidence_id, str(resp.url), clean_text)
    now = utc_now_iso()

    result = {
        "tool": "fetch_page_snapshot",
        "evidence_id": evidence_id,
        "url": url,
        "final_url": str(resp.url),
        "status_code": resp.status_code,
        "title": title,
        "meta_description": meta_desc,
        "excerpt": excerpt,
        "word_count": len(clean_text.split()),
        "source_tier": classify_source_tier(str(resp.url)),
        "snapshot_path": snapshot_path,
        "content_sha256": content_sha256,
        "retrieved_at": now,
        "mock_mode": False,
        "cache_hit": False,
        "latency_ms": round((time.perf_counter() - start) * 1000, 2),
    }
    if 200 <= resp.status_code < 400:
        cache.set("fetch_page_snapshot", cache_payload, result)
    return result


async def _check_single_url(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    start = time.perf_counter()
    evidence_id = make_evidence_id(url)
    try:
        resp = await client.head(url)
        if resp.status_code in {403, 405, 501}:
            resp = await client.get(url)
        is_valid = 200 <= resp.status_code < 400
        return {
            "evidence_id": evidence_id,
            "url": url,
            "final_url": str(resp.url),
            "status_code": resp.status_code,
            "is_valid": is_valid,
            "source_tier": classify_source_tier(str(resp.url)),
            "error": None if is_valid else f"HTTP {resp.status_code}",
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
        }
    except Exception as exc:
        return {
            "evidence_id": evidence_id,
            "url": url,
            "final_url": url,
            "status_code": None,
            "is_valid": False,
            "source_tier": classify_source_tier(url),
            "error": str(exc),
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
        }


async def verify_links_impl(
    urls: list[str],
    timeout_seconds: float = 10.0,
) -> dict[str, Any]:
    """Verify a list of URLs concurrently and report broken-link KPI metrics."""
    start = time.perf_counter()
    deduped = list(dict.fromkeys(u.strip() for u in urls if isinstance(u, str) and u.strip()))
    now = utc_now_iso()

    if _is_mock_mode():
        results = [
            {
                "evidence_id": make_evidence_id(u),
                "url": u,
                "final_url": u,
                "status_code": 200,
                "is_valid": True,
                "source_tier": classify_source_tier(u),
                "error": None,
                "latency_ms": 2.0,
            }
            for u in deduped
        ]
    else:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=True,
            headers={"User-Agent": DEFAULT_USER_AGENT},
        ) as client:
            results = await asyncio.gather(*(_check_single_url(client, u) for u in deduped))

    total = len(results)
    valid_count = sum(1 for r in results if r["is_valid"])
    broken_count = total - valid_count
    broken_rate = round((broken_count / total), 4) if total else 0.0

    return {
        "tool": "verify_links",
        "verified_at": now,
        "mock_mode": _is_mock_mode(),
        "total": total,
        "valid_count": valid_count,
        "broken_count": broken_count,
        "broken_rate": broken_rate,
        "kpi_zero_broken_links_passed": broken_count == 0,
        "latency_ms": round((time.perf_counter() - start) * 1000, 2),
        "results": list(results),
    }
