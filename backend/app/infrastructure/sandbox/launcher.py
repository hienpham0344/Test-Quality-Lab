"""Worker-side authenticated client and host-only Docker adapter (FR-EXE-001/004)."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import subprocess  # noqa: S404 — only argv lists built by policy.build_docker_run_args
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, replace
from pathlib import Path
from typing import IO, Any, Protocol, TypedDict
from urllib.parse import urlsplit

import httpx
from pydantic import TypeAdapter

from app.infrastructure.sandbox.policy import (
    SandboxPolicy,
    build_docker_run_args,
    is_container_name,
    is_pinned_image,
)
from app.infrastructure.sandbox.results import (
    MAX_EVIDENCE_BYTES,
    MAX_JUNIT_BYTES,
    EvidenceError,
    extract_verified_evidence,
    strip_evidence,
)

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
    command: list[str] | None = None
    source_sha256: str | None = None
    artifact_sha256: str | None = None

    @property
    def execution_id(self) -> str:
        if not is_container_name(self.container_name):
            raise ValueError("Invalid execution container name")
        return str(uuid.UUID(hex=self.container_name.removeprefix("tql-exec-")))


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
    verified_evidence: dict[str, Any] | None = None

    @property
    def requires_evidence(self) -> bool:
        # A supervisor timeout (exit 124) has evidence. A host-enforced kill does not.
        return not (
            self.cancelled or self.timed_out or self.oom_killed
            or self.exit_code == RUNNER_DISABLED_EXIT_CODE
        )

    @property
    def status(self) -> str:
        if self.cancelled:
            return "CANCELLED"
        if self.timed_out or self.oom_killed or self.exit_code == 124:
            return "TIMEOUT"
        if self.exit_code == RUNNER_DISABLED_EXIT_CODE:
            return "BLOCKED"
        return "COMPLETED" if self.exit_code in (0, 1) else "FAILED"


LaunchOutcome = LaunchResult
_RESULT: TypeAdapter[LaunchResult] = TypeAdapter(LaunchResult)
RUN_PATH = "/v1/executions/run"
MAX_CODE_BYTES = 1024 * 1024


def request_signature(
    secret: str, method: str, path: str, timestamp: str, nonce: str, body: bytes,
) -> str:
    digest = hashlib.sha256(body).hexdigest()
    message = f"{method}\n{path}\n{timestamp}\n{nonce}\n{digest}"
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def _workspace_inputs(request: LaunchRequest) -> dict[str, str]:
    root = Path(request.workspace_host_path)
    inputs = {}
    for name, key, digest_key, expected in (
        ("target.py", "target_code", "source_sha256", request.source_sha256),
        ("test_generated.py", "test_code", "artifact_sha256", request.artifact_sha256),
    ):
        path = root / name
        if root.is_symlink() or path.is_symlink() or not path.is_file():
            raise ValueError("Invalid staged sandbox input")
        with path.open("rb") as stream:
            code = stream.read(MAX_CODE_BYTES + 1)
        digest = hashlib.sha256(code).hexdigest()
        if len(code) > MAX_CODE_BYTES or (expected is not None and digest != expected):
            raise ValueError("Invalid sandbox input size or digest")
        inputs[key] = code.decode()
        inputs[digest_key] = digest
    return inputs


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


class _RunnerTicket(TypedDict):
    ticket_version: int
    execution_id: str
    nonce: str
    hmac_secret: str
    workspace_dir: str
    tmp_dir: str
    source_sha256: str
    artifact_sha256: str
    max_mutants: int
    per_mutant_timeout_seconds: float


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
        ticket: _RunnerTicket | None = None
        if request.command is None:
            if not is_pinned_image(self.image):
                raise SandboxDisabledError("The runner requires a digest-pinned image")
            inputs = _workspace_inputs(request)
            ticket = {
                "ticket_version": 1,
                "execution_id": request.execution_id,
                "nonce": secrets.token_hex(32),
                "hmac_secret": secrets.token_hex(32),
                "workspace_dir": "/workspace",
                "tmp_dir": "/tmp",
                "source_sha256": inputs["source_sha256"],
                "artifact_sha256": inputs["artifact_sha256"],
                "max_mutants": 24,
                "per_mutant_timeout_seconds": 3.0,
            }
        started = self._clock()
        proc = self._popen(
            argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.PIPE if ticket else subprocess.DEVNULL,
        )
        timed_out = cancelled = oom_killed = False
        try:
            assert proc.stdout is not None and proc.stderr is not None
            limit = self.policy.log_limit_bytes
            tail = MAX_JUNIT_BYTES + _READ_BYTES + (MAX_EVIDENCE_BYTES if ticket else 0)
            out = _BoundedCapture(proc.stdout, limit, tail)
            err = _BoundedCapture(proc.stderr, limit, 0)
            if ticket:
                assert proc.stdin is not None
                try:
                    with proc.stdin:
                        proc.stdin.write(json.dumps(ticket).encode() + b"\n")
                except BrokenPipeError:
                    pass  # A disabled runner can exit 78 before consuming stdin.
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
        stdout, stderr = out.text(_DRAIN_SECONDS), err.text(_DRAIN_SECONDS)
        evidence = None
        if ticket:
            # A concurrent cancel can remove Docker before the polling loop sees the event.
            cancelled = cancelled or should_cancel()
            if not (timed_out or cancelled or oom_killed or proc.returncode == RUNNER_DISABLED_EXIT_CODE):
                evidence = extract_verified_evidence(
                    stdout,
                    expected_hmac_secret=ticket["hmac_secret"],
                    expected_nonce=ticket["nonce"],
                    expected_source_sha256=ticket["source_sha256"],
                    expected_artifact_sha256=ticket["artifact_sha256"],
                )
            stdout = strip_evidence(stdout).replace(ticket["hmac_secret"], "[REDACTED]")
            stderr = strip_evidence(stderr).replace(ticket["hmac_secret"], "[REDACTED]")
        return LaunchResult(
            exit_code=None if (timed_out or cancelled) else proc.returncode,
            stdout=stdout,
            stderr=stderr,
            verified_evidence=evidence,
            duration_ms=duration_ms,
            timed_out=timed_out,
            cancelled=cancelled,
            oom_killed=oom_killed,
            cleanup_error=cleanup_error,
        )


class RemoteHttpSandboxLauncher:
    """Keep DB cancellation polling on the worker thread while HTTP waits for Docker."""

    def __init__(
        self, policy: SandboxPolicy, *, image: str, security_review_id: str,
        launcher_url: str, launcher_secret: str, poll_seconds: float = 0.25,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.policy = policy
        self.image = image
        self.review_id = security_review_id
        self._url = launcher_url.rstrip("/")
        self._secret = launcher_secret
        self._transport = transport
        self.poll_seconds = poll_seconds

    def _post(self, path: str, payload: dict[str, Any], timeout: float) -> bytes:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        timestamp, nonce = str(int(time.time())), secrets.token_hex(32)
        headers = {
            "Content-Type": "application/json",
            "Accept-Encoding": "identity",
            "X-TQL-Timestamp": timestamp,
            "X-TQL-Nonce": nonce,
            "X-TQL-Signature": request_signature(self._secret, "POST", path, timestamp, nonce, body),
        }
        with httpx.Client(transport=self._transport, trust_env=False, timeout=timeout) as client:
            with client.stream("POST", self._url + path, headers=headers, content=body) as response:
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_bytes():
                    if len(data) + len(chunk) > 48 * 1024 * 1024:
                        raise EvidenceError("Oversized launcher response")
                    data.extend(chunk)
                # Bind the reply to this request even on a private HTTP bridge.
                response_body = bytes(data)
                expected = request_signature(
                    self._secret, "RESPONSE", path, timestamp, nonce, response_body,
                )
                if not hmac.compare_digest(response.headers.get("X-TQL-Signature", ""), expected):
                    raise EvidenceError("Unauthenticated launcher response")
                return response_body

    def terminate(self, container_name: str) -> str | None:
        if not is_container_name(container_name):
            return "container name was not recognised; nothing was removed"
        execution_id = uuid.UUID(hex=container_name.removeprefix("tql-exec-"))
        try:
            data = self._post(f"/v1/executions/{execution_id}/cancel", {}, 35)
            if json.loads(data).get("status") != "cancelled":
                return "launcher did not confirm cancellation"
        except (httpx.HTTPError, ValueError, AttributeError):
            return "remote container cleanup failed"
        return None

    def run(self, request: LaunchRequest, should_cancel: Callable[[], bool]) -> LaunchResult:
        payload = {
            "execution_id": request.execution_id,
            "review_id": self.review_id,
            "image": self.image,
            "timeout_seconds": self.policy.timeout_seconds,
            **_workspace_inputs(request),
        }
        if should_cancel():
            return LaunchResult(None, "", "", None, cancelled=True)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self._post, RUN_PATH, payload, self.policy.timeout_seconds + 90)
            cancelling = False
            try:
                while not wait([future], timeout=self.poll_seconds).done:
                    if not cancelling and should_cancel():
                        # A cancellation can race registration on the host. Retry until confirmed.
                        cancelling = self.terminate(request.container_name) is None
                result = _RESULT.validate_json(future.result(), strict=True)
            except Exception:
                if not cancelling:
                    self.terminate(request.container_name)
                raise
        if cancelling:
            return replace(result, cancelled=True, exit_code=None, verified_evidence=None)
        if result.requires_evidence:
            ev = result.verified_evidence
            if (
                not ev or ev.get("verified") is not True
                or ev.get("source_sha256") != payload["source_sha256"]
                or ev.get("artifact_sha256") != payload["artifact_sha256"]
            ):
                raise EvidenceError("Missing or mismatched launcher evidence")
        return result


def _valid_origin(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        return bool(
            parsed.scheme in ("http", "https") and parsed.hostname and parsed.port != 0
            and parsed.username is None and parsed.password is None and parsed.path in ("", "/")
            and not parsed.query and not parsed.fragment and "\\" not in url
            and not any(c.isspace() or ord(c) < 32 for c in url)
            and httpx.URL(url).is_absolute_url
        )
    except (ValueError, httpx.InvalidURL):
        return False


def get_launcher(
    *, enabled: bool, security_review_id: str | None, image: str,
    launcher_url: str | None = None, launcher_secret: str | None = None,
    policy: SandboxPolicy | None = None,
) -> SandboxLauncher:
    active_policy = policy or SandboxPolicy()
    if (
        enabled is True and security_review_id and security_review_id.strip()
        and is_pinned_image(image) and launcher_url and _valid_origin(launcher_url)
        and launcher_secret and len(launcher_secret.strip()) >= 32
    ):
        return RemoteHttpSandboxLauncher(
            active_policy, image=image, security_review_id=security_review_id,
            launcher_url=launcher_url, launcher_secret=launcher_secret,
        )
    return DisabledLauncher(active_policy)
