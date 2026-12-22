"""Sandbox executions: trigger, list, cancel, and the worker run (FR-EXE-001..004, FR-EVL-002) — #45–#49.

No untrusted code runs in this process. The worker hands a read-only workspace to a ``SandboxLauncher``;
the default launcher is disabled, so runs end ``BLOCKED`` with ``SANDBOX_DISABLED`` and no results.
"""

from __future__ import annotations

import hashlib
import logging
import math
import shutil
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError, ErrorCode
from app.core.logging import redact_secrets
from app.infrastructure.sandbox.launcher import (
    RUNNER_DISABLED_EXIT_CODE,
    DisabledLauncher,
    LaunchRequest,
    LaunchResult,
    SandboxDisabledError,
    SandboxLauncher,
    get_launcher,
)
from app.infrastructure.sandbox.policy import SandboxPolicy, pytest_command
from app.infrastructure.sandbox.results import (
    CaseStatus,
    JUnitError,
    SuiteResult,
    check_exit_code,
    extract_junit_report,
    reconcile_with_collected,
    sanitize_logs,
)
from app.modules.audit.service import AuditAction, AuditService
from app.modules.datasets.repository import DatasetRepository
from app.modules.evaluation.eligibility import DYNAMIC_RUNTIME_METRICS, MetricState
from app.modules.evaluation.models import MetricName, MetricRecord
from app.modules.evaluation.schemas import EvaluateRunInput
from app.modules.evaluation.service import EvaluationService
from app.modules.execution.models import (
    CANCELLABLE_STATUSES,
    STARTED_STATUSES,
    TERMINAL_STATUSES,
    Execution,
    ExecutionStatus,
)
from app.modules.execution.oracle import resolve_rows
from app.modules.execution.repository import ExecutionRepository
from app.modules.execution.schemas import (
    ExecutionErrorOutput,
    ExecutionOutput,
    ExecutionTriggerInput,
)
from app.modules.experiments.models import ExperimentSnapshot
from app.modules.generation.models import GenerationRun, GenerationRunStatus
from app.modules.projects.repository import ProjectRepository
from app.modules.prompts.renderer import normalize_newlines
from app.modules.sources.repository import SourceRepository

logger = logging.getLogger(__name__)


class _WorkspaceError(Exception):
    """The host workspace for one execution could not be prepared."""


TEST_FILE = "test_generated.py"
TARGET_FILE = "target.py"
PYTEST_EXIT_NO_TESTS = 5
STALE_GRACE_SECONDS = 300  # on top of the suite timeout: staging, container start and cleanup
BROKER_ENQUEUE_FAILED = "BROKER_ENQUEUE_FAILED"  # same classified code as generation launches
ENQUEUE_FAILED_MESSAGE = "Could not queue the execution. Start a new execution when the service is available."


def _iso(dt: datetime) -> str:
    return dt.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z")


def _error(stage: str, code: str, message: str, at: datetime) -> dict[str, str]:
    return {"stage": stage, "code": code, "message": redact_secrets(message)[:1000], "occurred_at": _iso(at)}


def _system_log(level: str, message: str) -> dict[str, str]:
    return {"stream": "system", "level": level, "message": message}


def _metric_value(record: MetricRecord | None) -> float | str:
    if record is not None:
        if record.state == MetricState.MEASURED:
            value = record.numeric_value
            if value is not None and math.isfinite(value):
                return float(value)
        elif record.state in (MetricState.FAILED, MetricState.TIMEOUT):
            return record.state
    return MetricState.NOT_APPLICABLE.value


def _display_metrics(execution: Execution, batch: dict[str, MetricRecord]) -> dict[str, float | str]:
    metrics = {}
    for name in MetricName:
        if name == MetricName.GENERATION_SUCCESS:
            continue
        record = batch.get(name)
        if name == MetricName.GENERATION_SUCCESS_RATE and record is None:
            record = batch.get(MetricName.GENERATION_SUCCESS)
        if name in DYNAMIC_RUNTIME_METRICS and execution.status == ExecutionStatus.BLOCKED:
            record = None
        metrics[name.value] = _metric_value(record)
    metrics["validity"] = metrics["syntax_validity"]
    metrics["coverage"] = metrics["line_coverage"]
    metrics["assertion_score"] = metrics["assertion_quality"]
    return metrics


def _is_sandbox_live() -> bool:
    settings = get_settings()
    launcher = get_launcher(
        enabled=settings.sandbox_execution_enabled,
        security_review_id=settings.sandbox_security_review_id,
        image=settings.sandbox_image,
        launcher_url=settings.sandbox_launcher_url,
        launcher_secret=settings.sandbox_launcher_secret,
    )
    return not isinstance(launcher, DisabledLauncher)


