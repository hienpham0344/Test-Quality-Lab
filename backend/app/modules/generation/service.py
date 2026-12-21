from __future__ import annotations

import hashlib
import time
import uuid
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any

import httpx
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError, ErrorCode
from app.core.logging import redact_secrets, redact_value
from app.core.security import CredentialVault, get_credential_vault
from app.core.srs_contracts import DispatchState
from app.infrastructure.llm import (
    GenerationParameters,
    LLMRequest,
    ProviderId,
    ProviderRegistry,
)
from app.infrastructure.llm.base import ProviderHTTPError
from app.modules.ai_config.repository import AIConfigRepository
from app.modules.ai_config.service import AIConfigService
from app.modules.audit.service import AuditAction, AuditService
from app.modules.experiments.frozen import render_target_prompt
from app.modules.experiments.models import ExperimentSnapshot, ExperimentSnapshotRun
from app.modules.generation.artifacts import check_generated_output
from app.modules.generation.cooldown import ProviderCooldown
from app.modules.generation.errors import (
    ProviderErrorKind,
    RunErrorClass,
    RunErrorCode,
    classify_run_error,
)
from app.modules.generation.models import (
    ACTIVE_JOB_STATUSES,
    TERMINAL_JOB_STATUSES,
    GenerationAttempt,
    GenerationJob,
    GenerationJobStatus,
    GenerationRun,
    GenerationRunStatus,
)
from app.modules.generation.repository import GenerationRepository
from app.modules.generation.schemas import (
    ApprovedSnapshotOption,
    GenerationArtifactsOutput,
    GenerationAttemptOutput,
    GenerationDashboardOutput,
    GenerationErrorOutput,
    GenerationJobOutput,
    GenerationLaunchOutput,
    GenerationRunOutput,
    GenerationStartInput,
)
from app.modules.projects.models import Project
from app.modules.projects.repository import ProjectRepository
from app.modules.prompts.models import StrategyCode
from app.modules.prompts.protocol import protocol_key, require_consistent_protocol
from app.modules.prompts.renderer import normalize_newlines, scrub_text

RETRY_AFTER_DEFAULT_SECONDS = 5.0
RETRY_AFTER_MAX_SECONDS = 3600.0
BROKER_ENQUEUE_FAILED = "BROKER_ENQUEUE_FAILED"

# SQLite ignores FOR UPDATE, including in shared-connection test databases.
_sqlite_launch_lock = Lock()


class PromptSecretDetected(Exception):
    pass


class TransientGenerationError(Exception):
    """Raised when a run hits a retryable transient upstream provider error.

    ``retry_after`` is the provider's header or message hint in seconds (FR-AIC-004).
    """

    def __init__(
        self, message: str, retry_after: float | None = None, *, cooldown_seconds: float = 0
    ) -> None:
        super().__init__(message)
        self.retry_after = retry_after
        self.cooldown_seconds = cooldown_seconds

    @property
    def countdown(self) -> float:
        wait = self.retry_after if self.retry_after is not None else RETRY_AFTER_DEFAULT_SECONDS
        return max(self.cooldown_seconds, min(max(wait, 1.0), RETRY_AFTER_MAX_SECONDS))


def _sha256(text: str | None) -> str | None:
    return hashlib.sha256(text.encode("utf-8")).hexdigest() if text is not None else None


def _iso_utc(dt: datetime) -> str:
    return dt.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z")


def _scrub(value: Any, secrets: Sequence[str] = ()) -> Any:
    return redact_value(value, secrets)


def _attempt_output(attempt: GenerationAttempt) -> GenerationAttemptOutput:
    dto = GenerationAttemptOutput.model_validate(attempt)
    return dto.model_copy(
        update={
            "response_metadata": _scrub(dto.response_metadata),
            "validation": _scrub(dto.validation),
            "error_info": _scrub(dto.error_info),
            "rendered_prompt_redacted": _scrub(dto.rendered_prompt_redacted),
        }
    )


def _build_sanitized_error(
    *,
    stage: str,
    code: str,
    message: str,
    occurred_at: datetime,
    extra_secrets: Sequence[str] = (),
) -> dict[str, str]:
    return {
        "stage": redact_secrets(stage, extra_secrets=extra_secrets),
        "code": redact_secrets(code, extra_secrets=extra_secrets),
        "message": scrub_text(message, extra_secrets),
        "occurred_at": _iso_utc(occurred_at),
    }


