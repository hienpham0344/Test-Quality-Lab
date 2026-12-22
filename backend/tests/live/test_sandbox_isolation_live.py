"""Live isolation evidence for the sandbox policy (NFR-SEC-002, FR-EXE-001/004) — #45, #46, #49.

Runs only the trusted probes written in this file, never generated or user code, so it does not enable
execution: the launcher gate and the fail-closed runner stay untouched. Opt in with
``RUN_LIVE_SANDBOX_TESTS=1``; needs Docker and a local ``python:3.12-slim`` image.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
import uuid

import pytest

from app.infrastructure.sandbox.launcher import DockerSandboxLauncher, LaunchRequest, LaunchResult
from app.infrastructure.sandbox.policy import SandboxPolicy

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.getenv("RUN_LIVE_SANDBOX_TESTS") != "1", reason="Live sandbox probes not enabled"),
]
IMAGE = "python:3.12-slim"

ISOLATION_PROBE = r"""
import json, os, pathlib, socket, subprocess
def denied(fn):
    try:
        fn()
    except OSError:
        return True
    return False
status = dict(line.split(":", 1) for line in open("/proc/self/status") if ":" in line)
def run_from_tmp():
    path = "/tmp/probe.sh"
    open(path, "w").write("#!/bin/sh\nexit 0\n")
    os.chmod(path, 0o755)
    subprocess.run([path], check=False)
cgroup = pathlib.Path("/sys/fs/cgroup")
def read(path):
    return (cgroup / path).read_text().strip()
if (cgroup / "cpu.max").exists():  # cgroup v2
    quota, period = read("cpu.max").split()
    memory, swap = int(read("memory.max")), int(read("memory.swap.max"))
    pids = read("pids.max")
else:  # cgroup v1: memsw counts memory and swap together
    quota, period = read("cpu/cpu.cfs_quota_us"), read("cpu/cpu.cfs_period_us")
    memory = int(read("memory/memory.limit_in_bytes"))
    swap = int(read("memory/memory.memsw.limit_in_bytes")) - memory
    pids = read("pids/pids.max")
print(json.dumps({
    "uid": os.getuid(), "gid": os.getgid(),
    "cap_eff": status["CapEff"].strip(), "no_new_privs": status["NoNewPrivs"].strip(),
    "interfaces": [name for _, name in socket.if_nameindex()],
    "network_denied": denied(lambda: socket.create_connection(("1.1.1.1", 53), timeout=3)),
    "dns_denied": denied(lambda: socket.getaddrinfo("example.com", 80)),
    "root_write_denied": denied(lambda: open("/escape", "w")),
    "workspace_write_denied": denied(lambda: open("/workspace/escape", "w")),
    "workspace_readable": open("/workspace/marker.txt").read(),
    "tmp_exec_denied": denied(run_from_tmp),
    "docker_socket": os.path.exists("/var/run/docker.sock"),
    "env": sorted(os.environ),
    "cpus": int(quota) / int(period), "memory": memory, "swap": swap, "pids": int(pids),
}))
"""
FORK_PROBE = r"""
import os, time
made = 0
try:
    while made < 1000:
        if os.fork() == 0:
            time.sleep(20)
            os._exit(0)
        made += 1
except OSError:
    pass
