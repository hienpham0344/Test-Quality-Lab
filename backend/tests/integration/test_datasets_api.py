import hashlib
import json
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.srs_contracts import CSV_MAX_REQUEST_BYTES
from app.infrastructure.database.base import Base
from app.infrastructure.database.session import get_db
from app.main import app
from app.modules.auth.dependencies import current_user
from app.modules.auth.models import User
from app.modules.datasets.constants import MAX_JSON_NESTING_DEPTH
from app.modules.datasets.models import Dataset, DatasetVersion  # noqa: F401 - register tables
from app.modules.projects.service import ProjectService
from app.modules.sources.models import Source  # noqa: F401 - register tables


@pytest.fixture
def api():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    owner_id, other_id = uuid.uuid4(), uuid.uuid4()
    with Session(engine) as db:
        db.add_all([User(id=owner_id, email="owner@example.com", password_digest="unused"), User(id=other_id, email="other@example.com", password_digest="unused")])
        db.commit()
        project_id = ProjectService(db).create(owner_id, "Project", None).id

    def db_override():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[current_user] = lambda: User(id=owner_id, email="owner@example.com", password_digest="unused")
    with TestClient(app) as client:
        yield client, project_id, owner_id, other_id
    app.dependency_overrides.clear()
    engine.dispose()


def test_preview_select_link_and_immutable_versions(api):
    client, project_id, _, _ = api
    base = f"/api/v1/projects/{project_id}/datasets"
    created = client.post(base, json={"rows": [
        {"row_number": 2, "task_id": "P01", "function_name": "f"},
        {"row_number": 3, "task_id": "P02", "function_name": "g", "python_source": "def g(): return 0", "expected_output": "0"},
        {"row_number": 4, "task_id": "P03", "function_name": "bad", "python_source": "def bad(:"},
    ]})
    assert created.status_code == 201
    dataset_id = created.json()["dataset_id"]
    assert [r["status"] for r in created.json()["rows"]] == ["preview_only", "valid", "invalid"]
    assert created.json()["rows"][0]["runtime_status"] == "N/A"
    assert created.json()["rows"][1]["expected_output"] == 0
    assert "python_source" not in created.json()["rows"][1]
    refused = client.post(f"{base}/{dataset_id}/selection", json={"row_numbers": [2]})
    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == "CSV_ROW_INVALID"
    selected = client.post(f"{base}/{dataset_id}/selection", json={"row_numbers": [3]})
    assert selected.status_code == 200
    assert selected.json()["revision"] == 2
    assert selected.json()["selected_rows"] == [3]

    source = client.post(f"/api/v1/projects/{project_id}/sources", json={"code": "def f(): return 1\n"})
    assert source.status_code == 201
    linked = client.post(f"{base}/{dataset_id}/reference", json={"source_id": source.json()["source_id"], "revision": 1})
    assert linked.status_code == 200
    assert linked.json()["revision"] == 3
    assert linked.json()["rows"][0]["status"] == "valid"
    assert linked.json()["selected_rows"] == [3]
    assert client.get(f"{base}/{dataset_id}/versions/1").json()["rows"][0]["status"] == "preview_only"
    assert client.get(f"{base}/{dataset_id}/versions/0").status_code == 404
    assert client.get(f"{base}/{dataset_id}").json()["revision"] == 3
    assert len(client.get(base).json()) == 1


