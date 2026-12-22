"""Generation raw response (#39, FR-GEN-002), parse/validate (#40, FR-GEN-003/004) and provider error
classification (#41, FR-GEN-005, FR-AIC-004). Uses the deterministic mock provider; no network."""

from __future__ import annotations

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import security
from app.core.exceptions import AppError, ErrorCode
from app.infrastructure.llm import ProviderId
from app.infrastructure.llm.base import ProviderHTTPError, parse_retry_after
from app.infrastructure.llm.mock import MockHTTPError, MockLLMAdapter, MockSuccess, MockTimeout
from app.main import app
from app.modules.ai_config.dependencies import get_vault
from app.modules.generation import router as generation_router
from app.modules.generation.artifacts import StageState, check_generated_output, static_collect
from app.modules.generation.errors import ProviderErrorKind, RunErrorCode, classify_run_error
from app.modules.generation.models import GenerationJob, GenerationRun
from app.modules.generation.service import GenerationExecutionService, TransientGenerationError
from tests.integration.test_generation_retry_cancel import (  # noqa: F401 — fixture reuse
    _create_and_freeze_snapshot,
    gen_qa_api,
)


@pytest.fixture
def gen_api(gen_qa_api):  # noqa: F811 — wraps the shared fixture from test_generation_retry_cancel
    return gen_qa_api


GOOD_TEST = json.dumps({"test_module": "```python\nfrom module import divide\n\ndef test_divide():\n    assert divide(6, 2) == 3.0\n```\n"})


# ---------------------------------------------------------------- #40 static checks (unit)

def test_check_passes_every_static_stage_and_marks_execution_not_verified():
    check = check_generated_output(GOOD_TEST, "divide")
    assert check.eligible and check.parsed
    assert check.parsed_code == "from module import divide\n\ndef test_divide():\n    assert divide(6, 2) == 3.0\n"
    assert check.collected_tests == ["test_divide"]
    stages = check.to_json()["stages"]
    assert stages == {
        "generated": "PASSED", "parsed": "PASSED", "syntax_valid": "PASSED", "structure_valid": "PASSED",
        "target_linked": "PASSED", "collected": "PASSED", "executable": "NOT_VERIFIED",
    }
    assert check.to_json()["schema_version"] == "pytest-module/v1"


@pytest.mark.parametrize(
    ("raw", "failed_stage"),
    [
        ("", "parsed"),
        ("   \n", "parsed"),
        ("def test_x(:\n    pass", "syntax_valid"),
        ("def helper():\n    return 1\n", "structure_valid"),
        ("def test_x():\n    pass\n", "structure_valid"),
        ("def test_x():\n    assert 1 == 1\n", "target_linked"),
    ],
)
def test_check_reports_the_first_failing_stage_and_skips_later_ones(raw, failed_stage):
    check = check_generated_output(raw, "divide")
    assert not check.eligible
    assert check.failed_stage == failed_stage
    assert check.stages[failed_stage] == StageState.FAILED
    stage_names = list(check.stages)
    later = stage_names[stage_names.index(failed_stage) + 1 : -1]
    assert all(check.stages[name] == StageState.SKIPPED for name in later)
    assert check.stages["generated"] == StageState.PASSED
    assert check.reason


def test_static_collection_follows_pytest_default_rules():
    import ast

    tree = ast.parse(
        "def test_a(): assert f()\n"
        "def helper(): pass\n"
        "class TestB:\n    def test_c(self): assert f()\n    def other(self): pass\n"
        "class TestInit:\n    def __init__(self): pass\n    def test_d(self): assert f()\n"
        "class Helper:\n    def test_e(self): assert f()\n"
    )
    assert static_collect(tree) == ["test_a", "TestB::test_c"]


def test_collection_fails_when_only_non_collectable_tests_exist():
    raw = "class TestInit:\n    def __init__(self):\n        pass\n    def test_d(self):\n        assert divide(1, 1) == 1\n"
    check = check_generated_output(raw, "divide")
    assert check.failed_stage == "collected"


# ---------------------------------------------------------------- #41 classification (unit)

GROQ_TPM_ERROR = (
    '{"error":{"message":"Rate limit reached for model `openai/gpt-oss-120b` in organization '
    '`org_***` service tier `on_demand` on tokens per minute (TPM): Limit 8000, Used 5284, '
    'Requested 2742. Please try again in 194.999999ms. Need more tokens? Upgrade to Dev Tier '
    'today at https://console.groq.com/settings/billing","type":"tokens","code":"rate_limit_exceeded"}}'
)


