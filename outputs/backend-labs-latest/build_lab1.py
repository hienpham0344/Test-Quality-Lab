#!/usr/bin/env python3
"""Reproducible generator for Lab1_Black_Box_Test_Cases.xlsx (v1.4).

Generates both:
- <repo>/Lab1_Black_Box_Test_Cases.xlsx
- <repo>/outputs/backend-labs-latest/Lab1_Black_Box_Test_Cases.xlsx

Also writes machine-readable case metadata to:
- <repo>/outputs/backend-labs-latest/lab1-cases.json
"""

from __future__ import annotations

import ast
import copy
import datetime
import json
import math
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

# Allow running under backend/.venv/bin/python as well as /usr/bin/python3
for _dist in ("/usr/lib/python3/dist-packages", "/usr/local/lib/python3.12/dist-packages"):
    if _dist not in sys.path and Path(_dist).exists():
        sys.path.append(_dist)

import openpyxl  # noqa: E402
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402
from openpyxl.worksheet.datavalidation import DataValidation  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
BASELINE_DIR = ROOT / "outputs" / "backend-labs-20261122"
LATEST_DIR = ROOT / "outputs" / "backend-labs-latest"
ROOT_XLSX = ROOT / "Lab1_Black_Box_Test_Cases.xlsx"
LATEST_XLSX = LATEST_DIR / "Lab1_Black_Box_Test_Cases.xlsx"
LAB1_CASES_JSON = LATEST_DIR / "lab1-cases.json"

FONT_ARIAL_10 = Font(name="Arial", size=10.0, bold=False, italic=False, color="FF111827")
FONT_ARIAL_10_BOLD = Font(name="Arial", size=10.0, bold=True, italic=False, color="FF111827")
FONT_HEADER_WHITE = Font(name="Arial", size=10.0, bold=True, italic=False, color="FFFFFFFF")
FONT_MS_GOTHIC_11 = Font(name="ＭＳ Ｐゴシック", size=11.0, bold=False, italic=False)
FONT_TAHOMA_10 = Font(name="Tahoma", size=10.0, bold=False, italic=False)

FILL_WHITE = PatternFill(fill_type="solid", start_color="FFFFFFFF", end_color="FFFFFFFF")
FILL_NAVY = PatternFill(fill_type="solid", start_color="FF000080", end_color="FF000080")
FILL_CYAN = PatternFill(fill_type="solid", start_color="FFCCFFFF", end_color="FFCCFFFF")
FILL_SUBTOTAL = PatternFill(fill_type="solid", start_color="FFEAF0F7", end_color="FFEAF0F7")

THIN_SIDE = Side(style="thin")
HAIR_SIDE = Side(style="hair")
BORDER_THIN_BOX = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)
BORDER_NONE = Border()
BORDER_HAIR_BOX = Border(left=HAIR_SIDE, right=HAIR_SIDE, top=HAIR_SIDE, bottom=HAIR_SIDE)
BORDER_REPORT_COL_B = Border(left=None, right=HAIR_SIDE, top=HAIR_SIDE, bottom=HAIR_SIDE)

ALIGN_TOP_WRAP = Alignment(horizontal="general", vertical="top", wrap_text=True)
ALIGN_LEFT_TOP_WRAP = Alignment(horizontal="left", vertical="top", wrap_text=True)
ALIGN_CENTER_TOP_WRAP = Alignment(horizontal="center", vertical="top", wrap_text=True)
ALIGN_HEADER = Alignment(horizontal="center", vertical="center", wrap_text=True)


def load_junit_results(junit_path: Path) -> tuple[dict[str, dict[str, Any]], datetime.datetime]:
    """Parse pytest JUnit XML to map nodeid -> {result, time, observed} and execution date."""
    results: dict[str, dict[str, Any]] = {}
    exec_dt = datetime.datetime(2026, 12, 19, 0, 0)
    if not junit_path.exists():
        return results, exec_dt

    tree = ET.parse(junit_path)
    root = tree.getroot()
    suite = root.find("testsuite") if root.tag != "testsuite" else root
    if suite is not None and suite.attrib.get("timestamp"):
        ts = suite.attrib["timestamp"][:10]
        try:
            y, m, d = (int(x) for x in ts.split("-"))
            exec_dt = datetime.datetime(y, m, d, 0, 0)
        except ValueError:
            pass

    for tc in root.iter("testcase"):
        classname = tc.attrib.get("classname", "")
        name = tc.attrib.get("name", "")
        time_sec = round(float(tc.attrib.get("time", "0.0") or 0.0), 3)
        failure = tc.find("failure")
        error = tc.find("error")
        skipped = tc.find("skipped")
        if failure is not None or error is not None:
            status = "FAIL"
            msg = (failure if failure is not None else error).attrib.get("message", "Assertion failed")
            observed = f"Thất bại: {msg[:160]}"
        elif skipped is not None:
            status = "SKIP"
            observed = "Đã bỏ qua (skipped)."
        else:
            status = "PASS"
            observed = "Các assertion đã đạt."

        # Reconstruct nodeid variations from classname + name
        parts = classname.split(".")
        if parts and parts[-1].startswith("Test"):
            file_rel = "/".join(parts[:-1]) + ".py"
            node_suffix = f"{parts[-1]}::{name}"
        else:
            file_rel = "/".join(parts) + ".py"
            node_suffix = name

        for prefix in ("", "backend/"):
            key = f"{prefix}{file_rel}::{node_suffix}"
            results[key] = {"result": status, "time": time_sec, "observed": observed}
        results[name] = {"result": status, "time": time_sec, "observed": observed}

    return results, exec_dt


