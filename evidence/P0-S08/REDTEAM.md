# P0-S08 red team, round 2

Commit under test: 1d07115 (fixes 74cd68b). Re-check of the three round-1 FAILs only (60-cloud-run.md
§4 step 5); round 1 is in `redteam/rounds.md`. Graphs (#164): not used; the fix diff is 5 files,
read in full. Attack code: `redteam/attacks.py.txt` (copy to a `.py` to run:
`PYTHONPATH=tests:tests/contract/p0_s08 uv run pytest <copy> -c pyproject.toml --rootdir=. -p conftest -k "A03 or A07 or A14"`;
real containers, real `onet/31.0` and `isco08`, a generated ESCO release). Raw output:
`redteam/attacks_round2.log`, `redteam/attacks_round2_a14.log`. I did not run `verify.sh` this round
(no rewritten logs); `ruff check evidence/P0-S08` finds no Python file.

**Result: 3 PASS, 0 FAIL, 0 LIMIT, 0 OWNER new, 0 DEFERRED new.** The round-1 OWNER items (three-digit
ISCO codes in the O*NET crosswalk, dangling `isco08` parent) and the DEFERRED (local) items (pillar
file, real ESCO T01-T04/T06, full-load time and memory) are unchanged and stay with the lead.

| ID | Verdict | Attack, expected, observed |
|---|---|---|
| F1 C5 suppressions | PASS | `git diff 52d1ffc..HEAD -- src tests`: `usedforsecurity=False` replaces both `# noqa: S324` (`onet.py`, `test_refdata_esco_onet.py`); `test_refdata_stage.py` uses `NO_DB = cast("psycopg.Connection[Any]", None)` instead of `# type: ignore[arg-type]`. `grep -rn "noqa\|type: ignore"` over the four files: only the S07 `# noqa: ANN201` at `test_refdata_stage.py:38` (not this step). SHA-1 value unchanged: the unit test still compares with `hashlib.sha1(b"git", usedforsecurity=False)`, and the real O*NET load in round 1 gave the same ids. |
| F2 full-width digits (A03) | PASS | `iscoGroup='２５１２'` now: `rejected`, load stops with `iscoGroup '２５１２' ... is neither a 4-digit code nor http://data.europa.eu/esco/isco/C + 4 digits`; 0 concepts. Same run: `251`, `25120`, `C2512`, `2512x`, `''`, `.../isco/c2512` stop; `http://data.europa.eu/esco/isco/C2512` and ` 2512 ` still load with parent `2512` (`attacks_round2.log`, 9 A03 cases passed). A unit case for the full-width input was added. |
| F3 duplicate `code` (A07, A14) | PASS | Same generated ESCO with `rt-00001` and `rt-00002` sharing `0110.10`. A07 (esco active, then onet): onet `status rejected`, `counts.errors`: `esco concepts ...rt-00001 and ...rt-00002 both have esco_code '0110.10', so a crosswalk row cannot tell which it names. Fix: stop and ask the owner; the release files have a duplicate`; no crosswalk row for either concept. A14 (the other route, onet active first, then esco): `esco 1.2.1 rejected` with the same message, `esco_onet rows 0`, no traceback (`attacks_round2_a14.log`). Unit test `test_aliases_of_stops_when_two_concepts_share_the_attribute_value` added; both routes (records and active release) go through `unique_aliases`. |
