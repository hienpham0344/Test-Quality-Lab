"""Shared pytest fixtures for opaque-box API & Compose E2E tests."""

from __future__ import annotations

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
