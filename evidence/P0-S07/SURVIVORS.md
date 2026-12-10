# P0-S07 survivors (wt4 scored run, 2026-12-10)

This file REPLACES the Q5-era content (2026-12-08 stage.py-only rerun, commit cf17467).
Scored run: fresh detached worktree at b426137, fresh uv-synced venv, fresh mutmut cache,
TMPDIR=/tmp, wt-local restricted pyproject selection (p0_s07 T06/T07 + tests/unit +
tests/property, per MUTATE.txt and LEAD steer 443c514); `p0s07_wt4_sanity.py` verdict
CLEAN (all 10 kill tests in the reachability map, zero must-kill survivors). Every mutant
below was re-read with `mutmut show` from THIS run's mutants/ folder.

Scores: stage.py 0.8663 (861 killed + 1 timeout, 133 survived; thr 0.75 PASS) |
isco 71, isic 247, cip 191, iscedf 124, isced 51, naics 303 — all killed, 1.0 PASS |
skos.py 0.8286 (116 killed, 24 survived; thr 0.75 PASS) | seed.py 0.9154 (364 killed + 4
timeout, 19 survived, 15 no-tests; CORE thr 0.90 — rate PASS; every survivor adjudicated
here, as the core rule requires).

## seed.py (CORE) — 19 survivors, per mutant

Prefix `standard.refdata.seed.` (the full IDs below are written out verbatim so the gate's
justification check can match them).

x_run (9):

- `standard.refdata.seed.x_run__mutmut_13`: `psycopg.connect(admin_url, autocommit=True)`
  -> `autocommit=None`: falsy -> the default non-autocommit mode; ANALYZE runs in the
  implicit transaction the `with` exit commits. Statements, results and committed data
  identical; no selected test observes commit timing. Near-equivalent (perf/locking intent
  of the real flag).
- `standard.refdata.seed.x_run__mutmut_15` the keyword is dropped entirely -> same default.
  Same reasoning.
- `standard.refdata.seed.x_run__mutmut_16` `autocommit=True` -> `autocommit=False`: the
  explicit default. Same reasoning.
- `standard.refdata.seed.x_run__mutmut_18` `events.take_applier_lock(work, settings)` ->
  `(..., None)`: the run was executed end-to-end by the real-seam seed tests (they reached
  this function), so the lock IS taken under the mutant; `settings` feeds only the timeout
  choice, whose effect no test can observe without a held-lock timing test (a P0-S04
  lockwait concern, not a seed.py data behavior). Near-equivalent on the tested path.
- `standard.refdata.seed.x_run__mutmut_20` the `settings` argument is dropped. Same
  reasoning.
- `standard.refdata.seed.x_run__mutmut_22` `stage.apply_until_done(ref, work, ...)` ->
  `ref=None`: the ref connection is touched only when a crashed earlier apply left pending
  events; no selected test builds that crash-residue state, so the mutant argument is never
  read. Killable only by orchestrating a half-finished apply before `seed.run` — outside
  this step's M tests. Adjudicated non-killable cheaply; the crash path itself is
  stage.apply_until_done's own contract (gated under P0-S05).
- `standard.refdata.seed.x_run__mutmut_24` the call's label argument -> `None`,
  `standard.refdata.seed.x_run__mutmut_28` -> `"XXstd refdata seedXX"`,
  `standard.refdata.seed.x_run__mutmut_29` -> `"STD REFDATA SEED"`: the label feeds only
  the crash-hint messages inside `apply_until_done` (same dead-on-the-tested-input path as
  mutmut_22); every observable output is byte-identical. Message-only mutants.

x_seed_release (6):

