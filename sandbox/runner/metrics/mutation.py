"""Deterministic, single-site AST mutation with a shared suite deadline."""

import ast
import copy
import itertools
import time

_VERSION = "mutmut/3.3.1+tql-ast-1.0"
_SWAP = {
    ast.Add: ast.Sub,
    ast.Sub: ast.Add,
    ast.Mult: ast.FloorDiv,
    ast.FloorDiv: ast.Mult,
    ast.Div: ast.Mult,
    ast.Mod: ast.Mult,
    ast.Pow: ast.Mult,
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.And: ast.Or,
    ast.Or: ast.And,
    ast.USub: ast.UAdd,
    ast.UAdd: ast.USub,
}


def _alternatives(node):
    if isinstance(node, ast.Compare):
        for index, op in enumerate(node.ops):
            changed = copy.copy(node)
            changed.ops = node.ops.copy()
            changed.ops[index] = _SWAP[type(op)]()
            yield "ROR", changed
    elif isinstance(node, (ast.BinOp, ast.AugAssign, ast.BoolOp, ast.UnaryOp)):
        if isinstance(node.op, ast.Not):
            yield "UOI", copy.copy(node.operand)
        elif type(node.op) in _SWAP:
            changed = copy.copy(node)
            changed.op = _SWAP[type(node.op)]()
            if isinstance(node, ast.BoolOp):
                if len(node.values) > 2:
                    rest = ast.BoolOp(op=node.op, values=node.values[1:])
                    changed.values = [node.values[0], rest]
                yield "LCR", changed
            elif isinstance(node, ast.UnaryOp):
                yield "UOI", changed
            else:
                yield "AOR", changed
    elif isinstance(node, ast.Constant):
        if type(node.value) is bool:
            yield "UOI", ast.Constant(value=not node.value)
        elif type(node.value) in (int, float) and node.value + 1 != node.value:
            yield "UOI", ast.Constant(value=node.value + 1)
    elif isinstance(node, (ast.If, ast.While, ast.IfExp)):
        changed = copy.copy(node)
        changed.test = ast.UnaryOp(op=ast.Not(), operand=node.test)
        yield "UOI", changed


def _sites(parent):
    for field, value in ast.iter_fields(parent):
        children = value if isinstance(value, list) else [value]
        for index, node in enumerate(children):
            if isinstance(node, ast.AST):
                yield parent, field, index, node
                yield from _sites(node)


def _mutants(source):
    tree = ast.parse(source, filename="target.py")
    # Spend a limited budget on operators before numeric and boolean literals.
    for literals in (False, True):
        for parent, field, index, node in _sites(tree):
            if isinstance(node, ast.Constant) != literals:
                continue
            for operator, changed in _alternatives(node):
                changed = ast.copy_location(changed, node)
                value = getattr(parent, field)
                if isinstance(value, list):
                    replacement = value.copy()
                    replacement[index] = changed
                else:
                    replacement = changed
                setattr(parent, field, replacement)
                try:
                    mutated = ast.unparse(tree).encode()
                finally:
                    setattr(parent, field, value)
                yield (
                    mutated,
                    {
                        "operator": operator,
                        "line": node.lineno,
                        "original": ast.unparse(node)[:512],
                        "mutated": ast.unparse(changed)[:512],
                    },
                )


def _suite(source, ticket, baseline_passed, deadline, run):
    report = {
        "verified": True,
        "runner_status": "COMPLETED",
        "baseline_passed": baseline_passed,
        "tool_version": _VERSION,
        "mutants": [],
    }
    if not baseline_passed or not ticket["max_mutants"]:
        return report
    try:
        candidates = itertools.islice(_mutants(source), ticket["max_mutants"])
        for index, (mutated, record) in enumerate(candidates, 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                report["runner_status"] = "TIMEOUT"
                break
            status, killed_by = "ERROR", None
            try:
                code, outcomes = run(mutated, min(remaining, ticket["per_mutant_timeout_seconds"]))
                if code == 0:
                    status = "SURVIVED"
                elif code == 1:
                    killed_by = next(k for k, v in outcomes.items() if v in ("failed", "error"))
                    status = "KILLED"
            except TimeoutError:
                status = "TIMEOUT"
            except (OSError, ValueError, TypeError, KeyError, RecursionError):
                status = "ERROR"
            report["mutants"].append(
                {
                    **record,
                    "id": f"MUT-{index:02d}",
                    "status": status,
                    "killed_by": killed_by,
                }
            )
            if time.monotonic() >= deadline:
                report["runner_status"] = "TIMEOUT"
                break
    except (SyntaxError, ValueError, OverflowError, RecursionError):
        report["runner_status"] = "FAILED"
    return report
