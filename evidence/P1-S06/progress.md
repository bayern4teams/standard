# P1-S06 progress

### STATE (implementer)

- Done: `src/standard/match/pipeline.py`, `std run --binding ID [--tiers 0]` in `cli.py`,
  `standard.__version__` (`importlib.metadata`), `tests/unit/test_run_tiers.py`; ruff, mypy clean.
- Running: nothing.
- Results: p1_s06 + unit 456 passed (`b-s06-impl-1.log`). Regression: p1_s02 + p1_s04 passed and p1_s05
  had 8 seed-timeout errors in its world fixture (`b-s06-impl-2.log`, 76 passed); p1_s05 re-run alone:
  19 passed (`b-s06-impl-3.log`). Guards exit 0.
- Next: nothing; final commit made.

## Implementer

Graphs (E1): not used (codebase-memory hook output only); I read `tier0.py`, `stream.py`,
`events.py`, `confirm.py`, `cli.py` and the stdwork `0004` migration directly. No new migration: the
tables, actions (`mapping.auto_approve`, `suggestion.record`) and grants already exist.

Choices (lead decisions 1-3 followed):

1. **Action for the fingerprint** is read from `work.decision_event` (families `alias`, `entity`,
   `merge`) for the newest IDs of `ref.applied_event`, newest first in chunks of 1000.
2. **Unchanged decision keeps its old fingerprint** (known limit, `ponytail:` comment in code): a
   non-final value is evaluated again on every run whose fingerprint differs from its old one, until
   its decision changes.
3. `standard.__version__` did not exist; it is `importlib.metadata.version("standard")`.
4. Fingerprint input: sorted active release IDs, newest event, the current policy version number of
   the type, `__version__`; sha256 of the sorted-key JSON.
5. `match_type`: `exact` for `resolved`, `none` for the other states (plan names no value). `tier` 0.
6. `run.counts` = `{"distinct_values": n, "new_values": k, "states": {state: n}}`, counted from the
   current mappings of the binding after the run.
7. Values with `occurrences = 0` (left the source) are evaluated like any other: the plan selects
   by mapping state only.
8. Event per value: `reason` = the decision's reason, `payload` = state and method; evidence empty.
9. A run that fails after the lock sets `work.run.status = 'failed'` with the error and exits 1;
   a refused run (lock held, `--tiers N`) writes no `work.run` row.
10. The lock is held by the work connection (session lock) until it closes; the run row is inserted
    after the lock. Batches of 5,000 values, one transaction each (events and mappings together).
11. `--tiers` takes `0` or a comma list; any tier other than 0 exits 1 with "tier N arrives in Phase 2".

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

## Red team (round 1)

Graphs (E1): not used (no indexed graph project for this cwd); `pipeline.py`, `cli.py`,
`confirm.py`, both contract files, `p1_s06_world.py`, `support/cli.py`, migrations 0001/0004 and
the plan section read directly.

- Done: contract suite re-run solo (`10 passed in 179.42s`, `redteam/raw_contract_rerun.txt`);
  5 own probes written and green (`redteam/test_rt_p1s06.py`, `raw_probes_run4.txt`): RT06-01
  unconfirmed-binding/tier edges (D8/RULE-05), RT06-02 hostile raw values (SQLI-02, byte-exact),
  RT06-03 SIGKILL between committed batches (atomic batches, X1.1 after crash: run2 15018, run3
  0 calls), RT06-04 final-reuse + counts + event/state SQL, RT06-05 the `entity_split` skip of
  the current head; gate run by me (vacuous, `mutation.json` added); RT-ALL-03..06 checked;
  `REDTEAM.md` written: 12 PASS, 0 FAIL, 0 LIMIT, 0 OWNER, 3 DEFERRED.
- Next (round 2 if asked): the 3 DEFERREDs (clean clone + full verify.sh on freed disk;
  run-vs-review-pull with the review stack); re-check of my own findings 1-2 if the lead acts.
- Open questions for the lead: finding 3 (M-marking of T01/T03 for `pipeline.py`, unanswered
  since the TEST round) and finding 2 (a lead `verify.sh --cloud --step P1-S06` run to write
  `verify.json`).
