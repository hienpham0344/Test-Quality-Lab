from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.srs_contracts import DispatchState
from app.modules.experiments.models import Experiment, ExperimentSnapshot, ExperimentSnapshotRun
from app.modules.generation.models import (
    ACTIVE_JOB_STATUSES,
    GenerationAttempt,
    GenerationJob,
    GenerationJobStatus,
    GenerationRun,
    GenerationRunStatus,
)
from app.modules.projects.models import Project


class GenerationRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    @property
    def is_sqlite(self) -> bool:
        return self.db.get_bind().dialect.name == "sqlite"

    def commit(self) -> None:
        self.db.commit()

    def flush(self) -> None:
        self.db.flush()

    def rollback(self) -> None:
        self.db.rollback()

    def refresh(self, job: GenerationJob) -> None:
        self.db.refresh(job)

    def get_owner(self, project_id: uuid.UUID) -> uuid.UUID | None:
        return self.db.scalar(select(Project.owner_id).where(Project.id == project_id))

    def lock_job(
        self, job_id: uuid.UUID, project_id: uuid.UUID | None = None
    ) -> GenerationJob | None:
        conditions = [GenerationJob.id == job_id]
        if project_id is not None:
            conditions.append(GenerationJob.project_id == project_id)
        if self.is_sqlite:
            # SQLite ignores SELECT FOR UPDATE. Start the write transaction before reading.
            self.db.execute(
                update(GenerationJob)
                .where(*conditions)
                .values(status=GenerationJob.status)
                .execution_options(synchronize_session=False)
            )
        return self.db.scalar(
            select(GenerationJob)
            .where(*conditions)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def lock_run(self, job_id: uuid.UUID, run_id: uuid.UUID) -> GenerationRun:
        return self.db.scalars(
            select(GenerationRun)
            .where(GenerationRun.job_id == job_id, GenerationRun.id == run_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).one()

    def transition_run(
        self,
        run: GenerationRun,
        expected: str,
        status: str,
        at: datetime,
    ) -> bool:
        changed = self.db.scalar(
            update(GenerationRun)
            .where(
                GenerationRun.id == run.id,
                GenerationRun.job_id == run.job_id,
                GenerationRun.status == expected,
            )
            .values(status=status, updated_at=at)
            .returning(GenerationRun.id)
            .execution_options(synchronize_session="fetch")
        )
        return changed is not None

    def prepare_attempt(
        self, job_id: uuid.UUID, run_id: uuid.UUID, at: datetime
    ) -> GenerationAttempt | None:
        job = self.lock_job(job_id)
        if job is None or job.status != GenerationJobStatus.RUNNING:
            return None
        run = self.lock_run(job_id, run_id)
        if not self.transition_run(
            run, GenerationRunStatus.QUEUED, GenerationRunStatus.RUNNING, at
        ):
            return None
        run.started_at = run.started_at or at
        run.attempt_count += 1
        run.error_info = None
        attempt = GenerationAttempt(
            id=uuid.uuid4(),
            run_id=run_id,
            attempt_no=run.attempt_count,
            dispatch_state=DispatchState.PREPARED,
            created_at=at,
        )
        self.db.add(attempt)
        return attempt

    def mark_sending(
        self,
        job_id: uuid.UUID,
        run_id: uuid.UUID,
        attempt_id: uuid.UUID,
        rendered: dict[str, Any],
        digest: str,
        at: datetime,
    ) -> bool:
        job = self.lock_job(job_id)
        if job is None or job.status != GenerationJobStatus.RUNNING:
            return False
        run = self.lock_run(job_id, run_id)
        if run.status != GenerationRunStatus.RUNNING:
            return False
        return (
            self.db.scalar(
                update(GenerationAttempt)
                .where(
                    GenerationAttempt.id == attempt_id,
                    GenerationAttempt.run_id == run_id,
                    GenerationAttempt.dispatch_state == DispatchState.PREPARED,
                )
                .values(
                    dispatch_state=DispatchState.SENDING,
                    dispatched_at=at,
                    rendered_prompt_redacted=rendered,
                    rendered_prompt_sha256=digest,
                )
                .returning(GenerationAttempt.id)
            )
            is not None
        )

    def get_attempt(self, attempt_id: uuid.UUID) -> GenerationAttempt:
        return self.db.scalars(
            select(GenerationAttempt)
            .where(GenerationAttempt.id == attempt_id)
            .execution_options(populate_existing=True)
        ).one()

    def attempts_by_run(self, run_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[GenerationAttempt]]:
        attempts: dict[uuid.UUID, list[GenerationAttempt]] = {}
        for start in range(0, len(run_ids), 500):
            stmt = (
                select(GenerationAttempt)
                .where(GenerationAttempt.run_id.in_(run_ids[start : start + 500]))
                .order_by(GenerationAttempt.attempt_no)
            )
            for attempt in self.db.scalars(stmt):
                attempts.setdefault(attempt.run_id, []).append(attempt)
        return attempts

    def target_digests(self, project_id: uuid.UUID) -> dict[uuid.UUID, str]:
        return dict(
            self.db.execute(
                select(GenerationRun.id, ExperimentSnapshotRun.target_source_sha256)
                .join(
                    ExperimentSnapshotRun, GenerationRun.snapshot_run_id == ExperimentSnapshotRun.id
                )
                .where(GenerationRun.project_id == project_id)
            ).all()
        )

    def close_prepared(self, run_id: uuid.UUID, error: dict[str, Any], at: datetime) -> None:
        self.db.execute(
            update(GenerationAttempt)
            .where(
                GenerationAttempt.run_id == run_id,
                GenerationAttempt.dispatch_state == DispatchState.PREPARED,
            )
            .values(dispatch_state=DispatchState.NOT_SENT, error_info=error, finished_at=at)
        )

    def cancel_runs(self, job: GenerationJob, error: dict[str, Any], at: datetime) -> None:
        in_flight = False
        for run in self.list_job_runs(job.id, lock=True):
            if run.status not in (
                GenerationRunStatus.RUNNING,
                GenerationRunStatus.QUEUED,
                GenerationRunStatus.PAUSED,
            ):
                continue
            sending = (
                run.status == GenerationRunStatus.RUNNING
                and self.db.scalar(
                    select(GenerationAttempt.id).where(
                        GenerationAttempt.run_id == run.id,
                        GenerationAttempt.dispatch_state == DispatchState.SENDING,
                    )
                )
                is not None
            )
            status = GenerationRunStatus.CANCELLING if sending else GenerationRunStatus.CANCELLED
            if self.transition_run(run, run.status, status, at):
                in_flight |= sending
                if not sending:
                    run.finished_at = at
                    run.error_info = error
                    self.close_prepared(run.id, error, at)
        job.status = GenerationJobStatus.CANCELLING if in_flight else GenerationJobStatus.CANCELLED

    def resume_paused(self, job: GenerationJob, at: datetime) -> None:
        for run in self.list_job_runs(job.id, lock=True):
            if run.status == GenerationRunStatus.PAUSED or (
                run.status == GenerationRunStatus.FAILED
                and (run.error_info or {}).get("code")
                in ("PROVIDER_QUOTA_EXHAUSTED", "PROVIDER_RATE_LIMITED")
            ):
                if self.transition_run(run, run.status, GenerationRunStatus.QUEUED, at):
                    run.finished_at = None
                    run.error_info = None
        job.status = GenerationJobStatus.QUEUED
        job.updated_at = at
        job.celery_task_id = None
        job.error_summary = None

    def add_job(self, job: GenerationJob) -> None:
        self.db.add(job)

    def add_runs(self, runs: list[GenerationRun]) -> None:
        self.db.add_all(runs)

    def get_job_by_id(self, job_id: uuid.UUID) -> GenerationJob | None:
        return self.db.scalar(select(GenerationJob).where(GenerationJob.id == job_id))

    def get_project_job(self, project_id: uuid.UUID, job_id: uuid.UUID) -> GenerationJob | None:
        stmt = select(GenerationJob).where(
            GenerationJob.id == job_id,
            GenerationJob.project_id == project_id,
        )
        return self.db.scalar(stmt)

    def get_project_run(self, project_id: uuid.UUID, run_id: uuid.UUID) -> GenerationRun | None:
        stmt = select(GenerationRun).where(
            GenerationRun.id == run_id,
            GenerationRun.project_id == project_id,
        )
        return self.db.scalar(stmt)

    def get_job_by_request_id(self, project_id: uuid.UUID, request_id: str) -> GenerationJob | None:
        stmt = select(GenerationJob).where(
            GenerationJob.project_id == project_id,
            GenerationJob.request_id == request_id,
        )
        return self.db.scalar(stmt)

    def get_active_job_for_snapshot(self, snapshot_id: uuid.UUID) -> GenerationJob | None:
        stmt = select(GenerationJob).where(
            GenerationJob.snapshot_id == snapshot_id,
            GenerationJob.status.in_(ACTIVE_JOB_STATUSES),
        )
        return self.db.scalar(stmt)

    def list_project_jobs(self, project_id: uuid.UUID) -> list[GenerationJob]:
        stmt = (
            select(GenerationJob)
            .where(GenerationJob.project_id == project_id)
            .order_by(GenerationJob.created_at.desc(), GenerationJob.id.asc())
        )
        return list(self.db.scalars(stmt))

    def list_project_runs(self, project_id: uuid.UUID) -> list[GenerationRun]:
        stmt = (
            select(GenerationRun)
            .where(GenerationRun.project_id == project_id)
            .order_by(
                GenerationRun.created_at.desc(),
                GenerationRun.ordinal.asc(),
                GenerationRun.id.asc(),
            )
        )
        return list(self.db.scalars(stmt))

    def list_job_runs(self, job_id: uuid.UUID, *, lock: bool = False) -> list[GenerationRun]:
        stmt = (
            select(GenerationRun)
            .where(GenerationRun.job_id == job_id)
            .order_by(GenerationRun.ordinal.asc())
        )
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return list(self.db.scalars(stmt))

    def get_project_snapshot(
        self, project_id: uuid.UUID, snapshot_id: uuid.UUID, *, lock: bool = False
    ) -> ExperimentSnapshot | None:
        stmt = select(ExperimentSnapshot).where(
            ExperimentSnapshot.id == snapshot_id,
            ExperimentSnapshot.project_id == project_id,
        )
        return self.db.scalar(stmt.with_for_update() if lock else stmt)

    def get_snapshot_by_id(self, snapshot_id: uuid.UUID) -> ExperimentSnapshot | None:
        return self.db.scalar(
            select(ExperimentSnapshot).where(ExperimentSnapshot.id == snapshot_id)
        )

    def list_project_snapshots(self, project_id: uuid.UUID) -> list[tuple[ExperimentSnapshot, str]]:
        stmt = (
            select(ExperimentSnapshot, Experiment.name)
            .join(Experiment, Experiment.id == ExperimentSnapshot.experiment_id)
            .where(ExperimentSnapshot.project_id == project_id)
            .order_by(
                ExperimentSnapshot.created_at.desc(),
                ExperimentSnapshot.snapshot_number.desc(),
            )
        )
        return [(row[0], row[1]) for row in self.db.execute(stmt).all()]

    def list_snapshot_runs(self, snapshot_id: uuid.UUID) -> list[ExperimentSnapshotRun]:
        stmt = (
            select(ExperimentSnapshotRun)
            .where(ExperimentSnapshotRun.snapshot_id == snapshot_id)
            .order_by(ExperimentSnapshotRun.ordinal.asc())
        )
        return list(self.db.scalars(stmt))

    def load_plan(
        self, snapshot_id: uuid.UUID
    ) -> tuple[ExperimentSnapshot, dict[uuid.UUID, ExperimentSnapshotRun]]:
        # Immutable records can be reused across commits without reopening a transaction.
        snapshot = self.db.scalars(
            select(ExperimentSnapshot).where(ExperimentSnapshot.id == snapshot_id)
        ).one()
        plans = self.list_snapshot_runs(snapshot_id)
        self.db.expunge(snapshot)
        for plan in plans:
            self.db.expunge(plan)
        return snapshot, {plan.id: plan for plan in plans}
