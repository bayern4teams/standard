# P0-S09 red team, round 1

Tested head: `183446531` plus later probe commits (server clone B, via `srv-test.sh`). Graphs not used: three small loaders
(`src/standard/refdata/loaders/gleif.py`, `elf.py`, `ror.py`) and the staging path in `src/standard/refdata/stage.py`, read directly.
Probe file: `evidence/P0-S09/redteam/test_rt_p0s09.py` (ruff clean). Raw output: `evidence/P0-S09/redteam/raw_run1.txt`
(all probes), `raw_run2.txt` (the combined GLEIF release, re-run without the empty-type name that run 1 showed is rejected),
`raw_contract.txt` (contract and unit re-run, `-n 3`), `raw_contract_isolated.txt` (T01, T03 alone and the ROR RSS probe).

Verdict: **FAIL** (one medium finding, RT-09-01), see the table.

## Re-run

| Check | Result |
|---|---|
| `tests/contract/p0_s09` + `tests/unit/test_refdata_{stage,fetch,sources,seed,loaders,live}.py` | `-n 3`: `2 failed, 177 passed in 1136.89s`; T02, T04, T05, T06 and all unit tests pass. T01 and T03 fail on `std refdata load --source ror ... exited 137` (SIGKILL). Alone, again `2 failed, 1 passed` (T01, T03 fail the same way). The server had 0 to 1 GB free (22 GB, other agents' loads and mutmut), so I count 137 as an environment note, not a finding; the ROR load of the real release was **not** shown to pass by me: DEFERRED, rerun `pytest tests/contract/p0_s09/test_p0_s09_organizations.py -k "T01 or T03"` when the server is idle (the implementer's run: `6 passed`). ROR RSS probe RT-09-07: `MAXRSS_KB=1163656` at the kill |
| `evidence/P0-S09/verify.json`, `mutation.json` | stale: `git_sha 808e65c`, written 2026-10-28 before the implementation; `mutation.json` says `"modules": [], "reason": "no modules"` although `MUTATE.txt` now lists the three loaders. `verify.sh --cloud --step P0-S09` and the mutation gate were not re-run by me (the gate needs hours of mutants on a server with load average above 1000): **DEFERRED**, the lead's `verify.sh` run must refresh both files. |
| Tests read for weakening | `tests/contract/p0_s09/*` unchanged since `5380886`; `tests/pending.txt` is empty; no skip/xfail in the folder. T06 compares name sets (not multisets), so a duplicated name would pass; the plan says one name per type, so low. |

## Attacks

