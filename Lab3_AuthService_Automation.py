"""Lab 3: 63 automated unit, validation, policy, sandbox, coverage, and Phase 0/1 security regression cases.

Run the Lab 3 cases only:
    PYTHONPATH=backend backend/.venv/bin/python -m pytest -q Lab3_AuthService_Automation.py

Run the backend suite and these cases, with JUnit, branch coverage, and pytest.log:
    PYTHONPATH=backend backend/.venv/bin/python Lab3_AuthService_Automation.py \
        --output-dir outputs/backend-labs-latest

The full run excludes tests marked ``live`` because they require isolated external
services. No application configuration, database or authentication policy changes.
"""

from __future__ import annotations

import argparse
import base64
import inspect
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.responses import JSONResponse

from app.core.exceptions import AppError, ErrorCode
from app.core.logging import redact_secrets
from app.core.security import CredentialVault, mask_secret
from app.infrastructure.llm import ProviderId, validate_model_id
from app.infrastructure.sandbox.launcher import (
    DisabledLauncher,
    LaunchRequest,
    SandboxDisabledError,
    get_launcher,
)
from app.infrastructure.sandbox.policy import SandboxPolicy, build_docker_run_args
from app.infrastructure.sandbox.results import JUnitError, parse_junit_xml
from app.main import app as fastapi_app
from app.modules.audit.backup import BACKUP_SCHEMA_VERSION, _verify_bundle_integrity
from app.modules.auth.validation import normalize_email, validate_password
from app.modules.datasets.service import validate_rows
from app.modules.evaluation.assertions import score_assertion_quality
from app.modules.evaluation.coverage import parse_coverage_report, score_branch_coverage
from app.modules.evaluation.eligibility import (
    SANDBOX_DISABLE_REASON,
    CoverageTracePayload,
    MetricState,
    RunLifecycleStatus,
    check_metric_eligibility,
    score_line_coverage,
)
from app.modules.evaluation.models import MetricName
from app.modules.evaluation.mutation import score_mutation_results
from app.modules.evaluation.provenance import build_provenance
from app.modules.evaluation.validity import score_syntax_validity
from app.modules.experiments.schemas import ExperimentConfigInput, ModelTargetInput
from app.modules.experiments.validation import normalize_experiment_config
from app.modules.generation import router as generation_router
from app.modules.prompts.models import StrategyCode
from app.modules.prompts.renderer import (
    SafePromptRenderer,
    compute_template_sha256,
    extract_template_variables,
)
from app.modules.reporting.csv_export import (
    format_metric_csv_cell,
    resolve_safe_artifact_path,
    sanitize_csv_cell,
)


@pytest.mark.parametrize(
    "email,expected,error_type",
    [
        pytest.param("User@Example.COM", "user@example.com", None, id="EM-01"),
        pytest.param("\t USER@Example.com \n", "user@example.com", None, id="EM-02"),
        pytest.param(
            "First.Last+tag@Sub.Example.COM",
            "first.last+tag@sub.example.com",
            None,
            id="EM-03",
        ),
        pytest.param("a@b.c", "a@b.c", None, id="EM-04"),
        pytest.param("a" * 315 + "@b.c", "a" * 315 + "@b.c", None, id="EM-05"),
        pytest.param("a" * 316 + "@b.c", "a" * 316 + "@b.c", None, id="EM-06"),
        pytest.param("a" * 317 + "@b.c", None, AppError, id="EM-07"),
        pytest.param("\t" + "a" * 316 + "@b.c" + "\n", "a" * 316 + "@b.c", None, id="EM-08"),
        pytest.param("", None, AppError, id="EM-09"),
        pytest.param(" \t\n ", None, AppError, id="EM-10"),
        pytest.param("user.example.com", None, AppError, id="EM-11"),
        pytest.param("u@example", None, AppError, id="EM-12"),
        pytest.param("u@@example.com", None, AppError, id="EM-13"),
        pytest.param("u s@example.com", None, AppError, id="EM-14"),
        pytest.param(None, None, AttributeError, id="EM-15"),
    ],
)
def test_normalize_email_lab3(
    email: Any, expected: str | None, error_type: type[Exception] | None
) -> None:
    if error_type is None:
        assert normalize_email(email) == expected
        return
    with pytest.raises(error_type) as caught:
        normalize_email(email)
    assert type(caught.value) is error_type
    if isinstance(caught.value, AppError):
        assert caught.value.code == ErrorCode.AUTH_INVALID_INPUT
        assert str(caught.value) == "Invalid input"
        assert caught.value.fields == {"email": "Enter a valid email address"}


