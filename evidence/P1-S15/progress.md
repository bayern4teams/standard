# P1-S15 progress

## Test writer (2026-12-05)

Done:

- Full contract suite written under `tests/contract/p1_s15/` per the plan table (T01-T05):
  `test_p1_s15_exit.py` (T01 X1.1, T02 X1.2, T03 X1.3 + the P1-S09 grep guard),
  `test_p1_s15_verify.py` (T04, `full_verify`, the P0-S17 T03 pattern),
  `test_p1_s15_acceptance.py` (T05, `acceptance`, owner-gate pattern), `p1_s15_world.py` (the
  3-binding world), `conftest.py` (sys.path for the reused steps, as P3-S10's), `MUTATE.txt`
  (no M test, as P0-S17/P1-S10/P3-S10). `tests/pending.txt`: `P1-S15`.
- The world REUSES the locked helpers (F5): `p1_s04_world` (env, owner pty, logins),
  `p1_s06_world` (`spellings`), `p1_s08_world` (`prepare` pieces, plans, scripts, DBA parts),
  `p1_s09_world` (`make_raws` hostile spellings), `p1_s10_world` (`undo_ok`, `history_of`,
  `assert_undone`), `p1_s12_world` (chained-context pattern), `p0_s17` (`_read_only_proof`,
  03 §10). No world was re-invented; the decision units come from a REAL `std run`, not planting.
- RED proof: `1 failed, 3 passed, 1 deselected in 49.75s` (log `~/std-logs/q1-p1s15-red.log`,
  `--runxfail`, `-m "not full_verify"`). Green-by-reuse: T01, T02, T03 (the exit criteria already
  hold on the built phase — the honest reading, as P3-S10 recorded). Red: T05 (owner gate: the
  owner's stdwork at `STD_WORK_URL` is not reachable in the agent's context; the repo `.env`
  already holds `SRC_DIFFBOT_*`/`SRC_ZOOMINFO_*`). Not run by an agent: T04.
- Guards: `ruff check` clean, `check_test_quality`, `check_no_mocks`, `check_skips` OK;
  collection 5/5.

Choices the plan left open (recorded for the lead):

1. T05 evidence goes to `evidence/P1-S15/acceptance/<db>.json`, not the shared
   `evidence/acceptance-<date>/` of P0-S17 — a rerun must not touch an accepted round
   (`evidence/acceptance-2026-12-05/` is accepted; it stays untouched).
2. T05 pins the owner-only confirmations (bindings, `write_mode R`, 1-3 per source) as
   precondition GATES with the owner command names in the message, and automates only the
   `std run` + 03 §10 proof + the #101 batch check + the state-count evidence. The plan's
   "run by the owner" typing itself cannot be automated without faking the owner (02 §4).
3. The X1.3 guard matches the four words of the plan text (`CREATE TABLE AS`, `VACUUM FULL`,
   `CLUSTER`, `pg_repack`) case-insensitively with word boundaries over
   `src/standard/writeback/*.py`; it is clean on the current source.

Next: the IMPL/acceptance commits clear the `P1-S15` line in `tests/pending.txt` (the three
green tests are strict xpass while the line is in place — P3-S10's accepted precedent); the
lead runs T04 via `verify.sh`; the owner runs T05 (90-owner-actions.md §3 + the confirmations).

Open questions for the lead: none beyond the owner-run scripting of choice 2 (same item as
P3-S10 T04).

Graphs note (E1, #164): codebase-memory has no indexed project for this working directory (the
runtime reported it), so the reuse map came from `search_files`/reads over the locked step
directories — the graphs would have added nothing the greps did not.

## Red team (2026-12-09)

Done: round 1 (`REDTEAM.md`), 11 rows: 8 PASS, 0 FAIL, 0 LIMIT, 2 OWNER, 1 DEFERRED.
Guards `run_all.sh --cloud` at `03298a4`: 8/8, exit 0 (raw in `redteam/`). The task's attack
family ran end to end: the strict-XPASS seam (crafted JUnit into both locked guards, the live
XPASS at `03298a4`, the planted-regression mask probe `xfailed` in `p1_s15` vs `FAILED` in
`p1_s12`), the member-evidence independence of the gate (nothing reads member `verify.json`/
`REDTEAM.md`; T04 mtime-gates its own fresh artifact), interrupted runs (live SIGINT: xdist
exit 1 + passed-only JUnit + deferral guard OK — caught only by `check_contract_ran`, which is
blind for pending steps), re-run idempotence (same seed twice, new seed once: identical), and
exit-code/argument discipline (three bad-arg cases exit 2, no side effect). Next: the two
OWNER rows wait on the owner's `tests/pending.txt` decision (same decision as the sweep's
row-9 DEFERRAL); RT-ALL-01's full cloud re-run is deferred on this machine's disk (5G floor,
Docker root on the repo FS) — command recorded in REDTEAM.md row 1. Head note for the lead:
branch head `acfa560` fails `check_contract_untouched` (LEAD commits `3d26d65`/`acfa560` touch
`docs/decision-log.md`), so no cloud verify can pass stage 1 until those are split.
Not used (E1): no indexed graph project for this directory; location came from
`search_files`/reads over the locked files.
Open questions for the lead: none new — both OWNER rows are the already-parked pending.txt
decision; plus the head-note commit split above.


## Q3/Q4 live legs — owner batch 2026-12-15 (T05 pre-flight, agent side)

Executed per `~/std-local/owner-t05-commands.md`. Pre-checks: MemAvailable 18G (>=8G),
/home free 12G (>=5G floor), branch `impl/phases-0-3` @ 6d8fa92, dirty files: none agent-side.

Ran (read-only / discovery only; ZERO commands against owner DBs):
- `std bindings list` / `--help`, `std bindings confirm --help`: CLI present and parses;
  confirm accepts `--binding --actor --actor-type human [--type] [--format]`.
  `bindings list` itself fails on connection to 127.0.0.1:5433 (stdwork DOWN) — expected;
  no suggested binding_ids can be enumerated until the owner starts stdwork.
- Endpoint health (GET probes, read-only): embed 10.10.9.45:8001 `/v1/models` 401 unauth ->
  200 with bearer key (model `qwen3-embedding-4b`); rerank :8002 same (qwen3-reranker-4b);
  decision :8003 `/health` -> `{"ok":true,"fast_path":false,"vram_mib":8756}`.
  :8000 never touched (skill law). libpostal :6901 responds (404 on `/`, service up).
  Source DBs: diffbot 10.10.9.41:5401 TCP OPEN; zoominfo :8101 TCP refused from laptop
  (reachable from box only — box-side check pending owner word, not attempted).
- Guards: `run_all.sh --cloud 3bd0067` -> 8/8 pass, exit 0
  (log `~/std-logs/t05-guards-2026-12-15.log`).

PAUSE POINT — owner-only, NOT run by agent (verbatim lines the owner must run):
  std bindings list --type job_title
  std bindings confirm --binding <ID1> --actor "<owner>" --actor-type human
  std bindings confirm --binding <ID2> --actor "<owner>" --actor-type human
  std bindings confirm --binding <ID3> --actor "<owner>" --actor-type human
(command file also notes `set-context` may precede a confirm when a binding needs context SQL.)

BLOCKING owner actions (both required before any T05 leg can run):
1. Owner ⑤a: dictated T05 acceptance scenario text (fills concrete binding IDs/format).
2. Owner: start stdwork (port 5433) + say "infra resolved". Box probe 2026-12-15 confirms
   stdwork NOT running (`docker ps | grep -ci stdwork` = 0). Agent did NOT guess-start it.

Nothing ran against owner DBs; no commits/pushes made.
