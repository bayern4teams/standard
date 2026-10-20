#!/usr/bin/env bash
# C4 guard (K4): fail when the change adds a TODO or FIXME to source code.
# Checks only lines the change adds vs the base branch, so existing markers
# do not block. `ponytail:` comments are allowed (C4). `XXX` is NOT matched:
# it is real data (ISO 4217 "no currency").
# Usage: bash scripts/check_new_todos.sh [base-ref]   (default: origin/main, else main)
set -uo pipefail
cd "$(git rev-parse --show-toplevel)"

BASE="${1:-}"
if [ -z "$BASE" ]; then
  if git rev-parse --verify -q origin/main >/dev/null; then BASE=origin/main
  elif git rev-parse --verify -q main >/dev/null; then BASE=main
  else echo "check_new_todos: no main / origin/main to compare against"; exit 1; fi
fi

source "$(dirname "$0")/source_globs.sh"

DIFF="$(git diff --no-color "$BASE"...HEAD -- "${SRC_GLOBS[@]}")"

FOUND="$(printf '%s\n' "$DIFF" | grep -E '^\+.*\b(TODO|FIXME)\b' | grep -v 'ponytail:' || true)"

if [ -n "$FOUND" ]; then
  echo "check_new_todos: FAIL — the change adds TODO/FIXME to source (C4):"
  printf '%s\n' "$FOUND"
  echo "Fix the behaviour, or use a ponytail: comment naming the limit and the upgrade path."
  exit 1
fi
echo "check_new_todos: OK — no new TODO/FIXME added vs $BASE"
