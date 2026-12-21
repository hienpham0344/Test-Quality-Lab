"""Build the SE113 oral guide. Use --self-test for an isolated four-question fixture."""

import argparse
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.oral_exam import BAD_MARKUP, DEFAULT_MD, PARTS, STEM, parse_inline_runs
from scripts.oral_exam.render_docx import render_docx
from scripts.oral_exam.render_html_md import render_html, render_markdown
from scripts.oral_exam.verify_se113_oral_guide import (
    check_pdf,
    expected_ids,
    office_export,
    verify,
)

SELF_TEST_DIR = Path("/tmp/se113_selftest")
SELF_TEST_COUNTS = (1, 1, 2)


def _load_data():
    from scripts.oral_exam.data_meta import GUIDE_META
    from scripts.oral_exam.data_part1 import PART1_QUESTIONS
    from scripts.oral_exam.data_part2 import PART2_QUESTIONS
    from scripts.oral_exam.data_part3_a import PART3_A_QUESTIONS
    from scripts.oral_exam.data_part3_b import PART3_B_QUESTIONS

    return GUIDE_META, [
        *PART1_QUESTIONS,
        *PART2_QUESTIONS,
        *PART3_A_QUESTIONS,
        *PART3_B_QUESTIONS,
    ]


def _sample_data():
    meta = {
        "title": "Cẩm nang ôn tập vấn đáp cuối kỳ",
        "subtitle": "LLM Test Quality Lab · Dữ liệu giả lập để kiểm thử định dạng",
        "course": "SE113",
        "branch": "self-test",
        "baseline_date": "2026-12-21",
        "quick_stats_table": {
            "type": "table",
            "headers": ["Chỉ mục", "Giá trị mẫu"],
            "rows": [["Sơ đồ", "**4**"], ["Trạng thái", "0 | N/A | FAILED | TIMEOUT"]],
            "caption": "Bảng số liệu **minh họa**",
        },
        "opening_pitch_steps": {
            "type": "steps",
            "items": ["Giới thiệu **mục tiêu**.", "Trình bày một ví dụ `tool_for`."],
        },
        "srs_domain_table": {
            "type": "table",
            "headers": ["Miền", "Kiểm thử"],
            "rows": [["Tài khoản", "Chuyển trạng thái"], ["Đánh giá", "Bao phủ nhánh"]],
        },
    }
    items = []
    cases = [
        (
            "part1",
            "P1-01",
            "",
            "V-Model",
            "Các mức kiểm thử liên hệ với thiết kế thế nào?",
            "v_model",
        ),
        ("part2", "D-01", "", "Độ phức tạp", "Đếm các đường đi độc lập ra sao?", "cfg_tool_for"),
        (
            "part3",
            "S-01",
            "Nhóm A · Tài khoản",
            "Khóa tài khoản",
            "Khi nào đặt lại số lần sai?",
            "state_lockout",
        ),
        (
            "part3",
            "S-02",
            "Nhóm B · Tích hợp",
            "CI/CD",
            "Cổng chất lượng ngăn phát hành khi nào?",
            "cicd_pipeline",
        ),
    ]
    for part, qid, group, topic, question, diagram in cases:
        items.append(
            {
                "id": qid,
                "number": int(qid[-2:]),
                "part": part,
                "group": group,
                "topic": topic,
                "question": question,
                "theory_blocks": [
                    {
                        "type": "p",
                        "text": "Đo\u0302\u0301i chiếu **điều kiện** với `x < 3` & kết quả quan sát.",
                    },
                    {"type": "diagram", "name": diagram, "caption": f"Sơ đồ · **{topic}**"},
                ],
                "project_application": {
                    "summary": f"Minh họa **{topic}** bằng dữ liệu thử.",
                    "bullets": ["Đối chiếu với `expected`.", "Ghi nhận **kết quả** và bằng chứng."],
                },
            }
        )
    items[0]["theory_blocks"].extend(
        [
            {"type": "bullets", "items": ["Đọc yêu cầu.", "Xác định tiêu chí chấp nhận."]},
            {"type": "table", "headers": ["Đầu vào", "Ví dụ"], "rows": [["SRS", "`FR` & UAT"]]},
        ]
    )
    items[1]["theory_blocks"].extend(
        [
            {
                "type": "code",
                "lang": "python",
                "code": 'if x < 3 and y > 0:\n    print("A & B")',
                "caption": "Ví dụ `Python`",
            },
            {
                "type": "formula",
                "text": "V(G) = E - N + 2 = 11 - 9 + 2 = 4",
                "note": "Có **3** điểm quyết định.",
            },
        ]
    )
    items[2]["theory_blocks"].append(
        {
            "type": "callout",
            "title": "Lưu ý khi vấn đáp",
            "text": "So sánh mốc **15 phút** với `t < 15`.",
        }
    )
    items[3]["theory_blocks"].append({"type": "steps", "items": ["Chạy kiểm thử.", "Đọc báo cáo."]})
    return meta, items


