# P3-S06 progress

## Test writer

- Graphs: not used (surface read from `merge.py`, `cli.py`, `review/queue.py`, `review/handlers.py`, the stdref/stdwork core migrations and the
  P3-S04, P3-S05, P2-S07, P2-S10 test helpers directly).
- Scope (owner, 2026-11-15): embedder, reranker and decision model are not available. No test of this step needs a model (a split, the
  review push and pull and the views are lexical or plain), so none is blocked-owner and nothing is skipped.
- Rule (lead, 2026-11-17): decide only from the plan text of P3-S06; where it is silent, no test and an owner item below.
- Tests in `tests/contract/p3_s06/`: `test_p3_s06_split.py` (T01 to T03; T02 is marker `review`, it needs Argilla), `test_p3_s06_rules.py`
  (X01 to X03: rules of the plan that its table does not list). Helpers: `p3_s06_world.py` (the P3-S05 merge world plus four names and two
  concepts of A to choose from, planted with the test's own SQL; an owner terminal that answers prompts). No real data, no network.

### Owner items (the plan is silent; the test makes the smallest choice, or none)

1. **OWNER ITEM, the largest: the interactive choice of names and concepts has no format in the plan.** The plan says only that `std entity
   split --entity A --into-new N --reason R` "creates N new entities with names and concepts chosen interactively from A's names and
   concepts". T01 to T03 cannot run without answering it, so the tests lock this reading (`p3_s06_world.split_dialogue`): a prompt is output
   that does not end in a newline (the `> ` of `input("> ")`, as in `std entity merge`); per new entity, in order, two prompts: the names
   (the chosen names of A, as text, separated by ` | `) and the concepts (the chosen external IDs of A's concepts, as text, separated by one
   space). The confirmation is `type exactly: X` as in 02 §4; it may come before, between or after these prompts. The command takes
   `--actor NAME --actor-type human` as `std entity merge` does. If the owner wants another dialogue (numbers, flags, an editor), the tests
   change.
2. **New entities** (X02, X03): their names (current rows) are exactly the chosen names of A and their current `entity_external_map`
   concepts exactly the chosen concepts; `created_event_id` is the split event; the ID is above every earlier ID (never reused, D33).
   Not asserted (plan silent): `status` of the new entities (`active` or `proposed`), `trusted`, `name_type`, `match_type`, `via` of the
   map rows, `version`, what happens to A's own names and concept rows (the unique index on current exact concept rows forces the
   implementation to decide), whether a new entity may take a concept or name that another new entity also took.
3. **Mappings** (T01): the plan says "Every current mapping to A becomes `needs_review` (method `propagation`, reason `entity_split`, with
   the split event)" and "no value is reassigned". Asserted: the one current row of each value of A is `needs_review`, `propagation`,
   `entity_split`, with the split event and candidates exactly the new entities (the `entity_id` key of the candidate objects, as P3-S05's
   rows and the queue read them); no mapping row, current or closed, has the new entities as `entity_id`; mappings of other values are
   untouched. Not asserted: whether the new row keeps `entity_id = A` or sets it to NULL, whether the old row is closed and a new one
   inserted (as in a merge) or updated, `match_type`, `tier`, which mappings are split if A's `needs_review` or `ambiguous` rows name A.
4. **Pushing** (T02): the plan says the mappings are "pushed to `std_review_<type>`". Only T02 is marked `review`, so T01 and T03 run
   without Argilla; the tests therefore run `std review push --type field_of_study` after the split (it prints "nothing to push" if the
   split already pushed). Whether the split command pushes itself is open; it must work without Argilla.
5. **Review** (T02): the reviewer answers `choice` (`c<n>` of the line naming the new entity), `match_type = exact`, `alias_scope = binding`
   through REST (the P2-S07 layout); `std review pull` and `std events apply` run. Asserted: the mapping is `resolved` to the chosen entity,
   and each of the three values has exactly one `review.approve` event with the reviewer as human actor, none shared. The record offers
   exactly two candidate lines (A1 and A2, found by their names). Not asserted: the alias events the answer causes.
6. **Refusals: no test.** The plan names no rule for splitting an entity that is `merged`, `split`, `deprecated`, `proposed` or `rejected`, for
   `--into-new` below 2, for a missing `--reason`, or for a pending unapplied `entity.split` of A (P3-S05 had red-team findings of this kind).
   An owner decision is needed before a test (as P3-S05's X05 and X06 came from the plan's "both active" rule, which the split text lacks).
