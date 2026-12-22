#!/usr/bin/env python3
"""Check Lab 4 logs against the case-level evidence in Labs 1–3."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time
from functools import cache
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from openpyxl import Workbook
    from openpyxl.worksheet.worksheet import Worksheet


def bootstrap() -> None:
    global openpyxl, xlrd
    sys.dont_write_bytecode = True
    try:
        import openpyxl
        import xlrd

        return
    except ImportError:
        pass

    archive = Path.home() / ".cache/uv/archive-v0"
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    for site in sorted(archive.glob(f"*/lib/{version}/site-packages")):
        if any((site / name).is_dir() for name in ("openpyxl", "et_xmlfile", "xlrd")):
            sys.path.append(str(site))
    try:
        import openpyxl
        import xlrd
    except ImportError as exc:
        binary = Path("/home/hien/.local/bin/uv")
        uv = str(binary) if os.access(binary, os.X_OK) else shutil.which("uv")
        if uv and os.environ.get("LAB4_VERIFY_REEXEC") != "1":
            args = [uv, "run", "--no-project", "--with", "openpyxl", "--with", "xlrd"]
            os.execve(uv, [*args, "python3", *sys.argv], dict(os.environ, LAB4_VERIFY_REEXEC="1"))
        raise SystemExit("[dependency] openpyxl and xlrd are required") from exc


SOURCES = (
    "Lab1_Black_Box_Test_Cases.xlsx",
    "Lab2_Unit_Test_Cases.xlsx",
    "Lab3_Automation_Test_Report.xlsx",
)
DOCS = Path("docs/testing/lab4")
OFFICE = Path("/usr/bin/libreoffice")
ISSUE_DATE = "2026-12-20"
HEADERS = (
    "Defect ID",
    "Module",
    "Description",
    "Type",
    "Severity",
    "Priority",
    "Status",
    "Created Date",
)
ENUMS = (
    ("User Interface", "Business Logic", "Feature missing", "Coding Logic"),
    ("Fatal", "Serious", "Medium", "Cosmetic"),
    ("Immediately", "High", "Medium", "Low"),
    ("Open", "Pending", "Closed"),
)
PLACEHOLDER = re.compile(
    r"<Describe|<Type of|<Severity|<Priority|<Created date|Title section|21-Sep-2008|"
    r"Default value of Status field",
    re.I,
)
EXCEL_ERROR = re.compile(r"#(?:REF!|DIV/0!|VALUE!|NAME\?|ERROR!|NUM!|NULL!|N/A\b)", re.I)
SECRET = re.compile(
    r"(?<![\w-])(?:sk-[\w-]{20,}|AIza[\w-]{35,}|ghp_[a-zA-Z0-9]{36,}|AKIA[A-Z0-9]{16})"
    r"|(?i:\bBearer\s+)[\w-]+\.[\w-]+\.[\w-]+"
    r"|-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----",
    re.ASCII,
)
CASE_PREFIXES = {
    "UT",
    "EM",
    "PW",
    "BB",
    "FE",
    "AUD-CSV",
    "BB-AUD",
    "PRM",
    "EXP",
    "EVL",
    "SEC",
    "EXE",
    "COV",
    "P1",
    "SRS",
    "PRT",
    "GEN",
    "EXL",
    "LIVE",
    "CLN",
    "RET",
    "RED",
}
Totals = dict[tuple[str, str], int]
Row = tuple[str, ...]
Log = dict[int, Row]


def log_paths(kind: str) -> list[Path]:
    return [
        Path(f"Lab4_{kind}_Test_Defect_Log.xls"),
        DOCS / f"{kind} Test Defect Log.xlsx",
        DOCS / f"{kind} Test Defect Log.xls",
    ]


def text(value: object) -> str:
    """Normalize Excel representations without hiding whitespace in enum values."""
    if value is None:
        return ""
    if isinstance(value, datetime) and value.time() == time.min:
        value = value.date()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).replace("\r\n", "\n").replace("\r", "\n")


@dataclass
class Audit:
    errors: list[str] = field(default_factory=list)
    counts: dict[str, Any] = field(default_factory=dict)
    scanned: int = 0
    recalculated: int = 0
    office: str = "not run"

    def fail(self, category: str, detail: str) -> None:
        self.errors.append(f"[{category}] {SECRET.sub('[REDACTED]', detail)}")

    def scan(self, where: str, value: object, *, log: bool = False, error: bool = False) -> None:
        if error or (isinstance(value, str) and EXCEL_ERROR.search(value)):
            self.fail("formula", where)
        if log and (
            PLACEHOLDER.search(text(value))
            or (isinstance(value, date) and value.isoformat().startswith("2008-09-21"))
        ):
            self.fail("placeholder", where)
        if isinstance(value, str):
            self.secrets(where, value)

    def secrets(self, where: str, value: str) -> None:
        for match in SECRET.finditer(value):
            # Lab 3 embeds the redaction test's explicitly synthetic key in Automation Code.
            if (
                where.startswith(SOURCES[2])
                and "Automation Code!" in where
                and re.match(r"sk-[\w-]{6}synthetic", match[0], re.I)
            ):
                continue
            self.fail("secret", where)
            break


@dataclass(frozen=True)
class Case:
    result: str
    target: str
    note: str = ""
    defect_id: str = ""


@dataclass
class Evidence:
    lab1: dict[str, Case] = field(default_factory=dict)
    lab2: dict[str, Case] = field(default_factory=dict)
    lab3: dict[str, Case] = field(default_factory=dict)
    modules: dict[str, str] = field(default_factory=dict)
    functions: set[str] = field(default_factory=set)


def check_metadata(book: Workbook, lab: int, audit: Audit) -> None:
    cover = book["Cover"]
    ref = {1: "G6", 2: "F6", 3: "B16"}[lab]
    if text(cover[ref].value) != ISSUE_DATE:
        audit.fail("metadata", f"Lab{lab} Cover!{ref} expected {ISSUE_DATE}")
    if lab == 3:
        for title, addr in (("Cover", "B9"), ("Case Results", "A3"), ("Test Report", "B19")):
            if not text(book[title][addr].value).startswith(ISSUE_DATE):
                audit.fail("metadata", f"Lab3 {title}!{addr} expected run on {ISSUE_DATE}")
        return
    addr = "H5" if lab == 1 else "F6"
    if text(book["Test Report"][addr].value) != ISSUE_DATE:
        audit.fail("metadata", f"Lab{lab} Test Report!{addr} expected {ISSUE_DATE}")
    column = 2 if lab == 1 else 1
    if not any(text(cover.cell(r, column).value) == ISSUE_DATE for r in range(12, cover.max_row + 1)):
        audit.fail("metadata", f"Lab{lab} Cover Record of change missing {ISSUE_DATE}")


def add_case(
    cases: dict[str, Case],
    key: str,
    case: Case,
    allowed: tuple[str, ...],
    where: str,
    audit: Audit,
) -> None:
    if not key.strip() or key in cases:
        audit.fail("case-id", f"{where} blank or duplicate case ID")
    else:
        cases[key] = case
    if case.result not in allowed:
        audit.fail("result", f"{where} invalid case result")


def expect(totals: Totals, sheet: str, row: int, columns: str, values: list[int]) -> None:
    for column, count in zip(columns, values, strict=True):
        totals[sheet, f"{column}{row}"] = count


def parse_lab1(book: Workbook, data: Evidence, totals: Totals, audit: Audit) -> None:
    listing = book["Test case List"]
    names = {
        text(sheet): text(name)
        for name, sheet in listing.iter_rows(min_row=9, min_col=3, max_col=4, values_only=True)
        if sheet
    }
    report = book["Test Report"]
    by_code: dict[str, int] = {}
    for row in range(11, 32):
        code = text(report[f"C{row}"].value)
        if code:
            if code in by_code:
                audit.fail("source", f"Lab1 Test Report!C{row} duplicate module")
            by_code[code] = row
    allowed = ("Pass", "Fail", "Untested", "N/A")
    overall: Counter[str] = Counter()
    for sheet in book:
        if not sheet.title.startswith("Module"):
            continue
        code = text(sheet["B2"].value)
        name = names.pop(sheet.title, "")
        if not name.strip() or code not in by_code or code in data.modules:
            audit.fail("source", f"Lab1 {sheet.title} inconsistent module code or Test case List")
        data.modules[code] = name
        counts: Counter[str] = Counter()
        for r, row in enumerate(sheet.iter_rows(min_row=10, max_col=8, values_only=True), 10):
            key, result, note = map(text, (row[0], row[5], row[7]))
            if not (key or result):
                continue
            case = Case(result, code, note=note)
            add_case(data.lab1, key, case, allowed, f"Lab1 {sheet.title}!A{r}", audit)
            counts[result] += 1
        values = [*(counts[k] for k in allowed), counts.total()]
        expect(totals, sheet.title, 6, "ABCDE", values)
        if code in by_code:
            expect(totals, report.title, by_code[code], "DEFGH", values)
        overall.update(counts)
    if names or by_code.keys() != data.modules.keys() or not overall:
        audit.fail("source", "Lab1 missing module sheets or cases")
    expect(totals, report.title, 33, "DEFGH", [*(overall[k] for k in allowed), overall.total()])


def parse_lab2(book: Workbook, data: Evidence, totals: Totals, audit: Audit) -> None:
    listing = book["FunctionList"]
    functions = {}
    for row in listing.iter_rows(min_row=11, min_col=3, max_col=6, values_only=True):
        cls, name, code, title = map(text, row)
        if title:
            if title in functions:
                audit.fail("source", "Lab2 FunctionList duplicate sheet")
            functions[title] = (cls, name, code)
    overall: Counter[str] = Counter()
    results = ("P", "F", "")
    types = ("N", "A", "B")
    for sheet in book:
        title = sheet.title
        if not title.startswith("Function") or title == "FunctionList":
            continue
        code, name = text(sheet["C2"].value), text(sheet["L2"].value)
        cls, listed_name, listed_code = functions.pop(title, ("", "", ""))
        if not all((code, name, cls)) or (name, code) != (listed_name, listed_code):
            audit.fail("source", f"Lab2 {title} inconsistent FunctionList or C2/L2")
        base = re.sub(r"\s*\(\d+/\d+\)$", "", name)
        data.functions.update(filter(None, (title, code, name, base, cls)))
        counts: Counter[str] = Counter()
        for col in range(6, sheet.max_column + 1):
            cell = sheet.cell(9, col)
            key, result = text(cell.value), text(sheet.cell(40, col).value)
            if not (key or result):
                continue
            case = Case(result, code, defect_id=text(sheet.cell(42, col).value))
            add_case(data.lab2, key, case, results, f"Lab2 {title}!{cell.coordinate}", audit)
            kind = text(sheet.cell(39, col).value)
            if kind not in types:
                audit.fail("source", f"Lab2 {title}!{cell.column_letter}39 invalid case type")
            counts.update((result, kind))
        counts["total"] = sum(counts[k] for k in results)
        expect(totals, title, 7, "ACFLMNO", [counts[k] for k in (*results, *types, "total")])
        overall.update(counts)
    if functions or not data.lab2:
        audit.fail("source", "Lab2 missing function sheets or cases")
    expect(totals, "Test Report", 17, "CDEFGHI", [overall[k] for k in (*results, *types, "total")])


def parse_lab3(book: Workbook, data: Evidence, audit: Audit) -> None:
    sheet = book["Case Results"]
    for r, row in enumerate(sheet.iter_rows(min_row=5, max_col=9, values_only=True), 5):
        key, target, result = map(text, (row[0], row[1], row[8]))
        if key or result:
            add_case(
                data.lab3,
                key,
                Case(result, target),
                ("PASS", "FAIL", "SKIPPED", "ERROR"),
                f"Lab3 Case Results!A{r}",
                audit,
            )
    if not data.lab3:
        audit.fail("source", "Lab3 Case Results has no cases")


def check_totals(book: Workbook, totals: Totals, label: str, audit: Audit) -> None:
    """Evaluate only the templates' count and subtotal expressions, never arbitrary code."""

    @cache
    def number(title: str, addr: str) -> int:
        sheet = book[title]
        raw = sheet[addr].value
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and int(raw) == raw:
            return int(raw)
        if not isinstance(raw, str) or not raw.startswith("="):
            raise ValueError
        formula = raw[1:].replace("$", "").strip()
        call = re.fullmatch(
            r'(SUM|COUNTIF|COUNTA)\(([A-Z]+\d+:[A-Z]+\d+)(?:,\s*"([^"]*)")?\)',
            formula,
            re.I,
        )
        if call:
            op, span, criterion = call.groups()
            cells = (cell for row in sheet[span] for cell in row)
            if op.upper() == "SUM" and criterion is None:
                return sum(number(title, c.coordinate) for c in cells if c.value is not None)
            if op.upper() == "COUNTA" and criterion is None:
                return sum(c.value is not None for c in cells)
            if op.upper() == "COUNTIF" and criterion is not None:
                return sum(text(c.value).casefold() == criterion.casefold() for c in cells)
            raise ValueError
        # Report links and additions such as ='Function3'!A7+'Function4'!A7.
        result = 0
        for term in re.split(r"(?=[+-])", formula):
            match = re.fullmatch(r"([+-]?)\s*(?:'?([\w ]+)'?!)?([A-Z]+\d+)\s*", term)
            if not match:
                raise ValueError
            sign, other, cell = match.groups()
            result += (-1 if sign == "-" else 1) * number(other or title, cell)
        return result

    for (title, addr), expected in totals.items():
        where = f"{label} {title}!{addr}"
        try:
            actual = number(title, addr)
        except (KeyError, ValueError, TypeError, RecursionError, OverflowError):
            audit.fail("summary", f"{where} cannot resolve count, expected {expected}")
        else:
            if actual != expected:
                audit.fail("summary", f"{where} expected {expected}, found {actual}")


