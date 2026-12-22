"""Sandbox policy, launcher gate, runner result parsing, safe logs and oracle rules (#45–#49).
No container is started and no generated code is executed by these tests."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import secrets
import subprocess
import threading
import time
import uuid
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.infrastructure.sandbox.launcher import (
    DisabledLauncher,
    DockerSandboxLauncher,
    LaunchRequest,
    LaunchResult,
    RemoteHttpSandboxLauncher,
    SandboxDisabledError,
    get_launcher,
    request_signature,
)
from app.infrastructure.sandbox.policy import SandboxPolicy, build_docker_run_args, pytest_command
from app.infrastructure.sandbox.results import (
    EVIDENCE_BEGIN,
    EVIDENCE_END,
    JUNIT_BEGIN,
    JUNIT_END,
    EvidenceError,
    JUnitError,
    check_exit_code,
    extract_junit,
    extract_verified_evidence,
    parse_junit_xml,
    reconcile_with_collected,
    sanitize_logs,
)
from app.modules.execution.oracle import ReferenceObservation, outputs_match, resolve_rows

NAME = "tql-exec-" + "a" * 32
PINNED = "tql-sandbox@sha256:" + "b" * 64


# ------------------------------------------------------------------ #45/#46 policy and command

def test_docker_args_enforce_every_isolation_control():
    args = build_docker_run_args(SandboxPolicy(), image="tql-sandbox:reviewed", container_name=NAME,
                                 workspace_host_path="/srv/work/abc", command=pytest_command("test_generated.py"))
    joined = " ".join(args)
    for expected in ("--network none", "--user 65534:65534", "--read-only", "--cpus 1",
                     f"--memory {1024**3}", f"--memory-swap {1024**3}", "--pids-limit 128",
                     "--cap-drop ALL", "--security-opt no-new-privileges:true", "--ipc none", "--pull never", "--log-driver none", "--init",
                     "type=bind,source=/srv/work/abc,target=/workspace,readonly"):
        assert expected in joined
    assert "noexec" in joined and "docker.sock" not in joined and "--privileged" not in joined
    env_values = [args[i + 1] for i, a in enumerate(args) if a == "--env"]
    assert all(not any(w in e.upper() for w in ("KEY", "TOKEN", "SECRET", "PASSWORD")) for e in env_values)
    command = pytest_command("test_generated.py")
    assert args[-(len(command) + 1):] == ["tql-sandbox:reviewed", *command]


@pytest.mark.parametrize("kwargs", [
    {"cpus": 2.0}, {"memory_bytes": 2 * 1024**3}, {"timeout_seconds": 61}, {"network": "bridge"},
    {"pids_limit": 257}, {"pids_limit": 0}, {"ulimits": ()}, {"tmpfs_bytes": 0},
    {"security_opts": ()}, {"security_opts": ("no-new-privileges:false",)}, {"user": "1:1"},
    {"user": "0:0"}, {"user": "root"}, {"read_only_root": False}, {"drop_capabilities": ("NET_RAW",)},
    {"env": {"GROQ_API_KEY": "x"}}, {"env": {"DATABASE_URL": "postgres://"}},
])
def test_policy_refuses_weaker_limits(kwargs):
    with pytest.raises(ValueError):
        SandboxPolicy(**kwargs)


@pytest.mark.parametrize(("field", "value"), [
    ("container_name", "evil; rm -rf /"), ("image", "Bad Image"), ("workspace_host_path", "/a,b"),
])
def test_command_builder_rejects_unsafe_values(field, value):
    params = {"image": "tql-sandbox:reviewed", "container_name": NAME, "workspace_host_path": "/w", "command": []}
    params[field] = value
    with pytest.raises(ValueError):
        build_docker_run_args(SandboxPolicy(), **params)
    with pytest.raises(ValueError):
        pytest_command("../x.py")


@pytest.mark.parametrize("override", [
    {"enabled": False}, {"security_review_id": None}, {"security_review_id": " "},
    {"image": "tql:reviewed"}, {"launcher_url": None}, {"launcher_url": "ftp://host"},
    {"launcher_url": "http://"}, {"launcher_url": "http://user@host"},
    {"launcher_secret": None}, {"launcher_secret": "x" * 31}, {"launcher_secret": " " * 32},
])
def test_launcher_requires_all_five_gates(override):
    settings = dict(enabled=True, security_review_id="SR-1", image=PINNED,
                    launcher_url="http://host:8788", launcher_secret=secrets.token_hex(32))
    assert isinstance(get_launcher(**settings), RemoteHttpSandboxLauncher)
    assert isinstance(get_launcher(**(settings | override)), DisabledLauncher)
    assert isinstance(get_launcher(enabled=True, security_review_id="SR-1", image=PINNED), DisabledLauncher)
    with pytest.raises(SandboxDisabledError):
        DisabledLauncher().run(LaunchRequest(NAME, "/w", []), lambda: False)


class FakeProc:
    def __init__(self, finish_after: int | None, returncode: int = 0, out: bytes = b"", err: bytes = b""):
        self.polls = 0
        self.finish_after = finish_after
        self.returncode = returncode
        self.stdout, self.stderr = io.BytesIO(out), io.BytesIO(err)
        self.killed = False

    def poll(self):
        self.polls += 1
        if self.finish_after is not None and self.polls > self.finish_after:
            return self.returncode
        return None

    def kill(self):
        self.killed = True


class FakeClock:
    def __init__(self, step: float):
        self.now, self.step = 0.0, step

    def __call__(self):
        self.now += self.step
        return self.now


REMOVE = ["docker", "rm", "-f", NAME]


def _launcher(proc: FakeProc, step: float, commands: list, oom: bytes = b"false\n"):
    def run_cmd(argv, **_):
        commands.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=oom, stderr=b"")

    return DockerSandboxLauncher(SandboxPolicy(), image=PINNED, poll_seconds=0,
                                 popen=lambda *a, **k: proc, run_cmd=run_cmd, clock=FakeClock(step))


def test_docker_launcher_collects_output_and_always_removes_the_container():
    commands: list = []
    proc = FakeProc(finish_after=1, returncode=1, out=b"hello", err=b"boom")
    result = _launcher(proc, 0.1, commands).run(LaunchRequest(NAME, "/w", []), lambda: False)
    assert result.exit_code == 1 and not result.timed_out and not result.cancelled and not result.oom_killed
    assert (result.stdout, result.stderr) == ("hello", "boom")
    assert commands[-1] == REMOVE and commands[0][1] == "inspect"


def test_docker_launcher_bounds_flooded_output_and_keeps_the_report_at_the_end():
    flood = b"x" * (8 * 1024 * 1024) + f"{JUNIT_BEGIN}<testsuite/>{JUNIT_END}".encode()
    proc = FakeProc(finish_after=1, out=flood, err=b"y" * (2 * 1024 * 1024))
    result = _launcher(proc, 0.1, []).run(LaunchRequest(NAME, "/w", []), lambda: False)
    assert len(result.stdout) < 4 * 1024 * 1024 and "[output truncated]" in result.stdout
    assert extract_junit(result.stdout) == "<testsuite/>"
    assert len(result.stderr) < 1024 * 1024 + 100 and result.stderr.endswith("[output truncated]\n")


def test_docker_launcher_kills_and_removes_container_on_timeout():
    proc = FakeProc(finish_after=None)
    commands: list = []
    result = _launcher(proc, 30.0, commands).run(LaunchRequest(NAME, "/w", []), lambda: False)
    assert result.timed_out and result.exit_code is None and proc.killed
    assert commands == [REMOVE]


def test_docker_launcher_stops_on_cancel():
    proc = FakeProc(finish_after=None)
    commands: list = []
    result = _launcher(proc, 0.1, commands).run(LaunchRequest(NAME, "/w", []), lambda: True)
    assert result.cancelled and proc.killed and commands == [REMOVE]


def test_docker_launcher_removes_container_when_the_cancel_check_fails():
    proc = FakeProc(finish_after=None)
    commands: list = []

    def broken():
        raise RuntimeError("database went away")

    with pytest.raises(RuntimeError):
        _launcher(proc, 0.1, commands).run(LaunchRequest(NAME, "/w", []), broken)
    assert proc.killed and commands == [REMOVE]


def test_docker_launcher_reports_memory_limit():
    result = _launcher(FakeProc(finish_after=0, returncode=137), 0.1, [], oom=b"true\n").run(
        LaunchRequest(NAME, "/w", []), lambda: False)
    assert result.oom_killed and result.exit_code == 137


@pytest.mark.parametrize(("returncode", "stderr", "problem"), [
    (0, b"", None), (1, b"Error: No such container: x", None),
    (1, b"daemon error", "container cleanup exited 1"),
])
def test_terminate_reports_a_container_that_could_not_be_removed(returncode, stderr, problem):
    launcher = DockerSandboxLauncher(
        SandboxPolicy(), image=PINNED,
        run_cmd=lambda argv, **_: subprocess.CompletedProcess(argv, returncode, stdout=b"", stderr=stderr))
    assert launcher.terminate(NAME) == problem
    assert "not recognised" in launcher.terminate("production-db")


def test_terminate_and_oom_check_survive_a_missing_docker_client():
    def missing(*_, **__):
        raise FileNotFoundError("docker")

    launcher = DockerSandboxLauncher(SandboxPolicy(), image=PINNED, run_cmd=missing)
    assert launcher.terminate(NAME) == "container cleanup failed: FileNotFoundError"
    assert launcher._oom_killed(NAME) is False
    assert DisabledLauncher().terminate(NAME) is None


# ------------------------------------------------------------------ #47 results, #49 logs

JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="4">
<testcase classname="test_generated" name="test_ok" time="0.012"/>
<testcase classname="test_generated" name="test_bad" time="0.020"><failure message="assert 1 == 2">E   assert 1 == 2</failure></testcase>
<testcase classname="test_generated" name="test_err" time="0.001"><error message="fixture missing"/></testcase>
<testcase classname="test_generated" name="test_skip" time="0"><skipped message="needs data"/></testcase>
</testsuite></testsuites>"""


