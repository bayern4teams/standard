# P1-S14 red team, round 1 (UNFINISHED: stopped by the usage limit)

Branch impl/phases-0-3 at 714a45f. Server clone A (bundle sync). Graphs: not used (raw files; the
step is 4 small modules). Probes: `evidence/P1-S14/probes/test_rt_s14.py` (copied by hand to the
server clone as an untracked test file, run, removed again). Raw output: `raw/probes_run1.log`,
`raw/probes_run1b.log`, `raw/baseline_rerun.log`. `scripts/verify.sh` was not run (not allowed here).

Re-run (I4): `uv run --extra review pytest -q -p no:randomly --runxfail tests/contract/p1_s13
tests/contract/p1_s14` on the server: `27 passed, 155 warnings in 240.40s` (10 + 17 tests).

**Verdict: FAIL (4 findings, 2 of them MEDIUM) plus 3 OWNER items. Not all attacks were run.**

## Findings (FAIL)

| ID | Sev | Reproduction (probe) | Measured | Fix direction |
|---|---|---|---|---|
| S14-RT1 | MEDIUM | 04: 300 items, 300 answers, two `std audit pull` at once | both exit 0 and both print "300 new verdicts"; `audit.result` events = **600** for 300 items, **300 orphan** events (no `verdict_event` points to them); pause events 1, versions +1 | one `audit.result` per item is the plan; guard the UPDATE with `AND verdict IS NULL` and skip the event when 0 rows changed, or take an advisory lock per type in `pull` |
| S14-RT2 | MEDIUM (latent) | 03: all 20 items answered and pulled; SQL closes the mapping of one value and inserts a new `tier0.alias` mapping (same value); `draw`; `pull` | the new item (audit_id 21) gets verdict `correct` and a `verdict_event` although its Argilla record has **0 responses** (`03d: [1, 0]`): `pull` matches only on `value_id` and takes the OLD record's response | match on the record (key by `batch`/`record_id`, or store the Argilla record id in `audit_item`). Latent: I did not find a command that today replaces a tier-0 approval of the same value (the mapping change was written by SQL) |
| S14-RT3 | LOW | 12: 1 item drawn at rate 0.001, rate set to 0.003, two `draw` at once on 1000 approvals | **5** items although ceil(0.003 x 1000) = 3 allowed; 3 `audit.sample` events; no lock. (With no dataset yet, run 1 probe 05: one of two draws crashed with an Argilla 500 on creating the same dataset twice, the other won) | advisory lock per type in `draw`; (S13) make dataset creation race-safe |
| S14-RT4 | LOW | 13: admin adds a record without `metadata` through `POST /api/v1/datasets/{id}/records/bulk`, a reviewer answers it; `std audit pull` | exit 1 `TypeError: 'NoneType' object is not subscriptable`, 0 verdicts written (13d), so one stray record blocks every reviewer's verdicts until it is deleted | skip (and report) a response whose record has no `metadata.value_id` |

## OWNER (plan questions, not bugs)

| ID | Question | Measured |
|---|---|---|
| S14-OW1 | **`resume` has no lasting effect.** After the owner resumes, the next `pull` that writes any new verdict (even `correct`) pauses again while the old errors keep the lower bound above the target. Should `resume` start a new audit window (count errors only after the resume), or is the re-pause intended? | 07: 100 audited, 5 wrong -> paused; resume (exit 0, policy [F,F,T,F]); pull with no new verdict -> stays resumed; 3 new approvals drawn, 1 answered `correct` -> policy [F,F,T,F,**T**], x=5, n=101, lower 0.019706 |
| S14-OW2 | **Pause on tiny n.** The rule `lower > target` pauses after 1 wrong of the first 5 audited (lower 0.0102 > 0.01); 1 wrong of 1 also pauses. It is evaluated after every pull (repeated looks, no correction). Is this the wanted precision-first behaviour (P3)? | 01c: (1,5) paused, (1,6) not; 08: 1 wrong + 4 correct answered of 20 drawn -> paused, report n=5, x=1 |
| S14-OW3 | **Draw size.** The top-up `ceil(rate x (unaudited + audited)) - audited` is the only reading that satisfies locked T03 and the rate; the plan text (`ceil(rate x unaudited)`) contradicts T03. I judge the implementer's choice right; the plan text should be amended. | 02a: 3 draws in a row on 40 approvals at rate 1 -> 40 items, 1 `audit.sample` event |
| S14-OW4 | **First response counts.** A second reviewer who says `wrong_entity` after the first said `correct` is ignored without a trace; an edit after the first pull is ignored; any workspace user's first answer counts (not only reviewers). | 02: second reviewer answered 5 records `wrong_entity`; report x=0, n=40, status not_yet_certified. Implementer's `ponytail:` note already names it |

