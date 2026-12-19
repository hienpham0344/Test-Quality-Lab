"""Focused unit tests covering validation, security, SMTP, backup helper, and Celery task branches."""

from __future__ import annotations

import base64
import hashlib
import uuid
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.exceptions import AppError, ErrorCode
from app.core.security import ENVELOPE_VERSION, NONCE_BYTES, CredentialVault, get_credential_vault
from app.core.srs_contracts import PYTHON_SOURCE_MAX_BYTES
from app.infrastructure.email import smtp as smtp_mod
from app.jobs import tasks
from app.modules.audit.backup import (
    BackupRestoreOutput,
    _derive_draft_input_mode,
    _parse_iso_dt,
    _parse_optional_uuid,
    _parse_required_uuid,
    _refresh_row_python_digests,
    _scrub_frozen_models,
    _validate_embedded_python_rows,
)
from app.modules.audit.models import ArtifactCleanupStatus
from app.modules.audit.service import parse_audit_bound
from app.modules.generation.service import TransientGenerationError


class _DummyRetry(Exception):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__("retry")
        self.kwargs = kwargs


class TestParseAuditBound:
    def test_whitespace_only_returns_none(self) -> None:
        assert parse_audit_bound("   ", field_name="from", end_of_day=False) is None

    def test_z_suffix_normalizes_to_naive_utc(self) -> None:
        assert parse_audit_bound(
            "2026-01-02T03:04:05Z", field_name="from", end_of_day=False
        ) == datetime(2026, 1, 2, 3, 4, 5)

    def test_offset_normalizes_to_naive_utc(self) -> None:
        assert parse_audit_bound(
            "2026-01-02T05:04:05+02:00", field_name="from", end_of_day=False
        ) == datetime(2026, 1, 2, 3, 4, 5)

    def test_naive_iso_preserved(self) -> None:
        assert parse_audit_bound(
            "2026-01-02T03:04:05", field_name="to", end_of_day=True
        ) == datetime(2026, 1, 2, 3, 4, 5)

    def test_invalid_datetime_raises_input_invalid(self) -> None:
        with pytest.raises(AppError) as exc_info:
            parse_audit_bound("not-a-date", field_name="from", end_of_day=False)
        assert exc_info.value.code == ErrorCode.INPUT_INVALID


class TestBackupHelpers:
    def test_parse_optional_and_required_uuid_edges(self) -> None:
        uid = uuid.uuid4()
        assert _parse_optional_uuid(uid, field_name="id") == uid
        assert _parse_optional_uuid("   ", field_name="id") is None

        with pytest.raises(AppError) as non_str:
            _parse_optional_uuid(123, field_name="id")
        assert non_str.value.code == ErrorCode.INPUT_INVALID

        with pytest.raises(AppError) as bad_str:
            _parse_optional_uuid("not-a-uuid", field_name="id")
        assert bad_str.value.code == ErrorCode.INPUT_INVALID

        with pytest.raises(AppError) as missing:
            _parse_required_uuid(None, field_name="id")
        assert missing.value.code == ErrorCode.INPUT_INVALID

    def test_scrub_frozen_models_handles_non_list_and_non_dict_entries(self) -> None:
        assert _scrub_frozen_models("not-a-list") == []
        cleaned = _scrub_frozen_models(
            ["skip-me", {"provider": "openai", "api_key": "secret-val", "model": "gpt"}]
        )
        assert len(cleaned) == 1
        assert cleaned[0]["provider"] == "openai"
        assert "api_key" not in cleaned[0]

    def test_refresh_row_python_digests_none_and_non_dict_and_remap(self) -> None:
        assert _refresh_row_python_digests(None) == (None, {})

        code = "def add(a, b):\n    return a + b\n"
        old_sha = "0" * 64
        expected_sha = hashlib.sha256(code.encode("utf-8")).hexdigest()
        updated, remapped = _refresh_row_python_digests(
            [
                "raw-item",  # type: ignore[list-item]
                {
                    "function_name": "add",
                    "python_source": code,
                    "source_sha256": old_sha,
                    "target_source_sha256": old_sha,
                },
            ]
        )
        assert updated is not None
        assert updated[0] == "raw-item"
        assert updated[1]["source_sha256"] == expected_sha
        assert remapped[(old_sha, "add")] == expected_sha

    def test_parse_iso_dt_branches(self) -> None:
        fallback = datetime(2025, 1, 1, 0, 0, 0)
        aware = datetime(2026, 2, 3, 4, 5, 6, tzinfo=UTC)
        assert _parse_iso_dt(aware, fallback=fallback) == datetime(2026, 2, 3, 4, 5, 6)
        assert _parse_iso_dt("2026-02-03T04:05:06", fallback=fallback) == datetime(
            2026, 2, 3, 4, 5, 6
        )
        assert _parse_iso_dt("bad-iso", fallback=fallback) == fallback
        assert _parse_iso_dt(None, fallback=fallback) == fallback

    def test_derive_draft_input_mode_edges(self) -> None:
        assert _derive_draft_input_mode("not-a-dict") is None
        assert _derive_draft_input_mode({"source_id": "bad-uuid"}) is None

    def test_validate_embedded_python_rows_edges(self) -> None:
        assert _validate_embedded_python_rows(None, field_name="rows", require_source=False) is None

        with pytest.raises(AppError):
            _validate_embedded_python_rows(None, field_name="rows", require_source=True)
        with pytest.raises(AppError):
            _validate_embedded_python_rows("nope", field_name="rows", require_source=False)
        with pytest.raises(AppError):
            _validate_embedded_python_rows([], field_name="rows", require_source=True)
        with pytest.raises(AppError):
            _validate_embedded_python_rows(["bad-row"], field_name="rows", require_source=False)
        with pytest.raises(AppError):
            _validate_embedded_python_rows(
                [{"python_source": 123}], field_name="rows", require_source=False
            )
        with pytest.raises(AppError):
            _validate_embedded_python_rows(
                [{"python_source": "   "}], field_name="rows", require_source=True
            )
        # Non-required whitespace python_source is allowed.
        _validate_embedded_python_rows(
            [{"python_source": "   "}], field_name="rows", require_source=False
        )
        with pytest.raises(AppError):
            _validate_embedded_python_rows(
                [{"python_source": "a" * (PYTHON_SOURCE_MAX_BYTES + 1)}],
                field_name="rows",
                require_source=False,
            )
        with pytest.raises(AppError):
            _validate_embedded_python_rows(
                [{"python_source": "import os\n"}], field_name="rows", require_source=False
            )
        with pytest.raises(AppError):
            _validate_embedded_python_rows(
                [{"python_source": "def ok():\n    return 1\n", "function_name": "ok", "source_sha256": "bad"}],
                field_name="rows",
                require_source=True,
            )

    def test_backup_restore_output_getitem(self) -> None:
        out = BackupRestoreOutput(
            project_id=uuid.uuid4(),
            name="demo",
            restored_sources=1,
            restored_datasets=2,
            restored_prompts=3,
            restored_experiments=4,
            restored_snapshots=5,
        )
        assert out["name"] == "demo"
        assert out["restored_snapshots"] == 5