| ID | Attack | Result | Excerpt |
|---|---|---|---|
| RT-09-01 | ELF CSV with a NUL byte inside one `Entity Legal Form name Local name`, then load it, then load a clean ROR release | FAIL (medium) | `gleif_elf 1.6-rt-nul: exit=1 status=validated`, `event 15 failed: DataError: PostgreSQL text fields cannot contain NUL (0x00) bytes`; outbox `[(15, 'release.activate', 2, 'DataError ...'), (18, 'release.activate', 0, '')]`; the next, clean `ror` load: `exit=1 ... event 15 failed`; `ref.legal_form rows: (0,)` |
| RT-09-02 | GLEIF lei2 with the same LEI twice | PASS | `exit=1 status=rejected`, `duplicate external_id 'AHQ58IZGFD6HU3WJDY55' of gleif (2 times)` |
| RT-09-03 | GLEIF legal name with a NUL byte | PASS | `exit=1 status=rejected`, `...cannot store a value of the release files (... ACME\u0000...). Fix: fetch the release again as a new version` |
| RT-09-04 | GLEIF `rr` file with a one-field row | PASS | `exit=1 status=rejected ... (IndexError: list index out of range). Fix: fetch the release again` (clean reject; message names no row, low) |
| RT-09-05 | GLEIF other-name with an empty `.type` | PASS | `status=rejected`, `unknown name kind 'gleif_': add it to the trust table after the owner's decision` |
| RT-09-05b (D1, own SQL on `ref.external_concept_version`) | One release with a lowercase status `retired`, an ACTIVE parent that is no LEI of the file, a self-parent, and a legal name `Robert'); DROP TABLE ref.legal_form;-- <RLO> emoji é` | PASS (low note) | loaded `active`; the name is stored intact; `retired` is stored `active`; relations `[{'target_external_id': 'ZZZZZZZZZZZZZZZZZZ99'}]` and a self-parent `SZ0JAU6QMNY9ZGFFB962 -> SZ0JAU6QMNY9ZGFFB962` are stored without error. `stage.py::check_records` checks only `ConceptRecord.parents`, which none of the three loaders fills (they write `relations`), and `check_staged` skips parents, so an in-authority parent that does not exist or points at itself is never validated. The plan names no such check; real-data effect not measured here (DEFERRED local: count `relations` whose target is not an external_id of the same release) |
| RT-09-06 | ROR through `stage.parse_release`: websites `http://1.2.3.4/`, `javascript:alert(1)`, `http://`, `http://[::1`, empty; a name without `types`; a name with `value: null`; a link without `type`; `external_ids` with `all: null`; `locations[0]` without `geonames_details`; status `Active`; a parent id not in the file | PASS | the five websites parse with no `domain`; null name value skipped; `ext_all_null`, missing `geonames_details` parse; missing `types`/`type` keys and `Active` give `LoaderError` (rejected release, message `(KeyError: 'types')`, names the folder); dangling parent `https://ror.org/zzzzzzzz0` accepted (same note as RT-09-05b) |