class GenerationService:
    def __init__(
        self,
        db: Session,
        vault: CredentialVault | None = None,
        enqueue_fn: Callable[[uuid.UUID], str | None] | None = None,
    ) -> None:
        self.vault = vault
        self.enqueue_fn = enqueue_fn
        self.repo = GenerationRepository(db)
        self.projects = ProjectRepository(db)
        self.ai_repo = AIConfigRepository(db)
        self.ai_service = AIConfigService(db, vault=vault)
        self.audit = AuditService(db)

    def _require_project(self, owner_id: uuid.UUID, project_id: uuid.UUID) -> Project:
        project = self.projects.get(owner_id, project_id)
        if project is None:
            raise AppError(ErrorCode.NOT_FOUND, "Project not found")
        return project

    @staticmethod
    def _to_job_output(job: GenerationJob) -> GenerationJobOutput:
        return GenerationJobOutput(
            id=job.id,
            project_id=job.project_id,
            snapshot_id=job.snapshot_id,
            request_id=job.request_id,
            status=GenerationJobStatus(job.status),
            celery_task_id=job.celery_task_id,
            cancel_reason=_scrub(job.cancel_reason),
            cancelled_at=job.cancelled_at,
            error_summary=_scrub(job.error_summary),
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    @staticmethod
    def _to_error_output(run: GenerationRun) -> GenerationErrorOutput | None:
        err: GenerationErrorOutput | None = None
        if isinstance(run.error_info, dict):
            err = GenerationErrorOutput(
                stage=redact_secrets(str(run.error_info.get("stage", "provider"))),
                code=redact_secrets(str(run.error_info.get("code", "GENERATION_ERROR"))),
                message=scrub_text(str(run.error_info.get("message", "Generation failed"))),
                occurred_at=str(run.error_info.get("occurred_at", _iso_utc(run.updated_at))),
            )
        return err

    @classmethod
    def _to_run_output(
        cls, run: GenerationRun, attempts: list[GenerationAttempt], digest: str | None
    ) -> GenerationRunOutput:
        err = cls._to_error_output(run)
        validation = run.validation if isinstance(run.validation, dict) else None
        history = [_attempt_output(a) for a in attempts]
        last = history[-1] if history else None
        return GenerationRunOutput(
            id=run.id,
            job_id=run.job_id,
            snapshot_id=run.snapshot_id,
            function_name=run.function_name,
            provider=ProviderId(run.provider),
            model=scrub_text(run.model),
            strategy=StrategyCode(run.strategy),
            repeat=run.repeat_index,
            status=GenerationRunStatus(run.status),
            attempt_count=run.attempt_count,
            attempts=history,
            rendered_prompt_redacted=last.rendered_prompt_redacted if last else None,
            rendered_prompt_sha256=last.rendered_prompt_sha256 if last else None,
            target_source_sha256=digest,
            artifact_sha256=run.artifact_sha256,
            error=err,
            artifact_eligible=validation.get("eligible") if validation else None,
            validation_failed_stage=validation.get("failed_stage") if validation else None,
        )

    def get_run_artifacts(
        self, owner_id: uuid.UUID, project_id: uuid.UUID, run_id: uuid.UUID
    ) -> GenerationArtifactsOutput:
        """FR-GEN-002: the raw response of a run; failed runs show their error, never a fake response."""
        self._require_project(owner_id, project_id)
        run = self.repo.get_project_run(project_id, run_id)
        if run is None:
            raise AppError(ErrorCode.NOT_FOUND, "Generation run not found")
        attempts = [_attempt_output(a) for a in self.repo.attempts_by_run([run_id]).get(run_id, [])]
        last = attempts[-1] if attempts else None
        return GenerationArtifactsOutput(
            attempts=attempts,
            rendered_prompt_redacted=last.rendered_prompt_redacted if last else None,
            rendered_prompt_sha256=last.rendered_prompt_sha256 if last else None,
            run_id=run.id,
            job_id=run.job_id,
            status=GenerationRunStatus(run.status),
            raw_response=_scrub(run.generated_code),
            parsed_test=_scrub(run.parsed_code),
            response_metadata=_scrub(run.response_metadata),
            validation=_scrub(run.validation),
            artifact_sha256=run.artifact_sha256,
            error=self._to_error_output(run),
        )

    @staticmethod
    def _to_launch_output(
        job: GenerationJob, *, run_count: int, deduplicated: bool
    ) -> GenerationLaunchOutput:
        return GenerationLaunchOutput(
            job_id=job.id,
            project_id=job.project_id,
            snapshot_id=job.snapshot_id,
            request_id=job.request_id,
            status=GenerationJobStatus(job.status),
            run_count=run_count,
            deduplicated=deduplicated,
            created_at=job.created_at,
        )

    def get_dashboard(
        self, owner_id: uuid.UUID, project_id: uuid.UUID
    ) -> GenerationDashboardOutput:
        self._require_project(owner_id, project_id)
        configured_providers = {item.provider for item in self.ai_repo.list_by_project(project_id)}
        jobs = self.repo.list_project_jobs(project_id)
        active_snapshots = {job.snapshot_id for job in jobs if job.status in ACTIVE_JOB_STATUSES}

        approved_snapshots: list[ApprovedSnapshotOption] = []
        for snap, exp_name in self.repo.list_project_snapshots(project_id):
            if not snap.frozen_prompts or snap.run_count <= 0:
                continue
            needed_providers = {
                str(model_entry.get("provider", ""))
                for model_entry in snap.frozen_models
                if isinstance(model_entry, dict)
            }
            creds_ready = bool(needed_providers) and needed_providers.issubset(configured_providers)
            can_start = creds_ready and (snap.id not in active_snapshots)
            approved_snapshots.append(
                ApprovedSnapshotOption(
                    id=snap.id,
                    experiment_id=snap.experiment_id,
                    name=f"{exp_name} #{snap.snapshot_number}",
                    snapshot_number=snap.snapshot_number,
                    run_count=snap.run_count,
                    can_start=can_start,
                )
            )

        runs = self.repo.list_project_runs(project_id)
        attempts = self.repo.attempts_by_run([r.id for r in runs])
        digests = self.repo.target_digests(project_id)
        return GenerationDashboardOutput(
            launch_enabled=True,
            approved_snapshots=approved_snapshots,
            jobs=[self._to_job_output(j) for j in jobs],
            runs=[self._to_run_output(r, attempts.get(r.id, []), digests.get(r.id)) for r in runs],
        )

    def start_generation(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        payload: GenerationStartInput,
    ) -> GenerationLaunchOutput:
        lock = _sqlite_launch_lock if self.repo.is_sqlite else nullcontext()
        with lock:
            try:
                return self._start_generation(owner_id, project_id, payload)
            except Exception:
                self.repo.rollback()
                raise

    def _start_generation(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        payload: GenerationStartInput,
    ) -> GenerationLaunchOutput:
        self._require_project(owner_id, project_id)
        clean_request_id = payload.request_id.strip()
        if scrub_text(clean_request_id) != clean_request_id:
            raise AppError(ErrorCode.INPUT_INVALID, "Credentials are forbidden in request_id")
        if not clean_request_id:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "request_id cannot be blank",
                {"request_id": "Must contain at least 1 non-whitespace character"},
            )

        # Serialize the request-id and active-job checks with creation on PostgreSQL.
        snapshot = self.repo.get_project_snapshot(project_id, payload.snapshot_id, lock=True)

        existing = self.repo.get_job_by_request_id(project_id, clean_request_id)
        if existing is not None:
            return self._retry_launch(existing, payload.snapshot_id)
        if snapshot is None:
            raise AppError(ErrorCode.NOT_FOUND, "Experiment snapshot not found")

        planned_runs = self.repo.list_snapshot_runs(snapshot.id)
        if not planned_runs:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "Snapshot contains no planned runs",
                {"snapshot_id": "Run count must be greater than zero"},
            )

        # Verify frozen prompt approval metadata exists for every planned strategy.
        for pr in planned_runs:
            if pr.strategy not in snapshot.frozen_prompts:
                raise AppError(
                    ErrorCode.PROMPT_NOT_APPROVED,
                    f"Snapshot lacks frozen approved prompt for {pr.strategy}",
                    {"strategy": pr.strategy},
                )

        # Verify encrypted provider credentials currently exist for all required providers.
        seen_providers: list[str] = []
        for model_item in snapshot.frozen_models:
            prov_name = str(model_item.get("provider", ""))
            if prov_name and prov_name not in seen_providers:
                seen_providers.append(prov_name)
        for pr in planned_runs:
            if pr.provider not in seen_providers:
                seen_providers.append(pr.provider)
        for prov_name in seen_providers:
            self.ai_service.get_credential_metadata(owner_id, project_id, prov_name)

        # Block concurrent launch of the same snapshot under a different request_id.
        active = self.repo.get_active_job_for_snapshot(snapshot.id)
        if active is not None:
            raise AppError(
                ErrorCode.GENERATION_CONFLICT,
                "Snapshot already has an active generation job",
                {"snapshot_id": "An active generation job is already queued or running"},
            )

        now = utcnow()
        job_id = uuid.uuid4()
        job = GenerationJob(
            id=job_id,
            project_id=project_id,
            snapshot_id=snapshot.id,
            request_id=clean_request_id,
            status=GenerationJobStatus.QUEUED.value,
            celery_task_id=None,
            cancel_reason=None,
            cancelled_at=None,
            created_at=now,
            updated_at=now,
        )
        run_rows = [
            GenerationRun(
                id=uuid.uuid4(),
                job_id=job_id,
                project_id=project_id,
                snapshot_id=snapshot.id,
                snapshot_run_id=pr.id,
                ordinal=pr.ordinal,
                function_name=pr.function_name,
                provider=pr.provider,
                model=pr.model,
                strategy=pr.strategy,
                repeat_index=pr.repeat_index,
                status=GenerationRunStatus.QUEUED.value,
                attempt_count=0,
                generated_code=None,
                artifact_relpath=None,
                artifact_sha256=None,
                prompt_tokens=None,
                completion_tokens=None,
                latency_ms=None,
                error_info=None,
                started_at=None,
                finished_at=None,
                created_at=now,
                updated_at=now,
            )
            for pr in planned_runs
        ]

        try:
            self.repo.add_job(job)
            self.repo.flush()
            self.repo.add_runs(run_rows)
            self.audit.record(AuditAction.GENERATION_STARTED, owner_id)
            self.repo.commit()
        except IntegrityError:
            self.repo.rollback()
            raced = self.repo.get_job_by_request_id(project_id, clean_request_id)
            if raced is not None:
                return self._retry_launch(raced, payload.snapshot_id)
            raise

        return self._dispatch_launch(job_id, len(run_rows), deduplicated=False)

    def _retry_launch(self, job: GenerationJob, snapshot_id: uuid.UUID) -> GenerationLaunchOutput:
        if job.snapshot_id != snapshot_id:
            raise AppError(
                ErrorCode.GENERATION_CONFLICT,
                "request_id was already used for a different snapshot",
                {"request_id": "Already bound to another snapshot_id"},
            )
        job_id = job.id
        locked = self.repo.lock_job(job_id)
        if locked is not None and locked.status == GenerationJobStatus.PAUSED:
            self.repo.resume_paused(locked, utcnow())
        run_count = len(self.repo.list_job_runs(job_id))
        self.repo.commit()
        return self._dispatch_launch(job_id, run_count, deduplicated=True)

    def _dispatch_launch(
        self, job_id: uuid.UUID, run_count: int, *, deduplicated: bool
    ) -> GenerationLaunchOutput:
        # Lock the committed job so simultaneous retries cannot both publish it.
        job = self.repo.lock_job(job_id)
        if job is None:
            raise AppError(ErrorCode.NOT_FOUND, "Generation job not found")
        if (
            self.enqueue_fn is not None
            and job.status == GenerationJobStatus.QUEUED.value
            and job.celery_task_id is None
        ):
            try:
                task_id = self.enqueue_fn(job_id)
            except Exception:
                message = "Could not enqueue the generation job. Retry with the same request_id."
                now = utcnow()
                job.error_summary = {
                    "code": BROKER_ENQUEUE_FAILED,
                    "message": message,
                    "occurred_at": _iso_utc(now),
                }
                job.updated_at = now
                self.repo.commit()
                raise AppError(ErrorCode.SERVICE_UNAVAILABLE, message) from None

            # An eager worker may have updated the job during enqueue.
            self.repo.refresh(job)
            if task_id and job.celery_task_id is None:
                job.celery_task_id = str(task_id)
                if (job.error_summary or {}).get("code") == BROKER_ENQUEUE_FAILED:
                    job.error_summary = None
                    job.updated_at = utcnow()

        result = self._to_launch_output(job, run_count=run_count, deduplicated=deduplicated)
        self.repo.commit()
        return result

    def cancel_job(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        job_id: uuid.UUID,
        reason: str | None = None,
    ) -> GenerationJobOutput:
        self._require_project(owner_id, project_id)
        job = self.repo.lock_job(job_id, project_id)
        if job is None:
            raise AppError(ErrorCode.NOT_FOUND, "Generation job not found")
        if job.status in (GenerationJobStatus.CANCELLING, GenerationJobStatus.CANCELLED):
            result = self._to_job_output(job)
            self.repo.commit()
            return result
        if job.status in TERMINAL_JOB_STATUSES:
            raise AppError(
                ErrorCode.GENERATION_CONFLICT,
                f"Generation job is already in terminal state {job.status}",
                {"status": job.status},
            )

        now = utcnow()
        clean_reason = scrub_text((reason or "").strip()) or "Cancelled by user"
        job.cancel_reason = clean_reason[:500]
        job.cancelled_at = now
        job.updated_at = now
        self.repo.cancel_runs(
            job,
            _build_sanitized_error(
                stage="cancel", code="CANCELLED", message=job.cancel_reason, occurred_at=now
            ),
            now,
        )

        self.audit.record(AuditAction.GENERATION_CANCELLED, owner_id)
        self.repo.commit()
        self.repo.refresh(job)
        return self._to_job_output(job)


