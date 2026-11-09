# P0-S05 progress (#158)

## Test writer

Graphs (#164): the graphify report (`graphify-out/GRAPH_REPORT.md`) had nothing on events or the outbox beyond P0-S04's tests. The graft cards (`graft/tests/support/*.md`, `graft/src/standard/*.md`) located `refdb`, `work_db`, `env_file`, `PgServer`, `WorkDb`, `run_std`, `child_env`, `save_sql`, `rng` and the CLI's `main`. I then read `tests/support/containers.py`, `tests/support/cli.py`, `tests/conftest.py`, `src/standard/cli.py` and both `0001_core.sql` migrations as raw files for their exact behaviour. codebase-memory-mcp was not needed.

Done:
- `tests/contract/p0_s05/test_p0_s05_events.py`: T01, T02, T04, T05 (the M tests, through the Python API).
- `tests/contract/p0_s05/test_p0_s05_apply_processes.py`: T03, T06 (real `std events apply` processes).
- `tests/contract/p0_s05/p0_s05_handlers.py`: the test handlers, the shared setup and cleanup, and the runner script for the subprocesses (not a test module).
- `tests/contract/p0_s05/MUTATE.txt`: module `src/standard/events.py`; M tests T01, T02, T04, T05.
- `tests/pending.txt`: `P0-S05`.
- Positive check in a scratch clone (not committed) with a plan-literal `events.py` and `std events apply` wiring: 6 passed. Negative checks there: without the crash hook T03 fails ("applied_at is set"); without `FOR UPDATE … SKIP LOCKED` T06 fails (a process exits 1 on a duplicate apply), 2 of 2 runs.

- WIP commit `d79e03a`. `verify.sh --cloud --step P0-S05` at that commit: 126 passed, 13 xfailed (7 P0-S03, 6 P0-S05), 0 errors; only the mutation gate fails, as expected (see `TESTS_FAIL.md`).
- `TESTS_FAIL.md`. The run left `evidence/P0-S05/verify.json` and `evidence/P0-S05/logs/` uncommitted, because they are not a TEST path.

- RT-S05-O3 (red team round 1): the create handlers also log one row per call in `p0_s05_test.handler_call` (stdref, its own schema, created as admin). T02, T03, T04 and T06 assert the number of handler runs. In a scratch clone at `279f9f8`: current implementation 6 passed; mutant AE2 fails T03 (`{1: 2}` runs); mutant AE1 fails T03 (UniqueViolation). Details are in `TESTS_FAIL.md`.

Next: wait for the lead (open questions below).

Small choices I made in the tests (for the lead):
- The test actions (`test.create_entity`, `test.create_entity_slow`, `test.fail_entity`) are inserted into the test's own `work.action_type` as `std_admin` with `applies_to_ref = true`, as P0-S04 T04 does; the foreign key needs them. Done as admin, so it does not depend on owner question 31.
- Every test has its own `stdwork_<rand>` but shares the session's `stdref`, so two tests would both write event 1 and the second would find it in `ref.applied_event` and skip it. The tests restart `work.decision_event`'s identity above `max(ref.applied_event.event_id)` before recording, and remove their own `ref.entity` and `ref.applied_event` rows afterwards (as `std_admin`).
- T01 also checks: `record()` does not commit (another session sees nothing before the caller's commit), the event row holds the `record()` arguments, and the returned ID is the row's ID. All three are in the plan's `record()` text.
- T01 picks one seeded action per flag at random (seeded `rng`), from `work.action_type` itself.
- T02 also checks `outbox_state.applied_at` is set after the first run and unchanged after the second (the `apply_pending` text).
- T04 accepts either behaviour of `apply_pending` on a handler error (raise or return): the plan does not say; the outcome is checked in the database. `last_error` must contain the handler's message ("last_error = message").
- T05: Hypothesis draws up to 20 steps of (connection 0-2, seeded action, commit now or not); all three connections commit at the end of each example.
- T06: 40-80 events with a handler that sleeps 50 ms, two processes started together. Beyond `count(*) = n` it checks both processes exit 0, every entity has exactly one row, every `applied_at` is set, and no event has a failed attempt (a second apply of the same event would fail on `ref.applied_event`'s primary key).
- T03 does not check the crash run's exit code (the plan gives none); it checks the state: `ref.applied_event` and `ref.entity` have the row, `applied_at` is NULL.

Open questions (the tests keep the plan's literal reading):

1. **Handler interface.** The plan names `register_handler` but gives neither its signature nor the handler's. The tests call `register_handler(action, handler)`. The test handlers accept any arguments and find the stdref connection (an object with `execute`), the event ID and the payload: from `event_id`/`payload` keywords, an event object or mapping with those fields, or a bare int plus a dict holding `entity_id`. A handler needs the event ID because `ref.entity.created_event_id` is NOT NULL. Options: (a) keep this tolerant reading, and the implementer documents the interface it chooses; (b) the plan fixes `register_handler(action, handler)` with `handler(ref_conn, event)`, where `event` has `event_id`, `action` and `payload`, and the tests use exactly that. I recommend (a) now and (b) in the next plan revision.
2. **Subprocess handlers in T03 and T06.** A plain `std events apply` subprocess cannot know a handler that only the test registers. Before P0-S13 no step has a handler (P0-S05 introduces none), so an event with a real action cannot be applied. The tests run `uv run python tests/contract/p0_s05/p0_s05_handlers.py events apply`: the script registers the test handlers and then calls `standard.cli.main(["events", "apply"])`, the `std events apply` code path, in its own process. Options: (a) keep this; (b) a plan change that defers T03/T06 to P0-S13 and uses `entity.seed`; (c) a new handler-module setting (a new seam, which the plan forbids). I recommend (a).
3. **`apply_pending` on a handler error: raise or return?** The plan says only "processing stops at the first failing event". T04 accepts both. The CLI must exit non-zero then (02 §4), which T03/T06 do not exercise. Options: (a) leave it to the implementer; (b) the plan says "returns an ApplyReport with the failed event; the CLI exits 1". I recommend (b) in the next plan revision, (a) for now.

Follow-up for owner decision #185 (2026-10-28, fresh test writer, Opus):

Graphs (#164): not used. The change touches only T06 and its handler module, read raw; the current applier code was found with a text search for `advisory` and `SKIP LOCKED` in `src/` (E3).

Done:
- T06 (#185): a thread polls `pg_locks` of the test's stdwork for a granted advisory lock while both processes run (at least one poll must see it); the handler log stores the applier's process ID, and all handler calls must come from 1 process.
- `p0_s05_handlers.py`: `handler_call` has a `pid` column; new helper `handler_pids`.
- `TESTS_FAIL.md` section "T06 follow-up": fails now on "no advisory lock ... in any of 250 polls"; a scratch clone with a session advisory lock before the loop passes twice; a per-event transaction lock fails twice on "handlers ran in 2 processes".
- `tests/pending.txt` unchanged: the step is accepted, and a pending line would turn the passing T01-T05 into strict XPASS failures.
- Test runs rewrote `evidence/P0-S05/sql/T06_applied_count.txt` and created `evidence/P0-S05/sql/T06_advisory_lock_and_appliers.txt`; neither is a TEST path, so both are left uncommitted for the lead.

Next: the implementer adds the advisory lock to `std events apply` (and can drop the `ponytail:` limit in `apply_pending`'s docstring); nothing else for the test writer.

Open question 4 (continues the list above). **What T06 does not check.** The plan also says "a second process waits for the lock". Whether the second process is seen waiting (a not-granted advisory lock in `pg_locks`) depends on when it starts, so T06 does not assert it; it asserts that both processes exit 0. Options: (a) keep this; (b) start the second process only after the first holds the lock and require a waiting lock. I recommend (a).

## Implementer

Graphs (#164): I did not query the graphs; the step adds one new module and a small CLI branch, and I read `src/standard/cli.py`, both `0001_core.sql` files and the locked tests directly (the test writer's graph notes above already located the helpers).

Done:
- `src/standard/events.py`: `Actor`, `ApplyReport`, `register_handler(action, handler)` with `handler(ref_conn, event_id, payload)` (a second, different handler for one action raises), `record`, `allocate_entity_ids`, `apply_pending` (`FOR UPDATE OF o SKIP LOCKED`, one event per stdref transaction, `ref.applied_event` check, returns the `ApplyReport` on a handler error), and the `STD_TEST_CRASH_AFTER_REF_COMMIT` hook (inert unless set).
- `src/standard/cli.py`: `std events apply` loops `apply_pending` until nothing is pending; a failed event exits 1 naming the event and the fix.
- No new migration: `decision_event`, `outbox_state`, `ref.applied_event` and `ref.entity_id_seq` already exist in both `0001_core.sql`.
- `tests/unit/test_events.py` (8 tests), `pyproject.toml [tool.mutmut]` selection (T01, T02, T04, T05), README (status line, quickstart).
- `pytest tests/contract/p0_s05 --runxfail`: 6 passed.

Choices the plan does not make (small, local): the crash hook exits with status 1 (`os._exit(1)`); an action with no handler registered in the process counts as a handler error (attempts + 1, stop); `last_error` is `<ExceptionType>: <message>` and stays after a later success (history).

Next: remove the `P0-S05` line from `tests/pending.txt`, run `scripts/verify.sh --cloud --step P0-S05`.

## Red team

Round 1 (Opus, risk step). Graphs (#164): graphify's report has an "events.py" community and the graft card `graft/src/standard/events.md` located `Actor`, `ApplyReport`, `register_handler`, `record`, `allocate_entity_ids`, `apply_pending`; the real lines were then read raw (one module plus a CLI branch). codebase-memory-mcp was not needed.

Done:
- Own `verify.sh --cloud --step P0-S05` in the repo and in a clean clone (both 140 passed, 7 xfailed, 0 skipped, all guards pass); `redteam/verify_rerun.*`, `redteam/verify_clean_clone.*`; tracked evidence restored.
- Throwaway refdb (`redteam/rt_up.sh`, label `rt=p0s05`), harness `redteam/atk.py.txt` with runner `redteam/rt_runner.py.txt`: ordering across processes (reproduced -> OWNER), crash hook and SIGKILL (PASS), hook values (RT-SEC-02 FAIL: `0`/`false` crash), outbox flags, append-only, D20a, hostile values, plain CLI (PASS).
- Hand-written mutants in a scratch clone (`redteam/mutants.*`): RT-GUARD-05 PASS; `AE2` (no applied_event check + ON CONFLICT) passes all 6 contract tests -> FAIL (test handler is idempotent); SURVIVORS mutmut_54 run against T03 by hand: passes, reason holds.
- Deep-profile mutation gate in a scratch clone (RT-ALL-02): kill rate 0.967, the same 3 survivors; PASS.
- `REDTEAM.md` round 1: 16 PASS, 2 FAIL (RT-SEC-02 hook truthiness; RT-S05-O3 idempotent test handler hides a missing applied_event check), 0 LIMIT, 1 OWNER (RT-S05-ORDER), 0 DEFERRED. Throwaway container removed.

Round 2 (re-check only, #153): own verify at `02f7fa5` (148 passed, 7 xfailed, kill rate 0.968). RT-SEC-02 PASS (only "1" crashes; `0`, `false`, `no`, space, empty are inert). RT-S05-O3 PASS (AE2 now fails T03 with handler calls `{1: 2}`, AE1 fails T03 on the PK, the current code passes 22/22, and `p0_s05_test.handler_call` exists only in the throwaway test refdb). RT-S05-ORDER carried as OWNER. Round 1 moved to `redteam/rounds.md`. Throwaway container removed. Graphs: not needed (the diff since round 1 is 4 files, read raw).

Next: nothing; a round 3 is not needed (no FAIL open).

Open questions: none beyond the OWNER row (ordering under SKIP LOCKED).

Round 1 fix (RT-SEC-02): the crash hook fires only on exactly "1" (`events.crash_requested`); unit tests `test_crash_hook_fires_only_on_exactly_1` (subprocess; failed before the fix for "0", "false", " ") and `test_crash_requested_reads_exactly_1`. verify.sh passed at the round-1 commit, kill rate 0.968.

## Implementer (follow-up #185)

Graphs (#164): not used; `apply_pending` has two callers, found with grep: `cli.py::events_command` and `refdata/stage.py::apply_until_done`.

Done:
- `events.take_applier_lock(work_conn)`: `pg_advisory_lock(hashtext('std.events.apply'))` on the stdwork connection, a session lock held until the connection closes. `cli.py::events_command` calls it before its loop. The ponytail note in `apply_pending` (order holds per process) is replaced by one naming the lock.
- `tests/unit/test_events.py`: `test_take_applier_lock_holds_until_the_connection_closes` and `test_std_events_apply_waits_for_the_applier_lock` (the second fails without the cli call: the event was attempted while the lock was held).
- `pytest tests/contract/p0_s05 tests/unit`: all pass, T06 included.

Open question for the lead: `refdata/stage.py::apply_until_done` (used by `std refdata load`) runs the same loop without the lock, so a load running beside `std events apply` can still apply a later event first. The plan (10-phase-0.md P0-S05) names only `std events apply`; I did not change `stage.py` (P0-S07 code, not testable here without releases).

## SEED-EVENTS (agent), 2026-11-09 (unfinished: usage limit)

Owner decision SEED-EVENTS (a) "Normal IDs" (HANDOFF.md, Owner questions). Graphs: not used (the files were named in the brief; grep found the rest).

Done (committed as `WIP TEST P0-S05`):
- `tests/contract/p0_s05/test_p0_s05_events.py` T01: reads the (events, outbox) counts before `record()` and asserts the deltas (+1/+0, then +2/+1); selects the recorded row by action and subject_id, not "the only row". Every old check is kept.
- `tests/contract/p0_s05/p0_s05_handlers.py::prepare_work_db` and `tests/unit/test_events.py::connections`: the identity restarts above the larger of max(applied_event) and max(decision_event); the cleanup deletes only `applied_event` rows for events at or above that start.
- `tests/unit/test_refdata_stage.py::test_a_failing_activation_...`: the failing event number is read from `decision_event` (`release.activate`) instead of the literal "event 3".
- ruff check and format pass on the four files.

L3 proof (server clone C, `p0_s05 p1_s01 p0_s04 p0_s07 p0_s12 p0_s15 p1_s02 tests/unit`, with the migration's negative IDs replaced by normal IDs in the clone's working copy only, uncommitted):
- Old tests, normal IDs: 19 failed, 486 passed. 17 related: P0-S05 T01, T02, T03, T04, T06; P0-S15 T02; 10 in `tests/unit/test_events.py`; `test_a_failing_activation_...` (`event 15 failed`, test expected 3). Causes: `UniqueViolation decision_event_pkey (event_id)=(1)`, and `record() committed by itself` (T01). 2 unrelated (p0_s12 T06: vocab YAML missing; p0_s12 T02: `release wikidata/<date> missing`).
- Changed tests, same migration: 3 failed, 502 passed. The 3 are unrelated: the same 2 p0_s12 tests, and `tests/unit/test_refdata_live.py::test_head_size_counts_a_zero_content_length_as_unknown` (`httpx.ConnectError: Connection reset by peer`, a network test; it passed in the first run, so it is flaky, not caused by this change; not re-run).
- Logs on the server: /tmp/seed-before.keep, /tmp/seed-after.log.

Not checked: tests that use `refdb_loaded` (p0_s13, p0_s14, p0_s17, p1_s05); read statically, they filter by action or use `min(event_id)`, no fixed event number found.

Next step (exact):
1. Append a dated section with the L3 lines above to `evidence/P0-S05/TESTS_FAIL.md`; commit it with subject `TEST P0-S05: ...` if the WIP commit is to be tidied (WIP commit holds the test changes).
2. Commit `IMPL P1-S01: seed events take normal identity IDs`: in `src/standard/migrations/stdwork/0004_bindings_values.sql` drop `event_id` from the INSERT column list, drop `OVERRIDING SYSTEM VALUE` and `-row_number() OVER (...)` (SELECT starts at `'system'`), delete the 3 comment lines about IDs -1..-12; keep one event per entity type. Update `evidence/P1-S01/progress.md` (the "negative IDs" decision line is superseded by SEED-EVENTS (a)).
3. Clone C: `git checkout -- src/standard/migrations/stdwork/0004_bindings_values.sql` (it holds the uncommitted experiment edit), sync by bundle, run the server pytest line from the brief (p0_s05 p1_s01 p0_s04 unit), then `bash scripts/guards/run_all.sh --cloud $(git merge-base origin/main HEAD)` on the laptop. Do not push.