def check_cached(path: Path, label: str, totals: Totals, audit: Audit, *, recalc: bool) -> None:
    """Original OOXML may omit cached formula values. Calc output must include the totals."""
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    pending = set(totals)
    try:
        for sheet in book:
            for row in sheet:
                for cell in row:
                    if cell.value is None:
                        continue
                    key = (sheet.title, cell.coordinate)
                    if cell.data_type == "e" or isinstance(cell.value, str):
                        audit.scan(
                            f"{label} {sheet.title}!{cell.coordinate}",
                            cell.value,
                            log=sheet.title == "Defects",
                            error=cell.data_type == "e",
                        )
                    if key in totals:
                        pending.discard(key)
                        if cell.value != totals[key]:
                            audit.fail(
                                "summary",
                                f"{label} {sheet.title}!{cell.coordinate} "
                                f"expected {totals[key]} in cached value",
                            )
    finally:
        book.close()
    if recalc and pending:
        title, addr = min(pending)
        audit.fail("summary", f"{label} {title}!{addr} missing recalculated total")


def scan_xlsx(book: Workbook, label: str, audit: Audit, log: bool) -> None:
    for sheet in book:
        prefix = f"{label} {sheet.title}!"
        audit.scan(f"{label} sheet title", sheet.title, log=log)
        for row in sheet:
            for cell in row:
                if cell.value is not None:
                    audit.scan(
                        prefix + cell.coordinate, cell.value, log=log, error=cell.data_type == "e"
                    )
                if cell.comment:
                    audit.scan(prefix + cell.coordinate + " comment", cell.comment.text, log=log)
                if cell.hyperlink and cell.hyperlink.target:
                    audit.scan(prefix + cell.coordinate + " link", cell.hyperlink.target, log=log)
        for rule in sheet.data_validations.dataValidation:
            for value in (rule.formula1, rule.formula2, rule.prompt, rule.error):
                if value:
                    audit.scan(prefix + "validation", value, log=log)


