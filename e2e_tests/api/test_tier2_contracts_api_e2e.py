"""Tier 2 boundary, negative, and fault-case API E2E tests for M3 contracts (FE-05, FE-06, FE-02)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from helpers.client import DEFAULT_SYSTEM_TEMPLATE, DEFAULT_USER_TEMPLATE, E2EClient

ADD_SOURCE_V1 = "def add(a: int, b: int) -> int:\n    return a + b\n"
ADD_SOURCE_V2 = "def add(a: int, b: int) -> int:\n    return (a + b) + 0\n"


def _seed_source_and_dataset(client: E2EClient, project_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    client.configure_groq(project_id)
    source = client.create_source(project_id, ADD_SOURCE_V1)
    dataset = client.create_dataset(
        project_id,
        rows=[
            {
                "row_number": 2,
                "task_id": f"T2A-{uuid.uuid4().hex[:6]}",
                "function_name": "add",
                "input_data": '{"a": 2, "b": 3}',
                "expected_output": "5",
            },
            {
                "row_number": 3,
                "task_id": f"T2B-{uuid.uuid4().hex[:6]}",
                "function_name": "add",
                "input_data": '{"a": 4, "b": 5}',
                "expected_output": "9",
            },
        ],
        select_rows=[2, 3],
        reference_source_id=source["source_id"],
        reference_revision=source["revision"],
    )
    return source, dataset


def _seed_single_completed_run(client: E2EClient, project_id: str) -> dict[str, Any]:
    source, dataset = _seed_source_and_dataset(client, project_id)
    client.approve_prompts(project_id, strategies=("L1",))
    _, snapshot = client.create_experiment_and_freeze(
        project_id,
        name=f"Single Run {uuid.uuid4().hex[:6]}",
        source_id=source["source_id"],
        source_revision=1,
        function_names=["add"],
        dataset_id=dataset["dataset_id"],
        dataset_revision=dataset["revision"],
        selected_rows=[2, 3],
        strategies=("L1",),
    )
    job, runs = client.start_generation_and_wait(project_id, snapshot["id"])
    assert job["status"] == "COMPLETED"
    assert len(runs) == 1
    assert runs[0]["status"] == "COMPLETED"
    return runs[0]


@pytest.mark.tier2
@pytest.mark.fe05
def test_fe05_reject_ineligible_syntax_error_and_nocall_generation_runs(
    client: E2EClient, project: dict
) -> None:
    """Invalid syntax and missing target calls fail generation before execution."""
    project_id = project["id"]
    source, dataset = _seed_source_and_dataset(client, project_id)

    v1 = client.create_prompt_version(
        project_id,
        "L1",
        system_template=DEFAULT_SYSTEM_TEMPLATE,
        user_template=f"[MOCK:SYNTAX_ERROR]\n{DEFAULT_USER_TEMPLATE}",
    )
    client.approve_prompt_version(project_id, "L1", v1["version"])

    v2 = client.create_prompt_version(
        project_id,
        "L2",
        system_template=DEFAULT_SYSTEM_TEMPLATE,
        user_template=f"[MOCK:NO_CALL]\n{DEFAULT_USER_TEMPLATE}",
    )
    client.approve_prompt_version(project_id, "L2", v2["version"])

    _, snapshot = client.create_experiment_and_freeze(
        project_id,
        name=f"Ineligible Runs {uuid.uuid4().hex[:6]}",
        source_id=source["source_id"],
        source_revision=1,
        function_names=["add"],
        dataset_id=dataset["dataset_id"],
        dataset_revision=dataset["revision"],
        selected_rows=[2, 3],
        strategies=("L1", "L2"),
    )
    job, runs = client.start_generation_and_wait(project_id, snapshot["id"])
    assert job["status"] == "FAILED"
    assert len(runs) == 2
    by_strategy = {r["strategy"]: r for r in runs}
    for strategy, error_stage, failed_stage in (
        ("L1", "syntax", "syntax_valid"),
        ("L2", "target_link", "target_linked"),
    ):
        run = by_strategy[strategy]
        assert run["status"] == "FAILED"
        assert run["artifact_eligible"] is False
        assert run["error"]["code"] == "ARTIFACT_INVALID"
        assert run["error"]["stage"] == error_stage
        assert run["validation_failed_stage"] == failed_stage
        bad_run_id = run["id"]
        artifact = client.get_run_artifacts(project_id, bad_run_id)
        assert artifact["status"] == "FAILED"
        assert artifact["error"]["code"] == "ARTIFACT_INVALID"
        validation = artifact["validation"]
        assert validation["failed_stage"] == failed_stage
        assert validation["stages"][failed_stage] == "FAILED"
        assert validation["reason"]
        assert validation["eligible"] is False

        resp = client.request(
            "POST",
            f"/api/v1/projects/{project_id}/executions",
            json={"suite_name": "Ineligible Check", "generation_run_id": bad_run_id},
            expected_status=422,
        )
        detail = resp.json()["detail"]
        assert detail["code"] == "INPUT_INVALID"
        assert "generation_run_id" in detail.get("fields", {})


@pytest.mark.tier2
@pytest.mark.fe05
def test_fe05_reject_non_completed_failed_and_unknown_generation_runs(
    client: E2EClient, project: dict
) -> None:
    """FAILED generation runs return 422 INPUT_INVALID and unknown/foreign generation_run_id returns 404."""
    project_id = project["id"]
    source, dataset = _seed_source_and_dataset(client, project_id)
    v1 = client.create_prompt_version(
        project_id,
        "L1",
        system_template=DEFAULT_SYSTEM_TEMPLATE,
        user_template=f"[MOCK:HTTP_429]\n{DEFAULT_USER_TEMPLATE}",
    )
    client.approve_prompt_version(project_id, "L1", v1["version"])

    _, snapshot = client.create_experiment_and_freeze(
        project_id,
        name=f"Failed Run {uuid.uuid4().hex[:6]}",
        source_id=source["source_id"],
        source_revision=1,
        function_names=["add"],
        dataset_id=dataset["dataset_id"],
        dataset_revision=dataset["revision"],
        selected_rows=[2, 3],
        strategies=("L1",),
    )
    job, runs = client.start_generation_and_wait(project_id, snapshot["id"], timeout=45.0)
    assert job["status"] == "FAILED"
    assert len(runs) == 1
    failed_run = runs[0]
    assert failed_run["status"] == "FAILED"

    fail_resp = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/executions",
        json={"suite_name": "Failed Run Check", "generation_run_id": failed_run["id"]},
        expected_status=422,
    )
    assert fail_resp.json()["detail"]["code"] == "INPUT_INVALID"
    assert "generation_run_id" in fail_resp.json()["detail"].get("fields", {})

    missing_resp = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/executions",
        json={"suite_name": "Unknown Run Check", "generation_run_id": str(uuid.uuid4())},
        expected_status=404,
    )
    assert missing_resp.json()["detail"]["code"] == "NOT_FOUND"

    other_proj = client.create_project(name=f"Other Proj {uuid.uuid4().hex[:6]}")
    foreign_resp = client.request(
        "POST",
        f"/api/v1/projects/{other_proj['id']}/executions",
        json={"suite_name": "Foreign Run Check", "generation_run_id": failed_run["id"]},
        expected_status=404,
    )
    assert foreign_resp.json()["detail"]["code"] == "NOT_FOUND"


@pytest.mark.tier2
@pytest.mark.fe05
def test_fe05_reject_foreign_or_unknown_override_source_and_dataset(
    client: E2EClient, project: dict
) -> None:
    """Explicit override with foreign-project or unknown source_id/dataset_id returns 404 NOT_FOUND."""
    project_a = project["id"]
    run_a = _seed_single_completed_run(client, project_a)

    project_b = client.create_project(name=f"Proj B {uuid.uuid4().hex[:6]}")["id"]
    foreign_src, foreign_ds = _seed_source_and_dataset(client, project_b)

    for payload in (
        {
            "suite_name": "Foreign Source",
            "generation_run_id": run_a["id"],
            "source_id": foreign_src["source_id"],
        },
        {
            "suite_name": "Foreign Dataset",
            "generation_run_id": run_a["id"],
            "dataset_id": foreign_ds["dataset_id"],
        },
        {
            "suite_name": "Unknown Source",
            "generation_run_id": run_a["id"],
            "source_id": str(uuid.uuid4()),
        },
        {
            "suite_name": "Unknown Dataset",
            "generation_run_id": run_a["id"],
            "dataset_id": str(uuid.uuid4()),
        },
    ):
        resp = client.request(
            "POST",
            f"/api/v1/projects/{project_a}/executions",
            json=payload,
            expected_status=404,
        )
        assert resp.json()["detail"]["code"] == "NOT_FOUND"


@pytest.mark.tier2
@pytest.mark.fe06
def test_fe06_execution_id_mismatch_returns_404_and_foreign_evaluate_rejected(
    client: E2EClient, project: dict
) -> None:
    """Mismatched execution_id on GET returns 404; evaluating with another run's execution_id returns 422."""
    project_id = project["id"]
    source, dataset = _seed_source_and_dataset(client, project_id)
    client.approve_prompts(project_id, strategies=("L1", "L2"))
    _, snapshot = client.create_experiment_and_freeze(
        project_id,
        name=f"Isolation Check {uuid.uuid4().hex[:6]}",
        source_id=source["source_id"],
        source_revision=1,
        function_names=["add"],
        dataset_id=dataset["dataset_id"],
        dataset_revision=dataset["revision"],
        selected_rows=[2, 3],
        strategies=("L1", "L2"),
    )
    _, runs = client.start_generation_and_wait(project_id, snapshot["id"])
    by_strategy = {r["strategy"]: r for r in runs}
    run1 = by_strategy["L1"]
    run2 = by_strategy["L2"]

    exec1 = client.trigger_execution_and_wait(project_id, generation_run_id=run1["id"], suite_name="E1")
    exec2 = client.trigger_execution_and_wait(project_id, generation_run_id=run1["id"], suite_name="E2")
    exec3 = client.trigger_execution_and_wait(project_id, generation_run_id=run2["id"], suite_name="E3")

    client.evaluate_run(project_id, run1["id"], payload={"execution_id": exec1["id"]})

    # Querying run1 with exec2 must return 404 (prevents cross-execution result leakage)
    mismatch = client.request(
        "GET",
        f"/api/v1/projects/{project_id}/evaluations/runs/{run1['id']}",
        params={"execution_id": exec2["id"]},
        expected_status=404,
    )
    assert mismatch.json()["detail"]["code"] == "NOT_FOUND"

    matched = client.get_run_evaluation(project_id, run1["id"], execution_id=exec1["id"])
    assert matched["execution_id"] == exec1["id"]
    assert matched["evaluation_scope"] == "execution"

    # Evaluating run1 with exec3 (belongs to run2) must reject 422 INPUT_INVALID
    cross_run = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/evaluations/runs/{run1['id']}/evaluate",
        json={"execution_id": exec3["id"]},
        expected_status=422,
    )
    assert cross_run.json()["detail"]["code"] == "INPUT_INVALID"

    # Evaluating run1 with unknown execution UUID must reject 404 NOT_FOUND
    unknown_exec = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/evaluations/runs/{run1['id']}/evaluate",
        json={"execution_id": str(uuid.uuid4())},
        expected_status=404,
    )
    assert unknown_exec.json()["detail"]["code"] == "NOT_FOUND"


