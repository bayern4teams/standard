# P2-S07 red team, round 1

Step: review queue, bulk confirm, alias growth, new entities, relation suggestions (30-phase-2.md P2-S07). Commits: TEST 4ca820b, IMPL 381f49f (code from WIP 5ffafc1: `src/standard/review/queue.py`, `handlers.py`, `argilla_adapter.py`, `cli.py::review_command`, migration `stdwork/0013_review.sql`). Choices of the test writer and implementer in `progress.md` were kept as locked.
Graphs: not used (the code is 1,000 lines, read directly with the callers `events.py`, `cli.py`).
Probe script: `evidence/P2-S07/redteam/test_rt_p2s07.py` (real Postgres, real Argilla, real `std` command; no model). Run on server clone B through `srv-test.sh`: `pytest -q -p no:randomly -n 0 -s evidence/P2-S07/redteam/test_rt_p2s07.py`. Each probe prints `RT <id> PASS|FAIL|INFO`; raw logs: `redteam/raw/probe_run_a.log` (first run; 8 passed, 2 pytest errors that were probe faults: a second POST of a response gives HTTP 409), `redteam/raw/probe_run_b.log` (second run, 13 passed after fixing the probes), `redteam/raw/contract_run.log`. Server address, user name and paths are redacted.
Not run: `scripts/verify.sh --cloud --step P2-S07` (the lead allowed only `srv-test.sh`); the mutation gate (DEFERRED).

## Summary

33 pass, 10 fail, 0 limit, 0 owner, 1 deferred, 2 not applicable (attack rows). Findings F1 to F5 are high or medium: a fix cycle is needed. F6 to F9 are low and go to the owner list.

## Findings

