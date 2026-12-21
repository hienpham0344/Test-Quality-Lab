"""Write a native WordprocessingML package using only the standard library."""

import re
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from . import FRONT_BLOCKS, INTRO, PROJECT, grouped, nfc, parse_inline_runs, parts
from .diagrams import ASCII_DIAGRAMS

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
ET.register_namespace("w", W)
ET.register_namespace("r", R)
FONT = "DejaVu Sans"
MONO = "DejaVu Sans Mono"
NAVY, BLUE, TEAL, AMBER = "0F2942", "1E4E79", "0D6E6E", "B45309"
HEADER = "SE113 · Cẩm nang Ôn tập Vấn đáp Cuối kỳ — LLM Test Quality Lab"
# Each entry links one document relationship to its package part.
RELATED = {
    "styles": "styles.xml",
    "settings": "settings.xml",
    "fontTable": "fontTable.xml",
    "header": "header1.xml",
    "footer": "footer1.xml",
}


def _w(name):
    return f"{{{W}}}{name}"


def _el(parent, tag, **attrs):
    return ET.SubElement(parent, _w(tag), {_w(k): str(v) for k, v in attrs.items()})


def _fonts(props, font):
    _el(props, "rFonts", ascii=font, hAnsi=font, eastAsia=font, cs=font)


def _styles():
    root = ET.Element(_w("styles"))
    # Sizes in half-points. Keep structural headings with the next paragraph.
    definitions = {
        "Normal": (20, "20354A", False),
        "Title": (36, NAVY, True),
        "Heading": (25, NAVY, True),
        "Part": (28, "FFFFFF", True),
        "Group": (23, BLUE, True),
        "Question": (22, NAVY, True),
        "ProjectTitle": (19, TEAL, True),
        "ProjectBody": (19, "20354A", False),
        "Code": (17, NAVY, False),
        "Diagram": (16, NAVY, False),
        "Formula": (18, AMBER, True),
        "Tip": (19, AMBER, False),
        "Caption": (17, "475569", False),
        "Cell": (18, NAVY, False),
        "Running": (16, BLUE, False),
    }
    for name, (size, color, bold) in definitions.items():
        style = _el(root, "style", type="paragraph", styleId=name)
        _el(style, "name", val=name)
        if name == "Normal":
            style.set(_w("default"), "1")
        else:
            _el(style, "basedOn", val="Normal")
        props = _el(style, "pPr")
        if name in ("Title", "Heading", "Part", "Group", "Question", "ProjectTitle"):
            _el(props, "keepNext")
        if name in ("Question", "Diagram", "Code", "Formula", "Tip", "ProjectBody"):
            _el(props, "keepLines")
        if name == "Part":
            _el(props, "pageBreakBefore")
        if name == "Normal":
            _el(props, "widowControl")
            _el(props, "spacing", after=100, line=288, lineRule="auto")
        elif name in ("Part", "Heading", "Group", "Question"):
            _el(props, "spacing", before=200, after=130)
        elif name in ("Cell", "ProjectTitle", "ProjectBody", "Running"):
            _el(props, "spacing", before=40, after=40)
        if name in ("Part", "Group", "Question"):
            _el(props, "outlineLvl", val={"Part": 0, "Group": 1, "Question": 2}[name])
        rpr = _el(style, "rPr")
        _fonts(rpr, MONO if name in ("Code", "Diagram") else FONT)
        if bold:
            _el(rpr, "b")
        _el(rpr, "color", val=color)
        _el(rpr, "sz", val=size)
        _el(rpr, "lang", val="vi-VN")
    return root


def _run(p, text, kind="text", *, header=False):
    run = _el(p, "r")
    code = kind == "code"
    if kind != "text" or header:
        props = _el(run, "rPr")
        if code:
            _fonts(props, MONO)
        if header or kind in ("bold", "badge"):
            _el(props, "b")
        if header or kind == "badge":
            _el(props, "color", val="FFFFFF")
        if code or kind == "badge":
            _el(props, "sz", val=17)
            _el(props, "shd", val="clear", fill=BLUE if header or kind == "badge" else "F1F5F9")
    for chunk in re.split(r"(\r\n?|\n|\t)", nfc(text)):
        if chunk == "\t":
            _el(run, "tab")
        elif chunk in ("\n", "\r", "\r\n"):
            _el(run, "br")
        elif chunk:
            t = _el(run, "t")
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            t.text = chunk


