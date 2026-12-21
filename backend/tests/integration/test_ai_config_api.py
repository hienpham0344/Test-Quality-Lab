import base64
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.security import CredentialVault
from app.infrastructure.database.base import Base
from app.infrastructure.database.session import get_db
from app.infrastructure.llm import ProviderId, ProviderModelOption, ProviderRegistry
from app.main import app
from app.modules.ai_config.dependencies import get_provider_registry, get_vault
from app.modules.ai_config.models import ProviderCredential
from app.modules.ai_config.service import AIConfigService
from app.modules.audit.models import AuditEvent
from app.modules.auth.dependencies import current_user
from app.modules.auth.models import User
from app.modules.projects.service import ProjectService

KEY_1 = base64.urlsafe_b64encode(b"a" * 32).decode()
KEY_2 = base64.urlsafe_b64encode(b"b" * 32).decode()


@pytest.fixture
def harness():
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
        project_id = ProjectService(db).create(owner_id, "S3 AI Project", None).id

    state = {"user_id": owner_id, "keyring": f"k1:{KEY_1}"}

    def db_override():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[current_user] = lambda: User(
        id=state["user_id"], email="active@example.com", password_digest="unused"
    )
    app.dependency_overrides[get_vault] = lambda: CredentialVault(state["keyring"])
    with TestClient(app) as client:
        yield client, engine, project_id, owner_id, other_id, state
    app.dependency_overrides.clear()


def test_provider_catalog_lists_supported_adapters(harness) -> None:
    client, _, project_id, *_ = harness
    res = client.get(f"/api/v1/projects/{project_id}/ai-configs/providers")
    assert res.status_code == 200
    ids = [item["id"] for item in res.json()]
    assert ids == ["groq", "gemini", "openrouter"]