| # | Sev | Where | What | Reproduction |
|---|---|---|---|---|
| F1 | high | `queue.py:379-392` (`pull` loop), `:401-405` (`_open_items`), `DONE_ITEM_SQL`, `CLOSE_MAPPING_SQL` | Two `std review pull --type T` at the same time both read the same open items, both apply every response. `CLOSE_MAPPING_SQL` closes the other pull's new mapping and the second `INSERT` succeeds, or the unique index stops it after the events of that pull were already committed by the other items. Result: 2 or 3 `review.approve` events per response (D29 says exactly one) and 14 `entity.propose` events for 6 `new_entity` responses, so 8 duplicate active entities with the same trusted name after `std events apply`. `DONE_ITEM_SQL` has no `status = 'open'` check and no row count check, and no lock is taken. RT-DATA-06 asks that the second pull waits or succeeds with no lost update. | RT-2e/2f/2g: 3 concurrent pulls of 12 responses: `{'n0': 2, ... 'n4': 3, 'c0': 3 ...}` events per value; `proposes=14`. Fix idea: `SELECT ... FOR UPDATE SKIP LOCKED` (or an advisory lock per dataset) in `_open_items`, and `UPDATE review_item ... WHERE status = 'open'` with a row count check. |
| F2 | high | `queue.py:592-593` (`entity.propose` payload `name = item["display_value"]`), `argilla_adapter.py::_candidates` (refuses a line break) | A new entity gets the raw `display_value` as its name. A source value with a trailing or inner line break (common in messy data, `"Engineer\n"`) becomes an entity name with a line break. Every later push where that entity is a candidate then raises `ValueError: candidate c1 contains a line break` and the whole push of the type fails (no value of the type is pushed). The CLI prints the generic line "std review push failed. Fix: run `std db migrate`, start Argilla ..." which does not help (J11). The same failure occurs for a planted reference name with a line break (RT-6h). | RT-4g: `new_entity` answered for `"<tag> nl\n"`, then a push with that entity as candidate: `rc=1 ... ValueError: candidate c1 contains a line break`. Fix idea: collapse white space in the name of a new entity (or in `_line`). |
| F3 | medium | `queue.py:536-552` (`_alias`), `NAME_TAKEN_SQL` | #120 / RT-RULE-08: the "name is unique among trusted names" check reads `ref.entity_name` only. The `alias.add` events of the same pull (and of an earlier pull not yet applied by `std events apply`) are not counted, so a bulk confirm can make the same name global for two entities. Twin values (same text, another context column) are the normal case (T02 builds them). Tier 0 then sees two entities for that name. The `ponytail:` comment names this limit, but the plan rule and the playbook attack are stated without it. | RT-3b: DE twin to entity 15 and FR twin to entity 16, both `global`, one pull: both aliases stored with `scope_binding_id None`, no "global blocked" message. The sequential case is correct (RT-3g PASS). |
| F4 | medium | `queue.py:616-622` (`_apply_suggestion`), `handlers.py::add_relation`, `events.py::apply_pending` | An accepted relation suggestion is checked only for "both entities exist and are active" (`_live`). When subject and object resolve to the same survivor (both merged into one entity), the pull stores the status `accepted` and the `relation.add` event; `std events apply` then fails with `CheckViolation entity_relation_check` (`subject_id <> object_id`) and stops at that event: every later outbox event of any step waits (`apply_pending` stops at the first failure). The plan says an approved relation passes the same checks as P0; here the check is the table constraint at apply time, after the decision is committed. Reachable once P3-S05 merges exist (today only through the redirect rows). | RT-5e/5g/5h: `event 1007 failed: CheckViolation ... entity_relation_check ... later events wait for it`; the control relation of another suggestion (event after it) was not applied; second apply fails the same way (`attempts 2`). Fix idea: in `_apply_suggestion` raise `QueueError` when `subject == obj`, and also check the relation type against the two entity types. |
| F5 | medium | `queue.py:504-509` (`text.isdigit()` then `int(text)`), `queue.py:392` (`except (QueueError, psycopg.Error)`) | `str.isdigit()` is true for a superscript digit (`"²"`), and `int("²")` raises `ValueError`. That is not caught: the pull aborts, the responses after it in the same pull are not applied, and every later pull stops at the same response (the response stays first by `inserted_at`). The CLI prints the generic start-Argilla line instead of the real fix. The docstring of `pull` says "the others are committed". | RT-7g/7h: poison response `other_entity_id = "²"` submitted first, a valid `c1` response later: `ValueError: invalid literal for int() with base 10: '²'`, rc 1 on both pulls, the valid value stays `unresolved`. Full-width digits work (RT-7i: resolved to the right entity). Fix idea: `text.isascii() and text.isdigit()`. |
| F6 | low | `queue.py:465-475` and `:497-514` | A response that chooses candidate `c1` and also writes `reject:c1` in the note is accepted: the mapping is `resolved` to the entity and `work.candidate_rejection` holds a rejection of the same entity. Tier 1 then hides the entity that the human approved. | RT-2d: `mapping=('resolved', 10, 'review', 'exact') rejections=1`. |
| F7 | low | `queue.py` `PENDING_SQL` (`NOT EXISTS ... r.status = 'open'`) with the hint of `pull` | When the Argilla dataset is lost (deleted, volume reset) while items are open, `pull` says "run `std review push --type T`", and `push` says "nothing to push" (the open items hide the values). No command closes the items; the way out is SQL by hand. | RT-9d/9e: `pull rc=1 ... Fix: run std review push`; `push rc=0 nothing to push for skill`. |
| F8 | low | `0013_review.sql:11` (`candidates jsonb NOT NULL`) | No shape check on `review_item.candidates`: `std_app` can store an array or a string; `pull` then fails with an `AttributeError` (not caught, same effect as F5). The task asked for the check; the plan does not. Only code with `INSERT` rights on the table can do it. | RT-8j/8k: constraints are the primary key, 3 foreign keys, the status check; none on `candidates`. |
| F9 | low | `queue.py` (`_new_entity` has no name check), `queue.py:509` (`_live` with an ID over bigint) | (a) Two values with the same text and different contexts both answered `new_entity` give two active entities with the same trusted name (tier 0 then finds two). (b) `other_entity_id` of 30 digits gives "function public_api.resolve(numeric) does not exist", with no fix hint (J11). | RT-4e: `{'norm_name': '<tag> fresh', 'n': 2}`; RT-2a output for `badid`. |

## Attacks

