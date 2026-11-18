# P3-S10 red team, round 1

Head tested: a77cc80 (pending.txt empty). Method: `srv-test.sh` run of `tests/contract/p3_s10` once, then own SQL on a
scratch `postgres:17` container (`rt-p3s10-pg`, removed afterwards) with stdwork 0001 to 0017 applied in order. Graphs:
not used (SQL catalog and the step's own files were enough). Raw outputs: `evidence/P3-S10/redteam/round1/`.
Not run: `verify.sh --cloud --step P3-S10` (the lead limited this round to the contract folder).

## Re-run (I4)

| Check | Result |
|---|---|
| `tests/contract/p3_s10 -q -p no:randomly` on the server | `1 failed, 12 passed in 46.04s`; the one failure is T04 (`G-SRC: no SRC_<NAME>_* block in the repository's .env`), the owner gate. T01 to T03 pass (`pytest_p3_s10.txt`). |

## Findings

| ID | Severity | Finding | Evidence |
|---|---|---|---|
| F1 | medium | `work.write_history_key` (the ID/status write-back record with `old_entity`/`new_entity`, used by undo; the other half of "write-back with old/new value", D35) has a DELETE guard (`write_history_key_append_only`, 0009) but no TRUNCATE guard. 0017 closes this gap for three sibling tables but not here, and T03 does not look (the plan names `write_history` only). A superuser empties the undo record, while `write_history` is protected. Needs a plan decision (add the table to T03) plus a trigger: OWNER if the plan stays as is. | `BEGIN; TRUNCATE work.write_history_key; ROLLBACK;` as std_admin: `TRUNCATE TABLE` (probe_admin.out A1). `pg_trigger` summary for it: no TRUNC (probe_catalog.out). |
| F2 | low | Other record-like tables the plan does not call append-only are unguarded: `audit_item`, `review_item` (TRUNCATE ran as admin, A5), `ref.entity_redirect` and `ref.entity_split` (merge/split trail in stdref; `std_app` has UPDATE, stdref 0001 grants). Their history is also in `decision_event`, so no record is lost. Note for the plan, no action in this step. | probe_admin.out A5; `GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA ref TO std_app` (stdref/0001_core.sql). |
| F3 | low | T02 reads the answer of `std entity at` key-agnostic: "an integer anywhere in the JSON". At t0+ and t1+ the test does not check that later events are absent, so a `std entity at` that lists all events at every date passes both (entities are checked, events are only required to be present). Plan is silent on the JSON shape (owner item 4), so this is a limit of the test, not of the plan. | `test_p3_s10_lifecycle.py` asserts `row0["event_id"] in ints0` and `review_event in ints1`, no `not in`. |
| F4 | low | Docs: commits d16b4a1 and 2b13d73 carry `Docs: none, internal migration`. ARCHITECTURE.md and TECHNICAL_IMPLEMENTATION.md do not exist yet (only README.md in the root), so the guard list of the records is documented nowhere but the SQL comments and `progress.md`. | `ls *.md`: AGENTS.md CLAUDE.md README.md |

## Attacks

| Attack | Verdict | Raw excerpt |
|---|---|---|
| All five T03 tables, `std_app` and `std_admin`, UPDATE, DELETE, TRUNCATE | PASS | pytest: 10 T03 cases passed. Catalog: `decision_event`, `match_policy_version`, `suggestion`, `write_history`, `value_mapping` all show `TRUNC` (row triggers on UPDATE/DELETE; value_mapping statement trigger DEL/TRUNC). `std_app`: no DELETE or TRUNCATE on any `work` table except `writeback_pending` DELETE (not a record table); UPDATE only on `value_mapping` among the five. |
| TRUNCATE ... CASCADE through a parent (`write_batch`, `source_binding`, `action_type`) | PASS | `ERROR: append-only table write_history / value_mapping / decision_event: TRUNCATE is not allowed (design.md D35)` (BEFORE TRUNCATE fires on cascaded tables; stderr is shown one heading late in `probe_admin.out`). |
| `std_app` bypass: `SET session_replication_role`, `ALTER TABLE ... DISABLE TRIGGER [ALL]`, `DROP TRIGGER`, `DROP/ALTER TABLE`, `CREATE OR REPLACE FUNCTION work.forbid_change`, `CREATE TABLE`, `SET ROLE/SESSION AUTHORIZATION std_admin`, `COPY ... TO PROGRAM`, `ON CONFLICT DO UPDATE` on `match_policy_version` | PASS | `permission denied to set parameter "session_replication_role"`, `must be owner of table suggestion` (x3), `must be owner of table write_history` (x2), `permission denied for schema work`, `permission denied to set role "std_admin"`, `permission denied for table match_policy_version` (probe_app.out). Tables and function are owned by `std_admin`; `std_app` has no CREATE on `work` or the database. |
| `std_admin` (superuser) disables the trigger or sets `session_replication_role = replica`, then TRUNCATE | LIMIT | `ALTER TABLE work.suggestion DISABLE TRIGGER ...; TRUNCATE` ran; `SET LOCAL session_replication_role = replica; TRUNCATE work.decision_event CASCADE` ran (A6, A7). A superuser owns the database and can also DROP a table (the diff uses none of this). Records are protected against the app role and accidental statements, not against a deliberate superuser. |
| Migration 0017 idempotency | PASS | The runner records the SHA-256 and skips applied files (`db/migrate.py::check_unchanged`). A raw second run on a database that has the triggers: `ERROR: trigger "write_history_no_truncate" for relation "write_history" already exists`, rolled back with `-1`; same convention as every earlier file (none uses `IF NOT EXISTS`). |
| `work.forbid_change()` reuse | PASS | One function, owner `std_admin`, not SECURITY DEFINER, no extra grant (probe_catalog.out); the message names table and operation: `append-only table write_history: TRUNCATE is not allowed (design.md D35)`; 0017 triggers are statement-level, fire on empty tables too. |
| Roles | PASS | `std_app`: not super, no createrole, no bypassrls, member of nothing; `std_admin` super. |
| T03 test strength | PASS | Rows are planted first (`before[0] >= 1`), error text must match the rule (`permission denied|append-only|only closing`), row fingerprint (count + md5 of all rows) compared afterwards, closing UPDATEs of `value_mapping` are excluded by design (four non-closing UPDATEs, including re-opening and moving `valid_to`). Would fail on a missing 0017 (was seen failing in 3 of 10 before it: TESTS_FAIL.md). |
| T01/T02 as tautologies | PASS (see F3) | T01 asserts release status `validated`, 0 GETs, folder list, `release_check` row, mapping snapshot equal after the job and after the apply, diff and impact item sets equal to the planted plan values, and one `review.approve` event per affected value. T02 computes the valid mapping at each date by its own SQL rule and asserts the entity set per date. A wrong S01 to S07 (applies changes without a decision, ignores `--date`, drops the event) fails them. Weak spot: F3. |
| `tests/pending.txt` empty, T04 excluded like P0-S17 | PASS | `wc -c tests/pending.txt` = 0 (`git show a77cc80`: `-P3-S10`, file now empty, harness reads it without error; the run above had it empty). `scripts/verify.sh` full: `-m "not full_verify"`, no-gpu and cloud: also `not full_verify`; stage 6 runs `-m full_verify` with `STD_VERIFY_NESTED=1` (P0-S17 T03 uses the same marker and handling). Run directly, T04 fails with the gate message, so it is not hidden and not a skip. |
| Exit is "green except my gates", nothing hidden | PASS | 12 of 13 pass; the one failure is T04 (G-SRC owner gate); no `skip`, `xfail` or `pending` left for this step (`tests/pending.txt` empty). |
| Refdb cache key change (new ~40 GB volume) | PASS | Server had 54 GB free (`df`), the run built or reused the volume within 46 s total; no disk problem. |
| DEFERRED (local) | DEFERRED | T04: `bash scripts/verify.sh --acceptance` (needs the owner's `.env` G-SRC block, the models and `tests/acceptance/`, none exists in cloud). |

## Owner items noted, not counted

T01 on a fresh stdref (the plan says "full `refdb_loaded`"); `release/daily.py` stops after the load (T01 runs diff, impact, apply itself);
`value_mapping` UPDATE for closing is by design (a `std_app` UPDATE with `valid_to = now()` can close every current mapping at once, without
a new row: the plan's "UPDATE fails" cannot mean it); T04 "check-only" mode and `tests/acceptance/` undefined (verify.sh `--acceptance`
runs a folder that does not exist, pytest exit 4).

## Counts

Round 1: 8 PASS, 0 FAIL, 1 LIMIT, 0 OWNER, 1 DEFERRED; findings F1 medium (owner if the plan keeps the five-table list), F2 to F4 low.
