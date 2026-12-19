from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, computed_field, model_validator

from app.core.srs_contracts import MAX_PLANNED_RUNS, MAX_TARGET_FUNCTIONS, ExperimentInputMode
from app.infrastructure.llm import GenerationParameters, ProviderId
from app.modules.experiments.frozen import derive_experiment_input_mode
from app.modules.prompts.models import StrategyCode


class ModelTargetInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: ProviderId
    model: str = Field(min_length=1, max_length=120)


class ExperimentConfigInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: uuid.UUID | None = None
    source_revision: StrictInt | None = Field(default=None, gt=0)
    function_names: list[str] = Field(min_length=1, max_length=MAX_TARGET_FUNCTIONS)
    dataset_id: uuid.UUID | None = None
    dataset_revision: StrictInt | None = Field(default=None, gt=0)
    selected_rows: list[StrictInt] | None = None
    models: list[ModelTargetInput] = Field(min_length=1, max_length=50)
    strategies: list[StrategyCode] = Field(min_length=1, max_length=5)
    repeats: StrictInt = Field(default=1, ge=1, le=MAX_PLANNED_RUNS)
    parameters: GenerationParameters = Field(default_factory=GenerationParameters)

    @property
    def input_mode(self) -> ExperimentInputMode:
        return derive_experiment_input_mode(self.source_id, self.dataset_id)

    @model_validator(mode="after")
    def _check_source(self) -> ExperimentConfigInput:
        if (self.source_id is None) != (self.source_revision is None):
            raise ValueError("Source ID and revision must be provided together")
        if self.input_mode == ExperimentInputMode.CSV_ONLY and self.dataset_revision is None:
            raise ValueError("CSV_ONLY requires a dataset revision")
        return self


class ExperimentCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    config: ExperimentConfigInput


class ExperimentPatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    config: ExperimentConfigInput | None = None


class ExperimentValidationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    normalized_config: ExperimentConfigInput
    run_count: int
    can_freeze: bool
    missing_credentials: list[ProviderId]
    unapproved_strategies: list[StrategyCode]


class ExperimentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str | None
    config: ExperimentConfigInput
    run_count: int
    latest_snapshot_number: int
    created_at: datetime
    updated_at: datetime


class ExperimentStatus(StrEnum):
    """Derived experiment status (FR-PRJ-003 summary, FR-EXP-006); never stored."""

    DRAFT = "DRAFT"  # no frozen snapshot yet
    READY = "READY"  # frozen, no generation job started
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    CANCELLING = "CANCELLING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class ExperimentSortOrder(StrEnum):
    ASC = "asc"
    DESC = "desc"


class ExperimentListItem(ExperimentOutput):
    """One row of `GET /projects/{id}/experiments` (#83)."""

    status: ExperimentStatus
    runs_total: int
    runs_done: int
    runs_failed: int


class SnapshotRunOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    ordinal: int
    function_name: str
    target_source_sha256: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")
    function_line: int
    provider: ProviderId
    model: str
    strategy: StrategyCode
    prompt_version: int
    prompt_sha256: str
    rendered_prompt_sha256: str
    repeat_index: int
    run_hash: str


class SnapshotSummaryOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    experiment_id: uuid.UUID
    project_id: uuid.UUID
    snapshot_number: int
    source_id: uuid.UUID | None = None
    source_revision: int | None = None
    source_sha256: str | None = None
    dataset_id: uuid.UUID | None
    dataset_revision: int | None
    dataset_sha256: str | None
    repeats: int
    run_count: int
    snapshot_sha256: str
    created_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def input_mode(self) -> ExperimentInputMode:
        return derive_experiment_input_mode(self.source_id, self.dataset_id)


class SnapshotDetailOutput(SnapshotSummaryOutput):
    frozen_code: str | None = None
    frozen_functions: list[dict[str, Any]]
    frozen_rows: list[dict[str, Any]] | None
    frozen_selected_rows: list[int] | None
    frozen_models: list[dict[str, Any]]
    frozen_parameters: GenerationParameters
    frozen_prompts: dict[str, dict[str, Any]]
    runs: list[SnapshotRunOutput]
