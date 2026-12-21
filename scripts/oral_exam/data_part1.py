"""Phần 1 của cẩm nang vấn đáp SE113, gắn lý thuyết với bằng chứng dự án."""

_GROUP = "Phần 1 — 15 Câu hỏi chính môn Kiểm thử phần mềm"

PART1_QUESTIONS: list[dict] = [
    {
        "id": "P1-01",
        "number": 1,
        "part": "part1",
        "group": _GROUP,
        "topic": "SRS & Scope",
        "question": "Tài liệu đặc tả yêu cầu (SRS), các mục tiêu, chức năng chính của ứng dụng",
        "theory_blocks": [
            {
                "type": "p",
                "text": "**SRS** (Software Requirements Specification) mô tả hệ thống phải làm gì, "
                "cho ai, với ràng buộc và mức chất lượng nào. Người kiểm thử dùng yêu cầu làm "
                "căn cứ xác định kết quả mong đợi và phát hiện hành vi còn thiếu.",
            },
            {
                "type": "table",
                "headers": ["Đọc phần nào?", "Câu hỏi khi thiết kế ca", "Ví dụ"],
                "rows": [
                    [
                        "Mục tiêu và phạm vi",
                        "Người dùng cần quyết định gì?",
                        "So sánh chất lượng các bộ test do LLM sinh.",
                    ],
                    [
                        "FR và use case",
                        "Tác nhân làm gì, luồng lỗi ra sao?",
                        "Nhập Python, chọn hàm, tạo thí nghiệm.",
                    ],
                    [
                        "NFR và ràng buộc",
                        "Đo ở tải nào, ngưỡng nào?",
                        "20 người dùng, p95 mở dự án ≤ 3 giây.",
                    ],
                    [
                        "Quy tắc và giao diện",
                        "Dữ liệu nào phải được bảo toàn?",
                        "Kết quả phải gắn với đúng snapshot.",
                    ],
                ],
            },
            {
                "type": "steps",
                "items": [
                    "Định danh yêu cầu và làm rõ các từ mơ hồ bằng một tiêu chí quan sát được.",
                    "Nối yêu cầu → điều kiện kiểm thử → ca → bằng chứng → lỗi trong ma trận truy vết (RTM).",
                    "Khi đặc tả đổi, lần theo các liên kết để chọn ca cần sửa và chạy hồi quy.",
                ],
            },
        ],
        "project_application": {
            "summary": "**LLM Test Quality Lab** quản lý vòng đời sinh, kiểm tra và so sánh bộ test từ Python hoặc CSV.",
            "bullets": [
                "`docs/requirements/traceability.md` liên kết 56 FR trong 11 miền, 19 NFR, 16 quy tắc, 13 use case và 10 công thức Phụ lục D.",
                "`backend/app/api/v1/router.py` nối 12 mô-đun backend theo kiến trúc nguyên khối mô-đun. 15 thư mục tính năng frontend dùng chung `frontend/src/services/api.js`.",
                "Người dùng tạo dự án, nhập dữ liệu, chọn mô hình và prompt, đóng băng cấu hình, sinh test, đánh giá rồi xuất báo cáo.",
                "`docs/requirements/srs-notes.md` lấy SRS v1.2 ngày 28/10/2026 làm chuẩn. Nghiên cứu và notebook ngoài phạm vi, `TBD-04` chưa duyệt.",
            ],
        },
    },
    {
        "id": "P1-02",
        "number": 2,
        "part": "part1",
        "group": _GROUP,
        "topic": "Test Plan",
        "question": "Các nội dung chính có trong tài liệu Test Plan (IEEE 829 / ISO 29119)",
        "theory_blocks": [
            {
                "type": "p",
                "text": "**Test Plan** thống nhất mục tiêu, cách làm, nguồn lực và căn cứ ra quyết định. "
                "Có thể nhóm các mục của IEEE 829 và điều chỉnh tài liệu theo ISO/IEC/IEEE 29119-3 "
                "cho quy mô và rủi ro dự án.",
            },
            {
                "type": "table",
                "headers": ["Nhóm nội dung", "Quyết định cần ghi"],
                "rows": [
                    [
                        "Nhận diện",
                        "Mã, phiên bản, tài liệu tham chiếu, đối tượng, build và mục tiêu.",
                    ],
                    [
                        "Phạm vi",
                        "Tính năng trong và ngoài phạm vi, giả định, phụ thuộc và rủi ro.",
                    ],
                    [
                        "Cách tiếp cận",
                        "Mức, loại, kỹ thuật, ưu tiên, tự động hóa, kiểm tra lại và hồi quy.",
                    ],
                    [
                        "Điều kiện",
                        "Tiêu chí vào, đạt/trượt, tạm dừng, tiếp tục và kết thúc.",
                    ],
                    [
                        "Tổ chức",
                        "Việc cần làm, người phụ trách, đào tạo, công cụ, dữ liệu và môi trường.",
                    ],
                    [
                        "Điều hành",
                        "Ước lượng, lịch, mốc bàn giao, phương án dự phòng và cách báo cáo.",
                    ],
                    [
                        "Bàn giao",
                        "Ca, log, danh sách lỗi, báo cáo, rủi ro còn lại và người phê duyệt.",
                    ],
                ],
            },
            {
                "type": "callout",
                "title": "Một tiêu chí phải kiểm tra được",
                "text": "Thay “API hoạt động tốt” bằng “cả hai đường nhập đều trả đúng bốn trường cho từng hàm trong dữ liệu chuẩn”.",
            },
        ],
        "project_application": {
            "summary": "**Kế hoạch của dự án** phân biệt phạm vi kiểm thử ứng dụng với điều kiện nghiệm thu pilot.",
            "bullets": [
                "`docs/testing/test-strategy.md` tổ chức bộ test theo rủi ro và mức, còn `docs/testing/acceptance-criteria.md` liệt kê điều kiện nghiệm thu.",
                "Dùng SQLite cho phản hồi nhanh, PostgreSQL và Redis thật cho tranh chấp phiên, Mailpit cho giao thư.",
                "Ghi `SYS-001`, ba thất bại API E2E và bảy ca live chưa chạy vào phần rủi ro còn lại của báo cáo.",
            ],
        },
    },
    {
        "id": "P1-03",
        "number": 3,
        "part": "part1",
        "group": _GROUP,
        "topic": "Mức kiểm thử",
        "question": "Các mức trong quy trình kiểm thử phần mềm (Unit, Integration, System, Acceptance)",
        "theory_blocks": [
            {
                "type": "p",
                "text": "**Mức kiểm thử** xác định đối tượng, ranh giới và mục tiêu đánh giá. "
                "Cùng một yêu cầu có thể cần bằng chứng ở nhiều mức.",
            },
            {
                "type": "table",
                "headers": ["Mức", "Đối tượng và căn cứ", "Lỗi điển hình"],
                "rows": [
                    [
                        "Unit",
                        "Hàm hoặc lớp theo thiết kế chi tiết",
                        "Sai dấu so sánh ở giới hạn.",
                    ],
                    [
                        "Integration",
                        "Giao tiếp giữa mô-đun, kho dữ liệu hoặc hệ thống",
                        "Mất trường khi ánh xạ dữ liệu.",
                    ],
                    [
                        "System",
                        "Ứng dụng hoàn chỉnh theo SRS và luồng đầu cuối",
                        "Kết quả hiển thị khác tệp xuất.",
                    ],
                    [
                        "Acceptance",
                        "Nhu cầu và tiêu chí chấp nhận của bên sử dụng",
                        "Quy trình đúng kỹ thuật nhưng không đáp ứng nghiệp vụ.",
                    ],
                ],
            },
            {
                "type": "p",
                "text": "Có thể tách tích hợp thành tích hợp thành phần và tích hợp hệ thống. "
                "Để phân loại một ca, hãy chỉ ra phần nào chạy thật, phần nào được thay thế và ai đánh giá kết quả.",
            },
        ],
        "project_application": {
            "summary": "**Một yêu cầu về CSV** đi từ bộ phân tích dữ liệu đến quyết định chấp nhận của người dùng.",
            "bullets": [
                "`backend/tests/unit/test_csv_import.py` kiểm tra cách đọc CSV. `backend/tests/integration/test_datasets_api.py` kiểm tra API và dữ liệu lưu.",
                "Ở mức hệ thống, theo luồng tải CSV → chọn hàm → tạo snapshot → đọc báo cáo bằng bộ `e2e_tests/`.",
                "Ở mức nghiệm thu, `NFR-USB-001` còn cần đo thời gian thao tác CSV với người tham gia pilot.",
            ],
        },
    },
    {
        "id": "P1-04",
        "number": 4,
        "part": "part1",
        "group": _GROUP,
        "topic": "Thiết kế ca",
        "question": "Các kỹ thuật tìm và thiết kế Test Case (Black-box, White-box, Experience-based)",
        "theory_blocks": [
            {
                "type": "table",
                "headers": ["Họ kỹ thuật", "Căn cứ chọn ca", "Khi nên dùng"],
                "rows": [
                    [
                        "Black-box",
                        "Phân lớp, biên, bảng quyết định, chuyển trạng thái",
                        "Đặc tả xác định rõ hành vi quan sát được.",
                    ],
                    [
                        "White-box",
                        "Lệnh, nhánh, điều kiện, đường đi và dòng dữ liệu",
                        "Cần tìm logic chưa được kích hoạt.",
                    ],
                    [
                        "Experience-based",
                        "Đoán lỗi, checklist và kiểm thử khám phá có mục tiêu",
                        "Lịch sử lỗi cho thấy rủi ro mà đặc tả chưa mô tả.",
                    ],
                ],
            },
            {
                "type": "steps",
                "items": [
                    "Chọn một yêu cầu và rủi ro cụ thể, xác định điều kiện cần kiểm tra.",
                    "Viết mã ca, tiền điều kiện, dữ liệu, thao tác, kết quả mong đợi và cách dọn dữ liệu.",
                    "Dự đoán kết quả từ nguồn độc lập với mã đang kiểm tra, kể cả thay đổi trạng thái sau lỗi.",
                    "Đối chiếu độ phủ, điều tra khoảng trống, loại ca trùng mục tiêu và lưu liên kết truy vết.",
                ],
            },
        ],
        "project_application": {
            "summary": "**Giới hạn 1.000 lượt** cho thấy ba cách chọn ca bổ sung cho nhau.",
            "bullets": [
                "Hộp đen dùng ma trận hợp lệ có tích đúng 1.000, rồi tăng một chiều để vượt trần và kỳ vọng `422 EXPERIMENT_RUN_LIMIT`.",
                "Hộp trắng đối chiếu nhánh `run_count > MAX_PLANNED_RUNS` tại `backend/app/modules/experiments/validation.py:145-149`.",
                "Từ kinh nghiệm, thử lặp lại mô hình hoặc hàm đã chọn và đối chiếu số lượt sau chuẩn hóa với `backend/tests/unit/test_experiment_validation.py`.",
            ],
        },
    },
    {
        "id": "P1-05",
        "number": 5,
        "part": "part1",
        "group": _GROUP,
        "topic": "Hộp trắng",
        "question": "Các kỹ thuật kiểm thử hộp trắng (White-Box Testing) và khi nào áp dụng",
        "theory_blocks": [
            {
                "type": "p",
                "text": "**Hộp trắng** dùng cấu trúc bên trong để đặt mục tiêu bao phủ. "
                "Sau khi tìm được đầu vào đi qua cấu trúc cần kiểm tra, vẫn phải xác nhận đầu ra hoặc tác dụng phụ.",
            },
            {
                "type": "table",
                "headers": ["Kỹ thuật", "Chọn ca như thế nào?", "Tình huống"],
                "rows": [
                    [
                        "Statement",
                        "Chạm từng lệnh thực thi được.",
                        "Tìm đoạn chưa từng chạy.",
                    ],
                    [
                        "Branch / Decision",
                        "Kích hoạt từng kết quả của quyết định.",
                        "Nhánh từ chối, trả sớm hoặc xử lý lỗi.",
                    ],
                    [
                        "Condition / MC/DC",
                        "Đổi giá trị điều kiện con, xét riêng ảnh hưởng lên quyết định.",
                        "Cổng quyền có nhiều điều kiện.",
                    ],
                    [
                        "Basis path",
                        "Vẽ CFG, tìm đường độc lập rồi chọn dữ liệu khả thi.",
                        "Hàm có nhiều điểm rẽ.",
                    ],
                    [
                        "Loop",
                        "Xét 0, 1, nhiều lần và sát trần nếu khả thi.",
                        "Duyệt hàng CSV, giới hạn số lần thử.",
                    ],
                    [
                        "Data flow",
                        "Theo dõi nơi gán và nơi đọc biến trên các đường không gán lại.",
                        "Giá trị cũ hoặc chưa khởi tạo.",
                    ],
                ],
            },
        ],
        "project_application": {
            "summary": "**Bộ đánh giá** cần kiểm tra riêng nhánh đo được và từng lý do thiếu số đo.",
            "bullets": [
                "`backend/tests/unit/test_evaluation_metrics.py:87-113` kiểm tra số 0 thực, giá trị không hợp lệ và lý do kèm trạng thái chưa đo.",
                "Ở `test_evaluation_metrics.py:150-192`, lần theo các đường `FAILED`, `TIMEOUT` và chặn đo động, rồi kiểm tra cả trạng thái lẫn giá trị.",
                "Với vòng thử lại, `backend/tests/integration/test_generation_retry_cancel.py:299` còn đếm bốn lần gọi cho ba lượt sinh.",
            ],
        },
    },
    {
        "id": "P1-06",
        "number": 6,
        "part": "part1",
        "group": _GROUP,
        "topic": "Hộp đen",
        "question": "Các kỹ thuật kiểm thử hộp đen (Black-Box Testing) và khi nào áp dụng",
        "theory_blocks": [
            {
                "type": "p",
                "text": "**Hộp đen** suy ra ca từ miền dữ liệu, quy tắc và hành vi bên ngoài. "
                "Cần xác định trước cách quan sát kết quả qua giao diện, phản hồi hoặc trạng thái lưu.",
            },
            {
                "type": "table",
                "headers": ["Kỹ thuật", "Dấu hiệu nên dùng", "Cách chọn ca"],
                "rows": [
                    [
                        "Phân vùng tương đương (EP)",
                        "Nhiều giá trị có cùng cách xử lý",
                        "Lấy đại diện mỗi lớp hợp lệ và không hợp lệ.",
                    ],
                    [
                        "Giá trị biên (BVA)",
                        "Có khoảng thứ tự hoặc giới hạn",
                        "Kiểm tra ở biên và các giá trị sát biên.",
                    ],
                    [
                        "Bảng quyết định",
                        "Kết quả phụ thuộc nhiều quy tắc",
                        "Mỗi cột là một tổ hợp khả thi và hành động tương ứng.",
                    ],
                    [
                        "Chuyển trạng thái",
                        "Kết quả phụ thuộc lịch sử",
                        "Thử cả chuyển hợp lệ lẫn sự kiện bị cấm.",
                    ],
                    [
                        "Use case",
                        "Nhiều bước để đạt một mục tiêu",
                        "Đi luồng chính, thay thế và ngoại lệ.",
                    ],
                    [
                        "Tổ hợp",
                        "Cấu hình có nhiều chiều",
                        "Phủ cặp hoặc nhóm nhiều yếu tố theo rủi ro.",
                    ],
                ],
            },
        ],
        "project_application": {
            "summary": "**Hợp đồng đầu vào** cho phép dự đoán kết quả trước khi đọc hàm xử lý.",
            "bullets": [
                "Với `FR-PYS-002`, giữ mã hợp lệ, đặt 499, 500, 501 hàm tên khác nhau. Hai ca đầu trong giới hạn, ca cuối phải bị từ chối.",
                "Với `FR-CSV-001`, thay riêng số hàng quanh 10.000 rồi thay riêng số byte quanh 20 MiB để biết điều kiện nào kích hoạt lỗi.",
                "`backend/tests/integration/test_auth_api.py:89-100` minh họa chuyển trạng thái qua việc dùng lại hoặc thay liên kết xác minh.",
            ],
        },
    },
    {
        "id": "P1-07",
        "number": 7,
        "part": "part1",
        "group": _GROUP,
        "topic": "Mô hình V",
        "question": "Giải thích các hoạt động trong quy trình phát triển phần mềm V-Model",
        "theory_blocks": [
            {
                "type": "p",
                "text": "**V-Model** ghép mỗi sản phẩm phân tích hoặc thiết kế với mức kiểm thử tương ứng. "
                "Nhánh trái cụ thể hóa yêu cầu, đáy chữ V là lập trình, nhánh phải kiểm tra dần các phần đã tích hợp.",
            },
            {
                "type": "diagram",
                "name": "v_model",
                "caption": "Đọc từ trái xuống để thấy nguồn thiết kế ca, từ đáy đi lên để thấy phạm vi kiểm thử tăng dần.",
            },
            {
                "type": "steps",
                "items": [
                    "Làm rõ nhu cầu với người dùng và thỏa thuận tiêu chí nghiệm thu.",
                    "Đặc tả hệ thống, lấy FR và NFR làm căn cứ thiết kế kiểm thử hệ thống.",
                    "Tách kiến trúc thành thành phần và hợp đồng để lập ca tích hợp.",
                    "Rà soát thiết kế chi tiết, chuẩn bị ca đơn vị, sau đó cài đặt.",
                    "Chạy từ đơn vị đến nghiệm thu, truy vết sai lệch về phía trái, sửa rồi kiểm tra lại và hồi quy.",
                ],
            },
            {
                "type": "callout",
                "title": "Verification và validation",
                "text": "Verification hỏi sản phẩm có đúng đặc tả không. Validation hỏi sản phẩm có đáp ứng mục đích sử dụng thực tế không.",
            },
        ],
        "project_application": {
            "summary": "**Nhận diện hàm Python** là ví dụ truy vết qua hai nhánh chữ V.",
            "bullets": [
                "`docs/api/contracts/sources.md:14-16` xác định bốn trường cần quan sát. Có thể thiết kế ca cho hai hàm nhiều dòng từ lúc đọc hợp đồng.",
                "`backend/tests/unit/test_source_policy.py` và `backend/tests/integration/test_sources_api.py` là hai điểm kiểm tra từ AST ra API.",
                "Kết quả hệ thống `BB-053` dẫn ngược về `FR-PYS-002` để rà soát `FunctionSummary` và hợp đồng trả về.",
            ],
        },
    },
    {
        "id": "P1-08",
        "number": 8,
        "part": "part1",
        "group": _GROUP,
        "topic": "Mức và loại",
        "question": "Các loại kiểm thử sử dụng ở từng mức kiểm thử",
        "theory_blocks": [
            {
                "type": "p",
                "text": "**Mức** trả lời ta đang kiểm tra đối tượng nào. **Loại** trả lời ta muốn "
                "đánh giá khía cạnh nào. Một loại có thể áp dụng ở nhiều mức với cách đo khác nhau.",
            },
            {
                "type": "table",
                "headers": [
                    "Mức",
                    "Chức năng",
                    "Phi chức năng",
                    "Cấu trúc",
                    "Sau thay đổi",
                ],
                "rows": [
                    [
                        "Unit",
                        "Giá trị trả về",
                        "Chi phí thuật toán",
                        "Lệnh và nhánh",
                        "Chạy lại ca lỗi và hàm liên quan",
                    ],
                    [
                        "Integration",
                        "Hợp đồng API, giao dịch",
                        "Tranh chấp khóa, cách ly",
                        "Đường gọi giữa mô-đun",
                        "Hồi quy phía gọi và phía nhận",
                    ],
                    [
                        "System",
                        "Luồng đầu cuối",
                        "Tải, bảo mật, tương thích",
                        "Luồng qua các dịch vụ",
                        "Hồi quy các luồng chính",
                    ],
                    [
                        "Acceptance",
                        "Nghiệp vụ của người dùng",
                        "Khả dụng, phục hồi",
                        "Có thể xem bằng chứng cấu trúc nếu có yêu cầu",
                        "Xác nhận lại tiêu chí bị ảnh hưởng",
                    ],
                ],
                "caption": "Ví dụ theo mục tiêu. Có thể dùng kỹ thuật hộp đen và hộp trắng ở nhiều mức.",
            },
            {
                "type": "p",
                "text": "**Confirmation testing** kiểm tra bản sửa có loại bỏ lỗi đã thấy. "
                "**Regression testing** tìm tác dụng phụ của thay đổi lên hành vi đang hoạt động.",
            },
        ],
        "project_application": {
            "summary": "**Quyền sở hữu dự án** cần cả kiểm thử chức năng và bảo mật ở nhiều mức.",
            "bullets": [
                "`backend/tests/unit/test_project_validation.py` kiểm tra dữ liệu dự án. `backend/tests/integration/test_projects_api.py` kiểm tra truy cập chéo chủ sở hữu trả `404 NOT_FOUND`.",
                "`backend/tests/live/test_auth_projects_live.py` dùng dịch vụ thật. Pilot còn cần đánh giá tải, trình duyệt và khả năng tiếp cận theo kế hoạch nghiệm thu.",
            ],
        },
    },
    {
        "id": "P1-09",
        "number": 9,
        "part": "part1",
        "group": _GROUP,
        "topic": "Độ đo",
        "question": "Các độ đo trong kiểm thử phần mềm (Test Metrics) và độ phức tạp",
        "theory_blocks": [
            {
                "type": "table",
                "headers": ["Độ đo", "Công thức", "Cách đọc"],
                "rows": [
                    [
                        "Tiến độ",
                        "Số ca đã chạy / số ca kế hoạch × 100%",
                        "Còn bao nhiêu ca chưa thực hiện?",
                    ],
                    [
                        "Tỷ lệ đạt",
                        "Số ca đạt / số ca đã chạy × 100%",
                        "Trong các ca có kết quả, bao nhiêu ca đạt?",
                    ],
                    [
                        "Độ phủ",
                        "Số phần tử đã phủ / tổng phần tử mục tiêu × 100%",
                        "Nêu rõ phần tử là yêu cầu, lệnh hay nhánh.",
                    ],
                    [
                        "Defect Density",
                        "Số lỗi / KLOC",
                        "Mật độ lỗi trên nghìn dòng mã trong cùng phạm vi.",
                    ],
                    [
                        "DRE",
                        "DRE = D / (D + E) × 100%",
                        "D là lỗi loại bỏ trước phát hành, E là lỗi lọt ra sau phát hành trong kỳ quan sát.",
                    ],
                ],
            },
            {
                "type": "formula",
                "text": "V(G) = E - N + 2 = P + 1",
                "note": "Với CFG liên thông có một đầu vào và một đầu ra quy ước, E là số cạnh, N là số nút. "
                "Dạng P + 1 áp dụng khi P đếm các nút quyết định nhị phân.",
            },
            {
                "type": "p",
                "text": "**Cyclomatic Complexity** là số đường độc lập tuyến tính của một cơ sở đường đi. "
                "Quyết định nhiều nhánh đóng góp số lối ra trừ một. Vòng lặp có thể sinh vô hạn đường đi dù độ phức tạp hữu hạn.",
            },
            {
                "type": "callout",
                "title": "Kiểm tra mẫu số trước khi kết luận",
                "text": "Khi mẫu số bằng 0, ghi rõ chưa thể tính. Tỷ lệ đóng lỗi lấy từ sổ lỗi không đủ để suy ra DRE nếu thiếu quan sát sau phát hành.",
            },
        ],
        "project_application": {
            "summary": "**Lab 1** có hai tỷ lệ khác nhau vì trả lời hai câu hỏi khác nhau.",
            "bullets": [
                "`Lab1_Black_Box_Test_Cases.xlsx` ghi nhận 982/989 ca đã chạy (99,29%) và 981/982 ca đạt (99,90%). Bảy ca `LIVE-01` đến `LIVE-07` là Untested, 0 ca N/A.",
                "`tool_for()` có ba quyết định nhị phân nên `V(G) = 4` khi quy các lệnh trả về chung một nút thoát.",
                "Lab 4 có 34/35 bản ghi Closed. Chưa đủ dữ liệu lỗi sau phát hành và KLOC cùng phạm vi để báo cáo DRE hay mật độ lỗi.",
            ],
        },
    },
    {
        "id": "P1-10",
        "number": 10,
        "part": "part1",
        "group": _GROUP,
        "topic": "Báo cáo lỗi",
        "question": "Cách thức tiến hành viết Test Report và Defect List",
        "theory_blocks": [
            {
                "type": "steps",
                "items": [
                    "Chốt phiên bản, thời gian, môi trường, tập ca và tiêu chí kết thúc theo kế hoạch.",
                    "Đối chiếu kết quả với log, tách Pass, Fail, Untested và N/A. Nêu mẫu số, độ phủ, sai lệch và giới hạn bằng chứng.",
                    "Tái hiện từng bất thường, loại trùng, ghi dữ liệu tối thiểu, thao tác, thực tế và mong đợi. Liên kết ca với yêu cầu và bản ghi lỗi.",
                    "Phân loại tác động và ưu tiên, ghi rủi ro tồn đọng cùng đề nghị phát hành. Sau sửa, lưu bằng chứng kiểm tra lại và hồi quy trước khi đóng.",
                ],
            },
            {
                "type": "table",
                "headers": ["Cột", "Tên trường", "Quy ước Lab 4 hoặc giá trị minh họa"],
                "rows": [
                    ["A", "Defect ID", "`SYS-001`"],
                    ["B", "Module", "`SOURCE-BE`"],
                    [
                        "C",
                        "Description",
                        "`BB-053` · Dán và tải tệp đều trả 201 nhưng thiếu `end_lineno`. Cần trả đủ phạm vi dòng.",
                    ],
                    [
                        "D",
                        "Type",
                        "User Interface, Business Logic, Feature missing, Coding Logic",
                    ],
                    ["E", "Severity", "Fatal, Serious, Medium, Cosmetic"],
                    ["F", "Priority", "Immediately, High, Medium, Low"],
                    ["G", "Status", "Open, Pending, Closed"],
                    ["H", "Created Date", "2026-12-20"],
                ],
                "caption": "Hai sổ dùng cùng trang Defects, tiêu đề A3:H3, dữ liệu từ hàng 4. Description ở đây được tóm lược.",
            },
            {
                "type": "code",
                "lang": "python",
                "code": "def f(x):\n    return x\n\ndef g():\n    return 0",
                "caption": "Dữ liệu tái hiện đề xuất. Giữ dòng trống thứ ba để kiểm tra hai cặp tọa độ.",
            },
            {
                "type": "p",
                "text": "Gửi mẫu qua `POST /api/v1/projects/{project_id}/sources` lần lượt bằng JSON và `text/x-python`. "
                "Đối chiếu từng hàm với `{name, lineno, end_lineno, signature}`, cặp dòng `(1, 2)` và `(4, 5)` cùng digest của phiên bản nguồn.",
            },
        ],
        "project_application": {
            "summary": "**SYS-001** minh họa vì sao còn phải kiểm tra nội dung phản hồi sau HTTP 201.",
            "bullets": [
                "Lab 4 ghi nhận cả hai đường nhập trả `name`, `line`, `signature`. So sánh `backend/app/modules/sources/policy.py:44-48` với `docs/api/contracts/sources.md:14-16`.",
                "`FR-PYS-002` → `BB-053` → `SYS-001` ở `Defects!A4:H4` của sổ System. Phân loại Feature missing, Severity Medium, Priority Medium, Open.",
                "`docs/testing/lab4/Lab4_Test_Execution_And_Defect_Report.md` ghi 18 Unit Closed, 16 System Closed và 1 System Open. Các sổ đếm bản ghi, có thể trùng bản sửa.",
            ],
        },
    },
    {
        "id": "P1-11",
        "number": 11,
        "part": "part1",
        "group": _GROUP,
        "topic": "Lợi ích hộp trắng",
        "question": "Tại sao chúng ta cần thực hiện kiểm thử hộp trắng?",
        "theory_blocks": [
            {
                "type": "p",
                "text": "**Cùng đầu ra có thể đi qua các đường xử lý khác nhau.** Hộp trắng giúp biết "
                "đường nào thực sự được kiểm tra và liệu có tác dụng phụ sai dù đầu ra trông đúng.",
            },
            {
                "type": "bullets",
                "items": [
                    "Tìm nhánh xử lý hiếm như hết thời gian, ngoại lệ, dọn tài nguyên và hoàn tác giao dịch.",
                    "Phát hiện điều kiện bị che khuất do đánh giá ngắn mạch hoặc thứ tự kiểm tra.",
                    "Khoanh vùng tác động khi sửa mã, xác định thêm điểm quan sát và ưu tiên hồi quy.",
                    "Rà soát phần chưa phủ để phân biệt thiếu ca với mã không thể tới.",
                ],
            },
            {
                "type": "callout",
                "title": "Giới hạn",
                "text": "Chạy qua một lệnh chỉ chứng minh nó đã được thực thi. Nếu thiếu hẳn một trường theo đặc tả, độ phủ cao vẫn có thể bỏ sót lỗi.",
            },
        ],
        "project_application": {
            "summary": "**Đếm lần gọi nhà cung cấp** giúp phát hiện việc gửi lại lượt đã hoàn thành dù kết quả cuối đúng.",
            "bullets": [
                "`backend/tests/integration/test_generation_retry_cancel.py:212-299` mô phỏng lỗi 503 và kiểm tra số lần gọi khi tiếp tục phần còn lại.",
                "Cũng trong tệp này, dòng 323–350 kiểm tra thời gian chờ khi gặp 429 và tổng số lần gọi sau thử lại.",
                "`SYS-001` là ví dụ về yêu cầu bị thiếu mà độ phủ lệnh 94,37% chưa phát hiện.",
            ],
        },
    },
    {
        "id": "P1-12",
        "number": 12,
        "part": "part1",
        "group": _GROUP,
        "topic": "So sánh kỹ thuật",
        "question": "Phân biệt kiểm thử hộp trắng và kiểm thử hộp đen",
        "theory_blocks": [
            {
                "type": "table",
                "headers": ["Tiêu chí", "Hộp trắng", "Hộp đen"],
                "rows": [
                    [
                        "1. Cơ sở",
                        "Cấu trúc mã, thiết kế nội bộ, CFG",
                        "Đặc tả, quy tắc, hợp đồng, nhu cầu",
                    ],
                    [
                        "2. Kiến thức",
                        "Cần hiểu cấu trúc đang xét",
                        "Có thể thiết kế khi chưa có mã",
                    ],
                    [
                        "3. Mục tiêu",
                        "Kích hoạt logic và đường xử lý cụ thể",
                        "Xác nhận hành vi quan sát được",
                    ],
                    [
                        "4. Kỹ thuật",
                        "Phủ lệnh, nhánh, điều kiện, đường đi",
                        "EP, BVA, bảng quyết định, chuyển trạng thái",
                    ],
                    [
                        "5. Đơn vị phủ",
                        "Lệnh, cạnh, kết quả quyết định",
                        "Lớp dữ liệu, biên, quy tắc, chuyển trạng thái",
                    ],
                    [
                        "6. Lỗi nổi bật",
                        "Sai nhánh, điều kiện thừa, thiếu dọn dẹp",
                        "Thiếu chức năng, sai trường, sai nghiệp vụ",
                    ],
                    [
                        "7. Điểm mù",
                        "Có thể bỏ sót yêu cầu chưa được cài đặt",
                        "Khó biết nhánh nội bộ nào chưa chạy",
                    ],
                ],
            },
            {
                "type": "p",
                "text": "Cách chọn ca quyết định kỹ thuật. Một bài test API có thể dùng đầu vào chọn từ CFG và kết quả mong đợi lấy từ hợp đồng.",
            },
        ],
        "project_application": {
            "summary": "**Từ cùng một lỗi**, hộp đen chứng minh vi phạm và hộp trắng giúp định vị nguyên nhân.",
            "bullets": [
                "Hộp đen dùng `BB-053` kiểm tra phản hồi cho hai kiểu nhập theo `docs/api/contracts/sources.md:14-16`.",
                "Hộp trắng lần theo `backend/app/modules/sources/policy.py:119-122`. Hàm tạo `FunctionSummary` nhận tên, dòng đầu và chữ ký, thiếu dòng cuối.",
            ],
        },
    },
    {
        "id": "P1-13",
        "number": 13,
        "part": "part1",
        "group": _GROUP,
        "topic": "Chi phí kiểm thử",
        "question": "Tại sao kiểm thử hộp trắng thường có chi phí và độ khó cao hơn kiểm thử hộp đen?",
        "theory_blocks": [
            {
                "type": "p",
                "text": "**Chi phí tăng khi phải điều khiển và quan sát trạng thái nội bộ.** "
                "Người thiết kế cần hiểu mã, phụ thuộc, công cụ đo và điều kiện để tới từng nhánh.",
            },
            {
                "type": "bullets",
                "items": [
                    "Với n quyết định nhị phân độc lập nối tiếp, ta có thể tạo tới 2ⁿ đường nếu mọi tổ hợp khả thi. Vòng lặp làm số đường tăng thêm.",
                    "Muốn tái hiện lỗi hiếm phải kiểm soát dữ liệu, đồng hồ, lịch chạy, hàng đợi hoặc kết quả của dịch vụ phụ thuộc.",
                    "Cần đọc báo cáo độ phủ, phân tích đường bất khả thi và bảo trì ca phụ thuộc cấu trúc sau tái cấu trúc mã.",
                ],
            },
            {
                "type": "callout",
                "title": "So sánh trên cùng mục tiêu",
                "text": "Một unit test có thể rẻ hơn một ca trình duyệt. Hãy tính cả công thiết kế, dựng môi trường, thời gian chạy, điều tra và bảo trì.",
            },
        ],
        "project_application": {
            "summary": "**Tranh chấp phiên** tốn công dựng tình huống hơn ca đăng xuất tuần tự.",
            "bullets": [
                "Từ `backend/tests/integration/test_auth_api.py:159-173`, có thể kiểm tra đăng xuất và xoay refresh token qua hành vi API.",
                "Dòng 248–266 mô phỏng hai thứ tự `refresh` và `logout`. Ca PostgreSQL tại `backend/tests/live/test_auth_projects_live.py:84` xét đặt lại mật khẩu trong lúc refresh.",
                "Ưu tiên nhánh rủi ro cao như gửi lặp, sai quyền hoặc mất dữ liệu trước khi tăng chỉ số phủ tổng.",
            ],
        },
    },
    {
        "id": "P1-14",
        "number": 14,
        "part": "part1",
        "group": _GROUP,
        "topic": "Đồ thị CFG",
        "question": "Thế nào là đồ thị dòng điều khiển (CFG — Control Flow Graph) của một chương trình/đơn vị chương trình?",
        "theory_blocks": [
            {
                "type": "p",
                "text": "**CFG** là đồ thị có hướng mô tả thứ tự điều khiển có thể đi qua chương trình. "
                "Nút thường là khối lệnh liên tiếp có một điểm vào và một điểm ra. Cạnh biểu diễn khả năng chuyển điều khiển giữa các khối.",
            },
            {
                "type": "steps",
                "items": [
                    "Xác định điểm vào, điểm thoát, điều kiện rẽ nhánh, vòng lặp và từng lệnh trả về.",
                    "Gom các lệnh tuần tự thành khối, nối cạnh theo luồng, ghi kết quả đúng hoặc sai trên cạnh quyết định.",
                    "Nối các lệnh trả về đến một nút thoát chung để tính độ phức tạp. Chọn dữ liệu và kết quả mong đợi cho từng đường khả thi.",
                ],
            },
            {
                "type": "diagram",
                "name": "cfg_tool_for",
                "caption": "Ba câu if trả về sớm trong tool_for(). Chỉ khi điều kiện trước sai mới tới điều kiện tiếp theo.",
            },
            {
                "type": "table",
                "headers": [
                    "Quyết định 1 / 2 / 3",
                    "Đầu vào MetricName",
                    "Tên công cụ",
                    "Nguồn phiên bản",
                ],
                "rows": [
                    [
                        "Đúng / – / –",
                        "`LINE_COVERAGE`",
                        "`coverage.py`",
                        "`runtime_tool_version`",
                    ],
                    [
                        "Sai / Đúng / –",
                        "`STRUCTURAL_VALIDITY`",
                        "`tql-evaluator`",
                        "`EVALUATOR_VERSION`",
                    ],
                    [
                        "Sai / Sai / Đúng",
                        "`ASSERTION_QUALITY`",
                        "`human-rubric+python-ast`",
                        "Phiên bản Python",
                    ],
                    [
                        "Sai / Sai / Sai",
                        "`SYNTAX_VALIDITY`",
                        "`python-ast`",
                        "Phiên bản Python",
                    ],
                ],
                "caption": "Dấu – chỉ điều kiện chưa được đánh giá vì hàm đã trả về.",
            },
        ],
        "project_application": {
            "summary": "**tool_for()** trong `backend/app/modules/evaluation/provenance.py:68-80` chọn công cụ và phiên bản gắn với số đo.",
            "bullets": [
                "Điều kiện đầu tra `_RUNTIME_TOOLS`. Điều kiện thứ hai gom `GENERATION_SUCCESS_RATE`, `GENERATION_SUCCESS` và `STRUCTURAL_VALIDITY`.",
                "Điều kiện thứ ba dành cho `ASSERTION_QUALITY`. Nếu cả ba sai, hàm trả thông tin từ `_STATIC_TOOL`.",
                "Bốn ca trong bảng phủ bốn đường trả về. Cần kiểm tra thêm các phần tử của bảng ánh xạ ở dòng 54–61 để phát hiện gán nhầm công cụ.",
            ],
        },
    },
    {
        "id": "P1-15",
        "number": 15,
        "part": "part1",
        "group": _GROUP,
        "topic": "Độ phủ CFG",
        "question": "Trình bày các độ đo kiểm thử cho kiểm thử dòng điều khiển",
        "theory_blocks": [
            {
                "type": "formula",
                "text": "Độ phủ = Số phần tử mục tiêu đã thực hiện / Tổng số phần tử mục tiêu × 100%",
                "note": "Công bố cách chọn phần tử, phạm vi đo và loại trừ. Không tính tỷ lệ nếu tập mục tiêu rỗng.",
            },
            {
                "type": "table",
                "headers": ["Độ đo", "Phần tử phải phủ", "Cách diễn giải"],
                "rows": [
                    [
                        "Statement",
                        "Lệnh thực thi được",
                        "Từng lệnh đã chạy ít nhất một lần.",
                    ],
                    [
                        "Branch / Decision",
                        "Cạnh điều khiển / kết quả quyết định",
                        "Với if nhị phân, kiểm tra cả kết quả đúng và sai.",
                    ],
                    [
                        "Condition",
                        "Giá trị đúng và sai của từng điều kiện nguyên tử",
                        "Có thể chưa làm kết quả toàn quyết định thay đổi.",
                    ],
                    [
                        "Multiple Condition",
                        "Các tổ hợp giá trị điều kiện con",
                        "Có tới 2ⁿ tổ hợp với n điều kiện độc lập.",
                    ],
                    [
                        "MC/DC",
                        "Mỗi điều kiện có ảnh hưởng độc lập đến quyết định",
                        "Tìm cặp ca đổi riêng điều kiện đang xét và làm đổi quyết định.",
                    ],
                    [
                        "Path",
                        "Đường đi từ vào đến ra thuộc phạm vi đã chọn",
                        "Cần nêu giới hạn vòng lặp và phân tích đường bất khả thi.",
                    ],
                ],
            },
            {
                "type": "callout",
                "title": "Một lệnh có thể đã chạy dù còn thiếu nhánh",
                "text": "Với `if valid: save()` không có nhánh else, một ca đúng có thể chạy hết câu lệnh. Cần thêm ca sai để kiểm tra đường bỏ qua `save()`.",
            },
            {
                "type": "p",
                "text": "Với `A and B`, bộ `(T,T), (F,T), (T,F)` cho thấy ảnh hưởng riêng của A rồi B so với ca đầu. "
                "Để xét đủ tổ hợp đầu vào cần thêm `(F,F)`. Khi A sai, Python bỏ qua việc đánh giá B.",
            },
        ],
        "project_application": {
            "summary": "**Lab 4** ghi nhận độ phủ lệnh 94,37% và độ phủ nhánh 83,78% trên mã ứng dụng.",
            "bullets": [
                "`coverage.py` ghi 11.252/11.923 lệnh và 3.006/3.588 nhánh. Còn 671 lệnh và 582 nhánh chưa phủ, chênh lệch 10,59 điểm phần trăm.",
                "Độ phủ gộp là `(11.252 + 3.006) / (11.923 + 3.588)` = 14.258/15.511 = 91,92% theo số phần tử.",
                "Xem các nhánh thiếu trong báo cáo trước khi chọn ca lỗi và trả sớm. Các tỷ lệ trên chưa chứng minh MC/DC hoặc độ phủ của mã LLM sinh.",
            ],
        },
    },
]
