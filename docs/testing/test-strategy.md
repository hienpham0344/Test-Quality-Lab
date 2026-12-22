# Test Plan & Quality Strategy — LLM Test Quality Lab (SRS v1.2)

**Mục tiêu** là xác định liệu người dùng có thể tạo thí nghiệm, truy vết kết quả và so sánh chất lượng bộ test mà vẫn bảo toàn quyền sở hữu, dữ liệu và ý nghĩa từng số đo.
Kế hoạch áp dụng cho nhánh `feature/lab4-perform-test-and-report`. Bằng chứng Lab 4 chốt ngày 20/12/2026 tại `4c13253`. Kiểm kê ngày 21/12/2026 được trình bày riêng.

## 1. Căn cứ và phạm vi

| Tài liệu | Cách sử dụng |
|---|---|
| [Ghi chú SRS v1.2](../requirements/srs-notes.md) | Đối chiếu bản đặc tả bên ngoài ngày 28/10/2026 và các giới hạn phê duyệt. |
| [Ma trận truy vết](../requirements/traceability.md) | Nối 56 FR thuộc 11 miền, 19 NFR, 16 quy tắc, 13 use case và 10 công thức Phụ lục D với mã và ca kiểm thử. |
| [Tiêu chí nghiệm thu](acceptance-criteria.md) | Phân biệt kiểm tra tự động với phần cần xác minh ở pilot. |
| [Báo cáo thực thi và lỗi Lab 4](lab4/Lab4_Test_Execution_And_Defect_Report.md) | Tra phạm vi lần chạy, số liệu gốc, ngoại lệ và ca cần kiểm tra lại. |
| [Cẩm nang vấn đáp SE113](se113-oral-exam-guide.md) | Ôn cách chọn kỹ thuật, diễn giải bằng chứng và trả lời câu hỏi từ dự án. |

Phạm vi gồm ứng dụng web, API, xử lý nền, lưu trữ, xuất báo cáo và các biện pháp cô lập. Nghiên cứu thống kê, notebook và nghiệm thu chiến dịch chính thức nằm ngoài phạm vi.
Khi RTM đánh dấu đã xác minh nhưng bằng chứng mới cho thấy sai lệch, ghi rõ ngoại lệ theo phiên bản. Ví dụ, `FR-PYS-002` vẫn có `SYS-001` đang mở.

- Backend là modular monolith theo `router → service → repository`. [Router v1](../../backend/app/api/v1/router.py) đăng ký 12 mô-đun, gồm 11 miền nghiệp vụ và audit.
- Frontend có 15 thư mục tính năng và dùng chung [API client](../../frontend/src/services/api.js). Kiểm tra trạng thái giao diện, hợp đồng và dữ liệu lưu với cùng một kịch bản.
- Lược đồ có 18 migration Alembic từ `20261029_0001` đến `20261218_0017`. Xác nhận đường nâng cấp từ `0016`, dữ liệu lịch sử và khả năng hoàn tác khi lỗi.

## 2. Thiết kế sớm theo V-Model

```mermaid
flowchart TB
    U["Nhu cầu người dùng"] --> S["SRS và tiêu chí đo"]
    S --> A["Kiến trúc và hợp đồng"]
    A --> D["Thiết kế chi tiết"]
    D --> C["Cài đặt"]
    C --> UT["Đơn vị"]
    UT --> IT["Tích hợp"]
    IT --> ST["Hệ thống"]
    ST --> AT["Nghiệm thu"]
    U -.-> AT
    S -.-> ST
    A -.-> IT
    D -.-> UT
```

Đường nét đứt chỉ căn cứ thiết kế ca. Rà soát tài liệu và viết kỳ vọng ở nhánh trái, sau đó đối chiếu kết quả thực thi ở nhánh phải.
Với mỗi thay đổi, nối `FR/NFR → điều kiện → mã ca → build và kết quả → mã lỗi → lần kiểm tra lại`. Giữ lịch sử khi yêu cầu hoặc dữ liệu đổi.

