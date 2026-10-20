#!/usr/bin/env bash
# J13 guard (K4): fail when a commit changes source code but its message has no
# line starting "Docs:". Checks only new commits (base..HEAD), skips merges.
# Usage: bash scripts/check_docs_line.sh [base-ref]   (default: origin/main, else main)
set -uo pipefail
cd "$(git rev-parse --show-toplevel)"
source "$(dirname "$0")/source_globs.sh"

BASE="${1:-}"
if [ -z "$BASE" ]; then
  if git rev-parse --verify -q origin/main >/dev/null; then BASE=origin/main
  elif git rev-parse --verify -q main >/dev/null; then BASE=main
  else echo "check_docs_line: no main / origin/main to compare against"; exit 1; fi
fi

BAD=""
for c in $(git log --no-merges --format=%H "$BASE"..HEAD -- "${SRC_GLOBS[@]}"); do
  git log -1 --format=%B "$c" | grep -qE '^Docs:' || BAD="$BAD$(git log -1 --format='%h %s' "$c")"$'\n'
done

if [ -n "$BAD" ]; then
  echo "check_docs_line: FAIL — these commits change source but have no 'Docs:' line (J13):"
  printf '%s' "$BAD"
  echo "Add a line to the message, for example 'Docs: none, internal refactor' or"
  echo "'Docs: TECHNICAL_IMPLEMENTATION.md, Workflows'. Fix with: git commit --amend (latest commit)."
  exit 1
fi
echo "check_docs_line: OK — every source commit vs $BASE has a Docs: line"
