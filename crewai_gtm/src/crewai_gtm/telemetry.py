"""Per-run cost & latency telemetry tracker matching Scope 1 (n8n) exact metrics schema."""

from __future__ import annotations

import math
import secrets
import time
from datetime import UTC, datetime
from typing import Any

from crewai_gtm.config import SCOPE1_BASELINE_COST_USD, SCOPE1_BASELINE_LATENCY_MINUTES
from crewai_gtm.models import RunTelemetry, StageTelemetry


class BudgetCapExceededError(RuntimeError):
    """Raised when cumulative run cost exceeds the configured budget cap."""


def generate_run_id(prefix: str = "GTM-CREW") -> str:
    """Generate a unique run identifier matching Scope 1's timestamped run ID style."""
    stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
    suffix = secrets.token_hex(2).upper()
    return f"{prefix}-{stamp}-{suffix}"


class TelemetryTracker:
    """Tracks per-stage and cumulative latency, tokens, cost, and Scope 1 baseline deltas."""

    def __init__(
        self,
        *,
        run_id: str | None = None,
        model: str = "openai/gpt-4.1-mini",
        budget_cap_usd: float = 1.00,
        max_tokens_per_call: int = 2048,
        cost_per_million_tokens_usd: float = 0.60,
    ) -> None:
        now = datetime.now(UTC)
        now_ms = int(now.timestamp() * 1000)
        self.run_id = run_id or generate_run_id()
        self.cost_per_million_tokens_usd = cost_per_million_tokens_usd
        self._start_perf = time.perf_counter()
        self._last_stage_perf = self._start_perf

        self._telemetry = RunTelemetry(
            run_id=self.run_id,
            framework="crewai",
            started_at_iso=now.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
            started_at_ms=now_ms,
            budget_cap_usd=budget_cap_usd,
            max_tokens_per_call=max_tokens_per_call,
            model=model,
        )

    @property
    def telemetry(self) -> RunTelemetry:
        return self._telemetry

    def estimate_tokens(self, input_text: str, output_text: str) -> int:
        """Estimate token count using the exact Scope 1 formula: ceil((in + out) / 4)."""
        return math.ceil((len(input_text or "") + len(output_text or "")) / 4)

    def estimate_cost(self, tokens: int) -> float:
        """Estimate cost in USD using the exact Scope 1 rate ($0.60 / 1M tokens by default)."""
        return round((tokens / 1_000_000) * self.cost_per_million_tokens_usd, 6)

    def record_stage(
        self,
        stage_name: str,
        *,
        input_text: str,
        output_text: str,
        actual_tokens: int | None = None,
        latency_ms_override: int | None = None,
        extra_metrics: dict[str, Any] | None = None,
    ) -> StageTelemetry:
        """Record a completed workflow stage and enforce the budget cap."""
        now_perf = time.perf_counter()
        if latency_ms_override is not None:
            stage_latency_ms = max(0, int(latency_ms_override))
        else:
            stage_latency_ms = max(1, int(round((now_perf - self._last_stage_perf) * 1000)))
        self._last_stage_perf = now_perf

        est_tokens = (
            actual_tokens
            if actual_tokens is not None and actual_tokens > 0
            else self.estimate_tokens(input_text, output_text)
        )
        est_cost = self.estimate_cost(est_tokens)
        completed_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

        stage_kwargs: dict[str, Any] = {
            "stage": stage_name,
            "completed_at_iso": completed_iso,
            "latency_ms": stage_latency_ms,
            "estimated_tokens": est_tokens,
            "estimated_cost_usd": est_cost,
            "actual_tokens": actual_tokens,
        }
        if extra_metrics:
            for key in (
                "evidence_count",
                "uncited_claims_flagged",
                "source_quality_ratio",
                "broken_links",
            ):
                if key in extra_metrics:
                    stage_kwargs[key] = extra_metrics[key]

        stage_record = StageTelemetry(**stage_kwargs)
        self._telemetry.stages.append(stage_record)
        self._telemetry.total_estimated_tokens += est_tokens
        self._telemetry.total_estimated_cost_usd = round(
            self._telemetry.total_estimated_cost_usd + est_cost, 6
        )

        if self._telemetry.total_estimated_cost_usd > self._telemetry.budget_cap_usd:
            self._telemetry.kpi_within_budget = False
            raise BudgetCapExceededError(
                f"Budget cap exceeded after {stage_name}: "
                f"${self._telemetry.total_estimated_cost_usd:.6f} > "
                f"${self._telemetry.budget_cap_usd:.2f}"
            )

        return stage_record

    def finalize(self, total_latency_ms_override: int | None = None) -> RunTelemetry:
        """Finalize total latency, KPI flags, and Scope 1 baseline comparison."""
        if total_latency_ms_override is not None:
            total_ms = max(0, int(total_latency_ms_override))
        else:
            total_ms = max(1, int(round((time.perf_counter() - self._start_perf) * 1000)))

        total_minutes = round(total_ms / 60_000, 2)
        self._telemetry.total_latency_ms = total_ms
        self._telemetry.total_latency_minutes = total_minutes
        self._telemetry.kpi_latency_under_15m = total_ms < (15 * 60 * 1000)
        self._telemetry.kpi_within_budget = (
            self._telemetry.total_estimated_cost_usd <= self._telemetry.budget_cap_usd
        )

        latency_delta = round(total_minutes - SCOPE1_BASELINE_LATENCY_MINUTES, 2)
        cost_delta = round(
            self._telemetry.total_estimated_cost_usd - SCOPE1_BASELINE_COST_USD, 6
        )
        self._telemetry.scope1_baseline_comparison = {
            "scope1_framework": "n8n",
            "scope1_latency_minutes": SCOPE1_BASELINE_LATENCY_MINUTES,
            "scope1_cost_usd": SCOPE1_BASELINE_COST_USD,
            "scope2_framework": "crewai",
            "scope2_latency_minutes": total_minutes,
            "scope2_cost_usd": self._telemetry.total_estimated_cost_usd,
            "latency_delta_minutes": latency_delta,
            "cost_delta_usd": cost_delta,
        }
        return self._telemetry

    def to_dict(self) -> dict[str, Any]:
        """Serialize telemetry into the Scope 1 compatible dictionary."""
        return self._telemetry.model_dump()
