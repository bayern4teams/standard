# P0-S12 red team, round 1

Head tested: `a90d732` (step suite re-run in place and from a clean clone, both probe scripts,
guards). The loaders' bytes are unchanged since `2aeeae0` (2026-12-05), which the completed deep
mutation gate of 2026-12-07 (progress.md "GATE RAN — PASS", `~/std-logs/q8-gate-P0-S12.log`)
covered — `git log 2aeeae0..a90d732 -- src/standard/refdata/loaders/wikidata.py
src/standard/refdata/loaders/vocab.py` is empty, so the gate verdict covers the tested bytes.
Graphs not used (#164): no indexed graph project for this cwd; the step is two small loaders
(`refdata/loaders/wikidata.py`, `refdata/loaders/vocab.py`) plus `vocab.py`, read directly with
their three contract files and the shared helper `p0_s12_refdata.py`.

Probe files: `redteam/probe1_w3c_tsv_escapes.py` (W3C TSV escapes, QID boundaries) and
`redteam/probe2_vocab_yaml_shapes.py` (YAML duplicate keys, falsy/malformed aliases, anchor
expansion). Both call `parse()` directly — pure functions, no containers, no repo edits; repro:
`cd <repo> && .venv/bin/python evidence/P0-S12/redteam/probe1_w3c_tsv_escapes.py` (then the same
for probe2). Raw outputs: `redteam/raw_probe1_escapes.txt`, `raw_probe2_vocab_yaml.txt`,
`raw_contract_rerun.txt`, `raw_clean_clone.txt`. Own checks: the locked `check_cloud_deferred.py`
classifier run on T02's exact failure message, the owner YAML parsed, mutation.json vs the gate
log, `.env` value scan of the diff and every evidence file.

**Result: 9 PASS, 3 FAIL, 0 LIMIT, 0 OWNER, 2 DEFERRED** — the three FAILs are input-shape
findings in the two loaders (one Wikidata, two vocabulary), none is a data-safety break; the
step's claims all confirmed.

## Re-run

| Check | Outcome |
|---|---|
| `PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest tests/contract/p0_s12 -q` at `a90d732` | `1 failed, 11 passed in 24.96s`, 0 skipped — equals the implementer's `1 failed, 11 passed` (progress.md 2026-12-05); the one failure is T02 `release wikidata/<date> missing` (owner fetch, #292 parked) |
| T02 deferral class proved by the locked guard itself: `check_cloud_deferred.classify('P0-S12-T02', <its exact JUnit message>)` | `Release gated` (message contains `release wikidata/<date> missing`, wikidata ∈ the guard's sources); `T06 -> Owner gate` also re-proved — the cloud gate of 60 §5 holds for this step |
| RT-ALL-01: `git clone` into a scratch folder + `git checkout a90d732` + `uv sync --frozen` + the same suite | `1 failed, 11 passed in 23.08s`, 0 skipped (`raw_clean_clone.txt`) — same counts in place and clean; (the copied `.env` points at the same owner-gated data dir, so T02 is the same parked owner release, not a clone artifact) |
| RT-ALL-02 (MUTATE-relevant claims, not a full gate re-run): `evidence/P0-S12/mutation.json` vs progress.md vs the gate log | match exactly: `wikidata.py 0.7709` (138 killed / 41 survived), `vocab.py 0.8454` (164 / 30), both `core false threshold 0.75`, `pass true`, `unreached_tests []`; the log tail says `kill_rate=0.771 PASS`, `kill_rate=0.845 PASS`, `mutation_gate: OK`; non-core → no SURVIVORS.md needed; `MUTATE.txt` (2 modules + T03/T07) equals the `[tool.mutmut] pytest_add_cli_args_test_selection` lines added by `675b4c0` |
| `tests/unit/test_refdata_seed.py -q` (the kind closed-set pin) | `6 passed in 0.19s` |
| `bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"` | 8/8 OK at the commit carrying this file (footer) |
| `scripts/verify.sh --cloud --step P0-S12` (full) and `mutation_gate.py --step P0-S12` (full deep re-run) | **DEFERRED (local)**: each is hours and this box carries sibling red-team suites (OOM reboot context); the step's pytest scope, the gate evidence chain and the guards were re-run by me (rows above). Exact commands: `bash scripts/verify.sh --cloud --step P0-S12`, `uv run python scripts/mutation_gate.py --step P0-S12` (profile `deep`) |
| `evidence/P0-S12/verify.json` | stale: `git_sha 5f45534`, 2026-10-29, `mutation: null` — written before the loaders existed (same finding as P0-S16 round 1 F2); cloud `check_evidence` only checks existence, so the gate holds; see finding 4 |

## Attacks

| # | Attack (expected) | Verdict | Observed (excerpt) |
|---|---|---|---|
| 1 | RT12-01 (own, RT-SQLI-02 byte-exactness): W3C TSV escapes through `wikidata.parse` — the loader's docstring binds the format to W3C "SPARQL 1.1 Query Results CSV and TSV Formats" §4, which serializes terms "in the format specified by Turtle", and Turtle allows “backslash-u escapes” (`\\uXXXX`) and `\\UXXXXXXXX`. Name `"caf\u00e9"` must store `café`, `"\U0001F600 emoji"` the emoji; undefined escapes must not silently lose data | **FAIL** | `cafu00e9` and `'U0001F600 emoji'` stored (`raw_probe1_escapes.txt`): `term()`'s `re.sub(r"\\(.)", lambda e: ESCAPES.get(e[1], e[1]), …)` drops the backslash of every escape it does not know — `\\uXXXX` decodes to the literal text `uXXXX`, and `"a\xb"@en` (also not spec input) silently becomes `axb`. `\t` `\n` `\"` decode correctly. Silent corruption of spec-legal names; the values flow into `ref.external_concept` unchanged, so a spec-conformant producer (Turtle escaping is allowed, not optional) writes wrong names with exit 0. Repro: probe 1 |
| 2 | RT12-02 (own): QID boundary and IRI shapes — 10-digit `Q9999999999` (legal), 11-digit (illegal), lower-case `q105` (the wmde pattern is `/i`, the loader is upper-case), `https://…/entity/Q106`, bare `Q107`. Expected: legal loads; every other excluded and named, never a concept | PASS | records `['Q101', 'Q102', 'Q103', 'Q104', 'Q9999999999']`; `counts.excluded.malformed_qid` names all four (`Q10000000000 (P1566.tsv)`, `q105 …`, `https://…Q106 …`, `Q107 …`), `excluded 4`, `rows 9 = expected 5 + excluded 4`. Notes 5 and 6 for the upper-case-only and https-IRI readings — both fail closed into the documented exclusion path, so not FAILs |
| 3 | RT12-03 (own): `vocab.parse` on a mapping with a duplicate `id:` key inside one item (`id: lost_id` then `id: kept_id`). YAML 1.2 core requires unique keys; the loader claims to validate items (#264). Expected: rejected, or loss impossible | **FAIL** (low) | `ok`, ids parsed `['kept_id']` — `yaml.safe_load` is last-key-wins and collapses the duplicate before the loader sees it, so an owner file with a stale leftover key silently loads one item and loses the other (`raw_probe2_vocab_yaml.txt` row 1, row 7 shows the PyYAML behaviour). Accidental-trigger class (RT-ALL-06 #150 rule) ⇒ FAIL not LIMIT; `std vocab approve` binds the SHA, so it is also inside the approval the owner typed |
| 4 | RT12-04 (own): falsy non-list `aliases` (`aliases: 0`, `aliases: ""`) — malformed per the plan's item format; must be rejected like a non-empty string | **FAIL** (low) | `aliases: 0` and `aliases: ""` load fine with only the label name (`vocab.py` `entries = item.get(key) or []` treats any falsy value as `[]`); `aliases: hello` and `lang: 5` are correctly rejected naming the item. Same fail-open family as row 3, smaller impact |
| 5 | RT12-05 (own): YAML anchor expansion (billion-laughs) as `vocabulary.yaml`; alias entries with extra keys | PASS | bomb rejected in 0.00 s by the top-level list check before any traversal — the expansion is unreachable in this loader; extra alias keys are ignored by `pairs()` (note 7). `lang: 5` rejected ("has no text for 'lang'") |
| 6 | Approval binding: can `std vocab load` run over a file whose bytes differ from the approved SHA? `load` re-hashes the file and queries `work.decision_event` for `vocab.approve`+`human`+that SHA | PASS | code read (`vocab.py::load`/`approved`) + T05 re-run green: a file changed after its approval is refused with `owner approval missing`, 0 concepts (the implementer's own attack, re-run by me at `a90d732`) |
| 7 | RT-ALL-03: the claims of the recent progress.md sections checked by my own reads and runs (I4) — suite `1 failed, 11 passed`; gate `0.771/0.845 PASS`; owner YAML "36 items, 13 seniority / 18 job_function / 5 employment_type, all maps_to empty, emp_* ids"; `stdref/0011` adds the entity type; `seed.py` carries the row; open questions 17/18 (p1_s01 12-pin) resolved | PASS | my parse of `docs/vocab/seniority-function.yaml`: `items 36`, `kinds {'seniority': 13, 'job_function': 18, 'employment_type': 5}`, `maps_to all empty True`, emp ids `['emp_full_time', 'emp_part_time', 'emp_contract', 'emp_temporary', 'emp_seasonal']`, 0 duplicate ids; `src/standard/migrations/stdref/0011_employment_type_entity.sql` and the seed row exist; `test_p1_s01_schema.py` T04 now pins `== 13` and `tests/unit/test_match_policy_view.py` `== 13` (lead commit `d681de4`) — the implementer's "forced beyond" red is closed at the tip |
| 8 | RT-ALL-04: read `675b4c0`+`2aeeae0` (the step's src diffs) for stubs, dead code, unused config, silent `except` (C4, F6) | PASS | no stubs; the loaders' every `except` wraps into a `LoaderError` with a Fix line (never silent), `approve`'s `except EOFError` falls to "not approved" (fails closed); the empty `approved_event` handler is a documented no-op (the approval lives in stdwork, 0001_core.sql note) |
| 9 | RT-ALL-05: grep the step's diffs, all of `evidence/P0-S12/**` and my raw logs for values of the 28 non-trivial `.env` entries | PASS | hits only on non-secret config tokens (`STD_ARGILLA_WORKSPACE` name, `SRC_DIFFBOT_KIND`, `SRC_ZOOMINFO_KIND`, a `STD_DATA_DIR` path); zero values of any `PASSWORD`/`API_KEY`/`SECRET`/`TOKEN` key |
| 10 | RT-ALL-06: read the diffs for code run outside the tested path (`.pth`, sitecustomize, pytest plugins/hooks, `[build-system]`, `[tool.uv]`, git hooks) | PASS | the src diffs add loaders + CLI wiring; `675b4c0`'s only pyproject lines are the two `[tool.mutmut]` test-selection entries (the gate's own mechanism, the pattern P0-S10/P0-S11/S16 use); nothing runs at install or interpreter start |
| 11 | Tests read for weakening (assertions vs the plan, expected values copied from code output, hidden skips): all three test files, `p0_s12_refdata.py`, `fixtures/three_kind_vocab.yaml`, `MUTATE.txt` | PASS | no skip/xfail anywhere; `tests/pending.txt` holds one line, not P0-S12; oracles come from the W3C spec, the wmde pattern, the fixture header and the test's own row counters (`tsv_data_rows` counts the generated file, not loader output); T08 requires all 12 properties seen; T12 pins the closed set against the widened code (a green-by-construction risk deliberately covered); the generator's `rand_name` names never embed escapes — the gap probe 1 walked into |
| 12 | Full deep mutation-gate re-run and full `verify.sh --cloud --step P0-S12` | DEFERRED (local) | rows in the Re-run table (hours on a box carrying sibling suites; the gate ran to completion on these exact bytes today, evidence verified row 4). Exact commands there |

## Findings

1. **FAIL 1 (attack 1) — W3C TSV `\\u`/`\\U` escapes corrupted.** `wikidata.py::term` must decode
   the Turtle-escape set the cited format allows (at least `\\uXXXX`, `\\UXXXXXXXX`) or reject an
   unknown escape instead of dropping the backslash. Repro:
   `.venv/bin/python evidence/P0-S12/redteam/probe1_w3c_tsv_escapes.py` →
   `W3C \uXXXX escape corrupted: … != ['café']`. The generator emits no escapes and the owner's
   fetch has not run, so nothing is corrupted yet; this must be fixed before the QLever fetch of
   P0-S17 feeds real labels (non-ASCII names are the norm on Wikidata).
2. **FAIL 2 (attack 3) — duplicate YAML mapping keys silently lose items.** A duplicate-key-safe
   read (reject the file naming the key) in `vocab.parse`, or `yaml.load` with a constructor that
   refuses duplicates; the item-level duplicate-id check cannot see it.
3. **FAIL 3 (attack 4) — falsy non-list `aliases`/`maps_to` treated as empty.** Check `is list or
   None` explicitly in `pairs()` instead of `item.get(key) or []`.
4. **LOW, stale evidence:** `verify.json` is from 2026-10-29 at `5f45534` with `mutation: null`
   and `TESTS_FAIL.md` predates the third axis; a lead run of `verify.sh --cloud --step P0-S12`
   refreshes them (cloud `check_evidence` checks existence only, so the 8/8 gate holds meanwhile).
5. **Note:** the loader accepts only upper-case QIDs while the cited wmde `ItemId::PATTERN` is
   `/i`; the docstring names this choice ("the extract is upper case") and the fallback is the
   documented exclusion, so it is a plan-confirmation item, not a FAIL.
6. **Note:** `https://www.wikidata.org/entity/Q…` item IRIs are counted malformed; Wikidata
   mints the `http:` IRI, so this is fail-closed and correct for the extract, but worth one line
   in the plan if the QLever result ever serializes `https:`.
7. **Note:** unknown keys inside an alias/map entry are ignored by `pairs()` (`{text, lang, note}`
   loads); the item-level keys are not checked by the loader either (only by the tests'
   `read_vocab`). Harmless for the approved-owner flow; strict-key checking would match #264.

## Guard footer

`bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"` at the commit
carrying this file: **8/8 guards OK** (full output: `~/std-logs/rt-p0s12-guards-cloud.log`; the
box does not push — commit is local per the owner's rule).