def test_parse_junit_records_each_status_from_runner_evidence():
    stdout = f"collected 4 items\n{JUNIT_BEGIN}\n{JUNIT}\n{JUNIT_END}\n"
    suite = parse_junit_xml(extract_junit(stdout))
    assert [c["status"] for c in suite.cases] == ["PASSED", "FAILED", "ERROR", "SKIPPED"]
    assert suite.counts() == {"PASSED": 1, "FAILED": 1, "ERROR": 1, "SKIPPED": 1, "TIMEOUT": 0}
    assert suite.cases[0]["duration_ms"] == 12 and suite.cases[1]["traceback"].startswith("assert 1 == 2")
    reconcile_with_collected(suite, ["a", "b", "c", "d"])
    assert suite.problem is None
    reconcile_with_collected(suite, ["a"])
    assert "collected" in suite.problem


@pytest.mark.parametrize("xml", [
    '<!DOCTYPE x [<!ENTITY a "aaaa">]><testsuite><testcase name="t"/></testsuite>',
    "<testsuite><testcase",
    "<testsuite>" + "<testcase name='t'/>" * 200_000 + "</testsuite>",
])
def test_parse_junit_rejects_unsafe_or_broken_reports(xml):
    with pytest.raises(JUnitError):
        parse_junit_xml(xml)


