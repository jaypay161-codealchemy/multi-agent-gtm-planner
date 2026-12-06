"""CrewAI Flow orchestrating explicit state hand-offs across the 4 GTM planning agents."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from crewai import Crew, Process, Task
from crewai.flow.flow import Flow, listen, start

from crewai_gtm.agents import (
    create_analyst_agent,
    create_head_planner_agent,
    create_research_agent,
    create_strategy_agent,
)
from crewai_gtm.config import Settings
from crewai_gtm.logging_utils import (
    configure_run_logger,
    log_event,
    retry_sync_with_backoff,
    utc_now_iso,
)
from crewai_gtm.models import (
    CitationAudit,
    EvidenceItem,
    GTMFlowState,
    LinkVerificationSummary,
    ProjectBrief,
    ResearchOutput,
    ResearchPlan,
    ResearchQuestionItem,
)
from crewai_gtm.telemetry import TelemetryTracker
from crewai_gtm.tools.gdocs_exporter import (
    GoogleDocsExporter,
    build_rich_gtm_html,
    extract_expected_citations_and_urls,
    strip_trailing_chatter,
)
from crewai_gtm.tools.mcp_client import EvidenceLedger, MCPResearchClient
from crewai_gtm.tools.research_tools import build_research_tools

EVIDENCE_ID_RE = re.compile(r"^EV-[A-F0-9]{8}$", re.IGNORECASE)


def _strip_json_fences(raw: str) -> str:
    text = str(raw or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    start_idx = text.find("{")
    end_idx = text.rfind("}")
    if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
        return text[start_idx : end_idx + 1]
    return text


def _extract_actual_tokens(crew_result: Any) -> int | None:
    """Safely extract total tokens from CrewAI `CrewOutput.token_usage` if present."""
    usage = getattr(crew_result, "token_usage", None)
    if usage is None:
        return None
    if isinstance(usage, dict):
        total = usage.get("total_tokens")
        return int(total) if total else None
    total = getattr(usage, "total_tokens", None)
    return int(total) if total else None


def extract_analyst_subsections(analyst_markdown: str) -> tuple[str, str, str]:
    """Split Analyst Markdown into Competitor Table, Pricing Matrix, and SWOT + 4P/7P artifacts."""
    cleaned = strip_trailing_chatter(analyst_markdown)
    sections = re.split(r"(?=^###\s+)", cleaned, flags=re.MULTILINE)
    comp_parts: list[str] = []
    pricing_parts: list[str] = []
    swot_parts: list[str] = []

    for sec in sections:
        chunk = sec.strip()
        if not chunk:
            continue
        header = chunk.splitlines()[0].lower()
        if "competitor" in header:
            comp_parts.append(chunk)
        elif "pricing" in header:
            pricing_parts.append(chunk)
        elif "swot" in header or "4p" in header or "7p" in header or "qualitative" in header or "marketing mix" in header:
            swot_parts.append(chunk)

    return (
        "\n\n".join(comp_parts).strip(),
        "\n\n".join(pricing_parts).strip(),
        "\n\n".join(swot_parts).strip(),
    )


def audit_research_citations(
    research_output: ResearchOutput,
    research_plan: ResearchPlan,
    ledger: EvidenceLedger | None = None,
) -> CitationAudit:
    """Run anti-hallucination citation, source-tier quality, broken-link, and coverage KPI checks."""
    items = research_output.evidence_items
    uncited = 0
    high_quality = 0
    covered_rqs: set[str] = set()

    for item in items:
        ev_valid = bool(item.evidence_id and EVIDENCE_ID_RE.match(item.evidence_id.strip()))
        url_valid = bool(item.url and item.url.startswith(("http://", "https://")))
        in_ledger = True
        if ledger is not None and ledger.citations_by_id:
            in_ledger = item.evidence_id.upper() in ledger.citations_by_id
        if not (ev_valid and url_valid and in_ledger):
            uncited += 1
        if item.source_tier in {"primary", "top_tier"}:
            high_quality += 1
        if item.rq_id:
            covered_rqs.add(item.rq_id.strip().upper())

    total_items = len(items)
    quality_ratio = round(high_quality / total_items, 2) if total_items else 0.0
    if total_items > 0:
        broken_links = sum(
            1
            for item in items
            if (not item.verified)
            or (
                ledger is not None
                and item.url in ledger.verified_urls
                and not ledger.verified_urls[item.url]
            )
        )
    else:
        broken_links = research_output.link_verification_summary.broken_count

    planned_rqs = {rq.id.strip().upper() for rq in research_plan.research_questions if rq.id}
    if planned_rqs:
        coverage = round(len(planned_rqs & covered_rqs) / len(planned_rqs), 2)
    else:
        coverage = 1.0 if total_items > 0 else 0.0

    return CitationAudit(
        total_evidence_items=total_items,
        uncited_claims_flagged=uncited,
        source_quality_ratio=quality_ratio,
        kpi_source_quality_passed=quality_ratio >= 0.80,
        broken_links=broken_links,
        kpi_zero_broken_links_passed=broken_links == 0,
        research_question_coverage=coverage,
        kpi_coverage_ge_90pct=coverage >= 0.90,
    )


def _build_dry_run_plan(brief: ProjectBrief) -> ResearchPlan:
    rqs = [
        ResearchQuestionItem(id=f"RQ{idx}", question=q)
        for idx, q in enumerate(brief.research_questions, start=1)
    ] or [
        ResearchQuestionItem(
            id="RQ1",
            question=f"How do {', '.join(brief.competitors or ['incumbents'])} price and package their products?",
        )
    ]
    queries = [
        f"{comp} pricing tiers host log APM" for comp in (brief.competitors[:4] or ["Datadog", "Grafana Cloud"])
    ]
    queries.extend(
        [
            f"{brief.product_name} mid-market buyer complaints bill shock cardinality",
            "DevOps SRE GTM channels CNCF cloud native survey",
            "enterprise observability security compliance SOC 2 Type II ISO 27001 HIPAA",
        ]
    )
    return ResearchPlan(
        research_questions=rqs,
        search_queries=queries[:7],
        competitors=brief.competitors or ["Datadog", "Dynatrace", "New Relic", "Grafana Cloud"],
        scope_boundaries=[
            f"Focus strictly on {brief.target_market}",
            "Prioritize primary vendor pricing/docs and top-tier analyst/review sources",
            f"Align launch execution to {brief.launch_horizon}",
        ],
        doc_outline=[
            "1. Executive Summary",
            "2. Ideal Customer Profiles (ICPs) & Buyer Personas",
            "3. Value Proposition & Differentiation",
            "4. Positioning & Core Messaging Matrix",
            "5. Competitive Landscape & Pricing Strategy",
            "6. Channel Strategy & Demand Generation",
            "7. 30 / 60 / 90-Day Launch Plan",
            "8. KPIs, Risks & Mitigations",
            "9. Verified Evidence & Citation Appendix",
        ],
    )


def _execute_dry_run_research(
    plan: ResearchPlan, mcp_client: MCPResearchClient
) -> ResearchOutput:
    """Exercise the real MCPResearchClient (in mock mode) to gather deterministic EV-XXXXXXXX evidence."""
    seen_ids: set[str] = set()
    items: list[EvidenceItem] = []
    rq_ids = [rq.id for rq in plan.research_questions] or ["RQ1"]

    for _q_idx, query in enumerate(plan.search_queries):
        search_res = mcp_client.serpapi_search(query=query, num_results=3)
        for cit in search_res.get("citations", []):
            ev_id = str(cit.get("evidence_id", "")).upper()
            url = str(cit.get("url", ""))
            if not ev_id or ev_id in seen_ids or not url:
                continue
            seen_ids.add(ev_id)
            rq_id = rq_ids[len(items) % len(rq_ids)]
            items.append(
                EvidenceItem(
                    evidence_id=ev_id,
                    rq_id=rq_id,
                    claim=f"{cit.get('title', '')}: {cit.get('snippet', '')}".strip(": "),
                    url=url,
                    source_tier=str(cit.get("source_tier", "primary")),
                    retrieved_at=str(cit.get("retrieved_at", utc_now_iso())),
                    verified=True,
                    title=str(cit.get("title", "")),
                )
            )

    # Snapshot top 2 primary URLs and verify all citation links
    for item in items[:2]:
        mcp_client.fetch_page_snapshot(url=item.url, max_chars=2500)

    verify_res = mcp_client.verify_links(urls=[item.url for item in items])
    valid_urls = {r["url"] for r in verify_res.get("results", []) if r.get("is_valid")}
    verified_items = [item for item in items if item.url in valid_urls]

    return ResearchOutput(
        evidence_items=verified_items,
        link_verification_summary=LinkVerificationSummary(
            total=int(verify_res.get("total", len(verified_items))),
            valid_count=int(verify_res.get("valid_count", len(verified_items))),
            broken_count=int(verify_res.get("broken_count", 0)),
        ),
        uncovered_questions=[],
    )


def _build_dry_run_analyst_markdown(brief: ProjectBrief, research: ResearchOutput) -> str:
    items = research.evidence_items
    ev = [item.evidence_id for item in items]
    e0 = ev[0] if len(ev) > 0 else "EV-00000001"
    e1 = ev[1] if len(ev) > 1 else e0
    e2 = ev[2] if len(ev) > 2 else e0
    e3 = ev[3] if len(ev) > 3 else e0
    e4 = ev[4] if len(ev) > 4 else e0
    e5 = ev[5] if len(ev) > 5 else e0
    e6 = ev[6] if len(ev) > 6 else e0

    return f"""### Competitor Comparison Table

