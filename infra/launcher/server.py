"""Run one host process with the backend dependencies: python -m infra.launcher.server.

Bind to a private bridge address for Compose. Keep one process per host so replay
protection and cancellation share the same registry. Never run in the API or worker.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import stat
import sys
import tempfile
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.infrastructure.sandbox.launcher import (  # noqa: E402
    MAX_CODE_BYTES,
    RUN_PATH,
    DockerSandboxLauncher,
    LaunchRequest,
    LaunchResult,
    request_signature,
)
from app.infrastructure.sandbox.policy import SandboxPolicy, is_pinned_image  # noqa: E402

UUID_PATTERN = r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}"
SHA_PATTERN = r"^[0-9a-f]{64}$"
MAX_BODY = 12 * MAX_CODE_BYTES + 4096  # Two UTF-8 inputs with JSON control-character escaping.
MAX_ACTIVE = 8


def _allowlist(key: str) -> frozenset[str]:
    entries = frozenset(value.strip() for value in os.getenv(key, "").split(","))
    if "" in entries:
        raise ValueError(f"{key} must contain a non-empty allowlist")
    return entries


@dataclass(frozen=True)
class Config:
    secret: str = field(repr=False)
    images: frozenset[str]
    reviews: frozenset[str]
    profile: Path
    work_root: Path

    @classmethod
    def from_env(cls) -> Config:
        secret = os.getenv("SANDBOX_LAUNCHER_SECRET", "")
        if len(secret.strip()) < 32:
            raise ValueError("SANDBOX_LAUNCHER_SECRET must contain at least 32 characters")
        images = _allowlist("LAUNCHER_ALLOWED_IMAGES")
        if not all(is_pinned_image(image) for image in images):
            raise ValueError("All launcher images must be pinned by sha256 digest")
        reviews = _allowlist("LAUNCHER_ALLOWED_REVIEWS")
        profile = Path(os.getenv("LAUNCHER_SECCOMP_PROFILE", ROOT / "infra/security/seccomp.json"))
        if not profile.is_file():
            raise ValueError("Missing launcher seccomp profile")
        root = Path(os.getenv("LAUNCHER_WORK_ROOT", "/tmp/tql-launcher-work"))
        if not root.is_absolute() or root.resolve() != root or "," in str(root):
            raise ValueError("Unsafe launcher work root")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = root.lstat()
        if (
            not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700
            or info.st_uid != os.geteuid()
        ):
            raise ValueError("Launcher work root must be private and owned by the launcher")
        return cls(secret, images, reviews, profile.resolve(), root)


class RunInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)
    execution_id: str = Field(pattern=f"^{UUID_PATTERN}$")
    review_id: str = Field(min_length=1, max_length=256)
    image: str = Field(max_length=512)
    target_code: str = Field(max_length=MAX_CODE_BYTES)
    test_code: str = Field(max_length=MAX_CODE_BYTES)
    source_sha256: str = Field(pattern=SHA_PATTERN)
    artifact_sha256: str = Field(pattern=SHA_PATTERN)
    timeout_seconds: int = Field(gt=0, le=60)

    def validate_inputs(self, config: Config) -> None:
        if self.review_id not in config.reviews or self.image not in config.images:
            raise HTTPException(403, "Unapproved review or image")
        for code, digest in (
            (self.target_code, self.source_sha256), (self.test_code, self.artifact_sha256),
        ):
            data = code.encode()
            if len(data) > MAX_CODE_BYTES:
                raise HTTPException(413, "Sandbox input too large")
            if hashlib.sha256(data).hexdigest() != digest:
                raise HTTPException(422, "Sandbox input digest mismatch")


class Authenticator:
    def __init__(self, secret: str) -> None:
        self._secret = secret
        self._nonces: OrderedDict[str, float] = OrderedDict()
        self._lock = threading.Lock()

    async def read(self, request: Request, limit: int) -> bytes:
        timestamp = request.headers.get("X-TQL-Timestamp", "")
        nonce = request.headers.get("X-TQL-Nonce", "")
        signature = request.headers.get("X-TQL-Signature", "")
        if (
            not re.fullmatch(r"[0-9]{1,12}", timestamp)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{16,128}", nonce)
            or not re.fullmatch(SHA_PATTERN, signature)
            or request.url.query
        ):
            raise HTTPException(401, "Invalid launcher authentication")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > limit:
                raise HTTPException(413, "Request too large")
            body.extend(chunk)
        expected = request_signature(
            self._secret, request.method, request.url.path, timestamp, nonce, body,
        )
        if abs(int(time.time()) - int(timestamp)) > 60 or not hmac.compare_digest(signature, expected):
            raise HTTPException(401, "Invalid launcher authentication")
        with self._lock:
            now = time.monotonic()
            while self._nonces and next(iter(self._nonces.values())) <= now:
                self._nonces.popitem(last=False)
            if nonce in self._nonces:
                raise HTTPException(409, "Request replayed")
            if len(self._nonces) >= 16384:
                raise HTTPException(429, "Too many launcher requests")
            # A timestamp up to 60s in the future remains acceptable for another 60s.
            self._nonces[nonce] = now + 121
        return bytes(body)

    def reply(self, request: Request, data: dict) -> JSONResponse:
        response = JSONResponse(data)
        response.headers["X-TQL-Signature"] = request_signature(
            self._secret, "RESPONSE", request.url.path, request.headers["X-TQL-Timestamp"],
            request.headers["X-TQL-Nonce"], response.body,
        )
        return response


@dataclass
class ActiveRun:
    launcher: DockerSandboxLauncher
    name: str
    cancelled: threading.Event = field(default_factory=threading.Event)

    def run(self, root: Path, job: RunInput) -> LaunchResult:
        with tempfile.TemporaryDirectory(dir=root, prefix=f"{job.execution_id}-") as directory:
            workspace = Path(directory)
            for filename, code in (("target.py", job.target_code), ("test_generated.py", job.test_code)):
                with (workspace / filename).open("xb") as stream:
                    stream.write(code.encode())
                    os.fchmod(stream.fileno(), 0o644)
            workspace.chmod(0o755)
            if self.cancelled.is_set():
                return LaunchResult(None, "", "", None, cancelled=True)
            # DockerSandboxLauncher creates and authenticates the one-use stdin ticket.
            result = self.launcher.run(
                LaunchRequest(self.name, directory, source_sha256=job.source_sha256,
                              artifact_sha256=job.artifact_sha256),
                self.cancelled.is_set,
            )
            if self.cancelled.is_set():
                return LaunchResult(None, "", "", None, cancelled=True, cleanup_error=result.cleanup_error)
            if result.requires_evidence and not result.verified_evidence:
                raise ValueError("No authenticated runner evidence")
            return result


def create_app() -> FastAPI:
    config = Config.from_env()
    auth = Authenticator(config.secret)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    # Only the ASGI event loop mutates the registry. Docker operations run off-loop.
    active: dict[uuid.UUID, ActiveRun] = {}

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.post(RUN_PATH)
    async def run(request: Request):
        body = await auth.read(request, MAX_BODY)
        try:
            job = RunInput.model_validate_json(body)
        except ValidationError:
            raise HTTPException(422, "Invalid launch request") from None
        job.validate_inputs(config)
        execution_id = uuid.UUID(job.execution_id)
        if execution_id in active:
            raise HTTPException(409, "Execution already active")
        if len(active) >= MAX_ACTIVE:
            raise HTTPException(429, "Launcher busy")
        policy = SandboxPolicy(timeout_seconds=job.timeout_seconds, seccomp_profile=str(config.profile))
        current = ActiveRun(
            DockerSandboxLauncher(policy, image=job.image), f"tql-exec-{execution_id.hex}",
        )
        active[execution_id] = current
        try:
            result = await run_in_threadpool(current.run, config.work_root, job)
            data = asdict(result)
            data["status"] = result.status
            return auth.reply(request, data)
        except Exception:
            # Never forward Docker errors, workspace names, code or rejected evidence.
            raise HTTPException(502, "Sandbox launch or evidence verification failed") from None
        finally:
            active.pop(execution_id, None)

    @app.post("/v1/executions/{execution_id}/cancel")
    async def cancel(execution_id: str, request: Request):
        await auth.read(request, 1024)
        if not re.fullmatch(UUID_PATTERN, execution_id):
            raise HTTPException(422, "Invalid execution ID")
        current = active.get(uuid.UUID(execution_id))
        if current is None:
            return auth.reply(request, {"status": "not_found"})
        current.cancelled.set()
        error = await run_in_threadpool(current.launcher.terminate, current.name)
        if error:
            raise HTTPException(502, "Container cleanup failed")
        return auth.reply(request, {"status": "cancelled"})

    return app


if __name__ == "__main__":
    uvicorn.run(
        create_app(), host=os.getenv("LAUNCHER_BIND_HOST", "127.0.0.1"),
        port=int(os.getenv("LAUNCHER_PORT", "8788")), access_log=False, limit_concurrency=64,
    )
