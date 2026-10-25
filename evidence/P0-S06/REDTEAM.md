# P0-S06 red team, round 2

Verifier: Sonnet round (#160: re-check of the round-1 FAILs and of what the fixes could break; no attacks of my own).
Code under test: fix commits 9906417 and 4228ff2 (`src/standard/refdata/fetch.py` only), branch head 1802c66 (no later change to `src/`).
Scripts: `redteam/r2/*` (the round-1 scripts `redteam/*.py.txt` re-run unchanged, outputs in `redteam/r2/`; new: `b1_versions` and `b2_reserved_empty`, as `.py.txt` there). Round 1 is in `redteam/rounds.md`.
All runs used a temporary `STD_DATA_DIR` and a dummy `.env`.

**Result:** 9 PASS, 0 FAIL, 3 LIMIT, 1 OWNER, 1 DEFERRED (the last 5 carried over from round 1 and not re-run)

## Re-check of the round-1 FAILs

| ID | Attack and command | Expected | Observed | Verdict |
|---|---|---|---|---|
| S06-01 | `b1_versions`: `register-manual --version` `../x`, `../../../escaped`, an absolute path, `""`, `.`, `..`, `a/b`, `a\b`, `a<newline>b`; `fetch --source psl --version` `../../psl_escape`, `..`, `x/y`, `""` | refused, nothing written outside `releases/<source>/<version>/` | all nine unsafe register-manual versions exit 1 `version ... cannot be a folder name. Fix: use one name without '/', '\' or control characters, and not '.' or '..'`; fetch `../../psl_escape`, `..`, `x/y` exit 1 the same way. The final tree holds only `data/releases/esco/ok version 1:2/` and `data/releases/psl/2026-10-25/` (no stray folder). `fetch --version ""` is treated as no version (today's date, `releases/psl/2026-10-25/`), which is safe | PASS |
| S06-03 | `b2_reserved_empty`: `register-manual` from a folder holding `SHA256SUMS`, `MANIFEST.json` and `real.csv`; from a folder holding only `MANIFEST.json`; a plain file as control | refused before anything is written | exit 1 `holds MANIFEST.json and SHA256SUMS, which the release writes itself. Fix: rename or remove them, and register the data files only`; no release folder created, source folder unchanged; control file registered (exit 0) | PASS |
| S06-04 | `b2_reserved_empty`, `a3_exists` B and D: fetched psl release; (D) `SHA256SUMS` emptied and the data file corrupted; `MANIFEST.json` replaced by `{"corrupt": true}`, by non-JSON bytes, by `[]`, by an empty file, and deleted; `register-manual` over an empty `SHA256SUMS` | an incomplete release is not reported as present | D: exit 1 `release exists with different content ... SHA256SUMS is empty (an interrupted write leaves it so)`, the data file is left as it was; all five MANIFEST states: exit 1 `...MANIFEST.json is missing or unreadable`; register-manual: exit 1 `release exists with different content`; with the files and MANIFEST restored, a refetch says `already present` (exit 0). Residue, low: `std refdata check` over a corrupt `MANIFEST.json` still exits 1 with `KeyError: 'retrieved_at'. Fix: check the network and the URL ...`, which names the wrong fix (J11); no wrong "present" state remains | PASS |

## What the fixes could break (round-1 PASS items, re-run)

| ID | Attack and command | Expected | Observed | Verdict |
|---|---|---|---|---|
| R2-04 | `scripts/verify.sh --cloud --step P0-S06` in the working repo (head 1802c66 per `verify.json`, which includes the lead's commits) | green, same or higher counts | `240 passed, 7 xfailed`, 0 skipped, `check_cloud_deferred: OK (0 deferred)`, 8 guards pass, mutation `sources.py 1.0`, `fetch.py 0.846` (the implementer's 0.848; both above 0.75, `r2_mutation.json`, `r2_verify.json`, `r2_verify_tail.txt`) | PASS |
| R2-05 | "different content" refusal: `a3_exists` G, E; `a6_manual_exists` 3, 4, 5 | refusal with the exact message, nothing rewritten | fetch over a corrupt file: exit 1 `release exists with different content ... Files that differ from SHA256SUMS: public_suffix_list.dat`; sums listing a missing file: exit 1 `... nothere.dat`; register-manual with a changed file, a subset, a superset: exit 1 with the exact message; register of identical files: `already present` | PASS |
| R2-06 | T05: `a4_check` (linguist before and after a fetch; `check` of all sources) | only HEAD requests to file URLs, folder unchanged | linguist: one `HEAD 200`, `tree unchanged: True` (3 times), `changed false` after the fetch; all sources: 14 `HEAD`; the only `GET`s are the GLEIF API, the GeoNames index page and the ROR API (403), none a file URL | PASS |
| R2-07 | 2x disk check on a tmpfs: `a5_disk` (psl, 338012 B, 2x = 676024) and `a5b_disk_manual` (100000 B, copy and move) | refuse below 2x before writing, accept at 2x | free 675840 B refused (`675840 bytes free, 2 x 338012 bytes needed`), 679936 B fetched, 335872 B refused; register-manual 122880 B refused for copy and move, 245760 B registered | PASS |
| R2-08 | GLEIF-style version `2026-10-25 16:00:00` through `release_dir`; `register-manual --version "ok version 1:2"`; `isco08` (name with a space) fetch and refetch (`a12_spaces`) | accepted | `release_dir` returns `/d/releases/gleif/2026-10-25 16:00:00`; the registered release `ok version 1:2` verifies; `ISCO-08 EN.csv` fetched, `sha256sum -c` OK, refetch `already present` (the stricter `check_existing` accepts a good release); `--version bogus` on a fixed-version source still refused | PASS |
| R2-09 | Failed download and resume: `a10_flaky`, `a10b_resume` (local server cutting the body, attack tool) | no `SHA256SUMS` after a failure; rerun repairs; resume works | always cut: `failed after 5 retries`, folder `big.bin.part` only, rerun succeeds; cut at 2.5 MB: `Range: bytes=2097152-` with `If-Range`, hash equal. `a3_exists` F (leftover `.part`, no sums): refetch verifies | PASS |

## Carried over from round 1 (not re-run; the fixes do not touch them)

| ID | Item | Verdict |
|---|---|---|
| S06-05 | `--move` moves a symlink of `--path` into the release | LIMIT |
| S06-06 | newline, NUL and reserved names from hand-made file names or a hostile GLEIF answer | LIMIT |
| S06-07 | extra file beyond `SHA256SUMS`, deleted `SHA256SUMS` over a corrupt file, `SHA256SUMS` a directory (still the same output in `a3_exists` A, C, H) | LIMIT |
| S06-18 | release folder names versus reference-data-setup §4 (now owner question 38) | OWNER |
| S06-17 | `std refdata check --source ror` and `std refdata fetch --source ror`, hosts blocked in the cloud | DEFERRED (local): the same two commands on the owner's machine |
