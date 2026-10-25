# P0-S04 test failures before implementation

Step P0-S04 is in `tests/pending.txt`, so every test carries a strict xfail (03-test-strategy.md §2). Tests: `tests/contract/p0_s04/test_p0_s04_migrate.py` (T01-T03) and `tests/contract/p0_s04/test_p0_s04_schema.py` (T04-T08).

Commands, at `e278b9a`, with output in logs outside the repository (#159):

- `bash scripts/verify.sh --cloud --step P0-S04`: exit 1. All guards, lint, the deferral check (0 deferred) and the contract-ran check pass. pytest: 110 tests, `95 passed, 15 xfailed`, 0 failed, 0 errors, 0 skipped (seed 113209640). The earlier steps' tests pass; the 15 xfails are the 7 pending P0-S03 tests and the 8 P0-S04 tests below. The mutation gate fails, as expected without the implementation: `mutation_gate: FAIL: pyproject.toml [tool.mutmut] pytest_add_cli_args_test_selection does not select the M tests P0-S04-T02 (03 §6)`. The implementer adds T02 to `pyproject.toml`, which a `TEST` commit may not change.
- The reasons below come from `uv run --frozen pytest tests/contract/p0_s04 --runxfail --tb=line -q`, which gives `8 failed`. Every failure is in the call phase. The locked `refdb` and `work_db` fixtures are requested in the test body (`request.getfixturevalue`), so their `std db migrate` failure is a test failure, not a setup error. T01 and T03 start their own fresh refdb container (`support.containers._start_refdb`), which started without error.

| Test | Outcome in verify.sh | Class | Reason (exception and message excerpt) |
|---|---|---|---|
| P0-S04-T01 | XFAIL | missing command | `AssertionError: \`std db migrate\` on a fresh refdb exited 2: std db migrate: not implemented in this version` |
| P0-S04-T02 | XFAIL | missing command | `Failed: refdb: \`std db migrate\` exited 2` (the `work_db` fixture's `refdb`, requested in the body) |
| P0-S04-T03 | XFAIL | missing command | `AssertionError: concurrent \`std db migrate\` process 1 of 2 exited 2: std db migrate: not implemented in this version` |
| P0-S04-T04 | XFAIL | missing command | `Failed: refdb: \`std db migrate\` exited 2` (via `work_db`) |
| P0-S04-T05 | XFAIL | missing command | `Failed: refdb: \`std db migrate\` exited 2` |
| P0-S04-T06 | XFAIL | missing command | `Failed: refdb: \`std db migrate\` exited 2` |
| P0-S04-T07 | XFAIL | missing command | `Failed: refdb: \`std db migrate\` exited 2` |
| P0-S04-T08 | XFAIL | missing command | `Failed: refdb: \`std db migrate\` exited 2` |

## Positive check in a scratch clone (not committed)

A scratch clone at `e278b9a` got a plan-literal implementation: both `0001_core.sql` files copied verbatim from 10-phase-0.md P0-S04 (stdwork with an `INSERT` of the 37 action codes of the plan's comment), a `db/migrate.py` as in 02 §5 (advisory lock on each database connection, `public.schema_migrations`, SHA-256 of the file bytes, the 02 §5 abort message, `STD_MIGRATIONS_DIR` as the folder holding `stdref/` and `stdwork/`), and `std db migrate [--target]` / `std db status` printing one line `<db> <NNNN> <slug> applied|pending <sha256>` per file. With P0-S04 removed from `pending.txt`, `pytest tests/contract/p0_s04` gave `8 passed`. So every test can pass on the real refdb image as the plan states the schema.

With the advisory lock removed (a scratch-only edit), T03 failed in 2 of 3 runs and passed in 1: it detects a missing lock only by chance (open question 3 in `progress.md`).
