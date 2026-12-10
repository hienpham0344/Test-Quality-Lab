"""Durable outbox repository and worker processor for artifact deletion."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.exceptions import AppError, ErrorCode
from app.core.logging import redact_secrets
from app.modules.audit.models import ArtifactCleanupOutbox, ArtifactCleanupStatus
from app.modules.reporting.csv_export import resolve_safe_artifact_path
from app.modules.reporting.models import ReportRunRecord
from app.modules.reporting.repository import load_optional_table

STALE_LOCK_TTL = timedelta(minutes=5)
_ACTIVE_STATUSES = (
    ArtifactCleanupStatus.PENDING.value,
    ArtifactCleanupStatus.PROCESSING.value,
)


@dataclass(frozen=True)
class EnqueueOutboxResult:
    dispatch_ids: list[uuid.UUID]
    newly_queued: int


@dataclass(frozen=True)
class CleanupItemOutcome:
    status: str
    retry_countdown: int | None = None
    last_error: str | None = None


class ArtifactCleanupRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def enqueue_paths(
        self,
        project_id: uuid.UUID,
        relpaths: Sequence[str],
        *,
        reason: str,
        run_id: uuid.UUID | None = None,
        max_attempts: int = 5,
    ) -> EnqueueOutboxResult:
        unique_relpaths = list(dict.fromkeys(relpaths))
        if not unique_relpaths:
            return EnqueueOutboxResult(dispatch_ids=[], newly_queued=0)

        now = utcnow()
        existing_rows = list(
            self.db.scalars(
                select(ArtifactCleanupOutbox).where(
                    ArtifactCleanupOutbox.project_id == project_id,
                    ArtifactCleanupOutbox.relpath.in_(unique_relpaths),
                    ArtifactCleanupOutbox.status.in_(_ACTIVE_STATUSES),
                )
            )
        )
        existing_by_rel = {row.relpath: row for row in existing_rows}

        dispatch_ids: list[uuid.UUID] = []
        newly_queued = 0

        use_savepoint = self.db.get_bind().dialect.name != "sqlite"

        for rel in unique_relpaths:
            existing = existing_by_rel.get(rel)
            if existing is not None:
                if existing.status == ArtifactCleanupStatus.PENDING.value:
                    dispatch_ids.append(existing.id)
                continue

            row = ArtifactCleanupOutbox(
                id=uuid.uuid4(),
                project_id=project_id,
                run_id=run_id,
                relpath=rel,
                reason=reason,
                status=ArtifactCleanupStatus.PENDING.value,
                attempts=0,
                max_attempts=max_attempts,
                next_attempt_at=now,
                created_at=now,
                updated_at=now,
            )
            if use_savepoint:
                try:
                    with self.db.begin_nested():
                        self.db.add(row)
                        self.db.flush()
                except IntegrityError:
                    active = self.db.scalar(
                        select(ArtifactCleanupOutbox).where(
                            ArtifactCleanupOutbox.project_id == project_id,
                            ArtifactCleanupOutbox.relpath == rel,
                            ArtifactCleanupOutbox.status.in_(_ACTIVE_STATUSES),
                        )
                    )
                    if active is not None and active.status == ArtifactCleanupStatus.PENDING.value:
                        dispatch_ids.append(active.id)
                    continue
            else:
                self.db.add(row)
                self.db.flush()

            dispatch_ids.append(row.id)
            newly_queued += 1

        return EnqueueOutboxResult(dispatch_ids=dispatch_ids, newly_queued=newly_queued)

    def claim_for_processing(
        self, outbox_id: uuid.UUID, now: datetime
    ) -> ArtifactCleanupOutbox | None:
        row = self.db.scalar(
            select(ArtifactCleanupOutbox)
            .where(
                ArtifactCleanupOutbox.id == outbox_id,
                ArtifactCleanupOutbox.status == ArtifactCleanupStatus.PENDING.value,
                or_(
                    ArtifactCleanupOutbox.next_attempt_at.is_(None),
                    ArtifactCleanupOutbox.next_attempt_at <= now,
                ),
            )
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return None
        row.status = ArtifactCleanupStatus.PROCESSING.value
        row.locked_at = now
        row.updated_at = now
        return row

    def reclaim_stale_and_list_due(
        self,
        now: datetime,
        *,
        stale_ttl: timedelta = STALE_LOCK_TTL,
        limit: int = 100,
    ) -> tuple[int, list[uuid.UUID]]:
        cutoff = now - stale_ttl
        stale_rows = list(
            self.db.scalars(
                select(ArtifactCleanupOutbox)
                .where(
                    ArtifactCleanupOutbox.status == ArtifactCleanupStatus.PROCESSING.value,
                    ArtifactCleanupOutbox.locked_at.is_not(None),
                    ArtifactCleanupOutbox.locked_at < cutoff,
                )
                .with_for_update(skip_locked=True)
            )
        )
        reclaimed = 0
        for row in stale_rows:
            row.attempts += 1
            row.locked_at = None
            row.updated_at = now
            if row.attempts >= row.max_attempts:
                row.status = ArtifactCleanupStatus.FAILED.value
                row.next_attempt_at = None
                row.last_error = row.last_error or "Worker processing lock timed out"
            else:
                row.status = ArtifactCleanupStatus.PENDING.value
                row.next_attempt_at = now
                if not row.last_error:
                    row.last_error = "Reclaimed stale worker lock"
            reclaimed += 1

        if reclaimed:
            self.db.commit()

        due_ids = list(
            self.db.scalars(
                select(ArtifactCleanupOutbox.id)
                .where(
                    ArtifactCleanupOutbox.status == ArtifactCleanupStatus.PENDING.value,
                    or_(
                        ArtifactCleanupOutbox.next_attempt_at.is_(None),
                        ArtifactCleanupOutbox.next_attempt_at <= now,
                    ),
                )
                .order_by(ArtifactCleanupOutbox.created_at.asc(), ArtifactCleanupOutbox.id.asc())
                .limit(limit)
            )
        )
        return reclaimed, due_ids


class ArtifactCleanupWorker:
    def __init__(self, db: Session, *, artifact_dir: str | Path) -> None:
        self.db = db
        self.repo = ArtifactCleanupRepository(db)
        self.artifact_dir = artifact_dir

    def _validate_worker_target(self, item: ArtifactCleanupOutbox) -> Path:
        effective_dir = Path(str(self.artifact_dir))
        if effective_dir.is_symlink():
            raise AppError(ErrorCode.ACCESS_DENIED, "Symlinked artifact_dir root is forbidden")
        resolved = resolve_safe_artifact_path(effective_dir, item.relpath)
        artifact_root = effective_dir.resolve()
        raw_parts = Path(item.relpath).parts
        if (
            not raw_parts
            or raw_parts[0] != str(item.project_id)
            or not resolved.is_relative_to(artifact_root / str(item.project_id))
        ):
            raise AppError(ErrorCode.ACCESS_DENIED, "Artifact path escapes project root")
        if resolved.exists() and resolved.is_dir():
            raise AppError(ErrorCode.ACCESS_DENIED, "Refusing to unlink directory")
        return resolved

    def _is_relpath_referenced(self, project_id: uuid.UUID, relpath: str) -> bool:
        report_hit = self.db.scalar(
            select(ReportRunRecord.id)
            .where(
                ReportRunRecord.project_id == project_id,
                ReportRunRecord.artifact_relpath == relpath,
            )
            .limit(1)
        )
        if report_hit is not None:
            return True

        gen_tbl = load_optional_table(self.db, "generation_runs")
        if gen_tbl is not None:
            gen_hit = self.db.execute(
                select(gen_tbl.c.id)
                .where(
                    gen_tbl.c.project_id == project_id,
                    gen_tbl.c.artifact_relpath == relpath,
                )
                .limit(1)
            ).first()
            if gen_hit is not None:
                return True
        return False

    def process_item(self, outbox_id: uuid.UUID) -> CleanupItemOutcome:
        now = utcnow()
        item = self.repo.claim_for_processing(outbox_id, now)
        if item is None:
            return CleanupItemOutcome(status="NOOP")
        self.db.commit()

        try:
            resolved = self._validate_worker_target(item)
        except AppError as exc:
            done_at = utcnow()
            safe_err = redact_secrets(exc.message)[:500]
            item.status = ArtifactCleanupStatus.FAILED.value
            item.last_error = safe_err
            item.locked_at = None
            item.next_attempt_at = None
            item.updated_at = done_at
            self.db.commit()
            return CleanupItemOutcome(
                status=ArtifactCleanupStatus.FAILED.value, last_error=safe_err
            )

        if self._is_relpath_referenced(item.project_id, item.relpath):
            done_at = utcnow()
            item.status = ArtifactCleanupStatus.SKIPPED.value
            item.completed_at = done_at
            item.locked_at = None
            item.next_attempt_at = None
            item.last_error = "Skipped: artifact still referenced in database"
            item.updated_at = done_at
            self.db.commit()
            return CleanupItemOutcome(status=ArtifactCleanupStatus.SKIPPED.value)

        try:
            resolved.unlink(missing_ok=True)
        except OSError as exc:
            err_at = utcnow()
            safe_err = redact_secrets(f"{type(exc).__name__}: {exc}")[:500]
            item.attempts += 1
            item.last_error = safe_err
            item.locked_at = None
            item.updated_at = err_at
            if item.attempts < item.max_attempts:
                backoff = min(300, 15 * (2 ** (item.attempts - 1)))
                item.status = ArtifactCleanupStatus.PENDING.value
                item.next_attempt_at = err_at + timedelta(seconds=backoff)
                self.db.commit()
                return CleanupItemOutcome(
                    status=ArtifactCleanupStatus.PENDING.value,
                    retry_countdown=backoff,
                    last_error=safe_err,
                )
            item.status = ArtifactCleanupStatus.FAILED.value
            item.next_attempt_at = None
            self.db.commit()
            return CleanupItemOutcome(
                status=ArtifactCleanupStatus.FAILED.value, last_error=safe_err
            )

        done_at = utcnow()
        item.status = ArtifactCleanupStatus.COMPLETED.value
        item.completed_at = done_at
        item.locked_at = None
        item.next_attempt_at = None
        item.last_error = None
        item.updated_at = done_at
        try:
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return CleanupItemOutcome(status=ArtifactCleanupStatus.COMPLETED.value)

    def sweep_and_process(
        self, *, stale_ttl: timedelta = STALE_LOCK_TTL, limit: int = 100
    ) -> dict[str, int]:
        reclaimed, due_ids = self.repo.reclaim_stale_and_list_due(
            utcnow(), stale_ttl=stale_ttl, limit=limit
        )
        counts = {
            "reclaimed": reclaimed,
            "completed": 0,
            "skipped": 0,
            "failed": 0,
            "retrying": 0,
        }
        for outbox_id in due_ids:
            outcome = self.process_item(outbox_id)
            if outcome.status == ArtifactCleanupStatus.COMPLETED.value:
                counts["completed"] += 1
            elif outcome.status == ArtifactCleanupStatus.SKIPPED.value:
                counts["skipped"] += 1
            elif outcome.status == ArtifactCleanupStatus.FAILED.value:
                counts["failed"] += 1
            elif outcome.status == ArtifactCleanupStatus.PENDING.value:
                counts["retrying"] += 1
        return counts
