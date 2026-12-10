# P0-S07 progress

## Test writer

Graphs (#164): graft (`graft/INDEX.md`, the cards of `refdata/sources.py`, `refdata/fetch.py` and
`tests/support/*`) found the registry, the fetch helpers and the fixtures; graphify's report was
only grepped (it has no P0-S07 symbols); codebase-memory-mcp not needed. Raw files read:
`tests/support/{containers,cli,evidence,gen}.py`, `tests/conftest.py`, the P0-S05 and P0-S06
contract tests, `src/standard/refdata/sources.py`, `register_manual`/`write_release` in
`fetch.py`, the stdref/stdwork migrations, `docker/refdb/init/01-databases.sql.in`.

Real releases: fetched with `std refdata fetch` (P0-S06) into a scratch `STD_DATA_DIR` outside the
repository (isco08, isic5, isic4, cip2020, iscedf2013, isced2011). `naics2022` could not be
fetched: census.gov times out from the cloud (`ReadTimeout`, 2026-10-25).

Done:

- `tests/contract/p0_s07/p0_s07_refdata.py` (fresh migrated stdref per test, load helpers,
  generated CIP releases, SHA256SUMS/MANIFEST writer)
- T01-T05 `test_p0_s07_loaders.py`; `P0-S07` in pending.txt; first run with `--runxfail`: T01-T04
  fail on `std refdata load: not implemented in this version` (exit 2) after their file oracles
  passed on the real files; T05 fails on `release naics2022/2022 missing`

- T06-T08 `test_p0_s07_staging.py` (generated cip2020 releases); `MUTATE.txt` (stage.py and the
  six loaders of 02 §2; T06, T07); first run with `--runxfail`: T06 no release row (load exits 2,
  "not implemented"), T07 no "checksum mismatch", T08 the first load exits 2

- T09-T10 `test_p0_s07_crosswalk_events.py`; first run with `--runxfail`: both fail on the first
  `std refdata load` (exit 2, "not implemented")

Session 2 (replacement agent, 2026-10-25; continued from dbd938a, #158). Graphs: not needed
beyond session 1 (raw reads of `cli.py`, `events.py`, `fetch.py`, the migrations). The scratch
releases of session 1 were gone with its machine: all seven re-fetched with `std refdata fetch`
into a scratch `STD_DATA_DIR` outside the repository; **naics2022 fetched this time** (census.gov
answered, 5 files).

- T10 now also loads naics2022 (after isic4); T05's comment names the real index header.
- T08 strengthened: the second load records no `release.activate` event (a wrong implementation
  that recorded one, left pending in the outbox, passed T08 before).
- Positive check in a scratch clone (never committed): a plan-literal `stage.py`, loaders and the
  `load` wiring: 8 passed; T04 fails only at its "stop and ask" pattern assertion (question 3);
  T05 fails by exactly the 25 cross-reference rows (question 4). Eleven wrong implementations, one
  per test (W1-W10, W4a, W4b): each fails its test (TESTS_FAIL.md).

- `verify.sh --cloud --step P0-S07` at 1654374: exit 1; 240 passed, 17 xfailed (10 P0-S07, 7
  P0-S03), 0 deferred; only the mutation gate fails (the implementer's `[tool.mutmut]` test
  selection). The run needs `STD_DATA_DIR` in the repository's git-ignored `.env` (an exported
  `STD_DATA_DIR` breaks P0-S01 T02/T03 and two unit tests); TESTS_FAIL.md written; TEST commit.

