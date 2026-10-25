# P0-S06 test failures before implementation

Step P0-S06 is in `tests/pending.txt`, so every test carries a strict xfail (03-test-strategy.md §2). Tests: `tests/contract/p0_s06/test_p0_s06_registry.py` (T01), `tests/contract/p0_s06/test_p0_s06_fetch.py` (T02, T03, T05, T06) and `tests/contract/p0_s06/test_p0_s06_manual.py` (T04); shared helpers (temporary `STD_DATA_DIR` in the `.env`, the `SHA256SUMS` and `MANIFEST.json` checks, JSON log parsing) in `tests/contract/p0_s06/p0_s06_refdata.py`.

Commands, with output in logs outside the repository (#159):

- `bash scripts/verify.sh --cloud --step P0-S06` at `01f85e0`: exit 1. All guards, lint, the deferral check (0 deferred) and the contract-ran check (34 contract tests) pass. pytest: 161 tests, `148 passed, 13 xfailed`, 0 failed, 0 errors, 0 skipped (seed 2080279151). The 13 xfails are the 7 pending P0-S03 tests and the 6 P0-S06 tests below. The mutation gate fails, as expected without the implementation: `mutation_gate: FAIL: pyproject.toml [tool.mutmut] pytest_add_cli_args_test_selection does not select the M tests P0-S06-T01, P0-S06-T06 (03 §6)`. The implementer adds them to `pyproject.toml`, which a `TEST` commit may not change.
- The reasons below come from `uv run --frozen pytest tests/contract/p0_s06 --runxfail --tb=short`, which gives `6 failed`. Every failure is in the call phase, after the locked `refdb` fixture (requested in the test body) started without error. T02-T06 reach the real servers of reference-data-setup §4 (publicsuffix.org and raw.githubusercontent.com both answered from the cloud on 2026-10-25).

| Test | Outcome in verify.sh | Class | Reason (exception and message excerpt) |
|---|---|---|---|
| P0-S06-T01 | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard.refdata'` (`from standard.refdata import sources`) |
| P0-S06-T02 | XFAIL | missing command | `AssertionError: fetch psl: `std refdata fetch --source psl` exited 2: std refdata fetch: not implemented in this version` |
| P0-S06-T03 | XFAIL | missing command | `AssertionError: first fetch psl: `std refdata fetch --source psl` exited 2: std refdata fetch: not implemented in this version` |
| P0-S06-T04 | XFAIL | missing command | `AssertionError: `std refdata register-manual --source esco --version 1.2.1 --copy` exited 2: std refdata register-manual: not implemented in this version` |
| P0-S06-T05 | XFAIL | missing command | `AssertionError: fetch linguist: `std refdata fetch --source linguist` exited 2: std refdata fetch: not implemented in this version` (the setup fetch before `std refdata check`) |
| P0-S06-T06 | XFAIL | missing command | `AssertionError: fetch psl with 5242880 B free (>= 2 x 338012 B): `std refdata fetch --source psl` exited 2: std refdata fetch: not implemented in this version` (the control fetch; the refusal step before it passes trivially, since the missing command also exits non-zero and writes nothing) |

## Positive check in a scratch clone (not committed)

A scratch clone got a plan-literal implementation: `migrations/stdref/0002_authorities.sql` inserting the 24 authority codes; `refdata/sources.py` with a `Source` dataclass (the eight fields of the plan) and a `SOURCES` dict; `refdata/fetch.py` with `fetch` (version from the registry or today's date, HEAD for `Content-Length`, refuse below 2x free, httpx streaming GET with `Accept-Encoding: identity`, `SHA256SUMS` in `sha256sum` format, `MANIFEST.json`; for an existing folder, verify every file against `SHA256SUMS`, then "already present" or "release exists with different content; ..."), `register_manual` (copy or move, `url = "manual:<page URL>"`) and `check` (HEAD only); one JSON line on stderr per request with `method`, `url`, `status`; and the `std refdata fetch|check|register-manual` wiring in `cli.py`. With P0-S06 not pending, `pytest tests/contract/p0_s06` gave `6 passed`; with `MUTANT_UNDER_TEST` set (the in-process CLI of #143), T01 and T06 gave `2 passed`.

Negative checks there (scratch-only edits), one run each:

| Wrong implementation | Failing test and message excerpt |
|---|---|
| disk check at 1x instead of 2x | T06: `fetch psl with 503808 B free (< 2 x 338012 B) exited 0` |
| `check` sends a plain GET to the file URL | T05: `the check sent requests to the file URL that are neither HEAD nor a conditional GET answered 304 (a body was returned)` |
| a re-fetch does not verify the local files | T03: `fetch over a corrupted file (byte 160) exited 0` |

Open questions on the test design (source codes, request-log keys, how T06 runs `std` beside the tmpfs, the version date, owner questions 31 and 36) are in `progress.md`, "Test writer".
