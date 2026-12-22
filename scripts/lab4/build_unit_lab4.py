"""Build UIT Lab 4 evidence from the committed catalogs and one successful pytest run."""

import argparse
import ast
import hashlib
import io
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter, defaultdict
from copy import copy, deepcopy
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import cache
from pathlib import Path
from xml.etree import ElementTree as ET

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.workbook.properties import CalcProperties
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parents[2]
RUNNER = Path("/tmp/lab4_unit_runner")
BASE = "4c13253ca44eeb19b16213f95c6d6088f297815f"
TEMPLATE = Path(
    "/home/hien/.gemini/antigravity/brain/7fc5cb2b-b804-4631-b48d-47c72bf20985/"
    "scratch/lab4_xlsx_ref/Unit Test Defect Log.xlsx"
)
LAB2 = "Lab2_Unit_Test_Cases.xlsx"
LAB3 = "Lab3_Automation_Test_Report.xlsx"
AUTOMATION = "Lab3_AuthService_Automation.py"
LOG = "Lab4_Unit_Test_Defect_Log"
DOCS = Path("docs/testing/lab4")
PYTEST_ARGS = [
    "-B",
    "-m",
    "pytest",
    "-c",
    "backend/pyproject.toml",
    AUTOMATION,
    "backend/tests/unit",
    "backend/tests/integration",
    "-q",
    "--tb=short",
    "-o",
    f"cache_dir={RUNNER}/pytest_cache",
    f"--junitxml={RUNNER}/junit.xml",
    "--cov=app",
    "--cov-branch",
    f"--cov-report=json:{RUNNER}/coverage.json",
    f"--cov-report=xml:{RUNNER}/coverage.xml",
    "--cov-report=term",
]
RUN_ENV = {
    "PYTHONPATH": "backend",
    "PYTHONDONTWRITEBYTECODE": "1",
    "COVERAGE_FILE": f"{RUNNER}/.coverage",
}
COMMAND = (
    " ".join(f"{k}={v}" for k, v in RUN_ENV.items())
    + " "
    + shlex.join([sys.executable, *PYTEST_ARGS])
)
BREAKDOWN = {"lab3": 90, "unit": 807, "integration": 353}
TOTAL = sum(BREAKDOWN.values())
FORMULA_COLS = "ACFLMNO"