| ID | Attack | Result | Raw excerpt |
|---|---|---|---|
| RT-ALL-01 | Re-run the step's tests and guards (server clone B) | PASS. `tests/contract/p0_s05 tests/contract/p0_s04 tests/contract/p2_s07`: 23 passed, 0 skipped (T03 included). `verify.sh --cloud` not run, see above | `contract_run.log`: `23 passed in 118.67s`. Probe runs: `8 passed, 2 failed` (probe faults), then `13 passed` |
| RT-ALL-02 | Mutation gate | DEFERRED (local or server). Command: `uv run --frozen python scripts/mutation_gate.py --step P2-S07`. Expect survivors in `_triage`, `_alias`, `_apply_suggestion` | not run |
| RT-ALL-03 | Claims checked with own SQL | PASS. (1) every done item points at a human `review.approve` event of the reviewer; (2) `std_app` grants on `work.review_item` are exactly SELECT, INSERT, UPDATE (from `information_schema.role_table_grants`, not from the migration text) | RT-9c: `[{'status': 'done', 'action': 'review.approve', 'actor': 'rev2eac176e', 'actor_type': 'human'}]`; RT-8b: `('std_app','INSERT'),('std_app','SELECT'),('std_app','UPDATE')` and owner `std_admin` only |
| RT-ALL-04 | Diff for stubs, dead code, silent excepts | PASS. No TODO/FIXME or bare `except` in the `src` diff; 8 `ponytail:` comments, each names its limit; F3 and F5 sit behind or beside two of them | `git diff 4ca820b~1 381f49f -- src` grep |
| RT-ALL-05 | Secrets from `.env` in output | PASS (limited: `.env` values were not read, as instructed; the raw logs hold no key or password text beyond the names `api_key` in test source lines) | `grep -i "password\|api_key" redteam/raw/*.log` |
| RT-ALL-06 | Code outside the tested path | PASS. No change to `pyproject.toml`, `uv.lock`, `.githooks`, `scripts`, `.claude` in TEST..IMPL | `git diff 4ca820b~1 381f49f -- pyproject.toml .githooks scripts .claude uv.lock` is empty |
| 1a | Grep all writes of `resolved` and of `value_mapping`; DB scan | PASS. The only writer after tier 0 is `queue._apply` (`INSERT_MAPPING_SQL`, method `review`); no `resolved` mapping with a method other than tier0.* or review | RT-1d: `[{'n': 0}]`; `grep "'resolved'" src` gives `pipeline.py`, `tier0.py`, `audit/sample.py` (read), `writeback/pg.py` (read), `review/queue.py` |
| 1b | Tier-2/3 opinions agreeing at p 0.99 and pre-filled answers: does the value resolve without a response | PASS | RT-1c: `ai only` stays `('unresolved', None, 'tier0.none', 'none')` |
| 1c | Draft and discarded responses | PASS. Only `submitted` counts; a draft by one user and a submit by another gives one `review.approve` | RT-1c, RT-1g `('resolved', 1, 'review', 'exact')` |
| 1d | Forged or foreign response: a record of another dataset or run | PASS by code. Items are keyed by the server record UUID inside `OPEN_ITEMS_SQL ... dataset = %s`; a record of another dataset cannot match. No probe could forge a record ID (Argilla assigns it) | `queue.py:401-405`, `:379` |
| 1e | A second reviewer answers a record that is already done | PASS | RT-1f: `rc=0 ... 0 responses applied events 46->46` |
| 1f | Every `review.*` event has a human actor | PASS | RT-1h, RT-1i: `non-human=0` |
| 2a | Bulk: only submitted records change, others stay | PASS | RT-1c |
| 2b | Bulk: already decided items | PASS | RT-1f, RT-3f (second pull no new events), RT-9c |
| 2c | Bulk: candidates changed since the push (stale): entity deprecated, entity proposed, other type, ID not existing | PASS. Each stays open, no `review.*`, `alias.add`, `candidate.reject` or `entity.propose` event for it, pull exits 1, the good response of the same pull is committed. (`proposed` showed 1 event in the first count: an `alias.add` of another value whose entity ID equals this value ID, the subject kinds differ; probable probe artifact, not re-run) | RT-2b/2c, RT-7a (stale, otype, badid PASS), RT-7b `[{'n': 0}]`, RT-7c |
| 2d | Bulk: more than the stated limit | N/A (not counted): the P2-S07 plan states no limit; the Argilla bulk view is the P1-S13 T05 method (T03 passes) | `30-phase-2.md:284-328` |
| 2e | Concurrent bulk confirms (3 pulls at once, 12 responses) | FAIL (F1) | RT-2f, RT-2g |
| 2f | Concurrent single decision: `std run` during a pull | PASS. current mappings = values | RT-2k: `14 vs 14`; the run only re-evaluates and the pull completed |
| 3a | Alias for the wrong entity type (`other_entity` of another type, of a `proposed` entity) | PASS. QueueError, item open | RT-7a otype and proposed (mapping unchanged) |
| 3b | Alias duplicates: same name, same entity, two responses; applied twice | PASS. One alias row | RT-3d |
| 3c | Global alias that collides with another entity's name, sequential | PASS. Stored scoped with the message | RT-3g: `global blocked: name not unique {... 'scope_binding_id': 1}` |
| 3d | Same, two answers in one pull (bulk) | FAIL (F3) | RT-3b |
| 3e | NFKC variants (full-width value) | PASS. `norm_name` equals the value's NFKC norm | RT-3e `'zz7f02e374 full width'` |
| 3f | Alias written twice on a repeated pull; `events apply` twice | PASS | RT-3f |
| 3g | Alias undo | N/A (not counted): no undo path in `review/` (`grep undo src/standard/review` = 0); P2 later steps own it | grep |
| 4a | New entity: duplicate creation on repeated pull | PASS (3 values, 3 proposes after 2 pulls and 2 applies) | RT-4a |
| 4b | Entity IDs from the one allocator; valid type; status | PASS. IDs 21, 22, 23 above `last_value` 20 of `ref.entity_id_seq`; type is the dataset's; all `active`; mapping `resolved` | RT-4b, RT-4c, RT-4d |
| 4c | New entity from hostile display (line break) | FAIL (F2) | RT-4g |
| 4d | Same text twice as new entity | FAIL, low (F9a) | RT-4e |
| 5a | Relation / merge suggestions only suggest | PASS. Merge accept: status `accepted`, no `ref` change; reject: `rejected`, no relation, `review.reject` by human | RT-5j, RT-9i |
| 5b | Approved relation passes the P0 checks (object gone, deprecated, merged into one survivor) | FAIL (F4) for the survivor case; PASS for the deprecated object (stays open, exit 1) | RT-5g, RT-5i |
| 5c | Relation twice | PASS | RT-5k |
| 6a | HTML, markdown, `onerror`, control chars, 9,000 characters, template syntax, SQL text as source values and candidate names | PASS. No `<` or `>` in any pushed field; all text fields `use_markdown` false; long value cut to 2,000 with `value_full_length 9016` | RT-6b/6c/6d |
| 6b | Injection in the answer path (`note`, `other_entity_id`) | PASS. Inert; `decision_event` intact; one response applied, the other refused with the digits hint | RT-6f/6g |
| 6c | Hostile `--type` values (`x'; DROP ...`, `../std_audit_skill`, `Skill`) | PASS. "nothing open for ...", exit 0 | RT-9f/9g |
| 6d | Candidate name with a line break (reference data) | FAIL (F2) | RT-6h |
| 7a | Unappliable response: item stays open, no partial write, exit 1 | PASS | RT-2b, RT-7a, RT-7b |
| 7b | Pull twice | PASS | RT-7c, RT-3f |
| 7c | `queue.push` action does not start with `review.`; no `review.*` before a response | PASS | RT-1a, RT-7e |
| 7d | A response that raises something other than QueueError / psycopg.Error | FAIL (F5) | RT-7g/7h |
| 7e | Argilla dataset lost while items are open | FAIL, low (F7) | RT-9e |
| 7f | Choose and reject the same candidate | FAIL, low (F6) | RT-2d |
| 8a | Grants of `std_app`: no widening; DELETE, TRUNCATE denied on `review_item`; UPDATE/DELETE of `decision_event`, INSERT into `action_type`, CREATE in `work` denied | PASS | RT-8b, RT-8d..8i `denied: InsufficientPrivilege` (six) |
| 8b | Idempotence: `std db migrate` twice | PASS. `0 applied` twice, one `queue.push` row | RT-8c |
| 8c | Append-only guards (`tests/contract/p0_s05`, `p0_s04`) | PASS. 9 + more tests of the two steps pass with the migration | `contract_run.log` |
| 8d | `review_item.candidates` shape check | FAIL, low (F8) | RT-8k |

