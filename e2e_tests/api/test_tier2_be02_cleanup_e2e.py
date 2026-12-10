"""Tier 2 boundary, negative, and fault-injection API & Compose E2E tests for BE-02."""

from __future__ import annotations

import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from helpers.client import E2EClient

SIMPLE_ADD_CODE = "def add(a: int, b: int) -> int:\n    return a + b\n"


@pytest.fixture(scope="module")
def secondary_client(api_url: str, mailpit_url: str) -> E2EClient:
    shared_primary = os.environ.get("E2E_SHARED_USER_FILE")
    secondary_file = (
        str(Path(shared_primary).with_name("e2e_secondary_user.json"))
        if shared_primary
        else None
    )
    auth = E2EClient.get_or_create_shared_user(
        api_url, mailpit_url, shared_user_file=secondary_file
    )
    sec = E2EClient(
        api_url=api_url,
        mailpit_url=mailpit_url,
        access_token=auth["access_token"],
        refresh_token=auth["refresh_token"],
    )
    try:
        yield sec
    finally:
        sec.close()


def _seed_generated_run(client: E2EClient, project_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    client.configure_groq(project_id)
    source = client.create_source(project_id, SIMPLE_ADD_CODE)
    dataset = client.create_dataset(
        project_id,
        rows=[
            {
                "row_number": 2,
                "task_id": f"BE02T2-{uuid.uuid4().hex[:6]}",
                "function_name": "add",
                "input_data": '{"a": 2, "b": 3}',
                "expected_output": "5",
            }
        ],
        select_rows=[2],
        reference_source_id=source["source_id"],
        reference_revision=source["revision"],
    )
    client.approve_prompts(project_id, strategies=("L1",))
    _, snapshot = client.create_experiment_and_freeze(
        project_id,
        name=f"BE02-T2 Exp {uuid.uuid4().hex[:6]}",
        source_id=source["source_id"],
        source_revision=source["revision"],
        function_names=["add"],
        dataset_id=dataset["dataset_id"],
        dataset_revision=dataset["revision"],
        selected_rows=[2],
        strategies=("L1",),
    )
    job, runs = client.start_generation_and_wait(project_id, snapshot["id"])
    assert job["status"] == "COMPLETED"
    assert len(runs) == 1
    assert runs[0]["status"] == "COMPLETED"
    return job, runs[0]


def _create_worker_file(run_compose, relpath: str, content: str = "# orphan\n") -> str:
    full_path = f"/app/artifacts/{relpath.lstrip('/')}"
    parent_dir = full_path.rsplit("/", 1)[0]
    run_compose("exec", "-T", "worker", "mkdir", "-p", parent_dir)
    run_compose(
        "exec",
        "-T",
        "worker",
        "sh",
        "-c",
        'printf %s "$1" > "$2"',
        "sh",
        content,
        full_path,
    )
    return full_path


_RELPATH_RE = re.compile(r"^[A-Za-z0-9_./-]+$")
_PG_IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def _validate_uuid(value: str) -> str:
    return str(uuid.UUID(str(value)))


def _validate_relpath(value: str) -> str:
    if not _RELPATH_RE.fullmatch(value) or ".." in value:
        raise ValueError(f"Unsafe relpath for psql bind: {value!r}")
    return value


def _psql_scalar(
    run_compose,
    sql: str,
    *,
    vars_map: dict[str, str] | None = None,
) -> str:
    psql_args = [
        "psql",
        "-U",
        "tql_e2e",
        "-d",
        "test_quality_lab_e2e",
        "-v",
        "ON_ERROR_STOP=1",
    ]
    if vars_map:
        for key, val in vars_map.items():
            if not _PG_IDENT_RE.fullmatch(key):
                raise ValueError(f"Invalid psql variable name: {key!r}")
            if key in {"project_id", "run_id"}:
                safe_val = _validate_uuid(val)
            elif key == "relpath":
                safe_val = _validate_relpath(val)
            else:
                raise ValueError(f"Unsupported psql variable key: {key!r}")
            psql_args.extend(["-v", f"{key}={safe_val}"])
    psql_args.append("-tA")

    res = run_compose(
        "exec",
        "-T",
        "postgres",
        "sh",
        "-c",
        'sql="$1"; shift; printf %s "$sql" | exec "$@"',
        "sh",
        sql,
        *psql_args,
    )
    return res.stdout.strip()


def _wait_redis_ready(run_compose, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        res = run_compose("exec", "-T", "redis", "redis-cli", "ping", check=False)
        if res.returncode == 0 and "PONG" in res.stdout:
            return
        time.sleep(0.4)
    raise TimeoutError("Redis did not become ready after restart")


def _wait_worker_ready(run_compose, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        res = run_compose(
            "exec",
            "-T",
            "worker",
            "celery",
            "-A",
            "app.infrastructure.queue.celery_app:celery_app",
            "inspect",
            "ping",
            "--timeout=2",
            check=False,
        )
        if res.returncode == 0 and "pong" in res.stdout.lower():
            return
        time.sleep(0.5)
    raise TimeoutError("Celery worker did not respond to ping after recovery")


def _wait_worker_file_absent(run_compose, full_path: str, timeout: float = 25.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        res = run_compose("exec", "-T", "worker", "test", "!", "-f", full_path, check=False)
        if res.returncode == 0:
            return True
        time.sleep(0.5)
    return False


@pytest.mark.tier2
@pytest.mark.be02
def test_delete_run_already_deleted_physical_file_is_idempotent(
    client: E2EClient, project: dict, run_compose
) -> None:
    """Deleting a run whose physical file was already removed completes idempotently; repeat DELETE returns 404."""
    project_id = project["id"]
    job, run = _seed_generated_run(client, project_id)
    artifact_full = f"/app/artifacts/{project_id}/{job['id']}/{run['id']}.py"

    # Remove physical file before DELETE to simulate pre-deleted artifact
    run_compose("exec", "-T", "worker", "rm", "-f", artifact_full)
    broken = client.get_integrity(project_id)
    assert broken["ok"] is False
    assert any(v["kind"] == "artifact_missing" for v in broken["violations"])

    summary = client.delete_run(project_id, run["id"])
    assert summary["total_runs"] == 0

    deadline = time.monotonic() + 20.0
    outbox_status = ""
    while time.monotonic() < deadline:
        outbox_status = _psql_scalar(
            run_compose,
            "SELECT status FROM artifact_cleanup_outbox "
            "WHERE project_id = :'project_id'::uuid AND run_id = :'run_id'::uuid LIMIT 1;",
            vars_map={"project_id": project_id, "run_id": run["id"]},
        )
        if outbox_status == "COMPLETED":
            break
        time.sleep(0.4)
    assert outbox_status == "COMPLETED"

    fixed = client.get_integrity(project_id)
    assert fixed["ok"] is True

    second = client.request(
        "DELETE",
        f"/api/v1/projects/{project_id}/reports/runs/{run['id']}",
        expected_status=404,
    )
    assert second.json()["detail"]["code"] == "NOT_FOUND"


@pytest.mark.tier2
@pytest.mark.be02
def test_failed_delete_and_missing_run_leave_physical_artifacts_intact(
    client: E2EClient, secondary_client: E2EClient, project: dict, run_compose
) -> None:
    """Missing-run DELETE and unauthorized DELETE return 404 without touching real run DB or physical files."""
    project_id = project["id"]
    job, run = _seed_generated_run(client, project_id)
    artifact_full = f"/app/artifacts/{project_id}/{job['id']}/{run['id']}.py"

    missing_resp = client.request(
        "DELETE",
        f"/api/v1/projects/{project_id}/reports/runs/{uuid.uuid4()}",
        expected_status=404,
    )
    assert missing_resp.json()["detail"]["code"] == "NOT_FOUND"

    foreign_resp = secondary_client.request(
        "DELETE",
        f"/api/v1/projects/{project_id}/reports/runs/{run['id']}",
        expected_status=404,
    )
    assert foreign_resp.json()["detail"]["code"] == "NOT_FOUND"

    results = client.get_report_results(project_id)
    assert any(item["id"] == run["id"] for item in results["runs"])
    assert run_compose("exec", "-T", "worker", "test", "-f", artifact_full, check=False).returncode == 0
    assert client.get_integrity(project_id)["ok"] is True


@pytest.mark.tier2
@pytest.mark.be02
def test_db_commit_failure_on_delete_rolls_back_and_preserves_artifact(
    client: E2EClient, project: dict, run_compose
) -> None:
    """Injected DB commit failure on DELETE rolls back outbox/run rows and preserves physical artifact."""
    project_id = _validate_uuid(project["id"])
    job, run = _seed_generated_run(client, project_id)
    artifact_full = f"/app/artifacts/{project_id}/{job['id']}/{run['id']}.py"
    assert (
        run_compose("exec", "-T", "worker", "test", "-f", artifact_full, check=False).returncode
        == 0
    )

    suffix = uuid.uuid4().hex[:8]
    fn_name = f"e2e_fail_outbox_fn_{suffix}"
    trg_name = f"e2e_fail_outbox_trg_{suffix}"
    assert _PG_IDENT_RE.fullmatch(fn_name)
    assert _PG_IDENT_RE.fullmatch(trg_name)

    install_sql = (
        f"CREATE OR REPLACE FUNCTION {fn_name}() RETURNS trigger AS $$\n"
        "BEGIN\n"
        f"    IF NEW.project_id = '{project_id}'::uuid THEN\n"
        "        RAISE EXCEPTION 'simulated db commit failure';\n"
        "    END IF;\n"
        "    RETURN NEW;\n"
        "END;\n"
        "$$ LANGUAGE plpgsql;\n"
        f"CREATE TRIGGER {trg_name} "
        "BEFORE INSERT ON artifact_cleanup_outbox "
        f"FOR EACH ROW EXECUTE FUNCTION {fn_name}();"
    )
    cleanup_sql = (
        f"DROP TRIGGER IF EXISTS {trg_name} ON artifact_cleanup_outbox;\n"
        f"DROP FUNCTION IF EXISTS {fn_name}();"
    )

    try:
        _psql_scalar(run_compose, install_sql)

        failed_resp = client.request(
            "DELETE",
            f"/api/v1/projects/{project_id}/reports/runs/{run['id']}",
            expected_status=500,
        )
        assert failed_resp.status_code == 500

        outbox_count = _psql_scalar(
            run_compose,
            "SELECT COUNT(*) FROM artifact_cleanup_outbox WHERE project_id = :'project_id'::uuid;",
            vars_map={"project_id": project_id},
        )
        assert int(outbox_count) == 0

        results = client.get_report_results(project_id)
        assert any(item["id"] == run["id"] for item in results["runs"])
        assert client.get_integrity(project_id)["ok"] is True
        assert (
            run_compose("exec", "-T", "worker", "test", "-f", artifact_full, check=False).returncode
            == 0
        )
    finally:
        _psql_scalar(run_compose, cleanup_sql)

    clean_summary = client.delete_run(project_id, run["id"])
    assert clean_summary["total_runs"] == 0
    assert _wait_worker_file_absent(run_compose, artifact_full), (
        "Clean DELETE after trigger removal did not delete physical artifact"
    )


@pytest.mark.tier2
@pytest.mark.be02
def test_broker_interruption_persists_outbox_and_sweep_recovers(
    client: E2EClient, project: dict, run_compose
) -> None:
    """When Redis broker is down, DELETE + cleanup-orphans commit PENDING outbox rows and sweep recovers."""
    project_id = project["id"]
    job, run = _seed_generated_run(client, project_id)
    run_rel = f"{project_id}/{job['id']}/{run['id']}.py"
    run_full = f"/app/artifacts/{run_rel}"
    orphan_rel = f"{project_id}/broker_down_{uuid.uuid4().hex[:8]}.py"
    orphan_full = _create_worker_file(run_compose, orphan_rel)

    try:
        run_compose("stop", "redis")

        del_summary = client.delete_run(project_id, run["id"])
        assert del_summary["total_runs"] == 0

        cln_resp = client.cleanup_orphans(project_id, dry_run=False)
        assert cln_resp["queued_count"] == 1
        assert set(cln_resp["orphan_files"]) == {run_rel, orphan_rel}

        # Physical files must still exist while broker is down and outbox rows must be PENDING
        assert run_compose("exec", "-T", "worker", "test", "-f", run_full, check=False).returncode == 0
        assert (
            run_compose("exec", "-T", "worker", "test", "-f", orphan_full, check=False).returncode
            == 0
        )
        pending_count = _psql_scalar(
            run_compose,
            "SELECT COUNT(*) FROM artifact_cleanup_outbox "
            "WHERE project_id = :'project_id'::uuid AND status = 'PENDING';",
            vars_map={"project_id": project_id},
        )
        assert int(pending_count) == 2

        # Restore Redis and trigger Beat sweep task
        run_compose("start", "redis")
        _wait_redis_ready(run_compose)
        _wait_worker_ready(run_compose)
        run_compose(
            "exec",
            "-T",
            "worker",
            "celery",
            "-A",
            "app.infrastructure.queue.celery_app:celery_app",
            "call",
            "artifact.sweep_cleanup",
        )

        assert _wait_worker_file_absent(run_compose, run_full), "Sweep did not delete run file"
        assert _wait_worker_file_absent(run_compose, orphan_full), "Sweep did not delete orphan"

        completed_count = _psql_scalar(
            run_compose,
            "SELECT COUNT(*) FROM artifact_cleanup_outbox "
            "WHERE project_id = :'project_id'::uuid AND status = 'COMPLETED';",
            vars_map={"project_id": project_id},
        )
        assert int(completed_count) == 2
    finally:
        run_compose("start", "redis", check=False)
        _wait_redis_ready(run_compose)
        _wait_worker_ready(run_compose)
        run_compose("exec", "-T", "worker", "rm", "-f", run_full, orphan_full, check=False)


@pytest.mark.tier2
@pytest.mark.be02
def test_worker_retries_transient_permission_error_then_succeeds(
    client: E2EClient, project: dict, run_compose
) -> None:
    """Non-root worker records OSError retry state on chmod 0555 dir, then completes after chmod 0755."""
    project_id = project["id"]
    dir_name = f"locked_dir_{uuid.uuid4().hex[:8]}"
    locked_dir = f"/app/artifacts/{project_id}/{dir_name}"
    orphan_rel = f"{project_id}/{dir_name}/retry_orphan.py"
    orphan_full = _create_worker_file(run_compose, orphan_rel)

    try:
        run_compose("exec", "-T", "worker", "chmod", "0555", locked_dir)

        cln_resp = client.cleanup_orphans(project_id, dry_run=False)
        assert cln_resp["queued_count"] == 1
        assert cln_resp["orphan_files"] == [orphan_rel]

        # Poll DB outbox until worker records at least 1 retryable failure
        deadline = time.monotonic() + 20.0
        row_info = ""
        while time.monotonic() < deadline:
            row_info = _psql_scalar(
                run_compose,
                "SELECT status || '|' || attempts || '|' || COALESCE(last_error, '') "
                "FROM artifact_cleanup_outbox "
                "WHERE project_id = :'project_id'::uuid AND relpath = :'relpath' LIMIT 1;",
                vars_map={"project_id": project_id, "relpath": orphan_rel},
            )
            if row_info:
                status, attempts_str, last_err = row_info.split("|", 2)
                if status == "PENDING" and int(attempts_str) >= 1 and last_err:
                    break
            time.sleep(0.4)

        assert row_info, "Expected outbox row for retry_orphan.py"
        status, attempts_str, last_err = row_info.split("|", 2)
        assert status == "PENDING"
        assert int(attempts_str) >= 1
        assert last_err
        assert (
            run_compose("exec", "-T", "worker", "test", "-f", orphan_full, check=False).returncode
            == 0
        )

        # Restore writable dir permissions and run immediate sweep
        run_compose("exec", "-T", "worker", "chmod", "0755", locked_dir)
        _psql_scalar(
            run_compose,
            "UPDATE artifact_cleanup_outbox SET next_attempt_at = NOW() - INTERVAL '1 second' "
            "WHERE project_id = :'project_id'::uuid AND relpath = :'relpath';",
            vars_map={"project_id": project_id, "relpath": orphan_rel},
        )
        run_compose(
            "exec",
            "-T",
            "worker",
            "celery",
            "-A",
            "app.infrastructure.queue.celery_app:celery_app",
            "call",
            "artifact.sweep_cleanup",
        )

        assert _wait_worker_file_absent(run_compose, orphan_full), (
            "Worker did not delete retry_orphan.py after permissions were restored"
        )
        final_status = _psql_scalar(
            run_compose,
            "SELECT status FROM artifact_cleanup_outbox "
            "WHERE project_id = :'project_id'::uuid AND relpath = :'relpath' LIMIT 1;",
            vars_map={"project_id": project_id, "relpath": orphan_rel},
        )
        assert final_status == "COMPLETED"
    finally:
        run_compose("exec", "-T", "worker", "chmod", "0755", locked_dir, check=False)
        run_compose("exec", "-T", "worker", "rm", "-rf", locked_dir, check=False)


@pytest.mark.tier2
@pytest.mark.be02
def test_cleanup_orphans_rejects_symlink_escape_fail_closed(
    client: E2EClient, project: dict, run_compose
) -> None:
    """Symlink inside project artifact directory causes fail-closed 403 ACCESS_DENIED and 0 outbox rows."""
    project_id = project["id"]
    proj_dir = f"/app/artifacts/{project_id}"
    symlink_path = f"{proj_dir}/evil_link_{uuid.uuid4().hex[:6]}.py"
    run_compose("exec", "-T", "worker", "mkdir", "-p", proj_dir)
    run_compose("exec", "-T", "worker", "ln", "-s", "/etc/hostname", symlink_path)

    try:
        for dry_run in ("true", "false"):
            resp = client.request(
                "POST",
                f"/api/v1/projects/{project_id}/audit/cleanup-orphans",
                params={"dry_run": dry_run},
                expected_status=403,
            )
            assert resp.json()["detail"]["code"] == "ACCESS_DENIED"

        outbox_rows = _psql_scalar(
            run_compose,
            "SELECT COUNT(*) FROM artifact_cleanup_outbox WHERE project_id = :'project_id'::uuid;",
            vars_map={"project_id": project_id},
        )
        assert int(outbox_rows) == 0
    finally:
        run_compose("exec", "-T", "worker", "rm", "-f", symlink_path, check=False)


@pytest.mark.tier2
@pytest.mark.be02
def test_repeated_and_concurrent_cleanup_orphans_deduplicates_idempotently(
    client: E2EClient, project: dict, run_compose, api_url: str, mailpit_url: str
) -> None:
    """Concurrent cleanup-orphans calls deduplicate into 1 active outbox row and repeat sweeps are no-ops."""
    project_id = project["id"]
    orphan_rel = f"{project_id}/concurrent_orphan_{uuid.uuid4().hex[:8]}.py"
    orphan_full = _create_worker_file(run_compose, orphan_rel)

    # Pause worker so concurrent API calls race before the outbox row is consumed
    run_compose("stop", "worker")
    try:
        access_token = client.access_token
        refresh_token = client.refresh_token

        def _invoke_cleanup() -> dict[str, Any]:
            with E2EClient(
                api_url,
                mailpit_url,
                access_token=access_token,
                refresh_token=refresh_token,
            ) as thread_client:
                return thread_client.cleanup_orphans(project_id, dry_run=False)

        with ThreadPoolExecutor(max_workers=3) as pool:
            responses = list(pool.map(lambda _: _invoke_cleanup(), range(3)))

        assert all(r["orphan_files"] == [orphan_rel] for r in responses)
        assert sum(r["queued_count"] for r in responses) == 1

        active_rows = _psql_scalar(
            run_compose,
            "SELECT COUNT(*) FROM artifact_cleanup_outbox "
            "WHERE project_id = :'project_id'::uuid AND status IN ('PENDING', 'PROCESSING');",
            vars_map={"project_id": project_id},
        )
        assert int(active_rows) == 1

        run_compose("start", "worker")
        _wait_worker_ready(run_compose)
        run_compose(
            "exec",
            "-T",
            "worker",
            "celery",
            "-A",
            "app.infrastructure.queue.celery_app:celery_app",
            "call",
            "artifact.sweep_cleanup",
        )
        assert _wait_worker_file_absent(run_compose, orphan_full)

        repeat = client.cleanup_orphans(project_id, dry_run=False)
        assert repeat["scanned_files"] == 0
        assert repeat["queued_count"] == 0
        assert repeat["deleted_count"] == 0
        assert repeat["orphan_files"] == []
    finally:
        run_compose("start", "worker", check=False)
        _wait_worker_ready(run_compose)
        run_compose("exec", "-T", "worker", "rm", "-f", orphan_full, check=False)