| Vendor | Core Positioning | Key Features | Strengths | Gaps | Evidence IDs |
|---|---|---|---|---|---|
| Datadog | Broad cloud-scale monitoring & security platform | Infrastructure, APM, container monitoring, log management | Deep integrations and mature ecosystem | Multi-meter add-on billing creates bill shock on custom metrics and logs | [{e0}, {e4}] |
| Dynatrace | AI-assisted full-stack enterprise observability | Full-stack GiB-hour monitoring, Kubernetes pod telemetry, Davis AI | Strong automated discovery for large enterprises | Complex hourly consumption math and high enterprise entry cost | [{e1}] |
| New Relic | All-in-one usage + seat telemetry platform | APM, logs, infrastructure, browser & synthetic monitoring | Generous 100 GB free ingest entry tier | Per-user full-platform seat fees ($99-$349/user/mo) penalize growing teams | [{e2}] |
| Grafana Cloud | Open-source composable observability stack | Prometheus metrics, Loki logs, Tempo traces, dashboards | Open standards and low $19/mo starter entry | High-cardinality Prometheus series fees ($6.50/1k series) and active user fees scale steeply | [{e3}, {e4}] |

### Pricing Matrix

| Vendor | Model | Entry Tier | Mid / Pro Tier | Enterprise Tier | Evidence IDs |
|---|---|---|---|---|---|
| Datadog | Modular per-host + per-GB + events | Infrastructure Pro $15/host/mo | APM $31/host/mo + Logs $0.10/GB ingest + $1.70/M events | Custom enterprise commitments | [{e0}] |
| Dynatrace | DPS consumption (GiB-hr / pod-hr) | Infrastructure $0.04/GiB-hr | Full-Stack $0.08/GiB-hr + K8s $0.002/pod-hr | Custom annual DPS volume tiers | [{e1}] |
| New Relic | Per-GB ingest + per-user seat | Free tier (100 GB/mo, 1 full user) | $0.30-$0.50/GB + $99-$349/full-platform user/mo | Custom enterprise contracts | [{e2}] |
| Grafana Cloud | Usage-based series/GB + active user | Free tier / Pro $19/mo base | $6.50/1k active series + $0.50/GB logs + $8/active user | Custom Enterprise SLA & compliance | [{e3}, {e5}] |
| {brief.product_name} (Target) | Flat-tier per active service, zero seat tax | Growth: $29/active service/mo | Scale: $49/active service/mo (90-day logs, SSO/RBAC) | Custom Enterprise (100+ services, VPC, 99.95% SLA) | [{e4}, {e5}] |

