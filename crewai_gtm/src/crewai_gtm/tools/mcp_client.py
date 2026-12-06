"""MCP SSE + REST client for http://localhost:8000 with direct SerpAPI fallback, caching, and retries."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from crewai_gtm.config import Settings
from crewai_gtm.logging_utils import (
    log_event,
    make_evidence_id,
    retry_async_with_backoff,
    utc_now_iso,
)

DEFAULT_USER_AGENT = "CapstoneCrewAIResearchBot/1.0 (+https://localhost/capstone-research)"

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
    """Classify a source URL into primary, top_tier, or general (matching mcp_server/tools.py)."""
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]

    if host.endswith((".gov", ".edu")) or host in {"sec.gov", "arxiv.org"}:
        return "primary"
    for domain in TOP_TIER_DOMAINS:
        if host == domain or host.endswith(f".{domain}"):
            return "top_tier"
    if any(
        token in url.lower()
        for token in ("/pricing", "/docs", "/documentation", "/blog", "/customers", "/security", "/compliance")
    ):
        return "primary"
    return "general"


class EvidenceLedger:
    """In-memory run-scoped ledger of all tool-returned Evidence IDs and verified URLs."""

    def __init__(self) -> None:
        self.citations_by_id: dict[str, dict[str, Any]] = {}
        self.verified_urls: dict[str, bool] = {}
        self.tool_call_log: list[dict[str, Any]] = []

    def record_tool_call(self, tool_name: str, args: dict[str, Any], result: dict[str, Any]) -> None:
        self.tool_call_log.append(
            {
                "timestamp": utc_now_iso(),
                "tool": tool_name,
                "args": args,
                "cache_hit": result.get("cache_hit", False),
                "latency_ms": result.get("latency_ms"),
                "error": result.get("error"),
            }
        )
        if tool_name == "serpapi_search":
            for item in result.get("citations", []) or []:
                ev_id = str(item.get("evidence_id", "")).upper()
                if ev_id:
                    self.citations_by_id[ev_id] = item
        elif tool_name == "fetch_page_snapshot":
            ev_id = str(result.get("evidence_id", "")).upper()
            if ev_id and not result.get("error"):
                self.citations_by_id[ev_id] = {
                    "evidence_id": ev_id,
                    "title": result.get("title", ""),
                    "url": result.get("final_url") or result.get("url", ""),
                    "source_tier": result.get("source_tier", "general"),
                    "retrieved_at": result.get("retrieved_at", utc_now_iso()),
                }
        elif tool_name == "verify_links":
            for row in result.get("results", []) or []:
                url = str(row.get("url", "")).strip()
                if url:
                    self.verified_urls[url] = bool(row.get("is_valid", False))


class LocalFileCache:
    """Simple TTL file cache used for direct fallback mode when MCP server is offline."""

    def __init__(self, cache_dir: Path, ttl_seconds: int = 86400) -> None:
        self.cache_dir = cache_dir
        self.responses_dir = cache_dir / "responses"
        self.snapshots_dir = cache_dir / "snapshots"
        self.responses_dir.mkdir(parents=True, exist_ok=True)
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self.ttl_seconds = ttl_seconds

    @staticmethod
    def _key_hash(namespace: str, payload: dict[str, Any]) -> str:
        raw = json.dumps({"ns": namespace, "payload": payload}, sort_keys=True, ensure_ascii=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get(self, namespace: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        path = self.responses_dir / f"{namespace}_{self._key_hash(namespace, payload)}.json"
        if not path.exists():
            return None
        try:
            wrapper = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if (time.time() - float(wrapper.get("stored_at_epoch", 0))) > self.ttl_seconds:
            return None
        data = wrapper.get("data")
        return data if isinstance(data, dict) else None

    def set(self, namespace: str, payload: dict[str, Any], data: dict[str, Any]) -> None:
        path = self.responses_dir / f"{namespace}_{self._key_hash(namespace, payload)}.json"
        wrapper = {
            "stored_at_epoch": time.time(),
            "stored_at_utc": utc_now_iso(),
            "namespace": namespace,
            "data": data,
        }
        path.write_text(json.dumps(wrapper, indent=2, ensure_ascii=False), encoding="utf-8")

    def save_snapshot(self, evidence_id: str, url: str, text_content: str) -> tuple[str, str]:
        content_hash = hashlib.sha256(text_content.encode("utf-8")).hexdigest()
        stamp = utc_now_iso().replace("-", "").replace(":", "")
        path = self.snapshots_dir / f"{evidence_id}_{stamp}_{content_hash[:8]}.txt"
        header = (
            f"# Evidence ID: {evidence_id}\n"
            f"# URL: {url}\n"
            f"# Captured At (UTC): {utc_now_iso()}\n"
            f"# SHA-256: {content_hash}\n\n"
        )
        path.write_text(header + text_content, encoding="utf-8")
        return str(path), content_hash


class MCPResearchClient:
    """Connects Research Agent to local FastMCP (SSE -> REST bridge -> direct SerpAPI fallback)."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        mock_mode: bool | None = None,
        prefer_sse: bool = True,
        ledger: EvidenceLedger | None = None,
        logger: logging.Logger | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings or Settings.from_env()
        self.mock_mode = self.settings.mcp_mock_mode if mock_mode is None else mock_mode
        self.prefer_sse = prefer_sse
        self.ledger = ledger or EvidenceLedger()
        self.logger = logger or logging.getLogger("crewai_gtm.mcp_client")
        self.http_transport = http_transport
        self.cache = LocalFileCache(self.settings.cache_dir)

    def _run_sync(self, coro: Any) -> Any:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            import concurrent.futures

            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(asyncio.run, coro).result()
        return asyncio.run(coro)

    def health_check(self) -> dict[str, Any]:
        """Check local FastMCP server `/health` endpoint."""
        return self._run_sync(self.health_check_async())

    async def health_check_async(self) -> dict[str, Any]:
        if self.mock_mode:
            return {
                "status": "ok",
                "service": "capstone-research-mcp",
                "mock_mode": True,
                "tools": ["serpapi_search", "fetch_page_snapshot", "verify_links"],
            }
        url = f"{self.settings.mcp_base_url}/health"
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(5.0), transport=self.http_transport
            ) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                return resp.json()
        except Exception as exc:
            return {"status": "unreachable", "url": url, "error": str(exc)}

    async def _call_mcp_sse(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Call a tool on the FastMCP server via the official MCP SSE transport."""
        from mcp import ClientSession
        from mcp.client.sse import sse_client

        async with sse_client(
            url=self.settings.mcp_sse_url,
            timeout=10.0,
            sse_read_timeout=30.0,
        ) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                call_result = await session.call_tool(tool_name, arguments)
                for block in call_result.content:
                    text = getattr(block, "text", None)
                    if text:
                        parsed = json.loads(text)
                        if isinstance(parsed, dict):
                            parsed.setdefault("transport", "mcp_sse")
                            return parsed
                raise RuntimeError(f"Empty MCP SSE response for tool '{tool_name}'")

    async def _call_mcp_rest(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Call the FastMCP server REST bridge (`POST /api/tools/{tool_name}`)."""
        endpoint = f"{self.settings.mcp_base_url}/api/tools/{tool_name}"

        async def _do_post() -> dict[str, Any]:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(25.0),
                headers={"User-Agent": DEFAULT_USER_AGENT},
                transport=self.http_transport,
            ) as client:
                resp = await client.post(endpoint, json=arguments)
                if resp.status_code in {429, 500, 502, 503, 504}:
                    raise httpx.HTTPStatusError(
                        f"MCP HTTP {resp.status_code}", request=resp.request, response=resp
                    )
                resp.raise_for_status()
                data = resp.json()
                if isinstance(data, dict):
                    data.setdefault("transport", "mcp_rest")
                    return data
                raise RuntimeError(f"Unexpected non-dict MCP REST response from {endpoint}")

        return await retry_async_with_backoff(
            _do_post,
            operation=f"mcp_rest:{tool_name}",
            max_retries=self.settings.max_retries,
            base_delay=self.settings.retry_base_delay_seconds,
            retry_exceptions=(httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError),
            logger=self.logger,
        )

    async def _invoke_mcp_with_fallback(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        direct_fallback: Any,
    ) -> dict[str, Any]:
        """Try MCP SSE -> MCP REST bridge -> direct local fallback."""
        if self.prefer_sse and self.http_transport is None:
            try:
                return await self._call_mcp_sse(tool_name, arguments)
            except Exception as sse_exc:
                log_event(
                    self.logger,
                    f"MCP SSE unavailable for '{tool_name}', falling back to MCP REST bridge",
                    level=logging.DEBUG,
                    tool=tool_name,
                    sse_error=str(sse_exc),
                )

        try:
            return await self._call_mcp_rest(tool_name, arguments)
        except Exception as rest_exc:
            log_event(
                self.logger,
                f"Local FastMCP server unreachable for '{tool_name}'; invoking direct fallback",
                level=logging.WARNING,
                tool=tool_name,
                mcp_url=self.settings.mcp_base_url,
                error=str(rest_exc),
            )
            return await direct_fallback()

    def _mock_serpapi_search(self, query: str, num_results: int) -> dict[str, Any]:
        """Deterministic high-quality mock evidence matching PulseOps / generic SaaS briefs."""
        now = utc_now_iso()
        q_lower = query.lower()

        curated_bank = [
            {
                "keywords": ("datadog", "pricing", "host", "apm", "observability"),
                "title": "Datadog Pricing — Infrastructure, APM, Containers & Logs",
                "url": "https://www.datadoghq.com/pricing/",
                "snippet": "Datadog Infrastructure Pro starts at $15/host/mo, APM starts at $31/host/mo, and Log Management charges $0.10/GB ingested plus $1.70/million indexed events.",
            },
            {
                "keywords": ("dynatrace", "pricing", "kubernetes", "dps"),
                "title": "Dynatrace Platform Subscription Pricing",
                "url": "https://www.dynatrace.com/pricing/",
                "snippet": "Dynatrace charges hourly per GiB-hour for Full-Stack Monitoring ($0.08/GiB-hr), Infrastructure ($0.04/GiB-hr), and Kubernetes pod monitoring ($0.002/pod-hr).",
            },
            {
                "keywords": ("new relic", "seat", "pricing", "user", "ingest"),
                "title": "New Relic Pricing — Usage-Based Data & User Seats",
                "url": "https://newrelic.com/pricing",
                "snippet": "New Relic offers 100 GB/mo free ingest then $0.30-$0.50/GB plus per-user full-platform seat fees starting at $99-$349/user/mo on Pro and Enterprise tiers.",
            },
            {
                "keywords": ("grafana", "cloud", "pricing", "prometheus", "loki"),
                "title": "Grafana Cloud Pricing — Metrics, Logs, Traces & Active Users",
                "url": "https://grafana.com/products/cloud/pricing/",
                "snippet": "Grafana Cloud Pro starts at $19/mo base with $6.50 per 1,000 active Prometheus series, $0.50/GB logs, and $8/active user/mo.",
            },
            {
                "keywords": ("bill shock", "complaint", "cardinality", "cost", "vantage", "g2"),
                "title": "Datadog vs Grafana Cloud Cost & Mid-Market Bill Shock Analysis",
                "url": "https://www.vantage.sh/blog/datadog-vs-grafana-cost",
                "snippet": "Mid-market DevOps teams cite unpredictable custom-metric cardinality charges, log volume spikes, and multi-meter add-ons as the #1 observability complaint.",
            },
            {
                "keywords": ("compliance", "soc 2", "iso", "hipaa", "security", "enterprise"),
                "title": "Enterprise Observability Security & Compliance Standards (SOC 2 Type II, ISO 27001, HIPAA)",
                "url": "https://grafana.com/docs/grafana-cloud/security/compliance/",
                "snippet": "Enterprise SaaS security reviews require SOC 2 Type II attestation, ISO 27001 certification, GDPR DPA, and HIPAA BAA for regulated workloads.",
            },
            {
                "keywords": ("channel", "devops", "sre", "gtm", "plg", "cncf", "community"),
                "title": "CNCF Cloud Native DevOps Buyer & GTM Channel Benchmark",
                "url": "https://www.cncf.io/reports/cloud-native-survey/",
                "snippet": "DevOps and SRE teams adopt cloud-native observability fastest via self-serve free trials, OpenTelemetry/Helm quickstarts, technical benchmarks, and AWS/GCP Marketplace offers.",
            },
        ]

        scored = []
        for entry in curated_bank:
            score = sum(1 for kw in entry["keywords"] if kw in q_lower)
            scored.append((score, entry))
        scored.sort(key=lambda pair: pair[0], reverse=True)

        selected = [entry for score, entry in scored if score > 0][:num_results]
        if len(selected) < min(3, num_results):
            slug = re.sub(r"[^a-z0-9]+", "-", q_lower).strip("-")[:36] or "market-research"
            extras = [
                {
                    "title": f"Gartner Market Guide: {query} (2026)",
                    "url": f"https://www.gartner.com/en/documents/{slug}-2026",
                    "snippet": f"Enterprise adoption and competitive vendor benchmarks for {query}.",
                },
                {
                    "title": f"G2 Category Grid: {query}",
                    "url": f"https://www.g2.com/categories/{slug}",
                    "snippet": f"Verified mid-market buyer reviews and pricing feedback for {query}.",
                },
            ]
            for item in extras:
                if len(selected) >= min(3, num_results):
                    break
                selected.append(item)

        citations = [
            {
                "evidence_id": make_evidence_id(item["url"]),
                "title": item["title"],
                "url": item["url"],
                "domain": (urlparse(item["url"]).hostname or "").lower(),
                "snippet": item["snippet"],
                "position": idx + 1,
                "source_tier": classify_source_tier(item["url"]),
                "retrieved_at": now,
            }
            for idx, item in enumerate(selected[:num_results])
        ]
        return {
            "tool": "serpapi_search",
            "transport": "mock",
            "query": query,
            "mock_mode": True,
            "cache_hit": False,
            "retrieved_at": now,
            "latency_ms": 4.0,
            "result_count": len(citations),
            "citations": citations,
        }

    async def _direct_serpapi_search(
        self, query: str, num_results: int, gl: str, hl: str, force_refresh: bool
    ) -> dict[str, Any]:
        """Direct SerpAPI fallback with local TTL cache, backoff, and key rotation."""
        start = time.perf_counter()
        cache_payload = {"query": query.strip(), "num_results": num_results, "gl": gl, "hl": hl}
        if not force_refresh:
            cached = self.cache.get("serpapi_search", cache_payload)
            if cached is not None:
                res = dict(cached)
                res["cache_hit"] = True
                res["latency_ms"] = round((time.perf_counter() - start) * 1000, 2)
                return res

        keys = [k for k in [self.settings.serpapi_api_key, *self.settings.serpapi_fallback_keys] if k]
        if not keys:
            return {
                "tool": "serpapi_search",
                "transport": "direct_serpapi",
                "query": query,
                "error": "Local MCP server unreachable and SERPAPI_API_KEY is not configured.",
                "retrieved_at": utc_now_iso(),
                "cache_hit": False,
                "latency_ms": round((time.perf_counter() - start) * 1000, 2),
                "result_count": 0,
                "citations": [],
            }

        raw_json: dict[str, Any] | None = None
        last_error = ""
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20.0),
            headers={"User-Agent": DEFAULT_USER_AGENT},
            transport=self.http_transport,
        ) as client:
            for api_key in keys:
                params = {
                    "engine": "google",
                    "q": query,
                    "num": num_results,
                    "gl": gl,
                    "hl": hl,
                    "api_key": api_key,
                }

                async def _fetch(req_params: dict[str, Any] = params) -> httpx.Response:
                    resp = await client.get("https://serpapi.com/search.json", params=req_params)
                    if resp.status_code in {429, 500, 502, 503, 504}:
                        raise httpx.HTTPStatusError(
                            f"SerpAPI HTTP {resp.status_code}",
                            request=resp.request,
                            response=resp,
                        )
                    return resp

                try:
                    resp = await retry_async_with_backoff(
                        _fetch,
                        operation="direct_serpapi_search",
                        max_retries=self.settings.max_retries,
                        base_delay=self.settings.retry_base_delay_seconds,
                        retry_exceptions=(
                            httpx.TimeoutException,
                            httpx.TransportError,
                            httpx.HTTPStatusError,
                        ),
                        logger=self.logger,
                    )
                    if resp.status_code == 200:
                        raw_json = resp.json()
                        break
                    last_error = f"SerpAPI HTTP {resp.status_code}: {resp.text[:200]}"
                except Exception as exc:
                    last_error = str(exc)

        if raw_json is None:
            return {
                "tool": "serpapi_search",
                "transport": "direct_serpapi",
                "query": query,
                "error": last_error or "Unknown SerpAPI error",
                "retrieved_at": utc_now_iso(),
                "cache_hit": False,
                "latency_ms": round((time.perf_counter() - start) * 1000, 2),
                "result_count": 0,
                "citations": [],
            }

        now = utc_now_iso()
        citations = []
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
                    "source_tier": classify_source_tier(url),
                    "retrieved_at": now,
                }
            )
        result = {
            "tool": "serpapi_search",
            "transport": "direct_serpapi",
            "query": query,
            "mock_mode": False,
            "cache_hit": False,
            "retrieved_at": now,
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
            "result_count": len(citations),
            "citations": citations,
        }
        self.cache.set("serpapi_search", cache_payload, result)
        return result

    async def _direct_fetch_page_snapshot(
        self, url: str, max_chars: int, force_refresh: bool
    ) -> dict[str, Any]:
        start = time.perf_counter()
        evidence_id = make_evidence_id(url)
        cache_payload = {"url": url.strip(), "max_chars": max_chars}
        if not force_refresh:
            cached = self.cache.get("fetch_page_snapshot", cache_payload)
            if cached is not None:
                res = dict(cached)
                res["cache_hit"] = True
                res["latency_ms"] = round((time.perf_counter() - start) * 1000, 2)
                return res

        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(20.0),
                follow_redirects=True,
                headers={"User-Agent": DEFAULT_USER_AGENT},
                transport=self.http_transport,
            ) as client:

                async def _get() -> httpx.Response:
                    resp = await client.get(url)
                    if resp.status_code in {429, 500, 502, 503, 504}:
                        raise httpx.HTTPStatusError(
                            f"HTTP {resp.status_code}", request=resp.request, response=resp
                        )
                    return resp

                resp = await retry_async_with_backoff(
                    _get,
                    operation="direct_fetch_page_snapshot",
                    max_retries=self.settings.max_retries,
                    base_delay=self.settings.retry_base_delay_seconds,
                    retry_exceptions=(
                        httpx.TimeoutException,
                        httpx.TransportError,
                        httpx.HTTPStatusError,
                    ),
                    logger=self.logger,
                )
        except Exception as exc:
            return {
                "tool": "fetch_page_snapshot",
                "transport": "direct_http",
                "evidence_id": evidence_id,
                "url": url,
                "error": str(exc),
                "status_code": None,
                "retrieved_at": utc_now_iso(),
                "cache_hit": False,
                "latency_ms": round((time.perf_counter() - start) * 1000, 2),
            }

        soup = BeautifulSoup(resp.text, "html.parser")
        title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
        for tag in soup(["script", "style", "noscript", "svg", "iframe", "header", "footer", "nav"]):
            tag.decompose()
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in soup.get_text("\n").splitlines()]
        clean_text = "\n".join(ln for ln in lines if ln)
        snapshot_path, content_sha256 = self.cache.save_snapshot(evidence_id, str(resp.url), clean_text)
        result = {
            "tool": "fetch_page_snapshot",
            "transport": "direct_http",
            "evidence_id": evidence_id,
            "url": url,
            "final_url": str(resp.url),
            "status_code": resp.status_code,
            "title": title,
            "excerpt": clean_text[:max_chars],
            "word_count": len(clean_text.split()),
            "source_tier": classify_source_tier(str(resp.url)),
            "snapshot_path": snapshot_path,
            "content_sha256": content_sha256,
            "retrieved_at": utc_now_iso(),
            "mock_mode": False,
            "cache_hit": False,
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
        }
        if 200 <= resp.status_code < 400:
            self.cache.set("fetch_page_snapshot", cache_payload, result)
        return result

    async def _direct_verify_links(self, urls: list[str], timeout_seconds: float) -> dict[str, Any]:
        start = time.perf_counter()
        deduped = list(dict.fromkeys(u.strip() for u in urls if isinstance(u, str) and u.strip()))

        async def _check(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
            t0 = time.perf_counter()
            ev_id = make_evidence_id(url)
            try:
                resp = await client.head(url)
                if resp.status_code in {403, 405, 501}:
                    resp = await client.get(url)
                valid = 200 <= resp.status_code < 400
                return {
                    "evidence_id": ev_id,
                    "url": url,
                    "final_url": str(resp.url),
                    "status_code": resp.status_code,
                    "is_valid": valid,
                    "source_tier": classify_source_tier(str(resp.url)),
                    "error": None if valid else f"HTTP {resp.status_code}",
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
                }
            except Exception as exc:
                return {
                    "evidence_id": ev_id,
                    "url": url,
                    "final_url": url,
                    "status_code": None,
                    "is_valid": False,
                    "source_tier": classify_source_tier(url),
                    "error": str(exc),
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
                }

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=True,
            headers={"User-Agent": DEFAULT_USER_AGENT},
            transport=self.http_transport,
        ) as client:
            results = list(await asyncio.gather(*(_check(client, u) for u in deduped)))

        total = len(results)
        valid_count = sum(1 for r in results if r["is_valid"])
        broken_count = total - valid_count
        return {
            "tool": "verify_links",
            "transport": "direct_http",
            "verified_at": utc_now_iso(),
            "mock_mode": False,
            "total": total,
            "valid_count": valid_count,
            "broken_count": broken_count,
            "broken_rate": round(broken_count / total, 4) if total else 0.0,
            "kpi_zero_broken_links_passed": broken_count == 0,
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
            "results": results,
        }

    async def serpapi_search_async(
        self,
        query: str,
        num_results: int = 6,
        gl: str = "us",
        hl: str = "en",
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        num_results = max(1, min(int(num_results), 20))
        args = {
            "query": query,
            "num_results": num_results,
            "gl": gl,
            "hl": hl,
            "force_refresh": force_refresh,
        }
        if self.mock_mode:
            result = self._mock_serpapi_search(query, num_results)
        else:
            result = await self._invoke_mcp_with_fallback(
                "serpapi_search",
                args,
                lambda: self._direct_serpapi_search(query, num_results, gl, hl, force_refresh),
            )
        self.ledger.record_tool_call("serpapi_search", args, result)
        return result

    def serpapi_search(
        self,
        query: str,
        num_results: int = 6,
        gl: str = "us",
        hl: str = "en",
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        return self._run_sync(
            self.serpapi_search_async(
                query=query,
                num_results=num_results,
                gl=gl,
                hl=hl,
                force_refresh=force_refresh,
            )
        )

    async def fetch_page_snapshot_async(
        self,
        url: str,
        max_chars: int = 6000,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        max_chars = max(500, min(int(max_chars), 25000))
        args = {"url": url, "max_chars": max_chars, "force_refresh": force_refresh}
        if self.mock_mode:
            ev_id = make_evidence_id(url)
            now = utc_now_iso()
            excerpt = (
                f"Verified mock page snapshot for {url}. Covers mid-market cloud observability "
                "host, container, APM, and log pricing tiers, custom-metric bill shock complaints, "
                "and SOC 2 Type II / ISO 27001 / HIPAA enterprise security certifications."
            )
            snapshot_path, sha = self.cache.save_snapshot(ev_id, url, excerpt)
            result = {
                "tool": "fetch_page_snapshot",
                "transport": "mock",
                "evidence_id": ev_id,
                "url": url,
                "final_url": url,
                "status_code": 200,
                "title": f"Snapshot — {urlparse(url).hostname or 'source'}",
                "excerpt": excerpt[:max_chars],
                "word_count": len(excerpt.split()),
                "source_tier": classify_source_tier(url),
                "snapshot_path": snapshot_path,
                "content_sha256": sha,
                "retrieved_at": now,
                "mock_mode": True,
                "cache_hit": False,
                "latency_ms": 3.0,
            }
        else:
            result = await self._invoke_mcp_with_fallback(
                "fetch_page_snapshot",
                args,
                lambda: self._direct_fetch_page_snapshot(url, max_chars, force_refresh),
            )
        self.ledger.record_tool_call("fetch_page_snapshot", args, result)
        return result

    def fetch_page_snapshot(
        self,
        url: str,
        max_chars: int = 6000,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        return self._run_sync(
            self.fetch_page_snapshot_async(
                url=url, max_chars=max_chars, force_refresh=force_refresh
            )
        )

    async def verify_links_async(
        self, urls: list[str], timeout_seconds: float = 10.0
    ) -> dict[str, Any]:
        deduped = list(dict.fromkeys(u.strip() for u in urls if isinstance(u, str) and u.strip()))
        args = {"urls": deduped, "timeout_seconds": timeout_seconds}
        if self.mock_mode:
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
            result = {
                "tool": "verify_links",
                "transport": "mock",
                "verified_at": utc_now_iso(),
                "mock_mode": True,
                "total": len(results),
                "valid_count": len(results),
                "broken_count": 0,
                "broken_rate": 0.0,
                "kpi_zero_broken_links_passed": True,
                "latency_ms": 2.5,
                "results": results,
            }
        else:
            result = await self._invoke_mcp_with_fallback(
                "verify_links",
                args,
                lambda: self._direct_verify_links(deduped, timeout_seconds),
            )
        self.ledger.record_tool_call("verify_links", args, result)
        return result

    def verify_links(self, urls: list[str], timeout_seconds: float = 10.0) -> dict[str, Any]:
        return self._run_sync(
            self.verify_links_async(urls=urls, timeout_seconds=timeout_seconds)
        )
