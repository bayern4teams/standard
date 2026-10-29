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

Next (first round): done; questions 1-8 were answered by #205, #211-#213.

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

### Follow-up: owner answers #205, #211-#213 (2026-10-28)

Graphs (#164): graphify queried ("ConceptRecord stage loader counts release status attributes"):
plan nodes only (the ConceptRecord and P0-S07 nodes), no code symbols; raw files read:
`refdata/stage.py` (`build_counts`, `load`, `run`), `config.py` (`Settings`), `sources.py`, the
P0-S07 helpers and P0-S10 T06 as the pattern. graft and codebase-memory-mcp not needed.

Releases re-fetched in this container (`std refdata fetch`, scratch `STD_DATA_DIR` named by the
git-ignored `.env`): `cpe/2026-10-28`, `linguist/2026-10-28`, `iso639_3/2026-07-22`,
`psl/2026-10-28`, all HTTP 200.

Done:

- T01: only a comment citing #213 (the test already counted pairs after unescaping, `-` counted).
  T02, T03 unchanged (#213: sets, concepts found by name).
- T04 (#211): the `.env` is now the repository's `.env.example` with STD_DATA_DIR set (a `.env`
  with only STD_DATA_DIR fails the app's `Settings`, which require the three database URLs; the
  test must not force the implementer to bypass `Settings`). The PSL folder is the newest with a
  `MANIFEST.json` (unchanged rule, now cited). Container part unchanged.
- T05 (new): generated PSL releases; a child process of the test's interpreter with the settings
  keys removed (`child_env`) calls `registered_domain` from the `.env` folder. Case 1: one release
  without `co.uk` -> `co.uk`. Case 2: older release without `co.uk`, newest with `MANIFEST.json`
  with `co.uk`, newer folder without `MANIFEST.json` without `co.uk` -> `example.co.uk` (#211).
- T06 (new, M): generated `cpe`, `linguist`, `psl` releases (`p0_s11_refdata.write_*`), loaded into
  a fresh stdref: CPE pairs (by the `vendor`/`product` attributes), derived names and kinds,
  status; linguist `type`; PSL without the ICANN marker -> non-zero exit and `rejected`, the valid
  one -> active, 0 concepts, non-empty `counts`.
- `MUTATE.txt`: modules `norm.py`, `refdata/loaders/{cpe,linguist,psl}.py`; tests T04, T06.
  `iso639_3.py` not listed (no M test runs it, #212).
- Generators checked in scratch on 30 seeds (pairs read back with the test's own CPE reader;
  YAML types; a PSL file with/without `co.uk` gives the expected answer through tldextract with a
  `file://` list) — a check of the test data only, not an expected value.

- `pytest tests/contract/p0_s11 --runxfail -n 3`: 6 failed, each on the missing behaviour
  (T01-T03, T06 `no loader for <source>`; T04, T05 `standard.norm has no registered_domain`).
  T04's container part run on its own with the new `.env`: `NETWORK=none (gaierror)`, then
  `ImportError: cannot import name 'registered_domain'`.
- `bash scripts/verify.sh --cloud --step P0-S11` (seed 3031759300, after fetching the P0-S07/S08
  releases too): guards pass; `359 passed, 38 xfailed` (6 of them P0-S11), 5 P0-S08 tests
  deferred (release gated: esco), `check_contract_ran: OK`; exit 1 only on the mutation gate:
  `[tool.mutmut] pytest_add_cli_args_test_selection` does not select P0-S11-T04, P0-S11-T06. The
  implementer adds them (a TEST commit may not change `pyproject.toml`).
- TESTS_FAIL.md rewritten; TEST commit. Left uncommitted (a TEST commit may not change them):
  `evidence/P0-S11/{verify.json,logs/,t01_cpe_file_counts.json}` and the P0-S03, P0-S05, P0-S16
  evidence the verify runs rewrote.

Next: nothing; waiting for the lead's check and the answers to questions 9-13 below.

Open questions (owner; nothing chosen silently, A1):

9. **T06 PSL counts.** "records the counts" names no keys. The test asserts only that
   `authority_release.counts` is a non-empty object (true for every load today). Options: (a)
   `counts.icann_rules` and `counts.private_rules` = rule lines per section (recommended; the test
   already computes them, `psl_text`); (b) one `counts.rules`; (c) leave as is.
10. **T06 CPE derived titles.** Asserted as a set of distinct (text, kind) per concept: equal titles
    of several CPE names give one name. Whether duplicates are kept (as GeoNames, #208) is not
    stated. The generated titles put the version as the last whitespace-separated token, so
    "token removed" and "substring removed, then trimmed" agree; titles like
    `... (v.5 client)` in the real feed are not tested. Confirm sets and the token reading.
11. **T06 CPE quoting.** Generated vendors and products are plain ASCII words. For a quoted
    formatted-string value (`micro\$oft`) the plan does not say whether `vendor`, `product` and
    `cpe_derived_key` hold the unescaped value (as T01's pair identity, #213). Recommended:
    unescaped; then T06 adds a quoted case.
12. **T06 CPE titles of deprecated names and `ja` titles.** The test derives titles from every
    title of every CPE name (deprecated names and Japanese titles included), the literal reading
    of "from titles". Confirm.
13. **T05 and caching.** The function must follow the `.env` of the process that calls it; T05
    runs each case in its own process, so a per-process cache is allowed. T04 runs in the test
    process (M test), so a cache keyed by nothing would only matter there if another test in the
    same worker used another data folder (none does today).

## Implementer

Graphs (#164): not used. The test writer found graphify holds the plan documents only (no loader
symbols), and no P0-S11 code existed; raw files read: `refdata/stage.py`, `loaders/__init__.py`,
`loaders/{cip,iscedf}.py` (pattern), `norm.py`, `config.py`, `fetch.py`, tldextract 5.4.0 source.

Open questions Q9-Q13 of the test writer have no explicit answer row in the decision log (#205,
#211-#213 answer Q1-Q8). Built the test writer's recommendation for each and flagged it in the
report: PSL counts `icann_rules` and `private_rules`; CPE titles as sets; unescaped vendor,
product and key; titles of every CPE name; `registered_domain` cached by the PSL file path.

Done:

- `loaders/{cpe,linguist,iso639_3,psl}.py`, `norm.registered_domain`, `stage.py` (`LOADER_MODULES`
  entries, `Parsed.counts` merged into `authority_release.counts`), `[tool.mutmut]` T04 and T06,
  mypy override for `yaml`
- `pytest tests/contract/p0_s11 --runxfail -n 3`: 6 passed (112 s)

Next: unit tests for the helpers, `verify.sh --cloud --step P0-S11` once, remove the pending line.

Resumed after the container restart (2026-10-29): `.env` and the releases fetched again into a scratchpad
`STD_DATA_DIR` (cpe, linguist, iso639_3, psl, the S07 set, onet, gleif, gleif_elf, geonames). Graphs
(#164): not used (the code is mine and committed; nothing to look up).

- `pytest tests/contract/p0_s11 tests/unit -n 3`: 328 passed (137 s).
- First `verify.sh --cloud --step P0-S11` in the shared checkout: exit 1, not usable. Causes outside
  P0-S11: P0-S10 is still in `tests/pending.txt` while its loader exists (T01/T06 `XPASS(strict)`,
  and T06 sits in `[tool.mutmut]`, so the mutation stats run fails: "failed to collect stats");
  the P0-S10 tests then ran a 13.5M-row GeoNames load, the test Postgres went into recovery mode
  (T02-T04 "database system is in recovery mode"), and the failed connections wrote the generated
  password into the raw `pytest.log` (conninfo in the traceback), so the secret scan failed. Its
  evidence files are NOT committed (secret check failed).
- Second run: in a throwaway `git worktree` (scratchpad, detached HEAD) with the P0-S10 line removed
  from `tests/pending.txt` there only (never committed), so the other agent's tree is untouched.

- Worktree run (see above): guards pass, all P0-S11 tests pass, P0-S08 deferred (esco), only P0-S10 T02-T05
  fail (test Postgres in recovery mode; S10's own notes: "No space left on device" in COPY stage). The one
  mutation survivor (`norm.psl_file` message text) is killed by the pinned messages in the unit test (fab1436);
  `mutation_gate.py --step P0-S11`: norm.py 1.0, cpe 0.945, linguist 0.951, psl 0.911, OK.
- Secret check failed in both full runs (raw pytest.log held the password in a conninfo traceback of the
  failed S10 connections); nothing of those runs is committed.

Next: a clean `verify.sh --cloud --step P0-S11` after P0-S10 is finished (its pending line removed and
T02-T05 green). Open for the lead: scratch worktree `scratchpad/wt` (git worktree, detached) is left; remove
with `git worktree remove --force <path>` after a yes.

Continued after the container restart (2026-10-29): the scratch data folder was gone; recreated a
git-ignored `.env` (mode 600; STD_DATA_DIR in the session scratchpad plus the three DB URLs of
`.env.example`, which `Settings` needs for `std refdata fetch`) and fetched all 15 releases
(cpe/linguist/psl `2026-10-29`; `esco` and `ror` not fetched: release gated). The P0-S10 agent
fetched into the same folder at the same time; one release (isced2011) got a checksum mismatch from
that race, so I moved it out of the folder (not deleted) and fetched it again; all 15 releases now
pass `sha256sum -c`. First `verify.sh` run (5,605 s) failed for reasons outside P0-S11: that
isced2011 mismatch (P0-S07-T10), the P0-S10 `pending.txt` line removed by the P0-S10 agent during
the run (XPASS strict), and a pytest.log secret leak caused by P0-S07-T10's failure message that
prints the ref URL. P0-S11's own tests passed in it. Not committed.

A second run in a throwaway worktree (detached HEAD 024357c, scratchpad `wt`) was started and is useless
with the P0-S10 pending line present (the P0-S10 tests load GeoNames, ~25 GB, on a disk with 21 GB
free, as the lead's tick 05:26Z says). I tried to stop it (pids 5213/5214); the permission system denied
the kill, so I did not work around it. No clean verify.json exists; nothing of the runs is committed.
The earlier implementer's worktree finding stands: guards pass, all P0-S11 tests pass, mutation gate OK.
Next: the lead decides (P0-S10 disk question), then one `verify.sh --cloud --step P0-S11`.
