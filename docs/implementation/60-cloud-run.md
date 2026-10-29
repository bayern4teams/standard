# Cloud run: phases 0–3, unattended, finished locally

Status: v1.0, 2026-10-20. Decisions: #131 (cloud plus local), #132 (one work branch), #133 (Argilla memory lock), #134 (building on deferred checks), #135 (CI trigger), #149 (session tooling locked), #150 (guard limits), #153–#160 (cost limits).

**Since 2026-10-29 the run is local (#244):** [local/GUIDE.md](local/GUIDE.md) §1 lists what differs; the run rules here (§2–§4, §6, §7) still hold, §5 and the routine do not. The cloud launch and tick files are archived in [../archive/cloud-run/](../archive/cloud-run/LAUNCH.md).

This file changes **how** the plans are run when an hourly cloud routine does the work. It changes nothing about **what** is built. Everything in 00–50 still holds, except the points listed in §2. Live state is in [cloud/HANDOFF.md](cloud/HANDOFF.md); what only the owner can check is in [cloud/LOCAL_VERIFY.md](cloud/LOCAL_VERIFY.md); the owner's launch steps were in [cloud/LAUNCH.md](../archive/cloud-run/LAUNCH.md) (archived).

## 1. What the cloud proved (probe of 2026-10-20)

The probe report is on branch `probe/cloud-check-2026-10-20` (`probe/REPORT.md`).

| Works | Does not work |
|---|---|
| Docker 29.9.1 (the daemon must be started by `scripts/cloud_setup.sh`; Docker Hub images through `mirror.gcr.io`, else Docker Hub with the owner's login, #243), all pinned images, testcontainers with Ryuk, Python 3.13.16 (system), mutmut, Playwright Chromium, graph tools, `git push`, `gh` | Argilla's Elasticsearch (memory-lock limit, fixed by #133, unproven), GitHub-hosted downloads outside this repo (ROR), the Eurostat API (timed out), the plugin marketplace (skills are vendored), GPU (never called, #131) |

Machine: 4 CPUs, 15 GB RAM, about 29 GB free disk. The cloud can run out of disk on a full reference load. `scripts/cloud_setup.sh` prints free disk, and the fixture rule of 03 §3 (3× the release size) still applies.

## 2. What differs from 00-README in a cloud run

| 00-README | Cloud run |
|---|---|
| Two branches per step, `test/<step>` and `impl/<step>` (#111) | One branch, `impl/phases-0-3`. Each step is a series of commits with fixed subject prefixes (§4). #132 |
| The owner merges each test branch (stage 3) and each impl branch (stage 8) | The lead checks the test failures (stage 3) and accepts the step (stage 8). The owner reviews the whole branch at the end and merges it after local verification |
| `check_contract_untouched.sh` compares an `impl/*` branch with `origin/main` | It runs with `--cloud <base>` and checks every commit since `<base>` by its prefix (§4) |
| `verify.sh --no-gpu` only in CI | `verify.sh --cloud` in the cloud (§5). `verify.json` records it |
| A step starts only when its dependencies are merged | A step starts when its dependencies are **cloud-accepted** (§6). #134 |
| CI container tests on every push | On pull requests, pushes to `main`, and `workflow_dispatch` (the lead starts them at phase ends). #135 |
| Owner questions are asked in chat | Written under "Owner questions" in `cloud/HANDOFF.md`; the lead then continues with a step that does not depend on the answer |

## 3. Roles

| Role | Agent | Model | Rules |
|---|---|---|---|
| **Lead** | the routine's session | Opus 5.5, medium (#156) | runs `cloud/SUPERVISOR.md` (archived, #250); picks the next step; briefs agents; checks every result itself (I4); writes `cloud/HANDOFF.md` and `cloud/LOCAL_VERIFY.md`; makes `LEAD` and `ACCEPT` commits. Never writes contract tests. Writes implementation code only when it takes a step over (§4, step 5) |
| **Test writer** | `.claude/agents/std-test-writer.md` | Opus | 00-README role "test writer"; makes the `TEST` commits |
| **Implementer** | `.claude/agents/std-implementer.md` | Sonnet | 00-README role "implementer"; makes the `IMPL` commits |
| **Red team** | `.claude/agents/std-red-team.md` | Opus for the risk steps P0-S05, P0-S15, P1-S04, P1-S09, P1-S10, P1-S11, P1-S12, P1-S13, P3-S04, P3-S05, P3-S06, P3-S07 (writes to the owner's databases, permissions, releases, the XSS check); Sonnet for every other step (#160) | 00-README role "red-team verifier"; writes `REDTEAM.md`, never code. A Sonnet round runs the playbook and step attacks and the re-check of the previous round's FAILs, without attacks of its own (#160) |

The lead passes `model` explicitly when it starts an agent, the red team's by the list above.

**Reading list (#159).** `AGENTS.md` is read only when its rules are not already in the session's context: the lead's session loads it through `CLAUDE.md`, so the lead never reads it again; an agent reads it only if it does not see its rules (for example A1 "Never guess") in its context (#161). Every role reads its agent file and the step's section of its phase file (`## <step>: …` up to the next `## `), plus every plan section the step's text cites (for example "02 §4"). Beyond that only:

| Role | Reads in full | Reads only these sections |
|---|---|---|
| Lead | this file, `cloud/HANDOFF.md` | 00-README: Workflow, Definition of done, Forbidden; 03: §2, §4, §8, §11; the phase file's Step overview |
| Test writer | 03-test-strategy.md | 00-README: Roles, Forbidden; this file: §4 |
| Implementer | — | 00-README: Definition of done, Forbidden; 02: §1, §2, §6; this file: §4 |
| Red team | 50-red-team-playbook.md | 03: §1, §4, §8; this file: §4, §5 |

Command output (#159): pytest, `verify.sh` and `mutation_gate.py` write their output to a log file outside the repository; a role reads the summary (the last 30 lines) and the failure blocks, and opens more of the log only for a failure it is working on. Raw excerpts for evidence files are copied from the log.

Saving progress (#158): every agent commits and pushes a `WIP` commit after each finished unit of work (a test file, a fix, a few attacks) and keeps its own section in `evidence/<step>/progress.md` (done, next, open questions, and whether it found code through the graphs, #164). An agent lost with its session is replaced by a fresh one that the lead tells to continue from `progress.md` and the last `WIP` commit, not to start over. When the lead's rate limit reaches the warning band, it starts no new agent and no long run: it commits, refreshes `cloud/HANDOFF.md`, clears the Lock, pushes and exits. At most 2 agents run at a time (I3). One agent never takes two roles on the same step (00-README). A role is a fresh agent per step; the lead may continue the same implementer with `SendMessage` for corrections, and continues the same red-team agent with `SendMessage` for rounds 2 and 3 of a step (#162). After a session break the agent is gone: a fresh one continues from `progress.md` (#158).

## 4. One step, as commits (#132)

Every commit subject starts with one of these prefixes. Every commit body has a `Docs:` line (J13). `<base>` for the guards is `git merge-base origin/main HEAD`: the `main` commit the work branch started from.

| Prefix | Made by | May change | Must not change |
|---|---|---|---|
| `TEST <step>:` | test writer | `tests/**`, `tests/pending.txt` (adds its own line only), `evidence/<step>/TESTS_FAIL.md`, `evidence/<step>/progress.md` (#158); in P0-S01 also `scripts/guards/`, `scripts/verify.sh`, `scripts/mutation_gate.py`, `.github/workflows/tests.yml` | `src/**` |
| `IMPL <step>:` | implementer (or the lead after a takeover) | everything not in the right column, for example `src/**`, `sql/**`, `docker/**`, `tests/unit/**`, the J13 docs; deleting exactly its own line from `tests/pending.txt` | every path that 03 §4 locks for `impl/*`, `.claude/**`, `.mcp.json`, `scripts/cloud_setup.sh`, `.githooks/**`, `scripts/refresh_graphs.py`, `scripts/check_docs.sh`, `scripts/check_docs_line.sh` (#149), `docs/implementation/cloud/**` |
| `WIP TEST <step>:` / `WIP IMPL <step>:` / `WIP REDTEAM <step>:` (#158) | as above | as `TEST` / `IMPL` / `REDTEAM` | as `TEST` / `IMPL` / `REDTEAM` |
| `REDTEAM <step>:` | red team | only `evidence/<step>/REDTEAM.md`, `evidence/<step>/redteam/**` (its raw outputs and `rounds.md`) and `evidence/<step>/progress.md` (#155, #158, #165) | everything else |
| `LEAD:` / `ACCEPT <step>:` | lead | `docs/implementation/cloud/**`, `evidence/<step>/**` | everything else |

No commit on the work branch may change `docs/implementation/*.md` (the plans), `docs/design.md`, `docs/decision-log.md` or `AGENTS.md`. A needed change there is an owner question.

The steps:

1. **Check.** The lead confirms that every dependency is `cloud-accepted` or `cloud-accepted, deferred` (§6) and reads the step's gate column.
2. **Tests.** The test writer writes the step's contract tests exactly as the phase file specifies. It adds the step to `tests/pending.txt`, runs `scripts/verify.sh --cloud --step <step>` (for P0-S01, `uv run pytest tests/contract/p0_s01`), and writes `evidence/<step>/TESTS_FAIL.md`: one row per test with the failure reason (L3). Commit `TEST <step>:`.
3. **Lead check of the tests.** The lead reads the tests and `TESTS_FAIL.md`. It rejects a test that fails for a typo, an import or a fixture error, or whose assertion is weaker than the phase file (L1, L3). Rejected tests go back to the test writer.
4. **Implementation.** The implementer implements until the tests pass. While working it runs only the step's own tests and unit tests; it runs the full `verify.sh --cloud --step <step>` with the mutation gate once, at the end (#163). The last commit removes the step from `tests/pending.txt`. Then `scripts/verify.sh --cloud --step <step>` writes `evidence/<step>/verify.json`.
5. **Red team.** A red-team agent runs, per round (#153): the attacks the step and 50-red-team-playbook.md name, a re-check of the previous round's FAILs only (earlier closed findings are not re-run), and at most 5 attacks of its own. It writes `evidence/<step>/REDTEAM.md`. A LIMIT (a new route around a guard that needs deliberately hostile code the step's diff does not use, 50-red-team-playbook.md, #150) does not fail the step: the lead lists it under "Known guard limits" in `cloud/HANDOFF.md`. Rounds (#154):
   - Round 1: a FAIL goes back to the implementer.
   - Round 2: a FAIL is fixed once by the lead, taking the step over as implementer.
   - Round 3 is a re-check only: the red team re-runs the round-2 FAILs, nothing else. A FAIL still open after it, and in any round a FAIL that needs a design or plan change, gets the verdict OWNER: the lead writes it under "Owner questions", all of the step's open items in one batch, and the step becomes `cloud-accepted, owner-review` (§6). There is no round 4.
6. **Accept.** The lead re-runs `verify.sh --cloud --step <step>` itself, reads the diff, checks two claims of the step with its own SQL, and commits `ACCEPT <step>:` with the new `cloud/HANDOFF.md` row and the `cloud/LOCAL_VERIFY.md` entry for every deferred test (§5). In the same commit it trims the files every session reads (#155): older rounds move out of `REDTEAM.md` into `evidence/<step>/redteam/rounds.md` (from P0-S02 on the red team writes only the latest round into `REDTEAM.md` and moves the previous one there itself), and the step's lead notes, its "Known guard limits" and any other text about the step that is no longer needed for the next step move from `cloud/HANDOFF.md` to `cloud/HANDOFF_ARCHIVE.md`. The lead never reads the archive in a normal tick; the owner reviews it at the end.

## 5. What the cloud defers to the owner (#131)

`scripts/verify.sh --cloud` is `verify.sh` with:

- `-m "not gpu and not libpostal and not acceptance and not full_verify"` (#139). Also `and not review and not review_browser` while `cloud/HANDOFF.md` says `Argilla in cloud: no` (set by the lead after P0-S02, #133).
- After pytest, `scripts/guards/check_cloud_deferred.py` reads pytest's JUnit XML. It **passes** only if every failed test belongs to a row of the table below and **fails** on any other failure, naming it. It writes the deferred tests into `verify.json` under `deferred`.

| Class | A failure is deferred only if | Local proof |
|---|---|---|
| Release gated | its message contains `release <source>/<version> missing` (the locked fixture's message, 03 §9) and `<source>` is `esco`, `nace2`, `nace21`, `ror` or `wikidata` | the owner downloads the release (90-owner-actions §1–2) and runs `verify.sh` |
| Owner gate | its test ID is one of: P0-S12-T05, P0-S12-T06, P0-S12-T07 (G-VOCAB); P0-S17-T01 (open gates), P0-S17-T04 (G-SRC); every test of P2-S09, P2-S10 and P2-S11 (G-GT) | the gate's owner action, then `verify.sh` |

Deselected by marker (not run at all, so nothing can fail): `gpu` (#131: the cloud never calls the GPU), `libpostal` (the image is local only, #104), `acceptance` (the owner's databases), `full_verify` (tests that run the full local `verify.sh`), and Argilla while it does not start in the cloud.

The table is part of this plan. The lead never extends it; a failure outside it is a defect to fix or an owner question.

## 6. Building on deferred checks (#134)

| Step state | Meaning |
|---|---|
| `todo`, `in-progress` | |
| `cloud-accepted` | §4 done; nothing deferred |
| `cloud-accepted, deferred` | §4 done; some tests deferred by §5; listed in `cloud/LOCAL_VERIFY.md` |
| `cloud-accepted, owner-review` | §4 done except red-team items with the verdict OWNER (§4 step 5, #154); they wait under "Owner questions"; may be combined with `deferred` |
| `blocked-owner` | waits for an owner answer or action; steps that depend on it wait too |

A step may start when all its dependencies are in one of the `cloud-accepted` states. A phase hands over to the next when every step is `cloud-accepted` (with or without deferrals). A phase-exit step whose only failures are deferred counts as `cloud-accepted, deferred`.

The risk the owner accepted: if a deferred check fails locally, or an OWNER item is answered with a change, steps built on it may need rework (#134, #154). `cloud/LOCAL_VERIFY.md` lists the deferred checks in dependency order, so the owner checks the earliest first.

## 7. Phase end

1. `scripts/verify.sh --cloud` (full suite) passes.
2. The lead starts CI: `gh workflow run tests.yml --ref impl/phases-0-3`. It waits for the run and for the docs and rule checks on the pushed head. All must be green.
3. `/ponytail-review` on the phase diff; the lead fixes or records each finding.
4. `[PHASE n DONE]` commit and an entry under Notifications.

After phase 3: `/ponytail-audit`, `/ponytail-debt` and `/ponytail-gain`; the final report in `cloud/HANDOFF.md`; `[PHASES 0-3 COMPLETE]`. **Never merge.**

## 8. Limits of a cloud run (stated, not hidden)

- Deferred checks (§5) have code and tests, but nothing proves them until the owner runs them locally.
- The owner reviews the test commits after the fact, not before the implementation (#132). `TESTS_FAIL.md` and the guard in §4 are the replacement checks.
- A full run of 53 steps takes many hourly sessions. How many fit in one night was not measured.