def test_dataset_api_hides_other_owners_and_rejects_bad_selection(api):
    client, project_id, _, other_id = api
    base = f"/api/v1/projects/{project_id}/datasets"
    created = client.post(base, json={"rows": [{"row_number": 2, "function_name": "f", "python_source": "def f(): pass"}]})
    dataset_id = created.json()["dataset_id"]
    assert client.post(f"{base}/{dataset_id}/selection", json={"row_numbers": []}).status_code == 422
    assert client.post(f"{base}/{dataset_id}/selection", json={"row_numbers": [2, 2]}).status_code == 422
    invalid_schema = client.post(base, json={"rows": [{"row_number": 2}, {"row_number": 2}]})
    assert invalid_schema.status_code == 422
    assert invalid_schema.json()["detail"]["code"] == "CSV_SCHEMA"
    assert client.post(f"{base}/{dataset_id}/reference", json={"source_id": str(uuid.uuid4()), "revision": 1}).status_code == 404
    app.dependency_overrides[current_user] = lambda: User(id=other_id, email="other@example.com", password_digest="unused")
    assert client.get(base).status_code == 404
    assert client.get(f"{base}/{dataset_id}").status_code == 404
    assert client.get(f"{base}/{dataset_id}/versions/1").status_code == 404
    assert client.post(f"{base}/{dataset_id}/selection", json={"row_numbers": [2]}).status_code == 404
    assert client.post(base, json={"rows": [{"row_number": 2, "function_name": "f"}]}).status_code == 404


def test_dataset_api_rejects_wrong_media_type_and_large_body_with_structured_errors(api):
    client, project_id, _, _ = api
    base = f"/api/v1/projects/{project_id}/datasets"
    wrong_type = client.post(base, content=b"a,b\n", headers={"Content-Type": "text/csv"})
    assert wrong_type.status_code == 415
    assert wrong_type.json()["detail"]["code"] == "CSV_SCHEMA"
    too_large = client.post(
        base, content=b"x" * (20 * 1024 * 1024 + 1), headers={"Content-Type": "application/json"}
    )
    assert too_large.status_code == 413
    assert too_large.json()["detail"]["code"] == "CSV_SCHEMA"


def test_csv_preview_does_not_persist_and_import_uses_existing_dataset_flow(api):
    client, project_id, _, _ = api
    base = f"/api/v1/projects/{project_id}/datasets"
    data = (
        '\ufeffID;Function;Code;Expected;Input\r\n'
        'P01;f;"def f():\r\n    return 0";0;false\r\n'
        '\r\nP02;g;;null;\r\n'
        'P03;;def h(): pass;;\r\n'
    ).encode()
    headers = {"Content-Type": "text/csv; charset=utf-8"}
    preview = client.post(f"{base}/preview", content=data, headers=headers)
    assert preview.status_code == 200
    assert preview.json()["headers"] == ["ID", "Function", "Code", "Expected", "Input"]
    assert preview.json()["delimiter"] == ";"
    assert preview.json()["row_count"] == 3
    assert [row["row_number"] for row in preview.json()["preview_rows"]] == [2, 5, 6]
    assert client.get(base).json() == []
    params = {"mapping": json.dumps({
        "task_id": "ID", "function_name": "Function", "python_source": "Code",
        "expected_output": "Expected", "input_data": "Input",
    })}
    imported = client.post(f"{base}/import", params=params, content=data, headers=headers)
    assert imported.status_code == 201
    version = imported.json()
    assert [row["status"] for row in version["rows"]] == ["valid", "preview_only", "invalid"]
    assert version["rows"][0]["expected_output"] == 0
    assert version["rows"][0]["input_data"] is False
    assert version["rows"][1]["expected_output"] is None
    assert version["rows"][1]["expected_output_provenance"] == "csv"
    assert all(row["execution_enabled"] is False for row in version["rows"])
    assert all("python_source" not in row for row in version["rows"])
    dataset_id = version["dataset_id"]
    selected = client.post(f"{base}/{dataset_id}/selection", json={"row_numbers": [2]})
    assert selected.status_code == 200
    assert selected.json()["revision"] == 2
    assert selected.json()["selected_rows"] == [2]
    assert client.get(f"{base}/{dataset_id}/versions/1").json() == version


def test_csv_preview_is_bounded_but_validates_all_rows(api):
    client, project_id, _, _ = api
    url = f"/api/v1/projects/{project_id}/datasets/preview"
    data = b"function_name,note\n" + b"f,ok\n" * 25
    headers = {"Content-Type": "application/octet-stream"}
    preview = client.post(url, content=data, headers=headers)
    assert preview.status_code == 200
    assert preview.json()["row_count"] == 25
    assert len(preview.json()["preview_rows"]) == 20
    malformed = client.post(url, content=data + b'bad,"unclosed\n', headers=headers)
    assert malformed.status_code == 422
    assert "rows.27" in malformed.json()["detail"]["fields"]


