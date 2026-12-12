"""Unit tests for durable artifact cleanup outbox, Celery tasks, Beat sweep, and worker edge cases."""

from __future__ import annotations

import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from celery.exceptions import Retry
from kombu.exceptions import OperationalError
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.exceptions import AppError, ErrorCode
from app.infrastructure.queue import artifact_cleanup as artifact_cleanup_queue
from app.infrastructure.queue.celery_app import celery_app
from app.jobs import tasks
from app.modules.audit.cleanup import ArtifactCleanupRepository, ArtifactCleanupWorker
from app.modules.audit.integrity import IntegrityService
from app.modules.audit.models import ArtifactCleanupOutbox, ArtifactCleanupStatus, AuditEvent
from app.modules.projects.models import Project
from app.modules.reporting.models import ReportRunRecord
from app.modules.reporting.schemas import ReportRunCreateInput
from app.modules.reporting.service import ReportingService


def _create_project(db: Session, owner_id: uuid.UUID, name: str = "Cleanup Proj") -> Project:
    now = utcnow()
    project = Project(
        id=uuid.uuid4(),
        owner_id=owner_id,
        name=name,
        description=None,
        current_revision=1,
        created_at=now,
        updated_at=now,
    )
    db.add(project)
    db.commit()
    return project


def _seed_report_run(
    db: Session, owner_id: uuid.UUID, project_id: uuid.UUID, relpath: str
) -> ReportRunRecord:
    svc = ReportingService(db, enqueue_cleanup_fn=None)
    return svc.record_run_result(
        owner_id,
        project_id,
        ReportRunCreateInput(
            source_sha256="a" * 64,
            suite_name="UnitCleanupSuite",
            provider="groq",
            model="llama-3.3-70b-versatile",
            strategy="L1",
            status="COMPLETED",
            artifact_relpath=relpath,
            artifact_sha256="b" * 64,
        ),
    )


def test_beat_schedule_registers_artifact_sweep_and_enqueue_helper(monkeypatch: Any) -> None:
    scheduled = celery_app.conf.beat_schedule["artifact-sweep-cleanup"]
    assert scheduled["task"] == "artifact.sweep_cleanup"

    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    monkeypatch.setattr(
        celery_app, "send_task", lambda *args, **kwargs: calls.append((args, kwargs))
    )

    assert artifact_cleanup_queue.enqueue_artifact_cleanup([]) is None
    assert calls == []

    oid = uuid.uuid4()
    artifact_cleanup_queue.enqueue_artifact_cleanup([oid])
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert args == ("artifact.process_cleanup",)
    assert kwargs["args"] == [[str(oid)]]
    assert kwargs["ignore_result"] is True
    assert kwargs["retry"] is False


