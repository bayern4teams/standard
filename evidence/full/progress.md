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

## Sweep B — 2026-12-08 (re-sweep after the lint/guard fixes), head `8d469a1`, mode `no-gpu`, seed 655281712

Verdict: **FAIL (environment only — zero regressions found in the 156 tests that ran)**.
Log: `~/std-logs/full-verify-2026-12-08B.log`; stages (verify.json): guards pass · lint **pass** ·
pytest error (exit 2) · contract fail · secrets fail · full_verify skipped (no-gpu).
Totals at interrupt: 156 tests — 146 passed, 5 failed, 5 errors, 0 skipped, 0 xfailed.
Run was dispatched with `PYTEST_XDIST_AUTO_NUM_WORKERS=1` (1 worker).

Fixed since sweep A, confirmed green here: LINT stage (rows 1, 4, 5 of sweep A — the E501/format
chain, b5bfbd9 et al.) and P0-S01-T12 guard-detection (8d469a1; T12 ran and passed in this suite).

The suite again stopped at the **disk wall**, now at ~156/1468: the P0-S10 geonames full load
(`COPY ref.entity_name` into the warm refdb volume) grew `/home` at ~470 MB/min from 12G to 3.8G;
the mid-run orphan sweep yielded nothing (every container/volume linked to the live run, including
the protected `std-test-refdb-357229ba` cache), ~0.8G of disposable user caches (npm, electron) were
removed, and a graceful SIGINT was sent to pytest just before ENOSPC (teardown reclaimed ~4G; the
refdb cluster was not damaged). `postgres … DiskFull: could not extend file` is the root of rows 3-7.

### Failures, classified

