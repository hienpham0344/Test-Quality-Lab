"""Vector figures for print, monospaced equivalents for Word, and Mermaid sources."""

from html import escape

NAVY = "#0F2942"
BLUE = "#1E4E79"
TEAL = "#0D6E6E"
AMBER = "#B45309"


def _label(x, y, text, color=NAVY, weight=500):
    return (
        f'<text x="{x}" y="{y}" fill="{color}" font-weight="{weight}" '
        f'text-anchor="middle">{escape(text)}</text>'
    )


def _box(x, y, w, h, lines, stroke=BLUE, fill="#F8FAFC"):
    top = y + h / 2 + 4 - 8 * (len(lines) - 1)
    return (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="7" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="1.4"/>'
        + "".join(
            _label(
                x + w / 2, top + 16 * i, label, stroke if i == 0 else NAVY, 650 if i == 0 else 500
            )
            for i, label in enumerate(lines)
        )
    )


def _arrow(path, both=False):
    extra = ' marker-start="url(#tip)" stroke-dasharray="5 4"' if both else ""
    return (
        f'<path d="{path}" stroke="{BLUE}" stroke-width="1.6" fill="none" '
        f'stroke-linejoin="round" marker-end="url(#tip)"{extra}/>'
    )


def _svg(name, title, height, content):
    body = "".join(content).replace("#tip", f"#{name}-tip")
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 860 {height}" '
        f'role="img" aria-label="{escape(title)}" font-family="Noto Sans, Liberation Sans, sans-serif" '
        'font-size="12px"><title>' + escape(title) + "</title>"
        f'<defs><marker id="{name}-tip" markerWidth="8" markerHeight="8" refX="7" refY="4" '
        'orient="auto-start-reverse" markerUnits="userSpaceOnUse">'
        f'<path d="M0 0 L8 4 L0 8 Z" fill="{BLUE}"/></marker></defs>{body}</svg>'
    )


def _v_model():
    phases = (
        ("1. SRS v1.2 (56 FR)", "UAT (acceptance-criteria.md)"),
        ("2. System Design", "System & E2E (Lab 1: 989 ca, Playwright)"),
        ("3. Architecture & Contracts", "Integration (381 pytest, 94 Postman)"),
        ("4. Module Design", "Unit Testing (811 pytest, Lab 2: 870 ca)"),
    )
    drawing = []
    for i, (phase, level) in enumerate(phases):
        x, y = 10 + 34 * i, 10 + 64 * i
        right = 860 - x - 292
        drawing.extend(
            [
                _box(x, y, 292, 38, [phase]),
                _box(right, y, 292, 38, [level], TEAL, "#F0FAF9"),
                _arrow(f"M{x + 295} {y + 19} H{right - 3}", both=True),
            ]
        )
        if i < 3:
            drawing.extend(
                [
                    _arrow(f"M{x + 146} {y + 38} l34 25"),
                    _arrow(f"M{right + 112} {y + 64} l34 -25"),
                ]
            )
    drawing.extend(
        [
            _arrow("M258 240 L341 270"),
            _box(284, 271, 292, 38, ["5. Implementation"], AMBER, "#FFFBEB"),
            _arrow("M519 271 L602 241"),
        ]
    )
    return _svg("v_model", "V-Model · Phát triển và kiểm thử", 320, drawing)


