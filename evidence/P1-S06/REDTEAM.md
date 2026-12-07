# P1-S06 red team, round 1

Head tested: `b1cf7d8` — the step's bytes (`src/standard/match/pipeline.py`,
`tests/contract/p1_s06/`, `tests/unit/test_run_tiers.py`, the CLI `run --tiers` wiring) are
byte-identical from the step's close (`97ff2ab`) to the tested head (`git diff 099fcc8..HEAD --
<those paths>` is empty), so every re-run below covers the step as merged. Since the close the
module received two later-phase touches (`git diff 97ff2ab..HEAD -- pipeline.py`: `7b7edbf` P1-S07
recovery — a `location`/`country` context path the skill-binding tests never enter — and `366abac`
P3-S06 — the `entity_split` skip, attacked by probe RT06-05). Graphs not used (#164): no indexed
graph project for this cwd; `pipeline.py`, `cli.py::run_command`, `confirm.py`, both contract
files, `p1_s06_world.py`, `support/cli.py`, the stdwork migrations 0001/0004 and the plan section
(20-phase-1.md 428-457) were read directly.

Probe file: `redteam/test_rt_p1s06.py` (5 probes, copied into `tests/contract/p1_s06/` for the run
only, removed after — the P0-S16/P1-S05 pattern). Raw outputs: `raw_contract_rerun.txt` (contract
suite re-run), `raw_probes_run1.txt`/`raw_probes_run2.txt` (my own probe-harness errors in
RT06-02/05 — snapshot ordering and an unregistered action name; the code under test was never the
failing party), `raw_probes_run3.txt` and `raw_probes_run4.txt` (5/5 pass, run 4 with the printed
evidence lines). Own SQL on `work.run`, `work.value_mapping`, `work.decision_event`,
`work.observed_value`, `work.source_binding` and `pg_locks` throughout (D1).

**Result: 12 PASS, 0 FAIL, 0 LIMIT, 0 OWNER, 3 DEFERRED** — the step held under every probe that
could run, including a SIGKILL between committed batches. Findings 1-3 are low and for the lead's
triage; notes 4-5 are observations.

## Re-run

| Check | Outcome |
|---|---|
| `PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest tests/contract/p1_s06 -q -p no:randomly` at the tested head | `10 passed in 179.42s`, 0 failed, 0 skipped (`raw_contract_rerun.txt`) — the 10 tests the step names (T01-T06, X01-X04), solo on this box (siblings p1_s07/p1_s08 suites finished first; one pytest at a time) |
| `.venv/bin/python scripts/mutation_gate.py --step P1-S06` | exit 0, `mutation_gate: OK, no modules in tests/contract/p1_s06/MUTATE.txt` — vacuous pass per 03 §6 (#167), `evidence/P1-S06/mutation.json` now present with `"modules": []`, reason `"no modules"` (the artifact was missing before this round; the P1-S08 round-1 gate artifact is the precedent). See finding 3 |
| `bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"` | 8/8 at the commit carrying this file (footer) |
| `scripts/verify.sh --cloud --step P1-S06` (full suite + gate) | **DEFERRED (local)**: hours on this box, which is carrying sibling red-team children and runs at 95% disk; the step's own pytest scope, the gate scope and the guards were re-run by me (rows above). Exact command: `bash scripts/verify.sh --cloud --step P1-S06`. Note: `evidence/P1-S06/verify.json` does not exist at all (finding 2) |
| RT-ALL-01 clean clone (`git clone` + `uv sync --frozen` + the suite) | **DEFERRED (local)**: the worktree alone is 2.5 GB (`du -sh --exclude=.venv --exclude=.git .`) and /home is at 7.7 GB free with a 5 GB floor and two sibling agents working; the clone + its venv would breach it (the P1-S05 round-1 decision, same disk). Command there: clone, `uv sync --frozen`, `pytest tests/contract/p1_s06 -q -p no:randomly` |

