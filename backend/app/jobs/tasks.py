import logging
import smtplib
import uuid
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.core.logging import redact_secrets
from app.core.security import CredentialVault, get_credential_vault
from app.core.srs_contracts import DispatchState
from app.infrastructure.database.session import SessionLocal
from app.infrastructure.email.smtp import send_auth_link
from app.infrastructure.llm import ProviderRegistry
from app.infrastructure.queue.celery_app import celery_app
from app.modules.audit.cleanup import ArtifactCleanupWorker
from app.modules.audit.models import ArtifactCleanupStatus
from app.modules.audit.retention import RetentionService
from app.modules.auth.link_service import AuthLinkService, LinkKind
from app.modules.auth.session_service import SessionService
from app.modules.evaluation.models import MetricRecord
from app.modules.evaluation.service import EvaluationService
from app.modules.execution.service import ExecutionWorker
from app.modules.generation.models import (
    TERMINAL_RUN_STATUSES,
    GenerationAttempt,
    GenerationJob,
    GenerationRun,
    GenerationRunStatus,
)
from app.modules.generation.repository import GenerationRepository
from app.modules.generation.service import GenerationExecutionService, TransientGenerationError

logger = logging.getLogger(__name__)


def _worker_settings() -> Settings:
    return get_settings()


def _worker_vault() -> CredentialVault:
    return get_credential_vault()


def _worker_registry() -> ProviderRegistry:
    return ProviderRegistry.default(_worker_settings())


@celery_app.task(name="system.ping")
def ping() -> dict[str, str]:
    """Safe setup probe. No user-supplied code is executed."""
    return {"status": "ok"}


@celery_app.task(name="auth.cleanup_expired")
def cleanup_expired_auth() -> dict[str, int]:
    with SessionLocal() as db:
        tokens, sessions = SessionService(db).cleanup_expired()
    return {"tokens": tokens, "sessions": sessions}


@celery_app.task(name="auth.request_link", bind=True, ignore_result=True, max_retries=3)
def request_auth_link(self: Any, kind: str, email: str) -> None:
    try:
        with SessionLocal() as db:
            links = AuthLinkService(db, send_auth_link)
            if kind == LinkKind.VERIFY:
                links.send_verification(email)
            elif kind == LinkKind.RESET:
                links.send_password_reset(email)
            else:
                raise ValueError("Invalid email request kind")
    except (OSError, smtplib.SMTPException, ValueError):
        raise self.retry(
            exc=RuntimeError("Email delivery unavailable"),
            countdown=60,
            argsrepr="(<redacted>)",
            kwargsrepr="{}",
        ) from None


def _evaluate_generation_job(db: Session, job_id: uuid.UUID) -> None:
    job = db.get(GenerationJob, job_id)
    if job is None:
        return
    project_id, snapshot_id = job.project_id, job.snapshot_id
    owner_id = GenerationRepository(db).get_owner(project_id)
    if owner_id is None:
        return

    attempts = select(GenerationAttempt.id).where(GenerationAttempt.run_id == GenerationRun.id)
    dispatched = attempts.where(
        GenerationAttempt.dispatch_state.in_([DispatchState.SENT, DispatchState.UNKNOWN])
    ).exists()
    # Older jobs can have dispatch evidence on the run but no attempt rows.
    legacy_dispatch = and_(
        ~attempts.exists(),
        or_(
            GenerationRun.attempt_count > 0,
            GenerationRun.generated_code.is_not(None),
            GenerationRun.response_metadata.is_not(None),
        ),
    )
    has_metrics = select(MetricRecord.id).where(
        MetricRecord.project_id == project_id, MetricRecord.run_id == GenerationRun.id,
    ).exists()
    runs = db.execute(
        select(GenerationRun.id, GenerationRun.status, or_(dispatched, legacy_dispatch), has_metrics)
        .where(GenerationRun.job_id == job_id, GenerationRun.project_id == project_id)
        .order_by(GenerationRun.ordinal)
    ).all()
    evaluator = EvaluationService(db)
    evaluated = False
    all_terminal = bool(runs)
    for run_id, status, was_dispatched, already_evaluated in runs:
        if status not in TERMINAL_RUN_STATUSES:
            all_terminal = False
            continue
        if already_evaluated or (status == GenerationRunStatus.CANCELLED and not was_dispatched):
            continue
        try:
            evaluator.evaluate_run(owner_id, project_id, run_id)
            evaluated = True
        except AppError as exc:
            db.rollback()
            logger.warning("Evaluation skipped for generation run %s (%s)", run_id, exc.code.value)
    if snapshot_id is not None and (all_terminal or evaluated):
        try:
            evaluator.evaluate_snapshot_generation_success(owner_id, project_id, snapshot_id)
        except AppError as exc:
            db.rollback()
            logger.warning("Evaluation skipped for snapshot %s (%s)", snapshot_id, exc.code.value)


