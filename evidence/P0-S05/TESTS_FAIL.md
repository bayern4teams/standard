# P0-S05 test failures before implementation

Step P0-S05 is in `tests/pending.txt`, so every test carries a strict xfail (03-test-strategy.md §2). Tests: `tests/contract/p0_s05/test_p0_s05_events.py` (T01, T02, T04, T05) and `tests/contract/p0_s05/test_p0_s05_apply_processes.py` (T03, T06); test handlers and the subprocess runner in `tests/contract/p0_s05/p0_s05_handlers.py`.

Commands, at `d79e03a`, with output in logs outside the repository (#159):

- `bash scripts/verify.sh --cloud --step P0-S05`: exit 1. All guards, lint, the deferral check (0 deferred) and the contract-ran check (28 contract tests) pass. pytest: 139 tests, `126 passed, 13 xfailed`, 0 failed, 0 errors, 0 skipped (seed 556501383). The earlier steps' tests pass; the 13 xfails are the 7 pending P0-S03 tests and the 6 P0-S05 tests below. The mutation gate fails, as expected without the implementation: `mutation_gate: FAIL: pyproject.toml [tool.mutmut] pytest_add_cli_args_test_selection does not select the M tests P0-S05-T01, P0-S05-T02, P0-S05-T04, P0-S05-T05 (03 §6)`. The implementer adds them to `pyproject.toml`, which a `TEST` commit may not change.
- The reasons below come from `uv run --frozen pytest tests/contract/p0_s05 --runxfail --tb=line -q`, which gives `6 failed`. Every failure is in the call phase, after the locked `refdb`, `work_db` and `env_file` fixtures (requested in the test body) and the test's own setup (`prepare_work_db`: test action types, event identity restart) ran without error.

| Test | Outcome in verify.sh | Class | Reason (exception and message excerpt) |
|---|---|---|---|
| P0-S05-T01 | XFAIL | missing module | `ImportError: cannot import name 'events' from 'standard'` (test_p0_s05_events.py, `from standard import events`) |
| P0-S05-T02 | XFAIL | missing module | `ImportError: cannot import name 'events' from 'standard'` |
| P0-S05-T03 | XFAIL | missing module | `ImportError: cannot import name 'events' from 'standard'` (test_p0_s05_apply_processes.py `_record_creates`, before the first `std events apply` process) |
| P0-S05-T04 | XFAIL | missing module | `ImportError: cannot import name 'events' from 'standard'` |
| P0-S05-T05 | XFAIL | missing module | `ImportError: cannot import name 'events' from 'standard'` |
| P0-S05-T06 | XFAIL | missing module | `ImportError: cannot import name 'events' from 'standard'` (`_record_creates`, before the two processes start) |

## Positive check in a scratch clone (not committed)

A scratch clone got a plan-literal implementation: `src/standard/events.py` with `Actor`, `record` (INSERT into `work.decision_event`, plus `work.outbox_state` when `action_type.applies_to_ref`; no commit), `allocate_entity_ids` (`nextval('ref.entity_id_seq')` over `generate_series`), `register_handler(action, handler)` with `handler(ref_conn, event)`, and `apply_pending` (per event: lock the outbox row with `FOR UPDATE … SKIP LOCKED` in stdwork, check `ref.applied_event`, run the handler, insert `ref.applied_event`, commit stdref, the `STD_TEST_CRASH_AFTER_REF_COMMIT` hook, set `applied_at`, commit stdwork; on a handler error `attempts + 1`, `last_error`, stop), and `std events apply` looping until nothing is pending. With P0-S05 not pending, `pytest tests/contract/p0_s05` gave `6 passed`.

Negative checks there (scratch-only edits), 2 runs each: without the crash hook T03 failed ("with STD_TEST_CRASH_AFTER_REF_COMMIT=1 the process must exit before the stdwork update, but outbox_state.applied_at is set"); without `FOR UPDATE … SKIP LOCKED` T06 failed (a process exited 1 on a duplicate apply).

## RT-S05-O3: the test handler detects a second run

Red team round 1 (`76102bd`) showed that mutant `AE2_no_check_on_conflict` passed all 6 contract tests. That mutant drops the `ref.applied_event` check in `apply_pending` and adds `ON CONFLICT DO NOTHING` to its INSERT. The test handler's own `ON CONFLICT (entity_id) DO NOTHING` made a second handler run invisible to T03's "exactly one `ref.entity` row".

Fix: the plan requires idempotent handlers, so the entity INSERT stays as it is. Each create handler now also writes one row per call to a test-only log table, `p0_s05_test.handler_call` in stdref. The table lives in its own schema and the test creates it as `std_admin`. The row is written in the handler's stdref transaction, so the log counts committed runs. New assertions:

- T03: one handler run for the event after both processes.
- T02: one run after both `apply_pending` calls.
- T04: no run for the later event.
- T06: every event's handler ran exactly once.

Scratch clone at `279f9f8` (the current implementation), with the changed tests, `pytest tests/contract/p0_s05`:

| Implementation | Result | Failing test and message excerpt |
|---|---|---|
| current `events.py` | 6 passed | none |
| `AE2_no_check_on_conflict` (check removed, `ON CONFLICT DO NOTHING` on the `applied_event` INSERT) | 1 failed, 5 passed | T03: `AssertionError: handler runs for the event after both runs: {1: 2}` |
| `AE1_no_applied_check` (check removed, plain INSERT) | 1 failed, 5 passed | T03: second run `error: event 1 failed: UniqueViolation: duplicate key value violates unique constraint "applied_event_pkey"` |

T02 cannot catch AE2 within its plan text: after its first run nothing is pending, so the second `apply_pending` never reaches the check. The crash case that does reach it is T03's.
