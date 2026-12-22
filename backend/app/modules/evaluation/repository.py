from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AppError, ErrorCode
from app.modules.evaluation.eligibility import MetricOutcome
from app.modules.evaluation.models import AssertionReview, MetricName, MetricRecord, RubricLabel
from app.modules.execution.models import Execution
from app.modules.experiments.models import ExperimentSnapshot, ExperimentSnapshotRun
from app.modules.generation.models import GenerationAttempt, GenerationRun


class EvaluationRepository:
    """Typed ORM repository for immutable append-only MetricRecord batches and AssertionReviews."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_snapshot_by_project(
        self, project_id: uuid.UUID, snapshot_id: uuid.UUID
    ) -> ExperimentSnapshot | None:
        stmt = select(ExperimentSnapshot).where(
            ExperimentSnapshot.id == snapshot_id,
            ExperimentSnapshot.project_id == project_id,
        )
        return self.db.scalar(stmt)

    def get_snapshot_run(self, snapshot_run_id: uuid.UUID) -> ExperimentSnapshotRun | None:
        return self.db.get(ExperimentSnapshotRun, snapshot_run_id)

    def lock_run(self, project_id: uuid.UUID, run_id: uuid.UUID) -> None:
        where = (GenerationRun.project_id == project_id, GenerationRun.id == run_id)
        if self.db.get_bind().dialect.name == "sqlite":
            self.db.execute(update(GenerationRun).where(*where).values(status=GenerationRun.status))
        else:
            self.db.scalar(select(GenerationRun.id).where(*where).with_for_update())

    def get_generation_run(self, run_id: uuid.UUID) -> GenerationRun | None:
        return self.db.get(GenerationRun, run_id)

    def list_generation_runs_for_snapshot(
        self, project_id: uuid.UUID, snapshot_id: uuid.UUID
    ) -> list[GenerationRun]:
        stmt = (
            select(GenerationRun)
            .where(
                GenerationRun.project_id == project_id,
                GenerationRun.snapshot_id == snapshot_id,
            )
            .order_by(GenerationRun.ordinal.asc(), GenerationRun.created_at.asc())
        )
        return list(self.db.scalars(stmt))

    def list_attempts_for_run(self, run_id: uuid.UUID) -> list[GenerationAttempt]:
        stmt = (
            select(GenerationAttempt)
            .where(GenerationAttempt.run_id == run_id)
            .order_by(GenerationAttempt.attempt_no.asc())
        )
        return list(self.db.scalars(stmt))

    def list_attempts_for_runs(
        self, run_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, list[GenerationAttempt]]:
        if not run_ids:
            return {}
        stmt = (
            select(GenerationAttempt)
            .where(GenerationAttempt.run_id.in_(list(run_ids)))
            .order_by(GenerationAttempt.run_id.asc(), GenerationAttempt.attempt_no.asc())
        )
        grouped: dict[uuid.UUID, list[GenerationAttempt]] = {rid: [] for rid in run_ids}
        for attempt in self.db.scalars(stmt):
            grouped.setdefault(attempt.run_id, []).append(attempt)
        return grouped

    def get_execution(self, execution_id: uuid.UUID) -> Execution | None:
        return self.db.get(Execution, execution_id)

    def list_executions_for_runs(
        self, project_id: uuid.UUID, run_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, list[Execution]]:
        if not run_ids:
            return {}
        stmt = (
            select(Execution)
            .where(
                Execution.project_id == project_id,
                Execution.generation_run_id.in_(list(run_ids)),
            )
            .order_by(Execution.created_at.desc(), Execution.id.desc())
        )
        grouped: dict[uuid.UUID, list[Execution]] = {rid: [] for rid in run_ids}
        for ex in self.db.scalars(stmt):
            if ex.generation_run_id is not None:
                grouped.setdefault(ex.generation_run_id, []).append(ex)
        return grouped

    def find_any_metric_for_run(self, run_id: uuid.UUID) -> MetricRecord | None:
        stmt = select(MetricRecord).where(MetricRecord.run_id == run_id).limit(1)
        return self.db.scalar(stmt)

    def list_batch_by_evaluation_key(
        self, project_id: uuid.UUID, evaluation_key: str
    ) -> list[MetricRecord]:
        stmt = (
            select(MetricRecord)
            .where(
                MetricRecord.project_id == project_id,
                MetricRecord.evaluation_key == evaluation_key,
            )
            .order_by(MetricRecord.metric_name.asc())
        )
        return list(self.db.scalars(stmt))

    def insert_metric_batch(
        self,
        *,
        project_id: uuid.UUID,
        snapshot_id: uuid.UUID | None,
        run_id: uuid.UUID | None,
        execution_id: uuid.UUID | None,
        evaluation_key: str,
        source_sha256: str | None,
        evaluated_at: datetime,
        items: Sequence[tuple[MetricOutcome, dict[str, Any]]],
    ) -> list[MetricRecord]:
        """Append-only batch persistence keyed by deterministic evaluation_key (BR-03)."""
        existing = self.list_batch_by_evaluation_key(project_id, evaluation_key)
        if existing:
            return existing

        persisted: list[MetricRecord] = []
        for outcome, provenance in items:
            record = MetricRecord(
                id=uuid.uuid4(),
                project_id=project_id,
                snapshot_id=snapshot_id,
                run_id=run_id,
                execution_id=execution_id,
                evaluation_key=evaluation_key,
                metric_name=outcome.metric_name.value,
                state=outcome.state.value,
                numeric_value=outcome.numeric_value,
                numerator=outcome.numerator,
                denominator=outcome.denominator,
                reason=outcome.reason,
                source_sha256=source_sha256,
                details=dict(outcome.details),
                provenance=provenance,
                evaluated_at=evaluated_at,
            )
            persisted.append(record)
        try:
            with self.db.begin_nested():
                self.db.add_all(persisted)
                self.db.flush()
        except IntegrityError:
            existing = self.list_batch_by_evaluation_key(project_id, evaluation_key)
            if not existing:
                raise
            return existing
        return persisted

    def get_latest_metrics_for_run(
        self,
        project_id: uuid.UUID,
        run_id: uuid.UUID,
        *,
        execution_id: uuid.UUID | None = None,
        strict_execution_filter: bool = False,
    ) -> list[MetricRecord]:
        """Return the latest immutable metric batch for run_id, strictly scoped by execution_id when requested."""
        conditions = [
            MetricRecord.project_id == project_id,
            MetricRecord.run_id == run_id,
        ]
        if strict_execution_filter:
            if execution_id is None:
                conditions.append(MetricRecord.execution_id.is_(None))
            else:
                conditions.append(MetricRecord.execution_id == execution_id)

        latest_stmt = (
            select(MetricRecord)
            .where(*conditions)
            .order_by(MetricRecord.evaluated_at.desc(), MetricRecord.id.desc())
            .limit(1)
        )
        head = self.db.scalar(latest_stmt)
        if head is None:
            return []

        if head.evaluation_key is not None:
            return self.list_batch_by_evaluation_key(project_id, head.evaluation_key)

        # Legacy unkeyed records fallback (strictly within the same execution_id scope).
        legacy_conditions = [
            MetricRecord.project_id == project_id,
            MetricRecord.run_id == run_id,
            MetricRecord.evaluation_key.is_(None),
        ]
        if head.execution_id is None:
            legacy_conditions.append(MetricRecord.execution_id.is_(None))
        else:
            legacy_conditions.append(MetricRecord.execution_id == head.execution_id)

        stmt = (
            select(MetricRecord)
            .where(*legacy_conditions)
            .order_by(MetricRecord.metric_name.asc())
        )
        return list(self.db.scalars(stmt))

    def list_all_metrics_for_run(
        self, project_id: uuid.UUID, run_id: uuid.UUID
    ) -> list[MetricRecord]:
        stmt = (
            select(MetricRecord)
            .where(
                MetricRecord.project_id == project_id,
                MetricRecord.run_id == run_id,
            )
            .order_by(MetricRecord.evaluated_at.asc(), MetricRecord.metric_name.asc())
        )
        return list(self.db.scalars(stmt))

    def get_latest_snapshot_aggregate_metric(
        self, project_id: uuid.UUID, snapshot_id: uuid.UUID
    ) -> MetricRecord | None:
        stmt = (
            select(MetricRecord)
            .where(
                MetricRecord.project_id == project_id,
                MetricRecord.snapshot_id == snapshot_id,
                MetricRecord.run_id.is_(None),
                MetricRecord.metric_name.in_(
                    [MetricName.GENERATION_SUCCESS_RATE.value, MetricName.GENERATION_SUCCESS.value]
                ),
            )
            .order_by(MetricRecord.evaluated_at.desc(), MetricRecord.id.desc())
            .limit(1)
        )
        return self.db.scalar(stmt)

    def find_any_review_for_run(self, run_id: uuid.UUID) -> AssertionReview | None:
        stmt = select(AssertionReview).where(AssertionReview.run_id == run_id).limit(1)
        return self.db.scalar(stmt)

    def list_assertion_reviews(
        self, project_id: uuid.UUID, run_id: uuid.UUID
    ) -> list[AssertionReview]:
        stmt = (
            select(AssertionReview)
            .where(
                AssertionReview.project_id == project_id,
                AssertionReview.run_id == run_id,
            )
            .order_by(AssertionReview.assertion_id.asc())
        )
        return list(self.db.scalars(stmt))

    def upsert_assertion_review(
        self,
        *,
        project_id: uuid.UUID,
        run_id: uuid.UUID,
        assertion_id: str,
        rubric_label: RubricLabel,
        notes: str | None,
        reviewer_id: uuid.UUID,
        now: datetime,
    ) -> AssertionReview:
        stmt = select(AssertionReview).where(
            AssertionReview.run_id == run_id,
            AssertionReview.assertion_id == assertion_id,
        )
        existing = self.db.scalar(stmt)
        if existing is not None:
            if existing.project_id != project_id:
                raise AppError(ErrorCode.NOT_FOUND, "Evaluation run not found")
            existing.rubric_label = rubric_label.value
            existing.notes = notes
            existing.reviewer_id = reviewer_id
            existing.updated_at = now
            return existing

        review = AssertionReview(
            id=uuid.uuid4(),
            project_id=project_id,
            run_id=run_id,
            assertion_id=assertion_id,
            rubric_label=rubric_label.value,
            notes=notes,
            reviewer_id=reviewer_id,
            created_at=now,
            updated_at=now,
        )
        self.db.add(review)
        return review
