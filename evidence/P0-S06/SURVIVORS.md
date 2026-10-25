# P0-S06 surviving mutants (03 §6)

Neither listed module is core, so the gate asks for a kill rate of 0.75 and does not require each survivor
to be named. The classes below say why the survivors of `src/standard/refdata/fetch.py` (kill rate in
`mutation.json`) survive. Module `sources.py` has one function (`Source.__post_init__`); all its mutants
are killed.

| Class | Example mutant | Why it survives |
|---|---|---|
| Header names in another case | `"Range"` becomes `"range"` | HTTP header names are case-insensitive, so the change is equivalent. |
| Text encoding arguments | `encoding="utf-8"` becomes `"UTF-8"` | Equivalent; the files are ASCII-safe JSON and checksums. |
| Server errors 429 and 5xx in `_attempt` | `>= 500` becomes `> 500` | Only a server that answers 429 or 5xx on demand reaches them. The step forbids fake servers (00-README), and no server of reference-data-setup §4 does it on request. The retry policy itself is checked by `test_retry_policy_is_five_retries_with_backoff`. |
| The `github_release` probe (`latest_tag`) | `releases/latest` URL text | `api.github.com` answers 403 from the cloud (2026-10-25), so no test can reach it; `tag_has_version` is tested alone. Run it on the owner's machine. |
| Probe fallbacks | `"-"` becomes `"XX-XX"` for a listing without the file | Needs a listing that lacks the first file; GeoNames lists it. |
| `size_unknown` warning text | key `"event"` becomes `"EVENT"` | The test checks the whole JSON object for the Eurostat case; the remaining survivors are text variants of messages that no test compares in full (`check` and `fetch` network-error texts). |
| Sorting and glob details of `latest_local` | `*/MANIFEST.json` variants | Tests use folders at the same depth; a deeper glob finds nothing more. |
