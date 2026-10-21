#!/usr/bin/env python3
"""Guard: every contract test that must run did run and pass (03 §2, §11; RT-OWN-05). LOCKED.

verify.sh runs this after each pytest stage. The expected tests come from the source, not from
pytest's collection, so a conftest, a plugin or an `addopts` entry outside the locked paths cannot
drop a contract test unnoticed: every function `test_P<x>_S<yy>_T<nn>_*` found by AST under
tests/contract/ whose step (from its folder, as in tests/conftest.py) is not in tests/pending.txt
and whose markers the stage's `-m` expression selects must appear in the JUnit XML as passed. In a
cloud run a failure that check_cloud_deferred.py deferred counts as accounted for (60-cloud-run.md
§5); pass its `--json-out` file as `--deferred`.

Exit 1 naming each missing test (`NOT RUN` when absent from the JUnit XML, `NOT PASSED` when it
ran but did not pass and was not deferred).

Usage: check_contract_ran.py JUNIT.xml -m EXPR [--deferred FILE] [--root DIR]
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

CONTRACT_TEST = re.compile(r"^test_P(\d+)_S(\d{2})_T(\d{2})(?:_|$)")
STEP_DIR = re.compile(r"(?:^|/)tests/contract/p(\d+)_s(\d{2})/")


def mark_names(exprs: list[ast.expr]) -> set[str]:
    """Names of `<x>.mark.<name>` and `<x>.mark.<name>(...)` in decorators or pytestmark."""
    out = set()
    for e in exprs:
        items = e.elts if isinstance(e, (ast.List, ast.Tuple)) else [e]
        for item in items:
            node = item.func if isinstance(item, ast.Call) else item
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Attribute)
                and node.value.attr == "mark"
            ):
                out.add(node.attr)
    return out


def module_marks(tree: ast.Module) -> set[str]:
    values = [
        s.value
        for s in tree.body
        if isinstance(s, ast.Assign)
        and any(getattr(t, "id", "") == "pytestmark" for t in s.targets)
    ]
    return mark_names(values)


def expected_tests(root: Path, select: str) -> dict[tuple[str, str], str]:
    """{(junit classname, function name): test ID} of the contract tests the stage must pass."""
    pending_file = root / "tests" / "pending.txt"
    pending = {line.strip() for line in pending_file.read_text(encoding="utf-8").splitlines()}
    out = {}
    for path in sorted((root / "tests" / "contract").rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        m = STEP_DIR.search(rel)
        if not m or f"P{m.group(1)}-S{m.group(2)}" in pending:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        module = rel.removesuffix(".py").replace("/", ".")
        marks = module_marks(tree)
        scopes: list[tuple[str, set[str], list[ast.stmt]]] = [(module, marks, tree.body)]
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                cls_marks = marks | mark_names(node.decorator_list)
                scopes.append((f"{module}.{node.name}", cls_marks, node.body))
        for classname, scope_marks, body in scopes:
            for fn in body:
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                t = CONTRACT_TEST.match(fn.name)
                if t and evaluate(select, scope_marks | mark_names(fn.decorator_list)):
                    out[(classname, fn.name)] = f"P{t.group(1)}-S{t.group(2)}-T{t.group(3)}"
    return out


def evaluate(expr: str, marks: set[str]) -> bool:
    """pytest's -m grammar (not/and/or, parentheses, marker names) on one test's markers."""
    if not expr.strip():
        return True

    def ev(node: ast.AST) -> bool:
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Name):
            return node.id in marks
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return not ev(node.operand)
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
            return all(ev(v) for v in node.values)
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
            return any(ev(v) for v in node.values)
        raise ValueError(f"unsupported -m expression: {expr!r}")

    return ev(ast.parse(expr, mode="eval"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("junit")
    ap.add_argument("-m", dest="select", required=True)
    ap.add_argument("--deferred")
    ap.add_argument("--root")
    args = ap.parse_args()
    root = Path(
        args.root
        or subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False
        ).stdout.strip()
        or "."
    ).resolve()
    deferred = set()
    if args.deferred and Path(args.deferred).is_file():
        for d in json.loads(Path(args.deferred).read_text(encoding="utf-8")):
            deferred.add((d.get("classname"), d.get("name")))
    seen: dict[tuple[str, str], list[bool]] = {}
    for case in ET.parse(args.junit).getroot().iter("testcase"):
        classname, name = case.get("classname", ""), case.get("name", "")
        ok = all(case.find(k) is None for k in ("failure", "error", "skipped"))
        seen.setdefault((classname, name.split("[")[0]), []).append(
            ok or (classname, name) in deferred
        )
    expected = expected_tests(root, args.select)
    bad = []
    for key, tid in sorted(expected.items(), key=lambda kv: kv[1]):
        where = f"{tid} {key[0]}::{key[1]}"
        if key not in seen:
            bad.append(f"NOT RUN {where}")
        elif not all(seen[key]):
            bad.append(f"NOT PASSED {where}")
    if bad:
        print("\n".join(bad))
        print(
            "check_contract_ran: FAIL. These contract tests must run and pass in this stage "
            f"(-m {args.select!r}). Find what deselected or changed them (a conftest.py, a plugin, "
            "addopts in pyproject.toml) and remove it."
        )
        return 1
    print(f"check_contract_ran: OK ({len(expected)} contract tests passed or deferred)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
