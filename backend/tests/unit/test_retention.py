"""Unit tests for 90d audit/execution-log and 30d backup archive RetentionService."""

from __future__ import annotations

import hashlib
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppError, ErrorCode
from app.core.srs_contracts import BACKUP_RETENTION_DAYS, LOG_AUDIT_RETENTION_DAYS
from app.modules.audit.models import AuditEvent
from app.modules.audit.retention import RetentionService
from app.modules.datasets.models import Dataset, DatasetVersion
from app.modules.evaluation.models import AssertionReview, MetricRecord
from app.modules.execution.models import Execution, ExecutionStatus
from app.modules.experiments.frozen import compute_snapshot_hash
from app.modules.experiments.models import Experiment, ExperimentSnapshot, ExperimentSnapshotRun
from app.modules.generation.models import GenerationAttempt, GenerationJob, GenerationRun
from app.modules.projects.service import ProjectService
from app.modules.prompts.models import PromptStatus, PromptTemplate, PromptVersion
from app.modules.sources.models import Source, SourceVersion

FIXED_NOW = datetime(2026, 12, 18, 12, 0, 0)


def _set_mtime_utc(path: Path, dt_naive_utc: datetime) -> None:
    epoch = dt_naive_utc.replace(tzinfo=UTC).timestamp()
    os.utime(path, (epoch, epoch))


class TestRetentionDefaultsAndConfig:
    def test_settings_defaults_match_srs_contracts(self) -> None:
        cfg = Settings(_env_file=None)
        assert cfg.log_audit_retention_days == LOG_AUDIT_RETENTION_DAYS == 90
        assert cfg.backup_retention_days == BACKUP_RETENTION_DAYS == 30
        assert cfg.backup_storage_dir is None


