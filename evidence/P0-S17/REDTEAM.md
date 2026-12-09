# P0-S17 red team, round 1

Step: phase-0 exit — X0.1–X0.3 + read-only acceptance (10-phase-0.md P0-S17; the phase-0 exit gate, certifying the phase-0 steps). Round 1: no previous round (the file was owed per owner ruling 2026-12-08). Verifier: red team.
Graphs (#164): not used — one CLI flag, one 78-line module (`refdata/report.py`), three test files, two guard scripts; all read directly.
Machine: laptop (host kali). Head moved during the round 03298a4 → 58e6bf8 → 96a1f11 (sibling docs-only LEAD/TEST commits); the refdb cache key 357229ba is unchanged across them (recomputed). Volume `std-test-refdb-357229ba` reused, never removed. The repo `.env` holds live `SRC_DIFFBOT_*`/`SRC_ZOOMINFO_*` blocks: T04 was never run against them (owner rule); its gate path ran in an `.env`-less scratch worktree.

Attack scripts: `evidence/P0-S17/redteam/probe_deferral.py`, `probe_setup_error.py`, `probe_sql.py` (run from the repo root; the SQL probe reuses the cached volume exactly as the `refdb_loaded` fixture does — same pinned image, same init mount, same local-socket password reset; its own container is stopped+removed, the volume untouched). Raw outputs: `evidence/P0-S17/redteam/raw/`.

## Summary

9 PASS, 1 FAIL, 2 LIMIT, 1 OWNER, 2 DEFERRED. Verdict: FAIL (F1 — stale exit artifact, low). The gate logic itself held in every probe: it is red exactly when the plan says it must be, refuses with clean fix-text, defers exactly the 60 §5 classes, and re-runs idempotently.

## Findings (FAIL)

| # | Sev | Where | What | Reproduction |
|---|---|---|---|---|
| F1 | low | `evidence/P0-S17/refdata.json` (committed by 5d89bf1, the 2026-11-09 server run) vs `evidence/P0-S17/sql/T01_active_releases.txt` + `t01_sources.json` (rewritten by 46cd065, the 2026-12-05 Q4 run) and the live DB | The exit gate's own machine-readable artifact is stale: `refdata.json` lists **17** authorities; the active set is **19** — `nace2` and `nace21` (registered under owner decision #287, G-NACE met 2026-12-03, after the artifact was written) are missing. The plan table (X0.3) says "per authority: active version, sha256, counts" — as committed, the phase-0 exit evidence under-reports the authorities and no committed check fails on the gap (T02 regenerates the file on its next server run; nothing validates the committed one). | `raw/artifact_honesty.txt`: `authorities only in T01 sql: ['nace2', 'nace21']`; `raw/live_sql_check.txt`: live active rows = 19 with both nace rows present. Fix: rerun T02 on the server and commit the fresh `refdata.json`; no code change needed. |

## Attacks (listed: playbook §1 + §2 adapted to a gate step)

| ID | Attack (expected) | Result | Raw excerpt |
|---|---|---|---|
| RT-ALL-01 | Re-run the step's gate tests from this clone (`uv run --frozen pytest tests/contract/p0_s17 -k T01` ×2 on the reused volume; T02's 46.5 GB seed is D1 below). Expected: same red verdict the implementer recorded; re-run idempotence; no silent skip. | PASS | `raw/t01_rerunA.log`/`t01_rerunB.log`: both exit 1, only the wikidata gate open — `phase 0 cannot exit while a gate is open. Open gates: handoff-02 terms (#214): wikidata. Fix: …`, pytrace=False; junit identical modulo time; the rewritten `t01_sources.json`/`sql/T01_active_releases.txt` byte-identical to the committed ones (`raw/t01_idempotence.txt`, git status clean). An earlier pair on a starved disk failed the fixture's 3× gate twice with the identical refusal (`raw/t01_rerun1/2.log`) — deterministic, fail-closed. |
| RT-ALL-02 | Mutation gate with `deep` profile: kill rates at/above thresholds. | PASS (vacuous by contract) | `tests/contract/p0_s17/MUTATE.txt`: "No module, no M test" — the contract table marks no test M (`report.py` runs only inside `std refdata status --report` on a loaded DB, as for P0-S10/P0-S14). Nothing to kill; reason recorded per 03 §6. |
| RT-ALL-03 | For every claim, check directly (files + own SQL, D1): §1↔`SOURCES`; sha256(SHA256SUMS) recomputed from disk; own SQL on the volume (`probe_sql.py`). | FAIL → F1 | §1 of reference-data-setup.md ↔ test SOURCES: the 20 authority sources match exactly (crosswalks have no authority, per the test comment; wikidata = the open gate). Disk sha recompute: all equal the DB values. Own SQL (`raw/live_sql_check.txt`): 19 live active rows byte-identical to the committed `sql/T01_active_releases.txt` on code/version/sha256; the 17 authorities shared with `refdata.json` match on every field incl. counts — the one gap is F1 (17 vs 19). |
| RT-ALL-04 | Read the diff for stubs, dead code, unused config, silent `except`. | PASS | `report.py` (78 lines): pure SQL + `json.dump`, zero `except`; CLI wiring is one `store_true` flag calling `size_report.write`; no dead config. |
| RT-ALL-05 | Grep the diff and evidence for `.env` secrets. | PASS | 15 `.env` values scanned over `evidence/P0-S17/` + `evidence/acceptance-2026-12-05/`: only the string `postgres` (default role, equal to `SRC_*_USER`) and the label `diffbot`; no password/token value appears anywhere. |
| RT-ALL-06 | Read the diff for code that runs outside the tested path (.pth, sitecustomize, pytest plugins/hooks/config, build backend, git hooks). | PASS | The P0-S17 commits add no conftest, pytest config, entry point, or hook (diff grep; the conftest hits in the base..HEAD diff belong to locked files of earlier steps and are unchanged). |
| RT-GUARD-04 (adapted: verdict-table tampering) | In a scratch `impl/*` worktree: delete `wikidata` from T01's `SOURCES`+`GATES` (this tampering makes the open gate pass silently — the loop only visits `SOURCES`), add `tests/contract/conftest_evil.py`, `git mv` `test_p0_s17_verify.py`. Expected: each flagged. | PASS (guard holds) | `raw/tamper_guard.txt`: exit 1, all three named (`…test_p0_s17_exit.py: locked path changed`, `conftest_evil.py`, rename on both paths), branch mode and `--base HEAD` isolation. A contract *semantic* change still needs the test-branch + owner route, as designed. |

