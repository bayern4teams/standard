# Implementation plans: how to use them

Status: v1.0, 2026-10-20. Binding decisions: [design.md](../design.md) D1–D35 and [decision-log.md](../decision-log.md) #1–#265.

These plans tell implementing agents **exactly** what to build, in which order, and how to prove it works.

- They contain **no open architecture choices.** If a plan step seems to need one, the agent stops and asks the owner (AGENTS.md A1). It never picks.
- The plans name every table, column, command, file and test.
- Where a fact could not be verified while planning, the plan contains a **spike step** with a pass/fail test and a "stop and ask" rule. The plan never assumes the answer.

## Files

| # | File | Content |
|---|---|---|
| 00 | this file | roles, workflow per step, definition of done, forbidden actions |
| 02 | [02-stack-and-layout.md](02-stack-and-layout.md) | pinned versions, images, repository layout, config keys, CLI, migrations, coding rules |
| 03 | [03-test-strategy.md](03-test-strategy.md) | test system that cannot be gamed: contract tests, locks, guards, mutation gate, evidence |
| 04 | [04-traceability.md](04-traceability.md) | every decision and exit criterion → step → test |
| 10 | [10-phase-0.md](10-phase-0.md) | foundations: services, schemas, events, reference loaders, seeding, public views, profiling |
| 20 | [20-phase-1.md](20-phase-1.md) | tier 0, column detection, observed values, write-back (PG + CH), history, audit, review adapter |
| 30 | [30-phase-2.md](30-phase-2.md) | model client, tiers 1–3, review queue, alias growth, benchmark, policy approval |
| 40 | [40-phase-3.md](40-phase-3.md) | release diff and impact, merges and splits, propagation, point-in-time, orphans, backups |
| 50 | [50-red-team-playbook.md](50-red-team-playbook.md) | attacks the verifier runs on every step and phase |
| 60 | [60-cloud-run.md](60-cloud-run.md) | how an hourly cloud routine runs these plans, and what it defers to local checks; run files in [cloud/](cloud/HANDOFF.md) |
| 90 | [90-owner-actions.md](90-owner-actions.md) | everything only the owner does, in order |

Read in this order: 00 → 02 → 03 → the phase file of your step → 50 → 04 (to check coverage).

## Roles

| Role | Model tier (AGENTS.md I2) | Does | Never does |
|---|---|---|---|
| **Owner** | human | merges, approves test contracts, approves policies, starts GPU models, fills `.env` files, runs owner-only commands (`90-owner-actions.md`) | — |
| **Test writer** | strongest (Opus) | writes the contract tests of one step exactly as specified, on branch `test/<step-id>` | writes implementation code; weakens a specified assertion |
| **Implementer** | mid (Sonnet) | writes the code of one step on branch `impl/<step-id>` until the locked tests pass | edits anything under `tests/contract/`, `tests/pending.txt` (except removing its own step id), `tests/conftest.py`, `scripts/guards/`, `.github/` |
| **Red-team verifier** | strongest (Opus) | after the implementer is done, attacks the step (`50-red-team-playbook.md`), re-runs everything itself, checks claims with SQL, writes `evidence/<step-id>/REDTEAM.md` | fixes code (it reports; the implementer fixes) |

One agent may not take two roles on the same step. The owner sees role and agent in each PR description.

## Workflow per step (decision #111)

