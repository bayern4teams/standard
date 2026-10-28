# P0-S11 tests: failure reasons before the implementation (L3)

Run: `uv run pytest tests/contract/p0_s11 --runxfail -n 4` on the releases `cpe/2026-10-28`,
`linguist/2026-10-28`, `iso639_3/2026-07-22` and `psl/2026-10-28` (all four fetched in the cloud
with `std refdata fetch`; every source answered HTTP 200, no release is unreachable, no deferral).
Every test first checks its own oracle on the real file (the CPE keys and formatted strings, the
linguist aliases and Python's `python3`, the ISO 639-3 header, distinct Ids and the deu row, the
PSL ICANN rules for `co.uk`), which passed; each then fails on the missing behaviour. Under
`verify.sh --cloud --step P0-S11` the four tests are strict xfail (`P0-S11` in `tests/pending.txt`).

| Test | Failure (exception and message excerpt) | Reason class |
|---|---|---|
| T01 `test_P0_S11_T01_cpe_keys_and_one_concept_per_vendor_product` | `AssertionError: std refdata load --source cpe --version 2026-10-28 exited 1: error: no loader for cpe in this version. Fix: use one of cip2020, isced2011, ...` (after the feed passed: 1,864,201 names with the plan's keys, 153,260 distinct vendor:product pairs) | missing loader |
| T02 `test_P0_S11_T02_linguist_aliases_equal_the_yaml` | `AssertionError: std refdata load --source linguist --version 2026-10-28 exited 1: error: no loader for linguist in this version` (after the YAML passed: 836 keys, 435 aliases, Python lists python3) | missing loader |
| T03 `test_P0_S11_T03_iso639_deu_and_one_concept_per_row` | `AssertionError: std refdata load --source iso639_3 --version 2026-07-22 exited 1: error: no loader for iso639_3 in this version` (after the file passed: 7,927 rows, deu = German, ger/deu/de) | missing loader |
| T04 `test_P0_S11_T04_registered_domain_offline` | `AssertionError: standard.norm has no registered_domain(url) (10-phase-0.md P0-S11 T04; ...)`, `assert callable(None)` (after the PSL file passed: ICANN section, `co.uk` and `uk` rules). The network-less container part was run on its own: `network_mode none`, `NETWORK=none (gaierror)`, then `ImportError: cannot import name 'registered_domain' from 'standard.norm'` | missing function |

`bash scripts/verify.sh --cloud --step P0-S11` at f8e5b49 (after `git fetch origin main`, seed
3917667664): guards pass; pytest `343 passed, 21 xfailed` (7 P0-S08, 5 P0-S09, 5 P0-S10, 4 P0-S11,
counted in the JUnit XML), `check_cloud_deferred: OK (0 deferred)`,
`check_contract_ran: OK`; then exit 1 on `mutation_gate: FAIL: pyproject.toml [tool.mutmut]
pytest_add_cli_args_test_selection does not select the M tests P0-S11-T04 (03 §6)`. That selection
lives in `pyproject.toml`, which a `TEST` commit may not change (60-cloud-run.md §4); the
implementer adds T04 to it, as earlier steps with M tests did.
