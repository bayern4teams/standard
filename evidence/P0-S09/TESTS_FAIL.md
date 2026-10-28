# P0-S09 tests: failure before implementation (L3)

Run: `uv run pytest tests/contract/p0_s09 --runxfail -n 4` on 2026-10-28, after the last test edit
(T02 also checks the subsidiary's legal name). Result: 5 failed. The same five ran as 5 xfailed in
`scripts/verify.sh --cloud --step P0-S09` at WIP 808e65c (343 passed, 12 xfailed: the 7 P0-S08
and 5 P0-S09 tests; 0 deferred; all guards pass; mutation gate OK with "no modules"; exit 0).

Releases: `gleif/2026-10-27 16:00:00` and `gleif_elf/1.6` present; `ror/2.14` missing (GitHub
answers HTTP 403 through the cloud proxy).

| Test | Failure | Excerpt | Class |
|---|---|---|---|
| P0-S09-T01 | release gated | `Failed: release ror/2.14 missing (looked in …/releases/ror/2.14): run std refdata fetch --source ror` (the GLEIF and ELF checks before it pass and write `t01_formats.json`) | deferred (60 §5); reads files only, see progress.md question 2 |
| P0-S09-T02 | missing loader | `AssertionError: std refdata load --source gleif --version 2026-10-27 16:00:00 exited 1: error: no loader for gleif in this version` (its file oracle passed: both LEIs, name and country as ground-truth-guide §6.3) | missing behaviour |
| P0-S09-T03 | missing loader | `AssertionError: std refdata load --source gleif ... exited 1: error: no loader for gleif in this version` (after counting 3,474,941 lei2 data rows); the ROR part then needs `ror/2.14` | missing behaviour |
| P0-S09-T04 | missing tool | `AssertionError: /usr/bin/time (GNU time) is not installed: T04 measures the peak RSS with /usr/bin/time -v` | environment, not the missing behaviour: progress.md question 3 |
| P0-S09-T05 | missing loader | `AssertionError: std refdata load --source gleif_elf --version 1.6 exited 1: error: no loader for gleif_elf in this version` (its oracle passed: header as the plan, 4,002 data rows) | missing behaviour |
