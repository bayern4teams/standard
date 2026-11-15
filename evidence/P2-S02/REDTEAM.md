# P2-S02 red team, round 1

Branch impl/phases-0-3 at 8929b76 (IMPL), probes committed at the head (`7581e1e`). Tests and
probes ran only on the server clone through `srv-test.sh` (no `verify.sh`, no mutation gate, no push:
lead override). Graphs: not used (3 small modules, read directly). Probes:
`evidence/P2-S02/redteam/test_rt_p2s02.py`; raw output: `redteam/raw/probes_run1.log` (101 `RT`
lines) and `redteam/raw/step_check_run1.log`. The probes' "endpoint" is a stdlib `http.server`
started in the probe (records what the client sends, answers what the probe says). It is a
simulated endpoint, not the owner's GPU server; the live LLM was never called by a probe.

Re-run (I4): `srv-test.sh p2s02-rt-1 -q -p no:randomly -n 4 tests/contract/p2_s02 tests/contract/p2_s01
tests/unit` gave `4 failed, 512 passed in 49.32s`, as claimed. The 4 failures are T01, T02, T04, T06,
each "GPU endpoint ... unreachable or not configured" (embed, rerank, rerank, decision): the owner
scope stated in the task, accepted. Guards locally: `run_all.sh --cloud` 8 of 8 pass. `ruff check`
and `ruff format --check` on `src/standard/models`, `cli.py` and the two unit test files: clean.
`mypy` is not installed locally (not run).

**Verdict round 1: FAIL.** One listed attack gets through (RT-RULE-05, an unconfirmed binding is
processed: S02-RT1). Two more MEDIUM/LOW code findings and three LOW test/cleanup findings. The
request shapes, retry/queue mechanics and secret handling hold.

## Attacks

