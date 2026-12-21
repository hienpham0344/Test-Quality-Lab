"""Metric states, domain invariants, and eligibility gating (FR-EVL-001, Issue #52)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.core.logging import redact_secrets
from app.modules.evaluation.models import MetricName

SANDBOX_DISABLE_REASON = "Untrusted execution is disabled by sandbox security policy"


class MetricState(StrEnum):
    MEASURED = "MEASURED"
    NOT_APPLICABLE = "N/A"
    FAILED = "FAILED"
    TIMEOUT = "TIMEOUT"


class RunLifecycleStatus(StrEnum):
    QUEUED = "QUEUED"
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    CANCELLING = "CANCELLING"
    CANCELLED = "CANCELLED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    TIMEOUT = "TIMEOUT"


STATIC_METRICS: frozenset[MetricName] = frozenset(
    {
        MetricName.STRUCTURAL_VALIDITY,
        MetricName.SYNTAX_VALIDITY,
        MetricName.ASSERTION_QUALITY,
        MetricName.GENERATION_SUCCESS_RATE,
        MetricName.GENERATION_SUCCESS,
    }
)

DYNAMIC_RUNTIME_METRICS: frozenset[MetricName] = frozenset(
    {
        MetricName.PYTEST_COLLECTION,
        MetricName.RUNTIME_PASS_RATE,
        MetricName.LINE_COVERAGE,
        MetricName.BRANCH_COVERAGE,
        MetricName.MUTATION_SCORE,
        MetricName.EXECUTION_DURATION,
    }
)

_NON_ELIGIBLE_ACTIVE_OR_CANCELLED: frozenset[RunLifecycleStatus] = frozenset(
    {
        RunLifecycleStatus.QUEUED,
        RunLifecycleStatus.PENDING,
        RunLifecycleStatus.RUNNING,
        RunLifecycleStatus.PAUSED,
        RunLifecycleStatus.CANCELLING,
        RunLifecycleStatus.CANCELLED,
    }
)


def _clean_reason(reason: str | None) -> str | None:
    if reason is None:
        return None
    cleaned = redact_secrets(reason.strip())
    if not cleaned:
        return None
    return cleaned[:500]


@dataclass(frozen=True)
class MetricOutcome:
    """Immutable metric outcome enforcing 0.0 vs N/A, FAILED, and TIMEOUT invariants."""

    metric_name: MetricName
    state: MetricState
    numeric_value: float | None = None
    numerator: int | None = None
    denominator: int | None = None
    reason: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        cleaned_reason = _clean_reason(self.reason)
        object.__setattr__(self, "reason", cleaned_reason)

        if self.numerator is not None:
            if isinstance(self.numerator, bool) or not isinstance(self.numerator, int) or self.numerator < 0:
                raise ValueError("MetricOutcome.numerator must be a non-negative int or None")
        if self.denominator is not None:
            if (
                isinstance(self.denominator, bool)
                or not isinstance(self.denominator, int)
                or self.denominator < 0
            ):
                raise ValueError("MetricOutcome.denominator must be a non-negative int or None")

        if self.state == MetricState.MEASURED:
            if (
                self.numeric_value is None
                or isinstance(self.numeric_value, bool)
                or not isinstance(self.numeric_value, (int, float))
            ):
                raise ValueError("MEASURED MetricOutcome requires a finite numeric_value")
            as_float = float(self.numeric_value)
            if not math.isfinite(as_float):
                raise ValueError("MEASURED MetricOutcome requires a finite float (got NaN/Inf)")
            # Normalize -0.0 -> 0.0 and preserve 0.0 distinctly as float
            if as_float == 0.0:
                as_float = 0.0
            if (
                self.metric_name != MetricName.EXECUTION_DURATION
                and self.denominator is not None
                and self.denominator <= 0
            ):
                raise ValueError("MEASURED ratio MetricOutcome requires a positive denominator")
            object.__setattr__(self, "numeric_value", as_float)
        else:
            if self.numeric_value is not None:
                raise ValueError(
                    f"State '{self.state.value}' requires numeric_value=None (got {self.numeric_value!r})"
                )
            if not cleaned_reason:
                raise ValueError(f"State '{self.state.value}' requires a non-empty reason")


@dataclass(frozen=True)
class CoverageTracePayload:
    """Verified structured line-coverage trace payload (never invokes untrusted code)."""

    covered_lines: int
    total_lines: int
    covered_ranges: list[str] = field(default_factory=list)
    missed_ranges: list[str] = field(default_factory=list)
    runner_status: str = "COMPLETED"
    error_message: str | None = None
    verified: bool = True


def normalize_run_status(run_status: RunLifecycleStatus | str) -> RunLifecycleStatus:
    if isinstance(run_status, RunLifecycleStatus):
        return run_status
    try:
        return RunLifecycleStatus(str(run_status).strip().upper())
    except ValueError as exc:
        raise ValueError(f"Unsupported run lifecycle status: {run_status!r}") from exc


def check_metric_eligibility(
    metric_name: MetricName,
    run_status: RunLifecycleStatus | str,
    *,
    execution_enabled: bool = False,
    has_verified_runtime_trace: bool = False,
    failure_reason: str | None = None,
) -> MetricOutcome | None:
    """Return None when eligible to compute metric, or the terminal gated MetricOutcome."""
    status = normalize_run_status(run_status)

    if status in _NON_ELIGIBLE_ACTIVE_OR_CANCELLED:
        return MetricOutcome(
            metric_name=metric_name,
            state=MetricState.NOT_APPLICABLE,
            numeric_value=None,
            reason=f"Run is in state '{status.value}' and not eligible for metric evaluation",
        )

    if status == RunLifecycleStatus.TIMEOUT:
        return MetricOutcome(
            metric_name=metric_name,
            state=MetricState.TIMEOUT,
            numeric_value=None,
            reason=failure_reason or "Run timed out before metric evaluation completed",
        )

    if status == RunLifecycleStatus.FAILED:
        return MetricOutcome(
            metric_name=metric_name,
            state=MetricState.FAILED,
            numeric_value=None,
            reason=failure_reason or "Run failed before metric evaluation could complete",
        )

    # Enabling execution cannot turn an unverified mutation report into a measurement.
    if metric_name in DYNAMIC_RUNTIME_METRICS and not has_verified_runtime_trace and (
        not execution_enabled or metric_name == MetricName.MUTATION_SCORE
    ):
        return MetricOutcome(
            metric_name=metric_name,
            state=MetricState.NOT_APPLICABLE,
            numeric_value=None,
            reason=SANDBOX_DISABLE_REASON,
        )

    return None


def score_line_coverage(
    run_status: RunLifecycleStatus | str,
    trace: CoverageTracePayload | None = None,
    *,
    execution_enabled: bool = False,
    failure_reason: str | None = None,
) -> MetricOutcome:
    """Score structured line coverage trace while failing closed when execution is disabled."""
    has_verified = trace is not None and trace.verified
    gated = check_metric_eligibility(
        MetricName.LINE_COVERAGE,
        run_status,
        execution_enabled=execution_enabled,
        has_verified_runtime_trace=has_verified,
        failure_reason=failure_reason,
    )
    if gated is not None:
        return gated

    if trace is None:
        return MetricOutcome(
            metric_name=MetricName.LINE_COVERAGE,
            state=MetricState.NOT_APPLICABLE,
            numeric_value=None,
            reason="Line coverage trace is not available for this run",
        )

    runner_state = trace.runner_status.strip().upper()
    if runner_state == "TIMEOUT":
        return MetricOutcome(
            metric_name=MetricName.LINE_COVERAGE,
            state=MetricState.TIMEOUT,
            numeric_value=None,
            reason=trace.error_message or "Coverage runner timed out",
        )
    if runner_state in {"FAILED", "ERROR"}:
        return MetricOutcome(
            metric_name=MetricName.LINE_COVERAGE,
            state=MetricState.FAILED,
            numeric_value=None,
            reason=trace.error_message or "Coverage runner failed with an error",
        )

    if trace.covered_lines < 0 or trace.total_lines < 0 or trace.covered_lines > trace.total_lines:
        raise ValueError(
            f"Invalid coverage counts: covered_lines={trace.covered_lines}, total_lines={trace.total_lines}"
        )

    details = {
        "covered_lines": trace.covered_lines,
        "total_lines": trace.total_lines,
        "covered_ranges": list(trace.covered_ranges),
        "missed_ranges": list(trace.missed_ranges),
    }

    if trace.total_lines == 0:
        return MetricOutcome(
            metric_name=MetricName.LINE_COVERAGE,
            state=MetricState.NOT_APPLICABLE,
            numeric_value=None,
            numerator=0,
            denominator=0,
            reason="No executable statements in target source",
            details=details,
        )

    pct = round((trace.covered_lines / trace.total_lines) * 100.0, 2)
    return MetricOutcome(
        metric_name=MetricName.LINE_COVERAGE,
        state=MetricState.MEASURED,
        numeric_value=pct,
        numerator=trace.covered_lines,
        denominator=trace.total_lines,
        details={"unit": "percent", **details},
    )


@dataclass(frozen=True)
class CollectionTracePayload:
    """Verified pytest --collect-only evidence from internal sandbox runner."""

    collected_count: int
    collection_passed: bool = True
    collected_nodeids: list[str] = field(default_factory=list)
    runner_status: str = "COMPLETED"
    error_message: str | None = None
    tool_version: str | None = None
    verified: bool = True


@dataclass(frozen=True)
class RuntimeExecutionPayload:
    """Verified pytest case outcome counters from internal sandbox runner."""

    passed: int
    failed: int
    error: int
    skipped: int = 0
    timeout: int = 0
    runner_status: str = "COMPLETED"
    error_message: str | None = None
    tool_version: str | None = None
    verified: bool = True


@dataclass(frozen=True)
class RunnerDurationPayload:
    """Verified monotonic runner duration in milliseconds (never LLM latency or workspace prep)."""

    duration_ms: int | None
    runner_status: str = "COMPLETED"
    error_message: str | None = None
    verified: bool = True


def score_pytest_collection(
    *,
    syntax_valid_artifacts: int,
    trace: CollectionTracePayload | None = None,
    execution_enabled: bool = False,
    hash_mismatch_reason: str | None = None,
) -> MetricOutcome:
    """Appendix D #3: runner_collected_artifacts / syntax_valid_artifacts * 100 (never static AST)."""
    if syntax_valid_artifacts < 0:
        raise ValueError("syntax_valid_artifacts must be non-negative")
    if hash_mismatch_reason:
        return MetricOutcome(
            metric_name=MetricName.PYTEST_COLLECTION,
            state=MetricState.FAILED,
            reason=hash_mismatch_reason,
            details={"unit": "percent", "syntax_valid_artifacts": syntax_valid_artifacts},
        )
    if syntax_valid_artifacts == 0:
        return MetricOutcome(
            metric_name=MetricName.PYTEST_COLLECTION,
            state=MetricState.NOT_APPLICABLE,
            numerator=0,
            denominator=0,
            reason="No syntax-valid artifact available for pytest collection",
            details={"unit": "percent", "syntax_valid_artifacts": 0},
        )
    if trace is None or not (execution_enabled or trace.verified):
        return MetricOutcome(
            metric_name=MetricName.PYTEST_COLLECTION,
            state=MetricState.NOT_APPLICABLE,
            reason=SANDBOX_DISABLE_REASON,
            details={"unit": "percent", "syntax_valid_artifacts": syntax_valid_artifacts},
        )
    runner_state = trace.runner_status.strip().upper()
    details = {
        "unit": "percent",
        "collected_count": trace.collected_count,
        "collection_passed": trace.collection_passed,
        "collected_nodeids": list(trace.collected_nodeids),
        "syntax_valid_artifacts": syntax_valid_artifacts,
    }
    if runner_state == "TIMEOUT":
        return MetricOutcome(
            metric_name=MetricName.PYTEST_COLLECTION,
            state=MetricState.TIMEOUT,
            reason=trace.error_message or "Pytest collection runner timed out",
            details=details,
        )
    if runner_state in {"FAILED", "ERROR"}:
        return MetricOutcome(
            metric_name=MetricName.PYTEST_COLLECTION,
            state=MetricState.FAILED,
            reason=trace.error_message or "Pytest collection runner failed",
            details=details,
        )
    collected_artifacts = 1 if (trace.collection_passed and trace.collected_count > 0) else 0
    if collected_artifacts > syntax_valid_artifacts:
        collected_artifacts = syntax_valid_artifacts
    pct = round((collected_artifacts / syntax_valid_artifacts) * 100.0, 2)
    return MetricOutcome(
        metric_name=MetricName.PYTEST_COLLECTION,
        state=MetricState.MEASURED,
        numeric_value=pct,
        numerator=collected_artifacts,
        denominator=syntax_valid_artifacts,
        reason=(
            None
            if collected_artifacts == syntax_valid_artifacts
            else (trace.error_message or "Pytest collection reported zero runnable test items")
        ),
        details=details,
    )


