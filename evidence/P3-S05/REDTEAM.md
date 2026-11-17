# P3-S05 red team, round 1

Head tested: 38f1312 and later (server clone B, contract run at 38f13127; probes at a342185e, same `src/`).
Code lookup: graphs not used (the diff is 4 small files, read directly). No migration in the step.
Raw outputs: `redteam/contract-run.log`, `redteam/probe-1-out.log`, `redteam/probe-2-out.log`; probe source `redteam/rt_probe.py.txt`
(copied into `tests/contract/p3_s05/` on the server for the run only, removed after; not in the repo's tests).
Totals: 9 pass, 3 fail, 1 limit, 4 owner, 1 deferred.

| # | Attack | Result | Evidence |
|---|---|---|---|
| 1 | Re-run `tests/contract/p3_s05` on the server | PASS | `exit=0 ... 11 passed in 41.99s` (`redteam/contract-run.log`). No skip, xfail or weak assertion found; T02/X05/X06 each start with a successful control merge. |
| 2 | Chain A->B then B->C | PASS | statuses `merged, merged, active`; `resolve(A)=resolve(B)=13=C`; a1 history `(4 tier0.alias closed) (8 propagation closed, event 18) (13 propagation current, event 19)`; ext map of C holds concepts 4 and 8 `via merge` event 19, rows of A and B closed with `valid_to` = next `valid_from` (no gap). One event per merge (18, 19). |
| 3 | Idempotent: `events apply` twice, re-run the same merge, merge C->A over a chain | PASS | snapshot unchanged after two applies; re-run `error: entity 4 is merged, not active. Fix: ...` exit 1. |
| 4 | Refusals: self, missing from/into, 10^25, deprecated/proposed/rejected/split on either side, A or B with its own redirect, `--actor-type agent`, no `--actor` | PASS | all exit 1 (exit 2 for missing option, exit 3 for non-human), each message names a fix; `merge events` count 0 after them. |
| 5 | Own SQL on the claims (D1): redirect row, `A.status`, `B.version`, mappings closed and re-opened, ext map | PASS | p03/p06: `('merged',1) ('active',2)`; redirect `(4,8,event 18)`; B current ext rows `(8,8,seed)`, `(8,4,merge)`; a mapping history of the chain (row 2). Mapping close and insert are in one work transaction with the event. |
| 6 | Concurrency: four merges at once (A->B, B->A, A->C, B->C) | PASS | `ab` and `bc` exit 0, `ba` and `ac` refused (`entity 8 / 4 is merged`); no deadlock (the applier lock serialises them); redirects `(4,8) (8,13)`; outbox all applied. |
| 7 | Hostile `--reason` (`'; DROP TABLE ...`, emoji, RLO, `%s`, `%(x)s`, `{}`) | PASS | exit 0, stored verbatim in `decision_event.reason`, table intact (`count 1`). |
| 8 | `tests/unit/test_cli.py` edit (stub `entity merge` -> `entity split`) | PASS | harmless: the same swap P2-S09 made; `entity split` is not in the built list in `cli.py::main`, so it still exits 2; `entity_command` is reached only by `merge`. |
| 9 | Tests vs plan text | PASS | T01 to T04 assert what the plan says; expected values come from planted input and the plan's rule. `MUTATE.txt` lists no module, so `merge.py` has no mutation coverage (owner item, row 17). |
| F1 | Cycle/duplicate merge while an earlier `entity.merge` is still pending (kill, failed apply) | **FAIL, high** | The rules are checked against applied state only. A trigger that makes event 18 (A->B) fail stands in for a kill between `work.commit()` and the apply. Then `merge B->A` passes `check` (both still active), records event 19 and moves the mappings. After the cause is fixed: `events apply` exit 1 `event 19 failed: MergeError: entity 4 is merged, not active`; outbox `(19, None, attempts 1) (20, ...)`, every later event is blocked (stop at first failure; a later `merge Y->C` also exits 1 and leaves event 20 pending with Y's mappings already moved). End state: redirect `4->8` only, **5 current mappings point to merged A (4)**: a1 history `(4 closed) (8 closed) (4 propagation current)`. No command cancels event 19. Cause: `entities/merge.py::merge` calls `check` before `events.record` without looking at unapplied `entity.merge` events; the mapping move is committed at record time. |
| F2 | Failed apply leaves the work side moved | **FAIL, medium** | Same trigger, one merge: exit 1, `A active, B active, redirects 0`, a1 `(4 closed) (8 propagation current)`: mappings on B while A is not merged and no redirect exists, until `std events apply` succeeds. The plan says one event applied through the outbox, mappings reference its event; the work-side move is not atomic with the ref side. Recoverable if the cause is transient (F1 shows it is not always). |
| F3 | Relation between A and B | OWNER (low) | A `parent` B planted: after the merge `public_api.entity_relation` shows `(8,'parent',8)`, a self-loop in the public contract. Relations are not re-pointed or checked; the plan is silent. A consumer walking `parent` would loop. Decision: refuse, drop, or leave. |
| F4 | needs_review/ambiguous mappings and rejections that name A | OWNER (low) | `candidates` of the current a4 mapping still name merged entity 4 (`[{'entity_id': 4,...}]`); `work.candidate_rejection` rows of A are not moved (tier 0 keys them by the survivor id, so a value rejected for A can match B). Review accept resolves through `public_api.resolve` (`review/queue.py` `LIVE_SQL`), so no wrong id is written (read, not run). Plan names only `entity_id = A`. |
| F5 | Odd option values | **FAIL, low** | `--reason "   "` is accepted (stored as three spaces; exit 0). `--from 0` prints `std entity merge needs --from` (exit 2) because the check is falsy, not `is None`. |
| F6 | Applier lock held while waiting for the typed confirmation | LIMIT | `merge()` takes the lock, then `input()`: a terminal left open blocks `std events apply`, review pulls and every other merge until it closes. Needs an idle owner terminal, not hostile code. Not run (read). |
| F7 | Undo / write-back after a merge | OWNER | `writeback/undo.py` restores from `write_history*` and does not read `value_mapping`, so P1-S10 undo is unaffected. Destination tables keep A's ID until the propagation of P3-S07. Plan assigns this to P3-S07. Not run. |
| F8 | Owner items from the brief | OWNER | (a) no executor or command for an accepted `std_merge_suggest` item and no direction rule (P2-S07 says "when P3-S05 lands"); (b) no test and no code for the GLEIF `MERGED` trigger or which entity survives; (c) T03's point-in-time rule is computed in SQL, `std entity at` is P3-S07; (d) no mutation gate for `merge.py` (MUTATE.txt empty). |
| F9 | Kill the process between the ref commit and `DONE_SQL` (`STD_TEST_CRASH_AFTER_REF_COMMIT=1`) | DEFERRED (local) | The seam is not forwarded by `owner_run` (probe p06: merge exited 0 and applied normally; the outbox row was marked applied), so the result says nothing. The trigger run (F1, F2) covers failure after the work commit. Command, in a real terminal on a local stack: `STD_TEST_CRASH_AFTER_REF_COMMIT=1 uv run std entity merge --from A --into B --reason r --actor NAME --actor-type human`, then `uv run std events apply` and compare `ref.entity`, `ref.applied_event`, `work.outbox_state`. |

## Round 2 (head 5d74d92, fixes F1 and F2 of 95f3ca3)

Method: `tests/contract/p0_s05`, `tests/contract/p3_s05`, `tests/unit/test_events.py` on the server: 37 passed (exit 0). Own
attacks in a scratch test (copied to the server clone, run, removed; not committed), own SQL on `ref.*` and `work.*`.
No graph used (diff read directly).

| # | Attack | Result | Raw excerpt |
|---|---|---|---|
| R2-01 | Regression of shared `events.py` (other handlers, outbox, crash seam) | PASS | `37 passed in 64.09s`; no other module registers a work handler |
| R2-02 | F1: failed apply of A->B, then B->A and C->A | PASS | `C->A while A->B pending: 1 error: entity merge event 18 of entity 4 is not applied yet. Fix: run std events apply`; events `[(18,'4')]` only |
| R2-03 | F1: chain A->B pending, then B->C | PASS | B->C allowed (from-side not pending), stops at event 18; after the cause is lifted: redirects `[(4,8),(8,13)]`, a1..a3 and bb current on C (13), propagation rows `[(18,3),(19,4)]` |
| R2-04 | F2: kill after the stdref commit (`STD_TEST_CRASH_AFTER_REF_COMMIT=1`) | PASS | after crash: A `merged`, redirect `(4,8)`, outbox event unapplied, mappings still on A, `prop=[]`; next `events apply`: `prop=[(18,3)]`, current all on 8 |
| R2-05 | F2: idempotence and exactly-once (apply twice, crash var with nothing pending) | PASS | `prop=[(18, 3)]` after apply 1, 2 and 3; current mappings unchanged |
| R2-06 | F2: work handler itself fails (trigger on `work.value_mapping` insert) | PASS (retried; see R2-07) | `unapplied=[(18, 0, '-')]`, A merged, mappings still on A (txn rolled back, no half move); after trigger dropped: `prop=[(18,3)]`, current on B, a second apply no change |
| R2-07 | Work-handler failure is reported as a database setup problem and leaves no `last_error`/`attempts` | LOW (not a FAIL: nothing is lost, retry works) | `error: std entity merge failed. Fix: start docker/refdb, run std db migrate ...  Detail: rt2 work fail`; outbox row `attempts=0, last_error NULL` (the work step sits outside the `try` in `events.apply_pending`) |
| R2-08 | Concurrent merges A->B, B->A, A->C | PASS | codes `ac 0, ab 1, ba 1`; one event, one redirect `(4,13)`, no cycle, `prop=[(18,3)]` |
| R2-09 | Reverse merge B->A inside the crash window | PASS | refused by `check` ("entity 4 is merged, not active"); no new event |

Verdict: F1 and F2 hold; no medium or high finding. Open low: R2-07.
