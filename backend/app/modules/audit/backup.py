"""Deterministic secret-free project backup export and checksum-verified restore."""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.exceptions import AppError, ErrorCode
from app.core.logging import SENSITIVE_FIELD, redact_secrets, redact_value
from app.core.srs_contracts import (
    CSV_MAX_REQUEST_BYTES,
    PYTHON_SOURCE_MAX_BYTES,
    DispatchState,
    PromptOrigin,
    SourceOrigin,
)
from app.modules.audit.backup_links import prepare_restore
from app.modules.audit.integrity import _collect_project_artifact_refs
from app.modules.audit.service import AuditAction, AuditService
from app.modules.datasets.models import Dataset, DatasetVersion
from app.modules.datasets.service import _snapshot_hash as compute_dataset_sha256
from app.modules.evaluation.models import AssertionReview, MetricName, MetricRecord
from app.modules.execution.models import Execution
from app.modules.experiments.frozen import (
    SNAPSHOT_HASH_VERSION,
    compute_snapshot_hash,
    derive_experiment_input_mode,
    frozen_target_key,
    target_key_from_row,
    verify_snapshot_hash,
)
from app.modules.experiments.models import Experiment, ExperimentSnapshot, ExperimentSnapshotRun
from app.modules.generation.models import GenerationAttempt, GenerationJob, GenerationRun
from app.modules.projects.models import Project, ProjectHistory
from app.modules.projects.repository import ProjectRepository
from app.modules.prompts.models import PromptStatus, PromptTemplate, PromptVersion, StrategyCode
from app.modules.prompts.protocol import validate_output_schema, validate_schema_version
from app.modules.prompts.renderer import compute_template_sha256, extract_template_variables
from app.modules.reporting.csv_export import resolve_safe_artifact_path
from app.modules.sources.models import Source, SourceVersion
from app.modules.sources.policy import SourcePolicyError, inspect_python

BACKUP_SCHEMA_VERSION = "1.0"
REQUIRED_BUNDLE_KEYS = frozenset(
    {
        "schema_version",
        "project",
        "project_history",
        "sources",
        "datasets",
        "prompts",
        "experiments",
        "snapshots",
        "artifact_checksums",
        "bundle_sha256",
    }
)
FORBIDDEN_BUNDLE_KEYS = frozenset({"provider_credentials", "ai_configs"})
_FORBIDDEN_MODEL_KEYS = frozenset(
    {
        "api_key",
        "apikey",
        "secret",
        "encrypted_secret",
        "token",
        "access_token",
        "refresh_token",
        "password",
    }
)
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_VALID_METRIC_STATES = frozenset({"MEASURED", "N/A", "FAILED", "TIMEOUT"})
_VALID_DISPATCH_STATES = frozenset(item.value for item in DispatchState)
_VALID_PROMPT_ORIGINS = frozenset(item.value for item in PromptOrigin)
_VALID_PROMPT_STATUSES = frozenset(item.value for item in PromptStatus)
_VALID_STRATEGIES = frozenset(item.value for item in StrategyCode)
_VALID_SOURCE_ORIGINS = frozenset(item.value for item in SourceOrigin)


def _canonical_sha256(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHA256_RE.fullmatch(value))


def _uuid_or_none(value: uuid.UUID | None) -> str | None:
    return str(value) if value is not None else None


def _parse_optional_uuid(raw: Any, *, field_name: str) -> uuid.UUID | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, uuid.UUID):
        return raw
    if not isinstance(raw, str):
        raise AppError(
            ErrorCode.INPUT_INVALID,
            f"Invalid UUID for {field_name}",
            {field_name: "Must be a valid UUID string or null"},
        )
    cleaned = raw.strip()
    if not cleaned:
        return None
    try:
        return uuid.UUID(cleaned)
    except ValueError as exc:
        raise AppError(
            ErrorCode.INPUT_INVALID,
            f"Invalid UUID for {field_name}",
            {field_name: "Malformed UUID"},
        ) from exc


def _parse_required_uuid(raw: Any, *, field_name: str) -> uuid.UUID:
    parsed = _parse_optional_uuid(raw, field_name=field_name)
    if parsed is None:
        raise AppError(
            ErrorCode.INPUT_INVALID,
            f"Missing required UUID for {field_name}",
            {field_name: "Required UUID"},
        )
    return parsed


def _safe_csv(raw: bytes | None) -> str | None:
    if raw is None:
        return None
    text = raw.decode("utf-8")
    # A redacted copy cannot be represented as the original bytes. Retain only its digest.
    if SENSITIVE_FIELD.search(text.split("\n", 1)[0]) or redact_secrets(text) != text:
        return None
    return text


def _scrub_value(value: Any) -> Any:
    return redact_value(value)


def _scrub_frozen_models(models: Any) -> list[dict[str, Any]]:
    if not isinstance(models, list):
        return []
    cleaned: list[dict[str, Any]] = []
    for item in models:
        if isinstance(item, dict):
            cleaned.append(
                {
                    str(k): _scrub_value(v)
                    for k, v in item.items()
                    if str(k).lower() not in _FORBIDDEN_MODEL_KEYS
                }
            )
    return cleaned


def _refresh_row_python_digests(
    rows: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, Any]] | None, dict[tuple[str, str], str]]:
    """Recompute embedded python_source SHA-256s if secret redaction changed row source text."""
    if rows is None:
        return None, {}
    updated_rows: list[dict[str, Any]] = []
    remapped_digests: dict[tuple[str, str], str] = {}
    for raw_row in rows:
        if not isinstance(raw_row, dict):
            updated_rows.append(raw_row)
            continue
        row = copy.deepcopy(raw_row)
        code = row.get("python_source")
        if isinstance(code, str) and code.strip():
            new_sha = hashlib.sha256(code.encode("utf-8")).hexdigest()
            fn_name = str(row.get("function_name") or "")
            for field in ("source_sha256", "target_source_sha256"):
                old_val = row.get(field)
                if isinstance(old_val, str) and old_val:
                    remapped_digests[(old_val.lower(), fn_name)] = new_sha
                    row[field] = new_sha
        updated_rows.append(row)
    return updated_rows, remapped_digests


def _parse_iso_dt(raw: Any, *, fallback: datetime) -> datetime:
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=None)
    if isinstance(raw, str) and raw.strip():
        cleaned = raw.strip()
        if cleaned.endswith(("Z", "z")):
            cleaned = f"{cleaned[:-1]}+00:00"
        try:
            return datetime.fromisoformat(cleaned).replace(tzinfo=None)
        except ValueError:
            return fallback
    return fallback


def _parse_optional_iso_dt(raw: Any, *, fallback: datetime) -> datetime | None:
    if raw is None or raw == "":
        return None
    return _parse_iso_dt(raw, fallback=fallback)


def _derive_draft_input_mode(draft_cfg: Any) -> str | None:
    if not isinstance(draft_cfg, dict):
        return None
    try:
        src_id = _parse_optional_uuid(draft_cfg.get("source_id"), field_name="draft_config.source_id")
        ds_id = _parse_optional_uuid(draft_cfg.get("dataset_id"), field_name="draft_config.dataset_id")
        return derive_experiment_input_mode(src_id, ds_id).value
    except (AppError, ValueError):
        return None


def _validate_embedded_python_rows(rows: Any, *, field_name: str, require_source: bool = False) -> None:
    if rows is None:
        if require_source:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                f"{field_name} is required for CSV_ONLY snapshot",
                {field_name: "Required"},
            )
        return
    if not isinstance(rows, list) or (require_source and not rows):
        raise AppError(
            ErrorCode.INPUT_INVALID,
            f"Invalid {field_name} in backup bundle",
            {field_name: "Must be a non-empty list" if require_source else "Must be a list"},
        )
    for row in rows:
        if not isinstance(row, dict):
            raise AppError(
                ErrorCode.INPUT_INVALID,
                f"Invalid row object in {field_name}",
                {field_name: "Each row must be an object"},
            )
        code = row.get("python_source")
        if code is not None:
            if not isinstance(code, str) or (require_source and not code.strip()):
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    f"Invalid python_source in {field_name}",
                    {field_name: "python_source must be a non-empty string"},
                )
            if code.strip():
                encoded = code.encode("utf-8")
                if len(encoded) > PYTHON_SOURCE_MAX_BYTES:
                    raise AppError(
                        ErrorCode.INPUT_INVALID,
                        f"Embedded python_source exceeds {PYTHON_SOURCE_MAX_BYTES} bytes",
                        {field_name: "python_source exceeds size limit"},
                    )
                try:
                    inspect_python(code)
                except SourcePolicyError as exc:
                    raise AppError(
                        ErrorCode.INPUT_INVALID,
                        f"Embedded python_source failed policy validation: {exc}",
                        {field_name: str(exc)},
                    ) from exc
        if require_source:
            try:
                target_key_from_row(row)
            except ValueError as exc:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    f"CSV_ONLY frozen row failed target verification: {exc}",
                    {field_name: str(exc)},
                ) from exc


class BackupRestoreOutput(BaseModel):
    project_id: uuid.UUID
    name: str
    restored_sources: int
    restored_datasets: int
    restored_prompts: int
    restored_experiments: int
    restored_snapshots: int

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)


