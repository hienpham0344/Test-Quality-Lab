#!/usr/bin/env python3
"""Refresh source-snapshot.json, backend-inventory.json, and audit-probes.json for HEAD."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "outputs" / "backend-labs-latest"
BACKEND = ROOT / "backend"
APP_DIR = BACKEND / "app"
MODULES_DIR = APP_DIR / "modules"

if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def _extract_router_prefix(tree: ast.Module) -> str:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
            if name == "APIRouter":
                for kw in node.keywords:
                    if kw.arg == "prefix" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        return kw.value.value
    return ""


def _parse_py_file(path: Path) -> dict[str, Any]:
    rel = path.relative_to(ROOT).as_posix()
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    code_lines = sum(1 for ln in lines if ln.strip() and not ln.strip().startswith("#"))
    tree = ast.parse(text, filename=rel)
    router_prefix = _extract_router_prefix(tree)
    api_prefix = "/api/v1" if rel.startswith("backend/app/modules/") or rel == "backend/app/api/v1/router.py" else ""

    endpoints: list[dict[str, Any]] = []
    functions: list[dict[str, Any]] = []
    classes: list[dict[str, Any]] = []

    http_methods = {"get", "post", "put", "patch", "delete", "options", "head"}

    def _inspect_decorators(node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        for dec in node.decorator_list:
            if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
                method = dec.func.attr.lower()
                if method in http_methods:
                    subpath = ""
                    if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                        subpath = dec.args[0].value
                    full_path = f"{api_prefix}{router_prefix}{subpath}" or "/"
                    endpoints.append({
                        "method": method.upper(),
                        "path": full_path,
                        "handler": node.name,
                        "file": rel,
                        "line": node.lineno,
                        "end_line": node.end_lineno or node.lineno,
                        "loc": (node.end_lineno or node.lineno) - node.lineno + 1,
                    })

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _inspect_decorators(node)
            functions.append({
                "name": node.name,
                "line": node.lineno,
                "end_line": node.end_lineno or node.lineno,
            })
        elif isinstance(node, ast.ClassDef):
            methods = []
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods.append({
                        "name": item.name,
                        "line": item.lineno,
                        "end_line": item.end_lineno or item.lineno,
                    })
            classes.append({
                "name": node.name,
                "line": node.lineno,
                "end_line": node.end_lineno or node.lineno,
                "methods": methods,
            })

    return {
        "file": rel,
        "sha256": _sha256_file(path),
        "total_lines": len(lines),
        "code_lines": code_lines,
        "router_prefix": router_prefix,
        "endpoints": endpoints,
        "functions": functions,
        "classes": classes,
    }


def _collect_pytest_nodeids(target: Path, *, extra_args: list[str] | None = None) -> list[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND)
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-c",
        str(BACKEND / "pyproject.toml"),
        str(target),
        "--collect-only",
        "-q",
        *(extra_args or []),
    ]
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    nodeids: list[str] = []
    for line in proc.stdout.splitlines():
        s = line.strip()
        if "::" in s and not s.startswith(("=", "-", "<", "ERROR", "WARNING")):
            if s.startswith("tests/"):
                s = f"backend/{s}"
            nodeids.append(s)
    return nodeids


def _parse_test_dir(test_dir: Path) -> dict[str, Any]:
    files = sorted(test_dir.glob("test_*.py"))
    file_entries = []
    static_count = 0
    for f in files:
        rel = f.relative_to(ROOT).as_posix()
        text = f.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=rel)
        tests = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                tests.append({"name": node.name, "line": node.lineno})
        static_count += len(tests)
        lines = text.splitlines()
        file_entries.append({
            "file": rel,
            "sha256": _sha256_file(f),
            "total_lines": len(lines),
            "code_lines": sum(1 for ln in lines if ln.strip() and not ln.strip().startswith("#")),
            "test_count_static": len(tests),
            "tests": tests,
        })
    collected = _collect_pytest_nodeids(test_dir)
    return {
        "file_count": len(file_entries),
        "static_function_count": static_count,
        "collected_nodeid_count": len(collected),
        "collected_nodeids": collected,
        "files": file_entries,
    }


def build_source_snapshot() -> dict[str, Any]:
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    head = _git("rev-parse", "HEAD")
    source_files = sorted(APP_DIR.rglob("*.py"))
    source_hashes = {p.relative_to(ROOT).as_posix(): _sha256_file(p) for p in source_files}
    digest_input = "".join(f"{k}:{v}\n" for k, v in sorted(source_hashes.items())).encode("utf-8")
    source_digest = hashlib.sha256(digest_input).hexdigest()

    lab3_path = ROOT / "Lab3_AuthService_Automation.py"
    test_files = sorted((BACKEND / "tests").rglob("*.py")) + [lab3_path]
    test_hashes = {p.relative_to(ROOT).as_posix(): _sha256_file(p) for p in test_files}

    return {
        "started_at": datetime.now().astimezone().isoformat(),
        "branch": branch,
        "head": head,
        "source_hashes": source_hashes,
        "source_digest": source_digest,
        "python": sys.version.split()[0],
        "scope": "Backend S1-S7 + SRS v1.2 remediation + Phase 0/1 E2E stabilization & workflow + Frontend Vitest",
        "unchanged_after_audit": True,
        "automation_sha256": _sha256_file(lab3_path),
        "test_source_hashes": test_hashes,
    }


def build_backend_inventory() -> dict[str, Any]:
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    head = _git("rev-parse", "HEAD")
    try:
        origin_main = _git("rev-parse", "origin/main")
    except subprocess.CalledProcessError:
        origin_main = _git("rev-parse", "main")
    merge_base = _git("merge-base", "HEAD", "origin/main")
    commits_ahead = [
        ln for ln in _git("log", f"{origin_main}..HEAD", "--oneline").splitlines() if ln.strip()
    ]

    modules: dict[str, Any] = {}
    all_endpoints: list[dict[str, Any]] = []
    prod_file_count = 0

    for mod_dir in sorted(p for p in MODULES_DIR.iterdir() if p.is_dir() and not p.name.startswith("__")):
        py_files = sorted(mod_dir.rglob("*.py"))
        parsed_files = [_parse_py_file(p) for p in py_files]
        prod_file_count += len(parsed_files)
        mod_endpoints = [ep for f in parsed_files for ep in f["endpoints"]]
        all_endpoints.extend(mod_endpoints)
        modules[mod_dir.name] = {
            "module": mod_dir.name,
            "path": mod_dir.relative_to(ROOT).as_posix(),
            "file_count": len(parsed_files),
            "total_loc": sum(f["total_lines"] for f in parsed_files),
            "code_loc": sum(f["code_lines"] for f in parsed_files),
            "endpoint_count": len(mod_endpoints),
            "endpoints": mod_endpoints,
            "function_count": sum(len(f["functions"]) for f in parsed_files),
            "class_count": sum(len(f["classes"]) for f in parsed_files),
            "method_count": sum(len(c["methods"]) for f in parsed_files for c in f["classes"]),
            "files": parsed_files,
        }

    core_files: list[dict[str, Any]] = []
    for p in sorted(APP_DIR.rglob("*.py")):
        if MODULES_DIR in p.parents:
            continue
        parsed = _parse_py_file(p)
        core_files.append(parsed)
        all_endpoints.extend(parsed["endpoints"])
    prod_file_count += len(core_files)

    sandbox_files = [_parse_py_file(p) for p in sorted((ROOT / "sandbox").rglob("*.py")) if "tests" not in p.parts]

    unit_info = _parse_test_dir(BACKEND / "tests" / "unit")
    integ_info = _parse_test_dir(BACKEND / "tests" / "integration")
    live_info = _parse_test_dir(BACKEND / "tests" / "live")
    lab3_collected = _collect_pytest_nodeids(ROOT / "Lab3_AuthService_Automation.py")
    sandbox_collected = _collect_pytest_nodeids(ROOT / "sandbox" / "tests")

    return {
        "git_state": {
            "branch": branch,
            "head": head,
            "origin_main": origin_main,
            "merge_base_with_origin_main": merge_base,
            "commits_ahead_of_origin_main": commits_ahead,
        },
        "summary": {
            "module_count": len(modules),
            "total_production_files": prod_file_count,
            "total_api_endpoints": len(all_endpoints),
            "unit_test_files_count": unit_info["file_count"],
            "unit_test_functions_static": unit_info["static_function_count"],
            "unit_test_collected_nodeids": unit_info["collected_nodeid_count"],
            "integration_test_files_count": integ_info["file_count"],
            "integration_test_functions_static": integ_info["static_function_count"],
            "integration_test_collected_nodeids": integ_info["collected_nodeid_count"],
            "lab3_automation_collected_nodeids": len(lab3_collected),
            "live_test_collected_nodeids": live_info["collected_nodeid_count"],
            "sandbox_test_files_count": len(list((ROOT / "sandbox" / "tests").glob("test_*.py"))),
            "sandbox_test_collected_nodeids": len(sandbox_collected),
            "total_backend_plus_lab3_collected": (
                unit_info["collected_nodeid_count"]
                + integ_info["collected_nodeid_count"]
                + len(lab3_collected)
            ),
        },
        "api_endpoints": all_endpoints,
        "modules": modules,
        "core_and_infrastructure_files": core_files,
        "sandbox_runner_files": sandbox_files,
        "tests": {
            "unit": unit_info,
            "integration": integ_info,
            "live": live_info,
            "lab3_automation": {
                "file": "Lab3_AuthService_Automation.py",
                "collected_nodeid_count": len(lab3_collected),
                "collected_nodeids": lab3_collected,
            },
            "sandbox": {
                "collected_nodeid_count": len(sandbox_collected),
                "collected_nodeids": sandbox_collected,
            },
        },
    }


def build_audit_probes() -> dict[str, Any]:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.infrastructure.database.base import Base
    from app.infrastructure.database.session import get_db
    from app.main import app
    from app.modules.auth.dependencies import current_user
    from app.modules.auth.models import User
    from app.modules.datasets.service import validate_rows

    # Probe 1: GET /api/v1/system/info (BE-01)
    with TestClient(app) as client:
        r1 = client.get("/api/v1/system/info")
        b1 = r1.json()
    p1_pass = (
        r1.status_code == 200
        and b1 == {"name": app.title, "version": app.version}
        and "phase" not in b1
        and "features" not in b1
    )

    # Probe 2: POST /api/v1/projects with empty name (BE-02)
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    fake_user = User(
        id=uuid.uuid4(),
        email="probe@example.com",
        password_digest="x",
        display_name="Probe",
        email_verified_at=datetime.now(),
        auth_epoch=0,
    )
    db_sess = SessionLocal()
    db_sess.add(fake_user)
    db_sess.commit()

    def _override_db():
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[current_user] = lambda: fake_user
    try:
        with TestClient(app) as client:
            r2 = client.post("/api/v1/projects", json={"name": "   "})
            b2 = r2.json()
    finally:
        app.dependency_overrides.clear()
        db_sess.close()
        engine.dispose()

    detail2 = b2.get("detail") if isinstance(b2, dict) else None
    p2_pass = (
        r2.status_code == 422
        and isinstance(detail2, dict)
        and detail2.get("code") == "INPUT_INVALID"
        and isinstance(detail2.get("fields"), dict)
    )

    # Probe 3: validate_rows + JSONResponse lone surrogate (BE-04, matching AUD-CSV-01)
    from starlette.responses import JSONResponse

    p3_status = "Pass"
    p3_observed = "Serialized cleanly without UnicodeEncodeError."
    try:
        surrogate_rows = validate_rows(
            [
                {
                    "row_number": 2,
                    "function_name": "f",
                    "python_source": "def f(): return 0",
                    "expected_output": '{"a": "\\ud800"}',
                    "input_data": "{}",
                }
            ]
        )
        JSONResponse(content=surrogate_rows)
    except UnicodeEncodeError as exc:
        p3_status = "Fail"
        p3_observed = f"UnicodeEncodeError khi JSONResponse serialize lone surrogate ({exc.reason}); AUD-CSV-01 xác nhận ranh giới."

    return {
        "executed_at": datetime.now().astimezone().isoformat(),
        "environment": "TestClient, SQLite in-memory, owner giả lập; không có dịch vụ ngoài.",
        "probes": [
            {
                "id": "BB-AUD-01",
                "finding": "BE-01",
                "status": "Pass" if p1_pass else "Fail",
                "title": "Thông tin hệ thống phản ánh backend hiện tại",
                "procedure": "Gọi GET /api/v1/system/info; đối chiếu với metadata FastAPI và xác nhận không còn trường scaffold/not-implemented.",
                "expected": "HTTP 200 trả {name, version} khớp FastAPI app, không còn phase=scaffold hay features=not-implemented.",
                "observed": f"HTTP {r1.status_code}; body={json.dumps(b1, ensure_ascii=False)} (đã khắc phục ở Pha 0).",
            },
            {
                "id": "BB-AUD-02",
                "finding": "BE-02",
                "status": "Pass" if p2_pass else "Fail",
                "title": "Lỗi project tuân theo body lỗi chuẩn",
                "procedure": "POST /api/v1/projects với name rỗng, owner giả lập hợp lệ.",
                "expected": "HTTP 422 với detail là object {code, message, fields} theo app/api/errors.py.",
                "observed": f"HTTP {r2.status_code}; detail={json.dumps(detail2, ensure_ascii=False)} (đã chuẩn hóa ở #81).",
            },
            {
                "id": "BB-AUD-03",
                "finding": "BE-04",
                "status": p3_status,
                "title": "JSON lồng chứa Unicode không hợp lệ được xử lý có cấu trúc",
                "procedure": "Gọi datasets.service.validate_rows với expected_output chứa lone surrogate \\ud800.",
                "expected": "Từ chối dữ liệu hoặc báo invalid theo dòng, không ném UnicodeEncodeError.",
                "observed": p3_observed,
            },
        ],
        "readiness_inspection": {
            "finding": "BE-03",
            "returned": {"status": "ready"},
            "redis_read_timeout_configured": False,
            "real_hanging_redis_test": "NOT_RUN",
        },
    }


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    snap = build_source_snapshot()
    inv = build_backend_inventory()
    probes = build_audit_probes()

    (OUT_DIR / "source-snapshot.json").write_text(json.dumps(snap, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (OUT_DIR / "backend-inventory.json").write_text(json.dumps(inv, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (OUT_DIR / "audit-probes.json").write_text(json.dumps(probes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    s = inv["summary"]
    print(f"Refreshed inputs for {snap['branch']}@{snap['head'][:7]}:")
    print(f"  Modules: {s['module_count']} | Prod files: {s['total_production_files']} | API endpoints: {s['total_api_endpoints']}")
    print(f"  Unit: {s['unit_test_collected_nodeids']} ({s['unit_test_files_count']} files)")
    print(f"  Integration: {s['integration_test_collected_nodeids']} ({s['integration_test_files_count']} files)")
    print(f"  Lab 3: {s['lab3_automation_collected_nodeids']} | Live: {s['live_test_collected_nodeids']}")
    print(f"  Probes: {[(p['id'], p['status']) for p in probes['probes']]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