@pytest.mark.parametrize("stdout", [
    f"{JUNIT_BEGIN}<a/>{JUNIT_END}{JUNIT_BEGIN}<b/>{JUNIT_END}",  # generated code printed its own report
    f"{JUNIT_BEGIN}{JUNIT_BEGIN}<a/>{JUNIT_END}",
    f"{JUNIT_END}<a/>{JUNIT_BEGIN}",
])
def test_extract_junit_rejects_ambiguous_reports(stdout):
    with pytest.raises(JUnitError):
        extract_junit(stdout)


@pytest.mark.parametrize(("xml", "exit_code", "ok"), [
    ("<s><testcase name='a'/></s>", 0, True),
    ("<s><testcase name='a'><failure/></testcase></s>", 1, True),
    ("<s><testcase name='a'><error/></testcase></s>", 1, True),
    ("<s/>", 5, True),
    ("<s><testcase name='a'/></s>", 5, False),
    ("<s><testcase name='a'/></s>", 1, False),
    ("<s><testcase name='a'><failure/></testcase></s>", 0, False),
    ("<s/>", 0, False),
])
def test_report_must_agree_with_pytest_exit_code(xml, exit_code, ok):
    suite = parse_junit_xml(xml)
    if ok:
        check_exit_code(suite, exit_code)
    else:
        with pytest.raises(JUnitError, match="contradicts"):
            check_exit_code(suite, exit_code)