@pytest.mark.parametrize("mapping", [
    None, "not JSON", "{}", '{"function_name":"absent"}',
    '{"function_name":"name","\\ud800":"name"}',
])
def test_csv_import_rejects_invalid_mapping_without_persisting(api, mapping):
    client, project_id, _, _ = api
    base = f"/api/v1/projects/{project_id}/datasets"
    response = client.post(
        f"{base}/import", params={"mapping": mapping} if mapping is not None else {},
        content=b"name\nf\n", headers={"Content-Type": "text/csv"},
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "CSV_SCHEMA"
    assert response.json()["detail"]["fields"]
    assert client.get(base).json() == []


@pytest.mark.parametrize("action", ["preview", "import"])
@pytest.mark.parametrize("data", [b"\xff", b"name,name\nf,g\n", b'name,note\nf,"missing end\n'])
def test_csv_endpoints_report_encoding_and_schema_errors(api, action, data):
    client, project_id, _, _ = api
    base = f"/api/v1/projects/{project_id}/datasets"
    response = client.post(
        f"{base}/{action}", params={"mapping": '{"function_name":"name"}'},
        content=data, headers={"Content-Type": "text/csv"},
    )
    assert response.status_code == 422
    if action == "import" and data.startswith(b"name,name"):
        assert response.json()["detail"]["code"] == "INPUT_INVALID"
        assert "mapping.function_name" in response.json()["detail"]["fields"]
    else:
        assert response.json()["detail"]["code"] == "CSV_SCHEMA"
    assert client.get(base).json() == []


@pytest.mark.parametrize("action", ["preview", "import"])
def test_csv_endpoints_require_auth_and_owned_project(api, action):
    client, project_id, _, other_id = api
    base = f"/api/v1/projects/{project_id}/datasets"
    kwargs = {
        "params": {"mapping": '{"function_name":"name"}'},
        "content": b"name\nf\n", "headers": {"Content-Type": "text/csv"},
    }
    app.dependency_overrides[current_user] = lambda: User(
        id=other_id, email="other@example.com", password_digest="unused"
    )
    assert client.post(f"{base}/{action}", **kwargs).status_code == 404
    missing = f"/api/v1/projects/{uuid.uuid4()}/datasets/{action}"
    assert client.post(missing, **kwargs).status_code == 404
    del app.dependency_overrides[current_user]
    assert client.post(f"{base}/{action}", **kwargs).status_code == 401


@pytest.mark.parametrize("action", ["preview", "import"])
def test_csv_endpoints_bound_upload_size_and_reject_wrong_media_type(api, action, monkeypatch):
    import app.modules.datasets.router as dataset_router

    client, project_id, _, _ = api
    url = f"/api/v1/projects/{project_id}/datasets/{action}"
    params = {"mapping": '{"function_name":"name"}'}
    wrong_type = client.post(url, params=params, json={"csv": "name\nf\n"})
    assert wrong_type.status_code == 415
    assert wrong_type.json()["detail"]["code"] == "CSV_SCHEMA"
    monkeypatch.setattr(dataset_router, "MAX_REQUEST_BYTES", 10)
    too_large = client.post(
        url, params=params, content=b"name\n" + b"f\n" * 4,
        headers={"Content-Type": "text/csv"},
    )
    assert too_large.status_code == 413
    assert too_large.json()["detail"]["code"] == "CSV_SCHEMA"


def test_csv_import_accepts_explicit_delimiter(api):
    client, project_id, _, _ = api
    response = client.post(
        f"/api/v1/projects/{project_id}/datasets/import",
        params={"mapping": '{"function_name":"name"}', "delimiter": ","},
        content=b"name,note;extra\nf,value;other\n", headers={"Content-Type": "text/csv"},
    )
    assert response.status_code == 201
    assert response.json()["rows"][0]["function_name"] == "f"


@pytest.fixture
def api_with_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    owner_id, other_id = uuid.uuid4(), uuid.uuid4()
    with Session(engine) as db:
        db.add_all([
            User(id=owner_id, email="owner@example.com", password_digest="unused"),
            User(id=other_id, email="other@example.com", password_digest="unused"),
        ])
        db.commit()
        project_id = ProjectService(db).create(owner_id, "Project", None).id

    def db_override():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[current_user] = lambda: User(
        id=owner_id, email="owner@example.com", password_digest="unused"
    )
    with TestClient(app) as client:
        yield client, project_id, owner_id, other_id, engine
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.mark.parametrize("linked", [False, True])
def test_selection_backfills_legacy_source_origin_only_on_new_revision(api_with_db, linked):
    client, pid, _, _, engine = api_with_db
    base = f"/api/v1/projects/{pid}"
    source = client.post(f"{base}/sources", json={"code": "def f(): return 1\n"}).json()
    dataset_id = uuid.uuid4()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = [
        {"row_number": 2, "function_name": "f", "status": "valid", "source_sha256": "a" * 64},
        {"row_number": 3, "function_name": "g", "status": "valid", "source_sha256": "b" * 64,
         "source_origin": "embedded"},
        {"row_number": 4, "status": "preview_only", "source_sha256": None},
    ]
    with Session(engine) as db:
        db.add(Dataset(id=dataset_id, project_id=pid, current_revision=1, created_at=now, updated_at=now))
        db.add(DatasetVersion(
            dataset_id=dataset_id, revision=1, sha256="0" * 64, input_rows=rows, rows=rows,
            selected_rows=[], created_at=now,
            reference_source_id=uuid.UUID(source["source_id"]) if linked else None,
            reference_revision=1 if linked else None,
        ))
        db.commit()
    path = f"{base}/datasets/{dataset_id}"
    result = client.post(f"{path}/selection", json={"row_numbers": [2, 3]})
    assert result.status_code == 200
    current = result.json()["rows"]
    assert [r["has_embedded_source"] for r in current] == [not linked, True, False]
    assert current[0]["source_origin"] == ("reference" if linked else "embedded")
    assert current[1]["source_origin"] == "embedded"
    assert client.get(f"{path}/versions/1").json()["rows"] == rows


def test_post_datasets_nested_surrogates_and_vietnamese_emoji_db_consistency(api_with_db):
    client, project_id, _, _, engine = api_with_db
    base = f"/api/v1/projects/{project_id}/datasets"

    created = client.post(
        base,
        json={
            "rows": [
                {
                    "row_number": 2,
                    "task_id": "VN-01",
                    "function_name": "valid_vn",
                    "task_title": "Hàm Tiếng Việt 😀",
                    "description": "Mô tả hợp lệ 🚀",
                    "python_source": "def valid_vn(): return 1",
                    "expected_output": r'"Xin chào \ud83d\ude00"',
                    "input_data": '{"khóa": "Tiếng Việt 👨‍👩‍👧"}',
                },
                {
                    "row_number": 3,
                    "task_id": "SUR-01",
                    "function_name": "bad_surrogate",
                    "python_source": "def bad_surrogate(): return 2",
                    "expected_output": r'{"bad": ["ok", "\ud800"]}',
                    "input_data": r'{"\udfff": [1, 2]}',
                },
            ]
        },
    )
    assert created.status_code == 201
    body = created.json()
    dataset_id = uuid.UUID(body["dataset_id"])
    assert body["revision"] == 1
    assert body["rows"][0]["status"] == "valid"
    assert body["rows"][0]["expected_output"] == "Xin chào 😀"
    assert body["rows"][0]["input_data"] == {"khóa": "Tiếng Việt 👨‍👩‍👧"}
    assert body["rows"][1]["status"] == "invalid"
    assert body["rows"][1]["expected_output"] is None
    assert body["rows"][1]["expected_output_provenance"] is None
    assert body["rows"][1]["input_data"] is None
    assert "expected_output must be valid JSON" in body["rows"][1]["reasons"]
    assert "input_data must be valid JSON" in body["rows"][1]["reasons"]

    with Session(engine) as db:
        datasets = db.scalars(select(Dataset)).all()
        versions = db.scalars(select(DatasetVersion).order_by(DatasetVersion.revision)).all()
        assert len(datasets) == 1
        assert datasets[0].id == dataset_id
        assert datasets[0].current_revision == 1
        assert len(versions) == 1
        assert versions[0].revision == 1
        assert versions[0].rows == body["rows"]
        json.dumps(versions[0].rows, ensure_ascii=False, allow_nan=False).encode("utf-8")
        json.dumps(versions[0].input_rows, ensure_ascii=False, allow_nan=False).encode("utf-8")

    fetched = client.get(f"{base}/{dataset_id}")
    assert fetched.status_code == 200
    assert fetched.json()["rows"][0]["expected_output"] == "Xin chào 😀"

    bad_select = client.post(f"{base}/{dataset_id}/selection", json={"row_numbers": [3]})
    assert bad_select.status_code == 422
    assert bad_select.json()["detail"]["code"] == "CSV_ROW_INVALID"
    with Session(engine) as db:
        assert db.get(Dataset, dataset_id).current_revision == 1
        assert len(db.scalars(select(DatasetVersion)).all()) == 1

    good_select = client.post(f"{base}/{dataset_id}/selection", json={"row_numbers": [2]})
    assert good_select.status_code == 200
    assert good_select.json()["revision"] == 2
    with Session(engine) as db:
        assert db.get(Dataset, dataset_id).current_revision == 2
        assert len(db.scalars(select(DatasetVersion)).all()) == 2

    source = client.post(
        f"/api/v1/projects/{project_id}/sources",
        json={"code": "def valid_vn(): return 1\ndef bad_surrogate(): return 2\n"},
    )
    assert source.status_code == 201
    linked = client.post(
        f"{base}/{dataset_id}/reference",
        json={"source_id": source.json()["source_id"], "revision": 1},
    )
    assert linked.status_code == 200
    assert linked.json()["revision"] == 3
    assert linked.json()["rows"][1]["status"] == "invalid"
    assert linked.json()["rows"][1]["expected_output"] is None
    with Session(engine) as db:
        assert db.get(Dataset, dataset_id).current_revision == 3
        assert len(db.scalars(select(DatasetVersion)).all()) == 3


@pytest.mark.parametrize(
    "raw_body",
    [
        b'{"rows":[{"row_number":2,"function_name":"f","description":"\\ud800"}]}',
        b'{"rows":[{"row_number":2,"function_name":"f","expected_output":NaN}]}',
    ],
)
def test_post_datasets_outer_json_surrogate_and_nonfinite_commit_zero_rows(api_with_db, raw_body):
    client, project_id, _, _, engine = api_with_db
    base = f"/api/v1/projects/{project_id}/datasets"

    resp = client.post(base, content=raw_body, headers={"Content-Type": "application/json"})
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "CSV_SCHEMA"

    with Session(engine) as db:
        assert db.scalars(select(Dataset)).all() == []
        assert db.scalars(select(DatasetVersion)).all() == []


def test_csv_import_surrogates_nan_and_vietnamese_emoji_db_consistency(api_with_db):
    client, project_id, _, _, engine = api_with_db
    base = f"/api/v1/projects/{project_id}/datasets"

    csv_text = (
        "ID,Fn,Code,Expected,Input,Desc\r\n"
        'VN-1,ok_fn,def ok_fn(): return 1,"""Xin chào 😀""","{""khóa"": ""Tiếng Việt 🚀""}",Mô tả Tiếng Việt\r\n'
        'BAD-1,sur_fn,def sur_fn(): return 2,"{""\\ud800"": 1}","[""ok"", ""\\udfff""]",row surrogate\r\n'
        "NAN-1,nan_fn,def nan_fn(): return 3,NaN,Infinity,row nonfinite\r\n"
    )
    mapping = json.dumps({
        "task_id": "ID",
        "function_name": "Fn",
        "python_source": "Code",
        "expected_output": "Expected",
        "input_data": "Input",
        "description": "Desc",
    })

    imported = client.post(
        f"{base}/import",
        params={"mapping": mapping},
        content=csv_text.encode("utf-8"),
        headers={"Content-Type": "text/csv; charset=utf-8"},
    )
    assert imported.status_code == 201
    v1 = imported.json()
    dataset_id = uuid.UUID(v1["dataset_id"])
    assert [row["status"] for row in v1["rows"]] == ["valid", "invalid", "invalid"]
    assert v1["rows"][0]["expected_output"] == "Xin chào 😀"
    assert v1["rows"][0]["input_data"] == {"khóa": "Tiếng Việt 🚀"}
    assert v1["rows"][0]["description"] == "Mô tả Tiếng Việt"
    assert v1["rows"][1]["expected_output"] is None
    assert v1["rows"][1]["input_data"] is None
    assert "expected_output must be valid JSON" in v1["rows"][1]["reasons"]
    assert "input_data must be valid JSON" in v1["rows"][1]["reasons"]
    assert v1["rows"][2]["expected_output"] is None
    assert v1["rows"][2]["input_data"] is None

    with Session(engine) as db:
        ds = db.get(Dataset, dataset_id)
        assert ds is not None
        assert ds.current_revision == 1
        versions = db.scalars(select(DatasetVersion)).all()
        assert len(versions) == 1
        json.dumps(versions[0].rows, ensure_ascii=False, allow_nan=False).encode("utf-8")
        json.dumps(versions[0].input_rows, ensure_ascii=False, allow_nan=False).encode("utf-8")

    selected = client.post(f"{base}/{dataset_id}/selection", json={"row_numbers": [2]})
    assert selected.status_code == 200
    assert selected.json()["revision"] == 2
    with Session(engine) as db:
        assert db.get(Dataset, dataset_id).current_revision == 2

    rejected = client.post(f"{base}/{dataset_id}/selection", json={"row_numbers": [3]})
    assert rejected.status_code == 422
    assert rejected.json()["detail"]["code"] == "CSV_ROW_INVALID"
    with Session(engine) as db:
        assert db.get(Dataset, dataset_id).current_revision == 2


def test_post_datasets_and_csv_import_excessive_nesting_depth_stay_201_and_readable(api_with_db):
    client, project_id, _, _, engine = api_with_db
    base = f"/api/v1/projects/{project_id}/datasets"

    ok_nested = "[" * MAX_JSON_NESTING_DEPTH + "1" + "]" * MAX_JSON_NESTING_DEPTH
    too_deep_list = "[" * 255 + "1" + "]" * 255
    too_deep_dict = '{"a":' * 255 + "1" + "}" * 255

    created = client.post(
        base,
        json={
            "rows": [
                {
                    "row_number": 2,
                    "function_name": "ok_fn",
                    "python_source": "def ok_fn(): return 1",
                    "expected_output": ok_nested,
                },
                {
                    "row_number": 3,
                    "function_name": "deep_fn",
                    "python_source": "def deep_fn(): return 2",
                    "expected_output": too_deep_list,
                    "input_data": too_deep_dict,
                },
            ]
        },
    )
    assert created.status_code == 201
    created_body = created.json()
    dataset_id = uuid.UUID(created_body["dataset_id"])
    assert [r["status"] for r in created_body["rows"]] == ["valid", "invalid"]
    assert created_body["rows"][0]["expected_output"] is not None
    assert created_body["rows"][1]["expected_output"] is None
    assert created_body["rows"][1]["input_data"] is None
    assert "expected_output must be valid JSON" in created_body["rows"][1]["reasons"]
    assert "input_data must be valid JSON" in created_body["rows"][1]["reasons"]

    fetched = client.get(f"{base}/{dataset_id}")
    assert fetched.status_code == 200
    assert fetched.json()["rows"] == created_body["rows"]

    csv_text = (
        "Fn,Code,Expected,Input\r\n"
        'ok_csv,def ok_csv(): return 1,"[1, 2]","{""k"": 1}"\r\n'
        f'deep_csv,def deep_csv(): return 2,{too_deep_list},"{too_deep_dict.replace(chr(34), chr(34) * 2)}"\r\n'
    )
    mapping = json.dumps({
        "function_name": "Fn",
        "python_source": "Code",
        "expected_output": "Expected",
        "input_data": "Input",
    })
    imported = client.post(
        f"{base}/import",
        params={"mapping": mapping},
        content=csv_text.encode("utf-8"),
        headers={"Content-Type": "text/csv; charset=utf-8"},
    )
    assert imported.status_code == 201
    imported_body = imported.json()
    imported_id = uuid.UUID(imported_body["dataset_id"])
    assert [r["status"] for r in imported_body["rows"]] == ["valid", "invalid"]
    assert imported_body["rows"][1]["expected_output"] is None
    assert imported_body["rows"][1]["input_data"] is None
    assert "expected_output must be valid JSON" in imported_body["rows"][1]["reasons"]
    assert "input_data must be valid JSON" in imported_body["rows"][1]["reasons"]

    fetched_csv = client.get(f"{base}/{imported_id}")
    assert fetched_csv.status_code == 200
    assert fetched_csv.json()["rows"] == imported_body["rows"]

    with Session(engine) as db:
        assert len(db.scalars(select(Dataset)).all()) == 2
        assert len(db.scalars(select(DatasetVersion)).all()) == 2


def test_link_reference_rejects_legacy_surrogate_input_rows_with_422_and_unchanged_db(api_with_db):
    client, project_id, _, _, engine = api_with_db
    base = f"/api/v1/projects/{project_id}/datasets"

    source = client.post(
        f"/api/v1/projects/{project_id}/sources",
        json={"code": "def f(): return 1\n"},
    )
    assert source.status_code == 201
    source_id = source.json()["source_id"]

    legacy_ds_id = uuid.uuid4()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with Session(engine) as db:
        db.add(
            Dataset(
                id=legacy_ds_id,
                project_id=project_id,
                current_revision=1,
                created_at=now,
                updated_at=now,
            )
        )
        db.add(
            DatasetVersion(
                id=uuid.uuid4(),
                dataset_id=legacy_ds_id,
                revision=1,
                sha256="0" * 64,
                input_rows=[{"row_number": 2, "function_name": "f", "description": "\ud800"}],
                rows=[{"row_number": 2, "function_name": "f", "status": "preview_only"}],
                selected_rows=[],
                created_at=now,
            )
        )
        db.commit()

    resp = client.post(
        f"{base}/{legacy_ds_id}/reference",
        json={"source_id": source_id, "revision": 1},
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "CSV_ROW_INVALID"

    with Session(engine) as db:
        assert db.get(Dataset, legacy_ds_id).current_revision == 1
        assert len(db.scalars(select(DatasetVersion).where(DatasetVersion.dataset_id == legacy_ds_id)).all()) == 1


@pytest.mark.parametrize("size", [1024 * 1024, 1024 * 1024 + 1, 20 * 1024 * 1024])
def test_csv_upload_exact_limit_and_bounded_original(api_with_db, size):
    client, project_id, _, _, engine = api_with_db
    base = f"/api/v1/projects/{project_id}/datasets"
    assert CSV_MAX_REQUEST_BYTES == 20 * 1024 * 1024
    prefix = b"\xef\xbb\xbfFn,ignored\r\nf,"
    data = prefix + b"x" * (size - len(prefix))
    assert len(data) == size
    headers = {"Content-Type": "text/csv"}
    params = {"mapping": '{"function_name":" fn "}'}
    response = client.post(f"{base}/import", params=params, content=data, headers=headers)
    assert response.status_code == 201
    version = response.json()
    assert version["schema_version"] == "csv-dataset/v1"
    assert version["delimiter"] == "," and version["mapping"] == {"function_name": "Fn"}
    digest = hashlib.sha256(data).hexdigest()
    for item in (version, client.get(base).json()[0], client.get(f"{base}/{version['dataset_id']}").json()):
        assert item["original_sha256"] == digest
        assert "original_csv" not in item
    with Session(engine) as db:
        dataset = db.scalar(select(Dataset))
        assert dataset.original_sha256 == digest
        assert dataset.original_csv == data
    if size == CSV_MAX_REQUEST_BYTES:
        for endpoint in ("preview", "import"):
            response = client.post(f"{base}/{endpoint}", params=params, content=data + b"x", headers=headers)
            assert response.status_code == 413
            assert response.json()["detail"]["code"] == "CSV_SCHEMA"
        assert len(client.get(base).json()) == 1


@pytest.mark.parametrize("data,mapping,fields", [
    (b"Fn,ID\nf,1\n", {"function_name": "fn", "task_id": " FN "},
     {"mapping.function_name", "mapping.task_id"}),
    (b"FN, fn \nf,g\n", {"function_name": "fn"}, {"headers", "mapping.function_name"}),
    (b"Fn,Val\nf,0\n", {"function_name": "Fn", "expected_output": "VAL", "input_data": "Val"},
     {"mapping.input_data", "mapping.expected_output"}),
])
def test_ambiguous_csv_mapping_rejected_without_writes(api, data, mapping, fields):
    client, project_id, _, _ = api
    base = f"/api/v1/projects/{project_id}/datasets"
    response = client.post(f"{base}/import", content=data, headers={"Content-Type": "text/csv"},
                           params={"mapping": json.dumps(mapping)})
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "INPUT_INVALID"
    assert set(detail["fields"]) == fields
    assert client.get(base).json() == []


def test_import_retains_metadata_and_isolates_unsafe_code_across_revisions(api):
    client, project_id, _, _ = api
    base = f"/api/v1/projects/{project_id}/datasets"
    data = b"\xef\xbb\xbf Function ;Code\r\nf;def f(): return 1\r\ng;def g(x=open): pass\r\nh;\r\n"
    response = client.post(
        f"{base}/import", content=data, headers={"Content-Type": "application/octet-stream"},
        params={"mapping": '{"function_name":"FUNCTION","python_source":" code "}',
                "schema_version": "csv-dataset/v2"},
    )
    assert response.status_code == 201
    version = response.json()
    assert [row["status"] for row in version["rows"]] == ["valid", "invalid", "preview_only"]
    assert version["rows"][1]["reasons"]
    path = f"{base}/{version['dataset_id']}"
    selected = client.post(f"{path}/selection", json={"row_numbers": [2]})
    assert selected.status_code == 200
    source = client.post(f"/api/v1/projects/{project_id}/sources", json={"code": "def h(): pass"})
    linked = client.post(f"{path}/reference", json={"source_id": source.json()["source_id"], "revision": 1})
    assert linked.status_code == 200
    assert [row["status"] for row in linked.json()["rows"]] == ["valid", "invalid", "valid"]
    for revision in (1, 2, 3):
        item = client.get(f"{path}/versions/{revision}").json()
        assert item["mapping"] == {"function_name": "Function", "python_source": "Code"}
        assert item["delimiter"] == ";" and item["schema_version"] == "csv-dataset/v2"
        assert item["original_sha256"] == hashlib.sha256(data).hexdigest()
        assert "original_csv" not in item


@pytest.mark.parametrize("schema", [" ", "x" * 65, "\x00"])
def test_invalid_schema_version_is_rejected_before_insert(api, schema):
    client, project_id, _, _ = api
    base = f"/api/v1/projects/{project_id}/datasets"
    response = client.post(f"{base}/import", content=b"name\nf\n", headers={"Content-Type": "text/csv"},
                           params={"mapping": '{"function_name":"name"}', "schema_version": schema})
    assert response.status_code == 422
    assert "schema_version" in response.json()["detail"]["fields"]
    assert client.get(base).json() == []
