# P3-S07 progress

## Test writer

- Graphs: not used (surface read from `cli.py` and the P1-S04, P1-S08, P1-S09, P1-S12, P2-S07, P3-S04 and P3-S05 test helpers
  directly).
- Scope (owner, 2026-11-15): embedder, reranker and decision model are not available. No test of this step needs one (values are mapped
  by tier 0, which is lexical, or by a reviewer), so none is blocked-owner and nothing is skipped. G-SRC (no input source databases):
  every source is a test container (`src_pg`, `src_ch`, or a PostgreSQL container the test starts and stops itself in T03); the plan
  needs no real source database, so nothing is skipped for it.
- Rule (lead, 2026-11-17): decide only from the plan text of P3-S07; where it is silent, no test and an owner item below.
- Tests in `tests/contract/p3_s07/`: `test_p3_s07_propagate.py` (T01 and T02, one test per database: PostgreSQL and ClickHouse),
  `test_p3_s07_pending.py` (T03, T05), `test_p3_s07_pit.py` (T04). Helpers: `p3_s07_world.py` (fresh stdref with planted `skill`
  entities, a PostgreSQL or ClickHouse source with a confirmed binding, review plumbing, the `std entity at` reader); `conftest.py`
  puts the P1-S04, P1-S08, P1-S09, P1-S12 helper folders on `sys.path`. T01 has the marker `review` (Argilla).

### Owner items (the plan is silent; the test makes the smallest choice, or none)

1. **When the source is read.** The plan says the command "ends by calling `propagate`" and T01 says "no extra command". The tests read
   the source right after `std review pull` or `std entity merge` ends: no `std events apply` and no `std writeback apply` in between.
   For a merge this means the command applies the outbox before it propagates (the survivor is in the redirect).
2. **Command surface.** `std review pull --type skill` (P2-S07), `std entity merge --from A --into B --reason R --actor NAME
   --actor-type human` under a terminal (P3-S05 surface), `std writeback apply --pending` (no `--binding`; T03), `std entity at
   --binding B --value V --date D` (`--date` is an ISO 8601 timestamp with offset; `--context` is not tested).
3. **`std entity at` output.** The plan names no JSON key. The tests only require valid JSON on stdout and read it key-agnostic: the
   entity IDs, event IDs and name texts anywhere in the document. Entity IDs start at 5,000,001 and event IDs at 7,000,001 (the test moves
   both sequences) so a number cannot match by chance. Not tested: which key holds the entity as written and which the survivor; the
   output for a date before the first mapping; `--context`; the Python function ("the same function is used by the tests": no name).
4. **T04 against P3-S05.** P3-S05 closes the mappings of the merged entity and opens them on the survivor (method `propagation`). T04
   says "t2+ε → E2 written, survivor E3". The test requires that E2 and E3 both appear in the answer at t2+ε (the redirect chain) and that
   the merge event is among the events; it does not say which of the two is "as written". The owner should say whether the entity as
   written at t2+ε is E2 (the pre-merge mapping) or E3 (the mapping row the merge opened).
5. **How a review changes a tier-0 mapping (T04).** The plan says "t1 review changes it to E2" but a review item exists only for values in
   `needs_review`, `ambiguous` or `unresolved`. The test writes the rows a review pull would write (event `review.approve` by a human,
   the old mapping closed and the new one opened at one instant) with its own SQL, so T04 needs no Argilla. The exact instant t1 is
   asked too (half-open rule `valid_from <= D < valid_to`).
6. **The `writeback.apply` event.** One event per binding made by the command (not one per value); its payload holds the binding ID and
   the ID of an event the command made (the trigger), as an integer or its decimal text. The plan names no payload key.
7. **`work.writeback_pending` (T03).** The test stops the source before the command; it requires one row, the binding, with a non-null
   `since` and a non-empty `reason`, and no row after `--pending` has written the binding. The plan names no exit code for a command
   whose write-back failed (the test does not check it) and says nothing about removing the row (the table has no other column).
   The plan names the migration `stdwork/0011_writeback_pending.sql`, but 0011 is `0011_ai.sql` and 0015 is the last: the
   number is stale; the test checks the table by name only (migrations in tests are not allowed).
