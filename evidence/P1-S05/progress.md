# P1-S05 progress

## Test writer + implementer (one agent, PROCESS-1)

Graphs (E1): not queried. The step is one new module over a known schema; I read the raw files
(`norm.py`, `bindings/heuristics.py`, `stdref/0001`, `0005`, `0008`, `stdwork/0004`,
`refdata/seed.py`, `tests/support/containers.py`, the p0_s13/p0_s14/p0_s17 tests) directly.

Done: contract tests T01-T12 (commit c660baa, `tests/contract/p1_s05/`), `tier0.py`, unit tests.

### Choices the plan leaves open (small; the lead may override)

1. **`decide` arguments.** `binding` is a mapping with `binding_id` and `entity_type` (the plan's
   signature has no entity type; a `work.source_binding` row has both). `policy` is the type's row
   of `work.match_policy` as a mapping; only `tier0_paused` is read. `context` is the value's
   context dict. `ref`, `work` are psycopg connections (`std_app`); `decide` never commits.
2. **`Cand`** = `(entity_id, name_id, reason)`, as the `value_mapping.candidates` JSON; `reason` is
   `exact_name`; `name_id` is the lowest matching name of the entity.
3. **`method` of a result that is neither `resolved` nor `invalid`: `tier0.none`.** The plan names
   a method only for approvals and for blank. Open for the lead (see the report).
4. **`reason` of a blank value: `blank`.** Flagged values: `suspected_invalid` goes in `reason`
   (the plan lists it as a `value_mapping.reason`); the observed_value flag is P1-S06's.