## Attacks

| # | Attack (expected) | Verdict | Observed (excerpt) |
|---|---|---|---|
| 1 | RT06-01 (own) / RT-RULE-05 + D8 step 1 + parser edges: a `suggested` binding on another column of the source, a nonexistent binding, `--tiers 07/x//=-1`, `--tiers 0,0`. Expected: every refusal exits non-zero with the plan's message, writes NO `work.run` row and leaves no advisory lock | PASS | `RT06-01 pending-binding refusal: exit=1 msg=error: binding not confirmed: binding 2 is suggested. Fix: the owner confirms it ...`; `no binding 99999999` exit 1; tier edges all non-zero with the right message (`bad --tiers`, `tier 7 arrives in Phase 2`); `work.run` empty after every refusal, `lock_held` false; `--tiers=0,0` collapses to `tiers=[0]` and runs (RT06-01, `raw_probes_run4.txt`) |
| 2 | RT06-02 (own) / RT-SQLI-02 hostile raw values through stream + COPY + mappings: `x"; drop table t; --`, quotes, backslashes, `$$`, `{}`, Cyrillic homoglyph, RTL mark, combining accent, emoji, 200-char value planted in the source. Expected: run `done`, every value byte-exact in `observed_value` and mapped exactly once with event action AND payload agreeing with its state, source catalog+data md5 unchanged, no duplicate current rows, no orphan mapping-events | PASS | `RT06-02 hostile values: total=27 calls={'tier0': 27}` — 9 hostile values byte-exact, all checks green; source `(cat, rows, table)` identical before/after the run (`raw_probes_run4.txt`) |
| 3 | RT06-03 (own) / crash mid-chunk: 20 018 distinct values, SIGKILL the process group between committed batches (after batch 1's transaction), then run again, then a third run. Expected: batch transactions atomic (no half-batch, no duplicate current row, every mapping row's event action matches), the advisory lock dies with the killed session, the next run decides exactly the undecided values, the third run makes zero calls (X1.1 after a crash) | PASS | `RT06-03 SIGKILL mid-run: killed_status=running decided=5000 total=20018 run2_calls=15018 run3_calls=0`; duplicates query empty, event/state mismatch count 0, lock released; final `len(current)==20018` (`raw_probes_run4.txt`). Stale `'running'` row: finding 1 |
| 4 | RT06-04 (own) / D18 + D35 + claims 2/6 with my own SQL: after a fingerprint change (new policy version), the 8 `resolved` + the `invalid` mapping rows are untouched (same `mapping_id`, same old fingerprint), unchanged decisions write no row, the 9 non-final values are re-evaluated on EVERY such run (the `ponytail:` limit of progress choice 2, restated here as repro), `run.counts.states`/`distinct_values` equal my own GROUP BY, every current row's event action and `payload->>'state'` agree with its state | PASS | `RT06-04 final reuse: run2_calls=9 run3_calls=9 rows_after=18 states={'invalid': 1, 'resolved': 8, 'ambiguous': 3, 'unresolved': 6}` — zero new mapping rows, finals untouched, counts = own SQL (`raw_probes_run4.txt`) |
| 5 | RT06-05 (own): the `entity_split` skip in the CURRENT head's `SELECT_SQL` (added at `366abac`, a later-phase guard inside this module): plant a `needs_review`/`entity_split` current row (close + insert — `value_mapping_close_only` blocks any other UPDATE even for std_admin, itself verified), change the fingerprint, run. Expected: that value is never re-evaluated (calls exclude it), the other 8 non-final values still run | PASS | `RT06-05 entity_split skip: run_calls=8 (non-final 9, split one skipped)`; planted row keeps its `mapping_id`, state and fingerprint (`raw_probes_run4.txt`) |
| 6 | RT-DATA-06 (run-vs-run half): T04 re-run (two real processes on 150 000 values, lock watched in `pg_locks`) + X04 re-run (session holds `pg_try_advisory_lock(hashtext('std.run'), binding_id)`): one refused with "run already active for binding", no `work.run` row for the refused one, one current mapping per value | PASS (review-pull half DEFERRED) | both green in `raw_contract_rerun.txt` (`10 passed`); `run` concurrent with `review pull` needs the review stack — "Argilla in cloud: no" (60 §5), so DEFERRED (local) with the phase-1-end full verify; counted as the third DEFERRED |
| 7 | RT-ALL-03: claims checked myself, not from the implementer's output (I4): `standard.__version__` from `importlib.metadata` (`.venv/bin/python -c "import standard; print(...)"` = `0.1.0`); "second run without matcher calls" (T01 re-run + RT06-03 run3); "one event per value, batched, COPY into temp then INSERT..SELECT" (`pipeline.py` read: `TEMP_SQL`/`COPY_SQL`/`CLOSE_SQL`/`INSERT_MAPPING_SQL` inside one `work.transaction()`); refused runs write no run row (RT06-01, X04 re-run); guards exit 0 (my own run, footer) | PASS | claims verified; the `b-s06-impl-*.log` 456-passed claim could not be read here (the logs live on the server clone, not this box — note 5); my re-runs cover the substance directly |
| 8 | RT-ALL-04: step diff (`215095a`+`57d1627`..`97ff2ab`) read for stubs, dead code, unused config, silent `except` (C4, F6) | PASS | no stubs/TODO in the diff; `pipeline.run`'s `except Exception` marks the run `failed` with the redacted error and re-raises, the CLI's prints one redacted line — neither silent; `parse_tiers`' `except ValueError` converts to the J11 Fix message; the `ponytail:` comment in `_decide_batch` documents the fingerprint limit (finding 4) |
| 9 | RT-ALL-05: the step diffs and all 5 of my raw logs grepped for the 4 non-trivial (>= 6 char) secret values of `.env` (PASSWORD/API_KEY/SECRET/TOKEN keys) | PASS | no hit in `git show 215095a`, `git show 57d1627` or any `raw_*.txt` (one trivial 0-length artifact line from the commented `.env` lines matched everywhere and was excluded); the `check_no_secrets` guard agrees (footer 8/8) |
| 10 | RT-ALL-06: diff for anything run outside the tested path (`.pth`, sitecustomize, pytest plugins/hooks, `[build-system]`, `[tool.uv]`, git hooks, install-time code) | PASS | the diff adds `src/standard/match/pipeline.py`, 3 lines to `__init__.py` (`importlib.metadata.version`), a `--tiers` argparse line + `run_command` body, two test files, `MUTATE.txt`, `pending.txt` and evidence; nothing runs at install or interpreter start |
| 11 | RT-ALL-01: clean-clone contract re-run (`git clone` + `uv sync --frozen` + suite) | DEFERRED (local) | disk: worktree 2.5 GB vs 7.7 GB free, 5 GB floor, siblings active (Re-run row). Command: clone + `uv sync --frozen`, then `PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest tests/contract/p1_s06 -q -p no:randomly` |
| 12 | RT-ALL-02: mutation gate (`MUTATE.txt` lists no module and no M test by design — the plan's P1-S06 table marks no M) | PASS (vacuous, #167) | my own run: exit 0, `mutation.json` = `{"modules": [], "pass": true, "reason": "no modules"}` — legal per 03 §6; core module `pipeline.py` is therefore never mutated: finding 3 (the test writer's open question 1, still unanswered) |
| 13 | Full `scripts/verify.sh --cloud --step P1-S06` (guards+lint+whole suite+gate+`verify.json`) | DEFERRED (local) | hours on this box (see Re-run row); `verify.json` absent entirely (finding 2). Exact command: `bash scripts/verify.sh --cloud --step P1-S06` |
| 14 | Tests read for weakening (assertions vs the plan, expected values copied from code output, hidden skips): both contract files + `p1_s06_world.py` + `test_run_tiers.py` | PASS | 0 skip/xfail/import of `standard.*` in the contract folder; every expected value is the test's own construction or SQL (`w.expected`, `ACTION_OF_STATE` from the plan's step 6, T06's own `as_of`); X01's two-format `counts` tolerance is the documented reading of a plan-silent field, not a weakening; T01 pins zero NEW events literally (progress choice 5, plan open question 3) |
| 15 | `run` concurrent with `review pull` (RT-DATA-06's second half) | DEFERRED (local) | needs the review stack (Argilla), which does not start in the cloud (60 §5 marker exclusion); re-check at the phase-1-end attack run |

## Findings (none is a FAIL)

1. **LOW, stale `running` row after SIGKILL (RT06-03).** A killed run leaves its `work.run` row
   with `status='running'` forever — progress claim 9 covers exception-failures only (those do get
   `'failed'`); no crash reconciliation exists and the plan names none. Harmless for the rules
   (lock dies with the session, the next run completes and re-derives everything — verified), but
   a monitoring query on `status='running'` will see ghosts. Repro: `cp
   evidence/P1-S06/redteam/test_rt_p1s06.py tests/contract/p1_s06/ && pytest
   tests/contract/p1_s06/test_rt_p1s06.py -k RT06_03 -s` (then remove the copy); excerpt in
   `raw_probes_run4.txt`.
2. **LOW (evidence), `evidence/P1-S06/verify.json` does not exist** (and did not at the round
   start — the folder held only `progress.md` + `TESTS_FAIL.md`): the step's final
   `verify.sh --cloud --step` was never run on this layout (the implementer ran server-side
   pytest + guards instead). `check_evidence` checks existence only for what ACCEPT needs, so the
   8/8 gate holds; a lead run of the DEFERRED row-13 command would write it. `mutation.json` —
   this round added it (Re-run row).
3. **For lead decision, `pipeline.py` (a core module, 02 §2) is never mutated**: the plan's P1-S06
   table marks no test M, so `MUTATE.txt` is empty and the gate passes vacuously (legal, #167 —
   verified myself, row 12). The test writer's open question 1 (mark T01+T03 M and list the
   module) is still unanswered in the evidence. The probes here pin T01/T03-style behaviour
   externally (rows 3-5), which is what mutmut would otherwise check internally.
