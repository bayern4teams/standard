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

## T04, T05, T06 follow-up (#179, #181, #182, added after cloud acceptance)

P0-S04 is cloud-accepted and not in `tests/pending.txt`, so the changed tests run normally. The step is not added back to `pending.txt`: `tests/conftest.py` marks every test of a pending step as a strict xfail, and T01-T03, T07 and T08 pass, so they would fail as XPASS(strict). The P0-S01 (#199) and P0-S02 (#172) follow-ups did the same.

Changes (10-phase-0.md P0-S04 as updated by the owner):

- T04 (#181): as `std_admin`, `TRUNCATE work.decision_event` must fail, and `TRUNCATE work.decision_event CASCADE` must fail with "append-only". A plain `TRUNCATE` as the superuser stops on the foreign keys that reference `decision_event` (`outbox_state`, `source_db`) before any trigger fires: `cannot truncate a table referenced in a foreign key constraint`. Only `CASCADE` reaches the `decision_event_no_truncate` trigger. Open question 6 in `progress.md`.
- T05 (#179): as `std_app`, `INSERT` and `UPDATE` on `ref.entity_type`, `ref.authority` (stdref) and `work.action_type` (stdwork) must each fail with "permission denied". Each statement runs in its own transaction, rolled back; the test name is now `test_P0_S04_T05_std_app_cannot_delete_entities_or_write_lookups`.
- T06 (#182): a `superseded` and a `staged` release of the test's authority are inserted beside the `active` one, and the release count per status must be `{active: 1, staged: 1, superseded: 1}`, before the second `active` release fails on `authority_release_one_active`.

Command, at `38d3e40` plus these test changes, output in a log outside the repository (#159): `uv run --frozen pytest tests/contract/p0_s04`: `1 failed, 7 passed`.

| Test | Outcome | Class | Reason (exception and message excerpt) |
|---|---|---|---|
| P0-S04-T04 | passed | behaviour exists | the `decision_event_no_truncate` trigger is in `stdwork/0001_core.sql` since the step; L3 proof below |
| P0-S04-T05 | FAILED | missing REVOKE (#179) | `AssertionError: std_app may write a lookup table (#179):` followed by all six statements, each `... succeeded` (for example `stdref: 'INSERT INTO ref.entity_type (code, uses_vectors) VALUES (%s, false)' succeeded`, `stdwork: 'UPDATE work.action_type SET applies_to_ref = applies_to_ref' succeeded`) |
| P0-S04-T06 | passed | behaviour exists | the one-active index is partial (`WHERE status = 'active'`) since the step; L3 proof below |

The "must fail first" proof (L3) for the two passing changes and the positive check, in a scratch clone at `38d3e40` with these tests (not committed), `pytest tests/contract/p0_s04`:

| Implementation in the scratch clone | Result | Failing test and message excerpt |
|---|---|---|
| new migrations `stdref/0003_lookup_revoke.sql` (`REVOKE INSERT, UPDATE ON ref.entity_type, ref.authority FROM std_app`) and `stdwork/0002_lookup_revoke.sql` (`REVOKE INSERT, UPDATE ON work.action_type FROM std_app`) | 8 passed | none |
| the same, with the `decision_event_no_truncate` trigger removed from `stdwork/0001_core.sql` | 1 failed, 7 passed | T04: `Failed: DID NOT RAISE Error` on `TRUNCATE work.decision_event CASCADE` |
| the same, with the one-active index widened to `WHERE status IN ('active','staged','superseded')` | 1 failed, 7 passed | T06: `psycopg.errors.UniqueViolation: duplicate key value violates unique constraint "authority_release_one_active"` on the `superseded` release |

The migration file names in the scratch clone are only for the check; the implementer names its own new files (applied files are checksummed, so the REVOKE cannot go into `0001_core.sql`).
