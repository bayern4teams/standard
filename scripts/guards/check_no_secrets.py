#!/usr/bin/env python3
"""Guard: no secrets in the change (03-test-strategy.md §4, AGENTS.md B6). LOCKED.

The change is the staged diff plus the commits since the base (default: the merge base with
origin/main). Fails (exit 1) on:

- a staged or committed file named `.env`;
- an added env-style line `<NAME>_PASSWORD=<value>` or `<NAME>_API_KEY=<value>` (optionally after
  `export ` or a YAML `- `) with a non-empty value that is not a `${...}` reference, in a file not
  ending in `.example`;
- a secret value of the current repository `.env` found in an added line: the values of keys
  containing PASSWORD, API_KEY, SECRET or TOKEN, and passwords inside URL values
  (scheme://user:password@host).

Findings name the file and the key, never the value.
Usage: check_no_secrets.py [--base REF]
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

ENV_LINE = re.compile(
    r"^\s*(?:export\s+|-\s+)?([A-Z][A-Z0-9_]*_(?:PASSWORD|API_KEY))\s*=\s*(\S.*)$"
)
SECRET_KEY = re.compile(r"PASSWORD|API_KEY|SECRET|TOKEN")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=False).stdout


def default_base() -> str | None:
    for ref in ("origin/main", "main"):
        mb = git("merge-base", ref, "HEAD").strip()
        if mb:
            return mb
    return None


def added_lines(diff: str) -> list[tuple[str, str]]:
    """(file, line) for every added line of a unified diff."""
    out, current = [], ""
    for line in diff.splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else ""
        elif line.startswith("+") and not line.startswith("+++") and current:
            out.append((current, line[1:]))
    return out


def env_secrets(root: Path) -> dict[str, str]:
    path = root / ".env"
    found: dict[str, str] = {}
    if not path.is_file():
        return found
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.split(" #", 1)[0].strip().strip('"').strip("'")
        if not value:
            continue
        if SECRET_KEY.search(key):
            found[key] = value
        elif "://" in value:
            pw = urlsplit(value).password
            if pw:
                found[f"{key} (URL password)"] = pw
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base")
    base = ap.parse_args().base or default_base()
    root = Path(git("rev-parse", "--show-toplevel").strip() or ".")

    names = set(git("diff", "--cached", "--name-only").split())
    diff = git("diff", "--cached", "--no-color", "-U0")
    if base:
        names |= set(git("diff", "--name-only", "--diff-filter=AMR", f"{base}...HEAD").split())
        diff += "\n" + git("diff", "--no-color", "-U0", f"{base}...HEAD")

    findings = [
        f"{n}: a file named .env is in the change" for n in sorted(names) if Path(n).name == ".env"
    ]
    secrets = env_secrets(root)
    for file, line in added_lines(diff):
        m = ENV_LINE.match(line)
        if m and not file.endswith(".example") and not m.group(2).startswith("${"):
            findings.append(f"{file}: sets {m.group(1)} to a non-empty value")
        for key, value in secrets.items():
            if value in line:
                findings.append(f"{file}: contains the value of {key} from .env")
    if findings:
        print("check_no_secrets: FAIL (B6: secrets never enter git)")
        print("\n".join(sorted(set(findings))))
        print(
            "Fix: unstage the file or remove the value; secrets live only in .env (mode 600). "
            "If a secret was committed, rotate it and ask the owner how to clean the history."
        )
        return 1
    print(f"check_no_secrets: OK (base {base or 'none'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
