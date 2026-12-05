# P3-S05 tests: failure before the implementation

Run on the server clone at the WIP commit a5bcd41 (`srv-test.sh p3s05c --runxfail -q -p no:randomly tests/contract/p3_s05`, the step is
in `tests/pending.txt`): `11 failed in 27 s`. In every test the generated world builds without error first: the CIP release loads
(`active`), the seed makes one entity per concept, the values, bindings and mappings are planted, and the preconditions of the tests
(entities `active`, no redirect, A's external-map rows and public names exist, the planted mappings are current) hold.
Each test then stops at its first use of the
missing behaviour: `std entity merge` is a stub. No test needs a model, so none is blocked-owner; nothing is skipped.

| Test | Failure reason |
|---|---|
| `test_P3_S05_T01_merge_makes_a_redirect_marks_merged_and_resolves_in_views_and_tier_0` | `AssertionError: std entity merge --from 4 --into 8 exited 2: std entity merge: not implemented in this version` |
| `test_P3_S05_T02_cycle_merge_into_a_merged_entity_and_across_types_are_refused` | same (the control merge A into B, before any refusal) |
| `test_P3_S05_T03_mappings_move_to_b_with_the_merge_event_and_the_old_rows_are_closed` | same |
| `test_P3_S05_T04_a_chain_x_to_a_then_a_to_b_resolves_x_to_b` | same, `--from 5 --into 4` (X into A) |
| `test_P3_S05_X01_the_command_is_owner_only_and_merges_only_after_the_typed_confirmation` | `AssertionError: without a terminal the exit is 2` (expected 3, 02 §4) |
| `test_P3_S05_X02_one_entity_merge_event_by_the_owner_applied_through_the_outbox` | same as T01 |
| `test_P3_S05_X03_the_external_map_rows_of_a_are_closed_and_reopened_on_b_via_merge` | same |
| `test_P3_S05_X04_the_names_of_a_stay_on_a_and_the_public_view_shows_them_under_b` | same |
| `test_P3_S05_X05_..._cannot_merge_again[deprecated]`, `[split]` | same (the control merge, before the refusals) |
| `test_P3_S05_X06_b_must_not_redirect_anywhere_and_the_cycle_check` | same (the control merge) |

Not shown by this run: everything after the first merge (the redirect, the views, tier 0, the mappings and their event, the point-in-time
reading, the external map, the names, the refusals themselves), because the stub stops each test first. The refusal tests start with a
successful merge as a control so that the stub cannot satisfy them; the checks that a refused merge changes nothing are therefore not
shown to fail yet. Owner items (no test, the plan is silent), among them the unspecified executor of a merge for an accepted merge suggestion (X07 was dropped): evidence/P3-S05/progress.md.

## Red team round 1 (evidence/P3-S05/REDTEAM.md F1, F2)

Run on the server clone at the WIP commit 4c303ac6 (`srv-test.sh p3s05rt1 --runxfail -q -p no:randomly tests/contract/p3_s05/test_p3_s05_redteam1.py`): `2 failed in 7.72 s`.
The failure is injected with a trigger the test creates in its own `stdref` database (blocks the update that marks A `merged`); the injection is checked first (the first merge exits non-zero, its event is the one unapplied outbox row, A is `active`, no redirect). No seam in `src/`.

| Test | Failure reason |
|---|---|
| `test_P3_S05_RT1_F1_a_merge_b_into_a_is_refused_while_a_into_b_is_unapplied` | `AssertionError: a new entity.merge event was recorded for 8 -> 4: [{'event_id': 18, ... 'from': 4, 'into': 8}, {'event_id': 19, 'subject_id': '8', ...}]` (`check` ignores the unapplied event 18) |
| `test_P3_S05_RT1_F2_a_failed_apply_leaves_no_mappings_on_b_while_a_is_active` | `AssertionError: after the failed apply: A is 'active' with redirects [], the current mappings of its values point to {'a1': [8], 'a2': [8], 'a3': [8]}, expected [4]` |

No test for the lows and owner items (F3 to F9), as instructed.

## Round 2 — owner decisions 12 to 14 (decision-log #286; TEST commit for items 12, 13, 14)

Run on this machine at the pre-commit tree (`PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest
tests/contract/p3_s05/test_p3_s05_owner1214.py -q`, log `~/std-logs/q1-p3s05-red.log`): `3 failed in 10.16 s`; the whole folder:
`3 failed, 13 passed in 60.99 s` (`~/std-logs/q1-p3s05-regression.log`) — the accepted T01 to X06 and RT1 tests are untouched and
pass. In every test the world builds without error first (CIP or generated GLEIF release loads, the seed makes the entities, the
suggestion rows and the reviewer decisions are planted with the test's own SQL in the shape `std review pull` leaves). Each test
then stops at the missing behaviour, not at a fixture:

| Test | Failure reason |
|---|---|
| `test_P3_S05_X07_the_survivor_of_an_accepted_suggestion_is_the_suggestions_target` | `AssertionError: the executor exited 2: std: error: unrecognized arguments: --accepted` (no executor command; the survivor rule cannot even be asked of the CLI) |
| `test_P3_S05_X08_the_executor_performs_accepted_suggestions_and_only_those` | same (`std entity merge --accepted` does not exist) |
| `test_P3_S05_X09_a_gleif_merged_record_creates_a_suggestion_and_never_merges` | `AssertionError: merge suggestions after the load: []` (the loader maps `MERGED` to a deprecated concept and drops `Entity.SuccessorEntity.1.SuccessorLEI`; nothing suggests the merge). The never-merge side (no redirect, no `merged`, no `entity.merge` event) already holds today and pins it against the implementation. |

Not shown by the red run: everything after the executor exists (the survivor direction, the moved mappings, the open/rejected
items staying unperformed). Owner items and the pinned surfaces (`--accepted`, the `into` payload key of `review.approve`):
evidence/P3-S05/progress.md.
