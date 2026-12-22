"""Executions API and worker (FR-EXE-001..004, FR-EVL-002) — #45–#49.

The default launcher is disabled, so real runs end BLOCKED. Runner outcomes are exercised with a fake
launcher that returns canned runner output; no generated code is executed."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.exceptions import AppError, ErrorCode
from app.infrastructure.llm import ProviderId
from app.infrastructure.llm.mock import MockLLMAdapter, MockSuccess
from app.infrastructure.queue.celery_app import celery_app
from app.infrastructure.sandbox.launcher import LaunchRequest, LaunchResult
from app.infrastructure.sandbox.policy import SandboxPolicy
from app.infrastructure.sandbox.results import JUNIT_BEGIN, JUNIT_END
from app.jobs import tasks
from app.modules.audit.models import AuditEvent
from app.modules.datasets.service import DatasetService
from app.modules.evaluation.models import MetricRecord
from app.modules.evaluation.service import EvaluationService
from app.modules.execution import router as execution_router
from app.modules.execution.models import Execution
from app.modules.execution.service import ExecutionWorker
from app.modules.generation.models import GenerationAttempt, GenerationRun
from app.modules.generation.service import GenerationExecutionService
from app.modules.sources.service import SourceService
from tests.integration.test_generation_retry_cancel import (  # noqa: F401 — fixture reuse
    _create_and_freeze_snapshot,
    gen_qa_api,
)

GOOD_TEST = "from target import divide\n\ndef test_divide():\n    assert divide(6, 2) == 3.0\n\ndef test_zero():\n    assert divide(0, 1) == 0\n"
JUNIT_OK = (
    '<testsuite tests="2"><testcase classname="test_generated" name="test_divide" time="0.01"/>'
    '<testcase classname="test_generated" name="test_zero" time="0.02"><failure message="assert 1 == 0"/></testcase>'
    "</testsuite>"
)


@pytest.fixture
def exec_api(gen_qa_api, monkeypatch, tmp_path):  # noqa: F811
    api = gen_qa_api
    queued: list[uuid.UUID] = []
    monkeypatch.setattr(execution_router, "enqueue_execution", lambda eid: queued.append(eid) or f"task-{eid}")
    api["settings"].sandbox_workdir = str(tmp_path / "sandbox-work")
    api["queued"] = queued
    return api


def _eligible_run(api, content: str = GOOD_TEST, request_id: str = "req-exec") -> GenerationRun:
    client, proj_id = api["client"], api["proj_a_id"]
    snap_id = _create_and_freeze_snapshot(client, proj_id, api["src_a_id"], repeats=1,
                                          dataset_id=api["ds_a_id"], dataset_rev=api["ds_a_rev"])
    job_id = uuid.UUID(client.post(f"/api/v1/projects/{proj_id}/generation",
                                   json={"snapshot_id": snap_id, "request_id": request_id}).json()["job_id"])
    with Session(api["engine"]) as db:
        GenerationExecutionService(
            db, vault=api["vault"], settings=api["settings"],
            registry=MockLLMAdapter.build_registry(MockLLMAdapter(ProviderId.GROQ, steps=[MockSuccess(content=json.dumps({"test_module": content}))])),
        ).execute_job(job_id)
        run = db.scalars(select(GenerationRun).where(GenerationRun.job_id == job_id)).one()
        db.expunge(run)
        return run


class FakeLauncher:
    def __init__(self, result: Callable[[LaunchRequest, Callable[[], bool]], LaunchResult]):
        self.policy = SandboxPolicy()
        self.result = result
        self.requests: list[LaunchRequest] = []
        self.workspace_files: list[str] = []
        self.terminated: list[str] = []
        self.terminate_problem: str | None = None

    def terminate(self, container_name):
        self.terminated.append(container_name)
        return self.terminate_problem

    def run(self, request, should_cancel):
        self.requests.append(request)
        self.workspace_files = sorted(p.name for p in Path(request.workspace_host_path).iterdir())
        return self.result(request, should_cancel)


def _work(api, execution_id: str, launcher=None) -> Execution:
    with Session(api["engine"]) as db:
        execution = ExecutionWorker(db, launcher=launcher, settings=api["settings"]).run(uuid.UUID(execution_id))
        db.refresh(execution)
        db.expunge(execution)
        return execution


def test_trigger_records_oracle_policy_and_blocks_while_sandbox_disabled(exec_api):
    api = exec_api
    client, proj_id = api["client"], api["proj_a_id"]
    run = _eligible_run(api)
    created = client.post(f"/api/v1/projects/{proj_id}/executions", json={"suite_name": "Divide suite"})
    assert created.status_code == 201
    body = created.json()
    assert body["status"] == "QUEUED" and body["generation_run_id"] == str(run.id)
    assert body["total_cases"] == 2 and body["artifact_sha256"] == run.artifact_sha256
    assert body["sandbox_policy"]["network"] == "none" and body["sandbox_policy"]["timeout_seconds"] == 60
    assert body["sandbox_policy"]["memory"] == "1 GiB" and body["sandbox_policy"]["cpus"] == 1.0
    # FR-EVL-002: dataset expected value is traceable but not verified (no reference run yet -> usable=False).
    [row] = body["oracle"]["rows"]
    assert row["source"] == "DATASET_UNVERIFIED" and row["expected_output"] == "3.0"
    assert row["usable"] is False and row["is_ground_truth"] is False and row["verified"] is False
    assert row["provenance"]["dataset_sha256"] and api["queued"] == [uuid.UUID(body["id"])]

    finished = _work(api, body["id"])  # default launcher: disabled
    assert finished.status == "BLOCKED"
    assert finished.duration_ms is None
    assert finished.measurement_evidence is None
    assert finished.error_info["code"] == "SANDBOX_DISABLED"
    assert finished.passed_cases == finished.failed_cases == 0 and finished.cases == []
    assert not Path(api["settings"].sandbox_workdir).exists()  # nothing staged on the host
    detail = client.get(f"/api/v1/projects/{proj_id}/executions/{body['id']}").json()
    assert detail["status"] == "BLOCKED" and any(log["level"] == "SECURITY" for log in detail["logs"])
    listed = client.get(f"/api/v1/projects/{proj_id}/executions").json()
    assert [e["id"] for e in listed] == [body["id"]] and listed[0]["logs"] == [] and listed[0]["oracle"] is None

    with Session(api["engine"]) as db:
        actions = [e.action for e in db.scalars(select(AuditEvent)) if e.resource_id == uuid.UUID(body["id"])]
    assert actions == ["execution.started"]


def test_generation_task_and_blocked_execution_persist_scoped_metrics(exec_api, monkeypatch):
    api = exec_api
    client, project_id = api["client"], api["proj_a_id"]
    base = f"/api/v1/projects/{project_id}"
    snapshot_id = _create_and_freeze_snapshot(client, project_id, api["src_a_id"], repeats=1)
    job_id = client.post(f"{base}/generation", json={
        "snapshot_id": snapshot_id, "request_id": "auto-evaluation",
    }).json()["job_id"]
    adapter = MockLLMAdapter(ProviderId.GROQ, steps=[
        MockSuccess(content=json.dumps({"test_module": GOOD_TEST})),
    ])
    monkeypatch.setattr(tasks, "SessionLocal", lambda: Session(api["engine"]))
    monkeypatch.setattr(tasks, "_worker_vault", lambda: api["vault"])
    monkeypatch.setattr(tasks, "_worker_settings", lambda: api["settings"])
    monkeypatch.setattr(tasks, "_worker_registry", lambda: MockLLMAdapter.build_registry(adapter))
    assert tasks.execute_generation_job.run(job_id)["status"] == "COMPLETED"
    with Session(api["engine"]) as db:
        run_id = db.scalars(select(GenerationRun.id).where(GenerationRun.job_id == uuid.UUID(job_id))).one()
        aggregate = db.scalars(select(MetricRecord).where(
            MetricRecord.snapshot_id == uuid.UUID(snapshot_id), MetricRecord.run_id.is_(None),
        )).one()
        assert aggregate.metric_name == "generation_success_rate" and aggregate.state == "N/A"
    evaluation_url = f"{base}/evaluations/runs/{run_id}"
    assert client.get(evaluation_url).json()["evaluation_scope"] == "run"

    created = client.post(f"{base}/executions", json={"generation_run_id": str(run_id)}).json()
    assert created["status"] == "QUEUED" and created["metrics"] is None
    assert client.get(f"{base}/executions/{created['id']}").json()["metrics"] is None
    finished = _work(api, created["id"])
    assert finished.status == "BLOCKED" and finished.error_info["code"] == "SANDBOX_DISABLED"
    evaluation = client.get(evaluation_url, params={"execution_id": created["id"]})
    assert evaluation.status_code == 200
    assert evaluation.json()["evaluation_scope"] == "execution"
    assert evaluation.json()["execution_id"] == created["id"]
    [listed] = client.get(f"{base}/executions").json()
    detail = client.get(f"{base}/executions/{created['id']}").json()
    # Appendix D requires verified pytest collection for generation success.
    assert listed["metrics"] == detail["metrics"] == {
        "structural_validity": 100.0, "syntax_validity": 100.0, "validity": 100.0,
        "assertion_quality": "N/A", "assertion_score": "N/A", "generation_success_rate": "N/A",
        "pytest_collection": "N/A", "runtime_pass_rate": "N/A", "execution_duration": "N/A",
        "coverage": "N/A", "line_coverage": "N/A", "branch_coverage": "N/A", "mutation_score": "N/A",
    }
    [reported] = client.get(f"{base}/reports/results").json()["runs"]
    assert reported["execution_id"] == created["id"]
    assert reported["evaluation_key"] == evaluation.json()["evaluation_key"]
    for name in ("structural_validity", "syntax_validity", "generation_success_rate", "coverage", "mutation_score"):
        assert reported["metrics"][name] == detail["metrics"][name]


def test_partial_generation_evaluates_only_missing_terminal_runs_and_dispatched_cancellations(
    exec_api, monkeypatch,
):
    api = exec_api
    client, project_id = api["client"], api["proj_a_id"]
    snapshot_id = _create_and_freeze_snapshot(client, project_id, api["src_a_id"], repeats=6)
    job_id = uuid.UUID(client.post(f"/api/v1/projects/{project_id}/generation", json={
        "snapshot_id": snapshot_id, "request_id": "partial-evaluation",
    }).json()["job_id"])
    calls = []

    def evaluate_run(_self, owner_id, pid, run_id):
        assert (owner_id, pid) == (api["owner_a"], project_id)
        calls.append(run_id)
        if run_id == ids[0]:
            raise AppError(ErrorCode.INPUT_INVALID, "Ineligible run")

    def evaluate_snapshot(_self, _owner_id, _pid, sid):
        calls.append(sid)

    monkeypatch.setattr(EvaluationService, "evaluate_run", evaluate_run)
    monkeypatch.setattr(EvaluationService, "evaluate_snapshot_generation_success", evaluate_snapshot)
    with Session(api["engine"]) as db:
        runs = list(db.scalars(select(GenerationRun).where(
            GenerationRun.job_id == job_id,
        ).order_by(GenerationRun.ordinal)))
        ids = [r.id for r in runs]
        statuses = ["FAILED", "TIMEOUT", "CANCELLED", "CANCELLED", "COMPLETED", "QUEUED"]
        for run, status in zip(runs, statuses, strict=True):
            run.status = status
        for run, dispatch in zip(runs[2:4], ["SENT", "NOT_SENT"], strict=True):
            run.attempt_count = 1
            db.add(GenerationAttempt(run_id=run.id, attempt_no=1, dispatch_state=dispatch, created_at=utcnow()))
        db.add(MetricRecord(
            project_id=project_id, snapshot_id=uuid.UUID(snapshot_id), run_id=ids[4],
            metric_name="syntax_validity", state="MEASURED", numeric_value=0.0, details={}, evaluated_at=utcnow(),
        ))
        db.commit()
        tasks._evaluate_generation_job(db, uuid.uuid4())  # a job removed before evaluation
        assert calls == []
        tasks._evaluate_generation_job(db, job_id)
    assert calls == [ids[0], ids[1], ids[2], uuid.UUID(snapshot_id)]


def test_measured_zero_is_numeric_and_does_not_leak_to_a_sibling_execution(exec_api):
    api = exec_api
    _eligible_run(api)
    client = api["client"]
    url = f"/api/v1/projects/{api['proj_a_id']}/executions"
    first = client.post(url, json={}).json()["id"]
    junit = JUNIT_OK.replace('time="0.01"/>', 'time="0.01"><failure/></testcase>')
    launcher = FakeLauncher(lambda *_: LaunchResult(1, f"{JUNIT_BEGIN}{junit}{JUNIT_END}", "", 420))
    assert _work(api, first, launcher).status == "COMPLETED"
    second = client.post(url, json={}).json()["id"]
    assert _work(api, second).status == "BLOCKED"
    metrics = {entry["id"]: entry["metrics"] for entry in client.get(url).json()}
    assert metrics[first] == client.get(f"{url}/{first}").json()["metrics"]
    assert isinstance(metrics[first]["runtime_pass_rate"], float)
    assert metrics[first]["runtime_pass_rate"] == 0.0
    assert metrics[first]["generation_success_rate"] == 100.0
    assert metrics[second]["runtime_pass_rate"] == "N/A"
    assert metrics[second]["generation_success_rate"] == "N/A"


def test_legacy_blocked_batches_use_only_static_metrics_and_latest_snapshot_in_bulk(exec_api):
    api = exec_api
    run = _eligible_run(api)
    client = api["client"]
    url = f"/api/v1/projects/{api['proj_a_id']}/executions"
    blocked, sibling, completed, queued = [client.post(url, json={}).json()["id"] for _ in range(4)]
    now = utcnow()

    def metric(name, value, key, *, execution_id=None, snapshot=False, older=False):
        return MetricRecord(
            project_id=run.project_id, snapshot_id=run.snapshot_id, run_id=None if snapshot else run.id,
            execution_id=uuid.UUID(execution_id) if execution_id else None, evaluation_key=key,
            metric_name=name, state=value if isinstance(value, str) else "MEASURED",
            numeric_value=None if isinstance(value, str) else value, details={},
            evaluated_at=now - timedelta(seconds=1) if older else now,
        )

    with Session(api["engine"]) as db:
        for execution_id in (blocked, sibling):
            db.get(Execution, uuid.UUID(execution_id)).status = "BLOCKED"
        db.get(Execution, uuid.UUID(completed)).status = "COMPLETED"
        db.add_all([
            metric("syntax_validity", 0.0, "run"),
            metric("structural_validity", 100.0, "run"),
            metric("assertion_quality", 0.0, "run"),
            metric("line_coverage", 80.0, "run"),
            metric("mutation_score", "TIMEOUT", "run"),
            metric("generation_success_rate", 0.0, "old-snapshot", snapshot=True, older=True),
            metric("generation_success", 100.0, "snapshot", snapshot=True),
            metric("syntax_validity", 100.0, "old", execution_id=completed, older=True),
            metric("line_coverage", 0.0, "latest", execution_id=completed),
            metric("mutation_score", "TIMEOUT", "latest", execution_id=completed),
            metric("branch_coverage", "FAILED", "latest", execution_id=completed),
        ])
        db.commit()

    metric_queries = []

    def track_queries(_conn, _cursor, statement, *_args):
        if "metric_records" in statement:
            metric_queries.append(statement)

    event.listen(api["engine"], "before_cursor_execute", track_queries)
    try:
        metrics = {entry["id"]: entry["metrics"] for entry in client.get(url).json()}
    finally:
        event.remove(api["engine"], "before_cursor_execute", track_queries)
    assert len(metric_queries) <= 2
    assert metrics[queued] is None
    static = metrics[blocked]
    assert static == metrics[sibling] == client.get(f"{url}/{blocked}").json()["metrics"]
    assert static["structural_validity"] == static["generation_success_rate"] == 100.0
    assert static["syntax_validity"] == static["validity"] == 0.0
    assert static["assertion_quality"] == static["assertion_score"] == 0.0
    assert static["coverage"] == static["line_coverage"] == static["mutation_score"] == "N/A"
    scoped = metrics[completed]
    assert scoped["syntax_validity"] == "N/A"  # no merging older batches or run-level results
    assert scoped["coverage"] == scoped["line_coverage"] == 0.0
    assert isinstance(scoped["coverage"], float)
    assert scoped["branch_coverage"] == "FAILED" and scoped["mutation_score"] == "TIMEOUT"


def test_evaluation_domain_error_does_not_undo_blocked_execution(exec_api, monkeypatch):
    api = exec_api
    _eligible_run(api)
    url = f"/api/v1/projects/{api['proj_a_id']}/executions"
    execution_id = api["client"].post(url, json={}).json()["id"]

    def removed(*_args):
        assert _load(api, uuid.UUID(execution_id)).status == "BLOCKED"
        raise AppError(ErrorCode.NOT_FOUND, "Run removed")

    monkeypatch.setattr(EvaluationService, "evaluate_run", removed)
    assert _work(api, execution_id).status == "BLOCKED"
    assert api["client"].get(f"{url}/{execution_id}").json()["metrics"] is None


def test_trigger_with_broker_down_fails_the_run_and_returns_503(exec_api, monkeypatch, caplog):
    api = exec_api
    client, proj_id = api["client"], api["proj_a_id"]
    _eligible_run(api)
    broker_detail = f"private broker exception {uuid.uuid4()}"

    def broker_down(_execution_id):
        raise ConnectionError(broker_detail)

    monkeypatch.setattr(execution_router, "enqueue_execution", broker_down)
    failed = client.post(f"/api/v1/projects/{proj_id}/executions", json={})

    assert failed.status_code == 503
    assert failed.json()["detail"]["code"] == "SERVICE_UNAVAILABLE"
    [listed] = client.get(f"/api/v1/projects/{proj_id}/executions").json()
    assert listed["status"] == "FAILED" and listed["completed_at"] is not None
    assert listed["error"]["code"] == "BROKER_ENQUEUE_FAILED" and listed["error"]["stage"] == "queue"
    assert listed["passed_cases"] == listed["failed_cases"] == 0
    assert broker_detail not in failed.text + str(listed) + caplog.text

    # NFR-REL-002 / SRS 3.13: a late redelivery never starts the ended run.
    launcher = FakeLauncher(lambda *_: pytest.fail("a failed run must not be launched"))
    assert _work(api, listed["id"], launcher).status == "FAILED" and launcher.requests == []
    assert client.post(f"/api/v1/projects/{proj_id}/executions/{listed['id']}/cancel").status_code == 409


def test_worker_records_runner_results_and_safe_logs(exec_api):
    api = exec_api
    _eligible_run(api)
    body = api["client"].post(f"/api/v1/projects/{api['proj_a_id']}/executions", json={}).json()
    out = f"collected 2 items\n{JUNIT_BEGIN}\n{JUNIT_OK}\n{JUNIT_END}\nkey=gsk_live_leaky_secret_1234567890\n"
    launcher = FakeLauncher(lambda req, _: LaunchResult(1, out + req.workspace_host_path, "", 420))
    finished = _work(api, body["id"], launcher)
    assert finished.status == "COMPLETED"  # the suite ran; one test failed
    assert (finished.passed_cases, finished.failed_cases, finished.total_cases) == (1, 1, 2)
    assert [c["status"] for c in finished.cases] == ["PASSED", "FAILED"] and finished.duration_ms == 420
    assert launcher.workspace_files == ["target.py", "test_generated.py"]
    assert launcher.requests[0].command[-1] == "test_generated.py"
    logs = str(finished.logs)
    assert "gsk_live_leaky_secret" not in logs and api["settings"].sandbox_workdir not in logs


@pytest.mark.parametrize(("result", "status", "code"), [
    (LaunchResult(None, "", "", 60000, timed_out=True), "TIMEOUT", "RUNNER_TIMEOUT"),
    (LaunchResult(137, "", "", 900, oom_killed=True), "TIMEOUT", "RUNNER_TIMEOUT"),  # SRS 3.15: 60 s or 1 GiB
    (LaunchResult(0, f"{JUNIT_BEGIN}{JUNIT_OK}{JUNIT_END}", "", 5), "FAILED", "RUNNER_ERROR"),
    (LaunchResult(1, f"{JUNIT_BEGIN}{JUNIT_OK}{JUNIT_END}" * 2, "", 5), "FAILED", "RUNNER_ERROR"),
    (LaunchResult(78, "", "Sandbox execution is disabled", 5), "BLOCKED", "SANDBOX_DISABLED"),
    (LaunchResult(2, "interrupted", "", 5), "FAILED", "RUNNER_ERROR"),
    (LaunchResult(5, f"{JUNIT_BEGIN}<testsuite/>{JUNIT_END}", "", 5), "FAILED", "NO_TESTS_COLLECTED"),
    (LaunchResult(0, f"{JUNIT_BEGIN}<!DOCTYPE x><testsuite/>{JUNIT_END}", "", 5), "FAILED", "RUNNER_ERROR"),
])
def test_worker_never_turns_runner_problems_into_results(exec_api, result, status, code):
    api = exec_api
    _eligible_run(api)
    body = api["client"].post(f"/api/v1/projects/{api['proj_a_id']}/executions", json={}).json()
    finished = _work(api, body["id"], FakeLauncher(lambda *_: result))
    assert finished.status == status and finished.error_info["code"] == code
    assert finished.passed_cases == 0
    if status == "TIMEOUT":
        assert finished.timeout_cases == 2 and {c["status"] for c in finished.cases} == {"TIMEOUT"}


def test_cancel_queued_now_and_running_after_worker_confirms(exec_api):
    api = exec_api
    client, proj_id = api["client"], api["proj_a_id"]
    _eligible_run(api)
    url = f"/api/v1/projects/{proj_id}/executions"
    first = client.post(url, json={}).json()
    cancelled = client.post(f"{url}/{first['id']}/cancel", json={"reason": "Not needed"})
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED"
    assert cancelled.json()["cancel_reason"] == "Not needed" and cancelled.json()["cancelled_at"]
    assert _work(api, first["id"]).status == "CANCELLED"  # worker redelivery is a no-op
    again = client.post(f"{url}/{first['id']}/cancel", json={})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "EXECUTION_CANNOT_BE_CANCELLED"

    second = client.post(url, json={}).json()

    def cancel_while_running(_req, should_cancel):
        response = client.post(f"{url}/{second['id']}/cancel", json={})
        assert response.json()["status"] == "CANCELLING"
        assert should_cancel() is True
        return LaunchResult(None, "partial output", "", 900, cancelled=True)

    finished = _work(api, second["id"], FakeLauncher(cancel_while_running))
    assert finished.status == "CANCELLED" and finished.passed_cases == 0
    assert any("partial output" in log["message"] for log in finished.logs)


def test_ownership_eligibility_and_validation(exec_api):
    api = exec_api
    client, proj_id = api["client"], api["proj_a_id"]
    url = f"/api/v1/projects/{proj_id}/executions"
    no_artifact = client.post(url, json={})
    assert no_artifact.status_code == 422 and "generation_run_id" in no_artifact.json()["detail"]["fields"]

    bad = _eligible_run(api, content="def helper():\n    return 1\n", request_id="req-bad")
    not_eligible = client.post(url, json={"generation_run_id": str(bad.id)})
    assert not_eligible.status_code == 422
    assert client.post(url, json={"generation_run_id": str(uuid.uuid4())}).status_code == 404
    assert client.post(url, json={"source_id": str(api["src_b_id"]), "generation_run_id": str(bad.id)}).status_code == 422
    assert client.post(url, json={"unknown": 1}).status_code == 422
    assert client.get(f"{url}/{uuid.uuid4()}").status_code == 404

    good = _eligible_run(api, request_id="req-good")
    foreign_source = client.post(url, json={"source_id": str(api["src_b_id"]), "generation_run_id": str(good.id)})
    assert foreign_source.status_code == 404
    mine = client.post(url, json={"generation_run_id": str(good.id)}).json()
    api["state"]["user_id"] = api["owner_b"]
    assert client.get(url).status_code == 404
    assert client.get(f"{url}/{mine['id']}").status_code == 404
    assert client.post(f"{url}/{mine['id']}/cancel", json={}).status_code == 404


def test_worker_never_leaves_an_execution_running_after_an_unexpected_error(exec_api, tmp_path):
    """Review fix: an OSError while preparing the workspace or a crashing launcher ends FAILED, not RUNNING."""
    api = exec_api
    _eligible_run(api)
    url = f"/api/v1/projects/{api['proj_a_id']}/executions"

    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x", encoding="utf-8")
    api["settings"].sandbox_workdir = str(blocker)  # mkdir under a file fails with an OSError
    first = api["client"].post(url, json={}).json()
    finished = _work(api, first["id"], FakeLauncher(lambda *_: LaunchResult(0, "", "", 1)))
    assert finished.status == "FAILED" and finished.error_info["stage"] == "workspace"
    assert finished.error_info["code"] == "WORKSPACE_ERROR" and finished.completed_at is not None

    api["settings"].sandbox_workdir = str(tmp_path / "sandbox-work-2")

    def crash(*_):
        raise RuntimeError("docker daemon went away")

    second = api["client"].post(url, json={}).json()
    finished = _work(api, second["id"], FakeLauncher(crash))
    assert finished.status == "FAILED" and finished.error_info["code"] == "RUNNER_ERROR"
    assert not any(Path(api["settings"].sandbox_workdir).iterdir())  # still cleaned up


def test_disabled_sandbox_blocks_without_writing_generated_code_to_disk(exec_api):
    """Review fix: with the sandbox disabled nothing is staged on the host (and no workdir is required)."""
    api = exec_api
    _eligible_run(api)
    body = api["client"].post(f"/api/v1/projects/{api['proj_a_id']}/executions", json={}).json()
    finished = _work(api, body["id"])
    assert finished.status == "BLOCKED" and finished.started_at is not None
    assert not Path(api["settings"].sandbox_workdir).exists()


def test_cancel_while_pending_is_not_overwritten_by_the_worker(exec_api, monkeypatch):
    """Review fix: a cancel that lands while the workspace is prepared stops the run before the sandbox."""
    api = exec_api
    client, proj_id = api["client"], api["proj_a_id"]
    _eligible_run(api)
    url = f"/api/v1/projects/{proj_id}/executions"
    body = client.post(url, json={}).json()
    original = ExecutionWorker._workspace

    def workspace_then_cancel(self, execution, run, code):
        path = original(self, execution, run, code)
        response = client.post(f"{url}/{body['id']}/cancel", json={})
        assert response.json()["status"] == "CANCELLED"  # PENDING cancels immediately
        return path

    monkeypatch.setattr(ExecutionWorker, "_workspace", workspace_then_cancel)
    launcher = FakeLauncher(lambda *_: LaunchResult(0, "", "", 1))
    finished = _work(api, body["id"], launcher)
    assert finished.status == "CANCELLED" and launcher.requests == []
    assert not any(Path(api["settings"].sandbox_workdir).iterdir())


def _lost_run(api, status: str, *, minutes: int) -> tuple[uuid.UUID, Path]:
    """An execution whose worker disappeared `minutes` ago, with its workspace left behind."""
    body = api["client"].post(f"/api/v1/projects/{api['proj_a_id']}/executions", json={}).json()
    execution_id = uuid.UUID(body["id"])
    with Session(api["engine"]) as db:
        execution = db.get(Execution, execution_id)
        execution.status = status
        execution.started_at = utcnow() - timedelta(minutes=minutes)
        execution.container_name = f"tql-exec-{execution_id.hex}"
        db.commit()
    workspace = Path(api["settings"].sandbox_workdir) / execution_id.hex
    workspace.mkdir(parents=True)
    (workspace / "test_generated.py").write_text("", encoding="utf-8")
    return execution_id, workspace


def _recover(api, launcher) -> int:
    with Session(api["engine"]) as db:
        return ExecutionWorker(db, launcher=launcher, settings=api["settings"]).recover_stale()


def _load(api, execution_id: uuid.UUID) -> Execution:
    with Session(api["engine"]) as db:
        execution = db.get(Execution, execution_id)
        db.expunge(execution)
        return execution


@pytest.mark.parametrize(("status", "problem", "expected"), [
    ("PENDING", None, "FAILED"),
    ("RUNNING", None, "FAILED"),
    ("CANCELLING", None, "CANCELLED"),
    ("CANCELLING", "container cleanup exited 1", "FAILED"),  # unconfirmed stop is not Cancelled
])
def test_lost_worker_is_recovered_without_replay_or_orphans(exec_api, status, problem, expected):
    api = exec_api
    _eligible_run(api)
    execution_id, workspace = _lost_run(api, status, minutes=30)
    launcher = FakeLauncher(lambda *_: pytest.fail("a lost run must never be replayed"))
    launcher.terminate_problem = problem
    assert _recover(api, launcher) == 1
    finished = _load(api, execution_id)
    assert finished.status == expected and finished.completed_at is not None and finished.passed_cases == 0
    assert launcher.terminated == [f"tql-exec-{execution_id.hex}"] and not workspace.exists()
    assert (problem is not None) == any("Cleanup incident" in log["message"] for log in finished.logs)
    if expected == "FAILED":
        assert finished.error_info["code"] == "RUNNER_ERROR"
    assert _recover(api, launcher) == 0  # final states never change


def test_redelivery_never_replays_a_started_run(exec_api):
    api = exec_api
    _eligible_run(api)
    launcher = FakeLauncher(lambda *_: pytest.fail("must not start twice"))
    live_id, live_workspace = _lost_run(api, "RUNNING", minutes=0)
    assert _work(api, str(live_id), launcher).status == "RUNNING"  # another worker still owns it
    assert live_workspace.exists() and launcher.terminated == [] and _recover(api, launcher) == 0
    lost_id, lost_workspace = _lost_run(api, "RUNNING", minutes=30)
    assert _work(api, str(lost_id), launcher).status == "FAILED"
    assert not lost_workspace.exists()


def test_result_does_not_overwrite_a_run_that_was_already_ended(exec_api):
    api = exec_api
    _eligible_run(api)
    body = api["client"].post(f"/api/v1/projects/{api['proj_a_id']}/executions", json={}).json()

    def ended_meanwhile(_req, _cancel):
        with Session(api["engine"]) as db:
            db.get(Execution, uuid.UUID(body["id"])).status = "FAILED"
            db.commit()
        return LaunchResult(1, f"{JUNIT_BEGIN}{JUNIT_OK}{JUNIT_END}", "", 5)

    finished = _work(api, body["id"], FakeLauncher(ended_meanwhile))
    assert finished.status == "FAILED" and finished.passed_cases == 0


def test_recover_stale_task_is_scheduled_and_uses_the_disabled_launcher(exec_api, monkeypatch):
    api = exec_api
    _eligible_run(api)
    execution_id, _ = _lost_run(api, "RUNNING", minutes=30)
    monkeypatch.setattr(tasks, "SessionLocal", lambda: Session(api["engine"]))
    monkeypatch.setattr(tasks, "_worker_settings", lambda: api["settings"])
    assert tasks.recover_stale_executions() == {"recovered": 1}
    assert _load(api, execution_id).status == "FAILED"
    assert celery_app.conf.beat_schedule["execution-recover-stale"]["task"] == "execution.recover_stale"


def test_trigger_locks_frozen_source_and_dataset_and_rejects_overrides(exec_api):
    api = exec_api
    _eligible_run(api)
    url = f"/api/v1/projects/{api['proj_a_id']}/executions"
    # Passing exact frozen IDs is allowed and binds the frozen snapshot revisions
    created = api["client"].post(
        url,
        json={"source_id": str(api["src_a_id"]), "dataset_id": str(api["ds_a_id"])},
    )
    assert created.status_code == 201
    body = created.json()
    assert body["source_id"] == str(api["src_a_id"]) and body["dataset_id"] == str(api["ds_a_id"])
    assert body["source_sha256"] and body["dataset_sha256"]

    # Nonexistent IDs still return 404
    missing = api["client"].post(url, json={"dataset_id": str(uuid.uuid4())})
    assert missing.status_code == 404 and missing.json()["detail"]["code"] == "NOT_FOUND"

    # Revision override attempts are rejected with 409 SNAPSHOT_IMMUTABLE
    bad_src_rev = api["client"].post(url, json={"source_revision": 99})
    assert bad_src_rev.status_code == 409
    assert bad_src_rev.json()["detail"]["code"] == "SNAPSHOT_IMMUTABLE"

    bad_ds_rev = api["client"].post(url, json={"dataset_revision": 99})
    assert bad_ds_rev.status_code == 409
    assert bad_ds_rev.json()["detail"]["code"] == "SNAPSHOT_IMMUTABLE"


def test_trigger_explicit_generation_run_id_binds_selected_older_run(exec_api):
    api = exec_api
    client, proj_id = api["client"], api["proj_a_id"]
    older_code = GOOD_TEST
    newer_code = (
        "from target import divide\n\n"
        "def test_divide_new():\n    assert divide(8, 2) == 4.0\n"
    )
    older_run = _eligible_run(api, content=older_code, request_id="req-old")
    newer_run = _eligible_run(api, content=newer_code, request_id="req-new")
    assert older_run.id != newer_run.id
    assert older_run.artifact_sha256 != newer_run.artifact_sha256

    created = client.post(
        f"/api/v1/projects/{proj_id}/executions",
        json={"suite_name": "Older run suite", "generation_run_id": str(older_run.id)},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["generation_run_id"] == str(older_run.id)
    assert body["artifact_sha256"] == older_run.artifact_sha256
    assert body["metrics"] is None


@pytest.mark.parametrize("bad_status", ["FAILED", "CANCELLED", "QUEUED"])
def test_trigger_rejects_non_completed_explicit_generation_run_id(exec_api, bad_status):
    api = exec_api
    run = _eligible_run(api, request_id=f"req-{bad_status.lower()}")
    with Session(api["engine"]) as db:
        db_run = db.get(GenerationRun, run.id)
        assert db_run is not None
        db_run.status = bad_status
        db.commit()

    resp = api["client"].post(
        f"/api/v1/projects/{api['proj_a_id']}/executions",
        json={"generation_run_id": str(run.id)},
    )
    assert resp.status_code == 422, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "INPUT_INVALID"
    assert "generation_run_id" in detail["fields"]


def test_default_trigger_preserves_frozen_snapshot_after_source_and_dataset_edits(exec_api):
    api = exec_api
    client, proj_id = api["client"], api["proj_a_id"]
    run = _eligible_run(api, request_id="req-frozen")

    updated_src_code = (
        "def divide(a: float, b: float) -> float:\n"
        "    if b == 0:\n"
        "        raise ValueError('zero')\n"
        "    return (a / b) + 100\n"
    ).encode("utf-8")
    with Session(api["engine"]) as db:
        new_src_ver = SourceService(db).add_version(
            api["owner_a"], proj_id, api["src_a_id"], updated_src_code
        )
        assert new_src_ver is not None and new_src_ver.revision == 2
        new_ds_ver = DatasetService(db).link_reference(
            api["owner_a"], proj_id, api["ds_a_id"], api["src_a_id"], new_src_ver.revision
        )
        assert new_ds_ver is not None and new_ds_ver.revision > api["ds_a_rev"]
        from app.modules.experiments.models import ExperimentSnapshot
        snap = db.get(ExperimentSnapshot, run.snapshot_id)
        assert snap is not None
        frozen_source_sha = snap.source_sha256
        frozen_source_rev = snap.source_revision
        frozen_ds_sha = snap.dataset_sha256
        frozen_ds_rev = snap.dataset_revision
        frozen_code = snap.frozen_code

    created = client.post(
        f"/api/v1/projects/{proj_id}/executions",
        json={"suite_name": "Frozen default", "generation_run_id": str(run.id)},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["source_sha256"] == frozen_source_sha
    assert body["source_name"] == f"Source r{frozen_source_rev}"
    assert body["dataset_sha256"] == frozen_ds_sha
    assert body["dataset_name"] == f"Dataset r{frozen_ds_rev}"
    [oracle_row] = body["oracle"]["rows"]
    assert oracle_row["provenance"]["dataset_sha256"] == frozen_ds_sha
    assert oracle_row["provenance"]["reference_source_sha256"] == frozen_source_sha

    staged_targets: list[str] = []

    def capture_target(req: LaunchRequest, _cancel):
        staged_targets.append((Path(req.workspace_host_path) / "target.py").read_text(encoding="utf-8"))
        return LaunchResult(1, f"{JUNIT_BEGIN}{JUNIT_OK}{JUNIT_END}", "", 10)

    finished = _work(api, body["id"], FakeLauncher(capture_target))
    assert finished.status == "COMPLETED"
    assert staged_targets == [frozen_code]


def test_source_and_dataset_override_rejected_and_csv_only_supported(exec_api):
    import hashlib

    from app.modules.experiments.models import Experiment, ExperimentSnapshot, ExperimentSnapshotRun
    from app.modules.generation.models import GenerationJob

    api = exec_api
    client, proj_id = api["client"], api["proj_a_id"]
    run = _eligible_run(api, request_id="req-override")

    override_code = (
        "def divide(a: float, b: float) -> float:\n"
        "    if b == 0:\n"
        "        raise ValueError('zero')\n"
        "    return (a / b) * 2.0\n"
    )
    with Session(api["engine"]) as db:
        second_src = SourceService(db).create(api["owner_a"], proj_id, override_code.encode("utf-8"))
        assert second_src is not None
        second_src_id = second_src.source_id

        second_ds = DatasetService(db).create(
            api["owner_a"],
            proj_id,
            [{"row_number": 2, "task_id": "d2", "function_name": "divide", "input_data": "[4, 2]", "expected_output": "2.0"}],
        )
        assert second_ds is not None
        second_ds_id = second_ds.dataset_id

    url = f"/api/v1/projects/{proj_id}/executions"
    rejected_src = client.post(
        url,
        json={"generation_run_id": str(run.id), "source_id": str(second_src_id)},
    )
    assert rejected_src.status_code == 409
    assert rejected_src.json()["detail"]["code"] == "SNAPSHOT_IMMUTABLE"

    rejected_ds = client.post(
        url,
        json={"generation_run_id": str(run.id), "dataset_id": str(second_ds_id)},
    )
    assert rejected_ds.status_code == 409
    assert rejected_ds.json()["detail"]["code"] == "SNAPSHOT_IMMUTABLE"

    # CSV_ONLY snapshot (source_id=None) resolves target Python code from frozen CSV rows and blocks overrides
    csv_code = "def divide(a: float, b: float) -> float:\n    return a / b\n"
    csv_sha = hashlib.sha256(csv_code.encode("utf-8")).hexdigest()
    now = utcnow()
    csv_run_id = uuid.uuid4()
    with Session(api["engine"]) as db:
        exp = Experiment(
            id=uuid.uuid4(),
            project_id=proj_id,
            name="CSV Only Exec Exp",
            description=None,
            draft_config={"strategies": ["L1"]},
            latest_snapshot_number=1,
            created_at=now,
            updated_at=now,
        )
        snap = ExperimentSnapshot(
            id=uuid.uuid4(),
            experiment_id=exp.id,
            project_id=proj_id,
            snapshot_number=1,
            source_id=None,
            source_revision=None,
            source_sha256=None,
            frozen_code=None,
            frozen_functions=[{"name": "divide", "line": 1, "target_source_sha256": csv_sha}],
            dataset_id=api["ds_a_id"],
            dataset_revision=api["ds_a_rev"],
            dataset_sha256="c" * 64,
            frozen_rows=[
                {
                    "row_number": 2,
                    "task_id": "csv-null-1",
                    "function_name": "divide",
                    "python_source": csv_code,
                    "target_source_sha256": csv_sha,
                    "input_data": "[6, 2]",
                    "expected_output": None,
                    "expected_output_provenance": "csv",
                }
            ],
            frozen_selected_rows=[2],
            frozen_models=[{"provider": "groq", "model": "llama"}],
            frozen_parameters={},
            frozen_prompts={"L1": {"version": 1}},
            repeats=1,
            run_count=1,
            snapshot_sha256="e" * 64,
            created_at=now,
        )
        srun = ExperimentSnapshotRun(
            id=uuid.uuid4(),
            snapshot_id=snap.id,
            ordinal=1,
            target_source_sha256=csv_sha,
            function_name="divide",
            function_line=1,
            provider="groq",
            model="llama",
            strategy="L1",
            prompt_version=1,
            prompt_sha256="p" * 64,
            rendered_prompt_sha256="r" * 64,
            repeat_index=1,
            run_hash="h" * 64,
        )
        job = GenerationJob(
            id=uuid.uuid4(),
            project_id=proj_id,
            snapshot_id=snap.id,
            request_id="req-csv-only-exec",
            status="COMPLETED",
            created_at=now,
            updated_at=now,
        )
        grun = GenerationRun(
            id=csv_run_id,
            job_id=job.id,
            project_id=proj_id,
            snapshot_id=snap.id,
            snapshot_run_id=srun.id,
            ordinal=1,
            function_name="divide",
            provider="groq",
            model="llama",
            strategy="L1",
            repeat_index=1,
            status="COMPLETED",
            generated_code=GOOD_TEST,
            parsed_code=GOOD_TEST,
            artifact_sha256=hashlib.sha256(GOOD_TEST.encode("utf-8")).hexdigest(),
            validation={"eligible": True, "collected_tests": ["test_divide", "test_zero"]},
            created_at=now,
            updated_at=now,
        )
        for row in (exp, snap, srun, job, grun):
            db.add(row)
            db.flush()
        db.commit()

    # Overriding CSV_ONLY source_id=None with an owned source_id is rejected
    csv_override = client.post(
        url,
        json={"generation_run_id": str(csv_run_id), "source_id": str(api["src_a_id"])},
    )
    assert csv_override.status_code == 409
    assert csv_override.json()["detail"]["code"] == "SNAPSHOT_IMMUTABLE"

    # Triggering CSV_ONLY run without override succeeds, preserves JSON null oracle, and stages frozen CSV code
    csv_created = client.post(url, json={"generation_run_id": str(csv_run_id)})
    assert csv_created.status_code == 201, csv_created.text
    csv_body = csv_created.json()
    assert csv_body["source_id"] is None
    assert csv_body["source_sha256"] == csv_sha
    [csv_oracle_row] = csv_body["oracle"]["rows"]
    assert csv_oracle_row["expected_output"] == "null"
    assert csv_oracle_row["usable"] is False and csv_oracle_row["is_ground_truth"] is False

    staged_targets: list[str] = []

    def capture_target(req: LaunchRequest, _cancel):
        staged_targets.append((Path(req.workspace_host_path) / "target.py").read_text(encoding="utf-8"))
        return LaunchResult(1, f"{JUNIT_BEGIN}{JUNIT_OK}{JUNIT_END}", "", 12)

    finished = _work(api, csv_body["id"], FakeLauncher(capture_target))
    assert finished.status == "COMPLETED"
    assert staged_targets == [csv_code]
    assert finished.measurement_evidence is not None and finished.measurement_evidence["verified"] is True

    # Disabled launcher blocks CSV_ONLY run with duration_ms=None and no staged files
    csv_blocked_req = client.post(url, json={"generation_run_id": str(csv_run_id)})
    assert csv_blocked_req.status_code == 201
    blocked = _work(api, csv_blocked_req.json()["id"])
    assert blocked.status == "BLOCKED"
    assert blocked.duration_ms is None
    assert blocked.error_info["code"] == "SANDBOX_DISABLED"
    assert not any(Path(api["settings"].sandbox_workdir).iterdir())


def test_partial_staging_cleans_only_the_directory_it_created(exec_api, monkeypatch):
    api = exec_api
    _eligible_run(api)
    url = f"/api/v1/projects/{api['proj_a_id']}/executions"
    body = api["client"].post(url, json={}).json()
    root = Path(api["settings"].sandbox_workdir)
    original = Path.write_text

    def fail_second_write(path, *args, **kwargs):
        if path.name == "target.py" and path.parent.parent == root:
            assert (path.parent / "test_generated.py").is_file()
            raise OSError("partial staging")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", fail_second_write)
    launcher = FakeLauncher(lambda *_: pytest.fail("partial workspace was launched"))
    result = _work(api, body["id"], launcher)
    assert result.status == "FAILED" and result.error_info["code"] == "WORKSPACE_ERROR"
    assert not list(root.iterdir())
    second = api["client"].post(url, json={}).json()
    existing = root / uuid.UUID(second["id"]).hex
    existing.mkdir()
    (existing / "keep").touch()
    assert _work(api, second["id"], launcher).status == "FAILED"
    assert (existing / "keep").exists()


def _runner_evidence(body, xml):
    return {
        "verified": True, "execution_id": body["id"],
        "source_sha256": body["source_sha256"], "artifact_sha256": body["artifact_sha256"],
        "junit_sha256": hashlib.sha256(xml.encode()).hexdigest(),
        "runner_duration_ms": 125,
        "collection": {"collected_count": 2, "collection_passed": True},
        "runtime": {"passed": 2, "failed": 0, "error": 0, "skipped": 0, "timeout": 0},
        "coverage": {"verified": True, "trace": {
            "covered_lines": 1, "total_lines": 2, "covered_branches": 0, "total_branches": 2,
        }},
        "mutation": {"verified": True, "baseline_passed": True,
                     "mutants": [{"operator": "AOR", "line": 1, "status": "KILLED"}]},
    }


def test_worker_preserves_full_evidence_and_requires_verified_mutation(exec_api):
    api = exec_api
    _eligible_run(api)
    url = f"/api/v1/projects/{api['proj_a_id']}/executions"
    xml = JUNIT_OK.replace('<failure message="assert 1 == 0"/>', "")
    for verified in (True, False):
        body = api["client"].post(url, json={}).json()
        evidence = _runner_evidence(body, xml)
        evidence["mutation"]["verified"] = verified
        result = LaunchResult(0, f"{JUNIT_BEGIN}{xml}{JUNIT_END}", "", 600, verified_evidence=evidence)
        finished = _work(api, body["id"], FakeLauncher(lambda *_: result))
        assert finished.status == "COMPLETED" and finished.duration_ms == 125
        for field in ("coverage", "mutation", "runner_duration_ms", "junit_sha256"):
            assert finished.measurement_evidence[field] == evidence[field]
        metrics = api["client"].get(f"{url}/{body['id']}").json()["metrics"]
        assert metrics["line_coverage"] == 50.0 and metrics["branch_coverage"] == 0.0
        assert metrics["mutation_score"] == (100.0 if verified else "N/A")
        assert metrics["execution_duration"] == 0.125


def test_worker_rejects_contradictory_signed_or_legacy_reports(exec_api):
    api = exec_api
    _eligible_run(api)
    url = f"/api/v1/projects/{api['proj_a_id']}/executions"
    xml = JUNIT_OK.replace('<failure message="assert 1 == 0"/>', "")
    for change in (
        {"source_sha256": "a" * 64}, {"artifact_sha256": "a" * 64}, {"verified": False},
        {"collection": {"collection_passed": True, "collected_count": 1}},
        {"runtime": {"passed": 1}}, {"junit_sha256": "b" * 64}, {"runner_duration_ms": -1},
        "no_tests", "invalid_time",
    ):
        body = api["client"].post(url, json={}).json()
        evidence = _runner_evidence(body, xml) | change if isinstance(change, dict) else None
        report = xml.replace('time="0.01"', 'time="-1"') if change == "invalid_time" else xml
        result = LaunchResult(5 if change == "no_tests" else 0, f"{JUNIT_BEGIN}{report}{JUNIT_END}",
                              "", 1, verified_evidence=evidence)
        finished = _work(api, body["id"], FakeLauncher(lambda *_: result))
        assert finished.status == "FAILED" and finished.error_info["code"] == "RUNNER_ERROR"
        assert finished.measurement_evidence is None and not finished.cases


@pytest.mark.parametrize("missing", ["source_sha256", "artifact_sha256"])
def test_evaluation_cannot_substitute_execution_columns_for_missing_evidence_hash(missing):
    digests = {"source_sha256": "a" * 64, "artifact_sha256": "b" * 64}
    execution = Execution(status="COMPLETED", **digests)
    with Session() as db:
        evaluator = EvaluationService(db)
        for missing_expected in (False, True):
            evidence = {"verified": True, **digests, "runtime": {"passed": 1}}
            expected = dict(digests)
            if missing_expected:
                expected[missing] = None
            else:
                del evidence[missing]
            execution.measurement_evidence = evidence
            result = evaluator._unpack_execution_evidence(
                execution, expected_source_sha256=expected["source_sha256"],
                expected_artifact_sha256=expected["artifact_sha256"],
            )
            assert missing in result["hash_mismatch_reason"] and result["runtime"] is None


def test_signed_runner_timeout_preserves_evidence_and_has_no_invented_cases(exec_api):
    api = exec_api
    _eligible_run(api)
    body = api["client"].post(f"/api/v1/projects/{api['proj_a_id']}/executions", json={}).json()
    xml = "<testsuite/>"
    evidence = {
        "verified": True, "execution_id": body["id"],
        "source_sha256": body["source_sha256"], "artifact_sha256": body["artifact_sha256"],
        "junit_sha256": hashlib.sha256(xml.encode()).hexdigest(),
        "runner": {"duration_ms": 45000, "exit_code": 124, "status": "TIMEOUT"},
        "collection": {"collected_count": 0, "collection_passed": False, "status": "TIMEOUT"},
        "runtime": {"timeout": 1, "status": "TIMEOUT"},
        "coverage": {"runner_status": "TIMEOUT", "verified": True},
    }
    result = LaunchResult(124, f"{JUNIT_BEGIN}{xml}{JUNIT_END}", "", 46000, verified_evidence=evidence)
    finished = _work(api, body["id"], FakeLauncher(lambda *_: result))
    assert finished.status == "TIMEOUT" and finished.error_info["code"] == "RUNNER_TIMEOUT"
    assert finished.duration_ms == 45000 and finished.measurement_evidence == evidence
    assert finished.total_cases == 0 and not finished.cases