| RT-09-07 | Peak RSS of `std refdata load --source ror` of the real release 2.14 (the plan's T04 bounds GLEIF only) | LOW | killed with exit 137 at `MAXRSS_KB=1163656` (1.16 GB) on a server with about 0 GB free; the true peak is therefore above 1.16 GB, while `ror.py::read_json` says "a few hundred MB". No bound is violated (the plan sets none for ROR) |

## Findings

1. **RT-09-01, medium.** The ELF loader returns `Parsed.legal_forms`, which are not staged, so the staging checks that reject a NUL in a GLEIF or ROR record (RT-09-03) never see them. The first database write of an ELF row is `stage.py::insert_legal_forms`, inside the `release.activate` handler. A NUL there leaves the release `validated`, the event failed, and, because `events.apply_pending` stops at the oldest failing event, **every later release load of any source fails** (`event 15 failed`) until someone repairs the event by hand. Fix in the loader (reject a NUL, or any value PostgreSQL text cannot store, in `elf.py::parse`, as `stage.py::run` does for staged records) or validate `legal_forms` in `run` before `validated`. Reproducer: `pytest evidence/P0-S09/redteam/test_rt_p0s09.py -k elf_nul`.
2. **Low.** In-authority `parent` relations are never validated (RT-09-05b, RT-09-06). The existing `parents` check is dead for these loaders.
3. **Low.** Evidence files `verify.json` and `mutation.json` of the step predate the implementation (see Re-run).
4. **Low.** `ror.py::read_json` keeps the whole decoded JSON, the parsed array and the record list in memory; the ponytail comment says "a few hundred MB", the probe shows more than 1.16 GB (RT-09-07). The plan sets no ROR bound; the comment's number should be measured.

DEFERRED (local): the ROR load of the real release (T01, T03) under normal memory (see Re-run); the mutation gate for the three loaders (`uv run python scripts/mutation_gate.py --step P0-S09`).

## Round 2

Head: `43a1d1f` (plus sibling commits under me); my probe commit: see git. Task: confirm the
round-1 items and attack the NEW `test_p0_s09_mutants.py` T90-T95 (the record-builder tests that
killed the `x_record`/`x_records` class, `e3e9356`/`6aa2545`, gate rerun `a90d732`). Graphs: not
used (three loaders + their survivors read directly; `mutants/*.spans` and the mutated sources
decoded to map every surviving mutant id to its semantics). Probe file:
`evidence/P0-S09/redteam/test_rt2b_p0s09.py` (ruff clean; in-process, hand-executed mutant copies
of the loader sources, src/ untouched). Raw outputs: `redteam/raw_rt2b_*.txt`. The round-1
DEFERRED round-2 attempt (`REDTEAM_round2.md`, server busy) is fully executed here.

**Result: 9 PASS, 0 FAIL, 0 LIMIT, 1 OWNER, 1 DEFERRED, 1 LOW** (table below). Verdict: **PASS**.

| # | Attack | Result | Excerpt |
|---|---|---|---|
| 0 | Re-run `tests/contract/p0_s09` (T01-T06 + locked `test_p0_s09_redteam1.py`) + `tests/unit/test_refdata_{stage,loaders}.py`, `-n 2`, my own run | PASS | `95 passed in 1509.99s`, 0 skipped (raw_rt2b_suite.txt). The round-1 SIGKILL note is resolved: T01 and T03 (real ROR 2.14 load) passed with 21 GB free |
| 1 | RT-09-01 reproducer re-check: ELF with a NUL local name, then a clean ROR load (`test_rt_p0s09.py -k elf_nul`) | PASS (fixed) | `gleif_elf 1.6-rt-nul: exit=1 status=rejected ... the database cannot store a value ... NUL`; `pending outbox after the ELF load: []`; the next load `ror 2.14-rt-after: exit=0 status=active`; `ref.legal_form rows: (0,)` (raw_rt2b_round1recheck.txt) — the poisoning of later events is gone (`stage.py::create_stage` casts every ELF text through `SELECT %s::text[]` first, fix `66c5c29`) |
| 2 | Round-2 attempt rows RT2-02/03/05 re-run: locked redteam1 T01-T03; NUL/invalid-UTF-8 in every stored ELF column; GLEIF NUL + reload of a rejected version | PASS | all in the 95 (row 0); `test_rt2_p0s09.py`: `3 passed in 22.99s` (raw_rt2b_rt2probes-final.txt) |
| 3 | RT2-04: ELF with a legitimate 3 MB field (DB-storable, legal CSV) | LOW (new finding RT2B-07) | `exit=1 status=rejected: cannot read the files of ... (Error: field larger than field limit (131072))`. `loaders/__init__.csv_text_rows` reads with the stdlib csv default 128 KB field cap: one such field makes the release unloadable, and the message says "the publisher's file is damaged". Clean `rejected`, empty outbox, no `ref.legal_form` rows — no state damage; real ELF fields are far smaller; the plan names no bound. Fix if ever needed: `csv.field_size_limit` in `csv_text_rows` |
| 4 | R2B-01: lei2 with OtherEntityName columns but NO Transliterated columns; hand-executed survivor `x_records__mutmut_92` (`not others or not translits` -> `and`) | PASS, survivor NOT equivalent | orig: `lei2 has no OtherEntityName or TransliteratedOtherEntityName columns`; mutant#92: `parsed 1 record(s), names=['gleif_legal']` — a format break the real loader refuses parses green. T95 only removes BOTH groups; one header variant kills #92 |
| 5 | R2B-02: `the lei2 file is empty` / `the rr file is empty` arms (survivors #16/#17/#14/#15 are message mutations of exactly these texts) | PASS, arms uncovered | both arms reachable with a 0-byte CSV member and the exact texts assert cleanly — one assert per arm kills all four survivors; no T90-T95 node builds a header-less member |
| 6 | R2B-03: quoted ELF/GLEIF value holding an embedded CRLF; survivors `x_csv_rows__mutmut_28/_31` (`newline=""` -> None/dropped) | PASS, survivors NOT equivalent | orig name `'Line1\r\nLine2'`; both mutants store `'Line1\nLine2'` — progress.md calls them "format-literal variants", they silently rewrite values. One name case in T94 kills both (gleif is the same class the ror fix cannot have, ror has no csv path) |
| 7 | R2B-04: ROR record whose `locations[0]` has no `geonames_details` key; survivors `x_record__mutmut_49/_51` (default `{}` -> `None`) | PASS, survivors NOT equivalent | orig: record returned, `attributes={}` (plan: FIRST location only, even when empty — T90 never separates "first" from "first-with-country"); mutants: `AttributeError: 'NoneType' object has no attribute 'get'`. Round 1 RT-09-06 probed this input but outside the gate selection |
| 8 | R2B-05: missing-key message of a record that HAS its id; survivors `x_record__mutmut_4/_5/_6` (`raw.get('id')` -> `raw.get(None/'XXidXX'/'ID')`) | PASS (low) | orig: `a ROR record (https://ror.org/0abcd1234) lacks the keys ['links']`; mutant#4: `a ROR record (None) lacks the keys ['links']`. Message-only; T92 holds a record with an id, one clause (`raw['id'] in str(exc)`) kills the three |
| 9 | R2B-06: third status arm `withdrawn` -> deprecated, and `lei` preferred non-empty (edges T90-T95 defer or skip) | PASS, no gap | `withdrawn -> deprecated` (T06's generator covers all three ROR statuses and the stored statuses are compared against the plan rule — T91's comment is true); `preferred` wins over `all[0]` for `lei` too. Worth pinning in T91 as a freebie, not a gap |
| 10 | RT-ALL-03 on the a90d732 claims: mutation.json numbers vs the survivors' real semantics; "string-variant / order-permutation / format-literal equivalents" classification of the 16 ror + 34 gleif survivors | OWNER | kill rates stand (ror 0.917, gleif 0.864, elf 0.774 vs 0.75, and the selection tests re-run green here), but the classification is false for 3 classes / ~9 mutants (rows 4, 6, 7: real behaviour changes, killed by ~4 one-line asserts) and the ror message class (row 8). Non-core files stay above the floor either way, so the PASS verdict holds. Decision for the owner/lead: send T90-T95 one more pinning round (it is locked territory), and `x_parse__mutmut_4/5/10/11` (gleif Parsed init rows/expected) and the `utf-8-sig`/`" ".join` aliases ARE true equivalents |
| 11 | RT-ALL-02 full gate re-run myself (deep) | DEFERRED (local) | the gate needs ~hours of mutmut while the P0-S12 gate chain owns the box (task rule: resource collision => LIMIT/DEFERRED, not FAIL); the lead's run log `~/std-logs/q9-gate-P0-S09.log` and the rewritten `evidence/P0-S09/mutation.json` were read and match. Re-run: `uv run python scripts/mutation_gate.py --step P0-S09` on an idle server |

Round-1 items, status: **RT-09-01 FIXED** (rows 1-2, measured). Finding 2 (in-authority `parent`
relations never validated) **not fixed, still open**: `stage.py::check_relation_parents` (#261,
added for cross-authority links) skips `rel.target_authority == r.authority` and `check_staged`
still names parents as the ponytail upgrade path — unchanged behaviour, still low, not
re-reported. Finding 3 (stale evidence) **half fixed**: `mutation.json` refreshed at `a90d732`;
`verify.json` still holds `git_sha 808e65c` (2026-10-28) — the lead's next `verify.sh` run must
refresh it. Finding 4 (ror `read_json` memory note "a few hundred MB" vs measured >1.16 GB)
**not fixed**: the comment is unchanged in `ror.py:25`; no plan bound applies.

New findings (all low, none blocks the step): RT2B-07 (128 KB csv cap, row 3); the three
non-equivalent survivor classes with the one-line kills listed in rows 4/6/7 (the fix lives in
the locked T90-T95 file -> row 10, owner/lead call).
