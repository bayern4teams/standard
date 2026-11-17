# P3-S03 red team, Round 1

Head 6f69741. Scope (lead): tests re-run once on the server, own SQL probes, plan-silent choices, `.gitignore`. `scripts/verify.sh` was
not re-run (the lead named the server test run). Graphs not used (small diff, read directly). Probes: `redteam/round1_probes.py.txt`
(run in server clone B, removed afterwards; not committed as a test), raw output `redteam/round1-probes.log`,
`redteam/round1-probes-candidates.log`.

Plan note (not a finding): the plan says migration `0010`; the file is `0015` (0001 to 0014 are taken).

## Summary

13 pass, 3 fail (RT-S03-01 high, RT-S03-02 medium, RT-S03-05 low), 4 limit (RT-S03-03, 04, L1, L2), 1 owner, 0 deferred.

## Re-run

`srv-test.sh rt-p3s03 tests/contract/p3_s03 -q` at 6f69741: `26 passed in 70.36s`, exit 0. PASS. No skip, no xfail in the test files
(`grep skip|xfail` finds only `# fmt: skip`).

## Findings

| ID | Severity | Attack | Result |
|---|---|---|---|
| RT-S03-01 | high | Row 3 rule, an entity with two `ref.entity_name` rows of the same text (same entity, different `lang`: `en` and `de`). The tier-0 mapping matched the `en` row (`name_id` 7). The concept loses that name. | FAIL: the item is missed (false safe) |
| RT-S03-02 | medium | `std release impact` for a release that was loaded but never diffed | FAIL: exit 0, "0 of 0 diff rows touching", an event and an all-clear report |
| RT-S03-03 | low | Re-run after the mapping closed; re-run after a decided item gained a new affected value | stale `open` item; decided item keeps its old values (documented, but unflagged) |
| RT-S03-04 | low | `std_app` privileges on the new table | UPDATE of `release_id`, `change`, `event_id` allowed |
| RT-S03-05 | low | Test gaps | no test for the duplicate name, the never-diffed release, a re-run, or `change`/`entity_id` |
| RT-S03-06 | owner | RT-DATA-09 and plan table row 7 (crosswalk pair) | not built; already an owner item |

### RT-S03-01 (high): `name_ids` keeps one `name_id` per (entity, text)

`impact.py::classify` builds `name_ids = {(entity_id, name): name_id}` from `NAME_IDS_SQL`. The dict keeps the last row of a text. A
mapping that matched another row with the same text is not found. `ref.entity_name` has no unique key on (entity_id, name); the same
title in two languages is normal (and a closed and a reopened row also give two rows). Own SQL and result:

```text
RT[B] name rows [(7, 'en', None), (27, 'de', None)]
RT[B] mapping cands [([{'reason': 'exact_name', 'name_id': 7, 'entity_id': 4}],)]
RT[B dup name] exit=0
std release impact: cip2020 2020-s03b: 0 of 1 diff rows touching
RT[B] items []
```

The same world without the duplicate row (T01 `name_removed_matched_by_a_mapping`) is touching, so the duplicate alone causes the miss. Fix
direction (for the implementer): match all `name_id`s of the text (`dict[...] -> set`), do not collapse them. Add a case with two name rows.

### RT-S03-02 (medium): a release without a diff reads as "all safe"

`impact_release` only checks that the release is loaded. With no `ref.release_diff` rows it writes an event and a report and exits 0:

```text
RT[A not diffed] exit=0
std release impact: cip2020 2020-s03b: 0 of 0 diff rows touching, report release-reports/cip2020-2020-s03b.md
RT[A] items [] events [(1,)]
# Impact of 2020-s03b / Diff rows: 0, touching: 0
```

The world held 3 real changes (1 added, 1 removed, plus renames). P3-S04 treats "no item" as safe, so a skipped `std release diff`
silently turns every change into an automatic apply. The plan says the command "runs after `std release diff`"; a refusal with the fix
("run `std release diff` first") is the safe behaviour (J11). progress.md owner item 6 names this as untested.

### RT-S03-03 (low): re-run behaviour