def test_groq_tpm_is_retryable_despite_billing_url():
    error = classify_run_error(ProviderHTTPError(
        f"groq returned HTTP 429: {GROQ_TPM_ERROR}", status_code=429,
    ))
    assert error.kind == ProviderErrorKind.RATE_LIMIT
    assert error.code == RunErrorCode.PROVIDER_RATE_LIMITED
    assert error.retryable and error.pauses_provider
    assert error.retry_after == pytest.approx(0.194999999)


@pytest.mark.parametrize("body,header,expected", [
    ("RPM quota reached. Try again in 2.5s", None, 2.5),
    ("Requests per minute. Try again in 1m15s", None, 75),
    ("Tokens per second. Try again in 2ms", None, 0.1),
    ("Requests per second. Try again in 61m", None, 3600),
    ('{"code":"rate_limit_exceeded","url":"https://example.org/quota/billing"}', None, None),
    ("TPM. Try again in 2.5s", 7, 7),
    ("TPM. Try again in 2.5s", 0, 0),
    ("TPM. Try again in 5 days", None, None),
])
def test_rate_limit_hint_fallback(body, header, expected):
    error = classify_run_error(ProviderHTTPError(body, status_code=429, retry_after=header))
    assert error.code == RunErrorCode.PROVIDER_RATE_LIMITED
    assert error.retry_after == expected


@pytest.mark.parametrize("body", [
    "insufficient_quota", "insufficient_credits", "insufficient_balance", "insufficient_funds",
    "RESOURCE_EXHAUSTED", "credit limit", "credits exhausted", "Billing limit reached",
    "tokens per day", "requests per day", "TPD", "RPD", "You exceeded your current quota",
    '{"message":"TPD reached, see https://console.groq.com/settings/billing","code":"rate_limit_exceeded"}',
])
def test_real_quota_still_pauses_provider(body):
    error = classify_run_error(ProviderHTTPError(body, status_code=429))
    assert error.code == RunErrorCode.PROVIDER_QUOTA_EXHAUSTED
    assert not error.retryable and error.pauses_provider


@pytest.mark.parametrize(
    ("exc", "kind", "code", "retryable", "pauses"),
    [
        (ProviderHTTPError("groq returned HTTP 401: bad key", status_code=401), ProviderErrorKind.AUTH,
         RunErrorCode.PROVIDER_AUTH_FAILED, False, False),
        (ProviderHTTPError("HTTP 429: You exceeded your current quota", status_code=429), ProviderErrorKind.QUOTA,
         RunErrorCode.PROVIDER_QUOTA_EXHAUSTED, False, True),
        (ProviderHTTPError("HTTP 402: payment required", status_code=402), ProviderErrorKind.QUOTA,
         RunErrorCode.PROVIDER_QUOTA_EXHAUSTED, False, True),
        (ProviderHTTPError("HTTP 429: slow down", status_code=429, retry_after=7), ProviderErrorKind.RATE_LIMIT,
         RunErrorCode.PROVIDER_RATE_LIMITED, True, True),
        (ProviderHTTPError("HTTP 503: overloaded", status_code=503), ProviderErrorKind.SERVICE,
         RunErrorCode.PROVIDER_UNAVAILABLE, True, False),
        (ProviderHTTPError("HTTP 400: bad model", status_code=400), ProviderErrorKind.BAD_REQUEST,
         RunErrorCode.PROVIDER_BAD_REQUEST, False, False),
        (AppError(ErrorCode.PROVIDER_UPSTREAM_ERROR, "groq returned HTTP 504: gateway"), ProviderErrorKind.SERVICE,
         RunErrorCode.PROVIDER_UNAVAILABLE, True, False),
        (AppError(ErrorCode.PROVIDER_UPSTREAM_ERROR, "groq returned malformed JSON response"),
         ProviderErrorKind.UNKNOWN, RunErrorCode.UNKNOWN_PROVIDER_ERROR, False, False),
        (httpx.ConnectError("refused"), ProviderErrorKind.SERVICE, RunErrorCode.PROVIDER_UNAVAILABLE, True, False),
        (TimeoutError("slow"), ProviderErrorKind.TIMEOUT, RunErrorCode.PROVIDER_TIMEOUT, False, False),
        (RuntimeError("boom"), ProviderErrorKind.UNKNOWN, RunErrorCode.UNKNOWN_PROVIDER_ERROR, False, False),
        (AppError(ErrorCode.CREDENTIAL_MISSING, "no key"), ProviderErrorKind.CREDENTIAL, "CREDENTIAL_MISSING",
         False, False),
    ],
)
def test_classify_run_error(exc, kind, code, retryable, pauses):
    result = classify_run_error(exc)
    assert (result.kind, result.code, result.retryable, result.pauses_provider) == (kind, code, retryable, pauses)


