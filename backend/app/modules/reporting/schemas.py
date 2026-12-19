from __future__ import annotations

import hashlib
import json
import math
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MetricStateLiteral = Literal["MEASURED", "N/A", "FAILED", "TIMEOUT"]
MetricDisplayValue = float | Literal["N/A", "FAILED", "TIMEOUT"]
ValidityLabel = Literal["PASSED", "FAILED", "TIMEOUT", "N/A"]
ComparabilityStatus = Literal[
    "COMPATIBLE", "CAUTION", "COMPARABLE", "INCOMPARABLE", "INSUFFICIENT_EVIDENCE"
]
RunStatusLiteral = Literal[
    "QUEUED",
    "PENDING",
    "RUNNING",
    "PAUSED",
    "CANCELLING",
    "COMPLETED",
    "FAILED",
    "TIMEOUT",
    "CANCELLED",
]

APPENDIX_D_METRICS: tuple[str, ...] = (
    "structural_validity",
    "syntax_validity",
    "pytest_collection",
    "runtime_pass_rate",
    "line_coverage",
    "branch_coverage",
    "mutation_score",
    "assertion_quality",
    "execution_duration",
    "generation_success_rate",
)

METRIC_UNITS: dict[str, str] = {
    "structural_validity": "percent",
    "syntax_validity": "percent",
    "pytest_collection": "percent",
    "runtime_pass_rate": "percent",
    "line_coverage": "percent",
    "branch_coverage": "percent",
    "mutation_score": "percent",
    "assertion_quality": "percent",
    "execution_duration": "seconds",
    "generation_success_rate": "percent",
}


def build_condition_key(
    *,
    source_sha256: str | None,
    dataset_sha256: str | None,
    selected_rows: list[int] | None,
    parameters: dict[str, Any] | None,
    target_source_sha256: str | None = None,
    input_mode: str | None = None,
    schema_version: str | None = None,
) -> str:
    """Deterministic hash of measurement conditions that must match before pooling."""
    effective_source = target_source_sha256 if target_source_sha256 is not None else source_sha256
    payload: dict[str, Any] = {
        "source_sha256": effective_source,
        "dataset_sha256": dataset_sha256,
        "selected_rows": sorted(selected_rows) if selected_rows is not None else None,
        "parameters": parameters,
    }
    if input_mode is not None:
        payload["input_mode"] = input_mode
    if schema_version is not None:
        payload["schema_version"] = schema_version
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:16]


def _validate_metric_pair(
    name: str, state: MetricStateLiteral, value: float | None
) -> float | None:
    if state == "MEASURED":
        if value is None or not math.isfinite(value):
            raise ValueError(f"{name}: MEASURED state requires a finite numeric value")
        return 0.0 if value == 0.0 else float(value)
    if value is not None:
        raise ValueError(f"{name}: {state} state must have numeric value None")
    return None


class ReportRunCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID | None = None
    snapshot_id: uuid.UUID | None = None
    snapshot_sha256: str | None = None
    source_id: uuid.UUID | None = None
    source_name: str | None = None
    source_sha256: str = Field(min_length=1, max_length=64)
    dataset_id: uuid.UUID | None = None
    dataset_name: str | None = None
    dataset_sha256: str | None = None
    suite_name: str = Field(min_length=1, max_length=200)
    function_name: str | None = None
    provider: str = Field(min_length=1, max_length=32)
    model: str = Field(min_length=1, max_length=120)
    strategy: str = Field(min_length=1, max_length=16)
    prompt_version: int | None = None
    prompt_sha256: str | None = None
    repeat_index: int = Field(default=1, ge=1)
    status: RunStatusLiteral = "COMPLETED"
    duration_ms: int | None = Field(default=None, ge=0)
    total_cases: int = Field(default=0, ge=0)
    completed_cases: int = Field(default=0, ge=0)
    passed_cases: int = Field(default=0, ge=0)
    failed_cases: int = Field(default=0, ge=0)
    timeout_cases: int = Field(default=0, ge=0)
    syntax_validity_state: MetricStateLiteral = "N/A"
    syntax_validity_value: float | None = None
    line_coverage_state: MetricStateLiteral = "N/A"
    line_coverage_value: float | None = None
    mutation_score_state: MetricStateLiteral = "N/A"
    mutation_score_value: float | None = None
    assertion_quality_state: MetricStateLiteral = "N/A"
    assertion_quality_value: float | None = None
    artifact_relpath: str | None = None
    artifact_sha256: str | None = None
    error_message: str | None = None

    @model_validator(mode="after")
    def _check_metrics(self) -> ReportRunCreateInput:
        self.syntax_validity_value = _validate_metric_pair(
            "syntax_validity", self.syntax_validity_state, self.syntax_validity_value
        )
        self.line_coverage_value = _validate_metric_pair(
            "line_coverage", self.line_coverage_state, self.line_coverage_value
        )
        self.mutation_score_value = _validate_metric_pair(
            "mutation_score", self.mutation_score_state, self.mutation_score_value
        )
        self.assertion_quality_value = _validate_metric_pair(
            "assertion_quality", self.assertion_quality_state, self.assertion_quality_value
        )
        return self


