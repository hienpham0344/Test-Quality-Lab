# Hướng dẫn Thuyết trình & Demo Trực tiếp — Test Quality Lab (UIT Kiểm chứng phần mềm)

Tài liệu này là kịch bản trình bày thực chiến **5–10 phút** cho môn **Kiểm chứng phần mềm (UIT)**, bám sát **SRS v1.2** và các ranh giới quản trị trong [`AGENTS.md`](../../AGENTS.md):
- Chỉ thuộc phạm vi **ứng dụng phần mềm** (không bao gồm nghiên cứu NCKH hay notebook thống kê).
- **Không** phát minh mẫu prompt `L1`–`L5` chính thức khi `TBD-04` chưa được phê duyệt.
- Thực thi mã Python không tin cậy luôn **tắt mặc định** (`SANDBOX_DISABLED`, fail-closed -> `BLOCKED` / `N/A`).
- **Không** chứa API key hay secret thật ở bất kỳ đâu trong tài liệu, log, prompt hoặc mã nguồn.

---

## 1. Thông tin đăng nhập Demo & URL cục bộ

> **CẢNH BÁO MÔI TRƯỜNG:** Thông tin đăng nhập bên dưới **chỉ dùng cho môi trường Docker dev cục bộ (`localhost`)**, không phải tài khoản hay bí mật production.

| Mục | Giá trị |
| --- | --- |
| Email demo | `demo.uit@testquality.local` |
| Mật khẩu demo *(local Docker dev-only)* | `UitDemo2026!Quality` |
| Tên hiển thị | `UIT Demo Presenter` |
| Frontend (Vite/React) | `http://localhost:5173` |
| Backend Swagger / OpenAPI | `http://localhost:8000/docs` |
| Backend Health | `http://localhost:8000/health` |
| Mailpit UI (xem email xác thực) | `http://localhost:8025` |

> **Lưu ý AI Config:** Cấu hình nhà cung cấp `groq` (`llama-3.3-70b-versatile`) trong project demo chỉ lưu **chuỗi placeholder cục bộ không hoạt động** (không phải API key thật, hiển thị `key_hint = ••••••••0000`) nhằm minh họa luồng mã hóa AES-256-GCM khi lưu và cho phép đóng băng snapshot offline qua REST API. Hệ thống không thực hiện lời gọi LLM thật nào trong chế độ demo cục bộ.

---

## 2. Dữ liệu Demo đã Seed qua REST API thật

Toàn bộ dữ liệu dưới đây được tạo qua các REST API chính thức tại `http://127.0.0.1:8000/api/v1/...` và Mailpit tại `http://127.0.0.1:8025/api/v1/messages` (tuyệt đối **không** ghi trực tiếp bằng SQL vào Postgres).