@pytest.mark.parametrize(
    "password,field,error_type",
    [
        pytest.param("StrongPass123!", "password", None, id="PW-01"),
        pytest.param("abcdefghijk", "password", AppError, id="PW-02"),
        pytest.param("abcdefghijkl", "password", None, id="PW-03"),
        pytest.param("abcdefghijklm", "password", None, id="PW-04"),
        pytest.param("p" * 1023, "password", None, id="PW-05"),
        pytest.param("p" * 1024, "password", None, id="PW-06"),
        pytest.param("p" * 1025, "password", AppError, id="PW-07"),
        pytest.param("", "password", AppError, id="PW-08"),
        pytest.param(" " * 20, "password", None, id="PW-09"),
        pytest.param("é" * 20, "password", None, id="PW-10"),
        pytest.param(None, "password", TypeError, id="PW-11"),
        pytest.param(123456789012, "password", TypeError, id="PW-12"),
        pytest.param("abcdefghijk", "new_password", AppError, id="PW-13"),
    ],
)
def test_password_lab3(
    password: Any, field: str, error_type: type[Exception] | None
) -> None:
    if error_type is None:
        validate_password(password, field=field)
        return
    with pytest.raises(error_type) as caught:
        validate_password(password, field=field)
    assert type(caught.value) is error_type
    if isinstance(caught.value, AppError):
        assert caught.value.code == ErrorCode.AUTH_INVALID_INPUT
        assert str(caught.value) == "Invalid input"
        assert caught.value.fields == {field: "Password must contain 12 to 1024 characters"}


def test_dataset_json_surrogate_is_rejected_before_serialization() -> None:
    """AUD-CSV-01: verify strict row JSON rejects lone surrogates cleanly before serialization."""
    invalid_rows = validate_rows(
        [
            {
                "row_number": 2,
                "function_name": "f",
                "python_source": "def f(): return 0",
                "expected_output": "NaN",
                "input_data": "Infinity",
            }
        ]
    )
    assert invalid_rows[0]["status"] == "invalid"
    assert JSONResponse(content=invalid_rows).status_code == 200

    surrogate_rows = validate_rows(
        [
            {
                "row_number": 2,
                "function_name": "f",
                "python_source": "def f(): return 0",
                "expected_output": r'"\ud800"',
                "input_data": r'"\ud800"',
            },
            {
                "row_number": 3,
                "function_name": "g",
                "python_source": "def g(): return 1",
                "expected_output": r'{"nested": ["ok", {"\udfff": 1}]}',
                "input_data": r'["ok", "\udc00"]',
            },
            {
                "row_number": 4,
                "function_name": "h",
                "task_title": "Kiểm tra Tiếng Việt 😀",
                "description": "Hàm hỗ trợ Unicode hợp lệ",
                "python_source": "def h():\n    # Tiếng Việt 🚀\n    return '😀'\n",
                "expected_output": r'"Xin chào \ud83d\ude00"',
                "input_data": '{"khóa": "Tiếng Việt 👨‍👩‍👧"}',
            },
        ]
    )
    assert surrogate_rows[0]["status"] == "invalid"
    assert surrogate_rows[0]["expected_output"] is None
    assert surrogate_rows[0]["input_data"] is None
    assert "expected_output must be valid JSON" in surrogate_rows[0]["reasons"]
    assert "input_data must be valid JSON" in surrogate_rows[0]["reasons"]

    assert surrogate_rows[1]["status"] == "invalid"
    assert surrogate_rows[1]["expected_output"] is None
    assert surrogate_rows[1]["input_data"] is None
    assert "expected_output must be valid JSON" in surrogate_rows[1]["reasons"]
    assert "input_data must be valid JSON" in surrogate_rows[1]["reasons"]

    assert surrogate_rows[2]["status"] == "valid"
    assert surrogate_rows[2]["expected_output"] == "Xin chào 😀"
    assert surrogate_rows[2]["input_data"] == {"khóa": "Tiếng Việt 👨‍👩‍👧"}
    assert JSONResponse(content=surrogate_rows).status_code == 200


