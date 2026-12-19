"""Deterministic snapshot identity shared by freeze, audit and restore."""

from __future__ import annotations

import hashlib
import hmac
import re
import uuid
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, NamedTuple

from app.core.srs_contracts import ExperimentInputMode
from app.modules.prompts.protocol import canonical_json
from app.modules.prompts.renderer import RenderedPrompt, SafePromptRenderer

if TYPE_CHECKING:
    from app.modules.experiments.models import ExperimentSnapshot, ExperimentSnapshotRun

SNAPSHOT_HASH_VERSION = 2


class FrozenTargetKey(NamedTuple):
    target_source_sha256: str
    function_name: str


def frozen_target_key(target_source_sha256: object, function_name: object) -> FrozenTargetKey:
    if not isinstance(target_source_sha256, str) or not re.fullmatch(
        r"[0-9a-fA-F]{64}", target_source_sha256
    ):
        raise ValueError("Invalid target source SHA-256")
    if not isinstance(function_name, str) or not function_name.isidentifier():
        raise ValueError("Invalid target function name")
    return FrozenTargetKey(target_source_sha256.lower(), function_name)


def target_key_from_row(row: Mapping[str, Any]) -> FrozenTargetKey:
    if not isinstance(row, Mapping):
        raise ValueError("Invalid frozen row")
    code = row.get("python_source")
    if not isinstance(code, str) or not code.strip():
        raise ValueError("Missing frozen Python source")
    digest = hashlib.sha256(code.encode("utf-8")).hexdigest()
    for field in ("source_sha256", "target_source_sha256"):
        if row.get(field, digest) != digest:
            raise ValueError("Frozen source digest mismatch")
    return frozen_target_key(digest, row.get("function_name"))


def derive_experiment_input_mode(
    source_id: uuid.UUID | None, dataset_id: uuid.UUID | None
) -> ExperimentInputMode:
    if source_id is not None:
        return (
            ExperimentInputMode.PYTHON_SOURCE
            if dataset_id is None
            else ExperimentInputMode.PYTHON_AND_CSV
        )
    if dataset_id is None:
        raise ValueError("A source or dataset is required")
    return ExperimentInputMode.CSV_ONLY


def _legacy_payload(
    snap: ExperimentSnapshot, runs: Sequence[ExperimentSnapshotRun]
) -> dict[str, Any]:
    return {
        "source_id": str(snap.source_id) if snap.source_id is not None else None,
        "source_revision": snap.source_revision,
        "source_sha256": snap.source_sha256,
        "frozen_code": snap.frozen_code,
        "frozen_functions": snap.frozen_functions,
        "dataset_id": str(snap.dataset_id) if snap.dataset_id is not None else None,
        "dataset_revision": snap.dataset_revision,
        "dataset_sha256": snap.dataset_sha256,
        "frozen_rows": snap.frozen_rows,
        "frozen_selected_rows": snap.frozen_selected_rows,
        "frozen_models": snap.frozen_models,
        "frozen_parameters": snap.frozen_parameters,
        "frozen_prompts": snap.frozen_prompts,
        "repeats": snap.repeats,
        "run_hashes": [r.run_hash for r in runs],
    }


def compute_snapshot_hash(
    snap: ExperimentSnapshot,
    runs: Sequence[ExperimentSnapshotRun],
    *,
    version: int = SNAPSHOT_HASH_VERSION,
) -> str:
    mode = derive_experiment_input_mode(snap.source_id, snap.dataset_id)
    ordered = sorted(runs, key=lambda r: r.ordinal)
    payload = _legacy_payload(snap, ordered)
    if version == 1:
        if snap.source_id is None or any(
            getattr(r, "target_source_sha256", None) not in (None, snap.source_sha256)
            for r in ordered
        ):
            raise ValueError("Legacy hashes require a single Python source")
    elif version == SNAPSHOT_HASH_VERSION:
        csv_targets = None
        if mode == ExperimentInputMode.CSV_ONLY:
            if not snap.frozen_rows or not ordered:
                raise ValueError("CSV_ONLY requires frozen rows and runs")
            csv_targets = {target_key_from_row(row) for row in snap.frozen_rows}
        targets = []
        for run in ordered:
            digest = getattr(run, "target_source_sha256", None)
            if digest is None:
                digest = snap.source_sha256
            key = frozen_target_key(digest, run.function_name)
            if csv_targets is not None and key not in csv_targets:
                raise ValueError("Run target missing from frozen rows")
            targets.append(
                {
                    "ordinal": run.ordinal,
                    **key._asdict(),
                    "function_line": run.function_line,
                    "provider": run.provider,
                    "model": run.model,
                    "strategy": run.strategy,
                    "repeat_index": run.repeat_index,
                    "prompt_version": run.prompt_version,
                    "prompt_sha256": run.prompt_sha256,
                    "rendered_prompt_sha256": run.rendered_prompt_sha256,
                }
            )
        payload.update(
            hash_version=version, input_mode=mode, run_count=snap.run_count, targets=targets
        )
    else:
        raise ValueError("Unsupported snapshot hash version")
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def verify_snapshot_hash(
    snap: ExperimentSnapshot,
    runs: Sequence[ExperimentSnapshotRun],
    expected_hash: str | None = None,
) -> bool:
    expected = snap.snapshot_sha256 if expected_hash is None else expected_hash
    if not isinstance(expected, str) or not re.fullmatch("[0-9a-f]{64}", expected):
        return False
    for version in (SNAPSHOT_HASH_VERSION, 1):
        try:
            actual = compute_snapshot_hash(snap, runs, version=version)
        except (TypeError, ValueError):
            continue
        if hmac.compare_digest(expected, actual):
            return True
    return False


def render_target_prompt(
    strategy: str,
    prompt: Mapping[str, Any],
    function: Mapping[str, Any],
    rows: Sequence[dict[str, Any]] | None,
    module: str | None,
) -> RenderedPrompt:
    """Use the same source identity and case selection at freeze and dispatch."""
    fn_digest = function.get("target_source_sha256") or function.get("source_sha256")
    cases = [
        row
        for row in rows or ()
        if row["function_name"] == function["name"]
        and (
            row.get("target_source_sha256")
            or row.get("source_sha256")
            or (fn_digest if module is not None else None)
        )
        == fn_digest
    ]
    return SafePromptRenderer.render(
        strategy=strategy,
        version=prompt["version"],
        template_sha256=prompt["sha256"],
        system_template=prompt.get("system_template"),
        user_template=prompt["user_template"],
        required_variables=list(prompt["required_variables"]),
        context={
            "function_name": function["name"],
            "function_signature": function["signature"],
            "function_code": function["code"],
            "docstring": function["docstring"],
            "module_code": module if module is not None else function["python_source"],
            "csv_cases": canonical_json(cases),
        },
    )