def options():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, default=ROOT)
    parser.add_argument("--junit-xml", type=Path, default=RUNNER / "junit.xml")
    parser.add_argument("--coverage-json", type=Path, default=RUNNER / "coverage.json")
    parser.add_argument("--defect-template", type=Path, default=TEMPLATE)
    parser.add_argument(
        "--target-branch", default="feature/lab4-perform-test-and-report"
    )
    parser.add_argument("--target-commit", default=BASE)
    parser.add_argument(
        "--execution-date", type=date.fromisoformat, default=date(2026, 12, 20)
    )
    parser.add_argument("--run-pytest", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch("[0-9a-f]{7,40}", args.target_commit):
        parser.error("--target-commit must be a Git commit hash")
    args.target_commit = (
        git("rev-parse", "--verify", args.target_commit + "^{commit}").decode().strip()
    )
    if args.run_pytest and (
        args.junit_xml != RUNNER / "junit.xml"
        or args.coverage_json != RUNNER / "coverage.json"
    ):
        parser.error(
            "--run-pytest writes and reads the default evidence paths in /tmp/lab4_unit_runner"
        )
    return args


def require(condition, message):
    if not condition:
        raise ValueError(message)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def baseline(filename):
    book = load_workbook(io.BytesIO(git("show", f"{BASE}:{filename}")))
    for name in list(book.defined_names):
        if name == "ACTION" or "#REF!" in str(book.defined_names[name].attr_text):
            del book.defined_names[name]
    book.calculation = CalcProperties(fullCalcOnLoad=True)
    return book


def snapshot():
    hashes = {
        p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (ROOT / "backend/app").rglob("*.py")
    }
    content = "".join(f"{path}:{digest}\n" for path, digest in sorted(hashes.items()))
    return hashes, hashlib.sha256(content.encode()).hexdigest()


def static_gates(file_count):
    env = dict(
        os.environ,
        PYTHONDONTWRITEBYTECODE="1",
        RUFF_NO_CACHE="true",
        MYPY_CACHE_DIR="/tmp/lab4_unit_mypy",
    )
    for tool, args, cwd in [
        ("ruff", ["check", "backend/app", "backend/tests"], ROOT),
        ("mypy", ["app"], ROOT / "backend"),
    ]:
        subprocess.run(
            [sys.executable, "-B", "-m", tool, *args], cwd=cwd, env=env, check=True
        )
    return {"ruff": "PASS", "mypy": f"PASS ({file_count} source files)"}


def nodeid(test):
    cls = test.get("classname", "")
    name = test.attrib["name"]
    if cls in ("", AUTOMATION.removesuffix(".py"), AUTOMATION):
        return f"{AUTOMATION}::{name}"
    parts = cls.removeprefix("backend.").split(".")
    require(
        parts[:2] in (["tests", "unit"], ["tests", "integration"]),
        "Unexpected JUnit scope",
    )
    path = "backend/" + "/".join(parts[:3]) + ".py"
    return "::".join([path, *parts[3:], name])


def read_junit(path, day):
    root = ET.parse(path).getroot()
    suites = list(root.iter("testsuite"))
    require(len(suites) == 1, "Expected a single pytest suite")
    suite = suites[0]
    timestamp = suite.attrib["timestamp"]
    require(
        datetime.fromisoformat(timestamp).date() == day, "JUnit execution date mismatch"
    )
    require(
        int(suite.attrib["tests"]) == TOTAL
        and all(int(suite.attrib[k]) == 0 for k in ("failures", "errors", "skipped")),
        "The Lab 4 closure report requires a complete green JUnit run",
    )
    results = {}
    counts = Counter()
    for test in suite.iter("testcase"):
        key = nodeid(test)
        duration = float(test.attrib["time"])
        require(
            key not in results
            and math.isfinite(duration)
            and duration >= 0
            and not any(child.tag in ("failure", "error", "skipped") for child in test),
            "Invalid, duplicate or non-passing JUnit case",
        )
        results[key] = duration
        counts[key.split("/")[2] if key.startswith("backend/") else "lab3"] += 1
    require(counts == BREAKDOWN, f"Unexpected suite breakdown {counts}")
    duration = float(suite.attrib["time"])
    require(math.isfinite(duration) and duration > 0, "Invalid suite time")
    return results, dict(
        command=COMMAND,
        junit_timestamp=timestamp,
        duration_seconds=duration,
        total=len(results),
        passed=len(results),
        failed=0,
        errors=0,
        skipped=0,
        breakdown=dict(counts),
    )


def read_coverage(path, hashes, day):
    raw = json.loads(path.read_bytes())
    meta, files, total = raw["meta"], raw["files"], raw["totals"]
    require(
        meta["branch_coverage"]
        and datetime.fromisoformat(meta["timestamp"]).date() == day,
        "Missing branch coverage or incorrect report date",
    )
    require(files.keys() == hashes.keys(), "Coverage file set differs from backend/app")
    for name, data in files.items():
        s = data["summary"]
        require(
            0 <= s["covered_lines"] <= s["num_statements"]
            and 0 <= s["covered_branches"] <= s["num_branches"]
            and len(data["missing_lines"]) == s["num_statements"] - s["covered_lines"],
            f"Invalid coverage for {name}",
        )
    fields = ("covered_lines", "num_statements", "covered_branches", "num_branches")
    for key in fields:
        require(
            sum(f["summary"][key] for f in files.values()) == total[key],
            f"Inconsistent coverage total for {key}",
        )
    lines, statements, branches, possible = (total[key] for key in fields)
    require(
        0 <= lines <= statements
        and 0 <= branches <= possible
        and statements
        and possible,
        "Invalid coverage denominators",
    )
    ratios = (
        lines / statements,
        branches / possible,
        (lines + branches) / (statements + possible),
    )
    summary = dict(
        statements_covered=lines,
        statements_total=statements,
        statement_pct=round(100 * ratios[0], 2),
        branches_covered=branches,
        branches_total=possible,
        branch_pct=round(100 * ratios[1], 2),
        combined_pct=round(100 * ratios[2], 2),
    )
    return files, summary, ratios


@cache
def functions(filename):
    """Index definitions without importing application modules or executing tests."""
    tree = ast.parse((ROOT / filename).read_bytes(), filename)
    found = {}

    def visit(body, prefix=""):
        for item in body:
            if isinstance(item, ast.ClassDef):
                visit(item.body, prefix + item.name + "::")
            elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found[prefix + item.name] = (item.lineno, item.end_lineno)

    visit(tree.body)
    return found


@dataclass
class Case:
    id: str
    node: str
    duration: float
    target: str
    method: str
    kind: str
    inputs: str
    expected: str
    exception: str

    @property
    def file(self):
        return self.node.partition("::")[0]

    @property
    def definition(self):
        return self.node.partition("::")[2].partition("[")[0]

    @property
    def span(self):
        return functions(self.file)[self.definition]

    @property
    def source(self):
        # Keep the complete JUnit identity for matching, abbreviate only the Excel display.
        node = self.node
        if self.id == "UT-489":
            node = (
                node.partition("[")[0]
                + "[<oversized ~4 MB JUnit XML: 200000 testcase tags>]"
            )
        return f"{self.file}:{self.span[0]}\n{node}"[:32760]

    @property
    def param(self):
        return self.node.partition("[")[2].removesuffix("]")


# Each specification summarizes assertions in the named regression. Parameters come
# from JUnit, including combinations that would be ambiguous if matched by position.
# Fields: classification, target, stimulus, expected outcome.
NEW_CASES = {
    "whitespace_only_returns_none": (
        "B",
        "parse_audit_bound",
        "Chuỗi chỉ có dấu cách",
        "Trả None.",
    ),
    "z_suffix_normalizes_to_naive_utc": (
        "N",
        "parse_audit_bound",
        "Mốc ISO kết thúc bằng Z",
        "Trả UTC không kèm tzinfo.",
    ),
    "offset_normalizes_to_naive_utc": (
        "N",
        "parse_audit_bound",
        "ISO kèm độ lệch múi giờ",
        "Đổi về giờ UTC rồi bỏ tzinfo.",
    ),
    "naive_iso_preserved": (
        "N",
        "parse_audit_bound",
        "ISO không có múi giờ",
        "Giữ nguyên ngày và giờ.",
    ),
    "invalid_datetime_raises_input_invalid": (
        "A",
        "parse_audit_bound",
        "Ngày giờ sai định dạng",
        "AppError với mã INPUT_INVALID.",
    ),
    "parse_optional_and_required_uuid_edges": (
        "B",
        "_parse_optional_uuid / _parse_required_uuid",
        "UUID hợp lệ, trống hoặc sai kiểu",
        "Giữ UUID hợp lệ, cho phép None nếu tùy chọn, báo INPUT_INVALID khi sai hoặc thiếu bắt buộc.",
    ),
    "scrub_frozen_models_handles_non_list_and_non_dict_entries": (
        "A",
        "_scrub_frozen_models",
        "Đầu vào sai kiểu và danh sách model lẫn mục lỗi",
        "Trả [] nếu sai kiểu, chỉ giữ model hợp lệ đã bỏ thông tin xác thực.",
    ),
    "refresh_row_python_digests_none_and_non_dict_and_remap": (
        "B",
        "_refresh_row_python_digests",
        "None, mục thô và dòng có mã Python",
        "Giữ mục thô, tính lại SHA-256 và ánh xạ digest cũ theo hàm.",
    ),
    "parse_iso_dt_branches": (
        "B",
        "_parse_iso_dt",
        "ISO có và không có múi giờ, chuỗi lỗi, None",
        "Chuẩn hóa ngày hợp lệ, dùng fallback cho giá trị lỗi hoặc thiếu.",
    ),
    "derive_draft_input_mode_edges": (
        "A",
        "_derive_draft_input_mode",
        "Cấu hình sai kiểu hoặc source_id sai UUID",
        "Trả None.",
    ),
    "validate_embedded_python_rows_edges": (
        "A",
        "_validate_embedded_python_rows",
        "Dòng thiếu, sai cấu trúc hoặc nguồn sai",
        "Chấp nhận None nếu không bắt buộc, báo AppError cho các dòng sai.",
    ),
    "backup_restore_output_getitem": (
        "N",
        "BackupRestoreOutput.__getitem__",
        "Đọc name và restored_snapshots theo tên trường",
        "Trả demo và 5 snapshot.",
    ),
    "keyring_validation_errors": (
        "A",
        "CredentialVault",
        "Khai báo thiếu dấu phân cách hoặc trùng định danh",
        "AppError với mã SERVICE_UNAVAILABLE.",
    ),
    "encrypt_empty_and_decrypt_invalid_envelopes": (
        "A",
        "CredentialVault.encrypt / decrypt",
        "Dữ liệu rỗng và envelope sai",
        "Báo INPUT_INVALID khi mã hóa, ACCESS_DENIED khi giải mã.",
    ),
    "get_credential_vault_requires_keys": (
        "A",
        "get_credential_vault",
        "Cấu hình vault chưa đầy đủ",
        "Báo SERVICE_UNAVAILABLE.",
    ),
    "validation_guards_and_ssl_path": (
        "A",
        "send_auth_link",
        "Loại link, HTTPS, cấu hình SMTP sai và SMTP SSL giả lập",
        "Báo ValueError cho cấu hình lỗi, đăng nhập và gửi thư reset qua SSL khi hợp lệ.",
    ),
    "worker_helpers_delegate": (
        "N",
        "_worker_settings / _worker_vault / _worker_registry",
        "Thay các factory bằng mock",
        "Các helper trả đúng đối tượng do factory tạo.",
    ),
    "execute_generation_job_retries_on_transient_error": (
        "A",
        "execute_generation_job",
        "Lỗi tạm thời khi sinh test",
        "Gọi retry với countdown=12.",
    ),
    "run_execution_returns_id_and_status": (
        "N",
        "run_execution",
        "Worker giả lập hoàn tất lượt chạy",
        "Trả đúng execution_id và trạng thái SUCCEEDED.",
    ),
    "process_artifact_cleanup_skips_invalid_and_counts_outcomes": (
        "A",
        "process_artifact_cleanup",
        "Danh sách tác vụ có ID sai, bỏ qua và không cần xử lý",
        "skipped=1, noop=1, completed=failed=retrying=0.",
    ),
    "omit_original_csv_with_sensitive_unmapped_header": (
        "A",
        "_safe_csv",
        "CSV có cột nhạy cảm chưa ánh xạ và CSV an toàn",
        "Bỏ CSV nhạy cảm, giữ nguyên nội dung CSV an toàn.",
    ),
    "unmapped_token_is_absent_from_export": (
        "A",
        "export_project_backup",
        "Cột nhạy cảm ngoài mapping",
        "Không xuất giá trị, original_csv=None, giữ original_sha256.",
    ),
    "restore_keeps_python_key_argument_and_frozen_csv_prompt": (
        "N",
        "restore_project_backup",
        "Khôi phục snapshot CSV có sorted(xs, key=len)",
        "ID dataset mới, giữ frozen_rows, mã Python, nội dung và SHA-256 của prompt.",
    ),
    "no_module_has_no_syntax_denominator": (
        "B",
        "score_syntax_validity",
        "test_module rỗng hoặc khoảng trắng, có hoặc không có attempt",
        "Dừng ở parsed, không có mã Python, điểm cú pháp N/A với mẫu số 0, numeric_value=None.",
    ),
    "schema_valid_non_python_payload_does_not_become_a_python_dict_artifact": (
        "A",
        "EvaluationService._evaluate_attempts_structural",
        'JSON {"cases":[]} đúng schema',
        "Cấu trúc hợp lệ, không tạo mã Python, điểm cú pháp N/A.",
    ),
    "python_key_arguments_survive_plain_and_json_redaction": (
        "N",
        "redact_secrets",
        "Mã Python có đối số key= ở dạng thô và bọc JSON",
        "Giữ nguyên đối số Python, che tham số nhạy cảm trên URL.",
    ),
    "duplicate_and_embedded_json_values_are_all_scrubbed": (
        "A",
        "redact_secrets",
        "JSON chứa ba trường trùng tên, cả trong chuỗi log",
        "Che cả ba giá trị và dạng gán văn bản.",
    ),
    "duplicate_parent_cannot_hide_sensitive_json_fields": (
        "A",
        "redact_secrets",
        "JSON có hai đối tượng cha trùng tên",
        "Che trường nhạy cảm trong đối tượng đầu, giữ dữ liệu an toàn ở đối tượng sau.",
    ),
    "nested_json_in_prefixed_log_string_masks_whole_secret_objects": (
        "A",
        "redact_secrets",
        "Log có tiền tố và đối tượng JSON lồng nhau",
        "Thay toàn bộ đối tượng nhạy cảm bằng dấu che.",
    ),
    "csv_source_preview_and_json_types": (
        "B",
        "validate_rows / resolve_rows",
        "Mã nhúng dài, nguồn tham chiếu và các kiểu JSON",
        "Preview tối đa 500 ký tự, phân biệt kiểu khi xác minh và cách ly giá trị khác kiểu.",
    ),
    "experiment_integers_reject_booleans": (
        "A",
        "ExperimentConfigInput.model_validate",
        "Gán True cho trường số nguyên",
        "Pydantic báo ValidationError.",
    ),
    "settings_and_service_overrides_enforce_retention_ceiling": (
        "B",
        "Settings / RetentionService",
        "Ghi đè giới hạn lưu trữ thêm một ngày",
        "Settings báo ValidationError, service báo INPUT_INVALID.",
    ),
    "provider_overrides_reject_insecure_and_ambiguous_urls": (
        "A",
        "Settings / ProviderRegistry.default",
        "HTTP loopback và các URL ngoài, nhập nhằng",
        "Chấp nhận loopback hợp lệ, từ chối URL không an toàn ở cả hai lớp.",
    ),
    "recursive_redaction_across_storage_and_logs": (
        "A",
        "RedactingLogFilter / scrub_text / sanitize_csv_cell",
        "Dữ liệu lồng ở log, kho và CSV",
        "Che giá trị ở mọi đầu ra, giữ nguyên payload gốc.",
    ),
    "source_boundaries_and_safe_string_replacement": (
        "B",
        "inspect_python",
        "Hàm tên dài 128 hoặc 129 ký tự, gọi str.replace",
        "Chấp nhận 128 và str.replace, báo SourceInputError khi dài 129.",
    ),
    "strict_frozen_schema_overrides_stale_validation_and_preserves_syntax_stage": (
        "A",
        "check_generated_output / is_response_structurally_valid",
        "Schema đóng băng và kết quả cũ",
        "Kiểm tra lại JSON theo schema, tách lỗi parsed và syntax_valid, không ép JSON thành Python.",
    ),
    "only_asserting_tests_call_the_target": (
        "A",
        "validate_generated_test_code / check_generated_output",
        "Các vị trí gọi hàm f trong test",
        "Cả is_valid và eligible đều bằng {last}.",
    ),
    "foreign_project_is_rejected_before_vault_initialization": (
        "A",
        "AI config",
        "Truy cập dự án của người khác khi chưa khởi tạo vault",
        "HTTP 404 NOT_FOUND.",
    ),
    "selection_backfills_legacy_source_origin_only_on_new_revision": (
        "N",
        "POST /datasets/{id}/selection",
        "Chọn dòng 2, 3 của dataset cũ, có hoặc không liên kết",
        "HTTP 200, bổ sung source_origin ở revision mới, giữ nguyên revision 1.",
    ),
    "csv_only_validates_legacy_dataset_rows": (
        "B",
        "CSV_ONLY",
        "Dataset cũ với tổ hợp liên kết và source_origin",
        "HTTP {last}. Trả run_count=2 nếu hợp lệ, chỉ rõ selected_rows nếu sai.",
    ),
    "rate_limit_retry_waits_for_cooldown": (
        "B",
        "GenerationService.execute_job",
        "Phản hồi giới hạn tần suất và Retry-After",
        "Chờ {last} giây, hoàn tất sau hai lần gọi adapter.",
    ),
    "progress_and_literal_search_are_consistent_across_reports": (
        "N",
        "Report progress / history / summary / export",
        "Lọc tiến độ và tìm ký tự đặc biệt",
        "Tiến độ 2/4, 1 FAILED, history và summary có 2 lượt, CSV khớp các ID.",
    ),
    "recorded_duration_reason_and_provenance_survive_reporting": (
        "A",
        "Report history / CSV",
        "Lượt chạy có duration FAILED hoặc TIMEOUT",
        "Giữ trạng thái, lý do và provenance của execution_duration trong API và CSV.",
    ),
    "duration_and_nested_oracle_in_run_export": (
        "B",
        "Run export",
        "Trạng thái thực thi và oracle lồng",
        "execution_duration={last}, generation_success_rate=0.0, CSV có 137 trường và oracle.",
    ),
    "python_upload_preflight_allows_filename": (
        "N",
        "OPTIONS /sources",
        "CORS preflight cho upload Python có X-Filename",
        "HTTP 200 cho origin localhost:5173, cho phép X-Filename.",
    ),
}


def new_case(case_id, node, duration):
    name = node.partition("[")[0].split("::")[-1].removeprefix("test_")
    kind, target, inputs, expected = NEW_CASES[name]
    param = node.partition("[")[2].removesuffix("]")
    if param:
        inputs += f"\nTham số: [{param}]"
    if name == "only_asserting_tests_call_the_target" and param.endswith("-True"):
        kind = "N"
    expected = expected.replace("{last}", param.rsplit("-", 1)[-1])
    method = "BVA" if kind == "B" else "Regression"
    return Case(
        case_id,
        node,
        duration,
        target,
        method,
        kind,
        inputs,
        expected,
        "Theo assertion của ca kiểm thử.",
    )


def refresh_case(c):
    normalized = (
        '"a"*64 + "@" + "b"*63 + "." + "c"*63 + "." + "d"*63 + "." + "e"*60 + ".co"'
    )
    email = {
        "EM-04": '"a@b.co"',
        "EM-05": '"a"*64 + "@b.co"',
        "EM-06": normalized,
        "EM-07": '"a"*65 + "@b.co"',
        "EM-08": r'"\t" + '
        + normalized.replace('"b"', '"B"').replace('.co"', r'.CO\n"'),
    }
    targets = {
        "EXL-01": "ExecutionTriggerInput / ExecutionService.trigger",
        "EXL-02": "inspect_python",
        "EXL-03": "get_launcher / DisabledLauncher.run",
        "CLN-01": "ReportingService.delete_run_result",
        "CLN-02": "ArtifactCleanupWorker.process_item",
        "RET-01": "RetentionService.run_retention_cleanup",
        "RET-02": "export_project_backup / restore_project_backup",
    }
    if c.id in email:
        c.inputs = email[c.id]
        c.expected = normalized if c.id == "EM-08" else c.inputs
        c.exception = "Không"
        if c.id == "EM-07":
            c.expected, c.exception = (
                "Từ chối local part dài 65 ký tự.",
                "AppError AUTH_INVALID_INPUT",
            )
    elif c.id == "AUD-CSV-01":
        c.inputs = (
            "NaN, Infinity, lone surrogate ở giá trị và khóa JSON lồng, Unicode hợp lệ."
        )
        c.expected = (
            "Dòng lỗi có status='invalid', bỏ giá trị JSON lỗi và ghi reasons. "
            "Giữ tiếng Việt và emoji hợp lệ. JSONResponse serialize UTF-8 an toàn, HTTP 200."
        )
        c.exception = "Không"
    elif c.id == "UT-182":
        c.target = "AccountService.verify_email"
        c.inputs = (
            "Tài khoản chưa xác minh. Link xác minh bị thay thế sau khi kiểm tra, "
            "trước khi claim_token.\nTham số: [verify]"
        )
        c.expected = "Phát sinh AUTH_INVALID_TOKEN. email_verified_at=None."
    elif c.id == "UT-183":
        c.target = "AccountService.reset_password"
        c.inputs = (
            "Tài khoản đã xác minh email. Link đặt lại mật khẩu bị thay thế sau khi kiểm tra, "
            "trước khi claim_token.\nTham số: [reset]"
        )
        c.expected = "Phát sinh AUTH_INVALID_TOKEN. Tài khoản đã xác minh giữ nguyên auth_epoch=0."
    elif c.id == "UT-211":
        c.target = "SessionService.refresh"
        c.inputs = (
            "Hai luồng SQLite đồng thời gọi refresh + refresh (replay) trên cùng cặp token."
            "\nTham số: [refresh]"
        )
        c.expected = (
            "Một refresh thành công, lần còn lại nhận AUTH_SESSION_INVALID. "
            "Chỉ còn một phiên hoạt động, không ghi auth.logged_out và không thể dùng lại token cũ."
        )
    elif c.id == "UT-212":
        c.inputs = (
            "Hai luồng SQLite đồng thời gọi refresh + logout trên cùng cặp token."
            "\nTham số: [logout]"
        )
        c.expected = (
            "Chỉ một thao tác thành công, thao tác kia nhận AUTH_SESSION_INVALID. "
            "Nếu refresh thắng thì còn một phiên. Nếu logout thắng thì không còn phiên và có auth.logged_out."
        )
    elif c.id == "UT-344":
        c.inputs = c.inputs.replace("1254/TIMEOUT", "1254/4/TIMEOUT")
        c.expected = c.expected.replace("1.25s", "1.254s và 0.004s")
    elif c.id == "UT-505":
        c.inputs = (
            'Dòng 10 có JSON null, dòng 11 có chuỗi JSON "null", dòng 12 thiếu giá trị.'
        )
        c.expected = (
            "DATASET_UNVERIFIED giữ JSON null là 'null' và chuỗi \"null\" là '\"null\"'. "
            "Giá trị thiếu có source=UNAVAILABLE và expected_output=None."
        )
    elif c.id == "UT-489":
        c.inputs = (
            "JUnit XML 4.000.023 byte (~4 MB), vượt giới hạn 2 MiB."
            "\nTham số: [<testsuite><testcase name='t'/> × 200000</testsuite>]"
        )
        c.expected = (
            "parse_junit_xml phát sinh JUnitError do báo cáo vượt giới hạn kích thước."
        )
        c.exception = "JUnitError"
    elif c.id == "UT-086":
        c.target = "parse_csv / map_rows"
        c.inputs = r"SRS v1.2, CSV hai cột: name,note\nf\ng,ok\nh,x,extra\n. Mapping function_name=name."
        c.expected = (
            "Giữ dòng vật lý 2, 3, 4. csv_error ở dòng 2 và 4 lần lượt là "
            "'CSV row must contain 2 columns, got 1' và 'CSV row must contain 2 columns, got 3'. "
            "Dòng 3 có csv_error=None."
        )
        c.exception = "Không"
    elif "test_structurally_invalid_csv_has_field_errors[" in c.node:
        data, field = c.param.rsplit("-", 1)
        c.inputs = f"CSV dạng bytes: {data or '(rỗng)'}"
        c.expected, c.exception = f"CSV_SCHEMA, trường lỗi {field}.", "AppError"
    elif "test_csv_endpoints_report_encoding_and_schema_errors[" in c.node:
        data, action = c.param.rsplit("-", 1)
        c.inputs = f"POST /datasets/{action} với CSV {data}"
        error = (
            "INPUT_INVALID, mapping.function_name" if c.id == "BB-034" else "CSV_SCHEMA"
        )
        c.expected = f"HTTP 422 {error}. Không lưu dataset."
    elif c.id == "BB-085":
        c.inputs = "CSV có dòng thiếu cột, hợp lệ và thừa cột tại dòng vật lý 2, 3, 4."
        c.expected = (
            "Preview 200 đếm 3 dòng, import 201. Dòng 2 và 4 invalid với lý do sai số cột, "
            "dòng 3 valid với nguồn embedded."
        )
    elif "test_csv_preview_and_import_reject_malformed_csv_with_422[" in c.node:
        c.inputs = f"Preview và import CSV lỗi, tham số [{c.param}]."
        error = (
            "CSV_SCHEMA khi preview, INPUT_INVALID và mapping.function_name khi import"
            if c.id == "BB-084"
            else "CSV_SCHEMA"
        )
        c.expected = f"HTTP 422 {error}, fields chứa {c.param.rsplit('-', 1)[-1]}. Không lưu dataset."
    elif c.id.startswith("EVL-") and int(c.id[-2:]) >= 7:
        metric = c.inputs.split("'")[1]
        c.target = (
            "score_mutation_results"
            if metric == "mutation_score"
            else f"score_{metric}"
        )
        c.expected = (
            "Phân biệt điểm đo 0 với N/A khi không đủ dữ liệu hoặc không thể thực thi."
        )
        if metric in ("syntax_validity", "pytest_collection"):
            c.expected += " Giữ FAILED và TIMEOUT."
        elif metric == "runtime_pass_rate":
            c.expected += " Giữ FAILED."
        elif metric == "execution_duration":
            c.expected += " Giữ TIMEOUT."
    elif c.id in targets:
        c.target = targets[c.id]
    if c.id.startswith("EM-") and c.exception.startswith("AppError"):
        c.exception = "AppError AUTH_INVALID_INPUT, email: Enter a valid email address"
    if c.id.startswith("PW-") and c.exception == "AppError":
        field = "new_password" if c.id == "PW-13" else "password"
        c.exception = f"AppError AUTH_INVALID_INPUT, {field}: Password must contain 12 to 1024 characters"


def match_cases(sheet, results):
    # These four replacement tests cover the changed CSV contract in 3cd89fc.
    replacements = {
        "BB-035": r'backend/tests/integration/test_datasets_api.py::test_csv_endpoints_report_encoding_and_schema_errors[name,note\nf,"missing end\n-preview]',
        "BB-036": r'backend/tests/integration/test_datasets_api.py::test_csv_endpoints_report_encoding_and_schema_errors[name,note\nf,"missing end\n-import]',
        "BB-085": "backend/tests/integration/test_sprint2_python_csv_boundary.py::test_csv_import_preserves_short_and_long_rows_with_reasons",
        "UT-086": "backend/tests/unit/test_csv_import.py::test_inconsistent_width_is_a_row_error_with_physical_line",
    }
    left = dict(results)
    groups = {"BB": [], "UT": [], "lab3": []}
    for row in sheet.iter_rows(min_row=5, values_only=True):
        case_id = row[0]
        if case_id == "UT-087":
            continue
        key = replacements.get(case_id, row[10].split("\n")[-1])
        if case_id == "UT-489":
            matches = [n for n in left if n.startswith(key)]
            require(len(matches) == 1, "UT-489 prefix does not identify a unique test")
            key = matches[0]
        require(key in left, f"No unique live test for {case_id}")
        case = Case(case_id, key, left.pop(key), *row[1:7])
        refresh_case(case)
        prefix = case_id.split("-")[0]
        groups[prefix if prefix in ("BB", "UT") else "lab3"].append(case)

    serial = {"BB": 339, "UT": 728}
    for key, elapsed in left.items():
        prefix = "UT" if key.startswith("backend/tests/unit/") else "BB"
        case_id = f"{prefix}-{serial[prefix]:03d}"
        groups[prefix].append(new_case(case_id, key, elapsed))
        serial[prefix] += 1
    require(
        serial == {"BB": 357, "UT": 809},
        "Unexpected additions to the committed catalogs",
    )
    cases = {c.id: c for group in groups.values() for c in group}
    require(
        len(cases) == TOTAL and {c.node for c in cases.values()} == results.keys(),
        "Case IDs and JUnit are not bijective",
    )
    require(len({c.file for c in groups["UT"]}) == 37, "Expected 37 unit test files")
    return cases


# The first case identifies the primary Function sheet. Related regressions may
# live on other sheets, so links are resolved by case ID, never by column offset.
@dataclass(frozen=True)
class Regression:
    cases: str
    file: str
    introduced: str
    fixed: str
    actual: str
    expected: str
    severity: str = "Serious"
    priority: str = "High"
    type: str = "Coding Logic"


def regressions(cases):
    def added(filename):
        return " ".join(
            c.id
            for c in cases.values()
            if c.id.startswith("UT-")
            and int(c.id[3:]) >= 728
            and c.file.endswith(f"/test_{filename}.py")
        )

    return [
        Regression(
            "UT-141 P1-01",
            "api/v1/router.py:32-33",
            "5b1932d",
            "3713f9f",
            "System info returned scaffold metadata",
            "Return the FastAPI name and version",
            "Medium",
            "Medium",
        ),
        Regression(
            "UT-588 UT-590",
            "core/logging.py:131-152",
            "9c0fecd",
            "faadebb",
            "Clearing record.args broke Uvicorn access logging",
            "Preserve the sanitized formatter arguments",
        ),
        Regression(
            "UT-477",
            "infrastructure/sandbox/launcher.py:79-109,167-168",
            "d1bf0b4",
            "e606448",
            "Waiting before draining the pipe could block large output",
            "Drain concurrently with a bounded buffer and retain the JUnit tail",
        ),
        Regression(
            "UT-480",
            "infrastructure/sandbox/launcher.py:176-185",
            "d1bf0b4",
            "e606448",
            "A cancellation callback exception skipped container cleanup",
            "Terminate the container in finally",
        ),
        Regression(
            "UT-484",
            "infrastructure/sandbox/launcher.py:131-143",
            "d1bf0b4",
            "e606448",
            "Cleanup ignored every exit code 1",
            "Ignore only a missing container and report daemon failures",
        ),
        Regression(
            "UT-490",
            "infrastructure/sandbox/results.py:51-61",
            "d1bf0b4",
            "e606448",
            "Multiple markers selected the first JUnit report",
            "Reject ambiguous reports with JUnitError",
        ),
        Regression(
            "UT-497 UT-498 UT-499",
            "infrastructure/sandbox/results.py:123-128",
            "d1bf0b4",
            "e606448",
            "JUnit counts could contradict the pytest exit code",
            "Reject conflicts including an empty suite with exit code 0",
        ),
        Regression(
            "UT-268 UT-269 UT-270",
            "modules/datasets/csv_import.py:114-133",
            "762cf92",
            "38f99aa",
            "CSV mapping accepted lone surrogates or NaN",
            "Require strict UTF-8 JSON and report a mapping error",
            "Medium",
        ),
        Regression(
            "AUD-CSV-01 UT-274",
            "modules/datasets/service.py:53-110",
            "b8da9f3",
            "38f99aa",
            "Lone surrogates broke UTF-8 serialization",
            "Flag the row as invalid, clear bad values and serialize JSONResponse safely",
        ),
        Regression(
            "UT-182 UT-183",
            "modules/auth/account_service.py:93-108, repository.py:99-105",
            "6339f66",
            "d570c86",
            "A superseded link could still be used after validation",
            "Atomically claim only an unused, current, unexpired link",
            type="Business Logic",
        ),
        Regression(
            "UT-211 UT-212 UT-213",
            "modules/auth/repository.py:74-90, session_service.py:77,107",
            "6339f66",
            "d570c86",
            "Concurrent refresh replay or competing refresh and logout calls could consume the same SQLite session twice",
            "Allow one claim and recheck the auth epoch in SQL",
            type="Business Logic",
        ),
        Regression(
            "UT-233 UT-234 UT-235 EM-07",
            "modules/auth/validation.py:31-46",
            "6339f66",
            "d570c86",
            "Oversized email parts passed validation",
            "Return AUTH_INVALID_INPUT for local >64, label >63 or domain >255",
            "Medium",
            type="Business Logic",
        ),
        Regression(
            "UT-627",
            "modules/sources/policy.py:83-89",
            "e6848f3",
            "d570c86",
            "Direct-call checks missed aliases of forbidden builtins",
            "Reject forbidden references at AST Load",
        ),
        Regression(
            "UT-344",
            "modules/evaluation/eligibility.py:506-515",
            "bec0c0f",
            "3cd89fc",
            "1254 ms and 4 ms rounded to 1.25 s and 0 s",
            "Preserve 1.254 s and 0.004 s",
            "Medium",
            "Medium",
        ),
        Regression(
            "UT-505",
            "modules/execution/oracle.py:96-102",
            "bec0c0f",
            "3cd89fc",
            'The JSON string "null" was indistinguishable from null',
            "Distinguish string, JSON null and missing input",
        ),
        Regression(
            added("secret_redaction") + " UT-761",
            "core/logging.py:37-116",
            "3cd89fc",
            "4c13253",
            "Redaction corrupted Python key= arguments and missed duplicate or nested JSON keys",
            "Preserve Python arguments and mask all sensitive JSON values",
        ),
        Regression(
            added("backup_integrity"),
            "modules/audit/backup.py:145-147,627-641, backup_links.py:103-111",
            "3cd89fc",
            "4c13253",
            "Remapping frozen_rows changed prompt SHA-256 and export kept sensitive unmapped CSV headers",
            "Keep frozen dataset IDs and prompt hashes, omit unsafe CSV",
        ),
        Regression(
            added("evaluation_metrics"),
            "modules/evaluation/validity.py:58-69,422-429; backend/app/modules/evaluation/service.py:353-365,380-385",
            "bec0c0f",
            "4c13253",
            "The parser treated JSON wrappers with blank modules as Python and evaluation counted non-Python JSON as a test artifact",
            "Reject empty test modules and exclude schema-valid JSON without extracted Python from syntax scoring (N/A)",
        ),
    ]


def put_row(sheet, row, values, start=1):
    for col, value in enumerate(values, start):
        sheet.cell(row, col).value = value[:32760] if isinstance(value, str) else value


def copy_row(sheet, source, dest, width):
    for col in range(1, width + 1):
        sheet.cell(dest, col)._style = copy(sheet.cell(source, col)._style)
    sheet.row_dimensions[dest].height = sheet.row_dimensions[source].height


# Split at module boundaries where possible, keeping all 15 template columns usable.
ADDITIONS = [
    (
        "audit_coverage",
        12,
        "Audit và trợ giúp sao lưu",
        "audit_bounds_and_backup_helpers",
    ),
    ("audit_coverage", 8, "Vault, email và tác vụ nền", "audit_vault_smtp_and_jobs"),
    (
        "backup_integrity",
        14,
        "An toàn và toàn vẹn bản sao lưu",
        "backup_csv_and_frozen_prompts",
    ),
    ("evaluation_metrics", 7, "Đánh giá và metric", "evaluation_json_artifacts"),
    ("secret_redaction", 15, "Bảo mật và che khóa", "secret_redaction (1/2)"),
    ("secret_redaction", 4, "Bảo mật và che khóa", "secret_redaction (2/2)"),
    ("srs_compliance", 14, "Tuân thủ SRS v1.2", "srs_inputs_retention_and_security"),
    ("srs_compliance", 7, "Tuân thủ SRS v1.2", "srs_output_schema_and_assertions"),
]


def extend_catalog(book, cases):
    listing, report = book["FunctionList"], book["Test Report"]
    next_id = 728
    for number, (module, size, requirement, name) in enumerate(ADDITIONS, 77):
        group = [cases[f"UT-{i}"] for i in range(next_id, next_id + size)]
        require(
            size <= 15 and all(c.file.endswith(f"test_{module}.py") for c in group),
            f"Unexpected unit order for {name}",
        )
        next_id += size
        template = book["Function75"]
        sheet = book.copy_worksheet(template)
        sheet.title = f"Function{number}"
        sheet.data_validations = deepcopy(template.data_validations)
        sheet.conditional_formatting = deepcopy(template.conditional_formatting)
        sheet.views = deepcopy(template.views)
        code = f"BE-{module.upper()}-{number}"
        sheet["C2"], sheet["L2"] = code, name
        sheet["C3"], sheet["L3"] = "Chưa cung cấp", "Tự động bằng pytest"
        sheet["C5"] = (
            f"{requirement}. Kiểm tra {name} theo SRS v1.2. LOC tính theo các hàm kiểm thử."
        )
        sheet["A45"] = f"{name} · điều kiện và kết quả chi tiết"
        for i in range(15):
            sheet.cell(9, 6 + i).value = group[i].id if i < size else None
            sheet.cell(15 + i, 2).value = group[i].target if i < size else None
            if i < size:
                sheet.row_dimensions[15 + i].height = max(
                    42, sheet.row_dimensions[15].height
                )
                sheet.row_dimensions[47 + i].height = 140
        row = 10 + number
        copy_row(listing, 86, row, 8)
        put_row(
            listing,
            row,
            [
                number,
                requirement,
                "Nhóm hàm/module",
                name,
                code,
                sheet.title,
                None,
                "Fixture pytest và dịch vụ giả lập, không gọi dịch vụ live.",
            ],
        )
        copy_row(report, 122, 46 + number, 9)
        put_row(
            report,
            46 + number,
            [number, sheet.title]
            + [f"='{sheet.title}'!{col}7" for col in FORMULA_COLS],
        )
        summary = 15 if module in ("audit_coverage", "srs_compliance") else 14
        for col, ref in enumerate(FORMULA_COLS, 3):
            report.cell(summary, col).value += f"+'{sheet.title}'!{ref}7"
    require(next_id == 809, "Incomplete new unit catalog")


def adjust_legacy(book):
    email = book["Function1"]
    email["C5"] = (
        "normalize_email chuẩn hóa strip/lower. Kiểm tra local ≤64, label ≤63, "
        "domain ≤255, tổng ≤320 và TLD hợp lệ. Báo AUTH_INVALID_INPUT khi sai."
    )
    for row, label in [
        (19, "a@b.co (6)"),
        (20, "local=64"),
        (21, "len=320"),
        (23, "local=65"),
        (28, "trim 322→320"),
    ]:
        email.cell(row, 4).value = label
    book["Function11"]["B19"] = (
        "Hai luồng refresh + refresh đồng thời dùng cùng cặp token (replay)"
    )
    book["Function48"]["B28"] = (
        "parse_junit_xml từ chối payload JUnit XML vượt giới hạn kích thước (~4 MB)"
    )
    csv = book["Function20"]
    # Rebuild the diagonal condition matrix along with the shifted result columns.
    csv["B22"] = "Giữ số dòng vật lý khi thiếu hoặc thừa cột"
    for col in range(14, 20):
        csv.cell(9, col).value = csv.cell(9, col + 1).value
        csv.cell(col + 9, 2).value = csv.cell(col + 10, 2).value
    csv["T9"], csv["B29"] = None, None
    csv.row_dimensions[61].height = 19.5
    book["Function69"]["C5"] = (
        "Từ chối JSON không hợp lệ theo dòng, giữ Unicode hợp lệ và serialize UTF-8 an toàn."
    )


def source_map(sheet, group):
    # The two single-target sheets count production LOC. Grouped Lab 3 and
    # new Lab 4 suites count each test definition once, even when parametrized.
    paths = defaultdict(set)
    if sheet.title in ("Function1", "Function2"):
        path = "backend/app/modules/auth/validation.py"
        paths[path].add(functions(path)[sheet["L2"].value])
    else:
        for case in group:
            paths[case.file].add(case.span)
    if sheet["C4"].value != "N/A" or sheet.title == "Function69":
        sheet["C4"] = sum(
            end - start + 1 for spans in paths.values() for start, end in spans
        )
    return "; ".join(
        f"{p}:{min(s[0] for s in spans)}-{max(s[1] for s in spans)}"
        for p, spans in paths.items()
    )


def update_function(sheet, group, day, links):
    generic = sheet.title == "Function20" or int(sheet.title[8:]) > 76
    for i in range(15):
        col = 6 + i
        if generic:
            for r in (11, *range(15, 30), 32, 35, 37):
                sheet.cell(r, col).value = (
                    "O" if i < len(group) and r in (11, 15 + i, 32, 35, 37) else None
                )
        if i >= len(group):
            if generic:
                for r in (9, 39, 40, 41, 42):
                    sheet.cell(r, col).value = None
                for k in (1, 6):
                    sheet.cell(47 + i, k).value = None
            continue
        c = group[i]
        sheet.cell(39, col).value = c.kind
        sheet.cell(40, col).value = "P"
        sheet.cell(41, col).value = day
        sheet.cell(41, col).number_format = "yyyy-mm-dd"
        sheet.cell(42, col).value = ", ".join(links.get(c.id, [])) or None
        subject = sheet.cell(15 + i, 2).value if int(sheet.title[8:]) > 2 else c.target
        detail = (
            f"Ca: {subject or c.target}\nInput: {c.inputs}\nExpected: {c.expected}\n"
            f"Exception: {c.exception}\nKết quả: PASS ({day}).\nNguồn: {c.source}"
        )
        sheet.cell(47 + i, 1).value = f"{c.id} · {c.method} / {c.kind}"
        sheet.cell(47 + i, 6).value = detail[:32760]


def build_lab2(cases, regressions, run, cov, day, revision):
    book = baseline(LAB2)
    adjust_legacy(book)
    extend_catalog(book, cases)
    listing, report, cover = book["FunctionList"], book["Test Report"], book["Cover"]
    n = 76 + len(ADDITIONS)
    links = defaultdict(list)
    for idx, regression in enumerate(regressions, 1):
        for case_id in regression.cases.split():
            links[case_id].append(f"UD-{idx:03d}")
    by_id = {}
    kinds = Counter()
    for number in range(1, n + 1):
        sheet = book[f"Function{number}"]
        ids = [cell.value for cell in sheet[9][5:20] if cell.value]
        group = [cases[key] for key in ids]
        require(
            1 <= len(group) <= 15
            and not by_id.keys() & set(ids)
            and len(set(ids)) == len(ids),
            f"Duplicate or missing cases in {sheet.title}",
        )
        by_id.update(dict.fromkeys(ids, sheet))
        kinds.update(c.kind for c in group)
        update_function(sheet, group, day, links)
        listing.cell(
            10 + number, 7
        ).value = f"{len(ids)} ca. {source_map(sheet, group)}"
        require(
            all(
                sheet[f"{col}7"].value == book["Function1"][f"{col}7"].value
                for col in FORMULA_COLS
            ),
            f"Damaged formulas in {sheet.title}",
        )
        require(
            sheet.title
            == listing.cell(10 + number, 6).value
            == report.cell(46 + number, 2).value,
            f"Broken index for {sheet.title}",
        )
    units = {key for key in cases if key.startswith("UT-")}
    require(
        len(by_id) == 870
        and units <= by_id.keys()
        and links.keys() <= by_id.keys()
        and set(kinds) == set("NAB")
        and not any(k.startswith("BB-") for k in by_id),
        "Inconsistent Lab 2 evidence",
    )
    listing["E7"] = (
        f"Python 3.12, pytest, SQLite tạm và mock. 807 unit backend trên 37 file + "
        f"63 ca Lab 3 = 870 ca (Function1–Function{n}). LOC cho nhóm có số liệu "
        "được tính theo các hàm kiểm thử riêng biệt."
    )
    cover["B6"], cover["F6"], cover["F7"] = "TQL_LAB2_UTC_v1.6", day, "v1.6"
    copy_row(cover, 15, 16, 6)
    put_row(
        cover,
        16,
        [
            day,
            "v1.6",
            "Lab 4 – Perform Automation Test and Report",
            "M",
            "870/870 Passed. +81 ca SRS v1.2, audit, redaction, backup và metric (UT-728..UT-808). "
            "Gộp UT-086/087 theo 3cd89fc. Liên kết 18 lỗi đã xác minh tại hàng 42.",
            f"{revision}, {LOG}.xls",
        ],
    )
    cover.row_dimensions[16].height = 110
    report["B6"], report["F6"] = "TQL_LAB2_REPORT_v1.6", day
    report["B7"] = (
        f"Lab 4 ngày {day} tại {revision}. 870 ca (807 unit + 63 Lab 3), "
        f"870 Passed, 0 Failed, 0 Untested. Toàn bộ {run['passed']:,}/{run['total']:,} PASS. "
        f"Coverage statement {cov['statement_pct']:.2f}%, branch {cov['branch_pct']:.2f}%, "
        f"combined {cov['combined_pct']:.2f}%. Unit Test Defect Log ghi 18 lỗi unit "
        "lịch sử đã xác minh Closed."
    )
    report.row_dimensions[7].height = 100
    metadata = dict(
        version="v1.6",
        document_code=cover["B6"].value,
        report_code=report["B6"].value,
        function_sheets=n,
        total_cases=len(by_id),
        passed=len(by_id),
        failed=0,
        untested=0,
        normal=kinds["N"],
        abnormal=kinds["A"],
        boundary=kinds["B"],
        new_unit_cases_added=81,
        new_unit_case_range="UT-728..UT-808",
        consolidated_cases=["UT-087 merged into UT-086 per 3cd89fc"],
    )
    return book, metadata, by_id


@cache
def routes(filename):
    require(
        filename.startswith("backend/app/") and ".." not in Path(filename).parts,
        "Invalid API source path",
    )
    tree = ast.parse((ROOT / filename).read_bytes())
    result = []
    for fn in tree.body:
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in fn.decorator_list:
                if (
                    isinstance(dec, ast.Call)
                    and isinstance(dec.func, ast.Attribute)
                    and dec.args
                    and isinstance(dec.args[0], ast.Constant)
                ):
                    result.append((dec.func.attr.upper(), dec.args[0].value, fn.lineno))
    return result


def refresh_routes(report):
    for row in range(36, 52):
        cell = report.cell(row, 3)
        if not cell.value.startswith("{"):
            continue
        entries = []
        for line in cell.value.splitlines():
            entry = json.loads(line)
            candidates = [
                (len(path), number)
                for method, path, number in routes(entry["file"])
                if method == entry["method"] and entry["path"].endswith(path)
            ]
            require(candidates, f"Unknown route in Test Report!C{row}")
            entry["line"] = max(candidates)[1]
            entries.append(entry)
            if entry["path"].endswith("/exports/runs.csv"):
                entries.append(
                    dict(entry, path=entry["path"].replace("runs.csv", "results.csv"))
                )
        cell.value = "\n".join(
            json.dumps(item, separators=(",", ":")) for item in entries
        )


def coverage_rows(report, files):
    old_last = report.max_row
    row = 56
    for path, data in sorted(files.items()):
        s = data["summary"]
        if not s["num_statements"]:
            continue
        row += 1
        if row > old_last:
            copy_row(report, old_last, row, 4)
        branch = (
            s["covered_branches"] / s["num_branches"] if s["num_branches"] else "N/A"
        )
        put_row(
            report,
            row,
            [
                path,
                s["covered_lines"] / s["num_statements"],
                branch,
                ", ".join(map(str, data["missing_lines"])) or "Không",
            ],
        )
    for unused in range(row + 1, old_last + 1):
        put_row(report, unused, [None] * 4)


REVIEW = [
    (
        "BE-01",
        "System info từng trả dữ liệu scaffold.",
        "backend/app/api/v1/router.py:32-33",
        "Đã sửa trong 3713f9f. UT-141 và P1-01 PASS, trả name và version của FastAPI.",
    ),
    (
        "BE-02",
        "Upload nguồn trả lỗi 413/415 với detail {code,message,fields}.",
        "backend/app/modules/sources/router.py:59-62,81,88",
        "d570c86 chuẩn hóa nội dung. Helper _upload_error vẫn dùng HTTPException để giữ 413/415. "
        "Chưa có unit test trực tiếp cho helper.",
    ),
    (
        "BE-03",
        "Redis readiness chỉ đặt socket_connect_timeout=2, chưa giới hạn thời gian đọc.",
        "backend/app/main.py:42",
        "Còn rủi ro khi Redis đã kết nối nhưng không phản hồi. Chưa chạy thử Redis live.",
    ),
    (
        "BE-04",
        "Lone surrogate trong JSON từng làm hỏng bước mã hóa UTF-8.",
        "backend/app/modules/datasets/service.py:53-110,122",
        "Đã sửa trong 38f99aa. AUD-CSV-01 và UT-274 PASS, dòng lỗi bị đánh dấu invalid và phản hồi JSON an toàn.",
    ),
]


def build_lab3(book, cases, evidence, files, ratios):
    cover, sheet, report = book["Cover"], book["Case Results"], book["Test Report"]
    run, cov = evidence["pytest_execution"], evidence["coverage"]
    day, branch = evidence["execution_date"], evidence["branch"]
    revision = branch + "@" + evidence["head_commit"]
    timestamp = run["junit_timestamp"]
    lines, total = cov["statements_covered"], cov["statements_total"]
    branches, possible = cov["branches_covered"], cov["branches_total"]
    counts = "1,160 backend (353 integration + 807 unit trên 37 file) + 90 ca Lab 3"
    coverage = (
        f"Statement {ratios[0]:.2%} ({lines:,}/{total:,}), "
        f"Branch {ratios[1]:.2%} ({branches:,}/{possible:,}), "
        f"Combined {ratios[2]:.2%} ({lines + branches:,}/{total + possible:,})"
    )
    cover["B5"] = (
        f"SRS v1.2, migration 20261218_0017. {counts} = {len(cases):,} ca tự động đã chạy."
    )
    cover["B6"], cover["B7"] = revision, evidence["backend_snapshot_sha256"]
    cover["B8"], cover["B9"] = (
        "Python 3.12 / pytest / JUnit / coverage.py --branch",
        timestamp,
    )
    cover["B11"] = (
        f"{run['passed']} PASS, 0 FAIL, 0 SKIPPED. Phạm vi unit/integration/Lab 3 loại 12 ca live."
    )
    cover["B12"] = COMMAND
    cover.row_dimensions[12].height = 105
    cover["B13"] = (
        f"Lab 4 trên {branch}. SQLite tạm và mock, không gọi dịch vụ live. "
        "SANDBOX_DISABLED, TBD-04 chưa duyệt."
    )
    cover["B14"] = coverage
    cover["B15"] = "Lịch sử Lab 3, chưa chạy lại trong Lab 4. " + cover["B15"].value
    cover["B16"] = day

    sheet["A3"] = (
        f"{timestamp} · Lab 4 · {len(cases):,} ca · {run['passed']:,} PASS, 0 FAIL, 0 SKIPPED"
    )
    previous = sheet.max_row
    for row, c in enumerate(cases.values(), 5):
        if row > previous:
            copy_row(sheet, previous, row, 11)
        put_row(
            sheet,
            row,
            [
                c.id,
                c.target,
                c.method,
                c.kind,
                c.inputs,
                c.expected,
                c.exception,
                f"JUnit {day}\nCác assertion đã đạt.",
                "PASS",
                c.duration,
                c.source,
            ],
        )
        sheet.cell(row, 10).number_format = "0.000"
    last = 4 + len(cases)
    formatting = sheet.conditional_formatting
    old_range = f"I5:I{previous}"
    rules = formatting[old_range]
    del formatting[old_range]
    for rule in rules:
        formatting.add(f"I5:I{last}", rule)
    report["A4"] = (
        f"Lab 4 · {day} · {branch}@{evidence['head_commit'][:7]} · "
        f"{run['passed']:,}/{run['total']:,} PASS. {counts}."
    )
    report.row_dimensions[4].height = 48
    report["B7"] = f"=COUNTA('Case Results'!A5:A{last})"
    for row, state in [(8, "PASS"), (9, "FAIL")]:
        report[f"B{row}"] = f"=COUNTIF('Case Results'!I5:I{last},\"{state}\")"
    report["B10"], report["B11"] = run["errors"], run["skipped"]
    report["B12"] = '=IF(B7=0,"N/A",B8/B7)'
    report["B13"], report["B14"], report["B15"] = ratios
    report["B16"], report["C16"] = 12, "Lab 3 + tests/unit + tests/integration"
    report["A16"] = "Live excluded"
    report["B17"], report["B18"], report["B19"] = (
        run["duration_seconds"],
        COMMAND,
        timestamp,
    )
    report["B17"].number_format = "0.000"
    report["C18"] = "pytest + pytest-cov"
    report.row_dimensions[18].height = 155
    report["B20"] = evidence["lab3_script_sha256"]
    size = evidence["backend_app_file_count"]
    report["B21"], report["C21"] = (
        f"PASS · All checks passed! ({day})",
        "ruff check backend/app backend/tests",
    )
    report["B22"] = f"PASS · Success: no issues found in {size} source files ({day})"
    report["C22"], report["D22"] = "mypy app", "Kiểm tra kiểu tĩnh từ thư mục backend."
    report["B23"] = (
        f"False (unchanged_after_audit=True, {size} files SHA-256 "
        f"{evidence['backend_snapshot_sha256']} verified before/after)"
    )
    report["C23"], report["D23"] = (
        "unit-execution-evidence.json",
        f"{size} tệp Python app trùng SHA-256 trước và sau.",
    )
    report.row_dimensions[23].height = 80
    notes = [
        (f"JUnit tests={len(cases)}", counts),
        ("JUnit failures=0, errors=0", "Mọi testcase đều đạt."),
        ("JUnit failures=0", "Không có assertion thất bại."),
        ("JUnit errors=0", "Không có lỗi thiết lập hoặc thực thi."),
        ("JUnit skipped=0", "12 ca live nằm ngoài phạm vi lệnh chạy."),
        ("Passed / total", "Tỷ lệ đạt trên tổng số ca."),
        ("coverage.json", f"{lines}/{total} câu lệnh đã chạy."),
        ("coverage.json --branch", f"{branches}/{possible} nhánh đã chạy."),
        ("coverage.py", f"({lines} + {branches}) / ({total} + {possible})"),
    ]
    for row, values in enumerate(notes, 7):
        put_row(report, row, values, 3)
    for row, values in enumerate(REVIEW, 28):
        put_row(report, row, values)
    refresh_routes(report)
    coverage_rows(report, files)
    return dict(
        total_cases=len(cases),
        passed=run["passed"],
        failed=run["failed"],
        integration_cases=run["breakdown"]["integration"],
        unit_cases=run["breakdown"]["unit"],
        lab3_cases=run["breakdown"]["lab3"],
    )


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
    "D": "User Interface,Business Logic,Feature missing,Coding Logic",
    "E": "Fatal,Serious,Medium,Cosmetic",
    "F": "Immediately,High,Medium,Low",
    "G": "Open,Pending,Closed",
}
THIN = Side(style="thin", color="FF000000")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def blank_log():
    book = Workbook()
    sheet = book.active
    sheet.title = "Defects"
    sheet.sheet_format.defaultColWidth = 9.13671875
    sheet.sheet_format.defaultRowHeight = 12.75
    for key, last, width in [
        ("A", 1, 10.56),
        ("B", 2, 12.99),
        ("C", 3, 41.28),
        ("D", 4, 21.42),
        ("E", 7, 13.99),
        ("H", 8, 14.99),
        ("I", 257, 9.14),
    ]:
        dim = sheet.column_dimensions[key]
        dim.min, dim.max, dim.width = ord(key) - 64, last, width
    for row, height in enumerate([12.75, 18, 21], 1):
        sheet.row_dimensions[row].height = height
    sheet["A1"] = "Bug list"
    for key in ("A1", "D2", "E2"):
        cell = sheet[key]
        cell.font = Font(name="Arial", size=12, bold=True, color="FF000000")
        cell.alignment = Alignment(
            horizontal="left" if key == "A1" else "general",
            vertical="center",
            wrap_text=True,
        )
        cell.border = Border(bottom=THIN)
    sheet.merge_cells("A1:C2")
    put_row(sheet, 3, HEADERS)
    for cell in sheet[3]:
        cell.font = Font(name="Tahoma", size=10, bold=True, color="FFFFFFFF")
        cell.alignment = Alignment(
            horizontal="center", vertical="center", wrap_text=True
        )
        cell.border = BOX
        cell.fill = PatternFill("solid", fgColor="FF000080")
    return book