@pytest.mark.parametrize(
    "system_tpl,user_tpl,expected_vars,expected_field",
    [
        pytest.param(
            "Target: {function_name}\r\n",
            "Signature: {function_signature}\r\nCode:\n{function_code}",
            ["function_code", "function_name", "function_signature"],
            None,
            id="PRM-01",
        ),
        pytest.param(
            None,
            " \t\r\n ",
            None,
            "user_template",
            id="PRM-02",
        ),
        pytest.param(
            None,
            "Traversal: {function_code.__class__}",
            None,
            "user_template",
            id="PRM-03",
        ),
        pytest.param(
            None,
            "Conversion: {function_name!r}",
            None,
            "user_template",
            id="PRM-04",
        ),
        pytest.param(
            None,
            "Unknown variable: {secret_api_key}",
            None,
            "user_template",
            id="PRM-05",
        ),
        pytest.param(
            None,
            "Malformed brace: {function_name",
            None,
            "user_template",
            id="PRM-06",
        ),
    ],
)
def test_prompt_template_validation_lab3(
    system_tpl: str | None,
    user_tpl: str,
    expected_vars: list[str] | None,
    expected_field: str | None,
) -> None:
    if expected_vars is not None:
        extracted = extract_template_variables(system_tpl, user_tpl)
        assert extracted == expected_vars
        tpl_sha = compute_template_sha256("L1", system_tpl, user_tpl)
        rendered = SafePromptRenderer.render(
            strategy="L1",
            version=1,
            template_sha256=tpl_sha,
            system_template=system_tpl,
            user_template=user_tpl,
            required_variables=extracted,
            context={
                "function_name": "clamp",
                "function_signature": "clamp(x: int) -> int",
                "function_code": "def clamp(x: int) -> int:\r\n    return x",
            },
        )
        assert "\r" not in rendered.rendered_user
        assert len(rendered.rendered_sha256) == 64
        return

    with pytest.raises(AppError) as caught:
        extract_template_variables(system_tpl, user_tpl)
    assert caught.value.code == ErrorCode.INPUT_INVALID
    assert expected_field in caught.value.fields


