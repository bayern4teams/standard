#!/usr/bin/env bash
# usage: guardcase.sh <guard.py> <relpath> <label>   (file content on stdin); prints label rc and first finding
G="$1"; REL="$2"; LABEL="$3"
R="$(mktemp -d)"; git -C "$R" init -q; mkdir -p "$R/src/standard" "$R/tests/contract/p9_s99" "$R/tests/unit"
mkdir -p "$(dirname "$R/$REL")"; cat > "$R/$REL"
git -C "$R" add -A >/dev/null
OUT="$(python3 /home/user/standard/scripts/guards/$G --root "$R" 2>&1)"; RC=$?
echo "rc=$RC  $LABEL  | $(echo "$OUT" | grep -v '^$' | head -1 | sed "s#$R/##" | cut -c1-150)"
rm -rf "$R"