| Mức | Đối tượng và kỹ thuật | Bằng chứng cần giữ |
|---|---|---|
| Đơn vị | pytest cho hàm, chính sách và dịch vụ. Vitest cho hàm, hook và thành phần. Chọn lớp tương đương, biên, nhánh và đường lỗi. | Đầu vào, kỳ vọng, assertion, trạng thái và nhánh chưa phủ. |
| Tích hợp | FastAPI TestClient, SQLAlchemy, adapter, hàng đợi và migration. Dùng bảng quyết định, chuyển trạng thái và mô phỏng lỗi. | HTTP, thay đổi DB, audit, số lần gọi, hoàn tác và tính lặp an toàn. |
| Hệ thống | API và trình duyệt trên Compose riêng. Theo luồng từ đăng ký đến xuất CSV, đối chiếu bộ lọc và quyền sở hữu. | Phiên bản stack, fixture, phản hồi, ảnh hoặc trace đã che thông tin nhạy cảm. |
| Nghiệm thu | Người dùng và người phụ trách pilot kiểm tra mục tiêu nghiệp vụ, tải, phục hồi, khả năng sử dụng và tiếp cận. | Biên bản, số đo, ngoại lệ được chấp thuận và rủi ro còn lại. |

## 3. Ưu tiên theo rủi ro và lựa chọn ca

Đánh giá khả năng xảy ra và tác động trước mỗi đợt. Kiểm tra trước các đường có thể làm lộ dữ liệu, mất lịch sử hoặc tạo số đo sai. Mở rộng hồi quy theo phụ thuộc thực tế.

| Miền | Cách gây sai lệch và kết quả cần kiểm tra | Điểm bắt đầu trong `backend/tests/` |
|---|---|---|
| `FR-AUT`, `FR-PRJ` | Thử độ dài mật khẩu 11, 12, 1.024, 1.025. Access token hết hạn sau 3.600 giây, refresh token sau một ngày và chỉ lưu trong bộ nhớ tab. Kiểm tra xoay phiên, đăng xuất đồng thời và truy cập chéo chủ trả `404 NOT_FOUND`. | `integration/test_auth_api.py`, `integration/test_projects_api.py`, `live/test_auth_projects_live.py` |
| `FR-PYS` | Dán và tải Python UTF-8 tối đa 1 MiB, 1–500 hàm. Kiểm tra chữ ký, dòng đầu/cuối, hàm trùng, lỗi cú pháp và tác dụng phụ bị cấm. | `unit/test_source_policy.py`, `integration/test_sources_api.py` |
| `FR-CSV` | Tách biên 20 MiB, 10.000 hàng dữ liệu, 256 cột. Thử UTF-8/BOM, tiêu đề trùng, ánh xạ sai và bảo toàn `0`, `false`, `null`. | `unit/test_csv_import.py`, `integration/test_sprint2_python_csv_boundary.py` |
| `FR-AIC`, `FR-PRM` | Kiểm tra thay khóa, thu hồi, phân quyền, chặn bí mật trước lưu, phê duyệt nguyên tử và từ chối schema không khớp. | `integration/test_ai_config_api.py`, `integration/test_prompts_api.py` |
| `FR-EXP` | Thử `PYTHON`, `CSV_WITH_REFERENCE`, `CSV_ONLY`. Kiểm tra số lượt sau loại trùng, đúng 1.000 và vượt trần, giữ nguyên snapshot khi sửa đầu vào. | `unit/test_experiment_validation.py`, `integration/test_experiments_api.py` |
| `FR-GEN` | Lặp `request_id`, ngắt dịch vụ, trả 429/503, hủy giữa chừng. Kiểm tra thời gian chờ và bảo toàn lượt đã hoàn thành. | `unit/test_generation_idempotency.py`, `integration/test_generation_retry_cancel.py` |
| `FR-EXE`, `FR-EVL` | Từ chối đổi snapshot bằng `409 SNAPSHOT_IMMUTABLE` và dữ liệu đo giả mạo bằng 422. Giữ đúng nguồn bằng chứng và trạng thái. | `integration/test_executions_api.py`, `integration/test_evaluations_api.py`, `unit/test_evaluation_metrics.py` |
| `FR-RPT` | So sánh màn hình và CSV với cùng bộ lọc. Với `UC-13`, chặn xóa lượt đang chạy, thử lỗi giao dịch và kiểm tra dọn tệp sau khi ghi thành công. | `integration/test_reports_and_audit_api.py`, `unit/test_artifact_cleanup_outbox.py` |

Tách từng biên để biết quy tắc nào gây lỗi. Dùng pairwise cho tổ hợp ít rủi ro, thêm các tổ hợp đã gây lỗi trong lịch sử.
Khi thay đổi dữ liệu, kiểm tra [migration 0017](../../backend/tests/integration/test_srs_migration_0017.py) và [retention](../../backend/tests/unit/test_retention.py). Kiểm tra mốc 90 ngày cho audit và log thực thi đã kết thúc, 30 ngày cho bản sao lưu JSON, đồng thời giữ các bản ghi số đo.

