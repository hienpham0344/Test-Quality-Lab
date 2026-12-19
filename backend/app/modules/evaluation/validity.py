"""Static Python code extractor, AST test structure validator, and generation success (FR-EVL-005, Issue #55)."""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.core.python_syntax import parse_artifact
from app.modules.evaluation.eligibility import (
    MetricOutcome,
    MetricState,
    RunLifecycleStatus,
    normalize_run_status,
)
from app.modules.evaluation.models import MetricName

_FENCED_PYTHON_RE = re.compile(r"```(?:python|py)[ \t]*\r?\n(.*?)```", re.IGNORECASE | re.DOTALL)
_FENCED_GENERIC_RE = re.compile(r"```[ \t]*\r?\n(.*?)```", re.DOTALL)
_PYTHON_CODE_SIGNAL_RE = re.compile(
    r"(?:^\s*(?:def|async\s+def|class|import|from|assert|@|return|raise|with|for|while|if|try)\b)",
    re.MULTILINE,
)


@dataclass(frozen=True)
class ExtractedPythonCode:
    code: str
    extracted_from_fence: bool


@dataclass(frozen=True)
class ValidityAnalysis:
    is_valid: bool
    syntax_valid: bool
    structure_valid: bool
    target_referenced: bool | None
    extracted_code: str
    extracted_from_fence: bool
    test_functions: list[str]
    empty_test_functions: list[str]
    syntax_error: str | None
    reason: str | None


def extract_python_code(raw_output: str | None) -> ExtractedPythonCode:
    """Statically extract Python test code from markdown fences or raw text."""
    if raw_output is None:
        return ExtractedPythonCode(code="", extracted_from_fence=False)

    stripped = raw_output.strip()
    if not stripped:
        return ExtractedPythonCode(code="", extracted_from_fence=False)

    # Legacy records may contain only the raw JSON wrapper, which is itself valid Python.
    if stripped.startswith("{") and '"test_module"' in stripped:
        try:
            wrapper = json.loads(stripped)
        except (ValueError, RecursionError):
            wrapper = None
        if isinstance(wrapper, dict) and "test_module" in wrapper:
            module = wrapper["test_module"]
            raw_output = module if isinstance(module, str) else ""
            stripped = raw_output.strip()

    # If the text does not start with a markdown fence and already parses as valid Python AST,
    # preserve it as raw Python so embedded backticks inside string literals are untouched.
    if not stripped.startswith("```"):
        try:
            ast.parse(stripped)
            return ExtractedPythonCode(code=stripped, extracted_from_fence=False)
        except SyntaxError:
            pass

    py_blocks = [match.group(1).strip() for match in _FENCED_PYTHON_RE.finditer(raw_output)]
    py_blocks = [block for block in py_blocks if block]
    if py_blocks:
        return ExtractedPythonCode(code="\n\n".join(py_blocks), extracted_from_fence=True)

    generic_blocks = [match.group(1).strip() for match in _FENCED_GENERIC_RE.finditer(raw_output)]
    generic_blocks = [block for block in generic_blocks if block]
    if generic_blocks:
        return ExtractedPythonCode(code="\n\n".join(generic_blocks), extracted_from_fence=True)

    # Unclosed leading fence fallback (e.g. truncated LLM completion)
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        body_lines = lines[1:]
        if body_lines and body_lines[-1].strip() == "```":
            body_lines = body_lines[:-1]
        return ExtractedPythonCode(code="\n".join(body_lines).strip(), extracted_from_fence=True)

    return ExtractedPythonCode(code=stripped, extracted_from_fence=False)


def iter_test_functions(tree: ast.Module) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Return top-level and Test*-class test_* function definitions in source order."""
    found: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
            "test_"
        ):
            found.append(node)
        elif isinstance(node, ast.ClassDef):
            for member in node.body:
                if isinstance(
                    member, (ast.FunctionDef, ast.AsyncFunctionDef)
                ) and member.name.startswith("test_"):
                    found.append(member)
    return found


def _is_placeholder_stmt(stmt: ast.stmt) -> bool:
    if isinstance(stmt, ast.Pass):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
        if stmt.value.value is Ellipsis:
            return True
    return False


def is_non_empty_test_body(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Return False when a test body contains only a docstring, pass, or ellipsis."""
    stmts = list(fn.body)
    if (
        stmts
        and isinstance(stmts[0], ast.Expr)
        and isinstance(stmts[0].value, ast.Constant)
        and isinstance(stmts[0].value.value, str)
    ):
        stmts = stmts[1:]
    if not stmts:
        return False
    return any(not _is_placeholder_stmt(stmt) for stmt in stmts)


