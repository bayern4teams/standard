#!/usr/bin/env python3
"""Guard: no mocks, no monkeypatching, no fakes (03-test-strategy.md §4, #100). LOCKED.

Fails (exit 1) on, with `path:line: reason` per finding:

- an import of unittest.mock, mock, pytest_mock, responses, respx, vcr, httpretty, pytest_httpx,
  freezegun or time_machine (or a submodule) anywhere in src/ or tests/;
- in tests/: a dynamic import (import_module, __import__ in any spelling such as
  builtins.__import__, or pkgutil.resolve_name) whose module argument is not a string literal, or
  with any string argument (module or fromlist) naming a banned module or containing "mock"
  (RT-GUARD-01, RT-OWN-01);
- in tests/: exec or eval of a non-literal string; a literal string is checked like a file;
- in tests/: the `monkeypatch` or `mocker` fixture (as a parameter, or by getfixturevalue with a
  banned or non-literal name), or pytest's MonkeyPatch class by any spelling;
- in src/: a class named Fake*, Stub* or Dummy*, by a class statement, type() or new_class();
- in src/: an environment-variable name starting with STD_TEST_ that is not an allowed test seam.
  Allowed seams: STD_TEST_CRASH_* (P0-S05 T03, P1-S09 T03) and STD_TEST_SOURCE_URL_* (P3-S01 T02).

Usage: check_no_mocks.py [--root DIR]   (default: the git top level of the current directory)
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from pathlib import Path

BANNED = (
    "unittest.mock",
    "mock",
    "pytest_mock",
    "responses",
    "respx",
    "vcr",
    "httpretty",
    "pytest_httpx",
    "freezegun",
    "time_machine",
    "_pytest.monkeypatch",
)
BANNED_FIXTURES = ("monkeypatch", "mocker")
FAKE_CLASS = re.compile(r"^(Fake|Stub|Dummy)")
ALLOWED_SEAMS = re.compile(r"^STD_TEST_(CRASH|SOURCE_URL)_[A-Z0-9_]+$")
DYNAMIC_IMPORTS = {"import_module", "__import__", "resolve_name"}
EXEC = {"exec", "eval"}


def banned(module: str) -> bool:
    return any(module == b or module.startswith(b + ".") for b in BANNED)


def root_dir(arg: str | None) -> Path:
    if arg:
        return Path(arg).resolve()
    out = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return Path(out.stdout.strip() or ".").resolve()


def literal(node: ast.AST | None) -> str | None:
    """The value of a string literal, else None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def call_name(node: ast.Call) -> str | None:
    f = node.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None


def check_file(path: Path, rel: str, in_tests: bool, in_src: bool) -> list[str]:
    return check_source(path.read_text(encoding="utf-8"), rel, in_tests, in_src)


def check_source(
    text: str, rel: str, in_tests: bool, in_src: bool, at: int | None = None
) -> list[str]:
    """Findings of one module. `at`: the line of the exec/eval whose literal `text` is."""
    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError as e:
        return [f"{rel}:{at or e.lineno}: cannot parse ({e.msg})"]
    out: list[str] = []
    for node in ast.walk(tree):
        line = at if at is not None else int(getattr(node, "lineno", 0))
        if isinstance(node, ast.Import):
            for alias in node.names:
                if banned(alias.name):
                    out.append(f"{rel}:{line}: imports banned module {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            if banned(node.module):
                out.append(f"{rel}:{line}: imports from banned module {node.module}")
            for alias in node.names:
                if banned(f"{node.module}.{alias.name}"):
                    out.append(f"{rel}:{line}: imports banned module {node.module}.{alias.name}")
        elif isinstance(node, ast.Call) and in_tests:
            out += dynamic_call(node, rel, line, in_src)
        elif isinstance(node, ast.Call) and in_src and call_name(node) in ("type", "new_class"):
            name = literal(node.args[0]) if node.args else None
            if name and FAKE_CLASS.match(name):
                out.append(f"{rel}:{line}: class {name} is a fake (Fake*/Stub*/Dummy*)")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and in_tests:
            a = node.args
            for arg in a.posonlyargs + a.args + a.kwonlyargs:
                if arg.arg in BANNED_FIXTURES:
                    out.append(f"{rel}:{line}: uses the {arg.arg} fixture in {node.name}")
        elif in_tests and "MonkeyPatch" in (
            getattr(node, "id", None),
            getattr(node, "attr", None),
            getattr(node, "name", None) if isinstance(node, ast.alias) else None,
        ):
            out.append(f"{rel}:{line}: uses pytest's MonkeyPatch")
        elif isinstance(node, ast.ClassDef) and in_src and FAKE_CLASS.match(node.name):
            out.append(f"{rel}:{line}: class {node.name} is a fake (Fake*/Stub*/Dummy*)")
        elif (
            isinstance(node, ast.Constant)
            and in_src
            and isinstance(node.value, str)
            and node.value.startswith("STD_TEST_")
            and not ALLOWED_SEAMS.match(node.value)
        ):
            out.append(
                f"{rel}:{line}: test seam {node.value} is not an allowed seam "
                "(STD_TEST_CRASH_*, STD_TEST_SOURCE_URL_*)"
            )
    return out


def dynamic_call(node: ast.Call, rel: str, line: int, in_src: bool) -> list[str]:
    """Dynamic imports, fixtures by name and exec/eval in tests/ (RT-GUARD-01, RT-OWN-01)."""
    name = call_name(node)
    arg = literal(node.args[0]) if node.args else None
    f = node.func
    if name in DYNAMIC_IMPORTS:
        if arg is None:
            return [f"{rel}:{line}: dynamic import with a non-literal module name"]
        for text in filter(None, map(literal, ast.walk(node))):
            if banned(text.split(":")[0]) or "mock" in text.lower():
                return [f"{rel}:{line}: dynamic import of banned module {text}"]
    elif name == "getfixturevalue":
        if arg is None:
            return [f"{rel}:{line}: getfixturevalue with a non-literal fixture name"]
        if arg in BANNED_FIXTURES:
            return [f"{rel}:{line}: uses the {arg} fixture"]
    elif name in EXEC and (
        isinstance(f, ast.Name)
        or (
            isinstance(f, ast.Attribute)
            and isinstance(f.value, ast.Name)
            and f.value.id == "builtins"
        )
    ):
        if arg is None:
            return [f"{rel}:{line}: {name} of a non-literal string"]
        return check_source(arg, rel, True, in_src, at=line)
    return []


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root")
    root = root_dir(ap.parse_args().root)
    findings: list[str] = []
    for top in ("src", "tests"):
        base = root / top
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            rel = path.relative_to(root).as_posix()
            findings += check_file(path, rel, in_tests=top == "tests", in_src=top == "src")
    if findings:
        print("check_no_mocks: FAIL (03 §4: real services only, no mocks or fakes)")
        print("\n".join(findings))
        print("Fix: test against the real container or service through tests/support fixtures.")
        return 1
    print("check_no_mocks: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
