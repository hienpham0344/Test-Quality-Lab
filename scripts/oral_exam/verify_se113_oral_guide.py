"""Audit the actual published guide files, independently of the source question bank."""

import argparse
import os
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.oral_exam import BAD_MARKUP, DEFAULT_MD, PARTS, PROJECT, STEM, nfc
from scripts.oral_exam.render_docx import RELATED, W


def expected_ids(counts):
    return [
        f"{prefix}-{number:02d}"
        for (_, prefix, _), count in zip(PARTS, counts, strict=True)
        for number in range(1, count + 1)
    ]


def _check_ids(where, actual, expected):
    if actual != expected:
        for i in range(max(len(actual), len(expected))):
            found = actual[i] if i < len(actual) else "(missing)"
            wanted = expected[i] if i < len(expected) else "(end)"
            if found != wanted:
                raise ValueError(f"{where}: ID #{i + 1}: expected {wanted}, got {found!r}")


def _check_text(where, text, *, markdown=False):
    if text != nfc(text):
        raise ValueError(f"{where}: text is not NFC")
    if BAD_MARKUP in text or (not markdown and ("`" in text or "**" in text)):
        raise ValueError(f"{where}: unresolved inline markup")


def _check_content(where, text):
    if not text.strip(" \t\n\r•-*#|>"):
        raise ValueError(f"{where}: empty content")


class _GuideHTML(HTMLParser):
    """Collect visible text and the actual question bodies, ignoring navigation IDs."""

    def __init__(self):
        super().__init__()
        self.stack = []
        self.cards = []
        self.visible = []

    def handle_starttag(self, tag, attrs):
        if tag in (
            "area",
            "base",
            "br",
            "col",
            "embed",
            "hr",
            "img",
            "input",
            "link",
            "meta",
            "param",
            "source",
            "track",
            "wbr",
        ):
            return
        attrs = dict(attrs)
        section = self.stack[-1][1] if self.stack else ""
        classes = (attrs.get("class") or "").split()
        if section == "skip" or tag in ("head", "script", "style", "template") or "hidden" in attrs:
            section = "skip"
        elif "q-card" in classes:
            self.cards.append(
                {
                    "id": attrs.get("id"),
                    "qid": [],
                    "theory": [],
                    "project-body": [],
                    "project-box": [],
                }
            )
            section = "card"
        elif section and section != "skip":
            for key in ("qid", "theory", "project-body", "project-box"):
                if key in classes:
                    section = key
                    break
        self.stack.append((tag, section))

    def handle_endtag(self, tag):
        if not self.stack or self.stack.pop()[0] != tag:
            raise ValueError(f"HTML: unexpected closing tag </{tag}>")

    def handle_data(self, data):
        section = self.stack[-1][1] if self.stack else ""
        if section != "skip":
            self.visible.append(data)
            if section in ("qid", "theory", "project-body", "project-box"):
                self.cards[-1][section].append(data)


def _check_html(html, expected):
    parser = _GuideHTML()
    parser.feed(html)
    parser.close()
    if parser.stack:
        raise ValueError(f"HTML: unclosed tag {parser.stack[-1][0]}")
    _check_text("HTML", "".join(parser.visible))
    _check_ids("HTML", [c["id"] for c in parser.cards], expected)
    for card in parser.cards:
        qid = card["id"]
        if "".join(card["qid"]).strip() != qid or "".join(card["project-box"]).strip() != PROJECT:
            raise ValueError(f"HTML {qid}: missing question badge or project heading")
        for key in ("theory", "project-body"):
            _check_content(f"HTML {qid} {key}", "".join(card[key]))


