# P1-S06 progress

### STATE

- Done: tests written (`tests/contract/p1_s06/`: T01-T06 and extras X01-X04), `MUTATE.txt`,
  `P1-S06` in `tests/pending.txt`, ruff clean.
- Running: nothing yet.
- Next: bundle, upload, ff-merge in `~/std-run/standard-b`, run `tests/contract/p1_s06` for L3
  (log `~/std-run/b-s06-test-1.log`), write `TESTS_FAIL.md`, run the guards, final TEST commit.

## Test writer

Graphs (E1): not used. The step is one new module over known tables; I read `20-phase-1.md`
P1-S06, the stdwork migrations `0001` and `0004`, `events.py`, `cli.py`, `profile.py` (how
`source_db` is written) and the helpers of p1_s02, p1_s04 and p1_s05 directly.

### Choices

1. **Reference data: planted in the plain `refdb`, not the loaded `refdb_loaded`.** Every value
   needs a known outcome and the run, not the matcher, is under test (P1-S05 covers the matcher on
   the loaded data). Planted `skill` entities with trusted names give exact counts, and the tests
   avoid the 35+ minute seed. The CLI is another process, so the rows are committed (unique names
   per test) and deleted again at the end. The helpers of `p1_s05_world` were not imported: they
   work in rolled-back transactions, which the CLI cannot see, and test folders are self-contained
   (every `p1_sNN_world` is imported only by its own folder).
2. **Binding by SQL**, as `p1_s02` does (a `source_db` row as `std profile run` writes it and a
   confirmed `skill` atomic binding): the pty confirmation of P1-S03 adds nothing to a run test.
3. **T03 "alias handler".** The handler is not built in Phase 1 (`alias.add` is a P2 action, `events.py`
   has no handler). The test does what it would: an applied `alias.add` event in `work` (with its
   `outbox_state` row), a trusted global name in `stdref`, and the event ID in `ref.applied_event`.
   The event ID is set above every ID in `ref.applied_event` (the session's `refdb` is shared, and
   the fingerprint reads `max(event_id)`); the identity sequence is moved past it.
4. **"Events for alias, entity and merge actions"** (step 3): `ref.applied_event` has no action
   column, so the implementer must read the action from `work.decision_event` by event ID. The tests
   plant a real `alias.add` event for this. A fingerprint that reads `ref.applied_event.result`
   would not see it.
5. **T01 "no new events"** is read literally: the second run adds no row at all to
   `work.decision_event` (no run-level event either). T05 reads the same way: after the alias event
   of the test, the second run adds exactly one event (the changed value).
6. **T04** starts two real processes. The source has 150,000 distinct values so the first run holds
   the lock for seconds; the second starts only when `pg_locks` shows the lock of step 2. The extra
   X04 holds `pg_try_advisory_lock(hashtext('std.run'), binding_id)` itself, so the "already active"
   rule is also tested without timing. The message is the plan's "run already active for binding"
   (substring match).
7. **`run.counts` format** is not named by the plan (X01). The test reads the number of a state at
   the top level or one level down (`{"resolved": 8}` or `{"states": {"resolved": 8}}`); a state
   with no value may be absent.
8. **`--tiers N`, N in 1-3** must exit non-zero with "tier N arrives in Phase 2" (X03); `--tiers 0`
   is the explicit default and gives `run.tiers = [0]`.
9. **Blank values** are decision values (`norm_value ''`, one distinct value for all blank
   spellings, P1-S02 choice 3), and `invalid` rows are reused (step 5): counted in N.
10. **Fingerprint** (X02): the tests check that it is a 64-digit sha256 hex string, that every
    mapping row written by a run carries its run's fingerprint, and that it changes with a new
    policy version and with an applied alias event. The exact hash input is not testable (the
    serialization is not specified).

### What the implementer must know

- `std run --binding ID [--tiers 0]` in `cli.py::run_command` (the parser takes `--binding`; it
  needs `--tiers`). Today it exits 3 "not implemented".
- Rows the tests read: `work.run` (status `done`, `tiers = {0}`, `matcher_calls = {"tier0": n}`,
  `counts`, `ref_fingerprint`, `finished_at`), `work.value_mapping` (one current row per value;
  closing sets `valid_to`; `event_id` of the matching action), `work.decision_event` (actions
  `mapping.auto_approve` for `resolved`, `suggestion.record` for every other state, one per row).
- The run reads reference data as `std_app`; the tests plant `skill` entities with `name_type =
  'alias'` and `trusted = true`, so the method of a resolved value is `tier0.alias`.
- A decision that did not change writes no row (T03, X02: the other values keep their `mapping_id`).
  A consequence the plan leaves open: such a row keeps its old fingerprint, so its value is
  re-evaluated again on the next run whenever the current fingerprint differs from it. The tests do
  not pin a fourth-run count.
- The run must not leave a `work.run` row with status `done` when it is refused (lock held, or
  `--tiers 1`).

### Open questions for the lead

1. Lock the M marking? The table marks no test M, so `MUTATE.txt` lists no module and the mutation
   gate passes without mutmut. Recommendation: mark T01 and T03 M and list `match/pipeline.py`.
2. Event action of an `invalid` mapping: the plan says `suggestion.record` for every state other than
   `resolved`; the tests follow it.
3. Does a run write a run-level event (subject_kind `run`)? The tests say no (choice 5).