def build_log(template, items, by_id, day, commit):
    book = load_workbook(template) if template.is_file() else blank_log()
    sheet = book["Defects"]
    require(
        book.sheetnames == ["Defects"]
        and sheet["A1"].value == "Bug list"
        and "A1:C2" in sheet.merged_cells
        and tuple(c.value for c in sheet[3]) == HEADERS,
        "Unexpected defect template",
    )
    if sheet.max_row > 3:
        sheet.delete_rows(4, sheet.max_row - 3)
    sheet.data_validations.dataValidation.clear()
    for col, values in ENUMS.items():
        dv = DataValidation(
            type="list",
            formula1=f'"{values}"',
            errorStyle="stop",
            showErrorMessage=True,
            showDropDown=False,
            showInputMessage=False,
        )
        dv.allow_blank = True
        dv.add(f"{col}4:{col}{3 + len(items) + 10}")
        sheet.add_data_validation(dv)
    entries = []
    font = Font(name="Tahoma", size=10, bold=False, italic=False, color="FF000000")
    for row, item in enumerate(items, 4):
        defect_id = f"UD-{row - 3:03d}"
        ids = item.cases.split()
        owner = by_id[ids[0]]
        code, name = owner["C2"].value, owner["L2"].value
        source = f"backend/app/{item.file}"
        labels = [key for key in ids if key.startswith("UT-")]
        labels.extend("Lab3 " + key for key in ids if not key.startswith("UT-"))
        description = (
            f"[{owner.title} | {code} | {name}] Case ID: {', '.join(labels)} | File: {source} | "
            f"Historical unit defect (introduced {item.introduced}, fixed in {item.fixed}; "
            f"retested PASS on {day} at {commit[:7]}).\nActual: {item.actual}.\nExpected result: {item.expected}."
        )
        values = [
            defect_id,
            owner.title,
            description,
            item.type,
            item.severity,
            item.priority,
            "Closed",
            day,
        ]
        require(
            all(
                value in options.split(",")
                for value, options in zip(values[3:7], ENUMS.values())
            ),
            f"Invalid defect classification for {defect_id}",
        )
        put_row(sheet, row, values)
        sheet.row_dimensions[row].height = 66
        for cell in sheet[row]:
            cell.font = font
            cell.fill = PatternFill()
            cell.border = BOX
            cell.alignment = Alignment(
                horizontal="left" if cell.column in (2, 3) else "center",
                vertical="top",
                wrap_text=True,
            )
        sheet.cell(row, 8).number_format = "d-mmm-yyyy"
        entries.append(
            dict(
                defect_id=defect_id,
                module=owner.title,
                function_code=code,
                function_name=name,
                case_ids=ids,
                file=source,
                introduced=item.introduced,
                fixed_in=item.fixed,
                actual=item.actual,
                expected_result=item.expected,
                description=description,
                type=item.type,
                severity=item.severity,
                priority=item.priority,
                status="Closed",
                created_date=day.isoformat(),
            )
        )
    require(len(entries) == 18, "Incomplete defect log")
    counts = {
        f"by_{key}": dict(Counter(item[key] for item in entries))
        for key in ("type", "severity", "priority", "module")
    }
    return book, dict(
        total_defects=len(entries),
        by_status={"Closed": len(entries), "Open": 0, "Pending": 0},
        **counts,
        defects=entries,
    )


