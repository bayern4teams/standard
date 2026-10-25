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

Next: T09 #167 cases; gate change; L3 before/after; verify.sh.

Open questions: none yet.