@celery_app.task(name="generation.execute_job", bind=True, max_retries=3)
def execute_generation_job(self: Any, job_id: str) -> dict[str, str]:
    parsed_job_id = uuid.UUID(job_id)
    max_attempts = int(getattr(self, "max_retries", 3) or 3) + 1
    try:
        with SessionLocal() as db:
            svc = GenerationExecutionService(
                db,
                vault=_worker_vault(),
                registry=_worker_registry(),
                settings=_worker_settings(),
                max_attempts=max_attempts,
            )
            finished = svc.execute_job(parsed_job_id)
            result = {"job_id": str(finished.id), "status": finished.status}
            _evaluate_generation_job(db, parsed_job_id)
            return result
    except TransientGenerationError as exc:
        safe_msg = redact_secrets(str(exc))
        raise self.retry(
            exc=RuntimeError(safe_msg),
            countdown=exc.countdown,
            argsrepr=f"({job_id!r},)",
            kwargsrepr="{}",
        ) from None


@celery_app.task(name="execution.run", acks_late=True)
def run_execution(execution_id: str) -> dict[str, str]:
    """FR-EXE-001..004: one sandbox execution. The default launcher is disabled (no code runs)."""
    with SessionLocal() as db:
        finished = ExecutionWorker(db, settings=_worker_settings()).run(uuid.UUID(execution_id))
        return {"execution_id": str(finished.id), "status": finished.status}


@celery_app.task(name="execution.recover_stale")
def recover_stale_executions() -> dict[str, int]:
    """FR-EXE-004: ends executions whose worker was lost. Never starts or replays one."""
    with SessionLocal() as db:
        return {"recovered": ExecutionWorker(db, settings=_worker_settings()).recover_stale()}


@celery_app.task(name="artifact.process_cleanup", bind=True, max_retries=5, acks_late=True)
def process_artifact_cleanup(self: Any, outbox_ids: list[str] | str) -> dict[str, int]:
    """Process deferred artifact deletion outbox rows inside the rw worker."""
    raw_ids = [outbox_ids] if isinstance(outbox_ids, str) else list(outbox_ids)
    parsed_ids: list[uuid.UUID] = []
    for raw_id in raw_ids:
        try:
            parsed_ids.append(uuid.UUID(str(raw_id)))
        except ValueError:
            continue

    counts = {"completed": 0, "skipped": 0, "failed": 0, "retrying": 0, "noop": 0}
    retry_candidates: list[tuple[int, str]] = []
    artifact_dir = _worker_settings().artifact_dir

    with SessionLocal() as db:
        worker = ArtifactCleanupWorker(db, artifact_dir=artifact_dir)
        for oid in parsed_ids:
            outcome = worker.process_item(oid)
            if outcome.status == ArtifactCleanupStatus.COMPLETED.value:
                counts["completed"] += 1
            elif outcome.status == ArtifactCleanupStatus.SKIPPED.value:
                counts["skipped"] += 1
            elif outcome.status == ArtifactCleanupStatus.FAILED.value:
                counts["failed"] += 1
            elif outcome.status == ArtifactCleanupStatus.PENDING.value:
                counts["retrying"] += 1
                countdown = outcome.retry_countdown if outcome.retry_countdown is not None else 15
                retry_candidates.append((countdown, outcome.last_error or "Transient artifact IO error"))
            else:
                counts["noop"] += 1

    if retry_candidates and not getattr(self.request, "called_directly", True):
        countdown, err_msg = min(retry_candidates, key=lambda pair: pair[0])
        raise self.retry(
            exc=RuntimeError(redact_secrets(err_msg)),
            countdown=countdown,
            argsrepr=f"({raw_ids!r},)",
            kwargsrepr="{}",
        ) from None
    return counts


@celery_app.task(name="artifact.sweep_cleanup")
def sweep_artifact_cleanup() -> dict[str, int]:
    """Periodic Beat sweep: reclaim stale PROCESSING locks and process due PENDING outbox rows."""
    with SessionLocal() as db:
        return ArtifactCleanupWorker(
            db, artifact_dir=_worker_settings().artifact_dir
        ).sweep_and_process()


@celery_app.task(name="audit.run_retention")
def run_retention_cleanup() -> dict[str, Any]:
    """Periodic Beat retention: prune >90d audit events & raw execution logs and >30d backup JSONs."""
    settings = _worker_settings()
    with SessionLocal() as db:
        outcome = RetentionService(db, settings=settings).run_retention_cleanup()
        return outcome.model_dump(mode="json")
