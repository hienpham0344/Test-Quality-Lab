# Hướng dẫn Thuyết trình & Demo Trực tiếp — LLM Test Quality Lab (UIT Kiểm chứng phần mềm)

Tài liệu này là kịch bản trình bày thực chiến **5–10 phút** cho môn **Kiểm chứng phần mềm (UIT)**, bám sát **SRS v1.2** và các ranh giới quản trị trong [`AGENTS.md`](../../AGENTS.md):
- Chỉ thuộc phạm vi **ứng dụng phần mềm** (không bao gồm nghiên cứu NCKH hay notebook thống kê).
- **Không** phát minh mẫu prompt `L1`–`L5` chính thức khi `TBD-04` chưa được phê duyệt.
- Thực thi mã Python không tin cậy **bị chặn cho đến khi có phê duyệt bảo mật** (`SANDBOX_DISABLED`, fail-closed -> `BLOCKED` / `N/A`).
- **Không** chứa API key hay secret thật ở bất kỳ đâu trong tài liệu, log, prompt hoặc mã nguồn.

---
## 1. Tạo tài khoản cục bộ và xác minh qua Mailpit

1. Từ thư mục gốc, làm theo [hướng dẫn cấu hình](../development/setup.md), chạy `docker compose up --build -d` và kiểm tra `http://localhost:8000/ready`.
2. Mở `http://localhost:5173/signup`. Chọn địa chỉ mới `<DEMO_EMAIL>`, đặt `<DEMO_PASSWORD>` riêng cho buổi demo (12–1024 ký tự), nhập lại để xác nhận rồi đăng ký. Hai ký hiệu này là chỗ trống cần thay tại máy cục bộ.
3. Mở Mailpit tại `http://localhost:8025`, chọn thư mới nhất đúng người nhận rồi mở liên kết xác minh trong vòng 24 giờ. Nếu chưa thấy thư, kiểm tra `docker compose ps worker mailpit` và yêu cầu gửi lại. Không chiếu hoặc sao chép liên kết chứa token.
4. Đăng nhập tại `http://localhost:5173/login`. Access token có hạn 1 giờ, refresh token có hạn 1 ngày và chỉ lưu trong bộ nhớ của tab. Tải lại toàn bộ trang sẽ yêu cầu đăng nhập lại.
5. Tạo project bằng giao diện hoặc API tại `http://localhost:8000/docs`. Ghi nhận ID project của tài khoản vừa tạo để kiểm tra báo cáo ở mục 3.

Nếu chạy ví dụ CLI, nhập `$TQL_DEMO_EMAIL` và `$TQL_DEMO_PASSWORD` trong subshell bên dưới. Không đưa giá trị vào lịch sử lệnh, tệp, log hay slide. Không bật shell tracing khi nhập thông tin đăng nhập.

## 2. Chuẩn bị dữ liệu minh họa

Tài khoản mới có workspace riêng. Dữ liệu sau là ví dụ cho project **UIT Verification Demo — Order Pricing SUT**. Tạo hoặc nhập dữ liệu qua giao diện hay API trước khi trình bày. Dùng ID, số dòng và hash thực tế của project. Có thể dùng [Postman](../api/postman/README.md) với bộ mẫu nhỏ hơn để minh họa nhập mã và CSV.

- Dán mã Python có bốn hàm ở mục 3 và kiểm tra các chữ ký do AST trích xuất.
- Nhập CSV UTF-8, ánh xạ cột, chọn các dòng hợp lệ rồi lưu phiên bản mới. Ví dụ dưới đây dùng mã Python nhúng trong từng dòng.
- Nếu đã chuẩn bị cấu hình provider cục bộ và hai phiên bản `USER_CUSTOM` hợp lệ, đóng băng ma trận 3 hàm × 1 model × 2 chiến lược × 1 lần lặp. Bỏ qua bước này nếu chưa có cấu hình. Không gửi yêu cầu sinh test đến provider trong buổi demo ngoại tuyến.
- Xem audit và báo cáo của chính project vừa tạo. Các bước này dùng được cả khi chưa có lượt sinh nào.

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
1. Mở `http://localhost:5173`, giới thiệu **LLM Test Quality Lab** và kiểm tra trạng thái kết nối API cùng chỉ báo sandbox đang tắt.
2. Minh họa đăng ký, xác minh qua Mailpit và đăng nhập theo mục 1. Chỉ hiển thị trạng thái đã xác minh, giữ kín nội dung thư và thông tin đăng nhập.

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

