"""Fail closed without a launcher ticket. Only the supervisor may emit evidence."""

import os
import sys
import time

_BUDGET_SECONDS = 52.0


def _disabled():
    print(
        "Sandbox execution is disabled: launcher/security policy not implemented.", file=sys.stderr
    )
    return 78


def _measure(ticket, trusted_fd, source, tests):
    import importlib.metadata

    import pytest_runner
    import result_collector
    from metrics import coverage, mutation, validity

    def run_mutant(mutated, timeout):
        phase = pytest_runner._run_phase(trusted_fd, ticket["tmp_dir"], mutated, tests, timeout)
        _, _, outcomes = validity._validate_suite(phase)
        return phase["exit_code"], outcomes

    start = time.monotonic()
    versions = {
        "sandbox-runner": "1.0.0",
        "mutmut": mutation._VERSION,
        "pytest": importlib.metadata.version("pytest"),
        "coverage.py": importlib.metadata.version("coverage"),
    }
    timed_out = False
    try:
        phase = pytest_runner._run_phase(
            trusted_fd,
            ticket["tmp_dir"],
            source,
            tests,
            _BUDGET_SECONDS,
            baseline=True,
        )
    except TimeoutError:
        timed_out = True
    duration = int((time.monotonic() - start) * 1000)
    if timed_out:
        junit, ids, outcomes = validity._empty_suite(), [], {}
        cov = {"verified": True, "runner_status": "TIMEOUT"}
    else:
        junit, ids, outcomes = validity._validate_suite(phase)
        cov = {
            "verified": True,
            "runner_status": "NOT_APPLICABLE",
            "tool_version": versions["coverage.py"],
        }
        if ids:
            if phase["coverage"] is None:
                cov.update(runner_status="FAILED", error_message="Coverage report unavailable")
            else:
                cov["report"] = coverage._normalized(
                    phase["coverage"],
                    versions["coverage.py"],
                    len(source.splitlines()),
                )
                cov["runner_status"] = "COMPLETED"
    baseline = "passed" in outcomes.values() and not any(
        v in ("failed", "error") for v in outcomes.values()
    )
    mutants = mutation._suite(source, ticket, baseline, start + _BUDGET_SECONDS, run_mutant)
    payload = result_collector._payload(
        ticket,
        junit,
        ids,
        outcomes,
        duration,
        versions,
        cov,
        mutants,
        timed_out=timed_out,
    )
    return payload, junit


def main() -> int:
    if (
        os.environ.get("TQL_SANDBOX_LAUNCH") != "1"
        or len(sys.argv) > 1
        or sys.stdin is None
        or sys.stdin.isatty()
    ):
        return _disabled()

    import policy
    import result_collector

    with policy._ticket_buffer() as buffer:
        try:
            ticket, key = policy._read_ticket(buffer)
        except (OSError, ValueError, TypeError, OverflowError, RecursionError):
            return _disabled()
        with os.fdopen(os.dup(1), "wb") as trusted:
            os.dup2(2, 1)
            try:
                source, tests = policy._workspace_inputs(ticket)
            except (OSError, ValueError):
                print(
                    "Workspace file validation failed: missing, unsafe or SHA-256 mismatch.",
                    file=sys.stderr,
                )
                return 3
            try:
                payload, junit = _measure(ticket, trusted.fileno(), source, tests)
                trusted.write(
                    result_collector._envelope(payload, junit, buffer[key].decode("ascii"))
                )
            except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
                print("Sandbox phase failed or produced inconsistent evidence.", file=sys.stderr)
                return 3
            return payload["runner"]["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
