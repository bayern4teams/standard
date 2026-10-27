# P0-S03 test failures before implementation

Step P0-S03 is in `tests/pending.txt`, so every test carries a strict xfail (03-test-strategy.md §2). Tests: `tests/contract/p0_s03/test_p0_s03_norm.py` (T01-T03) and `tests/contract/p0_s03/test_p0_s03_ident.py` (T04-T06). T04 is one test per database: `..._postgres` (`src_pg`) and `..._clickhouse` (`src_ch`).

This version applies the owner answers of 2026-10-27 (10-phase-0.md P0-S03): T01 pins `@example("İ̖")` (#175), T04 expects `IdentifierError` from `pg_ident` for names over 63 bytes (#176) and ClickHouse's table-name error over 210 escaped characters (#177), and T06 checks doubled backslashes (#178). The first version was `fd3bda7`.

Commands, at `3102226`, with output in logs outside the repository (#159):

- `bash scripts/verify.sh --cloud --step P0-S03`: exit 1 (seed 2535499773). pytest: 257 tests, `239 passed, 17 xfailed, 1 failed`. The 17 xfails are the 7 P0-S03 tests below and the pending P0-S07 tests. Contract-ran check: OK (40 contract tests). Two failures are not in P0-S03:
  - `tests/unit/test_refdata_sources.py::test_every_dl_url_of_section4_is_in_the_registry`: `KeyError: ('isco08', '08-2021')`. It fails the same way in a clean clone at `3102226`, whose only changes since `fc72d5b` are P0-S03 test files. reference-data-setup.md changed in `ed69457` (owner answers #175-#198), and the P0-S06 unit test does not match it yet. The deferral check rejects it as NOT DEFERRABLE.
  - The mutation gate, as expected without the implementation: `pyproject.toml [tool.mutmut] pytest_add_cli_args_test_selection does not select the M tests P0-S03-T01, P0-S03-T02, P0-S03-T03, P0-S03-T05, P0-S03-T06 (03 §6)`. The implementer adds them, because a `TEST` commit may not change `pyproject.toml`.
- The reasons below come from `uv run --frozen pytest tests/contract/p0_s03 --runxfail --tb=line -q`, which gives `7 failed`. Every failure is in the call phase, on the `standard.*` import at the top of the test body. `standard.db` exists since P0-S04, so the T04-T06 message now names `standard.db.ident`. The `src_pg` and `src_ch` fixtures started without error.

| Test | Outcome in verify.sh | Class | Reason (exception and message excerpt) |
|---|---|---|---|
| P0-S03-T01 | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard.norm'`, first on the explicit example `x='İ̖'` |
| P0-S03-T02 | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard.norm'` |
| P0-S03-T03 | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard.norm'` (`from standard.norm import is_blank`) |
| P0-S03-T04 postgres | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard.db.ident'` (`from standard.db.ident import IdentifierError, pg_ident`) |
| P0-S03-T04 clickhouse | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard.db.ident'` (`from standard.db.ident import ch_ident`) |
| P0-S03-T05 | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard.db.ident'` (`from standard.db.ident import IdentifierError, std_column_names`) |
| P0-S03-T06 | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard.db.ident'` (`from standard.db.ident import IdentifierError, ch_ident`) |

## Positive and negative checks in a scratch clone (not committed)

A scratch clone at `3102226` got plan-literal modules: `norm_value` = NFKC, casefold, NFKC, `\s+` to one space, strip; `pg_ident` raises over 63 bytes per part, else `sql.Identifier(*parts)`; `ch_ident` doubles backslashes and backticks and rejects empty, NUL and over 255 bytes; `std_column_names` raises the plan's message over 63 bytes. The command was `STD_TEST_SEED=<seed> pytest tests/contract/p0_s03 --runxfail`.

- Seeds 1, 2 and 3: `7 passed` each. At seed 3 the T04 evidence rows were PostgreSQL `[500 names, 456 checked, 44 rejected]` and ClickHouse `[500 names, 500 checked, 1 over the table-name limit]`, so both new branches ran against the real servers.
- With the modules as the plan read before the answers (no second NFKC, `pg_ident` without the 63-byte check, `ch_ident` without backslash doubling), seed 3: T01 fails on `not idempotent for 'İ̖'`, and T04 postgres and T06 fail. So each changed test catches the behaviour it was changed for.
