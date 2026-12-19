"""Tier 1 happy-path API E2E tests for M3 backend contracts (FE-05, FE-06, FE-02)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from helpers.client import E2EClient

ADD_SOURCE_V1 = "def add(a: int, b: int) -> int:\n    return a + b\n"
ADD_SOURCE_V2 = "def add(a: int, b: int) -> int:\n    return (a + b) * 1\n"
MULTI_FN_SOURCE = (
    "def add(a: int, b: int) -> int:\n"
    "    return a + b\n\n"
    "def sub(a: int, b: int) -> int:\n"
    "    return a - b\n"
)


def _seed_source_and_dataset(client: E2EClient, project_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    client.configure_groq(project_id)
    source = client.create_source(project_id, ADD_SOURCE_V1)
    dataset = client.create_dataset(
        project_id,
        rows=[
            {
                "row_number": 2,
                "task_id": f"T1-{uuid.uuid4().hex[:6]}",
                "function_name": "add",
                "input_data": '{"a": 2, "b": 3}',
                "expected_output": "5",
            },
            {
                "row_number": 3,
                "task_id": f"T1B-{uuid.uuid4().hex[:6]}",
                "function_name": "add",
                "input_data": '{"a": 0, "b": 0}',
                "expected_output": "0",
            },
        ],
        select_rows=[2, 3],
        reference_source_id=source["source_id"],
        reference_revision=source["revision"],
    )
    return source, dataset


@pytest.mark.tier1
@pytest.mark.fe05
def test_fe05_select_older_eligible_generation_run_and_sandbox_blocked(
    client: E2EClient, project: dict
) -> None:
    """Selecting an older eligible generation run binds execution to its exact ID/artifact and keeps sandbox BLOCKED."""
    project_id = project["id"]
    client.configure_groq(project_id)
    source = client.create_source(project_id, MULTI_FN_SOURCE)
    dataset = client.create_dataset(
        project_id,
        rows=[
            {
                "row_number": 2,
                "task_id": f"T1A-{uuid.uuid4().hex[:6]}",
                "function_name": "add",
                "input_data": '{"a": 2, "b": 3}',
                "expected_output": "5",
            },
            {
                "row_number": 3,
                "task_id": f"T1B-{uuid.uuid4().hex[:6]}",
                "function_name": "sub",
                "input_data": '{"a": 5, "b": 2}',
                "expected_output": "3",
            },
        ],
        select_rows=[2, 3],
        reference_source_id=source["source_id"],
        reference_revision=source["revision"],
    )
    client.approve_prompts(project_id, strategies=("L1",))

    _, snap_a = client.create_experiment_and_freeze(
        project_id,
        name=f"Older Run Exp {uuid.uuid4().hex[:6]}",
        source_id=source["source_id"],
        source_revision=source["revision"],
        function_names=["add"],
        dataset_id=dataset["dataset_id"],
        dataset_revision=dataset["revision"],
        selected_rows=[2],
        strategies=("L1",),
    )
    job_a, runs_a = client.start_generation_and_wait(project_id, snap_a["id"])
    assert job_a["status"] == "COMPLETED"
    run1 = runs_a[0]
    assert run1["status"] == "COMPLETED"
    assert run1["artifact_eligible"] is True

    _, snap_b = client.create_experiment_and_freeze(
        project_id,
        name=f"Newer Run Exp {uuid.uuid4().hex[:6]}",
        source_id=source["source_id"],
        source_revision=source["revision"],
        function_names=["sub"],
        dataset_id=dataset["dataset_id"],
        dataset_revision=dataset["revision"],
        selected_rows=[3],
        strategies=("L1",),
    )
    job_b, runs_b = client.start_generation_and_wait(project_id, snap_b["id"])
    assert job_b["status"] == "COMPLETED"
    run2 = runs_b[0]
    assert run2["id"] != run1["id"]
    assert run1["artifact_sha256"] != run2["artifact_sha256"]

    execution = client.trigger_execution_and_wait(
        project_id,
        generation_run_id=run1["id"],
        suite_name="Select Older Artifact",
    )
    assert execution["generation_run_id"] == run1["id"]
    assert execution["artifact_sha256"] == run1["artifact_sha256"]
    assert execution["artifact_sha256"] != run2["artifact_sha256"]
    assert execution["status"] == "BLOCKED"
    assert (execution.get("error") or {}).get("code") == "SANDBOX_DISABLED"
    assert execution["metrics"] is None


@pytest.mark.tier1
@pytest.mark.fe05
def test_fe05_default_execution_preserves_frozen_snapshot_after_rev2_drift(
    client: E2EClient, project: dict
) -> None:
    """Default execution (source_id=None, dataset_id=None) preserves frozen rev-1 hashes after rev-2 drift."""
    project_id = project["id"]
    source_v1, dataset_v1 = _seed_source_and_dataset(client, project_id)
    sha1_src = source_v1["sha256"]
    sha1_ds = dataset_v1["sha256"]

    client.approve_prompts(project_id, strategies=("L1",))
    _, snapshot = client.create_experiment_and_freeze(
        project_id,
        name=f"Snapshot Immutability {uuid.uuid4().hex[:6]}",
        source_id=source_v1["source_id"],
        source_revision=1,
        function_names=["add"],
        dataset_id=dataset_v1["dataset_id"],
        dataset_revision=dataset_v1["revision"],
        selected_rows=[2, 3],
        strategies=("L1",),
    )
    _, runs = client.start_generation_and_wait(project_id, snapshot["id"])
    run1 = runs[0]

    # Mutate both source and dataset to newer revisions after freeze
    source_v2 = client.create_source_version(project_id, source_v1["source_id"], ADD_SOURCE_V2)
    dataset_v2 = client.select_dataset_rows(project_id, dataset_v1["dataset_id"], [2])
    assert source_v2["revision"] == 2
    assert source_v2["sha256"] != sha1_src
    assert dataset_v2["revision"] > dataset_v1["revision"]
    assert dataset_v2["sha256"] != sha1_ds

    execution = client.trigger_execution_and_wait(
        project_id,
        generation_run_id=run1["id"],
        source_id=None,
        dataset_id=None,
        suite_name="Frozen Snapshot Default",
    )
    assert execution["generation_run_id"] == run1["id"]
    assert execution["source_id"] == source_v1["source_id"]
    assert execution["source_sha256"] == sha1_src
    assert execution["dataset_id"] == dataset_v1["dataset_id"]
    assert execution["dataset_sha256"] == sha1_ds
    assert execution["status"] == "BLOCKED"


@pytest.mark.tier1
@pytest.mark.fe05
def test_fe05_explicit_rev2_overrides_cannot_change_frozen_hashes(
    client: E2EClient, project: dict
) -> None:
    """Matching IDs pin the frozen revisions. Explicit revision drift is rejected independently."""
    project_id = project["id"]
    source_v1, dataset_v1 = _seed_source_and_dataset(client, project_id)
    client.approve_prompts(project_id, strategies=("L1",))
    _, snapshot = client.create_experiment_and_freeze(
        project_id,
        name=f"Override Rev2 {uuid.uuid4().hex[:6]}",
        source_id=source_v1["source_id"],
        source_revision=1,
        function_names=["add"],
        dataset_id=dataset_v1["dataset_id"],
        dataset_revision=dataset_v1["revision"],
        selected_rows=[2, 3],
        strategies=("L1",),
    )
    _, runs = client.start_generation_and_wait(project_id, snapshot["id"])
    run1 = runs[0]

    source_v2 = client.create_source_version(project_id, source_v1["source_id"], ADD_SOURCE_V2)
    dataset_v2 = client.select_dataset_rows(project_id, dataset_v1["dataset_id"], [2])

    assert source_v2["revision"] == 2
    assert dataset_v2["revision"] > dataset_v1["revision"]
    assert source_v2["sha256"] != source_v1["sha256"] == snapshot["source_sha256"]
    assert dataset_v2["sha256"] != dataset_v1["sha256"] == snapshot["dataset_sha256"]

    for field, revision in (
        ("source_revision", source_v2["revision"]),
        ("dataset_revision", dataset_v2["revision"]),
    ):
        response = client.request(
            "POST",
            f"/api/v1/projects/{project_id}/executions",
            json={
                "generation_run_id": run1["id"],
                "source_id": source_v1["source_id"],
                "dataset_id": dataset_v1["dataset_id"],
                field: revision,
            },
            expected_status=409,
        )
        assert response.json()["detail"]["code"] == "SNAPSHOT_IMMUTABLE"
        assert field in response.json()["detail"]["fields"]

    frozen = client.request(
        "GET",
        f"/api/v1/projects/{project_id}/experiments/{snapshot['experiment_id']}/snapshots/{snapshot['id']}",
        expected_status=200,
    ).json()
    assert frozen["snapshot_sha256"] == snapshot["snapshot_sha256"]
    assert frozen["source_sha256"] == source_v1["sha256"]
    assert frozen["dataset_sha256"] == dataset_v1["sha256"]
    execution = client.trigger_execution_and_wait(
        project_id,
        generation_run_id=run1["id"],
        source_id=source_v1["source_id"],
        dataset_id=dataset_v1["dataset_id"],
        suite_name="Explicit IDs After Revision Drift",
    )
    assert execution["source_sha256"] == frozen["source_sha256"]
    assert execution["dataset_sha256"] == frozen["dataset_sha256"]
    assert execution["status"] == "BLOCKED"
    assert execution["error"]["code"] == "SANDBOX_DISABLED"


@pytest.mark.tier1
@pytest.mark.fe06
def test_fe06_execution_scoped_evaluate_and_get_with_metric_states(
    client: E2EClient, project: dict
) -> None:
    """Execution-scoped evaluate + GET returns execution_scope='execution' and distinct MEASURED(0.0) vs N/A."""
    project_id = project["id"]
    source, dataset = _seed_source_and_dataset(client, project_id)
    client.approve_prompts(project_id, strategies=("L1",))
    _, snapshot = client.create_experiment_and_freeze(
        project_id,
        name=f"Eval Scoped {uuid.uuid4().hex[:6]}",
        source_id=source["source_id"],
        source_revision=1,
        function_names=["add"],
        dataset_id=dataset["dataset_id"],
        dataset_revision=dataset["revision"],
        selected_rows=[2, 3],
        strategies=("L1",),
    )
    _, runs = client.start_generation_and_wait(project_id, snapshot["id"])
    run = runs[0]
    exec1 = client.trigger_execution_and_wait(project_id, generation_run_id=run["id"])

    # Public HTTP anti-spoofing rejects client-supplied coverage_trace with 422 INPUT_INVALID
    spoof_resp = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/evaluations/runs/{run['id']}/evaluate",
        json={"execution_id": exec1["id"], "coverage_trace": {"covered_lines": 0, "total_lines": 2}},
        expected_status=422,
    )
    assert spoof_resp.json()["detail"]["code"] == "INPUT_INVALID"

    eval_out = client.evaluate_run(
        project_id,
        run["id"],
        payload={"execution_id": exec1["id"]},
    )
    assert eval_out["execution_id"] == exec1["id"]
    assert eval_out["evaluation_scope"] == "execution"

    # Submit TRIVIAL rubric reviews across extracted assertions -> numeric 0.0 assertion_quality
    assertion_ids = [a["id"] for a in eval_out["assertion_details"]["assertions"]]
    client.upsert_assertion_reviews(
        project_id,
        run["id"],
        [{"assertion_id": aid, "rubric_label": "TRIVIAL"} for aid in assertion_ids],
    )
    client.evaluate_run(project_id, run["id"], payload={"execution_id": exec1["id"]})

    fetched = client.get_run_evaluation(project_id, run["id"], execution_id=exec1["id"])
    assert fetched["execution_id"] == exec1["id"]
    assert fetched["evaluation_scope"] == "execution"

    by_metric = {rec["metric_name"]: rec for rec in fetched["metric_records"]}
    assert by_metric["structural_validity"]["state"] == "MEASURED"
    assert by_metric["syntax_validity"]["state"] == "MEASURED"
    assert by_metric["syntax_validity"]["numeric_value"] == 100.0
    assert by_metric["assertion_quality"]["state"] == "MEASURED"
    assert by_metric["assertion_quality"]["numeric_value"] == 0.0
    assert by_metric["line_coverage"]["state"] == "N/A"
    assert by_metric["line_coverage"]["numeric_value"] is None
    assert by_metric["mutation_score"]["state"] == "N/A"
    assert by_metric["mutation_score"]["numeric_value"] is None
    assert by_metric["syntax_validity"]["provenance"]["inputs"]["execution_id"] == exec1["id"]


@pytest.mark.tier1
@pytest.mark.fe06
def test_fe06_run_scoped_evaluation_and_assertion_review_persistence(
    client: E2EClient, project: dict
) -> None:
    """Run-scoped evaluation exposes evaluation_scope='run', and assertion reviews persist & upsert cleanly."""
    project_id = project["id"]
    source, dataset = _seed_source_and_dataset(client, project_id)
    client.approve_prompts(project_id, strategies=("L1",))
    _, snapshot = client.create_experiment_and_freeze(
        project_id,
        name=f"Run Scope Review {uuid.uuid4().hex[:6]}",
        source_id=source["source_id"],
        source_revision=1,
        function_names=["add"],
        dataset_id=dataset["dataset_id"],
        dataset_revision=dataset["revision"],
        selected_rows=[2, 3],
        strategies=("L1",),
    )
    _, runs = client.start_generation_and_wait(project_id, snapshot["id"])
    run = runs[0]
    exec1 = client.trigger_execution_and_wait(project_id, generation_run_id=run["id"], suite_name="Exec 1")
    exec2 = client.trigger_execution_and_wait(project_id, generation_run_id=run["id"], suite_name="Exec 2")

    eval_out = client.evaluate_run(project_id, run["id"], payload={})
    assert eval_out["execution_id"] is None
    assert eval_out["evaluation_scope"] == "run"

    for exec_id in (exec1["id"], exec2["id"]):
        scoped = client.get_run_evaluation(project_id, run["id"], execution_id=exec_id)
        assert scoped["execution_id"] is None
        assert scoped["evaluation_scope"] == "run"

    assertions = eval_out["assertion_details"]["assertions"]
    assert len(assertions) >= 1
    assertion_id = assertions[0]["id"]

    saved = client.upsert_assertion_reviews(
        project_id,
        run["id"],
        [{"assertion_id": assertion_id, "rubric_label": "EFFECTIVE", "notes": "Verified via E2E"}],
    )
    assert len(saved["reviews"]) == 1
    assert saved["reviews"][0]["assertion_id"] == assertion_id
    assert saved["reviews"][0]["rubric_label"] == "EFFECTIVE"
    assert saved["reviews"][0]["notes"] == "Verified via E2E"

    listed = client.get_assertion_reviews(project_id, run["id"])
    assert listed["reviews"][0]["rubric_label"] == "EFFECTIVE"

    updated = client.upsert_assertion_reviews(
        project_id,
        run["id"],
        [{"assertion_id": assertion_id, "rubric_label": "WEAK", "notes": "Updated review"}],
    )
    assert len(updated["reviews"]) == 1
    assert updated["reviews"][0]["rubric_label"] == "WEAK"
    assert updated["reviews"][0]["notes"] == "Updated review"


@pytest.mark.tier1
@pytest.mark.fe02
def test_fe02_strategy_summary_comparable_multi_strategy_single_snapshot(
    client: E2EClient, project: dict
) -> None:
    """Single-snapshot L1+L2 evaluation yields COMPARABLE strategy summary with full provenance."""
    project_id = project["id"]
    source, dataset = _seed_source_and_dataset(client, project_id)
    client.approve_prompts(project_id, strategies=("L1", "L2"))

    experiment, snapshot = client.create_experiment_and_freeze(
        project_id,
        name=f"Comparable Single Snap {uuid.uuid4().hex[:6]}",
        source_id=source["source_id"],
        source_revision=1,
        function_names=["add"],
        dataset_id=dataset["dataset_id"],
        dataset_revision=dataset["revision"],
        selected_rows=[2, 3],
        strategies=("L1", "L2"),
    )
    _, runs = client.start_generation_and_wait(project_id, snapshot["id"])
    assert len(runs) == 2
    for run in runs:
        assert run["status"] == "COMPLETED"
        client.evaluate_run(project_id, run["id"])

    by_snap = client.get_strategy_summary(project_id, snapshot_id=snapshot["id"])
    by_exp = client.get_strategy_summary(project_id, experiment_id=experiment["id"])

    for summary in (by_snap, by_exp):
        assert summary["total_runs"] == 2
        assert summary["missing_provenance_fields"] == []
        assert len(summary["provenance_conditions"]) == 1
        cond = summary["provenance_conditions"][0]
        assert cond["snapshot_id"] == snapshot["id"]
        assert cond["source_sha256"] == source["sha256"]
        assert cond["dataset_sha256"] == dataset["sha256"]
        assert cond["dataset_revision"] == dataset["revision"]
        assert cond["frozen_parameters"] is not None
        assert cond["condition_key"]

        assert len(summary["groups"]) == 1
        group = summary["groups"][0]
        assert group["status"] == "COMPARABLE"
        assert group["missing_provenance_fields"] == []
        assert set(group["strategies_with_valid_samples"]) == {"L1", "L2"}
        for row in group["strategies"]:
            cells = {c["metric"]: c for c in row["metrics"]}
            assert cells["structural_validity"]["mean"] == 100.0
            assert cells["syntax_validity"]["mean"] == 100.0
            assert cells["syntax_validity"]["pooled_value"] is not None
            assert cells["assertion_quality"]["mean"] is None


@pytest.mark.tier1
@pytest.mark.fe02
def test_fe02_strategy_summary_multi_snapshot_ids_and_report_results_provenance(
    client: E2EClient, project: dict
) -> None:
    """Multi-snapshot strategy summary compares snapshots via snapshot_ids and experiment_id and exposes ReportRunItemOutput fields."""
    project_id = project["id"]
    source, dataset = _seed_source_and_dataset(client, project_id)
    client.approve_prompts(project_id, strategies=("L1", "L2"))
    params = {"temperature": 0.0, "max_tokens": 512, "top_p": 1.0, "timeout_seconds": 10.0}

    base_config = {
        "source_id": source["source_id"],
        "source_revision": 1,
        "function_names": ["add"],
        "dataset_id": dataset["dataset_id"],
        "dataset_revision": dataset["revision"],
        "selected_rows": [2, 3],
        "models": [{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
        "strategies": ["L1"],
        "repeats": 1,
        "parameters": params,
    }
    experiment = client.create_experiment(
        project_id,
        name=f"MultiSnap Exp {uuid.uuid4().hex[:6]}",
        config=base_config,
    )
    snap1 = client.freeze_snapshot(project_id, experiment["id"])

    client.request(
        "PATCH",
        f"/api/v1/projects/{project_id}/experiments/{experiment['id']}",
        json={"config": {**base_config, "strategies": ["L2"]}},
        expected_status=200,
    )
    snap2 = client.freeze_snapshot(project_id, experiment["id"])
    assert snap1["id"] != snap2["id"]

    for snap_id in (snap1["id"], snap2["id"]):
        _, runs = client.start_generation_and_wait(project_id, snap_id)
        for run in runs:
            client.evaluate_run(project_id, run["id"])

    by_snapshot_ids = client.get_strategy_summary(
        project_id, snapshot_ids=[snap1["id"], snap2["id"]]
    )
    by_experiment_id = client.get_strategy_summary(
        project_id, experiment_id=experiment["id"]
    )

    assert set(by_snapshot_ids["snapshot_ids"]) == {snap1["id"], snap2["id"]}
    assert by_experiment_id["experiment_id"] == experiment["id"]

    for summary in (by_snapshot_ids, by_experiment_id):
        assert summary["total_runs"] == 2
        assert summary["missing_provenance_fields"] == []
        assert len(summary["provenance_conditions"]) == 2
        assert {c["snapshot_id"] for c in summary["provenance_conditions"]} == {
            snap1["id"],
            snap2["id"],
        }
        cond_keys = {c["condition_key"] for c in summary["provenance_conditions"]}
        assert len(cond_keys) == 1
        assert summary["groups"][0]["status"] == "COMPARABLE"
        assert set(summary["groups"][0]["strategies_with_valid_samples"]) == {"L1", "L2"}

    expected_cond_key = by_snapshot_ids["provenance_conditions"][0]["condition_key"]
    expected_frozen_params = by_snapshot_ids["provenance_conditions"][0]["frozen_parameters"]

    results = client.get_report_results(project_id)
    assert results["total_runs"] == 2
    for item in results["runs"]:
        assert item["dataset_revision"] == dataset["revision"]
        assert item["frozen_parameters"] == expected_frozen_params
        for k, v in params.items():
            assert item["frozen_parameters"][k] == v
        assert item["condition_key"] == expected_cond_key