| ID | Attack | Result | Excerpt (own probe on the server) |
|---|---|---|---|
| RT-A1 | `embed`: path, body keys, `encoding_format`, `index` order, Authorization | PASS | `body={'model': 'em', 'input': [...], 'encoding_format': 'float'}`; server answered indexes 2,1,0 -> out `[[0.0],[1.0],[2.0]]`; `auth='Bearer <key>'` True |
| RT-A2 | `rerank`: body, `top_n`, score order | PASS | `body={..., 'top_n': 3}`; server answered sorted by score -> `scores=[1.0, 3.0, 2.0]` in document order |
| RT-A3 | chat: `temperature 0` and `seed 0` always; both structured forms; engine detected once | PASS | `'temperature': 0, 'seed': 0` with and without schema; vLLM `{'type':'json_schema','json_schema':{'name':'answer','schema':..}}`; llama.cpp `{'type':'json_schema','schema':..}`; `GET /models count=1` over 2 schema chats |
| RT-A4 | System-One: body and `answers[id].probabilities`; trailing slash in the URL | PASS | `body={'model':'dm','state':..,'questions':[..]}`, out `{'q1': {'yes': 0.7, 'no': 0.3}}`, path `/systemone` |
| RT-A5 | timeouts from settings; no key -> no header | PASS | `connect=3.0 read=7.0 write=7.0 pool=7.0` for settings 3 and 7; `no key configured -> auth header None` |
| RT-A6 | `models`: "endpoint serves <ids>, expected <model>"; unknown role; empty URL | PASS | `ModelError: endpoint serves m, expected other. Fix: set STD_LLM_MODEL in .env ...`; role `nope` and unset `rerank` URL: `no endpoint for role ... Fix: set STD_..._URL` |
| RT-A7 | `health`: `/health` 200; 404 then `/models`; both 500; closed port | PASS | `[health 200]`, `[GET /health, GET /models]` True, both500 False, closed port False |
| RT-B1 | which statuses retry | FAIL | 400 401 403 404 408 422 501: no retry (right). 429 500 502 503 504: retry (right). **505 507 508 511 520 522 524 529: NO-RETRY(ModelError)**; plan says "HTTP 429 and 5xx". Run through `send`: `HTTP 507: requests=1 ... RAISED ModelError`, `HTTP 529: requests=1`: S02-RT2 |
| RT-B2 | backoff bounds and 60 s cap | PASS | `n=1..12 x 2000 seeds: 0 outside [min(60, base*2^(n-1)*0.5), min(60, ..*1.5)]`. Edge: `backoff(1100)` raises `OverflowError` (LIMIT, below) |
| RT-B3 | retry count, events, queue, exit 0, real timing | PASS | HTTP 429 and 500, MAX_RETRIES=2: `requests=3 retry_ev=2 queue_ev=1 queue_rows=3`; gaps `[1.17, 2.74]` and `[1.32, 1.9]` (inside 0.5-1.5 and 1-3); closed port: `took 3.50s`, 2 `gpu.retry` (payload `{"role":"llm","retry":1|2}`), queue `(attempts 2, 'tier3', 'gpu_unavailable', next_try_at<=now True)`; 503 then 200: `3 values sent`, `retry_ev=1 queue_ev=0`; CLI closed port: exit 0 |
| RT-B4 | 4xx and 501 are not queued; no half state | PASS | 400/401/501: `requests=1 retry_ev=0 queue_ev=0 queue_rows=0`, `ModelError ... Fix: check STD_LLM_MODEL and STD_GPU_API_KEY`; 503,503,400: `retry_ev=2 queue_ev=0 queue_rows=0` (events kept, nothing queued, error raised) |
| RT-C1 | secrets: key and URL in output, events, queue rows, traceback | PASS | probe key `KEYSECRET...` and URL token in 7 CLI cases (closed port, 503 whose body echoes both, bad ipv6, bad port, ftp, no scheme, userinfo): `leak_in_output=[]` each; `DB scan of decision_event + work_queue (7467 chars): key=False url_token=False` |
| RT-C2 | duplicates on a second run, concurrent runs, hostile values | PASS | after 3 failing runs: `[(3, 6, 3)]` = 3 rows, 3 distinct values (no duplicates); 6 concurrent sends of 50 values: `errors=[] queue rows=(50, 50, ...) queue_events=6`; 8 hostile values (SQL, newline, emoji, `$$`, 5000 chars) reach the endpoint byte-exact (`True`) and queue 8 rows, `work_queue` intact |
| RT-D1 | RT-RULE-05: `std model send` on an unconfirmed binding | FAIL | `status=suggested: send returned '2 values sent to the llm endpoint'; endpoint got 1 request(s): {... 'content': 'v0\nv1' ...}`; same for `rejected`; closed port: `'2 values queued as gpu_unavailable ...'; queue rows=[(2,)]`: S02-RT1 |
| RT-D2 | odd 200 bodies | FAIL | `chat {} -> KeyError 'choices'`; `choices=[] -> IndexError`; `embed {} -> KeyError 'data'`; `models data[] without id -> KeyError`; **`embed data=[] -> []`, `embed 1 of 3 -> [[1.0]]`**; via `send`: `embed returns 0 vectors for 3 values: send says '3 values sent to the embed endpoint'`; CLI `bad ipv6`: `exit=1 traceback=True ... httpx.InvalidURL`: S02-RT3 |
| RT-D3 | concurrency cap | FAIL (edge) | 8 threads, `STD_GPU_MAX_CONCURRENCY=2`: `server peak in flight=2` (the semaphore works). `=0`: `finished within 4 s? False` (hangs forever); `=-1`: raw `ValueError: semaphore initial value must be >= 0`: S02-RT4 |
| RT-D4 | the step's thread pool | OWNER | none in `src/standard/models/`; only a per-URL `threading.Semaphore`; no caller uses threads. See "Deferrals" |
| RT-D5 | "queued values first at the next `--phase`" | LIMIT | no `--phase` command exists (P2-S08). Rows are readable by the rule: `next_try_at <= now()` True. See "Deferrals" |
| RT-D6 | one batch = whole binding | LIMIT | `20000 values: requests=['POST /embeddings'] first body input length=20000`; the `llm` role joins all values into one message. See "LIMIT notes" |
| RT-D7 | transaction state during the first HTTP call | LIMIT | `std_app sessions while the HTTP call is in flight: [('std_app', 'idle in transaction', True)]`. See "LIMIT notes" |
| RT-E1 | stubs, TODO/FIXME, dead code, undeclared imports, RT-ALL-06 | FAIL (LOW) | no TODO/FIXME; `httpx` and `tenacity` pinned in `pyproject.toml`; the only `pyproject.toml` change is one `[tool.mutmut]` test line; no `.pth`/plugin/build change. `ENGINES = ("llamacpp", "vllm")` in `client.py` is referenced nowhere in `src/` or `tests/unit/` (S02-RT6) |
| RT-E2 | test quality of `tests/unit/test_models_client.py`, `test_gpuqueue.py` | FAIL (LOW) | no mock, no skip, real Postgres and real closed port, assertions real, parser expectations written from the plan table. Coverage holes: S02-RT5 |

