# P2-S01 red team, round 1

Branch impl/phases-0-3 at 3d90621 (IMPL), probes committed at the head. Server mode: tests and
probes ran only on the server clone via `srv-test.sh`; no `verify.sh`, no mutation gate, no push
(lead override). Graphs: not used (3 small files, read directly). Probes:
`evidence/P2-S01/redteam/test_rt_p2s01.py`; raw output: `redteam/raw/probes_run1.log`.

Re-run (I4): `srv-test.sh p2s01-rt-1 -q -p no:randomly -n 0 tests/contract/p2_s01` gave
`6 passed in 6.64s`.

Lead decisions, not findings: number 0011 instead of 0007; no `stdref/0005_embedding.sql`
(P2-S04 skipped); mutation gate and `verify.sh` not run.

**Verdict: PASS with 2 LOW findings (IMPL) and 1 LOW plan gap (OWNER).** No plan statement is broken;
the findings are validation holes the plan leaves open.

## Attacks

| ID | Attack | Result | Excerpt (own SQL on the container) |
|---|---|---|---|
| RT01 | DDL equals the plan: columns, types, NULLs, defaults, CHECKs, FKs, PKs, index, trigger, 6 actions, 6 added policy columns | PASS | all four tables `cols_equal=True`; `suggestion_value (value_id, tier)`; `BEFORE DELETE OR UPDATE ... FOR EACH ROW EXECUTE FUNCTION work.forbid_change()`; 6 actions present |
| RT02a | `UPDATE` / `DELETE` on `work.suggestion` as `std_admin` (superuser) and `std_app` | PASS | admin: `append-only table suggestion: UPDATE is not allowed`; app: `InsufficientPrivilege` (also TRUNCATE) |
| RT02b | grants not wider than other work tables | PASS | `model`, `suggestion`: `INSERT,SELECT`; `candidate_set`, `work_queue`: `INSERT,SELECT,UPDATE` (as `audit_item`, `merge_suggestion`); std_app DELETE/TRUNCATE refused everywhere; std_app cannot add an action |
| RT02c | wrong values: tier 4, bad `match_type`, unknown `model_key` | PASS | `CheckViolation` x2, `ForeignKeyViolation`; 0 rows left |
| RT03a | dims boundary | PASS | 4001: exit 1, message "...allow at most 4,000 dimensions", 0 rows, 0 events; 4000: exit 0 |
| RT03b | bad role, hostile key (`x'); DROP TABLE work.model;--`, newline) | PASS | argparse exit 2; SQL key stored literally (parameterised); newline key refused at the confirmation, 0 rows |
| RT04 | wrong / empty / EOF / padded / upper-case confirmation; no TTY; `--actor-type system`; no actor type; empty actor | PASS | confirmation: exit 1, `rows+=0 events+=0` each; no TTY: exit 3 `owner-only command`; empty actor exit 1 |
| RT05 | 4 concurrent registrations of one key | PASS | exits `[0,1,1,1]`, 1 row, 1 event, `orphan_events=[]` (event and row in one transaction) |
| RT06 | crash after the event, before the row (`dims=3000000000` on a reranker: int4 overflow in the INSERT) | PASS | exit 1, `new_rows=0 new_events=0`: the event rolled back |
| RT07 | `model.register` event matches the row | PASS | `RT03e ('d4000','d4000','human',{'dims':4000,'role':'embedder',...})`; `work.model.event_id` joins it |
| RT08 | tests: would a wrong implementation pass? | LIMIT | see S01-RT3 |

## Findings

| ID | Sev | Reproduction | Measured | Who decides |
|---|---|---|---|---|
| S01-RT1 | LOW | `std model register` (via `owner_run`) with: `--role embedder` and no `--dims`; `--dims 0`; `--dims -5`; `--role reranker --dims 9999`; `--role llm --dims 5000`; `--key ""` | all exit 0, rows stored (`RT03` lines: `enodims`, `e0`, `eneg`, `r9999`, `l5000`, key `''`) and `model.register` events written. The only check is `role = 'embedder' AND dims > 4000`. An embedder without dims or with dims <= 0 cannot get a `halfvec(<dims>)` table later; dims on a non-embedder contradicts the column comment "embedders only". A registered row is permanent (no command changes it) | IMPL: in `models.py::register`, require 1..4000 dims for an embedder, refuse dims for other roles, refuse empty key/family/served-name/licence |
| S01-RT2 | LOW | as `std_admin`: `TRUNCATE work.suggestion`; `UPDATE work.model SET licence='y'`; `DELETE FROM work.model` | all ALLOWED (`RT02` lines). The plan's trigger is row-level `UPDATE OR DELETE` only, so TRUNCATE is not covered (`decision_event` has a BEFORE TRUNCATE trigger, `value_mapping` too); `work.model` has no trigger although the command says "a registered model is never changed". `std_app` is blocked by grants | OWNER (plan): add `BEFORE TRUNCATE` to `suggestion_append_only` and an append-only trigger on `work.model`, or accept that the owner role is trusted |
| S01-RT3 | LOW | read `tests/contract/p2_s01` | T01 tests only `std_admin` on one row; T03 is a subset check; no test reads the columns, CHECKs, FKs, index, grants, `candidate_set`, `work_queue` or the 6 policy columns; T02 never checks that a failed command leaves 0 events except for dims and no-TTY; event and row atomicity is untested. A migration that omitted `candidate_set`, the index, or the std_app grants would still pass all 6 tests. The tests match the plan's T01-T03 text, so this is a plan limit, not a hidden skip (no skip, no xfail, no assertion weaker than the plan) | OWNER (plan: more tests) or accept |

## DEFERRED (local)

None. The step needs no GPU, libpostal or owner database.

## Totals

10 pass, 0 fail, 1 limit, 0 owner-blocking (2 LOW IMPL/OWNER findings listed above), 0 deferred.
Guards: see the commit message.
