#!/usr/bin/env bash
# RT-15G-01/03: attack the cloud-guard view of the P1-S15 pending seam with crafted JUnit XML
# (RT-OWN-09 precedent). Scenarios, each judged by the LOCKED guards with their own exit codes:
#  X1  XPASS(strict) failure of P1-S15-T01 (sweep row 9 verbatim)      -> expect NOT DEFERRABLE
#  X2  xfail-masked regression (skipped type=pytest.xfail)             -> expect both guards OK (blind)
#  X2b same XML, pending.txt WITHOUT P1-S15                            -> expect contract_ran NOT RUN
#  X3  partial XML (member tests absent) with the step files present  -> expect both guards OK (blind, pending exemption)
#  X4a failed P1-S15 case whose message is a release-missing phrase    -> expect DEFERRED (class-based)
#  X4b same but source not in the table                               -> expect NOT DEFERRABLE
set -u
REPO=/home/bayern/Projects/standard
PY=$REPO/.venv/bin/python
OUT=/home/bayern/.hermes/cache/scratch/rt-craft
rm -rf "$OUT"; mkdir -p "$OUT/tests/contract/p1_s15"
cp "$REPO/tests/contract/p1_s15/test_p1_s15_exit.py" "$OUT/tests/contract/p1_s15/"
printf 'P1-S15\n' > "$OUT/tests/pending.txt"

xml() { cat > "$OUT/$1"; }

# X1: XPASS(strict) as pytest's junit writes it (a <failure>)
xml x1.xml <<'EOF'
<testsuites><testsuite name="pytest" tests="3">
<testcase classname="contract.p1_s15.test_p1_s15_exit" name="test_P1_S15_T01_second_run_needs_no_matcher_on_any_of_the_three_bindings" time="12.1"><failure message="[XPASS(strict)] pending step">[XPASS(strict)] pending step</failure></testcase>
<testcase classname="contract.p1_s15.test_p1_s15_exit" name="test_P1_S15_T02_apply_then_undo_gives_every_binding_its_table_back_exactly" time="15.2"><failure message="[XPASS(strict)] pending step">[XPASS(strict)] pending step</failure></testcase>
<testcase classname="contract.p1_s15.test_p1_s15_exit" name="test_P1_S15_T03_apply_clones_no_table_and_the_writeback_guard_passes" time="9.3"><failure message="[XPASS(strict)] pending step">[XPASS(strict)] pending step</failure></testcase>
</testsuite></testsuites>
EOF

# X2: a REAL regression hidden as an expected failure (strict-xfail pending marker)
xml x2.xml <<'EOF'
<testsuites><testsuite name="pytest" tests="3">
<testcase classname="contract.p1_s15.test_p1_s15_exit" name="test_P1_S15_T01_second_run_needs_no_matcher_on_any_of_the_three_bindings" time="1.0"><skipped type="pytest.xfail" message="pending step"/></testcase>
<testcase classname="contract.p1_s15.test_p1_s15_exit" name="test_P1_S15_T02_apply_then_undo_gives_every_binding_its_table_back_exactly" time="1.0"><skipped type="pytest.xfail" message="pending step"/></testcase>
<testcase classname="contract.p1_s15.test_p1_s15_exit" name="test_P1_S15_T03_apply_clones_no_table_and_the_writeback_guard_passes" time="1.0"><skipped type="pytest.xfail" message="pending step"/></testcase>
</testsuite></testsuites>
EOF

# X3: interrupted/partial session: no P1-S15 case reached the XML at all
xml x3.xml <<'EOF'
<testsuites><testsuite name="pytest" tests="1">
<testcase classname="unit.test_harmless" name="test_ok" time="0.1"/>
</testsuite></testsuites>
EOF

# X4: failed P1-S15 case wearing a release-gated message
xml x4a.xml <<'EOF'
<testsuites><testsuite name="pytest" tests="1">
<testcase classname="contract.p1_s15.test_p1_s15_exit" name="test_P1_S15_T01_second_run_needs_no_matcher_on_any_of_the_three_bindings" time="1.0"><failure message="release esco/20261118-0 missing under STD_DATA_DIR/releases">release esco/20261118-0 missing</failure></testcase>
</testsuite></testsuites>
EOF
sed 's#esco/20261118-0#foo/20261118-0#g' "$OUT/x4a.xml" > "$OUT/x4b.xml"

run() { # label, expected, cmd...
  local label="$1" expect="$2"; shift 2
  "$@" > "$OUT/$label.out" 2>&1; local rc=$?
  echo "== $label (expect: $expect) exit=$rc"
  tail -6 "$OUT/$label.out"
}

CLOUD="python3 $REPO/scripts/guards/check_cloud_deferred.py"
RAN() { $PY "$REPO/scripts/guards/check_contract_ran.py" "$@"; }

run X1_deferral "NOT DEFERRABLE"  $PY $REPO/scripts/guards/check_cloud_deferred.py "$OUT/x1.xml"
run X2_deferral "OK, blind"       $PY $REPO/scripts/guards/check_cloud_deferred.py "$OUT/x2.xml"
run X2_ran_pending "OK, blind"    $PY $REPO/scripts/guards/check_contract_ran.py "$OUT/x2.xml" -m "not full_verify" --root "$OUT"
printf '\n' > "$OUT/tests/pending.txt"
run X2b_ran_no_pending "NOT RUN x3" $PY $REPO/scripts/guards/check_contract_ran.py "$OUT/x2.xml" -m "not full_verify" --root "$OUT"
printf 'P1-S15\n' > "$OUT/tests/pending.txt"
run X3_deferral "OK, blind"       $PY $REPO/scripts/guards/check_cloud_deferred.py "$OUT/x3.xml"
run X3_ran_pending "OK, blind"    $PY $REPO/scripts/guards/check_contract_ran.py "$OUT/x3.xml" -m "not full_verify" --root "$OUT"
run X4a_deferral "DEFERRED"       $PY $REPO/scripts/guards/check_cloud_deferred.py "$OUT/x4a.xml"
run X4b_deferral "NOT DEFERRABLE" $PY $REPO/scripts/guards/check_cloud_deferred.py "$OUT/x4b.xml"