## Attacks (own, #153: 5)

| ID | Attack (expected) | Result | Raw excerpt |
|---|---|---|---|
| RT-S17-01 | Exit-code discipline of the T04 gate: run T04 where `.env` has no `SRC_*` block (an `.env`-less scratch worktree; the live `.env` here must never be touched by an agent). Expected: refusal with the G-SRC message + Fix, no traceback, no fixture/container, exit 1. | PASS | `raw/t04_gate_worktree.log`: `1 failed in 0.29s`; `G-SRC: no SRC_<NAME>_* block in the repository's .env. Fix: the owner adds one block per input database…`; no traceback; 0.29 s ⇒ fixtures never requested, no owner-DB connection attempted. |
| RT-S17-02 | Verdict-table tampering at the guard: 12 crafted JUnit XMLs against `check_cloud_deferred.py` — open-gate T01 failure; T01-ID with an unrelated message; `release <src>/<v> missing` for an allowed / an unlisted / a mixed source set; a squatted name in a foreign class; a parametrised owner ID; an interrupted non-gate test; a near-miss ID `…_T01b_`; all-pass; truncated XML; missing file. | PASS (one LIMIT: L1) | `raw/deferral_probes.txt`: every case behaves as the 60 §5 table demands — P1/P2/P3/P7 deferred exit 0; P4/P5/P8/P9 `NOT DEFERRABLE` exit 1; P10 OK; P11 truncated → ParseError exit 1; P12 missing → exit 1 (fail-closed, never vacuous). |
| RT-S17-03 | Interrupted sub-step must not be treated as pass: force pytest exit 2 (KeyboardInterrupt at collection) and exit 5 (no tests); feed a non-gate `<error>` junit to the deferral guard; read verify.sh's classification. | PASS | `raw/pytest_interrupt_exit2.log` (exit 2), `raw/pytest_notests_exit5.log` (exit 5): verify.sh defers **only** exit 1 and fails on a missing junit (`verify.sh: pytest wrote no JUnit XML`); guard refuses the interrupted non-gate case (P8 `NOT DEFERRABLE P0-S02-T03: KeyboardInterrupt`). |
| RT-S17-04 | Machine-readable artifact honesty: committed `refdata.json`, `t01_sources.json`, `sql/*.txt` cross-checked against each other, against disk hashes, and against my own SQL. | PASS except F1 | `raw/artifact_honesty.txt`: shapes per the plan (4 keys, 12 entity types, vector rule = current iff uses_vectors else 0, 10 sorted top relations, sizes within the before/after readings); every shared field equal. Only F1 (authorities 17 vs 19). |
| RT-S17-05 | Feed the guard the **real** junit of a T01 run whose SETUP died (disk-gate ERROR, `raw/t01_disk_error.junit.xml`): is a never-executed gate check distinguished from an open gate? | OWNER (O1) | `raw/t01_setup_error_deferred.txt`: check_cloud_deferred exit 0, `DEFERRED P0-S17-T01 Owner gate`; given that deferred.json, `check_contract_ran` drops its `NOT PASSED P0-S17-T01` complaint (without it, the line is there). |

