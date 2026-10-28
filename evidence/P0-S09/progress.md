# P0-S09 progress

## Test writer

Graphs (#164): graphify queried ("gleif ror legal_form loader"): it holds the plan documents only,
no P0-S09 symbols; graft's index has one card, no loader symbols; codebase-memory-mcp not needed.
Raw files read: the P0-S07 and P0-S08 contract tests and helpers (reused), `tests/support/*`, the
`gleif`, `gleif_elf` and `ror` entries of `src/standard/refdata/sources.py`, `gleif_latest` in
`fetch.py`, `stdref/0001_core.sql`, `scripts/mutation_gate.py` (MUTATE.txt rules).

Releases (2026-10-28, `std refdata fetch` into a scratch `STD_DATA_DIR` outside the repository,
named by the git-ignored `.env`): `gleif/2026-10-27 16:00:00`, `gleif_elf/1.6`, `psl/2026-10-28`
and the P0-S07/P0-S08 releases. `ror/2.14` is missing: GitHub answered HTTP 403 through the cloud
proxy (not worked around, B7); the ROR parts fail with `release ror/2.14 missing` (deferred class).

Done:

- releases fetched; GLEIF headers, rr relationship types and the ELF header inspected with a
  scratch script (counts only)

Next: helpers, tests T01-T05, MUTATE.txt, pending.txt, verify run, TESTS_FAIL.md.

Open questions: see below once written.
