# P3-S02 progress

## Test writer

- Graphs: not used (surface read from `refdata/stage.py`, `loaders/{cip,isic,gleif,geonames}.py`, `cli.py`, `0001_core.sql` and
  the P0-S07, P0-S09, P0-S10 and P3-S01 test helpers directly).
- Scope (owner, 2026-11-15): embedder, reranker and decision model are not available. No test of this step needs a model, so none is
  blocked-owner.
- Tests in `tests/contract/p3_s02/`: `test_p3_s02_diff.py` (T02 M, T02b, T03, X01, X02), `test_p3_s02_delta.py` (T01, T04).
  Helpers and every surface choice: `p3_s02_world.py`. Planted small releases only (CIP, ISIC 4, GLEIF, GeoNames in the real file
  formats, through the P0-S07/S09/S10 writers); no real data, no `refdb_loaded`. The only network use is the GET of the public
  GLEIF golden-copy API JSON at the end of T01 (the plan's key check).

### Questions for the lead (the plan is wrong or silent)

1. T02 asks for "1 re-parented code" in a CIP-format release. A CIP code's parent follows from the code (`NN.NNNN` <- `NN.NN` <-
   `NN`, `loaders/cip.py::parent_of`), so a CIP re-parent is impossible. T02 therefore plants 3 added, 2 removed, 4 renamed codes in
   CIP, and T02b plants the re-parent in ISIC Rev.4 (division 05 moves from section B to A, `loaders/isic.py::parent_of`). The lead
   may prefer another source or to change the plan text.
2. The plan names no command for the diff. Chosen: `std release diff --source S --version V [--delta]` (02-stack-and-layout.md lists
   `release impact`/`apply` for S02 to S04 and no diff command).

### Surface choices for the owner

1. `std release diff --source S --version V`: diffs a release left `validated` by `std refdata load` (P0-S07's locked second-load
   behaviour) against the active release of S. It does not activate (P3-S04). Exit 0; errors exit 1 with a line that names the fix
   (X02: an unloaded version says `std refdata load`).
2. `--delta`: the folder `releases/S/V/` is a delta release (only changed records, plus deletes); no `std refdata load` first; the
   command registers the release as `validated`. GLEIF delta folder: `*-lei2-last-day.csv.zip` and `*-rr-last-day.csv.zip` (the real
   names of the 24 h delta, CSV like the full files) plus SHA256SUMS and MANIFEST.json. GeoNames delta folder: the four files of the
   plan under their real names with the formats of the GeoNames readme (modifications = 19 allCountries columns, alternate names
   modifications = 10 alternateNamesV2 columns, `deletes` = geonameId, name, comment) plus SHA256SUMS and MANIFEST.json. Fetching the
   delta files through the API (daily job) is not tested.
3. `ref.release_diff`: one row per external_id; the plan's four columns (types integer, text, text, jsonb, X01). A `same` row or no
   row means unchanged (the tests accept both; T02/T03 read only rows whose change is not `same`).
4. `detail` of a `changed` row: `{"names": {"added": [{"text", "kind", ...}], "removed": [...]}, "parents": {"added": [id], "removed":
   [id]}, ...}`; an unchanged field may be absent. `detail` of a `removed` row has `release_id` (the new release's id). Trust-changed
   names, relations, attributes, status and the crosswalk-row diff (added/removed pairs per `source_code`) are in the plan but have no
   contract test and are not tested; the format of `detail` for them is left to the implementer.
5. External concept rows: a removed concept gets `ref.external_concept.status = 'removed'` at diff time (T02, T04); the diff writes
   `external_concept_version` only for added and changed concepts (T03 compares with added + changed) and none for removed ones.
6. GLEIF delta key: `data.lei2.delta_files.LastDay.csv.url` and `data.rr...` (the 24 h entry is named `LastDay`; the plan says only
   `lei2` and `rr` delta URLs from `delta_files`). T01 checks the keys against the live API, after the planted delta.
7. A delta's changed record is compared field by field with the active version of the same external_id; fields the delta file cannot
   know (GLEIF relations of an LEI the rr delta does not list; GeoNames parents, whose files are not in the delta) are tests-silent:
   T01 renames only LEIs with no relationship, T04 asserts only the added names (new name, new alternate name) and the removed old name.
8. Migration: the plan's name `stdref/0007_release_diff.sql` is taken (0007 to 0009 exist); the implementer needs the next free number.
   The tests do not depend on the file name.
9. `tests/contract/p3_s02/MUTATE.txt` lists `src/standard/release/diff.py` and T02 (the M test).
10. `tests/pending.txt` was empty; it now holds `P3-S02`.

## Implementer

- Graphs: not used (surface read from `refdata/stage.py`, the GLEIF and GeoNames loaders, `cli.py`, `events.py`, `0001_core.sql`).
- Done: `release/diff.py` (full diff by SQL FULL JOIN of the staging table against the latest versions <= the active release; delta diff),
  `release/delta.py` (delta parser dispatch, `merged`), `Delta` in `refdata/stage.py`, `DELTAS` in the GLEIF and GeoNames loaders,
  `std release diff`, migration `stdref/0010_release_diff.sql` (changes the reference-volume cache key).
- Choices for the owner: no `same` rows (absence of a row); the event is `release.validate` with payload `{"diff": true}` (no new action type,
  so no stdwork migration); a delta's GLEIF relations and GeoNames parents the files cannot carry keep their old value.
- Not built (no contract test, plan text only): crosswalk rows added/removed per `source_code` (a later release's `stage_<id>_xw` is empty:
  `stage.run` stages crosswalks only on a first load), and trust-changed names as a separate list.
- Not run: the mutation gate and `scripts/verify.sh` (lead's run).
