import pytest

from app.core.srs_contracts import MAX_TARGET_FUNCTIONS
from app.modules.sources.policy import (
    FunctionSummary,
    SourceInputError,
    SourcePolicyError,
    SourceSyntaxError,
    SourceUnsupportedError,
    inspect_python,
)


def test_discovers_top_level_functions_without_running_code():
    result = inspect_python("import math\n\ndef area(r):\n    return math.pi * r * r\n")
    assert [(item.name, item.line) for item in result] == [("area", 3)]


@pytest.mark.parametrize(
    "code,reason",
    [
        ("def broken(:\n", "syntax"),
        ("import os\ndef f(): pass\n", "Unsupported import"),
        ("from math import *\ndef f(): pass\n", "Wildcard import"),
        ("def f():\n    return eval('1')\n", "Unsupported call"),
        ("@decorator\ndef f(): pass\n", "Decorators"),
        ("async def f(): pass\n", "Async"),
        ("def f():\n    async def helper(): pass\n", "Async"),
        ("def f():\n    @decorate\n    def helper(): pass\n", "Decorators"),
        ("print('side effect')\ndef f(): pass\n", "Top-level"),
        ("import math\n", "No selectable functions"),
    ],
)
def test_rejects_unsupported_source_with_reason(code, reason):
    with pytest.raises(SourcePolicyError, match=reason):
        inspect_python(code)


def test_compilation_and_signature_without_execution():
    assert FunctionSummary("f", 1).signature == "()"
    summary, = inspect_python("def f(a: int, b: int = 0) -> int: return a + b")
    assert summary.signature == "f(a: int, b: int=0) -> int"
    with pytest.raises(SourceSyntaxError, match="line 1"):
        inspect_python("def f(a, a): return a")


def test_only_distinct_top_level_functions_are_selectable():
    code = "".join(f"def f{i}(): pass\n" for i in range(MAX_TARGET_FUNCTIONS))
    assert len(inspect_python(code)) == 500
    with pytest.raises(SourceInputError, match="500"):
        inspect_python(code + "def extra(): pass")
    with pytest.raises(SourceInputError, match="Duplicate"):
        inspect_python("def f(): pass\ndef f(x): pass")
    with pytest.raises(SourceInputError, match="No selectable"):
        inspect_python("  ")


@pytest.mark.parametrize("module", [
    "socket", "http", "urllib", "requests", "httpx", "subprocess", "os", "sys", "shutil",
    "pathlib", "tempfile", "glob", "io", "pickle", "marshal", "shelve", "sqlite3", "ctypes",
    "cffi", "multiprocessing", "threading", "concurrent", "asyncio", "signal", "importlib",
    "builtins", "random", "time", "datetime", "uuid", "secrets",
])
def test_non_pure_imports_even_in_nested_functions(module):
    code = f"def f():\n    def nested():\n        import {module} as alias\n    return nested"
    with pytest.raises(SourceUnsupportedError):
        inspect_python(code)


@pytest.mark.parametrize("builtin", [
    "eval", "exec", "compile", "__import__", "open", "input", "breakpoint", "globals",
    "locals", "vars", "getattr", "setattr", "delattr", "memoryview", "exit", "quit",
    "help", "print", "__builtins__",
])
def test_prohibited_builtin_aliases(builtin):
    with pytest.raises(SourceUnsupportedError):
        inspect_python(f"def f():\n    fn = {builtin}\n    return fn")


@pytest.mark.parametrize("attribute", [
    "write_text", "write_bytes", "unlink", "mkdir", "rmdir", "rename", "replace", "touch",
    "chmod", "open", "system", "popen", "remove", "run", "Popen", "rmtree", "socket",
    "__subclasses__", "__globals__", "__builtins__", "__code__", "__closure__", "__import__",
    "__loader__", "__spec__",
])
def test_prohibited_attribute_references(attribute):
    with pytest.raises(SourceUnsupportedError):
        inspect_python(f"def f(x): return x.{attribute}")


@pytest.mark.parametrize("code", [
    "def f(x=open): pass", "def f(*, x=eval): pass", "def f(x: exec): pass",
    "def f() -> globals(): pass", "def f(): return lambda: open",
    "def f(): return [open for x in []]", "def f(): return {x: eval for x in []}",
    "def f(): return {print(x) for x in []}", "def f(): return (x for x in [] if input())",
    "def f():\n    global state\n    state = 1",
    "def f():\n    x = 1\n    def g():\n        nonlocal x\n        x = 2",
    "def f():\n    class C:\n        fn = open", "def f(): yield from []",
    "def f(): return [x async for x in a]", "def f(): return await x",
    "from statistics import random as alias\ndef f(): return alias()",
    "import statistics\ndef f(): return statistics.random()",
])
def test_unsafe_nested_expressions_and_state(code):
    with pytest.raises(SourceUnsupportedError):
        inspect_python(code)