def test_retry_after_parsing_and_countdown_bounds():
    assert parse_retry_after("12") == 12.0
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0
    assert parse_retry_after("-1") is None
    assert parse_retry_after(None) is None
    assert TransientGenerationError("x").countdown == 5.0
    assert TransientGenerationError("x", retry_after=0.1).countdown == 1.0
    assert TransientGenerationError("x", retry_after=9999).countdown == 3600.0
    assert TransientGenerationError("x", retry_after=600).countdown == 600.0


# ---------------------------------------------------------------- worker + API (integration)

def _start(api, repeats: int, request_id: str) -> tuple[str, uuid.UUID]:
    client = api["client"]
    proj_id = api["proj_a_id"]
    snap_id = _create_and_freeze_snapshot(client, proj_id, api["src_a_id"], repeats=repeats)
    started = client.post(f"/api/v1/projects/{proj_id}/generation",
                          json={"snapshot_id": snap_id, "request_id": request_id})
    assert started.status_code == 202
    return snap_id, uuid.UUID(started.json()["job_id"])


def _execute(api, job_id: uuid.UUID, adapter: MockLLMAdapter, max_attempts: int = 3) -> GenerationJob:
    with Session(api["engine"]) as db:
        return GenerationExecutionService(
            db, vault=api["vault"], registry=MockLLMAdapter.build_registry(adapter),
            settings=api["settings"], max_attempts=max_attempts,
        ).execute_job(job_id)


def _runs(api, job_id: uuid.UUID) -> list[GenerationRun]:
    with Session(api["engine"]) as db:
        return list(db.scalars(select(GenerationRun).where(GenerationRun.job_id == job_id)
                               .order_by(GenerationRun.ordinal)))


def test_raw_response_metadata_parsed_artifact_and_artifacts_endpoint(gen_api):
    api = gen_api
    client, proj_id = api["client"], api["proj_a_id"]
    _, job_id = _start(api, 3, "req-artifacts")
    adapter = MockLLMAdapter(ProviderId.GROQ, steps=[
        MockSuccess(content=GOOD_TEST),
        MockSuccess(content="Sorry, I cannot help with that."),
        MockSuccess(content=""),
    ])
    assert _execute(api, job_id, adapter).status == "FAILED"  # not every run completed

    good, prose, empty = _runs(api, job_id)
    # FR-GEN-002: raw text kept unchanged; metadata has hashes and usage, never the key.
    assert good.generated_code == GOOD_TEST
    meta = good.response_metadata
    assert meta["model_requested"] == "llama-3.3-70b-versatile"
    assert meta["finish_reason"] == "stop" and meta["usage"]["total_tokens"] == 64
    assert len(meta["user_prompt_sha256"]) == 64 and meta["response_chars"] == len(GOOD_TEST)
    assert "gsk_live" not in str(meta)
    # FR-GEN-003/004: fenced code extracted; artifact file holds the parsed module.
    assert good.status == "COMPLETED" and good.validation["eligible"] is True
    artifact = (api["artifact_dir"] / good.artifact_relpath).read_text(encoding="utf-8")
    assert artifact == good.parsed_code and "```" not in artifact

    # Prose with no extractable Python fails at the parse stage.
    assert prose.status == "FAILED"
    assert prose.validation["eligible"] is False
    assert prose.validation["failed_stage"] == "parsed"
    assert prose.error_info["code"] == "ARTIFACT_INVALID"
    assert prose.artifact_relpath is None

    # An empty response cannot be parsed: Parsing Failed, raw response kept (empty), no artifact.
    assert empty.status == "FAILED"
    assert empty.error_info["stage"] == "parse" and empty.error_info["code"] == "ARTIFACT_INVALID"
    assert empty.generated_code == "" and empty.artifact_relpath is None

    res = client.get(f"/api/v1/projects/{proj_id}/generation/runs/{good.id}/artifacts")
    assert res.status_code == 200
    body = res.json()
    [attempt] = body["attempts"]
    assert attempt["dispatch_state"] == "SENT" and attempt["response_received_at"]
    assert attempt["rendered_prompt_sha256"] == body["rendered_prompt_sha256"]
    assert body["rendered_prompt_redacted"]["user"] == adapter.calls[0].user_prompt
    assert attempt["validation"] == body["validation"]
    assert attempt["response_metadata"] == body["response_metadata"]
    assert body["raw_response"] == GOOD_TEST and body["parsed_test"] == good.parsed_code
    assert body["validation"]["stages"]["executable"] == "NOT_VERIFIED"
    failed = client.get(f"/api/v1/projects/{proj_id}/generation/runs/{empty.id}/artifacts").json()
    assert failed["parsed_test"] is None and failed["error"]["stage"] == "parse"

    dashboard = client.get(f"/api/v1/projects/{proj_id}/generation").json()
    by_id = {r["id"]: r for r in dashboard["runs"]}
    assert by_id[str(good.id)]["artifact_eligible"] is True
    assert by_id[str(empty.id)]["validation_failed_stage"] == "parsed"

    assert client.get(f"/api/v1/projects/{proj_id}/generation/runs/{uuid.uuid4()}/artifacts").status_code == 404
    api["state"]["user_id"] = api["owner_b"]
    foreign = client.get(f"/api/v1/projects/{proj_id}/generation/runs/{good.id}/artifacts")
    assert foreign.status_code == 404 and "def test" not in foreign.text