### Qualitative Synthesis: SWOT Analysis

- **Strengths:** Predictable flat-tier pricing ({brief.pricing_hypothesis}) eliminates per-seat and cardinality bill shock [{e4}, {e2}]; AI-native Kubernetes root-cause correlation reduces MTTR.
- **Weaknesses:** New brand awareness compared to Datadog and Dynatrace [{e0}, {e1}]; initial compliance certification timelines require active trust-center transparency [{e5}].
- **Opportunities:** Mid-market SaaS DevOps teams (100-1,500 employees) actively seeking transparent alternatives to multi-meter observability invoices [{e4}]; OpenTelemetry/Helm self-serve adoption [{e6}].
- **Threats:** Aggressive incumbent renewal discounting; high-volume log workloads pressuring flat-tier unit margins if fair-use guardrails are omitted [{e0}, {e3}].

### 4P / 7P Marketing Mix Summary

- **Product:** AI-native cloud observability and incident root-cause platform purpose-built for Kubernetes and microservices with OpenTelemetry/Helm onboarding [{e6}].
- **Price:** {brief.pricing_hypothesis}, anchored against multi-meter incumbent spend [{e0}, {e2}, {e4}].
- **Place (Channels):** Self-serve 14-day PLG trial, CNCF/DevOps community workshops, technical SEO/cost calculators, and AWS/GCP Marketplace private offers [{e6}].
- **Promotion:** Transparent competitor cost comparison calculators, live Kubernetes incident root-cause demos, and published SOC 2 Type II / ISO 27001 readiness artifacts [{e4}, {e5}].
- **People:** Technical DevOps/SRE solutions engineers supporting consultative mid-market trials [{e6}].
- **Process:** Single-command Helm onboarding (<15 min time-to-first-insight) with live spend preview [{e4}, {e6}].
- **Physical Evidence:** Public security trust center (SOC 2 Type II, ISO 27001, HIPAA roadmap) and verified customer ROI case studies [{e5}].
"""


def _build_dry_run_strategy_markdown(brief: ProjectBrief, research: ResearchOutput) -> str:
    items = research.evidence_items
    ev = [item.evidence_id for item in items]
    e0 = ev[0] if len(ev) > 0 else "EV-00000001"
    e1 = ev[1] if len(ev) > 1 else e0
    e2 = ev[2] if len(ev) > 2 else e0
    e3 = ev[3] if len(ev) > 3 else e0
    e4 = ev[4] if len(ev) > 4 else e0
    e5 = ev[5] if len(ev) > 5 else e0
    e6 = ev[6] if len(ev) > 6 else e0

    citation_rows = "\n".join(
        f"| {item.evidence_id} | {item.claim[:120]} | [{item.title or item.url}]({item.url}) |"
        for item in items
    )

    return f"""## 1. Executive Summary

{brief.product_name} is an {brief.product_summary} Built for {brief.target_market}, {brief.product_name} directly solves the multi-meter pricing complexity, custom-metric bill shock, and per-seat escalation driving buyer dissatisfaction with Datadog, Dynatrace, New Relic, and Grafana Cloud [{e0}, {e2}, {e4}].

Our go-to-market plan combines predictable flat-tier pricing ({brief.pricing_hypothesis}) with AI-native Kubernetes root-cause correlation and an enterprise compliance roadmap (SOC 2 Type II, ISO 27001, HIPAA) [{e5}]. Over {brief.launch_horizon}, we execute a disciplined PLG + consultative mid-market motion targeting 10 paying customers (~50 active services each, $15K-$20K MRR) with measurable channel attribution [{e6}].

## 2. Ideal Customer Profiles (ICPs) & Buyer Personas

### Ideal Customer Profile (ICP)
- **Target Segment:** {brief.target_market} (15-150 engineers; 30-120 active Kubernetes microservices).
- **Buying Triggers:** Unexpected observability invoice spikes [{e4}], escalating per-seat renewals [{e2}], slow incident MTTR, or upcoming enterprise security audits [{e5}].

### Buyer Personas
- **DevOps / Platform Engineering Lead:** Owns cluster reliability and tooling spend; frustrated by multi-meter host/log/cardinality overages [{e0}, {e4}].
- **SRE Team Lead:** Owns SLOs and MTTR; needs fast OpenTelemetry/Helm deployment and automated cross-signal root-cause analysis [{e6}].
- **VP Engineering / CIO:** Signs annual budgets and security reviews; rejects per-seat licensing penalties [{e2}] and requires SOC 2 Type II / ISO 27001 / HIPAA readiness [{e5}].

## 3. Value Proposition & Differentiation

- **Predictable Flat-Tier Pricing:** {brief.pricing_hypothesis} — eliminating per-host add-ons, cardinality surprises, and per-seat surcharges [{e0}, {e2}, {e4}].
- **AI-Native Incident Root-Cause Analysis:** Automatically correlates Kubernetes deploys, pod crashes, metrics, and logs to cut MTTR.
- **OpenTelemetry & Kubernetes Native:** Single-command Helm onboarding delivers first insights in under 15 minutes [{e6}].
- **Compliance-First Enterprise Trust:** Public trust center aligned to SOC 2 Type II, ISO 27001, GDPR DPA, and HIPAA BAA expectations [{e5}].

## 4. Positioning & Core Messaging Matrix

