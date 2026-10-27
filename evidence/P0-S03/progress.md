# P0-S03 progress (#158)

## Test writer

Graphs (#164): graphify (`graphify query "hostile_identifier src_pg src_ch container fixtures"`) found `tests/support/gen.py::hostile_identifier`, `tests/support/containers.py` (`src_pg`, `src_ch`, `PgServer`, `ChServer`) and `tests/support/evidence.py`. I then read those files, `tests/conftest.py`, `scripts/mutation_gate.py` and the earlier MUTATE.txt files as raw files, because I needed their exact behaviour. I did not need graft or codebase-memory-mcp.

Done:
- `tests/contract/p0_s03/test_p0_s03_norm.py`: T01 (Hypothesis `st.text()`, `@seed(gen.SEED)`), T02, T03.
- `tests/contract/p0_s03/test_p0_s03_ident.py`: T04 (one test per database, 500 names from `gen.hostile_identifier(rng)`), T05, T06.
- `tests/contract/p0_s03/MUTATE.txt`: modules `src/standard/norm.py` and `src/standard/db/ident.py`; M tests T01, T02, T03, T05, T06.
- `tests/pending.txt`: `P0-S03`.
- WIP commit `2b7091d`. `verify.sh --cloud --step P0-S03` at that commit: 95 passed, 7 xfailed, 0 errors. Only the mutation gate fails, which is expected (see `TESTS_FAIL.md`).
- Positive check in a scratch clone with plan-literal modules (see `TESTS_FAIL.md`).
- That check needed ClickHouse and PostgreSQL facts, so I probed them in two throwaway containers labelled `std.test=1` (pinned images, started with `--rm`, then stopped).

The run left `evidence/P0-S03/verify.json` and `evidence/P0-S03/logs/` uncommitted, because they are not a TEST path. Hypothesis wrote `.hypothesis/patches/...` (git-ignored).

Small choices I made in the tests (for the lead):
- T02 and T03 write the plan's invisible characters as escapes: U+00A0 in `"  Software\u00a0ENGINEER\t"` (the plan text has a NO-BREAK SPACE there), U+200B and U+FEFF.
- T03 asserts `is True` / `is False`, because the signature is `-> bool`.
- T04 names both the table and its column with the drawn name. PostgreSQL: `pg_ident("public", name)` for the table, `pg_ident(name)` for the column, type `text`, connected as `src_admin` to `src`. ClickHouse: `ch_ident("src") + "." + ch_ident(name)`, column type `String`, `ENGINE = MergeTree ORDER BY tuple()`, `DROP TABLE ... SYNC`. The row value is `gen.rand_name(rng)` and is bound as a parameter (`%s`, `{v:String}`).
- T04 also checks after the DROP that the catalog has no columns left for the name. It saves the catalog SQL with counts only through `support.evidence.save_sql`.
- T04 builds the ClickHouse statement text with a small helper, `_ch(*parts)` (a `" ".join`), rather than `+` concatenation, because ruff S608 flags the concatenation. Its names come only from `ch_ident`. There is no lint suppression.
- T05 checks the table's 60-byte case twice, once in ASCII and once with 30 × U+00E9, so bytes are counted, not characters. It requires the plan's message text as well as "63".
- T05 also checks the plan's return values and the boundary computed from the plan's rule: `f"{col}_std_status"` adds 11 bytes, so a 52-byte column passes and a 53-byte column raises.
- T06 checks the plan's `a`b` case and a random multi-backtick name (expected value: wrap in backticks and double each backtick). A 255-byte name passes (ASCII and 85 × U+4E2D). `""`, `"a\x00"` and three 256-byte names raise `IdentifierError`, the error the plan names for `ch_ident`. The table says only "raise errors".
- `IdentifierError` is imported from `standard.db.ident`. The plan names the error next to `ident.py` but gives no module for it.

Next: wait for the lead (open questions 1-3).

Open questions (the tests keep the plan's literal reading):

1. **T01 cannot hold for every text with the plan's definition.** NFKC → casefold → whitespace → strip is not idempotent. Example: `norm_value("\u0130\u0316")` is `"i\u0307\u0316"`, and applying it again gives `"i\u0316\u0307"`. Casefold turns U+0130 into `i` + U+0307, and the second NFKC reorders the combining marks. I checked this with Python's `unicodedata`, not with project code. Every single code point is stable, but in a random sample of 300,000 strings (a cased letter plus 1-3 combining marks), 2,037 were not. NFKC → casefold → NFKC failed none. Hypothesis `st.text()` hit none in 5 × 5000 examples, so T01 would pass now and then fail rarely, on a later run. Options:
   - (a) The owner approves a final NFKC after casefold (as Unicode NFKC_Casefold does) in both `norm_value` and ground-truth-guide.md §3.5, since the two must agree. T01 then also gets `@example("\u0130\u0316")`.
   - (b) T01 is limited to texts without combining marks. That weakens the test and needs the owner.
   - (c) Leave it as it is and accept rare failures.

   I recommend (a).
2. **T04 PostgreSQL cannot pass with `pg_ident` = `sql.Identifier`.** PostgreSQL cuts identifiers to 63 bytes with only a NOTICE. `hostile_identifier()` returns more than 63 bytes for its `len64` kind and often for its `unicode` kind (up to 4 × 10 characters of up to 3 bytes). `information_schema.columns` then differs from the input. I confirmed this on postgres 16.15 and in the scratch run. Options:
   - (a) `pg_ident` raises `IdentifierError` when a part is over 63 bytes (the "no silent truncation" rule of #37), and T04 expects that error for those names and the round trip for all others.
   - (b) T04 draws only names of at most 63 bytes (a weakening).

   I recommend (a), which needs a plan change.
3. **T04 ClickHouse cannot pass for long Unicode table names.** ClickHouse 26.8 rejects a table name whose file-name-escaped form is over 210 characters (`Code: 69 ... max length of table name for database src is 210`). Each non-ASCII byte escapes to three characters, so a name of about 70 bytes of non-ASCII characters is already too long. Column names have no such limit. Options:
   - (a) `ch_ident` stays as specified; T04 expects an error naming the limit for such table names, or uses a fixed safe table name with only the column hostile.
   - (b) `ch_ident` checks the 210-character table limit (a new rule).

   This needs an owner call. I recommend (a) with the hostile name kept for the column and checked for the table only where it fits.
4. (Not blocking for T04, for the red team, RT-SQLI-01.) ClickHouse reads backslash escapes inside backticks. I checked on 26.8.2.7: `` `x\\y` `` is stored as `x\y`, and `` `t\tb` `` gets a TAB. An unknown escape such as `\s` keeps its backslash. So `ch_ident` as specified (backticks doubled only) changes names that contain `\\`, `\t`, `\n` and so on. A name that ends in `\` escapes the closing backtick. `hostile_identifier()` has only `back\slash`, which round-trips, so T04 does not catch this. Options:
   - (a) `ch_ident` also doubles backslashes.
   - (b) `ch_ident` rejects backslashes.

   I recommend (a), as a plan change.

### Owner answers #175-#178 (2026-10-27)

Continues from `fd3bda7`. Graphs (#164): none used. The test files and fixtures were already known from the first session, so I read them as raw files.

Done:
- T01 (#175): `@example("İ̖")` pinned (the plan's `"İ̖"`, code points checked); docstring names the second NFKC. Fails on `ModuleNotFoundError: No module named 'standard.norm'`, including the explicit example.
- T04 PostgreSQL (#176): a name over 63 UTF-8 bytes expects `IdentifierError` from both `pg_ident(PG_SCHEMA, name)` and `pg_ident(name)`; every other name keeps the round trip. Evidence row: names, checked, rejected.
- T04 ClickHouse (#177): the hostile name is always the column. The test computes the escaped length itself (ClickHouse `escapeForFileName`: ASCII letter, digit, `_` = 1 character, every other UTF-8 byte = 3). Over 210 it expects `DatabaseError` matching `table name` and `210` on `CREATE TABLE`, checks no table appeared, and runs the round trip in table `p0_s03_t04_<i>`. Evidence row: names, checked, over limit.
- Both T04 tests fail on `ModuleNotFoundError: No module named 'standard.db.ident'` (`standard.db` exists since P0-S04).
- T06 (#178): the plan's `x\y` -> `` `x\\y` `` and `t\` -> `` `t\\` ``; the random case now mixes backticks and backslashes, with the expected value computed by doubling both. Fails on `ModuleNotFoundError: No module named 'standard.db.ident'`.
- Positive check (seeds 1-3, 7 passed) and negative check (pre-answer modules fail T01, T04 postgres, T06) in a scratch clone; `verify.sh --cloud --step P0-S03` run; `TESTS_FAIL.md` rewritten. Restored the tracked `evidence/P0-S03/logs/` and `verify.json` after the run (the lead records its own run).

Open questions (for the lead):
1. `verify.sh` fails outside P0-S03 on `tests/unit/test_refdata_sources.py::test_every_dl_url_of_section4_is_in_the_registry` (`KeyError: ('isco08', '08-2021')`), already at a clean `3102226`. reference-data-setup.md changed in `ed69457`; a P0-S06 follow-up, not a P0-S03 file.
2. T04 ClickHouse matches the limit error with `(?is)table name.*\b210\b` and the exception `clickhouse_connect.driver.exceptions.DatabaseError`; the plan says only "ClickHouse's error naming that limit".
3. Questions 1-4 of the first session are answered by #175-#178.

Next: wait for the lead.

## Implementer

Graphs (#164): not used; the step creates two new files and the plan text names every function, so I wrote them from the plan and the locked tests.

Done: `src/standard/norm.py` (`norm_value`, `is_blank`, `translit_key`, `tokens`), `src/standard/db/ident.py` (`IdentifierError`, `pg_ident`, `ch_ident`, `std_column_names`), `[tool.mutmut]` entries for T01, T02, T03, T05, T06. Step tests plus `tests/unit`: 200 passed (with the P0-S03 line removed from `tests/pending.txt`).

Next: `verify.sh --cloud --step P0-S03` once, then the final `IMPL` commit that removes the pending line.

Done (implementer, final): unit tests `tests/unit/test_norm.py` and `tests/unit/test_ident.py` kill the message and helper mutants. `verify.sh --cloud --step P0-S03` at `2aa60d5`, run in a separate git worktree because the P0-S07 implementer works in the shared tree: 256 passed, 10 xfailed; mutation kill rate norm.py 1.0, db/ident.py 1.0 (no survivors, so no SURVIVORS.md). `scripts/verify.sh` is not executable in this checkout (mode 644); run it as `bash scripts/verify.sh`.

## Red team

Round 1. Graphs (#164): not used; two small new files, read as raw files. Done: all rows of `REDTEAM.md` (12 pass, 1 fail, 1 owner). Ran in detached worktrees at 2aa60d5 and d3c46bc under the scratchpad, because P0-S07 edits the shared tree; committed from a third worktree on `origin/impl/phases-0-3`. Next: round 2 re-checks Own-3 (FAIL); Own-2 waits for the owner. Open questions: none.

Round 2. Graphs (#164): not used; the fix is one `if`, read as a raw file. Done: Own-3 re-check (PASS), 5 own attacks (1 FAIL: the NUL unit test does not cover a NUL in a non-last part), `verify.sh` on `2aa60d5` + `6bf16b9` (257 passed, kill rates 1.0); head `cf53c3a` stops at guard `check_contract_untouched` (lead commit `8fe8633`, not P0-S03). Result: 6 pass, 1 fail, 0 limit, 1 owner (Own-2 carried), 0 deferred. Next: implementer extends the unit test; round 3 re-runs only Own-R2-3. Open questions: none.

Round 3 (re-check only). Own-R2-3 closed: the three NUL-position mutants of `pg_ident` are all killed by the extended unit test (`569bda6`); `verify.sh --cloud --step P0-S03` passes on the P0-S03 content (257 passed, kill rates 1.0). Result: 2 pass, 0 fail, 0 limit, 1 owner (Own-2), 0 deferred. Nothing left for the implementer; Own-2 waits for the owner.