# Round 2

Fix under test: IMPL f085b2f / 1a31a6d (`src/standard/review/queue.py` only). Server clone B through `srv-test.sh`, head at run time contained both commits. Probes: `redteam/test_rt_p2s07.py` (round 1, re-run unchanged) and `redteam/test_rt2_p2s07.py` (round 2, 6 tests). Raw: `redteam/raw/r2_probe_round1_rerun.log` (13 passed), `r2_probe_round2.log` (6 passed; verdicts are the `RT2` lines), `r2_contract_run.log` (`tests/contract/p2_s07 p0_s05 p0_s04`: 28 passed, 0 skipped, X04 to X08 included). Not run: `verify.sh --cloud` and the mutation gate (lead allowed only `srv-test.sh`; DEFERRED, command `uv run --frozen python scripts/mutation_gate.py --step P2-S07`). Graphs not used (one file read directly). F6 to F9 not retested (owner items).

## Round 2 summary

Re-check of round 1: F1, F3 (two global aliases), F4, F5 closed. F2 closed for the name of a new entity; the same push failure for a reference name with a line break is not closed (F10). New: F11 (same-pull `new_entity` and global alias for one name), F12 (empty name), F13, F14 (low). Round-2 attacks: 24 pass, 3 fail (F10, F11, F12), 4 limit, 0 owner, 1 deferred (mutation gate), 0 N/A. Medium or higher: F10, F11 (fix cycle). F12 and below are low.