def _body_nodes(fn: ast.FunctionDef | ast.AsyncFunctionDef):
    pending: list[ast.AST] = list(fn.body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        yield node
        pending.extend(ast.iter_child_nodes(node))


def _has_assertion(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for node in _body_nodes(fn):
        if isinstance(node, ast.Assert):
            return True
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"raises", "warns"}
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "pytest"):
            return True
    return False


def _references_target_function(tree: ast.Module, target_function: str) -> bool:
    """Only calls in test bodies count. Defaults and decorators execute on import."""
    tests = {node for fn in iter_test_functions(tree) for node in _body_nodes(fn)}
    linked = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        def target(expr: ast.expr) -> bool:
            return (isinstance(expr, ast.Name) and expr.id == target_function) or (
                isinstance(expr, ast.Attribute) and expr.attr == target_function
            )
        if target(node.func) and node not in tests:
            return False
        if node in tests and (target(node.func) or any(target(arg) for arg in node.args)):
            linked = True
    return linked


def validate_generated_test_code(
    raw_output: str | None,
    *,
    target_function: str | None = None,
) -> ValidityAnalysis:
    """Statically parse and validate generated Python pytest code using ast.parse()."""
    extracted = extract_python_code(raw_output)
    if not extracted.code:
        return ValidityAnalysis(
            is_valid=False,
            syntax_valid=False,
            structure_valid=False,
            target_referenced=False if target_function else None,
            extracted_code="",
            extracted_from_fence=extracted.extracted_from_fence,
            test_functions=[],
            empty_test_functions=[],
            syntax_error=None,
            reason="Generated output is empty",
        )

    try:
        tree = parse_artifact(extracted.code)
    except (SyntaxError, ValueError, RecursionError, OverflowError) as exc:
        err_detail = f"Line {exc.lineno}: {exc.msg}" if isinstance(exc, SyntaxError) else "Invalid module"
        return ValidityAnalysis(
            is_valid=False,
            syntax_valid=False,
            structure_valid=False,
            target_referenced=False if target_function else None,
            extracted_code=extracted.code,
            extracted_from_fence=extracted.extracted_from_fence,
            test_functions=[],
            empty_test_functions=[],
            syntax_error=err_detail,
            reason=f"Python syntax error ({err_detail})",
        )

    test_nodes = iter_test_functions(tree)
    valid_tests: list[str] = []
    empty_tests: list[str] = []
    for fn in test_nodes:
        if is_non_empty_test_body(fn) and _has_assertion(fn):
            valid_tests.append(fn.name)
        else:
            empty_tests.append(fn.name)

    if not test_nodes:
        return ValidityAnalysis(
            is_valid=False,
            syntax_valid=True,
            structure_valid=False,
            target_referenced=None,
            extracted_code=extracted.code,
            extracted_from_fence=extracted.extracted_from_fence,
            test_functions=[],
            empty_test_functions=[],
            syntax_error=None,
            reason="Generated code contains no 'def test_*' functions",
        )

    if empty_tests:
        names = ", ".join(empty_tests)
        return ValidityAnalysis(
            is_valid=False,
            syntax_valid=True,
            structure_valid=False,
            target_referenced=None,
            extracted_code=extracted.code,
            extracted_from_fence=extracted.extracted_from_fence,
            test_functions=valid_tests,
            empty_test_functions=empty_tests,
            syntax_error=None,
            reason=f"Placeholder pass/... or test bodies without assertions are structurally invalid: {names}",
        )

    cleaned_target = target_function.strip() if target_function else None
    target_ref: bool | None = None
    if cleaned_target:
        target_ref = _references_target_function(tree, cleaned_target)
        if not target_ref:
            return ValidityAnalysis(
                is_valid=False,
                syntax_valid=True,
                structure_valid=True,
                target_referenced=False,
                extracted_code=extracted.code,
                extracted_from_fence=extracted.extracted_from_fence,
                test_functions=valid_tests,
                empty_test_functions=[],
                syntax_error=None,
                reason=f"Generated tests do not call target function '{cleaned_target}'",
            )

    return ValidityAnalysis(
        is_valid=True,
        syntax_valid=True,
        structure_valid=True,
        target_referenced=target_ref,
        extracted_code=extracted.code,
        extracted_from_fence=extracted.extracted_from_fence,
        test_functions=valid_tests,
        empty_test_functions=[],
        syntax_error=None,
        reason=None,
    )


