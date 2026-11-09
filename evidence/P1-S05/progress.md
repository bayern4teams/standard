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
