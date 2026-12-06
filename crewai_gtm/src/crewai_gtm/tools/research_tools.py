"""CrewAI BaseTool wrappers connecting Research Agent to FastMCP (http://localhost:8000) & SerpAPI."""

from __future__ import annotations

import json
from typing import Any

from crewai.tools import BaseTool
from pydantic import BaseModel, Field

from crewai_gtm.tools.mcp_client import MCPResearchClient


class SerpApiSearchInput(BaseModel):
    query: str = Field(..., description="Targeted web search query for market or competitor research.")
    num_results: int = Field(
        default=6,
        ge=1,
        le=15,
        description="Number of organic results to return (default 6).",
    )
    gl: str = Field(default="us", description="Google country code (default 'us').")
    hl: str = Field(default="en", description="Google language code (default 'en').")


class FetchPageSnapshotInput(BaseModel):
    url: str = Field(..., description="Exact HTTP/HTTPS URL to fetch and snapshot.")
    max_chars: int = Field(
        default=2500,
        ge=500,
        le=8000,
        description="Maximum extracted characters to return (keep concise, default 2500).",
    )


class VerifyLinksInput(BaseModel):
    urls: list[str] = Field(
        ...,
        description="List of all citation URLs to verify concurrently for 0% broken links.",
    )
    timeout_seconds: float = Field(
        default=10.0,
        ge=2.0,
        le=30.0,
        description="Per-URL timeout in seconds.",
    )


class MCPSerpApiSearchTool(BaseTool):
    """Search Google via local FastMCP server (`serpapi_search`) with Evidence IDs and caching."""

    name: str = "serpapi_search"
    description: str = (
        "Search the web via the local FastMCP server (SerpAPI) and return cached, timestamped JSON "
        "citations with deterministic EV-XXXXXXXX Evidence IDs and source_tier classifications."
    )
    args_schema: type[BaseModel] = SerpApiSearchInput
    client: Any = Field(exclude=True)

    def _run(
        self,
        query: str,
        num_results: int = 6,
        gl: str = "us",
        hl: str = "en",
    ) -> str:
        result = self.client.serpapi_search(
            query=query,
            num_results=num_results,
            gl=gl,
            hl=hl,
        )
        return json.dumps(result, ensure_ascii=False)


class MCPFetchPageSnapshotTool(BaseTool):
    """Fetch and persist a timestamped webpage snapshot via local FastMCP (`fetch_page_snapshot`)."""

    name: str = "fetch_page_snapshot"
    description: str = (
        "Fetch a primary or top-tier webpage via local FastMCP, persist a timestamped snapshot with "
        "SHA-256 hash, and return clean text + deterministic EV-XXXXXXXX Evidence ID."
    )
    args_schema: type[BaseModel] = FetchPageSnapshotInput
    client: Any = Field(exclude=True)

    def _run(self, url: str, max_chars: int = 6000) -> str:
        result = self.client.fetch_page_snapshot(url=url, max_chars=max_chars)
        return json.dumps(result, ensure_ascii=False)


class MCPVerifyLinksTool(BaseTool):
    """Verify all citation URLs concurrently via local FastMCP (`verify_links`) for 0% broken links."""

    name: str = "verify_links"
    description: str = (
        "Verify a list of citation URLs concurrently via local FastMCP and report valid_count, "
        "broken_count, and kpi_zero_broken_links_passed. Mandatory before finalizing research."
    )
    args_schema: type[BaseModel] = VerifyLinksInput
    client: Any = Field(exclude=True)

    def _run(self, urls: list[str], timeout_seconds: float = 10.0) -> str:
        result = self.client.verify_links(urls=urls, timeout_seconds=timeout_seconds)
        return json.dumps(result, ensure_ascii=False)


def build_research_tools(client: MCPResearchClient) -> list[BaseTool]:
    """Instantiate the 3 MCP-backed CrewAI tools for the Research Agent."""
    return [
        MCPSerpApiSearchTool(client=client),
        MCPFetchPageSnapshotTool(client=client),
        MCPVerifyLinksTool(client=client),
    ]