def _check_markdown(markdown, expected):
    _check_text("Markdown", markdown, markdown=True)
    # A heading, table or literal project label inside a fenced sample is just code.
    text = re.sub(
        r"^(`{3,})[^\n]*\n(.*?)^\1$",
        lambda m: "code" if m[2].strip() else "",
        markdown,
        flags=re.M | re.S,
    )
    headings = list(re.finditer(r"^#{3,4} \[([^\]]+)\] ", text, re.M))
    _check_ids("Markdown", [m[1] for m in headings], expected)
    for i, heading in enumerate(headings):
        qid = heading[1]
        end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
        card = re.split(r'^<a id="|^#{2,3} ', text[heading.end() : end], maxsplit=1, flags=re.M)[0]
        _, _, content = card.partition("\n**Lý thuyết**\n")
        theory, _, project = content.partition(f"\n**{PROJECT}**\n")
        _check_content(f"Markdown {qid} theory", theory)
        _check_content(f"Markdown {qid} project", project)


def _check_docx(path, expected):
    names = [
        "[Content_Types].xml",
        "_rels/.rels",
        "word/_rels/document.xml.rels",
        "word/document.xml",
        *("word/" + f for f in RELATED.values()),
    ]
    ns = {"w": W}
    with ZipFile(path) as package:
        missing = set(names) - set(package.namelist())
        if missing:
            raise ValueError(f"DOCX: missing {sorted(missing)}")
        roots = {name: ET.fromstring(package.read(name)) for name in names}
    for name, root in roots.items():
        for t in root.iter(f"{{{W}}}t"):
            _check_text(name, t.text or "")
    cards = []
    current = None
    for p in roots["word/document.xml"].iter(f"{{{W}}}p"):
        text = "".join(t.text or "" for t in p.findall(".//w:t", ns))
        _check_text("DOCX paragraph", text)
        style = p.find("w:pPr/w:pStyle", ns)
        kind = style.get(f"{{{W}}}val") if style is not None else None
        if kind == "Question":
            badge = re.match(r"\s*\[([^\]]+)\]", text)
            if not badge:
                raise ValueError("DOCX: missing question badge")
            current = {"id": badge[1], "theory": [], "heading": [], "project": []}
            cards.append(current)
        elif kind in ("Part", "Group"):
            current = None
        elif current is not None:
            if kind == "ProjectTitle":
                current["heading"].append(text)
            elif kind == "ProjectBody":
                current["project"].append(text)
            elif not current["heading"]:
                current["theory"].append(text)
    _check_ids("DOCX", [c["id"] for c in cards], expected)
    for card in cards:
        if card["heading"] != [PROJECT]:
            raise ValueError(f"DOCX {card['id']}: missing or duplicate project heading")
        for key in ("theory", "project"):
            _check_content(f"DOCX {card['id']} {key}", " ".join(card[key]))


# As in scripts/lab4, use an isolated system Python for LibreOfficeKit on hosts
# where the CLI cannot create its IPC socket. UNO is never needed to write DOCX.
_EMBEDDED_EXPORT = """
import ctypes, os, sys
base = b"/usr/lib/libreoffice/program"
lib = ctypes.CDLL(base + b"/libmergedlo.so")
init = lib.libreofficekit_hook_2
init.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
init.restype = ctypes.c_void_p
if not init(base, os.fsencode(os.environ["UserInstallation"])):
    raise RuntimeError("Could not initialize LibreOfficeKit")
import uno
from com.sun.star.beans import PropertyValue

def prop(name, value):
    p = PropertyValue()
    p.Name, p.Value = name, value
    return p

ctx = uno.getComponentContext()
desktop = ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)
options = (prop("Hidden", True), prop("ReadOnly", True),
           prop("MacroExecutionMode", 0), prop("UpdateDocMode", 0))
doc = desktop.loadComponentFromURL(sys.argv[1], "_blank", 0, options)
if doc is None:
    raise RuntimeError("Could not load DOCX")
try:
    doc.storeToURL(sys.argv[2], (prop("FilterName", sys.argv[3]), prop("FilterOptions", "UTF8")))
finally:
    doc.close(True)
os._exit(0)
"""


