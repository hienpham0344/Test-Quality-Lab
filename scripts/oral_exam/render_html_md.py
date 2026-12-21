"""Render the guide as standalone print HTML and portable Markdown."""

import re
from html import escape

from . import FRONT_BLOCKS, INTRO, PROJECT, grouped, nfc, parse_inline_runs, parts
from .diagrams import MERMAID_DIAGRAMS, SVG_DIAGRAMS

CSS = """
@page { size: A4; margin: 13mm 13mm 15mm 13mm; }
* { box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { margin: 0; color: #20354A; font: 10pt/1.45 "Noto Sans", "Liberation Sans", "DejaVu Sans", sans-serif;
       overflow-wrap: break-word; }
h1, h2, h3, h4, p, ul, ol, figure, pre { margin: 0 0 .55em; }
ul, ol { padding-left: 1.6em; }
li + li { margin-top: .24em; }
li::marker, a, h3 { color: #1E4E79; }
h1 { font-size: 21pt; line-height: 1.22; margin: .28em 0; }
h2 { font-size: 14pt; color: #0F2942; margin-top: 1em; }
h3 { font-size: 11pt; margin-top: .9em; }
h4 { font-size: 10.8pt; color: #0F2942; }
h1, h2, h3, h4, .q-header, caption { break-after: avoid; }
.cover, .part-banner { background: #0F2942; color: white; border-radius: 6px; padding: 12px 16px; }
.cover small { letter-spacing: .05em; }
.cover code, .part-banner code { color: #0F2942; }
.toc { margin: 1em 0; }
.toc section { display: flex; flex-wrap: wrap; gap: 3px 6px; break-inside: avoid; }
.toc a { font-size: 9pt; text-decoration: none; padding: 1px 4px; background: #F1F5F9; border-radius: 3px; }
.toc h3 a { font-size: 10pt; background: none; padding: 0; }
.toc a:hover, .toc a:focus { text-decoration: underline; }
.part-banner { break-before: page; margin: 0 0 10px; }
.group { break-inside: avoid; break-after: avoid; color: white; background: #1E4E79; border-radius: 4px; padding: 6px 12px; }
.q-card { border: 1px solid #CBD5E1; border-radius: 6px; margin-bottom: 14px; }
.q-header { break-inside: avoid; break-after: avoid; background: #F8FAFC; border-bottom: 1px solid #CBD5E1;
            padding: 9px 12px; border-radius: 6px 6px 0 0; }
.q-header h4 { margin: .35em 0 0; }
.q-header strong { color: #1E4E79; }
.qid { display: inline-block; font-weight: 700; font-size: 9pt; color: white;
       background: #1E4E79; padding: 2px 9px; border-radius: 14px; margin-right: 8px; }
.theory { padding: 10px 12px 0; }
.theory > :first-child { break-before: avoid; }
table, figure, pre, .formula-box, .callout-box, .project-box { break-inside: avoid; }
tr { break-inside: avoid; }
thead { display: table-header-group; }
table { border-collapse: collapse; width: 100%; margin: .45em 0 .8em; font-size: 9.3pt; }
td, th { border: 1px solid #CBD5E1; text-align: left; padding: 5px 7px; vertical-align: top;
         overflow-wrap: normal; word-break: normal; }
th { background: #0F2942; color: white; }
tbody tr:nth-child(even) { background: #F8FAFC; }
code, pre { font: 8.6pt/1.45 "DejaVu Sans Mono", monospace; }
code { color: #0F2942; background: #F1F5F9; border-radius: 3px; padding: 1px 3px; overflow-wrap: anywhere; }
pre { background: #F1F5F9; border-radius: 4px; white-space: pre-wrap; padding: 9px 11px; tab-size: 4; }
pre code { padding: 0; background: none; }
figure svg { display: block; width: 100%; height: auto; }
caption, figcaption { color: #475569; text-align: left; font-size: 9pt; padding: .2em 0 .4em; }
.formula-box, .callout-box, .project-box { border-left: 4px solid #B45309; border-radius: 4px;
                    padding: 8px 11px; margin: .6em 0; background: #FFFBEB; }
.formula-box pre { padding: 0; background: none; font: 700 9.8pt/1.45 "Noto Sans", "Liberation Sans", "DejaVu Sans", sans-serif; color: #92400E; }
.callout-box h4 { color: #B45309; }
.project-box { border-color: #0D6E6E; background: #F0FAF9; margin: 10px 12px 12px; }
.project-box h4 { color: #0D6E6E; font-size: 10pt; }
.formula-box > :last-child, .callout-box > :last-child, .project-body > :last-child { margin-bottom: 0; }
@media screen {
    body { max-width: 210mm; padding: clamp(12px, 4vw, 13mm); margin: auto; }
    .part-banner { margin-top: 2em; }
}
"""