8. **T05, mode R.** Proof for PostgreSQL only (03 §10: `pg_stat_user_tables` counters, `information_schema.columns`, the rows), plus
   0 rows in `work.write_batch` for the binding, plus "stdwork only" (case-insensitive) in the output of the merge. A ClickHouse proof
   is not written (the plan row names no database). Whether a `writeback.apply` event exists in mode R is not asserted.
9. **T01 candidates.** The values have no tier-1 suggestions (the reviewer picks `other_entity` with an ID, as in P2-S07). Whether a
   push of a value with no candidate is allowed is not said in the plan; it is how the plan reads (the candidate list is the top k, which
   may be empty).
10. **Not tested** (the plan names it, its table has no row, or it depends on another step): propagation after `release apply` impact
    decisions and after `entity split` reviews (P3-S06 has its own tests); in-place corrected values following propagation (D17, "a new
    name or entity writes the new chosen name, with history"); the daily cron; propagation of several bindings in one command; mode W
    ClickHouse; retry of a failed propagation after the second `--pending`.
11. **Mutation gate.** The plan names `writeback/propagate.py` and `entities/pit.py` (core) but marks no test M; `MUTATE.txt` lists no
    module (03 §6), so the gate gives no coverage of the two modules (as for P3-S04 and P3-S05). Marking a test M changes the plan.

### Done

- 7 tests (T01 pg and ch, T02 pg and ch, T03, T04, T05); ruff and the test guards pass locally; failures proved on the server (see
  `TESTS_FAIL.md`).

### Next

- Nothing; the implementer starts from here.

## Implementer

- Graphs: not used (the code that the tests exercise was read directly: `writeback/`, `entities/merge.py`, `review/queue.py`,
  `release/apply.py`, `cli.py`).
- Done: `writeback/propagate.py`, `entities/pit.py`, migration `stdwork/0016_writeback_pending.sql` (the plan's 0011 is taken; 0016 is
  the next free number; it changes the refdb cache key), `std writeback apply --pending`, `std entity at`, `trigger` threaded through
  `ddl.apply` -> `pg.write_back` / `ch.refresh` -> `pg.record_batch`; `propagate` called at the end of `review pull`, `entity merge`,
  `release apply`. `tests/unit/test_cli.py`: the unbuilt-command case `entity at` became `ops orphan-check`.
- Done: server runs (p3_s07 7 passed with --runxfail; test_cli, p3_s04, p3_s05, p3_s06 72 passed), guards 8 pass. Report in .handoff/P3-S07.impl.md.

## Red team round 1

- Graphs: not used (diff of 6bfa97d read directly; `pg.py::write_back`, `ddl.py::apply`, `queue.py::pull`, `merge.py::merge` read for the flow).
- Done: contract run (7 passed), 11 own probes on the server (`evidence/P3-S07/redteam/rt_probe_s07.py.txt`, outputs `probe-out.log`): hooks, idempotency, modes D/W/R, in-place,
  source down, never-recovering binding, concurrency, crash mid-chunk, interrupted batch, scale (300k values), `entity at` boundaries and formats, migration 0016.
  REDTEAM.md: 18 pass, 4 fail (F1, F2 high; F3, F4 medium), 2 limit, 1 owner, 1 not run.
- Next: round 2 re-checks F1 to F4 only. Not run: a ClickHouse source failing inside `ch.refresh`, and a command changing two bindings with one failing.

## Implementer, red team round 1 fixes

- Graphs: not used (read propagate.py, pit.py, pg.py, ddl.py directly).
- Done: F1 per-binding advisory lock in `propagate` and a clear that only deletes a row not re-marked since the run started; F2 `pg.write_back`
  sets a stale open batch `failed` and starts a new one (`batch_is_current`); F3 pending row marked before the write; F4 `pit.at` reads a
  naive datetime as UTC (owner item: plan-silent). No migration. Server: 6 new tests, p3_s07 + unit 570, p3_s05 + p3_s06 24 passed.

## Red team round 2

- Graphs: not used (diff def4052 and 6b02ab3, call sites of `propagate`, `pg.py`, `ch.py`, `undo.py` read directly).
- Done: re-run p3_s07 (13), p3_s05 (13), p3_s06 (11), p1_s09 (17), p1_s12 (12) on the server; probes `redteam/r2_probe_s07.py.txt` (concurrency, re-mark, crash and resume, 15k-row
  scale, real `waiting_vacuum`, in-place crash and undo, two bindings, ClickHouse refresh failure, `entity at` formats). REDTEAM.md round 2: 12 pass, 0 fail, 1 limit, 1 owner.
- Open: the pending row is still written after the mapping commit (R2-13, OWNER); minor F10 to F12.

## Test writer — owner decision #285 item 9 (one shared 60 s lock-wait helper), 2026-12-03

- Graphs: not used (no codebase-memory project indexed for this path; the lock waits were located by `grep -r pg_advisory_lock/pg_locks` over `src/` and read directly: `ops/backup.py`, `cli.py`, `writeback/propagate.py`, `events.py`, `review/queue.py`, `db/migrate.py`).
- Done: new files only — `tests/contract/p3_s07/test_p3_s07_lock_timeout.py` (LW01–LW04) and `tests/unit/test_lock_wait.py` (LW05–LW07); the step stays out of `tests/pending.txt` (accepted step, the P1-S01 round-2 precedent a1287bc: pending is not reopened; LW03/LW04/LW07 pass today as pins, no XPASS risk). Failure rows in `TESTS_FAIL.md`.
- Holder identity pinned: the holder's server backend pid (`pg_backend_pid()` on the holder's own session). Nothing in the code records a run id for a lock holder, so the pid is the only observable; the assertion is mechanism-loose — the LAST stderr line, the only line mentioning "retry" (ci), containing the pid and "lock", nonzero exit, gave up within 2–25 s of the injected `STD_LOCK_WAIT_S=2`. No test waits 60 s.
- Knob proposed to the implementer (smallest): one `Settings` field `std_lock_wait_s: int = Field(60, ge=1)` plus ONE shared helper that (like `backup()` F10) sets `lock_timeout` to the knob and `client_connection_check_interval` to 1 s, runs the blocking lock SQL, and on `LockNotAvailable` prints a one-line stderr error naming the lock, the holder's pid (`pg_locks` on the same advisory key joined to `pg_stat_activity`) and "retry later", and exits nonzero. Sites found: `backup.writer_lock`'s shared wait (`SHARED_SQL`), `propagate` per-binding `LOCK_SQL` (the REDTEAM R2-5 LIMIT, the worst offender), `events.APPLIER_LOCK_SQL`, `review/queue.PULL_LOCK_SQL`, `db/migrate._LOCK`. Excluded (decision): `backup.LOCK_SQL` itself — LW03/LW07 pin its exit-6 and 3600 default against the helper. Non-waits untouched: the `pg_try_advisory_lock` sites (`writeback/pg.py`, `match/pipeline.py`, `bench/harness.py`).
- Open question (for the lead): for the per-binding `propagate` loop the decision's "one-line error" is ambiguous — exit nonzero with that line, or keep the per-binding style (fold into `work.writeback_pending` and continue)? LW01/LW02 pin only the CLI-level waits; the propagate wait is not contract-pinned (it needs the full source world; R2-5's probe shape suffices once the behavior is decided).
- Next: the implementer adds the field and the helper and routes the five waits through it; LW01/LW02/LW05/LW06 must go green and LW03/LW04/LW07 must stay green.

