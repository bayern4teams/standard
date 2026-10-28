# P0-S11 progress

## Test writer

Graphs (#164): graphify queried ("registered_domain tldextract psl norm"): it holds the plan
documents only (P0-S11, P0-S03 and reference-data-setup §4.9/§4.10 nodes), no loader or
`registered_domain` symbols; graft and codebase-memory-mcp not needed (no P0-S11 code exists yet).
Raw files read: the P0-S06, P0-S07 and P0-S10 contract tests and helpers (P0-S07 helpers reused),
`tests/support/*`, the `cpe`, `linguist`, `iso639_3`, `psl` entries of
`src/standard/refdata/sources.py`, `stage.py` (`ConceptRecord`, `LOADER_MODULES`, `KNOWN_KINDS`),
`norm.py`, `config.py`.

Releases (2026-10-28, `std refdata fetch` into a scratch `STD_DATA_DIR` outside the repository,
named by the git-ignored `.env`, mode 600): `cpe/2026-10-28` (84,656,397 bytes), `linguist/2026-10-28`,
`iso639_3/2026-07-22`, `psl/2026-10-28`; all four answered HTTP 200 from the cloud. Also fetched
for the accepted and pending steps' tests: isco08, onet, isic5, isic4, naics2022, cip2020,
iscedf2013, isced2011, gleif, gleif_elf, geonames (`soc_isco` is a manual download; `esco` and
`ror` are not fetched: deferred class "release gated").

File facts (the test writer's scratch counts, no values; B6):

- CPE: 18 JSON chunks, 1,864,201 CPE names, every one with `cpeName`, `titles`, `deprecated`
  (bool); 102,206 with `deprecatedBy` (list). Every name is a CPE 2.3 formatted string of 13
  fields when split at unquoted colons (NISTIR 7695 §6.2); 5,097 names hold a quoted colon `\:`,
  so a plain `split(":")` gives a wrong count (153,204 instead of 153,260 pairs). 153,260 distinct
  vendor:product pairs, the same with or without the quoting backslashes; 3,045 pairs have only
  deprecated names, 1,263 some. 2 names have vendor or product `-` (NA).
- linguist: 836 top-level keys (562 programming, 185 data, 71 markup, 18 prose); 258 have
  `aliases`, 435 aliases in all, no repeated alias within a language; Python lists `python3`.
- ISO 639-3: header `Id Part2b Part2t Part1 Scope Language_Type Ref_Name Comment`, 7,927 rows,
  all with 8 fields, distinct Ids; no code of one row equals a code of another; `deu` row is
  Ref_Name German, codes ger/deu/de.
- PSL: `// ===BEGIN ICANN DOMAINS===` present; `co.uk` and `uk` are ICANN rules.

Done:

- releases fetched and inspected (counts above)
- `tests/contract/p0_s11/p0_s11_refdata.py` (CPE tar/JSON reader with the formatted-string split,
  linguist YAML, ISO 639-3 tab reader, SQL), reusing the P0-S07 helpers (`fresh_stdref`,
  `load_first`, `records`, `names`)
- `test_p0_s11_loaders.py` T01-T03, `test_p0_s11_domain.py` T04; `MUTATE.txt` (norm.py, T04);
  `P0-S11` in pending.txt
- `pytest tests/contract/p0_s11 --runxfail -n 4`: 4 failed, T01-T03 on `no loader for <source>`
  after their file oracles passed, T04 on `standard.norm has no registered_domain(url)`
- T04's container part checked on its own with a scratch script (the test's `_run_offline`):
  the pinned `src_pg` image with `network_mode=none` runs the venv's interpreter, prints
  `NETWORK=none (gaierror)` and fails on `cannot import name 'registered_domain'`
- a never-started container `e529c41fb11f` (label `std.test=1`) is left from a first harness try
  whose tmpfs option was wrong; not removed (B2), the lead may remove it
  (`docker rm e529c41fb11f`)

- `bash scripts/verify.sh --cloud --step P0-S11` at f8e5b49: guards pass, 343 passed,
  21 xfailed (4 of them P0-S11), 0 deferred; exit 1 only on the mutation gate: `[tool.mutmut]
  pytest_add_cli_args_test_selection` in `pyproject.toml` does not select P0-S11-T04. The
  implementer adds it (a TEST commit may not change `pyproject.toml`, 60-cloud-run.md §4).
- TESTS_FAIL.md written; TEST commit. Left uncommitted for the lead (a TEST commit may not change
  them): `evidence/P0-S11/{verify.json,logs/,t01_cpe_file_counts.json,t02_linguist_file_counts.json,
  t03_iso639_file_counts.json}` and the P0-S03/P0-S05/P0-S10 evidence the run rewrote.

Next: nothing; waiting for the lead's check and the answers below.

Open questions (owner or lead; A1, nothing chosen silently):

1. **T04, how `registered_domain(url)` finds the PSL file.** The plan gives one argument and says
   the PSL file comes from `releases/psl/<version>/` (02 §1.1). The test writes a `.env` with only
   `STD_DATA_DIR` and calls the function from that folder (the app reads `.env` from its working
   directory, 02 §3.1), in the test process and in the container. Which version it picks is not
   said; the test's data folder holds whatever psl versions the owner fetched (the answer is the
   same for any recent list). Lead: confirm the `.env` reading, and the version rule for the
   implementer (recommended: the newest psl folder with a `MANIFEST.json`; the alternative, the
   `active` psl release in stdref, needs the database and so does not run under `--network none`
   without one).