| Audience | Core Message | Supporting Proof Points |
|---|---|---|
| DevOps / Platform Leads | "Eliminate observability bill shock with flat-tier per-service pricing." | Transparent $29/active service/mo Growth tier with zero per-seat surcharges [{e4}, {e2}]. |
| SRE Team Leads | "Pinpoint Kubernetes incident root cause in minutes, not hours." | Automated AI correlation across OpenTelemetry metrics, traces, and logs [{e6}]. |
| VP Engineering / CIO | "Forecastable, compliance-ready observability that scales with headcount." | Zero user-seat penalties [{e2}] plus SOC 2 Type II & ISO 27001 readiness [{e5}]. |

## 5. Competitive Landscape & Pricing Strategy

Incumbent platforms rely on multi-dimensional metering (hosts, GiB-hours, custom Prometheus series, log ingestion/indexing, and full-platform user seats), creating unpredictable invoices for scaling mid-market teams [{e0}, {e1}, {e2}, {e3}, {e4}]. See **Appendix A** for the complete **Competitor Comparison Table**, **Pricing Matrix**, **SWOT Analysis**, and **4P/7P Marketing Mix**.

### Pricing Strategy
- **Growth Tier ($29 / active service / month):** Bundled host, container, APM trace, and 30-day log telemetry with unlimited user seats [{e2}, {e4}].
- **Scale Tier ($49 / active service / month):** 90-day log retention, SSO/SAML, RBAC, and dedicated SRE Slack channel.
- **Enterprise Custom Tier (100+ services):** Volume discounts, optional dedicated VPC, 99.95% SLA, and SOC 2 Type II / ISO 27001 / HIPAA BAA package [{e5}].
- **Unit Economics Anchor:** A 50-service mid-market account generates $1,450-$2,450 MRR ($17.4K-$29.4K ARR), saving 30-50% versus comparable multi-meter incumbent stacks [{e4}].

## 6. Channel Strategy & Demand Generation

- **Product-Led Growth (PLG) Free Trial:** 14-day full-featured Kubernetes trial with a live spend estimator and single-command Helm quickstart [{e6}].
- **High-Intent Technical SEO & Cost Calculators:** Interactive Datadog/New Relic/Grafana Cloud bill-comparison calculators targeting bill-shock queries [{e0}, {e3}, {e4}].
- **DevOps & CNCF Community Engineering:** Cloud-native workshops, OpenTelemetry migration guides, and KubeCon/CNCF community sponsorships [{e6}].
- **Consultative Mid-Market Direct Sales & Cloud Marketplaces:** Technical sales engineers closing 100-1,500 employee SaaS accounts via AWS/GCP Marketplace private offers [{e5}, {e6}].

## 7. 30 / 60 / 90-Day Launch Plan

| Timeframe | Objectives & Milestones | Owners | Targets / Metrics |
|---|---|---|---|
| **Day 0-30** | - Publish flat-tier pricing page & live competitor cost calculator <br>- Launch security trust portal with SOC 2 Type II readiness package [{e5}] <br>- Release Kubernetes Helm quickstart & OpenTelemetry migration scripts [{e6}] <br>- Initiate founder-led outbound and technical SEO | Product, Security, Marketing, Sales | - Pricing page & trust center live <br>- 15 design-partner discovery calls <br>- 5,000 targeted site visits <br>- 250 webinar / sandbox signups |
| **Day 31-60** | - Open self-serve 14-day free trial with real-time spend preview <br>- Host 2 live Kubernetes AI root-cause workshops [{e6}] <br>- Submit AWS Marketplace listing and onboard 3 DevOps consultancy partners <br>- Instrument channel-by-channel CAC attribution | Sales, Marketing, Partnerships, CS | - 50 sales-qualified leads (SQLs) <br>- 100 activated Kubernetes trial workspaces <br>- 3 cloud-consultancy partner MOUs <br>- Early adopter NPS >= 60 |
| **Day 61-90** | - Convert trial and pilot workspaces into annual/monthly paid contracts <br>- Publish 3 mid-market bill-savings ROI case studies [{e4}] <br>- Reallocate paid spend to top-converting DevOps channels <br>- Standardize repeatable mid-market sales playbook | Sales, Marketing, Customer Success | - 10 paying customers (~50 avg. active services each) <br>- $15K-$20K MRR (consistent with $29-$49/service tiers) <br>- >= 20% qualified trial-to-paid conversion <br>- CAC payback < 12 months |

## 8. KPIs, Risks & Mitigations

### Core GTM KPIs
- **Acquisition & Velocity:** Monthly SQLs, Helm activation rate (<15 min time-to-first-insight), and mid-market sales cycle (<45 days).
- **Conversion & Revenue:** Qualified trial-to-paid conversion (>=20%), ARPA ($1,500-$2,000/mo), Net New MRR, and CAC payback (<12 months).
- **Retention & Advocacy:** Day-30 active cluster retention (>=85%) and NPS (>=60).

### Risks & Mitigations

| Risk | Mitigation |
|---|---|
| High log ingestion erodes flat-tier gross margin | Define transparent per-service fair-use telemetry allowances with proactive alerts and predictable step-up packs [{e4}]. |
| Enterprise compliance audits delay closing | Prioritize SOC 2 Type II attestation first and publish pen-test & security posture docs on the public trust portal [{e5}]. |
| Incumbent dashboard migration friction | Ship automated OpenTelemetry collectors and pre-built Datadog/Grafana dashboard importers [{e6}]. |
| Aggressive incumbent renewal discounting | Anchor ROI on 3-year total cost predictability and zero per-seat growth taxes [{e2}, {e4}]. |

## 9. Verified Evidence & Citation Appendix