def _cfg():
    drawing = [
        _box(108, 6, 152, 30, ["N1: Entry"]),
        _arrow("M184 36 V55"),
        _box(21, 221, 326, 34, ["N8: return python-ast"], TEAL, "#F0FAF9"),
        _box(745, 96, 106, 64, ["N9: Exit"]),
        _arrow("M347 238 H798 V161"),
    ]
    branches = (
        ("N2 (D1): metric in _RUNTIME_TOOLS?", "N3: return runtime tool", "H772 V95"),
        ("N4 (D2): metric in {GSR, GS, SV}?", "N5: return tql-evaluator", "H744"),
        ("N6 (D3): metric == ASSERTION_QUALITY?", "N7: return human-rubric+ast", "H772 V161"),
    )
    for i, (condition, result, exit_path) in enumerate(branches):
        y = 56 + i * 55
        drawing.extend(
            [
                _box(21, y, 326, 34, [condition]),
                _arrow(f"M347 {y + 17} H440"),
                _label(394, y + 11, "True", TEAL),
                _box(441, y, 251, 34, [result], TEAL, "#F0FAF9"),
                _arrow(f"M692 {y + 17} {exit_path}"),
                _arrow(f"M184 {y + 34} v20"),
                _label(211, y + 49, "False", AMBER),
            ]
        )
    drawing.append(
        _box(
            146,
            269,
            568,
            33,
            ["E = 11, N = 9, P = 3 => V(G) = E - N + 2 = P + 1 = 4 Basis Paths"],
            AMBER,
            "#FFFBEB",
        )
    )
    return _svg("cfg_tool_for", "CFG · tool_for(metric, runtime_tool_version)", 310, drawing)


def _lockout():
    drawing = []
    for i in range(4):
        x = 15 + i * 220
        if i < 3:
            drawing.extend(
                [
                    _box(x, 72, 170, 38, [f"S{i}: Active (fail={i})"]),
                    _arrow(f"M{x + 170} 91 h49"),
                    _label(x + 195, 65, f"sai MK ({i + 1})", AMBER),
                ]
            )
        else:
            drawing.append(_box(x, 72, 170, 38, ["S3: Locked (15 phút)"], AMBER, "#FFFBEB"))
    drawing.extend(
        [
            _arrow("M705 72 V33 H815 V71"),
            _label(737, 22, "nhập đúng/sai khi <15p (từ chối)", AMBER),
            _arrow("M320 110 V143 H138 V111"),
            _label(229, 136, "đúng MK (reset)", TEAL),
            _arrow("M540 110 V184 H100 V111"),
            _label(320, 177, "đúng MK (reset)", TEAL),
            _arrow("M760 110 V225 H62 V111"),
            _label(411, 218, "đủ 15 phút (auto-unlock)", TEAL),
        ]
    )
    return _svg("state_lockout", "Khóa tài khoản sau ba lần sai mật khẩu", 240, drawing)


def _pipeline():
    stages = (
        ["1. PR / Push"],
        ["2. Static Gates", "Ruff, Mypy,", "ESLint,", "Secret Scan"],
        ["3. Unit &", "Coverage", ">=90% Branch"],
        ["4. API /", "Integration &", "Alembic", "0001..0017"],
        ["5. Docker E2E", "Smoke", "Playwright +", "MockLLM + Mailpit"],
        ["6. Release Gate", "Go / No-Go"],
    )
    drawing = [_label(430, 24, "SHIFT-LEFT  ·  CI/CD QUALITY GATES", BLUE, 700)]
    for i, lines in enumerate(stages):
        x = 7 + i * 144
        drawing.append(_box(x, 45, 126, 92, lines))
        if i < 5:
            drawing.append(_arrow(f"M{x + 126} 91 h17"))
    drawing.extend(
        [
            _box(110, 157, 304, 36, ["PASS · Chuyển sang bước tiếp theo"], TEAL, "#F0FAF9"),
            _box(446, 157, 304, 36, ["BLOCK · Dừng và sửa lỗi"], AMBER, "#FFFBEB"),
        ]
    )
    return _svg("cicd_pipeline", "Shift-Left CI/CD Quality Gate Pipeline", 210, drawing)


SVG_DIAGRAMS = {
    "v_model": _v_model(),
    "cfg_tool_for": _cfg(),
    "state_lockout": _lockout(),
    "cicd_pipeline": _pipeline(),
}