def test_logs_do_not_repeat_the_junit_report():
    logs = sanitize_logs(f"before\n{JUNIT_BEGIN}\n{JUNIT}\n{JUNIT_END}\nafter", "")
    assert [entry["message"] for entry in logs] == ["before", "", "after"]


def test_extract_junit_absent_returns_none():
    assert extract_junit("no markers here") is None


def test_logs_are_redacted_masked_and_capped():
    secret = "gsk_live_super_secret_value_123456"
    logs = sanitize_logs(f"PASSED test_ok\n/srv/work/abc/test_generated.py:3\x07\nkey={secret}\n", "Traceback Error",
                         host_paths=["/srv/work/abc"], secrets=[secret])
    text = str(logs)
    assert secret not in text and "/srv/work/abc" not in text and "\x07" not in text
    assert "/workspace/test_generated.py:3" in text
    assert logs[0]["level"] == "PASS" and logs[-1] == {"stream": "stderr", "level": "FAIL", "message": "Traceback Error"}
    capped = sanitize_logs("y" * 100 + "\n" + "z" * 100, "", limit_bytes=150)
    assert capped[-1]["message"] == "[log truncated at 1 MiB]" and len(capped) == 2
    assert sum(len(entry["message"].encode("utf-8")) + 1 for entry in capped) <= 150
    tight_capped = sanitize_logs("y" * 140 + "\n" + "z" * 100, "", limit_bytes=150)
    assert tight_capped[-1]["message"] == "[log truncated at 1 MiB]"
    assert sum(len(entry["message"].encode("utf-8")) + 1 for entry in tight_capped) <= 150


# ------------------------------------------------------------------ #48 oracle

ROWS = [
    {"row_number": 2, "task_id": "t1", "function_name": "divide", "input_data": "[6, 2]", "expected_output": 3.0},
    {"row_number": 3, "task_id": "t2", "function_name": "divide", "input_data": "[1, 4]", "expected_output": 9},
    {"row_number": 4, "task_id": "t3", "function_name": "divide", "input_data": "[1, 0]", "expected_output": 0},
    {"row_number": 5, "task_id": "t4", "function_name": "divide", "input_data": "[8, 2]", "expected_output": None},
    {"row_number": 6, "task_id": "t5", "function_name": "divide", "input_data": "[9, 3]", "expected_output": None},
]


def _resolve(references):
    return resolve_rows(ROWS, references=references, dataset_id="ds", dataset_revision=3,
                        dataset_sha256="d" * 64, reference_source_sha256="s" * 64)


def test_oracle_with_reference_run_verifies_quarantines_and_labels():
    result = _resolve({
        2: ReferenceObservation(output="3"),             # 3.0 == 3 -> verified
        3: ReferenceObservation(output="0.25"),          # conflicts with 9 -> quarantined
        4: ReferenceObservation(error="ZeroDivisionError"),  # reference failed -> quarantined
        5: ReferenceObservation(output="4.0"),           # no expected -> reference-observed
    })
    by_row = {r["row_number"]: r for r in result["rows"]}
    assert by_row[2]["source"] == "DATASET_VERIFIED" and by_row[2]["verified"] and by_row[2]["is_ground_truth"]
    assert by_row[3]["source"] == "QUARANTINED" and by_row[3]["expected_output"] is None and not by_row[3]["usable"]
    assert by_row[4]["source"] == "QUARANTINED"
    assert by_row[5]["source"] == "REFERENCE_OBSERVED" and by_row[5]["is_ground_truth"] is False
    assert by_row[5]["expected_output"] == "4.0" and by_row[5]["usable"]
    assert by_row[6]["source"] == "UNAVAILABLE" and "ORACLE_UNAVAILABLE" in by_row[6]["reason"]
    assert by_row[2]["provenance"] == {"expected_from": None, "dataset_id": "ds", "dataset_revision": 3, "dataset_sha256": "d" * 64,
                                       "row_number": 2, "reference_source_sha256": "s" * 64}
    assert result["summary"]["QUARANTINED"] == 2 and result["reference_run"] is True


