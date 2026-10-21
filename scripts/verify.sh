#!/usr/bin/env bash
# The single local proof command (03-test-strategy.md §11). LOCKED after P0-S01.
#
# verify.sh [--step ID] [--acceptance] [--no-gpu | --cloud]
#   1. guards (scripts/guards/run_all.sh)                          -> stop on failure
#   2. ruff check, ruff format --check, mypy --strict src/
#   3. pytest tests/contract tests/unit tests/property -n auto --timeout 3600 --strict
#        -m "not full_verify"
#        --no-gpu: -m "not gpu and not full_verify" (meant for CI; verify.json records it)
#        --cloud:  -m "not gpu and not libpostal and not acceptance and not full_verify", plus
#                  "and not review and not review_browser" while docs/implementation/cloud/HANDOFF.md
#                  says "Argilla in cloud: no"; then check_cloud_deferred.py on the JUnit XML
#                  (60-cloud-run.md §5, #131)
#      then the secret scan: no secret registered by the fixtures appears in any log (02 §3.2)
#   4. --step: scripts/mutation_gate.py --step ID
#   5. --acceptance: pytest tests/acceptance -m acceptance
#   6. only without --no-gpu and --cloud, and only when STD_VERIFY_NESTED is unset:
#      pytest -m full_verify with STD_VERIFY_NESTED=1 (these tests run verify.sh themselves; the
#      nested run skips this stage, #139)
#   7. evidence/<ID or "full">/verify.json, and the raw logs in evidence/<ID or "full">/logs/
#
# Guards run in cloud mode (<base> = git merge-base origin/main HEAD) with --cloud and on the cloud
# work branch impl/phases-0-3 (#132), where the branch mode does not apply.
# Memory cap (G1): pytest runs under systemd-run --user --scope -p MemoryMax=<half of RAM> when that
# works, otherwise under ulimit -v <half of RAM>.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)" || exit 2

STEP=""; ACCEPTANCE=0; MODE=full
while [ $# -gt 0 ]; do
  case "$1" in
    --step) STEP="${2:-}"; shift 2 ;;
    --acceptance) ACCEPTANCE=1; shift ;;
    --no-gpu) [ "$MODE" = full ] || { echo "verify.sh: --no-gpu and --cloud exclude each other" >&2; exit 2; }; MODE=no-gpu; shift ;;
    --cloud) [ "$MODE" = full ] || { echo "verify.sh: --no-gpu and --cloud exclude each other" >&2; exit 2; }; MODE=cloud; shift ;;
    *) echo "usage: verify.sh [--step ID] [--acceptance] [--no-gpu | --cloud]" >&2; exit 2 ;;
  esac
done
if [ -n "$STEP" ] && ! [[ "$STEP" =~ ^P[0-9]+-S[0-9]{2}$ ]]; then echo "verify.sh: --step needs an ID like P0-S04" >&2; exit 2; fi

OUT="evidence/${STEP:-full}"
RUN_DIR="$(mktemp -d "${TMPDIR:-/tmp}/std-verify.XXXXXX")"
export STD_TEST_RUN_DIR="$RUN_DIR"
export STD_TEST_SEED="${STD_TEST_SEED:-$(od -An -N4 -tu4 /dev/urandom | tr -d ' ')}"
trap 'rm -f "$RUN_DIR/secrets.txt"' EXIT
START="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
BRANCH="${GITHUB_HEAD_REF:-$(git rev-parse --abbrev-ref HEAD)}"
GUARD_ARGS=(); BASE=""
if [ "$MODE" = cloud ] || [ "$BRANCH" = impl/phases-0-3 ]; then
  BASE="$(git merge-base origin/main HEAD)" || { echo "verify.sh: no merge base with origin/main; run git fetch origin main" >&2; exit 2; }
  GUARD_ARGS=(--cloud "$BASE")
fi
echo "verify.sh: mode=$MODE step=${STEP:-none} seed=$STD_TEST_SEED run_dir=$RUN_DIR"

GUARDS=fail; LINT=skipped; PYTEST=skipped; DEFERRAL=skipped; SECRETS=skipped; MUTATION=skipped; ACCEPT=skipped
FULL_VERIFY=skipped

