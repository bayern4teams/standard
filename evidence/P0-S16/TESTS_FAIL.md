# P0-S16 tests: failure reasons before the implementation (L3)

Run: `uv run pytest tests/contract/p0_s16 --runxfail -n 4` on the TEST commit's tree (`--runxfail`
lifts the strict xfail of `tests/pending.txt`, so each real failure is visible); then
`scripts/verify.sh --cloud --step P0-S16` (results under "verify.sh" below).

Every test first builds its Given in a fresh database of `src_pg` / `src_ch` and passes it: the
generated tables, the test's own SQL counts (checked against the generator's numbers in T01), the
users and their visibility checks (T04), the counter baseline (T03), and the 2,000,000 distinct
100-byte values (T05). Each then fails at its first `std profile run`, because the command is not
built yet: `src/standard/cli.py::PLANNED` still lists `profile run`, which prints "not implemented
in this version" and exits 2.

| Test | Fails on | Exception and message excerpt |
|---|---|---|
| P0-S16-T01 (postgres) | missing `std profile run` | `AssertionError: `std profile run --db testpg` exited 2: std profile run: not implemented in this version` (in `p0_s16_profile.profile_ok`) |
| P0-S16-T01 (clickhouse) | missing `std profile run` | `AssertionError: `std profile run --db testch` exited 2: std profile run: not implemented in this version` |
| P0-S16-T02 (postgres) | missing `std profile run` | `AssertionError: `std profile run --db testpg` exited 2: std profile run: not implemented in this version`; the nine hostile schemas, tables and columns were created first |
| P0-S16-T02 (clickhouse) | missing `std profile run` | `AssertionError: `std profile run --db testch` exited 2: std profile run: not implemented in this version` |
| P0-S16-T03 (postgres) | missing `std profile run` | `AssertionError: `std profile run --db testpg` exited 2: …not implemented in this version`, after the fixture inserts showed in `pg_stat_user_tables` |
| P0-S16-T03 (clickhouse) | missing `std profile run` | `AssertionError: `std profile run --db testch` exited 2: …not implemented in this version` |
| P0-S16-T04 (postgres) | missing `std profile run` | `AssertionError: `std profile run --db testpg` exited 2: …not implemented in this version` (the SELECT-only user's run) |
| P0-S16-T04 (clickhouse) | missing `std profile run` | `AssertionError: `std profile run --db testch` exited 2: …not implemented in this version` (the SELECT-only user's run) |
| P0-S16-T05 (postgres) | missing `std profile run` | `AssertionError: `std profile run --db testpg` exited 2: std profile run: not implemented in this version MAXRSS_KB=44096` (the RSS wrapper works; 44 MB for the refused command) |
| P0-S16-T05 (clickhouse) | missing `std profile run` | `AssertionError: `std profile run --db testch` exited 2: …not implemented in this version MAXRSS_KB=44132` |
| P0-S16-T06 | missing `std profile run` | `AssertionError: `std profile run --db testpg` exited 2: std profile run: not implemented in this version`; Hypothesis shrinks to `check(values=[''])` |
| P0-S16-T07 (postgres) | missing `std profile run` | `AssertionError: `std profile run --db testpg` exited 2: …not implemented in this version` (first of the two runs) |
| P0-S16-T07 (clickhouse) | missing `std profile run` | `AssertionError: `std profile run --db testch` exited 2: …not implemented in this version` |

The step-2 Givens of T04 (the denied table is visible to the user but `SELECT` on it is refused)
and the result readers are not reached before the command exists; they were checked in a scratch
run outside the repository with the same helpers and fixtures (progress.md). Values and names are
drawn from the run seed (`STD_TEST_SEED`, printed in the pytest header).

## verify.sh

`bash scripts/verify.sh --cloud --step P0-S16` at 4de9882 (seed 2175467049): 8 guards pass, lint
and types pass, 343 passed, 41 xfailed (13 of them P0-S16, each a strict xfail of the failure
above), 0 failed, 0 deferred, `check_contract_ran` OK. Exit 1 only from the mutation gate:
`pyproject.toml [tool.mutmut] pytest_add_cli_args_test_selection does not select the M tests
P0-S16-T06` (the implementer adds it; a TEST commit may not change `pyproject.toml`, 60-cloud-run.md
§4), as for P0-S12.

The run needs the seven P0-S07 releases in `STD_DATA_DIR` (the P0-S07 tests are not pending). This
container had none: the test writer fetched them (3.5 MB) into its scratch folder and pointed a
git-ignored repository-root `.env` (mode 600, only `STD_DATA_DIR`) at them. Exporting
`STD_DATA_DIR` in the shell instead fails P0-S01 T02/T03 and two unit tests, which require that the
test process sets no Settings keys.
