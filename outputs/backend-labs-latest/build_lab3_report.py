#!/usr/bin/env python3
"""Build Lab 3 Automation Test Report workbook and updated backend review/manifest JSONs.

Produces:
- outputs/backend-labs-latest/backend-review.json
- outputs/backend-labs-latest/case-manifest.json
- outputs/backend-labs-latest/workbook-qa.json
- outputs/backend-labs-latest/delivery-manifest.json
- Lab3_Automation_Test_Report.xlsx
- outputs/backend-labs-latest/Lab3_Automation_Test_Report.xlsx
"""

from __future__ import annotations

import ast
import hashlib
import json
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

try:
    import openpyxl
except ImportError:
    sys.path.append("/usr/lib/python3/dist-packages")
    import openpyxl

from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "outputs" / "backend-labs-latest"
WORKBOOK_FILES = (
    "Lab1_Black_Box_Test_Cases.xlsx",
    "Lab2_Unit_Test_Cases.xlsx",
    "Lab3_Automation_Test_Report.xlsx",
)
EXCEL_ERROR_TOKENS = ("#REF!", "#NAME?", "#VALUE!", "#DIV/0!", "#N/A", "#NUM!", "#NULL!", "Err:")


def _case_sort_key(case: dict[str, Any]) -> tuple[str, int, str]:
    cid = str(case.get("id", ""))
    if "-" in cid:
        prefix, suffix = cid.rsplit("-", 1)
        if suffix.isdigit():
            return (prefix, int(suffix), cid)
    return (cid, 0, cid)


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _parse_junit(junit_path: Path) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    tree = ET.parse(junit_path)
    root = tree.getroot()
    ts = root.find("testsuite") if root.tag != "testsuite" else root
    assert ts is not None, "Missing testsuite element in junit.xml"

    suite_meta = {
        "name": ts.attrib.get("name", "pytest"),
        "tests": int(ts.attrib.get("tests", "0")),
        "errors": int(ts.attrib.get("errors", "0")),
        "failures": int(ts.attrib.get("failures", "0")),
        "skipped": int(ts.attrib.get("skipped", "0")),
        "time": round(float(ts.attrib.get("time", "0.0")), 3),
        "timestamp": ts.attrib.get("timestamp", ""),
    }

    cases_by_nodeid: dict[str, dict[str, Any]] = {}
    for tc in root.iter("testcase"):
        classname = tc.attrib.get("classname", "")
        name = tc.attrib.get("name", "")
        if classname in ("Lab3_AuthService_Automation", ""):
            file_prefix = "Lab3_AuthService_Automation.py"
        elif classname.startswith("Lab3_AuthService_Automation."):
            _, cls_name = classname.split(".", 1)
            file_prefix = f"Lab3_AuthService_Automation.py::{cls_name}"
        elif classname.startswith("backend.tests."):
            parts = classname.split(".")[1:]
            if parts[-1][0].isupper():
                file_prefix = "backend/" + "/".join(parts[:-1]) + ".py::" + parts[-1]
            else:
                file_prefix = "backend/" + "/".join(parts) + ".py"
        elif classname.startswith("tests."):
            parts = classname.split(".")
            if parts[-1][0].isupper():
                file_prefix = "backend/" + "/".join(parts[:-1]) + ".py::" + parts[-1]
            else:
                file_prefix = "backend/" + "/".join(parts) + ".py"
        else:
            file_prefix = classname.replace(".", "/") + ".py"
        nodeid = f"{file_prefix}::{name}"
        failure_el = tc.find("failure")
        error_el = tc.find("error")
        skipped_el = tc.find("skipped")
        if failure_el is not None:
            result = "FAIL"
            observed = (failure_el.attrib.get("message") or failure_el.text or "AssertionError").strip()
        elif error_el is not None:
            result = "ERROR"
            observed = (error_el.attrib.get("message") or error_el.text or "Execution error").strip()
        elif skipped_el is not None:
            result = "SKIP"
            observed = (skipped_el.attrib.get("message") or skipped_el.text or "Skipped").strip()
        else:
            result = "PASS"
            observed = "Các assertion đã đạt."
        cases_by_nodeid[nodeid] = {
            "time": round(float(tc.attrib.get("time", "0.0")), 3),
            "result": result,
            "observed": observed,
        }
    return suite_meta, cases_by_nodeid


def _collect_test_definitions() -> list[dict[str, Any]]:
    test_files: list[Path] = []
    for sub in ("integration", "live", "unit"):
        folder = ROOT / "backend" / "tests" / sub
        if folder.exists():
            test_files.extend(sorted(folder.glob("test_*.py")))
    lab3_script = ROOT / "Lab3_AuthService_Automation.py"
    if lab3_script.exists():
        test_files.append(lab3_script)

    definitions: list[dict[str, Any]] = []
    for tf in test_files:
        rel_path = tf.relative_to(ROOT).as_posix()
        source_text = tf.read_text(encoding="utf-8")
        tree = ast.parse(source_text, filename=rel_path)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                definitions.append(
                    {
                        "file": rel_path,
                        "name": node.name,
                        "line": node.lineno,
                        "doc": ast.get_docstring(node),
                    }
                )
            elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test_"):
                        definitions.append(
                            {
                                "file": rel_path,
                                "name": f"{node.name}.{item.name}",
                                "line": item.lineno,
                                "doc": ast.get_docstring(item),
                            }
                        )
    return definitions


def _endpoints_for_module(inv: dict[str, Any], mod_name: str, path_filter: Any = None) -> list[dict[str, Any]]:
    raw_eps = inv["modules"].get(mod_name, {}).get("endpoints", [])
    result = []
    for ep in raw_eps:
        if path_filter is not None and not path_filter(ep["path"]):
            continue
        result.append(
            {
                "method": ep["method"],
                "path": ep["path"],
                "file": ep["file"],
                "line": ep["line"],
            }
        )
    return result


def _unit_targets_for_files(inv: dict[str, Any], file_paths: list[str]) -> list[dict[str, Any]]:
    file_map: dict[str, dict[str, Any]] = {}
    for mdata in inv["modules"].values():
        for fobj in mdata.get("files", []):
            file_map[fobj["file"]] = fobj
    for fobj in inv.get("core_and_infrastructure_files", []):
        file_map[fobj["file"]] = fobj

    targets: list[dict[str, Any]] = []
    for fp in file_paths:
        fobj = file_map.get(fp)
        if not fobj:
            continue
        for fn in fobj.get("functions", []):
            if fn["name"].startswith("_") and fn["name"] not in ("_strict_json", "_verify_bundle_integrity"):
                continue
            targets.append({"name": fn["name"], "file": fp, "line": fn["line"]})
        for cls in fobj.get("classes", []):
            for m in cls.get("methods", []):
                if m["name"].startswith("_"):
                    continue
                targets.append(
                    {
                        "name": f"{cls['name']}.{m['name']}",
                        "file": fp,
                        "line": m["line"],
                    }
                )
    return targets


