#!/usr/bin/env bash
# Guard: locked test contracts stay untouched (03-test-strategy.md §4, 00-README stage 4). LOCKED.
#
# Branch mode (default; the branch is GITHUB_HEAD_REF in a pull request, else the current branch):
#   impl/<step>  fails on any change vs the merge base with <base> (default origin/main) under
#                tests/contract/, tests/support/, tests/conftest.py, tests/acceptance/, scripts/guards/,
#                scripts/verify.sh, scripts/mutation_gate.py, .github/ or the C4 guard run by
#                scripts/guards/run_all.sh, scripts/check_new_todos.sh with the scripts/source_globs.sh
#                it sources (RT-OWN-40), or the tooling that runs in the lead's sessions: .githooks/,
#                scripts/refresh_graphs.py, scripts/check_docs.sh, scripts/check_docs_line.sh (#149,
#                RT-OWN-41) (committed, staged, unstaged or untracked), and on any change
#                to tests/pending.txt other than deleting exactly the line <step>.
#                It also fails when the branch adds or changes pytest configuration (#145, RT-OWN-05:
#                a root conftest.py turned a failing contract test into a pass): a conftest.py outside
#                tests/unit/ and tests/property/; a pytest.ini, tox.ini or setup.cfg, and pytest 9.1's
#                other config files pytest.toml, .pytest.toml and .pytest.ini, in any folder (pytest
#                reads them in the rootdir it derives from its arguments, e.g. tests/); the
#                pytest settings of a pyproject.toml in any folder: its [tool.pytest] table (with
#                ini_options) and its pytest11 entry points ([project.entry-points.pytest11], or
#                [tool.poetry.plugins.pytest11]), plugins pytest loads by itself (RT-OWN-35); a .py
#                file in the repository root (setup.py); a .pth at any path, and any path with a
#                component named sitecustomize or usercustomize: a file with any extension (.py,
#                a sourceless .pyc) or a symlink of that name, or a folder of that name (a package)
#                (they run at interpreter start: src/ is on sys.path, and a build backend can
#                install a nested .pth into site-packages; RT-OWN-38, RT-OWN-38b, RT-OWN-39); the
#                [build-system] and [tool.uv] tables (with subtables) of a pyproject.toml (they decide
#                what an install runs; #148, RT-OWN-39b). Other pyproject.toml tables stay free. A
#                new pyproject.toml counts as a change from none, except the [tool.pytest],
#                [build-system] and [tool.uv] tables of the root pyproject.toml when it did not exist
#                before (IMPL P0-S01 creates it, 10-phase-0.md; RT-OWN-34). It also fails when a .py
#                file under tests/ binds pytest_plugins at module level (03 §11, RT-OWN-42).
#   test/<step>  fails on any change under src/.
#
# Cloud mode (--cloud <base>, 60-cloud-run.md §4, #132): checks every commit in <base>..HEAD by its
# subject prefix and the paths it changes; a root commit by every file it adds. A WIP TEST, WIP IMPL
# or WIP REDTEAM commit is checked as its role's commit (#158). A REDTEAM commit may change only
# evidence/<step>/REDTEAM.md, evidence/<step>/redteam/** and evidence/<step>/progress.md (#165). An IMPL commit may
# not add or change pytest configuration or pytest_plugins (as in the impl/* mode above, #145). A merge commit may
# not carry changes of its own: its tree must equal `git merge-tree` of its two parents (git 2.38 or
# later), so it brings only changes of checked commits or of main (RT-OWN-27). An
# uncommitted change (staged, unstaged or untracked) to a locked path, to tests/pending.txt or to a
# plan file fails too: a cloud run proves committed work only (RT-OWN-06). So does an uncommitted
# .py file under tests/ that binds pytest_plugins (RT-OWN-51); other uncommitted files under tests/
# stay free.
#
# Paths are read NUL-separated (git -z), so a path git would quote (non-ASCII, quotes, newlines) is
# matched as itself (RT-OWN-04).
#
# Usage: check_contract_untouched.sh [--base REF] | --cloud <base>
# --cloud or --base without its ref exits 2 with "needs a base commit" (#199).
set -uo pipefail
cd "$(git rev-parse --show-toplevel)" || exit 2

