"""Assemble and sign only supervisor-validated evidence."""

import collections
import hashlib
import hmac
import json


def _payload(ticket, junit, ids, outcomes, duration, versions, coverage, mutation, *, timed_out):
    counts = collections.Counter(outcomes.values())
    if timed_out:
        code = 124
    elif not ids:
        code = 5
    else:
        code = int(bool(counts["failed"] or counts["error"]))
    status = "TIMEOUT" if timed_out else "COMPLETED"
    return {
        "evidence_version": 1,
        "verified": True,
        "execution_id": ticket["execution_id"],
        "nonce": ticket["nonce"],
        "source_sha256": ticket["source_sha256"],
        "artifact_sha256": ticket["artifact_sha256"],
        "junit_sha256": hashlib.sha256(junit.encode()).hexdigest(),
        "runner_duration_ms": duration,
        "tool_versions": versions,
        "runner": {"status": status, "duration_ms": duration, "exit_code": code},
        "collection": {
            "status": status,
            "collection_passed": bool(ids),
            "collected_count": len(ids),
            "collected_nodeids": ids,
            "tool_version": versions.get("pytest"),
        },
        "runtime": {
            "status": status if ids or timed_out else "NOT_APPLICABLE",
            **{k: counts[k] for k in ("passed", "failed", "error", "skipped")},
            "timeout": int(timed_out),
        },
        "coverage": coverage,
        "mutation": mutation,
    }


def _envelope(payload, junit, secret):
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    signature = hmac.new(bytes.fromhex(secret), canonical.encode(), hashlib.sha256).hexdigest()
    # Escaping on the wire keeps parameter IDs and AST snippets from adding markers.
    envelope = json.dumps({"payload": payload, "signature": signature}, separators=(",", ":"))
    envelope = envelope.replace("<", r"\u003c")
    if len(envelope) + 2 > 2 * 1024 * 1024:
        raise ValueError("evidence exceeds launcher limit")
    return (
        f"<<<TQL-JUNIT-BEGIN>>>\n{junit}\n<<<TQL-JUNIT-END>>>\n"
        f"<<<TQL-EVIDENCE-BEGIN>>>\n{envelope}\n<<<TQL-EVIDENCE-END>>>\n"
    ).encode()
