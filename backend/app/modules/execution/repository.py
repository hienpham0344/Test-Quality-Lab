from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, load_only

from app.modules.evaluation.models import MetricName, MetricRecord
from app.modules.execution.models import STARTED_STATUSES, Execution, ExecutionStatus
from app.modules.experiments.models import ExperimentSnapshot, ExperimentSnapshotRun
from app.modules.generation.models import GenerationRun, GenerationRunStatus
from app.modules.projects.models import Project

_LATEST = (MetricRecord.evaluated_at.desc(), MetricRecord.id.desc())
_METRIC_FIELDS = load_only(
    MetricRecord.run_id, MetricRecord.execution_id, MetricRecord.snapshot_id,
    MetricRecord.metric_name, MetricRecord.state, MetricRecord.numeric_value,
)


class ExecutionRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def add(self, execution: Execution) -> None:
        self.db.add(execution)

    def get(self, execution_id: uuid.UUID) -> Execution | None:
        return self.db.get(Execution, execution_id)

    def get_project(self, project_id: uuid.UUID) -> Project | None:
        return self.db.get(Project, project_id)

    def lock(self, execution_id: uuid.UUID) -> Execution | None:
        """Current row, locked until commit, so worker and cancel never overwrite each other's status."""
        return self.db.scalar(
            select(Execution).where(Execution.id == execution_id)
            .with_for_update().execution_options(populate_existing=True)
        )

    def list_started_before(self, cutoff: datetime) -> list[uuid.UUID]:
        """Active executions whose worker must have stopped by now."""
        return list(self.db.scalars(
            select(Execution.id).where(
                Execution.status.in_([s.value for s in STARTED_STATUSES]), Execution.started_at < cutoff
            )
        ))

    def get_project_execution(self, project_id: uuid.UUID, execution_id: uuid.UUID) -> Execution | None:
        return self.db.scalar(
            select(Execution).where(Execution.id == execution_id, Execution.project_id == project_id)
        )

    def list_project(self, project_id: uuid.UUID) -> list[Execution]:
        return list(self.db.scalars(
            select(Execution)
            .where(Execution.project_id == project_id)
            .order_by(Execution.created_at.desc(), Execution.id.desc())
        ))

    def latest_metric_batches(
        self, project_id: uuid.UUID, executions: list[Execution],
    ) -> dict[uuid.UUID, dict[str, MetricRecord]]:
        """Fetch whole batches in bulk, matching the evaluator's ordering and legacy null keys."""
        if not executions:
            return {}
        blocked_runs = {
            e.generation_run_id for e in executions
            if e.status == ExecutionStatus.BLOCKED and e.generation_run_id is not None
        }
        ranked = select(
            MetricRecord.id,
            func.first_value(MetricRecord.evaluation_key).over(
                partition_by=(MetricRecord.run_id, MetricRecord.execution_id), order_by=_LATEST,
            ).label("latest_key"),
        ).where(
            MetricRecord.project_id == project_id,
            or_(
                MetricRecord.execution_id.in_([e.id for e in executions]),
                and_(MetricRecord.execution_id.is_(None), MetricRecord.run_id.in_(blocked_runs)),
            ),
        ).subquery()
        query = (
            select(MetricRecord, GenerationRun.snapshot_id)
            .join(ranked, ranked.c.id == MetricRecord.id)
            .join(GenerationRun, GenerationRun.id == MetricRecord.run_id)
            .where(
                GenerationRun.project_id == project_id,
                MetricRecord.evaluation_key.is_not_distinct_from(ranked.c.latest_key),
            )
            .options(_METRIC_FIELDS)
            .order_by(*_LATEST)
        )
        batches: dict[tuple[uuid.UUID, uuid.UUID | None], dict[str, MetricRecord]] = {}
        snapshots: dict[uuid.UUID, uuid.UUID] = {}
        for record, snapshot_id in self.db.execute(query):
            if record.run_id is None:
                continue
            run_batch = batches.setdefault((record.run_id, record.execution_id), {})
            run_batch.setdefault(record.metric_name, record)
            snapshots[record.run_id] = snapshot_id

        result: dict[uuid.UUID, dict[str, MetricRecord]] = {}
        missing_success: dict[uuid.UUID, uuid.UUID] = {}
        for execution in executions:
            run_id = execution.generation_run_id
            if run_id is None:
                continue
            batch = batches.get((run_id, execution.id))
            if not batch and execution.status == ExecutionStatus.BLOCKED:
                batch = batches.get((run_id, None))
            if not batch:
                continue
            result[execution.id] = dict(batch)
            if MetricName.GENERATION_SUCCESS_RATE not in batch and MetricName.GENERATION_SUCCESS not in batch:
                missing_success[execution.id] = snapshots[run_id]

        if missing_success:
            success = self._latest_snapshot_success(project_id, set(missing_success.values()))
            for execution_id, snapshot_id in missing_success.items():
                if snapshot_id in success:
                    result[execution_id][MetricName.GENERATION_SUCCESS_RATE] = success[snapshot_id]
        return result

    def _latest_snapshot_success(
        self, project_id: uuid.UUID, snapshot_ids: set[uuid.UUID],
    ) -> dict[uuid.UUID, MetricRecord]:
        ranked = select(
            MetricRecord.id,
            func.row_number().over(partition_by=MetricRecord.snapshot_id, order_by=_LATEST).label("position"),
        ).where(
            MetricRecord.project_id == project_id,
            MetricRecord.snapshot_id.in_(snapshot_ids),
            MetricRecord.run_id.is_(None),
            MetricRecord.metric_name.in_([MetricName.GENERATION_SUCCESS_RATE, MetricName.GENERATION_SUCCESS]),
        ).subquery()
        records = self.db.scalars(
            select(MetricRecord).join(ranked, ranked.c.id == MetricRecord.id)
            .where(ranked.c.position == 1).options(_METRIC_FIELDS)
        )
        return {r.snapshot_id: r for r in records if r.snapshot_id is not None}

    def get_project_run(self, project_id: uuid.UUID, run_id: uuid.UUID) -> GenerationRun | None:
        return self.db.scalar(
            select(GenerationRun).where(GenerationRun.id == run_id, GenerationRun.project_id == project_id)
        )

    def get_run(self, run_id: uuid.UUID) -> GenerationRun | None:
        return self.db.get(GenerationRun, run_id)

    def get_snapshot(self, snapshot_id: uuid.UUID) -> ExperimentSnapshot | None:
        return self.db.get(ExperimentSnapshot, snapshot_id)

    def get_snapshot_run(self, snapshot_run_id: uuid.UUID) -> ExperimentSnapshotRun | None:
        return self.db.get(ExperimentSnapshotRun, snapshot_run_id)

    def latest_eligible_run(self, project_id: uuid.UUID) -> GenerationRun | None:
        """Newest COMPLETED generation run whose artifact passed every static check (FR-GEN-004)."""
        runs = self.db.scalars(
            select(GenerationRun)
            .where(
                GenerationRun.project_id == project_id,
                GenerationRun.status == GenerationRunStatus.COMPLETED.value,
                GenerationRun.parsed_code.is_not(None),
            )
            .order_by(GenerationRun.finished_at.desc(), GenerationRun.id.desc())
        )
        return next((run for run in runs if (run.validation or {}).get("eligible") is True), None)
