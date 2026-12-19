"""SRS v1.2 End-to-End Cross-Module Integration & Operational Boundary Suite.

Verifies:
1. Independent CSV_ONLY experiment lifecycle (source_id=None, two rows sharing
   function_name with distinct python_source / target_source_sha256) ->
   USER_CUSTOM prompt bundle finalize -> frozen snapshot -> idempotent generation +
   GenerationAttempt (SENT + rendered_prompt_redacted) -> Execution input-override
   rejection (409 SNAPSHOT_IMMUTABLE) + SANDBOX_DISABLED gate -> 10-metric Appendix D
   evaluation (0.0 vs N/A vs FAILED vs TIMEOUT) -> strategy summary & CSV parity ->
   IntegrityService pass -> BackupService export/restore round-trip -> UC-13
   transactional delete cascading Execution + MetricRecord + AssertionReview +
   artifact_cleanup_outbox.
2. Operational & boundary gates: 1h (3600s) access token TTL, 500/501 AST functions,
   20 MiB CSV boundary, 1000/1001 planned runs, and 90d/30d RetentionService
   idempotency preserving user sources, snapshots, artifacts, and metrics.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.config import Settings, get_settings
from app.core.security import CredentialVault
from app.infrastructure.llm import ProviderId
from app.infrastructure.llm.mock import MockLLMAdapter, MockSuccess
from app.main import app
from app.modules.ai_config.dependencies import get_vault
from app.modules.audit.models import ArtifactCleanupOutbox, AuditEvent
from app.modules.audit.retention import RetentionService
from app.modules.auth.models import AuthSession
from app.modules.datasets.constants import CSV_MAX_REQUEST_BYTES
from app.modules.datasets.models import Dataset
from app.modules.evaluation.models import AssertionReview, MetricRecord
from app.modules.execution import router as execution_router
from app.modules.execution.models import Execution, ExecutionStatus
from app.modules.execution.service import ExecutionWorker
from app.modules.experiments.models import ExperimentSnapshot, ExperimentSnapshotRun
from app.modules.generation import router as generation_router
from app.modules.generation.models import GenerationAttempt, GenerationJob, GenerationRun
from app.modules.generation.service import GenerationExecutionService
from app.modules.sources.models import Source
from tests.integration.conftest import Api, bearer

TEST_FERNET_KEY = base64.urlsafe_b64encode(b"x" * 32).decode()
SYNTHETIC_CREDENTIAL = "".join(("gsk_", "srs_v12_cross_integration_secret_9001"))

USER_CUSTOM_SCHEMA = {
    "type": "object",
    "properties": {"test_module": {"type": "string", "minLength": 1}},
    "required": ["test_module"],
    "additionalProperties": False,
}

APPENDIX_D_10_METRICS = frozenset(
    {
        "structural_validity",
        "syntax_validity",
        "pytest_collection",
        "runtime_pass_rate",
        "line_coverage",
        "branch_coverage",
        "mutation_score",
        "assertion_quality",
        "execution_duration",
        "generation_success_rate",
    }
)


def _set_mtime_utc(path: Path, dt_naive_utc: datetime) -> None:
    epoch = dt_naive_utc.replace(tzinfo=UTC).timestamp()
    os.utime(path, (epoch, epoch))


def _configure_runtime(
    monkeypatch: pytest.MonkeyPatch,
    artifact_dir: Path,
) -> tuple[CredentialVault, Settings, list[uuid.UUID]]:
    artifact_dir.mkdir(parents=True, exist_ok=True)
    vault = CredentialVault(f"k1:{TEST_FERNET_KEY}")
    settings = Settings(artifact_dir=str(artifact_dir))
    app.dependency_overrides[get_vault] = lambda: vault
    app.dependency_overrides[get_settings] = lambda: settings

    enqueued_jobs: list[uuid.UUID] = []

    def _enqueue(job_id: uuid.UUID) -> str:
        enqueued_jobs.append(job_id)
        return f"srs-cross-task-{len(enqueued_jobs)}"

    monkeypatch.setattr(generation_router, "enqueue_generation_job", _enqueue)
    monkeypatch.setattr(
        execution_router,
        "enqueue_execution",
        lambda eid: f"srs-exec-task-{eid}",
    )
    return vault, settings, enqueued_jobs


def _finalize_user_custom_bundle(api: Api, headers: dict[str, str], project_id: str) -> dict:
    res = api.client.post(
        f"/api/v1/projects/{project_id}/prompts/bundles/finalize",
        headers=headers,
        json={
            "strategies": [
                {
                    "strategy": code,
                    "origin": "USER_CUSTOM",
                    "schema_version": "pytest-module/v1",
                    "output_schema": USER_CUSTOM_SCHEMA,
                    "system_template": f"USER_CUSTOM fixture system prompt ({code}) — TBD-04.",
                    "user_template": (
                        f"[{code}] Target {{function_name}} ({{function_signature}})\n"
                        "Code:\n{function_code}\nCases:\n{csv_cases}"
                    ),
                    "review_notes": f"Approved USER_CUSTOM fixture for {code}",
                    "placeholder_verified": True,
                }
                for code in ("L1", "L2", "L3", "L4", "L5")
            ]
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert len(body["versions"]) == 5
    for ver in body["versions"]:
        assert ver["origin"] == "USER_CUSTOM"
        assert ver["schema_version"] == "pytest-module/v1"
        assert ver["output_schema"] == USER_CUSTOM_SCHEMA
        assert ver["tbd04_official_approved"] is False
    readiness = api.client.get(
        f"/api/v1/projects/{project_id}/prompts/readiness",
        headers=headers,
    )
    assert readiness.status_code == 200
    assert readiness.json()["all_approved"] is True
    assert readiness.json()["tbd04_official_approved"] is False
    return body


def test_csv_only_full_pipeline_immutability_10_metrics_backup_and_uc13_delete(
    api: Api,
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    artifact_dir = tmp_path / "artifacts"
    vault, settings, enqueued_jobs = _configure_runtime(monkeypatch, artifact_dir)

    tokens = api.register_and_login("srs-v12-csv-only@example.com")
    assert tokens["expires_in"] == 3600
    hdr = bearer(tokens)

    proj = api.client.post(
        "/api/v1/projects",
        headers=hdr,
        json={"name": "SRS v1.2 CSV_ONLY Cross Lab", "description": "Independent CSV_ONLY pipeline"},
    )
    assert proj.status_code == 201
    project_id = proj.json()["id"]
    project_uuid = uuid.UUID(project_id)

    # 1. Independent CSV_ONLY dataset: two rows with same function_name ("compute")
    #    but distinct python_source / target_source_sha256
    code_variant_a = "def compute(x: int) -> int:\n    return x + 1\n"
    code_variant_b = "def compute(x: int) -> int:\n    if x < 0:\n        return 0\n    return x * 2\n"
    sha_a = hashlib.sha256(code_variant_a.encode("utf-8")).hexdigest()
    sha_b = hashlib.sha256(code_variant_b.encode("utf-8")).hexdigest()
    assert sha_a != sha_b

    csv_buf = io.StringIO()
    writer = csv.writer(csv_buf, lineterminator="\r\n")
    writer.writerow(["TaskID", "FnName", "PyCode", "InputJSON", "ExpectedJSON"])
    writer.writerow(["CSV-01", "compute", code_variant_a, "[4]", "5"])
    writer.writerow(["CSV-02", "compute", code_variant_b, "[4]", "8"])
    csv_bytes = csv_buf.getvalue().encode("utf-8")

    mapping = json.dumps(
        {
            "task_id": "TaskID",
            "function_name": "FnName",
            "python_source": "PyCode",
            "input_data": "InputJSON",
            "expected_output": "ExpectedJSON",
        }
    )
    ds_imp = api.client.post(
        f"/api/v1/projects/{project_id}/datasets/import",
        headers={**hdr, "Content-Type": "text/csv; charset=utf-8"},
        params={"mapping": mapping},
        content=csv_bytes,
    )
    assert ds_imp.status_code == 201, ds_imp.text
    dataset_id = ds_imp.json()["dataset_id"]
    selected_row_numbers = [
        r["row_number"] for r in ds_imp.json()["rows"] if r["status"] == "valid"
    ]
    assert len(selected_row_numbers) == 2

    ds_sel = api.client.post(
        f"/api/v1/projects/{project_id}/datasets/{dataset_id}/selection",
        headers=hdr,
        json={"row_numbers": selected_row_numbers},
    )
    assert ds_sel.status_code == 200, ds_sel.text
    dataset_rev = ds_sel.json()["revision"]

    # 2. Configure provider credential & finalize USER_CUSTOM L1-L5 prompt bundle
    cred_res = api.client.put(
        f"/api/v1/projects/{project_id}/ai-configs/groq",
        headers=hdr,
        json={
            "api_key": SYNTHETIC_CREDENTIAL,
            "default_model": "llama-3.3-70b-versatile",
        },
    )
    assert cred_res.status_code == 200
    assert SYNTHETIC_CREDENTIAL not in cred_res.text

    _finalize_user_custom_bundle(api, hdr, project_id)

    # 3. Validate, create, and freeze CSV_ONLY experiment (source_id=None)
    exp_cfg = {
        "source_id": None,
        "source_revision": None,
        "dataset_id": dataset_id,
        "dataset_revision": dataset_rev,
        "selected_rows": selected_row_numbers,
        "function_names": ["compute"],
        "models": [{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
        "strategies": ["L1", "L2"],
        "repeats": 1,
        "parameters": {"temperature": 0.0, "max_tokens": 512, "top_p": 1.0, "timeout_seconds": 30.0},
    }
    val_res = api.client.post(
        f"/api/v1/projects/{project_id}/experiments/validate",
        headers=hdr,
        json=exp_cfg,
    )
    assert val_res.status_code == 200, val_res.text
    assert val_res.json()["can_freeze"] is True
    assert val_res.json()["run_count"] == 4  # 2 distinct target_source_sha256 * 2 strategies

    exp_res = api.client.post(
        f"/api/v1/projects/{project_id}/experiments",
        headers=hdr,
        json={"name": "CSV_ONLY Compute Matrix", "config": exp_cfg},
    )
    assert exp_res.status_code == 201
    experiment_id = exp_res.json()["id"]

    snap_res = api.client.post(
        f"/api/v1/projects/{project_id}/experiments/{experiment_id}/snapshots",
        headers=hdr,
    )
    assert snap_res.status_code == 201, snap_res.text
    snap = snap_res.json()
    snapshot_id = snap["id"]
    assert snap["input_mode"] == "CSV_ONLY"
    assert snap["source_id"] is None
    assert snap["source_revision"] is None
    assert snap["source_sha256"] is None
    assert snap["frozen_code"] is None
    assert snap["run_count"] == 4
    assert {r["target_source_sha256"] for r in snap["runs"]} == {sha_a, sha_b}
    assert snap["frozen_prompts"]["L1"]["origin"] == "USER_CUSTOM"
    assert snap["frozen_prompts"]["L1"]["schema_version"] == "pytest-module/v1"

    # 4. Idempotent generation + GenerationAttempt (SENT + rendered_prompt_redacted)
    gen_1 = api.client.post(
        f"/api/v1/projects/{project_id}/generation",
        headers=hdr,
        json={"snapshot_id": snapshot_id, "request_id": "req-csv-only-idempotent"},
    )
    gen_2 = api.client.post(
        f"/api/v1/projects/{project_id}/generation",
        headers=hdr,
        json={"snapshot_id": snapshot_id, "request_id": "req-csv-only-idempotent"},
    )
    assert gen_1.status_code == 202 and gen_2.status_code == 202
    assert gen_1.json()["job_id"] == gen_2.json()["job_id"]
    assert len(enqueued_jobs) == 1
    job_id = uuid.UUID(gen_1.json()["job_id"])

    generated_test_code = (
        "def test_compute_case():\n"
        "    assert compute(4) >= 5\n"
        "    assert True\n"
    )
    adapter = MockLLMAdapter(
        ProviderId.GROQ,
        steps=[MockSuccess(content=json.dumps({"test_module": generated_test_code}))] * 4,
    )
    with Session(engine) as db:
        finished = GenerationExecutionService(
            db,
            vault=vault,
            registry=MockLLMAdapter.build_registry(adapter),
            settings=settings,
        ).execute_job(job_id)
        assert finished.status == "COMPLETED"

    gen_dash = api.client.get(f"/api/v1/projects/{project_id}/generation", headers=hdr)
    assert gen_dash.status_code == 200
    assert SYNTHETIC_CREDENTIAL not in gen_dash.text
    runs = list(gen_dash.json()["runs"])
    assert len(runs) == 4
    planned_by_key = {
        (r["target_source_sha256"], r["strategy"]): r for r in snap["runs"]
    }

    with Session(engine) as db:
        for run_item in runs:
            rid = uuid.UUID(run_item["id"])
            planned = planned_by_key[(run_item["target_source_sha256"], run_item["strategy"])]
            assert run_item["target_source_sha256"] == planned["target_source_sha256"]
            attempts = list(
                db.scalars(select(GenerationAttempt).where(GenerationAttempt.run_id == rid))
            )
            assert len(attempts) == 1
            att = attempts[0]
            assert att.dispatch_state == "SENT"
            assert att.rendered_prompt_redacted is not None
            assert SYNTHETIC_CREDENTIAL not in json.dumps(att.rendered_prompt_redacted)
            assert att.rendered_prompt_sha256 == planned["rendered_prompt_sha256"]

    # 5. Execution input-override rejection (409 SNAPSHOT_IMMUTABLE) & SANDBOX_DISABLED gate
    other_src = api.client.post(
        f"/api/v1/projects/{project_id}/sources",
        headers=hdr,
        json={"code": "def compute(x: int) -> int:\n    return 999\n"},
    )
    assert other_src.status_code == 201
    other_source_id = other_src.json()["source_id"]

    other_ds = api.client.post(
        f"/api/v1/projects/{project_id}/datasets",
        headers=hdr,
        json={
            "rows": [
                {
                    "row_number": 2,
                    "task_id": "OVR-1",
                    "function_name": "compute",
                    "input_data": "[1]",
                    "expected_output": "999",
                }
            ]
        },
    )
    assert other_ds.status_code == 201
    other_dataset_id = other_ds.json()["dataset_id"]

    first_run_id = runs[0]["id"]
    for override_payload in (
        {"generation_run_id": first_run_id, "source_id": other_source_id},
        {"generation_run_id": first_run_id, "dataset_id": other_dataset_id},
    ):
        ovr_res = api.client.post(
            f"/api/v1/projects/{project_id}/executions",
            headers=hdr,
            json=override_payload,
        )
        assert ovr_res.status_code == 409, ovr_res.text
        assert ovr_res.json()["detail"]["code"] == "SNAPSHOT_IMMUTABLE"

    # Public execution endpoint stays fail-closed under SANDBOX_DISABLED (worker marks BLOCKED)
    sandbox_res = api.client.post(
        f"/api/v1/projects/{project_id}/executions",
        headers=hdr,
        json={"generation_run_id": first_run_id},
    )
    assert sandbox_res.status_code == 201, sandbox_res.text
    assert sandbox_res.json()["oracle"]["rows"][0]["source"] == "DATASET_UNVERIFIED"
    assert sandbox_res.json()["oracle"]["rows"][0]["is_ground_truth"] is False
    blocked_exec_id = uuid.UUID(sandbox_res.json()["id"])
    with Session(engine) as db:
        ExecutionWorker(db, settings=settings).run(blocked_exec_id)
        blocked_row = db.get(Execution, blocked_exec_id)
        assert blocked_row is not None and blocked_row.status == "BLOCKED"

    # 6. 10-Metric Evaluation: SANDBOX_DISABLED N/A vs 0.0 vs non-zero vs FAILED vs TIMEOUT
    # Group runs by (target_source_sha256, strategy)
    run_map = {(r["target_source_sha256"], r["strategy"]): r for r in runs}
    r_a_l1 = run_map[(sha_a, "L1")]
    r_a_l2 = run_map[(sha_a, "L2")]
    r_b_l1 = run_map[(sha_b, "L1")]
    r_b_l2 = run_map[(sha_b, "L2")]

    # First evaluate r_a_l1 before Execution -> static validity MEASURED, 8 others N/A
    eval_unexec = api.client.post(
        f"/api/v1/projects/{project_id}/evaluations/runs/{r_a_l1['id']}/evaluate",
        headers=hdr,
        json={},
    )
    assert eval_unexec.status_code == 200
    unexec_m = {m["metric_name"]: m for m in eval_unexec.json()["metric_records"]}
    assert set(unexec_m.keys()) == APPENDIX_D_10_METRICS
    assert unexec_m["structural_validity"]["numeric_value"] == 100.0
    assert unexec_m["syntax_validity"]["numeric_value"] == 100.0
    for na_key in APPENDIX_D_10_METRICS - {"structural_validity", "syntax_validity"}:
        assert unexec_m[na_key]["state"] == "N/A"
        assert unexec_m[na_key]["numeric_value"] is None

    # Rubric reviews: r_a_l1 -> 0.0% (2 TRIVIAL/WEAK), r_a_l2 -> 50.0% (1 EFFECTIVE, 1 TRIVIAL)
    assert (
        api.client.put(
            f"/api/v1/projects/{project_id}/evaluations/runs/{r_a_l1['id']}/assertion-reviews",
            headers=hdr,
            json={
                "reviews": [
                    {"assertion_id": "AST-01", "rubric_label": "WEAK"},
                    {"assertion_id": "AST-02", "rubric_label": "TRIVIAL"},
                ]
            },
        ).status_code
        == 200
    )
    assert (
        api.client.put(
            f"/api/v1/projects/{project_id}/evaluations/runs/{r_a_l2['id']}/assertion-reviews",
            headers=hdr,
            json={
                "reviews": [
                    {"assertion_id": "AST-01", "rubric_label": "EFFECTIVE"},
                    {"assertion_id": "AST-02", "rubric_label": "TRIVIAL"},
                ]
            },
        ).status_code
        == 200
    )

    now = utcnow()
    exec_zero_id = uuid.uuid4()
    exec_pos_id = uuid.uuid4()
    exec_fail_id = uuid.uuid4()
    exec_time_id = uuid.uuid4()

    with Session(engine) as db:
        db.add_all(
            [
                # r_a_l1: exact 0.0% pass rate, 0.0% line coverage, 0.0% mutation, N/A branch (0 branches)
                Execution(
                    id=exec_zero_id,
                    project_id=project_uuid,
                    generation_run_id=uuid.UUID(r_a_l1["id"]),
                    suite_name="CSV Zero Suite",
                    source_sha256=sha_a,
                    artifact_sha256=r_a_l1["artifact_sha256"],
                    status="COMPLETED",
                    duration_ms=200,
                    total_cases=1,
                    passed_cases=0,
                    failed_cases=1,
                    measurement_evidence={
                        "verified": True,
                        "source_sha256": sha_a,
                        "artifact_sha256": r_a_l1["artifact_sha256"],
                        "runner": {"status": "COMPLETED", "duration_ms": 200, "exit_code": 1},
                        "collection": {
                            "status": "COMPLETED",
                            "collection_passed": True,
                            "collected_count": 1,
                        },
                        "runtime": {
                            "status": "COMPLETED",
                            "passed": 0,
                            "failed": 1,
                            "error": 0,
                            "skipped": 0,
                            "timeout": 0,
                        },
                        "coverage": {
                            "runner_status": "COMPLETED",
                            "trace": {
                                "covered_lines": 0,
                                "total_lines": 2,
                                "covered_ranges": [],
                                "missed_ranges": ["L1-L2"],
                                "covered_branches": 0,
                                "total_branches": 0,
                                "missing_arcs": [],
                            },
                        },
                        "mutation": {
                            "runner_status": "COMPLETED",
                            "baseline_passed": True,
                            "mutants": [
                                {
                                    "id": "M1",
                                    "operator": "AOR",
                                    "line": 2,
                                    "original": "x + 1",
                                    "mutated": "x - 1",
                                    "status": "SURVIVED",
                                }
                            ],
                        },
                    },
                    created_at=now,
                    updated_at=now,
                    completed_at=now,
                ),
                # r_a_l2: 100.0% pass rate, 100.0% line coverage, 100.0% mutation
                Execution(
                    id=exec_pos_id,
                    project_id=project_uuid,
                    generation_run_id=uuid.UUID(r_a_l2["id"]),
                    suite_name="CSV Positive Suite",
                    source_sha256=sha_a,
                    artifact_sha256=r_a_l2["artifact_sha256"],
                    status="COMPLETED",
                    duration_ms=400,
                    total_cases=1,
                    passed_cases=1,
                    failed_cases=0,
                    measurement_evidence={
                        "verified": True,
                        "source_sha256": sha_a,
                        "artifact_sha256": r_a_l2["artifact_sha256"],
                        "runner": {"status": "COMPLETED", "duration_ms": 400, "exit_code": 0},
                        "collection": {
                            "status": "COMPLETED",
                            "collection_passed": True,
                            "collected_count": 1,
                        },
                        "runtime": {
                            "status": "COMPLETED",
                            "passed": 1,
                            "failed": 0,
                            "error": 0,
                            "skipped": 0,
                            "timeout": 0,
                        },
                        "coverage": {
                            "runner_status": "COMPLETED",
                            "trace": {
                                "covered_lines": 2,
                                "total_lines": 2,
                                "covered_ranges": ["L1-L2"],
                                "missed_ranges": [],
                                "covered_branches": 2,
                                "total_branches": 2,
                                "missing_arcs": [],
                            },
                        },
                        "mutation": {
                            "runner_status": "COMPLETED",
                            "baseline_passed": True,
                            "mutants": [
                                {
                                    "id": "M1",
                                    "operator": "AOR",
                                    "line": 2,
                                    "original": "x + 1",
                                    "mutated": "x - 1",
                                    "status": "KILLED",
                                }
                            ],
                        },
                    },
                    created_at=now,
                    updated_at=now,
                    completed_at=now,
                ),
                # r_b_l1: runner FAILED
                Execution(
                    id=exec_fail_id,
                    project_id=project_uuid,
                    generation_run_id=uuid.UUID(r_b_l1["id"]),
                    suite_name="CSV Failed Suite",
                    source_sha256=sha_b,
                    artifact_sha256=r_b_l1["artifact_sha256"],
                    status="FAILED",
                    duration_ms=80,
                    total_cases=1,
                    passed_cases=0,
                    failed_cases=1,
                    measurement_evidence={
                        "verified": True,
                        "source_sha256": sha_b,
                        "artifact_sha256": r_b_l1["artifact_sha256"],
                        "runner": {
                            "status": "FAILED",
                            "duration_ms": 80,
                            "error_message": "Runner crashed",
                        },
                        "collection": {
                            "status": "COMPLETED",
                            "collection_passed": False,
                            "collected_count": 0,
                        },
                        "runtime": {
                            "status": "FAILED",
                            "passed": 0,
                            "failed": 0,
                            "error": 0,
                            "error_message": "Runtime failed",
                        },
                        "coverage": {
                            "runner_status": "FAILED",
                            "error_message": "Coverage failed",
                        },
                        "mutation": {
                            "runner_status": "FAILED",
                            "baseline_passed": False,
                            "error_message": "Mutation failed",
                            "mutants": [],
                        },
                    },
                    created_at=now,
                    updated_at=now,
                    completed_at=now,
                ),
                # r_b_l2: runner TIMEOUT
                Execution(
                    id=exec_time_id,
                    project_id=project_uuid,
                    generation_run_id=uuid.UUID(r_b_l2["id"]),
                    suite_name="CSV Timeout Suite",
                    source_sha256=sha_b,
                    artifact_sha256=r_b_l2["artifact_sha256"],
                    status="TIMEOUT",
                    duration_ms=30000,
                    total_cases=1,
                    passed_cases=0,
                    failed_cases=0,
                    timeout_cases=1,
                    measurement_evidence={
                        "verified": True,
                        "source_sha256": sha_b,
                        "artifact_sha256": r_b_l2["artifact_sha256"],
                        "runner": {
                            "status": "TIMEOUT",
                            "duration_ms": 30000,
                            "error_message": "Runner timed out",
                        },
                        "collection": {
                            "status": "COMPLETED",
                            "collection_passed": True,
                            "collected_count": 1,
                        },
                        "runtime": {
                            "status": "TIMEOUT",
                            "passed": 0,
                            "failed": 0,
                            "error": 0,
                            "timeout": 1,
                            "error_message": "Runtime timed out",
                        },
                        "coverage": {
                            "runner_status": "TIMEOUT",
                            "error_message": "Coverage timed out",
                        },
                        "mutation": {
                            "runner_status": "TIMEOUT",
                            "baseline_passed": False,
                            "error_message": "Mutation timed out",
                            "mutants": [],
                        },
                    },
                    created_at=now,
                    updated_at=now,
                    completed_at=now,
                ),
            ]
        )
        db.commit()

    eval_zero = api.client.post(
        f"/api/v1/projects/{project_id}/evaluations/runs/{r_a_l1['id']}/evaluate",
        headers=hdr,
        json={"execution_id": str(exec_zero_id)},
    )
    assert eval_zero.status_code == 200
    mz = {m["metric_name"]: m for m in eval_zero.json()["metric_records"]}
    assert set(mz.keys()) == APPENDIX_D_10_METRICS
    assert mz["runtime_pass_rate"]["state"] == "MEASURED" and mz["runtime_pass_rate"]["numeric_value"] == 0.0
    assert mz["line_coverage"]["state"] == "MEASURED" and mz["line_coverage"]["numeric_value"] == 0.0
    assert mz["branch_coverage"]["state"] == "N/A" and mz["branch_coverage"]["numeric_value"] is None
    assert mz["mutation_score"]["state"] == "MEASURED" and mz["mutation_score"]["numeric_value"] == 0.0
    assert mz["assertion_quality"]["state"] == "MEASURED" and mz["assertion_quality"]["numeric_value"] == 0.0

    eval_pos = api.client.post(
        f"/api/v1/projects/{project_id}/evaluations/runs/{r_a_l2['id']}/evaluate",
        headers=hdr,
        json={"execution_id": str(exec_pos_id)},
    )
    assert eval_pos.status_code == 200
    mp = {m["metric_name"]: m for m in eval_pos.json()["metric_records"]}
    assert mp["runtime_pass_rate"]["numeric_value"] == 100.0
    assert mp["line_coverage"]["numeric_value"] == 100.0
    assert mp["branch_coverage"]["numeric_value"] == 100.0
    assert mp["mutation_score"]["numeric_value"] == 100.0
    assert mp["assertion_quality"]["numeric_value"] == 50.0
    assert mp["execution_duration"]["numeric_value"] == 0.4

    eval_fail = api.client.post(
        f"/api/v1/projects/{project_id}/evaluations/runs/{r_b_l1['id']}/evaluate",
        headers=hdr,
        json={"execution_id": str(exec_fail_id)},
    )
    assert eval_fail.status_code == 200
    mf = {m["metric_name"]: m for m in eval_fail.json()["metric_records"]}
    assert mf["line_coverage"]["state"] == "FAILED"
    assert mf["mutation_score"]["state"] == "FAILED"

    eval_time = api.client.post(
        f"/api/v1/projects/{project_id}/evaluations/runs/{r_b_l2['id']}/evaluate",
        headers=hdr,
        json={"execution_id": str(exec_time_id)},
    )
    assert eval_time.status_code == 200
    mt = {m["metric_name"]: m for m in eval_time.json()["metric_records"]}
    assert mt["pytest_collection"]["numeric_value"] == 100.0
    assert mt["line_coverage"]["state"] == "TIMEOUT"
    assert mt["mutation_score"]["state"] == "TIMEOUT"
    assert mt["runtime_pass_rate"]["state"] == "N/A"

    snap_gs = api.client.post(
        f"/api/v1/projects/{project_id}/evaluations/snapshots/{snapshot_id}/generation-success",
        headers=hdr,
    )
    assert snap_gs.status_code == 200
    assert snap_gs.json()["dispatched_runs"] == 4
    assert snap_gs.json()["valid_runs"] == 3
    assert snap_gs.json()["metric"]["state"] == "MEASURED"
    assert snap_gs.json()["metric"]["numeric_value"] == 75.0

    # 7. Strategy summary & CSV parity: distinct target_source_sha256 for "compute" -> INCOMPARABLE
    strat_sum = api.client.get(
        f"/api/v1/projects/{project_id}/reports/strategy-summary",
        headers=hdr,
    )
    assert strat_sum.status_code == 200
    [group] = strat_sum.json()["groups"]
    assert group["status"] == "INCOMPARABLE"
    assert any("target_source_sha256" in reason for reason in group["reasons"])

    comp_csv = api.client.get(
        f"/api/v1/projects/{project_id}/reports/exports/strategy-comparison.csv",
        headers=hdr,
    )
    assert comp_csv.status_code == 200
    comp_rows = list(csv.DictReader(io.StringIO(comp_csv.text)))
    assert {r["comparability_status"] for r in comp_rows} == {"INCOMPARABLE"}
    assert all(r["avg_coverage"] == "" for r in comp_rows)

    results_res = api.client.get(
        f"/api/v1/projects/{project_id}/reports/results",
        params={"strategy": "L1"},
        headers=hdr,
    )
    history_res = api.client.get(
        f"/api/v1/projects/{project_id}/reports/history",
        params={"strategy": "L1"},
        headers=hdr,
    )
    runs_csv_res = api.client.get(
        f"/api/v1/projects/{project_id}/reports/exports/runs.csv",
        params={"strategy": "L1"},
        headers=hdr,
    )
    assert results_res.status_code == 200
    assert results_res.json()["summary"]["total_runs"] == 2
    assert all(r["input_mode"] == "CSV_ONLY" for r in results_res.json()["runs"])
    runs_csv_rows = {r["run_id"]: r for r in csv.DictReader(io.StringIO(runs_csv_res.text))}
    assert (
        {r["id"] for r in results_res.json()["runs"]}
        == {r["run_id"] for r in history_res.json()}
        == set(runs_csv_rows.keys())
    )
    assert runs_csv_rows[r_a_l1["id"]]["line_coverage"] == "0.0"
    assert runs_csv_rows[r_b_l1["id"]]["line_coverage"] == "FAILED"

    # 8. IntegrityService pass & BackupService CSV_ONLY export/restore round-trip
    integ = api.client.get(f"/api/v1/projects/{project_id}/audit/integrity", headers=hdr)
    assert integ.status_code == 200
    assert integ.json()["ok"] is True
    assert integ.json()["violations"] == []
    assert integ.json()["checked_artifacts"] == 4

    backup_res = api.client.post(
        f"/api/v1/projects/{project_id}/audit/backup-export",
        headers=hdr,
    )
    assert backup_res.status_code == 200
    assert SYNTHETIC_CREDENTIAL not in backup_res.text
    bundle = backup_res.json()
    assert bundle["snapshots"][0]["source_id"] is None

    restore_res = api.client.post(
        "/api/v1/audit/backup-restore",
        headers=hdr,
        json=bundle,
    )
    assert restore_res.status_code == 201, restore_res.text
    restored_id = restore_res.json()["project_id"]
    restored_integ = api.client.get(
        f"/api/v1/projects/{restored_id}/audit/integrity",
        headers=hdr,
    )
    assert restored_integ.status_code == 200
    assert restored_integ.json()["ok"] is True

    # 9. UC-13 transactional delete: active execution guard (409) + full cascade + outbox
    with Session(engine) as db:
        exe_row = db.get(Execution, exec_zero_id)
        assert exe_row is not None
        exe_row.status = "RUNNING"
        db.commit()

    blocked_del = api.client.delete(
        f"/api/v1/projects/{project_id}/reports/runs/{r_a_l1['id']}",
        headers=hdr,
    )
    assert blocked_del.status_code == 409
    assert blocked_del.json()["detail"]["code"] == "RUN_INVALID_STATE"

    with Session(engine) as db:
        exe_row = db.get(Execution, exec_zero_id)
        assert exe_row is not None
        exe_row.status = "COMPLETED"
        db.commit()

    del_res = api.client.delete(
        f"/api/v1/projects/{project_id}/reports/runs/{r_a_l1['id']}",
        headers=hdr,
    )
    assert del_res.status_code == 200
    assert del_res.json()["total_runs"] == 3

    with Session(engine) as db:
        deleted_uuid = uuid.UUID(r_a_l1["id"])
        assert db.get(GenerationRun, deleted_uuid) is None
        assert db.scalar(select(Execution).where(Execution.generation_run_id == deleted_uuid)) is None
        assert db.scalar(select(MetricRecord).where(MetricRecord.run_id == deleted_uuid)) is None
        assert db.scalar(select(AssertionReview).where(AssertionReview.run_id == deleted_uuid)) is None
        # Snapshot-level generation_success_rate aggregate invalidated on member run delete
        assert (
            db.scalar(
                select(MetricRecord).where(
                    MetricRecord.snapshot_id == uuid.UUID(snapshot_id),
                    MetricRecord.run_id.is_(None),
                )
            )
            is None
        )
        outbox = db.scalar(
            select(ArtifactCleanupOutbox).where(ArtifactCleanupOutbox.run_id == deleted_uuid)
        )
        assert outbox is not None
        assert outbox.relpath.endswith(f"{r_a_l1['id']}.py")


def test_srs_v1_2_operational_boundaries_and_retention_idempotency(
    api: Api,
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    artifact_dir = tmp_path / "artifacts"
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    _configure_runtime(monkeypatch, artifact_dir)

    # 1. 1h (3600s) access token TTL on login and refresh
    before_login = utcnow()
    tokens = api.register_and_login("srs-boundaries@example.com")
    after_login = utcnow()
    assert tokens["expires_in"] == 3600
    with Session(engine) as db:
        auth_sess = db.scalar(select(AuthSession))
        assert auth_sess is not None
        min_ttl = (auth_sess.access_expires_at - after_login).total_seconds()
        max_ttl = (auth_sess.access_expires_at - before_login).total_seconds()
        assert 3595.0 <= min_ttl <= max_ttl <= 3605.0

    refreshed = api.client.post(
        "/api/v1/auth/refresh",
        json={"token": tokens["refresh_token"]},
    )
    assert refreshed.status_code == 200
    assert refreshed.json()["expires_in"] == 3600
    hdr = bearer(refreshed.json())

    proj = api.client.post(
        "/api/v1/projects",
        headers=hdr,
        json={"name": "SRS Boundary & Retention Project"},
    )
    assert proj.status_code == 201
    project_id = proj.json()["id"]
    project_uuid = uuid.UUID(project_id)

    # 2. 500 vs 501 AST functions boundary
    code_500 = "".join(f"def fn_{i:03d}(x: int) -> int:\n    return x + {i}\n\n" for i in range(500))
    src_500 = api.client.post(
        f"/api/v1/projects/{project_id}/sources",
        headers=hdr,
        json={"code": code_500},
    )
    assert src_500.status_code == 201, src_500.text
    assert len(src_500.json()["functions"]) == 500
    assert src_500.json()["origin"] == "PASTE"
    assert src_500.json()["functions"][0]["signature"] == "fn_000(x: int) -> int"
    source_500_id = src_500.json()["source_id"]

    code_501 = code_500 + "def fn_500(x: int) -> int:\n    return x\n"
    src_501 = api.client.post(
        f"/api/v1/projects/{project_id}/sources",
        headers=hdr,
        json={"code": code_501},
    )
    assert src_501.status_code == 422
    assert src_501.json()["detail"]["code"] == "INPUT_INVALID"

    # 3. 20 MiB CSV boundary (exact 20 MiB accepted, 20 MiB + 1 byte -> 413 CSV_SCHEMA)
    assert CSV_MAX_REQUEST_BYTES == 20 * 1024 * 1024
    csv_header = b"FunctionName,Note\n"
    row_prefix = b"fn_000,"
    filler_len = CSV_MAX_REQUEST_BYTES - len(csv_header) - len(row_prefix) - 1
    exact_20mib_csv = csv_header + row_prefix + (b"a" * filler_len) + b"\n"
    assert len(exact_20mib_csv) == CSV_MAX_REQUEST_BYTES

    ds_20m = api.client.post(
        f"/api/v1/projects/{project_id}/datasets/import",
        headers={**hdr, "Content-Type": "text/csv; charset=utf-8"},
        params={"mapping": json.dumps({"function_name": "FunctionName"})},
        content=exact_20mib_csv,
    )
    assert ds_20m.status_code == 201, ds_20m.text

    ds_over = api.client.post(
        f"/api/v1/projects/{project_id}/datasets/import",
        headers={**hdr, "Content-Type": "text/csv; charset=utf-8"},
        params={"mapping": json.dumps({"function_name": "FunctionName"})},
        content=exact_20mib_csv + b"x",
    )
    assert ds_over.status_code == 413
    assert ds_over.json()["detail"]["code"] == "CSV_SCHEMA"

    # 4. 1000 vs 1001 planned runs boundary
    assert (
        api.client.put(
            f"/api/v1/projects/{project_id}/ai-configs/groq",
            headers=hdr,
            json={"api_key": SYNTHETIC_CREDENTIAL, "default_model": "llama-3.3-70b-versatile"},
        ).status_code
        == 200
    )
    _finalize_user_custom_bundle(api, hdr, project_id)

    # 200 functions * 5 strategies * 1 repeat = 1000 planned runs -> accepted
    val_1000 = api.client.post(
        f"/api/v1/projects/{project_id}/experiments/validate",
        headers=hdr,
        json={
            "source_id": source_500_id,
            "source_revision": 1,
            "function_names": [f"fn_{i:03d}" for i in range(200)],
            "models": [{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
            "strategies": ["L1", "L2", "L3", "L4", "L5"],
            "repeats": 1,
        },
    )
    assert val_1000.status_code == 200, val_1000.text
    assert val_1000.json()["can_freeze"] is True
    assert val_1000.json()["run_count"] == 1000

    # 143 functions * 1 strategy * 7 repeats = 1001 planned runs -> rejected (EXPERIMENT_RUN_LIMIT)
    val_1001 = api.client.post(
        f"/api/v1/projects/{project_id}/experiments/validate",
        headers=hdr,
        json={
            "source_id": source_500_id,
            "source_revision": 1,
            "function_names": [f"fn_{i:03d}" for i in range(143)],
            "models": [{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
            "strategies": ["L1"],
            "repeats": 7,
        },
    )
    assert val_1001.status_code == 422
    assert val_1001.json()["detail"]["code"] == "EXPERIMENT_RUN_LIMIT"

    # 5. 90d audit/execution-log & 30d backup RetentionService idempotency preserving user data
    exp_small = api.client.post(
        f"/api/v1/projects/{project_id}/experiments",
        headers=hdr,
        json={
            "name": "Retention Survival Exp",
            "config": {
                "source_id": source_500_id,
                "source_revision": 1,
                "function_names": ["fn_000"],
                "models": [{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
                "strategies": ["L1"],
                "repeats": 1,
            },
        },
    )
    assert exp_small.status_code == 201
    snap_small = api.client.post(
        f"/api/v1/projects/{project_id}/experiments/{exp_small.json()['id']}/snapshots",
        headers=hdr,
    )
    assert snap_small.status_code == 201
    snap_small_uuid = uuid.UUID(snap_small.json()["id"])

    fixed_now = utcnow()
    old_91d = fixed_now - timedelta(days=91)
    fresh_89d = fixed_now - timedelta(days=89)
    ancient_150d = fixed_now - timedelta(days=150)

    old_backup = backup_dir / "backup-31d.json"
    old_backup.write_text('{"schema_version":"1.0"}', encoding="utf-8")
    _set_mtime_utc(old_backup, fixed_now - timedelta(days=31))

    fresh_backup = backup_dir / "backup-29d.json"
    fresh_backup.write_text('{"schema_version":"1.0"}', encoding="utf-8")
    _set_mtime_utc(fresh_backup, fixed_now - timedelta(days=29))

    user_art = artifact_dir / project_id / "ancient" / "preserved.py"
    user_art.parent.mkdir(parents=True, exist_ok=True)
    user_art.write_text("def test_fn_000():\n    assert fn_000(1) == 1\n", encoding="utf-8")
    _set_mtime_utc(user_art, ancient_150d)

    ev_old_id = uuid.uuid4()
    ev_fresh_id = uuid.uuid4()
    exec_old_id = uuid.uuid4()
    exec_fresh_id = uuid.uuid4()
    metric_id = uuid.uuid4()

    with Session(engine) as db:
        owner_id = db.scalar(select(AuthSession.user_id))
        assert owner_id is not None
        srun_small = db.scalar(
            select(ExperimentSnapshotRun).where(
                ExperimentSnapshotRun.snapshot_id == snap_small_uuid
            )
        )
        assert srun_small is not None
        ret_job = GenerationJob(
            id=uuid.uuid4(),
            project_id=project_uuid,
            snapshot_id=snap_small_uuid,
            request_id="req-retention-ancient",
            status="COMPLETED",
            created_at=ancient_150d,
            updated_at=ancient_150d,
        )
        ret_run_id = uuid.uuid4()
        ret_run = GenerationRun(
            id=ret_run_id,
            job_id=ret_job.id,
            project_id=project_uuid,
            snapshot_id=snap_small_uuid,
            snapshot_run_id=srun_small.id,
            ordinal=1,
            function_name="fn_000",
            provider="groq",
            model="llama-3.3-70b-versatile",
            strategy="L1",
            repeat_index=1,
            status="COMPLETED",
            attempt_count=1,
            generated_code="def test_fn_000():\n    assert fn_000(1) == 1\n",
            parsed_code="def test_fn_000():\n    assert fn_000(1) == 1\n",
            created_at=ancient_150d,
            updated_at=ancient_150d,
        )
        db.add_all([ret_job, ret_run])
        db.flush()
        db.add_all(
            [
                AuditEvent(
                    id=ev_old_id,
                    user_id=owner_id,
                    action="project.updated",
                    resource_id=project_uuid,
                    created_at=old_91d,
                ),
                AuditEvent(
                    id=ev_fresh_id,
                    user_id=owner_id,
                    action="project.updated",
                    resource_id=project_uuid,
                    created_at=fresh_89d,
                ),
                Execution(
                    id=exec_old_id,
                    project_id=project_uuid,
                    generation_run_id=ret_run_id,
                    suite_name="91d Terminal Suite",
                    status=ExecutionStatus.COMPLETED.value,
                    logs=[{"stream": "stdout", "message": "old runner log"}],
                    created_at=old_91d,
                    updated_at=old_91d,
                    completed_at=old_91d,
                ),
                Execution(
                    id=exec_fresh_id,
                    project_id=project_uuid,
                    generation_run_id=ret_run_id,
                    suite_name="89d Terminal Suite",
                    status=ExecutionStatus.COMPLETED.value,
                    logs=[{"stream": "stdout", "message": "fresh runner log"}],
                    created_at=fresh_89d,
                    updated_at=fresh_89d,
                    completed_at=fresh_89d,
                ),
            ]
        )
        db.flush()
        db.add(
            MetricRecord(
                id=metric_id,
                project_id=project_uuid,
                snapshot_id=snap_small_uuid,
                run_id=ret_run_id,
                execution_id=exec_old_id,
                evaluation_key="ancient-batch",
                metric_name="line_coverage",
                state="MEASURED",
                numeric_value=0.0,
                numerator=0,
                denominator=2,
                source_sha256=src_500.json()["sha256"],
                details={"unit": "percent"},
                provenance={"evaluator_version": "tql-evaluator/1.1.0"},
                evaluated_at=ancient_150d,
            )
        )
        db.commit()

        retention = RetentionService(
            db,
            backup_storage_dir=backup_dir,
            artifact_storage_dir=artifact_dir,
        )
        first = retention.run_retention_cleanup(now=fixed_now)
        assert first.pruned_audit_events >= 1
        assert first.pruned_execution_logs == 1
        assert first.pruned_backup_archives == 1

        assert db.get(AuditEvent, ev_old_id) is None
        assert db.get(AuditEvent, ev_fresh_id) is not None
        exec_old_after = db.get(Execution, exec_old_id)
        exec_fresh_after = db.get(Execution, exec_fresh_id)
        assert exec_old_after is not None and exec_old_after.logs == []
        assert exec_fresh_after is not None and len(exec_fresh_after.logs) == 1
        assert not old_backup.exists() and fresh_backup.exists()
        assert user_art.is_file()
        assert (db.scalar(select(func.count()).select_from(Source)) or 0) >= 1
        assert (db.scalar(select(func.count()).select_from(Dataset)) or 0) >= 1
        assert db.get(ExperimentSnapshot, snap_small_uuid) is not None
        kept_metric = db.get(MetricRecord, metric_id)
        assert kept_metric is not None and kept_metric.numeric_value == 0.0

        # Idempotent second sweep performs zero additional prunes
        second = retention.run_retention_cleanup(now=fixed_now)
        assert second.pruned_audit_events == 0
        assert second.pruned_execution_logs == 0
        assert second.pruned_backup_archives == 0
