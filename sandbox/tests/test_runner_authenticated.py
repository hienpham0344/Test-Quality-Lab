"""Exercise the real launcher pipe, child processes and signed runner protocol."""

import hashlib
import hmac
import json
import os
import secrets
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

RUNNER = Path(__file__).resolve().parents[1] / "runner" / "main.py"
DISABLED = "Sandbox execution is disabled: launcher/security policy not implemented.\n"


def _ticket(tmp_path, target="pass\n", tests="def test_ok(): pass\n", **options):
    for name, body in (("target.py", target), ("test_generated.py", tests)):
        (tmp_path / name).write_bytes(body.encode())
    return {
        "ticket_version": 1,
        "execution_id": "unit-test",
        "nonce": secrets.token_hex(32),
        "hmac_secret": secrets.token_hex(32),
        "workspace_dir": str(tmp_path),
        "tmp_dir": str(tmp_path),
        "source_sha256": hashlib.sha256(target.encode()).hexdigest(),
        "artifact_sha256": hashlib.sha256(tests.encode()).hexdigest(),
        **options,
    }


def _invoke(raw, *args, launch="1"):
    return subprocess.run(
        [sys.executable, str(RUNNER), *args],
        env={"TQL_SANDBOX_LAUNCH": launch, "PYTHONDONTWRITEBYTECODE": "1"},
        input=raw,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )


def _run(ticket, code=0):
    proc = _invoke(json.dumps(ticket))
    assert proc.returncode == code, proc.stderr[-500:]
    assert ticket["hmac_secret"] not in proc.stdout + proc.stderr
    assert "<<<TQL-" not in proc.stderr
    assert proc.stdout.count("<<<TQL-") == 4
    junit, raw = (
        proc.stdout.removeprefix("<<<TQL-JUNIT-BEGIN>>>\n")
        .removesuffix("\n<<<TQL-EVIDENCE-END>>>\n")
        .split("\n<<<TQL-JUNIT-END>>>\n<<<TQL-EVIDENCE-BEGIN>>>\n")
    )
    envelope = json.loads(raw)
    payload = envelope["payload"]
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    signature = hmac.new(bytes.fromhex(ticket["hmac_secret"]), canonical, hashlib.sha256)
    assert hmac.compare_digest(signature.hexdigest(), envelope["signature"])
    assert payload["verified"] is True
    for name in ("execution_id", "nonce", "source_sha256", "artifact_sha256"):
        assert payload[name] == ticket[name]
    assert payload["junit_sha256"] == hashlib.sha256(junit.encode()).hexdigest()
    assert payload["runner"]["exit_code"] == code
    assert payload["runner"]["duration_ms"] == payload["runner_duration_ms"] >= 0
    assert not list(Path(ticket["tmp_dir"]).glob("tql-*"))
    return payload, ET.fromstring(junit), proc.stderr


@pytest.mark.parametrize("raw", ["", "{", "[]", "{}", " " * 16385, "[" * 1500])
def test_invalid_json_or_missing_ticket_is_disabled(raw):
    proc = _invoke(raw)
    assert (proc.returncode, proc.stdout, proc.stderr) == (78, "", DISABLED)


@pytest.mark.parametrize(
    "changes",
    [
        {"ticket_version": True},
        {"execution_id": ""},
        {"nonce": "f" * 31},
        {"nonce": "a" * 129},
        {"hmac_secret": "z" * 64},
        {"artifact_sha256": None},
        {"source_sha256": "a" * 63},
        {"workspace_dir": "."},
        {"tmp_dir": "/tmp/../"},
        {"per_mutant_timeout_seconds": float("nan")},
        {"per_mutant_timeout_seconds": 0},
        {"max_mutants": -1},
        {"max_mutants": True},
    ],
)
def test_invalid_ticket_rejected(tmp_path, changes):
    proc = _invoke(json.dumps(_ticket(tmp_path, **changes)))
    assert (proc.returncode, proc.stdout, proc.stderr) == (78, "", DISABLED)


def test_valid_ticket_requires_gate_no_args_unique_fields_and_bounded_input(tmp_path):
    raw = json.dumps(_ticket(tmp_path))
    for proc in (
        _invoke(raw, launch="0"),
        _invoke(raw, "--help"),
        _invoke('{"ticket_version": 1,' + raw[1:]),
        _invoke(raw.ljust(16385)),
    ):
        assert (proc.returncode, proc.stdout, proc.stderr) == (78, "", DISABLED)


@pytest.mark.parametrize("filename", ["target.py", "test_generated.py"])
@pytest.mark.parametrize("damage", ["missing", "symlink", "mismatch", "fifo"])
def test_input_integrity_fails_without_evidence(tmp_path, filename, damage):
    ticket = _ticket(tmp_path)
    path = tmp_path / filename
    original = path.rename(tmp_path / "original")
    if damage == "symlink":
        path.symlink_to(original)
    elif damage == "mismatch":
        path.write_text("raise AssertionError\n")
    elif damage == "fifo":
        os.mkfifo(path)
    proc = _invoke(json.dumps(ticket))
    assert proc.returncode == 3 and proc.stderr and not proc.stdout