def office_export(source: Path, target: Path) -> str:
    """Require a fresh, nonempty export and a successful headless Writer process."""
    source = source.resolve()
    pdf = target.suffix == ".pdf"
    with TemporaryDirectory(prefix="se113-office-", dir=target.parent) as tmp:
        folder = Path(tmp).resolve()
        env = dict(os.environ, SAL_USE_VCLPLUGIN="svp", GSETTINGS_BACKEND="memory")
        for key in ("HOME", "TMPDIR", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR"):
            env[key] = str(folder)
        export = folder / (source.stem + target.suffix)
        env["UserInstallation"] = (folder / "embedded-profile").as_uri()
        cli = [
            "libreoffice",
            f"-env:UserInstallation={(folder / 'profile').as_uri()}",
            "--headless",
            "--norestore",
            "--convert-to",
            "pdf:writer_pdf_Export" if pdf else "txt:Text (encoded):UTF8",
            "--outdir",
            tmp,
            str(source),
        ]
        embedded = [
            "/usr/bin/python3",
            "-I",
            "-B",
            "-c",
            _EMBEDDED_EXPORT,
            source.as_uri(),
            export.as_uri(),
            "writer_pdf_Export" if pdf else "Text (encoded)",
        ]
        errors = []
        for engine, cmd in (("LibreOffice CLI", cli), ("LibreOfficeKit", embedded)):
            export.unlink(missing_ok=True)
            try:
                proc = subprocess.run(cmd, cwd=folder, env=env, capture_output=True, timeout=120)
            except (OSError, subprocess.TimeoutExpired) as exc:
                errors.append(f"{engine}: {type(exc).__name__}")
                continue
            if proc.returncode == 0 and export.is_file() and export.stat().st_size:
                export.replace(target)
                return engine
            errors.append(f"{engine}: exit {proc.returncode}, no usable export")
        raise ValueError(", ".join(errors))


def check_pdf(path: Path):
    with path.open("rb") as pdf:
        if pdf.read(5) != b"%PDF-" or path.stat().st_size <= 50 * 1024:
            raise ValueError("PDF: expected %PDF- and more than 50 KiB")
        pdf.seek(-1024, os.SEEK_END)
        if not re.search(rb"startxref\s+\d+\s+%%EOF\s*$", pdf.read()):
            raise ValueError("PDF: missing cross-reference offset or end marker")


def verify(output_dir: Path, md_path: Path, counts: tuple[int, int, int]) -> None:
    expected = expected_ids(counts)
    _check_html((output_dir / f"{STEM}.html").read_text(encoding="utf-8"), expected)
    _check_markdown(md_path.read_text(encoding="utf-8"), expected)
    docx = output_dir / f"{STEM}.docx"
    _check_docx(docx, expected)
    check_pdf(output_dir / f"{STEM}.pdf")
    with TemporaryDirectory(prefix="se113-verify-") as tmp:
        target = Path(tmp) / f"{STEM}.txt"
        engine = office_export(docx, target)
        text = target.read_text(encoding="utf-8-sig")
        _check_text("LibreOffice TXT", text)
        if text.count(PROJECT) != len(expected) or any(f"[{qid}]" not in text for qid in expected):
            raise ValueError("LibreOffice TXT: missing questions or project boxes")
    print(
        f"OK: {len(expected)} questions {counts}, HTML, Markdown, DOCX, PDF, {engine} -> TXT (exit 0)"
    )


def _counts(value):
    try:
        counts = tuple(int(s) for s in value.split(","))
    except ValueError:
        counts = ()
    if len(counts) != 3 or min(counts) < 0 or not any(counts):
        raise argparse.ArgumentTypeError("expected three counts, e.g. 15,21,40")
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("outputs"))
    parser.add_argument("--md-path", type=Path, default=Path(DEFAULT_MD))
    parser.add_argument("--expected-counts", type=_counts, default="15,21,40")
    args = parser.parse_args()
    try:
        verify(args.output_dir, args.md_path, args.expected_counts)
    except (OSError, ValueError, ET.ParseError, BadZipFile) as exc:
        parser.exit(1, f"Verification failed: {exc}\n")


if __name__ == "__main__":
    main()