@pytest.mark.tier2
@pytest.mark.fe06
def test_fe06_distinct_failed_and_timeout_metric_states_and_invalid_reviews(
    client: E2EClient, project: dict, runner_fault
) -> None:
    """Preserve zero, N/A and distinct runner faults. Reject spoofing and invalid reviews."""
    project_id = project["id"]
    run = _seed_single_completed_run(client, project_id)

    # Spoofed client runtime/mutation payloads on public evaluate endpoint must fail closed with 422
    spoof_resp = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/evaluations/runs/{run['id']}/evaluate",
        json={"run_status": "FAILED"},
        expected_status=422,
    )
    assert spoof_resp.json()["detail"]["code"] == "INPUT_INVALID"

    eval_out = client.evaluate_run(project_id, run["id"])
    by_metric = {rec["metric_name"]: rec for rec in eval_out["metric_records"]}
    assert by_metric["structural_validity"]["state"] == "MEASURED"
    assert by_metric["syntax_validity"]["state"] == "MEASURED"
    assert by_metric["line_coverage"]["state"] == "N/A"
    assert by_metric["line_coverage"]["numeric_value"] is None
    assert by_metric["mutation_score"]["state"] == "N/A"
    assert by_metric["mutation_score"]["numeric_value"] is None
    assert by_metric["line_coverage"]["reason"] == "Untrusted execution is disabled by sandbox security policy"
    unreviewed = by_metric["assertion_quality"]
    assert unreviewed["state"] == "N/A"
    assert unreviewed["numeric_value"] is None
    assert unreviewed["reason"] == "Assertions have not been human-reviewed yet"

    assertions = eval_out["assertion_details"]["assertions"]
    assert assertions
    client.upsert_assertion_reviews(
        project_id,
        run["id"],
        [{"assertion_id": item["id"], "rubric_label": "TRIVIAL"} for item in assertions],
    )
    reviewed = client.evaluate_run(project_id, run["id"])
    zero = next(m for m in reviewed["metric_records"] if m["metric_name"] == "assertion_quality")
    assert zero["state"] == "MEASURED"
    assert zero["numeric_value"] == 0.0
    assert zero["numerator"] == 0 and zero["denominator"] == len(assertions)
    assert zero["reason"] is None

    for status, reason in (
        ("FAILED", "Runner exited without structured results"),
        ("TIMEOUT", "Suite exceeded 60 seconds"),
    ):
        execution_id = runner_fault(run["id"], status)
        scoped = client.evaluate_run(project_id, run["id"], execution_id=execution_id)
        duration = next(m for m in scoped["metric_records"] if m["metric_name"] == "execution_duration")
        assert duration["execution_id"] == execution_id
        assert duration["state"] == status
        assert duration["numeric_value"] is None
        assert duration["reason"] == reason

    for bad_payload in (
        {"reviews": [{"assertion_id": "does-not-exist", "rubric_label": "EFFECTIVE"}]},
        {"reviews": []},
        {"reviews": [{"assertion_id": "   ", "rubric_label": "EFFECTIVE"}]},
        {
            "reviews": [
                {
                    "assertion_id": eval_out["assertion_details"]["assertions"][0]["id"],
                    "rubric_label": "BOGUS",
                }
            ]
        },
    ):
        resp = client.request(
            "PUT",
            f"/api/v1/projects/{project_id}/evaluations/runs/{run['id']}/assertion-reviews",
            json=bad_payload,
            expected_status=422,
        )
        assert resp.status_code == 422


