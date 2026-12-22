"""Câu hỏi bổ sung 23–40, kèm đường đi cơ sở và tình huống kiểm thử hệ thống."""

_GROUP_C = "Nhóm C — Kỹ thuật Hộp trắng, CFG & Bài tập giải chi tiết (Câu 23–29)"
_GROUP_D = "Nhóm D — Tích hợp, Hiệu năng, Automation, CI/CD, AI & Microservices (Câu 30–40)"


def _question(number, topic, question, blocks, summary, bullets):
    return {
        "id": f"S-{number:02d}",
        "number": number,
        "part": "part3",
        "group": _GROUP_C if number <= 29 else _GROUP_D,
        "topic": topic,
        "question": question,
        "theory_blocks": blocks,
        "project_application": {"summary": summary, "bullets": bullets},
    }


def _p(text):
    return {"type": "p", "text": text}


def _steps(*items):
    return {"type": "steps", "items": list(items)}


def _table(caption, headers, rows):
    return {"type": "table", "headers": headers, "rows": rows, "caption": caption}


def _formula(text, note):
    return {"type": "formula", "text": text, "note": note}


def _callout(title, text):
    return {"type": "callout", "title": title, "text": text}


PART3_B_QUESTIONS = [
    _question(
        23,
        "Cyclomatic Complexity · McCabe",
        "Độ phức tạp chu trình (Cyclomatic Complexity) là gì? Trình bày các công thức tính V(G) và ý nghĩa đối với số Test Case tối thiểu trong Basis Path Testing.",
        [
            _p("Độ phức tạp chu trình đo số chiều của không gian đường đi độc lập trên đồ thị luồng điều khiển (CFG). Quy ước dưới đây dùng một hàm, đồ thị liên thông, một nút vào và một nút ra chung cho mọi lệnh trả về."),
            _table(
                "Ba cách tính trên cùng mô hình luồng điều khiển",
                ["Công thức", "Ký hiệu và điều kiện", "Ví dụ"],
                [
                    ["V(G) = E − N + 2", "E là số cạnh có hướng, N là số nút, kể cả vào và ra. Đếm trên CFG trước khi nối cạnh ảo từ ra về vào.", "11 − 9 + 2 = 4"],
                    ["V(G) = P + 1", "P là số nút quyết định hai ngả. Nếu một nút có k lối ra, cộng k − 1 thay cho 1.", "3 + 1 = 4"],
                    ["V(G) = R", "Với cách vẽ phẳng không có cạnh cắt nhau, đếm mọi miền kín và cả miền ngoài.", "3 miền trong + 1 miền ngoài = 4"],
                ],
            ),
            _table(
                "Các khoảng McCabe thường dùng để ưu tiên rà soát, mang tính tham khảo",
                ["V(G)", "Diễn giải", "Hành động nên cân nhắc"],
                [
                    ["1–10", "Luồng tương đối đơn giản, rủi ro cấu trúc thấp.", "Kiểm tra các đường cơ sở và biên dữ liệu."],
                    ["11–20", "Nhiều nhánh hơn, rủi ro vừa.", "Rà soát điều kiện, tăng kiểm thử tổ hợp và hồi quy."],
                    ["21–50", "Luồng phức tạp, rủi ro cao.", "Tách trách nhiệm, xác minh thay đổi bằng bộ hồi quy trước và sau."],
                    [">50", "Rất khó theo dõi đầy đủ bằng tay.", "Ưu tiên thiết kế lại và kiểm tra độc lập từng phần."],
                ],
            ),
            _p("Nếu mọi đường cơ sở đều khả thi và mỗi lần gọi đi một đường từ vào đến ra, cần ít nhất V(G) lần chạy độc lập để bao phủ một cơ sở. Một hàm kiểm thử tham số hóa có thể tạo nhiều lần chạy. Vòng lặp có thể sinh vô hạn đường cụ thể dù V(G) hữu hạn."),
            _callout("Lưu ý khi đếm", "Điều kiện ngắn mạch có thể được tách thành nhiều nút. Chọn cùng mức chi tiết cho cả ba cách tính. Ghi lại đường bất khả thi khi các điều kiện ràng buộc lẫn nhau."),
        ],
        "Hai hàm thật minh họa cách thay đổi số quyết định làm thay đổi quy mô bộ cơ sở.",
        [
            "`backend/app/modules/evaluation/provenance.py:68-80` có ba phép quyết định trong `tool_for`, nên V(G) = 4 khi coi mỗi phép kiểm tra thành viên là một quyết định.",
            "`backend/app/modules/auth/repository.py:44-48` chỉ rẽ nhánh theo `lock`, nên V(G) = 2. Cần thử cả đọc thường và đọc có yêu cầu khóa.",
        ],
    ),
    _question(
        24,
        "Statement · Branch · Condition · MC/DC · Path",
        "Phân biệt Statement Coverage, Branch Coverage, Condition Coverage, MC/DC và Path Coverage. Phân tích quan hệ bao hàm giữa các tiêu chí.",
        [
            _formula("Độ phủ = 100 × Số phần tử mục tiêu đã thực hiện / Tổng số phần tử mục tiêu", "Phải xác định phần tử, phạm vi, quy tắc loại trừ và công cụ đo. Nếu không có phần tử áp dụng, báo N/A theo quy ước của báo cáo."),
            _table(
                "Cùng một đoạn mã, năm đơn vị quan sát khác nhau",
                ["Tiêu chí", "Phần tử cần phủ", "Điều có thể còn thiếu khi đạt 100%"],
                [
                    ["Statement", "Mỗi câu lệnh thực thi được chạy ít nhất một lần.", "Lối thoát sai của if không có else."],
                    ["Branch (Decision)", "Mỗi kết quả của quyết định, gồm cả lối đi ngầm. Với if nhị phân cần đúng và sai.", "Một điều kiện con luôn bị che hoặc chưa đổi giá trị."],
                    ["Condition", "Mỗi điều kiện nguyên tử được đánh giá cả đúng lẫn sai.", "Kết quả toàn biểu thức có thể không đổi."],
                    ["MC/DC", "Mỗi điều kiện cho thấy ảnh hưởng độc lập đến quyết định qua một cặp ca, đồng thời phủ các kết quả quyết định và điều kiện.", "Một số tổ hợp hoặc chuỗi nhiều quyết định vẫn thiếu."],
                    ["Path", "Mỗi đường từ vào đến ra khả thi trong mô hình đã chọn.", "Dữ liệu khác trên cùng đường. Vòng lặp không chặn có thể làm số đường vô hạn."],
                ],
            ),
            _table(
                "Quan hệ khi xét cùng đồ thị, cùng miền khả thi và các khối có thể tới được",
                ["Quan hệ", "Kết luận", "Giải thích"],
                [
                    ["Branch ⇒ Statement", "Có với CFG thông thường có quyết định.", "Đi hết các lối ra sẽ đi qua mọi khối có thể tới. Chiều ngược sai với if không có else."],
                    ["Condition ⇔ Branch", "Không bao hàm nhau nói chung.", "Điều kiện có thể đổi mà quyết định giữ nguyên, hoặc quyết định đổi chỉ nhờ một điều kiện."],
                    ["MC/DC ⇒ Condition và Decision", "Có.", "Các cặp chứng minh ảnh hưởng độc lập buộc từng điều kiện và quyết định đổi kết quả."],
                    ["Path ⇒ Branch ⇒ Statement", "Có với các nhánh khả thi trên CFG tương ứng.", "Đi hết mọi đường bao gồm mọi cạnh khả thi. Phủ cạnh chưa chắc phủ mọi cách ghép cạnh."],
                    ["Path và MC/DC", "Không mặc nhiên suy ra nhau.", "CFG gộp cả biểu thức thành một nút có thể che điều kiện con. MC/DC cục bộ không yêu cầu mọi chuỗi quyết định."],
                ],
            ),
            _p("Ví dụ với phép AND của A, B được đánh giá đầy đủ, hai ca (Đ, S) và (S, Đ) phủ cả hai giá trị mỗi điều kiện nhưng quyết định luôn sai. Hai ca (Đ, Đ) và (S, Đ) đổi kết quả quyết định nhưng B luôn đúng. Khi ngôn ngữ đánh giá ngắn mạch, phải ghi nhận điều kiện thực sự được tính."),
            _table(
                "MC/DC dạng giữ nguyên các điều kiện còn lại cho quyết định A AND B",
                ["Ca", "A", "B đầu vào", "Kết quả", "Cặp chứng minh"],
                [
                    ["T1", "Đúng", "Đúng", "Đúng", "Mốc chung"],
                    ["T2", "Sai", "Đúng", "Sai", "T1 và T2 cô lập A"],
                    ["T3", "Đúng", "Sai", "Sai", "T1 và T3 cô lập B"],
                ],
            ),
        ],
        "Phải đọc đúng tên phép đo trước khi diễn giải số của Lab 3.",
        [
            "Theo `docs/testing/lab4/Lab4_Test_Execution_And_Defect_Report.md:85-87`, câu lệnh đạt 11.252/11.923 (94,37%), nhánh đạt 3.006/3.588 (83,78%). Còn 671 câu lệnh và 582 nhánh chưa phủ.",
            "Độ phủ kết hợp 14.258/15.511 = 91,92% dùng tổng hai tử số và hai mẫu số. Các con số này chưa xác minh MC/DC hoặc độ phủ toàn bộ đường đi.",
            "Với `backend/app/modules/execution/service.py:172-175`, có thể lần lượt thay đổi tình trạng thiếu mã và cờ đủ điều kiện để kiểm chứng từng nguyên nhân từ chối.",
        ],
    ),
    _question(
        25,
        "Basis Path Testing · Đường đi độc lập",
        "Trình bày kỹ thuật Basis Path Testing và quy trình xác định tập đường đi độc lập tuyến tính.",
        [
            _p("Biểu diễn mỗi đường đi bằng một vectơ đếm số lần đi qua từng cạnh theo cùng thứ tự. Một đường độc lập với các đường đã chọn khi vectơ của nó không biểu diễn được bằng tổ hợp tuyến tính của các vectơ trước."),
            _steps(
                "**Dựng CFG.** Gom câu lệnh chạy tuần tự thành khối, đánh số nút, ghi điều kiện lên cạnh và nối các lệnh return vào một nút ra chung. Ghi rõ cách xử lý ngoại lệ và ngắn mạch.",
                "**Tính V(G).** Đếm E, N rồi kiểm tra chéo bằng số quyết định. Đây là kích thước cơ sở cần tìm trên đồ thị.",
                "**Chọn các đường độc lập.** Lấy một đường vào–ra làm mốc. Mỗi lần thay đổi một lựa chọn để lấy thêm cạnh chưa xuất hiện. Nếu không dễ nhận biết, lập ma trận đường × cạnh và kiểm tra hạng có tăng.",
                "**Hiện thực bằng dữ liệu.** Kết hợp điều kiện dọc đường, tìm đầu vào và trạng thái làm chúng đồng thời đúng. Xác định kỳ vọng độc lập, chạy và đối chiếu vết đi. Nếu đường mâu thuẫn, chứng minh lý do rồi xét đường khác.",
            ),
            _table(
                "Ví dụ hai quyết định nhị phân A rồi B, luôn tới cả hai nút",
                ["Đường", "A", "B", "Đóng góp"],
                [
                    ["P1", "Sai", "Sai", "Đường mốc."],
                    ["P2", "Đúng", "Sai", "Thêm cạnh đúng tại A."],
                    ["P3", "Sai", "Đúng", "Thêm cạnh đúng tại B."],
                    ["P4", "Đúng", "Đúng", "Với hai nhánh hội tụ trước quyết định kế, vectơ P4 = P2 + P3 − P1."],
                ],
            ),
            _p("Ví dụ có V(G) = 2 + 1 = 3. P4 có thể cần thiết cho nghiệp vụ dù phụ thuộc tuyến tính. Thêm cạnh mới là điều kiện đủ thuận tiện để chứng minh độc lập, không phải phép kiểm duy nhất."),
        ],
        "Trong `tool_for`, mỗi nhánh trả về sớm khiến những điều kiện phía sau không còn được xét.",
        [
            "Dùng `backend/app/modules/evaluation/provenance.py:68-80` để lấy đường mốc đi qua ba lần sai rồi chọn lần lượt từng nhánh trả về sớm.",
            "Đối chiếu cả tên công cụ và phiên bản. Một ca đi đúng cạnh vẫn có thể trả phiên bản sai nếu chỉ kiểm tra tên.",
        ],
    ),
    _question(
        26,
        "Bài tập CFG · tool_for · Basis Path",
        "Hãy xây dựng một hàm có ít nhất 3 điểm quyết định, vẽ CFG, tính V(G) và thiết kế các Test Case theo kỹ thuật Basis Path Testing.",
        [
            _p("Chọn hàm thực tế `tool_for(metric, runtime_tool_version)` của đồ án. Hàm gắn tên công cụ và phiên bản vào nguồn gốc của chỉ số. Mỗi phép kiểm tra thành viên được coi là một quyết định nhị phân, chỉ xét luồng trả về bình thường."),
            {
                "type": "code",
                "lang": "python",
                "code": '''def tool_for(metric: MetricName, runtime_tool_version: str | None) -> dict[str, str | None]:
    """Static metrics are computed here with Python's ast / schema validator; runtime metrics name the runner tool."""
    if metric in _RUNTIME_TOOLS:
        return {"name": _RUNTIME_TOOLS[metric], "version": runtime_tool_version}
    if metric in {
        MetricName.GENERATION_SUCCESS_RATE,
        MetricName.GENERATION_SUCCESS,
        MetricName.STRUCTURAL_VALIDITY,
    }:
        return {"name": "tql-evaluator", "version": EVALUATOR_VERSION}
    if metric == MetricName.ASSERTION_QUALITY:
        return {"name": "human-rubric+python-ast", "version": _STATIC_TOOL[1]}
    return {"name": _STATIC_TOOL[0], "version": _STATIC_TOOL[1]}''',
                "caption": "Trích 13 dòng từ backend/app/modules/evaluation/provenance.py:68-80, bỏ dấu định dạng quanh ast trong docstring.",
            },
            {"type": "diagram", "name": "cfg_tool_for", "caption": "CFG của tool_for có một nút vào, ba quyết định, bốn khối return và một nút ra chung."},
            _p("Ký hiệu 1 là vào, 2 xét công cụ runtime, 3 trả công cụ runtime, 4 xét nhóm sinh hoặc cấu trúc, 5 trả evaluator, 6 xét chất lượng assertion, 7 trả rubric, 8 trả công cụ tĩnh và 9 là ra. Sáu cạnh rẽ nhánh, một cạnh vào và bốn cạnh về đích cho E = 11."),
            _formula("V(G) = 11 - 9 + 2 = 3 + 1 = 4", "N = 9, E = 11, P = 3. Nếu vẽ phẳng có ba miền trong và một miền ngoài. Mỗi đường dưới đây có một cạnh vào khối return riêng."),
            _table(
                "Bốn ca cơ sở. Tên metric viết tắt tiền tố MetricName, phiên bản runtime là dữ liệu thử",
                ["Ca", "Đường qua nút", "Quyết định", "metric, runtime_tool_version", "Kỳ vọng name và version"],
                [
                    ["P1", "1 → 2 → 3 → 9", "Đ", "LINE_COVERAGE, '7.17.1'", "coverage.py, '7.17.1'"],
                    ["P2", "1 → 2 → 4 → 5 → 9", "S, Đ", "STRUCTURAL_VALIDITY, None", "tql-evaluator, EVALUATOR_VERSION"],
                    ["P3", "1 → 2 → 4 → 6 → 7 → 9", "S, S, Đ", "ASSERTION_QUALITY, None", "human-rubric+python-ast, _STATIC_TOOL[1]"],
                    ["P4", "1 → 2 → 4 → 6 → 8 → 9", "S, S, S", "SYNTAX_VALIDITY, None", "python-ast, _STATIC_TOOL[1]"],
                ],
            ),
            _p("Bốn đường phủ hai kết quả của mỗi quyết định. Để kiểm tra dữ liệu ánh xạ, bổ sung các metric khác cùng nhánh và trường hợp phiên bản runtime bằng None. Đặc biệt, truyền phiên bản runtime giả cho nhánh tĩnh để phát hiện dùng nhầm nguồn phiên bản."),
        ],
        "Kết quả mong đợi lấy từ bảng ánh xạ của mô-đun đánh giá.",
        [
            "`backend/app/modules/evaluation/provenance.py:17` khai báo `EVALUATOR_VERSION` là `tql-evaluator/1.2.0`. Các dòng 53–60 ánh xạ `LINE_COVERAGE` sang `coverage.py` và công cụ tĩnh sang `python-ast` cùng phiên bản Python.",
            "`backend/app/modules/evaluation/models.py:29-40` định nghĩa các metric dùng cho P1–P4. `SYNTAX_VALIDITY` đi đến nhánh mặc định, khác với `STRUCTURAL_VALIDITY`.",
            "Tên công cụ trong metadata chưa chứng minh runner đã chạy. Cần kiểm tra bằng chứng đo trước khi diễn giải giá trị runtime.",
        ],
    ),
    _question(
        27,
        "Bài tập Statement và Branch · user_by_email",
        "Hãy cho ví dụ chứng minh đạt 100% Statement Coverage nhưng chưa đạt 100% Branch Coverage. Bổ sung Test Case để đạt 100% Branch Coverage.",
        [
            {
                "type": "code",
                "lang": "python",
                "code": '''def user_by_email(self, email: str, lock: bool = False) -> User | None:
    query = select(User).where(User.email == email)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return self.db.scalar(query)''',
                "caption": "Phương thức AuthRepository.user_by_email tại backend/app/modules/auth/repository.py:44-48, bỏ thụt lề của lớp.",
            },
            _p("Chỉ tính thân hàm theo mô hình bốn câu lệnh thực thi ở dòng 45–48, không tính dòng khai báo. Quyết định tại dòng 46 có cạnh đúng tới 47 và cạnh sai đi thẳng tới 48 dù không viết else."),
            _table(
                "Giả sử cùng một email đã có người dùng. Hai cột cuối là độ phủ tích lũy",
                ["Ca", "Đầu vào", "Các dòng đi qua", "Điều kiện kiểm tra", "Statement", "Branch"],
                [
                    ["TC1", "lock=True", "45 → 46 → 47 → 48", "Trả đúng người dùng, truy vấn có FOR UPDATE và populate_existing=True.", "4/4 = 100%", "1/2 = 50%"],
                    ["TC2", "lock=False", "45 → 46 → 48", "Trả đúng người dùng, truy vấn không yêu cầu khóa.", "4/4 = 100%", "2/2 = 100%"],
                ],
            ),
            _p("TC1 chạy mọi câu lệnh nhưng chưa đi cạnh 46 → 48. TC2 nếu chạy riêng chỉ đi 3/4 câu lệnh và 1/2 nhánh. Khi hợp hai vết, cả hai tỷ lệ đạt 100%. Đây là phép đếm cục bộ theo mã, không phải kết quả đo toàn tệp."),
        ],
        "Khi kiểm thử repository, cần phân biệt ý định tạo truy vấn với hiệu lực khóa thật.",
        [
            "Tại `backend/app/modules/auth/repository.py:44-48`, có thể thu truy vấn truyền vào `self.db.scalar` và biên dịch theo PostgreSQL để kiểm tra `FOR UPDATE` cho từng ca.",
            "Để kiểm tra cạnh tranh, dùng hai giao dịch PostgreSQL độc lập và giới hạn thời gian chờ. Kết quả trên SQLite chưa xác minh khóa hàng của PostgreSQL.",
            "Bổ sung email không tồn tại để xác nhận trả `None`. Đây là lớp dữ liệu mới dù không tạo thêm nhánh trong hàm.",
        ],
    ),
    _question(
        28,
        "Loop Testing · Vòng lặp đơn và lồng nhau",
        "Trình bày kỹ thuật Loop Testing đối với vòng lặp đơn và vòng lặp lồng nhau. Nếu số lần lặp tối đa rất lớn thì xử lý như thế nào?",
        [
            _p("Xác định biến điều khiển, điều kiện dừng, bước cập nhật, giới hạn n và bất biến sau mỗi lượt. Với n đủ lớn, chọn m đại diện thỏa 2 < m < n − 1. Khi n nhỏ, gộp các mốc trùng nhau."),
            _table(
                "Bảy mốc của vòng lặp đơn với ví dụ n = 10.000 bản ghi dữ liệu",
                ["Số lượt yêu cầu", "Ví dụ", "Lỗi cần tìm và kỳ vọng"],
                [
                    ["0", "0", "Kiểm tra bỏ qua thân vòng và quy tắc dữ liệu rỗng. CSV chỉ có tiêu đề phải bị từ chối."],
                    ["1", "1", "Khởi tạo đúng, xử lý phần tử đầu duy nhất."],
                    ["2", "2", "Phát hiện lỗi tăng chỉ số, lặp lại hoặc bỏ qua phần tử thứ hai."],
                    ["m", "5.000", "Kiểm tra tích lũy, thứ tự, dữ liệu giữa dãy và điều kiện dừng sớm."],
                    ["n−1", "9.999", "Không kết thúc sớm một phần tử."],
                    ["n", "10.000", "Xử lý đủ giới hạn cho phép."],
                    ["n+1", "10.001", "Đầu vào vượt trần phải bị từ chối theo chính sách, không ghi lô dở dang."],
                ],
            ),
            _steps(
                "Với vòng lồng nhau, giữ các vòng ngoài ở số lượt nhỏ nhất vẫn tới được vòng trong. Thử các mốc của vòng sâu nhất trước.",
                "Dịch dần ra ngoài. Giữ vòng trong ở số lượt điển hình và các vòng ngoài còn lại ở mức nhỏ nhất. Kiểm tra biến đếm, bộ tích lũy được đặt lại giữa các lượt ngoài.",
                "Thêm trường hợp biên kết hợp, chẳng hạn dòng cuối có cột cuối sai, một vòng rỗng, dừng giữa lô hoặc nhiều vòng cùng gần trần.",
            ),
            _p("Khi n rất lớn, tách phép kiểm giới hạn để thử bằng bộ đếm giả và dùng dữ liệu sinh tuần tự. Với kích thước lô k, thử k−1, k, k+1 và nhiều lô có phần dư. Chạy riêng phép thử gần n thật, theo dõi bộ nhớ, thời gian, timeout, khả năng hủy và dọn dữ liệu. Mô phỏng chỉ chứng minh logic biên."),
        ],
        "Hai giới hạn khác nhau của đồ án cần hai loại phép thử.",
        [
            "`backend/app/modules/datasets/csv_import.py:92-111` kiểm tra số dòng trước khi thêm và từ chối nếu không có dòng dữ liệu. `MAX_ROWS = 10_000` nằm tại `backend/app/modules/datasets/constants.py:5`.",
            "`frontend/src/features/experiments/matrix-calculator.js` giới hạn 1.000 lượt dự kiến. Kiểm tra 999, 1.000, 1.001 bằng tính toán ma trận, không cần gọi dịch vụ LLM thật.",
            "Khi thử tải bằng dữ liệu theo lô, giữ riêng giới hạn 20 MiB của CSV. So sánh tổng số dòng, dòng đầu và cuối mỗi lô để phát hiện mất hoặc lặp bản ghi.",
        ],
    ),
    _question(
        29,
        "Branch Coverage · Lỗi logic nghiệp vụ",
        "Tại sao đạt 100% Branch Coverage vẫn có thể tồn tại lỗi logic nghiệp vụ? Đề xuất chiến lược khắc phục.",
        [
            _p("Bao phủ nhánh cho biết mỗi lối ra trong mã hiện hữu đã được đi qua. Chỉ số này không đánh giá tính đầy đủ của đặc tả, độ đa dạng dữ liệu hay khả năng phát hiện kết quả sai của assertion."),
            _table(
                "Năm cơ chế khiến lỗi lọt qua bộ ca phủ đủ nhánh",
                ["Nguyên nhân", "Phản ví dụ", "Kiểm tra bổ sung"],
                [
                    ["1. Thiếu yêu cầu hoặc nhánh", "Không có mã xuất trường bắt buộc nên cũng không có nhánh báo thiếu.", "Rà soát SRS và hợp đồng, truy vết tới kiểm tra từng trường."],
                    ["2. Sai toán tử hoặc hằng số", "Dùng x > 100 thay vì x ≥ 100. Hai ca 99 và 101 vẫn phủ hai nhánh.", "Thêm 100, thử đột biến toán tử và xác nhận giá trị đầu ra."],
                    ["3. Tổ hợp logic ngắn mạch", "Với A hoặc B, hai ca (Đ, S) và (S, S) chưa chứng minh B có thể cho phép thao tác.", "Thêm (S, Đ), dùng bảng quyết định và MC/DC để cô lập từng điều kiện."],
                    ["4. Dữ liệu thực tế", "Giá trị NaN hoặc ký tự surrogate đơn lẻ đi vào lối phân tích dữ liệu quen thuộc.", "Thử lớp bất thường, thuộc tính sau chuẩn hóa và hậu điều kiện lưu trữ."],
                    ["5. Trạng thái bất đồng bộ", "Phản hồi cũ đến sau một lượt mới hoặc worker báo kết quả sau yêu cầu hủy.", "Điều khiển thứ tự sự kiện, dùng đồng hồ giả, kiểm tra tính nhất quán cuối cùng."],
                ],
            ),
            _p("Kết hợp rà soát SRS, hộp đen và hộp trắng. Viết kỳ vọng độc lập rồi tạo các thay đổi nhỏ có kiểm soát trên mã được phép kiểm thử. Nếu một đột biến làm đổi hành vi mà bộ ca vẫn đạt, kiểm tra xem còn thiếu dữ liệu, đường đi hay assertion."),
            _formula("Mutation score = 100 × Số đột biến bị phát hiện / Số đột biến hợp lệ không tương đương được xét", "Công bố cách xử lý đột biến tương đương, không chạy được và hết giờ. Chỉ diễn giải khi có kết quả đo hợp lệ."),
        ],
        "Lỗi thực tế chỉ ra các lớp kiểm thử cần bổ sung cho chỉ số độ phủ.",
        [
            "`SYS-001` thiếu `end_lineno` ở `backend/app/modules/sources/policy.py:44-48`. Cần kiểm tra schema phản hồi cả dán mã và tải tệp.",
            "`UD-008` ở `backend/app/modules/datasets/csv_import.py:114-133` liên quan đến dữ liệu CSV chứa `NaN` hoặc surrogate đơn lẻ. Giữ ca âm bên cạnh ca hợp lệ.",
            "`SYS-016` liên quan việc hiển thị tỷ lệ đạt dạng số sau `TIMEOUT`. Cần xác minh trạng thái giao diện, đồng thời giữ runtime `N/A` nếu `SANDBOX_DISABLED` chặn thực thi.",
        ],
    ),
    _question(
        30,
        "Integration Testing · Stub và Driver",
        "So sánh Top-down, Bottom-up và Big Bang Integration Testing. Stub và Driver có vai trò gì trong từng phương pháp?",
        [
            _p("Kiểm thử tích hợp tập trung vào cách các thành phần trao đổi dữ liệu, thứ tự gọi, lỗi và giao dịch. **Stub** thay thành phần được gọi để trả kết quả có kiểm soát. **Driver** đóng vai bên gọi, cấp đầu vào, kích hoạt và thu kết quả khi tầng trên chưa sẵn sàng."),
            _table(
                "Ghép dần theo chiều phụ thuộc hoặc ghép toàn bộ",
                ["Chiến lược", "Cách tích hợp", "Thành phần hỗ trợ", "Ưu điểm", "Hạn chế"],
                [
                    ["Top-down", "Bắt đầu từ điều phối hoặc giao diện, thay dần các tầng dưới.", "Stub giả lập repository, API hoặc dịch vụ con.", "Kiểm tra sớm luồng nghiệp vụ, điều hướng và hợp đồng tầng trên.", "Stub có thể lệch hành vi thật, lỗi hạ tầng lộ muộn."],
                    ["Bottom-up", "Kiểm tra các cụm mức thấp trước, ghép dần lên service rồi giao diện.", "Driver gọi cụm thấp, tạo dữ liệu và thu kết quả.", "Khoanh vùng tốt lỗi truy vấn, chuyển đổi dữ liệu và giao dịch.", "Chậm có luồng người dùng hoàn chỉnh, phải bảo trì driver."],
                    ["Big Bang", "Khi đủ thành phần thì ghép và chạy cùng lúc.", "Ít cần stub hoặc driver nội bộ, vẫn có thể giả lập dịch vụ ngoài.", "Thiết lập ghép từng bước ít hơn cho hệ nhỏ ổn định.", "Phát hiện lỗi tích hợp muộn, nhiều nguyên nhân đồng thời, khó cô lập."],
                ],
            ),
            _callout("Sandwich hoặc Hybrid", "Chạy từ trên xuống và từ dưới lên song song rồi thay thế các thành phần giả ở điểm gặp. Chốt hợp đồng trước, dùng cùng bộ dữ liệu đối chiếu với phụ thuộc thật để giảm sai lệch."),
        ],
        "Có thể mô tả chiến lược tích hợp của đồ án theo kiểu Sandwich quanh tầng service.",
        [
            "Từ trên xuống, thử `router → service` với phản hồi xác định từ `MockLLMAdapter` tại `backend/app/infrastructure/llm/mock.py:68` để quan sát đầu ra, lỗi và số lần gọi.",
            "Từ dưới lên, dùng pytest làm driver cho repository và adapter. Phân biệt kiểm tra bằng SQLite với các ca `backend/tests/live` dùng PostgreSQL, Redis và Mailpit.",
            "Ghép tại API bằng `e2e_tests/helpers/client.py:132` và các kịch bản `e2e_tests/api`, sau đó kiểm tra một số hành trình từ trình duyệt tới dữ liệu lưu.",
        ],
    ),
    _question(
        31,
        "Load · Stress · Spike · Endurance",
        "Phân biệt Load Testing, Stress Testing, Spike Testing và Endurance Testing. Cho ví dụ thực tế đối với từng loại.",
        [
            _table(
                "Bốn dạng tải, bốn câu hỏi cần trả lời. Mức tải dưới đây là ví dụ thiết kế",
                ["Loại", "Dạng tải", "Câu hỏi và chỉ số", "Ví dụ"],
                [
                    ["Load", "Tăng dần tới tải dự kiến rồi giữ ổn định.", "Có đạt mục tiêu ở tải bình thường và cao điểm? Đo p95, thông lượng, tỷ lệ lỗi.", "Giữ 20 người dùng đăng nhập, mở dự án và đọc báo cáo theo tỷ lệ sử dụng dự kiến."],
                    ["Stress", "Tăng từng bậc vượt công suất rồi hạ tải.", "Điểm bão hòa ở đâu, có từ chối an toàn và phục hồi? Đo độ dài hàng đợi và thời gian hồi phục.", "Tăng tốc độ tạo việc cho đến khi worker xử lý chậm hơn tốc độ nhận."],
                    ["Spike", "Tải tăng hoặc giảm đột ngột trong thời gian ngắn.", "Hệ thống chịu sốc ra sao? Theo dõi p99, lỗi tức thời, tốc độ mở rộng và số lần thử lại.", "Từ 20 lên 200 yêu cầu gần đồng thời rồi trở lại 20, mô phỏng một lớp cùng nộp bài."],
                    ["Endurance (Soak)", "Giữ tải đại diện liên tục nhiều giờ hoặc ngày.", "Có rò tài nguyên hoặc suy giảm dần? Theo dõi RAM, kết nối, độ trễ và tồn đọng theo thời gian.", "Duy trì tải ổn định 8 giờ, lặp chu kỳ tạo việc, xem kết quả và hủy việc."],
                ],
            ),
            _p("Giữ nhất quán tỷ lệ nghiệp vụ, dữ liệu, thời gian suy nghĩ và cấu hình. Đo cả giai đoạn hồi phục, tách thời gian API nhận việc khỏi thời gian người dùng chờ kết quả cuối cùng."),
        ],
        "Đồ án có hai điểm đo riêng là API đồng bộ và hàng đợi xử lý nền.",
        [
            "`NFR-PERF-001` tại `docs/requirements/traceability.md:163` đặt p95 ≤ 3 giây với 20 người dùng đồng thời cho đăng nhập, mở dự án và đọc báo cáo. Phép đo trên máy thí điểm còn chờ xác minh.",
            "Với worker, đo thời gian nằm hàng đợi, số lượt hoàn thành mỗi phút và tồn đọng sau đỉnh. Dùng adapter giả mô phỏng giới hạn tần suất để tránh tiêu phí dịch vụ thật.",
            "`backend/app/modules/generation/service.py:677-691` kiểm tra thời gian chờ và `PROVIDER_PAUSED`. Xác nhận không gọi dồn trong thời gian chờ và đo nhịp phục hồi sau đó.",
        ],
    ),
    _question(
        32,
        "Static Testing · Dynamic Testing",
        "So sánh Static Testing và Dynamic Testing. Phân tích khả năng phát hiện lỗi của từng phương pháp.",
        [
            _table(
                "Hai nguồn bằng chứng bổ trợ nhau",
                ["Khía cạnh", "Kiểm thử tĩnh", "Kiểm thử động"],
                [
                    ["Nguyên lý", "Rà soát hoặc phân tích sản phẩm công việc mà không thực thi đối tượng đang kiểm tra.", "Thực thi đối tượng với dữ liệu và môi trường xác định, so sánh quan sát với kỳ vọng."],
                    ["Đối tượng", "SRS, thiết kế, hợp đồng API, mã, cấu hình, ca kiểm thử.", "Hàm, mô-đun tích hợp, dịch vụ, giao diện hoặc hệ thống triển khai."],
                    ["Phương pháp", "Review, walkthrough, inspection, phân tích kiểu, cú pháp và luồng dữ liệu.", "Đơn vị, tích hợp, E2E, tải, phục hồi và kiểm thử thăm dò."],
                    ["Lỗi dễ tìm", "Yêu cầu mâu thuẫn, thiếu trường, sai kiểu, biến không dùng, mẫu mã thiếu an toàn.", "Sai kết quả, bế tắc, tranh chấp cập nhật, giao diện sai trạng thái, chậm hoặc rò bộ nhớ."],
                    ["Giới hạn", "Có thể cảnh báo nhầm, khó xác nhận thời gian đáp ứng và hành vi môi trường thật.", "Chỉ quan sát những dữ liệu và lịch thực thi đã tạo, có thể bỏ sót yêu cầu chưa viết."],
                    ["Thời điểm", "Bắt đầu từ lúc hình thành yêu cầu, lặp lại trên từng thay đổi.", "Bắt đầu khi có đơn vị chạy được, mở rộng theo mức tích hợp."],
                ],
            ),
            _p("Ví dụ một chương trình con có thể hợp lệ về cú pháp nhưng treo khi đầu ra vượt dung lượng ống truyền. Rà soát thứ tự chờ và đọc giúp phát hiện nguy cơ. Phép thử động có giới hạn thời gian với đầu ra lớn mới quan sát được hành vi tại môi trường thử."),
        ],
        "Kết hợp phân tích nguồn với kiểm chứng có kiểm soát của ứng dụng.",
        [
            "Tĩnh gồm `ast.parse` tại `backend/app/modules/sources/policy.py:103`, Ruff, mypy, ESLint và rà soát bí mật. Việc tạo AST thành công chưa chứng minh mã an toàn để chạy.",
            "Động gồm pytest, Vitest và Playwright trong `e2e_tests/browser`. `UD-003` ghi nhận nguy cơ bế tắc do đầu ra tiến trình con lớn tại `backend/app/infrastructure/sandbox/launcher.py:79-109`.",
            "Với `SYS-008`, kết hợp rà soát đệ quy trong `backend/app/core/logging.py:45-118` và ca động trong `backend/tests/unit/test_secret_redaction.py` bằng dữ liệu giả.",
        ],
    ),
    _question(
        33,
        "Bài tập hiệu năng · Bán vé 100.000 CCU",
        "Hãy đề xuất chiến lược kiểm thử hiệu năng cho hệ thống bán vé trực tuyến có 100.000 người dùng đồng thời.",
        [
            _p("Thống nhất 100.000 CCU là 100.000 phiên đồng thời trong đợt mở bán. Một phiên có thể đang đọc thông tin, chờ thanh toán hoặc chờ tới lượt. Cần mô hình hóa nhịp gửi yêu cầu, số người đến mỗi giây và mức tranh chấp ghế riêng biệt."),
            _formula("RPS trung bình ≈ CCU × Số yêu cầu mỗi chu kỳ / Thời gian một chu kỳ (giây)", "Ví dụ một chu kỳ gồm chờ, phản hồi và thao tác dài 10 giây với 2 yêu cầu thì 100.000 × 2 / 10 = 20.000 RPS. Tính lại theo số đo thực tế, tách lưu lượng tĩnh và API."),
            _steps(
                "**Dựng môi trường.** Dùng cấu hình tương đương sản xuất cho CDN, bộ cân bằng tải, ứng dụng, cache, hàng đợi và cơ sở dữ liệu. Tạo kho ghế, tài khoản giả và bộ mô phỏng thanh toán có độ trễ, lỗi và callback lặp.",
                "**Phân phối tải.** Dùng k6 hoặc JMeter với bộ điều phối, chia phiên theo máy phát, đồng bộ đồng hồ và tổng hợp histogram. Ví dụ 20 máy × 5.000 phiên sau khi hiệu chuẩn CPU và mạng từng máy. Theo dõi cả lượng yêu cầu định gửi nhưng máy phát bỏ lỡ.",
                "**Mô hình hóa hành vi.** Cho các phiên đi qua xem sự kiện, chọn ghế, giữ có hạn, thanh toán, xác nhận hoặc bỏ giỏ. Trộn sự kiện phổ biến và ít người mua, dùng tập ghế nóng riêng để tạo cạnh tranh có chủ đích.",
                "**Chạy theo pha.** Đo mốc tải nhỏ, tăng 10.000 → 50.000 → 100.000 CCU, giữ tải 30 phút, thử đỉnh mở bán đột ngột, tăng vượt ngưỡng có kiểm soát rồi giảm tải. Chạy bền riêng để phát hiện suy giảm tích lũy.",
                "**Đối soát và kết luận.** Liên kết mã đặt chỗ với thanh toán, vé và sổ tồn. So sánh từng pha, khoanh vùng nút nghẽn, điều chỉnh một tham số mỗi lần và chạy lại cùng kịch bản.",
            ),
            _table(
                "Ví dụ phân bổ 20.000 yêu cầu API mỗi giây ở pha ổn định",
                ["Nhóm yêu cầu", "Tỷ trọng", "RPS dự kiến", "Dữ liệu và kiểm tra"],
                [
                    ["Xem, tìm sự kiện", "55%", "11.000", "Phân bố lệch về sự kiện nóng, thử cache nóng và lạnh."],
                    ["Xem sơ đồ ghế", "25%", "5.000", "Theo dõi độ trễ cập nhật trạng thái ghế."],
                    ["Giữ hoặc nhả ghế", "12%", "2.400", "Tranh chấp cùng ghế, hết hạn, đặt lại sau nhả."],
                    ["Thanh toán", "5%", "1.000", "Dùng giao dịch giả, thử gửi lại sau mất phản hồi."],
                    ["Xác nhận, tra cứu vé", "3%", "600", "Đối chiếu trạng thái đơn, chủ vé và mã giao dịch."],
                ],
            ),
            _table(
                "KPI và SLA đề xuất cho bài tập, cần thống nhất trước khi đo",
                ["Chỉ số", "Mục tiêu minh họa", "Cách đánh giá"],
                [
                    ["CCU và RPS", "100.000 phiên, xấp xỉ 20.000 RPS theo giả thiết", "So tải đưa vào với thông lượng hoàn thành và độ dài hàng đợi."],
                    ["Độ trễ p95/p99", "Đọc ≤ 1/2 giây, giữ ghế ≤ 2/4 giây", "Tính phân vị theo endpoint và pha từ mẫu tổng hợp, tách thời gian cổng thanh toán."],
                    ["Tỷ lệ lỗi kỹ thuật", "< 0,1%", "Chia số lỗi ngoài dự kiến và timeout cho tổng yêu cầu. Báo riêng từ chối đúng vì hết vé."],
                    ["Toàn vẹn", "0 vé bán trùng, 0 ghi nợ lặp", "Đối soát ghế, giao dịch, vé và đặt chỗ hết hạn sau khi xử lý hết hàng đợi."],
                    ["DB pool", "Mức sử dụng ổn định < 80%, không hết kết nối", "Đo thời gian chờ lấy kết nối, chờ khóa, truy vấn chậm và deadlock."],
                    ["Autoscale và phục hồi", "Bổ sung năng lực trong 2 phút, hết tồn đọng trong 5 phút sau đỉnh", "Đo từ khi vượt ngưỡng đến khi instance sẵn sàng và p95 trở về mốc."],
                ],
            ),
            _callout("Bài kiểm tra quyết định về bán vượt tồn", "Cho 100 phiên cùng giữ ghế cuối. Chỉ một lượt được giữ thành công. Dùng giao dịch ngắn với SELECT ... FOR UPDATE và kiểm tra lại trạng thái, hoặc thao tác nguyên tử trong Redis có hạn giữ và mã chủ sở hữu. Duy trì ràng buộc duy nhất khi chốt vé ở cơ sở dữ liệu. Thử callback lặp và đến muộn sau khi ghế đã được cấp lại. Bất kỳ vé trùng nào cũng chặn phát hành dù độ trễ đạt."),
        ],
        "Bài bán vé minh họa cách đo tải và kiểm tra tính duy nhất. Quy mô mục tiêu của Test Quality Lab nhỏ hơn.",
        [
            "`docs/requirements/traceability.md:163` quy định 20 người dùng đồng thời và p95 ≤ 3 giây cho các thao tác được nêu. Chưa có bằng chứng đồ án chịu được 100.000 CCU.",
            "`docs/api/contracts/generation.md:24-29` yêu cầu cùng `project_id`, `request_id` và snapshot trả về công việc cũ khi gửi lại. Có thể kiểm tra đồng thời bằng cách đếm số job thực tạo.",
            "Theo dõi riêng độ trễ HTTP 202, thời gian chờ worker và tốc độ hoàn thành. Tách trường hợp `PROVIDER_PAUSED` khỏi lỗi hạ tầng.",
        ],
    ),
    _question(
        34,
        "Bài tập Go-Live · Ngân hàng điện tử",
        "Hãy xây dựng chiến lược kiểm thử toàn diện cho hệ thống ngân hàng điện tử trước khi Go-Live.",
        [
            _p("Ưu tiên các hành trình có khả năng làm sai tiền, sai chủ thể hoặc gián đoạn giao dịch. Lập ma trận yêu cầu, rủi ro, kiểm tra, bằng chứng và người ký nhận. Sử dụng môi trường được phép thử, tài khoản giả, dữ liệu tổng hợp và đối tác thanh toán mô phỏng."),
            _table(
                "Năm trụ cột và căn cứ quyết định phát hành",
                ["Trụ cột", "Kịch bản và kỹ thuật", "Bằng chứng chấp nhận đề xuất"],
                [
                    ["1. Chức năng và đối soát ACID", "Chuyển tiền nội bộ, liên ngân hàng, phí, hạn mức, làm tròn, gửi trùng và hai lệnh đồng thời. Thử ngắt giữa ghi nợ và ghi có.", "Giao dịch nguyên tử, bảo toàn bất biến số dư, cô lập cập nhật cạnh tranh, dữ liệu đã xác nhận vẫn còn sau khởi động lại. Sổ cái và sao kê khớp."],
                    ["2. Bảo mật và quyền riêng tư", "Rà soát theo OWASP, kiểm tra MFA, thời hạn phiên, phân quyền từng đối tượng (IDOR), che dữ liệu và nhật ký. Đánh giá phạm vi PCI DSS nếu có dữ liệu thẻ.", "Đúng chủ thể, đúng quyền, mã xác thực chỉ dùng một lần, không lộ dữ liệu. Rủi ro nghiêm trọng đã xử lý và được kiểm tra lại."],
                    ["3. Hiệu năng cao điểm", "Mô phỏng ngày trả lương, nộp phí và đỉnh đăng nhập. Đo tải ổn định, tăng sốc, chịu đựng và tải kéo dài.", "Đạt p95, p99, TPS và tỷ lệ lỗi đã thỏa thuận theo từng giao dịch. Đối soát không có chênh lệch sau tải."],
                    ["4. Phục hồi, DR và idempotency", "Chuyển dự phòng khi đang chuyển tiền, mất phản hồi sau ghi nhận, callback trễ, gửi lại cùng định danh, khôi phục bản sao lưu.", "Chỉ hạch toán một lần. Đo thời gian khôi phục (RTO), mức mất dữ liệu tối đa (RPO) và kiểm chứng sổ cái sau phục hồi."],
                    ["5. UX và khả năng tiếp cận", "Thử xác nhận người nhận, số tiền, phí, thông báo đang xử lý. Rà soát WCAG với bàn phím, trình đọc màn hình, phóng to và tương phản.", "Người dùng xác nhận đúng giao dịch, nhận biết trạng thái chờ, có thể tra cứu và hoàn thành luồng bằng công nghệ hỗ trợ."],
                ],
            ),
            _p("**Ca đối soát mẫu** cho hai tài khoản có 1.000.000 và 200.000 đồng. Chuyển 300.000 đồng không phí, làm mất phản hồi sau khi ghi nhận rồi gửi lại cùng mã giao dịch. Kỳ vọng số dư 700.000 và 500.000 đồng, tổng vẫn 1.200.000, chỉ một cặp bút toán và một giao dịch hoàn tất."),
            _callout("Go/No-Go", "Dừng nếu còn sai lệch tiền, truy cập trái quyền, ghi nợ lặp hoặc chưa chứng minh được phục hồi bắt buộc. Trước khi mở rộng, cần nghiệm thu nghiệp vụ, kết quả rà soát an toàn, kế hoạch giám sát, đối soát và diễn tập quay lui có người phụ trách."),
        ],
        "Đồ án cung cấp ví dụ về quyền sở hữu và tính nhất quán để minh họa phương pháp. Đây không phải chứng nhận ngân hàng.",
        [
            "`FR-AUT-004` tại `docs/requirements/traceability.md:34` yêu cầu trả `404 NOT_FOUND` khi truy cập dự án của người khác. Kiểm tra cả API đọc, sửa và xuất.",
            "`SYS-008` nhắc kiểm tra bí mật trong JSON lồng nhau và đầu ra CSV. `FR-AUT-005` minh họa liên kết dùng một lần, khác với MFA phê duyệt chuyển tiền.",
            "`docs/api/contracts/generation.md:27-29` minh họa chống tạo trùng khi gửi lại cùng yêu cầu. Kiểm tra đồng thời cả mã trả về và số bản ghi bền vững.",
        ],
    ),
    _question(
        35,
        "REST API · Postman · Bảy lớp kiểm tra",
        "Trình bày quy trình kiểm thử REST API bằng Postman. Ngoài HTTP Status Code, cần kiểm tra những thành phần nào?",
        [
            _steps(
                "Đọc hợp đồng API, xác định phương thức, đường dẫn, quyền, tiền điều kiện, lược đồ, mã phản hồi và tác dụng phụ. Tạo collection và môi trường độc lập.",
                "Dùng dữ liệu giả cho hai chủ sở hữu. Chuẩn bị biến môi trường cho địa chỉ dịch vụ và ID động, cấp thông tin xác thực lúc chạy qua cơ chế quản lý bí mật.",
                "Thiết kế ca hợp lệ, thiếu trường, sai kiểu, biên, hết phiên, sai chủ sở hữu, tài nguyên không tồn tại và gửi lặp. Tạo dữ liệu qua API trước khi kiểm tra luồng phụ thuộc.",
                "Viết kiểm tra sau phản hồi bằng `pm.test()` và `pm.expect()`. Chỉ lấy ID cho bước sau khi đã xác nhận phản hồi hợp lệ.",
                "Chạy cả bộ qua Collection Runner hoặc Newman trong CI, lưu báo cáo đã che dữ liệu, dọn tài nguyên và liên kết lỗi với yêu cầu.",
            ),
            _table(
                "Bảy lớp kiểm tra ngoài mã trạng thái",
                ["Lớp", "Nội dung kiểm tra", "Ví dụ kỳ vọng"],
                [
                    ["1. JSON Schema và nghiệp vụ", "Kiểu, trường bắt buộc, null, giá trị, kích thước và quan hệ giữa trường.", "Mỗi hàm có name, lineno, end_lineno, signature. Dòng kết thúc không nhỏ hơn dòng bắt đầu."],
                    ["2. Headers và CORS", "Content-Type, chỉ thị cache, nguồn được phép và các header trình duyệt cần đọc.", "Phản hồi JSON có kiểu phù hợp. Trình duyệt đọc được X-Total-Count khi hợp đồng yêu cầu."],
                    ["3. Cấu trúc lỗi", "Mã nghiệp vụ, thông điệp, trường vi phạm và tính nhất quán giữa endpoint.", "Lỗi đầu vào có detail.code và detail.message, thêm detail.fields đúng hợp đồng. Không lộ stack trace."],
                    ["4. Độ trễ", "Đo thời gian phản hồi theo thao tác và kích thước dữ liệu.", "Cảnh báo khi vượt ngưỡng smoke. Đo p95 bằng nhiều mẫu trong kịch bản tải riêng."],
                    ["5. Dữ liệu và idempotency", "Đọc lại qua API hoặc đối soát DB kiểm thử. Gửi lại sau mất phản hồi.", "Cùng yêu cầu sinh trả job_id cũ, không tạo hai công việc. Lỗi xác thực không làm thay đổi dữ liệu."],
                    ["6. Xác thực và phân quyền", "Thiếu phiên, hết hạn, tài nguyên của tài khoản thứ hai và ID không tồn tại.", "Với tài nguyên dự án của người khác, trả 404 NOT_FOUND và không tiết lộ dữ liệu."],
                    ["7. Che bí mật", "Kiểm tra thân phản hồi, lỗi, nhật ký, tệp xuất và JSON lồng nhau bằng dấu nhận biết giả.", "Chỉ hiện key_hint đã che, không xuất hiện giá trị bí mật đầy đủ."],
                ],
            ),
            {
                "type": "code",
                "lang": "text",
                "code": '''pm.test("Hai hàm có đúng khoảng dòng", function () {
    pm.response.to.have.status(201);
    const functions = pm.response.json().functions;
    pm.expect(functions).to.be.an("array").of.length(2);
    const ranges = functions.map(f => [f.lineno, f.end_lineno]);
    pm.expect(ranges).to.deep.equal([[1, 2], [4, 5]]);
});''',
                "caption": "Ví dụ kiểm tra sau phản hồi trong Postman cho dữ liệu BB-053, với hai hàm theo thứ tự khai báo.",
            },
        ],
        "Collection `docs/api/postman/test-quality-lab.postman_collection.json` có 94 request trong 16 thư mục kể cả thư mục con, 187 lời gọi `pm.test()` và 142 lời gọi `pm.expect()`.",
        [
            "`docs/api/contracts/sources.md:14-16` là cơ sở cho ca minh họa. `SYS-001` cho thấy chỉ kiểm tra HTTP 201 sẽ bỏ sót `end_lineno` ở cả hai cách nhập mã.",
            "`docs/api/contracts/generation.md:27-29` quy định gửi lại cùng snapshot và request trả 202 với `deduplicated: true`. Đổi snapshot nhưng dùng lại định danh phải trả 409.",
            "`FR-AUT-004` yêu cầu cách ly chủ sở hữu. `docs/api/contracts/ai-config.md:16` quy định `key_hint`, còn `SYS-008` mở rộng kiểm tra đến bản xuất JSON và CSV.",
        ],
    ),
    _question(
        36,
        "POM · Data-driven · Keyword-driven",
        "Phân tích vai trò của Page Object Model, Data-driven Testing và Keyword-driven Testing trong Automation Framework.",
        [
            _table(
                "Ba cách tách phần dễ thay đổi khỏi ý định kiểm thử",
                ["Kỹ thuật", "Phần được tách", "Cách dùng", "Lợi ích và giới hạn"],
                [
                    ["Page Object Model (POM)", "Bộ định vị, thao tác và việc chờ trên từng trang hoặc thành phần.", "Kịch bản gọi loginPage.signIn hoặc reportPage.exportCsv, nhận trạng thái để kiểm tra.", "Đổi giao diện thường sửa ở một chỗ. Tránh đối tượng trang quá lớn hoặc che khuất kết quả cần kiểm tra."],
                    ["Data-driven", "Đầu vào, tiền điều kiện và kết quả mong đợi khỏi luồng thao tác.", "Một kịch bản chạy nhiều dòng có ID, ví dụ độ dài mật khẩu 11, 12, 1.024 và 1.025.", "Mở rộng lớp dữ liệu rẻ. Cần kiểm tra lược đồ, cô lập dữ liệu và đặt tên ca dễ tra cứu."],
                    ["Keyword-driven", "Ý định nghiệp vụ khỏi mã thực thi thông qua từ điển hành động.", "Mỗi dòng ghi từ khóa và đối số. Bộ ánh xạ gọi đúng hàm POM hoặc API.", "Người am hiểu nghiệp vụ có thể đọc và soạn luồng. Chi phí tăng nếu từ khóa quá chung, trùng nghĩa hoặc thiếu kiểm tra kiểu."],
                ],
            ),
            _p("Có thể dùng cả ba cùng lúc. Từ khóa **Đăng nhập** gọi phương thức của trang đăng nhập. Bộ dữ liệu cấp tài khoản thử và kết quả mong đợi. Script so sánh thông báo hoặc phiên thực tế rồi dọn dữ liệu độc lập cho từng dòng."),
            _callout("Quy tắc thiết kế", "Đặt chi tiết kỹ thuật vào lớp thao tác, giữ tiêu chí nghiệp vụ dễ thấy ở ca kiểm thử. Với từ khóa, dùng danh sách hành động cho phép và báo rõ dòng dữ liệu sai."),
        ],
        "Đồ án có ví dụ tham số hóa và các thành phần dùng chung để phát triển POM.",
        [
            "`Lab3_AuthService_Automation.py:145` và dòng 195 dùng `pytest.mark.parametrize` để chạy nhiều bộ dữ liệu. Báo cáo Lab 3 ghi 90 ca trong tệp này.",
            "Playwright có 70 ca khai báo trên 11 tệp trong `e2e_tests/browser`. Có thể tách thao tác phiên và báo cáo hay lặp thành Page Object, dùng lại `e2e_tests/helpers/e2e_client.mjs` cho phần chuẩn bị qua API.",
            "Các từ khóa như **Tạo dự án** và **Xuất báo cáo** là đề xuất bổ sung cho ca liên tính năng. Chưa xác minh có bộ máy keyword-driven riêng trong dự án.",
        ],
    ),
    _question(
        37,
        "Automation Testing Framework · Kiến trúc năm lớp",
        "Hãy đề xuất kiến trúc Automation Testing Framework cho một ứng dụng web, bao gồm quản lý Test Data, Test Script, cấu hình môi trường, báo cáo và khả năng bảo trì.",
        [
            _p("Khi kiểm thử tạo dự án, kịch bản chỉ cần nêu ai tạo, tên dự án là gì và ai được quyền xem. Fixture cấp tài khoản, Page Object thao tác trên trình duyệt, còn API Client giúp kiểm tra dữ liệu đã lưu. Khi vị trí nút thay đổi, chỉ cần sửa bộ định vị ở một nơi."),
            _table(
                "Năm lớp của framework kiểm thử web",
                ["Lớp", "Trách nhiệm", "Ví dụ và quy tắc bảo trì"],
                [
                    ["1. Cấu hình & Môi trường", "Đọc địa chỉ dịch vụ, trình duyệt, thời hạn chờ và cấu hình chạy từ môi trường. Kiểm tra trước khi chạy.", "Dùng cùng kịch bản ở máy cá nhân và CI. Dừng nếu thiếu cấu hình bắt buộc hoặc trỏ nhầm vào hệ thống thật."],
                    ["2. Quản lý Test Data & Fixtures", "Tách dữ liệu đầu vào và kỳ vọng theo mã ca. Tạo tài nguyên riêng, ghi lại hạt giống sinh dữ liệu và dọn sau mỗi ca.", "Cấp hai chủ sở hữu độc lập. Chỉ xóa dự án do ca đó tạo, kể cả khi kiểm tra thất bại."],
                    ["3. Core Actions: Page Objects & API Clients", "Gói bộ định vị, thao tác và điều kiện chờ trong Page Object. Tập trung xử lý HTTP và lỗi trong API Client.", "Chờ thông báo lưu thành công thay cho ngủ cố định. Trả kết quả về để kịch bản kiểm tra."],
                    ["4. Test Scripts độc lập/idempotent", "Mỗi ca tự chuẩn bị, thực hiện hành động và đối chiếu kỳ vọng. Chạy lại hoặc đổi thứ tự vẫn cho cùng kết quả.", "Tạo dự án qua UI, đọc lại qua API và kiểm tra người khác nhận 404. Thử gửi lặp trong cùng ca để phát hiện tạo trùng."],
                    ["5. Reporting, Artifact & CI Gate", "Gắn mã ca với phiên bản mã, môi trường, thời lượng, kỳ vọng và kết quả thực tế. Xuất báo cáo cho người đọc và CI.", "Lưu trace và ảnh lỗi đã che dữ liệu nhạy cảm. Chặn phát hành nếu ca bắt buộc lỗi hoặc thiếu kết quả."],
                ],
            ),
            _callout("Bảo trì", "Chạy `Ruff` cho Python và `ESLint` cho JavaScript khi mở pull request. Không ghi cứng bí mật trong mã, fixture hay cấu hình. Cấp bí mật lúc chạy và lọc trước khi lưu báo cáo. Với ca chập chờn, giữ bằng chứng lần lỗi đầu và sửa nguyên nhân gây phụ thuộc thời gian hoặc dữ liệu."),
        ],
        "Test Quality Lab có sẵn các thành phần cho năm lớp. Có thể áp dụng cách tách này dần cho những thao tác lặp lại ở nhiều kịch bản.",
        [
            "`e2e_tests/playwright.config.mjs:42-61` chọn thư mục ca, đọc `E2E_FE_URL`, xuất báo cáo HTML và giữ trace, ảnh chụp khi lỗi.",
            "`backend/tests/conftest.py:27-53` cấp client, cơ sở dữ liệu SQLite và phiên làm việc cho từng ca. `tests/fixtures/` tách mẫu Python và CSV để dùng lại cho các tình huống nhập dữ liệu.",
            "`frontend/src/services/api.js` tập trung giao tiếp HTTP của ứng dụng. Khi kiểm thử, dùng `e2e_tests/helpers/e2e_client.mjs` để chuẩn bị dữ liệu qua API và tách thao tác trình duyệt lặp lại thành Page Object.",
            "`Lab3_Automation_Test_Report.xlsx` lưu kết quả tự động hóa. Trong nhóm `scripts/lab4/build_*.py`, `build_unit_lab4.py` xử lý báo cáo Lab 3 và `build_system_lab4.py` lập nhật ký lỗi hệ thống. Dùng mã ca để đối chiếu kết quả với lỗi.",
        ],
    ),
    _question(
        38,
        "Shift-Left · CI/CD · Quality Gates",
        "Phân tích vai trò của kiểm thử tự động trong CI/CD và DevOps. Hãy thiết kế một Testing Pipeline có khả năng phát hiện lỗi sớm và kiểm soát chất lượng trước khi triển khai.",
        [
            _p("**Shift-left** đưa kiểm tra nhanh về ngay lúc lập trình viên gửi thay đổi. Khi một kiểm thử đơn vị chỉ ra đúng nhánh lỗi trên pull request, tác giả có thể sửa trước khi nhiều thay đổi được tích hợp. CI kiểm tra từng phiên bản, CD chỉ triển khai bản dựng đã vượt các cổng bắt buộc."),
            _p("Trong DevOps, nhóm phát triển và vận hành cùng theo dõi lỗi sau triển khai. Nếu hệ thống tạo hai công việc sau một lần gửi lại, nhóm tái hiện sự cố bằng ca hồi quy ở tầng API, sửa lỗi rồi giữ ca đó trong CI để rút ngắn vòng phản hồi lần sau."),
            {
                "type": "diagram",
                "name": "cicd_pipeline",
                "caption": "Chuỗi cổng chất lượng tự động (Shift-Left CI/CD Testing Pipeline)",
            },
            _table(
                "Pipeline đề xuất và điều kiện dừng sớm ở từng bước",
                ["Giai đoạn", "Kiểm tra", "Điều kiện chặn và phản hồi"],
                [
                    ["1. PR / Push", "Gắn mã phiên bản với lần chạy, cài phụ thuộc theo tệp khóa và chuẩn bị môi trường sạch.", "Nếu không tái lập được môi trường, báo lỗi thiết lập và dừng trước khi chạy test."],
                    ["2. Phân tích tĩnh", "Chạy song song Ruff, Mypy, ESLint, quét bí mật và kiểm tra phụ thuộc.", "Chặn khi sai kiểu, vi phạm quy tắc bắt buộc hoặc vượt ngưỡng rủi ro. Chỉ rõ tệp và vị trí cần sửa."],
                    ["3. Unit & Coverage", "Chạy kiểm thử đơn vị, đo riêng độ phủ nhánh cho phần nghiệp vụ trọng yếu.", "Dừng nếu có ca lỗi hoặc độ phủ nhánh dưới ngưỡng đề xuất 90%. Công bố các nhánh còn thiếu."],
                    ["4. API & Integration", "Nâng cấp cơ sở dữ liệu thử, kiểm tra lược đồ, hợp đồng API, hàng đợi và tác dụng phụ.", "Chặn khi migration lỗi, hợp đồng bị phá vỡ hoặc dữ liệu ghi sai. Lưu chênh lệch kỳ vọng và thực tế."],
                    ["5. Docker E2E Smoke", "Dùng Playwright kiểm tra luồng chính trên bản dựng ứng viên với Mailpit và nhà cung cấp LLM giả lập.", "Chặn khi dịch vụ chưa sẵn sàng hoặc luồng chính lỗi. Giữ trace và nhật ký đã lọc để tái hiện."],
                    ["6. Release Gate", "Đối chiếu kết quả bắt buộc với đúng bản dựng, kiểm tra khả năng quay lui và quyết định phát hành.", "Thiếu kết quả, quá hạn hoặc còn lỗi chặn thì dừng. Sau triển khai, theo dõi tỷ lệ lỗi và quay lui nếu vượt ngưỡng đã định."],
                ],
            ),
            _callout("Fail-fast", "Chạy song song các kiểm tra độc lập, chỉ mở bước tốn kém khi các điều kiện tiên quyết đã đạt. Luôn thu bằng chứng và dọn môi trường dù bước trước thất bại. Một lần chạy bị hủy không được tính là đạt."),
        ],
        "Năm workflow trong `.github/workflows/` thực hiện nhiều bước của sơ đồ. Sơ đồ mô tả cách ghép chúng thành quy trình phát hành đề xuất.",
        [
            "`backend-ci.yml` chạy Ruff, pytest và Mypy. `frontend-ci.yml` chạy lint, kiểm thử và build. `security-ci.yml` chạy `pip-audit`, kiểm thử sandbox và kiểm tra Compose để phát hiện Docker socket hoặc chế độ đặc quyền.",
            "`auth-project-quality.yml:16-31` chạy `npm audit --omit=dev --audit-level=moderate` và pytest với `--cov-branch`, `--cov-fail-under=90`. Ngưỡng 90% áp dụng cho độ phủ tổng hợp có tính nhánh của các mô-đun được chọn. Muốn chặn riêng theo tỷ lệ nhánh như sơ đồ cần kiểm tra thêm chỉ số đó.",
            "`auth-project-quality.yml:70-81` chạy `alembic upgrade head && alembic check` và kiểm thử tích hợp với dịch vụ thật. Lịch sử `backend/migrations/versions/` trải từ `0001..0017`, hai nhánh `0003` hợp nhất tại `0004`.",
            "`integration-ci.yml:11-22` kiểm tra Compose, dựng PostgreSQL, Redis và backend rồi thăm dò `/ready`. Đề xuất bổ sung cổng Playwright từ `e2e_tests/` trước phát hành để xác minh người dùng thực sự đăng nhập và mở được dự án.",
        ],
    ),
    _question(
        39,
        "Generative AI · Kiểm chứng Test Case · Assertion Quality",
        "Phân tích khả năng ứng dụng AI và Generative AI trong sinh Test Case, tạo Test Data, phân tích lỗi và bảo trì Test Script. Đánh giá các hạn chế, rủi ro và phương pháp kiểm chứng kết quả do AI tạo ra.",
        [
            _p("AI có thể nhóm các lần chạy lỗi theo dấu hiệu chung và ưu tiên ca hồi quy. Generative AI có thể đề xuất dữ liệu, mã kiểm thử và bản sửa. Giá trị của ca sinh ra phụ thuộc vào **nguồn xác định kết quả đúng**. Nếu mô hình chép lại điều kiện sai trong mã nguồn để tính kỳ vọng, cả hàm lẫn test có thể cùng sai mà test vẫn đạt."),
            _table(
                "Khả năng của AI, rủi ro và cách đối chứng",
                ["Ứng dụng", "Rủi ro điển hình", "Cách kiểm chứng"],
                [
                    ["Sinh Test Case từ đặc tả và chữ ký hàm", "Mô hình bịa đường dẫn import, tên API hoặc tham số trông hợp lý.", "Đối chiếu ký hiệu với mã và hợp đồng đúng phiên bản. Kiểm tra ca có gọi hàm đích trong thân test."],
                    ["Sinh assertion và bảo trì Test Script khi giao diện đổi", "Điều kiện luôn đúng như `assert True`, tự so sánh kết quả với chính nó hoặc bỏ kiểm tra để ca hết lỗi.", "Duyệt chênh lệch trước và sau sửa. Thay thử kết quả đúng bằng kết quả sai và kiểm tra ca có phát hiện được hay không."],
                    ["Tạo Test Data theo mẫu", "Thiên lệch về dữ liệu hợp lệ, bỏ sót biên nghiệp vụ, Unicode, dữ liệu rỗng hoặc quyền của chủ sở hữu khác.", "Lập bảng phân vùng và giá trị biên từ yêu cầu. Đối chiếu từng lớp với dữ liệu sinh và bổ sung lớp thiếu."],
                    ["Đọc mã, chú thích và nhật ký để đề xuất cách tái hiện lỗi", "Chỉ dẫn độc hại trong đầu vào có thể gây prompt injection. Mã sinh ra có thể thực hiện thao tác nguy hiểm ngay khi import.", "Coi đầu vào và mã sinh là dữ liệu chưa tin cậy. Kiểm tra tĩnh trước, chỉ thực thi trong sandbox được phê duyệt."],
                    ["Nhóm lỗi và tóm tắt nguyên nhân từ trace", "Suy diễn sai quan hệ nhân quả hoặc làm lộ bí mật, dữ liệu cá nhân (PII) khi gửi trace cho mô hình.", "Giảm dữ liệu gửi đi, che định danh và bí mật trước khi gửi. Dùng ca tái hiện tối thiểu để xác nhận giả thuyết."],
                ],
            ),
            _steps(
                "**Chốt căn cứ đánh giá.** Gắn ca với yêu cầu, phiên bản hàm, miền đầu vào và kết quả mong đợi độc lập. Ghi lại phiên bản prompt, mô hình và lược đồ đầu ra.",
                "**Kiểm tra tĩnh.** Xác thực JSON, phân tích cây cú pháp trừu tượng (AST), kiểm tra import, cấu trúc test, lời gọi hàm đích và dấu hiệu mã nguy hiểm mà không nạp mô-đun.",
                "**Kiểm tra khả năng chạy.** Chỉ khi được phép, chạy trong sandbox cô lập có giới hạn tài nguyên. Xác nhận pytest thu được ca, chạy trên bản chuẩn và kiểm tra tính lặp lại. Nếu bị chặn, ghi lý do và bỏ qua phép đo động.",
                "**Đánh giá khả năng bắt lỗi.** Khi có kết quả chạy hợp lệ, đối chiếu độ phủ dòng và nhánh với các lỗi cài có chủ đích. Xem lại các đột biến còn sống để tìm assertion yếu hoặc dữ liệu thiếu.",
                "**Duyệt thủ công.** Người hiểu nghiệp vụ chấm từng assertion theo rubric, kiểm tra các biên đã bỏ sót và quyết định giữ, sửa hay loại ca. Lưu bằng chứng cùng phiên bản đã duyệt.",
            ),
            _callout("Ví dụ phản chứng", "Với hàm giới hạn giá trị vào đoạn từ 0 đến 10, `assert clamp(11, 0, 10) is not None` vẫn đạt nếu hàm trả 11. Kỳ vọng `assert clamp(11, 0, 10) == 10` phát hiện lỗi bỏ qua cận trên dù cả hai ca có thể đi qua cùng một nhánh."),
        ],
        "LLM Test Quality Lab tách chất lượng phản hồi, khả năng thực thi và khả năng phát hiện lỗi. Có thể duyệt assertion từ mã đã sinh ngay cả khi chưa được phép chạy mã.",
        [
            "`TBD-04` giữ các mẫu chính thức `L1`–`L5` ở trạng thái chưa phê duyệt. Dự án có thể duyệt phiên bản `USER_CUSTOM` và đóng băng prompt, `schema_version`, `output_schema` trong snapshot. JSON Schema mặc định `pytest-module/v1` yêu cầu đúng một trường `test_module` là chuỗi không rỗng theo `backend/app/modules/prompts/protocol.py:146-154`.",
            "`backend/app/modules/generation/artifacts.py:109-230` kiểm tra phản hồi, cú pháp, cấu trúc và liên kết với hàm đích (`target_linked`). Khi chỉ định hàm đích, AST phải thể hiện lời gọi trong thân test. Việc thu thập tĩnh (`collected`) chưa bảo đảm import thành công hay gọi đúng đối tượng lúc chạy.",
            "`backend/app/modules/execution/service.py` mặc định chặn thực thi với `SANDBOX_DISABLED`. Trạng thái thực thi là `BLOCKED`, khả năng chạy của artifact là `NOT_VERIFIED` và các chỉ số cần thực thi là `N/A`.",
            "Khi có bằng chứng chạy hợp lệ, `coverage.py` cung cấp dữ liệu dòng và nhánh. Sau khi bộ test gốc đạt, điểm đột biến bằng `100 × Killed / (Killed + Survived)`. Nếu cả 5 đột biến đều sống, điểm đo là `0.0`. Mẫu số bằng 0 cho `N/A`. Công cụ gặp lỗi cho `FAILED`, vượt thời hạn cho `TIMEOUT` theo `docs/requirements/traceability.md:150-152`.",
            "Với `FR-EVL-007`, `backend/app/modules/evaluation/assertions.py` trích assertion bằng AST để người duyệt chấm theo **Assertion Quality Rubric**. Điểm là tỷ lệ phần trăm nhãn `EFFECTIVE` trên các assertion đã duyệt có nhãn khác `N/A`. Hai nhãn `EFFECTIVE`, một `WEAK`, một `TRIVIAL` và một `N/A` cho 2/4 = 50%. Chưa có nhãn áp dụng thì điểm là `N/A`.",
        ],
    ),
    _question(
        40,
        "Microservices · API · Contract · Service Virtualization · E2E",
        "Một hệ thống Microservices thường xuyên gặp lỗi giao tiếp giữa các dịch vụ. Hãy đề xuất chiến lược kiểm thử kết hợp API Testing, Contract Testing, Service Virtualization và End-to-End Testing.",
        [
            _p("Trước hết, lần theo mã tương quan của một yêu cầu lỗi từ bên gọi đến bên cung cấp. Ghi phiên bản hai phía, dữ liệu trao đổi đã che thông tin nhạy cảm, thời hạn chờ và số lần gửi lại. Dùng bằng chứng đó để phân biệt lỗi xử lý cục bộ, lệch hợp đồng, lỗi phụ thuộc và lỗi cấu hình khi ghép hệ thống."),
            _table(
                "Bốn tầng kiểm thử giao tiếp và tỷ trọng gợi ý theo số ca",
                ["Tầng kiểm thử", "Cách làm và lớp lỗi phát hiện", "Tốc độ tương đối", "Tỷ trọng"],
                [
                    ["API Testing", "Gọi từng dịch vụ với dữ liệu hợp lệ, sai kiểu, thiếu quyền và yêu cầu lặp. Kiểm tra mã, thân phản hồi và tác dụng phụ để phát hiện lỗi xử lý hoặc ghi trùng.", "Nhanh khi cô lập phụ thuộc.", "50%"],
                    ["Consumer-Driven Contract Testing (Pact / OpenAPI)", "Với Pact, bên gọi công bố tương tác cần dùng, bên cung cấp xác minh lại trên bản mới. Đối chiếu thêm OpenAPI để bắt trường bị xóa, đổi kiểu, đổi mã lỗi hoặc giá trị null ngoài dự kiến.", "Nhanh, có thể chạy riêng từng phía.", "25%"],
                    ["Service Virtualization / Mocking", "Giả lập phụ thuộc trả 429, 503, phản hồi chậm, sai định dạng hoặc mất kết nối sau khi ghi. Kiểm tra giới hạn thử lại, thời gian chờ, xử lý dự phòng và chống trùng.", "Nhanh đến vừa, tùy thời gian chờ mô phỏng.", "20%"],
                    ["End-to-End Smoke Testing", "Chạy vài luồng chính qua các dịch vụ đã triển khai. Phát hiện lỗi định tuyến, cấu hình xác thực, chuyển thông điệp, hàng đợi hoặc lưu dữ liệu giữa các thành phần.", "Chậm nhất, cần môi trường đồng bộ.", "5%"],
                ],
            ),
            _p("Tỷ lệ trên minh họa kim tự tháp cho riêng nhóm ca giao tiếp. Đếm mỗi ca theo mục tiêu chính vì một ca API cũng có thể dùng mock. Điều chỉnh theo lịch sử sự cố. Chạy ba tầng đầu trên pull request, xác minh tương thích với các phiên bản đang phục vụ rồi chạy smoke trên môi trường tích hợp."),
            _callout("Tình huống mất phản hồi", "Giả lập bên cung cấp đã ghi công việc nhưng phản hồi đầu tiên bị mất. Bên gọi phải gửi lại cùng định danh trong giới hạn cho phép. Kiểm tra hợp đồng trả lại đúng mã công việc cũ và đối soát chỉ có một công việc được tạo. Định kỳ đối chiếu bản giả lập với dịch vụ thật để tránh sai lệch."),
        ],
        "Test Quality Lab là ứng dụng nguyên khối mô-đun triển khai qua nhiều container. Có thể áp dụng bốn tầng tại các ranh giới HTTP, hàng đợi, thư điện tử và nhà cung cấp LLM.",
        [
            "`compose.yaml:2-134` khai báo 7 dịch vụ gồm `frontend`, `backend`, `worker`, `beat`, `postgres` dùng `postgres:16-alpine`, `redis` dùng `redis:7-alpine` và `mailpit` dùng `axllent/mailpit:v1.22`. Cần kiểm tra cả đường gọi đồng bộ từ giao diện và đường xử lý bất đồng bộ qua hàng đợi.",
            "Dùng 94 request trong `docs/api/postman/test-quality-lab.postman_collection.json` để kiểm tra API theo `docs/api/contracts/*.md`. Với `SYS-001`, Lab 4 ghi nhận HTTP 201 nhưng kết quả phân tích hàm trả `line` thay cho `lineno` và thiếu `end_lineno` theo `docs/api/contracts/sources.md:16`. Đưa kỳ vọng từng trường vào kiểm tra phía cung cấp trước khi phát hành.",
            "`MockLLMAdapter` tại `backend/app/infrastructure/llm/mock.py:70-88` cho phép lập trình chuỗi phản hồi mà không gọi mạng. `LinkWorker` tại `backend/tests/conftest.py:53-74` đóng vai worker tạo liên kết và thu thư vào hộp thư thử. Hai thành phần giúp tái hiện lỗi độc lập với nhà cung cấp và SMTP.",
            "`e2e_tests/browser/infra_smoke.spec.mjs:9-53` kiểm tra trang đầu, đăng ký qua Mailpit, chuẩn bị dự án rồi đăng nhập vào workspace và kiểm tra dự án hiển thị. Luồng này kiểm chứng các kết nối thật mà mock có thể che khuất.",
        ],
    ),
]
