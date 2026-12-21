"""Structured pytest results and safe logs from runner output (FR-EXE-002/003) — #47, #49.

Runner output is untrusted: XML is size-capped, DOCTYPE/ENTITY declarations are rejected, logs are
redacted, host paths masked, control characters stripped and the total capped at 1 MiB with a marker.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import xml.etree.ElementTree as ET  # noqa: S405 — DTD/entities rejected before parsing
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.core.logging import redact_secrets

MAX_JUNIT_BYTES = 2 * 1024 * 1024
MAX_EVIDENCE_BYTES = 2 * 1024 * 1024
MAX_CASES = 5000
JUNIT_BEGIN = "<<<TQL-JUNIT-BEGIN>>>"
JUNIT_END = "<<<TQL-JUNIT-END>>>"
EVIDENCE_BEGIN = "<<<TQL-EVIDENCE-BEGIN>>>"
EVIDENCE_END = "<<<TQL-EVIDENCE-END>>>"
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_TRUNCATED = "[log truncated at 1 MiB]"


class CaseStatus(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    ERROR = "ERROR"
    SKIPPED = "SKIPPED"
    TIMEOUT = "TIMEOUT"


@dataclass
class SuiteResult:
    cases: list[dict[str, Any]] = field(default_factory=list)
    problem: str | None = None  # why the counts may not match the collected tests
    sha256: str | None = None

    def counts(self) -> dict[str, int]:
        totals = {status.value: 0 for status in CaseStatus}
        for case in self.cases:
            totals[case["status"]] += 1
        return totals


class JUnitError(ValueError):
    pass


JUnitParseError = JUnitError


class EvidenceError(ValueError):
    """A default runner response cannot be authenticated."""


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise EvidenceError("Duplicate evidence field")
    return fields


def extract_verified_evidence(
    stdout: str, *, expected_hmac_secret: str, expected_nonce: str,
    expected_source_sha256: str, expected_artifact_sha256: str,
) -> dict[str, Any]:
    if stdout.count(EVIDENCE_BEGIN) != 1 or stdout.count(EVIDENCE_END) != 1:
        raise EvidenceError("Expected a single evidence envelope")
    start = stdout.index(EVIDENCE_BEGIN) + len(EVIDENCE_BEGIN)
    end = stdout.index(EVIDENCE_END)
    raw = stdout[start:end]
    if not raw or len(raw.encode()) > MAX_EVIDENCE_BYTES:
        raise EvidenceError("Invalid evidence envelope size or marker order")
    try:
        envelope = json.loads(raw, object_pairs_hook=_unique_fields)
        payload, signature = envelope["payload"], envelope["signature"]
        if not isinstance(payload, dict) or not isinstance(signature, str):
            raise ValueError
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        expected = hmac.new(bytes.fromhex(expected_hmac_secret), canonical.encode(), hashlib.sha256)
        if not hmac.compare_digest(signature, expected.hexdigest()):
            raise ValueError
    except (KeyError, ValueError, TypeError, RecursionError) as exc:
        raise EvidenceError("Invalid or unauthenticated runner evidence") from exc
    bindings = {
        "nonce": expected_nonce,
        "source_sha256": expected_source_sha256,
        "artifact_sha256": expected_artifact_sha256,
    }
    if payload.get("verified") is not True or any(
        not re.fullmatch(r"[0-9a-f]{64}", value) or payload.get(key) != value
        for key, value in bindings.items()
    ) or not re.fullmatch(r"[0-9a-f]{64}", expected_hmac_secret):
        raise EvidenceError("Runner evidence does not match the launch ticket")
    return payload


def _strip_block(text: str, begin: str, end: str) -> str:
    if begin not in text and end not in text:
        return text
    if text.count(begin) != 1 or text.count(end) != 1 or text.index(begin) > text.index(end):
        return ""  # Truncated or ambiguous output may still contain a signature.
    return text[:text.index(begin)] + text[text.index(end) + len(end):]


def strip_evidence(text: str) -> str:
    return _strip_block(text, EVIDENCE_BEGIN, EVIDENCE_END)


def extract_junit(stdout: str) -> str | None:
    """The runner prints one JUnit report between markers; returns None when absent.

    Generated code can print markers too, so more than one report is rejected instead of trusting one.
    """
    if JUNIT_BEGIN not in stdout or JUNIT_END not in stdout:
        return None
    start, end = stdout.find(JUNIT_BEGIN), stdout.find(JUNIT_END)
    if stdout.count(JUNIT_BEGIN) > 1 or stdout.count(JUNIT_END) > 1 or end < start:
        raise JUnitError("Runner output contains more than one JUnit report")
    return stdout[start + len(JUNIT_BEGIN) : end].strip()


def extract_junit_report(stdout: str) -> SuiteResult:
    xml = extract_junit(stdout)
    if xml is None:
        raise JUnitError("Runner exited without structured results")
    return parse_junit_xml(xml)


def _text(node: ET.Element | None, limit: int = 4000) -> str | None:
    if node is None:
        return None
    raw = (node.get("message") or "") + ("\n" + node.text if node.text else "")
    return redact_secrets(_CONTROL_RE.sub("", raw.strip()))[:limit] or None


def parse_junit_xml(xml_text: str, *, timed_out: bool = False) -> SuiteResult:
    """One case per <testcase>: PASSED, FAILED, ERROR or SKIPPED from the runner's evidence."""
    if len(xml_text.encode("utf-8")) > MAX_JUNIT_BYTES:
        raise JUnitError("JUnit report exceeds 2 MiB")
    upper = xml_text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise JUnitError("JUnit report must not declare a DOCTYPE or entities")
    try:
        root = ET.fromstring(xml_text)  # noqa: S314 — size-capped, no DTD
    except ET.ParseError as exc:
        raise JUnitError(f"Malformed JUnit report: {exc}") from exc

    result = SuiteResult(sha256=hashlib.sha256(xml_text.encode()).hexdigest())
    for index, case in enumerate(root.iter("testcase")):
        if index >= MAX_CASES:
            result.problem = f"Only the first {MAX_CASES} test cases were recorded"
            break
        failure, error, skipped = case.find("failure"), case.find("error"), case.find("skipped")
        if error is not None:
            status, detail = CaseStatus.ERROR, _text(error)
        elif failure is not None:
            status, detail = CaseStatus.FAILED, _text(failure)
        elif skipped is not None:
            status, detail = CaseStatus.SKIPPED, _text(skipped)
        else:
            status, detail = CaseStatus.PASSED, None
        duration_ms = None
        if (raw_time := case.get("time")) is not None:
            try:
                seconds = float(raw_time)
                if seconds < 0 or not math.isfinite(seconds * 1000):
                    raise ValueError
                duration_ms = int(seconds * 1000)
            except (ValueError, OverflowError) as exc:
                raise JUnitError("Invalid JUnit testcase duration") from exc
        classname = case.get("classname") or ""
        name = case.get("name") or f"case-{index + 1}"
        result.cases.append({
            "id": f"case-{index + 1}",
            "name": name[:200],
            "node_id": f"{classname}::{name}"[:300] if classname else name[:300],
            "status": status.value,
            "duration_ms": duration_ms,
            "traceback": detail,
        })
    if timed_out:
        # The suite was stopped: results are incomplete, never reported as a clean pass.
        result.problem = result.problem or "Runner timed out; results are incomplete"
    return result


