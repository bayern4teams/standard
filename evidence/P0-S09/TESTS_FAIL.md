# P0-S09 tests: failure before implementation (L3)

Tests as changed for the owner answers #203 to #206 (10-phase-0.md P0-S09, rows T01, T04, T06).

Run: `uv run pytest tests/contract/p0_s09 --runxfail -n 3` on 2026-10-28 at 293006f's test
code (T06 re-run alone after the last generator change). Result: 6 failed, each on the missing
loader. Without `--runxfail` (the pending marker of 03 §2): `6 xfailed`.

`bash scripts/verify.sh --cloud --step P0-S09` at 293006f stopped at the guards: only
`check_evidence` fails, on `evidence/P0-S08/REDTEAM.md` (its latest round has no `**Result:**`
line), not on P0-S09; pytest, lint and the gate did not run. `scripts/mutation_gate.py --step
P0-S09` run alone: `FAIL: pyproject.toml [tool.mutmut] pytest_add_cli_args_test_selection does not
select the M tests P0-S09-T06`, as expected before the implementation (the implementer adds it, as
in P0-S08).

Releases (fetched into a scratch `STD_DATA_DIR` outside the repository): `gleif/2026-10-28
16:00:00`, `gleif_elf/1.6`, `psl/2026-10-28`; `ror/2.14` missing (GitHub answers HTTP 403
through the cloud proxy). T06 needs no release: it writes generated GLEIF, ROR and PSL releases.

| Test | Failure | Excerpt | Class |
|---|---|---|---|
| P0-S09-T01 | missing loader | `AssertionError: std refdata load --source gleif --version 2026-10-28 16:00:00 exited 1: error: no loader for gleif in this version` (in its load step, #203, after the file checks passed: lei2 columns, 3,476,696 data rows, rr columns and types, ELF header) | missing behaviour |
| P0-S09-T02 | missing loader | `AssertionError: std refdata load --source gleif --version 2026-10-28 16:00:00 exited 1: error: no loader for gleif in this version` (its file oracle passed: both LEIs, name and country as ground-truth-guide §6.3) | missing behaviour |
| P0-S09-T03 | missing loader | `AssertionError: std refdata load --source gleif --version 2026-10-28 16:00:00 exited 1: error: no loader for gleif in this version` (after counting the lei2 data rows); the ROR part then needs `ror/2.14` | missing behaviour |
| P0-S09-T04 | missing loader | `AssertionError: std refdata load --source gleif exited 1: error: no loader for gleif in this version` (the getrusage wrapper of #204 ran and reported `MAXRSS_KB`, 55,548 KiB for the failing command) | missing behaviour |
| P0-S09-T05 | missing loader | `AssertionError: std refdata load --source gleif_elf --version 1.6 exited 1: error: no loader for gleif_elf in this version` (its oracle passed: header as the plan, ELF data rows counted) | missing behaviour |
| P0-S09-T06 | missing loader | `AssertionError: std refdata load --source gleif --version <generated> exited 1: error: no loader for gleif in this version` (generated GLEIF, ROR and PSL releases written; the generators were checked with the test's own readers: LEI check digits valid, every status and name type present) | missing behaviour |