def test_failed_run_has_no_fake_response(gen_api):
    api = gen_api
    _, job_id = _start(api, 1, "req-no-fake")
    _execute(api, job_id, MockLLMAdapter(ProviderId.GROQ, steps=[MockTimeout()]))
    [run] = _runs(api, job_id)
    assert run.status == "TIMEOUT"
    assert run.generated_code is None and run.response_metadata is None and run.parsed_code is None


def test_quota_exhaustion_pauses_unsent_runs_and_keeps_completed_ones(gen_api):
    api = gen_api
    _, job_id = _start(api, 4, "req-quota")
    adapter = MockLLMAdapter(ProviderId.GROQ, steps=[
        MockSuccess(content=GOOD_TEST),
        MockHTTPError(status_code=429, body="You exceeded your current quota"),
    ])
    job = _execute(api, job_id, adapter)
    assert job.status == "PAUSED"
    first, quota, *unsent = _runs(api, job_id)
    assert first.status == "COMPLETED" and first.artifact_sha256  # completed result kept
    assert quota.status == "FAILED" and quota.error_info["code"] == "PROVIDER_QUOTA_EXHAUSTED"
    assert [r.status for r in unsent] == ["PAUSED", "PAUSED"]
    assert all(r.error_info["code"] == "PROVIDER_PAUSED" and r.attempt_count == 0 for r in unsent)
    assert len(adapter.calls) == 2  # paused runs were never sent
    assert job.error_summary == {
        "code": "PROVIDER_QUOTA_EXHAUSTED", "provider": "groq",
        "first_failed_run_ordinal": quota.ordinal,
        "first_failed_run_id": str(quota.id), "first_failed_ordinal": quota.ordinal,
        "unsent_runs": 2, "retry_after_seconds": None,
        "occurred_at": job.error_summary["occurred_at"],
    }
    jobs = api["client"].get(f"/api/v1/projects/{api['proj_a_id']}/generation").json()["jobs"]
    assert jobs[0]["error_summary"]["unsent_runs"] == 2


@pytest.mark.parametrize("interval,countdown", [(0.0, 1), (10.0, 10)])
def test_groq_tpm_retries_after_short_cooldown(gen_api, monkeypatch, interval, countdown):
    from types import SimpleNamespace

    from app.modules.generation import cooldown, service

    now = 100.0

    def advance(seconds):
        nonlocal now
        now += seconds

    clock = SimpleNamespace(monotonic=lambda: now, sleep=advance)
    monkeypatch.setattr(cooldown, "time", clock)
    monkeypatch.setattr(service, "time", clock)
    monkeypatch.setattr(cooldown, "_expiries", {})
    gen_api["settings"] = gen_api["settings"].model_copy(
        update={"redis_url": "", "generation_min_interval_seconds": interval}
    )
    _, job_id = _start(gen_api, 2, "req-groq-tpm")
    adapter = MockLLMAdapter(ProviderId.GROQ, steps=[
        MockHTTPError(status_code=429, body=GROQ_TPM_ERROR),
        MockSuccess(content=GOOD_TEST),
        MockSuccess(content=GOOD_TEST),
    ])
    with pytest.raises(TransientGenerationError) as retry:
        _execute(gen_api, job_id, adapter)
    assert retry.value.retry_after == pytest.approx(0.194999999)
    assert list(cooldown._expiries.values()) == [now + 1]
    assert retry.value.countdown == countdown
    first, second = _runs(gen_api, job_id)
    assert first.status == second.status == "QUEUED"
    assert first.error_info["code"] == "PROVIDER_RATE_LIMITED"
    assert second.attempt_count == 0
    advance(retry.value.countdown)
    assert _execute(gen_api, job_id, adapter).status == "COMPLETED"
    assert len(adapter.calls) == 3


