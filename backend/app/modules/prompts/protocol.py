"""Validation of user-supplied output protocols. No prompt text is defined here."""

import json
import re
from copy import deepcopy
from typing import Any, Literal

from app.core.exceptions import AppError, ErrorCode
from app.core.srs_contracts import PromptOrigin

try:
    from jsonschema import SchemaError
    from jsonschema.validators import validator_for
except ImportError:
    validator_for = None

TBD04_OFFICIAL_TEMPLATES_APPROVED: Literal[False] = False
_VERSION = re.compile(r"[A-Za-z0-9]+(?:[._/-][A-Za-z0-9]+)*")
_TYPES = {"array", "boolean", "integer", "null", "number", "object", "string"}


def validate_schema_version(value: str) -> str:
    if not isinstance(value, str) or len(value) > 64 or not _VERSION.fullmatch(value):
        raise ValueError("Invalid schema_version")
    return value


def canonical_json(value: Any) -> str:
    try:
        encoded = json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
        # Reject silent JSON coercions such as integer keys or tuples.
        if json.loads(encoded) != value:
            raise ValueError("JSON value is not lossless")
        encoded.encode("utf-8")
        return encoded
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError("Expected a finite, serializable JSON value") from exc


def _string_array(value: Any) -> bool:
    return (
        isinstance(value, list)
        and all(isinstance(s, str) for s in value)
        and len(set(value)) == len(value)
    )


def _check_pattern(pattern: str) -> None:
    try:
        re.compile(pattern)
    except re.error as exc:
        raise ValueError("Invalid schema pattern") from exc


def _check_schema(node: Any) -> None:
    """Check nested schema positions even when jsonschema is not installed."""
    if isinstance(node, bool):
        return
    if not isinstance(node, dict):
        raise ValueError("Expected a JSON Schema object or boolean")
    for key, value in node.items():
        if key == "type":
            types = [value] if isinstance(value, str) else value
            if not types or not _string_array(types) or not set(types) <= _TYPES:
                raise ValueError("Invalid schema type")
        elif key in ("properties", "patternProperties", "$defs", "definitions", "dependentSchemas"):
            if not isinstance(value, dict):
                raise ValueError(f"Invalid {key}")
            for name, schema in value.items():
                if key == "patternProperties":
                    _check_pattern(name)
                _check_schema(schema)
        elif key in ("allOf", "anyOf", "oneOf", "prefixItems"):
            if not isinstance(value, list) or not value:
                raise ValueError(f"Invalid {key}")
            for schema in value:
                _check_schema(schema)
        elif key in (
            "items",
            "additionalProperties",
            "unevaluatedProperties",
            "if",
            "then",
            "else",
            "not",
            "contains",
            "propertyNames",
            "unevaluatedItems",
        ):
            _check_schema(value)
        elif key == "required" and not _string_array(value):
            raise ValueError("Invalid required properties")
        elif key == "enum" and (not isinstance(value, list) or not value):
            raise ValueError("Invalid enum")
        elif key in ("$schema", "$ref", "$id", "description", "title", "format", "pattern"):
            if not isinstance(value, str):
                raise ValueError(f"Invalid {key}")
            if key == "pattern":
                _check_pattern(value)
        elif key == "dependentRequired":
            if not isinstance(value, dict) or not all(_string_array(v) for v in value.values()):
                raise ValueError("Invalid dependentRequired")
        elif key in ("uniqueItems", "readOnly", "writeOnly", "deprecated"):
            if not isinstance(value, bool):
                raise ValueError(f"Invalid {key}")
        elif key in (
            "maxLength",
            "minLength",
            "minItems",
            "maxItems",
            "minProperties",
            "maxProperties",
            "minContains",
            "maxContains",
        ):
            if type(value) is not int or value < 0:
                raise ValueError(f"Invalid {key}")
        elif key in ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf"):
            if type(value) not in (int, float) or (key == "multipleOf" and value <= 0):
                raise ValueError(f"Invalid {key}")


def validate_output_schema(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict) or value.get("type") != "object":
        raise ValueError("output_schema must describe an object")
    canonical_json(value)
    _check_schema(value)
    if not any(
        value.get(k) for k in ("properties", "patternProperties", "allOf", "oneOf", "anyOf", "$ref")
    ) and not isinstance(value.get("additionalProperties"), dict):
        raise ValueError("output_schema must describe structured output")
    if validator_for is not None:
        try:
            validator_for(value).check_schema(value)
        except SchemaError as exc:
            raise ValueError("Invalid JSON Schema") from exc
    return value


def canonicalize_output_schema(value: dict[str, Any]) -> str:
    return canonical_json(validate_output_schema(value))


DEFAULT_SCHEMA_VERSION = "pytest-module/v1"
DEFAULT_PYTEST_MODULE_SCHEMA = validate_output_schema(
    {
        "type": "object",
        "properties": {"test_module": {"type": "string", "minLength": 1}},
        "required": ["test_module"],
        "additionalProperties": False,
    }
)


def resolve_user_protocol(
    version: str | None, schema: dict[str, Any] | None
) -> tuple[str, dict[str, Any]]:
    if version is None:
        version = DEFAULT_SCHEMA_VERSION
    if schema is None and version == DEFAULT_SCHEMA_VERSION:
        schema = deepcopy(DEFAULT_PYTEST_MODULE_SCHEMA)
    try:
        validate_schema_version(version)
    except ValueError as exc:
        raise AppError(ErrorCode.INPUT_INVALID, str(exc), {"schema_version": str(exc)}) from exc
    if schema is None:
        raise AppError(
            ErrorCode.INPUT_INVALID,
            "Custom protocol requires output_schema",
            {"output_schema": "Required for custom schema_version"},
        )
    try:
        return version, validate_output_schema(schema)
    except ValueError as exc:
        raise AppError(ErrorCode.INPUT_INVALID, str(exc), {"output_schema": str(exc)}) from exc


def protocol_key(
    origin: str | None, version: str | None, schema: dict[str, Any] | None
) -> tuple[str, str]:
    """Validate persisted metadata without defaulting missing legacy fields."""
    if origin != PromptOrigin.USER_CUSTOM.value or version is None or schema is None:
        raise ValueError("Missing user-defined output protocol")
    return validate_schema_version(version), canonicalize_output_schema(schema)


def require_consistent_protocol(keys: set[tuple[str, str]]) -> None:
    if len(keys) > 1:
        raise AppError(
            ErrorCode.INPUT_INVALID,
            "Selected strategies have incompatible output protocols",
            {"strategies": "schema_version and output_schema must match across strategies"},
        )