write_verify() {
  local status="$1"
  mkdir -p "$OUT/logs"
  for f in guards.log lint.log pytest.log junit.xml deferral.log mutation.log acceptance.log acceptance.xml \
           full_verify.log full_verify.xml; do
    [ -f "$RUN_DIR/$f" ] && cp "$RUN_DIR/$f" "$OUT/logs/$f"
  done
  STATUS="$status" START="$START" OUT="$OUT" STEP="$STEP" MODE="$MODE" BASE="$BASE" \
  GUARDS="$GUARDS" LINT="$LINT" PYTEST="$PYTEST" DEFERRAL="$DEFERRAL" SECRETS="$SECRETS" \
  MUTATION="$MUTATION" ACCEPT="$ACCEPT" ACCEPTANCE="$ACCEPTANCE" FULL_VERIFY="$FULL_VERIFY" \
  python3 - <<'PY'
import json, os, socket, subprocess, xml.etree.ElementTree as ET
from datetime import datetime, timezone
e, run = os.environ, os.environ["STD_TEST_RUN_DIR"]

def counts(path):
    c = {"tests": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0, "xfailed": 0}
    if not os.path.exists(path):
        return None
    for case in ET.parse(path).getroot().iter("testcase"):
        c["tests"] += 1
        if case.find("error") is not None: c["errors"] += 1
        elif case.find("failure") is not None: c["failed"] += 1
        elif (s := case.find("skipped")) is not None:
            c["xfailed" if s.get("type") == "pytest.xfail" else "skipped"] += 1
        else: c["passed"] += 1
    return c

facts = {}
fp = os.path.join(run, "facts.jsonl")
if os.path.exists(fp):
    for line in open(fp, encoding="utf-8"):
        f = json.loads(line)
        facts.setdefault(f["kind"], {})[f["key"]] = f["value"]
def load(p):
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None
sha = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
dirty = bool(subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True).stdout.strip())
suites = {"pytest": counts(os.path.join(run, "junit.xml"))}
if e["ACCEPTANCE"] == "1":
    suites["acceptance"] = counts(os.path.join(run, "acceptance.xml"))
if e["FULL_VERIFY"] != "skipped":
    suites["full_verify"] = counts(os.path.join(run, "full_verify.xml"))
totals = {k: sum((s or {}).get(k, 0) for s in suites.values()) for k in
          ("tests", "passed", "failed", "errors", "skipped", "xfailed")}
step = e["STEP"]
verify = {
    "step": step or "full", "status": e["STATUS"], "git_sha": sha, "worktree_dirty": dirty,
    "start": e["START"], "end": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "host": socket.gethostname(), "mode": e["MODE"], "no_gpu": e["MODE"] == "no-gpu",
    "cloud": e["MODE"] == "cloud", "guard_base": e["BASE"] or None,
    "seed": int(os.environ["STD_TEST_SEED"]),
    "stages": {k.lower(): e[k] for k in ("GUARDS", "LINT", "PYTEST", "DEFERRAL", "SECRETS", "MUTATION", "ACCEPT", "FULL_VERIFY")},
    "guards": load(os.path.join(run, "guards.json")),
    "suites": suites, "totals": totals,
    "images": facts.get("image", {}), "gpu_models": facts.get("gpu_models", {}),
    "deferred": load(os.path.join(run, "deferred.json")) or [],
    "mutation": load(os.path.join(e["OUT"], "mutation.json")) if step else None,
}
with open(os.path.join(e["OUT"], "verify.json"), "w", encoding="utf-8") as f:
    json.dump(verify, f, indent=2, sort_keys=True)
    f.write("\n")
PY
  echo "verify.sh: $status; wrote $OUT/verify.json"
}

# 1. guards
if bash scripts/guards/run_all.sh "${GUARD_ARGS[@]}" > "$RUN_DIR/guards.log" 2>&1; then GUARDS=pass; else
  cat "$RUN_DIR/guards.log"; write_verify failed; exit 1; fi
FAILED=0

# 2. lint and types
if { uv run --frozen ruff check . && uv run --frozen ruff format --check . && uv run --frozen mypy --strict src/; } > "$RUN_DIR/lint.log" 2>&1; then LINT=pass
else LINT=fail; FAILED=1; tail -40 "$RUN_DIR/lint.log"; fi

# 3. pytest
case "$MODE" in
  full) EXPR="not full_verify" ;;
  no-gpu) EXPR="not gpu and not full_verify" ;;
  cloud)
    EXPR="not gpu and not libpostal and not acceptance and not full_verify"
    if grep -qE '\*\*Argilla in cloud:\*\* no\b' docs/implementation/cloud/HANDOFF.md; then EXPR="$EXPR and not review and not review_browser"; fi ;;
