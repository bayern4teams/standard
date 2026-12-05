# P3-S05 progress

## Test writer

- Graphs: not used (surface read from `cli.py`, `review/queue.py` and the P0-S14, P0-S15, P1-S05, P2-S07, P2-S10, P3-S03 and
  P3-S04 test helpers directly).
- Scope (owner, 2026-11-15): embedder, reranker and decision model are not available. No test of this step needs a model (a merge, the
  views and tier 0 are lexical or plain), so none is blocked-owner and nothing is skipped.
- Rule (lead, 2026-11-17): decide only from the plan text of P3-S05; where it is silent, no test and an owner item below.
- Tests in `tests/contract/p3_s05/`: `test_p3_s05_merge.py` (T01 to T04), `test_p3_s05_rules.py` (X01 to X06: rules of the plan that
  its table does not list). Helpers: `p3_s05_world.py` (a loaded and seeded CIP release,
  planted values and mappings; reuses the P3-S03/P3-S04 helpers and the P2-S10 owner terminal). No real data, no network.

### Owner items (the plan is silent; the test makes the smallest choice, or none)

1. **OWNER ITEM: who or what executes the merge for an accepted `std_merge_suggest` review item is unspecified.** The P3-S05 plan says
   only that merges are "triggered by an accepted `std_merge_suggest` review item (P2-S07)"; P2-S07 says the merge "is executed when P3-S05
   lands", and its locked X03 asserts that the review pull does not merge. No command or moment is named, so there is no test (an earlier X07
   was dropped for this reason, lead decision 2026-11-17). The merge is available only through `std entity merge`; the direction of a
   suggestion merge (`entity_a < entity_b`, which survives) is open too.
3. **Point in time.** T03 names the PIT query of P3-S07 (`std entity at`). It does not exist in this step, so T03 computes the plan's own
   rule in SQL (`valid_from <= D < valid_to`; redirects with `at <= D`) for a date before and after the merge. P3-S07's tests should call
   the command.