## 4. Quy tắc an toàn và tính đúng của số đo

- `TBD-04` chưa được duyệt. Các vị trí L1–L5 bắt đầu ở `UNAPPROVED`. Chỉ dùng phiên bản `USER_CUSTOM` đã kiểm tra `schema_version` và `output_schema`.
- Giao thức mặc định [pytest-module/v1](../../backend/app/modules/prompts/protocol.py) yêu cầu duy nhất trường chuỗi `test_module` không rỗng. Kiểm tra JSON, AST, cấu trúc test và lời gọi hàm đích, rồi rà soát ý nghĩa assertion.
- Giữ [sandbox](../../infra/security/sandbox-policy.md) khóa đến khi qua đánh giá bảo mật. `DisabledLauncher` và runner thoát mã 78 phải chặn thực thi. `SANDBOX_DISABLED` dẫn đến `BLOCKED`, số đo runtime không có bằng chứng giữ `N/A`.
- [CredentialVault](../../backend/app/core/security.py) dùng AES-256-GCM. Kiểm tra `key_hint` đã che, lọc đệ quy bằng [test_secret_redaction.py](../../backend/tests/unit/test_secret_redaction.py) và loại bí mật khỏi prompt, log, bằng chứng và tệp xuất.
- Kiểm tra 10 công thức theo [Phụ lục D trong RTM](../requirements/traceability.md). So khớp tử số, mẫu số, đơn vị, nguồn, phiên bản công cụ và mã băm với đúng snapshot. Không suy diễn thời gian thực thi từ độ trễ LLM.

Đối chiếu riêng nhóm sinh và đánh giá tĩnh (`generation_success_rate`, `structural_validity`, `syntax_validity`), nhóm cần bằng chứng thực thi (`pytest_collection`, `runtime_pass_rate`, `line_coverage`, `branch_coverage`, `mutation_score`, `execution_duration`) và `assertion_quality` cần người duyệt theo rubric.

| Giá trị hoặc trạng thái | Kỳ vọng xuyên suốt từ DB đến API, UI và CSV |
|---|---|
| `MEASURED` với `0.0` | Đã đo và kết quả bằng 0. Giữ số 0 khi hiển thị và tổng hợp. |
| `N/A` | Thiếu căn cứ hoặc không áp dụng. Ghi lý do, không chuyển thành số. |
| `FAILED` | Phép đo thất bại. Lưu nguyên nhân và để trống giá trị số. |
| `TIMEOUT` | Phép đo vượt thời hạn. Phân biệt với lỗi đo và kết quả bằng 0. |

## 5. Môi trường, dữ liệu và cách chạy

Dùng tài khoản, dự án và dữ liệu tổng hợp có thể hủy sau thử nghiệm. Ghi SHA, phiên bản công cụ, migration, chế độ dữ liệu và bộ lọc ca trước khi chạy.
SQLite trong bộ nhớ với `StaticPool` cho phản hồi nhanh. Xác minh khóa giao dịch và tranh chấp trên PostgreSQL thật. Dùng đồng hồ có kiểm soát và `MockLLMAdapter` khi kiểm tra thử lại.
[Compose](../../compose.yaml) gồm frontend, backend, worker, beat, PostgreSQL 16, Redis 7 và Mailpit v1.22. [Runner E2E](../../e2e_tests/README.md) dùng stack riêng và `mock_llm`. Dữ liệu giả lập lỗi runner chỉ kiểm tra cách ứng dụng xử lý trạng thái.

Các lệnh mẫu dưới đây chạy từ gốc kho sau khi cài phụ thuộc. Chọn nhóm tương ứng với thay đổi. Lệnh E2E cần Docker và môi trường dùng riêng.

```bash
(cd backend && python -m pytest -q tests/unit/test_source_policy.py tests/integration/test_sources_api.py)
(cd backend && ruff check app/modules/sources tests/integration/test_sources_api.py)
(cd frontend && npm test -- --run tests/sources/SourceAndProviderPages.test.jsx)
python3 -m pytest -q sandbox/tests/test_disabled.py sandbox/tests/test_isolation_policy.py
backend/.venv/bin/python e2e_tests/run_e2e.py --suite api
backend/.venv/bin/python e2e_tests/run_e2e.py --suite browser
```

## 6. Kiểm tra liên tục và quyết định phát hành

