"""Tier 1 category-partition happy-path API & Compose E2E tests for BE-02 (artifact cleanup)."""

from __future__ import annotations

import os
import time
import uuid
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
                "task_id": f"BE02-{uuid.uuid4().hex[:6]}",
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
        name=f"BE02 Exp {uuid.uuid4().hex[:6]}",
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


def _wait_worker_file_absent(run_compose, full_path: str, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        res = run_compose("exec", "-T", "worker", "test", "!", "-f", full_path, check=False)
        if res.returncode == 0:
            return True
        time.sleep(0.5)
    return False


def _list_audit_events(client: E2EClient, action: str) -> list[dict[str, Any]]:
    return client.request(
        "GET",
        "/api/v1/audit-events",
        params={"action": action, "limit": 100},
        expected_status=200,
    ).json()


@pytest.mark.tier1
@pytest.mark.be02
def test_backend_artifacts_mount_remains_readonly_and_worker_rw(run_compose) -> None:
    """Backend service mounts /app/artifacts read-only (:ro) while worker mounts it read-write."""
    probe_name = f"rw_probe_{uuid.uuid4().hex[:8]}"
    worker_probe = f"/app/artifacts/{probe_name}"
    backend_probe = f"/app/artifacts/ro_probe_{uuid.uuid4().hex[:8]}"

    ro_res = run_compose("exec", "-T", "backend", "touch", backend_probe, check=False)
    assert ro_res.returncode != 0, "backend /app/artifacts mount must remain read-only (:ro)"

    try:
        rw_res = run_compose("exec", "-T", "worker", "touch", worker_probe, check=False)
        assert rw_res.returncode == 0, f"worker /app/artifacts must be writable: {rw_res.stderr}"
        exists = run_compose("exec", "-T", "worker", "test", "-f", worker_probe, check=False)
        assert exists.returncode == 0
    finally:
        run_compose("exec", "-T", "worker", "rm", "-f", worker_probe, check=False)


@pytest.mark.tier1
@pytest.mark.be02
def test_delete_run_commits_db_and_worker_deletes_physical_artifact(
    client: E2EClient, project: dict, run_compose
) -> None:
    """Deleting a run removes DB history, records audit event, and deletes physical file via worker."""
    project_id = project["id"]
    job, run = _seed_generated_run(client, project_id)
    artifact_full = f"/app/artifacts/{project_id}/{job['id']}/{run['id']}.py"

    exists_before = run_compose("exec", "-T", "worker", "test", "-f", artifact_full, check=False)
    assert exists_before.returncode == 0
    before_events = _list_audit_events(client, "report.result_deleted")

    summary = client.delete_run(project_id, run["id"])
    assert summary["total_runs"] == 0

    results = client.get_report_results(project_id)
    assert all(item["id"] != run["id"] for item in results["runs"])

    assert _wait_worker_file_absent(run_compose, artifact_full), (
        f"Expected worker to delete physical artifact {artifact_full}"
    )

    events = _list_audit_events(client, "report.result_deleted")
    assert len(events) == len(before_events) + 1


@pytest.mark.tier1
@pytest.mark.be02
def test_orphan_cleanup_dry_run_is_strictly_readonly(
    client: E2EClient, project: dict, run_compose
) -> None:
    """cleanup-orphans?dry_run=true reports orphan files without queueing deletion or audit events."""
    project_id = project["id"]
    orphan_rel = f"{project_id}/orphan_dry_{uuid.uuid4().hex[:8]}.py"
    orphan_full = _create_worker_file(run_compose, orphan_rel)

    try:
        before_events = _list_audit_events(client, "system.artifact_cleanup")
        resp = client.cleanup_orphans(project_id, dry_run=True)

        assert resp["project_id"] == project_id
        assert resp["dry_run"] is True
        assert resp["scanned_files"] >= 1
        assert resp["deleted_count"] == 0
        assert resp["queued_count"] == 0
        assert resp["orphan_files"] == [orphan_rel]

        still_exists = run_compose("exec", "-T", "worker", "test", "-f", orphan_full, check=False)
        assert still_exists.returncode == 0
        after_events = _list_audit_events(client, "system.artifact_cleanup")
        assert len(after_events) == len(before_events)
    finally:
        run_compose("exec", "-T", "worker", "rm", "-f", orphan_full, check=False)


@pytest.mark.tier1
@pytest.mark.be02
def test_orphan_cleanup_executes_async_worker_deletion_preserving_active_runs(
    client: E2EClient, project: dict, run_compose
) -> None:
    """cleanup-orphans?dry_run=false queues orphan files for worker deletion while keeping active runs."""
    project_id = project["id"]
    job, run = _seed_generated_run(client, project_id)
    active_full = f"/app/artifacts/{project_id}/{job['id']}/{run['id']}.py"

    orphan_rel = f"{project_id}/orphan_live_{uuid.uuid4().hex[:8]}.py"
    orphan_full = _create_worker_file(run_compose, orphan_rel)

    try:
        before_events = _list_audit_events(client, "system.artifact_cleanup")
        resp = client.cleanup_orphans(project_id, dry_run=False)

        assert resp["project_id"] == project_id
        assert resp["dry_run"] is False
        assert resp["deleted_count"] == 0
        assert resp["queued_count"] == 1
        assert resp["orphan_files"] == [orphan_rel]

        assert _wait_worker_file_absent(run_compose, orphan_full), (
            f"Worker did not remove orphan {orphan_full}"
        )
        active_exists = run_compose("exec", "-T", "worker", "test", "-f", active_full, check=False)
        assert active_exists.returncode == 0

        integrity = client.get_integrity(project_id)
        assert integrity["ok"] is True

        after_events = _list_audit_events(client, "system.artifact_cleanup")
        assert len(after_events) == len(before_events) + 1
    finally:
        run_compose("exec", "-T", "worker", "rm", "-f", orphan_full, check=False)


@pytest.mark.tier1
@pytest.mark.be02
def test_project_scoped_delete_and_cleanup_block_cross_user_with_404(
    client: E2EClient, secondary_client: E2EClient, project: dict, run_compose
) -> None:
    """Secondary user receives 404 on delete run, integrity check, and orphan cleanup for foreign project."""
    project_id = project["id"]
    job, run = _seed_generated_run(client, project_id)
    active_full = f"/app/artifacts/{project_id}/{job['id']}/{run['id']}.py"
    orphan_rel = f"{project_id}/orphan_foreign_{uuid.uuid4().hex[:8]}.py"
    orphan_full = _create_worker_file(run_compose, orphan_rel)

    try:
        r_del = secondary_client.request(
            "DELETE",
            f"/api/v1/projects/{project_id}/reports/runs/{run['id']}",
            expected_status=404,
        )
        assert r_del.json()["detail"]["code"] == "NOT_FOUND"

        r_int = secondary_client.request(
            "GET",
            f"/api/v1/projects/{project_id}/audit/integrity",
            expected_status=404,
        )
        assert r_int.json()["detail"]["code"] == "NOT_FOUND"

        r_cln = secondary_client.request(
            "POST",
            f"/api/v1/projects/{project_id}/audit/cleanup-orphans",
            params={"dry_run": "false"},
            expected_status=404,
        )
        assert r_cln.json()["detail"]["code"] == "NOT_FOUND"

        results = client.get_report_results(project_id)
        assert any(item["id"] == run["id"] for item in results["runs"])
        assert run_compose("exec", "-T", "worker", "test", "-f", active_full, check=False).returncode == 0
        assert run_compose("exec", "-T", "worker", "test", "-f", orphan_full, check=False).returncode == 0
    finally:
        run_compose("exec", "-T", "worker", "rm", "-f", orphan_full, check=False)