## Code-read notes (not run, LOW)

- `sample.py` `# noqa: S311` comment gives a reason but no owner approval and no review date (C5). The mypy override in `pyproject.toml` has both (approval PENDING).
- `approved_entity` holds `<entity id>: <one name>`; the plan (S13 datasets) lists ID, names, authority IDs.
- `0010_audit.sql` grants `UPDATE` on all columns of `work.audit_item` to `std_app`: a verdict can be rewritten without an event. NOT RUN (no SQL probe).
- RT-ALL-06: the diff changes only a `[tool.mypy]` override in `pyproject.toml`; no `.pth`, hook, plugin, build or `[tool.uv]` change. PASS.

## Attack table

| Attack | Verdict | Raw excerpt |
|---|---|---|
| Interval vs closed forms (x=0: 1-0.05^(1/n); x=n: 0.05^(1/n)), n up to 1e7 | PASS | `01a rel error 1.329e-11` |
| Interval vs scipy `binomtest(...).proportion_ci(0.90, exact)`, 3000 random (x,n), local | PASS | max abs diff `1.887e-14` |
| cdf identity (P(X<=x \| p=upper)=0.05, P(X>=x \| p=lower)=0.05) | PASS | `01d` all 0.05000000000000 |
| 299 / 298 boundary; (0,0), (0,1), (x=n) | PASS | `01b (0.009969..., 0.010002...)`; (0,0) not_yet_certified upper 1.0; (1,1) paused |
| x > n (not reachable from the DB: x counts a subset of n) | LIMIT | `01e (nan, 1.0)`; `lower > target` is False for nan |
| Double counting: 3 draws + 2 pulls | PASS | `02a (40, 1)`, `02b (40, 40)`, `02d 40 audit.result` |
| Two pulls at once | **FAIL** S14-RT1 | 600 events / 300 items |
| Re-drawn value takes old answer | **FAIL** S14-RT2 | `03c [(1,'correct',37),(21,'correct',58)]`, `03d [1, 0]` |
| Two draws at once | **FAIL** S14-RT3 | `12c (5, 3)` |
| Stray record answered | **FAIL** S14-RT4 | `13c exit 1 TypeError`, `13d 0` |
| Hostile values / entity names (9 payloads, 2600-char value, `%s %(x)s`, SQL text) through `draw` into Argilla | PASS | `06f records-with-raw-chars 0`, `06g` value length 2000 |
| `--type` hostile (`skill'; DROP TABLE ...`, `../../tmp/x`, empty, `SKILL`, `skill `) for draw and report | PASS | `10a` all exit 1 "no match policy"; `10b` table intact |
| SQL built from strings | PASS | code read: every statement is a constant with `%s`; the only f-string is the dataset name, built from a type that must exist in `work.match_policy` |
| Pause bypass: any policy write other than audit pause/resume (RT-RULE-10) | PASS | `grep match_policy_version src/` : only `audit/pause.py` inserts a version |
| Argilla down / wrong key at `draw` | PASS | `10c`,`10f` exit 1, `10d`,`10g` 0 items 0 events; key not in output (`10e False`) |
| Resume owner-only: no TTY, `--actor-type system`, wrong text, not paused | PASS | `07g (3, 3)`, `07f (1, 3)` policy unchanged, `07j` exit 1 "not paused" |
| Secrets in report, pull output, events (6 secrets of the test `.env` checked) | PASS | `07d []` |
| Report file inside the repo | PASS | `11b False`: written next to the `.env` (cwd), repo has no `audit-reports/`; `.gitignore` has `/audit-reports/`. File mode `0o664`, only IDs and verdicts (LOW, no secret) |
| `unsure` excluded from n | PASS | `09b n 0, unsure 30` listed with value IDs; all-unsure -> not_yet_certified, no pause |
| Direct SQL claim check (D1) | PASS | I read `work.audit_item`, `work.decision_event`, `work.match_policy_version` with `std_admin` in every probe (`items`, `events`, `policy` helpers), not only the CLI text |

## NOT RUN (stopped by the usage limit)