def score_runtime_pass_rate(
    trace: RuntimeExecutionPayload | None = None,
    *,
    execution_enabled: bool = False,
    hash_mismatch_reason: str | None = None,
) -> MetricOutcome:
    """Appendix D #4: Passed / (Passed + Failed + Error) * 100 (Skipped and Timeout excluded)."""
    if hash_mismatch_reason:
        return MetricOutcome(
            metric_name=MetricName.RUNTIME_PASS_RATE,
            state=MetricState.FAILED,
            reason=hash_mismatch_reason,
            details={"unit": "percent"},
        )
    if trace is None or not (execution_enabled or trace.verified):
        return MetricOutcome(
            metric_name=MetricName.RUNTIME_PASS_RATE,
            state=MetricState.NOT_APPLICABLE,
            reason=SANDBOX_DISABLE_REASON,
            details={"unit": "percent"},
        )
    for field_name, val in (
        ("passed", trace.passed),
        ("failed", trace.failed),
        ("error", trace.error),
        ("skipped", trace.skipped),
        ("timeout", trace.timeout),
    ):
        if isinstance(val, bool) or not isinstance(val, int) or val < 0:
            raise ValueError(f"Runtime count '{field_name}' must be a non-negative integer")

    runner_state = trace.runner_status.strip().upper()
    denominator = trace.passed + trace.failed + trace.error
    details = {
        "unit": "percent",
        "passed": trace.passed,
        "failed": trace.failed,
        "error": trace.error,
        "skipped": trace.skipped,
        "timeout": trace.timeout,
        "denominator": denominator,
    }
    if runner_state in {"FAILED", "ERROR"}:
        return MetricOutcome(
            metric_name=MetricName.RUNTIME_PASS_RATE,
            state=MetricState.FAILED,
            reason=trace.error_message or "Test runner failed before producing valid test outcomes",
            details=details,
        )
    if runner_state == "TIMEOUT" or denominator == 0:
        reason = (
            trace.error_message
            or (
                "Suite timed out before completing valid test execution"
                if runner_state == "TIMEOUT"
                else "No completed Passed/Failed/Error test cases (Skipped and Timeout excluded)"
            )
        )
        return MetricOutcome(
            metric_name=MetricName.RUNTIME_PASS_RATE,
            state=MetricState.NOT_APPLICABLE,
            numerator=0,
            denominator=0,
            reason=reason,
            details=details,
        )
    pct = round((trace.passed / denominator) * 100.0, 2)
    return MetricOutcome(
        metric_name=MetricName.RUNTIME_PASS_RATE,
        state=MetricState.MEASURED,
        numeric_value=pct,
        numerator=trace.passed,
        denominator=denominator,
        details=details,
    )


