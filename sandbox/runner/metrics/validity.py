"""Cross-check collection and pytest reports against the JUnit consumed by the API."""

import math
import xml.etree.ElementTree as _ET


class _Collector:
    def __init__(self):
        self.nodeids = []
        self.outcomes = {}

    def pytest_collection_finish(self, session):
        self.nodeids = [item.nodeid for item in session.items]

    def pytest_runtest_logreport(self, report):
        if report.failed:
            outcome = "failed" if report.when == "call" else "error"
        elif report.skipped:
            outcome = "skipped"
        elif report.when == "call":
            outcome = "passed"
        else:
            return
        self.outcomes[report.nodeid] = outcome


def _empty_suite(errors=0):
    return (
        f'<testsuite tests="0" errors="{errors}" failures="0" skipped="0" time="0.000"></testsuite>'
    )


def _validate_suite(phase):
    code = phase["exit_code"]
    if code in (2, 5):
        if phase["outcomes"] or (code == 5 and phase["nodeids"]):
            raise ValueError("collection status contradicts pytest reports")
        return _empty_suite(int(code == 2)), [], {}
    ids, outcomes, xml = phase["nodeids"], phase["outcomes"], phase["junit"]
    if (
        code not in (0, 1)
        or not isinstance(ids, list)
        or not 0 < len(ids) <= 5000
        or not all(isinstance(i, str) and i.startswith("test_generated.py::") for i in ids)
        or not isinstance(outcomes, dict)
        or len(outcomes) != len(ids)
        or set(outcomes) != set(ids)
        or not isinstance(xml, str)
        or len(xml.encode()) > 2 * 1024 * 1024
        or "<!DOCTYPE" in xml.upper()
        or "<!ENTITY" in xml.upper()
        or "<<<TQL-" in xml
    ):
        raise ValueError("invalid pytest results")
    try:
        root = _ET.fromstring(xml)
    except _ET.ParseError as exc:
        raise ValueError("malformed JUnit") from exc
    cases = list(root.iter("testcase"))
    if root.tag not in {"testsuite", "testsuites"} or len(cases) != len(ids):
        raise ValueError("JUnit count mismatch")
    for case, nodeid in zip(cases, ids, strict=True):
        path, bracket, params = nodeid.partition("[")
        parts = path.removeprefix("test_generated.py").split("::")
        classname = ".".join(["test_generated", *parts[1:-1]])
        if case.get("classname") != classname or case.get("name") != parts[-1] + bracket + params:
            raise ValueError("JUnit node mismatch")
        duration = float(case.get("time", "0"))
        if not math.isfinite(duration) or not 0 <= duration <= 60:
            raise ValueError("invalid test duration")
        statuses = [
            status
            for tag, status in (("failure", "failed"), ("error", "error"), ("skipped", "skipped"))
            if case.find(tag) is not None
        ]
        if len(statuses) > 1 or outcomes[nodeid] != (statuses[0] if statuses else "passed"):
            raise ValueError("JUnit outcome mismatch")
    if bool(code) != any(val in ("failed", "error") for val in outcomes.values()):
        raise ValueError("pytest exit code mismatch")
    return xml, ids, outcomes