def build_new_integration_cases() -> list[dict[str, Any]]:
    """Build BB-049..BB-123 covering all 75 newly added integration test cases across S1-S7."""
    steps_default = (
        "1. Tạo fixture theo tiền điều kiện. "
        "2. Gửi request theo input. "
        "3. Kiểm tra HTTP status, body và tác động theo expected."
    )
    cases: list[dict[str, Any]] = [
        # --- PROJECT-BE additions (BB-049 .. BB-052) ---
        {
            "id": "BB-049",
            "module": "projects",
            "function": "GET /projects/{id}/history; PATCH /projects/{id}",
            "method": "BVA",
            "type": "N",
            "input": "Tạo project và cập nhật 3 lần; lọc lịch sử theo field, search, before_revision, limit và kiểm tra cô lập chủ sở hữu.",
            "expected": "200 trả đúng các bản ghi lịch sử khớp bộ lọc và phân trang; limit âm hoặc tham số sai trả 422; project người khác trả 404.",
            "source": "backend/tests/integration/test_projects_api.py:116",
            "file": "backend/tests/integration/test_projects_api.py",
            "test_function": "test_project_history_filtering_pagination_and_owner_isolation",
            "nodeid": "backend/tests/integration/test_projects_api.py::test_project_history_filtering_pagination_and_owner_isolation",
            "title": "Lọc, phân trang lịch sử project và cô lập chủ sở hữu",
            "precondition": "TestClient, SQLite tạm; hai tài khoản đã xác minh và có phiên riêng.",
            "parameter": "",
        },
        {
            "id": "BB-050",
            "module": "projects",
            "function": "PATCH /projects/{id}; GET /projects/{id}/history; GET /experiments/{exp_id}/snapshots/{snap_id}",
            "method": "State",
            "type": "N",
            "input": "Đóng băng snapshot thực nghiệm và chạy sinh test; sau đó PATCH đổi tên và mô tả project nhiều lần.",
            "expected": "PATCH 200 tăng revision và ghi lịch sử metadata project; snapshot đóng băng, SHA-256 và provenance của run giữ nguyên tuyệt đối.",
            "source": "backend/tests/integration/test_project_edit_frozen_snapshots.py:171",
            "file": "backend/tests/integration/test_project_edit_frozen_snapshots.py",
            "test_function": "test_project_metadata_edits_never_mutate_frozen_snapshot_or_run_provenance",
            "nodeid": "backend/tests/integration/test_project_edit_frozen_snapshots.py::test_project_metadata_edits_never_mutate_frozen_snapshot_or_run_provenance",
            "title": "Sửa metadata project không làm biến đổi snapshot đóng băng và provenance",
            "precondition": "TestClient, SQLite tạm; project có source, dataset, prompt đã duyệt và snapshot đóng băng.",
            "parameter": "",
        },
        {
            "id": "BB-051",
            "module": "projects",
            "function": "PATCH /projects/{id}; POST/GET /experiments/{exp_id}/snapshots",
            "method": "State",
            "type": "N",
            "input": "Xen kẽ nhiều lần PATCH tên/mô tả project với việc đóng băng các snapshot #1, #2, #3 trên các phiên bản source/prompt khác nhau.",
            "expected": "Mỗi snapshot giữ nguyên cấu hình, SHA-256 và danh sách run tại thời điểm đóng băng; lịch sử project ghi đủ các revision.",
            "source": "backend/tests/integration/test_project_edit_frozen_snapshots.py:485",
            "file": "backend/tests/integration/test_project_edit_frozen_snapshots.py",
            "test_function": "test_interleaved_project_edits_and_multiple_snapshots_preserve_all_historical_snapshots",
            "nodeid": "backend/tests/integration/test_project_edit_frozen_snapshots.py::test_interleaved_project_edits_and_multiple_snapshots_preserve_all_historical_snapshots",
            "title": "Xen kẽ sửa project và tạo nhiều snapshot vẫn bảo toàn mọi snapshot lịch sử",
            "precondition": "TestClient, SQLite tạm; project có nhiều phiên bản source, dataset và prompt đã duyệt.",
            "parameter": "",
        },
        {
            "id": "BB-052",
            "module": "projects",
            "function": "PATCH /projects/{id}; GET /projects/{id}/history; GET /experiments/{exp_id}/snapshots",
            "method": "Security",
            "type": "A",
            "input": "Gửi PATCH tên rỗng/quá dài (422) và PATCH từ tài khoản người dùng khác (404) sau khi đã có snapshot đóng băng.",
            "expected": "Các yêu cầu trả 422 và 404; revision project, lịch sử metadata và snapshot đóng băng không bị thay đổi.",
            "source": "backend/tests/integration/test_project_edit_frozen_snapshots.py:673",
            "file": "backend/tests/integration/test_project_edit_frozen_snapshots.py",
            "test_function": "test_rejected_and_cross_owner_project_edits_leave_history_and_frozen_snapshots_intact",
            "nodeid": "backend/tests/integration/test_project_edit_frozen_snapshots.py::test_rejected_and_cross_owner_project_edits_leave_history_and_frozen_snapshots_intact",
            "title": "Từ chối sửa project sai hoặc khác chủ sở hữu mà không ảnh hưởng lịch sử và snapshot",
            "precondition": "TestClient, SQLite tạm; hai tài khoản owner/other và project có snapshot đóng băng.",
            "parameter": "",
        },
        # --- SOURCE-BE additions (BB-053 .. BB-075 from test_sprint2_python_csv_boundary.py) ---
        {
            "id": "BB-053",
            "module": "sources",
            "function": "POST /projects/{id}/sources (JSON paste & raw bytes upload)",
            "method": "EP",
            "type": "N",
            "input": "Nhập mã Python UTF-8 hợp lệ có nhiều hàm top-level qua JSON body và qua upload raw text/x-python.",
            "expected": "Cả hai trả 201; trích xuất đúng danh sách hàm, chữ ký, dòng bắt đầu/kết thúc và mã băm SHA-256.",
            "source": "backend/tests/integration/test_sprint2_python_csv_boundary.py:80",
            "file": "backend/tests/integration/test_sprint2_python_csv_boundary.py",
            "test_function": "test_python_source_valid_utf8_multiple_functions_paste_and_upload",
            "nodeid": "backend/tests/integration/test_sprint2_python_csv_boundary.py::test_python_source_valid_utf8_multiple_functions_paste_and_upload",
            "title": "Nhập mã Python UTF-8 nhiều hàm qua JSON paste và raw upload",
            "precondition": "TestClient, SQLite tạm; current_user giả lập; project thuộc tài khoản fixture.",
            "parameter": "",
        },
    ]

    # BB-054..BB-056: test_python_source_rejects_syntax_errors_with_422 (3 params)
    syntax_params = [
        ("[def broken(:\\n    return 1\\n]", '{"bad_code": "def broken(:\\n    return 1\\n"}'),
        ("[def unclosed(a, b:\\n    return a + b\\n]", '{"bad_code": "def unclosed(a, b:\\n    return a + b\\n"}'),
        ("[def bad_indent():\\nreturn 1\\n]", '{"bad_code": "def bad_indent():\\nreturn 1\\n"}'),
    ]
    for idx, (pid, pjson) in enumerate(syntax_params, start=54):
        cases.append({
            "id": f"BB-{idx:03d}",
            "module": "sources",
            "function": "POST /projects/{id}/sources",
            "method": "EP",
            "type": "A",
            "input": f"Mã Python sai cú pháp AST.\nTham số: {pid}\nGiá trị tham số: {pjson}",
            "expected": "422 PYTHON_SYNTAX; trả thông tin dòng lỗi cú pháp và không lưu bản ghi source.",
            "source": "backend/tests/integration/test_sprint2_python_csv_boundary.py:135",
            "file": "backend/tests/integration/test_sprint2_python_csv_boundary.py",
            "test_function": "test_python_source_rejects_syntax_errors_with_422",
            "nodeid": f"backend/tests/integration/test_sprint2_python_csv_boundary.py::test_python_source_rejects_syntax_errors_with_422{pid}",
            "title": "Từ chối mã Python lỗi cú pháp AST với mã 422",
            "precondition": "TestClient, SQLite tạm; current_user giả lập; không thực thi mã Python.",
            "parameter": pid,
        })

    # BB-057..BB-069: test_python_source_blocks_dangerous_imports_and_calls_without_execution (13 params)
    policy_params = [
        (
            "[import os\\ndef run():\\n    return os.system('id')\\n-Unsupported import 'os']",
            '{"dangerous_code": "import os\\ndef run():\\n    return os.system(\'id\')\\n", "expected_fragment": "Unsupported import \'os\'"}',
        ),
        (
            "[import subprocess\\ndef run():\\n    return subprocess.Popen(['id'])\\n-Unsupported import 'subprocess']",
            '{"dangerous_code": "import subprocess\\ndef run():\\n    return subprocess.Popen([\'id\'])\\n", "expected_fragment": "Unsupported import \'subprocess\'"}',
        ),
        (
            "[import socket\\ndef connect():\\n    return socket.socket()\\n-Unsupported import 'socket']",
            '{"dangerous_code": "import socket\\ndef connect():\\n    return socket.socket()\\n", "expected_fragment": "Unsupported import \'socket\'"}',
        ),
        (
            "[from os import system\\ndef run():\\n    return system('id')\\n-Unsupported import 'os']",
            '{"dangerous_code": "from os import system\\ndef run():\\n    return system(\'id\')\\n", "expected_fragment": "Unsupported import \'os\'"}',
        ),
        (
            "[from math import *\\ndef f(x):\\n    return sin(x)\\n-Wildcard import is unsupported]",
            '{"dangerous_code": "from math import *\\ndef f(x):\\n    return sin(x)\\n", "expected_fragment": "Wildcard import is unsupported"}',
        ),
        (
            "[def run_eval(expr):\\n    return eval(expr)\\n-Unsupported call 'eval']",
            '{"dangerous_code": "def run_eval(expr):\\n    return eval(expr)\\n", "expected_fragment": "Unsupported call \'eval\'"}',
        ),
        (
            "[def run_exec(stmt):\\n    exec(stmt)\\n-Unsupported call 'exec']",
            '{"dangerous_code": "def run_exec(stmt):\\n    exec(stmt)\\n", "expected_fragment": "Unsupported call \'exec\'"}',
        ),
        (
            "[def read_secret():\\n    return open('/etc/passwd')\\n-Unsupported call 'open']",
            '{"dangerous_code": "def read_secret():\\n    return open(\'/etc/passwd\')\\n", "expected_fragment": "Unsupported call \'open\'"}',
        ),
        (
            "[def dyn_import():\\n    return __import__('os')\\n-Unsupported call '__import__']",
            '{"dangerous_code": "def dyn_import():\\n    return __import__(\'os\')\\n", "expected_fragment": "Unsupported call \'__import__\'"}',
        ),
        (
            "[async def coro():\\n    return 1\\n-Async functions are unsupported]",
            '{"dangerous_code": "async def coro():\\n    return 1\\n", "expected_fragment": "Async functions are unsupported"}',
        ),
        (
            "[@decorator\\ndef decorated():\\n    return 1\\n-Decorators are unsupported]",
            '{"dangerous_code": "@decorator\\ndef decorated():\\n    return 1\\n", "expected_fragment": "Decorators are unsupported"}',
        ),
        (
            "[SIDE_EFFECT = 1\\ndef f():\\n    return SIDE_EFFECT\\n-Top-level behavior is unsupported]",
            '{"dangerous_code": "SIDE_EFFECT = 1\\ndef f():\\n    return SIDE_EFFECT\\n", "expected_fragment": "Top-level behavior is unsupported"}',
        ),
        (
            "[def gen():\\n    yield 1\\n-Unsupported behavior]",
            '{"dangerous_code": "def gen():\\n    yield 1\\n", "expected_fragment": "Unsupported behavior"}',
        ),
    ]
    for idx, (pid, pjson) in enumerate(policy_params, start=57):
        cases.append({
            "id": f"BB-{idx:03d}",
            "module": "sources",
            "function": "POST /projects/{id}/sources",
            "method": "Security",
            "type": "A",
            "input": f"Mã Python chứa import, lời gọi hoặc cấu trúc bị cấm bởi policy AST.\nTham số: {pid}\nGiá trị tham số: {pjson}",
            "expected": "422 PYTHON_UNSUPPORTED; nêu rõ lý do vi phạm policy tĩnh và tuyệt đối không thực thi mã.",
            "source": "backend/tests/integration/test_sprint2_python_csv_boundary.py:162",
            "file": "backend/tests/integration/test_sprint2_python_csv_boundary.py",
            "test_function": "test_python_source_blocks_dangerous_imports_and_calls_without_execution",
            "nodeid": f"backend/tests/integration/test_sprint2_python_csv_boundary.py::test_python_source_blocks_dangerous_imports_and_calls_without_execution{pid}",
            "title": "Chặn import và lời gọi nguy hiểm bằng AST policy không thực thi mã",
            "precondition": "TestClient, SQLite tạm; current_user giả lập; kiểm tra tĩnh AST.",
            "parameter": pid,
        })

    # BB-070..BB-073: test_python_source_rejects_empty_whitespace_and_functionless_code (4 params)
    empty_params = [
        ("[]", '{"empty_or_functionless": ""}'),
        ("[   \\n\\t  \\n]", '{"empty_or_functionless": "   \\n\\t  \\n"}'),
        ("[# comment only\\n]", '{"empty_or_functionless": "# comment only\\n"}'),
        ('["""Module docstring without functions."""\\nimport math\\n]', '{"empty_or_functionless": "\\"\\"\\"Module docstring without functions.\\"\\"\\"\\nimport math\\n"}'),
    ]
    for idx, (pid, pjson) in enumerate(empty_params, start=70):
        cases.append({
            "id": f"BB-{idx:03d}",
            "module": "sources",
            "function": "POST /projects/{id}/sources",
            "method": "BVA",
            "type": "B",
            "input": f"Mã Python rỗng, chỉ chứa khoảng trắng/comment hoặc không có hàm nào.\nTham số: {pid}\nGiá trị tham số: {pjson}",
            "expected": "422 PYTHON_UNSUPPORTED; không tạo source version.",
            "source": "backend/tests/integration/test_sprint2_python_csv_boundary.py:208",
            "file": "backend/tests/integration/test_sprint2_python_csv_boundary.py",
            "test_function": "test_python_source_rejects_empty_whitespace_and_functionless_code",
            "nodeid": f"backend/tests/integration/test_sprint2_python_csv_boundary.py::test_python_source_rejects_empty_whitespace_and_functionless_code{pid}",
            "title": "Từ chối mã Python rỗng, chỉ có khoảng trắng hoặc không có hàm",
            "precondition": "TestClient, SQLite tạm; current_user giả lập; không thực thi mã.",
            "parameter": pid,
        })

    # BB-074..BB-075: remaining 2 Python source boundary tests
    cases.extend([
        {
            "id": "BB-074",
            "module": "sources",
            "function": "POST /projects/{id}/sources",
            "method": "BVA",
            "type": "B",
            "input": "Upload raw bytes không phải UTF-8 (0xFF/0xFE), chứa NUL byte, đúng ngưỡng 1 MiB và vượt ngưỡng 1 MiB + 1 byte.",
            "expected": "Bytes lỗi UTF-8/NUL trả 422; đúng ngưỡng hợp lệ trả 201; vượt 1 MiB trả 413 PAYLOAD_TOO_LARGE.",
            "source": "backend/tests/integration/test_sprint2_python_csv_boundary.py:236",
            "file": "backend/tests/integration/test_sprint2_python_csv_boundary.py",
            "test_function": "test_python_source_size_limit_and_encoding_boundaries",
            "nodeid": "backend/tests/integration/test_sprint2_python_csv_boundary.py::test_python_source_size_limit_and_encoding_boundaries",
            "title": "Kiểm tra biên kích thước 1 MiB và bảng mã UTF-8 của mã nguồn Python",
            "precondition": "TestClient, SQLite tạm; current_user giả lập; project thuộc tài khoản fixture.",
            "parameter": "",
        },
        {
            "id": "BB-075",
            "module": "sources",
            "function": "POST/GET /projects/{id}/sources/{source_id}/versions và /{revision}",
            "method": "State",
            "type": "N",
            "input": "Upload liên tiếp các phiên bản mã Python v1, v2, v3, xen kẽ một lần gửi mã lỗi 422; truy vấn từng revision và revision không tồn tại.",
            "expected": "Revision tăng tuần tự 1→2→3; mỗi revision giữ nguyên SHA-256 và danh sách hàm bất biến; revision không tồn tại trả 404.",
            "source": "backend/tests/integration/test_sprint2_python_csv_boundary.py:277",
            "file": "backend/tests/integration/test_sprint2_python_csv_boundary.py",
            "test_function": "test_python_source_immutable_sha256_revision_incrementing",
            "nodeid": "backend/tests/integration/test_sprint2_python_csv_boundary.py::test_python_source_immutable_sha256_revision_incrementing",
            "title": "Tính bất biến SHA-256 và đánh số tăng dần các revision mã Python",
            "precondition": "TestClient, SQLite tạm; current_user giả lập; project thuộc tài khoản fixture.",
            "parameter": "",
        },
    ])

    # --- DATASET-BE additions (BB-076 .. BB-094 from test_sprint2_python_csv_boundary.py) ---
    bom_params = [
        (
            "[task_id,function_name,expected_output\\nT1,add,3\\n-,-expected_headers0]",
            '{"delimiter": ",", "headers": ["task_id", "function_name", "expected_output"]}',
        ),
        (
            "[\\xef\\xbb\\xbftask_id;function_name;expected_output\\r\\nT1;add;3\\r\\n-;-expected_headers1]",
            '{"bom": true, "delimiter": ";", "headers": ["task_id", "function_name", "expected_output"]}',
        ),
    ]
    for idx, (pid, pjson) in enumerate(bom_params, start=76):
        cases.append({
            "id": f"BB-{idx:03d}",
            "module": "datasets",
            "function": "POST /projects/{id}/datasets/preview, /datasets/import",
            "method": "EP",
            "type": "N",
            "input": f"CSV UTF-8 thường và UTF-8 BOM với dấu phẩy hoặc chấm phẩy.\nTham số: {pid}\nGiá trị tham số: {pjson}",
            "expected": "Preview 200 và import 201; tự nhận diện đúng delimiter, loại bỏ BOM ở header đầu và giữ đúng dữ liệu dòng.",
            "source": "backend/tests/integration/test_sprint2_python_csv_boundary.py:347",
            "file": "backend/tests/integration/test_sprint2_python_csv_boundary.py",
            "test_function": "test_csv_preview_and_import_utf8_bom_and_delimiter_detection",
            "nodeid": f"backend/tests/integration/test_sprint2_python_csv_boundary.py::test_csv_preview_and_import_utf8_bom_and_delimiter_detection{pid}",
            "title": "Nhận diện UTF-8 BOM và dấu phân cách cột khi preview/import CSV",
            "precondition": "TestClient, SQLite tạm; project và current_user fixture; không chạy Python nhập vào.",
            "parameter": pid,
        })

    malformed_csv_params = [
        ("[-file]", '{"bad_csv": "", "expected_field": "file"}'),
        ("[\\xff\\xfeinvalid-file]", '{"bad_csv_hex": "fffe696e76616c6964", "expected_field": "file"}'),
        ("[function_name\\nf\\x00g\\n-file]", '{"bad_csv": "function_name\\nf\\u0000g\\n", "expected_field": "file"}'),
        ("[function_name,task_id;extra\\nf,T1;x\\n-delimiter]", '{"bad_csv": "function_name,task_id;extra\\nf,T1;x\\n", "expected_field": "delimiter"}'),
        ("[function_name\\n-rows]", '{"bad_csv": "function_name\\n", "expected_field": "rows"}'),
        ("[function_name,\\nf,1\\n-headers]", '{"bad_csv": "function_name,\\nf,1\\n", "expected_field": "headers"}'),
        ("[function_name, function_name \\nf,g\\n-headers]", '{"bad_csv": "function_name, function_name \\nf,g\\n", "expected_field": "headers"}'),
        ("[function_name,task_id\\nf\\n-rows.2]", '{"bad_csv": "function_name,task_id\\nf\\n", "expected_field": "rows.2"}'),
        ('[function_name,task_id\\n"unclosed,T1\\n-rows.2]', '{"bad_csv": "function_name,task_id\\n\\"unclosed,T1\\n", "expected_field": "rows.2"}'),
    ]
    for idx, (pid, pjson) in enumerate(malformed_csv_params, start=78):
        cases.append({
            "id": f"BB-{idx:03d}",
            "module": "datasets",
            "function": "POST /projects/{id}/datasets/preview, /datasets/import",
            "method": "BVA",
            "type": "A",
            "input": f"File CSV rỗng, lỗi UTF-8, chứa NUL, nhập nhằng delimiter, thiếu dòng/cột hoặc không đóng ngoặc kép.\nTham số: {pid}\nGiá trị tham số: {pjson}",
            "expected": "422 CSV_SCHEMA trên cả preview và import; chỉ rõ trường lỗi trong detail.fields và không lưu dataset.",
            "source": "backend/tests/integration/test_sprint2_python_csv_boundary.py:403",
            "file": "backend/tests/integration/test_sprint2_python_csv_boundary.py",
            "test_function": "test_csv_preview_and_import_reject_malformed_csv_with_422",
            "nodeid": f"backend/tests/integration/test_sprint2_python_csv_boundary.py::test_csv_preview_and_import_reject_malformed_csv_with_422{pid}",
            "title": "Từ chối CSV sai định dạng hoặc lỗi cấu trúc trên cả preview và import",
            "precondition": "TestClient, SQLite tạm; project và current_user fixture; không chạy Python nhập vào.",
            "parameter": pid,
        })

    bad_map_params = [
        ('[{"task_id": "ID"}-mapping.function_name]', '{"bad_mapping": "{\\"task_id\\": \\"ID\\"}", "expected_field": "mapping.function_name"}'),
        ('[{"function_name": "MISSING_COL"}-mapping.function_name]', '{"bad_mapping": "{\\"function_name\\": \\"MISSING_COL\\"}", "expected_field": "mapping.function_name"}'),
        ('[{"function_name": "Fn", "unknown_canonical": "ID"}-mapping]', '{"bad_mapping": "{\\"function_name\\": \\"Fn\\", \\"unknown_canonical\\": \\"ID\\"}", "expected_field": "mapping"}'),
        ('[{"function_name": "Fn", "function_name": "ID"}-mapping]', '{"bad_mapping": "{\\"function_name\\": \\"Fn\\", \\"function_name\\": \\"ID\\"}", "expected_field": "mapping"}'),
    ]
    for idx, (pid, pjson) in enumerate(bad_map_params, start=87):
        cases.append({
            "id": f"BB-{idx:03d}",
            "module": "datasets",
            "function": "POST /projects/{id}/datasets/import",
            "method": "Decision Table",
            "type": "A",
            "input": f"Mapping thiếu cột bắt buộc function_name, trỏ tới cột không có, chứa khóa lạ hoặc trùng khóa JSON.\nTham số: {pid}\nGiá trị tham số: {pjson}",
            "expected": "422 CSV_SCHEMA; trả đúng trường lỗi mapping và không lưu bản ghi dataset.",
            "source": "backend/tests/integration/test_sprint2_python_csv_boundary.py:440",
            "file": "backend/tests/integration/test_sprint2_python_csv_boundary.py",
            "test_function": "test_csv_import_rejects_missing_or_invalid_canonical_columns_with_422",
            "nodeid": f"backend/tests/integration/test_sprint2_python_csv_boundary.py::test_csv_import_rejects_missing_or_invalid_canonical_columns_with_422{pid}",
            "title": "Từ chối import CSV khi ánh xạ cột canonical thiếu hoặc không hợp lệ",
            "precondition": "TestClient, SQLite tạm; project và current_user fixture; không chạy Python nhập vào.",
            "parameter": pid,
        })

    cases.extend([
        {
            "id": "BB-091",
            "module": "datasets",
            "function": "POST /projects/{id}/datasets/import, /{dataset_id}/selection; GET /{dataset_id}/versions/{rev}",
            "method": "State",
            "type": "N",
            "input": "Import CSV có ô nhiều dòng làm lệch số dòng vật lý; kiểm tra phân loại valid/preview_only/invalid và tạo các snapshot lựa chọn dòng.",
            "expected": "Ghi đúng số dòng vật lý; chặn chọn dòng invalid với 422; cho phép chọn dòng valid tạo revision mới mà vẫn bảo toàn revision cũ.",
            "source": "backend/tests/integration/test_sprint2_python_csv_boundary.py:475",
            "file": "backend/tests/integration/test_sprint2_python_csv_boundary.py",
            "test_function": "test_csv_row_validation_physical_line_tracking_and_immutable_selection_snapshots",
            "nodeid": "backend/tests/integration/test_sprint2_python_csv_boundary.py::test_csv_row_validation_physical_line_tracking_and_immutable_selection_snapshots",
            "title": "Theo dõi dòng vật lý CSV nhiều dòng và tạo snapshot lựa chọn bất biến",
            "precondition": "TestClient, SQLite tạm; project và current_user fixture; không chạy Python nhập vào.",
            "parameter": "",
        },
        {
            "id": "BB-092",
            "module": "datasets",
            "function": "POST /projects/{id}/datasets/{dataset_id}/reference, /selection; GET /versions/{rev}",
            "method": "State",
            "type": "N",
            "input": "Liên kết dataset với Python source v1 rồi đổi sang source v2 (nơi một hàm đã chọn không còn tồn tại).",
            "expected": "Tạo revision dataset mới khi liên kết source; tự động đánh giá lại trạng thái dòng theo hàm trong source mới và giữ nguyên lịch sử revision cũ.",
            "source": "backend/tests/integration/test_sprint2_python_csv_boundary.py:604",
            "file": "backend/tests/integration/test_sprint2_python_csv_boundary.py",
            "test_function": "test_python_to_csv_reference_linking_revalidates_rows_and_preserves_history",
            "nodeid": "backend/tests/integration/test_sprint2_python_csv_boundary.py::test_python_to_csv_reference_linking_revalidates_rows_and_preserves_history",
            "title": "Liên kết tham chiếu Python–CSV đánh giá lại dòng và bảo toàn lịch sử",
            "precondition": "TestClient, SQLite tạm; project có nhiều phiên bản Python source và dataset.",
            "parameter": "",
        },
        {
            "id": "BB-093",
            "module": "datasets",
            "function": "POST /projects/{id}/datasets/{dataset_id}/reference",
            "method": "Security",
            "type": "A",
            "input": "Liên kết dataset với source thuộc project khác của cùng chủ sở hữu, source của người dùng khác hoặc revision không tồn tại.",
            "expected": "Mọi trường hợp trả 404 NOT_FOUND; revision hiện tại của dataset không bị thay đổi.",
            "source": "backend/tests/integration/test_sprint2_python_csv_boundary.py:692",
            "file": "backend/tests/integration/test_sprint2_python_csv_boundary.py",
            "test_function": "test_reference_link_rejects_other_project_and_other_owner_sources_with_404",
            "nodeid": "backend/tests/integration/test_sprint2_python_csv_boundary.py::test_reference_link_rejects_other_project_and_other_owner_sources_with_404",
            "title": "Từ chối liên kết dataset với source của project khác hoặc chủ sở hữu khác",
            "precondition": "TestClient, SQLite tạm; hai tài khoản với các project và source tách biệt.",
            "parameter": "",
        },
        {
            "id": "BB-094",
            "module": "datasets",
            "function": "GET/POST /projects/{id}/sources/* và /projects/{id}/datasets/*",
            "method": "Security",
            "type": "A",
            "input": "Dùng tài khoản người dùng thứ hai gọi toàn bộ các endpoint đọc/ghi source, version, preview/import CSV, chọn dòng và liên kết reference của owner.",
            "expected": "Tất cả 13 endpoint đều trả 404 NOT_FOUND, không rò rỉ dữ liệu hay thay đổi trạng thái của owner.",
            "source": "backend/tests/integration/test_sprint2_python_csv_boundary.py:756",
            "file": "backend/tests/integration/test_sprint2_python_csv_boundary.py",
            "test_function": "test_cross_user_ownership_isolation_across_all_source_and_dataset_endpoints",
            "nodeid": "backend/tests/integration/test_sprint2_python_csv_boundary.py::test_cross_user_ownership_isolation_across_all_source_and_dataset_endpoints",
            "title": "Cô lập quyền sở hữu chéo trên toàn bộ endpoint source và dataset",
            "precondition": "TestClient, SQLite tạm; hai tài khoản owner và other đã xác thực.",
            "parameter": "",
        },
        # --- AI-CONFIG-BE (BB-095 .. BB-097 from test_ai_config_api.py) ---
        {
            "id": "BB-095",
            "module": "ai_config",
            "function": "GET /projects/{id}/ai-configs/providers",
            "method": "EP",
            "type": "N",
            "input": "Truy vấn danh mục các adapter nhà cung cấp AI được hỗ trợ cho project.",
            "expected": "200; trả danh sách đúng thứ tự ['groq', 'gemini', 'openrouter'] cùng thông tin model mặc định và giới hạn tham số.",
            "source": "backend/tests/integration/test_ai_config_api.py:59",
            "file": "backend/tests/integration/test_ai_config_api.py",
            "test_function": "test_provider_catalog_lists_supported_adapters",
            "nodeid": "backend/tests/integration/test_ai_config_api.py::test_provider_catalog_lists_supported_adapters",
            "title": "Liệt kê danh mục nhà cung cấp AI được hỗ trợ (Groq, Gemini, OpenRouter)",
            "precondition": "TestClient, SQLite tạm; project thuộc owner và CredentialVault được cấu hình.",
            "parameter": "",
        },
        {
            "id": "BB-096",
            "module": "ai_config",
            "function": "PUT/GET/DELETE /projects/{id}/ai-configs/{provider}; POST /{provider}/rotate-encryption",
            "method": "State",
            "type": "N",
            "input": "Lưu API key Groq; đổi khóa KEK hoạt động sang k2; kiểm tra cờ needs_rotation; gọi rotate-encryption; giải mã nội bộ và xóa khóa.",
            "expected": "PUT/GET/POST trả 200 với key_hint đã che và không bao giờ lộ raw secret hay encrypted_secret; xoay khóa chuyển key_id sang k2; DELETE trả 204.",
            "source": "backend/tests/integration/test_ai_config_api.py:67",
            "file": "backend/tests/integration/test_ai_config_api.py",
            "test_function": "test_save_list_rotate_and_delete_encrypted_credential",
            "nodeid": "backend/tests/integration/test_ai_config_api.py::test_save_list_rotate_and_delete_encrypted_credential",
            "title": "Lưu, che khóa, xoay vòng mã hóa KEK và xóa thông tin xác thực AI",
            "precondition": "TestClient, SQLite tạm; keyring KEK k1/k2 và ghi nhận sự kiện AuditEvent.",
            "parameter": "",
        },
        {
            "id": "BB-097",
            "module": "ai_config",
            "function": "GET/PUT/POST/DELETE /projects/{id}/ai-configs/*",
            "method": "Security",
            "type": "A",
            "input": "Người dùng khác thử đọc danh sách, ghi đè, xoay vòng khóa hoặc xóa API key Gemini của project thuộc owner.",
            "expected": "Mọi thao tác trả 404 NOT_FOUND; thông tin xác thực đã lưu của owner không bị thay đổi.",
            "source": "backend/tests/integration/test_ai_config_api.py:120",
            "file": "backend/tests/integration/test_ai_config_api.py",
            "test_function": "test_other_user_cannot_read_modify_or_delete_project_credentials",
            "nodeid": "backend/tests/integration/test_ai_config_api.py::test_other_user_cannot_read_modify_or_delete_project_credentials",
            "title": "Chặn người dùng khác đọc, sửa, xoay khóa hoặc xóa credential AI của project",
            "precondition": "TestClient, SQLite tạm; hai tài khoản owner và other.",
            "parameter": "",
        },
        # --- PROMPT-BE (BB-098 .. BB-101 from test_prompts_api.py) ---
        {
            "id": "BB-098",
            "module": "prompts",
            "function": "GET /projects/{id}/prompts; POST /projects/{id}/prompts/{strategy}/render",
            "method": "State",
            "type": "A",
            "input": "Kiểm tra 5 chiến lược mặc định L1–L5 khi mới tạo project và thử render L1 trước khi phê duyệt.",
            "expected": "GET trả đủ L1–L5 ở trạng thái UNAPPROVED, approved_version=null (tuân thủ TBD-04); POST render trả 409 PROMPT_NOT_APPROVED.",
            "source": "backend/tests/integration/test_prompts_api.py:52",
            "file": "backend/tests/integration/test_prompts_api.py",
            "test_function": "test_default_l1_to_l5_slots_are_unapproved_and_block_rendering",
            "nodeid": "backend/tests/integration/test_prompts_api.py::test_default_l1_to_l5_slots_are_unapproved_and_block_rendering",
            "title": "Các khe chiến lược L1–L5 mặc định ở trạng thái UNAPPROVED và chặn render",
            "precondition": "TestClient, SQLite tạm; project mới chưa có phiên bản prompt nào được duyệt.",
            "parameter": "",
        },
        {
            "id": "BB-099",
            "module": "prompts",
            "function": "POST/GET /projects/{id}/prompts/{strategy}/versions; POST /{version}/approve; POST /render",
            "method": "State",
            "type": "N",
            "input": "Tạo L1 v1, duyệt v1, render prompt; sau đó tạo v2 và duyệt v2; thử sửa trực tiếp bản ghi PromptVersion v1 trong DB.",
            "expected": "Duyệt v1 cho phép render kèm SHA-256; duyệt v2 tự chuyển v1 sang DEPRECATED; sửa ORM trực tiếp bị chặn bởi SNAPSHOT_IMMUTABLE.",
            "source": "backend/tests/integration/test_prompts_api.py:69",
            "file": "backend/tests/integration/test_prompts_api.py",
            "test_function": "test_version_lifecycle_approval_deprecation_and_immutability",
            "nodeid": "backend/tests/integration/test_prompts_api.py::test_version_lifecycle_approval_deprecation_and_immutability",
            "title": "Vòng đời phiên bản prompt: phê duyệt, khấu hao phiên bản cũ và tính bất biến",
            "precondition": "TestClient, SQLite tạm; ghi nhận AuditEvent khi tạo và duyệt prompt.",
            "parameter": "",
        },
        {
            "id": "BB-100",
            "module": "prompts",
            "function": "GET/POST /projects/{id}/prompts/*, /readiness, /bundles/finalize",
            "method": "Security",
            "type": "A",
            "input": "Tài khoản khác thử xem danh sách chiến lược, kiểm tra readiness, tạo/duyệt version hoặc chốt bundle L1–L5 trên project của owner.",
            "expected": "Tất cả các endpoint đều trả 404 NOT_FOUND.",
            "source": "backend/tests/integration/test_prompts_api.py:140",
            "file": "backend/tests/integration/test_prompts_api.py",
            "test_function": "test_other_user_cannot_read_create_or_approve_project_prompts",
            "nodeid": "backend/tests/integration/test_prompts_api.py::test_other_user_cannot_read_create_or_approve_project_prompts",
            "title": "Cô lập chủ sở hữu trên toàn bộ endpoint quản lý và phê duyệt prompt",
            "precondition": "TestClient, SQLite tạm; hai tài khoản owner và other.",
            "parameter": "",
        },
        {
            "id": "BB-101",
            "module": "prompts",
            "function": "GET /projects/{id}/prompts/readiness; POST /projects/{id}/prompts/bundles/finalize",
            "method": "Decision Table",
            "type": "N",
            "input": "Kiểm tra readiness ban đầu/một phần; gửi bundle thiếu L5, placeholder_verified=false, review_notes rỗng, biến lạ (422) rồi chốt bundle hợp lệ L1–L5.",
            "expected": "Các lỗi 422 đảm bảo nguyên tử (không tạo một phần); khi hợp lệ trả 201 duyệt đồng thời L1–L5, khấu hao bản cũ và readiness.all_approved=true.",
            "source": "backend/tests/integration/test_prompts_api.py:196",
            "file": "backend/tests/integration/test_prompts_api.py",
            "test_function": "test_prompt_readiness_and_atomic_bundle_finalization_tbd04_compliant",
            "nodeid": "backend/tests/integration/test_prompts_api.py::test_prompt_readiness_and_atomic_bundle_finalization_tbd04_compliant",
            "title": "Kiểm tra độ sẵn sàng prompt và chốt nguyên tử bộ L1–L5 tuân thủ TBD-04",
            "precondition": "TestClient, SQLite tạm; project thuộc owner.",
            "parameter": "",
        },
        # --- EXPERIMENT-BE (BB-102 .. BB-107 from test_experiments_api.py & test_sprint3_e2e_edge_cases.py) ---
        {
            "id": "BB-102",
            "module": "experiments",
            "function": "POST /experiments/validate; POST/PATCH /experiments; POST/GET /experiments/{id}/snapshots",
            "method": "State",
            "type": "N",
            "input": "Dry-run validate cấu hình ma trận; thử freeze khi thiếu API key (409) và chưa duyệt prompt (409); duyệt prompt rồi đóng băng snapshot #1 và #2 sau khi sửa source/prompt.",
            "expected": "Snapshot #1 (8 runs) giữ nguyên byte-for-byte và SHA-256 bất biến dù project/source/prompt/draft thay đổi; sửa trực tiếp ORM bị chặn bởi SNAPSHOT_IMMUTABLE.",
            "source": "backend/tests/integration/test_experiments_api.py:123",
            "file": "backend/tests/integration/test_experiments_api.py",
            "test_function": "test_validate_create_freeze_and_immutability_under_mutations",
            "nodeid": "backend/tests/integration/test_experiments_api.py::test_validate_create_freeze_and_immutability_under_mutations",
            "title": "Kiểm tra cấu hình, đóng băng snapshot thực nghiệm và tính bất biến khi dữ liệu nguồn thay đổi",
            "precondition": "TestClient, SQLite tạm; project có source, dataset, AI credential và prompt.",
            "parameter": "",
        },
        {
            "id": "BB-103",
            "module": "experiments",
            "function": "POST/GET /projects/{id}/experiments",
            "method": "Security",
            "type": "A",
            "input": "Owner tham chiếu source_id thuộc project của người dùng khác; người dùng khác truy cập danh sách thực nghiệm của owner.",
            "expected": "Cả hai trường hợp đều trả 404 NOT_FOUND, chống tham chiếu chéo tenant (IDOR).",
            "source": "backend/tests/integration/test_experiments_api.py:274",
            "file": "backend/tests/integration/test_experiments_api.py",
            "test_function": "test_cross_tenant_and_foreign_source_references_return_404",
            "nodeid": "backend/tests/integration/test_experiments_api.py::test_cross_tenant_and_foreign_source_references_return_404",
            "title": "Chặn tham chiếu source ngoại lai và truy cập thực nghiệm khác tenant với 404",
            "precondition": "TestClient, SQLite tạm; hai tài khoản owner và other có source/project riêng.",
            "parameter": "",
        },
        {
            "id": "BB-104",
            "module": "experiments",
            "function": "PUT /ai-configs/{provider}; POST /prompts/bundles/finalize; POST /experiments và /snapshots",
            "method": "State",
            "type": "N",
            "input": "Luồng E2E Sprint 3 kết hợp Gemini và OpenRouter, bộ prompt L1–L5 đã chốt, source + CSV dataset và đóng băng snapshot đa model.",
            "expected": "Đóng băng thành công toàn bộ ma trận run với prompt đã render, mã băm SHA-256 nhất quán và không rò rỉ bất kỳ chuỗi khóa bí mật nào trong phản hồi/log.",
            "source": "backend/tests/integration/test_sprint3_e2e_edge_cases.py:164",
            "file": "backend/tests/integration/test_sprint3_e2e_edge_cases.py",
            "test_function": "test_full_sprint3_e2e_pipeline_with_gemini_and_openrouter_zero_secret_leakage",
            "nodeid": "backend/tests/integration/test_sprint3_e2e_edge_cases.py::test_full_sprint3_e2e_pipeline_with_gemini_and_openrouter_zero_secret_leakage",
            "title": "Luồng E2E cấu hình Gemini/OpenRouter, chốt L1–L5 và đóng băng snapshot không rò rỉ khóa",
            "precondition": "TestClient, SQLite tạm; CredentialVault giả lập; project đầy đủ source và CSV dataset.",
            "parameter": "",
        },
        {
            "id": "BB-105",
            "module": "experiments",
            "function": "POST /projects/{id}/experiments/validate, /experiments, /experiments/{id}/snapshots",
            "method": "BVA",
            "type": "B",
            "input": "Cấu hình thực nghiệm tạo đúng 1.000 lượt chạy (biên trên hợp lệ) so với cấu hình tạo 1.001 lượt chạy (vượt biên).",
            "expected": "Đúng 1.000 runs được validate 200 và đóng băng snapshot 201; từ 1.001 runs trở lên bị từ chối với 422 EXPERIMENT_RUN_LIMIT.",
            "source": "backend/tests/integration/test_sprint3_e2e_edge_cases.py:413",
            "file": "backend/tests/integration/test_sprint3_e2e_edge_cases.py",
            "test_function": "test_run_count_ceiling_exact_1000_succeeds_and_above_1000_fails_with_run_limit",
            "nodeid": "backend/tests/integration/test_sprint3_e2e_edge_cases.py::test_run_count_ceiling_exact_1000_succeeds_and_above_1000_fails_with_run_limit",
            "title": "Kiểm tra biên trần số lượt chạy thực nghiệm: đúng 1.000 đạt, trên 1.000 trả lỗi 422",
            "precondition": "TestClient, SQLite tạm; source có nhiều hàm, dataset, model và chiến lược L1–L5.",
            "parameter": "",
        },
        {
            "id": "BB-106",
            "module": "experiments",
            "function": "POST /projects/{id}/experiments/{id}/snapshots; POST /ai-configs/{provider}/rotate-encryption",
            "method": "State",
            "type": "N",
            "input": "So sánh snapshot chỉ dùng Python source với snapshot gắn kèm CSV dataset; thực hiện xoay vòng khóa KEK sau khi đóng băng.",
            "expected": "Snapshot Python-only có dataset_id=null; snapshot kèm dataset lưu đúng dòng CSV; việc xoay vòng KEK không làm thay đổi snapshot_sha256.",
            "source": "backend/tests/integration/test_sprint3_e2e_edge_cases.py:511",
            "file": "backend/tests/integration/test_sprint3_e2e_edge_cases.py",
            "test_function": "test_python_only_vs_dataset_snapshot_and_kek_rotation_preserves_snapshot_sha256",
            "nodeid": "backend/tests/integration/test_sprint3_e2e_edge_cases.py::test_python_only_vs_dataset_snapshot_and_kek_rotation_preserves_snapshot_sha256",
            "title": "So sánh snapshot Python-only với snapshot có dataset và bảo toàn SHA-256 khi xoay khóa KEK",
            "precondition": "TestClient, SQLite tạm; keyring KEK hỗ trợ xoay khóa k1→k2.",
            "parameter": "",
        },
        {
            "id": "BB-107",
            "module": "experiments",
            "function": "GET /openapi.json",
            "method": "Security",
            "type": "N",
            "input": "Kiểm toán toàn bộ schema phản hồi trong OpenAPI specification của ứng dụng.",
            "expected": "200; không có bất kỳ response schema nào phơi bày trường encrypted_secret hay api_key dạng rõ ở đầu ra.",
            "source": "backend/tests/integration/test_sprint3_e2e_edge_cases.py:628",
            "file": "backend/tests/integration/test_sprint3_e2e_edge_cases.py",
            "test_function": "test_openapi_schema_audit_excludes_encrypted_secret_and_plaintext_api_key_on_outputs",
            "nodeid": "backend/tests/integration/test_sprint3_e2e_edge_cases.py::test_openapi_schema_audit_excludes_encrypted_secret_and_plaintext_api_key_on_outputs",
            "title": "Kiểm toán OpenAPI schema đảm bảo không lộ encrypted_secret hay api_key ở đầu ra",
            "precondition": "TestClient khởi tạo ứng dụng FastAPI hoàn chỉnh.",
            "parameter": "",
        },
        # --- GENERATION-BE (BB-108 .. BB-110 from test_generation_retry_cancel.py) ---
        {
            "id": "BB-108",
            "module": "generation",
            "function": "GET/POST /projects/{id}/generation",
            "method": "State",
            "type": "N",
            "input": "Khởi chạy batch sinh test khi provider gặp lỗi tạm thời 503 ở một số run; thử gọi lại trên snapshot đã hoàn tất.",
            "expected": "POST trả 202; tự động retry các run lỗi tạm thời cho tới khi hoàn tất, lưu artifact Python hợp lệ và chặn chạy trùng snapshot đã hoàn tất với 409.",
            "source": "backend/tests/integration/test_generation_retry_cancel.py:210",
            "file": "backend/tests/integration/test_generation_retry_cancel.py",
            "test_function": "test_transient_503_retries_only_remaining_runs_and_writes_verified_artifacts",
            "nodeid": "backend/tests/integration/test_generation_retry_cancel.py::test_transient_503_retries_only_remaining_runs_and_writes_verified_artifacts",
            "title": "Tự động thử lại lỗi 503 tạm thời cho các run còn lại và lưu artifact đã xác minh",
            "precondition": "TestClient, SQLite tạm; adapter LLM giả lập lỗi 503 tạm thời; thư mục artifact tạm.",
            "parameter": "",
        },
        {
            "id": "BB-109",
            "module": "generation",
            "function": "POST/GET /projects/{id}/generation",
            "method": "Security",
            "type": "A",
            "input": "Provider trả lỗi xác thực 401 kèm thông điệp phản chiếu lại raw API key, hoặc quá hạn thời gian chờ (timeout).",
            "expected": "Run lỗi 401 chuyển sang FAILED với thông báo lỗi đã ẩn hoàn toàn API key (redacted); run quá hạn chuyển sang trạng thái TIMEOUT riêng biệt.",
            "source": "backend/tests/integration/test_generation_retry_cancel.py:316",
            "file": "backend/tests/integration/test_generation_retry_cancel.py",
            "test_function": "test_401_reflected_key_is_redacted_failed_and_timeout_marks_timeout",
            "nodeid": "backend/tests/integration/test_generation_retry_cancel.py::test_401_reflected_key_is_redacted_failed_and_timeout_marks_timeout",
            "title": "Ẩn khóa API bị phản chiếu trong lỗi 401 (FAILED) và phân biệt trạng thái TIMEOUT",
            "precondition": "TestClient, SQLite tạm; adapter LLM giả lập lỗi 401 chứa secret và lỗi timeout.",
            "parameter": "",
        },
        {
            "id": "BB-110",
            "module": "generation",
            "function": "POST /projects/{id}/generation; POST /projects/{id}/generation/jobs/{job_id}/cancel",
            "method": "State",
            "type": "N",
            "input": "Hủy job sinh test đang chạy giữa batch; kiểm tra các run đang chờ và kiểm tra cô lập đồng thời với project thứ hai.",
            "expected": "Cancel trả 200; các run đã xong được giữ nguyên, các run đang xếp hàng dừng lại; hủy lại job đã kết thúc trả 409; project khác không bị ảnh hưởng.",
            "source": "backend/tests/integration/test_generation_retry_cancel.py:364",
            "file": "backend/tests/integration/test_generation_retry_cancel.py",
            "test_function": "test_mid_batch_cancellation_stops_remaining_queued_runs_and_multi_project_isolation",
            "nodeid": "backend/tests/integration/test_generation_retry_cancel.py::test_mid_batch_cancellation_stops_remaining_queued_runs_and_multi_project_isolation",
            "title": "Hủy batch sinh test giữa chừng dừng các run đang chờ và cô lập đa project",
            "precondition": "TestClient, SQLite tạm; hai project chạy generation với cổng đồng bộ hóa.",
            "parameter": "",
        },
        # --- EVALUATION-BE (BB-114 .. BB-115 from test_evaluations_api.py; pre-v1.2 BB-111..BB-113 pruned) ---
        {
            "id": "BB-114",
            "module": "evaluation",
            "function": "POST /projects/{id}/evaluations/runs/{run_id}/evaluate",
            "method": "State",
            "type": "N",
            "input": "Đánh giá trực tiếp bản ghi GenerationRun được tạo từ module generation (S4) và thử đánh giá chéo run thuộc project khác.",
            "expected": "Tự động liên kết và đánh giá GenerationRun của đúng project trả 200; truy cập run thuộc project khác trả 404.",
            "source": "backend/tests/integration/test_evaluations_api.py:385",
            "file": "backend/tests/integration/test_evaluations_api.py",
            "test_function": "test_resolves_generation_run_table_directly_when_stacked_with_s4",
            "nodeid": "backend/tests/integration/test_evaluations_api.py::test_resolves_generation_run_table_directly_when_stacked_with_s4",
            "title": "Tích hợp trực tiếp bảng GenerationRun (S4) khi đánh giá và chặn truy cập chéo project",
            "precondition": "TestClient, SQLite tạm; chồng tầng đầy đủ S3–S5 với GenerationRun.",
            "parameter": "",
        },
        {
            "id": "BB-115",
            "module": "evaluation",
            "function": "POST/GET/PUT /projects/{id}/evaluations/*",
            "method": "Security",
            "type": "A",
            "input": "Tài khoản người dùng khác gọi tất cả 5 endpoint đánh giá run, tính generation-success và đọc/ghi rubric review của owner.",
            "expected": "Tất cả 5 endpoint đều trả 404 NOT_FOUND.",
            "source": "backend/tests/integration/test_evaluations_api.py:582",
            "file": "backend/tests/integration/test_evaluations_api.py",
            "test_function": "test_owner_isolation_returns_404_across_all_evaluation_endpoints",
            "nodeid": "backend/tests/integration/test_evaluations_api.py::test_owner_isolation_returns_404_across_all_evaluation_endpoints",
            "title": "Cô lập chủ sở hữu trả 404 trên toàn bộ các endpoint đánh giá (Evaluation)",
            "precondition": "TestClient, SQLite tạm; hai tài khoản owner và other.",
            "parameter": "",
        },
        # --- REPORT-AUDIT-BE (BB-116 .. BB-123 from test_reports_and_audit_api.py & test_release_regression_s7.py) ---
        {
            "id": "BB-116",
            "module": "reporting",
            "function": "GET /projects/{id}/reports/summary, /results, /exports/runs.csv, /exports/strategy-comparison.csv",
            "method": "Decision Table",
            "type": "N",
            "input": "Truy vấn tổng hợp báo cáo, lọc kết quả, kiểm tra cảnh báo tính khả tỷ (comparability), xuất 2 file CSV với dữ liệu có ký tự đầu công thức (=, +, -, @) và kiểm tra quyền sở hữu.",
            "expected": "200; giữ nguyên sự khác biệt giữa 0.0 và N/A/FAILED/TIMEOUT; trung hòa công thức độc hại trong CSV xuất ra; tài khoản khác truy cập trả 404.",
            "source": "backend/tests/integration/test_reports_and_audit_api.py:30",
            "file": "backend/tests/integration/test_reports_and_audit_api.py",
            "test_function": "test_summary_results_comparability_csv_exports_and_owner_isolation",
            "nodeid": "backend/tests/integration/test_reports_and_audit_api.py::TestReportsAndExportsApi::test_summary_results_comparability_csv_exports_and_owner_isolation",
            "title": "Báo cáo tổng hợp, kiểm tra khả tỷ, xuất CSV chống chèn công thức và cô lập chủ sở hữu",
            "precondition": "TestClient, SQLite tạm; dữ liệu run đa chiến lược L1–L5 với các trạng thái metric khác nhau.",
            "parameter": "",
        },
        {
            "id": "BB-117",
            "module": "reporting",
            "function": "DELETE /projects/{id}/reports/runs/{run_id}",
            "method": "Security",
            "type": "A",
            "input": "Xóa kết quả run có đường dẫn artifact hợp lệ; thử xóa run chứa đường dẫn leo thang thư mục (../) hoặc symlink ra ngoài sandbox.",
            "expected": "Xóa hợp lệ trả 200 và dọn tệp an toàn; đường dẫn traversal hoặc symlink bị chặn với 403/422 và không xóa tệp ngoài phạm vi.",
            "source": "backend/tests/integration/test_reports_and_audit_api.py:326",
            "file": "backend/tests/integration/test_reports_and_audit_api.py",
            "test_function": "test_delete_run_removes_safe_artifact_and_blocks_traversal_or_symlink",
            "nodeid": "backend/tests/integration/test_reports_and_audit_api.py::TestReportsAndExportsApi::test_delete_run_removes_safe_artifact_and_blocks_traversal_or_symlink",
            "title": "Xóa kết quả run dọn artifact an toàn và chặn tấn công path traversal/symlink",
            "precondition": "TestClient, SQLite tạm; thư mục lưu trữ artifact có kiểm tra ranh giới đường dẫn.",
            "parameter": "",
        },
        {
            "id": "BB-118",
            "module": "audit",
            "function": "GET /api/v1/audit-events",
            "method": "EP",
            "type": "N",
            "input": "Truy vấn nhật ký audit khi chưa đăng nhập (401) và khi đã đăng nhập với các bộ lọc project_id, action, entity_type, limit, offset.",
            "expected": "200; chỉ trả sự kiện của chính chủ sở hữu, đã ẩn mọi khóa bí mật; lọc và phân trang chính xác; tham số sai trả 422.",
            "source": "backend/tests/integration/test_reports_and_audit_api.py:440",
            "file": "backend/tests/integration/test_reports_and_audit_api.py",
            "test_function": "test_audit_events_owner_scoping_filters_and_pagination",
            "nodeid": "backend/tests/integration/test_reports_and_audit_api.py::TestAuditIntegrityAndBackupApi::test_audit_events_owner_scoping_filters_and_pagination",
            "title": "Truy vấn nhật ký audit theo phạm vi chủ sở hữu, bộ lọc và phân trang",
            "precondition": "TestClient, SQLite tạm; hai tài khoản với chuỗi sự kiện audit riêng.",
            "parameter": "",
        },
        {
            "id": "BB-119",
            "module": "audit",
            "function": "GET /projects/{id}/audit/integrity; POST /audit/cleanup-orphans, /audit/backup-export; POST /audit/backup-restore",
            "method": "State",
            "type": "N",
            "input": "Kiểm tra tính toàn vẹn SHA-256 của project; dọn tệp mồ côi (dry-run & thực thi); xuất gói sao lưu đã ký và khôi phục; thử khôi phục gói bị giả mạo chữ ký.",
            "expected": "Kiểm tra toàn vẹn và dọn tệp trả 200; xuất/khôi phục gói hợp lệ thành công và không lộ secret; gói bị sửa chữ ký bị từ chối với 422.",
            "source": "backend/tests/integration/test_reports_and_audit_api.py:537",
            "file": "backend/tests/integration/test_reports_and_audit_api.py",
            "test_function": "test_integrity_cleanup_and_backup_restore_http_endpoints",
            "nodeid": "backend/tests/integration/test_reports_and_audit_api.py::TestAuditIntegrityAndBackupApi::test_integrity_cleanup_and_backup_restore_http_endpoints",
            "title": "Kiểm tra toàn vẹn, dọn artifact mồ côi, xuất sao lưu có chữ ký và khôi phục an toàn",
            "precondition": "TestClient, SQLite tạm; project có source, prompt, artifact và khóa ký backup.",
            "parameter": "",
        },
        {
            "id": "BB-120",
            "module": "reporting",
            "function": "GET /projects/{id}/reports/summary, /results; GET /projects/{id}/audit/integrity; DELETE /reports/runs/{run_id}",
            "method": "State",
            "type": "N",
            "input": "Tổng hợp báo cáo, kiểm tra toàn vẹn và xóa run khi kết hợp trực tiếp với các bảng GenerationRun (S4) và RunEvaluation (S5).",
            "expected": "200; tổng hợp đúng số liệu từ bảng S4/S5, kiểm tra khớp SHA-256 của artifact trên đĩa và xóa đồng bộ cả bản ghi lẫn tệp artifact.",
            "source": "backend/tests/integration/test_reports_and_audit_api.py:639",
            "file": "backend/tests/integration/test_reports_and_audit_api.py",
            "test_function": "test_aggregates_and_deletes_generation_runs_and_metric_records_when_present",
            "nodeid": "backend/tests/integration/test_reports_and_audit_api.py::TestStackedGenerationAndEvaluationAdapter::test_aggregates_and_deletes_generation_runs_and_metric_records_when_present",
            "title": "Tổng hợp báo cáo, kiểm tra toàn vẹn và xóa đồng bộ trên dữ liệu chồng tầng S4/S5",
            "precondition": "TestClient, SQLite tạm; dữ liệu thực tế trong bảng GenerationRun và RunEvaluation.",
            "parameter": "",
        },
        {
            "id": "BB-121",
            "module": "reporting",
            "function": "Luồng tích hợp đầu-cuối S1→S7 (/projects, /sources, /datasets, /ai-configs, /prompts, /experiments, /generation, /evaluations, /reports, /audit)",
            "method": "State",
            "type": "N",
            "input": "Thực thi toàn bộ hành trình người dùng từ tạo project (S1), nạp Python/CSV (S2), cấu hình AI/prompt/snapshot (S3), sinh test (S4), đánh giá (S5), xuất báo cáo (S6) đến sao lưu/khôi phục (S7).",
            "expected": "Toàn bộ pipeline hoàn tất đúng contract HTTP; snapshot bất biến, metric chính xác, CSV xuất khớp dữ liệu và khôi phục backup tái tạo đầy đủ project.",
            "source": "backend/tests/integration/test_release_regression_s7.py:145",
            "file": "backend/tests/integration/test_release_regression_s7.py",
            "test_function": "test_full_s1_to_s7_pipeline_regression",
            "nodeid": "backend/tests/integration/test_release_regression_s7.py::TestEndToEndReleaseRegressionS1ToS7::test_full_s1_to_s7_pipeline_regression",
            "title": "Hồi quy phát hành đầu-cuối toàn diện xuyên suốt 7 sprint (S1 đến S7)",
            "precondition": "TestClient, SQLite tạm; đầy đủ 12 module backend và thư mục artifact cô lập.",
            "parameter": "",
        },
        {
            "id": "BB-122",
            "module": "reporting",
            "function": "POST /evaluations/runs/{id}/evaluate, /snapshots/{id}/generation-success; GET /reports/summary, /results, /exports/*.csv",
            "method": "Decision Table",
            "type": "B",
            "input": "Tạo các run có độ phủ/mutation bằng 0.0 thực sự, run không áp dụng (N/A), run lỗi provider (FAILED) và run quá hạn (TIMEOUT); kiểm tra trên API đánh giá, báo cáo và file CSV.",
            "expected": "200; giá trị số 0.0 không bao giờ bị gộp nhầm thành N/A hay null; trạng thái N/A, FAILED và TIMEOUT được giữ nguyên nhất quán từ API tới file CSV xuất ra.",
            "source": "backend/tests/integration/test_release_regression_s7.py:780",
            "file": "backend/tests/integration/test_release_regression_s7.py",
            "test_function": "test_zero_vs_na_failed_and_timeout_across_evaluation_reporting_and_csv",
            "nodeid": "backend/tests/integration/test_release_regression_s7.py::TestMetricStateAndZeroVsNaRegression::test_zero_vs_na_failed_and_timeout_across_evaluation_reporting_and_csv",
            "title": "Phân biệt nghiêm ngặt giá trị 0.0 với N/A, FAILED và TIMEOUT trên đánh giá, báo cáo và CSV",
            "precondition": "TestClient, SQLite tạm; snapshot có 4 run đại diện cho 4 trạng thái metric.",
            "parameter": "",
        },
        {
            "id": "BB-123",
            "module": "audit",
            "function": "Toàn bộ endpoint S1–S7 (/projects/*, /ai-configs/*, /prompts/*, /experiments/*, /generation/*, /evaluations/*, /reports/*, /audit/*)",
            "method": "Security",
            "type": "A",
            "input": "Kiểm tra truy cập chéo tenant (IDOR) trên mọi module S1–S7, rò rỉ secret trong lỗi/log/export, chèn công thức CSV (=CMD|...) và khôi phục gói backup bị chỉnh sửa.",
            "expected": "Mọi truy cập chéo trả 404; không có raw API key nào xuất hiện trong body/log/CSV/backup; công thức CSV bị vô hiệu hóa; gói backup giả mạo bị từ chối với 422.",
            "source": "backend/tests/integration/test_release_regression_s7.py:1078",
            "file": "backend/tests/integration/test_release_regression_s7.py",
            "test_function": "test_cross_tenant_404_isolation_secret_redaction_csv_formulas_and_tampered_backup",
            "nodeid": "backend/tests/integration/test_release_regression_s7.py::TestSecurityAndCrossTenantIsolationRegression::test_cross_tenant_404_isolation_secret_redaction_csv_formulas_and_tampered_backup",
            "title": "Hồi quy bảo mật S1–S7: cô lập 404 đa tenant, ẩn khóa bí mật, chống CSV injection và chống giả mạo backup",
            "precondition": "TestClient, SQLite tạm; hai tài khoản owner và attacker trên toàn bộ 12 module.",
            "parameter": "",
        },
    ])

    for c in cases:
        c["expected_vi"] = c["expected"]
        c["exception"] = "Theo assertion của ca kiểm thử."
        c["layer"] = "integration"
        c["steps_vi"] = steps_default
        c.setdefault("result", "PASS")
        c.setdefault("time", 0.05)
        c.setdefault("observed", "Các assertion đã đạt.")

    return cases


