# P0-S16 progress

## Test writer

Graphs (#164): graphify queried ("hostile_identifier src_pg src_ch fixtures"): it returned plan
document nodes only (P0-S03, phase-0 sections), no test-support symbols. graft (`graft ask
"src_pg fixture hostile_identifier run_std"`, after its own refresh) found the code:
`tests/support/gen.py::hostile_identifier`, `tests/support/cli.py::run_std`,
`tests/support/containers.py::src_pg`, `src/standard/db/ident.py::pg_ident`. codebase-memory-mcp
not needed. Raw files read: `tests/support/*`, `tests/conftest.py`, the P0-S03 T04 test (CH
escaped-length rule), the P0-S09/P0-S10 RSS measurements, `src/standard/config.py` (SRC blocks,
lower-case names), `src/standard/norm.py::is_blank`, `src/standard/cli.py::PLANNED`,
`migrations/stdwork/0001_core.sql` (source_db, profile_run, profile_column).

Probed in a scratch pytest outside the repository (same locked fixtures): ClickHouse 26.8 needs
`GRANT SELECT ON system.parts` for a non-admin user (else ACCESS_DENIED), `GRANT SHOW COLUMNS`
makes a table visible in `system.columns` without SELECT, `system.query_log` records the user's
`Select`; PostgreSQL `information_schema.columns` lists a table for a user with only REFERENCES
on it, and `SELECT` then fails with InsufficientPrivilege.

Done:

- `tests/contract/p0_s16/p0_s16_profile.py` (helpers: per-test source databases and users,
  generated tables with known distributions, the test's own count SQL, profile readers),
  `test_p0_s16_profile.py` (T01, T02, T06, T07), `test_p0_s16_readonly.py` (T03, T04, T05),
  `MUTATE.txt`; `P0-S16` in `tests/pending.txt`
- `pytest tests/contract/p0_s16 --runxfail -k "not T06"`: all 12 fail on
  `std profile run: not implemented in this version` (exit 2) after their Given passed

Next: T06 run, scratch check of the readers and the T04 step-2 Givens, verify.sh, TESTS_FAIL.md.

Open questions: see below (written with the TEST commit).