Session 3 (2026-10-27; continued from fc72d5b after the owner answers #187-#198, #158). Graphs:
not used (the change is to the step's own test files, read raw). Releases re-fetched with
`std refdata fetch` into a scratch `STD_DATA_DIR` outside the repository (git-ignored `.env`, mode
600; the fetch needs placeholder `STD_*_URL` values in its environment only): all seven, naics2022
included (#191).

- T01: the test's reader is checked against #187 (10 + 43 + 130 + 436 = 619 ISCO-08 codes).
- T03: `CIP_ACTIONS` now cites the plan's list (#188); no status assertion (the table has none).
- T04: `UNK`, `OTH`, `NSP`, `NRP` are aggregate codes in the test's rule (#189); the test checks
  they are in the XML, are not loaded as concepts, and are part of the flagged count. Oracle on the
  real file: 230 codes, 53 aggregates, 177 fields, none outside `F` + 2-4 digits.
- T05: subtracts the `******` cross-reference rows (#190); the test checks there are 25 of them
  (20,398 data rows, 0 empty descriptions, 25 cross-references: expected 20,373).
- T09/T10: comments cite #192 (deferred rows), #193 (NAICS code `0`) and #196 (event subject);
  no assertion changed (their table rows did not change).
- `pytest tests/contract/p0_s07 --runxfail`: 10 failed, each on `std refdata load: not implemented
  in this version` after the file oracles passed.

- `verify.sh --cloud --step P0-S07` at 9f92630: exit 1; 239 passed, 1 failed, 17 xfailed (10
  P0-S07, 7 P0-S03). The failure is the P0-S06 unit test
  `test_every_dl_url_of_section4_is_in_the_registry` (`KeyError: ('isco08', '08-2021')`: the
  owner-answers commit renamed the §4 `dl` folders, its `FOLDER_TO_CODE` map did not follow), plus
  the mutation gate as before. Both are for the lead. TESTS_FAIL.md updated; TEST commit.
  `verify.json`, the logs and three P0-S04/P0-S05 SQL evidence files rewritten by the run are left
  uncommitted for the lead (as in session 2).

Next: nothing; waiting for the lead's check.

Open question for the lead: T10's table row did not change with #192, so T10 asserts no reload of
deferred rows (none of this step's releases can show it while NACE is gated). (a) leave T10 as the
table reads; (b) the owner adds a test of the reload (e.g. load isic5 before isic4 and assert the
isic4_isic5 rows appear at isic4's activation). Recommended: (a) now, (b) as a plan change.

Earlier open questions 1-12 were answered by #187-#198 (2026-10-27); kept below as history.

Open questions (for the lead; the tests keep the plan's literal reading where one exists):

1. **T01, ISCO file layout.** `ISCO-08 EN.csv` also holds ISCO-88/-68/-58 rows (column
   `ISCO_version`); T01 counts only `ISCO-08` rows. The file writes the armed forces codes without
   the leading zero (`0`, `1`, `11`, `110`), so sub-major `1` collides with major `1`; T01
   restores the zero by level width (`01`, `011`, `0110`): 619 codes. (a) accept both readings;
   (b) the owner rules otherwise. Recommended: (a).
2. **T03, CIP `Action` values.** The file has `No substantive changes`, `New`, `Moved from`,
   `Moved to`, `Deleted`; T03 accepts exactly these. The file contradicts the plan's status rule:
   `Moved from` rows are the old codes (definition "Moved from 01.0309 to 01.1004") and
   `Moved to` rows are the live new codes (full definition, e.g. `01.1004`, `01.8001`), so
   "containing Moved -> deprecated" would deprecate 149 live codes. No test asserts statuses.
   (a) `Deleted` and `Moved from` -> deprecated, `Moved to` stays active; (b) the plan's literal
   rule. Recommended: (a), owner decision.
3. **T04, ISCED-F pattern (stop and ask).** Besides `F` + 2-4 digits and the aggregates, the file
   has `UNK` (Unknown), `OTH` (Other), `NSP` (Not specified), `NRP` (No response). T04 fails on
   them by the plan's own rule. Also the plan says "2 -> 3 -> 4 characters, e.g. F06 -> F061 ->
   F0613"; those are 3, 4 and 5 characters (2, 3, 4 digits); T04 reads digits. (a) exclude and
   flag the four as `aggregate_code` (they are SDMX statistical codes, not fields), and T04's
   aggregate rule names them; (b) load them as concepts with no parent and add them to the T04
   pattern; (c) another flag. Recommended: (a); either way the plan text or the T04 pattern
   changes (owner).
4. **T05, NAICS cross-reference rows.** 25 of the 20,398 index rows have code `******` (e.g.
   "Clinics, medical -- see type"); they have a description but no concept to carry them. T05
   keeps the plan's count (data rows minus empty descriptions = 20,398). (a) exclude `******`
   rows as a documented exclusion and count them in `counts` (T05 then expects 20,373);
   (b) keep the literal count (unimplementable without a concept for `******`).
   Recommended: (a).
5. **naics2022 reachability.** Fetched on retry. It is not release-gated (60-cloud-run §5), so a
   cloud session without the release fails T05 and T10 as non-deferred failures.
   (a) accept: the lead fetches naics2022 before verify (it worked on 2026-10-25); (b) owner
   question to add `naics2022` to the release-gated class (plan change). Recommended: (a).
6. **Crosswalks whose other authority is not loaded.** `isic4` carries the NACE crosswalks
   (`ISIC4_NACE2.zip`, `NACE2_ISIC4.zip`; nace2 is behind G-NACE), `isic5` carries isic4_isic5,
   naics2022 carries naics2017_isic4. T09's rule "unresolved > 0 fails validation", applied when
   the other authority has no active release, would reject isic4 forever and isic5/naics2022
   when loaded alone (T02, T05). The tests (T02, T05, T09, T10) assume: rows against an authority
   without an active release are deferred (counted, not unresolved); unresolved means "that
   authority is loaded but lacks the code". (a) accept; (b) the crosswalk is loaded with the
   later of its two releases. Recommended: (a); the implementer needs the answer.
7. **NAICS 2017 -> ISIC 4 rows with NAICS code `0`** ("Multiple NAICS industries", ISIC
   9810/9820) and ISIC codes stored as numbers (`111` for `0111`): with (6a) and isic4 loaded
   (T10), code `0` is unresolved and rejects naics2022. (a) treat `0` rows as a documented
   exclusion; (b) reject. Recommended: (a). Not asserted by T05 directly, but T10 needs naics2022
   active.
8. **ISCED 2011 rules.** "Same parser": its codes (`ED0-8`, `ED3SW`, `ED34_44`, `NAP`) do not fit
   length-derived parents (e.g. `ED3SW` -> `ED3S` does not exist, which fails "every parent
   exists"), and the plan names no kinds for it (the trust table has none). T10 needs isced2011
   active. (a) no parents (flat levels), aggregates by the ISCED-F rule, kinds `isced_name`/
   `isced_code` added to the trust table; (b) other. Recommended: (a), owner decision on kinds.
9. **Kind check before P0-S13.** Validation step 3 checks "every kind exists in the trust table
   (P0-S13)", which does not exist yet. (a) P0-S07 checks kinds against the plan's trust table
   as a constant that P0-S13 then turns into the table; (b) skip the check until P0-S13.
   Recommended: (a). No test asserts it.
10. **T10, event subject.** An event belongs to a release when `subject_kind = 'release'` and
    `subject_id` is the release_id (P0-S04 lists `release` as a subject kind; the plan does not
    say what `subject_id` holds). (a) accept; (b) another key. Recommended: (a).
11. **NAICS details (no test asserts them).** Parents are not stated (sectors `31-33`, `44-45`,
    `48-49` are ranges); titles in `2022_NAICS_Descriptions.xlsx` end in a stray `T`
    ("Crop ProductionT"). The implementer needs a rule; recommended: parent = code minus one
    digit, 2-digit parents mapped to their range sector; titles from `2-6 digit_2022_Codes.xlsx`.
12. **G-NACE.** No contract test of this step names a NACE file, so no test fails as release
    gated; `loaders/nace.py` is not in `MUTATE.txt`. Recommended: accept.

## Implementer

Graphs (#164): not used; the step adds new modules, and the code it touches (`cli.py`, `events.py`,
`fetch.py`, the migrations) was read raw. Session 1 (2026-10-27).

Done:

- `refdata/stage.py` (ConceptRecord, validation, crosswalk classification, staging tables, the
  `release.activate` handler, deferred-row reload #192), `refdata/loaders/{isco,isic,cip,iscedf,
  isced,naics}.py` and the shared readers in `loaders/__init__.py`; `std refdata load` and
  `std refdata status` in `cli.py`.
- `pytest tests/contract/p0_s07`: 10 passed on the real releases (all seven, naics2022 included).
- Unit tests: `tests/unit/test_refdata_loaders.py` (every loader on tiny files, exact messages),
  `tests/unit/test_refdata_stage.py` (rules, and `load`/`status`/`events apply` on a real
  Postgres, including the reload of deferred crosswalk rows), helpers `release_files.py` and
  `stage_db.py`.
- Mutation (mutmut, per module, before the gate): loaders 1 survivor in 1,000+ mutants; stage.py
  608 of 639 killed.
- The tests of P0-S06 that named `refdata load` as an unbuilt command now name `refdata seed`.

Decisions that the plan does not make (reported to the lead, not asked as they have no test):

1. Staging table: an extra column `authority` and no primary key (a duplicate external_id is a
   validation result; a release can carry a second authority's concepts, naics2017, #124).
   Crosswalk rows go to a second staging table `ref.stage_<id>_xw`.
2. NAICS 2017 -> ISIC Rev.4: the workbook stores ISIC codes as numbers. A row whose Notes say
   "ISIC group level link" is a 3-digit group, every other row a 4-digit class (checked on all
   1,655 rows: every code exists in isic4).
3. The partial/complete flags of the ISIC 4 / NACE 2 tables and of the NAICS -> ISIC file are not
   stored: `ref.concept_crosswalk` has no column for them.
4. `cip2010_cip2020` and `statcan_cip_iscedf` are not loaded: no registry entry downloads their
   files (the cip2020 release has none), so their format is not known (A1).
5. `[[tool.mypy.overrides]]` for openpyxl and lxml (no stubs; a stub package is a new dependency):
   a C5 exception in pyproject.toml, approval not yet given.

- `bash scripts/verify.sh --cloud --step P0-S07` at b73a49e (main tree, clean except the P0-S03 evidence
  files that other runs rewrite): passed. 336 passed, 0 deferred, guards pass, mutation kill rate
  stage.py 0.962, every loader 1.0.

Next: nothing; waiting for the red team and the lead.

Session 2 (2026-10-27, red team round 1 FAILs; #158). Graphs (#164): not used (the files are the
step's own, read raw). Fixes, each with a unit test in `tests/unit/test_refdata_stage.py` that failed
before (shown by the first run: 5 failed) and passes now:

- S07-A1b: `stage.verify` refuses an empty SHA256SUMS ("is empty ... Fix: fetch the release again").
  `fetch.mismatches` is unchanged (P0-S06 tests; `check_existing` has its own empty check).
- S07-O1/O2: `parse_release` turns any non-`LoaderError` failure of a parser (BadZipFile, ...) into a
  `LoaderError` with a fix; `run` rejects (`reject()`: `release.reject` event, status `rejected`,
  staging tables dropped) on `LoaderError` and on `psycopg.DataError` while staging (NUL byte);
  `reload_deferred` failures of that kind also end as validation errors.
- S07-O4: `start_release` first drops the staging tables of every release that is `active`,
  `superseded` or `rejected` (`FINISHED_SQL`), so the next load of anything cleans a crash's leftovers.
- S07-O3c: `activate_release` returns without inserting when another release of the same authority is
  already active: the event completes, the loser stays `validated` (the Phase 3 state); `run` reports
  it with the same "validated: diff/apply arrives in Phase 3" line. No unit test drives the lost race
  inside `run` (it needs two processes in lockstep); the red team's `O3c` script, run on the fixed
  code with its isco08 step replaced by `std events apply`, passed: B `validated`, outbox all applied.
  The handler is tested directly.

`bash scripts/verify.sh --cloud --step P0-S07` after the fixes: passed, 342 passed, 0 deferred, mutation
stage.py 0.948, every loader 1.0 (log /tmp/claude-0/s07verify.log, outside the repository).

Re-ran the red-team scripts A1b, O1, O2, O3 (same and two versions), O4 from
`evidence/P0-S07/redteam/` on the fixed code: pass. Not touched: S07-A1c, S07-C5, S07-PLAN (owner).

## Red team

Round 1 (2026-10-27, Sonnet, code at b73a49e). Graphs (#164): not used (new modules, read raw).

Done: `scripts/verify.sh --cloud --step P0-S07` in a clean detached worktree (336 passed, 0 deferred,
8 guards pass, mutation stage.py 0.962 and loaders 1.0; the first attempt failed only at container
start, Docker Hub 429 on image pulls, images pulled by digest and re-run); the step attacks
(checksum tampering, duplicates, deferred crosswalk rows both orders and tampered/missing stored
files, event subjects, staging table drop, hostile values and arguments, XSS-like names); 5 own
attacks (NUL in a name, corrupt workbook, concurrent loads, crash after activation, XXE); the
claims checked with own SQL. Result in `evidence/P0-S07/REDTEAM.md`: 19 PASS, 5 FAIL, 1 LIMIT,
2 OWNER, 0 DEFERRED. Raw output and the attack scripts in `evidence/P0-S07/redteam/`.

FAIL: S07-A1b (empty SHA256SUMS verifies nothing), S07-O1/O2/O4 (failures after the release row
leave `staged` rows, tracebacks, orphan `ref.stage_*` tables), S07-O3c (a lost first-load race
leaves a `release.activate` event that fails forever and blocks the outbox).

Next: round 2 re-check of these five after the fix.
Open questions: none beyond the two OWNER items (C5 approval for the mypy override; NACE,
cip2010_cip2020 and statcan_cip_iscedf loaders).

Round 2 (2026-10-27, code at b63de0d). Re-ran the five round-1 FAILs (S07-A1b, O1, O2, O3c, O4) with
the round-1 scripts, all PASS now; five own attacks on the new code (NUL in a code and in other
loaders' titles, empty-sums variants and the reload path, corrupt files for every loader, the
sweep scope and race, the rival-activation race). `verify.sh --cloud --step P0-S07` in a clean
worktree: 342 passed, mutation stage.py 0.948, loaders 1.0 (it needed a scratch one-line fix of
`evidence/P0-S03/REDTEAM.md`, which has a `Summary:` line and no `**Result:**` line at the branch
head, so `check_evidence` fails for the lead). Result: 12 PASS, 1 FAIL, 1 LIMIT (A1c), 0 OWNER new.
New FAIL S07-R2-1 (cosmetic): a NUL in a text column is rejected cleanly but the message reads
"(None None None)" because `exc.diag` is empty for that client-side error.
Next: round 3 re-check of S07-R2-1 only, if the lead wants it.

Round 3 (2026-10-27, code at d509a2e, `src/` as of a55e814). Graphs (#164): not used. Re-ran only
S07-R2-1 (NUL in an id, in a code, in ISIC 4 and ISCO-08 titles): the message now names the cause
("PostgreSQL text fields cannot contain NUL (0x00) bytes"), no "None None None". Result: 1 PASS.
Next: nothing; waiting for the lead.

## Test writer (NACE/SKOS part, 2026-12-03)

Owner decision 2026-12-03 (docs/decision-log.md): the official SKOS RDF of NACE Rev. 2 / 2.1 is
accepted; the plan row's "Format ... stop and ask" resolved to "write a SKOS-RDF loader". Graphs
(#164): codebase-memory had no index for this repo; read the raw files (stage.py, isco/isic/iscedf
loaders, p0_s07/p0_s08 test helpers).

Done (this commit, TEST only, src/ untouched):
- `tests/unit/test_loader_skos.py`: 4 loader-level tests on synthetic SKOS RDF folders driven
  through `refdata.stage.parse_release` (loader registration in LOADER_MODULES; records from
  notation+prefLabel(en) with skos:broader resolved to notations, properties merged across the
  several Descriptions of one subject; non-Concept subjects ignored even with a notation; a
  Concept without skos:notation fails with a one-line LoaderError naming notation).
- `tests/contract/p0_s07/test_p0_s07_skos_nace.py`: T20-T23 on the registered releases
  (`release_dir`, 03 §9; missing release fails naming the fetch/register command, never skipped).
  Oracle = stdlib `xml.etree`, grouping every `rdf:Description` by `rdf:about` (the files spread a
  concept's properties over several Descriptions; elements with only an `rdf:nodeID` are
  OrderedCollection list nodes). No database: parse/validate level only.

Measured on the registered files 2026-12-03 (pinned in the tests):
- nace2 `ESTAT-NACE2.rdf`: 996 skos:Concept subjects = 21 sections (A-U) + 88 divisions +
  272 groups + 615 classes; every concept has exactly one skos:notation and one en prefLabel.
- nace21 `dist_29_9_2026.rdf`: 1047 skos:Concept subjects = 22 sections (A-U + the new V) +
  87 divisions + 287 groups + 651 classes. nace21-only codes: 180 (pinned witnesses: the class
  `62.10` and the section `V`); nace2-only: 129.
- Notation format: the dotted code (`01.11`, not the dotless `dc:identifier` form `0111`).
  Every nace2 Concept notation matches `^[A-U]$|^[0-9]{2}(\.[0-9]+){0,3}$` (0 exceptions - the
  odd notations '2a','44a','NACE 2','1'..'9' sit only on non-Concept Collection/ConceptScheme
  subjects); nace21 needs `^[A-V]$|...` for the new section V, nothing else outside it.
- en prefLabels carry the code as a prefix, verbatim from the files: nace2 '01.11' ->
  '01.11 Growing of cereals (except rice), leguminous crops and oil seeds', 'C' ->
  'C MANUFACTURING'; nace21 '01.11' -> '01.11 Growing of cereals, other than rice, leguminous
  crops and oil seeds' (the 2.1 wording differs).
- Manifest: nace2 MANIFEST.json url is `manual:` + the ShowVoc **Rev. 2.1** page - wrong origin
  (its file came from the Cellar distribution
  `http://publications.europa.eu/resource/distribution/nace2/20261118-0/rdf/skos_core/ESTAT-NACE2.rdf`);
  nace21's is `manual:` + the ShowVoc 2.1 dataset page (the right page). T23 pins both; the fix
  is sources.py (per-source manual URLs) + re-register.

Red proof (one pytest run per file, PYTEST_XDIST_AUTO_NUM_WORKERS=1):
- ~/std-logs/p0-s07-skos-unit.log: 4 failed - test_nace2_and_nace21_have_a_loader_registered
  (`assert 'nace2' in {'isco08': ...}`) and the three parse tests ("no loader is registered for
  'nace2'/'nace21' in refdata.stage.LOADER_MODULES: the SKOS-RDF loader ... is missing").
- ~/std-logs/p0-s07-skos-contract.log: 3 failed, 1 passed - T20/T21 fail on the same loader
  absence (their file-oracle assertions pass before the parse call); T23 fails on nace2's url
  ("records url 'manual:https://showvoc.../...', but the file's actual origin is
  'http://publications.europa.eu/resource/distribution/nace2/20261118-0/...': fix sources.py and
  register the release again"); T22 passes (pure file facts - the pinned format decision).
Next: the implementer writes the lxml SKOS loader (suggested LOADER_MODULES entries
"nace2"/"nace21" -> "skos"), fixes sources.py and re-registers nace2.
Open questions: the name kinds the loader emits (must join the TRUST table, P0-S13 gate) and
whether multi-language prefLabels are kept - left to the implementer on purpose; no test here
pins a name kind or the non-en labels.

## Implementer (NACE/SKOS part, 2026-12-03)

Graphs (#164): codebase-memory had no index for this repo (as in the test writer's session);
the raw files were read (role card, the two locked test files, `stage.py`, `fetch.py`,
`sources.py`, the isco/isic/iscedf loaders, `seed.py`, `cli.py`, `tests/support/containers.py`).

Done:

- `refdata/loaders/skos.py`: lxml RDF/XML SKOS reader for both NACE releases (`ESTAT-NACE2.rdf`
  / `dist_29_9_2026.rdf`, base URIs `http://data.europa.eu/ux2/nace2` and `.../nace2.1`). It
  groups every top-level `rdf:Description` by `rdf:about` (the files spread one concept over
  several elements), keeps `skos:Concept` subjects only, uses `skos:notation` as the external_id
  and `concept_type` `<source>_code`, every `skos:prefLabel` as a `nace_title` Name (lang kept
  verbatim) plus the notation as a `nace_code` Name (the isco/isic precedent), and resolves each
  `skos:broader` URI to the target's notation. A Concept with != 1 notation and an unresolvable
  broader are one-line `LoaderError`s naming the fix; XML that does not parse is a `LoaderError`
  too (no entity, no network, as in `iscedf.py`). No attributes.
- `stage.LOADER_MODULES`: `nace2`/`nace21` -> `skos`.
- `sources.py`: honest manual pages - nace2 now names the EU Vocabularies NACE2 dataset page
  (op.europa.eu), nace21 keeps the ShowVoc dataset page. `Source` gained an optional
  `manual_url` (the exact URL of the registered file); `fetch.register_manual` writes
  `manual:<manual_url or page URL>` when it is set - the smallest mechanism that makes nace2's
  manifest name its actual origin, the Cellar `skos_core` distribution URL (T23). ESCO and
  nace21 (no `manual_url`) are unchanged.
- Re-registered nace2 `20261118-0` with `std refdata register-manual` from a clean staging
  folder (data bytes verified `f2810d54...508e6ef90` before, `cmp` byte-identical after); the
  release folder was moved aside first because `register_manual` no-ops on a verifying existing
  release (`check_existing`). nace21 was not touched (its url was already right).
- Checks: `pytest tests/unit/test_loader_skos.py tests/contract/p0_s07` - 18 passed (log
  `~/std-logs/q2-nace-impl.log`); `tests/unit/test_refdata_fetch.py tests/unit/test_cli.py` -
  92 passed; `ruff check src/` + `ruff format --check` clean; `mypy --strict src/` clean.

Deviations / open items (for the lead):

1. `ruff check tests/` reports 12 E501 lines inside the two locked SKOS test files, already at
   806c14d; they are locked, so I left them (not mine to fix).
2. Name kinds: the loader emits `nace_title`/`nace_code` (isic precedent - shared across the two
   revisions). They are NOT in `seed.TRUST` yet, and the unit test
   `test_known_kinds_are_the_trust_table_of_p0_s13` pins `KNOWN_KINDS` to the plan's table, so
   adding them is the owner decision the trust-table rule asks for (the test writer's open
   question). Nothing in this step's tests or `parse_release` reaches the kind check; the first
   `std refdata load` of nace2 will fail validation until the owner adds the two rows.
3. Multi-language prefLabels are kept (all languages, `lang` as in the file); no test pins it,
   the tests only require the English ones verbatim.

Next: nothing; waiting for the red team and the lead.

Kinds wiring (2026-12-03): loader name kinds nace_title/nace_code approved by the owner (decision-log row #290) and added to seed.TRUST as (common,True)/(code,True); concept kinds nace2_code/nace21_code were already in the seed. First live load verification follows in the LEAD log.
- Lint wrap of 2026-12-03, 12 E501 lines wrapped in test_loader_skos.py + test_p0_s07_skos_nace.py (plus ruff format, both already demanded it at HEAD); ast.dump of HEAD vs HEAD is identical for both modules (proof: scratch dumps test_loader_skos 22655 chars, test_p0_s07_skos_nace 43120 chars); behavior byte-identical.

## Q5 mutation gate deep rerun (2026-12-08, lead-directed)

Graphs (#164): not used (gate rerun only). Warm refdb volume kept (key 357229ba, no
re-seed). Deep profile applied temporarily in pyproject [tool.mutmut] (RT-ALL-02),
reverted, not committed. Log: ~/std-logs/q5-gate-P0-S07.log, gate exit 0.

- stage.py kill_rate 0.8975 (892 killed + 1 timeout, 102 survived), threshold 0.75 PASS
  (previous green run: 0.948-0.962; below-threshold drop NOT seen). All six listed
  loaders 1.0. unreached_tests: none (T06/T07 reach the modules in mutmut stats).
- 102 survivors named in evidence/P0-S07/SURVIVORS.md with draft classes (non-core
  module, so the gate does not require the file; lead decides selection-first fixes).
- Moved-but-ungated: loaders/skos.py (9dde7a0) and refdata/seed.py nace kinds (9003ddf)
  are not in MUTATE.txt (locked) => this run does not cover them; recorded per Q5, no
  edit to MUTATE.txt/pyproject selection (owner question MUT-M, 8e1446e, is the route).

Next: nothing for this rerun; lead triages SURVIVORS.md if desired.
\n
## MUT-M gate widening, #297/#299 (owner 2026-12-08, executed 2026-12-09)

Owner ruling widened MUTATE.txt (committed 68e8340): modules + `refdata/loaders/skos.py`
(non-core, >=0.75) and + `refdata/seed.py` (CORE, 02 §2, >=0.90); M tests stay T06/T07.

Run history (all under flock /tmp/std-heavy-2.lock, PYTEST_XDIST_AUTO_NUM_WORKERS=1; logs
~/std-logs/mutm-gate-P0-S07*.log):

- r2/r3 (2026-12-09, ENVIRONMENT, not verdicts): kernel OOM-killed 13 processes 10:56:50,
  10:59:26-30, 11:11:00, 11:11:34 (journalctl -k, 27G box, 1G swap). Timestamp pairs:
  r2 stats fail (mutmut run stage.py exited 1) logged 11:01:58 vs kills 10:56:50/10:59:26-30;
  r3 `failed to collect stats. runner returned 1` logged 11:12:28 vs kills 11:11:00/11:11:34.
  Not scored per the lead OOM directive (2026-12-09); containers swept by age, reran.
- r4 (11:48, CONTAMINATED, not scored): run from the main repo while the working copy's
  pyproject held sibling uncommitted p3_s05/p3_s07 M node IDs; the log shows
  tests/contract/p3_s05/test_p3_s05_mutants.py inside the P0-S07 selection. The COMMITTED
  selection is clean; the gate was rerun from a detached worktree
  (.hermes/cache/scratch/p0s07-gate-wt) so only committed files feed the run.
- wt2 (clean worktree at 68e8340, start 12:03:57 MemAvailable=21G, log wt2): FIRST widened
  run, honest result: stage 0.9085 PASS, loaders 1.0, skos 0.8286 PASS (24 survivors,
  non-core), seed.py 0.6965 FAIL (276 killed + 4 timeout / 402, 107 survived, 15 no-tests):
  seed paths no selected test drove (run/seed_release/write_names/attachments/allocate).
- Survivor cycle (03 §6, #100 real seams only): TEST commit ee9ed50 adds
  tests/unit/test_refdata_seed_mutants.py (8 tests, all pass against clean code; guards
  run_all exit 0, log mutm-guards-ee9ed50.log). tests/unit is inside the mutmut selection,
  so no pyproject edit is needed.
- wt3 rerun from ee9ed50 (same clean-worktree recipe, MemAvailable pre-check >=8G, flock):
  log ~/std-logs/mutm-gate-P0-S07-wt3.log; score recorded below when it completes.
  VERDICT (child-2, 2026-12-09): NOT scoreable. wt3's mutmut-stats.json was stale/
  cross-contaminated (P3-S05 tests inside the P0-S07 selection; kill tests present in the
  reachability map yet the run recorded register x3 + seed_types x2 as survived by tests
  that must fail them). Its "24 killable vs 19 adjudicate" triage is void; the survivor
  classes in RESUME-P0-S07.md (scratch) supersede it. wt3 numbers are never quoted as scores.

## wt4 cycle (child-2, 2026-12-09)

- Stage-1: full-file pytest of tests/unit/test_refdata_seed_mutants.py (the rewritten,
  monkeypatch-free guard-clean version; 10 tests) GREEN: 10 passed rc=0, 17:46:02-17:46:24,
  log ~/std-logs/p0s07-seed-fullfile-20261209-174602.log. TEST commit 2f7a9b8; guards
  run_all.sh --cloud 3bd0067d exit 0 8/8 (~/std-logs/p0s07-guards-2f7a9b8.log).
- wt4 attempt #1 at 2f7a9b8 (fresh detached worktree + fresh uv-synced venv; cache-freshness
  verified by construction, no .mutmut/mutants before the run; flock + MemAvailable>=8G):
  ENVIRONMENT ABORT, not a verdict. Stats stage failed 18:29:30:
  tests/contract/p0_s06/test_p0_s06_fetch.py::test_P0_S06_T06_disk_check_refuses_below_twice_the_size
  does a real HEAD of PSL_URL (publicsuffix.org) -> httpx ConnectError "Temporary failure in
  name resolution"; "failed to collect stats. runner returned 1", GATE_EXIT=1, mem=23G.
  OOM law checked: kernel kills 18:21:19/18:21:20 hit fusermount3 + "Isolated Web Co"
  (unrelated processes), no kills near 18:29:30 -> not OOM-correlated. Root cause: the host's
  l2tp VPN ("VPN connection 3", ppp0) went path-dead ~18:29 while NetworkManager still
  reported it active, blackholing all egress via a stale metric-50 ppp0 default; eth0's
  gateway (10.10.9.1) has no WAN either. Reconnect needs the VPN password (not stored ->
  owner action; agent-side deactivate left the VPN down at 21:08 for owner reactivation).
  Disk watched throughout (min 7.3G, floor respected; age sweep 18:24 per std-run-ops,
  volume std-test-refdb-357229ba preserved). Attempt #1 worktree wiped per fresh-run rule.
- Next (blocked on network): rerun wt4 at 2f7a9b8 via
  ~/.hermes/cache/scratch/p0s07_wt4_gate.sh, score ONLY a run passing
  p0s07_wt4_sanity.py (fresh stats key + zero must-kill survivors); then rewrite
  SURVIVORS.md from the scored run's 🙁 list (seed per mutant, skos, stage, loaders).

## wt4 scored cycle (child-2 resumed 2026-12-10, LEAD steer 443c514 applied)

- WAN verified back (getent + dig @1.1.1.1 ok); abandoned p0s07-gate-wt confirmed gone, no
  stale worktrees (`git worktree prune`).
- attempt #2 (sha 2f7a9b8, 14:00:03, GATE_EXIT=1, NOT scored): fresh worktree has no
  git-ignored .env -> stats stage died on p0_s08 T07 "STD_DATA_DIR is not set" (yesterday's
  attempt #1 never reached it: pytest -x stopped earlier at the p0_s06 PSL network test).
  Fix: the launcher snapshot-copies the repo .env into the fresh worktree. Worktree wiped.
- attempt #3 (14:12:16, NOT scored): 189 tests in, died at p3_s07 T01 "Argilla client is not
  installed": bare `uv sync --frozen` lacks the review extra. Fix: `uv sync --frozen --extra
  review` (main .venv has argilla 2.8.0). Worktree wiped.
- attempt #4 (14:31:16, NOT scored): 461 tests in, died at tests/unit/test_ops_backup_mutants
  ::test_backup_disk_check_refuses_below_twice_the_last_backup "DID NOT RAISE" — launcher
  TMPDIR=/home/bayern/tmp (27G free) defeats the no-mock statvfs refusal (needs < 18 GiB
  free). LEAD steer 443c514(1): pin TMPDIR=/tmp (tmpfs, 8G -> the refusal always fires).
- Selection widening per LEAD steer 443c514(2): the global pyproject [tool.mutmut] selection
  carries every step's nodes (p0_s16 x27, p3_s05 x11, p3_s07 x10, p0_s06 WAN test ...) and
  fed all three stats-leg deaths. The worktree pyproject is now RESTRICTED (wt-local, never
  committed, Q5 temporary-pyproject precedent) to exactly what MUTATE.txt declares: p0_s07
  T06/T07 + tests/unit + tests/property ("seed.py and skos.py mutants are exercised through
  tests/unit and tests/property"). Only a run with this selection AND fresh cache is scored.
- attempt #5 (sha 2f7a9b8, 14:37-15:01:39, GATE_EXIT=1, honest VERDICT, not scored per the
  must-kill rule): full loop under the restricted selection (stats complete). stage 0.8663
  PASS, six loaders 1.0, skos 0.8286 PASS (24 survivors), seed 0.908 (rate >= 0.90) with 22
  survivors incl. x_register x1/x5/x6. Sanity cross-check initially flagged "stats keys 0" —
  a sanity-script orientation bug (mutmut-stats maps mutant-function -> reaching tests; fixed).
  The register survivors were REAL: the registry read-back saw the import-time registration,
  so the mutated action names (None / "XXentity.seedXX" / "ENTITY.SEED") stayed invisible.
- Survivor cycle (03 §6 real seams): TEST commit b426137 pops the real entity.seed key in the
  live registry (snapshot + finally-restore, no mocks; static guards pass), full-file pytest
  10 passed (16.59s, TMPDIR=/tmp, log inline), guards run_all --cloud exit 0
  (~/std-logs/p0s07-guards-b426137.log).
- attempt #6 (sha b426137, 15:05-15:33:32, GATE_EXIT=1 = justification check only): SANITY
  CLEAN (p0s07-sanity: reaching tests present, must_kill survivors NONE; register x3 KILLED).
  SCORED (fresh worktree + fresh cache + restricted selection + TMPDIR=/tmp):
  stage 0.8663 (861k+1t/133s, thr 0.75 PASS) | isco/isic/cip/iscedf/isced/naics 1.0 PASS |
  skos 0.8286 (116k/24s, thr 0.75 PASS) | seed 0.9154 (364k+4t/19s, 15 no-tests, CORE thr
  0.90 PASS on rate). All 19 seed survivors adjudicated in SURVIVORS.md (rewritten from the
  scored run's mutmut-show diffs ONLY); skos 24 and stage 133 named there per 03 §6 too.
- Gate rerun at the artifact commit: GATE_EXIT=0 expected once SURVIVORS.md names the core
  survivors (the only remaining problem was "core survivors missing from SURVIVORS.md").
- attempt #7 (gate rerun at b5382ca, 15:41-16:03:08, GATE_EXIT=0): sanity CLEAN again, all
  per-module numbers byte-identical to attempt #6 (176 survivors, must-kill none); only the
  core-justification check flipped -> mutation.json pass=true committed as the final
  artifact. Worktree wiped, `git worktree prune` done. P0-S07 MUT-M: DONE.