- `standard.refdata.seed.x_seed_release__mutmut_40`/`standard.refdata.seed.x_seed_release__mutmut_41`
  `"ANALYZE seed_todo"` -> `"analyze seed_todo"` / `"ANALYZE SEED_TODO"`;
  `standard.refdata.seed.x_seed_release__mutmut_44`/`standard.refdata.seed.x_seed_release__mutmut_45`
  the same pair for `seed_ids`; `standard.refdata.seed.x_seed_release__mutmut_73`/
  `standard.refdata.seed.x_seed_release__mutmut_74` for `seed_map`: PostgreSQL folds
  unquoted keywords and unquoted identifiers, so all six send byte-equivalent statements to
  the server. EQUIVALENT.
- Note for the lead: wt2's `x_seed_release__mutmut_80` (`todo+attach -> todo-attach`,
  needs > 250k concepts to diverge) is NOT in this run's survivor list — the STATEMENT_ROWS
  slice math kept it killed.

x_write_names (4):

- `standard.refdata.seed.x_write_names__mutmut_1` `ref.cursor(name="seed_names")` ->
  `name=None` (client-side cursor), `standard.refdata.seed.x_write_names__mutmut_2` ->
  `"XXseed_namesXX"`, `standard.refdata.seed.x_write_names__mutmut_3` -> `"SEED_NAMES"`:
  the server-side cursor name is a label; the COPY-written rows are identical (with `None`
  only the memory profile the docstring names changes). The cursor name is observable only
  by a concurrent `pg_cursors` observer — no data-viewable difference; EQUIVALENT for
  test-observable behavior.