def test_save_rejects_numeric_default_model(harness) -> None:
    client, _, project_id, *_ = harness
    base = f"/api/v1/projects/{project_id}/ai-configs"
    response = client.put(
        f"{base}/groq",
        json={"api_key": uuid.uuid4().hex, "default_model": "2"},
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "INPUT_INVALID"
    assert "model" in response.json()["detail"]["fields"]
    assert client.get(base).json() == []


def test_save_list_rotate_and_delete_encrypted_credential(harness) -> None:
    client, engine, project_id, owner_id, _, state = harness
    raw_secret = "gsk_live_secret_credential_value_4321"

    put_res = client.put(
        f"/api/v1/projects/{project_id}/ai-configs/groq",
        json={
            "api_key": raw_secret,
            "default_model": "llama-3.3-70b-versatile",
            "default_params": {"temperature": 0.1, "max_tokens": 1024, "top_p": 0.95},
        },
    )
    assert put_res.status_code == 200
    body = put_res.json()
    assert raw_secret not in put_res.text
    assert "encrypted_secret" not in body
    assert body["provider"] == "groq"
    assert body["default_model"] == "llama-3.3-70b-versatile"
    assert body["key_id"] == "k1"
    assert body["key_hint"] == "••••••••4321"
    assert body["needs_rotation"] is False

    with Session(engine) as db:
        stored = db.scalar(
            select(ProviderCredential).where(ProviderCredential.project_id == project_id)
        )
        assert stored is not None
        assert stored.encrypted_secret.startswith("v1:k1:")
        assert raw_secret not in stored.encrypted_secret
        actions = list(db.scalars(select(AuditEvent.action).where(AuditEvent.user_id == owner_id)))
        assert "ai_credential.saved" in actions

    # Switch active KEK to k2 while keeping k1 decryptable.
    state["keyring"] = f"k2:{KEY_2},k1:{KEY_1}"
    list_res = client.get(f"/api/v1/projects/{project_id}/ai-configs")
    assert list_res.status_code == 200
    assert list_res.json()[0]["needs_rotation"] is True

    rot_res = client.post(f"/api/v1/projects/{project_id}/ai-configs/groq/rotate-encryption")
    assert rot_res.status_code == 200
    assert rot_res.json()["key_id"] == "k2"
    assert rot_res.json()["needs_rotation"] is False

    with Session(engine) as db:
        svc = AIConfigService(db, CredentialVault(state["keyring"]))
        resolved = svc.resolve_api_key(owner_id, project_id, "groq")
        assert resolved.get_secret_value() == raw_secret

    del_res = client.delete(f"/api/v1/projects/{project_id}/ai-configs/groq")
    assert del_res.status_code == 204
    assert client.get(f"/api/v1/projects/{project_id}/ai-configs").json() == []


def test_other_user_cannot_read_modify_or_delete_project_credentials(harness) -> None:
    client, _, project_id, _, other_id, state = harness
    client.put(
        f"/api/v1/projects/{project_id}/ai-configs/gemini",
        json={"api_key": "AIzaSyOwnerPrivateKey1234567890", "default_model": "gemini-2.5-flash"},
    )

    state["user_id"] = other_id
    assert client.get(f"/api/v1/projects/{project_id}/ai-configs").status_code == 404
    assert (
        client.put(
            f"/api/v1/projects/{project_id}/ai-configs/gemini",
            json={"api_key": "AIzaSyAttackerKey12345678901234", "default_model": "gemini-2.5-flash"},
        ).status_code
        == 404
    )
    assert (
        client.post(f"/api/v1/projects/{project_id}/ai-configs/gemini/rotate-encryption").status_code
        == 404
    )
    assert client.delete(f"/api/v1/projects/{project_id}/ai-configs/gemini").status_code == 404



def test_replacement_preserves_id_and_created_at_and_rejects_bad_headers(harness):
    client, _, project_id, *_ = harness
    endpoint = f"/api/v1/projects/{project_id}/ai-configs/groq"
    first = client.put(endpoint, json={"api_key":uuid.uuid4().hex,"default_model":"test-a"})
    second = client.put(endpoint, json={"api_key":uuid.uuid4().hex,"default_model":"test-b"})
    assert first.status_code == second.status_code == 200
    old, new = first.json(), second.json()
    assert old["id"] == new["id"] and old["created_at"] == new["created_at"]
    assert new["default_model"] == "test-b" and new["updated_at"] > old["updated_at"]
    invalid = uuid.uuid4().hex + "\r\nHeader: invalid"
    rejected = client.put(endpoint, json={"api_key":invalid,"default_model":"test-c"})
    assert rejected.status_code == 422 and invalid[:32] not in rejected.text
    assert client.get(f"/api/v1/projects/{project_id}/ai-configs").json() == [new]


def test_foreign_project_is_rejected_before_vault_initialization(harness):
    client, _, project_id, _, other_id, state = harness
    state["user_id"] = other_id
    app.dependency_overrides[get_vault] = lambda: pytest.fail("Vault initialized for non-owner")
    base = f"/api/v1/projects/{project_id}/ai-configs"
    for response in (
        client.get(base),
        client.put(f"{base}/groq", json={}),
        client.post(f"{base}/groq/rotate-encryption"),
        client.get(f"{base}/groq/models"),
        client.post(f"{base}/groq/models", json={}),
    ):
        assert response.status_code == 404
        assert response.json()["detail"]["code"] == "NOT_FOUND"


class _StubModelAdapter:
    def __init__(self, provider_id: ProviderId, models: list[ProviderModelOption]) -> None:
        self._provider_id = provider_id
        self._models = models
        self.received_keys: list[str | None] = []

    @property
    def provider_id(self) -> ProviderId:
        return self._provider_id

    def generate(self, request, api_key):
        raise AssertionError("generate should not be called")

    def list_models(self, api_key=None, *, timeout_seconds: float = 10.0):
        self.received_keys.append(api_key.get_secret_value() if api_key is not None else None)
        return self._models


def test_list_models_supports_saved_key_provided_key_and_public_openrouter(harness) -> None:
    client, _, project_id, _, other_id, state = harness
    groq_stub = _StubModelAdapter(
        ProviderId.GROQ,
        [ProviderModelOption(id="llama-3.3-70b-versatile", label="Llama 3.3 70B", context_length=131072)],
    )
    openrouter_stub = _StubModelAdapter(
        ProviderId.OPENROUTER,
        [ProviderModelOption(id="openai/gpt-4o-mini", label="GPT-4o mini", context_length=128000)],
    )
    gemini_stub = _StubModelAdapter(
        ProviderId.GEMINI,
        [ProviderModelOption(id="gemini-2.5-flash", label="Gemini 2.5 Flash", context_length=1048576)],
    )
    stub_registry = ProviderRegistry(
        {
            ProviderId.GROQ: groq_stub,
            ProviderId.OPENROUTER: openrouter_stub,
            ProviderId.GEMINI: gemini_stub,
        }
    )
    app.dependency_overrides[get_provider_registry] = lambda: stub_registry
    base = f"/api/v1/projects/{project_id}/ai-configs"

    # Without saved key: Groq returns 409, OpenRouter returns public models.
    missing = client.get(f"{base}/groq/models")
    assert missing.status_code == 409
    assert missing.json()["detail"]["code"] == "CREDENTIAL_MISSING"

    public_res = client.get(f"{base}/openrouter/models")
    assert public_res.status_code == 200
    assert public_res.json()["source"] == "public"
    assert public_res.json()["models"][0]["id"] == "openai/gpt-4o-mini"
    assert openrouter_stub.received_keys == [None]

    # Unsaved provided key via POST works without persisting credential.
    unsaved_key = "gsk_unsaved_key_" + uuid.uuid4().hex
    provided = client.post(f"{base}/groq/models", json={"api_key": unsaved_key})
    assert provided.status_code == 200
    assert provided.json()["source"] == "provided_key"
    assert provided.json()["models"][0]["id"] == "llama-3.3-70b-versatile"
    assert unsaved_key not in provided.text
    assert groq_stub.received_keys == [unsaved_key]
    assert client.get(base).json() == []

    # Saved key via GET works after PUT.
    saved_key = "gsk_saved_key_" + uuid.uuid4().hex
    put_res = client.put(f"{base}/groq", json={"api_key": saved_key, "default_model": "llama-3.3-70b-versatile"})
    assert put_res.status_code == 200
    saved_res = client.get(f"{base}/groq/models")
    assert saved_res.status_code == 200
    assert saved_res.json()["source"] == "saved_key"
    assert saved_key not in saved_res.text
    assert groq_stub.received_keys[-1] == saved_key

    # Other user gets 404.
    state["user_id"] = other_id
    assert client.get(f"{base}/groq/models").status_code == 404
    assert client.post(f"{base}/groq/models", json={"api_key": unsaved_key}).status_code == 404
