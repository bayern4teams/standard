# Full verify sweep — 2026-12-08 (LEAD)

## Sweep 2026-12-08T01:39:50Z → 02:19:09Z (39 min 19 s), head `eca58dd`, mode `full`, seed 3099980626

Verdict: **FAIL** (`evidence/full/verify.json`, status `failed`).
Log: `~/std-logs/full-verify-2026-12-08.log`; stage logs in `evidence/full/logs/` (secrets masked by verify.sh).
Duration reason: this sweep did NOT complete the suite — the machine ran out of disk (see "Disk wall").

Stages (verify.json): guards pass · lint **fail** · pytest **error (exit 2)** (interrupted at 115/1468) ·
contract_ran fail (consequence of the interrupt) · secrets pass · mutation skipped (verify.sh runs the
mutation gate only with `--step`; full mode has no mutation stage — nothing was rerun manually) ·
accept skipped · full_verify **fail** (3 failed, 1 xfailed of 4).

## Failures, one line each, classified (nothing fixed, per brief)

| # | item | cause (one line) | class |
|---|---|---|---|
| 1 | LINT stage — `ruff check .` = 18 errors | E501 (and siblings) in committed `tests/contract/p2_s09/test_p2_s09_fix2.py` (131, 146, 215 …), introduced by `2974288` TEST P2-S09 pin open RT findings; committed HEAD does not pass its own lint gate — lint.log | **(a) real regression** |
| 2 | P0-S01-T12 `cloud_mode_guards_check_every_commit` | four REDTEAM-detection cases expect True but the guard returned False (e.g. 'REDTEAM changes verify.json': False) — pytest.log; deterministic in this run, not seen in red-team round 12 clones | **(a) real regression candidate** (owner eyes needed; not a locale/non-ASCII case) |
| 3 | P0-S02-T06 `libpostal_health_and_parse` | "config digest missing … image changed, ask owner (#104)" — `STD_LIBPOSTAL_URL` was not in the dispatched process env, so the remote-service preference (#296) was not taken and the intentionally-absent local image was queried | **(c) environment** (known #104/#296 env pitfall, skill std-mutation-gate-rerun) |
| 4 | P0-S01-T11 `verify_no_gpu_writes_evidence` | nested `verify.sh --no-gpu` exits 1 on the LINT stage (E501 excerpt in its tail) — cascade of row 1 | **(a) cascade of row 1** |
| 5 | P0-S17-T03 `full_verify_passes_with_zero_skipped` | nested verify run exits 1 for the same lint failure — cascade of row 1 | **(a) cascade of row 1** |
| 6 | P3-S10-T04 `full_verify_acceptance_passes_with_zero_skipped` | nested `verify.sh --acceptance` → `ERROR: file or directory not found: tests/acceptance` — the suite does not exist by design; already an owner row: evidence/P3-S10/progress.md item 8, REDTEAM.md DEFERRED T04 row | **(b) known LIMIT/OWNER row** |
| 7 | main pytest `error (exit 2)` + contract_ran FAIL | suite interrupted at 115/1468 by the Disk wall (below); 113 passed, 2 failed (= rows 2,3) up to that point | **(c) environment** (disk capacity) |

## Disk wall (why the main suite stopped at 115/1468)

- `/home` free at dispatch: 11.0G. During the refdata full-load contract test the container-volume
  writes ran ~0.5–1G/min (docker Local Volumes 29.9G → 34.6G in ~12 min) until `/home` hit 100%
  (1.2G free). The test cannot fit in the machine's free space; a graceful SIGINT was sent to pytest
  (worker teardown reclaimed ~10G; no volume corrupted — the protected cache volume was never mounted).
- Attempt 1 (01:28Z, aborted pre-maturely): dispatched without `PYTEST_XDIST_AUTO_NUM_WORKERS=1`,
  xdist spun 16 workers → 50+ concurrent DB containers, disk exhausted in ~15 min. Killed, full
  orphan sweep done (leaked containers + anonymous 64-hex volumes; pinned images and refdb cache kept),
  disposable caches removed (~2G: uv, mozilla, google-chrome, node-gyp; ms-playwright kept for
  review_browser), `evidence/<step>/sql` side-effect rewrites reverted via `git checkout --` twice
  (attempt 1 and final run per the documented record_fact pitfall).
- refdb: the warm cache `std-test-refdb-357229ba` is STALE at HEAD (fixture computed a new
  migration-keyed volume `f4b676fb` in attempt 1, meaning the manifests/migration bytes changed).
  No replacement volume completed seeding (interrupted mid-load), so the next heavy run re-seeds
  (~40 min + several GB of volume growth). `357229ba` kept, per standing rule; NEVER removed.
- Disk at sweep end: 11G free (teardown reclaimed the scratch).

## Follow-ups for owner/lead (not fixed here)

1. Lint E501 regression in `test_p2_s09_fix2.py` must be fixed at TEST/IMPL level before any
   full sweep can go green (rows 1,4,5 all hang on it).
2. Full sweep needs ~15–20G free on `/home` for the refdata-load scratch, or runs on the server.
   Dispatch env must carry `PYTEST_XDIST_AUTO_NUM_WORKERS=1` and `STD_LIBPOSTAL_URL` (from .env).
3. P0-S01-T12 guard-detection mismatch (row 2) needs owner/red-team eyes.
4. `tests/acceptance/` remains the P3-S10 owner row (unchanged).
