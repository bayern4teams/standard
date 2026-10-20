#!/usr/bin/env python3
"""Guard: in a cloud run, only deferrable tests may fail (60-cloud-run.md §5, #131). LOCKED.

Reads pytest JUnit XML files. Every failed or errored test case must belong to a deferral class:

- "Release gated": the failure message contains `release <source>/<version> missing` (the message
  of the locked fixture, 03 §9) and <source> is esco, nace2, nace21, ror or wikidata;
- "Owner gate": the test ID is P0-S12-T05, P0-S12-T06, P0-S12-T07, P0-S17-T01, P0-S17-T04,
  P0-S17-T03, P1-S15-T04, P3-S10-T04, or any test of P2-S09, P2-S10 or P2-S11.

Exit 0 when every failure is deferred (each printed as `DEFERRED <test> <class>`), exit 1 naming
each failure that is not (`NOT DEFERRABLE <test>: <message>`). `--json-out FILE` writes the
deferred list for verify.json. The table is part of the plan; this guard never grows by itself.

Usage: check_cloud_deferred.py JUNIT.xml [JUNIT.xml ...] [--json-out FILE]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET

RELEASE_SOURCES = {"esco", "nace2", "nace21", "ror", "wikidata"}
OWNER_GATE_TESTS = {
    "P0-S12-T05",
    "P0-S12-T06",
    "P0-S12-T07",
    "P0-S17-T01",
    "P0-S17-T04",
    "P0-S17-T03",
    "P1-S15-T04",
    "P3-S10-T04",
}
OWNER_GATE_STEPS = {"P2-S09", "P2-S10", "P2-S11"}
RELEASE_MISSING = re.compile(r"release ([A-Za-z0-9_.-]+)/(\S+) missing")
TEST_ID = re.compile(r"test_P(\d+)_S(\d{2})_T(\d{2})")


def test_id(case: ET.Element) -> str | None:
    m = TEST_ID.search(case.get("name", ""))
    return f"P{m.group(1)}-S{m.group(2)}-T{m.group(3)}" if m else None


def classify(tid: str | None, message: str) -> str | None:
    for m in RELEASE_MISSING.finditer(message):
        if m.group(1) in RELEASE_SOURCES:
            return "Release gated"
    if tid and (tid in OWNER_GATE_TESTS or tid.rsplit("-", 1)[0] in OWNER_GATE_STEPS):
        return "Owner gate"
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("junit", nargs="+")
    ap.add_argument("--json-out")
    args = ap.parse_args()
    deferred, bad = [], []
    for path in args.junit:
        for case in ET.parse(path).getroot().iter("testcase"):
            for problem in list(case.findall("failure")) + list(case.findall("error")):
                message = (problem.get("message") or "") + "\n" + (problem.text or "")
                tid = test_id(case)
                name = tid or f"{case.get('classname', '')}::{case.get('name', '')}"
                cls = classify(tid, message)
                if cls:
                    deferred.append({"test": name, "class": cls, "kind": problem.tag})
                else:
                    first = (problem.get("message") or problem.text or "").strip().splitlines()
                    bad.append(f"NOT DEFERRABLE {name}: {(first[0] if first else '')[:300]}")
    for d in deferred:
        print(f"DEFERRED {d['test']} {d['class']}")
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(deferred, f, indent=2)
    if bad:
        print("\n".join(bad))
        print(
            "check_cloud_deferred: FAIL. Fix the test or the code; only the classes of "
            "60-cloud-run.md §5 may be deferred, and the lead never extends them."
        )
        return 1
    print(f"check_cloud_deferred: OK ({len(deferred)} deferred)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
