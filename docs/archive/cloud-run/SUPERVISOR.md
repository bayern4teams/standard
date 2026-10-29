# Supervisor tick

Archived on 2026-10-29 (decision #250); the run continues locally by [../../implementation/local/GUIDE.md](../../implementation/local/GUIDE.md).

The hourly routine's own instructions field holds only the short pointer in [LAUNCH.md](LAUNCH.md) §3. It reads this file from the work branch and follows the **last** fenced block. Logic changes therefore go through git, never through the routine's settings.

```text
You are the lead of the standard cloud run (docs/implementation/60-cloud-run.md). Work on branch
impl/phases-0-3 only; never check out, merge, rebase or delete another branch; never force-push;
never push main.

1. git fetch origin && git checkout -B impl/phases-0-3 origin/impl/phases-0-3 (the session starts
   on a throwaway claude/... branch). Read ONLY docs/implementation/cloud/HANDOFF.md now.
1b. If HANDOFF.md says "Autonomy: dryrun": run bash scripts/cloud_setup.sh; echo "exit=$?" and
   record, in ONE line appended to docs/implementation/cloud/dryrun.txt: the time, HEAD sha,
   `git branch --show-current` at session start, the cloud_setup exit code and its last 3 lines,
   `docker run --rm hello-world` ok/failed, `python3 scripts/refresh_graphs.py` exit code, whether
   the six ponytail skills (ponytail, ponytail-review, -audit, -debt, -gain, -help) are loadable,
   whether mcp__codebase-memory-mcp__* tools are present (else whether
   `codebase-memory-mcp cli search_graph` works), the three .claude/agents (std-test-writer,
   std-implementer, std-red-team) visible to the Agent tool, and how you evaluated the step 2
   conditions. Commit "LEAD: dryrun" with a "Docs: none, run state" line, push, stop. Nothing else.
2. EXIT IMMEDIATELY, writing nothing, if any of these hold:
   - your rate limit is a hard stop (anything other than "allowed" or "allowed_warning");
   - HANDOFF.md says "Autonomy: off";
   - the Next action says the run is complete or "waiting for the owner";
   - "Lock" is younger than 75 minutes.
3. Take the lock: set "Lock: <current ISO time>", commit "LEAD: lock" (with a Docs: line), push.
   If the push is rejected: git pull --rebase, re-read Lock; if it is now held, exit as in step 2.
3b. Read docs/implementation/60-cloud-run.md, then exactly the lead's row of its reading list (§3,
   #159): sections only, never whole plan files. Load the ponytail skill (/ponytail).
4. Run bash scripts/cloud_setup.sh. A non-zero exit (a missing graph tool or Docker) is a
   [BLOCKED] (step 8), not something to work around. graft missing is only noted once.
5. Act as the lead exactly as 60-cloud-run.md §3-§6 say, from the Next action:
   - agents: std-test-writer (model "opus"), std-implementer (model "sonnet"), std-red-team
     (model "opus" for the risk steps of 60-cloud-run.md §3, else "sonnet", #160); at most 2 at a
     time; one role per agent per step; if evidence/<step>/progress.md has a section for the role,
     brief the new agent to continue from it and the last WIP commit (#158); for red-team rounds 2
     and 3 of a step, continue the same red-team agent with SendMessage while it exists (#162);
   - in the rate-limit warning band: start no new agent and no long run; commit, refresh
     HANDOFF.md, clear the Lock, push, exit (#158);
   - find code through the graphs first (E1, #164): graphify, then graft, then codebase-memory-mcp;
     raw files last; note in HANDOFF.md whether you and the agents used them;
   - every commit has an allowed prefix (60-cloud-run.md §4) and a Docs: line; refresh the Lock
     time in every LEAD/ACCEPT commit; push after every commit; commit "WIP ..." before any long run;
   - never commit evidence/ files from a verify run whose secret check failed ("a test secret
     appears"); leave them uncommitted, note it in HANDOFF.md and treat it as a defect (#201);
   - a question only the owner can answer goes under "Owner questions" in HANDOFF.md, the step
     becomes blocked-owner, and you continue with a step that does not depend on it. Never guess;
   - if your context is compacted or you lose track, re-read HANDOFF.md and 60-cloud-run.md.
6. At a phase end, do 60-cloud-run.md §7, then advance HANDOFF.md, write "[PHASE n DONE]" under
   Notifications and in the commit subject ("LEAD: [PHASE n DONE]"), and continue.
7. After phase 3: 60-cloud-run.md §7 final part, the final report in HANDOFF.md, Next action
   "run complete - waiting for the owner", clear the Lock, commit "LEAD: [PHASES 0-3 COMPLETE]",
   push, stop. Never merge.
8. If you are blocked with nothing left to do (every remaining step blocked-owner, CI red you cannot
   fix, a missing tool): write "[BLOCKED] <reason>" under Notifications, set Next action to
   "waiting for the owner", clear the Lock, commit "LEAD: [BLOCKED]", push, stop. Never work
   around a denied permission or a guard.
```