def _chrome_pdf(html, pdf):
    with TemporaryDirectory(prefix="c-") as tmp:
        work = Path(tmp).resolve()
        os.chmod(work, 0o700)
        command = [
            "/usr/bin/google-chrome",
            "--headless",
            "--disable-gpu",
            "--disable-dev-shm-usage",
            "--no-sandbox",
            "--no-pdf-header-footer",
            f"--user-data-dir={work / 'p'}",
            f"--print-to-pdf={pdf.resolve()}",
            html.resolve().as_uri(),
        ]
        result = subprocess.run(command, cwd=work, capture_output=True, timeout=120)
        if result.returncode:
            if b"Operation not permitted" in result.stderr:
                raise PermissionError(f"Chrome exit {result.returncode}: Operation not permitted")
            raise RuntimeError(f"Chrome PDF export failed (exit {result.returncode})")
    check_pdf(pdf)


def _validate_items(items, counts):
    if [q["id"] for q in items] != expected_ids(counts):
        raise ValueError(f"Expected ordered question IDs for {counts}")
    part_by_prefix = {prefix: part for part, prefix, _ in PARTS}
    for item in items:
        prefix, number = item["id"].split("-")
        if item["part"] != part_by_prefix[prefix] or item["number"] != int(number):
            raise ValueError(f"Invalid part or number for {item['id']}")
        project = item["project_application"]
        if not item["theory_blocks"] or not (
            (project.get("summary") or "").strip()
            or any(s.strip() for s in project.get("bullets") or [])
        ):
            raise ValueError(f"Empty theory or project for {item['id']}")


def build(output_dir: Path, md_path: Path, *, self_test=False):
    if self_test:
        output_dir = SELF_TEST_DIR
        md_path = output_dir / f"{STEM}.md"
        if output_dir.is_symlink():
            raise ValueError("Self-test path must not be a symlink")
        meta, items = _sample_data()
        counts = SELF_TEST_COUNTS
    else:
        meta, items = _load_data()
        counts = (15, 21, 40)
    _validate_items(items, counts)
    if md_path.is_dir() or any(
        md_path.resolve() == (output_dir / f"{STEM}.{ext}").resolve()
        for ext in ("html", "docx", "pdf")
    ):
        raise ValueError("--md-path must be a separate Markdown file")
    output_dir.mkdir(parents=True, exist_ok=True)
    # Stage a fresh set so a failed conversion cannot reuse an old PDF or publish half a guide.
    with TemporaryDirectory(prefix=".se113-", dir=output_dir) as tmp:
        stage = Path(tmp).resolve()
        html, docx, pdf, md = [stage / f"{STEM}.{ext}" for ext in ("html", "docx", "pdf", "md")]
        html.write_text(render_html(meta, items), encoding="utf-8")
        md.write_text(render_markdown(meta, items), encoding="utf-8")
        render_docx(meta, items, docx)
        try:
            _chrome_pdf(html, pdf)
            print("Chrome HTML -> PDF (exit 0)")
        except PermissionError as exc:
            if not self_test:
                raise
            # Restricted workers may deny browser IPC. Never substitute a Word PDF in production.
            engine = office_export(docx, pdf)
            print(
                f"SELF-TEST ONLY: {exc}. PDF from {engine} (DOCX), Chrome layout unverified.",
                file=sys.stderr,
            )
        verify(stage, md, counts)
        if self_test:
            _test_fixture(html, md)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".se113-md-", dir=md_path.parent) as md_tmp:
            staged_md = Path(md_tmp) / md_path.name
            staged_md.write_bytes(md.read_bytes())
            for path in (html, docx, pdf):
                path.replace(output_dir / path.name)
            staged_md.replace(md_path)
    print(f"Written: {output_dir / STEM}.{{html,docx,pdf}}, {md_path}")


def _test_fixture(html, md):
    source = html.read_text(encoding="utf-8")
    markdown = md.read_text(encoding="utf-8")
    if (
        source.count('class="group"') != 2
        or source.count("<svg ") != 4
        or markdown.count("```mermaid") != 4
        or "Đối chiếu" not in source
        or "print(&quot;A &amp; B&quot;)" not in source
        or '    print("A & B")' not in markdown
    ):
        raise ValueError("Fixture: missing group, diagram, NFC text or verbatim code")
    if parse_inline_runs("a **b** `c`") != [
        ("text", "a "),
        ("bold", "b"),
        ("text", " "),
        ("code", "c"),
    ]:
        raise ValueError("Fixture: inline formatting failed")
    for malformed in ("stray `", "**open", "a `b` and **"):
        text = "".join(value for _, value in parse_inline_runs(malformed))
        if BAD_MARKUP not in text or "`" in text or "**" in text:
            raise ValueError("Fixture: orphaned delimiter was not flagged and sanitized")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("outputs"))
    parser.add_argument("--md-path", type=Path, default=Path(DEFAULT_MD))
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="use a synthetic bank and write only under /tmp/se113_selftest",
    )
    args = parser.parse_args()
    try:
        build(args.output_dir, args.md_path, self_test=args.self_test)
    except (
        ImportError,
        ValueError,
        KeyError,
        OSError,
        RuntimeError,
        subprocess.TimeoutExpired,
    ) as exc:
        parser.exit(1, f"Build failed: {exc}\n")


if __name__ == "__main__":
    main()
