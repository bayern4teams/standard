# P0-S17 tests: failures before the implementation (L3)

Run on the server, clone `~/std-run/standard` at f8bedb8 (tests only, `--runxfail`, T03 deselected
by `-m "not full_verify"`; log `~/std-run/p0s17-load.log`, 2026-11-08 17:26 UTC).

| Test | Failure | Reason |
|---|---|---|
| T01 | `Failed: phase 0 cannot exit while a gate is open. Open gates: G-NACE: nace2; G-NACE: nace21; handoff-02 terms (#214): wikidata.` | The 17 other sources have an active release whose `sha256` equals `sha256(SHA256SUMS)`. The failure is the plan's: the phase cannot exit while a gate is open. It stays after the implementation (owner gate `P0-S17-T01`, 60-cloud-run.md §5). |
| T02 | `ERROR at setup` in the `report` fixture: `std refdata seed` exit 1, `Detail: the connection is lost` | Not the missing behaviour: the seed of the full load killed the 4 GB refdb container (kernel log: `Memory cgroup out of memory: Killed process (postgres) anon-rss:3938664kB`). This is a defect of `seed.py` at full scale, fixed in the IMPL commits. |
| T02 (missing behaviour) | `std: error: unrecognized arguments: --report` (exit 2) | Not reached by the run above. Reproduced directly: the `standard.cli.main(["refdata", "status", "--report"])` of f8bedb8 (`git archive`, run with `PYTHONPATH`) prints that error. The test's `assert done.returncode == 0` fails on it. |
| T03 | not run | The test runs `scripts/verify.sh`; the lead runs it (brief). |
| T04 | `Failed: G-SRC: no SRC_<NAME>_* block in the repository's .env. Fix: the owner adds one block per input database, with a read-only user (90-owner-actions.md §3), then reruns verify.sh` | The gate. The server `.env` holds no `SRC_*` block, so the test connected to nothing. It stays after the implementation (owner gate `P0-S17-T04`). |