@pytest.mark.tier2
@pytest.mark.fe02
def test_fe02_detect_source_dataset_and_parameter_drift_as_incomparable(
    client: E2EClient, project: dict
) -> None:
    """Snapshots differing in source_sha256, dataset_sha256, or frozen_parameters yield INCOMPARABLE."""
    project_id = project["id"]
    source_v1, dataset_v1 = _seed_source_and_dataset(client, project_id)
    client.approve_prompts(project_id, strategies=("L1", "L2"))
    base_params = {"temperature": 0.0, "max_tokens": 512, "top_p": 1.0, "timeout_seconds": 10.0}

    def _freeze_and_eval(
        label: str,
        *,
        src_rev: int,
        ds_rev: int,
        sel_rows: list[int],
        params: dict[str, Any],
    ) -> dict[str, Any]:
        _, snap = client.create_experiment_and_freeze(
            project_id,
            name=f"{label} {uuid.uuid4().hex[:5]}",
            source_id=source_v1["source_id"],
            source_revision=src_rev,
            function_names=["add"],
            dataset_id=dataset_v1["dataset_id"],
            dataset_revision=ds_rev,
            selected_rows=sel_rows,
            strategies=("L1", "L2"),
            parameters=params,
        )
        _, runs = client.start_generation_and_wait(project_id, snap["id"])
        for run in runs:
            client.evaluate_run(project_id, run["id"])
        return snap

    snap1 = _freeze_and_eval(
        "Base",
        src_rev=1,
        ds_rev=dataset_v1["revision"],
        sel_rows=[2, 3],
        params=base_params,
    )

    source_v2 = client.create_source_version(project_id, source_v1["source_id"], ADD_SOURCE_V2)
    assert source_v2["revision"] == 2
    snap2_src = _freeze_and_eval(
        "SrcDrift",
        src_rev=2,
        ds_rev=dataset_v1["revision"],
        sel_rows=[2, 3],
        params=base_params,
    )

    dataset_v2 = client.select_dataset_rows(project_id, dataset_v1["dataset_id"], [2])
    assert dataset_v2["revision"] > dataset_v1["revision"]
    snap3_ds = _freeze_and_eval(
        "DsDrift",
        src_rev=1,
        ds_rev=dataset_v2["revision"],
        sel_rows=[2],
        params=base_params,
    )

    alt_params = {"temperature": 0.4, "max_tokens": 512, "top_p": 1.0, "timeout_seconds": 10.0}
    snap4_param = _freeze_and_eval(
        "ParamDrift",
        src_rev=1,
        ds_rev=dataset_v1["revision"],
        sel_rows=[2, 3],
        params=alt_params,
    )

    for drifted_snap in (snap2_src, snap3_ds, snap4_param):
        summary = client.get_strategy_summary(
            project_id, snapshot_ids=[snap1["id"], drifted_snap["id"]]
        )
        assert len(summary["provenance_conditions"]) == 2
        assert len(summary["groups"]) == 1
        group = summary["groups"][0]
        assert group["status"] == "INCOMPARABLE"
        for strat in group["strategies"]:
            for cell in strat["metrics"]:
                assert cell["mean"] is None
                assert cell["min"] is None
                assert cell["max"] is None
                assert cell["pooled_value"] is None


