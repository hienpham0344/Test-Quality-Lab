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


def _launch(tmp_path, code: str, *, policy: SandboxPolicy | None = None, cancel_after: float | None = None
            ) -> tuple[LaunchResult, str, float]:
    (tmp_path / "marker.txt").write_text("staged", encoding="utf-8")
    name = f"tql-exec-{uuid.uuid4().hex}"
    started = time.monotonic()
    result = DockerSandboxLauncher(policy or SandboxPolicy(), image=IMAGE).run(
        LaunchRequest(name, str(tmp_path), ["python", "-c", code]),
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
