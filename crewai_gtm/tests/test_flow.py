"""Unit & scenario tests for the 4 CrewAI agents, CrewAI Flow hand-offs, and golden schema."""

from __future__ import annotations

import json
from pathlib import Path

from crewai_gtm.agents import (
    create_analyst_agent,
    create_head_planner_agent,
    create_research_agent,
    create_strategy_agent,
)
from crewai_gtm.config import REPO_ROOT, Settings
from crewai_gtm.flow import audit_research_citations, run_gtm_flow
from crewai_gtm.models import (
    EvidenceItem,
    LinkVerificationSummary,
    ProjectBrief,
    ResearchOutput,
    ResearchPlan,
    ResearchQuestionItem,
)
from crewai_gtm.scenario_runner import evaluate_golden_checks
from crewai_gtm.tools.mcp_client import EvidenceLedger, MCPResearchClient
from crewai_gtm.tools.research_tools import build_research_tools


def test_four_agents_have_clear_roles_guardrails_and_tools(tmp_path: Path) -> None:
    settings = Settings(
        cache_dir=tmp_path / "cache",
        outputs_dir=tmp_path / "outputs",
        openrouter_api_key="test-openrouter-key",
        llm_model="openai/gpt-4.1-mini",
    )
    client = MCPResearchClient(settings=settings, mock_mode=True)
    tools = build_research_tools(client)

    hp = create_head_planner_agent(settings)
    ra = create_research_agent(settings, tools=tools)
    aa = create_analyst_agent(settings)
    sa = create_strategy_agent(settings)

    assert "Head Planner" in hp.role
    assert "Research Agent" in ra.role
    assert "Analyst Agent" in aa.role
    assert "Strategy Agent" in sa.role

    # Research Agent has all 3 MCP tools wired
    assert [t.name for t in ra.tools] == ["serpapi_search", "fetch_page_snapshot", "verify_links"]
    # Hallucination guardrails explicitly encoded in Research/Analyst/Strategy backstories/goals
    assert "EV-XXXXXXXX" in ra.backstory
    assert "DATA GAP" in aa.backstory
    assert "EV-XXXXXXXX" in sa.backstory


def test_citation_audit_flags_fabricated_evidence_ids() -> None:
    plan = ResearchPlan(
        research_questions=[
            ResearchQuestionItem(id="RQ1", question="Pricing?"),
            ResearchQuestionItem(id="RQ2", question="Compliance?"),
        ]
    )
    ledger = EvidenceLedger()
    ledger.citations_by_id["EV-A1DB7699"] = {"url": "https://www.datadoghq.com/pricing/"}

    research = ResearchOutput(
        evidence_items=[
            EvidenceItem(
                evidence_id="EV-A1DB7699",
                rq_id="RQ1",
                claim="Valid cited claim",
                url="https://www.datadoghq.com/pricing/",
                source_tier="primary",
                verified=True,
            ),
            EvidenceItem(
                evidence_id="EV-FAKE9999",  # Not in ledger!
                rq_id="RQ2",
                claim="Fabricated citation",
                url="https://fake.example.com",
                source_tier="general",
                verified=True,
            ),
        ],
        link_verification_summary=LinkVerificationSummary(total=2, valid_count=2, broken_count=0),
    )

    audit = audit_research_citations(research, plan, ledger=ledger)
    assert audit.uncited_claims_flagged == 1
    assert audit.source_quality_ratio == 0.5
    assert audit.kpi_source_quality_passed is False
    assert audit.research_question_coverage == 1.0


def test_crewai_flow_end_to_end_golden_scenario_and_interim_outputs(tmp_path: Path) -> None:
    brief_path = REPO_ROOT / "n8n" / "fixtures" / "scenario_brief_saas.json"
    golden_path = REPO_ROOT / "n8n" / "fixtures" / "golden_expected_schema.json"

    brief = ProjectBrief.model_validate(json.loads(brief_path.read_text(encoding="utf-8")))
    golden = json.loads(golden_path.read_text(encoding="utf-8"))

    settings = Settings(
        cache_dir=tmp_path / "cache",
        outputs_dir=tmp_path / "outputs",
        mcp_mock_mode=True,
    )

    stages_seen: list[str] = []
    summary, state = run_gtm_flow(
        brief=brief,
        settings=settings,
        export_to_google_docs=False,
        export_pdf=False,
        dry_run=True,
        progress_callback=lambda stage, _msg: stages_seen.append(stage),
    )

    # Explicit Flow state hand-offs traversed all stages in order
    assert "Head Planner" in stages_seen
    assert "Research Agent" in stages_seen
    assert "Analyst Agent" in stages_seen
    assert "Strategy Agent" in stages_seen
    assert "Docs Writer" in stages_seen
    assert summary["status"] == "completed"

    # Interim outputs persisted under outputs/<run_id>/
    out_dir = Path(state.output_dir)
    expected_files = [
        "00_project_brief.json",
        "01_research_plan.json",
        "02_research_evidence.json",
        "02_mcp_tool_calls.json",
        "03_analyst_full.md",
        "03a_competitor_comparison_table.md",
        "03b_pricing_matrix.md",
        "03c_swot_and_4p7p.md",
        "04_gtm_strategy.md",
        "gtm_plan.html",
        "05_telemetry.json",
        "06_run_summary.json",
        "run_events.jsonl",
    ]
    for fname in expected_files:
        fpath = out_dir / fname
        assert fpath.exists(), f"Missing interim artifact: {fname}"
        assert fpath.stat().st_size > 0

    # Structured JSONL logs recorded
    jsonl_lines = (out_dir / "run_events.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(jsonl_lines) >= 5
    first_event = json.loads(jsonl_lines[0])
    assert "timestamp" in first_event and "message" in first_event

    # Golden expected schema validation passes 100%
    report = evaluate_golden_checks(summary, state, golden)
    assert report["passed"] is True, f"Golden check failures: {report}"
    assert report["missing_gtm_headings"] == []
    assert report["missing_analyst_artifacts"] == []