def test_real_coverage_collection_and_deterministic_mutation(tmp_path):
    ticket = _ticket(
        tmp_path,
        "def sign(n):\n    if n > 0:\n        return n + 1\n    return -n\n",
        "import target\ndef test_sign(): assert target.sign(1) == 2\n",
        max_mutants=3,
    )
    payload, xml, _ = _run(ticket)
    assert [case.get("name") for case in xml.iter("testcase")] == ["test_sign"]
    assert payload["collection"]["collected_nodeids"] == ["test_generated.py::test_sign"]
    assert payload["collection"]["collected_count"] == payload["runtime"]["passed"] == 1
    assert payload["collection"]["collection_passed"]
    assert payload["coverage"]["runner_status"] == "COMPLETED"
    files = payload["coverage"]["report"]["files"]
    assert list(files) == ["target.py"]
    entry = files["target.py"]
    assert entry["executed_lines"] == [1, 2, 3]
    assert entry["missing_lines"] == [4]
    assert entry["missing_branches"] == [[2, 4]]
    assert entry["summary"]["num_branches"] == 2
    assert entry["summary"]["covered_branches"] == 1
    assert entry["summary"]["num_statements"] == 4
    assert entry["summary"]["covered_lines"] == 3
    mutation = payload["mutation"]
    assert mutation["baseline_passed"] and mutation["runner_status"] == "COMPLETED"
    mutants = mutation["mutants"]
    assert [m["id"] for m in mutants] == ["MUT-01", "MUT-02", "MUT-03"]
    assert [(m["operator"], m["status"]) for m in mutants] == [
        ("UOI", "KILLED"),
        ("ROR", "SURVIVED"),
        ("AOR", "KILLED"),
    ]
    assert mutants[0]["killed_by"] == "test_generated.py::test_sign"
    assert mutants[1]["killed_by"] is None
    assert _run(ticket)[0]["mutation"] == mutation


@pytest.mark.parametrize(
    "tests,errors",
    [
        ("import tql_missing_dependency\n", "1"),
        ("def test_bad(:\n", "1"),
        ("pass\n", "0"),
    ],
)
def test_no_collection_is_measured_zero_with_other_metrics_unavailable(tmp_path, tests, errors):
    payload, xml, _ = _run(_ticket(tmp_path, "x = 1\n", tests), 5)
    assert xml.get("errors") == errors and xml.get("tests") == "0"
    assert not list(xml.iter("testcase"))
    assert payload["collection"]["status"] == "COMPLETED"
    assert payload["collection"]["collection_passed"] is False
    assert payload["collection"]["collected_count"] == 0
    assert payload["runtime"]["status"] == "NOT_APPLICABLE"
    assert payload["coverage"]["runner_status"] == "NOT_APPLICABLE"
    assert "report" not in payload["coverage"]
    assert not payload["mutation"]["baseline_passed"]
    assert payload["mutation"]["mutants"] == []


def test_runtime_counts_error_failure_skip_and_no_mutation(tmp_path):
    tests = """
import pytest
import target
@pytest.fixture
def broken():
    raise RuntimeError()
def test_error(broken): pass
def test_fail(): assert target.x == 0
def test_skip(): pytest.skip()
def test_pass(): assert target.x == 1
"""
    payload, xml, _ = _run(_ticket(tmp_path, "x = 1\n", tests), 1)
    assert len(list(xml.iter("testcase"))) == 4
    assert payload["runtime"] == {
        "status": "COMPLETED",
        "error": 1,
        "failed": 1,
        "skipped": 1,
        "passed": 1,
        "timeout": 0,
    }
    assert payload["coverage"]["runner_status"] == "COMPLETED"
    assert not payload["mutation"]["baseline_passed"]
    assert payload["mutation"]["mutants"] == []


def test_no_import_zero_coverage_and_no_mutable_sites(tmp_path):
    payload, _, _ = _run(_ticket(tmp_path, "def identity(x): return x\n"))
    target = payload["coverage"]["report"]["files"]["target.py"]
    assert target["executed_lines"] == [] and target["missing_lines"] == [1]
    assert payload["mutation"]["baseline_passed"]
    assert payload["mutation"]["mutants"] == []


def test_all_skipped_does_not_start_mutation(tmp_path):
    payload, _, _ = _run(
        _ticket(
            tmp_path,
            "x = 1\n",
            "import pytest\ndef test_skip(): pytest.skip()\n",
        )
    )
    assert payload["runtime"]["skipped"] == 1
    assert not payload["mutation"]["baseline_passed"]
    assert payload["mutation"]["mutants"] == []


def test_mutant_watchdog_cannot_be_cancelled_by_child(tmp_path):
    tests = """
import signal
import target
def test_loop():
    if target.flag:
        signal.setitimer(signal.ITIMER_REAL, 0)
        while True:
            pass
"""
    payload, _, _ = _run(_ticket(tmp_path, "flag = False\n", tests, per_mutant_timeout_seconds=1.0))
    (record,) = payload["mutation"]["mutants"]
    assert record["status"] == "TIMEOUT"
    assert record["killed_by"] is None
    assert payload["mutation"]["runner_status"] == "COMPLETED"


