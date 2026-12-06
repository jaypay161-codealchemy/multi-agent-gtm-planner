"""Pydantic data models for CrewAI Flows state, evidence citations, telemetry, and validation."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator


class ProjectBrief(BaseModel):
    """Structured input project brief matching n8n/fixtures/scenario_brief_saas.json."""

    product_name: str = "Untitled Product"
    product_summary: str = ""
    target_market: str = "B2B SaaS"
    competitors: list[str] = Field(default_factory=list)
    research_questions: list[str] = Field(default_factory=list)
    pricing_hypothesis: str = "TBD"
    launch_horizon: str = "90 days (30/60/90-day phased rollout)"

    @field_validator("competitors", mode="before")
    @classmethod
    def _coerce_competitors(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            return [item.strip() for item in v.split(",") if item.strip()]
        if isinstance(v, list):
            return [str(item).strip() for item in v if str(item).strip()]
        return []

    @field_validator("research_questions", mode="before")
    @classmethod
    def _coerce_questions(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            return [line.strip() for line in v.splitlines() if line.strip()]
        if isinstance(v, list):
            return [str(item).strip() for item in v if str(item).strip()]
        return []


class ResearchQuestionItem(BaseModel):
    id: str
    question: str


class ResearchPlan(BaseModel):
    """Head Planner structured output."""

    research_questions: list[ResearchQuestionItem] = Field(default_factory=list)
    search_queries: list[str] = Field(default_factory=list)
    competitors: list[str] = Field(default_factory=list)
    scope_boundaries: list[str] = Field(default_factory=list)
    doc_outline: list[str] = Field(default_factory=list)


class EvidenceItem(BaseModel):
    """Verified citation record with deterministic EV-XXXXXXXX evidence ID."""

    evidence_id: str
    rq_id: str = "RQ1"
    claim: str
    url: str
    source_tier: str = "general"
    retrieved_at: str = ""
    verified: bool = True
    title: str = ""


class LinkVerificationSummary(BaseModel):
    total: int = 0
    valid_count: int = 0
    broken_count: int = 0


class ResearchOutput(BaseModel):
    """Research Agent structured JSON output."""

    evidence_items: list[EvidenceItem] = Field(default_factory=list)
    link_verification_summary: LinkVerificationSummary = Field(
        default_factory=LinkVerificationSummary
    )
    uncovered_questions: list[str] = Field(default_factory=list)


class CitationAudit(BaseModel):
    """Automated anti-hallucination and source-quality KPI audit."""

    total_evidence_items: int = 0
    uncited_claims_flagged: int = 0
    source_quality_ratio: float = 0.0
    kpi_source_quality_passed: bool = False
    broken_links: int = 0
    kpi_zero_broken_links_passed: bool = True
    research_question_coverage: float = 0.0
    kpi_coverage_ge_90pct: bool = False


class StageTelemetry(BaseModel):
    """Per-agent stage latency, token, and cost telemetry matching Scope 1."""

    stage: str
    completed_at_iso: str
    latency_ms: int
    estimated_tokens: int
    estimated_cost_usd: float
    actual_tokens: int | None = None
    evidence_count: int | None = None
    uncited_claims_flagged: int | None = None
    source_quality_ratio: float | None = None
    broken_links: int | None = None


class RunTelemetry(BaseModel):
    """End-to-end telemetry record aligned with Scope 1 schema."""

    run_id: str
    framework: str = "crewai"
    started_at_iso: str
    started_at_ms: int
    budget_cap_usd: float = 1.0
    max_tokens_per_call: int = 2048
    model: str = "openai/gpt-4.1-mini"
    stages: list[StageTelemetry] = Field(default_factory=list)
    total_estimated_tokens: int = 0
    total_estimated_cost_usd: float = 0.0
    total_latency_ms: int = 0
    total_latency_minutes: float = 0.0
    kpi_latency_under_15m: bool = True
    kpi_within_budget: bool = True
    scope1_baseline_comparison: dict[str, Any] = Field(default_factory=dict)


class FormattingDriftAudit(BaseModel):
    """Post-write validation audit matching Scope 1's formatting_drift_audit schema."""

    zero_raw_markdown_drift: bool = True
    drift_violations: list[str] = Field(default_factory=list)
    native_headings_count: int = 0
    native_tables_count: int = 0
    native_links_count: int = 0
    expected_evidence_ids_count: int = 0
    missing_evidence_ids: list[str] = Field(default_factory=list)
    all_evidence_ids_intact: bool = True
    expected_urls_count: int = 0
    missing_links: list[str] = Field(default_factory=list)
    all_links_intact: bool = True
    missing_sections: list[str] = Field(default_factory=list)
    all_sections_intact: bool = True


class DocsExportResult(BaseModel):
    """Google Docs + PDF export and post-write validation result."""

    mode: str = "local_only"  # "google_docs" | "local_only" | "mock_google_docs"
    doc_title: str = ""
    document_id: str = ""
    google_doc_url: str = ""
    html_path: str = ""
    pdf_exported: bool = False
    pdf_path: str = ""
    formatting_valid: bool = True
    formatting_drift_audit: FormattingDriftAudit = Field(default_factory=FormattingDriftAudit)
    warning: str | None = None


class GTMFlowState(BaseModel):
    """Explicit typed state handed off across all CrewAI Flow stages."""

    run_id: str = ""
    output_dir: str = ""
    brief: ProjectBrief = Field(default_factory=ProjectBrief)

    # Stage 1: Head Planner
    research_plan_raw: str = ""
    research_plan: ResearchPlan = Field(default_factory=ResearchPlan)

    # Stage 2: Research Agent
    research_output_raw: str = ""
    research_output: ResearchOutput = Field(default_factory=ResearchOutput)
    citation_audit: CitationAudit = Field(default_factory=CitationAudit)

    # Stage 3: Analyst Agent
    analyst_markdown: str = ""
    competitor_table_markdown: str = ""
    pricing_matrix_markdown: str = ""
    swot_4p_7p_markdown: str = ""

    # Stage 4: Strategy Agent
    strategy_markdown: str = ""

    # Stage 5: Document Assembly, Google Docs Export & Post-Write Validation
    doc_title: str = ""
    doc_html: str = ""
    expected_evidence_ids: list[str] = Field(default_factory=list)
    expected_urls: list[str] = Field(default_factory=list)
    docs_export: DocsExportResult = Field(default_factory=DocsExportResult)

    # Cross-cutting Telemetry & Artifact Registry
    telemetry: dict[str, Any] = Field(default_factory=dict)
    saved_artifacts: dict[str, str] = Field(default_factory=dict)
    kpi_summary: dict[str, Any] = Field(default_factory=dict)
    status: str = "initialized"