@pytest.mark.tier2
@pytest.mark.fe02
def test_fe02_missing_provenance_dataset_yields_insufficient_evidence_never_comparable(
    client: E2EClient, project: dict
) -> None:
    """Snapshot without dataset_id produces missing dataset_sha256 -> INSUFFICIENT_EVIDENCE (never COMPARABLE)."""
    project_id = project["id"]
    client.configure_groq(project_id)
    source = client.create_source(project_id, ADD_SOURCE_V1)
    client.approve_prompts(project_id, strategies=("L1", "L2"))

    _, snapshot = client.create_experiment_and_freeze(
        project_id,
        name=f"Missing Dataset {uuid.uuid4().hex[:6]}",
        source_id=source["source_id"],
        source_revision=1,
        function_names=["add"],
        dataset_id=None,
        dataset_revision=None,
        selected_rows=None,
        strategies=("L1", "L2"),
    )
    _, runs = client.start_generation_and_wait(project_id, snapshot["id"])
    assert len(runs) == 2
    for run in runs:
        client.evaluate_run(project_id, run["id"])

    summary = client.get_strategy_summary(project_id, snapshot_id=snapshot["id"])
    assert "dataset_sha256" in summary["missing_provenance_fields"]
    assert len(summary["groups"]) == 1
    group = summary["groups"][0]
    assert group["status"] == "INSUFFICIENT_EVIDENCE"
    assert "dataset_sha256" in group["missing_provenance_fields"]
    for strat in group["strategies"]:
        for cell in strat["metrics"]:
            assert cell["mean"] is None
            assert cell["pooled_value"] is None


