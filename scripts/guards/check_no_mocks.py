#!/usr/bin/env python3
"""Guard: no mocks, no monkeypatching, no fakes (03-test-strategy.md §4, #100). LOCKED.

Fails (exit 1) on, with `path:line: reason` per finding:

- an import of unittest.mock, mock, pytest_mock, responses, respx, vcr, httpretty, pytest_httpx,
  freezegun or time_machine (or a submodule) anywhere in src/ or tests/;
- in tests/: importlib.import_module(...) or __import__(...) whose argument is not a string
  literal, or a literal naming a banned module or containing "mock" (RT-GUARD-01);
- in tests/: the `monkeypatch` or `mocker` fixture (as a parameter, or by getfixturevalue);
- in src/: a class named Fake*, Stub* or Dummy*;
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
)
BANNED_FIXTURES = ("monkeypatch", "mocker")
FAKE_CLASS = re.compile(r"^(Fake|Stub|Dummy)")
ALLOWED_SEAMS = re.compile(r"^STD_TEST_(CRASH|SOURCE_URL)_[A-Z0-9_]+$")


def banned(module: str) -> bool:
    return any(module == b or module.startswith(b + ".") for b in BANNED)


def root_dir(arg: str | None) -> Path:
    if arg:
        return Path(arg).resolve()
    out = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return Path(out.stdout.strip() or ".").resolve()


def check_file(path: Path, rel: str, in_tests: bool, in_src: bool) -> list[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
    except SyntaxError as e:
        return [f"{rel}:{e.lineno}: cannot parse ({e.msg})"]
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if banned(alias.name):
                    out.append(f"{rel}:{node.lineno}: imports banned module {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            if banned(node.module):
                out.append(f"{rel}:{node.lineno}: imports from banned module {node.module}")
            for alias in node.names:
                if banned(f"{node.module}.{alias.name}"):
                    out.append(
                        f"{rel}:{node.lineno}: imports banned module {node.module}.{alias.name}"
                    )
        elif isinstance(node, ast.Call) and in_tests:
            out += dynamic_import(node, rel)
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "getfixturevalue"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and node.args[0].value in BANNED_FIXTURES
            ):
                out.append(f"{rel}:{node.lineno}: uses the {node.args[0].value} fixture")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and in_tests:
            a = node.args
            for arg in a.posonlyargs + a.args + a.kwonlyargs:
                if arg.arg in BANNED_FIXTURES:
                    out.append(f"{rel}:{node.lineno}: uses the {arg.arg} fixture in {node.name}")
        elif isinstance(node, ast.ClassDef) and in_src and FAKE_CLASS.match(node.name):
            out.append(f"{rel}:{node.lineno}: class {node.name} is a fake (Fake*/Stub*/Dummy*)")
        elif (
            isinstance(node, ast.Constant)
            and in_src
            and isinstance(node.value, str)
            and node.value.startswith("STD_TEST_")
            and not ALLOWED_SEAMS.match(node.value)
        ):
            out.append(
                f"{rel}:{node.lineno}: test seam {node.value} is not an allowed seam "
                "(STD_TEST_CRASH_*, STD_TEST_SOURCE_URL_*)"
            )
    return out


def dynamic_import(node: ast.Call, rel: str) -> list[str]:
    f = node.func
    is_import_module = isinstance(f, ast.Attribute) and f.attr == "import_module"
    is_dunder = isinstance(f, ast.Name) and f.id == "__import__"
    if not (is_import_module or is_dunder):
        return []
    if not node.args:
        return [f"{rel}:{node.lineno}: dynamic import without a literal module name"]
    arg = node.args[0]
    if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
        return [f"{rel}:{node.lineno}: dynamic import with a non-literal module name"]
    if banned(arg.value) or "mock" in arg.value.lower():
        return [f"{rel}:{node.lineno}: dynamic import of banned module {arg.value}"]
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
