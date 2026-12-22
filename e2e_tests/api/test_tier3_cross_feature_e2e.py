"""Tier 3 pairwise cross-feature API & Compose E2E tests."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from helpers.client import E2EClient, parse_csv, unique_email

SIMPLE_ADD_CODE = "def add(a: int, b: int) -> int:\n    return a + b\n"
SECRET_API_KEY = "gsk_e2e_mock_secret_123456"


def _clone_client(
    client: E2EClient,
    *,
    access_token: str | None = None,
    refresh_token: str | None = None,
) -> E2EClient:
    return E2EClient(
        api_url=client.api_url,
        mailpit_url=client.mailpit_url,
        access_token=access_token,
        refresh_token=refresh_token,
    )


def _list_datasets(client: E2EClient, project_id: str) -> list[dict[str, Any]]:
    return client.request(
        "GET", f"/api/v1/projects/{project_id}/datasets", expected_status=200
    ).json()


def _get_dataset_version(
    client: E2EClient, project_id: str, dataset_id: str, revision: int | None = None
) -> dict[str, Any]:
    path = (
        f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions/{revision}"
        if revision is not None
        else f"/api/v1/projects/{project_id}/datasets/{dataset_id}"
    )
    return client.request("GET", path, expected_status=200).json()


def _get_report_history(
    client: E2EClient, project_id: str, **params: Any
) -> tuple[list[dict[str, Any]], int]:
    clean = {k: v for k, v in params.items() if v is not None}
    resp = client.request(
        "GET",
        f"/api/v1/projects/{project_id}/reports/history",
        params=clean or None,
        expected_status=200,
    )
    return resp.json(), int(resp.headers["X-Total-Count"])


def _create_worker_orphan_file(
    run_compose, project_id: str, rel_subpath: str, content: str = "# orphan\n"
) -> str:
    full_path = f"/app/artifacts/{project_id}/{rel_subpath.lstrip('/')}"
    parent_dir = full_path.rsplit("/", 1)[0]
    run_compose("exec", "-T", "worker", "mkdir", "-p", parent_dir)
    run_compose(
        "exec",
        "-T",
        "worker",
        "sh",
        "-c",
        f"printf '%s' {content!r} > {full_path!r}",
    )
    return full_path


def _worker_file_exists(run_compose, container_path: str) -> bool:
    res = run_compose("exec", "-T", "worker", "test", "-f", container_path, check=False)
    return res.returncode == 0


def _poll_worker_file_absent(
    run_compose, container_path: str, timeout: float = 20.0, poll_interval: float = 0.5
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        res = run_compose("exec", "-T", "worker", "test", "!", "-f", container_path, check=False)
        if res.returncode == 0:
            return
        time.sleep(poll_interval)
    raise AssertionError(f"Timed out waiting for worker to delete {container_path}")


def _seed_unicode_pipeline(
    client: E2EClient,
    project_id: str,
    *,
    strategies: tuple[str, ...] = ("L1", "L2"),
    task_title: str = "Phép cộng tiếng Việt 🧪",
    experiment_name: str | None = None,
    parameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    client.configure_groq(project_id, api_key=SECRET_API_KEY)
    source = client.create_source(project_id, SIMPLE_ADD_CODE)
    dataset = client.create_dataset(
        project_id,
        rows=[
            {
                "row_number": 2,
                "task_id": "VN-ADD-1",
                "task_title": task_title,
                "description": "Kiểm thử dữ liệu UTF-8 đầy đủ dấu và biểu tượng ✅",
                "function_name": "add",
                "input_data": '{"a": 2, "b": 3}',
                "expected_output": "5",
            }
        ],
        select_rows=[2],
        reference_source_id=source["source_id"],
        reference_revision=source["revision"],
    )
    client.approve_prompts(project_id, strategies=strategies)
    experiment, snapshot = client.create_experiment_and_freeze(
        project_id,
        name=experiment_name or f"T3 Exp {uuid.uuid4().hex[:6]}",
        source_id=source["source_id"],
        source_revision=source["revision"],
        function_names=["add"],
        dataset_id=dataset["dataset_id"],
        dataset_revision=dataset["revision"],
        selected_rows=[2],
        strategies=list(strategies),
        parameters=parameters,
    )
    job, runs = client.start_generation_and_wait(project_id, snapshot["id"])
    assert job["status"] == "COMPLETED"
    assert len(runs) == len(strategies)
    return {
        "source": source,
        "dataset": dataset,
        "experiment": experiment,
        "snapshot": snapshot,
        "job": job,
        "runs": runs,
    }


@pytest.mark.tier3
@pytest.mark.be01
@pytest.mark.fe05
def test_t3_be01_fe05_unicode_dataset_and_surrogate_rejection_preserves_frozen_execution(
    client: E2EClient,
    project: dict[str, Any],
) -> None:
    project_id = project["id"]
    client.configure_groq(project_id)
    source = client.create_source(project_id, SIMPLE_ADD_CODE)

    valid_ds = client.create_dataset(
        project_id,
        rows=[
            {
                "row_number": 2,
                "task_id": "T3-BE01-1",
                "task_title": "Kiểm thử UTF-8 🚀",
                "description": "Dữ liệu hợp lệ ✅",
                "function_name": "add",
                "input_data": '{"a": 1, "b": 2}',
                "expected_output": "3",
            }
        ],
        select_rows=[2],
        reference_source_id=source["source_id"],
        reference_revision=source["revision"],
    )
    assert valid_ds["revision"] == 3
    assert len(_list_datasets(client, project_id)) == 1

    # Top-level lone surrogate must be rejected cleanly with zero DB commit
    bad_top_payload = json.dumps(
        {
            "rows": [
                {
                    "row_number": 2,
                    "task_id": "BAD-SURROGATE",
                    "task_title": "Broken \ud800 surrogate",
                    "function_name": "add",
                    "input_data": '{"a": 1, "b": 1}',
                    "expected_output": "2",
                }
            ]
        },
        ensure_ascii=True,
    ).encode("utf-8")
    bad_top_resp = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/datasets",
        content=bad_top_payload,
        headers={"Content-Type": "application/json"},
    )
    assert bad_top_resp.status_code == 422
    assert bad_top_resp.json()["detail"]["code"] == "CSV_SCHEMA"
    assert len(_list_datasets(client, project_id)) == 1

    # Nested lone surrogate inside input_data marks only that row invalid, preserving valid Vietnamese row
    mixed_ds = client.create_dataset(
        project_id,
        rows=[
            {
                "row_number": 2,
                "task_id": "GOOD-VN",
                "task_title": "Phép cộng chuẩn 🎯",
                "function_name": "add",
                "input_data": '{"a": 4, "b": 6}',
                "expected_output": "10",
            },
            {
                "row_number": 3,
                "task_id": "BAD-NESTED",
                "task_title": "Nested surrogate",
                "function_name": "add",
                "input_data": '{"nested": "\\ud800"}',
                "expected_output": "0",
            },
        ],
        reference_source_id=source["source_id"],
        reference_revision=source["revision"],
    )
    rows_by_num = {r["row_number"]: r for r in mixed_ds["rows"]}
    assert rows_by_num[2]["status"] == "valid"
    assert rows_by_num[3]["status"] == "invalid"
    assert "input_data must be valid JSON" in rows_by_num[3]["reasons"]

    bad_sel = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/datasets/{mixed_ds['dataset_id']}/selection",
        json={"row_numbers": [2, 3]},
    )
    assert bad_sel.status_code == 422
    assert bad_sel.json()["detail"]["code"] == "CSV_ROW_INVALID"

    selected_ds = client.select_dataset_rows(project_id, mixed_ds["dataset_id"], [2])
    assert selected_ds["selected_rows"] == [2]

    client.approve_prompts(project_id, strategies=("L1",))
    _, snapshot = client.create_experiment_and_freeze(
        project_id,
        name=f"T3 BE01 FE05 {uuid.uuid4().hex[:6]}",
        source_id=source["source_id"],
        source_revision=source["revision"],
        function_names=["add"],
        dataset_id=selected_ds["dataset_id"],
        dataset_revision=selected_ds["revision"],
        selected_rows=[2],
        strategies=("L1",),
    )
    _, runs = client.start_generation_and_wait(project_id, snapshot["id"])
    run = runs[0]
    assert run["status"] == "COMPLETED"
    assert run["artifact_eligible"] is True

    execution = client.trigger_execution_and_wait(
        project_id,
        generation_run_id=run["id"],
        suite_name="Frozen Unicode Snapshot Exec",
    )
    assert execution["status"] == "BLOCKED"
    assert (execution.get("error") or {}).get("code") == "SANDBOX_DISABLED"
    assert execution["dataset_sha256"] == snapshot["dataset_sha256"]
    assert execution["source_sha256"] == snapshot["source_sha256"]


@pytest.mark.tier3
@pytest.mark.be01
@pytest.mark.fe02
@pytest.mark.fe03
def test_t3_be01_fe02_fe03_vietnamese_emoji_flows_through_provenance_and_csv(
    client: E2EClient,
    project: dict[str, Any],
) -> None:
    project_id = project["id"]
    seeded = _seed_unicode_pipeline(
        client,
        project_id,
        strategies=("L1", "L2"),
        task_title="Phép tính Tiếng Việt 🚀",
        experiment_name="Kiểm thử Tiếng Việt 🚀",
    )
    snapshot = seeded["snapshot"]
    for run in seeded["runs"]:
        client.evaluate_run(project_id, run["id"], {})

    results = client.get_report_results(project_id)
    assert results["filtered_runs"] == 2
    for item in results["runs"]:
        assert item["dataset_revision"] == seeded["dataset"]["revision"]
        assert item["frozen_parameters"] == snapshot["frozen_parameters"]
        assert item["condition_key"]

    summary = client.get_strategy_summary(project_id, snapshot_id=snapshot["id"])
    assert len(summary["provenance_conditions"]) == 1
    assert summary["provenance_conditions"][0]["dataset_sha256"] == snapshot["dataset_sha256"]
    assert summary["provenance_conditions"][0]["source_sha256"] == snapshot["source_sha256"]
    assert summary["groups"]
    assert summary["groups"][0]["status"] == "COMPARABLE"
    assert summary["groups"][0]["condition_keys"] == [results["runs"][0]["condition_key"]]

    runs_csv = client.export_runs_csv(project_id)
    comp_csv = client.export_strategy_comparison_csv(project_id)
    assert SECRET_API_KEY not in runs_csv
    assert SECRET_API_KEY not in comp_csv
    assert SECRET_API_KEY not in str(results)
    assert SECRET_API_KEY not in str(summary)

    runs_headers, runs_rows = parse_csv(runs_csv)
    assert "strategy" in runs_headers
    assert len(runs_rows) == 2
    assert "Kiểm thử Tiếng Việt 🚀" in runs_rows[0]["suite_name"]
    comp_headers, comp_rows = parse_csv(comp_csv)
    assert "strategy" in comp_headers
    assert {r["strategy"] for r in comp_rows} == {"L1", "L2"}


@pytest.mark.tier3
@pytest.mark.be02
@pytest.mark.fe02
@pytest.mark.fe03
def test_t3_be02_fe02_fe03_run_deletion_and_orphan_cleanup_update_reports_and_csv(
    client: E2EClient,
    project: dict[str, Any],
    run_compose,
) -> None:
    project_id = project["id"]
    seeded = _seed_unicode_pipeline(client, project_id, strategies=("L1", "L2"))
    snapshot = seeded["snapshot"]
    job = seeded["job"]
    runs_by_strategy = {r["strategy"]: r for r in seeded["runs"]}
    l1_run = runs_by_strategy["L1"]
    l2_run = runs_by_strategy["L2"]

    client.evaluate_run(project_id, l1_run["id"], {})
    client.evaluate_run(project_id, l2_run["id"], {})

    l1_path = f"/app/artifacts/{project_id}/{job['id']}/{l1_run['id']}.py"
    l2_path = f"/app/artifacts/{project_id}/{job['id']}/{l2_run['id']}.py"
    assert _worker_file_exists(run_compose, l1_path)
    assert _worker_file_exists(run_compose, l2_path)

    orphan_path = _create_worker_orphan_file(run_compose, project_id, "orphan_t3/stale.py")
    assert _worker_file_exists(run_compose, orphan_path)

    client.delete_run(project_id, l2_run["id"])
    _poll_worker_file_absent(run_compose, l2_path)
    assert _worker_file_exists(run_compose, l1_path)

    results = client.get_report_results(project_id)
    assert [r["id"] for r in results["runs"]] == [l1_run["id"]]

    history_items, total_count = _get_report_history(client, project_id)
    assert total_count == 1
    assert [h["run_id"] for h in history_items] == [l1_run["id"]]

    summary = client.get_strategy_summary(project_id, snapshot_id=snapshot["id"])
    assert summary["total_runs"] == 1
    assert summary["groups"][0]["status"] == "INSUFFICIENT_EVIDENCE"
    assert [s["strategy"] for s in summary["groups"][0]["strategies"]] == ["L1"]

    _, runs_csv_rows = parse_csv(client.export_runs_csv(project_id))
    assert [r["run_id"] for r in runs_csv_rows] == [l1_run["id"]]

    _, comp_csv_rows = parse_csv(client.export_strategy_comparison_csv(project_id))
    assert [r["strategy"] for r in comp_csv_rows] == ["L1"]

    cleanup = client.cleanup_orphans(project_id, dry_run=False)
    assert cleanup["queued_count"] == 1
    _poll_worker_file_absent(run_compose, orphan_path)
    assert _worker_file_exists(run_compose, l1_path)

    integrity = client.get_integrity(project_id)
    assert integrity["ok"] is True


@pytest.fixture(scope="module")
def fe01_auth(api_url: str, mailpit_url: str) -> dict[str, str]:
    """Dedicated user for Tier 3 FE-01 auth tests to stay under 10/900s login cap on primary_auth."""
    with E2EClient(api_url, mailpit_url) as reg_client:
        return reg_client.register_verify_login(email=unique_email("e2e-t3-fe01"))


@pytest.fixture()
def fe01_client(
    api_url: str, mailpit_url: str, fe01_auth: dict[str, str]
) -> Iterator[E2EClient]:
    with E2EClient(
        api_url=api_url,
        mailpit_url=mailpit_url,
        access_token=fe01_auth["access_token"],
        refresh_token=fe01_auth["refresh_token"],
    ) as e2e:
        yield e2e


@pytest.mark.tier3
@pytest.mark.fe01
@pytest.mark.fe05
def test_t3_fe01_fe05_invalid_or_rotated_token_rejects_execution_without_mutation(
    fe01_client: E2EClient,
    fe01_auth: dict[str, str],
) -> None:
    project = fe01_client.create_project(name=f"T3 FE01 FE05 {uuid.uuid4().hex[:6]}")
    project_id = project["id"]
    seeded = _seed_unicode_pipeline(fe01_client, project_id, strategies=("L1",))
    run = seeded["runs"][0]
    before_count = len(fe01_client.list_executions(project_id))

    with _clone_client(fe01_client) as sess:
        tokens_v1 = sess.login(fe01_auth["email"], fe01_auth["password"])

        # Tampered bearer token -> 401 + zero mutation
        bad_resp = sess.request(
            "POST",
            f"/api/v1/projects/{project_id}/executions",
            headers={"Authorization": "Bearer invalid.tampered.token"},
            json={"suite_name": "Should Fail", "generation_run_id": run["id"]},
        )
        assert bad_resp.status_code == 401
        assert bad_resp.json()["detail"]["code"] == "AUTH_SESSION_INVALID"
        assert "Bearer" in bad_resp.headers.get("WWW-Authenticate", "")
        assert len(fe01_client.list_executions(project_id)) == before_count

        # Refresh rotates session -> old access and old refresh token both invalidated
        tokens_v2 = sess.refresh()
        assert tokens_v2["access_token"] != tokens_v1["access_token"]

        stale_access_resp = sess.request(
            "POST",
            f"/api/v1/projects/{project_id}/executions",
            headers={"Authorization": f"Bearer {tokens_v1['access_token']}"},
            json={"suite_name": "Stale Access", "generation_run_id": run["id"]},
        )
        assert stale_access_resp.status_code == 401
        assert len(fe01_client.list_executions(project_id)) == before_count

        stale_refresh_resp = sess.request(
            "POST",
            "/api/v1/auth/refresh",
            json={"token": tokens_v1["refresh_token"]},
        )
        assert stale_refresh_resp.status_code == 401

        # Retrying once with rotated access token creates exactly 1 execution
        created = sess.trigger_execution_and_wait(
            project_id,
            generation_run_id=run["id"],
            suite_name="Post-Refresh Execution",
        )
        assert created["status"] == "BLOCKED"
        assert len(fe01_client.list_executions(project_id)) == before_count + 1


@pytest.mark.tier3
@pytest.mark.fe01
@pytest.mark.fe06
def test_t3_fe01_fe06_token_refresh_gates_evaluation_and_assertion_review_without_duplication(
    fe01_client: E2EClient,
    fe01_auth: dict[str, str],
) -> None:
    project = fe01_client.create_project(name=f"T3 FE01 FE06 {uuid.uuid4().hex[:6]}")
    project_id = project["id"]
    seeded = _seed_unicode_pipeline(fe01_client, project_id, strategies=("L1",))
    run = seeded["runs"][0]
    evaluation = fe01_client.evaluate_run(project_id, run["id"], {})
    assertions = evaluation["assertion_details"]["assertions"]
    assert assertions
    assertion_id = assertions[0]["id"]

    with _clone_client(fe01_client) as sess:
        tokens = sess.login(fe01_auth["email"], fe01_auth["password"])
        sess.request("POST", "/api/v1/auth/logout", expected_status=200)

        # Revoked token cannot read evaluation or write assertion reviews
        revoked_eval = sess.request(
            "GET",
            f"/api/v1/projects/{project_id}/evaluations/runs/{run['id']}",
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        )
        assert revoked_eval.status_code == 401

        revoked_put = sess.request(
            "PUT",
            f"/api/v1/projects/{project_id}/evaluations/runs/{run['id']}/assertion-reviews",
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
            json={
                "reviews": [
                    {
                        "assertion_id": assertion_id,
                        "rubric_label": "EFFECTIVE",
                        "notes": "Should not save",
                    }
                ]
            },
        )
        assert revoked_put.status_code == 401
        assert fe01_client.get_assertion_reviews(project_id, run["id"])["reviews"] == []

    # Valid token persists review idempotently without duplicates
    saved = fe01_client.upsert_assertion_reviews(
        project_id,
        run["id"],
        [
            {
                "assertion_id": assertion_id,
                "rubric_label": "EFFECTIVE",
                "notes": "Verified after refresh",
            }
        ],
    )
    assert len(saved["reviews"]) == 1
    assert saved["reviews"][0]["rubric_label"] == "EFFECTIVE"

    resaved = fe01_client.upsert_assertion_reviews(
        project_id,
        run["id"],
        [
            {
                "assertion_id": assertion_id,
                "rubric_label": "EFFECTIVE",
                "notes": "Verified after refresh",
            }
        ],
    )
    assert len(resaved["reviews"]) == 1
    assert resaved["reviews"][0]["notes"] == "Verified after refresh"


@pytest.mark.tier3
@pytest.mark.fe01
@pytest.mark.fe02
@pytest.mark.fe03
def test_t3_fe01_fe02_fe03_auth_gating_on_reports_and_csv_exports(
    fe01_client: E2EClient,
    fe01_auth: dict[str, str],
) -> None:
    project = fe01_client.create_project(name=f"T3 FE01 Reports {uuid.uuid4().hex[:6]}")
    project_id = project["id"]
    seeded = _seed_unicode_pipeline(fe01_client, project_id, strategies=("L1", "L2"))
    snapshot = seeded["snapshot"]
    for run in seeded["runs"]:
        fe01_client.evaluate_run(project_id, run["id"], {})

    with _clone_client(fe01_client) as sess:
        sess.login(fe01_auth["email"], fe01_auth["password"])
        sess.request("POST", "/api/v1/auth/logout", expected_status=200)

        for path in (
            f"/api/v1/projects/{project_id}/reports/results",
            f"/api/v1/projects/{project_id}/reports/strategy-summary?snapshot_id={snapshot['id']}",
            f"/api/v1/projects/{project_id}/reports/exports/runs.csv",
            f"/api/v1/projects/{project_id}/reports/exports/strategy-comparison.csv",
        ):
            resp = sess.request("GET", path)
            assert resp.status_code == 401, f"Expected 401 for revoked token on {path}"

    # Live session fetches all 4 endpoints consistently
    results = fe01_client.get_report_results(project_id)
    summary = fe01_client.get_strategy_summary(project_id, snapshot_id=snapshot["id"])
    _, runs_csv = parse_csv(fe01_client.export_runs_csv(project_id))
    _, comp_csv = parse_csv(fe01_client.export_strategy_comparison_csv(project_id))
    assert results["filtered_runs"] == 2
    assert summary["groups"][0]["status"] == "COMPARABLE"
    assert len(runs_csv) == 2
    assert len(comp_csv) == 2


@pytest.mark.tier3
@pytest.mark.fe05
@pytest.mark.fe06
def test_t3_fe05_fe06_older_run_selection_and_multi_execution_evaluation_isolation(
    client: E2EClient,
    project: dict[str, Any],
) -> None:
    project_id = project["id"]
    client.configure_groq(project_id)
    src_v1 = client.create_source(project_id, SIMPLE_ADD_CODE)
    src_v2 = client.create_source_version(
        project_id,
        src_v1["source_id"],
        "def add(a: int, b: int) -> int:\n    return (a + b)\n",
    )
    client.approve_prompts(project_id, strategies=("L1",))

    _, snap1 = client.create_experiment_and_freeze(
        project_id,
        name=f"Older Run Exp {uuid.uuid4().hex[:6]}",
        source_id=src_v1["source_id"],
        source_revision=src_v1["revision"],
        function_names=["add"],
        strategies=("L1",),
    )
    _, runs_old = client.start_generation_and_wait(project_id, snap1["id"])
    run_old = runs_old[0]

    _, snap2 = client.create_experiment_and_freeze(
        project_id,
        name=f"Newer Run Exp {uuid.uuid4().hex[:6]}",
        source_id=src_v2["source_id"],
        source_revision=src_v2["revision"],
        function_names=["add"],
        strategies=("L1",),
    )
    _, runs_new = client.start_generation_and_wait(project_id, snap2["id"])
    run_new = runs_new[0]
    assert run_old["id"] != run_new["id"]

    # Selecting older run binds execution to exact older generation_run_id
    exec_a = client.trigger_execution_and_wait(
        project_id, generation_run_id=run_old["id"], suite_name="Older Run Exec A"
    )
    assert exec_a["generation_run_id"] == run_old["id"]
    assert exec_a["artifact_sha256"] == run_old["artifact_sha256"]

    exec_b = client.trigger_execution_and_wait(
        project_id, generation_run_id=run_old["id"], suite_name="Older Run Exec B"
    )
    assert exec_b["generation_run_id"] == run_old["id"]
    assert exec_b["id"] != exec_a["id"]

    # Unscoped evaluation marks evaluation_scope="run"
    unscoped = client.evaluate_run(project_id, run_old["id"], {})
    assert unscoped["evaluation_scope"] == "run"
    assert unscoped["execution_id"] is None

    # Scoped evaluation isolates exec_a from exec_b without spoofed runtime fields
    scoped = client.evaluate_run(
        project_id,
        run_old["id"],
        {"execution_id": exec_a["id"]},
    )
    assert scoped["evaluation_scope"] == "execution"
    assert scoped["execution_id"] == exec_a["id"]

    fetched_a = client.get_run_evaluation(project_id, run_old["id"], execution_id=exec_a["id"])
    assert fetched_a["execution_id"] == exec_a["id"]
    assert fetched_a["evaluation_scope"] == "execution"

    fetched_b = client.request(
        "GET",
        f"/api/v1/projects/{project_id}/evaluations/runs/{run_old['id']}",
        params={"execution_id": exec_b["id"]},
    )
    assert fetched_b.status_code == 404

    # Mismatched execution from run_new must fail with 422
    exec_new = client.trigger_execution_and_wait(
        project_id, generation_run_id=run_new["id"], suite_name="New Run Exec"
    )
    mismatch_resp = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/evaluations/runs/{run_old['id']}/evaluate",
        json={"execution_id": exec_new["id"]},
    )
    assert mismatch_resp.status_code == 422
    assert mismatch_resp.json()["detail"]["code"] == "INPUT_INVALID"


@pytest.mark.tier3
@pytest.mark.fe05
@pytest.mark.fe02
def test_t3_fe05_fe02_post_freeze_revision_drift_frozen_default_vs_override_incomparability(
    client: E2EClient,
    project: dict[str, Any],
) -> None:
    project_id = project["id"]
    client.configure_groq(project_id)
    src_v1 = client.create_source(project_id, SIMPLE_ADD_CODE)
    ds_v1 = client.create_dataset(
        project_id,
        rows=[
            {
                "row_number": 2,
                "task_id": "DRIFT-1",
                "function_name": "add",
                "input_data": '{"a": 1, "b": 2}',
                "expected_output": "3",
            },
            {
                "row_number": 3,
                "task_id": "DRIFT-2",
                "function_name": "add",
                "input_data": '{"a": 5, "b": 5}',
                "expected_output": "10",
            },
        ],
        select_rows=[2],
        reference_source_id=src_v1["source_id"],
        reference_revision=src_v1["revision"],
    )
    client.approve_prompts(project_id, strategies=("L1", "L2"))

    _, snap_a = client.create_experiment_and_freeze(
        project_id,
        name=f"Snap A Rev1 {uuid.uuid4().hex[:6]}",
        source_id=src_v1["source_id"],
        source_revision=src_v1["revision"],
        function_names=["add"],
        dataset_id=ds_v1["dataset_id"],
        dataset_revision=ds_v1["revision"],
        selected_rows=[2],
        strategies=("L1",),
    )
    _, runs_a = client.start_generation_and_wait(project_id, snap_a["id"])
    run_a = runs_a[0]
    client.evaluate_run(project_id, run_a["id"], {})

    # Drift both source and dataset to newer revisions AFTER freeze
    src_v2 = client.create_source_version(
        project_id,
        src_v1["source_id"],
        "def add(a: int, b: int) -> int:\n    return (a + b) + 0\n",
    )
    ds_v2 = client.set_dataset_reference(
        project_id, ds_v1["dataset_id"], src_v2["source_id"], src_v2["revision"]
    )
    ds_v2 = client.select_dataset_rows(project_id, ds_v1["dataset_id"], [2, 3])
    assert ds_v2["sha256"] != snap_a["dataset_sha256"]

    # Default execution uses frozen snapshot hashes
    default_exec = client.trigger_execution_and_wait(
        project_id,
        generation_run_id=run_a["id"],
        suite_name="Frozen Default After Drift",
    )
    assert default_exec["source_sha256"] == snap_a["source_sha256"]
    assert default_exec["dataset_sha256"] == snap_a["dataset_sha256"]

    # Explicit source/dataset override on frozen snapshot run is rejected (409 SNAPSHOT_IMMUTABLE)
    override_resp = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/executions",
        json={
            "generation_run_id": run_a["id"],
            "suite_name": "Explicit Override Rev2",
            "source_id": src_v1["source_id"],
            "source_revision": src_v2["revision"],
            "dataset_id": ds_v1["dataset_id"],
            "dataset_revision": ds_v2["revision"],
        },
        expected_status=409,
    )
    assert override_resp.json()["detail"]["code"] == "SNAPSHOT_IMMUTABLE"

    # Snapshot B on drifted rev 2 -> cross-snapshot strategy summary is INCOMPARABLE
    _, snap_b = client.create_experiment_and_freeze(
        project_id,
        name=f"Snap B Rev2 {uuid.uuid4().hex[:6]}",
        source_id=src_v2["source_id"],
        source_revision=src_v2["revision"],
        function_names=["add"],
        dataset_id=ds_v2["dataset_id"],
        dataset_revision=ds_v2["revision"],
        selected_rows=[2, 3],
        strategies=("L2",),
    )
    _, runs_b = client.start_generation_and_wait(project_id, snap_b["id"])
    client.evaluate_run(project_id, runs_b[0]["id"], {})

    # Both experiments have a run, so silently ignoring experiment_id cannot pass.
    for filters in (
        {"experiment_id": snap_a["experiment_id"]},
        {"snapshot_id": snap_a["id"]},
        {"experiment_id": snap_a["experiment_id"], "snapshot_id": snap_a["id"]},
    ):
        progress = client.request(
            "GET",
            f"/api/v1/projects/{project_id}/reports/progress",
            params=filters,
            expected_status=200,
        ).json()
        assert progress["total_runs"] == progress["planned_runs"] == 1
        assert [item["run_id"] for item in progress["runs"]] == [run_a["id"]]

    summary = client.get_strategy_summary(
        project_id, snapshot_ids=[snap_a["id"], snap_b["id"]]
    )
    assert len(summary["provenance_conditions"]) == 2
    group = summary["groups"][0]
    assert group["status"] == "INCOMPARABLE"
    assert len(group["condition_keys"]) == 2
    for row in group["strategies"]:
        for cell in row["metrics"]:
            assert cell["mean"] is None


@pytest.mark.tier3
@pytest.mark.fe06
@pytest.mark.fe02
@pytest.mark.fe03
def test_t3_fe06_fe02_fe03_metric_states_zero_na_failed_timeout_propagate_to_reports_and_csv(
    client: E2EClient,
    project: dict[str, Any],
    runner_fault,
) -> None:
    project_id = project["id"]
    seeded = _seed_unicode_pipeline(client, project_id, strategies=("L1", "L2", "L3", "L4"))
    snapshot = seeded["snapshot"]
    by_strat = {r["strategy"]: r for r in seeded["runs"]}

    # L1: numeric 0.0 assertion_quality via legitimate TRIVIAL rubric review
    eval_l1_init = client.evaluate_run(project_id, by_strat["L1"]["id"], {})
    l1_aids = [a["id"] for a in eval_l1_init["assertion_details"]["assertions"]]
    client.upsert_assertion_reviews(
        project_id,
        by_strat["L1"]["id"],
        [{"assertion_id": aid, "rubric_label": "TRIVIAL"} for aid in l1_aids],
    )
    reviewed = client.evaluate_run(project_id, by_strat["L1"]["id"])
    zero = next(m for m in reviewed["metric_records"] if m["metric_name"] == "assertion_quality")
    assert zero["state"] == "MEASURED"
    assert zero["numeric_value"] == 0.0
    assert zero["reason"] is None

    unreviewed = client.evaluate_run(project_id, by_strat["L2"]["id"])
    na = next(m for m in unreviewed["metric_records"] if m["metric_name"] == "assertion_quality")
    assert na["state"] == "N/A"
    assert na["numeric_value"] is None
    assert na["reason"] == "Assertions have not been human-reviewed yet"

    faults = {
        "L3": ("FAILED", "Runner exited without structured results"),
        "L4": ("TIMEOUT", "Suite exceeded 60 seconds"),
    }
    for strategy, (state, reason) in faults.items():
        run_id = by_strat[strategy]["id"]
        execution_id = runner_fault(run_id, state)
        evaluation = client.evaluate_run(project_id, run_id, execution_id=execution_id)
        metrics = {m["metric_name"]: m for m in evaluation["metric_records"]}
        assert metrics["execution_duration"]["state"] == state
        assert metrics["execution_duration"]["numeric_value"] is None
        assert metrics["execution_duration"]["reason"] == reason
        assert metrics["line_coverage"]["state"] == "N/A"

    results = client.get_report_results(project_id)
    res_by_strat = {r["strategy"]: r for r in results["runs"]}
    assert res_by_strat["L1"]["metrics"]["assertion_quality"] == 0.0
    assert isinstance(res_by_strat["L1"]["metrics"]["assertion_quality"], float)
    assert res_by_strat["L1"]["metrics"]["line_coverage"] == "N/A"
    assert res_by_strat["L2"]["metrics"]["assertion_quality"] == "N/A"
    assert res_by_strat["L2"]["metrics"]["line_coverage"] == "N/A"

    summary = client.get_strategy_summary(project_id, snapshot_id=snapshot["id"])
    strat_cells = {
        s["strategy"]: {c["metric"]: c for c in s["metrics"]}
        for s in summary["groups"][0]["strategies"]
    }
    assert strat_cells["L1"]["assertion_quality"]["valid_samples"] == 1
    assert strat_cells["L1"]["assertion_quality"]["mean"] == 0.0
    assert strat_cells["L2"]["assertion_quality"]["valid_samples"] == 0
    assert strat_cells["L2"]["assertion_quality"]["excluded"].get("N/A") == 1
    assert strat_cells["L2"]["line_coverage"]["excluded"].get("N/A") == 1

    headers, csv_rows = parse_csv(client.export_runs_csv(project_id))
    assert len(headers) == 137
    assert {"seed_omission_reason", "timeout_seconds", "oracle_is_ground_truth"} <= set(headers)
    csv_by_strat = {r["strategy"]: r for r in csv_rows}
    assert float(csv_by_strat["L1"]["assertion_quality"]) == 0.0
    assert csv_by_strat["L2"]["assertion_quality"] == "N/A"
    assert csv_by_strat["L2"]["line_coverage"] == "N/A"
    assert csv_by_strat["L1"]["assertion_quality_state"] == "MEASURED"
    assert csv_by_strat["L1"]["assertion_quality_reason"] == ""
    assert csv_by_strat["L2"]["assertion_quality_state"] == "N/A"
    assert csv_by_strat["L2"]["assertion_quality_reason"] == na["reason"]
    for strategy, (state, reason) in faults.items():
        assert res_by_strat[strategy]["metrics"]["execution_duration"] == state
        assert res_by_strat[strategy]["metric_reasons"]["execution_duration"] == reason
        provenance = res_by_strat[strategy]["metric_provenance"]["execution_duration"]
        cell = strat_cells[strategy]["execution_duration"]
        assert cell["valid_samples"] == 0
        assert cell["excluded"] == {state: 1}
        row = csv_by_strat[strategy]
        assert row["execution_duration"] == state
        assert row["execution_duration_state"] == state
        assert row["execution_duration_reason"] == reason
        assert row["execution_duration_evaluator_version"] == provenance["evaluator_version"]


@pytest.mark.tier3
@pytest.mark.be02
@pytest.mark.fe05
@pytest.mark.fe06
def test_t3_be02_fe05_fe06_deleting_one_run_preserves_sibling_artifacts_and_evaluation(
    client: E2EClient,
    project: dict[str, Any],
    run_compose,
) -> None:
    project_id = project["id"]
    seeded = _seed_unicode_pipeline(client, project_id, strategies=("L1", "L2"))
    job = seeded["job"]
    by_strat = {r["strategy"]: r for r in seeded["runs"]}
    run_keep = by_strat["L1"]
    run_del = by_strat["L2"]

    client.evaluate_run(project_id, run_keep["id"], {})
    client.evaluate_run(project_id, run_del["id"], {})

    keep_exec = client.trigger_execution_and_wait(
        project_id, generation_run_id=run_keep["id"], suite_name="Sibling Keep Exec"
    )
    assert keep_exec["status"] == "BLOCKED"

    keep_path = f"/app/artifacts/{project_id}/{job['id']}/{run_keep['id']}.py"
    del_path = f"/app/artifacts/{project_id}/{job['id']}/{run_del['id']}.py"
    assert _worker_file_exists(run_compose, keep_path)
    assert _worker_file_exists(run_compose, del_path)

    client.delete_run(project_id, run_del["id"])
    _poll_worker_file_absent(run_compose, del_path)

    assert _worker_file_exists(run_compose, keep_path)
    kept_eval = client.get_run_evaluation(project_id, run_keep["id"])
    assert kept_eval["run_id"] == run_keep["id"]

    re_exec = client.trigger_execution_and_wait(
        project_id, generation_run_id=run_keep["id"], suite_name="Sibling Re-Exec After Delete"
    )
    assert re_exec["status"] == "BLOCKED"
    assert re_exec["artifact_sha256"] == run_keep["artifact_sha256"]

    integrity = client.get_integrity(project_id)
    assert integrity["ok"] is True