LOCKED_RE='^(tests/contract/|tests/support/|tests/conftest\.py$|tests/acceptance/|scripts/guards/|scripts/verify\.sh$|scripts/mutation_gate\.py$|scripts/check_new_todos\.sh$|scripts/source_globs\.sh$|\.github/|\.githooks/|scripts/refresh_graphs\.py$|scripts/check_docs\.sh$|scripts/check_docs_line\.sh$)'
NEVER_RE='^(docs/implementation/[^/]+\.md|docs/design\.md|docs/decision-log\.md|AGENTS\.md)$'
IMPL_EXTRA_RE='^(\.claude/|\.mcp\.json$|scripts/cloud_setup\.sh$|docs/implementation/cloud/)'
STEP_RE='P[0-9]+-S[0-9]{2}'
CONFTEST_RE='(^|/)conftest\.py$'
CONFTEST_FREE_RE='^tests/(unit|property)/'
PYTEST_FILE_RE='(^|/)(pytest\.ini|\.pytest\.ini|pytest\.toml|\.pytest\.toml|tox\.ini|setup\.cfg)$'
ROOT_CODE_RE='^[^/]+\.py$'
START_CODE_RE='(^|/)([^/]+\.pth|(sitecustomize|usercustomize)(\.[^/]*)?)$|(^|/)(sitecustomize|usercustomize)/'
PYPROJECT_RE='(^|/)pyproject\.toml$'

MODE=branch; BASE_REF=origin/main; CLOUD_BASE=""
while [ $# -gt 0 ]; do
  # #199: without the ref, `shift 2` cannot shift and the loop would never end
  if [[ "$1" == --cloud || "$1" == --base ]] && [ $# -lt 2 ]; then
    echo "check_contract_untouched: $1 needs a base commit. Fix: name one, for example $1 \"\$(git merge-base origin/main HEAD)\" (60-cloud-run.md §4)." >&2
    exit 2
  fi
  case "$1" in
    --cloud) MODE=cloud; CLOUD_BASE="${2:-}"; shift 2 ;;
    --base) BASE_REF="${2:-}"; shift 2 ;;
    *) echo "usage: $0 [--base REF] | --cloud <base>" >&2; exit 2 ;;
  esac
done

FAIL=0
fail() { echo "  $*"; FAIL=1; }

