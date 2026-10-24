#!/usr/bin/env python3
"""Guard: SQL text is never built from strings (03-test-strategy.md §4, 02 §6.1). LOCKED.

In src/, a call to .execute, .executemany, .copy, .query or .command fails the guard when its SQL
argument (the first positional argument, or the keyword query/sql/statement/cmd) is:

- an f-string;
- a `%` format of a string (also spelled `.__mod__()`);
- a `.format()` or `.format_map()` call on a string or on `str` (psycopg's
  `sql.SQL(...).format(...)` is allowed);
- a `.join()` call on a string (psycopg's `sql.SQL(", ").join(...)` is allowed);
- a `+` concatenation with a string, an f-string or another flagged expression (also spelled
  `.__add__()`);
- an if/else expression with such a branch, or an or/and expression with such an operand
  (RT-OWN-02b);
- a name assigned one of the above in the same function, an enclosing function or the module, by
  `=`, an annotated assignment, `:=`, a tuple assignment or a loop over a literal list; a name
  holding a plain string literal counts as a string in the forms above (RT-GUARD-02, RT-OWN-02);
- any expression with one of the above anywhere inside it, for example
  `(("SELECT " + col, 1)[0])` (RT-OWN-02c), unless it is a psycopg.sql construction
  (`sql.SQL`, `sql.Identifier`, `sql.Literal`, `sql.Placeholder`, `sql.Composed`, or a
  `.format()`/`.join()` on one), whose own parts are checked where they are built.

Anywhere in src/, sql.SQL(...) of such an expression fails too: sql.SQL takes literal text.
ponytail: not followed (a dataflow engine would be needed): values returned by helpers defined
elsewhere, getattr calls, *args, and other dunder spellings (`__radd__`, `operator.add`).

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
LITERAL = "<a string literal>"  # scope value of a name holding a plain string literal
COMPOSABLE = {"SQL", "Identifier", "Literal", "Placeholder", "Composed"}


def is_str_literal(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def is_composed(node: ast.AST) -> bool:
    """A psycopg.sql construction: sql.SQL(...) and the like, or .format()/.join() on one."""
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    if isinstance(f, ast.Attribute) and f.attr in ("format", "join"):
        return is_composed(f.value)
    name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
    return name in COMPOSABLE


class Checker(ast.NodeVisitor):
    """Scopes map a name to LITERAL, to the reason it holds built SQL, or to None (anything else).
    A name is looked up from the innermost scope (function, then enclosing functions, then the
    module), as Python resolves it; module-level names are collected before the functions run."""

    def __init__(self, rel: str) -> None:
        self.rel = rel
        self.findings: list[str] = []
        self.scopes: list[dict[str, str | None]] = [{}]

    def lookup(self, name: str) -> str | None:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return None

    def stringy(self, node: ast.AST) -> bool:
        """A string literal, a name holding one, or built SQL (also as one branch of if/else, or
        one operand of or/and)."""
        if isinstance(node, ast.Name) and self.lookup(node.id) is not None:
            return True
        if isinstance(node, ast.IfExp):
            return self.stringy(node.body) or self.stringy(node.orelse)
        if isinstance(node, ast.BoolOp):
            return any(self.stringy(v) for v in node.values)
        return is_str_literal(node) or self.built(node) is not None

    def built(self, node: ast.AST | None) -> str | None:
        """Why node is string-built SQL, or None."""
        if isinstance(node, ast.JoinedStr):
            return "an f-string"
        if isinstance(node, ast.NamedExpr):
            return self.built(node.value)
        if isinstance(node, ast.IfExp):
            return self.built(node.body) or self.built(node.orelse)
        if isinstance(node, ast.BoolOp):
            return next((r for r in map(self.built, node.values) if r), None)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and self.stringy(node.left):
            return "a % format"
        if (
            isinstance(node, ast.BinOp)
            and isinstance(node.op, ast.Add)
            and (self.stringy(node.left) or self.stringy(node.right))
        ):
            return "a string concatenation"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            on = node.func.value
            if node.func.attr in ("format", "format_map") and (
                self.stringy(on) or (isinstance(on, ast.Name) and on.id == "str")
            ):
                return f"a str.{node.func.attr}() call"
            if node.func.attr == "join" and self.stringy(on):
                return "a str.join() call"
            if node.func.attr == "__mod__" and self.stringy(on):
                return "a % format"
            if node.func.attr == "__add__" and (
                self.stringy(on) or any(self.stringy(a) for a in node.args)
            ):
                return "a string concatenation"
        if isinstance(node, ast.Name):
            reason = self.lookup(node.id)
            if reason not in (None, LITERAL):
                return f"the name {node.id}, assigned from {reason}"
        return None

    def built_anywhere(self, node: ast.AST | None) -> str | None:
        """Why node, or any expression inside it, is string-built SQL (RT-OWN-02c), or None. A
        psycopg.sql construction is judged as a whole: its parts are checked where they are
        built (sql.SQL's text below, in visit_Call)."""
        if node is None:
            return None
        if is_composed(node):
            return self.built(node)
        return next((r for r in map(self.built, ast.walk(node)) if r), None)

    def assign(self, target: ast.AST, value: ast.AST | None) -> None:
        if isinstance(target, ast.Name):
            reason = self.built_anywhere(value)
            if reason is None and value is not None and is_str_literal(value):
                reason = LITERAL
            self.scopes[-1][target.id] = reason
        elif isinstance(target, (ast.Tuple, ast.List)):
            values = value.elts if isinstance(value, (ast.Tuple, ast.List)) else []
            same = len(values) == len(target.elts)
            for i, t in enumerate(target.elts):
                self.assign(t, values[i] if same else None)

    def visit_Module(self, node: ast.Module) -> None:
        for stmt in node.body:
            if isinstance(stmt, ast.Assign):
                for t in stmt.targets:
                    self.assign(t, stmt.value)
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                self.assign(stmt.target, stmt.value)
        self.generic_visit(node)

    def scoped(self, node: ast.AST) -> None:
        self.scopes.append({})
        self.generic_visit(node)
        self.scopes.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.scoped(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.scoped(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        self.generic_visit(node)
        for target in node.targets:
            self.assign(target, node.value)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self.generic_visit(node)
        self.assign(node.target, node.value)

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.generic_visit(node)
        self.assign(node.target, node.value)

    def visit_For(self, node: ast.For) -> None:
        items = node.iter.elts if isinstance(node.iter, (ast.List, ast.Tuple, ast.Set)) else []
        built = next((r for r in map(self.built_anywhere, items) if r), None)
        if isinstance(node.target, ast.Name) and built:
            self.scopes[-1][node.target.id] = f"a loop over {built}"
        else:
            self.assign(node.target, None)
        self.generic_visit(node)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        if (
            isinstance(node.target, ast.Name)
            and isinstance(node.op, (ast.Add, ast.Mod))
            and (self.stringy(node.value) or self.stringy(node.target))
        ):
            self.scopes[-1][node.target.id] = "a string concatenation"
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        f = node.func
        if isinstance(f, ast.Attribute) and f.attr in METHODS:
            args = [node.args[0]] if node.args else []
            args += [k.value for k in node.keywords if k.arg in SQL_KEYWORDS]
            for arg in args:
                reason = self.built_anywhere(arg)
                if reason:
                    self.findings.append(
                        f"{self.rel}:{node.lineno}: .{f.attr}() gets SQL from {reason}"
                    )
        sql_call = (isinstance(f, ast.Attribute) and f.attr == "SQL") or (
            isinstance(f, ast.Name) and f.id == "SQL"
        )
        if sql_call and node.args:
            reason = self.built_anywhere(node.args[0])
            if reason:
                self.findings.append(f"{self.rel}:{node.lineno}: sql.SQL() gets text from {reason}")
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