### Phút 3:00 – 5:00 | Prompt `USER_CUSTOM`, ma trận và snapshot (`FR-PRM-001`..`003`, `FR-EXP-001`..`006`)

Nếu đã chuẩn bị cấu hình như mục 2, trình bày các bước sau.

1. Mở **Prompts** (hoặc Swagger `GET /api/v1/projects/{project_id}/prompts/readiness`):
   - `L1` và `L2` đều là `origin = "USER_CUSTOM"`, `schema_version = "pytest-module/v1"`, đã duyệt v1.
   - Chỉ rõ **`tbd04_official_approved: false`** và `L3`–`L5` đang `UNAPPROVED` (không hề ngụy tạo prompt chính thức của SRS).
2. Mở **Experiments**:
   - `UIT Demo Matrix — Order Pricing SUT (USER_CUSTOM L1/L2)` có trạng thái **`READY`**, ma trận **6 planned runs** (3 hàm × 1 model × 2 chiến lược × 1 repeat).
   - Đối chiếu `snapshot_sha256` của snapshot đã đóng băng: sửa project, source, dataset hay prompt sau đó cũng không thể làm đổi snapshot cũ.
3. Gọi nhanh `GET /api/v1/projects/{project_id}/ai-configs` trên Swagger: kiểm tra trường `key_hint` đã che khóa, không bao giờ lộ giá trị khóa gốc.

### Phút 5:00 – 6:30 | Audit Trail, Toàn vẹn SHA-256 & Báo cáo Trung thực (`FR-RPT-001`..`006`, `NFR-OBS-001`)
1. Trên Swagger (`http://localhost:8000/docs`), gọi lần lượt:
   - `GET /api/v1/audit-events` để đối chiếu hoạt động của tài khoản hiện tại.
   - `GET /api/v1/projects/{project_id}/audit/integrity` để kiểm tra SHA-256 của các phiên bản đã lưu.
   - `GET /api/v1/projects/{project_id}/reports/summary` để đối chiếu số liệu. Khi chưa có lượt sinh, `progress_pct` bằng số `0.0` và các chỉ số chưa đo là `"N/A"`. Sau khi sinh, các chỉ số tĩnh có thể đã có giá trị dù sandbox vẫn bị chặn.
2. Nếu project đã có lượt sinh, thử tìm một chuỗi không khớp trong **Results**. Nút xuất bị khóa khi đang chờ tìm kiếm và khi có `0 matching runs`. Cả hai API xuất CSV trả `422 INPUT_INVALID` nếu không có dòng dữ liệu.

### Phút 6:30 – 8:30 | Kiểm chứng trực tiếp qua CLI

Để xem đúng các trường của `ReportSummaryOutput` cho project hiện tại, chạy khối Bash sau trong terminal riêng. Lệnh chỉ in số liệu báo cáo.

```bash
(
  set +x
  read -r -p 'Email demo > ' TQL_DEMO_EMAIL
  read -r -s -p 'Mật khẩu demo > ' TQL_DEMO_PASSWORD
  printf '\n'
  read -r -p 'Project UUID > ' TQL_PROJECT_ID
  export TQL_DEMO_EMAIL TQL_DEMO_PASSWORD TQL_PROJECT_ID
  python3 - <<'PYTHON'
import json
import os
from urllib.request import Request, urlopen
from uuid import UUID

api = "http://localhost:8000/api/v1"
project_id = UUID(os.environ["TQL_PROJECT_ID"])
body = json.dumps(dict(email=os.environ["TQL_DEMO_EMAIL"], password=os.environ["TQL_DEMO_PASSWORD"]))
login = Request(f"{api}/auth/login", body.encode(), {"Content-Type": "application/json"})
with urlopen(login, timeout=10) as response:
    access = json.load(response)["access_token"]
request = Request(f"{api}/projects/{project_id}/reports/summary", headers={"Authorization": f"Bearer {access}"})
with urlopen(request, timeout=10) as response:
    summary = json.load(response)
fields = (
    "progress_pct", "avg_structural_validity", "avg_syntax_validity", "avg_pytest_collection",
    "pass_rate", "avg_coverage", "avg_branch_coverage", "avg_mutation_score",
    "avg_assertion_quality", "avg_execution_duration", "avg_generation_success_rate",
)
print(json.dumps({field: summary[field] for field in fields}, indent=2))
PYTHON
)
```

