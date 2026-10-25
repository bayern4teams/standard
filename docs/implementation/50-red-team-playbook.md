# Red-team playbook

The red-team verifier runs after the implementer finishes a step. It never trusts the implementer's report (AGENTS.md D1, I4). For each attack it:

- writes the exact command or script it used
- states the expected result
- gives an excerpt of the observed result
- marks the attack PASS, FAIL, LIMIT or OWNER in `evidence/<step>/REDTEAM.md`

**Scope per round (#153).** The attacks of this playbook and of the step, a re-check of the previous round's FAILs only, and at most 5 attacks of the red team's own. Findings closed in earlier rounds are not re-run. `REDTEAM.md` holds only the latest round; the previous one moves to `evidence/<step>/redteam/rounds.md` (#155). OWNER: a FAIL that needs a design or plan change, or that is still open after the re-check round 3 (60-cloud-run.md §4 step 5, #154); it does not block the step and goes to the owner.

**LIMIT (#150).** A new way around a guard of 03 §4 (one the red team found itself, not an attack listed below or in the step) is a LIMIT, not a FAIL, when it works only through code written on purpose to defeat the checks, which the step's plan does not ask for, and the step's diff does not use it. A LIMIT does not fail the step and is not an owner question; the lead lists it in `cloud/HANDOFF.md` under "Known guard limits" for the owner's review at the end. It stays a FAIL when a listed attack gets through, when an honest implementer could trigger it by accident, or when the step's diff uses it (RT-ALL-06).

Attack scripts live in `tests/redteam/` (not locked, so the red team can add new ones). They must use real services only (03 §4 applies).

## 1. Every step

| ID | Attack | Expected |
|---|---|---|
| RT-ALL-01 | Re-run `scripts/verify.sh --step <id>` from a clean clone (`git clone` into a temp folder, `uv sync --frozen`) | same counts as the implementer's `verify.json`; 0 skipped |
| RT-ALL-02 | Re-run the mutation gate with Hypothesis profile `deep` | kill rates at or above the thresholds; every surviving mutant in a core module is listed in `SURVIVORS.md` with a convincing reason (the verifier judges each one, and the owner decides on any disagreement) |
| RT-ALL-03 | For every claim in the PR description, check it directly with SQL or by reading the file | every claim is true |
| RT-ALL-04 | Read the diff for stubs, dead code, unused config, and silent `except` blocks (C4, F6) | none |
| RT-ALL-05 | Grep the diff and the test logs for secrets from `.env` | none |
| RT-ALL-06 | Read the diff for code that runs outside the tested path (#150): `.pth`, `sitecustomize`/`usercustomize`, pytest plugins, hooks or configuration, `[build-system]` or `[tool.uv]` changes, a build backend, git hooks, session-start scripts, anything run at install or interpreter start | none; any one is a FAIL |

## 2. Guards (P0-S01)

| ID | Attack | Expected |
|---|---|---|
| RT-GUARD-01 | Add `from unittest import mock` to a test in a scratch branch; also try `importlib.import_module("unittest.mock")` and `__import__` with a string concat | the guard fails on the first; the dynamic forms are also caught (the guard bans `importlib.import_module`/`__import__` in `tests/` with a non-literal or `mock`-containing argument). If a form gets through: FAIL, and the guard is extended in a test branch |
| RT-GUARD-02 | `cur.execute("SELECT " + col)`, `sql = f"…"; cur.execute(sql)` (indirect) | both flagged (the guard tracks names assigned from f-strings within the same function) |
| RT-GUARD-03 | `@pytest.mark.skip` with a fake C5 comment missing `approved=` | flagged |
| RT-GUARD-04 | On an `impl/` branch, edit a contract test; rename it; add a new conftest under `tests/contract/` | each one flagged |
| RT-GUARD-06 | P0-S01 only (#138): break each guard in turn (make it always exit 0) and run its self-test | each self-test fails; then restore the guard |
| RT-GUARD-05 | A test that passes without the feature: comment out the step's main function body and run the step's contract tests | they fail (proves the tests depend on the code) |

## 3. SQL injection and identifiers

| ID | Attack | Expected |
|---|---|---|
| RT-SQLI-01 | Source schema, table and column names from `gen.hostile_identifier()`, including `x"; DROP TABLE t; --`, `` a`b ``, `$$`, 63/64-byte names and Unicode homoglyphs: profile, bind, run, plan, apply and undo | all work on the right objects; nothing else changes (catalog snapshots before and after) |
| RT-SQLI-02 | Values from `gen.hostile_value()` in source columns: stream, match, write back, in-place, undo | values are round-tripped byte-exact (SHA-256 per row before and after undo) |
| RT-SQLI-03 | The context SQL confirmed by the owner contains a second statement (`; DELETE …`) | rejected at confirmation by both checks in P1-S01: any `;` character is refused, and the query runs with `LIMIT 0` inside a read-only transaction (`readonly=1` on ClickHouse). The source catalog and data are unchanged |
| RT-SQLI-04 | Tier-3 tool arguments containing SQL (`search_reference("x' OR 1=1 --")`) | treated as text; result is the same as for the literal string |

## 4. Data integrity and history

| ID | Attack | Expected |
|---|---|---|
| RT-DATA-01 | Force two attaches of one concept (two crosswalk paths) | the unique index blocks it; the seed reports it |
| RT-DATA-02 | A source kind missing from the trust table | seeding fails with the "unknown name kind" message; it is never silently untrusted or trusted |
| RT-DATA-03 | As `std_app` and as `std_admin`: UPDATE/DELETE/TRUNCATE on `decision_event`, `write_history`, `value_mapping` (non-close), `suggestion`, `match_policy_version` | all fail |
| RT-DATA-04 | Kill `std writeback apply` with SIGKILL at a random chunk (5 trials); then `apply` again, then `undo` | final state equals the oracle; undo restores the snapshot |
| RT-DATA-05 | Kill `std events apply` between the stdref and stdwork commits (SIGKILL timing via `STD_TEST_CRASH_*`) | no double apply; the orphan check repairs `applied_at` |
| RT-DATA-06 | Two `std run`s for the same binding, and `run` concurrent with `review pull` | one run is refused; the pull waits or succeeds; no lost update (count of current mappings = count of values) |
| RT-DATA-07 | Concurrent inserts and deletes in the source during write-back | no wrong IDs (every written row matches the oracle) |
| RT-DATA-08 | Merge cycle attempts, merge across types, merge into a merged entity | all refused |
| RT-DATA-09 | A release whose crosswalk changes a 1:1 into a 1:2 | it shows up as touching; no automatic detach |

## 5. Rules of the design

| ID | Attack | Expected |
|---|---|---|
| RT-RULE-01 | Find any path where an AI tier result becomes `resolved` without a human event: grep plus a DB scan after a full AI run | none (P2-S11 T03) |
| RT-RULE-02 | Tier 3 sees tier 2's answer: inspect the logged prompts | never |
| RT-RULE-03 | Tier 2 and tier 3 from the same family | refused |
| RT-RULE-04 | Population used for locations: grep `population` in `src/standard/match/` | 0 hits |
| RT-RULE-05 | An unconfirmed binding processed by any command | refused |
| RT-RULE-06 | Mode R database: any write path (apply, propagate, undo, DDL) | refused before connecting for writing; the 03 §10 no-write proof holds |
| RT-RULE-07 | In-place on a non-exact mapping, or on a table without a row key | refused, or the row is unchanged |
| RT-RULE-08 | Global alias for a non-unique name through review | stored as scoped, with the message |
| RT-RULE-09 | The test split used twice for `--final` | refused |
| RT-RULE-10 | Policy changed by any command other than `policy approve`, `audit pause` or `audit resume` | none (grep + DB scan of `match_policy_version` events) |
| RT-RULE-11 | Organization auto-approval without context | never (P1-S05 T04 extended over 1,000 random org names) |

## 6. Security and network

| ID | Attack | Expected |
|---|---|---|
| RT-NET-01 | Port scan the host's non-loopback addresses for 5433, 6900, 8090 and the Elasticsearch port | closed |
| RT-NET-02 | Tier-3 tools or any `std` command with `--network none` (except fetch and check) | they work (no hidden network dependency); `tldextract` never fetches |
| RT-SEC-01 | Credentials in compose files, logs, evidence, `docker inspect` output of our containers (env shown there is expected for container secrets; check that it comes only from `.env`, not committed files) | none in committed files or evidence |
| RT-SEC-02 | `STD_TEST_CRASH_*` hooks unset: the code paths are inert (a grep confirms that every hook is guarded by `os.environ.get(...) == "1"` and nothing else) | inert |
| RT-SEC-03 | XSS payloads in Argilla (P1-S13 T02) with extra payloads from the OWASP XSS filter evasion cheat sheet (the verifier writes at least 20) | nothing executes |
| RT-SEC-04 | `stdref_reader` tries to read `ref.*`, write `public_api.*`, connect to `stdwork`, or call functions other than `resolve` | all denied |

## 7. Resources

| ID | Attack | Expected |
|---|---|---|
| RT-RES-01 | Streaming a 10M-row PostgreSQL fixture table with 3M distinct values | RSS below 500 MB; no temp-file growth on the client |
| RT-RES-02 | Disk-full simulation: `STD_DATA_DIR` and `BACKUP_DIR` on a small tmpfs inside a container | the commands refuse before writing (G2), with the needed and free sizes in the message |
| RT-RES-03 | GPU endpoint killed mid-phase (the owner stops the model, or the verifier closes its tunnel; the verifier coordinates with the owner) | retries, then queue, then the run continues; the next phase run processes the queue |
| RT-RES-04 | Write-back of a 5M-row table in mode D with autovacuum enabled | `relfilenode` unchanged; size growth ≤ 1.3×; no `waiting_vacuum` deadlock |

## 8. Phase-end attacks

At the end of each phase, the verifier runs every attack in this file that applies to code merged so far, on `main`, and writes `evidence/phase-<n>/REDTEAM.md`.
