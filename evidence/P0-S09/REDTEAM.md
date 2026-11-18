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
