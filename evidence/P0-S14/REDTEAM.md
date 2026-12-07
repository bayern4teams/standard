# P0-S14 red team, round 1

Head tested: `a90d732` (step suite re-runs, own probes, own SQL, guards; this file's commit carries
the evidence). Graphs not used (#164): the step is one file (`refdata/merge_suggest.py`), one
migration (`stdwork/0003_merge_suggestion.sql`) and the `std refdata suggest` wiring in `cli.py`;
they and the tests were read directly.

Probe file: `redteam/test_rt_p0s14.py` (5 probes, run by copying into `tests/contract/p0_s14/`
for the run only, removed after — the pattern of P3-S07/P0-S16). Raw outputs: `raw_rerun_failures.txt`
(all three full-data re-run failures), `raw_full_seed_sigterm.txt` (the exit-143 block of run 1),
`raw_run4_probes.txt` (probe run). Own SQL on `work.*`, `ref.*`, `pg_policy`, `pg_trigger`,
`pg_locks`, `pg_stat_activity` and the live containers throughout (D1).

**Result: 11 PASS, 0 FAIL, 1 LIMIT, 2 OWNER, 2 DEFERRED** — no finding falsifies the step; the
two OWNER rows are environment (the OOM-damaged box and its corrupted cached refdb volume), not
step code, and the full-data re-run cannot finish until the owner restores that volume (B2).

## Re-run

| Check | Outcome |
|---|---|
| Run 1: `PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest tests/contract/p0_s14 -q` (`~/std-logs/rt-s14-contract-rerun.log`) | `7 passed, 6 errors in 1567.55s` — all 7 planted-world tests green by me; the 6 full-data tests errored in the module fixture: `std refdata seed --type technology exited 143` (SIGTERM from **outside** pytest after ~24 min; no output; before that the stdwork backend sat 24 min in state R with frozen user time and climbing system time, no lock waits — my own SQL on `pg_stat_activity`/`pg_locks`/`pg_blocking_pids`; container CPU ~6%) |
| Run 3 (same command, plus my probe copy): `~/std-logs/rt-s14-contract-rerun3.log` | `1 failed, 10 passed, 7 errors in 9.60s` — planted 7 + probes green; every full-data fixture now fails at seed with `xlog flush request 5/8C6A4FD0 is not satisfied --- flushed only to 5/7A44A118, writing block 891 of relation base/16387/18233`: the cached volume `std-test-refdb-357229ba` is WAL-damaged (my read of it: the external mid-write SIGTERM of run 1; I never touched the volume, per brief). The 1 failed was a bug in my own probe assertion, fixed |
| Run 4 (`test_p0_s14_full.py` + probe file, `~/std-logs/rt-s14-contract-rerun4.log`) | `4 passed, 7 errors in 7.24s` — all 4 probes green (RT14-01..04); the full-data half fails with the same WAL error **deterministically** (same LSN request) |
| `.venv/bin/python -m pytest tests/unit/test_refdata_merge_suggest.py tests/unit/test_migrate.py -q` | `27 passed in 5.95s` (unit scope of the step; also run by the implementer inside their 384) |
| `scripts/mutation_gate.py --step P0-S14` | `OK, no modules in tests/contract/p0_s14/MUTATE.txt` (`redteam/raw_mutation_gate.txt`) — RT-ALL-02 holds **vacuously by design**: the plan's contract table marks no test M and `MUTATE.txt` (LOCKED) says so; the gate's own `evidence/P0-S14/mutation.json` stays out of this commit per #165 |
| `scripts/verify.sh --cloud --step P0-S14` | **DEFERRED (local)**: full verify runs every suite plus the nested full_verify on this OOM-rebooted box, and its first step would hit the same broken volume; my scope here (step pytest + probes + gate + guards) was re-run by me. Exact command: `bash scripts/verify.sh --cloud --step P0-S14` |
| `bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"` at this file's commit | footer below |

## Attacks

| # | Attack (expected) | Verdict | Observed (excerpt) |
|---|---|---|---|
| 1 | RT-ALL-03: the claims of `HANDOFF`/`progress.md` (built per plan; command wired; migration number `0003` because `0002_lookup_read_only` is taken (#179/#258); StatCan branch not built — no loader, no `partial` column; lead-default P0-S14-Q answers applied), checked in source and files, not the implementer's report (I4) | PASS | `src/standard/migrations/stdwork/` holds `0002_lookup_read_only.sql` + `0003_merge_suggestion.sql`; `cli.py:35,495` wires `suggest` with a redacted `psycopg.Error` path returning 1; no `statcan` loader exists in `loaders/`; the `code`-name exclusion is the locked planted test + the module docstring |
| 2 | Migration-vs-plan check: `0003_merge_suggestion.sql` vs the plan's SQL block (10-phase-0.md §P0-S14) statement by statement | PASS | byte-equal except the header comment and the added `GRANT SELECT, INSERT, UPDATE … TO std_app` (needed: `suggest` runs as `std_app`; 0001 grants only covered old tables); the 0021 GLEIF reason extension is P3-S05, later, documented |
| 3 | RT-ALL-04: read the step diff (`166f2e8` + TEST commits `fd1117d 3846634 b1e8563 12b8e72 40886fd`, `12306bf`) for stubs, dead code, silent `except` (C4, F6) | PASS | no stubs; the only `except` is the CLI's `psycopg.Error` → redacted stderr + exit 1 (RT14-02 shows it firing); `gleif_merged` in the same file is P3-S05 (`a0ee0c4`), outside this step |
| 4 | RT-ALL-05: grep the diff and my raw logs for secrets from `.env` | PASS | the diff adds no literals; my logs carry only `***`-redacted URLs (I redacted every credential before pasting); the CLI error path runs `redact()` |
| 5 | RT-ALL-06: diff for code that runs outside the tested path (`.pth`, sitecustomize, plugins, hooks, `[build-system]`/`[tool.uv]`, git hooks) | PASS | the step's commits touch only `src/standard/refdata/merge_suggest.py`, the migration, the `cli.py` wiring, `tests/contract/p0_s14/`, two unit-test files, `tests/pending.txt` and evidence; nothing runs at install or interpreter start |
| 6 | RT-ALL-01: re-run from a clean clone (`git clone` + `uv sync --frozen` + the step suite) | DEFERRED (local) | the clone would start a container on the same WAL-damaged `std-test-refdb-357229ba` and die the same death; my three in-place re-runs used the committed tree (`git status --short -- src tests` empty). Exact command after volume restore: `git clone … && cd standard && uv sync --frozen && pytest tests/contract/p0_s14 -q` |
| 7 | RT-DATA-03 / RT14-01 on the step tables: `std_app` DELETE; INSERT with `entity_a > entity_b`; INSERT reason `identical_name` (misspelling); INSERT relation_type `sibling`; and the design question of the granted UPDATE | PASS | all four refused (`InsufficientPrivilege`, `CheckViolation` ×3, my SQL in the probe); UPDATE of `status` by `std_app` is the documented P2-S07 reviewer path (finding N2 below); DELETE/TRUNCATE are not granted |
| 8 | RT14-02 (own): a Wikidata `external_concept_version` whose attribute value is a scalar (`{"lei": "RTL0A"}`) instead of the array the loader writes. Expected: the command refuses or ignores; never partial state | LIMIT (#150) | exit 1 `cannot extract elements from a scalar` through the redacted error path; `work.merge_suggestion`, `work.relation_suggestion`, `merge.suggest` events all still 0 rows — fail-closed. Reachable only through hand-inserted content that violates the loader contract (`loaders/wikidata.py` always writes arrays); the step's diff does not use this route, so LIMIT, not FAIL |
| 9 | RT14-03 (own, D7 edges): a skill named `pyq"z (a "quoted" \ thing)` against technology `pyq"z` (evidence must round-trip byte-exact through jsonb); a skill `rtqlang (a (b))` against `rtqlang` (nested parenthetical) | PASS (note N1) | control pair proposed with `skill_name` exactly `pyq"z (a "quoted" \ thing)`; nested case: the code's regex `\s*\([^()]*\)\s*$` strips nothing → no proposal (my planted world, own check) |
| 10 | RT14-04 (own, CIP top-1 at an exact tie): one CIP entity `quantum studies`, two ISCED-F detailed entities (`F1111`, `F2222`) with the same trusted name (similarity 1.0 both). Expected per plan: exactly one `parent`/`name_similarity` proposal (ties deterministic), a second run adds 0 | PASS | exactly one proposal (relation_type `parent`, status `open`, score 1.0, target = one of the tied fields); `counts_second == counts`; my world also produced the two rule-correct `identical_trusted_name` pairs (CIP vs each iscedf, different authorities, same type) — consistent with the whole-rule oracle |
| 11 | RT14-05 (own): the full-data claims with **my own SQL** — second run adds 0, one event per run with the added counts, `ref.entity_redirect` = 0, every suggestion's `event_id` is a `merge.suggest` event, no location/organization identical-name row | OWNER | not run: the full-data fixture cannot build any more (WAL-damaged cached volume, Re-run table; volume restore is B2 owner/lead work and my brief forbids touching `std-test-refdb-*`). T01–T06 and the whole-rule oracle cover these claims on the loaded data (the implementer's run; the 6 tests were green at the Q4 acceptance era per STATUS_REPORT) but I could not re-verify them myself at this head — I4 stays open for this half until the volume is restored |
| 12 | Tests read for weakening (assertions vs the plan, expected values copied from code, hidden skips): both contract files, `p0_s14_refdata.py`, the unit file | PASS | no skip/xfail; `tests/pending.txt` holds only `P1-S15`; every full-data expectation is the test's own SQL oracle (`IDENTICAL_SQL`, `CIP_ISCEDF_SQL`, `SKILL_TECH_SQL` with `MATERIALIZED` per 12b8e72 — a planner fix, not a weakened expectation); `b1e8563` added a third pair the plan's rule gives (stronger, progress.md records it); planted names are ASCII-lower by assertion |
| 13 | Probe area from the brief: the `scipy.stats` mypy C5 exception at pyproject line 87 — justified, minimal, and no other untyped-library workaround crept in | PASS | added by `bb881fa` "**WIP IMPL P1-S14**" (not under this step — P0-S14 never imports scipy; correction F1 below); empirically required: `.venv` scipy 1.18.1 ships **no** `py.typed`, and `mypy --strict` on a two-line `from scipy.stats import beta` probe fails `import-untyped` without the override and passes with it; the override names exactly `scipy.stats` (not `scipy.*`) — a bare `import scipy.stats` still errors, so it is minimal; all three `ignore_missing_imports` blocks carry C5 reason/approval/review comments, and openpyxl, lxml, yaml, pyarrow, argilla ship no `py.typed` and no `types-*` stub is installed (verified in site-packages) — none is a workaround creep; `merge_suggest.py` and the step's tests hold zero `type: ignore` |
| 14 | Attack on the re-run itself: what killed run 1's seed (exit 143) and corrupted the volume | OWNER | no oom daemon active on the box (systemd-oomd/earlyoom inactive, no OOM lines readable); the SIGTERM came from outside my process tree (my pytest survived it and wrote its report; the killed command line was the harness's own `uv run std refdata seed`); after it the container's WAL writes fail deterministically (`xlog flush request 5/8C677BF0 … flushed only to 5/7A44BF20`). Recovery per B2/HANDOFF precedent: `docker volume rm std-test-refdb-357229ba` (owner/lead — forbidden to me) then one full `pytest tests/contract/p0_s14 -q` (~35 min load). Until then every step whose fixture needs `refdb_loaded` will error the same way — the lead should freeze that volume now |

## Findings

1. **F1 (attribution, for the lead):** the brief's "scipy.stats exception added under P0-S14" is
   wrong — pyproject line 87 and git both attribute it to **P1-S14** (`bb881fa`, 2026-11-14,
   owner approval still PENDING, review 2026-12-15). It is justified there (audit/stats.py imports
   `scipy.stats.beta`); P0-S14 neither adds nor needs it.
2. **N2 (design note):** `0003` grants `std_app` SELECT+INSERT+UPDATE on both suggestion tables.
   DELETE/TRUNCATE are refused (row 7) and the UPDATE is the documented P2-S07 reviewer path, but
   it also lets the app role rewrite `evidence`/`score` on open suggestions; RT-DATA-03's blanket
   "suggestion: all writes fail" reading does not match this grant — flagging for the owner's
   triage, the step's own plan text supports mutability ("reviewed in P2-S07").
3. **N1 (plan gap):** "any trailing parenthetical removed" is ambiguous for nested parentheses
   (`rtqlang (a (b))` is left intact by both the code and the T06 oracle SQL — so the contract
   tests cannot distinguish the two readings; row 9, row 12).
4. **N3 (stale evidence, same as P0-S09/S16):** no fresh `verify.json` for the step; I re-ran the
   mutation gate (raw output `redteam/raw_mutation_gate.txt`, vacuous by design; its `mutation.json`
   stays out of the REDTEAM commit per #165); cloud `check_evidence` only checks existence, so the
   8/8 gate holds; a lead run of `verify.sh --cloud --step P0-S14` after the volume restore
   refreshes both.

DEFERRED (local): rows 6 and the `verify.sh` row of the Re-run table (exact commands there).
OWNER: rows 11 and 14 — both reduce to one action: restore `std-test-refdb-357229ba` (B2), then
re-run `pytest tests/contract/p0_s14 -q` and `bash scripts/verify.sh --cloud --step P0-S14`.

---

Guards footer: `bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"` at
this file's commit — `guards exit=0`, summary `check_no_mocks: pass, check_contract_untouched:
pass, check_evidence: pass, check_no_secrets: pass, check_new_todos: pass, check_test_quality:
pass, check_skips: pass, check_sql_building: pass` (8/8; full log `~/std-logs/rt-s14-guards2.log`).
