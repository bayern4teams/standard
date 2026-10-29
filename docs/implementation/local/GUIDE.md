# Local run guide: phases 0–3 with one agent

Status: v1.0, 2026-10-29. Decisions: #244–#265 (this guide), on top of #1–#243.

This guide is for **one agent** that continues the run of phases 0–3 on the owner's laptop. The agent cannot start subagents, so each role of a step is its own session (§5). The guide changes **how** the run works, never **what** is built: the plans (00–50), `AGENTS.md` and the run rules of [60-cloud-run.md](../60-cloud-run.md) still hold, except where §1 says otherwise. The run state stays in [cloud/HANDOFF.md](../cloud/HANDOFF.md) on the work branch.

## 1. What is different from the cloud run

| Cloud run (60-cloud-run.md) | Local run (this guide) |
|---|---|
| An hourly routine; the lead starts subagents | No routine (`Autonomy: off`, #244). The owner opens one session per role (§5); only one session works at a time (#265) |
| Everything in one cloud container | Code, git, tests and the CI checks on the laptop. Every database and Docker container on the test server (#246): tests reach the server's Docker through an SSH tunnel (§3.3) |
| Releases in a scratch folder of the container | Releases on the server in `/home/benchmark/data/public/reference-data/`, mounted on the laptop with `sshfs` (#248, §3.4) |
| `scripts/verify.sh --cloud --step <step>` with deferrals (60 §5) | `scripts/verify.sh --step <step>`: the full check, no deferrals (#253). 60 §5 no longer applies |
| GitHub `origin` | GitLab is `origin`, GitHub is `github`; `git push origin` pushes to both (#245) |
| CI on GitHub Actions | The CI checks run on the laptop before every push (§7); GitHub Actions is not relied on (#252) |
| `cloud/SUPERVISOR.md` drives each tick | This guide. `SUPERVISOR.md` and `LAUNCH.md` are archived in `docs/archive/cloud-run/` |
| Lead and subagents in one session | One role per session; rounds 2 and 3 of the red team are new sessions that continue from `REDTEAM.md` and `progress.md` |

Unchanged from 60-cloud-run.md: the commit prefixes and what each may change (§4), the step workflow and red-team rounds (§4 steps 1–6), the step states (§6), the phase end (§7, without the GitHub Actions run), `WIP` commits and `progress.md` (§3, #158), command output in log files (§3, #159).

## 2. The two machines

**Laptop** (this repository, 16 CPUs, 15 GB RAM). Runs the agent, git, `uv`, the tests and the CI checks. Holds no database and starts no Docker container for this project (#246). Its own Docker (with tools other projects need, such as langfuse) is never used by this project.

**Test server** (the "benchmark box"). Its address and user are in `.env.ssh` in the repository root: git-ignored, and **never read aloud, printed, copied or committed**. Use it only through `std-server` (§3.2). Read the server's own `/home/benchmark/README.md` once at setup; its rules hold on the server. In short (checked 2026-10-29):

- 24 vCPU, 15 GB RAM, 174 GB free on `/home`; Docker data in `/home/docker`. Your user is in the `docker` group; `sudo` needs a password, so anything that needs root is an owner action.
- A firewall admits only the laptop (10.10.9.137) to container ports.
- Running stacks (`/home/benchmark/stacks/`): `diffbot-pg` and `zoominfo-ch` hold the owner's data and are **read-only** for this project; `bench-pg`, `bench-ch`, `bench-mongo` are disposable benchmark databases; `argilla` is the owner's labelling UI. **Never** stop, change, `down -v` or delete any of them or their `./data`. This project's tests start their own throwaway containers (labelled `std.test=1`, removed after the run) and touch nothing else.
- Folders: `data/public/<category>/<dataset>/` is read-only input (this project's releases are `data/public/reference-data/`); `scratch/` is temporary; `runs/` is results only; `suites/` are answer keys and never change during a run.

## 3. One-time setup

Do these in order, in the first session (role "setup", §5). Record each result in `cloud/HANDOFF.md` with a `LEAD:` commit. Stop at the first failure and write it under "Owner questions" (B7: never work around a block).

### 3.1 Owner actions (ask the owner, do not try)

1. Install `sshfs` on the laptop: `sudo apt install sshfs` (needs sudo).
2. Confirm the SSH key login works: `std-server run true` exits 0 (§3.2).

### 3.2 The `std-server` helper

Save this as `~/.local/bin/std-server` (outside the repository) and `chmod +x` it. It reads `.env.ssh` without printing it. It was tested on 2026-10-29 for `run` and `docker-tunnel`; `mount` is untested (no `sshfs` yet).

```bash
#!/usr/bin/env bash
# std-server: reach the test server named in <repo>/.env.ssh without printing its contents.
#   std-server run CMD...      run CMD on the server
#   std-server docker-tunnel   forward the server's Docker socket to ~/.std-docker.sock
#   std-server mount ro|rw     mount /home/benchmark/data/public/reference-data at ~/mnt/std-refdata
#   std-server umount          unmount it
set -euo pipefail
env_file="${STD_SSH_ENV:-$(git rev-parse --show-toplevel)/.env.ssh}"
get() { sed -nE "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*\"?([^\"]*)\"?[[:space:]]*\$/\1/p" "$env_file"; }
dest="$(get USERNAME)@$(get IP_ADDRESS)"
opts=(-o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=15)
sock="$HOME/.std-docker.sock"; mnt="$HOME/mnt/std-refdata"
case "${1:-}" in
  run) shift; exec ssh "${opts[@]}" "$dest" "$@" ;;
  docker-tunnel)
    [ -S "$sock" ] && DOCKER_HOST="unix://$sock" timeout 10 docker info >/dev/null 2>&1 && { echo "tunnel already up"; exit 0; }
    rm -f "$sock"
    ssh "${opts[@]}" -fNT -o ExitOnForwardFailure=yes -L "$sock:/var/run/docker.sock" "$dest"
    echo "tunnel up: use DOCKER_HOST=unix://$sock" ;;
  mount)
    mode="${2:?ro or rw}"; mkdir -p "$mnt"; mountpoint -q "$mnt" && fusermount -u "$mnt"
    sshfs -o "$mode,reconnect,ServerAliveInterval=15,BatchMode=yes" "$dest:/home/benchmark/data/public/reference-data" "$mnt"
    echo "mounted $mode at $mnt" ;;
  umount) fusermount -u "$mnt" ;;
  *) echo "usage: std-server run CMD... | docker-tunnel | mount ro|rw | umount" >&2; exit 2 ;;
esac
```

Output of `std-server run` may contain the server's user or address; do not copy those into commits or evidence.

### 3.3 Docker on the server

1. `std-server docker-tunnel`. Every command that starts containers then runs with `DOCKER_HOST=unix://$HOME/.std-docker.sock` in front of it (the agent's shell does not keep variables between commands). Example: `DOCKER_HOST=unix://$HOME/.std-docker.sock uv run pytest tests/contract/p0_s01`.
2. Check: `DOCKER_HOST=unix://$HOME/.std-docker.sock docker info --format '{{.NCPU}} {{.DockerRootDir}}'` prints `24 /home/docker`. A local Docker answers with other values; never run the project's tests against it.
3. The tests cannot reach the containers yet: the locked harness binds and connects to `127.0.0.1`. That is the owner item of §4. Until it is done, no container test can pass.
4. Docker Hub: the server pulls anonymously from its own IP. If a pull fails with `429 Too Many Requests`, write it under "Owner questions" (the owner logs the server in with a read-only token; the agent never handles tokens).

### 3.4 Reference releases on the server

1. Create the folder once: `std-server run 'mkdir -p /home/benchmark/data/public/reference-data/releases'`.
2. Mount it read-only for tests and loads: `std-server mount ro`. Set `STD_DATA_DIR=$HOME/mnt/std-refdata` in the laptop's `.env` (§3.5).
3. Only while fetching or registering a release: `std-server mount rw`, run `uv run std refdata fetch --source <s>` (or `register-manual`), then `std-server mount ro` again. A release folder never changes after its `MANIFEST.json` is written (D24).
4. The releases the run needs, in dependency order: the seven of P0-S07 (`isco08`, `isic5` with `--version 5`, `isic4`, `naics2022`, `cip2020`, `iscedf2013`, `isced2011`), then `onet`, `gleif`, `gleif_elf`, `ror`, `geonames`, `cpe`, `linguist`, `iso639_3`, `psl`. ESCO and NACE are manual downloads by the owner (90-owner-actions §2, G-ESCO, G-NACE). Wikidata waits for its QLever gate (#214). GLEIF's current golden copy is already on the server in `data/public/company-registries/gleif-lei/`; still fetch it through `std refdata fetch` so the release has its manifest.
5. Never delete or overwrite anything under `data/public/` (B2, B5).

### 3.5 Laptop `.env`

`cp .env.example .env && chmod 600 .env`. Set `STD_DATA_DIR` (§3.4). Leave the other keys at their example values unless a step needs them: tests start their own databases, and `Settings` only needs the keys present. `.env` is git-ignored; never commit it.

### 3.6 libpostal (#254)

Build or obtain the image exactly as `docker/libpostal/` and 02 §1.2 describe, on the server's Docker (with `DOCKER_HOST` as in §3.3). Keep it: **never delete the image or its data after tests**. Record its image ID in `cloud/HANDOFF.md`. The plan's pinned ID (`99103e2b82da`, #104) is lost (#169); if the new ID differs, that is an owner question before any libpostal test counts.

## 4. First owner item: containers on a remote Docker (#247)

A `TEST P0-S01:` commit (the only prefix allowed to change the locked harness, 60 §4), written by a test-writer session (§5):

- `tests/support/containers.py` publishes container ports on, and connects to, the address in a new environment variable `STD_TEST_DOCKER_IP` when it is set (the server's LAN address); without it, `127.0.0.1` as today. Ryuk (`_ryuk`) uses the same address.
- The address is registered as a secret by the fixtures, so `verify.sh` redacts it from logs and evidence (#201).
- A new P0-S01 contract test: with `STD_TEST_DOCKER_IP` unset, ports bind to `127.0.0.1`; with it set to an address, the container's published port binds to that address and the fixture connects to it.
- `STD_TEST_DOCKER_IP` is set per command from `.env.ssh` without printing it, for example: `STD_TEST_DOCKER_IP=$(sed -nE 's/^[[:space:]]*IP_ADDRESS[[:space:]]*=[[:space:]]*"?([^"]*)"?[[:space:]]*$/\1/p' .env.ssh)`.
- Done when `verify.sh --step P0-S01` passes against the server's Docker, and a lead session accepts it.

A full test command from then on:

```bash
DOCKER_HOST=unix://$HOME/.std-docker.sock \
STD_TEST_DOCKER_IP=$(sed -nE 's/^[[:space:]]*IP_ADDRESS[[:space:]]*=[[:space:]]*"?([^"]*)"?[[:space:]]*$/\1/p' .env.ssh) \
scripts/verify.sh --step <step> > ~/std-logs/<step>-verify.log 2>&1
```

## 5. Sessions: one role each

The owner opens a fresh session in this repository for every role and pastes its start line. A fresh session has no memory of writing the code it checks; that keeps the independence that separate agents gave (#249). A session never takes a second role.

| Role | Role card | Start line the owner pastes |
|---|---|---|
| Setup | this guide §3 | `Role: setup. Follow docs/implementation/local/GUIDE.md §3 on branch impl/phases-0-3.` |
| Lead | 60-cloud-run.md §3 "Lead" and §4 | `Role: lead. Follow docs/implementation/local/GUIDE.md §5–§6 on branch impl/phases-0-3; take the next item of the Next action.` |
| Test writer | `.claude/agents/std-test-writer.md` | `Role: test writer for <step>. Follow docs/implementation/local/GUIDE.md §5 and your role card.` |
| Implementer | `.claude/agents/std-implementer.md` | `Role: implementer for <step>. Follow docs/implementation/local/GUIDE.md §5 and your role card.` |
| Red team | `.claude/agents/std-red-team.md` | `Role: red team for <step>, round <n>. Follow docs/implementation/local/GUIDE.md §5 and your role card.` |

**Every session**, at its start:

1. `git fetch origin && git checkout impl/phases-0-3 && git pull --ff-only origin impl/phases-0-3`.
2. Read `docs/implementation/cloud/HANDOFF.md` (Next action, the step's row, Owner questions), then its role card, then the reading list of 60 §3 for its role.
3. If `evidence/<step>/progress.md` has a section for its role, continue from it and the last `WIP` commit (#158).
4. `std-server docker-tunnel` and `std-server mount ro` (§3).

**Overrides of the role cards** for the local run:

- Wherever a card says `verify.sh --cloud`, run the full command of §4 instead. Nothing is deferred. A release that is missing is fetched (§3.4) or, for a manual source, is an owner action. A test that can only pass after an owner action (the "Owner gate" row of 60 §5, or a GPU test before #255 is answered) makes the step `blocked-owner` (60 §6) until that action is done.
- "The lead names the step" / "return at most 10 lines": the start line names the step; the session's last message to the owner is at most 10 lines and names the next role to start.
- Cards that mention `SendMessage`, continuing an agent, or `.handoff/` reports: a new session continues from `progress.md` and the step's evidence files; the implementer writes its report into its `progress.md` section.
- `git push` means `git push origin impl/phases-0-3` (both remotes). Never push `main`, never force-push, never merge (B1).

**Lead sessions** do what 60 §4 gives the lead: check a step's dependencies (step 1), check the test commit (step 3), decide rounds (step 5), accept (step 6), and keep `cloud/HANDOFF.md` current (Next action, rows, Owner questions, Notifications) in `LEAD:` commits. A lead session that takes a step over as implementer (60 §4 step 5, round 2) ends after that commit; the next red-team round is a new session.

**The order for one step:** setup (once) → lead (dependencies) → test writer → lead (check tests) → implementer → red team round 1 → (implementer, red team round 2 → lead takeover, red team round 3 re-check, as 60 §4 step 5 says) → lead (accept). After each session the owner starts the role it names.

## 6. Rules that are easy to break

- **Never guess (A1).** A choice the plan does not make goes under "Owner questions" in `cloud/HANDOFF.md`, with options and a recommendation. An implementer **never builds on an open owner question**: the step waits, or it works on a part the question does not touch (#265).
- **One session at a time**, and never two full-release loads at once from two sessions (#265). Within one `verify.sh` the tests may load in parallel on the server (#256).
- **Secrets.** Never print, read aloud or commit `.env.ssh`, `.env`, tokens or the server's address. Never commit evidence from a run whose secret check failed (#201); leave it uncommitted and note it.
- **The server.** Only this project's labelled test containers, the libpostal image and `data/public/reference-data/` are this project's. Everything else there is read-only or untouched (§2). Nothing on the server is deleted without the owner's yes for that exact item (B2, B3).
- **Memory.** pytest and loads run under the memory cap of 03 §11 (G1). The server has 15 GB RAM; record peak RAM and disk of the first full P0-S10 run (#256).
- **Logs.** Command output goes to `~/std-logs/` (outside the repository); read the last 30 lines and the failure blocks (#159).

## 7. Before every push

```bash
bash scripts/check_docs.sh
bash scripts/check_new_todos.sh
bash scripts/check_docs_line.sh
python3 scripts/refresh_graphs.py
bash scripts/guards/check_contract_untouched.sh --cloud "$(git merge-base origin/main HEAD)"
```

All must pass (`check_docs.sh` may show the existing Vale errors of `README.md` and `AGENTS.md` only). `verify.sh` is the step's own check (§4); the guard line is the same commit-prefix check the cloud used (60 §4).

## 8. Phase 2: ask about the models

Before P2-S02 the lead asks the owner where the GPU models run (#255) and waits for the answer. A `gpu` test that fails because no model is reachable makes its step `blocked-owner` (§5); it is never skipped or deselected.

## 9. Not checked when this guide was written

- `std-server mount` (no `sshfs` on the laptop yet).
- Whether four parallel GeoNames loads fit the server's 15 GB RAM (disk fits, #256).
- Whether every pinned image pulls on the server without a Docker Hub login.
- Whether testcontainers' Ryuk works over the tunnel once §4 is done.