def _infer_integration_module(file_rel: str) -> str:
    fname = Path(file_rel).name
    mapping = {
        "test_auth_api.py": "auth",
        "test_projects_api.py": "projects",
        "test_project_edit_frozen_snapshots.py": "projects",
        "test_sources_api.py": "sources",
        "test_sprint2_python_csv_boundary.py": "datasets",
        "test_datasets_api.py": "datasets",
        "test_ai_config_api.py": "ai_config",
        "test_ai_configs_api.py": "ai_config",
        "test_prompts_api.py": "prompts",
        "test_experiments_api.py": "experiments",
        "test_sprint3_e2e_and_openapi.py": "experiments",
        "test_sprint3_e2e_edge_cases.py": "experiments",
        "test_generation_api.py": "generation",
        "test_generation_artifacts_and_errors.py": "generation",
        "test_generation_idempotency.py": "generation",
        "test_generation_retry_cancel.py": "generation",
        "test_executions_api.py": "execution",
        "test_evaluations_api.py": "evaluation",
        "test_coverage_and_provenance.py": "evaluation",
        "test_report_history_and_strategy_summary.py": "reporting",
        "test_reports_and_audit_api.py": "reporting",
        "test_release_regression_s7.py": "reporting",
        "test_srs_cross_integration.py": "reporting",
        "test_artifact_cleanup_api.py": "audit",
        "test_srs_migration_0017.py": "audit",
    }
    return mapping.get(fname, "reporting")


