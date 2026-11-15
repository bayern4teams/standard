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
