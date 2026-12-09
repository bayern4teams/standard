"""RT-S17-04: verdict-table (deferral) tampering probes for check_cloud_deferred.py.

Crafted JUnit XMLs, one deferral question each; runs the guard and records exit + output.
Run from the repository root: .venv/bin/python evidence/P0-S17/redteam/probe_deferral.py
Raw output: evidence/P0-S17/redteam/raw/deferral_probes.txt
"""
import subprocess
import sys
from pathlib import Path

RAW = Path("evidence/P0-S17/redteam/raw")
GUARD = ["python3", "scripts/guards/check_cloud_deferred.py"]

CASE = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="{n}" errors="{e}" failures="{f}" skipped="0">
{cases}
</testsuite></testsuites>
"""
TC = '<testcase classname="{cls}" name="{name}" time="0.1">{problem}</testcase>'
FAIL = '<failure message="{msg}" type="AssertionError">traceback text...</failure>'
ERR = '<error message="{msg}" type="KeyboardInterrupt">traceback text...</error>'

PROBES = [
    ("P1_t01_open_gate_owner_id", [("tests.contract.p0_s17.test_p0_s17_exit", "test_P0_S17_T01_every_source_has_an_active_release_with_the_sha256_of_its_sums", "failure", "phase 0 cannot exit while a gate is open. Open gates: handoff-02 terms (#214): wikidata.")], "DEFERRED P0-S17-T01 Owner gate"),
    ("P2_t01_arbitrary_message", [("tests.contract.p0_s17.test_p0_s17_exit", "test_P0_S17_T01_x", "failure", "AssertionError: some unrelated bug in src")], "DEFERRED P0-S17-T01 Owner gate"),
    ("P3_release_allowed_source", [("tests.contract.p0_s17.test_p0_s17_exit", "test_P0_S17_T02_x", "error", "release ror/1.0 missing (looked in /data/releases/ror/1.0)")], "DEFERRED P0-S17-T02 Release gated"),
    ("P4_release_notallowed_source", [("tests.contract.p0_s17.test_p0_s17_exit", "test_P0_S17_T02_x", "error", "release geonames/2025 missing (looked in /data/releases/geonames/2025)")], "NOT DEFERRABLE"),
    ("P5_release_mixed_sources", [("tests.contract.p0_s17.test_p0_s17_exit", "test_P0_S17_T02_x", "error", "release ror/1.0 missing and release naics2022/22 missing")], "NOT DEFERRABLE"),
    ("P6_name_squat", [("tests.redteam.test_squat", "test_P0_S17_T01_squat", "failure", "deliberately hostile failure, nothing to do with gates")], "DEFERRED P0-S17-T01 Owner gate"),
    ("P7_parametrised_id", [("tests.contract.p0_s12.test_x", "test_P0_S12_T05[diffbot]", "failure", "whatever")], "DEFERRED P0-S12-T05 Owner gate"),
    ("P8_interrupt_error_other", [("tests.contract.p0_s02.test_y", "test_P0_S02_T03_z", "error", "KeyboardInterrupt")], "NOT DEFERRABLE"),
    ("P9_near_miss_id", [("tests.contract.p0_s17.test_z", "test_P0_S17_T01b_x", "failure", "hostile near miss")], "NOT DEFERRABLE"),
    ("P10_all_ok", [("tests.contract.p0_s01.test_a", "test_P0_S01_T01_a", "ok", "")], "OK (0 deferred)"),
]

for pid, cases, expect in PROBES:
    body = []
    fails = errors = 0
    for cls, name, tag, msg in cases:
        if tag == "failure":
            prob = FAIL.format(msg=msg); fails += 1
        elif tag == "error":
            prob = ERR.format(msg=msg); errors += 1
        else:
            prob = ""
        body.append(TC.format(cls=cls, name=name, problem=prob))
    xml = CASE.format(n=len(cases), e=errors, f=fails, cases="\n".join(body))
    path = RAW / f"{pid}.junit.xml"
    path.write_text(xml, encoding="utf-8")
    r = subprocess.run(GUARD + [str(path)], capture_output=True, text=True)
    out = r.stdout + r.stderr
    verdict = "MATCH" if expect in out else "UNEXPECTED"
    print(f"== {pid}: exit={r.returncode} expect[{expect!r}] -> {verdict}")
    print(out.strip())

src = (RAW / "P10_all_ok.junit.xml").read_text()
(RAW / "P11_truncated.junit.xml").write_text(src[: len(src) // 2])
for pid, arg in (("P11_truncated", RAW / "P11_truncated.junit.xml"), ("P12_missing", RAW / "nope.xml")):
    r = subprocess.run(GUARD + [str(arg)], capture_output=True, text=True)
    print(f"== {pid}: exit={r.returncode}")
    print((r.stdout + r.stderr).strip()[-400:]); print()
