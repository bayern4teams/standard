# REDTEAM P1-S04, round 4 (re-check of RT-11)

Head under test: 521460a (plus this report). Verdict: **PASS**. RT-11 is fixed. No new finding at
high or medium severity; one low finding (RT4-L1, read only). Count: 7 pass, 0 fail, 1 limit, 0 owner (RT-06, RT-09 closed earlier
or owner-decided, not re-opened here), 0 deferred.

Graphs: not used (only `actions.py`, `confirm.py` and the write-back entry points were read directly).
Runs on the test server, clone B, via `srv-test.sh`. Probe: `evidence/P1-S04/redteam/test_rt_round4.py`
(committed, ruff clean; logs on the server `~/std-run/rt4d.log`, `rt4e.log`).

RT-11 history: `7f46df6` added `require_confirmed(settings, binding_id)` to
`src/standard/bindings/actions.py::confirm_action` (after `require_owner` and the actor check, before the
connection); regression test `tests/regression/p1_s04/test_rt11_confirm_action_needs_confirmed_binding.py`.

| ID | Attack | Result | Evidence |
|---|---|---|---|
| R4-0 | Re-run `tests/contract/p1_s04` + `tests/regression/p1_s04` + `tests/unit/test_bindings_actions.py` + `tests/unit/test_bindings_detect.py` with `--runxfail` | PASS | `rt4e.log`: `55 passed in 273.11s`, exit 0, no skips (the docker `404 No such container` lines are testcontainers teardown after the summary, exit code 0) |
| R4-1 | RT-11 own reproducer: confirm binding, `actions suggest`, set binding `rejected` then `suggested` by SQL, `actions confirm --add-id-columns --in-place` in a pty; then `actions suggest`; then `writeback apply` after a later reject of a confirmed action | PASS | `R4-1 rejected: exit=1 row_unchanged=True events=0 msg='...binding not confirmed...'`; same for `suggested`; `suggest exit=1` both; control (binding back to `confirmed`): `exit=0 ... status 'confirmed', event_id 16, events=1`; `writeback apply after reject: exit=1 'error: binding not confirmed: binding 1 is rejected'` |
| R4-2 | Mode R (plan attack T02): owner sets R after detect said `W`; then `writemode detect` again; `writeback apply`, `plan`, `apply --pending`, `apply --chunk-rows 1`; source table content and columns compared before/after | PASS | `R4-2 after detect: write_mode=R detected=W` (detect does not lift R); `apply`/`plan`/`--chunk-rows 1`: `exit=1 'error: database testpg is read-only (mode R); results stay in stdwork'`; `--pending`: exit 0 `no binding is waiting for write-back` (nothing pending, no write); `pg_table_state` equal. Read: every source write path goes through `ddl.load` -> `require_write_mode`; `propagate` skips modes other than D/W |
| R4-3 | Plan attack T03 variants: no key, unique index on a nullable column, composite PK containing the bound column, partial unique index (`WHERE id > 5`) | PASS | `suggest`: `in_place_correction=false (no_row_key)` for nokey, nullable, partial; `(bound_column_in_row_key)` for the composite PK; `actions confirm --in-place` exit 1 with `in-place correction needs a primary key or unique NOT NULL key (#128); ask the DBA to add one` (composite: `... not possible ... (bound_column_in_row_key). Fix: confirm without --in-place`); row stays `suggested`, `in_place=False` |
| R4-4 | Plan attack T04 and hostile identifiers: name length 52/53 bytes, 12 x 4-byte emoji (60 bytes), 10 x (50 bytes), column `sk"il;DROP TABLE x;--'` | PASS | a52: exit 0; a53: exit 1 `column name too long for PostgreSQL (63-byte limit): ask the owner how to name it`, no row; emoji 60 bytes: exit 1; emoji 50 bytes: exit 0, names <= 63 bytes; hostile: exit 0, stored names `sk"il;DROP TABLE x;--'_std_id` (stored, never executed; apply quotes with `pg_ident`) |
| R4-5 | Concurrency: six parallel `actions suggest` on one binding; a second `suggest` after the owner confirmed (not in place) | PASS | `exits=[0,0,0,0,0,0] rows=1`; after confirm with `in_place=False`, `suggest` leaves `status confirmed, in_place_correction False, event_id 21` unchanged; D1 own SQL: `decision_event` of that `event_id` = `('action.confirm', '1')` |
| R4-6 | D1 direct checks with own SQL | PASS | `work.column_action` and `work.decision_event` read as `std_admin` in R4-1 and R4-5: the stored `event_id` is the `action.confirm` event of the binding; no `action.confirm` event exists for the refused attempts (`events=0`) |
| RT4-L1 | Race in `suggest` (read only, not run): `UPSERT_SQL` has `ON CONFLICT DO UPDATE` with no `WHERE status <> 'confirmed'`. If an owner `confirm` commits between `suggest`'s `ACTION_SQL` read (status `suggested`) and its upsert, the upsert overwrites `in_place_correction` and `event_id` of the confirmed row while `status` stays `confirmed` | LIMIT | Needs an owner typing a confirmation inside a window of milliseconds of a `suggest` run; the diff itself never runs both together. Severity: low. Fix if wanted: add `WHERE work.column_action.status <> 'confirmed'` to the upsert |

Tests checked: the RT-11 regression test asserts a non-zero exit, the `binding not confirmed` text, the row unchanged and no
`action.confirm` event (matches the fix; its expected values come from the plan's D8, not from code output); no skip, no `xfail`.

DEFERRED (local): none.

## STATE

Round 4 complete. RT-11 fixed and verified. Probe committed (ruff clean).
