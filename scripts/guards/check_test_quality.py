#!/usr/bin/env python3
"""Guard: every contract and acceptance test checks a real outcome (03 §4, AGENTS.md L4). LOCKED.

In tests/contract/ and tests/acceptance/, fails (exit 1, `path:line: reason`) on:

- a test function (name test_*) without an `assert` or a `pytest.raises` in its body; an assert in
  a nested def counts only when the test calls that def;
- `assert True`, `assert <constant>`, an assert of a tuple, list, set or dict display (a non-empty
  one is always true), an assert comparing two constants, or an assert whose expression contains
  `or <true constant>` (`or True`, `or 1`, ...);
- a `try:` with an `except` whose body does nothing (only `pass`, `...` or a string);
- contextlib.suppress; a pytest.raises(Exception, BaseException or AssertionError) whose block
  contains an assert (it swallows the assert's failure);
- a hand-written pytest.skip, pytest.mark.skip, pytest.mark.skipif, pytest.xfail,
  pytest.mark.xfail, pytest.importorskip or unittest skip, by any alias or getattr
  (check_skips.py::skip_name); pending steps get their xfail from tests/conftest.py.

RT-OWN-03 and RT-OWN-10 named the forms beyond 03 §4's list.
Usage: check_test_quality.py [--root DIR]   (default: the git top level of the current directory)
"""

from __future__ import annotations

import argparse
import ast
import subprocess
import sys
from pathlib import Path

from check_skips import aliases, dotted, skip_name

DIRS = ("tests/contract", "tests/acceptance")
BROAD = {"Exception", "BaseException", "AssertionError"}
NESTED = (ast.FunctionDef, ast.AsyncFunctionDef)


def has_or_true(node: ast.AST) -> bool:
    return any(
        isinstance(n, ast.BoolOp)
        and isinstance(n.op, ast.Or)
        and any(isinstance(v, ast.Constant) and bool(v.value) for v in n.values)
        for n in ast.walk(node)
    )


def is_raises(node: ast.AST, names: dict[str, str]) -> bool:
    return isinstance(node, ast.Call) and dotted(node.func, names) == "pytest.raises"


def checks(fn: ast.FunctionDef | ast.AsyncFunctionDef, names: dict[str, str]) -> bool:
    """fn asserts or uses pytest.raises; a nested def counts only when fn calls it."""
    own: list[ast.AST] = []
    nested: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    stack: list[ast.AST] = list(fn.body)
    while stack:
        n = stack.pop()
        if isinstance(n, NESTED):
            nested[n.name] = n
        elif not isinstance(n, (ast.ClassDef, ast.Lambda)):
            own.append(n)
            stack.extend(ast.iter_child_nodes(n))
    if any(isinstance(n, ast.Assert) or is_raises(n, names) for n in own):
        return True
    called = {n.func.id for n in own if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    return any(checks(nested[name], names) for name in called & nested.keys())


def broad_raises(item: ast.withitem, body: list[ast.stmt], names: dict[str, str]) -> bool:
    call = item.context_expr
    if not (is_raises(call, names) and isinstance(call, ast.Call) and call.args):
        return False
    first = call.args[0]
    kinds = first.elts if isinstance(first, ast.Tuple) else [first]
    broad = any(dotted(k, names) in BROAD for k in kinds)
    return broad and any(isinstance(n, ast.Assert) for stmt in body for n in ast.walk(stmt))


def does_nothing(stmt: ast.stmt) -> bool:
    return isinstance(stmt, ast.Pass) or (
        isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)
    )


def check_file(path: Path, rel: str) -> list[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
    except SyntaxError as e:
        return [f"{rel}:{e.lineno}: cannot parse ({e.msg})"]
    names = aliases(tree)
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, NESTED) and node.name.startswith("test"):
            if not checks(node, names):
                out.append(f"{rel}:{node.lineno}: test {node.name} has no assert or pytest.raises")
        elif isinstance(node, ast.Assert):
            t = node.test
            if isinstance(t, ast.Constant):
                out.append(f"{rel}:{node.lineno}: assert of a constant ({t.value!r})")
            elif isinstance(t, (ast.Tuple, ast.List, ast.Set, ast.Dict)):
                out.append(f"{rel}:{node.lineno}: assert of a literal display (always true)")
            elif isinstance(t, ast.Compare) and all(
                isinstance(x, ast.Constant) for x in (t.left, *t.comparators)
            ):
                out.append(f"{rel}:{node.lineno}: assert compares constants")
            elif has_or_true(t):
                out.append(f"{rel}:{node.lineno}: assert expression contains `or <true constant>`")
        elif isinstance(node, (ast.Try, ast.TryStar)):
            for h in node.handlers:
                if all(does_nothing(s) for s in h.body):
                    out.append(f"{rel}:{h.lineno}: except body does nothing")
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            if any(broad_raises(item, node.body, names) for item in node.items):
                out.append(
                    f"{rel}:{node.lineno}: a broad pytest.raises around asserts swallows them"
                )
        elif dotted(node, names) == "contextlib.suppress":
            out.append(f"{rel}:{getattr(node, 'lineno', 0)}: contextlib.suppress swallows errors")
        elif name := skip_name(node, names):
            out.append(
                f"{rel}:{getattr(node, 'lineno', 0)}: hand-written {name} (pending steps are "
                "marked by tests/conftest.py; a real exception needs the owner, C5)"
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