## Round 2 findings

| # | Sev | Where | What | Reproduction |
|---|---|---|---|---|
| F10 | medium | `queue.py::_one_line` is applied to new names only; `argilla_adapter.py::_candidates` (refuses `\n`, `\r`); `queue.py::_push_values` | Round-1 row 6d (RT-6h) is still FAIL: an existing reference entity whose name has a line break makes the whole push of its type fail with the generic "start Argilla ..." line (J11). The fix cleans names that review creates, not names that reference data holds (nothing in `refdata/` collapses names; the grep for whitespace handling found none). Every later push of the type stops until the name is edited in SQL. | RT-6h / N8: `rc=1 ... ValueError: candidate c1 contains a line break`. Fix idea: build the candidate text from `_one_line(name)` in `_push_values` (or in `_candidates`). |
| F11 | medium | `queue.py:107-112` (`ALIAS_PENDING_SQL`), `_new_entity` | F3 is closed for two aliases, not for the same class: a `new_entity` answer for one twin and a global `exact` answer for the other twin in one pull (or before `std events apply`) give a name that is global for two entities. `NAME_TAKEN_SQL` sees only applied `stdref` names, `ALIAS_PENDING_SQL` sees only pending `alias.add`; a pending `entity.propose` is in neither. Both orders fail. Sequential case is correct once events are applied. | RT2 A3: `new_first [{'entity_id': 55, 'name_type': 'common', 'scope_binding_id': None}, {'entity_id': 54, 'name_type': 'alias', 'scope_binding_id': None}]`; `alias_first` the same. Fix idea: also look for an unapplied `entity.propose` with the same `norm_name` and type. |
| F12 | low | `queue.py:549-553` (`_one_line`) | A display value of only control characters (`"\x01\x02"`) becomes the empty name: a trusted active entity with `name = ''` and `norm_name = '\x01\x02'`. A later push shows `c1: `. Not reachable for blank or whitespace values (`is_blank` stops them). | RT2 N4 ctl_only `names=[('', '\x01\x02')]`; N5 FAIL. Fix idea: refuse (`QueueError`) when the cleaned name is empty. |
| F13 | low | `queue.py::_apply` / `_one_line` | `name` and `norm_name` of a new entity can disagree: `"d\x01up"` is stored with name `dup` and `norm_name` `d\x01up`; an existing entity named `dup` then looks identical in a candidate list while tier 0 treats them as two names. Collision is cosmetic (two equal lines `c1`, `c2`). | N4 ctl_mixed `('zz.. dup', 'zz.. d\x01up')`; push with both as candidates `rc=0`. |
| F14 | low | `queue.py:373` (`PULL_LOCK_SQL`), `queue.py:517` | (a) The lock wait has no timeout and prints nothing: a second pull of a dataset waits as long as the first one lives (Argilla call timeout 60 s per request, plus a stopped process). (b) Full-width and Arabic digits in `other_entity_id` were accepted in round 1 (RT-7i) and are now refused, with the message; a deliberate tightening, listed so the owner knows. | L1c below; E4 `arabic`, `fullw` `item=open`. |

## Round 2 attacks

