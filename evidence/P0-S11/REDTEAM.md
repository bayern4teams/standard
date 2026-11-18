# REDTEAM P0-S11 (round 1)

Branch `impl/phases-0-3`, implementation head `0915799` (TEST) over `ff746ae` (IMPL). Probe file
`evidence/P0-S11/redteam/test_rt_p0s11.py` (committed `WIP REDTEAM P0-S11: ...`), run on the server
with `srv-test.sh`. Raw output: `evidence/P0-S11/redteam/raw_probe_run1.txt` (RT-S11-02..07),
`raw_probe_real.txt` (real releases). Graphs (#164): not used; the step is 4 small loaders and one
function, read as raw files (E4: no graph holds P0-S11 code at this head).

Environment notes (not findings): the server had 0.2 to 1.5 GB of 23 GB free (other agents).
`std refdata load --source cpe` was killed with exit 137 (OOM) twice in my runs, once inside
`T01 --n 3` and once inside my own probe. `cpe.products()` alone peaks at 931 MB RSS on the real
feed (probe `09.rss`); the full load (records, pydantic, staging) is more. A quiet-server peak
measurement is DEFERRED (local), see the last table.

## Verdict: PASS with findings (0 high, 3 medium, 6 low; 4 OWNER)

| ID | Attack | Result | Evidence |
|---|---|---|---|
| RT-ALL-01 | Re-run `tests/contract/p0_s11` and `tests/unit/test_refdata_cpe_psl.py` | PASS (T02-T06 and the unit tests: 25 passed; T01 see note) | `1 failed, 25 passed in 99.68s`; the 1 failed is T01: `std refdata load --source cpe ... exited 137` (OOM on a server with ~1 GB free). T01 rerun alone: see `RT-ALL-01b` |
| RT-ALL-01b | T01 alone, `-n 0` | DEFERRED (server) | queued behind the server's heavy-run lock for over 25 minutes without starting; not run. Command: `srv-test.sh rt11t01 -q -p no:randomly -n 0 tests/contract/p0_s11/test_p0_s11_loaders.py::test_P0_S11_T01_cpe_keys_and_one_concept_per_vendor_product` on a quiet server |
| RT-ALL-04 | Read the diff (`cpe.py`, `linguist.py`, `iso639_3.py`, `psl.py`, `norm.py`, `stage.py`, `pyproject.toml`) for stubs, dead code, silent `except` | PASS | no `except` in the four loaders; `ponytail:` comment in `iso639_3.py` names its limit (#212); `stage.py` adds `Parsed.counts` that PSL uses |
| RT-ALL-06 | Diff for `.pth`, `sitecustomize`, hooks, `[build-system]`, `[tool.uv]` | PASS | `pyproject.toml` changes: mypy override gets `yaml`, `[tool.mutmut]` gets T04 and T06; nothing runs at install or start |
| RT-S11-D1a | Own SQL/oracle on real data, claim "deprecated only if all names deprecated" | PASS | real feed 2026-11-04: names=1,867,872, products=153,304; the test's own reading (`split_cpe_fs`/`unquote_cpe`, not src) gives 3,049 all-deprecated pairs; the loader gives 3,049 and the same set (`09.cpe`). T01/T06 never checked status on the real feed |
| RT-S11-D1b | Own SQL on ISO 639-3, linguist, PSL real loads | PASS | ISO: 7,928 concepts = 7,928 rows, every row's code set and `Ref_Name` equal; linguist: 836 concepts, `type` attribute equal to the YAML for all 836; PSL: `counts.icann_rules=6948`, `private_rules=3448`, equal to my own line count between the markers (`08.*`) |
| RT-S11-03a | CPE pairs `("a","b:c")`, `("a:b","c")`, vendor `a\`, product `\x`, `-`/`-`, Unicode | PASS | 6 pairs give 6 distinct `external_id`s, `check_records` returns `[]` |
| RT-S11-03b | CPE title with a NUL character through `std refdata load` | PASS | exit not a crash, row not `active`, no traceback |
| RT-S11-04a | `registered_domain` with userinfo, `@`/`#`/`?` tricks, IPv4, IPv6, `localhost`, `""`, wildcard and exception rules, 100,000-label host | PASS for 14 of 18 | `https://example.co.uk@evil.com/` gives `evil.com`; `#@`, `?@`, `/@` variants give `evil.com`; wildcard `a.b.ck` gives `a.b.ck`, exception `www.ck` gives `www.ck`; the 100,000-label host takes 0.00 s. The 4 others are F4 to F6 |
| RT-S11-07a | ISO 639-3 CRLF, BOM, no final newline, whitespace-only codes, quoted names, duplicate `Id` | PASS | names and codes exact; duplicate `Id` gives `duplicate external_id` from `check_records` |
| RT-S11-06b | Data folder `d a#t?a%41é+x` (space, `#`, `?`, `%`, Unicode) | PASS | `registered_domain` = `example.co.uk` for 3,000 calls |
| RT-S11-05a | Newest psl release is `html`, empty, or has no `.dat`: use of a release the load would reject | FAIL (low) | F6 |
| RT-S11-02 | CPE titles where the version is not the last word | FAIL (medium, OWNER) | F1 |
| RT-S11-04b | `registered_domain` of a private-suffix tenant | FAIL (medium, OWNER) | F2 |
| RT-S11-04c | Letter case, whitespace, backslash in the URL | FAIL (low, OWNER) | F3, F4 |
| RT-S11-06a | Cost per call | FAIL (low) | F5 |
| RT-S11-03c | CPE product `_` | FAIL (low) | F7 |
| RT-S11-03d | CPE title with a lone surrogate through `std refdata load` | FAIL (low) | F8 |
| RT-S11-07b | linguist duplicate top-level key; `aliases:` with no value | FAIL (low) | F9 |

## Findings

**F1 (medium, OWNER).** The loader removes a title's last word only when it equals the CPE name's
version. The plan says the version is the title's last word. On the real feed 11,055 of 983,345
derived titles (1.1%) still end in a dotted number (`Adobe Acrobat 8.0` for a name with version
`8.0.0`, `Adobe Acrobat Reader 9.5.3`, `Adobe Flash Player 9.0`), and one product has 6,275
derived titles. Titles are untrusted names, so no wrong approval follows, but the names are noise
for later fuzzy and tier-1 steps. Plan text ("version is the title's last word") has two readings:
drop the last word always (except NA/ANY), or drop it only when equal to the name's version. A
product title with an update field also keeps it (`Acme Tool 1.2 Update 1`).
Reproducer: `pytest evidence/P0-S11/redteam/test_rt_p0s11.py::test_rt02_cpe_derived_title_with_more_than_the_version_after_the_name evidence/P0-S11/redteam/test_rt_p0s11.py::test_rt09_real_cpe_status_oracle_and_title_leak -s`.
Raw: `02.titles ['Acme Tool', 'Acme Tool 1.2 Update 1', 'Acme Tool 1.3-RC1', 'Acme Tool v1.4']`;
`09.cpe ... titles=983345 ending_in_dotted_number=11055`.
The contract test T06 cannot see this: every generated title is `<base> <version>` or `<base>`.

**F2 (medium, OWNER).** `registered_domain` uses only ICANN suffixes (tldextract default), so two
tenants of a private suffix get one domain: `foo.github.io` and `bar.github.io` both give
`github.io` (PSL has `github.io` in its private section; the loader counts 3,448 private rules
and then never uses them). `tier0._organization` approves when one candidate's `domain` attribute
equals `registered_domain(context.domain)`, and `ror.py` stores the same function's value, so an
organization context of `evil.github.io` agrees with a ROR organization on `uni.github.io`.
The plan does not say whether private rules count. Reproducer: `test_rt05_private_suffix_does_not_merge_two_tenants`.
Raw: `assert 'github.io' != 'github.io'`.

**F3 (low, OWNER).** The result keeps the URL's letter case: `https://WWW.Example.CO.UK/` gives
`Example.CO.UK`, and a context `domain` and a ROR website with different case then disagree
(recall loss, the safe direction). Leading or trailing whitespace gives `""` (`'  https://example.com  '`).
Reproducer: `test_rt04_registered_domain_hostile_urls`.

**F4 (low, OWNER).** `https://evil.com\@www.example.co.uk/` gives `example.co.uk` (the part after
the last `@` of the whole authority, backslash not a delimiter, as RFC 3986 and `urlsplit` read
it; browsers read `evil.com`). Only a hostile context value gets there.

**F5 (low).** `registered_domain` calls `Settings()` (reads and validates `.env`) and globs the
release folder on every call: 0.84 ms per call over 3,000 calls (`06.cost`). The ROR loader calls
it once per record (about 120,000), tier 0 once per organization value. Expect about 100 s of the
ROR load in this call alone. The extractor itself is cached.

**F6 (low).** The newest `releases/psl/*/MANIFEST.json` folder is used even when the PSL load
check would reject it. With a newer release whose file is an HTML page, empty, or missing,
`registered_domain` raises `ValueError: No tlds set` or `SuffixListNotFound: No remote Public
Suffix List found ...` instead of `PslError`; the first has no "Fix:" text (J11) and in the ROR
loader it surfaces as "cannot read the files of <ror folder>" (`parse_release` wraps any
exception). It never gives a silent wrong answer. #211 decides the folder rule, so only the
message is a defect. Reproducer: `test_rt05_newest_psl_release_that_the_load_would_reject`.

**F7 (low).** One CPE product whose name is only underscores (`acme:_`, valid in CPE 2.3) gives a
blank `cpe_derived_key`, and `check_records` then rejects the whole 153,000-product release
(`blank cpe_derived_key name of 'acme:_'`). No such product is in the current feed (T01 loads).
Reproducer: `test_rt03_cpe_product_of_only_underscores_does_not_reject_the_release`.

**F8 (low).** A title with a lone surrogate (JSON `"\ud800"`) makes `stage.create_stage` raise
`UnicodeEncodeError` in `hash_text`; the CLI exits 1 with a traceback and leaves the release in
status `staged` with empty counts, instead of a `rejected` release with a message. The code is in
`stage.py` (P0-S07), shared by every loader; this step's loaders pass the string through.
Hostile input only (LIMIT-like). A NUL character is handled. Reproducer:
`test_rt03_cpe_hostile_title_in_a_db_load_fails_cleanly[surrogate-...]`.

**F9 (low, LIMIT).** `languages.yml` with a duplicate top-level key loads 2 concepts for 3 key
lines (PyYAML keeps the last), silently; an `aliases:` key with no value raises `LoaderError` and
rejects the release. Neither is in the real file (T02 passes); both need a damaged upstream file.

## Test checks

- No assertion weaker than the plan, no skip, no copied value found in T01-T06; the expected counts
  come from the test's own reading of the files.
- Gap: no test covers a title whose last word is not the name's version (F1); no test covers
  letter case or private suffixes (F2, F3); `#263` "A cache keys on STD_DATA_DIR" is covered only
  by the implementer's unit test (the contract tests use child processes).
- C5: `pyproject.toml` mypy override comment says `approved=NOT YET` (existing pattern from P0-S07,
  now also for `yaml`).

## DEFERRED (local)

- Peak memory of the CPE load on a quiet machine (the server was out of memory):
  `/usr/bin/time -v uv run std refdata load --source cpe --version <date>` with `STD_DATA_DIR` set;
  the real feed has 1,867,872 names, `cpe.products()` alone peaks at 931 MB.
- RT-ALL-02 mutation gate with the `deep` profile: not run in this round; run
  `scripts/verify.sh --cloud --step P0-S11` (the implementer has not delivered a `verify.json`
  for the implementation head).
- ISO 639-3 retirements and name-index tests: not implemented, handoff 02 (#212).
