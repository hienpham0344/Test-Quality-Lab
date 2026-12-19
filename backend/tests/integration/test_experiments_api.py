import base64
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.exceptions import AppError, ErrorCode
from app.core.security import CredentialVault
from app.infrastructure.database.base import Base
from app.infrastructure.database.session import get_db
from app.main import app
from app.modules.ai_config.dependencies import get_vault
from app.modules.auth.dependencies import current_user
from app.modules.auth.models import User
from app.modules.datasets.models import DatasetVersion
from app.modules.datasets.service import DatasetService
from app.modules.experiments.models import ExperimentSnapshot
from app.modules.projects.service import ProjectService
from app.modules.sources.service import SourceService

TEST_KEY = base64.urlsafe_b64encode(b"k" * 32).decode()

SOURCE_V1 = (
    "def add(a: int, b: int) -> int:\n"
    "    return a + b\n\n"
    "def subtract(a: int, b: int) -> int:\n"
    "    return a - b\n"
).encode("utf-8")

SOURCE_V2 = (
    "def add(a: int, b: int) -> int:\n"
    "    return int(a) + int(b)\n\n"
    "def subtract(a: int, b: int) -> int:\n"
    "    return int(a) - int(b)\n"
).encode("utf-8")


@pytest.fixture
def exp_api():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    owner_id, other_id = uuid.uuid4(), uuid.uuid4()
    with Session(engine) as db:
        db.add_all(
            [
                User(id=owner_id, email="owner@example.com", password_digest="unused"),
                User(id=other_id, email="other@example.com", password_digest="unused"),
            ]
        )
        db.commit()
        project = ProjectService(db).create(owner_id, "Exp Lab", "Initial desc")
        other_project = ProjectService(db).create(other_id, "Foreign Lab", None)
        src_v1 = SourceService(db).create(owner_id, project.id, SOURCE_V1)
        foreign_src = SourceService(db).create(other_id, other_project.id, SOURCE_V1)
        assert src_v1 is not None and foreign_src is not None

        ds_svc = DatasetService(db)
        ds_v1 = ds_svc.create(
            owner_id,
            project.id,
            [
                {
                    "row_number": 2,
                    "task_id": "t1",
                    "function_name": "add",
                    "input_data": "[1, 2]",
                    "expected_output": "3",
                },
                {
                    "row_number": 3,
                    "task_id": "t2",
                    "function_name": "not-an-identifier",
                    "input_data": "[1]",
                    "expected_output": "1",
                },
                {"row_number": 4, "function_name": "subtract", "input_data": "[3, 1]"},
            ],
        )
        assert ds_v1 is not None
        ds_v2 = ds_svc.link_reference(
            owner_id, project.id, ds_v1.dataset_id, src_v1.source_id, src_v1.revision
        )
        assert ds_v2 is not None
        ds_v3 = ds_svc.select(owner_id, project.id, ds_v1.dataset_id, [2])
        assert ds_v3 is not None

        project_id = project.id
        source_id = src_v1.source_id
        dataset_id = ds_v3.dataset_id
        dataset_rev = ds_v3.revision
        foreign_source_id = foreign_src.source_id

    state = {"user_id": owner_id}

    def db_override():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[current_user] = lambda: User(
        id=state["user_id"], email="active@example.com", password_digest="unused"
    )
    app.dependency_overrides[get_vault] = lambda: CredentialVault(f"k1:{TEST_KEY}")
    with TestClient(app) as client:
        yield {
            "client": client,
            "engine": engine,
            "owner_id": owner_id,
            "other_id": other_id,
            "project_id": project_id,
            "source_id": source_id,
            "dataset_id": dataset_id,
            "dataset_rev": dataset_rev,
            "foreign_source_id": foreign_source_id,
            "state": state,
        }
    app.dependency_overrides.clear()