7. **Not tested** (plan silent or another step): the trigger "an accepted release impact" (one removed concept, several added, linked by the
   source's own replacement data; no named way an `accept_change` starts a split, no data model for the replacement links); write-back
   through propagation (P3-S07); the point-in-time reading of the mappings of A (P3-S07, `std entity at`); what a split does to relations,
   attributes and the names of A.
8. **Event** `entity.split`: subject, payload keys and the exit code of a refusal are not asserted (the plan names none); the reason R is
   asserted to appear somewhere in the event (reason, evidence or payload).
9. **Mutation gate**: the plan names `entities/split.py` (core) but marks no test M; `MUTATE.txt` lists no module (03 §6 fails modules
   without M tests), so the gate gives no coverage of `split.py`. Marking T01 or T03 M would change the plan.

### Done

- 6 tests (T01 to T03, X01 to X03); ruff passes locally; the guards pass except `check_contract_untouched` (needs the commit).
- Failure proof on the server: `evidence/P3-S06/TESTS_FAIL.md` (after the WIP commit).

### Next

- Nothing; the implementer starts from here.

## Implementer

- Graphs: not used (the code to mirror, `entities/merge.py`, `cli.py::entity_command` and `stage.register`, was named by the lead and read directly).
- Done: `src/standard/entities/split.py` (command, `entity.split` handler on stdref, work-side `needs_review` step), `std entity split` in `cli.py` (shared `entity_command`), `split.register()` in `stage.register()`, `tests/unit/test_cli.py` stub assertion moved from `entity split` to `entity at` (P3-S07).
- Server: `tests/contract/p3_s06 --runxfail` 6 passed (T02 with Argilla), `tests/unit/test_cli.py` 40 passed; guards 8 pass. No migration.
- Next: the lead removes P3-S06 from `tests/pending.txt` after the red team (the owner items above stand).

### Implementer owner items (the plan is silent; copied from the report, `.handoff/` is git-ignored)

- Prompts exactly as the tests lock them (names, then concepts, per new entity; the typed confirmation last).
- New entities are `active`, with A's type and subtype.
- Chosen names and concept rows are MOVED (old row closed, new row with the split event; the unique index on current exact concept rows forces this for concepts); names and concepts nobody chose stay on A.
- A name or concept goes to at most one new entity; each new entity needs at least one name (concepts may be none).
- `--into-new` below 2 and a non-active A are refused; a pending unapplied `entity.merge` or `entity.split` of A is refused.
- The mapping row is `needs_review`, `entity_id` NULL, `match_type` `none`; the split does not push (the owner runs `std review push`).
- Gap: `merge.check_pending` ignores a pending unapplied `entity.split` of A or B; the outbox then stops at the merge (the rules are checked again on apply), nothing is half-applied.
- No migration; no test is marked M, so the mutation gate does not cover `split.py`.

## Red team

- Graphs: not used (the diff is small, read directly).
- Round 1 done: `REDTEAM.md` (10 pass, 5 fail, 1 owner, 2 limit, 1 deferred). Failures: F1 duplicate concept in one prompt poisons the outbox (high),
  F2 `merge.check_pending` ignores a pending `entity.split` (high), F3 `split.check_pending` ignores a pending merge INTO A (medium), F5 tier-1
  suggestions with the copied fingerprint replace the new entities as candidates (medium), F6 odd option values (low). F4 (`std run` re-decides
  `needs_review` rows, auto-assigns to a new entity) needs an owner decision.
- Next: the implementer fixes F1, F2, F3, F5, F6; round 2 re-runs the round-1 FAILs.

### Implementer, red team round 1 fixes

- Graphs: not used (small fix, read directly).
- F1: `split.ask` refuses a name or concept typed twice in one prompt. F2/F3: one `events.pending_entity_events` (split of A, merge from A or, for a split, into A) used by `merge.check_pending` and `split.check_pending`. F5: the `needs_review` row of a split has an empty `ref_fingerprint`, so no old suggestion of A is shown (candidates are the new entities). F4: `std run` (`pipeline.SELECT_SQL`) leaves rows with reason `entity_split` alone: only a review reassigns them.
- No migration. Server: redteam1 5 passed, p3_s06 11, p3_s05 13.
- Not fixed: F6 (odd option values) was not in this task.
