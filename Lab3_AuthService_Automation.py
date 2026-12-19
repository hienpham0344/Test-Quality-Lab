"""Lab 3: Automated SRS v1.2 regression suite covering auth, validation, policy, sandbox, 10 metrics, lifecycle, and security gates.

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
import hashlib
import inspect
import os
import re
import subprocess
import sys
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from starlette.responses import JSONResponse

from app.core.exceptions import AppError, ErrorCode
from app.core.logging import redact_secrets
from app.core.security import CredentialVault, mask_secret
from app.core.srs_contracts import (
    ACCESS_TOKEN_TTL,
    BACKUP_RETENTION_DAYS,
    CSV_MAX_REQUEST_BYTES,
    LOG_AUDIT_RETENTION_DAYS,
    MAX_PLANNED_RUNS,
    MAX_TARGET_FUNCTIONS,
    PYTHON_SOURCE_MAX_BYTES,
    REFRESH_TOKEN_TTL,
    DispatchState,
    ExperimentInputMode,
    PromptOrigin,
    SourceOrigin,
)
from app.infrastructure.database.base import Base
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
from app.modules.audit import models as _audit_models  # noqa: F401
from app.modules.audit.backup import (
    BACKUP_SCHEMA_VERSION,
    _verify_bundle_integrity,
    export_project_backup,
    restore_project_backup,
)
from app.modules.audit.cleanup import ArtifactCleanupWorker
from app.modules.audit.models import ArtifactCleanupOutbox, ArtifactCleanupStatus, AuditEvent
from app.modules.audit.retention import RetentionService, validate_backup_storage_dir
from app.modules.auth.models import User
from app.modules.auth.validation import normalize_email, validate_password
from app.modules.datasets.constants import MAX_REQUEST_BYTES as DATASET_MAX_REQUEST_BYTES
from app.modules.datasets.models import Dataset, DatasetVersion
from app.modules.datasets.service import validate_rows
from app.modules.evaluation.assertions import score_assertion_quality
from app.modules.evaluation.coverage import parse_coverage_report, score_branch_coverage
from app.modules.evaluation.eligibility import (
    SANDBOX_DISABLE_REASON,
    CollectionTracePayload,
    CoverageTracePayload,
    MetricState,
    RunLifecycleStatus,
    RunnerDurationPayload,
    RuntimeExecutionPayload,
    check_metric_eligibility,
    score_execution_duration,
    score_line_coverage,
    score_pytest_collection,
    score_runtime_pass_rate,
)
from app.modules.evaluation.models import MetricName, MetricRecord, RubricLabel
from app.modules.evaluation.mutation import score_mutation_results
from app.modules.evaluation.provenance import build_provenance
from app.modules.evaluation.validity import (
    score_generation_success_rate,
    score_structural_validity,
    score_syntax_validity,
)
from app.modules.execution.models import Execution
from app.modules.execution.oracle import USABLE_SOURCES, OracleSource
from app.modules.execution.schemas import ExecutionTriggerInput
from app.modules.execution.service import ExecutionService
from app.modules.experiments.frozen import (
    compute_snapshot_hash,
    derive_experiment_input_mode,
    target_key_from_row,
    verify_snapshot_hash,
)
from app.modules.experiments.models import Experiment, ExperimentSnapshot, ExperimentSnapshotRun
from app.modules.experiments.schemas import ExperimentConfigInput, ModelTargetInput
from app.modules.experiments.validation import normalize_experiment_config
from app.modules.generation import router as generation_router
from app.modules.generation.cooldown import ProviderCooldown
from app.modules.generation.models import GenerationJob, GenerationRun
from app.modules.projects.models import Project
from app.modules.prompts.models import StrategyCode
from app.modules.prompts.protocol import (
    DEFAULT_SCHEMA_VERSION,
    canonicalize_output_schema,
    require_consistent_protocol,
    resolve_user_protocol,
)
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
from app.modules.reporting.schemas import ReportRunCreateInput
from app.modules.reporting.service import ReportingService
from app.modules.sources.policy import SourceSyntaxError, SourceUnsupportedError, inspect_python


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
        pytest.param("a@b.co", "a@b.co", None, id="EM-04"),
        pytest.param("a" * 64 + "@b.co", "a" * 64 + "@b.co", None, id="EM-05"),
        pytest.param(
            "a" * 64 + "@" + "b" * 63 + "." + "c" * 63 + "." + "d" * 63 + "." + "e" * 60 + ".co",
            "a" * 64 + "@" + "b" * 63 + "." + "c" * 63 + "." + "d" * 63 + "." + "e" * 60 + ".co",
            None,
            id="EM-06",
        ),
        pytest.param("a" * 65 + "@b.co", None, AppError, id="EM-07"),
        pytest.param(
            "\t" + "a" * 64 + "@" + "B" * 63 + "." + "c" * 63 + "." + "d" * 63 + "." + "e" * 60 + ".CO\n",
            "a" * 64 + "@" + "b" * 63 + "." + "c" * 63 + "." + "d" * 63 + "." + "e" * 60 + ".co",
            None,
            id="EM-08",
        ),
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
        assert valid_out.details["structure_valid"] is True

        stub_out = score_syntax_validity(
            RunLifecycleStatus.COMPLETED,
            "def test_stub():\n    pass\n",
            target_function="add",
        )
        assert stub_out.state == MetricState.MEASURED
        assert stub_out.numeric_value == 100.0
        assert stub_out.details["structure_valid"] is False
        assert stub_out.details["empty_test_functions"] == ["test_stub"]

        broken_out = score_syntax_validity(
            RunLifecycleStatus.COMPLETED,
            "def test_broken(:\n",
            target_function="add",
        )
        assert broken_out.state == MetricState.MEASURED
        assert broken_out.numeric_value == 0.0
        return

    if scenario == "assertion_quality_zero_vs_na":
        zero_out = score_assertion_quality(
            RunLifecycleStatus.COMPLETED,
            "def test_weak():\n    assert 1 == 1\n",
            reviews=[{"assertion_id": "AST-01", "rubric_label": RubricLabel.TRIVIAL}],
        )
        assert zero_out.state == MetricState.MEASURED
        assert zero_out.numeric_value == 0.0

        na_unreviewed = score_assertion_quality(
            RunLifecycleStatus.COMPLETED,
            "def test_smoke():\n    add(1, 2)\n",
        )
        assert na_unreviewed.state == MetricState.NOT_APPLICABLE
        assert na_unreviewed.numeric_value is None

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


@contextmanager
def _sqlite_session_lab3():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(connection: Any, _: Any) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "foundation_case",
    [
        pytest.param("srs_v12_contracts_and_enums", id="SRS-01"),
        pytest.param("migration_0017_and_metric_constraints", id="SRS-02"),
        pytest.param("csv_20mib_and_csv_only_snapshot_freeze", id="SRS-03"),
    ],
)
def test_srs_v12_foundation_contracts_lab3(foundation_case: str) -> None:
    """Verify SRS v1.2 core contracts, migration 0017 foundation constraints, 20 MiB CSV limit, and CSV_ONLY freeze."""
    if foundation_case == "srs_v12_contracts_and_enums":
        assert ACCESS_TOKEN_TTL == timedelta(hours=1)
        assert REFRESH_TOKEN_TTL == timedelta(days=1)
        assert CSV_MAX_REQUEST_BYTES == 20 * 1024 * 1024
        assert DATASET_MAX_REQUEST_BYTES == CSV_MAX_REQUEST_BYTES
        assert PYTHON_SOURCE_MAX_BYTES == 1024 * 1024
        assert MAX_TARGET_FUNCTIONS == 500
        assert MAX_PLANNED_RUNS == 1000
        assert LOG_AUDIT_RETENTION_DAYS == 90
        assert BACKUP_RETENTION_DAYS == 30
        assert {e.value for e in PromptOrigin} == {"USER_CUSTOM", "LEGACY_UNKNOWN"}
        assert {e.value for e in SourceOrigin} == {"PASTE", "FILE", "UNKNOWN"}
        assert {e.value for e in DispatchState} == {
            "PREPARED",
            "SENDING",
            "SENT",
            "NOT_SENT",
            "UNKNOWN",
        }
        assert {e.value for e in ExperimentInputMode} == {
            "PYTHON_SOURCE",
            "PYTHON_AND_CSV",
            "CSV_ONLY",
        }
        return

    if foundation_case == "migration_0017_and_metric_constraints":
        mig_path = (
            Path(__file__).resolve().parent
            / "backend/migrations/versions/20261218_0017_srs_v12_foundation.py"
        )
        assert mig_path.exists()
        mig_text = mig_path.read_text(encoding="utf-8")
        assert 'revision = "20261218_0017"' in mig_text
        assert 'down_revision = "20261209_0016"' in mig_text

        with _sqlite_session_lab3() as db:
            now = datetime.now(UTC).replace(tzinfo=None)
            user = User(email="srs02@example.com", password_digest="unused")
            db.add(user)
            db.flush()
            project = Project(
                owner_id=user.id,
                name="SRS02",
                current_revision=1,
                created_at=now,
                updated_at=now,
            )
            db.add(project)
            db.flush()
            bad_metric = MetricRecord(
                project_id=project.id,
                evaluation_key="eval-bad",
                metric_name=MetricName.LINE_COVERAGE.value,
                state=MetricState.MEASURED.value,
                numeric_value=None,
                details={},
                evaluated_at=now,
            )
            db.add(bad_metric)
            with pytest.raises(IntegrityError):
                db.flush()
            db.rollback()
        return

    assert derive_experiment_input_mode(None, uuid.uuid4()) == ExperimentInputMode.CSV_ONLY
    code_a = "def add(a: int, b: int) -> int:\n    return a + b\n"
    sha_a = hashlib.sha256(code_a.encode("utf-8")).hexdigest()
    key = target_key_from_row({"function_name": "add", "python_source": code_a})
    assert key.function_name == "add"
    assert key.target_source_sha256 == sha_a

    with pytest.raises(ValueError):
        target_key_from_row(
            {"function_name": "add", "python_source": code_a, "source_sha256": "0" * 64}
        )

    snap = ExperimentSnapshot(
        id=uuid.uuid4(),
        experiment_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        snapshot_number=1,
        source_id=None,
        source_revision=None,
        source_sha256=None,
        frozen_code=None,
        frozen_functions=[{"name": "add", "line": 1}],
        dataset_id=uuid.uuid4(),
        dataset_revision=1,
        dataset_sha256="b" * 64,
        frozen_rows=[
            {
                "row_number": 2,
                "function_name": "add",
                "python_source": code_a,
                "target_source_sha256": sha_a,
            }
        ],
        frozen_selected_rows=[2],
        frozen_models=[{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
        frozen_parameters={"repeats": 1},
        frozen_prompts={"L1": {"version": 1, "sha256": "c" * 64}},
        repeats=1,
        run_count=1,
        snapshot_sha256="d" * 64,
        created_at=datetime.now(UTC).replace(tzinfo=None),
    )
    planned = [
        ExperimentSnapshotRun(
            id=uuid.uuid4(),
            snapshot_id=snap.id,
            ordinal=1,
            function_name="add",
            function_line=1,
            target_source_sha256=sha_a,
            provider="groq",
            model="llama-3.3-70b-versatile",
            strategy="L1",
            repeat_index=1,
            prompt_version=1,
            prompt_sha256="c" * 64,
            rendered_prompt_sha256="d" * 64,
            run_hash="e" * 64,
        )
    ]
    snap.snapshot_sha256 = compute_snapshot_hash(snap, planned)
    assert verify_snapshot_hash(snap, planned) is True
    tampered_planned = [
        ExperimentSnapshotRun(
            id=planned[0].id,
            snapshot_id=snap.id,
            ordinal=1,
            function_name="add",
            function_line=1,
            target_source_sha256="f" * 64,
            provider="groq",
            model="llama-3.3-70b-versatile",
            strategy="L1",
            repeat_index=1,
            prompt_version=1,
            prompt_sha256="c" * 64,
            rendered_prompt_sha256="d" * 64,
            run_hash="e" * 64,
        )
    ]
    assert verify_snapshot_hash(snap, tampered_planned) is False

    many_functions = [f"fn_{idx}" for idx in range(MAX_TARGET_FUNCTIONS + 1)]
    with pytest.raises(ValidationError):
        ExperimentConfigInput(
            source_id=uuid.uuid4(),
            source_revision=1,
            function_names=many_functions,
            models=[ModelTargetInput(provider=ProviderId.GROQ, model="llama-3.3-70b-versatile")],
            strategies=[StrategyCode.L1],
            repeats=1,
        )


@pytest.mark.parametrize(
    "protocol_case",
    [
        pytest.param("user_custom_unicode_canonical_protocol", id="PRT-01"),
        pytest.param("reject_invalid_prompt_schema_and_mismatch", id="PRT-02"),
        pytest.param("tbd04_user_custom_only_no_invented_templates", id="PRT-03"),
    ],
)
def test_prompt_protocol_and_tbd04_gate_lab3(protocol_case: str) -> None:
    """Verify USER_CUSTOM prompt output schema gate, Unicode canonical JSON, and TBD-04 non-invention."""
    if protocol_case == "user_custom_unicode_canonical_protocol":
        ver, schema = resolve_user_protocol(None, None)
        assert ver == DEFAULT_SCHEMA_VERSION
        canonical = canonicalize_output_schema(
            {
                "type": "object",
                "properties": {"mô_tả": {"type": "string", "minLength": 1}},
                "required": ["mô_tả"],
                "additionalProperties": False,
            }
        )
        assert "mô_tả" in canonical
        require_consistent_protocol({(ver, canonical)})
        return

    if protocol_case == "reject_invalid_prompt_schema_and_mismatch":
        with pytest.raises(AppError) as bad_ver:
            resolve_user_protocol("invalid version!", None)
        assert bad_ver.value.code == ErrorCode.INPUT_INVALID

        with pytest.raises(AppError) as bad_regex:
            resolve_user_protocol(
                "custom-v1",
                {
                    "type": "object",
                    "properties": {"code": {"type": "string", "pattern": "[unclosed"}},
                },
            )
        assert bad_regex.value.code == ErrorCode.INPUT_INVALID

        with pytest.raises(AppError) as mixed_proto:
            require_consistent_protocol({("v1", "{}"), ("v2", "{}")})
        assert mixed_proto.value.code == ErrorCode.INPUT_INVALID
        return

    assert PromptOrigin.USER_CUSTOM.value == "USER_CUSTOM"
    prompts_ui = Path(__file__).resolve().parent / "frontend/src/features/prompts/PromptsManagementPage.jsx"
    assert "TBD-04" in prompts_ui.read_text(encoding="utf-8")
    srs_notes = Path(__file__).resolve().parent / "docs/requirements/srs-notes.md"
    assert "TBD-04" in srs_notes.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "gen_case",
    [
        pytest.param("dispatch_states_and_bounded_cooldown", id="GEN-01"),
        pytest.param("generation_router_vault_boundaries", id="GEN-02"),
    ],
)
def test_generation_lifecycle_and_cooldown_lab3(gen_case: str) -> None:
    """Verify generation dispatch lifecycle states, bounded cooldown fallback, and router vault boundaries."""
    if gen_case == "dispatch_states_and_bounded_cooldown":
        cooldown = ProviderCooldown("")
        key = cooldown.key(uuid.uuid4(), "groq", f"model-{uuid.uuid4().hex[:8]}")
        assert cooldown.remaining(key) == 0.0
        cooldown.pause(key, 999999.0)
        rem = cooldown.remaining(key)
        assert 86000.0 <= rem <= 86400.0
        assert DispatchState.NOT_SENT.value == "NOT_SENT"
        return

    for fn in (
        generation_router.get_generation_dashboard,
        generation_router.cancel_generation_job,
        generation_router.get_generation_run_artifacts,
    ):
        assert "vault" not in inspect.signature(fn).parameters
    assert "vault" in inspect.signature(generation_router.start_generation).parameters


@pytest.mark.parametrize(
    "metric_case",
    [
        pytest.param("structural_validity", id="EVL-07"),
        pytest.param("syntax_validity", id="EVL-08"),
        pytest.param("pytest_collection", id="EVL-09"),
        pytest.param("runtime_pass_rate", id="EVL-10"),
        pytest.param("execution_duration", id="EVL-11"),
        pytest.param("line_coverage", id="EVL-12"),
        pytest.param("branch_coverage", id="EVL-13"),
        pytest.param("assertion_quality", id="EVL-14"),
        pytest.param("mutation_score", id="EVL-15"),
        pytest.param("generation_success_rate", id="EVL-16"),
    ],
)
def test_appendix_d_ten_metrics_states_lab3(metric_case: str) -> None:
    """Verify all 10 Appendix D evaluation metrics distinguish 0.0, N/A, FAILED, and TIMEOUT."""
    if metric_case == "structural_validity":
        zero = score_structural_validity(received_responses=2, schema_valid_responses=0)
        na = score_structural_validity(received_responses=0, schema_valid_responses=0)
        assert zero.state == MetricState.MEASURED and zero.numeric_value == 0.0
        assert na.state == MetricState.NOT_APPLICABLE and na.numeric_value is None
        return

    if metric_case == "syntax_validity":
        zero = score_syntax_validity(RunLifecycleStatus.COMPLETED, "def bad(:\n")
        na = score_syntax_validity(RunLifecycleStatus.COMPLETED, "", schema_valid=False)
        failed = check_metric_eligibility(MetricName.SYNTAX_VALIDITY, RunLifecycleStatus.FAILED)
        timeout = check_metric_eligibility(MetricName.SYNTAX_VALIDITY, RunLifecycleStatus.TIMEOUT)
        assert zero.state == MetricState.MEASURED and zero.numeric_value == 0.0
        assert na.state == MetricState.NOT_APPLICABLE and na.numeric_value is None
        assert failed is not None and failed.state == MetricState.FAILED
        assert timeout is not None and timeout.state == MetricState.TIMEOUT
        return

    if metric_case == "pytest_collection":
        zero = score_pytest_collection(
            syntax_valid_artifacts=1,
            trace=CollectionTracePayload(collected_count=0, collection_passed=False, verified=True),
            execution_enabled=True,
        )
        na = score_pytest_collection(syntax_valid_artifacts=1, trace=None, execution_enabled=False)
        failed = score_pytest_collection(
            syntax_valid_artifacts=1,
            trace=CollectionTracePayload(collected_count=0, runner_status="FAILED", verified=True),
            execution_enabled=True,
        )
        timeout = score_pytest_collection(
            syntax_valid_artifacts=1,
            trace=CollectionTracePayload(collected_count=0, runner_status="TIMEOUT", verified=True),
            execution_enabled=True,
        )
        assert zero.state == MetricState.MEASURED and zero.numeric_value == 0.0
        assert na.state == MetricState.NOT_APPLICABLE and na.numeric_value is None
        assert failed.state == MetricState.FAILED and failed.numeric_value is None
        assert timeout.state == MetricState.TIMEOUT and timeout.numeric_value is None
        return

    if metric_case == "runtime_pass_rate":
        zero = score_runtime_pass_rate(
            RuntimeExecutionPayload(passed=0, failed=2, error=0, skipped=1, verified=True),
            execution_enabled=True,
        )
        na = score_runtime_pass_rate(None, execution_enabled=False)
        failed = score_runtime_pass_rate(
            RuntimeExecutionPayload(passed=0, failed=0, error=0, runner_status="FAILED", verified=True),
            execution_enabled=True,
        )
        assert zero.state == MetricState.MEASURED and zero.numeric_value == 0.0
        assert na.state == MetricState.NOT_APPLICABLE and na.numeric_value is None
        assert failed.state == MetricState.FAILED and failed.numeric_value is None
        return

    if metric_case == "execution_duration":
        zero = score_execution_duration(
            RunnerDurationPayload(duration_ms=0, verified=True),
            execution_enabled=True,
        )
        na = score_execution_duration(None, execution_enabled=False)
        timeout = score_execution_duration(
            RunnerDurationPayload(duration_ms=None, runner_status="TIMEOUT", verified=True),
            execution_enabled=True,
        )
        assert zero.state == MetricState.MEASURED and zero.numeric_value == 0.0
        assert na.state == MetricState.NOT_APPLICABLE and na.numeric_value is None
        assert timeout.state == MetricState.TIMEOUT and timeout.numeric_value is None
        return

    if metric_case == "line_coverage":
        zero = score_line_coverage(
            RunLifecycleStatus.COMPLETED,
            CoverageTracePayload(covered_lines=0, total_lines=5, verified=True),
            execution_enabled=True,
        )
        na = score_line_coverage(RunLifecycleStatus.COMPLETED, None, execution_enabled=False)
        assert zero.state == MetricState.MEASURED and zero.numeric_value == 0.0
        assert na.state == MetricState.NOT_APPLICABLE and na.numeric_value is None
        return

    if metric_case == "branch_coverage":
        measurement = parse_coverage_report(
            {
                "files": {
                    "target.py": {
                        "executed_lines": [],
                        "missing_lines": [1],
                        "missing_branches": [[1, 2], [1, 3]],
                        "summary": {
                            "num_statements": 1,
                            "covered_lines": 0,
                            "num_branches": 2,
                            "covered_branches": 0,
                        },
                    }
                }
            },
            target_file="target.py",
        )
        zero = score_branch_coverage(RunLifecycleStatus.COMPLETED, measurement, execution_enabled=True)
        na = score_branch_coverage(RunLifecycleStatus.COMPLETED, None, execution_enabled=False)
        assert zero.state == MetricState.MEASURED and zero.numeric_value == 0.0
        assert na.state == MetricState.NOT_APPLICABLE and na.numeric_value is None
        return

    if metric_case == "assertion_quality":
        zero = score_assertion_quality(
            RunLifecycleStatus.COMPLETED,
            "def test_w():\n    assert 1 == 1\n",
            reviews=[{"assertion_id": "AST-01", "rubric_label": RubricLabel.WEAK}],
        )
        na = score_assertion_quality(RunLifecycleStatus.COMPLETED, "def test_w():\n    assert 1 == 1\n")
        assert zero.state == MetricState.MEASURED and zero.numeric_value == 0.0
        assert na.state == MetricState.NOT_APPLICABLE and na.numeric_value is None
        return

    if metric_case == "mutation_score":
        zero = score_mutation_results(
            RunLifecycleStatus.COMPLETED,
            {"verified": True, "mutants": [{"status": "SURVIVED"}, {"status": "EQUIVALENT"}]},
        )
        na = score_mutation_results(RunLifecycleStatus.COMPLETED, None, execution_enabled=False)
        assert zero.state == MetricState.MEASURED and zero.numeric_value == 0.0
        assert na.state == MetricState.NOT_APPLICABLE and na.numeric_value is None
        return

    zero = score_generation_success_rate(dispatched_calls=3, successful_calls=0)
    na = score_generation_success_rate(
        dispatched_calls=2, successful_calls=0, unverified_syntax_valid_calls=2
    )
    assert zero.state == MetricState.MEASURED and zero.numeric_value == 0.0
    assert na.state == MetricState.NOT_APPLICABLE and na.numeric_value is None


@pytest.mark.parametrize(
    "exec_case",
    [
        pytest.param("execution_input_lock_anti_spoofing", id="EXL-01"),
        pytest.param("python_ast_policy_fail_closed", id="EXL-02"),
        pytest.param("sandbox_disabled_double_gate", id="EXL-03"),
    ],
)
def test_execution_input_lock_and_python_ast_policy_lab3(exec_case: str, tmp_path: Path) -> None:
    """Verify execution snapshot input lock, anti-spoofing, Python AST policy, and SANDBOX_DISABLED gate."""
    if exec_case == "execution_input_lock_anti_spoofing":
        with pytest.raises(ValueError):
            ExecutionTriggerInput(generation_run_id=uuid.uuid4(), spoofed_field="nope")  # type: ignore[call-arg]
        assert OracleSource.UNAVAILABLE not in USABLE_SOURCES
        assert OracleSource.QUARANTINED not in USABLE_SOURCES

        with _sqlite_session_lab3() as db:
            now = datetime.now(UTC).replace(tzinfo=None)
            owner = User(email="exl01@example.com", password_digest="unused")
            db.add(owner)
            db.flush()
            project = Project(
                owner_id=owner.id, name="EXL01", current_revision=1, created_at=now, updated_at=now
            )
            db.add(project)
            db.flush()
            exp = Experiment(
                project_id=project.id, name="Exp", draft_config={}, created_at=now, updated_at=now
            )
            db.add(exp)
            db.flush()
            snap = ExperimentSnapshot(
                id=uuid.uuid4(),
                experiment_id=exp.id,
                project_id=project.id,
                snapshot_number=1,
                source_id=None,
                source_revision=None,
                source_sha256=None,
                frozen_code=None,
                frozen_functions=[{"name": "add", "line": 1}],
                dataset_id=uuid.uuid4(),
                dataset_revision=1,
                dataset_sha256="b" * 64,
                frozen_rows=[{"row_number": 2, "function_name": "add", "python_source": "def add(a, b): return a + b"}],
                frozen_selected_rows=[2],
                frozen_models=[{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
                frozen_parameters={"repeats": 1},
                frozen_prompts={},
                repeats=1,
                run_count=1,
                snapshot_sha256="e" * 64,
                created_at=now,
            )
            db.add(snap)
            db.flush()
            planned = ExperimentSnapshotRun(
                id=uuid.uuid4(),
                snapshot_id=snap.id,
                ordinal=1,
                target_source_sha256="a" * 64,
                function_name="add",
                function_line=1,
                provider="groq",
                model="llama-3.3-70b-versatile",
                strategy="L1",
                prompt_version=1,
                prompt_sha256="c" * 64,
                rendered_prompt_sha256="d" * 64,
                repeat_index=1,
                run_hash="e" * 64,
            )
            db.add(planned)
            db.flush()
            job = GenerationJob(
                project_id=project.id,
                snapshot_id=snap.id,
                request_id="req-1",
                status="COMPLETED",
                created_at=now,
                updated_at=now,
            )
            db.add(job)
            db.flush()
            run = GenerationRun(
                project_id=project.id,
                job_id=job.id,
                snapshot_id=snap.id,
                snapshot_run_id=planned.id,
                ordinal=1,
                function_name="add",
                provider="groq",
                model="llama-3.3-70b-versatile",
                strategy="L1",
                repeat_index=1,
                status="COMPLETED",
                parsed_code="def test_add():\n    assert add(1, 2) == 3\n",
                validation={"eligible": True, "collected_tests": ["test_add"]},
                created_at=now,
                updated_at=now,
            )
            db.add(run)
            db.commit()

            svc = ExecutionService(db)
            with pytest.raises(AppError) as rev_err:
                svc.trigger(
                    owner.id,
                    project.id,
                    ExecutionTriggerInput(generation_run_id=run.id, dataset_revision=99),
                )
            assert rev_err.value.code == ErrorCode.SNAPSHOT_IMMUTABLE
        return

    if exec_case == "python_ast_policy_fail_closed":
        safe = inspect_python("import math\n\ndef area(r: float) -> float:\n    return math.pi * r * r\n")
        assert [fn.name for fn in safe] == ["area"]
        for bad_code in (
            "def bad():\n    return eval('1+1')\n",
            "import os\ndef bad():\n    return os.getcwd()\n",
            "async def bad():\n    return 1\n",
        ):
            with pytest.raises(SourceUnsupportedError):
                inspect_python(bad_code)
        with pytest.raises(SourceSyntaxError):
            inspect_python("def broken(:\n")
        return

    launcher = get_launcher(enabled=True, security_review_id="", image="tql-sandbox:local")
    assert isinstance(launcher, DisabledLauncher)
    with pytest.raises(SandboxDisabledError):
        launcher.run(
            LaunchRequest(
                container_name="tql-exec-" + "c" * 32,
                workspace_host_path=str(tmp_path),
                command=["pytest", "-q"],
            ),
            lambda: False,
        )


@pytest.mark.parametrize(
    "cleanup_case",
    [
        pytest.param("uc13_transactional_cascade_and_active_guard", id="CLN-01"),
        pytest.param("cleanup_outbox_worker_reference_and_traversal", id="CLN-02"),
    ],
)
def test_uc13_cascade_delete_and_cleanup_outbox_lab3(cleanup_case: str, tmp_path: Path) -> None:
    """Verify UC-13 atomic cascade deletion, active-run conflict guard, and outbox worker safety."""
    if cleanup_case == "uc13_transactional_cascade_and_active_guard":
        with _sqlite_session_lab3() as db:
            now = datetime.now(UTC).replace(tzinfo=None)
            owner = User(email="cln01@example.com", password_digest="unused")
            db.add(owner)
            db.flush()
            project = Project(
                owner_id=owner.id, name="CLN01", current_revision=1, created_at=now, updated_at=now
            )
            db.add(project)
            db.flush()
            artifact_root = tmp_path / "artifacts"
            relpath = f"{project.id}/run-1.py"
            (artifact_root / str(project.id)).mkdir(parents=True, exist_ok=True)
            (artifact_root / relpath).write_text("def test_x():\n    assert True\n", encoding="utf-8")

            exp = Experiment(
                project_id=project.id, name="E", draft_config={}, created_at=now, updated_at=now
            )
            db.add(exp)
            db.flush()
            snap = ExperimentSnapshot(
                id=uuid.uuid4(),
                experiment_id=exp.id,
                project_id=project.id,
                snapshot_number=1,
                source_id=uuid.uuid4(),
                source_revision=1,
                source_sha256="a" * 64,
                frozen_code="def f(): return 1",
                frozen_functions=[{"name": "f", "line": 1}],
                frozen_models=[],
                frozen_parameters={},
                frozen_prompts={},
                repeats=1,
                run_count=1,
                snapshot_sha256="b" * 64,
                created_at=now,
            )
            db.add(snap)
            db.flush()
            planned = ExperimentSnapshotRun(
                id=uuid.uuid4(),
                snapshot_id=snap.id,
                ordinal=1,
                target_source_sha256="a" * 64,
                function_name="f",
                function_line=1,
                provider="groq",
                model="llama-3.3-70b-versatile",
                strategy="L1",
                prompt_version=1,
                prompt_sha256="c" * 64,
                rendered_prompt_sha256="d" * 64,
                repeat_index=1,
                run_hash="e" * 64,
            )
            db.add(planned)
            db.flush()
            job = GenerationJob(
                project_id=project.id,
                snapshot_id=snap.id,
                request_id="req-cln",
                status="COMPLETED",
                created_at=now,
                updated_at=now,
            )
            db.add(job)
            db.flush()
            run = GenerationRun(
                project_id=project.id,
                job_id=job.id,
                snapshot_id=snap.id,
                snapshot_run_id=planned.id,
                ordinal=1,
                function_name="f",
                provider="groq",
                model="llama-3.3-70b-versatile",
                strategy="L1",
                repeat_index=1,
                status="COMPLETED",
                artifact_relpath=relpath,
                artifact_sha256="c" * 64,
                created_at=now,
                updated_at=now,
            )
            db.add(run)
            db.flush()
            execution = Execution(
                project_id=project.id,
                generation_run_id=run.id,
                suite_name="Suite",
                status="RUNNING",
                created_at=now,
                updated_at=now,
            )
            db.add(execution)
            db.commit()

            svc = ReportingService(db, artifact_dir=artifact_root, enqueue_cleanup_fn=None)
            with pytest.raises(AppError) as active_err:
                svc.delete_run_result(owner.id, project.id, run.id)
            assert active_err.value.code == ErrorCode.RUN_INVALID_STATE

            execution.status = "COMPLETED"
            db.commit()
            summary = svc.delete_run_result(owner.id, project.id, run.id)
            assert summary.total_runs == 0
            assert db.get(GenerationRun, run.id) is None
            assert db.get(Execution, execution.id) is None
            outbox = db.scalar(
                select(ArtifactCleanupOutbox).where(ArtifactCleanupOutbox.run_id == run.id)
            )
            assert outbox is not None and outbox.relpath == relpath
            assert db.scalar(select(AuditEvent).where(AuditEvent.resource_id == run.id)) is not None
        return

    with _sqlite_session_lab3() as db:
        now = datetime.now(UTC).replace(tzinfo=None)
        owner = User(email="cln02@example.com", password_digest="unused")
        db.add(owner)
        db.flush()
        project = Project(
            owner_id=owner.id, name="CLN02", current_revision=1, created_at=now, updated_at=now
        )
        db.add(project)
        db.flush()

        artifact_root = tmp_path / "artifacts"
        proj_dir = artifact_root / str(project.id)
        proj_dir.mkdir(parents=True, exist_ok=True)
        orphan_file = proj_dir / "orphan.py"
        orphan_file.write_text("assert 1 == 1\n", encoding="utf-8")
        kept_file = proj_dir / "kept.py"
        kept_file.write_text("assert 2 == 2\n", encoding="utf-8")

        ReportingService(db, artifact_dir=artifact_root, enqueue_cleanup_fn=None).record_run_result(
            owner.id,
            project.id,
            ReportRunCreateInput(
                source_sha256="a" * 64,
                suite_name="Kept",
                provider="groq",
                model="llama-3.3-70b-versatile",
                strategy="L1",
                status="COMPLETED",
                artifact_relpath=f"{project.id}/kept.py",
                artifact_sha256="b" * 64,
            ),
        )
        o_del = ArtifactCleanupOutbox(
            project_id=project.id,
            relpath=f"{project.id}/orphan.py",
            reason="run_deleted",
            status=ArtifactCleanupStatus.PENDING.value,
            attempts=0,
            max_attempts=5,
            created_at=now,
            updated_at=now,
        )
        o_skip = ArtifactCleanupOutbox(
            project_id=project.id,
            relpath=f"{project.id}/kept.py",
            reason="run_deleted",
            status=ArtifactCleanupStatus.PENDING.value,
            attempts=0,
            max_attempts=5,
            created_at=now,
            updated_at=now,
        )
        o_bad = ArtifactCleanupOutbox(
            project_id=project.id,
            relpath=f"{project.id}/../escape.py",
            reason="run_deleted",
            status=ArtifactCleanupStatus.PENDING.value,
            attempts=0,
            max_attempts=5,
            created_at=now,
            updated_at=now,
        )
        db.add_all([o_del, o_skip, o_bad])
        db.commit()

        worker = ArtifactCleanupWorker(db, artifact_dir=artifact_root)
        assert worker.process_item(o_del.id).status == ArtifactCleanupStatus.COMPLETED.value
        assert not orphan_file.exists()
        assert worker.process_item(o_skip.id).status == ArtifactCleanupStatus.SKIPPED.value
        assert kept_file.exists()
        assert worker.process_item(o_bad.id).status == ArtifactCleanupStatus.FAILED.value


@pytest.mark.parametrize(
    "retention_case",
    [
        pytest.param("retention_90_30_and_safe_backup_dir", id="RET-01"),
        pytest.param("csv_only_backup_export_and_restore_roundtrip", id="RET-02"),
    ],
)
def test_retention_and_csv_only_backup_lab3(retention_case: str, tmp_path: Path) -> None:
    """Verify 90/30d retention cleanup, unsafe backup dir rejection, and CSV_ONLY backup round-trip."""
    if retention_case == "retention_90_30_and_safe_backup_dir":
        with pytest.raises(AppError) as bad_dir:
            validate_backup_storage_dir(Path(__file__).resolve().parent)
        assert bad_dir.value.code == ErrorCode.ACCESS_DENIED

        backup_dir = tmp_path / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        old_json = backup_dir / "old-backup.json"
        fresh_json = backup_dir / "fresh-backup.json"
        old_json.write_text("{}", encoding="utf-8")
        fresh_json.write_text("{}", encoding="utf-8")
        now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
        old_ts = (now - timedelta(days=31)).timestamp()
        fresh_ts = (now - timedelta(days=5)).timestamp()
        os.utime(old_json, (old_ts, old_ts))
        os.utime(fresh_json, (fresh_ts, fresh_ts))

        with _sqlite_session_lab3() as db:
            now_naive = now.replace(tzinfo=None)
            owner = User(email="ret01@example.com", password_digest="unused")
            db.add(owner)
            db.flush()
            project = Project(
                owner_id=owner.id,
                name="RET01",
                current_revision=1,
                created_at=now_naive,
                updated_at=now_naive,
            )
            db.add(project)
            db.flush()
            db.add_all(
                [
                    AuditEvent(
                        action="project.created",
                        user_id=owner.id,
                        resource_id=project.id,
                        created_at=now_naive - timedelta(days=91),
                    ),
                    AuditEvent(
                        action="project.updated",
                        user_id=owner.id,
                        resource_id=project.id,
                        created_at=now_naive - timedelta(days=10),
                    ),
                ]
            )
            db.commit()
            out = RetentionService(
                db,
                backup_storage_dir=backup_dir,
                artifact_storage_dir=tmp_path / "artifacts",
            ).run_retention_cleanup(now=now)
            assert out.pruned_audit_events == 1
            assert out.pruned_backup_archives == 1
            assert not old_json.exists()
            assert fresh_json.exists()
        return

    with _sqlite_session_lab3() as db:
        now = datetime.now(UTC).replace(tzinfo=None)
        owner = User(email="ret02@example.com", password_digest="unused")
        db.add(owner)
        db.flush()
        project = Project(
            owner_id=owner.id, name="CSV Backup", current_revision=1, created_at=now, updated_at=now
        )
        db.add(project)
        db.flush()
        code = "def add(a: int, b: int) -> int:\n    return a + b\n"
        sha = hashlib.sha256(code.encode("utf-8")).hexdigest()
        dataset = Dataset(project_id=project.id, current_revision=1, created_at=now, updated_at=now)
        db.add(dataset)
        db.flush()
        ds_ver = DatasetVersion(
            dataset_id=dataset.id,
            revision=1,
            sha256="a" * 64,
            input_rows=[],
            rows=[{"row_number": 2, "function_name": "add", "python_source": code, "status": "valid"}],
            selected_rows=[2],
            created_at=now,
        )
        db.add(ds_ver)
        exp = Experiment(
            project_id=project.id,
            name="CSV Exp",
            draft_config={
                "dataset_id": str(dataset.id),
                "dataset_revision": 1,
                "function_names": ["add"],
                "models": [{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
                "strategies": ["L1"],
                "repeats": 1,
            },
            created_at=now,
            updated_at=now,
        )
        db.add(exp)
        db.flush()
        snap_id = uuid.uuid4()
        snap = ExperimentSnapshot(
            id=snap_id,
            experiment_id=exp.id,
            project_id=project.id,
            snapshot_number=1,
            source_id=None,
            source_revision=None,
            source_sha256=None,
            frozen_code=None,
            frozen_functions=[{"name": "add", "line": 1}],
            dataset_id=dataset.id,
            dataset_revision=1,
            dataset_sha256="a" * 64,
            frozen_rows=[
                {"row_number": 2, "function_name": "add", "python_source": code, "target_source_sha256": sha}
            ],
            frozen_selected_rows=[2],
            frozen_models=[{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
            frozen_parameters={"repeats": 1},
            frozen_prompts={},
            repeats=1,
            run_count=1,
            snapshot_sha256="c" * 64,
            created_at=now,
        )
        planned = ExperimentSnapshotRun(
            id=uuid.uuid4(),
            snapshot_id=snap_id,
            ordinal=1,
            target_source_sha256=sha,
            function_name="add",
            function_line=1,
            provider="groq",
            model="llama-3.3-70b-versatile",
            strategy="L1",
            prompt_version=1,
            prompt_sha256="c" * 64,
            rendered_prompt_sha256="d" * 64,
            repeat_index=1,
            run_hash="e" * 64,
        )
        snap.snapshot_sha256 = compute_snapshot_hash(snap, [planned])
        db.add(snap)
        db.flush()
        db.add(planned)
        db.commit()

        bundle = export_project_backup(db, owner.id, project.id, artifact_dir=tmp_path / "artifacts")
        assert "provider_credentials" not in bundle
        assert bundle["snapshots"][0]["source_id"] is None
        _verify_bundle_integrity(bundle)
        restored = restore_project_backup(db, owner.id, bundle)
        assert restored.restored_snapshots == 1


@pytest.mark.parametrize(
    "redact_case",
    [
        pytest.param("redact_provider_tokens_and_bearer_headers", id="RED-01"),
        pytest.param("lab3_scripts_contain_no_real_secrets", id="RED-02"),
    ],
)
def test_secret_redaction_and_zero_leak_lab3(redact_case: str) -> None:
    """Verify secret redaction patterns and zero real credentials in Lab 3 automation scripts."""
    if redact_case == "redact_provider_tokens_and_bearer_headers":
        samples = (
            "Authorization: Bearer gsk_synthetic_test_token_1234567890",
            "key=sk-or-v1-synthetic-0123456789abcdef0123456789",
            "google=AIzaSySyntheticTestKey0123456789abcdef",
        )
        for sample in samples:
            masked = redact_secrets(sample)
            assert masked != sample
            assert "synthetic" not in masked.lower()
        return

    root = Path(__file__).resolve().parent
    for rel in ("Lab3_AuthService_Automation.py", "outputs/backend-labs-latest/refresh_inputs.py"):
        content = (root / rel).read_text(encoding="utf-8")
        assert re.search(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", content) is None
        assert "postgresql+psycopg://" + "prod" not in content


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
