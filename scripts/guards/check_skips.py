#!/usr/bin/env python3
"""Guard: no skip or xfail without a C5 comment (03-test-strategy.md §4, AGENTS.md C5). LOCKED.

Anywhere in tests/, a skip or xfail (pytest.mark.skip / skipif / xfail, pytest.skip / xfail /
importorskip, unittest.skip / skipIf / skipUnless / expectedFailure) fails the guard unless its
line carries a comment of the form

    # C5: reason=<text>; approved=<owner, YYYY-MM-DD>; review=<YYYY-MM-DD>

with real dates. The one exception is the pending-step xfail that tests/conftest.py adds
(reason "pending step", strict=True; 03 §2): it is the mechanism, not an exception.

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
UNITTEST_NAMES = {"skip", "skipIf", "skipUnless", "expectedFailure"}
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


def marker_name(node: ast.Attribute) -> str | None:
    v = node.value
    if isinstance(v, ast.Name) and v.id == "pytest" and node.attr in PYTEST_NAMES:
        return f"pytest.{node.attr}"
    if (
        isinstance(v, ast.Attribute)
        and v.attr == "mark"
        and isinstance(v.value, ast.Name)
        and v.value.id == "pytest"
        and node.attr in PYTEST_NAMES
    ):
        return f"pytest.mark.{node.attr}"
    if isinstance(v, ast.Name) and v.id == "unittest" and node.attr in UNITTEST_NAMES:
        return f"unittest.{node.attr}"
    return None


def pending_mechanism(tree: ast.AST) -> set[int]:
    """Lines of `pytest.mark.xfail(strict=True, reason="pending step")` calls."""
    lines = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            kw = {k.arg: k.value for k in node.keywords}
            if (
                marker_name(node.func) == "pytest.mark.xfail"
                and not node.args
                and isinstance(kw.get("strict"), ast.Constant)
                and kw["strict"].value is True
                and isinstance(kw.get("reason"), ast.Constant)
                and kw["reason"].value == "pending step"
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
    allowed = pending_mechanism(tree) if rel == "tests/conftest.py" else set()
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            name = marker_name(node)
            if name and node.lineno not in allowed and not valid_c5(lines[node.lineno - 1]):
                out.append(
                    f"{rel}:{node.lineno}: {name} without a full C5 comment on the same line"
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