@pytest.mark.parametrize(
    "case_kind,expected_code",
    [
        pytest.param("valid_dedup", None, id="EXP-01"),
        pytest.param("run_limit_exceeded", ErrorCode.EXPERIMENT_RUN_LIMIT, id="EXP-02"),
        pytest.param("unpaired_dataset_revision", ErrorCode.INPUT_INVALID, id="EXP-03"),
        pytest.param("unknown_function", ErrorCode.INPUT_INVALID, id="EXP-04"),
        pytest.param("invalid_gemini_slug", ErrorCode.INPUT_INVALID, id="EXP-05"),
    ],
)
def test_experiment_config_validation_lab3(
    case_kind: str, expected_code: ErrorCode | None
) -> None:
    source_id = uuid.uuid4()
    available = {"add": 1, "sub": 5}

    if case_kind == "valid_dedup":
        raw = ExperimentConfigInput(
            source_id=source_id,
            source_revision=1,
            function_names=["sub", "add", "sub"],
            models=[
                ModelTargetInput(provider=ProviderId.GROQ, model="llama-3.3-70b-versatile"),
                ModelTargetInput(provider=ProviderId.GROQ, model="llama-3.3-70b-versatile"),
            ],
            strategies=[StrategyCode.L3, StrategyCode.L1, StrategyCode.L3],
            repeats=3,
        )
        normalized = normalize_experiment_config(raw, available_functions=available)
        assert normalized.function_names == ["sub", "add"]
        assert normalized.strategies == [StrategyCode.L1, StrategyCode.L3]
        assert normalized.run_count == 12
        return

    if case_kind == "run_limit_exceeded":
        raw = ExperimentConfigInput(
            source_id=source_id,
            source_revision=1,
            function_names=["add", "sub"],
            models=[
                ModelTargetInput(provider=ProviderId.GROQ, model="llama-3.3-70b-versatile"),
                ModelTargetInput(provider=ProviderId.OPENROUTER, model="openai/gpt-4o-mini"),
            ],
            strategies=[StrategyCode.L1, StrategyCode.L2, StrategyCode.L3],
            repeats=100,
        )
    elif case_kind == "unpaired_dataset_revision":
        raw = ExperimentConfigInput(
            source_id=source_id,
            source_revision=1,
            function_names=["add"],
            dataset_id=uuid.uuid4(),
            dataset_revision=None,
            models=[ModelTargetInput(provider=ProviderId.GROQ, model="llama-3.3-70b-versatile")],
            strategies=[StrategyCode.L1],
            repeats=1,
        )
    elif case_kind == "unknown_function":
        raw = ExperimentConfigInput(
            source_id=source_id,
            source_revision=1,
            function_names=["nonexistent_fn"],
            models=[ModelTargetInput(provider=ProviderId.GROQ, model="llama-3.3-70b-versatile")],
            strategies=[StrategyCode.L1],
            repeats=1,
        )
    else:
        raw = ExperimentConfigInput(
            source_id=source_id,
            source_revision=1,
            function_names=["add"],
            models=[ModelTargetInput(provider=ProviderId.GEMINI, model="google/gemini:2.5")],
            strategies=[StrategyCode.L1],
            repeats=1,
        )

    with pytest.raises(AppError) as caught:
        normalize_experiment_config(raw, available_functions=available)
    assert caught.value.code == expected_code