| ID | Attack | Result | Raw excerpt |
|---|---|---|---|
| R2-ALL-01 | `srv-test.sh` on p2_s07 + p0_s05 + p0_s04 | PASS: 28 passed, 0 skipped (X04 to X08 among them) | `28 passed in 146.25s` |
| R2-ALL-02 | Mutation gate | DEFERRED (local or server): `uv run --frozen python scripts/mutation_gate.py --step P2-S07` | not run |
| R2-ALL-03 | Claims by own SQL (D1) | PASS. (1) `pg_locks` shows the pull's wait as one ungranted advisory row, key `objsubid=1` (bigint form); (2) after SIGKILL no advisory row is left; (3) `ref.entity_name` rows for the three twins are 1 global, 2 scoped to the binding | L1c `waiting=[{'pid': 140, 'granted': False, 'objid': 2773005509, 'objsubid': 1}]`; L2b `[]`; A1b |
| R2-ALL-04 | Round-1 probes re-run on the head | PASS for F1 (RT-2f/2g/2h/2i: 12 of 12 once each, 6 proposes), F3 (RT-3b `scope_binding_id` 15 None, 16 1), F4 (RT-5b/5g/5h), F5 (RT-7g/7h: later value resolved, message with Fix); FAIL RT-6h (F10) | `r2_probe_round1_rerun.log`: `13 passed` |
| 1a | Lock: second pull while the first holds it | PASS (RT-DATA-06 "waits"): blocks, one waiting backend, no output; after release it applies its 4 responses once each | L1c `alive=True`; L1g `rc=0 'skill: 4 responses applied'`; L1h `{2: 1, 3: 1, 4: 1, 5: 1}` |
| 1b | Lock wait has a limit | LIMIT (F14a): no timeout and no message; a stopped holder hangs the second pull. Needs a stopped or hostile process | L1c |
| 1c | Two datasets in parallel | PASS: pull of `language` while `skill` is locked returns in 0.7 s | L1d `0.7s rc=0 nothing open for language` |
| 1d | Hash collision | PASS for the real keys: 17 real keys (all `match_policy` types, both suggestion datasets, `std.events.apply`, `std.migrate`, `std.run`) have distinct `hashtext`. LIMIT for free `--type` text: a collision exists (types `t16568`, `t303384`, hash 269581952); there the second pull blocks on an unrelated dataset (liveness only, no wrong write) | L1a `17 keys`; L1b/L1f `blocked=True` |
| 1e | Lock released on crash | PASS: SIGKILL of the process group after 3 or more events: no advisory row left; re-pull applies the rest | L2a, L2b `[]`, L2c `rc=0 skill: 14 responses applied` |
| 1f | Mid-chunk crash: no loss, no double | PASS: 22 values, one `review.approve` each, 14 `entity.propose` for 14 `new_entity`, 22 current mappings, 22 done items (1 open item is the world's own value) | L2d `[1]`, L2e `14`, L2f `22`, L2g |
| 1g | Lock lost: applied twice? | LIMIT: `DONE_ITEM_SQL` still has no `status = 'open'` check or row count. The lock is a session lock on the same connection as the transaction (`queue.py:373`, same `work`), so it is lost only when that connection dies (the pull then dies with it, nothing applies) or when code outside the diff takes the same key. A pooler in transaction mode (not used: direct `std_work_url`) would break it. No attack from the diff's own code reaches it | `queue.py:80-83`, `:373` |
| 1h | Pull while a push runs | PASS: 8 answers once each, no value with two open items, no open item for a resolved value | L3b/L3c/L3e |
| 1i | Idle-in-transaction timeout kills the lock holder during the Argilla call | LIMIT / not checked in production: the connection is idle in a transaction while Argilla is read; a global `idle_in_transaction_session_timeout` (none in this repository: only `stdref_reader` has one, `0007_database_hardening.sql:22`) would end the pull with a connection error, not a double apply | grep |
| 2a | `_one_line`: names that differ only in control characters | PASS (F13 low): no collision error, `events apply` rc 0, later push with both as candidates rc 0 | N3, N6 |
| 2b | Unicode white space: NBSP, U+2028, NEL, VT/FF | PASS: each becomes one space; names `... nb sp`, `... ls sp`, `... nel sp`, `... vt ff` | N5 |
| 2c | Bidi control (U+202E) | LIMIT: stays in the name (category Cf, not Cc); the display value already has it in the record, so no new exposure | N4 bidi |
| 2d | 3,000-character name, ESC control | PASS: stored whole (push cuts text at 2,000 as before), ESC removed | N4 long/esc, N6 |
| 2e | Name empty after cleaning | FAIL, low (F12) | N4 ctl_only `('', '\x01\x02')` |
| 2f | Reference names with U+2028, NEL, VT as candidates | INFO: push rc 0 each (the adapter refuses only `\n` and `\r`); not checked how the Argilla UI draws them | N7 |
| 3a | Three twins, all `global` | PASS: 1 global, 2 scoped to the binding, both blocked ones carry "global blocked: name not unique" in the evidence | A1b, A1c |
| 3b | Alias pending from an earlier pull blocks a later pull | PASS | A2 |
| 3c | Alias vs a pending new entity (same name, same pull) | FAIL (F11), both orders | A3 |
| 3d | Idempotent re-pull and apply | PASS: 31 events before and after | A1d |
| 4a | F4: subject and object one survivor | PASS: item `open`, pull rc 1, message names both entities and says how to fix; the other suggestion `accepted`, relation applied, outbox pending 0, second `events apply` rc 0 | RT-5b/5c/5e/5f: `{1: 'open', 2: 'accepted', 3: 'open'}` |
| 5a | F5 forms | PASS: `"5"`, `"05"`, `"000N"`, `" N "`, `"N\n"` resolve to the right entity; `"٣"`-style Arabic digits, full-width digits, `"+N"`, `"-N"`, `"N_0"`, `"²"`, empty, 30 nines are refused (item open, message, no traceback), the later valid response of the same pull is applied | E2, E3, E4, E5, E6 |
| 5b | 30 digits | known owner item F9b (message only): item open, no traceback | E4 long30 |

# Round 3

Fix under test: IMPL 2b0dcdd (`src/standard/review/queue.py` only: `_line` uses `_one_line`; `ALIAS_PENDING_SQL` counts unapplied `entity.propose`; `pull` takes the first answer per record and handles `new_entity` first). Server clone B through `srv-test.sh`. Probes: `redteam/test_rt3_p2s07.py` (new, 4 tests), `test_rt_p2s07.py` and `test_rt2_p2s07.py` re-run unchanged. Raw: `redteam/raw/r3_labels.log`, `r3_pull_order.log`, `r3_concurrent.log`, `r3_contract_run.log` (`tests/contract/p2_s07 p0_s05 p0_s04`: 31 passed, 0 skipped, X04 to X11 included), `r3_round1_probes_rerun.log` (13 passed), `r3_round2_probes_rerun.log` (6 passed). Not run: `verify.sh --cloud` and the mutation gate (lead allowed only `srv-test.sh`). Graphs not used (one file read directly). F12 to F14 not retested (accepted lows).

## Round 3 summary

F10 and F11 are closed. No new finding of medium or higher. One new low observation (F15, LIMIT). Round-3 attacks: 16 pass, 0 fail, 4 limit, 0 owner, 1 deferred. The round-1 probe lines that still read FAIL (RT-2d F6, RT-8k F8, RT-9e F7) and RT2 N5 ctl_only (F12) are the known owner or accepted lows, unchanged; RT-7a `proposed` `events=1` is a probe artefact noted in round 1 (an `alias.add` of another value whose entity ID equals this value ID).

## Round 3 finding

| # | Sev | Where | What | Reproduction |
|---|---|---|---|---|
| F15 | low (LIMIT) | `queue.py::_new_entity` (no name check) | `new_entity` never looks at an existing global holder of the name, applied or pending. A global alias answered in an earlier pull and a `new_entity` for the same name in a later pull leave two global holders. Same class as F9a; the plan fixes no rule for a new entity's name (X11 says so). Within one pull the order now makes the alias lose, as intended. | C14: `[{'entity_id': 11, 'name_type': 'alias', 'scope_binding_id': None}, {'entity_id': 12, 'name_type': 'common', 'scope_binding_id': None}]` |

## Round 3 attacks

| ID | Attack | Result | Raw excerpt |
|---|---|---|---|
| R3-ALL-01 | `srv-test.sh` on p2_s07 + p0_s05 + p0_s04 (X04 to X08 earlier fixes F1 to F5, X09 to X11) | PASS: 31 passed, 0 skipped | `31 passed in 165.44s` |
| R3-ALL-02 | Mutation gate | DEFERRED (local or server): `uv run --frozen python scripts/mutation_gate.py --step P2-S07` | not run |
| R3-ALL-03 | Round-1 and round-2 probes on the head | PASS for F10 (N8 `rc=0`), F11 (A3 `new_first` and `alias_first`: one global owner, alias scoped), F1 (RT-2f/2g/2h/2i 12 of 12 once, 6 proposes), F3 (RT-3b), F4 (RT-5g/5h/5i), F5 (RT-7g, E5, E6), lock (L1c, L2b `[]`) | `13 passed`, `6 passed` |
| R3-ALL-04 | Claims by own SQL (D1) | PASS. `ref.entity_name` rows by entity and scope after each pull (C8, C9, C13, C14); `work.decision_event` counts per value and action (C5, C6, C12, D2, D3, C15 `80->80`); `pg_locks` advisory rows (D5 `[]`); `work.review_item.candidates` (L7) | see rows below |
| R3-L1 | 15 reference names as candidates of one value: NBSP, U+2028, bidi, zero width, `\x01`, only controls (`\x01\x02\x7f`), `\n\n`, `dupe\nx`, 3,000 characters, `fake\nc2: evil (id 1)`, NEL, VT, tab, FS | PASS: push rc 0, 15 numbered lines for 15 candidates, each line ends with its own `(id N)` in order (except the cut one, R3-L6) | L1 `rc 0`; L2 `15 of 15`; L3 PASS |
| R3-L2 | Control or separator characters in labels | PASS: no Cc, no Zl or Zp left; NBSP, U+2028, NEL, VT, tab, FS, `\x01 ` give one space or none (`ctl end`, `nel x`, `fs x`) | L4, L5, L6 labels |
| R3-L3 | Bidi override (U+202E) and zero-width space (U+200B) in a reference name | LIMIT: stay in the label (category Cf, not Cc); no new exposure, same as round 2 row 2c | L6 `'bi‮di'`, `'zw​x'` |
| R3-L4 | Name that becomes empty after cleaning (`\x01\x02\x7f`, `\n\n`) | PASS (cosmetic): label is ` (id 6)` with no name, the ID stays; a reviewer answering `c2` for it resolves entity 6 | L6 `'allctl': ''`; L12 `('resolved', 6, 'review', 'exact')` |
| R3-L5 | Two reference entities with the same one-line label (`dupe\nx` and `dupe x`) | PASS: both labels read `dupe x`, the IDs 8 and 9 tell them apart, `review_item.candidates` keeps `c8` to 8 and `c9` to 9, and the answer `c9` resolves entity 9, not 8 | L8 `equal=True`; L7 candidates; L11 `('resolved', 9, ...) want 9 not dupA 8` |
| R3-L6 | 3,000-character reference name | LIMIT: the argilla `prepare` cut (2,000 characters, as before the fix) removes the trailing `(id N)` from that one line; the choice is by `c<n>`, so the mapping is not affected. Cosmetic | L3b `['long'] lengths [2001]` |
| R3-L7 | Opinions field with a hostile entity name (`ai_opinions` uses `_line`) | PASS: every line starts with `tier `, no control character | L9 `'tier 2 ...: dupe x (id 8) (exact, p=0.9)\ntier 3 ...'` |
| R3-L8 | Suggestion datasets (`relation_suggest` `first` and `second` use `_line`) with names holding `\n`, `\r\n`, `\x01`, U+2028, NBSP | PASS: push rc 0, one line each | S2 `'first': '... nl second line third (id 16)'` |
| R3-L9 | A name that fakes a numbered line (`fake\nc2: evil (id 1)`) | PASS: stays inside its own line `c11: ... fake c2: evil (id 1) (id 11)`; `numbered` finds 15 lines | L2 |
| R3-P1 | Several answers for one record (two reviewers): c1 then `new_entity`; `new_entity` then c1; `none` then `new_entity`; c1 answered earlier by the second user than `new_entity` of the first | PASS: the earliest answer by `inserted_at` decides in all four; one `entity.propose` (for the `new_entity`-first record only); 4 `review.approve` | C1 to C6 |
| R3-P2 | Five twins of one name, one pull: alias (global, answered first in time), alias (scope binding), three `new_entity` (answered later) | PASS: the `new_entity` answers run first; the global alias is stored scoped with the note; the scoped alias has no note; 3 distinct `entity.propose` | C7 to C12 |
| R3-P3 | Scoped alias note | PASS: no "global blocked" for `scope=binding`, the alias is scoped | C10, C11 `True False` |
| R3-P4 | Three `new_entity` answers with the same name in one pull | LIMIT (F9a, design): three entities hold the name globally; each is a separate entity by decision, nothing checks the name | C8 `3` global holders `[6, 7, 8]` |
| R3-P5 | `new_entity` in pull 1 (not applied), global alias of the twin in pull 2 | PASS: alias scoped to the binding, one global owner | C13 `[{9 alias scoped 1}, {10 common None}]` |
| R3-P6 | Global alias in pull 1 (not applied), `new_entity` of the twin in pull 2 | LIMIT (F15, low): two global owners | C14 |
| R3-P7 | Idempotent re-pull and re-apply, twice | PASS: 80 events before and after; outbox pending 0 | C15, C16 |
| R3-P8 | Three concurrent pulls with the new ordering (6 `new_entity` + 6 global alias answers) | PASS: all exit 0 (outputs `0`, `0`, `12 responses applied`), one `review.approve` per value, 6 `entity.propose`, 12 resolved current mappings, outbox empty, no advisory lock left | D0 to D6 |
| R3-P9 | A failing `new_entity` that leaves a pending `entity.propose` | NOT RUN: `new_entity` for a non-job type cannot fail after the propose, and a job-title failure comes before the propose (`_new_entity` builds the relations first); read in code, not tested | `queue.py::_new_entity` |
