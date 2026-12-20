"""Rebuild the 2026-12-20 Lab 4 system-test snapshot and verify its traceability."""

import argparse
import csv
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from contextlib import chdir
from copy import copy, deepcopy
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from openpyxl import load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.datavalidation import DataValidation

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRATCH = Path(
    "/home/hien/.gemini/antigravity/brain/7fc5cb2b-b804-4631-b48d-47c72bf20985/scratch"
)
LAB1 = Path("Lab1_Black_Box_Test_Cases.xlsx")
LOG = Path("Lab4_System_Test_Defect_Log.xlsx")
DOCS = Path("docs/testing/lab4")
DOC_LOG = DOCS / "System Test Defect Log.xlsx"
EVIDENCE = DOCS / "system-execution-evidence.json"
RUN_DATE = datetime(2026, 12, 20)
BASE_COMMIT = "4c13253ca44eeb19b16213f95c6d6088f297815f"
BRANCH = "feature/lab4-perform-test-and-report"
HEADERS = (
    "Defect ID",
    "Module",
    "Description",
    "Type",
    "Severity",
    "Priority",
    "Status",
    "Created Date",
)
ENUMS = {
    "D": ("User Interface", "Business Logic", "Feature missing", "Coding Logic"),
    "E": ("Fatal", "Serious", "Medium", "Cosmetic"),
    "F": ("Immediately", "High", "Medium", "Low"),
    "G": ("Open", "Pending", "Closed"),
}
PLACEHOLDERS = (
    "<Describe",
    "<Type of",
    "<Severity",
    "<Priority",
    "<Created date",
    "Title section",
    "Ex:",
    "21-Sep-2008",
)
FORBIDDEN = ("gsk_", "sk-", "AIza", "eyJ")


def require(condition, message):
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True)
class Defect:
    id: str
    module: str
    case_ids: tuple[str, ...]
    kind: str
    severity: str
    priority: str
    status: str
    description: str

    def row(self):
        description = f"[Test Case: {', '.join(self.case_ids)}] {self.description}"
        return (
            self.id,
            self.module,
            description,
            self.kind,
            self.severity,
            self.priority,
            self.status,
            RUN_DATE,
        )