class TestSecurityVaultEdges:
    @staticmethod
    def _valid_key_b64(seed: int = 1) -> str:
        return base64.urlsafe_b64encode(bytes([seed]) * 32).decode("ascii")

    def test_keyring_validation_errors(self) -> None:
        with pytest.raises(AppError) as missing_colon:
            CredentialVault("no-colon-here")
        assert missing_colon.value.code == ErrorCode.SERVICE_UNAVAILABLE

        key = self._valid_key_b64(1)
        with pytest.raises(AppError) as dup_key:
            CredentialVault(f"k1:{key},k1:{key}")
        assert dup_key.value.code == ErrorCode.SERVICE_UNAVAILABLE

    def test_encrypt_empty_and_decrypt_invalid_envelopes(self) -> None:
        vault = CredentialVault(f"k1:{self._valid_key_b64(2)}")
        with pytest.raises(AppError) as empty_err:
            vault.encrypt("   ", aad="ctx")
        assert empty_err.value.code == ErrorCode.INPUT_INVALID

        nonce_ok = base64.urlsafe_b64encode(b"n" * NONCE_BYTES).decode("ascii")
        ct_ok = base64.urlsafe_b64encode(b"c" * 20).decode("ascii")
        for bad_token in (
            "bad-envelope",
            f"v9:k1:{nonce_ok}:{ct_ok}",
            f"{ENVELOPE_VERSION}:unknown:{nonce_ok}:{ct_ok}",
            f"{ENVELOPE_VERSION}:k1:{nonce_ok}:{base64.urlsafe_b64encode(b'short').decode('ascii')}",
            f"{ENVELOPE_VERSION}:k1:{base64.urlsafe_b64encode(b'n' * 8).decode('ascii')}:{ct_ok}",
        ):
            with pytest.raises(AppError) as dec_err:
                vault.decrypt(bad_token, aad="ctx")
            assert dec_err.value.code == ErrorCode.ACCESS_DENIED

    def test_get_credential_vault_requires_keys(self) -> None:
        cfg = Settings(credential_encryption_keys=None)
        with pytest.raises(AppError) as exc_info:
            get_credential_vault(cfg)
        assert exc_info.value.code == ErrorCode.SERVICE_UNAVAILABLE


