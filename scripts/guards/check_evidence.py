#!/usr/bin/env python3
"""Guard: a step's evidence is complete (03-test-strategy.md §4, 00-README done). LOCKED.

Branch mode (impl/<step>; the branch is GITHUB_HEAD_REF in a pull request, else the current one):
fails when evidence/<step>/verify.json is missing, is not valid JSON, has a `status` other than
"passed", or has a `git_sha` that is not an ancestor of HEAD; or when evidence/<step>/REDTEAM.md
is missing or has a FAIL verdict. Other branches: nothing to check.

Cloud mode (--cloud <base>, 60-cloud-run.md §4): for every step with an `ACCEPT <step>:` commit in
<base>..HEAD, fails when evidence/<step>/TESTS_FAIL.md, verify.json or REDTEAM.md is missing at
HEAD, or REDTEAM.md has a FAIL verdict.

FAIL verdict (03 §4, #152): the latest round of REDTEAM.md is the text before the first
`## Round <n>` heading. It has a FAIL verdict when a cell of a table's Verdict column reads FAIL,
when a `**Result:` line counts more than 0 FAIL, or when it has no `**Result:` line. The word FAIL
in a legend, in prose or in an older round is not a verdict.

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
ROUND = re.compile(r"^## Round \d+", re.MULTILINE)
DELIMITER = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
FIX_REPORT = (
    "fix: a FAIL verdict goes back to the implementer (60-cloud-run.md §4 step 5); the latest "
    "round (above the first `## Round <n>` heading) states its counts as "
    "`**Result: <n> PASS, <n> FAIL, ...**`"
)


def cells(row: str) -> list[str]:
    """The cells of a Markdown table row (GFM: `\\|` is a pipe inside a cell)."""
    inner = row.strip().removeprefix("|").removesuffix("|")
    return [c.strip().strip("*").strip() for c in re.split(r"(?<!\\)\|", inner)]


def fail_verdicts(report: str) -> list[str]:
    """Why the latest round of a REDTEAM.md has a FAIL verdict (03 §4, #152); [] if it has none."""
    latest = ROUND.split(report, maxsplit=1)[0]
    lines = latest.splitlines()
    out = []
    results = [line for line in lines if line.lstrip().startswith("**Result:")]
    if not results:
        out.append("its latest round has no **Result:** line")
    for line in results:
        count = sum(int(n) for n in re.findall(r"(\d+)\s+FAIL\b", line))
        if count > 0:
            out.append(
                f"its latest round's **Result:** line has a FAIL count above 0 ({count} FAIL)"
            )
    verdict = None  # the Verdict column of the current table
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("|"):
            verdict = None
        elif i + 1 < len(lines) and DELIMITER.match(lines[i + 1].strip()):
            header = [c.lower() for c in cells(line)]
            verdict = header.index("verdict") if "verdict" in header else None
        elif verdict is not None and not DELIMITER.match(line.strip()):
            row = cells(line)
            if verdict < len(row) and re.match(r"FAIL\b", row[verdict]):
                out.append(f"its latest round has a FAIL verdict cell (row {row[0]!r})")
    return out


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
        if red is not None:
            for why in fail_verdicts(red):
                out.append(f"{step}: evidence/{step}/REDTEAM.md: {why}; {FIX_REPORT}")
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
    else:
        for why in fail_verdicts(red):
            out.append(f"evidence/{step}/REDTEAM.md: {why}; {FIX_REPORT}")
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
        print(
            "Fix: commit the missing evidence; a FAIL verdict in the latest round of REDTEAM.md "
            "goes back to the implementer (60-cloud-run.md §4 step 5)."
        )
        return 1
    print("check_evidence: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
