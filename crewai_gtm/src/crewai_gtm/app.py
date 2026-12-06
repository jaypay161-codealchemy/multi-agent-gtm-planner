"""Interactive Streamlit Chatbot UI for CrewAI Scope 2 Market Research & GTM Planner.

Run with:
    uv --directory crewai_gtm run streamlit run src/crewai_gtm/app.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import streamlit as st

from crewai_gtm.config import (
    REPO_ROOT,
    SCOPE1_BASELINE_COST_USD,
    SCOPE1_BASELINE_LATENCY_MINUTES,
    Settings,
)
from crewai_gtm.flow import run_gtm_flow
from crewai_gtm.models import ProjectBrief
from crewai_gtm.tools.mcp_client import MCPResearchClient

SCENARIO_BRIEF_PATH = REPO_ROOT / "n8n" / "fixtures" / "scenario_brief_saas.json"


def _load_default_brief() -> dict[str, Any]:
    if SCENARIO_BRIEF_PATH.exists():
        return json.loads(SCENARIO_BRIEF_PATH.read_text(encoding="utf-8"))
    return {
        "product_name": "PulseOps AI",
        "product_summary": "AI-native cloud observability and incident root-cause platform for mid-market DevOps teams.",
        "target_market": "B2B SaaS engineering organizations (100-1500 employees)",
        "competitors": ["Datadog", "Dynatrace", "New Relic", "Grafana Cloud"],
        "research_questions": [
            "How do competitors price host, log, and APM telemetry?",
            "What are top buyer complaints in mid-market observability?",
            "Which GTM channels convert DevOps and SRE buyers fastest?",
            "What compliance certifications gate enterprise deals?",
        ],
        "pricing_hypothesis": "Predictable flat-tier pricing starting at $29/active-service/mo",
        "launch_horizon": "90 days (30/60/90-day phased rollout)",
    }


def _list_saved_runs(outputs_dir: Path) -> list[Path]:
    if not outputs_dir.exists():
        return []
    runs = [p for p in outputs_dir.iterdir() if p.is_dir() and (p / "06_run_summary.json").exists()]
    return sorted(runs, key=lambda p: p.stat().st_mtime, reverse=True)


def _load_saved_run(run_dir: Path) -> dict[str, Any]:
    def _read_json(name: str, default: Any) -> Any:
        p = run_dir / name
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default

    def _read_text(name: str) -> str:
        p = run_dir / name
        return p.read_text(encoding="utf-8") if p.exists() else ""

    return {
        "summary": _read_json("06_run_summary.json", {}),
        "evidence": _read_json("02_research_evidence.json", {}),
        "plan": _read_json("01_research_plan.json", {}),
        "analyst_md": _read_text("03_analyst_full.md"),
        "strategy_md": _read_text("04_gtm_strategy.md"),
        "html": _read_text("gtm_plan.html"),
        "pdf_path": str(run_dir / "gtm_plan.pdf") if (run_dir / "gtm_plan.pdf").exists() else "",
    }


def _answer_followup(question: str, bundle: dict[str, Any]) -> str:
    """Answer conversational follow-ups grounded in the active run's artifacts."""
    q = question.lower()
    summary = bundle.get("summary", {})
    telemetry = summary.get("telemetry", {})
    kpi = summary.get("kpi_summary", {})
    comp = telemetry.get("scope1_baseline_comparison", {})
    evidence_items = bundle.get("evidence", {}).get("evidence_items", [])

    if any(k in q for k in ("cost", "latency", "n8n", "compare", "comparison", "telemetry", "budget")):
        return (
            f"**Scope 1 (n8n) vs. Scope 2 (CrewAI) Telemetry ({summary.get('run_id', 'N/A')}):**\n"
            f"- **CrewAI Latency:** `{telemetry.get('total_latency_minutes', 0)} min` "
            f"(vs. n8n baseline `{SCOPE1_BASELINE_LATENCY_MINUTES} min`, delta `{comp.get('latency_delta_minutes', 0):+.2f} min`)\n"
            f"- **CrewAI Est. Cost:** `${telemetry.get('total_estimated_cost_usd', 0):.6f}` "
            f"(vs. n8n baseline `${SCOPE1_BASELINE_COST_USD:.6f}`, delta `${comp.get('cost_delta_usd', 0):+.6f}`)\n"
            f"- **Total Tokens:** `{telemetry.get('total_estimated_tokens', 0):,}` | "
            f"**Within Budget Cap:** `{kpi.get('within_budget_cap')}` | **Latency < 15m:** `{kpi.get('latency_under_15m')}`"
        )

    if any(k in q for k in ("citation", "evidence", "source", "link", "ev-")):
        lines = [f"Found **{len(evidence_items)} verified citations** (0 broken links: `{kpi.get('zero_broken_links')}`):"]
        for item in evidence_items[:8]:
            lines.append(
                f"- `{item.get('evidence_id')}` ({item.get('source_tier')}) — "
                f"{item.get('claim', '')[:110]} ([Source]({item.get('url')}))"
            )
        return "\n".join(lines)

    if any(k in q for k in ("pricing", "competitor", "swot", "4p", "7p", "analyst")):
        return bundle.get("analyst_md") or "No Analyst synthesis loaded yet."

    if any(k in q for k in ("google doc", "pdf", "drift", "validation", "format")):
        audit = summary.get("formatting_drift_audit", {})
        doc_url = summary.get("google_doc_url") or "Local HTML only (enable Google Docs export in sidebar)"
        return (
            f"**Post-Write Validation & Export Status:**\n"
            f"- **Export Mode:** `{summary.get('export_mode')}`\n"
            f"- **Google Doc URL:** {doc_url}\n"
            f"- **PDF Exported:** `{summary.get('pdf_exported')}`\n"
            f"- **Zero Raw Markdown Drift:** `{audit.get('zero_raw_markdown_drift')}` "
            f"(violations: `{audit.get('drift_violations', [])}`)\n"
            f"- **Native Headings / Tables / Links:** `{audit.get('native_headings_count')}` / "
            f"`{audit.get('native_tables_count')}` / `{audit.get('native_links_count')}`"
        )

    return (
        f"Loaded active GTM run **`{summary.get('run_id', '')}`** for **{summary.get('doc_title', '')}**. "
        "You can inspect all sections in the tabs below, or ask me about **citations**, "
        "**pricing / SWOT**, **Google Docs validation**, **n8n vs. CrewAI telemetry**, "
        "or enter a **new product idea** starting with `Plan GTM for ...` to launch a fresh CrewAI Flow run."
    )


