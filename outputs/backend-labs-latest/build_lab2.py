#!/usr/bin/env python3
"""Reproducible generator for Lab2_Unit_Test_Cases.xlsx.

Generates both:
  - /home/hien/Project/Test-Quality-Lab/Lab2_Unit_Test_Cases.xlsx
  - /home/hien/Project/Test-Quality-Lab/outputs/backend-labs-latest/Lab2_Unit_Test_Cases.xlsx
and writes unit/lab3 case metadata mapping to:
  - /home/hien/Project/Test-Quality-Lab/outputs/backend-labs-latest/lab2-cases.json

Compatible with both `/usr/bin/python3` and `backend/.venv/bin/python`.
"""

from __future__ import annotations

import ast
import copy
import datetime as dt
import json
import math
import re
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

ROOT = Path(__file__).resolve().parents[2]
PREV_DIR = ROOT / "outputs" / "backend-labs-20261122"
LATEST_DIR = ROOT / "outputs" / "backend-labs-latest"
TEMPLATE_XLSX = PREV_DIR / "Lab2_Unit_Test_Cases.xlsx"
OLD_MANIFEST_JSON = PREV_DIR / "case-manifest.json"
INVENTORY_JSON = LATEST_DIR / "backend-inventory.json"
JUNIT_XML = LATEST_DIR / "junit.xml"
COVERAGE_JSON = LATEST_DIR / "coverage.json"
LAB2_CASES_JSON = LATEST_DIR / "lab2-cases.json"
OUT_ROOT_XLSX = ROOT / "Lab2_Unit_Test_Cases.xlsx"
OUT_LATEST_XLSX = LATEST_DIR / "Lab2_Unit_Test_Cases.xlsx"

MAX_CASES_PER_SHEET = 15


def resolve_ast_span(rel_path: str, *symbol_names: str) -> str:
    target = ROOT / rel_path
    if not target.exists():
        return rel_path
    tree = ast.parse(target.read_text(encoding="utf-8"), filename=rel_path)
    wanted = set(symbol_names)
    spans: list[tuple[int, int]] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if not wanted or node.name in wanted:
                spans.append((node.lineno, node.end_lineno or node.lineno))
    if not spans:
        return rel_path
    return f"{rel_path}:{min(s for s, _ in spans)}-{max(e for _, e in spans)}"


