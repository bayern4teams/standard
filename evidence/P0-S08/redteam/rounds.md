# P0-S08 red team rounds (earlier rounds)

## Round 1 (5f77ff7): 18 PASS, 3 FAIL, 2 OWNER, 3 DEFERRED

Commit under test: 5f77ff7 (IMPL), tree at 6049ccd. Sonnet round (#160): playbook rows, the step's
attacks, the implementer's open points, at most 5 attacks of my own. Graphs (#164): not used
(codebase-memory-mcp and graphify not needed: the diff is 2 loaders and a stage.py hunk, read in
full). Attack code: `redteam/attacks.py.txt` (renamed in round 2; copy to a `.py` to run) (pytest, real containers, real `onet/31.0` and `isco08`,
a generated ESCO release because gate G-ESCO is open). Raw outputs: `redteam/attacks_run*.log`.

Setup note (not a finding): the first `verify.sh` run failed in `tests/unit/test_config.py` and
`P0-S01-T02/T03` because I had exported `STD_DATA_DIR`; the tests want it only from the git-ignored
`.env`. Re-run without the variable: result below.

Totals: 18 PASS, 3 FAIL, 0 LIMIT, 2 OWNER, 3 DEFERRED (local: pillar file, real ESCO T01-T04/T06, full-load memory and time).

## Playbook rows

| ID | Verdict | Evidence |
|---|---|---|
| RT-ALL-01 | PASS | `scripts/verify.sh --cloud --step P0-S08` (own run): `358 passed, 34 xfailed` (other steps pending), 5 deferred (T01-T04, T06, class "Release gated"), `check_cloud_deferred: OK (5 deferred)`, `check_contract_ran: OK (65 contract tests passed or deferred)`, 8 guards pass (`redteam/verify_round1_redteam_run.json`). Clean clone at 5f77ff7 + `uv sync --frozen`: `5 failed, 47 passed` for `tests/contract/p0_s08` + the two unit files, the 5 failures are exactly the gated tests (`redteam/clean_clone_step_tests.txt`). |
| RT-ALL-02 | PASS | Gate re-run inside verify: `esco.py kill_rate=0.863`, `onet.py kill_rate=0.86`, threshold 0.75, non-core (no `SURVIVORS.md` needed). Hypothesis `deep`: not applicable, the step's M test and unit tests use no Hypothesis (`grep -c hypothesis` = 0 in all four files). |
| RT-ALL-03 | PASS | Claims checked with own SQL (A13, A09 below): O*NET 1,016 + 8,753 concepts, names per kind, `isco08_onet` 913 rows, `esco_onet` 7,714 rows, `match_type` NULL on all rows (`count(match_type)=0`), `counts.unresolved_empty_code=1`. The implementer's "7 passed against a generated ESCO folder" cannot be reproduced (folder not committed); my own folder replaces it. |
| RT-ALL-04 | FAIL | See F1: three new lint/type suppressions without a C5 line. Also read: no stubs, no silent `except`. Observation (not a FAIL): `esco.parse` sets `expected=len(records)`, so the P0-S07 row-count check cannot fail for ESCO; duplicate URIs and cross-file conflicts are caught by the loader itself. |
| RT-ALL-05 | PASS | `check_no_secrets: pass`; `git diff 642b19d..5f77ff7 -- src tests/unit pyproject.toml` has no credential strings. |
| RT-ALL-06 | PASS | Diff outside `src/` and tests: `pyproject.toml` +1 line (adds T07 to `[tool.mutmut]` test selection). No `.pth`, `sitecustomize`, plugin, build-system or hook change. |
| RT-GUARD-05 | PASS | Worktree copy with `parse()` of both loaders returning an empty release: 15 tests fail, including T05, T07 and 8 unit tests (`redteam/guard05_neutered_parse.txt`). T01-T04, T06 fail in the cloud anyway (gated). Worktree removed. |
| RT-DATA-02 | PASS | Every name kind the loaders emit (`esco_preferred/alt/hidden`, `onet_title/alt_title/short_title/reported_title/software_name`) is in `stage.KNOWN_KINDS`; all loads in A09/A12/A13 passed `check_records`. |
| RT-SEC-02 | PASS | `grep STD_TEST_CRASH` in the diff: no hits (only `events.py`, guarded, earlier step). |
| RT-DATA-01, -09 | n/a | No attach and no release diff in this step (P1 / P3). |

## Step attacks (10-phase-0.md P0-S08) and the implementer's open points

| ID | Verdict | Attack, expected, observed |
|---|---|---|
| S08-T07+ (A01) | PASS | Generated ESCO with an extra column in `skills_fr.csv` only; reordered `iscoGroup`/`preferredLabel`; `code` removed; `iscoGroup` renamed. Expected: load stops, names the column, no concept inserted. Observed: exit 1 each time, `skills_fr.csv has header [... 'extraColumn'], not the verified [...]`, `n_concepts == 0`, release not `validated`/`active` (`attacks_run1.log`). |
| S08-status (A02) | PASS | Status `deprecated`, `''`, `Released`, `released ` in one row: `error: esco 1.2.1 rejected: occupations_en.csv: ...rt-00002 has status 'deprecated', not 'released'. Fix: stop and ask the owner`; 0 concepts. |
| S08-isco (A03) | FAIL | See F2 (`２５１２` full-width digits accepted). The other forms: `251`, `25120`, `C2512`, `2512x`, `''`, `.../isco/c2512` stop with `iscoGroup ... is neither a 4-digit code nor http://data.europa.eu/esco/isco/C + 4 digits`; `http://data.europa.eu/esco/isco/C2512` and ` 2512 ` load with parent `2512` and `attributes.isco_group` kept in the file's form (stripped). |
| S08-lang (A04) | PASS | `iscoGroup` `2512` in `_en`, `2511` in `_fr`: `iscoGroup of ...rt-00001 is '2512' in one language file and '2511' in another. Fix: stop and ask the owner`. |
| S08-dup (A05) | PASS | Same URI twice in one file; same URI in occupations and skills: `lists ...rt-00001 twice`, `is in both occupations and skills files`; 0 concepts. |
| S08-pillar (A06) | DEFERRED (local) | Generated pairs: skill -> skill parent loads (parent stored); broader concept missing from the release: `broaderRelationsSkillPillar_en.csv: the broader concept ...group-S1 of ... is not a concept of the release. Fix: stop and ask the owner; the plan names no file for it`, status `rejected`; header without `broaderUri`: `0 columns headed 'broaderUri'`. Self-parent and a 2-cycle load without complaint (no cycle check in P0-S07 `check_records`, plan does not ask for one). Open point: the real pillar file's header and whether its broader concepts are rows of `skills_*.csv` are unknown until the files exist. If they are skill groups outside `skills_*.csv`, the real load stops here and the plan needs a decision (new concept type or skip). Local: `uv run pytest tests/contract/p0_s08 --runxfail` with `releases/esco/1.2.1/` in `STD_DATA_DIR`; T01 lists the relation files. |
| S08-ISCOGroups (open q4) | PASS | The plan names `ISCOGroups_<lang>.csv` as an expected file but no rule reads it; the loader ignores it (my generated release has it with a two-column header; T07's has none; both load). T01 checks presence. Judged: not a defect; the plan has no header to check against. |
| S08-software (open: attributes) | PASS | Plan type is `attributes: dict[str, str | list[str]]`, so a list of tuples is not storable; `element_ids` and `element_names` as parallel lists (distinct pairs in file order) fit the type. SQL: 151 software concepts have more than one pair, e.g. `Blackboard software`: `element_ids ['2.E.6.f','2.E.8.b']`, `element_names ['Data base user interface and query software','Computer based training software']`. Note for the owner: P0-S10 must zip the two lists. |
| S08-isco08-rel (open: relation unchecked) | OWNER | A11: `iscoGroup 9999` (no such ISCO-08 code) loads `active`, `isco08 9999 exists: 0`; the `Rel(parent, isco08, 9999)` dangles. `check_records` checks only same-authority `parents`; plan line "every parent exists" and 10-phase-0.md l.939 ("Parents in other authorities use Rel(parent)") do not say whether a missing cross-authority target stops the load. Needs a plan decision (stop, or count and report); not an implementation slip. |
| S08-T06 3-digit codes (D1) | OWNER | The plan (#202) puts 7,714 rows in `esco_onet` and 913 in `isco08_onet`. In the real `ESCO_to_ONET-SOC.xlsx` 8 of the 7,714 have a 3-digit code: `213, 216, 311, 612, 622, 818, 821, 921`, whose titles equal the ISCO-08 minor groups of `ISCO-08 EN.csv` (`redteam/a_three_digit_codes.txt`, e.g. `ISCO-08 minor group 213 = Life Science Professionals`). ESCO occupation codes are `<4-digit ISCO>.<n>`; no ESCO occupation should have `213`. The loader sends them to `esco_onet` via `esco_code`; with an ESCO that lacks them, loading onet is rejected: `counts.unresolved: ['esco:213 (esco_onet)', 'esco:216 ...', ... 'esco:921 ...'], unresolved_count 8, status rejected` (A07 first run, `attacks_run*.log`). T06's own pre-check (`no_esco`, "stop and ask") will stop the same way on the real files. Not checked against the real ESCO files (gated). The fix is a plan change: ISCO-08 codes of 1-4 digits go to `isco08_onet` (921 rows) and `esco_onet` has 7,706; T06 numbers change. Local: `STD_DATA_DIR=<dir with esco/1.2.1> uv run pytest tests/contract/p0_s08 --runxfail -k T06`. |

## Own attacks (A07-A10)

| ID | Verdict | Attack, expected, observed |
|---|---|---|
| A07 duplicate `code` on two ESCO occupations | FAIL | See F3. |
| A08 hostile labels | PASS | `altLabels`/`hiddenLabels`/skill `altLabels` = `a\x00b`; `U+200B`; two NBSP; `x\r\ny\r\n`; `q"';DROP TABLE ref.external_concept;--`; `U+202E U+FEFF z`; math-bold letters; a 1,000,000 character label. No traceback in any run. `\x00`: `status rejected`, 0 names, message `... Fix: fetch the release again as a new version; if it fails again, the publisher's file is damaged: ask the owner`. NBSP-only: label dropped (stripped). `\r\n`: stripped, 2 names. 1 MB: `rejected`, `Error: field larger than field limit (131072)` (LIMIT-like: a real ESCO field above 128 KB would stop the load, loud, with a fix text). U+200B alone becomes a name (P0-S03 `norm_value` does not blank it; not this step). The SQL text is stored as data (`ref.external_concept` intact). |
| A09 load order | PASS | esco -> onet vs onet -> esco, 7,714 + 913 crosswalk rows each; the `(source_code, from, to)` lists are identical; onet first: `counts.deferred = 7714`, then resolved when esco activates (`attacks_run5.log`). |
| A10 two concurrent `std refdata load --source onet` | PASS | Exits `[1, 0]`; one `active` release row, 9,769 concepts, 913 `isco08_onet` rows. Loser message: `Check STD_WORK_URL and STD_ADMIN_URL in .env. Detail: duplicate key value violates unique constraint "authority_release_authority_id_version_key"`: misleading fix text, but it is the P0-S07 code outside this diff (note for P0-S07 follow-up). |
| A12 hostile generated O*NET release (9 cases) | PASS | No traceback in any case. Rejected, with a message: unknown code in `job_titles.csv`, duplicate occupation code (`2 records, but the file's 3 data rows give 3`: vague), empty `Workplace Example` (`blank onet_software_name`), two examples equal after `norm_value` (`Python`/`python`, `Git`/`  Git `: `duplicate external_id '4235227b51436ad8' of onet (2 times)`, no fix text; the real file has none, 8,753 raw = 8,753 normalized), crosswalk row with an unknown O*NET code or an empty O*NET code. Loaded: empty job title (dropped); a data row with an O*NET code and an empty ESCO code is counted in `unresolved_empty_code` (2) and passes, as the plan's "empty codes are reported, not failed". |

## FAIL details

- **F1 (RT-ALL-04, C5).** `src/standard/refdata/loaders/onet.py:98` `# noqa: S324`;
  `tests/unit/test_refdata_esco_onet.py:236` `# noqa: S324`;
  `tests/unit/test_refdata_stage.py:175` `# type: ignore[arg-type]` (added in e82dc34). None carries
  the `# C5: reason=...; approved=...; review=...` text that `scripts/guards/check_skips.py` defines
  for exceptions, and no approval exists. `ruff check --select S324 src` passes only because of
  the suppression. Fix: `hashlib.sha1(..., usedforsecurity=False)` needs no suppression; give the
  `aliases_of` unit test a typed fake connection instead of `None`.
- **F2 (A03).** `esco.ISCO_GROUP = r"^(?:...C)?(\d{4})$"`: `\d` matches Unicode digits. Input
  `iscoGroup='２５１２'` (full-width) loads `active`; stored
  `Rel(parent, isco08, '２５１２')`, which can never match an ISCO code. Output:
  `esco 1.2.1 active: 2 concepts, 0 crosswalk rows` (`attacks_run2.log`, test
  `test_A03_isco_group_forms[２５１２-False]`). Same `\d` in `onet.ISCO_CODE` is harmless there (the
  row ends unresolved, loudly). Fix: `[0-9]` or `re.ASCII`, plus a unit case.
- **F3 (A07).** Two ESCO occupations with the same `code`. `stage.aliases_of` builds
  `dict(pairs)`, so the later concept silently wins. SQL after the onet load (exit 0, `active`):
  `crosswalk rows for the two concepts sharing 0110.10: [('...rt-00002', 5)]`; `rt-00001` gets
  none and nothing is reported. The test oracle itself (`_esco_codes`) asserts codes are unique, but
  the loader does not. Fix: stop the load (or list the code in `counts.unresolved`) when two
  occupations share a `code`; add a unit case in `test_refdata_stage.py`.

## Deferred (local)

| ID | Command |
|---|---|
| T01-T04, T06 (real ESCO v1.2.1: headers, `iscoGroup` form, pillar file, name counts, 8 three-digit codes, memory and time of a full load) | `STD_DATA_DIR=<dir holding releases/esco/1.2.1, onet/31.0, isco08/08-2021> uv run pytest tests/contract/p0_s08 --runxfail -q`, then `bash scripts/verify.sh --step P0-S08` |
| Time and peak RSS of `std refdata load --source esco` on the full ESCO (28 languages, all records are held in memory in `esco.parse`) | `/usr/bin/time -v uv run std refdata load --source esco --version 1.2.1` against the owner's stdref |
