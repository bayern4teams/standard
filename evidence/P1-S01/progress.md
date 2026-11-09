# P1-S01 progress

## Test writer + implementer (one agent, PROCESS-1)

Graphs: not used (the task is one SQL migration; files read directly: stdwork/0001, 0003, stdref/0001, 0005-0007, p0_s04/p0_s15 tests).

Done: tests T01-T05 (T05 = std_app grant test, decision P0-S15-Q (3)); L3 in TESTS_FAIL.md.

Choices the plan leaves open (small, recorded here):
- Seed event: one `policy.change` event per entity type (subject_kind 'policy', subject_id = the type code, actor 'system', actor_type 'system'), so every policy row has its own event. T04 does not count events.
- Grants of the new work tables to `std_app` (the plan gives none; 0001 grants only tables that existed then, 0003_merge_suggestion sets the precedent): SELECT, INSERT, UPDATE on the mutable tables; SELECT, INSERT on `candidate_rejection` and `match_policy_version`.
- The plan names the file `0003_bindings_values.sql`; MIGRATION-NUM (a) gives `0004_bindings_values.sql`.

## Implementation

Done: `stdwork/0004_bindings_values.sql` (the plan's SQL verbatim, seed, grants), `stdref/0008_public_api_std_app.sql`.

Server, 0be281cfc: `p1_s01 p0_s04 p0_s05 p0_s15 tests/unit`: 407 passed, 1 failed. The failure is the locked `p0_s05 test_P0_S05_T01`, which asserts `(0, 0)` events/outbox rows in a freshly migrated stdwork (line 111, `COUNTS_SQL`); P1-S01 T04 needs the seed event in that same stdwork. Two locked tests contradict: not mine to fix (L1). Options: (a) TEST P0-S05 change: T01 compares counts against a baseline read before `record()` (rec.); (b) seed the policy at first use, not in the migration, and change P1-S01 T04 to run the seed first.

Open points for the lead (A1):
- **Seed events take negative IDs (-1..-12, OVERRIDING SYSTEM VALUE).** With normal IDs 1..12 every new stdwork starts with 12 events, and the locked helpers of P0-S05 (`prepare_work_db`: `ALTER ... event_id RESTART WITH max(applied_event)+1`, which is 1) and the unit test helper `connections()` in tests/unit/test_events.py collide on `decision_event_pkey` (measured: 10 unit failures); test_refdata_stage expects "event 3". Options: (a) negative IDs, as built (rec.: no locked test changes; the identity never collides); (b) normal IDs, and the lead changes the P0-S05 helper and unit tests to restart above `max(event_id)`; (c) one seed event instead of 12 (still shifts IDs, so (b) is needed too).
- **Two tests/unit edits (non-weakening):** test_events reads only its own action's events; test_public_api_sql expects `std_app` EXECUTE on resolve = True (was False; the grant is the decision P0-S15-Q (3)).
- Not run: the other contract tests that use work_db with events (p0_s07, s12, s13, s14, s17); they filter by action in the code read, but this is not measured.

## SEED-EVENTS resolved (owner, chat, 2026-11-09: "(a) Normal IDs")

The two contradiction points above (locked P0-S05 T01 and the negative seed IDs) are closed. `stdwork/0004_bindings_values.sql` seeds the 12 `policy.change` events (one per entity type, actor system, reason unchanged) with normal identity IDs: no `OVERRIDING SYSTEM VALUE`, no negative row numbers. The P0-S05 tests and unit helpers were adapted in 38ca58c and 5fa49e7 (baseline counts, restart above `max(decision_event)`, the activation event number read from the table); see `evidence/P0-S05/progress.md` and `TESTS_FAIL.md`.