[Năm workflow GitHub Actions](../../.github/workflows/) cung cấp bằng chứng riêng cho từng phạm vi. Sơ đồ tóm tắt cách dùng kết quả khi rà soát, không biểu diễn phụ thuộc giữa các workflow hay triển khai tự động.

```mermaid
flowchart LR
    R["Thay đổi mã"] --> B["Backend CI"]
    R --> F["Frontend CI"]
    R --> I["Integration CI"]
    R --> S["Security CI"]
    R --> Q["Auth and Project Quality"]
    B & F & I & S & Q --> E["Đối chiếu kết quả, lỗi mở và tiêu chí nghiệm thu"]
```

| Workflow | Nội dung kiểm tra |
|---|---|
| `backend-ci.yml` | Ruff, pytest và mypy cho `app/core`, `app/api`, `app/jobs`. |
| `frontend-ci.yml` | ESLint, Vitest và Vite build. Đối chiếu tiêu chí mỗi JS chunk dưới 500 kB trong checklist nghiệm thu. |
| `integration-ci.yml` | Kiểm tra cấu hình Compose, khởi động PostgreSQL, Redis và backend, thăm dò `/ready`. |
| `security-ci.yml` | pip-audit, kiểm thử chính sách sandbox, kiểm tra Compose không cấp đặc quyền hoặc gắn Docker socket. |
| `auth-project-quality.yml` | npm audit, Ruff, mypy, pytest có đo nhánh với `--cov-fail-under=90` trên nhóm mô-đun chỉ định và bộ live dùng dịch vụ thật. |

Ngưỡng 90% chỉ áp dụng cho phạm vi cấu hình của workflow tương ứng. Báo cáo coverage toàn ứng dụng của Lab 4 có phạm vi khác.

## 7. Tổ chức thực hiện và tiêu chí ra quyết định

| Mốc | Trách nhiệm đề xuất | Điều kiện và hồ sơ |
|---|---|---|
| Trước khi phát triển | Người phụ trách yêu cầu cùng QA | Chốt tiêu chí, ví dụ, giới hạn và rủi ro. Ước lượng riêng thiết kế, môi trường, thực thi, điều tra và hồi quy. |
| Trước lần chạy | Người phát triển và QA | Có build định danh được, migration đúng, fixture độc lập, dịch vụ cần thiết sẵn sàng và kỳ vọng đã duyệt. |
| Khi có sai lệch | QA và chủ mô-đun | Dừng phần bị ảnh hưởng nếu mất cô lập, lộ dữ liệu hoặc môi trường sai. Bảo toàn bằng chứng đã che và chỉ tiếp tục sau khi xác minh lại điều kiện vào. |
| Sau bản sửa | Người sửa và người xác nhận | Chạy lại ca gốc, sau đó hồi quy đường liên quan. Lưu kết quả mới và liên kết về bản ghi cũ. |
| Kết thúc đợt | QA và người quyết định phát hành | Đối chiếu từng tiêu chí, liệt kê ca trượt, chưa chạy, bị chặn và lỗi mở. Ghi quyết định, người chịu trách nhiệm và rủi ro chấp nhận được. |

Chỉ đánh dấu đạt cho tiêu chí có bằng chứng đúng môi trường. Các mục pilot còn chờ trong [checklist](acceptance-criteria.md) cần được báo cáo riêng.

- Đo p95 đăng nhập, mở dự án và đọc báo cáo ở 20 người đồng thời, mục tiêu ≤ 3 giây. Kiểm tra giới hạn gọi nhà cung cấp và cập nhật trạng thái trong 5 giây.
- Xác minh TLS trên máy pilot Linux, độ sẵn sàng ≥ 99% theo tháng, diễn tập phục hồi với RTO ≤ 4 giờ và RPO ≤ 24 giờ.
- Kiểm tra hai phiên bản ổn định gần nhất của Chrome, Edge, Firefox trên desktop và đánh giá WCAG 2.2 AA thủ công. Đo mục tiêu ≥ 80% người dùng pilot nhập và rà lỗi CSV trong 10 phút.

## 8. Đọc bằng chứng đúng phạm vi

Nguồn ngày 20/12 gồm [bằng chứng đơn vị](lab4/unit-execution-evidence.json), [bằng chứng hệ thống](lab4/system-execution-evidence.json) và [báo cáo Lab 4](lab4/Lab4_Test_Execution_And_Defect_Report.md).
Các workbook và bộ tự động có ca trùng nhau. Không cộng số ca giữa các hàng.

