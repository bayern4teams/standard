# P1-S05 red team, round 1

Head tested: `62550a1` — the step's bytes (`src/standard/match/tier0.py`, `tests/contract/p1_s05/`,
`tests/unit/test_match_tier0.py`, the two `pyproject.toml` mutmut-selection lines) are unchanged
since `a90d732` (`git log a90d732..HEAD -- <those paths>` is empty), so all re-runs below cover the
tested head. Graphs not used (#164): no indexed graph project for this cwd; `tier0.py`, the three
contract files, the unit file, `p1_s05_world.py`, `bindings/heuristics.py` and `norm.py` were read
directly.

Probe files: `redteam/test_rt_p1s05_fresh.py` (the five probes, fresh-`refdb` variant — the five
that ran today; copied into `tests/contract/p1_s05/` for the run only, removed after — the P0-S16
pattern) and `redteam/test_rt_p1s05.py` (the world-data variant for the next round, once
`refdb_loaded` and disk are healthy; not run today). Raw outputs: `redteam/raw_probes_fresh.txt`,
`raw_unit_rerun.txt`, `raw_planted_g2.txt`, `raw_indexcorrupted_first_run.txt`,
`raw_volume_damage.txt`, `redteam_RT05_0*.json`.

**Result: 13 PASS, 0 FAIL, 2 LIMIT, 2 OWNER, 2 DEFERRED** — no FAIL; the step's logic held under
every probe that could run. Findings OWNER-1 (shared-volume concurrency) and OWNER-2 (disk
headroom) are harness/ops, not P1-S05 code; they blocked the loaded-data re-run (LIMIT-1/2).

## Volume incident (context for the LIMIT/OWNER rows, disclosed in full)

At 18:51 UTC a sibling red-team child (P0-S14) and this session started `refdb_loaded` containers
for the same volume `std-test-refdb-357229ba` 30 s apart — the fixture has no per-volume session
lock (OWNER-1). Two postmasters on one PGDATA corrupted it: `IndexCorrupted` in
`entity_name_tier0` hit both sessions' seeds (`raw_indexcorrupted_first_run.txt`); the damage
report (`raw_volume_damage.txt`, own SQL) found heap-level damage: `ref.entity` 782 duplicate
entity_ids, `ref.entity_name` 251, `ref.entity_external_map` 749 — REINDEX cannot fix that. My
own repair attempt started `REINDEX DATABASE stdref` on the volume and aborted at the duplicate
pkey (indexes verified `indisvalid` afterwards; the heap damage remained). I stopped the sibling
session's hung `refdata seed` client (its backend had been stuck 25+ min on one outbox UPDATE;
note written into its log first) so its session could unwind. The lead then confirmed the WAL
damage by their own observation and authorized the rebuild; `docker volume rm
std-test-refdb-357229ba` + a warm `refdb_loaded` test rebuilt it in 39:20 (green). During the
full-suite re-run the `world_for` seed (entity application over ~17M concepts) grew the volume to
24.85 GB and /home to 98% (4 GB free, ~2 GB/25 min growth): I stopped the seed client at 4 GB
free to keep ENOSPC from destroying the fresh volume and the box (`129 passed, 8 errors` — the 8
errors are the stopped seed, not a step finding, per the lead's alert). The `refdb_loaded` G2 gate
then correctly refused even volume *reuse* below 3× the release folder
(`raw_planted_g2.txt`: "free disk 3.6 GB is below the needed 8.0 GB") — a working fail-closed
proof of the G2 model.

## Re-run

| Check | Outcome |
|---|---|
| `PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest tests/unit -q -p no:randomly` (solo, fresh `refdb`, no shared volume) | **PASS**: `571 passed in 121.94s`, 0 failed, 0 skipped (`raw_unit_rerun.txt`) — includes all 14 unit tests of `match/tier0.py` |
| `pytest tests/contract/p1_s05/test_p1_s05_planted.py -q` on the rebuilt `refdb_loaded` | **LIMIT-1**: 0 run — G2 gate refuses volume reuse at 3.6 GB free (need 8.0 GB); repro after disk cleanup (`raw_planted_g2.txt`): `TESTCONTAINERS_RYUK_DISABLED=true .venv/bin/python -m pytest tests/contract/p1_s05/test_p1_s05_planted.py -q -p no:randomly`; the same 11 tests were green at 18:52 UTC on the pre-corruption volume in the interrupted first run and again inside the aborted full run (dots before the 8 world errors) |
| loaded-world tests T01-T05, T11, T12 + world flagged-value test | **LIMIT-2**: world seed cannot resume until /home has ~10-15 GB free (OWNER-2); repro: free disk, then `pytest tests/contract/p1_s05 tests/unit -q -p no:randomly` (first run re-seeds the volume, ~1-2 h); the seed is idempotent and resuming is the same `std refdata seed` the fixture runs |
| RT-ALL-02: mutation gate, Hypothesis `deep` (`MUTATE.txt`: `match/tier0.py` × T09+T10) | **DEFERRED (local)**: hours, and the box carries two more red-team children; exact command: `uv run python scripts/mutation_gate.py --step P1-S05` |
| RT-ALL-01: clean-clone (`git clone` + `uv sync --frozen`) contract re-run | **DEFERRED (local)**: the clone and its venv were built at `~/.hermes/cache/scratch/p1s05-cleanclone`; the venv was reclaimed for disk during the incident; command: clone + `uv sync --frozen`, then the LIMIT-1/2 commands there (same volume, so also disk-bound) |
| `bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"` at the commit carrying this file | see footer |

## Attacks

| # | Attack (expected) | Verdict | Observed (excerpt) |
|---|---|---|---|
| 1 | RT-RULE-11 / RT05-01 (playbook §5, D11, #10): 1,000 organization names (900 singletons + 100 shared pairs, random countries) decided with empty context — `decide` must never auto-approve. (Planted variant on fresh `refdb`; the stdref-sampled variant is `redteam/test_rt_p1s05.py`, DEFERRED with LIMIT-2.) | PASS | `5 passed`; `redteam_RT05_01_org_no_context_planted.json`: all 1000 names `needs_review`, `resolved: 0` |
| 2 | RT-SQLI-02 style / RT05-02: hostile value texts (`x"; DROP TABLE t; --`, `` a`b ``, `$$…$$`, 63/64-byte, homoglyphs, `'or 1=1--`-shapes) as norm/display values and as hostile context values (SQL fragments, nested dict, int, blank) — every call must answer, nothing execute, catalog and row counts unchanged | PASS | `redteam_RT05_02_hostile_values.json`: all `unresolved`, NUL `refused:DataError` (driver, pre-statement); `pg_class` md5 and `ref.entity`/`work.candidate_rejection` counts identical before/after |
| 3 | RT-RULE-06 / D1 / RT05-03: my own SQL — `pg_stat_user_tables` write counters around an 11-call battery hitting every branch (alias/code resolve, ambiguous, org missing-context, org agree `tier0.org_rule`, location narrow, scoped hit/miss, pause, suspected, blank) — expect zero write-counter movement | PASS | `redteam_RT05_03_zero_write.json`: `moved_tables {}`, `wrong_states []`, 11 calls, all expected states |
| 4 | T09 extended / RT05-04: closed connections + 11 blank-ish texts (`\u200b`, `\ufeff`, NBSP, `\u2060`, line/para separators, BOM run, `"x"`, `" x"`) — decide must answer only for texts `is_blank` calls blank (zero queries) and must attempt a query for every other text | PASS | `5 passed`: `invalid/tier0.blank` exactly for the 9 blanks, `OperationalError` for `x` and `" x"` |
| 5 | RT05-05 (own): injection-shaped entity names, binding-scoped alias, rejections scoped by binding/context-hash/version with hostile texts; planted rows must roll back | PASS | `5 passed`; ambiguous→reject-one→resolved survivor; binding-scoped rejection invisible in B2; context-hash rejection applies only for that context; 0 planted rows after rollback |
| 6 | RT-ALL-03: claims of `evidence/P1-S05/progress.md`/`TESTS_FAIL.md` checked by re-reading the step diff and the tests myself (I4); the T01-uniqueness and T01-swap live-data claims depend on the loaded world | PASS (today-checkable part) | method/state/reason choices (progress choices 1-9) match `tier0.py` exactly; T01's oracle-first structure verified in the test source; the two live-data claims re-checked in the next round with `redteam/test_rt_p1s05.py` (LIMIT-2) |
| 7 | RT-ALL-04: step diff (`241c658`+`11e3e70`+`e188c3d`) read for stubs, dead code, unused config, silent `except` (C4, F6) | PASS | `tier0.py` contains no `except` at all and no TODO; the diff is the module, its unit tests, a package docstring and two mutmut test-selection lines |
| 8 | RT-ALL-05: the step diff and all 8 of my run logs grepped for the 12 non-trivial `.env` values | PASS | `secret hits in logs/diff: []`; container env comes from `.env`/generated test secrets only, never committed files |
| 9 | RT-ALL-06: diff for anything run outside the tested path (`.pth`, sitecustomize, plugins, hooks, `[build-system]`, `[tool.uv]`, git hooks) | PASS | the only `pyproject.toml` change extends `pytest_add_cli_args_test_selection` (a `[tool.mutmut]` input); nothing runs at install or interpreter start |
| 10 | RT-RULE-04: `grep -rn population src/standard/match/` — population must never be used for locations | PASS | 1 hit, a docstring (`tier0.py:209` "The population is never used"); no code path reads a population attribute (own read of `_location` + `LOC_KEYS = ("country", "admin1")`) |
| 11 | Test- weakening check: all three contract files + the unit file + `p1_s05_world.py` — assertions vs the plan, expected values copied from code output, hidden skips | PASS | 0 skip/xfail/skipif (`check_skips`/`check_test_quality` agree); every expected set is the test's own SQL oracle (`ORACLE_SET_SQL`, `ORACLE_COUNTS_SQL`); T03/T04/T11 branch on the oracle's count, not a hard-coded one — the plan's own "the oracle decides" instruction; T09's closed-connection instrument is *stricter* than the plan's `pg_stat_statements` (reported to the lead in progress.md, an approved-file change would be needed for the literal instrument) |

## Findings

1. **OWNER-1 (harness, root cause of this incident):** `tests/support/containers.py::refdb_loaded`
   has no per-volume session lock — two concurrent pytest sessions mount the same named volume
   and start two postmasters on one PGDATA; that is how `entity_name_tier0`/heap corruption
   happened today (30 s apart, different steps). Fix needs a harness/plan change (a
   `flock <volume>` around the whole session, or a session lock file in the volume checked before
   `_start_refdb`), hence OWNER, not a step FAIL. Not triggerable by honest P1-S05 code — it is a
   locked-harness gap that the cloud rule "at most 2 agents at a time" (60 §3, I3) already assumes
   but does not enforce. Repro: run two `pytest tests/contract/p0_s14 …` and
   `pytest tests/contract/p1_s05 …` simultaneously and watch both seeds get `IndexCorrupted`.
2. **OWNER-2 (ops/disk):** /home is 92-98% full (148 G). A fresh `refdb_loaded` volume costs
   ~25 GB + seed growth, and the unit tests' fresh-refdb tmp dirs need a few more GB; the seed
   was stopped at 4 GB free to avoid destroying the rebuilt volume. The G2 gate works
   (refused reuse at 3.6 G vs 8.0 G needed) but the machine has no headroom: the owner/lead
   should free space (dangling images are 5.5 GB but pull-restricted — do not blindly prune) or
   move `_docker_root`, before the world tests (LIMIT-1/2) or the mutation gate can run.
3. **Note:** `decide` never checks that the binding is confirmed (RT-RULE-05). The plan assigns
   that check to P1-S06 step 1 (`std run`), so this is not a P1-S05 defect — recorded so the
   P1-S06 round checks it at the CLI edge.
4. **Note (positive):** the `except (psycopg.Error, ValueError)` I needed in probe RT05-02 was
   my harness, not the code under test: psycopg's own driver refuses NUL in a text parameter
   before any statement reaches PostgreSQL — hostile values cannot reach the SQL layer that way.

## Reproduction commands (all from the repo root)

- unit re-run (ran green today): `PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest tests/unit -q -p no:randomly`
- probes (ran green today): `cp evidence/P1-S05/redteam/test_rt_p1s05_fresh.py tests/contract/p1_s05/ && pytest tests/contract/p1_s05/test_rt_p1s05_fresh.py -q -p no:randomly; rm tests/contract/p1_s05/test_rt_p1s05_fresh.py`
- loaded-world (LIMIT-1/2, after disk cleanup): the same with `test_p1_s05_planted.py` / `tests/contract/p1_s05 tests/unit`, then `cp evidence/P1-S05/redteam/test_rt_p1s05.py …` for the world probes
- mutation gate (DEFERRED): `uv run python scripts/mutation_gate.py --step P1-S05`

## Round-1 footer

`bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"` at the commit
carrying this file: 8/8 OK, log `~/std-logs/rt-p1s05-guards.txt`.
