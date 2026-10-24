#!/usr/bin/env python3
"""Guard: no skip or xfail without a C5 comment (03-test-strategy.md §4, AGENTS.md C5). LOCKED.

Anywhere in tests/, a skip or xfail (pytest.mark.skip / skipif / xfail, pytest.skip / xfail /
importorskip, unittest.skip / skipIf / skipUnless / expectedFailure / SkipTest) fails the guard
unless its line carries a comment of the form

    # C5: reason=<text>; approved=<owner, YYYY-MM-DD>; review=<YYYY-MM-DD>

with real dates. Aliases count (`import pytest as pt`, `from pytest import mark, skip`,
`from unittest import SkipTest`, `m = pytest.mark`), and so does getattr on pytest, pytest.mark or
unittest with a skip name or a computed name (RT-OWN-03). The one exception is the pending-step
xfail that tests/conftest.py adds (reason "pending step", strict=True; 03 §2): it is the
mechanism, not an exception. A skip that still runs fails the test run: tests/conftest.py turns it
into a failure.

Usage: check_skips.py [--root DIR]   (default: the git top level of the current directory)
"""

from __future__ import annotations

import argparse
import ast
import datetime as dt
import re
import subprocess
import sys
from pathlib import Path

PYTEST_NAMES = {"skip", "skipif", "xfail", "importorskip"}
UNITTEST_NAMES = {"skip", "skipIf", "skipUnless", "expectedFailure", "SkipTest"}
SKIP_ROOTS = ("pytest", "_pytest", "unittest")
C5 = re.compile(
    r"#\s*C5:\s*reason=(?P<reason>[^;]*\S[^;]*);\s*approved=(?P<owner>[^,;]*\S[^,;]*),\s*"
    r"(?P<approved>\d{4}-\d{2}-\d{2});\s*review=(?P<review>\d{4}-\d{2}-\d{2})\s*$"
)


def valid_c5(line: str) -> bool:
    m = C5.search(line)
    if not m:
        return False
    try:
        dt.date.fromisoformat(m.group("approved"))
        dt.date.fromisoformat(m.group("review"))
    except ValueError:
        return False
    return True


def aliases(tree: ast.AST) -> dict[str, str]:
    """Local name -> dotted name, from the module's imports (`import pytest as pt`: pt -> pytest;
    `from pytest import mark`: mark -> pytest.mark) and from names assigned a dotted name under
    pytest, _pytest or unittest (`m = pytest.mark`: m -> pytest.mark; RT-OWN-03b). Shared with
    check_test_quality.py.

    ponytail: an assignment counts by its first binding anywhere in the module, by `=`, an
    annotated assignment or `:=`; names passed through containers, parameters or return values are
    not followed (the run-time hook in tests/conftest.py fails a skip; an xfail it does not)."""
    out = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.asname:
                    out[a.asname] = a.name
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for a in node.names:
                out[a.asname or a.name] = f"{node.module}.{a.name}"
    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) or not node.value:
                continue
            value = dotted(node.value, out)
            if not value or value.split(".")[0] not in SKIP_ROOTS:
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name) and t.id not in out:
                    out[t.id] = value
                    changed = True
    return out


def dotted(node: ast.AST, names: dict[str, str]) -> str | None:
    """`pt.mark.skip` -> `pytest.mark.skip` with names from aliases(); None if not a dotted name."""
    if isinstance(node, ast.Name):
        return names.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        base = dotted(node.value, names)
        return f"{base}.{node.attr}" if base else None
    return None


def is_skip(name: str) -> bool:
    parts = name.split(".")
    if parts[0] in ("pytest", "_pytest"):
        return parts[-1] in PYTEST_NAMES
    return parts[0] == "unittest" and parts[-1] in UNITTEST_NAMES


def skip_name(node: ast.AST, names: dict[str, str]) -> str | None:
    """The skip or xfail that a name, an attribute or a getattr() call refers to, else None."""
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "getattr"
        and len(node.args) >= 2
    ):
        owner = dotted(node.args[0], names)
        if not owner or owner.split(".")[0] not in SKIP_ROOTS:
            return None
        attr = node.args[1]
        if not (isinstance(attr, ast.Constant) and isinstance(attr.value, str)):
            return f"getattr({owner}, <computed name>)"
        return f"{owner}.{attr.value}" if is_skip(f"{owner}.{attr.value}") else None
    if isinstance(node, (ast.Name, ast.Attribute)):
        name = dotted(node, names)
        return name if name and is_skip(name) else None
    return None


def pending_mechanism(tree: ast.AST, names: dict[str, str]) -> set[int]:
    """Lines of `pytest.mark.xfail(strict=True, reason="pending step")` calls."""
    lines = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            kw = {k.arg: k.value for k in node.keywords}
            values = {k: v.value for k, v in kw.items() if isinstance(v, ast.Constant)}
            if (
                skip_name(node.func, names) == "pytest.mark.xfail"
                and not node.args
                and values == {"strict": True, "reason": "pending step"}
                and set(kw) == {"strict", "reason"}
            ):
                lines.add(node.func.lineno)
    return lines


def check_file(path: Path, rel: str) -> list[str]:
    text = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError as e:
        return [f"{rel}:{e.lineno}: cannot parse ({e.msg})"]
    lines = text.splitlines()
    names = aliases(tree)
    allowed = pending_mechanism(tree, names) if rel == "tests/conftest.py" else set()
    out = []
    for node in ast.walk(tree):
        name = skip_name(node, names)
        if name:
            line = getattr(node, "lineno", 1)
            if line not in allowed and not valid_c5(lines[line - 1]):
                out.append(f"{rel}:{line}: {name} without a full C5 comment on the same line")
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
    base = root / "tests"
    findings: list[str] = []
    for path in sorted(base.rglob("*.py")) if base.is_dir() else []:
        findings += check_file(path, path.relative_to(root).as_posix())
    if findings:
        print(
            "check_skips: FAIL (AGENTS.md C5: an exception carries reason, approval, review date)"
        )
        print("\n".join(findings))
        print(
            "Fix: remove the skip, or add on the same line: "
            "# C5: reason=<text>; approved=<owner, YYYY-MM-DD>; review=<YYYY-MM-DD>"
        )
        return 1
    print("check_skips: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