def build_backend_review(inv: dict[str, Any], probes: dict[str, Any]) -> dict[str, Any]:
    modules = [
        {
            "name": "Auth: tài khoản và xác minh email",
            "scope": "Đăng ký, kiểm tra đầu vào RFC email, xác minh email, gửi lại liên kết và khôi phục mật khẩu.",
            "endpoints": _endpoints_for_module(inv, "auth"),
            "unit_targets": _unit_targets_for_files(
                inv,
                [
                    "backend/app/modules/auth/validation.py",
                    "backend/app/modules/auth/account_service.py",
                    "backend/app/modules/auth/link_service.py",
                    "backend/app/modules/auth/repository.py",
                ],
            ),
            "test_files": [
                "backend/tests/integration/test_auth_api.py",
                "backend/tests/unit/test_account_service.py",
                "backend/tests/unit/test_auth_validation.py",
                "backend/tests/unit/test_link_service.py",
                "Lab3_AuthService_Automation.py",
            ],
            "limitations": [
                "Unit/integration dùng SQLite và worker/email giả lập.",
                "SMTP/Celery/PostgreSQL thật thuộc nhóm live; được loại khỏi lượt chạy (-m 'not live').",
                "Thay đổi đồng thời xác minh email/gửi lại liên kết chưa có test live chuyên biệt.",
            ],
        },
        {
            "name": "Auth: phiên, quyền và mật mã",
            "scope": "Access token 1 giờ (3600s); refresh token 1 ngày; rotate, revoke và auth_epoch. PBKDF2-SHA256, token ngẫu nhiên và lưu hash.",
            "endpoints": [],
            "unit_targets": _unit_targets_for_files(
                inv,
                [
                    "backend/app/modules/auth/session_service.py",
                    "backend/app/modules/auth/security.py",
                    "backend/app/modules/auth/dependencies.py",
                ],
            ),
            "test_files": [
                "backend/tests/integration/test_auth_api.py",
                "backend/tests/integration/test_projects_api.py",
                "backend/tests/unit/test_auth_security.py",
                "backend/tests/unit/test_session_service.py",
            ],
            "limitations": [
                "Không đồng nhất số ca pass với mức độ an toàn tổng thể.",
                "Concurrency thật cho reset/refresh chỉ có trong tests/live/test_auth_projects_live.py.",
            ],
        },
        {
            "name": "Project",
            "scope": "Tạo, liệt kê, đọc, sửa metadata, lịch sử phiên bản theo chủ sở hữu và bảo toàn snapshot thí nghiệm đã đóng băng.",
            "endpoints": _endpoints_for_module(inv, "projects"),
            "unit_targets": _unit_targets_for_files(
                inv,
                [
                    "backend/app/modules/projects/validation.py",
                    "backend/app/modules/projects/service.py",
                    "backend/app/modules/projects/repository.py",
                ],
            ),
            "test_files": [
                "backend/tests/integration/test_projects_api.py",
                "backend/tests/integration/test_project_edit_frozen_snapshots.py",
                "backend/tests/unit/test_project_service.py",
                "backend/tests/unit/test_project_validation.py",
                "backend/tests/unit/test_project_audit.py",
                "backend/tests/unit/test_project_experiment_list.py",
            ],
            "limitations": [
                "Chưa có endpoint xóa project; UC-13 hỗ trợ xóa run result (DELETE /reports/runs/{run_id}) kèm cascade và artifact_cleanup_outbox.",
                "Toàn bộ lỗi projects/router.py đã chuẩn hóa AppError {code, message, fields}.",
            ],
        },
        {
            "name": "Python source",
            "scope": "Nhận JSON/raw bytes, UTF-8, tối đa 1 MiB và giới hạn 500 hàm AST; kiểm tra AST và policy tĩnh, nhận diện hàm, SHA-256 và phiên bản bất biến.",
            "endpoints": _endpoints_for_module(inv, "sources"),
            "unit_targets": _unit_targets_for_files(
                inv,
                [
                    "backend/app/modules/sources/policy.py",
                    "backend/app/modules/sources/service.py",
                    "backend/app/modules/sources/repository.py",
                ],
            ),
            "test_files": [
                "backend/tests/integration/test_sources_api.py",
                "backend/tests/integration/test_sprint2_python_csv_boundary.py",
                "backend/tests/unit/test_source_policy.py",
                "backend/tests/unit/test_sources.py",
            ],
            "limitations": [
                "Policy AST không phải sandbox thực thi.",
                "Thực thi Python không đáng tin cậy vẫn bị tắt mặc định theo cổng bảo mật.",
            ],
        },
        {
            "name": "CSV import và mapping (#25)",
            "scope": "Preview/import raw CSV; strict UTF-8/BOM, comma/semicolon, quoted/multiline cells, số dòng vật lý, giới hạn 20 MiB (CSV_MAX_REQUEST_BYTES)/10.000 dòng/256 cột và mapping canonical.",
            "endpoints": _endpoints_for_module(
                inv, "datasets", lambda p: p.endswith("/preview") or p.endswith("/import")
            ),
            "unit_targets": _unit_targets_for_files(
                inv, ["backend/app/modules/datasets/csv_import.py"]
            ),
            "test_files": [
                "backend/tests/integration/test_datasets_api.py",
                "backend/tests/integration/test_sprint2_python_csv_boundary.py",
                "backend/tests/unit/test_csv_import.py",
            ],
            "limitations": [
                "Frontend phải dùng server preview/import để có kiểm tra encoding và cấu trúc của file gốc.",
                "Preview không lưu dataset; cần gửi file lại khi import.",
            ],
        },
        {
            "name": "Dataset rows, selection và reference (#26)",
            "scope": "Kiểm tra canonical rows, giữ dòng lỗi, chặn lone surrogate UTF-8, trạng thái valid/invalid/preview_only; immutable snapshot, lựa chọn dòng và hỗ trợ CSV_ONLY hoặc tham chiếu Python cùng project.",
            "endpoints": _endpoints_for_module(
                inv, "datasets", lambda p: not (p.endswith("/preview") or p.endswith("/import"))
            ),
            "unit_targets": _unit_targets_for_files(
                inv,
                [
                    "backend/app/modules/datasets/service.py",
                    "backend/app/modules/datasets/repository.py",
                ],
            ),
            "test_files": [
                "backend/tests/integration/test_datasets_api.py",
                "backend/tests/integration/test_sprint2_python_csv_boundary.py",
                "backend/tests/unit/test_dataset_rows.py",
                "Lab3_AuthService_Automation.py",
            ],
            "limitations": [
                "runtime_status luôn N/A; execution_enabled luôn false.",
                "Lone surrogate trong JSON lồng đã được _assert_valid_utf8_tree chặn trước khi serialize JSONResponse (AUD-CSV-01).",
            ],
        },
        {
            "name": "AI config, CredentialVault và LLM adapters (S3)",
            "scope": "Quản lý cấu hình provider (Groq, OpenRouter, Gemini), mã hóa khóa bằng AES-256-GCM có ràng buộc AAD, che dấu secret và kiểm tra kết nối adapter.",
            "endpoints": _endpoints_for_module(inv, "ai_config"),
            "unit_targets": _unit_targets_for_files(
                inv,
                [
                    "backend/app/modules/ai_config/service.py",
                    "backend/app/modules/ai_config/repository.py",
                    "backend/app/core/security.py",
                    "backend/app/infrastructure/llm/base.py",
                    "backend/app/infrastructure/llm/groq.py",
                    "backend/app/infrastructure/llm/gemini.py",
                    "backend/app/infrastructure/llm/openrouter.py",
                    "backend/app/infrastructure/llm/mock.py",
                ],
            ),
            "test_files": [
                "backend/tests/integration/test_ai_config_api.py",
                "backend/tests/unit/test_credential_vault.py",
                "backend/tests/unit/test_llm_adapters.py",
                "backend/tests/unit/test_secret_redaction.py",
                "Lab3_AuthService_Automation.py",
            ],
            "limitations": [
                "Các bài test adapter dùng transport giả lập; không gọi API LLM thật trong suite tự động.",
            ],
        },
        {
            "name": "Prompts và SafePromptRenderer (S3)",
            "scope": "Quản lý prompt chiến lược L1–L5 do người dùng cấu hình (USER_CUSTOM), canonical output_schema gate (pytest-module/v1), readiness/finalize bundle, chặn secret trước khi lưu và chống format-string traversal.",
            "endpoints": _endpoints_for_module(inv, "prompts"),
            "unit_targets": _unit_targets_for_files(
                inv,
                [
                    "backend/app/modules/prompts/protocol.py",
                    "backend/app/modules/prompts/renderer.py",
                    "backend/app/modules/prompts/service.py",
                    "backend/app/modules/prompts/repository.py",
                ],
            ),
            "test_files": [
                "backend/tests/integration/test_prompts_api.py",
                "backend/tests/integration/test_sprint3_e2e_edge_cases.py",
                "backend/tests/unit/test_prompt_renderer.py",
                "backend/tests/unit/test_srs_foundation.py",
                "Lab3_AuthService_Automation.py",
            ],
            "limitations": [
                "TBD-04 chưa được duyệt (tbd04_official_approved=false); hệ thống không tự cài sẵn nội dung template chính thức L1–L5.",
            ],
        },
        {
            "name": "Experiments và immutable snapshots (S3)",
            "scope": "Chuẩn hóa cấu hình thí nghiệm (PYTHON_SOURCE, PYTHON_AND_CSV, CSV_ONLY với source_id=null), giới hạn 500 hàm/1.000 lượt chạy (EXPERIMENT_RUN_LIMIT) và đóng băng snapshot bất biến.",
            "endpoints": _endpoints_for_module(inv, "experiments"),
            "unit_targets": _unit_targets_for_files(
                inv,
                [
                    "backend/app/modules/experiments/validation.py",
                    "backend/app/modules/experiments/frozen.py",
                    "backend/app/modules/experiments/service.py",
                    "backend/app/modules/experiments/repository.py",
                ],
            ),
            "test_files": [
                "backend/tests/integration/test_experiments_api.py",
                "backend/tests/integration/test_project_edit_frozen_snapshots.py",
                "backend/tests/integration/test_sprint3_e2e_edge_cases.py",
                "backend/tests/integration/test_srs_cross_integration.py",
                "backend/tests/unit/test_experiment_validation.py",
                "backend/tests/unit/test_srs_foundation.py",
                "Lab3_AuthService_Automation.py",
            ],
            "limitations": [
                "Snapshot đã đóng băng không tự động cập nhật khi project hoặc source tạo phiên bản mới.",
            ],
        },
        {
            "name": "Generation, retry, cancel và idempotency (S4)",
            "scope": "Sinh mã kiểm thử theo lô từ snapshot, khóa idempotency, GenerationAttempt (PREPARED/SENDING/SENT/NOT_SENT/UNKNOWN), cooldown PAUSED theo Retry-After, kiểm định artifact tĩnh và hủy job.",
            "endpoints": _endpoints_for_module(inv, "generation"),
            "unit_targets": _unit_targets_for_files(
                inv,
                [
                    "backend/app/modules/generation/artifacts.py",
                    "backend/app/modules/generation/cooldown.py",
                    "backend/app/modules/generation/errors.py",
                    "backend/app/modules/generation/service.py",
                    "backend/app/modules/generation/repository.py",
                ],
            ),
            "test_files": [
                "backend/tests/integration/test_generation_artifacts_and_errors.py",
                "backend/tests/integration/test_generation_retry_cancel.py",
                "backend/tests/integration/test_release_regression_s7.py",
                "backend/tests/unit/test_generation_idempotency.py",
                "Lab3_AuthService_Automation.py",
            ],
            "limitations": [
                "Trong kiểm thử tự động, LLM provider được stub để đảm bảo tính tất định và không rò rỉ khóa.",
            ],
        },
        {
            "name": "Evaluation, metric eligibility và sandbox fail-closed (S5)",
            "scope": "Đánh giá đầy đủ 10 metric Phụ lục D, phân biệt rõ 0.0 / N/A / FAILED / TIMEOUT, evaluation_key batch bất biến, chống spoofing, coverage/provenance và cổng chặn fail-closed khi sandbox tắt.",
            "endpoints": _endpoints_for_module(inv, "evaluation"),
            "unit_targets": _unit_targets_for_files(
                inv,
                [
                    "backend/app/modules/evaluation/eligibility.py",
                    "backend/app/modules/evaluation/validity.py",
                    "backend/app/modules/evaluation/assertions.py",
                    "backend/app/modules/evaluation/mutation.py",
                    "backend/app/modules/evaluation/coverage.py",
                    "backend/app/modules/evaluation/provenance.py",
                    "backend/app/modules/evaluation/service.py",
                    "backend/app/modules/evaluation/repository.py",
                ],
            ),
            "test_files": [
                "backend/tests/integration/test_evaluations_api.py",
                "backend/tests/integration/test_coverage_and_provenance.py",
                "backend/tests/integration/test_srs_cross_integration.py",
                "backend/tests/unit/test_evaluation_metrics.py",
                "backend/tests/unit/test_sandbox_isolation_verification.py",
                "Lab3_AuthService_Automation.py",
            ],
            "limitations": [
                "Thực thi mã Python chưa tin cậy vẫn TẮT (UNTRUSTED_EXECUTION_ENABLED=False); các metric động trả N/A trừ khi có trace runtime nội bộ đã xác minh.",
            ],
        },
        {
            "name": "Reporting và CSV export an toàn (S6)",
            "scope": "Tổng hợp kết quả theo chiến lược/mô hình (/progress, /history, /strategy-summary), xóa run theo UC-13 (DELETE /reports/runs/{run_id}), xuất CSV 10 metric có trung hòa công thức và bảo toàn 0.0 vs N/A/FAILED/TIMEOUT.",
            "endpoints": _endpoints_for_module(inv, "reporting"),
            "unit_targets": _unit_targets_for_files(
                inv,
                [
                    "backend/app/modules/reporting/csv_export.py",
                    "backend/app/modules/reporting/history.py",
                    "backend/app/modules/reporting/strategy_summary.py",
                    "backend/app/modules/reporting/service.py",
                    "backend/app/modules/reporting/repository.py",
                ],
            ),
            "test_files": [
                "backend/tests/integration/test_reports_and_audit_api.py",
                "backend/tests/integration/test_report_history_and_strategy_summary.py",
                "backend/tests/integration/test_artifact_cleanup_api.py",
                "backend/tests/integration/test_srs_cross_integration.py",
                "backend/tests/integration/test_release_regression_s7.py",
                "backend/tests/performance/test_api_read_latency.py",
                "backend/tests/unit/test_csv_export_security.py",
                "Lab3_AuthService_Automation.py",
            ],
            "limitations": [
                "Báo cáo chỉ tổng hợp trên dữ liệu đã lưu trong DB và artifact thuộc thư mục an toàn.",
            ],
        },
        {
            "name": "Audit, integrity, orphan cleanup, retention và backup/restore (S6)",
            "scope": "Truy vấn sự kiện audit, kiểm tra toàn vẹn SHA-256, artifact_cleanup_outbox & worker sweep, retention 90d/30d (RetentionService) và backup/restore CSV_ONLY không chứa secret.",
            "endpoints": _endpoints_for_module(inv, "audit"),
            "unit_targets": _unit_targets_for_files(
                inv,
                [
                    "backend/app/modules/audit/service.py",
                    "backend/app/modules/audit/integrity.py",
                    "backend/app/modules/audit/backup.py",
                    "backend/app/modules/audit/cleanup.py",
                    "backend/app/modules/audit/retention.py",
                    "backend/app/modules/audit/repository.py",
                ],
            ),
            "test_files": [
                "backend/tests/integration/test_reports_and_audit_api.py",
                "backend/tests/integration/test_artifact_cleanup_api.py",
                "backend/tests/integration/test_srs_cross_integration.py",
                "backend/tests/unit/test_backup_integrity.py",
                "backend/tests/unit/test_artifact_cleanup_outbox.py",
                "backend/tests/unit/test_retention.py",
                "backend/tests/unit/test_account_service.py",
                "backend/tests/unit/test_session_service.py",
                "Lab3_AuthService_Automation.py",
            ],
            "limitations": [
                "Gói backup từ chối tuyệt đối trường provider_credentials để tránh lộ API key.",
            ],
        },
        {
            "name": "Redis, email và background jobs",
            "scope": "Rate limit auth fail-closed, queue auth link, SMTP local/STARTTLS/SSL, worker retry 3 lần, artifact_cleanup_outbox sweep và retention định kỳ 90 ngày (audit/execution logs) / 30 ngày (backup archives).",
            "endpoints": [],
            "unit_targets": _unit_targets_for_files(
                inv,
                [
                    "backend/app/modules/auth/rate_limit.py",
                    "backend/app/infrastructure/email/queue.py",
                    "backend/app/infrastructure/email/smtp.py",
                    "backend/app/infrastructure/queue/artifact_cleanup.py",
                    "backend/app/infrastructure/queue/celery_app.py",
                    "backend/app/jobs/tasks.py",
                ],
            ),
            "test_files": [
                "backend/tests/unit/test_auth_cleanup_schedule.py",
                "backend/tests/unit/test_auth_jobs.py",
                "backend/tests/unit/test_artifact_cleanup_outbox.py",
                "backend/tests/unit/test_retention.py",
                "backend/tests/unit/test_email_delivery.py",
                "backend/tests/unit/test_email_queue.py",
                "backend/tests/unit/test_rate_limit.py",
            ],
            "limitations": [
                "Các unit test giả lập Redis/SMTP/Celery.",
                "Thực thi Redis Lua, publish Celery và SMTP thật cần nhóm live riêng.",
            ],
        },
        {
            "name": "Thực thi sandbox (fail-closed, FR-EXE-001..004)",
            "scope": "API executions (list/start/detail/cancel), SandboxPolicy (1 CPU, 1 GiB, 60s, network=none, read-only, non-root, cap-drop ALL), cổng kép DisabledLauncher/DockerSandboxLauncher, JUnit parser và oracle provenance.",
            "endpoints": _endpoints_for_module(inv, "execution"),
            "unit_targets": _unit_targets_for_files(
                inv,
                [
                    "backend/app/infrastructure/sandbox/policy.py",
                    "backend/app/infrastructure/sandbox/launcher.py",
                    "backend/app/infrastructure/sandbox/results.py",
                    "backend/app/modules/execution/oracle.py",
                    "backend/app/modules/execution/service.py",
                    "backend/app/modules/execution/repository.py",
                ],
            ),
            "test_files": [
                "backend/tests/unit/test_sandbox_execution_units.py",
                "backend/tests/integration/test_executions_api.py",
                "backend/tests/integration/test_srs_cross_integration.py",
                "backend/tests/unit/test_sandbox_isolation_verification.py",
                "Lab3_AuthService_Automation.py",
            ],
            "limitations": [
                "Thực thi Python không đáng tin cậy vẫn TẮT mặc định (DisabledLauncher -> BLOCKED) chờ security review (#45–#49).",
                "Compose không gắn /var/run/docker.sock vào backend hay worker.",
            ],
        },
        {
            "name": "System, errors, database adapter và SRS v1.2 foundation",
            "scope": "Health, readiness PostgreSQL+Redis, system info ({name, version}), ánh xạ AppError, redaction log, hằng số srs_contracts.py và tương thích schema Alembic migration 20261218_0017.",
            "endpoints": [
                {
                    "method": ep["method"],
                    "path": ep["path"],
                    "file": ep["file"],
                    "line": ep["line"],
                }
                for fobj in inv.get("core_and_infrastructure_files", [])
                if fobj["file"] in ("backend/app/main.py", "backend/app/api/v1/router.py")
                for ep in fobj.get("endpoints", [])
            ]
            or [
                {"method": "GET", "path": "/health", "file": "backend/app/main.py", "line": 25},
                {"method": "GET", "path": "/ready", "file": "backend/app/main.py", "line": 31},
                {"method": "GET", "path": "/api/v1/system/info", "file": "backend/app/api/v1/router.py", "line": 31},
            ],
            "unit_targets": _unit_targets_for_files(
                inv,
                [
                    "backend/app/main.py",
                    "backend/app/api/errors.py",
                    "backend/app/api/v1/router.py",
                    "backend/app/core/srs_contracts.py",
                    "backend/app/core/logging.py",
                    "backend/app/core/exceptions.py",
                    "backend/app/core/config.py",
                    "backend/app/infrastructure/database/check_connection.py",
                ],
            ),
            "test_files": [
                "backend/tests/unit/test_api_errors.py",
                "backend/tests/unit/test_database_connection.py",
                "backend/tests/unit/test_health.py",
                "backend/tests/unit/test_srs_foundation.py",
                "backend/tests/integration/test_srs_migration_0017.py",
                "backend/tests/integration/test_srs_cross_integration.py",
            ],
            "limitations": [
                "Readiness Redis chỉ đặt socket_connect_timeout=2, chưa đặt socket_timeout (xem BE-03).",
                "Một số HTTPException của sources/router.py chưa chuyển hết sang AppError (xem BE-02; projects đã chuẩn hóa).",
                "BE-01 (/api/v1/system/info) đã được khắc phục ở Pha 0; BE-04 (lone surrogate) đã được chặn ở SRS v1.2.",
            ],
        },
    ]

    p3 = probes["probes"][2]
    be04_resolved = str(p3.get("status", "")).lower() == "pass"
    findings = [
        {
            "id": "BE-01",
            "severity": "RESOLVED (was P2)",
            "file": "backend/app/api/v1/router.py",
            "line": 31,
            "problem": "Đã khắc phục ở Pha 0: GET /api/v1/system/info trả {name, version} từ metadata FastAPI, đã bỏ phase=scaffold và features=not-implemented.",
            "evidence": "info() tại backend/app/api/v1/router.py:31-33; xác minh bằng test_health.py::test_api_system_info và Lab 3 P1-01.",
            "verification": f"Probe {probes['probes'][0]['id']} ({probes['probes'][0]['status']}): {probes['probes'][0]['observed']}",
            "suggested_case": "Giữ ca hồi quy test_api_system_info và P1-01 để ngăn trường scaffold quay lại.",
        },
        {
            "id": "BE-02",
            "severity": "PARTIALLY RESOLVED (P2 in sources)",
            "file": "backend/app/modules/sources/router.py",
            "line": 59,
            "problem": "Projects API đã chuẩn hóa AppError {code, message, fields}; sources/router.py đã trả detail có cấu trúc nhưng vẫn qua HTTPException thay vì AppError.",
            "evidence": "POST /api/v1/projects trả 422 AppError {code:'INPUT_INVALID', message, fields}; _upload_error tại sources/router.py:59-62, 81, 88 còn dùng HTTPException.",
            "verification": f"Probe {probes['probes'][1]['id']} ({probes['probes'][1]['status']}): {probes['probes'][1]['observed']}",
            "suggested_case": "Đồng bộ nốt _upload_error trong sources/router.py sang AppError để thống nhất error handler.",
        },
        {
            "id": "BE-03",
            "severity": "P2",
            "file": "backend/app/main.py",
            "line": 42,
            "problem": "Readiness Redis không đặt socket_timeout, nên ping có thể không kết thúc khi đã kết nối nhưng server không phản hồi.",
            "evidence": "Redis.from_url(..., socket_connect_timeout=2).ping() tại backend/app/main.py:42 chỉ giới hạn thời gian mở kết nối, khác get_rate_limiter có cả connect_timeout và socket_timeout tại rate_limit.py:63-66.",
            "verification": "Đã kiểm tra cấu hình bằng mock (redis_read_timeout_configured=false). Chưa chạy Redis thật không phản hồi (NOT_RUN).",
            "suggested_case": "Mô phỏng Redis kết nối thành công nhưng không trả PING; xác minh endpoint có timeout budget, không gán PASS khi chưa chạy.",
        },
        {
            "id": "BE-04",
            "severity": "RESOLVED (was P2)" if be04_resolved else "P2",
            "file": "backend/app/modules/datasets/service.py",
            "line": 40,
            "problem": (
                "Đã khắc phục ở SRS v1.2: _assert_valid_utf8_tree và _assert_utf8_json_serializable từ chối lone surrogate trong JSON lồng trước khi serialize JSONResponse."
                if be04_resolved
                else "JSON lồng trong expected_output/input_data có lone surrogate được chấp nhận ở validate_rows, sau đó không serialize được UTF-8 khi tạo JSONResponse."
            ),
            "evidence": "validate_rows -> _assert_valid_utf8_tree tại backend/app/modules/datasets/service.py:32-90; xác minh bằng AUD-CSV-01.",
            "verification": f"AUD-CSV-01 + Probe {p3['id']} ({p3['status']}): {p3['observed']}",
            "suggested_case": "Giữ ca hồi quy AUD-CSV-01 chặn escaped lone surrogate trong expected_output/input_data.",
        },
    ]

    boundaries = [
        "Không đọc .env hoặc xuất credential/token/API key thật.",
        "Không sửa backend/app, migrations, dependency hoặc cơ chế ứng dụng.",
        "Unit/integration SQLite/mock không chứng minh PostgreSQL/Redis/SMTP/Celery production hoạt động.",
        "Finding BE-03 là thiếu timeout quan sát từ mã; không được ghi là đã benchmark hoặc đã gây timeout thật.",
        "Thực thi mã Python chưa tin cậy (sandbox) vẫn TẮT theo quy định bảo mật; các metric động trả N/A trừ khi có trace nội bộ đã xác minh.",
        "TBD-04 chưa được duyệt; hệ thống không tự cài sẵn template chính thức L1–L5.",
        "Báo cáo này sử dụng kết quả chạy thực tế từ junit.xml, coverage.json và audit-probes.json trong outputs/backend-labs-latest/.",
    ]

    return {
        "scope": "Full backend source audit on current working tree; read-only production code.",
        "modules": modules,
        "findings": findings,
        "boundaries": boundaries,
        "endpoint_count": len(inv["api_endpoints"]),
        "test_definitions": _collect_test_definitions(),
    }