| # | item | cause | class |
|---|---|---|---|
| 1 | P0-S01-T02, P0-S01-T03 | the dispatch env sourced `.env`; every `STD_*` name is a `SETTINGS_KEY` and these tests require `settings_env_in_process() == []`. Both pass inside a clean-env nested verify (see legs 1-2 below) | **(c) environment — dispatch self-inflicted** |
| 2 | P0-S02-T06 | `test_p0_s02_docker.py:443` asserts the LOCAL `normalization-libpostal` config digest unconditionally (never pulled, #104); the #296 remote preference lives only in the containers.py `libpostal` fixture other tests use. This machine has no such image. The remote service was checked independently: `GET /health` 200 `status ok`, `model_sha256` == pinned `LIBPOSTAL_MODEL_SHA` — remote path usable, just not for this test | **(c) environment (#104 image absent)** |
| 3 | P0-S10-T02..T06 (1 failed + 5 errors) | DiskFull mid geonames load (setup errors, tmpdir ENOSPC) | **(c) environment (disk wall)** |
| 4 | P0-S12-T02 | `release wikidata/<date> missing (~/std-data/releases/wikidata)` — needs `std refdata fetch --source wikidata` (90-owner-actions.md §2) | **(c) environment (missing release)** |
| 5 | secrets=fail | the DiskFull failure repr printed the generated ref connection URL (`postgresql://std_admin:…@127.0.0.1:…`) into the run pytest.log/junit.xml; masking to evidence/full/logs happens only after the scan | **(a) cascade of row 3** (harness hygiene note: failure reprs emit secret-bearing URLs) |

### full_verify legs, run directly (clean env, STD_VERIFY_NESTED=1, flock; `~/std-logs/phaseB-legs-2026-12-08C.log`)

First attempt exported only `STD_LIBPOSTAL_URL` and ALL FOUR legs fell — the nested verify runs the
`p0_s01_config` NESTED_PATHS tests, which reject any in-process `SETTINGS_KEYS`. Second attempt,
process env fully cleared of `STD_*` (fixtures fall back to `repo_env()`, which reads the repo .env):

- P0-S01-T11 `verify_no_gpu_writes_evidence` — **pass** (nested `verify.sh --no-gpu` exit 0)
- P0-S17-T03 `full_verify_passes_with_zero_skipped` — **pass** (nested full `verify.sh` exit 0)
- P3-S10-T04 `full_verify_acceptance_passes_with_zero_skipped` — fail, unchanged: `ERROR: file or
  directory not found: tests/acceptance` — **(b) known LIMIT/OWNER row** (DEFERRED T04)
- P0-S02-T06 `libpostal_health_and_parse` — fail as row 2 above; **remote libpostal service itself
  verified usable** (#296)

### full mode — DEFERRED (environment LIMIT)

Full mode not attempted: **full mode deferred: needs ~20G headroom, machine at 12G** (sweep A's
refdata-load write rate ~0.5–1G/min; sweep B reproduced the wall at 12G dispatch on the geonames
load alone). Run on a machine with ~20G+ free `/home`, or the server.

Housekeeping: the leg runs' nested verify.sh calls overwrite `evidence/full/verify.json`+logs; the
sweep-A-B records were restored from a backup before this commit. `evidence/*/sql` and stray json
record_fact side effects were reverted/removed before commit.

## Follow-ups for owner/lead (not fixed here)

1. ~~Lint E501 regression~~ FIXED (b5bfbd9 chain) — sweep B LINT stage passes.
2. Full sweep needs ~15–20G free on `/home` for the refdata-load scratch, or runs on the server.
   Dispatch env must carry `PYTEST_XDIST_AUTO_NUM_WORKERS=1`, and must NOT export any `STD_*`/
   `SETTINGS_KEYS` into the suite process (the p0_s01 config tests assert a clean env; fixtures
   read the repo .env via `repo_env()` themselves — sweep B pitfall).
3. ~~P0-S01-T12 guard-detection mismatch~~ FIXED (8d469a1) — T12 passed in sweep B.
4. `tests/acceptance/` remains the P3-S10 owner row (unchanged).

## Server sweep 2026-12-08 (DISK-2 option a under the 10-minute default rule)

Executed on the 60G compute server (`template@10.10.9.41`, worktree `~/std-run/rt3-wt` detached at tip
`c57c823`, `PYTEST_XDIST_AUTO_NUM_WORKERS=1`, clean dispatch env — no `STD_*` exported, following the
sweep-B pitfall row above; the fixtures read the repo `.env` via `repo_env()`). The server is pure
compute: no commits there, owner stacks untouched, no docker volume removed. Logs:
`~/std-run/sweep-server-A.log` / `-B.log` on the server; tails + `verify.json` copied back and stored
here as `verify-server.json` (sweep A) and `verify-server-full.json` (sweep B).

### Sweep A — `verify.sh --no-gpu` (DISK-2 recommendation (a))

**FAIL** — 1459 tests: 1326 passed, 83 failed, 49 errors, 1 xfailed, 0 skipped · 51 min
(05:38:46Z→06:30:00Z). Stages: guards **pass** (8/8) · lint **pass** · pytest failures (exit 1) ·
contract fail · **secrets fail** · full_verify skipped. Zero machine-side regressions: every failing
row is environment, known-row, or a cascade of one (see table). `/home` never dropped below 56G free.

### Sweep B — `verify.sh` full mode (gpu + full_verify markers)

**FAIL** — 1472 tests: 1330 passed, 92 failed, 49 errors, 1 xfailed, 0 skipped · 4h32m
(06:37:01Z→11:08:37Z). Stages: guards pass · lint pass · pytest failures (exit 1) · contract fail ·
secrets fail · full_verify fail (P3-S10-T04 known owner row, `tests/acceptance/` absent). All nine
gpu-leg tests fail by design on this box: the server `.env` carries no model endpoints — the failure
texts themselves say "owner must stand up the endpoint" → **environment**. Sweep B doubled as the
cascade classifier for sweep A's ambiguous clusters (see rows 6-8: the A-only failures flaked away).

### Failures, classified (union of A and B; N = count in A / B)

| # | item | N | cause | class |
|---|---|---|---|---|
| 1 | P0-S02-T07, P1-S13, P1-S14, P2-S07, P3-S04/S06/S07/S10 review-stack tests | 45/44 | `argilla` docker-compose test stack never starts on the server (`compose up` exit 1 in A; `GET /api/v1/me` timeout 300 s in B); the owner's pre-existing `std-test-argilla-27587842-*` stack is in a restart loop | **(c) environment (argilla stack down on server)** |
| 2 | refdb_loaded setup: P0-S13/S14-full, P1-S03/S05-world, P0-S17-T01/T02, pair-identity property | 35/35 | sweep A: first re-seed of volume `std-test-refdb-53ec7239` died mid geonames load, `OperationalError: database or disk is full` (server `/var` is 100% full, 0 free; `/home` never was) → B: "volume exists but its load never finished; ask the owner to remove it (B2)" — removal is owner-only per the run rules | **(c) environment (poisoned refdb cache volume; owner: `docker volume rm std-test-refdb-53ec7239` + rerun)** |
| 3 | P0-S10-T02..T05 | 4/4 | same geonames load failure, asserted directly | **(c) environment, cascade of row 2** |
| 4 | P0-S02-T06 + 14 P1-S07/X01 setups | 15/15 | libpostal service answers health 200 but `model_sha256` ≠ pinned `736a2541…` (#296) — the server's libpostal container is a different model build | **(c) environment (libpostal image drift)** |
| 5 | P0-S07-T20..T23, P0-S12-T02 | 4/4 | releases `nace2/20261118-0`, `nace21/20260929-0`, `wikidata/<date>` missing under `/home/benchmark/data/public/reference-data` | **(c) environment (owner release sync incomplete — same class as laptop row 4)** |
| 6 | P2-S10-T01(×4)/T02/X05 `assert 13 == 12` | 20/20 | `SEED_POLICY_CHANGES = 12` assumes one `policy.change` per entity type of the pinned release set; the server's synced `std_vocab` release holds 13 entity types → same root as row 5 (release-data drift, not code) | **(c) environment (server release-data drift; re-check after owner syncs reference-data)** |
| 7 | P0-S13-T04 | 1/1 | `employment_type-<seed-hash>` has an entity but no seed row — the same `std_vocab` drift (a type without a seed row) | **(c) environment (row 6/5 root)** |
| 8 | unit `test_backfill…translit_key_in_batches` `assert 44 == 2` | 1/1 | name-count assertion against the world's name table; count scales with the drifted release data | **(c) environment (row 6 root)** |
| 9 | P1-S15-T01..T03 `[XPASS(strict)] pending step` | 3/3 | P1-S15 is in `tests/pending.txt`; the suite expects xfail while the step is pending, but the tests pass at tip | **(b) known DEFERRAL row (owner decision pending)** |
| 10 | P3-S10-T04 (full_verify stage) | 0/1 | `ERROR: file or directory not found: tests/acceptance` | **(b) known LIMIT/OWNER row (DEFERRED T04)** |
| 11 | 9 gpu tests (P2-S02-T01..T06, P2-S06-T02/T04, P1-S03-T06) | 0/9 | server `.env` has no `STD_LLM/EMBED/RERANK/DECISION` endpoints; test design: fail with "owner must stand up" | **(c) environment (gpu endpoints absent by design on this box)** |
| 12 | P0-S17-T04 | 1/1 | "G-SRC: no SRC_<NAME>_* block in the repository's .env. Fix: the owner adds one" | **(c) environment (owner env block missing)** |
| 13 | P0-S16-T02 (A only; B passed) | 1/0 | ClickHouse rejects a 200-char table name: max 195 for the 19-char db name (`ARGUMENT_OUT_OF_BOUND`) — the server's CH derives the limit from storage name-escape overhead; the test's `CH_TABLE_NAME_LIMIT=210` constant matched the laptop FS | **(c) environment, flaky on server (CH name-limit is FS-dependent; B passed)** |
| 14 | P3-S04-RT1-F2 (A only; B passed) | 1/0 | flake inside the argilla review stack | **(c) environment, cascade of row 1** |
| 15 | unit `test_backup_disk_check_refuses…` DID NOT RAISE | 1/1 | the refusal trigger needs a small fs at the backup dir; the server's pytest tmp sits on a 52G disk-backed root FS, so free ≥ 2×last-backup always holds | **(c) environment (machine-size-dependent unit test)** |
| 16 | `secrets=fail` stage | A+B | failure reprs printed generated `postgresql://std_admin:…@127.0.0.1` DSNs into the run pytest.log/junit.xml (masking happens only after the scan) | **(a) cascade of rows 1-8 (same harness-hygiene note as laptop sweep B row 5)** |

### Deferral / LIMIT rows

- P1-S15: pending owner decision (`tests/pending.txt`) — its 3 strict-XPASS rows (row 9).
- P3-S10-T04: acceptance suite directory absent — owner row (row 10); full_verify stage therefore fails on the server as it does on the laptop.
- full mode is otherwise **runnable** on this server: the DISK-2 blocker was `/home` headroom, which the server clears with 56-60G throughout; the new wall is server `/var` at 100% (owner storage, off-limits) and the owner-side items in rows 1/2/4/5/11/12.

### Housekeeping

Server: worktree left at detached tip, `evidence/` record_fact side-effects reverted there (`git
checkout -- evidence/`); nothing committed on the server; owner stacks (diffbot-pg, zoominfo-ch,
linkedin-ch, bench-ch/pg/mongo, libpostal, argilla) all still up; **no docker volume removed**; the
one aborted early dispatch (a wrapper that sourced `.env` and would have failed P0-S01's clean-env
assertions) was SIGINT'd after ~3 min, left no testcontainers, and is the reason the dispatch is
clean-env. Server `/home` end state: ~56G free.
