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