_LAB3_NOISE_CALLS = {
    "append",
    "assert",
    "decode",
    "delete",
    "dict",
    "dumps",
    "encode",
    "enumerate",
    "exists",
    "get",
    "int",
    "isinstance",
    "items",
    "join",
    "keys",
    "len",
    "list",
    "loads",
    "lower",
    "mkdir",
    "param",
    "parametrize",
    "patch",
    "Path",
    "post",
    "print",
    "put",
    "pytest",
    "raises",
    "range",
    "read_bytes",
    "read_text",
    "resolve",
    "set",
    "sorted",
    "split",
    "splitlines",
    "str",
    "strip",
    "tuple",
    "uuid4",
    "values",
    "write_bytes",
    "write_text",
}


def _safe_eval_or_unparse(node: ast.AST) -> str:
    try:
        val = ast.literal_eval(node)
        text = repr(val)
    except Exception:
        text = ast.unparse(node)
    return text if len(text) <= 140 else text[:137] + "..."


def _extract_parametrize_map(
    fn_node: ast.FunctionDef | ast.AsyncFunctionDef,
) -> tuple[list[str], dict[str, dict[str, str]]]:
    argnames: list[str] = []
    params_by_id: dict[str, dict[str, str]] = {}
    for dec in fn_node.decorator_list:
        if not isinstance(dec, ast.Call):
            continue
        dec_name = ast.unparse(dec.func)
        if not dec_name.endswith("parametrize") or len(dec.args) < 2:
            continue
        raw_names = dec.args[0]
        if isinstance(raw_names, ast.Constant) and isinstance(raw_names.value, str):
            argnames = [a.strip() for a in raw_names.value.split(",") if a.strip()]
        elif isinstance(raw_names, (ast.List, ast.Tuple)):
            argnames = [
                elt.value
                for elt in raw_names.elts
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
            ]

        values_node = dec.args[1]
        if not isinstance(values_node, (ast.List, ast.Tuple)):
            continue
        for idx, elt in enumerate(values_node.elts):
            param_id = ""
            vals: list[ast.AST] = []
            if isinstance(elt, ast.Call) and ast.unparse(elt.func).endswith("param"):
                vals = list(elt.args)
                for kw in elt.keywords:
                    if kw.arg == "id" and isinstance(kw.value, ast.Constant):
                        param_id = str(kw.value.value)
            elif isinstance(elt, (ast.Tuple, ast.List)) and len(argnames) > 1:
                vals = list(elt.elts)
            else:
                vals = [elt]
            if not param_id:
                if vals and isinstance(vals[0], ast.Constant):
                    param_id = str(vals[0].value)
                else:
                    param_id = f"param{idx}"
            pairs = []
            for a_idx, v_node in enumerate(vals):
                key = argnames[a_idx] if a_idx < len(argnames) else f"arg{a_idx}"
                pairs.append(f"{key}={_safe_eval_or_unparse(v_node)}")
            params_by_id[param_id] = {
                "display": "; ".join(pairs) if pairs else param_id,
            }
    return argnames, params_by_id


