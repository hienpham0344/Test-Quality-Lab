"""Statement + branch coverage (#53, FR-EVL-003), anti-spoofing, and metric provenance (#57, NFR-REP-001)."""

from __future__ import annotations

import copy
import hashlib
import json
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.modules.evaluation.coverage import (
    line_ranges,
    parse_coverage_report,
    score_branch_coverage,
)
from app.modules.evaluation.eligibility import MetricState
from app.modules.evaluation.provenance import EVALUATOR_VERSION, FORMULAS, UNITS
from app.modules.execution.models import Execution
from app.modules.experiments.models import ExperimentSnapshotRun
from app.modules.generation.models import GenerationJob, GenerationRun
from tests.integration.test_evaluations_api import eval_env  # noqa: F401 — fixture reuse

REPORT = {
    "meta": {"version": "7.8.0", "branch_coverage": True},
    "files": {
        "/workspace/target.py": {
            "executed_lines": [1, 2, 3, 5],
            "missing_lines": [4, 6],
            "missing_branches": [[3, 4], [5, -1]],
            "summary": {
                "num_statements": 6,
                "covered_lines": 4,
                "num_branches": 4,
                "covered_branches": 2,
            },
        },
        "/workspace/test_generated.py": {
            "executed_lines": [1],
            "missing_lines": [],
            "summary": {"num_statements": 1, "covered_lines": 1},
        },
    },
}
CODE = "def test_add():\n    assert add(2, 3) == 5\n"


# ------------------------------------------------------------------ unit


def test_parse_report_keeps_numerators_denominators_and_lines():
    m = parse_coverage_report(REPORT)
    assert (m.statements.covered_lines, m.statements.total_lines) == (4, 6)
    assert m.statements.covered_ranges == ["L1-L3", "L5"] and m.statements.missed_ranges == [
        "L4",
        "L6",
    ]
    assert (m.branches.covered, m.branches.total) == (2, 4)
    assert m.branches.missing_arcs == ["L3->L4", "L5->exit"] and m.branches.partial_lines == [3, 5]
    assert m.tool_version == "7.8.0"


def test_branch_score_states_keep_zero_distinct_from_na_failed_timeout():
    measured = score_branch_coverage("COMPLETED", parse_coverage_report(REPORT))
    assert (measured.state, measured.numeric_value, measured.numerator, measured.denominator) == (
        MetricState.MEASURED,
        50.0,
        2,
        4,
    )

    zero = copy.deepcopy(REPORT)
    zero["files"]["/workspace/target.py"]["summary"]["covered_branches"] = 0
    zero["files"]["/workspace/target.py"]["missing_branches"] = [[3, 4], [3, 5], [5, 6], [5, -1]]
    zero_outcome = score_branch_coverage("COMPLETED", parse_coverage_report(zero))
    assert zero_outcome.state == MetricState.MEASURED and zero_outcome.numeric_value == 0.0

    no_branches = copy.deepcopy(REPORT)
    no_branches["files"]["/workspace/target.py"]["summary"].update(
        num_branches=0, covered_branches=0
    )
    no_branches["files"]["/workspace/target.py"]["missing_branches"] = []
    assert (
        score_branch_coverage("COMPLETED", parse_coverage_report(no_branches)).state
        == MetricState.NOT_APPLICABLE
    )

    statements_only = copy.deepcopy(REPORT)
    for key in ("num_branches", "covered_branches"):
        statements_only["files"]["/workspace/target.py"]["summary"].pop(key)
    assert (
        score_branch_coverage("COMPLETED", parse_coverage_report(statements_only)).state
        == MetricState.NOT_APPLICABLE
    )

    timeout = parse_coverage_report(REPORT, runner_status="TIMEOUT")
    assert score_branch_coverage("COMPLETED", timeout).state == MetricState.TIMEOUT
    assert (
        score_branch_coverage("COMPLETED", parse_coverage_report(REPORT, runner_status="ERROR")).state
        == MetricState.FAILED
    )
    assert score_branch_coverage("TIMEOUT", None).state == MetricState.TIMEOUT
    assert score_branch_coverage("FAILED", None).state == MetricState.FAILED
    disabled = score_branch_coverage("COMPLETED", None)
    assert disabled.state == MetricState.NOT_APPLICABLE and "disabled" in disabled.reason.lower()


