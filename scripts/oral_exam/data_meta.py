"""Thông tin chung và bảng tra nhanh cho cẩm nang vấn đáp SE113."""

GUIDE_META: dict = {
    "title": "Cẩm nang Ôn tập Vấn đáp Cuối kỳ — SE113 (Kiểm thử phần mềm)",
    "subtitle": "Áp dụng toàn diện vào dự án thực tế: LLM Test Quality Lab (SRS v1.2)",
    "course": "SE113.R11 & SE113.R12 · Faculty of Software Engineering (GV: Trúc Nguyễn) · NH 2026–2027",
    "branch": "feature/lab4-perform-test-and-report",
    "baseline_date": "21/12/2026 (Lab 4 Official Evidence: 20/12/2026)",
    "quick_stats_table": {
        "type": "table",
        "headers": ["Mốc", "Số liệu và giới hạn cần nhớ"],
        "rows": [
            ["SRS v1.2", "56 FR / 19 NFR / 18 migrations · 11 miền chức năng"],
            [
                "Quy tắc",
                "`TBD-04` chưa duyệt · `SANDBOX_DISABLED` → `BLOCKED` · phân biệt "
                "`0.0`, `N/A`, `FAILED`, `TIMEOUT`",
            ],
            [
                "Lab 1 v1.5",
                "989 ca · 981 Pass, 1 Fail (`BB-053` → `SYS-001`), 7 Untested",
            ],
            ["Lab 2 v1.6", "870/870 Pass · 84 trang Function"],
            ["Lab 3", "1.250/1.250 Pass · 268,785 s"],
            ["Coverage", "94,37% Stmt · 83,78% Branch · 91,92% Combined"],
            [
                "Working tree 21/12",
                "1.193 pytest pass, 12 skipped · 749/749 Vitest pass · Ruff và ESLint 0 lỗi",
            ],
            [
                "API và E2E",
                "Postman 94 request / 187 `pm.test()` · API E2E 55/58 Pass · Playwright 70 spec",
            ],
            [
                "Lỗi Lab 4",
                "18 Unit Closed · 17 System gồm 16 Closed, 1 Open (`SYS-001`)",
            ],
            [
                "CI/CD",
                "5 workflow GitHub Actions · backend, frontend, tích hợp, bảo mật, auth/project",
            ],
        ],
        "caption": "Lab 4 chốt ngày 20/12/2026. Số ca trong bộ kiểm thử và số ca đã chạy là hai đại lượng riêng.",
    },
    "opening_pitch_steps": {
        "type": "steps",
        "items": [
            "Nhóm em kiểm thử LLM Test Quality Lab, ứng dụng quản lý thí nghiệm sinh kiểm thử từ Python hoặc CSV và báo cáo chất lượng theo SRS v1.2.",
            "Từ 56 yêu cầu chức năng, nhóm em chọn ca hộp đen theo rủi ro, sau đó dùng độ phủ nhánh để tìm tình huống còn thiếu trong mã.",
            "Lab 3 ghi nhận 1.250 ca tự động đều đạt, nhưng ca hộp đen `BB-053` phát hiện API trả 201 mà thiếu dòng kết thúc hàm.",
            "Nhóm em giữ `SYS-001` ở trạng thái Open, đề xuất kiểm tra lại cả hai cách nhập và giữ số đo runtime ở `N/A` khi sandbox bị khóa.",
        ],
    },
    "srs_domain_table": {
        "type": "table",
        "headers": [
            "Miền",
            "Số FR",
            "Trách nhiệm chính",
            "Tệp kiểm thử trong `backend/tests/`",
        ],
        "rows": [
            [
                "`FR-AUT`",
                "6",
                "Đăng ký, xác minh, phiên và khôi phục",
                "`integration/test_auth_api.py`",
            ],
            [
                "`FR-PRJ`",
                "3",
                "Sở hữu, sửa và tìm dự án",
                "`integration/test_projects_api.py`",
            ],
            [
                "`FR-EXP`",
                "7",
                "Ma trận lượt chạy và snapshot",
                "`integration/test_experiments_api.py`",
            ],
            [
                "`FR-PYS`",
                "4",
                "Nhập Python, nhận diện hàm bằng AST",
                "`integration/test_sources_api.py`",
            ],
            [
                "`FR-CSV`",
                "6",
                "Đọc, ánh xạ và liên kết CSV",
                "`integration/test_datasets_api.py`",
            ],
            [
                "`FR-AIC`",
                "5",
                "Nhà cung cấp, mô hình và khóa API",
                "`integration/test_ai_config_api.py`",
            ],
            [
                "`FR-PRM`",
                "3",
                "Phiên bản và phê duyệt prompt",
                "`integration/test_prompts_api.py`",
            ],
            [
                "`FR-GEN`",
                "5",
                "Xếp hàng, sinh, thử lại và hủy",
                "`integration/test_generation_retry_cancel.py`",
            ],
            [
                "`FR-EXE`",
                "4",
                "Ràng buộc snapshot và cô lập thực thi",
                "`integration/test_executions_api.py`",
            ],
            [
                "`FR-EVL`",
                "7",
                "Điều kiện đo, công thức và rubric",
                "`unit/test_evaluation_metrics.py`",
            ],
            [
                "`FR-RPT`",
                "6",
                "Theo dõi, xuất và xóa kết quả",
                "`integration/test_reports_and_audit_api.py`",
            ],
        ],
        "caption": "11 miền, tổng 56 FR. Đối chiếu từng ID với `docs/requirements/traceability.md`.",
    },
}