def test_rate_limit_retries_with_retry_after_then_pauses_when_exhausted(gen_api, monkeypatch):
    api = gen_api
    _, job_id = _start(api, 2, "req-rate")
    limited = MockHTTPError(status_code=429, body="Rate limit reached", retry_after=12)
    adapter = MockLLMAdapter(ProviderId.GROQ, steps=[limited, limited])
    with pytest.raises(TransientGenerationError) as retry:
        _execute(api, job_id, adapter, max_attempts=2)
    assert retry.value.countdown == 12.0
    assert _runs(api, job_id)[0].status == "QUEUED"

    from app.modules.generation.cooldown import ProviderCooldown
    monkeypatch.setattr(ProviderCooldown, "remaining", lambda *_: 0.0)  # Retry-After elapsed
    job = _execute(api, job_id, adapter, max_attempts=2)  # second attempt: retries exhausted
    first, second = _runs(api, job_id)
    assert first.status == "FAILED" and first.error_info["code"] == "PROVIDER_RATE_LIMITED"
    assert job.status == "PAUSED" and second.status == "PAUSED"
    assert second.error_info["code"] == "PROVIDER_PAUSED"
    assert job.error_summary["retry_after_seconds"] == 12


def test_unknown_error_is_recorded_and_never_completed(gen_api):
    api = gen_api
    _, job_id = _start(api, 1, "req-unknown")

    def explode(_request, _key, _idx):
        raise RuntimeError("unexpected adapter crash")

    _execute(api, job_id, MockLLMAdapter(ProviderId.GROQ, steps=[explode]))
    [run] = _runs(api, job_id)
    assert run.status == "FAILED"
    assert run.error_info["code"] == "UNKNOWN_PROVIDER_ERROR" and run.error_info["occurred_at"]


@pytest.mark.parametrize("prompt_part", ["system", "user"])
def test_rendered_prompt_secret_is_blocked_before_provider(gen_api, monkeypatch, caplog, prompt_part):
    _, job_id = _start(gen_api, 1, f"req-prompt-secret-{prompt_part}")
    secret = f"gsk_{uuid.uuid4().hex}"
    render = GenerationExecutionService._render_frozen_prompt

    def render_with_secret(service, snapshot, run):
        system, user = render(service, snapshot, run)
        if prompt_part == "system":
            return f"{system}\n{secret}", user
        return system, f"{user}\n{secret}"

    monkeypatch.setattr(GenerationExecutionService, "_render_frozen_prompt", render_with_secret)
    adapter = MockLLMAdapter(ProviderId.GROQ, steps=[MockSuccess(content=GOOD_TEST)])
    job = _execute(gen_api, job_id, adapter)
    assert job.status == "FAILED"
    assert adapter.calls == []
    [run] = _runs(gen_api, job_id)
    assert run.status == "FAILED"
    assert run.error_info["stage"] == "prompt"
    assert run.error_info["code"] == "PROMPT_SECRET_DETECTED"
    assert run.generated_code is None and run.parsed_code is None
    assert run.response_metadata is None and run.artifact_relpath is None
    assert list(gen_api["artifact_dir"].rglob("*.py")) == []
    assert secret not in repr((vars(job), vars(run)))
    assert secret not in caplog.text

    path = f"/api/v1/projects/{gen_api['proj_a_id']}/generation"
    result = gen_api["client"].get(f"{path}/runs/{run.id}/artifacts")
    assert result.status_code == 200
    assert result.json()["error"]["code"] == "PROMPT_SECRET_DETECTED"
    [attempt] = result.json()["attempts"]
    assert attempt["dispatch_state"] == "NOT_SENT"
    assert attempt["finished_at"] and attempt["dispatched_at"] is None
    assert attempt["error_info"]["code"] == "PROMPT_SECRET_DETECTED"
    assert secret not in result.text