def check_log(
    label: str,
    merged: bool,
    rows: dict[int, Row],
    audit: Audit,
    sheet: Worksheet | None = None,
) -> Log:
    if not merged or rows.get(1, ("",))[0] != "Bug list":
        audit.fail("title", f"{label} Defects!A1:C2 expected merged Bug list")
    if rows.get(3) != HEADERS:
        audit.fail("headers", f"{label} Defects!A3:H3 expected template headers")
    defects = {r: row for r, row in rows.items() if r >= 4 and any(row)}
    if not defects:
        audit.fail("rows", f"{label} no defects starting at row 4")
        return defects
    ids: set[str] = set()
    previous = 3
    for r, row in defects.items():
        where = f"{label} Defects row {r}"
        if r != previous + 1:
            audit.fail("gap", f"{label} Defects row {previous + 1} is empty")
        previous = r
        for index in (0, 1, 2, 7):
            if not row[index].strip():
                audit.fail("required", f"{where} missing {HEADERS[index]}")
        if row[0].strip() in ids:
            audit.fail("duplicate", f"{where} duplicate Defect ID")
        ids.add(row[0].strip())
        if "expected result:" not in row[2].casefold():
            audit.fail("description", f"{where} missing Expected result:")
        for i, options in enumerate(ENUMS, 3):
            if row[i] not in options:
                audit.fail("enum", f"{where} invalid {HEADERS[i]}")
    if sheet is not None:
        rules = [
            rule
            for rule in sheet.data_validations.dataValidation
            if rule.type == "list" and text(rule.formula1).strip()
        ]
        for column in "DEFG":
            for r in range(4, previous + 1):
                if not any(f"{column}{r}" in rule for rule in rules):
                    audit.fail("validation", f"{label} Defects!{column}{r} missing list validation")
                    break
    return defects