class TestAuditAndExecutionLogRetention:
    def test_prunes_91d_audit_and_terminal_execution_logs_while_preserving_89d_user_data_and_metrics(
        self, db: Session, auth: Any, tmp_path: Path
    ) -> None:
        user = auth.register_verified("retention-owner@example.com")
        old_ts = FIXED_NOW - timedelta(days=91)
        fresh_ts = FIXED_NOW - timedelta(days=89)
        ancient_ts = FIXED_NOW - timedelta(days=150)

        project = ProjectService(db).create(user.id, "Retention Lab", "User data must survive")

        # Seed 150-day-old user domain entities that MUST NEVER be auto-deleted
        code = "def f(x: int) -> int:\n    return x + 1\n"
        code_sha = hashlib.sha256(code.encode("utf-8")).hexdigest()
        src = Source(
            id=uuid.uuid4(),
            project_id=project.id,
            current_revision=1,
            created_at=ancient_ts,
            updated_at=ancient_ts,
        )
        sv = SourceVersion(
            id=uuid.uuid4(),
            source_id=src.id,
            revision=1,
            origin="PASTE",
            sha256=code_sha,
            byte_size=len(code.encode("utf-8")),
            code=code,
            created_at=ancient_ts,
        )
        ds = Dataset(
            id=uuid.uuid4(),
            project_id=project.id,
            original_sha256="a" * 64,
            current_revision=1,
            created_at=ancient_ts,
            updated_at=ancient_ts,
        )
        dv = DatasetVersion(
            id=uuid.uuid4(),
            dataset_id=ds.id,
            revision=1,
            sha256="b" * 64,
            input_rows=[],
            rows=[],
            selected_rows=[],
            reference_source_id=src.id,
            reference_revision=1,
            created_at=ancient_ts,
        )
        tpl = PromptTemplate(
            id=uuid.uuid4(),
            project_id=project.id,
            strategy="L1",
            title="Custom L1",
            current_version=1,
            approved_version=1,
            created_at=ancient_ts,
            updated_at=ancient_ts,
        )
        pv = PromptVersion(
            id=uuid.uuid4(),
            template_id=tpl.id,
            strategy="L1",
            version=1,
            status=PromptStatus.APPROVED.value,
            origin="USER_CUSTOM",
            output_schema={"type": "object", "properties": {"code": {"type": "string"}}},
            schema_version="pytest-module/v1",
            system_template=None,
            user_template="Test {function_name}",
            required_variables=["function_name"],
            sha256="c" * 64,
            created_by=user.id,
            approved_at=ancient_ts,
            created_at=ancient_ts,
        )
        exp = Experiment(
            id=uuid.uuid4(),
            project_id=project.id,
            name="Long-lived Experiment",
            draft_config={},
            latest_snapshot_number=1,
            created_at=ancient_ts,
            updated_at=ancient_ts,
        )
        db.add_all([src, ds, tpl, exp])
        db.flush()
        db.add(sv)
        db.flush()
        db.add_all([dv, pv])
        db.flush()

        snap_id = uuid.uuid4()
        s_run = ExperimentSnapshotRun(
            id=uuid.uuid4(),
            snapshot_id=snap_id,
            ordinal=1,
            target_source_sha256=code_sha,
            function_name="f",
            function_line=1,
            provider="groq",
            model="m",
            strategy="L1",
            prompt_version=1,
            prompt_sha256="c" * 64,
            rendered_prompt_sha256="d" * 64,
            repeat_index=1,
            run_hash="e" * 64,
        )
        snap = ExperimentSnapshot(
            id=snap_id,
            experiment_id=exp.id,
            project_id=project.id,
            snapshot_number=1,
            source_id=src.id,
            source_revision=1,
            source_sha256=code_sha,
            frozen_code=code,
            frozen_functions=[],
            frozen_models=[{"provider": "groq", "model": "m"}],
            frozen_parameters={},
            frozen_prompts={"L1": {"sha256": "c" * 64}},
            repeats=1,
            run_count=1,
            snapshot_sha256="0" * 64,
            created_at=ancient_ts,
        )
        snap.snapshot_sha256 = compute_snapshot_hash(snap, [s_run])
        db.add(snap)
        db.flush()
        db.add(s_run)
        db.flush()

        artifact_dir = tmp_path / "artifacts"
        user_artifact = artifact_dir / str(project.id) / "runs" / "generated_old.py"
        user_artifact.parent.mkdir(parents=True, exist_ok=True)
        user_artifact.write_text("def test_f(): assert f(1) == 2\n", encoding="utf-8")
        _set_mtime_utc(user_artifact, ancient_ts)

        job = GenerationJob(
            id=uuid.uuid4(),
            project_id=project.id,
            snapshot_id=snap.id,
            request_id="req-ancient",
            status="COMPLETED",
            created_at=ancient_ts,
            updated_at=ancient_ts,
        )
        db.add(job)
        db.flush()

        gen_run = GenerationRun(
            id=uuid.uuid4(),
            job_id=job.id,
            project_id=project.id,
            snapshot_id=snap.id,
            snapshot_run_id=s_run.id,
            ordinal=1,
            function_name="f",
            provider="groq",
            model="m",
            strategy="L1",
            repeat_index=1,
            status="COMPLETED",
            attempt_count=1,
            generated_code="def test_f(): assert f(1) == 2\n",
            parsed_code="def test_f(): assert f(1) == 2\n",
            artifact_relpath=f"{project.id}/runs/generated_old.py",
            artifact_sha256=hashlib.sha256(user_artifact.read_bytes()).hexdigest(),
            created_at=ancient_ts,
            updated_at=ancient_ts,
        )
        db.add(gen_run)
        db.flush()

        gen_attempt = GenerationAttempt(
            id=uuid.uuid4(),
            run_id=gen_run.id,
            attempt_no=1,
            dispatch_state="SENT",
            created_at=ancient_ts,
            rendered_prompt_redacted={"user": "Test f"},
            rendered_prompt_sha256="d" * 64,
        )
        db.add(gen_attempt)

        # Audit events: 91d (prune) vs 89d (keep)
        ev_old = AuditEvent(
            id=uuid.uuid4(),
            user_id=user.id,
            action="project.updated",
            resource_id=project.id,
            created_at=old_ts,
        )
        ev_fresh = AuditEvent(
            id=uuid.uuid4(),
            user_id=user.id,
            action="project.updated",
            resource_id=project.id,
            created_at=fresh_ts,
        )
        db.add_all([ev_old, ev_fresh])

        # Executions:
        # 1) 91d terminal COMPLETED with raw logs + measurement_evidence -> clear raw logs ONLY!
        exec_old_terminal = Execution(
            id=uuid.uuid4(),
            project_id=project.id,
            generation_run_id=gen_run.id,
            suite_name="Old Completed Suite",
            source_id=src.id,
            source_revision=1,
            source_sha256=code_sha,
            status=ExecutionStatus.COMPLETED.value,
            total_cases=3,
            passed_cases=2,
            failed_cases=1,
            error_cases=0,
            skipped_cases=0,
            timeout_cases=0,
            cases=[{"id": "case-1", "name": "test_f", "status": "PASSED", "duration_ms": 5}],
            logs=[
                {"stream": "stdout", "level": "INFO", "message": "collected 3 items"},
                {"stream": "stderr", "level": "WARN", "message": "runner stderr text"},
            ],
            measurement_evidence={
                "line_coverage": 75.0,
                "stdout": "raw coverage runner stdout",
                "stderr": "raw coverage runner stderr",
            },
            oracle={"source": "csv", "verified": True},
            sandbox_policy={"network": "none"},
            duration_ms=125,
            started_at=old_ts,
            completed_at=old_ts,
            created_at=old_ts,
            updated_at=old_ts,
        )
        # 2) 89d terminal COMPLETED with raw logs -> must keep logs!
        exec_fresh_terminal = Execution(
            id=uuid.uuid4(),
            project_id=project.id,
            generation_run_id=gen_run.id,
            suite_name="Fresh Completed Suite",
            status=ExecutionStatus.COMPLETED.value,
            total_cases=1,
            passed_cases=1,
            logs=[{"stream": "stdout", "level": "PASS", "message": "1 passed"}],
            completed_at=fresh_ts,
            created_at=fresh_ts,
            updated_at=fresh_ts,
        )
        # 3) 95d non-terminal RUNNING with logs -> must NOT touch active execution!
        exec_old_active = Execution(
            id=uuid.uuid4(),
            project_id=project.id,
            generation_run_id=gen_run.id,
            suite_name="Stuck Running Suite",
            status=ExecutionStatus.RUNNING.value,
            logs=[{"stream": "system", "level": "INFO", "message": "Sandbox started"}],
            started_at=ancient_ts,
            created_at=ancient_ts,
            updated_at=ancient_ts,
        )
        db.add_all([exec_old_terminal, exec_fresh_terminal, exec_old_active])
        db.flush()

        # MetricRecord & AssertionReview attached to 91d terminal execution -> MUST stay 100% intact!
        metric = MetricRecord(
            id=uuid.uuid4(),
            project_id=project.id,
            snapshot_id=snap.id,
            run_id=gen_run.id,
            execution_id=exec_old_terminal.id,
            evaluation_key="batch-old-1",
            metric_name="runtime_pass_rate",
            state="MEASURED",
            numeric_value=0.0,
            numerator=0,
            denominator=3,
            source_sha256=code_sha,
            details={"unit": "percent"},
            provenance={"formula": "passed / (passed + failed + error)"},
            evaluated_at=old_ts,
        )
        review = AssertionReview(
            id=uuid.uuid4(),
            project_id=project.id,
            run_id=gen_run.id,
            assertion_id="a-1",
            rubric_label="EFFECTIVE",
            reviewer_id=user.id,
            created_at=ancient_ts,
            updated_at=ancient_ts,
        )
        db.add_all([metric, review])
        db.commit()
        ev_old_id, ev_fresh_id = ev_old.id, ev_fresh.id
        exec_old_id, exec_fresh_id = exec_old_terminal.id, exec_fresh_terminal.id
        exec_active_id, metric_id = exec_old_active.id, metric.id

        svc = RetentionService(
            db,
            backup_storage_dir=None,
            artifact_storage_dir=artifact_dir,
        )
        first = svc.run_retention_cleanup(now=FIXED_NOW)
        assert first.backup_pruning_enabled is False
        assert first.pruned_backup_archives == 0
        assert first.pruned_audit_events >= 1
        assert first.pruned_execution_logs == 1

        # 91d AuditEvent is gone; 89d AuditEvent survives
        db.expire_all()
        assert db.get(AuditEvent, ev_old_id) is None
        assert db.get(AuditEvent, ev_fresh_id) is not None

        # 91d terminal Execution row, status, counts, cases, oracle, non-log evidence & MetricRecord survive!
        reloaded_old_exec = db.get(Execution, exec_old_id)
        assert reloaded_old_exec is not None
        assert reloaded_old_exec.logs == []
        assert reloaded_old_exec.status == ExecutionStatus.COMPLETED.value
        assert (
            reloaded_old_exec.total_cases,
            reloaded_old_exec.passed_cases,
            reloaded_old_exec.failed_cases,
            reloaded_old_exec.duration_ms,
        ) == (3, 2, 1, 125)
        assert len(reloaded_old_exec.cases) == 1
        assert reloaded_old_exec.oracle == {"source": "csv", "verified": True}
        assert reloaded_old_exec.measurement_evidence == {
            "line_coverage": 75.0,
            "stdout": None,
            "stderr": None,
        }

        # 89d terminal execution & 95d active execution keep their logs
        reloaded_fresh_exec = db.get(Execution, exec_fresh_id)
        assert reloaded_fresh_exec is not None and len(reloaded_fresh_exec.logs) == 1
        reloaded_active_exec = db.get(Execution, exec_active_id)
        assert reloaded_active_exec is not None and len(reloaded_active_exec.logs) == 1

        # User data & artifacts 100% untouched
        assert user_artifact.exists()
        for model in (
            Source,
            SourceVersion,
            Dataset,
            DatasetVersion,
            PromptTemplate,
            PromptVersion,
            Experiment,
            ExperimentSnapshot,
            ExperimentSnapshotRun,
            GenerationJob,
            GenerationRun,
            GenerationAttempt,
            MetricRecord,
            AssertionReview,
        ):
            assert (db.scalar(select(func.count()).select_from(model)) or 0) >= 1
        reloaded_metric = db.get(MetricRecord, metric_id)
        assert reloaded_metric is not None
        assert reloaded_metric.numeric_value == 0.0
        assert reloaded_metric.state == "MEASURED"

        # 2nd pass at exact same FIXED_NOW must perform 0 SQL UPDATE/DELETE mutations!
        write_statements: list[str] = []

        def _capture_sql(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
            verb = statement.lstrip().split(None, 1)[0].upper() if statement.strip() else ""
            if verb in {"UPDATE", "DELETE", "INSERT"}:
                write_statements.append(statement)

        assert db.bind is not None
        event.listen(db.bind, "before_cursor_execute", _capture_sql)
        try:
            second = svc.run_retention_cleanup(now=FIXED_NOW)
        finally:
            event.remove(db.bind, "before_cursor_execute", _capture_sql)

        assert second.pruned_audit_events == 0
        assert second.pruned_execution_logs == 0
        assert second.pruned_backup_archives == 0
        assert write_statements == []


class TestBackupArchiveRetentionAndGuardrails:
    def test_prunes_31d_json_archives_keeps_29d_and_non_json_and_skips_inner_symlinks(
        self, db: Session, tmp_path: Path
    ) -> None:
        artifact_dir = tmp_path / "artifacts"
        artifact_dir.mkdir()
        backup_dir = tmp_path / "backups"
        backup_dir.mkdir()

        old_json = backup_dir / "project-backup-31d.json"
        old_json.write_text('{"schema_version":"1.0"}', encoding="utf-8")
        _set_mtime_utc(old_json, FIXED_NOW - timedelta(days=31))

        fresh_json = backup_dir / "project-backup-29d.json"
        fresh_json.write_text('{"schema_version":"1.0"}', encoding="utf-8")
        _set_mtime_utc(fresh_json, FIXED_NOW - timedelta(days=29))

        boundary_json = backup_dir / "project-backup-30d-exact.json"
        boundary_json.write_text('{"schema_version":"1.0"}', encoding="utf-8")
        _set_mtime_utc(boundary_json, FIXED_NOW - timedelta(days=30))

        old_non_json = backup_dir / "notes-45d.csv"
        old_non_json.write_text("col1,col2\n1,2\n", encoding="utf-8")
        _set_mtime_utc(old_non_json, FIXED_NOW - timedelta(days=45))

        outside_json = tmp_path / "outside-important.json"
        outside_json.write_text('{"keep":true}', encoding="utf-8")
        _set_mtime_utc(outside_json, FIXED_NOW - timedelta(days=60))

        inner_symlink = backup_dir / "linked-escape.json"
        inner_symlink.symlink_to(outside_json)

        svc = RetentionService(
            db,
            backup_storage_dir=backup_dir,
            artifact_storage_dir=artifact_dir,
        )
        first = svc.run_retention_cleanup(now=FIXED_NOW)
        assert first.backup_pruning_enabled is True
        assert first.pruned_backup_archives == 1
        assert first.skipped_backup_entries >= 2  # non-json + symlink

        assert not old_json.exists()
        assert fresh_json.exists()
        assert boundary_json.exists()
        assert old_non_json.exists()
        assert outside_json.exists()
        assert inner_symlink.is_symlink()

        # Second pass at same FIXED_NOW is idempotent (0 mutations)
        second = svc.run_retention_cleanup(now=FIXED_NOW)
        assert second.pruned_backup_archives == 0
        assert fresh_json.exists()
        assert boundary_json.exists()

    @pytest.mark.parametrize("unset_val", [None, "", "   "])
    def test_unset_or_blank_backup_storage_dir_is_safe_noop(
        self, db: Session, tmp_path: Path, unset_val: str | None
    ) -> None:
        svc = RetentionService(
            db,
            backup_storage_dir=unset_val,
            artifact_storage_dir=tmp_path / "artifacts",
        )
        outcome = svc.run_retention_cleanup(now=FIXED_NOW)
        assert outcome.backup_pruning_enabled is False
        assert outcome.pruned_backup_archives == 0

    def test_rejects_symlinked_backup_dir_and_unsafe_or_overlapping_roots(
        self, db: Session, tmp_path: Path
    ) -> None:
        artifact_dir = tmp_path / "artifacts"
        artifact_dir.mkdir()
        real_target = tmp_path / "real_backups"
        real_target.mkdir()
        old_file = real_target / "old.json"
        old_file.write_text("{}", encoding="utf-8")
        _set_mtime_utc(old_file, FIXED_NOW - timedelta(days=40))

        symlink_backup_dir = tmp_path / "symlink_backups"
        symlink_backup_dir.symlink_to(real_target)

        repo_root = Path(__file__).resolve().parents[3]
        unsafe_candidates: list[str | Path] = [
            symlink_backup_dir,
            "/",
            "/etc",
            "/etc/tql-backups",
            "/usr",
            "/var",
            "/home",
            "/root",
            "/tmp",
            Path.home(),
            repo_root,
            repo_root / "backend",
            artifact_dir,
            artifact_dir / "nested-backups",
            tmp_path,  # parent directory overlapping artifact_dir!
        ]

        for unsafe_dir in unsafe_candidates:
            svc = RetentionService(
                db,
                backup_storage_dir=unsafe_dir,
                artifact_storage_dir=artifact_dir,
            )
            with pytest.raises(AppError) as exc_info:
                svc.run_retention_cleanup(now=FIXED_NOW)
            assert exc_info.value.code == ErrorCode.ACCESS_DENIED, (
                f"Expected ACCESS_DENIED for unsafe backup_storage_dir={unsafe_dir!r}"
            )

        assert old_file.exists()