class TestSmtpSendAuthLink:
    def test_validation_guards_and_ssl_path(self, monkeypatch: pytest.MonkeyPatch) -> None:
        base = Settings(
            smtp_host="localhost",
            smtp_port=465,
            smtp_security="none",
            smtp_sender="TQL <no-reply@localhost>",
            public_app_url="http://localhost:5173",
        )
        monkeypatch.setattr(smtp_mod, "get_settings", lambda: base)
        with pytest.raises(ValueError, match="Invalid email link kind"):
            smtp_mod.send_auth_link("invalid", "a@example.com", "tok", timedelta(hours=1))

        monkeypatch.setattr(
            smtp_mod,
            "get_settings",
            lambda: base.model_copy(update={"public_app_url": "http://example.com"}),
        )
        with pytest.raises(ValueError, match="HTTPS is required"):
            smtp_mod.send_auth_link("verify", "a@example.com", "tok", timedelta(hours=1))

        monkeypatch.setattr(
            smtp_mod,
            "get_settings",
            lambda: base.model_copy(update={"smtp_username": "user", "smtp_password": None}),
        )
        with pytest.raises(ValueError, match="username and password"):
            smtp_mod.send_auth_link("verify", "a@example.com", "tok", timedelta(hours=1))

        sent: list[Any] = []

        class _FakeSMTPSSL:
            def __init__(self, host: str, port: int, timeout: int, context: Any) -> None:
                self.host = host
                self.port = port

            def __enter__(self) -> "_FakeSMTPSSL":
                return self

            def __exit__(self, *args: Any) -> None:
                return None

            def login(self, user: str, password: str) -> None:
                sent.append(("login", user, bool(password)))

            def send_message(self, msg: Any) -> None:
                sent.append(("send", msg["To"], msg["Subject"]))

        monkeypatch.setattr(smtp_mod.smtplib, "SMTP_SSL", _FakeSMTPSSL)
        monkeypatch.setattr(
            smtp_mod,
            "get_settings",
            lambda: base.model_copy(
                update={
                    "smtp_security": "ssl",
                    "smtp_username": "user",
                    "smtp_password": SecretStr("pw"),
                }
            ),
        )
        smtp_mod.send_auth_link("reset", "a@example.com", "tok", timedelta(minutes=30))
        assert sent == [("login", "user", True), ("send", "a@example.com", "Reset your password")]


class TestJobTasksEdges:
    def test_worker_helpers_delegate(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake_settings = Settings()
        fake_vault = object()
        fake_registry = object()
        monkeypatch.setattr(tasks, "get_settings", lambda: fake_settings)
        monkeypatch.setattr(tasks, "get_credential_vault", lambda: fake_vault)
        monkeypatch.setattr(
            tasks.ProviderRegistry, "default", classmethod(lambda cls, s: fake_registry)
        )
        assert tasks._worker_settings() is fake_settings
        assert tasks._worker_vault() is fake_vault
        assert tasks._worker_registry() is fake_registry

    def test_execute_generation_job_retries_on_transient_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(tasks, "SessionLocal", lambda: nullcontext(object()))
        monkeypatch.setattr(tasks, "_worker_vault", lambda: object())
        monkeypatch.setattr(tasks, "_worker_registry", lambda: object())
        monkeypatch.setattr(tasks, "_worker_settings", lambda: Settings())

        class _FakeGenSvc:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                pass

            def execute_job(self, job_id: uuid.UUID) -> Any:
                raise TransientGenerationError("rate limit sk-secret-1234567890", retry_after=12)

        monkeypatch.setattr(tasks, "GenerationExecutionService", _FakeGenSvc)

        def _fake_retry(**kwargs: Any) -> None:
            raise _DummyRetry(**kwargs)

        monkeypatch.setattr(tasks.execute_generation_job, "retry", _fake_retry)
        with pytest.raises(_DummyRetry) as exc_info:
            tasks.execute_generation_job.run(str(uuid.uuid4()))
        assert exc_info.value.kwargs["countdown"] == 12

    def test_run_execution_returns_id_and_status(self, monkeypatch: pytest.MonkeyPatch) -> None:
        exec_id = uuid.uuid4()
        monkeypatch.setattr(tasks, "SessionLocal", lambda: nullcontext(object()))
        monkeypatch.setattr(tasks, "_worker_settings", lambda: Settings())

        class _FakeExecWorker:
            def __init__(self, db: Any, settings: Any) -> None:
                pass

            def run(self, eid: uuid.UUID) -> Any:
                return SimpleNamespace(id=eid, status="SUCCEEDED")

        monkeypatch.setattr(tasks, "ExecutionWorker", _FakeExecWorker)
        assert tasks.run_execution.run(str(exec_id)) == {
            "execution_id": str(exec_id),
            "status": "SUCCEEDED",
        }

    def test_process_artifact_cleanup_skips_invalid_and_counts_outcomes(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        id_skip = uuid.uuid4()
        id_noop = uuid.uuid4()
        monkeypatch.setattr(tasks, "SessionLocal", lambda: nullcontext(object()))
        monkeypatch.setattr(tasks, "_worker_settings", lambda: Settings())

        class _FakeCleanupWorker:
            def __init__(self, db: Any, artifact_dir: Any) -> None:
                pass

            def process_item(self, oid: uuid.UUID) -> Any:
                if oid == id_skip:
                    return SimpleNamespace(status=ArtifactCleanupStatus.SKIPPED.value)
                return SimpleNamespace(status="NOOP")

        monkeypatch.setattr(tasks, "ArtifactCleanupWorker", _FakeCleanupWorker)
        counts = tasks.process_artifact_cleanup.run(["not-a-uuid", str(id_skip), str(id_noop)])
        assert counts == {"completed": 0, "skipped": 1, "failed": 0, "retrying": 0, "noop": 1}
