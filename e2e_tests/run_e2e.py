#!/usr/bin/env python3
"""Unified opaque-box E2E test runner with isolated Docker Compose lifecycle."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
E2E_DIR = Path(__file__).resolve().parent
COMPOSE_FILES = ("compose.yaml", "e2e_tests/compose.e2e.yaml")
DEFAULT_BROWSERS_PATH = "/home/hien/.cache/ms-playwright"
VALID_FEATURES = {"fe01", "fe02", "fe03", "fe05", "fe06", "be01", "be02", "infra"}


def allocate_free_ports(count: int = 6) -> list[int]:
    """Bind `count` ephemeral localhost sockets simultaneously so all ports are distinct."""
    sockets: list[socket.socket] = []
    ports: list[int] = []
    try:
        for _ in range(count):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 0))
            ports.append(int(sock.getsockname()[1]))
            sockets.append(sock)
    finally:
        for sock in sockets:
            try:
                sock.close()
            except OSError:
                pass
    return ports


def normalize_feature(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]", "", raw.strip().lower())
    if cleaned not in VALID_FEATURES:
        raise SystemExit(
            f"Unsupported --feature '{raw}'. Expected one of: {', '.join(sorted(VALID_FEATURES))}"
        )
    return cleaned


def compose_base_cmd(project_name: str) -> list[str]:
    cmd = ["docker", "compose"]
    for cf in COMPOSE_FILES:
        cmd.extend(["-f", cf])
    cmd.extend(["-p", project_name])
    return cmd


def parse_compose_ps(output: str) -> list[dict[str, Any]]:
    text = output.strip()
    if not text:
        return []
    if text.startswith("["):
        data = json.loads(text)
        return [item for item in data if isinstance(item, dict)]
    items: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parsed = json.loads(line)
        if isinstance(parsed, dict):
            items.append(parsed)
    return items


def http_get_text(url: str, timeout: float = 3.0) -> tuple[int, str]:
    req = urllib.request.Request(url, method="GET")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as resp:
        return int(resp.status), resp.read().decode("utf-8", errors="replace")


def wait_for_stack_ready(
    project_name: str,
    env: dict[str, str],
    timeout_seconds: float = 180.0,
) -> None:
    api_url = env["E2E_API_URL"]
    fe_url = env["E2E_FE_URL"]
    mailpit_url = env["E2E_MAILPIT_URL"]
    required_services = {
        "backend",
        "frontend",
        "worker",
        "beat",
        "mock_llm",
        "postgres",
        "redis",
        "mailpit",
    }
    deadline = time.monotonic() + timeout_seconds
    last_error = "stack did not become ready"

    while time.monotonic() < deadline:
        ps_proc = subprocess.run(
            [*compose_base_cmd(project_name), "ps", "--format", "json"],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        running_services: set[str] = set()
        if ps_proc.returncode == 0:
            try:
                rows = parse_compose_ps(ps_proc.stdout)
                for row in rows:
                    service = str(row.get("Service") or "")
                    state = str(row.get("State") or "").lower()
                    if state in {"exited", "dead"}:
                        raise RuntimeError(
                            f"Compose service '{service}' exited unexpectedly (state={state})."
                        )
                    if state == "running":
                        running_services.add(service)
            except json.JSONDecodeError:
                pass

        missing = required_services - running_services
        if missing:
            last_error = f"waiting for services to be running: {sorted(missing)}"
            time.sleep(1.0)
            continue

        try:
            api_code, _ = http_get_text(f"{api_url}/ready")
            if api_code != 200:
                last_error = f"/ready returned {api_code}"
                time.sleep(1.0)
                continue
        except Exception as exc:
            last_error = f"/ready check failed: {exc}"
            time.sleep(1.0)
            continue

        try:
            mp_code, _ = http_get_text(f"{mailpit_url}/api/v1/messages")
            if mp_code != 200:
                last_error = f"Mailpit returned {mp_code}"
                time.sleep(1.0)
                continue
        except Exception as exc:
            last_error = f"Mailpit check failed: {exc}"
            time.sleep(1.0)
            continue

        try:
            fe_code, fe_body = http_get_text(f"{fe_url}/")
            if fe_code != 200 or '<div id="root">' not in fe_body:
                last_error = f"Frontend / returned {fe_code} without root mount"
                time.sleep(1.0)
                continue
        except Exception as exc:
            last_error = f"Frontend check failed: {exc}"
            time.sleep(1.0)
            continue

        return

    raise TimeoutError(f"Timed out after {timeout_seconds}s waiting for E2E stack: {last_error}")


def capture_compose_logs(project_name: str, env: dict[str, str], artifacts_dir: Path) -> Path:
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    log_path = artifacts_dir / "compose.log"
    ps_out = subprocess.run(
        [*compose_base_cmd(project_name), "ps", "-a"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    logs_out = subprocess.run(
        [*compose_base_cmd(project_name), "logs", "--no-color", "--tail=300"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    with log_path.open("w", encoding="utf-8") as fh:
        fh.write("=== docker compose ps -a ===\n")
        fh.write(ps_out.stdout)
        fh.write(ps_out.stderr)
        fh.write("\n=== docker compose logs --tail=300 ===\n")
        fh.write(logs_out.stdout)
        fh.write(logs_out.stderr)
    return log_path


def build_pytest_command(args: argparse.Namespace) -> list[str]:
    cmd = [sys.executable, "-m", "pytest", "-c", str(E2E_DIR / "pytest.ini")]
    markers: list[str] = []
    if args.suite == "infra":
        markers.append("infra")
    if args.tier:
        markers.append(f"tier{args.tier}")
    if args.feature:
        markers.append(normalize_feature(args.feature))
    if markers:
        cmd.extend(["-m", " and ".join(markers)])
    if args.collect_only:
        cmd.append("--collect-only")
    if args.pytest_args:
        cmd.extend(shlex.split(args.pytest_args))
    return cmd


def build_playwright_command(args: argparse.Namespace) -> list[str]:
    cmd = ["npx", "playwright", "test"]
    grep_parts: list[str] = []
    if args.suite == "infra":
        grep_parts.append("(?=.*@infra)")
    if args.tier:
        grep_parts.append(f"(?=.*@tier{args.tier})")
    if args.feature:
        grep_parts.append(f"(?=.*@{normalize_feature(args.feature)})")
    if grep_parts:
        cmd.extend(["--grep", "".join(grep_parts)])
    if args.tier or args.feature:
        cmd.append("--pass-with-no-tests")
    if args.collect_only:
        cmd.append("--list")
    if args.playwright_args:
        cmd.extend(shlex.split(args.playwright_args))
    return cmd


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Test Quality Lab opaque-box E2E tests.")
    parser.add_argument(
        "--suite",
        choices=("all", "infra", "api", "browser"),
        default="all",
        help="Suite selection (default: all)",
    )
    parser.add_argument(
        "--tier",
        choices=("1", "2", "3", "4"),
        default=None,
        help="Filter tests by tier (1-4)",
    )
    parser.add_argument(
        "--feature",
        default=None,
        help="Filter tests by requirement/feature ID (e.g., FE-05, BE-01)",
    )
    parser.add_argument(
        "--collect-only",
        action="store_true",
        help="List matching pytest/Playwright tests without starting Compose",
    )
    parser.add_argument(
        "--no-compose",
        action="store_true",
        help="Use existing running stack via E2E_API_URL, E2E_FE_URL, E2E_MAILPIT_URL",
    )
    parser.add_argument(
        "--no-build",
        action="store_true",
        help="Skip --build when starting Docker Compose",
    )
    parser.add_argument(
        "--pytest-args",
        default="",
        help="Extra arguments passed to pytest",
    )
    parser.add_argument(
        "--playwright-args",
        default="",
        help="Extra arguments passed to playwright test",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.feature:
        normalize_feature(args.feature)

    run_api = args.suite in ("all", "infra", "api")
    run_browser = args.suite in ("all", "infra", "browser")

    env = os.environ.copy()
    existing_no_proxy = env.get("NO_PROXY") or env.get("no_proxy") or ""
    bypass_hosts = [h.strip() for h in existing_no_proxy.split(",") if h.strip()]
    for host in ("127.0.0.1", "localhost", "::1"):
        if host not in bypass_hosts:
            bypass_hosts.append(host)
    env["NO_PROXY"] = ",".join(bypass_hosts)
    env["no_proxy"] = ",".join(bypass_hosts)
    env.setdefault("PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD", "1")
    if Path(DEFAULT_BROWSERS_PATH).exists():
        env.setdefault("PLAYWRIGHT_BROWSERS_PATH", DEFAULT_BROWSERS_PATH)

    has_filters = bool(args.tier or args.feature)
    if args.collect_only:
        env.setdefault("E2E_API_URL", "http://127.0.0.1:8000")
        env.setdefault("E2E_FE_URL", "http://127.0.0.1:5173")
        env.setdefault("E2E_MAILPIT_URL", "http://127.0.0.1:8025")
        exit_code = 0
        if run_api:
            proc = subprocess.run(build_pytest_command(args), cwd=E2E_DIR, env=env)
            if proc.returncode != 0 and not (has_filters and proc.returncode == 5):
                exit_code = proc.returncode
        if run_browser:
            proc = subprocess.run(build_playwright_command(args), cwd=E2E_DIR, env=env)
            if proc.returncode != 0:
                exit_code = proc.returncode
        return exit_code

    def _handle_sigterm(_signum: int, _frame: Any) -> None:
        raise SystemExit(143)

    signal.signal(signal.SIGTERM, _handle_sigterm)

    manage_compose = not args.no_compose
    project_name = env.get("E2E_COMPOSE_PROJECT") or f"tql-e2e-{uuid.uuid4().hex[:8]}"
    artifacts_dir = E2E_DIR / ".artifacts" / project_name
    env["E2E_ARTIFACTS_DIR"] = str(artifacts_dir)
    env["E2E_SHARED_USER_FILE"] = str(artifacts_dir / "shared_user.json")

    if manage_compose:
        api_port, fe_port, pg_port, redis_port, mp_http_port, mp_smtp_port = allocate_free_ports(6)
        env.update(
            {
                "E2E_API_PORT": str(api_port),
                "E2E_FE_PORT": str(fe_port),
                "E2E_PG_PORT": str(pg_port),
                "E2E_REDIS_PORT": str(redis_port),
                "E2E_MAILPIT_HTTP_PORT": str(mp_http_port),
                "E2E_MAILPIT_SMTP_PORT": str(mp_smtp_port),
                "E2E_API_URL": f"http://127.0.0.1:{api_port}",
                "E2E_FE_URL": f"http://127.0.0.1:{fe_port}",
                "E2E_MAILPIT_URL": f"http://127.0.0.1:{mp_http_port}",
                "E2E_COMPOSE_PROJECT": project_name,
                "E2E_COMPOSE_FILES": ":".join(COMPOSE_FILES),
            }
        )
    else:
        missing_vars = [
            key for key in ("E2E_API_URL", "E2E_FE_URL", "E2E_MAILPIT_URL") if not env.get(key)
        ]
        if missing_vars:
            raise SystemExit(
                f"--no-compose requires environment variables: {', '.join(missing_vars)}"
            )

    exit_code = 0
    try:
        if manage_compose:
            up_cmd = [*compose_base_cmd(project_name), "up", "-d"]
            if not args.no_build:
                up_cmd.append("--build")
            print(f"[run_e2e] Starting isolated Compose stack {project_name}...", flush=True)
            print(
                f"[run_e2e] API={env['E2E_API_URL']} FE={env['E2E_FE_URL']} Mailpit={env['E2E_MAILPIT_URL']}",
                flush=True,
            )
            up_proc = subprocess.run(up_cmd, cwd=REPO_ROOT, env=env)
            if up_proc.returncode != 0:
                capture_compose_logs(project_name, env, artifacts_dir)
                return up_proc.returncode

            wait_for_stack_ready(project_name, env)
            print("[run_e2e] Stack is ready.", flush=True)

        if run_api:
            print("[run_e2e] Running pytest API suite...", flush=True)
            api_proc = subprocess.run(build_pytest_command(args), cwd=E2E_DIR, env=env)
            if api_proc.returncode == 5 and has_filters:
                print(
                    "[run_e2e] No pytest API tests matched the active filter; continuing.",
                    flush=True,
                )
            elif api_proc.returncode != 0:
                exit_code = api_proc.returncode

        if run_browser and exit_code == 0:
            print("[run_e2e] Running Playwright browser suite...", flush=True)
            browser_proc = subprocess.run(build_playwright_command(args), cwd=E2E_DIR, env=env)
            if browser_proc.returncode != 0:
                exit_code = browser_proc.returncode

        if exit_code != 0 and manage_compose:
            log_path = capture_compose_logs(project_name, env, artifacts_dir)
            print(f"[run_e2e] Captured failure Compose logs at {log_path}", file=sys.stderr)
        return exit_code
    except Exception as exc:
        print(f"[run_e2e] Error: {exc}", file=sys.stderr)
        if manage_compose:
            log_path = capture_compose_logs(project_name, env, artifacts_dir)
            print(f"[run_e2e] Captured failure Compose logs at {log_path}", file=sys.stderr)
        return 1
    finally:
        if manage_compose:
            print(f"[run_e2e] Tearing down Compose stack {project_name}...", flush=True)
            subprocess.run(
                [*compose_base_cmd(project_name), "down", "-v", "--remove-orphans"],
                cwd=REPO_ROOT,
                env=env,
            )


if __name__ == "__main__":
    raise SystemExit(main())
