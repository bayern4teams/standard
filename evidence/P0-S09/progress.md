# P0-S09 progress

## Test writer

Graphs (#164): graphify queried ("gleif ror legal_form loader"): it holds the plan documents only,
no P0-S09 symbols; graft's index has one card, no loader symbols; codebase-memory-mcp not needed.
Raw files read: the P0-S07 and P0-S08 contract tests and helpers (reused), `tests/support/*`, the
`gleif`, `gleif_elf` and `ror` entries of `src/standard/refdata/sources.py`, `gleif_latest` in
`fetch.py`, `stdref/0001_core.sql`, `scripts/mutation_gate.py` (MUTATE.txt rules).

Releases (2026-10-28, `std refdata fetch` into a scratch `STD_DATA_DIR` outside the repository,
named by the git-ignored `.env`): `gleif/2026-10-27 16:00:00`, `gleif_elf/1.6`, `psl/2026-10-28`
and the P0-S07/P0-S08 releases. `ror/2.14` is missing: GitHub answered HTTP 403 through the cloud
proxy (not worked around, B7); the ROR parts fail with `release ror/2.14 missing` (deferred class).
The failed ROR fetch left an empty `releases/ror/2.14/` folder, which `release_dir` accepts as a
release; the two empty scratch folders were removed (`rmdir`), so the missing release is reported
by the locked fixture. A note for the lead: P0-S06 `fetch` leaves an empty version folder behind
when a download fails (not checked whether a test covers it).

Done:

- releases fetched; GLEIF headers, rr relationship types and the ELF header inspected with a
  scratch script (counts only)
- `tests/contract/p0_s09/p0_s09_refdata.py` (GLEIF zip, ELF and ROR readers, SQL), reusing the
  P0-S07 helpers (`fresh_stdref`, `load`, `load_first`, `release_row`)
- `test_p0_s09_organizations.py` T01-T05; `MUTATE.txt` (no module, no M test, question 1);
  `P0-S09` in pending.txt (WIP 808e65c)
- first run, `pytest tests/contract/p0_s09 --runxfail -n 4`: 5 failed; T01 on the empty ROR
  folder (fixed as above), T02, T03 on `no loader for gleif`, T05 on `no loader for gleif_elf`,
  T04 on `/usr/bin/time (GNU time) is not installed` (question 3)

- `bash scripts/verify.sh --cloud --step P0-S09` at 808e65c (after `git fetch origin main`; the
  file is not executable in git, so it runs through `bash`): exit 0; 343 passed, 12 xfailed
  (7 P0-S08, 5 P0-S09), 0 deferred, guards pass, mutation gate "no modules"
- T02 strengthened afterwards (the subsidiary's legal name, from the file, as a `gleif_legal`
  name); re-run with `--runxfail`: 5 failed for the reasons in TESTS_FAIL.md
- TESTS_FAIL.md written; TEST commit. Left uncommitted for the lead (a TEST commit may not
  change them, 60-cloud-run.md §4): `evidence/P0-S09/{verify.json,mutation.json,logs/,
  t01_formats.json}` and the P0-S03/P0-S05 SQL evidence the run rewrote.

Next: nothing; waiting for the lead's check and the answers below.

Open questions (owner or lead; A1, nothing chosen silently):

1. **No M test.** The table marks no test M, and 03 §6 fails a `MUTATE.txt` that lists modules
   but no M test. `MUTATE.txt` lists neither, so the gate passes with "no modules", and the three
   loaders are not mutation-tested. Options: (a) keep it so; (b) the plan adds a generated-release
   M test (e.g. a small GLEIF zip with the status and `gleif_<type>` rules) and the loaders are
   listed; (c) list the loaders now (the gate then fails until (b)). Recommendation: (b).
2. **T01 reads only files** (as P0-S08 question 5). With ROR present it passes before any loader
   exists, which strict xfail turns into a failure (03 §2). In the cloud it fails on
   `release ror/2.14 missing` either way. Options and recommendation as P0-S08 question 5:
   (a) T01 also loads and checks a rule-derived outcome; (b) the owner exempts it. Written as (b),
   the table's literal text; the P0-S08 answer should apply here too.
3. **T04 needs `/usr/bin/time`, which the cloud machine lacks.** T04 then fails for the
   environment, not the missing behaviour (L3), and not in a deferral class of 60-cloud-run.md
   §5, so the step cannot be cloud-accepted. Options: (a) the owner adds GNU `time` to
   `scripts/cloud_setup.sh` (B10; no role on the branch may change it); (b) the plan lets the test
   measure with `resource.getrusage(RUSAGE_CHILDREN).ru_maxrss` around the subprocess (the same
   kernel number GNU time prints); (c) a deferral row for P0-S09-T04. Recommendation: (a).
4. **"2 GB"** is read as 2,000,000,000 bytes (stricter than 2 GiB); GNU time prints KiB, so the
   test compares `kbytes * 1024`. Confirm.
5. **ROR zip layout not checked** (the download is blocked here). The reader takes the one `.json`
   member whose name lacks `schema_v1`; anything else fails naming the members.
6. **GLEIF version folder.** The version is `publish_date` (with a space and colons), so the
   tests use the newest folder under `releases/gleif/` with a `MANIFEST.json`.
7. **rr columns.** The plan names none. T01 asserts the file's `Relationship.RelationshipType`,
   `Relationship.StartNode.NodeID`, `Relationship.EndNode.NodeID` and that
   `IS_DIRECTLY_CONSOLIDATED_BY` occurs (6 types in the 2026-10-27 file, in the evidence). For the
   implementer, no test asserts it: "other types are stored in attributes only" does not say
   which attribute key holds them.
8. **T05** asserts the load exits 0 and the row count; the plan does not say which status the
   `gleif_elf` release ends in, so none is asserted.
9. **Load cost.** T02, T03 and T04 each run a full GLEIF load (3,474,941 records) into their own
   fresh stdref; under `-n auto` they may run at the same time in refdb's 4 GB container (not
   measured). The ROR loader also needs the `psl` release in `STD_DATA_DIR` (offline tldextract,
   02 §1.1); the scratch data dir has it.
