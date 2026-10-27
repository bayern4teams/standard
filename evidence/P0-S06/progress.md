# P0-S06 progress

## Test writer

Graphs (#164): graphify report is stale (built from 61a8bc08) and holds no code symbols for this step;
graft answered `callers run_std` (used to find the P0-S04/P0-S05 test patterns); codebase-memory-mcp
not needed after that; raw files read: tests/support/{cli,containers,evidence,gen}.py, tests/conftest.py.

Done:

- `tests/contract/p0_s06/p0_s06_refdata.py` (shared helpers: .env with a temporary STD_DATA_DIR,
  SHA256SUMS and MANIFEST.json checks, JSON log parsing)
- T01 `test_p0_s06_registry.py`; `MUTATE.txt` (sources.py, fetch.py; T01, T06); `P0-S06` in pending.txt
- T02, T03, T05, T06 `test_p0_s06_fetch.py`; T04 `test_p0_s06_manual.py`
- first run (`pytest --runxfail`): all 6 fail for the missing command (`not implemented in this
  version`, exit 2) or the missing module `standard.refdata`

- scratch clone with a plan-literal implementation: 6 passed; 3 wrong implementations each caught
  (TESTS_FAIL.md)
- `verify.sh --cloud --step P0-S06`: 148 passed, 13 xfailed, 0 errors; mutation gate fails only for
  the missing `[tool.mutmut]` test selection (the implementer's change)
- TESTS_FAIL.md; TEST commit

Next: nothing; waiting for the lead's check of the tests (stage 3).

Reachability from the cloud (2026-10-25, `curl -I`): publicsuffix.org 200 (ETag, Last-Modified,
Range); raw.githubusercontent.com 200 (ETag, If-None-Match gives 304); api.github.com and
github.com 403 from the proxy (not used by T02-T06).

Open questions (for the lead; the tests keep the plan's literal reading where one exists):

1. **T01, source codes.** The plan names the fields of `Source` but not the `code` of each source
   (§4 folder names such as `isco`, `isic`, `gleif-elf` differ from the authority codes), nor the
   variable holding the entries. T01 collects every `Source` instance in the module's globals and
   identifies each §1 source by the authority code the plan gives it (19 rows), and the §1 row
   "ESCO -> O*NET-SOC crosswalk" (no authority of its own) by its §4.2 file URL. The BLS
   SOC<->ISCO crosswalk (named in `manual`, not a §1 row) is not required. (a) accept;
   (b) the owner lists the source codes and T01 checks them. Recommended: (a).
2. **T05, request log keys.** 02 §6.6 says JSON lines to stderr; the plan says the log records the
   method and URL, and T05 needs to know whether a GET returned a body. T05 reads keys `method`,
   `url` and `status`, requires at least one logged request to the §4.9 linguist URL, and accepts
   only `HEAD` or `GET` with status 304. (a) accept; (b) another key set (for example `bytes`).
   Recommended: (a).
3. **T06, "runs std there".** No pinned image can run `std` (02 §1.2 has no Python image), and T06
   is an M test, which mutmut can only see in-process (#143). T06 starts the pinned
   postgres:16.15 image through the locked `_start` helper with a 5 MiB tmpfs at `/data`
   (`--tmpfs /data:size=5m` as a Mount), running as the test's own uid, and points STD_DATA_DIR at
   `/proc/<container pid>/root/data`, so `std` (run by `run_std`) writes into that tmpfs. A filler
   file leaves 1.5x the PSL `Content-Length` free (the test's own HEAD request): the fetch must exit
   non-zero and write no file; after the filler is removed (free >= 2x) the same fetch must succeed,
   which proves the refusal is the 2x rule and not ENOSPC. (a) accept; (b) run `std` inside a
   container, which needs a new pinned Python image (owner, F7) and loses the mutation reach.
   Recommended: (a).
4. **Version date.** "today's date" (§4 `date +%F`, local) vs 02 §6.5 (UTC). T02 accepts either.
   Recommended: the owner fixes one (UTC) later; no test change needed.
5. **Owner questions 31 and 36 touch this step.** `stdref/0002_authorities.sql` is the first second
   stdref migration on the branch (P0-S05 added none), so the version-gap / out-of-order /
   deleted-file rules of Q36 (RT-S04-17) first apply here; T01 does not depend on them. Q31: like
   `ref.entity_type`, `ref.authority` is a vocabulary table on which `std_app` holds INSERT and
   UPDATE (0001's `GRANT ... ON ALL TABLES`); if the owner picks Q31 (b), the REVOKE should name
   `ref.authority` too. T01 does not depend on it.
6. **Live remote data.** T03 and T05 assume the PSL file and the linguist ETag do not change in the
   seconds between two requests of one test. A change in that window fails the test once; a rerun
   passes.
7. **Image pulled by mistake.** While prototyping T06 the test writer ran `docker run
   postgres:16.15-trixie` by tag, which pulled an unpinned image (digest 9e2cf628...). It is not used
   by any test. Removing it needs a yes (B2).

## Implementer

Graphs (#164): graphify (`graphify-out/GRAPH_REPORT.md`, stale) and a grep of `src/` showed no
existing fetch, manifest or checksum code (F5), and no `standard.refdata` module; then raw files
(`cli.py`, `config.py`, `db/migrate.py`, the 0001 migration, `tests/support/cli.py`).

Done:

- `src/standard/refdata/sources.py` (registry, 21 entries), `fetch.py` (fetch, check,
  register-manual, JSON request log), `migrations/stdref/0002_authorities.sql` (24 authorities)
- `std refdata check|fetch|register-manual` in `cli.py`; `[tool.mutmut]` selects T01 and T06
- unit tests: `tests/unit/test_refdata_sources.py` (registry against reference-data-setup.md §4),
  `test_refdata_fetch.py` (offline), `test_refdata_live.py` (real servers, like T02-T06);
  `tests/unit/test_cli.py`: the "unbuilt command" case now uses `refdata load` (fetch is built)
- README.md: status line and quickstart (J13)
- mutation gate (own run): `fetch.py` 0.848, `sources.py` 1.0; SURVIVORS.md lists the survivor classes
- `pytest tests/contract/p0_s06`: 6 passed

Found while testing against the real servers (2026-10-25):

- Eurostat SDMX answers HEAD with `Content-Length: 0` for a file with a body, so a size of 0 counts as
  unknown (the disk check cannot size it; a warning line is logged).
- `api.github.com` answers 403 from the cloud, so the `github_release` probe (ROR) never ran live.
- The ESCO download page answers 403 from the cloud; the `page_version` probe does not read the page
  (see choice 5).

Next: verify.sh, final commit.

Choices the plan does not make (A1; for the lead):
1. Source `code` = authority code (the loader steps say `--source isco08`, `isic5`, `nace2`),
   so the release folder is `releases/isco08/08-2021/`, not `releases/isco/...` of §4.
   `soc_isco` (BLS crosswalk, manual) is filed under authority `isco08`.
2. `Source` has two fields beyond the plan's eight: `version` (the "fixed version in the registry")
   and `local_names` (§4.5 renames the Eurostat codelists to `.xml`). `manual` holds the download
   page URL (None for a fetchable source), which is the `<page URL>` of `manual:<page URL>`.
3. `register-manual` copies by default; `--move` moves; `--copy` is accepted (T04 passes it).
4. GLEIF version is the API's `publish_date` as returned (`2026-10-25 16:00:00`, with a space and
   colons); the folder name inherits it.
5. `wikidata` has `version_probe="last_modified"` only to satisfy the enum (no remote version);
   ESCO, NACE and BLS (`page_version`) report `changed = unknown` and name the page: how to read
   a version off those pages is unverified (esco page answers 403 from the cloud).
6. `ref.authority.authority_id` has no default: ids 1..24 in the plan's list order.
7. `check` prints a header line and tab-separated rows.
8. A partial `.part` file of an earlier run is discarded; only the retries inside one run resume
   (`If-Range` guards the resume, so a file that changed comes back whole). Cross-run resume needs
   a stored validator (ponytail comment in `download`).
9. `check` reads the first file of a source only (ponytail), and `--version` on `fetch` is accepted
   only for date-versioned sources.

## Red team (round 1, Sonnet)

Graphs (#164): not used; the step's code is two files and one CLI hook (read raw). The verify and mutation runs are the lead's and the implementer's numbers, re-run twice here (working repo and a clean clone).

Done: all playbook attacks that apply (RT-ALL-01..06, RT-GUARD-05, RT-NET-02, RT-RES-02, RT-SEC-01/02) and the step attacks (version traversal, symlinks, hostile names, existing-release states, failed downloads, T05, 2x disk check at the exact boundary, own SQL, manifest claims, test review). Scripts and raw output: `redteam/`.

Result: 18 PASS, 3 FAIL (S06-01 version path traversal, S06-03 reserved file names, S06-04 empty SHA256SUMS or broken MANIFEST.json reported as present), 3 LIMIT, 1 OWNER (release folder names versus reference-data-setup §4), 1 DEFERRED (ror probe and fetch, hosts blocked in the cloud).

Next: a round 2 re-check of the three FAILs after the implementer's fix (re-run `a1_traversal`, `a6_manual_exists` case 12, `a2_symlink` reserved names, `a3_exists` B and D).

Open questions: none beyond the OWNER row.

## Implementer (round-1 fixes)

Graphs (#164): not used; the three fixes are in one file (`fetch.py`) whose code I had read in full.

Done (S06-01, S06-03, S06-04, all in `src/standard/refdata/fetch.py`):

- S06-01: `release_dir` (the one place both `fetch` and `register-manual` build the folder) refuses a
  version that is empty, `.`/`..`, or holds `/`, `\` or a control character; the GLEIF version
  `2026-10-25 16:00:00` stays valid. J11 message.
- S06-03: `register_manual` refuses a source folder holding `SHA256SUMS` or `MANIFEST.json`, before
  anything is written.
- S06-04: `check_existing` counts a release as present only when SHA256SUMS is non-empty, every
  listed file matches and MANIFEST.json is a JSON object with the keys `write_release` writes;
  otherwise the "different content" message plus the reason. `register-manual` goes through it too.
- Unit tests (new, in `tests/unit/test_refdata_fetch.py`, 20 failed before the fix with "DID NOT
  RAISE" or exit 0, all pass after).
- Note: the first, failing run of the version tests created `/abs/path` (empty folders) on this
  machine, because the bug wrote there; the safety check refused my `rmdir`, so the owner may
  remove `/abs` by hand.

verify.sh --cloud --step P0-S06 passed on 9906417: 240 passed, 7 xfailed; kill rate fetch.py 0.848, sources.py 1.0.

Next: nothing; the red team re-checks the three FAILs.

Open questions: none. The `_SAFE_VERSION` rule is a denylist (separators, control characters, `.`,
`..`, empty), not an allowlist, so any other name an owner picks still works.

### Red team round 2 (Sonnet, re-check)

Done: S06-01, S06-03, S06-04 re-checked against fix commits 9906417 and 4228ff2 (all PASS), plus the round-1 PASS items the fixes could touch (different-content refusal, T05, 2x disk check, GLEIF-style version, failed download and resume, own `verify.sh --cloud`: 240 passed, 7 xfailed, fetch.py 0.846). Result: 9 PASS, 0 FAIL, 3 LIMIT, 1 OWNER, 1 DEFERRED (last five carried over). Round 1 moved to `redteam/rounds.md`.
Residue (low, not a FAIL): `std refdata check` over a corrupt `MANIFEST.json` still prints a `KeyError` with a "check the network" fix text.
Next: nothing; round 3 only if the lead finds a new FAIL.

## Test writer (stale unit test after owner answers, 2026-10-27)

Graphs: not needed (one known test file; raw files read: the test, docs/reference-data-setup.md §4,
src/standard/refdata/sources.py).

Done: `tests/unit/test_refdata_sources.py::test_every_dl_url_of_section4_is_in_the_registry` failed
with `KeyError: ('isco08', '08-2021')` because ed69457 renamed the §4 `dl` folders to authority
codes (decision-log #186; §4 intro). `FOLDER_TO_CODE` now uses the new folder names; the test still
compares every §4 URL with the registry and adds `folder == code == authority_code` (the §4 intro
rule). Before: 1 failed, 9 passed; after: 10 passed. Mutation check (scratch copy, `src/` untouched):
removing `2017_NAICS_to_ISIC_4.xlsx` from the `naics2022` files fails the test with
`... (§4 \`dl naics2022 2022\`) is not in naics2022`.

Next: nothing.