def reconcile_with_collected(result: SuiteResult, collected: Sequence[str]) -> None:
    """FR-EXE-002: totals must match the collected tests, or the mismatch is explained."""
    if collected and len(result.cases) != len(collected) and result.problem is None:
        result.problem = f"Runner reported {len(result.cases)} test(s) but {len(collected)} were collected"


def check_exit_code(result: SuiteResult, exit_code: int | None) -> None:
    """FR-EXE-002: pytest exits 0 only when nothing failed and 1 only when something did."""
    counts = result.counts()
    unsuccessful = counts["FAILED"] + counts["ERROR"]
    if (
        (exit_code == 0 and (unsuccessful or not result.cases))
        or (exit_code == 1 and not unsuccessful)
        or (exit_code == 5 and result.cases)
    ):
        raise JUnitError(f"JUnit report contradicts pytest exit code {exit_code}")


def sanitize_logs(
    stdout: str,
    stderr: str,
    *,
    host_paths: Sequence[str] = (),
    secrets: Sequence[str] = (),
    limit_bytes: int = 1024 * 1024,
) -> list[dict[str, str]]:
    """Safe log entries `{stream, level, message}`; redacted, path-masked, capped with a marker."""
    entries: list[dict[str, str]] = []
    entry_sizes: list[int] = []
    used = 0
    marker_bytes = len(_TRUNCATED.encode("utf-8")) + 1
    for stream, text in (("stdout", stdout), ("stderr", stderr)):
        text = _strip_block(strip_evidence(text), JUNIT_BEGIN, JUNIT_END)
        for line in text.splitlines():
            if JUNIT_BEGIN in line or JUNIT_END in line or line.lstrip().startswith(("<?xml", "<testsuite", "<testcase", "</")):
                continue
            clean = _CONTROL_RE.sub("", line)
            for path in host_paths:
                if path:
                    clean = clean.replace(path, "/workspace")
            clean = redact_secrets(clean, extra_secrets=list(secrets))
            size = len(clean.encode("utf-8")) + 1
            if used + size > limit_bytes:
                while entries and used + marker_bytes > limit_bytes:
                    entries.pop()
                    used -= entry_sizes.pop()
                entries.append({"stream": "system", "level": "WARN", "message": _TRUNCATED})
                return entries
            used += size
            entry_sizes.append(size)
            level = "FAIL" if ("FAILED" in clean or "Error" in clean) else ("PASS" if "PASSED" in clean else "INFO")
            entries.append({"stream": stream, "level": level, "message": clean})
    return entries