def _inline(text, *, md=False):
    out = []
    for kind, value in parse_inline_runs(text):
        safe = escape(value, quote=False)
        if kind == "code":
            out.append(f"`{value}`" if md else f"<code>{safe}</code>")
        elif kind == "bold":
            out.append(f"**{safe}**" if md else f"<strong>{safe}</strong>")
        else:
            out.append(safe)
    return "".join(out)


def _html_list(items, ordered=False):
    tag = "ol" if ordered else "ul"
    entries = "".join(f"<li>{_inline(item)}</li>" for item in items)
    return f"<{tag}>{entries}</{tag}>" if entries else ""


def _html_block(block, uid):
    kind = block["type"]
    caption = _inline(block.get("caption") or "")
    if kind == "p":
        return f"<p>{_inline(block['text'])}</p>"
    if kind in ("bullets", "steps"):
        return _html_list(block.get("items", []), kind == "steps")
    if kind == "table":
        cap = f"<caption>{caption}</caption>" if caption else ""
        headers = "".join(f'<th scope="col">{_inline(h)}</th>' for h in block["headers"])
        rows = "".join(
            "<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in row) + "</tr>"
            for row in block.get("rows", [])
        )
        return f"<table>{cap}<thead><tr>{headers}</tr></thead><tbody>{rows}</tbody></table>"
    if kind in ("diagram", "code"):
        if kind == "diagram":
            name = block["name"]
            body = SVG_DIAGRAMS[name].replace(f"{name}-tip", f"{uid}-tip")
        else:
            lang = escape(block.get("lang") or "")
            body = f'<pre><code class="language-{lang}">{escape(block["code"])}</code></pre>'
        cap = f"<figcaption>{caption}</figcaption>" if caption else ""
        return f"<figure>{body}{cap}</figure>"
    if kind == "formula":
        note = f"<p>{_inline(block['note'])}</p>" if block.get("note") else ""
        return f'<div class="formula-box"><pre>{escape(block["text"])}</pre>{note}</div>'
    if kind == "callout":
        return (
            f'<aside class="callout-box"><h4>{_inline(block["title"])}</h4>'
            f"<p>{_inline(block['text'])}</p></aside>"
        )
    raise ValueError(f"Unknown block type: {kind}")


def _html_card(item):
    qid = escape(item["id"])
    theory = "".join(
        _html_block(block, f"{qid}-{i}") for i, block in enumerate(item["theory_blocks"])
    )
    project = item["project_application"]
    summary = _inline(project.get("summary") or "")
    bullets = _html_list(project.get("bullets") or [])
    return f"""<article class="q-card" id="{qid}">
<header class="q-header"><span class="qid">{qid}</span><strong>{_inline(item["topic"])}</strong>
<h4>{_inline(item["question"])}</h4></header>
<div class="theory">{theory}</div>
<aside class="project-box"><h4>{PROJECT}</h4>
<div class="project-body"><p>{summary}</p>{bullets}</div></aside></article>"""