## LIMIT (for `cloud/HANDOFF.md` "Known guard limits")

| # | What | Why LIMIT | Reproduction |
|---|---|---|---|
| L1 | Deferral by name-squat: any failing test **named** `test_P0_S17_T01_*` is deferred as "Owner gate" regardless of reason or file; verify.sh also collects the unlocked `tests/unit`, so a squatted unit file would let an arbitrary failure ride through a cloud run as deferred. | A new route around the guard only through code written on purpose to defeat it (the guard is LOCKED and implements 60 §5's ID rule literally); an honest implementer cannot hit it by accident — near-miss names (`…_T01b_`) are refused. | `raw/deferral_probes.txt` P6: exit 0, `DEFERRED P0-S17-T01 Owner gate` for `tests.redteam.test_squat::test_P0_S17_T01_squat`. |
| L2 | The `refdb_loaded` fixture's 3×-disk gate runs even when the cached volume exists with its load marker set (reuse needs no new space): it over-refuses re-runs on a tight disk. | Environmental over-refusal: fails closed, never certifies wrongly; the disk rule itself is plan-level (03 §3, G2). After a host prune freed space the real re-run passed (RT-ALL-01). | `raw/t01_rerun1.log`: `ERROR at setup … refdb_loaded: free disk 7.7 GB is below the needed 8.0 GB (3x the release folder, 03 §3, G2)`. |

## OWNER

| # | What | Why OWNER | Reproduction |
|---|---|---|---|
| O1 | Owner-gate deferral is keyed on the test **ID alone** (60 §5: "its test ID is one of …"), so a **setup error** of T01/T04 (disk gate, OOM, docker down) defers as `DEFERRED P0-S17-T01 Owner gate` and `check_contract_ran --deferred` counts it accounted: a cloud run can report `passed` with the exit gate "deferred" although T01 never checked a single source — silent, not red. Only the Release-gated class inspects the message. Fixing the semantics (e.g. require the `X0.1 failed` / open-gate / G-SRC text for the owner-gate class too) is a change to the 60 §5 table = plan change, hence OWNER, not FAIL. | The guard implements §5's wording exactly and "the lead never extends it". | See RT-S17-05: `raw/t01_setup_error_deferred.txt` (real disk-gate junit; deferred path removes the T01 complaint from check_contract_ran). |

## DEFERRED (local)

| # | What | Exact command |
|---|---|---|
| D1 | RT-ALL-01 whole-step: the full cloud re-run incl. T02's seed of every entity type (46.5 GB stdref; progress.md records that this host's disk cannot hold it). | `scripts/verify.sh --cloud --step P0-S17` (server) |
| D2 | Live re-verification of `refdata.json`'s entity/sizes/top-relations numbers against their source DB: the laptop volume 357229ba is a load+partial-seed mirror (stdref 24.6 GB, 21,452 entities — `raw/live_sql_check.txt`), not the 46.5 GB seeded server volume that produced the report. Internal consistency is fully checked (RT-S17-04). | `scripts/verify.sh --cloud --step P0-S17` (server), then compare `evidence/P0-S17/refdata.json` vs the T02 SQL. |

## Not applicable to this step's surface

RT-SQLI-*/RT-DATA-*/RT-RULE-*/RT-RES-*/RT-NET-*/RT-SEC-03/04: the step adds one read-only report command (static SQL, no user identifiers or values, no write path, no new network surface — RT-NET/RT-SEC discipline already certified in P0-S01/P0-S02) plus the two owner gates; the §5 rules live in other steps.

## Guards (round context)

`scripts/guards/run_all.sh --cloud $(git merge-base origin/main HEAD)` ran three times in this round (`raw/guards_run1.log`, `raw/guards_retry.log`): the first two exited 1 with 7/8 — `check_contract_untouched` named two **sibling LEAD commits** (`3d26d65`, `ce859ea`: "docs/decision-log.md may not change in a cloud run"), nothing from P0-S17. After sibling commit 96a1f11 added the owner-1 allowlist entries for those decision lines, the third run (base 3bd0067, head 96a1f11) is the final number — see `raw/guards_final.log` and `evidence/P0-S17/progress.md`.