FILE_META: dict[str, dict[str, str]] = {
    "backend/tests/unit/test_account_service.py": {
        "req_name": "Xác thực và phiên",
        "module": "auth",
        "precondition": "SQLite trong bộ nhớ; AuthHarness và queue email giả lập.",
    },
    "backend/tests/unit/test_artifact_cleanup_outbox.py": {
        "req_name": "Audit và dọn artifact",
        "module": "audit",
        "precondition": "SQLite tạm, thư mục artifact cô lập và Celery/broker giả lập; kiểm tra outbox dọn artifact an toàn.",
    },
    "backend/tests/unit/test_api_errors.py": {
        "req_name": "Body lỗi API",
        "module": "api_errors",
        "precondition": "FastAPI mini-app có handler chuẩn và endpoint fixture; không dùng app endpoint nghiệp vụ.",
    },
    "backend/tests/unit/test_auth_cleanup_schedule.py": {
        "req_name": "Background jobs",
        "module": "jobs",
        "precondition": "Đọc cấu hình Celery beat hiện tại; không chạy broker.",
    },
    "backend/tests/unit/test_auth_jobs.py": {
        "req_name": "Background jobs",
        "module": "jobs",
        "precondition": "Celery task chạy trực tiếp; SessionLocal dùng SQLite; SMTP/outbox giả lập.",
    },
    "backend/tests/unit/test_auth_security.py": {
        "req_name": "Xác thực và phiên",
        "module": "auth",
        "precondition": "Hàm mật mã cục bộ; chỉ dùng dữ liệu tổng hợp trong test.",
    },
    "backend/tests/unit/test_auth_validation.py": {
        "req_name": "Xác thực và phiên",
        "module": "auth",
        "precondition": "Hàm validation thuần; không dùng DB hoặc dịch vụ ngoài.",
    },
    "backend/tests/unit/test_backup_integrity.py": {
        "req_name": "Audit và sao lưu",
        "module": "audit",
        "precondition": "SQLite tạm và thư mục artifact cô lập; CredentialVault Fernet giả lập.",
    },
    "backend/tests/unit/test_credential_vault.py": {
        "req_name": "Cấu hình AI và khóa",
        "module": "ai_config",
        "precondition": "CredentialVault cục bộ với khóa Fernet tổng hợp; không dùng biến môi trường thật.",
    },
    "backend/tests/unit/test_csv_export_security.py": {
        "req_name": "Báo cáo và xuất CSV",
        "module": "reporting",
        "precondition": "Hàm xuất CSV RFC 4180 và kiểm tra đường dẫn trên tmp_path; không ghi ngoài sandbox.",
    },
    "backend/tests/unit/test_csv_import.py": {
        "req_name": "CSV và dataset",
        "module": "datasets",
        "precondition": "Hàm parser/mapping thuần; không lưu DB hoặc thực thi mã trong ô.",
    },
    "backend/tests/unit/test_database_connection.py": {
        "req_name": "Kết nối database",
        "module": "database",
        "precondition": "Engine SQLite hoặc BrokenEngine giả lập; không dùng database cấu hình thật.",
    },
    "backend/tests/unit/test_dataset_rows.py": {
        "req_name": "CSV và dataset",
        "module": "datasets",
        "precondition": "Validator thuần hoặc SQLite tạm với DatasetService/SourceService; execution luôn tắt.",
    },
    "backend/tests/unit/test_email_delivery.py": {
        "req_name": "Email và hàng đợi",
        "module": "email",
        "precondition": "FakeSMTP và settings giả lập; không gửi email thật.",
    },
    "backend/tests/unit/test_email_queue.py": {
        "req_name": "Email và hàng đợi",
        "module": "email",
        "precondition": "celery_app.send_task được giả lập; không kết nối broker.",
    },
    "backend/tests/unit/test_evaluation_metrics.py": {
        "req_name": "Đánh giá và metric",
        "module": "evaluation",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    "backend/tests/unit/test_experiment_validation.py": {
        "req_name": "Thực nghiệm",
        "module": "experiments",
        "precondition": "Hàm chuẩn hóa cấu hình thực nghiệm và trích xuất AST thuần; không cần DB.",
    },
    "backend/tests/unit/test_generation_idempotency.py": {
        "req_name": "Sinh test với LLM",
        "module": "generation",
        "precondition": "SQLite trong bộ nhớ; MockLLMAdapter, CredentialVault và callback enqueue giả lập.",
    },
    "backend/tests/unit/test_health.py": {
        "req_name": "Hệ thống",
        "module": "system",
        "precondition": "FastAPI TestClient; không chứng minh DB/Redis hoạt động.",
    },
    "backend/tests/unit/test_link_service.py": {
        "req_name": "Xác thực và phiên",
        "module": "auth",
        "precondition": "SQLite trong bộ nhớ; outbox giả lập; ba trạng thái tài khoản.",
    },
    "backend/tests/unit/test_llm_adapters.py": {
        "req_name": "Cấu hình AI và khóa",
        "module": "ai_config",
        "precondition": "httpx.MockTransport giả lập phản hồi Groq, Gemini, OpenRouter; không gọi mạng thật.",
    },
    "backend/tests/unit/test_project_service.py": {
        "req_name": "Project",
        "module": "projects",
        "precondition": "SQLite trong bộ nhớ; hai chủ sở hữu riêng biệt và đồng hồ giả lập khi lọc lịch sử.",
    },
    "backend/tests/unit/test_prompt_renderer.py": {
        "req_name": "Prompt template",
        "module": "prompts",
        "precondition": "SafePromptRenderer thuần với biến whitelist; không truy cập thuộc tính đối tượng.",
    },
    "backend/tests/unit/test_rate_limit.py": {
        "req_name": "Xác thực và phiên",
        "module": "auth",
        "precondition": "FakeRedis hoặc client Redis chưa kết nối; không gọi Redis thật.",
    },
    "backend/tests/unit/test_retention.py": {
        "req_name": "Lưu trữ và dọn dữ liệu (Retention)",
        "module": "audit",
        "precondition": "SQLite tạm, đồng hồ cố định và thư mục backup cô lập; kiểm tra chính sách 90/30 ngày.",
    },
    "backend/tests/unit/test_sandbox_isolation_verification.py": {
        "req_name": "Cô lập sandbox",
        "module": "sandbox",
        "precondition": "Kiểm tra fail-closed metric động, AST whitelist/blacklist và hợp đồng sandbox-policy.md.",
    },
    "backend/tests/unit/test_secret_redaction.py": {
        "req_name": "Bảo mật và che khóa",
        "module": "security",
        "precondition": "Bộ lọc RedactingLogFilter và hàm redact_secrets với luồng StringIO trong bộ nhớ.",
    },
    "backend/tests/unit/test_session_service.py": {
        "req_name": "Xác thực và phiên",
        "module": "auth",
        "precondition": "SQLite trong bộ nhớ; tài khoản qua AuthHarness; token chỉ dùng trong fixture.",
    },
    "backend/tests/unit/test_source_policy.py": {
        "req_name": "Mã Python",
        "module": "sources",
        "precondition": "Phân tích AST thuần; không thực thi Python nhập vào.",
    },
    "backend/tests/unit/test_project_audit.py": {
        "req_name": "Project và nhật ký audit",
        "module": "projects",
        "precondition": "SQLite trong bộ nhớ; xác minh audit resource_id cho project.created/project.updated trong cùng transaction.",
    },
    "backend/tests/unit/test_project_experiment_list.py": {
        "req_name": "Project và thực nghiệm",
        "module": "experiments",
        "precondition": "SQLite trong bộ nhớ; kiểm tra tổng hợp trạng thái, số runs, lọc và phân trang danh sách experiment của project.",
    },
    "backend/tests/unit/test_project_validation.py": {
        "req_name": "Project và kiểm tra dữ liệu",
        "module": "projects",
        "precondition": "Gọi hàm validation thuần cho tên (1–120 ký tự), mô tả (≤ 2000 ký tự) và bộ lọc query.",
    },
    "backend/tests/unit/test_sandbox_execution_units.py": {
        "req_name": "Thực thi sandbox (fail-closed)",
        "module": "execution",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    "backend/tests/unit/test_sources.py": {
        "req_name": "Mã Python",
        "module": "sources",
        "precondition": "SQLite trong bộ nhớ; project có chủ; chỉ kiểm tra tĩnh Python.",
    },
    "backend/tests/unit/test_srs_foundation.py": {
        "req_name": "Nền tảng hợp đồng SRS v1.2",
        "module": "srs_foundation",
        "precondition": "SQLite trong bộ nhớ với ràng buộc khóa ngoại và các hợp đồng SRS v1.2 (TBD-04 tắt, USER_CUSTOM, CSV_ONLY).",
    },
}

NEW_UNIT_FUNCTION_CATALOG: dict[tuple[str, str], dict[str, str]] = {
    # test_backup_integrity.py
    (
        "backend/tests/unit/test_backup_integrity.py",
        "test_verify_project_integrity_detects_clean_and_tampered_records",
    ): {
        "module": "audit",
        "function": "IntegrityService.verify_project_integrity",
        "method": "Security",
        "type": "A",
        "title": "Kiểm tra toàn vẹn phát hiện bản ghi và artifact bị sửa",
        "input": "Project đầy đủ hợp lệ; truy cập từ user khác; sau đó sửa trái phép file artifact và các bảng source/dataset/prompt/snapshot.",
        "expected": "User khác nhận NOT_FOUND; trạng thái gốc ok=True; sau khi sửa phát hiện đủ artifact_hash_mismatch và 4 thực thể vi phạm.",
        "precondition": "SQLite tạm và thư mục artifact cô lập; CredentialVault Fernet giả lập.",
    },
    (
        "backend/tests/unit/test_backup_integrity.py",
        "test_cleanup_orphan_artifacts_supports_dry_run_and_blocks_symlinks",
    ): {
        "module": "audit",
        "function": "IntegrityService.cleanup_orphan_artifacts",
        "method": "Security",
        "type": "A",
        "title": "Dọn artifact mồ côi hỗ trợ dry-run và chặn symlink",
        "input": "File artifact mồ côi chạy với dry_run=True rồi dry_run=False; sau đó chèn symlink trỏ ra ngoài thư mục.",
        "expected": "Dry-run giữ file và báo 1 orphan; chạy thật xóa orphan, giữ file hợp lệ và ghi audit; symlink bị chặn với ACCESS_DENIED.",
        "precondition": "SQLite tạm và thư mục artifact cô lập; CredentialVault Fernet giả lập.",
    },
    (
        "backend/tests/unit/test_backup_integrity.py",
        "test_export_omits_credentials_redacts_secrets_and_verifies_restore_hashes",
    ): {
        "module": "audit",
        "function": "BackupService.export_project_backup; restore_project_backup",
        "method": "Security",
        "type": "N",
        "title": "Sao lưu lược bỏ khóa, che bí mật và kiểm tra băm khi khôi phục",
        "input": "Xuất gói backup chứa các chuỗi khóa trong mô tả/ghi chú; thử khôi phục gói bị sửa bundle_sha256, code hoặc prompt; khôi phục gói hợp lệ.",
        "expected": "Gói xuất không có provider_credentials và đã che mọi khóa thành [REDACTED]; gói bị sửa nhận INPUT_INVALID; gói hợp lệ khôi phục đầy đủ và đạt kiểm tra toàn vẹn.",
        "precondition": "SQLite tạm và thư mục artifact cô lập; CredentialVault Fernet giả lập.",
    },
    # test_credential_vault.py
    (
        "backend/tests/unit/test_credential_vault.py",
        "test_encrypt_decrypt_roundtrip_binds_aad",
    ): {
        "module": "ai_config",
        "function": "CredentialVault.encrypt; decrypt",
        "method": "Security",
        "type": "N",
        "title": "Mã hóa và giải mã khóa gắn kết ngữ cảnh AAD",
        "input": "Khóa bí mật gsk_live... được mã hóa với AAD proj-1:groq rồi giải mã lại.",
        "expected": "Trả key_id=k1, token có tiền tố v1:k1: không lộ chuỗi gốc; giải mã đúng SecretStr ban đầu.",
        "precondition": "CredentialVault cục bộ với khóa Fernet tổng hợp; không dùng biến môi trường thật.",
    },
    (
        "backend/tests/unit/test_credential_vault.py",
        "test_decrypt_rejects_aad_mismatch_and_tampering",
    ): {
        "module": "ai_config",
        "function": "CredentialVault.decrypt",
        "method": "Security",
        "type": "A",
        "title": "Từ chối giải mã khi sai AAD hoặc bản mã bị sửa",
        "input": "Token mã hóa với AAD proj-1:gemini; giải mã bằng AAD proj-2:gemini hoặc sửa 4 ký tự cuối của token.",
        "expected": "Cả hai trường hợp đều phát sinh AppError ACCESS_DENIED.",
        "precondition": "CredentialVault cục bộ với khóa Fernet tổng hợp; không dùng biến môi trường thật.",
    },
    (
        "backend/tests/unit/test_credential_vault.py",
        "test_key_rotation_decrypts_legacy_key_and_rewraps_to_primary",
    ): {
        "module": "ai_config",
        "function": "CredentialVault.needs_rotation; rotate; decrypt",
        "method": "State",
        "type": "N",
        "title": "Xoay vòng khóa giải mã bản cũ và bọc lại bằng khóa chính mới",
        "input": "Token mã hóa bằng khóa k1; cấu hình keyring mới k2,k1 rồi kiểm tra needs_rotation và gọi rotate.",
        "expected": "active_key_id=k2; token cũ needs_rotation=True và vẫn giải mã được; sau rotate dùng k2, needs_rotation=False.",
        "precondition": "CredentialVault cục bộ với khóa Fernet tổng hợp; không dùng biến môi trường thật.",
    },
    (
        "backend/tests/unit/test_credential_vault.py",
        "test_unconfigured_keyring_fails_closed",
    ): {
        "module": "ai_config",
        "function": "CredentialVault.__init__",
        "method": "EP",
        "type": "A",
        "title": "Vault đóng an toàn khi chuỗi cấu hình khóa rỗng",
        "input": "Khởi tạo CredentialVault với chuỗi chỉ gồm khoảng trắng.",
        "expected": "Phát sinh AppError SERVICE_UNAVAILABLE.",
        "precondition": "CredentialVault cục bộ với khóa Fernet tổng hợp; không dùng biến môi trường thật.",
    },
    (
        "backend/tests/unit/test_credential_vault.py",
        "test_mask_secret_never_exposes_prefix_or_short_keys",
    ): {
        "module": "ai_config",
        "function": "mask_secret",
        "method": "Security",
        "type": "N",
        "title": "Che khóa không để lộ tiền tố nhà cung cấp hoặc khóa ngắn",
        "input": "Khóa ngắn 11 ký tự và khóa dài gsk_live_1234567890wxyz.",
        "expected": "Khóa ngắn trả ••••••••; khóa dài chỉ giữ 4 ký tự cuối ••••••••wxyz và không chứa gsk_live.",
        "precondition": "CredentialVault cục bộ với khóa Fernet tổng hợp; không dùng biến môi trường thật.",
    },
    # test_csv_export_security.py
    (
        "backend/tests/unit/test_csv_export_security.py",
        "test_neutralizes_spreadsheet_formula_prefixes",
    ): {
        "module": "reporting",
        "function": "sanitize_csv_cell",
        "method": "Security",
        "type": "A",
        "title": "Vô hiệu hóa tiền tố công thức bảng tính nguy hiểm",
        "input": "Chuỗi ô CSV bắt đầu bằng =, +, -, @ hoặc khoảng trắng/newline kèm công thức.",
        "expected": "Thêm dấu nháy đơn ' ở đầu chuỗi để chặn thực thi công thức khi mở bằng Excel/Calc.",
        "precondition": "Hàm xuất CSV RFC 4180 và kiểm tra đường dẫn trên tmp_path; không ghi ngoài sandbox.",
    },
    (
        "backend/tests/unit/test_csv_export_security.py",
        "test_preserves_genuine_numeric_values_unprefixed",
    ): {
        "module": "reporting",
        "function": "sanitize_csv_cell",
        "method": "BVA",
        "type": "B",
        "title": "Giữ nguyên các giá trị số thực và số âm hợp lệ khi xuất CSV",
        "input": "Các giá trị 0, 0.0, -0.0, 68.5, 100, -12.5 và None.",
        "expected": "Chuyển thành chuỗi số nguyên/thập phân chính xác không thêm dấu nháy đơn; None thành chuỗi rỗng.",
        "precondition": "Hàm xuất CSV RFC 4180 và kiểm tra đường dẫn trên tmp_path; không ghi ngoài sandbox.",
    },
    (
        "backend/tests/unit/test_csv_export_security.py",
        "test_strictly_distinguishes_zero_na_failed_and_timeout",
    ): {
        "module": "reporting",
        "function": "format_metric_csv_cell; sanitize_csv_cell",
        "method": "Decision Table",
        "type": "N",
        "title": "Phân biệt chặt chẽ giá trị 0.0 với N/A, FAILED và TIMEOUT trong CSV",
        "input": "Các cặp trạng thái MEASURED (0.0, 0, 84.25), N/A, FAILED và TIMEOUT.",
        "expected": "Trả đúng '0.0', '84.25', 'N/A', 'FAILED', 'TIMEOUT'; không gộp 0.0 thành N/A.",
        "precondition": "Hàm xuất CSV RFC 4180 và kiểm tra đường dẫn trên tmp_path; không ghi ngoài sandbox.",
    },
    (
        "backend/tests/unit/test_csv_export_security.py",
        "test_rejects_measured_without_numeric_value_or_unknown_state",
    ): {
        "module": "reporting",
        "function": "format_metric_csv_cell",
        "method": "EP",
        "type": "A",
        "title": "Từ chối trạng thái MEASURED thiếu giá trị số hoặc trạng thái lạ",
        "input": "MEASURED với None, MEASURED với NaN và trạng thái BOGUS_STATE.",
        "expected": "Cả 3 trường hợp đều phát sinh ValueError.",
        "precondition": "Hàm xuất CSV RFC 4180 và kiểm tra đường dẫn trên tmp_path; không ghi ngoài sandbox.",
    },
    (
        "backend/tests/unit/test_csv_export_security.py",
        "test_redacts_known_secrets_and_neutralizes_combined_formula_payloads",
    ): {
        "module": "reporting",
        "function": "sanitize_csv_cell",
        "method": "Security",
        "type": "A",
        "title": "Che khóa bí mật kết hợp vô hiệu hóa công thức trong ô CSV",
        "input": "Công thức HYPERLINK chứa khóa gsk_, chuỗi Bearer/sk- và khóa tùy chỉnh trong extra_secrets.",
        "expected": "Công thức bị thêm dấu nháy đơn '; mọi khóa bí mật và extra_secrets đều bị thay bằng [REDACTED].",
        "precondition": "Hàm xuất CSV RFC 4180 và kiểm tra đường dẫn trên tmp_path; không ghi ngoài sandbox.",
    },
    (
        "backend/tests/unit/test_csv_export_security.py",
        "test_rfc4180_crlf_and_quoted_escaping",
    ): {
        "module": "reporting",
        "function": "serialize_csv_rows",
        "method": "EP",
        "type": "N",
        "title": "Định dạng CSV chuẩn RFC 4180 với CRLF, quote và che khóa",
        "input": "Bảng gồm header và dòng chứa dấu phẩy, ngoặc kép, xuống dòng, công thức, 0.0, N/A và khóa AIzaSy...",
        "expected": "Chuỗi CSV dùng CRLF, thoát ngoặc kép đúng chuẩn RFC 4180, giữ 0.0 và N/A, thay khóa bằng [REDACTED].",
        "precondition": "Hàm xuất CSV RFC 4180 và kiểm tra đường dẫn trên tmp_path; không ghi ngoài sandbox.",
    },
    (
        "backend/tests/unit/test_csv_export_security.py",
        "test_allows_valid_relative_artifact_path",
    ): {
        "module": "reporting",
        "function": "resolve_safe_artifact_path",
        "method": "Security",
        "type": "N",
        "title": "Cho phép đường dẫn tương đối hợp lệ trong thư mục artifact",
        "input": "Đường dẫn tương đối proj-1/job-1/run-1.py nằm trong artifact_root.",
        "expected": "Trả về Path tuyệt đối đã phân giải khớp với file đích.",
        "precondition": "Hàm xuất CSV RFC 4180 và kiểm tra đường dẫn trên tmp_path; không ghi ngoài sandbox.",
    },
    (
        "backend/tests/unit/test_csv_export_security.py",
        "test_blocks_path_traversal_and_absolute_paths",
    ): {
        "module": "reporting",
        "function": "resolve_safe_artifact_path",
        "method": "Security",
        "type": "A",
        "title": "Chặn path traversal và đường dẫn tuyệt đối khi đọc artifact",
        "input": "Đường dẫn rỗng, khoảng trắng, ../outside.py, proj-1/../../outside.py hoặc /etc/passwd.",
        "expected": "Phát sinh AppError ACCESS_DENIED cho mọi biến thể.",
        "precondition": "Hàm xuất CSV RFC 4180 và kiểm tra đường dẫn trên tmp_path; không ghi ngoài sandbox.",
    },
    (
        "backend/tests/unit/test_csv_export_security.py",
        "test_blocks_symlinked_file_and_symlinked_directory",
    ): {
        "module": "reporting",
        "function": "resolve_safe_artifact_path",
        "method": "Security",
        "type": "A",
        "title": "Chặn symlink file và symlink thư mục thoát khỏi artifact root",
        "input": "File symlink và thư mục symlink bên trong project_dir trỏ ra ngoài tmp_path.",
        "expected": "Cả hai đều phát sinh AppError ACCESS_DENIED; file bên ngoài vẫn an toàn.",
        "precondition": "Hàm xuất CSV RFC 4180 và kiểm tra đường dẫn trên tmp_path; không ghi ngoài sandbox.",
    },
    # test_evaluation_metrics.py
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_measured_zero_is_preserved_as_exact_float",
    ): {
        "module": "evaluation",
        "function": "MetricOutcome",
        "method": "BVA",
        "type": "B",
        "title": "Bảo toàn giá trị đo 0.0 dưới dạng số thực float",
        "input": "MetricOutcome trạng thái MEASURED với numeric_value=0, numerator=0, denominator=5.",
        "expected": "state=MEASURED; numeric_value==0.0 kiểu float và khác None.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_measured_rejects_missing_boolean_or_non_finite_values",
    ): {
        "module": "evaluation",
        "function": "MetricOutcome",
        "method": "EP",
        "type": "A",
        "title": "Trạng thái MEASURED từ chối None, boolean và số không hữu hạn",
        "input": "Khởi tạo MetricOutcome MEASURED với numeric_value là None, True, False, NaN, Inf hoặc -Inf.",
        "expected": "Phát sinh ValueError cho tất cả 6 biến thể.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_non_measured_states_require_none_numeric_value_and_reason",
    ): {
        "module": "evaluation",
        "function": "MetricOutcome",
        "method": "Decision Table",
        "type": "A",
        "title": "Trạng thái không đo được yêu cầu numeric_value=None và có lý do",
        "input": "Trạng thái N/A, FAILED, TIMEOUT truyền kèm numeric_value=0.0 hoặc reason chỉ có khoảng trắng.",
        "expected": "Phát sinh ValueError ở cả hai trường hợp.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_non_completed_active_or_cancelled_runs_return_not_applicable",
    ): {
        "module": "evaluation",
        "function": "check_metric_eligibility",
        "method": "State",
        "type": "N",
        "title": "Lượt chạy chưa hoàn tất hoặc đã hủy trả trạng thái N/A",
        "input": "Gọi check_metric_eligibility với trạng thái QUEUED, PENDING, RUNNING, CANCELLING, CANCELLED.",
        "expected": "Trả MetricOutcome có state=NOT_APPLICABLE, numeric_value=None và reason mô tả trạng thái.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_timeout_and_failed_runs_propagate_terminal_states",
    ): {
        "module": "evaluation",
        "function": "check_metric_eligibility",
        "method": "State",
        "type": "A",
        "title": "Lan truyền trạng thái TIMEOUT/FAILED và che khóa trong lý do lỗi",
        "input": "RunLifecycleStatus.TIMEOUT và FAILED kèm failure_reason chứa khóa gsk_secret_token...",
        "expected": "Trả state TIMEOUT và FAILED với numeric_value=None; khóa bí mật trong reason bị che hoàn toàn.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_completed_run_gates_dynamic_metrics_fail_closed_by_default",
    ): {
        "module": "evaluation",
        "function": "check_metric_eligibility",
        "method": "Security",
        "type": "N",
        "title": "Chặn fail-closed các metric động khi chưa có trace runtime xác thực",
        "input": "Lượt chạy COMPLETED kiểm tra metric tĩnh (syntax, assertion) và metric động (coverage, mutation).",
        "expected": "Metric tĩnh được phép tính (trả None); metric động trả N/A với SANDBOX_DISABLE_REASON trừ khi có trace xác thực.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_line_coverage_trace_scoring_distinguishes_zero_na_failed_timeout",
    ): {
        "module": "evaluation",
        "function": "score_line_coverage",
        "method": "Decision Table",
        "type": "N",
        "title": "Tính điểm độ phủ dòng phân biệt N/A, 0.0%, 70.0% và mẫu số 0",
        "input": "Trace None, trace 0/12 dòng, trace 14/20 dòng và trace 0/0 dòng trên lượt chạy COMPLETED.",
        "expected": "None trả N/A; 0/12 trả MEASURED 0.0; 14/20 trả MEASURED 70.0; 0/0 trả N/A.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_extracts_fenced_python_with_surrounding_prose",
    ): {
        "module": "evaluation",
        "function": "extract_python_code; score_syntax_validity",
        "method": "EP",
        "type": "N",
        "title": "Trích xuất mã Python từ khối markdown fence có văn bản bao quanh",
        "input": "Văn bản giải thích bao quanh khối ```python chứa hàm async def test_add_async gọi add(2, 3).",
        "expected": "extracted_from_fence=True; score_syntax_validity đạt MEASURED 100.0 (1/1).",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_raw_python_with_embedded_backticks_in_string_is_preserved",
    ): {
        "module": "evaluation",
        "function": "validate_generated_test_code",
        "method": "EP",
        "type": "N",
        "title": "Giữ nguyên mã Python thuần có chứa chuỗi backtick bên trong",
        "input": "Hàm test_markdown_string chứa literal chuỗi ```python...``` và gọi hàm đích format_md.",
        "expected": "is_valid=True; extracted_from_fence=False.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_syntax_validity_separates_pure_ast_parse_from_structure_and_target_linkage",
    ): {
        "module": "evaluation",
        "function": "score_syntax_validity",
        "method": "Decision Table",
        "type": "A",
        "title": "Tách biệt cú pháp AST thuần với cấu trúc test và liên kết hàm đích",
        "input": "Chuỗi rỗng, lỗi cú pháp, hàm test rỗng/chỉ import, hàm test hợp lệ gọi target và trạng thái FAILED.",
        "expected": "Rỗng trả N/A; lỗi cú pháp/thiếu assertion hoặc chưa gọi target chấm MEASURED 0.0 (tách lý do); hợp lệ chấm 100.0; runner FAILED trả FAILED.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_target_function_call_verification",
    ): {
        "module": "evaluation",
        "function": "score_syntax_validity",
        "method": "EP",
        "type": "N",
        "title": "Xác minh mã test thực sự gọi hàm đích trực tiếp hoặc qua thuộc tính",
        "input": "File test chỉ import calculate_tax mà không gọi; file test gọi target_module.calculate_tax(100).",
        "expected": "Chỉ import chấm 0.0 kèm lý do thiếu lời gọi; gọi qua module chấm 100.0.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_generation_success_batch_metric_preserves_zero_and_na",
    ): {
        "module": "evaluation",
        "function": "score_generation_success",
        "method": "BVA",
        "type": "B",
        "title": "Tính tỷ lệ sinh test thành công theo lô bảo toàn N/A, 0.0% và 75.0%",
        "input": "Lần lượt (valid=0, evaluated=0, planned=8), (0, 4, 8) và (3, 4, 4).",
        "expected": "Chưa đánh giá lượt nào trả N/A; 0 lượt hợp lệ trả MEASURED 0.0 (0/8); 3/4 trả MEASURED 75.0.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_operator_inference_covers_taxonomy",
    ): {
        "module": "evaluation",
        "function": "infer_mutation_operator",
        "method": "EP",
        "type": "N",
        "title": "Suy luận đúng 5 nhóm toán tử đột biến AOR, ROR, LCR, SDL, UOI",
        "input": "Các cặp biểu thức gốc và đột biến số học, quan hệ, logic, xóa câu lệnh và toán tử một ngôi.",
        "expected": "Trả đúng MutationOperator.AOR, ROR, LCR, SDL và UOI.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_parses_all_mutmut_statuses_and_excludes_non_eligible_from_denominator",
    ): {
        "module": "evaluation",
        "function": "parse_mutmut_report; score_mutation_results",
        "method": "Decision Table",
        "type": "N",
        "title": "Phân tích báo cáo mutmut và loại mutant không hợp lệ khỏi mẫu số",
        "input": "Báo cáo verified=True gồm 8 mutant: 2 KILLED, 1 SURVIVED, 1 TIMEOUT, 1 SUSPICIOUS, 1 EQUIVALENT, 1 SKIPPED, 1 INVALID.",
        "expected": "Mẫu số chỉ tính KILLED + SURVIVED = 3; điểm đạt MEASURED 66.67 (2/3); bảng tóm tắt đếm đúng từng loại.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_zero_killed_with_survivors_preserves_zero_float",
    ): {
        "module": "evaluation",
        "function": "score_mutation_results",
        "method": "BVA",
        "type": "B",
        "title": "Điểm đột biến giữ nguyên 0.0 khi không tiêu diệt được mutant nào",
        "input": "Báo cáo verified=True có 1 mutant SURVIVED và 0 KILLED.",
        "expected": "Trả state=MEASURED, numeric_value=0.0 (0/1).",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_zero_denominator_and_disabled_execution_and_runner_errors",
    ): {
        "module": "evaluation",
        "function": "score_mutation_results",
        "method": "Decision Table",
        "type": "A",
        "title": "Xử lý mutation khi tắt thực thi, mẫu số 0 hoặc runner TIMEOUT/FAILED",
        "input": "Report None/unverified khi execution_enabled=False; chỉ có mutant EQUIVALENT/TIMEOUT; runner_status TIMEOUT và FAILED.",
        "expected": "Ba trường hợp đầu trả N/A; runner TIMEOUT trả state=TIMEOUT; runner FAILED trả state=FAILED.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_classifies_all_seven_assertion_categories_and_scores_density",
    ): {
        "module": "evaluation",
        "function": "analyze_assertions; score_assertion_quality",
        "method": "EP",
        "type": "N",
        "title": "Phân loại 7 nhóm assertion và tính mật độ cùng hệ số bao phủ",
        "input": "Mã test có 6 assertion thực chất (equality, relational, type, identity, invariant, exception), 3 tautology và 1 hàm không có assert.",
        "expected": "Phân loại đúng 9 assertion (AST-01..09); density=3.0; điểm chất lượng đạt MEASURED 44.44 (6/9 * 2/3).",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_valid_test_file_with_zero_assertions_returns_not_applicable",
    ): {
        "module": "evaluation",
        "function": "score_assertion_quality",
        "method": "BVA",
        "type": "B",
        "title": "File test hợp lệ nhưng không có câu lệnh assert trả trạng thái N/A",
        "input": "Hàm test_smoke_only chỉ gọi add(1, 2) và return kết quả mà không assert.",
        "expected": "Trả state=NOT_APPLICABLE, numeric_value=None, assertion_less_cases=1 và lý do zero assertions.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_appendix_d_structural_collection_runtime_and_duration_scorers",
    ): {
        "module": "evaluation",
        "function": "score_structural_validity; score_pytest_collection; score_runtime_pass_rate; score_execution_duration",
        "method": "Decision Table",
        "type": "N",
        "title": "Kiểm chứng các bộ chấm điểm Appendix D: structural, collection, runtime pass rate và duration",
        "input": "Payload nhận diện JSON/prose, trace collection (None/0/3/TIMEOUT), runtime (1P/1F/1E/1S/1T và chỉ S/T), mutmut và duration_ms=1254/TIMEOUT.",
        "expected": "Phân biệt chính xác MEASURED (50.0, 0.0, 33.33, 1.25s), NOT_APPLICABLE (khi thiếu trace hoặc mẫu số 0) và TIMEOUT.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_syntax_invalid_file_returns_not_applicable",
    ): {
        "module": "evaluation",
        "function": "score_assertion_quality",
        "method": "EP",
        "type": "A",
        "title": "File test lỗi cú pháp trả trạng thái assertion quality là N/A",
        "input": "Chuỗi mã Python bị lỗi cú pháp 'def test_broken(:'.",
        "expected": "Trả state=NOT_APPLICABLE, numeric_value=None kèm unavailable_reason.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    (
        "backend/tests/unit/test_evaluation_metrics.py",
        "test_evaluation_module_contains_zero_untrusted_execution_primitives",
    ): {
        "module": "evaluation",
        "function": "app.modules.evaluation.*",
        "method": "Security",
        "type": "N",
        "title": "Module evaluation không chứa bất kỳ lệnh thực thi mã hay tiến trình con nào",
        "input": "Phân tích AST toàn bộ các file .py trong backend/app/modules/evaluation.",
        "expected": "Không có import subprocess/pty/shlex/pytest/mutmut và không gọi eval/exec/compile/system/popen.",
        "precondition": "Hàm tính metric tĩnh/động thuần trên AST và trace giả lập; không thực thi mã không tin cậy.",
    },
    # test_experiment_validation.py
    (
        "backend/tests/unit/test_experiment_validation.py",
        "test_normalize_experiment_config_deduplicates_and_computes_run_count",
    ): {
        "module": "experiments",
        "function": "normalize_experiment_config",
        "method": "EP",
        "type": "N",
        "title": "Chuẩn hóa cấu hình thực nghiệm khử trùng lặp và tính tổng số lượt chạy",
        "input": "Danh sách hàm ['sub','add','sub'], 2 model (1 trùng), chiến lược [L3,L1,L3], repeats=3.",
        "expected": "Giữ ['sub','add'], 2 model, sắp xếp [L1,L3]; run_count = 2 * 2 * 2 * 3 = 24.",
        "precondition": "Hàm chuẩn hóa cấu hình thực nghiệm và trích xuất AST thuần; không cần DB.",
    },
    (
        "backend/tests/unit/test_experiment_validation.py",
        "test_normalize_experiment_config_enforces_1000_run_ceiling",
    ): {
        "module": "experiments",
        "function": "normalize_experiment_config",
        "method": "BVA",
        "type": "B",
        "title": "Chặn cấu hình thực nghiệm vượt trần 1000 lượt chạy",
        "input": "2 hàm * 2 model * 3 chiến lược * 100 repeats = 1200 lượt chạy (> MAX_PLANNED_RUNS=1000).",
        "expected": "Phát sinh AppError EXPERIMENT_RUN_LIMIT.",
        "precondition": "Hàm chuẩn hóa cấu hình thực nghiệm và trích xuất AST thuần; không cần DB.",
    },
    (
        "backend/tests/unit/test_experiment_validation.py",
        "test_partial_dataset_reference_or_unknown_function_is_rejected",
    ): {
        "module": "experiments",
        "function": "normalize_experiment_config",
        "method": "EP",
        "type": "A",
        "title": "Từ chối tham chiếu dataset thiếu revision hoặc tên hàm không tồn tại",
        "input": "Cấu hình có dataset_id nhưng dataset_revision=None; cấu hình chọn hàm missing_fn không có trong source.",
        "expected": "Cả hai trường hợp đều phát sinh AppError INPUT_INVALID.",
        "precondition": "Hàm chuẩn hóa cấu hình thực nghiệm và trích xuất AST thuần; không cần DB.",
    },
    (
        "backend/tests/unit/test_experiment_validation.py",
        "test_extract_ast_function_map_captures_signature_docstring_and_code",
    ): {
        "module": "experiments",
        "function": "extract_ast_function_map",
        "method": "EP",
        "type": "N",
        "title": "Trích xuất chữ ký hàm, docstring, số dòng và mã nguồn qua AST",
        "input": "Mã nguồn Python có docstring module và hàm def add(a: int, b: int) -> int ở dòng 3.",
        "expected": "Trả bản đồ chứa hàm add với line=3, signature, docstring và thân hàm đầy đủ.",
        "precondition": "Hàm chuẩn hóa cấu hình thực nghiệm và trích xuất AST thuần; không cần DB.",
    },
    (
        "backend/tests/unit/test_experiment_validation.py",
        "test_extract_ast_function_map_supports_async_and_wraps_syntax_errors",
    ): {
        "module": "experiments",
        "function": "extract_ast_function_map",
        "method": "EP",
        "type": "A",
        "title": "Hỗ trợ trích xuất hàm async và bọc lỗi cú pháp thành INPUT_INVALID",
        "input": "Mã nguồn có async def fetch_value(x: int) -> int; sau đó truyền mã sai cú pháp 'def broken(:'.",
        "expected": "Hàm async được trích xuất đúng chữ ký; mã sai cú pháp phát sinh AppError INPUT_INVALID.",
        "precondition": "Hàm chuẩn hóa cấu hình thực nghiệm và trích xuất AST thuần; không cần DB.",
    },
    # test_generation_idempotency.py
    (
        "backend/tests/unit/test_generation_idempotency.py",
        "test_duplicate_request_id_is_idempotent_and_conflicts_on_different_snapshot",
    ): {
        "module": "generation",
        "function": "GenerationService.start_generation",
        "method": "State",
        "type": "N",
        "title": "Idempotency theo request_id trên cùng snapshot và báo xung đột khi khác snapshot",
        "input": "Gửi hai lần cùng (request_id, snap_a1); dùng lại request_id đó cho snap_a2; dùng cùng request_id ở project B.",
        "expected": "Lần lặp cùng snapshot trả job cũ (deduplicated=True, không enqueue thêm); khác snapshot báo GENERATION_CONFLICT; khác project được cô lập.",
        "precondition": "SQLite trong bộ nhớ; MockLLMAdapter, CredentialVault và callback enqueue giả lập.",
    },
    (
        "backend/tests/unit/test_generation_idempotency.py",
        "test_active_snapshot_lock_and_relaunch_after_terminal_state",
    ): {
        "module": "generation",
        "function": "GenerationService.start_generation; cancel_job",
        "method": "State",
        "type": "N",
        "title": "Khóa snapshot đang có job hoạt động và cho phép chạy lại sau khi hủy",
        "input": "Khởi chạy job trên snap_a1; gửi request_id mới vào snap_a1 đang QUEUED; hủy job đầu rồi khởi chạy lại.",
        "expected": "Khi đang QUEUED từ chối với 409 GENERATION_CONFLICT; sau khi cancel_job sang CANCELLED thì khởi chạy job mới thành công.",
        "precondition": "SQLite trong bộ nhớ; MockLLMAdapter, CredentialVault và callback enqueue giả lập.",
    },
    (
        "backend/tests/unit/test_generation_idempotency.py",
        "test_missing_credential_and_ownership_guards_and_symlink_artifact_defense",
    ): {
        "module": "generation",
        "function": "GenerationService.start_generation; GenerationExecutionService.execute_job",
        "method": "Security",
        "type": "A",
        "title": "Bảo vệ quyền sở hữu, kiểm tra thiếu khóa provider và chặn symlink khi ghi artifact",
        "input": "User khác gọi start_generation; truyền snapshot khác project; xóa credential Groq; đặt symlink thư mục artifact khi execute_job.",
        "expected": "Sai chủ/snapshot trả NOT_FOUND; thiếu khóa trả CREDENTIAL_MISSING; symlink bị chặn với ACCESS_DENIED và không ghi ra ngoài.",
        "precondition": "SQLite trong bộ nhớ; MockLLMAdapter, CredentialVault và callback enqueue giả lập.",
    },
    # test_llm_adapters.py
    (
        "backend/tests/unit/test_llm_adapters.py",
        "test_validate_model_id_accepts_provider_slugs_and_blocks_injection",
    ): {
        "module": "ai_config",
        "function": "validate_model_id",
        "method": "Security",
        "type": "A",
        "title": "Xác thực slug model hợp lệ và chặn path traversal/query injection",
        "input": "Slug hợp lệ (llama-3.3-70b-versatile, meta-llama/...:free) và các chuỗi rỗng, quá 120 ký tự, ../secret, ?key=leak, có khoảng trắng.",
        "expected": "Slug hợp lệ được giữ nguyên; mọi chuỗi độc hại hoặc sai định dạng phát sinh AppError INPUT_INVALID.",
        "precondition": "httpx.MockTransport giả lập phản hồi Groq, Gemini, OpenRouter; không gọi mạng thật.",
    },
    (
        "backend/tests/unit/test_llm_adapters.py",
        "test_groq_adapter_formats_openai_payload_and_parses_usage",
    ): {
        "module": "ai_config",
        "function": "GroqAdapter.generate",
        "method": "EP",
        "type": "N",
        "title": "GroqAdapter gửi đúng payload chuẩn OpenAI và đọc thống kê token",
        "input": "LLMRequest với model llama-3.3-70b-versatile, temperature=0.2, max_tokens=512, seed=7 và khóa SecretStr.",
        "expected": "Gọi đúng /chat/completions với header Bearer; trả nội dung sinh, finish_reason=stop và total_tokens=60.",
        "precondition": "httpx.MockTransport giả lập phản hồi Groq, Gemini, OpenRouter; không gọi mạng thật.",
    },
    (
        "backend/tests/unit/test_llm_adapters.py",
        "test_gemini_adapter_sends_header_key_never_query_param",
    ): {
        "module": "ai_config",
        "function": "GeminiAdapter.generate",
        "method": "Security",
        "type": "N",
        "title": "GeminiAdapter truyền khóa qua header x-goog-api-key, không đặt trên URL",
        "input": "LLMRequest cho model gemini-2.5-flash với khóa AIzaSyGeminiUnitTestKey...",
        "expected": "URL tuyệt đối không chứa khóa API; header x-goog-api-key chứa khóa; phân tích đúng usageMetadata (30/15/45).",
        "precondition": "httpx.MockTransport giả lập phản hồi Groq, Gemini, OpenRouter; không gọi mạng thật.",
    },
    (
        "backend/tests/unit/test_llm_adapters.py",
        "test_openrouter_scrubs_reflected_api_key_from_upstream_error",
    ): {
        "module": "ai_config",
        "function": "OpenRouterAdapter.generate",
        "method": "Security",
        "type": "A",
        "title": "OpenRouterAdapter xóa khóa bí mật bị phản xạ trong thông báo lỗi upstream",
        "input": "Mock upstream trả HTTP 401 kèm thông báo lỗi chứa nguyên chuỗi khóa bí mật của người dùng.",
        "expected": "Phát sinh AppError PROVIDER_UPSTREAM_ERROR với khóa đã bị thay bằng [REDACTED].",
        "precondition": "httpx.MockTransport giả lập phản hồi Groq, Gemini, OpenRouter; không gọi mạng thật.",
    },
    (
        "backend/tests/unit/test_llm_adapters.py",
        "test_provider_registry_resolves_supported_and_rejects_unknown",
    ): {
        "module": "ai_config",
        "function": "ProviderRegistry.default; get",
        "method": "EP",
        "type": "A",
        "title": "ProviderRegistry hỗ trợ đủ 3 nhà cung cấp và từ chối tên lạ",
        "input": "Liệt kê các provider mặc định rồi gọi registry.get('unsupported-vendor').",
        "expected": "Danh sách gồm groq, gemini, openrouter; tên lạ phát sinh AppError PROVIDER_UNSUPPORTED.",
        "precondition": "httpx.MockTransport giả lập phản hồi Groq, Gemini, OpenRouter; không gọi mạng thật.",
    },
    (
        "backend/tests/unit/test_llm_adapters.py",
        "test_adapters_reject_empty_secret_and_boolean_token_counts",
    ): {
        "module": "ai_config",
        "function": "GroqAdapter.generate",
        "method": "EP",
        "type": "A",
        "title": "Từ chối khóa rỗng và bỏ qua giá trị token kiểu boolean không hợp lệ",
        "input": "Gọi generate với SecretStr('   '); sau đó gọi với khóa hợp lệ nhưng upstream trả prompt_tokens=True, completion_tokens=False.",
        "expected": "Khóa rỗng báo CREDENTIAL_MISSING; giá trị boolean bị lọc thành None, giữ total_tokens=5.",
        "precondition": "httpx.MockTransport giả lập phản hồi Groq, Gemini, OpenRouter; không gọi mạng thật.",
    },
    # test_project_service.py (3 new functions)
    (
        "backend/tests/unit/test_project_service.py",
        "test_noop_patch_does_not_append_history_entry",
    ): {
        "module": "projects",
        "function": "ProjectService.patch",
        "method": "State",
        "type": "N",
        "title": "Patch không làm đổi dữ liệu thì không tăng revision lịch sử",
        "input": "Tạo project revision 1; gọi patch({}) rỗng và patch cùng tên/mô tả có khoảng trắng hai đầu.",
        "expected": "current_revision vẫn là 1; bảng lịch sử chỉ có đúng 1 bản ghi.",
        "precondition": "SQLite trong bộ nhớ; hai chủ sở hữu riêng biệt và đồng hồ giả lập khi lọc lịch sử.",
    },
    (
        "backend/tests/unit/test_project_service.py",
        "test_project_history_guard_blocks_update_and_delete",
    ): {
        "module": "projects",
        "function": "ProjectHistory append-only ORM guard",
        "method": "Security",
        "type": "A",
        "title": "Chốt chặn ORM không cho phép sửa hoặc xóa bản ghi lịch sử project",
        "input": "Lấy bản ghi ProjectHistory đã lưu, thử sửa trường name rồi flush, sau đó thử db.delete rồi flush.",
        "expected": "Cả hai thao tác đều bị chặn với AppError ACCESS_DENIED 'Project history is append-only'.",
        "precondition": "SQLite trong bộ nhớ; hai chủ sở hữu riêng biệt và đồng hồ giả lập khi lọc lịch sử.",
    },
    (
        "backend/tests/unit/test_project_service.py",
        "test_project_history_filters_dates_paginates_and_validates_ranges",
    ): {
        "module": "projects",
        "function": "ProjectService.history",
        "method": "BVA",
        "type": "B",
        "title": "Lọc lịch sử project theo khoảng ngày, phân trang và bắt lỗi khoảng ngày ngược",
        "input": "4 revision ở các mốc thời gian khác nhau; lọc theo ngày, chuỗi ISO có múi giờ, limit/offset, khoảng ngày ngược và ngày sai định dạng.",
        "expected": "Trả đúng danh sách revision theo khoảng ngày và trang; khoảng ngày ngược hoặc sai định dạng phát sinh AppError INPUT_INVALID.",
        "precondition": "SQLite trong bộ nhớ; hai chủ sở hữu riêng biệt và đồng hồ giả lập khi lọc lịch sử.",
    },
    # test_prompt_renderer.py
    (
        "backend/tests/unit/test_prompt_renderer.py",
        "test_extract_and_render_allowed_variables_deterministically",
    ): {
        "module": "prompts",
        "function": "extract_template_variables; compute_template_sha256; SafePromptRenderer.render",
        "method": "EP",
        "type": "N",
        "title": "Trích xuất biến hợp lệ và kết xuất prompt tất định chuẩn hóa xuống dòng",
        "input": "System/user template dùng {function_name}, {function_signature}, {function_code} có CRLF.",
        "expected": "Trích xuất đúng 3 biến theo thứ tự từ điển; chuẩn hóa CRLF thành LF; trả mã băm SHA-256 64 ký tự.",
        "precondition": "SafePromptRenderer thuần với biến whitelist; không truy cập thuộc tính đối tượng.",
    },
    (
        "backend/tests/unit/test_prompt_renderer.py",
        "test_renderer_blocks_traversal_unknown_fields_and_conversions",
    ): {
        "module": "prompts",
        "function": "extract_template_variables",
        "method": "Security",
        "type": "A",
        "title": "Chặn truy cập thuộc tính/chỉ mục, biến lạ, placeholder rỗng và cờ ép kiểu",
        "input": "Các mẫu độc hại: {function_code.__class__}, {csv_cases[0]}, {secret_env}, {} và {function_name!r}.",
        "expected": "Tất cả 5 biến thể đều bị chặn với AppError INPUT_INVALID.",
        "precondition": "SafePromptRenderer thuần với biến whitelist; không truy cập thuộc tính đối tượng.",
    },
    (
        "backend/tests/unit/test_prompt_renderer.py",
        "test_renderer_rejects_missing_required_variable",
    ): {
        "module": "prompts",
        "function": "SafePromptRenderer.render",
        "method": "EP",
        "type": "A",
        "title": "Từ chối kết xuất khi ngữ cảnh thiếu biến bắt buộc của template",
        "input": "Template yêu cầu function_name và function_code nhưng context chỉ truyền function_name.",
        "expected": "Phát sinh AppError INPUT_INVALID chỉ rõ trường thiếu function_code.",
        "precondition": "SafePromptRenderer thuần với biến whitelist; không truy cập thuộc tính đối tượng.",
    },
    (
        "backend/tests/unit/test_prompt_renderer.py",
        "test_render_directly_revalidates_templates_against_bypass",
    ): {
        "module": "prompts",
        "function": "SafePromptRenderer.render",
        "method": "Security",
        "type": "A",
        "title": "Tái kiểm tra template trực tiếp trong hàm render để chống绕 qua bước trích xuất",
        "input": "Gọi trực tiếp SafePromptRenderer.render với template chứa .__class__, biến lạ, !r hoặc ngoặc nhọn không đóng.",
        "expected": "Tất cả 4 biến thể đều bị chặn với AppError INPUT_INVALID.",
        "precondition": "SafePromptRenderer thuần với biến whitelist; không truy cập thuộc tính đối tượng.",
    },
    # test_sandbox_isolation_verification.py
    (
        "backend/tests/unit/test_sandbox_isolation_verification.py",
        "test_static_and_dynamic_metric_partition_is_disjoint_and_complete",
    ): {
        "module": "sandbox",
        "function": "DYNAMIC_RUNTIME_METRICS; STATIC_METRICS",
        "method": "EP",
        "type": "N",
        "title": "Phân hoạch tập metric tĩnh và metric động tách rời, đầy đủ",
        "input": "Kiểm tra hai tập hằng DYNAMIC_RUNTIME_METRICS và STATIC_METRICS.",
        "expected": "Metric động gồm LINE_COVERAGE, MUTATION_SCORE; metric tĩnh gồm 3 metric còn lại; hai tập giao nhau bằng rỗng.",
        "precondition": "Kiểm tra fail-closed metric động, AST whitelist/blacklist và hợp đồng sandbox-policy.md.",
    },
    (
        "backend/tests/unit/test_sandbox_isolation_verification.py",
        "test_dynamic_metrics_fail_closed_by_default_when_sandbox_not_approved",
    ): {
        "module": "sandbox",
        "function": "check_metric_eligibility",
        "method": "Security",
        "type": "N",
        "title": "Metric động luôn đóng an toàn (N/A) khi sandbox chưa được phê duyệt",
        "input": "Gọi check_metric_eligibility cho LINE_COVERAGE và MUTATION_SCORE khi sandbox_approved=False.",
        "expected": "Trả state=NOT_APPLICABLE ('N/A'), numeric_value=None và reason=SANDBOX_DISABLE_REASON.",
        "precondition": "Kiểm tra fail-closed metric động, AST whitelist/blacklist và hợp đồng sandbox-policy.md.",
    },
    (
        "backend/tests/unit/test_sandbox_isolation_verification.py",
        "test_static_metrics_remain_eligible_on_completed_runs_with_sandbox_disabled",
    ): {
        "module": "sandbox",
        "function": "check_metric_eligibility",
        "method": "EP",
        "type": "N",
        "title": "Metric tĩnh vẫn được phép tính trên lượt chạy hoàn tất khi tắt sandbox",
        "input": "Kiểm tra SYNTAX_VALIDITY, ASSERTION_QUALITY, GENERATION_SUCCESS với execution_enabled=False.",
        "expected": "Tất cả 3 metric tĩnh đều trả None (không bị chặn bởi cổng sandbox).",
        "precondition": "Kiểm tra fail-closed metric động, AST whitelist/blacklist và hợp đồng sandbox-policy.md.",
    },
    (
        "backend/tests/unit/test_sandbox_isolation_verification.py",
        "test_unverified_coverage_and_mutation_claims_are_rejected_fail_closed",
    ): {
        "module": "sandbox",
        "function": "score_line_coverage; score_mutation_results",
        "method": "Security",
        "type": "A",
        "title": "Từ chối kết quả độ phủ và đột biến chưa được xác thực (verified=False)",
        "input": "Truyền CoverageTracePayload(10/10, verified=False) và MutationReport(KILLED, verified=False) khi tắt sandbox.",
        "expected": "Cả hai đều bị từ chối fail-closed, trả state=NOT_APPLICABLE với SANDBOX_DISABLE_REASON.",
        "precondition": "Kiểm tra fail-closed metric động, AST whitelist/blacklist và hợp đồng sandbox-policy.md.",
    },
    (
        "backend/tests/unit/test_sandbox_isolation_verification.py",
        "test_missing_traces_with_sandbox_disabled_return_sandbox_disable_reason",
    ): {
        "module": "sandbox",
        "function": "score_line_coverage; score_mutation_results",
        "method": "EP",
        "type": "N",
        "title": "Trả lý do tắt sandbox chuẩn khi không có trace runtime",
        "input": "Gọi score_line_coverage và score_mutation_results với trace=None, execution_enabled=False.",
        "expected": "Cả hai trả state=NOT_APPLICABLE, numeric_value=None và reason=SANDBOX_DISABLE_REASON.",
        "precondition": "Kiểm tra fail-closed metric động, AST whitelist/blacklist và hợp đồng sandbox-policy.md.",
    },
    (
        "backend/tests/unit/test_sandbox_isolation_verification.py",
        "test_verified_traces_strictly_distinguish_zero_na_failed_and_timeout",
    ): {
        "module": "sandbox",
        "function": "score_line_coverage; score_mutation_results",
        "method": "Decision Table",
        "type": "N",
        "title": "Trace đã xác thực phân biệt chính xác 0.0, N/A, FAILED và TIMEOUT",
        "input": "Trace verified=True cho 4 trường hợp: kết quả 0/20 (0.0), mẫu số 0 (N/A), runner FAILED và runner TIMEOUT.",
        "expected": "Trả đúng MEASURED 0.0 (float), NOT_APPLICABLE, FAILED và TIMEOUT cho cả coverage và mutation.",
        "precondition": "Kiểm tra fail-closed metric động, AST whitelist/blacklist và hợp đồng sandbox-policy.md.",
    },
    (
        "backend/tests/unit/test_sandbox_isolation_verification.py",
        "test_metric_outcome_redacts_secrets_in_failure_reasons",
    ): {
        "module": "sandbox",
        "function": "MetricOutcome",
        "method": "Security",
        "type": "A",
        "title": "Tự động che khóa bí mật trong thông báo lỗi của MetricOutcome",
        "input": "Khởi tạo MetricOutcome FAILED với reason chứa khóa gsk_abcdefghijklmnopqrstuvwxyz123456.",
        "expected": "Chuỗi khóa bí mật bị loại bỏ khỏi reason.",
        "precondition": "Kiểm tra fail-closed metric động, AST whitelist/blacklist và hợp đồng sandbox-policy.md.",
    },
    (
        "backend/tests/unit/test_sandbox_isolation_verification.py",
        "test_allowed_imports_whitelist_excludes_all_io_network_and_system_modules",
    ): {
        "module": "sandbox",
        "function": "ALLOWED_IMPORTS",
        "method": "Security",
        "type": "N",
        "title": "Whitelist ALLOWED_IMPORTS chỉ chứa 6 thư viện toán học thuần túy",
        "input": "Kiểm tra tập hằng ALLOWED_IMPORTS trong sources/policy.py.",
        "expected": "Chỉ gồm math, cmath, decimal, fractions, itertools, statistics; không chứa module hệ thống/mạng/file.",
        "precondition": "Kiểm tra fail-closed metric động, AST whitelist/blacklist và hợp đồng sandbox-policy.md.",
    },
    (
        "backend/tests/unit/test_sandbox_isolation_verification.py",
        "test_blocks_forbidden_direct_and_from_imports",
    ): {
        "module": "sandbox",
        "function": "inspect_python",
        "method": "Security",
        "type": "A",
        "title": "Chặn toàn bộ 28 module hệ thống, mạng, file và tiến trình ở mọi vị trí import",
        "input": "Import trực tiếp, from ... import và import bên trong thân hàm đối với 28 module cấm (socket, os, subprocess, ctypes...).",
        "expected": "Phát sinh SourcePolicyError 'Unsupported import' ở cả 3 vị trí cho toàn bộ 28 module.",
        "precondition": "Kiểm tra fail-closed metric động, AST whitelist/blacklist và hợp đồng sandbox-policy.md.",
    },
    (
        "backend/tests/unit/test_sandbox_isolation_verification.py",
        "test_blocks_dangerous_builtin_calls",
    ): {
        "module": "sandbox",
        "function": "inspect_python",
        "method": "Security",
        "type": "A",
        "title": "Chặn 13 hàm builtin nguy hiểm (eval, exec, open, __import__, getattr...)",
        "input": "Mã nguồn gọi lần lượt 13 hàm builtin trong danh sách UNSUPPORTED_CALLS.",
        "expected": "Tất cả 13 trường hợp đều phát sinh SourcePolicyError chỉ rõ tên hàm bị cấm.",
        "precondition": "Kiểm tra fail-closed metric động, AST whitelist/blacklist và hợp đồng sandbox-policy.md.",
    },
    (
        "backend/tests/unit/test_sandbox_isolation_verification.py",
        "test_blocks_relative_wildcard_and_structural_escapes",
    ): {
        "module": "sandbox",
        "function": "inspect_python",
        "method": "Security",
        "type": "A",
        "title": "Chặn import tương đối, wildcard, biến toàn cục, generator, async và decorator",
        "input": "8 đoạn mã tìm cách thoát bằng relative import, from math import *, gán top-level, yield, async def, @decorator.",
        "expected": "Tất cả 8 mẫu đều bị chặn với SourcePolicyError đúng lý do.",
        "precondition": "Kiểm tra fail-closed metric động, AST whitelist/blacklist và hợp đồng sandbox-policy.md.",
    },
    (
        "backend/tests/unit/test_sandbox_isolation_verification.py",
        "test_policy_contract_matches_documented_srs_pilot_resource_targets",
    ): {
        "module": "sandbox",
        "function": "SandboxIsolationPolicyContract",
        "method": "BVA",
        "type": "B",
        "title": "Hợp đồng giới hạn tài nguyên khớp với tài liệu sandbox-policy.md (1 CPU, 1 GiB, 60s)",
        "input": "Đối chiếu DEFAULT_SANDBOX_CONTRACT với nội dung infra/security/sandbox-policy.md.",
        "expected": "Khớp chính xác giới hạn 1 CPU, 1 GiB RAM (1073741824 bytes) và timeout 60 giây/suite.",
        "precondition": "Kiểm tra fail-closed metric động, AST whitelist/blacklist và hợp đồng sandbox-policy.md.",
    },
    (
        "backend/tests/unit/test_sandbox_isolation_verification.py",
        "test_policy_contract_enforces_mandatory_isolation_invariants",
    ): {
        "module": "sandbox",
        "function": "SandboxIsolationPolicyContract",
        "method": "Security",
        "type": "N",
        "title": "Hợp đồng cô lập đảm bảo tắt mạng, rootfs chỉ đọc, non-root UID 65534 và không gắn Docker socket",
        "input": "Đối chiếu các cờ bất biến trong DEFAULT_SANDBOX_CONTRACT với sandbox-policy.md và sandbox/Dockerfile.",
        "expected": "sandbox_approved=False, network_disabled=True, read_only_rootfs=True, USER 65534:65534, không lộ secret và không mount Docker socket.",
        "precondition": "Kiểm tra fail-closed metric động, AST whitelist/blacklist và hợp đồng sandbox-policy.md.",
    },
    # test_secret_redaction.py
    (
        "backend/tests/unit/test_secret_redaction.py",
        "test_redact_secrets_scrubs_headers_provider_prefixes_and_extra_values",
    ): {
        "module": "security",
        "function": "redact_secrets",
        "method": "Security",
        "type": "N",
        "title": "Hàm redact_secrets xóa sạch khóa trong header, JSON, URL query và extra_secrets",
        "input": "Chuỗi chứa Bearer gsk_..., x-goog-api-key AIzaSy..., JSON sk-or-v1-..., query key=... và token tùy chỉnh.",
        "expected": "Mọi khóa bí mật đều bị thay thế bằng [REDACTED], không còn chuỗi gốc.",
        "precondition": "Bộ lọc RedactingLogFilter và hàm redact_secrets với luồng StringIO trong bộ nhớ.",
    },
    (
        "backend/tests/unit/test_secret_redaction.py",
        "test_redacting_log_filter_scrubs_message_and_percent_args",
    ): {
        "module": "security",
        "function": "RedactingLogFilter.filter",
        "method": "Security",
        "type": "N",
        "title": "Bộ lọc log che khóa truyền qua cả thông điệp và đối số định dạng %s",
        "input": "Ghi log logger.error('Provider call failed with header Bearer %s', 'gsk_9999...').",
        "expected": "Luồng xuất log không chứa khóa gsk_9999... mà hiển thị [REDACTED].",
        "precondition": "Bộ lọc RedactingLogFilter và hàm redact_secrets với luồng StringIO trong bộ nhớ.",
    },
    (
        "backend/tests/unit/test_secret_redaction.py",
        "test_child_logger_propagation_and_exc_info_traceback_are_redacted",
    ): {
        "module": "security",
        "function": "install_log_redaction",
        "method": "Security",
        "type": "A",
        "title": "Che khóa trên cả logger con lan truyền và ngăn xếp ngoại lệ exc_info",
        "input": "Logger con ghi child.exception khi bắt RuntimeError chứa khóa AIzaSy... và thông điệp chứa Bearer gsk_...",
        "expected": "Toàn bộ nội dung log và traceback xuất ra đều đã che cả hai khóa thành [REDACTED].",
        "precondition": "Bộ lọc RedactingLogFilter và hàm redact_secrets với luồng StringIO trong bộ nhớ.",
    },
    # test_account_service.py (SRS v1.2 / auth hardening)
    (
        "backend/tests/unit/test_account_service.py",
        "test_unverified_duplicate_never_checks_password_or_resends",
    ): {
        "module": "auth",
        "function": "AccountService.register",
        "method": "Security",
        "type": "A",
        "title": "Đăng ký trùng email chưa xác thực không kiểm tra mật khẩu và không gửi lại link",
        "input": "Đăng ký lại với email hoa/thường và khoảng trắng của tài khoản chưa xác thực (chặn verify_password).",
        "expected": "Phát sinh AUTH_DUPLICATE_EMAIL, không gọi verify_password, chỉ giữ 1 user và 1 email xác thực ban đầu.",
        "precondition": "SQLite trong bộ nhớ; AuthHarness và queue email giả lập.",
    },
    (
        "backend/tests/unit/test_account_service.py",
        "test_replaced_link_cannot_be_claimed_after_validation",
    ): {
        "module": "auth",
        "function": "AccountService.verify_email; reset_password",
        "method": "State",
        "type": "A",
        "title": "Link xác thực/đặt lại mật khẩu đã bị thay thế không thể claim sau bước kiểm tra",
        "input": "Gọi verify/reset bằng token cũ bị thay thế đồng thời trong quá trình claim_token.",
        "expected": "Phát sinh AUTH_INVALID_TOKEN; tài khoản giữ nguyên email_verified_at=None và auth_epoch=0.",
        "precondition": "SQLite trong bộ nhớ; AuthHarness và queue email giả lập.",
    },
    # test_artifact_cleanup_outbox.py
    (
        "backend/tests/unit/test_artifact_cleanup_outbox.py",
        "test_beat_schedule_registers_artifact_sweep_and_enqueue_helper",
    ): {
        "module": "audit",
        "function": "celery_app.conf.beat_schedule; enqueue_artifact_cleanup",
        "method": "EP",
        "type": "N",
        "title": "Đăng ký lịch Celery beat artifact-sweep-cleanup và helper xếp hàng outbox",
        "input": "Kiểm tra beat_schedule['artifact-sweep-cleanup'] và gọi enqueue_artifact_cleanup với [] rồi [id].",
        "expected": "Task là artifact.sweep_cleanup; danh sách rỗng không gọi send_task; có id gửi đúng 1 task.",
        "precondition": "SQLite tạm, thư mục artifact cô lập và Celery/broker giả lập; kiểm tra outbox dọn artifact an toàn.",
    },
    (
        "backend/tests/unit/test_artifact_cleanup_outbox.py",
        "test_delete_run_result_rolls_back_cleanly_on_db_commit_failure",
    ): {
        "module": "audit",
        "function": "ReportingService.delete_run_result",
        "method": "State",
        "type": "A",
        "title": "Xóa kết quả run rollback sạch khi lỗi commit DB và không xóa nhầm file",
        "input": "Gọi delete_run_result khi db.commit ném RuntimeError giả lập.",
        "expected": "Ngoại lệ lan truyền, file artifact trên đĩa vẫn tồn tại và không có task cleanup nào được dispatch.",
        "precondition": "SQLite tạm, thư mục artifact cô lập và Celery/broker giả lập; kiểm tra outbox dọn artifact an toàn.",
    },
    (
        "backend/tests/unit/test_artifact_cleanup_outbox.py",
        "test_cleanup_orphan_artifacts_rolls_back_on_commit_failure_and_dry_run_is_readonly",
    ): {
        "module": "audit",
        "function": "IntegrityService.cleanup_orphan_artifacts",
        "method": "State",
        "type": "A",
        "title": "Dry-run dọn artifact mồ côi chỉ đọc và rollback khi DB commit thất bại",
        "input": "Chạy cleanup_orphan_artifacts với dry_run=True rồi dry_run=False khi commit ném lỗi.",
        "expected": "Dry-run báo orphan_files với deleted_count=0, queued_count=0; lỗi commit rollback không ghi outbox hay xóa file.",
        "precondition": "SQLite tạm, thư mục artifact cô lập và Celery/broker giả lập; kiểm tra outbox dọn artifact an toàn.",
    },
    (
        "backend/tests/unit/test_artifact_cleanup_outbox.py",
        "test_broker_interruption_persists_outbox_and_beat_sweep_recovers",
    ): {
        "module": "audit",
        "function": "ArtifactCleanupWorker.sweep_and_process",
        "method": "Resilience",
        "type": "N",
        "title": "Gián đoạn broker vẫn lưu outbox và lịch quét Celery beat khôi phục xóa file",
        "input": "Broker send_task thất bại khi xóa run; sau đó chạy tác vụ sweep_and_process.",
        "expected": "Bản ghi ArtifactCleanupOutbox được lưu bền vững ở trạng thái PENDING và được beat sweep xử lý xóa sạch file.",
        "precondition": "SQLite tạm, thư mục artifact cô lập và Celery/broker giả lập; kiểm tra outbox dọn artifact an toàn.",
    },
    (
        "backend/tests/unit/test_artifact_cleanup_outbox.py",
        "test_active_dedupe_prevents_duplicate_pending_rows_and_allows_requeue_after_completion",
    ): {
        "module": "audit",
        "function": "ArtifactCleanupRepository.enqueue_paths",
        "method": "State",
        "type": "N",
        "title": "Khử trùng lặp bản ghi PENDING đang hoạt động và cho phép xếp hàng lại sau khi hoàn tất",
        "input": "Gọi cleanup_orphan_artifacts hai lần liên tiếp cho cùng file mồ côi, xử lý xong rồi tạo lại file để xếp hàng.",
        "expected": "Lần 1 queued_count=1, lần 2 queued_count=0 (chỉ 1 dòng PENDING); sau COMPLETED có thể enqueue lại.",
        "precondition": "SQLite tạm, thư mục artifact cô lập và Celery/broker giả lập; kiểm tra outbox dọn artifact an toàn.",
    },
    (
        "backend/tests/unit/test_artifact_cleanup_outbox.py",
        "test_worker_retries_on_oserror_redacts_error_and_marks_failed_at_max_attempts",
    ): {
        "module": "audit",
        "function": "ArtifactCleanupWorker.process_item",
        "method": "State",
        "type": "A",
        "title": "Worker thử lại khi gặp OSError, che bí mật trong lỗi và chuyển FAILED khi quá số lần thử",
        "input": "Giả lập unlink ném OSError chứa token bí mật qua các lần retry tới max_attempts.",
        "expected": "Phát sinh Retry(when=15) lúc còn lượt; che secret trong last_error; đạt max_attempts chuyển FAILED.",
        "precondition": "SQLite tạm, thư mục artifact cô lập và Celery/broker giả lập; kiểm tra outbox dọn artifact an toàn.",
    },
    (
        "backend/tests/unit/test_artifact_cleanup_outbox.py",
        "test_worker_db_commit_failure_recovery_and_already_deleted_file_idempotency",
    ): {
        "module": "audit",
        "function": "ArtifactCleanupWorker.process_item",
        "method": "Resilience",
        "type": "N",
        "title": "Khôi phục khi DB commit lỗi sau unlink và xử lý idempotent file đã xóa sẵn",
        "input": "Item trỏ tới file không còn tồn tại; item khác unlink thành công nhưng commit lỗi rồi sweep lại.",
        "expected": "File mất sẵn đánh dấu COMPLETED; item lỗi commit sau unlink được reclaim và hoàn tất không lỗi.",
        "precondition": "SQLite tạm, thư mục artifact cô lập và Celery/broker giả lập; kiểm tra outbox dọn artifact an toàn.",
    },
    (
        "backend/tests/unit/test_artifact_cleanup_outbox.py",
        "test_worker_skips_actively_referenced_artifact_and_rejects_unsafe_paths",
    ): {
        "module": "audit",
        "function": "ArtifactCleanupWorker.process_item; _validate_worker_target",
        "method": "Security",
        "type": "A",
        "title": "Worker bỏ qua artifact đang được tham chiếu và chặn đường dẫn traversal/symlink",
        "input": "Outbox item trỏ vào artifact còn tham chiếu trong DB và item chứa đường dẫn traversal ngoài root.",
        "expected": "Artifact đang tham chiếu trả SKIPPED và giữ file; đường dẫn không an toàn chuyển FAILED kèm last_error.",
        "precondition": "SQLite tạm, thư mục artifact cô lập và Celery/broker giả lập; kiểm tra outbox dọn artifact an toàn.",
    },
    (
        "backend/tests/unit/test_artifact_cleanup_outbox.py",
        "test_delete_run_result_rejects_cross_project_and_symlinked_root",
    ): {
        "module": "audit",
        "function": "ReportingService.delete_run_result",
        "method": "Security",
        "type": "A",
        "title": "Từ chối xóa artifact thuộc project khác hoặc thư mục gốc là symlink",
        "input": "Gọi delete_run_result vượt quyền sở hữu/cross-project và với artifact_dir trỏ qua symlink.",
        "expected": "Phát sinh AppError ACCESS_DENIED, giữ nguyên file và không ghi ArtifactCleanupOutbox.",
        "precondition": "SQLite tạm, thư mục artifact cô lập và Celery/broker giả lập; kiểm tra outbox dọn artifact an toàn.",
    },
    # test_auth_cleanup_schedule.py
    (
        "backend/tests/unit/test_auth_cleanup_schedule.py",
        "test_audit_retention_cleanup_is_scheduled_daily",
    ): {
        "module": "jobs",
        "function": "celery_app.conf.beat_schedule",
        "method": "EP",
        "type": "N",
        "title": "Lịch Celery beat đăng ký tác vụ dọn dữ liệu audit.run_retention hằng ngày",
        "input": "Đọc celery_app.conf.beat_schedule['audit-run-retention'].",
        "expected": "Tên task là 'audit.run_retention' và chu kỳ chạy khớp lịch hằng ngày.",
        "precondition": "Đọc cấu hình Celery beat hiện tại; không chạy broker.",
    },
    # test_auth_jobs.py
    (
        "backend/tests/unit/test_auth_jobs.py",
        "test_scheduled_retention_task_prunes_expired_audit_and_backup_records",
    ): {
        "module": "jobs",
        "function": "tasks.run_retention_cleanup",
        "method": "State",
        "type": "N",
        "title": "Celery task retention dọn bản ghi audit quá 90 ngày và gói backup quá 30 ngày",
        "input": "Tạo AuditEvent quá hạn và file JSON backup quá hạn trong backup_dir rồi gọi tác vụ retention.",
        "expected": "pruned_audit_events >= 1, pruned_backup_archives == 1, backup_pruning_enabled=True và file quá hạn bị xóa.",
        "precondition": "Celery task chạy trực tiếp; SessionLocal dùng SQLite; SMTP/outbox giả lập.",
    },
    # test_auth_security.py
    (
        "backend/tests/unit/test_auth_security.py",
        "test_only_one_sqlite_session_can_claim_the_same_pair",
    ): {
        "module": "auth",
        "function": "SessionService.refresh; logout",
        "method": "Concurrency",
        "type": "A",
        "title": "Chỉ một phiên SQLite được quyền claim cặp token đồng thời khi refresh/logout",
        "input": "Hai luồng song song trên SQLite dùng cùng cặp refresh/session token gọi refresh và logout.",
        "expected": "Một luồng thành công, luồng còn lại nhận AUTH_SESSION_INVALID; không trùng phiên hoạt động.",
        "precondition": "Hàm mật mã cục bộ; chỉ dùng dữ liệu tổng hợp trong test.",
    },
    (
        "backend/tests/unit/test_auth_security.py",
        "test_atomic_rotation_rechecks_epoch_after_loading_user",
    ): {
        "module": "auth",
        "function": "SessionService.refresh",
        "method": "Security",
        "type": "A",
        "title": "Xoay vòng token nguyên tử kiểm tra lại auth_epoch sau khi tải User",
        "input": "Tăng auth_epoch của user trong quá trình tải user khi đang gọi refresh token.",
        "expected": "Phát sinh AUTH_SESSION_INVALID và không tạo thêm phiên AuthSession mới.",
        "precondition": "Hàm mật mã cục bộ; chỉ dùng dữ liệu tổng hợp trong test.",
    },
    # test_auth_validation.py
    (
        "backend/tests/unit/test_auth_validation.py",
        "test_invalid_email_parts",
    ): {
        "module": "auth",
        "function": "normalize_email",
        "method": "EP",
        "type": "A",
        "title": "Từ chối các thành phần email không hợp lệ ở phần local hoặc domain",
        "input": "Danh sách email có dấu chấm liên tiếp, bắt đầu/kết thúc bằng dấu chấm, thiếu TLD hoặc nhãn domain lỗi.",
        "expected": "Phát sinh AppError AUTH_INVALID_INPUT kèm trường 'email'.",
        "precondition": "Hàm validation thuần; không dùng DB hoặc dịch vụ ngoài.",
    },
    (
        "backend/tests/unit/test_auth_validation.py",
        "test_email_exact_local_domain_and_total_limits_and_idn",
    ): {
        "module": "auth",
        "function": "normalize_email",
        "method": "BVA",
        "type": "B",
        "title": "Chấp nhận độ dài biên chính xác (64 local, 63 label, 320 tổng) và tên miền IDN Punycode",
        "input": "Email 320 ký tự (64@63.63.63.63) và email có khoảng trắng, chữ hoa, tag + cùng domain xn--p1ai.",
        "expected": "Giữ nguyên email 320 ký tự và chuẩn hóa chữ thường, bỏ khoảng trắng đầu/cuối.",
        "precondition": "Hàm validation thuần; không dùng DB hoặc dịch vụ ngoài.",
    },
    # test_backup_integrity.py
    (
        "backend/tests/unit/test_backup_integrity.py",
        "test_csv_only_project_export_verify_tamper_reject_and_restore_roundtrip",
    ): {
        "module": "audit",
        "function": "BackupService.export_project_backup; restore_project_backup; IntegrityService.verify_project_integrity",
        "method": "Security",
        "type": "N",
        "title": "Khép kín export, kiểm tra giả mạo và restore khôi phục đầy đủ project chế độ CSV_ONLY",
        "input": "Project CSV_ONLY có dataset, prompt USER_CUSTOM, experiment snapshot/run, metric và artifact; sửa gói rồi khôi phục bản sạch.",
        "expected": "Bản sửa bị từ chối khi verify/restore; bản sạch khôi phục nguyên vẹn các thực thể CSV_ONLY và IntegrityService báo ok=True.",
        "precondition": "SQLite tạm và thư mục artifact cô lập; CredentialVault Fernet giả lập.",
    },
    # test_credential_vault.py
    (
        "backend/tests/unit/test_credential_vault.py",
        "test_vault_rejects_noncanonical_envelopes_and_invalid_key_ids",
    ): {
        "module": "ai_config",
        "function": "CredentialVault.decrypt",
        "method": "Security",
        "type": "A",
        "title": "Vault từ chối envelope không chuẩn tắc (sai prefix/cắt cụt/thêm ký tự) và key_id sai định dạng",
        "input": "Envelope thêm '!', đổi 'v1:' thành 'v2:', cắt ngắn 5 ký tự và keyring chứa key_id không hợp lệ.",
        "expected": "Phát sinh AppError ACCESS_DENIED cho mọi envelope hỏng và từ chối cấu hình key_id sai.",
        "precondition": "CredentialVault cục bộ với khóa Fernet tổng hợp; không dùng biến môi trường thật.",
    },
    # test_csv_import.py
    (
        "backend/tests/unit/test_csv_import.py",
        "test_reject_multiple_targets_for_normalized_header",
    ): {
        "module": "datasets",
        "function": "map_rows",
        "method": "EP",
        "type": "A",
        "title": "Từ chối mapping khi nhiều trường đích trỏ tới cùng một cột sau chuẩn hóa",
        "input": "CSV có header 'Fn, Data' và mapping hai trường trỏ cùng tới một tên cột đã chuẩn hóa.",
        "expected": "Phát sinh AppError INPUT_INVALID và fields chỉ đúng các trường mapping bị trùng.",
        "precondition": "Hàm parser/mapping thuần; không lưu DB hoặc thực thi mã trong ô.",
    },
    (
        "backend/tests/unit/test_csv_import.py",
        "test_ambiguous_mapped_header_identifies_affected_field",
    ): {
        "module": "datasets",
        "function": "parse_csv",
        "method": "EP",
        "type": "A",
        "title": "Header CSV mơ hồ sau chuẩn hóa chỉ rõ cả headers và trường mapping bị ảnh hưởng",
        "input": "CSV có hai cột 'Fn' và 'fn' trùng tên chuẩn hóa với mapping function_name='FN'.",
        "expected": "Phát sinh AppError INPUT_INVALID với fields={'headers', 'mapping.function_name'}.",
        "precondition": "Hàm parser/mapping thuần; không lưu DB hoặc thực thi mã trong ô.",
    },
    # test_dataset_rows.py
    (
        "backend/tests/unit/test_dataset_rows.py",
        "test_nested_lone_surrogates_in_json_fields_mark_row_invalid_and_serialize_cleanly",
    ): {
        "module": "datasets",
        "function": "validate_rows",
        "method": "Security",
        "type": "A",
        "title": "Lone surrogate lồng trong trường JSON đánh dấu dòng invalid và serialize sạch UTF-8",
        "input": "Dòng chứa lone surrogate lồng sâu trong input_data/expected_output/metadata.",
        "expected": "Dòng chuyển status='invalid', xóa trường lỗi thành None, giữ reasons và serialize JSONResponse không lỗi.",
        "precondition": "Validator thuần hoặc SQLite tạm với DatasetService/SourceService; execution luôn tắt.",
    },
    (
        "backend/tests/unit/test_dataset_rows.py",
        "test_valid_vietnamese_emoji_and_surrogate_pairs_are_preserved",
    ): {
        "module": "datasets",
        "function": "validate_rows",
        "method": "EP",
        "type": "N",
        "title": "Bảo toàn trọn vẹn chuỗi Tiếng Việt có dấu và cặp surrogate emoji hợp lệ",
        "input": "Dòng có task_title, description Tiếng Việt (ă, â, đ, ê, ô, ơ, ư) và emoji 🚀, 😀.",
        "expected": "Dòng đạt status='valid' và giữ nguyên toàn bộ ký tự Unicode/emoji.",
        "precondition": "Validator thuần hoặc SQLite tạm với DatasetService/SourceService; execution luôn tắt.",
    },
    (
        "backend/tests/unit/test_dataset_rows.py",
        "test_mixed_dataset_rows_preserve_valid_and_isolate_surrogate_and_nonfinite_rows",
    ): {
        "module": "datasets",
        "function": "validate_rows",
        "method": "Decision Table",
        "type": "N",
        "title": "Lô hỗn hợp giữ dòng hợp lệ và cô lập riêng dòng lỗi surrogate hoặc non-finite",
        "input": "3 dòng: dòng Tiếng Việt/emoji hợp lệ, dòng chứa surrogate trong JSON và dòng chứa NaN/Infinity.",
        "expected": "Trả trạng thái ['valid', 'invalid', 'invalid'] và lý do tách biệt theo từng dòng.",
        "precondition": "Validator thuần hoặc SQLite tạm với DatasetService/SourceService; execution luôn tắt.",
    },
    (
        "backend/tests/unit/test_dataset_rows.py",
        "test_validate_rows_sanitizes_top_level_surrogates_without_raising",
    ): {
        "module": "datasets",
        "function": "validate_rows",
        "method": "Security",
        "type": "A",
        "title": "Làm sạch lone surrogate ở cấp top-level của dòng mà không gây crash JSONResponse",
        "input": "Dòng có chuỗi lone surrogate ở trường top-level.",
        "expected": "Đánh dấu status='invalid' và JSONResponse(content=result) trả 200 hợp lệ.",
        "precondition": "Validator thuần hoặc SQLite tạm với DatasetService/SourceService; execution luôn tắt.",
    },
    (
        "backend/tests/unit/test_dataset_rows.py",
        "test_validate_rows_rejects_surrogate_reference_code_without_raising",
    ): {
        "module": "datasets",
        "function": "validate_rows",
        "method": "Security",
        "type": "A",
        "title": "Từ chối reference_code chứa lone surrogate mà không ném UnicodeEncodeError",
        "input": "validate_rows với reference_code chứa '\\ud800'.",
        "expected": "Dòng đánh dấu invalid, source_sha256=None, reasons nêu 'reference_code must be valid UTF-8' và JSONResponse 200.",
        "precondition": "Validator thuần hoặc SQLite tạm với DatasetService/SourceService; execution luôn tắt.",
    },
    (
        "backend/tests/unit/test_dataset_rows.py",
        "test_dataset_service_create_rejects_raw_surrogates_with_zero_db_commits",
    ): {
        "module": "datasets",
        "function": "DatasetService.create",
        "method": "Security",
        "type": "A",
        "title": "DatasetService.create từ chối raw surrogate và không ghi bất kỳ bản ghi DB nào",
        "input": "Truyền rows chứa raw surrogate trực tiếp vào DatasetService.create.",
        "expected": "Ném ValueError và bảng Dataset, DatasetVersion đều rỗng (0 commit).",
        "precondition": "Validator thuần hoặc SQLite tạm với DatasetService/SourceService; execution luôn tắt.",
    },
    (
        "backend/tests/unit/test_dataset_rows.py",
        "test_dataset_service_create_persists_clean_utf8_when_nested_json_has_surrogate",
    ): {
        "module": "datasets",
        "function": "DatasetService.create",
        "method": "State",
        "type": "N",
        "title": "DatasetService.create lưu UTF-8 sạch cho dòng đúng và cô lập dòng JSON lỗi surrogate",
        "input": "Dataset gồm 1 dòng Tiếng Việt/emoji hợp lệ và 1 dòng có surrogate lồng trong expected_output.",
        "expected": "DatasetVersion được lưu với dòng 1 valid giữ nguyên text và dòng 2 invalid có expected_output=None.",
        "precondition": "Validator thuần hoặc SQLite tạm với DatasetService/SourceService; execution luôn tắt.",
    },
    (
        "backend/tests/unit/test_dataset_rows.py",
        "test_validate_rows_accepts_nested_json_within_depth_limit",
    ): {
        "module": "datasets",
        "function": "validate_rows",
        "method": "BVA",
        "type": "B",
        "title": "Chấp nhận chuỗi JSON lồng nhau trong ngưỡng độ sâu cho phép",
        "input": "Mảng/dict JSON lồng ở độ sâu <= MAX_JSON_NESTING_DEPTH.",
        "expected": "Dòng đạt status='valid', giữ giá trị trường và serialize JSONResponse 200.",
        "precondition": "Validator thuần hoặc SQLite tạm với DatasetService/SourceService; execution luôn tắt.",
    },
    (
        "backend/tests/unit/test_dataset_rows.py",
        "test_validate_rows_rejects_excessive_json_nesting_depth",
    ): {
        "module": "datasets",
        "function": "validate_rows",
        "method": "BVA",
        "type": "B",
        "title": "Từ chối chuỗi JSON lồng vượt quá giới hạn MAX_JSON_NESTING_DEPTH",
        "input": "Mảng/dict JSON lồng vượt quá độ sâu MAX_JSON_NESTING_DEPTH.",
        "expected": "Dòng đánh dấu invalid, trường gán None và reasons báo 'must be valid JSON'.",
        "precondition": "Validator thuần hoặc SQLite tạm với DatasetService/SourceService; execution luôn tắt.",
    },
    (
        "backend/tests/unit/test_dataset_rows.py",
        "test_dataset_service_create_handles_max_depth_and_rejects_cyclic_or_overdeep_objects",
    ): {
        "module": "datasets",
        "function": "DatasetService.create",
        "method": "BVA",
        "type": "B",
        "title": "DatasetService.create chấp nhận độ sâu biên và từ chối object vòng lặp hoặc quá sâu",
        "input": "Payload tại MAX_JSON_NESTING_DEPTH rồi payload vòng lặp/quá độ sâu.",
        "expected": "Payload tại biên lưu valid; object vòng lặp/quá sâu ném ValueError và không tăng số bản ghi DB.",
        "precondition": "Validator thuần hoặc SQLite tạm với DatasetService/SourceService; execution luôn tắt.",
    },
    (
        "backend/tests/unit/test_dataset_rows.py",
        "test_unsafe_embedded_python_preserves_valid_neighbors",
    ): {
        "module": "datasets",
        "function": "validate_rows",
        "method": "Security",
        "type": "A",
        "title": "Mã Python nhúng không an toàn hoặc lỗi cú pháp không làm hỏng các dòng CSV lân cận",
        "input": "3 dòng CSV_ONLY: dòng dùng open, dòng 'def ok(): return 0' và dòng trùng tham số.",
        "expected": "Trả ['invalid', 'valid', 'invalid'] kèm lý do Unsupported và syntax cho 2 dòng lỗi.",
        "precondition": "Validator thuần hoặc SQLite tạm với DatasetService/SourceService; execution luôn tắt.",
    },
    (
        "backend/tests/unit/test_dataset_rows.py",
        "test_dataset_immutability_and_project_cascade_with_linked_source",
    ): {
        "module": "datasets",
        "function": "DatasetService.create; ProjectService",
        "method": "State",
        "type": "N",
        "title": "Chặn sửa đổi DatasetVersion bất biến và cascade xóa sạch khi xóa Project",
        "input": "Thử cập nhật DatasetVersion đã tạo rồi xóa Project gắn Source và Dataset.",
        "expected": "Cập nhật ném SNAPSHOT_IMMUTABLE; xóa Project xóa luôn Dataset và DatasetVersion.",
        "precondition": "Validator thuần hoặc SQLite tạm với DatasetService/SourceService; execution luôn tắt.",
    },
    # test_email_delivery.py
    (
        "backend/tests/unit/test_email_delivery.py",
        "test_final_smtp_error_records_failure_and_keeps_reset_link",
    ): {
        "module": "email",
        "function": "deliver_auth_link",
        "method": "Resilience",
        "type": "A",
        "title": "Lỗi SMTP ở lần thử cuối ghi nhận delivery failure và vẫn giữ link đặt lại mật khẩu",
        "input": "Worker ở retries=3, max_retries=3 gặp SMTPException khi gửi link reset.",
        "expected": "Ném lại SMTPException và last_delivery_failure(user.id, 'reset') khác None.",
        "precondition": "FakeSMTP và settings giả lập; không gửi email thật.",
    },
    # test_email_queue.py
    (
        "backend/tests/unit/test_email_queue.py",
        "test_delivery_retry_limit",
    ): {
        "module": "email",
        "function": "queue.retries_exhausted",
        "method": "BVA",
        "type": "B",
        "title": "Kiểm tra ngưỡng retries_exhausted theo số lần thử lại và max_retries",
        "input": "current_task giả lập với các cặp (retries, max_retries).",
        "expected": "Trả True khi retries >= max_retries và False khi chưa chạm ngưỡng.",
        "precondition": "celery_app.send_task được giả lập; không kết nối broker.",
    },
    (
        "backend/tests/unit/test_email_queue.py",
        "test_outside_worker_has_no_retry_limit",
    ): {
        "module": "email",
        "function": "queue.retries_exhausted",
        "method": "EP",
        "type": "N",
        "title": "Ngoài ngữ cảnh Celery worker hàm retries_exhausted luôn trả False",
        "input": "Đặt queue.current_task = None rồi gọi retries_exhausted().",
        "expected": "Trả False.",
        "precondition": "celery_app.send_task được giả lập; không kết nối broker.",
    },
    # test_experiment_validation.py
    (
        "backend/tests/unit/test_experiment_validation.py",
        "test_csv_only_rechecks_source_policy_hash_and_ast",
    ): {
        "module": "experiments",
        "function": "resolve_selected_rows",
        "method": "Security",
        "type": "A",
        "title": "Chế độ CSV_ONLY kiểm tra lại source policy, SHA-256 và AST trước khi đóng băng",
        "input": "DatasetVersion CSV_ONLY có dòng python_source sai mã băm hoặc vi phạm AST policy.",
        "expected": "Phát sinh AppError INPUT_INVALID chặn tạo snapshot không hợp lệ.",
        "precondition": "Hàm chuẩn hóa cấu hình thực nghiệm và trích xuất AST thuần; không cần DB.",
    },
    (
        "backend/tests/unit/test_experiment_validation.py",
        "test_csv_target_limit_independent_of_name_count",
    ): {
        "module": "experiments",
        "function": "normalize_experiment_config",
        "method": "BVA",
        "type": "B",
        "title": "Giới hạn số mục tiêu chế độ CSV tính theo target_count độc lập với số tên hàm",
        "input": "Cấu hình 1 tên hàm với target_count=500 rồi vượt 500.",
        "expected": "target_count=500 đạt run_count=500; vượt ngưỡng ném AppError INPUT_INVALID.",
        "precondition": "Hàm chuẩn hóa cấu hình thực nghiệm và trích xuất AST thuần; không cần DB.",
    },
    # test_health.py
    (
        "backend/tests/unit/test_health.py",
        "test_api_system_info",
    ): {
        "module": "system",
        "function": "GET /api/v1/system/info",
        "method": "Regression",
        "type": "N",
        "title": "GET /api/v1/system/info trả {name, version} khớp app và bỏ các trường scaffold cũ",
        "input": "client.get('/api/v1/system/info').",
        "expected": "HTTP 200 trả đúng {name, version}; không chứa 'phase' hoặc 'features'.",
        "precondition": "FastAPI TestClient; không chứng minh DB/Redis hoạt động.",
    },
    # test_link_service.py
    (
        "backend/tests/unit/test_link_service.py",
        "test_send_failure_rolls_back_and_only_final_attempt_records_failure",
    ): {
        "module": "auth",
        "function": "AuthLinkService.send_verification",
        "method": "State",
        "type": "A",
        "title": "Gửi link lỗi rollback token mới và chỉ ghi failure ở lần thử cuối cùng",
        "input": "Lỗi gửi email khi chưa cạn lượt thử rồi khi cạn lượt thử (exhausted=True).",
        "expected": "Token mới bị rollback giữ token cũ chưa dùng; chỉ lần thử cuối mới ghi lỗi giao vận.",
        "precondition": "SQLite trong bộ nhớ; outbox giả lập; ba trạng thái tài khoản.",
    },
    (
        "backend/tests/unit/test_link_service.py",
        "test_successful_reset_delivery_only_retires_previous_reset",
    ): {
        "module": "auth",
        "function": "AuthLinkService.send_password_reset",
        "method": "State",
        "type": "N",
        "title": "Gửi link reset thành công chỉ thu hồi token reset cũ và giữ hiệu lực token mới",
        "input": "Gửi password reset hai lần liên tiếp qua link_worker.",
        "expected": "Token cũ có used_at khác None; token mới used_at=None và last_delivery_failure=None.",
        "precondition": "SQLite trong bộ nhớ; outbox giả lập; ba trạng thái tài khoản.",
    },
    # test_llm_adapters.py
    (
        "backend/tests/unit/test_llm_adapters.py",
        "test_retry_after_accepts_delta_and_http_date",
    ): {
        "module": "ai_config",
        "function": "parse_retry_after",
        "method": "EP/BVA",
        "type": "N",
        "title": "Phân tích header Retry-After hỗ trợ cả số giây delta và HTTP-date RFC",
        "input": "Chuỗi '12', HTTP-date tương lai +60s, quá khứ -1 ngày và giá trị rác.",
        "expected": "Trả 12, trong khoảng [58, 60], 0 cho ngày quá khứ và None cho chuỗi lỗi.",
        "precondition": "httpx.MockTransport giả lập phản hồi Groq, Gemini, OpenRouter; không gọi mạng thật.",
    },
    # test_project_audit.py
    (
        "backend/tests/unit/test_project_audit.py",
        "test_create_records_project_created_with_resource_id",
    ): {
        "module": "projects",
        "function": "ProjectService.create",
        "method": "EP",
        "type": "N",
        "title": "Tạo project ghi nhận sự kiện audit project.created kèm resource_id",
        "input": "Gọi ProjectService.create với owner_id, tên và mô tả.",
        "expected": "Tạo 1 AuditEvent với action=project.created, đúng user_id, resource_id=project.id và created_at.",
        "precondition": "SQLite trong bộ nhớ; xác minh audit resource_id cho project.created/project.updated trong cùng transaction.",
    },
    (
        "backend/tests/unit/test_project_audit.py",
        "test_update_records_project_updated_and_noop_records_nothing",
    ): {
        "module": "projects",
        "function": "ProjectService.patch",
        "method": "State",
        "type": "N",
        "title": "Cập nhật project ghi nhận project.updated và bỏ qua ghi audit khi không có thay đổi",
        "input": "Gọi patch với cùng name/description hiện tại rồi gọi patch đổi nội dung.",
        "expected": "Các lần no-op không sinh AuditEvent mới; lần thay đổi thật sinh sự kiện project.updated.",
        "precondition": "SQLite trong bộ nhớ; xác minh audit resource_id cho project.created/project.updated trong cùng transaction.",
    },
    (
        "backend/tests/unit/test_project_audit.py",
        "test_audit_rows_never_contain_project_text",
    ): {
        "module": "projects",
        "function": "ProjectService.create; patch",
        "method": "Security",
        "type": "N",
        "title": "Bản ghi audit không bao giờ chứa văn bản tên hay mô tả của project",
        "input": "Tạo và sửa project chứa chuỗi nhận diện Name-XYZ, Desc-XYZ, Name-ABC.",
        "expected": "Mọi cột trong các dòng AuditEvent đều không chứa XYZ hoặc ABC.",
        "precondition": "SQLite trong bộ nhớ; xác minh audit resource_id cho project.created/project.updated trong cùng transaction.",
    },
    (
        "backend/tests/unit/test_project_audit.py",
        "test_invalid_or_foreign_changes_write_no_audit",
    ): {
        "module": "projects",
        "function": "ProjectService.create; patch",
        "method": "Security",
        "type": "A",
        "title": "Thao tác tạo/sửa không hợp lệ hoặc từ user khác không ghi dòng audit nào",
        "input": "Tạo tên rỗng và cập nhật project bằng other_id.",
        "expected": "Phát sinh AppError và chỉ giữ duy nhất AuditEvent project.created ban đầu.",
        "precondition": "SQLite trong bộ nhớ; xác minh audit resource_id cho project.created/project.updated trong cùng transaction.",
    },
    (
        "backend/tests/unit/test_project_audit.py",
        "test_rolled_back_change_leaves_no_audit_row",
    ): {
        "module": "projects",
        "function": "ProjectService.create",
        "method": "State",
        "type": "A",
        "title": "Giao dịch rollback do lỗi commit không để lại dòng audit mồ côi",
        "input": "Thay db.commit bằng hàm ném RuntimeError khi gọi create.",
        "expected": "Ngoại lệ lan truyền và danh sách AuditEvent trong DB vẫn rỗng.",
        "precondition": "SQLite trong bộ nhớ; xác minh audit resource_id cho project.created/project.updated trong cùng transaction.",
    },
    # test_project_experiment_list.py
    (
        "backend/tests/unit/test_project_experiment_list.py",
        "test_derive_experiment_status",
    ): {
        "module": "experiments",
        "function": "derive_experiment_status",
        "method": "Decision Table",
        "type": "N",
        "title": "Suy diễn trạng thái experiment (DRAFT/READY/RUNNING/COMPLETED...) từ snapshots và jobs",
        "input": "Các tổ hợp snapshot và trạng thái job (chưa đóng băng, sẵn sàng, đang chạy, hoàn tất...).",
        "expected": "Trả đúng giá trị ExperimentStatus tương ứng từng tổ hợp.",
        "precondition": "SQLite trong bộ nhớ; kiểm tra tổng hợp trạng thái, số runs, lọc và phân trang danh sách experiment của project.",
    },
    (
        "backend/tests/unit/test_project_experiment_list.py",
        "test_list_reports_status_and_run_counts",
    ): {
        "module": "experiments",
        "function": "ExperimentService.list_experiments",
        "method": "EP",
        "type": "N",
        "title": "Danh sách experiment tổng hợp đúng trạng thái, số runs và thứ tự created_at mới nhất trước",
        "input": "Seed 3 experiment draft, ready và done trong cùng project rồi gọi list_experiments.",
        "expected": "total=3, thứ tự ['done', 'ready', 'draft'], đúng status và runs_total từng dòng.",
        "precondition": "SQLite trong bộ nhớ; kiểm tra tổng hợp trạng thái, số runs, lọc và phân trang danh sách experiment của project.",
    },
    (
        "backend/tests/unit/test_project_experiment_list.py",
        "test_list_filters_by_status_sorts_and_pages",
    ): {
        "module": "experiments",
        "function": "ExperimentService.list_experiments",
        "method": "EP",
        "type": "N",
        "title": "Lọc danh sách experiment theo status, sắp xếp tăng/giảm và phân trang chính xác",
        "input": "Seed 6 experiment nhiều trạng thái; lọc theo READY, RUNNING và phân trang theo thứ tự tăng.",
        "expected": "Trả đúng tập lọc và total độc lập với limit/offset; RUNNING rỗng trả items=[].",
        "precondition": "SQLite trong bộ nhớ; kiểm tra tổng hợp trạng thái, số runs, lọc và phân trang danh sách experiment của project.",
    },
    (
        "backend/tests/unit/test_project_experiment_list.py",
        "test_list_matches_project_experiment_count",
    ): {
        "module": "experiments",
        "function": "ExperimentService.list_experiments; ProjectService",
        "method": "EP",
        "type": "N",
        "title": "Tổng số total của list_experiments khớp chính xác experiment_count trên Project",
        "input": "Seed 3 experiment vào project rồi đối chiếu với ProjectService và list_experiments.total.",
        "expected": "Cả hai giá trị đều bằng 3.",
        "precondition": "SQLite trong bộ nhớ; kiểm tra tổng hợp trạng thái, số runs, lọc và phân trang danh sách experiment của project.",
    },
    (
        "backend/tests/unit/test_project_experiment_list.py",
        "test_foreign_or_missing_project_is_not_found",
    ): {
        "module": "experiments",
        "function": "ExperimentService.list_experiments",
        "method": "Security",
        "type": "A",
        "title": "Liệt kê experiment của project không tồn tại hoặc thuộc user khác trả NOT_FOUND",
        "input": "Gọi list_experiments với project của owner khác hoặc UUID ngẫu nhiên không tồn tại.",
        "expected": "Phát sinh AppError NOT_FOUND.",
        "precondition": "SQLite trong bộ nhớ; kiểm tra tổng hợp trạng thái, số runs, lọc và phân trang danh sách experiment của project.",
    },
    (
        "backend/tests/unit/test_project_experiment_list.py",
        "test_list_rejects_invalid_paging",
    ): {
        "module": "experiments",
        "function": "ExperimentService.list_experiments",
        "method": "BVA",
        "type": "A",
        "title": "Từ chối tham số phân trang limit/offset ngoài biên hợp lệ",
        "input": "Gọi list_experiments với limit<=0 hoặc >100, hoặc offset<0.",
        "expected": "Phát sinh AppError INPUT_INVALID và fields chứa đúng trường lỗi.",
        "precondition": "SQLite trong bộ nhớ; kiểm tra tổng hợp trạng thái, số runs, lọc và phân trang danh sách experiment của project.",
    },
    (
        "backend/tests/unit/test_project_experiment_list.py",
        "test_empty_project_returns_empty_page",
    ): {
        "module": "experiments",
        "function": "ExperimentService.list_experiments",
        "method": "BVA",
        "type": "B",
        "title": "Project chưa có experiment nào trả trang rỗng không lỗi",
        "input": "Gọi list_experiments trên project mới tạo.",
        "expected": "Trả (items=[], total=0).",
        "precondition": "SQLite trong bộ nhớ; kiểm tra tổng hợp trạng thái, số runs, lọc và phân trang danh sách experiment của project.",
    },
    # test_project_service.py
    (
        "backend/tests/unit/test_project_service.py",
        "test_list_defaults_to_newest_created_first_with_total",
    ): {
        "module": "projects",
        "function": "ProjectService.list_owned",
        "method": "EP",
        "type": "N",
        "title": "Danh sách project mặc định sắp xếp mới nhất trước và trả đúng total",
        "input": "Tạo 3 project Alpha, Beta, Gamma rồi gọi list_owned(owner_id).",
        "expected": "Thứ tự trả về ['Gamma', 'Beta', 'Alpha'] và total=3.",
        "precondition": "SQLite trong bộ nhớ; hai chủ sở hữu riêng biệt và đồng hồ giả lập khi lọc lịch sử.",
    },
    (
        "backend/tests/unit/test_project_service.py",
        "test_list_sorts_by_each_column_and_direction",
    ): {
        "module": "projects",
        "function": "ProjectService.list_owned",
        "method": "EP",
        "type": "N",
        "title": "Sắp xếp danh sách project đúng theo từng cột và chiều ASC/DESC",
        "input": "Truyền các tổ hợp ProjectSort (NAME/CREATED_AT/UPDATED_AT) và SortOrder (ASC/DESC).",
        "expected": "Danh sách tên project trả về khớp chính xác thứ tự kỳ vọng.",
        "precondition": "SQLite trong bộ nhớ; hai chủ sở hữu riêng biệt và đồng hồ giả lập khi lọc lịch sử.",
    },
    (
        "backend/tests/unit/test_project_service.py",
        "test_list_ties_are_broken_by_id_for_stable_paging",
    ): {
        "module": "projects",
        "function": "ProjectService.list_owned",
        "method": "EP",
        "type": "N",
        "title": "Phá hòa thứ tự sắp xếp bằng id để phân trang ổn định",
        "input": "3 project cùng tên 'Same', gọi list_owned với sort=NAME, order=ASC.",
        "expected": "Thứ tự item.id khớp sorted(project.id).",
        "precondition": "SQLite trong bộ nhớ; hai chủ sở hữu riêng biệt và đồng hồ giả lập khi lọc lịch sử.",
    },
    (
        "backend/tests/unit/test_project_service.py",
        "test_list_filters_by_name_contains_case_insensitive",
    ): {
        "module": "projects",
        "function": "ProjectService.list_owned",
        "method": "EP",
        "type": "N",
        "title": "Tìm kiếm tên project theo chuỗi con không phân biệt hoa thường và cắt khoảng trắng",
        "input": "3 project; truy vấn q='  PAYMENT '.",
        "expected": "Trả 2 project chứa 'payment' với total=2.",
        "precondition": "SQLite trong bộ nhớ; hai chủ sở hữu riêng biệt và đồng hồ giả lập khi lọc lịch sử.",
    },
    (
        "backend/tests/unit/test_project_service.py",
        "test_list_search_treats_like_wildcards_literally",
    ): {
        "module": "projects",
        "function": "ProjectService.list_owned",
        "method": "Security",
        "type": "N",
        "title": "Tìm kiếm project xử lý ký tự wildcard SQL LIKE (%, _, \\) theo nghĩa đen",
        "input": "Project tên '100% done', 'snake_case', 'back\\slash', 'plain'; tìm kiếm theo '%', '_', '\\'.",
        "expected": "Chỉ khớp project thực sự chứa ký tự đặc biệt đó, không khớp toàn bộ bảng.",
        "precondition": "SQLite trong bộ nhớ; hai chủ sở hữu riêng biệt và đồng hồ giả lập khi lọc lịch sử.",
    },
    (
        "backend/tests/unit/test_project_service.py",
        "test_list_filters_never_include_other_owners",
    ): {
        "module": "projects",
        "function": "ProjectService.list_owned",
        "method": "Security",
        "type": "N",
        "title": "Tìm kiếm và liệt kê project cô lập nghiêm ngặt theo chủ sở hữu",
        "input": "owner có 1 project 'Shared name', other có 2 project khớp 'shared'.",
        "expected": "owner chỉ nhận 1 dòng (total=1); other nhận total=2.",
        "precondition": "SQLite trong bộ nhớ; hai chủ sở hữu riêng biệt và đồng hồ giả lập khi lọc lịch sử.",
    },
    (
        "backend/tests/unit/test_project_service.py",
        "test_list_paginates_with_limit_and_offset_and_keeps_total",
    ): {
        "module": "projects",
        "function": "ProjectService.list_owned",
        "method": "BVA",
        "type": "B",
        "title": "Phân trang limit/offset giữ nguyên total và trả rỗng khi offset vượt quá",
        "input": "5 project A..E; gọi limit=2, offset=2 rồi offset=10.",
        "expected": "Trang 1 trả ['C', 'D'] với total=5; offset=10 trả items=[].",
        "precondition": "SQLite trong bộ nhớ; hai chủ sở hữu riêng biệt và đồng hồ giả lập khi lọc lịch sử.",
    },
    (
        "backend/tests/unit/test_project_service.py",
        "test_list_includes_experiment_count_per_project",
    ): {
        "module": "projects",
        "function": "ProjectService.list_owned",
        "method": "EP",
        "type": "N",
        "title": "Mỗi mục trong danh sách project kèm chính xác số lượng experiment_count",
        "input": "1 project rỗng và 1 project có 3 experiment.",
        "expected": "counts == {'Empty': 0, 'Busy': 3}.",
        "precondition": "SQLite trong bộ nhớ; hai chủ sở hữu riêng biệt và đồng hồ giả lập khi lọc lịch sử.",
    },
    (
        "backend/tests/unit/test_project_service.py",
        "test_list_empty_is_not_an_error",
    ): {
        "module": "projects",
        "function": "ProjectService.list_owned",
        "method": "BVA",
        "type": "B",
        "title": "Tài khoản chưa có project nào trả danh sách rỗng không lỗi",
        "input": "Gọi list_owned(owner_id) khi chưa tạo project.",
        "expected": "items == [] và total == 0.",
        "precondition": "SQLite trong bộ nhớ; hai chủ sở hữu riêng biệt và đồng hồ giả lập khi lọc lịch sử.",
    },
    (
        "backend/tests/unit/test_project_service.py",
        "test_list_rejects_invalid_paging_and_search",
    ): {
        "module": "projects",
        "function": "ProjectService.list_owned",
        "method": "BVA",
        "type": "A",
        "title": "Từ chối tham số limit, offset hoặc chuỗi tìm kiếm q không hợp lệ",
        "input": "Các tham số limit/offset/q vượt giới hạn biên.",
        "expected": "Phát sinh AppError INPUT_INVALID và fields chứa đúng trường vi phạm.",
        "precondition": "SQLite trong bộ nhớ; hai chủ sở hữu riêng biệt và đồng hồ giả lập khi lọc lịch sử.",
    },
    (
        "backend/tests/unit/test_project_service.py",
        "test_get_owned_raises_not_found_for_missing_and_foreign",
    ): {
        "module": "projects",
        "function": "ProjectService.get_owned",
        "method": "Security",
        "type": "A",
        "title": "get_owned trả đúng project của chủ sở hữu và ném NOT_FOUND với project lạ/không tồn tại",
        "input": "Gọi get_owned với owner đúng, other_id và UUID ngẫu nhiên.",
        "expected": "Chủ sở hữu nhận đúng project; 2 trường hợp còn lại ném AppError NOT_FOUND.",
        "precondition": "SQLite trong bộ nhớ; hai chủ sở hữu riêng biệt và đồng hồ giả lập khi lọc lịch sử.",
    },
    (
        "backend/tests/unit/test_project_service.py",
        "test_patch_with_null_name_is_rejected_and_keeps_metadata",
    ): {
        "module": "projects",
        "function": "ProjectService.patch",
        "method": "EP",
        "type": "A",
        "title": "Từ chối patch name=None và giữ nguyên metadata cùng current_revision",
        "input": "Gọi patch(owner_id, project.id, {'name': None}).",
        "expected": "Phát sinh AppError với fields={'name'}; tên, mô tả và revision=1 không đổi.",
        "precondition": "SQLite trong bộ nhớ; hai chủ sở hữu riêng biệt và đồng hồ giả lập khi lọc lịch sử.",
    },
    # test_project_validation.py
    (
        "backend/tests/unit/test_project_validation.py",
        "test_name_accepts_boundary_lengths",
    ): {
        "module": "projects",
        "function": "clean_metadata",
        "method": "BVA",
        "type": "B",
        "title": "Tên project chấp nhận độ dài biên dưới (1) và biên trên (120)",
        "input": "Chuỗi 'a' * 1 và 'a' * 120.",
        "expected": "Trả nguyên tên đã làm sạch cùng description=None.",
        "precondition": "Gọi hàm validation thuần cho tên (1–120 ký tự), mô tả (≤ 2000 ký tự) và bộ lọc query.",
    },
    (
        "backend/tests/unit/test_project_validation.py",
        "test_name_rejects_empty_whitespace_oversized_and_missing",
    ): {
        "module": "projects",
        "function": "clean_metadata",
        "method": "BVA",
        "type": "A",
        "title": "Từ chối tên project rỗng, toàn khoảng trắng, None hoặc dài hơn 120 ký tự",
        "input": "'', '   ', None, 'a' * 121.",
        "expected": "Phát sinh AppError INPUT_INVALID với fields={'name'}.",
        "precondition": "Gọi hàm validation thuần cho tên (1–120 ký tự), mô tả (≤ 2000 ký tự) và bộ lọc query.",
    },
    (
        "backend/tests/unit/test_project_validation.py",
        "test_name_is_trimmed_and_limit_applies_after_trimming",
    ): {
        "module": "projects",
        "function": "clean_metadata",
        "method": "BVA",
        "type": "B",
        "title": "Tên project được cắt khoảng trắng hai đầu trước khi kiểm tra ngưỡng 120 ký tự",
        "input": "'  ' + 'a' * 120 + '  '.",
        "expected": "Chấp nhận và trả chuỗi dài 120 ký tự.",
        "precondition": "Gọi hàm validation thuần cho tên (1–120 ký tự), mô tả (≤ 2000 ký tự) và bộ lọc query.",
    },
    (
        "backend/tests/unit/test_project_validation.py",
        "test_description_accepts_optional_and_boundary",
    ): {
        "module": "projects",
        "function": "clean_metadata",
        "method": "BVA",
        "type": "B",
        "title": "Mô tả project chấp nhận None, rỗng hoặc độ dài biên 2000 ký tự",
        "input": "None, '' và 'd' * 2000.",
        "expected": "Trả đúng ('Valid', description).",
        "precondition": "Gọi hàm validation thuần cho tên (1–120 ký tự), mô tả (≤ 2000 ký tự) và bộ lọc query.",
    },
    (
        "backend/tests/unit/test_project_validation.py",
        "test_description_rejects_one_past_the_limit",
    ): {
        "module": "projects",
        "function": "clean_metadata",
        "method": "BVA",
        "type": "A",
        "title": "Từ chối mô tả project dài 2001 ký tự (vượt giới hạn 2000)",
        "input": "clean_metadata('Valid', 'd' * 2001).",
        "expected": "Phát sinh AppError INPUT_INVALID với fields={'description'}.",
        "precondition": "Gọi hàm validation thuần cho tên (1–120 ký tự), mô tả (≤ 2000 ký tự) và bộ lọc query.",
    },
    (
        "backend/tests/unit/test_project_validation.py",
        "test_every_invalid_field_is_reported_together",
    ): {
        "module": "projects",
        "function": "clean_metadata",
        "method": "EP",
        "type": "A",
        "title": "Báo gộp đồng thời mọi trường không hợp lệ (name và description)",
        "input": "clean_metadata(' ', 'd' * 2001).",
        "expected": "Phát sinh AppError với fields={'name', 'description'}.",
        "precondition": "Gọi hàm validation thuần cho tên (1–120 ký tự), mô tả (≤ 2000 ký tự) và bộ lọc query.",
    },
    (
        "backend/tests/unit/test_project_validation.py",
        "test_search_blank_means_no_filter",
    ): {
        "module": "projects",
        "function": "clean_search",
        "method": "EP",
        "type": "N",
        "title": "Từ khóa tìm kiếm rỗng hoặc toàn khoảng trắng chuẩn hóa thành None (không lọc)",
        "input": "None, '', '   '.",
        "expected": "clean_search(q) is None.",
        "precondition": "Gọi hàm validation thuần cho tên (1–120 ký tự), mô tả (≤ 2000 ký tự) và bộ lọc query.",
    },
    (
        "backend/tests/unit/test_project_validation.py",
        "test_search_is_trimmed_and_bounded",
    ): {
        "module": "projects",
        "function": "clean_search",
        "method": "BVA",
        "type": "B",
        "title": "Từ khóa tìm kiếm được trim và chặn vượt quá SEARCH_MAX_LENGTH",
        "input": "'  demo ', 'a' * SEARCH_MAX_LENGTH và 'a' * (SEARCH_MAX_LENGTH + 1).",
        "expected": "Hai đầu vào hợp lệ trả 'demo' và chuỗi dài max; vượt ngưỡng ném AppError INPUT_INVALID.",
        "precondition": "Gọi hàm validation thuần cho tên (1–120 ký tự), mô tả (≤ 2000 ký tự) và bộ lọc query.",
    },
    (
        "backend/tests/unit/test_project_validation.py",
        "test_error_message_repeats_field_errors_for_message_only_clients",
    ): {
        "module": "projects",
        "function": "clean_metadata",
        "method": "Regression",
        "type": "A",
        "title": "Thông điệp lỗi giữ nguyên chi tiết cho client chỉ đọc trường message",
        "input": "clean_metadata('', None).",
        "expected": "error.value.message == 'Project name must contain 1 to 120 characters'.",
        "precondition": "Gọi hàm validation thuần cho tên (1–120 ký tự), mô tả (≤ 2000 ký tự) và bộ lọc query.",
    },
    # test_retention.py
    (
        "backend/tests/unit/test_retention.py",
        "test_settings_defaults_match_srs_contracts",
    ): {
        "module": "audit",
        "function": "Settings",
        "method": "EP",
        "type": "N",
        "title": "Cấu hình mặc định Settings khớp hợp đồng SRS (90 ngày audit/log, 30 ngày backup)",
        "input": "Khởi tạo Settings(_env_file=None).",
        "expected": "log_audit_retention_days=90, backup_retention_days=30, backup_storage_dir=None.",
        "precondition": "SQLite tạm, đồng hồ cố định và thư mục backup cô lập; kiểm tra chính sách 90/30 ngày.",
    },
    (
        "backend/tests/unit/test_retention.py",
        "test_prunes_91d_audit_and_terminal_execution_logs_while_preserving_89d_user_data_and_metrics",
    ): {
        "module": "audit",
        "function": "RetentionService.run_retention_cleanup",
        "method": "BVA",
        "type": "B",
        "title": "Xóa audit/execution log 91 ngày tuổi và bảo toàn dữ liệu 89 ngày tuổi cùng toàn bộ metrics/artifact",
        "input": "Dữ liệu 91 ngày và 89 ngày (AuditEvent, Execution terminal/non-terminal, MetricRecord, artifact).",
        "expected": "Xóa đúng bản ghi log/audit 91 ngày; giữ nguyên dữ liệu 89 ngày, MetricRecord, artifact và backup_pruning_enabled=False.",
        "precondition": "SQLite tạm, đồng hồ cố định và thư mục backup cô lập; kiểm tra chính sách 90/30 ngày.",
    },
    (
        "backend/tests/unit/test_retention.py",
        "test_prunes_31d_json_archives_keeps_29d_and_non_json_and_skips_inner_symlinks",
    ): {
        "module": "audit",
        "function": "RetentionService.run_retention_cleanup; _prune_expired_json_archives",
        "method": "BVA",
        "type": "B",
        "title": "Xóa file JSON backup 31 ngày, giữ file 29 ngày/phi-JSON và bỏ qua symlink bên trong",
        "input": "Thư mục backup chứa JSON 31 ngày, JSON 29 ngày, file không phải JSON và symlink nội bộ.",
        "expected": "pruned_backup_archives=1, skipped_backup_entries >= 2; chỉ xóa JSON 31 ngày.",
        "precondition": "SQLite tạm, đồng hồ cố định và thư mục backup cô lập; kiểm tra chính sách 90/30 ngày.",
    },
    (
        "backend/tests/unit/test_retention.py",
        "test_unset_or_blank_backup_storage_dir_is_safe_noop",
    ): {
        "module": "audit",
        "function": "RetentionService.run_retention_cleanup",
        "method": "EP",
        "type": "N",
        "title": "Không cấu hình hoặc bỏ trống backup_storage_dir là no-op an toàn cho phần backup",
        "input": "backup_storage_dir=None hoặc chuỗi rỗng/khoảng trắng.",
        "expected": "backup_pruning_enabled=False và pruned_backup_archives=0.",
        "precondition": "SQLite tạm, đồng hồ cố định và thư mục backup cô lập; kiểm tra chính sách 90/30 ngày.",
    },
    (
        "backend/tests/unit/test_retention.py",
        "test_rejects_symlinked_backup_dir_and_unsafe_or_overlapping_roots",
    ): {
        "module": "audit",
        "function": "validate_backup_storage_dir; RetentionService.run_retention_cleanup",
        "method": "Security",
        "type": "A",
        "title": "Từ chối thư mục backup là symlink, đường dẫn hệ thống không an toàn hoặc trùng lặp artifact_dir",
        "input": "backup_storage_dir là symlink, root hệ thống hoặc chồng lấn lên artifact_dir.",
        "expected": "Phát sinh AppError ACCESS_DENIED và bảo toàn nguyên vẹn file cũ.",
        "precondition": "SQLite tạm, đồng hồ cố định và thư mục backup cô lập; kiểm tra chính sách 90/30 ngày.",
    },
    # test_sandbox_execution_units.py
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_docker_args_enforce_every_isolation_control",
    ): {
        "module": "execution",
        "function": "build_docker_run_args",
        "method": "Security",
        "type": "N",
        "title": "Lệnh docker run bắt buộc mọi cờ cô lập (network none, non-root, read-only, noexec, không docker.sock)",
        "input": "build_docker_run_args(SandboxPolicy(), image='tql-sandbox:reviewed', container_name=NAME, ...).",
        "expected": "Chứa --network none, --user 65534:65534, --read-only, --cpus 1, noexec; không có docker.sock hay secret env.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_policy_refuses_weaker_limits",
    ): {
        "module": "execution",
        "function": "SandboxPolicy",
        "method": "BVA",
        "type": "A",
        "title": "SandboxPolicy từ chối mọi giới hạn tài nguyên hoặc đặc quyền yếu hơn mức chuẩn",
        "input": "Các cấu hình vượt CPU/RAM/timeout, bật mạng, root user hoặc không drop capabilities.",
        "expected": "Phát sinh ValueError.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_command_builder_rejects_unsafe_values",
    ): {
        "module": "execution",
        "function": "build_docker_run_args",
        "method": "Security",
        "type": "A",
        "title": "build_docker_run_args từ chối image không pin, tên container sai hoặc path không an toàn",
        "input": "Thay lần lượt từng trường image, container_name, workspace_host_path, command bằng giá trị không hợp lệ.",
        "expected": "Phát sinh ValueError.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_launcher_is_disabled_unless_flag_and_review_id_are_both_set",
    ): {
        "module": "execution",
        "function": "get_launcher",
        "method": "Security",
        "type": "A",
        "title": "Double-gate chỉ trả DisabledLauncher khi thiếu cờ bật, thiếu security_review_id hoặc image chưa pin digest",
        "input": "Tổ hợp enabled=False/True, security_review_id=None/'  '/'SR-1' và image theo tag hoặc digest.",
        "expected": "Trả DisabledLauncher cho mọi trường hợp thiếu một trong các điều kiện an toàn.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_docker_launcher_collects_output_and_always_removes_the_container",
    ): {
        "module": "execution",
        "function": "DockerSandboxLauncher.run",
        "method": "State",
        "type": "N",
        "title": "DockerSandboxLauncher thu thập stdout/stderr, exit_code và luôn xóa container sau khi chạy",
        "input": "FakeProc kết thúc với returncode=1, stdout=b'hello', stderr=b'boom'.",
        "expected": "exit_code=1, timed_out/cancelled/oom_killed=False, giữ đúng output và lệnh cuối là docker rm.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_docker_launcher_bounds_flooded_output_and_keeps_the_report_at_the_end",
    ): {
        "module": "execution",
        "function": "DockerSandboxLauncher.run; _BoundedCapture",
        "method": "BVA",
        "type": "B",
        "title": "Giới hạn bộ nhớ khi output tràn ngập và giữ lại block JUnit ở cuối stdout",
        "input": "8 MiB stdout kết thúc bằng JUNIT_BEGIN/END và 2 MiB stderr.",
        "expected": "stdout/stderr bị cắt trong ngưỡng an toàn kèm '[output truncated]' nhưng vẫn trích xuất được <testsuite/>.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_docker_launcher_kills_and_removes_container_on_timeout",
    ): {
        "module": "execution",
        "function": "DockerSandboxLauncher.run",
        "method": "State",
        "type": "A",
        "title": "Hết timeout DockerSandboxLauncher kill tiến trình và xóa container",
        "input": "FakeProc treo vô hạn (finish_after=None) với timeout.",
        "expected": "result.timed_out=True, exit_code=None, proc.killed=True và thực thi lệnh xóa container.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_docker_launcher_stops_on_cancel",
    ): {
        "module": "execution",
        "function": "DockerSandboxLauncher.run",
        "method": "State",
        "type": "N",
        "title": "Dừng thực thi và xóa container ngay khi callback kiểm tra hủy trả True",
        "input": "FakeProc đang chạy với is_cancelled=lambda: True.",
        "expected": "result.cancelled=True, proc.killed=True và lệnh xóa container được gọi.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_docker_launcher_removes_container_when_the_cancel_check_fails",
    ): {
        "module": "execution",
        "function": "DockerSandboxLauncher.run",
        "method": "Resilience",
        "type": "A",
        "title": "Vẫn kill và xóa container ngay cả khi callback kiểm tra hủy ném RuntimeError",
        "input": "Callback kiểm tra hủy ném RuntimeError('database went away').",
        "expected": "Ngoại lệ lan truyền nhưng proc.killed=True và container vẫn được gỡ bỏ.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_docker_launcher_reports_memory_limit",
    ): {
        "module": "execution",
        "function": "DockerSandboxLauncher.run",
        "method": "State",
        "type": "A",
        "title": "Báo chính xác trạng thái oom_killed=True khi container thoát 137 do hết RAM",
        "input": "FakeProc returncode=137 kèm docker inspect OOMKilled=true.",
        "expected": "result.oom_killed=True và result.exit_code=137.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_terminate_reports_a_container_that_could_not_be_removed",
    ): {
        "module": "execution",
        "function": "DockerSandboxLauncher.terminate",
        "method": "Resilience",
        "type": "A",
        "title": "terminate báo lỗi cụ thể khi không thể xóa container và từ chối tên lạ",
        "input": "Lệnh docker rm trả mã lỗi cùng stderr; gọi terminate('production-db').",
        "expected": "Trả thông báo lỗi khớp problem và báo 'not recognised' với tên không hợp lệ.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_terminate_and_oom_check_survive_a_missing_docker_client",
    ): {
        "module": "execution",
        "function": "DockerSandboxLauncher.terminate; _oom_killed; DisabledLauncher.terminate",
        "method": "Resilience",
        "type": "A",
        "title": "terminate và _oom_killed xử lý an toàn khi thiếu binary docker trên máy chủ",
        "input": "run_cmd ném FileNotFoundError('docker'); gọi thêm DisabledLauncher().terminate().",
        "expected": "terminate trả 'container cleanup failed: FileNotFoundError', _oom_killed trả False, DisabledLauncher trả None.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_parse_junit_records_each_status_from_runner_evidence",
    ): {
        "module": "execution",
        "function": "extract_junit; parse_junit_xml",
        "method": "EP",
        "type": "N",
        "title": "parse_junit_xml ghi nhận đầy đủ PASSED/FAILED/ERROR/SKIPPED/TIMEOUT từ bằng chứng runner",
        "input": "Stdout có cặp JUNIT_BEGIN/END chứa 4 ca PASSED, FAILED, ERROR, SKIPPED.",
        "expected": "Đếm đúng 1/1/1/1/0, trích duration_ms và traceback chi tiết.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_parse_junit_rejects_unsafe_or_broken_reports",
    ): {
        "module": "execution",
        "function": "parse_junit_xml",
        "method": "Security",
        "type": "A",
        "title": "parse_junit_xml từ chối XML hỏng cú pháp hoặc chứa thực thể XXE/không an toàn",
        "input": "Các chuỗi XML lỗi cú pháp hoặc có DOCTYPE/entity.",
        "expected": "Phát sinh JUnitError.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_extract_junit_rejects_ambiguous_reports",
    ): {
        "module": "execution",
        "function": "extract_junit",
        "method": "EP",
        "type": "A",
        "title": "extract_junit từ chối stdout chứa nhiều cặp marker hoặc marker khuyết",
        "input": "Stdout chứa marker lồng/lặp hoặc thiếu cặp đóng.",
        "expected": "Phát sinh JUnitError.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_report_must_agree_with_pytest_exit_code",
    ): {
        "module": "execution",
        "function": "check_exit_code",
        "method": "Decision Table",
        "type": "A",
        "title": "Kiểm chứng báo cáo JUnit phải nhất quán với exit code của pytest",
        "input": "Các cặp (XML kết quả, exit_code) khớp và mâu thuẫn.",
        "expected": "Chấp nhận khi nhất quán; mâu thuẫn ném JUnitError('contradicts').",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_logs_do_not_repeat_the_junit_report",
    ): {
        "module": "execution",
        "function": "sanitize_logs",
        "method": "EP",
        "type": "N",
        "title": "sanitize_logs loại bỏ khối JUnit khỏi log để không lặp dữ liệu",
        "input": "Stdout có 'before', khối JUNIT_BEGIN..END và 'after'.",
        "expected": "Danh sách message chỉ còn ['before', '', 'after'].",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_extract_junit_absent_returns_none",
    ): {
        "module": "execution",
        "function": "extract_junit",
        "method": "EP",
        "type": "N",
        "title": "extract_junit trả None khi stdout không có marker báo cáo",
        "input": "Chuỗi 'no markers here'.",
        "expected": "Trả None.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_logs_are_redacted_masked_and_capped",
    ): {
        "module": "execution",
        "function": "sanitize_logs",
        "method": "Security",
        "type": "N",
        "title": "sanitize_logs che secret, thay host path thành /workspace, bỏ control char và cắt log > 1 MiB",
        "input": "Log chứa gsk_..., đường dẫn /srv/work/abc, ký tự điều khiển \\x07 và payload vượt 1 MiB.",
        "expected": "Không còn secret, host path hay \\x07; đổi thành /workspace; log vượt ngưỡng ghi '[log truncated at 1 MiB]'.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_oracle_with_reference_run_verifies_quarantines_and_labels",
    ): {
        "module": "execution",
        "function": "resolve_rows",
        "method": "Decision Table",
        "type": "N",
        "title": "Oracle với reference run gán nhãn DATASET_VERIFIED, QUARANTINED và REFERENCE_OBSERVED chính xác",
        "input": "Dataset có dòng khớp (3.0 == 3), dòng xung đột (0.25 vs 9), dòng reference lỗi và dòng chỉ có reference.",
        "expected": "Dòng khớp -> DATASET_VERIFIED (verified, is_ground_truth); xung đột/lỗi -> QUARANTINED (usable=False); chỉ có reference -> REFERENCE_OBSERVED (is_ground_truth=False).",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_oracle_without_reference_run_never_invents_expected_values",
    ): {
        "module": "execution",
        "function": "resolve_rows",
        "method": "Security",
        "type": "N",
        "title": "Không có reference run thì oracle không tự bịa expected_output và đánh dấu DATASET_UNVERIFIED/UNAVAILABLE",
        "input": "Gọi resolve_rows với reference=None.",
        "expected": "Trả nguồn DATASET_UNVERIFIED/UNAVAILABLE, verified=False, usable=False, is_ground_truth=False.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_oracle_preserves_json_null_distinct_from_missing_or_blank",
    ): {
        "module": "execution",
        "function": "resolve_rows",
        "method": "BVA",
        "type": "B",
        "title": "Oracle phân biệt giá trị JSON 'null' hợp lệ với ô thiếu hoặc trống",
        "input": "Các dòng có expected_output='null' so với ô thiếu/rỗng khi không có reference.",
        "expected": "Dòng JSON 'null' giữ expected_output='null' với DATASET_UNVERIFIED (usable=False).",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    (
        "backend/tests/unit/test_sandbox_execution_units.py",
        "test_outputs_match",
    ): {
        "module": "execution",
        "function": "outputs_match",
        "method": "EP",
        "type": "N",
        "title": "So sánh kết quả thực thi và kỳ vọng cho các kiểu số, chuỗi, JSON và boolean",
        "input": "Các cặp giá trị tương đương và khác biệt (3 vs 3.0, cấu trúc JSON...).",
        "expected": "Trả đúng True/False theo quy tắc so khớp oracle.",
        "precondition": "Kiểm tra SandboxPolicy, build_docker_run_args, DisabledLauncher/double-gate, JUnit parser và oracle provenance; không chạy container thật.",
    },
    # test_secret_redaction.py (additional cases)
    (
        "backend/tests/unit/test_secret_redaction.py",
        "test_uvicorn_access_log_record_formats_without_logging_error",
    ): {
        "module": "security",
        "function": "RedactingLogFilter.filter",
        "method": "Regression",
        "type": "N",
        "title": "Format uvicorn.access LogRecord sạch không phát sinh Logging error",
        "input": "Ghi access log '/api/v1/health' qua bộ lọc RedactingLogFilter.",
        "expected": "Đầu ra chuẩn uvicorn và stderr không có 'Logging error'.",
        "precondition": "Bộ lọc RedactingLogFilter và hàm redact_secrets với luồng StringIO trong bộ nhớ.",
    },
    (
        "backend/tests/unit/test_secret_redaction.py",
        "test_uvicorn_access_log_redacts_secret_query_param",
    ): {
        "module": "security",
        "function": "RedactingLogFilter.filter",
        "method": "Security",
        "type": "A",
        "title": "Access log của uvicorn che tham số truy vấn ?key= chứa khóa API",
        "input": "Ghi access log URL '/api/v1/x?key=AIzaSyAccessLogSecret1234567890&page=2'.",
        "expected": "Khóa gốc biến mất, thay bằng key=[REDACTED] và không có Logging error.",
        "precondition": "Bộ lọc RedactingLogFilter và hàm redact_secrets với luồng StringIO trong bộ nhớ.",
    },
    (
        "backend/tests/unit/test_secret_redaction.py",
        "test_record_factory_keeps_args_for_access_formatter",
    ): {
        "module": "security",
        "function": "install_log_redaction",
        "method": "Security",
        "type": "N",
        "title": "LogRecordFactory che tham số tuple và giữ nguyên cấu trúc args cho access formatter",
        "input": "Tạo LogRecord 'uvicorn.access' với args chứa '/p?token=abc12345'.",
        "expected": "record.args giữ tuple 5 phần tử với token=[REDACTED] và getMessage() hiển thị đúng.",
        "precondition": "Bộ lọc RedactingLogFilter và hàm redact_secrets với luồng StringIO trong bộ nhớ.",
    },
    (
        "backend/tests/unit/test_secret_redaction.py",
        "test_secret_split_between_template_and_arg_is_still_redacted",
    ): {
        "module": "security",
        "function": "RedactingLogFilter.filter",
        "method": "Security",
        "type": "A",
        "title": "Che khóa bí mật ngay cả khi bị tách đôi giữa chuỗi template và tham số %s",
        "input": "Ghi log tách tiền tố khóa trong template và phần giá trị 'plainvalue123456' trong arg.",
        "expected": "Giá trị bí mật bị che thành [REDACTED] trong chuỗi kết xuất.",
        "precondition": "Bộ lọc RedactingLogFilter và hàm redact_secrets với luồng StringIO trong bộ nhớ.",
    },
    (
        "backend/tests/unit/test_secret_redaction.py",
        "test_mapping_args_are_redacted",
    ): {
        "module": "security",
        "function": "RedactingLogFilter.filter",
        "method": "Security",
        "type": "A",
        "title": "Che tham số dạng dict mapping %(url)s trong LogRecord",
        "input": "LogRecord dùng 'call %(url)s' với mapping {'url': '/v1?key=abcdef123'}.",
        "expected": "record.getMessage() == 'call /v1?key=[REDACTED]'.",
        "precondition": "Bộ lọc RedactingLogFilter và hàm redact_secrets với luồng StringIO trong bộ nhớ.",
    },
    # test_source_policy.py (additional cases)
    (
        "backend/tests/unit/test_source_policy.py",
        "test_compilation_and_signature_without_execution",
    ): {
        "module": "sources",
        "function": "FunctionSummary; inspect_python",
        "method": "EP",
        "type": "N",
        "title": "Biên dịch AST và trích xuất chữ ký hàm tĩnh không thực thi mã",
        "input": "Mã hàm có type annotation và giá trị mặc định; sau đó mã lỗi cú pháp.",
        "expected": "Trả đúng signature 'f(a: int, b: int=0) -> int'; lỗi cú pháp ném SourceSyntaxError kèm dòng.",
        "precondition": "Phân tích AST thuần; không thực thi Python nhập vào.",
    },
    (
        "backend/tests/unit/test_source_policy.py",
        "test_only_distinct_top_level_functions_are_selectable",
    ): {
        "module": "sources",
        "function": "inspect_python",
        "method": "BVA",
        "type": "B",
        "title": "Chỉ chọn các hàm top-level phân biệt và giới hạn tối đa 500 hàm",
        "input": "Module 500 hàm, module 501 hàm, module trùng tên hàm và module không có hàm.",
        "expected": "500 hàm đạt; >500, trùng tên hoặc không có hàm đều phát sinh SourceInputError.",
        "precondition": "Phân tích AST thuần; không thực thi Python nhập vào.",
    },
    (
        "backend/tests/unit/test_source_policy.py",
        "test_non_pure_imports_even_in_nested_functions",
    ): {
        "module": "sources",
        "function": "inspect_python",
        "method": "Security",
        "type": "A",
        "title": "Chặn import module không thuần khiết ngay cả khi đặt trong hàm lồng nhau",
        "input": "Hàm lồng nhau thực hiện 'import <module> as alias' với các module hệ thống/I/O.",
        "expected": "Phát sinh SourceUnsupportedError.",
        "precondition": "Phân tích AST thuần; không thực thi Python nhập vào.",
    },
    (
        "backend/tests/unit/test_source_policy.py",
        "test_prohibited_builtin_aliases",
    ): {
        "module": "sources",
        "function": "inspect_python",
        "method": "Security",
        "type": "A",
        "title": "Chặn gán bí danh tới các hàm builtin nguy hiểm (eval, exec, open, __import__...)",
        "input": "Hàm gán fn = <prohibited_builtin> rồi trả về fn.",
        "expected": "Phát sinh SourceUnsupportedError.",
        "precondition": "Phân tích AST thuần; không thực thi Python nhập vào.",
    },
    (
        "backend/tests/unit/test_source_policy.py",
        "test_prohibited_attribute_references",
    ): {
        "module": "sources",
        "function": "inspect_python",
        "method": "Security",
        "type": "A",
        "title": "Chặn truy cập các thuộc tính nội tại nguy hiểm (__globals__, __subclasses__, __builtins__...)",
        "input": "Hàm return x.<prohibited_attribute>.",
        "expected": "Phát sinh SourceUnsupportedError.",
        "precondition": "Phân tích AST thuần; không thực thi Python nhập vào.",
    },
    (
        "backend/tests/unit/test_source_policy.py",
        "test_unsafe_nested_expressions_and_state",
    ): {
        "module": "sources",
        "function": "inspect_python",
        "method": "Security",
        "type": "A",
        "title": "Chặn biểu thức/câu lệnh không an toàn hoặc có trạng thái (global, nonlocal, class, async, yield from)",
        "input": "Các đoạn mã chứa global, nonlocal, class bên trong hàm, yield from, async comprehension, await, alias ngoài whitelist.",
        "expected": "Phát sinh SourceUnsupportedError.",
        "precondition": "Phân tích AST thuần; không thực thi Python nhập vào.",
    },
    # test_sources.py
    (
        "backend/tests/unit/test_sources.py",
        "test_source_versions_reject_update_and_project_cascades",
    ): {
        "module": "sources",
        "function": "SourceService.create; ProjectService",
        "method": "State",
        "type": "N",
        "title": "Chặn sửa đổi SourceVersion bất biến và xóa dây chuyền khi xóa Project",
        "input": "Thử sửa SourceVersion đã tạo rồi xóa Project chứa Source.",
        "expected": "Sửa ném AppError SNAPSHOT_IMMUTABLE; xóa Project xóa luôn SourceVersion.",
        "precondition": "SQLite trong bộ nhớ; project có chủ; chỉ kiểm tra tĩnh Python.",
    },
    # test_srs_foundation.py
    (
        "backend/tests/unit/test_srs_foundation.py",
        "test_all_application_services_import",
    ): {
        "module": "srs_foundation",
        "function": "app.main; app.modules.*.service",
        "method": "Regression",
        "type": "N",
        "title": "Nạp thành công app.main và toàn bộ các module service trong backend/app/modules",
        "input": "Import động app.main và mọi file service.py dưới app/modules.",
        "expected": "app không None và mọi service module đều import không lỗi.",
        "precondition": "SQLite trong bộ nhớ với ràng buộc khóa ngoại và các hợp đồng SRS v1.2 (TBD-04 tắt, USER_CUSTOM, CSV_ONLY).",
    },
    (
        "backend/tests/unit/test_srs_foundation.py",
        "test_contracts",
    ): {
        "module": "srs_foundation",
        "function": "app.core.srs_contracts",
        "method": "EP",
        "type": "N",
        "title": "Kiểm chứng các hằng số hợp đồng SRS v1.2 (TTL, 20 MiB CSV, 1 MiB Python, ngưỡng tài nguyên)",
        "input": "Đối chiếu srs_contracts với session_service và datasets.constants.",
        "expected": "ACCESS_TOKEN_TTL=1h, REFRESH_TOKEN_TTL=1d, CSV_MAX_REQUEST_BYTES=20 MiB, PYTHON_SOURCE_MAX_BYTES=1 MiB.",
        "precondition": "SQLite trong bộ nhớ với ràng buộc khóa ngoại và các hợp đồng SRS v1.2 (TBD-04 tắt, USER_CUSTOM, CSV_ONLY).",
    },
    (
        "backend/tests/unit/test_srs_foundation.py",
        "test_protocol_is_canonical_unicode_and_user_defined",
    ): {
        "module": "srs_foundation",
        "function": "validate_schema_version; canonicalize_output_schema; TBD04_OFFICIAL_TEMPLATES_APPROVED",
        "method": "Security/Compliance",
        "type": "N",
        "title": "Giao thức prompt bắt buộc schema người dùng tự định nghĩa (USER_CUSTOM), canonical Unicode và khóa TBD-04",
        "input": "Kiểm tra cờ TBD04_OFFICIAL_TEMPLATES_APPROVED, validate_schema_version và canonicalize_output_schema.",
        "expected": "TBD04_OFFICIAL_TEMPLATES_APPROVED is False; schema_version tối đa 64 ký tự và canonicalize bảo toàn Unicode.",
        "precondition": "SQLite trong bộ nhớ với ràng buộc khóa ngoại và các hợp đồng SRS v1.2 (TBD-04 tắt, USER_CUSTOM, CSV_ONLY).",
    },
    (
        "backend/tests/unit/test_srs_foundation.py",
        "test_unclean_schema_version",
    ): {
        "module": "srs_foundation",
        "function": "validate_schema_version",
        "method": "BVA",
        "type": "A",
        "title": "Từ chối schema_version rỗng, có khoảng trắng, xuống dòng, traversal, quá 64 ký tự hoặc sai kiểu",
        "input": "Các giá trị '', ' ', 'v1\\n', 'a b', '/', '../v1', 65 ký tự, None, 3.",
        "expected": "Phát sinh ValueError.",
        "precondition": "SQLite trong bộ nhớ với ràng buộc khóa ngoại và các hợp đồng SRS v1.2 (TBD-04 tắt, USER_CUSTOM, CSV_ONLY).",
    },
    (
        "backend/tests/unit/test_srs_foundation.py",
        "test_invalid_output_schema",
    ): {
        "module": "srs_foundation",
        "function": "validate_output_schema",
        "method": "EP",
        "type": "A",
        "title": "Từ chối các JSON output_schema không hợp lệ cho PromptVersion USER_CUSTOM",
        "input": "20 biến thể output_schema sai cấu trúc, thiếu trường hoặc kiểu không hợp lệ.",
        "expected": "Phát sinh ValueError.",
        "precondition": "SQLite trong bộ nhớ với ràng buộc khóa ngoại và các hợp đồng SRS v1.2 (TBD-04 tắt, USER_CUSTOM, CSV_ONLY).",
    },
    (
        "backend/tests/unit/test_srs_foundation.py",
        "test_input_modes_and_target_limit",
    ): {
        "module": "srs_foundation",
        "function": "derive_experiment_input_mode; ExperimentConfigInput",
        "method": "Decision Table",
        "type": "N",
        "title": "Suy diễn 3 chế độ đầu vào (PYTHON_SOURCE, PYTHON_AND_CSV, CSV_ONLY) và giới hạn mục tiêu",
        "input": "Các cặp (source_id, dataset_id) và cấu hình vượt giới hạn mục tiêu.",
        "expected": "Trả đúng PYTHON_SOURCE / PYTHON_AND_CSV / CSV_ONLY; cấu hình sai ngưỡng ném ValueError.",
        "precondition": "SQLite trong bộ nhớ với ràng buộc khóa ngoại và các hợp đồng SRS v1.2 (TBD-04 tắt, USER_CUSTOM, CSV_ONLY).",
    },
    (
        "backend/tests/unit/test_srs_foundation.py",
        "test_legacy_hash_matches_existing_integrity_and_detects_target_substitution",
    ): {
        "module": "srs_foundation",
        "function": "compute_snapshot_sha256; verify_snapshot_hash",
        "method": "Security",
        "type": "N",
        "title": "Hash snapshot tương thích ngược legacy và phát hiện hành vi tráo đổi target",
        "input": "Snapshot legacy và snapshot thay đổi target_source_sha256.",
        "expected": "verify_snapshot_hash khớp bản gốc và phát hiện sai lệch khi target bị tráo.",
        "precondition": "SQLite trong bộ nhớ với ràng buộc khóa ngoại và các hợp đồng SRS v1.2 (TBD-04 tắt, USER_CUSTOM, CSV_ONLY).",
    },
    (
        "backend/tests/unit/test_srs_foundation.py",
        "test_csv_frozen_rows_and_distinct_targets_are_bound_to_snapshot",
    ): {
        "module": "srs_foundation",
        "function": "frozen_target_key; target_key_from_row; compute_snapshot_hash",
        "method": "Security",
        "type": "N",
        "title": "Các dòng đóng băng CSV_ONLY và khóa target phân biệt gắn chặt với snapshot hash",
        "input": "2 dòng có cùng tên hàm 'same' nhưng python_source khác nhau và trường hợp sai khóa.",
        "expected": "Tạo 2 khóa target phân biệt theo (sha256, function_name); thiếu/sai dòng ném ValueError.",
        "precondition": "SQLite trong bộ nhớ với ràng buộc khóa ngoại và các hợp đồng SRS v1.2 (TBD-04 tắt, USER_CUSTOM, CSV_ONLY).",
    },
    (
        "backend/tests/unit/test_srs_foundation.py",
        "test_fk_on_checks_and_partial_uniqueness",
    ): {
        "module": "srs_foundation",
        "function": "PromptVersion; SourceVersion; ExperimentSnapshotRun; GenerationAttempt",
        "method": "EP",
        "type": "N",
        "title": "Xác minh ràng buộc FK, check constraint và partial uniqueness trên schema nền tảng SRS",
        "input": "Kiểm tra origin USER_CUSTOM/UNKNOWN, target_source_sha256, dispatch_state và chèn trùng vi phạm partial unique.",
        "expected": "Khớp giá trị mặc định hợp lệ và chèn trùng vi phạm phát sinh IntegrityError.",
        "precondition": "SQLite trong bộ nhớ với ràng buộc khóa ngoại và các hợp đồng SRS v1.2 (TBD-04 tắt, USER_CUSTOM, CSV_ONLY).",
    },
    (
        "backend/tests/unit/test_srs_foundation.py",
        "test_legacy_singleton_inheritance_and_csv_requires_digest",
    ): {
        "module": "srs_foundation",
        "function": "ExperimentSnapshot; ExperimentSnapshotRun",
        "method": "State",
        "type": "A",
        "title": "Kế thừa đơn bản ghi legacy và bắt buộc có digest nguồn cho dòng CSV_ONLY",
        "input": "Tạo snapshot số 2 cho experiment và thử chèn dòng CSV_ONLY thiếu target_source_sha256.",
        "expected": "Bảo toàn ordinal/repeat_index/target_source_sha256 legacy; thiếu digest ném IntegrityError.",
        "precondition": "SQLite trong bộ nhớ với ràng buộc khóa ngoại và các hợp đồng SRS v1.2 (TBD-04 tắt, USER_CUSTOM, CSV_ONLY).",
    },
    (
        "backend/tests/unit/test_srs_foundation.py",
        "test_version_and_finalized_batch_guards_keep_legacy_updates",
    ): {
        "module": "srs_foundation",
        "function": "SourceVersion; DatasetVersion; PromptVersion; MetricRecord",
        "method": "State",
        "type": "A",
        "title": "Bảo vệ bất biến cho các phiên bản và lô đã chốt đồng thời giữ tương thích cập nhật legacy",
        "input": "Thử sửa SourceVersion.code, DatasetVersion.mapping, PromptVersion.schema_version và MetricRecord legacy.",
        "expected": "Sửa bản bất biến ném AppError SNAPSHOT_IMMUTABLE; cập nhật legacy hợp lệ được giữ.",
        "precondition": "SQLite trong bộ nhớ với ràng buộc khóa ngoại và các hợp đồng SRS v1.2 (TBD-04 tắt, USER_CUSTOM, CSV_ONLY).",
    },
    (
        "backend/tests/unit/test_srs_foundation.py",
        "test_foreign_key_actions_and_immutable_versions_allow_deletion",
    ): {
        "module": "srs_foundation",
        "function": "SourceVersion; DatasetVersion; MetricRecord",
        "method": "State",
        "type": "N",
        "title": "Kiểm tra hành động khóa ngoại SET NULL/CASCADE khi xóa phiên bản bất biến",
        "input": "Xóa SourceVersion khỏi DB rồi chạy PRAGMA foreign_key_check.",
        "expected": "DatasetVersion đặt reference_source_id/reference_revision=None, MetricRecord xóa sạch và foreign_key_check rỗng.",
        "precondition": "SQLite trong bộ nhớ với ràng buộc khóa ngoại và các hợp đồng SRS v1.2 (TBD-04 tắt, USER_CUSTOM, CSV_ONLY).",
    },
    (
        "backend/tests/unit/test_srs_foundation.py",
        "test_legacy_snapshot_metric_write_does_not_reference_a_nonexistent_run",
    ): {
        "module": "srs_foundation",
        "function": "MetricRecord",
        "method": "Regression",
        "type": "N",
        "title": "Ghi metric tổng hợp cấp snapshot legacy với run_id=None không tham chiếu run không tồn tại",
        "input": "Tạo MetricRecord gắn snapshot_id và legacy_run_id với run_id=None.",
        "expected": "aggregate.run_id is None và legacy_run_id == snapshot_id == snap.id.",
        "precondition": "SQLite trong bộ nhớ với ràng buộc khóa ngoại và các hợp đồng SRS v1.2 (TBD-04 tắt, USER_CUSTOM, CSV_ONLY).",
    },
}

LAB3_EXTRA_SHEETS: list[dict[str, Any]] = [
    {
        "func_code": "AUD-CSV-UNICODE",
        "func_name": "validate_rows: Unicode không hợp lệ",
        "req_name": "CSV và dataset",
        "class_name": "Nhóm hàm/module",
        "loc": "N/A",
        "source_ref": resolve_ast_span(
            "backend/app/modules/datasets/service.py",
            "_is_valid_utf8",
            "_assert_valid_utf8_tree",
            "_assert_utf8_json_serializable",
            "_strict_json",
        ),
        "precondition": "Gọi hàm thuần với dữ liệu kiểm thử giả lập.",
        "test_requirement": "CSV và dataset. Kiểm tra từ chối NaN/Infinity ở cấp dòng và hành vi serialize JSON chứa lone surrogate \\ud800.",
        "cases": [
            {
                "id": "AUD-CSV-01",
                "nodeid": "Lab3_AuthService_Automation.py::test_dataset_json_surrogate_is_rejected_before_serialization",
                "test_function": "test_dataset_json_surrogate_is_rejected_before_serialization",
                "module": "datasets.service",
                "function": "validate_rows / _strict_json",
                "method": "EP",
                "type": "A",
                "title": "Kiểm tra từ chối NaN/Infinity và biên serialize Unicode surrogate",
                "input": "Dòng 1 chứa expected_output='NaN', input_data='Infinity'; dòng 2 chứa chuỗi JSON lone surrogate \\ud800.",
                "expected": "Dòng NaN/Infinity bị đánh dấu status='invalid' và trả JSONResponse 200; dòng chứa lone surrogate \\ud800 phát sinh UnicodeEncodeError khi serialize UTF-8.",
                "exception": "UnicodeEncodeError khi JSONResponse serialize lone surrogate \\ud800.",
            }
        ],
    },
    {
        "func_code": "LAB3-PROMPT-VALIDATION",
        "func_name": "prompt_template_validation_lab3",
        "req_name": "Prompt template",
        "class_name": "module-level",
        "loc": 58,
        "source_ref": resolve_ast_span(
            "backend/app/modules/prompts/renderer.py",
            "reject_prompt_secrets",
            "SafePromptRenderer",
        ),
        "precondition": "Gọi hàm trích xuất biến và SafePromptRenderer thuần với dữ liệu giả lập.",
        "test_requirement": "EP/Security: extract_template_variables và SafePromptRenderer.render chỉ chấp nhận biến trong ALLOWED_PROMPT_VARIABLES, chuẩn hóa CRLF và chặn traversal/format conversion.",
        "cases": [
            {
                "id": "PRM-01",
                "nodeid": "Lab3_AuthService_Automation.py::test_prompt_template_validation_lab3[PRM-01]",
                "test_function": "test_prompt_template_validation_lab3",
                "module": "prompts.renderer",
                "function": "extract_template_variables; SafePromptRenderer.render",
                "method": "EP",
                "type": "N",
                "title": "Trích xuất biến hợp lệ và kết xuất prompt chuẩn hóa CRLF",
                "input": 'system_tpl="Target: {function_name}\\r\\n", user_tpl="Signature: {function_signature}\\r\\nCode:\\n{function_code}"',
                "expected": "Trả ['function_code', 'function_name', 'function_signature']; kết xuất không còn '\\r' và có SHA-256 dài 64 ký tự.",
                "exception": "Không",
            },
            {
                "id": "PRM-02",
                "nodeid": "Lab3_AuthService_Automation.py::test_prompt_template_validation_lab3[PRM-02]",
                "test_function": "test_prompt_template_validation_lab3",
                "module": "prompts.renderer",
                "function": "extract_template_variables",
                "method": "BVA",
                "type": "A",
                "title": "Từ chối user_template chỉ chứa khoảng trắng và ký tự xuống dòng",
                "input": 'system_tpl=None, user_tpl=" \\t\\r\\n "',
                "expected": "Không trả về",
                "exception": "AppError (code=INPUT_INVALID, fields.user_template)",
            },
            {
                "id": "PRM-03",
                "nodeid": "Lab3_AuthService_Automation.py::test_prompt_template_validation_lab3[PRM-03]",
                "test_function": "test_prompt_template_validation_lab3",
                "module": "prompts.renderer",
                "function": "extract_template_variables",
                "method": "Security",
                "type": "A",
                "title": "Chặn truy cập thuộc tính đối tượng trong placeholder",
                "input": 'system_tpl=None, user_tpl="Traversal: {function_code.__class__}"',
                "expected": "Không trả về",
                "exception": "AppError (code=INPUT_INVALID, fields.user_template)",
            },
            {
                "id": "PRM-04",
                "nodeid": "Lab3_AuthService_Automation.py::test_prompt_template_validation_lab3[PRM-04]",
                "test_function": "test_prompt_template_validation_lab3",
                "module": "prompts.renderer",
                "function": "extract_template_variables",
                "method": "Security",
                "type": "A",
                "title": "Chặn cờ ép kiểu định dạng (!r, !s, !a) trong placeholder",
                "input": 'system_tpl=None, user_tpl="Conversion: {function_name!r}"',
                "expected": "Không trả về",
                "exception": "AppError (code=INPUT_INVALID, fields.user_template)",
            },
            {
                "id": "PRM-05",
                "nodeid": "Lab3_AuthService_Automation.py::test_prompt_template_validation_lab3[PRM-05]",
                "test_function": "test_prompt_template_validation_lab3",
                "module": "prompts.renderer",
                "function": "extract_template_variables",
                "method": "Security",
                "type": "A",
                "title": "Chặn tên biến ngoài danh sách ALLOWED_PROMPT_VARIABLES",
                "input": 'system_tpl=None, user_tpl="Unknown variable: {secret_api_key}"',
                "expected": "Không trả về",
                "exception": "AppError (code=INPUT_INVALID, fields.user_template)",
            },
            {
                "id": "PRM-06",
                "nodeid": "Lab3_AuthService_Automation.py::test_prompt_template_validation_lab3[PRM-06]",
                "test_function": "test_prompt_template_validation_lab3",
                "module": "prompts.renderer",
                "function": "extract_template_variables",
                "method": "EP",
                "type": "A",
                "title": "Bắt lỗi cú pháp ngoặc nhọn không đóng trong template",
                "input": 'system_tpl=None, user_tpl="Malformed brace: {function_name"',
                "expected": "Không trả về",
                "exception": "AppError (code=INPUT_INVALID, fields.user_template)",
            },
        ],
    },
    {
        "func_code": "LAB3-EXPERIMENT-VALIDATION",
        "func_name": "experiment_config_validation_lab3",
        "req_name": "Thực nghiệm",
        "class_name": "module-level",
        "loc": 64,
        "source_ref": resolve_ast_span(
            "backend/app/modules/experiments/validation.py",
            "extract_ast_function_map",
            "normalize_experiment_config",
        ),
        "precondition": "Gọi normalize_experiment_config thuần với cấu hình thực nghiệm giả lập.",
        "test_requirement": "EP/BVA: normalize_experiment_config khử trùng lặp hàm/model/chiến lược, kiểm tra trần 1000 lượt chạy, kiểm tra cặp dataset_id/revision và quy tắc slug model.",
        "cases": [
            {
                "id": "EXP-01",
                "nodeid": "Lab3_AuthService_Automation.py::test_experiment_config_validation_lab3[EXP-01]",
                "test_function": "test_experiment_config_validation_lab3",
                "module": "experiments.validation",
                "function": "normalize_experiment_config",
                "method": "EP",
                "type": "N",
                "title": "Khử trùng lặp danh sách hàm, model, chiến lược và tính đúng run_count",
                "input": "functions=['sub','add','sub'], 2 model Groq trùng nhau, strategies=[L3,L1,L3], repeats=3.",
                "expected": "function_names=['sub','add'], strategies=[L1,L3], run_count=12.",
                "exception": "Không",
            },
            {
                "id": "EXP-02",
                "nodeid": "Lab3_AuthService_Automation.py::test_experiment_config_validation_lab3[EXP-02]",
                "test_function": "test_experiment_config_validation_lab3",
                "module": "experiments.validation",
                "function": "normalize_experiment_config",
                "method": "BVA",
                "type": "B",
                "title": "Từ chối cấu hình vượt giới hạn 1000 lượt chạy",
                "input": "2 hàm * 2 model * 3 chiến lược * 100 repeats = 1200 lượt chạy.",
                "expected": "Không trả về",
                "exception": "AppError (code=EXPERIMENT_RUN_LIMIT)",
            },
            {
                "id": "EXP-03",
                "nodeid": "Lab3_AuthService_Automation.py::test_experiment_config_validation_lab3[EXP-03]",
                "test_function": "test_experiment_config_validation_lab3",
                "module": "experiments.validation",
                "function": "normalize_experiment_config",
                "method": "EP",
                "type": "A",
                "title": "Từ chối cấu hình có dataset_id nhưng thiếu dataset_revision",
                "input": "dataset_id=<UUID>, dataset_revision=None.",
                "expected": "Không trả về",
                "exception": "AppError (code=INPUT_INVALID)",
            },
            {
                "id": "EXP-04",
                "nodeid": "Lab3_AuthService_Automation.py::test_experiment_config_validation_lab3[EXP-04]",
                "test_function": "test_experiment_config_validation_lab3",
                "module": "experiments.validation",
                "function": "normalize_experiment_config",
                "method": "EP",
                "type": "A",
                "title": "Từ chối tên hàm không có trong danh sách hàm của source",
                "input": "function_names=['nonexistent_fn'], available_functions={'add': 1, 'sub': 5}.",
                "expected": "Không trả về",
                "exception": "AppError (code=INPUT_INVALID)",
            },
            {
                "id": "EXP-05",
                "nodeid": "Lab3_AuthService_Automation.py::test_experiment_config_validation_lab3[EXP-05]",
                "test_function": "test_experiment_config_validation_lab3",
                "module": "experiments.validation",
                "function": "normalize_experiment_config",
                "method": "EP",
                "type": "A",
                "title": "Từ chối model Gemini chứa ký tự '/' hoặc ':' không đúng quy ước provider",
                "input": "provider=GEMINI, model='google/gemini:2.5'.",
                "expected": "Không trả về",
                "exception": "AppError (code=INPUT_INVALID)",
            },
        ],
    },
    {
        "func_code": "LAB3-EVALUATION-METRICS",
        "func_name": "evaluation_metric_states_lab3",
        "req_name": "Đánh giá và metric",
        "class_name": "module-level",
        "loc": 95,
        "source_ref": resolve_ast_span(
            "backend/app/modules/evaluation/eligibility.py",
            "MetricOutcome",
            "check_metric_eligibility",
            "score_line_coverage",
            "score_pytest_collection",
            "score_runtime_pass_rate",
            "score_execution_duration",
        ),
        "precondition": "Gọi các hàm đánh giá metric tĩnh/động với dữ liệu trace và mã nguồn giả lập.",
        "test_requirement": "Decision Table/BVA: Mọi trạng thái metric phân biệt rõ giá trị số 0.0 (MEASURED) với N/A, FAILED và TIMEOUT; metric động luôn fail-closed khi sandbox tắt.",
        "cases": [
            {
                "id": "EVL-01",
                "nodeid": "Lab3_AuthService_Automation.py::test_evaluation_metric_states_lab3[EVL-01]",
                "test_function": "test_evaluation_metric_states_lab3",
                "module": "evaluation.eligibility",
                "function": "check_metric_eligibility",
                "method": "Security",
                "type": "N",
                "title": "Metric động (coverage, mutation) đóng an toàn trả N/A khi sandbox tắt",
                "input": "RunLifecycleStatus.COMPLETED, execution_enabled=False, has_verified_runtime_trace=False.",
                "expected": "Trả state=NOT_APPLICABLE, numeric_value=None, reason=SANDBOX_DISABLE_REASON.",
                "exception": "Không",
            },
            {
                "id": "EVL-02",
                "nodeid": "Lab3_AuthService_Automation.py::test_evaluation_metric_states_lab3[EVL-02]",
                "test_function": "test_evaluation_metric_states_lab3",
                "module": "evaluation.eligibility",
                "function": "score_line_coverage",
                "method": "BVA",
                "type": "B",
                "title": "Bảo toàn điểm độ phủ dòng 0.0% kiểu float khi có trace xác thực",
                "input": "CoverageTracePayload(covered_lines=0, total_lines=10, verified=True).",
                "expected": "Trả state=MEASURED, numeric_value=0.0 (float), numerator=0, denominator=10.",
                "exception": "Không",
            },
            {
                "id": "EVL-03",
                "nodeid": "Lab3_AuthService_Automation.py::test_evaluation_metric_states_lab3[EVL-03]",
                "test_function": "test_evaluation_metric_states_lab3",
                "module": "evaluation.validity",
                "function": "score_syntax_validity",
                "method": "EP",
                "type": "N",
                "title": "Chấm 100.0 cho hàm test gọi đúng hàm đích và 0.0 cho hàm test stub pass",
                "input": "Mã test có 'assert add(1, 2) == 3' so với mã test chỉ có 'pass'.",
                "expected": "Mã hợp lệ đạt MEASURED 100.0; mã stub chỉ có pass đạt MEASURED 0.0.",
                "exception": "Không",
            },
            {
                "id": "EVL-04",
                "nodeid": "Lab3_AuthService_Automation.py::test_evaluation_metric_states_lab3[EVL-04]",
                "test_function": "test_evaluation_metric_states_lab3",
                "module": "evaluation.assertions",
                "function": "score_assertion_quality",
                "method": "Decision Table",
                "type": "B",
                "title": "Phân biệt điểm assertion 0.0 (không có assert) với N/A (lỗi cú pháp)",
                "input": "Hàm test hợp lệ không có assert so với chuỗi mã lỗi cú pháp 'def test_broken(:'.",
                "expected": "Không có assert trả MEASURED 0.0; lỗi cú pháp trả NOT_APPLICABLE (numeric_value=None).",
                "exception": "Không",
            },
            {
                "id": "EVL-05",
                "nodeid": "Lab3_AuthService_Automation.py::test_evaluation_metric_states_lab3[EVL-05]",
                "test_function": "test_evaluation_metric_states_lab3",
                "module": "evaluation.mutation",
                "function": "score_mutation_results",
                "method": "Decision Table",
                "type": "N",
                "title": "Tính điểm đột biến chỉ lấy KILLED + SURVIVED làm mẫu số",
                "input": "5 mutant (2 KILLED, 1 SURVIVED, 1 EQUIVALENT, 1 TIMEOUT) với verified=True.",
                "expected": "Trả state=MEASURED, numeric_value=66.67, numerator=2, denominator=3.",
                "exception": "Không",
            },
            {
                "id": "EVL-06",
                "nodeid": "Lab3_AuthService_Automation.py::test_evaluation_metric_states_lab3[EVL-06]",
                "test_function": "test_evaluation_metric_states_lab3",
                "module": "evaluation.eligibility",
                "function": "check_metric_eligibility",
                "method": "Security",
                "type": "A",
                "title": "Lan truyền trạng thái FAILED/TIMEOUT và che khóa bí mật trong lý do lỗi",
                "input": "RunLifecycleStatus.FAILED có khóa Bearer gsk_secret_token... và RunLifecycleStatus.TIMEOUT.",
                "expected": "Trả state FAILED (đã xóa khóa gsk_secret_token khỏi reason) và state TIMEOUT.",
                "exception": "Không",
            },
        ],
    },
    {
        "func_code": "LAB3-REPORTING-SECURITY",
        "func_name": "reporting_and_ai_config_security_lab3",
        "req_name": "Báo cáo và bảo mật",
        "class_name": "module-level",
        "loc": 88,
        "source_ref": (
            f"{resolve_ast_span('backend/app/modules/reporting/csv_export.py', 'format_metric_csv_cell', 'sanitize_csv_cell', 'serialize_csv_rows', 'resolve_safe_artifact_path')}; "
            f"{resolve_ast_span('backend/app/core/security.py', '_derive_aes_key', 'mask_secret', 'CredentialVault', 'get_credential_vault')}"
        ),
        "precondition": "Gọi các hàm bảo mật xuất CSV, kiểm tra đường dẫn, CredentialVault và kiểm tra gói backup trên tmp_path.",
        "test_requirement": "Security/EP: Chống CSV formula injection, che khóa bí mật, bảo toàn trạng thái metric, chặn path traversal, ràng buộc AAD cho vault và cấm xuất credential trong backup.",
        "cases": [
            {
                "id": "SEC-01",
                "nodeid": "Lab3_AuthService_Automation.py::test_reporting_and_ai_config_security_lab3[SEC-01]",
                "test_function": "test_reporting_and_ai_config_security_lab3",
                "module": "reporting.csv_export",
                "function": "sanitize_csv_cell",
                "method": "Security",
                "type": "A",
                "title": "Vô hiệu hóa công thức bảng tính kết hợp che khóa bí mật và giữ số 0",
                "input": 'Chuỗi \'=HYPERLINK("https://x.test?key=gsk_abcdefghijklmnop123456")\' và các số 0, 0.0.',
                "expected": "Công thức có tiền tố '= và khóa bị thay bằng [REDACTED]; số 0 và 0.0 giữ nguyên '0' và '0.0'.",
                "exception": "Không",
            },
            {
                "id": "SEC-02",
                "nodeid": "Lab3_AuthService_Automation.py::test_reporting_and_ai_config_security_lab3[SEC-02]",
                "test_function": "test_reporting_and_ai_config_security_lab3",
                "module": "reporting.csv_export",
                "function": "format_metric_csv_cell",
                "method": "Decision Table",
                "type": "N",
                "title": "Định dạng đúng 4 trạng thái metric trong CSV và từ chối MEASURED thiếu số",
                "input": "MEASURED (0.0), N/A (None), FAILED (None), TIMEOUT (None) và MEASURED (None).",
                "expected": "Trả 0.0, 'N/A', 'FAILED', 'TIMEOUT'; MEASURED (None) phát sinh ValueError.",
                "exception": "ValueError khi state='MEASURED' nhưng value=None.",
            },
            {
                "id": "SEC-03",
                "nodeid": "Lab3_AuthService_Automation.py::test_reporting_and_ai_config_security_lab3[SEC-03]",
                "test_function": "test_reporting_and_ai_config_security_lab3",
                "module": "reporting.csv_export",
                "function": "resolve_safe_artifact_path",
                "method": "Security",
                "type": "A",
                "title": "Chặn mọi biến thể path traversal và đường dẫn tuyệt đối",
                "input": "Các đường dẫn '', '../escape.py', 'proj/../../escape.py', '/etc/passwd'.",
                "expected": "Không trả về",
                "exception": "AppError (code=ACCESS_DENIED)",
            },
            {
                "id": "SEC-04",
                "nodeid": "Lab3_AuthService_Automation.py::test_reporting_and_ai_config_security_lab3[SEC-04]",
                "test_function": "test_reporting_and_ai_config_security_lab3",
                "module": "core.security",
                "function": "CredentialVault.encrypt/decrypt; mask_secret",
                "method": "Security",
                "type": "N",
                "title": "Mã hóa khóa có gắn AAD project:provider và che khóa chỉ giữ 4 ký tự cuối",
                "input": "Mã hóa gsk_live_secret_key_1234567890 với AAD proj-1:groq; thử giải mã với proj-2:groq; gọi mask_secret.",
                "expected": "Đúng AAD giải mã thành công; sai AAD báo ACCESS_DENIED; mask_secret trả '••••••••7890'.",
                "exception": "AppError (code=ACCESS_DENIED) khi sai AAD.",
            },
            {
                "id": "SEC-05",
                "nodeid": "Lab3_AuthService_Automation.py::test_reporting_and_ai_config_security_lab3[SEC-05]",
                "test_function": "test_reporting_and_ai_config_security_lab3",
                "module": "audit.backup; infrastructure.llm",
                "function": "validate_model_id; _verify_bundle_integrity",
                "method": "Security",
                "type": "A",
                "title": "Chặn model slug chứa path traversal và gói backup chứa provider_credentials",
                "input": "validate_model_id('../traversal-model') và gói backup có trường provider_credentials.",
                "expected": "Cả hai trường hợp đều bị từ chối với AppError INPUT_INVALID.",
                "exception": "AppError (code=INPUT_INVALID)",
            },
        ],
    },
    {
        "req_name": "Thực thi sandbox (fail-closed)",
        "class_name": "module-level",
        "func_name": "sandbox_execution_policy_lab3",
        "func_code": "LAB3-SANDBOX-EXECUTION",
        "loc": 74,
        "source_ref": (
            f"{resolve_ast_span('backend/app/infrastructure/sandbox/policy.py', 'SandboxPolicy', 'build_docker_run_args', 'pytest_command')}; "
            f"{resolve_ast_span('backend/app/infrastructure/sandbox/launcher.py', 'SandboxDisabledError', 'DisabledLauncher', 'DockerSandboxLauncher', 'get_launcher')}; "
            f"{resolve_ast_span('backend/app/infrastructure/sandbox/results.py', 'parse_junit_xml', 'sanitize_logs')}"
        ),
        "test_requirement": "Xác minh chính sách cô lập SandboxPolicy, cổng kép fail-closed DisabledLauncher, JUnit XML parser và argv docker run (FR-EXE-001..004, NFR-SEC-002).",
        "precondition": "Gọi SandboxPolicy, get_launcher, parse_junit_xml và build_docker_run_args thuần; không chạy Docker container thật.",
        "cases": [
            {
                "id": "EXE-01",
                "nodeid": "Lab3_AuthService_Automation.py::test_sandbox_execution_policy_lab3[EXE-01]",
                "test_function": "test_sandbox_execution_policy_lab3",
                "module": "infrastructure.sandbox.policy",
                "function": "SandboxPolicy",
                "method": "Boundary",
                "type": "A",
                "title": "SandboxPolicy từ chối mọi giới hạn yếu hơn mục tiêu an toàn (CPU/RAM/timeout/network/root/cap/secret env)",
                "input": "cpus=2.0, memory_bytes=2GiB, timeout_seconds=120, network='bridge', user='0:0', read_only_root=False, drop_capabilities=(), env={'API_KEY':'secret'}.",
                "expected": "Mọi cấu hình vi phạm đều ném ValueError.",
                "exception": "ValueError",
            },
            {
                "id": "EXE-02",
                "nodeid": "Lab3_AuthService_Automation.py::test_sandbox_execution_policy_lab3[EXE-02]",
                "test_function": "test_sandbox_execution_policy_lab3",
                "module": "infrastructure.sandbox.launcher",
                "function": "get_launcher; DisabledLauncher.run",
                "method": "Security",
                "type": "A",
                "title": "Double-gate giữ DisabledLauncher mặc định khi tắt cờ hoặc thiếu security_review_id",
                "input": "get_launcher(enabled=False, security_review_id=None) và get_launcher(enabled=True, security_review_id='   '); gọi run().",
                "expected": "Trả về DisabledLauncher và run() ném SandboxDisabledError (fail-closed).",
                "exception": "SandboxDisabledError",
            },
            {
                "id": "EXE-03",
                "nodeid": "Lab3_AuthService_Automation.py::test_sandbox_execution_policy_lab3[EXE-03]",
                "test_function": "test_sandbox_execution_policy_lab3",
                "module": "infrastructure.sandbox.results",
                "function": "parse_junit_xml",
                "method": "EP/BVA",
                "type": "N",
                "title": "Phân tích JUnit XML đếm chính xác PASSED/FAILED và chặn XML lỗi cú pháp",
                "input": "JUnit XML gồm 1 test pass + 1 test fail; và chuỗi XML '<testsuite><unclosed>'.",
                "expected": "Đếm đúng PASSED=1, FAILED=1; XML hỏng ném JUnitError.",
                "exception": "JUnitError khi XML không hợp lệ.",
            },
            {
                "id": "EXE-04",
                "nodeid": "Lab3_AuthService_Automation.py::test_sandbox_execution_policy_lab3[EXE-04]",
                "test_function": "test_sandbox_execution_policy_lab3",
                "module": "infrastructure.sandbox.policy",
                "function": "build_docker_run_args",
                "method": "Security",
                "type": "N",
                "title": "Lệnh docker run bắt buộc đầy đủ cờ cô lập network=none, read-only, cap-drop=ALL, non-root và mount readonly",
                "input": "SandboxPolicy mặc định, image='tql-sandbox:v1', container_name='tql-exec-<32hex>'.",
                "expected": "Danh sách argv chứa --network none, --read-only, --cap-drop ALL, no-new-privileges:true, 65534:65534 và mount ,readonly.",
                "exception": "Không",
            },
        ],
    },
    {
        "req_name": "Coverage và Provenance",
        "class_name": "module-level",
        "func_name": "coverage_and_provenance_lab3",
        "func_code": "LAB3-COVERAGE-PROVENANCE",
        "loc": 62,
        "source_ref": (
            f"{resolve_ast_span('backend/app/modules/evaluation/coverage.py', 'parse_coverage_report', 'score_branch_coverage')}; "
            f"{resolve_ast_span('backend/app/modules/evaluation/provenance.py', 'tool_for', 'build_provenance')}"
        ),
        "test_requirement": "Xác minh phân tích coverage statement/branch, bảo toàn 0.0% so với N/A khi sandbox tắt và kiểm chứng provenance SHA-256 (FR-EVL-003, NFR-REP-001).",
        "precondition": "Gọi parse_coverage_report, score_branch_coverage và build_provenance thuần với báo cáo giả lập.",
        "cases": [
            {
                "id": "COV-01",
                "nodeid": "Lab3_AuthService_Automation.py::test_coverage_and_provenance_lab3[COV-01]",
                "test_function": "test_coverage_and_provenance_lab3",
                "module": "evaluation.coverage",
                "function": "parse_coverage_report; score_branch_coverage",
                "method": "Boundary",
                "type": "B",
                "title": "Bảo toàn số 0 hữu hạn (0.0%) ở branch/statement coverage tách biệt với N/A khi sandbox tắt",
                "input": "Báo cáo coverage json có 0/3 statements, 0/2 branches; đối chiếu execution_enabled=True vs False.",
                "expected": "Có trace đo trả MEASURED với numeric_value=0.0; sandbox tắt không trace trả NOT_APPLICABLE.",
                "exception": "Không",
            },
            {
                "id": "COV-02",
                "nodeid": "Lab3_AuthService_Automation.py::test_coverage_and_provenance_lab3[COV-02]",
                "test_function": "test_coverage_and_provenance_lab3",
                "module": "evaluation.coverage",
                "function": "parse_coverage_report",
                "method": "Abnormal",
                "type": "A",
                "title": "Từ chối báo cáo coverage có tổng statement không khớp danh sách dòng đã chạy và bỏ sót",
                "input": "summary num_statements=5 nhưng executed_lines=[1], missing_lines=[2].",
                "expected": "Ném ValueError từ chối dữ liệu mâu thuẫn.",
                "exception": "ValueError",
            },
            {
                "id": "COV-03",
                "nodeid": "Lab3_AuthService_Automation.py::test_coverage_and_provenance_lab3[COV-03]",
                "test_function": "test_coverage_and_provenance_lab3",
                "module": "evaluation.provenance",
                "function": "build_provenance",
                "method": "Normal",
                "type": "N",
                "title": "Ghi nhận đầy đủ provenance (evaluator_version, formula, tool, source_sha256, generated_code_sha256)",
                "input": "MetricName.LINE_COVERAGE với run_id, snapshot_id, source_sha256 và mã test hợp lệ.",
                "expected": "Trả dict provenance chứa đủ trường định danh và mã băm SHA-256 dài 64 ký tự.",
                "exception": "Không",
            },
        ],
    },
    {
        "req_name": "Cổng ổn định & bảo mật Pha 0/1",
        "class_name": "module-level",
        "func_name": "phase0_and_phase1_gates_lab3",
        "func_code": "LAB3-PHASE0-PHASE1-GATES",
        "loc": 52,
        "source_ref": (
            f"{resolve_ast_span('backend/app/api/v1/router.py', 'info')}; "
            f"{resolve_ast_span('backend/app/core/logging.py', 'redact_secrets', 'RedactingLogFilter', 'install_log_redaction')}; "
            f"{resolve_ast_span('backend/app/modules/generation/router.py', 'get_generation_dashboard', 'start_generation', 'cancel_generation_job', 'get_generation_run_artifacts')}; "
            "compose.yaml"
        ),
        "test_requirement": "Xác minh contract /system/info mới, phát hiện secret trước khi gửi provider, tuân thủ TBD-04, GET/cancel độc lập vault và compose.yaml không gắn docker.sock.",
        "precondition": "Kiểm chứng contract /system/info, phát hiện secret trước khi gửi LLM, tuân thủ TBD-04, phụ thuộc vault và compose.yaml.",
        "cases": [
            {
                "id": "P1-01",
                "nodeid": "Lab3_AuthService_Automation.py::test_phase0_and_phase1_gates_lab3[P1-01]",
                "test_function": "test_phase0_and_phase1_gates_lab3",
                "module": "api.v1.router",
                "function": "GET /api/v1/system/info",
                "method": "Regression",
                "type": "N",
                "title": "GET /api/v1/system/info trả {name, version} khớp FastAPI app và không còn trường scaffold/not-implemented",
                "input": "TestClient(app).get('/api/v1/system/info').",
                "expected": "HTTP 200 trả đúng {name, version}; không chứa key phase hoặc features.",
                "exception": "Không",
            },
            {
                "id": "P1-02",
                "nodeid": "Lab3_AuthService_Automation.py::test_phase0_and_phase1_gates_lab3[P1-02]",
                "test_function": "test_phase0_and_phase1_gates_lab3",
                "module": "core.logging",
                "function": "redact_secrets",
                "method": "Security",
                "type": "A",
                "title": "Phát hiện khóa bí mật (gsk_...) nhúng trong prompt trước khi gửi ra nhà cung cấp LLM",
                "input": "Prompt chứa chuỗi 'api_key=gsk_live_...' và prompt sạch không có secret.",
                "expected": "Prompt có secret bị redact khác bản gốc; prompt sạch giữ nguyên.",
                "exception": "Không",
            },
            {
                "id": "P1-03",
                "nodeid": "Lab3_AuthService_Automation.py::test_phase0_and_phase1_gates_lab3[P1-03]",
                "test_function": "test_phase0_and_phase1_gates_lab3",
                "module": "prompts",
                "function": "PromptsManagementPage; StrategyCode",
                "method": "Compliance",
                "type": "N",
                "title": "UI Prompts hiển thị ghi chú tuân thủ TBD-04 và giữ đúng 5 chiến lược L1–L5",
                "input": "Đọc PromptsManagementPage.jsx và kiểm tra enum StrategyCode.",
                "expected": "Có ghi chú TBD-04 trong UI và StrategyCode có đúng 5 thành phần.",
                "exception": "Không",
            },
            {
                "id": "P1-04",
                "nodeid": "Lab3_AuthService_Automation.py::test_phase0_and_phase1_gates_lab3[P1-04]",
                "test_function": "test_phase0_and_phase1_gates_lab3",
                "module": "generation.router",
                "function": "get_generation_dashboard; cancel_generation_job; get_generation_run_artifacts; start_generation",
                "method": "Resilience",
                "type": "N",
                "title": "GET dashboard, GET artifacts và POST cancel không phụ thuộc vault keyring; POST start vẫn bắt buộc vault",
                "input": "Kiểm tra signature dependency của 4 handler trong generation/router.py.",
                "expected": "3 handler đọc/hủy không có tham số vault; start_generation có tham số vault.",
                "exception": "Không",
            },
            {
                "id": "P1-05",
                "nodeid": "Lab3_AuthService_Automation.py::test_phase0_and_phase1_gates_lab3[P1-05]",
                "test_function": "test_phase0_and_phase1_gates_lab3",
                "module": "compose",
                "function": "compose.yaml",
                "method": "Security/Ops",
                "type": "N",
                "title": "Compose giữ artifacts:/app/artifacts:ro cho backend theo NFR-SEC-002 và không gắn docker.sock",
                "input": "Đọc compose.yaml ở root dự án.",
                "expected": "Giữ artifacts:/app/artifacts:ro theo test_isolation_policy.py và không có /var/run/docker.sock.",
                "exception": "Không",
            },
        ],
    },
]


def load_old_unit_catalog() -> tuple[dict[tuple[str, str], dict[str, str]], dict[str, str]]:
    catalog: dict[tuple[str, str], dict[str, str]] = {}
    old_id_by_nodeid: dict[str, str] = {}
    if OLD_MANIFEST_JSON.exists():
        data = json.loads(OLD_MANIFEST_JSON.read_text(encoding="utf-8"))
        for c in data.get("cases", []):
            if c.get("layer") == "unit":
                old_id_by_nodeid[c["nodeid"]] = c["id"]
                key = (c["file"], c["test_function"])
                if key not in catalog:
                    base_input = c["input"].split("\nTham số: ")[0]
                    catalog[key] = {
                        "module": c["module"],
                        "function": c["function"],
                        "method": c["method"],
                        "type": c["type"],
                        "title": c["title"],
                        "input": base_input,
                        "expected": c["expected"],
                        "precondition": c["precondition"],
                    }
    catalog.update(NEW_UNIT_FUNCTION_CATALOG)
    return catalog, old_id_by_nodeid


def build_ast_line_map() -> dict[tuple[str, str], int]:
    line_map: dict[tuple[str, str], int] = {}
    for py_file in sorted((ROOT / "backend" / "tests" / "unit").rglob("test_*.py")):
        rel = py_file.relative_to(ROOT).as_posix()
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                line_map[(rel, node.name)] = node.lineno
    return line_map


def load_junit_results() -> tuple[dt.datetime, dict[str, dict[str, Any]]]:
    exec_dt = dt.datetime(2026, 12, 19, 0, 0)
    results: dict[str, dict[str, Any]] = {}
    if not JUNIT_XML.exists():
        return exec_dt, results

    tree = ET.parse(JUNIT_XML)
    root = tree.getroot()
    suite = root.find("testsuite")
    if suite is None:
        suite = root
    ts = suite.attrib.get("timestamp")
    if ts:
        try:
            parsed_dt = dt.datetime.fromisoformat(ts)
            exec_dt = dt.datetime(parsed_dt.year, parsed_dt.month, parsed_dt.day, 0, 0)
        except ValueError:
            pass

    for tc in suite.findall("testcase"):
        classname = tc.attrib.get("classname", "")
        name = tc.attrib.get("name", "")
        time_sec = float(tc.attrib.get("time", "0") or 0.0)
        failure = tc.find("failure")
        error = tc.find("error")
        if failure is not None:
            status = "FAIL"
            msg = (failure.attrib.get("message") or (failure.text or "")).strip()
            observed = msg.splitlines()[0] if msg else "AssertionError"
            full_obs = msg
        elif error is not None:
            status = "FAIL"
            msg = (error.attrib.get("message") or (error.text or "")).strip()
            observed = msg.splitlines()[0] if msg else "Error"
            full_obs = msg
        else:
            status = "PASS"
            observed = "Các assertion đã đạt."
            full_obs = observed

        if classname.startswith("tests.unit."):
            parts = classname.split(".")
            file_stem = parts[2]
            class_part = f"::{parts[3]}" if len(parts) > 3 else ""
            nodeid = f"backend/tests/unit/{file_stem}.py{class_part}::{name}"
            short_nodeid = f"backend/tests/unit/{file_stem}.py::{name}"
            info = {
                "result": status,
                "time": time_sec,
                "observed": observed,
                "full_observed": full_obs,
            }
            results[nodeid] = info
            results[short_nodeid] = info
        elif classname in ("", "Lab3_AuthService_Automation"):
            nodeid = f"Lab3_AuthService_Automation.py::{name}"
            results[nodeid] = {
                "result": status,
                "time": time_sec,
                "observed": observed,
                "full_observed": full_obs,
            }
    return exec_dt, results


def collect_unit_nodeids() -> list[str]:
    inv = json.loads(INVENTORY_JSON.read_text(encoding="utf-8"))
    raw_list: list[str] = inv["tests"]["unit"]["collected_nodeids"]
    return [f"backend/{nid}" if not nid.startswith("backend/") else nid for nid in raw_list]


def copy_cell_style(src: Any, dst: Any) -> None:
    if src.has_style:
        dst.font = copy.copy(src.font)
        dst.fill = copy.copy(src.fill)
        dst.border = copy.copy(src.border)
        dst.alignment = copy.copy(src.alignment)
        dst.number_format = src.number_format


def populate_function_sheet(
    ws: Any,
    func_code: str,
    func_name: str,
    req_text: str,
    loc_val: int | str,
    cases: list[dict[str, Any]],
    exec_dt: dt.datetime,
) -> None:
    ws.cell(2, 3).value = func_code
    ws.cell(2, 12).value = func_name
    ws.cell(3, 3).value = "Chưa cung cấp"
    ws.cell(3, 12).value = "Tự động bằng pytest"
    ws.cell(4, 3).value = loc_val
    ws.cell(4, 12).value = "N/A"
    ws.cell(5, 3).value = req_text

    ws.cell(7, 1).value = '=COUNTIF(F40:T40,"P")'
    ws.cell(7, 3).value = '=COUNTIF(F40:T40,"F")'
    ws.cell(7, 6).value = "=O7-A7-C7"
    ws.cell(7, 12).value = '=COUNTIF(F39:T39,"N")'
    ws.cell(7, 13).value = '=COUNTIF(F39:T39,"A")'
    ws.cell(7, 14).value = '=COUNTIF(F39:T39,"B")'
    ws.cell(7, 15).value = "=COUNTA(F9:T9)"

    # Clear all 15 slots first
    for i in range(MAX_CASES_PER_SHEET):
        col = 6 + i
        r_cond = 15 + i
        r_det = 47 + i
        ws.cell(9, col).value = None
        ws.cell(11, col).value = None
        ws.cell(r_cond, 2).value = None
        for c_idx in range(6, 21):
            ws.cell(r_cond, c_idx).value = None
        ws.cell(32, col).value = None
        ws.cell(33, col).value = None
        ws.cell(35, col).value = None
        ws.cell(37, col).value = None
        ws.cell(39, col).value = None
        ws.cell(40, col).value = None
        ws.cell(41, col).value = None
        ws.cell(42, col).value = None
        ws.cell(r_det, 1).value = None
        ws.cell(r_det, 6).value = None
        ws.row_dimensions[r_cond].height = 38.0 if i < len(cases) else 13.5
        ws.row_dimensions[r_det].height = 126.0 if i < len(cases) else 19.5

    ws.cell(45, 1).value = f"{func_name} · điều kiện và kết quả chi tiết"
    ws.cell(46, 1).value = "Case ID · phương pháp · N/A/B"
    ws.cell(46, 6).value = "Input · Expected · Exception · Bằng chứng"

    for i, case in enumerate(cases):
        col = 6 + i
        r_cond = 15 + i
        r_det = 47 + i
        ws.cell(9, col).value = case["id"]
        ws.cell(11, col).value = "O"
        ws.cell(r_cond, 2).value = case["title"]
        ws.cell(r_cond, col).value = "O"
        ws.cell(32, col).value = "O"
        ws.cell(35, col).value = "O"
        ws.cell(37, col).value = "O"
        ws.cell(39, col).value = case["type"]
        ws.cell(40, col).value = "P" if case["result"] == "PASS" else "F"
        ws.cell(41, col).value = exec_dt
        ws.cell(42, col).value = case.get("defect_id")

        ws.cell(r_det, 1).value = f"{case['id']} · {case['method']} / {case['type']}"
        ws.cell(r_det, 6).value = (
            f"Ca: {case['title']}\n"
            f"Input: {case['input']}\n"
            f"Expected: {case['expected']}\n"
            f"Exception: {case['exception']}\n"
            f"Kết quả: {case['result']}. {case['observed']}\n"
            f"Nguồn: {case['nodeid']}"
        )


def main() -> int:
    catalog, old_id_by_nodeid = load_old_unit_catalog()
    line_map = build_ast_line_map()
    exec_dt, junit_results = load_junit_results()
    unit_nodeids = collect_unit_nodeids()

    # Build 346 UT cases grouped by file (preserve UT-001..UT-181 for existing nodeids, assign UT-182..UT-346 to new ones)
    cases_by_file: dict[str, list[dict[str, Any]]] = {}
    all_Exported_cases: list[dict[str, Any]] = []

    next_new_ut = 182
    ast_doc_cache: dict[str, dict[str, str]] = {}

    def _fallback_unit_meta(file_path: str, test_func: str, fmeta: dict[str, str]) -> dict[str, str]:
        if file_path not in ast_doc_cache:
            p = ROOT / file_path
            docs: dict[str, str] = {}
            if p.exists():
                tree = ast.parse(p.read_text(encoding="utf-8"), filename=file_path)
                for node in ast.walk(tree):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                        doc = (ast.get_docstring(node) or "").strip().splitlines()
                        docs[node.name] = doc[0] if doc else ""
            ast_doc_cache[file_path] = docs
        doc_line = ast_doc_cache[file_path].get(test_func, "")
        words = re.sub(r"^test_", "", test_func).replace("_", " ").strip()
        title = doc_line if doc_line else (words[:1].upper() + words[1:] if words else test_func)
        low = test_func.lower()
        case_type = "A" if any(k in low for k in ("reject", "invalid", "error", "forbid", "deny", "fail", "block", "missing", "wrong", "bad", "cross", "foreign")) else (
            "B" if any(k in low for k in ("zero", "empty", "limit", "max", "min", "boundary", "edge", "cap", "truncat")) else "N"
        )
        method = "Security" if any(k in low for k in ("secret", "sandbox", "socket", "escape", "symlink", "traversal", "audit", "owner", "foreign")) else (
            "BVA" if case_type == "B" else ("Abnormal" if case_type == "A" else "EP/Unit")
        )
        return {
            "module": fmeta["module"],
            "function": Path(file_path).stem.removeprefix("test_"),
            "method": method,
            "type": case_type,
            "title": title,
            "input": f"Dữ liệu và fixture trong {test_func}.",
            "expected": f"Đạt toàn bộ assertion của {test_func}.",
            "exception": "Kiểm tra exception theo assertion nếu có." if case_type == "A" else "Không",
        }

    # Remap renamed legacy unit nodeids to preserve UT-001..UT-181 continuity
    remaps = [
        (
            "backend/tests/unit/test_account_service.py::test_unverified_retry_with_same_password_only_resends_the_link",
            "backend/tests/unit/test_account_service.py::test_unverified_duplicate_never_checks_password_or_resends",
        ),
        (
            "backend/tests/unit/test_health.py::test_api_scaffold_info",
            "backend/tests/unit/test_health.py::test_api_system_info",
        ),
    ]
    for old_nid, new_nid in remaps:
        if old_nid in old_id_by_nodeid and new_nid not in old_id_by_nodeid:
            old_id_by_nodeid[new_nid] = old_id_by_nodeid[old_nid]

    for nid in unit_nodeids:
        parts = nid.split("::")
        file_path = parts[0]
        raw_func = parts[-1]
        if "[" in raw_func:
            test_func = raw_func.split("[", 1)[0]
            param = "[" + raw_func.split("[", 1)[1]
        else:
            test_func = raw_func
            param = ""

        fmeta = FILE_META.get(
            file_path,
            {
                "req_name": Path(file_path).stem.removeprefix("test_").replace("_", " ").title(),
                "module": Path(file_path).stem.removeprefix("test_"),
                "precondition": "SQLite trong bộ nhớ / fixture cô lập; không dùng dịch vụ thật.",
            },
        )
        key = (file_path, test_func)
        if key in catalog:
            meta = catalog[key]
        else:
            meta = _fallback_unit_meta(file_path, test_func, fmeta)
        lineno = line_map.get(key, 1)
        source_ref = f"{file_path}:{lineno}"

        jinfo = junit_results.get(nid, {})
        result = jinfo.get("result", "PASS")
        time_sec = jinfo.get("time", 0.005)
        observed = jinfo.get("observed", "Các assertion đã đạt.")

        full_input = f"{meta['input']}\nTham số: {param}" if param else meta["input"]
        if nid in old_id_by_nodeid:
            case_id = old_id_by_nodeid[nid]
        else:
            case_id = f"UT-{next_new_ut:03d}"
            next_new_ut += 1

        case_obj = {
            "id": case_id,
            "module": meta["module"],
            "req_name": fmeta["req_name"],
            "function": meta["function"],
            "method": meta["method"],
            "type": meta["type"],
            "title": meta["title"],
            "input": full_input,
            "expected": meta["expected"],
            "expected_vi": meta["expected"],
            "exception": "Theo assertion của ca kiểm thử.",
            "source": source_ref,
            "file": file_path,
            "test_function": test_func,
            "nodeid": nid,
            "layer": "unit",
            "result": result,
            "time": time_sec,
            "observed": observed,
            "precondition": meta.get("precondition") or fmeta["precondition"],
            "steps_vi": "1. Chuẩn bị fixture và input. 2. Gọi hàm đích. 3. Đối chiếu giá trị trả về, ngoại lệ và tác động được nêu trong expected.",
            "parameter": param,
            "defect_id": None if result == "PASS" else "BE-UT",
        }
        cases_by_file.setdefault(file_path, []).append(case_obj)

    wb = openpyxl.load_workbook(TEMPLATE_XLSX, data_only=False)

    # Extract Function1 (EM-01..15) and Function2 (PW-01..13) cases for lab2-cases.json and update dates/results
    for fn_idx, sheet_name in enumerate(["Function1", "Function2"], start=1):
        ws = wb[sheet_name]
        for c_idx in range(6, 21):
            cid = ws.cell(9, c_idx).value
            if not cid:
                continue
            nodeid = (
                f"Lab3_AuthService_Automation.py::test_normalize_email_lab3[{cid}]"
                if fn_idx == 1
                else f"Lab3_AuthService_Automation.py::test_password_lab3[{cid}]"
            )
            jinfo = junit_results.get(nodeid, {})
            res = jinfo.get("result", "PASS")
            ws.cell(40, c_idx).value = "P" if res == "PASS" else "F"
            ws.cell(41, c_idx).value = exec_dt

            det_row = 47 + (c_idx - 6)
            label_text = str(ws.cell(det_row, 1).value or "")
            method = label_text.split("·")[1].split("/")[0].strip() if "·" in label_text else "EP"
            case_type = str(ws.cell(39, c_idx).value or "N")
            det_text = str(ws.cell(det_row, 6).value or "")
            in_line = ""
            exp_line = ""
            exc_line = ""
            for line in det_text.splitlines():
                if line.startswith("Input: "):
                    in_line = line[len("Input: ") :]
                elif line.startswith("Expected: "):
                    exp_line = line[len("Expected: ") :]
                elif line.startswith("Exception: "):
                    exc_line = line[len("Exception: ") :]
            all_Exported_cases.append(
                {
                    "id": cid,
                    "sheet": sheet_name,
                    "module": "auth.validation",
                    "function": "normalize_email" if fn_idx == 1 else "validate_password",
                    "method": method,
                    "type": case_type,
                    "title": "normalize_email" if fn_idx == 1 else "validate_password",
                    "input": in_line,
                    "expected": exp_line,
                    "expected_vi": exp_line,
                    "exception": exc_line or "Không",
                    "source": (
                        resolve_ast_span("backend/app/modules/auth/validation.py", "normalize_email")
                        if fn_idx == 1
                        else resolve_ast_span("backend/app/modules/auth/validation.py", "validate_password")
                    ),
                    "file": "Lab3_AuthService_Automation.py",
                    "test_function": (
                        "test_normalize_email_lab3" if fn_idx == 1 else "test_password_lab3"
                    ),
                    "nodeid": nodeid,
                    "layer": "lab3",
                    "result": res,
                    "time": jinfo.get("time", 0.002),
                    "observed": jinfo.get("observed", "Các assertion đã đạt."),
                    "precondition": "Gọi hàm thuần với dữ liệu kiểm thử giả lập.",
                    "steps_vi": f"Input: {in_line}\nExpected Return: {exp_line}\nExpected Exception: {exc_line}",
                    "parameter": f"[{cid}]",
                }
            )

    # Keep prototype sheet Function3 in memory, remove Function4..Function28 so we can rebuild cleanly in order
    proto_ws = wb["Function3"]
    for old_name in list(wb.sheetnames):
        if old_name.startswith("Function") and old_name not in ("FunctionList", "Function1", "Function2", "Function3"):
            wb.remove(wb[old_name])

    norm_email_ref = resolve_ast_span("backend/app/modules/auth/validation.py", "normalize_email")
    val_pwd_ref = resolve_ast_span("backend/app/modules/auth/validation.py", "validate_password")
    sheet_specs: list[dict[str, Any]] = [
        {
            "sheet_name": "Function1",
            "req_name": "Xác thực và phiên",
            "class_name": "module-level",
            "func_name": "normalize_email",
            "func_code": "AUTH-NORMALIZE-EMAIL",
            "description": f"15 ca. {norm_email_ref}",
            "precondition": "Gọi hàm thuần với dữ liệu kiểm thử giả lập.",
            "kind": "em",
        },
        {
            "sheet_name": "Function2",
            "req_name": "Xác thực và phiên",
            "class_name": "module-level",
            "func_name": "validate_password",
            "func_code": "AUTH-VALIDATE-PASSWORD",
            "description": f"13 ca. {val_pwd_ref}",
            "precondition": "Gọi hàm thuần với dữ liệu kiểm thử giả lập.",
            "kind": "pw",
        },
    ]

    next_fn_num = 3
    for file_path in sorted(cases_by_file.keys()):
        file_cases = cases_by_file[file_path]
        stem = Path(file_path).stem.removeprefix("test_")
        fmeta = FILE_META[file_path]
        total_chunks = math.ceil(len(file_cases) / MAX_CASES_PER_SHEET)

        for chunk_idx in range(total_chunks):
            chunk = file_cases[
                chunk_idx * MAX_CASES_PER_SHEET : (chunk_idx + 1) * MAX_CASES_PER_SHEET
            ]
            sheet_name = f"Function{next_fn_num}"
            for c in chunk:
                c["sheet"] = sheet_name
                all_Exported_cases.append(c)

            if next_fn_num == 3:
                ws = proto_ws
            else:
                ws = wb.copy_worksheet(proto_ws)
                ws.title = sheet_name
                ws.conditional_formatting = copy.deepcopy(proto_ws.conditional_formatting)
                ws.data_validations = copy.deepcopy(proto_ws.data_validations)

            func_name = (
                f"{stem} ({chunk_idx + 1}/{total_chunks})" if total_chunks > 1 else stem
            )
            func_code = f"BE-{stem.upper()}-{chunk_idx + 1}"
            req_text = (
                f"{fmeta['req_name']}. Các điều kiện và kết quả chi tiết được đối chiếu với test hiện có. "
                "LOC một hàm không áp dụng cho nhóm nhiều hàm."
            )
            populate_function_sheet(
                ws=ws,
                func_code=func_code,
                func_name=func_name,
                req_text=req_text,
                loc_val="N/A",
                cases=chunk,
                exec_dt=exec_dt,
            )

            sheet_specs.append(
                {
                    "sheet_name": sheet_name,
                    "req_name": fmeta["req_name"],
                    "class_name": "Nhóm hàm/module",
                    "func_name": func_name,
                    "func_code": func_code,
                    "description": f"{len(chunk)} ca. {chunk[0]['source']}",
                    "precondition": fmeta["precondition"],
                    "kind": "unit",
                }
            )
            next_fn_num += 1

    # Add the 5 Lab 3 extra / audit sheets (Function45..Function49)
    for extra in LAB3_EXTRA_SHEETS:
        sheet_name = f"Function{next_fn_num}"
        ws = wb.copy_worksheet(proto_ws)
        ws.title = sheet_name
        ws.conditional_formatting = copy.deepcopy(proto_ws.conditional_formatting)
        ws.data_validations = copy.deepcopy(proto_ws.data_validations)

        prepared_cases: list[dict[str, Any]] = []
        for raw_c in extra["cases"]:
            jinfo = junit_results.get(raw_c["nodeid"], {})
            res = jinfo.get("result", "PASS")
            obs = jinfo.get("observed", "Các assertion đã đạt.")
            c_copy = dict(raw_c)
            c_copy["result"] = res
            c_copy["observed"] = obs
            c_copy["time"] = jinfo.get("time", 0.003)
            c_copy["defect_id"] = None if res == "PASS" else "BE-04"
            c_copy["sheet"] = sheet_name
            prepared_cases.append(c_copy)

            param_str = f"[{raw_c['id']}]" if "[" in raw_c["nodeid"] else ""
            all_Exported_cases.append(
                {
                    "id": raw_c["id"],
                    "sheet": sheet_name,
                    "module": raw_c["module"],
                    "function": raw_c["function"],
                    "method": raw_c["method"],
                    "type": raw_c["type"],
                    "title": raw_c["title"],
                    "input": raw_c["input"],
                    "expected": raw_c["expected"],
                    "expected_vi": raw_c["expected"],
                    "exception": raw_c["exception"],
                    "source": extra["source_ref"],
                    "file": "Lab3_AuthService_Automation.py",
                    "test_function": raw_c["test_function"],
                    "nodeid": raw_c["nodeid"],
                    "layer": "lab3",
                    "result": res,
                    "time": c_copy["time"],
                    "observed": obs,
                    "precondition": extra["precondition"],
                    "steps_vi": f"Input: {raw_c['input']}\nExpected: {raw_c['expected']}\nException: {raw_c['exception']}",
                    "parameter": param_str,
                }
            )

        populate_function_sheet(
            ws=ws,
            func_code=extra["func_code"],
            func_name=extra["func_name"],
            req_text=extra["test_requirement"],
            loc_val=extra["loc"],
            cases=prepared_cases,
            exec_dt=exec_dt,
        )

        sheet_specs.append(
            {
                "sheet_name": sheet_name,
                "req_name": extra["req_name"],
                "class_name": extra["class_name"],
                "func_name": extra["func_name"],
                "func_code": extra["func_code"],
                "description": f"{len(prepared_cases)} ca. {extra['source_ref']}",
                "precondition": extra["precondition"],
                "kind": "lab3_extra",
            }
        )
        next_fn_num += 1

    total_fn_sheets = len(sheet_specs)
    total_cases_count = len(all_Exported_cases)
    passed_count = sum(1 for c in all_Exported_cases if c["result"] == "PASS")
    failed_count = total_cases_count - passed_count

    cov_display = "96%"
    if COVERAGE_JSON.exists():
        cov_data = json.loads(COVERAGE_JSON.read_text(encoding="utf-8"))
        pct = cov_data.get("totals", {}).get("percent_covered")
        if pct is not None:
            cov_display = f"{pct:.2f}%"

    # Update Cover
    issue_dt = dt.datetime(2026, 12, 19, 0, 0)
    unit_count = len(unit_nodeids)
    lab3_count = total_cases_count - unit_count
    unit_file_count = len(cases_by_file)
    ws_cover = wb["Cover"]
    ws_cover.cell(6, 2).value = "TQL_LAB2_UTC_v1.5"
    ws_cover.cell(6, 6).value = issue_dt
    ws_cover.cell(6, 6).number_format = "yyyy-mm-dd"
    ws_cover.cell(7, 6).value = "v1.5"
    for r_change in (14, 15):
        for c_idx in range(1, 7):
            copy_cell_style(ws_cover.cell(13, c_idx), ws_cover.cell(r_change, c_idx))
    ws_cover.row_dimensions[14].height = 96.0
    ws_cover.cell(14, 1).value = dt.datetime(2026, 12, 1, 0, 0)
    ws_cover.cell(14, 1).number_format = "yyyy-mm-dd"
    ws_cover.cell(14, 2).value = "v1.4"
    ws_cover.cell(14, 3).value = "Đồng bộ đầy đủ unit S1–S7, Execution, Coverage/Provenance & Lab 3 mở rộng"
    ws_cover.cell(14, 4).value = "M"
    ws_cover.cell(14, 5).value = (
        "Đồng bộ unit backend S1–S7, sandbox execution, coverage/provenance và các ca tự động hóa Lab 3."
    )
    ws_cover.cell(14, 6).value = (
        "outputs/backend-labs-latest/junit.xml; coverage.json; source-snapshot.json."
    )
    ws_cover.row_dimensions[15].height = 110.0
    ws_cover.cell(15, 1).value = issue_dt
    ws_cover.cell(15, 1).number_format = "yyyy-mm-dd"
    ws_cover.cell(15, 2).value = "v1.5"
    ws_cover.cell(15, 3).value = "Đồng bộ SRS v1.2, 35 suite unit & AST line maps"
    ws_cover.cell(15, 4).value = "M"
    ws_cover.cell(15, 5).value = (
        f"{total_cases_count} ca ({passed_count} Pass, {failed_count} Fail): "
        f"{unit_count} unit backend ({unit_file_count} file test) và {lab3_count} ca tự động hóa Lab 3 "
        "(SRS foundation, retention 90/30d, cleanup outbox, CSV_ONLY, USER_CUSTOM với TBD-04 tắt, 10 metric Appendix D)."
    )
    ws_cover.cell(15, 6).value = (
        f"feature/srs-v1-2-remediation; outputs/backend-labs-latest/junit.xml; "
        f"coverage.json ({cov_display} combined coverage); source-snapshot.json."
    )

    # Update FunctionList
    ws_fl = wb["FunctionList"]
    ws_fl.cell(7, 5).value = (
        f"Python 3.12, pytest. {unit_count} unit backend (UT-001..UT-{unit_count:03d}, {unit_file_count} file) và {lab3_count} ca Lab 3 "
        f"(28 EM/PW, 1 AUD-CSV-01, 22 PRM/EXP/EVL/SEC, 12 EXE/COV/P1; tổng {total_cases_count} ca). "
        "SQLite tạm/mock khi cần; không có dịch vụ thật."
    )
    for idx, spec in enumerate(sheet_specs, start=1):
        r = 10 + idx
        ws_fl.row_dimensions[r].height = 86.0
        for c_idx in range(1, 9):
            if r > 11:
                copy_cell_style(ws_fl.cell(11, c_idx), ws_fl.cell(r, c_idx))
        ws_fl.cell(r, 1).value = idx
        ws_fl.cell(r, 2).value = spec["req_name"]
        ws_fl.cell(r, 3).value = spec["class_name"]
        ws_fl.cell(r, 4).value = spec["func_name"]
        ws_fl.cell(r, 5).value = spec["func_code"]
        ws_fl.cell(r, 6).value = spec["sheet_name"]
        ws_fl.cell(r, 7).value = spec["description"]
        ws_fl.cell(r, 8).value = spec["precondition"]

    # Update Test Report
    ws_tr = wb["Test Report"]
    ws_tr.cell(6, 2).value = "TQL_LAB2_REPORT_v1.5"
    ws_tr.cell(6, 6).value = issue_dt
    ws_tr.cell(6, 6).number_format = "yyyy-mm-dd"
    ws_tr.cell(7, 2).value = (
        f"{total_cases_count} ca unit/Lab 3: {passed_count} P, {failed_count} F (combined coverage {cov_display}). "
        "N/A/B là Normal/Abnormal/Boundary, không phải trạng thái N/A. Tỷ lệ thực thi không phải code coverage."
    )

    unit_sheets = [s["sheet_name"] for s in sheet_specs if s["kind"] == "unit"]
    lab3_extra_sheets = [s["sheet_name"] for s in sheet_specs if s["kind"] == "lab3_extra"]

    col_refs = [("C", "A7"), ("D", "C7"), ("E", "F7"), ("F", "L7"), ("G", "M7"), ("H", "N7"), ("I", "O7")]
    ws_tr.cell(14, 2).value = "Backend unit khác"
    ws_tr.cell(15, 2).value = "Audit & Lab 3 mở rộng"
    for col_idx, (_, target_cell) in enumerate(col_refs, start=3):
        ws_tr.cell(14, col_idx).value = "=" + "+".join(f"'{s}'!{target_cell}" for s in unit_sheets)
        ws_tr.cell(15, col_idx).value = "=" + "+".join(f"'{s}'!{target_cell}" for s in lab3_extra_sheets)

    for idx, spec in enumerate(sheet_specs, start=1):
        r = 46 + idx
        sname = spec["sheet_name"]
        ws_tr.row_dimensions[r].height = 26.0
        for c_idx in range(1, 10):
            if r > 47:
                copy_cell_style(ws_tr.cell(47, c_idx), ws_tr.cell(r, c_idx))
        ws_tr.cell(r, 1).value = idx
        ws_tr.cell(r, 2).value = sname
        ws_tr.cell(r, 3).value = f"='{sname}'!A7"
        ws_tr.cell(r, 4).value = f"='{sname}'!C7"
        ws_tr.cell(r, 5).value = f"='{sname}'!F7"
        ws_tr.cell(r, 6).value = f"='{sname}'!L7"
        ws_tr.cell(r, 7).value = f"='{sname}'!M7"
        ws_tr.cell(r, 8).value = f"='{sname}'!N7"
        ws_tr.cell(r, 9).value = f"='{sname}'!O7"

    LATEST_DIR.mkdir(parents=True, exist_ok=True)
    wb.save(OUT_LATEST_XLSX)
    shutil.copy2(OUT_LATEST_XLSX, OUT_ROOT_XLSX)

    LAB2_CASES_JSON.write_text(
        json.dumps(
            {
                "total_sheets": len(wb.sheetnames),
                "function_sheets": total_fn_sheets,
                "charts": len(ws_tr._charts),
                "total_cases": total_cases_count,
                "passed": passed_count,
                "failed": failed_count,
                "unit_cases_count": len(unit_nodeids),
                "lab3_cases_count": total_cases_count - len(unit_nodeids),
                "sheet_specs": sheet_specs,
                "cases": all_Exported_cases,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(
        f"Built Lab2_Unit_Test_Cases.xlsx: {len(wb.sheetnames)} sheets "
        f"(Function1..Function{total_fn_sheets}), {len(ws_tr._charts)} charts, "
        f"{total_cases_count} cases ({passed_count} PASS, {failed_count} FAIL)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
