# P3-S04 red team, Round 1

Head tested: `e36f714` (src unchanged since `1159901`; the server clone ran the later branch head). Graphs not used (apply.py, prune.py read directly; 480 lines). Raw output: `redteam/raw-round1.txt`; probe sources: `redteam/probe.py.txt`, `probe2.py.txt`, `probe3.py.txt` (run on the server next to the contract tests, not committed under `tests/`).

Result: 17 PASS, 4 FAIL (F1 high, F2 and F3 medium, F4 low), 2 OWNER (F5, F6), 1 LIMIT, 1 DEFERRED.

## Findings (FAIL and OWNER)

| ID | Sev | Attack and evidence |
|---|---|---|
| F1 | high | **Two validated releases of one source: the older one wins.** CIP v1 active, v2 and v3 loaded, diffed, impacted (both `validated`). `apply v3` then `apply v2`: both exit 0. Result `{v1: superseded, v2: active, v3: superseded}`; entity of v2's new code 03.0102 is created while v3 (newest) is superseded. `apply` accepts any `validated` release (`apply.py::apply_release`: `release[1] not in ("validated","active")` only) and `apply_rows` runs `SUPERSEDE_SQL` (all other active) then `ACTIVATE_SQL`. No check that a newer release is active or validated. Other order (v2 then v3): `{v1, v2: superseded, v3: active}` but v3's diff was computed against v1, not v2 (stale base, never recomputed). Expected: the newest validated release wins; apply of an older/stale one is refused with a Fix. The plan is silent on the refusal (progress.md item 11) but "the previous release becomes superseded" and the lead's rule "the NEWEST must win" fail. |
| F2 | medium | **Impact is not re-checked at apply.** After `std release impact` (0 items; release removes 02.0103 and renames 02.0102), planted two later `resolved` `tier0.alias` mappings (entity of 02.0103; entity of 02.0102 via its old name), then `apply`. Result: `ref.entity` of 02.0103 = `deprecated`, the old name of 02.0102 closed (current names: code and `Craft Psi` only), mappings still `resolved` to both entities, `release_impact_item` empty. `apply_release` only checks that some `release.impact` event exists (`IMPACT_RAN_SQL`), not that it is current. A mapped/used concept is auto-changed or removed (lead rule). Fix idea: apply re-runs the classification inside its lock, or refuses when a mapping is newer than the impact event. |
| F3 | medium | **Attribute changes are never applied** (OWNER if the plan means "no"). GLEIF country DE to FR (safe: no rule mapping): after `apply` the release is `active`, `ref.entity_attribute` still `('country','DE')`, `valid_to IS NULL`; the diff of the next release compares versions, so it is never fixed. The same code path (`change_entity`) serves `accept_change`, so an accepted attribute item (touching: org_rule/loc_rule mapping) changes no attribute, only resets the values to review. Plan step 1 lists no attributes, S03 lists them as touching only for rule mappings; the plan does not say they are dropped. Documented as ponytail in `apply.py` docstring, but nothing is recorded for the owner. |
| F4 | low | **Crash leftover gives a second `release.activate` event.** An unapplied event (with its `outbox_state` row) left by a crash after the record: `apply` reads `status='validated'` before `apply_until_done`, applies the old event, then records another. Result `release.activate` events for the release: `[(22, applied), (23, applied)]`. Idempotent in effect, but X02's "one event per release" is false after a crash. Fix: re-read the status after `apply_until_done`. (A random SIGKILL did not hit the window; the leftover was planted with SQL, the same rows `events.record` writes.) |
| F5 | owner | **Pending items of a superseded release cannot be decided.** `apply_release` refuses any release that is not `validated` or `active` (code read, not run); once a newer release is applied, open items of the older release stay `open` forever. Plan silent. |
| F6 | owner | **Attach by crosswalk at apply** (code read, not run: needs two authorities). "New entities by the seed rules" runs `seed.seed_release`, which includes the attach algorithm (`seed.attachments`), so a new concept can be attached to an existing entity automatically; the plan and #112/#124 say attach is never automatic after the first load, and S03 builds no crosswalk diff row, so apply sees no touching item. Needs the owner's reading of "seed rules". |

## All attacks