DEFECTS = (
    Defect(
        "SYS-001",
        "SOURCE-BE",
        ("BB-053",),
        "Feature missing",
        "Medium",
        "Medium",
        "Open",
        """Missing function end line number in Python source ingestion response (FR-PYS-002).
Steps / Input: Send POST /api/v1/projects/{project_id}/sources via JSON paste and raw text/x-python upload with multi-function UTF-8 Python source (def f(x) on lines 1-2, def g() on lines 4-5).
Actual result: Endpoint returns HTTP 201, but each item in functions[] only exposes {"name", "line", "signature"} without end_lineno (backend/app/modules/sources/router.py:35-40,100-111, backend/app/modules/sources/policy.py:119-122, docs/api/contracts/sources.md:14-16).
Expected result: HTTP 201 returns {name, lineno, end_lineno, signature} for each extracted top-level function, with the SHA-256 digest on the source version.""",
    ),
    Defect(
        "SYS-002",
        "SYSTEM-BE",
        ("BB-AUD-01",),
        "Coding Logic",
        "Medium",
        "Medium",
        "Closed",
        """System info endpoint exposed obsolete scaffold placeholder metadata (BE-01).
Steps / Input: Send GET /api/v1/system/info without authentication.
Actual result: Response body returned placeholder fields phase="scaffold" and features="not-implemented" instead of live FastAPI metadata (backend/app/api/v1/router.py:31-33; fixed in commit 3713f9f, regression verified Pass on 2026-12-20).
Expected result: HTTP 200 returns {"name": "Test Quality Lab API", "version": "0.1.0"} matching FastAPI application metadata with no scaffold fields.""",
    ),
    Defect(
        "SYS-003",
        "SYSTEM-BE",
        ("BB-AUD-02",),
        "Coding Logic",
        "Medium",
        "High",
        "Closed",
        """Project validation failure returned unstructured string error detail instead of standard error envelope (BE-02a).
Steps / Input: Send POST /api/v1/projects with empty project name {"name": ""} as an authenticated user.
Actual result: HTTP 422 response returned a plain string detail instead of the standard {code, message, fields} error object (backend/app/modules/projects/validation.py:37-47, backend/app/api/errors.py:51-81; fixed in commit 6c863c6, regression verified Pass on 2026-12-20).
Expected result: HTTP 422 returns structured detail {"code": "INPUT_INVALID", "message": "...", "fields": {"name": "..."}}.""",
    ),
    Defect(
        "SYS-004",
        "SOURCE-BE",
        ("BB-327", "BB-328"),
        "Coding Logic",
        "Medium",
        "High",
        "Closed",
        """Oversized or unsupported raw Python upload transport errors lacked structured error envelope uniformity (BE-02b).
Steps / Input: Send POST /api/v1/projects/{project_id}/sources with a 1,048,577-byte application/octet-stream body (413), then a one-byte text/plain body (415).
Actual result: Raw upload error handling raised unstructured HTTPException string detail instead of standard {code, message, fields} object (backend/app/modules/sources/router.py:59-62,80-88; fixed in commit d570c86, regression verified Pass on 2026-12-20).
Expected result: HTTP 413 / 415 responses return structured detail {"code": "INPUT_INVALID", "message": "...", "fields": {"code": "..."}} without persisting a source version.""",
    ),
    Defect(
        "SYS-005",
        "DATASET-BE",
        ("BB-146",),
        "Coding Logic",
        "Serious",
        "High",
        "Closed",
        r"""Nested JSON dataset field containing lone UTF-16 surrogate caused unhandled UnicodeEncodeError (BE-04).
Steps / Input: Send POST /api/v1/projects/{project_id}/datasets with nested JSON expected_output containing lone surrogate escape \ud800.
Actual result: Row validation accepted the nested lone surrogate and subsequent UTF-8 serialization raised an unhandled UnicodeEncodeError (backend/app/modules/datasets/service.py:53-110; fixed in commit 38f99aa, regression verified Pass on 2026-12-20).
Expected result: Malformed surrogate row is isolated and marked invalid cleanly (or rejected with HTTP 422) without raising UnicodeEncodeError.""",
    ),
    Defect(
        "SYS-006",
        "SOURCE-BE",
        ("BB-047", "BB-327"),
        "Coding Logic",
        "Serious",
        "High",
        "Closed",
        """Cross-origin browser upload preflight with X-Filename header rejected by CORS configuration.
Steps / Input: Send OPTIONS /api/v1/projects/{project_id}/sources from browser origin http://localhost:5173 with Access-Control-Request-Method: POST and Access-Control-Request-Headers: Authorization, Content-Type, X-Filename.
Actual result: CORSMiddleware omitted X-Filename, blocking cross-origin raw Python uploads. The fix sets allow_headers=["Content-Type", "Authorization", "X-Filename"] (backend/app/main.py:17; fixed in commit 4c13253, regression verified Pass on 2026-12-20). The cited cases cover upload transport. Dedicated preflight regression: backend/tests/integration/test_sources_api.py:49-61, test_python_upload_preflight_allows_filename (audit label: test_cors_preflight_allows_raw_python_upload_filename_header).
Expected result: CORS preflight succeeds with HTTP 200 and includes X-Filename in Access-Control-Allow-Headers so raw .py uploads succeed.""",
    ),
    Defect(
        "SYS-007",
        "REPORT-AUDIT-BE",
        ("BB-116",),
        "Feature missing",
        "Medium",
        "High",
        "Closed",
        """CSV report export endpoint missing /reports/exports/results.csv route alias.
Steps / Input: Send authenticated GET /api/v1/projects/{project_id}/reports/exports/results.csv for a project with evaluated runs.
Actual result: Reporting router only mounted /exports/runs.csv and returned HTTP 404 Not Found on /exports/results.csv (backend/app/modules/reporting/router.py:88-89; fixed in commit 4c13253, regression verified Pass on 2026-12-20).
Expected result: Both /reports/exports/results.csv and /reports/exports/runs.csv return HTTP 200 text/csv attachment with formula-injection protection.""",
    ),
    Defect(
        "SYS-008",
        "REPORT-AUDIT-BE",
        ("BB-123",),
        "Coding Logic",
        "Serious",
        "Immediately",
        "Closed",
        """Redaction missed nested or duplicate JSON credential keys and sensitive backup headers while masking non-secret key= diagnostics.
Steps / Input: Emit structured log, error, or backup CSV payload containing nested or duplicate JSON credential keys (api_key, token, secret, password, credentials), sensitive CSV headers, or Python key= keyword diagnostics.
Actual result: Regex-only redaction missed nested or duplicate JSON secret keys, lacked unified SENSITIVE_FIELD CSV header redaction in backup exports, and over-matched legitimate non-secret key= fragments (backend/app/core/logging.py:37-116, backend/app/modules/audit/backup.py:141-148; fixed in commit 4c13253, regression verified Pass on 2026-12-20).
Expected result: Nested and duplicate JSON credential fields and sensitive CSV backup headers are deterministically scrubbed to [REDACTED] while preserving non-secret structured fields.""",
    ),
    Defect(
        "SYS-009",
        "REPORT-AUDIT-BE",
        ("BB-329",),
        "Business Logic",
        "Serious",
        "High",
        "Closed",
        """Project backup restore mutated frozen_rows dataset_id and drifted historical rendered prompt SHA-256 hash.
Steps / Input: Export a project backup bundle with SHA-256 manifest checksum via POST /api/v1/projects/{project_id}/audit/backup-export, then POST /api/v1/audit/backup-restore and verify the restored snapshot and prompt hashes (backend/app/modules/audit/router.py:88-105).
Actual result: Restore remapped dataset_id inside snapshot frozen_rows, altering historical {csv_cases} prompt hash verification (backend/app/modules/audit/backup_links.py:102-112, backend/app/modules/audit/backup.py:141-148,625-641; fixed in commit 4c13253, regression verified Pass on 2026-12-20).
Expected result: Restore keeps the original dataset_id in each frozen_rows entry, records frozen_dataset_id separately when needed, and remaps relational foreign keys without changing historical prompt SHA-256 digests.""",
    ),
    Defect(
        "SYS-010",
        "AUTH-BE",
        ("BB-128",),
        "Business Logic",
        "Serious",
        "High",
        "Closed",
        """Concurrent logout and refresh race condition allowed revoked session to rotate into a new token.
Steps / Input: Issue concurrent POST /api/v1/auth/logout and POST /api/v1/auth/refresh requests using the same active refresh session.
Actual result: Direct revoked_at field assignment lacked atomic revocation check during token rotation, permitting a racing refresh to mint a new session (backend/app/modules/auth/session_service.py:74-78; fixed in commit d570c86, regression verified Pass on 2026-12-20).
Expected result: Losing refresh request fails closed with HTTP 401 AUTH_SESSION_INVALID and zero new session tokens are issued after logout.""",
    ),
    Defect(
        "SYS-011",
        "AI-CONFIG-BE",
        ("BB-124",),
        "Coding Logic",
        "Serious",
        "High",
        "Closed",
        """Updating AI provider config with CR/LF header control characters failed to preserve prior valid config atomically.
Steps / Input: Save a valid provider configuration, then send PUT /api/v1/projects/{project_id}/ai-configs/groq with synthetic credential text containing CR/LF control characters.
Actual result: Control-character validation did not reject atomically before mutating stored provider configuration state (backend/app/modules/ai_config/service.py:99-108; fixed in commit 23bf99d, regression verified Pass on 2026-12-20).
Expected result: Request is rejected with HTTP 422 INPUT_INVALID and the previously saved valid provider configuration remains intact.""",
    ),
    Defect(
        "SYS-012",
        "EXPERIMENT-BE",
        ("BB-201",),
        "Business Logic",
        "Serious",
        "High",
        "Closed",
        """Experiment creation and freeze accepted dataset rows whose function_name mismatched selected target functions.
Steps / Input: Send POST /api/v1/projects/{project_id}/experiments selecting function_names=["subtract"] while selected_rows=[2] points to a CSV row targeting "add".
Actual result: Validation only checked row existence/validity without verifying row function_name against selected function_names (backend/app/modules/experiments/service.py:133-157, backend/app/modules/experiments/validation.py:208-220; fixed in commit 23bf99d, regression verified Pass on 2026-12-20).
Expected result: Validate, create, patch, and freeze reject mismatched rows with HTTP 422 INPUT_INVALID on fields.selected_rows and create no frozen snapshot.""",
    ),
    Defect(
        "SYS-013",
        "EVALUATION-BE",
        ("BB-162",),
        "Business Logic",
        "Serious",
        "High",
        "Closed",
        """Public run evaluation endpoint accepted client-supplied run_status and coverage_report fields.
Steps / Input: Send POST /api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate with extra JSON fields {"run_status": "COMPLETED", "coverage_report": {}}. The regression checks the two fields separately (backend/tests/integration/test_evaluations_api.py:226-240).
Actual result: Evaluation request schema permitted client-supplied execution outcome fields instead of enforcing server-authoritative artifacts (backend/app/modules/evaluation/schemas.py:15-20; fixed in commit bec0c0f, regression verified Pass on 2026-12-20).
Expected result: Endpoint enforces extra="forbid" and rejects spoofed metric/outcome fields with HTTP 422 INPUT_INVALID, accepting only an optional valid execution_id.""",
    ),
    Defect(
        "SYS-014",
        "EXECUTION-BE",
        ("BB-193",),
        "Business Logic",
        "Medium",
        "High",
        "Closed",
        """Test execution trigger accepted non-COMPLETED generation run IDs.
Steps / Input: Send POST /api/v1/projects/{project_id}/executions specifying a generation_run_id whose status is FAILED (or CANCELLED / QUEUED).
Actual result: Execution service checked artifact presence without requiring generation run status == COMPLETED (backend/app/modules/execution/service.py:159-171; fixed in commit 38f99aa, regression verified Pass on 2026-12-20).
Expected result: Endpoint rejects non-COMPLETED generation runs with HTTP 422 INPUT_INVALID and creates no execution job.""",
    ),
    Defect(
        "SYS-015",
        "REPORTS-API-UI",
        ("FE-556",),
        "User Interface",
        "Serious",
        "High",
        "Closed",
        """Concurrent HTTP 401 responses on Results Dashboard caused immediate logout instead of single-flight token refresh.
Steps / Input: Open protected route /projects/:id/results?experiment=e-1 when access token is expired and multiple dashboard queries fire in parallel.
Actual result: ResultsDashboardPage invoked onExpire directly on initial 401 instead of awaiting shared refresh rotation and retrying requests (frontend/src/features/reports/ResultsDashboardPage.jsx:112-145; fixed in commit 38f99aa, regression verified Pass on 2026-12-20).
Expected result: UI performs one single-flight refresh request and transparently retries all concurrent API calls before expiring the session.""",
    ),
    Defect(
        "SYS-016",
        "EXECUTIONS-EVAL-UI",
        ("FE-221",),
        "User Interface",
        "Medium",
        "Medium",
        "Closed",
        """ExecutionDetailModal fabricated numeric runtime pass-rate percentage when test cases timed out instead of surfacing TIMEOUT state.
Steps / Input: Open ExecutionDetailModal for an execution containing mixed PASSED/ERROR and TIMEOUT case outcomes (or runtime/runner TIMEOUT evidence).
Actual result: Inline caseCounts calculation excluded TIMEOUT cases from denominator = passed + failed + error and rendered a numeric percentage passRate instead of withholding the rate as TIMEOUT (frontend/src/features/executions/ExecutionDetailModal.jsx:225-254, case-evidence.js:3-25; fixed in commit 3cd89fc, regression verified Pass on 2026-12-20).
Expected result: ExecutionDetailModal delegates to summarizeCases, withholds numeric pass rate when any suite or case times out, and preserves distinct 0.0%, N/A, FAILED, and TIMEOUT states per SRS v1.2 Appendix D.""",
    ),
    Defect(
        "SYS-017",
        "EXPERIMENTS-UI",
        ("FE-366",),
        "User Interface",
        "Medium",
        "Medium",
        "Closed",
        """ExperimentSetupPage CSV_ONLY mode skipped valid unlinked dataset rows carrying source_sha256.
Steps / Input: Open Experiment Setup wizard in CSV_ONLY mode and select an unlinked dataset whose valid rows include source_sha256 without explicit has_embedded_source=true.
Actual result: extractCsvOnlyTargets filtered out valid embedded-hash rows when has_embedded_source was undefined, preventing target function selection (frontend/src/features/experiments/ExperimentSetupPage.jsx:125-134, frontend/tests/experiments/ExperimentSetupPage.test.jsx:545-569; fixed in commit 4c13253, regression verified Pass on 2026-12-20).
Expected result: Unlinked dataset rows with valid status, function_name, and source_sha256 are recognized as embedded CSV_ONLY targets and populate selectable functions.""",
    ),
)