@dataclass
class _Outcome:
    state: DispatchState = DispatchState.NOT_SENT
    cooldown_seconds: int = 0
    received: datetime | None = None
    raw: str | None = None
    parsed: str | None = None
    metadata: dict[str, Any] | None = None
    validation: dict[str, Any] | None = None
    error: RunErrorClass | None = None
    info: dict[str, str] | None = None


class GenerationExecutionService:
    """Idempotent worker execution service rendering frozen prompts and saving redacted artifacts."""

    def __init__(
        self,
        db: Session,
        vault: CredentialVault | None = None,
        registry: ProviderRegistry | None = None,
        settings: Settings | None = None,
        max_attempts: int = 3,
    ) -> None:
        self.settings = settings or get_settings()
        self.vault = vault
        self.registry = registry or ProviderRegistry.default(self.settings)
        self.max_attempts = max(1, max_attempts)
        self.repo = GenerationRepository(db)
        self.ai_service = AIConfigService(db, vault=self.vault)

        self.cooldown = ProviderCooldown(self.settings.redis_url)

    def _render_frozen_prompt(
        self, snapshot: ExperimentSnapshot, run: ExperimentSnapshotRun
    ) -> tuple[str | None, str]:
        prompt = snapshot.frozen_prompts.get(run.strategy)
        if not isinstance(prompt, dict):
            raise AppError(ErrorCode.PROMPT_NOT_APPROVED, "Missing frozen prompt")
        run_digest = run.target_source_sha256 or snapshot.source_sha256
        fn = next(
            (
                fn
                for fn in snapshot.frozen_functions
                if fn["name"] == run.function_name
                and (
                    fn.get("target_source_sha256")
                    or fn.get("source_sha256")
                    or snapshot.source_sha256
                )
                == run_digest
            ),
            None,
        )
        if fn is None:
            raise AppError(ErrorCode.INPUT_INVALID, "Frozen target is missing")
        rendered = render_target_prompt(
            run.strategy, prompt, fn, snapshot.frozen_rows, snapshot.frozen_code
        )
        if rendered.rendered_sha256 != run.rendered_prompt_sha256:
            raise AppError(ErrorCode.INPUT_INVALID, "Frozen prompt hash mismatch")
        return rendered.rendered_system, rendered.rendered_user

    @staticmethod
    def _verify_protocol(snapshot: ExperimentSnapshot) -> None:
        keys = set()
        for prompt in snapshot.frozen_prompts.values():
            try:
                key = protocol_key(
                    prompt.get("origin"), prompt.get("schema_version"), prompt.get("output_schema")
                )
                if _sha256(key[1]) != prompt.get("output_schema_sha256"):
                    raise ValueError("Output schema hash mismatch")
            except (ValueError, AttributeError) as exc:
                raise AppError(
                    ErrorCode.PROMPT_NOT_APPROVED, "Invalid frozen output protocol"
                ) from exc
            keys.add(key)
        require_consistent_protocol(keys)

    def _write_redacted_artifact(
        self,
        *,
        project_id: uuid.UUID,
        job_id: uuid.UUID,
        run_id: uuid.UUID,
        sanitized_code: str,
    ) -> tuple[str, str]:
        artifact_root = Path(self.settings.artifact_dir).resolve(strict=False)
        artifact_root.mkdir(parents=True, exist_ok=True)

        proj_dir = artifact_root / str(project_id)
        job_dir = proj_dir / str(job_id)
        target_file = job_dir / f"{run_id}.py"

        for candidate in (proj_dir, job_dir, target_file):
            if candidate.is_symlink():
                raise AppError(
                    ErrorCode.ACCESS_DENIED,
                    "Artifact path symlink traversal is forbidden",
                )

        resolved_target = target_file.resolve(strict=False)
        if not resolved_target.is_relative_to(artifact_root):
            raise AppError(
                ErrorCode.ACCESS_DENIED,
                "Artifact path escapes configured artifact root",
            )

        job_dir.mkdir(parents=True, exist_ok=True)
        for candidate in (proj_dir, job_dir, target_file):
            if candidate.is_symlink():
                raise AppError(
                    ErrorCode.ACCESS_DENIED,
                    "Artifact path symlink traversal is forbidden",
                )
        if not target_file.resolve(strict=False).is_relative_to(artifact_root):
            raise AppError(
                ErrorCode.ACCESS_DENIED,
                "Artifact path escapes configured artifact root",
            )

        normalized = normalize_newlines(sanitized_code)
        target_file.write_text(normalized, encoding="utf-8")
        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        relpath = f"{project_id}/{job_id}/{run_id}.py"
        return relpath, digest

    def _dispatch(
        self,
        owner_id: uuid.UUID,
        job_id: uuid.UUID,
        run_id: uuid.UUID,
        attempt_id: uuid.UUID,
        plan: ExperimentSnapshotRun,
        snapshot: ExperimentSnapshot,
        protocol_error: AppError | None,
    ) -> _Outcome:
        result = _Outcome()
        secrets: list[str] = []
        try:
            if protocol_error:
                raise protocol_error
            project_id = snapshot.project_id
            provider = plan.provider
            credential = self.ai_service.get_credential_metadata(owner_id, project_id, provider)
            version = (credential.id, credential.updated_at)
            cooldown_key = self.cooldown.key(credential.id, provider, plan.model)
            remaining = self.cooldown.remaining(cooldown_key)
            if remaining:
                result.error = RunErrorClass(
                    ProviderErrorKind.QUOTA,
                    "provider",
                    RunErrorCode.PROVIDER_PAUSED,
                    False,
                    pauses_provider=True,
                    retry_after=remaining,
                )
                result.info = _build_sanitized_error(
                    stage="provider",
                    code=RunErrorCode.PROVIDER_PAUSED,
                    message="Provider cooldown is active",
                    occurred_at=utcnow(),
                )
                return result

            system, user = self._render_frozen_prompt(snapshot, plan)
            if any(scrub_text(text) != text for text in (system or "", user)):
                raise PromptSecretDetected("Rendered prompt contains a credential or secret.")
            if self.ai_service.vault is None:
                self.ai_service.vault = get_credential_vault(self.settings)
            api_key = self.ai_service.resolve_api_key(owner_id, snapshot.project_id, plan.provider)
            secrets.append(api_key.get_secret_value().strip())
            rendered = {
                "system": scrub_text(system, secrets) if system is not None else None,
                "user": scrub_text(user, secrets),
            }
            if rendered["system"] != system or rendered["user"] != user:
                raise PromptSecretDetected("Rendered prompt contains a credential or secret.")
            adapter = self.registry.get(plan.provider)
            params = GenerationParameters.model_validate(snapshot.frozen_parameters)
            request = LLMRequest(
                model=plan.model,
                user_prompt=user,
                system_prompt=system,
                parameters=params,
                target_function=plan.function_name,
            )
            if not self.repo.mark_sending(
                job_id, run_id, attempt_id, rendered, plan.rendered_prompt_sha256, utcnow()
            ):
                self.repo.commit()
                return result
            self.repo.commit()

            current = self.ai_service.get_credential_metadata(owner_id, project_id, provider)
            if (current.id, current.updated_at) != version:
                raise AppError(ErrorCode.CREDENTIAL_MISSING, "Provider credential changed")
            self.repo.commit()
            result.state = DispatchState.UNKNOWN
            response = adapter.generate(request, api_key)
            result.received = utcnow()
            result.state = DispatchState.SENT
            result.raw = scrub_text(response.content, secrets)
            result.metadata = _scrub(
                {
                    "provider": plan.provider,
                    "model_requested": plan.model,
                    "model_returned": response.model,
                    "finish_reason": response.finish_reason,
                    "truncated": response.finish_reason in ("length", "max_tokens", "MAX_TOKENS"),
                    "usage": {
                        "prompt_tokens": response.usage.prompt_tokens,
                        "completion_tokens": response.usage.completion_tokens,
                        "total_tokens": response.usage.total_tokens,
                    },
                    "latency_ms": response.latency_ms,
                    "parameters": params.model_dump(mode="json"),
                    "system_prompt_sha256": _sha256(system),
                    "user_prompt_sha256": _sha256(user),
                    "response_sha256": _sha256(result.raw),
                    "response_chars": len(result.raw),
                    "received_at": _iso_utc(result.received),
                },
                secrets,
            )
            check = check_generated_output(
                result.raw, plan.function_name, snapshot.frozen_prompts[plan.strategy]["output_schema"]
            )
            result.validation = _scrub(check.to_json(), secrets)
            result.parsed = check.parsed_code
            if not check.eligible:
                stage = {
                    "parsed": "parse",
                    "syntax_valid": "syntax",
                    "structure_valid": "structure",
                    "target_linked": "target_link",
                }.get(check.failed_stage or "", "collection")
                result.error = RunErrorClass(
                    ProviderErrorKind.ARTIFACT, stage, RunErrorCode.ARTIFACT_INVALID, False
                )
                result.info = _build_sanitized_error(
                    stage=stage,
                    code=result.error.code,
                    message=check.reason or "Invalid test artifact",
                    occurred_at=utcnow(),
                    extra_secrets=secrets,
                )
        except Exception as exc:
            error = (
                RunErrorClass(ProviderErrorKind.PROMPT, "prompt", "PROMPT_SECRET_DETECTED", False)
                if isinstance(exc, PromptSecretDetected)
                else classify_run_error(exc)
            )
            if result.state == DispatchState.UNKNOWN and error.pauses_provider:
                result.cooldown_seconds = self.cooldown.pause(cooldown_key, error.retry_after)
            if result.state == DispatchState.UNKNOWN:
                if isinstance(exc, AppError) and exc.code in (
                    ErrorCode.CREDENTIAL_MISSING,
                    ErrorCode.INPUT_INVALID,
                ):
                    result.state = DispatchState.NOT_SENT
                elif (
                    isinstance(exc, AppError)
                    and exc.code == ErrorCode.PROVIDER_UPSTREAM_ERROR
                    and not (isinstance(exc.__cause__, httpx.TransportError) or error.is_timeout)
                ):
                    result.state = DispatchState.SENT
                    result.metadata = _scrub({
                        "provider": plan.provider,
                        "model_requested": plan.model,
                        "http_status": exc.status_code if isinstance(exc,ProviderHTTPError) else None,
                        "retry_after_seconds": error.retry_after,
                        "http_received_at": _iso_utc(utcnow()),
                    }, secrets)
            if (
                result.state == DispatchState.NOT_SENT
                and isinstance(exc, AppError)
                and exc.code
                in (
                    ErrorCode.ACCESS_DENIED,
                    ErrorCode.CREDENTIAL_MISSING,
                    ErrorCode.SERVICE_UNAVAILABLE,
                )
            ):
                error = RunErrorClass(
                    ProviderErrorKind.CREDENTIAL, "credential", exc.code.value, False
                )
            result.error = error
            result.info = _build_sanitized_error(
                stage=error.stage,
                code=error.code,
                message=(exc.message if isinstance(exc, AppError) else str(exc))
                or "Generation failed",
                occurred_at=utcnow(),
                extra_secrets=secrets,
            )
        return result

    def _pause_provider_runs(
        self, job: GenerationJob, failed: GenerationRun, error: RunErrorClass, at: datetime
    ) -> None:
        external = error.code == RunErrorCode.PROVIDER_PAUSED
        paused = int(external)
        info = _build_sanitized_error(
            stage="provider",
            code=RunErrorCode.PROVIDER_PAUSED,
            message="Provider quota or rate limit reached. Run was not sent.",
            occurred_at=at,
        )
        for run in self.repo.list_job_runs(job.id, lock=True):
            if (
                run.provider != failed.provider
                or run.status != GenerationRunStatus.QUEUED
                or run.model != failed.model
            ):
                continue
            if self.repo.transition_run(
                run, GenerationRunStatus.QUEUED, GenerationRunStatus.PAUSED, at
            ):
                run.error_info = info
                self.repo.close_prepared(run.id, info, at)
                paused += 1
        if job.error_summary is None:
            job.error_summary = {
                "code": error.code,
                "provider": failed.provider,
                "first_failed_run_id": str(failed.id),
                "first_failed_ordinal": failed.ordinal,
                "first_failed_run_ordinal": failed.ordinal,
                "unsent_runs": paused,
                "retry_after_seconds": error.retry_after,
                "occurred_at": _iso_utc(at),
            }

    def _finish(
        self, job_id: uuid.UUID, run_id: uuid.UUID, attempt_id: uuid.UUID, result: _Outcome
    ) -> None:
        job = self.repo.lock_job(job_id)
        if job is None:
            raise AppError(ErrorCode.NOT_FOUND, "Generation job not found")
        run = self.repo.lock_run(job_id, run_id)
        attempt = self.repo.get_attempt(attempt_id)
        if attempt.finished_at is not None:
            self.repo.commit()
            return
        now = utcnow()
        attempt.dispatch_state = result.state
        if result.state == DispatchState.NOT_SENT:
            attempt.dispatched_at = None
        attempt.response_received_at = result.received
        attempt.finished_at = now
        attempt.response_metadata = result.metadata
        attempt.validation = result.validation
        attempt.error_info = result.info
        cancelled = job.status in (GenerationJobStatus.CANCELLING, GenerationJobStatus.CANCELLED)
        if cancelled or run.status != GenerationRunStatus.RUNNING:
            if run.status in (GenerationRunStatus.RUNNING, GenerationRunStatus.CANCELLING):
                self.repo.transition_run(run, run.status, GenerationRunStatus.CANCELLED, now)
                run.finished_at = now
            if not attempt.error_info:
                attempt.error_info = _build_sanitized_error(
                    stage="cancel",
                    code="CANCELLED",
                    message=job.cancel_reason or "Cancelled by user",
                    occurred_at=now,
                )
            if run.status == GenerationRunStatus.CANCELLED:
                run.error_info = _build_sanitized_error(
                    stage="cancel",code="CANCELLED",message=job.cancel_reason or "Cancelled by user",
                    occurred_at=job.cancelled_at or now,
                )
            self.repo.commit()
            return

        run.generated_code = result.raw
        run.parsed_code = result.parsed
        run.validation = result.validation
        run.response_metadata = result.metadata
        if result.metadata and "usage" in result.metadata:
            run.prompt_tokens = result.metadata["usage"]["prompt_tokens"]
            run.completion_tokens = result.metadata["usage"]["completion_tokens"]
            run.latency_ms = result.metadata["latency_ms"]
        error = result.error
        if error is None and result.validation and result.validation["eligible"] and result.parsed:
            try:
                run.artifact_relpath, run.artifact_sha256 = self._write_redacted_artifact(
                    project_id=job.project_id,
                    job_id=job_id,
                    run_id=run_id,
                    sanitized_code=result.parsed,
                )
                attempt.artifact_sha256 = run.artifact_sha256
            except (AppError, OSError) as exc:
                code = exc.code.value if isinstance(exc, AppError) else "ARTIFACT_WRITE_FAILED"
                error = RunErrorClass(ProviderErrorKind.ARTIFACT, "artifact", code, False)
                attempt.error_info = _build_sanitized_error(
                    stage=error.stage,
                    code=code,
                    message="Cannot persist generated artifact",
                    occurred_at=now,
                )
        run.error_info = attempt.error_info
        retry = error is not None and error.retryable and run.attempt_count < self.max_attempts
        if retry:
            status = GenerationRunStatus.QUEUED
        elif error and error.code == RunErrorCode.PROVIDER_PAUSED:
            status = GenerationRunStatus.PAUSED
        elif error and error.is_timeout:
            status = GenerationRunStatus.TIMEOUT
        elif error or not result.validation or not result.validation["eligible"] or not run.artifact_sha256:
            status = GenerationRunStatus.FAILED
        else:
            status = GenerationRunStatus.COMPLETED

        if not self.repo.transition_run(run, GenerationRunStatus.RUNNING, status, now):
            self.repo.rollback()
            return
        if status not in (GenerationRunStatus.QUEUED, GenerationRunStatus.PAUSED):
            run.finished_at = now
        if retry:
            job.status = GenerationJobStatus.QUEUED
            job.updated_at = now
        elif error and error.pauses_provider:
            self.repo.flush()
            self._pause_provider_runs(job, run, error, now)
        self.repo.commit()
        if retry and error and result.info:
            # A Celery retry starts a fresh loop. Pace this job without extending shared cooldowns.
            raise TransientGenerationError(
                result.info["message"], retry_after=error.retry_after,
                cooldown_seconds=max(
                    result.cooldown_seconds, self.settings.generation_min_interval_seconds
                ),
            )

    def _wait_for_dispatch(self, job: GenerationJob, deadline: float) -> bool:
        """Poll for cancellation without holding a transaction or reserving the next attempt."""
        while (remaining := deadline - time.monotonic()) > 0:
            self.repo.refresh(job)
            running = job.status == GenerationJobStatus.RUNNING
            self.repo.commit()
            if not running:
                return False
            time.sleep(min(remaining, 1.0))
        return True

    def execute_job(self, job_id: uuid.UUID) -> GenerationJob:
        job = self.repo.lock_job(job_id)
        if job is None:
            raise AppError(ErrorCode.NOT_FOUND, "Generation job not found")
        if job.status != GenerationJobStatus.QUEUED:
            self.repo.commit()
            self.repo.refresh(job)
            return job
        owner_id = self.repo.get_owner(job.project_id)
        if owner_id is None:
            raise AppError(ErrorCode.NOT_FOUND, "Project not found")
        snapshot, plans = self.repo.load_plan(job.snapshot_id)
        queued = [
            (run.id, run.snapshot_run_id)
            for run in self.repo.list_job_runs(job_id)
            if run.status == GenerationRunStatus.QUEUED
        ]
        job.status = GenerationJobStatus.RUNNING
        job.updated_at = utcnow()
        self.repo.commit()

        protocol_error = None
        try:
            self._verify_protocol(snapshot)
        except AppError as exc:
            protocol_error = exc
        paused_models: set[tuple[str, str]] = set()
        interval = self.settings.generation_min_interval_seconds
        next_dispatch_at: float | None = None
        for run_id, plan_id in queued:
            plan = plans[plan_id]
            if (plan.provider, plan.model) in paused_models:
                continue
            if next_dispatch_at is not None and not self._wait_for_dispatch(job, next_dispatch_at):
                break
            attempt = self.repo.prepare_attempt(job_id, run_id, utcnow())
            if attempt is None:
                self.repo.commit()
                continue
            attempt_id, attempt_no = attempt.id, attempt.attempt_no
            self.repo.commit()
            result = self._dispatch(
                owner_id, job_id, run_id, attempt_id, plan, snapshot, protocol_error
            )
            if interval and result.state != DispatchState.NOT_SENT:
                next_dispatch_at = time.monotonic() + interval
            error = result.error
            if (
                error
                and error.pauses_provider
                and error.code != RunErrorCode.PROVIDER_PAUSED
                and (not error.retryable or attempt_no >= self.max_attempts)
            ):
                paused_models.add((plan.provider, plan.model))
            if error and error.code == RunErrorCode.PROVIDER_PAUSED:
                paused_models.add((plan.provider, plan.model))
            self._finish(job_id, run_id, attempt_id, result)

        job = self.repo.lock_job(job_id)
        if job is None:
            raise AppError(ErrorCode.NOT_FOUND, "Generation job not found")
        statuses = {run.status for run in self.repo.list_job_runs(job_id, lock=True)}
        if job.status in (GenerationJobStatus.CANCELLING, GenerationJobStatus.CANCELLED):
            if not statuses.intersection(
                {GenerationRunStatus.RUNNING, GenerationRunStatus.CANCELLING}
            ):
                job.status = GenerationJobStatus.CANCELLED
        elif GenerationRunStatus.PAUSED in statuses:
            job.status = GenerationJobStatus.PAUSED
        elif statuses == {GenerationRunStatus.COMPLETED}:
            job.status = GenerationJobStatus.COMPLETED
        else:
            job.status = GenerationJobStatus.FAILED
        job.updated_at = utcnow()
        self.repo.commit()
        self.repo.refresh(job)
        return job