def save_book(book, path, timestamp):
    """Keep identical evidence reproducible despite ZIP and openpyxl wall clocks."""
    stream = io.BytesIO()
    book.save(stream)
    stamp = datetime.fromisoformat(timestamp)
    with zipfile.ZipFile(stream) as original, zipfile.ZipFile(path, "w") as archive:
        for info in original.infolist():
            data = original.read(info)
            if info.filename == "xl/worksheets/sheet1.xml" and book.sheetnames == [
                "Defects"
            ]:
                # 3.1.2 overwrites allowBlank on reload with its alias's default
                # False. Keep the standard flag and mirror it for that reader.
                data = data.replace(
                    b' allowBlank="1"', b' allowBlank="1" allow_blank="1"'
                )
            if info.filename == "docProps/core.xml":
                data = re.sub(
                    rb"(<dcterms:(?:created|modified)\b[^>]*>)[^<]+",
                    lambda m: m[1]
                    + stamp.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ").encode(),
                    data,
                )
            info.date_time = stamp.timetuple()[:6]
            archive.writestr(info, data)


def embedded_convert(source, dest, profile):
    """LibreOfficeKit C API for workers where the CLI cannot open its local IPC socket."""
    from ctypes import CDLL, CFUNCTYPE, POINTER, c_char_p, c_int, c_void_p, cast

    # The stable Office and Document vtables start with nSize, destroy, then
    # documentLoad and saveAs respectively. Both operate on local file URLs.
    def method(obj, index, result, *args):
        table = cast(obj, POINTER(POINTER(c_void_p)))[0]
        return CFUNCTYPE(result, c_void_p, *args)(table[index])

    program = b"/usr/lib/libreoffice/program"
    library = CDLL(program + b"/libmergedlo.so")
    init = library.libreofficekit_hook_2
    init.argtypes, init.restype = [c_char_p, c_char_p], c_void_p
    office = init(program, profile.as_uri().encode())
    require(office, "Cannot initialize LibreOfficeKit")
    try:
        doc = method(office, 2, c_void_p, c_char_p)(office, source.as_uri().encode())
        require(doc, "LibreOfficeKit could not load the workbook")
        try:
            save = method(doc, 2, c_int, c_char_p, c_char_p, c_char_p)
            require(
                save(doc, dest.as_uri().encode(), dest.suffix[1:].encode(), None),
                "LibreOfficeKit conversion failed",
            )
        finally:
            method(doc, 1, None)(doc)
    finally:
        method(office, 1, None)(office)
    # The isolated worker has released both handles. Avoid a second teardown
    # of LibreOffice global state by the Python process's atexit handlers.
    os._exit(0)


