from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    event,
    inspect,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.exceptions import AppError, ErrorCode
from app.infrastructure.database.base import Base


class MetricName(StrEnum):
    STRUCTURAL_VALIDITY = "structural_validity"
    PYTEST_COLLECTION = "pytest_collection"
    RUNTIME_PASS_RATE = "runtime_pass_rate"
    EXECUTION_DURATION = "execution_duration"
    GENERATION_SUCCESS_RATE = "generation_success_rate"
    SYNTAX_VALIDITY = "syntax_validity"
    GENERATION_SUCCESS = "generation_success"
    LINE_COVERAGE = "line_coverage"  # statement coverage (coverage.py "lines")
    BRANCH_COVERAGE = "branch_coverage"
    MUTATION_SCORE = "mutation_score"
    ASSERTION_QUALITY = "assertion_quality"


class RubricLabel(StrEnum):
    EFFECTIVE = "EFFECTIVE"
    WEAK = "WEAK"
    TRIVIAL = "TRIVIAL"
    INCORRECT = "INCORRECT"
    NOT_APPLICABLE = "N/A"


class MetricRecord(Base):
    """Persisted per-run or snapshot-level evaluation metric preserving 0.0 vs N/A/FAILED/TIMEOUT."""

    __tablename__ = "metric_records"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "evaluation_key", "metric_name", name="uq_metric_records_batch"
        ),
        Index(
            "ix_metric_records_run_execution_time",
            "project_id",
            "run_id",
            "execution_id",
            "evaluated_at",
        ),
        CheckConstraint(
            "execution_id IS NULL OR run_id IS NOT NULL", name="ck_metric_records_execution"
        ),
        CheckConstraint(
            "state IN ('MEASURED', 'N/A', 'FAILED', 'TIMEOUT')", name="ck_metric_records_state"
        ),
        CheckConstraint(
            "(state = 'MEASURED' AND numeric_value IS NOT NULL) OR (state <> 'MEASURED' AND numeric_value IS NULL)",
            name="ck_metric_records_value",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("experiment_snapshots.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("generation_runs.id", ondelete="CASCADE"), index=True
    )
    legacy_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    execution_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("executions.id", ondelete="CASCADE")
    )
    evaluation_key: Mapped[str | None] = mapped_column(String(64), active_history=True)
    metric_name: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    numeric_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    numerator: Mapped[int | None] = mapped_column(Integer, nullable=True)
    denominator: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source_sha256: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    # NFR-REP-001 (#57): formula, tool name/version, parameters and input hashes. Nullable for old rows.
    provenance: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class AssertionReview(Base):
    """Human assertion rubric review record for FR-EVL-007."""

    __tablename__ = "assertion_reviews"
    __table_args__ = (
        UniqueConstraint("run_id", "assertion_id"),
        CheckConstraint(
            "run_id IS NOT NULL OR legacy_run_id IS NOT NULL", name="ck_assertion_reviews_run"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("generation_runs.id", ondelete="CASCADE"), index=True
    )
    legacy_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    assertion_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rubric_label: Mapped[str] = mapped_column(String(16), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


@event.listens_for(MetricRecord, "before_insert")
def _map_legacy_snapshot_id(_mapper: Any, _connection: Any, target: MetricRecord) -> None:
    # evaluation/service.py still passes the snapshot UUID in place of a generation run.
    if (
        target.evaluation_key is None
        and target.metric_name == MetricName.GENERATION_SUCCESS
        and target.run_id is not None
        and target.run_id == target.snapshot_id
    ):
        target.legacy_run_id, target.run_id = target.run_id, None


@event.listens_for(MetricRecord, "before_update")
def _guard_finalized_metric(_mapper: Any, _connection: Any, target: MetricRecord) -> None:
    # Wave 0 still upserts unkeyed records. A finalized batch cannot be unkeyed to edit it.
    history = inspect(target).attrs.evaluation_key.history
    if target.evaluation_key is not None or any(key is not None for key in history.deleted):
        raise AppError(ErrorCode.SNAPSHOT_IMMUTABLE, "Finalized metrics are immutable")


def __getattr__(name: str) -> Any:
    # eligibility imports MetricName from this module, so defer the re-export.
    if name == "MetricState":
        from app.modules.evaluation.eligibility import MetricState

        return MetricState
    raise AttributeError(name)