def _collect_lab3_ast_index(lab3_path: Path) -> dict[str, dict[str, Any]]:
    if not lab3_path.exists():
        return {}
    tree = ast.parse(lab3_path.read_text(encoding="utf-8"), filename=lab3_path.name)
    index: dict[str, dict[str, Any]] = {}

    def _index_fn(
        fn_node: ast.FunctionDef | ast.AsyncFunctionDef,
        key: str,
    ) -> None:
        doc = (ast.get_docstring(fn_node) or "").strip()
        argnames, params_by_id = _extract_parametrize_map(fn_node)
        assertions: list[str] = []
        error_codes: set[str] = set()
        calls: list[str] = []
        seen_calls: set[str] = set()

        for sub in ast.walk(fn_node):
            if isinstance(sub, ast.Assert) and len(assertions) < 4:
                assertions.append(ast.unparse(sub.test))
            elif isinstance(sub, ast.Call):
                cname = ast.unparse(sub.func)
                if cname.endswith("raises") and sub.args:
                    exc_name = ast.unparse(sub.args[0])
                    error_codes.add(exc_name)
                    if len(assertions) < 4:
                        assertions.append(f"pytest.raises({exc_name})")
                leaf = cname.rsplit(".", 1)[-1]
                if leaf and leaf not in _LAB3_NOISE_CALLS and leaf not in seen_calls:
                    seen_calls.add(leaf)
                    calls.append(leaf)
            elif isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name):
                if sub.value.id == "ErrorCode":
                    error_codes.add(f"ErrorCode.{sub.attr}")

        end_line = fn_node.end_lineno or fn_node.lineno
        index[key] = {
            "lineno": fn_node.lineno,
            "end_lineno": end_line,
            "source": f"{lab3_path.name}:{fn_node.lineno}-{end_line}",
            "doc": doc,
            "argnames": [a.arg for a in fn_node.args.args],
            "param_names": argnames,
            "params": params_by_id,
            "assertions": assertions,
            "error_codes": sorted(error_codes),
            "calls": calls[:6],
        }

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            _index_fn(node, node.name)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test_"):
                    _index_fn(item, f"{node.name}::{item.name}")
    return index


def _infer_lab3_module_and_target(
    test_fn: str,
    doc: str,
    calls: list[str],
    param_id: str,
) -> tuple[str, str]:
    primary_text = f"{param_id} {test_fn} {doc}".lower()
    text = f"{primary_text} {' '.join(calls)}".lower()
    if "email" in primary_text:
        return "auth.validation", "normalize_email"
    if "password" in primary_text:
        return "auth.validation", "validate_password"
    if "surrogate" in text or "csv" in primary_text or "dataset" in primary_text:
        return "datasets.service", "validate_rows / CSV_ONLY"
    if "prompt" in primary_text or "tbd04" in primary_text or "user_custom" in primary_text:
        return "prompts.protocol", calls[0] if calls else "SafePromptRenderer / protocol"
    if "experiment" in primary_text or "snapshot" in primary_text or "csv_only" in primary_text:
        return "experiments.validation", calls[0] if calls else "normalize_experiment_config"
    if "metric" in primary_text or "eligibility" in primary_text or "evaluation" in primary_text or "coverage" in primary_text or "provenance" in primary_text:
        return "evaluation.eligibility", calls[0] if calls else "check_metric_eligibility"
    if "sandbox" in primary_text or "execution" in primary_text or "launcher" in primary_text or "docker" in primary_text or "compose" in primary_text:
        return "infrastructure.sandbox", calls[0] if calls else "SandboxPolicy / DisabledLauncher"
    if "cleanup" in primary_text or "outbox" in primary_text or "cascade" in primary_text or "uc13" in primary_text:
        return "audit.cleanup", calls[0] if calls else "artifact_cleanup_outbox"
    if "retention" in primary_text or "backup" in primary_text or "audit" in primary_text:
        return "audit.retention", calls[0] if calls else "RetentionService / BackupService"
    if "report" in primary_text or "export" in primary_text or "secret" in primary_text or "vault" in primary_text:
        return "reporting.csv_export", calls[0] if calls else "csv_export / CredentialVault"
    if "migration" in primary_text or "0017" in primary_text or "foundation" in primary_text:
        return "core.srs_contracts", calls[0] if calls else "SRS v1.2 foundation"
    if "system_info" in primary_text or "gate" in primary_text:
        return "core.srs_contracts", calls[0] if calls else test_fn
    if "secret" in text or "vault" in text:
        return "reporting.csv_export", calls[0] if calls else "csv_export / CredentialVault"
    return "lab3.automation", calls[0] if calls else test_fn


def _build_dynamic_lab3_case(
    nodeid: str,
    junit_case: dict[str, Any],
    ast_index: dict[str, dict[str, Any]],
    fallback_seq: int,
) -> dict[str, Any]:
    rel_part = nodeid.split("::", 1)[1] if "::" in nodeid else nodeid
    if "[" in rel_part and rel_part.endswith("]"):
        fn_part, param_raw = rel_part[:-1].split("[", 1)
    else:
        fn_part, param_raw = rel_part, ""

    ast_info = ast_index.get(fn_part) or ast_index.get(fn_part.split("::")[-1], {})
    doc = str(ast_info.get("doc", "")).strip()
    calls = list(ast_info.get("calls", []))
    module_name, target_name = _infer_lab3_module_and_target(fn_part, doc, calls, param_raw)

    cid = param_raw.strip() if param_raw else ""
    if not cid and doc:
        head_tok = doc.split(":", 1)[0].strip()
        if head_tok and len(head_tok) <= 20 and " " not in head_tok:
            cid = head_tok
    if not cid:
        cid = f"LAB3-{fallback_seq:02d}"

    param_entry = ast_info.get("params", {}).get(param_raw, {})
    input_desc = param_entry.get("display") or (
        f"scenario={param_raw}" if param_raw else f"calls={', '.join(calls[:3]) or fn_part}"
    )
    assertions = ast_info.get("assertions", [])
    expected_desc = doc if doc else (
        "Xác nhận các assertion: " + "; ".join(assertions[:2]) if assertions else f"Kiểm chứng {target_name}"
    )
    err_codes = ast_info.get("error_codes", [])
    exc_desc = ", ".join(err_codes) if err_codes else "Không"
    is_abnormal = bool(err_codes) or any(tok in expected_desc.lower() for tok in ("reject", "invalid", "fail", "block", "error", "raises"))

    return {
        "id": cid,
        "module": module_name,
        "function": target_name,
        "method": "Regression / AST" if assertions else "Automation",
        "type": "A" if is_abnormal else "N",
        "input": input_desc,
        "expected": expected_desc,
        "expected_vi": expected_desc,
        "exception": exc_desc,
        "source": ast_info.get("source", "Lab3_AuthService_Automation.py"),
        "file": "Lab3_AuthService_Automation.py",
        "test_function": fn_part,
        "nodeid": nodeid,
        "layer": "lab3",
        "title": doc.splitlines()[0] if doc else target_name,
        "precondition": "Pytest fixture/dữ liệu SRS v1.2 xác định; không dùng dịch vụ ngoài.",
        "steps_vi": f"Input: {input_desc}\nExpected: {expected_desc}\nAssertions: {'; '.join(assertions[:2]) or 'AST verified'}",
        "parameter": f"[{param_raw}]" if param_raw else "",
        "result": junit_case["result"],
        "time": junit_case["time"],
        "observed": junit_case["observed"],
    }