def to_output(
    execution: Execution, *, detail: bool, batch: dict[str, MetricRecord] | None = None,
) -> ExecutionOutput:
    err = execution.error_info
    policy_payload = dict(execution.sandbox_policy or {})
    policy_payload["execution_enabled"] = _is_sandbox_live()
    return ExecutionOutput(
        id=execution.id,
        project_id=execution.project_id,
        suite_name=execution.suite_name,
        status=ExecutionStatus(execution.status),
        generation_run_id=execution.generation_run_id,
        source_id=execution.source_id,
        source_name=f"Source r{execution.source_revision}" if execution.source_revision else None,
        source_sha256=execution.source_sha256,
        dataset_id=execution.dataset_id,
        dataset_name=f"Dataset r{execution.dataset_revision}" if execution.dataset_revision else None,
        dataset_sha256=execution.dataset_sha256,
        artifact_sha256=execution.artifact_sha256,
        total_cases=execution.total_cases,
        completed_cases=execution.passed_cases + execution.failed_cases + execution.error_cases
        + execution.skipped_cases,
        passed_cases=execution.passed_cases,
        failed_cases=execution.failed_cases,
        error_cases=execution.error_cases,
        skipped_cases=execution.skipped_cases,
        timeout_cases=execution.timeout_cases,
        duration_ms=execution.duration_ms,
        metrics=_display_metrics(execution, batch) if batch else None,
        measurement_evidence=execution.measurement_evidence if detail else None,
        cases=list(execution.cases or []) if detail else [],
        logs=list(execution.logs or []) if detail else [],
        oracle=execution.oracle if detail else None,
        sandbox_policy=policy_payload,
        error=ExecutionErrorOutput(**err) if isinstance(err, dict) else None,
        cancel_reason=execution.cancel_reason,
        cancelled_at=execution.cancelled_at,
        started_at=execution.started_at,
        completed_at=execution.completed_at,
        created_at=execution.created_at,
        updated_at=execution.updated_at,
    )


