#!/usr/bin/env python3
"""Guard: every contract and acceptance test checks a real outcome (03 §4, AGENTS.md L4). LOCKED.

In tests/contract/ and tests/acceptance/, fails (exit 1, `path:line: reason`) on:

- a test function (name test_*) without an `assert` or a `pytest.raises` in its body;
- `assert True`, `assert <constant>`, or an assert whose expression contains `or True`;
- a `try:` with an `except` whose body is only `pass`;
- a hand-written pytest.skip, pytest.mark.skip, pytest.mark.skipif, pytest.xfail,
  pytest.mark.xfail or pytest.importorskip (pending steps get their xfail from tests/conftest.py).

Usage: check_test_quality.py [--root DIR]   (default: the git top level of the current directory)
"""

from __future__ import annotations

import argparse
import ast
import subprocess
import sys
from pathlib import Path

DIRS = ("tests/contract", "tests/acceptance")
SKIPPERS = {"skip", "skipif", "xfail", "importorskip"}


def has_or_true(node: ast.AST) -> bool:
    return any(
        isinstance(n, ast.BoolOp)
        and isinstance(n.op, ast.Or)
        and any(isinstance(v, ast.Constant) and v.value is True for v in n.values)
        for n in ast.walk(node)
    )


def is_raises(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "raises"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "pytest"
    )


def is_pytest_attr(node: ast.Attribute) -> bool:
    v = node.value
    if isinstance(v, ast.Name) and v.id == "pytest":
        return True
    return (
        isinstance(v, ast.Attribute)
        and v.attr == "mark"
        and isinstance(v.value, ast.Name)
        and v.value.id == "pytest"
    )


def check_file(path: Path, rel: str) -> list[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
    except SyntaxError as e:
        return [f"{rel}:{e.lineno}: cannot parse ({e.msg})"]
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
            "test"
        ):
            body = [n for stmt in node.body for n in ast.walk(stmt)]
            if not any(isinstance(n, ast.Assert) or is_raises(n) for n in body):
                out.append(f"{rel}:{node.lineno}: test {node.name} has no assert or pytest.raises")
        elif isinstance(node, ast.Assert):
            if isinstance(node.test, ast.Constant):
                out.append(f"{rel}:{node.lineno}: assert of a constant ({node.test.value!r})")
            elif has_or_true(node.test):
                out.append(f"{rel}:{node.lineno}: assert expression contains `or True`")
        elif isinstance(node, ast.Try):
            for h in node.handlers:
                if all(isinstance(s, ast.Pass) for s in h.body):
                    out.append(f"{rel}:{h.lineno}: except body is only `pass`")
        elif isinstance(node, ast.Attribute) and node.attr in SKIPPERS and is_pytest_attr(node):
            out.append(
                f"{rel}:{node.lineno}: hand-written {node.attr} (pending steps are marked "
                "by tests/conftest.py; a real exception needs the owner, C5)"
            )
    return out


def root_dir(arg: str | None) -> Path:
    if arg:
        return Path(arg).resolve()
    out = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return Path(out.stdout.strip() or ".").resolve()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root")
    root = root_dir(ap.parse_args().root)
    findings: list[str] = []
    for d in DIRS:
        base = root / d
        for path in sorted(base.rglob("*.py")) if base.is_dir() else []:
            findings += check_file(path, path.relative_to(root).as_posix())
    if findings:
        print("check_test_quality: FAIL (AGENTS.md L4: every test checks a real outcome)")
        print("\n".join(findings))
        print(
            "Fix: assert the real outcome; never skip, xfail or swallow errors in a contract test."
        )
        return 1
    print("check_test_quality: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
