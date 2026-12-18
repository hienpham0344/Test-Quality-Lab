from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.srs_contracts import DispatchState
from app.infrastructure.database.base import Base


class GenerationJobStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    CANCELLING = "CANCELLING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class GenerationRunStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    CANCELLING = "CANCELLING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    TIMEOUT = "TIMEOUT"
    CANCELLED = "CANCELLED"


ACTIVE_JOB_STATUSES: tuple[str, ...] = (
    GenerationJobStatus.QUEUED.value,
    GenerationJobStatus.RUNNING.value,
    GenerationJobStatus.PAUSED.value,
    GenerationJobStatus.CANCELLING.value,
)

TERMINAL_JOB_STATUSES: tuple[str, ...] = (
    GenerationJobStatus.COMPLETED.value,
    GenerationJobStatus.FAILED.value,
    GenerationJobStatus.CANCELLED.value,
)

TERMINAL_RUN_STATUSES: tuple[str, ...] = (
    GenerationRunStatus.COMPLETED.value,
    GenerationRunStatus.FAILED.value,
    GenerationRunStatus.TIMEOUT.value,
    GenerationRunStatus.CANCELLED.value,
)


class GenerationJob(Base):
    __tablename__ = "generation_jobs"
    __table_args__ = (UniqueConstraint("project_id", "request_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("experiment_snapshots.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    celery_task_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Safe dispatch failure details or provider pause details (FR-AIC-004).
    error_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class GenerationRun(Base):
    __tablename__ = "generation_runs"
    __table_args__ = (
        UniqueConstraint("job_id", "ordinal"),
        CheckConstraint("attempt_count >= 0", name="ck_generation_runs_attempts"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("generation_jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("experiment_snapshots.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    snapshot_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("experiment_snapshot_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    function_name: Mapped[str] = mapped_column(String(128), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    strategy: Mapped[str] = mapped_column(String(8), nullable=False)
    repeat_index: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # FR-GEN-002 (#39): the provider's original text, unchanged except secret redaction.
    generated_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    # FR-GEN-002 (#39): safe call metadata (model returned, finish reason, usage, prompt hashes). No secrets.
    response_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # FR-GEN-003/004 (#40): extracted pytest module and per-stage validation result.
    parsed_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    validation: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    artifact_relpath: Mapped[str | None] = mapped_column(String(512), nullable=True)
    artifact_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_info: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class GenerationAttempt(Base):
    __tablename__ = "generation_attempts"
    __table_args__ = (
        UniqueConstraint("run_id", "attempt_no", name="uq_generation_attempts_run_no"),
        Index("ix_generation_attempts_run_dispatch", "run_id", "dispatch_state"),
        CheckConstraint("attempt_no > 0", name="ck_generation_attempts_attempt_no"),
        CheckConstraint(
            "dispatch_state IN ('PREPARED', 'SENDING', 'SENT', 'NOT_SENT', 'UNKNOWN')",
            name="ck_generation_attempts_dispatch",
        ),
        CheckConstraint(
            "rendered_prompt_sha256 IS NULL OR length(rendered_prompt_sha256) = 64",
            name="ck_generation_attempts_prompt_sha",
        ),
        CheckConstraint(
            "artifact_sha256 IS NULL OR length(artifact_sha256) = 64",
            name="ck_generation_attempts_artifact_sha",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("generation_runs.id", ondelete="CASCADE")
    )
    attempt_no: Mapped[int] = mapped_column(Integer)
    dispatch_state: Mapped[str] = mapped_column(String(16), default=DispatchState.PREPARED.value)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime)
    response_received_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    rendered_prompt_redacted: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    rendered_prompt_sha256: Mapped[str | None] = mapped_column(String(64))
    validation: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    error_info: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    response_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    artifact_sha256: Mapped[str | None] = mapped_column(String(64))
