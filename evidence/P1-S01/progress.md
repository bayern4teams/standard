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

## Test writer (round 2, owner F1/F2, 2026-12-03)

Graphs: not used again — the task is three SQL-level guarantees on tables whose DDL I read
directly (`0003`/`0004` plan text + `0017`), no structural code exploration needed.

Done:
- `tests/contract/p1_s01/test_p1_s01_migration_0018.py`: three tests for the owner decisions
  #284 (2)/(3) — F1 `valid_to >= valid_from` CHECK, F2 cross-binding `raw_variant`,
  F2 dangling `part_value_ids`. Only the `work_db` fixture (fresh stdwork on the `refdb`
  container, as in test_p1_s01_schema.py); no `refdb_loaded`, no reference-world load.
- L3 proved locally: `PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest
  tests/contract/p1_s01/test_p1_s01_migration_0018.py -q` → 3 failed, each at the first hostile
  write with `DID NOT RAISE` (the DB still accepts the row). Log: ~/std-logs/q1-p1s01-test.log.
  Rows in TESTS_FAIL.md. `P1-S01` added to tests/pending.txt.

Choices the owner text leaves open (recorded here):
- F1 tests pin `CheckViolation` (the decision names a CHECK explicitly); the valid_to==valid_from
  boundary is asserted ACCEPTED because the decision spells ">=".
- F2 tests accept any IntegrityError or RAISE (mechanism not pinned, per task): FK, CHECK or
  guard-trigger all pass; the correct writes (own-binding variant, real ids, empty array +
  'unclear') must stay accepted.

Next: implementer writes `stdwork/0018_*.sql`; then remove P1-S01 from pending.txt at the step's
green run.

Open questions for the lead: none.

## Test writer (P0-S12 question 18 follow-up, owner #291-Q3, 2026-12-05)

Graphs: not used — two count pins + one membership pin, files read directly.

Done:
- `test_P1_S01_T04_policy_seed`: the two `== 12` pins widened to 13 (stdref/0011 added
  employment_type as the 13th entity type, owner #291 Q3 2026-12-03). T04 was red BEFORE this
  commit at `13 == 12` (~/std-logs/q3-emp-p1s01-t04-red.log); those two asserts go GREEN with the
  pin change alone and no code change — legitimate test retarget per the owner decision, the
  same-batch precedent is a1287bc (TEST commit touching only pins/docs) and fd3c817.
- New policy-row proof: T04's set-equality vs `ref.entity_type` now demands the
  employment_type row, and `tests/unit/test_match_policy_view.py` pins
  `len(rows) == 13` plus `"employment_type" in {entity_type ...}` on `work.match_policy` —
  mirroring how T04 pins 0004's seed (one row per type, own `policy.change` event).
- L3 for the NEW assertion (pre-IMPL): both tests red on the missing stdwork policy row
  (`employment_type` extra in the ref set; 12 != 13 on the view) —
  ~/std-logs/q3-emp-followup-red.log. No pending.txt line (P1-S01 not pending; step stays
  green-run-scoped).

Next: implementer — stdwork migration seeding the employment_type policy row + event (0004
pattern). No open questions.

## Implementer (P0-S12 question 18 follow-up, owner #291-Q3, 2026-12-05)

Graphs: not used — one seed migration mirroring 0004, read directly.

Done: `stdwork/0020_employment_type_policy.sql` — one `policy.change` event (actor system,
reason unchanged from 0004) + `match_policy_version` version 1 for employment_type, normal
identity id per the SEED-EVENTS resolution; no grants (0004 granted the tables). Closes
evidence/P0-S12/progress.md question 18. Green run (PYTEST_XDIST_AUTO_NUM_WORKERS=1):
`tests/contract/p1_s01 tests/unit/test_match_policy_view.py tests/contract/p0_s12
tests/contract/p0_s04` -> 1 failed, 29 passed; the failure is p0_s12 T02 Wikidata, parked per
#292 with byte-equal `release wikidata/<date> missing` baseline. Safety units
`test_migrate.py test_events.py` (event-id shift from the 13th seed event): 42 passed
(~/std-logs/q3-emp-followup-{impl,units,guards}.log). No schema-version/migration-count pins
broke: p0_s04/test_migrate compute expectations from the files on disk. Guard
`run_all.sh --cloud $(git merge-base origin/main HEAD)`: all pass; repo `mypy --strict src/`
has one pre-existing error in `cli.py` (gleif_merged) from the sibling P3-S05 work, not mine.

Handoff: nothing left for this follow-up; step acceptance stays with the red team/lead.
