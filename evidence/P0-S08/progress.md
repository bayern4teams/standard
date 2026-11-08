# P0-S08 progress

## Test writer

Graphs (#164): graphify queried (it holds the plan documents, no P0-S08 symbols); graft and
codebase-memory-mcp not needed. Raw files read: the P0-S07 contract tests and
`p0_s07_refdata.py` (reused), `tests/support/{containers,evidence,gen}.py`, the `esco` and `onet`
entries of `src/standard/refdata/sources.py`, `register_manual` in `fetch.py`,
`LOADER_MODULES`/`KNOWN_KINDS` in `stage.py`.

Releases: `onet/31.0` and `isco08/08-2021` fetched with `std refdata fetch` on 2026-10-28 into a
scratch `STD_DATA_DIR` outside the repository, named by the git-ignored `.env`. `esco/1.2.1` is
missing (gate G-ESCO, manual download): the ESCO tests fail with `release esco/1.2.1 missing`
(deferred, 60-cloud-run.md §5).

Done:

- helpers `tests/contract/p0_s08/p0_s08_refdata.py` (ESCO and O*NET readers, the test's own
  `norm_value` from the P0-S03 text, generated ESCO release, hard-linked release copies); the
  P0-S07 staging helpers are imported from `contract.p0_s07.p0_s07_refdata` (F5)
- T01-T04, T07 `test_p0_s08_esco.py`; T05, T06 `test_p0_s08_onet.py`; `MUTATE.txt` (loaders
  `esco.py`, `onet.py`; T07); `P0-S08` in pending.txt
- first run, `pytest tests/contract/p0_s08 --runxfail`: 7 failed; T01-T04, T06 on
  `release esco/1.2.1 missing`; T05 on `no loader for onet` after its file oracle passed on the
  real O*NET files; T07 on `no loader for esco` (the column is not named)

- dry run (never committed): a generated folder in the plan's ESCO format in a scratch
  `STD_DATA_DIR` (`STD_DATA_DIR=<scratch> pytest tests/contract/p0_s08 --runxfail`): T02-T04
  reach `std refdata load --source esco` and fail on `no loader for esco`, so their file code runs;
  T01 passes (it reads files only, question 2); T06 stops at its file oracle on the real O*NET
  workbook (question 1). The dry run's `evidence/P0-S08/esco_files.json` was deleted.
- the first `verify.sh --cloud` failed `check_contract_untouched` on owner commit 8fe8633 because
  this clone's `origin/main` was stale (base ec93b7c; the remote main is a6d9cdd, as the lead's
  note 0 in HANDOFF.md says). `git fetch origin main` (no checkout, no merge), then re-run.

