# P3-S02 red team, round 1 (IMPL e12b7f2, TEST 3a46a10)

Role: red team (Sonnet). Graphs not used (small step; code read directly). All DB runs on the test server clone B
through `srv-test.sh`, small generated fixtures, never `refdb_loaded`, clone A untouched. Probes:
`evidence/P3-S02/redteam/test_rt1_p3s02.py` (commits cd36d16, 2481c08, e80780b); raw output in
`evidence/P3-S02/redteam/raw/` (`probes1.txt`, `probes1b.txt`, `tail1.txt`). Own SQL is in the probes (D1).

**Verdict: FAIL.** 5 PASS, 12 FAIL (4 high, counting KILL1 with ATOM1 and the mutation-gate gap), 3 OWNER (RO1, SEED1, crosswalk diff), 1 LIMIT, 1 DEFERRED, regression suites not finished.

## Not done (said plainly, C3)

- `scripts/verify.sh --cloud --step P3-S02`: NOT run by me (server queue; lead said finish now).
- Regression suites for the refactored GeoNames loader (`tests/contract/p0_s07, p0_s09, p0_s10, p0_s11, p0_s13`): run `rt1all`
  queued behind other runs for ~3 h and was still running at report time. Seen so far: the 21 probes ran first; after them about
  30 tests passed and no F appeared in the regression part of the progress line (log `~/std-run/rt1all.log`, not final).
  No final pass/fail count. The implementer's own runs `s02c` and `s02d` (p0_s10, p0_s09, p0_s07) ended `22 passed` (4655 s and
  4224 s); I did not re-check their head. p0_s11 and p0_s13 have no finished result from anyone.
- Loader parent-vs-head comparison (`test_rt1_geonames_loader_same_records_before_and_after`), 80 000-LEI scale run and the
  corrected GLEIF full-vs-delta probe: written and committed (e80780b), run cancelled on the lead's order. DEFERRED, command:
  `srv-test.sh rt1b -q -p no:randomly -n 0 -s evidence/P3-S02/redteam/test_rt1_p3s02.py -k "full_vs_delta or loader_same or scale_big"`.
  (`GLFD1` in the first run is inconclusive: my fixture picked no free LEIs, only the added LEI was compared; it is not a finding.)
- Type-change of a code, ISIC/NACE/ESCO/O*NET/ROR/CPE diffs beyond CIP and ISIC (code is generic SQL over the staging table): not run.

## Attacks

