# P3-S11 progress — one-command startup

## Plan step text (draft for docs/implementation/40-phase-3.md; owner applies at merge —
## plan files are NEVER_RE for cloud-run commits, scripts/guards/check_contract_untouched.sh)

P3-S11: One-command startup (`std doctor`, `std up`, `std down`, `std init`).
Read-only `std doctor` prints one ✅/✚ page of PASS/WARN/FAIL lines with a `Fix:` line per
failure (.env presence and mode, required keys per .env.example, stdref/stdwork reachable and
migrated at head, repo refdb container up, STD_* model endpoints warn-not-fail); exit 0 only
when all required checks pass. `std up [refdb|stdwork|all]` starts the repo-owned compose stack
OFFLINE-SAFE (image pre-check, never a pull; a missing pinned image fails with
`Fix: docker load <release-media>/<image>.tar`), then `std db migrate`, then prints the doctor;
re-running when everything is up is a no-op that still prints the doctor. `std down`
stops only the repo-owned compose stack, never volumes or any other stack; `stdwork` has no
stack of its own and refuses, pointing at `std down refdb`. `std init` generates .env key by
key, secrets read with echo off, defaults from .env.example shown and taken on an empty answer,
never overwrites an existing .env (points at doctor). Bootstrap doc docs/implementation/LOCAL-START.md.
Tests: tests/unit/test_startup.py (live fixture DBs, real docker-call seam, pty for init).

## Decision-log draft row (status: APPROVED BY OWNER CHAT 2026-12-19, wording "owner, clarify 2026-12-19")

| # | date | decision | owner |
|---|---|---|---|
| 301 | 2026-12-20 | P3-S11 one-command startup added to phase 3: `std doctor` (read-only one-page checks with Fix lines), `std up` (offline-safe compose up with image pre-check + migrate + implicit doctor), `std down` (repo stacks only, never volumes), `std init` (interactive .env, non-echoed secrets, refuses overwrite); owner-only TTY gates unchanged | owner, clarify 2026-12-19 |

## Run log

- 2026-12-20 TEST: branch `impl/ux-2026-12-19` from 6d8fa92. `uv run pytest
  tests/unit/test_startup.py -q` -> 15 failed (commands absent: `invalid choice`), see
  TESTS_FAIL.md. Pre-checks: MemAvailable 17G, /home 7.6G free, TMPDIR=/tmp, STD_* endpoints
  unset in the shell.
- (next) IMPL.