def test_delete_run_result_rolls_back_cleanly_on_db_commit_failure(
    db: Session, auth: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    user = auth.register_verified("rollback-run@example.com")
    project = _create_project(db, user.id)
    artifact_dir = tmp_path / "artifacts"
    relpath = f"{project.id}/job-1/run-1.py"
    target = artifact_dir / relpath
    target.parent.mkdir(parents=True)
    target.write_text("def test_ok(): assert True\n", encoding="utf-8")

    run = _seed_report_run(db, user.id, project.id, relpath)
    dispatched: list[list[uuid.UUID]] = []
    svc = ReportingService(
        db,
        artifact_dir=str(artifact_dir),
        enqueue_cleanup_fn=lambda ids: dispatched.append(ids),
    )

    def fail_commit() -> None:
        raise RuntimeError("simulated DB commit failure")

    monkeypatch.setattr(db, "commit", fail_commit)

    with pytest.raises(RuntimeError, match="simulated DB commit failure"):
        svc.delete_run_result(user.id, project.id, run.id)

    monkeypatch.undo()
    assert target.exists()
    assert dispatched == []
    assert db.get(ReportRunRecord, run.id) is not None
    assert list(db.scalars(select(ArtifactCleanupOutbox))) == []
    assert (
        list(db.scalars(select(AuditEvent).where(AuditEvent.action == "report.result_deleted")))
        == []
    )


def test_cleanup_orphan_artifacts_rolls_back_on_commit_failure_and_dry_run_is_readonly(
    db: Session, auth: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    user = auth.register_verified("rollback-orphan@example.com")
    project = _create_project(db, user.id)
    artifact_dir = tmp_path / "artifacts"
    orphan = artifact_dir / str(project.id) / "orphan.py"
    orphan.parent.mkdir(parents=True)
    orphan.write_text("# orphan\n", encoding="utf-8")

    dispatched: list[list[uuid.UUID]] = []
    integrity = IntegrityService(db, enqueue_cleanup_fn=lambda ids: dispatched.append(ids))

    preview = integrity.cleanup_orphan_artifacts(
        user.id, project.id, str(artifact_dir), dry_run=True
    )
    assert preview.dry_run is True
    assert preview.deleted_count == 0
    assert preview.queued_count == 0
    assert preview.orphan_files == [f"{project.id}/orphan.py"]
    assert dispatched == []
    assert list(db.scalars(select(ArtifactCleanupOutbox))) == []
    assert (
        list(db.scalars(select(AuditEvent).where(AuditEvent.action == "system.artifact_cleanup")))
        == []
    )

    def fail_commit() -> None:
        raise RuntimeError("simulated DB commit failure")

    monkeypatch.setattr(db, "commit", fail_commit)
    with pytest.raises(RuntimeError, match="simulated DB commit failure"):
        integrity.cleanup_orphan_artifacts(user.id, project.id, str(artifact_dir), dry_run=False)

    monkeypatch.undo()
    assert orphan.exists()
    assert dispatched == []
    assert list(db.scalars(select(ArtifactCleanupOutbox))) == []
    assert (
        list(db.scalars(select(AuditEvent).where(AuditEvent.action == "system.artifact_cleanup")))
        == []
    )


def test_broker_interruption_persists_outbox_and_beat_sweep_recovers(
    engine: Engine, db: Session, auth: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    user = auth.register_verified("broker-outage@example.com")
    project = _create_project(db, user.id)
    artifact_dir = tmp_path / "artifacts"
    relpath = f"{project.id}/job-2/run-2.py"
    target = artifact_dir / relpath
    target.parent.mkdir(parents=True)
    target.write_text("def test_x(): assert 1 == 1\n", encoding="utf-8")
    run = _seed_report_run(db, user.id, project.id, relpath)

    def broken_broker(_: list[uuid.UUID]) -> None:
        raise OperationalError("Redis unavailable")

    svc = ReportingService(db, artifact_dir=str(artifact_dir), enqueue_cleanup_fn=broken_broker)
    summary = svc.delete_run_result(user.id, project.id, run.id)
    assert summary.total_runs == 0
    assert target.exists()

    outbox = db.scalar(select(ArtifactCleanupOutbox))
    assert outbox is not None
    assert outbox.status == ArtifactCleanupStatus.PENDING.value
    assert outbox.reason == "run_deleted"

    monkeypatch.setattr(tasks, "SessionLocal", lambda: Session(engine))
    monkeypatch.setattr(tasks, "_worker_settings", lambda: Settings(artifact_dir=str(artifact_dir)))
    sweep_res = tasks.sweep_artifact_cleanup.run()
    assert sweep_res["completed"] == 1
    assert not target.exists()

    db.expire_all()
    refreshed = db.get(ArtifactCleanupOutbox, outbox.id)
    assert refreshed is not None
    assert refreshed.status == ArtifactCleanupStatus.COMPLETED.value
    assert refreshed.completed_at is not None


def test_active_dedupe_prevents_duplicate_pending_rows_and_allows_requeue_after_completion(
    db: Session, auth: Any, tmp_path: Path
) -> None:
    user = auth.register_verified("dedupe@example.com")
    project = _create_project(db, user.id)
    artifact_dir = tmp_path / "artifacts"
    orphan = artifact_dir / str(project.id) / "dup.py"
    orphan.parent.mkdir(parents=True)
    orphan.write_text("# dup\n", encoding="utf-8")

    integrity = IntegrityService(db, enqueue_cleanup_fn=None)
    first = integrity.cleanup_orphan_artifacts(user.id, project.id, str(artifact_dir), dry_run=False)
    second = integrity.cleanup_orphan_artifacts(
        user.id, project.id, str(artifact_dir), dry_run=False
    )
    assert first.queued_count == 1
    assert second.queued_count == 0
    assert len(list(db.scalars(select(ArtifactCleanupOutbox)))) == 1

    ArtifactCleanupWorker(db, artifact_dir=artifact_dir).sweep_and_process()
    assert not orphan.exists()

    # Recreate file at same relpath -> new cleanup request must be allowed
    orphan.write_text("# recreated\n", encoding="utf-8")
    third = integrity.cleanup_orphan_artifacts(user.id, project.id, str(artifact_dir), dry_run=False)
    assert third.queued_count == 1
    assert len(list(db.scalars(select(ArtifactCleanupOutbox)))) == 2


def test_worker_retries_on_oserror_redacts_error_and_marks_failed_at_max_attempts(
    engine: Engine, db: Session, auth: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    user = auth.register_verified("retry-worker@example.com")
    project = _create_project(db, user.id)
    artifact_dir = tmp_path / "artifacts"
    relpath = f"{project.id}/job-3/locked.py"
    target = artifact_dir / relpath
    target.parent.mkdir(parents=True)
    target.write_text("# locked\n", encoding="utf-8")

    repo = ArtifactCleanupRepository(db)
    enq = repo.enqueue_paths(project.id, [relpath], reason="orphan_cleanup", max_attempts=3)
    db.commit()
    outbox_id = enq.dispatch_ids[0]

    def fail_unlink(self: Path, *, missing_ok: bool = False) -> None:
        if self == target.resolve():
            raise PermissionError("Operation not permitted; key=sk-abcdefghijklmnop123456")

    monkeypatch.setattr(Path, "unlink", fail_unlink)
    monkeypatch.setattr(tasks, "SessionLocal", lambda: Session(engine))
    monkeypatch.setattr(tasks, "_worker_settings", lambda: Settings(artifact_dir=str(artifact_dir)))

    # Attempt 1 -> Celery Retry(countdown=15)
    tasks.process_artifact_cleanup.push_request(
        called_directly=False, retries=0, is_eager=True, args=([str(outbox_id)],), kwargs={}
    )
    try:
        with pytest.raises(Retry) as retry_1:
            tasks.process_artifact_cleanup.run([str(outbox_id)])
    finally:
        tasks.process_artifact_cleanup.pop_request()
    assert retry_1.value.when == 15

    db.expire_all()
    row = db.get(ArtifactCleanupOutbox, outbox_id)
    assert row is not None
    assert row.status == ArtifactCleanupStatus.PENDING.value
    assert row.attempts == 1
    assert row.last_error is not None
    assert "PermissionError" in row.last_error
    assert "sk-abcdefghijklmnop123456" not in row.last_error

    # Attempt 2 -> make due, Celery Retry(countdown=30)
    row.next_attempt_at = utcnow() - timedelta(seconds=1)
    db.commit()
    tasks.process_artifact_cleanup.push_request(
        called_directly=False, retries=1, is_eager=True, args=([str(outbox_id)],), kwargs={}
    )
    try:
        with pytest.raises(Retry) as retry_2:
            tasks.process_artifact_cleanup.run([str(outbox_id)])
    finally:
        tasks.process_artifact_cleanup.pop_request()
    assert retry_2.value.when == 30

    # Attempt 3 (max_attempts=3) -> FAILED terminal state, no Retry raised
    db.expire_all()
    row = db.get(ArtifactCleanupOutbox, outbox_id)
    assert row is not None
    row.next_attempt_at = utcnow() - timedelta(seconds=1)
    db.commit()
    tasks.process_artifact_cleanup.push_request(
        called_directly=False, retries=2, is_eager=True, args=([str(outbox_id)],), kwargs={}
    )
    try:
        res_3 = tasks.process_artifact_cleanup.run([str(outbox_id)])
    finally:
        tasks.process_artifact_cleanup.pop_request()
    assert res_3["failed"] == 1

    db.expire_all()
    row = db.get(ArtifactCleanupOutbox, outbox_id)
    assert row is not None
    assert row.status == ArtifactCleanupStatus.FAILED.value
    assert row.attempts == 3
    assert row.next_attempt_at is None
    assert target.exists()


def test_worker_db_commit_failure_recovery_and_already_deleted_file_idempotency(
    engine: Engine, db: Session, auth: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    user = auth.register_verified("commit-recover@example.com")
    project = _create_project(db, user.id)
    artifact_dir = tmp_path / "artifacts"

    # Case A: File already deleted before worker runs
    rel_missing = f"{project.id}/already-gone.py"
    enq_missing = ArtifactCleanupRepository(db).enqueue_paths(
        project.id, [rel_missing], reason="run_deleted"
    )
    db.commit()
    missing_id = enq_missing.dispatch_ids[0]

    monkeypatch.setattr(tasks, "SessionLocal", lambda: Session(engine))
    monkeypatch.setattr(tasks, "_worker_settings", lambda: Settings(artifact_dir=str(artifact_dir)))
    res_missing = tasks.process_artifact_cleanup.run([str(missing_id)])
    assert res_missing["completed"] == 1
    assert db.get(ArtifactCleanupOutbox, missing_id).status == ArtifactCleanupStatus.COMPLETED.value

    # Case B: File unlinked, then worker DB commit fails -> Beat reclaims stale PROCESSING and completes idempotently
    rel_crash = f"{project.id}/crash-after-unlink.py"
    crash_file = artifact_dir / rel_crash
    crash_file.parent.mkdir(parents=True, exist_ok=True)
    crash_file.write_text("# crash\n", encoding="utf-8")
    enq_crash = ArtifactCleanupRepository(db).enqueue_paths(
        project.id, [rel_crash], reason="orphan_cleanup"
    )
    db.commit()
    crash_id = enq_crash.dispatch_ids[0]

    worker_session = Session(engine)
    real_commit = worker_session.commit
    commit_calls = 0

    def fail_second_commit() -> None:
        nonlocal commit_calls
        commit_calls += 1
        if commit_calls == 2:
            raise RuntimeError("lost DB connection after unlink")
        real_commit()

    monkeypatch.setattr(worker_session, "commit", fail_second_commit)
    with pytest.raises(RuntimeError, match="lost DB connection after unlink"):
        ArtifactCleanupWorker(worker_session, artifact_dir=artifact_dir).process_item(crash_id)
    worker_session.close()

    assert not crash_file.exists()
    db.expire_all()
    stuck = db.get(ArtifactCleanupOutbox, crash_id)
    assert stuck is not None
    assert stuck.status == ArtifactCleanupStatus.PROCESSING.value
    stuck.locked_at = utcnow() - timedelta(minutes=6)
    db.commit()

    sweep_res = tasks.sweep_artifact_cleanup.run()
    assert sweep_res["reclaimed"] == 1
    assert sweep_res["completed"] == 1

    db.expire_all()
    recovered = db.get(ArtifactCleanupOutbox, crash_id)
    assert recovered is not None
    assert recovered.status == ArtifactCleanupStatus.COMPLETED.value
    assert recovered.attempts == 1

    # Case C: Stale PROCESSING row at max_attempts-1 transitions to FAILED on sweep
    exhausted_rel = f"{project.id}/exhausted-stale.py"
    exhausted_file = artifact_dir / exhausted_rel
    exhausted_file.write_text("# keep\n", encoding="utf-8")
    stale_row = ArtifactCleanupOutbox(
        id=uuid.uuid4(),
        project_id=project.id,
        run_id=None,
        relpath=exhausted_rel,
        reason="orphan_cleanup",
        status=ArtifactCleanupStatus.PROCESSING.value,
        attempts=4,
        max_attempts=5,
        locked_at=utcnow() - timedelta(minutes=6),
        created_at=utcnow() - timedelta(minutes=10),
        updated_at=utcnow() - timedelta(minutes=6),
    )
    db.add(stale_row)
    db.commit()

    sweep_exhausted = tasks.sweep_artifact_cleanup.run()
    assert sweep_exhausted["reclaimed"] == 1
    assert sweep_exhausted["completed"] == 0
    db.expire_all()
    exhausted_refreshed = db.get(ArtifactCleanupOutbox, stale_row.id)
    assert exhausted_refreshed is not None
    assert exhausted_refreshed.status == ArtifactCleanupStatus.FAILED.value
    assert exhausted_refreshed.attempts == 5
    assert exhausted_file.exists()


def test_worker_skips_actively_referenced_artifact_and_rejects_unsafe_paths(
    db: Session, auth: Any, tmp_path: Path
) -> None:
    user = auth.register_verified("guards@example.com")
    project = _create_project(db, user.id)
    other_project = _create_project(db, user.id, name="Other Project")
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir(parents=True)

    # 1. Active DB reference guard -> SKIPPED, file preserved
    active_rel = f"{project.id}/active.py"
    active_file = artifact_dir / active_rel
    active_file.parent.mkdir(parents=True)
    active_file.write_text("# active\n", encoding="utf-8")
    _seed_report_run(db, user.id, project.id, active_rel)
    enq_active = ArtifactCleanupRepository(db).enqueue_paths(
        project.id, [active_rel], reason="orphan_cleanup"
    )
    db.commit()

    worker = ArtifactCleanupWorker(db, artifact_dir=artifact_dir)
    active_outcome = worker.process_item(enq_active.dispatch_ids[0])
    assert active_outcome.status == ArtifactCleanupStatus.SKIPPED.value
    assert active_file.exists()

    # 2. Traversal, cross-project, symlink, and directory targets -> FAILED, nothing deleted
    outside = tmp_path / "outside.py"
    outside.write_text("keep", encoding="utf-8")
    symlink_rel = f"{project.id}/sym.py"
    (artifact_dir / symlink_rel).symlink_to(outside)
    dir_rel = f"{project.id}/subdir"
    (artifact_dir / dir_rel).mkdir()
    other_rel = f"{other_project.id}/other.py"
    other_file = artifact_dir / other_rel
    other_file.parent.mkdir(parents=True)
    other_file.write_text("other", encoding="utf-8")

    unsafe_rels = ["../outside.py", symlink_rel, dir_rel, other_rel]
    enq_unsafe = ArtifactCleanupRepository(db).enqueue_paths(
        project.id, unsafe_rels, reason="orphan_cleanup"
    )
    db.commit()
    for oid in enq_unsafe.dispatch_ids:
        outcome = worker.process_item(oid)
        assert outcome.status == ArtifactCleanupStatus.FAILED.value
        row = db.get(ArtifactCleanupOutbox, oid)
        assert row is not None and row.last_error

    assert outside.exists()
    assert other_file.exists()
    assert (artifact_dir / dir_rel).is_dir()


def test_delete_run_result_rejects_cross_project_and_symlinked_root(
    db: Session, auth: Any, tmp_path: Path
) -> None:
    user = auth.register_verified("cross-proj@example.com")
    proj_a = _create_project(db, user.id, name="Proj A")
    proj_b = _create_project(db, user.id, name="Proj B")
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir(parents=True)

    other_rel = f"{proj_b.id}/run.py"
    other_file = artifact_dir / other_rel
    other_file.parent.mkdir(parents=True)
    other_file.write_text("# b\n", encoding="utf-8")
    run_a = _seed_report_run(db, user.id, proj_a.id, other_rel)

    svc = ReportingService(db, artifact_dir=str(artifact_dir), enqueue_cleanup_fn=None)
    with pytest.raises(AppError) as exc:
        svc.delete_run_result(user.id, proj_a.id, run_a.id)
    assert exc.value.code == ErrorCode.ACCESS_DENIED
    assert other_file.exists()
    assert list(db.scalars(select(ArtifactCleanupOutbox))) == []