4. **Note, the fingerprint re-evaluation loop** (progress choice 2, `ponytail:` comment): after
   any fingerprint change, the 9 non-final values are decided again on EVERY later run until each
   decision actually changes (RT06-04: `run2_calls=9 run3_calls=9`, zero rows). Documented and
   plan-silent; at scale it is 9 decides/value/run, not a correctness issue.
5. **Note:** the implementer's logs `b-s06-impl-*.log`/`b-s06-test-1.log` (referenced by
   progress.md/TESTS_FAIL.md) live on the server clone, not in `~/std-logs` of this box — the
   "456 passed" claim is unverifiable here; my own re-runs substitute for it (row 7).

## Reproduction commands (all from the repo root)

- contract re-run (ran green): `PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest tests/contract/p1_s06 -q -p no:randomly`
- probes (ran green): `cp evidence/P1-S06/redteam/test_rt_p1s06.py tests/contract/p1_s06/ && .venv/bin/python -m pytest tests/contract/p1_s06/test_rt_p1s06.py -q -p no:randomly -s; rm tests/contract/p1_s06/test_rt_p1s06.py`
- gate (ran, vacuous): `.venv/bin/python scripts/mutation_gate.py --step P1-S06`
- verify.sh (DEFERRED): `bash scripts/verify.sh --cloud --step P1-S06`

## Round-1 footer

`bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"` at the commit
carrying this file: 8/8 OK, log `~/std-logs/rt-p1s06-guards.txt`.
