"""Static source inspection for function selection, not a security sandbox."""

import ast
from dataclasses import dataclass

from app.core.srs_contracts import MAX_TARGET_FUNCTIONS, PYTHON_SOURCE_MAX_BYTES

ALLOWED_IMPORTS = frozenset({"math", "cmath", "decimal", "fractions", "itertools", "statistics"})
UNSUPPORTED_CALLS = frozenset({
    "eval", "exec", "compile", "open", "__import__", "input", "breakpoint",
    "globals", "locals", "vars", "getattr", "setattr", "delattr", "memoryview",
    "exit", "quit", "help", "print",
})
# Also check references, including aliases of capabilities exposed by standard modules.
_UNSUPPORTED_ATTRIBUTES = UNSUPPORTED_CALLS | {
    "read_text", "read_bytes", "write_text", "write_bytes", "unlink", "mkdir", "makedirs",
    "rmdir", "rename", "touch", "chmod", "chown", "symlink_to", "hardlink_to",
    "glob", "rglob", "iterdir", "listdir", "scandir", "walk", "chdir", "getcwd", "environ",
    "system", "popen", "remove", "run", "Popen", "call", "check_call", "check_output",
    "rmtree", "move", "copyfile", "socket", "connect", "send", "recv", "urlopen",
    "read", "write", "readline", "writelines", "load_module", "import_module",
    "random", "randint", "randrange", "choice", "shuffle", "time", "now", "today",
    "sys", "os", "builtins", "subprocess", "importlib", "urandom", "secrets",
    "f_globals", "f_builtins", "f_locals", "gi_frame", "tb_frame", "cr_frame",
}


class SourcePolicyError(ValueError):
    pass


class SourceSyntaxError(SourcePolicyError):
    pass


class SourceUnsupportedError(SourcePolicyError):
    pass


class SourceInputError(SourcePolicyError):
    pass


@dataclass(frozen=True)
class FunctionSummary:
    name: str
    line: int
    signature: str = "()"


def _check_policy(tree: ast.Module) -> None:
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Import, ast.ImportFrom)):
            continue
        if (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)):
            continue
        raise SourceUnsupportedError(f"Top-level behavior is unsupported at line {node.lineno}")

    replacements = {
        call.func for call in ast.walk(tree)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
        and call.func.attr == "replace" and len(call.args) in (2, 3)
    }
    for item in ast.walk(tree):
        if isinstance(item, ast.AsyncFunctionDef):
            raise SourceUnsupportedError(f"Async functions are unsupported at line {item.lineno}")
        if isinstance(item, (ast.FunctionDef, ast.ClassDef)) and item.decorator_list:
            raise SourceUnsupportedError(f"Decorators are unsupported at line {item.lineno}")
        if isinstance(item, ast.Import):
            for alias in item.names:
                if alias.name not in ALLOWED_IMPORTS:
                    raise SourceUnsupportedError(
                        f"Unsupported import '{alias.name}' at line {item.lineno}"
                    )
        elif isinstance(item, ast.ImportFrom):
            if any(alias.name == "*" for alias in item.names):
                raise SourceUnsupportedError(f"Wildcard import is unsupported at line {item.lineno}")
            if item.level or item.module not in ALLOWED_IMPORTS:
                raise SourceUnsupportedError(f"Unsupported import '{item.module}' at line {item.lineno}")
            if any(a.name.startswith("_") or a.name in _UNSUPPORTED_ATTRIBUTES for a in item.names):
                raise SourceUnsupportedError(f"Unsupported import at line {item.lineno}")
        elif isinstance(item, ast.Name) and isinstance(item.ctx, ast.Load):
            if item.id in UNSUPPORTED_CALLS or item.id.startswith("__"):
                raise SourceUnsupportedError(f"Unsupported call '{item.id}' at line {item.lineno}")
        elif isinstance(item, ast.Attribute):
            if (item.attr.startswith("_") or item.attr in _UNSUPPORTED_ATTRIBUTES
                    or (item.attr == "replace" and item not in replacements)):
                raise SourceUnsupportedError(
                    f"Unsupported attribute '{item.attr}' at line {item.lineno}"
                )
        elif isinstance(item, (ast.Global, ast.Nonlocal, ast.Yield, ast.YieldFrom,
                               ast.Await, ast.AsyncFor, ast.AsyncWith, ast.ClassDef)):
            raise SourceUnsupportedError(f"Unsupported behavior at line {item.lineno}")
        elif isinstance(item, ast.comprehension) and item.is_async:
            raise SourceUnsupportedError("Async comprehensions are unsupported")


def inspect_python(code: str) -> list[FunctionSummary]:
    try:
        if len(code.encode("utf-8")) > PYTHON_SOURCE_MAX_BYTES:
            raise SourceInputError(f"Source exceeds {PYTHON_SOURCE_MAX_BYTES} bytes")
        tree = ast.parse(code)
        _check_policy(tree)
        # Compilation catches errors such as duplicate parameter names. Never execute it.
        compile(tree, "<source>", "exec")
        functions: list[FunctionSummary] = []
        names: set[str] = set()
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            if len(node.name) > 128:
                raise SourceInputError(f"Function name exceeds 128 characters at line {node.lineno}")
            if node.name in names:
                raise SourceInputError(f"Duplicate function name at line {node.lineno}")
            if len(names) >= MAX_TARGET_FUNCTIONS:
                raise SourceInputError(f"Select at most {MAX_TARGET_FUNCTIONS} functions")
            names.add(node.name)
            signature = f"{node.name}({ast.unparse(node.args)})"
            if node.returns is not None:
                signature += f" -> {ast.unparse(node.returns)}"
            functions.append(FunctionSummary(node.name, node.lineno, signature))
    except SyntaxError as exc:
        raise SourceSyntaxError(f"Invalid Python syntax at line {exc.lineno}: {exc.msg}") from exc
    except UnicodeError as exc:
        raise SourceInputError("Source must be UTF-8") from exc
    except (RecursionError, OverflowError) as exc:
        raise SourceInputError("Source is too complex to inspect") from exc
    if not functions:
        raise SourceInputError("No selectable functions found")
    return functions
