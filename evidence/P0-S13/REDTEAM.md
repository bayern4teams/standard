# Red team P0-S13: Seeding (round 1)

Branch `impl/phases-0-3`, code head `3747218` (the P0-S13 code is unchanged since its IMPL commits).
Graphs: not used; the step's files (`refdata/seed.py`, `refdata/crosswalk.py`) were read directly.

Re-run (I4): `tests/contract/p0_s13` and `tests/unit/test_refdata_seed.py` on the server with
`srv-test.sh`: **18 passed**, 0 failed, 0 skipped (`redteam/raw_contract_run.txt`). The step's full
`scripts/verify.sh --cloud` was not re-run (lead's rule: one heavy server run, probes only).
Probes: `evidence/P0-S13/redteam/test_rt_p0s13.py` (ruff clean, real asserts), run by path on the
server: 3 passed, 3 failed (a failing probe is a finding). Raw: `redteam/raw_probe_run1.txt`.

Verdict: **FAIL pending OWNER**. The two listed attacks pass. Three behaviours fail a probe, and
the plan does not decide any of them; the T02 test deviates from the plan text.

| ID | Attack | Result | Evidence |
|---|---|---|---|
| RT-DATA-01 | Force a second current exact map row for an attached concept (same entity, other entity) | PASS | `duplicate key value violates unique constraint "entity_external_map_current"` twice; a re-seed prints `nothing to seed`, all 5 table counts equal. No code path gives one concept two attaches: `TODO_SQL` excludes `list(attach)`, and the chains start at different concept types. |
| RT-DATA-02 | A name kind outside the trust table, planted in a stored concept version: `isic_bogus`, `ISIC_TITLE`, `isic_title ` (trailing blank), empty, `gleif_translit` (no `_`), `wikidata` | PASS | All six: rc=1, `unknown name kind '<k>': add it to the trust table after owner decision`. SQL after each: entity, entity_name, entity_external_map, entity_relation, entity_attribute all 0 (the handler rolled back after it had inserted entities and maps; the failure is a crash mid-event). The failed event is retried (`event 19 failed` every time). After restoring the content one run seeds: `isic4: 480 entities, 286 attached`; 0 names with a kind outside `isic%`. |
| RT-S13-03 | Cross-run order: seed Rev.4 alone, load Rev.5, seed again (a concept of a non-seed authority is seeded before its seed authority has entities) | OWNER (medium) | Own SQL: `1:1 isic4: 286, attached 0, relations 0`. The same release pair in one run gives `286 attached` (RT-DATA-02 restore line). In the two-run order no Rev.4 class attaches, and not one `crosswalk` relation exists in either direction, so plan step 5 ("once both exist") never happens. The `seed.py` docstring states the limit; the plan and TECHNICAL_IMPLEMENTATION do not. Reproducer: `pytest evidence/P0-S13/redteam/test_rt_p0s13.py::test_rt03_seeding_isic4_before_isic5_is_loaded_does_not_repair_later`. |
| RT-S13-04 | The attach reads `ref.concept_crosswalk` with no release filter. A row of another (superseded) release added for a Rev.4 class that is 1:1 in the active release | OWNER (medium) | `class 4 is 1:1 with 770 in the active release; via after seed: 'seed'` (it should be `crosswalk:isic4_isic5`). The row was inserted by SQL to simulate a second release; nothing in `stage.py` deletes crosswalk rows of an older release (grep), so a changed pair in a new release leaves the old one in the degree count. The plan says "per crosswalk `source_code`" and is silent about releases. Reproducer: `...::test_rt04_a_crosswalk_row_of_another_release_changes_the_attach`. |
| RT-S13-05 | D22 ("names are stored once per entity"): two concepts attached to one entity with the same title and code | OWNER (low-medium) | Own SQL: `groups of identical (entity, norm, lang, kind) names: 531`, e.g. entity 4, `'0111'`, `isic_code`, count 2. `write_names` de-duplicates per concept only. The plan step 4 says "c's names are added", and the contract test T05 compares a set keyed by `source_concept_id`, so the test requires the duplicates; the plan and D22 disagree. Reproducer: `...::test_rt05_a_name_is_stored_once_per_entity`. |
| RT-S13-06 | Hostile name values in a stored version: newline, `\N`, `\.`, tab; punctuation only (empty norm); 3,000 and 9,000 characters | PASS | rc=0 each, the name stored exactly once, counts unchanged. LIMIT-adjacent, not run: an incompressible name over about 2.7 kB can hit the btree row limit of `entity_name_tier0`; no loader produces one (not tested). |
| RT-T02 | Test check: `test_P0_S13_T02` counts only 1:1 pairs whose ESCO code is a loaded occupation | OWNER (low) | The plan says "equals the test's own count of 1:1 pairs in the xlsx (16 ...)". The test now counts the file's pairs that have a loaded ESCO side (lead default (a)), so it is weaker than the plan text and asserts `want` non-empty, not 16. Progress notes 14 ESCO-coded pairs with 13 attachable. The plan's 16 and the data disagree; the owner should change the plan text. Not a hidden skip; the dropped pair is named in the assertion message. |
| RT-ALL-04/06 | Diff read of the P0-S13 code commits | PASS | No stubs, no `TODO`, no hook, `.pth` or build change; `pyproject.toml` only gains two mutation-selection test ids. The `std refdata seed` ordering and chains match the plan. The code trust table equals the plan table row by row (read). |
| DEFERRED (local) | none | — | No GPU, libpostal or owner database is needed. |

## Findings by severity

- **medium** RT-S13-03: attach and links depend on the order of seed runs (OWNER: add a repair pass, or document that a seed authority must be loaded before the others are seeded).
- **medium** RT-S13-04: crosswalk rows of superseded releases take part in the 1:1 degree (OWNER: filter by active release, or delete on supersede).
- **low-medium** RT-S13-05: duplicate names per entity against D22 (OWNER: plan step 4 and D22 disagree; T05 would need to change with it).
- **low** RT-T02: plan text says 16 pairs; test and data give 13 (OWNER: update plan text).