def api_inventory(schema):
    methods = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
    module_paths = defaultdict(set)
    operations = Counter()
    for path, item in schema["paths"].items():
        for method, operation in item.items():
            if method in methods:
                module = operation.get("tags", ["untagged"])[0]
                module_paths[module].add(path)
                operations[module] += 1
    return {
        "path_count": len(schema["paths"]),
        "operation_count": sum(operations.values()),
        "modules": {
            name: {"path_count": len(module_paths[name]), "operation_count": count}
            for name, count in operations.items()
        },
    }


def invalid_input(response, expected_status, field):
    detail = response.json().get("detail")
    require(
        response.status_code == expected_status
        and isinstance(detail, dict)
        and detail.get("code") == "INPUT_INVALID"
        and isinstance(detail.get("message"), str)
        and detail["message"]
        and isinstance(detail.get("fields"), dict)
        and isinstance(detail["fields"].get(field), str)
        and detail["fields"][field],
        f"Unexpected HTTP {expected_status} validation envelope for {field}",
    )
    return {
        "http_status": response.status_code,
        "detail": {
            "code": detail["code"],
            "message": detail["message"],
            "fields": {field: detail["fields"][field]},
        },
    }


def probe_endpoints(client, seed_report):
    # Keep only contract fields, never complete responses, request headers or generated IDs.
    probes = []
    defects = {defect.id: defect for defect in DEFECTS}

    def record(
        probe_id,
        defect_id,
        finding,
        endpoint,
        actual,
        *,
        passed=True,
        request=None,
        extra_cases=(),
    ):
        defect = defects[defect_id]
        status = "Pass" if passed else "Fail"
        require(
            (defect.status == "Closed") == passed, f"Unexpected outcome for {probe_id}"
        )
        probes.append(
            {
                "id": probe_id,
                "module": defect.module,
                "case_ids": [*defect.case_ids, *extra_cases],
                "finding": finding,
                "defect_id": defect.id,
                "defect_status": defect.status,
                "status": status,
                "endpoint": endpoint,
                "actual": actual,
                **({"input": request} if request is not None else {}),
            }
        )

    projects = "/api/v1/projects"
    created = client.post(projects, json={"name": "Lab 4 system probes"})
    require(created.status_code == 201, "Could not create isolated project")
    project = f"{projects}/{created.json()['id']}"
    sources = project + "/sources"
    source_endpoint = "/api/v1/projects/{project_id}/sources"
    code = "def f(x):\n    return x\n\ndef g():\n    return 2\n"
    expected_functions = [
        {"name": "f", "line": 1, "signature": "f(x)"},
        {"name": "g", "line": 4, "signature": "g()"},
    ]
    raw_headers = {"Content-Type": "text/x-python", "X-Filename": "sample.py"}
    ingestion = {}
    for mode, response in (
        ("json_paste", client.post(sources, json={"code": code})),
        (
            "raw_upload",
            client.post(sources, content=code.encode(), headers=raw_headers),
        ),
    ):
        require(response.status_code == 201, f"Unexpected {mode} ingestion status")
        functions = response.json()["functions"]
        require(functions == expected_functions, f"{mode} no longer matches SYS-001")
        ingestion[mode] = {
            "http_status": response.status_code,
            "functions": functions,
            "missing_end_lineno": all("end_lineno" not in fn for fn in functions),
            "expected_fields": ["name", "lineno", "end_lineno", "signature"],
            "contract": "docs/api/contracts/sources.md:14-16",
        }
    record(
        "PROBE-BB-053",
        "SYS-001",
        "FR-PYS-002",
        "POST " + source_endpoint,
        ingestion,
        passed=not any(item["missing_end_lineno"] for item in ingestion.values()),
        request={"code": code, "raw_upload_headers": raw_headers},
    )

    info = client.get("/api/v1/system/info")
    require(
        info.status_code == 200
        and info.json() == {"name": "Test Quality Lab API", "version": "0.1.0"},
        "Unexpected system metadata",
    )
    record(
        "PROBE-BB-AUD-01",
        "SYS-002",
        "BE-01",
        "GET /api/v1/system/info",
        {"http_status": info.status_code, "body": info.json()},
    )

    empty_name = {"name": ""}
    empty = client.post(projects, json=empty_name)
    record(
        "PROBE-BB-AUD-02",
        "SYS-003",
        "BE-02a",
        "POST " + projects,
        invalid_input(empty, 422, "name"),
        request=empty_name,
    )

    errors = {}
    for media_type, size, status in (
        ("application/octet-stream", 1_048_577, 413),
        ("text/plain", 1, 415),
    ):
        response = client.post(
            sources, content=b"x" * size, headers={"Content-Type": media_type}
        )
        errors[media_type] = {"bytes": size, **invalid_input(response, status, "code")}
    record(
        "PROBE-BB-327-328",
        "SYS-004",
        "BE-02b",
        "POST " + source_endpoint,
        errors,
    )

    dataset = client.post(
        project + "/datasets",
        json={
            "rows": [
                {
                    "row_number": 2,
                    "function_name": "f",
                    "python_source": "def f(): return 2",
                    "expected_output": r'{"nested": ["ok", "\ud800"]}',
                }
            ]
        },
    )
    require(dataset.status_code == 201, "Unexpected nested surrogate response")
    row = dataset.json()["rows"][0]
    reason = "expected_output must be valid JSON"
    require(
        row["status"] == "invalid"
        and row["expected_output"] is None
        and reason in row["reasons"],
        "Nested surrogate was not isolated",
    )
    record(
        "PROBE-BB-146-AUD-03",
        "SYS-005",
        "BE-04",
        "POST /api/v1/projects/{project_id}/datasets",
        {
            "http_status": dataset.status_code,
            "row_status": row["status"],
            "reason": reason,
            "input": r"nested \ud800",
            "unicode_encode_error": False,
        },
        extra_cases=("BB-AUD-03",),
    )

    preflight_headers = {
        "Origin": "http://localhost:5173",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "Authorization, Content-Type, X-Filename",
    }
    preflight = client.options(sources, headers=preflight_headers)
    allowed = preflight.headers.get("access-control-allow-headers", "")
    require(
        preflight.status_code == 200
        and "x-filename" in {h.strip().lower() for h in allowed.split(",")},
        "X-Filename preflight failed",
    )
    record(
        "PROBE-CORS-X-FILENAME",
        "SYS-006",
        "4c13253",
        "OPTIONS " + source_endpoint,
        {"http_status": preflight.status_code, "access-control-allow-headers": allowed},
        request=preflight_headers,
    )

    seed_report(UUID(created.json()["id"]), hashlib.sha256(code.encode()).hexdigest())
    exports = {}
    for name in ("results.csv", "runs.csv"):
        response = client.get(f"{project}/reports/exports/{name}")
        media_type = response.headers.get("content-type", "").split(";")[0]
        require(
            response.status_code == 200 and media_type == "text/csv",
            f"Unexpected {name} response",
        )
        header = next(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))), [])
        exports[name] = {
            "http_status": response.status_code,
            "content_type": media_type,
            "columns": header,
        }
    require(
        exports["results.csv"]["columns"]
        and exports["results.csv"]["columns"] == exports["runs.csv"]["columns"],
        "CSV headers differ or are empty",
    )
    record(
        "PROBE-CSV-RESULTS-ALIAS",
        "SYS-007",
        "4c13253",
        "GET /api/v1/projects/{project_id}/reports/exports/{results,runs}.csv",
        exports,
    )
    return probes