# pytest configuration and interpreter-start files an implementation may not add or change (#145);
# pyproject.toml separately.
pytest_config_path() {
  { [[ "$1" =~ $CONFTEST_RE ]] && ! [[ "$1" =~ $CONFTEST_FREE_RE ]]; } || [[ "$1" =~ $PYTEST_FILE_RE ]] || [[ "$1" =~ $ROOT_CODE_RE ]] || [[ "$1" =~ $START_CODE_RE ]]
}
# pytest_settings [plugins] < pyproject.toml: its locked settings as canonical JSON, the pytest11
# entry points and (without "plugins") the [tool.pytest], [build-system] and [tool.uv] tables.
pytest_settings() {
  python3 -c 'import json, sys, tomllib
try:
    t = tomllib.loads(sys.stdin.read())
    tool = t.get("tool", {})
    out = {
        "project.entry-points.pytest11": t.get("project", {}).get("entry-points", {}).get("pytest11"),
        "tool.poetry.plugins.pytest11": tool.get("poetry", {}).get("plugins", {}).get("pytest11"),
    }
    if sys.argv[1:] != ["plugins"]:
        out["tool.pytest"] = tool.get("pytest")
        out["build-system"] = t.get("build-system")
        out["tool.uv"] = tool.get("uv")
    print(json.dumps(out, sort_keys=True))
except Exception as e:
    print("unreadable:", e)' "$@"
}
# pytest_settings_changed <old blob> <new blob or file> <path>: 0 when the pytest settings of a
# pyproject.toml differ. A missing old version is an empty file, except for the [tool.pytest],
# [build-system] and [tool.uv] tables of the root pyproject.toml (see the header); a missing new
# version is a deletion, a change.
pytest_settings_changed() {
  local old new part=all
  if git cat-file -e "$1" 2>/dev/null; then old="$(git show "$1" | pytest_settings)"
  else
    [ "$3" = pyproject.toml ] && part=plugins
    old="$(pytest_settings "$part" < /dev/null)"
  fi
  if [ -f "$2" ]; then new="$(pytest_settings "$part" < "$2")"
  elif git cat-file -e "$2" 2>/dev/null; then new="$(git show "$2" | pytest_settings "$part")"
  else new=deleted; fi
  [ "$old" != "$new" ]
}
# plugins_binding < file.py: prints why, when the module binds the name pytest_plugins outside
# function and class bodies (any assignment form, an import), or cannot be parsed. A new pytest
# plugin needs a TEST commit (03 §11, RT-OWN-42). Comments and strings do not count (ast).
plugins_binding() {
  python3 -c 'import ast, sys
try:
    tree = ast.parse(sys.stdin.read())
except (SyntaxError, ValueError) as e:
    print("cannot parse (" + str(getattr(e, "msg", e)) + ")")
    sys.exit()
todo = list(ast.iter_child_nodes(tree))
while todo:
    n = todo.pop()
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
        continue
    store = isinstance(n, ast.Name) and n.id == "pytest_plugins" and isinstance(n.ctx, ast.Store)
    if store or (isinstance(n, ast.alias) and (n.asname or n.name.split(".")[0]) == "pytest_plugins"):
        print(f"line {n.lineno}: module-level pytest_plugins")
        sys.exit()
    todo.extend(ast.iter_child_nodes(n))'
}

# pending.txt line changes in a diff: prints "+line" / "-line" for each added / removed line.
pending_changes() { git diff --no-color -U0 "$@" -- tests/pending.txt | grep -E '^[+-]' | grep -vE '^(\+\+\+|---)' | sed -E 's/[[:space:]]+$//'; }