_JSON_TYPE_CHECKS: dict[str, Any] = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON fields")
    return result


def _minimal_schema_check(instance: Any, schema: Mapping[str, Any], path: str = "$") -> str | None:
    """Dependency-free subset of JSON Schema (type, required, properties, items, enum)."""
    supported = {"type", "required", "properties", "items", "enum", "const", "additionalProperties",
                 "minLength", "maxLength", "minItems", "maxItems", "minProperties", "maxProperties",
                 "minimum", "maximum", "title", "description", "examples", "default", "$schema"}
    if schema.keys() - supported:
        return "Schema requires the jsonschema validator"
    if "const" in schema and instance != schema["const"]:
        return f"{path} must match const"
    for kind, suffix in ((str, "Length"), (list, "Items"), (dict, "Properties")):
        if isinstance(instance, kind) and not (
            schema.get("min" + suffix, 0) <= len(instance) <= schema.get("max" + suffix, len(instance))
        ):
            return f"{path} violates size limits"
    if type(instance) in (float, int) and not (
        schema.get("minimum", instance) <= instance <= schema.get("maximum", instance)
    ):
        return f"{path} violates numeric limits"
    expected = schema.get("type")
    if isinstance(expected, str):
        check = _JSON_TYPE_CHECKS.get(expected)
        if check is not None and not check(instance):
            return f"{path} must be of type '{expected}'"
    elif isinstance(expected, list):
        if not any(_JSON_TYPE_CHECKS.get(t, lambda _v: False)(instance) for t in expected):
            return f"{path} must be one of types {expected}"
    enum = schema.get("enum")
    if isinstance(enum, list) and instance not in enum:
        return f"{path} must be one of {enum}"
    if isinstance(instance, dict):
        for key in schema.get("required") or []:
            if key not in instance:
                return f"{path}.{key} is required"
        props = schema.get("properties", {})
        for key, value in instance.items():
            sub = props.get(key, schema.get("additionalProperties", True))
            if sub is False:
                return f"{path}.{key} is forbidden"
            if isinstance(sub, Mapping):
                err = _minimal_schema_check(value, sub, f"{path}.{key}")
                if err:
                    return err
    if isinstance(instance, list) and instance and schema.get("items") is False:
        return f"{path} must be empty"
    if isinstance(instance, list) and isinstance(schema.get("items"), Mapping):
        for idx, item in enumerate(instance):
            err = _minimal_schema_check(item, schema["items"], f"{path}[{idx}]")
            if err:
                return err
    return None


def _validate_against_output_schema(instance: Any, schema: Mapping[str, Any]) -> str | None:
    try:
        from jsonschema.validators import validator_for  # type: ignore[import-untyped]
    except ImportError:
        return _minimal_schema_check(instance, schema)
    try:
        from referencing import Registry
        cls = validator_for(dict(schema))
        cls.check_schema(dict(schema))
        validator = cls(dict(schema), registry=Registry())
        error = next(iter(validator.iter_errors(instance)), None)
    except Exception as exc:  # noqa: BLE001 — a broken schema never validates a response
        return f"invalid output_schema ({type(exc).__name__})"
    return error.message if error is not None else None


