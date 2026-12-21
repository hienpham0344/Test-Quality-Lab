"""Collect target-only coverage and validate the report before signing."""

import json


def _report(cov, directory):
    target = directory / "target.py"
    output = directory / "coverage.json"
    # An unimported target still has executable statements and branch arcs.
    cov.get_data().add_arcs({str(target): []})
    cov.json_report(morfs=[str(target)], outfile=str(output))
    with output.open("rb") as stream:
        report = json.loads(stream.read(8 * 1024 * 1024))
    (entry,) = report["files"].values()
    # coverage.py can trace non-statement lines (e.g. excluded decorators).
    statements = set(cov.analysis2(str(target))[1])
    entry["executed_lines"] = sorted(statements.intersection(entry["executed_lines"]))
    return {
        key: entry[key]
        for key in (
            "summary",
            "executed_lines",
            "missing_lines",
            "excluded_lines",
            "executed_branches",
            "missing_branches",
        )
    }


def _normalized(entry, version, line_count):
    summary = entry["summary"]
    counts = {}
    for key in ("num_statements", "covered_lines", "num_branches", "covered_branches"):
        count = summary[key]
        if type(count) is not int or count < 0:
            raise ValueError("invalid coverage count")
        counts[key] = count
    lines = {}
    for key in ("executed_lines", "missing_lines", "excluded_lines"):
        items = entry[key]
        if (
            not isinstance(items, list)
            or len(items) > 100_000
            or any(type(n) is not int or not 1 <= n <= line_count for n in items)
            or sorted(set(items)) != items
        ):
            raise ValueError("invalid line coverage")
        lines[key] = items
    executed, missing = set(lines["executed_lines"]), set(lines["missing_lines"])
    if (
        len(executed) != counts["covered_lines"]
        or len(executed | missing) != counts["num_statements"]
        or executed & missing
        or (executed | missing).intersection(lines["excluded_lines"])
    ):
        raise ValueError("inconsistent statement totals")
    for key in ("executed_branches", "missing_branches"):
        arcs = entry[key]
        if not isinstance(arcs, list) or len(arcs) > 100_000:
            raise ValueError("invalid branch coverage")
        for arc in arcs:
            if not isinstance(arc, list) or len(arc) != 2 or any(type(n) is not int for n in arc):
                raise ValueError("invalid branch arc")
        lines[key] = arcs
    if counts["num_branches"] - counts["covered_branches"] != len(lines["missing_branches"]):
        raise ValueError("inconsistent branch totals")
    counts["missing_lines"] = len(missing)
    counts["missing_branches"] = len(lines["missing_branches"])
    counts["excluded_lines"] = len(lines["excluded_lines"])
    return {
        "meta": {"version": version, "branch_coverage": True},
        "files": {"target.py": {**lines, "summary": counts}},
        "totals": counts,
    }