2. **T04, "runs std in a container".** No pinned image of 02 §1.2 has Python (as P0-S06
   question 3). The test starts the pinned `src_pg` image with `network_mode="none"`, label
   `std.test=1`, a memory limit, `cap_drop=ALL`, the test's uid, and bind-mounts read-only the
   interpreter's `sys.base_prefix` (in the cloud that is the host's `/usr`), the venv, the
   repository, the data folder and the `.env` folder; a tmpfs is the only writable folder. It runs
   `python -c` with `from standard.norm import registered_domain` (no `std` subcommand calls it).
   It cannot use the locked `_start` helper, which publishes a port (Docker rejects ports with
   `--network none`). Confirm.
3. **T04 does not prove the release's PSL file is used.** tldextract's bundled snapshot is also
   offline and also gives `example.co.uk`. A test with a generated PSL release (for example one
   without `co.uk`, expecting `co.uk`) would prove it; the table does not ask for it. Add it?
4. **Rules without a test.** The table does not test: the CPE derived names and their kinds, the
   CPE `vendor`/`product` attributes, the CPE "deprecated only if all names are deprecated" status
   (3,045 such pairs in this file), the linguist `type` attribute, the ISO 639-3 retirements and
   name index (neither file is in the registry, so handoff 02 has not delivered them), the PSL load
   (`// ===BEGIN ICANN DOMAINS===` check and counts). Add tests for them, or leave them to the red
   team?
5. **T01 pair identity.** The test counts distinct (vendor, product) after removing the quoting
   backslashes of the formatted string (NISTIR 7695 unbinding); in this file the count is the same
   with or without them (153,260). Two names have `-` (NA) as vendor or product; they count as
   pairs like any other. Confirm.
6. **T03 deu codes.** `deu` is both `Id` and `Part2t`; the test compares the set of `iso639_code`
   texts ({ger, deu, de}), so it does not say whether the loader stores `deu` once or twice.
   Confirm sets (recommended) or name the multiplicity.
7. **T02 concept identity.** The plan does not name the linguist `external_id` (the key or
   `language_id`); the test finds concepts by their one `linguist_name`, so either works.
   Likewise T03 finds the deu concept by its `iso639_code` `deu`, not by `external_id`.
8. **No M test for the loaders** (as P0-S09 question 7 and P0-S10 question 8): `MUTATE.txt` lists
   only `norm.py` with T04, so the four loaders are not mutation-tested.