A cloud run replaces stages 1–3 and 8 with the commit protocol of [60-cloud-run.md](60-cloud-run.md) §4 (#132). Since 2026-10-29 the run is local, one role per session, by [local/GUIDE.md](local/GUIDE.md) (#244).

Every step has an ID such as `P0-S04`. It always goes through the same nine stages.

1. **Test branch.** The test writer creates `test/P0-S04` from `main` and adds:
   - `tests/contract/p0_s04/test_*.py`, implementing every test listed in the step's "Contract tests" table, with the same test IDs as function names (`test_P0_S04_T01_...`)
   - the line `P0-S04` in `tests/pending.txt`
2. **The tests must fail.** `scripts/verify.sh --step P0-S04` must report every listed test as *failed for the expected reason*. The expected reason is a missing module, command or table, never a syntax error or a fixture error. The conftest turns failures of pending steps into strict expected failures, so `main` stays green ([03-test-strategy.md](03-test-strategy.md) §2). The test writer pastes the failure list into the PR.
3. **The owner reviews and merges** `test/P0-S04`. The tests are now locked on `main`.
4. **Implementation branch.** The implementer creates `impl/P0-S04` from `main` and implements the step:
   - The last commit removes `P0-S04` from `tests/pending.txt`. That is the only allowed change under `tests/` outside `tests/unit/` and `tests/property/`. The implementer may add its own extra tests there.
   - The CI guard `scripts/guards/check_contract_untouched.sh` fails if the branch changes anything else under `tests/contract/`, `tests/conftest.py`, `tests/pending.txt` or `scripts/guards/`.
5. **Local proof.** `scripts/verify.sh --step P0-S04` runs:
   - the guards
   - the full contract suite of all merged steps (regressions)
   - the step's mutation gate
   - lint and types

   It writes `evidence/P0-S04/verify.json` and the raw logs.
6. **Red team.** The verifier runs the attacks listed in the step and in `50-red-team-playbook.md` and writes `evidence/P0-S04/REDTEAM.md`, marking each attack PASS or FAIL with a raw output excerpt:
   - Any FAIL goes back to the implementer at stage 4.
   - A FAIL that the plan cannot fix without a design change stops the work, and the owner is asked.
7. **PR.** The PR description contains:
   - the step ID
   - the roles
   - `verify.json` totals
   - mutation scores
   - the red-team summary
   - the J13 `Docs:` line
   - every exception (C5) with its reason
8. **The owner merges** with "merge it". Agents never merge (AGENTS.md B1).
9. **Record.** If the step required any owner decision, it is appended to `docs/decision-log.md` in the same PR.

Steps of the same phase that do not depend on each other may run in parallel, at most 2 agents at a time (I3). Each step lists its dependencies.

## Definition of done (every step)

A step is done only when **all** of these hold:

1. Every contract test of the step passes on `impl/<step>` against real containers. No test is skipped or marked xfail.
2. All contract tests of earlier merged steps still pass.
3. Mutation gate: kill rate ≥ 90% on core modules and ≥ 75% elsewhere (decision #106, [03-test-strategy.md](03-test-strategy.md) §6).
4. Guards pass:
   - no mock libraries
   - contract files untouched
   - no `TODO`/`FIXME` (C4)
   - no unexplained skips
   - no secrets in the diff
5. `ruff check`, `ruff format --check` and `mypy --strict src/` are clean.
6. The red-team report lists every required attack as PASS.
7. Evidence is complete: `evidence/<step>/` holds `verify.json`, the SQL outputs named in the step, and `REDTEAM.md`. Evidence files are committed. They contain counts and hashes, never dataset values (B6) and never credentials.
8. Docs are updated per AGENTS.md J13, and the PR's `Docs:` line says which ones.

"Done" without these is a guess (AGENTS.md D4).

## Forbidden in every step

| Forbidden | Why |
|---|---|
| Changing a decision in design.md or decision-log.md | the owner decides; ask instead |
| `unittest.mock`, `pytest-mock`, `responses`, `respx`, `vcrpy`, `freezegun`, monkeypatching DB or HTTP functions, or fake servers | tests must prove the real system works (#100) |
| Writing to any database outside the test containers, except the owner's real databases in **R mode, read-only**, during acceptance steps | #101 |
| Committing `.env`, credentials, dataset rows, downloaded files or ground-truth labels | B6 |
| Downloading a model, or starting or stopping anything on the GPU host | #87, #107 |
| Rebuilding, retagging or deleting `normalization-libpostal:latest` | #104 |
| Network access from tier 3 tools | #60 |
| Auto-approval by any AI tier | D26, #59 |
| Deleting rows from `decision_event`, `write_history` or any `*_history` table | D35, #92 |
| Guessing a value the plan does not give | AGENTS.md A1 |

## Step ID scheme

- Steps: `P<phase>-S<nn>`, e.g. `P1-S07`.
- Tests: `P1-S07-T03`.
- Red-team attacks: `RT-<surface>-<nn>`, defined in [50-red-team-playbook.md](50-red-team-playbook.md).
- Evidence folder: `evidence/P1-S07/`.

## Owner gates

A step marked **GATE** cannot start until the owner action it names is done ([90-owner-actions.md](90-owner-actions.md)). Examples:

- the ESCO download
- the input-DB `.env`
- the GPU models running
- ground truth exported
- the seniority and function list approved

The agent checks the gate first. If the gate is closed, it stops and tells the owner which action is missing. It never works around a gate.
