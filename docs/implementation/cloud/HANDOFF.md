# Cloud run handoff: the only memory that survives a session

The lead overwrites this file in every `LEAD` and `ACCEPT` commit. A fresh session reads it first, then [60-cloud-run.md](../60-cloud-run.md). Git is the memory; a session's context is not.

**Lock:** none · **Autonomy:** unattended-through-phase-3 · **Last heartbeat:** 2026-10-25T23:39:12Z

Lock protocol: a session sets `Lock: <ISO time>`, pushes it, and refreshes it in every commit; a lock older than 75 minutes is stale. `Autonomy` is `off`, `dryrun` (a tick only records what works, [SUPERVISOR.md](SUPERVISOR.md) step 1b) or `unattended-through-phase-3`. Only the owner changes it.

**Branch:** `impl/phases-0-3` · **Current phase:** 0 (P0-S01, P0-S02 accepted, P0-S02 follow-ups done; P0-S03 blocked-owner on questions 27-30; P0-S04, P0-S05, P0-S06 accepted with owner-review; P0-S07 blocked-owner on questions 39-50) · **Argilla in cloud:** yes (P0-S02: T07 passed in the lead's and the red team's `verify.sh --cloud` runs; #133)

## Steps

States (60-cloud-run.md §6): `todo` · `in-progress` · `cloud-accepted` · `cloud-accepted, deferred` · `cloud-accepted, owner-review` (#154) · `blocked-owner`.

| step | title | state | last commit | lead verdict |
|---|---|---|---|---|
| P2-S01 | Schema | todo | | |
| P2-S02 | Model client, System-One adapter, retries, queue (D28, models.md §7, #66, #107) | todo | | |
| P2-S03 | Tier 1 lexical retrieval (S1, D32, #88) | todo | | |
| P2-S04 | Embedding index and vector retrieval (D32, #89) | todo | | |
| P2-S05 | Reranking and the k cut (D25, #61) | todo | | |
| P2-S06 | Tier 2 and tier 3 (D25, D26, D27, #59, #60, #62, #63) | todo | | |
| P2-S07 | Review queue, bulk confirm, alias growth, new entities, relation suggestions (D29, #8, #15, #70, #114, #120, #129) | todo | | |
| P2-S08 | Phase commands and orchestration (#130) | todo | | |
| P2-S09 | Benchmark harness (D30, #75–#87; ground-truth-guide.md §8) | todo | | |
| P2-S10 | Owner approval → policy (D30a, #86) | todo | | |
| P2-S11 | Phase-2 exit (X2.1, X2.2) | todo | | |
| P1-S01 | Schema (migration `stdwork/0003_bindings_values.sql`) | todo | | |
| P1-S02 | Distinct-value streaming and multi-value splitting (D9, D12, D15) | todo | | |
| P1-S03 | Column-type detection and confirmation (D8, #27) | todo | | |
| P1-S04 | Write modes and column actions (D16, D19, #47, #128) | todo | | |
| P1-S05 | Tier-0 matcher (D25, D26, D11, #8, #9, #11, #12, #13, #115, #120, #121) | todo | | |
| P1-S06 | `std run` with tier 0 and mapping history (X1.1) | todo | | |
| P1-S07 | Invalid values and recovery suggestions (D10, #28, #121) | todo | | |
| P1-S08 | DDL scripts and own DDL (D14, D15, D19, #37, #117, #119, #126) | todo | | |
| P1-S09 | PostgreSQL chunked write-back (D14, D15, D18 basis, #31, #119) | todo | | |
| P1-S10 | Undo (X1.2) | todo | | |
| P1-S11 | In-place correction (D16, D17, #33, #35, #42–#45, #128) | todo | | |
| P1-S12 | ClickHouse map refresh (D14, #40, #117, #126) | todo | | |
| P1-S13 | Argilla adapter, hardening, XSS attack (#70, #80, #105) | todo | | |
| P1-S14 | 5% audit, Clopper-Pearson, pause and resume (D5, D29, #68, #69, #118, #127) | todo | | |
| P1-S15 | Phase-1 exit and read-only acceptance | todo | | |
| P3-S01 | Daily check job (D23, #52, #53) | todo | | |
| P3-S02 | Release diff (D23, #17) | todo | | |
| P3-S03 | Impact analysis (D23, #17) | todo | | |
| P3-S04 | Apply (X3.1) | todo | | |
| P3-S05 | Merges (D33, #18) | todo | | |
| P3-S06 | Splits (D33, #18) | todo | | |
| P3-S07 | Propagation (D18, #41) and point in time (D33, #19) | todo | | |
| P3-S08 | Nightly orphan check (D20a) | todo | | |
| P3-S09 | Backups and restore test (D20a, #122) | todo | | |
| P3-S10 | Phase-3 exit | todo | | |
| P0-S01 | Repository bootstrap, test harness, guards, CI | cloud-accepted, deferred | fec40ba | TEST fec40ba applied #152 (check_evidence reads FAIL verdicts of the latest round) and #158 (WIP REDTEAM prefix, progress.md). Lead re-ran `verify.sh --cloud --step P0-S01` on fec40ba: exit 0, 8 guards pass, 81 passed 0 skipped, kill_rate 1.0; lead checked `fail_verdicts`: none on round 12 or on a report naming FAIL in legend, prose and an older round; found on a FAIL cell and on a missing Result line. Red-team round 12: 29 PASS, 0 FAIL, 1 LIMIT, 1 DEFERRED (local). Deferred: T11 (`full_verify`, LOCAL_VERIFY.md). Rounds 1-11 in `evidence/P0-S01/redteam/rounds.md`; lead notes and guard limits in `cloud/HANDOFF_ARCHIVE.md` (#155) |
| P0-S02 | Docker services | cloud-accepted, deferred | 4bab5d7 | Follow-ups #172/#173: TEST ce852ed adds T08 (static compose check; lead read it: one assertion per setting, refdb `environment:` read with `--no-interpolate` because `env_file` merges into the interpolated output; TESTS_FAIL.md T08 shows each of 11 single-setting removals failing, naming it); IMPL 4bab5d7 adds the #173 comment. Lead re-ran `verify.sh --cloud --step P0-S02` on 4bab5d7: exit 0, 95 passed, 0 deferred, mutation gate "no modules". Owner-review cleared (questions 22-26 answered, #170-#174). Earlier: red team round 2 6 PASS, 0 FAIL. Deferred: T06 and the libpostal checks (`LOCAL_VERIFY.md`). Lead notes in `cloud/HANDOFF_ARCHIVE.md` |
| P0-S03 | Normalization and identifier quoting | blocked-owner (questions 27-30) | fd3bda7 | TEST fd3bda7: T01-T06 (T04 split into PostgreSQL and ClickHouse), all 7 xfail on the missing modules; `verify.sh --cloud --step P0-S03` (test writer): 95 passed, 7 xfailed, 0 errors, mutation gate fails as expected (no code). Lead read TESTS_FAIL.md and re-checked question 27 with Python `unicodedata` (second pass of `"\u0130\u0316"` reorders the marks). Questions 28-29 are plan-literal tests that cannot pass on the real databases (test writer confirmed on the pinned images; lead did not re-run). Implementation waits for the answers |
| P0-S04 | Migration runner and core schemas | cloud-accepted, owner-review (questions 31-36) | aa17dd4 | TEST 577da52; IMPL f935260..1d61e86. Lead re-ran `verify.sh --cloud --step P0-S04` on aa17dd4: exit 0, 126 passed, 7 xfailed (P0-S03 pending), 0 deferred, kill rate 0.94 (9 equivalent survivors, `SURVIVORS.md`). Lead SQL on a throwaway refdb after `std db migrate`: as superuser, UPDATE and DELETE on `work.decision_event` fail with "append-only … (design.md D35)", the row stays; a second `active` release of one authority fails on `authority_release_one_active`, a `superseded` one beside it is accepted. Lead read `db/migrate.py`. Red team (Sonnet): round 1 2 FAIL (RT-S04-12, RT-S04-13), fixed; round 2 2 PASS, 0 FAIL, 3 LIMIT, 6 OWNER, 1 DEFERRED (RT-DATA-03b: the other history tables come in later steps). Round 1 in `evidence/P0-S04/redteam/rounds.md`. Red-team scripts are kept as `.py.txt` (ruff lints `.py` files) |
| P0-S05 | Decision events, append-only rules, outbox | cloud-accepted, owner-review (question 37) | 2c6094f | TEST 69af48d, b5b53a5; IMPL ..4b7a9c1. Lead re-ran `verify.sh --cloud --step P0-S05` on f9fe3df: exit 0, 148 passed, 7 xfailed (P0-S03 pending), 0 deferred, kill rate 0.968 (3 survivors, `SURVIVORS.md`). Lead SQL on a throwaway refdb after `std db migrate`, as `std_app`: `record()` of `alias.add` (applies_to_ref) and `binding.suggest` (not) gives outbox counts 1 and 0; UPDATE and DELETE on `work.decision_event` are denied; `std events apply` with no handler for `alias.add` exits 1, `applied_at` stays NULL, `attempts` 1 then 2, `ref.applied_event` stays empty. Lead read `events.py` and the `std events apply` CLI branch. Red team (Opus): round 1 16 PASS, 2 FAIL (fixed), 1 OWNER; round 2 2 PASS, 0 FAIL, 1 OWNER (RT-S05-ORDER). Lead notes in `cloud/HANDOFF_ARCHIVE.md` |
| P0-S06 | Source registry, fetch, manifest, manual registration | cloud-accepted, owner-review (question 38) | acc06e7 | TEST ea765fc; IMPL 869f47d..4228ff2. Lead re-ran `verify.sh --cloud --step P0-S06` on acc06e7: exit 0, 240 passed, 7 xfailed (P0-S03 pending), 0 deferred, kill rate fetch.py 0.846, sources.py 1.0 (non-core, 0.75). Lead SQL on the refdb fixture after migrate: `ref.authority` holds exactly the 24 plan codes, ids 1-24, readable as `std_app`. Lead ran a real `std refdata fetch --source psl`: `sha256sum -c --strict` OK, MANIFEST `bytes` = file size; a second fetch "already present" exit 0; one corrupted byte → "different content" exit 1. Lead read `refdata/fetch.py`. Red team (Sonnet): round 1 3 FAIL (S06-01 version path traversal, S06-03 reserved names, S06-04 empty SHA256SUMS counted as present; lead reproduced S06-01 and S06-04), fixed; round 2 9 PASS, 0 FAIL, 3 LIMIT, 1 OWNER (question 38), 1 DEFERRED (ror, `LOCAL_VERIFY.md`). Round 1 in `evidence/P0-S06/redteam/rounds.md`; lead notes in `cloud/HANDOFF_ARCHIVE.md` |
| P0-S07 | Staging framework and classification loaders | blocked-owner (questions 39-50) | 8b61426 | TEST 337a946..8b61426: T01-T10, all 10 xfail on `std refdata load: not implemented in this version` (exit 2), after each test's own file oracle passed on the real file. `verify.sh --cloud --step P0-S07` (test writer, at 1654374): 240 passed, 17 xfailed, 0 failed, 0 deferred; exit 1 only from the mutation gate (`[tool.mutmut]` does not yet select T06/T07, the implementer's change). Lead read TESTS_FAIL.md and progress.md and accepts the failure reasons. Test writer's scratch plan-literal implementation: 8 of 10 pass; T04 fails on the plan's own "stop and ask" (ISCED-F codes `UNK`, `OTH`, `NSP`, `NRP`; lead re-checked with `xml.etree`: 230 codes, exactly these 4 outside the pattern) and T05 by the 25 `******` index rows. Lead re-checked the CIP `Action` counts (`Moved from` 149, `Moved to` 149, `Deleted` 12). Implementation waits for the answers |
| P0-S08 | ESCO and O*NET loaders | todo | | |
| P0-S09 | Organizations: GLEIF, ELF, ROR | todo | | |
| P0-S10 | GeoNames | todo | | |
| P0-S11 | CPE, linguist, ISO 639-3, PSL | todo | | |
| P0-S12 | Wikidata extract and vocabulary loader | todo | | |
| P0-S13 | Seeding: entities, attach, links, trust (#112–#115, #124, #125) | todo | | |
| P0-S14 | Merge suggestions | todo | | |
| P0-S15 | `public_api` views and `stdref_reader` (D20b) | todo | | |
| P0-S16 | Discovery and profiling (D2, D12, X0.2) | todo | | |
| P0-S17 | Phase-0 exit (X0.1–X0.3) and read-only acceptance | todo | | |

## Next action

waiting for the owner: P0-S07 is `blocked-owner` (questions 39-50, tests committed in 8b61426). Every remaining phase-0 step depends on P0-S07 (S08-S15, S17) or on P0-S03 (S16, `blocked-owner` on 27-30). After the answers: lead re-check of any changed tests (a `TEST` commit if the plan changes T04/T05), then the P0-S07 implementer (Sonnet); fetch `naics2022` into `STD_DATA_DIR` before verify (census.gov timed out once, worked on retry). The test writer's releases and `.env` (`STD_DATA_DIR`) are in this container's scratch dir only; a new session fetches them again.

Known guard limits (P0-S04 red team, LIMIT, #150): RT-PRIV-03 a superuser can bypass the append-only trigger with `session_replication_role=replica` or `DISABLE TRIGGER`; RT-S04-14 a migration file containing its own `COMMIT;` is left half applied; RT-S04-15 a NUL byte in a migration file cuts off the SQL the server sees while the whole-file hash is recorded. P0-S06 red team, LIMIT: `register-manual --move` moves a symlink in `--path` itself into the release; a newline in a file name (or a hostile GLEIF API answer) breaks `SHA256SUMS`; a hand-edited release folder (extra file, `SHA256SUMS` deleted or a directory) is not detected or ends in a traceback.

Usage (for #157): tick 18:10 UTC: lead plus 1 test writer (Opus: P0-S06, about 196k tokens) and 1 implementer (Sonnet: P0-S06). Tick 20:10 UTC: lead plus 1 red team (Sonnet: P0-S06 rounds 1-2, about 216k tokens), 1 implementer (Sonnet: P0-S06 fixes, about 86k tokens), 1 test writer (Opus: P0-S07, lost with the session after T01-T10 WIP). Tick 23:10 UTC: lead plus 1 test writer (Opus: P0-S07 continued from progress.md, about 187k tokens, 18 min). Left for the owner: the test writer pulled an unpinned `postgres:16.15-trixie` image by tag while prototyping (no test uses it); removing it needs a yes (B2). Empty folders `/abs/path`, `/abs` in an earlier cloud container (reclaimed). Graph use (#164): the lead used none this tick (read evidence files and the release files only); the agents record theirs in `evidence/<step>/progress.md`.

## Owner questions

All four from the P0-S03 test writer (details, evidence and the counts in `evidence/P0-S03/progress.md`, "Open questions"). Each needs a plan change (10-phase-0.md P0-S03, and for 27 also ground-truth-guide.md §3.5). Answer e.g. "27a 28a 29a 30a".

27. **`norm_value` is not idempotent (T01).** NFKC → casefold → whitespace → strip: `"\u0130\u0316"` gives `"i\u0307\u0316"`, a second pass gives `"i\u0316\u0307"` (lead re-checked). 2,037 of 300,000 sampled letter+mark strings fail; Hypothesis rarely finds one, so T01 would fail at random later. (a) add a final NFKC after casefold (as Unicode NFKC_Casefold) in `norm_value` and ground-truth-guide.md §3.5, and pin the example in T01; (b) restrict T01 to texts without combining marks (weaker test); (c) accept rare failures. **Recommended: (a).**
28. **PostgreSQL truncates names over 63 bytes (T04).** `pg_ident` = `sql.Identifier`, and `hostile_identifier()` yields `len64` and long `unicode` names; PostgreSQL cuts them with only a NOTICE, so the round trip fails. (a) `pg_ident` raises `IdentifierError` for a part over 63 bytes (the "no silent truncation" rule of #37), and T04 expects that error for those names and the round trip for the rest; (b) T04 draws only names of at most 63 bytes (weaker). **Recommended: (a).**
29. **ClickHouse limits table names to 210 escaped characters (T04).** Non-ASCII bytes escape to three characters, so a ~70-byte non-ASCII table name fails (Code 69); column names have no such limit. (a) `ch_ident` stays as specified; T04 keeps the hostile name for the column always and for the table only where it fits, and expects the ClickHouse error otherwise; (b) `ch_ident` itself checks the 210-character table-name limit (a new rule). **Recommended: (a).**
30. **ClickHouse reads backslash escapes inside backticks (RT-SQLI-01).** `` `x\\y` `` is stored as `x\y`, `\t` becomes a TAB, and a name ending in `\` escapes the closing backtick; `ch_ident` as specified only doubles backticks. (a) `ch_ident` also doubles backslashes; (b) `ch_ident` rejects backslashes. **Recommended: (a).**

31-36 come from the P0-S04 red team, verdict OWNER (PLAN). The implementation is correct in each case; the question is whether the plan or its tests should say more. Details are in `evidence/P0-S04/REDTEAM.md`. None blocks a step yet.

31. **RT-PRIV-02: `std_app` can INSERT and UPDATE `work.action_type` and `ref.entity_type`.** The plan's `GRANT SELECT, INSERT, UPDATE ON ALL TABLES` allows it, so the action foreign key does not protect against a buggy app. (a) accept, the app code is trusted; (b) add `REVOKE INSERT, UPDATE ON work.action_type, ref.entity_type FROM std_app` to the P0-S04 SQL and a line to T04 or T05. **Recommended: (a)** (red team). P0-S06 test writer: `std_app` also holds INSERT and UPDATE on `ref.authority`; with (b) that REVOKE should name it too. Lead note: (b) is one line and matches D35's spirit; your call.
32. **RT-S04-03: T03 catches a weakened advisory lock only by timing.** A missing lock was caught 6 of 6 times on this host, other weakenings 9-11 of 15. The lock itself was correct in 8-process runs. (a) accept; (b) add a deterministic T03 variant (hold the lock from a second session, or a `pg_sleep` migration plus a `pg_locks` check). **Recommended: (a).**
33. **RT-S04-10: T04 never checks TRUNCATE as `std_admin`.** Dropping the no-truncate trigger leaves every test green; RT-DATA-03 names it. Add "as `std_admin`, `TRUNCATE` also fails with 'append-only'" to T04? **Recommended: yes.**
34. **RT-S04-11: T06 never checks that non-active releases coexist with the active one.** An index without `WHERE status = 'active'` passes. Extend T06 with "a `staged` and a `superseded` release of the same authority can exist beside the active one"? **Recommended: yes.**
35. **RT-S04-16: `--target all` with an edited `stdwork` file applies pending `stdref` migrations before it aborts.** Each database stays consistent and a re-run finishes. (a) accept; (b) check every targeted database before applying any. **Recommended: (a).**
36. **RT-S04-17: the plan is silent on version gaps, out-of-order files and an applied file deleted from disk.** All three are accepted without a message (a duplicate number fails on the primary key). (a) accept for now, and set rules with the first real second migration (now P0-S06: `stdref/0002_authorities.sql`; P0-S05 added none); (b) add rules to 02 §5 and T02 now (no gaps, append only, applied files must exist). **Recommended: (a).**

37. **RT-S05-ORDER: two `std events apply` processes break "processing stops at the first failing event".** The plan prescribes `FOR UPDATE SKIP LOCKED` (T06), so a second process applies later events while an earlier one is locked or has failed (red team reproduced: 4 events after a failed one reached stdref). One process keeps the order. (a) accept: the order holds per process only, and handlers may depend on earlier events only through data they check; (b) one applier at a time: `std events apply` takes a stdwork advisory lock before its loop (T06 still holds; the T06 "Implementation" line changes); (c) keep SKIP LOCKED and stop when a lower `event_id` is still pending (more SQL, still racy). **Recommended: (b)** (red team; lead agrees: one lock, and P0-S13 handlers can then rely on order). Details: `evidence/P0-S05/REDTEAM.md`.

38. **S06-18: release folder names.** The registry uses authority codes as source codes, so releases land in `releases/isco08/`, `isic5`, `iscedf2013`, `gleif_elf`, `iso639_3`; the `dl` commands of reference-data-setup.md §4 write `isco`, `isic`, `iscedf`, `gleif-elf`, `iso639-3`. Files you already downloaded with the §4 commands would not be found. (a) keep the authority codes (the loader steps say `--source isco08`, `isic5`); you rename or re-register any folder you already have, and §4 gets a note; (b) the registry keeps the §4 folder names as source codes and maps them to authority codes (the loader steps' `--source` values change). **Recommended: (a)** (one name per source everywhere). Details: `evidence/P0-S06/REDTEAM.md` S06-18.

39-50 come from the P0-S07 test writer: where the real files contradict or leave open the plan (10-phase-0.md P0-S07). Full text, options and evidence: `evidence/P0-S07/progress.md`, "Open questions" (items 1-12 there are 39-50 here). The tests keep the plan's literal reading where one exists. Answer e.g. "39a 40a …".

39. **ISCO file layout (T01).** The CSV also holds ISCO-88/-68/-58 rows; T01 counts only `ISCO-08`. The file drops the leading zero of the armed-forces codes (`1` collides with major `1`); T01 restores it by level width (619 codes). (a) accept both; (b) other. **Recommended: (a).**
40. **CIP `Action` values (T03).** Real values: `No substantive changes`, `New`, `Moved from`, `Moved to`, `Deleted` (lead re-checked). `Moved to` rows are the live new codes, so the plan's "containing Moved → deprecated" deprecates 149 live codes. (a) only `Deleted` and `Moved from` → deprecated; (b) plan literal. **Recommended: (a).**
41. **ISCED-F codes `UNK`, `OTH`, `NSP`, `NRP` (T04, plan "stop and ask").** T04 fails on them by the plan's rule. Also "2 → 3 → 4 characters" means 2-4 digits after `F`. (a) exclude and flag them `aggregate_code`, T04's aggregate rule names them; (b) load them as parentless concepts and widen the T04 pattern; (c) other. **Recommended: (a)**; either way the plan or T04 changes (a `TEST` commit after your answer).
42. **NAICS `******` index rows (T05).** 25 of 20,398 index rows are cross-references ("… -- see type") with no concept. (a) documented exclusion, counted in `counts`; T05 expects 20,373; (b) plan literal (cannot pass). **Recommended: (a)** (T05 changes).
43. **naics2022 reachability.** Not release-gated (§5); census.gov timed out once, worked on retry. (a) the lead fetches it before verify; (b) add it to the release-gated class (plan change). **Recommended: (a).**
44. **Crosswalks whose other authority is not loaded** (NACE in `isic4`, `isic4_isic5` in `isic5`, `naics2017_isic4` in `naics2022`). Strict "unresolved > 0 rejects" would reject isic4 forever (nace2 is behind G-NACE). (a) rows against an authority with no active release are deferred and counted; unresolved = authority loaded but code missing (the tests assume this); (b) the crosswalk loads with the later of its two releases. **Recommended: (a).**
45. **NAICS 2017 → ISIC 4 rows with NAICS code `0`** ("Multiple NAICS industries") would be unresolved and reject naics2022 (T10). (a) documented exclusion; (b) reject. **Recommended: (a).**
46. **ISCED 2011 rules.** Codes like `ED3SW`, `ED34_44`, `NAP` do not fit length-derived parents; the plan names no name kinds. (a) flat levels (no parents), aggregates by the ISCED-F rule, kinds `isced_name`/`isced_code` added to the trust table; (b) other. **Recommended: (a)**, your choice of kinds.
47. **Kind check before P0-S13.** Validation checks kinds against the trust table P0-S13 builds. (a) P0-S07 uses the plan's trust table as a constant, P0-S13 turns it into the table; (b) skip until P0-S13. **Recommended: (a).**
48. **Release events (T10).** An event belongs to a release when `subject_kind = 'release'` and `subject_id` = release_id. (a) accept; (b) other key. **Recommended: (a).**
49. **NAICS parents and titles (no test).** Sectors `31-33`, `44-45`, `48-49` are ranges; titles in the Descriptions file end in a stray `T`. (a) parent = code minus one digit, 2-digit codes map to their range sector; titles from `2-6 digit_2022_Codes.xlsx`; (b) other. **Recommended: (a).**
50. **G-NACE.** No P0-S07 contract test names a NACE file, so nothing fails as release-gated and `loaders/nace.py` is not in `MUTATE.txt`. (a) accept; (b) add NACE tests (plan change). **Recommended: (a).**

Questions 22-26 were answered "22a 23a 24a 25a 26a" on 2026-10-25 (#170-#174). Questions 17-20 were answered "17a 18a 19a 20a" on 2026-10-25 (#165-#168); point 21 (missing local libpostal image) "21b", left to local verification (#169). Question 16 was answered "16 a" on 2026-10-25 (#152). Question 15 was answered "15 a" on 2026-10-24 (#151). The red-team verdict question was answered "a" on 2026-10-24 (#150). Questions 13-14 were answered "13 a′ 14 a" on 2026-10-24 (#148-#149); questions 10-12 "a" on 2026-10-24 (#145-#147); questions 1-9 earlier (#136-#144).

## Notifications

Append `[PHASE n DONE]`, `[BLOCKED]` and `[PHASES 0-3 COMPLETE]` entries here; the same tags go in the commit subjects. Entries up to `ACCEPT P0-S01` are in [HANDOFF_ARCHIVE.md](HANDOFF_ARCHIVE.md).

- 2026-10-25 [BLOCKED] waiting for the owner: P0-S07 tests committed (8b61426); P0-S07 `blocked-owner` on questions 39-50 (T04, T05 cannot pass as the plan reads); every other open phase-0 step depends on P0-S07 or P0-S03 (27-30).
- 2026-10-25 P0-S06 accepted (`cloud-accepted, owner-review`: question 38); next P0-S07.
- 2026-10-25 owner question 38 opened (P0-S06 release folder names; does not block the fixes).
- 2026-10-25 P0-S05 accepted (`cloud-accepted, owner-review`): owner question 37 opened (does not block yet); P0-S06 tests started.
- 2026-10-25 P0-S04 accepted (`cloud-accepted, owner-review`): owner questions 31-36 opened (none blocks); next P0-S05.
- 2026-10-25 owner questions 27-30 opened (P0-S03 blocked-owner); run continues with P0-S04.
- 2026-10-25 P0-S02 follow-ups done: T08 (#172) and the #173 compose comment; P0-S02 is `cloud-accepted, deferred` (owner-review cleared).
- 2026-10-25 owner answers #170-#174 merged; owner: "continue"; run continues with the P0-S02 follow-ups, then P0-S03 and P0-S04.
- 2026-10-25 waiting for the owner: usage checkpoint after `ACCEPT P0-S02` (#157).
- 2026-10-25 P0-S02 accepted (`cloud-accepted, deferred, owner-review`): Argilla starts in the cloud; owner questions 22-26 opened (none blocks).
- 2026-10-25 owner: "continue" after the usage checkpoint; run continues with P0-S02.
- 2026-10-25 owner answers #165-#169 merged into the branch; the usage checkpoint wait stays until the owner says to continue.
- 2026-10-25 waiting for the owner: usage checkpoint after P0-S02 (#157); P0-S02 tests committed (562b1a4), ACCEPT blocked on owner questions 18-19; question 20 open (does not block).
- 2026-10-25 P0-S01 accepted (`cloud-accepted, deferred`: T11 runs locally); owner question 17 opened (does not block).

## Final report

(written after phase 3)
