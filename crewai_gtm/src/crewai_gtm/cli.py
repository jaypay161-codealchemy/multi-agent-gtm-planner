"""CLI entrypoint for running the CrewAI Scope 2 Multi-Agent GTM Planning Flow."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from crewai_gtm.config import REPO_ROOT, Settings
from crewai_gtm.flow import run_gtm_flow
from crewai_gtm.models import ProjectBrief


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="crewai-gtm",
        description="Run the 4-agent CrewAI Flows Market Research & GTM Planning workflow.",
    )
    parser.add_argument(
        "--brief",
        type=Path,
        default=REPO_ROOT / "n8n" / "fixtures" / "scenario_brief_saas.json",
        help="Path to project brief JSON (default: n8n/fixtures/scenario_brief_saas.json).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run end-to-end CrewAI Flow using deterministic mock LLM & MCP outputs (offline).",
    )
    parser.add_argument(
        "--mock-mcp",
        action="store_true",
        help="Use live LLM agents with mocked MCP research tools.",
    )
    parser.add_argument(
        "--skip-gdocs",
        action="store_true",
        help="Export local semantic HTML and run local post-write validation without Google Docs upload.",
    )
    parser.add_argument(
        "--no-pdf",
        action="store_true",
        help="Skip PDF export after Google Doc creation.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable verbose CrewAI agent output.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.brief.exists():
        print(f"Error: Brief file not found: {args.brief}", file=sys.stderr)
        return 1

    raw_brief = json.loads(args.brief.read_text(encoding="utf-8"))
    brief = ProjectBrief.model_validate(raw_brief)

    settings = Settings.from_env()
    if args.mock_mcp:
        settings.mcp_mock_mode = True

    def _on_progress(stage: str, msg: str) -> None:
        print(f"[{stage}] {msg}", flush=True)

    summary, _state = run_gtm_flow(
        brief=brief,
        settings=settings,
        export_to_google_docs=not args.skip_gdocs,
        export_pdf=not args.no_pdf,
        dry_run=args.dry_run,
        verbose=args.verbose,
        progress_callback=_on_progress,
    )

    print("\n=== CrewAI GTM Run Summary ===")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
