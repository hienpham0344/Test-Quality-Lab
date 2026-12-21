"""Câu hỏi bổ sung 1–22. Các bảng bài tập ghi rõ giả thiết và kết quả kỳ vọng."""

_GROUP_A = "Nhóm A — Nguyên lý, Quy trình & Quản lý kiểm thử (Câu 1–15)"
_GROUP_B = "Nhóm B — Kỹ thuật Hộp đen & Bài tập giải chi tiết (Câu 16–22)"


def _question(number, topic, question, blocks, summary, bullets):
    return {
        "id": f"S-{number:02d}",
        "number": number,
        "part": "part3",
        "group": _GROUP_A if number <= 15 else _GROUP_B,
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


PART3_A_QUESTIONS = [
    _question(
        1,
        "7 Principles · Pareto",
        "Trình bày 7 nguyên tắc kiểm thử phần mềm. Phân tích ý nghĩa của nguyên tắc tập trung lỗi (Defect Clustering).",
        [
            _steps(
                "**Kiểm thử cho thấy sự hiện diện của lỗi.** Một ca thất bại có thể bác bỏ tính đúng. Mọi ca đều đạt chỉ làm giảm mức bất định trong phạm vi đã xét.",
                "**Không thể kiểm thử vét cạn** với hầu hết hệ thống. Chọn mẫu theo rủi ro, lớp tương đương và biên.",
                "**Kiểm thử sớm** bằng cách tìm mâu thuẫn ngay khi đọc yêu cầu, trước khi chúng lan sang thiết kế và mã.",
                "**Lỗi có xu hướng tập trung** ở một số thành phần. Dùng lịch sử lỗi để quyết định nơi đào sâu.",
                "**Bộ kiểm thử mất dần khả năng tìm lỗi mới** nếu giữ nguyên dữ liệu, đường đi và điều kiện quan sát.",
                "**Kiểm thử phụ thuộc bối cảnh.** Hệ thống chuyển tiền ưu tiên toàn vẹn giao dịch, trò chơi trực tuyến còn nhạy với độ trễ.",
                "**Ngộ nhận về sự vắng mặt của lỗi.** Phần mềm có thể đúng đặc tả nhưng vẫn thất bại nếu đặc tả bỏ sót nhu cầu người dùng.",
            ),
            _p("Theo kinh nghiệm Pareto, khoảng **80% lỗi có thể tập trung ở 20% thành phần**. Mã phức tạp, thay đổi thường xuyên và nhiều điểm tích hợp làm tăng khả năng phát sinh lỗi. Tỷ lệ 80/20 là gợi ý để kiểm chứng bằng dữ liệu."),
            _formula("Mật độ lỗi = Số lỗi xác nhận duy nhất / Quy mô thành phần", "Dùng cùng đơn vị, chẳng hạn nghìn dòng mã, cùng kỳ quan sát và cùng quy tắc gán lỗi. Số lỗi thô còn phụ thuộc cường độ kiểm thử."),
            _p("Sắp các mô-đun theo số lỗi giảm dần, tính tỷ trọng lũy kế rồi đối chiếu mức nghiêm trọng, độ phủ và thay đổi gần đây. Tăng kiểm thử hồi quy ở cụm rủi ro cao, duy trì kiểm thử nhanh ở phần còn lại để tránh bỏ quên cụm mới."),
        ],
        "Lab 4 ghi nhận 35 lỗi, gồm 18 lỗi đơn vị và 17 lỗi hệ thống. Có thể dùng hai nhật ký để lập biểu đồ Pareto.",
        [
            "Trong bảng System của `docs/testing/lab4/Lab4_Test_Execution_And_Defect_Report.md:237-253`, `SOURCE-BE` và `REPORT-AUDIT-BE` mỗi nhóm có 3 lỗi. Tổng cộng là 6/17, chưa đủ để kết luận đúng tỷ lệ 80/20.",
            "Ưu tiên kiểm tra `sources` và `reporting` bằng hai đường nhập mã và xuất dữ liệu lồng nhau. Với `datasets`, dùng lại tình huống CSV của `UD-008`.",
            "Tại ranh giới `execution` và `evaluation`, kiểm tra điều kiện chạy `SYS-014` và cách hiển thị sau `TIMEOUT` của `SYS-016`. Cần thêm số liệu quy mô trước khi xếp hạng mật độ.",
        ],
    ),
    _question(
        2,
        "Pesticide Paradox",
        "Nghịch lý thuốc trừ sâu (Pesticide Paradox) trong kiểm thử phần mềm là gì? Làm thế nào để khắc phục?",
        [
            _p("Khi cùng một bộ ca được lặp lại, những lỗi nó có thể phát hiện thường đã được sửa. Những lỗi còn lại có thể nằm ở dữ liệu, trạng thái hoặc tổ hợp mà bộ cũ chưa quan sát. Số lỗi mới giảm vì thế chưa chứng minh chất lượng tăng tương ứng."),
            _steps(
                "Giữ bộ hồi quy ổn định để bắt lỗi tái xuất hiện. Liên kết từng ca với quy tắc nghiệp vụ và lỗi từng lọt qua.",
                "Phân tích thay đổi yêu cầu, mã và nhật ký sự cố. Đánh dấu các giả định, dữ liệu hoặc kết quả mong đợi đã lỗi thời.",
                "Bổ sung biến thể có chủ đích bằng kiểm thử biên, chuyển trạng thái, tổ hợp, thăm dò và sinh dữ liệu theo thuộc tính.",
                "Đánh giá độ nhạy bằng đột biến mã. Nếu đổi `>=` thành `>` mà mọi ca vẫn đạt, thêm giá trị đúng ngưỡng và kiểm tra kết quả cụ thể.",
                "Xem lại ca trùng, thời gian chạy và lỗi lọt sau mỗi đợt. Chỉ gộp ca khi vẫn giữ được mục tiêu và khả năng phát hiện lỗi.",
            ),
        ],
        "Khi SRS thay đổi, đồ án mở rộng cả kiểm thử nghiệp vụ lẫn giao diện.",
        [
            "Lab 2 v1.6 bổ sung 81 ca `UT-728` đến `UT-808` theo SRS v1.2, đưa tổng số lên 870 ca trên 84 trang chức năng.",
            "Mốc Vitest ngày 20/12 có 708 ca. Số liệu ngày 21/12 là 749 ca, tăng 41 ca với các thay đổi quanh `ModelPicker`, danh mục mô hình, `PROVIDER_PAUSED` và đánh giá trực tiếp theo `FR-EVL-007`.",
            "Một phép thử mới hữu ích là đổi nhà cung cấp sau khi chọn mô hình, rồi xác nhận mô hình cũ không bị gửi kèm nếu đã mất hiệu lực.",
        ],
    ),
    _question(
        3,
        "QA · QC · Software Testing",
        "So sánh QA, QC và Software Testing về mục tiêu, phạm vi và trách nhiệm.",
        [
            _table(
                "Ba góc nhìn về chất lượng trong cùng một dự án",
                ["Tiêu chí", "QA — Đảm bảo chất lượng", "QC — Kiểm soát chất lượng", "Software Testing — Kiểm thử"],
                [
                    ["Mục tiêu", "Tạo niềm tin rằng quy trình có thể đáp ứng yêu cầu và phòng ngừa lỗi.", "Đánh giá sản phẩm công việc so với tiêu chí chất lượng, phát hiện sai lệch.", "Tìm khuyết tật, quan sát thất bại và cung cấp bằng chứng về rủi ro."],
                    ["Phạm vi", "Quy trình và hệ thống quản lý xuyên suốt vòng đời.", "Yêu cầu, thiết kế, mã, bản dựng và tài liệu bàn giao.", "Đối tượng kiểm thử cụ thể ở cấp đơn vị, tích hợp, hệ thống hoặc nghiệm thu."],
                    ["Hoạt động", "Thiết lập chuẩn, đào tạo, đánh giá quy trình, cải tiến nguyên nhân gốc.", "Rà soát sản phẩm, kiểm tra tiêu chí, đo chất lượng và xử lý sai lệch.", "Phân tích cơ sở kiểm thử, thiết kế, rà soát tĩnh, chạy động và báo cáo."],
                    ["Trách nhiệm", "Quản lý chất lượng cùng mọi vai trò xây dựng và tuân thủ quy trình.", "Nhóm phát triển, kiểm thử và người nghiệm thu đánh giá đầu ra.", "Developer, tester, chuyên gia nghiệp vụ hoặc người dùng tùy cấp kiểm thử."],
                    ["Đầu ra", "Quy chuẩn, kế hoạch, kết quả đánh giá và hành động cải tiến.", "Biên bản rà soát, danh sách lỗi và kết luận phù hợp.", "Điều kiện kiểm thử, ca, dữ liệu, kết quả và bằng chứng tái hiện."],
                ],
            ),
            _p("Kiểm thử là một phương tiện quan trọng của QC. Phát hiện từ kiểm thử còn giúp QA cải tiến quy trình. Chẳng hạn, sau khi phát hiện một trường bắt buộc bị thiếu, nhóm thêm bước rà soát hợp đồng API vào quy trình thay đổi."),
        ],
        "Cùng một yêu cầu có thể được xem ở cả ba góc độ.",
        [
            "**QA** quy định trong `AGENTS.md` rằng số đo 0, `N/A`, `FAILED` và `TIMEOUT` phải được phân biệt.",
            "**QC** đối chiếu báo cáo và màn hình với tiêu chí chấp nhận, ghi nhận sai lệch như `SYS-016`.",
            "**Testing** dựng lần chạy hết giờ rồi kiểm tra giao diện không hiển thị tỷ lệ đạt dạng số khi thiếu bằng chứng đo.",
        ],
    ),
    _question(
        4,
        "Giới hạn của tỷ lệ Pass",
        "Tại sao 100% Test Case đều Pass nhưng phần mềm vẫn có thể gặp lỗi nghiêm trọng khi triển khai? Đề xuất giải pháp.",
        [
            _p("Tỷ lệ đạt dùng tập ca đã chạy làm mẫu số. Một ca bị bỏ sót, bị chặn hoặc có kết quả mong đợi sai có thể hoàn toàn vô hình trong tỷ lệ này."),
            _table(
                "Từ nguyên nhân đến biện pháp kiểm soát",
                ["Khoảng trống", "Ví dụ lỗi lọt", "Cách giảm rủi ro"],
                [
                    ["Yêu cầu hoặc phạm vi thiếu", "Không có ca kiểm tra truy cập chéo tài khoản.", "Rà soát với người dùng, truy vết hai chiều, kiểm thử âm và thăm dò."],
                    ["Điều kiện đánh giá yếu", "Chỉ kiểm tra HTTP 201 dù phản hồi thiếu trường.", "Kiểm tra lược đồ, giá trị nghiệp vụ, trạng thái lưu và tác dụng phụ."],
                    ["Dữ liệu, cấu hình, phụ thuộc khác", "Dịch vụ giả luôn trả ngay, dịch vụ thật giới hạn tần suất.", "Đối chiếu hợp đồng, mô phỏng lỗi và kiểm tra trên môi trường tương đương."],
                    ["Thời gian và tải", "Hai yêu cầu đồng thời cùng mua suất cuối.", "Thử cạnh tranh, tải đỉnh, mất kết nối và phục hồi, đối soát dữ liệu sau chạy."],
                    ["Sai phiên bản", "Bản triển khai khác bản đã kiểm thử.", "Gắn kết quả với mã bản dựng, cấu hình và migration. Chạy smoke sau triển khai, chuẩn bị quay lui."],
                ],
            ),
            _callout("Cách báo cáo", "Nêu cả số dự kiến, đã chạy, đạt, trượt, bị chặn và chưa chạy. Quyết định phát hành phải xét mức tác động của phần chưa biết."),
        ],
        "Lab 3 đạt 1.250/1.250 trong phạm vi tự động hóa. Các phép kiểm khác có phạm vi riêng.",
        [
            "API E2E qua Docker Compose đạt 55/58. Ba ca còn trượt vì dữ liệu kiểm thử lệch sau `3cd89fc`, gồm tham chiếu execution, phiên bản dataset và tên hàm CSV. Cần sửa dữ liệu đúng hợp đồng rồi chạy lại.",
            "Lab 1 còn 7 ca `LIVE-01` đến `LIVE-07` chưa chạy. Dịch vụ giả chưa chứng minh được hành vi về hạn mức và lỗi của nhà cung cấp thật.",
            "Với `SANDBOX_DISABLED`, kết quả mong đợi là `BLOCKED` và số đo runtime `N/A`. Ca kiểm tra cơ chế chặn có thể đạt dù mã sinh ra chưa được thực thi.",
        ],
    ),
    _question(
        5,
        "Risk-Based Testing · Test Pyramid",
        "Khi ngân sách và thời gian kiểm thử bị giới hạn, làm thế nào để cân bằng chi phí, chất lượng và rủi ro?",
        [
            _formula("Điểm rủi ro = Khả năng xảy ra × Mức tác động", "Ví dụ chấm mỗi trục từ 1 đến 5. Rò rỉ dữ liệu 3 × 5 = 15 được ưu tiên hơn lệch căn lề 5 × 1 = 5. Điểm thứ bậc hỗ trợ thảo luận, không phải giá trị thiệt hại bằng tiền."),
            _steps(
                "Cùng chủ sản phẩm xác định giao dịch sống còn, nghĩa vụ bắt buộc, vùng thay đổi và lỗi lịch sử. Chốt rủi ro không thể chấp nhận trước khi cắt phạm vi.",
                "Dùng **tháp kiểm thử** với nhiều ca đơn vị chạy nhanh, ca tích hợp cho ranh giới dễ hỏng và một số ít E2E cho hành trình quan trọng.",
                "Chọn đại diện theo lớp tương đương và biên. Dùng Pairwise cho cấu hình ít rủi ro, giữ tổ hợp bậc cao đã biết dễ gây lỗi.",
                "Chạy smoke trên CI cho mỗi thay đổi. Chạy hồi quy theo ảnh hưởng trước, dành các phép thử tốn kém cho lịch định kỳ hoặc trước phát hành.",
                "Theo dõi thời gian phản hồi, lỗi nghiêm trọng, phạm vi còn thiếu và chi phí bảo trì. Chuyển phần chưa thử thành rủi ro có người chịu trách nhiệm và hạn xử lý.",
            ),
            _callout("Ví dụ phân bổ một ngày công", "Trong 8 giờ, dành 1 giờ đánh giá thay đổi, 4 giờ cho luồng rủi ro cao, 2 giờ thăm dò và 1 giờ xác nhận lỗi, báo cáo. Khi gặp lỗi mất dữ liệu, ưu tiên khoanh vùng và dừng phát hành."),
        ],
        "Với Test Quality Lab, ưu tiên dữ liệu người dùng và tính trung thực của kết quả.",
        [
            "Đặt kiểm tra quyền sở hữu `FR-AUT-004`, che bí mật `SYS-008` và cổng `SANDBOX_DISABLED` trong nhóm bắt buộc.",
            "Dùng `e2e_tests/pytest.ini:6-11` để chọn `infra` cho smoke, `tier2` cho biên và lỗi, `tier3` cho tổ hợp, `tier4` cho hành trình bàn giao.",
            "Kiểm tra logic chọn mô hình bằng Vitest và phản hồi giả trước khi dùng hạn mức dịch vụ thật. Ghi riêng phạm vi live còn thiếu.",
        ],
    ),
    _question(
        6,
        "Entry Criteria · Exit Criteria",
        "Entry Criteria và Exit Criteria có vai trò gì trong quy trình kiểm thử? Cho ví dụ thực tế.",
        [
            _p("**Entry Criteria** xác định điều kiện để bắt đầu một hoạt động có ý nghĩa. **Exit Criteria** xác định khi nào bằng chứng đủ để kết thúc hoạt động hoặc chuyển giai đoạn. Mỗi điều kiện cần có cách đo và người xác nhận."),
            _table(
                "Ví dụ tiêu chí cho một vòng kiểm thử hệ thống",
                ["Khía cạnh", "Điều kiện vào", "Điều kiện ra"],
                [
                    ["Phạm vi", "Đã chốt phiên bản yêu cầu, mã bản dựng và danh sách ca ưu tiên.", "Mọi yêu cầu quan trọng có kết quả truy vết được, ngoại lệ có phê duyệt."],
                    ["Môi trường", "Dịch vụ sẵn sàng, lược đồ đúng phiên bản, dữ liệu có thể khôi phục.", "Đã thu bằng chứng, ghi cấu hình và dọn dữ liệu thử."],
                    ["Chất lượng", "Smoke qua các đường chính, không có lỗi chặn việc chạy.", "Đã chạy đủ ca bắt buộc, xác nhận bản sửa, không còn lỗi nghiêm trọng vượt ngưỡng."],
                    ["Trách nhiệm", "Nhóm vận hành và Test Lead xác nhận khả năng chạy.", "Test Lead báo cáo rủi ro, người có thẩm quyền quyết định chấp nhận hoặc hoãn."],
                ],
            ),
            _p("Nếu điều kiện vào thiếu, ghi nhận trở ngại và tiếp tục phần độc lập. Nếu hết thời gian khi chưa đạt điều kiện ra, báo cáo khoảng thiếu và xin quyết định về phạm vi hoặc lịch phát hành."),
        ],
        "Có thể tách điều kiện chạy ứng dụng khỏi điều kiện bàn giao hồ sơ Lab 4.",
        [
            "Đầu vào đề xuất gồm `GET /ready` trả 200, Alembic ở `20261218_0017` và dữ liệu kiểm thử đã nạp. Xem `backend/app/main.py:31` và `docs/testing/release-regression-report.md:5-14`.",
            "Đầu ra của hồ sơ gồm đối chiếu hai nhật ký và chạy `scripts/lab4/verify_lab4_deliverables.py`. Báo cáo ghi 19 tệp được quét, 9 bảng tính được tính lại và 0 lỗi xác minh.",
            "Điều kiện phát hành vẫn phải xét riêng `SYS-001` và ba ca E2E trượt. Kết quả kiểm tra tệp chỉ chứng minh tính nhất quán của gói bàn giao.",
        ],
    ),
    _question(
        7,
        "Waterfall · V-Model · Agile",
        "So sánh Waterfall, V-Model và Agile trong kiểm thử phần mềm. Phân tích ưu và nhược điểm của từng mô hình.",
        [
            _table(
                "Vị trí của kiểm thử trong ba mô hình phát triển",
                ["Tiêu chí", "Waterfall", "V-Model", "Agile"],
                [
                    ["Tổ chức", "Các giai đoạn nối tiếp, chuyển giao theo mốc.", "Mỗi mức đặc tả hoặc thiết kế có mức kiểm thử tương ứng.", "Lặp ngắn, giao từng phần có giá trị."],
                    ["Thời điểm", "Có thể rà soát sớm, chạy kiểm thử hệ thống thường tập trung sau lập trình.", "Lập kế hoạch và thiết kế ca song song nhánh đặc tả, chạy khi có thành phần.", "Tinh chỉnh tiêu chí trước khi làm, kiểm tra liên tục trong mỗi vòng."],
                    ["Cơ sở kiểm thử", "Tài liệu yêu cầu, thiết kế và kế hoạch theo giai đoạn.", "Nhu cầu, đặc tả hệ thống, kiến trúc và thiết kế chi tiết.", "User story, tiêu chí chấp nhận, ví dụ nghiệp vụ và hồi quy tự động."],
                    ["Phản hồi và thay đổi", "Thay đổi muộn kéo theo sửa nhiều tài liệu.", "Truy vết rõ tác động nhưng cần đồng bộ cả hai nhánh.", "Phản hồi thường xuyên, cần duy trì bộ hồi quy khi backlog đổi."],
                    ["Ưu điểm", "Dễ lập mốc và dự toán khi phạm vi ổn định.", "Phát hiện sớm lỗ hổng đặc tả, trách nhiệm theo cấp rõ.", "Kiểm chứng giá trị sớm, giảm thời gian chờ phản hồi."],
                    ["Nhược điểm", "Có thể phát hiện muộn hiểu nhầm nghiệp vụ và lỗi tích hợp.", "Chi phí tài liệu và cập nhật cao khi yêu cầu biến động.", "Dễ tích lũy nợ kiểm thử nếu cắt hồi quy, thiếu tự động hóa hoặc phối hợp."],
                    ["Phù hợp", "Công việc có đầu ra ổn định và mốc bàn giao cố định.", "Dự án cần chứng minh truy vết chặt theo cấp.", "Sản phẩm thay đổi nhanh, có người dùng phản hồi đều."],
                ],
            ),
            {"type": "diagram", "name": "v_model", "caption": "Trong mô hình chữ V, nhu cầu người dùng gắn với nghiệm thu, đặc tả với kiểm thử hệ thống, kiến trúc với tích hợp và thiết kế chi tiết với đơn vị."},
        ],
        "Có thể kết hợp truy vết kiểu chữ V với các vòng phản hồi ngắn.",
        [
            "Dùng `docs/requirements/traceability.md` để nối SRS v1.2 với ca đơn vị, tích hợp và nghiệm thu theo yêu cầu.",
            "Khi đổi `FR-EVL-007`, đồng bộ tiêu chí, API, kiểm thử giao diện và hồi quy ngay trong vòng phát triển. Hai workflow `backend-ci.yml` và `frontend-ci.yml` cung cấp phản hồi tự động.",
        ],
    ),
    _question(
        8,
        "Severity · Priority",
        "Phân biệt Severity và Priority của lỗi. Cho ví dụ lỗi có Severity cao nhưng Priority thấp và ngược lại.",
        [
            _p("**Severity** mô tả hậu quả khi lỗi xảy ra đối với người dùng, dữ liệu hoặc hệ thống. **Priority** thể hiện mức khẩn cấp cần xử lý theo tần suất, lịch phát hành, phạm vi ảnh hưởng và biện pháp thay thế. Tester đề xuất mức tác động, nhóm phân loại cùng chủ sản phẩm chốt thứ tự xử lý."),
            _table(
                "Ma trận 2 × 2 minh họa hai trục độc lập",
                ["Mức tác động", "Ưu tiên cao", "Ưu tiên thấp"],
                [
                    ["Cao", "Ghi nợ hai lần khi thanh toán thông thường. Cần chặn phát hành.", "Một công cụ nhập cũ làm mất dữ liệu nếu bật, nhưng đã bị vô hiệu hóa cho mọi khách hàng. Sửa trước khi cho phép dùng lại."],
                    ["Thấp", "Sai tên thương hiệu trên trang chủ ngay trước chiến dịch quảng bá.", "Khoảng cách lệch nhẹ ở trang cài đặt ít dùng, mọi thao tác vẫn hoạt động."],
                ],
            ),
            _table(
                "Mức gốc trong nhật ký Lab 4 được giữ nguyên",
                ["Mã", "Hiện tượng", "Severity", "Priority", "Trạng thái"],
                [
                    ["SYS-008", "Bỏ sót bí mật trong JSON lồng nhau hoặc CSV khi xuất.", "Serious", "Immediately", "Closed"],
                    ["SYS-014", "Cho thực thi khi lượt sinh chưa hoàn tất.", "Medium", "High", "Closed"],
                    ["SYS-001", "Thiếu dòng kết thúc hàm trong phản hồi.", "Medium", "Medium", "Open"],
                    ["UD-014", "Làm tròn mất phần mili giây.", "Medium", "Medium", "Closed"],
                ],
            ),
            _p("Khi điều kiện phát hành đổi, có thể hạ độ ưu tiên của tính năng đã khóa. Mức tác động khi kích hoạt vẫn giữ nguyên cho đến khi có bằng chứng mới."),
        ],
        "Dùng mức thực tế trong nhật ký khi trả lời về đồ án, giữ ví dụ đảo chiều ở dạng giả định.",
        [
            "`docs/testing/lab4/Lab4_Test_Execution_And_Defect_Report.md:237-250` cho thấy cùng Severity Medium nhưng `SYS-014` được ưu tiên cao hơn `SYS-001` vì ảnh hưởng điều kiện thực thi.",
            "`UD-014` tại dòng 137 liên kết với `UT-344`. Trạng thái Closed ghi nhận vòng đời xử lý, độc lập với hai trục phân loại.",
        ],
    ),
    _question(
        9,
        "Defect triage · Not a Bug",
        "Bạn sẽ xử lý như thế nào khi Developer từ chối lỗi với lý do “Not a Bug”?",
        [
            _steps(
                "**Làm rõ bất đồng.** Hỏi developer đang dựa vào phiên bản yêu cầu, môi trường và hành vi mong đợi nào. Ghi lại lý do từ chối.",
                "**Tái hiện tối giản.** Xác nhận phiên bản, quyền, dữ liệu, tiền điều kiện và thao tác. Lưu phản hồi đã che thông tin nhạy cảm, tần suất và tác động.",
                "**Đối chiếu bằng chứng.** Đặt expected và actual cạnh tiêu chí SRS hoặc hợp đồng đã duyệt. Kiểm tra lại chính dữ liệu và bộ kiểm thử.",
                "**Thống nhất cách phân loại.** Nếu đặc tả mơ hồ, mời BA, PO và Test Lead quyết định đó là lỗi, yêu cầu thay đổi hay hành vi đúng. Ghi quyết định và người duyệt.",
                "**Khép vòng.** Mở lại lỗi có căn cứ, liên kết ca hồi quy và kiểm tra lại sau sửa. Nếu hành vi đúng, cập nhật ca hoặc tài liệu và lưu lý do đóng.",
            ),
            _callout("Cách trao đổi", "“Mình đã nhận 201 ở cả hai cách nhập. Hợp đồng yêu cầu vị trí kết thúc của từng hàm, nhưng phản hồi đang thiếu trường này. Mình cùng kiểm tra phiên bản hợp đồng áp dụng cho bản dựng này nhé.”"),
        ],
        "Chuỗi truy vết của tình huống thật là `FR-PYS-002` → `BB-053` → `SYS-001`.",
        [
            "`docs/api/contracts/sources.md:14-16` yêu cầu `name`, `lineno`, `end_lineno` và `signature`. `FunctionSummary` tại `backend/app/modules/sources/policy.py:44-48` chỉ có `name`, `line` và `signature`.",
            "Dán mã rồi tải cùng mã lên bằng tệp. Cả hai lần đều nhận 201 và thiếu `end_lineno`. Bằng chứng cùng cách tái hiện nằm ở `docs/testing/lab4/Lab4_Test_Execution_And_Defect_Report.md:223-231`.",
            "Tiêu chí kiểm tra lại là hai cặp `(lineno, end_lineno)` bằng `(1, 2)` và `(4, 5)` ở cả hai đường. Giữ lỗi Open cho đến khi đủ bằng chứng.",
        ],
    ),
    _question(
        10,
        "Test Lead · Go/No-Go",
        "Chỉ còn 2 ngày trước khi phát hành nhưng vẫn còn nhiều lỗi chưa sửa. Là Test Lead, bạn sẽ xử lý như thế nào?",
        [
            _table(
                "Kế hoạch 48 giờ trước mốc phát hành",
                ["Thời điểm", "Việc cần làm", "Bằng chứng cần có"],
                [
                    ["T−48 giờ", "Đóng băng tính năng. Gộp lỗi trùng, tái hiện lỗi chặn, phân loại xác suất, tác động, phạm vi và cách tránh.", "Danh sách bắt buộc sửa, có thể cô lập, có thể hoãn. Mỗi lỗi có chủ sở hữu và hạn xử lý."],
                    ["T−36 giờ", "Chỉ nhận bản sửa có kiểm soát. Phân công kiểm tra lại đúng ca lỗi và hồi quy vùng phụ thuộc.", "Bản dựng ứng viên, kết quả trước và sau sửa, lỗi mới phát sinh."],
                    ["T−24 giờ", "Chạy smoke, nghiệp vụ sống còn, quyền truy cập, tính toàn vẹn dữ liệu, nâng cấp và quay lui.", "Danh sách đạt, trượt, bị chặn, chưa chạy và ảnh hưởng tới người dùng."],
                    ["T−4 giờ", "Khóa phiên bản, họp Go/No-Go. Nếu phát hành, phân công giám sát và xác định ngưỡng quay lui.", "Khuyến nghị của Test Lead, quyết định của người có thẩm quyền, rủi ro được ký nhận."],
                ],
            ),
            _p("**No-Go** khi còn nguy cơ mất dữ liệu, lộ bí mật, sai giao dịch trọng yếu hoặc thiếu bằng chứng bắt buộc mà chưa cô lập được. **Go có điều kiện** khi phần còn lỗi đã giới hạn tác động, có cách tránh đã thử, có lịch sửa và người chấp nhận rủi ro."),
        ],
        "Dựa vào `docs/testing/release-regression-report.md:5-24`, đây là khuyến nghị cho phạm vi bàn giao, chưa phải quyết định phát hành đã được phê duyệt.",
        [
            "Có thể đề xuất **Go có điều kiện** cho bản minh họa tĩnh nếu bên nhận chấp thuận ghi `SYS-001` Open, Medium/Medium vào danh sách lỗi đã biết và không phụ thuộc vị trí kết thúc hàm.",
            "Yêu cầu xử lý ba fixture lệch và chạy lại API E2E trước khi xác nhận đầy đủ luồng bị ảnh hưởng. Nếu các luồng này bắt buộc cho đợt phát hành thì khuyến nghị **No-Go**.",
            "Duy trì `SANDBOX_DISABLED`. Không phát hành khả năng chạy Python chưa tin cậy khi chưa qua đánh giá an toàn. Giám sát `BLOCKED` và số đo `N/A` đúng ngữ nghĩa.",
        ],
    ),
    _question(
        11,
        "RTM · Requirement Coverage",
        "Requirement Traceability Matrix (RTM) có vai trò gì? Trình bày cách tính độ bao phủ yêu cầu.",
        [
            _p("RTM là ma trận nối mã yêu cầu, phiên bản, tiêu chí chấp nhận, ca sử dụng, thành phần triển khai, ca kiểm thử, kết quả và lỗi. Một yêu cầu có thể có nhiều ca và một ca có thể kiểm tra nhiều yêu cầu."),
            _table(
                "Hai hướng truy vết",
                ["Hướng", "Câu hỏi cần trả lời", "Khi phát hiện khoảng trống"],
                [
                    ["Xuôi (forward)", "Từ yêu cầu đến mã, ca, lần chạy và lỗi nào?", "Tìm điều kiện chưa kiểm tra, bổ sung ca dương, âm, biên và bằng chứng."],
                    ["Ngược (backward)", "Từ lỗi, ca hoặc mã về yêu cầu và mục tiêu nào?", "Phát hiện ca mồ côi, thay đổi ngoài phạm vi hoặc đặc tả thiếu."],
                ],
            ),
            _formula("Độ phủ thiết kế = 100 × Số yêu cầu có ít nhất một ca hợp lệ / Tổng số yêu cầu trong phạm vi", "Đếm ID yêu cầu duy nhất tại cùng một mốc. Khi mẫu số bằng 0, ghi N/A. Với NFR có thể theo dõi riêng độ phủ bằng phương pháp xác minh phù hợp."),
            _p("Ví dụ có 10 yêu cầu, 9 yêu cầu có ca, 8 đã được thực thi và 7 đạt mọi tiêu chí bắt buộc. Ba chỉ số tương ứng là 90%, 80% và 70%. Một yêu cầu có 20 ca vẫn chỉ đóng góp một lần vào tử số."),
        ],
        "Tách độ phủ ánh xạ của tài liệu khỏi kết quả nghiệm thu.",
        [
            "`docs/requirements/traceability.md` ánh xạ 56/56 FR và 19/19 NFR, tức 100% theo từng nhóm về mặt truy vết. Một số NFR còn chờ xác minh trong môi trường thí điểm.",
            "Truy vết xuôi từ `FR-PYS-002` tới `BB-053` cho thấy có kiểm thử nhưng đang trượt. Truy ngược `SYS-001` xác định đúng hợp đồng cần đối chiếu.",
            "`NFR-PERF-001` tại dòng 163 còn cần đo p95 trên môi trường mục tiêu với 20 người dùng đồng thời.",
        ],
    ),
    _question(
        12,
        "Test Data · Test Script · Test Suite",
        "Phân biệt Test Data, Test Script và Test Suite. Mối quan hệ giữa chúng là gì?",
        [
            _table(
                "Từ dữ liệu của một lần chạy đến bộ ca phục vụ một mục tiêu",
                ["Tiêu chí", "Test Data", "Test Script", "Test Suite"],
                [
                    ["Bản chất", "Dữ liệu và trạng thái ban đầu cần cho ca.", "Chuỗi thao tác, kiểm tra và dọn dẹp, viết thủ công hoặc bằng mã.", "Tập ca hoặc thủ tục được nhóm để thực thi theo mục tiêu."],
                    ["Trả lời", "Dùng đầu vào và tiền điều kiện nào?", "Thiết lập, thao tác và xác minh ra sao?", "Chạy những ca nào, trong phạm vi nào?"],
                    ["Ví dụ", "CSV hợp lệ, thiếu cột, thừa một dòng.", "Gửi tệp, kiểm tra phản hồi và số dòng lưu, xóa dữ liệu thử.", "Bộ smoke nhập dữ liệu hoặc hồi quy toàn bộ CSV."],
                    ["Quản lý", "Ẩn danh, có phiên bản, tái tạo được.", "Tách thiết lập và kỳ vọng, tránh phụ thuộc thứ tự.", "Gắn nhãn, cấu hình lịch chạy, báo cáo theo nhóm."],
                ],
            ),
            _p("Một script tham số hóa có thể chạy với nhiều bộ dữ liệu tạo ra nhiều ca có tên riêng. Một ca có thể thuộc cả smoke và regression. Kết quả mong đợi phải được xác định độc lập để tránh lặp lại cùng sai sót với mã đang kiểm thử."),
        ],
        "Đồ án thể hiện rõ ba vai trò trong quy ước pytest.",
        [
            "**Data** dùng `tests/fixtures/csv/example.csv` làm mẫu, tạo bản biến thể khi kiểm tra dữ liệu lỗi để giữ mẫu gốc ổn định.",
            "**Script** gồm các tệp `test_*.py`, chẳng hạn `e2e_tests/api/test_infra_smoke_e2e.py`. Fixture trong `e2e_tests/api/conftest.py` hỗ trợ thiết lập.",
            "**Suite** có thể chọn bằng thư mục `backend/tests/unit`, `backend/tests/integration` hoặc marker `infra`, `tier1` đến `tier4` trong `e2e_tests/pytest.ini`.",
        ],
    ),
    _question(
        13,
        "Test Summary Report · Metrics",
        "Một Test Summary Report cần có những nội dung gì? Những chỉ số nào giúp đánh giá chất lượng sản phẩm?",
        [
            _p("Báo cáo tổng kết phải giúp người quyết định hiểu đã kiểm thử gì, trên bản nào, kết quả đáng tin đến đâu và rủi ro nào còn lại. Ghi mục tiêu, phạm vi loại trừ, môi trường, thời gian, sai khác kế hoạch, tiêu chí ra và khuyến nghị."),
            _table(
                "Cách đọc các chỉ số cùng mẫu số",
                ["Chỉ số", "Cách tính hoặc trình bày", "Ý nghĩa và giới hạn"],
                [
                    ["Tiến độ chạy", "100 × (Pass + Fail) / Số ca dự kiến áp dụng", "Ghi riêng Blocked, Untested và N/A. Công bố quy ước đếm ca đã chạy."],
                    ["Tỷ lệ đạt", "100 × Pass / (Pass + Fail)", "Chỉ phản ánh các ca đã có kết luận. Mẫu số bằng 0 thì ghi N/A."],
                    ["Độ phủ", "Tỷ lệ yêu cầu được kiểm tra, câu lệnh và kết quả nhánh đã đi qua.", "Chỉ ra khoảng trống, cần đọc cùng chất lượng điều kiện kiểm tra."],
                    ["Khuyết tật", "Số mở, đóng, mở lại theo mức độ, tuổi lỗi, mô-đun và xu hướng.", "Một lỗi chặn giao dịch có thể quan trọng hơn nhiều lỗi trình bày."],
                    ["Rủi ro còn lại", "Ca bắt buộc chưa xác minh, điểm nghẽn, tác động, người xử lý và hạn.", "Là cơ sở để khuyến nghị phát hành, giới hạn phạm vi hoặc hoãn."],
                ],
            ),
            _steps(
                "Đối chiếu mẫu nhật ký lỗi và các trường bắt buộc.",
                "Tạo riêng nhật ký lỗi đơn vị và hệ thống.",
                "Đối chiếu lần chạy tự động Lab 3 với báo cáo và JUnit.",
                "Ghi kết quả từng ca đơn vị vào Lab 2.",
                "Liên kết lỗi đơn vị với ca tái hiện, bản sửa và kết quả hồi quy.",
                "Kiểm thử hộp đen trên ứng dụng, ghi môi trường và bằng chứng trực tiếp.",
                "Cập nhật từng trạng thái ca vào Lab 1, bảo toàn các ca chưa chạy.",
                "Ghi lỗi hệ thống, đối chiếu tổng, nêu lỗi mở và tiêu chí kiểm tra lại.",
            ),
        ],
        "Tám bước trên theo `docs/testing/lab4/Lab4_Test_Execution_And_Defect_Report.md:21-34`. Các bộ có mẫu số và mục đích khác nhau.",
        [
            "Lab 1 v1.5 có 989 ca trên 21 mô-đun, 981 Pass, 1 Fail và 7 Untested. Tiến độ là 982/989 ≈ 99,29%, tỷ lệ đạt trên số đã chạy là 981/982 ≈ 99,90%.",
            "Lab 2 v1.6 ghi 870/870 Pass trên 84 trang. Lab 3 ghi 1.250/1.250 Pass trong 268,785 giây, gồm 807 đơn vị, 353 tích hợp và 90 ca tự động hóa AuthService.",
            "Lab 3 báo cáo độ phủ câu lệnh 94,37% (11.252/11.923), nhánh 83,78% (3.006/3.588), kết hợp 91,92%.",
            "Lab 4 có 18/18 lỗi đơn vị và 16/17 lỗi hệ thống đã đóng. Còn `SYS-001` Open và cần theo dõi riêng kết quả API E2E 55/58.",
        ],
    ),
    _question(
        14,
        "Login · OTP · Account Lockout",
        "Hãy thiết kế Test Scenario và các Test Case trọng tâm cho chức năng đăng nhập có xác thực OTP và khóa tài khoản.",
        [
            _p("**Kịch bản** gồm xác thực mật khẩu, phát và kiểm tra OTP, ngăn dùng lại, khóa sau nhiều lần sai và phục hồi. Mỗi ca dùng tài khoản hoạt động riêng, đồng hồ điều khiển được và kênh nhận mã thử nghiệm."),
            _callout("Giả thiết của bài tập", "Ba mật khẩu sai liên tiếp khóa tài khoản 15 phút. OTP gắn với phiên xác thực, dùng một lần, có hiệu lực khi tuổi mã nhỏ hơn 5 phút. Chỉ cấp phiên sau khi cả hai bước đạt. Chính sách giới hạn thử OTP được xét riêng."),
            _table(
                "Tám ca trọng tâm cho đăng nhập hai bước",
                ["ID", "Tiền điều kiện", "Thao tác và dữ liệu", "Kết quả mong đợi"],
                [
                    ["TC01", "Chưa khóa, fail = 0.", "Nhập đúng mật khẩu, dừng trước bước OTP.", "Phát một thử thách OTP, chưa cấp phiên truy cập."],
                    ["TC02", "Đang chờ OTP.", "Nhập mã đúng sau 4 phút 59 giây.", "Đăng nhập thành công, cấp một phiên, tiêu thụ mã, fail = 0."],
                    ["TC03", "Mã còn hạn.", "Nhập OTP sai.", "Từ chối, ghi nhận lần thử OTP, chưa tạo phiên."],
                    ["TC04", "Mã chưa dùng.", "Nhập mã đúng tại đúng 5 phút.", "Mã hết hạn, yêu cầu mã mới, chưa tạo phiên."],
                    ["TC05", "Mã đã dùng thành công.", "Gửi lại cùng mã trong thời hạn cũ.", "Từ chối phát lại, không phát sinh phiên thứ hai."],
                    ["TC06", "fail = 0.", "Nhập sai hai lần, sau đó đúng mật khẩu và OTP.", "Sau hai lần vẫn được thử, đăng nhập xong đặt fail = 0."],
                    ["TC07", "fail = 2.", "Nhập sai lần ba, thử mật khẩu đúng sau 14 phút.", "Khóa ngay lần ba, vẫn khóa ở phút 14, không gửi OTP."],
                    ["TC08", "Đã khóa tại t₀.", "Tại t₀ + 15 phút, nhập đúng mật khẩu và OTP mới.", "Tự mở khóa, thực hiện lại đủ hai bước, chỉ tạo một phiên."],
                ],
            ),
            _p("Ngoài tám ca trên, nên kiểm tra hai yêu cầu dùng mã đồng thời. Quan sát số phiên thực tế và sự kiện kiểm toán, tránh ghi giá trị OTP vào bằng chứng."),
        ],
        "Đây là bài thiết kế OTP giả định. `FR-AUT-001` đến `FR-AUT-006` của đồ án dùng xác minh email và cơ chế giới hạn tần suất.",
        [
            "`docs/requirements/traceability.md:31-36` mô tả đăng ký, đăng nhập, phiên, quyền sở hữu, xác minh email và khôi phục mật khẩu. `FR-AUT-002` có giới hạn qua Redis.",
            "Với `FR-AUT-005`, dùng Mailpit nhận liên kết thử. Token lưu dưới dạng băm, dùng một lần và hết hạn sau 24 giờ. Thử ngay trước hạn, tại hạn và dùng lại sau thành công.",
            "Đối chiếu `backend/tests/unit/test_link_service.py` và `backend/tests/integration/test_auth_api.py`. Token đặt lại mật khẩu theo `FR-AUT-006` có thời hạn riêng là 30 phút.",
        ],
    ),
    _question(
        15,
        "Agile · Docs-as-Code · RTM",
        "Trong dự án Agile thường xuyên thay đổi yêu cầu nghiệp vụ, làm thế nào để giữ nhất quán giữa SRS, Test Case và RTM?",
        [
            _steps(
                "Chốt thay đổi với người sở hữu yêu cầu bằng ví dụ chấp nhận cụ thể. Ghi phiên bản SRS, lý do, ngày hiệu lực và phạm vi bị thay thế.",
                "Giữ ID bất biến. Nếu tách hoặc gộp yêu cầu, cấp ID mới khi cần, đánh dấu ID cũ ngừng dùng và liên kết lịch sử thay vì tái sử dụng.",
                "Dùng RTM theo cả hai hướng để tìm mã, ca, dữ liệu, tài liệu API, lỗi và báo cáo chịu tác động. So sánh hành vi cũ với hành vi mới ở biên.",
                "Áp dụng Docs-as-Code. Trong cùng đề nghị thay đổi, cập nhật tài liệu, ca thủ công, script, kỳ vọng và ma trận. BA, developer và tester cùng rà soát.",
                "Cho CI phát hiện ID trùng, liên kết hỏng, yêu cầu thiếu ca và ca mồ côi. Chạy hồi quy theo ảnh hưởng, tạo lại đầu ra từ nguồn có phiên bản và lưu bằng chứng theo bản dựng.",
            ),
            _callout("Tiêu chí hoàn thành", "Một thay đổi chỉ đủ bằng chứng khi truy được từ phiên bản yêu cầu đến kết quả mới, đồng thời vẫn tái dựng được báo cáo của phiên bản cũ."),
        ],
        "Dùng `docs/requirements/srs-notes.md` và `docs/requirements/traceability.md` để đồng bộ với nguồn SRS v1.2 bên ngoài.",
        [
            "Giữ mã `FR-*`, `BB-*` và `UT-*` ổn định. Đợt cập nhật Lab 2 thêm `UT-728` đến `UT-808`, không đổi số các ca lịch sử.",
            "Các trình tạo `scripts/lab4/build_unit_lab4.py` và `scripts/lab4/build_system_lab4.py` hỗ trợ tái tạo hồ sơ. Đối chiếu gói bằng `scripts/lab4/verify_lab4_deliverables.py`.",
            "Khi yêu cầu chưa duyệt như `TBD-04`, ghi rõ trạng thái chờ. Chỉ kiểm tra luồng `USER_CUSTOM`, không tự tạo mẫu chính thức L1–L5.",
        ],
    ),
    _question(
        16,
        "Equivalence Partitioning · Boundary Value Analysis",
        "So sánh phân vùng tương đương (EP) và phân tích giá trị biên (BVA). Khi nào nên kết hợp hai kỹ thuật?",
        [
            _table(
                "Hai kỹ thuật thiết kế ca hộp đen",
                ["Tiêu chí", "EP — Phân vùng tương đương", "BVA — Phân tích giá trị biên"],
                [
                    ["Cơ sở", "Chia miền thành các lớp được kỳ vọng xử lý như nhau, kể cả lớp sai.", "Tập trung vào nơi hành vi đổi giữa hai lớp có thứ tự."],
                    ["Cách chọn", "Ít nhất một đại diện mỗi lớp, tách từng lý do không hợp lệ.", "Chọn giá trị trên biên và lân cận theo đơn vị nhỏ nhất có ý nghĩa."],
                    ["Lỗi dễ phát hiện", "Bỏ sót loại đầu vào, xử lý nhầm nhóm hoặc bỏ kiểm tra định dạng.", "Lệch một đơn vị, sai dấu so sánh, nhầm giới hạn bao hàm."],
                    ["Hạn chế", "Đại diện giữa miền có thể bỏ qua sai sót ngay mép.", "Khó áp dụng cho các nhãn không có thứ tự, có thể bỏ sót quy tắc ở giữa."],
                ],
            ),
            _p("Dùng EP trước để xác định các lớp, sau đó dùng BVA cho mỗi ranh giới có thứ tự. Với miền số nguyên đóng từ a đến b, thử a−1, a, a+1, b−1, b, b+1 và một điểm giữa. Nếu các điểm trùng nhau thì gộp ca."),
            _table(
                "Ví dụ mật khẩu từ 12 đến 1.024 ký tự, giả sử các quy tắc khác đều thỏa",
                ["Lớp EP", "Đại diện", "Ca BVA", "Kỳ vọng"],
                [
                    ["Dưới 12", "8", "11", "Từ chối vì quá ngắn."],
                    ["12 đến 1.024", "32", "12, 13, 1.023, 1.024", "Chấp nhận về độ dài."],
                    ["Trên 1.024", "1.100", "1.025", "Từ chối vì quá dài."],
                ],
            ),
        ],
        "Mỗi giới hạn cần được kiểm tra riêng để xác định đúng nguyên nhân từ chối.",
        [
            "`FR-AUT-001` tại `docs/requirements/traceability.md:31` quy định mật khẩu 12–1.024 ký tự. Phân biệt số ký tự với kích thước chuỗi khi mã hóa.",
            "`docs/requirements/srs-notes.md:5` giới hạn CSV ở 20 MiB và 10.000 dòng. Thử 20.971.519, 20.971.520, 20.971.521 byte khi số dòng nhỏ, rồi 9.999, 10.000, 10.001 dòng với tệp nhỏ.",
            "Với Python, kiểm tra 1.048.575, 1.048.576, 1.048.577 byte và lần lượt 0, 1, 2, 499, 500, 501 hàm hợp lệ có tên khác nhau theo `docs/api/contracts/sources.md:14-16`.",
        ],
    ),
    _question(
        17,
        "Decision Table Testing · Chiết khấu",
        "Trình bày kỹ thuật kiểm thử bảng quyết định (Decision Table Testing). Minh họa bằng ví dụ tính chiết khấu cho khách hàng.",
        [
            _p("Bảng quyết định liên kết tổ hợp điều kiện với hành động. Liệt kê miền giá trị, tạo quy tắc, loại tổ hợp bất khả thi, kiểm tra xung đột rồi chỉ gộp khi toàn bộ hành động giống nhau. Mỗi hàng sau đây là một quy tắc khả thi."),
            _formula("Tiền giảm = round(subtotal × rate / 100, 2)", "Hàm trả số tiền giảm. Chuẩn hóa hạng bằng strip().upper() sau khi kiểm tra số tiền âm. Ký hiệu - là điều kiện không ảnh hưởng."),
            _table(
                "Bảng quyết định đầy đủ theo calculate_tier_discount",
                ["Quy tắc", "Hạng sau chuẩn hóa", "Điều kiện subtotal", "Hành động", "Ví dụ → kết quả"],
                [
                    ["R1", "-", "< 0", "Ném ValueError", "−1, GOLD → ValueError"],
                    ["R2", "SILVER", "0 ≤ x < 500", "5%", "499 → 24,95"],
                    ["R3", "SILVER", "x ≥ 500", "7%", "500 → 35,00"],
                    ["R4", "GOLD", "0 ≤ x < 100", "5%", "99 → 4,95"],
                    ["R5", "GOLD", "x ≥ 100", "10%", "100 → 10,00"],
                    ["R6", "PLATINUM", "0 ≤ x < 1.000", "15%", "999 → 149,85"],
                    ["R7", "PLATINUM", "x ≥ 1.000", "20%", "1.000 → 200,00"],
                    ["R8", "Hạng khác", "x ≥ 0", "0%", "1.000, BASIC → 0,00"],
                ],
            ),
            _p("Với x hữu hạn, số âm rơi vào R1 trước khi xét hạng. Phần còn lại được phân theo hạng và hai nửa quanh ngưỡng, nên không có khoảng trống. Thêm ca x = 0, tên hạng có khoảng trắng và chữ thường, cùng một số tiền cần làm tròn."),
        ],
        "Bảng lấy quy tắc từ `outputs/uit-demo/order_pricing_sut.py:1-17`. Cùng kỹ thuật áp dụng được cho quyền thực thi.",
        [
            "Tại `backend/app/modules/execution/service.py:155-175`, với ID cụ thể, lượt sinh phải thuộc dự án, đã `COMPLETED`, có `parsed_code` và `eligible` bằng true.",
            "Kiểm tra theo thứ tự ưu tiên. Không tìm thấy lượt thì trả `NOT_FOUND`. Lượt chưa hoàn tất hoặc thiếu một điều kiện tĩnh thì trả `INPUT_INVALID`. Khi mọi điều kiện đạt mới đi tiếp đến cổng thực thi.",
            "`SYS-014` là ca hồi quy quan trọng khi mã và kết quả tĩnh có vẻ hợp lệ nhưng trạng thái sinh chưa hoàn tất.",
        ],
    ),
    _question(
        18,
        "State Transition Testing · Đơn hàng",
        "Trình bày kỹ thuật kiểm thử chuyển trạng thái (State Transition Testing). Minh họa bằng bài toán quản lý trạng thái đơn hàng.",
        [
            _p("Cùng một sự kiện có thể cho kết quả khác tùy lịch sử. Mô hình gồm trạng thái hiện tại, sự kiện, điều kiện bảo vệ, hành động và trạng thái kế tiếp. Cần kiểm tra cả phản hồi lẫn tác dụng phụ tích lũy."),
            _table(
                "Ví dụ cửa hàng cho phép hủy trước khi giao cho đơn vị vận chuyển",
                ["Trạng thái trước", "Sự kiện và điều kiện", "Trạng thái sau", "Kết quả và tác dụng phụ"],
                [
                    ["Chờ xác nhận", "Xác nhận khi đủ tồn", "Đã xác nhận", "Hợp lệ, giữ hàng một lần."],
                    ["Chờ xác nhận", "Khách hủy", "Đã hủy", "Hợp lệ, không phát sinh giao hàng."],
                    ["Đã xác nhận", "Hủy trước bàn giao", "Đã hủy", "Hợp lệ, trả tồn và xử lý hoàn tiền nếu đã thu."],
                    ["Đã xác nhận", "Bàn giao thành công", "Đang giao", "Hợp lệ, lưu mã vận chuyển."],
                    ["Đang giao", "Xác nhận đã nhận", "Đã giao", "Hợp lệ, ghi nhận hoàn tất một lần."],
                    ["Chờ xác nhận", "Báo đã giao ngay", "Chờ xác nhận", "Từ chối nhảy bước, không ghi doanh thu."],
                    ["Đã giao", "Hủy đơn", "Đã giao", "Từ chối, xử lý trả hàng theo quy trình riêng."],
                    ["Đã hủy", "Bàn giao hoặc hủy lại", "Đã hủy", "Không giao và không hoàn tiền thêm lần nữa."],
                ],
            ),
            _formula("Độ phủ chuyển hợp lệ = 100 × Số chuyển hợp lệ khác nhau đã thử / Tổng số chuyển hợp lệ", "Bảng mẫu có 5 chuyển hợp lệ. Đo riêng các chuyển cấm và chuỗi hai bước. Chạm mọi trạng thái vẫn có thể bỏ sót đường hủy sau xác nhận."),
        ],
        "Máy trạng thái `ExecutionStatus` có 9 giá trị tại `backend/app/modules/execution/models.py:16-28`.",
        [
            "Luồng thông thường là `QUEUED → PENDING → RUNNING`, sau đó có thể là `COMPLETED`, `FAILED` hoặc `TIMEOUT`. `COMPLETED` chỉ cho biết runner đã hoàn tất, từng ca vẫn có thể trượt.",
            "Hủy khi đang chạy đi qua `CANCELLING → CANCELLED`, còn hủy lúc xếp hàng hoặc chuẩn bị có thể tới thẳng `CANCELLED` theo `backend/app/modules/execution/service.py:351-355`.",
            "Khi sandbox bị vô hiệu hóa, kiểm tra trạng thái cuối `BLOCKED`, không sinh số đo runtime giả. Thử yêu cầu hủy muộn để bảo đảm không ghi đè kết quả cuối.",
        ],
    ),
    _question(
        19,
        "Bài tập ATM · EP và BVA",
        "ATM cho rút từ 50.000 đến 20.000.000 đồng, số tiền phải là bội số của 50.000 và không vượt quá số dư. Hãy phân vùng tương đương và thiết kế Test Case theo giá trị biên.",
        [
            _p("Gọi x là số tiền yêu cầu, B là số dư khả dụng ngay trước mỗi ca. Giả sử tiền tính theo đồng nguyên, không phí, ATM đủ tiền và không có hạn mức khác. Mỗi ca khôi phục B ban đầu."),
            _formula("Hợp lệ ⇔ 50.000 ≤ x ≤ 20.000.000 và x mod 50.000 = 0 và x ≤ B", "Mức rút lớn nhất khả thi là 50.000 × floor(min(B, 20.000.000) / 50.000). Nếu B < 50.000 thì không có khoản rút hợp lệ."),
            _table(
                "EP theo thứ tự phân loại để mỗi giá trị chỉ thuộc một lớp",
                ["Lớp", "Điều kiện sau khi loại các lớp phía trên", "Đại diện", "Kết quả"],
                [
                    ["I0", "Thiếu dữ liệu, sai kiểu hoặc không nguyên đồng nếu giao diện cho nhập.", "Trống, chữ, 50.000,5", "Báo lỗi định dạng."],
                    ["I1", "x < 50.000, gồm cả âm và 0.", "0, 49.999", "Dưới mức tối thiểu."],
                    ["I2", "x > 20.000.000.", "20.050.000", "Vượt trần giao dịch."],
                    ["I3", "Trong khoảng nhưng x mod 50.000 ≠ 0.", "50.001, 99.999", "Sai mệnh giá."],
                    ["I4", "Trong khoảng, đúng bội, x > B.", "10.050.000 khi B = 10 triệu", "Không đủ số dư."],
                    ["V1", "Trong khoảng, đúng bội, x ≤ B.", "50.000 hoặc 10.000.000 khi B = 10 triệu", "Cho rút, số dư mới bằng B − x."],
                ],
            ),
            _p("BVA cần hai bước nhảy. Dịch 1 đồng để kiểm tra dấu so sánh và mệnh giá. Dịch 50.000 đồng để giữ điều kiện chia hết, nhờ đó cô lập biên số dư hoặc trần. Các dòng sai nhiều điều kiện chỉ buộc từ chối nếu đặc tả chưa quy định thứ tự báo lỗi."),
            _table(
                "Kịch bản A — B = 10.000.000 đồng, biên trên hữu hiệu do số dư quyết định",
                ["Ca", "x (đồng)", "Điểm kiểm tra", "Kết quả", "Số dư sau (đồng)"],
                [
                    ["A01", "0", "Bội số dưới mức tối thiểu", "Từ chối", "10.000.000"],
                    ["A02", "49.999", "Dưới đáy 1 đồng, sai bội", "Từ chối", "10.000.000"],
                    ["A03", "50.000", "Đúng đáy", "Cho rút", "9.950.000"],
                    ["A04", "50.001", "Trên đáy 1 đồng, sai bội", "Từ chối", "10.000.000"],
                    ["A05", "99.999", "Thiếu 1 đồng so với bội kế", "Từ chối", "10.000.000"],
                    ["A06", "100.000", "Bội kế tiếp", "Cho rút", "9.900.000"],
                    ["A07", "9.950.000", "Dưới số dư một bước", "Cho rút", "50.000"],
                    ["A08", "9.999.999", "Dưới số dư 1 đồng, sai bội", "Từ chối", "10.000.000"],
                    ["A09", "10.000.000", "Đúng số dư", "Cho rút", "0"],
                    ["A10", "10.000.001", "Vượt số dư, sai bội", "Từ chối", "10.000.000"],
                    ["A11", "10.050.000", "Vượt số dư một bước, đúng bội", "Từ chối", "10.000.000"],
                    ["A12", "20.000.000", "Đúng trần nhưng thiếu tiền", "Từ chối", "10.000.000"],
                    ["A13", "20.050.000", "Vượt cả hai giới hạn", "Từ chối", "10.000.000"],
                ],
            ),
            _table(
                "Kịch bản B — B = 25.000.000 đồng, trần giao dịch quyết định biên trên",
                ["Ca", "x (đồng)", "Điểm kiểm tra", "Kết quả", "Số dư sau (đồng)"],
                [
                    ["B01", "49.999", "Dưới đáy, sai bội", "Từ chối", "25.000.000"],
                    ["B02", "50.000", "Đúng đáy", "Cho rút", "24.950.000"],
                    ["B03", "50.001", "Trên đáy, sai bội", "Từ chối", "25.000.000"],
                    ["B04", "99.999", "Sai bội", "Từ chối", "25.000.000"],
                    ["B05", "100.000", "Bội kế tiếp", "Cho rút", "24.900.000"],
                    ["B06", "10.000.000", "Giá trị giữa miền", "Cho rút", "15.000.000"],
                    ["B07", "10.050.000", "Đối chứng A11 khi đủ tiền", "Cho rút", "14.950.000"],
                    ["B08", "19.950.000", "Dưới trần một bước", "Cho rút", "5.050.000"],
                    ["B09", "19.999.999", "Dưới trần 1 đồng, sai bội", "Từ chối", "25.000.000"],
                    ["B10", "20.000.000", "Đúng trần", "Cho rút", "5.000.000"],
                    ["B11", "20.000.001", "Trên trần 1 đồng, sai bội", "Từ chối", "25.000.000"],
                    ["B12", "20.050.000", "Trên trần một bước, đủ tiền", "Từ chối", "25.000.000"],
                ],
            ),
            _callout("Kiểm tra tác dụng phụ", "Ca đạt phải nhả đúng tiền và ghi nợ đúng một lần. Ca bị từ chối không nhả tiền, không ghi nợ. A11 và B07 cô lập tác động của số dư, B12 cô lập trần giao dịch."),
        ],
        "Có thể chuyển cách cô lập điều kiện sang các bộ nhập liệu của Test Quality Lab.",
        [
            "Ở `backend/app/modules/datasets/csv_import.py`, dùng tệp nhỏ khi thử 10.001 dòng để lỗi kích thước 20 MiB không che mất lỗi số dòng.",
            "Với `FR-PYS-002`, giữ tệp dưới 1 MiB khi chuyển từ 500 lên 501 hàm. Kiểm tra đầu vào bị từ chối không tạo phiên bản nguồn hợp lệ mới.",
        ],
    ),
    _question(
        20,
        "Bài tập khuyến mãi · Collapsed Decision Table",
        "Hệ thống thương mại điện tử xét loại khách hàng, giá trị đơn, mã giảm giá và phương thức thanh toán. Có bao nhiêu quy tắc? Hãy lập bảng quyết định rút gọn và thiết kế bộ Test Case tối ưu.",
        [
            _formula("2 × 2 × 2 × 2 = 2^4 = 16 quy tắc đầy đủ", "Bốn yếu tố nhị phân là VIP hoặc Thường, đơn từ 1 triệu đồng hoặc dưới ngưỡng, mã hợp lệ hoặc không, thanh toán Ví/Thẻ hoặc COD. Giả sử mọi tổ hợp đều khả thi."),
            _callout("Giả thiết về chính sách khuyến mãi", "Bốn yếu tố chỉ xác định số tổ hợp. Để minh họa đúng 7 quy tắc, giả sử đơn dưới 1 triệu giảm 5% cho VIP, 0% cho khách thường. Từ 1 triệu, VIP giảm 15% và thêm 5 điểm phần trăm nếu có mã hợp lệ. Khách thường giảm 7% nếu không có mã hợp lệ, có mã thì giảm 12% qua Ví/Thẻ hoặc 10% qua COD. Chỉ xét tiền giảm, không cộng ưu đãi khác."),
            _table(
                "Bảng quyết định rút gọn. Dấu - nghĩa là giá trị nào của cột cũng cho cùng hành động",
                ["Rule", "Loại KH", "Đơn ≥ 1 triệu", "Mã hợp lệ", "Thanh toán", "Giảm", "Số tổ hợp"],
                [
                    ["R1", "VIP", "Có", "Có", "-", "20%", "2"],
                    ["R2", "VIP", "Có", "Không", "-", "15%", "2"],
                    ["R3", "VIP", "Không", "-", "-", "5%", "4"],
                    ["R4", "Thường", "Có", "Có", "Ví/Thẻ", "12%", "1"],
                    ["R5", "Thường", "Có", "Có", "COD", "10%", "1"],
                    ["R6", "Thường", "Có", "Không", "-", "7%", "2"],
                    ["R7", "Thường", "Không", "-", "-", "0%", "4"],
                ],
            ),
            _p("Khai triển mỗi dấu gạch thành hai giá trị. Bảy hàng không giao nhau và bao phủ 2 + 2 + 4 + 1 + 1 + 2 + 4 = 16 tổ hợp. Có bảy mức giảm khác nhau nên với mục tiêu phủ quy tắc, cần ít nhất bảy ca."),
            _table(
                "Bảy ca đại diện. Giá trị đơn tính bằng đồng trước giảm",
                ["Ca", "KH", "Đơn", "Mã hợp lệ", "Thanh toán", "Tiền giảm", "Phải trả"],
                [
                    ["TC1/R1", "VIP", "1.000.000", "Có", "Ví/Thẻ", "200.000", "800.000"],
                    ["TC2/R2", "VIP", "1.000.000", "Không", "COD", "150.000", "850.000"],
                    ["TC3/R3", "VIP", "900.000", "Có", "COD", "45.000", "855.000"],
                    ["TC4/R4", "Thường", "1.000.000", "Có", "Ví/Thẻ", "120.000", "880.000"],
                    ["TC5/R5", "Thường", "1.000.000", "Có", "COD", "100.000", "900.000"],
                    ["TC6/R6", "Thường", "1.000.000", "Không", "Ví/Thẻ", "70.000", "930.000"],
                    ["TC7/R7", "Thường", "999.999", "Không", "COD", "0", "999.999"],
                ],
            ),
            _p("Để kiểm chứng việc gộp, đổi riêng từng cột có dấu gạch và kiểm tra mức giảm bất biến. Nếu mã còn bị tiêu thụ, hoặc Ví và Thẻ có phí khác nhau, cần bổ sung hành động và xem lại phép gộp. Có thể thêm ca 1.000.001 đồng khi đã chốt quy tắc làm tròn."),
        ],
        "Trong đồ án, chỉ nên gộp quy tắc khi cả dữ liệu lưu và phản hồi quan sát được đều giống nhau.",
        [
            "Ví dụ `SYS-014` tại `backend/app/modules/execution/service.py:166-175` cho thấy trạng thái sinh là điều kiện bắt buộc dù đã có mã.",
            "Với `FR-EVL-007`, không gộp trường hợp chưa duyệt assertion với đã duyệt toàn bộ nhưng không có assertion hữu ích. Đầu ra lần lượt là `N/A` và `0.0%`.",
        ],
    ),
    _question(
        21,
        "Bài tập khóa tài khoản · State Transition",
        "Tài khoản bị khóa sau 3 lần đăng nhập sai liên tiếp và tự mở khóa sau 15 phút. Hãy vẽ sơ đồ trạng thái và thiết kế các Test Case hợp lệ, không hợp lệ và tại biên.",
        [
            _p("Ký hiệu A0, A1, A2 là tài khoản hoạt động với 0, 1, 2 lần sai liên tiếp. L là trạng thái khóa. Lấy t₀ tại lần sai thứ ba, thời gian khóa là khoảng từ t₀ đến trước t₀ + 15 phút. Giả sử thao tác trong lúc khóa không gia hạn đồng hồ."),
            {"type": "diagram", "name": "state_lockout", "caption": "Sai liên tiếp dẫn từ A0 qua A1, A2 đến L. Đúng khi còn hoạt động đặt lại bộ đếm. Hết 15 phút đưa tài khoản về A0."},
            _table(
                "Chuyển trạng thái và hành động quan sát được",
                ["Từ", "Sự kiện hoặc điều kiện", "Đến", "Kỳ vọng"],
                [
                    ["A0", "Sai", "A1", "Từ chối, fail = 1."],
                    ["A1", "Sai", "A2", "Từ chối, fail = 2, vẫn cho thử."],
                    ["A2", "Sai", "L", "Từ chối, ghi thời điểm khóa t₀ và hạn mở."],
                    ["A0, A1, A2", "Đúng", "A0", "Đăng nhập thành công, fail = 0."],
                    ["L", "Đúng hoặc sai trước hạn", "L", "Cấm đăng nhập, không cấp phiên, giữ hạn cũ."],
                    ["L", "Đủ 15 phút", "A0", "Tự mở, chưa tự đăng nhập, fail = 0."],
                    ["L", "Yêu cầu đầu tiên đúng hạn hoặc muộn hơn", "A0 hoặc A1", "Xử lý hết khóa trước. Nếu đúng thì thành công, nếu sai thì fail = 1."],
                ],
            ),
            _table(
                "Các chuỗi ca độc lập với đồng hồ kiểm thử",
                ["Ca", "Chuỗi sự kiện", "Điểm cần xác nhận"],
                [
                    ["T1", "A0 → sai → sai → đúng → sai", "Qua A2 rồi về A0, kết thúc A1. Lần đúng đã cắt chuỗi sai."],
                    ["T2", "A0 → sai → sai → sai", "Chỉ lần thứ ba gây khóa, không có phiên đăng nhập."],
                    ["T3", "L → đúng ở phút 14", "Vẫn L, cấm chuyển thẳng sang đăng nhập thành công."],
                    ["T4", "L → sai ở 14 phút 59 giây", "Giữ L và hạn mở ban đầu."],
                    ["T5", "L → đúng tại phút 15", "Hết khóa, đăng nhập thành công, fail = 0."],
                    ["T6", "L → sai tại 15 phút 1 giây", "Mở khóa rồi tính lần sai đầu tiên, A1."],
                ],
            ),
            _p("Dùng đồng hồ giả để tránh chờ thật. Bổ sung hai yêu cầu sai đồng thời khi fail = 2 để kiểm tra việc cập nhật bộ đếm và tạo đúng một mốc khóa."),
        ],
        "Có thể chuyển cách kiểm tra bộ đếm và thời gian sang các cơ chế giới hạn của đồ án.",
        [
            "`FR-AUT-002` dùng Redis và có `backend/tests/unit/test_rate_limit.py`. Mốc 3 lần và 15 phút thuộc bài tập, chưa phải quy tắc đăng nhập được xác nhận cho đồ án.",
            "Với `PROVIDER_PAUSED` tại `backend/app/modules/generation/service.py:683-690`, kiểm tra trước và sau thời gian chờ, đồng thời theo dõi số lần thật sự gọi adapter.",
        ],
    ),
    _question(
        22,
        "Pairwise · All-Pairs · L9(3^4)",
        "Áp dụng Pairwise Testing cho trình duyệt, hệ điều hành, thiết bị và ngôn ngữ như thế nào? Phân tích hiệu quả và rủi ro bỏ sót lỗi.",
        [
            _p("Pairwise yêu cầu mỗi cặp giá trị khả thi của hai yếu tố bất kỳ xuất hiện ít nhất một lần. Giả sử ba kiểu thiết bị là các cấu hình khung nhìn mô phỏng trên máy tính, để mỗi trình duyệt có thể kết hợp với mỗi hệ điều hành và kích thước."),
            _steps(
                "Liệt kê miền của từng yếu tố cùng ràng buộc tương thích. Tạo danh sách các cặp giá trị có thể cùng xuất hiện trong ít nhất một cấu hình hợp lệ.",
                "Với thuật toán All-Pairs tham lam, chọn một cặp chưa phủ, lần lượt thêm giá trị giúp phủ nhiều cặp mới nhất và vẫn cho phép hoàn tất cấu hình.",
                "Đánh dấu các cặp vừa phủ, thêm hàng hoặc quay lui khi gặp ràng buộc. Dừng khi không còn cặp khả thi chưa phủ và kiểm tra lại bằng cách chiếu bảng lên từng cặp cột.",
            ),
            _formula("Vét cạn = 3^4 = 81 ca. Số cặp giá trị cần phủ = C(4, 2) × 3² = 54", "Mỗi hàng phủ 6 cặp, nên cần ít nhất 9 hàng. Với bốn yếu tố ba mức tự do, mảng trực giao L9 đạt cận này. Thuật toán tham lam nói chung không đảm bảo tối ưu."),
            _table(
                "Mảng trực giao L9(3^4) cho bốn yếu tố ba mức",
                ["Ca", "Trình duyệt", "Hệ điều hành", "Thiết bị mô phỏng", "Ngôn ngữ"],
                [
                    ["01", "Chrome", "Windows", "Máy tính", "Việt"],
                    ["02", "Chrome", "macOS", "Máy tính bảng", "Anh"],
                    ["03", "Chrome", "Linux", "Điện thoại", "Nhật"],
                    ["04", "Firefox", "Windows", "Máy tính bảng", "Nhật"],
                    ["05", "Firefox", "macOS", "Điện thoại", "Việt"],
                    ["06", "Firefox", "Linux", "Máy tính", "Anh"],
                    ["07", "Edge", "Windows", "Điện thoại", "Anh"],
                    ["08", "Edge", "macOS", "Máy tính", "Nhật"],
                    ["09", "Edge", "Linux", "Máy tính bảng", "Việt"],
                ],
            ),
            _p("Mỗi cặp cột có đúng chín cặp giá trị khác nhau. Tiết kiệm 72/81 ≈ 88,89% số ca. Tổ hợp Firefox, Linux và điện thoại vẫn vắng mặt dù từng cặp của nó đã xuất hiện. Bổ sung kiểm thử ba chiều cho vùng rủi ro, ca từng phát sinh lỗi và một số thiết bị vật lý."),
        ],
        "Áp dụng cho ma trận Provider × Model × Prompt ở màn hình thiết lập thí nghiệm.",
        [
            "`frontend/src/features/experiments/ExperimentSetupPage.jsx:17-32` dùng bộ tính ma trận và nhận diện mô hình theo cặp nhà cung cấp, mô hình. Loại các cặp không được hỗ trợ trước khi sinh tổ hợp hợp lệ.",
            "Dùng phiên bản prompt `USER_CUSTOM` đã duyệt. Giữ riêng ca âm chọn mô hình không thuộc nhà cung cấp, ca đổi cấu hình và kiểm tra giới hạn 1.000 lượt dự kiến.",
            "Marker `tier3` ở `e2e_tests/pytest.ini:10` dành cho kết hợp theo cặp giữa tính năng. Các bộ ba lịch sử có rủi ro cao vẫn cần ca riêng.",
        ],
    ),
]