def _inline(p, text, *, header=False):
    for kind, value in parse_inline_runs(text):
        _run(p, value, kind, header=header)


def _paragraph(parent, style="Normal", text="", *, keep=False, indent=False, align=None):
    p = _el(parent, "p")
    props = _el(p, "pPr")
    _el(props, "pStyle", val=style)
    if keep:
        _el(props, "keepNext")
    if style == "Question":
        _el(_el(props, "pBdr"), "bottom", val="single", color=BLUE, sz=8, space=4)
    if style in ("ProjectTitle", "ProjectBody", "Formula", "Tip"):
        project = style.startswith("Project")
        _el(
            _el(props, "pBdr"),
            "left",
            val="single",
            color=TEAL if project else AMBER,
            sz=24,
            space=6,
        )
        _el(props, "shd", val="clear", fill="F0FAF9" if project else "FFFBEB")
        _el(props, "ind", left=180, right=80)
    elif style in ("Part", "Code", "Diagram"):
        _el(props, "shd", val="clear", fill=NAVY if style == "Part" else "F1F5F9")
    if indent:
        _el(props, "ind", left=360, hanging=280)
    if align:
        _el(props, "jc", val=align)
    if text:
        _inline(p, text)
    return p


def _table(parent, block):
    headers = block["headers"]
    if not headers:
        raise ValueError("A table requires column headers")
    table = _el(parent, "tbl")
    props = _el(table, "tblPr")
    _el(props, "tblW", type="pct", w=5000)
    edges = _el(props, "tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        _el(edges, edge, val="single", sz=5, color="CBD5E1")
    margins = _el(props, "tblCellMar")
    for side in ("top", "left", "bottom", "right"):
        _el(margins, side, w=75, type="dxa")
    grid = _el(table, "tblGrid")
    for _ in headers:
        _el(grid, "gridCol", w=10106 // len(headers))
    for i, values in enumerate([headers, *block.get("rows", [])]):
        if len(values) != len(headers):
            raise ValueError(f"Row {i} has {len(values)} cells for {len(headers)} columns")
        tr = _el(table, "tr")
        trpr = _el(tr, "trPr")
        _el(trpr, "cantSplit")
        if i == 0:
            _el(trpr, "tblHeader")
        for value in values:
            cell = _el(tr, "tc")
            tcpr = _el(cell, "tcPr")
            _el(tcpr, "tcW", w=5000 // len(headers), type="pct")
            _el(
                tcpr,
                "shd",
                val="clear",
                fill=NAVY if not i else ("F8FAFC" if i % 2 == 0 else "FFFFFF"),
            )
            _inline(_paragraph(cell, "Cell"), value, header=i == 0)


def _block(parent, block):
    kind = block["type"]
    caption = block.get("caption")
    if kind == "p":
        _paragraph(parent, text=block["text"])
    elif kind in ("bullets", "steps"):
        for i, item in enumerate(block.get("items", []), 1):
            p = _paragraph(parent, indent=True)
            _run(p, f"{i}.  " if kind == "steps" else "•  ")
            _inline(p, item)
    elif kind == "table":
        if caption:
            _paragraph(parent, "Caption", caption, keep=True)
        _table(parent, block)
    elif kind in ("code", "diagram", "formula"):
        if kind == "diagram":
            raw = ASCII_DIAGRAMS[block["name"]]
        else:
            raw = block["code" if kind == "code" else "text"]
        _run(_paragraph(parent, kind.title(), keep=bool(caption or block.get("note"))), raw)
        if caption:
            _paragraph(parent, "Caption", caption)
        if block.get("note"):
            _paragraph(parent, "Caption", block["note"])
    elif kind == "callout":
        p = _paragraph(parent, "Tip")
        _inline(p, block["title"])
        _run(p, "\n")
        _inline(p, block["text"])
    else:
        raise ValueError(f"Unknown block type: {kind}")


def _question(body, item):
    p = _paragraph(body, "Question")
    _run(p, f" [{item['id']}] ", "badge")
    _run(p, "  ")
    _inline(p, item["topic"])
    _run(p, "\n")
    _inline(p, item["question"])
    for block in item["theory_blocks"]:
        _block(body, block)
    _paragraph(body, "ProjectTitle", PROJECT)
    project = item["project_application"]
    lines = [project["summary"]] if project.get("summary") else []
    lines.extend(f"•  {s}" for s in project.get("bullets") or [])
    for i, line in enumerate(lines):
        _paragraph(body, "ProjectBody", line, keep=i < len(lines) - 1)


def _document(meta, questions):
    root = ET.Element(_w("document"))
    body = _el(root, "body")
    _paragraph(body, "Group", meta["course"])
    _paragraph(body, "Title", meta["title"])
    _paragraph(body, text=meta["subtitle"])
    _paragraph(body, "Caption", f"{meta['branch']} · {meta['baseline_date']}")
    _paragraph(body, "Heading", f"0 · {INTRO}")
    for title, key in FRONT_BLOCKS:
        _paragraph(body, "Group", title)
        _block(body, meta[key])
    _paragraph(body, "Heading", "Mục lục · Tra cứu nhanh")
    for _, title, items in parts(questions):
        _paragraph(body, text=f"{title}    ·    {items[0]['id']} – {items[-1]['id']}")
    for part, title, items in parts(questions):
        _paragraph(body, "Part", f"  {title}")
        for group, item in grouped(part, items):
            if group:
                _paragraph(body, "Group", group)
            _question(body, item)
    sect = _el(body, "sectPr")
    for name in ("header", "footer"):
        _el(sect, name + "Reference", type="default").set(f"{{{R}}}id", name)
    _el(sect, "pgSz", w=11906, h=16838)
    _el(sect, "pgMar", top=900, right=900, bottom=900, left=900, header=410, footer=410, gutter=0)
    return root


def _ancillary():
    header = ET.Element(_w("hdr"))
    _paragraph(header, "Running", HEADER)
    footer = ET.Element(_w("ftr"))
    p = _paragraph(footer, "Running", "Trang ", align="right")
    _run(_el(p, "fldSimple", instr="PAGE"), "1")
    _run(p, " / ")
    _run(_el(p, "fldSimple", instr="NUMPAGES"), "1")
    fonts = ET.Element(_w("fonts"))
    for font in (FONT, MONO):
        _el(fonts, "font", name=font)
    settings = ET.Element(_w("settings"))
    _el(settings, "updateFields", val="true")
    return {
        "styles": _styles(),
        "settings": settings,
        "fontTable": fonts,
        "header": header,
        "footer": footer,
    }


def _relationships(targets):
    root = ET.Element("Relationships", xmlns=RELS)
    for name, target in targets.items():
        ET.SubElement(root, "Relationship", Id=name, Type=f"{R}/{name}", Target=target)
    return root


def _content_types():
    root = ET.Element("Types", xmlns=TYPES)
    ET.SubElement(
        root,
        "Default",
        Extension="rels",
        ContentType="application/vnd.openxmlformats-package.relationships+xml",
    )
    ET.SubElement(root, "Default", Extension="xml", ContentType="application/xml")
    for kind, file in {"document.main": "document.xml", **RELATED}.items():
        ET.SubElement(
            root,
            "Override",
            PartName=f"/word/{file}",
            ContentType=f"application/vnd.openxmlformats-officedocument.wordprocessingml.{kind}+xml",
        )
    return root


def render_docx(meta: dict, questions: list[dict], path: Path) -> None:
    files = {
        "[Content_Types].xml": _content_types(),
        "_rels/.rels": _relationships({"officeDocument": "word/document.xml"}),
        "word/_rels/document.xml.rels": _relationships(RELATED),
        "word/document.xml": _document(meta, questions),
    }
    for name, root in _ancillary().items():
        files["word/" + RELATED[name]] = root
    with ZipFile(path, "w", ZIP_DEFLATED) as package:
        for name, root in files.items():
            package.writestr(name, ET.tostring(root, encoding="utf-8", xml_declaration=True))
