#!/usr/bin/env python3
"""Refresh the three code graphs (AGENTS.md rules E9, E10).

Default (strict) mode: run every fast build; exit non-zero naming any
missing or failing tool. CI and setup use this mode.

--session-start mode: build missing graphs, refresh stale ones, warn and
exit 0. Claude Code's session-start hook uses this mode.

Fast, no-LLM builds only. graft has its own staleness check (--check);
the other two fast builds are sub-second here, so they always run.
"""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(cmd, timeout=300):
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except FileNotFoundError:
        return 127, "tool not on PATH"
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout}s"


def cbm_project_name():
    return "home-" + str(ROOT).strip("/").replace("/", "-").replace("_", "-")


def refresh_graft(session_start):
    if session_start:
        rc, _ = run(["graft", "check", "."])
        if rc == 0:
            return "graft: fresh, skipped"
    rc, out = run(["graft", "build", "."])
    if rc != 0:
        raise RuntimeError("graft build failed: " + (out[-200:] or "no output"))
    return "graft: built"


def refresh_graphify(session_start):
    rc, out = run(["graphify", "update", "."])
    if rc != 0:
        raise RuntimeError("graphify update failed: " + (out[-200:] or "no output"))
    return "graphify: built"


def refresh_cbm(session_start):
    rc, out = run(["codebase-memory-mcp", "cli", "--quiet", "list_projects"])
    if rc == 0 and cbm_project_name() in out and session_start:
        return "codebase-memory-mcp: indexed, skipped"
    rc, out = run(
        [
            "codebase-memory-mcp",
            "cli",
            "--quiet",
            "index_repository",
            "--repo-path",
            str(ROOT),
            "--mode",
            "fast",
        ]
    )
    if rc != 0:
        raise RuntimeError("codebase-memory-mcp index failed: " + (out[-200:] or "no output"))
    return "codebase-memory-mcp: indexed"


TOOLS = [
    ("graft", refresh_graft),
    ("graphify", refresh_graphify),
    ("codebase-memory-mcp", refresh_cbm),
]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--session-start",
        action="store_true",
        help="build missing / refresh stale, warn and exit 0 (E9)",
    )
    args = ap.parse_args()

    missing, failed = [], []
    for name, fn in TOOLS:
        if shutil.which(name) is None:
            missing.append(name)
            level = "warning" if args.session_start else "error"
            print(f"{level}: {name} is not installed or not on PATH")
            continue
        try:
            print(fn(args.session_start))
        except RuntimeError as e:
            failed.append(name)
            print(f"{'warning' if args.session_start else 'error'}: {e}")

    if missing or failed:
        names = ", ".join(missing + failed)
        if args.session_start:
            print(f"refresh_graphs: problems with: {names} (session continues)")
            return 0
        print(f"refresh_graphs: FAILED: {names}")
        return 1
    print("refresh_graphs: all graphs up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