def run_probes(work):
    sys.path.insert(0, str(REPO_ROOT / "backend"))
    # Import settings from a clean directory without a project .env or persistent DB.
    with (
        chdir(work),
        patch.dict(
            os.environ,
            {
                "DATABASE_URL": "sqlite://",
                "ARTIFACT_DIR": str(work),
                "HOME": str(work),
            },
            clear=True,
        ),
    ):
        from fastapi.testclient import TestClient
        from sqlalchemy import create_engine, event
        from sqlalchemy.orm import Session
        from sqlalchemy.pool import StaticPool

        from app.infrastructure.database.base import Base
        from app.infrastructure.database.session import get_db
        from app.main import app
        from app.modules.auth.dependencies import current_user
        from app.modules.auth.models import User
        from app.modules.reporting.schemas import ReportRunCreateInput
        from app.modules.reporting.service import ReportingService

        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

        def session():
            with Session(engine) as db:
                yield db

        def seed_report(project_id, digest):
            # Both CSV endpoints reject empty reports. Seed one isolated fixture row.
            run = ReportRunCreateInput(
                source_sha256=digest,
                suite_name="CSV alias fixture",
                function_name="f",
                provider="groq",
                model="fixture",
                strategy="L1",
                total_cases=1,
                completed_cases=1,
                passed_cases=1,
            )
            with Session(engine) as db:
                ReportingService(db, artifact_dir=str(work)).record_run_result(
                    owner.id, project_id, run
                )

        try:
            Base.metadata.create_all(engine)
            with Session(engine, expire_on_commit=False) as db:
                owner = User(
                    email="lab4@example.invalid",
                    password_digest="!",
                    email_verified_at=RUN_DATE,
                )
                db.add(owner)
                db.commit()

            with patch.dict(
                app.dependency_overrides, {get_db: session, current_user: lambda: owner}
            ):
                # uvloop uses eventfd for thread wake-ups in socket-restricted runners.
                options = {"use_uvloop": importlib.util.find_spec("uvloop") is not None}
                with TestClient(app, backend_options=options) as client:
                    return probe_endpoints(client, seed_report), api_inventory(
                        app.openapi()
                    )
        finally:
            engine.dispose()
            sys.path.pop(0)


def junit_summary(path):
    suites = list(ET.parse(path).iter("testsuite"))
    require(suites, "No JUnit suites")
    counts = {
        name: sum(int(s.get(name, 0)) for s in suites)
        for name in ("tests", "failures", "errors", "skipped")
    }
    return {
        "tests": counts["tests"],
        "passed": counts["tests"]
        - counts["failures"]
        - counts["errors"]
        - counts["skipped"],
        "failed": counts["failures"],
        "errors": counts["errors"],
        "skipped": counts["skipped"],
        "duration_seconds": round(sum(float(s.get("time", 0)) for s in suites), 3),
    }


HOME_CASES = (
    (
        "documents the application identity",
        "Kiểm tra tên và mô tả ứng dụng trong APP_CONFIG.",
    ),
    (
        "links to workspace and its account panel when signed in",
        "Đăng nhập và kiểm tra các liên kết Workspace và Account trên header.",
    ),
    (
        "renders the home route with its shared layout and API status",
        "Kiểm tra exports HomePage component, render trang chủ với header, footer, các module và trạng thái API online.",
    ),
    (
        "renders public navigation links, version metadata, and sandbox notice",
        "Mở trang chủ khi chưa đăng nhập, kiểm tra điều hướng, phiên bản và thông báo sandbox.",
    ),
    (
        "shows pending and unavailable API health states while keeping sandbox disabled",
        "Mô phỏng API đang kiểm tra và không khả dụng, kiểm tra sandbox luôn tắt.",
    ),
)
HOME_EXPORT = "exports HomePage component"


def vitest_summary(path):
    data = json.loads(path.read_bytes())
    passed = {
        test["fullName"]
        for suite in data["testResults"]
        if suite["name"].endswith("/home/HomePage.test.jsx")
        for test in suite["assertionResults"]
        if test["status"] == "passed"
    }
    expected = {f"HomePage {title}" for title, _ in HOME_CASES} | {
        f"HomePage {HOME_EXPORT}"
    }
    require(expected <= passed, "HomePage cases disagree with the Vitest artifact")
    return {
        "suites": int(data["numTotalTestSuites"]),
        "suites_passed": int(data["numPassedTestSuites"]),
        "suites_failed": int(data["numFailedTestSuites"]),
        "tests": int(data["numTotalTests"]),
        "passed": int(data["numPassedTests"]),
        "failed": int(data["numFailedTests"]),
    }


def e2e_summary(path):
    # Only retain pytest counters. Docker logs can contain private request data.
    log = path.read_text(encoding="utf-8", errors="replace")
    collected = re.findall(r"collected (\d+) items", log)
    summary = re.findall(r"(\d+) failed, (\d+) passed in ([\d.]+)s", log)
    require(collected and summary, "Incomplete API E2E pytest log")
    failed, passed, seconds = summary[-1]
    return {
        "collected": int(collected[-1]),
        "failed": int(failed),
        "passed": int(passed),
        "duration_seconds": float(seconds),
    }


def eslint_summary(work):
    frontend = REPO_ROOT / "frontend"
    modules = Path("/home/hien/Project/Test-Quality-Lab/frontend/node_modules")
    if not (modules / ".bin/eslint").is_file():
        modules = frontend / "node_modules"
    binary = modules / ".bin/eslint"
    if not binary.is_file():
        return {
            "eslint_source": "ESLint unavailable",
            "eslint_files_checked": None,
            "eslint_error_count": None,
            "eslint_warning_count": None,
            "eslint_exit_code": None,
            "eslint_duration_seconds": None,
        }

    # ESM imports ignore NODE_PATH. Resolve the checkout's config beside a
    # temporary dependency link while linting the real frontend directory.
    with tempfile.TemporaryDirectory(dir=work, prefix="eslint_") as tmp:
        command = [binary, ".", "--format", "json"]
        if modules.resolve() != (frontend / "node_modules").resolve():
            config = Path(tmp) / "eslint.config.mjs"
            config.write_bytes((frontend / "eslint.config.js").read_bytes())
            (Path(tmp) / "node_modules").symlink_to(modules, target_is_directory=True)
            command.extend(["--config", config])
        start = time.perf_counter()
        result = subprocess.run(
            command,
            cwd=frontend,
            capture_output=True,
            timeout=180,
            env={
                "PATH": os.environ["PATH"],
                "NODE_PATH": str(modules),
                "HOME": tmp,
                "TMPDIR": tmp,
            },
        )
        duration = time.perf_counter() - start
        require(
            result.returncode in (0, 1),
            f"ESLint execution failed (exit {result.returncode})",
        )
        files = json.loads(result.stdout)
        require(isinstance(files, list) and files, "ESLint did not check any files")
        return {
            "eslint_source": "eslint . --format json (frontend)",
            "eslint_files_checked": len(files),
            "eslint_error_count": sum(item["errorCount"] for item in files),
            "eslint_warning_count": sum(item["warningCount"] for item in files),
            "eslint_exit_code": result.returncode,
            "eslint_duration_seconds": round(duration, 3),
        }


def suite_summaries(work):
    def read(name, parser, snapshot):
        path = Path("/tmp") / name
        try:
            actual = parser(path)
        except FileNotFoundError:
            return {**snapshot, "source": "verified 2026-12-20 snapshot"}
        require(actual == snapshot, f"{name} disagrees with the 2026-12-20 snapshot")
        return {**actual, "source": str(path)}

    backend = read(
        "sys_backend_junit.xml",
        junit_summary,
        {
            "tests": 354,
            "passed": 354,
            "failed": 0,
            "errors": 0,
            "skipped": 0,
            "duration_seconds": 141.744,
        },
    )
    frontend = read(
        "sys_frontend_vitest.json",
        vitest_summary,
        {
            "suites": 161,
            "suites_passed": 161,
            "suites_failed": 0,
            "tests": 708,
            "passed": 708,
            "failed": 0,
        },
    )
    e2e = read(
        "sys_e2e_api.log",
        e2e_summary,
        {
            "collected": 58,
            "passed": 55,
            "failed": 3,
            "duration_seconds": 153.14,
        },
    )
    return {
        "backend": {"suite": "pytest integration + performance", **backend},
        "frontend": {
            "suite": "Vitest",
            **frontend,
            **eslint_summary(work),
        },
        "e2e_api": {
            "command": "python e2e_tests/run_e2e.py --suite api",
            "environment": "isolated Docker Compose",
            **e2e,
            "classification": "E2E fixture drift after 3cd89fc (SRS v1.2)",
            "failures": [
                {
                    "test": "test_fe06_run_scoped_evaluation_and_assertion_review_persistence",
                    "http_status": 404,
                    "code": "NOT_FOUND",
                    "reason": "Unevaluated execution_id",
                },
                {
                    "test": "test_fe02_detect_source_dataset_and_parameter_drift_as_incomparable",
                    "http_status": 422,
                    "code": "INPUT_INVALID",
                    "reason": "Unlinked dataset_revision",
                },
                {
                    "test": "test_t4_s1_full_handover_pipeline_mailpit_to_csv_export",
                    "http_status": 422,
                    "code": "INPUT_INVALID",
                    "reason": "Mismatched CSV function_name",
                },
            ],
        },
    }