| Thành phần | Định danh / Giá trị | Ghi chú SRS v1.2 |
| --- | --- | --- |
| **User** | `1776dfe9-c6ea-43c9-9880-7b46d3c5f46b` | Đăng ký qua `/auth/register`, xác thực email qua Mailpit (`eRS6nbmzsHsLZDsLpnqyAz`), đăng nhập qua `/auth/login` |
| **Project** | `28c82b54-9007-4db5-b185-427c7b40a3d6` | `UIT Verification Demo — Order Pricing SUT` (`FR-PRJ-001`) |
| **Python Source** | `5923578d-294b-432c-a44b-2f2fba41aa48` (`rev 1`, `PASTE`) | `sha256` prefix: `86e0501fa42f0206` · Đạt AST static policy (`FR-PYS-002`, `FR-PYS-003`) |
| **Hàm AST trích xuất** | 4 hàm thuần Python có type hints | `calculate_tier_discount`, `calculate_shipping_fee`, `validate_coupon_code`, `compute_order_total` |
| **CSV Dataset** | `28ffc73f-371c-450f-97ea-2eaf5fc7a357` (`rev 2`) | Tương thích `CSV_ONLY` (có nhúng `python_source` cho từng dòng hợp lệ). 7 bản ghi: 6 hợp lệ đã chọn (`[2, 19, 36, 53, 66, 79]`) + 1 dòng lỗi cố ý tại line `88` |
| **Prompt `USER_CUSTOM`** | `L1` v1 (APPROVED), `L2` v1 (APPROVED) | `origin = "USER_CUSTOM"`, `schema_version = "pytest-module/v1"`, **`tbd04_official_approved = false`**. `L3`–`L5` giữ nguyên `UNAPPROVED` |
| **AI Config** | `groq` / `llama-3.3-70b-versatile` | `key_hint = "••••••••0000"` (placeholder cục bộ không hoạt động) |
| **Experiment** | `13f1d02b-6109-4248-a5ee-c703a3d2ed62` | `UIT Demo Matrix — Order Pricing SUT (USER_CUSTOM L1/L2)` · `status = READY`, `run_count = 6` (3 hàm × 1 model × 2 chiến lược × 1 repeat) |
| **Frozen Snapshot** | `e1cc2e5a-1ff3-401a-9692-a28deffc1594` (`#1`) | `snapshot_sha256 = 5663cab66ee0c97d0e1481871c33def43e7583babb79ae94f3b03ed58375a2fc` · 6 planned runs bất biến |
| **Audit & Integrity** | `GET /api/v1/audit-events` (`>= 15` sự kiện) | `GET /api/v1/projects/{project_id}/audit/integrity` trả `200 OK`, `ok: true` |

### Chi tiết các dòng dữ liệu CSV mẫu

Vì mỗi dòng hợp lệ chứa mã nguồn Python nhiều dòng (multiline quoted cells), `row_number` là **số dòng vật lý bắt đầu bản ghi** trong tệp CSV (`FR-CSV-001`):

- **Line `2`** (`UIT-01`, normal): `calculate_tier_discount(600.0, "SILVER")` -> `42.0`
- **Line `19`** (`UIT-02`, boundary): `calculate_tier_discount(100.0, "GOLD")` -> `10.0`
- **Line `36`** (`UIT-03`, boundary): `calculate_tier_discount(1000.0, "PLATINUM")` -> `200.0`
- **Line `53`** (`UIT-04`, normal): `calculate_shipping_fee(2.5, "LOCAL", False)` -> `20.0`
- **Line `66`** (`UIT-05`, boundary): `calculate_shipping_fee(10.0, "REMOTE", True)` -> `90.0`
- **Line `79`** (`UIT-06`, normal): `validate_coupon_code("UIT2026", 150.0)` -> `True`
- **Line `88`** (`UIT-07`, **invalid**): Bị từ chối bởi `FR-CSV-003` với lý do `['function_name is required', 'input_data must be valid JSON']` và bị loại khỏi tập chọn hợp lệ `rev 2`.

---

## 3. Kịch bản Demo trực tiếp (5–10 phút)

### Phút 0:00 – 1:30 | Khởi động, Auth & Mailpit (`FR-AUT-001`..`005`)
1. Mở `http://localhost:5173`: chỉ vào trạng thái kết nối API (`API online`) và thông báo an toàn **`Sandbox disabled by default`**.
2. Đăng nhập bằng `demo.uit@testquality.local` / `UitDemo2026!Quality` (hoặc mở tab Mailpit `http://localhost:8025` cho thấy email xác thực thực tế đã được worker gửi và xác nhận).
3. Nhắc nhanh quy tắc bảo mật: access token mờ (opaque) sống **1 giờ**, refresh token **1 ngày** (xoay vòng & thu hồi khi logout), rate limit `/api/v1/auth/register` là **5 req / 60 giây / IP** (tránh spam khi demo đăng ký mới).

### Phút 1:30 – 3:00 | AST Source & CSV Dataset (`FR-PYS-001`..`004`, `FR-CSV-001`..`006`)
1. Mở project **`UIT Verification Demo — Order Pricing SUT`**.
2. Mở mục **Source**: chỉ ra 4 hàm được trích xuất bằng `ast.parse` + `compile` **mà không bao giờ thực thi bytecode**:
   - `calculate_tier_discount(subtotal: float, member_tier: str) -> float`
   - `calculate_shipping_fee(weight_kg: float, zone: str, express: bool=False) -> float`
   - `validate_coupon_code(code: str, subtotal: float) -> bool`
   - `compute_order_total(subtotal: float, weight_kg: float, member_tier: str='NONE', zone: str='LOCAL', coupon_code: str='', express: bool=False) -> float`