@pytest.mark.parametrize(
    "scenario",
    [
        pytest.param("dynamic_fail_closed", id="EVL-01"),
        pytest.param("coverage_measured_zero", id="EVL-02"),
        pytest.param("syntax_validity_scoring", id="EVL-03"),
        pytest.param("assertion_quality_zero_vs_na", id="EVL-04"),
        pytest.param("mutation_denominator_filtering", id="EVL-05"),
        pytest.param("lifecycle_failed_timeout_redaction", id="EVL-06"),
    ],
)
def test_evaluation_metric_states_lab3(scenario: str) -> None:
    if scenario == "dynamic_fail_closed":
        for metric in (MetricName.LINE_COVERAGE, MetricName.MUTATION_SCORE):
            gated = check_metric_eligibility(
                metric,
                RunLifecycleStatus.COMPLETED,
                execution_enabled=False,
                has_verified_runtime_trace=False,
            )
            assert gated is not None
            assert gated.state == MetricState.NOT_APPLICABLE
            assert gated.numeric_value is None
            assert gated.reason == SANDBOX_DISABLE_REASON
        return

    if scenario == "coverage_measured_zero":
        outcome = score_line_coverage(
            RunLifecycleStatus.COMPLETED,
            CoverageTracePayload(covered_lines=0, total_lines=10, verified=True),
            execution_enabled=False,
        )
        assert outcome.state == MetricState.MEASURED
        assert outcome.numeric_value == 0.0
        assert isinstance(outcome.numeric_value, float)
        assert outcome.numerator == 0
        assert outcome.denominator == 10
        return

    if scenario == "syntax_validity_scoring":
        valid_out = score_syntax_validity(
            RunLifecycleStatus.COMPLETED,
            "def test_add():\n    assert add(1, 2) == 3\n",
            target_function="add",
        )
        assert valid_out.state == MetricState.MEASURED
        assert valid_out.numeric_value == 100.0

        stub_out = score_syntax_validity(
            RunLifecycleStatus.COMPLETED,
            "def test_stub():\n    pass\n",
            target_function="add",
        )
        assert stub_out.state == MetricState.MEASURED
        assert stub_out.numeric_value == 0.0
        return

    if scenario == "assertion_quality_zero_vs_na":
        zero_out = score_assertion_quality(
            RunLifecycleStatus.COMPLETED,
            "def test_smoke():\n    add(1, 2)\n",
        )
        assert zero_out.state == MetricState.MEASURED
        assert zero_out.numeric_value == 0.0

        na_out = score_assertion_quality(
            RunLifecycleStatus.COMPLETED,
            "def test_broken(:\n",
        )
        assert na_out.state == MetricState.NOT_APPLICABLE
        assert na_out.numeric_value is None
        return

    if scenario == "mutation_denominator_filtering":
        mut_out = score_mutation_results(
            RunLifecycleStatus.COMPLETED,
            {
                "verified": True,
                "mutants": [
                    {"line": 2, "original": "a + b", "mutated": "a - b", "status": "KILLED"},
                    {"line": 3, "original": "a > 0", "mutated": "a >= 0", "status": "KILLED"},
                    {"line": 4, "original": "x and y", "mutated": "x or y", "status": "SURVIVED"},
                    {"line": 5, "original": "x + 0", "mutated": "x - 0", "status": "EQUIVALENT"},
                    {"line": 6, "original": "f()", "mutated": "while True: pass", "status": "TIMEOUT"},
                ],
            },
        )
        assert mut_out.state == MetricState.MEASURED
        assert mut_out.numeric_value == 66.67
        assert mut_out.numerator == 2
        assert mut_out.denominator == 3
        return

    failed_gate = check_metric_eligibility(
        MetricName.SYNTAX_VALIDITY,
        RunLifecycleStatus.FAILED,
        failure_reason="Provider failed with Bearer gsk_secret_token_1234567890abcdef",
    )
    assert failed_gate is not None
    assert failed_gate.state == MetricState.FAILED
    assert failed_gate.numeric_value is None
    assert "gsk_secret_token" not in (failed_gate.reason or "")

    timeout_gate = check_metric_eligibility(
        MetricName.ASSERTION_QUALITY,
        RunLifecycleStatus.TIMEOUT,
    )
    assert timeout_gate is not None
    assert timeout_gate.state == MetricState.TIMEOUT
    assert timeout_gate.numeric_value is None