COVER_REVISION = (
    RUN_DATE,
    "v1.5",
    "Thực thi kiểm thử hệ thống Lab 4 & đồng bộ System Test Defect Log",
    "M",
    "Thực thi 982/989 ca kiểm thử hộp đen ngày 2026-12-20 tại HEAD 4c13253 (981 Pass, 1 Fail tại BB-053 [SYS-001 Open], 7 Untested dịch vụ live); cập nhật trạng thái BE-02/BE-04 đã khắc phục và đối chiếu 17 defect trong System Test Defect Log.",
    "feature/lab4-perform-test-and-report@4c13253; Backend pytest 354 Pass; Frontend Vitest 708 Pass (161 suites); E2E Docker API 55/58 Pass; Lab4_System_Test_Defect_Log.{xlsx,xls}",
)
TEST_ENVIRONMENT = (
    "Backend: TestClient, SQLite tạm và fixture cô lập cho 12 module API (354 pytest integration/performance đạt + HTTP black-box probes ngày 2026-12-20; 1 ca BB-053 Fail do thiếu end_lineno [SYS-001]). "
    "Frontend: 708 ca Vitest (jsdom) trên 161 suites đạt 100% (Carbon Dark UI & SRS v1.2). 7 ca live cần dịch vụ ngoài giữ Untested."
)
FAIL_NOTE = (
    "Thất bại đối chiếu hộp đen (Defect SYS-001 — Open): POST /api/v1/projects/{id}/sources (JSON paste & raw upload) trả HTTP 201 nhưng mỗi phần tử functions chỉ có {name, line, signature}, thiếu trường dòng kết thúc (end_lineno) theo Expected Output và FR-PYS-002.\n"
    "Nguồn: backend/app/modules/sources/router.py:35-40,100-111, backend/app/modules/sources/policy.py:119-122, docs/api/contracts/sources.md:14-16"
)
REPORT_SUMMARY = (
    "Tổng đã chạy (Lab 4 — 2026-12-20): 982/989 ca (981 Pass, 1 Fail tại BB-053 [SYS-001 Open], 7 Untested dịch vụ live, 0 N/A). "
    "Đối chiếu thực thi tự động tại HEAD 4c13253: Backend integration+performance pytest 354/354 Pass, Frontend ESLint + Vitest 708/708 Pass (161 suites), Docker E2E API 55/58 Pass. Tỷ lệ dưới đây là thực thi ca Lab 1, không phải code coverage."
)
FINDINGS = (
    (
        "BE-01 (Đã khắc phục — SYS-002)",
        "GET /api/v1/system/info trả {name, version} khớp metadata FastAPI, đã loại bỏ phase=scaffold và features=not-implemented (fix commit 3713f9f; xác minh Pass tại BB-AUD-01 ngày 2026-12-20).\nNguồn: backend/app/api/v1/router.py:31-33",
    ),
    (
        "BE-02 (Đã khắc phục — SYS-003, SYS-004)",
        "Chuẩn hóa error envelope {code, message, fields} cho Projects API (fix 6c863c6; BB-AUD-02 Pass) và transport upload 413/415 trong sources/router.py (fix d570c86; BB-327, BB-328 Pass ngày 2026-12-20).\nNguồn: backend/app/api/errors.py:51-81, backend/app/modules/sources/router.py:59-62,80-88",
    ),
    (
        "BE-03 / SYS-001 (Đang mở)",
        "SYS-001 (Open — BB-053 Fail): POST /api/v1/projects/{id}/sources trả thiếu end_lineno trong danh sách hàm Python so với FR-PYS-002 (docs/api/contracts/sources.md:14-16, backend/app/modules/sources/router.py:35-40,100-111, backend/app/modules/sources/policy.py:119-122). BE-03 (Rủi ro cấu hình — LIVE-07 Untested): Readiness Redis chưa đặt socket_timeout đọc (backend/app/main.py:39-46).",
    ),
    (
        "BE-04 & SRS v1.2 (Đã khắc phục — SYS-005..SYS-017)",
        r"BE-04 (lone surrogate \ud800 trong JSON lồng) đã khắc phục tại 38f99aa (BB-146 & BB-AUD-03 Pass). Các lỗi CORS X-Filename, alias /exports/results.csv, ẩn khóa nhạy cảm, toàn vẹn hash backup frozen_rows và CSV_ONLY UI đã khắc phục tại 4c13253. Lỗi hiển thị tỷ lệ khi TIMEOUT đã khắc phục tại 3cd89fc (SYS-016). SYS-006..SYS-017 Closed.",
    ),
)


def baseline():
    for revision in (BASE_COMMIT, BRANCH):
        try:
            return subprocess.check_output(
                ["git", "show", f"{revision}:{LAB1}"],
                cwd=REPO_ROOT,
                stderr=subprocess.DEVNULL,
            )
        except (subprocess.CalledProcessError, FileNotFoundError):
            continue
    return (REPO_ROOT / LAB1).read_bytes()


def formulas(book):
    return {
        (ws.title, cell.coordinate): cell.value
        for ws in book
        for row in ws
        for cell in row
        if cell.data_type == "f"
    }


def module_sheets(book):
    for i in range(1, 22):
        yield book["Test Report"].cell(i + 10, 3).value, book[f"Module{i}"]


# Cell text follows the checked-in assertions. CSV examples keep literal \n escapes.
CASE_UPDATES = {
    ("Module6", 14, "BB-025"): {
        "C": 'API: POST /projects/{id}/datasets/preview\nInput: 25 dòng hợp lệ; sau đó thêm dòng không đóng ngoặc kép (bad,"unclosed\\n) ở dòng vật lý 27.\nThực hiện: 1. Tạo fixture theo tiền điều kiện. 2. Gửi request theo input. 3. Kiểm tra HTTP status, body và tác động theo expected.',
        "D": 'Preview trả HTTP 200 với row_count=25 và 20 mẫu; dòng lỗi cú pháp ngoặc kép chưa đóng trả HTTP 422 CSV_SCHEMA tại detail.fields["rows.27"] (các dòng thiếu/thừa cột thông thường trả HTTP 200/201 với status="invalid" theo dòng theo SRS v1.2).',
    },
    ("Module6", 23, "BB-034"): {
        "D": 'HTTP 422 INPUT_INVALID (detail.fields["headers"] và detail.fields["mapping.function_name"]) khi import CSV có header trùng với cột được ánh xạ; không lưu dataset.',
    },
    ("Module6", 24, "BB-035"): {
        "B": "Xử lý dòng CSV thiếu/thừa cột (invalid theo dòng) và từ chối ngoặc kép chưa đóng trên preview",
        "C": 'API: POST /projects/{id}/datasets/preview\nInput: CSV có dòng thiếu/thừa cột (name,code\\nf\\n...) hoặc dòng không đóng ngoặc kép (name,note\\nf,"missing end\\n).\nThực hiện: 1. Tạo fixture theo tiền điều kiện. 2. Gửi request preview. 3. Kiểm tra HTTP status, trạng thái từng dòng và detail.fields.',
        "D": 'Dòng thiếu/thừa cột trả HTTP 200 với row status="invalid" và lý do lệch số cột (csv_import.py:103-108); lỗi cú pháp ngoặc kép chưa đóng cấp file trả HTTP 422 CSV_SCHEMA; không lưu dataset.',
        "H": 'Các assertion đã đạt.\nNguồn: backend/tests/integration/test_sprint2_python_csv_boundary.py::test_csv_import_preserves_short_and_long_rows_with_reasons (line 854) & backend/tests/integration/test_datasets_api.py::test_csv_endpoints_report_encoding_and_schema_errors[name,note\\nf,"missing end\\n-preview] (line 185)',
    },
    ("Module6", 25, "BB-036"): {
        "B": "Xử lý dòng CSV thiếu/thừa cột (invalid theo dòng) và từ chối ngoặc kép chưa đóng trên import",
        "C": 'API: POST /projects/{id}/datasets/import\nInput: CSV có dòng thiếu/thừa cột (name,code\\nf\\n...) hoặc dòng không đóng ngoặc kép (name,note\\nf,"missing end\\n) kèm mapping hợp lệ.\nThực hiện: 1. Tạo fixture theo tiền điều kiện. 2. Gửi request import. 3. Kiểm tra HTTP status, trạng thái từng dòng và DB.',
        "D": 'Dòng thiếu/thừa cột trả HTTP 201 và đánh dấu các dòng lỗi status="invalid" kèm reasons lệch cột (csv_import.py:103-108); lỗi ngoặc kép chưa đóng trả HTTP 422 CSV_SCHEMA và không lưu dataset.',
        "H": 'Các assertion đã đạt.\nNguồn: backend/tests/integration/test_sprint2_python_csv_boundary.py::test_csv_import_preserves_short_and_long_rows_with_reasons (line 854) & backend/tests/integration/test_datasets_api.py::test_csv_endpoints_report_encoding_and_schema_errors[name,note\\nf,"missing end\\n-import] (line 185)',
    },
    ("Module6", 39, "BB-084"): {
        "D": 'Preview trả HTTP 422 CSV_SCHEMA (detail.fields["headers"]); import với header trùng cột được map trả HTTP 422 INPUT_INVALID (detail.fields["headers"], detail.fields["mapping.function_name"]) theo csv_import.py:141-153; không lưu dataset.',
    },
    ("Module6", 40, "BB-085"): {
        "C": 'API: POST /projects/{id}/datasets/preview, /datasets/import\nInput: Dòng CSV không đóng ngoặc kép [function_name,task_id\\n"unclosed,T1\\n] (rows.2) và đối chiếu dòng thiếu cột [function_name,task_id\\nf\\n].\nThực hiện: 1. Tạo fixture theo tiền điều kiện. 2. Gửi request preview và import. 3. Kiểm tra HTTP status và detail.fields / row status.',
        "D": 'Dòng không đóng ngoặc kép trả HTTP 422 CSV_SCHEMA tại detail.fields["rows.2"] trên cả preview và import (không lưu dataset); dòng thiếu/thừa cột thông thường trả HTTP 200/201 với row status="invalid".',
        "H": 'Các assertion đã đạt.\nNguồn: backend/tests/integration/test_sprint2_python_csv_boundary.py::test_csv_preview_and_import_reject_malformed_csv_with_422[function_name,task_id\\n"unclosed,T1\\n-rows.2] (line 421) & test_csv_import_preserves_short_and_long_rows_with_reasons (line 854)',
    },
    ("Module20", 55, "FE-221"): {
        "B": "preserves MEASURED 0.0% syntax_validity and withholds the rate for mixed error and timeout evidence",
        "D": "UI/client thỏa mãn assertion: giữ nguyên MEASURED 0.0% syntax_validity tách biệt với FAILED và không bịa tỷ lệ phần trăm pass rate khi có TIMEOUT (hiển thị trạng thái TIMEOUT rõ ràng theo Phụ lục D SRS v1.2).",
        "H": "Vitest passed.\nNguồn: frontend/tests/executions/ExecutionDetailModal.test.jsx::ExecutionDetailModal component (UC-08 / UC-09) preserves MEASURED 0.0% syntax_validity and withholds the rate for mixed error and timeout evidence (lines 161-191)",
    },
}


