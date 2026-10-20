#!/usr/bin/env python3
"""Guard: SQL text is never built from strings (03-test-strategy.md §4, 02 §6.1). LOCKED.

In src/, a call to .execute, .executemany, .copy, .query or .command fails the guard when its SQL
argument (the first positional argument, or the keyword query/sql/statement/cmd) is:

- an f-string;
- a `%` format of a string;
- a `.format()` call on a string literal (psycopg's `sql.SQL(...).format(...)` is allowed);
- a `+` concatenation with a string literal, an f-string or another flagged expression;
- a name that, in the same function, was assigned one of the above (RT-GUARD-02).

SQL text is a literal or a psycopg.sql.Composed built through db/ident.py.
Usage: check_sql_building.py [--root DIR]   (default: the git top level of the current directory)
"""

from __future__ import annotations

import argparse
import ast
import subprocess
import sys
from pathlib import Path

METHODS = {"execute", "executemany", "copy", "query", "command"}
SQL_KEYWORDS = {"query", "sql", "statement", "cmd"}


def is_str_literal(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


class Checker(ast.NodeVisitor):
    def __init__(self, rel: str) -> None:
        self.rel = rel
        self.findings: list[str] = []
        self.tainted: list[set[str]] = [set()]

    def built(self, node: ast.AST | None) -> str | None:
        """Why node is string-built SQL, or None."""
        if node is None:
            return None
        if isinstance(node, ast.JoinedStr):
            return "an f-string"
        if (
            isinstance(node, ast.BinOp)
            and isinstance(node.op, ast.Mod)
            and (is_str_literal(node.left) or self.built(node.left))
        ):
            return "a % format"
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            for side in (node.left, node.right):
                if is_str_literal(side) or self.built(side):
                    return "a string concatenation"
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "format"
            and (is_str_literal(node.func.value) or isinstance(node.func.value, ast.JoinedStr))
        ):
            return "a str.format() call"
        if isinstance(node, ast.Name) and node.id in self.tainted[-1]:
            return f"the name {node.id}, assigned from built SQL in this function"
        return None

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.tainted.append(set())
        self.generic_visit(node)
        self.tainted.pop()

    visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

    def visit_Assign(self, node: ast.Assign) -> None:
        reason = self.built(node.value)
        for target in node.targets:
            if isinstance(target, ast.Name):
                if reason:
                    self.tainted[-1].add(target.id)
                else:
                    self.tainted[-1].discard(target.id)
        self.generic_visit(node)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        if (
            isinstance(node.target, ast.Name)
            and isinstance(node.op, (ast.Add, ast.Mod))
            and (
                is_str_literal(node.value)
                or self.built(node.value)
                or node.target.id in self.tainted[-1]
            )
        ):
            self.tainted[-1].add(node.target.id)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Attribute) and node.func.attr in METHODS:
            args = [node.args[0]] if node.args else []
            args += [k.value for k in node.keywords if k.arg in SQL_KEYWORDS]
            for arg in args:
                reason = self.built(arg)
                if reason:
                    self.findings.append(
                        f"{self.rel}:{node.lineno}: .{node.func.attr}() gets SQL from {reason}"
                    )
        self.generic_visit(node)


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
    src = root / "src"
    for path in sorted(src.rglob("*.py")) if src.is_dir() else []:
        rel = path.relative_to(root).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        except SyntaxError as e:
            findings.append(f"{rel}:{e.lineno}: cannot parse ({e.msg})")
            continue
        checker = Checker(rel)
        checker.visit(tree)
        findings += checker.findings
    if findings:
        print(
            "check_sql_building: FAIL (02 §6.1: values are bound parameters, identifiers go "
            "through db/ident.py)"
        )
        print("\n".join(findings))
        print(
            "Fix: pass values as parameters (%s / {name:Type}) and compose identifiers with "
            "psycopg.sql through db/ident.py."
        )
        return 1
    print("check_sql_building: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