def test_progress_artifacts_and_cancel_work_with_empty_keyring(gen_api, monkeypatch):
    client, proj_id = gen_api["client"], gen_api["proj_a_id"]
    snap_id, finished_job = _start(gen_api, 1, "req-vault-artifact")
    secret = f"gsk_{uuid.uuid4().hex}"
    adapter = MockLLMAdapter(ProviderId.GROQ, steps=[
        MockSuccess(content=json.dumps({"test_module": json.loads(GOOD_TEST)["test_module"].replace("    assert", f"    # {secret}\n    assert")})),
    ])
    assert _execute(gen_api, finished_job, adapter).status == "COMPLETED"
    [run] = _runs(gen_api, finished_job)
    path = f"/api/v1/projects/{proj_id}/generation"
    queued = client.post(path, json={"snapshot_id": snap_id, "request_id": "req-vault-cancel"})
    assert queued.status_code == 202

    monkeypatch.delitem(app.dependency_overrides, get_vault)
    no_vault = gen_api["settings"].model_copy(update={"credential_encryption_keys": SecretStr("")})
    monkeypatch.setattr(security, "get_settings", lambda: no_vault)
    assert client.get(path).status_code == 200
    artifact = client.get(f"{path}/runs/{run.id}/artifacts")
    assert artifact.status_code == 200
    assert "[REDACTED]" in artifact.json()["raw_response"]
    assert "[REDACTED]" in artifact.json()["parsed_test"]
    assert secret not in artifact.text

    job_id = queued.json()["job_id"]
    cancelled = client.post(f"{path}/jobs/{job_id}/cancel", json={"reason": "Stop QA run"})
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert cancelled.json()["cancel_reason"] == "Stop QA run"
    unavailable = client.post(path, json={"snapshot_id": snap_id, "request_id": "req-no-vault"})
    assert unavailable.status_code == 503
    assert unavailable.json()["detail"]["code"] == "SERVICE_UNAVAILABLE"


def test_concurrent_starts_allow_only_one_active_job(gen_api):
    client, proj_id = gen_api["client"], gen_api["proj_a_id"]
    snap_id = _create_and_freeze_snapshot(client, proj_id, gen_api["src_a_id"], repeats=1)
    path = f"/api/v1/projects/{proj_id}/generation"
    ready = Barrier(2, timeout=5)

    def launch(request_id):
        ready.wait()
        return client.post(path, json={"snapshot_id": snap_id, "request_id": request_id})

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(launch, ("req-concurrent-a", "req-concurrent-b")))
    assert sorted(res.status_code for res in responses) == [202, 409]
    conflict = next(res for res in responses if res.status_code == 409)
    assert conflict.json()["detail"]["code"] == "GENERATION_CONFLICT"
    dashboard = client.get(path).json()
    [job] = dashboard["jobs"]
    assert job["status"] == "QUEUED"
    assert job["snapshot_id"] == snap_id
    assert len(dashboard["runs"]) == 1
    assert gen_api["enqueued_jobs"] == [uuid.UUID(job["id"])]