| ID | Attack | Verdict | Output excerpt |
|---|---|---|---|
| RT-ALL-01 | `tests/contract/p3_s04` on the server (rt4a) | PASS | `10 passed in 91.19s`, 0 skipped, `--runxfail` |
| RT-ALL-04/06 | diff read: no stub, no silent except, no hook/pth/config change | PASS | 6 src files in the step; `cli.py`, `stage.py`, `seed.py`, `argilla_adapter.py`, `apply.py`, `prune.py` |
| P3-1 | Safe changes automatic for each type (new concept, new name, status of unmapped, parent) | PASS | contract X01/X02b/T03; SQL: `rt7 names new B concept [('active','Craft Xi'), ...]` |
| P3-2 | Touching items not applied, old names valid, mappings equal snapshot | PASS | `rt7 after draft {...:'open'} True` (mapping rows == snapshot) |
| P3-3 | Draft response must not decide; two reviewers: first submitted wins | PASS | draft ignored; item `01.0102` `rejected` (keep first) |
| P3-4 | `keep`: `review.approve` per value, scoped alias, mapping unchanged | PASS | `value a1 [(25,'review.approve')]`; aliases `(4,'Craft Delta',scope 1)`, `(4,'Craft Delta',scope 2)`; mappings `(1,'resolved',4,...,event 20)` unchanged |
| P3-5 | `accept_change`: `review.reject`, `needs_review` row method `release.impact`, then `std review push` shows it | PASS | `(3,'needs_review',None,'release.impact',24)`; `review push rc 0`, 1 record sent |
| P3-6 | Idempotent re-apply (2 more apply + events apply) | PASS | `rt7 idempotent True [(28,)] [(28,)]`: mapping rows, event count, item statuses equal |
| P3-7 | Two applies at once (safe world) | PASS | rc `[0, 0]`, one event `[22]`, no duplicate names, 14 entities / 14 seed concepts |
| P3-8 | Crash between activate and apply (SIGKILL right after the event is recorded) | PASS (weak) | kill landed after the apply finished: `status active`, events `[22]`; leftover case is F4 |
| P3-9 | Stale or odd release: unknown source with SQL, unknown version, `../../etc` | PASS | rc 1 with `Fix:`; `x'; DROP TABLE ref.entity; --` listed as an unknown source |
| P3-10 | Hostile names (quote, `$$`, `%s`, `{0}`, `{rule}`, RLO, emoji, 250 chars) added and renamed | PASS | rc 0, `names new [True, False]`; `ref.entity_name` intact (29 rows) |
| P3-11 | Unknown name kind (RT-DATA-02) | PASS | the load is `rejected`: `unknown name kind 'gleif_FOO_BAR': add it to the trust table`; apply never sees it |
| P3-12 | Argilla unreachable with touching items | PASS | rc 1 `Fix: start Argilla and check STD_ARGILLA_*`; safe part is `active`, items `open`; rerun gives the same message |
| P3-13 | `release.activate` payload keys | PASS | `release_id`, `diff`, `skip`, `id_ranges` (+ `items`); matches the plan's "diff counts and the release ID" |
| P3-14 | prune: no terminal / `--actor-type agent`, with piped confirmation | PASS | `rc 3 owner-only`; all 3 folders still exist |
| P3-15 | prune on a terminal: lists sizes, deletes only the older superseded folder, active and previous stay; second run | PASS | `s04a 10.6 KiB superseded delete / s04b keep / s04c active keep`, `deleted 1`; then `nothing to prune` |
| P3-16 | prune writes no event; newest superseded by `release_id` | LIMIT | `ponytail:` in `prune.py` (no `prune` action in `work.action_type`); the console list is the only record |
| P3-17 | Concurrency of decisions, SQL injection in values shown in Argilla records, XSS in record text | DEFERRED (local) | Not run: XSS rendering of record text needs a browser on the owner's Argilla UI (record fields reuse the P1-S13/P2-S07 adapter; no step-specific XSS test exists). Local: open `std_release_impact_field_of_study` after planting a value `<img src=x onerror=alert(1)>` in a touching world |
| F1-F6 | see above | FAIL x4, OWNER x2 | |

## Test checks

- No assertion weaker than the plan; T01 counts events per value (1), T02 one event per mapping. No `skip`/`xfail`. Expected values come from the planted input (L2).
- Gap, not a FAIL: no test for a stale, older or rejected release (progress.md item 11), which is why F1 passed 10/10.

