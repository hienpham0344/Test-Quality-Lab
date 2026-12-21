import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.clock import utcnow
from app.core.exceptions import AppError, ErrorCode
from app.infrastructure.database.base import Base
from app.infrastructure.database.session import get_db
from app.main import app
from app.modules.audit.models import AuditEvent
from app.modules.auth.dependencies import current_user
from app.modules.auth.models import User
from app.modules.projects.service import ProjectService
from app.modules.prompts.models import PromptTemplate, PromptVersion
from app.modules.prompts.repository import PromptRepository


@pytest.fixture
def prompt_api():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    owner_id, other_id = uuid.uuid4(), uuid.uuid4()
    with Session(engine) as db:
        db.add_all(
            [
                User(id=owner_id, email="author@example.com", password_digest="unused"),
                User(id=other_id, email="other@example.com", password_digest="unused"),
            ]
        )
        db.commit()
        project_id = ProjectService(db).create(owner_id, "Prompt Project", None).id

    state = {"user_id": owner_id}

    def db_override():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[current_user] = lambda: User(
        id=state["user_id"], email="active@example.com", password_digest="unused"
    )
    with TestClient(app) as client:
        yield client, engine, project_id, owner_id, other_id, state
    app.dependency_overrides.clear()


def test_default_l1_to_l5_slots_are_unapproved_and_block_rendering(prompt_api) -> None:
    client, _, project_id, *_ = prompt_api
    res = client.get(f"/api/v1/projects/{project_id}/prompts")
    assert res.status_code == 200
    items = res.json()
    assert [item["strategy"] for item in items] == ["L1", "L2", "L3", "L4", "L5"]
    assert all(item["approved_version"] is None for item in items)
    assert all(item["status"] == "UNAPPROVED" for item in items)

    blocked = client.post(
        f"/api/v1/projects/{project_id}/prompts/L1/render",
        json={"context": {"function_name": "add", "function_code": "def add(a, b): return a + b"}},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "PROMPT_NOT_APPROVED"


@pytest.mark.parametrize("suffix", ["", "/readiness", "/L1/render"])
def test_slot_bootstrap_recovers_from_a_competing_insert(prompt_api, monkeypatch, suffix) -> None:
    client, engine, project_id, *_ = prompt_api
    base = f"/api/v1/projects/{project_id}/prompts"
    winner_id = uuid.uuid4()
    with Session(engine) as db:
        db.add(
            PromptTemplate(
                id=winner_id,
                project_id=project_id,
                strategy="L3",
                title="Existing L3 slot",
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        db.commit()

    list_templates = PromptRepository.list_templates
    stale_read = True

    def list_with_stale_first_read(self, selected_project_id):
        nonlocal stale_read
        if stale_read and selected_project_id == project_id:
            # Simulate reading before the competing commit, then hitting a real unique constraint.
            stale_read = False
            return []
        return list_templates(self, selected_project_id)

    monkeypatch.setattr(PromptRepository, "list_templates", list_with_stale_first_read)
    if suffix == "/L1/render":
        # Rendering and experiment validation both resolve an approved version through bootstrap.
        recovered = client.post(f"{base}{suffix}", json={"context": {}})
        assert recovered.status_code == 409
        assert recovered.json()["detail"]["code"] == "PROMPT_NOT_APPROVED"
    else:
        recovered = client.get(f"{base}{suffix}")
        assert recovered.status_code == 200
        if suffix == "/readiness":
            assert recovered.json()["missing_strategies"] == ["L1", "L2", "L3", "L4", "L5"]
        else:
            assert len(recovered.json()) == 5

    slots = client.get(base).json()
    assert [slot["strategy"] for slot in slots] == ["L1", "L2", "L3", "L4", "L5"]
    assert slots[2]["id"] == str(winner_id)
    assert client.get(base).json() == slots


def test_version_lifecycle_approval_deprecation_and_immutability(prompt_api) -> None:
    client, engine, project_id, owner_id, *_ = prompt_api
    base = f"/api/v1/projects/{project_id}/prompts"

    v1_res = client.post(
        f"{base}/L1/versions",
        json={
            "system_template": "Test generator v1",
            "user_template": "Write pytest tests for {function_name}:\n{function_code}",
            "notes": "Test fixture template v1 (non-official)",
        },
    )
    assert v1_res.status_code == 201
    v1 = v1_res.json()
    assert v1["version"] == 1
    assert v1["status"] == "UNAPPROVED"
    assert v1["required_variables"] == ["function_code", "function_name"]

    assert (
        client.post(
            f"{base}/L1/render",
            json={"context": {"function_name": "add", "function_code": "def add(a, b): return a + b"}},
        ).status_code
        == 409
    )

    app_v1 = client.post(f"{base}/L1/versions/1/approve")
    assert app_v1.status_code == 200
    assert app_v1.json()["status"] == "APPROVED"

    rendered_res = client.post(
        f"{base}/L1/render",
        json={"context": {"function_name": "add", "function_code": "def add(a, b): return a + b"}},
    )
    assert rendered_res.status_code == 200
    rendered = rendered_res.json()
    assert rendered["strategy"] == "L1"
    assert rendered["version"] == 1
    assert rendered["template_sha256"] == v1["sha256"]
    assert "Write pytest tests for add:" in rendered["rendered_user"]

    v2_res = client.post(
        f"{base}/L1/versions",
        json={
            "system_template": "Test generator v2",
            "user_template": "Write edge-case tests for {function_name}:\n{function_code}",
        },
    )
    assert v2_res.status_code == 201
    assert client.post(f"{base}/L1/versions/2/approve").status_code == 200

    versions = client.get(f"{base}/L1/versions").json()
    by_ver = {row["version"]: row for row in versions}
    assert by_ver[1]["status"] == "DEPRECATED"
    assert by_ver[1]["sha256"] == v1["sha256"]
    assert by_ver[2]["status"] == "APPROVED"

    reapprove = client.post(f"{base}/L1/versions/1/approve")
    assert reapprove.status_code == 200
    assert reapprove.json()["status"] == "APPROVED"
    reapproved_versions = {row["version"]: row for row in client.get(f"{base}/L1/versions").json()}
    assert reapproved_versions[1]["status"] == "APPROVED"
    assert reapproved_versions[1]["sha256"] == v1["sha256"]
    assert reapproved_versions[2]["status"] == "DEPRECATED"
    l1_slot = next(row for row in client.get(base).json() if row["strategy"] == "L1")
    assert l1_slot["approved_version"] == 1

    with Session(engine) as db:
        actions = list(db.scalars(select(AuditEvent.action).where(AuditEvent.user_id == owner_id)))
        assert "prompt_version.created" in actions
        assert "prompt_version.approved" in actions

        stored_v1 = db.scalar(select(PromptVersion).where(PromptVersion.version == 1))
        assert stored_v1 is not None
        stored_v1.user_template = "tampered content"
        with pytest.raises(AppError) as tamper_exc:
            db.commit()
        assert tamper_exc.value.code == ErrorCode.SNAPSHOT_IMMUTABLE
        db.rollback()


def test_other_user_cannot_read_create_or_approve_project_prompts(prompt_api) -> None:
    client, _, project_id, _, other_id, state = prompt_api
    base = f"/api/v1/projects/{project_id}/prompts"
    client.post(
        f"{base}/L1/versions",
        json={"user_template": "Owner template for {function_name}:\n{function_code}"},
    )

    state["user_id"] = other_id
    assert client.get(base).status_code == 404
    assert client.get(f"{base}/readiness").status_code == 404
    assert client.get(f"{base}/L1/versions").status_code == 404
    assert (
        client.post(
            f"{base}/L1/versions",
            json={"user_template": "Poisoned template {function_name}"},
        ).status_code
        == 404
    )
    assert client.post(f"{base}/L1/versions/1/approve").status_code == 404
    assert (
        client.post(
            f"{base}/bundles/finalize",
            json={
                "strategies": [
                    {
                        "strategy": code,
                        "system_template": f"Non-official test system {code}",
                        "user_template": "Test {function_name}:\n{function_code}",
                        "review_notes": "Reviewed in test fixture",
                        "placeholder_verified": True,
                    }
                    for code in ("L1", "L2", "L3", "L4", "L5")
                ]
            },
        ).status_code
        == 404
    )


def _valid_bundle_items(note_prefix: str = "Reviewed test-only fixture") -> list[dict[str, object]]:
    return [
        {
            "strategy": code,
            "system_template": f"Non-official test harness {code}",
            "user_template": (
                f"[{code}] Generate unit tests for {{function_name}} ({{function_signature}}):\n"
                "{function_code}\nCases:\n{csv_cases}"
            ),
            "review_notes": f"{note_prefix} for {code}",
            "placeholder_verified": True,
        }
        for code in ("L1", "L2", "L3", "L4", "L5")
    ]


def test_prompt_readiness_and_atomic_bundle_finalization_tbd04_compliant(prompt_api) -> None:
    client, engine, project_id, owner_id, *_ = prompt_api
    base = f"/api/v1/projects/{project_id}/prompts"

    # 1. Initial readiness is false with all L1-L5 missing (no invented TBD-04 templates).
    r0 = client.get(f"{base}/readiness")
    assert r0.status_code == 200
    assert r0.json() == {
        "project_id": str(project_id),
        "tbd04_official_approved": False,
        "all_approved": False,
        "approved_strategies": [],
        "missing_strategies": ["L1", "L2", "L3", "L4", "L5"],
    }

    # 2. Pre-create and approve L1 v1 to verify bundle finalization deprecates prior approved versions.
    v1_l1 = client.post(
        f"{base}/L1/versions",
        json={
            "system_template": "Legacy test L1",
            "user_template": "Legacy test prompt for {function_name}:\n{function_code}",
            "notes": "Initial L1 fixture",
        },
    ).json()
    assert client.post(f"{base}/L1/versions/1/approve").status_code == 200

    r_partial = client.get(f"{base}/readiness")
    assert r_partial.status_code == 200
    assert r_partial.json()["all_approved"] is False
    assert r_partial.json()["approved_strategies"] == ["L1"]
    assert r_partial.json()["missing_strategies"] == ["L2", "L3", "L4", "L5"]

    # 3. Missing L5 strategy fails 422 without partial creation.
    missing_l5 = _valid_bundle_items()[:4]
    res_missing = client.post(f"{base}/bundles/finalize", json={"strategies": missing_l5})
    assert res_missing.status_code == 422
    assert res_missing.json()["detail"]["code"] == "INPUT_INVALID"

    # 4. placeholder_verified=False fails 422.
    unverified = _valid_bundle_items()
    unverified[2]["placeholder_verified"] = False
    res_unverified = client.post(f"{base}/bundles/finalize", json={"strategies": unverified})
    assert res_unverified.status_code == 422
    assert res_unverified.json()["detail"]["code"] == "INPUT_INVALID"

    # 5. Whitespace-only review_notes fails 422.
    blank_notes = _valid_bundle_items()
    blank_notes[1]["review_notes"] = "   "
    res_blank = client.post(f"{base}/bundles/finalize", json={"strategies": blank_notes})
    assert res_blank.status_code == 422
    assert res_blank.json()["detail"]["code"] == "INPUT_INVALID"

    # 6. Disallowed placeholder on L5 fails 422 and leaves L2-L4 untouched (atomic!).
    bad_placeholder = _valid_bundle_items()
    bad_placeholder[4]["user_template"] = "Bad {unknown_secret_var} for {function_name}"
    res_bad_var = client.post(f"{base}/bundles/finalize", json={"strategies": bad_placeholder})
    assert res_bad_var.status_code == 422
    assert res_bad_var.json()["detail"]["code"] == "INPUT_INVALID"
    assert client.get(f"{base}/L2/versions").json() == []
    assert client.get(f"{base}/L1/versions").json()[0]["version"] == 1

    # 7. Valid L1-L5 bundle finalizes atomically in one transaction.
    finalize_res = client.post(
        f"{base}/bundles/finalize",
        json={"strategies": list(reversed(_valid_bundle_items("Approved bundle review")))},
    )
    assert finalize_res.status_code == 200
    body = finalize_res.json()
    assert body["project_id"] == str(project_id)
    assert len(body["bundle_sha256"]) == 64
    assert [v["strategy"] for v in body["versions"]] == ["L1", "L2", "L3", "L4", "L5"]
    assert all(v["status"] == "APPROVED" for v in body["versions"])
    assert body["versions"][0]["version"] == 2  # L1 incremented from v1 -> v2
    assert [v["version"] for v in body["versions"][1:]] == [1, 1, 1, 1]

    # Prior L1 v1 was deprecated without mutating its sha256.
    l1_history = {row["version"]: row for row in client.get(f"{base}/L1/versions").json()}
    assert l1_history[1]["status"] == "DEPRECATED"
    assert l1_history[1]["sha256"] == v1_l1["sha256"]
    assert l1_history[2]["status"] == "APPROVED"

    # Readiness is now 100% approved across L1-L5.
    r_ready = client.get(f"{base}/readiness")
    assert r_ready.status_code == 200
    assert r_ready.json() == {
        "project_id": str(project_id),
        "tbd04_official_approved": False,
        "all_approved": True,
        "approved_strategies": ["L1", "L2", "L3", "L4", "L5"],
        "missing_strategies": [],
    }

    with Session(engine) as db:
        actions = list(db.scalars(select(AuditEvent.action).where(AuditEvent.user_id == owner_id)))
        assert "prompt_bundle.finalized" in actions


@pytest.mark.parametrize("field", ["system_template", "user_template"])
def test_secrets_rejected_before_draft_or_bundle_write(prompt_api, field):
    client, engine, project_id, *_ = prompt_api
    base = f"/api/v1/projects/{project_id}/prompts"
    value = {"system_template": "Bearer ", "user_template": "gsk_"}[field] + uuid.uuid4().hex
    payload = {"user_template": "{function_code}", field: value}
    draft = client.post(f"{base}/L1/versions", json=payload)
    items = _valid_bundle_items()
    items[-1][field] = value
    bundle = client.post(f"{base}/bundles/finalize", json={"strategies": items})
    for response in (draft, bundle):
        assert response.status_code == 422
        assert response.json()["detail"]["fields"][field] == "PROMPT_SECRET_DETECTED"
        assert value not in response.text
    with Session(engine) as db:
        assert db.scalar(select(PromptVersion)) is None
        assert db.scalar(select(PromptTemplate)) is None

    # Reviewer notes scrub secrets before persisting rather than leaking raw tokens.
    note_secret = "sk-" + uuid.uuid4().hex
    noted = client.post(
        f"{base}/L1/versions",
        json={"user_template": "{function_code}", "notes": f"Note {note_secret}"},
    )
    assert noted.status_code == 201
    assert note_secret not in noted.text
    assert "[REDACTED]" in noted.json()["notes"]


def test_custom_protocol_defaults_mismatch_and_preview_secret(prompt_api):
    client, _, project_id, *_ = prompt_api
    base = f"/api/v1/projects/{project_id}/prompts"
    draft = {"user_template": "{function_code}"}
    invalid = client.post(f"{base}/L1/versions", json={**draft, "schema_version":"custom/v2"})
    assert invalid.status_code == 422
    assert "output_schema" in invalid.json()["detail"]["fields"]
    items = _valid_bundle_items()
    custom = {"type": "object", "properties": {"custom": {"type": "string"}}}
    items[-1]["output_schema"] = custom
    assert client.post(f"{base}/bundles/finalize", json={"strategies": items}).status_code == 422
    assert client.get(f"{base}/L1/versions").json() == []
    for number, schema in enumerate((None, custom), 1):
        result = client.post(f"{base}/L1/versions", json={**draft,"output_schema":schema})
        assert result.status_code == 201
        body = result.json()
        assert body["origin"] == "USER_CUSTOM" and body["tbd04_official_approved"] is False
        assert body["schema_version"] == "pytest-module/v1"
        if schema is None:
            assert body["output_schema"]["required"] == ["test_module"]
        else:
            assert body["output_schema"] == schema
        assert client.post(f"{base}/L1/versions/{number}/approve").status_code == 200
    assert client.post(f"{base}/L1/versions/1/approve").status_code == 200
    preview = client.post(f"{base}/L1/render", json={"context":{"function_code":"api_key=" + uuid.uuid4().hex}})
    assert preview.status_code == 422
    assert preview.json()["detail"]["fields"]["user_template"] == "PROMPT_SECRET_DETECTED"



def test_legacy_and_malformed_protocol_cannot_be_approved_or_ready(prompt_api):
    from sqlalchemy import update

    client, engine, project_id, *_ = prompt_api
    base = f"/api/v1/projects/{project_id}/prompts"
    versions = f"{base}/L1/versions"
    assert client.post(versions,json={"user_template":"{function_name}"}).status_code == 201
    with Session(engine) as db:
        db.execute(update(PromptVersion).values(origin="LEGACY_UNKNOWN"))
        db.commit()
    assert client.post(f"{versions}/1/approve").status_code == 409
    assert client.post(f"{base}/bundles/finalize",json={"strategies":_valid_bundle_items()}).status_code == 200
    with Session(engine) as db:
        db.execute(update(PromptVersion).where(PromptVersion.strategy=="L1").values(output_schema={}))
        db.commit()
    state = client.get(f"{base}/readiness").json()
    assert not state["all_approved"] and state["missing_strategies"] == ["L1"]
    assert client.get(base).json()[0]["approved_version"] is None
    assert client.post(f"{versions}/2/approve").status_code == 409