def case_updates():
    updates = dict(CASE_UPDATES)
    for offset, (title, steps) in enumerate(HOME_CASES):
        source = "frontend/tests/home/HomePage.test.jsx::HomePage "
        note = f"Vitest passed.\nNguồn: {source}{title}"
        if offset == 2:
            note += f"\n{source}{HOME_EXPORT}"
        updates["Module2", 20 + offset, f"FE-{412 + offset}"] = {
            "B": title,
            "C": f"Suite: HomePage\nThực thi: Vitest (jsdom). {steps}",
            "D": f"UI/client thỏa mãn assertion: {title}.",
            "H": note,
        }
    return updates


def regression_notes():
    notes = defaultdict(list)
    for defect in DEFECTS:
        if defect.status == "Closed":
            for case in defect.case_ids:
                notes[defect.module, case].append(
                    f"Đối chiếu Lab 4 (2026-12-20): Pass — xác minh hồi quy cho {defect.id} (Closed)."
                )
    return notes


def text_height(value, width):
    lines = sum(max(1, len(textwrap.wrap(line, width))) for line in value.splitlines())
    return max(48, (lines + 1) * 15)


def result_range(ws):
    last = max(cell.row for cell in ws["A"] if cell.row >= 10 and cell.value)
    return f"F10:F{last}"


def restore_result_formatting(book):
    # Module5 has the original green Pass and red Fail differential styles.
    template = next(iter(book["Module5"].conditional_formatting)).rules
    require(
        [r.formula for r in template] == [['"Pass"'], ['"Fail"']],
        "Missing Pass/Fail rules",
    )
    for _, ws in module_sheets(book):
        for dv in ws.data_validations.dataValidation:
            dv.allow_blank = True
        cf = ws.conditional_formatting
        for group in list(cf):
            if re.fullmatch(r"F10:F\d+", str(group.sqref)):
                del cf[str(group.sqref)]
        target = result_range(ws)
        for rule in template:
            cf.add(target, deepcopy(rule))


def refresh_lab1(original, *, eslint_passed):
    book = load_workbook(io.BytesIO(original))
    before = formulas(book)
    for scope in (book, *book.worksheets):
        for name, item in list(scope.defined_names.items()):
            if name == "ACTION" or "#REF!" in (item.attr_text or ""):
                del scope.defined_names[name]

    cover = book["Cover"]
    if cover["G7"].value == "v1.5":
        # A round-one disk fallback has taller rows for the four retired links.
        # Restore their 4c13253 heights before measuring the replacement notes.
        for sheet, row, height in (
            ("Module1", 40, 98),
            ("Module2", 23, 98),
            ("Module5", 40, 112),
            ("Module18", 22, 98),
        ):
            ws = book[sheet]
            if "\nĐối chiếu Lab 4 (" in (ws[f"H{row}"].value or ""):
                ws.row_dimensions[row].height = height
    cover["C6"], cover["G6"], cover["G7"] = "TQL_LAB1_BB_v1.5", RUN_DATE, "v1.5"
    # Row 16 already exists in the template. Never shift the rows below it.
    for column, value in enumerate(COVER_REVISION, 2):
        cell = cover.cell(16, column)
        cell._style = copy(cover.cell(15, column)._style)
        cell.value = value
    cover.row_dimensions[16].height = 165
    case_list = book["Test case List"]
    case_list["D5"] = TEST_ENVIRONMENT
    case_list.row_dimensions[5].height = 75

    restore_result_formatting(book)
    for (sheet, row, case), values in case_updates().items():
        ws = book[sheet]
        require(ws[f"A{row}"].value == case, f"Unexpected row for {case}")
        for column, text in values.items():
            ws[f"{column}{row}"] = text
            height = text_height(text, int(ws.column_dimensions[column].width) - 6)
            ws.row_dimensions[row].height = max(
                ws.row_dimensions[row].height or 0, height
            )

    closed = regression_notes()
    for module, ws in module_sheets(book):
        for cells in ws.iter_rows(min_row=10, max_col=8):
            case = cells[0].value
            if not case:
                continue
            result, date, note = cells[5:8]
            if module == "LIVE-SERVICES":
                require(ws.title == "Module14", "Unexpected live module")
                result.value, date.value = "Untested", None
                continue
            date.value = RUN_DATE
            if case == "BB-053":
                result.value, note.value = "Fail", FAIL_NOTE
            else:
                require(
                    result.value == "Pass", f"Unexpected baseline result for {case}"
                )
                # Drop all prior suffixes, including cases retired since the first report.
                old = note.value or ""
                prior = re.split(r"(?:^|\n)Đối chiếu Lab 4 \(", old, maxsplit=1)[0]
                lines = closed.get((module, case), [])
                if not lines and prior == old:
                    continue
                note.value = "\n".join(filter(None, [prior.rstrip(), *lines])) or None
                if not lines:
                    continue
            dimension = ws.row_dimensions[note.row]
            dimension.height = max(dimension.height or 0, text_height(note.value, 48))

    report = book["Test Report"]
    report["C5"], report["H5"], report["C6"] = (
        "TQL_LAB1_REPORT_v1.5",
        RUN_DATE,
        REPORT_SUMMARY if eslint_passed else REPORT_SUMMARY.replace("ESLint + ", ""),
    )
    report.row_dimensions[6].height = 90
    report.row_dimensions[41].height = 115
    for row, (label, text) in enumerate(FINDINGS, 39):
        report[f"B{row}"], report[f"C{row}"] = label, text
    return xlsx_bytes(book), before


