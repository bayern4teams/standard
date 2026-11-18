# P0-S09 red team, round 2

Checked: the round 1 fix of RT-09-01. Head when I started: `ab83222`; probe commit `4e4d1e0`.
Note: the commit named as the fix, `9c93c35`, changes only `evidence/P0-S11/redteam/test_rt_p0s11.py`.
The source change is `66c5c29` (`WIP IMPL P0-S09: refuse unstorable ELF values at load`,
`src/standard/refdata/stage.py::create_stage` and `::run`). The locked tests came in `3fcd5ec`.
Graphs not used (one function and one handler read directly).

Verdict: **NOT VERIFIED (DEFERRED)**. No attack could be run: the server lock `/tmp/std-heavy-2.lock`
was held by other agents' runs (`m1`, `nul3`, `rt11t01`) for the full 20 minutes I was allowed
to wait (16:56 to 17:17 local, load average 380 to 660, 0 GB free). I stopped my queued job and
removed its bundle (`p2-rt2a.bundle`). Nothing below is a measured result.

## Attacks

| ID | Attack | Result | Note |
|---|---|---|---|
| RT2-01 | RT-09-01 reproducer: ELF with a NUL byte in a local name (`test_rt_p0s09.py -k elf_nul`) | DEFERRED (local or idle server) | `pytest -q -p no:randomly -n 0 evidence/P0-S09/redteam/test_rt_p0s09.py -k elf_nul -s` |
| RT2-02 | The new locked tests T01 (refused, names file and fix), T02 (`rejected`, no outbox event, no `ref.legal_form` rows), T03 (clean ELF load after a refused one) | DEFERRED | `pytest -q -n 0 tests/contract/p0_s09/test_p0_s09_redteam1.py` (T03 loads a 9-record generated ROR release, not the real one) |
| RT2-03 | NUL in each stored ELF column (code, country, lang, transliterated name, both abbreviation columns, local name, a lone NUL); invalid UTF-8 bytes `\xed\xa0\x80` (lone surrogate); NUL in an unstored column (`Reason`) | DEFERRED | probe `evidence/P0-S09/redteam/test_rt2_p0s09.py::test_rt2_elf_unstorable_values`; asserts `rejected`, empty outbox, no `ref.stage*` table, no `Traceback`, file name and `Fix:` in the output |
| RT2-04 | Storable but hostile: 3 MB field with newline, CR, quotes, comma, emoji; stored `local_name` must equal the file value (own SQL) | DEFERRED | `::test_rt2_elf_hostile_but_storable` |
| RT2-05 | Shared `create_stage` path: GLEIF record with a NUL; staging tables dropped; second load of the same rejected ELF version | DEFERRED | `::test_rt2_gleif_nul_and_reload_of_rejected_version` |

Run the probe file as one server command, one pytest process (it loads no ROR):
`bash scratchpad/srv-test.sh rt2b -q -p no:randomly -n 0 evidence/P0-S09/redteam/test_rt2_p0s09.py -s`.
The probe file is ruff clean (`ruff check`, with a C5 `noqa` header for S101 and S311).

## Read of the fix (not a test result, A3: not checked by running)

- `create_stage` sends every string of `parsed.legal_forms` (lists flattened) through `SELECT %s::text[]`
  before the DDL, so a NUL should raise `psycopg.DataError` inside the `try` of `run`, and the
  `except psycopg.DataError` branch calls `reject` (status `rejected`, `drop_stage`, `LoadError`). The
  check covers only the columns of `ref.legal_form`; a NUL in a column the table does not store
  (`Reason`, country name) is not refused (nothing stores it). All `ref.legal_form` columns are
  unbounded `text`, so a very long value cannot fail at activation.
- Invalid UTF-8 bytes fail in `csv_dicts` (`utf-8-sig`); `parse_release` turns any exception into a
  `LoaderError`, so they should end `rejected` by the other branch of `run`.
- The new message names every non-`RELEASE_FILES` file of the folder and ends with `Fix:`; T01 asks
  for a line with `ELF_FILE` and `fix`.

## Findings

No new finding from reading. Observation for the lead: `9c93c35` is not the fix commit (see the top),
so the "IMPL" subject of the fix is on a `WIP` commit (`66c5c29`).
Owner items from round 1 stay open and are not re-reported.

DEFERRED: all five rows above (server busy, 20-minute rule). Re-run when the lock is free.