esac
PATHS=(); for d in tests/contract tests/unit tests/property; do [ -d "$d" ] && PATHS+=("$d"); done
HALF_KB="$(awk '/MemTotal/ {print int($2/2)}' /proc/meminfo)"
# capped LOG CMD...: run CMD under the memory cap (G1), tee its output to $RUN_DIR/LOG; sets PRC.
capped() {
  local log="$1"; shift
  if command -v systemd-run >/dev/null 2>&1 && systemd-run --user --scope -q true >/dev/null 2>&1; then
    systemd-run --user --scope -q -p MemoryMax="${HALF_KB}K" "$@" 2>&1 | tee "$RUN_DIR/$log"; PRC=${PIPESTATUS[0]}
  else
    ( ulimit -v "$HALF_KB"; exec "$@" ) 2>&1 | tee "$RUN_DIR/$log"; PRC=${PIPESTATUS[0]}
  fi
}
capped pytest.log uv run --frozen pytest "${PATHS[@]}" -n auto --timeout 3600 --strict -rfEX \
  --junitxml="$RUN_DIR/junit.xml" -m "$EXPR"
if [ "$MODE" = cloud ] && [ -f "$RUN_DIR/junit.xml" ]; then
  PYTEST=$([ "$PRC" -eq 0 ] && echo pass || echo "failures (exit $PRC)")
  if python3 scripts/guards/check_cloud_deferred.py "$RUN_DIR/junit.xml" --json-out "$RUN_DIR/deferred.json" > "$RUN_DIR/deferral.log" 2>&1
  then DEFERRAL=pass; else DEFERRAL=fail; FAILED=1; fi
  cat "$RUN_DIR/deferral.log"
elif [ "$PRC" -eq 0 ]; then PYTEST=pass
else PYTEST="fail (exit $PRC)"; FAILED=1; fi

# skipped must be 0 (03 §8); an xfail of a pending step is not a skip
if [ -f "$RUN_DIR/junit.xml" ]; then
  SKIPPED="$(python3 -c 'import sys, xml.etree.ElementTree as ET; print(sum(1 for s in ET.parse(sys.argv[1]).getroot().iter("skipped") if s.get("type") != "pytest.xfail"))' "$RUN_DIR/junit.xml")"
  [ "$SKIPPED" = 0 ] || { echo "verify.sh: $SKIPPED tests skipped; skipped must be 0 (03 §8)"; FAILED=1; }
fi

# secret scan (02 §3.2): every secret the fixtures registered, in every log of this run
SECRETS=pass
if [ -f "$RUN_DIR/secrets.txt" ]; then
  while IFS= read -r s; do
    [ -z "$s" ] && continue
    if grep -rqF -- "$s" "$RUN_DIR"/*.log "$RUN_DIR"/*.xml evidence/ 2>/dev/null; then SECRETS=fail; fi
  done < "$RUN_DIR/secrets.txt"
fi
[ "$SECRETS" = pass ] || { echo "verify.sh: a test secret appears in a log or in evidence/ (02 §3.2); find and remove the leak"; FAILED=1; }

# 4. mutation gate
if [ -n "$STEP" ]; then
  if uv run --frozen python scripts/mutation_gate.py --step "$STEP" > "$RUN_DIR/mutation.log" 2>&1; then MUTATION=pass
  else MUTATION=fail; FAILED=1; fi
  tail -20 "$RUN_DIR/mutation.log"
fi

# 5. acceptance
if [ "$ACCEPTANCE" = 1 ]; then
  if uv run --frozen pytest tests/acceptance -m acceptance --strict --junitxml="$RUN_DIR/acceptance.xml" \
       > "$RUN_DIR/acceptance.log" 2>&1; then ACCEPT=pass; else ACCEPT=fail; FAILED=1; fi
  tail -20 "$RUN_DIR/acceptance.log"
fi

# 6. full_verify (#139): tests that run verify.sh themselves; the nested run skips this stage
if [ "$MODE" = full ] && [ -z "${STD_VERIFY_NESTED:-}" ]; then
  STD_VERIFY_NESTED=1 capped full_verify.log uv run --frozen pytest "${PATHS[@]}" --strict -rfEX \
    --junitxml="$RUN_DIR/full_verify.xml" -m full_verify
  if [ "$PRC" -eq 0 ]; then FULL_VERIFY=pass; else FULL_VERIFY="fail (exit $PRC)"; FAILED=1; fi
fi

# 7. evidence
if [ "$FAILED" -eq 0 ]; then write_verify passed; exit 0; fi
write_verify failed; exit 1