@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r.pop("files"),
        lambda r: r["files"].pop("/workspace/target.py"),
        lambda r: r["files"]["/workspace/target.py"]["summary"].update(covered_lines=5),
        lambda r: r["files"]["/workspace/target.py"]["summary"].update(num_statements=9),
        lambda r: r["files"]["/workspace/target.py"]["summary"].update(covered_branches=9),
        lambda r: r["files"]["/workspace/target.py"].update(missing_branches=[[3, 4]]),
        lambda r: r["files"]["/workspace/target.py"].update(executed_lines=[0, 2]),
        lambda r: r["files"]["/workspace/target.py"].update(missing_branches=[[3, "x"], [5, -1]]),
        lambda r: r["files"].update({"/other/target.py": r["files"]["/workspace/target.py"]}),
    ],
)
def test_inconsistent_reports_are_rejected(mutate):
    report = copy.deepcopy(REPORT)
    mutate(report)
    with pytest.raises(ValueError):
        parse_coverage_report(report)


def test_line_ranges():
    assert line_ranges([]) == []
    assert line_ranges([7, 1, 2, 3, 9, 10]) == ["L1-L3", "L7", "L9-L10"]


# ------------------------------------------------------------------ API (trusted internal evidence only)


def _seed_run_and_execution(
    env,
    *,
    code: str = CODE,
    run_status: str = "COMPLETED",
    execution_status: str = "COMPLETED",
    measurement_evidence: dict | None = None,
    duration_ms: int | None = 1250,
    error_info: dict | None = None,
) -> tuple[uuid.UUID, uuid.UUID]:
    now = utcnow()
    run_id = uuid.uuid4()
    exec_id = uuid.uuid4()
    art_sha = hashlib.sha256(code.encode("utf-8")).hexdigest()
    with Session(env["engine"]) as db:
        srun = db.scalar(
            select(ExperimentSnapshotRun)
            .where(ExperimentSnapshotRun.snapshot_id == env["snapshot_id"])
            .order_by(ExperimentSnapshotRun.ordinal.asc())
        )
        assert srun is not None
        job = GenerationJob(
            id=uuid.uuid4(),
            project_id=env["project_id"],
            snapshot_id=env["snapshot_id"],
            request_id=f"req-{run_id}",
            status="COMPLETED",
            created_at=now,
            updated_at=now,
        )
        run = GenerationRun(
            id=run_id,
            job_id=job.id,
            project_id=env["project_id"],
            snapshot_id=env["snapshot_id"],
            snapshot_run_id=srun.id,
            ordinal=1,
            function_name="add",
            provider="groq",
            model="llama-3.3-70b-versatile",
            strategy="L1",
            repeat_index=1,
            status=run_status,
            generated_code=json.dumps({"test_module": code}),
            parsed_code=code,
            artifact_sha256=art_sha,
            created_at=now,
            updated_at=now,
        )
        execution = Execution(
            id=exec_id,
            project_id=env["project_id"],
            generation_run_id=run_id,
            suite_name="Coverage Provenance Suite",
            source_sha256=env["source_sha256"],
            artifact_sha256=art_sha,
            status=execution_status,
            duration_ms=duration_ms,
            measurement_evidence=measurement_evidence,
            error_info=error_info,
            created_at=now,
            updated_at=now,
        )
        # No ORM relationships: flush parents first so FK order holds on SQLite.
        for row in (job, run, execution):
            db.add(row)
            db.flush()
        db.commit()
    return run_id, exec_id


