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
