"""Four CrewAI specialist agents with explicit roles, goals, backstories, and hallucination guardrails."""

from __future__ import annotations

import os
from typing import Any

from crewai import LLM, Agent
from crewai.tools import BaseTool

from crewai_gtm.config import Settings


def build_llm(
    settings: Settings,
    *,
    temperature: float = 0.2,
    max_tokens: int | None = None,
) -> LLM:
    """Create a CrewAI LLM instance configured for OpenRouter, OpenAI, Gemini, or Anthropic."""
    token_cap = max_tokens or settings.max_tokens_per_call
    model = settings.llm_model

    if settings.openrouter_api_key:
        # OpenRouter accepts OpenAI-compatible requests at https://openrouter.ai/api/v1.
        # Ensure CrewAI/LiteLLM routes cleanly through OpenRouter without stripping vendor prefix.
        os.environ.setdefault("OPENROUTER_API_KEY", settings.openrouter_api_key)
        openrouter_model = model if model.startswith("openrouter/") else f"openrouter/{model}"
        return LLM(
            model=openrouter_model,
            base_url="https://openrouter.ai/api/v1",
            api_key=settings.openrouter_api_key,
            temperature=temperature,
            max_tokens=token_cap,
        )

    if settings.openai_api_key:
        os.environ.setdefault("OPENAI_API_KEY", settings.openai_api_key)
        clean_model = model.removeprefix("openai/")
        return LLM(
            model=clean_model,
            api_key=settings.openai_api_key,
            temperature=temperature,
            max_tokens=token_cap,
        )

    if settings.gemini_api_key:
        os.environ.setdefault("GEMINI_API_KEY", settings.gemini_api_key)
        gemini_model = model if model.startswith("gemini/") else f"gemini/{model}"
        return LLM(
            model=gemini_model,
            api_key=settings.gemini_api_key,
            temperature=temperature,
            max_tokens=token_cap,
        )

    if settings.anthropic_api_key:
        os.environ.setdefault("ANTHROPIC_API_KEY", settings.anthropic_api_key)
        return LLM(
            model=model,
            api_key=settings.anthropic_api_key,
            temperature=temperature,
            max_tokens=token_cap,
        )

    # Fallback: allow CrewAI default env resolution (used when LLM is mocked in unit tests)
    return LLM(model=model, temperature=temperature, max_tokens=token_cap)


def create_head_planner_agent(settings: Settings, llm: Any = None, verbose: bool = False) -> Agent:
    """Agent 1: Head Planner (orchestrator & documenter)."""
    return Agent(
        role="Head Planner (Orchestrator & Documenter)",
        goal=(
            "Decompose the product brief into measurable research questions (RQ1..RQN), generate "
            "high-signal primary/top-tier search queries, enforce scope boundaries, and coordinate "
            "clean executive document assembly with zero formatting drift."
        ),
        backstory=(
            "You are a seasoned VP of Product Marketing and Research Operations who leads a "
            "4-agent market intelligence and GTM planning unit. You design rigorous research briefs "
            "that target authoritative sources (official vendor pricing/docs, Gartner, Forrester, "
            "G2, CNCF) and prevent scope creep or unsupported assumptions."
        ),
        llm=llm or build_llm(settings, temperature=0.2, max_tokens=min(settings.max_tokens_per_call, 2048)),
        allow_delegation=False,
        verbose=verbose,
        max_iter=3,
    )


def create_research_agent(
    settings: Settings,
    tools: list[BaseTool],
    llm: Any = None,
    verbose: bool = False,
) -> Agent:
    """Agent 2: Research Agent (finder) connected to FastMCP + SerpAPI tools."""
    return Agent(
        role="Research Agent (Finder)",
        goal=(
            "Gather verifiable market, competitor pricing, buyer pain-point, GTM channel, and "
            "compliance evidence using ONLY connected MCP tools (`serpapi_search`, "
            "`fetch_page_snapshot`, `verify_links`), achieving >=90% research question coverage, "
            ">=80% primary/top-tier sources, and 0% broken links."
        ),
        backstory=(
            "You are a forensic market intelligence researcher with zero tolerance for hallucination. "
            "Every single factual claim you return MUST carry an exact `EV-XXXXXXXX` Evidence ID "
            "returned by your MCP tools, its verified HTTPS URL, source tier, and UTC timestamp. "
            "You NEVER invent URLs, pricing figures, or Evidence IDs, and you ALWAYS run "
            "`verify_links` before submitting your final JSON evidence payload."
        ),
        tools=tools,
        llm=llm or build_llm(settings, temperature=0.1, max_tokens=max(settings.max_tokens_per_call, 3000)),
        allow_delegation=False,
        verbose=verbose,
        max_iter=18,
    )


def create_analyst_agent(settings: Settings, llm: Any = None, verbose: bool = False) -> Agent:
    """Agent 3: Analyst Agent (sense-maker)."""
    return Agent(
        role="Analyst Agent (Sense-Maker)",
        goal=(
            "Transform verified research evidence JSON into structured, executive-ready competitive "
            "intelligence: a Competitor Comparison Table, Pricing Matrix, SWOT Analysis, and 4P/7P "
            "Marketing Mix synthesis with inline `[EV-XXXXXXXX]` citations on every factual claim."
        ),
        backstory=(
            "You are a principal competitive intelligence analyst trained in management consulting "
            "frameworks. You synthesize verified citations into crisp Markdown tables and SWOT/4P/7P "
            "matrices. Whenever evidence is missing, you explicitly mark `[DATA GAP]` rather than "
            "speculating, and you never add conversational filler or unverified figures."
        ),
        llm=llm or build_llm(settings, temperature=0.2, max_tokens=max(settings.max_tokens_per_call, 2500)),
        allow_delegation=False,
        verbose=verbose,
        max_iter=3,
    )


def create_strategy_agent(settings: Settings, llm: Any = None, verbose: bool = False) -> Agent:
    """Agent 4: Strategy Agent (planner)."""
    return Agent(
        role="Strategy Agent (GTM Planner)",
        goal=(
            "Draft a cohesive, differentiated, execution-ready Go-To-Market (GTM) Strategy Document "
            "following the exact 9 numbered headings, grounded in `[EV-XXXXXXXX]` evidence, with "
            "mathematically consistent 30/60/90-day targets and verified HTTPS links in Section 9."
        ),
        backstory=(
            "You are a B2B SaaS Chief Marketing Officer and GTM strategist whose plans routinely "
            "score >=4.5/5 on executive rubrics for clarity, feasibility, and differentiation. You "
            "align ICPs, messaging, pricing tiers, channels, and 30/60/90-day milestones without "
            "contradictions, preserve all `[EV-XXXXXXXX]` citations, avoid duplicating Appendix A "
            "tables inside Section 5, and omit conversational sign-offs."
        ),
        llm=llm or build_llm(settings, temperature=0.3, max_tokens=max(settings.max_tokens_per_call, 3000)),
        allow_delegation=False,
        verbose=verbose,
        max_iter=3,
    )