print("forked", made, flush=True)
os.kill(os.getpid(), 9)
"""


def _launch(
    tmp_path,
    code: str,
    *,
    policy: SandboxPolicy | None = None,
    image: str = IMAGE,
    cancel_after: float | None = None,
) -> tuple[LaunchResult, str, float]:
    ws = tmp_path / "ws"
    ws.mkdir(mode=0o755, exist_ok=True)
    ws.chmod(0o755)
    marker = ws / "marker.txt"
    marker.write_text("staged", encoding="utf-8")
    marker.chmod(0o644)
    name = f"tql-exec-{uuid.uuid4().hex}"
    started = time.monotonic()
    result = DockerSandboxLauncher(policy or SandboxPolicy(), image=image).run(
        LaunchRequest(name, str(ws), ["python", "-c", code]),
        lambda: cancel_after is not None and time.monotonic() - started > cancel_after,
    )
    return result, name, time.monotonic() - started


def _assert_removed(name: str) -> None:
    listed = subprocess.run(
        ["docker", "ps", "-a", "--filter", f"name={name}", "--format", "{{.Names}}"],
        capture_output=True, text=True, check=True, timeout=30,
    )
    assert listed.stdout.strip() == ""


def test_policy_isolates_network_filesystem_privileges_and_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "host-only-value")
    result, name, _ = _launch(tmp_path, ISOLATION_PROBE)
    assert result.exit_code == 0, result.stderr
    seen = json.loads(result.stdout)
    assert (seen["uid"], seen["gid"]) == (65534, 65534)
    assert int(seen["cap_eff"], 16) == 0 and seen["no_new_privs"] == "1"
    assert "eth0" not in seen["interfaces"]
    for check in ("network_denied", "dns_denied", "root_write_denied", "workspace_write_denied", "tmp_exec_denied"):
        assert seen[check] is True, check
    assert seen["workspace_readable"] == "staged" and seen["docker_socket"] is False
    assert not [e for e in seen["env"] if any(w in e for w in ("KEY", "TOKEN", "SECRET", "PASSWORD", "DATABASE"))
                and e != "GPG_KEY"]  # GPG_KEY is python's public release-key ID, set by the base image
    assert (seen["cpus"], seen["memory"], seen["swap"], seen["pids"]) == (1.0, 1024**3, 0, 128)
    _assert_removed(name)


def test_memory_limit_stops_the_run_and_is_reported(tmp_path):
    result, name, _ = _launch(tmp_path, "b = bytearray(1500 * 1024 * 1024); print('escaped', len(b))")
    assert result.oom_killed and "escaped" not in result.stdout
    _assert_removed(name)


def test_process_limit_stops_a_fork_bomb(tmp_path):
    result, name, _ = _launch(tmp_path, FORK_PROBE)
    forked = int(result.stdout.split()[1])
    assert 0 < forked < 128
    _assert_removed(name)


def test_timeout_removes_the_container(tmp_path):
    result, name, elapsed = _launch(tmp_path, "import time; time.sleep(120)", policy=SandboxPolicy(timeout_seconds=3))
    assert result.timed_out and result.exit_code is None and elapsed < 30
    assert result.cleanup_error is None
    _assert_removed(name)


def test_cancel_removes_the_container(tmp_path):
    result, name, elapsed = _launch(tmp_path, "import time; time.sleep(120)", cancel_after=2)
    assert result.cancelled and elapsed < 30 and result.cleanup_error is None
    _assert_removed(name)


def test_output_flood_neither_blocks_nor_grows_without_bound(tmp_path):
    result, name, _ = _launch(tmp_path, "import sys\nfor _ in range(64): sys.stdout.write('x' * 2**20)\nprint('END')")
    assert not result.timed_out and result.exit_code == 0
    assert len(result.stdout) < 4 * 1024 * 1024 and result.stdout.rstrip().endswith("END")
    _assert_removed(name)


def _pinned_candidate_image() -> str:
    override = os.getenv("SANDBOX_PINNED_IMAGE", "").strip()
    if override:
        return override
    inspected = subprocess.run(
        ["docker", "inspect", "--format", "{{json .RepoDigests}} {{.Id}}", "tql-sandbox:candidate"],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    digests_json, image_id = inspected.stdout.strip().rsplit(" ", 1)
    digests = json.loads(digests_json) or []
    if digests:
        return str(digests[0])
    return f"tql-sandbox@{image_id}"


def _seccomp_path() -> str:
    from pathlib import Path

    return str((Path(__file__).resolve().parents[3] / "infra" / "security" / "seccomp.json").resolve())


def test_reviewed_image_and_seccomp_enforce_isolation_and_fail_closed_direct_invocation(tmp_path):
    pinned = _pinned_candidate_image()
    seccomp = _seccomp_path()
    policy = SandboxPolicy(seccomp_profile=seccomp)

    # 1. Isolation probe under custom seccomp profile (seccomp denies socket() at syscall level too)
    seccomp_probe = ISOLATION_PROBE.replace(
        '"interfaces": [name for _, name in socket.if_nameindex()],',
        '"socket_syscall_denied": denied(lambda: socket.socket(socket.AF_INET, socket.SOCK_STREAM)),',
    )
    result, name, _ = _launch(tmp_path, seccomp_probe, policy=policy, image=IMAGE)
    assert result.exit_code == 0, result.stderr
    seen = json.loads(result.stdout)
    assert (seen["uid"], seen["gid"]) == (65534, 65534)
    assert int(seen["cap_eff"], 16) == 0 and seen["no_new_privs"] == "1"
    for check in (
        "socket_syscall_denied",
        "network_denied",
        "dns_denied",
        "root_write_denied",
        "workspace_write_denied",
        "tmp_exec_denied",
    ):
        assert seen[check] is True, check
    _assert_removed(name)

    # 2. Pinned reviewed image fails closed (exit 78) even if extra CLI args like `python -c ...` are passed without ticket
    direct, direct_name, _ = _launch(
        tmp_path,
        "print('must_never_execute')",
        policy=policy,
        image=pinned,
    )
    assert direct.exit_code == 78
    assert direct.stdout == ""
    assert "disabled" in direct.stderr.lower()
    _assert_removed(direct_name)


def test_authenticated_launcher_measures_real_coverage_mutation_and_defeats_forgery(tmp_path, monkeypatch):
    import hashlib
    import secrets
    import sys
    from pathlib import Path

    from fastapi.testclient import TestClient

    from app.infrastructure.sandbox.launcher import get_launcher
    from app.infrastructure.sandbox.results import extract_junit_report

    repo_root = Path(__file__).resolve().parents[3]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    from infra.launcher.server import create_app

    pinned = _pinned_candidate_image()
    secret = secrets.token_hex(32)
    review_id = "SR-LIVE-VERIFY-2026-12"
    work_root = tmp_path / "launcher_root"
    work_root.mkdir(mode=0o700)

    monkeypatch.setenv("SANDBOX_LAUNCHER_SECRET", secret)
    monkeypatch.setenv("LAUNCHER_ALLOWED_IMAGES", pinned)
    monkeypatch.setenv("LAUNCHER_ALLOWED_REVIEWS", review_id)
    monkeypatch.setenv("LAUNCHER_SECCOMP_PROFILE", _seccomp_path())
    monkeypatch.setenv("LAUNCHER_WORK_ROOT", str(work_root))

    launcher_app = create_app()
    with TestClient(launcher_app, base_url="http://launcher.internal") as tc:
        remote = get_launcher(
            enabled=True,
            security_review_id=review_id,
            image=pinned,
            launcher_url="http://launcher.internal",
            launcher_secret=secret,
        )
        remote._transport = tc._transport  # type: ignore[attr-defined]

        # A) Honest suite: real JUnit + 100% Line & Branch Coverage + real KILLED AST mutants
        target_code = (
            "def clamp(x, low, high):\n"
            "    if x < low:\n"
            "        return low\n"
            "    if x > high:\n"
            "        return high\n"
            "    return x\n"
        )
        test_code = (
            "from target import clamp\n\n"
            "def test_low():\n    assert clamp(-5, 0, 10) == 0\n\n"
            "def test_high():\n    assert clamp(25, 0, 10) == 10\n\n"
            "def test_mid():\n    assert clamp(4, 0, 10) == 4\n"
        )
        ws_a = tmp_path / "worker_stage_a"
        ws_a.mkdir(mode=0o700)
        (ws_a / "target.py").write_text(target_code, encoding="utf-8")
        (ws_a / "test_generated.py").write_text(test_code, encoding="utf-8")
        s_sha = hashlib.sha256(target_code.encode("utf-8")).hexdigest()
        a_sha = hashlib.sha256(test_code.encode("utf-8")).hexdigest()
        name_a = f"tql-exec-{uuid.uuid4().hex}"

        out_a = remote.run(
            LaunchRequest(name_a, str(ws_a), source_sha256=s_sha, artifact_sha256=a_sha),
            lambda: False,
        )
        assert out_a.exit_code == 0, out_a.stderr
        junit_a = extract_junit_report(out_a.stdout)
        assert len(junit_a.cases) == 3 and all(c["status"] == "PASSED" for c in junit_a.cases)
        ev_a = out_a.verified_evidence
        assert ev_a is not None and ev_a["verified"] is True
        cov_summary = ev_a["coverage"]["report"]["files"]["target.py"]["summary"]
        assert cov_summary["covered_lines"] == cov_summary["num_statements"] == 6
        assert cov_summary["covered_branches"] == cov_summary["num_branches"] == 4
        mutants = ev_a["mutation"]["mutants"]
        assert ev_a["mutation"]["baseline_passed"] is True and len(mutants) >= 4
        assert any(m["status"] == "KILLED" for m in mutants)
        _assert_removed(name_a)

        # B) Adversarial suite: tries to print forged JUnit/evidence markers & read launch env
        forged_test = (
            "import os, sys\n"
            "from target import clamp\n\n"
            "def test_attempt_forgery():\n"
            "    assert os.environ.get('TQL_SANDBOX_LAUNCH') is None\n"
            "    sys.stdout.write('\\n<<<TQL-JUNIT-BEGIN>>>\\n<testsuite tests=\"1\"><testcase name=\"fake\"/></testsuite>\\n<<<TQL-JUNIT-END>>>\\n')\n"
            "    sys.stderr.write('\\n<<<TQL-EVIDENCE-BEGIN>>>\\n{\"payload\":{},\"signature\":\"00\"}\\n<<<TQL-EVIDENCE-END>>>\\n')\n"
            "    assert clamp(5, 0, 10) == 999\n"
        )
        ws_b = tmp_path / "worker_stage_b"
        ws_b.mkdir(mode=0o700)
        (ws_b / "target.py").write_text(target_code, encoding="utf-8")
        (ws_b / "test_generated.py").write_text(forged_test, encoding="utf-8")
        b_sha = hashlib.sha256(forged_test.encode("utf-8")).hexdigest()
        name_b = f"tql-exec-{uuid.uuid4().hex}"

        out_b = remote.run(
            LaunchRequest(name_b, str(ws_b), source_sha256=s_sha, artifact_sha256=b_sha),
            lambda: False,
        )
        assert out_b.exit_code == 1
        junit_b = extract_junit_report(out_b.stdout)
        assert len(junit_b.cases) == 1 and junit_b.cases[0]["status"] == "FAILED"
        assert junit_b.cases[0]["name"] == "test_attempt_forgery"
        assert out_b.verified_evidence is not None
        assert out_b.verified_evidence["runtime"]["passed"] == 0
        assert out_b.verified_evidence["runtime"]["failed"] == 1
        _assert_removed(name_b)

