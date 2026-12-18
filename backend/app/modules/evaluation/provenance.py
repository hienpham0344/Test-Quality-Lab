"""Metric provenance: formula, unit, tool name/version, parameters and input hashes (SRS NFR-REP-001).

Every persisted metric (MEASURED, N/A, FAILED or TIMEOUT) records how it was produced, so a value can be
reproduced or explained later. No secrets or source text are stored here, only hashes and identifiers.
"""

from __future__ import annotations

import hashlib
import platform
import uuid
from datetime import UTC, datetime
from typing import Any

from app.modules.evaluation.models import MetricName

EVALUATOR_VERSION = "tql-evaluator/1.2.0"

FORMULAS: dict[MetricName, str] = {
    MetricName.STRUCTURAL_VALIDITY: "schema_valid_responses / received_responses * 100",
    MetricName.SYNTAX_VALIDITY: "ast_parse_valid_artifacts / parsed_artifacts * 100",
    MetricName.PYTEST_COLLECTION: "runner_collected_artifacts / syntax_valid_artifacts * 100",
    MetricName.RUNTIME_PASS_RATE: "passed / (passed + failed + error) * 100; skipped and timeout excluded",
    MetricName.LINE_COVERAGE: "executed_statements / executable_statements * 100",
    MetricName.BRANCH_COVERAGE: "executed_branches / feasible_branches * 100",
    MetricName.MUTATION_SCORE: (
        "killed / (killed + survived) * 100; timeout, error, invalid and confirmed equivalent mutants excluded"
    ),
    MetricName.ASSERTION_QUALITY: "meaningful_reviewed_assertions / reviewed_assertions * 100",
    MetricName.EXECUTION_DURATION: "runner_end_seconds - runner_start_seconds",
    MetricName.GENERATION_SUCCESS_RATE: (
        "dispatched_calls_with_syntax_and_verified_collection / total_dispatched_calls * 100"
    ),
    MetricName.GENERATION_SUCCESS: (
        "dispatched_calls_with_syntax_and_verified_collection / total_dispatched_calls * 100"
    ),
}

UNITS: dict[MetricName, str] = {
    MetricName.STRUCTURAL_VALIDITY: "percent",
    MetricName.SYNTAX_VALIDITY: "percent",
    MetricName.PYTEST_COLLECTION: "percent",
    MetricName.RUNTIME_PASS_RATE: "percent",
    MetricName.LINE_COVERAGE: "percent",
    MetricName.BRANCH_COVERAGE: "percent",
    MetricName.MUTATION_SCORE: "percent",
    MetricName.ASSERTION_QUALITY: "percent",
    MetricName.EXECUTION_DURATION: "seconds",
    MetricName.GENERATION_SUCCESS_RATE: "percent",
    MetricName.GENERATION_SUCCESS: "percent",
}

_STATIC_TOOL = ("python-ast", platform.python_version())
_RUNTIME_TOOLS: dict[MetricName, str] = {
    MetricName.PYTEST_COLLECTION: "pytest",
    MetricName.RUNTIME_PASS_RATE: "pytest",
    MetricName.LINE_COVERAGE: "coverage.py",
    MetricName.BRANCH_COVERAGE: "coverage.py",
    MetricName.MUTATION_SCORE: "mutmut",
    MetricName.EXECUTION_DURATION: "sandbox-runner",
}


def sha256_text(text: str | None) -> str | None:
    return hashlib.sha256(text.encode("utf-8")).hexdigest() if text is not None else None


def tool_for(metric: MetricName, runtime_tool_version: str | None) -> dict[str, str | None]:
    """Static metrics are computed here with Python's `ast` / schema validator; runtime metrics name the runner tool."""
    if metric in _RUNTIME_TOOLS:
        return {"name": _RUNTIME_TOOLS[metric], "version": runtime_tool_version}
    if metric in {
        MetricName.GENERATION_SUCCESS_RATE,
        MetricName.GENERATION_SUCCESS,
        MetricName.STRUCTURAL_VALIDITY,
    }:
        return {"name": "tql-evaluator", "version": EVALUATOR_VERSION}
    if metric == MetricName.ASSERTION_QUALITY:
        return {"name": "human-rubric+python-ast", "version": _STATIC_TOOL[1]}
    return {"name": _STATIC_TOOL[0], "version": _STATIC_TOOL[1]}


def build_provenance(
    metric: MetricName,
    *,
    run_id: uuid.UUID | None,
    snapshot_id: uuid.UUID | None,
    source_sha256: str | None,
    generated_code: str | None,
    evaluated_at: datetime,
    runtime_tool_version: str | None = None,
    parameters: dict[str, Any] | None = None,
    execution_id: uuid.UUID | None = None,
    artifact_sha256: str | None = None,
    evaluation_key: str | None = None,
) -> dict[str, Any]:
    code_sha = artifact_sha256 or sha256_text(generated_code)
    return {
        "evaluator_version": EVALUATOR_VERSION,
        "formula": FORMULAS[metric],
        "unit": UNITS[metric],
        "evaluation_key": evaluation_key,
        "tool": tool_for(metric, runtime_tool_version),
        "parameters": dict(parameters or {}),
        "inputs": {
            "run_id": str(run_id) if run_id is not None else None,
            "snapshot_id": str(snapshot_id) if snapshot_id is not None else None,
            "execution_id": str(execution_id) if execution_id is not None else None,
            "source_sha256": source_sha256,
            "generated_code_sha256": code_sha,
        },
        "evaluated_at": evaluated_at.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z"),
    }