def read_xlsx_log(book: Workbook, label: str, audit: Audit) -> Log:
    sheet = book["Defects"]
    rows = {
        r: tuple(map(text, row)) for r, row in enumerate(sheet.iter_rows(max_col=8, values_only=True), 1)
    }
    merged = any(str(area) == "A1:C2" for area in sheet.merged_cells.ranges)
    return check_log(label, merged, rows, audit, sheet)


def read_xls(path: Path, label: str, audit: Audit, log: bool) -> Log:
    book = xlrd.open_workbook(str(path), formatting_info=True)
    rows: dict[int, Row] = {}
    try:
        for sheet in book.sheets():
            audit.scan(f"{label} sheet title", sheet.name, log=log)
            for r in range(sheet.nrows):
                values = [""] * 8
                for c, cell in enumerate(sheet.row(r)):
                    if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                        continue
                    value = cell.value
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        value = xlrd.xldate_as_datetime(value, book.datemode)
                    audit.scan(
                        f"{label} {sheet.name}!{xlrd.cellname(r, c)}",
                        value,
                        log=log,
                        error=cell.ctype == xlrd.XL_CELL_ERROR,
                    )
                    if c < 8:
                        values[c] = text(value)
                if sheet.name == "Defects":
                    rows[r + 1] = tuple(values)
            for (r, c), note in sheet.cell_note_map.items():
                audit.scan(f"{label} {sheet.name}!{xlrd.cellname(r, c)} comment", note.text, log=log)
        if not log:
            return {}
        if "Defects" not in book.sheet_names():
            audit.fail("sheet", f"{label} missing Defects")
            return {}
        merged = (0, 2, 0, 3) in book.sheet_by_name("Defects").merged_cells
        return check_log(label, merged, rows, audit)
    finally:
        book.release_resources()


def has_token(value: str, names: set[str]) -> bool:
    return any(name and re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", value) for name in names)


def id_sample(keys: set[str]) -> str:
    # Never echo arbitrary workbook text in error messages.
    return ", ".join(
        key if re.fullmatch(r"(?:[A-Z0-9]+-)+\d+", key) else "[invalid ID]" for key in sorted(keys)[:8]
    )


def check_links(kind: str, label: str, rows: Log, data: Evidence, audit: Audit) -> None:
    unit = kind == "Unit"
    primary = data.lab2 if unit else data.lab1
    known = data.lab1.keys() | data.lab2.keys() | data.lab3.keys()
    prefixes = CASE_PREFIXES | {key.rpartition("-")[0] for key in known if "-" in key}
    pattern = re.compile(
        r"(?<![\w-])(?:"
        + "|".join(map(re.escape, sorted(prefixes)))
        + r")-[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)*(?![\w-])"
    )
    covered: set[str] = set()
    for r, row in rows.items():
        where = f"{label} Defects row {r}"
        # AUD-CSV-UNICODE is a function code, not an invented AUD-CSV case.
        content = " ".join(row)
        candidates = set(pattern.findall(content)) - (data.functions - known)
        candidates.update(known.intersection(re.findall(r"[\w-]+", content)))
        if candidates - known:
            audit.fail("unknown-id", f"{where} unknown case ID(s) {id_sample(candidates - known)}")
        cited = candidates & primary.keys()
        automation = candidates & data.lab3.keys() if unit else set()
        if not cited and not automation:
            audit.fail("citation", f"{where} missing {kind} case ID")
        aliases = set(data.modules)
        if unit:
            aliases = data.functions | {
                data.lab3[key].target
                for key in automation
                if key not in data.lab2 and key not in data.lab1
            }
        if not has_token(row[1], aliases):
            audit.fail("module", f"{where} unrecognized {kind} module")
        outcomes = {primary[key].result for key in cited} | {data.lab3[key].result for key in automation}
        failed = bool(outcomes & {"Fail", "F", "FAIL"})
        untested = bool(outcomes & {"Untested", "", "SKIPPED"})
        status = row[6]
        if (
            (status == "Closed" and failed)
            or (status == "Open" and not failed)
            or (status == "Pending" and not (failed or untested))
        ):
            audit.fail("status", f"{where} {status} conflicts with cited results")
        if status in ("Open", "Pending"):
            covered.update(cited)
    missing = {key for key, case in primary.items() if case.result in ("Fail", "F")} - covered
    if missing:
        audit.fail(
            "coverage",
            f"{label} {len(missing)} failing case(s) without Open/Pending defect ({id_sample(missing)})",
        )


def embedded_calc() -> None:
    """Use the distribution's headless LibreOfficeKit when CLI IPC is unavailable."""
    import ctypes

    base = b"/usr/lib/libreoffice/program"
    library = ctypes.CDLL(base + b"/libmergedlo.so")
    init = library.libreofficekit_hook_2
    init.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
    init.restype = ctypes.c_void_p
    if not init(base, os.fsencode(os.environ["UserInstallation"])):
        raise RuntimeError("LibreOfficeKit initialization failed")

    import uno
    from com.sun.star.beans import PropertyValue

    def prop(name: str, value: object) -> Any:
        item = PropertyValue()
        item.Name, item.Value = name, value
        return item

    ctx = uno.getComponentContext()
    desktop = ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)
    options = (
        prop("Hidden", True),
        prop("ReadOnly", True),
        prop("MacroExecutionMode", 0),
        prop("UpdateDocMode", 0),
    )
    for source in sorted(Path.cwd().joinpath("in").iterdir()):
        output = Path.cwd() / "out" / (source.stem + ".xlsx")
        doc = desktop.loadComponentFromURL(source.as_uri(), "_blank", 0, options)
        if doc is None:
            continue
        try:
            doc.calculateAll()
            doc.storeToURL(
                output.as_uri(),
                (
                    prop("FilterName", "Calc MS Excel 2007 XML"),
                    prop("Overwrite", True),
                ),
            )
        finally:
            doc.close(True)
    # The parent owns the temp directory. Avoid native UNO teardown after Python shutdown.
    os._exit(0)