## Implementer — owner decision #285 item 9 (shared 60 s lock-wait), 2026-12-03

- Graphs: not used (no codebase-memory project indexed for this path; the five wait sites named in the Test writer section were read
  and edited directly, plus every caller of `take_applier_lock` and `migrate`).
- Done: `Settings.std_lock_wait_s` (`STD_LOCK_WAIT_S`, `Field(60, ge=1)`, `.env.example` line) and ONE shared helper
  `src/standard/db/lockwait.py::acquire` (like `backup()` F10: sets `lock_timeout` to the knob and
  `client_connection_check_interval` to 1 s, runs the blocking lock SQL; on `LockNotAvailable` prints ONE stderr line naming the lock,
  the holder's server backend pid (`pg_locks` on the advisory key, `hashtext` compared masked to unsigned `oid`, joined to
  `pg_stat_activity` of the same database) and "retry later", and exits 1 — via `SystemExit`, so a command handler's redacted-failure
  `except Exception` cannot fold it; `lock_timeout` is reset to 0 after a successful wait). Routed: `writer_lock`'s shared
  `std.global` wait, `propagate`'s per-binding `LOCK_SQL`, `events.take_applier_lock` (all six callers pass `settings`; the unit
  tests' one-arg call keeps working with the documented 60 s default and no holder lookup), `review/queue.pull`'s `PULL_LOCK_SQL`,
  `db/migrate._LOCK` (`migrate` gained `lock_wait_s: int = 60`, the CLI passes the knob). Try-lock sites untouched. Backup excluded:
  `backup.LOCK_SQL`'s own wait and exit-6 path unchanged (LW03/LW07 pins).