## Owner items (confirmed, no change)

- Decisions are read back by running `std release apply` again (no pull command); the Argilla question and fields are found by labels only.
- Plan-silent choices of the implementer: relations other than `parent` are not applied (the seed does the same: only `parent` becomes `ref.entity_relation`, so this is consistent); `replaced_by`, `concept_type`, flags not applied (documented ponytail); prune without an event.

# Round 2

Head tested: `5d74d92` (fixes `5b72ae4`, `91e58ec`). Graphs not used (`apply.py` diff read). Probe: `redteam/probe-round2.py.txt`; raw output: `redteam/raw-round2.txt` (server clone B; probe file removed from the clone before the contract runs). Round 1 stays above unchanged.

Result: F1, F2, F3 closed (PASS), no new medium or high finding. 1 LIMIT, 1 untested variant.

| ID | Attack | Verdict | Output excerpt |
|---|---|---|---|
| R2-F1a | v1 active, v2 and v3 validated; apply v2 (older) first | PASS | rc 1 `is older than cip2020 2020-v3z ... Fix: run std release apply --source cip2020 --version 2020-v3z`; statuses unchanged `{v1: active, v2: validated, v3: validated}`, no event for v2 |
| R2-F1b | then apply v3, then v2 again, then v3 again | PASS | v3 rc 0 `{v1: superseded, v2: validated, v3: active}`; v2 rc 1 same Fix; v3 re-apply rc 0, events still one per release `[('1',1),('3',1)]` |
| R2-F1c | v3 loaded and rejected (duplicate CIPCode), apply v2 | PASS | `v3 rejected`; apply v2 rc 0 `{v1: superseded, v2: active, v3: rejected}` (a rejected release does not block) |
| R2-F1d | v2 renames 02.0102, v3 renames it differently; v2 first | PASS | v2 refused (rc 1); v3 rc 0; names of 02.0102 `['02.0102','Craft Omega']`, no leftover v2 name |
| R2-F1e | a newer validated release that was never diffed | LIMIT | the undiffed-newer case was not run (the second load came out `rejected`, not `validated`); by code a newer validated release blocks the older one even before it has a diff, and its own apply then says "no diff, run diff" (a way out exists). The stale diff base (v3 diffed against v1 while v2 is active) is a documented `ponytail:` in `apply.py` and was not run |
| R2-F2a | impact run (0 items), then two resolved mappings planted (to removed 02.0103, old name of renamed 02.0102), apply | PASS | rc 1 `values were mapped after std release impact ran (first: 02.0102). Fix: run std release impact ... again, then apply`; release `validated`, entities 9 and 10 `active`, names intact, one event (v1 seed), items `{}` |
| R2-F2b | impact re-run, then apply | PASS | impact rc 0, items `{02.0102: open, 02.0103: open}`; apply: Argilla connection reset (rc 1 with `Fix: start Argilla`), release `active`, entities `active`, names `['Craft Iota','02.0102']` (touching not applied); re-apply rc 0, same state. The reset came from the Argilla stack, not the code (the same flow passed in the contract run) |
| R2-F3a | GLEIF country DE to FR, `accept_change`; apply twice more (idempotent) | PASS | automatic apply leaves `DE` current; after accept `(2,'country','DE',closed)`, `(2,'country','FR',current)`; two more applies plus `events apply`: attribute rows equal (`idempotent True`); `release.activate` events `[('2', 5)]` = 1 automatic + 4 accepted |
| R2-F3b | odd attribute values accepted: `None`, `''`, hostile `x'); DROP TABLE ...; -- $$ %s {0}` | PASS | None and `''`: old `DE` closed, no row `'None'` or `''` written; hostile text stored as one parameter value, `ref.entity_attribute` intact (18 rows) |
| R2-RUN | `tests/contract/p3_s04` and `tests/contract/p3_s03`, server, `--runxfail` | PASS | p3_s04: `13 passed in 104.93s`; p3_s03: `28 passed in 101.44s` (0 skipped) |

Notes for the owner (no change): the stored country text is the raw source value (same as the seed, no validation); the F5 and F6 owner items of Round 1 are untouched.