def is_response_structurally_valid(
    raw_output: str | None,
    *,
    output_schema: Mapping[str, Any] | None = None,
    validation: Mapping[str, Any] | None = None,
) -> tuple[bool, str | None, str | None]:
    """Determine if a received LLM response conforms to the structural response protocol.

    Returns (schema_valid, extracted_artifact_code, reason).
    """
    if validation is not None and output_schema is None:
        if "schema_valid" in validation:
            ok = bool(validation["schema_valid"])
            extracted = extract_python_code(raw_output)
            return ok, (extracted.code if ok and extracted.code.strip() else None), (
                None if ok else str(validation.get("reason") or "Response failed output_schema validation")
            )
        stages = validation.get("stages")
        if isinstance(stages, Mapping) and "parsed" in stages:
            if stages.get("parsed") != "PASSED":
                return False, None, str(validation.get("reason") or "Response failed structural extraction")
            extracted = extract_python_code(raw_output)
            if extracted.extracted_from_fence:
                return True, extracted.code, None
            if stages.get("syntax_valid") == "PASSED":
                return True, extracted.code, None
            if extracted.code and _PYTHON_CODE_SIGNAL_RE.search(extracted.code):
                return True, extracted.code, None
            return False, None, "Received response does not conform to pytest module structure"

    if raw_output is None:
        return False, None, "No response payload received"
    stripped = raw_output.strip()
    if not stripped:
        return False, None, "Received empty response payload"

    if output_schema is not None:
        try:
            parsed_json = json.loads(stripped, object_pairs_hook=_unique_fields)
            json.dumps(parsed_json, allow_nan=False, ensure_ascii=False).encode()
        except (ValueError, RecursionError) as exc:
            return False, None, f"Response is not valid JSON matching output_schema ({exc})"
        if not isinstance(parsed_json, dict):
            return False, None, "JSON response must be an object matching output_schema"
        schema_error = _validate_against_output_schema(parsed_json, output_schema)
        if schema_error is not None:
            return False, None, f"Response failed output_schema validation: {schema_error}"
        for candidate_key in ("test_module", "test_code", "pytest_code", "code", "module"):
            val = parsed_json.get(candidate_key)
            if isinstance(val, str) and val.strip():
                code = extract_python_code(val).code
                if code.strip():
                    return True, code, None
        if "test_module" in parsed_json:
            return False, None, "Response contains no Python test module"
        return True, None, None

    extracted = extract_python_code(raw_output)
    code = extracted.code.strip()
    if not code or len(code) > 200_000:
        return False, None, "Response did not yield an extractable Python module within size limits"
    if extracted.extracted_from_fence:
        return True, extracted.code, None
    try:
        ast.parse(code)
        return True, extracted.code, None
    except SyntaxError:
        if _PYTHON_CODE_SIGNAL_RE.search(code):
            return True, extracted.code, None
        return False, None, "Response contains unstructured prose instead of a pytest module"


def score_structural_validity(
    *,
    received_responses: int,
    schema_valid_responses: int,
    schema_version: str | None = None,
    reason: str | None = None,
) -> MetricOutcome:
    """Appendix D #1: schema_valid_responses / received_responses * 100 (0 received -> N/A)."""
    if received_responses < 0 or schema_valid_responses < 0 or schema_valid_responses > received_responses:
        raise ValueError("Invalid structural validity counts")
    details = {
        "unit": "percent",
        "received_responses": received_responses,
        "schema_valid_responses": schema_valid_responses,
        "schema_version": schema_version,
    }
    if received_responses == 0:
        return MetricOutcome(
            metric_name=MetricName.STRUCTURAL_VALIDITY,
            state=MetricState.NOT_APPLICABLE,
            numeric_value=None,
            numerator=0,
            denominator=0,
            reason=reason or "No LLM response was received",
            details=details,
        )
    pct = round((schema_valid_responses / received_responses) * 100.0, 2)
    return MetricOutcome(
        metric_name=MetricName.STRUCTURAL_VALIDITY,
        state=MetricState.MEASURED,
        numeric_value=pct,
        numerator=schema_valid_responses,
        denominator=received_responses,
        reason=(
            None
            if schema_valid_responses == received_responses
            else (reason or "One or more received responses failed structural validation")
        ),
        details=details,
    )


