"""Validation of user-supplied output protocols. No prompt text is defined here."""

import json
import re
from typing import Any

try:
    from jsonschema import SchemaError
    from jsonschema.validators import validator_for
except ImportError:
    validator_for = None

TBD04_OFFICIAL_TEMPLATES_APPROVED = False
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