class RunMetricsOutput(BaseModel):
    coverage: MetricDisplayValue
    line_coverage: MetricDisplayValue
    mutation_score: MetricDisplayValue
    assertion_quality: MetricDisplayValue
    assertion_score: MetricDisplayValue
    syntax_validity: MetricDisplayValue
    validity: ValidityLabel
    structural_validity: MetricDisplayValue = "N/A"
    pytest_collection: MetricDisplayValue = "N/A"
    runtime_pass_rate: MetricDisplayValue = "N/A"
    branch_coverage: MetricDisplayValue = "N/A"
    execution_duration: MetricDisplayValue = "N/A"
    generation_success_rate: MetricDisplayValue = "N/A"


class ReportRunItemOutput(BaseModel):
    id: uuid.UUID
    generation_run_id: uuid.UUID | None = None
    execution_id: uuid.UUID | None = None
    evaluation_key: str | None = None
    target_source_sha256: str | None = None
    input_mode: str | None = None
    schema_version: str | None = None
    prompt_origin: str | None = None
    generation_latency_ms: int | None = None
    oracle_provenance: dict[str, Any] | None = None
    metric_reasons: dict[str, str] = Field(default_factory=dict)
    metric_provenance: dict[str, dict[str, Any]] = Field(default_factory=dict)
    comparability_status: ComparabilityStatus | None = None
    project_id: uuid.UUID
    snapshot_id: uuid.UUID | None
    snapshot_sha256: str | None
    source_id: uuid.UUID | None
    source_name: str | None
    source_sha256: str | None
    dataset_id: uuid.UUID | None
    dataset_name: str | None
    dataset_sha256: str | None
    dataset_revision: int | None = None
    frozen_selected_rows: list[int] | None = None
    frozen_parameters: dict[str, Any] | None = None
    condition_key: str | None = None
    suite_name: str
    function_name: str | None
    provider: str
    model: str
    strategy: str
    prompt_version: int | None
    prompt_sha256: str | None
    repeat_index: int
    status: str
    duration_ms: int | None
    total_cases: int | None = Field(default=None, ge=0)
    completed_cases: int | None = Field(default=None, ge=0)
    passed_cases: int | None = Field(default=None, ge=0)
    failed_cases: int | None = Field(default=None, ge=0)
    timeout_cases: int | None = Field(default=None, ge=0)
    error_cases: int | None = Field(default=None, ge=0)
    skipped_cases: int | None = Field(default=None, ge=0)
    metrics: RunMetricsOutput
    error_message: str | None
    created_at: datetime


class ComparabilityChecksOutput(BaseModel):
    source_consistent: bool
    dataset_consistent: bool
    single_model: bool
    balanced_samples: bool
    all_completed: bool
    schema_consistent: bool = True
    prompt_version_consistent: bool = True
    evaluator_consistent: bool = True


class ComparabilityOutput(BaseModel):
    status: ComparabilityStatus
    reasons: list[str]
    checks: ComparabilityChecksOutput
    distinct_source_sha256: list[str]
    distinct_dataset_sha256: list[str]
    distinct_models: list[str]


class StrategyComparisonRowOutput(BaseModel):
    strategy: str
    provider: str
    model: str
    function_name: str | None = None
    snapshot_id: str | None
    snapshot_sha256: str | None
    source_sha256: str | None
    target_source_sha256: str | None = None
    dataset_sha256: str | None
    schema_version: str | None = None
    prompt_version: str | int | None
    prompt_sha256: str | None
    total_runs: int
    completed_runs: int
    total_cases: int | None = Field(default=None, ge=0)
    completed_cases: int | None = Field(default=None, ge=0)
    passed_cases: int | None = Field(default=None, ge=0)
    pass_rate: MetricDisplayValue
    avg_structural_validity: MetricDisplayValue = "N/A"
    avg_syntax_validity: MetricDisplayValue = "N/A"
    avg_pytest_collection: MetricDisplayValue = "N/A"
    avg_coverage: MetricDisplayValue
    avg_branch_coverage: MetricDisplayValue = "N/A"
    avg_mutation_score: MetricDisplayValue
    avg_assertion_quality: MetricDisplayValue
    avg_execution_duration: MetricDisplayValue = "N/A"
    avg_generation_success_rate: MetricDisplayValue = "N/A"
    baseline_coverage_delta: float | Literal["N/A"]
    baseline_mutation_delta: float | Literal["N/A"]
    comparability_status: ComparabilityStatus
    comparability_reasons: list[str] = Field(default_factory=list)


class ReportSummaryOutput(BaseModel):
    project_id: uuid.UUID
    total_runs: int
    completed_runs: int
    failed_runs: int
    timeout_runs: int
    cancelled_runs: int
    queued_runs: int
    running_runs: int
    progress_pct: float
    pass_rate: MetricDisplayValue
    avg_coverage: MetricDisplayValue
    avg_mutation_score: MetricDisplayValue
    avg_assertion_quality: MetricDisplayValue
    avg_structural_validity: MetricDisplayValue = "N/A"
    avg_syntax_validity: MetricDisplayValue = "N/A"
    avg_pytest_collection: MetricDisplayValue = "N/A"
    avg_branch_coverage: MetricDisplayValue = "N/A"
    avg_execution_duration: MetricDisplayValue = "N/A"
    avg_generation_success_rate: MetricDisplayValue = "N/A"
    comparability: ComparabilityOutput
    strategy_comparison: list[StrategyComparisonRowOutput]


class ReportResultsOutput(BaseModel):
    project_id: uuid.UUID
    total_runs: int
    filtered_runs: int
    summary: ReportSummaryOutput
    comparability: ComparabilityOutput
    strategy_comparison: list[StrategyComparisonRowOutput]
    runs: list[ReportRunItemOutput]