class ExecutionService:
    """API side: owner-scoped trigger, list, detail and cancel."""

    def __init__(
        self,
        db: Session,
        enqueue_fn: Callable[[uuid.UUID], str | None] | None = None,
        policy: SandboxPolicy | None = None,
    ) -> None:
        self.db = db
        self.enqueue_fn = enqueue_fn
        self.policy = policy or SandboxPolicy()
        self.repo = ExecutionRepository(db)
        self.projects = ProjectRepository(db)
        self.sources = SourceRepository(db)
        self.datasets = DatasetRepository(db)
        self.audit = AuditService(db)

    def _require_project(self, owner_id: uuid.UUID, project_id: uuid.UUID) -> None:
        if self.projects.get(owner_id, project_id) is None:
            raise AppError(ErrorCode.NOT_FOUND, "Project not found")

    def _require_execution(self, owner_id: uuid.UUID, project_id: uuid.UUID, execution_id: uuid.UUID) -> Execution:
        self._require_project(owner_id, project_id)
        execution = self.repo.get_project_execution(project_id, execution_id)
        if execution is None:
            raise AppError(ErrorCode.NOT_FOUND, "Execution not found")
        return execution

    def _resolve_run(self, project_id: uuid.UUID, run_id: uuid.UUID | None) -> GenerationRun:
        if run_id is None:
            run = self.repo.latest_eligible_run(project_id)
            if run is None:
                raise AppError(ErrorCode.INPUT_INVALID, "No eligible generated test artifact",
                               {"generation_run_id": "Generate tests that pass every static check first"})
            return run
        run = self.repo.get_project_run(project_id, run_id)
        if run is None:
            raise AppError(ErrorCode.NOT_FOUND, "Generation run not found")
        if run.status != GenerationRunStatus.COMPLETED.value:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "Generation run must be completed before execution",
                {"generation_run_id": f"Generation run is in state '{run.status}'; only COMPLETED runs can execute"},
            )
        if run.parsed_code is None or (run.validation or {}).get("eligible") is not True:
            raise AppError(ErrorCode.INPUT_INVALID, "Generated tests are not eligible for execution",
                           {"generation_run_id": "Only artifacts that passed every static check can run"})
        return run

    def _resolve_frozen_target(
        self, snapshot: ExperimentSnapshot, run: GenerationRun
    ) -> tuple[str | None, str | None, list[dict[str, Any]]]:
        snapshot_run = (
            self.repo.get_snapshot_run(run.snapshot_run_id)
            if run.snapshot_run_id is not None
            else None
        )
        all_rows = list(snapshot.frozen_rows or [])
        selected = set(snapshot.frozen_selected_rows or [])
        scoped_rows = [
            r for r in all_rows
            if (not selected or r.get("row_number") in selected)
            and r.get("function_name") == run.function_name
        ]
        target_sha = (
            getattr(snapshot_run, "target_source_sha256", None)
            if snapshot_run is not None
            else None
        ) or snapshot.source_sha256

        if snapshot.source_id is not None:
            return snapshot.frozen_code, target_sha, scoped_rows

        # CSV_ONLY mode: snapshot.source_id is None; target code lives in frozen CSV rows.
        matched_rows: list[dict[str, Any]] = []
        target_code: str | None = None
        resolved_sha: str | None = target_sha
        for row in scoped_rows or [r for r in all_rows if r.get("function_name") == run.function_name]:
            code = row.get("python_source")
            if not isinstance(code, str) or not code.strip():
                continue
            row_sha = (
                row.get("target_source_sha256")
                or row.get("source_sha256")
                or hashlib.sha256(code.encode("utf-8")).hexdigest()
            )
            if target_sha is None or row_sha == target_sha:
                if target_code is None:
                    target_code = code
                    resolved_sha = row_sha
                matched_rows.append(row)
        if target_code is None:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "Frozen CSV_ONLY snapshot does not contain target Python source for this run",
                {"generation_run_id": "Missing frozen target source in CSV_ONLY snapshot"},
            )
        return target_code, resolved_sha, (matched_rows or scoped_rows)

    def trigger(self, owner_id: uuid.UUID, project_id: uuid.UUID, payload: ExecutionTriggerInput) -> ExecutionOutput:
        self._require_project(owner_id, project_id)
        run = self._resolve_run(project_id, payload.generation_run_id)
        snapshot = self.repo.get_snapshot(run.snapshot_id)
        if snapshot is None:
            raise AppError(ErrorCode.NOT_FOUND, "Snapshot not found")

        if payload.source_id is not None:
            if self.sources.source(owner_id, project_id, payload.source_id) is None:
                raise AppError(ErrorCode.NOT_FOUND, "Python source not found")
            if payload.source_id != snapshot.source_id:
                raise AppError(
                    ErrorCode.SNAPSHOT_IMMUTABLE,
                    "Execution cannot override the frozen snapshot Python source",
                    {"source_id": "Must match the frozen experiment snapshot"},
                )
        if payload.source_revision is not None and payload.source_revision != snapshot.source_revision:
            raise AppError(
                ErrorCode.SNAPSHOT_IMMUTABLE,
                "Execution cannot override the frozen snapshot Python source revision",
                {"source_revision": "Must match the frozen experiment snapshot"},
            )

        if payload.dataset_id is not None:
            if self.datasets.dataset(owner_id, project_id, payload.dataset_id) is None:
                raise AppError(ErrorCode.NOT_FOUND, "Dataset not found")
            if payload.dataset_id != snapshot.dataset_id:
                raise AppError(
                    ErrorCode.SNAPSHOT_IMMUTABLE,
                    "Execution cannot override the frozen snapshot dataset",
                    {"dataset_id": "Must match the frozen experiment snapshot"},
                )
        if payload.dataset_revision is not None and payload.dataset_revision != snapshot.dataset_revision:
            raise AppError(
                ErrorCode.SNAPSHOT_IMMUTABLE,
                "Execution cannot override the frozen snapshot dataset revision",
                {"dataset_revision": "Must match the frozen experiment snapshot"},
            )

        source_id, source_rev = snapshot.source_id, snapshot.source_revision
        _, source_sha, oracle_rows = self._resolve_frozen_target(snapshot, run)
        dataset_id, dataset_rev, dataset_sha = (
            snapshot.dataset_id,
            snapshot.dataset_revision,
            snapshot.dataset_sha256,
        )

        # FR-EVL-002: expected outputs with provenance; no reference run until the sandbox is approved.
        oracle = resolve_rows(
            oracle_rows,
            references=None,
            dataset_id=str(dataset_id) if dataset_id else None,
            dataset_revision=dataset_rev,
            dataset_sha256=dataset_sha,
            reference_source_sha256=source_sha,
        )
        now = utcnow()
        execution = Execution(
            id=uuid.uuid4(), project_id=project_id, generation_run_id=run.id,
            suite_name=payload.suite_name.strip() or "Test Suite Execution",
            source_id=source_id, source_revision=source_rev, source_sha256=source_sha,
            dataset_id=dataset_id, dataset_revision=dataset_rev, dataset_sha256=dataset_sha,
            artifact_sha256=run.artifact_sha256, status=ExecutionStatus.QUEUED.value,
            total_cases=len((run.validation or {}).get("collected_tests") or []),
            cases=[], logs=[_system_log("INFO", "Execution queued")], oracle=oracle,
            sandbox_policy=self.policy.describe(), created_at=now, updated_at=now,
        )
        self.repo.add(execution)
        self.audit.record(AuditAction.EXECUTION_STARTED, owner_id, execution.id)
        self.db.commit()
        if self.enqueue_fn is not None:
            self._enqueue(self.enqueue_fn, execution.id)
        return to_output(execution, detail=True)

    def _enqueue(self, enqueue_fn: Callable[[uuid.UUID], str | None], execution_id: uuid.UUID) -> None:
        """Publish the committed run; if the broker refuses it, end the run instead of leaving it Queued."""
        try:
            task_id = enqueue_fn(execution_id)
        except Exception:
            self._fail_unqueued(execution_id)
            raise AppError(ErrorCode.SERVICE_UNAVAILABLE, ENQUEUE_FAILED_MESSAGE) from None
        execution = self.repo.get(execution_id)
        if execution is not None:
            execution.celery_task_id = task_id
            self.db.commit()

    def _fail_unqueued(self, execution_id: uuid.UUID) -> None:
        # The broker never accepted the job, so no worker started it: no metric or result is written,
        # and a late redelivery sees a terminal run and is not replayed (SRS 3.13, NFR-REL-002).
        self.db.rollback()
        execution = self.repo.lock(execution_id)
        if execution is None or execution.status != ExecutionStatus.QUEUED.value:
            self.db.commit()
            return
        now = utcnow()
        execution.status = ExecutionStatus.FAILED.value
        execution.error_info = _error("queue", BROKER_ENQUEUE_FAILED, ENQUEUE_FAILED_MESSAGE, now)
        execution.logs = [*execution.logs, _system_log("ERROR", "The job queue was unavailable; nothing ran")]
        execution.completed_at = execution.updated_at = now
        self.db.commit()

    def list(self, owner_id: uuid.UUID, project_id: uuid.UUID) -> list[ExecutionOutput]:
        self._require_project(owner_id, project_id)
        executions = self.repo.list_project(project_id)
        batches = self.repo.latest_metric_batches(project_id, executions)
        return [to_output(e, detail=False, batch=batches.get(e.id)) for e in executions]

    def get(self, owner_id: uuid.UUID, project_id: uuid.UUID, execution_id: uuid.UUID) -> ExecutionOutput:
        execution = self._require_execution(owner_id, project_id, execution_id)
        batches = self.repo.latest_metric_batches(project_id, [execution])
        return to_output(execution, detail=True, batch=batches.get(execution.id))

    def cancel(
        self, owner_id: uuid.UUID, project_id: uuid.UUID, execution_id: uuid.UUID, reason: str | None
    ) -> ExecutionOutput:
        """FR-EXE-004: queued runs cancel now; a running one waits for the worker to confirm the stop."""
        self._require_execution(owner_id, project_id, execution_id)
        execution = self.repo.lock(execution_id)
        if execution is None:
            raise AppError(ErrorCode.NOT_FOUND, "Execution not found")
        status = ExecutionStatus(execution.status)
        if status not in CANCELLABLE_STATUSES:
            raise AppError(
                ErrorCode.EXECUTION_CANNOT_BE_CANCELLED,
                f"Execution run cannot be cancelled because it is already in state '{status.value}'.",
            )
        now = utcnow()
        execution.cancel_reason = (reason or "Cancelled by user").strip()[:500]
        if status == ExecutionStatus.RUNNING:
            execution.status = ExecutionStatus.CANCELLING.value
            execution.logs = [*execution.logs, _system_log("WARN", "Cancel requested; stopping the sandbox")]
        else:
            execution.status = ExecutionStatus.CANCELLED.value
            execution.cancelled_at = now
            execution.completed_at = now
            execution.logs = [*execution.logs, _system_log("WARN", "Cancelled before the sandbox started")]
        execution.updated_at = now
        self.audit.record(AuditAction.EXECUTION_CANCELLED, owner_id, execution.id)
        self.db.commit()
        return to_output(execution, detail=True)