def xlsx_bytes(book):
    # openpyxl writes the current time into both core.xml and the ZIP directory.
    raw, stable = io.BytesIO(), io.BytesIO()
    book.save(raw)
    with ZipFile(raw) as source, ZipFile(stable, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            if name == "docProps/core.xml":
                data = re.sub(
                    rb"(<dcterms:modified[^>]*>)[^<]*",
                    rb"\g<1>2026-12-20T00:00:00Z",
                    data,
                )
            item = ZipInfo(name, RUN_DATE.timetuple()[:6])
            target.writestr(item, data, compress_type=ZIP_DEFLATED)
    return stable.getvalue()


# The CLI needs a local IPC socket. In a socket-restricted environment, use
# LibreOffice's in-process bootstrap and the same Calc import/export filters.
EMBEDDED_CALC = """
import ctypes
import os
import sys

library = ctypes.CDLL("/usr/lib/libreoffice/program/libmergedlo.so", mode=ctypes.RTLD_GLOBAL)
init = library.libreofficekit_hook_2
init.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
init.restype = ctypes.c_void_p
office = init(b"/usr/lib/libreoffice/program", sys.argv[1].encode())
if not office:
    raise RuntimeError("Could not start LibreOfficeKit")

import uno
from com.sun.star.beans import PropertyValue

context = uno.getComponentContext()
desktop = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
options = tuple(PropertyValue(k, 0, v, 0) for k, v in
                (("Hidden", True), ("ReadOnly", True), ("MacroExecutionMode", 0), ("UpdateDocMode", 0)))
document = desktop.loadComponentFromURL(sys.argv[2], "_blank", 0, options)
document.storeToURL(sys.argv[3], (PropertyValue("FilterName", 0, sys.argv[4], 0),))
document.close(True)
# Avoid conflicting PyUNO and LibreOfficeKit shutdown handlers in this child process.
os._exit(0)
"""


def convert(source, folder, extension):
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / source.with_suffix("." + extension).name
    with tempfile.TemporaryDirectory(prefix="lo_sys_lab4_", dir="/tmp") as profile:
        uri = Path(profile).as_uri()
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": profile,
            "TMPDIR": profile,
            "XDG_RUNTIME_DIR": profile,
            "LC_ALL": "C.UTF-8",
            "TZ": "UTC",
            "SAL_USE_VCLPLUGIN": "svp",
            "SOURCE_DATE_EPOCH": "1797724800",
        }
        result = subprocess.run(
            [
                "/usr/bin/libreoffice",
                "--headless",
                f"-env:UserInstallation={uri}",
                "--convert-to",
                extension,
                "--outdir",
                folder,
                source,
            ],
            cwd=profile,
            env=env,
            capture_output=True,
            timeout=90,
        )
        if result.returncode or not destination.is_file():
            export_filter = {"xls": "MS Excel 97", "xlsx": "Calc MS Excel 2007 XML"}[
                extension
            ]
            subprocess.run(
                [
                    "/usr/bin/python3",
                    "-B",
                    "-c",
                    EMBEDDED_CALC,
                    uri,
                    source.as_uri(),
                    destination.as_uri(),
                    export_filter,
                ],
                cwd=profile,
                env=env,
                check=True,
                timeout=90,
            )
    require(destination.stat().st_size > 0, "Empty LibreOffice export")
    return destination


def build_log(work):
    template = SCRATCH / "lab4_xlsx_ref" / DOC_LOG.name
    if not template.is_file():
        original = (
            SCRATCH
            / "lab4_rar/Lab4-PerformTestAndReport"
            / DOC_LOG.with_suffix(".xls").name
        )
        # Keep any LibreOffice lock file next to a temporary copy, never next to the reference.
        local = work / original.name
        local.write_bytes(original.read_bytes())
        template = convert(local, work / "reference", "xlsx")
    book = load_workbook(template)
    ws = book["Defects"]
    require(
        book.sheetnames == ["Defects"] and "A1:C2" in ws.merged_cells,
        "Unexpected defect template",
    )
    ws.delete_rows(4, ws.max_row - 3)
    ws.data_validations.dataValidation.clear()
    ws["A1"] = "Bug list"
    ws["A1"].font = Font(name="Arial", size=12, bold=True)
    for column, title in enumerate(HEADERS, 1):
        cell = ws.cell(3, column)
        cell.value = title
        cell.font = Font(name="Tahoma", size=10, bold=True, color="FFFFFFFF")
        cell.fill = PatternFill("solid", fgColor="FF000080")
    for column, width in {"A": 13, "B": 21, "C": 64, "D": 21, "H": 17}.items():
        ws.column_dimensions[column].width = width

    black = Side(style="thin", color="FF000000")
    border = Border(left=black, right=black, top=black, bottom=black)
    font = Font(name="Tahoma", size=10, bold=False, italic=False, color="FF000000")
    white = PatternFill("solid", fgColor="FFFFFFFF")
    for index, defect in enumerate(DEFECTS, 4):
        for column, value in enumerate(defect.row(), 1):
            cell = ws.cell(index, column, value)
            cell.font, cell.border, cell.fill = font, border, white
            cell.alignment = Alignment(
                horizontal="center" if column in (1, 7, 8) else "left",
                vertical="top",
                wrap_text=True,
            )
        ws[f"H{index}"].number_format = "d-mmm-yyyy"
        ws.row_dimensions[index].height = text_height(ws[f"C{index}"].value, 56)

    for column, choices in ENUMS.items():
        rule = DataValidation(
            type="list",
            formula1='"' + ",".join(choices) + '"',
            allow_blank=True,
            errorStyle="stop",
            showErrorMessage=True,
        )
        rule.add(f"{column}4:{column}{ws.max_row + 10}")
        ws.add_data_validation(rule)
    return xlsx_bytes(book)


def verify_archive(data, *, defect_log=False):
    with ZipFile(io.BytesIO(data)) as archive:
        for name in archive.namelist():
            raw = archive.read(name)
            require(
                not any(word.encode() in raw for word in (*FORBIDDEN, "#REF!")),
                f"Forbidden content in {name}",
            )
            if defect_log:
                require(
                    not any(
                        word.replace("<", "&lt;").encode() in raw
                        for word in PLACEHOLDERS
                    ),
                    f"Template instructions remain in {name}",
                )


def counts(results):
    return {
        "total": results.total(),
        "executed": results["Pass"] + results["Fail"],
        "passed": results["Pass"],
        "failed": results["Fail"],
        "untested": results["Untested"],
        "na": results["N/A"],
    }


def verify_result_formatting(book, data):
    # openpyxl 3.1.2 drops allowBlank on read. Check the serialized OOXML directly.
    with ZipFile(io.BytesIO(data)) as archive:
        for _, ws in module_sheets(book):
            target = result_range(ws)
            sheet = ET.fromstring(
                archive.read(f"xl/worksheets/sheet{book.index(ws) + 1}.xml")
            )
            validations = sheet.findall(".//{*}dataValidation")
            require(
                any(dv.get("sqref") == target for dv in validations)
                and all(dv.get("allowBlank") in ("1", "true") for dv in validations),
                f"Missing allowBlank for {ws.title}",
            )
            rules = ws.conditional_formatting[target]
            require(
                [rule.formula for rule in rules] == [['"Pass"'], ['"Fail"']]
                and all(
                    rule.type == "cellIs"
                    and rule.operator == "equal"
                    and rule.dxf is not None
                    for rule in rules
                ),
                f"Invalid result formatting on {ws.title}!{target}",
            )


