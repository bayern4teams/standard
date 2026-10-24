#!/usr/bin/env python3
"""Guard: no mocks, no monkeypatching, no fakes (03-test-strategy.md §4, #100). LOCKED.

Fails (exit 1) on, with `path:line: reason` per finding:

- an import of unittest.mock, mock, pytest_mock, responses, respx, vcr, httpretty, pytest_httpx,
  freezegun or time_machine (or a submodule) anywhere in src/ or tests/;
- in tests/: a dynamic import (import_module, __import__ in any spelling such as
  builtins.__import__, pkgutil.resolve_name, runpy.run_module or importlib.util.find_spec) whose
  module argument is not a string literal, or with any string argument (module or fromlist)
  naming a banned module or containing "mock" (RT-GUARD-01, RT-OWN-01). It is also reached
  through an alias (`from importlib import import_module as im`, `load = importlib.import_module`),
  a namespace lookup (`vars(builtins)["__import__"]`, `builtins.__dict__[...]`) or getattr with
  that name; a call through such a lookup or a getattr on builtins, importlib, pkgutil, runpy or
  sys with a computed name fails too, and so does sys.modules[...] or sys.modules.get(...) with a
  banned or computed key (RT-GUARD-01, round 2);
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
DYNAMIC_IMPORTS = {"import_module", "__import__", "resolve_name", "run_module", "find_spec"}
IMPORT_OWNERS = {"builtins", "__builtins__", "importlib", "pkgutil", "runpy", "sys"}
EXEC = {"exec", "eval"}
# ponytail: the dynamic-import forms are matched by syntax in one module. Not followed (a dataflow
# engine would be needed): an import function passed through a container, a parameter, a return
# value or functools/operator helpers (attrgetter, methodcaller); sys.modules reached through an
# alias; a module loaded from a file path (importlib.util.spec_from_file_location); a computed
# subscript on a namespace that is not vars(), globals(), locals(), __builtins__ or a __dict__.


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


def is_dynamic_ref(f: ast.AST, names: set[str]) -> bool:
    """f names an import function: by name, an alias of one, a namespace lookup with that name
    (`vars(builtins)["__import__"]`) or getattr with that name."""
    if isinstance(f, ast.Name):
        return f.id in DYNAMIC_IMPORTS or f.id in names
    if isinstance(f, ast.Attribute):
        return f.attr in DYNAMIC_IMPORTS
    if isinstance(f, ast.Subscript):
        return literal(f.slice) in DYNAMIC_IMPORTS
    if isinstance(f, ast.Call) and call_name(f) == "getattr" and len(f.args) >= 2:
        return literal(f.args[1]) in DYNAMIC_IMPORTS
    return False


def dynamic_aliases(tree: ast.AST) -> set[str]:
    """Local names bound to an import function, by `from ... import <it> as x` or `x = <it>`."""
    names: set[str] = set()
    while True:
        found = set(names)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                found |= {a.asname for a in node.names if a.asname and a.name in DYNAMIC_IMPORTS}
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and (
                node.value is not None and is_dynamic_ref(node.value, names)
            ):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                found |= {t.id for t in targets if isinstance(t, ast.Name)}
        if found == names:
            return names
        names = found


def namespace_lookup(f: ast.AST) -> str | None:
    """A computed lookup on a namespace that holds import functions, else None."""
    if isinstance(f, ast.Subscript) and literal(f.slice) is None:
        on = f.value
        if (
            (isinstance(on, ast.Call) and call_name(on) in ("vars", "globals", "locals"))
            or (isinstance(on, ast.Attribute) and on.attr == "__dict__")
            or (isinstance(on, ast.Name) and on.id == "__builtins__")
        ):
            return "a computed namespace lookup"
    if isinstance(f, ast.Call) and call_name(f) == "getattr" and len(f.args) >= 2:
        owner = f.args[0]
        if isinstance(owner, ast.Name) and owner.id in IMPORT_OWNERS and literal(f.args[1]) is None:
            return f"getattr({owner.id}, <computed name>)"
    return None


def sys_modules_key(node: ast.AST) -> ast.AST | None:
    """The key of sys.modules[key] or sys.modules.get(key), else None."""

    def is_sys_modules(n: ast.AST) -> bool:
        return (
            isinstance(n, ast.Attribute)
            and n.attr == "modules"
            and isinstance(n.value, ast.Name)
            and n.value.id == "sys"
        )

    if isinstance(node, ast.Subscript) and is_sys_modules(node.value):
        return node.slice
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in ("get", "pop", "setdefault")
        and is_sys_modules(node.func.value)
        and node.args
    ):
        return node.args[0]
    return None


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
    names = dynamic_aliases(tree) if in_tests else set()
    for node in ast.walk(tree):
        line = at if at is not None else int(getattr(node, "lineno", 0))
        key = sys_modules_key(node) if in_tests else None
        if key is not None:
            mod = literal(key)
            if mod is None or banned(mod):
                out.append(f"{rel}:{line}: sys.modules lookup of {mod or 'a computed name'}")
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
            out += dynamic_call(node, rel, line, in_src, names)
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


def dynamic_call(node: ast.Call, rel: str, line: int, in_src: bool, names: set[str]) -> list[str]:
    """Dynamic imports, fixtures by name and exec/eval in tests/ (RT-GUARD-01, RT-OWN-01)."""
    name = call_name(node)
    arg = literal(node.args[0]) if node.args else None
    f = node.func
    if lookup := namespace_lookup(f):
        return [f"{rel}:{line}: call through {lookup}"]
    if is_dynamic_ref(f, names):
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