class ExecutionWorker:
    """Worker side: prepares the workspace, calls the launcher, records results, always cleans up."""

    def __init__(self, db: Session, launcher: SandboxLauncher | None = None, settings: Settings | None = None):
        self.db = db
        self.settings = settings or get_settings()
        self.launcher = launcher or get_launcher(
            enabled=self.settings.sandbox_execution_enabled,
            security_review_id=self.settings.sandbox_security_review_id,
            image=self.settings.sandbox_image,
            launcher_url=self.settings.sandbox_launcher_url,
            launcher_secret=self.settings.sandbox_launcher_secret,
        )
        self.repo = ExecutionRepository(db)
        self.sources = SourceRepository(db)

    def _resolve_target_code(
        self, execution: Execution, snapshot: ExperimentSnapshot, run: GenerationRun
    ) -> str:
        if execution.source_id is None:
            if snapshot.frozen_code:
                return snapshot.frozen_code
            snapshot_run = (
                self.repo.get_snapshot_run(run.snapshot_run_id)
                if run.snapshot_run_id is not None
                else None
            )
            expected_sha = (
                execution.source_sha256
                or (getattr(snapshot_run, "target_source_sha256", None) if snapshot_run else None)
            )
            for row in snapshot.frozen_rows or []:
                if row.get("function_name") != run.function_name:
                    continue
                code = row.get("python_source")
                if not isinstance(code, str) or not code.strip():
                    continue
                digest = hashlib.sha256(code.encode("utf-8")).hexdigest()
                if expected_sha is None or digest == expected_sha:
                    return code
            raise AppError(ErrorCode.NOT_FOUND, "Frozen CSV_ONLY target Python source is unavailable")
        if (
            execution.source_id == snapshot.source_id
            and execution.source_revision == snapshot.source_revision
            and (execution.source_sha256 is None or execution.source_sha256 == snapshot.source_sha256)
            and snapshot.frozen_code is not None
        ):
            return snapshot.frozen_code
        if execution.source_revision is None:
            raise AppError(ErrorCode.NOT_FOUND, "Target Python source revision is no longer available")
        version = self.sources.version(execution.source_id, execution.source_revision)
        if version is None or (execution.source_sha256 is not None and version.sha256 != execution.source_sha256):
            raise AppError(ErrorCode.NOT_FOUND, "Target Python source revision is no longer available")
        return version.code

    def _cancel_requested(self, execution_id: uuid.UUID) -> bool:
        execution = self.repo.get(execution_id)
        if execution is None:
            return True
        self.db.refresh(execution)
        return execution.status in (ExecutionStatus.CANCELLING.value, ExecutionStatus.CANCELLED.value)

    def _workspace_path(self, execution: Execution) -> Path:
        root = Path(self.settings.sandbox_workdir).resolve(strict=False)
        workspace = root / execution.id.hex
        if workspace.is_symlink() or not workspace.resolve(strict=False).is_relative_to(root):
            raise AppError(ErrorCode.ACCESS_DENIED, "Workspace path escapes the sandbox work directory")
        return workspace

    def _workspace(self, workspace: Path, run: GenerationRun, code: str) -> Path:
        (workspace / TEST_FILE).write_text(normalize_newlines(run.parsed_code or ""), encoding="utf-8")
        (workspace / TARGET_FILE).write_text(code, encoding="utf-8")
        return workspace

    @staticmethod
    def _cleanup(workspace: Path | None) -> str | None:
        if workspace is None or not workspace.exists():
            return None
        if workspace.is_symlink():
            return "workspace was a symlink and was not followed"
        shutil.rmtree(workspace, ignore_errors=False)
        return None

    def _finish(self, execution: Execution, status: ExecutionStatus, at: datetime) -> None:
        execution.status = status.value
        execution.completed_at = at
        execution.updated_at = at
        if status == ExecutionStatus.CANCELLED:
            execution.cancelled_at = at

    def _stale_cutoff(self) -> datetime:
        return utcnow() - timedelta(seconds=self.launcher.policy.timeout_seconds + STALE_GRACE_SECONDS)

    def _evaluate_finished(self, execution_id: uuid.UUID) -> None:
        """Persist evaluation only after the worker's terminal state is durable."""
        execution = self.repo.get(execution_id)
        if execution is None or execution.status not in (
            ExecutionStatus.COMPLETED, ExecutionStatus.FAILED, ExecutionStatus.TIMEOUT, ExecutionStatus.BLOCKED,
        ):
            return
        run_id = execution.generation_run_id
        if run_id is None:
            return
        project_id = execution.project_id
        project = self.repo.get_project(project_id)
        run = self.repo.get_project_run(project_id, run_id)
        if project is None or run is None:
            return
        owner_id, snapshot_id = project.owner_id, run.snapshot_id
        evaluator = EvaluationService(self.db)
        try:
            evaluator.evaluate_run(owner_id, project_id, run_id, EvaluateRunInput(execution_id=execution_id))
            if snapshot_id is not None:
                evaluator.evaluate_snapshot_generation_success(owner_id, project_id, snapshot_id)
        except AppError as exc:
            self.db.rollback()
            if exc.code not in (
                ErrorCode.NOT_FOUND, ErrorCode.INPUT_INVALID, ErrorCode.RUN_INVALID_STATE,
                ErrorCode.SNAPSHOT_IMMUTABLE,
            ):
                raise
            logger.warning("Evaluation skipped for execution %s (%s)", execution_id, exc.code.value)

    def _recover(self, execution: Execution) -> None:
        """Ends a run whose worker was lost: stop, clean up, never replay and never Completed (SRS 3.13)."""
        at = utcnow()
        problems: list[str | None] = []
        if execution.container_name:
            problems.append(self.launcher.terminate(execution.container_name))
        try:
            problems.append(self._cleanup(self._workspace_path(execution)))
        except (OSError, AppError) as exc:
            problems.append(f"workspace cleanup failed: {type(exc).__name__}")
        execution.logs = [
            *execution.logs,
            *(_system_log("SECURITY", f"Cleanup incident: {issue}") for issue in problems if issue),
            _system_log("WARN", "The worker stopped before confirming a result"),
        ]
        # A stop that could not be confirmed is never reported as Cancelled (SRS 3.13).
        if execution.status == ExecutionStatus.CANCELLING.value and not any(problems):
            self._finish(execution, ExecutionStatus.CANCELLED, at)
        else:
            execution.error_info = _error("runner", "RUNNER_ERROR", "Worker lost before the run finished", at)
            self._finish(execution, ExecutionStatus.FAILED, at)
        execution_id = execution.id
        self.db.commit()
        self._evaluate_finished(execution_id)

    def recover_stale(self) -> int:
        """FR-EXE-004: no execution, container or workspace outlives a crashed worker."""
        cutoff = self._stale_cutoff()
        recovered = 0
        for execution_id in self.repo.list_started_before(cutoff):
            execution = self.repo.lock(execution_id)
            if execution is not None and execution.status in {s.value for s in STARTED_STATUSES}:
                self._recover(execution)
                recovered += 1
            else:
                self.db.commit()
        return recovered

    def run(self, execution_id: uuid.UUID) -> Execution:
        execution = self.repo.lock(execution_id)
        if execution is None:
            raise AppError(ErrorCode.NOT_FOUND, "Execution not found")
        if execution.status != ExecutionStatus.QUEUED.value:
            # Redelivery: a started or finished run is never replayed (SRS 3.13).
            if (execution.status in {s.value for s in STARTED_STATUSES}
                    and execution.started_at is not None and execution.started_at < self._stale_cutoff()):
                self._recover(execution)
            else:
                self.db.commit()
            return execution

        run = self.repo.get_run(execution.generation_run_id) if execution.generation_run_id else None
        snapshot = self.repo.get_snapshot(run.snapshot_id) if run else None
        now = utcnow()
        execution.status, execution.started_at, execution.updated_at = ExecutionStatus.PENDING.value, now, now
        self.db.commit()

        workspace: Path | None = None
        result: LaunchResult | None = None
        try:
            if isinstance(self.launcher, DisabledLauncher):
                # Fail closed before anything is staged on the host: no generated code is written to disk.
                raise SandboxDisabledError("Sandbox execution is disabled until the sandbox security review passes")
            if run is None or snapshot is None or not run.parsed_code:
                raise AppError(ErrorCode.NOT_FOUND, "Generated test artifact is no longer available")
            target_code = self._resolve_target_code(execution, snapshot, run)
            try:
                candidate = self._workspace_path(execution)
                candidate.parent.mkdir(parents=True, exist_ok=True)
                candidate.mkdir(mode=0o700, exist_ok=False)
                workspace = candidate  # Own it before either write, never remove a pre-existing path.
                self._workspace(workspace, run, target_code)
            except OSError as exc:
                raise _WorkspaceError(f"Workspace could not be prepared: {type(exc).__name__}") from exc
            execution = self.repo.lock(execution_id) or execution
            if execution.status != ExecutionStatus.PENDING.value:
                # Cancelled while the workspace was prepared: never start the sandbox.
                execution.logs = [*execution.logs, _system_log("WARN", "Cancelled before the sandbox started")]
                if execution.status == ExecutionStatus.CANCELLING.value:
                    self._finish(execution, ExecutionStatus.CANCELLED, utcnow())
                return execution
            execution.status = ExecutionStatus.RUNNING.value
            execution.container_name = f"tql-exec-{execution.id.hex}"
            execution.logs = [*execution.logs, _system_log("INFO", "Sandbox started")]
            self.db.commit()
            result = self.launcher.run(
                LaunchRequest(
                    container_name=execution.container_name,
                    workspace_host_path=str(workspace),
                    command=pytest_command(TEST_FILE),
                    source_sha256=execution.source_sha256,
                    artifact_sha256=execution.artifact_sha256,
                ),
                should_cancel=lambda: self._cancel_requested(execution_id),
            )
            execution = self.repo.lock(execution_id) or execution
            if execution.status in {s.value for s in TERMINAL_STATUSES}:
                return execution  # recovered meanwhile; a final state never changes
            self._record(execution, run, result, host_paths=[str(workspace)])
        except SandboxDisabledError as exc:
            at = utcnow()
            execution.error_info = _error("sandbox", "SANDBOX_DISABLED", str(exc), at)
            execution.logs = [*execution.logs, _system_log("SECURITY", str(exc))]
            self._finish(execution, ExecutionStatus.BLOCKED, at)
        except _WorkspaceError as exc:
            at = utcnow()
            execution.error_info = _error("workspace", "WORKSPACE_ERROR", str(exc), at)
            self._finish(execution, ExecutionStatus.FAILED, at)
        except AppError as exc:
            at = utcnow()
            execution.error_info = _error("workspace", exc.code.value, exc.message, at)
            self._finish(execution, ExecutionStatus.FAILED, at)
        except Exception as exc:  # noqa: BLE001 — never leave an execution PENDING/RUNNING forever
            at = utcnow()
            execution.error_info = _error("runner", "RUNNER_ERROR", f"Sandbox launcher failed: {type(exc).__name__}", at)
            self._finish(execution, ExecutionStatus.FAILED, at)
        finally:
            try:
                problem = self._cleanup(workspace)
            except OSError as exc:
                problem = f"workspace cleanup failed: {type(exc).__name__}"
            for issue in filter(None, [problem, result.cleanup_error if result else None]):
                # FR-EXE-004: a stop/cleanup problem is recorded separately, never hidden.
                execution.logs = [*execution.logs, _system_log("SECURITY", f"Cleanup incident: {issue}")]
            self.db.commit()
        self._evaluate_finished(execution_id)
        return execution

    def _record(self, execution: Execution, run: GenerationRun, result: LaunchResult, *, host_paths: list[str]) -> None:
        at = utcnow()
        policy = self.launcher.policy
        execution.logs = [
            *execution.logs,
            *sanitize_logs(result.stdout, result.stderr, host_paths=host_paths, limit_bytes=policy.log_limit_bytes),
        ]
        collected = list((run.validation or {}).get("collected_tests") or [])
        if result.exit_code == RUNNER_DISABLED_EXIT_CODE:
            execution.duration_ms = None
            execution.measurement_evidence = None
            execution.error_info = _error("sandbox", "SANDBOX_DISABLED",
                                          "Sandbox runner is fail-closed pending the security review", at)
            self._finish(execution, ExecutionStatus.BLOCKED, at)
            return
        if result.cancelled:
            execution.duration_ms = None
            execution.logs = [*execution.logs, _system_log("WARN", "Sandbox stopped after cancel request")]
            self._finish(execution, ExecutionStatus.CANCELLED, at)
            return
        execution.duration_ms = result.duration_ms
        if result.timed_out or result.oom_killed:
            # No valid pass/fail, coverage or mutation data from a stopped run (FR-EXE-004).
            execution.cases = [
                {"id": f"case-{i + 1}", "name": name, "status": CaseStatus.TIMEOUT.value,
                 "duration_ms": None, "traceback": None}
                for i, name in enumerate(collected)
            ]
            execution.timeout_cases = len(collected)
            # SRS 3.15: RUNNER_TIMEOUT covers both the time and the memory limit.
            limit = (f"{policy.timeout_seconds} seconds" if result.timed_out
                     else f"the memory limit ({policy.memory_bytes // 1024**2} MiB)")
            execution.error_info = _error("runner", "RUNNER_TIMEOUT",
                                          f"Suite exceeded {limit}", at)
            self._finish(execution, ExecutionStatus.TIMEOUT, at)
            return
        execution.measurement_evidence = None
        try:
            suite = extract_junit_report(result.stdout)
            check_exit_code(suite, result.exit_code)
            evidence = self._measurement(execution, result, suite)
        except JUnitError as exc:
            execution.error_info = _error("runner", "RUNNER_ERROR", str(exc), at)
            self._finish(execution, ExecutionStatus.FAILED, at)
            return
        reconcile_with_collected(suite, collected)
        counts = suite.counts()
        execution.cases = suite.cases
        execution.total_cases = len(suite.cases)
        execution.passed_cases = counts["PASSED"]
        execution.failed_cases = counts["FAILED"]
        execution.error_cases = counts["ERROR"]
        execution.skipped_cases = counts["SKIPPED"]
        if suite.problem:
            execution.logs = [*execution.logs, _system_log("WARN", suite.problem)]
        if evidence is not None:
            execution.measurement_evidence = evidence
            execution.duration_ms = evidence["runner"]["duration_ms"]
        if result.exit_code == 124 and evidence is not None:
            execution.error_info = _error("runner", "RUNNER_TIMEOUT", "Runner timed out", at)
            self._finish(execution, ExecutionStatus.TIMEOUT, at)
        elif result.exit_code in (0, 1):
            self._finish(execution, ExecutionStatus.COMPLETED, at)
        elif result.exit_code == PYTEST_EXIT_NO_TESTS:
            execution.error_info = _error("runner", "NO_TESTS_COLLECTED", "pytest collected no tests", at)
            self._finish(execution, ExecutionStatus.FAILED, at)
        else:
            execution.error_info = _error("runner", "RUNNER_ERROR", f"pytest exited {result.exit_code}", at)
            self._finish(execution, ExecutionStatus.FAILED, at)

    @staticmethod
    def _measurement(
        execution: Execution, result: LaunchResult, suite: SuiteResult,
    ) -> dict[str, Any] | None:
        """Bind signed traces to the frozen inputs and the separately parsed JUnit report."""
        passed = result.exit_code in (0, 1)
        expected_counts = {key.lower(): value for key, value in suite.counts().items()}
        evidence = result.verified_evidence
        if evidence is None:
            # Only legacy in-process test doubles may return unsigned completed suites.
            if not passed and result.exit_code != PYTEST_EXIT_NO_TESTS:
                return None
            evidence = {
                "verified": True,
                "source_sha256": execution.source_sha256,
                "artifact_sha256": execution.artifact_sha256,
                "collection": {
                    "status": "COMPLETED", "collection_passed": passed,
                    "collected_count": len(suite.cases),
                },
            }
        else:
            if (
                not isinstance(evidence, dict) or evidence.get("verified") is not True or suite.problem
                or result.exit_code not in (0, 1, PYTEST_EXIT_NO_TESTS, 124)
                or not execution.source_sha256 or not execution.artifact_sha256
                or evidence.get("execution_id", str(execution.id)) != str(execution.id)
                or evidence.get("source_sha256") != execution.source_sha256
                or evidence.get("artifact_sha256") != execution.artifact_sha256
            ):
                raise JUnitError("Runner evidence does not match execution inputs")
            if "junit_sha256" in evidence and evidence["junit_sha256"] != suite.sha256:
                raise JUnitError("JUnit does not match signed report digest")
            collection = evidence.get("collection")
            if (
                not isinstance(collection, dict)
                or collection.get("collection_passed") is not passed
                or type(collection.get("collected_count")) is not int
                or collection["collected_count"] != len(suite.cases)
                or (not passed and suite.cases)
            ):
                raise JUnitError("Runner collection contradicts JUnit")
        runner = evidence.get("runner", {})
        if not isinstance(runner, dict) or runner.get("exit_code", result.exit_code) != result.exit_code:
            raise JUnitError("Runner exit code contradicts JUnit")
        expected_status = "TIMEOUT" if result.exit_code == 124 else "COMPLETED"
        if runner.get("status", expected_status) != expected_status:
            raise JUnitError("Inconsistent runner status")
        if result.exit_code == 124:
            expected_counts["timeout"] = 1
        duration = evidence.get("runner_duration_ms", runner.get("duration_ms", result.duration_ms))
        if runner.get("duration_ms", duration) != duration or (
            duration is not None and (type(duration) is not int or not 0 <= duration <= 2**31 - 1)
        ):
            raise JUnitError("Invalid runner duration")
        measurement = {
            **evidence,
            "runner": {"status": expected_status, **runner, "duration_ms": duration,
                       "exit_code": result.exit_code},
        }
        runtime = evidence.get("runtime", {})
        if not isinstance(runtime, dict) or any(
            type(runtime.get(key, count)) is not int or runtime.get(key, count) != count
            for key, count in expected_counts.items()
        ):
            raise JUnitError("Runner runtime counters contradict JUnit")
        if passed:
            measurement["runtime"] = {"status": "COMPLETED", **expected_counts, **runtime}
        return measurement
