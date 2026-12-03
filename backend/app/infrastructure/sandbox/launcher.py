"""Sandbox launchers (FR-EXE-001/004, NFR-SEC-002) — #45, #46, #49.

``DisabledLauncher`` is the default and never runs code. ``DockerSandboxLauncher`` is only returned by
``get_launcher`` when ``SANDBOX_EXECUTION_ENABLED=true``, a ``SANDBOX_SECURITY_REVIEW_ID`` is set and the
image is pinned by ``@sha256:`` digest, and it must run inside a dedicated launcher service — never in the API or worker containers, which must
not mount the Docker socket. Even then the in-image runner (``sandbox/runner/main.py``) fails closed
(exit 78) until the security sign-off replaces it, so no untrusted code runs from this branch.
"""

from __future__ import annotations

import subprocess  # noqa: S404 — only argv lists built by policy.build_docker_run_args
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import IO, Protocol

from app.infrastructure.sandbox.policy import (
    SandboxPolicy,
    build_docker_run_args,
    is_container_name,
    is_pinned_image,
)
from app.infrastructure.sandbox.results import MAX_JUNIT_BYTES

RUNNER_DISABLED_EXIT_CODE = 78  # sandbox/runner/main.py fail-closed gate
OUTPUT_TRUNCATED = b"\n[output truncated]\n"
_READ_BYTES = 64 * 1024
_DRAIN_SECONDS = 10.0


class SandboxDisabledError(Exception):
    """Execution is disabled until the sandbox security review passes (AGENTS.md)."""


@dataclass(frozen=True)
class LaunchRequest:
    container_name: str
    workspace_host_path: str
    command: list[str]


@dataclass(frozen=True)
class LaunchResult:
    exit_code: int | None
    stdout: str
    stderr: str
    duration_ms: int | None
    timed_out: bool = False
    cancelled: bool = False
    oom_killed: bool = False
    cleanup_error: str | None = None


class SandboxLauncher(Protocol):
    policy: SandboxPolicy

    def run(self, request: LaunchRequest, should_cancel: Callable[[], bool]) -> LaunchResult: ...

    def terminate(self, container_name: str) -> str | None: ...


class DisabledLauncher:
    """Fail-closed default: refuses every request without touching the host."""

    def __init__(self, policy: SandboxPolicy | None = None) -> None:
        self.policy = policy or SandboxPolicy()

    def run(self, request: LaunchRequest, should_cancel: Callable[[], bool]) -> LaunchResult:
        raise SandboxDisabledError(
            "Sandbox execution is disabled until the sandbox security review passes"
        )

    def terminate(self, container_name: str) -> str | None:
        return None  # nothing was ever started


class _BoundedCapture:
    """Drains a pipe to the end but keeps only its first and last bytes.

    The head is the log; the tail keeps the JUnit report, which the runner prints last. Draining matters:
    an unread pipe blocks the container, and an unbounded buffer lets its output exhaust our memory.
    """

    def __init__(self, stream: IO[bytes], head_limit: int, tail_limit: int) -> None:
        self._head_limit, self._tail_limit = head_limit, tail_limit
        self._head, self._tail = bytearray(), bytearray()
        self._total = 0
        self._thread = threading.Thread(target=self._drain, args=(stream,), daemon=True)
        self._thread.start()

    def _drain(self, stream: IO[bytes]) -> None:
        try:
            while chunk := stream.read1(_READ_BYTES):  # type: ignore[attr-defined]
                self._total += len(chunk)
                room = self._head_limit - len(self._head)
                self._head += chunk[:room]
                self._tail += chunk[room:]
                del self._tail[: max(0, len(self._tail) - self._tail_limit)]
        except (OSError, ValueError):
            return  # the pipe was closed while the container was being stopped

    def text(self, timeout: float) -> str:
        self._thread.join(timeout)
        dropped = self._total > len(self._head) + len(self._tail)
        data = bytes(self._head) + (OUTPUT_TRUNCATED if dropped else b"") + bytes(self._tail)
        return data.decode("utf-8", errors="replace")


class DockerSandboxLauncher:
    """Runs one ephemeral container with the approved policy; always kills and removes it."""

    def __init__(
        self,
        policy: SandboxPolicy,
        *,
        image: str,
        poll_seconds: float = 0.25,
        popen: Callable[..., subprocess.Popen[bytes]] = subprocess.Popen,
        run_cmd: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.policy = policy
        self.image = image
        self.poll_seconds = poll_seconds
        self._popen = popen
        self._run = run_cmd
        self._clock = clock

    def terminate(self, container_name: str) -> str | None:
        """Kills and removes the container. Returns a problem to report, or None (also when absent)."""
        if not is_container_name(container_name):
            return "container name was not recognised; nothing was removed"
        try:
            done = self._run(
                ["docker", "rm", "-f", container_name], capture_output=True, timeout=30, check=False
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return f"container cleanup failed: {type(exc).__name__}"
        if done.returncode != 0 and b"No such container" not in (done.stderr or b""):
            return f"container cleanup exited {done.returncode}"
        return None

    def _oom_killed(self, container_name: str) -> bool:
        try:
            done = self._run(
                ["docker", "inspect", "--format", "{{.State.OOMKilled}}", container_name],
                capture_output=True, timeout=30, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return done.returncode == 0 and (done.stdout or b"").strip() == b"true"

    def run(self, request: LaunchRequest, should_cancel: Callable[[], bool]) -> LaunchResult:
        argv = build_docker_run_args(
            self.policy,
            image=self.image,
            container_name=request.container_name,
            workspace_host_path=request.workspace_host_path,
            command=request.command,
        )
        started = self._clock()
        proc = self._popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
        assert proc.stdout is not None and proc.stderr is not None
        limit = self.policy.log_limit_bytes
        out = _BoundedCapture(proc.stdout, limit, MAX_JUNIT_BYTES + _READ_BYTES)
        err = _BoundedCapture(proc.stderr, limit, 0)
        timed_out = cancelled = oom_killed = False
        cleanup_error: str | None = None
        try:
            while proc.poll() is None:
                if self._clock() - started > self.policy.timeout_seconds:
                    timed_out = True
                    break
                if should_cancel():
                    cancelled = True
                    break
                time.sleep(self.poll_seconds)
            duration_ms = int((self._clock() - started) * 1000)
            if not (timed_out or cancelled):
                oom_killed = self._oom_killed(request.container_name)
        finally:
            # Also when should_cancel() or the poll raises: never leave a container behind (FR-EXE-004).
            cleanup_error = self.terminate(request.container_name)
            if proc.poll() is None:
                proc.kill()
        return LaunchResult(
            exit_code=None if (timed_out or cancelled) else proc.returncode,
            stdout=out.text(_DRAIN_SECONDS),
            stderr=err.text(_DRAIN_SECONDS),
            duration_ms=duration_ms,
            timed_out=timed_out,
            cancelled=cancelled,
            oom_killed=oom_killed,
            cleanup_error=cleanup_error,
        )


def get_launcher(
    *, enabled: bool, security_review_id: str | None, image: str, policy: SandboxPolicy | None = None
) -> SandboxLauncher:
    """Needs the flag AND a recorded security review ID AND an image pinned by digest."""
    active_policy = policy or SandboxPolicy()
    if enabled and security_review_id and security_review_id.strip() and is_pinned_image(image):
        return DockerSandboxLauncher(active_policy, image=image)
    return DisabledLauncher(active_policy)
