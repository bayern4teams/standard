# P1-S04 progress

## Implementer

Graphs: none used (graphify and graft not built here; codebase-memory not needed): P1-S03 files
(`confirm.py`, `detect.py`, `cli.py`) were read directly.

### STATE (implementer, 2026-11-12)

Done: `src/standard/bindings/actions.py`, `stdwork/0007_action_suggest.sql`, CLI (`writemode`,
`actions`, `writeback apply` guard), `tests/unit/test_bindings_actions.py`. Server clone B:
`b-s04-impl-1.log` at 9760cf8: `455 passed in 120.99s` (15 p1_s04 + unit). Regression
`b-s04-impl-2.log` (p1_s03 + p1_s01): `1 failed, 25 passed in 2081.14s`, the failure is the
gpu-marked P1-S03 T06 (no model endpoint). Guards: 8 of 8 pass once the `tests/pending.txt` change
is committed (`check_contract_untouched` only objects to an uncommitted pending.txt).
Last change after run 1 (ee31c6b): the ClickHouse `CHECK GRANT` call moved into a local helper for
the SQL guard. Running: `b-s04-impl-3.log` (p1_s04 + unit at the final commit). Next: read
`tail -n 30` of it, then done.

Choices the implementer took (the lead may overrule):

1. `confirm.py` of P1-S03: `_get` -> `get_binding` and `_typed` -> `typed` (public, reused by
   `actions.py`, F5); `SELECT_SQL` gained `row_key`, `data_type`, `db_kind` at its end.
2. Bound tables of a database = tables of its bindings that are not rejected. No bound table
   gives `D` (nothing shows the user may write).
3. ClickHouse detection uses `CHECK GRANT` (roles, wildcards and `GRANT ALL` are resolved for the
   app user) instead of reading `system.grants`; the three privileges are the plan's.
4. `require_write_mode(settings, db, allowed)` reads only stdwork and raises for `R` with the
   plan's message; a database with no confirmed mode raises a second message (confirm first).
   `std writeback apply --binding ID` runs the guard, then prints "not implemented" (exit 2):
   P1-S08 builds the write.
5. `std actions suggest` needs a confirmed binding. A confirmed column action is not suggested
   again. `std actions confirm` needs `--add-id-columns` (always on) and an existing suggestion;
   `--in-place` is refused before the prompt (no_row_key: the #128 message; other reasons:
   `not_atomic`, `not_postgres`, `not_text`, each named in the message).
6. In-place text-like types: `text`, `character varying`, `character` (not json, jsonb, arrays).
7. `writemode.confirm` has subject `source_db` / the database name, payload mode and detected mode;
   `action.suggest` and `action.confirm` have subject `binding` / the binding ID.

## Test writer

Graphs: codebase-memory `search_graph` used once (found `vocab.require_owner`,
`db/ident.std_column_names`, P0-S03 T05); graphify and graft have no build in this worktree, so
`cli.py`, `tests/support/`, `tests/contract/p1_s03/` were read directly.

### STATE (tests finished, 2026-11-12; nothing is running on the server)

Worktree `/home/bayern/Projects/standard/.claude/worktrees/agent-a469efcfbf04decf5`, branch
`worktree-agent-a469efcfbf04decf5` (fast-forwarded to `impl/phases-0-3` at `dec1871` by the first
session).

Done:

- `tests/pending.txt`: line `P1-S04`.
- `tests/contract/p1_s04/`: `p1_s04_world.py` (helpers), `test_p1_s04_writemode.py` (T01 and
  `writemode confirm` owner-only), `test_p1_s04_mode_r.py` (T02), `test_p1_s04_actions.py` (T03,
  T04), `MUTATE.txt` (`src/standard/bindings/actions.py`, `P1-S04-T04`). Ruff clean.
- Server runs in clone `~/std-run/standard-b`: run 1 at 9697aec (`b-s04-1.log`, 15 failed), the
  probe of the lines the tests did not reach (`b-s04-probe1.log`, 3 passed), run 2 at 1e5eef8
  (`b-s04-2.log`, `15 failed in 36.87s`). All 15 fail with "not implemented in this version".
  The three assumptions of the first session hold (TESTS_FAIL.md, probe table).
- One test defect fixed: `pg_sessions` samples before it checks the stop flag (choice 10).
- `evidence/P1-S04/TESTS_FAIL.md`.

Guards: `bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"` exit 0, all
8 guards pass (run on the staged tree of the WIP commit that holds this text; base 3bd0067).

Final `TEST P1-S04` commit made by the lead on `impl/phases-0-3` (2026-11-12; the WIP commits were
cherry-picked from the worktree branch). `scripts/verify.sh --cloud --step P1-S04` was not run (SPEED-1).

Left on the server (created by this step, not deleted, H2): `~/std-run/probe-s04/` (one probe
file), `~/std-run/std-b-s04.bundle`, the logs `~/std-run/b-s04-*.log` and `.exit`. Clone B had
modified `evidence/P1-S02/*.json` files from another run; they were left as they were and did not
block the checkout (no stash).

### Choices the plan leaves open (each taken with the recommendation; the lead may overrule)

1. **"Bound table"** = the table of a binding. Every test confirms its bindings, so the tests hold
   whether suggested bindings count or only confirmed ones (other option: pin one reading).