3. Mở mục **Dataset**:
   - Cho thấy 6 dòng hợp lệ đã chọn tạo thành `rev 2` bất biến (`CSV_ONLY`-compatible).
   - Chỉ vào **line `88` (`UIT-07`)** bị đánh dấu lỗi rõ ràng (`function_name is required`, `input_data must be valid JSON`) nhưng **không** làm hỏng việc import các dòng hợp lệ khác.

### Phút 3:00 – 5:00 | `USER_CUSTOM` Prompt, Experiment Matrix & Frozen Snapshot (`FR-PRM-001`..`003`, `FR-EXP-001`..`006`)
1. Mở **Prompts** (hoặc Swagger `GET /api/v1/projects/{project_id}/prompts/readiness`):
   - `L1` và `L2` đều là `origin = "USER_CUSTOM"`, `schema_version = "pytest-module/v1"`, đã duyệt v1.
   - Chỉ rõ **`tbd04_official_approved: false`** và `L3`–`L5` đang `UNAPPROVED` (không hề ngụy tạo prompt chính thức của SRS).
2. Mở **Experiments**:
   - `UIT Demo Matrix — Order Pricing SUT (USER_CUSTOM L1/L2)` có trạng thái **`READY`**, ma trận **6 planned runs** (3 hàm × 1 model × 2 chiến lược × 1 repeat).
   - Snapshot `#1` đã đóng băng bất biến với `snapshot_sha256` (`5663cab66ee0c97d...`): sửa project, source, dataset hay prompt sau đó cũng không thể làm đổi snapshot cũ.
3. Gọi nhanh `GET /api/v1/projects/{project_id}/ai-configs` trên Swagger: chỉ hiển thị `key_hint = "••••••••0000"`, không bao giờ lộ giá trị khóa gốc.

### Phút 5:00 – 6:30 | Audit Trail, Toàn vẹn SHA-256 & Báo cáo Trung thực (`FR-RPT-001`..`006`, `NFR-OBS-001`)
1. Trên Swagger (`http://localhost:8000/docs`), gọi lần lượt:
   - `GET /api/v1/audit-events?limit=20` -> hiển thị đầy đủ chuỗi hành động: `auth.registered`, `auth.email_verified`, `auth.login_succeeded`, `project.created`, `prompt_version.created`, `prompt_version.approved`, `ai_credential.saved`, `experiment.created`, `experiment.snapshot_frozen`.
   - `GET /api/v1/projects/{project_id}/audit/integrity` -> **`200 OK`, `ok: true`** (đối chiếu SHA-256 của source, dataset, prompt, snapshot).
   - `GET /api/v1/projects/{project_id}/reports/summary` -> **nhấn mạnh tính trung thực của số liệu**:
     - `progress_pct`: `0.0` *(giá trị số 0 thực)*
     - Toàn bộ 10 chỉ số `Phụ lục D` (`structural_validity`, `syntax_validity`, `pytest_collection`, `pass_rate`, `avg_coverage`, `avg_branch_coverage`, `avg_mutation_score`, `avg_assertion_quality`, `avg_execution_duration`, `avg_generation_success_rate`): **`"N/A"`** *(chưa chạy sandbox — không bịa 0.0 hay số giả)*.

### Phút 6:30 – 8:30 | Kiểm chứng trực tiếp qua CLI
Chạy trực tiếp trên terminal (chọn 2–3 lệnh tùy thời gian còn lại):

