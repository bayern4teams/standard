# P0-S03 test failures before implementation

Step P0-S03 is in `tests/pending.txt`, so every test carries a strict xfail (03-test-strategy.md §2). Tests: `tests/contract/p0_s03/test_p0_s03_norm.py` (T01-T03) and `tests/contract/p0_s03/test_p0_s03_ident.py` (T04-T06). T04 is one test per database: `..._postgres` (`src_pg`) and `..._clickhouse` (`src_ch`).

Commands, at `2b7091d`, with output in logs outside the repository (#159):

- `bash scripts/verify.sh --cloud --step P0-S03`: exit 1. All guards, lint, the deferral check (0 deferred) and the contract-ran check pass. pytest: 102 tests, `95 passed, 7 xfailed`, 0 failed, 0 errors, 0 skipped (seed 3285838901). The earlier steps' tests all pass. The 7 xfails are the P0-S03 tests below. The mutation gate fails, as expected without the implementation: `mutation_gate: FAIL: pyproject.toml [tool.mutmut] pytest_add_cli_args_test_selection does not select the M tests P0-S03-T01, P0-S03-T02, P0-S03-T03, P0-S03-T05, P0-S03-T06 (03 §6)`. The implementer adds them to `pyproject.toml`, which a `TEST` commit may not change.
- The reasons below come from `uv run --frozen pytest tests/contract/p0_s03 --runxfail --tb=line -q`, which gives `7 failed`. Every failure is in the call phase, on the `standard.*` import at the top of the test body. The `src_pg` and `src_ch` fixtures started without error, so there was no setup or teardown error.

| Test | Outcome in verify.sh | Class | Reason (exception and message excerpt) |
|---|---|---|---|
| P0-S03-T01 | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard.norm'` (`from standard.norm import norm_value`) |
| P0-S03-T02 | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard.norm'` |
| P0-S03-T03 | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard.norm'` (`from standard.norm import is_blank`) |
| P0-S03-T04 postgres | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard.db'` (`from standard.db.ident import pg_ident`) |
| P0-S03-T04 clickhouse | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard.db'` (`from standard.db.ident import ch_ident`) |
| P0-S03-T05 | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard.db'` (`from standard.db.ident import IdentifierError, std_column_names`) |
| P0-S03-T06 | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard.db'` (`from standard.db.ident import IdentifierError, ch_ident`) |

## Positive check in a scratch clone (not committed)

A scratch clone at `2b7091d` got a plan-literal `src/standard/norm.py` and `src/standard/db/ident.py` (`pg_ident` = `sql.Identifier(*parts)`; `ch_ident` doubles backticks and checks empty, NUL and more than 255 bytes; `std_column_names` raises over 63 bytes). The command was `pytest tests/contract/p0_s03 --runxfail`, with the same seed.

- T01, T02, T03, T05 and T06 pass.
- T04 fails on both databases because of limits in the databases themselves, not in the test code (open questions 2 and 3 in `progress.md`):
  - PostgreSQL: `information_schema.columns` has the name cut to at most 63 bytes. For example, a 66-byte Unicode name of the `unicode` kind comes back as its first 62 bytes (the cut falls on a character boundary). A `len64` name fails the same way.
  - ClickHouse: `Code: 69. DB::Exception: The max length of table name for database src is 210, current length is 218. (ARGUMENT_OUT_OF_BOUND)` on `CREATE TABLE` with a long Unicode name.
- With the names limited to at most 63 UTF-8 bytes (a scratch-only edit), both T04 tests pass with seeds 3285838901, 1, 2 and 3. So the test code itself works.
