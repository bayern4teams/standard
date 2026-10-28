# P0-S11 tests: failure reasons before the implementation (L3)

Round 2 (owner answers #205, #211-#213; 2026-10-28). Run: `uv run pytest tests/contract/p0_s11
--runxfail -n 3` on the releases `cpe/2026-10-28`, `linguist/2026-10-28`, `iso639_3/2026-07-22`
and `psl/2026-10-28`, fetched again in this container with `std refdata fetch` (all HTTP 200).
T05 and T06 use generated releases written by the test from the run seed (03 §9). Every test
first checks its own oracle (the real files for T01-T04, the generated files for T05-T06), which
passed; each then fails on the missing behaviour. Under `verify.sh --cloud --step P0-S11` the six
tests are strict xfail (`P0-S11` in `tests/pending.txt`).

Changes in this round: T01 only a comment (#213; the test already counted pairs after unescaping,
`-` included); T02, T03 unchanged (#213); T04 writes the app's `.env.example` with STD_DATA_DIR
set and cites #211; T05 and T06 are new; `MUTATE.txt` adds the cpe, linguist and psl loaders and
T06.

| Test | Failure (exception and message excerpt) | Reason class |
|---|---|---|
| T01 `test_P0_S11_T01_cpe_keys_and_one_concept_per_vendor_product` | `AssertionError: std refdata load --source cpe --version 2026-10-28 exited 1: error: no loader for cpe in this version. Fix: use one of cip2020, esco, ...` (after the feed passed its key and formatted-string checks) | missing loader |
| T02 `test_P0_S11_T02_linguist_aliases_equal_the_yaml` | `AssertionError: std refdata load --source linguist --version 2026-10-28 exited 1: error: no loader for linguist in this version` (after the YAML passed) | missing loader |
| T03 `test_P0_S11_T03_iso639_deu_and_one_concept_per_row` | `AssertionError: std refdata load --source iso639_3 --version 2026-07-22 exited 1: error: no loader for iso639_3 in this version` (after the file passed: deu = German, ger/deu/de) | missing loader |
| T04 `test_P0_S11_T04_registered_domain_offline` | `AssertionError: standard.norm has no registered_domain(url) (10-phase-0.md P0-S11 T04; ...)`, `assert callable(None)` (after the PSL file passed: ICANN section, `co.uk` and `uk` rules). The network-less container part, run on its own with the new `.env`: `network_mode none`, `NETWORK=none (gaierror)`, then `ImportError: cannot import name 'registered_domain' from 'standard.norm'` | missing function |
| T05 `test_P0_S11_T05_generated_psl_release_is_the_one_used` | `AssertionError: standard.norm has no registered_domain(url) (10-phase-0.md P0-S11 T04/T05, #211)`, `assert callable(None)` (after the generated lists passed: `uk` in both cases, `co.uk` only where intended) | missing function |
| T06 `test_P0_S11_T06_generated_releases_cpe_linguist_psl_rules` | `AssertionError: std refdata load --source cpe --version 2026-10-03 exited 1: error: no loader for cpe in this version` (the first of the three loads; after the generated PSL files passed their marker checks and the CPE statuses covered deprecated and active) | missing loader |
