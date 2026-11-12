# REDTEAM P1-S04 (write modes and column actions), round 1

Commit under test: b8e92e0. Branch `impl/phases-0-3`. Verdict: **FAIL** (1 FAIL, fixable in code).
Count: 9 pass, 1 fail, 2 limit, 3 owner, 0 deferred.

Graphs: none used (codebase-memory hook only); the three files named in the task were read directly.
All runs on the test server, clone B at b8e92e0, lock `/tmp/std-heavy-2.lock`, no `-n auto`, no `verify.sh`.
Own probe (not committed, no `tests/redteam/` folder exists in the repo): `/tmp/claude-1000/rt/test_rt_probe.py`,
copied to the server as an untracked file of clone B, run, removed. Logs on the server: `~/std-run/b-s04-rt-1.log` (suite),
`b-s04-rt-3.log` (probe, 7 passed, prints `RT1`..`RT11`).

| ID | Attack | Result | Evidence |
|---|---|---|---|
| RT-01 | Re-run `tests/contract/p1_s04` + `tests/unit/test_bindings_actions.py` with `--runxfail` | PASS | `b-s04-rt-1.log`: `29 passed in 41.94s`, exit 0, no skips |
| RT-02 | Mode R: any path to DDL/DML on a source DB without `require_write_mode` | PASS | `grep` of `src/standard`: no module writes to a source DB (`stream`, `detect`, `confirm`, `profile` use `SET TRANSACTION READ ONLY` / `readonly=1`); the only write-intent entry is `std writeback apply`, which calls `require_write_mode` first; `writeback plan`/`undo` print "not implemented". Mode `None` and unknown db also raise. Note (low): `actions._pg_mode`/`_ch_mode` open the source connection without the read-only transaction / `readonly=1` that every sibling module sets; the SQL is fixed SELECT / `CHECK GRANT`, so nothing writes, but T02's "only SELECT" depends on that staying so |
| RT-03 | Set write mode / confirm an action without the owner (no TTY, `--actor-type` missing, lower-case mode, missing `--actor`) | PASS | `require_owner` is the first statement of both confirm functions; tests: exit 3 without TTY, nothing stored, no event. Probe `RT10`: `--mode w` rejected by argparse (exit 2). `RT8`: `actions confirm` without a suggestion exits 1 with the "run suggest first" fix |
| RT-04 | Wrong mode, ClickHouse (own SQL on the server): hostile table name `t%s{a:String}\`x\\y`, db-wide grant then `REVOKE` on the table, grants only through a role, user with `SETTINGS readonly=1` and all grants | PASS | `RT6 hostile-table full grants: detected=W`; `db-wide grant, revoke on table: detected=D`; `via role: W`; `readonly=1 user with grants: detected=D; real: ALTER fails (code 164)`. `CHECK GRANT` resolves roles, revokes and the readonly setting |
| RT-05 | Hostile PostgreSQL schema/table `x"; DROP TABLE t; --'$$` . `ta"b$$'` | PASS | `RT5 pg hostile detect: W`; the owner query is parameterised (`unnest(%s::text[], %s::text[])`), no catalog change |
| RT-06 | PostgreSQL: app user is a member of the owner role with `INHERIT FALSE` (NOINHERIT) | OWNER | `RT4 NOINHERIT member of owner: detected=W; real: ALTER fails: must be owner of table t`. The plan's rule (`pg_has_role(current_user, tableowner, 'MEMBER')`) gives `W` for a role that cannot alter the table. The code does what the plan says; `'USAGE'` instead of `'MEMBER'` would be the right test. Needs a plan change (20-phase-1.md P1-S04) |
| RT-07 | PostgreSQL: table owner whose role has `default_transaction_read_only = on` | LIMIT | `RT4b: detected=W; real: ALTER fails: cannot execute ALTER TABLE in a read-only transaction`. Role-level setting outside the grants the plan names; the owner confirms the mode and `apply` would fail loudly |
| RT-08 | In-place accepted for a wrong type or without a row key | PASS | `RT3`: `varchar(20)`, `char(30)`, a domain over `text`, a table with a unique NOT NULL index: true; table with a unique index on a nullable column: `false (no_row_key)`. `confirm --in-place` without a row key: #128 message, nothing stored (test T03, run). json/array/non-atomic/ClickHouse covered by the locked tests |
| RT-09 | In-place on a column that is itself the primary key: `CREATE TABLE t (skills text PRIMARY KEY)` | OWNER | `RT1: in_place_correction=true`. Correcting a value of the row-key column would rewrite the key that the write-back uses to find the row. The plan's four conditions do not exclude it; code follows the plan. Needs a plan change (add "the bound column is not in `row_key`") |
| RT-10 | Name length boundary (#128, 52 bytes): `a`x52, `a`x53, `é`x26 (52 bytes), `é`x26+`x` (53), `a`x51+`é` (53) | PASS | `RT2`: 52 bytes (ASCII and 2-byte) -> rc 0 and stored; every 53-byte name -> rc 1, `column name too long for PostgreSQL (63-byte limit): ask the owner how to name it`, no `column_action` row. Bytes are counted, not characters |
| RT-11 | Confirm a column action on a binding that is no longer confirmed | FAIL | Reproduction: confirm binding, `std actions suggest --binding B`, `UPDATE work.source_binding SET status='rejected'`, `std actions confirm --binding B --add-id-columns --in-place` in a pty. `RT9: exit 0`, row `status='confirmed', in_place_correction=true`. `confirm_action` calls `get_binding` but not `require_confirmed` (unlike `suggest`), so D8 ("nothing runs on a binding that is not confirmed") does not hold for the action. Severity: medium (a later write-back could read a confirmed action of a rejected binding). Fix: call `require_confirmed` in `confirm_action` |
| RT-12 | `writemode confirm` above or without detection | OWNER | Read of `confirm_write_mode` and `RT7`: `W` is stored with no comparison to `write_mode_detected`, and also when nothing was detected (`NULL`). The plan does not say. Severity: low (owner step, `apply` fails on the real DB). Owner decision: refuse a mode above the detected one, or allow |
| RT-13 | Events: missing or wrong | PASS | `action.suggest` (actor `std`/`system`, subject `binding`) on each suggest and none when the action is already confirmed (read); `action.confirm` / `writemode.confirm` one each, actor = `--actor`, `human`, `event_id` stored in the row (tests T01-T03, run, 29 passed); a refused confirm (no row key, no TTY, wrong text) adds none |
| RT-14 | SQL built by string concatenation | PASS | PostgreSQL: all values via `%s`; the only f-strings are ClickHouse `CHECK GRANT` statements whose names pass through `ch_ident` (backtick and backslash escaped); RT-04 shows hostile names work and do not change the grants |
| RT-15 | Owner gate bypass by writing stdwork directly | LIMIT | `0001_core.sql`: `GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA work TO std_app`. Anyone holding `STD_WORK_URL` can `UPDATE work.source_db SET write_mode = 'W'` (R -> W) or `column_action.status` with no event and no owner. Hostile code, not used by the diff, and the same for every owner-only table of P1-S03 |

DEFERRED (local): none. Not run: `mutation_gate.py` for this step (not requested in this round).

## STATE

Round 1 complete. Findings for the lead: fix RT-11 in `src/standard/bindings/actions.py::confirm_action`
(`require_confirmed(settings, binding_id)` before `get_binding`); OWNER items RT-06, RT-09, RT-12 need a plan change or owner decision.
Re-check round (if sent): re-run RT-11 only: `std-server run` the probe `test_rt_confirm_paths` (RT9 must exit non-zero).
