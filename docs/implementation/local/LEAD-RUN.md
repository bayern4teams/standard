# Lead run: one Opus lead, role subagents, limit-aware

Status: v1.0, 2026-11-03. Decisions #266–#269. This file replaces the "one role per session" part of [GUIDE.md](GUIDE.md) §5. Everything else in GUIDE.md, the plans (00–50), `AGENTS.md` and [60-cloud-run.md](../60-cloud-run.md) still hold. All work and all commits stay on `impl/phases-0-3`; `main` is never changed (B1).

## 1. Who does what

| Who | Model | Does | Never |
|---|---|---|---|
| Lead (this session) | Opus 5.5 | Orders steps, checks dependencies, checks the test commit, decides rounds, accepts, keeps `cloud/HANDOFF.md` current, watches the limits | Writes tests or implementation code, except the red-team round-2 takeover (60 §4 step 5) |
| `std-test-writer` | the role card's model | TEST commit of one step | Implementation code |
| `std-implementer` | the role card's model | IMPL commits of one step | Edits locked tests or guards |
| `std-red-team` | the role card's model | Attacks one step, writes `REDTEAM.md` | Fixes code |
| Haiku (`Agent`, `model: haiku`) | Haiku 5.5 | Reads a long log or file and returns the answer in at most 10 lines | Decides pass or fail (I4: the lead rechecks anything that decides it) |

Models: the role cards pin test writer and red team to `opus` and the implementer to `sonnet`. The lead may pass `model` on a call to use a cheaper one only after the owner approved it in the decision log. Until then it uses the role cards.

Start agents one at a time (#265, I3). Every brief names: the step, the branch, "GUIDE.md §4 command, no `--cloud`", the log folder `~/std-logs/`, "commit `WIP` often (#158)", and "reply in at most 10 lines". The lead pushes; agents do not.

## 2. One step

1. **Lead:** dependencies of the step (60 §4 step 1). Read only that step's rows in HANDOFF and its section of the plan (§4 below).
2. **Test writer** → TEST commit. Lead reads `TESTS_FAIL.md` only (60 §4 step 3). Rejected → test writer again.
3. **Implementer** → IMPL commits until `verify.sh --step <step>` passes (full command, GUIDE §4).
4. **Red team round 1** → FAIL: implementer fix, round 2 → FAIL: lead takes over, round 3 (re-check only) → anything left: OWNER items go under "Owner questions", the step becomes `owner-review`, the run goes on (60 §4 step 5).
5. **Lead accepts:** `ACCEPT <step>` commit, the HANDOFF row and Next action updated, GUIDE §7 push checks, `git push origin impl/phases-0-3`.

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
- After each step, check the context with `get_usage` (load it first: `ToolSearch` query `select:mcp__ccd_session_mgmt__get_usage`). When `context.percentUsed` is at or above **35** (the owner can change this number in this file), save state (§5 step list) and tell the owner to start a fresh lead session with the start prompt (§7). Do not carry history forward.

## 5. Limits: save, stop, resume (#268)

`get_usage` returns `plan.windows` (the 5-hour and weekly percent used and reset times) and `context`.

Check it **before every agent launch and after every agent returns**. An agent cannot check it itself, so keep each brief to one role of one step.

When the 5-hour window is at or above **85%**, or the weekly window is at or above **85%**:

1. Do not start another agent. Let a running one finish only if it is nearly done; otherwise note its `WIP` commit.
2. Commit any uncommitted lead work. Write in HANDOFF "Next action" the exact next item, the step and role, the last `WIP` commit, and "Stopped for limit at <time>, window resets <resetsAt>". Commit as `LEAD:` and push `impl/phases-0-3`.
3. 5-hour window: try a one-time wake-up at `resetsAt` plus 2 minutes with the prompt of §7 (tools `CronCreate` or `mcp__scheduled-tasks__create_scheduled_task`; load them with `ToolSearch`). Confirm it is listed (`CronList`). **This is untested** and works only while the app is open and the laptop is awake; say so to the owner and give the reset time and the start prompt.
4. Weekly window: no wake-up. Tell the owner the reset time and stop.
5. Stop. Say nothing else.

On a wake-up or a fresh start, check `get_usage` first: if the window has not reset, stop again.

## 6. Setup state when this was written (2026-11-03, checked)

Not done (GUIDE §3 is still the procedure; the lead does what it can and lists the owner actions):

- `~/.local/bin/std-server` does not exist yet; save the script of GUIDE §3.2 there.
- `.env.ssh` is not in this checkout (it is git-ignored); the owner puts it in the repository root.
- `sshfs` was **not found** at `/usr/bin` or `/usr/local/bin` or on the PATH of the session that wrote this, although the owner said it is installed. Check `command -v sshfs` first.
- `~/mnt/std-refdata` and `~/std-logs/` do not exist yet; `.env` does not exist (copy `.env.example`, GUIDE §3.5).
- Not started: the releases of GUIDE §3.4, libpostal (§3.6), the harness item #247 (§4).

## 7. Start prompt (paste into a new Opus 5.5 session in this repository)

```text
Role: lead, following docs/implementation/local/LEAD-RUN.md and GUIDE.md on branch impl/phases-0-3. Start with the session-start steps of GUIDE §5 (fetch, checkout, pull --ff-only, std-server tunnel and mount), then check get_usage, then take the next item of the Next action in cloud/HANDOFF.md. Run roles as subagents, keep context small, run through the current phase, stop as LEAD-RUN §3 and §5 say.
```