@pytest.mark.tier2
@pytest.mark.fe02
def test_fe02_strategy_summary_query_validation_and_unknown_ids(
    client: E2EClient, project: dict
) -> None:
    """Unknown/foreign snapshot_id, experiment_id, or snapshot_ids return 404; empty snapshot_ids= returns 422."""
    project_id = project["id"]
    source, dataset = _seed_source_and_dataset(client, project_id)
    client.approve_prompts(project_id, strategies=("L1",))
    _, valid_snap = client.create_experiment_and_freeze(
        project_id,
        name=f"Valid Snap {uuid.uuid4().hex[:6]}",
        source_id=source["source_id"],
        source_revision=1,
        function_names=["add"],
        dataset_id=dataset["dataset_id"],
        dataset_revision=dataset["revision"],
        selected_rows=[2, 3],
        strategies=("L1",),
    )

    other_proj = client.create_project(name=f"Foreign Proj {uuid.uuid4().hex[:6]}")
    other_src, other_ds = _seed_source_and_dataset(client, other_proj["id"])
    client.approve_prompts(other_proj["id"], strategies=("L1",))
    other_exp, other_snap = client.create_experiment_and_freeze(
        other_proj["id"],
        name=f"Other Exp {uuid.uuid4().hex[:6]}",
        source_id=other_src["source_id"],
        source_revision=1,
        function_names=["add"],
        dataset_id=other_ds["dataset_id"],
        dataset_revision=other_ds["revision"],
        selected_rows=[2, 3],
        strategies=("L1",),
    )

    for params in (
        {"snapshot_id": str(uuid.uuid4())},
        {"experiment_id": str(uuid.uuid4())},
        {"snapshot_ids": [valid_snap["id"], str(uuid.uuid4())]},
        {"experiment_id": other_exp["id"]},
        {"snapshot_id": other_snap["id"]},
    ):
        resp = client.request(
            "GET",
            f"/api/v1/projects/{project_id}/reports/strategy-summary",
            params=params,
            expected_status=404,
        )
        assert resp.json()["detail"]["code"] == "NOT_FOUND"

    bad_empty = client.request(
        "GET",
        f"/api/v1/projects/{project_id}/reports/strategy-summary?snapshot_ids=",
        expected_status=422,
    )
    assert bad_empty.status_code == 422