Chọn thêm 2–3 lệnh từ thư mục gốc nếu đã cài phụ thuộc phát triển.

```bash
# 1. Lint & chạy bộ hồi quy tự động Lab 3 (90 cases trong file này; cần PYTHONPATH=.)
(cd backend && .venv/bin/ruff check app tests ../Lab3_AuthService_Automation.py)
(cd backend && PYTHONPATH=. .venv/bin/pytest -q ../Lab3_AuthService_Automation.py)

# 2. Lint & chạy toàn bộ Frontend Vitest (54/54 files, 642/642 tests)
(cd frontend && npm run lint && npm test -- --run)

# 3. Chạy E2E Playwright trên stack cô lập (không xung đột cổng 5173/8000/8025)
backend/.venv/bin/python e2e_tests/run_e2e.py --suite infra
backend/.venv/bin/python e2e_tests/run_e2e.py --suite browser --tier 1 --feature FE-01
```

> Lưu ý: `e2e_tests/run_e2e.py` tự cấp phát tên project riêng (`tql-e2e-<uuid>`) và 6 cổng tạm thời ngẫu nhiên, sau đó tự dọn dẹp nên **không** làm dừng hay đụng chạm dữ liệu stack demo chính.

---

## 4. Điểm phòng thủ Q&A cho Giảng viên

### Q1. Tại sao chưa chạy thực thi file test Python do LLM sinh ra? (`SANDBOX_DISABLED`, `NFR-SEC-002`)
- Mã Python do LLM sinh ra hoặc người dùng tải lên là **untrusted code**. Chạy trực tiếp trên backend/worker sẽ gây rủi ro RCE, rò rỉ secret, hoặc tấn công mạng nội bộ.
- Hệ thống áp dụng cơ chế **fail-closed**: `DisabledLauncher` chặn thực thi cho đến khi qua đánh giá bảo mật. Yêu cầu hợp lệ kết thúc ở trạng thái **`BLOCKED`** với `error.code = "SANDBOX_DISABLED"`, `cases: []`, `duration_ms: null` và **không** giả lập pass/fail hay coverage.
- Chính sách pilot giới hạn mỗi bộ test ở 1 CPU, 1 GiB RAM và 60 giây. Bảng lỗi SRS v1.2 dòng 1772 gộp giới hạn thời gian và bộ nhớ dưới `RUNNER_TIMEOUT`. Theo yêu cầu cụ thể hơn ở `NFR-SEC-002` (dòng 1974), quá 60 giây phải dừng và ghi `TIMEOUT`. Hết bộ nhớ (OOM) hoặc vượt tài nguyên phải dừng, giữ chẩn đoán lỗi tài nguyên tương ứng và không tự suy diễn là hết thời gian. Cả hai trường hợp đều không tính là test pass hay mutant killed. Đây là quy tắc áp dụng khi runner được phép hoạt động.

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
| **`TIMEOUT`** | Vượt `60s`. Nếu nhận `RUNNER_TIMEOUT`, xem chẩn đoán để phân biệt giới hạn thời gian với OOM theo mục Q1 | **Không** — tập tổng hợp toàn `TIMEOUT` giữ nguyên nhãn `"TIMEOUT"` |

- Ngoài ra, `generation_latency_ms` (độ trễ gọi LLM) được tách biệt hoàn toàn và **không bao giờ** báo cáo làm `execution_duration`.
- Khi xuất CSV (`results.csv`, `strategy-comparison.csv`), hệ thống làm sạch secret (`redact_secrets`) và vô hiệu hóa **CSV formula injection** (thêm dấu `'` trước ô bắt đầu bằng `=`, `+`, `-`, `@`, `\t`, `\r`), đồng thời **không** xếp hạng hay tuyên bố "chiến lược thắng" giữa `L1`–`L5`.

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
- [ ] Kiểm tra tài khoản demo đã xác minh và project thuộc đúng tài khoản. Đóng Mailpit trước khi chia sẻ màn hình.