def score_syntax_validity(
    run_status: RunLifecycleStatus | str,
    raw_output: str | None,
    *,
    target_function: str | None = None,
    failure_reason: str | None = None,
    schema_valid: bool | None = None,
) -> MetricOutcome:
    """Appendix D #2: ast.parse-valid artifacts / parsed artifacts * 100 (pure Python syntax separated from target linkage)."""
    status = normalize_run_status(run_status)
    if status in {
        RunLifecycleStatus.QUEUED,
        RunLifecycleStatus.PENDING,
        RunLifecycleStatus.RUNNING,
        RunLifecycleStatus.PAUSED,
        RunLifecycleStatus.CANCELLING,
        RunLifecycleStatus.CANCELLED,
    } and not (raw_output and raw_output.strip()):
        return MetricOutcome(
            metric_name=MetricName.SYNTAX_VALIDITY,
            state=MetricState.NOT_APPLICABLE,
            numeric_value=None,
            numerator=0,
            denominator=0,
            reason=f"Run is in state '{status.value}' and produced no parsed artifact",
            details={"unit": "percent"},
        )

    if schema_valid is False or raw_output is None or not raw_output.strip():
        return MetricOutcome(
            metric_name=MetricName.SYNTAX_VALIDITY,
            state=MetricState.NOT_APPLICABLE,
            numeric_value=None,
            numerator=0,
            denominator=0,
            reason=failure_reason or "No artifact extracted from a schema-valid response",
            details={"unit": "percent", "syntax_valid": False},
        )

    extracted = extract_python_code(raw_output)
    if not extracted.code.strip():
        return MetricOutcome(
            metric_name=MetricName.SYNTAX_VALIDITY,
            state=MetricState.NOT_APPLICABLE,
            numeric_value=None,
            numerator=0,
            denominator=0,
            reason="No Python artifact could be extracted from response",
            details={"unit": "percent", "syntax_valid": False},
        )

    analysis = validate_generated_test_code(raw_output, target_function=target_function)
    details = {
        "unit": "percent",
        "syntax_valid": analysis.syntax_valid,
        "structure_valid": analysis.structure_valid,
        "target_referenced": analysis.target_referenced,
        "extracted_from_fence": analysis.extracted_from_fence,
        "test_functions": analysis.test_functions,
        "empty_test_functions": analysis.empty_test_functions,
        "syntax_error": analysis.syntax_error,
    }
    if analysis.syntax_valid:
        return MetricOutcome(
            metric_name=MetricName.SYNTAX_VALIDITY,
            state=MetricState.MEASURED,
            numeric_value=100.0,
            numerator=1,
            denominator=1,
            details=details,
        )

    return MetricOutcome(
        metric_name=MetricName.SYNTAX_VALIDITY,
        state=MetricState.MEASURED,
        numeric_value=0.0,
        numerator=0,
        denominator=1,
        reason=analysis.reason or "Python syntax error in extracted artifact",
        details=details,
    )


def score_generation_success_rate(
    *,
    dispatched_calls: int,
    successful_calls: int,
    unverified_syntax_valid_calls: int = 0,
    total_planned_runs: int | None = None,
    metric_name: MetricName = MetricName.GENERATION_SUCCESS_RATE,
) -> MetricOutcome:
    """Appendix D #10: dispatched calls passing BOTH syntax and verified pytest_collection / total dispatched calls * 100."""
    if dispatched_calls < 0 or successful_calls < 0 or unverified_syntax_valid_calls < 0:
        raise ValueError("Generation success rate counts must be non-negative")
    if successful_calls + unverified_syntax_valid_calls > dispatched_calls:
        raise ValueError("successful_calls + unverified_syntax_valid_calls cannot exceed dispatched_calls")

    details: dict[str, Any] = {
        "unit": "percent",
        "dispatched_calls": dispatched_calls,
        "successful_calls": successful_calls,
        "unverified_syntax_valid_calls": unverified_syntax_valid_calls,
        "valid_runs": successful_calls,
        "evaluated_runs": dispatched_calls,
        "total_planned_runs": total_planned_runs if total_planned_runs is not None else dispatched_calls,
    }

    if dispatched_calls == 0:
        return MetricOutcome(
            metric_name=metric_name,
            state=MetricState.NOT_APPLICABLE,
            numeric_value=None,
            numerator=0,
            denominator=0,
            reason="No LLM generation calls were dispatched",
            details=details,
        )

    if unverified_syntax_valid_calls > 0:
        return MetricOutcome(
            metric_name=metric_name,
            state=MetricState.NOT_APPLICABLE,
            numeric_value=None,
            numerator=None,
            denominator=dispatched_calls,
            reason=(
                "Pytest collection is unverified for syntax-valid artifacts while sandbox execution is disabled"
            ),
            details=details,
        )

    pct = round((successful_calls / dispatched_calls) * 100.0, 2)
    return MetricOutcome(
        metric_name=metric_name,
        state=MetricState.MEASURED,
        numeric_value=pct,
        numerator=successful_calls,
        denominator=dispatched_calls,
        details=details,
    )


def score_generation_success(
    *,
    valid_runs: int,
    evaluated_runs: int,
    total_planned_runs: int,
    unverified_syntax_valid_calls: int = 0,
) -> MetricOutcome:
    """Backward-compatible wrapper delegating to Appendix D generation_success_rate over dispatched calls."""
    return score_generation_success_rate(
        dispatched_calls=evaluated_runs,
        successful_calls=valid_runs,
        unverified_syntax_valid_calls=unverified_syntax_valid_calls,
        total_planned_runs=total_planned_runs,
        metric_name=MetricName.GENERATION_SUCCESS_RATE,
    )