```bash
# 1. Lint & chạy bộ hồi quy tự động Lab 3 (90 cases trong file này; cần PYTHONPATH=.)
cd backend && .venv/bin/ruff check app tests ../Lab3_AuthService_Automation.py
cd backend && PYTHONPATH=. .venv/bin/pytest -q ../Lab3_AuthService_Automation.py

# 2. Lint & chạy toàn bộ Frontend Vitest (54/54 files, 642/642 tests)
cd frontend && npm run lint && npm test -- --run

# 3. Chạy E2E Playwright trên stack cô lập (không xung đột cổng 5173/8000/8025)
backend/.venv/bin/python e2e_tests/run_e2e.py --suite infra
backend/.venv/bin/python e2e_tests/run_e2e.py --suite browser --tier 1 --feature FE-01
```

> Lưu ý: `e2e_tests/run_e2e.py` tự cấp phát tên project riêng (`tql-e2e-<uuid>`) và 6 cổng tạm thời ngẫu nhiên, sau đó tự dọn dẹp nên **không** làm dừng hay đụng chạm dữ liệu stack demo chính.

---

## 4. Điểm phòng thủ Q&A cho Giảng viên

### Q1. Tại sao chưa chạy thực thi file test Python do LLM sinh ra? (`SANDBOX_DISABLED`, `NFR-SEC-002`)
- Mã Python do LLM sinh ra hoặc người dùng tải lên là **untrusted code**. Chạy trực tiếp trên backend/worker sẽ gây rủi ro RCE, rò rỉ secret, hoặc tấn công mạng nội bộ.
- Hệ thống áp dụng cơ chế **fail-closed**: `DisabledLauncher` luôn bật mặc định; mọi yêu cầu thực thi kết thúc ở trạng thái **`BLOCKED`** với `error.code = "SANDBOX_DISABLED"`, `cases: []`, `duration_ms: null` và **không** giả lập pass/fail hay coverage.
- Cả `backend` lẫn `worker` đều **không** mount `/var/run/docker.sock`. Muốn mở khóa bắt buộc phải có `SANDBOX_EXECUTION_ENABLED=true`, `SANDBOX_SECURITY_REVIEW_ID`, ảnh runner ghim `@sha256:` (`sandbox/runner/main.py` hiện chủ động thoát mã `78` -> `BLOCKED`), và sandbox policy đã hardened (`--network none`, `--read-only`, `noexec /tmp`, UID `65534`, `--cap-drop ALL`, `no-new-privileges`, `1 CPU`, `1 GiB RAM`, timeout `60s`).

### Q2. Vì sao không có sẵn nội dung prompt chính thức `L1`–`L5`? (`TBD-04`, `BR-14`)
- Trong SRS v1.2 (`Phụ lục F`), mẫu prompt `L1`–`L5` chính thức và schema đầu ra nghiên cứu vẫn ở trạng thái **`TBD-04` (chưa được phê duyệt)**.
- Hệ thống tuân thủ nguyên tắc **không tự bịa đặc tả**: mặc định chỉ tạo 5 slot rỗng `UNAPPROVED` (`current_version = 0`, `tbd04_official_approved = false`).
- Người dùng vẫn có thể tạo prompt tùy biến **`origin = "USER_CUSTOM"`** kèm JSON `output_schema` hợp lệ (`pytest-module/v1`) để demo luồng versioning, phê duyệt, đóng băng snapshot và render tất định. Trước khi lưu DB, mọi prompt đều qua **Pre-Save Secret Gate** (`BR-12`), từ chối khóa API/bearer token bằng lỗi `PROMPT_SECRET_DETECTED`.

