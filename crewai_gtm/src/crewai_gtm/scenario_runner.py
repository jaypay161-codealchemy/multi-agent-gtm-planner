"""Scenario test runner validating CrewAI Flow against n8n/fixtures golden expectations."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from crewai_gtm.config import REPO_ROOT, Settings
from crewai_gtm.flow import run_gtm_flow
from crewai_gtm.models import GTMFlowState, ProjectBrief

DEFAULT_BRIEF_PATH = REPO_ROOT / "n8n" / "fixtures" / "scenario_brief_saas.json"
DEFAULT_GOLDEN_PATH = REPO_ROOT / "n8n" / "fixtures" / "golden_expected_schema.json"


def evaluate_golden_checks(
    summary: dict[str, Any],
    state: GTMFlowState,
    golden_schema: dict[str, Any],
) -> dict[str, Any]:
    """Validate a completed GTM Flow run against n8n/fixtures/golden_expected_schema.json."""
    checks = golden_schema.get("golden_checks", {})
    citation_audit = summary.get("citation_audit", {})
    telemetry = summary.get("telemetry", {})
    drift_audit = summary.get("formatting_drift_audit", {})

    ev_pattern = re.compile(checks.get("evidence_id_pattern", r"^EV-[A-F0-9]{8}$"))
    all_ev_valid = all(
        bool(ev_pattern.match(item.evidence_id)) for item in state.research_output.evidence_items
    ) and len(state.research_output.evidence_items) > 0

    required_headings: list[str] = checks.get("required_gtm_headings", [])
    missing_gtm_headings = [h for h in required_headings if h not in state.strategy_markdown]

    required_analyst: list[str] = checks.get("required_analyst_artifacts", [])
    analyst_lower = state.analyst_markdown.lower()
    missing_analyst_artifacts = []
    for token in required_analyst:
        if token.lower() == "4p/7p":
            if "4p" not in analyst_lower and "7p" not in analyst_lower:
                missing_analyst_artifacts.append(token)
        elif token.lower() not in analyst_lower:
            missing_analyst_artifacts.append(token)

    results = {
        "research_question_coverage_passed": (
            citation_audit.get("research_question_coverage", 0.0)
            >= float(checks.get("min_research_question_coverage", 0.9))
        ),
        "source_quality_ratio_passed": (
            citation_audit.get("source_quality_ratio", 0.0)
            >= float(checks.get("min_top_tier_or_primary_ratio", 0.8))
        ),
        "zero_broken_links_passed": (
            citation_audit.get("broken_links", 1) <= int(checks.get("max_broken_links", 0))
        ),
        "latency_under_limit_passed": (
            telemetry.get("total_latency_minutes", 999.0)
            <= float(checks.get("max_latency_minutes", 15.0))
        ),
        "within_budget_cap_passed": (
            telemetry.get("total_estimated_cost_usd", 999.0)
            <= float(checks.get("max_budget_usd", 1.0))
        ),
        "all_required_gtm_headings_present": len(missing_gtm_headings) == 0,
        "all_required_analyst_artifacts_present": len(missing_analyst_artifacts) == 0,
        "all_evidence_ids_match_pattern": all_ev_valid,
        "zero_raw_markdown_drift": bool(drift_audit.get("zero_raw_markdown_drift", False)),
        "all_evidence_ids_intact_in_doc": bool(drift_audit.get("all_evidence_ids_intact", False)),
        "all_links_intact_in_doc": bool(drift_audit.get("all_links_intact", False)),
        "all_sections_intact_in_doc": bool(drift_audit.get("all_sections_intact", False)),
    }

    passed = all(results.values())
    return {
        "scenario": golden_schema.get("scenario", "Custom Scenario"),
        "run_id": summary.get("run_id"),
        "passed": passed,
        "checks": results,
        "missing_gtm_headings": missing_gtm_headings,
        "missing_analyst_artifacts": missing_analyst_artifacts,
        "scope1_baseline_comparison": telemetry.get("scope1_baseline_comparison", {}),
    }


def run_scenario(
    *,
    brief_path: Path = DEFAULT_BRIEF_PATH,
    golden_path: Path = DEFAULT_GOLDEN_PATH,
    live: bool = False,
    export_to_google_docs: bool = False,
    export_pdf: bool = True,
    verbose: bool = False,
) -> dict[str, Any]:
    brief = ProjectBrief.model_validate(json.loads(brief_path.read_text(encoding="utf-8")))
    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    settings = Settings.from_env()

    summary, state = run_gtm_flow(
        brief=brief,
        settings=settings,
        export_to_google_docs=export_to_google_docs,
        export_pdf=export_pdf,
        dry_run=not live,
        verbose=verbose,
    )
    report = evaluate_golden_checks(summary, state, golden)
    report_path = Path(state.output_dir) / "07_golden_scenario_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    report["report_path"] = str(report_path)
    report["output_dir"] = state.output_dir
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="crewai-gtm-scenario",
        description="Run the PulseOps AI golden scenario test against CrewAI Scope 2.",
    )
    parser.add_argument("--brief", type=Path, default=DEFAULT_BRIEF_PATH)
    parser.add_argument("--golden", type=Path, default=DEFAULT_GOLDEN_PATH)
    parser.add_argument(
        "--live",
        action="store_true",
        help="Execute against live LLM + MCP server instead of offline deterministic mode.",
    )
    parser.add_argument(
        "--export-gdocs",
        action="store_true",
        help="Also export live scenario output to Google Docs + PDF and run API read-back validation.",
    )
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    report = run_scenario(
        brief_path=args.brief,
        golden_path=args.golden,
        live=args.live,
        export_to_google_docs=args.export_gdocs,
        verbose=args.verbose,
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
