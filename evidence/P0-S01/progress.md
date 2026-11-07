# P0-S01 progress (#158)

## Test writer (owner answers #152 and #158)

Graphs (#164): graphify (`graphify query`) located `scripts/guards/check_evidence.py`, `check_contract_untouched.sh` and T12 in `tests/contract/p0_s01/test_p0_s01_guards.py`; the guards and T12 were then read as raw files (small files, exact lines needed). graft and codebase-memory-mcp not needed.

Done:
- `check_evidence.py`: FAIL verdict in the latest round only (03 §4, #152), both paths; messages name the rule and the fix.
- `check_contract_untouched.sh --cloud`: `WIP REDTEAM <step>:` checked as `REDTEAM`; `TEST`/`WIP TEST` may change `evidence/<step>/progress.md` (#158).
- T12: the #152 and #158 cases; L3 before/after in `TESTS_FAIL.md` (section "Owner decisions #152 and #158").
- The current `REDTEAM.md` (round 12) passes the new check.
- On the clean tree at `ec6a3f2`: `uv run pytest tests/contract/p0_s01` 13 passed; `scripts/verify.sh --cloud --step P0-S01` exit 0, 81 passed, 0 skipped, every guard pass, `config.py` kill_rate 1.0 (31 killed). The run rewrote `evidence/P0-S01/verify.json` and `logs/`, left uncommitted (not a TEST path); the T11 run left an untracked `evidence/full/`.

Next: none for this task.

Open questions (for the lead):
- The REDTEAM row of the guard still allows any path under `evidence/<step>/`. 60-cloud-run.md §4 allows `REDTEAM.md` "and its raw outputs", `redteam/rounds.md` and `progress.md`, and "everything else" is forbidden (for example `verify.json`, `TESTS_FAIL.md`), but no plan file names where the raw outputs live (the reports put them under `evidence/<step>/redteam/`). Not narrowed; T12 lists no case for it.

## Test writer (owner decisions #165 and #167, 2026-10-25)

Graphs (#164): graphify (`graphify query`) found only the 03 §6 plan node, not the gate's code; graft indexes only `scripts/refresh_graphs.py`; codebase-memory-mcp (`search_graph`) located `scripts/mutation_gate.py::read_mutate`, `_step_gate`, `unreached_tests`. The guard's REDTEAM rule and T09/T12 were then read as raw files (exact lines needed).

Done:
- T12 (#165): four failing variants (REDTEAM changes `verify.json`, `TESTS_FAIL.md`, `redteam.log` beside the folder; WIP REDTEAM changes `verify.json`), each finding naming commit and path; one passing control (REDTEAM changes `REDTEAM.md`, `redteam/rounds.md`, `redteam/round1/*.log`, `progress.md`). Before the guard change: T12 failed, the guard printed `OK` for all four. `check_contract_untouched.sh` REDTEAM rule narrowed; after: T12 passed. The guard on the real branch flags no committed REDTEAM commit (13 red-team commits, all paths in scope).

- T09 (#167): new function `test_P0_S01_T09_mutation_gate_step_without_modules` (no container; a scratch repo with four steps). Before the gate change it failed with `cannot read mutmut's stats` for the no-module step (the P0-S02 symptom); the unchanged gate also passed a step with modules but no M test (exit 0) and failed one with an M test but no module only on the missing stats file. `mutation_gate.py`: no module and no M test passes without mutmut, `mutation.json` records `"modules": []` and `"reason": "no modules"`; only one of the two fails naming MUTATE.txt. After: passed.

- TESTS_FAIL.md: section "Owner decisions #165 and #167" with before/after per case.
- `bash scripts/verify.sh --cloud --step P0-S01` (2026-10-25, tree = `993e755` plus the TESTS_FAIL.md section): exit 1. 81 passed, 12 xfailed (P0-S02 pending), 1 error, 0 skipped; mutation gate `config.py` kill_rate 1.0, OK. The error: the existing T09 probe test, `src_pg` setup could not pull `postgres@sha256:ca0bd48...`: Docker Hub `429 Too Many Requests` (a manual `docker pull` retry got the same). From it, `check_cloud_deferred` and `check_contract_ran` fail (T09 not deferrable), and the secret scan fails: the setup traceback prints the fixture's `POSTGRES_PASSWORD` into `pytest.log` and `junit.xml`. Both new cases passed in that run. The regenerated `evidence/P0-S01/verify.json` and `logs/` are left uncommitted (not TEST paths, and they hold that throwaway password).

Next: re-run verify.sh when Docker Hub accepts pulls again (lead).

Open questions (for the lead):
- A container fixture that fails on setup prints its password into the pytest log (pytest shows the `environment` argument in the traceback); verify.sh's secret scan catches it, but the run then fails twice for one cause. Not changed here (outside #165/#167).
- `.claude/agents/std-red-team.md` says "its raw outputs" without naming `redteam/`; the guard now rejects raw outputs elsewhere. `.claude/**` is not a TEST path.

## Test writer (owner decision #199, 2026-10-28)

Graphs (#164): graphify (`graph.json`) and graft (`INDEX.md`) have no node for `check_contract_untouched.sh`; codebase-memory-mcp (`search_graph`) located the script (its `fail` function) and `cloud_history` in the T12 file, but not the argument loop. The loop and T12 were then read as raw files.

Done:
- `check_contract_untouched.sh`: `--cloud` or `--base` without its ref exits 2, `needs a base commit` (#199).
- T12: the case for both flags with a 10 s timeout; `guard()` takes a `timeout` argument (default 300, as before). L3 before/after in `TESTS_FAIL.md` (section "Owner decision #199").

Next: none for this task.

Open questions (for the lead): none.

Runs on the clean tree at `e52948d` (2026-10-28, logs outside the repository):
- `bash scripts/guards/run_all.sh --cloud a6d9cdd` (the merge base with origin/main): exit 0, all 8 guards pass.
- `uv run --frozen pytest tests/contract/p0_s01`: 12 passed (T12 among them), 1 failed (T11), 1 error (T09). Both from Docker Hub `429 Too Many Requests` on the pinned `postgres` and `pgvector` digests: T09's `src_pg` setup cannot pull, and T11's inner `verify.sh --no-gpu` has 94 container tests failing or erroring on the same pull, so `check_contract_ran` fails (its inner guard summary: all 8 pass). Same cause as the 2026-10-25 run above. T11 left an untracked `evidence/full/` (not deleted, B2).

## Test writer (owner decision #201, 2026-10-28)

Graphs (#164): codebase-memory-mcp (`search_graph`) located `scripts/verify.sh::write_verify` and `src/standard/cli.py::redact`; `verify.sh` and the T09/T11 harness file were then read as raw files. graphify and graft not used (earlier sessions found no node for the harness scripts there).

Done:
- `verify.sh::write_verify`: the logs copied into `evidence/<step>/logs/` have every `secrets.txt` value replaced by `***` (#201, 03 §11 step 7).
- T14 in `test_p0_s01_harness.py` (scratch repository, real `verify.sh`); L3 before/after in `TESTS_FAIL.md` (section "Owner decision #201").

Next: none for this task. The lead re-runs `verify.sh --cloud --step P0-S01` and records it in the P0-S01 row.

Open questions (for the lead):
- `src/standard/cli.py::redact` also replaces secrets in text (CLI output). `verify.sh` does not reuse it: the harness must not depend on product code under test, and its job (bytes of log files, values from `secrets.txt`) differs. Say if F5 should be read otherwise.
- `verify.sh` matches the values as written in `secrets.txt`; a value with `&`, `<` or `>` would appear escaped in `junit.xml` and be neither found by the scan nor replaced. `gen.secret()` draws letters and digits only, so no current value is affected.

## Test writer (owner item #247, LIBPOSTAL-2 and the #139 change, 2026-11-07)

Graphs (#164): codebase-memory-mcp hook pointed to `tests/support/containers.py::LIBPOSTAL_IMAGE_ID`; containers.py, verify.sh and the harness tests were then read as raw files. graphify and graft not used.

Done:
- #247: `DOCKER_IP` in `tests/support/containers.py`, T15, T09's Ryuk binding; L3 in `TESTS_FAIL.md` (section "Owner item #247").

- LIBPOSTAL-2: committed as `TEST P0-S02` (see `evidence/P0-S02/progress.md`).
- #139 change: `verify.sh` nested run on `NESTED_PATHS`, T11 checks it; L3 "before" in `TESTS_FAIL.md` (section "Owner change of #139").

Next: none for this task. T11's "after" needs the lead's full `verify.sh` (final stage).

Open questions (for the lead):
- T15 cannot pass on the server yet: a TCP connect from this machine to a port Docker publishes on the server's address times out (port 22 answers). A firewall on the server or the network path; the owner's call.
- Ryuk's first server run (before the change) bind-mounted this machine's tunnel path `$HOME/.std-docker.sock` on the server; Docker may have created that path as an empty directory there. Not checked (a read-only check container was refused by the permission system).