def test_oracle_without_reference_run_never_invents_expected_values():
    result = _resolve(None)
    sources = [r["source"] for r in result["rows"]]
    assert sources == ["DATASET_UNVERIFIED"] * 3 + ["UNAVAILABLE"] * 2
    assert all(not r["verified"] for r in result["rows"])
    assert all(not r["usable"] and not r["is_ground_truth"] for r in result["rows"])
    assert result["reference_run"] is False


def test_oracle_preserves_json_null_distinct_from_missing_or_blank():
    rows = [
        {
            "row_number": 10,
            "task_id": "null-parsed",
            "function_name": "noop",
            "input_data": "[]",
            "expected_output": None,
            "expected_output_provenance": "csv",
        },
        {
            "row_number": 11,
            "task_id": "null-string",
            "function_name": "noop",
            "input_data": "[]",
            "expected_output": "null",
            "expected_output_provenance": "csv",
        },
        {
            "row_number": 12,
            "task_id": "missing-none",
            "function_name": "noop",
            "input_data": "[]",
            "expected_output": None,
            "expected_output_provenance": None,
        },
    ]
    unverified = resolve_rows(
        rows,
        references=None,
        dataset_id="ds",
        dataset_revision=1,
        dataset_sha256="d" * 64,
        reference_source_sha256="s" * 64,
    )
    by_row = {r["row_number"]: r for r in unverified["rows"]}
    assert by_row[10]["source"] == "DATASET_UNVERIFIED"
    assert by_row[10]["expected_output"] == "null"
    assert by_row[10]["usable"] is False and by_row[10]["is_ground_truth"] is False
    assert by_row[11]["source"] == "DATASET_UNVERIFIED" and by_row[11]["expected_output"] == '"null"'
    assert by_row[12]["source"] == "UNAVAILABLE" and by_row[12]["expected_output"] is None

    verified = resolve_rows(
        rows,
        references={10: ReferenceObservation(output="None"), 11: ReferenceObservation(output="0")},
        dataset_id="ds",
        dataset_revision=1,
        dataset_sha256="d" * 64,
        reference_source_sha256="s" * 64,
    )
    v_by_row = {r["row_number"]: r for r in verified["rows"]}
    assert v_by_row[10]["source"] == "DATASET_VERIFIED"
    assert v_by_row[10]["usable"] is True and v_by_row[10]["is_ground_truth"] is True
    assert v_by_row[11]["source"] == "QUARANTINED" and v_by_row[11]["usable"] is False


@pytest.mark.parametrize(("a", "b", "same"), [
    ("3", "3.0", True), ("0.1 + 0.2", "0.30000000000000004", False), ("0.30000000000000004", "0.3", True),
    ("'3'", "3", False), ("[1, 2]", "[1, 2]", True), ("True", "1", False), ("hello", "hello", True),
    ("null", "None", True), ("null", "null", True), ("null", "0", False), ("null", "'null'", False),
])
def test_outputs_match(a, b, same):
    assert outputs_match(a, b) is same


@pytest.mark.parametrize("duration", ["-1", "-0.0001", "nan", "inf", "-Inf", "1e999", "bad"])
def test_invalid_testcase_times_fail_closed(duration):
    with pytest.raises(JUnitError):
        parse_junit_xml(f"<testsuite><testcase time='{duration}'/></testsuite>")


def _inputs(tmp_path):
    (tmp_path / "target.py").write_bytes(b"target\n")
    (tmp_path / "test_generated.py").write_bytes(b"tests\n")
    return LaunchRequest(NAME, str(tmp_path))