| # | Attack | Result | Evidence |
|---|---|---|---|
| RO1 | Hash every `ref.*` table before/after a diff; second run | FAIL (OWNER, medium) | tables changed: `authority_release`, `external_concept`, `release_diff`. `external_concept`: `[('01.0104','removed'),('03.0103','removed')]` while v1, which lists both, is still active. Plan T02 and T04 require the `removed` status at diff time, so this is a plan problem. Entity tables and names unchanged; second run identical (idempotent). |
| SEED1 | `std refdata seed` after the diff | FAIL (OWNER, medium) | entities born `[('01.0104','deprecated'),('03.0103','deprecated')]` for codes the active release still lists |
| MULTI1 | v1 active, v2 (drops 2 codes) diffed, v3 identical to v1 diffed | FAIL (high) | v3 diff: `{'01.0104':'added','03.0103':'added'}`; expected no rows. The old-side CTE (`OLD_CTE`, release/diff.py) hides concepts whose status is `removed` unless a diff row of the same release says so, so a diff depends on earlier diffs of other releases. |
| RELOAD1 | diff v2, correct and reload v2, diff again | FAIL (medium) | rows `{}` but statuses stay `[('01.0104','removed'),('03.0103','removed')]` (the `ponytail` in `write`; here it is reached by a normal fix-and-reload) |
| IDENT1 | identical v2; diff of the active version; unknown version | PASS | 0 rows, counts `{added:0,changed:0,removed:0}`; the other two exit 1 with `Fix: run std refdata load ...` |
| ORDER1 | GLEIF v2 = v1 except the order of two other names | FAIL (medium) | `{'YXABCGNI1SQOKZJVXJ81': ('changed', {})}`: hash includes list order, `compare` is a set compare, so an empty-detail `changed` row |
| UNI1 | NFC vs NFD, double space, case-only titles; emoji and quotes | PASS | each reported `changed`, exact strings round-trip in `detail`; the diff cannot tell cosmetic from real (observation, not a finding) |
| GNNOOP1 | GeoNames delta that changes only the population of 3 features that have alternate names | FAIL (high) | `rows {"3098087":["changed",{}],...}`, 3 version rows written. `release/delta.py::merged` puts kept alternates before the new name/ascii, so the hash differs although nothing changed. A population-only change is the usual GeoNames modification. |
| GNDELTA1 | delta: delete unknown id, delete+modify same id, modify unknown id, run twice | PASS | `{3098087:removed, 3186028:removed, 99999999:added}`, unknown delete silent (documented), rerun identical, new feature has `parents []` |
| MISUSE1 | `--delta` on a full validated release of cip2020; `--delta` on a never-loaded folder | FAIL (medium) | exit 1, but status `validated` -> `staged`, stage tables `['stage_2','stage_2_xw']` -> `[]`, and the plain diff then fails (`is staged, not validated`). A refused delta on a never-loaded folder leaves a `staged` release row. `start_release` runs before `read_delta`. |
| DBAD1 | delta with a checksum mismatch / a missing `deletes-*.txt` / an absent folder | FAIL (low-medium) | checksum and absent folder: exit 1 with a fix. Missing file passes the checksum but leaves a `staged` release row (same root as MISUSE1). |
| GLRR1 | GLEIF delta whose rr file names an LEI that the lei2 delta does not list | FAIL (medium) | diff lists only the renamed LEI; the new parent relationship of the other LEI is dropped without a message (assertion `other in found` failed) |
| GLCLR1 | same change as full v2 and as delta: one LEI loses its legal-form code, one parent relation becomes INACTIVE | FAIL (medium) | full lists both LEIs (attribute `elf` removed; relation removed). Delta lists only the second, and without the removed relation; the cleared `elf` is not seen (`merged` keeps old attributes and `new.relations or old.relations`). Full and delta disagree for the same content. |
| ATOM1 | re-run whose write fails (std_app INSERT revoked) | FAIL (high) | `rows 0`, `counts.diff {'removed': 2}`, status `validated`: the admin `DELETE` of the old rows is autocommitted before the std_app transaction, so a failed re-run leaves an empty diff next to counts that say otherwise |
| KILL1 | SIGKILL during the write of a 20 000-row re-run | FAIL (high, same cause) | `rows 0 (was 20000)`, counts `{'changed': 20000}`, `validated`; a re-run heals it (5.3 s). An empty diff reads as "no change" because `same` is an absent row. |
| CONC1 | 3 concurrent runs of one diff | FAIL (low) | exits `[1,1,0]`; the two losers print a raw unique-violation under `Fix: start docker/refdb and run std db migrate` (wrong fix). Final state correct (2 rows). The same wrong fix text is printed for `permission denied` (ATOM1). |
| SCALE1 | 20 000 LEIs, all renamed | LIMIT | 5.6 s, max RSS 300 MB, 20 000 rows. `full_changes` does `fetchall()` of every changed record and `write` runs 2-3 statements per row: memory and time grow with the changed count (not streamed). 80 000 run not done. |
| ARG1 | no args, no version (exit 2); unknown source; SQL text in source/version; empty version; no active release; absent delta folder | PASS | exits 1 or 2, a `Fix` in every message, no traceback, `authority_release` rows 2 -> 2, `ref.release_diff` still exists. Traversal (`../..`, `/etc`) is refused by `fetch.release_dir` (read, `_SAFE_VERSION`); my probe stopped earlier at "no active release". Low: a hostile version is echoed inside the `Fix: run ...` command line. |
| MIG1 | migration 0010 grants, constraints, indexes, rerun | PASS | std_app SELECT/INSERT/UPDATE only (no DELETE/TRUNCATE; public and stdref_reader none; UPDATE is unused by the code, matches 0001), PK `(release_id, external_id)`, CHECK on `change`, FK to `authority_release`, bad inserts `ForeignKeyViolation`/`NotNullViolation`, `std db migrate` twice: `0 applied`. Note: 0010 changes the `refdb_cache_key`, so the cached `refdb_loaded` volume is rebuilt on the next use. |
| LOADER | GeoNames loader refactor: same records as parent | DEFERRED (local/server) | see "Not done"; p0_s10 passes in the implementer's runs |
| REG | p0_s07/09/10/11/13 | not finished | see "Not done" |

## Findings by severity

- **High:** MULTI1 (a diff depends on earlier diffs: unchanged codes reported `added`), GNNOOP1 (no-op GeoNames modifications reported `changed`), ATOM1/KILL1 (an interrupted or failed re-run leaves an empty diff while counts say otherwise; re-run is the only repair).
- **Medium:** RELOAD1, MISUSE1/DBAD1 (a refused or bad `--delta` destroys the staged release or leaves a `staged` row), GLRR1 and GLCLR1 (delta cannot clear attributes or relations; rr rows of LEIs not in the lei2 delta are lost), ORDER1, RO1/SEED1 (OWNER: plan-mandated status write on live concepts before activation; the seed turns it into `deprecated` entities).
- **Plan gaps (OWNER, medium):**
  - the crosswalk-row diff (added/removed pairs per `source_code`) is in the plan text but is not built, and no test covers it;
  - trust-changed names are shown as one removed plus one added name (documented).
- **Test weakness (medium, FAIL):** `tests/contract/p3_s02/MUTATE.txt` lists T02 only. T02 changes no parent (CIP cannot), so a mutant that drops `parents`/`relations` from `LIST_FIELDS` or breaks `side()` for them survives; the re-parent check lives in T02b, which the gate does not run. The CIP/ISIC split itself keeps the plan's intent (a CIP parent follows from the code, so a CIP re-parent is impossible), but the plan's M test no longer covers re-parenting. Fix: list T02b in `MUTATE.txt` (a locked file: the lead or owner decides). Mutation gate not run by me.
- **Low:** CONC1 wrong fix text; hostile version echoed in the `Fix` line; unused UPDATE grant.