def score_execution_duration(
    trace: RunnerDurationPayload | None = None,
    *,
    execution_enabled: bool = False,
    hash_mismatch_reason: str | None = None,
) -> MetricOutcome:
    """Appendix D #9: (runner_end - runner_start) in seconds (never queue time or LLM latency)."""
    if hash_mismatch_reason:
        return MetricOutcome(
            metric_name=MetricName.EXECUTION_DURATION,
            state=MetricState.FAILED,
            reason=hash_mismatch_reason,
            details={"unit": "seconds"},
        )
    if trace is None or not (execution_enabled or trace.verified):
        return MetricOutcome(
            metric_name=MetricName.EXECUTION_DURATION,
            state=MetricState.NOT_APPLICABLE,
            reason=SANDBOX_DISABLE_REASON,
            details={"unit": "seconds"},
        )
    runner_state = trace.runner_status.strip().upper()
    details = {"unit": "seconds", "duration_ms": trace.duration_ms}
    if runner_state == "TIMEOUT":
        return MetricOutcome(
            metric_name=MetricName.EXECUTION_DURATION,
            state=MetricState.TIMEOUT,
            reason=trace.error_message or "Execution runner timed out",
            details=details,
        )
    if runner_state in {"FAILED", "ERROR"}:
        return MetricOutcome(
            metric_name=MetricName.EXECUTION_DURATION,
            state=MetricState.FAILED,
            reason=trace.error_message or "Execution runner failed",
            details=details,
        )
    if runner_state != "COMPLETED" or trace.duration_ms is None:
        return MetricOutcome(
            metric_name=MetricName.EXECUTION_DURATION,
            state=MetricState.NOT_APPLICABLE,
            reason="Runner execution timestamps are unavailable",
            details=details,
        )
    if isinstance(trace.duration_ms, bool) or not isinstance(trace.duration_ms, int) or trace.duration_ms < 0:
        raise ValueError(f"Invalid runner duration_ms: {trace.duration_ms!r}")
    seconds = trace.duration_ms / 1000.0
    return MetricOutcome(
        metric_name=MetricName.EXECUTION_DURATION,
        state=MetricState.MEASURED,
        numeric_value=seconds,
        details=details,
    )
