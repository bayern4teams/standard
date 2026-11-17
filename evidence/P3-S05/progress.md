# P3-S05 progress

## Test writer

- Graphs: not used (surface read from `cli.py`, `review/queue.py` and the P0-S14, P0-S15, P1-S05, P2-S07, P2-S10, P3-S03 and
  P3-S04 test helpers directly).
- Scope (owner, 2026-11-15): embedder, reranker and decision model are not available. No test of this step needs a model (a merge, the
  views, tier 0 and the merge-suggestion review are lexical or plain), so none is blocked-owner and nothing is skipped.
- Rule (lead, 2026-11-17): decide only from the plan text of P3-S05; where it is silent, no test and an owner item below.
- Tests in `tests/contract/p3_s05/`: `test_p3_s05_merge.py` (T01 to T04), `test_p3_s05_rules.py` (X01 to X06: rules of the plan that
  its table does not list), `test_p3_s05_review.py` (marker `review`: X07). Helpers: `p3_s05_world.py` (a loaded and seeded CIP release,
  planted values and mappings; reuses the P3-S03/P3-S04 helpers and the P2-S10 owner terminal). No real data, no network.

### Owner items (the plan is silent; the test makes the smallest choice, or none)

1. **Conflict with P2-S07 X03** (`tests/contract/p2_s07/test_p2_s07_queue.py`): it asserts that after an accepted merge suggestion there is
   no `entity.merge` event and both entities stay `active` ("the merge is executed by P3-S05"). X07 of this step asserts the opposite
   (the plan of P3-S05 names the accepted `std_merge_suggest` item as a trigger). When P3-S05 lands, X03 of P2-S07 fails by design. It is
   locked; the lead must decide (L1).
2. **Direction of a suggestion merge.** `work.merge_suggestion` has `entity_a < entity_b`; the plan does not say which survives.
   X07 checks only that exactly one of the pair is merged into the other.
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

- 12 tests (T01 to T04, X01 to X07; X05 has 2 cases); ruff and the test guards pass locally.
- Server run of the directory at e3f2c7d: 12 failed, all for the missing `std entity merge` (X07: no `entity.merge` event after the pull).
  `TESTS_FAIL.md` written; TEST commit made.

### Next

- Nothing; the implementer starts from here.