def export_project_backup(
    db: Session,
    owner_id: uuid.UUID,
    project_id: uuid.UUID,
    artifact_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Export deterministic secret-free project JSON bundle (strictly omitting credentials)."""
    project = ProjectRepository(db).get(owner_id, project_id)
    if project is None:
        raise AppError(ErrorCode.NOT_FOUND, "Project not found")

    effective_artifact_dir = (
        str(artifact_dir) if artifact_dir is not None else get_settings().artifact_dir
    )

    history_rows = list(
        db.scalars(
            select(ProjectHistory)
            .where(ProjectHistory.project_id == project_id)
            .order_by(ProjectHistory.revision.asc())
        )
    )
    project_history_out = [
        {
            "revision": h.revision,
            "name": redact_secrets(h.name),
            "description": redact_secrets(h.description) if h.description is not None else None,
            "changed_at": h.changed_at.isoformat() + "Z",
        }
        for h in history_rows
    ]

    # Sources + SourceVersions
    sources_out: list[dict[str, Any]] = []
    for src in db.scalars(
        select(Source)
        .where(Source.project_id == project_id)
        .order_by(Source.created_at.asc(), Source.id.asc())
    ):
        versions = list(
            db.scalars(
                select(SourceVersion)
                .where(SourceVersion.source_id == src.id)
                .order_by(SourceVersion.revision.asc())
            )
        )
        ver_list: list[dict[str, Any]] = []
        for sv in versions:
            clean_code = redact_secrets(sv.code)
            code_bytes = clean_code.encode("utf-8")
            ver_list.append(
                {
                    "id": str(sv.id),
                    "revision": sv.revision,
                    "origin": sv.origin or SourceOrigin.UNKNOWN.value,
                    "sha256": hashlib.sha256(code_bytes).hexdigest(),
                    "byte_size": len(code_bytes),
                    "code": clean_code,
                    "created_at": sv.created_at.isoformat() + "Z",
                }
            )
        sources_out.append(
            {
                "id": str(src.id),
                "current_revision": src.current_revision,
                "created_at": src.created_at.isoformat() + "Z",
                "updated_at": src.updated_at.isoformat() + "Z",
                "versions": ver_list,
            }
        )

    # Datasets + DatasetVersions
    datasets_out: list[dict[str, Any]] = []
    exported_ds_sha_by_rev: dict[tuple[uuid.UUID, int], str] = {}
    for ds in db.scalars(
        select(Dataset)
        .where(Dataset.project_id == project_id)
        .order_by(Dataset.created_at.asc(), Dataset.id.asc())
    ):
        d_versions = list(
            db.scalars(
                select(DatasetVersion)
                .where(DatasetVersion.dataset_id == ds.id)
                .order_by(DatasetVersion.revision.asc())
            )
        )
        dver_list: list[dict[str, Any]] = []
        for dv in d_versions:
            clean_inputs_raw = _scrub_value(dv.input_rows)
            clean_inputs, _ = _refresh_row_python_digests(clean_inputs_raw)
            clean_rows_raw = _scrub_value(dv.rows)
            clean_rows, _ = _refresh_row_python_digests(clean_rows_raw)
            ds_sha = compute_dataset_sha256(
                clean_inputs or [],
                dv.selected_rows,
                dv.reference_source_id,
                dv.reference_revision,
                original_sha256=ds.original_sha256, mapping=_scrub_value(dv.mapping),
            )
            exported_ds_sha_by_rev[(ds.id, dv.revision)] = ds_sha
            dver_list.append(
                {
                    "id": str(dv.id),
                    "revision": dv.revision,
                    "sha256": ds_sha,
                    "mapping": _scrub_value(dv.mapping) if dv.mapping is not None else None,
                    "delimiter": dv.delimiter,
                    "schema_version": (
                        redact_secrets(dv.schema_version) if dv.schema_version is not None else None
                    ),
                    "input_rows": clean_inputs or [],
                    "rows": clean_rows or [],
                    "selected_rows": list(dv.selected_rows),
                    "reference_source_id": _uuid_or_none(dv.reference_source_id),
                    "reference_revision": dv.reference_revision,
                    "created_at": dv.created_at.isoformat() + "Z",
                }
            )
        datasets_out.append(
            {
                "id": str(ds.id),
                "original_sha256": ds.original_sha256,
                "original_csv": _safe_csv(ds.original_csv),
                "current_revision": ds.current_revision,
                "created_at": ds.created_at.isoformat() + "Z",
                "updated_at": ds.updated_at.isoformat() + "Z",
                "versions": dver_list,
            }
        )

    # Prompts + PromptVersions
    prompts_out: list[dict[str, Any]] = []
    for tpl in db.scalars(
        select(PromptTemplate)
        .where(PromptTemplate.project_id == project_id)
        .order_by(PromptTemplate.strategy.asc())
    ):
        p_versions = list(
            db.scalars(
                select(PromptVersion)
                .where(PromptVersion.template_id == tpl.id)
                .order_by(PromptVersion.version.asc())
            )
        )
        pver_list: list[dict[str, Any]] = []
        for pv in p_versions:
            clean_sys = redact_secrets(pv.system_template) if pv.system_template is not None else None
            clean_usr = redact_secrets(pv.user_template)
            pver_list.append(
                {
                    "id": str(pv.id),
                    "strategy": pv.strategy,
                    "version": pv.version,
                    "status": pv.status,
                    "origin": pv.origin or PromptOrigin.USER_CUSTOM.value,
                    "output_schema": (
                        _scrub_value(pv.output_schema) if pv.output_schema is not None else None
                    ),
                    "schema_version": (
                        redact_secrets(pv.schema_version) if pv.schema_version is not None else None
                    ),
                    "system_template": clean_sys,
                    "user_template": clean_usr,
                    "required_variables": list(pv.required_variables),
                    "sha256": compute_template_sha256(pv.strategy, clean_sys, clean_usr),
                    "notes": redact_secrets(pv.notes) if pv.notes is not None else None,
                    "approved_at": pv.approved_at.isoformat() + "Z" if pv.approved_at else None,
                    "created_at": pv.created_at.isoformat() + "Z",
                }
            )
        prompts_out.append(
            {
                "id": str(tpl.id),
                "strategy": tpl.strategy,
                "title": redact_secrets(tpl.title),
                "current_version": tpl.current_version,
                "approved_version": tpl.approved_version,
                "created_at": tpl.created_at.isoformat() + "Z",
                "updated_at": tpl.updated_at.isoformat() + "Z",
                "versions": pver_list,
            }
        )

    # Experiments
    experiments_out: list[dict[str, Any]] = []
    for exp in db.scalars(
        select(Experiment)
        .where(Experiment.project_id == project_id)
        .order_by(Experiment.created_at.asc(), Experiment.id.asc())
    ):
        clean_draft = _scrub_value(exp.draft_config)
        if isinstance(clean_draft, dict):
            clean_draft = {k: v for k, v in clean_draft.items() if k != "input_mode"}
        experiments_out.append(
            {
                "id": str(exp.id),
                "name": redact_secrets(exp.name),
                "description": (
                    redact_secrets(exp.description) if exp.description is not None else None
                ),
                "input_mode": _derive_draft_input_mode(clean_draft),
                "draft_config": clean_draft,
                "latest_snapshot_number": exp.latest_snapshot_number,
                "created_at": exp.created_at.isoformat() + "Z",
                "updated_at": exp.updated_at.isoformat() + "Z",
            }
        )

    # Frozen Snapshots + Planned Snapshot Runs
    snapshots_out: list[dict[str, Any]] = []
    for snap in db.scalars(
        select(ExperimentSnapshot)
        .where(ExperimentSnapshot.project_id == project_id)
        .order_by(
            ExperimentSnapshot.created_at.asc(),
            ExperimentSnapshot.snapshot_number.asc(),
            ExperimentSnapshot.id.asc(),
        )
    ):
        s_runs = list(
            db.scalars(
                select(ExperimentSnapshotRun)
                .where(ExperimentSnapshotRun.snapshot_id == snap.id)
                .order_by(ExperimentSnapshotRun.ordinal.asc())
            )
        )
        snap_mode = derive_experiment_input_mode(snap.source_id, snap.dataset_id).value
        if snap.source_id is not None and snap.frozen_code is not None:
            redacted_snap_code = redact_secrets(snap.frozen_code)
            snap_clean_code: str | None = redacted_snap_code
            clean_src_sha: str | None = hashlib.sha256(
                redacted_snap_code.encode("utf-8")
            ).hexdigest()
            clean_src_rev: int | None = snap.source_revision
        else:
            snap_clean_code = None
            clean_src_sha = None
            clean_src_rev = None

        clean_fns = _scrub_value(snap.frozen_functions)
        clean_rows, row_digest_map = _refresh_row_python_digests(_scrub_value(snap.frozen_rows))
        clean_models = _scrub_frozen_models(snap.frozen_models)
        clean_params = _scrub_value(snap.frozen_parameters)
        clean_prompts = _scrub_value(snap.frozen_prompts)
        clean_ds_sha = (
            exported_ds_sha_by_rev.get((snap.dataset_id, snap.dataset_revision), snap.dataset_sha256)
            if snap.dataset_id is not None and snap.dataset_revision is not None
            else snap.dataset_sha256
        )

        transient_runs: list[ExperimentSnapshotRun] = []
        run_items: list[dict[str, Any]] = []
        for r in s_runs:
            raw_target_sha = (r.target_source_sha256 or snap.source_sha256 or "").lower()
            if (
                snap.source_id is not None
                and snap.source_sha256 is not None
                and raw_target_sha == snap.source_sha256.lower()
                and clean_src_sha is not None
            ):
                effective_target_sha = clean_src_sha
            else:
                effective_target_sha = row_digest_map.get(
                    (raw_target_sha, r.function_name), raw_target_sha
                )
            transient_run = ExperimentSnapshotRun(
                id=r.id,
                snapshot_id=snap.id,
                ordinal=r.ordinal,
                target_source_sha256=effective_target_sha,
                function_name=r.function_name,
                function_line=r.function_line,
                provider=r.provider,
                model=r.model,
                strategy=r.strategy,
                prompt_version=r.prompt_version,
                prompt_sha256=r.prompt_sha256,
                rendered_prompt_sha256=r.rendered_prompt_sha256,
                repeat_index=r.repeat_index,
                run_hash=r.run_hash,
            )
            transient_runs.append(transient_run)
            run_items.append(
                {
                    "id": str(r.id),
                    "ordinal": r.ordinal,
                    "target_source_sha256": effective_target_sha,
                    "function_name": r.function_name,
                    "function_line": r.function_line,
                    "provider": r.provider,
                    "model": r.model,
                    "strategy": r.strategy,
                    "prompt_version": r.prompt_version,
                    "prompt_sha256": r.prompt_sha256,
                    "rendered_prompt_sha256": r.rendered_prompt_sha256,
                    "repeat_index": r.repeat_index,
                    "run_hash": r.run_hash,
                }
            )

        transient_snap = ExperimentSnapshot(
            id=snap.id,
            experiment_id=snap.experiment_id,
            project_id=snap.project_id,
            snapshot_number=snap.snapshot_number,
            source_id=snap.source_id,
            source_revision=clean_src_rev,
            source_sha256=clean_src_sha,
            frozen_code=snap_clean_code,
            frozen_functions=clean_fns,
            dataset_id=snap.dataset_id,
            dataset_revision=snap.dataset_revision,
            dataset_sha256=clean_ds_sha,
            frozen_rows=clean_rows,
            frozen_selected_rows=snap.frozen_selected_rows,
            frozen_models=clean_models,
            frozen_parameters=clean_params,
            frozen_prompts=clean_prompts,
            repeats=snap.repeats,
            run_count=snap.run_count,
            snapshot_sha256=snap.snapshot_sha256,
            created_at=snap.created_at,
        )
        snap_sha = compute_snapshot_hash(
            transient_snap, transient_runs, version=SNAPSHOT_HASH_VERSION
        )
        # A re-export after restore has a new relational ID but the original prompt inputs.
        dataset_id = _uuid_or_none(snap.dataset_id)
        frozen_id = clean_rows[0].get("dataset_id", dataset_id) if clean_rows else dataset_id
        snapshots_out.append(
            {
                "id": str(snap.id),
                "experiment_id": str(snap.experiment_id),
                "snapshot_number": snap.snapshot_number,
                "input_mode": snap_mode,
                "source_id": _uuid_or_none(snap.source_id),
                "source_revision": clean_src_rev,
                "source_sha256": clean_src_sha,
                "frozen_code": snap_clean_code,
                "frozen_functions": clean_fns,
                "dataset_id": dataset_id,
                **({"frozen_dataset_id": frozen_id} if frozen_id != dataset_id else {}),
                "dataset_revision": snap.dataset_revision,
                "dataset_sha256": clean_ds_sha,
                "frozen_rows": clean_rows,
                "frozen_selected_rows": snap.frozen_selected_rows,
                "frozen_models": clean_models,
                "frozen_parameters": clean_params,
                "frozen_prompts": clean_prompts,
                "repeats": snap.repeats,
                "run_count": snap.run_count,
                "snapshot_sha256": snap_sha,
                "created_at": snap.created_at.isoformat() + "Z",
                "runs": run_items,
            }
        )

    # GenerationJobs + GenerationRuns + GenerationAttempts
    generation_jobs_out: list[dict[str, Any]] = []
    for job in db.scalars(
        select(GenerationJob)
        .where(GenerationJob.project_id == project_id)
        .order_by(GenerationJob.created_at.asc(), GenerationJob.id.asc())
    ):
        g_runs = list(
            db.scalars(
                select(GenerationRun)
                .where(GenerationRun.job_id == job.id)
                .order_by(GenerationRun.ordinal.asc())
            )
        )
        grun_list: list[dict[str, Any]] = []
        for gr in g_runs:
            attempts = list(
                db.scalars(
                    select(GenerationAttempt)
                    .where(GenerationAttempt.run_id == gr.id)
                    .order_by(GenerationAttempt.attempt_no.asc())
                )
            )
            att_list: list[dict[str, Any]] = [
                {
                    "id": str(att.id),
                    "attempt_no": att.attempt_no,
                    "dispatch_state": att.dispatch_state,
                    "created_at": att.created_at.isoformat() + "Z",
                    "dispatched_at": (
                        att.dispatched_at.isoformat() + "Z" if att.dispatched_at else None
                    ),
                    "response_received_at": (
                        att.response_received_at.isoformat() + "Z"
                        if att.response_received_at
                        else None
                    ),
                    "finished_at": att.finished_at.isoformat() + "Z" if att.finished_at else None,
                    "rendered_prompt_redacted": _scrub_value(att.rendered_prompt_redacted),
                    "rendered_prompt_sha256": att.rendered_prompt_sha256,
                    "validation": _scrub_value(att.validation),
                    "error_info": _scrub_value(att.error_info),
                    "response_metadata": _scrub_value(att.response_metadata),
                    "artifact_sha256": att.artifact_sha256,
                }
                for att in attempts
            ]
            clean_gen_code = (
                redact_secrets(gr.generated_code) if gr.generated_code is not None else None
            )
            clean_parsed = redact_secrets(gr.parsed_code) if gr.parsed_code is not None else None
            clean_art_sha = (
                hashlib.sha256(clean_parsed.encode("utf-8")).hexdigest()
                if clean_parsed is not None and gr.artifact_sha256 is not None
                else gr.artifact_sha256
            )
            grun_list.append(
                {
                    "id": str(gr.id),
                    "snapshot_id": str(gr.snapshot_id),
                    "snapshot_run_id": str(gr.snapshot_run_id),
                    "ordinal": gr.ordinal,
                    "function_name": gr.function_name,
                    "provider": gr.provider,
                    "model": gr.model,
                    "strategy": gr.strategy,
                    "repeat_index": gr.repeat_index,
                    "status": gr.status,
                    "attempt_count": gr.attempt_count,
                    "generated_code": clean_gen_code,
                    "response_metadata": _scrub_value(gr.response_metadata),
                    "parsed_code": clean_parsed,
                    "validation": _scrub_value(gr.validation),
                    "artifact_relpath": (
                        redact_secrets(gr.artifact_relpath)
                        if gr.artifact_relpath is not None
                        else None
                    ),
                    "artifact_sha256": clean_art_sha,
                    "prompt_tokens": gr.prompt_tokens,
                    "completion_tokens": gr.completion_tokens,
                    "latency_ms": gr.latency_ms,
                    "error_info": _scrub_value(gr.error_info),
                    "started_at": gr.started_at.isoformat() + "Z" if gr.started_at else None,
                    "finished_at": gr.finished_at.isoformat() + "Z" if gr.finished_at else None,
                    "created_at": gr.created_at.isoformat() + "Z",
                    "updated_at": gr.updated_at.isoformat() + "Z",
                    "attempts": att_list,
                }
            )
        generation_jobs_out.append(
            {
                "id": str(job.id),
                "snapshot_id": str(job.snapshot_id),
                "request_id": redact_secrets(job.request_id),
                "status": job.status,
                "cancel_reason": (
                    redact_secrets(job.cancel_reason) if job.cancel_reason is not None else None
                ),
                "cancelled_at": job.cancelled_at.isoformat() + "Z" if job.cancelled_at else None,
                "error_summary": _scrub_value(job.error_summary),
                "created_at": job.created_at.isoformat() + "Z",
                "updated_at": job.updated_at.isoformat() + "Z",
                "runs": grun_list,
            }
        )

    # Executions
    executions_out: list[dict[str, Any]] = []
    for ex in db.scalars(
        select(Execution)
        .where(Execution.project_id == project_id)
        .order_by(Execution.created_at.asc(), Execution.id.asc())
    ):
        executions_out.append(
            {
                "id": str(ex.id),
                "generation_run_id": _uuid_or_none(ex.generation_run_id),
                "suite_name": redact_secrets(ex.suite_name),
                "source_id": _uuid_or_none(ex.source_id),
                "source_revision": ex.source_revision,
                "source_sha256": ex.source_sha256,
                "dataset_id": _uuid_or_none(ex.dataset_id),
                "dataset_revision": ex.dataset_revision,
                "dataset_sha256": (
                    exported_ds_sha_by_rev[(ex.dataset_id, ex.dataset_revision)]
                    if ex.dataset_id is not None and ex.dataset_revision is not None
                    and (ex.dataset_id, ex.dataset_revision) in exported_ds_sha_by_rev
                    else ex.dataset_sha256
                ),
                "artifact_sha256": ex.artifact_sha256,
                "status": ex.status,
                "total_cases": ex.total_cases,
                "passed_cases": ex.passed_cases,
                "failed_cases": ex.failed_cases,
                "error_cases": ex.error_cases,
                "skipped_cases": ex.skipped_cases,
                "timeout_cases": ex.timeout_cases,
                "cases": _scrub_value(ex.cases),
                "logs": _scrub_value(ex.logs),
                "measurement_evidence": _scrub_value(ex.measurement_evidence),
                "oracle": _scrub_value(ex.oracle),
                "sandbox_policy": _scrub_value(ex.sandbox_policy),
                "error_info": _scrub_value(ex.error_info),
                "cancel_reason": (
                    redact_secrets(ex.cancel_reason) if ex.cancel_reason is not None else None
                ),
                "cancelled_at": ex.cancelled_at.isoformat() + "Z" if ex.cancelled_at else None,
                "started_at": ex.started_at.isoformat() + "Z" if ex.started_at else None,
                "completed_at": ex.completed_at.isoformat() + "Z" if ex.completed_at else None,
                "duration_ms": ex.duration_ms,
                "created_at": ex.created_at.isoformat() + "Z",
                "updated_at": ex.updated_at.isoformat() + "Z",
            }
        )

    # MetricRecords
    metric_records_out: list[dict[str, Any]] = []
    for mr in db.scalars(
        select(MetricRecord)
        .where(MetricRecord.project_id == project_id)
        .order_by(MetricRecord.evaluated_at.asc(), MetricRecord.id.asc())
    ):
        clean_details = _scrub_value(mr.details)
        unit_val = clean_details.get("unit") if isinstance(clean_details, dict) else None
        metric_records_out.append(
            {
                "id": str(mr.id),
                "snapshot_id": _uuid_or_none(mr.snapshot_id),
                "run_id": _uuid_or_none(mr.run_id),
                "legacy_run_id": _uuid_or_none(mr.legacy_run_id),
                "execution_id": _uuid_or_none(mr.execution_id),
                "evaluation_key": mr.evaluation_key,
                "metric_name": mr.metric_name,
                "state": mr.state,
                "numeric_value": mr.numeric_value,
                "unit": unit_val,
                "numerator": mr.numerator,
                "denominator": mr.denominator,
                "reason": redact_secrets(mr.reason) if mr.reason is not None else None,
                "source_sha256": mr.source_sha256,
                "details": clean_details,
                "provenance": _scrub_value(mr.provenance),
                "evaluated_at": mr.evaluated_at.isoformat() + "Z",
            }
        )

    # AssertionReviews
    assertion_reviews_out: list[dict[str, Any]] = []
    for ar in db.scalars(
        select(AssertionReview)
        .where(AssertionReview.project_id == project_id)
        .order_by(AssertionReview.created_at.asc(), AssertionReview.id.asc())
    ):
        assertion_reviews_out.append(
            {
                "id": str(ar.id),
                "run_id": _uuid_or_none(ar.run_id),
                "legacy_run_id": _uuid_or_none(ar.legacy_run_id),
                "assertion_id": redact_secrets(ar.assertion_id),
                "rubric_label": ar.rubric_label,
                "notes": redact_secrets(ar.notes) if ar.notes is not None else None,
                "created_at": ar.created_at.isoformat() + "Z",
                "updated_at": ar.updated_at.isoformat() + "Z",
            }
        )

    # Artifact checksums manifest (safe path verified)
    artifact_checksums: list[dict[str, Any]] = []
    for run_id_str, relpath, expected_sha in _collect_project_artifact_refs(db, project_id):
        on_disk_sha: str | None = None
        exists = False
        try:
            resolved = resolve_safe_artifact_path(effective_artifact_dir, relpath)
            if resolved.exists() and resolved.is_file():
                exists = True
                on_disk_sha = hashlib.sha256(resolved.read_bytes()).hexdigest()
        except AppError:
            exists = False
        artifact_checksums.append(
            {
                "run_id": run_id_str,
                "artifact_relpath": redact_secrets(relpath),
                "expected_sha256": expected_sha,
                "on_disk_sha256": on_disk_sha,
                "exists": exists,
            }
        )

    bundle_without_sha: dict[str, Any] = {
        "schema_version": BACKUP_SCHEMA_VERSION,
        "exported_at": utcnow().isoformat() + "Z",
        "project": {
            "id": str(project.id),
            "name": redact_secrets(project.name),
            "description": (
                redact_secrets(project.description) if project.description is not None else None
            ),
            "current_revision": project.current_revision,
            "created_at": project.created_at.isoformat() + "Z",
            "updated_at": project.updated_at.isoformat() + "Z",
        },
        "project_history": project_history_out,
        "sources": sources_out,
        "datasets": datasets_out,
        "prompts": prompts_out,
        "experiments": experiments_out,
        "snapshots": snapshots_out,
        "generation_jobs": generation_jobs_out,
        "executions": executions_out,
        "metric_records": metric_records_out,
        "assertion_reviews": assertion_reviews_out,
        "artifact_checksums": artifact_checksums,
    }
    bundle_sha = _canonical_sha256(bundle_without_sha)
    bundle = {**bundle_without_sha, "bundle_sha256": bundle_sha}

    AuditService(db).record(AuditAction.SYSTEM_BACKUP_EXPORTED, owner_id)
    db.commit()
    return bundle


def _verify_bundle_integrity(bundle: dict[str, Any]) -> None:
    if not isinstance(bundle, dict):
        raise AppError(ErrorCode.INPUT_INVALID, "Backup bundle must be a JSON object")

    missing = REQUIRED_BUNDLE_KEYS - set(bundle.keys())
    if missing:
        raise AppError(
            ErrorCode.INPUT_INVALID,
            "Backup bundle is missing required sections",
            {k: "Required" for k in sorted(missing)},
        )

    if bundle.get("schema_version") != BACKUP_SCHEMA_VERSION:
        raise AppError(
            ErrorCode.INPUT_INVALID,
            f"Unsupported backup schema_version: {bundle.get('schema_version')!r}",
            {"schema_version": f"Expected {BACKUP_SCHEMA_VERSION}"},
        )

    forbidden_present = FORBIDDEN_BUNDLE_KEYS & set(bundle.keys())
    if forbidden_present:
        first_forbidden = sorted(forbidden_present)[0]
        raise AppError(
            ErrorCode.INPUT_INVALID,
            f"Backup bundles must never embed {first_forbidden}",
            {first_forbidden: "Forbidden in backup bundle"},
        )

    payload_without_sha = {k: v for k, v in bundle.items() if k != "bundle_sha256"}
    expected_bundle_sha = _canonical_sha256(payload_without_sha)
    provided_bundle_sha = str(bundle.get("bundle_sha256") or "")
    if not hmac.compare_digest(expected_bundle_sha, provided_bundle_sha):
        raise AppError(
            ErrorCode.INPUT_INVALID,
            "Backup bundle SHA-256 mismatch (tampered payload)",
            {"bundle_sha256": "Checksum mismatch"},
        )

    known_source_revisions: set[tuple[str, int]] = set()
    # Verify every SourceVersion SHA-256, byte_size, origin, and static AST policy
    for src in bundle.get("sources", []):
        src_uuid = _parse_required_uuid(src.get("id"), field_name="sources.id")
        for ver in src.get("versions", []):
            rev = int(ver.get("revision", 0))
            if rev <= 0:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "Invalid SourceVersion revision in backup bundle",
                    {"sources": "revision must be > 0"},
                )
            origin = str(ver.get("origin") or SourceOrigin.UNKNOWN.value)
            if origin not in _VALID_SOURCE_ORIGINS:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    f"Invalid SourceVersion origin: {origin!r}",
                    {"sources": "origin must be PASTE, FILE, or UNKNOWN"},
                )
            code = ver.get("code")
            if not isinstance(code, str):
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "Invalid source code in backup bundle",
                    {"sources": "code must be string"},
                )
            encoded = code.encode("utf-8")
            if not (1 <= len(encoded) <= PYTHON_SOURCE_MAX_BYTES):
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "SourceVersion byte_size is out of SRS bounds",
                    {"sources": f"byte_size must be 1..{PYTHON_SOURCE_MAX_BYTES}"},
                )
            actual_sha = hashlib.sha256(encoded).hexdigest()
            if not hmac.compare_digest(actual_sha, str(ver.get("sha256", ""))) or int(
                ver.get("byte_size", -1)
            ) != len(encoded):
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "SourceVersion SHA-256 verification failed",
                    {"sources": f"Tampered source version {ver.get('id')}"},
                )
            try:
                inspect_python(code)
            except SourcePolicyError as exc:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    f"SourceVersion failed policy validation: {exc}",
                    {"sources": str(exc)},
                ) from exc
            known_source_revisions.add((str(src_uuid), rev))

    # Verify every Dataset & DatasetVersion SHA-256 + constraints
    for ds in bundle.get("datasets", []):
        _parse_required_uuid(ds.get("id"), field_name="datasets.id")
        orig_sha = ds.get("original_sha256")
        if orig_sha is not None and not _is_sha256(orig_sha):
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "Invalid Dataset original_sha256 in backup bundle",
                {"datasets": "original_sha256 must be 64-char hex or null"},
            )
        raw_csv = ds.get("original_csv")
        if raw_csv is not None:
            if not isinstance(raw_csv, str):
                raise AppError(ErrorCode.INPUT_INVALID, "Invalid original CSV")
            raw_bytes = raw_csv.encode()
            if (not 0 < len(raw_bytes) <= CSV_MAX_REQUEST_BYTES
                    or hashlib.sha256(raw_bytes).hexdigest() != orig_sha
                    or _safe_csv(raw_bytes) is None):
                raise AppError(ErrorCode.INPUT_INVALID, "Invalid CSV digest, size or content")
        for ver in ds.get("versions", []):
            ref_src_uuid = _parse_optional_uuid(
                ver.get("reference_source_id"),
                field_name="datasets.versions.reference_source_id",
            )
            ref_rev = ver.get("reference_revision")
            if (ref_src_uuid is None) != (ref_rev is None):
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "DatasetVersion reference_source_id and reference_revision must both be set or both null",
                    {"datasets": "Mismatched reference source fields"},
                )
            if ref_src_uuid is not None and (str(ref_src_uuid), int(ref_rev)) not in known_source_revisions:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "DatasetVersion references unknown source revision in backup bundle",
                    {"datasets": f"{ref_src_uuid}@{ref_rev}"},
                )
            delimiter = ver.get("delimiter")
            if delimiter is not None and (not isinstance(delimiter, str) or len(delimiter) != 1):
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "Invalid DatasetVersion delimiter in backup bundle",
                    {"datasets": "delimiter must be a 1-character string or null"},
                )
            mapping = ver.get("mapping")
            if mapping is not None and not isinstance(mapping, dict):
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "Invalid DatasetVersion mapping in backup bundle",
                    {"datasets": "mapping must be an object or null"},
                )
            ds_schema_ver = ver.get("schema_version")
            if ds_schema_ver is not None and (
                not isinstance(ds_schema_ver, str) or len(ds_schema_ver) > 64
            ):
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "Invalid DatasetVersion schema_version in backup bundle",
                    {"datasets": "schema_version must be <= 64 chars or null"},
                )
            input_rows = ver.get("input_rows", [])
            rows = ver.get("rows", [])
            if not isinstance(rows, list) or not isinstance(input_rows, list):
                raise AppError(ErrorCode.INPUT_INVALID, "Invalid dataset rows")
            valid = {row["row_number"] for row in rows if row.get("status") == "valid"}
            if not set(ver.get("selected_rows", [])) <= valid:
                raise AppError(ErrorCode.INPUT_INVALID, "Excluded dataset row selected")
            # Excluded inputs are inert diagnostic data and can contain invalid Python.
            for entries in (input_rows, rows):
                _validate_embedded_python_rows(
                    [row for row in entries if row["row_number"] in valid],
                    field_name="datasets.versions.rows",
                )
            actual_ds_sha = compute_dataset_sha256(
                input_rows,
                ver.get("selected_rows", []),
                ref_src_uuid,
                ref_rev,
                original_sha256=orig_sha if "original_csv" in ds else None, mapping=mapping,
            )
            if not hmac.compare_digest(actual_ds_sha, str(ver.get("sha256", ""))):
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "DatasetVersion SHA-256 verification failed",
                    {"datasets": f"Tampered dataset version {ver.get('id')}"},
                )

    # Verify every PromptVersion SHA-256, safe placeholders, and Wave 0 schema protocol
    for tpl in bundle.get("prompts", []):
        _parse_required_uuid(tpl.get("id"), field_name="prompts.id")
        approved_count = 0
        for ver in tpl.get("versions", []):
            strategy = str(ver.get("strategy", ""))
            if strategy not in _VALID_STRATEGIES:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    f"Invalid PromptVersion strategy: {strategy!r}",
                    {"prompts": "strategy must be L1..L5"},
                )
            status = str(ver.get("status", ""))
            if status not in _VALID_PROMPT_STATUSES:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    f"Invalid PromptVersion status: {status!r}",
                    {"prompts": "status must be UNAPPROVED, APPROVED, or DEPRECATED"},
                )
            has_explicit_origin = "origin" in ver and ver.get("origin") is not None
            origin = str(ver.get("origin") or PromptOrigin.USER_CUSTOM.value)
            if origin not in _VALID_PROMPT_ORIGINS:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    f"Invalid PromptVersion origin: {origin!r}",
                    {"prompts": "origin must be USER_CUSTOM or LEGACY_UNKNOWN"},
                )
            out_schema = ver.get("output_schema")
            if out_schema is not None:
                try:
                    validate_output_schema(out_schema)
                except ValueError as exc:
                    raise AppError(
                        ErrorCode.INPUT_INVALID,
                        f"Invalid PromptVersion output_schema: {exc}",
                        {"prompts": str(exc)},
                    ) from exc
            schema_ver = ver.get("schema_version")
            if schema_ver is not None:
                try:
                    validate_schema_version(schema_ver)
                except ValueError as exc:
                    raise AppError(
                        ErrorCode.INPUT_INVALID,
                        f"Invalid PromptVersion schema_version: {exc}",
                        {"prompts": str(exc)},
                    ) from exc
            if status == PromptStatus.APPROVED.value:
                approved_count += 1
                if approved_count > 1:
                    raise AppError(
                        ErrorCode.INPUT_INVALID,
                        "Multiple APPROVED PromptVersions for one template in backup bundle",
                        {"prompts": strategy},
                    )
                if has_explicit_origin and (
                    origin != PromptOrigin.USER_CUSTOM.value
                    or out_schema is None
                    or schema_ver is None
                ):
                    raise AppError(
                        ErrorCode.INPUT_INVALID,
                        "APPROVED PromptVersion requires USER_CUSTOM origin, output_schema, and schema_version",
                        {"prompts": f"Invalid approved protocol on version {ver.get('id')}"},
                    )
            sys_tpl = ver.get("system_template")
            usr_tpl = ver.get("user_template")
            if not isinstance(usr_tpl, str):
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "Invalid user_template in backup bundle",
                    {"prompts": "user_template must be string"},
                )
            extract_template_variables(sys_tpl, usr_tpl)
            actual_pv_sha = compute_template_sha256(strategy, sys_tpl, usr_tpl)
            if not hmac.compare_digest(actual_pv_sha, str(ver.get("sha256", ""))):
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "PromptVersion SHA-256 verification failed",
                    {"prompts": f"Tampered prompt version {ver.get('id')}"},
                )

    # Verify Experiments
    known_experiment_ids: set[str] = set()
    for exp in bundle.get("experiments", []):
        exp_uuid = _parse_required_uuid(exp.get("id"), field_name="experiments.id")
        known_experiment_ids.add(str(exp_uuid))
        draft_cfg = exp.get("draft_config")
        if not isinstance(draft_cfg, dict):
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "Invalid Experiment draft_config in backup bundle",
                {"experiments": "draft_config must be an object"},
            )
        if draft_cfg:
            cfg_src = _parse_optional_uuid(
                draft_cfg.get("source_id"), field_name="experiments.draft_config.source_id"
            )
            cfg_ds = _parse_optional_uuid(
                draft_cfg.get("dataset_id"), field_name="experiments.draft_config.dataset_id"
            )
            if (cfg_src is None) != (draft_cfg.get("source_revision") is None):
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "Experiment draft_config source_id and source_revision must be paired",
                    {"experiments": str(exp_uuid)},
                )
            if cfg_src is not None or cfg_ds is not None:
                derived_mode = derive_experiment_input_mode(cfg_src, cfg_ds).value
                provided_mode = exp.get("input_mode")
                if provided_mode is not None and provided_mode != derived_mode:
                    raise AppError(
                        ErrorCode.INPUT_INVALID,
                        "Experiment input_mode does not match draft_config",
                        {"experiments": f"Expected {derived_mode}, got {provided_mode!r}"},
                    )

    # Verify every ExperimentSnapshot SHA-256 (v2 & legacy v1, including CSV_ONLY)
    fallback_dt = utcnow()
    known_snapshot_ids: set[str] = set()
    known_snapshot_run_ids: set[str] = set()
    for snap in bundle.get("snapshots", []):
        snap_uuid = _parse_required_uuid(snap.get("id"), field_name="snapshots.id")
        exp_uuid = _parse_required_uuid(
            snap.get("experiment_id"), field_name="snapshots.experiment_id"
        )
        if str(exp_uuid) not in known_experiment_ids:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "Snapshot references unknown experiment_id in backup bundle",
                {"snapshots": str(exp_uuid)},
            )
        snap_src_uuid = _parse_optional_uuid(
            snap.get("source_id"), field_name="snapshots.source_id"
        )
        ds_uuid = _parse_optional_uuid(snap.get("dataset_id"), field_name="snapshots.dataset_id")
        if snap_src_uuid is None and ds_uuid is None:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "ExperimentSnapshot requires source_id or dataset_id",
                {"snapshots": str(snap_uuid)},
            )
        derived_snap_mode = derive_experiment_input_mode(snap_src_uuid, ds_uuid).value
        if snap.get("input_mode") is not None and snap.get("input_mode") != derived_snap_mode:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "ExperimentSnapshot input_mode mismatch",
                {"snapshots": f"Expected {derived_snap_mode}, got {snap.get('input_mode')!r}"},
            )

        src_rev = snap.get("source_revision")
        src_sha = snap.get("source_sha256")
        frozen_code = snap.get("frozen_code")
        if snap_src_uuid is None:
            if src_rev is not None or src_sha is not None or frozen_code is not None:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "CSV_ONLY ExperimentSnapshot must have null source_revision, source_sha256, and frozen_code",
                    {"snapshots": str(snap_uuid)},
                )
        else:
            if (
                src_rev is None
                or int(src_rev) <= 0
                or not _is_sha256(src_sha)
                or not isinstance(frozen_code, str)
            ):
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "Source-backed ExperimentSnapshot is missing valid source fields",
                    {"snapshots": str(snap_uuid)},
                )
            try:
                inspect_python(frozen_code)
            except SourcePolicyError as exc:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    f"ExperimentSnapshot frozen_code failed policy validation: {exc}",
                    {"snapshots": str(exc)},
                ) from exc
            actual_code_sha = hashlib.sha256(frozen_code.encode("utf-8")).hexdigest()
            if not hmac.compare_digest(actual_code_sha, str(src_sha).lower()):
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "ExperimentSnapshot source_sha256 does not match frozen_code",
                    {"snapshots": str(snap_uuid)},
                )

        ds_rev = snap.get("dataset_revision")
        ds_sha = snap.get("dataset_sha256")
        if ds_uuid is None:
            if ds_rev is not None or ds_sha is not None:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "ExperimentSnapshot without dataset_id must have null dataset_revision and dataset_sha256",
                    {"snapshots": str(snap_uuid)},
                )
        elif ds_rev is None or int(ds_rev) <= 0 or not _is_sha256(ds_sha):
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "Dataset-backed ExperimentSnapshot is missing valid dataset fields",
                {"snapshots": str(snap_uuid)},
            )

        is_csv_only = snap_src_uuid is None
        _validate_embedded_python_rows(
            snap.get("frozen_rows"),
            field_name="snapshots.frozen_rows",
            require_source=is_csv_only,
        )

        runs_raw = snap.get("runs")
        repeats = int(snap.get("repeats") or 0)
        if not isinstance(runs_raw, list) or repeats <= 0 or not (1 <= len(runs_raw) <= 1000):
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "ExperimentSnapshot repeats/runs violate SRS bounds",
                {"snapshots": str(snap_uuid)},
            )
        provided_run_count = snap.get("run_count")
        if provided_run_count is not None and int(provided_run_count) != len(runs_raw):
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "ExperimentSnapshot run_count does not match runs list length",
                {"snapshots": str(snap_uuid)},
            )

        transient_runs: list[ExperimentSnapshotRun] = []
        seen_ordinals: set[int] = set()
        seen_targets: set[tuple[str, str, str, str, str, int]] = set()
        for r_idx, r in enumerate(runs_raw, 1):
            if not isinstance(r, dict):
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "Invalid snapshot run entry in backup bundle",
                    {"snapshots": str(snap_uuid)},
                )
            r_uuid = (
                _parse_required_uuid(r.get("id"), field_name="snapshots.runs.id")
                if r.get("id") is not None
                else uuid.uuid4()
            )
            ordinal = int(r.get("ordinal") or 0)
            repeat_idx = int(r.get("repeat_index") or 0)
            if ordinal <= 0 or repeat_idx <= 0 or ordinal in seen_ordinals:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "Invalid or duplicate snapshot run ordinal/repeat_index",
                    {"snapshots": f"{snap_uuid} run #{r_idx}"},
                )
            seen_ordinals.add(ordinal)
            raw_target_sha = r.get("target_source_sha256")
            if raw_target_sha is None and not is_csv_only:
                raw_target_sha = src_sha
            fn_name = str(r.get("function_name") or "")
            try:
                t_key = frozen_target_key(str(raw_target_sha or ""), fn_name)
            except ValueError as exc:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    f"Invalid snapshot run target key: {exc}",
                    {"snapshots": str(snap_uuid)},
                ) from exc
            target_tuple = (
                t_key.target_source_sha256,
                t_key.function_name,
                str(r.get("provider") or ""),
                str(r.get("model") or ""),
                str(r.get("strategy") or ""),
                repeat_idx,
            )
            if target_tuple in seen_targets:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "Duplicate snapshot run target tuple in backup bundle",
                    {"snapshots": str(snap_uuid)},
                )
            seen_targets.add(target_tuple)
            known_snapshot_run_ids.add(str(r_uuid))
            transient_runs.append(
                ExperimentSnapshotRun(
                    id=r_uuid,
                    snapshot_id=snap_uuid,
                    ordinal=ordinal,
                    target_source_sha256=t_key.target_source_sha256,
                    function_name=t_key.function_name,
                    function_line=int(r.get("function_line") or 0),
                    provider=str(r.get("provider") or ""),
                    model=str(r.get("model") or ""),
                    strategy=str(r.get("strategy") or ""),
                    prompt_version=int(r.get("prompt_version") or 0),
                    prompt_sha256=str(r.get("prompt_sha256") or ""),
                    rendered_prompt_sha256=str(r.get("rendered_prompt_sha256") or ""),
                    repeat_index=repeat_idx,
                    run_hash=str(r.get("run_hash") or ""),
                )
            )

        transient_snap = ExperimentSnapshot(
            id=snap_uuid,
            experiment_id=exp_uuid,
            project_id=uuid.uuid4(),
            snapshot_number=int(snap.get("snapshot_number") or 1),
            source_id=snap_src_uuid,
            source_revision=int(src_rev) if src_rev is not None else None,
            source_sha256=str(src_sha) if src_sha is not None else None,
            frozen_code=frozen_code,
            frozen_functions=snap.get("frozen_functions") or [],
            dataset_id=ds_uuid,
            dataset_revision=int(ds_rev) if ds_rev is not None else None,
            dataset_sha256=str(ds_sha) if ds_sha is not None else None,
            frozen_rows=snap.get("frozen_rows"),
            frozen_selected_rows=snap.get("frozen_selected_rows"),
            frozen_models=snap.get("frozen_models") or [],
            frozen_parameters=snap.get("frozen_parameters") or {},
            frozen_prompts=snap.get("frozen_prompts") or {},
            repeats=repeats,
            run_count=len(transient_runs),
            snapshot_sha256=str(snap.get("snapshot_sha256") or ""),
            created_at=_parse_iso_dt(snap.get("created_at"), fallback=fallback_dt),
        )
        if not verify_snapshot_hash(
            transient_snap, transient_runs, str(snap.get("snapshot_sha256") or "")
        ):
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "ExperimentSnapshot SHA-256 verification failed",
                {"snapshots": f"Tampered snapshot {snap.get('id')}"},
            )
        known_snapshot_ids.add(str(snap_uuid))

    # Verify optional Wave 0 sections: generation_jobs, executions, metric_records, assertion_reviews
    known_generation_run_ids: set[str] = set()
    seen_request_ids: set[str] = set()
    for job in bundle.get("generation_jobs", []):
        _parse_required_uuid(job.get("id"), field_name="generation_jobs.id")
        j_snap_id = _parse_required_uuid(
            job.get("snapshot_id"), field_name="generation_jobs.snapshot_id"
        )
        if str(j_snap_id) not in known_snapshot_ids:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "GenerationJob references unknown snapshot_id",
                {"generation_jobs": str(j_snap_id)},
            )
        req_id = str(job.get("request_id") or "").strip()
        if not req_id or req_id in seen_request_ids:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "Duplicate or empty GenerationJob request_id",
                {"generation_jobs": req_id},
            )
        seen_request_ids.add(req_id)
        seen_run_ordinals: set[int] = set()
        for gr in job.get("runs", []):
            gr_uuid = _parse_required_uuid(gr.get("id"), field_name="generation_jobs.runs.id")
            gr_snap_id = _parse_required_uuid(
                gr.get("snapshot_id"), field_name="generation_jobs.runs.snapshot_id"
            )
            gr_srun_id = _parse_required_uuid(
                gr.get("snapshot_run_id"), field_name="generation_jobs.runs.snapshot_run_id"
            )
            if (
                str(gr_snap_id) not in known_snapshot_ids
                or str(gr_srun_id) not in known_snapshot_run_ids
            ):
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "GenerationRun references unknown snapshot or snapshot_run_id",
                    {"generation_jobs": str(gr_uuid)},
                )
            gr_ord = int(gr.get("ordinal") or 0)
            if gr_ord <= 0 or gr_ord in seen_run_ordinals:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "Invalid or duplicate GenerationRun ordinal",
                    {"generation_jobs": str(gr_uuid)},
                )
            seen_run_ordinals.add(gr_ord)
            if int(gr.get("attempt_count") or 0) < 0:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "GenerationRun attempt_count must be >= 0",
                    {"generation_jobs": str(gr_uuid)},
                )
            seen_attempt_nos: set[int] = set()
            for att in gr.get("attempts", []):
                _parse_required_uuid(
                    att.get("id"), field_name="generation_jobs.runs.attempts.id"
                )
                att_no = int(att.get("attempt_no") or 0)
                if att_no <= 0 or att_no in seen_attempt_nos:
                    raise AppError(
                        ErrorCode.INPUT_INVALID,
                        "Invalid or duplicate GenerationAttempt attempt_no",
                        {"generation_jobs": str(gr_uuid)},
                    )
                seen_attempt_nos.add(att_no)
                d_state = str(att.get("dispatch_state") or "")
                if d_state not in _VALID_DISPATCH_STATES:
                    raise AppError(
                        ErrorCode.INPUT_INVALID,
                        f"Invalid GenerationAttempt dispatch_state: {d_state!r}",
                        {"generation_jobs": str(gr_uuid)},
                    )
                for sha_field in ("rendered_prompt_sha256", "artifact_sha256"):
                    sha_val = att.get(sha_field)
                    if sha_val is not None and not _is_sha256(sha_val):
                        raise AppError(
                            ErrorCode.INPUT_INVALID,
                            f"Invalid GenerationAttempt {sha_field}",
                            {"generation_jobs": str(gr_uuid)},
                        )
            known_generation_run_ids.add(str(gr_uuid))

    known_execution_ids: set[str] = set()
    for ex in bundle.get("executions", []):
        ex_uuid = _parse_required_uuid(ex.get("id"), field_name="executions.id")
        ex_gr_id = _parse_optional_uuid(
            ex.get("generation_run_id"), field_name="executions.generation_run_id"
        )
        if ex_gr_id is not None and str(ex_gr_id) not in known_generation_run_ids:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "Execution references unknown generation_run_id",
                {"executions": str(ex_uuid)},
            )
        _parse_optional_uuid(ex.get("source_id"), field_name="executions.source_id")
        _parse_optional_uuid(ex.get("dataset_id"), field_name="executions.dataset_id")
        dur = ex.get("duration_ms")
        if dur is not None and int(dur) < 0:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "Execution duration_ms must be >= 0",
                {"executions": str(ex_uuid)},
            )
        for c_field in (
            "total_cases",
            "passed_cases",
            "failed_cases",
            "error_cases",
            "skipped_cases",
            "timeout_cases",
        ):
            if int(ex.get(c_field) or 0) < 0:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    f"Execution {c_field} must be >= 0",
                    {"executions": str(ex_uuid)},
                )
        known_execution_ids.add(str(ex_uuid))

    seen_eval_batches: set[tuple[str, str]] = set()
    for mr in bundle.get("metric_records", []):
        mr_uuid = _parse_required_uuid(mr.get("id"), field_name="metric_records.id")
        mr_snap = _parse_optional_uuid(
            mr.get("snapshot_id"), field_name="metric_records.snapshot_id"
        )
        if mr_snap is not None and str(mr_snap) not in known_snapshot_ids:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "MetricRecord references unknown snapshot_id",
                {"metric_records": str(mr_uuid)},
            )
        mr_run = _parse_optional_uuid(mr.get("run_id"), field_name="metric_records.run_id")
        if mr_run is not None and str(mr_run) not in known_generation_run_ids:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "MetricRecord references unknown run_id",
                {"metric_records": str(mr_uuid)},
            )
        _parse_optional_uuid(
            mr.get("legacy_run_id"), field_name="metric_records.legacy_run_id"
        )
        mr_exec = _parse_optional_uuid(
            mr.get("execution_id"), field_name="metric_records.execution_id"
        )
        if mr_exec is not None:
            if mr_run is None:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "MetricRecord with execution_id requires non-null run_id",
                    {"metric_records": str(mr_uuid)},
                )
            if str(mr_exec) not in known_execution_ids:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "MetricRecord references unknown execution_id",
                    {"metric_records": str(mr_uuid)},
                )
        state = str(mr.get("state") or "")
        num_val = mr.get("numeric_value")
        if state not in _VALID_METRIC_STATES or (state == "MEASURED") != (num_val is not None):
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "MetricRecord violates state/numeric_value invariant",
                {"metric_records": str(mr_uuid)},
            )
        eval_key = mr.get("evaluation_key")
        m_name = str(mr.get("metric_name") or "").strip()
        if not m_name:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "MetricRecord metric_name is required",
                {"metric_records": str(mr_uuid)},
            )
        if eval_key is not None:
            batch_pair = (str(eval_key), m_name)
            if batch_pair in seen_eval_batches:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "Duplicate MetricRecord (evaluation_key, metric_name) batch in backup bundle",
                    {"metric_records": f"{eval_key}:{m_name}"},
                )
            seen_eval_batches.add(batch_pair)

    seen_reviews: set[tuple[str, str]] = set()
    for ar in bundle.get("assertion_reviews", []):
        ar_uuid = _parse_required_uuid(ar.get("id"), field_name="assertion_reviews.id")
        ar_run = _parse_optional_uuid(ar.get("run_id"), field_name="assertion_reviews.run_id")
        ar_legacy = _parse_optional_uuid(
            ar.get("legacy_run_id"), field_name="assertion_reviews.legacy_run_id"
        )
        if ar_run is None and ar_legacy is None:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "AssertionReview requires run_id or legacy_run_id",
                {"assertion_reviews": str(ar_uuid)},
            )
        if ar_run is not None and str(ar_run) not in known_generation_run_ids:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "AssertionReview references unknown run_id",
                {"assertion_reviews": str(ar_uuid)},
            )
        a_id = str(ar.get("assertion_id") or "").strip()
        if ar_run is not None:
            rev_key = (str(ar_run), a_id)
            if rev_key in seen_reviews:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "Duplicate AssertionReview (run_id, assertion_id) in backup bundle",
                    {"assertion_reviews": str(ar_uuid)},
                )
            seen_reviews.add(rev_key)


def restore_project_backup(
    db: Session,
    owner_id: uuid.UUID,
    bundle: dict[str, Any],
) -> BackupRestoreOutput:
    """Verify bundle_sha256 & all inner entity SHA-256s, then restore into a new owned project."""
    now = utcnow()
    try:
        _verify_bundle_integrity(bundle)
        bundle = copy.deepcopy(bundle)
        ids = prepare_restore(bundle, now.isoformat() + "Z")
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError, RecursionError) as exc:
        raise AppError(ErrorCode.INPUT_INVALID, "Malformed backup bundle") from exc

    proj_data = bundle["project"]
    raw_name = redact_secrets(str(proj_data.get("name") or "")).strip()
    if not raw_name or len(raw_name) > 120:
        raise AppError(
            ErrorCode.INPUT_INVALID,
            "Invalid project name in backup bundle",
            {"project.name": "Must be 1..120 characters"},
        )
    raw_desc = proj_data.get("description")
    clean_desc = redact_secrets(str(raw_desc)) if raw_desc is not None else None

    new_project_id = ids[proj_data["id"]]
    new_project = Project(
        id=new_project_id,
        owner_id=owner_id,
        name=raw_name,
        description=clean_desc,
        current_revision=int(proj_data.get("current_revision") or 1),
        created_at=now,
        updated_at=now,
    )
    db.add(new_project)
    db.flush()

    history_items = bundle.get("project_history") or []
    if history_items:
        for h in history_items:
            db.add(
                ProjectHistory(
                    id=uuid.uuid4(),
                    project_id=new_project_id,
                    revision=int(h["revision"]),
                    name=redact_secrets(str(h["name"])),
                    description=(
                        redact_secrets(str(h["description"]))
                        if h.get("description") is not None
                        else None
                    ),
                    changed_at=_parse_iso_dt(h.get("changed_at"), fallback=now),
                )
            )
    else:
        db.add(
            ProjectHistory(
                id=uuid.uuid4(),
                project_id=new_project_id,
                revision=1,
                name=raw_name,
                description=clean_desc,
                changed_at=now,
            )
        )

    source_id_map: dict[str, uuid.UUID] = {}
    for src_data in bundle.get("sources", []):
        old_src_id = str(_parse_required_uuid(src_data["id"], field_name="sources.id"))
        new_src_id = ids[old_src_id]
        source_id_map[old_src_id] = new_src_id
        db.add(
            Source(
                id=new_src_id,
                project_id=new_project_id,
                current_revision=int(src_data["current_revision"]),
                created_at=_parse_iso_dt(src_data.get("created_at"), fallback=now),
                updated_at=_parse_iso_dt(src_data.get("updated_at"), fallback=now),
            )
        )
        db.flush()
        for sv_data in src_data.get("versions", []):
            code = redact_secrets(str(sv_data["code"]))
            encoded = code.encode("utf-8")
            db.add(
                SourceVersion(
                    id=ids[sv_data["id"]],
                    source_id=new_src_id,
                    revision=int(sv_data["revision"]),
                    origin=str(sv_data.get("origin") or SourceOrigin.UNKNOWN.value),
                    sha256=hashlib.sha256(encoded).hexdigest(),
                    byte_size=len(encoded),
                    code=code,
                    created_at=_parse_iso_dt(sv_data.get("created_at"), fallback=now),
                )
            )
    db.flush()

    dataset_id_map: dict[str, uuid.UUID] = {}
    dataset_rev_sha_map: dict[tuple[str, int], str] = {}
    for ds_data in bundle.get("datasets", []):
        old_ds_id = str(_parse_required_uuid(ds_data["id"], field_name="datasets.id"))
        new_ds_id = ids[old_ds_id]
        dataset_id_map[old_ds_id] = new_ds_id
        orig_sha = ds_data.get("original_sha256")
        db.add(
            Dataset(
                id=new_ds_id,
                project_id=new_project_id,
                original_sha256=str(orig_sha).lower() if orig_sha is not None else None,
                original_csv=(
                    ds_data["original_csv"].encode() if ds_data.get("original_csv") else None
                ),
                current_revision=int(ds_data["current_revision"]),
                created_at=_parse_iso_dt(ds_data.get("created_at"), fallback=now),
                updated_at=_parse_iso_dt(ds_data.get("updated_at"), fallback=now),
            )
        )
        db.flush()
        for dv_data in ds_data.get("versions", []):
            old_ref_uuid = _parse_optional_uuid(
                dv_data.get("reference_source_id"),
                field_name="datasets.versions.reference_source_id",
            )
            mapped_ref = source_id_map[str(old_ref_uuid)] if old_ref_uuid is not None else None
            rev = int(dv_data["revision"])
            clean_inputs, _ = _refresh_row_python_digests(_scrub_value(dv_data["input_rows"]))
            clean_rows, _ = _refresh_row_python_digests(_scrub_value(dv_data["rows"]))
            selected = list(dv_data["selected_rows"])
            ref_rev = int(dv_data["reference_revision"]) if mapped_ref is not None else None
            new_ds_sha = compute_dataset_sha256(
                clean_inputs or [], selected, mapped_ref, ref_rev,
                original_sha256=orig_sha, mapping=_scrub_value(dv_data.get("mapping")),
            )
            dataset_rev_sha_map[(old_ds_id, rev)] = new_ds_sha
            db.add(
                DatasetVersion(
                    id=ids[dv_data["id"]],
                    dataset_id=new_ds_id,
                    revision=rev,
                    sha256=new_ds_sha,
                    mapping=(
                        _scrub_value(dv_data["mapping"])
                        if dv_data.get("mapping") is not None
                        else None
                    ),
                    delimiter=dv_data.get("delimiter"),
                    schema_version=(
                        redact_secrets(str(dv_data["schema_version"]))
                        if dv_data.get("schema_version") is not None
                        else None
                    ),
                    input_rows=clean_inputs or [],
                    rows=clean_rows or [],
                    selected_rows=selected,
                    reference_source_id=mapped_ref,
                    reference_revision=ref_rev,
                    created_at=_parse_iso_dt(dv_data.get("created_at"), fallback=now),
                )
            )
    db.flush()

    template_id_map: dict[str, uuid.UUID] = {}
    restored_prompt_versions = 0
    for tpl_data in bundle.get("prompts", []):
        old_tpl_id = str(_parse_required_uuid(tpl_data["id"], field_name="prompts.id"))
        new_tpl_id = ids[old_tpl_id]
        template_id_map[old_tpl_id] = new_tpl_id

        pending_versions: list[PromptVersion] = []
        effective_approved_version: int | None = None
        for pv_data in tpl_data.get("versions", []):
            restored_prompt_versions += 1
            sys_tpl = (
                redact_secrets(str(pv_data["system_template"]))
                if pv_data.get("system_template") is not None
                else None
            )
            usr_tpl = redact_secrets(str(pv_data["user_template"]))
            strat = str(pv_data["strategy"])
            status = str(pv_data["status"])
            out_schema = (
                _scrub_value(pv_data["output_schema"])
                if pv_data.get("output_schema") is not None
                else None
            )
            schema_ver = (
                redact_secrets(str(pv_data["schema_version"]))
                if pv_data.get("schema_version") is not None
                else None
            )
            if "origin" in pv_data and pv_data.get("origin") is not None:
                origin = str(pv_data["origin"])
            elif out_schema is not None and schema_ver is not None:
                origin = PromptOrigin.USER_CUSTOM.value
            else:
                origin = PromptOrigin.LEGACY_UNKNOWN.value
                if status == PromptStatus.APPROVED.value:
                    status = PromptStatus.UNAPPROVED.value

            ver_num = int(pv_data["version"])
            if status == PromptStatus.APPROVED.value:
                effective_approved_version = ver_num

            pending_versions.append(
                PromptVersion(
                    id=ids[pv_data["id"]],
                    template_id=new_tpl_id,
                    strategy=strat,
                    version=ver_num,
                    status=status,
                    origin=origin,
                    output_schema=out_schema,
                    schema_version=schema_ver,
                    system_template=sys_tpl,
                    user_template=usr_tpl,
                    required_variables=list(pv_data["required_variables"]),
                    sha256=compute_template_sha256(strat, sys_tpl, usr_tpl),
                    notes=(
                        redact_secrets(str(pv_data["notes"]))
                        if pv_data.get("notes") is not None
                        else None
                    ),
                    created_by=owner_id,
                    approved_at=(
                        _parse_iso_dt(pv_data.get("approved_at"), fallback=now)
                        if status == PromptStatus.APPROVED.value and pv_data.get("approved_at")
                        else (now if status == PromptStatus.APPROVED.value else None)
                    ),
                    created_at=_parse_iso_dt(pv_data.get("created_at"), fallback=now),
                )
            )

        db.add(
            PromptTemplate(
                id=new_tpl_id,
                project_id=new_project_id,
                strategy=str(tpl_data["strategy"]),
                title=redact_secrets(str(tpl_data["title"])),
                current_version=int(tpl_data["current_version"]),
                approved_version=effective_approved_version,
                created_at=_parse_iso_dt(tpl_data.get("created_at"), fallback=now),
                updated_at=_parse_iso_dt(tpl_data.get("updated_at"), fallback=now),
            )
        )
        db.flush()
        db.add_all(pending_versions)
    db.flush()

    exp_id_map: dict[str, uuid.UUID] = {}
    for exp_data in bundle.get("experiments", []):
        old_exp_id = str(_parse_required_uuid(exp_data["id"], field_name="experiments.id"))
        new_exp_id = ids[old_exp_id]
        exp_id_map[old_exp_id] = new_exp_id
        draft_cfg = copy.deepcopy(_scrub_value(exp_data["draft_config"]))
        if isinstance(draft_cfg, dict):
            draft_cfg.pop("input_mode", None)
            old_cfg_src = _parse_optional_uuid(
                draft_cfg.get("source_id"), field_name="experiments.draft_config.source_id"
            )
            if old_cfg_src is None:
                if "source_id" in draft_cfg:
                    draft_cfg["source_id"] = None
            else:
                draft_cfg["source_id"] = str(source_id_map[str(old_cfg_src)])

            old_cfg_ds = _parse_optional_uuid(
                draft_cfg.get("dataset_id"), field_name="experiments.draft_config.dataset_id"
            )
            if old_cfg_ds is None:
                if "dataset_id" in draft_cfg:
                    draft_cfg["dataset_id"] = None
            else:
                draft_cfg["dataset_id"] = str(dataset_id_map[str(old_cfg_ds)])
        db.add(
            Experiment(
                id=new_exp_id,
                project_id=new_project_id,
                name=redact_secrets(str(exp_data["name"])),
                description=(
                    redact_secrets(str(exp_data["description"]))
                    if exp_data.get("description") is not None
                    else None
                ),
                draft_config=draft_cfg,
                latest_snapshot_number=int(exp_data.get("latest_snapshot_number") or 0),
                created_at=_parse_iso_dt(exp_data.get("created_at"), fallback=now),
                updated_at=_parse_iso_dt(exp_data.get("updated_at"), fallback=now),
            )
        )
    db.flush()

    snapshot_id_map: dict[str, uuid.UUID] = {}
    snapshot_run_id_map: dict[str, uuid.UUID] = {}
    restored_snapshots = 0
    for snap_data in bundle.get("snapshots", []):
        restored_snapshots += 1
        old_snap_id = str(_parse_required_uuid(snap_data["id"], field_name="snapshots.id"))
        new_snap_id = ids[old_snap_id]
        snapshot_id_map[old_snap_id] = new_snap_id

        old_exp_id = str(
            _parse_required_uuid(snap_data["experiment_id"], field_name="snapshots.experiment_id")
        )
        mapped_exp_id = exp_id_map[old_exp_id]

        old_src_uuid = _parse_optional_uuid(
            snap_data.get("source_id"), field_name="snapshots.source_id"
        )
        if old_src_uuid is not None:
            mapped_src_id: uuid.UUID | None = source_id_map[str(old_src_uuid)]
            src_rev: int | None = int(snap_data["source_revision"])
            redacted_frozen = redact_secrets(str(snap_data["frozen_code"]))
            frozen_code: str | None = redacted_frozen
            src_sha: str | None = hashlib.sha256(redacted_frozen.encode("utf-8")).hexdigest()
        else:
            mapped_src_id = None
            src_rev = None
            frozen_code = None
            src_sha = None

        old_ds_uuid = _parse_optional_uuid(
            snap_data.get("dataset_id"), field_name="snapshots.dataset_id"
        )
        if old_ds_uuid is not None:
            mapped_ds_id: uuid.UUID | None = dataset_id_map[str(old_ds_uuid)]
            ds_rev_int = int(snap_data["dataset_revision"])
            ds_rev: int | None = ds_rev_int
            mapped_ds_sha: str | None = dataset_rev_sha_map.get(
                (str(old_ds_uuid), ds_rev_int), str(snap_data["dataset_sha256"]).lower()
            )
        else:
            mapped_ds_id = None
            ds_rev = None
            mapped_ds_sha = None

        remapped_prompts = copy.deepcopy(_scrub_value(snap_data["frozen_prompts"]))
        if isinstance(remapped_prompts, dict):
            for p_entry in remapped_prompts.values():
                if isinstance(p_entry, dict) and p_entry.get("template_id"):
                    old_tid_uuid = _parse_optional_uuid(
                        p_entry.get("template_id"), field_name="snapshots.frozen_prompts.template_id"
                    )
                    if old_tid_uuid is not None:
                        p_entry["template_id"] = str(template_id_map[str(old_tid_uuid)])

        frozen_params = _scrub_value(snap_data["frozen_parameters"])
        frozen_fns = _scrub_value(snap_data["frozen_functions"])
        frozen_rows, row_digest_map = _refresh_row_python_digests(
            _scrub_value(snap_data.get("frozen_rows"))
        )
        frozen_sel = snap_data.get("frozen_selected_rows")
        frozen_models = _scrub_frozen_models(snap_data["frozen_models"])
        repeats = int(snap_data["repeats"])

        ds_sha_changed = mapped_ds_sha != snap_data.get("dataset_sha256")
        src_sha_changed = src_sha != snap_data.get("source_sha256")

        new_runs: list[ExperimentSnapshotRun] = []
        for r_data in snap_data.get("runs", []):
            old_run_uuid = (
                _parse_required_uuid(r_data["id"], field_name="snapshots.runs.id")
                if r_data.get("id") is not None
                else uuid.uuid4()
            )
            new_srun_id = ids[str(old_run_uuid)]
            snapshot_run_id_map[str(old_run_uuid)] = new_srun_id

            raw_target_sha = str(
                r_data.get("target_source_sha256") or src_sha or ""
            ).lower()
            if (
                mapped_src_id is not None
                and snap_data.get("source_sha256")
                and raw_target_sha == str(snap_data["source_sha256"]).lower()
                and src_sha is not None
            ):
                target_sha = src_sha
            else:
                target_sha = row_digest_map.get(
                    (raw_target_sha, str(r_data["function_name"])), raw_target_sha
                )

            existing_run_hash = r_data.get("run_hash")
            if (
                _is_sha256(existing_run_hash)
                and not ds_sha_changed
                and not src_sha_changed
                and target_sha == raw_target_sha
            ):
                effective_run_hash = str(existing_run_hash).lower()
            else:
                effective_run_hash = _canonical_sha256(
                    {
                        "source_sha256": src_sha if src_sha is not None else target_sha,
                        "dataset_sha256": mapped_ds_sha,
                        "function_name": r_data["function_name"],
                        "function_line": int(r_data["function_line"]),
                        "provider": r_data["provider"],
                        "model": r_data["model"],
                        "strategy": r_data["strategy"],
                        "prompt_version": int(r_data["prompt_version"]),
                        "prompt_sha256": r_data["prompt_sha256"],
                        "rendered_prompt_sha256": r_data["rendered_prompt_sha256"],
                        "parameters": frozen_params,
                        "repeat_index": int(r_data["repeat_index"]),
                    }
                )

            new_runs.append(
                ExperimentSnapshotRun(
                    id=new_srun_id,
                    snapshot_id=new_snap_id,
                    ordinal=int(r_data["ordinal"]),
                    target_source_sha256=target_sha,
                    function_name=str(r_data["function_name"]),
                    function_line=int(r_data["function_line"]),
                    provider=str(r_data["provider"]),
                    model=str(r_data["model"]),
                    strategy=str(r_data["strategy"]),
                    prompt_version=int(r_data["prompt_version"]),
                    prompt_sha256=str(r_data["prompt_sha256"]),
                    rendered_prompt_sha256=str(r_data["rendered_prompt_sha256"]),
                    repeat_index=int(r_data["repeat_index"]),
                    run_hash=effective_run_hash,
                )
            )

        restored_snap = ExperimentSnapshot(
            id=new_snap_id,
            experiment_id=mapped_exp_id,
            project_id=new_project_id,
            snapshot_number=int(snap_data["snapshot_number"]),
            source_id=mapped_src_id,
            source_revision=src_rev,
            source_sha256=src_sha,
            frozen_code=frozen_code,
            frozen_functions=frozen_fns,
            dataset_id=mapped_ds_id,
            dataset_revision=ds_rev,
            dataset_sha256=mapped_ds_sha,
            frozen_rows=frozen_rows,
            frozen_selected_rows=frozen_sel,
            frozen_models=frozen_models,
            frozen_parameters=frozen_params,
            frozen_prompts=remapped_prompts,
            repeats=repeats,
            run_count=len(new_runs),
            snapshot_sha256="0" * 64,
            created_at=_parse_iso_dt(snap_data.get("created_at"), fallback=now),
        )
        restored_snap.snapshot_sha256 = compute_snapshot_hash(
            restored_snap, new_runs, version=SNAPSHOT_HASH_VERSION
        )
        db.add(restored_snap)
        db.flush()
        db.add_all(new_runs)
    db.flush()

    # Restore optional Wave 0 entities: GenerationJobs, GenerationRuns, GenerationAttempts
    generation_run_id_map: dict[str, uuid.UUID] = {}
    for job_data in bundle.get("generation_jobs", []):
        new_job_id = ids[job_data["id"]]
        old_j_snap = str(
            _parse_required_uuid(job_data["snapshot_id"], field_name="generation_jobs.snapshot_id")
        )
        mapped_j_snap = snapshot_id_map[old_j_snap]
        db.add(
            GenerationJob(
                id=new_job_id,
                project_id=new_project_id,
                snapshot_id=mapped_j_snap,
                request_id=redact_secrets(str(job_data["request_id"])),
                status=str(job_data["status"]),
                celery_task_id=None,
                cancel_reason=(
                    redact_secrets(str(job_data["cancel_reason"]))
                    if job_data.get("cancel_reason") is not None
                    else None
                ),
                cancelled_at=_parse_optional_iso_dt(job_data.get("cancelled_at"), fallback=now),
                error_summary=_scrub_value(job_data.get("error_summary")),
                created_at=_parse_iso_dt(job_data.get("created_at"), fallback=now),
                updated_at=_parse_iso_dt(job_data.get("updated_at"), fallback=now),
            )
        )
        db.flush()
        for gr_data in job_data.get("runs", []):
            old_gr_id = str(
                _parse_required_uuid(gr_data["id"], field_name="generation_jobs.runs.id")
            )
            new_gr_id = ids[old_gr_id]
            generation_run_id_map[old_gr_id] = new_gr_id
            old_gr_snap = str(
                _parse_required_uuid(
                    gr_data["snapshot_id"], field_name="generation_jobs.runs.snapshot_id"
                )
            )
            old_gr_srun = str(
                _parse_required_uuid(
                    gr_data["snapshot_run_id"],
                    field_name="generation_jobs.runs.snapshot_run_id",
                )
            )
            clean_gen = (
                redact_secrets(str(gr_data["generated_code"]))
                if gr_data.get("generated_code") is not None
                else None
            )
            clean_parsed = (
                redact_secrets(str(gr_data["parsed_code"]))
                if gr_data.get("parsed_code") is not None
                else None
            )
            art_sha = (
                hashlib.sha256(clean_parsed.encode("utf-8")).hexdigest()
                if clean_parsed is not None and gr_data.get("artifact_sha256") is not None
                else gr_data.get("artifact_sha256")
            )
            db.add(
                GenerationRun(
                    id=new_gr_id,
                    job_id=new_job_id,
                    project_id=new_project_id,
                    snapshot_id=snapshot_id_map[old_gr_snap],
                    snapshot_run_id=snapshot_run_id_map[old_gr_srun],
                    ordinal=int(gr_data["ordinal"]),
                    function_name=str(gr_data["function_name"]),
                    provider=str(gr_data["provider"]),
                    model=str(gr_data["model"]),
                    strategy=str(gr_data["strategy"]),
                    repeat_index=int(gr_data["repeat_index"]),
                    status=str(gr_data["status"]),
                    attempt_count=int(gr_data.get("attempt_count") or 0),
                    generated_code=clean_gen,
                    response_metadata=_scrub_value(gr_data.get("response_metadata")),
                    parsed_code=clean_parsed,
                    validation=_scrub_value(gr_data.get("validation")),
                    artifact_relpath=None,
                    artifact_sha256=art_sha,
                    prompt_tokens=gr_data.get("prompt_tokens"),
                    completion_tokens=gr_data.get("completion_tokens"),
                    latency_ms=gr_data.get("latency_ms"),
                    error_info=_scrub_value(gr_data.get("error_info")),
                    started_at=_parse_optional_iso_dt(gr_data.get("started_at"), fallback=now),
                    finished_at=_parse_optional_iso_dt(gr_data.get("finished_at"), fallback=now),
                    created_at=_parse_iso_dt(gr_data.get("created_at"), fallback=now),
                    updated_at=_parse_iso_dt(gr_data.get("updated_at"), fallback=now),
                )
            )
            db.flush()
            for att_data in gr_data.get("attempts", []):
                db.add(
                    GenerationAttempt(
                        id=ids[att_data["id"]],
                        run_id=new_gr_id,
                        attempt_no=int(att_data["attempt_no"]),
                        dispatch_state=str(att_data["dispatch_state"]),
                        created_at=_parse_iso_dt(att_data.get("created_at"), fallback=now),
                        dispatched_at=_parse_optional_iso_dt(
                            att_data.get("dispatched_at"), fallback=now
                        ),
                        response_received_at=_parse_optional_iso_dt(
                            att_data.get("response_received_at"), fallback=now
                        ),
                        finished_at=_parse_optional_iso_dt(
                            att_data.get("finished_at"), fallback=now
                        ),
                        rendered_prompt_redacted=_scrub_value(
                            att_data.get("rendered_prompt_redacted")
                        ),
                        rendered_prompt_sha256=att_data.get("rendered_prompt_sha256"),
                        validation=_scrub_value(att_data.get("validation")),
                        error_info=_scrub_value(att_data.get("error_info")),
                        response_metadata=_scrub_value(att_data.get("response_metadata")),
                        artifact_sha256=att_data.get("artifact_sha256"),
                    )
                )
    db.flush()

    execution_id_map: dict[str, uuid.UUID] = {}
    for ex_data in bundle.get("executions", []):
        old_ex_id = str(_parse_required_uuid(ex_data["id"], field_name="executions.id"))
        new_ex_id = ids[old_ex_id]
        execution_id_map[old_ex_id] = new_ex_id
        old_ex_gr = _parse_optional_uuid(
            ex_data.get("generation_run_id"), field_name="executions.generation_run_id"
        )
        old_ex_src = _parse_optional_uuid(
            ex_data.get("source_id"), field_name="executions.source_id"
        )
        old_ex_ds = _parse_optional_uuid(
            ex_data.get("dataset_id"), field_name="executions.dataset_id"
        )
        ex_ds_rev = ex_data.get("dataset_revision")
        ex_ds_sha = (
            dataset_rev_sha_map.get(
                (str(old_ex_ds), int(ex_ds_rev)), ex_data.get("dataset_sha256")
            )
            if old_ex_ds is not None and ex_ds_rev is not None
            else ex_data.get("dataset_sha256")
        )
        db.add(
            Execution(
                id=new_ex_id,
                project_id=new_project_id,
                generation_run_id=(
                    generation_run_id_map[str(old_ex_gr)] if old_ex_gr is not None else None
                ),
                suite_name=redact_secrets(str(ex_data["suite_name"])),
                source_id=(
                    source_id_map[str(old_ex_src)]
                    if old_ex_src is not None
                    else None
                ),
                source_revision=ex_data.get("source_revision"),
                source_sha256=ex_data.get("source_sha256"),
                dataset_id=(
                    dataset_id_map[str(old_ex_ds)]
                    if old_ex_ds is not None
                    else None
                ),
                dataset_revision=ex_ds_rev,
                dataset_sha256=ex_ds_sha,
                artifact_sha256=ex_data.get("artifact_sha256"),
                status=str(ex_data["status"]),
                celery_task_id=None,
                container_name=None,
                total_cases=int(ex_data.get("total_cases") or 0),
                passed_cases=int(ex_data.get("passed_cases") or 0),
                failed_cases=int(ex_data.get("failed_cases") or 0),
                error_cases=int(ex_data.get("error_cases") or 0),
                skipped_cases=int(ex_data.get("skipped_cases") or 0),
                timeout_cases=int(ex_data.get("timeout_cases") or 0),
                cases=_scrub_value(ex_data.get("cases") or []),
                logs=_scrub_value(ex_data.get("logs") or []),
                measurement_evidence=_scrub_value(ex_data.get("measurement_evidence")),
                oracle=_scrub_value(ex_data.get("oracle")),
                sandbox_policy=_scrub_value(ex_data.get("sandbox_policy") or {}),
                error_info=_scrub_value(ex_data.get("error_info")),
                cancel_reason=(
                    redact_secrets(str(ex_data["cancel_reason"]))
                    if ex_data.get("cancel_reason") is not None
                    else None
                ),
                cancelled_at=_parse_optional_iso_dt(ex_data.get("cancelled_at"), fallback=now),
                started_at=_parse_optional_iso_dt(ex_data.get("started_at"), fallback=now),
                completed_at=_parse_optional_iso_dt(ex_data.get("completed_at"), fallback=now),
                duration_ms=ex_data.get("duration_ms"),
                created_at=_parse_iso_dt(ex_data.get("created_at"), fallback=now),
                updated_at=_parse_iso_dt(ex_data.get("updated_at"), fallback=now),
            )
        )
    db.flush()

    for mr_data in bundle.get("metric_records", []):
        old_mr_snap = _parse_optional_uuid(
            mr_data.get("snapshot_id"), field_name="metric_records.snapshot_id"
        )
        old_mr_run = _parse_optional_uuid(mr_data.get("run_id"), field_name="metric_records.run_id")
        old_mr_legacy = _parse_optional_uuid(
            mr_data.get("legacy_run_id"), field_name="metric_records.legacy_run_id"
        )
        old_mr_exec = _parse_optional_uuid(
            mr_data.get("execution_id"), field_name="metric_records.execution_id"
        )
        mapped_legacy: uuid.UUID | None = None
        if old_mr_legacy is not None:
            legacy_str = str(old_mr_legacy)
            mapped_legacy = ids[legacy_str]
        clean_details = _scrub_value(mr_data.get("details") or {})
        if not isinstance(clean_details, dict):
            clean_details = {}
        if mr_data.get("unit") is not None and "unit" not in clean_details:
            clean_details["unit"] = redact_secrets(str(mr_data["unit"]))
        mapped_snap = snapshot_id_map[str(old_mr_snap)] if old_mr_snap is not None else None
        mapped_run = generation_run_id_map[str(old_mr_run)] if old_mr_run is not None else None
        if (
            mr_data.get("evaluation_key") is None
            and mr_data.get("metric_name") == MetricName.GENERATION_SUCCESS
            and mapped_run is None
            and mapped_legacy is not None
            and mapped_legacy == mapped_snap
        ):
            # Keep aggregate legacy_run_id intact cleanly without violating FK on run_id.
            pass
        db.add(
            MetricRecord(
                id=ids[mr_data["id"]],
                project_id=new_project_id,
                snapshot_id=mapped_snap,
                run_id=mapped_run,
                legacy_run_id=mapped_legacy,
                execution_id=(
                    execution_id_map[str(old_mr_exec)] if old_mr_exec is not None else None
                ),
                evaluation_key=mr_data.get("evaluation_key"),
                metric_name=str(mr_data["metric_name"]),
                state=str(mr_data["state"]),
                numeric_value=mr_data.get("numeric_value"),
                numerator=mr_data.get("numerator"),
                denominator=mr_data.get("denominator"),
                reason=(
                    redact_secrets(str(mr_data["reason"]))
                    if mr_data.get("reason") is not None
                    else None
                ),
                source_sha256=mr_data.get("source_sha256"),
                details=clean_details,
                provenance=_scrub_value(mr_data.get("provenance")),
                evaluated_at=_parse_iso_dt(mr_data.get("evaluated_at"), fallback=now),
            )
        )

    for ar_data in bundle.get("assertion_reviews", []):
        old_ar_run = _parse_optional_uuid(
            ar_data.get("run_id"), field_name="assertion_reviews.run_id"
        )
        old_ar_legacy = _parse_optional_uuid(
            ar_data.get("legacy_run_id"), field_name="assertion_reviews.legacy_run_id"
        )
        mapped_ar_legacy: uuid.UUID | None = None
        if old_ar_legacy is not None:
            leg_str = str(old_ar_legacy)
            mapped_ar_legacy = ids[leg_str]
        db.add(
            AssertionReview(
                id=ids[ar_data["id"]],
                project_id=new_project_id,
                run_id=(
                    generation_run_id_map[str(old_ar_run)] if old_ar_run is not None else None
                ),
                legacy_run_id=mapped_ar_legacy,
                assertion_id=redact_secrets(str(ar_data["assertion_id"])),
                rubric_label=str(ar_data["rubric_label"]),
                notes=(
                    redact_secrets(str(ar_data["notes"]))
                    if ar_data.get("notes") is not None
                    else None
                ),
                reviewer_id=owner_id,
                created_at=_parse_iso_dt(ar_data.get("created_at"), fallback=now),
                updated_at=_parse_iso_dt(ar_data.get("updated_at"), fallback=now),
            )
        )

    AuditService(db).record(AuditAction.SYSTEM_BACKUP_RESTORED, owner_id)
    db.commit()

    return BackupRestoreOutput(
        project_id=new_project_id,
        name=raw_name,
        restored_sources=len(source_id_map),
        restored_datasets=len(dataset_id_map),
        restored_prompts=restored_prompt_versions,
        restored_experiments=len(exp_id_map),
        restored_snapshots=restored_snapshots,
    )


class BackupService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def export_project_backup(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        artifact_dir: str | Path | None = None,
    ) -> dict[str, Any]:
        return export_project_backup(self.db, owner_id, project_id, artifact_dir)

    def restore_project_backup(
        self,
        owner_id: uuid.UUID,
        bundle: dict[str, Any],
    ) -> BackupRestoreOutput:
        return restore_project_backup(self.db, owner_id, bundle)
