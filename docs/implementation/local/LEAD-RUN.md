# Lead run: one Opus lead, role subagents, limit-aware

Status: v1.0, 2026-11-03. Decisions #266–#269. This file replaces the "one role per session" part of [GUIDE.md](GUIDE.md) §5. Everything else in GUIDE.md, the plans (00–50), `AGENTS.md` and [60-cloud-run.md](../60-cloud-run.md) still hold. All work and all commits stay on `impl/phases-0-3`; `main` is never changed (B1).

## 1. Who does what

| Who | Model | Does | Never |
|---|---|---|---|
| Lead (this session) | Opus 5.5 | Orders steps, checks dependencies, checks the test commit, decides rounds, accepts, keeps `cloud/HANDOFF.md` current, watches the limits | Writes tests or implementation code, except the red-team round-2 takeover (60 §4 step 5) |
| `std-test-writer` | Opus (role card) | TEST commit of one step | Implementation code |
| `std-implementer` | Sonnet (role card) | IMPL commits of one step | Edits locked tests or guards |
| `std-red-team` | Opus for P0-S05, P0-S15, P1-S04, P1-S09 to P1-S13, P3-S04 to P3-S07; Sonnet for every other step (60 §3, #160); the lead passes `model` on the call | Attacks one step, writes `REDTEAM.md` | Fixes code |
| Haiku (`Agent`, `model: haiku`) | Haiku 5.5 | Reads a long log or file and returns the answer in at most 10 lines | Decides pass or fail (I4: the lead rechecks anything that decides it) |

Models: as in the table (60 §3, #160). The lead may use a cheaper model than the table only after the owner approved it in the decision log.

Start agents one at a time (#265, I3). Every brief names: the step, the branch, "GUIDE.md §4 command, no `--cloud`", the log folder `~/std-logs/`, "commit `WIP` often (#158)", and "reply in at most 10 lines". The lead pushes; agents do not.

## 2. One step

1. **Lead:** dependencies of the step (60 §4 step 1). Read only that step's rows in HANDOFF and its section of the plan (§4 below).
2. **Test writer** → TEST commit. Lead reads `TESTS_FAIL.md` only (60 §4 step 3). Rejected → test writer again, at most **2 rejections**; the next failure becomes an owner question (#270).
3. **Implementer** → IMPL commits until `verify.sh --step <step>` passes (full command, GUIDE §4). At most **3 implementer runs** per step, not counting red-team fixes; each continues from `progress.md` and the last `WIP` commit. After the third, the step becomes an owner question (#270).
4. **Red team round 1** → FAIL: implementer fix, round 2 → FAIL: lead takes over, round 3 (re-check only) → anything left: OWNER items go under "Owner questions", the step becomes `owner-review`, the run goes on (60 §4 step 5).
5. **Lead accepts:** `ACCEPT <step>` commit, the HANDOFF row and Next action updated, and the 5-hour usage percent before and after the step recorded in the row (so the owner sees what a step costs), GUIDE §7 push checks, `git push origin impl/phases-0-3`.

## 3. Stops

The lead continues step to step through the current phase (#269). It stops and tells the owner, in at most 10 lines, when:

- an owner question or an owner action is needed (a download, a gate, G-ESCO, G-NACE, the QLever line, handoff 03);
- a step has FAIL after round 3;
- a block or permission refuses something (B7: give the exact command; never work around it);
- a phase ends (before phase 2: ask where the GPU models run, GUIDE §8, #255);
- a limit is near (§5).

A step that waits on the owner makes room for the next step that does not depend on it.

## 4. Keep the context small (the owner's rule)

- **HANDOFF.md is about 43 KB. Never read it whole.** Read: `sed -n '1,12p'` (header), `grep -n '^| P<phase>-S<nn>' ` (the step's row), and the `## Next action` list (items 1–9 only). The long ticks below it are history.
- **Plans are large** (`10-phase-0.md` is 96 KB). Find the step with `grep -n '^## \|^### ' <plan>`, then `sed -n 'a,bp'` on that range only.
- **Code:** graphify, then `graft ask`, then codebase-memory (E1). Read files only for the lines you will cite or change.
- **Command output** goes to `~/std-logs/<step>-<what>.log`. Read the last 30 lines and the failure blocks. For more, hand the log to a Haiku agent with one question.
- **Agent replies** are at most 10 lines. Do not ask an agent to paste files.
- After each step, check the context with `get_usage` (load it first: `ToolSearch` query `select:mcp__ccd_session_mgmt__get_usage`). Record `context.percentUsed` at session start in the HANDOFF Next action. When it is **20** or more points above that start value (#277; the owner can change this number in this file), save state (§5 step list) and tell the owner to start a fresh lead session with the start prompt (§7). Do not carry history forward.

## 5. Limits: save, stop, resume (#268)

`get_usage` returns `plan.windows` (the 5-hour and weekly percent used and reset times) and `context`.

Check it **before every agent launch and after every agent returns**. An agent cannot check it itself, so keep each brief to one role of one step.

**Headroom before a launch:** start an agent only if `percentUsed` plus the cost of that role stays below 85. The cost of a role is the percent a run of that role used earlier (from the percent the lead recorded around each agent run in HANDOFF, §2 step 5); take the largest measured value for that role. Until a role has a measured value, start it only if `percentUsed` is below 85. If there is no headroom, go to the stop list below instead of starting the agent.

When the 5-hour window is at or above **85%**, or the weekly window is at or above **85%**:

1. Do not start another agent. Let a running one finish only if it is nearly done; otherwise note its `WIP` commit.
2. Commit any uncommitted lead work. Write in HANDOFF "Next action" the exact next item, the step and role, the last `WIP` commit, and "Stopped for limit at <time>, window resets <resetsAt>". Commit as `LEAD:` and push `impl/phases-0-3`.
3. 5-hour window: try a one-time wake-up at `resetsAt` plus 2 minutes with the prompt of §7; a wake-up that finds the window not reset schedules the next check 1 hour later, at most **6 checks** in all, then stops and tells the owner (#270) (tools `CronCreate` or `mcp__scheduled-tasks__create_scheduled_task`; load them with `ToolSearch`). Confirm it is listed (`CronList`). **This is untested** and works only while the app is open and the laptop is awake; say so to the owner and give the reset time and the start prompt.
4. Weekly window: no wake-up. Tell the owner the reset time and stop.
5. Stop. Say nothing else.

On a wake-up or a fresh start, check `get_usage` first: if the window has not reset, stop again.

## 6. Local-only mode (#273–#276; the test server is down)

This section overrides GUIDE §2, §3.2–3.4 and §4 while the server is unreachable. Everything else in GUIDE.md holds.

- **Docker and databases:** this laptop's own Docker. Tests start their own throwaway containers labelled `std.test=1`; the default harness (`127.0.0.1`) is used, `STD_TEST_DOCKER_IP` stays unset, and the harness item #247 is **not done**. Never `DOCKER_HOST`, tunnel or `std-server docker-tunnel`. Other containers on this Docker (a GitLab runner, langfuse) are not this project's: never stop, change or remove them (B4).
- **Releases:** `~/std-data` (outside the repo, H1); `.env` has `STD_DATA_DIR=$HOME/std-data`. `std refdata fetch` writes there directly; no mount. GLEIF's golden copy on the server is not reachable: fetch GLEIF through `std refdata fetch`. A release folder never changes after its `MANIFEST.json` (D24).
- **Disk:** about 48 GB free on `/home` (checked 2026-11-03), shared with Docker. Check `df -h /home` before every release load and before every `verify.sh`; if free space is below the peak measured for that load (GeoNames: about 25 GB in the cloud run, #256), stop and ask the owner. Record peak disk and RAM of the first full P0-S10 run.
- **One pytest worker:** every `verify.sh` runs with `PYTEST_XDIST_AUTO_NUM_WORKERS=1` (one load at a time; P0-S10 about 2 hours, a cloud estimate). Memory cap of 03 §11 still applies (G1).
- **Live read-only checks** on `diffbot-pg` and `zoominfo-ch` (P0-S17, P1-S15) are deferred: the step runs without them and is marked `blocked-owner` for that part until the server is back.
- **First lead item:** a full `verify.sh --step P0-S01` on this Docker (replaces the harness item). Then the order of the HANDOFF Next action from item 3 on.
- **Full test command:**

```bash
PYTEST_XDIST_AUTO_NUM_WORKERS=1 scripts/verify.sh --step <step> > ~/std-logs/<step>-verify.log 2>&1
```

- **Not available now:** `std-server` (kept for when the server returns), and the GPU question for phase 2 (#255) is still asked before P2-S02.

Setup state (checked 2026-11-03): `sshfs` is installed (unused in local mode), `.env` exists, `~/std-logs/` exists. Not started: `~/std-data`, the releases of GUIDE §3.4 in dependency order, libpostal (GUIDE §3.6, built on the local Docker, never deleted, image ID recorded in HANDOFF).

## 7. Start prompt (paste into a new Opus 5.5 session in this repository)

```text
Role: lead, following docs/implementation/local/LEAD-RUN.md and GUIDE.md on branch impl/phases-0-3. Start with the session-start steps of GUIDE §5 (fetch, checkout, pull --ff-only; no tunnel or mount, see LEAD-RUN §6), then check get_usage, then take the next item of the Next action in cloud/HANDOFF.md. Run roles as subagents, keep context small, run through the current phase, stop as LEAD-RUN §3 and §5 say.
```
