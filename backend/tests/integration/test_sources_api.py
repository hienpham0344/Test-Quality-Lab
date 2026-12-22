import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.infrastructure.database.base import Base
from app.infrastructure.database.session import get_db
from app.main import app
from app.modules.auth.dependencies import current_user
from app.modules.auth.models import User
from app.modules.projects.service import ProjectService
from app.modules.sources.models import Source  # noqa: F401 — register metadata


@pytest.fixture
def api():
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
        project_id = ProjectService(db).create(owner_id, "Project", None).id

    def db_override():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[current_user] = lambda: User(
        id=owner_id, email="owner@example.com", password_digest="unused"
    )
    with TestClient(app) as client:
        yield client, project_id, owner_id, other_id
    app.dependency_overrides.clear()
    engine.dispose()


def test_python_upload_preflight_allows_filename(api):
    client, project_id, _, _ = api
    response = client.options(
        f"/api/v1/projects/{project_id}/sources",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type, x-filename",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    allowed = response.headers["access-control-allow-headers"].lower().split(",")
    assert "x-filename" in {name.strip() for name in allowed}


def test_paste_upload_and_read_immutable_versions(api):
    client, project_id, _, _ = api
    base = f"/api/v1/projects/{project_id}/sources"
    created = client.post(base, json={"code": "def one():\n    return 1\n"})
    assert created.status_code == 201
    assert created.json()["revision"] == 1
    assert created.json()["functions"] == [{"name": "one", "line": 1, "signature": "one()"}]
    assert created.json()["origin"] == "PASTE"
    source_id = created.json()["source_id"]

    uploaded = client.post(
        f"{base}/{source_id}/versions",
        content=b"def two():\n    return 2\n",
        headers={"Content-Type": "text/x-python"},
    )
    assert uploaded.status_code == 201
    assert uploaded.json()["revision"] == 2
    assert uploaded.json()["origin"] == "FILE"
    assert [item["revision"] for item in client.get(f"{base}/{source_id}/versions").json()] == [
        1,
        2,
    ]
    assert (
        client.get(f"{base}/{source_id}/versions/1").json()["code"] == "def one():\n    return 1\n"
    )
    assert (
        client.get(f"{base}/{source_id}/versions/2").json()["code"] == "def two():\n    return 2\n"
    )
    assert len(client.get(base).json()) == 1


def test_source_api_rejects_bad_inputs_without_creating_versions(api):
    client, project_id, _, _ = api
    base = f"/api/v1/projects/{project_id}/sources"
    assert (
        client.post(
            base, content=b"x" * (1024 * 1024 + 1), headers={"Content-Type": "text/x-python"}
        ).status_code
        == 413
    )
    assert client.post(base, json={"code": "import os\ndef f(): pass\n"}).status_code == 422
    assert client.post(base, json={"code": "def broken(:\n"}).status_code == 422
    assert client.post(base, json={"code": "def f(): pass", "extra": 1}).status_code == 422
    assert (
        client.post(
            base, content=b"def f(): pass", headers={"Content-Type": "text/plain"}
        ).status_code
        == 415
    )
    assert client.get(base).json() == []


def test_source_api_hides_other_users_projects(api):
    client, project_id, _, other_id = api
    base = f"/api/v1/projects/{project_id}/sources"
    source_id = client.post(base, json={"code": "def f(): pass\n"}).json()["source_id"]
    app.dependency_overrides[current_user] = lambda: User(
        id=other_id, email="other@example.com", password_digest="unused"
    )
    assert client.get(base).status_code == 404
    assert client.get(f"{base}/{source_id}/versions").status_code == 404
    assert client.get(f"{base}/{source_id}/versions/1").status_code == 404
    assert client.post(base, json={"code": "def f(): pass\n"}).status_code == 404
    assert (
        client.post(f"{base}/{source_id}/versions", json={"code": "def g(): pass\n"}).status_code
        == 404
    )


@pytest.mark.parametrize("headers,status", [
    ({"X-Filename": "example.txt"}, 422),
    ({"Content-Disposition": 'attachment; filename="file.py.exe"'}, 422),
    ({"X-Filename": "ok.py", "Content-Disposition": "attachment; filename=bad.txt"}, 422),
    ({"Content-Disposition": "attachment; filename*=UTF-8''bad%2Etxt"}, 422),
    ({"X-Filename": "ok.py"}, 201),
    ({"Content-Disposition": 'attachment; filename="source.py"'}, 201),
    ({}, 201),
])
def test_file_origin_and_optional_filename(api, headers, status):
    client, project_id, _, _ = api
    base = f"/api/v1/projects/{project_id}/sources"
    response = client.post(base, content=b"def f(x, y): return x + y",
                           headers={"Content-Type": "application/octet-stream", **headers})
    assert response.status_code == status
    if status == 201:
        assert response.json()["origin"] == "FILE"
        assert response.json()["functions"][0]["signature"] == "f(x, y)"
    else:
        assert response.json()["detail"]["code"] == "INPUT_INVALID"
        assert "filename" in response.json()["detail"]["fields"]
        assert client.get(base).json() == []


@pytest.mark.parametrize("code,expected", [
    ("def f(a, a): return a", "SOURCE_SYNTAX"),
    ("def f(x=eval): return x", "SOURCE_UNSUPPORTED"),
    ("def f(): pass\ndef f(): pass", "INPUT_INVALID"),
    ("", "INPUT_INVALID"),
    ("".join(f"def f{i}(): pass\n" for i in range(501)), "INPUT_INVALID"),
])
def test_source_errors_have_structured_fields(api, code, expected):
    client, project_id, _, _ = api
    base = f"/api/v1/projects/{project_id}/sources"
    response = client.post(base, json={"code": code})
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == expected and detail["message"] and detail["fields"]["code"]
    assert client.get(base).json() == []


@pytest.mark.parametrize("media_type,size,status", [
    ("application/octet-stream", 1024 * 1024 + 1, 413), ("text/plain", 1, 415)
])
def test_source_transport_error_envelope(api, media_type, size, status):
    client, project_id, _, _ = api
    response = client.post(f"/api/v1/projects/{project_id}/sources", content=b"x" * size,
                           headers={"Content-Type": media_type})
    assert response.status_code == status
    detail = response.json()["detail"]
    assert detail["code"] == "INPUT_INVALID" and detail["message"] and detail["fields"]["code"]