@pytest.mark.parametrize(
    "security_check",
    [
        pytest.param("csv_formula_and_secret_sanitization", id="SEC-01"),
        pytest.param("csv_metric_state_formatting", id="SEC-02"),
        pytest.param("safe_artifact_path_traversal_guard", id="SEC-03"),
        pytest.param("credential_vault_aad_and_masking", id="SEC-04"),
        pytest.param("backup_bundle_integrity_and_model_id", id="SEC-05"),
    ],
)
def test_reporting_and_ai_config_security_lab3(
    security_check: str, tmp_path: Path
) -> None:
    if security_check == "csv_formula_and_secret_sanitization":
        cell = sanitize_csv_cell('=HYPERLINK("https://x.test?key=gsk_abcdefghijklmnop123456")')
        assert cell.startswith("'=")
        assert "gsk_" not in cell
        assert "[REDACTED]" in cell
        assert sanitize_csv_cell(0) == "0"
        assert sanitize_csv_cell(0.0) == "0.0"
        return

    if security_check == "csv_metric_state_formatting":
        assert format_metric_csv_cell("MEASURED", 0.0) == 0.0
        assert format_metric_csv_cell("N/A", None) == "N/A"
        assert format_metric_csv_cell("FAILED", None) == "FAILED"
        assert format_metric_csv_cell("TIMEOUT", None) == "TIMEOUT"
        with pytest.raises(ValueError):
            format_metric_csv_cell("MEASURED", None)
        return

    if security_check == "safe_artifact_path_traversal_guard":
        artifact_root = tmp_path / "artifacts"
        artifact_root.mkdir(parents=True, exist_ok=True)
        for unsafe_rel in ("", "../escape.py", "proj/../../escape.py", "/etc/passwd"):
            with pytest.raises(AppError) as caught:
                resolve_safe_artifact_path(artifact_root, unsafe_rel)
            assert caught.value.code == ErrorCode.ACCESS_DENIED
        return

    if security_check == "credential_vault_aad_and_masking":
        key_material = base64.urlsafe_b64encode(b"k" * 32).decode("ascii")
        vault = CredentialVault(f"k1:{key_material}")
        key_id, token = vault.encrypt("gsk_live_secret_key_1234567890", aad="proj-1:groq")
        assert key_id == "k1"
        assert vault.decrypt(token, aad="proj-1:groq").get_secret_value() == (
            "gsk_live_secret_key_1234567890"
        )
        with pytest.raises(AppError) as wrong_aad:
            vault.decrypt(token, aad="proj-2:groq")
        assert wrong_aad.value.code == ErrorCode.ACCESS_DENIED
        assert mask_secret("gsk_live_secret_key_1234567890") == "••••••••7890"
        return

    assert validate_model_id("llama-3.3-70b-versatile") == "llama-3.3-70b-versatile"
    with pytest.raises(AppError) as bad_model:
        validate_model_id("../traversal-model")
    assert bad_model.value.code == ErrorCode.INPUT_INVALID

    forbidden_bundle: dict[str, Any] = {
        "schema_version": BACKUP_SCHEMA_VERSION,
        "project": {},
        "project_history": [],
        "sources": [],
        "datasets": [],
        "prompts": [],
        "experiments": [],
        "snapshots": [],
        "artifact_checksums": [],
        "provider_credentials": [{"api_key": "leaked"}],
        "bundle_sha256": "0" * 64,
    }
    with pytest.raises(AppError) as bundle_err:
        _verify_bundle_integrity(forbidden_bundle)
    assert bundle_err.value.code == ErrorCode.INPUT_INVALID


