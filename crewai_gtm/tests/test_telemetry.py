"""Unit tests for Scope 1-compatible cost & latency telemetry tracking."""

from __future__ import annotations

import pytest

from crewai_gtm.config import SCOPE1_BASELINE_COST_USD, SCOPE1_BASELINE_LATENCY_MINUTES
from crewai_gtm.telemetry import BudgetCapExceededError, TelemetryTracker


def test_telemetry_matches_scope1_schema_and_baseline() -> None:
    tracker = TelemetryTracker(
        run_id="GTM-CREW-TEST-0001",
        model="openai/gpt-4.1-mini",
        budget_cap_usd=1.00,
        max_tokens_per_call=2048,
    )

    s1 = tracker.record_stage(
        "Head Planner",
        input_text="a" * 400,
        output_text="b" * 800,
        latency_ms_override=1200,
    )
    assert s1.estimated_tokens == 300
    assert s1.estimated_cost_usd == pytest.approx(0.00018, abs=1e-6)

    s2 = tracker.record_stage(
        "Research Agent",
        input_text="c" * 800,
        output_text="d" * 3200,
        latency_ms_override=4500,
        extra_metrics={
            "evidence_count": 7,
            "uncited_claims_flagged": 0,
            "source_quality_ratio": 1.0,
            "broken_links": 0,
        },
    )
    assert s2.evidence_count == 7
    assert s2.broken_links == 0

    final = tracker.finalize(total_latency_ms_override=90_000)
    data = final.model_dump()

    assert data["run_id"] == "GTM-CREW-TEST-0001"
    assert data["framework"] == "crewai"
    assert data["total_latency_minutes"] == 1.5
    assert data["kpi_latency_under_15m"] is True
    assert data["kpi_within_budget"] is True
    assert len(data["stages"]) == 2

    comp = data["scope1_baseline_comparison"]
    assert comp["scope1_latency_minutes"] == SCOPE1_BASELINE_LATENCY_MINUTES
    assert comp["scope1_cost_usd"] == SCOPE1_BASELINE_COST_USD
    assert comp["latency_delta_minutes"] == pytest.approx(1.5 - SCOPE1_BASELINE_LATENCY_MINUTES, abs=0.01)


def test_telemetry_enforces_budget_cap() -> None:
    tracker = TelemetryTracker(budget_cap_usd=0.0001)
    with pytest.raises(BudgetCapExceededError):
        tracker.record_stage(
            "Strategy Agent",
            input_text="x" * 2000,
            output_text="y" * 2000,
            latency_ms_override=500,
        )