def convert(source, dest, profile):
    env = dict(
        os.environ,
        SAL_USE_VCLPLUGIN="svp",
        GSETTINGS_BACKEND="memory",
        XDG_RUNTIME_DIR=str(profile / "runtime"),
        PYTHONPATH=str(Path(__file__).parent),
    )
    (profile / "runtime").mkdir(parents=True, exist_ok=True, mode=0o700)
    proc = subprocess.run(
        [
            "/usr/bin/libreoffice",
            "--headless",
            f"-env:UserInstallation={profile.as_uri()}",
            "--convert-to",
            dest.suffix[1:],
            "--outdir",
            str(dest.parent),
            str(source),
        ],
        env=env,
        timeout=120,
    )
    if proc.returncode or not dest.is_file():
        print("Using embedded headless LibreOfficeKit for", source.name, flush=True)
        subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                "import sys; from pathlib import Path; from build_unit_lab4 import embedded_convert; "
                "embedded_convert(*map(Path, sys.argv[1:]))",
                str(source),
                str(dest),
                str(profile),
            ],
            cwd=dest.parent,
            check=True,
            env=env,
            timeout=120,
        )


def publish(root, lab2, lab3, log, evidence):
    # Finish conversion before replacing either committed workbook.
    with tempfile.TemporaryDirectory(prefix="lab4-unit-", dir="/tmp") as tmp:
        stage = Path(tmp)
        for book, name in ((lab2, LAB2), (lab3, LAB3), (log, LOG + ".xlsx")):
            save_book(book, stage / name, evidence["generated_at"])
        binary = stage / (LOG + ".xls")
        convert(stage / (LOG + ".xlsx"), binary, Path("/tmp/lo_profile_unit_lab4"))
        require(
            binary.is_file()
            and binary.read_bytes().startswith(bytes.fromhex("D0CF11E0A1B11AE1")),
            "LibreOffice failed to create a BIFF8 workbook",
        )
        (stage / DOCS).mkdir(parents=True)
        for extension in (".xls", ".xlsx"):
            shutil.copyfile(
                stage / (LOG + extension),
                stage / DOCS / ("Unit Test Defect Log" + extension),
            )
        (stage / DOCS / "unit-execution-evidence.json").write_text(
            json.dumps(
                evidence, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False
            )
            + "\n",
            encoding="utf-8",
        )
        (root / DOCS).mkdir(parents=True, exist_ok=True)
        for path in stage.rglob("*"):
            if path == stage / (LOG + ".xlsx"):
                continue
            if path.is_file():
                shutil.copyfile(path, root / path.relative_to(stage))