def _render_results_panel(bundle: dict[str, Any]) -> None:
    summary = bundle.get("summary", {})
    telemetry = summary.get("telemetry", {})
    kpi = summary.get("kpi_summary", {})
    audit = summary.get("formatting_drift_audit", {})
    cit_audit = summary.get("citation_audit", {})
    evidence_items = bundle.get("evidence", {}).get("evidence_items", [])

    st.markdown("---")
    st.subheader(f"Active Run Workspace — `{summary.get('run_id', 'N/A')}`")

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric(
        "Latency (min)",
        f"{telemetry.get('total_latency_minutes', 0):.2f}",
        delta=f"{telemetry.get('scope1_baseline_comparison', {}).get('latency_delta_minutes', 0):+.2f} vs n8n",
        delta_color="inverse",
    )
    c2.metric(
        "Est. Cost (USD)",
        f"${telemetry.get('total_estimated_cost_usd', 0):.6f}",
        delta=f"${telemetry.get('scope1_baseline_comparison', {}).get('cost_delta_usd', 0):+.6f} vs n8n",
        delta_color="inverse",
    )
    c3.metric("Verified Citations", len(evidence_items), delta=f"{cit_audit.get('broken_links', 0)} broken")
    c4.metric("Source Quality", f"{cit_audit.get('source_quality_ratio', 0) * 100:.0f}%", delta="KPI >=80%")
    c5.metric(
        "Post-Write Drift",
        "PASS" if kpi.get("formatting_valid") else "CHECK",
        delta=f"{len(audit.get('drift_violations', []))} violations",
    )

    tab_gtm, tab_analyst, tab_citations, tab_telemetry, tab_export = st.tabs(
        [
            "GTM Strategy Plan",
            "Analyst Tables & SWOT/4P/7P",
            "Verified Citations (EV-...)",
            "Telemetry & n8n Comparison",
            "Exports & Post-Write Audit",
        ]
    )

    with tab_gtm:
        st.markdown(bundle.get("strategy_md") or "_No GTM strategy generated._")

    with tab_analyst:
        st.markdown(bundle.get("analyst_md") or "_No Analyst synthesis generated._")

    with tab_citations:
        if evidence_items:
            st.dataframe(
                [
                    {
                        "Evidence ID": item.get("evidence_id"),
                        "RQ": item.get("rq_id"),
                        "Tier": item.get("source_tier"),
                        "Verified": item.get("verified"),
                        "Claim": item.get("claim"),
                        "URL": item.get("url"),
                        "Retrieved At": item.get("retrieved_at"),
                    }
                    for item in evidence_items
                ],
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("No citation records in this run.")

    with tab_telemetry:
        st.markdown("#### Side-by-Side Comparison: Scope 1 (n8n) vs. Scope 2 (CrewAI)")
        st.table(
            [
                {
                    "Metric": "End-to-End Latency",
                    "Scope 1 (n8n Baseline)": f"{SCOPE1_BASELINE_LATENCY_MINUTES} min",
                    "Scope 2 (CrewAI Current Run)": f"{telemetry.get('total_latency_minutes', 0)} min",
                    "KPI Target": "< 15 min",
                },
                {
                    "Metric": "Estimated API Cost",
                    "Scope 1 (n8n Baseline)": f"${SCOPE1_BASELINE_COST_USD:.6f}",
                    "Scope 2 (CrewAI Current Run)": f"${telemetry.get('total_estimated_cost_usd', 0):.6f}",
                    "KPI Target": f"<= ${telemetry.get('budget_cap_usd', 1.0):.2f}",
                },
                {
                    "Metric": "Zero Broken Links",
                    "Scope 1 (n8n Baseline)": "Pass (0 broken)",
                    "Scope 2 (CrewAI Current Run)": f"{'Pass' if kpi.get('zero_broken_links') else 'Fail'} ({cit_audit.get('broken_links', 0)} broken)",
                    "KPI Target": "0 broken links",
                },
                {
                    "Metric": "Zero Raw Markdown Drift",
                    "Scope 1 (n8n Baseline)": "Pass (0 violations)",
                    "Scope 2 (CrewAI Current Run)": f"{'Pass' if audit.get('zero_raw_markdown_drift') else 'Fail'} ({len(audit.get('drift_violations', []))} violations)",
                    "KPI Target": "0 violations",
                },
            ]
        )

        stages = telemetry.get("stages", [])
        if stages:
            st.markdown("#### Per-Agent Stage Telemetry")
            st.dataframe(stages, use_container_width=True, hide_index=True)

    with tab_export:
        if summary.get("google_doc_url"):
            st.success(f"Google Doc Created & Validated: {summary['google_doc_url']}")
        elif summary.get("warning"):
            st.warning(summary["warning"])
        else:
            st.info("Exported locally to clean semantic HTML (enable Google Docs in sidebar to upload).")

        col_d1, col_d2, col_d3 = st.columns(3)
        col_d1.download_button(
            "Download GTM Plan (.md)",
            data=bundle.get("strategy_md", ""),
            file_name=f"{summary.get('run_id', 'gtm')}_strategy.md",
            mime="text/markdown",
            use_container_width=True,
        )
        col_d2.download_button(
            "Download Publication HTML (.html)",
            data=bundle.get("html", ""),
            file_name=f"{summary.get('run_id', 'gtm')}_plan.html",
            mime="text/html",
            use_container_width=True,
        )
        col_d3.download_button(
            "Download Run Summary (.json)",
            data=json.dumps(summary, indent=2),
            file_name=f"{summary.get('run_id', 'gtm')}_summary.json",
            mime="application/json",
            use_container_width=True,
        )

        pdf_path = bundle.get("pdf_path")
        if pdf_path and Path(pdf_path).exists():
            st.download_button(
                "Download Exported PDF (.pdf)",
                data=Path(pdf_path).read_bytes(),
                file_name=f"{summary.get('run_id', 'gtm')}_plan.pdf",
                mime="application/pdf",
            )

        st.markdown("#### Post-Write Formatting Drift Audit")
        st.json(audit)


def main() -> None:
    st.set_page_config(
        page_title="CrewAI GTM Multi-Agent Planner (Scope 2)",
        page_icon="🚀",
        layout="wide",
    )

    settings = Settings.from_env()
    if "messages" not in st.session_state:
        st.session_state.messages = [
            {
                "role": "assistant",
                "content": (
                    "Welcome to the **CrewAI Multi-Agent Market Research & GTM Planner (Scope 2)**!\n\n"
                    "Four specialist agents (**Head Planner → Research Agent → Analyst Agent → Strategy Agent**) "
                    "coordinate via **CrewAI Flows** using our local **FastMCP + SerpAPI** tools and export "
                    "validated documents to **Google Docs / HTML / PDF**.\n\n"
                    "Click **Run PulseOps AI Scenario Brief** in the sidebar, customize a brief, or type a product "
                    "brief below (e.g., `Plan GTM for PulseOps AI ...`)."
                ),
            }
        ]
    if "active_bundle" not in st.session_state:
        saved = _list_saved_runs(settings.outputs_dir)
        st.session_state.active_bundle = _load_saved_run(saved[0]) if saved else None

    default_brief = _load_default_brief()

    with st.sidebar:
        st.title("CrewAI Scope 2 Controls")
        dry_run = st.toggle(
            "Offline Dry-Run Mode (Mock LLM + MCP)",
            value=False,
            help="Runs the full CrewAI Flow deterministically offline without consuming API credits.",
        )
        export_gdocs = st.toggle("Export to Google Docs", value=not dry_run, disabled=dry_run)
        export_pdf = st.toggle("Export PDF alongside Google Doc", value=True, disabled=not export_gdocs)

        if st.button("Check Local MCP Server (localhost:8000)", use_container_width=True):
            client = MCPResearchClient(settings=settings, mock_mode=False)
            health = client.health_check()
            if health.get("status") == "ok":
                st.success(f"MCP Server Healthy — tools: {', '.join(health.get('tools', []))}")
            else:
                st.warning(f"MCP Server unreachable: {health.get('error', 'start docker compose up -d mcp_server')}")

        st.divider()
        st.subheader("Project Brief Configuration")
        product_name = st.text_input("Product Name", value=default_brief["product_name"])
        product_summary = st.text_area("Product Summary", value=default_brief["product_summary"], height=80)
        target_market = st.text_input("Target Market", value=default_brief["target_market"])
        competitors_str = st.text_input(
            "Competitors (comma-separated)",
            value=", ".join(default_brief["competitors"]),
        )
        pricing_hypothesis = st.text_input("Pricing Hypothesis", value=default_brief["pricing_hypothesis"])
        launch_horizon = st.text_input("Launch Horizon", value=default_brief["launch_horizon"])
        questions_str = st.text_area(
            "Research Questions (one per line)",
            value="\n".join(default_brief["research_questions"]),
            height=110,
        )

        run_brief_btn = st.button("Run GTM Planning Flow", type="primary", use_container_width=True)

        saved_runs = _list_saved_runs(settings.outputs_dir)
        if saved_runs:
            st.divider()
            st.subheader("Saved Runs (`crewai_gtm/outputs/`)")
            selected_name = st.selectbox("Inspect Previous Run", [p.name for p in saved_runs])
            if st.button("Load Selected Run", use_container_width=True):
                st.session_state.active_bundle = _load_saved_run(settings.outputs_dir / selected_name)
                st.rerun()

    st.title("CrewAI Multi-Agent Market Research & GTM Chatbot")
    st.caption(
        "Scope 2 Implementation: Head Planner • Research Agent (FastMCP + SerpAPI) • "
        "Analyst Agent (Tables/SWOT/4P-7P) • Strategy Agent (GTM Plan) • Google Docs Post-Write Validation"
    )

    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    user_prompt = st.chat_input(
        "Ask about the GTM plan, citations, n8n comparison, or type 'Plan GTM for <product>'..."
    )

    trigger_brief: ProjectBrief | None = None
    if run_brief_btn:
        trigger_brief = ProjectBrief(
            product_name=product_name,
            product_summary=product_summary,
            target_market=target_market,
            competitors=competitors_str,
            research_questions=questions_str,
            pricing_hypothesis=pricing_hypothesis,
            launch_horizon=launch_horizon,
        )
        st.session_state.messages.append(
            {
                "role": "user",
                "content": f"Run full 4-agent CrewAI GTM research & strategy flow for **{trigger_brief.product_name}**.",
            }
        )
    elif user_prompt:
        st.session_state.messages.append({"role": "user", "content": user_prompt})
        with st.chat_message("user"):
            st.markdown(user_prompt)

        if user_prompt.lower().startswith(("plan gtm", "run gtm", "research ")):
            trigger_brief = ProjectBrief(
                product_name=product_name,
                product_summary=user_prompt,
                target_market=target_market,
                competitors=competitors_str,
                research_questions=questions_str,
                pricing_hypothesis=pricing_hypothesis,
                launch_horizon=launch_horizon,
            )
        else:
            if st.session_state.active_bundle:
                reply = _answer_followup(user_prompt, st.session_state.active_bundle)
            else:
                reply = "No run is loaded yet. Click **Run GTM Planning Flow** in the sidebar or type `Plan GTM for <your product>`."
            st.session_state.messages.append({"role": "assistant", "content": reply})
            with st.chat_message("assistant"):
                st.markdown(reply)

    if trigger_brief is not None:
        with st.chat_message("assistant"):
            with st.status(
                f"Executing CrewAI Flow for {trigger_brief.product_name}...", expanded=True
            ) as status_box:

                def _cb(stage: str, message: str) -> None:
                    st.write(f"**{stage}:** {message}")

                summary, state = run_gtm_flow(
                    brief=trigger_brief,
                    settings=settings,
                    export_to_google_docs=export_gdocs,
                    export_pdf=export_pdf,
                    dry_run=dry_run,
                    progress_callback=_cb,
                )
                status_box.update(
                    label=f"Completed {summary['run_id']} in {summary['telemetry']['total_latency_minutes']} min",
                    state="complete",
                )

            bundle = _load_saved_run(Path(state.output_dir))
            st.session_state.active_bundle = bundle
            assistant_summary = (
                f"Completed **CrewAI GTM Planning Flow (`{summary['run_id']}`)** for **{trigger_brief.product_name}**!\n\n"
                f"- **Latency:** `{summary['telemetry']['total_latency_minutes']} min` (KPI < 15 min: `{summary['kpi_summary']['latency_under_15m']}`)\n"
                f"- **Estimated Cost:** `${summary['telemetry']['total_estimated_cost_usd']:.6f}` (Within Budget: `{summary['kpi_summary']['within_budget_cap']}`)\n"
                f"- **Verified Evidence:** `{summary['citation_audit']['total_evidence_items']}` items | "
                f"Source Quality: `{summary['citation_audit']['source_quality_ratio'] * 100:.0f}%` | "
                f"Broken Links: `{summary['citation_audit']['broken_links']}`\n"
                f"- **Post-Write Formatting Validation:** `{'PASSED' if summary['kpi_summary']['formatting_valid'] else 'CHECK'}` "
                f"(Zero Raw Markdown Drift: `{summary['formatting_drift_audit']['zero_raw_markdown_drift']}`)\n"
                f"- **Saved Artifacts:** `{state.output_dir}`"
            )
            if summary.get("google_doc_url"):
                assistant_summary += f"\n- **Google Doc:** [{summary['doc_title']}]({summary['google_doc_url']})"

            st.markdown(assistant_summary)
            st.session_state.messages.append({"role": "assistant", "content": assistant_summary})

    if st.session_state.active_bundle:
        _render_results_panel(st.session_state.active_bundle)


if __name__ == "__main__":
    main()