### Q3. Hệ thống phân biệt `0.0`, `N/A`, `FAILED`, và `TIMEOUT` như thế nào? (`SRS §4.4`, `§4.7`, `Phụ lục D`, `BR-11`)
| Trạng thái | Ý nghĩa chính xác | Có gộp thành `0.0` hoặc `N/A` không? |
| --- | --- | --- |
| **`0.0` (MEASURED)** | Đã đo thật và mẫu số hợp lệ `> 0`, kết quả bằng `0` (ví dụ `0/5` test pass hoặc `progress_pct: 0.0`) | **Không** — giữ nguyên giá trị số `0.0` xuyên suốt JSON & CSV |
| **`N/A`** | Chưa thực thi (`SANDBOX_DISABLED`), mẫu số `== 0`, hoặc bị `BLOCKED` | **Không** — tuyệt đối không ghi thành `0.0` |
| **`FAILED`** | Lỗi hạ tầng/runner, không thu thập được test (`exit 5`), hoặc lỗi thực thi | **Không** — tập tổng hợp toàn `FAILED` giữ nguyên nhãn `"FAILED"` |
| **`TIMEOUT`** | Vượt giới hạn `60s` hoặc OOM `1 GiB` | **Không** — tập tổng hợp toàn `TIMEOUT` giữ nguyên nhãn `"TIMEOUT"` |

- Ngoài ra, `generation_latency_ms` (độ trễ gọi LLM) được tách biệt hoàn toàn và **không bao giờ** báo cáo làm `execution_duration`.
- Khi xuất CSV (`runs.csv`, `strategy-comparison.csv`), hệ thống làm sạch secret (`redact_secrets`) và vô hiệu hóa **CSV formula injection** (thêm dấu `'` trước ô bắt đầu bằng `=`, `+`, `-`, `@`, `\t`, `\r`), đồng thời **không** xếp hạng hay tuyên bố "chiến lược thắng" giữa `L1`–`L5`.

### Q4. Ánh xạ bằng chứng kiểm thử Lab 1–3 & CI cục bộ

| Hạng mục / Hồ sơ | Quy mô ghi nhận | Ý nghĩa kiểm chứng |
| --- | --- | --- |
| `Lab1_Black_Box_Test_Cases.xlsx` *(24 sheets)* | **989** test cases | Thiết kế kiểm thử hộp đen (Equivalence Partitioning, Boundary Value Analysis) theo SRS |
| `Lab2_Unit_Test_Cases.xlsx` *(79 sheets)* | **790** test cases | Đặc tả unit test cho các module dịch vụ/validation/repository |
| `Lab3_AuthService_Automation.py` + `Lab3_Automation_Test_Report.xlsx` *(4 sheets)* | **1,152** cases *(tổng báo cáo Lab 3: `727` unit + `335` integration + `90` Lab 3)* | Hồi quy tự động SRS v1.2 (auth, validation, AST policy, sandbox gate, 10 metrics, lifecycle, bảo mật); chạy riêng `../Lab3_AuthService_Automation.py` với `PYTHONPATH=.` sẽ chạy **90** cases |
| Backend `pytest` suite (`backend/tests -m "not live"`) | **1,083** tests *(`747` unit + `335` integration + `1` performance; `12` live deselected, `18` `sandbox/tests` riêng)* | Kiểm thử unit & integration backend modular monolith (`router -> service -> repository`) |
| Frontend `Vitest` suite (`npm test -- --run`) | **642/642** tests *(54/54 files)* | Kiểm thử giao diện feature-oriented, trạng thái API/health, auth và UI guardrails |
| Playwright E2E *(stack Docker cô lập)* | `infra` (3 API + 1 smoke) & `FE-01` (6 tests) | Xác thực luồng thật trình duyệt -> backend -> Mailpit -> refresh token rotation qua 6 routes |

---

## 5. Checklist trước giờ trình bày & xử lý nhanh

- [ ] Kiểm tra 7 container đang chạy: `docker compose ps` (các cổng `5173`, `8000`, `8025`, `5432`, `6379`).
- [ ] Kiểm tra backend sẵn sàng: mở `http://localhost:8000/health` thấy `{"status":"ok"}`.
- [ ] Kiểm tra Mailpit mở được: `http://localhost:8025`.
- [ ] Mở sẵn 3 tab trình duyệt: `http://localhost:5173`, `http://localhost:8000/docs`, `http://localhost:8025`.
- [ ] Nếu muốn xác thực lại `/auth/register` trực tiếp trên sân khấu, dùng một email test mới (khác `demo.uit@testquality.local`) và gọi tối đa 5 lần / 60 giây để tránh `429 AUTH_RATE_LIMITED`.
