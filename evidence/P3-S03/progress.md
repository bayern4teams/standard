# P3-S03 progress

## Test writer

- Graphs: not used (surface read from `release/diff.py`, `cli.py`, `refdata/seed.py`, `match/tier0.py`, the stdwork/stdref migrations and
  the P0-S07, P0-S09 and P3-S02 test helpers directly).
- Scope (owner, 2026-11-15): embedder, reranker and decision model are not available. No test of this step needs a model, so none is
  blocked-owner.
- Tests in `tests/contract/p3_s03/`: `test_p3_s03_impact.py` (T01 M, 22 parameterized cases; T02; T03), `test_p3_s03_output.py` (X01,
  X02). Helpers and every surface choice: `p3_s03_world.py`. Worlds: small CIP, ISIC 4 and GLEIF releases in the real file formats
  (P0-S07/S09 and P3-S02 writers), v1 loaded and seeded, v2 loaded and diffed, then values, bindings, `raw_variant` rows and current
  mappings planted with the test's own SQL; no real data, no network.

### Questions for the lead (the plan is wrong or silent)

1. **Crosswalk row (T01).** The plan's table has a row "a crosswalk pair added or removed", but P3-S02 builds no crosswalk-row diff
   (progress.md of P3-S02, "Not built"): no `release_diff` row of that kind exists, and the plan names no representation. T01 has no
   case for it. It needs a decision on how a crosswalk pair appears in `ref.release_diff` (or where impact reads it), then one case.
2. **`tier0.loc_rule` (T01).** No generated GeoNames release can change the country attribute of a feature (one country per release).
   The `loc_rule` case therefore plants a `tier0.loc_rule` mapping on a GLEIF entity whose country changed: the rule is keyed on the
   mapping's `method`, not on the entity type.
3. **In-place correction (T01).** "any in-place correction used it (write_history.new_value equals the name)": the plan does not say
   which values are affected, so the case checks only that the item exists (affected_value_ids is not compared).

### Surface choices for the owner

1. `std release impact --source S --version V` needs the diff of the release (`std release diff` first, P3-S02). It writes the rows,
   the report and the event; it changes no mapping, entity or name.
2. `work.release_impact_item`: one row per touching diff row, `status = 'open'`, `event_id` = the run's `release.impact` event.
   `change` and `entity_id` are not compared (the plan names no values); X01 checks only the seven column names, `bigint[]` for
   `affected_value_ids` and the status check (open, accepted, rejected).
3. Event `release.impact`: `subject_kind = 'release'`, `subject_id = str(release_id)` (as `release.validate`, P0-S07), one per run; the
   payload holds the number of touching items as a number somewhere in the JSON (X02: 3 touching, 2 safe, and 5 diff rows).
4. Report `release-reports/<source>-<version>.md` in the folder of the `.env` (the command's working directory): names every touching
   `external_id` and no safe one; the line of an item holds its value count, its binding count and the affected rows, the sum of the
   values' `raw_variant.occurrences` (X02: 3 values, 2 bindings, 46 rows; each `observed_value` holds 100, so a sum of those fails).
5. "tier-0 mapping" = current (`valid_to IS NULL`), `state = 'resolved'`, `method` like `tier0.%`, binding of the same entity type.
   Negatives: a value now `needs_review` (an older resolved row closed), a resolved `review` mapping, a binding of another type.
6. Mapping rows are planted as tier 0 writes them: `candidates = [{entity_id, name_id, reason: "exact_name"}]` (`match/tier0.py::_cands`).

### Done

- All 26 tests written (22 T01 cases, T02, T03, X01, X02); ruff and the four test guards pass locally.

### Next

- Server run at the WIP commit; `TESTS_FAIL.md`; the TEST commit.
