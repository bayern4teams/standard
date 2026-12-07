# P0-S14 progress (PROCESS-1: one agent writes the tests, then implements)

Graph use: graphify/graft/codebase-memory were consulted lightly (codebase-memory hits only
confirmed symbols); the code was read directly from `src/standard` (events.py, refdata/seed.py,
crosswalk.py, cli.py, loaders) because the plan names the files.

## Test writer (done: TEST commits)

- Tests: `tests/contract/p0_s14/` (T01, T03-T06 on `refdb_loaded` in `test_p0_s14_full.py`; T02 and
  the other rules on a planted world in `test_p0_s14_planted.py`; helpers in `p0_s14_refdata.py`).
- Extra tests with no table ID (the plan's rules the full data cannot show): authority, trust,
  Wikidata link, D7 ambiguity, event counts. They are named for what they check.
- No test is M in the plan's table: `MUTATE.txt` lists no module (the gate passes without mutmut).

## Open choices (the plan is silent; report to the lead)

1. **Command.** The plan names no CLI command for the suggestions (02 §4 table has none). Tests
   drive `std refdata suggest` (one constant `SUGGEST` in `p0_s14_refdata.py`). Options: a new
   `std refdata suggest` (recommended: wired, same style as `seed`); run it at the end of `std
   refdata seed` (then T04's "second run" is a second seed); a Python-only function (orphan, F6).
2. **Migration number.** The plan says `stdwork/0002_merge_suggestion.sql`, but `0002_lookup_read_only`
   exists (#179). Same case as #258 for P0-S09: take the next free number, `0003_merge_suggestion.sql`.
   P1-S01's planned `0003_bindings_values.sql` then needs `0004`.
3. **StatCan branch.** Neither the `cip2010_cip2020` / `statcan_cip_iscedf` loaders (#239: deferred) nor
   their files exist (no release under STD_DATA_DIR), and `ref.concept_crosswalk` has no column for
   the `partial` flag. So no `statcan_cip_iscedf` proposal can be made; every CIP 2020 code gets its
   `name_similarity` proposal, as the rule gives for "codes with no StatCan row". T05 checks the
   StatCan clause on whatever rows exist (none today). Needs: loaders and a home for `partial`.
4. **Code names.** Names of `name_type = 'code'` (ISIC "62", NAICS "62") are not compared for identical
   names or CIP similarity: they would suggest unrelated industries. The plan says "trusted
   norm_name". Locked in the planted test; change it if the owner wants codes compared.
5. **Wikidata links.** The attributes read: lei -> gleif, ror -> ror (`https://ror.org/<id>`), geonames_id,
   isco, isic4, nace2, naics (naics2022), cip. Not read: esco_uri (the ESCO external_id is a URI with
   a skill or occupation path), website, ticker (not identifiers of one concept).
6. **Event.** One `merge.suggest` event per run (also a run that adds nothing), subject_kind `run`,
   payload `{"counts": {reason: rows added}}`.
7. **Authority of an entity** = the authority of its seed concept. No status filter.

## Test correction (test writer's own error, found at the first implementation run)

`test_identical_trusted_names_of_different_authorities_are_suggested_and_only_those` expected two
pairs; the planted world holds a third legitimate one (`go_tech_1` linguist, `go_tech_2` O*NET:
trusted `gox`, different authorities), planted for the D7 ambiguity case. The plan's rule suggests it,
so the expected set was wrong, not the code. The pair was added to the expected set (a stronger test:
nothing was removed or loosened). No plan test (T01-T06) changed.

## Implementer (done)

- Built: `refdata/merge_suggest.py`, `migrations/stdwork/0003_merge_suggestion.sql`, `std refdata
  suggest` in `cli.py`, unit tests `tests/unit/test_refdata_merge_suggest.py`.
- Server run (`~/std-run/standard`, full data cached): `tests/contract/p0_s14 tests/unit`: 384 passed
  in 160 s. A first run was killed after 25 min: the T06 oracle query in the test planned a join
  badly on the CPE-sized technology names; fixed with `MATERIALIZED` in the test's own SQL (test
  commit 12b8e72), not a change of expectation.
- `tests/unit/test_migrate.py` throwaway migration number: lead's order, separate TEST commit 40886fd.
- `scripts/verify.sh` was not run (the lead's brief).
- Docs: TECHNICAL_IMPLEMENTATION.md, ARCHITECTURE.md do not exist yet; `docs/implementation/02`
  (locked) lacks the `std refdata suggest` row.

## red team round 1 (2026-12-07)

Done: step suite re-run three times (planted 7 green twice by me; unit 27 green; full-data 6
blocked), 5 own probes (`redteam/test_rt_p0s14.py`, copy-run pattern, copy removed), mutation gate
(`redteam/raw_mutation_gate.txt`, vacuous by design), the scipy C5 pyproject probe, guards.
Report: `REDTEAM.md` (11 pass, 0 fail, 1 limit, 2 owner, 2 deferred). Graphs used: none (#164 —
one step file + one migration, read directly).
Next / open questions (for the lead): (1) OWNER — cached volume `std-test-refdb-357229ba` is
WAL-damaged (external SIGTERM killed run 1's seed mid-write at ~24 min, exit 143; WAL writes fail
deterministically after); restore per B2 (`docker volume rm`, ~35 min reload) then re-run
`pytest tests/contract/p0_s14 -q` and `verify.sh --cloud --step P0-S14`; every `refdb_loaded`
step errors until then — freeze/remove the volume, do not reuse. (2) F1: the scipy.stats C5
exception belongs to P1-S14, not to this step (see REDTEAM.md). (3) N2: the `std_app` UPDATE
grant on the suggestion tables vs RT-DATA-03 — owner triage.
