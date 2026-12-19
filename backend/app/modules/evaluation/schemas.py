from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.evaluation.assertions import AssertionStrength, AssertionType
from app.modules.evaluation.eligibility import MetricState
from app.modules.evaluation.models import MetricName, RubricLabel
from app.modules.evaluation.mutation import MutantStatus, MutationOperator


class EvaluateRunInput(BaseModel):
    """Public HTTP run evaluation trigger: accepts only an owned execution_id (anti-spoofing H02)."""

    model_config = ConfigDict(extra="forbid")

    execution_id: uuid.UUID | None = None


class SnapshotGenerationSuccessInput(BaseModel):
    """Public HTTP snapshot generation-success trigger: forbids client-supplied run overrides (H02)."""

    model_config = ConfigDict(extra="forbid")


class MetricRecordOutput(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    snapshot_id: uuid.UUID | None
    run_id: uuid.UUID | None = None
    execution_id: uuid.UUID | None = None
    evaluation_key: str | None = Field(default=None, max_length=64)
    legacy_run_id: uuid.UUID | None = None
    metric_name: MetricName
    state: MetricState
    numeric_value: float | None
    numerator: int | None
    denominator: int | None
    reason: str | None
    source_sha256: str | None = None
    details: dict[str, Any]
    provenance: dict[str, Any] | None = None
    evaluated_at: datetime


class AssertionItemOutput(BaseModel):
    id: str
    test_case: str
    statement: str
    type: AssertionType
    line: int
    status: str
    strength: AssertionStrength
    explanation: str
    rubric_label: RubricLabel | None = None


class AssertionDetailsOutput(BaseModel):
    score: float | None
    summary: dict[str, Any]
    assertions: list[AssertionItemOutput]
    unavailable_reason: str | None


class MutantItemOutput(BaseModel):
    id: str
    operator: MutationOperator
    line: int
    original: str
    mutated: str
    status: MutantStatus
    killed_by: str | None


class MutationDetailsOutput(BaseModel):
    mutants: list[MutantItemOutput]
    summary: dict[str, int]


class CoverageDetailsOutput(BaseModel):
    covered_lines: int
    total_lines: int
    covered_ranges: list[str]
    missed_ranges: list[str]
    # FR-EVL-003 (#53): branch arcs; None when the run has no branch report.
    covered_branches: int | None = None
    total_branches: int | None = None
    missing_arcs: list[str] = Field(default_factory=list)


class RunEvaluationOutput(BaseModel):
    project_id: uuid.UUID
    run_id: uuid.UUID
    execution_id: uuid.UUID | None = None
    evaluation_key: str | None = Field(default=None, max_length=64)
    evaluation_scope: Literal["execution", "run"] = "run"
    snapshot_id: uuid.UUID | None
    source_sha256: str | None = None
    evaluated_at: datetime
    metric_records: list[MetricRecordOutput]
    assertion_details: AssertionDetailsOutput
    mutation_details: MutationDetailsOutput | None
    coverage_details: CoverageDetailsOutput | None


class SnapshotGenerationSuccessOutput(BaseModel):
    project_id: uuid.UUID
    snapshot_id: uuid.UUID
    source_sha256: str | None = None
    total_planned_runs: int
    dispatched_runs: int = 0
    evaluated_runs: int
    valid_runs: int
    metric: MetricRecordOutput


class AssertionReviewItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assertion_id: str = Field(min_length=1, max_length=64)
    rubric_label: RubricLabel
    notes: str | None = Field(default=None, max_length=4000)


class AssertionReviewBatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviews: list[AssertionReviewItemInput] = Field(min_length=1)


class AssertionReviewOutput(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    run_id: uuid.UUID | None = None
    legacy_run_id: uuid.UUID | None = None
    assertion_id: str
    rubric_label: RubricLabel
    notes: str | None
    reviewer_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class AssertionReviewListOutput(BaseModel):
    project_id: uuid.UUID
    run_id: uuid.UUID
    reviews: list[AssertionReviewOutput]