2. **Owner-only confirmation texts** (after `type exactly: `): `confirm writemode <name> <mode>`;
   `confirm action <binding_id> add-id-columns` and
   `confirm action <binding_id> add-id-columns in-place`. Options: `--actor NAME --actor-type human`
   as in P1-S03.
3. **`actions confirm --add-id-columns` without `--in-place`** confirms the row with
   `in_place_correction = false` (T03 uses it after the #128 refusal).
4. **Where the reason is**: the plan names no column for it; the test requires `no_row_key` in the
   output of `std actions suggest` only (other option: also in the event payload).
5. **T02, PostgreSQL**: a session that ends leaves pg_stat_activity, so the test samples the view
   every 10 ms while the command runs, proves with its own marker session that the sampling saw
   the user, and also compares the table's columns and rows. Transaction control, `SET`, `SHOW`
   and a server-side cursor over a SELECT count as "nothing but SELECT". ClickHouse:
   `system.query_log` rows of the user (`QueryStart` and `ExceptionBeforeStart`) must all have
   `query_kind = 'Select'`.
6. **ClickHouse "full grants"** = exactly the plan's three grants plus `SELECT` on the source
   database (other option: `GRANT ALL`); "read-only" = `SELECT` on the source database only.
7. **`detect` never sets `write_mode`** and records no `writemode.confirm` (asserted in T01).
8. `action.confirm` has `subject_id` = the binding ID as text, and `column_action.event_id` points
   at it; `writemode.confirm` is the event `source_db.write_mode_event_id` points at.
9. Extra tests beyond the table, from the plan's prose: member of the owner role, one of two bound
   tables, ClickHouse partial grants, `writemode confirm` and `actions confirm` owner-only,
   in-place true with a key, false for json_array and ClickHouse, the 52-byte boundary in T04.
10. **`pg_sessions` takes at least one sample** (it samples, then checks the stop flag), so a
    command that ends before the thread has connected still shows the marker session (other
    option: wait for the first sample before the block starts).

### What the implementer must know

- CLI: `std writemode detect --db NAME`; `std writemode confirm --db NAME --mode D|W|R --actor NAME
  --actor-type human`; `std actions suggest --binding ID`; `std actions confirm --binding ID
  --add-id-columns [--in-place] --actor NAME --actor-type human`; `std writeback apply --binding ID`.
  `NAME` is the `.env` block name in lower case (`testpg`, `testch`).
- The owner-only commands print `type exactly: <text>` and exit 3 with
  "owner-only command: run it yourself in a terminal" without a terminal; the texts are in choice 2.
- T02 runs `std writeback apply` (a P1-S08 command) in P1-S04: it must call
  `require_write_mode(db, {'D','W'})` before anything else and exit non-zero with the R message.
  In mode R the app user may show only SELECT, SHOW, SET, transaction control and cursor
  statements on PostgreSQL, and only `query_kind = 'Select'` on ClickHouse.
- `std actions suggest` prints the reason `no_row_key`, stores a `work.column_action` row with
  `status = 'suggested'`, and stores nothing when the name is too long (exit non-zero, P0-S03
  message). `actions confirm` sets `status = 'confirmed'`, `event_id` = its `action.confirm` event
  (`subject_id` = the binding ID as text); a refused `--in-place` changes nothing and records no
  event.
- The tests import nothing from `standard.*` (03 §2); no module or function name is fixed by them
  but `src/standard/bindings/actions.py` (MUTATE.txt).

### Open questions for the lead

1. `work.column_action.event_id` is `NOT NULL`, and the plan names no event for a suggestion (only
   `action.confirm`). Which event does a suggested row point at? Options: (a) a new action type
   `action.suggest` in a stdwork migration, as `binding.suggest` (recommended); (b) the binding's
   `binding.confirm` event; (c) no row before the confirm (the tests refuse this: they read the
   suggested row). The tests accept (a) and (b); they only require that a suggestion records no
   `action.confirm`.
2. The plan gives the reason `no_row_key` no home (choice 4: the tests read it in the output of
   `std actions suggest`). Options: output only (now); also in the event payload.

Lead decisions (2026-11-12, owner away; recorded in `cloud/HANDOFF.md`):

1. (a): a new action type `action.suggest`, added by stdwork migration `0007`; a suggested
   `work.column_action` row points at that event.
2. Output only: `no_row_key` is printed by `std actions suggest`, as the tests require.

## RT-11 fix (implementer)

- Fix: `src/standard/bindings/actions.py::confirm_action` calls `require_confirmed` before `get_binding`. Other entry points: `suggest` already did; `detect_write_mode`, `confirm_write_mode` and `require_write_mode` work per database, not per binding, so they have no binding to check.
- Test: `tests/regression/p1_s04/test_rt11_confirm_action_needs_confirmed_binding.py` (reuses the contract helper module by import).
- Before (commit 282ed26, log `~/std-run/b-s04-fix-1.log`): `assert 0 != 0` ... `column action confirmed (in_place_correction=true)`, `1 failed`.
- After (commit 7f46df6, log `~/std-run/b-s04-fix-2.log`, exit 0): `tests/contract/p1_s04 tests/unit tests/regression/p1_s04`: `456 passed`.
- Not changed: RT-06, RT-09, RT-12, RT-07, RT-15 (OWNER / LIMIT).