Own SQL: run 2 gave 1 item and a new event id (21 -> 22); the item kept its row (idempotent, no duplicates; 4 parallel runs also left
1 item and no error: PASS). Then (a) the mapping was closed and the run repeated: the report says `touching: 0`, the table still holds
`('02.0101', 'changed', [1], 'open', 22)` (documented in the module docstring: `std_app` cannot delete, no status for "obsolete"). (b)
An item set to `accepted`, then a second value with the same norm_value resolved: run 3 gave `('02.0101','changed',[1],'accepted',22)`;
value 2 is in no item. Decided items are intentionally untouched (the lead's wording), but a newly affected value after a decision is
neither shown nor flagged. P3-S04 should know this.

### RT-S03-04 (low): grants

As `std_app`: DELETE and TRUNCATE refused; `SET status='bogus'` refused by the CHECK; `UPDATE ... SET event_id=event_id` and
`SET change='x', release_id=release_id+1` allowed. Other work tables with `GRANT UPDATE` behave the same; no immutability trigger. Low.

### RT-S03-05 (low): test gaps (assertions are not weaker than the plan)

T01/T02/T03 assert the item set and `affected_value_ids` per the plan. Not covered: two name rows of one text (RT-S03-01), a release
without a diff (RT-S03-02), a re-run (RT-S03-03), `change` and `entity_id` (progress.md owner items 2, 6). The one T01 test checks
`len(event_ids) == 1` only on the first run.

## Attacks that passed

| Attack | Result |
|---|---|
| Concurrency: 4 parallel `std release impact` | PASS: all exit 0; 1 item; 4 events |
| Migration idempotency: `std db migrate` again | PASS: `stdref: 0 applied, stdwork: 0 applied` |
| `std_app` DELETE/TRUNCATE on `release_impact_item`; invalid `status` | PASS: refused (InsufficientPrivilege, CheckViolation) |
| Odd `candidates` on a non-tier-0 (`needs_review`) mapping (`{"a":1}`) | PASS: exit 0, run unaffected |
| `candidates` `[{"name_id": null}]` or `[1]` on a resolved tier-0 mapping | PASS: exit 0 |
| `candidates` NULL / null / object via UPDATE | PASS: the DB refuses to change a mapping (trigger), cannot be planted |
| Unknown name kind (RT-DATA-02) | PASS: `refdata/stage.py` stops at load; `impact.py` never sees one |
| Version in the report file name (`../x`) | PASS: `fetch.py::_SAFE_VERSION.fullmatch` and the loaded-release check |
| Re-parented concept with a mapping (row 5), split (removed + added) | PASS: safe / removed is touching through row 4 |
| `.gitignore` `/release-reports/` | PASS: anchored, ignores only the report folder, no harm |
| Plan-silent choices in progress.md (`change` stored, `entity_id` NULL for added, open items refreshed only, event subject `release/<id>`) | PASS: none is harmful; the re-run limit is RT-S03-03 |
| Migration constraints: PK (release_id, external_id), `status` CHECK, `event_id` FK | PASS |

## LIMIT (hostile data only, not accidental)

| ID | Attack | Result |
|---|---|---|
| RT-S03-L1 | A resolved tier-0 mapping with `candidates` = `'null'`, an object, or `name_id` `"abc"` (inserted directly; tier 0 writes arrays only) | the whole run fails: `cannot extract elements from a scalar`, and the error text says "start docker/refdb" (misleading). LIMIT: needs hand-written rows |
| RT-S03-L2 | `external_id` with a backtick, newline and `# heading` (set by SQL after the diff; the CIP/GLEIF loaders validate their IDs) | the report line breaks out of the code span and injects a heading and a link. LIMIT: needs a source with free-text IDs; `report()` does not escape |

## DEFERRED (local)

None. No attack needs the GPU, libpostal or the owner's databases.

## Owner

- RT-DATA-09 / plan table row 7: no crosswalk-row diff exists, so a 1:1 turning into a 1:2 cannot show as touching (progress.md owner
  item 1). OWNER.