5. **Suspected values** (#121): only `unresolved` and `ambiguous` results become `needs_review`
   with `suspected_invalid`. A result that is already `needs_review` (org context, pause) keeps its
   own reason. The check uses `display_value` (the raw spelling), as P0-S16 did.
6. **Method order** (step 7): `tier0.code` if a matched name has `name_type = 'code'`, else the
   rule that decided (`tier0.org_rule` for every organization approval; `tier0.loc_rule` only when
   the country/admin1 filter picked one of several candidates), else `tier0.alias`.
7. **`context_hash`** (sha256 of the canonical JSON, P1-S04's definition) is in `tier0.py` because
   the rejection lookup needs it and P1-S04 is not built. P1-S04 should import it (F5).
8. **Org context keys** count when their value is a non-blank text. `country` and location
   `country`/`admin1` compare in upper case (both sides); `lei` and `ror` compare as written;
   `domain` compares `registered_domain(context.domain)` with the stored domain.
9. **Tier-0 `reason` for candidates in `needs_review`** (org_context_*): all of C, sorted by ID.

### T09 and `pg_stat_statements` (reported, nothing locked changed)

The refdb container does not preload `pg_stat_statements` (no `shared_preload_libraries` in
`tests/support/containers.py` or `docker/refdb`); enabling it needs a locked-file change.
T09 hands `decide` closed connections instead: any query raises `OperationalError`, and a control
call with a non-blank value on the same connections does raise. Option for the lead: if the plan's
literal instrument is wanted, a change in `tests/support/containers.py` (a `-c
shared_preload_libraries=pg_stat_statements` argument and a new cache key) is needed.

### Server notes

- The clone `~/std-run/standard-c` had diverged from `impl/phases-0-3` (history rewritten after
  its last fetch); it now runs on the branch `p1s05-run` cut from the fetched head, evidence
  changes stashed (`pre-P1-S05 evidence`). Syncs fast-forward that branch.
- New `refdb_loaded` volume (the P1-S01 migrations changed the key): warm-up run
  `p0_s17 -k T02` (loads and seeds all types), log `~/std-run/p1s05-warm.log`.

### Result (server, clone at 076142b14)

- L3: `TESTS_FAIL.md` (19 failed before `tier0.py`; 18 for the missing module).
- `pytest tests/contract/p1_s05 tests/unit`: 420 passed, 1 failed. `verify.sh` and the mutation gate
  were not run (lead's instruction). Guards (`run_all.sh --cloud`): all pass for my commits; the
  only failure is `check_contract_untouched` on P1-S02's `ddaf262` (an IMPL commit that changed
  `tests/contract/p1_s02`).

### OPEN: T01 contradicts the loaded data (locked test, not changed)

The plan's T01 says no other occupation entity has the trusted name "software developer". The
loaded ESCO 1.2.1 and O*NET data have three: 2937 (ESCO `bd272aee-...`, alt label), 3503 (ESCO
`f2b15a0e-...`, preferred and alt label) and 17300197 (O*NET 15-1252.00, alt title). The test's
precondition assertion fails, and `decide` correctly gives `ambiguous` with those three. Options:
(a) TEST change: T01 takes an ESCO alt label that only 3503 has, chosen by the oracle (for example
"battery software developer", `esco_alt`, trusted; 263 trusted names of 3503, many are unique) and
expects `resolved`, 3503, `tier0.alias` (recommended: keeps the intent, same code path);
(b) TEST change: T01 expects `ambiguous` with the oracle set for "software developer" (then T02
repeats it); (c) the owner changes the plan example. T01 stays red until the lead picks.

### Other open points for the lead

- Method of non-resolved results is `tier0.none` (choice 3). Alternative: no value (NULL is not
  allowed, `value_mapping.method` is NOT NULL), or the rule name (`tier0.org_rule` for organization
  reviews). Recommendation: keep `tier0.none`.
- T09 uses closed connections, not `pg_stat_statements` (see above).
- The clone diverged; see Server notes.

### T01 fixed (P1S05-Q 1a, 2026-11-09)

Owner chose option (a). T01 uses "battery software developer" (ESCO alt label). The oracle asserts
`oracle_set(ref, "occupation", alias) == [esco]` with `esco` found by the ESCO URI. Server evidence:
see the section "T01 server evidence" below (filled after the run). No graphs used (test-only change).

### T01 server evidence (status 2026-11-09, unfinished)

- Commit e188c3d58 (T01 uses "battery software developer") is checked out on the server clone
  `~/std-run/standard-c`.
- Run 1 (`~/std-run/p1s05-t01fix.log`): rebuilt the volume, then `std refdata seed` in `world_for`
  hit the 3600 s timeout of `tests/support/cli.py`: 413 passed, 8 errors (all T01-T05, T11, T12,
  flagged-value tests at fixture setup; not a T01 result). The `skill` type seed alone takes over
  48 min on the server.
- Run 2 is STILL RUNNING, queued behind P1-S03 on `flock /tmp/std-heavy.lock`, log
  `~/std-run/p1s05-t01fix2.log` (started tests/contract/p1_s05 tests/unit; it reuses the volume that
  P1-S03's seed completes). Do not start another one.
- Next: when run 2 ends, read the last 30 lines of the log (expect 421 passed). Then, in a scratch copy,
  swap the oracle's expected entity for 2937's (ESCO bd272aee-...) and show T01 fails; record the
  oracle/T01 result and the summary line here and in TESTS_FAIL.md.

### T01 swap check: STATE at the stop for the usage limit (2026-11-11), NOT finished

- The 421-passed run of T01 (e188c3d) is recorded by the lead; the swap check is owed.
- Server clone `~/std-run/standard` has ONE uncommitted, temporary edit in
  `tests/contract/p1_s05/test_p1_s05_world.py`: the line `esco = 2937  # SWAP CHECK, never
  committed` before `r = run(...)` in T01 (after the precondition assertion, so the run fails at
  the result assertion if T01 checks the entity). It must be removed, see below.
- Run in progress when stopped (it may finish on its own; `std refdata seed` of the world was
  running): only T01, command
  `flock /tmp/std-heavy.lock env PATH=$HOME/.local/bin:$PATH uv run pytest -q -p no:randomly --runxfail "tests/contract/p1_s05/test_p1_s05_world.py::test_P1_S05_T01_software_developer_resolves_to_the_esco_entity_by_alias"`,
  log `~/std-run/a-p1s05-t01swap.log`, exit file `~/std-run/a-p1s05-t01swap.exit`.
- Next: (1) read the exit file and the `E ` lines of the log; expected `1 failed` with
  `AssertionError` showing `state='resolved'`, an `entity_id` that is not 2937, `tier0.alias`.
  An error at fixture setup (seed timeout) is not a result: report it. (2) On the server clone:
  `git diff --stat` must show only that file with 1 insertion, then
  `git checkout -- tests/contract/p1_s05/test_p1_s05_world.py`, and `git diff -- tests` is empty.
  (3) Replace this section by the command, the failure line and the log name; commit
  `TEST P1-S05: T01 swap check recorded` (evidence only).