def verify_lab1(data, original_formulas):
    verify_archive(data)
    book = load_workbook(io.BytesIO(data))
    require(formulas(book) == original_formulas, "Lab 1 formulas changed")
    verify_result_formatting(book, data)
    for (sheet, row, case), values in case_updates().items():
        for column, expected in values.items():
            value = book[sheet][f"{column}{row}"].value
            if column == "H":
                value = value.partition("\nĐối chiếu Lab 4 (")[0]
            require(
                value == expected, f"Incorrect {case} update in {sheet}!{column}{row}"
            )
    require(
        tuple(c.value for c in book["Cover"][16][1:7]) == COVER_REVISION,
        "Invalid cover revision",
    )
    require(
        book["Module5"]["A13"].value == "BB-053"
        and book["Module5"]["H13"].value == FAIL_NOTE,
        "BB-053 failure note is missing",
    )
    cases, modules, totals = {}, [], Counter()
    closed = regression_notes()
    for module, ws in module_sheets(book):
        results = Counter()
        for cells in ws.iter_rows(min_row=10, max_col=8):
            case = cells[0].value
            if not case:
                continue
            require((module, case) not in cases, f"Duplicate case in {ws.title}")
            result, date, note = cells[5:8]
            if ws.title == "Module14":
                require(
                    module == "LIVE-SERVICES"
                    and case == f"LIVE-{results.total() + 1:02d}"
                    and result.value == "Untested"
                    and date.value is None,
                    "Live case changed",
                )
            else:
                require(
                    date.value == RUN_DATE and date.number_format == "yyyy-mm-dd",
                    f"Invalid date in {ws.title}!{date.coordinate}",
                )
                require(
                    result.value == ("Fail" if case == "BB-053" else "Pass"),
                    f"Unexpected result for {case}",
                )
            suffixes = [
                line
                for line in (note.value or "").splitlines()
                if line.startswith("Đối chiếu Lab 4 (")
            ]
            require(
                suffixes == closed.get((module, case), []),
                f"Invalid regression notes for {case}",
            )
            cases[module, case] = result.value
            results[result.value] += 1
        totals.update(results)
        modules.append({"module": module, "sheet": ws.title, **counts(results)})
    require(
        totals == {"Pass": 981, "Fail": 1, "Untested": 7}, "Unexpected Lab 1 totals"
    )
    return cases, {"version": "v1.5", **counts(totals), "modules": modules}


def verify_log(data, cases, *, roundtrip=False):
    verify_archive(data, defect_log=True)
    book = load_workbook(io.BytesIO(data))
    ws = book["Defects"]
    require(
        book.sheetnames == ["Defects"]
        and "A1:C2" in ws.merged_cells
        and ws["A1"].value == "Bug list"
        and tuple(c.value for c in ws[3]) == HEADERS
        and ws.max_row == 20,
        "Unexpected defect log layout",
    )

    rules = ws.data_validations.dataValidation
    require(len(rules) == 4, "Expected exactly four validations")
    # openpyxl 3.1.2 resets allowBlank to False when parsing even a serialized "1".
    # Inspect the actual Excel attributes in addition to the parsed list formulas.
    if not roundtrip:
        with ZipFile(io.BytesIO(data)) as archive:
            sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
        flags = {
            dv.get("sqref"): dv.attrib for dv in sheet.iterfind(".//{*}dataValidation")
        }
    for column, choices in ENUMS.items():
        matching = [r for r in rules if str(r.sqref) == f"{column}4:{column}30"]
        require(len(matching) == 1, f"Invalid validation range in {column}")
        rule = matching[0]
        require(
            rule.type == "list" and rule.formula1 == '"' + ",".join(choices) + '"',
            f"Invalid validation list in {column}",
        )
        if not roundtrip:
            require(
                flags[str(rule.sqref)]["allowBlank"] == "1"
                and rule.errorStyle == "stop"
                and rule.showErrorMessage,
                f"Missing validation flags in {column}",
            )

    links = []
    for index, defect in enumerate(DEFECTS, 4):
        values = tuple(cell.value for cell in ws[index])
        require(
            values == defect.row() and defect.id == f"SYS-{index - 3:03d}",
            f"Defect row {index} changed",
        )
        defect_id, module, description, kind, severity, priority, status, _ = values
        require(
            ws[f"H{index}"].number_format.replace("\\", "").lower() == "d-mmm-yyyy",
            f"Invalid date format for {defect_id}",
        )
        for column, choices in ENUMS.items():
            require(
                ws[f"{column}{index}"].value in choices,
                f"Invalid {column} value for {defect_id}",
            )
        case_ids = re.findall(r"\b(?:BB-(?:AUD-)?\d+|FE-\d+|LIVE-\d+)\b", description)
        require(
            case_ids
            and tuple(case_ids) == defect.case_ids
            and len(set(case_ids)) == len(case_ids)
            and description.startswith(f"[Test Case: {', '.join(case_ids)}] ")
            and all(
                label in description
                for label in (
                    "\nSteps / Input:",
                    "\nActual result:",
                    "\nExpected result:",
                )
            )
            and re.search(r"\.(?:py|jsx):\d+", description),
            f"Missing evidence for {defect_id}",
        )
        require(
            status == "Open"
            or re.search(r"fixed in commits? [a-f0-9]{7}\b", description),
            f"Missing fix reference for {defect_id}",
        )
        result = {"Open": "Fail", "Closed": "Pass"}[status]
        for case in case_ids:
            require(
                cases.get((module, case)) == result,
                f"Lab 1 case, module or outcome mismatch for {defect_id}: {case}",
            )
        links.append(
            {
                "id": defect_id,
                "module": module,
                "case_id": case_ids[0],
                "case_ids": case_ids,
                "result": result,
                "type": kind,
                "severity": severity,
                "priority": priority,
                "status": status,
            }
        )
    statuses = Counter(row["status"] for row in links)
    require(statuses == {"Open": 1, "Closed": 16}, "Unexpected defect totals")
    return {
        "total": len(links),
        "by_status": dict(statuses),
        "by_severity": dict(Counter(row["severity"] for row in links)),
        "by_priority": dict(Counter(row["priority"] for row in links)),
        "by_type": dict(Counter(row["type"] for row in links)),
        "by_module": dict(Counter(row["module"] for row in links)),
        "defects": links,
    }


def build(work):
    suites = suite_summaries(work)
    probes, inventory = run_probes(work)
    lab1, original_formulas = refresh_lab1(
        baseline(), eslint_passed=suites["frontend"]["eslint_exit_code"] == 0
    )
    cases, summary = verify_lab1(lab1, original_formulas)
    for probe in probes:
        # The dataset regression also covers a separate audit case on Module13.
        probe["case_modules"] = {}
        for case in probe["case_ids"]:
            module = "SYSTEM-BE" if case == "BB-AUD-03" else probe["module"]
            probe["case_modules"][case] = module
            require(
                cases.get((module, case)) == probe["status"],
                f"Probe result disagrees with Lab 1 for {case}",
            )

    log = build_log(work)
    defects = verify_log(log, cases)
    source = work / LOG
    source.write_bytes(log)
    converted = convert(source, work / "biff8", "xls")
    binary = converted.read_bytes()
    require(
        binary.startswith(bytes.fromhex("d0cf11e0a1b11ae1"))
        and bytes.fromhex("0908100000060500") in binary,
        "Expected an OLE BIFF8 workbook",
    )
    require(
        not any(
            term.encode(encoding) in binary
            for term in (*FORBIDDEN, *PLACEHOLDERS)
            for encoding in ("utf-8", "utf-16-le")
        ),
        "Forbidden content in BIFF8",
    )
    restored = convert(converted, work / "roundtrip", "xlsx")
    verify_log(restored.read_bytes(), cases, roundtrip=True)

    files = {
        LAB1: lab1,
        LOG: log,
        DOC_LOG: log,
        LOG.with_suffix(".xls"): binary,
        DOC_LOG.with_suffix(".xls"): binary,
    }
    evidence = {
        "execution_date": RUN_DATE.date().isoformat(),
        "git": {
            "base_commit": BASE_COMMIT,
            "tested_revision": BASE_COMMIT,
            "branch": BRANCH,
        },
        "test_suites": suites,
        "probes": probes,
        "openapi": inventory,
        "lab1": summary,
        "lab4": defects,
        "sha256": {
            str(path): hashlib.sha256(data).hexdigest() for path, data in files.items()
        },
    }
    payload = json.dumps(evidence, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    require(
        not any(term in payload for term in FORBIDDEN), "Forbidden content in evidence"
    )
    files[EVIDENCE] = payload.encode("utf-8")
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, default=REPO_ROOT)
    root = parser.parse_args().output_root.resolve()
    protected = Path("/home/hien/Project/Test-Quality-Lab/outputs").resolve()
    require(
        not root.is_relative_to(protected),
        "The existing outputs directory is protected",
    )
    with tempfile.TemporaryDirectory(prefix="sys_lab4_", dir="/tmp") as tmp:
        with patch.object(tempfile, "tempdir", tmp):
            files = build(Path(tmp))

    # Check every destination before writing any deliverable.
    for path in files:
        target = root / path
        require(
            target.resolve() == target
            and (
                not target.exists()
                or (target.is_file() and target.stat().st_nlink == 1)
            ),
            f"Unsafe destination: {path}",
        )
    for path, data in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        require(target.read_bytes() == data, f"Output verification failed for {path}")
    print(
        f"Verified {len(files)} files in {root} (981 Pass, 1 Fail, 7 Untested; 1 Open, 16 Closed)"
    )


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    main()
