"""Validate the closed project graph before creating any restored rows."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

from app.core.exceptions import AppError, ErrorCode

_REFERENCE_TYPES = {
    "project_id": "project", "source_id": "sources", "reference_source_id": "sources",
    "source_version_id": "source_versions", "dataset_id": "datasets",
    "dataset_version_id": "dataset_versions", "template_id": "prompts",
    "prompt_version_id": "prompt_versions", "experiment_id": "experiments",
    "snapshot_id": "snapshots", "snapshot_run_id": "plans", "job_id": "generation_jobs",
    "run_id": "runs", "generation_run_id": "runs", "first_failed_run_id": "runs",
    "attempt_id": "attempts", "execution_id": "executions",
}
_IN_FLIGHT = {"PENDING", "QUEUED", "RUNNING", "PAUSED", "CANCELLING"}


def _require(condition: bool, field: str) -> None:
    if not condition:
        raise AppError(ErrorCode.INPUT_INVALID, "Invalid backup reference or provenance",
                       {field: "Missing or inconsistent bundle entity"})


def _quarantine(item: dict[str, Any], field: str, finished: str, now: str) -> None:
    if item["status"] in _IN_FLIGHT:
        item.update(status="FAILED", updated_at=now)
        item[finished] = now
        item[field] = {
            "stage": "restore", "code": "RESTORE_INTERRUPTED",
            "message": "Restored without an active worker task", "occurred_at": now,
        }


def prepare_restore(bundle: dict[str, Any], now: str) -> dict[str, uuid.UUID]:
    """Allocate all IDs first, including forward references in JSON provenance."""
    entities: dict[str, str] = {}
    ids: dict[str, uuid.UUID] = {}

    def register(item: dict[str, Any], kind: str) -> None:
        key = str(uuid.UUID(item["id"]))
        _require(key not in entities and key == item["id"], kind)
        entities[key] = kind
        ids[key] = uuid.uuid4()

    register(bundle["project"], "project")
    for section in ("sources", "datasets", "prompts", "experiments", "snapshots",
                    "generation_jobs", "executions", "metric_records", "assertion_reviews"):
        for item in bundle.get(section, []):
            register(item, section)
            for version in item.get("versions", []):
                register(version, section[:-1] + "_versions")
            for run in item.get("runs", []):
                register(run, "plans" if section == "snapshots" else "runs")
                for attempt in run.get("attempts", []):
                    register(attempt, "attempts")

    def remap(value: Any, *, nested: bool = False) -> None:
        if isinstance(value, list):
            for entry in value:
                remap(entry, nested=nested)
        elif isinstance(value, dict):
            for key, raw in value.items():
                if raw is None:
                    continue
                if key in _REFERENCE_TYPES or key == "legacy_run_id":
                    kind = entities.get(str(raw))
                    valid = (kind in {"snapshots", "runs"} if key == "legacy_run_id"
                             else kind == _REFERENCE_TYPES[key])
                    _require(valid, key)
                    if nested:
                        value[key] = str(ids[raw])
                elif key not in {"input_data", "expected_output", "output_schema", "mapping"}:
                    remap(raw, nested=True)

    revisions = {
        (obj["id"], ver["revision"]): ver["sha256"]
        for kind in ("sources", "datasets") for obj in bundle[kind] for ver in obj["versions"]
    }

    def check_inputs(obj: dict[str, Any], *, draft: bool = False) -> None:
        for name in ("source", "dataset"):
            key, rev = obj.get(name + "_id"), obj.get(name + "_revision")
            if key is None and rev is None:
                continue
            digest = revisions.get((key, rev))
            _require(digest is not None and (draft or obj.get(name + "_sha256") == digest), name)

    for exp in bundle["experiments"]:
        check_inputs(exp["draft_config"], draft=True)
        remap(exp["draft_config"])
    plans = {}
    snapshots = {}
    for snap in bundle["snapshots"]:
        check_inputs(snap)
        snapshots[snap["id"]] = snap
        for plan in snap["runs"]:
            plans[plan["id"]] = (snap, plan)
        # The snapshot FK is remapped separately. The entire CSV row, including the
        # historical dataset ID, is part of the hashed {csv_cases} prompt text.
        frozen_id = snap.get("frozen_dataset_id", snap.get("dataset_id"))
        if frozen_id != snap.get("dataset_id"):
            _require(snap.get("dataset_id") is not None and frozen_id not in entities
                     and str(uuid.UUID(frozen_id)) == frozen_id, "frozen_dataset_id")
        for row in snap.get("frozen_rows") or []:
            _require(row.get("dataset_id", frozen_id) == frozen_id, "frozen_rows.dataset_id")
        remap(snap.get("frozen_models"), nested=True)
        remap(snap.get("frozen_functions"), nested=True)
        for prompt in snap.get("frozen_prompts", {}).values():
            remap(prompt)

    runs = {}
    for job in bundle.get("generation_jobs", []):
        _quarantine(job, "error_summary", "updated_at", now)
        remap(job.get("error_summary"), nested=True)
        for run in job["runs"]:
            snap, plan = plans[run["snapshot_run_id"]]
            _require(job["snapshot_id"] == run["snapshot_id"] == snap["id"], "snapshot_id")
            _require(all(run[k] == plan[k] for k in (
                "ordinal", "function_name", "provider", "model", "strategy", "repeat_index"
            )), "snapshot_run_id")
            artifact = run.get("artifact_sha256")
            if artifact:
                code = run.get("parsed_code")
                _require(isinstance(code, str) and hashlib.sha256(code.encode()).hexdigest() == artifact,
                         "artifact_sha256")
            for attempt in run.get("attempts", []):
                _require(attempt.get("rendered_prompt_sha256") in (None, plan["rendered_prompt_sha256"])
                         and attempt.get("artifact_sha256") in (None, artifact), "attempts")
                remap(attempt)
                if attempt.get("dispatch_state") == "SENDING":
                    attempt.update(dispatch_state="UNKNOWN", finished_at=now)
            _quarantine(run, "error_info", "finished_at", now)
            for field in ("error_info", "response_metadata", "validation"):
                remap(run.get(field), nested=True)
            runs[run["id"]] = (run, plan)

    executions = {}
    for ex in bundle.get("executions", []):
        check_inputs(ex)
        run_id = ex.get("generation_run_id")
        evidence = ex.get("measurement_evidence")
        if run_id:
            run, plan = runs[run_id]
            snap = snapshots[run["snapshot_id"]]
            for key in ("source_id", "source_revision", "dataset_id", "dataset_revision", "dataset_sha256"):
                _require(ex.get(key) is None or ex[key] == snap.get(key), key)
            source = plan.get("target_source_sha256") or snap.get("source_sha256")
            artifact = run.get("artifact_sha256")
            _require(ex.get("source_sha256") in (None, source)
                     and ex.get("artifact_sha256") in (None, artifact), "executions")
            if evidence:
                _require(isinstance(evidence, dict) and run["status"] == "COMPLETED"
                         and ex["status"] in {"COMPLETED", "FAILED", "TIMEOUT"}
                         and bool(source and artifact)
                         and evidence.get("source_sha256") == ex.get("source_sha256") == source
                         and evidence.get("artifact_sha256") == ex.get("artifact_sha256") == artifact,
                         "measurement_evidence")
        else:
            _require(not evidence, "measurement_evidence")
        _quarantine(ex, "error_info", "completed_at", now)
        remap(ex)
        executions[ex["id"]] = run_id
    for metric in bundle.get("metric_records", []):
        run_id = metric.get("run_id")
        if run_id and metric.get("snapshot_id"):
            _require(runs[run_id][0]["snapshot_id"] == metric["snapshot_id"], "metric_records")
        if metric.get("execution_id"):
            _require(executions[metric["execution_id"]] == run_id, "metric_records.execution_id")
        remap(metric)
    for review in bundle.get("assertion_reviews", []):
        remap(review)
    return ids