- Reading of the open question (lead, propagate loop): owner wording — the CLI command exits nonzero with the one-line error, no
  silent fold into `work.writeback_pending` and no continue; the `STARTED` row written before the wait stays, so
  `std writeback apply --pending` is the retry.
- Done: locked files green — `tests/unit/test_lock_wait.py` + `tests/contract/p3_s07/test_p3_s07_lock_timeout.py` 7 passed (15 s).
  Touched suites green — the gate run (`-m "not slow"` over unit lock_wait/events/cli/config/migrate + contract p3_s07 + p3_s09):
  **153 passed**, junit `~/std-logs/impl-p3s07-lock.xml`. ruff + format + mypy --strict clean.
- Pitfall: with `STD_GPU_API_KEY` / `STD_GPU_MAX_RETRIES` / `STD_DECISION_*` set in the calling shell, two config/cli unit tests
  fail (OS env beats the tests' `.env`); run the gate with them unset.
- TIMEOUT_KILLED (logged `~/std-logs/impl-p3s07-timeout.log`): the full serial `-m "not slow"` over `tests/` was still at 5%
  after ~35 min (container-session boot plus several-minute refdata-load tests) — killed per the 10-min cap, never silent.
  Two tests fail in that selection at HEAD too, proved pre-existing on a clean `0361b48` worktree: `p0_s01 T12` (synthetic-repo
  guard table; all its inputs are locked tests/guards my commit does not touch) and `p0_s02 T06` (the
  `normalization-libpostal:latest` docker image is absent from this machine).
- Next: nothing; the red team starts from here.

## Test writer — owner decision 2026-11-18 item (10) (reject naive `--date`), 2026-12-05

- Graphs: not used (no codebase-memory project indexed for this path; the parse path was located by
  `grep -n "entity" src/standard/cli.py` and read directly: `--date` is `type=datetime.fromisoformat`
  in `build_parser`, and `entity_command` hands the aware/naive datetime to `pit.at` — today a naive
  timestamp or date only is ACCEPTED and read as UTC, the behavior the owner rejected).
- Done: new ids only in `tests/contract/p3_s07/test_p3_s07_pit.py` (T04 renumbered untouched):
  `test_P3_S07_T04D_naive_timestamp_without_an_offset_is_rejected`,
  `test_P3_S07_T04E_date_only_without_an_offset_is_rejected` (exit nonzero, exactly one stderr line,
  it contains "offset" and the decision's example `2026-11-18T10:00+01:00`, stdout empty, no
  traceback), and the accepted-half pin `test_P3_S07_T04F_dates_with_an_explicit_offset_still_answer`
  (`Z` and `+01:00` texts answer exactly what the aware `entity_at` helper answers — no such text-form
  pin existed; T04/F4 only ever sent `+00:00`). Mechanism-loose: only the CLI contract is pinned, not
  where the date is parsed. The two F4 red-team tests in `test_p3_s07_redteam1.py` pinned the
  REJECTED behavior ("answers", plan silent); the decision supersedes the silence, so they are
  flipped in place, ids renamed `..._answers` -> `..._is_rejected` (old ids noted in the docstrings),
  and each additionally pins that the explicit-offset answer is unchanged.
- Red: `pytest tests/contract/p3_s07/test_p3_s07_pit.py tests/contract/p3_s07/test_p3_s07_redteam1.py
  -k "T04D or T04E or T04F or F4" -q -p no:randomly` at this commit -> `4 failed, 1 passed in 24.82 s`
  (`~/std-logs/q1-entityat-red.log`). All four fail `assert (0 != 0)` — the naive forms exit 0 today,
  the missing behavior, not a fixture or typo; T04F passes today as a pin (no XPASS risk).
- pending.txt: NO new line — P3-S07 is an accepted/closed step (round-2 PASS 414f685; the b9e9165
  round's own note: "the step stays out of tests/pending.txt (accepted step, the P1-S01 round-2
  precedent a1287bc: pending is not reopened"). These four go red->green with the same batch's IMPL
  commit, the a1287bc precedent.
- Note for the implementer (smallest): rejecting in `entity_command` (or `pit.at`) BEFORE any DB
  work keeps the error one line; an argparse `type=` hook prints argparse's usage block (multi-line)
  and exits 2 — the one-line contract here does not fit argparse's error printer.
- Next: nothing; the implementer starts from here.

## Implementer — owner decision 2026-11-18 item (10) (reject naive `--date`), 2026-12-05

- Graphs: not used (no codebase-memory project indexed for this path; the parse path was read
  directly: `cli.py` `build_parser`/`entity_command`, `entities/pit.py`).
- Done: rejection in `pit.at` BEFORE any DB work (the Test writer's note): a `--date` whose
  datetime has no offset (`tzinfo is None` or `utcoffset() is None`) raises `PitError`, which
  `entity_command` already prints as ONE `error: ...` stderr line and exits 1. argparse untouched
  (`type=datetime.fromisoformat` stays; its hook would print the multi-line usage block). The
  old F4 naive-as-UTC fallback is removed (the decision supersedes the plan-silence it pinned).
  Error line: `error: --date <asked> has no offset. Fix: pass an explicit UTC offset or Z, e.g.
  2026-11-18T10:00+01:00` (contains "offset" and the decision's example; `redact` only masks
  secrets, cannot touch it).
- Done: runs on the server at the final HEAD (this commit on top of d7c3012, after the mid-run
  pull of fd3c817/2922246/d7c3012) — `tests/contract/p3_s07 -q`: **20 passed** (T04D/T04E/T04F
  and the two flipped F4s green; logs `~/std-logs/q1-entityat-green.log`, rerun
  `q1-entityat-green2.log`); `tests/unit/test_cli.py`: **39 passed** (`q1-cli2.log`); ruff +
  format + `mypy --strict src/` clean. `tests/unit` (not slow): 568 passed, 3 failed —
  `test_refdata_stage.py` only, proved pre-existing at clean 9dc5127 in a worktree.
- Guards: `run_all.sh --cloud d7c3012` (this commit's own range): **8 pass**
  (`q1-guards-onlymine.log`). The full merge-base range is 7/8: `check_contract_untouched`
  fails ONLY on two already-pushed foreign commits — fd3c817 (TEST P2-S01 changed
  evidence/P2-S06 paths) and d7c3012 (LEAD changed docs/backlog.md) — neither is this step's,
  neither fixable from here.
- Next: nothing; the red team starts from here.

## Q5 mutation gate deep rerun (2026-12-08, lead-directed)

Graphs (#164): not used. Deep rerun attempted; the gate trivial-passes: MUTATE.txt (locked)
lists NO module and NO M test (03 §6 #167; marking a test M changes the plan — owner
question MUT-M, 8e1446e), so mutation.json is regenerated as {modules: [], reason:
"no modules"} without running mutmut. trivial pass (locked MUTATE.txt) — the honest
outcome for this step despite writeback/propagate.py and entities/pit.py (both core)
having moved since (6bfa97d, c474122 lock-wait, d7952ad naive --date). Log: direct run,
gate exit 0. No SURVIVORS.md: mutmut did not run, so there are no named survivors.

Next: owner item (MUT-M) decides whether T01-T05 get an M; until then this step has no
mutation coverage of its core modules.

## MUT-M gate cycle (#297/#299, executed 2026-12-09)

Graphs (#164): not used (gate files, `propagate.py`, `pit.py`, `lockwait.py` and the mutants
read directly).

Run history (flock `/tmp/std-heavy-2.lock`; `PYTEST_XDIST_AUTO_NUM_WORKERS=1`; hermetic env;
logs `~/std-logs/mutm-gate-P3-S07-*.log`):

- r1 (ended 10:59:29): "no progress for 300 s (hang)" on `propagate.py` — ENVIRONMENT: the
  hang window overlaps the kernel OOM storm (kills 10:56:50 and 10:59:26-30,
  `journalctl -k`; pair 10:59:29 gate hang vs 10:59:26-30 kills). Not scored.
- r2 (ended 14:10:33, after the 11:11:34 last kill — a clean leg, scored):
  `propagate.py` kill_rate **0.838** (98 killed / 19 survived, 117 mutants) < 0.90 FAIL;
  `pit.py` kill_rate **0.908** (108/11) rate OK; both FAIL on the same 30 core survivors
  unnamed in `SURVIVORS.md` (the file did not exist). Triage + kills: TEST 580263c
  strengthens the selected family nodes in `tests/contract/p3_s07/test_p3_s07_mutants.py`
  (no new node ids; all 4 nodes green against clean code,
  `~/std-logs/mutm-newtests-s07f.log`, 4 passed; 25 of the 30 killable, the other 5 adjudicated):
  - T90 confirms a column action over the mode-R binding and pins the exact refusal line
    (kills `x_propagate__mutmut_14` and the three `'confirmed'` message mutants 29/31/32);
  - T91 pins the exact redacted failure reason (kills 70/71/74), asserts `failed == 1` on a
    second failing propagate (kills 80/81; `failed = 1` (79) adjudicated equivalent in
    SURVIVORS.md), and adds the #285-9 give-up arm through propagate's own lock (real second
    session, `std_lock_wait_s=2`, `SystemExit(1)`, pinned lock name + holder pid + surviving
    STARTED row — kills the autocommit mutants 4/6/7 and the `lockwait.acquire` argument
    mutants 43/44/45/54/55);
  - T92 pins the answer keys `binding_id`/`value`/`date` (kills the six JSON key renames
    89-94), the half-open boundary at the exact closing instant (kills `x_at__mutmut_41`) and
    a planted propagation-only value (kills `x_at__mutmut_54`).
  5 mutants adjudicated per-mutant in `evidence/P3-S07/SURVIVORS.md` (`x_at__mutmut_1` tz
  guard, `x_at__mutmut_71/98` truthiness guards, `x_propagate__mutmut_79` failed-count,
  `x_propagate__mutmut_97` SQL keyword case) plus the 25 kill-assert rows so a re-survivor
  is still named.
- r3 (15:22:39 -> 16:03:31): reported kill_rate 1.0 PASS, but ENVIRONMENT — 154 of 236
  mutants scored as mutmut `timeout` (ALL 119 of pit, killed=0) with a docker daemon
  ReadTimeout trace at the log tail: leaked fixture stacks from finished cycles (~105
  postgres/argilla/es containers, invisible `std-test-*`-named ones included) had saturated
  the daemon and drive the box to MemAvailable 1.0G mid-leg (no kernel kill,
  `journalctl -k` since 14:30 empty). The timeouts are fixture-startup failures, not test
  kills. Containers + volumes swept by age per std-run-ops (warm `std-test-refdb-357229ba`
  kept), MemAvailable back to 22G. Not scored.
- r4 (clean-box rerun; first attempt 16:24 killed mid-mutate by the owner session stop —
  not scored; rerun 18:01:38 -> 18:28:16 at 27964e4, mem=20G, all 236 mutants checked, log
  `~/std-logs/mutm-gate-P3-S07-4.log`): `propagate.py` kill_rate **0.991** (115 killed + 1
  timeout / 117, 1 survivor) and `pit.py` kill_rate **0.983** (117/119, 2 survivors) — both
  >= 0.90 **PASS**, gate exit 0. The 30 r2 survivors collapsed 30 -> 3: 27 died to the
  TEST 580263c asserts — including two the r2 triage had adjudicated as equivalent
  (`x_at__mutmut_98`, `x_propagate__mutmut_79`), killed in r4 by the strengthened
  neighbouring asserts; the 3 remaining are exactly the adjudicated equivalents
  in `evidence/P3-S07/SURVIVORS.md` (`x_at__mutmut_1` tz guard, `x_at__mutmut_71`
  truthiness guard, `x_propagate__mutmut_97` SQL keyword case). No new survivors — no
  SURVIVORS.md changes needed.

Next: step closed — r4 is the final scored leg for P3-S07.