ASCII_DIAGRAMS = {
    "v_model": """1. SRS v1.2 (56 FR)       <---------> UAT (acceptance-criteria.md)
    \\                                                        /
  2. System Design        <-------> System & E2E (Lab 1: 989 ca, Playwright)
      \\                                                    /
    3. Architecture & Contracts <--> Integration (381 pytest, 94 Postman)
        \\                                                /
      4. Module Design  <----> Unit Testing (811 pytest, Lab 2: 870 ca)
                      \\              /
                      5. Implementation""",
    "cfg_tool_for": """N1: Entry
 |
N2 (D1): metric in _RUNTIME_TOOLS? ---- True --> N3: return runtime tool ------> N9
 | False
N4 (D2): metric in {GSR, GS, SV}? ----- True --> N5: return tql-evaluator -----> N9
 | False
N6 (D3): metric == ASSERTION_QUALITY? - True --> N7: return human-rubric+ast -> N9
 | False
N8: return python-ast ------------------------------------------------------> N9: Exit
E = 11, N = 9, P = 3 => V(G) = E - N + 2 = P + 1 = 4 Basis Paths""",
    "state_lockout": """S0: Active (fail=0) -- sai MK (1) --> S1: Active (fail=1)
S1: Active (fail=1) -- sai MK (2) --> S2: Active (fail=2)
S2: Active (fail=2) -- sai MK (3) --> S3: Locked (15 phút)
S1 -- đúng MK (reset) --------------> S0
S2 -- đúng MK (reset) --------------> S0
S3 -- đủ 15 phút (auto-unlock) -----> S0
S3 -- nhập đúng/sai khi <15p -------> S3 (từ chối)""",
    "cicd_pipeline": """1. PR / Push
   -> 2. Static Gates (Ruff, Mypy, ESLint, Secret Scan)
   -> 3. Unit & Coverage (>=90% Branch)
   -> 4. API / Integration & Alembic 0001..0017
   -> 5. Docker E2E Smoke (Playwright + MockLLM + Mailpit)
   -> 6. Release Gate (Go / No-Go)
PASS -> Bước tiếp theo              BLOCK -> Dừng và sửa lỗi""",
}

MERMAID_DIAGRAMS = {
    "v_model": """flowchart TB
    A["1. SRS v1.2 (56 FR)"] --> B["2. System Design"]
    B --> C["3. Architecture & Contracts"] --> D["4. Module Design"]
    D --> E["5. Implementation"] --> F["Unit Testing (811 pytest, Lab 2: 870 ca)"]
    F --> G["Integration (381 pytest, 94 Postman)"]
    G --> H["System & E2E (Lab 1: 989 ca, Playwright)"] --> I["UAT (acceptance-criteria.md)"]
    A <-.-> I
    B <-.-> H
    C <-.-> G
    D <-.-> F""",
    "cfg_tool_for": """flowchart TD
    N1([N1: Entry]) --> N2{"N2 (D1): metric in _RUNTIME_TOOLS?"}
    N2 -->|True| N3["N3: return runtime tool"] --> N9([N9: Exit])
    N2 -->|False| N4{"N4 (D2): metric in {GSR, GS, SV}?"}
    N4 -->|True| N5["N5: return tql-evaluator"] --> N9
    N4 -->|False| N6{"N6 (D3): metric == ASSERTION_QUALITY?"}
    N6 -->|True| N7["N7: return human-rubric+ast"] --> N9
    N6 -->|False| N8["N8: return python-ast"] --> N9""",
    "state_lockout": """stateDiagram-v2
    state "S0: Active (fail=0)" as S0
    state "S1: Active (fail=1)" as S1
    state "S2: Active (fail=2)" as S2
    state "S3: Locked (15 phút)" as S3
    S0 --> S1: sai MK (1)
    S1 --> S2: sai MK (2)
    S2 --> S3: sai MK (3)
    S1 --> S0: đúng MK (reset)
    S2 --> S0: đúng MK (reset)
    S3 --> S0: đủ 15 phút (auto-unlock)
    S3 --> S3: nhập đúng/sai khi &lt;15p (từ chối)""",
    "cicd_pipeline": """flowchart LR
    A["1. PR / Push"] --> B["2. Static Gates (Ruff, Mypy, ESLint, Secret Scan)"]
    B -->|PASS| C["3. Unit & Coverage (>=90% Branch)"]
    C -->|PASS| D["4. API / Integration & Alembic 0001..0017"]
    D -->|PASS| E["5. Docker E2E Smoke (Playwright + MockLLM + Mailpit)"]
    E -->|PASS| F["6. Release Gate (Go / No-Go)"]
    B & C & D & E -->|BLOCK| X["Dừng và sửa lỗi"]""",
}
