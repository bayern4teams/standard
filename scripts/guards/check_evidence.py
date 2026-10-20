#!/usr/bin/env python3
"""Guard: a step's evidence is complete (03-test-strategy.md §4, 00-README done). LOCKED.

Branch mode (impl/<step>; the branch is GITHUB_HEAD_REF in a pull request, else the current one):
fails when evidence/<step>/verify.json is missing, is not valid JSON, has a `status` other than
"passed", or has a `git_sha` that is not an ancestor of HEAD; or when evidence/<step>/REDTEAM.md
is missing or contains FAIL. Other branches: nothing to check.

Cloud mode (--cloud <base>, 60-cloud-run.md §4): for every step with an `ACCEPT <step>:` commit in
<base>..HEAD, fails when evidence/<step>/TESTS_FAIL.md, verify.json or REDTEAM.md is missing at
HEAD, or REDTEAM.md contains FAIL.

Usage: check_evidence.py [--cloud BASE]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

ACCEPT = re.compile(r"^ACCEPT (P\d+-S\d{2}):")


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=False)


def at_head(path: str) -> str | None:
    r = git("show", f"HEAD:{path}")
    return r.stdout if r.returncode == 0 else None


def check_cloud(base: str) -> list[str]:
    if git("rev-parse", "--verify", "-q", f"{base}^{{commit}}").returncode != 0:
        return [f"base {base!r} is not a commit (use git merge-base origin/main HEAD)"]
    steps = []
    for subject in git("log", "--format=%s", f"{base}..HEAD").stdout.splitlines():
        m = ACCEPT.match(subject)
        if m and m.group(1) not in steps:
            steps.append(m.group(1))
    out = []
    for step in steps:
        for name in ("TESTS_FAIL.md", "verify.json", "REDTEAM.md"):
            if at_head(f"evidence/{step}/{name}") is None:
                out.append(f"{step}: evidence/{step}/{name} is missing (ACCEPT needs it)")
        red = at_head(f"evidence/{step}/REDTEAM.md")
        if red is not None and "FAIL" in red:
            out.append(f"{step}: evidence/{step}/REDTEAM.md contains FAIL")
    return out


def check_branch() -> list[str] | None:
    branch = (
        os.environ.get("GITHUB_HEAD_REF") or git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    )
    if not branch.startswith("impl/") or branch == "impl/phases-0-3":
        return None
    step = branch.removeprefix("impl/")
    out = []
    raw = at_head(f"evidence/{step}/verify.json")
    if raw is None:
        out.append(f"evidence/{step}/verify.json is missing: run scripts/verify.sh --step {step}")
    else:
        try:
            verify = json.loads(raw)
        except json.JSONDecodeError:
            verify = None
            out.append(f"evidence/{step}/verify.json is not valid JSON")
        if verify is not None:
            if verify.get("status") != "passed":
                out.append(
                    f"evidence/{step}/verify.json status is {verify.get('status')!r}, not 'passed'"
                )
            sha = str(verify.get("git_sha", ""))
            if not sha or git("merge-base", "--is-ancestor", sha, "HEAD").returncode != 0:
                out.append(
                    f"evidence/{step}/verify.json git_sha {sha!r} is not an ancestor of HEAD"
                )
    red = at_head(f"evidence/{step}/REDTEAM.md")
    if red is None:
        out.append(f"evidence/{step}/REDTEAM.md is missing")
    elif "FAIL" in red:
        out.append(f"evidence/{step}/REDTEAM.md contains FAIL")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cloud", metavar="BASE")
    args = ap.parse_args()
    findings = check_cloud(args.cloud) if args.cloud else check_branch()
    if findings is None:
        print("check_evidence: OK (not an impl/<step> branch: nothing to check)")
        return 0
    if findings:
        print("check_evidence: FAIL (00-README definition of done, item 7)")
        print("\n".join(findings))
        print("Fix: commit the missing evidence; a REDTEAM FAIL goes back to the implementer.")
        return 1
    print("check_evidence: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