def _signed_stdout(payload, key):
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    signature = hmac.new(bytes.fromhex(key), canonical, hashlib.sha256).hexdigest()
    envelope = json.dumps({"payload": payload, "signature": signature})
    return f"{JUNIT_BEGIN}{JUNIT}{JUNIT_END}\n{EVIDENCE_BEGIN}\n{envelope}\n{EVIDENCE_END}"


def test_evidence_requires_one_signature_and_all_ticket_bindings():
    secret = secrets.token_hex(32)
    bindings = {key: secrets.token_hex(32) for key in ("nonce", "source_sha256", "artifact_sha256")}
    payload = dict(bindings, verified=True, coverage={"value": 0})
    expected = {f"expected_{key}": value for key, value in bindings.items()}
    expected["expected_hmac_secret"] = secret
    stdout = _signed_stdout(payload, secret)
    assert extract_verified_evidence(stdout, **expected) == payload
    for invalid in (
        "", stdout * 2, stdout.replace('"value": 0', '"value": 1'), stdout[:-4],
        _signed_stdout(dict(payload, verified=1), secret),
        *(_signed_stdout(payload | {field: "0" * 64}, secret) for field in bindings),
    ):
        with pytest.raises(EvidenceError):
            extract_verified_evidence(invalid, **expected)
    logs = str(sanitize_logs("visible\n" + stdout, stdout))
    assert "visible" in logs and "signature" not in logs and "test_generated" not in logs


def test_seccomp_policy_is_applied_only_from_an_existing_profile(tmp_path):
    profile = Path(__file__).resolve().parents[3] / "infra/security/seccomp.json"
    policy = SandboxPolicy(seccomp_profile=str(profile))
    kwargs = dict(image=PINNED, container_name=NAME, workspace_host_path=str(tmp_path))
    args = build_docker_run_args(policy, command=None, **kwargs)
    assert f"seccomp={profile}" in args and "TQL_SANDBOX_LAUNCH=1" in args and "-i" in args
    args = build_docker_run_args(policy, command=["python", "-c", "pass"], **kwargs)
    assert "TQL_SANDBOX_LAUNCH=1" not in args and "-i" not in args
    with pytest.raises(ValueError):
        build_docker_run_args(SandboxPolicy(seccomp_profile=str(tmp_path / "missing")), command=None, **kwargs)
    data = json.loads(profile.read_text())
    assert data["defaultAction"] == "SCMP_ACT_ERRNO"
    allowed = {name for rule in data["syscalls"] if rule["action"] == "SCMP_ACT_ALLOW" for name in rule["names"]}
    assert {"clone", "wait4", "waitid", "execve", "pipe2", "dup2"} <= allowed
    assert not allowed.intersection({"socket", "ptrace", "mount", "unshare", "bpf", "io_uring_setup"})


def test_default_command_uses_single_use_ticket_and_verifies_output(tmp_path, monkeypatch):
    request = _inputs(tmp_path)
    nonce, key = secrets.token_hex(32), secrets.token_hex(32)
    tokens = iter((nonce, key))
    monkeypatch.setattr(secrets, "token_hex", lambda size: next(tokens))
    payload = dict(verified=True, nonce=nonce, source_sha256=hashlib.sha256(b"target\n").hexdigest(),
                   artifact_sha256=hashlib.sha256(b"tests\n").hexdigest())
    proc = FakeProc(0, returncode=1, out=_signed_stdout(payload, key).encode())
    ticket = bytearray()

    class Stdin(io.BytesIO):
        def close(self):
            ticket.extend(self.getvalue())
            super().close()

    proc.stdin = Stdin()
    result = _launcher(proc, 0.1, []).run(request, lambda: False)
    assert ticket.count(b"\n") == 1 and json.loads(ticket) == {
        "ticket_version": 1, "execution_id": request.execution_id, "nonce": nonce,
        "hmac_secret": key, "workspace_dir": "/workspace", "tmp_dir": "/tmp",
        "source_sha256": payload["source_sha256"], "artifact_sha256": payload["artifact_sha256"],
        "max_mutants": 24, "per_mutant_timeout_seconds": 3.0,
    }
    assert result.verified_evidence == payload
    assert extract_junit(result.stdout) == JUNIT and "signature" not in result.stdout


