# P0-S16 red team, round 1

Head tested: `ecafc1f` (step suite re-run, all probes, guards) plus the clean-clone re-run at
`1b7f913` (the two later commits change the libpostal image ID and the allowlist, not the profile
code, its tests or their fixtures: `git log ecafc1f..1b7f913 -- src/standard/profile src/standard/bindings
tests/contract/p0_s16 tests/support` shows only `tests/support/containers.py`, the #295 image-ID
supersession, which the P0-S16 fixtures never start). Graphs not used (#164): the step is three
small new files (`profile/discover.py`, `profile/profile.py`, `bindings/heuristics.py`) plus the
`cli.py` wiring; they and the callers (`db/ident.py`, `config.py`) were read directly.

Probe file: `redteam/test_rt_p0s16.py` (7 probes, run by copying into `tests/contract/p0_s16/`
for the run only, removed after — the pattern of P3-S07). Raw outputs: `redteam/raw_run1.txt`,
`raw_run2.txt` (RT16-02 readonly recount), `raw_run3.txt` (all seven pass), `raw_contract_rerun.txt`,
`raw_clean_clone.txt`. Own SQL on `work.*`, `system.query_log`, `information_schema` and the
fixture tables throughout (D1).

**Result: 15 PASS, 0 FAIL, 0 LIMIT, 0 OWNER, 3 DEFERRED** — the step holds; findings 1 and 2 are
low and for the lead's triage, notes 3 to 5 are observations.

## Re-run

| Check | Outcome |
|---|---|
| `PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest tests/contract/p0_s16 -q` at `ecafc1f` | `43 passed in 142.01s`, 0 failed, 0 skipped — equals the Q4 acceptance (`~/std-logs/q4-p0s16.log`, 43 passed at `9b9edcb`); the step's sources and tests are byte-identical between the two heads |
| RT-ALL-01: `git clone` into a scratch folder + `uv sync --frozen` + the same suite at `1b7f913` | `43 passed in 123.44s`, 0 skipped (`raw_clean_clone.txt`) — same counts as the implementer and as my in-place re-run |
| `bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"` | 7 of 8 guards pass at `ecafc1f`; `check_evidence` fails only with `evidence/P0-S16/REDTEAM.md is missing (ACCEPT needs it)` — satisfied by this file; 8/8 at the commit carrying it |
| `scripts/verify.sh --cloud --step P0-S16` (full: all 384+ tests, mutation gate, nested full_verify) | **DEFERRED (local)**: hours on this box, which is also running a background image pull; the step's own pytest scope and the guards were re-run by me (rows above). Exact command: `bash scripts/verify.sh --cloud --step P0-S16`. The Q4 live acceptance of the suite itself is in `evidence/P0-S16/progress.md` |
| `evidence/P0-S16/verify.json` | stale: `git_sha 4de9882`, 2026-10-28, `status "failed"` (the old mutation-stage config gap), `worktree_dirty true` — written before the implementation; no `mutation.json`. Cloud `check_evidence` only checks existence, so the gate holds; see finding 2 |

## Attacks

| # | Attack (expected) | Verdict | Observed (excerpt) |
|---|---|---|---|
| 1 | RT-SQLI-01 PostgreSQL hostile names: T02 re-run plus my `{`, `}` and `x"; DROP TABLE t2; --` schema/table/column names (`gen.hostile_identifier` draws none of these). Expected: profiled verbatim, the fragments inert, nothing else changes | PASS | `RT16-02b PG curly/drop names verbatim: [('cu{rly}s', 'x"; DROP TABLE t2; --', 'v'), ('public', 't2{a}', 'v')]`, run `done`, `t2` intact (2 rows) |
| 2 | RT-SQLI-01 ClickHouse hostile names: table/column names `cu{rly}x`, `pct%sx`, `back\slash`, `x"; DROP TABLE t2; --`, column `d{b}%s`. Expected: verbatim rows (no bind-marker reading, `CH_STREAM` has no parameters), `system.columns` and table `t2` unchanged | PASS | all 8 rows profiled with exact counts (3/2, 3/3); `cols_after == cols_before`, `t2 == 7`; T02 itself green in the re-run |
| 3 | RT16-01 (own): a legal PostgreSQL table name containing `%` — `pct%srt16.cost%vat` next to a healthy table. Expected per the step's own per-table error model: that table reported, the rest profiled | PASS (low, F1) | exit 1, `status='failed'`, `profiled=[]`, `healthy_table_profiled=False`, error `IdentifierError: percent sign (%) ... rename the column or table`; source snapshot unchanged — fail-closed with the locked #240 message, but the whole DB goes unprofiled |
| 4 | RT-RULE-06 / mode-R proof, PostgreSQL: a discovered VIEW whose column calls a SECURITY DEFINER INSERT function, app connected as the superuser that could write. Expected: `SET TRANSACTION READ ONLY` blocks it (my own SQL on the audit table), the view reported per table, the run finishes and profiles the rest | PASS | `audit rows before=0 after=0`; `exit=0 status='done' error='error: cannot execute INSERT in a read-only transaction: public.v_fire'`; `profiled=[rt16_audit.msg, rt16_base.name, v_plain.name]`, no `v_fire` row |
| 5 | RT-RULE-06, ClickHouse: `readonly=1` on every data query, own SQL on `system.query_log` (`Settings['readonly']`) of the profile user — my own check, as D1 | PASS | `Selects by the app user: 18, with readonly=1: 15`; the three without it are the `clickhouse_connect` handshake (`version(), timezone()`, `FROM system.settings`, `AS check`), which read no user data (note 3); T98 (all named queries readonly=1) green in the re-run |
| 6 | 03 §10 zero-write re-run: T03 PG (`pg_stat_user_tables` counters + `information_schema.columns` before/after) and T03 CH (`system.query_log` write kinds of a user holding ALL) | PASS | both green in `raw_contract_rerun.txt`; the ACCEPT commit's "zero-write proofs" claim re-verified myself (RT-ALL-03) |
| 7 | RT-SQLI-02-style hostile values through the profiler: T01 re-run (quotes/control/script/sql/long/rtl values, blanks, NULLs, JSON, arrays) plus my ClickHouse String values that are not valid UTF-8 and one with a NUL byte (`unhex`). Expected: counted exactly, or the table reported and skipped; never a whole-run crash | PASS | T01 all counts = own SQL (both kinds); RT16-04: `row_count 4, distinct_count 4 = uniqExact`, run `done`, `error=None` |
| 8 | RT16-05 (own, B6/privacy, step 4): sentinel values in a PG and a CH column; after the runs no sentinel may appear in any `work.profile_column` field, `profile_run.error` or the CLI output | PASS | `6 stored/output fields scanned, 0 sentinel hits` (per run: all scanned profile_column fields as one string, plus its error and the CLI output); `languages` keys stayed 2-letter, `delimiter_candidates` keys exactly `,;|` |
| 9 | RT16-06 (own): two concurrent `std profile run` on one source; an empty table; an all-NULL table. Expected: both complete, aggregates field-equal (all 13 stored stat fields) and equal to my SQL, zero/NULL rows for the degenerate tables | PASS | `two concurrent runs field-equal over 3 columns`; main `row_count/distinct_count` = own SQL `(125, 124)`; empty: 0/0/0, `p50/p95/max` NULL, `languages {}`; all-NULL: 10/0/10 |
| 10 | RT-ALL-03: claims of `ACCEPT P0-S16` ("profiling suite green on Q4 rerun, zero-write proofs included") checked by my own runs and SQL, not the implementer's output (I4) | PASS | rows above; two claims verified with own SQL (readonly settings via `system.query_log`, zero-write via counters + audit table) |
| 11 | RT-ALL-04: read the step diff (`af3b867`: discover/profile/heuristics/cli/pyproject line) for stubs, dead code, unused config, silent `except` | PASS | no stubs; the per-table `except psycopg.Error`/`ChDatabaseError` yield an error line (tested by T04/RT16-03), the run-level `except Exception` stores the redacted error and re-raises — neither is silent; the broad CLI `except` prints one redacted line |
| 12 | RT-ALL-05: grep the diff and my raw logs for secrets of `.env` (22 values incl. URL password candidates) | PASS | only non-secret literals (`postgres`, `clickhouse`, `standard`) shared; no password or URL appears in the diff or `raw_run*.txt`; T06 prints only `values=[...]`, fixture reprs carry no password |
| 13 | RT-ALL-06: diff for anything run outside the tested path (`.pth`, sitecustomize, plugins, hooks, build-system, `[tool.uv]`, git hooks) | PASS | the diff adds `src/` files, a lazy CLI wiring and one `[tool.mutmut]` test-selection line; nothing runs at install or interpreter start |
| 14 | RT-ALL-01: re-run from a clean clone (`git clone` + `uv sync --frozen`) — the step's contract suite | PASS | `43 passed in 123.44s` at `1b7f913`, same counts (see Re-run) |
| 15 | RT-ALL-02: mutation gate with Hypothesis profile `deep` over `MUTATE.txt` (3 modules, T06 + T90-T98) | DEFERRED (local) | not run here: the gate is hours (T06 drives the CLI per example) while this box carries a background image pull; today's P0-S04/S09/S12 gate-rerun commits were themselves blocked on the missing libpostal image. Exact command: `uv run python scripts/mutation_gate.py --step P0-S16` (profile `deep`) |
| 16 | Huge schema wall clock (>~200 tables, one read-only transaction and stream per table; T05 proves the 2M-value RSS bound only) | DEFERRED (local) | no timeout machinery exists (no `statement_timeout` set); timing on a wide owner database is P0-S17 T04's live acceptance, whose exact command is in 10-phase-0.md |
| 17 | Tests read for weakening (assertions vs the plan, expected values from code, hidden skips): all four test files + `p0_s16_profile.py` | PASS | no skip/xfail; `tests/pending.txt` lists only `P1-S15`; every count comes from the test's own SQL (`pg_counts`/`ch_counts`/`expected_shares`); T01 checks the oracle against the generator first; T90-T98 are the owner-approved extra killers (they import `standard.*` by design); T06's Hypothesis example prints values only |

## Findings (none is a FAIL)

1. **LOW (F1), whole-run abort on `%` in any identifier (RT16-01).** A PostgreSQL source table
   legally named `cost%vat` makes `std profile run` end with `status='failed'`, exit 1 and **zero**
   profiled columns — healthy tables included — while the run's own documented model (its
   docstring, choice 1, T04) is to report the unreadable table and go on. No data risk (read-only,
   redacted clear message), and the rejection itself is the locked owner rule #240 with the
   generator's hostile set excluding `%`, so this is not a FAIL for the step; catching
   `IdentifierError` per table would match the per-table model. The CLI's generic `Fix: run
   std db migrate, ...` hint is misleading for this cause. Repro: `cp redteam/test_rt_p0s16.py
   tests/contract/p0_s16/ && pytest tests/contract/p0_s16/test_rt_p0s16.py -k RT16_01 -s`
   (then remove the copy).
2. **LOW (F2), stale evidence:** `verify.json` is from 2026-10-28 at `4de9882` with
   `status "failed"` (predates the implementation) and there is no `mutation.json`; same finding
   as P0-S09 round 1. Cloud `check_evidence` checks existence only, so the 8/8 gate holds; a lead
   run of `verify.sh --cloud --step P0-S16` would refresh both.
3. **Note:** the three `clickhouse_connect` handshake SELECTs (`version(), timezone()`,
   `system.settings`, ping) run without `readonly=1` (client artifact, no data read); every query
   that reads the source carries it.
4. **Note:** views are profiled like tables (`information_schema.columns` / `system.columns` do
   not exclude them): a PG view is force-scanned (`count(*)` + the GROUP BY stream over the
   view's underlying query — potentially expensive on the owner's databases at P0-S17 T04), a CH
   view gets `row_count 0` (ponytail choice 7). The plan names no view rule.
5. **Note:** lingua assigns language codes to random non-UTF-8 byte garbage (observed
   `{'cy','lg','so','zu'}` on 4 undecodable values); deterministic, and only aggregates are stored.

DEFERRED (local): rows 15 and 16 (exact commands there) and the full `verify.sh --cloud --step
P0-S16` from the Re-run table.