def test_broker_failure_is_recorded_and_same_request_retries_enqueue(gen_api, monkeypatch, caplog):
    client, proj_id = gen_api["client"], gen_api["proj_a_id"]
    snap_id = _create_and_freeze_snapshot(client, proj_id, gen_api["src_a_id"], repeats=1)
    path = f"/api/v1/projects/{proj_id}/generation"
    payload = {"snapshot_id": snap_id, "request_id": "req-broker"}
    broker_detail = f"private broker exception {uuid.uuid4()}"
    calls = []

    def enqueue(job_id):
        calls.append(job_id)
        if len(calls) == 1:
            raise RuntimeError(broker_detail)
        return "task-recovered"

    monkeypatch.setattr(generation_router, "enqueue_generation_job", enqueue)
    failed = client.post(path, json=payload)
    assert failed.status_code == 503
    assert failed.json()["detail"]["code"] == "SERVICE_UNAVAILABLE"
    progress = client.get(path)
    [job] = progress.json()["jobs"]
    assert job["status"] == "QUEUED" and job["celery_task_id"] is None
    assert job["error_summary"]["code"] == "BROKER_ENQUEUE_FAILED"
    assert broker_detail not in failed.text + progress.text + caplog.text
    assert client.post(path, json={**payload, "request_id": "different"}).status_code == 409

    ready = Barrier(2, timeout=5)

    def retry():
        ready.wait()
        return client.post(path, json=payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        retries = [pool.submit(retry) for _ in range(2)]
        for future in retries:
            retried = future.result()
            assert retried.status_code == 202
            assert retried.json()["job_id"] == job["id"]
            assert retried.json()["deduplicated"] is True
            assert retried.json()["run_count"] == 1
    assert client.post(path, json=payload).json()["deduplicated"] is True
    assert calls == [uuid.UUID(job["id"])] * 2

    dashboard = client.get(path).json()
    [recovered] = dashboard["jobs"]
    assert recovered["celery_task_id"] == "task-recovered"
    assert recovered["error_summary"] is None
    assert len(dashboard["runs"]) == 1


@pytest.mark.parametrize(("content","stage","error_stage"),[
    ("No code available.", "parsed", "parse"),
    ("def test_bad(:\n    pass", "syntax_valid", "syntax"),
    ("def helper():\n    return divide(1,1)", "structure_valid", "structure"),
    ("def test_wrong():\n    assert True", "target_linked", "target_link"),
])
def test_ineligible_artifacts_keep_diagnostics(gen_api,content,stage,error_stage):
    _, job_id = _start(gen_api,1,"bad-artifact")
    content = json.dumps({"test_module": content})
    adapter = MockLLMAdapter(ProviderId.GROQ,steps=[MockSuccess(content=content)])
    assert _execute(gen_api,job_id,adapter).status == "FAILED"
    base = f"/api/v1/projects/{gen_api['proj_a_id']}/generation"
    [run] = gen_api["client"].get(base).json()["runs"]
    assert run["status"] == "FAILED" and run["artifact_eligible"] is False
    body = gen_api["client"].get(f"{base}/runs/{run['id']}/artifacts").json()
    assert body["validation"]["failed_stage"] == stage
    assert body["validation"]["stages"]["executable"] == "NOT_VERIFIED"
    assert body["validation"]["pytest_collection"] == "NOT_VERIFIED"
    assert body["raw_response"] == content and body["response_metadata"]
    assert (body["parsed_test"] is None) == (stage == "parsed")
    assert body["error"]["stage"] == error_stage
    assert body["error"]["code"] == "ARTIFACT_INVALID"
    assert body["attempts"][0]["error_info"] == body["error"]
    assert body["artifact_sha256"] is None


def test_cross_job_pause_then_resume_and_cancel(gen_api,monkeypatch):
    from app.modules.generation.cooldown import ProviderCooldown
    _, job1 = _start(gen_api,2,"quota-first")
    adapter = MockLLMAdapter(ProviderId.GROQ,steps=[MockHTTPError(402),MockSuccess(content=GOOD_TEST)])
    assert _execute(gen_api,job1,adapter).status == "PAUSED"
    snapshot, job2 = _start(gen_api,1,"quota-second")
    assert _execute(gen_api,job2,adapter).status == "PAUSED"
    assert len(adapter.calls) == 1
    base = f"/api/v1/projects/{gen_api['proj_a_id']}/generation"
    client = gen_api["client"]
    [run] = _runs(gen_api,job2)
    [attempt] = client.get(f"{base}/runs/{run.id}/artifacts").json()["attempts"]
    assert attempt["dispatch_state"] == "NOT_SENT" and attempt["dispatched_at"] is None
    assert attempt["error_info"]["code"] == "PROVIDER_PAUSED"
    assert client.post(f"{base}/jobs/{job1}/cancel").json()["status"] == "CANCELLED"
    assert [r.status for r in _runs(gen_api,job1)] == ["FAILED","CANCELLED"]
    monkeypatch.setattr(ProviderCooldown,"remaining",lambda *_: 0)
    response = client.post(base,json={"snapshot_id":snapshot,"request_id":"quota-second"})
    assert response.json()["job_id"] == str(job2)
    assert _execute(gen_api,job2,adapter).status == "COMPLETED"
    assert len(adapter.calls) == 2
    assert _runs(gen_api,job2)[0].attempt_count == 2


def test_response_strings_are_scrubbed_before_storage(gen_api):
    from app.modules.generation.service import _scrub
    marker = "gsk_" + uuid.uuid4().hex
    assert marker not in str(_scrub({"nested":[{"headers":{"Authorization":marker}}, marker]}))
    _, job_id = _start(gen_api,1,"metadata")
    adapter = MockLLMAdapter(ProviderId.GROQ,steps=[MockSuccess(content=GOOD_TEST,finish_reason=marker)])
    assert _execute(gen_api,job_id,adapter).status == "COMPLETED"
    [run] = _runs(gen_api,job_id)
    assert run.response_metadata["finish_reason"] == "[REDACTED]"
    base = f"/api/v1/projects/{gen_api['proj_a_id']}/generation"
    assert marker not in gen_api["client"].get(f"{base}/runs/{run.id}/artifacts").text



def test_missing_credential_after_launch_is_not_sent(gen_api):
    _, job_id = _start(gen_api,1,"deleted-credential")
    base = f"/api/v1/projects/{gen_api['proj_a_id']}"
    client = gen_api["client"]
    assert client.delete(f"{base}/ai-configs/groq").status_code == 204
    adapter = MockLLMAdapter()
    assert _execute(gen_api,job_id,adapter).status == "FAILED"
    assert adapter.calls == []
    [run] = client.get(f"{base}/generation").json()["runs"]
    [attempt] = run["attempts"]
    assert attempt["dispatch_state"] == "NOT_SENT" and attempt["dispatched_at"] is None
    assert attempt["error_info"]["code"] == "CREDENTIAL_MISSING"


def test_frozen_protocol_is_rechecked_before_dispatch(gen_api):
    from sqlalchemy import update

    from app.modules.experiments.models import ExperimentSnapshot

    sid, job_id = _start(gen_api,1,"corrupt-protocol")
    with Session(gen_api["engine"]) as db:
        snapshot = db.get(ExperimentSnapshot,uuid.UUID(sid))
        prompts = dict(snapshot.frozen_prompts)
        prompts["L1"] = {**prompts["L1"],"origin":"LEGACY_UNKNOWN"}
        db.execute(update(ExperimentSnapshot).where(ExperimentSnapshot.id==snapshot.id).values(frozen_prompts=prompts))
        db.commit()
    adapter = MockLLMAdapter()
    assert _execute(gen_api,job_id,adapter).status == "FAILED"
    assert adapter.calls == []
    base = f"/api/v1/projects/{gen_api['proj_a_id']}/generation"
    [run] = gen_api["client"].get(base).json()["runs"]
    [attempt] = run["attempts"]
    assert attempt["dispatch_state"] == "NOT_SENT"
    assert attempt["error_info"]["code"] == "PROMPT_NOT_APPROVED"


def test_cancel_after_prepare_never_sends(gen_api,monkeypatch):
    from app.modules.generation.repository import GenerationRepository

    _, job_id = _start(gen_api,2,"prepared-cancel")
    base = f"/api/v1/projects/{gen_api['proj_a_id']}/generation"
    client = gen_api["client"]
    mark_sending = GenerationRepository.mark_sending
    def cancel_before_dispatch(repo,*args):
        response = client.post(f"{base}/jobs/{job_id}/cancel")
        assert response.json()["status"] == "CANCELLED"
        return mark_sending(repo,*args)
    monkeypatch.setattr(GenerationRepository,"mark_sending",cancel_before_dispatch)
    adapter = MockLLMAdapter()
    assert _execute(gen_api,job_id,adapter).status == "CANCELLED"
    assert not adapter.calls
    first, second = client.get(base).json()["runs"]
    assert first["status"] == second["status"] == "CANCELLED"
    assert not second["attempts"]
    [attempt] = first["attempts"]
    assert attempt["dispatch_state"] == "NOT_SENT"
    assert attempt["finished_at"] and attempt["error_info"]["code"] == "CANCELLED"



def test_canonical_json_module_is_checked_as_python():
    import json

    module = "def test_divide():\n    assert divide(6, 2) == 3\n"
    check = check_generated_output(json.dumps({"test_module": module}), "divide")
    assert check.eligible and check.parsed_code == module
    assert check_generated_output('{"test_module": 1}', "divide").failed_stage == "parsed"


def test_local_cooldown_is_scoped_and_expires(monkeypatch):
    from app.modules.generation import cooldown

    now = [100.0]
    monkeypatch.setattr(cooldown, "_expiries", {})
    monkeypatch.setattr(cooldown.time,"monotonic",lambda:now[0])
    first,second = cooldown.ProviderCooldown(""),cooldown.ProviderCooldown("")
    owner = uuid.uuid4()
    key = first.key(owner,"groq","model")
    first.pause(key,3)
    assert second.remaining(key) == 3
    assert not second.remaining(first.key(uuid.uuid4(),"groq","model"))
    assert not second.remaining(first.key(owner,"groq","other"))
    assert not second.remaining(first.key(owner,"gemini","model"))
    now[0] += 4
    assert not second.remaining(key)