4. **Command surface.** `std entity merge --from <entity_id> --into <entity_id> --reason R --actor NAME --actor-type human` under a
   terminal with a typed confirmation (02 §4: owner-only, `--actor` because the event's actor is the owner). Exit 3 without a terminal. A
   refusal: any non-zero exit, no state change and no `entity.merge` event (the plan names no exit code or text). Whether the merge applies
   the outbox itself is open; the tests run `std events apply` afterwards.
5. **Reason R** is asserted to appear somewhere in the event (reason, evidence or payload): the plan names no column.
6. **Event subject and payload** of `entity.merge`: not asserted (the plan names none). The redirect's `event_id` must equal the event
   (D20a: the event ID is stored in `stdref`).
7. **External map**: the plan says A's rows are "closed and re-opened on B (via = 'merge')". X03 checks the closed rows are unchanged
   otherwise, the new rows are on B for the same concepts, with `via = 'merge'` and the merge event. The `match_type` of the re-opened
   rows is not asserted (the plan names none).
8. **Mappings**: only current mappings with `entity_id = A` are moved (T03). What a merge does to `needs_review` or `ambiguous` mappings
   whose candidates name A is not in the plan; the planted `needs_review` value has no candidate and is asserted unchanged. `tier` and
   `match_type` of the new row are not asserted.
9. **Refusal reasons** (T02, X05, X06): entities of another status than `active` (`deprecated`, `split`; the plan says "both `active`"),
   a planted redirect on an active B (the plan's "B must not redirect anywhere", "resolve(B) != A"). Planting a redirect on an active
   entity is an artificial state (the test's own SQL), used because the plan states the rule separately from the status rule. The refusal
   tests each start with a successful merge as a control, so a missing command fails them.
10. **Not tested** (plan silent or another step): the trigger "an accepted release impact for a GLEIF `MERGED` record with a successor"
    (no data model for the successor in the plan, no named way a `accept_change` starts a merge); merging an entity into itself; `--reason`
    missing; what a merge does to relations, attributes and entity names of the survivor; write-back (P3-S07); concurrent merges.
11. **Mutation gate**: the plan names `entities/merge.py` (core) but marks no test M; `MUTATE.txt` lists no module (03 §6 fails modules
    without M tests), so the gate gives no coverage of `merge.py`. Marking T02 or T04 M would change the plan.

### Done

- 11 tests (T01 to T04, X01 to X06; X05 has 2 cases); ruff and the test guards pass locally.

### Next

- Nothing; the implementer starts from here.

## Implementer

- Graphs: not used for lookup beyond one codebase-memory call; surface read from `cli.py`, `events.py`, `vocab.py`, `refdata/prune.py`,
  `review/handlers.py`, `refdata/stage.py` and the migrations directly.
- Built: `src/standard/entities/merge.py` (`check`, handler `apply_merge`, command `merge`), registered in `stage.register()`; `std entity merge`
  in `cli.py`. No migration (`entity.merge` exists in `work.action_type`, `applies_to_ref = true`).
- Next: run the tests on the server, then verify.sh, guards, report.
- Done: `tests/contract/p3_s05` 11 passed with `--runxfail` on the server (WIP 5d6e88a); the 8 guards pass. `tests/unit/test_cli.py`: the stub case
  `entity merge` is replaced by `entity split` (split is P3-S06). Plan-silent choices: the command needs `--actor` (the event's actor); it
  applies the outbox itself (`stage.apply_until_done`); the confirmation text is `merge entity A into B`; A with a redirect of its own is
  refused (the redirect's primary key would fail at apply); mapping rows keep `match_type`, `tier`, `candidates`, `ref_fingerprint` of the
  closed row; `needs_review`/`ambiguous` mappings naming A as a candidate are not changed. No migration, so the refdb cache key is unchanged.
- Docs: TECHNICAL_IMPLEMENTATION.md does not exist yet (named missing, J13); module docstring of `entities/merge.py` holds the design.

## Red team

- Round 1 done: `REDTEAM.md` (9 pass, 3 fail, 1 limit, 4 owner, 1 deferred). Graphs not used (small diff). Server contract run 11 passed at 38f1312;
  own probes on the server clone (not committed as tests, source in `redteam/rt_probe.py.txt`).
- Open for the implementer: F1 (high: pending `entity.merge` events are not seen by `check`; outbox wedge), F2 (medium: work side moves before the
  ref side applies), F5 (low). Owner items F3, F4, F7, F8.

## IMPL round 1 fixes
F1: merge.check_pending refuses while an unapplied entity.merge names A or B. F2: mapping move is now events work handler (move_mappings), runs after ref commit with the outbox mark. Graphs not used (small, known files).

## Test writer, round 2 — owner decisions 12 to 14 (2026-12-05, decision-log #286)

- Graphs: not used (surface read from `cli.py`, `entities/merge.py`, `review/queue.py` (`_apply_suggestion`),
  `refdata/merge_suggest.py`, `refdata/loaders/gleif.py`, `migrations/stdwork/0003_merge_suggestion.sql` and the accepted
  p3_s05 / p0_s07 / p0_s09 / p3_s03 / p3_s04 helpers).
- New files (the accepted 13 tests are untouched and still pass): `tests/contract/p3_s05/p3_s05_suggest.py` (plant a
  `merge_suggestion` row and the reviewer's accept/reject with the test's own SQL, in the shape `std review pull` leaves:
  status flip + one `review.approve`/`review.reject` event; the GLEIF release writer adds the real golden-copy successor
  column `Entity.SuccessorEntity.1.SuccessorLEI`, LEI-CDF 3.1 CSV export) and `test_p3_s05_owner1214.py`
  (`X07` survivor = the suggestion's target, two cases: the target is first the row's `entity_a`, then its `entity_b` —
  the row's CHECK order carries no direction; `X08` the executor performs accepted items and only those, ending exactly
  where `std entity merge --from A --into B` ends (same `entity.merge` payload, redirect, moved mappings — F5: no second
  merge surface); `X09` a GLEIF `MERGED` record with a successor creates one open suggestion naming both LEIs and merges
  nothing). Red: 3 failed (executor `--accepted` unknown; no suggestion after the load), regression 13 passed
  (`~/std-logs/q1-p3s05-red.log`, `q1-p3s05-regression.log`).
- Owner items (the plan and the decisions name no command/column; the tests make the smallest choice):
  1. **Executor name.** `std entity merge --accepted --actor NAME --actor-type human` (owner-only, under a terminal, then
     `std events apply`; the tests run `std events apply` after, so self-apply is open). Chosen as an option of the
     existing `entity merge` leaf so the merge code stays one path (13).
  2. **Direction.** The reviewer's choice at accept time is pinned as the payload key `into` = the surviving entity_id of
     the `review.approve` event of the suggestion (`payload` also carries `suggestion_id`; `queue._apply_suggestion` today
     records no payload). The accepted suggestion's target survives; the Argilla question that lets a reviewer say it is
     the implementer's surface, not pinned here.
  3. **Not pinned** (plan/decision silent): the suggestion's status after execution (the tests expect it to stay
     `accepted` only when nothing else names it — X07 re-runs the executor and asserts only "no second merge"); a second
     executor run's behaviour on a performed accepted item; exit code and text when an accepted item can no longer be
     merged (already merged, type changed) — the plan names none; the merge-suggestion `reason` value a GLEIF suggestion
     carries (the tests pin the entity pair and both LEIs in reason+evidence only); the entity status the MERGED record's
     entity keeps (only `merged` is forbidden).
  4. **X09 world**: generated GLEIF releases in the shape of `p0_s09_refdata.write_gleif_release` (own writer: the locked
     one has no successor column), empty rr file, seed on v1; no other source, no network.
- Next: the implementer builds 12 to 14 against these tests.

## Implementer, round 2 — owner decisions 12 to 14 (2026-12-05)

- Graphs: not used (the five touched files were already known from round 1 and the round-2
  test-writer notes; `merge.py`, `cli.py`, `merge_suggest.py`, `loaders/gleif.py` read directly).
- Built (owner items 12, 13, 14):
  - `entities/merge.py`: `merge_accepted(settings, actor, actor_type)` — the executor of
    `std entity merge --accepted` (13). It lists the accepted `work.merge_suggestion` items with
    the direction from the newest `review.approve` payload `into` (12: that entity survives, the
    row's CHECK order carries no direction), skips items whose merged entity already redirects to
    the target (a performed item of an earlier run; status stays `accepted`, unpinned), puts the
    owner's typed confirmation once in front of the whole list, then performs each item through
    the existing `merge()` function with `confirm=False` — F5: one merge path, an executed item
    ends exactly where a typed `std entity merge --from A --into B` ends (same event, payload,
    redirect, moved mappings, propagate).
  - `cli.py`: `--accepted` is an option of the existing `entity merge` leaf (needs only
    `--actor`, owner-only as before). `std refdata load --source gleif` additionally runs
    `merge_suggest.gleif_merged(settings, version)` after the load and prints one line only when
    it suggests something (other loads byte-identical).
  - `loaders/gleif.py`: the LEI-CDF 3.1 successor column `Entity.SuccessorEntity.1.SuccessorLEI`
    is optional; a non-empty value becomes the attribute `successor_lei`. Files without the
    column (LEI-CDF 3.0, the locked P0-S09 releases) parse byte-identically.
  - `refdata/merge_suggest.py`: `gleif_merged` (14) — every staged/active `MERGED` record with a
    successor whose two LEIs have seeded entities gets one open `work.merge_suggestion`
    (reason `gleif_merged_successor`, evidence names both LEIs, UNIQUE key so a rerun adds
    nothing) and one `merge.suggest` event. Nothing merges: no redirect, no `merged`, no
    `entity.merge` (decision 14).
  - `migrations/stdwork/0021_merge_suggestion_gleif.sql`: the reason CHECK of `merge_suggestion`
    (0003) gains `gleif_merged_successor`. 0020 is taken by the vocabulary step of this batch.
- Plan-silent choices (test-writer owner items 3, "not pinned"): the merged-side entity of an
  already-performed accepted item is detected by its redirect to the target and skipped; an
  accepted item that cannot be merged for another reason fails the run with the `merge` message
  (exit 1); the suggestion keeps its `accepted` status (the CHECK has no `executed` value); the
  `merge.suggest` event of the load names subject `release <release_id>`; a GLEIF first load
  gives no suggestion (entities arrive with `seed` — ponytail note, upgrade: rerun after seed).
- Done: `tests/contract/p3_s05` 16 passed (13 accepted + X07/X08/X09) at this commit;
  `tests/unit` 532 passed (excluding `test_refdata_stage.py`, whose 3 failures are pre-existing
  and NACE-nace2/nace21-kind-related, not this step: `~/std-logs/q1-p3s05-stage.log`);
  `ruff check src/ tests/` + `ruff format --check` clean; `mypy --strict src/` clean; all 8
  guards pass (`run_all.sh --cloud $(git merge-base origin/main HEAD)`,
  `~/std-logs/q1-p3s05-guards.log`). No `tests/pending.txt` line for this step (none left to
  delete, same-batch precedent a1287bc).
- Not verified here (left to verify.sh/CI): the full mutation gate and the P0-S04 schema-list
  evidence files regenerate with any new migration (the batch's sibling migration 0020 already
  dirties them in the working tree).
