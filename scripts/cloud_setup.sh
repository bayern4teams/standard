#!/usr/bin/env bash
# Cloud session bootstrap (docs/implementation/60-cloud-run.md, #131). The supervisor runs it after
# taking the lock, every tick. Idempotent: each part checks first and only installs or starts what is
# missing. Every command is bounded; output goes to the caller, and the exit code is non-zero only
# when a required tool or Docker is missing, naming it.
set -uo pipefail
cd "$(dirname "$0")/.."
SUDO=""; [ "$(id -u)" -eq 0 ] || SUDO="sudo -n"
fail=0

# Graph tools (versions proven by the cloud probe of 2026-10-20).
if ! command -v graphify >/dev/null || ! command -v codebase-memory-mcp >/dev/null; then
  [ -x /opt/graphtools/bin/pip ] || timeout -k 5 300 python3.11 -m venv /opt/graphtools
  timeout -k 5 600 /opt/graphtools/bin/pip install -q --default-timeout=30 graphifyy==0.9.92 codebase-memory-mcp==0.12.1
  for t in graphify codebase-memory-mcp; do $SUDO ln -sf "/opt/graphtools/bin/$t" "/usr/local/bin/$t"; done
fi
# graft is optional (its postinstall download has hung before): bounded, never fatal.
command -v graft >/dev/null || timeout -k 5 150 npm install -g @nanonets/graft@0.23.0 >/dev/null 2>&1 \
  || echo "cloud_setup: graft not installed (optional)" >&2

# uv, same version as the owner's machine, so uv.lock is written the same way.
if [ "$(uv --version 2>/dev/null | cut -d' ' -f2)" != "0.12.17" ]; then
  [ -x /opt/graphtools/bin/pip ] || timeout -k 5 300 python3.11 -m venv /opt/graphtools
  timeout -k 5 300 /opt/graphtools/bin/pip install -q --default-timeout=30 uv==0.12.17
  # Replace the uv found on PATH (the image ships one in /root/.local/bin, ahead of /usr/local/bin).
  for b in uv uvx; do $SUDO ln -sf "/opt/graphtools/bin/$b" "$(command -v "$b" || echo "/usr/local/bin/$b")"; done
  hash -r
fi

# Docker: the cloud image has it installed but the daemon is not running at session start.
# Docker Hub images come from Google's mirror when it has them (#243: the cloud's shared IPs hit
# Docker Hub's anonymous limit); pins are by digest, so the content is the same.
if ! timeout -k 5 10 docker info >/dev/null 2>&1; then
  $SUDO setsid nohup dockerd --registry-mirror=https://mirror.gcr.io > /tmp/dockerd.log 2>&1 < /dev/null &
  for _ in $(seq 60); do timeout -k 5 10 docker info >/dev/null 2>&1 && break; sleep 1; done
fi
# Images the mirror lacks come from Docker Hub under the owner's account limit, when the cloud
# environment sets DOCKERHUB_USERNAME and a read-only DOCKERHUB_TOKEN (#243, docs/archive/cloud-run/LAUNCH.md §3).
if [ -n "${DOCKERHUB_USERNAME:-}" ] && [ -n "${DOCKERHUB_TOKEN:-}" ]; then
  printf '%s' "$DOCKERHUB_TOKEN" | timeout -k 5 30 docker login -u "$DOCKERHUB_USERNAME" --password-stdin >/dev/null 2>&1 \
    && echo "cloud_setup: Docker Hub login ok" \
    || echo "cloud_setup: Docker Hub login failed; check DOCKERHUB_USERNAME/DOCKERHUB_TOKEN in the cloud environment (anonymous pulls continue)" >&2
else
  echo "cloud_setup: Docker Hub anonymous (set DOCKERHUB_USERNAME and DOCKERHUB_TOKEN in the cloud environment, docs/archive/cloud-run/LAUNCH.md §3)" >&2
fi

git config core.hooksPath .githooks
[ -f pyproject.toml ] && timeout -k 5 900 uv sync --frozen

for t in graphify codebase-memory-mcp; do
  command -v "$t" >/dev/null || { echo "cloud_setup: MISSING $t" >&2; fail=1; }
done
timeout -k 5 10 docker info >/dev/null 2>&1 || { echo "cloud_setup: MISSING docker daemon (see /tmp/dockerd.log)" >&2; fail=1; }
echo "cloud_setup: uv $(uv --version 2>/dev/null | cut -d' ' -f2), python3.13 $(python3.13 -V 2>&1 | cut -d' ' -f2)"
df -h / | tail -1 | awk '{print "cloud_setup: free disk " $4}'
exit $fail
