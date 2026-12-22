"""SRS v1.2 boundary cases shared across import, generation, evaluation and audit."""

import json
import logging
import uuid

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.exceptions import AppError, ErrorCode
from app.core.logging import REDACTED, RedactingLogFilter
from app.infrastructure.llm import ProviderRegistry
from app.modules.audit.backup import _scrub_value
from app.modules.audit.retention import RetentionService
from app.modules.datasets.service import validate_rows
from app.modules.evaluation.validity import (
    is_response_structurally_valid,
    validate_generated_test_code,
)
from app.modules.execution.oracle import ReferenceObservation, resolve_rows
from app.modules.experiments.schemas import ExperimentConfigInput
from app.modules.generation.artifacts import check_generated_output
from app.modules.prompts.renderer import scrub_text
from app.modules.reporting.csv_export import sanitize_csv_cell
from app.modules.sources.policy import SourceInputError, inspect_python


def test_csv_source_preview_and_json_types():
    code = "def f(): return 3\n#" + "x" * 500
    rows = validate_rows([
        {"row_number": n, "function_name": "f", "python_source": code, "expected_output": cell}
        for n, cell in enumerate(['"3"', '""', "null", "[true]"], 2)
    ] + [{"row_number": 6, "function_name": "f"}], reference_code="def f(): return 3")
    assert rows[0]["has_embedded_source"] is True
    assert rows[0]["embedded_source_preview"] == code[:500]
    assert rows[-1]["has_embedded_source"] is False
    assert rows[-1]["source_origin"] == "reference"
    assert rows[-1]["embedded_source_preview"] is None
    result = resolve_rows(
        rows, references={n: ReferenceObservation(output=v)
                          for n, v in enumerate(["3", "''", "None", "[1]", "3"], 2)},
        dataset_id=None, dataset_revision=None, dataset_sha256=None, reference_source_sha256=None,
    )
    assert [r["source"] for r in result["rows"]] == [
        "QUARANTINED", "DATASET_VERIFIED", "DATASET_VERIFIED", "QUARANTINED", "REFERENCE_OBSERVED"
    ]


@pytest.mark.parametrize("field", ["source_revision", "dataset_revision", "repeats"])
def test_experiment_integers_reject_booleans(field):
    config = dict(source_id=uuid.uuid4(), source_revision=1, dataset_id=uuid.uuid4(),
                  dataset_revision=1, function_names=["f"], strategies=["L1"],
                  models=[{"provider": "groq", "model": "m"}])
    with pytest.raises(ValidationError):
        ExperimentConfigInput.model_validate({**config, field: True})


@pytest.mark.parametrize("field,limit", [("log_audit_retention_days", 90), ("backup_retention_days", 30)])
def test_settings_and_service_overrides_enforce_retention_ceiling(db, field, limit):
    with pytest.raises(ValidationError):
        Settings(**{field: limit + 1})
    for overrides in ({field: limit + 1}, {"settings": Settings().model_copy(update={field: limit + 1})}):
        with pytest.raises(AppError) as error:
            RetentionService(db, **overrides)
        assert error.value.code == ErrorCode.INPUT_INVALID


def test_provider_overrides_reject_insecure_and_ambiguous_urls():
    for url in ("http://localhost:11434/v1", "http://127.0.0.1", "http://[::1]:8080",
                "http://mock_llm:8080/openai/v1", "http://mock-llm", "https://example.test"):
        ProviderRegistry.default(Settings(groq_base_url=url))
    for url in ("http://example.test", "http://localhost.example", "http://localhost@host",
                "https:///v1", "http://api.openai.com", "http://[2001:db8::1]",
                "http://api%2eexample", "http://2130706433", "http://0x7f000001"):
        with pytest.raises(ValidationError):
            Settings(groq_base_url=url)
        with pytest.raises(ValueError):
            ProviderRegistry.default(Settings().model_copy(update={"gemini_base_url": url}))


@pytest.mark.parametrize("field", ["api_key", "secret", "token", "password", "authorization", "credential"])
def test_recursive_redaction_across_storage_and_logs(field):
    marker = "synthetic-private-value"
    payload = {"outer": [{field: {"inner": [marker]}}, f"{field}={marker}"]}
    record = logging.LogRecord("test", logging.INFO, "", 1, "%s", (payload,), None)
    RedactingLogFilter().filter(record)
    for rendered in (record.getMessage(), str(_scrub_value(payload)), scrub_text(json.dumps(payload)),
                     sanitize_csv_cell(payload), sanitize_csv_cell(f"{field}={marker}")):
        assert marker not in rendered and REDACTED in rendered
    assert marker in str(payload)


def test_source_boundaries_and_safe_string_replacement():
    name = "f" * 128
    assert inspect_python(f"def {name}(s): return s.replace('a', 'b')")[0].name == name
    with pytest.raises(SourceInputError):
        inspect_python(f"def {name}x(): pass")


def test_strict_frozen_schema_overrides_stale_validation_and_preserves_syntax_stage():
    code = "def test_f(): assert f() == 1"
    schema = {"type": "object", "properties": {"test_code": {"type": "string", "minLength": 1}},
              "required": ["test_code"], "additionalProperties": False}
    assert check_generated_output(json.dumps({"test_code": code}), "f", schema).eligible
    for bad in (code, '{"test_code":""}', '{"test_code":"x", "other":true}', '{"cases":[]}',
                '{"test_code":1}', '{"test_code":"one","test_code":"two"}'):
        assert check_generated_output(bad, "f", schema).failed_stage == "parsed"
        assert not is_response_structurally_valid(
            bad, output_schema=schema, validation={"schema_valid": True}
        )[0]
    cases = {"type": "object", "required": ["cases"], "properties": {"cases": {"type": "array"}}}
    assert not is_response_structurally_valid(code, output_schema=cases)[0]
    assert is_response_structurally_valid('{"cases":[]}', output_schema=cases) == (True, None, None)
    assert check_generated_output("def test_f():\n    break\n    assert f()", "f").failed_stage == "syntax_valid"


@pytest.mark.parametrize("code,valid", [
    ("def test_f(): f()", False),
    ("def test_f():\n    def nested(): assert f()", False),
    ("f()\ndef test_f(): assert f()", False),
    ("def test_f(x=f()): assert f()", False),
    ("def test_f():\n    with pytest.raises(ValueError): f()", True),
    ("def test_f():\n    with pytest.warns(UserWarning): f()", True),
])
def test_only_asserting_tests_call_the_target(code, valid):
    assert validate_generated_test_code(code, target_function="f").is_valid is valid
    assert check_generated_output(code, "f").eligible is valid