def _remote(secret, handler):
    return RemoteHttpSandboxLauncher(
        SandboxPolicy(), image=PINNED, security_review_id="SR-1", launcher_url="http://launcher",
        launcher_secret=secret, transport=httpx.MockTransport(handler), poll_seconds=0.005,
    )


def _response(request, secret, data):
    body = json.dumps(data).encode()
    signature = request_signature(secret, "RESPONSE", request.url.path,
                                  request.headers["X-TQL-Timestamp"], request.headers["X-TQL-Nonce"], body)
    return httpx.Response(200, content=body, headers={"X-TQL-Signature": signature})


def test_remote_signs_exact_body_and_cancels_in_flight(tmp_path):
    secret = secrets.token_hex(32)
    started, stopped = threading.Event(), threading.Event()
    request = _inputs(tmp_path)
    calls = []

    def handler(req):
        calls.append(req.url.path)
        ts, nonce = req.headers["X-TQL-Timestamp"], req.headers["X-TQL-Nonce"]
        digest = hashlib.sha256(req.content).hexdigest()
        signed = f"POST\n{req.url.path}\n{ts}\n{nonce}\n{digest}".encode()
        assert req.headers["X-TQL-Signature"] == hmac.new(secret.encode(), signed, "sha256").hexdigest()
        if req.url.path.endswith("/cancel"):
            stopped.set()
            return _response(req, secret, {"status": "cancelled"})
        assert json.loads(req.content)["test_code"] == "tests\n"
        started.set()
        assert stopped.wait(3)
        return _response(req, secret, dict(exit_code=None, stdout="", stderr="", duration_ms=None, cancelled=True))

    assert _remote(secret, handler).run(request, started.is_set).cancelled
    assert calls == ["/v1/executions/run", f"/v1/executions/{request.execution_id}/cancel"]


@pytest.mark.parametrize("signed", [False, True])
def test_remote_refuses_unsigned_response_or_missing_evidence(tmp_path, signed):
    secret = secrets.token_hex(32)
    settings = Settings(sandbox_launcher_secret=secret)
    assert secret not in repr(settings) and "sandbox_launcher_secret" not in settings.model_dump()

    def handler(req):
        data = dict(exit_code=0, stdout=JUNIT, stderr="", duration_ms=1)
        return _response(req, secret, data) if signed else httpx.Response(200, json=data)

    with pytest.raises(EvidenceError):
        _remote(secret, handler).run(_inputs(tmp_path), lambda: False)