- Pull with one type's dataset deleted while another type has items (does one block the others).
- Crash in the middle of `pull` (kill after some events) and a second pull.
- `UPDATE work.audit_item SET verdict` as `std_app` (grant check by SQL).
- Multi-type pull, `unsure` bias, mutation gate (`scripts/mutation_gate.py`, not allowed here), `scripts/verify.sh`.
- Next command: write probes for the four above in `evidence/P1-S14/probes/test_rt_s14.py`, copy it to
  `~/std-run/standard/tests/contract/p1_s14/test_zz_rt_s14.py` on the server and run
  `flock /tmp/std-heavy.lock env PATH=$HOME/.local/bin:$PATH uv run --extra review pytest -q -p no:randomly --runxfail -s tests/contract/p1_s14/test_zz_rt_s14.py`
  (then delete the copy).

---

# Round 1 (finished) and Round 2 (re-check of ee9905f)

Branch impl/phases-0-3 at c788664 (server clone A at ee9905f). Graphs: not used (raw files; four small
modules). The text above is the unfinished round 1 as it was (also kept in `redteam/rounds.md`).
Probes, run by hand on the server as untracked `test_zz_*.py` copies under `flock`, removed afterwards:
`redteam/probes/test_rt_s14.py` (round 1; its probes 03, 04, 05, 10, 12 and 13 re-run unchanged against
the fix), `test_rt2_s14.py` (lock bypass, redraw variants, foreign records, ghost type, grants),
`test_rt3_s14.py` (deterministic crash tests). Raw output: `redteam/raw/probes_round2_old.log`,
`probes_round2.log`, `probes_round2c.log`. Every number below was read with my own SQL as `std_admin`
(`work.audit_item`, `work.decision_event`, `work.match_policy_version`, `pg_locks`) and, for Argilla,
with REST, not from the CLI text.