def main():
    args = options()
    day = args.execution_date
    git(
        "diff",
        "--quiet",
        args.target_commit,
        "--",
        "backend/app",
        "backend/tests",
        AUTOMATION,
    )
    hashes, digest = snapshot()
    tracked = git(
        "ls-tree", "-r", "--name-only", args.target_commit, "--", "backend/app"
    )
    require(
        set(hashes) == {p for p in tracked.decode().splitlines() if p.endswith(".py")},
        "Backend file list differs from the target commit",
    )
    script_hash = hashlib.sha256((ROOT / AUTOMATION).read_bytes()).hexdigest()
    if args.run_pytest:
        RUNNER.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [sys.executable, *PYTEST_ARGS],
            cwd=ROOT,
            check=True,
            env={**os.environ, **RUN_ENV},
        )
    results, run = read_junit(args.junit_xml, day)
    files, cov, ratios = read_coverage(args.coverage_json, hashes, day)
    gates = static_gates(len(hashes))
    unchanged = hashes == snapshot()[0]
    require(unchanged, "Backend changed while collecting evidence")
    lab3 = baseline(LAB3)
    cases = match_cases(lab3["Case Results"], results)
    items = regressions(cases)
    revision = f"{args.target_branch}@{args.target_commit[:7]}"
    lab2, metadata, by_id = build_lab2(cases, items, run, cov, day, revision)
    log, defects = build_log(
        args.defect_template, items, by_id, day, args.target_commit
    )
    evidence = dict(
        generated_at=run["junit_timestamp"],
        execution_date=day.isoformat(),
        branch=args.target_branch,
        head_commit=args.target_commit,
        backend_app_file_count=len(hashes),
        backend_snapshot_sha256=digest,
        unchanged_after_execution=unchanged,
        lab3_script_sha256=script_hash,
        snapshot_verification=(
            "before and after pytest"
            if args.run_pytest
            else "target commit vs. workspace before and after evidence checks"
        ),
        pytest_execution=run,
        coverage=cov,
        static_gates=gates,
        lab2_workbook=metadata,
        unit_defect_log=defects,
    )
    evidence["lab3_workbook"] = build_lab3(lab3, cases, evidence, files, ratios)
    publish(args.output_root, lab2, lab3, log, evidence)
    print(
        f"Lab 4: {len(cases)} PASS, {len(by_id)} Lab 2 cases, {len(items)} Closed. {args.output_root}"
    )


if __name__ == "__main__":
    main()