- `standard.refdata.seed.x_write_names__mutmut_8` `cur.fetchmany(BATCH)` ->
  `cur.fetchmany(None)` (psycopg's default arraysize): smaller batches, identical rows
  written. EQUIVALENT.

## loaders/skos.py — 24 survivors (non-core, threshold PASS)

Prefix `standard.refdata.loaders.skos.`.

x_parse_skos (13):

- `11`/`12`/`13`: the second line of the "N skos:notation values" LoaderError — `"XX...XX"`
  wrap, lowercase, UPPERCASE variants. The prefix naming the URI and notation count is
  intact; only fix-hint tail wording mutates, and the selected tests pin the prefix, not
  the tail (the deep pin lives in the LOCKED SKOS test files). Message-only.
- `24`: the unresolvable-`skos:broader` LoaderError message -> `None`: the raise still
  happens; the crafted file that reaches it (broader pointing at an un-notated concept)
  exists in no selected test. Message-only on an untested path.
- `44`/`45` (`"nace_title"` -> `"XXnace_titleXX"`/`"NACE_TITLE"`) and `50`/`51` (same for
  `"nace_code"`): name kinds are checked only by `std refdata load` validation against
  `seed.TRUST` (owner decision #290) — nace loading is behind G-NACE and no selected test
  loads a nace release; parse-level tests pin label text/lang, not the kind string. Not
  killable inside this step; kind governance belongs to the P0-S13 trust-table gate.
- `54`/`55`/`56`/`62` (`rows`/`expected`/`excluded` -> `None`, `excluded` minus -> plus)
  and `61` (the `excluded=` argument dropped): the Parsed counters are consumed by load
  validation, which no selected test runs for nace (G-NACE); parse-level tests never read
  the counter fields. Untested-by-this-step data.

x_subjects (11):

- `3`/`5` `etree.parse(str(path), PARSER)` -> parser argument `None`/dropped: PARSER is the
  hardening parser (network/entity settings); parse output on official files is identical
  and no selected test feeds an entity-expansion/XXE file. Near-equivalent on tested input.
- `7`/`8`/`9`: the XMLSyntaxError LoaderError message -> `None` / `"XXthe official fileXX"`
  / `"THE OFFICIAL FILE"`: the damaged-file test asserts the `"cannot be read as XML"`
  prefix, which every variant keeps. Message-only.
- `16`/`23` `continue` -> `break` on non-`rdf:Description` children / on `rdf:about`-less
  (nodeID) elements: in both official files the OrderedCollection list nodes trail every
  concept, so grouping output is identical on all official input; only a crafted
  collection-first file would diverge and the plan rules nothing for such a file.
  Equivalent on official input.
- `39`/`46`/`54`/`66` the `or ""` empty-node fallbacks -> `or "XXXX"` for
  `rdf:type/@rdf:resource`, `skos:notation`, `skos:prefLabel`, `skos:broader`: fire only on
  nodes without text/resource; official files contain none, the locked fixtures fabricate
  none. Equivalent on official input.

## stage.py — 133 survivors (non-core, threshold PASS 0.8663)

Not gate-required (02 §2: not a core module); named per the lead's selection-first policy,
grouped by function (all classes re-checked against this run's `mutmut show` diffs; same
shape as the Q5-era draft, now under the restricted P0-S07 selection which is why the count
moved from 102 to 133 — fewer foreign-step tests contribute kills):

- `x_run`: 32, 34, 48, 50, 52, 54, 56, 58, 65, 73, 74, 77, 78, 97, 98, 99, 101, 102, 103,
  107, 108, 109, 110, 111, 113, 114, 119, 120, 121, 126, 128, 129, 130, 137, 147, 149, 209,
  210, 257, 258, 260 — message/case variants and whole-store paths exercised only by
  full-release contract tests of other steps (M tests T06/T07 pin duplicates + checksums).
- `x_activate_release`: 5, 6, 8, 9, 10, 11, 12, 13, 14, 15, 51, 52, 55, 56 — payload-key
  probe strings (`"XXdiffXX"`) and `apply_rows` argument None/drop variants on paths the
  activation tests do not drive.
- `x_insert_legal_forms`: 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19 — SQL/message
  string variants inside the legal-form insert path.
- `x_reload_deferred`: 9, 20, 25, 29, 30, 32, 33, 38, 40, 42 — deferred-reload paths
  (T10's table rows exercise the happy path only; a crash mid-reload state is not built by
  any selected test).
- `x_aliases_of`: 8, 9, 10, 11, 12, 13, 15 and `x_unique_aliases`: 8, 9 — alias
  string/order/format variants.
- `x_check_staged`: 9, 10, 18, 19, 20, 21, 23 — crosswalk/deferred check messages.
- `x_create_stage`: 4, 5, 11, 26, 27, 44, 45 — the `isinstance(v, list)` guard flips
  (4/5: `and False` / `or True` — no selected release feeds a nested legal-form list) and
  staging-DDL string variants.
- `x_classify`: 6, 13, 18, 20, 30, 34 — crosswalk classification branches the real
  releases all land in the same class for.
- `x_excluded_codes`: 1, 3, 4, 5, 6, 7 — the aggregate-code set membership checks; every
  selected release's excluded codes pass identically.
- `x_canonical_json`: 4, 9, 10, 11 — serializer kwargs (key order/separators on inputs
  where they coincide).
- `x_check_relation_parents`: 8, 18, 25 — break/continue and message variants on the
  missing-parent report path.
- `x_register`: 1, 5, 6 — same shape as the seed register mutants killed in b426137: the
  `release.activate` read-back sees the import-time registration. stage.py is non-core so
  these are NOT required to be killed; the same registry-pop seam would kill them if the
  lead wants parity (cheap, one test like `test_seed_types...`).
- `x_parse_release`: 4, 17; `x_retrieved_at`: 11, 13 — checksum/date parse message edges.
- `x_apply_until_done`: 12; `x_drop_stage`: 10; `x_guard_stream`: 1; `x_start_release`: 53;
  `x_verify`: 13 — single mutants on crash-hint/guard paths.
- The 15 seed `no tests` mutants (unreached by the whole selection, `not checked`-free) are
  counted out of the seed denominator by the gate as `no tests`.

The full per-mutant diffs of this run are in `~/std-logs/p0s07-wt4-attempt5/survivor_diffs_scored.txt`
(176 blocks; the three killed register mutants of attempt #5 are documented in progress.md).
