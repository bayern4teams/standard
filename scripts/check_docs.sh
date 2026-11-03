#!/usr/bin/env bash
# Run the four documentation checks (AGENTS.md J12) on the core Markdown set.
# Usage: bash scripts/check_docs.sh [markdownlint|vale|mermaid|lychee]   (default: all)
# A missing tool fails the run and says how to get it (same rule as E10).
set -uo pipefail
cd "$(git rev-parse --show-toplevel)"

# Keep downloads out of a possibly small /tmp (rule G2).
export TMPDIR="${TMPDIR:-/tmp}"
export PUPPETEER_CACHE_DIR="$PWD/tools/.puppeteer-cache"
mkdir -p "$TMPDIR" "$PUPPETEER_CACHE_DIR"

# Core set (J1 + AGENTS.md), existing files only.
CORE=()
for f in README.md ARCHITECTURE.md TECHNICAL_IMPLEMENTATION.md GLOSSARY.md docs/LESSONS.md AGENTS.md; do
  [ -f "$f" ] && CORE+=("$f")
done
if [ ${#CORE[@]} -eq 0 ]; then
  echo "check_docs: no core Markdown files exist yet — nothing to check"
  exit 0
fi
echo "check_docs: checking: ${CORE[*]}"

rc=0
need() { command -v "$1" >/dev/null 2>&1 || { echo "error: $1 not found; $2"; return 1; }; }

run_markdownlint() {
  local mmd="$PWD/tools/node_modules/.bin/markdownlint-cli2"
  [ -x "$mmd" ] || { echo "error: markdownlint-cli2 not installed; run: npm ci --prefix tools"; return 1; }
  "$mmd" "${CORE[@]}"
}

run_vale() {
  need vale "install from https://vale.sh (pinned: https://github.com/vale-cli/vale/releases/tag/v3.24.0)" || return 1
  [ -d .vale/styles ] || vale sync --config .vale.ini || return 1
  vale --config .vale.ini "${CORE[@]}"
}

run_mermaid() {
  local mmdc="$PWD/tools/node_modules/.bin/mmdc"
  [ -x "$mmdc" ] || { echo "error: mermaid-cli not installed; run: npm ci --prefix tools"; return 1; }
  local out tmpblocks n=0
  out="$(mktemp -d "$TMPDIR/mmdc-out.XXXXXX")"
  tmpblocks="$(mktemp -d "$TMPDIR/mmd-blocks.XXXXXX")"
  python3 - "${CORE[@]}" > "$tmpblocks/list" <<'PY'
import re, sys, pathlib
for f in sys.argv[1:]:
    text = pathlib.Path(f).read_text(encoding="utf-8")
    for i, block in enumerate(re.findall(r"```mermaid\n(.*?)```", text, re.S)):
        p = pathlib.Path(f"{f}__{i}.mmd")
        p.write_text(block, encoding="utf-8")
        print(p)
PY
  n=0
  while IFS= read -r b; do
    [ -n "$b" ] || continue
    n=$((n+1))
    echo "  rendering mermaid block from $b"
    # MMDC_PUPPETEER_CONFIG: GitLab CI runs Chrome as root and passes a --no-sandbox config.
    if ! "$mmdc" ${MMDC_PUPPETEER_CONFIG:+-p "$MMDC_PUPPETEER_CONFIG"} -i "$b" -o "$out/$(basename "$b" .mmd).svg" >/dev/null 2>&1; then
      echo "error: mermaid block in $b does not render (run mmdc -i <file> -o out.svg to see why)"
      rc=1
    fi
  done < "$tmpblocks/list"
  echo "mermaid: $n block(s) rendered OK"
  rm -rf "$out" "$tmpblocks"
}

run_lychee() {
  need lychee "install from https://github.com/lycheeverse/lychee (pinned: v0.24.2)" || return 1
  # --exclude-all-private + default mailignore; -o writes a report on failure.
  lychee --no-progress --include-mail=false "${CORE[@]}"
}

check="${1:-all}"
if [ "$check" = "all" ]; then
  for c in markdownlint vale mermaid lychee; do
    echo "--- $c ---"
    "$0" "$c" || rc=1
  done
else
  case "$check" in
    markdownlint) run_markdownlint || rc=1 ;;
    vale)         run_vale || rc=1 ;;
    mermaid)      run_mermaid || rc=1 ;;
    lychee)       run_lychee || rc=1 ;;
    *) echo "usage: $0 [markdownlint|vale|mermaid|lychee]"; exit 2 ;;
  esac
fi
exit $rc