@pytest.mark.parametrize(
    "sandbox_case",
    [
        pytest.param("policy_rejects_weak_limits", id="EXE-01"),
        pytest.param("launcher_fail_closed_double_gate", id="EXE-02"),
        pytest.param("junit_xml_parser_and_malformed_guard", id="EXE-03"),
        pytest.param("docker_run_args_isolation_flags", id="EXE-04"),
    ],
)
def test_sandbox_execution_policy_lab3(sandbox_case: str, tmp_path: Path) -> None:
    if sandbox_case == "policy_rejects_weak_limits":
        for bad_kwargs in (
            {"cpus": 2.0},
            {"memory_bytes": 2 * 1024**3},
            {"timeout_seconds": 120},
            {"network": "bridge"},
            {"user": "0:0"},
            {"read_only_root": False},
            {"drop_capabilities": ()},
            {"env": {"API_KEY": "secret"}},
        ):
            with pytest.raises(ValueError):
                SandboxPolicy(**bad_kwargs)
        return

    if sandbox_case == "launcher_fail_closed_double_gate":
        default_launcher = get_launcher(enabled=False, security_review_id=None, image="tql-sandbox:local")
        no_review = get_launcher(enabled=True, security_review_id="   ", image="tql-sandbox:local")
        assert isinstance(default_launcher, DisabledLauncher)
        assert isinstance(no_review, DisabledLauncher)
        with pytest.raises(SandboxDisabledError):
            default_launcher.run(
                LaunchRequest(
                    container_name="tql-exec-" + "a" * 32,
                    workspace_host_path=str(tmp_path),
                    command=["pytest", "-q"],
                ),
                lambda: False,
            )
        return

    if sandbox_case == "junit_xml_parser_and_malformed_guard":
        xml = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<testsuite name="pytest" tests="2" failures="1" errors="0" skipped="0">'
            '<testcase classname="test_mod" name="test_ok" time="0.01"/>'
            '<testcase classname="test_mod" name="test_bad" time="0.02">'
            '<failure message="assert 1 == 2">AssertionError</failure></testcase>'
            "</testsuite>"
        )
        parsed = parse_junit_xml(xml)
        assert len(parsed.cases) == 2
        counts = parsed.counts()
        assert counts["PASSED"] == 1
        assert counts["FAILED"] == 1
        with pytest.raises(JUnitError):
            parse_junit_xml("<testsuite><unclosed>")
        return

    args = build_docker_run_args(
        SandboxPolicy(),
        image="tql-sandbox:v1",
        container_name="tql-exec-" + "b" * 32,
        workspace_host_path=str(tmp_path),
        command=["pytest", "-q"],
    )
    assert "--network" in args and "none" in args
    assert "--read-only" in args
    assert "--cap-drop" in args and "ALL" in args
    assert "no-new-privileges:true" in args
    assert "65534:65534" in args
    assert any(arg.endswith(",readonly") for arg in args)


@pytest.mark.parametrize(
    "cov_case",
    [
        pytest.param("statement_and_branch_zero_preservation", id="COV-01"),
        pytest.param("inconsistent_coverage_report_rejected", id="COV-02"),
        pytest.param("metric_provenance_sha256_structure", id="COV-03"),
    ],
)
def test_coverage_and_provenance_lab3(cov_case: str) -> None:
    if cov_case == "statement_and_branch_zero_preservation":
        zero_report = {
            "meta": {"version": "7.6.0"},
            "files": {
                "target.py": {
                    "executed_lines": [],
                    "missing_lines": [1, 2, 3],
                    "missing_branches": [[1, 2], [1, 3]],
                    "summary": {
                        "num_statements": 3,
                        "covered_lines": 0,
                        "num_branches": 2,
                        "covered_branches": 0,
                    },
                }
            },
        }
        measurement = parse_coverage_report(zero_report, target_file="target.py")
        assert measurement.statements.covered_lines == 0
        assert measurement.statements.total_lines == 3
        assert measurement.branches is not None
        assert measurement.branches.covered == 0
        assert measurement.branches.total == 2
        branch_outcome = score_branch_coverage(
            RunLifecycleStatus.COMPLETED,
            measurement,
            execution_enabled=True,
        )
        assert branch_outcome.state == MetricState.MEASURED
        assert branch_outcome.numeric_value == 0.0
        disabled_outcome = score_branch_coverage(
            RunLifecycleStatus.COMPLETED,
            None,
            execution_enabled=False,
        )
        assert disabled_outcome.state == MetricState.NOT_APPLICABLE
        return

    if cov_case == "inconsistent_coverage_report_rejected":
        bad_report = {
            "files": {
                "target.py": {
                    "executed_lines": [1],
                    "missing_lines": [2],
                    "summary": {"num_statements": 5, "covered_lines": 1},
                }
            }
        }
        with pytest.raises(ValueError):
            parse_coverage_report(bad_report, target_file="target.py")
        return

    run_id = uuid.uuid4()
    snap_id = uuid.uuid4()
    prov = build_provenance(
        MetricName.LINE_COVERAGE,
        run_id=run_id,
        snapshot_id=snap_id,
        source_sha256="a" * 64,
        generated_code="def test_add():\n    assert 1 + 1 == 2\n",
        evaluated_at=datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
        runtime_tool_version="7.6.0",
    )
    assert prov["evaluator_version"]
    assert prov["inputs"]["run_id"] == str(run_id)
    assert prov["inputs"]["snapshot_id"] == str(snap_id)
    assert prov["inputs"]["source_sha256"] == "a" * 64
    assert len(prov["inputs"]["generated_code_sha256"]) == 64


