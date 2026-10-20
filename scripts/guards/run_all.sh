#!/usr/bin/env bash
# Runs every guard of 03-test-strategy.md §4 (one place for verify.sh and CI, F5). LOCKED.
#
# Usage: run_all.sh [--cloud <base>]
#   --cloud <base>  cloud-run modes (60-cloud-run.md §4): check_contract_untouched.sh --cloud <base>
#                   and check_evidence.py --cloud <base>; <base> is also the diff base of the
#                   secret and TODO guards.
# Without --cloud: branch modes vs origin/main. check_evidence.py's branch mode needs the red-team
# report, so it runs in CI on impl/* pull requests (.github/workflows/tests.yml), not here.
# Every guard runs; the exit code is 1 if any failed. With STD_TEST_RUN_DIR set, the results are
# also written to $STD_TEST_RUN_DIR/guards.json for verify.json.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)" || exit 2
G=scripts/guards
BASE=""
if [ "${1:-}" = --cloud ]; then BASE="${2:-}"; [ -n "$BASE" ] || { echo "usage: $0 [--cloud <base>]" >&2; exit 2; }; fi

declare -a NAMES=() RESULTS=()
run() {
  local name="$1"; shift
  echo "== guard $name"
  if "$@"; then RESULTS+=(pass); else RESULTS+=(fail); fi
  NAMES+=("$name")
}

run check_no_mocks python3 "$G/check_no_mocks.py"
if [ -n "$BASE" ]; then
  run check_contract_untouched bash "$G/check_contract_untouched.sh" --cloud "$BASE"
  run check_evidence python3 "$G/check_evidence.py" --cloud "$BASE"
  run check_no_secrets python3 "$G/check_no_secrets.py" --base "$BASE"
  run check_new_todos bash scripts/check_new_todos.sh "$BASE"
else
  run check_contract_untouched bash "$G/check_contract_untouched.sh"
  run check_no_secrets python3 "$G/check_no_secrets.py"
  run check_new_todos bash scripts/check_new_todos.sh
fi
run check_test_quality python3 "$G/check_test_quality.py"
run check_skips python3 "$G/check_skips.py"
run check_sql_building python3 "$G/check_sql_building.py"

STATUS=0
echo "== guard summary"
for i in "${!NAMES[@]}"; do
  echo "  ${NAMES[$i]}: ${RESULTS[$i]}"
  [ "${RESULTS[$i]}" = pass ] || STATUS=1
done
if [ -n "${STD_TEST_RUN_DIR:-}" ]; then
  { printf '{'; for i in "${!NAMES[@]}"; do [ "$i" -gt 0 ] && printf ','; printf '"%s":"%s"' "${NAMES[$i]}" "${RESULTS[$i]}"; done; printf '}\n'; } > "$STD_TEST_RUN_DIR/guards.json"
fi
exit "$STATUS"