- the other P0-S07 releases fetched too (the full run needs them). `verify.sh --cloud --step
  P0-S08` at c537736: exit 1; 343 passed, 7 xfailed (the P0-S08 tests), 0 deferred, all guards
  pass; only the mutation gate fails (`[tool.mutmut]` does not select P0-S08-T07, the
  implementer's change). TESTS_FAIL.md written. `verify.json`, `logs/` and the P0-S03/P0-S05 SQL
  evidence the run rewrote are left uncommitted for the lead.

Update 2026-10-28 (owner answers #202-#203, lead's brief): T01 and T06 rewritten to the new
rows. Graphs (#164): codebase-memory-mcp searched (ConceptRecord status: no P0-S08 code yet);
raw files read: the P0-S08 tests, `p0_s07_refdata.py` (`records`, `load_first`), the P0-S07
ISCO reader. `onet/31.0` and `isco08/08-2021` re-fetched into a new scratch `STD_DATA_DIR`
(env var, no `.env` in this clone). Done:

- T01: file half as before, pillar names per #202, plus a stop when an occupation's iscoGroup
  differs between language files (needed for one expected value per concept); then loads isco08
  and esco and asserts every released concept active and `attributes.isco_group` in the form
  found with the file's ISCO group (#203)
- T06: plan facts of #202 checked on the file, 4-digit codes checked against `ISCO-08 EN.csv`,
  `esco_onet` 7,714 and `isco08_onet` 913 rows equal to the file pairs; negative half unchanged
- failures shown (TESTS_FAIL.md update); 7 xfailed under strict xfail

Next: nothing; waiting for the lead's check.

Open questions (owner or lead; A1, nothing chosen silently). Answered 2026-10-28: 1 (a), 2 (a)
by #202/#203; 3, 5, 6, 7, 8 by the smaller readings of #202. Question 4 is still open:

1. **T06 and the real `ESCO_to_ONET-SOC.xlsx`** (fetched 2026-10-28). Header row 4 is as the
   plan says. But: 8,627 rows have an ESCO code (plan: 8,626 resolvable) and 1 row has none;
   that row is a trailer note in the title column ("This publication uses the ESCO
   classification ... ESCO v1.1.0 used."), with no O*NET code. 913 rows (344 distinct codes) hold
   4-digit ISCO-08 codes (e.g. `1111`), not ESCO occupation codes, so they cannot resolve through
   `esco_code`. Distinct values: 3,349 ESCO/ISCO codes and 958 O*NET codes (the plan's 3,350 and
   959 match only if the empty cell counts as a value). The file says it used ESCO v1.1.0; the
   load is v1.2.1, so some codes may be gone (not checked: no ESCO files). T06 asserts the plan
   (8,626 and 1) and stops there with "stop and ask". Options: (a) the ISCO-code rows become
   crosswalk rows from `isco08` concepts (own source code, e.g. `isco08_onet`), the trailer row
   is the reported empty code, and the plan's numbers become 7,714 ESCO + 913 ISCO rows;
   (b) the ISCO-code rows are a documented exclusion counted in `counts.excluded`; (c) other.
   Recommendation: (a), as it keeps data the file gives; the owner decides.
2. **T01 reads only files.** With the ESCO release present it passes before any loader exists,
   which strict xfail turns into a failure (03 §2). Options: (a) T01 also loads isco08 and esco
   and checks the rule-derived outcome (`attributes.isco_group` in the form T01 found, every
   `released` concept `active`); (b) T01 stays a file-only format gate and the owner exempts it
   from "must fail first". In the cloud it fails on `release esco/1.2.1 missing` either way.
   Recommendation: (a). T01 is written as (b), the table's literal text.
3. **Relation file names.** The plan names `broaderRelationsSkillPillar.csv`; ESCO's CSV files
   may carry a `_<lang>` suffix (not checked). T01 stops when a file starts with
   `broaderRelationsSkillPillar` and is not exactly that name.
4. **`ISCOGroups_<lang>.csv`.** The plan gives no header, so T01 checks only that the file
   exists for every language. T07's generated release has `occupations_en.csv` and
   `skills_en.csv` only; if the loader must require `ISCOGroups_en.csv`, T07 needs its header.
5. **T04 name text.** Each `altLabels`/`hiddenLabels` line and `preferredLabel` is stripped and
   blank lines are dropped (names must be non-blank, P0-S07 step 3). Confirm stripping.
6. **T06 `counts.unresolved_empty_code`.** The plan names the key, not its form; the test accepts
   the count 1 or a list of 1 row. T06 also asserts the direction from `esco` to `onet` (the
   name `esco_onet`, as `isic4_isic5` in P0-S07).
7. **`onet_software` attributes** (for the implementer, no test asserts it): 151 Workplace
   Examples occur with more than one (Element ID, Element Name) pair in `software_skills.csv`;
   the plan's "attributes: element ID and name" does not say whether to keep a list.
8. **`iscoGroup` URI form.** T01 accepts a 4-digit code or `http://data.europa.eu/esco/isco/C` +
   4 digits (ESCO's ISCO concept URI, not checked against the files); any other form stops.

## Implementer

Graphs (#164): codebase-memory-mcp searched (`search_graph`: found `stage.parse_release`, the
`PARSERS` of the P0-S07 loaders, `classify`); graphify and graft not needed. Raw files read:
`stage.py`, `loaders/__init__.py`, `isco.py`, `isic.py` (the pattern), the P0-S08 tests.

Done (2026-10-28):

- `refdata/loaders/esco.py`, `refdata/loaders/onet.py`; `esco` and `onet` in `LOADER_MODULES`
- `stage.py`: `XRow.from_by` (the from side named by an attribute, `esco_code`) resolved in
  `classify` through `aliases_of` (staged records when the authority is being loaded, else its
  active release); `Parsed.empty_code` -> `counts.unresolved_empty_code` (a count, always present);
  `reload_deferred` takes the records for the aliases
- unit tests: `tests/unit/test_refdata_esco_onet.py`; `test_refdata_stage.py` updated (new counts
  key, `LOADER_MODULES`, the "no loader" test now uses `nace2`, two alias tests)
- contract tests: `STD_DATA_DIR=<scratch> pytest tests/contract/p0_s08 --runxfail`: 7 passed
  against a generated ESCO folder (the test writer's dry folder plus the T02/T03 rows, a French
  copy and a `broaderRelationsSkillPillar_en.csv`; scratch only, nothing committed) and the real
  `onet/31.0` and `isco08/08-2021`. The real ESCO release is gated (`release esco/1.2.1 missing`).

Not verifiable in the cloud (no real ESCO files): the real headers (T01), the real `iscoGroup`
form, whether pillar concepts are in `skills_*.csv`, memory and time of the full load.

Open questions for the lead / owner (nothing chosen silently):

1. **q4 `ISCOGroups_<lang>.csv`: unspecified header.** The loader does not read these files (no
   rule in the plan uses them), so nothing needs the header. T07's release without them loads.
   If the owner wants the loader to require them or read them, the plan must give the header.
2. **Skill pillar file header.** The plan names the file but not its columns. The loader finds
   `conceptUri` and `broaderUri` by header text and stops the load if the broader concept is not
   a concept of the release (a parent must exist, P0-S07 step 3). If the real pillar concepts are
   in a file the loader does not read (e.g. skill groups), the real load stops with that message.
3. `onet_software` attributes: `element_ids` and `element_names`, two parallel lists of the
   distinct (Element ID, Element Name) pairs of the example, in file order.
4. Relations to ISCO groups (`Rel parent isco08`) are not validated against `isco08`.

## Red team (round 1)

Graphs (#164): not used; the diff is two loaders and one `stage.py` hunk, read in full. Done
(2026-10-28): own `verify.sh --cloud --step P0-S08` (358 passed, 5 deferred, mutation 0.863 and
0.86), clean clone run, RT-GUARD-05 on a worktree (removed), `redteam/attacks.py.txt` (generated ESCO
release from the real crosswalk codes, real `onet/31.0` and `isco08`), own SQL (A13, A09). Result in
`REDTEAM.md`: 18 PASS, 3 FAIL (F1 C5 suppressions, F2 full-width digits in `iscoGroup`, F3 duplicate
ESCO `code` resolved silently), 2 OWNER (8 three-digit ISCO codes in the O*NET crosswalk, dangling
`isco08` parent), 3 DEFERRED (local).
Next: round 2 re-checks F1-F3 only after the implementer's fix. Open for the owner: the two OWNER
rows. I left the P0-S08 logs/verify.json as the implementer committed them (my run's verify.json is
`redteam/verify_round1_redteam_run.json`); P0-S03/S05/S16 evidence stays dirty and uncommitted.

### Implementer, round 1 fixes (2026-10-28)

Graphs (#164): not used (three small hunks, read in full). Done: F1 `hashlib.sha1(...,
usedforsecurity=False)` in `onet.py` and its unit test, `cast` to a typed `NO_DB` in the
`aliases_of` test (its `{"p"}` argument was also the wrong type, hidden by the `type: ignore`);
F2 `esco.ISCO_GROUP` uses `[0-9]`, unit case `'２５１２'`; F3 `stage.unique_aliases` (used by
`aliases_of`) raises `LoadError` naming both concepts, the attribute and value; `run` adds it to
`errors`, so the release is rejected. Unit cases failed first (DID NOT RAISE), then passed.
Re-ran the red team's A03 and A07 on the generated ESCO release: A03 `２５１２` stops; A07 rejects
onet with the new message. Contract p0_s08 with the generated ESCO folder: 7 passed; unit: 292
passed. `verify.sh --cloud --step P0-S08`: contract pass, deferral pass (5), guards pass,
secrets pass, mutation pass (esco 0.863, onet 0.849); status `failed` only because `lint` fails
on `evidence/P0-S08/redteam/attacks.py` (82 findings, the red team's file; `ruff check`,
`ruff format --check` and `mypy --strict src/` pass without it). Left for the lead.

Round 2 (red team, 2026-10-28): F1-F3 re-checked at 1d07115, all PASS (`REDTEAM.md`). Attack script
renamed to `redteam/attacks.py.txt` (ruff), round 1 moved to `redteam/rounds.md`. The two OWNER
items and the DEFERRED (local) items of round 1 stay with the lead. No `verify.sh` run this round.

### Test writer, ESCO-1 (a) (2026-11-05)

Graphs (#164): not used; the change is one header constant and one T01 block, read in full. Done:
`naceCode` added to `ESCO_HEADERS["occupations"]`; T01 compares occupations and skills languages
only (ISCOGroups own list); T01 asserts no `naceCode` value is stored. Run (local, one worker): 5
failed, 2 passed; T01-T04 fail on the loader's header rejection naming `naceCode` (expected); the
strict header check still stops on a renamed column (scratch copy). Details in TESTS_FAIL.md.
Not changed: `tests/pending.txt` (P0-S08 not listed), the plan text (header still marked UNVERIFIED).

Open question (lead/owner): **T06 duplicate rows.** Every `occupations_<lang>.csv` holds 4
occupations twice (same conceptUri, `code` and `naceCode`, only `modifiedDate` differs), so T06's
oracle stops on "codes on more than one occupation". Options: (a) the test and loader treat rows
with the same conceptUri as one concept (latest `modifiedDate`), T06 checks unique code per
conceptUri; (b) keep the stop (the release is rejected). Recommendation: (a).

### Test writer, ESCO-2 (2026-11-05)

Graphs (#164): not used; read in full the loader `esco.py`, `csv_dicts`, `support/cli.py::child_env`
(PYTHONPATH passes through, used for the dry runs). Done: `latest_rows` applied to T01, T02/T03
(`esco_row`), T04, T06; T01 checks duplicated concepts stored once with the latest rows' data; T07
second generated release with a duplicate pair. Runs and dry runs in TESTS_FAIL.md. Not changed:
`tests/pending.txt`, the plan. T07's second half widens a test whose ID names only the extra column
(the lead's suggestion); confirm or move it.

Open questions (lead/owner):

1. **T06 against #260.** T06 still asserts the #202 numbers (`ESCO_ROWS` 7,714, `ISCO_ROWS` 913,
   `XWALK_ISCO_CODE` 4 digits); #260 (10-29) makes every code without a dot an ISCO-08 code
   (`esco_onet` 7,706, `isco08_onet` 921). Not changed here (outside ESCO-1/ESCO-2).
2. **Crosswalk codes missing in v1.2.1.** The workbook says it used ESCO v1.1.0. Against v1.2.1,
   46 codes (148 rows) do not resolve: 8 without a dot (`213`, `216`, `311`, `612`, `622`, `818`,
   `821`, `921`, ISCO-08 by #260) and 38 ESCO codes (140 rows) that no v1.2.1 occupation has. The plan
   says "any other unresolved code fails". Options: (a) report them like the empty code (a count),
   the release loads; (b) keep the rule, the onet load fails while esco is v1.2.1; (c) map through
   an ESCO v1.1.0 to v1.2.1 change list (not checked that one exists). Recommendation: (a).
3. **Skill pillar targets outside the skills files.** With naceCode and latest-wins in a scratch
   loader, the real load stops at `broaderRelationsSkillPillar_ar.csv: http://data.europa.eu/esco/
   isced-f/00 is not a concept of the release` (implementer's question 2 of 2026-10-28). Not counted.

### Test writer, #260 and #261 (2026-11-05)

Graphs (#164): not used; read in full T06, T07, `onet.py` (crosswalk split), the validate block of
`stage.py`, `esco.parse`. Done: T06 to #260 (`XWALK_ISCO_CODE` 1-4 digits; 7,706 / 921 rows; the
#202 facts 913 / 344 kept as the 4-digit subset); T07 gains a #261 half (missing isco08 parent:
deferred while isco08 is inactive, rejected and named when it is active). Runs and dry runs in
TESTS_FAIL.md. Not changed: `tests/pending.txt`, the plan, HANDOFF.md.

Open questions (lead/owner):

1. **#261 placement.** No contract row names #261, so its half went into T07 (the M test, which the
   mutation gate runs; the ESCO-2 half went there too). T07 now reads the real `isco08` release
   (marked `refdata`). Confirm, or give it its own row (T08) in the plan.
2. **#261 "loaded when it activates".** The parent link is stored in the ESCO ConceptRecord's
   `relations`; there is no separate table, so it is unclear what changes when `isco08` activates
   after `esco`, and what happens if the target is missing then (fail isco08's activation, as a
   deferred crosswalk row would, #192?). Not asserted; only "esco loads while isco08 is inactive".
3. **"Naming it" in counts.** T07 asserts the missing code is in `authority_release.counts` (Staging
   flow step 3: validation results go to counts) and in the load's message. Confirm.
4. T06 still stops on the 38 ESCO codes (ESCO-3, queued; behaviour unchanged).

### Implementer, ESCO-1, ESCO-2, #260, #261 (2026-11-07)

Graphs (#164): codebase-memory-mcp indexed (no new symbols needed); graphify and graft not used.
Raw files read in full: `esco.py`, `onet.py`, `stage.py` (validate/classify/run), the P0-S08 tests.
Local-only mode (#273-#276), one worker. A reboot on 11-05 lost no work (WIP 33bd709 intact).

Done:

- `esco.py`: `naceCode` is the 15th occupation column, read by the strict header check and never
  stored; `latest_rows` keeps one row per conceptUri (latest `modifiedDate`; two different rows with
  the same time, or an unparsable date, stop the load); ISCOGroups files are not read (own list).
- `onet.py`: a crosswalk code of 1-4 ASCII digits (no dot) goes to `isco08_onet` (#260).
- `stage.py::check_relation_parents` (called in `run`): a `parent` relation to another authority
  whose target is missing from that authority's staged or active release is an error naming it;
  with neither the link is deferred (#261). ponytail: not re-checked when that authority activates
  later (the lead's open question: should isco08's activation fail?).
- Unit tests (tests/unit): latest wins, tie, bad date, naceCode not stored, 3-digit and full-width
  crosswalk codes, `check_relation_parents`. 49 pass in the two touched files; ruff and mypy clean.

Contract run, real data (`pytest tests/contract/p0_s08 --runxfail`): T05 and T07 pass. T01-T04 stop
only at ESCO-4: `broaderRelationsSkillPillar_ar.csv: .../isced-f/00 is not a concept of the release`.
Proof they stop nowhere else: a scratch `STD_DATA_DIR` (hard links, new SHA256SUMS, outside the repo)
with the real ESCO minus the `broaderRelationsSkillPillar*` files: T01-T04 4 passed. T06 stops at its
own oracle before any load: 38 ESCO codes that no v1.2.1 occupation has (ESCO-3). Checked by hand:
all 921 dotless crosswalk codes are ISCO-08 codes of the isco08 release, so nothing else is open.
Not run: full verify.sh and the mutation gate (the lead runs them).

### Test writer, ESCO-3 and ESCO-4 (2026-11-07)

Graphs (#164): not used; read in full `esco.py`, `stage.py::classify`, `::check_relation_parents`,
`::build_counts`, `iscedf.py`, the P0-S08 tests. Done: T06 to ESCO-3 (38 codes / 140 rows as file
facts, 7,566 `esco_onet` rows, codes named in `counts`; generated ESCO code counted and loads; new
generated dotless code not in isco08 rejected); T03 real isced-f link (`F0613`, deferred); T07
ESCO-4 half (resolved with iscedf2013 active; a lost code rejected and named). ISCED-F reader copied
into `p0_s08_refdata.py` (the P0-S07 module cannot be imported, `ponytail:` note). Runs and dry runs
in TESTS_FAIL.md. Scratch data dir `~/std-scratch-s08-tw` (hard links, not used in the end; not
deleted). Not changed: `tests/pending.txt`, the plan, HANDOFF.md.

Open questions (lead/owner):

1. **Skill groups (new).** `broaderRelationsSkillPillar_<lang>.csv` (20,819 rows per language) also
   has 10,578 skill -> SkillGroup rows and 416 SkillGroup -> SkillGroup rows (`skill/...` URIs in
   `skillGroups_<lang>.csv`, which the loader does not read), and 220 rows whose child is an isced-f
   node (208 isced-f -> isced-f, 12 isced-f -> SkillGroup). ESCO-4 covers only isced-f parents of
   skills, so the real load stops next on these. Options: (a) skip rows whose child or parent is
   not a skill of the release and count them (rec.; dry X: T01, T02, T04 pass then); (b) load
   `skillGroups_<lang>.csv` as concepts; (c) stop and keep failing.
2. **NFD codes and #261.** 2 of the 112 isced-f codes that are skill parents, `0410` and `0710`
   ("... not further defined"), are aggregate codes iscedf2013 does not load (#189). With iscedf2013
   active, the #261 rule rejects the real ESCO release. So T03 checks the real link deferred
   (iscedf2013 not loaded), and T07 checks resolution on generated data. Options: (a) count them
   like ESCO-3 and load (rec.); (b) link them to the parent field (`F041`, `F071`); (c) fail.
3. **`F` + digits.** ESCO `isced-f/0613` -> iscedf2013 `F0613` is the test's reading: 211 of 220
   isced-f labels equal the `F` code's English name (case-folded), 5 differ only by "(icts)",
   4 (`0228`, `99`, `999`, `9999`) have no `F` code (none is a skill parent). Confirm.
4. **ESCO-3 key.** T06 finds the 38 codes anywhere in `counts` and keeps `counts.unresolved` empty
   (the existing assertion); the key name is the implementer's. T06's earlier generated half
   ("unresolved ESCO code -> rejected") now expects counted-and-loaded (ESCO-3), and "any other
   unresolved code fails" moved to a generated dotless code not in isco08. Confirm.

### Test writer, ESCO-5, ESCO-6, ESCO-7 (2026-11-07)

Graphs (#164): not used (same files as the previous section, read in full). Done: T01-T04 load
`iscedf2013` before `esco`; T01 checks the skill pillar against the files (ESCO-5 count, ESCO-6
codes named, stored parents and iscedf2013 parents); T03's `F0613` resolves; T07 adds an aggregate
code (counted, loads) and a deferred load. Runs and dry runs in TESTS_FAIL.md (full dry loader: 7
passed). Reading applied to ESCO-5: a row is skipped when its child is not a skill of the release
or its parent is neither a skill nor an isced-f URI (option (a) as asked); this includes the 220
rows whose child is an isced-f node (the file types them `SkillGroup`). The ESCO-5 count is
accepted as a number or list equal to the 11,214 distinct pairs or the 313,992 rows, under any key;
ESCO-6 codes must be named (`F0410` or the isced-f URI) in `counts`. Not changed: `tests/pending.txt`,
the plan. Scratch data dir `~/std-scratch-s08-tw` (hard links) still there, not deleted.

### Implementer, ESCO-3 to ESCO-7 (2026-11-07)

Graphs (#164): codebase-memory-mcp used for symbol lookups (hook output); graphify and graft not
used. Raw files read: `esco.py`, `onet.py`, `iscedf.py`, `stage.py` (validate/classify/run/reload),
the P0-S08 tests and the test writer's sections above. Local-only mode, one worker.

Done:

- ESCO-5/4/7 `esco.py::skill_parents`: skill -> skill is a `parent`; skill -> `isced-f/<2-4 digits>`
  is `Rel(parent, iscedf2013, F<digits>)`; every other row (child not a skill, parent neither a
  skill nor isced-f) is skipped and counted: `counts.skill_pillar_skipped` (distinct pairs) and
  `skill_pillar_skipped_rows`. The old "pillar is not a concept" stop is gone (ESCO-5 replaces it).
- ESCO-6 `stage.py::check_relation_parents` returns (errors, excluded targets). A missing target
  that the target authority's active release lists in `counts.aggregate_codes` is not an error; it
  is named in `counts.excluded_parents` (`iscedf2013:F0410`). `iscedf.py` now writes
  `counts.aggregate_codes` (the 53 codes it already excluded); `stage.excluded_codes` reads them
  from active releases (`EXCLUDED_CODES_SQL`). A code in neither list is still the #261 error.
  Change outside the step's two loaders (P0-S07 `iscedf.py`, `stage.py`): lead to confirm.
- ESCO-3 `stage.classify`: a `from_by` value (ESCO `code`) that no concept has goes to
  `Classified.unmatched` (counts `unmatched`, `unmatched_count`, naming `esco:<code> (esco_onet)`),
  the load succeeds; if any other side of the row is missing the row is unresolved and fails.
  `reload_deferred` returns the unmatched too (3-tuple).
- Unit tests: pillar parents/isced-f/skipped, classify unmatched, check_relation_parents excluded,
  build_counts keys, iscedf `aggregate_codes`. Three existing unit assertions changed to the new
  behaviour (pillar "gone" stop, classify unknown, check_relation_parents return value).

Run: `uv run pytest tests/unit` 326 passed (log `~/std-logs/P0-S08-impl-unit.log`); ruff and
`mypy --strict src` clean; `pytest tests/contract/p0_s08` (one worker, real releases) 7 passed in
155 s (log `~/std-logs/P0-S08-impl-contract.log`). Mutation gate: see the report. Not run: full
verify.sh. Docs: TECHNICAL_IMPLEMENTATION.md does not exist yet (named as missing).
Open question: `ponytail:` the ESCO-6 exclusion trusts the active iscedf2013 release's counts; an
iscedf2013 release loaded before this change has no `aggregate_codes`, so its NFD links would
fail as lost codes until it is loaded again.

Mutation gate (`scripts/mutation_gate.py --step P0-S08`, log `~/std-logs/P0-S08-impl-mutation.log`):
NOT run to a result on this laptop. mutmut's stats run collects the P0-S06 M tests, and
`P0-S06-T06` fails there with `PermissionError: /proc/<pid>/root/data` (dockerd runs as root, the
test reads the container's root through /proc as the user); "failed to collect stats", exit 1. It
is not caused by this change (the same test is outside P0-S08). Not worked around (B7). The lead
runs the gate where that test can pass.

### Implementer, #262 (ESCO file headers, 2026-11-08)

Graphs (#164): not used (header check only); raw files read: `esco.py`, `p0_s08_refdata.py`, T01.
Real ESCO v1.2.1 at `/home/benchmark/data/public/reference-data/releases/esco/1.2.1` (read only),
first lines of all files (BOM stripped, 28 + 27 + 28 files, each set has one identical header):

- `broaderRelationsSkillPillar_<lang>.csv` (28 languages, incl. `ar`):
  `conceptType,conceptUri,conceptLabel,broaderType,broaderUri,broaderLabel`
- `ISCOGroups_<lang>.csv` (27 languages, no `ar`):
  `conceptType,conceptUri,code,preferredLabel,status,altLabels,inScheme,description`

Match: `esco.py::pillar_pairs` finds `conceptUri` and `broaderUri` by header name (both present,
column order free); the pillar helper in the tests reads the same names plus `conceptType` and
`broaderType`; T01 checks `{conceptUri, broaderUri, broaderLabel}`. `ISCOGroups` files are not read by
the loader and no test asserts their header, so nothing mismatches and no code change is needed.
The header of `ISCOGroups` is recorded here only (the plan text is the lead's).

Run (server clone `standard-c`, fast-forwarded to facde2f, under `flock /tmp/std-heavy.lock`, log
`~/std-run/c-s08-262.log` on the server): `pytest -q --runxfail tests/contract/p0_s08 tests/unit`:
`2 failed, 371 passed in 193.66s`. All P0-S08 contract tests pass on the real ESCO v1.2.1. The 2
failures are `tests/unit/test_cli.py::test_unbuilt_commands_exit_2[argv0]` and
`test_refdata_fetch.py::test_cli_names_the_missing_option_and_the_missing_data_dir`: both expect
`std refdata seed` to exit 2 (unbuilt), but P0-S13's `seed` now exists (exit 1); not P0-S08, for the
P0-S13 implementer or test writer. Open: none for #262.
