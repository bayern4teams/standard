# P3-S03 progress

## Test writer

- Graphs: not used (surface read from `release/diff.py`, `cli.py`, `refdata/seed.py`, `match/tier0.py`, the stdwork/stdref migrations and
  the P0-S07, P0-S09 and P3-S02 test helpers directly).
- Scope (owner, 2026-11-15): embedder, reranker and decision model are not available. No test of this step needs a model, so none is
  blocked-owner.
- Tests in `tests/contract/p3_s03/`: `test_p3_s03_impact.py` (T01 M, 22 parameterized cases; T02; T03), `test_p3_s03_output.py` (X01,
  X02). Helpers: `p3_s03_world.py`. Worlds: small CIP, ISIC 4 and GLEIF releases in the real file formats (P0-S07/S09 and P3-S02
  writers), v1 loaded and seeded, v2 loaded and diffed, then values, bindings, `raw_variant` rows and current mappings planted with the
  test's own SQL; no real data, no network.
- Rule (lead, 2026-11-17): decide only from the plan text of P3-S03; where it is silent, no test and an owner item below.

### Owner items (the plan is silent; no test)

1. **Crosswalk row of the table** (a pair added or removed): P3-S02 builds no crosswalk-row diff and the plan names no representation of
   one in `ref.release_diff`. No case.
2. The `change` values and the `entity_id` of an item are not compared.
3. The subject and payload of the `release.impact` event are not checked (only: one event per run, and every item has an `event_id`).
4. The report format is not checked beyond: the file `release-reports/<source>-<version>.md` (in the folder of the `.env`, the command's
   working directory) names every touching `external_id` and holds the affected-row sum of `raw_variant.occurrences` (X02: 46, not the
   300 of the `observed_value` rows). The value count and binding count per item are not checked (the plan gives no place for them).
5. The affected values of an in-place correction (`write_history.new_value` equals the name): the case checks only that the item exists.
6. What `std release impact` does for a release with no diff, and a re-run of it: no test.

### Choices that follow the plan text

- `std release impact --source S --version V` runs after `std release diff` (P3-S02); a touching item has `status = 'open'` (undecided).
- "tier-0 mapping" = current (`valid_to IS NULL`), `state = 'resolved'`, `method` of tier 0, binding of the same entity type. Negatives: a
  value now `needs_review` (an older resolved row closed), a resolved `review` mapping, a binding of another type.
- The `tier0.loc_rule` case plants that method on a GLEIF entity whose country changed: the plan keys the rule on the mapping's method.
- Mappings are planted as tier 0 writes them: `candidates = [{entity_id, name_id, reason}]` (`match/tier0.py`).

### Done

- All 26 tests written (22 T01 cases, T02, T03, X01, X02); ruff and the test guards pass locally.
- First server probe (one case): fails with `std release impact: not implemented in this version` after the world built.

### Next

- One server run of the whole directory; `TESTS_FAIL.md`; the TEST commit.

## Implementer

- Graphs: not used (the step touches `release/diff.py`, `cli.py`, `refdata/seed.py::trust_of` and the stdwork migrations, read directly).
- Done: `release/impact.py`, `std release impact` wiring in `cli.py`, migration `stdwork/0015_release_impact.sql` (the plan names 0010; 0014
  is the latest, so 0015), `/release-reports/` in `.gitignore`.
- Plan-silent choices: `change` stores the diff's change (added, removed, changed); `entity_id` is the concept's current exact
  `entity_external_map` entity (NULL for an added concept); a re-run updates `open` items only; "deprecated" is `detail.status.to` in
  (deprecated, removed); any `attributes` change counts for rule 6; in-place correction values are those of the corrected binding with
  the same `norm_value`; the report is one markdown file with counts per change, then one line per touching item (values, bindings,
  source rows); event `release.impact` has subject `release/<release_id>`.
- Next: server runs (one test, the directory, p3_s02), guards, commit.
