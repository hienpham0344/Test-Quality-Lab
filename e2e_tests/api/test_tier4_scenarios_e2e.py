"""Tier 4 real-world end-to-end handover scenario API & Compose tests (S1..S6)."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

import pytest
from helpers.client import E2EClient, parse_csv, unique_email

CALC_SOURCE_V1 = (
    "def add(a: int, b: int) -> int:\n"
    "    return a + b\n\n"
    "def sub(a: int, b: int) -> int:\n"
    "    return a - b\n"
)
CALC_SOURCE_V2 = (
    "def add(a: int, b: int) -> int:\n"
    "    return (a + b) + 0\n\n"
    "def sub(a: int, b: int) -> int:\n"
    "    return a - b\n"
)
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


def _worker_file_exists(run_compose, container_path: str) -> bool:
    res = run_compose("exec", "-T", "worker", "test", "-f", container_path, check=False)
    return res.returncode == 0


def _backend_file_exists(run_compose, container_path: str) -> bool:
    res = run_compose("exec", "-T", "backend", "test", "-f", container_path, check=False)
    return res.returncode == 0


def _poll_worker_file_absent(
    run_compose, container_path: str, timeout: float = 25.0, poll_interval: float = 0.5
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        res = run_compose("exec", "-T", "worker", "test", "!", "-f", container_path, check=False)
        if res.returncode == 0:
            return
        time.sleep(poll_interval)
    raise AssertionError(f"Timed out waiting for worker to delete {container_path}")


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


@pytest.mark.tier4
@pytest.mark.be01
@pytest.mark.fe05
@pytest.mark.fe06
@pytest.mark.fe02
@pytest.mark.fe03
def test_t4_s1_full_handover_pipeline_mailpit_to_csv_export(
    api_url: str,
    mailpit_url: str,
) -> None:
    """S1: Register/verify via Mailpit -> Vietnamese/emoji CSV -> freeze -> mock LLM -> older run exec -> eval -> CSV."""
    with E2EClient(api_url, mailpit_url) as user_client:
        creds = user_client.register_verify_login(
            email=unique_email("e2e-s1-handover"),
            display_name="Nguyễn Văn Kiểm Thử",
        )
        assert user_client.me()["email"].lower() == creds["email"].lower()

        proj = user_client.create_project(
            name=f"S1 Handover {uuid.uuid4().hex[:6]}",
            description="End-to-end handover verification",
        )
        project_id = proj["id"]
        user_client.configure_groq(project_id, api_key=SECRET_API_KEY)
        src = user_client.create_source(project_id, CALC_SOURCE_V1)

        csv_payload = (
            "task_id,task_title,description,function_name,input_data,expected_output\n"
            'S1-01,"Phép tính Việt Nam 🎯","Kiểm thử tổng hai số dương ✅",add,"{""a"": 3, ""b"": 4}",7\n'
        ).encode("utf-8")
        ds = user_client.import_dataset_csv(
            project_id,
            csv_payload,
            mapping={
                "task_id": "task_id",
                "task_title": "task_title",
                "description": "description",
                "function_name": "function_name",
                "input_data": "input_data",
                "expected_output": "expected_output",
            },
            select_rows=[2],
            reference_source_id=src["source_id"],
            reference_revision=src["revision"],
        )
        assert ds["selected_rows"] == [2]

        user_client.approve_prompts(project_id, strategies=("L1", "L2"))
        exp1, snap1 = user_client.create_experiment_and_freeze(
            project_id,
            name="S1 Baseline Exp",
            source_id=src["source_id"],
            source_revision=src["revision"],
            function_names=["add"],
            dataset_id=ds["dataset_id"],
            dataset_revision=ds["revision"],
            selected_rows=[2],
            strategies=("L1", "L2"),
        )
        job1, runs1 = user_client.start_generation_and_wait(project_id, snap1["id"])
        assert job1["status"] == "COMPLETED"
        assert len(runs1) == 2

        # Second generation run so we explicitly select an OLDER run from snap1
        _, snap2 = user_client.create_experiment_and_freeze(
            project_id,
            name="S1 Newer Exp",
            source_id=src["source_id"],
            source_revision=src["revision"],
            function_names=["sub"],
            dataset_id=ds["dataset_id"],
            dataset_revision=ds["revision"],
            selected_rows=[2],
            strategies=("L1",),
        )
        _, runs2 = user_client.start_generation_and_wait(project_id, snap2["id"])
        assert len(runs2) == 1

        older_l1 = next(r for r in runs1 if r["strategy"] == "L1")
        older_l2 = next(r for r in runs1 if r["strategy"] == "L2")

        execution = user_client.trigger_execution_and_wait(
            project_id,
            generation_run_id=older_l1["id"],
            suite_name="S1 Older Artifact Execution",
        )
        assert execution["generation_run_id"] == older_l1["id"]
        assert execution["status"] == "BLOCKED"
        assert (execution.get("error") or {}).get("code") == "SANDBOX_DISABLED"
        assert execution["source_sha256"] == snap1["source_sha256"]
        assert execution["dataset_sha256"] == snap1["dataset_sha256"]

        # Evaluate older L1 with numeric 0.0 assertion_quality via TRIVIAL rubric review,
        # and L2 with default N/A under SANDBOX_DISABLED
        init_l1_eval = user_client.evaluate_run(
            project_id,
            older_l1["id"],
            {"execution_id": execution["id"]},
        )
        l1_aids = [a["id"] for a in init_l1_eval["assertion_details"]["assertions"]]
        user_client.upsert_assertion_reviews(
            project_id,
            older_l1["id"],
            [{"assertion_id": aid, "rubric_label": "TRIVIAL"} for aid in l1_aids],
        )
        user_client.evaluate_run(
            project_id,
            older_l1["id"],
            {"execution_id": execution["id"]},
        )
        user_client.evaluate_run(project_id, older_l2["id"], {})

        summary = user_client.get_strategy_summary(project_id, experiment_id=exp1["id"])
        assert summary["groups"][0]["status"] == "COMPARABLE"

        results = user_client.get_report_results(project_id)
        assert results["total_runs"] == 3
        history_items, history_total = _get_report_history(
            user_client, project_id, experiment_id=exp1["id"]
        )
        assert history_total == 2
        assert len(history_items) == 2

        runs_csv_text = user_client.export_runs_csv(project_id)
        comp_csv_text = user_client.export_strategy_comparison_csv(project_id)
        assert SECRET_API_KEY not in runs_csv_text
        assert SECRET_API_KEY not in comp_csv_text

        _, runs_csv_rows = parse_csv(runs_csv_text)
        row_l1 = next(r for r in runs_csv_rows if r["run_id"] == older_l1["id"])
        row_l2 = next(r for r in runs_csv_rows if r["run_id"] == older_l2["id"])
        assert float(row_l1["assertion_quality"]) == 0.0
        assert row_l2["assertion_quality"] == "N/A"
        assert row_l1["line_coverage"] == "N/A"
        assert row_l2["line_coverage"] == "N/A"

        comp_headers, comp_rows = parse_csv(comp_csv_text)
        assert "strategy" in comp_headers
        assert {"L1", "L2"}.issubset({r["strategy"] for r in comp_rows})


@pytest.mark.tier4
@pytest.mark.fe05
@pytest.mark.fe02
@pytest.mark.fe06
def test_t4_s2_snapshot_immutability_after_revision_drift(
    client: E2EClient,
    project: dict[str, Any],
) -> None:
    """S2: Freeze Snapshot 1 -> drift source & dataset to Rev 2 -> default exec keeps Rev 1 -> cross-snapshot INCOMPARABLE."""
    project_id = project["id"]
    client.configure_groq(project_id)
    src_v1 = client.create_source(project_id, CALC_SOURCE_V1)
    ds_v1 = client.create_dataset(
        project_id,
        rows=[
            {
                "row_number": 2,
                "task_id": "S2-1",
                "function_name": "add",
                "input_data": '{"a": 1, "b": 2}',
                "expected_output": "3",
            },
            {
                "row_number": 3,
                "task_id": "S2-2",
                "function_name": "add",
                "input_data": '{"a": 8, "b": 9}',
                "expected_output": "17",
            },
        ],
        select_rows=[2],
        reference_source_id=src_v1["source_id"],
        reference_revision=src_v1["revision"],
    )
    client.approve_prompts(project_id, strategies=("L1", "L2"))

    _, snap1 = client.create_experiment_and_freeze(
        project_id,
        name=f"S2 Snap1 {uuid.uuid4().hex[:6]}",
        source_id=src_v1["source_id"],
        source_revision=src_v1["revision"],
        function_names=["add"],
        dataset_id=ds_v1["dataset_id"],
        dataset_revision=ds_v1["revision"],
        selected_rows=[2],
        strategies=("L1",),
        parameters={"temperature": 0.0, "max_tokens": 512, "top_p": 1.0, "timeout_seconds": 10.0},
    )
    _, runs1 = client.start_generation_and_wait(project_id, snap1["id"])
    run1 = runs1[0]
    client.evaluate_run(project_id, run1["id"], {})

    # Drift source & dataset to revision 2
    src_v2 = client.create_source_version(project_id, src_v1["source_id"], CALC_SOURCE_V2)
    ds_v2 = client.set_dataset_reference(
        project_id, ds_v1["dataset_id"], src_v2["source_id"], src_v2["revision"]
    )
    ds_v2 = client.select_dataset_rows(project_id, ds_v1["dataset_id"], [2, 3])
    assert src_v2["sha256"] != snap1["source_sha256"]
    assert ds_v2["sha256"] != snap1["dataset_sha256"]

    # Default execution on Snap 1 run must still record frozen Rev 1 provenance
    exec_default = client.trigger_execution_and_wait(
        project_id,
        generation_run_id=run1["id"],
        suite_name="S2 Default Snapshot Execution",
    )
    assert exec_default["status"] == "BLOCKED"
    assert exec_default["source_sha256"] == snap1["source_sha256"]
    assert exec_default["dataset_sha256"] == snap1["dataset_sha256"]

    # Freeze Snapshot 2 on drifted Rev 2 + different temperature
    _, snap2 = client.create_experiment_and_freeze(
        project_id,
        name=f"S2 Snap2 {uuid.uuid4().hex[:6]}",
        source_id=src_v2["source_id"],
        source_revision=src_v2["revision"],
        function_names=["add"],
        dataset_id=ds_v2["dataset_id"],
        dataset_revision=ds_v2["revision"],
        selected_rows=[2, 3],
        strategies=("L2",),
        parameters={"temperature": 0.5, "max_tokens": 512, "top_p": 1.0, "timeout_seconds": 10.0},
    )
    _, runs2 = client.start_generation_and_wait(project_id, snap2["id"])
    client.evaluate_run(project_id, runs2[0]["id"], {})

    summary = client.get_strategy_summary(
        project_id, snapshot_ids=[snap1["id"], snap2["id"]]
    )
    assert len(summary["provenance_conditions"]) == 2
    revs = {c["dataset_revision"] for c in summary["provenance_conditions"]}
    assert revs == {ds_v1["revision"], ds_v2["revision"]}
    group = summary["groups"][0]
    assert group["status"] == "INCOMPARABLE"
    assert len(group["condition_keys"]) == 2
    for row in group["strategies"]:
        for cell in row["metrics"]:
            assert cell["mean"] is None


@pytest.mark.tier4
@pytest.mark.fe05
@pytest.mark.fe06
def test_t4_s3_multi_execution_run_isolation_and_assertion_review_workflow(
    client: E2EClient,
    project: dict[str, Any],
) -> None:
    """S3: 1 generation run -> 2 executions -> execution-scoped evaluation + ambiguity + review persistence."""
    project_id = project["id"]
    client.configure_groq(project_id)
    src = client.create_source(project_id, CALC_SOURCE_V1)
    client.approve_prompts(project_id, strategies=("L1",))
    _, snap = client.create_experiment_and_freeze(
        project_id,
        name=f"S3 Multi Exec {uuid.uuid4().hex[:6]}",
        source_id=src["source_id"],
        source_revision=src["revision"],
        function_names=["add"],
        strategies=("L1",),
    )
    _, runs = client.start_generation_and_wait(project_id, snap["id"])
    run = runs[0]

    exec_1 = client.trigger_execution_and_wait(
        project_id, generation_run_id=run["id"], suite_name="S3 Exec 1"
    )
    exec_2 = client.trigger_execution_and_wait(
        project_id, generation_run_id=run["id"], suite_name="S3 Exec 2"
    )
    assert exec_1["id"] != exec_2["id"]

    # Unscoped evaluation indicates "run" scope for UI ambiguity detection
    unscoped = client.evaluate_run(project_id, run["id"], {})
    assert unscoped["evaluation_scope"] == "run"
    assert unscoped["execution_id"] is None

    # Scoped evaluation binds to exec_1 and returns 404 when queried with exec_2
    scoped = client.evaluate_run(project_id, run["id"], {"execution_id": exec_1["id"]})
    assert scoped["evaluation_scope"] == "execution"
    assert scoped["execution_id"] == exec_1["id"]

    got_1 = client.get_run_evaluation(project_id, run["id"], execution_id=exec_1["id"])
    assert got_1["execution_id"] == exec_1["id"]

    got_2 = client.request(
        "GET",
        f"/api/v1/projects/{project_id}/evaluations/runs/{run['id']}",
        params={"execution_id": exec_2["id"]},
    )
    assert got_2.status_code == 404

    # Assertion review create, update, persistence, and invalid assertion_id rejection
    assertions = scoped["assertion_details"]["assertions"]
    assert assertions
    assertion_id = assertions[0]["id"]

    created_rev = client.upsert_assertion_reviews(
        project_id,
        run["id"],
        [{"assertion_id": assertion_id, "rubric_label": "EFFECTIVE", "notes": "Initial pass"}],
    )
    assert created_rev["reviews"][0]["rubric_label"] == "EFFECTIVE"

    updated_rev = client.upsert_assertion_reviews(
        project_id,
        run["id"],
        [{"assertion_id": assertion_id, "rubric_label": "WEAK", "notes": "Updated review"}],
    )
    assert len(updated_rev["reviews"]) == 1
    assert updated_rev["reviews"][0]["rubric_label"] == "WEAK"
    assert updated_rev["reviews"][0]["notes"] == "Updated review"

    fetched_rev = client.get_assertion_reviews(project_id, run["id"])
    assert fetched_rev["reviews"][0]["rubric_label"] == "WEAK"
    assert fetched_rev["reviews"][0]["notes"] == "Updated review"

    bad_rev = client.request(
        "PUT",
        f"/api/v1/projects/{project_id}/evaluations/runs/{run['id']}/assertion-reviews",
        json={
            "reviews": [
                {
                    "assertion_id": "nonexistent-assertion-id",
                    "rubric_label": "WEAK",
                    "notes": "Should fail",
                }
            ]
        },
    )
    assert bad_rev.status_code == 422
    assert bad_rev.json()["detail"]["code"] == "INPUT_INVALID"


@pytest.mark.tier4
@pytest.mark.fe01
@pytest.mark.fe05
@pytest.mark.fe03
def test_t4_s4_session_expiry_and_refresh_recovery_across_workflows(
    api_url: str,
    mailpit_url: str,
) -> None:
    """S4: Token rotation invalidates stale access/refresh across protected endpoints without mutation."""
    with E2EClient(api_url, mailpit_url) as owner_client:
        fe01_auth = owner_client.register_verify_login(email=unique_email("e2e-t4-s4-fe01"))
        project = owner_client.create_project(name=f"T4 S4 {uuid.uuid4().hex[:6]}")
        project_id = project["id"]
        owner_client.configure_groq(project_id)
        src = owner_client.create_source(project_id, CALC_SOURCE_V1)
        owner_client.approve_prompts(project_id, strategies=("L1",))
        _, snap = owner_client.create_experiment_and_freeze(
            project_id,
            name=f"S4 Session {uuid.uuid4().hex[:6]}",
            source_id=src["source_id"],
            source_revision=src["revision"],
            function_names=["add"],
            strategies=("L1",),
        )
        _, runs = owner_client.start_generation_and_wait(project_id, snap["id"])
        run = runs[0]
        owner_client.evaluate_run(project_id, run["id"], {})

        with _clone_client(owner_client) as sess:
            pair1 = sess.login(fe01_auth["email"], fe01_auth["password"])
            pair2 = sess.refresh()
            assert pair2["access_token"] != pair1["access_token"]

            before_execs = len(owner_client.list_executions(project_id))

            # Stale pair1 access token rejected everywhere
            r_exec = sess.request(
                "POST",
                f"/api/v1/projects/{project_id}/executions",
                headers={"Authorization": f"Bearer {pair1['access_token']}"},
                json={"suite_name": "Stale S4", "generation_run_id": run["id"]},
            )
            assert r_exec.status_code == 401
            assert len(owner_client.list_executions(project_id)) == before_execs

            for protected_path in (
                f"/api/v1/projects/{project_id}/reports/results",
                f"/api/v1/projects/{project_id}/reports/exports/results.csv",
            ):
                r = sess.request(
                    "GET",
                    protected_path,
                    headers={"Authorization": f"Bearer {pair1['access_token']}"},
                )
                assert r.status_code == 401

            r_stale_refresh = sess.request(
                "POST", "/api/v1/auth/refresh", json={"token": pair1["refresh_token"]}
            )
            assert r_stale_refresh.status_code == 401

            # Fresh pair2 succeeds across execution, results, and CSV export
            exec_ok = sess.trigger_execution_and_wait(
                project_id, generation_run_id=run["id"], suite_name="S4 Recovered Exec"
            )
            assert exec_ok["status"] == "BLOCKED"
            assert sess.get_report_results(project_id)["filtered_runs"] == 1
            _, csv_rows = parse_csv(sess.export_runs_csv(project_id))
            assert len(csv_rows) == 1

            # Terminal logout invalidates pair2 immediately
            sess.request("POST", "/api/v1/auth/logout", expected_status=200)
            assert sess.request("GET", "/api/v1/auth/me").status_code == 401
            assert (
                sess.request(
                    "POST", "/api/v1/auth/refresh", json={"token": pair2["refresh_token"]}
                ).status_code
                == 401
            )


@pytest.mark.tier4
@pytest.mark.be02
@pytest.mark.fe02
@pytest.mark.fe03
def test_t4_s5_artifact_lifecycle_and_durable_cleanup_audit(
    client: E2EClient,
    project: dict[str, Any],
    run_compose,
) -> None:
    """S5: :ro backend enforcement -> dry_run vs live orphan cleanup -> already-deleted file -> worker outage recovery."""
    project_id = project["id"]
    ro_probe = run_compose(
        "exec", "-T", "backend", "sh", "-c", "touch /app/artifacts/ro_probe_t4", check=False
    )
    assert ro_probe.returncode != 0, "backend /app/artifacts must remain read-only (:ro)"

    client.configure_groq(project_id)
    src = client.create_source(project_id, CALC_SOURCE_V1)
    client.approve_prompts(project_id, strategies=("L1", "L2"))
    _, snap = client.create_experiment_and_freeze(
        project_id,
        name=f"S5 Cleanup {uuid.uuid4().hex[:6]}",
        source_id=src["source_id"],
        source_revision=src["revision"],
        function_names=["add"],
        strategies=("L1", "L2"),
    )
    job, runs = client.start_generation_and_wait(project_id, snap["id"])
    assert len(runs) == 2
    by_strat = {r["strategy"]: r for r in runs}
    run_a = by_strat["L1"]
    run_b = by_strat["L2"]
    client.evaluate_run(project_id, run_a["id"], {})
    client.evaluate_run(project_id, run_b["id"], {})

    path_a = f"/app/artifacts/{project_id}/{job['id']}/{run_a['id']}.py"
    path_b = f"/app/artifacts/{project_id}/{job['id']}/{run_b['id']}.py"
    assert _worker_file_exists(run_compose, path_a)
    assert _worker_file_exists(run_compose, path_b)

    orphan_path = _create_worker_orphan_file(run_compose, project_id, "orphan_t4/extra.py")

    # dry_run=true detects orphan without queuing/deleting
    dry = client.cleanup_orphans(project_id, dry_run=True)
    assert dry["dry_run"] is True
    assert dry["queued_count"] == 0
    assert any("extra.py" in f for f in dry["orphan_files"])
    assert _worker_file_exists(run_compose, orphan_path)

    # Already-deleted physical file before delete_run succeeds idempotently
    run_compose("exec", "-T", "worker", "rm", "-f", path_a)
    assert not _worker_file_exists(run_compose, path_a)
    client.delete_run(project_id, run_a["id"])
    assert [r["id"] for r in client.get_report_results(project_id)["runs"]] == [run_b["id"]]

    # Worker outage durability: stop worker -> delete run_b -> file remains (read via :ro backend) -> start worker -> deleted
    worker_stopped = False
    try:
        run_compose("stop", "worker")
        worker_stopped = True
        client.delete_run(project_id, run_b["id"])
        assert client.get_report_results(project_id)["runs"] == []
        assert _backend_file_exists(run_compose, path_b)
    finally:
        if worker_stopped:
            run_compose("start", "worker")

    _poll_worker_file_absent(run_compose, path_b, timeout=30.0)

    live_cleanup = client.cleanup_orphans(project_id, dry_run=False)
    assert live_cleanup["dry_run"] is False
    assert live_cleanup["queued_count"] >= 1
    _poll_worker_file_absent(run_compose, orphan_path, timeout=25.0)

    integrity = client.get_integrity(project_id)
    assert integrity["ok"] is True

    _, history_count = _get_report_history(client, project_id)
    assert history_count == 0
    for filename in ("results.csv", "strategy-comparison.csv"):
        response = client.request(
            "GET",
            f"/api/v1/projects/{project_id}/reports/exports/{filename}",
            expected_status=422,
        )
        detail = response.json()["detail"]
        assert detail["code"] == "INPUT_INVALID"
        assert detail["message"] == "No matching report rows available to export"


@pytest.mark.tier4
@pytest.mark.be01
@pytest.mark.fe05
@pytest.mark.fe02
def test_t4_s6_malformed_dataset_rejection_recovery_and_pipeline_completion(
    client: E2EClient,
    project: dict[str, Any],
) -> None:
    """S6: Reject lone surrogates, raw NaN, invalid UTF-8 CSV with 0 DB commit -> recover with valid Vietnamese CSV."""
    project_id = project["id"]
    client.configure_groq(project_id)
    src = client.create_source(project_id, CALC_SOURCE_V1)

    # 1. Top-level lone surrogate JSON
    surrogate_payload = json.dumps(
        {
            "rows": [
                {
                    "row_number": 2,
                    "task_id": "S6-SURR",
                    "task_title": "Bad \ud800",
                    "function_name": "add",
                }
            ]
        },
        ensure_ascii=True,
    ).encode("utf-8")
    r_surrogate = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/datasets",
        content=surrogate_payload,
        headers={"Content-Type": "application/json"},
    )
    assert r_surrogate.status_code == 422
    assert r_surrogate.json()["detail"]["code"] == "CSV_SCHEMA"

    # 2. Raw non-finite NaN JSON body
    r_nan = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/datasets",
        content=(
            b'{"rows": [{"row_number": 2, "task_id": "S6-NAN", '
            b'"function_name": "add", "expected_output": NaN}]}'
        ),
        headers={"Content-Type": "application/json"},
    )
    assert r_nan.status_code == 422
    assert r_nan.json()["detail"]["code"] == "CSV_SCHEMA"

    # 3. Non-UTF-8 CSV bytes
    r_bytes = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/datasets/import",
        params={"mapping": '{"function_name": "function_name", "task_id": "task_id"}'},
        content=b"task_id,function_name\nS6-RAW,add\xed\xa0\x80\n",
        headers={"Content-Type": "text/csv"},
    )
    assert r_bytes.status_code == 422
    assert r_bytes.json()["detail"]["code"] == "CSV_SCHEMA"
    assert _list_datasets(client, project_id) == []

    # 4. Mixed valid Vietnamese/emoji row + nested NaN row -> row 2 valid, row 3 invalid
    csv_mixed = (
        "task_id,task_title,function_name,input_data,expected_output\n"
        'S6-GOOD,"Kiểm_thử_🌟",add,"{""a"": 10, ""b"": 5}",15\n'
        'S6-BAD,"Bad Nested NaN",add,"{""a"": NaN}",0\n'
    ).encode("utf-8")
    imported = client.import_dataset_csv(
        project_id,
        csv_mixed,
        mapping={
            "task_id": "task_id",
            "task_title": "task_title",
            "function_name": "function_name",
            "input_data": "input_data",
            "expected_output": "expected_output",
        },
        reference_source_id=src["source_id"],
        reference_revision=src["revision"],
    )
    rows_by_num = {r["row_number"]: r for r in imported["rows"]}
    assert rows_by_num[2]["status"] == "valid"
    assert rows_by_num[3]["status"] == "invalid"

    bad_sel = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/datasets/{imported['dataset_id']}/selection",
        json={"row_numbers": [2, 3]},
    )
    assert bad_sel.status_code == 422
    assert bad_sel.json()["detail"]["code"] == "CSV_ROW_INVALID"

    recovered = client.select_dataset_rows(project_id, imported["dataset_id"], [2])
    assert recovered["selected_rows"] == [2]

    # 5. Complete pipeline on recovered dataset
    client.approve_prompts(project_id, strategies=("L1", "L2"))
    _, snap = client.create_experiment_and_freeze(
        project_id,
        name=f"S6 Recovered {uuid.uuid4().hex[:6]}",
        source_id=src["source_id"],
        source_revision=src["revision"],
        function_names=["add"],
        dataset_id=recovered["dataset_id"],
        dataset_revision=recovered["revision"],
        selected_rows=[2],
        strategies=("L1", "L2"),
    )
    _, runs = client.start_generation_and_wait(project_id, snap["id"])
    for run in runs:
        client.evaluate_run(project_id, run["id"], {})

    execution = client.trigger_execution_and_wait(
        project_id, generation_run_id=runs[0]["id"], suite_name="S6 Recovered Exec"
    )
    assert execution["status"] == "BLOCKED"
    assert execution["dataset_sha256"] == snap["dataset_sha256"]

    summary = client.get_strategy_summary(project_id, snapshot_id=snap["id"])
    assert summary["groups"][0]["status"] == "COMPARABLE"
