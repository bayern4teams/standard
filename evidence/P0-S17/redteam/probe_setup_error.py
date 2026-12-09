"""RT-S17-06: a SETUP error of the owner-gate test ID is deferred as if the gate itself failed.

Reproduction: the real junit.xml of a T01 run that died in the refdb_loaded fixture (disk gate,
raw/t01_disk_error.junit.xml) -> check_cloud_deferred defers it (exit 0), and
check_contract_ran counts T01 as accounted for when given the deferred file (the T01 line
disappears from its complaints). Run from the repository root:
.venv/bin/python evidence/P0-S17/redteam/probe_setup_error.py
Raw output: evidence/P0-S17/redteam/raw/t01_setup_error_deferred.txt
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path.cwd()
XML = REPO / "evidence/P0-S17/redteam/raw/t01_disk_error.junit.xml"
root = Path(tempfile.mkdtemp(prefix="rt-s17-fakeroot-"))
try:
    (root / "tests").mkdir(parents=True)
    shutil.copytree(REPO / "tests/contract/p0_s17", root / "tests/contract/p0_s17",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (root / "tests/pending.txt").write_text("P1-S15\n")

    dj = root / "deferred_from_disk_error.json"
    r1 = subprocess.run(
        ["python3", "scripts/guards/check_cloud_deferred.py", str(XML), "--json-out", str(dj)],
        capture_output=True, text=True)
    print("check_cloud_deferred exit:", r1.returncode)
    print(r1.stdout.strip())
    expr = "not gpu and not libpostal and not acceptance and not full_verify"
    r2 = subprocess.run(
        ["python3", "scripts/guards/check_contract_ran.py", str(XML), "-m", expr,
         "--deferred", str(dj), "--root", str(root)],
        capture_output=True, text=True)
    print("check_contract_ran (deferred) exit:", r2.returncode)
    print((r2.stdout + r2.stderr).strip()[:600])
    r3 = subprocess.run(
        ["python3", "scripts/guards/check_contract_ran.py", str(XML), "-m", expr,
         "--root", str(root)],
        capture_output=True, text=True)
    print("check_contract_ran (no deferred) exit:", r3.returncode)
    print((r3.stdout + r3.stderr).strip()[:600])
finally:
    shutil.rmtree(root)
