"""Static syntax validation only. Never load or execute generated modules."""

import ast


def parse_artifact(code: str) -> ast.Module:
    tree = ast.parse(code, filename="<artifact>")
    compile(tree, "<artifact>", "exec", dont_inherit=True)
    return tree
