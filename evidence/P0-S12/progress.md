# P0-S12 progress

## Test writer

Graphs (#164): graphify queried ("wikidata vocab loader std_vocab"): it holds the plan documents
only (P0-S12, handoff 03 and archive nodes), no loader symbols; graft and codebase-memory-mcp not
needed (no P0-S12 code exists). Raw files read: the P0-S06, P0-S07 and P0-S11 contract helpers
(reused: `data_env`, `fresh_stdref`, `load`, `load_first`, `release_row`, `active_release`,
`RECORDS_SQL`, `write_sums_and_manifest`, `release`), `tests/support/*`, the `wikidata` entry of
`src/standard/refdata/sources.py`, `fetch.py::resolve`, `stage.py` (`Parsed`, `LOADER_MODULES`,
`KNOWN_KINDS`), `cli.py::PLANNED`, `migrations/stdwork/0001_core.sql` (`vocab.approve`,
applies_to_ref true).

External facts read for the oracles (2026-10-28): W3C "SPARQL 1.1 Query Results CSV and TSV
Formats" §4 (variables line with `?`, one line per solution, IRIs `<…>`, literals `"…"@lang`);
wmde/WikibaseDataModel `src/Entity/ItemId.php`, `ItemId::PATTERN = '/^Q[1-9]\d{0,9}\z/i'`.
No release was fetched: the Wikidata extract is behind the QLever gate (handoff 02), and the
cloud has no `.env`/`STD_DATA_DIR`, so T02 meets `release wikidata/<date> missing` once its query
check passes.

Done:

- `tests/contract/p0_s12/p0_s12_refdata.py`: the 12 properties, a static `.rq` checker, a
  generated-release writer in SPARQL TSV form (one `<P>.tsv` per property, SHA256SUMS,
  MANIFEST.json), a TSV row counter, the vocabulary YAML writer/reader, `approve_vocab` (the
  owner-only `std vocab approve` under a pseudo-terminal, typing the first `approve vocab <token>`
  it prints), SQL readers of concepts, releases and `vocab.approve` events
- `test_p0_s12_wikidata.py` T01-T04, `test_p0_s12_vocab.py` T05-T07, `MUTATE.txt`
  (loaders/wikidata.py, loaders/vocab.py; T03, T07); `P0-S12` in `tests/pending.txt`
- `pytest tests/contract/p0_s12 --runxfail -n 4`: 7 failed, each on the missing behaviour
  (see TESTS_FAIL.md)
- the pty loop, the `.rq` regexes (on the §4.11 example with `?id`), the TSV writer and the YAML
  round trip checked with a scratch script outside the repository

- `bash scripts/verify.sh --cloud --step P0-S12` at c0e1f20 (seed 565723102): 8 guards pass,
  343 passed, 28 xfailed (7 P0-S12), 0 deferred; exit 1 only on the mutation gate:
  `[tool.mutmut] pytest_add_cli_args_test_selection` does not select P0-S12-T03/T07 (the
  implementer adds them). A first run failed P0-S07 T01-T05, T09, T10 on `release … missing
  (STD_DATA_DIR is not set)`: this container had no releases. The test writer fetched the seven
  P0-S07 releases (3.5 MB) into the scratch folder
  `/tmp/claude-0/-home-user-standard/79c92403-b657-5220-8869-c1638c861e68/scratchpad/stddata` and
  wrote a git-ignored `.env` (mode 600, only `STD_DATA_DIR`) in the repository root; both are left
  for the lead (removing them needs a yes, B2)
- TESTS_FAIL.md written; TEST commit. Left uncommitted for the lead (a TEST commit may not change
  them): `evidence/P0-S12/{verify.json,logs/}` and the P0-S03/P0-S05 evidence the run rewrote.

Next: nothing; waiting for the lead's check and the answers below.

Open questions (owner or lead; A1: each is a reading the tests take, nothing else chosen):

1. **T01 after the gate opens.** T01 first asserts its Given (reference-data-setup.md §4.11 still
   says the QLever usage terms are UNVERIFIED), then runs `std refdata fetch --source wikidata`
   into a temporary data folder and expects a non-zero exit, "QLever terms unverified" and no file
   written. When handoff 02 records the terms, the Given fails with a message naming this
   question. The plan also does not say what the code reads to decide the gate. Options: (a) the
   plan names one machine-checkable record (e.g. a line `QLever terms: verified <date>, <URL>` in
   §4.11) and T01 is rewritten in a TEST commit when the gate opens; (b) T01 then asserts the
   fetch is not refused (it would query QLever over the network). Recommended: (a).
2. **T02 does not run the queries itself.** It checks the committed `queries/wikidata/*.rq`
   statically (one file per property, the plan's SELECT, `rdfs:label` and `skos:altLabel`), then
   reads the owner's fetched release through the locked release fixture (03 §9) and loads it.
   Running the fetch inside T02 would fail in the cloud with "QLever terms unverified", which is
   in no deferral class of 60-cloud-run.md §5 (wikidata is in "Release gated" only by the
   `release wikidata/<version> missing` message). So "the step's tests fail with that message
   until then" holds for T01 only; T03 and T04 load generated releases and must pass in the cloud.
   Options: (a) accept; (b) T02 runs the fetch (and 60 §5 gets a row). Recommended: (a).
3. **File names.** The plan names neither the `.rq` files nor the TSVs. The test finds a query's
   property by the one `wdt:P…` in its text, and expects the TSVs as `<P>.tsv` (the §4.11
   example: `… > …/P4652.tsv`). The §4.11 example selects `?escoId`; the test follows the plan
   (`?id`) and accepts no `DISTINCT` (it changes the row counts). Version: newest wikidata folder
   with a `MANIFEST.json` (as P0-S11). Confirm, or name the files.
4. **T02 counts shape.** "Row counts are stored per property in `counts`": the test accepts any
   mapping at the top of `authority_release.counts` or one level down whose keys include the 12
   property IDs, with integer values equal to the TSV data rows. Recommended: the plan names it,
   e.g. `counts.per_property = {"P4652": n, …}`.
5. **Label or alias: the TSV cannot tell.** The plan's query unions `rdfs:label` and
   `skos:altLabel` into one `?name`, so the loader cannot give a name the kind `wikidata_label`
   or `wikidata_alias`. Options: (a) each query adds `BIND("label"|"alias" AS ?src)` in its UNION
   branches (the T02 header becomes `?item ?id ?name ?lang ?src`); (b) two queries per property
   (24 files); (c) every name is `wikidata_alias` (both kinds are untrusted, #125). Recommended:
   (a). T04 asserts only that every kind is one of the two.
6. **T04 reading.** P0-S12 has no seeding, so "trusted = false after seeding" stays with P0-S13
   T08. T04 loads a generated release and asserts that every item is a concept, that each
   concept's (text, lang) names equal the item's TSV names, and that every name kind is
   `wikidata_label` or `wikidata_alias` (the trust table's untrusted kinds). Options: (a) accept;
   (b) T04 runs `std refdata seed` (fails until P0-S13, not deferrable). Recommended: (a).
7. **T03 "reported, not loaded".** The test generates a release with one row whose item IRI
   holds a malformed QID (`ItemId::PATTERN` rejects it: leading zero, letter, wrong prefix or 11
   digits) and asserts: the malformed QID appears in the load output or in
   `authority_release.counts`; no concept carries it; every concept is a generated well-formed
   item. Whether the rest of the release loads (exit 0, `active`, the row a documented exclusion)
   or the release is rejected is not asserted. Recommended: the rest loads and the row is counted
   in `counts.excluded` with the QID named; T03 then adds those asserts.
8. **How a test records `vocab.approve`.** T05-T07 need approvals in the test's own work_db. The
   test runs the owner-only `std vocab approve --file F --actor <test-owner-…> --actor-type human`
   under a pseudo-terminal (as P1-S03 T04 plans for `bindings confirm`) and types the first
   `approve vocab <token>` the command prints (02 §4: "typed exactly as the command prints it
   (e.g. `approve policy 7`)"). It then checks with its own SQL for one new `vocab.approve` event
   with `actor_type = 'human'` whose subject_id, evidence or payload contains the file's SHA-256
   hex. Options: (a) the plan names the confirmation text, e.g. `approve vocab <sha256>`
   (recommended); (b) tests insert the event with their own SQL (the plan then names
   `subject_kind`, `subject_id` and the payload key). `std vocab approve` is also missing from the
   02 §4 command table.
9. **YAML shape and the concept.** The plan lists the item fields only. The tests write a
   top-level YAML list of items, and expect: concept `external_id` = the item `id` in authority
   `std_vocab`; names exactly `(label_en, 'en', vocab_label)` and `(alias.text, alias.lang,
   vocab_alias)`; `concept_type` not asserted (`seniority`/`job_function` or one type?);
   `maps_to` left empty in generated files (no rule for a target that is not loaded). Options per
   point: (a) accept these readings; (b) the plan names them. Recommended: (a), plus the plan says
   whether a `maps_to` target must exist.
10. **G-VOCAB and the missing draft.** Neither `docs/vocab/seniority-function.yaml` nor the draft
    `docs/vocab/seniority-function-draft.md` exists; only the task prompt
    `docs/handoffs/03-seniority-function-draft.md`. The plan says "the agent of this step"
    converts the draft to YAML: with no draft, the implementer cannot. The tests: T05 and T07 use
    generated YAML only; T06 loads a generated list first and then the owner's file, failing with
    "G-VOCAB: docs/vocab/seniority-function.yaml missing" while it is absent (deferral class
    "Owner gate", by test ID). Options: (a) accept; (b) T05-T07 use the owner's file only.
    Recommended: (a); the owner runs handoff 03 before P0-S12's YAML part.
11. **T07 "rejected".** The test approves the file with the duplicate id (the approval may refuse
    it), loads it, and asserts: no `std_vocab` concept, and the load exits non-zero or leaves a
    `std_vocab` release `rejected`; then the same items without the duplicate are approved and
    load (control). Naming the duplicate id is not asserted. Recommended: the plan says "exits
    non-zero naming the duplicate id" (J11) and T07 adds it.
12. **Rules without a test.** Wikidata attributes (12 properties, 11 attribute names in the plan:
    do P4652 and P4644 both map to `esco_uri`?), the WDQS fallback, `maps_to`, the stored
    `definition`. Options: (a) add tests; (b) leave to the red team. Recommended: (a) for the
    attributes.

## Test writer (owner answers #214-#225)

Graphs (#164): codebase-memory-mcp `search_graph` ("ConceptRecord attributes excluded counts") and
`get_code_snippet` (`stage.py::build_counts`: `counts.excluded` is today an int); graphify and
graft not needed (no P0-S12 code exists). Raw files: the P0-S12 tests and helpers,
`p0_s11_refdata.py::newest_version`, `support/containers.py::release_dir`, reference-data-setup
§4.11 (now with the `?src` example and the gate-line template).

Done:

- T01 (#214): the Given is now "§4.11 has no line `QLever terms: verified <date>, <URL>`"
  (`GATE_RECORD`: that text followed by anything but the `<date>` placeholder, so the §4.11 prose
  that quotes the template does not count); on a record the Given fails saying T01 is rewritten in
  a `TEST` commit
- T02 (#215-#218): static checks add no `DISTINCT`, `?src` last in the projection, and one UNION
  branch with `rdfs:label` + `BIND("label" AS ?src)` and one with `skos:altLabel` +
  `BIND("alias" AS ?src)` (checked on the §4.11 example and four broken variants in a scratch
  script); TSV header `?item ?id ?name ?lang ?src`; `counts.per_property` must equal the TSV data
  rows per property (the any-mapping search and `int_maps` are gone)
- T03 (#220, row text unchanged): load exits 0, the release is `active`, `counts.excluded` names
  the malformed QID, and every generated item is a concept
- T04 (#218, #219): generated names carry `?src` (at most one label per language); each concept's
  (text, lang, kind) set equals its TSV names with kind `wikidata_label`/`wikidata_alias` from `?src`
- T05/T06 (#221): `approve_vocab` types exactly `approve vocab <sha256>` once printed, stops the
  command on any other printed token; `approve_or_fail` asserts the confirmation was printed
- T07 (#224): the load of the duplicate-id file exits non-zero and names the id; the
  "or a `rejected` release" alternative is gone (`releases_of` removed)
- T08 (#225, new): a generated release loads; every concept's attribute names equal
  `{ATTRIBUTES[P]}` of its properties, each with a value

- `pytest tests/contract/p0_s12 --runxfail -n 4` (seed 2424679095): 8 failed, each on the
  missing behaviour after its Given (TESTS_FAIL.md)
- this container had no `.env` and no releases: fetched the 7 P0-S07 releases and `onet/31.0`
  (P0-S08 T05 is not deferrable; 21 MB in all) into the scratch folder
  `/tmp/claude-0/-home-user-standard/f76924f8-6cab-58ae-a4b9-de46d96eea1d/scratchpad/stddata`
  and wrote a git-ignored `.env` (mode 600: STD_ADMIN/REF/WORK_URL from `.env.example`,
  STD_DATA_DIR) in the repository root; both left for the lead (removing them needs a yes, B2)
- `verify.sh --cloud --step P0-S12` at 5f45534 (seed 1497309678): guards, lint, secrets pass;
  359 passed, 39 xfailed (8 P0-S12), 5 deferred (P0-S08, esco); exit 1 only on the mutation gate
  (`[tool.mutmut]` lacks P0-S12-T03/T07). A first run at 231227c failed lint (E501 in the vocab
  docstring, fixed in 5f45534) and P0-S08 T05 (`release onet/31.0 missing`); its evidence was
  overwritten by the second run
- TESTS_FAIL.md rewritten; TEST commit. Left uncommitted for the lead: `evidence/P0-S12/
  {verify.json,logs/}` and the P0-S03/P0-S05/P0-S16 evidence the run rewrote

Next: nothing; waiting for the lead's check and questions 13-15.

Open questions (lead/owner):

13. **T08 mapping.** The plan's list has 11 names for 12 properties; the test maps both P4652 and
    P4644 to `esco_uri` (the list's only ESCO name) and the others by their §4.11 names. Values are
    not asserted (no format given: ESCO ID or URI, website IRI with or without `<>`).
14. **#225 rest.** The WDQS fallback, `maps_to` (target must exist, #222) and `definition` have no
    row in the contract table, so no test was written for them.
15. **T07 approval.** The test still does not assert the approval of the duplicate-id file (the
    plan does not say whether `std vocab approve` validates items); if the approval refused it
    and the load checked the approval first, T07 would fail on "owner approval missing".

Server run (clone ~/std-run/standard-c, `--runxfail tests/contract/p0_s12 tests/unit`, 675b4c0):
367 passed, 3 failed: T02 (`release wikidata/<date> missing`, owner's fetch), T06 (G-VOCAB file
missing; its generated-list half passes first) and one of my new unit tests (a wrong expected
order, fixed after). T01, T03, T04, T05, T07, T08, T09, T10 pass. `P0-S12` stays in
tests/pending.txt (T02, T06 blocked on the owner). `verify.sh` not run (the lead does).

## Implementer (owner #291: the vocabulary YAML, 2026-12-05)

Graphs (#164): no indexed graph project for this cwd; `AGENTS.md` refused to load (injection
guard) — the role card and this brief carried the rules. Raw files read: decision-log rows
#291/#292, `docs/vocab/seniority-function-draft.md` (approved content), handoff 03,
`p0_s12_refdata.py` (`gen_vocab`/`read_vocab`/`check_items_loaded`: the item keys are EXACTLY
`{id, kind, label_en, definition, aliases, maps_to}`, `kind` in `VOCAB_KINDS = ("seniority",
"job_function")`), `loaders/vocab.py`, `vocab.py::missing_targets` (#222) and `stage.py::classify`.

Done:

- `docs/vocab/seniority-function.yaml` (31 items): 13 `seniority` items (`sen_*`, ladder order
  intern→executive; `maps_to: []` by design, Q7 authority=none) and 18 `job_function` items
  (`fun_*`, draft order); ids/labels/definitions/English aliases are the approved draft's
  (§2/§3 tables parsed, not retyped). T06 is green: `pytest tests/contract/p0_s12 -q` →
  `1 failed, 9 passed`, the one failure is T02 `release wikidata/<date> missing`, byte-equal to
  the pre-change baseline (owner #292 "forget Wikidata"; T01 passes).
- Aliases: 139 English (31 seniority + 108 function; footnote markers and "(e.g. …)"/
  "(execution)" annotations stripped; the `"{function}"`/`"chief {x} officer"` template
  placeholders are matching rules, not aliases, so omitted; draft's duplicated "data science"
  deduped). 1214 non-English aliases harvested ONLY from the local ESCO 1.2.1 files: 45 chosen
  occupation concepts (exact EN preferredLabels inside each item's draft-mapped ISCO groups),
  their `preferredLabel` copied verbatim from `occupations_<lang>.csv` for the 27 non-English
  languages — per language 45 aliases each (ar bg cs da de el es et fi fr ga hr hu is it lt lv
  mt nl no pl pt ro sk sl sv uk) except uk=44 ("Database developer" and "Database designer"
  share one uk preferredLabel; deduped). `fun_product` (draft mapping `none`) and all seniority
  items carry no non-English alias — ESCO has no seniority or product-manager concept to copy
  from. Nothing translated, nothing invented; a label not found verbatim was omitted.
- Q5 (ISCO-08 only): the locked `std vocab load` (#222, `vocab.py::missing_targets`) rejects any
  `maps_to` target that is not a concept of an ALREADY-ACTIVE release, and T06 loads into a fresh
  stdref with no releases, so every `maps_to` list is empty; the approved group codes are kept as
  a per-item YAML comment (`isco08:25, isco08:2512, …`) for the crosswalk to be filled when an
  `isco08` release exists in stdref. Fitting the file to the schema, not the reverse.
- Q3 (employment type): the locked schema has no mechanism for a third kind — `read_vocab` and
  `loaders/vocab.py::KINDS` both hard-fail any kind outside `seniority|job_function` — so the
  `emp_*` items (full_time, part_time, contract, temporary, seasonal; internship stays the
  seniority `sen_intern` with its draft E3 note) are NOT in this file. Question 16 below.
- Guards (`scripts/guards/run_all.sh`, branch mode): 7/7 pass.

Next: lead/red team; question 16.

Open questions (lead/owner):

16. **Q3 and Q5 need a schema/plan step, not this file.** A third axis needs a third `kind`
    (locked `VOCAB_KINDS` and `KINDS`) or a second vocabulary file, and the `maps_to` crosswalk
    rows need an `isco08` release in stdref (#222 refuses unloaded targets). Until then the
    seniority/function file carries the codes in comments and no employment-type items; the
    owner's #291 answers are otherwise fully honoured.

## Test writer (#291 Q3: employment_type third axis, 2026-12-05)

Graphs (#164): no indexed codebase-memory project for this cwd (the router said so); worked from
raw files: `refdata/loaders/vocab.py`, `refdata/seed.py`, `vocab.py`, `migrations/stdref/0001_core.sql`,
`migrations/stdwork/0004_bindings_values.sql`, `review/queue.py`, the P0-S12 tests and helpers.

Done:

- T11 `test_P0_S12_T11_employment_type_items_load_as_concepts` (new file
  `test_p0_s12_employment_type.py` + fixture `fixtures/three_kind_vocab.yaml`, 7 static items:
  seniority=1, job_function=1, employment_type=5, ids `emp_*`): approve + `std vocab load` of the
  three-kind file exit 0; concepts carry (external_id, kind) and the per-kind counts; names via
  `check_items_loaded`. RED today: the load exits 1 — `item 'emp_full_time' has kind
  'employment_type', not one of ('seniority', 'job_function')`.
- T12 `test_P0_S12_T12_unknown_kind_still_refused`: `employment_types`, `Employment_type`,
  `employment type` each still refused, naming kind and item, zero concepts (closed set stays
  closed). GREEN today by design (guard regression: it must stay green after the widening).
- `tests/unit/test_refdata_seed.py::test_seed_table_covers_the_vocabulary_kinds_...`: added the
  closed-set pin `set(VOCAB_KINDS) == {seniority, job_function, employment_type}` with the
  `#291 owner 2026-12-03 Q3` comment; RED today (constant still two kinds). It is the existing
  `<= seed.SEED` invariant extended — whoever adds the kind must add the SEED row too.
- RED proof: `~/std-logs/q1-thirdaxis-red.log` (2 failed: T11 + the unit pin; T12 and the other
  5 unit tests pass). Whole dir: `~/std-logs/q1-thirdaxis-dir.log` — `2 failed, 10 passed`: the
  pre-existing T02 (`release wikidata/<date> missing`) plus T11; **T06 unchanged and green**.
  `ruff check/format`, `check_no_mocks`, `check_test_quality` pass.
- T06 status: it does NOT hardcode 31 — it reads the owner YAML with `p0_s12_refdata.read_vocab`
  and checks items dynamically. It stays green as-is; but when IMPL appends `emp_*` items to
  `docs/vocab/seniority-function.yaml`, T06 fails on the TWO-KIND reader
  `p0_s12_refdata.VOCAB_KINDS/read_vocab` until that constant is widened — a test-side change I
  cannot land in this commit, because `gen_vocab` draws from the same constant and widening it now
  turns T05-T10 red before IMPL exists.

Next: IMPL commit in this batch must widen `loaders/vocab.py::KINDS` (+ its docstring line
`kind: seniority|job_function`), add `employment_type` to `refdata/seed.py::SEED`, and land
`p0_s12_refdata.VOCAB_KINDS`/`read_vocab` widened in the same commit; then the owner-YAML append
lands the five `emp_*` items (IMPL child).

Open questions (lead):

17. **`ref.entity_type` has no `employment_type` row.** `ref.entity.entity_type` FKs it
    (0001_core.sql INSERTs the 12 plan types), and `p0_s04` T07 pins exactly those 12 rows. If the
    axis needs entities like seniority/job_function do (the SEED row I pinned implies a seed run
    would FK-fail without the row), a new stdref migration + a `p0_s04` contract-test change are
    needed — outside my allowed files, so it is the lead's call. Related surfaces the third kind
    touches but no test of mine asserts: `stdwork/0004_bindings_values.sql` entity-kind list
    (P1 bindings), `review/queue.py::VOCABULARY` (#114, P2).

## Implementer (#291 Q3: employment_type third axis, 2026-12-05)

Graphs (#164): no indexed codebase-memory project for this cwd (router said so); worked from raw
files: decision-log #291/#292, the e4d6fb7 tests + fixture, `loaders/vocab.py`, `seed.py`,
`migrations/stdref/0001_core.sql` + `migrations/stdwork/0004_bindings_values.sql`, the p0_s04 and
p0_s12 tests/helpers, the draft, and the local ESCO 1.2.1 `occupations_<lang>.csv` files.

Done:

- `loaders/vocab.py`: `KINDS = ("seniority", "job_function", "employment_type")` with the closed-set
  comment + the widened docstring line (T12 stays green: every other kind string is still refused,
  named, nothing loaded).
- `seed.py`: `SEED` row `"employment_type" -> ("employment_type", None, None)` (the e4d6fb7 unit pin).
- New migration `stdref/0011_employment_type_entity.sql`: `INSERT INTO ref.entity_type VALUES
  ('employment_type', false)` — `ref.entity.entity_type` FKs it, so a seed run of the third axis
  FK-fails without the row (writer open question 17); `uses_vectors` false like seniority/function
  (D32/#89). The applied 0001 and stdwork/0004 are untouched (sha-pinned, 0001 keeps its 12-row INSERT).
- `p0_s12_refdata.py`: `VOCAB_KINDS` widened to three kinds (`read_vocab` and `gen_vocab` draw from
  the constant) — the widening e4d6fb7's writer note said rides this commit.
- p0_s04 T07: `ENTITY_TYPES` gains the one line `"employment_type": False` citing
  `#291 owner 2026-12-03 Q3` (12 -> 13); everything else in the file is byte-identical.
- `docs/vocab/seniority-function.yaml`: the five approved items appended in the existing 31-item
  shape (`emp_full_time`, `emp_part_time`, `emp_contract`, `emp_temporary`, `emp_seasonal`; kind
  `employment_type`; `maps_to: []` everywhere; `# authority: none (Q7, honesty rule)` per item;
  header note rewritten). Alias stats: 5 English aliases — exactly the draft's one wording per
  type (S6/Q3/E3: full-time/part-time/contract/temporary/seasonal, verbatim, nothing invented;
  "employment type" is the axis name, not an alias; internship stays the seniority `sen_intern`
  per E3) — and 0 non-English aliases: all 28 local ESCO 1.2.1 `occupations_<lang>.csv` files were
  scanned (preferredLabel + altLabels + hiddenLabels, exact match, 8 employment-type wordings):
  0 hits, so no non-English alias exists to copy. Item count 31 -> 36. The five definitions mirror
  e4d6fb7's fixture wording (the draft carries none for this axis).
- Runs (file-scoped, one at a time, `PYTEST_XDIST_AUTO_NUM_WORKERS=1`, logs `~/std-logs/q3-emp-*`):
  `tests/contract/p0_s12 -q` → `1 failed, 11 passed` — the only failure is the pre-existing T02
  `release wikidata/<date> missing` (parked, #292), its failure text byte-equal to the e4d6fb7
  baseline (checked programmatically); `tests/contract/p0_s04 -q` → 8 passed; `tests/unit/
  test_refdata_seed.py -q` → 6 passed (green untouched, the pin e4d6fb7 widened).
  `ruff check`+`ruff format --check` and `mypy --strict src/` pass; all `std-test-*` containers and
  volumes from my runs purged (0 left).
- Forced beyond the listed surfaces (NOT done — both fixes are outside my allowed files, A1): the
  new stdref row turns the LOCKED p1_s01 T04 red, proven: `test_p1_s01_schema.py:176` fails
  `assert 13 == 12` (`~/std-logs/q3-emp-p1s01-t04-red.log`). A complete fix needs (a) a TEST commit
  re-pinning p1_s01 T04's two `== 12` to 13, and (b) a new stdwork migration seeding the
  `work.match_policy_version` row for employment_type with its system `policy.change` event (the
  stdwork/0004 pattern); `tests/unit/test_match_policy_view.py:32` pins that row count at 12 and
  (b) forces it to 13 too. Question 18 below.
- Surfaces the writer listed that no red test forces (untouched): the `stdwork/0004` VALUES seed
  (applied, sha-pinned — widening it is a NEW stdwork migration, see (b) above) and
  `review/queue.py::VOCABULARY` (the #114 review queue surfaces seniority/function only; the p2_s07
  tests do not demand a third entry).

Next: lead — the p1_s01 T04 TEST commit and the stdwork policy-seed decision (question 18).

Open questions (lead/owner):

18. **employment_type match policy + p1_s01 T04.** #291 Q3's stdref row makes the locked
    p1_s01 T04 (`assert len(types) == 12`, `len(rows) == 12`, set-equality vs `work.match_policy`)
    red; the IMPL child may not edit p1_s01 or add a stdwork migration. Lead: TEST commit 12 -> 13
    + one stdwork migration seeding the policy row/event as stdwork/0004 does (and the 12-pin in
    `tests/unit/test_match_policy_view.py`), or hold the stdref row back — the third axis then
    cannot seed entities (question 17).


## Mutation gate rerun 2026-12-05 (RT-ALL-02-style refresh): BLOCKED, environment

Gate runs for this step (`scripts/mutation_gate.py --step P0-S12`, sequential, gate lock respected):

- Deep profile (the RT-ALL-02 mechanism is `pytest_add_cli_args = ["--hypothesis-profile=deep"]` in
  `[tool.mutmut]`, applied temporarily and reverted; there is no env-based selection — the gate
  deliberately strips `PYTEST_*`, P0-S01 harness): three attempts, each killed by the gate's own
  300 s no-progress rule inside `mutmut run`'s `Running stats`. Cause: the `std-test-*` volumes were
  purged after earlier steps and today's migrations (stdref 0011, stdwork 0020) changed
  `refdb_cache_key`, so the `refdb_loaded` fixture reloaded every active release — 38 min of silent
  `std refdata load` (warm probe afterwards: `1 passed in 2296 s`, `~/std-logs/q5-refdb-warm.log`).
  After that the volume is loaded and reusable.
- `ci` profile (pyproject as committed): stats reached `107 passed, 1 error in 67.37s` — error at
  setup of `tests/contract/p1_s07/test_p1_s07_recovery.py::test_P1_S07_T03_1201_values_make_exactly_3_http_calls`:
  `normalization-libpostal:latest: config digest missing is not 673d476e6c91: image changed, ask
  owner (#104)`. The owner-local, never-pull libpostal image (#104) is absent from this machine's
  docker store (last complete stats: `~/std-logs/impl-p3s07-gate.log`, 2026-12-03). `mutmut run`
  exits 1, stats never completes, so no verdict for `wikidata.py`/`vocab.py` can be produced here.
  `evidence/P0-S12/mutation.json` was NOT rewritten (a failed run writes nothing); the previous
  evidence stands.

Owner items: restore the #104 libpostal image; after that, keep the loaded
`std-test-refdb-<key>` volume in place (or pre-warm it) before any gate run — purging it makes the
stats phase exceed the 300 s stall rule again. Logs: `~/std-logs/q5-gate-P0-S12*.log`,
`~/std-logs/q5-sel-diag.log`.


## Mutation gate rerun 2026-12-07 (deep profile; remote libpostal #296): BLOCKED, harness — shared stats selection fails under deep

libpostal REMOTE (#296) and the warm `std-test-refdb-357229ba` volume cleared both Dec blockers
(reuse probe `1 passed in 1.53 s`, `~/std-logs/q7-refdb-warm.log`). One gate run with the deep profile
(RT-ALL-02 `pytest_add_cli_args`, applied temporarily, reverted, never committed),
`~/std-logs/q7-gate-P0-S12.log`: killed by the 300 s no-progress rule inside `Running stats` before
any verdict for `refdata/loaders/wikidata.py` (run aborts at the first module).

Root cause is the shared `[tool.mutmut] pytest_add_cli_args_test_selection`, not this step: under deep,
stats sits in `tests/contract/p0_s16/test_p0_s16_profile.py::test_P0_S16_T06_json_array_and_delimiter_shares`
(inner Hypothesis function running DB-backed `std profile run` per example, 5000 examples) and fails
the 300 s rule; outside the gate the same selection hard-fails the same test with DeadlineExceeded
(`1 failed, 713 passed in 495 s`, `~/std-logs/q7-sel-deep-diag.log`). Full analysis and owner items:
`evidence/P0-S04/progress.md`, section "Mutation gate rerun 2026-12-07"; stacks in
`~/std-logs/q7-pyspy-T06-evidence.txt`.

`evidence/P0-S12/mutation.json` was never written by a completed run (a failed run writes nothing);
no verdict for wikidata/vocab is producible on the current harness until the owner items land.


## Mutation gate rerun 2026-12-07 (deep profile; T06 pin ca3eb7f): GATE RAN — PASS

The T06 root cause above is fixed (inner `@given` pinned to `@settings(max_examples=200,
deadline=None)`, ci-equivalent; lead decision 2026-12-07, TEST commit ca3eb7f). Deep injected as
the RT-ALL-02 `pytest_add_cli_args = ["--hypothesis-profile=deep"]` (temporary, reverted, never
committed); `std-test-refdb-357229ba` warm. Full log `~/std-logs/q8-gate-P0-S12.log` (~11 min).
First completed run of this step — `mutation.json` now written.

Both modules are non-core (threshold 0.75): `wikidata.py` kill_rate **0.771 PASS** (138 killed,
41 survived); `vocab.py` **0.845 PASS** (164 killed, 30 survived). Gate verdict OK; no core
survivors, so no SURVIVORS.md required. `TESTS_FAIL.md` untouched (pre-impl RED record). Stats'
evidence sql side effects reverted before commit; no orphan mutmut children (swept).


## Red team round 1 (2026-12-07, head a90d732)

Graphs (#164): no indexed codebase-memory project for this cwd (the router said so); worked from
raw files: the two loaders, `vocab.py`, the three p0_s12 test files, `p0_s12_refdata.py`,
`MUTATE.txt`, the fixture, the locked `check_cloud_deferred.py`.

Done:

- step suite re-run in place (`1 failed, 11 passed`, T02 = parked owner release) and from a clean
  clone with `uv sync --frozen` (`1 failed, 11 passed`) — equals the implementer's counts; T02's
  deferral proved by the locked guard's own `classify` (`Release gated`)
- RT-ALL-02 claim chain checked (not re-run): `mutation.json` == progress.md == the 2026-12-07
  `q8-gate-P0-S12.log` tail; loaders byte-unchanged since `2aeeae0`, the state the gate covered;
  `MUTATE.txt` == the pyproject selection lines; full deep-gate and full `verify.sh` re-runs are
  `DEFERRED (local)` (hours; sibling suites on this box after the OOM reboot)
- 5 own probes (parse-level, no repo edits): `redteam/probe1_w3c_tsv_escapes.py`,
  `redteam/probe2_vocab_yaml_shapes.py` — **3 FAIL, 2 PASS**: W3C TSV “backslash-u”/“backslash-U” escapes are
  corrupted to literal `uXXXX` text (silent name corruption once the QLever fetch runs);
  duplicate YAML mapping keys silently drop items; falsy non-list `aliases` load as empty.
  QID boundaries and the exclusion accounting held exactly
- all claims of the recent progress.md sections confirmed by own parses and runs (owner YAML
  36 items 13/18/5, stdref/0011, seed row, p1_s01 13-pin closed by lead `d681de4`); RT-ALL-04/05/06
  clean; no test weakening found
- REDTEAM.md written (9 PASS, 3 FAIL, 0 LIMIT, 0 OWNER, 2 DEFERRED); raw outputs in
  `redteam/raw_*.txt`; `verify.json` staleness noted (finding 4, same class as P0-S16 F2)

Next: lead triage of findings 1-3 (all small, in `wikidata.py::term` and `vocab.py::pairs`);
finding 1 must land before the P0-S17 QLever fetch.

## Implementer — red team round-1 fixes (2026-12-07, head e962c0c)

Findings 1-3 fixed via PROCESS-1 (tests first, RED shown, then impl). Graphs not used (#164): no
indexed graph project for this cwd; the two loaders and the new test file were read directly.

- TEST `7d30d41` (before any src change): `tests/contract/p0_s12/test_p0_s12_redteam1.py`, 15 tests
  calling `parse()` directly (the probes' pure shape, no containers). RED: `8 failed, 7 passed`
  (`~/std-logs/s12-rt1-red.log`; the failure set is exactly F1 + F2 + the falsy class of F3 —
  `aliases/maps_to: 0`, `""`, `{}` loaded silently; the wrong-typed non-falsy values
  `5 hello true` were already rejected).
- F1 `wikidata.py::decode_escapes` (was `re.sub(r"\\(.)", …)` dropping the backslash of every
  unknown escape): the Turtle escape set the cited W3C TSV §4.1.2 binds is now decoded —
  `\t \n \r \b \f \" \' \\` plus `\uXXXX`/`\UXXXXXXXX` — and anything outside it keeps its
  backslash verbatim (no silent corruption; also `\uD800`-class and >U+10FFFF code points, which
  name no character). The plan text is silent on these inputs (checked 10-phase-0.md P0-S12 and
  reference-data-setup §4.11): keep-the-backslash is the documented choice, in the function's
  docstring. Re-run of `redteam/probe1_w3c_tsv_escapes.py`: escapes decode (`café`,
  `😀 emoji`, tab, newline, quote; `"a\xb"` stays `a\xb`). The probe's own café line still
  prints FAIL from its bug, not the loader: its `row()` hard-codes `?lang='"en"'` while its
  assertion filters `l == "fr"` — its raw round-1 output shows the same (`cafu00e9` stored under
  `'en'`); the contract test pins the decode with a correct `?lang` column.
- F2 `vocab.py::UniqueKeySafeLoader` (a `yaml.SafeLoader` whose `construct_mapping` refuses a
  duplicate key) + `parse` uses `yaml.load(..., Loader=UniqueKeySafeLoader)` and turns
  `DuplicateMappingKey` into the coded `LoaderError` naming the key (`vocabulary.yaml has a
  mapping with the duplicate key 'id'; …`). Item-level `id` duplication (T07) is unchanged.
- F3 `vocab.py::pairs`: `item.get(key) or []` replaced by an explicit type check — missing/null
  means no entries, any other non-list is the coded schema error naming item and key (finding 3's
  suggested `is list or None` rule).
- GREEN: new file `15 passed` (`~/std-logs/s12-rt1-green-new.log`); step suite
  `1 failed, 26 passed` (`~/std-logs/s12-rt1-green-suite.log` — the one failure is T02
  `release wikidata/<date> missing`, the parked owner release, unchanged);
  `tests/unit/test_refdata_wikidata_vocab.py test_refdata_stage.py` `48 passed`,
  `tests/unit/test_refdata_loaders.py test_refdata_seed.py` `47 passed`
  (`s12-rt1-green-unit.log`, `-unit2.log`). Probe 2 re-run: duplicate keys and falsy aliases
  rejected naming the key, `aliases: null` still loads.
- Open questions: none new. The mutation gate was NOT re-run (hours; OOM-box rule — the lead's
  2026-12-07 gate covers the old bytes; these changes add kill surface, they do not remove
  tests; the new file is not in the MUTATE/pyproject selection, a lead decision).

## Mutation gate rerun 2026-12-08 (deep profile; post red-team fixes d449b34 + redteam1 selection): GATE OK

The a90d732-era verdict (526d47a: wikidata 0.771, vocab 0.845) was stale: it predates the
red-team fixes to both loaders (decode_escapes, UniqueKeySafeLoader duplicate-key rejection,
pairs() type check) and did not include `tests/contract/p0_s12/test_p0_s12_redteam1.py`.

- Selection first (zero new tests): the 5 redteam1 node ids (15 tests, `15 passed in 0.21 s`)
  added to `[tool.mutmut] pytest_add_cli_args_test_selection` at 87ee107.
- Deep profile applied as the RT-ALL-02 `pytest_add_cli_args = ["--hypothesis-profile=deep"]`
  (temporary, reverted after, never committed). `std-test-refdb-357229ba` reused warm
  (`test_P1_S05_T09` `1 passed in 6.25 s`), remote libpostal via `.env` (#296, untouched).
- Two attempts blocked by my own wrapper env, not the repo: exporting `.env` into the process
  puts Settings keys (`STD_DATA_DIR`, `STD_LIBPOSTAL_URL`, …) in the pytest process, which
  `test_P0_S01_T02` refuses in-process. The harness reads `.env` itself — the gate must run
  with a clean environment. Third attempt blocked at the fixture's own G2 rule: `refdb_loaded`
  needs 3x the release folder (8.0 GB) free on the docker root and `/home` had 7.9-8.0 G.
  Recovered by `uv cache clean` (2.2 GiB of regenerable download cache; no docker
  volumes/images, nothing under `~/std-data` touched) -> 10.6 G free; volume never purged.
- Full log `~/std-logs/q5-gate-P0-S12-20261208.log` (~25 min for the completed run). Both
  modules non-core, threshold 0.75: `loaders/wikidata.py` kill_rate **0.787 PASS**
  (155 killed, 42 survived; was 0.771); `loaders.vocab` `loaders/vocab.py` **0.835 PASS**
  (182 killed, 36 survived; was 0.845 — the red-team fixes add mutant surface, e.g.
  `x_decode_escapes` and the loader classes). `unreached_tests` empty. redteam1 killed 24 of
  the 30 old vocab survivors and 3 old wikidata survivors (`x_term__mutmut_27/28/29`); the
  remaining numbers shifted because `x_parse` bodies changed.
- All 78 survivors named in `SURVIVORS.md` with draft reasons; one possible genuine gap
  flagged there (vocab `x_parse__mutmut_22`, top-level items gate `or`->`and`).
- Side effects of stats on `evidence/P0-S05/sql/*.txt` reverted (`git checkout --`), not
  committed. No test was edited for the gate.