**Verdict, round 2: the five fixes hold (S14-RT1, RT2, RT3, RT4 and S13-RT2 for the audit path: all
PASS; I could not bypass the lock, crash or foreign-record handling). One new LOW finding (S14-RT5:
one type's missing dataset blocks `std audit pull` for the types after it) and two LIMITs. Overall:
FAIL (1 LOW).**

## Round 2: re-check of the five fixes

| Finding | Attack and measured result | Verdict |
|---|---|---|
| S14-RT1 two `pull` at once | Round-1 probe 04 unchanged (300 items, 300 answers, 30 wrong): `04a-pull-0 (0, 'skill: 300 new verdicts, tier 0 paused')`, `04a-pull-1 (1, 'another ... is running for type skill. Fix: wait for it...')`; `04b-result-events 300`, `04c-items-with-verdict 300`, `04e-orphan-result-events 0`, `04d (1, 1)` pause events and policy versions. Three at once (`28`): 2 refused, 1 wrote 300; counts `(300, 300, 300, 0)`, 1 pause event, 1 policy version; a later pull writes 0 | PASS |
| S14-RT3 two `draw` at once (top-up) | Round-1 probe 12 unchanged: `12b-draw-0` exit 1 "another ... is running", `12b-draw-1` exit 0; `12c (3, 3)` items vs allowed, 2 `audit.sample` events, 3 Argilla records. Three at once (`29b (3, 3, 2, 3)`) | PASS |
| S13-RT2 first draws, no dataset | Probe 05 unchanged: one draw refused, one ok: `05b (2, 2)`, `05c 1` sample event, `05d 2` records. (Adapter itself: see S13 REDTEAM, LIMIT) | PASS (audit path) |
| S14-RT2 re-drawn value takes the old answer | Round-1 probe 03 unchanged: `03c [(1,'correct',37), (21, None, None)]`, `03d [1, 0]`: the new item stays open. Variants (`23`, 3 values whose mapping was replaced and redrawn): old answered + new answered (5002) gives `(22,'wrong_entity')` and `(23,'invalid_value')`; old unanswered + new answered (5003) gives `(22, None)` and `(23,'wrong_match_type')`; old answered + new unanswered (5004) gives `(22,'correct')` and `(23, None)`. 4 verdicts, 4 events, 0 orphans, a second pull writes 0 | PASS |
| S14-RT4 / S13-RT1 record without metadata | Probe 13 unchanged: `13c (0, 'skill: 3 new verdicts, 2 responses of foreign records skipped')`. Mixed set (`24`): 184 foreign records (120 with no metadata, 60 `value_id "abc"`, one with `value_id` and no `batch`, one with only `batch`, one with empty strings, one with `null`s), all answered `wrong_entity` BEFORE the own records answered `correct`: `24c (0, 'skill: 10 new verdicts, 184 responses of foreign records skipped')`, `24d (10, (10, 10, 10, 0))`, `24f 0` wrong_entity from strays: the skip never dropped an own record and never wrote a foreign one | PASS |

## Lock bypass attempts (round 2, my own)

| Attack | Verdict | Raw excerpt |
|---|---|---|
| `--type` spellings while the lock is held: `SKILL`, `skill ` (trailing space), ` skill`, `skİll` (dotted capital I), `skill\n`; and `report` | PASS | `21b ... (['draw','--type','SKILL'], 1, "no match policy for type 'SKILL'")` and the same for the others: the policy lookup is an exact match before the lock, so a spelling cannot reach a second lock key; `report` takes no lock and exits 0 |
| Lock held by another process, `draw` | PASS | `21a 1` lock in `pg_locks`; `21b (['draw','--type','skill'], 1, "another `std audit draw` or `std audit pull` is running for type 'skill'. Fix: wait for it, then run `std audit draw` again")`; `21c (0, 0)` items and events |
| Lock held, `pull` with items | PASS | `32a (1, "another ... Fix: wait ...", (10, 0, 0, 0))`: refused, nothing written |
| `draw` and `pull` at once on a world with 10 new approvals and 30 answered items | PASS | `21g-draw-vs-pull-0 (0, ...)` drew, `21g-...-1 (1, "another ...")`; `21h (40, 0, 0, 0)`; the next pull wrote exactly 30: `21i (0, 'skill: 30 new verdicts', (40, 30, 30, 0))` |
| Crashed holder (`SIGKILL` of the lock holder) | PASS | `21d-lock-after-kill 0`, `21e-draw-after-crash (0, ..., 30)`: the next draw runs |
| Holder terminated from outside (`pg_terminate_backend` of the advisory-lock backend) | PASS | `21f-lock-after-terminate 0` |
| `pull` killed (`SIGKILL`) while blocked on an `audit_item` row after it had processed earlier items (a second session held `FOR UPDATE` on item 150 of 300; the first run of this attack, `22`, was inconclusive: the pull finished before the kill) | PASS | `30a {'ungranted_locks': 1, 'still_running': True}`; while it runs: second pull and a draw are refused (`30b`, `30c` exit 1); after the kill `30d {'counts(items,verdicts,events,orphans)': (300, 0, 0, 0), 'locks': 0, 'pause_events': 0}`: the whole type rolled back; `30e (0, 'skill: 300 new verdicts, tier 0 paused')`, `30f (300, 300, 300, 0)`, `30g` a third pull writes 0, 1 pause event |
| `draw` killed after it inserted its event and items, before the Argilla push (blocked on `ref.entity_name` with an `ACCESS EXCLUSIVE` lock) | PASS | `31a {'ungranted': 1, 'running': True, 'locks': 1}`; `31b {'items': 0, 'sample_events': 0, 'argilla_records': 0, 'locks': 0}`; `31c (0, 30, 1, 30)` redraw: 30 items, 1 event, 30 records |
| `draw` killed AFTER the Argilla push and before the commit | NOT RUN | cannot be timed without a stall inside the SDK call; the implementer's `ponytail:` in `sample.py` names it (records without an item that `pull` ignores: the key parses, `open_items.pop` finds nothing). Reviewers would still see them in the UI |
| A writer outside the CLI (direct SQL, another program) ignores the advisory lock | LIMIT | declared by the implementer (choice 2, `ponytail:`); the lock is advisory |

## New findings and LIMITs

| ID | Sev | Reproduction | Measured | Verdict |
|---|---|---|---|---|
| S14-RT5 | LOW | Two types have audit items; the dataset of one was deleted in Argilla (probe `26`: one item re-typed `aaa_ghost` by SQL, no dataset) | `std audit pull` sorts the types, `ArgillaAdapter.pull` raises `LookupError` for the missing dataset, the whole run exits 1. Ghost type sorting first: `26a (1, ...)`, `26b (6, 0, 0, 0)` no verdict for the healthy type. Ghost sorting last: `26c (1, ...)`, `26d (6, 5, 5, 0)`: the earlier type is committed, exit still 1. The fix text says "run `std db migrate`, start Argilla and check STD_WORK_URL, STD_REF_URL and STD_ARGILLA_*"; only the `Detail:` part names the missing dataset (J11). Locks are free afterwards (`26e 0`) | FAIL (LOW): skip and report the type whose dataset is missing, or say which dataset to restore |
| S14-L1 | LIMIT | As `std_app` (the app role) `UPDATE work.audit_item SET verdict='correct', reviewer='forged'` | `27a allowed, 1 row(s)`; `27e [('correct', 'forged', None), ...]`: a verdict with no `verdict_event`, counted by the report (`27f n 1, x 0`). `DELETE` on the item and `UPDATE`/`DELETE` on `work.decision_event` are refused (`27b`, `27c`, `27d permission denied`). The grant is in `0010_audit.sql` (all columns). Needs the app credentials and hostile SQL, which the CLI never issues; a `CHECK ((verdict IS NULL) = (verdict_event IS NULL))` would close it | LIMIT |
| S14-L2 | LIMIT | An Argilla admin adds records whose metadata copies an own item's `batch` with a lenient `value_id` (probe `25`) | `int()` accepts `5_002`, ` 5003 `, Arabic-Indic digits `٥٠٠٤` and `+5006`, and an exact duplicate `(batch, value_id)`; these answers were written as verdicts (`25g`: five items got `wrong_entity` from the stray records' reviewer; only item 5005 got the real reviewer's `correct`, because its stray copy `5005.0` is not an integer string and was skipped: `25e ... 1 responses of foreign records skipped`). Creating records needs the Argilla owner/admin role; an annotator cannot. `value_id` `Infinity` is refused by Argilla (`25c` HTTP 500) so `int(inf)` (OverflowError) cannot arrive | LIMIT (hostile admin; same family as S14-OW4, any workspace user's answer counts) |