def test_host_authentication_allowlists_replay_and_workspace(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3]))
    from infra.launcher import server

    secret = secrets.token_hex(32)
    root = tmp_path / "private"
    monkeypatch.setenv("LAUNCHER_WORK_ROOT", str(root))
    monkeypatch.setenv("LAUNCHER_ALLOWED_REVIEWS", "SR-1")
    monkeypatch.setenv("LAUNCHER_ALLOWED_IMAGES", PINNED)
    monkeypatch.setenv("SANDBOX_LAUNCHER_SECRET", secret)
    for key, value in (
        ("SANDBOX_LAUNCHER_SECRET", "short"), ("LAUNCHER_ALLOWED_REVIEWS", ""),
        ("LAUNCHER_ALLOWED_IMAGES", "unreviewed"), ("LAUNCHER_SECCOMP_PROFILE", str(root / "missing")),
    ):
        with monkeypatch.context() as context:
            context.setenv(key, value)
            with pytest.raises(ValueError):
                server.create_app()

    def run(self, request, should_cancel):
        path = Path(request.workspace_host_path)
        assert path.parent == root and root.stat().st_mode & 0o777 == 0o700
        assert path.stat().st_mode & 0o777 == 0o755
        assert {p.name for p in path.iterdir()} == {"test_generated.py", "target.py"}
        assert all(not p.is_symlink() and p.stat().st_mode & 0o777 == 0o644 for p in path.iterdir())
        assert self.policy.seccomp_profile and request.command is None and not should_cancel()
        return LaunchResult(0, "", "", 1, verified_evidence={
            "verified": True, "source_sha256": request.source_sha256, "artifact_sha256": request.artifact_sha256,
        })

    monkeypatch.setattr(DockerSandboxLauncher, "run", run)
    client = TestClient(server.create_app())
    path = "/v1/executions/run"
    assert client.get("/health").json() == {"status": "ok"}
    assert client.post(path).status_code == 401
    data = dict(execution_id=str(uuid.uuid4()), review_id="SR-1", image=PINNED,
                target_code="x", test_code="x", source_sha256=hashlib.sha256(b"x").hexdigest(),
                artifact_sha256=hashlib.sha256(b"x").hexdigest(), timeout_seconds=60)

    def post(payload, nonce=None, offset=0):
        body = json.dumps(payload).encode()
        ts = str(int(time.time()) + offset)
        nonce = nonce or secrets.token_hex(32)
        return client.post(path, content=body, headers={
            "X-TQL-Timestamp": ts, "X-TQL-Nonce": nonce,
            "X-TQL-Signature": request_signature(secret, "POST", path, ts, nonce, body),
        })

    assert post(data, offset=80).status_code == 401
    assert post(dict(data, execution_id="../bad")).status_code == 422
    assert post(dict(data, review_id="SR-2")).status_code == 403
    assert post(dict(data, image="another@sha256:" + "a" * 64)).status_code == 403
    assert post(dict(data, test_code="changed")).status_code == 422
    assert post(dict(data, target_code="é" * 530000)).status_code == 413
    nonce = secrets.token_hex(32)
    response = post(data, nonce)
    assert response.status_code == 200 and response.json()["verified_evidence"]["verified"]
    assert post(data, nonce).status_code == 409
    assert not list(root.iterdir())


def test_cancel_removing_docker_before_first_poll_needs_no_envelope(tmp_path):
    proc = FakeProc(0, returncode=137)
    proc.stdin = io.BytesIO()
    result = _launcher(proc, 0.1, []).run(_inputs(tmp_path), lambda: True)
    assert result.cancelled and result.exit_code is None and result.verified_evidence is None


def test_remote_and_host_agree_on_signed_run_and_inflight_cancel(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3]))
    from infra.launcher import server

    secret = secrets.token_hex(32)
    root = tmp_path / "private"
    monkeypatch.setenv("LAUNCHER_WORK_ROOT", str(root))
    monkeypatch.setenv("LAUNCHER_ALLOWED_REVIEWS", "SR-1")
    monkeypatch.setenv("LAUNCHER_ALLOWED_IMAGES", PINNED)
    monkeypatch.setenv("SANDBOX_LAUNCHER_SECRET", secret)
    request = _inputs(tmp_path)
    started, stopped = threading.Event(), threading.Event()
    terminated = []

    def terminate(self, name):
        terminated.append(name)
        stopped.set()

    def run(self, staged, should_cancel):
        assert staged.container_name == request.container_name
        assert Path(staged.workspace_host_path).parent == root
        if cancel:
            started.set()
            assert stopped.wait(3) and should_cancel()
            return LaunchResult(None, "", "", 5, cancelled=True)
        return LaunchResult(1, f"{JUNIT_BEGIN}{JUNIT}{JUNIT_END}", "", 12, verified_evidence={
            "verified": True, "source_sha256": staged.source_sha256,
            "artifact_sha256": staged.artifact_sha256,
        })

    monkeypatch.setattr(DockerSandboxLauncher, "run", run)
    monkeypatch.setattr(DockerSandboxLauncher, "terminate", terminate)
    with TestClient(server.create_app()) as client:
        def invoke(req):
            response = client.post(req.url.path, headers=req.headers, content=req.content)
            return httpx.Response(response.status_code, content=response.content, headers=response.headers)

        remote = _remote(secret, invoke)
        cancel = False
        outcome = remote.run(request, started.is_set)
        assert outcome.verified_evidence["verified"] and outcome.exit_code == 1
        cancel = True
        assert remote.run(request, started.is_set).cancelled
        assert terminated == [NAME] and not list(root.iterdir())