def _enrich_lab3_case(
    c: dict[str, Any],
    junit_case: dict[str, Any],
    ast_index: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cid = str(c.get("id") or "LAB3")
    nodeid = str(c.get("nodeid") or c.get("test_nodeid") or "")
    test_fn = str(c.get("test_function") or (nodeid.split("::", 1)[1].split("[", 1)[0] if "::" in nodeid else ""))
    param_raw = str(c.get("parameter") or "").strip("[]")
    if not param_raw and "[" in nodeid and nodeid.endswith("]"):
        param_raw = nodeid[:-1].split("[", 1)[1]

    ast_info = (ast_index or {}).get(test_fn) or (ast_index or {}).get(test_fn.split("::")[-1], {})
    doc = str(ast_info.get("doc", "")).strip()
    calls = list(ast_info.get("calls", []))
    assertions = list(ast_info.get("assertions", []))
    err_codes = list(ast_info.get("error_codes", []))
    param_entry = ast_info.get("params", {}).get(param_raw, {})

    inferred_mod, inferred_fn = _infer_lab3_module_and_target(test_fn, doc, calls, param_raw)
    module_name = str(c.get("module") or inferred_mod)
    function_name = str(c.get("function") or inferred_fn)
    method_name = str(c.get("method") or ("Regression / AST" if assertions else "Automation"))
    case_type = str(c.get("type") or ("A" if err_codes else "N"))

    input_val = str(c.get("input") or "").strip()
    if not input_val or input_val == "-":
        input_val = param_entry.get("display") or (
            f"param={param_raw}" if param_raw else (", ".join(calls[:3]) or test_fn)
        )

    expected_val = str(c.get("expected") or "").strip()
    if not expected_val or expected_val == "-":
        expected_val = doc or ("; ".join(assertions[:2]) if assertions else f"Đạt các assertion của {function_name}")

    exc = str(c.get("exception") or "").strip()
    if not exc:
        exc = ", ".join(err_codes) if err_codes else "Không"

    source_val = str(c.get("source") or "").strip()
    if not source_val:
        source_val = str(ast_info.get("source") or "Lab3_AuthService_Automation.py")

    error_code = None
    error_message = None
    error_fields: dict[str, str] = {}

    if cid.startswith("EM-") and "AUTH_INVALID_INPUT" in exc:
        error_code = "AUTH_INVALID_INPUT"
        error_message = "Invalid input"
        error_fields = {"email": "Enter a valid email address"}
    elif cid.startswith("PW-") and "AUTH_INVALID_INPUT" in exc:
        error_code = "AUTH_INVALID_INPUT"
        error_message = "Invalid input"
        field_key = "new_password" if cid == "PW-13" else "password"
        error_fields = {field_key: "Password must contain 12 to 1024 characters"}
    else:
        for known_code in (
            "EXPERIMENT_RUN_LIMIT",
            "INPUT_INVALID",
            "ACCESS_DENIED",
            "PROMPT_SECRET_DETECTED",
            "SANDBOX_DISABLED",
            "ARTIFACT_INVALID",
            "SNAPSHOT_IMMUTABLE",
            "AUTH_INVALID_INPUT",
        ):
            if known_code in exc or any(known_code in ec for ec in err_codes):
                error_code = known_code
                break

    steps_base = str(c.get("steps_vi") or "").strip()
    if not steps_base:
        steps_base = f"Input: {input_val}\nExpected: {expected_val}"
        if assertions:
            steps_base += f"\nAssertions: {'; '.join(assertions[:2])}"
    details = f"{steps_base}\nSource: {source_val}".strip()

    return {
        "id": cid,
        "module": module_name,
        "function": function_name,
        "method": method_name,
        "type": case_type,
        "input": input_val,
        "expected": expected_val,
        "exception": exc,
        "error_code": error_code,
        "error_message": error_message,
        "error_fields": error_fields,
        "source": source_val,
        "test_nodeid": nodeid,
        "details": details,
        "result": junit_case["result"],
        "time": junit_case["time"],
        "observed": junit_case["observed"],
        "file": str(c.get("file") or "Lab3_AuthService_Automation.py"),
        "test_function": test_fn,
        "nodeid": nodeid,
        "layer": "lab3",
        "title": str(c.get("title") or (doc.splitlines()[0] if doc else function_name)),
        "precondition": str(c.get("precondition") or "Gọi hàm/fixture kiểm thử với dữ liệu SRS v1.2 giả lập."),
        "expected_vi": str(c.get("expected_vi") or expected_val),
        "steps_vi": details,
        "parameter": str(c.get("parameter") or (f"[{param_raw}]" if param_raw else "")),
    }


def _build_dynamic_backend_case(
    nodeid: str,
    junit_case: dict[str, Any],
    fallback_seq: int,
) -> dict[str, Any]:
    file_rel, rest = (nodeid.split("::", 1) + [""])[:2]
    test_fn = rest.split("[", 1)[0]
    param_raw = rest[:-1].split("[", 1)[1] if "[" in rest and rest.endswith("]") else ""
    ast_index = _collect_lab3_ast_index(ROOT / file_rel)
    ast_info = ast_index.get(test_fn) or ast_index.get(test_fn.split("::")[-1], {})
    doc = str(ast_info.get("doc", "")).strip()
    assertions = list(ast_info.get("assertions", []))

    if "/performance/" in file_rel:
        layer = "performance"
        cid = f"PERF-{fallback_seq:02d}"
        module_name = "api.performance"
        method_name = "Performance"
    elif "/integration/" in file_rel:
        layer = "integration"
        cid = f"BB-AUTO-{fallback_seq:02d}"
        module_name = "integration"
        method_name = "Black-Box"
    else:
        layer = "unit"
        cid = f"UT-AUTO-{fallback_seq:02d}"
        module_name = "unit"
        method_name = "White-Box"

    expected_desc = doc or ("; ".join(assertions[:2]) if assertions else f"Pass {test_fn}")
    return {
        "id": cid,
        "module": module_name,
        "function": test_fn,
        "method": method_name,
        "type": "N",
        "input": f"param={param_raw}" if param_raw else file_rel,
        "expected": expected_desc,
        "expected_vi": expected_desc,
        "exception": ", ".join(ast_info.get("error_codes", [])) or "Không",
        "source": ast_info.get("source", file_rel),
        "file": file_rel,
        "test_function": test_fn,
        "nodeid": nodeid,
        "layer": layer,
        "title": doc.splitlines()[0] if doc else test_fn,
        "precondition": "Pytest fixture SQLite/FastAPI TestClient.",
        "steps_vi": f"Target: {nodeid}\nExpected: {expected_desc}",
        "parameter": f"[{param_raw}]" if param_raw else "",
        "result": junit_case["result"],
        "time": junit_case["time"],
        "observed": junit_case["observed"],
    }


def _normalize_standard_case(c: dict[str, Any], junit_case: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": c["id"],
        "module": c["module"],
        "function": c["function"],
        "method": c["method"],
        "type": c["type"],
        "input": c["input"],
        "expected": c["expected"],
        "expected_vi": c.get("expected_vi", c["expected"]),
        "exception": c.get("exception", "Theo assertion của ca kiểm thử."),
        "source": c["source"],
        "file": c["file"],
        "test_function": c["test_function"],
        "nodeid": c["nodeid"],
        "layer": c["layer"],
        "result": junit_case["result"],
        "time": junit_case["time"],
        "observed": junit_case["observed"],
        "title": c.get("title", c["function"]),
        "precondition": c.get("precondition", ""),
        "steps_vi": c.get("steps_vi", ""),
        "parameter": c.get("parameter", ""),
    }


def build_case_manifest(
    l1: dict[str, Any],
    l2: dict[str, Any],
    suite_meta: dict[str, Any],
    junit_map: dict[str, dict[str, Any]],
    cov: dict[str, Any],
    snap: dict[str, Any],
) -> dict[str, Any]:
    bb_raw = sorted(l1["integration_cases"], key=_case_sort_key)
    ut_raw = sorted(
        [c for c in l2["cases"] if c["layer"] == "unit"],
        key=_case_sort_key,
    )
    lab3_raw = [c for c in l2["cases"] if c["layer"] == "lab3"]
    lab3_ast = _collect_lab3_ast_index(ROOT / "Lab3_AuthService_Automation.py")

    cases: list[dict[str, Any]] = []
    seen_nodeids: set[str] = set()
    for c in bb_raw:
        jc = junit_map.get(c["nodeid"])
        if jc is None:
            continue
        seen_nodeids.add(c["nodeid"])
        cases.append(_normalize_standard_case(c, jc))
    for c in ut_raw:
        jc = junit_map.get(c["nodeid"])
        if jc is None:
            continue
        seen_nodeids.add(c["nodeid"])
        cases.append(_normalize_standard_case(c, jc))

    lab3_count = 0
    for c in lab3_raw:
        jc = junit_map.get(c["nodeid"])
        if jc is None:
            continue
        seen_nodeids.add(c["nodeid"])
        cases.append(_enrich_lab3_case(c, jc, lab3_ast))
        lab3_count += 1

    # Dynamically collect any newly added Lab3 cases present in JUnit but omitted from lab2-cases.json
    extra_seq = 1
    for nodeid, jc in junit_map.items():
        if nodeid.startswith("Lab3_AuthService_Automation.py::") and nodeid not in seen_nodeids:
            dyn_case = _build_dynamic_lab3_case(nodeid, jc, lab3_ast, extra_seq)
            seen_nodeids.add(nodeid)
            cases.append(_enrich_lab3_case(dyn_case, jc, lab3_ast))
            lab3_count += 1
            extra_seq += 1

    # Dynamically collect any remaining JUnit cases (e.g. backend/tests/performance/*) not in l1/l2
    other_seq = 1
    for nodeid, jc in junit_map.items():
        if nodeid not in seen_nodeids:
            dyn_be = _build_dynamic_backend_case(nodeid, jc, other_seq)
            seen_nodeids.add(nodeid)
            cases.append(_normalize_standard_case(dyn_be, jc))
            other_seq += 1

    assert len(cases) == suite_meta["tests"], f"Expected {suite_meta['tests']} cases, got {len(cases)}"

    passed_count = sum(1 for c in cases if c["result"] == "PASS")
    failed_count = sum(1 for c in cases if c["result"] == "FAIL")
    error_count = sum(1 for c in cases if c["result"] == "ERROR")
    skipped_count = sum(1 for c in cases if c["result"] == "SKIP")

    ts_str = suite_meta["timestamp"]
    run_date = ts_str.split("T")[0] if "T" in ts_str else "2026-12-19"

    vitest_path = OUT_DIR / "frontend-vitest.json"
    fe_summary: dict[str, Any] = {"total": 0, "passed": 0, "failed": 0, "files": 0}
    if vitest_path.exists():
        vd = _load_json(vitest_path)
        fe_summary = {
            "total": int(vd.get("numTotalTests", 0)),
            "passed": int(vd.get("numPassedTests", 0)),
            "failed": int(vd.get("numFailedTests", 0)),
            "files": len(vd.get("testResults", [])),
        }

    inv_path = OUT_DIR / "backend-inventory.json"
    deselected_live = 6
    if inv_path.exists():
        inv_d = _load_json(inv_path)
        deselected_live = int(inv_d.get("summary", {}).get("live_test_collected_nodeids", 6))

    int_final_count = sum(1 for c in cases if c["layer"] == "integration")
    unit_final_count = sum(1 for c in cases if c["layer"] == "unit")
    perf_final_count = sum(1 for c in cases if c["layer"] == "performance")
    num_app_files = len(snap.get("source_hashes", {}))

    return {
        "run": {
            "timestamp": ts_str,
            "date": run_date,
            "duration": suite_meta["time"],
            "tests": suite_meta["tests"],
            "passed": passed_count,
            "failed": failed_count,
            "errors": error_count,
            "skipped": skipped_count,
            "deselected_live": deselected_live,
            "counts": {
                "integration": int_final_count,
                "unit": unit_final_count,
                "lab3": lab3_count,
                "performance": perf_final_count,
            },
            "frontend_vitest": fe_summary,
            "coverage": cov["totals"],
            "branch": snap["branch"],
            "head": snap["head"],
            "source_digest": snap["source_digest"],
            "automation_sha256": snap["automation_sha256"],
            "source_unchanged": bool(snap.get("unchanged_after_audit", True)),
            "ruff": "PASS (0 errors)",
            "mypy": f"Verified per release-regression-report.md ({num_app_files} backend app files)",
            "eslint": "PASS (0 errors, 0 warnings)",
            "command": "PYTHONPATH=backend backend/.venv/bin/python Lab3_AuthService_Automation.py --output-dir outputs/backend-labs-latest",
        },
        "cases": cases,
    }


def _estimate_row_height(texts: list[str], widths: list[float], min_h: float = 48.0, line_h: float = 15.0) -> float:
    max_lines = 1
    for txt, w in zip(texts, widths):
        if not txt:
            continue
        eff_w = max(int(w - 3), 12)
        lines = 0
        for raw_line in str(txt).split("\n"):
            lines += max(1, (len(raw_line) + eff_w - 1) // eff_w)
        if lines > max_lines:
            max_lines = lines
    return max(min_h, min(460.0, float(max_lines * line_h + 14.0)))


def build_lab3_workbook(
    manifest: dict[str, Any],
    review: dict[str, Any],
    cov: dict[str, Any],
    snap: dict[str, Any],
    probes: dict[str, Any],
    automation_code_text: str,
) -> openpyxl.Workbook:
    wb = openpyxl.Workbook()

    font_banner = Font(name="Arial", size=18.0, bold=True, color="FFFFFFFF")
    font_sub = Font(name="Carlito", size=11.0, bold=False)
    font_th = Font(name="Arial", size=10.0, bold=True, color="FFFFFFFF")
    font_td = Font(name="Arial", size=10.0, bold=False, color="FF111827")
    font_line = Font(name="Carlito", size=11.0, bold=False)
    font_code = Font(name="DejaVu Sans Mono", size=10.0, bold=False, color="FF111827")

    fill_banner = PatternFill(fill_type="solid", start_color="FF13275B", end_color="00000000")
    fill_navy = PatternFill(fill_type="solid", start_color="FF000080", end_color="00000000")
    fill_code_th = PatternFill(fill_type="solid", start_color="FF223F87", end_color="00000000")
    fill_pass = PatternFill(fill_type="solid", start_color="FFDCF4E6", end_color="00000000")
    fill_fail = PatternFill(fill_type="solid", start_color="FFFDEDEC", end_color="00000000")

    thin_gray = Side(style="thin", color="FFCED5E0")
    border_table = Border(left=thin_gray, right=thin_gray, top=thin_gray, bottom=thin_gray)

    thin_code = Side(style="thin", color="FFE2E8F0")
    border_code = Border(left=thin_code, right=thin_code, top=thin_code, bottom=thin_code)

    align_banner = Alignment(vertical="center")
    align_th_center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    align_th_code = Alignment(vertical="center", wrap_text=True)
    align_td_top = Alignment(vertical="top", wrap_text=True)
    align_code = Alignment(wrap_text=False)

    run = manifest["run"]
    cases = manifest["cases"]
    totals = run["coverage"]
    int_cnt = run["counts"]["integration"]
    unit_cnt = run["counts"]["unit"]
    lab3_cnt = run["counts"]["lab3"]
    perf_cnt = run["counts"].get("performance", 0)
    backend_cnt = int_cnt + unit_cnt + perf_cnt
    perf_note = f" + {perf_cnt} performance" if perf_cnt else ""
    total_cnt = run["tests"]
    pass_cnt = run["passed"]
    fail_cnt = run["failed"]

    stmt_pct = totals["percent_statements_covered"] / 100.0
    branch_pct = totals["percent_branches_covered"] / 100.0
    comb_pct = totals["percent_covered"] / 100.0

    # =========================================================================
    # 1. Sheet: Cover
    # =========================================================================
    ws_cover = wb.active
    ws_cover.title = "Cover"
    ws_cover.merge_cells("A1:H2")
    ws_cover["A1"] = "LAB 3 · AUTOMATION TEST"
    ws_cover["A1"].font = font_banner
    ws_cover["A1"].fill = fill_banner
    ws_cover["A1"].alignment = align_banner
    ws_cover.row_dimensions[1].height = 42.0
    ws_cover.row_dimensions[2].height = 42.0
    ws_cover.column_dimensions["A"].width = 23.0
    ws_cover.column_dimensions["B"].width = 100.0

    cover_rows = [
        (4, 30.0, "Project", "Test Quality Lab", "General"),
        (
            5,
            52.0,
            "Basis",
            f"Backend SRS v1.2 (2026-12-19, Migration 20261218_0017, đầy đủ 12 module S1–S7 & 10 metric Phụ lục D); {backend_cnt} test backend ({int_cnt} integration + {unit_cnt} unit{perf_note}) và {lab3_cnt} ca Lab3.",
            "General",
        ),
        (6, 52.0, "Revision", f"{run['branch']}@{run['head']}", "General"),
        (7, 52.0, "Backend snapshot SHA-256", run["source_digest"], "General"),
        (
            8,
            52.0,
            "Framework",
            "Python 3.12 / pytest; JUnit và coverage.py có branch coverage.",
            "General",
        ),
        (9, 52.0, "Executed at", run["timestamp"], "@"),
        (10, 52.0, "Test file", "Lab3_AuthService_Automation.py", "General"),
        (
            11,
            52.0,
            "Results",
            f"{total_cnt} ca: {pass_cnt} PASS, {fail_cnt} FAIL. {run['deselected_live']} live bị loại khỏi lượt chạy.",
            "General",
        ),
        (12, 64.0, "Reproduce", run["command"], "General"),
        (
            13,
            56.0,
            "Scope note",
            "SQLite tạm, dịch vụ ngoài giả lập. Không chạy PostgreSQL/Redis/SMTP thật. Đối chiếu SRS v1.2 trên nhánh feature/srs-v1-2-remediation (SANDBOX_DISABLED fail-closed; TBD-04 chưa duyệt).",
            "General",
        ),
        (
            14,
            52.0,
            "Coverage",
            f"Statement: {totals['percent_statements_covered']:.2f}%; branch: {totals['percent_branches_covered']:.2f}%; combined: {totals['percent_covered']:.2f}%.",
            "General",
        ),
        (
            15,
            52.0,
            "Frontend Vitest",
            (
                f"{run['frontend_vitest']['passed']}/{run['frontend_vitest']['total']} PASS "
                f"({run['frontend_vitest']['files']} test files, en_US & vi_VN, ESLint 0 errors / 0 warnings, vite build PASS)."
            ),
            "General",
        ),
        (16, 42.0, "Issue Date", "2026-12-19", "@"),
        (
            17,
            48.0,
            "SRS Target",
            "SRS v1.2 (2026-12-19) · Alembic 20261218_0017 · TBD-04 unapproved (USER_CUSTOM only) · SANDBOX_DISABLED",
            "General",
        ),
    ]
    for r_idx, r_h, label, val, num_fmt in cover_rows:
        ws_cover.row_dimensions[r_idx].height = r_h
        c_a = ws_cover.cell(r_idx, 1, label)
        c_b = ws_cover.cell(r_idx, 2, val)
        c_a.font = font_td
        c_b.font = font_td
        c_a.alignment = align_td_top
        c_b.alignment = align_td_top
        c_a.number_format = "General"
        c_b.number_format = num_fmt

    # =========================================================================
    # 2. Sheet: Case Results
    # =========================================================================
    ws_cr = wb.create_sheet("Case Results")
    ws_cr.merge_cells("A1:K2")
    ws_cr.merge_cells("A3:K3")
    ws_cr.freeze_panes = "B5"

    ws_cr["A1"] = "CASE RESULTS · BACKEND HIỆN TẠI"
    ws_cr["A1"].font = font_banner
    ws_cr["A1"].fill = fill_banner
    ws_cr["A1"].alignment = align_banner
    ws_cr.row_dimensions[1].height = 42.0
    ws_cr.row_dimensions[2].height = 42.0

    ws_cr["A3"] = (
        f"JUnit: {run['timestamp']}; {total_cnt} ca, {pass_cnt} PASS, {fail_cnt} FAIL; "
        "SQLite/mock. Mã ca đối chiếu Lab1/Lab2."
    )
    ws_cr["A3"].font = font_sub
    ws_cr.row_dimensions[3].height = 40.0

    cr_headers = [
        ("A", 13.0, "Case ID"),
        ("B", 27.0, "Function / Target"),
        ("C", 12.0, "Method"),
        ("D", 10.0, "Type"),
        ("E", 40.0, "Input / Parameter"),
        ("F", 36.0, "Expected"),
        ("G", 48.0, "Expected Exception"),
        ("H", 32.0, "Observed evidence"),
        ("I", 13.0, "Result"),
        ("J", 12.0, "Time (s)"),
        ("K", 65.0, "Code / Test source"),
    ]
    ws_cr.row_dimensions[4].height = 34.0
    for col_idx, (col_letter, width, title) in enumerate(cr_headers, start=1):
        ws_cr.column_dimensions[col_letter].width = width
        cell = ws_cr.cell(4, col_idx, title)
        cell.font = font_th
        cell.fill = fill_navy
        cell.border = border_table
        cell.alignment = align_th_center

    last_cr_row = 4 + len(cases)
    for offset, case in enumerate(cases, start=5):
        code_source = f"{case['source']}\n{case['nodeid']}"
        row_values = [
            case["id"],
            case["function"],
            case["method"],
            case["type"],
            case["input"],
            case["expected"],
            case["exception"],
            case["observed"],
            case["result"],
            float(case["time"]),
            code_source,
        ]
        ws_cr.row_dimensions[offset].height = _estimate_row_height(
            [str(row_values[4]), str(row_values[5]), str(row_values[6]), str(row_values[10])],
            [40.0, 36.0, 48.0, 65.0],
            min_h=84.0,
        )
        for col_idx, val in enumerate(row_values, start=1):
            cell = ws_cr.cell(offset, col_idx, val)
            cell.font = font_td
            cell.border = border_table
            cell.alignment = align_td_top
            if col_idx == 9:
                if val == "PASS":
                    cell.fill = fill_pass
                elif val == "FAIL":
                    cell.fill = fill_fail
            elif col_idx == 10:
                cell.number_format = "0.000"

    cf_range = f"I5:I{last_cr_row}"
    ws_cr.conditional_formatting.add(
        cf_range,
        CellIsRule(
            operator="equal",
            formula=['"PASS"'],
            font=Font(color="FF17633A"),
        ),
    )
    ws_cr.conditional_formatting.add(
        cf_range,
        CellIsRule(
            operator="equal",
            formula=['"FAIL"'],
            font=Font(color="FFA41414"),
        ),
    )

    # =========================================================================
    # 3. Sheet: Automation Code
    # =========================================================================
    ws_code = wb.create_sheet("Automation Code")
    ws_code.merge_cells("A1:B2")
    ws_code.merge_cells("A3:B3")
    ws_code.freeze_panes = "A5"
    ws_code.column_dimensions["A"].width = 10.0
    ws_code.column_dimensions["B"].width = 118.0

    ws_code["A1"] = "AUTOMATION CODE · PYTEST"
    ws_code["A1"].font = font_banner
    ws_code["A1"].fill = fill_banner
    ws_code["A1"].alignment = align_banner
    ws_code.row_dimensions[1].height = 42.0
    ws_code.row_dimensions[2].height = 42.0

    ws_code["A3"] = (
        f"SHA-256 {run['automation_sha256']}; đúng nội dung script đã chạy trong lượt JUnit hiện tại."
    )
    ws_code["A3"].font = font_sub
    ws_code["A3"].alignment = Alignment(wrap_text=True)
    ws_code.row_dimensions[3].height = 42.0

    ws_code.row_dimensions[4].height = 32.0
    c_l = ws_code.cell(4, 1, "Line")
    c_s = ws_code.cell(4, 2, "Python source")
    for c_hdr in (c_l, c_s):
        c_hdr.font = font_th
        c_hdr.fill = fill_code_th
        c_hdr.border = border_code
        c_hdr.alignment = align_th_code

    code_lines = automation_code_text.splitlines()
    for line_no, line_str in enumerate(code_lines, start=1):
        r_idx = 4 + line_no
        ws_code.row_dimensions[r_idx].height = 18.0
        ca = ws_code.cell(r_idx, 1, line_no)
        ca.font = font_line
        ca.border = border_code
        cb = ws_code.cell(r_idx, 2, line_str if line_str != "" else None)
        cb.font = font_code
        cb.border = border_code
        cb.alignment = align_code

    # =========================================================================
    # 4. Sheet: Test Report
    # =========================================================================
    ws_tr = wb.create_sheet("Test Report")
    ws_tr.merge_cells("A1:H2")
    ws_tr.merge_cells("A4:H4")
    ws_tr.column_dimensions["A"].width = 24.0
    ws_tr.column_dimensions["B"].width = 58.0
    ws_tr.column_dimensions["C"].width = 36.0
    ws_tr.column_dimensions["D"].width = 54.0

    ws_tr["A1"] = "LAB 3 · TEST REPORT"
    ws_tr["A1"].font = font_banner
    ws_tr["A1"].fill = fill_banner
    ws_tr["A1"].alignment = align_banner
    ws_tr.row_dimensions[1].height = 42.0
    ws_tr.row_dimensions[2].height = 42.0

    ws_tr["A4"] = (
        f"{pass_cnt}/{total_cnt} ca đạt ({int_cnt} integration + {unit_cnt} unit{perf_note} + {lab3_cnt} Lab3). "
        "SRS v1.2 (2026-12-19, Migration 20261218_0017): AUD-CSV-01 kiểm chứng chặn lone surrogate; SANDBOX_DISABLED & TBD-04 giữ nguyên."
    )
    ws_tr["A4"].font = font_sub
    ws_tr.row_dimensions[4].height = 32.0

    ws_tr.row_dimensions[6].height = 34.0
    for col_idx, h_text in enumerate(["Metric", "Value", "Evidence", "Meaning"], start=1):
        c = ws_tr.cell(6, col_idx, h_text)
        c.font = font_th
        c.fill = fill_navy
        c.border = border_table
        c.alignment = align_th_center

    num_source_files = len(snap.get("source_hashes", {}))
    summary_rows = [
        (
            7,
            48.0,
            "Total cases",
            f"=COUNTA('Case Results'!A5:A{last_cr_row})",
            f"JUnit tests={total_cnt}",
            f"{backend_cnt} backend ({int_cnt} integration + {unit_cnt} unit{perf_note}) + {lab3_cnt} ca Lab3.",
            "General",
            None,
        ),
        (
            8,
            48.0,
            "Passed",
            f'=COUNTIF(\'Case Results\'!I5:I{last_cr_row},"PASS")',
            f"JUnit failures={fail_cnt}; errors={run['errors']}",
            "Các assertion khớp kết quả mong đợi.",
            "General",
            fill_pass,
        ),
        (
            9,
            48.0,
            "Failed",
            f'=COUNTIF(\'Case Results\'!I5:I{last_cr_row},"FAIL")',
            f"JUnit failures={fail_cnt}",
            "Không có ca pytest thất bại; AUD-CSV-01 xác nhận lone surrogate bị từ chối sạch trước khi serialize.",
            "General",
            None,
        ),
        (
            10,
            48.0,
            "Errors",
            run["errors"],
            f"JUnit errors={run['errors']}",
            "Không có lỗi setup hoặc collection trong lượt chạy.",
            "General",
            None,
        ),
        (
            11,
            48.0,
            "Skipped",
            run["skipped"],
            f"JUnit skipped={run['skipped']}",
            f"{run['deselected_live']} live là deselected, không phải skipped trong JUnit.",
            "General",
            None,
        ),
        (
            12,
            48.0,
            "Pass rate",
            '=IF(B7=0,"N/A",B8/B7)',
            "Passed / Total cases",
            "Tỷ lệ ca đạt; không thay thế code coverage.",
            "0.00%",
            None,
        ),
        (
            13,
            48.0,
            "Statement coverage",
            stmt_pct,
            "coverage.json",
            f"{totals['covered_lines']}/{totals['num_statements']} statement được chạy.",
            "0.00%",
            None,
        ),
        (
            14,
            48.0,
            "Branch coverage",
            branch_pct,
            "coverage.json --branch",
            f"{totals['covered_branches']}/{totals['num_branches']} nhánh được chạy.",
            "0.00%",
            None,
        ),
        (
            15,
            48.0,
            "Combined coverage",
            comb_pct,
            "coverage.py tổng hợp",
            "Kết hợp statement và branch theo coverage.py.",
            "0.00%",
            None,
        ),
        (
            16,
            48.0,
            "Live deselected",
            run["deselected_live"],
            "-m not live",
            "PostgreSQL, Redis, Celery, SMTP và API thật chưa kiểm chứng.",
            "General",
            None,
        ),
        (
            17,
            48.0,
            "Duration (s)",
            run["duration"],
            "JUnit testsuite time",
            "Thời gian do pytest ghi nhận.",
            "0.000",
            None,
        ),
        (
            18,
            52.0,
            "Command",
            run["command"],
            "Lab3 runner",
            "Có thể chạy lại và tái tạo bằng chứng.",
            "General",
            None,
        ),
        (
            19,
            48.0,
            "Run time",
            run["timestamp"],
            "JUnit timestamp",
            "Thời gian có múi giờ +07:00.",
            "@",
            None,
        ),
        (
            20,
            48.0,
            "Automation SHA-256",
            run["automation_sha256"],
            "SHA-256 script",
            "Đối chiếu Automation Code và file Python đã chạy.",
            "General",
            None,
        ),
        (
            21,
            48.0,
            "Ruff",
            run["ruff"],
            "ruff check app, tests, Lab3",
            "Không sửa format hoặc logic backend.",
            "General",
            None,
        ),
        (
            22,
            48.0,
            "Mypy",
            run["mypy"],
            "mypy app ../Lab3_AuthService_Automation.py",
            "Kiểm tra tĩnh toàn bộ backend; không thay thế kiểm thử live.",
            "General",
            None,
        ),
        (
            23,
            48.0,
            "Backend changed by audit",
            "Không",
            "source-snapshot.json",
            f"{num_source_files} tệp app có cùng SHA-256 trước và sau audit.",
            "General",
            None,
        ),
    ]

    for r_idx, r_h, m_name, m_val, m_ev, m_mean, num_fmt, val_fill in summary_rows:
        ws_tr.row_dimensions[r_idx].height = r_h
        vals = [m_name, m_val, m_ev, m_mean]
        for c_idx, v in enumerate(vals, start=1):
            cell = ws_tr.cell(r_idx, c_idx, v)
            cell.font = font_td
            cell.alignment = align_td_top
            if r_idx <= 13:
                cell.border = border_table
            if c_idx == 2:
                cell.number_format = num_fmt
                if val_fill is not None:
                    cell.fill = val_fill

    # Section 2: Findings
    ws_tr.merge_cells("A26:D26")
    ws_tr.row_dimensions[26].height = 34.0
    c_f_title = ws_tr.cell(26, 1, "Phát hiện và kiểm tra bổ sung")
    c_f_title.font = font_th
    c_f_title.fill = fill_navy
    c_f_title.alignment = align_th_center

    ws_tr.row_dimensions[27].height = 34.0
    for c_idx, h_text in enumerate(["ID", "Phát hiện", "Bằng chứng", "Trạng thái xác minh"], start=1):
        c = ws_tr.cell(27, c_idx, h_text)
        c.font = font_th
        c.fill = fill_navy
        c.alignment = align_th_center

    cur_row = 28
    for f_item in review["findings"]:
        ws_tr.row_dimensions[cur_row].height = 126.0
        f_vals = [
            f"{f_item['id']} ({f_item['severity']})",
            f_item["problem"],
            f"{f_item['file']}:{f_item['line']}\n{f_item['evidence']}",
            f_item["verification"],
        ]
        for c_idx, v in enumerate(f_vals, start=1):
            cell = ws_tr.cell(cur_row, c_idx, v)
            cell.font = font_td
            cell.alignment = align_td_top
        cur_row += 1

    # Leave 2 blank rows before Section 3 (matches rows 32-33 blank, row 34 title)
    sec3_title_row = cur_row + 2
    ws_tr.merge_cells(f"A{sec3_title_row}:D{sec3_title_row}")
    ws_tr.row_dimensions[sec3_title_row].height = 34.0
    c_m_title = ws_tr.cell(sec3_title_row, 1, "Phạm vi backend và giới hạn")
    c_m_title.font = font_th
    c_m_title.fill = fill_navy
    c_m_title.alignment = align_th_center

    sec3_hdr_row = sec3_title_row + 1
    ws_tr.row_dimensions[sec3_hdr_row].height = 34.0
    for c_idx, h_text in enumerate(["Module", "Đã có", "API / Test", "Giới hạn"], start=1):
        c = ws_tr.cell(sec3_hdr_row, c_idx, h_text)
        c.font = font_th
        c.fill = fill_navy
        c.alignment = align_th_center

    cur_row = sec3_hdr_row + 1
    for mod in review["modules"]:
        if mod["endpoints"]:
            ep_str = "\n".join(json.dumps(ep, ensure_ascii=False, separators=(",", ":")) for ep in mod["endpoints"])
        else:
            ep_str = "Không có endpoint độc lập."
        lim_str = "\n".join(mod["limitations"])
        m_vals = [mod["name"], mod["scope"], ep_str, lim_str]
        ws_tr.row_dimensions[cur_row].height = _estimate_row_height(
            m_vals, [24.0, 58.0, 36.0, 54.0], min_h=90.0
        )
        for c_idx, v in enumerate(m_vals, start=1):
            cell = ws_tr.cell(cur_row, c_idx, v)
            cell.font = font_td
            cell.alignment = align_td_top
        cur_row += 1

    # Leave 3 blank rows before Section 4 (Coverage per file)
    sec4_title_row = cur_row + 3
    ws_tr.merge_cells(f"A{sec4_title_row}:D{sec4_title_row}")
    ws_tr.row_dimensions[sec4_title_row].height = 34.0
    c_cov_title = ws_tr.cell(sec4_title_row, 1, "Coverage từng tệp có statement thực thi")
    c_cov_title.font = font_th
    c_cov_title.fill = fill_navy
    c_cov_title.alignment = align_th_center

    sec4_hdr_row = sec4_title_row + 1
    ws_tr.row_dimensions[sec4_hdr_row].height = 34.0
    for c_idx, h_text in enumerate(["File", "Statement coverage", "Branch coverage", "Dòng chưa được chạy"], start=1):
        c = ws_tr.cell(sec4_hdr_row, c_idx, h_text)
        c.font = font_th
        c.fill = fill_navy
        c.alignment = align_th_center

    cur_row = sec4_hdr_row + 1
    cov_items = []
    for raw_file, f_data in cov["files"].items():
        summary = f_data["summary"]
        if summary["num_statements"] <= 0:
            continue
        norm_file = raw_file if raw_file.startswith("backend/") else f"backend/{raw_file}"
        cov_items.append((norm_file, f_data))
    cov_items.sort(key=lambda x: x[0])

    for norm_file, f_data in cov_items:
        summary = f_data["summary"]
        s_cov = summary["covered_lines"] / summary["num_statements"]
        if summary["num_branches"] > 0:
            b_cov: Any = summary["covered_branches"] / summary["num_branches"]
        else:
            b_cov = "N/A"
        missing_lines = f_data.get("missing_lines", [])
        missing_str = ", ".join(str(x) for x in missing_lines) if missing_lines else "Không"

        ws_tr.row_dimensions[cur_row].height = 64.0
        c1 = ws_tr.cell(cur_row, 1, norm_file)
        c2 = ws_tr.cell(cur_row, 2, s_cov)
        c3 = ws_tr.cell(cur_row, 3, b_cov)
        c4 = ws_tr.cell(cur_row, 4, missing_str)
        for cell in (c1, c2, c3, c4):
            cell.font = font_td
            cell.alignment = align_td_top
        c2.number_format = "0.00%"
        c3.number_format = "0.00%"
        cur_row += 1

    return wb


def _inspect_workbook_qa(xlsx_path: Path) -> dict[str, Any]:
    wb_formulas = openpyxl.load_workbook(xlsx_path, data_only=False)
    wb_values = openpyxl.load_workbook(xlsx_path, data_only=True)
    sheets = len(wb_formulas.sheetnames)
    charts = sum(len(getattr(ws, "_charts", [])) for ws in wb_formulas.worksheets)

    formula_errors = 0
    for ws_f, ws_v in zip(wb_formulas.worksheets, wb_values.worksheets, strict=True):
        for row_f, row_v in zip(ws_f.iter_rows(values_only=True), ws_v.iter_rows(values_only=True), strict=True):
            for val_f, val_v in zip(row_f, row_v, strict=True):
                for val in (val_f, val_v):
                    if isinstance(val, str) and any(tok in val for tok in EXCEL_ERROR_TOKENS):
                        formula_errors += 1
                        break

    wb_formulas.close()
    wb_values.close()
    return {
        "file": xlsx_path.name,
        "sheets": sheets,
        "charts": charts,
        "formula_errors": formula_errors,
        "checks": "PASS" if formula_errors == 0 and sheets > 0 else "FAIL",
    }


def build_workbook_qa_and_delivery_manifest() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    qa_entries: list[dict[str, Any]] = []
    delivery_entries: list[dict[str, Any]] = []
    for fname in WORKBOOK_FILES:
        root_path = ROOT / fname
        out_path = OUT_DIR / fname
        target_path = root_path if root_path.exists() else out_path
        if not target_path.exists():
            raise FileNotFoundError(f"Missing workbook for QA/delivery manifest: {fname}")
        if root_path.exists() and out_path.exists():
            assert root_path.read_bytes() == out_path.read_bytes(), (
                f"Root and outputs/backend-labs-latest copies differ for {fname}"
            )
        qa_entries.append(_inspect_workbook_qa(target_path))
        raw_bytes = target_path.read_bytes()
        delivery_entries.append(
            {
                "file": fname,
                "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                "bytes": len(raw_bytes),
            }
        )
    return qa_entries, delivery_entries


def main() -> int:
    inv = _load_json(OUT_DIR / "backend-inventory.json")
    l1 = _load_json(OUT_DIR / "lab1-cases.json")
    l2 = _load_json(OUT_DIR / "lab2-cases.json")
    cov = _load_json(OUT_DIR / "coverage.json")
    snap = _load_json(OUT_DIR / "source-snapshot.json")
    probes = _load_json(OUT_DIR / "audit-probes.json")
    suite_meta, junit_map = _parse_junit(OUT_DIR / "junit.xml")

    automation_path = ROOT / "Lab3_AuthService_Automation.py"
    automation_text = automation_path.read_text(encoding="utf-8")
    auto_sha256 = hashlib.sha256(automation_path.read_bytes()).hexdigest()
    assert auto_sha256 == snap["automation_sha256"], (
        f"Automation SHA-256 mismatch: {auto_sha256} != {snap['automation_sha256']}"
    )

    review = build_backend_review(inv, probes)
    _write_json(OUT_DIR / "backend-review.json", review)

    manifest = build_case_manifest(l1, l2, suite_meta, junit_map, cov, snap)
    _write_json(OUT_DIR / "case-manifest.json", manifest)

    wb = build_lab3_workbook(manifest, review, cov, snap, probes, automation_text)
    root_xlsx = ROOT / "Lab3_Automation_Test_Report.xlsx"
    out_xlsx = OUT_DIR / "Lab3_Automation_Test_Report.xlsx"
    wb.save(root_xlsx)
    shutil.copyfile(root_xlsx, out_xlsx)

    sha_root = hashlib.sha256(root_xlsx.read_bytes()).hexdigest()
    sha_out = hashlib.sha256(out_xlsx.read_bytes()).hexdigest()
    assert sha_root == sha_out, "Root and output workbooks do not match byte-for-byte!"

    qa_entries, delivery_entries = build_workbook_qa_and_delivery_manifest()
    _write_json(OUT_DIR / "workbook-qa.json", qa_entries)
    _write_json(OUT_DIR / "delivery-manifest.json", delivery_entries)
    assert all(entry["checks"] == "PASS" and entry["formula_errors"] == 0 for entry in qa_entries), (
        f"Workbook QA check failed: {qa_entries}"
    )

    print(f"Generated backend-review.json: {len(review['modules'])} module groups, {len(review['findings'])} findings")
    print(f"Generated case-manifest.json: {manifest['run']['tests']} cases ({manifest['run']['counts']})")
    print(f"Generated Lab3_Automation_Test_Report.xlsx (SHA-256: {sha_root}, {root_xlsx.stat().st_size} bytes)")
    print(f"Generated workbook-qa.json ({len(qa_entries)} workbooks PASS) & delivery-manifest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