| Tập bằng chứng | Kết quả ngày 20/12/2026 |
|---|---|
| Lab 1 v1.5 | 989 ca trong 21 mô-đun. Đã chạy 982 (99,29%), 981 Pass, 1 Fail, 7 Untested (`LIVE-01` đến `LIVE-07`), 0 N/A. Tỷ lệ đạt trong số đã chạy là 99,90%. |
| Lab 2 v1.6 | 870/870 Passed trên 84 trang Function, gồm 248 normal, 540 abnormal và 82 boundary. Bổ sung 81 ca `UT-728` đến `UT-808`. |
| Lab 3 | 1.250/1.250 Pass trong 268,785 giây, gồm 807 unit, 353 integration và 90 ca `Lab3_AuthService_Automation.py`. |
| coverage.py trên mã ứng dụng | Lệnh 11.252/11.923 (94,37%), nhánh 3.006/3.588 (83,78%), gộp 14.258/15.511 (91,92%). |
| Kiểm tra hệ thống | Backend 354/354, frontend 708/708, HTTP trực tiếp 6/7, API E2E trên Compose 55/58. |

**Kiểm kê working tree ngày 21/12/2026** theo số liệu bàn giao trên nhánh tính năng, tách khỏi hồ sơ Lab 4 đã chốt.

- Backend thu thập 1.205 ca gồm 811 unit, 381 integration, 13 live. Lần chạy SQLite ghi 1.193 passed, 12 skipped. Có thêm 90 ca Lab 3 ngoài cây backend. Ruff 0 lỗi.
- Frontend ghi 749/749 Vitest trên 56 tệp, ESLint 0 lỗi. So với 708 ca trước đó, 41 ca mới liên quan `ModelPicker`, danh mục model, `PROVIDER_PAUSED` và rubric `FR-EVL-007`.
- [Postman](../api/postman/test-quality-lab.postman_collection.json) có 94 request trong 16 thư mục tính cả thư mục con và 187 lời gọi `pm.test()`. Playwright có 70 spec trên 11 tệp. Đây là kiểm kê, chưa xác nhận kết quả chạy toàn bộ.

## 9. Quản lý lỗi và lần kiểm tra tiếp theo

Hai sổ Lab 4 dùng trang `Defects`, tiêu đề `A3:H3` theo thứ tự **Defect ID, Module, Description, Type, Severity, Priority, Status, Created Date**.
Ghi mã ca, điều kiện tái hiện, thực tế và mong đợi trong Description. Phân biệt tác động với ưu tiên xử lý. Tách sự cố môi trường và dữ liệu khỏi lỗi sản phẩm.
Trong 35 bản ghi, `UD-001` đến `UD-018` đều Closed. Sổ System có 16 Closed và 1 Open trong `SYS-001` đến `SYS-017`. Một bản sửa có thể xuất hiện ở cả hai mức.

1. **Kiểm tra lại `SYS-001`** từ `BB-053` thuộc `FR-PYS-002`. Dùng `POST /api/v1/projects/{project_id}/sources` với JSON dán và tải `text/x-python` cho cùng nguồn có hai hàm ở dòng 1–2 và 4–5.
2. **Đối chiếu nội dung** với lần chạy Lab 4. Cả hai lần trả 201 nhưng thiếu `end_lineno`. So [FunctionSummary](../../backend/app/modules/sources/policy.py#L44-L48) với [hợp đồng](../api/contracts/sources.md#L14-L16). Yêu cầu đủ `name`, `lineno`, `end_lineno`, `signature`, đúng hai cặp dòng và giữ digest nguồn trước khi đóng.
3. **Điều tra riêng ba ca API E2E**. Báo cáo ghi fixture lệch sau `3cd89fc` liên quan `execution_id` chưa đánh giá, `dataset_revision` chưa liên kết và `function_name` không khớp. Hiệu chỉnh dữ liệu theo hợp đồng, chạy lại và giữ nguyên kết quả lịch sử 55/58.

Tham chiếu phương pháp gồm [ISO/IEC/IEEE 29119-3 về tài liệu kiểm thử](https://www.iso.org/standard/79429.html), [ISTQB Foundation v4.0.1](https://istqb.org/wp-content/uploads/2024/11/ISTQB_CTFL_Syllabus_v4.0.1.pdf) và [quy trình review sáu bước ở mục 3.2.1 bản 2007](https://astqb.org/assets/documents/ISTQBFoundationLevelSyllabus2007.pdf#page=30).