## NOT RUN of round 1, now run

| Attack | Verdict | Raw excerpt |
|---|---|---|
| Pull with one type's dataset deleted while another has items | FAIL (LOW) S14-RT5 | see above |
| Crash in the middle of `pull`, then a second pull | PASS | `30d`/`30e`/`30f` above |
| `UPDATE work.audit_item SET verdict` as `std_app` | LIMIT S14-L1 | `27a` |
| Multi-type pull | PASS | `26c-26d`: two types, the first one written and committed, the second failed on its dataset (types are independent transactions) |
| `unsure` bias, mutation gate, `scripts/verify.sh` | not run | `unsure` is out of n by the plan (S14 round 1 `09b`); design question carried with OWNER S14-OW1..OW4. The gate and verify.sh are not allowed in this round |

## Tests of the fixes

| Check | Verdict | Note |
|---|---|---|
| `tests/regression/p1_s14/test_rt1_rt3_concurrent_runs.py` | PASS | asserts 300 events, `verdict_event` equals the event IDs, `items == ceil(0.003 x 1000)`, 2 sample events, no traceback or HTTP 500 in the output, exit 0 or "another"; expected values come from the rate and the test's own data. Timing dependent by nature (two real processes), as it was in my round 1 where the same set-up gave 600 events |
| `test_rt2_redrawn_value.py` | PASS, weak (LOW) | asserts only that the NEW item stays open; an implementation that never writes a verdict for a value drawn twice would pass, and the old item's verdict is not asserted. My probe `23` covers the three combinations and all hold |
| `test_rt4_foreign_records.py` | PASS | asserts 3 own verdicts, 0 `wrong_entity`, the count `2 ... foreign` in the output |
| Hidden skips | PASS | no `skip`, `xfail` or `importorskip` in the four regression files; `# fmt: skip` is a formatter marker |

## OWNER (carried over, not re-tested)

S14-OW1 (`resume` is undone by the next pull with a new verdict), S14-OW2 (pause at 1 of 5), S14-OW3
(top-up size, plan text), S14-OW4 (first response counts), and S13-OW1 (bulk answer for N records).

## Final run (I4)

Re-run by me, once, on the server (clone A at ee9905f): `flock /tmp/std-heavy.lock env PATH=$HOME/.local/bin:$PATH uv run --extra review pytest -q -p no:randomly --runxfail --ignore-glob="*test_zz_*" tests/regression/p1_s13 tests/regression/p1_s14 tests/contract/p1_s13 tests/contract/p1_s14`. Last line: `33 passed, 167 warnings in 319.32s (0:05:19)` (6 regression + 10 S13 + 17 S14 contract tests; my probe copies were excluded and are removed). Log kept on the server, not in the repository.
