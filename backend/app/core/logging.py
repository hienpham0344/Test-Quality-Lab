"""Central log redaction utilities ensuring API keys and credentials never leak."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping, Sequence
from typing import Any

REDACTED = "[REDACTED]"
_FORMATTER = logging.Formatter()
_ORIGINAL_FACTORY = logging.getLogRecordFactory()
_FACTORY_INSTALLED = False

_SECRET_NAME = (
    r"(?:api[-_]?key|(?:secret|private|access)[-_]?key|client[-_]?secret|"
    r"(?:(?:access|refresh|auth|id)[-_]?)?token|password|passwd|authorization|"
    r"credentials?|secret|bearer|x-goog-api-key)"
)
SENSITIVE_FIELD = re.compile(rf"\b{_SECRET_NAME}\b", re.IGNORECASE)
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[^\s\"',;|]+"), rf"\1{REDACTED}"),
    (re.compile(r"(?i)(\bbearer\s+)[A-Za-z0-9._~+/=-]{8,}"), rf"\1{REDACTED}"),
    (re.compile(r"(?i)(x-goog-api-key\s*[:=]\s*)[^\s\"',;|&]+"), rf"\1{REDACTED}"),
    (
        re.compile(r"(?i)([?&](?:key|api_key|apikey|token|secret)=)[^&\s\"'|]+"),
        rf"\1{REDACTED}",
    ),
    (re.compile(r"\bgsk_[A-Za-z0-9_-]{12,}\b"), REDACTED),
    (re.compile(r"\bsk-or-v1-[A-Za-z0-9_-]{12,}\b"), REDACTED),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{16,}\b"), REDACTED),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"), REDACTED),
)


class _ObjectPairs(list[tuple[str, Any]]):
    """Keep duplicate fields distinct from arrays until every value is scrubbed."""


_JSON_DECODER = json.JSONDecoder(object_pairs_hook=_ObjectPairs)
_JSON_START = re.compile(r'\{\s*"')


def _redact_json(value: Any, original: str, extra_secrets: Sequence[str]) -> str:
    changed = False

    def encode(value: Any) -> str:
        nonlocal changed
        if isinstance(value, _ObjectPairs):
            fields = []
            for key, item in value:
                if SENSITIVE_FIELD.fullmatch(key):
                    changed |= item != REDACTED
                    item = REDACTED
                fields.append(f"{json.dumps(key, ensure_ascii=False)}: {encode(item)}")
            return "{" + ", ".join(fields) + "}"
        if isinstance(value, list):
            return "[" + ", ".join(encode(item) for item in value) + "]"
        if isinstance(value, str):
            clean = redact_secrets(value, extra_secrets)
            changed |= clean != value
            value = clean
        return json.dumps(value, ensure_ascii=False)

    cleaned = encode(value)
    return cleaned if changed else original


def _redact_embedded_objects(text: str, extra_secrets: Sequence[str]) -> str:
    """Scrub JSON objects embedded in log lines or prefixed string values."""
    parts = []
    start = 0
    for match in _JSON_START.finditer(text):
        if match.start() < start:
            continue
        try:
            value, end = _JSON_DECODER.raw_decode(text, match.start())
        except ValueError:
            continue
        parts.append(text[start:match.start()])
        parts.append(_redact_json(value, text[match.start():end], extra_secrets))
        start = end
    return "".join(parts) + text[start:]


def redact_secrets(text: str, extra_secrets: Sequence[str] = ()) -> str:
    """Replace known credential headers, token prefixes, and caller-provided secrets."""
    try:
        if text.lstrip().startswith(("{", "[", '"')):
            try:
                return _redact_json(_JSON_DECODER.decode(text), text, extra_secrets)
            except ValueError:
                pass
        cleaned = _redact_embedded_objects(text, extra_secrets) if "{" in text else text
    except RecursionError:
        return REDACTED
    for raw in extra_secrets:
        candidate = raw.strip()
        if candidate:
            cleaned = cleaned.replace(candidate, REDACTED)
    for pattern, replacement in _SECRET_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return _ASSIGNMENT.sub(_mask_assignment, cleaned)


_ASSIGNMENT = re.compile(
    rf"""(?i)(\b{_SECRET_NAME}\b["']?\s*[:=]\s*)"""
    r"""(?:(["'])(?:\\.|(?!\2)[^\\\r\n])*\2|(?:Bearer\s+|Basic\s+)?[^\s,;&|}"']+)"""
)


def _mask_assignment(match: re.Match[str]) -> str:
    quote = match.group(2) or ""
    return f"{match.group(1)}{quote}{REDACTED}{quote}"


def redact_value(value: Any, extra_secrets: Sequence[str] = ()) -> Any:
    if isinstance(value, str):
        return redact_secrets(value, extra_secrets)
    if isinstance(value, Mapping):
        return {
            key: REDACTED if SENSITIVE_FIELD.fullmatch(str(key)) else redact_value(item, extra_secrets)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return type(value)(redact_value(item, extra_secrets) for item in value)
    return value


def _scrub_message(record: logging.LogRecord) -> None:
    """Redact msg and string args but keep ``args`` populated when it is safe.

    Formatters such as uvicorn's ``AccessFormatter`` unpack ``record.args``; emptying it
    makes every access log fail with "Logging error". When a secret is only detectable
    in the rendered message (template and argument together), fall back to the rendered,
    redacted text with empty args.
    """
    record.msg = redact_value(record.msg)
    if record.args:
        record.args = redact_value(record.args)
    try:
        rendered = record.getMessage()
    except (TypeError, ValueError, KeyError):
        record.msg, record.args = redact_secrets(str(record.msg)), ()
        return
    redacted = redact_secrets(rendered)
    if redacted != rendered or not isinstance(record.msg, str):
        record.msg, record.args = redacted, ()


def _scrub_record_in_place(record: logging.LogRecord) -> None:
    _scrub_message(record)
    if record.exc_info:
        formatted_exc = _FORMATTER.formatException(record.exc_info)
        record.exc_text = redact_secrets(formatted_exc)
        record.exc_info = None
    elif record.exc_text:
        record.exc_text = redact_secrets(record.exc_text)


class RedactingLogFilter(logging.Filter):
    """Logging filter that formats and scrubs log messages and exception tracebacks."""

    def filter(self, record: logging.LogRecord) -> bool:
        _scrub_record_in_place(record)
        return True


def _redacting_record_factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
    record = _ORIGINAL_FACTORY(*args, **kwargs)
    _scrub_record_in_place(record)
    return record


def install_log_redaction(logger_name: str | None = None) -> None:
    """Attach ``RedactingLogFilter`` to logger + handlers and install record factory."""
    global _FACTORY_INSTALLED
    target = logging.getLogger(logger_name)
    if not any(isinstance(f, RedactingLogFilter) for f in target.filters):
        target.addFilter(RedactingLogFilter())
    for handler in target.handlers:
        if not any(isinstance(f, RedactingLogFilter) for f in handler.filters):
            handler.addFilter(RedactingLogFilter())
    if logger_name is None and not _FACTORY_INSTALLED:
        logging.setLogRecordFactory(_redacting_record_factory)
        _FACTORY_INSTALLED = True