if [ "$MODE" = branch ]; then
  BRANCH="${GITHUB_HEAD_REF:-$(git rev-parse --abbrev-ref HEAD)}"
  if [ "$BRANCH" = impl/phases-0-3 ]; then
    echo "check_contract_untouched: the cloud work branch is checked with --cloud <base> (60-cloud-run.md §4)"
    exit 2
  fi
  MB="$(git merge-base "$BASE_REF" HEAD 2>/dev/null)" || { echo "check_contract_untouched: no merge base with $BASE_REF; fetch it (git fetch origin main)"; exit 2; }
  CHANGED=(); while IFS= read -r -d '' f; do CHANGED+=("$f"); done < <(
    { git diff -z --name-only --no-renames "$MB"; git ls-files -z --others --exclude-standard; } | sort -zu)
  case "$BRANCH" in
    impl/*)
      STEP="${BRANCH#impl/}"
      echo "check_contract_untouched: branch $BRANCH (step $STEP) vs $BASE_REF"
      for f in "${CHANGED[@]}"; do
        if [[ "$f" =~ $LOCKED_RE ]]; then fail "$f: locked path changed on an impl branch"
        elif pytest_config_path "$f"; then fail "$f: pytest configuration or interpreter-start file added or changed on an impl branch (#145)"
        elif [[ "$f" =~ $PYPROJECT_RE ]] && pytest_settings_changed "$MB:$f" "$f" "$f"; then
          fail "$f: its pytest settings ([tool.pytest], pytest11 entry points) or build settings ([build-system], [tool.uv]) added or changed on an impl branch (#145, #148)"
        elif [[ "$f" == tests/*.py ]] && [ -f "$f" ] && R="$(plugins_binding < "$f")" && [ -n "$R" ]; then
          fail "$f: $R on an impl branch; a new pytest plugin needs a TEST commit (03 §11, RT-OWN-42)"
        fi
      done
      CH="$(pending_changes "$MB")"
      if [ -n "$CH" ] && [ "$CH" != "-$STEP" ]; then
        fail "tests/pending.txt: the only allowed change is deleting the line $STEP; found: $(echo "$CH" | tr '\n' ' ')"
      fi
      ;;
    test/*)
      echo "check_contract_untouched: branch $BRANCH vs $BASE_REF"
      for f in "${CHANGED[@]}"; do
        if [[ "$f" == src/* ]]; then fail "$f: a test branch may not change src/"; fi
      done
      ;;
    *)
      echo "check_contract_untouched: OK (branch $BRANCH is neither impl/* nor test/*: nothing to check)"
      exit 0 ;;
  esac
  if [ "$FAIL" -ne 0 ]; then
    echo "check_contract_untouched: FAIL. Fix: revert those changes; a contract change goes through a test branch and the owner."
    exit 1
  fi
  echo "check_contract_untouched: OK"
  exit 0
fi

# ---- cloud mode
if [ -z "$CLOUD_BASE" ] || ! git rev-parse --verify -q "$CLOUD_BASE^{commit}" >/dev/null; then
  echo "check_contract_untouched: --cloud needs a base commit (git merge-base origin/main HEAD)"; exit 2
fi
# Owner-approved per-commit exceptions (append-only named-sha list, owner 2026-12-03,
# EXECUTE-2026-12-03 §3.3; format documented in the file itself). Every commit not named there is
# checked by the full rule; a `subject` entry only names the role/step of a subject that carries an
# extra "[skip ci]" marker (its paths are still checked as that role); a `path` entry exempts one
# approved path of one commit (the C5 pattern of 37a0f05). The rule itself is unchanged.
ALLOW_FILE="scripts/guards/commit-allowlist.txt"
# allow subject <full-sha>: prints "<ROLE> <STEP>" when the sha is subject-allowlisted, else nothing.
# allow path <full-sha> <rel-path>: exit 0 when that exact (sha, path) pair is listed.
allow() {
  [ -f "$ALLOW_FILE" ] || return 1  # no allow file = nothing allowed (a missing file must not
  # silently allow every path: RT-OWN-T12 found the fail-open `return 0` killed cloud detection)
  if [ "$1" = subject ]; then
    awk -v s="$2" '$1==s && $2=="subject" {print $3" "$4; exit}' "$ALLOW_FILE"
  else
    grep -qF "$2 path $3" "$ALLOW_FILE"
  fi
}
echo "check_contract_untouched: cloud mode, commits $CLOUD_BASE..HEAD"
EMPTY_TREE="$(git hash-object -t tree /dev/null)"
for c in $(git rev-list --reverse "$CLOUD_BASE..HEAD"); do
  SUBJ="$(git log -1 --format=%s "$c")"
  TAG="$(git rev-parse --short "$c") $SUBJ"
  read -r -a PARENTS <<< "$(git rev-list --parents -n 1 "$c")"; PARENTS=("${PARENTS[@]:1}")
  if [ "${#PARENTS[@]}" -gt 1 ]; then
    # A merge may only combine its parents: its tree must be git's own merge of them, so every
    # change it brings is a change of a checked commit of this range or of main (<base>'s
    # history). `diff-tree --cc` hid a path whose result equals one parent (RT-OWN-27).
    if [ "${#PARENTS[@]}" -gt 2 ]; then fail "$TAG: octopus merge (merge one branch at a time)"; continue; fi
    MT="$(git merge-tree --write-tree --no-messages "${PARENTS[@]}" 2>&1)"; MRC=$?
    if [ "$MRC" -gt 1 ]; then
      fail "$TAG: git merge-tree cannot merge its parents (unrelated histories, or git older than 2.38): ${MT%%$'\n'*}"; continue
    fi
    OWN="$(git diff-tree -z --name-only -r --no-renames "${MT%%$'\n'*}" "$c" | tr '\0' ' ')"
    [ -n "$OWN" ] && fail "$TAG: merge commit with changes of its own (edits or conflict resolutions): $OWN"
    continue
  fi
  # --root: a root commit lists every file it adds (RT-OWN-27)
  FILES=(); while IFS= read -r -d '' f; do FILES+=("$f"); done < <(git diff-tree -z --root --no-commit-id --name-only -r --no-renames "$c")
  KIND=""; STEP=""
  # a WIP commit may change what its role's commit may (#158)
  if [[ "$SUBJ" =~ ^(WIP\ )?(TEST|IMPL|REDTEAM)\ ($STEP_RE): ]]; then KIND="${BASH_REMATCH[2]}"; STEP="${BASH_REMATCH[3]}"
  elif [[ "$SUBJ" =~ ^ACCEPT\ ($STEP_RE): ]]; then KIND=ACCEPT; STEP="${BASH_REMATCH[1]}"
  elif [[ "$SUBJ" =~ ^LEAD: ]]; then KIND=LEAD
  elif ALW="$(allow subject "$c")" && [ -n "$ALW" ]; then KIND="${ALW%% *}"; STEP="${ALW##* }" # allowlisted legacy "[skip ci]" subject (owner 2026-12-03)
  else fail "$TAG: subject has no allowed prefix (TEST/IMPL/REDTEAM <step>:, WIP TEST/WIP IMPL/WIP REDTEAM <step>:, ACCEPT <step>:, LEAD:; 60-cloud-run.md §4)"; continue
  fi
  PENDING_CHANGED=0
  for f in "${FILES[@]}"; do
    [ "$f" = tests/pending.txt ] && PENDING_CHANGED=1
    if allow path "$c" "$f"; then continue; fi # one owner-named (sha, path) exception (allow file header)
    if [[ "$f" =~ $NEVER_RE ]]; then fail "$TAG: $f may not change in a cloud run (plans, design, decision log, AGENTS.md)"; continue; fi
    case "$KIND" in
      TEST)
        ok=0
        [[ "$f" == tests/* ]] && ok=1
        [ "$f" = "evidence/$STEP/TESTS_FAIL.md" ] && ok=1
        [ "$f" = "evidence/$STEP/progress.md" ] && ok=1
        if [ "$STEP" = P0-S01 ] && [[ "$f" =~ ^(scripts/guards/|scripts/verify\.sh$|scripts/mutation_gate\.py$|\.github/workflows/tests\.yml$) ]]; then ok=1; fi
        [ "$ok" -eq 1 ] || fail "$TAG: a TEST commit may not change $f (it may change tests/, evidence/$STEP/TESTS_FAIL.md and evidence/$STEP/progress.md; move the rest to a commit of the role that owns it)" ;;
      IMPL)
        if [ "$f" = tests/pending.txt ]; then :
        # C5 exception (#151): commit 37a0f05 (WIP IMPL P0-S01, 2026-10-21) may change
        # scripts/refresh_graphs.py; its other paths and every other commit stay checked.
        # reason: ruff formatting and two lint fixes made before the #149 lock existed;
        # approved: owner, 2026-10-24 (#151); review: 2027-04-24.
        elif [ "$c" = 37a0f0506427c86fe34ad9e456360e37d26b3b1d ] && [ "$f" = scripts/refresh_graphs.py ]; then :
        elif [[ "$f" =~ $LOCKED_RE ]] || [[ "$f" =~ $IMPL_EXTRA_RE ]]; then fail "$TAG: an IMPL commit may not change $f"
        elif pytest_config_path "$f"; then fail "$TAG: an IMPL commit may not add or change pytest configuration or interpreter-start file $f (#145)"
        elif [[ "$f" =~ $PYPROJECT_RE ]] && pytest_settings_changed "${PARENTS[0]:-$EMPTY_TREE}:$f" "$c:$f" "$f"; then
          fail "$TAG: an IMPL commit may not add or change the pytest settings ([tool.pytest], pytest11 entry points) or build settings ([build-system], [tool.uv]) of $f (#145, #148)"
        elif [[ "$f" == tests/*.py ]] && git cat-file -e "$c:$f" 2>/dev/null && R="$(git show "$c:$f" | plugins_binding)" && [ -n "$R" ]; then
          fail "$TAG: an IMPL commit may not define pytest_plugins in $f ($R); a new pytest plugin needs a TEST commit (03 §11, RT-OWN-42)"
        fi ;;
      REDTEAM)
        # #165: the report, its raw outputs and the progress file; never verify.json or TESTS_FAIL.md
        [[ "$f" == "evidence/$STEP/REDTEAM.md" || "$f" == "evidence/$STEP/redteam/"* || "$f" == "evidence/$STEP/progress.md" ]] \
          || fail "$TAG: a REDTEAM commit may change only evidence/$STEP/REDTEAM.md, evidence/$STEP/redteam/ and evidence/$STEP/progress.md, not $f (put raw outputs under evidence/$STEP/redteam/; #165)" ;;
      ACCEPT)
        [[ "$f" == docs/implementation/cloud/* || "$f" == "evidence/$STEP/"* ]] || fail "$TAG: an ACCEPT commit may not change $f" ;;
      LEAD)
        [[ "$f" == docs/implementation/cloud/* || "$f" == evidence/* ]] || fail "$TAG: a LEAD commit may not change $f" ;;
    esac
  done
  if [ "$PENDING_CHANGED" -eq 1 ]; then
    CH="$(pending_changes "${PARENTS[0]:-$EMPTY_TREE}" "$c")"
    case "$KIND" in
      TEST) [ "$CH" = "+$STEP" ] || fail "$TAG: a TEST commit may only add the line $STEP to tests/pending.txt; found: $(echo "$CH" | tr '\n' ' ')" ;;
      IMPL) [ "$CH" = "-$STEP" ] || fail "$TAG: an IMPL commit may only delete the line $STEP from tests/pending.txt; found: $(echo "$CH" | tr '\n' ' ')" ;;
    esac
  fi
done
# uncommitted changes: a cloud run proves committed work only (RT-OWN-06)
while IFS= read -r -d '' f; do
  if [[ "$f" =~ $LOCKED_RE ]] || [[ "$f" =~ $NEVER_RE ]] || [ "$f" = tests/pending.txt ] || pytest_config_path "$f"; then
    fail "working tree: $f has an uncommitted change (commit it under its prefix, or revert it)"
  elif [[ "$f" =~ $PYPROJECT_RE ]] && pytest_settings_changed "HEAD:$f" "$f" "$f"; then
    fail "working tree: $f has an uncommitted change of its pytest or build settings (commit it under its prefix, or revert it)"
  elif [[ "$f" == tests/*.py ]] && [ -f "$f" ] && R="$(plugins_binding < "$f")" && [ -n "$R" ]; then
    fail "working tree: $f: $R, uncommitted; a new pytest plugin needs a TEST commit (03 §11, RT-OWN-42, RT-OWN-51): commit it as TEST <step>, or revert it"
  fi
done < <({ git diff -z --name-only --no-renames HEAD; git ls-files -z --others --exclude-standard; } | sort -zu)
if [ "$FAIL" -ne 0 ]; then
  echo "check_contract_untouched: FAIL. Fix: split the commit so each prefix changes only its paths (60-cloud-run.md §4); a plan change is an owner question."
  exit 1
fi
echo "check_contract_untouched: OK"