@pytest.mark.parametrize(
    "gate_case",
    [
        pytest.param("system_info_returns_name_and_version", id="P1-01"),
        pytest.param("outbound_prompt_secret_detection", id="P1-02"),
        pytest.param("tbd04_no_invented_official_prompt_copy", id="P1-03"),
        pytest.param("generation_read_cancel_vault_independent", id="P1-04"),
        pytest.param("compose_artifact_ro_without_docker_socket", id="P1-05"),
    ],
)
def test_phase0_and_phase1_gates_lab3(gate_case: str) -> None:
    if gate_case == "system_info_returns_name_and_version":
        with TestClient(fastapi_app) as test_client:
            resp = test_client.get("/api/v1/system/info")
        assert resp.status_code == 200
        body = resp.json()
        assert body == {"name": fastapi_app.title, "version": fastapi_app.version}
        assert "phase" not in body
        assert "features" not in body
        return

    if gate_case == "outbound_prompt_secret_detection":
        leaked_prompt = "Generate tests for api_key=gsk_live_abcdefghijklmnopqrstuv1234"
        assert redact_secrets(leaked_prompt) != leaked_prompt
        clean_prompt = "Generate unit tests for def add(a: int, b: int) -> int."
        assert redact_secrets(clean_prompt) == clean_prompt
        return

    if gate_case == "tbd04_no_invented_official_prompt_copy":
        prompts_ui = Path(__file__).resolve().parent / "frontend/src/features/prompts/PromptsManagementPage.jsx"
        text = prompts_ui.read_text(encoding="utf-8")
        assert "TBD-04" in text
        assert len(StrategyCode) == 5
        return

    if gate_case == "generation_read_cancel_vault_independent":
        for fn in (
            generation_router.get_generation_dashboard,
            generation_router.cancel_generation_job,
            generation_router.get_generation_run_artifacts,
        ):
            assert "vault" not in inspect.signature(fn).parameters
        assert "vault" in inspect.signature(generation_router.start_generation).parameters
        return

    compose_text = (Path(__file__).resolve().parent / "compose.yaml").read_text(encoding="utf-8")
    assert "artifacts:/app/artifacts:ro" in compose_text
    assert "/var/run/docker.sock" not in compose_text


def main() -> int:
    parser = argparse.ArgumentParser(description="Run backend tests and export Lab 3 evidence.")
    parser.add_argument(
        "--output-dir", type=Path, default=Path("outputs/backend-labs-latest")
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    test_env = os.environ.copy()
    test_env["COVERAGE_FILE"] = str(output_dir / ".coverage")
    backend_dir = str(root / "backend")
    existing_py_path = test_env.get("PYTHONPATH", "")
    test_env["PYTHONPATH"] = (
        f"{backend_dir}{os.pathsep}{existing_py_path}" if existing_py_path else backend_dir
    )

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-c",
            str(root / "backend/pyproject.toml"),
            str(root / "backend/tests"),
            str(Path(__file__).resolve()),
            "-q",
            "-m",
            "not live",
            "--tb=short",
            f"--junitxml={output_dir / 'junit.xml'}",
            "--cov=app",
            "--cov-branch",
            f"--cov-report=json:{output_dir / 'coverage.json'}",
            f"--cov-report=xml:{output_dir / 'coverage.xml'}",
            "--cov-report=term",
        ],
        cwd=root,
        env=test_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    sys.stdout.write(proc.stdout)
    (output_dir / "pytest.log").write_text(proc.stdout, encoding="utf-8")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
