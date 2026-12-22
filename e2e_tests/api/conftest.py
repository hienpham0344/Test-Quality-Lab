"""Shared pytest fixtures for API & Compose E2E tests."""

from __future__ import annotations

import json
import os
import subprocess
import uuid
from pathlib import Path
from typing import Iterator

import pytest
from helpers.client import E2EClient

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


@pytest.fixture(scope="session")
def api_url() -> str:
    return os.environ.get("E2E_API_URL", "http://127.0.0.1:8000").rstrip("/")


@pytest.fixture(scope="session")
def mailpit_url() -> str:
    return os.environ.get("E2E_MAILPIT_URL", "http://127.0.0.1:8025").rstrip("/")


@pytest.fixture(scope="session")
def compose_cmd() -> list[str]:
    project = os.environ.get("E2E_COMPOSE_PROJECT", "")
    files_raw = os.environ.get("E2E_COMPOSE_FILES", "compose.yaml:e2e_tests/compose.e2e.yaml")
    if not project:
        pytest.skip("E2E_COMPOSE_PROJECT is not set (Compose CLI verification requires run_e2e.py)")
    cmd = ["docker", "compose"]
    for cf in files_raw.split(":"):
        if cf.strip():
            cmd.extend(["-f", cf.strip()])
    cmd.extend(["-p", project])
    return cmd


@pytest.fixture(scope="session")
def run_compose(compose_cmd: list[str]):
    def _run(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*compose_cmd, *args],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=check,
        )

    return _run


@pytest.fixture(scope="session")
def primary_auth(api_url: str, mailpit_url: str) -> dict[str, str]:
    """Single verified user per E2E run to stay well under the 5/60s IP register rate limit."""
    return E2EClient.get_or_create_shared_user(api_url, mailpit_url)


@pytest.fixture()
def client(api_url: str, mailpit_url: str, primary_auth: dict[str, str]) -> Iterator[E2EClient]:
    e2e = E2EClient(
        api_url=api_url,
        mailpit_url=mailpit_url,
        access_token=primary_auth["access_token"],
        refresh_token=primary_auth["refresh_token"],
    )
    try:
        yield e2e
    finally:
        e2e.close()


@pytest.fixture()
def project(client: E2EClient) -> dict:
    return client.create_project(
        name=f"E2E Project {uuid.uuid4().hex[:8]}",
        description="Isolated opaque-box E2E test project",
    )


@pytest.fixture()
def runner_fault(client: E2EClient, project: dict, run_compose):
    """Simulate terminal runner faults in the disposable Compose DB, never a measurement."""
    project_id = project["id"]

    def seed(run_id: str, status: str) -> str:
        code, reason = {
            "FAILED": ("RUNNER_ERROR", "Runner exited without structured results"),
            "TIMEOUT": ("RUNNER_TIMEOUT", "Suite exceeded 60 seconds"),
        }[status]
        blocked = client.trigger_execution_and_wait(project_id, generation_run_id=run_id)
        assert blocked["status"] == "BLOCKED"
        assert blocked["error"]["code"] == "SANDBOX_DISABLED"
        error = {**blocked["error"], "stage": "runner", "code": code, "message": reason}
        # Scope the fault to this test's own, unexecuted row. The public API accepts
        # only execution_id and must compute the metric and reason itself.
        run_compose(
            "exec",
            "-T",
            "backend",
            "python",
            "-c",
            """
import json
import sys
from uuid import UUID

from sqlalchemy import text
from app.infrastructure.database.session import SessionLocal
from app.modules.execution.models import Execution

project, run, execution, status, error = sys.argv[1:]
table = Execution.__table__
with SessionLocal.begin() as db:
    if db.scalar(text("SELECT current_database()")) != "test_quality_lab_e2e":
        raise RuntimeError("Runner fault requires the disposable E2E database")
    result = db.execute(
        table.update().where(
            table.c.project_id == UUID(project),
            table.c.generation_run_id == UUID(run),
            table.c.id == UUID(execution),
            table.c.status == "BLOCKED",
            table.c.measurement_evidence.is_(None),
        ).values(status=status, error_info=json.loads(error))
    )
    if result.rowcount != 1:
        raise RuntimeError("Expected one blocked E2E execution")
""",
            project_id,
            run_id,
            blocked["id"],
            status,
            json.dumps(error),
        )
        execution = client.get_execution(project_id, blocked["id"])
        assert execution["status"] == status
        assert execution["error"]["code"] == code
        assert execution["error"]["message"] == reason
        return execution["id"]

    return seed