def render_html(meta: dict, questions: list[dict]) -> str:
    page_title = "".join(value for _, value in parse_inline_runs(meta["title"]))
    sections = [
        '<!doctype html><html lang="vi"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{escape(page_title)}</title><style>{CSS}</style></head><body>",
        f'<header class="cover"><small>{_inline(meta["course"])}</small>',
        f"<h1>{_inline(meta['title'])}</h1><p>{_inline(meta['subtitle'])}</p>",
        f"<small>{_inline(meta['branch'])} · {_inline(meta['baseline_date'])}</small></header>",
        f"<h2>0 · {INTRO.replace('&', '&amp;')}</h2>",
    ]
    for title, key in FRONT_BLOCKS:
        sections.extend([f"<h3>{title}</h3>", _html_block(meta[key], key)])
    sections.append('<nav class="toc"><h2>Mục lục · Tra cứu nhanh</h2>')
    for part, title, items in parts(questions):
        sections.append(f'<h3><a href="#{part}">{title}</a></h3><section>')
        for item in items:
            qid = escape(item["id"])
            sections.append(f'<a href="#{qid}">{qid}</a>')
        sections.append("</section>")
    sections.append("</nav>")
    for part, title, items in parts(questions):
        sections.append(f'<h2 class="part-banner" id="{part}">{title}</h2>')
        for group, item in grouped(part, items):
            if group:
                sections.append(f'<h3 class="group">{_inline(group)}</h3>')
            sections.append(_html_card(item))
    return nfc("\n".join(sections) + "\n</body></html>\n")


def _md(text):
    return _inline(text, md=True)


def _md_list(items, ordered=False):
    return "\n".join((f"{i}. " if ordered else "- ") + _md(item) for i, item in enumerate(items, 1))


def _fenced(text, lang):
    # Longer delimiters keep embedded fences inside a verbatim block.
    width = max([2] + [len(s) for s in re.findall(r"`+", text)]) + 1
    fence = "`" * width
    newline = "" if text.endswith("\n") else "\n"
    return f"{fence}{lang}\n{text}{newline}{fence}"


def _md_block(block):
    kind = block["type"]
    if kind == "p":
        return _md(block["text"])
    if kind in ("bullets", "steps"):
        return _md_list(block.get("items", []), kind == "steps")
    if kind == "formula":
        body = _fenced(block["text"], "text")
        return body + ("\n\n" + _md(block["note"]) if block.get("note") else "")
    if kind == "callout":
        return f"> **{_md(block['title'])}**\n>\n> " + _md(block["text"]).replace("\n", "\n> ")
    if kind == "table":

        def row(cells):
            values = [_md(c).replace("|", r"\|").replace("\n", "<br>") for c in cells]
            return "| " + " | ".join(values) + " |"

        headers = block["headers"]
        body = "\n".join(
            [row(headers), row(["---"] * len(headers))]
            + [row(cells) for cells in block.get("rows", [])]
        )
    elif kind == "code":
        body = _fenced(block["code"], block.get("lang") or "")
    elif kind == "diagram":
        body = _fenced(MERMAID_DIAGRAMS[block["name"]], "mermaid")
    else:
        raise ValueError(f"Unknown block type: {kind}")
    return body + (f"\n\n*{_md(block['caption'])}*" if block.get("caption") else "")


def render_markdown(meta: dict, questions: list[dict]) -> str:
    sections = [
        f"# {_md(meta['title'])}",
        _md(meta["subtitle"]),
        " · ".join(_md(meta[k]) for k in ("course", "branch", "baseline_date")),
        f"## 0 · {INTRO}",
    ]
    for title, key in FRONT_BLOCKS:
        sections.extend([f"### {title}", _md_block(meta[key])])
    sections.append("## Mục lục · Tra cứu nhanh")
    for part, title, items in parts(questions):
        links = " · ".join(f"[{q['id']}](#{q['id']})" for q in items)
        sections.append(f"[{title}](#{part})\n\n{links}")
    for part, title, items in parts(questions):
        sections.append(f'<a id="{part}"></a>\n\n## {title}')
        for group, item in grouped(part, items):
            if group:
                sections.append(f"### {_md(group)}")
            qid = item["id"]
            heading = "####" if part == "part3" else "###"
            sections.extend(
                [
                    f'<a id="{qid}"></a>\n\n{heading} [{qid}] {_md(item["topic"])}',
                    _md(item["question"]),
                    "**Lý thuyết**",
                ]
            )
            sections.extend(_md_block(block) for block in item["theory_blocks"])
            project = item["project_application"]
            sections.extend(
                [
                    f"**{PROJECT}**",
                    _md(project.get("summary") or ""),
                    _md_list(project.get("bullets") or []),
                ]
            )
    return nfc("\n\n".join(section for section in sections if section) + "\n")
