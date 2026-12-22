from __future__ import annotations

import base64
import hashlib
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.clock import utcnow
from app.core.security import CredentialVault
from app.infrastructure.database.base import Base
from app.infrastructure.database.session import get_db
from app.main import app
from app.modules.ai_config.dependencies import get_vault
from app.modules.audit.models import AuditEvent
from app.modules.auth.dependencies import current_user
from app.modules.auth.models import User
from app.modules.evaluation.models import MetricRecord
from app.modules.execution.models import Execution
from app.modules.experiments.models import Experiment, ExperimentSnapshot, ExperimentSnapshotRun
from app.modules.generation.models import GenerationAttempt, GenerationJob, GenerationRun
from app.modules.projects.service import ProjectService
from app.modules.sources.service import SourceService

TEST_KEY = base64.urlsafe_b64encode(b"e" * 32).decode()

SOURCE_BYTES = (
    "def add(a: int, b: int) -> int:\n"
    "    return a + b\n\n"
    "def divide(a: int, b: int) -> float:\n"
    "    if b == 0:\n"
    "        raise ValueError('zero')\n"
    "    return a / b\n"
).encode("utf-8")


@pytest.fixture
def eval_env():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def _fk(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    vault = CredentialVault(f"k1:{TEST_KEY}")
    owner_id, stranger_id = uuid.uuid4(), uuid.uuid4()
    active_user = {"id": owner_id}

    with Session(engine) as db:
        db.add_all(
            [
                User(id=owner_id, email="owner@example.com", password_digest="unused"),
                User(id=stranger_id, email="stranger@example.com", password_digest="unused"),
            ]
        )
        db.commit()

        project = ProjectService(db).create(owner_id, "Evaluation Lab", "S6 evaluation tests")
        foreign_project = ProjectService(db).create(stranger_id, "Stranger Lab", None)
        src = SourceService(db).create(owner_id, project.id, SOURCE_BYTES)
        assert src is not None
        project_id = project.id
        foreign_project_id = foreign_project.id
        source_id = src.source_id
        source_rev = src.revision

    def override_db():
        with Session(engine) as session:
            yield session

    def override_user():
        with Session(engine) as session:
            user = session.get(User, active_user["id"])
            assert user is not None
            return user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_vault] = lambda: vault
    app.dependency_overrides[current_user] = override_user

    with TestClient(app) as client:
        assert (
            client.put(
                f"/api/v1/projects/{project_id}/ai-configs/groq",
                json={
                    "api_key": "dummy-non-secret-fixture-token",
                    "default_model": "llama-3.3-70b-versatile",
                },
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v1/projects/{project_id}/prompts/L1/versions",
                json={
                    "system_template": "Non-official test fixture prompt.",
                    "user_template": "Target: {{function_name}}\n{{function_code}}",
                    "notes": "Test fixture only (SRS TBD-04 compliant)",
                },
            ).status_code
            == 201
        )
        assert (
            client.post(
                f"/api/v1/projects/{project_id}/prompts/L1/versions/1/approve"
            ).status_code
            == 200
        )
        exp_resp = client.post(
            f"/api/v1/projects/{project_id}/experiments",
            json={
                "name": "Eval Exp",
                "config": {
                    "source_id": str(source_id),
                    "source_revision": source_rev,
                    "function_names": ["add"],
                    "models": [{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
                    "strategies": ["L1"],
                    "repeats": 2,
                },
            },
        )
        assert exp_resp.status_code == 201
        exp_id = exp_resp.json()["id"]
        snap_resp = client.post(
            f"/api/v1/projects/{project_id}/experiments/{exp_id}/snapshots"
        )
        assert snap_resp.status_code == 201
        snapshot_id = uuid.UUID(snap_resp.json()["id"])
        source_sha256 = snap_resp.json()["source_sha256"]

        yield {
            "client": client,
            "engine": engine,
            "owner_id": owner_id,
            "stranger_id": stranger_id,
            "active_user": active_user,
            "project_id": project_id,
            "foreign_project_id": foreign_project_id,
            "snapshot_id": snapshot_id,
            "source_sha256": source_sha256,
        }

    app.dependency_overrides.clear()


def _seed_run(
    eval_env,
    *,
    run_id: uuid.UUID | None = None,
    ordinal: int = 1,
    status: str = "COMPLETED",
    generated_code: str | None = "def test_add():\n    assert add(1, 2) == 3\n",
    parsed_code: str | None = None,
    error_info: dict | None = None,
    attempt_count: int = 1,
) -> uuid.UUID:
    rid = run_id or uuid.uuid4()
    now = utcnow()
    eff_parsed = parsed_code if parsed_code is not None else generated_code
    art_sha = (
        hashlib.sha256(eff_parsed.encode("utf-8")).hexdigest()
        if eff_parsed is not None
        else None
    )
    with Session(eval_env["engine"]) as db:
        sruns = list(
            db.scalars(
                select(ExperimentSnapshotRun)
                .where(ExperimentSnapshotRun.snapshot_id == eval_env["snapshot_id"])
                .order_by(ExperimentSnapshotRun.ordinal.asc())
            )
        )
        srun = sruns[(ordinal - 1) % len(sruns)]
        job = GenerationJob(
            id=uuid.uuid4(),
            project_id=eval_env["project_id"],
            snapshot_id=eval_env["snapshot_id"],
            request_id=f"req-{rid}",
            status="COMPLETED",
            created_at=now,
            updated_at=now,
        )
        run = GenerationRun(
            id=rid,
            job_id=job.id,
            project_id=eval_env["project_id"],
            snapshot_id=eval_env["snapshot_id"],
            snapshot_run_id=srun.id,
            ordinal=ordinal,
            function_name="add",
            provider="groq",
            model="llama-3.3-70b-versatile",
            strategy="L1",
            repeat_index=ordinal,
            status=status,
            attempt_count=attempt_count,
            generated_code=json.dumps({"test_module": generated_code}) if generated_code else generated_code,
            parsed_code=eff_parsed,
            artifact_sha256=art_sha,
            error_info=error_info,
            created_at=now,
            updated_at=now,
        )
        for row in (job, run):
            db.add(row)
            db.flush()
        db.commit()
    return rid


def test_public_http_anti_spoofing_rejects_client_runtime_and_code_overrides(eval_env) -> None:
    client: TestClient = eval_env["client"]
    project_id = eval_env["project_id"]
    snapshot_id = eval_env["snapshot_id"]
    run_id = _seed_run(eval_env)

    for spoofed_payload in (
        {"generated_code": "def test_fake():\n    assert True\n"},
        {"source_code": "def add(a, b): return 0"},
        {"run_status": "COMPLETED"},
        {"coverage_trace": {"covered_lines": 6, "total_lines": 6}},
        {"coverage_report": {"files": {}}},
        {"coverage_runner_status": "COMPLETED"},
        {"mutation_report": {"mutants": []}},
    ):
        resp = client.post(
            f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate",
            json=spoofed_payload,
        )
        assert resp.status_code == 422, spoofed_payload
        assert resp.json()["detail"]["code"] == "INPUT_INVALID"

    for snap_path in ("generation-success", "evaluate"):
        snap_spoof = client.post(
            f"/api/v1/projects/{project_id}/evaluations/snapshots/{snapshot_id}/{snap_path}",
            json={"runs": [{"run_id": str(run_id), "generated_code": "def test_x(): assert 1"}]},
        )
        assert snap_spoof.status_code == 422
        assert snap_spoof.json()["detail"]["code"] == "INPUT_INVALID"


def test_evaluate_and_get_run_persists_all_10_metrics_and_verified_zero_evidence(
    eval_env,
) -> None:
    client: TestClient = eval_env["client"]
    project_id = eval_env["project_id"]
    fenced_code = (
        "```python\n"
        "import pytest\n\n"
        "def test_add_positive():\n"
        "    assert add(2, 3) == 5\n"
        "    assert add(0, 0) == 0\n\n"
        "def test_trivial_guard():\n"
        "    assert True\n"
        "```\n"
    )
    extracted = (
        "import pytest\n\n"
        "def test_add_positive():\n"
        "    assert add(2, 3) == 5\n"
        "    assert add(0, 0) == 0\n\n"
        "def test_trivial_guard():\n"
        "    assert True\n"
    )
    run_id = _seed_run(eval_env, generated_code=fenced_code, parsed_code=extracted)

    # 1. Under SANDBOX_DISABLED (no execution), all runtime metrics & unverified generation_success_rate are N/A,
    # and unreviewed assertion_quality is N/A (not heuristic 66.67%)!
    resp = client.post(f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source_sha256"] == eval_env["source_sha256"]
    assert len(body["metric_records"]) == 10
    by_name = {m["metric_name"]: m for m in body["metric_records"]}

    assert by_name["structural_validity"]["state"] == "MEASURED"
    assert by_name["structural_validity"]["numeric_value"] == 100.0
    assert by_name["syntax_validity"]["state"] == "MEASURED"
    assert by_name["syntax_validity"]["numeric_value"] == 100.0
    assert by_name["assertion_quality"]["state"] == "N/A"
    assert by_name["assertion_quality"]["numeric_value"] is None
    for runtime_key in (
        "pytest_collection",
        "runtime_pass_rate",
        "line_coverage",
        "branch_coverage",
        "mutation_score",
        "execution_duration",
        "generation_success_rate",
    ):
        assert by_name[runtime_key]["state"] == "N/A", runtime_key
        assert by_name[runtime_key]["numeric_value"] is None

    assert len(body["assertion_details"]["assertions"]) == 3
    assert body["assertion_details"]["assertions"][0]["id"] == "AST-01"
    assert body["assertion_details"]["assertions"][2]["type"] == "TRIVIAL"

    # 2. Persist internal verified Execution.measurement_evidence with exact 0.0% coverage, 0.0% mutation, 0.0% pass rate
    now = utcnow()
    exec_id = uuid.uuid4()
    art_sha = hashlib.sha256(extracted.encode("utf-8")).hexdigest()
    with Session(eval_env["engine"]) as db:
        db.add(
            Execution(
                id=exec_id,
                project_id=project_id,
                generation_run_id=run_id,
                suite_name="Zero Evidence Suite",
                source_sha256=eval_env["source_sha256"],
                artifact_sha256=art_sha,
                status="COMPLETED",
                duration_ms=800,
                passed_cases=0,
                failed_cases=2,
                total_cases=2,
                measurement_evidence={
                    "verified": True,
                    "source_sha256": eval_env["source_sha256"],
                    "artifact_sha256": art_sha,
                    "runner": {"status": "COMPLETED", "duration_ms": 800, "exit_code": 1},
                    "collection": {
                        "status": "COMPLETED",
                        "collection_passed": True,
                        "collected_count": 2,
                    },
                    "runtime": {
                        "status": "COMPLETED",
                        "passed": 0,
                        "failed": 2,
                        "error": 0,
                        "skipped": 1,
                        "timeout": 0,
                    },
                    "coverage": {
                        "runner_status": "COMPLETED",
                        "trace": {
                            "covered_lines": 0,
                            "total_lines": 6,
                            "covered_ranges": [],
                            "missed_ranges": ["L1-L6"],
                            "covered_branches": 0,
                            "total_branches": 2,
                            "missing_arcs": ["L4->L5", "L4->L6"],
                        },
                    },
                    "mutation": {
                        "runner_status": "COMPLETED",
                        "baseline_passed": True,
                        "mutants": [
                            {
                                "id": "MUT-01",
                                "operator": "AOR",
                                "line": 2,
                                "original": "a + b",
                                "mutated": "a - b",
                                "status": "SURVIVED",
                            }
                        ],
                    },
                },
                created_at=now,
                updated_at=now,
            )
        )
        db.commit()

    resp_zero = client.post(
        f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate",
        json={"execution_id": str(exec_id)},
    )
    assert resp_zero.status_code == 200, resp_zero.text
    zero_body = resp_zero.json()
    assert zero_body["evaluation_key"] != body["evaluation_key"]
    zero_metrics = {m["metric_name"]: m for m in zero_body["metric_records"]}
    assert zero_metrics["pytest_collection"]["numeric_value"] == 100.0
    assert zero_metrics["runtime_pass_rate"]["state"] == "MEASURED"
    assert zero_metrics["runtime_pass_rate"]["numeric_value"] == 0.0
    assert zero_metrics["line_coverage"]["state"] == "MEASURED"
    assert zero_metrics["line_coverage"]["numeric_value"] == 0.0
    assert zero_metrics["branch_coverage"]["state"] == "MEASURED"
    assert zero_metrics["branch_coverage"]["numeric_value"] == 0.0
    assert zero_metrics["mutation_score"]["state"] == "MEASURED"
    assert zero_metrics["mutation_score"]["numeric_value"] == 0.0
    assert zero_metrics["execution_duration"]["numeric_value"] == 0.8
    assert zero_metrics["generation_success_rate"]["numeric_value"] == 100.0

    # 3. Repeating identical evaluate is idempotent and does NOT mutate or duplicate MetricRecord rows
    resp_repeat = client.post(
        f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate",
        json={"execution_id": str(exec_id)},
    )
    assert resp_repeat.status_code == 200
    assert [m["id"] for m in resp_repeat.json()["metric_records"]] == [
        m["id"] for m in zero_body["metric_records"]
    ]

    with Session(eval_env["engine"]) as db:
        all_rows = list(db.scalars(select(MetricRecord).where(MetricRecord.run_id == run_id)))
    # Both historical batches (10 run-scoped + 10 execution-scoped = 20 rows) remain intact append-only!
    assert len(all_rows) == 20


def test_snapshot_generation_success_rate_dispatched_attempts_and_collection_gate(
    eval_env,
) -> None:
    client: TestClient = eval_env["client"]
    project_id = eval_env["project_id"]
    snapshot_id = eval_env["snapshot_id"]

    # 1. Zero dispatched runs -> N/A
    initial = client.post(
        f"/api/v1/projects/{project_id}/evaluations/snapshots/{snapshot_id}/generation-success"
    )
    assert initial.status_code == 200
    assert initial.json()["metric"]["metric_name"] == "generation_success_rate"
    assert initial.json()["metric"]["state"] == "N/A"
    assert initial.json()["metric"]["numeric_value"] is None

    # 2. Build a 10-planned-run snapshot where 6 calls are SENT (4 cancelled/paused NOT_SENT),
    # and 3 of the 6 SENT calls pass syntax + verified pytest_collection -> 3 / 6 = 50.0% (NOT 30%!)
    now = utcnow()
    snap10_id = uuid.uuid4()
    valid_code = "def test_add():\n    assert add(1, 2) == 3\n"
    valid_sha = hashlib.sha256(valid_code.encode("utf-8")).hexdigest()
    broken_code = "def test_broken(:\n"

    with Session(eval_env["engine"]) as db:
        exp = Experiment(
            id=uuid.uuid4(),
            project_id=project_id,
            name="10 Planned Snapshot",
            description=None,
            draft_config={"strategies": ["L1"]},
            latest_snapshot_number=1,
            created_at=now,
            updated_at=now,
        )
        snap10 = ExperimentSnapshot(
            id=snap10_id,
            experiment_id=exp.id,
            project_id=project_id,
            snapshot_number=1,
            source_id=uuid.uuid4(),
            source_revision=1,
            source_sha256=eval_env["source_sha256"],
            frozen_code=SOURCE_BYTES.decode("utf-8"),
            frozen_functions=[{"name": "add", "line": 1}],
            dataset_id=None,
            dataset_revision=None,
            dataset_sha256=None,
            frozen_rows=None,
            frozen_selected_rows=None,
            frozen_models=[{"provider": "groq", "model": "llama"}],
            frozen_parameters={},
            frozen_prompts={"L1": {"version": 1}},
            repeats=10,
            run_count=10,
            snapshot_sha256="f" * 64,
            created_at=now,
        )
        job = GenerationJob(
            id=uuid.uuid4(),
            project_id=project_id,
            snapshot_id=snap10_id,
            request_id="req-10-planned",
            status="COMPLETED",
            created_at=now,
            updated_at=now,
        )
        for row in (exp, snap10, job):
            db.add(row)
            db.flush()
        db.flush()

        syntax_valid_run_ids: list[uuid.UUID] = []
        for idx in range(1, 11):
            srun = ExperimentSnapshotRun(
                id=uuid.uuid4(),
                snapshot_id=snap10_id,
                ordinal=idx,
                target_source_sha256=eval_env["source_sha256"],
                function_name="add",
                function_line=1,
                provider="groq",
                model="llama",
                strategy="L1",
                prompt_version=1,
                prompt_sha256="p" * 64,
                rendered_prompt_sha256="r" * 64,
                repeat_index=idx,
                run_hash=f"{idx:064x}",
            )
            rid = uuid.uuid4()
            if idx <= 3:
                # SENT + syntax valid (will verify collection below)
                status, code, art = "COMPLETED", valid_code, valid_sha
                d_state = "SENT"
                val = {"stages": {"generated": "PASSED", "parsed": "PASSED", "syntax_valid": "PASSED"}}
                syntax_valid_run_ids.append(rid)
            elif idx <= 5:
                # SENT + syntax invalid
                status, code, art = "FAILED", broken_code, None
                d_state = "SENT"
                val = {"stages": {"generated": "PASSED", "parsed": "PASSED", "syntax_valid": "FAILED"}}
            elif idx == 6:
                # SENT + provider 502 error (no response)
                status, code, art = "FAILED", None, None
                d_state = "SENT"
                val = None
            else:
                # 4 runs cancelled/paused before dispatch (NOT_SENT -> excluded from denominator!)
                status, code, art = "PAUSED", None, None
                d_state = "NOT_SENT"
                val = None

            gr = GenerationRun(
                id=rid,
                job_id=job.id,
                project_id=project_id,
                snapshot_id=snap10_id,
                snapshot_run_id=srun.id,
                ordinal=idx,
                function_name="add",
                provider="groq",
                model="llama",
                strategy="L1",
                repeat_index=idx,
                status=status,
                attempt_count=1 if d_state == "SENT" else 0,
                generated_code=code,
                parsed_code=code,
                artifact_sha256=art,
                validation=val,
                created_at=now,
                updated_at=now,
            )
            att = GenerationAttempt(
                id=uuid.uuid4(),
                run_id=rid,
                attempt_no=1,
                dispatch_state=d_state,
                created_at=now,
                dispatched_at=now if d_state == "SENT" else None,
                response_received_at=now if code is not None else None,
                finished_at=now,
                validation=val,
                artifact_sha256=art,
            )
            for row in (srun, gr, att):
                db.add(row)
                db.flush()
        db.commit()

    # Before runner collection verification (SANDBOX_DISABLED), syntax-valid runs make generation_success_rate N/A!
    unverified_gs = client.post(
        f"/api/v1/projects/{project_id}/evaluations/snapshots/{snap10_id}/evaluate"
    )
    assert unverified_gs.status_code == 200
    assert unverified_gs.json()["dispatched_runs"] == 6
    assert unverified_gs.json()["metric"]["state"] == "N/A"
    assert unverified_gs.json()["metric"]["numeric_value"] is None

    # Add verified collection evidence for the 3 syntax-valid runs -> 3 / 6 = 50.0%
    with Session(eval_env["engine"]) as db:
        for rid in syntax_valid_run_ids:
            db.add(
                Execution(
                    id=uuid.uuid4(),
                    project_id=project_id,
                    generation_run_id=rid,
                    suite_name="Verified Collection",
                    source_sha256=eval_env["source_sha256"],
                    artifact_sha256=valid_sha,
                    status="COMPLETED",
                    duration_ms=250,
                    measurement_evidence={
                        "verified": True,
                        "source_sha256": eval_env["source_sha256"],
                        "artifact_sha256": valid_sha,
                        "collection": {
                            "status": "COMPLETED",
                            "collection_passed": True,
                            "collected_count": 1,
                        },
                    },
                    created_at=now,
                    updated_at=now,
                )
            )
        db.commit()

    verified_gs = client.post(
        f"/api/v1/projects/{project_id}/evaluations/snapshots/{snap10_id}/generation-success"
    )
    assert verified_gs.status_code == 200
    gs_body = verified_gs.json()
    assert gs_body["total_planned_runs"] == 10
    assert gs_body["dispatched_runs"] == 6
    assert gs_body["valid_runs"] == 3
    assert gs_body["metric"]["state"] == "MEASURED"
    assert gs_body["metric"]["numeric_value"] == 50.0
    assert gs_body["metric"]["run_id"] is None


def test_assertion_rubric_reviews_drive_assertion_quality_with_redaction_and_append_only_batches(
    eval_env,
) -> None:
    client: TestClient = eval_env["client"]
    project_id = eval_env["project_id"]
    run_id = _seed_run(
        eval_env,
        generated_code="def test_add():\n    assert add(2, 3) == 5\n    assert True\n",
    )

    # Initial evaluation before review -> assertion_quality is N/A
    eval_resp = client.post(f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate")
    assert eval_resp.status_code == 200
    key_1 = eval_resp.json()["evaluation_key"]
    aq_1 = next(
        m for m in eval_resp.json()["metric_records"] if m["metric_name"] == "assertion_quality"
    )
    assert aq_1["state"] == "N/A" and aq_1["numeric_value"] is None

    # Review AST-01 as EFFECTIVE and AST-02 as TRIVIAL -> 1 / 2 = 50.0%
    put_resp = client.put(
        f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/assertion-reviews",
        json={
            "reviews": [
                {
                    "assertion_id": "AST-01",
                    "rubric_label": "EFFECTIVE",
                    "notes": "Checks exact return value; leaked key gsk_1234567890abcdef1234",
                },
                {
                    "assertion_id": "AST-02",
                    "rubric_label": "TRIVIAL",
                    "notes": "Constant tautology",
                },
            ]
        },
    )
    assert put_resp.status_code == 200, put_resp.text
    reviews = put_resp.json()["reviews"]
    assert len(reviews) == 2
    assert "gsk_1234567890abcdef1234" not in (reviews[0]["notes"] or "")
    assert "[REDACTED]" in (reviews[0]["notes"] or "")

    eval_50 = client.post(f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate")
    assert eval_50.status_code == 200
    key_2 = eval_50.json()["evaluation_key"]
    assert key_2 != key_1
    aq_50 = next(
        m for m in eval_50.json()["metric_records"] if m["metric_name"] == "assertion_quality"
    )
    assert aq_50["state"] == "MEASURED" and aq_50["numeric_value"] == 50.0

    # Upsert update on AST-01 to WEAK -> 0 / 2 = 0.0% (MEASURED zero!)
    put_update = client.put(
        f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/assertion-reviews",
        json={
            "reviews": [
                {
                    "assertion_id": "AST-01",
                    "rubric_label": "WEAK",
                    "notes": "Missing negative input coverage",
                }
            ]
        },
    )
    assert put_update.status_code == 200

    eval_0 = client.post(f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate")
    assert eval_0.status_code == 200
    key_3 = eval_0.json()["evaluation_key"]
    assert key_3 not in {key_1, key_2}
    aq_0 = next(
        m for m in eval_0.json()["metric_records"] if m["metric_name"] == "assertion_quality"
    )
    assert aq_0["state"] == "MEASURED" and aq_0["numeric_value"] == 0.0

    path = f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}"
    for label, expected in [("TRIVIAL", 0.0), ("EFFECTIVE", 50.0), ("TRIVIAL", 0.0)]:
        review = {"assertion_id": "AST-01", "rubric_label": label}
        assert client.put(f"{path}/assertion-reviews", json={"reviews": [review]}).status_code == 200
        evaluated = client.post(f"{path}/evaluate")
        latest = client.get(path)
        assert latest.status_code == evaluated.status_code == 200
        assert latest.json()["evaluation_key"] == evaluated.json()["evaluation_key"]
        for result in (evaluated, latest):
            records = {m["metric_name"]: m for m in result.json()["metric_records"]}
            assert records["assertion_quality"]["numeric_value"] == expected

    # Unknown assertion ID rejected with 422 INPUT_INVALID
    bad_ast = client.put(
        f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/assertion-reviews",
        json={"reviews": [{"assertion_id": "AST-99", "rubric_label": "INCORRECT"}]},
    )
    assert bad_ast.status_code == 422
    assert bad_ast.json()["detail"]["code"] == "INPUT_INVALID"

    with Session(eval_env["engine"]) as db:
        actions = list(
            db.scalars(select(AuditEvent.action).where(AuditEvent.user_id == eval_env["owner_id"]))
        )
    assert "evaluation.assertion_reviewed" in actions


def test_resolves_generation_run_table_directly_when_stacked_with_s4(eval_env) -> None:
    client: TestClient = eval_env["client"]
    engine = eval_env["engine"]
    project_id = eval_env["project_id"]
    foreign_project_id = eval_env["foreign_project_id"]
    snapshot_id = eval_env["snapshot_id"]
    gen_run_id = uuid.uuid4()
    gen_timeout_run_id = uuid.uuid4()
    foreign_run_id = uuid.uuid4()

    eval_env["active_user"]["id"] = eval_env["stranger_id"]
    with Session(engine) as db:
        f_src = SourceService(db).create(eval_env["stranger_id"], foreign_project_id, SOURCE_BYTES)
        assert f_src is not None
        f_source_id, f_source_rev = f_src.source_id, f_src.revision
    assert (
        client.put(
            f"/api/v1/projects/{foreign_project_id}/ai-configs/groq",
            json={
                "api_key": "dummy-foreign-fixture-token",
                "default_model": "llama-3.3-70b-versatile",
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/projects/{foreign_project_id}/prompts/L1/versions",
            json={
                "system_template": "Non-official test fixture prompt.",
                "user_template": "Target: {{function_name}}\n{{function_code}}",
                "notes": "Test fixture only (SRS TBD-04 compliant)",
            },
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/projects/{foreign_project_id}/prompts/L1/versions/1/approve"
        ).status_code
        == 200
    )
    f_exp_id = client.post(
        f"/api/v1/projects/{foreign_project_id}/experiments",
        json={
            "name": "Foreign Exp",
            "config": {
                "source_id": str(f_source_id),
                "source_revision": f_source_rev,
                "function_names": ["add"],
                "models": [{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
                "strategies": ["L1"],
                "repeats": 1,
            },
        },
    ).json()["id"]
    foreign_snapshot_id = uuid.UUID(
        client.post(
            f"/api/v1/projects/{foreign_project_id}/experiments/{f_exp_id}/snapshots"
        ).json()["id"]
    )
    eval_env["active_user"]["id"] = eval_env["owner_id"]

    now = utcnow()
    with Session(engine) as db:
        owned_sruns = list(
            db.scalars(
                select(ExperimentSnapshotRun)
                .where(ExperimentSnapshotRun.snapshot_id == snapshot_id)
                .order_by(ExperimentSnapshotRun.ordinal.asc())
            )
        )
        foreign_srun = db.scalar(
            select(ExperimentSnapshotRun).where(
                ExperimentSnapshotRun.snapshot_id == foreign_snapshot_id
            )
        )
        assert len(owned_sruns) == 2 and foreign_srun is not None

        owned_job = GenerationJob(
            id=uuid.uuid4(),
            project_id=project_id,
            snapshot_id=snapshot_id,
            request_id="req-owned-s6",
            status="COMPLETED",
            created_at=now,
            updated_at=now,
        )
        foreign_job = GenerationJob(
            id=uuid.uuid4(),
            project_id=foreign_project_id,
            snapshot_id=foreign_snapshot_id,
            request_id="req-foreign-s6",
            status="COMPLETED",
            created_at=now,
            updated_at=now,
        )
        db.add_all([owned_job, foreign_job])
        db.flush()

        db.add_all(
            [
                GenerationRun(
                    id=gen_run_id,
                    job_id=owned_job.id,
                    project_id=project_id,
                    snapshot_id=snapshot_id,
                    snapshot_run_id=owned_sruns[0].id,
                    ordinal=1,
                    function_name="add",
                    provider="groq",
                    model="llama-3.3-70b-versatile",
                    strategy="L1",
                    repeat_index=1,
                    status="COMPLETED",
                    attempt_count=1,
                    generated_code=json.dumps({"test_module": "def test_add_from_db():\n    assert add(4, 5) == 9\n"}),
                    created_at=now,
                    updated_at=now,
                ),
                GenerationRun(
                    id=gen_timeout_run_id,
                    job_id=owned_job.id,
                    project_id=project_id,
                    snapshot_id=snapshot_id,
                    snapshot_run_id=owned_sruns[1].id,
                    ordinal=2,
                    function_name="add",
                    provider="groq",
                    model="llama-3.3-70b-versatile",
                    strategy="L1",
                    repeat_index=2,
                    status="TIMEOUT",
                    attempt_count=2,
                    generated_code=None,
                    error_info={
                        "stage": "provider",
                        "code": "UPSTREAM_TIMEOUT",
                        "message": "Provider timed out",
                        "occurred_at": now.isoformat(),
                    },
                    created_at=now,
                    updated_at=now,
                ),
                GenerationRun(
                    id=foreign_run_id,
                    job_id=foreign_job.id,
                    project_id=foreign_project_id,
                    snapshot_id=foreign_snapshot_id,
                    snapshot_run_id=foreign_srun.id,
                    ordinal=1,
                    function_name="add",
                    provider="groq",
                    model="llama-3.3-70b-versatile",
                    strategy="L1",
                    repeat_index=1,
                    status="COMPLETED",
                    attempt_count=1,
                    generated_code="def test_foreign():\n    assert add(1, 1) == 2\n",
                    created_at=now,
                    updated_at=now,
                ),
            ]
        )
        db.commit()

    resp = client.post(
        f"/api/v1/projects/{project_id}/evaluations/runs/{gen_run_id}/evaluate",
        json={},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["snapshot_id"] == str(snapshot_id)
    assert data["source_sha256"] == eval_env["source_sha256"]
    by_name = {m["metric_name"]: m for m in data["metric_records"]}
    assert by_name["structural_validity"]["numeric_value"] == 100.0
    assert by_name["syntax_validity"]["numeric_value"] == 100.0
    assert by_name["pytest_collection"]["state"] == "N/A"
    assert by_name["assertion_quality"]["state"] == "N/A"

    # Snapshot generation-success returns N/A under SANDBOX_DISABLED because run 1's syntax-valid artifact has unverified collection
    snap_gs = client.post(
        f"/api/v1/projects/{project_id}/evaluations/snapshots/{snapshot_id}/generation-success",
        json={},
    )
    assert snap_gs.status_code == 200, snap_gs.text
    assert snap_gs.json()["metric"]["state"] == "N/A"
    assert "collection" in (snap_gs.json()["metric"]["reason"] or "").lower()

    # Probing foreign GenerationRun under owned project_id returns 404
    cross_probe = client.post(
        f"/api/v1/projects/{project_id}/evaluations/runs/{foreign_run_id}/evaluate",
        json={},
    )
    assert cross_probe.status_code == 404


def test_owner_isolation_returns_404_across_all_evaluation_endpoints(eval_env) -> None:
    client: TestClient = eval_env["client"]
    project_id = eval_env["project_id"]
    snapshot_id = eval_env["snapshot_id"]
    run_id = _seed_run(eval_env)

    assert (
        client.post(f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate").status_code
        == 200
    )

    eval_env["active_user"]["id"] = eval_env["stranger_id"]

    assert (
        client.post(f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate").status_code
        == 404
    )
    assert client.get(f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}").status_code == 404
    assert (
        client.post(
            f"/api/v1/projects/{project_id}/evaluations/snapshots/{snapshot_id}/generation-success"
        ).status_code
        == 404
    )
    assert (
        client.put(
            f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/assertion-reviews",
            json={"reviews": [{"assertion_id": "AST-01", "rubric_label": "EFFECTIVE"}]},
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/assertion-reviews"
        ).status_code
        == 404
    )


def test_strict_execution_scoped_evaluation_contract_and_no_fallback(eval_env) -> None:
    client: TestClient = eval_env["client"]
    engine = eval_env["engine"]
    project_id = eval_env["project_id"]
    foreign_project_id = eval_env["foreign_project_id"]
    snapshot_id = eval_env["snapshot_id"]

    run_id = _seed_run(eval_env, ordinal=1, generated_code="def test_add():\n    assert add(2, 3) == 5\n")
    other_run_id = _seed_run(eval_env, ordinal=2, generated_code="def test_add():\n    assert add(2, 3) == 5\n")
    exec_1_id = uuid.uuid4()
    exec_2_id = uuid.uuid4()
    other_run_exec_id = uuid.uuid4()
    foreign_exec_id = uuid.uuid4()
    now = utcnow()

    with Session(engine) as db:
        db.add_all(
            [
                Execution(
                    id=exec_1_id,
                    project_id=project_id,
                    generation_run_id=run_id,
                    suite_name="Exec 1",
                    source_sha256=eval_env["source_sha256"],
                    status="BLOCKED",
                    created_at=now,
                    updated_at=now,
                ),
                Execution(
                    id=exec_2_id,
                    project_id=project_id,
                    generation_run_id=run_id,
                    suite_name="Exec 2",
                    source_sha256=eval_env["source_sha256"],
                    status="BLOCKED",
                    created_at=now,
                    updated_at=now,
                ),
                Execution(
                    id=other_run_exec_id,
                    project_id=project_id,
                    generation_run_id=other_run_id,
                    suite_name="Other Run Exec",
                    source_sha256=eval_env["source_sha256"],
                    status="BLOCKED",
                    created_at=now,
                    updated_at=now,
                ),
                Execution(
                    id=foreign_exec_id,
                    project_id=foreign_project_id,
                    generation_run_id=None,
                    suite_name="Foreign Exec",
                    status="BLOCKED",
                    created_at=now,
                    updated_at=now,
                ),
            ]
        )
        db.commit()

    # 1. Body-less POST .../evaluate creates a run-scoped batch
    no_body = client.post(f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate")
    assert no_body.status_code == 200, no_body.text
    assert no_body.json()["execution_id"] is None
    assert no_body.json()["evaluation_scope"] == "run"

    # Strict GET ?execution_id=<exec_1_id> does NOT fall back to run-scoped batch -> 404!
    assert (
        client.get(
            f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}",
            params={"execution_id": str(exec_1_id)},
        ).status_code
        == 404
    )

    # 2. Validation errors on invalid/foreign/mismatched execution_id
    assert (
        client.post(
            f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate",
            json={"execution_id": str(uuid.uuid4())},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate",
            json={"execution_id": str(foreign_exec_id)},
        ).status_code
        == 404
    )
    wrong_run_exec = client.post(
        f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate",
        json={"execution_id": str(other_run_exec_id)},
    )
    assert wrong_run_exec.status_code == 422
    assert wrong_run_exec.json()["detail"]["code"] == "INPUT_INVALID"

    # 3. Evaluate exec_1_id creates execution-scoped batch without overwriting run-scoped batch
    scoped = client.post(
        f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate",
        json={"execution_id": str(exec_1_id)},
    )
    assert scoped.status_code == 200
    assert scoped.json()["execution_id"] == str(exec_1_id)
    assert scoped.json()["evaluation_scope"] == "execution"

    get_exec_1 = client.get(
        f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}",
        params={"execution_id": str(exec_1_id)},
    )
    assert get_exec_1.status_code == 200
    assert get_exec_1.json()["execution_id"] == str(exec_1_id)

    # Unevaluated exec_2_id returns 404 (no fallback to exec_1_id or run-scoped)
    assert (
        client.get(
            f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}",
            params={"execution_id": str(exec_2_id)},
        ).status_code
        == 404
    )

    # Re-evaluating with execution_id=None does NOT wipe or reset exec_1_id's immutable batch!
    run_again = client.post(
        f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate",
        json={"execution_id": None},
    )
    assert run_again.status_code == 200
    assert run_again.json()["execution_id"] is None
    assert (
        client.get(
            f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}",
            params={"execution_id": str(exec_1_id)},
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}",
            params={"execution_id": str(exec_2_id)},
        ).status_code
        == 404
    )
    _ = snapshot_id


def test_evaluate_run_rejects_divergent_execution_source_sha256_and_tampered_evidence_hash(
    eval_env,
) -> None:
    client = eval_env["client"]
    project_id = eval_env["project_id"]
    code = "def test_add():\n    assert add(1, 2) == 3\n"
    run_id = _seed_run(eval_env, generated_code=code)
    override_exec_id = uuid.uuid4()
    tampered_evidence_exec_id = uuid.uuid4()
    now = utcnow()

    with Session(eval_env["engine"]) as db:
        db.add_all(
            [
                Execution(
                    id=override_exec_id,
                    project_id=project_id,
                    generation_run_id=run_id,
                    suite_name="Divergent Source Exec",
                    source_sha256="2" * 64,
                    status="BLOCKED",
                    created_at=now,
                    updated_at=now,
                ),
                Execution(
                    id=tampered_evidence_exec_id,
                    project_id=project_id,
                    generation_run_id=run_id,
                    suite_name="Tampered Evidence Exec",
                    source_sha256=eval_env["source_sha256"],
                    artifact_sha256=hashlib.sha256(code.encode("utf-8")).hexdigest(),
                    status="COMPLETED",
                    duration_ms=300,
                    measurement_evidence={
                        "verified": True,
                        "source_sha256": eval_env["source_sha256"],
                        "artifact_sha256": "9" * 64,  # mismatches run artifact_sha256!
                        "collection": {
                            "status": "COMPLETED",
                            "collection_passed": True,
                            "collected_count": 1,
                        },
                    },
                    created_at=now,
                    updated_at=now,
                ),
            ]
        )
        db.commit()

    # 1. Execution whose source_sha256 diverges from frozen snapshot is rejected with 409 SNAPSHOT_IMMUTABLE
    divergent_resp = client.post(
        f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate",
        json={"execution_id": str(override_exec_id)},
    )
    assert divergent_resp.status_code == 409
    assert divergent_resp.json()["detail"]["code"] == "SNAPSHOT_IMMUTABLE"

    # 2. Execution whose measurement_evidence artifact_sha256 mismatches run artifact turns runtime metrics FAILED
    tampered_resp = client.post(
        f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate",
        json={"execution_id": str(tampered_evidence_exec_id)},
    )
    assert tampered_resp.status_code == 200
    by_name = {m["metric_name"]: m for m in tampered_resp.json()["metric_records"]}
    for runtime_metric in (
        "pytest_collection",
        "runtime_pass_rate",
        "line_coverage",
        "branch_coverage",
        "mutation_score",
        "execution_duration",
    ):
        assert by_name[runtime_metric]["state"] == "FAILED", runtime_metric
        assert "artifact_sha256" in (by_name[runtime_metric]["reason"] or "")