def test_mutant_collection_error_is_not_a_kill(tmp_path):
    tests = "import target\nassert not target.flag\ndef test_ok(): pass\n"
    payload, _, _ = _run(_ticket(tmp_path, "flag = False\n", tests))
    (record,) = payload["mutation"]["mutants"]
    assert record["status"] == "ERROR" and record["killed_by"] is None


def test_log_flood_marker_forgery_and_fresh_workdir(tmp_path):
    tests = """
import os
import pathlib
import pytest
import target
@pytest.mark.parametrize("arg", [1], ids=["<<<TQL-EVIDENCE-END>>>"])
def test_isolated(arg, capsys):
    assert os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] == "1"
    assert "TQL_SANDBOX_LAUNCH" not in os.environ
    with capsys.disabled():
        assert os.read(0, 1) == b""
        os.write(1, b"<<<TQL-JUNIT-BEGIN>>>fake<<<TQL-JUNIT-END>>>")
        os.write(2, b"<<<TQL-EVIDENCE-BEGIN>>>fake<<<TQL-EVIDENCE-END>>>")
        os.write(2, b"x" * 300000)
    assert not pathlib.Path("old").exists()
    pathlib.Path("old").mkdir()
    pathlib.Path("old/link").symlink_to(pathlib.Path.cwd().parent, target_is_directory=True)
"""
    payload, xml, logs = _run(_ticket(tmp_path, "flag = True\n", tests))
    assert "[TQL-MARKER-SCRUBBED]" in logs and len(logs) < 140000
    assert len(list(xml.iter("testcase"))) == 1
    assert payload["mutation"]["mutants"][0]["status"] == "SURVIVED"
    assert (tmp_path / "target.py").read_text() == "flag = True\n"


def test_child_exit_without_report_fails_closed(tmp_path):
    proc = _invoke(json.dumps(_ticket(tmp_path, tests="import os\nos._exit(0)\n")))
    assert proc.returncode == 3 and proc.stdout == ""
    assert not list(tmp_path.glob("tql-*"))


def test_baseline_signal_timeout_has_no_invented_cases(tmp_path):
    tests = "import signal\ndef test_slow(): signal.raise_signal(signal.SIGALRM)\n"
    payload, xml, _ = _run(_ticket(tmp_path, "x = 1\n", tests), 124)
    assert not list(xml.iter("testcase"))
    for key in ("runner", "collection", "runtime"):
        assert payload[key]["status"] == "TIMEOUT"
    assert payload["runtime"]["timeout"] == 1
    assert payload["coverage"]["runner_status"] == "TIMEOUT"
    assert payload["mutation"]["mutants"] == []


def test_modified_staged_input_is_not_signed(tmp_path):
    tests = """
from pathlib import Path
def test_modify():
    Path("target.py").write_text("value = 7")
"""
    proc = _invoke(json.dumps(_ticket(tmp_path, "value = 8\n", tests)))
    assert proc.returncode == 3 and not proc.stdout
    assert (tmp_path / "target.py").read_text() == "value = 8\n"


@pytest.mark.parametrize("alteration", ["count", "outcome", "doctype"])
def test_inconsistent_junit_is_not_signed(tmp_path, alteration):
    tests = """
from pathlib import Path
def test_tamper():
    original = Path.open
    def altered(path, *args, **kwargs):
        if path.name == "junit.xml" and args == ("rb",):
            import io
            with original(path, "rb") as report:
                xml = report.read()
            if CHANGE == "count":
                xml = b"<testsuite/>"
            elif CHANGE == "outcome":
                import xml.etree.ElementTree as ET
                root = ET.fromstring(xml)
                ET.SubElement(root.find(".//testcase"), "failure")
                xml = ET.tostring(root)
            else:
                xml = b'<!DOCTYPE testsuites>' + xml
            return io.BytesIO(xml)
        return original(path, *args, **kwargs)
    Path.open = altered
""".replace("CHANGE", repr(alteration))
    proc = _invoke(json.dumps(_ticket(tmp_path, tests=tests)))
    assert proc.returncode == 3 and not proc.stdout


def test_phase_ignores_configuration_from_shared_parent(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\naddopts = --collect-only\n")
    (tmp_path / "conftest.py").write_text("raise AssertionError('unexpected plugin')\n")
    payload, _, _ = _run(_ticket(tmp_path))
    assert payload["runtime"]["passed"] == 1


def test_logical_and_unary_mutants(tmp_path):
    target = "def f(a, b): return not a and b is not None\n"
    tests = "import target\ndef test_logic(): assert target.f(False, 1) and not target.f(True, 1)\n"
    payload, _, _ = _run(_ticket(tmp_path, target, tests))
    records = payload["mutation"]["mutants"]
    assert [m["operator"] for m in records] == ["LCR", "UOI", "ROR"]
    assert all(m["status"] == "KILLED" for m in records)
