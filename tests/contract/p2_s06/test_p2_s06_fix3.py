"""P2-S06 fix round 3, Z-series (REDTEAM.md round 3: F14, medium; tier 3 only).

F14: the per-value `except Exception` of tier 3 also swallows endpoint failures that are not a
`ModelError`: a response body whose `Content-Encoding: gzip` is not gzip (`httpx.DecodingError`,
a proxy's doing) and a 200 body nested 100,000 deep (`RecursionError` out of `response.json()`).
Answered on every request, the run ended `done`, rc 0, every value stored as `invalid_answer`,
and a rerun skipped those values for the same fingerprint (`VALUES_SQL` skips a value that has a
tier-3 suggestion): the loss was permanent.

Oracle: the same class of endpoint failure already fails the run: HTTP 400, 401 and 302, a 200
text body, bad UTF-8 and `choices: []` (REDTEAM.md round 3, R3-08: run `failed`, rc 1) and, for
the Fix text, X01 of test_p2_s06_fix1.py: a `Fix:` that names the model or endpoint and not the
input database (`WRONG_FIX`). A single bad model ANSWER in one value stays that value's
`invalid_answer` (X02, Y01 to Y03); this file is the other class: the transport or response
envelope is garbage on every request.

Z01: the run ends `failed`, rc non-zero, with an error text and a Fix about the model endpoint.
Z02: no value is stored as a fake `invalid_answer`; after the endpoint is fixed, a rerun is
`done` and gives a real suggestion for all three values.

The fake server is a stdlib HTTP server in a thread (L5: the model is the boundary we do not own).
`tests/unit/model_server.py` fixes its response headers, so the bad-gzip reply needs its own.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from p2_s06_world import set_env
from support.containers import PgServer, WorkDb
from test_p2_s06_fix1 import WRONG_FIX, Scenario

NOT_GZIP = (b"this is not gzip data at all", {"Content-Encoding": "gzip"})
DEEP = 100_000
DEEP_BODY = (
    b'{"choices":[{"message":{"content":"x","extra":' + b"[" * DEEP + b"]" * DEEP + b"}}]}",
    {},
)
GARBAGE = {"gzip_bad_body": NOT_GZIP, "json_nested_100000_deep": DEEP_BODY}


class GarbageServer:
    """Answers `/models` normally and every other request with `body` and `headers`."""

    def __init__(self, model: str, body: bytes, headers: dict[str, str]) -> None:
        listing = json.dumps({"data": [{"id": model, "max_model_len": 1}]}).encode()

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def handle_any(self) -> None:
                size = int(self.headers.get("Content-Length") or 0)
                if size:
                    self.rfile.read(size)
                models = self.path.endswith("/models")
                data, extra = (listing, {}) if models else (body, headers)
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                for k, v in extra.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = handle_any

            def log_message(self, *args: object) -> None:
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


class Broken(Scenario):
    """The round-1 world (three values), but the LLM endpoint answers garbage until `heal()`; the
    healthy fake server of `Scenario` then takes over."""

    def __init__(self, refdb: PgServer, work_db: WorkDb, tmp_path: Path, kind: str) -> None:
        super().__init__(refdb, work_db, tmp_path, lambda rounds, last, first: None)
        body, headers = GARBAGE[kind]
        self.garbage = GarbageServer(self.model, body, headers)
        set_env(self.env, STD_LLM_URL=self.garbage.url)

    def heal(self) -> None:
        set_env(self.env, STD_LLM_URL=self.server.url)

    def __exit__(self, *exc: Any) -> None:
        super().__exit__(*exc)
        self.garbage.close()

    def stored(self) -> list[Any]:
        return self.q("SELECT match_type, evidence FROM work.suggestion WHERE tier = 3")


@pytest.mark.parametrize("kind", sorted(GARBAGE))
def test_P2_S06_Z01_garbage_from_the_endpoint_on_every_request_fails_the_run(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, kind: str
) -> None:
    with Broken(refdb, work_db, tmp_path, kind) as s:
        s.go()
        printed = f"\nexit {s.code}, runs {s.runs()}, stored {s.stored()}, output:\n{s.out[-1500:]}"
        runs = s.runs()
        assert len(runs) == 1, f"expected one run row{printed}"
        status, error = runs[0]
        assert status == "failed", f"the run is {status}, not failed{printed}"
        assert s.code != 0, f"the run failed but the exit code is 0{printed}"
        assert error, f"a failed run has no error text{printed}"
        line = s.out.lower()
        assert "fix:" in line, f"the CLI line has no Fix{printed}"
        assert "llm" in line or "model" in line or "endpoint" in line, (
            f"the Fix does not name the model endpoint{printed}"
        )
        assert not any(w in s.out for w in WRONG_FIX), (
            f"the Fix is about the input database, not the model endpoint{printed}"
        )


@pytest.mark.parametrize("kind", sorted(GARBAGE))
def test_P2_S06_Z02_after_the_endpoint_is_fixed_a_rerun_answers_every_value(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, kind: str
) -> None:
    with Broken(refdb, work_db, tmp_path, kind) as s:
        s.go()
        fake = [e for _, e in s.stored() if e.get("invalid_answer") or "error" in e]
        assert not fake, (
            f"endpoint garbage was stored as an invalid_answer for {len(fake)} value(s); the "
            f"fingerprint skip would never retry them\nruns {s.runs()}\n{s.out[-1500:]}"
        )
        s.heal()
        s.go()
        printed = f"\nexit {s.code}, runs {s.runs()}, stored {s.stored()}, output:\n{s.out[-1500:]}"
        assert s.code == 0, f"the rerun against the fixed endpoint failed{printed}"
        assert s.runs()[-1][0] == "done", f"the rerun is not done{printed}"
        assert "3 tier-3 suggestions" in s.out, f"the rerun did not process all values{printed}"
        stored = s.stored()
        assert len(stored) == 3, f"expected a suggestion for each of three values{printed}"
        assert not any(e.get("invalid_answer") or "error" in e for _, e in stored), (
            f"a value still carries the fake invalid_answer{printed}"
        )
        assert s.suggested() == [0, 1, 2], f"a value has no suggestion{printed}"
