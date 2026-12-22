"""Shared content conventions for the SE113 oral exam guide."""

import re
import unicodedata
from collections.abc import Iterator

STEM = "SE113_Oral_Exam_Guide"
DEFAULT_MD = "docs/testing/se113-oral-exam-guide.md"
PROJECT = "Áp dụng thực tế tại dự án LLM Test Quality Lab"
INTRO = "Bảng số liệu nhanh & Kịch bản mở đầu vấn đáp 60 giây"
FRONT_BLOCKS = (
    ("Số liệu nhanh", "quick_stats_table"),
    ("Kịch bản mở đầu · 60 giây", "opening_pitch_steps"),
    ("Phạm vi SRS", "srs_domain_table"),
)
PARTS = (
    ("part1", "P1", "Phần 1 · 15 Câu hỏi chính môn Kiểm thử phần mềm"),
    ("part2", "D", "Phần 2 · 21 Question from Discussion"),
    ("part3", "S", "Phần 3 · 40 Câu hỏi ôn tập vấn đáp bổ sung"),
)
BAD_MARKUP = "⟦Lỗi định dạng⟧"


def nfc(text: object) -> str:
    return unicodedata.normalize("NFC", str(text))


def parse_inline_runs(text: str) -> list[tuple[str, str]]:
    """Keep code atomic, including inside bold. Flag orphan delimiters for the audit."""
    runs = []
    chunks = re.split(r"(`[^`\n]+`|\*\*|`)", nfc(text))
    bold = False
    opening = 0
    for chunk in chunks:
        if not chunk:
            continue
        if chunk == "**":
            if not bold:
                opening = len(runs)
            elif len(runs) == opening:
                runs.append(("text", BAD_MARKUP))
            bold = not bold
        elif chunk == "`":
            runs.append(("text", BAD_MARKUP))
        elif chunk.startswith("`"):
            runs.append(("code", chunk[1:-1].replace("**", BAD_MARKUP)))
        else:
            runs.append(("bold" if bold else "text", chunk))
    if bold:
        runs.insert(opening, ("text", BAD_MARKUP))
    return runs


def parts(questions: list[dict]) -> Iterator[tuple[str, str, list[dict]]]:
    for part, _, title in PARTS:
        items = [item for item in questions if item["part"] == part]
        if items:
            yield part, title, items


def grouped(part: str, items: list[dict]) -> Iterator[tuple[str, dict]]:
    """Only part 3 has group banners, including at the first question."""
    previous = ""
    for item in items:
        group = item.get("group") or ""
        yield (group if part == "part3" and group != previous else ""), item
        previous = group
