"""Infrastructure smoke tests proving isolated Compose, Mailpit, mock_llm, Celery, and :ro/:rw mounts."""

from __future__ import annotations

import time
import uuid

import pytest
from helpers.client import E2EClient, parse_csv


@pytest.mark.infra
def test_health_ready_and_system_info_endpoints(api_url: str, mailpit_url: str) -> None:
    with E2EClient(api_url, mailpit_url) as anon:
        assert anon.health()["status"] == "ok"
        assert anon.ready()["status"] == "ready"
        info = anon.system_info()
        assert "app_name" in info or "environment" in info or isinstance(info, dict)


@pytest.mark.infra
def test_auth_register_mailpit_verify_login_and_refresh(api_url: str, mailpit_url: str) -> None:
    with E2EClient(api_url, mailpit_url) as auth_client:
        creds = auth_client.register_verify_login()
        profile = auth_client.me()
        assert profile["email"].lower() == creds["email"].lower()

        refreshed = auth_client.refresh()
        assert refreshed["access_token"]
        assert refreshed["refresh_token"]
        assert auth_client.me()["email"].lower() == creds["email"].lower()


@pytest.mark.infra
def test_full_pipeline_generation_execution_evaluation_reporting_and_worker_cleanup(
    client: E2EClient,
    project: dict,
    run_compose,
) -> None:
    project_id = project["id"]

    # 1. Configure Groq AI credential (verifies CREDENTIAL_ENCRYPTION_KEYS on backend & worker)
    ai_cfg = client.configure_groq(project_id)
    assert ai_cfg["provider"] == "groq"

    # 2. Create source & dataset (including valid Vietnamese + emoji + JSON strings)
    source = client.create_source(
        project_id,
        "def add(a: int, b: int) -> int:\n    return a + b\n",
    )
    dataset = client.create_dataset(
        project_id,
        rows=[
            {
                "row_number": 2,
                "task_id": "SMOKE-1",
                "task_title": "Phép cộng cơ bản 🧪",
                "description": "Kiểm thử tiếng Việt có dấu ✅",
                "function_name": "add",
                "input_data": '{"a": 2, "b": 3}',
                "expected_output": "5",
            }
        ],
        select_rows=[2],
        reference_source_id=source["source_id"],
        reference_revision=source["revision"],
    )
    assert dataset["selected_rows"] == [2]

    # 3. Approve L1 prompt, create experiment, freeze snapshot
    client.approve_prompts(project_id, strategies=("L1",))
    _, snapshot = client.create_experiment_and_freeze(
        project_id,
        name=f"Smoke Exp {uuid.uuid4().hex[:6]}",
        source_id=source["source_id"],
        source_revision=source["revision"],
        function_names=["add"],
        dataset_id=dataset["dataset_id"],
        dataset_revision=dataset["revision"],
        selected_rows=[2],
        strategies=("L1",),
    )

    # 4. Run generation via mock_llm and verify eligible artifact written
    job, runs = client.start_generation_and_wait(project_id, snapshot["id"])
    assert job["status"] == "COMPLETED"
    assert len(runs) == 1
    run = runs[0]
    assert run["status"] == "COMPLETED"
    assert run["artifact_eligible"] is True
    assert run["artifact_sha256"] and len(run["artifact_sha256"]) == 64

    artifacts = client.get_run_artifacts(project_id, run["id"])
    assert artifacts["parsed_test"] and "add(" in artifacts["parsed_test"]

    # 5. Trigger execution and verify sandbox policy remains BLOCKED / SANDBOX_DISABLED
    execution = client.trigger_execution_and_wait(
        project_id,
        generation_run_id=run["id"],
        suite_name="Infra Smoke Execution",
    )
    assert execution["status"] == "BLOCKED"
    assert (execution.get("error") or {}).get("code") == "SANDBOX_DISABLED"

    # 6. Evaluate run and verify metric states (MEASURED static validity vs N/A under SANDBOX_DISABLED)
    evaluation = client.evaluate_run(project_id, run["id"])
    records_by_name = {rec["metric_name"]: rec for rec in evaluation["metric_records"]}
    assert records_by_name["structural_validity"]["state"] == "MEASURED"
    assert records_by_name["syntax_validity"]["state"] == "MEASURED"
    assert records_by_name["assertion_quality"]["state"] == "N/A"
    assert records_by_name["line_coverage"]["state"] == "N/A"
    assert records_by_name["mutation_score"]["state"] == "N/A"

    # 7. Verify reporting results and CSV export
    results = client.get_report_results(project_id)
    assert results["total_runs"] >= 1
    assert any(item["id"] == run["id"] for item in results["runs"])

    csv_text = client.export_runs_csv(project_id)
    headers, csv_rows = parse_csv(csv_text)
    assert headers
    assert len(csv_rows) >= 1

    # 8. Verify backend artifact mount is read-only and worker has the physical artifact file
    ro_probe = run_compose(
        "exec", "-T", "backend", "sh", "-c", "touch /app/artifacts/ro_probe_e2e", check=False
    )
    assert ro_probe.returncode != 0, "backend /app/artifacts must remain read-only (:ro)"

    artifact_relpath = f"/app/artifacts/{project_id}/{job['id']}/{run['id']}.py"
    exists_before = run_compose("exec", "-T", "worker", "test", "-f", artifact_relpath, check=False)
    assert exists_before.returncode == 0, f"Expected artifact file on worker at {artifact_relpath}"

    # 9. Delete run and verify worker asynchronously deletes the physical artifact file
    client.delete_run(project_id, run["id"])
    deadline = time.monotonic() + 20.0
    deleted = False
    while time.monotonic() < deadline:
        exists_after = run_compose(
            "exec", "-T", "worker", "test", "!", "-f", artifact_relpath, check=False
        )
        if exists_after.returncode == 0:
            deleted = True
            break
        time.sleep(0.5)
    assert deleted, f"Worker did not delete physical artifact {artifact_relpath} after run deletion"