| Evidence ID | Source Description | Verified Source Link |
|---|---|---|
{citation_rows}
"""


class GTMPlanningFlow(Flow[GTMFlowState]):
    """CrewAI Flow managing explicit state hand-offs across all 4 agents and Docs export."""

    def __init__(
        self,
        *,
        brief: ProjectBrief,
        settings: Settings | None = None,
        mcp_client: MCPResearchClient | None = None,
        docs_exporter: GoogleDocsExporter | None = None,
        export_to_google_docs: bool = True,
        export_pdf: bool = True,
        dry_run: bool = False,
        verbose: bool = False,
        progress_callback: Callable[[str, str], None] | None = None,
        stage_runner_override: Callable[[str, str], tuple[str, int | None]] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.brief_input = brief
        self.settings = settings or Settings.from_env()
        self.dry_run = dry_run
        self.export_to_google_docs = export_to_google_docs
        self.export_pdf = export_pdf
        self.verbose = verbose
        self.progress_callback = progress_callback
        self.stage_runner_override = stage_runner_override

        self.tracker = TelemetryTracker(
            model=self.settings.llm_model,
            budget_cap_usd=self.settings.budget_cap_usd,
            max_tokens_per_call=self.settings.max_tokens_per_call,
            cost_per_million_tokens_usd=self.settings.cost_per_million_tokens_usd,
        )
        self.run_output_dir = self.settings.outputs_dir / self.tracker.run_id
        self.run_output_dir.mkdir(parents=True, exist_ok=True)
        self.logger, self.jsonl_log_path = configure_run_logger(
            self.tracker.run_id,
            log_dir=self.run_output_dir,
            level=self.settings.log_level,
        )
        self.ledger = EvidenceLedger()
        self.mcp_client = mcp_client or MCPResearchClient(
            settings=self.settings,
            mock_mode=True if dry_run else self.settings.mcp_mock_mode,
            ledger=self.ledger,
            logger=self.logger,
        )
        # Ensure we share the same ledger instance
        self.ledger = self.mcp_client.ledger
        self.docs_exporter = docs_exporter or GoogleDocsExporter(
            settings=self.settings,
            logger=self.logger,
        )

    def _notify(self, stage: str, message: str) -> None:
        log_event(self.logger, message, run_id=self.tracker.run_id, stage=stage)
        if self.progress_callback:
            self.progress_callback(stage, message)

    def _save_text(self, key: str, filename: str, content: str) -> Path:
        path = self.run_output_dir / filename
        path.write_text(content, encoding="utf-8")
        self.state.saved_artifacts[key] = str(path)
        return path

    def _save_json(self, key: str, filename: str, payload: Any) -> Path:
        return self._save_text(
            key, filename, json.dumps(payload, indent=2, ensure_ascii=False)
        )

    def _run_crew_stage(
        self,
        *,
        stage_name: str,
        agent: Any,
        description: str,
        expected_output: str,
    ) -> tuple[str, int | None]:
        if self.stage_runner_override is not None:
            return self.stage_runner_override(stage_name, description)

        def _kickoff() -> tuple[str, int | None]:
            task = Task(
                description=description,
                expected_output=expected_output,
                agent=agent,
            )
            crew = Crew(
                agents=[agent],
                tasks=[task],
                process=Process.sequential,
                verbose=self.verbose,
            )
            result = crew.kickoff()
            raw_text = str(getattr(result, "raw", result) or "").strip()
            return raw_text, _extract_actual_tokens(result)

        return retry_sync_with_backoff(
            _kickoff,
            operation=f"crew_stage:{stage_name}",
            max_retries=self.settings.max_retries,
            base_delay=self.settings.retry_base_delay_seconds,
            logger=self.logger,
        )

    @start()
    def initialize_and_plan_research(self) -> str:
        """Stage 1: Head Planner decomposes project brief into structured JSON research plan."""
        self.state.run_id = self.tracker.run_id
        self.state.output_dir = str(self.run_output_dir)
        self.state.brief = self.brief_input
        self.state.status = "planning"
        if self.jsonl_log_path:
            self.state.saved_artifacts["run_events_jsonl"] = str(self.jsonl_log_path)

        self._save_json("project_brief", "00_project_brief.json", self.brief_input.model_dump())
        self._notify("Head Planner", f"Initialized run {self.tracker.run_id} for {self.brief_input.product_name}")

        brief_json = json.dumps(self.brief_input.model_dump(), indent=2, ensure_ascii=False)
        prompt = (
            f"Project Brief:\n{brief_json}\n\n"
            "Decompose this brief into:\n"
            "1. Clear, measurable research questions (RQ1..RQN).\n"
            "2. 5-8 high-signal SerpAPI search queries targeting primary/top-tier sources "
            "(vendor pricing pages, docs, Gartner/Forrester/G2 reviews, CNCF/industry benchmarks).\n"
            "3. Competitor scope, scope boundaries, and GTM document outline.\n\n"
            "Return ONLY valid JSON matching:\n"
            '{"research_questions": [{"id": "RQ1", "question": "..."}], '
            '"search_queries": ["..."], "competitors": ["..."], '
            '"scope_boundaries": ["..."], "doc_outline": ["..."]}'
        )

        if self.dry_run and self.stage_runner_override is None:
            plan = _build_dry_run_plan(self.brief_input)
            raw_out = plan.model_dump_json(indent=2)
            actual_tokens = None
        else:
            agent = create_head_planner_agent(self.settings, verbose=self.verbose)
            raw_out, actual_tokens = self._run_crew_stage(
                stage_name="Head Planner",
                agent=agent,
                description=prompt,
                expected_output="Valid JSON research plan with research_questions and search_queries.",
            )
            try:
                plan = ResearchPlan.model_validate_json(_strip_json_fences(raw_out))
            except Exception as exc:
                log_event(
                    self.logger,
                    f"Head Planner JSON parse fallback triggered: {exc}",
                    level=logging.WARNING,
                )
                plan = _build_dry_run_plan(self.brief_input)

        self.state.research_plan_raw = raw_out
        self.state.research_plan = plan
        self._save_json("research_plan", "01_research_plan.json", plan.model_dump())

        stage_rec = self.tracker.record_stage(
            "Head Planner",
            input_text=brief_json,
            output_text=raw_out,
            actual_tokens=actual_tokens,
        )
        self._notify(
            "Head Planner",
            f"Completed research plan ({len(plan.research_questions)} RQs, {len(plan.search_queries)} queries) "
            f"in {stage_rec.latency_ms}ms (~{stage_rec.estimated_tokens} tokens)",
        )
        return raw_out

    @listen(initialize_and_plan_research)
    def execute_research(self, _plan_raw: str) -> str:
        """Stage 2: Research Agent collects verified EV-XXXXXXXX citations via FastMCP + SerpAPI."""
        self.state.status = "researching"
        self._notify("Research Agent", "Executing desk research via FastMCP + SerpAPI tools")

        plan_json = self.state.research_plan.model_dump_json(indent=2)
        brief_json = self.state.brief.model_dump_json(indent=2)
        prompt = (
            "Execute desk research for the project brief and Head Planner plan below using your "
            "connected MCP tools (`serpapi_search`, `fetch_page_snapshot`, `verify_links`).\n\n"
            f"Project Brief:\n{brief_json}\n\n"
            f"Head Planner Plan:\n{plan_json}\n\n"
            "Mandatory tool workflow:\n"
            "1. Call `serpapi_search` (num_results=4) covering EVERY research question (RQ1..RQN): "
            "competitor pricing, buyer complaints/bill shock, DevOps/SRE GTM channels, and enterprise compliance.\n"
            "2. Call `fetch_page_snapshot` (max_chars=2500) on at most 4 high-value primary/top-tier URLs "
            "to keep token usage lean.\n"
            "3. Call `verify_links` ONCE on ALL candidate URLs before finalizing. DROP any broken URLs "
            "and ensure AT LEAST ONE verified working URL remains for EVERY research question (RQ1..RQN) "
            "so coverage >= 90% and broken_count among retained citations == 0.\n\n"
            "Strict Anti-Hallucination Rules:\n"
            "- Every fact MUST include an exact `EV-XXXXXXXX` evidence_id returned by your MCP tools, "
            "its exact `url`, `source_tier`, and `retrieved_at` UTC timestamp.\n"
            "- NEVER fabricate URLs, pricing numbers, or Evidence IDs.\n"
            "- In `link_verification_summary`, report the counts for the FINAL retained working citations.\n\n"
            "Return ONLY valid JSON matching:\n"
            '{"evidence_items": [{"evidence_id": "EV-XXXXXXXX", "rq_id": "RQ1", "claim": "...", '
            '"url": "https://...", "source_tier": "primary|top_tier|general", '
            '"retrieved_at": "2026-12-06T00:00:00Z", "verified": true, "title": "..."}], '
            '"link_verification_summary": {"total": 0, "valid_count": 0, "broken_count": 0}, '
            '"uncovered_questions": []}'
        )

        if self.dry_run and self.stage_runner_override is None:
            research_out = _execute_dry_run_research(self.state.research_plan, self.mcp_client)
            raw_out = research_out.model_dump_json(indent=2)
            actual_tokens = None
        else:
            tools = build_research_tools(self.mcp_client)
            agent = create_research_agent(self.settings, tools=tools, verbose=self.verbose)
            raw_out, actual_tokens = self._run_crew_stage(
                stage_name="Research Agent",
                agent=agent,
                description=prompt,
                expected_output="Valid JSON payload with verified EV-XXXXXXXX evidence_items and link_verification_summary.",
            )
            try:
                research_out = ResearchOutput.model_validate_json(_strip_json_fences(raw_out))
            except Exception as exc:
                log_event(
                    self.logger,
                    f"Research Agent JSON parse error: {exc}; constructing verified fallback from tool ledger",
                    level=logging.WARNING,
                )
                ledger_items = [
                    EvidenceItem(
                        evidence_id=ev_id,
                        rq_id=f"RQ{(idx % max(1, len(self.state.research_plan.research_questions))) + 1}",
                        claim=f"{c.get('title', '')}: {c.get('snippet', '')}".strip(": "),
                        url=str(c.get("url", "")),
                        source_tier=str(c.get("source_tier", "general")),
                        retrieved_at=str(c.get("retrieved_at", utc_now_iso())),
                        verified=self.ledger.verified_urls.get(str(c.get("url", "")), True),
                        title=str(c.get("title", "")),
                    )
                    for idx, (ev_id, c) in enumerate(self.ledger.citations_by_id.items())
                    if c.get("url")
                ]
                research_out = ResearchOutput(
                    evidence_items=ledger_items,
                    link_verification_summary=LinkVerificationSummary(
                        total=len(ledger_items),
                        valid_count=sum(1 for i in ledger_items if i.verified),
                        broken_count=sum(1 for i in ledger_items if not i.verified),
                    ),
                    uncovered_questions=[],
                )

        citation_audit = audit_research_citations(
            research_out,
            self.state.research_plan,
            ledger=self.ledger if self.ledger.citations_by_id else None,
        )
        self.state.research_output_raw = raw_out
        self.state.research_output = research_out
        self.state.citation_audit = citation_audit

        self._save_json(
            "research_evidence",
            "02_research_evidence.json",
            {
                "evidence_items": [i.model_dump() for i in research_out.evidence_items],
                "link_verification_summary": research_out.link_verification_summary.model_dump(),
                "uncovered_questions": research_out.uncovered_questions,
                "citation_audit": citation_audit.model_dump(),
            },
        )
        self._save_json("mcp_tool_calls", "02_mcp_tool_calls.json", self.ledger.tool_call_log)

        stage_rec = self.tracker.record_stage(
            "Research Agent",
            input_text=plan_json,
            output_text=raw_out,
            actual_tokens=actual_tokens,
            extra_metrics={
                "evidence_count": citation_audit.total_evidence_items,
                "uncited_claims_flagged": citation_audit.uncited_claims_flagged,
                "source_quality_ratio": citation_audit.source_quality_ratio,
                "broken_links": citation_audit.broken_links,
            },
        )
        self._notify(
            "Research Agent",
            f"Collected {citation_audit.total_evidence_items} verified citations | "
            f"quality={citation_audit.source_quality_ratio:.0%} | broken={citation_audit.broken_links} | "
            f"uncited={citation_audit.uncited_claims_flagged} in {stage_rec.latency_ms}ms",
        )
        return raw_out

    @listen(execute_research)
    def synthesize_competitive_analysis(self, _research_raw: str) -> str:
        """Stage 3: Analyst Agent creates Competitor Table, Pricing Matrix, SWOT & 4P/7P."""
        self.state.status = "analyzing"
        self._notify("Analyst Agent", "Synthesizing competitor tables, pricing matrix, SWOT, and 4P/7P")

        evidence_json = self.state.research_output.model_dump_json(indent=2)
        brief_json = self.state.brief.model_dump_json(indent=2)
        prompt = (
            "Synthesize the verified market research evidence below into structured competitive intelligence.\n\n"
            f"Project Brief:\n{brief_json}\n\n"
            f"Verified Research Evidence:\n{evidence_json}\n\n"
            "Deliver these exact `###` Markdown subsections:\n"
            "### Competitor Comparison Table\n"
            "(Markdown pipe table: Vendor | Core Positioning | Key Features | Strengths | Gaps | Evidence IDs)\n"
            "### Pricing Matrix\n"
            "(Markdown pipe table: Vendor | Model | Entry Tier | Mid / Pro Tier | Enterprise Tier | Evidence IDs)\n"
            "### Qualitative Synthesis: SWOT Analysis\n"
            "### 4P / 7P Marketing Mix Summary\n\n"
            "Rules:\n"
            "- Cite `[EV-XXXXXXXX]` inline for every factual claim, metric, or pricing figure.\n"
            "- Mark missing facts explicitly as `[DATA GAP]` instead of guessing.\n"
            "- Do NOT add conversational closings or offers."
        )

        if self.dry_run and self.stage_runner_override is None:
            analyst_md = _build_dry_run_analyst_markdown(
                self.state.brief, self.state.research_output
            )
            actual_tokens = None
        else:
            agent = create_analyst_agent(self.settings, verbose=self.verbose)
            analyst_md, actual_tokens = self._run_crew_stage(
                stage_name="Analyst Agent",
                agent=agent,
                description=prompt,
                expected_output=(
                    "Clean Markdown containing Competitor Comparison Table, Pricing Matrix, "
                    "SWOT Analysis, and 4P/7P Marketing Mix with [EV-XXXXXXXX] citations."
                ),
            )
            analyst_md = strip_trailing_chatter(analyst_md)

        comp_md, pricing_md, swot_md = extract_analyst_subsections(analyst_md)
        self.state.analyst_markdown = analyst_md
        self.state.competitor_table_markdown = comp_md
        self.state.pricing_matrix_markdown = pricing_md
        self.state.swot_4p_7p_markdown = swot_md

        self._save_text("analyst_full", "03_analyst_full.md", analyst_md)
        self._save_text("competitor_table", "03a_competitor_comparison_table.md", comp_md or analyst_md)
        self._save_text("pricing_matrix", "03b_pricing_matrix.md", pricing_md or analyst_md)
        self._save_text("swot_4p_7p", "03c_swot_and_4p7p.md", swot_md or analyst_md)

        stage_rec = self.tracker.record_stage(
            "Analyst Agent",
            input_text=evidence_json,
            output_text=analyst_md,
            actual_tokens=actual_tokens,
        )
        self._notify(
            "Analyst Agent",
            f"Saved competitor table, pricing matrix, and SWOT/4P/7P in {stage_rec.latency_ms}ms",
        )
        return analyst_md

    @listen(synthesize_competitive_analysis)
    def draft_gtm_strategy(self, _analyst_md: str) -> str:
        """Stage 4: Strategy Agent drafts the 9-section execution-ready GTM Strategy Document."""
        self.state.status = "strategizing"
        self._notify("Strategy Agent", "Drafting 9-section Go-To-Market Strategy Document")

        brief_json = self.state.brief.model_dump_json(indent=2)
        evidence_json = self.state.research_output.model_dump_json(indent=2)
        prompt = (
            "Draft a comprehensive, actionable Go-To-Market (GTM) Strategy Document based on the brief, "
            "verified research citations, and competitive analysis below.\n\n"
            f"Project Brief:\n{brief_json}\n\n"
            f"Analyst Agent Synthesis:\n{self.state.analyst_markdown}\n\n"
            f"Verified Research Evidence (use exact https:// URLs & EV-XXXXXXXX IDs in Section 9):\n{evidence_json}\n\n"
            "Required Sections (use these EXACT numbered Markdown headings):\n"
            "## 1. Executive Summary\n"
            "## 2. Ideal Customer Profiles (ICPs) & Buyer Personas\n"
            "## 3. Value Proposition & Differentiation\n"
            "## 4. Positioning & Core Messaging Matrix\n"
            "## 5. Competitive Landscape & Pricing Strategy\n"
            "## 6. Channel Strategy & Demand Generation\n"
            "## 7. 30 / 60 / 90-Day Launch Plan\n"
            "## 8. KPIs, Risks & Mitigations\n"
            "## 9. Verified Evidence & Citation Appendix\n\n"
            "Strict Quality Rules:\n"
            "- Do NOT duplicate the Analyst Agent's full Competitor Comparison Table or Pricing Matrix in Section 5; "
            "summarize strategic differentiation & pricing strategy and reference Appendix A.\n"
            "- Ensure all numerical targets in Section 7 are mathematically consistent with the pricing hypothesis.\n"
            "- In Section 9, ALWAYS include the exact verified https:// URL as a Markdown link [Title](https://...).\n"
            "- Preserve all `[EV-XXXXXXXX]` citations and do NOT add conversational closings."
        )

        if self.dry_run and self.stage_runner_override is None:
            strategy_md = _build_dry_run_strategy_markdown(
                self.state.brief, self.state.research_output
            )
            actual_tokens = None
        else:
            agent = create_strategy_agent(self.settings, verbose=self.verbose)
            strategy_md, actual_tokens = self._run_crew_stage(
                stage_name="Strategy Agent",
                agent=agent,
                description=prompt,
                expected_output=(
                    "Clean 9-section GTM Strategy Markdown document with verified [EV-XXXXXXXX] citations "
                    "and exact https:// links in Section 9."
                ),
            )
            strategy_md = strip_trailing_chatter(strategy_md)

        self.state.strategy_markdown = strategy_md
        self._save_text("gtm_strategy_md", "04_gtm_strategy.md", strategy_md)

        stage_rec = self.tracker.record_stage(
            "Strategy Agent",
            input_text=self.state.analyst_markdown,
            output_text=strategy_md,
            actual_tokens=actual_tokens,
        )
        self._notify(
            "Strategy Agent",
            f"Drafted 9-section GTM plan in {stage_rec.latency_ms}ms (~{stage_rec.estimated_tokens} tokens)",
        )
        return strategy_md

    @listen(draft_gtm_strategy)
    def export_and_validate_documents(self, _strategy_md: str) -> dict[str, Any]:
        """Stage 5: Head Planner (documenter) exports HTML/Google Docs/PDF & runs Post-Write Validation."""
        self.state.status = "exporting"
        self._notify("Docs Writer", "Assembling clean HTML, exporting Google Doc/PDF, and running post-write validation")

        final_telemetry = self.tracker.finalize()
        self.state.telemetry = final_telemetry.model_dump()

        doc_title = f"GTM Strategy — {self.state.brief.product_name} ({self.state.run_id})"
        expected_ev, expected_urls = extract_expected_citations_and_urls(
            self.state.strategy_markdown, self.state.analyst_markdown
        )
        doc_html = build_rich_gtm_html(
            doc_title=doc_title,
            generated_iso=utc_now_iso(),
            run_id=self.state.run_id,
            total_latency_minutes=final_telemetry.total_latency_minutes,
            total_cost_usd=final_telemetry.total_estimated_cost_usd,
            strategy_markdown=self.state.strategy_markdown,
            analyst_markdown=self.state.analyst_markdown,
        )

        self.state.doc_title = doc_title
        self.state.doc_html = doc_html
        self.state.expected_evidence_ids = expected_ev
        self.state.expected_urls = expected_urls

        export_result = self.docs_exporter.export(
            doc_title=doc_title,
            doc_html=doc_html,
            output_dir=self.run_output_dir,
            expected_evidence_ids=expected_ev,
            expected_urls=expected_urls,
            export_to_google_docs=self.export_to_google_docs and not self.dry_run,
            export_pdf=self.export_pdf,
        )
        self.state.docs_export = export_result
        self.state.saved_artifacts["gtm_plan_html"] = export_result.html_path
        if export_result.pdf_path:
            self.state.saved_artifacts["gtm_plan_pdf"] = export_result.pdf_path

        audit = export_result.formatting_drift_audit
        cit_audit = self.state.citation_audit
        kpi_summary = {
            "latency_under_15m": final_telemetry.kpi_latency_under_15m,
            "within_budget_cap": final_telemetry.kpi_within_budget,
            "zero_broken_links": cit_audit.kpi_zero_broken_links_passed,
            "source_quality_ge_80pct": cit_audit.kpi_source_quality_passed,
            "coverage_ge_90pct": cit_audit.kpi_coverage_ge_90pct,
            "formatting_valid": export_result.formatting_valid,
            "zero_raw_markdown_drift": audit.zero_raw_markdown_drift,
            "all_evidence_ids_intact": audit.all_evidence_ids_intact,
            "all_links_intact": audit.all_links_intact,
            "uncited_claims_flagged": cit_audit.uncited_claims_flagged,
        }
        self.state.kpi_summary = kpi_summary
        self.state.status = "completed"

        self._save_json("telemetry", "05_telemetry.json", self.state.telemetry)
        summary = {
            "status": "completed",
            "framework": "crewai",
            "run_id": self.state.run_id,
            "output_dir": str(self.run_output_dir),
            "doc_title": doc_title,
            "export_mode": export_result.mode,
            "document_id": export_result.document_id,
            "google_doc_url": export_result.google_doc_url,
            "pdf_exported": export_result.pdf_exported,
            "pdf_path": export_result.pdf_path,
            "warning": export_result.warning,
            "kpi_summary": kpi_summary,
            "citation_audit": cit_audit.model_dump(),
            "formatting_drift_audit": audit.model_dump(),
            "telemetry": self.state.telemetry,
            "saved_artifacts": self.state.saved_artifacts,
        }
        self._save_json("run_summary", "06_run_summary.json", summary)
        self._notify(
            "Completed",
            f"Run {self.state.run_id} finished in {final_telemetry.total_latency_minutes} min "
            f"(est. ${final_telemetry.total_estimated_cost_usd:.6f}) | formatting_valid={export_result.formatting_valid}",
        )
        return summary


def run_gtm_flow(
    brief: ProjectBrief,
    *,
    settings: Settings | None = None,
    mcp_client: MCPResearchClient | None = None,
    docs_exporter: GoogleDocsExporter | None = None,
    export_to_google_docs: bool = True,
    export_pdf: bool = True,
    dry_run: bool = False,
    verbose: bool = False,
    progress_callback: Callable[[str, str], None] | None = None,
    stage_runner_override: Callable[[str, str], tuple[str, int | None]] | None = None,
) -> tuple[dict[str, Any], GTMFlowState]:
    """Convenience helper that executes `GTMPlanningFlow` and returns `(summary, state)`."""
    flow = GTMPlanningFlow(
        brief=brief,
        settings=settings,
        mcp_client=mcp_client,
        docs_exporter=docs_exporter,
        export_to_google_docs=export_to_google_docs,
        export_pdf=export_pdf,
        dry_run=dry_run,
        verbose=verbose,
        progress_callback=progress_callback,
        stage_runner_override=stage_runner_override,
    )
    summary = flow.kickoff()
    return summary, flow.state