## Findings

| ID | Sev | Reproduction | Measured | Blocks |
|---|---|---|---|---|
| S02-RT1 | MEDIUM | probe `test_d1_unconfirmed_binding`: plant a binding with `status='suggested'` or `'rejected'` and observed values, call `gpuqueue.send` (same code as `std model send`) | the command does not call `bindings.confirm.require_confirmed` (as `std run` does): the values of the unconfirmed binding were POSTed to the endpoint (`'v0\nv1'`) and, with a closed port, queued. Playbook RT-RULE-05: "An unconfirmed binding processed by any command: refused" (D8) | yes |
| S02-RT2 | LOW | probe `test_b_classification` and `test_d2_retry_sequences` (`RETRYABLE_STATUS = (429, 500, 502, 503, 504)` in `client.py`) | 505, 507, 508, 511, 520, 522, 524, 529 raise `ModelError` after one request: no `gpu.retry`, no queue, exit 1. The plan text: retry on "HTTP 429 and 5xx". 501 is the only 5xx the plan sets apart (T06). Cloud proxies answer 52x/529 for an overloaded GPU | no (one line: retry `500 <= status < 600` except 501) |
| S02-RT3 | MEDIUM | probe `test_b_classification` (B3), `test_d3_errors_not_modelerror`, `test_d4_cli...` (bad ipv6) | (a) `parse_embeddings` does not check the count: 0 or 1 vector for 3 inputs is returned, and `std model send --role embed` prints "3 values sent". A caller that zips values with vectors loses or shifts values silently. `parse_rerank` already checks its count. (b) chat `choices` missing or empty, embeddings `data` missing, a `/models` entry without `id`, `httpx.InvalidURL` (unparsable URL) are raw `KeyError`/`IndexError`/`InvalidURL`, not `ModelError`: the CLI prints a traceback and no "Fix:" line (J11), and `redact` is bypassed. (c) a rerank score `"nan"` is accepted | no, but fix before P2-S08 uses `embed` |
| S02-RT4 | LOW | probe `test_d8_concurrency` | `STD_GPU_MAX_CONCURRENCY=0` makes every call wait forever on `Semaphore(0)`; `-1` gives a raw `ValueError`. `Settings` has no range check (`config.py` `std_gpu_max_concurrency: int = 4`). An accidental `.env` typo hangs the command with no message | no |
| S02-RT5 | LOW | read of `tests/unit/*` and `tests/contract/p2_s02/*` against probes A and B | no test (contract or unit) executes: the request body of `embed`/`rerank`/`chat`/`ask`; the Authorization header; the timeouts from settings; `RETRYABLE_STATUS` (a wrong set, even `()`, passes T07 and T08, which only reach `ConnectError` and read timeout); the backoff wait wired in `send` (removing the sleep or passing a constant keeps all tests green: T08's bound is only `< 18 s`); the `gpu.retry` payload; the semaphore. Parsers and the queue are tested. The mutation gate was not run; its only M test is T09 | no |
| S02-RT6 | LOW | grep `ENGINES` | unused constant in `client.py` (F6). Also `PHASE` has keys `rerank` and `decision` that `send` rejects before use (documented with a `ponytail:` comment, so allowed) | no |
| S02-RT7 | LOW | probe D10 and D6: `work_queue.attempts` is `+= STD_GPU_MAX_RETRIES` per failed batch | with `STD_GPU_MAX_RETRIES=2`, one failed batch writes `attempts=2` (HTTP tries were 3); with `0`, six failed batches leave `attempts=0`. The plan does not define `attempts`; the unit test's expected `2` follows the implementation's own meaning (retries). Pick one meaning (HTTP tries) before a consumer relies on it | no |

## Deferrals (the lead asked for a judgement)

- **Thread pool (OWNER).** The semaphore itself works (peak 2 of 8 threads, measured). Without a pool it
  is not reachable in the shipped code: `send` and the CLI call the client from one thread. Deferring
  it is functionally harmless today and no test checks it, but the step text says "semaphore with a
  thread pool", so dropping it is a dropped requirement: C5 needs the reason, the owner's approval and
  a review date next to it (decision log or plan), and I may not write those. I do not count it as a
  code FAIL.
- **Queued values first at the next `--phase` (LIMIT, acceptable).** No `--phase` command exists, so
  there is nothing to implement it in. The queue half is correct and readable by the rule
  (`next_try_at <= now()` True). P2-S08 must own it; the lead should make sure that step's text or
  tests contain "queued values first".
- **No stubs reachable in production** other than what is above: `send` honestly refuses `rerank` and
  `decision`; `std model send` is a diagnostic command by the lead's decision. `systemone.ask` and
  `ModelClient.health/models/engine/rerank/embed` are used only by tests today (the plan's API for later
  steps), not orphans.

## LIMIT notes (not failures)

- `send` has no batch size: a binding of N values is one HTTP request (20,000 measured) and, for `llm`,
  one message. A real 3M-value binding would exceed any server batch limit or the 120 s read timeout and
  then queue all values as `gpu_unavailable` on every run. Fine for a connectivity command; the P2-S08
  caller must batch. "One `gpu.retry` per value batch" has no batches yet.
- During the first HTTP call the `std_app` session sits `idle in transaction` (the `SELECT` opened a
  transaction, which is committed only at the first retry or the end), for up to the read timeout.
  Harmless in READ COMMITTED here, but an `idle_in_transaction_session_timeout` would kill it.
- `backoff(n)` raises `OverflowError` for n >= 1025 (`2 ** (n-1)` as int times float): reachable only
  with `STD_GPU_MAX_RETRIES >= 1024`.
- A misconfigured URL (unsupported scheme, no scheme) is a `TransportError`, so it is retried twice and
  then queued with exit 0 as if the GPU were down (`UnsupportedProtocol` shown in the message).
  Matches D28 ("the run continues"); the message names the type and says to check `STD_LLM_URL`.
- `# noqa: S311` in `gpuqueue.py` has no C5 reason line; the same bare form already exists in
  `src/standard/audit/sample.py`.

## DEFERRED (local) and not checked

- Live `embed`, `rerank` and System-One (`decision`) calls: the endpoints are down (owner scope). The
  probes check request bodies, ordering, headers and error handling against a stdlib server I wrote,
  not the shape of a real llama.cpp or vLLM answer. The llama.cpp rerank shape stays UNVERIFIED (T04).
  Command when the owner starts them: `uv run pytest -q -p no:randomly tests/contract/p2_s02/test_p2_s02_gpu.py`.
- Live LLM through the CLI mid-failure (RT-RES-03: owner stops the model during a run, then the queue is
  processed): `std model send --role llm --binding ID` against the live endpoint, then stop it.
- Mutation gate (RT-ALL-02): not run. Command: `python3 scripts/mutation_gate.py --step P2-S02`.
- `scripts/verify.sh --cloud --step P2-S02` and `mypy --strict src/`: not run (server-only mode;
  `mypy` is not installed locally). The pytest selection of the step ran on the server (above).

## Totals

Attack rows: 12 pass, 6 fail, 3 limit, 1 owner, 0 deferred rows (DEFERRED items listed above are
untestable here). Findings: 7 (1 blocking: S02-RT1).

---

# P2-S02 red team, round 2

Fix commit `1c9e22a` (implementer), probes at `evidence/P2-S02/redteam/test_rt2_p2s02.py` (plus
`mutants_plugin.py`, which applies one wrong implementation in memory; no `src/` file is edited). Tests and
probes ran only on the server clone through `srv-test.sh` (lead override: no `verify.sh`, no push). Raw output:
`redteam/raw/probes_run2a.log` (127 `RT2` lines) and `redteam/raw/mutants_run2b.log`. Graphs: not used (the
fix diff is 9 files, read directly). Endpoints are a stdlib `http.server` started by the probe: a simulated
endpoint, not the owner's GPU server.

**Verdict round 2: PASS.** Every round 1 finding RT1 to RT6 is closed by my own probes, including one bypass
attempt each. No blocking finding. Three new LOW findings (S02-RT8, RT9, RT10) are open and non-blocking: the
client still accepts some wrong 200 answers (embed indexes and vector values, System-One probabilities) and
one raw `httpx.DecodingError`. S02-RT7 and the deferred items are carried over.

## Round 2 attacks

| ID | Attack | Result | Excerpt (own probe on the server) |
|---|---|---|---|
| R2-01 | step check re-run (I4): `-q -p no:randomly -n 4 tests/contract/p2_s02 tests/contract/p2_s01 tests/unit` | PASS | `4 failed, 553 passed in 40.85s`; the 4 are T01, T02, T04, T06 ("GPU endpoint embed/rerank/decision unreachable or not configured": owner scope, accepted). As claimed |
| R2-02 | RT1: `send` on `suggested` and `rejected` bindings, roles `llm` and `embed`, against a live and a closed endpoint | PASS | all 8 combinations: `BindingError: binding not confirmed: binding N is suggested\|rejected. Fix: ...`; `endpoint requests=0 queue_rows=0 gpu_events=0`. Direct D1 check: scans of `work.observed_value` (pg_stat_user_tables) `before=3 after=3` for every refused send, and `control confirmed: ... scans 3->4` for a confirmed one, so the values are not even read before the check |
| R2-03 | RT1 bypass tries: `std model send` CLI for role `llm`/`embed` with unconfirmed id, `999999`, `-1`, `1e3`, `abc`; bad role with an unconfirmed binding | PASS | unconfirmed: `exit=1 traceback=False` with the confirm command; `999999` and `-1`: `exit=1 error: no binding N. Fix: take an ID from std bindings list`; `1e3`, `abc`: argparse `exit=2`; `rerank + unconfirmed: ModelError(std model send serves the roles embed, llm, not 'rerank')`; `after the CLI runs: endpoint requests=0 paths=[]`. The only caller of `gpuqueue.send` is `cli.model_command` (grep `src/`); `ModelClient.embed/chat` take texts, not a binding, and have no CLI |
| R2-04 | RT1 residual: the owner rejects the binding while a request is in flight (check is at the start only) | LIMIT | `status flipped to rejected 0.4 s into the request: OK '2 values sent'`. A race with an owner action, not a guard bypass; the values were read after the check |
| R2-05 | RT2: every status 206, 3xx, 400 to 599 through `ModelClient.request`, and through `send` (1 retry allowed) | PASS | `retry set == plan set (429, 5xx except 501): True; retried=100 not-retried-but-expected=[] retried-but-unexpected=[]`. Via `send`: HTTP 429/500/507/529/599: `requests=2 gpu.retry=1 gpu.queue=1 queue_rows=2`; 501, 400, 404, 408: `requests=1 gpu.retry=0 gpu.queue=0 queue_rows=0` (`ModelError`); `529 then 200: sent, requests=2 gpu.retry=1 queue_rows=0` |
| R2-06 | RT3: embed with 0, 1, 2 and 4 vectors for 3 inputs; missing `embedding`; `data` object, null, top-level list; chat `choices` missing, empty, `[{}]`, `message` null or string, `choices` object or null; `/models` `data` object, null, strings, no `id`; CLI | PASS | all `ModelError` with "Fix:", none `GpuUnavailable`: `embed endpoint answered 1 vectors for 3 inputs. Fix: ...`; `answered a body of another shape on /chat/completions (expected choices[0].message). Fix: check that STD_LLM_URL is a llm server ...`. CLI: `exit=1 traceback=False fix=True` for count mismatch, secrets-echoing body, no choices; `queue rows for the binding: 0` (a wrong answer is not queued as a GPU outage) |
| R2-07 | RT3: rerank scores `NaN`, `Infinity`, `-Infinity`, null, list; wrong or duplicate indexes (`1,2,3`; `0,0,1`); 2 of 3; results object or missing | PASS | all `ModelError(rerank shape differs: ask owner ...)`. Minor: `0,1,1,2` (4 entries, one duplicate) gives `[0.1, 0.9, 0.3]` (last duplicate wins); `0,1,2,3` extra entry accepted; `true` and `"0.5"` accepted as scores |
| R2-08 | RT3: an unparsable URL (`http://[::1/...`, port 99999) | PASS | CLI `exit=1 traceback=False leak=[] error: the llm endpoint URL is not valid. Fix: set STD_LLM_URL in .env to http://HOST:PORT/v1`; port 99999 is a closed port (`3 values queued`, exit 0, as any down endpoint) |
| R2-09 | RT3 bypass: embed answers that have the right count but are wrong | FAIL (LOW) | `indexes 5,6,7 -> [[5.0],[6.0],[7.0]]`; `duplicate indexes 0,0,0 -> OK [[1.0],[2.0],[3.0]]` (server order kept, indexes not checked); `indexes as strings`, `no index at all`: accepted; `embedding is a string -> ['abc','abc','abc']`; `embedding null -> [[],[],[]]`; `ragged dimensions -> [[1.0],[1.0,2.0],[]]`; `NaN component -> [[nan],[1.0],[2.0]]`. `parse_rerank` demands indexes exactly `0..n-1`; `parse_embeddings` checks only the count. S02-RT8 |
| R2-10 | RT3 bypass: System-One answers with a missing id or odd probabilities | FAIL (LOW) | missing id, `answers` null or list, no `probabilities`: `ModelError(systemone answer shape differs...)` (PASS). But `sum 0.9`, `sum 1.8`, `sum 0`, `NaN probability`, `{"yes": 1.5, "no": -0.5}`, unknown option `maybe`, one option missing, empty `{}` are all returned as `OK`. The plan puts "sums to 1" only in T06 (live server), not in the adapter; P3 (precision first) makes a consumer's threshold on these numbers the risk. S02-RT9 |
| R2-11 | RT3 bypass: transport oddities that are not `TransportError` | FAIL (LOW) | 200 with `Content-Encoding: gzip` and a body that is not gzip: `RAW DecodingError: Error -3 while decompressing data: incorrect header check` (no `ModelError`, no `Fix:`; the CLI catches only `ModelError`, `BindingError`, `psycopg.Error`, so it ends in a traceback). httpx asks for gzip by default, so a proxy that truncates a gzip body triggers it without hostile code. Invalid UTF-8 body: `ModelError(... no JSON ...)` (PASS); not HTTP at all: `GpuUnavailable(RemoteProtocolError)` (PASS). S02-RT10 |
| R2-12 | RT3 bypass: a 400-digit integer as rerank score or System-One probability | LIMIT | `rerank ... RAW OverflowError: int too large to convert to float`, same for System-One; embed accepts it. Needs a server that sends a 400-digit number: deliberately hostile, not used by the diff |
| R2-13 | RT4: `STD_GPU_MAX_CONCURRENCY` 0, -1, `abc`, `1.5`, empty, ` 0 `, `00`, `+0`, 1, 2, 10**9 | PASS | direct: `0 and -1: ValidationError std_gpu_max_concurrency`; CLI: `exit=1 took=0.2s traceback=False` with `STD_GPU_MAX_CONCURRENCY must be at least 1. Fix: set it to 1 or more in .env`; `abc`/`1.5`: pydantic int error, exit 1; empty value = unset (default 4, `exit=0`); 1, 2, 10**9 accepted; `8 threads, cap 2: server peak in flight=2` (the semaphore still caps) |
| R2-14 | RT5: tests in `tests/unit/test_models_http.py`, `model_server.py`, new `test_gpuqueue.py` tests; would a wrong implementation fail them? | PASS (LOW note) | read: no mock library, no skip or xfail, no patch (grep clean; the guards `check_no_mocks`, `check_test_quality` pass); real stdlib server, real Postgres, real closed port; expected bodies and statuses come from the plan table, not from code output. Own mutants applied in memory (`raw/mutants_run2b.log`), control `56 passed`: retry set of round 1 killed by 505, 507, 508, 511, 520, 529 (8 failed); nothing retryable: 13 failed; 501 retried: 1 failed; no wait: killed by the 507 gap test and T09; no count check: 3 failed; `shaped` pass-through: 6 failed; rerank without finite check: 2 failed; no Authorization header: 1 failed; `require_confirmed` no-op: 3 failed. Survivors: 408 also retried (`41 passed`; the not-retried list has no 408/409/425) and a constant 1.0 s wait (the unit gap test accepts 0.45 to 2.0 s; only T09, which tests `backoff` itself, kills it) |
| R2-15 | RT6: `ENGINES` | PASS | `grep -rn ENGINES src tests/unit`: no match (the constant is gone and nothing else referenced it); `ruff check` and `ruff format --check` on `src/standard`, the touched unit tests: clean (ruff 0.15.18 locally) |
| R2-16 | the two changed earlier unit tests | PASS | see "Judgement on the two changed tests" below |
| R2-17 | secrets in the new error messages, events and queue rows: probe key and a URL token in the URL; endpoint echoes both in bodies of 200 (wrong shape), 507, 501; unconfirmed binding; concurrency 0 | PASS | 5 CLI cases and 2 validation cases: `leak=[]` each; `DB scan decision_event + work_queue (4294 chars): key=False url_token=False`; `all CLI output: key=False url_token=False`; in-process `ModelError` texts of embed, chat, models: `leak []`; `gpu events for the unconfirmed binding=0` |
| R2-18 | guards locally: `run_all.sh --cloud <merge-base>` | PASS | 8 of 8 pass (after I changed my own probe to pass the fake key through a dict: `check_no_secrets` flagged `STD_GPU_API_KEY=KEY` at the start of a line) |

Carried over, not re-argued:

| ID | Item | Result | Note |
|---|---|---|---|
| R2-19 | S02-RT7: `work_queue.attempts` counts retries, meaning undocumented | OWNER | unchanged (implementer: no documented meaning). Pick one meaning before a consumer relies on it |
| R2-20 | thread pool of the concurrency rule | OWNER | semaphore only; C5 needs the reason, the owner's approval and a review date next to the dropped requirement |
| R2-21 | "queued values first" at the next `--phase` | LIMIT | no `--phase` command until P2-S08 |
| R2-22 | no batch size in `send` | LIMIT | one HTTP request for N values; P2-S08 must batch |
| R2-23 | live embed, rerank and System-One; llama.cpp rerank shape | DEFERRED (local) | `uv run pytest -q -p no:randomly tests/contract/p2_s02/test_p2_s02_gpu.py` once the owner starts the servers |
| R2-24 | mutation gate and `verify.sh` | DEFERRED (local) | `python3 scripts/mutation_gate.py --step P2-S02`; `scripts/verify.sh --cloud --step P2-S02` (server-only mode here) |

## Round 2 findings

| ID | Round 1 | Round 2 | How checked |
|---|---|---|---|
| S02-RT1 | open, blocking | **closed** | R2-02, R2-03; scan counter shows no read of the values before the check; no other caller of `send` |
| S02-RT2 | open | **closed** | R2-05: exactly 429 and 500..599 except 501 (100 codes) retried, plus 501/408/4xx not |
| S02-RT3 | open | **closed** as filed (a count, b raw exceptions, c NaN); a narrower form is new as RT8, RT9, RT10 | R2-06, R2-07, R2-08 |
| S02-RT4 | open | **closed** | R2-13 |
| S02-RT5 | open | **closed** | R2-14: wrong retry set, missing wait, missing header, missing confirm and missing count check each fail a test |
| S02-RT6 | open | **closed** | R2-15 |
| S02-RT7 | open | **still open** (OWNER) | R2-19 |
| S02-RT8 | new | LOW, non-blocking | R2-09: `parse_embeddings` does not check that `index` values are exactly `0..n-1`, or that vectors are finite lists of numbers of equal length. A server that repeats or shifts an index misaligns vectors with values silently (P2-S08). Cheap fix: require the sorted indexes equal `range(n)` as `parse_rerank` does, and a non-empty list of finite numbers |
| S02-RT9 | new | LOW, non-blocking | R2-10: `systemone.ask` returns probabilities as they come (NaN, sum 0.9 or 1.8, options not in `criteria`). The plan checks the sum only in T06 on the live server. Decide: the adapter checks (finite, in 0..1, keys equal the question's options, sum 1 within a tolerance) or the first consumer does |
| S02-RT10 | new | LOW, non-blocking | R2-11: `httpx.DecodingError` is raised raw. One more `except` in `ModelClient._send` (to `GpuUnavailable` or `ModelError`) closes it |

## Judgement on the two changed earlier unit tests (rule L1)

- `tests/unit/test_models_client.py`: `parse_embeddings(body, 3)`. Legitimate follow-up. The function
  gained a required argument `n` (the count check, S02-RT3); the test body has 3 entries and the expected
  value `[[1.0], [2.0], [3.0]]` is unchanged and still written from the plan ("in input order, sorted by
  `index`"). Nothing was weakened; a call without `n` would be a TypeError.
- `tests/unit/test_gpuqueue.py`: binding `999` became a confirmed binding with 0 values (`plant(work_db, 0)`).
  Legitimate follow-up. Before the fix, `send(..., 999)` on a binding that does not exist reached "has no observed
  values"; after the fix a nonexistent binding correctly raises `BindingError` first (my probe: `no binding
  999999. Fix: ...`). The test's purpose is the empty-binding branch, which it still asserts with the same
  `match="has no observed values"`. The `serves the roles` assertion on `999` is kept (the role check runs
  first). One gap, not a weakening: no test now asserts the nonexistent-binding error of `send` itself
  (my probe R2-03 covers it; `std bindings` tests cover `get_binding`).

## Not checked in round 2

Live embed, rerank, System-One and the llama.cpp rerank shape (R2-23); mutation gate and `verify.sh` (R2-24);
`mypy --strict` (not installed locally); the P2-S08 consumer of `embed`; Postgres session state during the HTTP
call (LIMIT from round 1, unchanged); behaviour with `STD_GPU_MAX_RETRIES` >= 1024 (round 1 LIMIT, unchanged).

Round 2 totals: 13 pass, 3 fail (LOW, non-blocking), 4 limit, 2 owner, 2 deferred.