def convert(folder: Path, inputs: list[Path], audit: Audit) -> None:
    env = dict(os.environ, SAL_USE_VCLPLUGIN="svp", GSETTINGS_BACKEND="memory")
    for key in ("HOME", "TMPDIR", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR"):
        env[key] = str(folder)
    profile = folder / "profile"
    (profile / "user").mkdir(parents=True)
    # Force Calc to recalculate even when an OOXML producer supplied cached values.
    (profile / "user/registrymodifications.xcu").write_text(
        '<oor:items xmlns:oor="http://openoffice.org/2001/registry">'
        '<item oor:path="/org.openoffice.Office.Calc/Formula/Load">'
        '<prop oor:name="OOXMLRecalcMode" oor:op="fuse"><value>0</value></prop>'
        "</item></oor:items>",
        encoding="utf-8",
    )
    options = [
        str(OFFICE),
        f"-env:UserInstallation={profile.as_uri()}",
        "--headless",
        "--norestore",
        "--convert-to",
        "xlsx",
        "--outdir",
        str(folder / "out"),
        *map(str, inputs),
    ]

    def run(args: list[str]) -> bool:
        try:
            return (
                subprocess.run(
                    args,
                    cwd=folder,
                    env=env,
                    timeout=180,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                ).returncode
                == 0
            )
        except (OSError, subprocess.TimeoutExpired):
            return False

    if run(options) and all((folder / "out" / f"{p.stem}.xlsx").is_file() for p in inputs):
        audit.office = "LibreOffice CLI"
        return

    env["UserInstallation"] = (folder / "embedded-profile").as_uri()
    worker = [
        "/usr/bin/python3",
        "-I",
        "-B",
        "-c",
        "import runpy, sys; runpy.run_path(sys.argv[1])['embedded_calc']()",
        str(Path(__file__).resolve()),
        f"-env:UserInstallation={env['UserInstallation']}",
    ]
    if run(worker):
        audit.office = "LibreOfficeKit"
    else:
        audit.office = "failed"
        audit.fail("libreoffice", "headless recalculation failed (CLI and LibreOfficeKit)")


def recalculate(
    books: dict[Path, tuple[str, Totals]],
    audit: Audit,
    skip: bool,
) -> None:
    if skip or not OFFICE.exists():
        audit.office = "skipped" if skip else "unavailable"
        return
    if not books:
        return
    with TemporaryDirectory(prefix="lab4-calc-", dir="/tmp") as tmp:
        folder = Path(tmp)
        (folder / "in").mkdir()
        (folder / "out").mkdir()
        inputs = []
        for i, path in enumerate(books):
            copy = folder / "in" / f"book{i}{path.suffix}"
            shutil.copyfile(path, copy)
            inputs.append(copy)
        convert(folder, inputs, audit)
        for copy, (label, totals) in zip(inputs, books.values(), strict=True):
            output = folder / "out" / f"{copy.stem}.xlsx"
            if not output.is_file():
                audit.fail("libreoffice", f"{label} missing recalculated workbook")
                continue
            try:
                check_cached(output, f"{label} (recalculated)", totals, audit, recalc=True)
                audit.recalculated += 1
            except Exception as exc:
                audit.fail("libreoffice", f"{label} unreadable output ({type(exc).__name__})")


def scan_documents(root: Path, audit: Audit) -> set[Path]:
    paths = {
        root / "README.md",
        root / "docs/operations/uit-demo-guide.md",
        root / "docs/testing/release-regression-report.md",
        *(root / "scripts/lab4").glob("*.py"),
        *(root / DOCS).rglob("*"),
        *root.glob("Lab[1-4]*.xls"),
        *root.glob("Lab[1-4]*.xlsx"),
    }
    extra = set()
    for path in sorted(paths):
        if not path.is_file():
            continue
        if path.suffix.lower() in (".xlsx", ".xls"):
            extra.add(path.relative_to(root))
            continue
        label = path.relative_to(root)
        try:
            with path.open(encoding="utf-8", errors="replace") as stream:
                for line, value in enumerate(stream, 1):
                    audit.secrets(f"{label}:{line}", value)
            audit.scanned += 1
        except OSError as exc:
            audit.fail("read", f"{label} ({type(exc).__name__})")
    return extra


def read_source(
    book: Workbook,
    lab: int,
    data: Evidence,
    totals: Totals,
    audit: Audit,
    *,
    dates: bool,
) -> None:
    if dates:
        check_metadata(book, lab, audit)
    if lab == 1:
        parse_lab1(book, data, totals, audit)
    elif lab == 2:
        parse_lab2(book, data, totals, audit)
    else:
        parse_lab3(book, data, audit)
    check_totals(book, totals, SOURCES[lab - 1], audit)
    cases = (data.lab1, data.lab2, data.lab3)[lab - 1]
    counts = Counter(case.result or "Untested" for case in cases.values())
    audit.counts[f"Lab{lab}"] = {"total": len(cases), **counts}


def verify(root: Path, audit: Audit, skip: bool, *, sources_only: bool = False) -> None:
    data = Evidence()
    sources = {Path(name): i for i, name in enumerate(SOURCES, 1)}
    groups = {} if sources_only else {kind: log_paths(kind) for kind in ("Unit", "System")}
    logs = {path for paths in groups.values() for path in paths}
    extras = set() if sources_only else scan_documents(root, audit)
    books: dict[Path, tuple[str, Totals]] = {}
    results: dict[Path, Log] = {}
    for rel in sorted(sources.keys() | logs | extras):
        path = root / rel
        label = str(rel)
        if not path.is_file():
            audit.fail("missing", label)
            continue
        totals: Totals = {}
        try:
            if path.suffix.lower() == ".xls":
                results[rel] = read_xls(path, label, audit, rel in logs)
            else:
                book = openpyxl.load_workbook(path)
                try:
                    scan_xlsx(book, label, audit, rel in logs)
                    if rel in sources:
                        read_source(book, sources[rel], data, totals, audit, dates=not sources_only)
                    elif rel in logs:
                        if "Defects" not in book.sheetnames:
                            audit.fail("sheet", f"{label} missing Defects")
                        else:
                            results[rel] = read_xlsx_log(book, label, audit)
                finally:
                    book.close()
                check_cached(path, f"{label} (cached)", totals, audit, recalc=False)
            books[path] = label, totals
            audit.scanned += 1
        except KeyError as exc:
            audit.fail("sheet", f"{label} missing {exc}")
        except Exception as exc:
            # Workbook reader exceptions can contain raw cell strings. Only report the type.
            audit.fail("read", f"{label} invalid workbook ({type(exc).__name__})")
    for kind, (xls, docs_xlsx, docs_xls) in groups.items():
        reference = results.get(docs_xlsx)
        audit.counts[kind] = len(reference or {})
        for rel in (xls, docs_xlsx, docs_xls):
            if rel not in results:
                continue
            rows = results[rel]
            if reference is not None and reference != rows:
                first = min(r for r in reference.keys() | rows.keys() if reference.get(r) != rows.get(r))
                audit.fail("equivalence", f"{rel} row {first} differs from {docs_xlsx}")
            check_links(kind, str(rel), rows, data, audit)
    recalculate(books, audit, skip)


def fixture_sources(root: Path, invalid: bool) -> None:
    """Small independent oracles exercise outcomes absent from the current repository."""
    stamp = "2026-12-19" if invalid else ISSUE_DATE
    for lab, filename in enumerate(SOURCES, 1):
        book = openpyxl.Workbook()
        cover = book.active
        cover.title = "Cover"
        report = book.create_sheet("Test Report")
        if lab == 1:
            cover["G6"] = cover["B12"] = report["H5"] = stamp
            listing = book.create_sheet("Test case List")
            listing["C9"], listing["D9"] = "Login", "Module1"
            sheet = book.create_sheet("Module1")
            sheet["B2"] = report["C11"] = "AUTH-UI"
            for r, (key, result) in enumerate(
                (
                    ("FE-01", "Fail"),
                    ("BB-001", "Pass"),
                    ("LIVE-01", "Untested"),
                    ("BB-AUD-01", "N/A"),
                ),
                10,
            ):
                sheet[f"A{r}"], sheet[f"F{r}"], sheet[f"H{r}"] = key, result, "note"
            for src, dst, value in zip("ABCDE", "DEFGH", [1, 1, 1, 1, 4], strict=True):
                sheet[f"{src}6"] = value
                report[f"{dst}11"] = f"='Module1'!{src}6"
                report[f"{dst}33"] = f"=SUM({dst}11:{dst}31)"
            if invalid:
                sheet["A6"] = 0
                report["H33"] = 3
        elif lab == 2:
            cover["F6"] = cover["A12"] = report["F6"] = stamp
            listing = book.create_sheet("FunctionList")
            sheet = book.create_sheet("Function1")
            listing["C11"], listing["F11"] = "Service", sheet.title
            listing["D11"] = sheet["L2"] = "normalize_email (1/2)"
            listing["E11"] = sheet["C2"] = "AUTH-NORMALIZE-EMAIL"
            for col, key, kind, result in zip(
                "FGH",
                ("UT-001", "EM-01", "PW-01"),
                "NAB",
                ("F", "P", None),
                strict=True,
            ):
                sheet[col + "9"], sheet[col + "39"], sheet[col + "40"] = key, kind, result
            sheet["F42"] = "U1"
            for src, dst, value in zip("ACFLMNO", "CDEFGHI", [1, 1, 1, 1, 1, 1, 3], strict=True):
                sheet[src + "7"] = value
                report[dst + "17"] = f"=Function1!{src}7"
            if invalid:
                report["I17"] = 0
                listing["E11"] = "inconsistent"
        else:
            sheet = book.create_sheet("Case Results")
            cover["B16"] = stamp
            cover["B9"] = report["B19"] = sheet["A3"] = stamp + "T12:00:00+07:00"
            for r, (key, result) in enumerate(
                (
                    ("GEN-01", "FAIL"),
                    ("EXL-01", "SKIPPED"),
                    ("PRT-01", "PASS"),
                ),
                5,
            ):
                sheet[f"A{r}"], sheet[f"B{r}"], sheet[f"I{r}"] = key, "Worker", result
            if invalid:
                sheet["A8"], sheet["I8"] = "GEN-01", "invalid"
        book.save(root / filename)
        book.close()


def fixture_xls(path: Path, rows: list[Row], *, merged: bool) -> None:
    """Write a minimal BIFF8 workbook stream for xlrd without requiring xlwt or Calc."""

    def record(opcode: int, payload: bytes = b"") -> bytes:
        return pack("<HH", opcode, len(payload)) + payload

    def bof(kind: int) -> bytes:
        return record(0x809, pack("<4H2I", 0x600, kind, 0x0DBB, 0x07CC, 0x41, 6))

    def sheet_at(offset: int) -> bytes:
        return record(0x85, pack("<IBBBB", offset, 0, 0, 7, 0) + b"Defects")

    end = record(0x0A)
    header = bof(5) + record(0xE0, bytes(20))  # workbook globals and default XF
    header += sheet_at(len(header + sheet_at(0) + end)) + end
    sheet = bytearray(bof(16) + record(0x200, pack("<IIHHH", 0, len(rows), 0, 8, 0)))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            if value:
                sheet += record(0x204, pack("<4HB", r, c, 0, len(value), 0) + value.encode("ascii"))
    if merged:
        sheet += record(0xE5, pack("<5H", 1, 0, 1, 0, 2))
    path.write_bytes(header + sheet + end)


def fixture_logs(root: Path, invalid: bool) -> None:
    from openpyxl.worksheet.datavalidation import DataValidation

    cases = {
        "Unit": (
            ("Service / Function1", "UT-001", "Open"),
            ("normalize_email", "EM-01", "Closed"),
            ("AUTH-NORMALIZE-EMAIL", "PW-01", "Pending"),
            ("Worker", "GEN-01", "Open"),
            ("Worker", "EXL-01", "Pending"),
            ("Worker", "PRT-01", "Closed"),
        ),
        "System": (
            ("Login / AUTH-UI", "FE-01", "Pending"),
            ("AUTH-UI", "BB-001, BB-AUD-01", "Closed"),
            ("AUTH-UI", "LIVE-01", "Pending"),
        ),
    }
    for kind, entries in cases.items():
        rows: list[Row] = [("Bug list",), (), HEADERS]
        for i, (module, case, status) in enumerate(entries, 1):
            rows.append(
                (
                    kind[0] + str(i),
                    module,
                    f"{case} EXPECTED RESULT: ok",
                    "Coding Logic",
                    "Serious",
                    "High",
                    status,
                    ISSUE_DATE,
                )
            )
        xls, docs_xlsx, docs_xls = [root / p for p in log_paths(kind)]
        docs_xlsx.parent.mkdir(parents=True, exist_ok=True)
        fixture_xls(xls, rows, merged=True)
        if invalid:
            rows[2] = ("wrong", *HEADERS[1:])
            rows[3] = (
                "D1",
                "Function1000 / AUTH-UI-UNKNOWN",
                "BB-111 UT-999",
                "Coding Logic ",
                "fatal",
                "",
                "Closed",
                "",
            )
            rows[4] = (
                "D1",
                "",
                "Expected result: EM-01 BB-001",
                "User Interface",
                "Medium",
                "Low",
                "Open",
                ISSUE_DATE,
            )
            rows.insert(5, ())
            rows.append(("D9", "Title section", "#REF!", "", "", "", "", ""))
            fixture_xls(docs_xls, rows, merged=False)
        else:
            shutil.copyfile(xls, docs_xls)
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.title = "Defects"
        for row in rows:
            sheet.append(row)
        sheet.merge_cells("A1:C2")
        for column, options in zip("DEFG", ENUMS, strict=True):
            rule = DataValidation(type="list", formula1='"' + ",".join(options) + '"')
            rule.add(f"{column}4:{column}{4 if invalid else len(rows)}")
            sheet.add_data_validation(rule)
        if invalid:
            other = book.create_sheet("Other")
            other["J8"], other["J9"] = "<Describe issue", "#DIV/0!"
        else:
            sheet["H4"] = date.fromisoformat(ISSUE_DATE)
        book.save(docs_xlsx)
        book.close()


def test_conflicts(audit: Audit) -> None:
    data = Evidence(
        lab1={"FE-01": Case("Fail", "AUTH-UI"), "BB-001": Case("Pass", "AUTH-UI")},
        lab2={"UT-001": Case("F", "Service"), "EM-01": Case("P", "Service")},
        lab3={"EM-01": Case("FAIL", "Worker"), "PRT-01": Case("PASS", "Worker")},
        modules={"AUTH-UI": "Login"},
        functions={"Service"},
    )
    for kind, module, failed, passed in (
        ("Unit", "Service", "UT-001", "PRT-01"),
        ("Unit", "Service", "EM-01", "PRT-01"),
        ("System", "AUTH-UI", "FE-01", "BB-001"),
    ):
        for status, case_id in (("Closed", failed), ("Open", passed), ("Pending", passed)):
            result = Audit()
            row = ("D1", module, case_id + ", UT-99999", "", "", "", status, "")
            check_links(kind, "fixture", {4: row}, data, result)
            for category in ("status", "unknown-id", "coverage"):
                if not any(e.startswith(f"[{category}]") for e in result.errors):
                    audit.fail("self-test", f"{kind} {status} missed {category} for {case_id}")


def self_test(root: Path, audit: Audit, skip: bool) -> None:
    verify(root, audit, skip, sources_only=True)
    with TemporaryDirectory(prefix="lab4-check-") as tmp:
        folder = Path(tmp)
        fixture_sources(folder, False)
        fixture_logs(folder, False)
        positive = Audit()
        verify(folder, positive, skip)
        audit.errors.extend(positive.errors)
        audit.scanned += positive.scanned
        audit.recalculated += positive.recalculated
        audit.counts["fixture rows"] = {k: positive.counts.get(k) for k in ("Unit", "System")}
        fixture_sources(folder, True)
        fixture_logs(folder, True)
        (folder / DOCS / "test.txt").write_text("sk-" + "X" * 40, encoding="utf-8")
        negative = Audit()
        verify(folder, negative, True)
        # Reuse the two XLSX paths to test an empty and a missing Defects sheet.
        for kind in ("Unit", "System"):
            _, docs_xlsx, _ = log_paths(kind)
            book = openpyxl.Workbook()
            if kind == "Unit":
                book.active.title = "Defects"
            book.save(folder / docs_xlsx)
            book.close()
        verify(folder, negative, True)
        xls, docs_xlsx, docs_xls = log_paths("Unit")
        for path in (xls, docs_xls):
            if not any(
                e.startswith(f"[equivalence] {path} ") and e.endswith(str(docs_xlsx))
                for e in negative.errors
            ):
                audit.fail("self-test", f"missed mismatch between {path} and {docs_xlsx}")
        expected = {
            "metadata",
            "summary",
            "title",
            "headers",
            "gap",
            "required",
            "duplicate",
            "description",
            "enum",
            "validation",
            "placeholder",
            "formula",
            "equivalence",
            "unknown-id",
            "citation",
            "module",
            "status",
            "coverage",
            "secret",
            "case-id",
            "result",
            "source",
            "sheet",
            "rows",
        }
        seen = {error.split("]", 1)[0][1:] for error in negative.errors}
        if seen != expected:
            audit.fail("self-test", f"unexpected validation categories {sorted(seen ^ expected)}")
        audit.counts["negative categories"] = len(seen)
        for suffix in (".xls ", ".xlsx "):
            for category in ("placeholder", "formula", "enum", "duplicate"):
                if not any(e.startswith(f"[{category}]") and suffix in e for e in negative.errors):
                    audit.fail("self-test", f"{suffix.strip()} missed {category}")
        if not skip and OFFICE.exists():
            probe = folder / "probe.xlsx"
            book = openpyxl.Workbook()
            book.active["A1"] = "=1/0"
            book.save(probe)
            book.close()
            errors = Audit()
            recalculate({probe: ("probe", {})}, errors, False)
            if not any(e.startswith("[formula]") for e in errors.errors) or errors.recalculated != 1:
                audit.fail("self-test", "Calc did not detect division by zero")
    test_conflicts(audit)
    for sample in (
        "sk-" + "a" * 30,
        "AIza" + "A" * 35,
        "ghp_" + "a" * 36,
        "AKIA" + "X" * 16,
        "Bearer " + "aaa.bbb.ccc",
        "-----BEGIN " + "RSA PRIVATE KEY-----",
    ):
        if not SECRET.search(sample):
            audit.fail("self-test", "secret pattern missed")
    audit.secrets("safe values", "a" * 40 + " " + "9" * 64 + " [REDACTED] Bearer [REDACTED]")
    audit.scan("literal N/A", "N/A")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--skip-libreoffice", action="store_true", help="Skip isolated recalculation")
    parser.add_argument("--json-out", type=Path, help="Write a JSON verification summary")
    parser.add_argument("--self-test", action="store_true", help="Use repo sources and temporary logs")
    args = parser.parse_args()
    bootstrap()
    audit = Audit()
    try:
        action = self_test if args.self_test else verify
        action(args.root.resolve(), audit, args.skip_libreoffice)
    except Exception as exc:
        audit.fail("verification", f"could not complete checks ({type(exc).__name__})")
    summary = {
        "ok": not audit.errors,
        "self_test": args.self_test,
        "counts": audit.counts,
        "scanned": audit.scanned,
        "libreoffice": audit.office,
        "recalculated": audit.recalculated,
        "errors": audit.errors,
    }
    if args.json_out:
        try:
            if (
                args.json_out.suffix.lower() in {".xlsx", ".xls", ".py", ".md"}
                or args.json_out.is_symlink()
            ):
                raise ValueError("refusing to overwrite an input")
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(
                json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
        except (OSError, ValueError) as exc:
            audit.fail("json-out", f"cannot write summary ({type(exc).__name__})")
    for error in audit.errors:
        print(error, file=sys.stderr)
    mode = "Self-test" if args.self_test else "Verification"
    print(
        f"{mode} {'FAIL' if audit.errors else 'PASS'} ({len(audit.errors)} errors), "
        f"{audit.scanned} files scanned, {audit.recalculated} recalculated ({audit.office})"
    )
    print(json.dumps(audit.counts, ensure_ascii=False))
    return int(bool(audit.errors))


if __name__ == "__main__":
    sys.exit(main())