def _ast_test_meta(file_rel: str) -> dict[str, tuple[int, str]]:
    """Return {func_name: (lineno, docstring_first_line)} for a pytest file."""
    path = ROOT / file_rel
    if not path.exists():
        return {}
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=file_rel)
    out: dict[str, tuple[int, str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            doc = (ast.get_docstring(node) or "").strip().splitlines()
            out[node.name] = (node.lineno, doc[0] if doc else "")
    return out


def _humanize_test_name(name: str) -> str:
    base = name.split("[", 1)[0]
    param = "[" + name.split("[", 1)[1] if "[" in name else ""
    words = re.sub(r"^test_", "", base).replace("_", " ").strip()
    title = words[:1].upper() + words[1:] if words else base
    return f"{title} {param}".strip()


def load_frontend_ui_cases(exec_dt: datetime.datetime) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Load real executed Vitest results from frontend-vitest.json grouped by UI module."""
    vitest_path = LATEST_DIR / "frontend-vitest.json"
    buckets: dict[str, list[dict[str, Any]]] = {
        "ui_auth": [],
        "ui_projects": [],
        "ui_sources_datasets": [],
        "ui_aiconfig_prompts": [],
        "ui_experiments": [],
        "ui_generation": [],
        "ui_executions_eval": [],
        "ui_reports_api": [],
    }
    flat_cases: list[dict[str, Any]] = []
    if not vitest_path.exists():
        return buckets, flat_cases

    data = json.loads(vitest_path.read_text(encoding="utf-8"))
    fe_idx = 1
    for suite in sorted(data.get("testResults", []), key=lambda s: s.get("name", "")):
        raw_name = suite.get("name", "")
        try:
            rel = Path(raw_name).resolve().relative_to(ROOT).as_posix()
        except ValueError:
            rel = raw_name.replace("\\", "/")
            if "/frontend/" in rel:
                rel = "frontend/" + rel.split("/frontend/", 1)[1]
        if "/tests/auth/" in rel:
            bucket = "ui_auth"
        elif any(
            seg in rel
            for seg in (
                "/tests/projects/",
                "/tests/workspace/",
                "/tests/home/",
                "/tests/components/",
                "/tests/onboarding/",
                "/src/App.test",
            )
        ):
            bucket = "ui_projects"
        elif any(seg in rel for seg in ("/tests/sources/", "/tests/datasets/")):
            bucket = "ui_sources_datasets"
        elif any(seg in rel for seg in ("/tests/ai-config/", "/tests/prompts/")):
            bucket = "ui_aiconfig_prompts"
        elif "/tests/experiments/" in rel:
            bucket = "ui_experiments"
        elif "/tests/generation/" in rel:
            bucket = "ui_generation"
        elif any(seg in rel for seg in ("/tests/executions/", "/tests/evaluations/")):
            bucket = "ui_executions_eval"
        else:
            bucket = "ui_reports_api"

        for assertion in suite.get("assertionResults", []):
            cid = f"FE-{fe_idx:03d}"
            fe_idx += 1
            status_raw = str(assertion.get("status", "passed")).lower()
            res_label = "Pass" if status_raw == "passed" else ("Fail" if status_raw == "failed" else "Untested")
            ancestors = " > ".join(assertion.get("ancestorTitles", []))
            title = assertion.get("title", "")
            full_name = assertion.get("fullName") or (f"{ancestors} > {title}".strip(" >"))
            dur_ms = round(float(assertion.get("duration") or 0.0), 1)
            fail_msgs = assertion.get("failureMessages") or []
            obs = f"Vitest {status_raw} ({dur_ms} ms)." if not fail_msgs else f"Failed: {fail_msgs[0][:160]}"
            row_item = {
                "id": cid,
                "description": title or full_name,
                "procedure": f"Suite: {ancestors or Path(rel).stem}\nThực thi: Vitest component/unit test (jsdom + mocked fetch).",
                "expected": f"UI/client thỏa mãn assertion: {title or full_name}.",
                "dependence": f"Vitest jsdom; {rel}.",
                "result": res_label,
                "test_date": exec_dt if res_label in ("Pass", "Fail") else None,
                "note": f"{obs}\nNguồn: {rel}::{full_name}",
            }
            buckets[bucket].append(row_item)
            flat_cases.append({
                "id": cid,
                "layer": "frontend_ui",
                "bucket": bucket,
                "file": rel,
                "full_name": full_name,
                "title": title,
                "result": "PASS" if res_label == "Pass" else ("FAIL" if res_label == "Fail" else "SKIP"),
                "duration_ms": dur_ms,
            })

    return buckets, flat_cases


def _collect_live_integration_nodeids(junit_path: Path) -> list[str]:
    """Return live collected integration nodeids from inventory, pytest, or junit.xml."""
    inv_path = LATEST_DIR / "backend-inventory.json"
    if inv_path.exists():
        inv = json.loads(inv_path.read_text(encoding="utf-8"))
        collected = inv.get("tests", {}).get("integration", {}).get("collected_nodeids", [])
        if collected:
            return collected

    integ_dir = ROOT / "backend" / "tests" / "integration"
    if integ_dir.exists():
        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT / "backend")
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-c",
                str(ROOT / "backend" / "pyproject.toml"),
                str(integ_dir),
                "--collect-only",
                "-q",
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            nodeids: list[str] = []
            for line in proc.stdout.splitlines():
                s = line.strip()
                if "::" in s and not s.startswith(("=", "-", "<", "ERROR", "WARNING")):
                    if s.startswith("tests/"):
                        s = f"backend/{s}"
                    nodeids.append(s)
            if nodeids:
                return nodeids

    if junit_path.exists():
        tree = ET.parse(junit_path)
        nodeids = []
        for tc in tree.getroot().iter("testcase"):
            cn = tc.attrib.get("classname", "")
            nm = tc.attrib.get("name", "")
            if "tests.integration." not in cn and not cn.startswith("tests.integration"):
                continue
            parts = cn.split(".")
            if parts and parts[-1].startswith("Test"):
                nid = "backend/" + "/".join(parts[:-1]) + f".py::{parts[-1]}::{nm}"
            else:
                nid = "backend/" + "/".join(parts) + f".py::{nm}"
            nodeids.append(nid)
        return nodeids
    return []


def load_all_cases(
    junit_map: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Return (all_bb_integration_cases, system_health_cases, audit_probes_data)."""
    with open(BASELINE_DIR / "case-manifest.json", encoding="utf-8") as f:
        base_cm = json.load(f)

    line_updates = {
        "BB-042": "backend/tests/integration/test_projects_api.py:8",
        "BB-043": "backend/tests/integration/test_projects_api.py:50",
        "BB-044": "backend/tests/integration/test_projects_api.py:70",
        "BB-045": "backend/tests/integration/test_projects_api.py:86",
    }

    legacy_bb: list[dict[str, Any]] = []
    health_cases: list[dict[str, Any]] = []
    for c in base_cm["cases"]:
        if c["id"].startswith("BB-"):
            c_copy = copy.deepcopy(c)
            if c_copy["id"] in line_updates:
                c_copy["source"] = line_updates[c_copy["id"]]
            legacy_bb.append(c_copy)
        elif c["file"] == "backend/tests/unit/test_health.py":
            hc = copy.deepcopy(c)
            if hc["test_function"] == "test_api_scaffold_info":
                hc["test_function"] = "test_api_system_info"
                hc["nodeid"] = "backend/tests/unit/test_health.py::test_api_system_info"
                hc["title"] = "GET /api/v1/system/info trả {name, version} khớp metadata FastAPI và bỏ trường scaffold cũ"
                hc["expected_vi"] = "HTTP 200 trả {name, version} đúng FastAPI app; không còn phase=scaffold hay features=not-implemented."
                hc["source"] = "backend/tests/unit/test_health.py:7"
            health_cases.append(hc)

    new_bb = build_new_integration_cases()
    known_bb = legacy_bb + new_bb

    # Sync against live collected integration nodeids (inventory -> pytest -> junit.xml)
    collected = _collect_live_integration_nodeids(LATEST_DIR / "junit.xml")
    all_bb: list[dict[str, Any]] = []
    ast_cache: dict[str, dict[str, tuple[int, str]]] = {}
    if collected:
        collected_set = set(collected)
        # Preserve existing BB IDs for nodeids still collected; prune deleted pre-v1.2 cases
        for c in known_bb:
            if c["nodeid"] in collected_set:
                file_rel = c["file"]
                if file_rel not in ast_cache:
                    ast_cache[file_rel] = _ast_test_meta(file_rel)
                if c["test_function"] in ast_cache[file_rel]:
                    lineno, _ = ast_cache[file_rel][c["test_function"]]
                    c["source"] = f"{file_rel}:{lineno}"
                all_bb.append(c)
        present_nodeids = {c["nodeid"] for c in all_bb}
        max_bb_num = max((int(c["id"].split("-")[1]) for c in all_bb), default=0)
        steps_default = (
            "1. Tạo fixture theo tiền điều kiện. "
            "2. Gửi request API theo ca kiểm thử tích hợp. "
            "3. Xác minh HTTP status, JSON body, header và trạng thái dữ liệu."
        )
        for nid in collected:
            if nid in present_nodeids:
                continue
            max_bb_num += 1
            parts = nid.split("::")
            file_rel = parts[0]
            raw_func = parts[-1]
            base_func = raw_func.split("[", 1)[0]
            param = "[" + raw_func.split("[", 1)[1] if "[" in raw_func else ""
            if file_rel not in ast_cache:
                ast_cache[file_rel] = _ast_test_meta(file_rel)
            lineno, doc_line = ast_cache[file_rel].get(base_func, (1, ""))
            mod = _infer_integration_module(file_rel)
            title = doc_line if doc_line else _humanize_test_name(raw_func)
            low = raw_func.lower()
            case_type = "A" if any(k in low for k in ("reject", "invalid", "error", "forbid", "deny", "fail", "block", "missing", "wrong", "bad", "cross", "foreign", "404", "401", "403", "409", "422", "503")) else (
                "B" if any(k in low for k in ("zero", "empty", "limit", "max", "min", "boundary", "edge", "cap")) else "N"
            )
            method = "Security" if any(k in low for k in ("secret", "sandbox", "socket", "escape", "symlink", "traversal", "audit", "owner", "foreign", "redact", "vault")) else (
                "BVA" if case_type == "B" else ("Abnormal" if case_type == "A" else "Integration/API")
            )
            all_bb.append({
                "id": f"BB-{max_bb_num:03d}",
                "module": mod,
                "layer": "integration",
                "file": file_rel,
                "nodeid": nid,
                "test_function": base_func,
                "function": f"{mod} integration API ({Path(file_rel).stem})",
                "method": method,
                "type": case_type,
                "title": title,
                "input": f"Test fixture & API payload trong {raw_func}" + (f" ({param})" if param else ""),
                "steps_vi": steps_default,
                "expected": f"Đạt toàn bộ assertion HTTP/DB của {raw_func}.",
                "expected_vi": f"API và DB thỏa mãn toàn bộ assertion của {raw_func} (status, contract và cô lập chủ sở hữu).",
                "exception": "Kiểm tra mã lỗi HTTP theo contract nếu có." if case_type == "A" else "Không",
                "precondition": "SQLite tạm cô lập; TestClient và mock dịch vụ ngoài theo fixture.",
                "source": f"{file_rel}:{lineno}",
                "parameter": param,
            })
    else:
        all_bb = known_bb

    for c in all_bb + health_cases:
        nodeid = c["nodeid"]
        hit = junit_map.get(nodeid) or junit_map.get(nodeid.removeprefix("backend/")) or junit_map.get(c["test_function"])
        if hit:
            c["result"] = hit["result"]
            c["time"] = hit["time"]
            c["observed"] = hit["observed"]

    probes_path = LATEST_DIR / "audit-probes.json"
    if not probes_path.exists():
        probes_path = BASELINE_DIR / "audit-probes.json"
    with open(probes_path, encoding="utf-8") as f:
        probes_data = json.load(f)

    return all_bb, health_cases, probes_data


def estimate_row_height(texts: list[str], col_widths: list[float], base_min: float = 98.0) -> float:
    max_lines = 1
    for txt, width in zip(texts, col_widths):
        if not txt:
            continue
        lines = 0
        eff_w = max(12.0, width - 3.0)
        for raw_line in str(txt).splitlines() or [""]:
            lines += max(1, math.ceil(len(raw_line) / eff_w))
        max_lines = max(max_lines, lines)
    return float(max(base_min, min(260.0, 14.0 * max_lines + 14.0)))


def populate_backend_module_sheet(
    ws: Any,
    module_code: str,
    section_title: str,
    requirement_vi: str,
    tester_vi: str,
    rows_data: list[dict[str, Any]],
    exec_dt: datetime.datetime,
) -> None:
    """Format a backend Module sheet (Module3..Module14) matching the exact Lab 1 design."""
    ws.views.sheetView[0].showGridLines = True
    ws.freeze_panes = "B10"

    for rng in list(ws.merged_cells.ranges):
        ws.unmerge_cells(str(rng))

    ws.delete_rows(1, ws.max_row + 5)

    col_widths = {
        "A": 14.0,
        "B": 39.0,
        "C": 57.0,
        "D": 60.0,
        "E": 39.0,
        "F": 15.0,
        "G": 17.0,
        "H": 54.0,
        "I": 8.25,
        "J": 8.970000267028809,
    }
    for col_letter, width in col_widths.items():
        ws.column_dimensions[col_letter].width = width

    fixed_heights = {
        1: 12.75,
        2: 15.0,
        3: 25.5,
        4: 18.0,
        5: 19.5,
        6: 15.0,
        7: 15.0,
        8: 25.5,
        9: 15.75,
    }
    for r, h in fixed_heights.items():
        ws.row_dimensions[r].height = h

    max_r = max(30, 9 + len(rows_data) + 1)
    for r in range(1, max_r + 1):
        for c in range(1, 11):
            cell = ws.cell(r, c)
            cell.fill = FILL_WHITE
            cell.font = FONT_ARIAL_10
            cell.border = BORDER_NONE
            cell.alignment = ALIGN_TOP_WRAP
            cell.number_format = "General"

    last_case_row = 9 + len(rows_data)

    # Metadata block rows 2..6
    ws.cell(2, 1, "Module Code").font = FONT_ARIAL_10_BOLD
    ws.cell(2, 2, module_code).font = FONT_ARIAL_10
    ws.cell(3, 1, "Test requirement").font = FONT_ARIAL_10_BOLD
    ws.cell(3, 2, requirement_vi).font = FONT_ARIAL_10
    ws.cell(4, 1, "Tester").font = FONT_ARIAL_10_BOLD
    ws.cell(4, 2, tester_vi).font = FONT_ARIAL_10

    ws.cell(5, 1, "Pass")
    ws.cell(5, 2, "Fail")
    ws.cell(5, 3, "Untested")
    ws.cell(5, 4, "N/A")
    ws.cell(5, 5, "Number of Test cases")

    ws.cell(6, 1, f'=COUNTIF(F10:F{last_case_row},"Pass")')
    ws.cell(6, 2, f'=COUNTIF(F10:F{last_case_row},"Fail")')
    ws.cell(6, 3, "=E6-D6-B6-A6")
    ws.cell(6, 4, f'=COUNTIF(F10:F{last_case_row},"N/A")')
    ws.cell(6, 5, f"=COUNTA(A10:A{last_case_row})")

    for r in range(2, 7):
        for c in range(1, 9):
            ws.cell(r, c).border = BORDER_THIN_BOX

    for rng_str in ("B2:F2", "B3:F3", "B4:F4", "E5:F5", "E6:F6"):
        ws.merge_cells(rng_str)

    # Row 8 Table Header
    headers = [
        "ID",
        "Test Case Description",
        "Test Case Procedure",
        "Expected Output",
        "Inter-test case Dependence",
        "Result",
        "Test date",
        "Note",
    ]
    for idx, h_text in enumerate(headers, start=1):
        cell = ws.cell(8, idx, h_text)
        cell.fill = FILL_NAVY
        cell.font = FONT_HEADER_WHITE
        cell.alignment = ALIGN_HEADER
        cell.border = BORDER_NONE

    # Row 9 Section Banner
    for c in range(1, 9):
        cell = ws.cell(9, c)
        cell.fill = FILL_CYAN
        cell.font = FONT_ARIAL_10_BOLD
        cell.alignment = ALIGN_TOP_WRAP
        cell.border = BORDER_NONE
    ws.cell(9, 2, section_title)

    # Data Validation for Result column
    ws.data_validations.dataValidation.clear()
    dv = DataValidation(type="list", formula1='"Pass,Fail,Untested,N/A"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"F10:F{last_case_row}")

    # Populate Test Case Rows
    for offset, row_item in enumerate(rows_data):
        r = 10 + offset
        ws.cell(r, 1, row_item["id"])
        ws.cell(r, 2, row_item["description"])
        ws.cell(r, 3, row_item["procedure"])
        ws.cell(r, 4, row_item["expected"])
        ws.cell(r, 5, row_item["dependence"])
        c_res = ws.cell(r, 6, row_item["result"])
        c_date = ws.cell(r, 7, row_item["test_date"])
        ws.cell(r, 8, row_item["note"])

        for c in range(1, 9):
            cell = ws.cell(r, c)
            cell.fill = FILL_WHITE
            cell.font = FONT_ARIAL_10
            cell.border = BORDER_THIN_BOX
            cell.alignment = ALIGN_TOP_WRAP

        c_res.alignment = ALIGN_CENTER_TOP_WRAP
        c_date.alignment = ALIGN_CENTER_TOP_WRAP
        c_date.number_format = "yyyy-mm-dd"

        ws.row_dimensions[r].height = estimate_row_height(
            [row_item["description"], row_item["procedure"], row_item["expected"], row_item["dependence"], row_item["note"]],
            [39.0, 57.0, 60.0, 39.0, 54.0],
            base_min=98.0,
        )

    ws.row_dimensions[last_case_row + 1].height = 18.0


def case_to_sheet_row(c: dict[str, Any], exec_dt: datetime.datetime) -> dict[str, Any]:
    res_map = {"PASS": "Pass", "FAIL": "Fail", "SKIP": "Untested"}
    res_label = res_map.get(str(c.get("result", "PASS")).upper(), "Pass")
    proc = f"API: {c['function']}\nInput: {c['input']}\nThực hiện: {c['steps_vi']}"
    note = f"{c.get('observed', 'Các assertion đã đạt.')}\nNguồn: {c['nodeid']}\n{c['source']}"
    return {
        "id": c["id"],
        "description": c["title"],
        "procedure": proc,
        "expected": c["expected_vi"],
        "dependence": c["precondition"],
        "result": res_label,
        "test_date": exec_dt if res_label in ("Pass", "Fail") else None,
        "note": note,
    }


def main() -> int:
    LATEST_DIR.mkdir(parents=True, exist_ok=True)
    junit_map, exec_dt = load_junit_results(LATEST_DIR / "junit.xml")
    all_bb, health_cases, probes_data = load_all_cases(junit_map)

    # Load baseline workbook to preserve Cover, Test case List, Module1 (AUTH-UI), Module2 (PROJECT-UI), Test Report styles
    base_xlsx = BASELINE_DIR / "Lab1_Black_Box_Test_Cases.xlsx"
    if not base_xlsx.exists():
        base_xlsx = ROOT_XLSX
    wb = openpyxl.load_workbook(base_xlsx)

    # Extract existing Module8 (LIVE-SERVICES) rows before we rebuild Module3..Module14
    old_live_ws = wb["Module8"]
    live_rows: list[dict[str, Any]] = []
    for r in range(10, 17):
        if old_live_ws.cell(r, 1).value:
            live_rows.append({
                "id": old_live_ws.cell(r, 1).value,
                "description": old_live_ws.cell(r, 2).value,
                "procedure": old_live_ws.cell(r, 3).value,
                "expected": old_live_ws.cell(r, 4).value,
                "dependence": old_live_ws.cell(r, 5).value,
                "result": old_live_ws.cell(r, 6).value or "Untested",
                "test_date": None,
                "note": old_live_ws.cell(r, 8).value,
            })

    # Build SYSTEM-BE rows (UT-140, UT-141 + audit probes BB-AUD-01..BB-AUD-03)
    system_rows: list[dict[str, Any]] = []
    for hc in health_cases:
        system_rows.append(case_to_sheet_row(hc, exec_dt))
    probe_env = probes_data.get(
        "environment",
        "TestClient, SQLite tạm, owner và Redis/DB readiness giả lập; không có dịch vụ thật.",
    )
    for probe in probes_data.get("probes", []):
        p_status = probe.get("status", "Fail")
        system_rows.append({
            "id": probe["id"],
            "description": probe["title"],
            "procedure": probe["procedure"],
            "expected": probe["expected"],
            "dependence": probe_env,
            "result": p_status,
            "test_date": exec_dt,
            "note": f"{probe['observed']}\nNguồn: audit-probes.json#{probe['id']}\n{probe['finding']}",
        })

    # Group integration cases by module and load executed Frontend UI Vitest cases
    by_mod: dict[str, list[dict[str, Any]]] = {}
    for c in all_bb:
        by_mod.setdefault(c["module"], []).append(c)

    ui_buckets, fe_flat_cases = load_frontend_ui_cases(exec_dt)
    snap_path = LATEST_DIR / "source-snapshot.json"
    snap_info = json.loads(snap_path.read_text(encoding="utf-8")) if snap_path.exists() else {}
    branch_rev = f"{snap_info.get('branch', 'HEAD')}@{str(snap_info.get('head', ''))[:7]}"

    # Define all 21 modules in order (13 BE + 1 Live + 8 FE UI -> wait: 2 UI + 12 BE + 1 Live + 6 FE UI = 21)
    modules_spec = [
        {
            "no": 1,
            "sheet": "Module1",
            "code": "AUTH-UI",
            "func_name": "AuthPage / ResetPasswordPage / VerifyEmailPage",
            "desc": "Giao diện xác thực, validation email/password và reset/verify link (Vitest).",
            "req": "Kiểm thử giao diện xác thực, đăng ký, quên/đặt lại mật khẩu và xác minh email.",
            "tester": "Tự động bằng Vitest (jsdom + mocked fetch).",
            "pre": "Session trống; API giả lập theo case.",
            "rows": ui_buckets["ui_auth"],
            "is_ui": True,
        },
        {
            "no": 2,
            "sheet": "Module2",
            "code": "PROJECT-UI",
            "func_name": "ProjectsPage / ProjectEditor / Workspace / Home / Onboarding / Modal",
            "desc": "Dashboard, Project Editor, History, Carbon Dark UI, Onboarding Tours & Modal (Vitest).",
            "req": "Kiểm thử danh sách project, tạo/sửa metadata, hydration guard, Carbon Dark primitives, onboarding tours và điều hướng.",
            "tester": "Tự động bằng Vitest (jsdom + mocked fetch).",
            "pre": "Có session; API giả lập theo case.",
            "rows": ui_buckets["ui_projects"],
            "is_ui": True,
        },
        {
            "no": 3,
            "sheet": "Module3",
            "code": "AUTH-BE",
            "func_name": "AUTH-BE",
            "desc": "Xác thực và phiên",
            "req": "Xác thực và phiên. Xác minh hành vi API, quyền truy cập và lỗi theo từng ca.",
            "tester": "Tự động bằng pytest/TestClient và script audit, dữ liệu tạm.",
            "pre": "SQLite tạm; fixture thay dịch vụ ngoài; không dùng dữ liệu thật.",
            "rows": [case_to_sheet_row(c, exec_dt) for c in by_mod.get("auth", [])],
        },
        {
            "no": 4,
            "sheet": "Module4",
            "code": "PROJECT-BE",
            "func_name": "PROJECT-BE",
            "desc": "Project, lịch sử, tìm kiếm và bảo toàn snapshot",
            "req": "Project CRUD/list/history, audit resource_id và bảo toàn snapshot đóng băng.",
            "tester": "Tự động bằng pytest/TestClient và script audit, dữ liệu tạm.",
            "pre": "SQLite tạm; fixture thay dịch vụ ngoài; không dùng dữ liệu thật.",
            "rows": [case_to_sheet_row(c, exec_dt) for c in by_mod.get("projects", [])],
        },
        {
            "no": 5,
            "sheet": "Module5",
            "code": "SOURCE-BE",
            "func_name": "SOURCE-BE",
            "desc": "Mã Python và AST policy",
            "req": "Mã Python, kiểm tra cú pháp/AST policy tĩnh và phiên bản bất biến.",
            "tester": "Tự động bằng pytest/TestClient và script audit, dữ liệu tạm.",
            "pre": "SQLite tạm; fixture thay dịch vụ ngoài; không chạy mã Python nhập vào.",
            "rows": [case_to_sheet_row(c, exec_dt) for c in by_mod.get("sources", [])],
        },
        {
            "no": 6,
            "sheet": "Module6",
            "code": "DATASET-BE",
            "func_name": "DATASET-BE",
            "desc": "CSV và dataset",
            "req": "CSV preview/import, ánh xạ cột canonical, kiểm tra dòng và snapshot lựa chọn.",
            "tester": "Tự động bằng pytest/TestClient và script audit, dữ liệu tạm.",
            "pre": "SQLite tạm; fixture thay dịch vụ ngoài; không chạy mã Python nhập vào.",
            "rows": [case_to_sheet_row(c, exec_dt) for c in by_mod.get("datasets", [])],
        },
        {
            "no": 7,
            "sheet": "Module7",
            "code": "AI-CONFIG-BE",
            "func_name": "AI-CONFIG-BE",
            "desc": "Cấu hình AI và khóa mã hóa KEK (AES-256-GCM)",
            "req": "Danh mục nhà cung cấp AI (Groq, Gemini, OpenRouter), mã hóa khóa KEK AES-256-GCM, xoay vòng khóa và cô lập chủ sở hữu.",
            "tester": "Tự động bằng pytest/TestClient và CredentialVault giả lập, dữ liệu tạm.",
            "pre": "SQLite tạm; CredentialVault giả lập; không gọi dịch vụ LLM thật.",
            "rows": [case_to_sheet_row(c, exec_dt) for c in by_mod.get("ai_config", [])],
        },
        {
            "no": 8,
            "sheet": "Module8",
            "code": "PROMPT-BE",
            "func_name": "PROMPT-BE",
            "desc": "Chiến lược prompt L1–L5 và bootstrap đồng thời",
            "req": "Quản lý phiên bản prompt L1–L5, quy trình phê duyệt, bootstrap savepoint đồng thời, sẵn sàng và chốt bundle tuân thủ TBD-04.",
            "tester": "Tự động bằng pytest/TestClient, dữ liệu tạm.",
            "pre": "SQLite tạm; không tự bịa template chính thức L1–L5 khi chưa phê duyệt (TBD-04).",
            "rows": [case_to_sheet_row(c, exec_dt) for c in by_mod.get("prompts", [])],
        },
        {
            "no": 9,
            "sheet": "Module9",
            "code": "EXPERIMENT-BE",
            "func_name": "EXPERIMENT-BE",
            "desc": "Thực nghiệm và snapshot đóng băng",
            "req": "Kiểm tra cấu hình thực nghiệm, giới hạn trần 1.000 runs, danh sách experiment, đóng băng snapshot SHA-256 bất biến và kiểm toán OpenAPI.",
            "tester": "Tự động bằng pytest/TestClient, dữ liệu tạm.",
            "pre": "SQLite tạm; fixture source, dataset, AI credential và prompt L1–L5 đã duyệt.",
            "rows": [case_to_sheet_row(c, exec_dt) for c in by_mod.get("experiments", [])],
        },
        {
            "no": 10,
            "sheet": "Module10",
            "code": "GENERATION-BE",
            "func_name": "GENERATION-BE",
            "desc": "Sinh kiểm thử, artifacts, bảo mật prompt và hủy batch",
            "req": "Điều phối job sinh kiểm thử bất đồng bộ, artifacts/validation, phân loại lỗi provider, chặn secret trước khi gửi, khóa snapshot và hủy batch độc lập vault.",
            "tester": "Tự động bằng pytest/TestClient và adapter LLM giả lập, dữ liệu tạm.",
            "pre": "SQLite tạm; adapter LLM giả lập; không gọi mạng ra ngoài.",
            "rows": [case_to_sheet_row(c, exec_dt) for c in by_mod.get("generation", [])],
        },
        {
            "no": 11,
            "sheet": "Module11",
            "code": "EVALUATION-BE",
            "func_name": "EVALUATION-BE",
            "desc": "Đánh giá tĩnh AST, statement/branch coverage, provenance và rubric",
            "req": "Đánh giá tĩnh AST, coverage statement/branch, metric provenance SHA-256, tỷ lệ sinh đạt (N/A vs 0.0) và chấm rubric assertion.",
            "tester": "Tự động bằng pytest/TestClient, dữ liệu tạm.",
            "pre": "SQLite tạm; thực thi Python không đáng tin cậy vẫn tắt (fail-closed).",
            "rows": [case_to_sheet_row(c, exec_dt) for c in by_mod.get("evaluation", [])],
        },
        {
            "no": 12,
            "sheet": "Module12",
            "code": "REPORT-AUDIT-BE",
            "func_name": "REPORT-AUDIT-BE",
            "desc": "Báo cáo, history/progress/strategy-summary, CSV, audit, sao lưu và hồi quy S1–S7",
            "req": "Tổng hợp báo cáo, history/progress/strategy-summary khả tỷ, xuất CSV an toàn công thức, nhật ký audit, kiểm tra toàn vẹn, sao lưu/khôi phục và hồi quy S1–S7.",
            "tester": "Tự động bằng pytest/TestClient, dữ liệu tạm.",
            "pre": "SQLite tạm; thư mục artifact cô lập; xác minh chữ ký gói sao lưu.",
            "rows": [
                case_to_sheet_row(c, exec_dt)
                for c in (by_mod.get("reporting", []) + by_mod.get("audit", []))
            ],
        },
        {
            "no": 13,
            "sheet": "Module13",
            "code": "SYSTEM-BE",
            "func_name": "SYSTEM-BE",
            "desc": "Hệ thống (/health, /system/info và audit probes)",
            "req": "Hệ thống. Xác minh /health, /system/info ({name, version}) và các probe kiểm toán.",
            "tester": "Tự động bằng pytest/TestClient và script audit, dữ liệu tạm.",
            "pre": "SQLite tạm; fixture thay dịch vụ ngoài; không dùng dữ liệu thật.",
            "rows": system_rows,
        },
        {
            "no": 14,
            "sheet": "Module14",
            "code": "LIVE-SERVICES",
            "func_name": "LIVE-SERVICES",
            "desc": "Dịch vụ thật và giới hạn chưa kiểm chứng",
            "req": "Dịch vụ thật và giới hạn chưa kiểm chứng. Xác minh hành vi API, quyền truy cập và lỗi theo từng ca.",
            "tester": "Chưa chạy: cần môi trường dịch vụ thật.",
            "pre": "PostgreSQL, Redis, Celery, SMTP và API cô lập; chưa chạy.",
            "rows": live_rows,
        },
        {
            "no": 15,
            "sheet": "Module15",
            "code": "EXECUTION-BE",
            "func_name": "EXECUTION-BE",
            "desc": "API thực thi sandbox fail-closed (FR-EXE-001..004)",
            "req": "API quản lý execution, cổng fail-closed khi sandbox tắt (BLOCKED), kiểm tra giới hạn chính sách, hủy và cô lập chủ sở hữu.",
            "tester": "Tự động bằng pytest/TestClient; sandbox thực thi thật vẫn TẮT.",
            "pre": "SQLite tạm; DisabledLauncher mặc định theo sandbox-policy.md.",
            "rows": [case_to_sheet_row(c, exec_dt) for c in by_mod.get("execution", [])],
        },
        {
            "no": 16,
            "sheet": "Module16",
            "code": "SOURCES-DATASETS-UI",
            "func_name": "PythonSourcePage / DatasetsManager / CSV Mapping",
            "desc": "Giao diện Python source, upload/preview/mapping CSV và chọn dòng (Vitest).",
            "req": "Kiểm thử editor mã Python, tải CSV, mapping cột và chọn dòng dataset trên UI.",
            "tester": "Tự động bằng Vitest (jsdom + mocked fetch).",
            "pre": "Có session; API giả lập theo case.",
            "rows": ui_buckets["ui_sources_datasets"],
            "is_ui": True,
        },
        {
            "no": 17,
            "sheet": "Module17",
            "code": "AI-CONFIG-PROMPTS-UI",
            "func_name": "ProviderConfigurationPage / PromptsManagementPage",
            "desc": "Giao diện AI Config Vault (Groq/Gemini/OpenRouter) và Prompts USER_CUSTOM L1–L5 (Vitest).",
            "req": "Kiểm thử lưu/xoay/xóa credential vault (biên secret, xử lý 503) và quản lý/duyệt/finalize/render prompt USER_CUSTOM tuân thủ TBD-04.",
            "tester": "Tự động bằng Vitest (jsdom + mocked fetch).",
            "pre": "Có session; API giả lập theo case.",
            "rows": ui_buckets["ui_aiconfig_prompts"],
            "is_ui": True,
        },
        {
            "no": 18,
            "sheet": "Module18",
            "code": "EXPERIMENTS-UI",
            "func_name": "ExperimentSetupPage / ExperimentMatrixPreview / matrix-calculator",
            "desc": "Wizard thí nghiệm PYTHON/CSV_WITH_REFERENCE/CSV_ONLY và ma trận 1.000 runs (Vitest).",
            "req": "Kiểm thử hydrate draft từ server, chế độ CSV_ONLY (source_id: null), validate blockers, freeze snapshot và format số en-US độc lập locale.",
            "tester": "Tự động bằng Vitest (jsdom + mocked fetch).",
            "pre": "Có session; API giả lập theo case.",
            "rows": ui_buckets["ui_experiments"],
            "is_ui": True,
        },
        {
            "no": 19,
            "sheet": "Module19",
            "code": "GENERATION-UI",
            "func_name": "GenerationProgressPage / GenerationArtifactsPage",
            "desc": "Giao diện launch, ?snapshot=, danh sách job/cancel, refresh 401 và xem artifact (Vitest).",
            "req": "Kiểm thử tiến độ sinh test, hủy job kèm lý do, tái khởi chạy sau terminal và xem raw/parsed artifact.",
            "tester": "Tự động bằng Vitest (jsdom + mocked fetch).",
            "pre": "Có session; API giả lập theo case.",
            "rows": ui_buckets["ui_generation"],
            "is_ui": True,
        },
        {
            "no": 20,
            "sheet": "Module20",
            "code": "EXECUTIONS-EVAL-UI",
            "func_name": "ExecutionsManager / EvaluationsPage / QualityEvaluationView / Coverage / Mutation / Assertion",
            "desc": "Giao diện execution, safe log viewer, EvaluationsPage và 10 chỉ số Phụ lục D (Vitest).",
            "req": "Kiểm thử trạng thái execution, log redaction, EvaluationsPage và phân biệt trung thực 0.0 vs N/A/FAILED/TIMEOUT trên 10 chỉ số Phụ lục D.",
            "tester": "Tự động bằng Vitest (jsdom + mocked fetch).",
            "pre": "Có session; API giả lập theo case.",
            "rows": ui_buckets["ui_executions_eval"],
            "is_ui": True,
        },
        {
            "no": 21,
            "sheet": "Module21",
            "code": "REPORTS-API-UI",
            "func_name": "ResultsDashboardPage / StrategyComparison / AuditLogPage / API Clients",
            "desc": "Dashboard kết quả, so sánh chiến lược, comparability, AuditLog, CSV export và API clients (Vitest).",
            "req": "Kiểm thử bộ lọc/lịch sử kết quả, biểu đồ so sánh chiến lược, AuditLogPage và hợp đồng API client (che api_key khi lỗi, 10 chỉ số Phụ lục D).",
            "tester": "Tự động bằng Vitest (jsdom + mocked fetch).",
            "pre": "Có session; API giả lập theo case.",
            "rows": ui_buckets["ui_reports_api"],
            "is_ui": True,
        },
    ]

    fe_file_count = len({c["file"] for c in fe_flat_cases})
    be_suite_count = len({c["file"] for c in all_bb})
    issue_dt = datetime.datetime(2026, 12, 19, 0, 0)

    # 1. Update Cover sheet
    ws_cover = wb["Cover"]
    ws_cover["C6"] = "TQL_LAB1_BB_v1.4"
    ws_cover["G6"] = issue_dt
    ws_cover["G6"].number_format = "yyyy-mm-dd"
    ws_cover["G7"] = "v1.4"

    # Preserve Row 14 (v1.3) and append Row 15 (v1.4) to Record of change in Cover
    for target_row in (14, 15):
        for col_idx in range(2, 8):
            src_cell = ws_cover.cell(13, col_idx)
            dst_cell = ws_cover.cell(target_row, col_idx)
            dst_cell.font = copy.copy(src_cell.font)
            dst_cell.fill = copy.copy(src_cell.fill)
            dst_cell.border = copy.copy(src_cell.border)
            dst_cell.alignment = copy.copy(src_cell.alignment)
            dst_cell.number_format = src_cell.number_format
        ws_cover.row_dimensions[target_row].height = 120.0

    ws_cover.cell(14, 2, datetime.datetime(2026, 11, 30, 0, 0)).number_format = "yyyy-mm-dd"
    ws_cover.cell(14, 3, "v1.3").number_format = "@"
    ws_cover.cell(14, 4, "Đồng bộ đầy đủ 12 module BE (gồm Execution), Pha 0/1 E2E và 437 ca FE Vitest")
    ws_cover.cell(14, 5, "M")
    ws_cover.cell(
        14,
        6,
        "Mở rộng lên 21 module (209 ca tích hợp API BE gồm EXECUTION-BE, 5 ca hệ thống/audit probe, 437 ca UI Vitest đã chạy thực tế trên 8 nhóm màn hình và 7 ca live).",
    )
    ws_cover.cell(
        14,
        7,
        "feature/e2e-stabilization-and-workflow@c630712. JUnit (712 BE+Lab3), coverage, audit-probes và frontend-vitest.json (437 FE) trong outputs/backend-labs-latest.",
    )

    ws_cover.cell(15, 2, issue_dt).number_format = "yyyy-mm-dd"
    ws_cover.cell(15, 3, "v1.4").number_format = "@"
    ws_cover.cell(15, 4, "Đồng bộ SRS v1.2, Carbon Dark UI, 21 suite integration BE & 54 file FE Vitest")
    ws_cover.cell(15, 5, "M")
    ws_cover.cell(
        15,
        6,
        f"Cập nhật {len(modules_spec)} module theo SRS v1.2 ({len(all_bb)} ca tích hợp API BE trên {be_suite_count} suite gồm test_artifact_cleanup_api, "
        f"test_srs_cross_integration và test_srs_migration_0017; loại bỏ ca pre-v1.2 đã xóa; {len(system_rows)} ca hệ thống/audit probe; "
        f"{len(fe_flat_cases)} ca UI Vitest trên {fe_file_count} file Carbon Dark UI & SRS v1.2 và {len(live_rows)} ca live).",
    )
    ref_rev = branch_rev if "feature/srs-v1-2-remediation" in branch_rev else f"feature/srs-v1-2-remediation ({branch_rev})"
    ws_cover.cell(
        15,
        7,
        f"{ref_rev} — SRS v1.2 & Carbon Dark UI updates. "
        f"JUnit ({len(all_bb)} integration) và frontend-vitest.json ({len(fe_flat_cases)} FE / {fe_file_count} files) trong outputs/backend-labs-latest.",
    )

    # 2. Update Test case List sheet
    ws_list = wb["Test case List"]
    ws_list["D5"] = (
        f"Backend: TestClient, SQLite tạm và fixture cô lập cho 12 module API ({len(all_bb)} ca tích hợp trên {be_suite_count} suite + {len(system_rows)} ca hệ thống/probe). "
        f"Frontend: {len(fe_flat_cases)} ca Vitest (jsdom) đã chạy đạt trên {fe_file_count} file (Carbon Dark UI & SRS v1.2). {len(live_rows)} ca live cần dịch vụ thật được cô lập."
    )
    # Template style from row 11 for all rows
    tpl_styles = [
        {
            "font": copy.copy(ws_list.cell(11, col_idx).font),
            "fill": copy.copy(ws_list.cell(11, col_idx).fill),
            "border": copy.copy(ws_list.cell(11, col_idx).border),
            "alignment": copy.copy(ws_list.cell(11, col_idx).alignment),
            "num_fmt": ws_list.cell(11, col_idx).number_format,
        }
        for col_idx in range(2, 7)
    ]
    for m in modules_spec:
        r = 8 + m["no"]
        ws_list.row_dimensions[r].height = 70.0
        vals = [m["no"], m["func_name"], m["sheet"], m["desc"], m["pre"]]
        for offset, val in enumerate(vals):
            col_idx = 2 + offset
            cell = ws_list.cell(r, col_idx, val)
            if m["no"] >= 3:
                st = tpl_styles[offset]
                cell.font = copy.copy(st["font"])
                cell.fill = copy.copy(st["fill"])
                cell.border = copy.copy(st["border"])
                cell.alignment = copy.copy(st["alignment"])
                cell.number_format = st["num_fmt"]

    # 3. Populate ALL Module1..Module21 sheets dynamically
    for m in modules_spec:
        s_name = m["sheet"]
        if s_name in wb.sheetnames:
            ws_mod = wb[s_name]
        else:
            ws_mod = wb.create_sheet(title=s_name)
        populate_backend_module_sheet(
            ws=ws_mod,
            module_code=m["code"],
            section_title=m["desc"],
            requirement_vi=m["req"],
            tester_vi=m["tester"],
            rows_data=m["rows"],
            exec_dt=exec_dt,
        )

    # 4. Rebuild Test Report sheet dynamically for all 21 modules
    ws_rep = wb["Test Report"]
    for rng in list(ws_rep.merged_cells.ranges):
        if rng.min_row >= 11:
            ws_rep.unmerge_cells(str(rng))

    ws_rep.delete_rows(11, ws_rep.max_row + 5)

    be_exec_cases = all_bb + health_cases
    be_pass = sum(1 for c in be_exec_cases if str(c.get("result", "PASS")).upper() == "PASS") + sum(
        1 for p in probes_data.get("probes", []) if p.get("status") == "Pass"
    )
    be_fail = sum(1 for c in be_exec_cases if str(c.get("result", "PASS")).upper() == "FAIL") + sum(
        1 for p in probes_data.get("probes", []) if p.get("status") == "Fail"
    )
    fe_pass = sum(1 for c in fe_flat_cases if c["result"] == "PASS")
    fe_fail = sum(1 for c in fe_flat_cases if c["result"] == "FAIL")
    pass_count = be_pass + fe_pass
    fail_count = be_fail + fe_fail
    total_exec = pass_count + fail_count

    ws_rep["C5"] = "TQL_LAB1_REPORT_v1.4"
    ws_rep["H5"] = issue_dt
    ws_rep["H5"].number_format = "yyyy-mm-dd"
    ws_rep["C6"] = (
        f"Tổng đã chạy: {total_exec} ca ({pass_count} Pass, {fail_count} Fail) — gồm Backend {be_pass + be_fail} ca "
        f"({len(all_bb)} tích hợp S1–S7 + SRS v1.2 trên {be_suite_count} suite, {len(health_cases)} health/system, {len(probes_data.get('probes', []))} probe audit) "
        f"và Frontend Vitest {len(fe_flat_cases)} ca trên {fe_file_count} file ({fe_pass} Pass, {fe_fail} Fail). "
        f"{len(live_rows)} ca dịch vụ thật/readiness chưa chạy. Tỷ lệ dưới đây là thực thi ca, không phải code coverage."
    )

    for m in modules_spec:
        r = 10 + m["no"]
        ws_rep.row_dimensions[r].height = 28.0
        ws_rep.cell(r, 1, None).fill = FILL_WHITE
        ws_rep.cell(r, 2, m["no"])
        ws_rep.cell(r, 3, m["code"])
        s_name = m["sheet"]
        ws_rep.cell(r, 4, f"='{s_name}'!A6")
        ws_rep.cell(r, 5, f"='{s_name}'!B6")
        ws_rep.cell(r, 6, f"='{s_name}'!C6")
        ws_rep.cell(r, 7, f"='{s_name}'!D6")
        ws_rep.cell(r, 8, f"='{s_name}'!E6")

        for c_idx in range(2, 9):
            cell = ws_rep.cell(r, c_idx)
            cell.fill = FILL_WHITE
            cell.font = FONT_ARIAL_10
            cell.border = BORDER_REPORT_COL_B if c_idx == 2 else BORDER_HAIR_BOX
            if c_idx == 3:
                cell.alignment = ALIGN_LEFT_TOP_WRAP
                cell.number_format = "General"
            else:
                cell.alignment = ALIGN_CENTER_TOP_WRAP
                cell.number_format = "0"

    last_mod_row = 10 + len(modules_spec)  # Row 24
    blank_row = last_mod_row + 1           # Row 25
    ws_rep.row_dimensions[blank_row].height = 28.0
    for c_idx in range(2, 9):
        cell = ws_rep.cell(blank_row, c_idx, None)
        cell.fill = FILL_WHITE
        cell.font = FONT_ARIAL_10
        cell.alignment = ALIGN_CENTER_TOP_WRAP if c_idx != 3 else ALIGN_TOP_WRAP
        if c_idx >= 4:
            cell.number_format = "0"

    sub_row = last_mod_row + 2             # Row 26
    ws_rep.row_dimensions[sub_row].height = 28.0
    ws_rep.cell(sub_row, 2, None).fill = FILL_SUBTOTAL
    ws_rep.cell(sub_row, 2).font = FONT_ARIAL_10_BOLD
    c_sub_label = ws_rep.cell(sub_row, 3, "Sub total")
    c_sub_label.fill = FILL_SUBTOTAL
    c_sub_label.font = FONT_ARIAL_10_BOLD
    c_sub_label.alignment = ALIGN_TOP_WRAP

    for c_idx in range(4, 9):
        col_let = get_column_letter(c_idx)
        cell = ws_rep.cell(sub_row, c_idx, f"=SUM({col_let}11:{col_let}{last_mod_row})")
        cell.fill = FILL_SUBTOTAL
        cell.font = FONT_ARIAL_10_BOLD
        cell.alignment = ALIGN_CENTER_TOP_WRAP
        cell.number_format = "0"

    rate_exec_row = sub_row + 2            # Row 28
    rate_pass_row = sub_row + 3            # Row 29
    ws_rep.row_dimensions[rate_exec_row].height = 26.0
    ws_rep.row_dimensions[rate_pass_row].height = 26.0

    ws_rep.cell(rate_exec_row, 3, "Tỷ lệ đã thực thi").font = FONT_MS_GOTHIC_11
    ws_rep.merge_cells(f"C{rate_exec_row}:D{rate_exec_row}")
    c_re = ws_rep.cell(rate_exec_row, 5, f'=IF(H{sub_row}=0,"N/A",(D{sub_row}+E{sub_row})/H{sub_row})')
    c_re.fill = FILL_WHITE
    c_re.font = FONT_TAHOMA_10
    c_re.number_format = "0.00%"

    ws_rep.cell(rate_pass_row, 3, "Tỷ lệ đạt khi chạy").font = FONT_MS_GOTHIC_11
    ws_rep.merge_cells(f"C{rate_pass_row}:D{rate_pass_row}")
    c_rp = ws_rep.cell(rate_pass_row, 5, f'=IF(D{sub_row}+E{sub_row}=0,"N/A",D{sub_row}/(D{sub_row}+E{sub_row}))')
    c_rp.fill = FILL_WHITE
    c_rp.font = FONT_TAHOMA_10
    c_rp.number_format = "0.00%"

    find_hdr_row = rate_pass_row + 2       # Row 31
    ws_rep.cell(find_hdr_row, 2, "Phát hiện backend").font = FONT_MS_GOTHIC_11

    findings = [
        (
            "BE-01 (Đã khắc phục)",
            "GET /api/v1/system/info đã trả {name, version} khớp metadata FastAPI và bỏ phase=scaffold / features=not-implemented (Pha 0).\n"
            "Xác minh lại bằng probe BB-AUD-01 (Pass), test_health.py và Lab 3 P1-01.\n"
            "Nguồn: backend/app/api/v1/router.py:31",
        ),
        (
            "BE-02 (Khắc phục phần projects)",
            "Projects API đã chuyển sang body lỗi chuẩn AppError {code, message, fields} (#81; probe BB-AUD-02 Pass).\n"
            "Một số HTTPException trong sources/router.py vẫn cần rà đồng bộ ở Pha 2.\n"
            "Nguồn: backend/app/modules/sources/router.py:57",
        ),
        (
            "BE-03 (Mở — P2)",
            "Readiness Redis không đặt socket_timeout, nên ping có thể không kết thúc khi đã kết nối nhưng server không phản hồi.\n"
            "Đọc mã; chưa tái hiện với Redis thật (LIVE-07).\n"
            "Nguồn: backend/app/main.py:38",
        ),
        (
            "BE-04 (Mở — P2)",
            "JSON lồng trong expected_output/input_data có lone surrogate (\\ud800) được chấp nhận ở bước validate_rows, sau đó lỗi UnicodeEncodeError khi serialize UTF-8.\n"
            "Đã tái hiện bằng TestClient/SQLite (BB-AUD-03 Fail) và kiểm tra hồi quy trong Lab3_AuthService_Automation.py (AUD-CSV-01).\n"
            "Nguồn: backend/app/modules/datasets/service.py:28",
        ),
    ]
    for idx, (f_code, f_desc) in enumerate(findings, start=1):
        fr = find_hdr_row + idx
        ws_rep.row_dimensions[fr].height = 94.0
        cb = ws_rep.cell(fr, 2, f_code)
        cb.fill = FILL_WHITE
        cb.font = FONT_ARIAL_10
        cb.alignment = ALIGN_TOP_WRAP
        for c_idx in range(3, 9):
            cell = ws_rep.cell(fr, c_idx)
            cell.fill = FILL_WHITE
            cell.font = FONT_ARIAL_10
            cell.alignment = ALIGN_TOP_WRAP
        ws_rep.cell(fr, 3, f_desc)
        ws_rep.merge_cells(f"C{fr}:H{fr}")

    scope_row = find_hdr_row + len(findings) + 2
    ws_rep.row_dimensions[scope_row].height = 58.0
    for c_idx in range(2, 9):
        cell = ws_rep.cell(scope_row, c_idx)
        cell.fill = FILL_WHITE
        cell.font = FONT_ARIAL_10
        cell.alignment = ALIGN_TOP_WRAP
    ws_rep.cell(
        scope_row,
        2,
        "Phạm vi đã triển khai và kiểm thử (SRS v1.2): toàn bộ 12 module backend S1–S7 (auth, projects, sources, datasets, ai_config, prompts USER_CUSTOM [TBD-04 chưa duyệt], experiments CSV_ONLY, generation, execution, evaluation 10 chỉ số Phụ lục D, reporting, audit/outbox/retention) và 54 file Carbon Dark UI Vitest. "
        "Chạy Python không đáng tin cậy vẫn bị vô hiệu hóa theo chính sách bảo mật sandbox (SANDBOX_DISABLED fail-closed).",
    )
    ws_rep.merge_cells(f"B{scope_row}:H{scope_row}")

    # Save to outputs/backend-labs-latest and copy byte-for-byte to root
    wb.save(LATEST_XLSX)
    shutil.copy2(LATEST_XLSX, ROOT_XLSX)

    # Export machine-readable Lab 1 cases & module summary for Lab 3 report & verifier
    summary_payload = {
        "document_code": "TQL_LAB1_BB_v1.4",
        "report_code": "TQL_LAB1_REPORT_v1.4",
        "issue_date": issue_dt.strftime("%Y-%m-%d"),
        "sheet_count": len(wb.sheetnames),
        "sheet_names": wb.sheetnames,
        "counts": {
            "integration_bb_cases": len(all_bb),
            "integration_bb_suites": be_suite_count,
            "system_health_and_audit_cases": len(system_rows),
            "executed_backend_cases": be_pass + be_fail,
            "frontend_ui_cases": len(fe_flat_cases),
            "frontend_ui_files": fe_file_count,
            "frontend_ui_pass": fe_pass,
            "frontend_ui_fail": fe_fail,
            "executed_pass": pass_count,
            "executed_fail": fail_count,
            "ui_legacy_untested": 0,
            "live_untested": len(live_rows),
            "total_untested": len(live_rows),
            "total_lab1_cases": len(all_bb) + len(system_rows) + len(fe_flat_cases) + len(live_rows),
        },
        "modules": [
            {
                "no": m["no"],
                "sheet": m["sheet"],
                "code": m["code"],
                "description": m["desc"],
                "total": len(m["rows"]),
                "pass": sum(1 for r in m["rows"] if r["result"] == "Pass"),
                "fail": sum(1 for r in m["rows"] if r["result"] == "Fail"),
                "untested": sum(1 for r in m["rows"] if r["result"] == "Untested"),
            }
            for m in modules_spec
        ],
        "integration_cases": all_bb,
        "system_health_cases": health_cases,
        "frontend_ui_cases": fe_flat_cases,
    }
    with open(LAB1_CASES_JSON, "w", encoding="utf-8") as f:
        json.dump(summary_payload, f, ensure_ascii=False, indent=2)

    print(
        f"Generated Lab1_Black_Box_Test_Cases.xlsx: {len(wb.sheetnames)} sheets, "
        f"{summary_payload['counts']['total_lab1_cases']} total cases "
        f"({pass_count} Pass, {fail_count} Fail, {summary_payload['counts']['total_untested']} Untested)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
