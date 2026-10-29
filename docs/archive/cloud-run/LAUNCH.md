# Launch guide: cloud run of phases 0–3

Archived on 2026-10-29 (decision #250); the run continues locally by [../../implementation/local/GUIDE.md](../../implementation/local/GUIDE.md).

Do these in order. Each step says what to check. Steps 1–2 are done by the assistant after your "merge it"; the rest are yours.

## 1. Put the kit on `main` (needs "merge it")

A routine clones `main`, and the skills, agents, `.mcp.json` and `scripts/cloud_setup.sh` load at session start, so they must be on `main`. The kit branch is `chore/cloud-kit`.

## 2. Create the work branch

`impl/phases-0-3` is created from `main` after step 1 and pushed. All cloud work goes there.

## 3. Cloud environment `standard-impl`

claude.ai/code → environments → new environment.

| Field | Value |
|---|---|
| Name | `standard-impl` |
| Network access | Full |
| Environment variables | `MCP_TIMEOUT=60000` (the codebase-memory MCP server timed out at session start in the first dry run, 2026-10-20); `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` (#243: a Docker Hub personal access token with the **Public Repo Read-only** scope; `scripts/cloud_setup.sh` logs in with it, and without it pulls stay anonymous) |
| Setup script | the block below, verbatim |

```bash
{
date
timeout -k 5 300 python3.11 -m venv /opt/graphtools || echo "FAILED: venv"
timeout -k 5 600 /opt/graphtools/bin/pip install -q --default-timeout=30 graphifyy==0.9.92 codebase-memory-mcp==0.12.1 || echo "FAILED: pip"
for t in graphify codebase-memory-mcp; do ln -sf /opt/graphtools/bin/$t /usr/local/bin/$t; done
setsid nohup timeout -k 5 300 npm install -g @nanonets/graft@0.23.0 > /tmp/graft_install.log 2>&1 < /dev/null &
for t in graphify codebase-memory-mcp; do command -v $t || echo "MISSING: $t"; done
date
} >> /tmp/cloud_setup.log 2>&1 < /dev/null
```

It is the probe's setup script, which ran cleanly on 2026-10-20. Docker, uv and the project install are started inside each tick by `scripts/cloud_setup.sh`, where a failure is visible.

## 4. Routine (create it in the claude.ai Routines UI)

| Field | Value |
|---|---|
| Repository | `bayern4teams/standard` |
| Environment | `standard-impl` |
| Model / effort | Opus 5.5, medium (#156) |
| Trigger | every hour (cron `0 * * * *`) |
| Connector | GitHub |
| Instructions | the pointer below, verbatim |

```text
You are the standard cloud-run supervisor tick. Run: git fetch origin impl/phases-0-3, then read
the tick instructions with: git show origin/impl/phases-0-3:docs/implementation/cloud/SUPERVISOR.md
Follow the LAST fenced block in that file exactly. Do nothing else.
```

If the UI offers a push-permission option, allow pushes to branches other than `claude/...`.

## 5. Dry run

```bash
cd /home/bayern/Projects/standard && git fetch origin && git checkout impl/phases-0-3 && git pull --ff-only
```

```bash
sed -i 's/\*\*Autonomy:\*\* off/**Autonomy:** dryrun/' docs/implementation/cloud/HANDOFF.md && git commit -am "LEAD: Autonomy dryrun" -m "Docs: none, run state" && git push origin impl/phases-0-3
```

In the Routines UI, press "run now". After a few minutes:

```bash
git pull --ff-only && tail -1 docs/implementation/cloud/dryrun.txt
```

Send that line to the assistant. All of these must be yes: `cloud_setup` exit 0, `hello-world` ok, refresh_graphs exit 0, the six ponytail skills, the codebase-memory tools (or the CLI), the three agents.

## 6. Go live

```bash
git pull --ff-only && sed -i 's/\*\*Autonomy:\*\* dryrun/**Autonomy:** unattended-through-phase-3/' docs/implementation/cloud/HANDOFF.md && git commit -am "LEAD: Autonomy unattended-through-phase-3" -m "Docs: none, run state" && git push origin impl/phases-0-3
```

Then switch back to `main` locally (`git checkout main`) and don't commit to `impl/phases-0-3` while the run is live.

## 7. Watch

```bash
git fetch origin && git log --oneline origin/impl/phases-0-3 | head -10
```

```bash
git show origin/impl/phases-0-3:docs/implementation/cloud/HANDOFF.md | sed -n '/## Next action/,/## Final report/p'
```

Healthy: a recent `LEAD: lock`, and `TEST`/`IMPL`/`REDTEAM`/`ACCEPT` commits per step. Act on `[BLOCKED]` and on "Owner questions". Silence after a usage limit is normal; the next hourly tick resumes after the reset.

## Stop switch

Disable the routine in the Routines UI. Then, so no tick that is already queued continues:

```bash
git fetch origin && git checkout impl/phases-0-3 && git pull --ff-only && sed -i -E 's/\*\*Autonomy:\*\* [a-z0-9-]+/**Autonomy:** off/' docs/implementation/cloud/HANDOFF.md && git commit -am "LEAD: Autonomy off" -m "Docs: none, run state" && git push origin impl/phases-0-3
```

## 8. Afterwards

Run [LOCAL_VERIFY.md](../../implementation/cloud/LOCAL_VERIFY.md). Merge `impl/phases-0-3` into `main` only when it passes.
