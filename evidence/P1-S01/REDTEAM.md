# P1-S01 red team, round 1

Tested head: `68a9a936f` plus my probe commits (server clone B, via `srv-test.sh`). Graphs not used: the step is one SQL migration
(`src/standard/migrations/stdwork/0004_bindings_values.sql`, `stdref/0008_public_api_std_app.sql`), read directly. The
databases are tested at head (all migrations, 0001-0017 stdwork), which is what every later step uses.
Probe file: `evidence/P1-S01/redteam/test_rt_p1s01.py` (ruff clean). Raw output: `evidence/P1-S01/redteam/raw_probe_output.txt`
(run b = all probes; run d = the two probes whose query I fixed and re-ran: close semantics and seed).

Verdict: **PASS** for the step's contract and every listed attack. Two plan-level gaps (OWNER) and four low notes below.

## Re-run

| Check | Result |
|---|---|
| `tests/contract/p1_s01` + `tests/unit/test_match_policy_view.py test_events.py test_public_api_sql.py test_migrate.py` | `51 passed in 64.14s`, 0 skipped, 0 xfail |
| Tests read for weakening | T01-T05 assert the phase text (CHECK, close-only trigger, partial unique index, 12 seeded rows). T02 accepts `FeatureNotSupported` for TRUNCATE: owner decision 2026-11-15 (option a); the statement trigger still holds, see RT-DATA-03 via CASCADE. Unit-test edits in 0be281c (`test_events` filters by action; `test_public_api_sql` expects `std_app` EXECUTE = True) follow decisions SEED-EVENTS and P0-S15-Q (3): not a weakening. |

## Attacks

| ID | Attack | Result | Excerpt |
|---|---|---|---|
| RT-DATA-03 | As `std_admin` and `std_app`: UPDATE (non-close), DELETE (also with `WHERE false`), TRUNCATE, `TRUNCATE ... CASCADE` from `observed_value`, `source_binding`, `source_db`, `decision_event`, on `value_mapping` and `match_policy_version` | PASS | admin: `ERR RaiseException: append-only table value_mapping: TRUNCATE is not allowed` (cascade), `... match_policy_version: TRUNCATE is not allowed`; app: `ERR InsufficientPrivilege`; `rows_changed=False` in all 26 cases |
| RT-DATA-06 (concurrent) | 12 threads insert a current mapping for the same value | PASS | `ok=1 current_rows=[(1,)]`, losers `UniqueViolation` |
| RT-SQLI / hostile values | NUL, quote, `;--`, newline, bidi, emoji in identifiers; random text values of 3 000, 100 000, 1 000 000 chars into `observed_value`, `raw_variant`, `raw_cell` keys | PASS | NUL: clean `DataError`; others `OK rowcount=1` (0006 hash keys close the btree row limit) |
| RT-PRIV (D1, own SQL) | `has_table_privilege('std_app', ...)` for the 10 new objects; `std_app` on stdref: CREATE, INSERT into views, EXECUTE list | PASS | no DELETE/TRUNCATE anywhere; `match_policy_version` and `candidate_rejection` have no UPDATE; stdref: `[('public_api','resolve',True)]` is the only EXECUTE; `CREATE TABLE public_api.x`: `permission denied for schema public_api`; view INSERT refused |
| RT-SEED (D1, own SQL) | Seed events and policy | PASS | events `(min 1, max 12, count 12, distinct subjects 12)`, all `policy.change/system/system`; identity `(12, True)` so the next event is 13; 12 policy rows, `error_target` 0.01, `audit_rate` 0.05; the 12 types equal `ref.entity_type`; no `applies_to_ref` event lacks an outbox row (0) |
| RT-STEP-1 | `value_mapping` closed with a `valid_to` earlier than `valid_from`, or `'infinity'`, as `std_admin` | OWNER (F1) | `valid_to '1970-01-01'` and `valid_from - 1 day` both `OK rowcount=1`; `'infinity'` `OK`; `CHECK valid_to>=valid_from` count `[(0,)]` |
| RT-STEP-2 | `raw_variant` of binding A pointing at a value of binding B; `raw_cell.part_value_ids` of nonexistent ids | OWNER (F2) | both `OK rowcount=1` |
| RT-RULE-10 | `std_app` inserts `match_policy_version` rows: version gap 99, event of another action, `error_target` 0.999, `enabled_tiers` `{}` and `{9,9}`, unknown type, version 0 | LIMIT (F3) | all `OK rowcount=1`; current `skill` policy became `(102, 0.01, [9, 9])` |
| RT-STEP-3 | Other value checks: `occurrences = -5`, `context_hash = 'garbage'`, `delimiter = ''` with `delimited`, delimiter on `atomic`, `confirmed` without `entity_type`, two `running` runs per binding, `column_action` with equal id and status names | LIMIT (F4) | all `OK`; only `delimited` with NULL delimiter is refused (`source_binding_check`) |
| RT-LIMIT-01 | Superuser `SET session_replication_role = replica`, then `DELETE FROM work.value_mapping` | LIMIT | `OK`; `std_app`: `permission denied to set parameter "session_replication_role"` |

## Findings

All severities are for the plan SQL, which the migration copies exactly; the implementer did not deviate.

- **F1, medium, OWNER (plan change).** `value_mapping` has no `CHECK (valid_to IS NULL OR valid_to >= valid_from)`. The close-only trigger lets any `valid_to` pass, so a closed row can end before it starts or at `infinity`. Time-travel reads ("mapping valid at t", undo in P1-S10, 5% audit) can then match zero or two rows. Reproducer: probe `test_rt_close_semantics`, or `UPDATE work.value_mapping SET valid_to = valid_from - interval '1 day' WHERE mapping_id = 2`. Fix: add the CHECK in a new migration (or a trigger test `NEW.valid_to >= OLD.valid_from`).
- **F2, medium, OWNER (plan change).** `raw_variant.binding_id` is not tied to its value's binding, and `raw_cell.part_value_ids` has no foreign key (array). A buggy stream can write cross-binding or dangling ids and the write-back join (P1-S09) then sends a wrong ID. Reproducer: probe `test_rt_integrity_gaps`. Fix: `UNIQUE (value_id, binding_id)` on `observed_value` plus a composite FK from `raw_variant`; for `raw_cell` a check query in P1-S02 tests.
- **F3, low, LIMIT.** The database does not tie `match_policy_version` rows to a `policy.change` event, nor does it check `enabled_tiers` or the entity type. `std_app` holds INSERT by design, so the rule "policy changes only through `policy approve`, `audit pause`, `audit resume`" (RT-RULE-10) rests on app code. Re-check it at P2-S10 with a DB scan of event actions per policy row.
- **F4, low, LIMIT.** No CHECK for `occurrences > 0`, an empty delimiter, a delimiter on a non-delimited format, `context_hash` shape, and no partial unique index for one `running` run per binding. The last one matters for RT-DATA-06: the "one run is refused" guarantee is app-level and must be tested at P1-S06.
- **Note, closed at head.** In `0004` alone `TRUNCATE work.match_policy_version` is not trapped (the plan SQL has only the row trigger); `0017_records_no_truncate.sql` closes it, and RT-DATA-03 passes at head.
- **Note, pre-existing P0.** `std_app` can SELECT 16, INSERT 14 and UPDATE 13 `ref.*` tables in stdref (0001 grants, not this step). Out of scope here; P0-S15 owns it.

## DEFERRED (local)

None: no attack needs the GPU, libpostal or the owner's databases.