def test_validate_create_freeze_and_immutability_under_mutations(exp_api) -> None:
    client: TestClient = exp_api["client"]
    engine = exp_api["engine"]
    project_id = exp_api["project_id"]
    source_id = exp_api["source_id"]
    dataset_id = exp_api["dataset_id"]
    dataset_rev = exp_api["dataset_rev"]
    raw_secret = "gsk_live_experiment_test_secret_7788"

    cfg_payload = {
        "source_id": str(source_id),
        "source_revision": 1,
        "function_names": ["add", "subtract"],
        "dataset_id": str(dataset_id),
        "dataset_revision": dataset_rev,
        "selected_rows": [2, 4],
        "models": [{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
        "strategies": ["L1", "L2"],
        "repeats": 2,
        "parameters": {"temperature": 0.1, "max_tokens": 512, "top_p": 0.9, "seed": 42},
    }

    # 1. Dry-run validation reports run_count = 8 and flags missing credential + unapproved L1/L2.
    val_res = client.post(f"/api/v1/projects/{project_id}/experiments/validate", json=cfg_payload)
    assert val_res.status_code == 200
    val_body = val_res.json()
    assert val_body["run_count"] == 8
    assert val_body["can_freeze"] is False
    assert val_body["missing_credentials"] == ["groq"]
    assert val_body["unapproved_strategies"] == ["L1", "L2"]

    # 2. Selecting invalid CSV row 3 fails validation with 422.
    bad_csv_cfg = {**cfg_payload, "selected_rows": [3]}
    bad_csv_res = client.post(
        f"/api/v1/projects/{project_id}/experiments/validate", json=bad_csv_cfg
    )
    assert bad_csv_res.status_code == 422

    # 3. Create experiment draft.
    create_res = client.post(
        f"/api/v1/projects/{project_id}/experiments",
        json={"name": "Baseline Benchmark", "description": "S3 matrix", "config": cfg_payload},
    )
    assert create_res.status_code == 201
    exp_id = create_res.json()["id"]

    # 4. Freeze fails with 409 CREDENTIAL_MISSING before credential is saved.
    no_cred_freeze = client.post(
        f"/api/v1/projects/{project_id}/experiments/{exp_id}/snapshots"
    )
    assert no_cred_freeze.status_code == 409
    assert no_cred_freeze.json()["detail"]["code"] == "CREDENTIAL_MISSING"

    # 5. Save Groq credential -> freeze now fails with 409 PROMPT_NOT_APPROVED (TBD-04 guard).
    assert (
        client.put(
            f"/api/v1/projects/{project_id}/ai-configs/groq",
            json={"api_key": raw_secret, "default_model": "llama-3.3-70b-versatile"},
        ).status_code
        == 200
    )
    unapproved_freeze = client.post(
        f"/api/v1/projects/{project_id}/experiments/{exp_id}/snapshots"
    )
    assert unapproved_freeze.status_code == 409
    assert unapproved_freeze.json()["detail"]["code"] == "PROMPT_NOT_APPROVED"

    # 6. Register and approve L1 & L2 prompt versions, then freeze snapshot #1.
    for strat in ("L1", "L2"):
        v = client.post(
            f"/api/v1/projects/{project_id}/prompts/{strat}/versions",
            json={
                "system_template": f"Strategy {strat}",
                "user_template": (
                    "Target {function_name} ({function_signature})\n"
                    "Code:\n{function_code}\nCases:\n{csv_cases}"
                ),
            },
        ).json()["version"]
        assert (
            client.post(f"/api/v1/projects/{project_id}/prompts/{strat}/versions/{v}/approve").status_code
            == 200
        )

    snap_res = client.post(f"/api/v1/projects/{project_id}/experiments/{exp_id}/snapshots")
    assert snap_res.status_code == 201
    snap_1 = snap_res.json()
    assert raw_secret not in snap_res.text
    assert snap_1["snapshot_number"] == 1
    assert snap_1["run_count"] == 8
    assert len(snap_1["runs"]) == 8
    original_hash = snap_1["snapshot_sha256"]
    original_run_hashes = [r["run_hash"] for r in snap_1["runs"]]

    # 7. Mutate project metadata, upload new Python source v2, approve new L1 v2, and patch draft!
    assert (
        client.patch(
            f"/api/v1/projects/{project_id}",
            json={"name": "Renamed Lab", "description": "Changed metadata"},
        ).status_code
        == 200
    )
    with Session(engine) as db:
        SourceService(db).add_version(exp_api["owner_id"], project_id, source_id, SOURCE_V2)
        linked = DatasetService(db).link_reference(
            exp_api["owner_id"], project_id, dataset_id, source_id, 2
        )
        assert linked is not None
        cfg_payload["dataset_revision"] = linked.revision
    v2_l1 = client.post(
        f"/api/v1/projects/{project_id}/prompts/L1/versions",
        json={"user_template": "Updated L1 v2 template for {function_name}:\n{function_code}"},
    ).json()["version"]
    assert (
        client.post(f"/api/v1/projects/{project_id}/prompts/L1/versions/{v2_l1}/approve").status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/projects/{project_id}/experiments/{exp_id}",
            json={"name": "Updated Draft Name", "config": {**cfg_payload, "source_revision": 2, "repeats": 1}},
        ).status_code
        == 200
    )

    # 8. Snapshot #1 must be 100% byte-for-byte unchanged!
    refetched_1 = client.get(
        f"/api/v1/projects/{project_id}/experiments/{exp_id}/snapshots/{snap_1['id']}"
    ).json()
    assert refetched_1 == snap_1
    assert refetched_1["snapshot_sha256"] == original_hash
    assert [r["run_hash"] for r in refetched_1["runs"]] == original_run_hashes

    # 9. Freezing Snapshot #2 captures v2 source + L1 v2 while preserving Snapshot #1 in history.
    snap_2 = client.post(
        f"/api/v1/projects/{project_id}/experiments/{exp_id}/snapshots"
    ).json()
    assert snap_2["snapshot_number"] == 2
    assert snap_2["source_revision"] == 2
    assert snap_2["run_count"] == 4
    assert snap_2["snapshot_sha256"] != original_hash

    history = client.get(f"/api/v1/projects/{project_id}/experiments/{exp_id}/snapshots").json()
    assert [item["snapshot_number"] for item in history] == [2, 1]

    # 10. Direct ORM tampering on ExperimentSnapshot fails closed.
    with Session(engine) as db:
        row = db.scalar(select(ExperimentSnapshot).where(ExperimentSnapshot.snapshot_number == 1))
        assert row is not None
        row.repeats = 99
        with pytest.raises(AppError) as exc_info:
            db.commit()
        assert exc_info.value.code == ErrorCode.SNAPSHOT_IMMUTABLE
        db.rollback()


def test_cross_tenant_and_foreign_source_references_return_404(exp_api) -> None:
    client: TestClient = exp_api["client"]
    project_id = exp_api["project_id"]
    foreign_source_id = exp_api["foreign_source_id"]

    # Owner referencing another user's source_id -> 404 NOT_FOUND.
    bad_ref = client.post(
        f"/api/v1/projects/{project_id}/experiments",
        json={
            "name": "IDOR Probe",
            "config": {
                "source_id": str(foreign_source_id),
                "source_revision": 1,
                "function_names": ["add"],
                "models": [{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
                "strategies": ["L1"],
                "repeats": 1,
            },
        },
    )
    assert bad_ref.status_code == 404

    # Another user accessing owner's project experiments -> 404 NOT_FOUND.
    exp_api["state"]["user_id"] = exp_api["other_id"]
    assert client.get(f"/api/v1/projects/{project_id}/experiments").status_code == 404


def test_project_experiment_list_summary_filters_and_paging(exp_api) -> None:
    """#83 (FR-PRJ-003): status, run counts, status filter, created_at order, paging, X-Total-Count."""
    client: TestClient = exp_api["client"]
    project_id = exp_api["project_id"]
    url = f"/api/v1/projects/{project_id}/experiments"
    for name in ["First", "Second", "Third"]:
        created = client.post(url, json={
            "name": name,
            "config": {
                "source_id": str(exp_api["source_id"]),
                "source_revision": 1,
                "function_names": ["add"],
                "models": [{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
                "strategies": ["L1"],
            },
        })
        assert created.status_code == 201

    listed = client.get(url)
    assert listed.status_code == 200
    assert listed.headers["X-Total-Count"] == "3"
    first = listed.json()[0]
    assert first["name"] == "Third"
    assert (first["status"], first["runs_total"], first["runs_done"], first["runs_failed"]) == (
        "DRAFT", 0, 0, 0,
    )

    page = client.get(url, params={"order": "asc", "limit": 1, "offset": 1})
    assert [e["name"] for e in page.json()] == ["Second"]
    assert page.headers["X-Total-Count"] == "3"
    none_ready = client.get(url, params={"status": "READY"})
    assert (none_ready.json(), none_ready.headers["X-Total-Count"]) == ([], "0")

    projects = client.get("/api/v1/projects").json()
    assert next(p["experiment_count"] for p in projects if p["id"] == str(project_id)) == 3

    for params, field in [({"status": "DONE"}, "status"), ({"limit": 101}, "limit"),
                          ({"offset": -1}, "offset"), ({"order": "up"}, "order")]:
        bad = client.get(url, params=params)
        assert bad.status_code == 422, params
        assert bad.json()["detail"]["code"] == "INPUT_INVALID"
        assert field in bad.json()["detail"]["fields"]

    exp_api["state"]["user_id"] = exp_api["other_id"]
    foreign = client.get(url)
    assert foreign.status_code == 404
    assert foreign.json()["detail"]["code"] == "NOT_FOUND"



def _csv_config(api):
    with Session(api["engine"]) as db:
        svc = DatasetService(db)
        version = svc.create(api["owner_id"],api["project_id"],[
            {"row_number":n,"task_id":f"case-{n}","function_name":"add",
             "python_source":f"def add(x):\n    return x + {delta}\n",
             "input_data":f"[{n}]","expected_output":str(n+delta)}
            for n,delta in [(2,1),(3,2),(4,1)]
        ])
        chosen = svc.select(api["owner_id"],api["project_id"],version.dataset_id,[2,3,4])
        return {"dataset_id":str(chosen.dataset_id),"dataset_revision":chosen.revision,
                "function_names":["add"],"models":[{"provider":"groq","model":"test-model"}],
                "strategies":["L1"],"repeats":1}


def _approve_fixture(api, strategy="L1", **protocol):
    client = api["client"]
    base = f"/api/v1/projects/{api['project_id']}"
    assert client.put(f"{base}/ai-configs/groq", json={
        "default_model":"test-model","api_key":uuid.uuid4().hex,
    }).status_code == 200
    versions = f"{base}/prompts/{strategy}/versions"
    draft = client.post(versions,json={"user_template":"{function_name} {function_signature}\n{function_code}\n{csv_cases}", **protocol})
    assert draft.status_code == 201
    assert client.post(f"{versions}/{draft.json()['version']}/approve").status_code == 200


@pytest.mark.parametrize("linked,origin,expected", [
    (False, None, 200), (True, None, 422), (True, "embedded", 200), (False, "reference", 422),
])
def test_csv_only_validates_legacy_dataset_rows(exp_api, linked, origin, expected):
    cfg = _csv_config(exp_api)
    _approve_fixture(exp_api)
    with Session(exp_api["engine"]) as db:
        version = db.scalar(select(DatasetVersion).where(
            DatasetVersion.dataset_id == uuid.UUID(cfg["dataset_id"]),
            DatasetVersion.revision == cfg["dataset_revision"],
        ))
        rows = [{k: v for k, v in row.items() if k not in {"has_embedded_source", "source_origin"}}
                for row in version.rows]
        if origin:
            for row in rows:
                row["source_origin"] = origin
        db.execute(update(DatasetVersion).where(DatasetVersion.id == version.id).values(
            rows=rows, reference_source_id=exp_api["source_id"] if linked else None,
            reference_revision=1 if linked else None,
        ))
        db.commit()
    base = f"/api/v1/projects/{exp_api['project_id']}/experiments"
    result = exp_api["client"].post(f"{base}/validate", json=cfg)
    assert result.status_code == expected
    if expected == 200:
        assert result.json()["run_count"] == 2
    else:
        assert "selected_rows" in result.json()["detail"]["fields"]


def test_csv_only_distinguishes_source_identity_and_renders_each_case(exp_api,tmp_path):
    import hashlib

    from app.core.config import Settings
    from app.infrastructure.llm.mock import MockLLMAdapter, MockSuccess
    from app.modules.experiments.frozen import verify_snapshot_hash
    from app.modules.experiments.repository import ExperimentRepository
    from app.modules.generation.schemas import GenerationStartInput
    from app.modules.generation.service import GenerationExecutionService, GenerationService

    client = exp_api["client"]
    base = f"/api/v1/projects/{exp_api['project_id']}/experiments"
    config = _csv_config(exp_api)
    _approve_fixture(exp_api)
    validation = client.post(f"{base}/validate",json=config).json()
    assert validation["can_freeze"] and validation["run_count"] == 2
    assert validation["normalized_config"]["selected_rows"] == [2,3,4]
    exp = client.post(base,json={"name":"Case grouping","config":config}).json()
    assert exp["run_count"] == client.get(base).json()[0]["run_count"] == 2
    path = f"{base}/{exp['id']}/snapshots"
    response = client.post(path)
    assert response.status_code == 201
    snap = response.json()
    assert snap["input_mode"] == "CSV_ONLY"
    assert all(snap[key] is None for key in ("source_id","source_revision","source_sha256","frozen_code"))
    assert snap["run_count"] == len(snap["runs"]) == 2
    assert [fn["row_numbers"] for fn in snap["frozen_functions"]] == [[2,4],[3]]
    assert len({run["target_source_sha256"] for run in snap["runs"]}) == 2
    for row in snap["frozen_rows"]:
        assert row["source_sha256"] == row["target_source_sha256"] == hashlib.sha256(row["python_source"].encode()).hexdigest()
        assert row["expected_output_provenance"] == "csv"
        assert row["input_data"] == [row["row_number"]]
    prompt = snap["frozen_prompts"]["L1"]
    assert prompt["origin"] == "USER_CUSTOM" and prompt["schema_version"] == "pytest-module/v1"
    assert len(prompt["output_schema_sha256"]) == 64
    assert client.post(path).json()["snapshot_sha256"] == snap["snapshot_sha256"]
    with Session(exp_api["engine"]) as db:
        repo = ExperimentRepository(db)
        sid = uuid.UUID(snap["id"])
        snapshot = repo.get_snapshot(uuid.UUID(exp["id"]),sid)
        assert verify_snapshot_hash(snapshot, repo.list_runs(sid))
        vault = app.dependency_overrides[get_vault]()
        service = GenerationService(db,vault=vault)
        launch = service.start_generation(exp_api["owner_id"],exp_api["project_id"],GenerationStartInput(snapshot_id=sid,request_id="csv"))
        adapter = MockLLMAdapter(steps=[MockSuccess(content=json.dumps({"test_module": "def test_add():\n    assert add(1) > 0\n"}))]*2)
        worker = GenerationExecutionService(db,vault=vault,registry=MockLLMAdapter.build_registry(adapter),
                                           settings=Settings(artifact_dir=str(tmp_path)))
        assert worker.execute_job(launch.job_id).status == "COMPLETED"
        runs = service.get_dashboard(exp_api["owner_id"],exp_api["project_id"]).runs
        for run, planned in zip(runs,snap["runs"],strict=True):
            assert run.target_source_sha256 == planned["target_source_sha256"]
            assert run.attempts[0].rendered_prompt_sha256 == planned["rendered_prompt_sha256"]
    first, second = (call.user_prompt for call in adapter.calls)
    assert "return x + 1" in first and "case-2" in first and "case-4" in first and "case-3" not in first
    assert "return x + 2" in second and "case-3" in second and "case-2" not in second and "case-4" not in second


@pytest.mark.parametrize("with_source", [False,True])
def test_rows_must_belong_to_selected_functions_on_every_write(exp_api,with_source):
    from app.modules.experiments.models import Experiment

    client = exp_api["client"]
    base = f"/api/v1/projects/{exp_api['project_id']}/experiments"
    cfg = _csv_config(exp_api)
    if with_source:
        cfg.update(source_id=str(exp_api["source_id"]), source_revision=1,
                   dataset_id=str(exp_api["dataset_id"]), dataset_revision=exp_api["dataset_rev"],
                   selected_rows=[2])
    invalid = {**cfg,"function_names":["subtract"]}
    exp = client.post(base,json={"name":"Valid","config":cfg}).json()
    path = f"{base}/{exp['id']}"
    responses = [client.post(f"{base}/validate",json=invalid),
                 client.post(base,json={"name":"Mismatch","config":invalid}),
                 client.patch(path,json={"config":invalid})]
    with Session(exp_api["engine"]) as db:
        db.get(Experiment,uuid.UUID(exp["id"])).draft_config = invalid
        db.commit()
    responses.append(client.post(f"{path}/snapshots"))
    for response in responses:
        assert response.status_code == 422
        assert "selected_rows" in response.json()["detail"]["fields"]
    assert client.get(f"{path}/snapshots").json() == []


def test_csv_only_selection_limits_and_protocol_mismatch(exp_api):
    cfg = _csv_config(exp_api)
    client = exp_api["client"]
    base = f"/api/v1/projects/{exp_api['project_id']}/experiments"
    for change in ({"selected_rows":[]},{"selected_rows":[100]},{"function_names":["add","missing"]},
                   {"dataset_id":str(exp_api["dataset_id"]),"dataset_revision":exp_api["dataset_rev"]}):
        result = client.post(f"{base}/validate",json={**cfg,**change})
        assert result.status_code == 422 and result.json()["detail"]["code"] == "INPUT_INVALID"
    limit = client.post(f"{base}/validate",json={**cfg,"repeats":501})
    assert limit.json()["detail"]["code"] == "EXPERIMENT_RUN_LIMIT"
    _approve_fixture(exp_api)
    _approve_fixture(exp_api,"L2",output_schema={"type":"object","properties":{"x":{"type":"integer"}}})
    cfg["strategies"] = ["L1","L2"]
    assert client.post(f"{base}/validate",json=cfg).status_code == 422
    exp = client.post(base,json={"name":"Protocol mismatch","config":cfg}).json()
    blocked = client.post(f"{base}/{exp['id']}/snapshots")
    assert blocked.status_code == 422 and "strategies" in blocked.json()["detail"]["fields"]