def test_api_persists_all_10_metrics_and_coverage_with_provenance_from_internal_evidence(
    eval_env,  # noqa: F811
):
    art_sha = hashlib.sha256(CODE.encode("utf-8")).hexdigest()
    evidence = {
        "verified": True,
        "source_sha256": eval_env["source_sha256"],
        "artifact_sha256": art_sha,
        "tool_versions": {"pytest": "8.3.5", "sandbox-runner": "1.0.0"},
        "runner": {"status": "COMPLETED", "duration_ms": 1250, "exit_code": 0},
        "collection": {"status": "COMPLETED", "collection_passed": True, "collected_count": 1},
        "runtime": {
            "status": "COMPLETED",
            "passed": 1,
            "failed": 0,
            "error": 0,
            "skipped": 0,
            "timeout": 0,
        },
        "coverage": {"runner_status": "COMPLETED", "report": REPORT},
        "mutation": {
            "runner_status": "COMPLETED",
            "baseline_passed": True,
            "tool_version": "3.3.1",
            "mutants": [
                {
                    "id": "MUT-01",
                    "operator": "AOR",
                    "line": 2,
                    "original": "a + b",
                    "mutated": "a - b",
                    "status": "KILLED",
                    "killed_by": "test_add",
                }
            ],
        },
    }
    run_id, exec_id = _seed_run_and_execution(eval_env, measurement_evidence=evidence)

    res = eval_env["client"].post(
        f"/api/v1/projects/{eval_env['project_id']}/evaluations/runs/{run_id}/evaluate",
        json={"execution_id": str(exec_id)},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    by_name = {m["metric_name"]: m for m in body["metric_records"]}
    assert [m["metric_name"] for m in body["metric_records"]] == [
        "structural_validity",
        "syntax_validity",
        "pytest_collection",
        "runtime_pass_rate",
        "line_coverage",
        "branch_coverage",
        "mutation_score",
        "assertion_quality",
        "execution_duration",
        "generation_success_rate",
    ]
    line, branch = by_name["line_coverage"], by_name["branch_coverage"]
    assert (line["numeric_value"], line["numerator"], line["denominator"]) == (66.67, 4, 6)
    assert (branch["numeric_value"], branch["numerator"], branch["denominator"]) == (50.0, 2, 4)
    assert by_name["pytest_collection"]["numeric_value"] == 100.0
    assert by_name["runtime_pass_rate"]["numeric_value"] == 100.0
    assert by_name["execution_duration"]["numeric_value"] == 1.25
    assert by_name["generation_success_rate"]["numeric_value"] == 100.0
    assert by_name["assertion_quality"]["state"] == "N/A"  # unreviewed until AssertionReview exists
    assert body["coverage_details"]["missing_arcs"] == ["L3->L4", "L5->exit"]
    assert body["coverage_details"]["total_branches"] == 4

    for metric in body["metric_records"]:
        prov = metric["provenance"]
        assert prov["evaluator_version"] == EVALUATOR_VERSION
        assert prov["formula"] == FORMULAS[metric["metric_name"]]
        assert prov["unit"] == UNITS[metric["metric_name"]]
        assert prov["evaluation_key"] == body["evaluation_key"]
        assert prov["inputs"]["source_sha256"] == eval_env["source_sha256"]
        assert prov["inputs"]["run_id"] == str(run_id)
        assert prov["inputs"]["execution_id"] == str(exec_id)
        assert len(prov["inputs"]["generated_code_sha256"]) == 64

    assert by_name["line_coverage"]["provenance"]["tool"] == {
        "name": "coverage.py",
        "version": "7.8.0",
    }
    assert by_name["branch_coverage"]["provenance"]["parameters"] == {
        "report": "coverage-json",
        "branch": True,
    }
    assert by_name["mutation_score"]["provenance"]["tool"] == {"name": "mutmut", "version": "3.3.1"}
    assert by_name["syntax_validity"]["provenance"]["tool"]["name"] == "python-ast"

    fetched = eval_env["client"].get(
        f"/api/v1/projects/{eval_env['project_id']}/evaluations/runs/{run_id}",
        params={"execution_id": str(exec_id)},
    ).json()
    assert {m["metric_name"]: m["provenance"] for m in fetched["metric_records"]} == {
        m["metric_name"]: m["provenance"] for m in body["metric_records"]
    }


def test_na_failed_and_timeout_metrics_still_carry_provenance(eval_env):  # noqa: F811
    art_sha = hashlib.sha256(CODE.encode("utf-8")).hexdigest()
    cases = [
        ("BLOCKED", None, "N/A"),
        (
            "COMPLETED",
            {
                "verified": True,
                "source_sha256": eval_env["source_sha256"],
                "artifact_sha256": art_sha,
                "coverage": {"runner_status": "FAILED", "error_message": "coverage runner failed"},
            },
            "FAILED",
        ),
        (
            "COMPLETED",
            {
                "verified": True,
                "source_sha256": eval_env["source_sha256"],
                "artifact_sha256": art_sha,
                "coverage": {"runner_status": "TIMEOUT", "error_message": "coverage timed out"},
            },
            "TIMEOUT",
        ),
    ]
    for exec_status, evidence, expected in cases:
        run_id, exec_id = _seed_run_and_execution(
            eval_env,
            execution_status=exec_status,
            measurement_evidence=evidence,
            duration_ms=None if exec_status == "BLOCKED" else 500,
        )
        res = eval_env["client"].post(
            f"/api/v1/projects/{eval_env['project_id']}/evaluations/runs/{run_id}/evaluate",
            json={"execution_id": str(exec_id)},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        branch = next(m for m in body["metric_records"] if m["metric_name"] == "branch_coverage")
        assert branch["state"] == expected and branch["numeric_value"] is None
        assert branch["provenance"]["formula"] == FORMULAS["branch_coverage"]
        assert branch["provenance"]["tool"] == {"name": "coverage.py", "version": None}


def test_public_http_spoofed_coverage_or_code_payload_is_rejected_with_422(
    eval_env,  # noqa: F811
):
    run_id, _ = _seed_run_and_execution(eval_env, execution_status="BLOCKED", duration_ms=None)
    res = eval_env["client"].post(
        f"/api/v1/projects/{eval_env['project_id']}/evaluations/runs/{run_id}/evaluate",
        json={"coverage_report": REPORT},
    )
    assert res.status_code == 422
    assert res.json()["detail"]["code"] == "INPUT_INVALID"
    assert "coverage_report" in res.json()["detail"]["fields"]
