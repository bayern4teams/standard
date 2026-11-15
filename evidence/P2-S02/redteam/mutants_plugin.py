"""Red-team round 2: a pytest plugin that applies ONE wrong implementation (named by the env var
RT_MUTANT) to the loaded code, to see whether the unit and contract tests notice. It changes the
module objects in memory only; no file of `src/` is edited."""

import os


def pytest_configure(config):  # noqa: ARG001
    name = os.environ.get("RT_MUTANT", "none")
    if name == "none":
        return
    from standard.models import client, gpuqueue

    if name == "retry_old_set":
        client.retryable = lambda s: s in (429, 500, 502, 503, 504)
    elif name == "retry_none":
        client.retryable = lambda s: False
    elif name == "retry_501":
        client.retryable = lambda s: s == 429 or 500 <= s < 600
    elif name == "retry_4xx_408":
        client.retryable = lambda s: s in (408, 429) or (500 <= s < 600 and s != 501)
    elif name == "no_wait":
        gpuqueue.backoff = lambda n, rng: 0.0
    elif name == "flat_wait":
        gpuqueue.backoff = lambda n, rng: 1.0
    elif name == "no_count_check":
        client.parse_embeddings = lambda body, n: [
            d["embedding"] for d in sorted(body["data"], key=lambda d: d.get("index", 0))
        ]
    elif name == "no_shaped":
        client.shaped = lambda role, path, expected, parse: parse()
    elif name == "rerank_nan_ok":
        def parse_rerank(body, n):
            try:
                scores = {r["index"]: float(r["relevance_score"]) for r in body["results"]}
                return [scores[i] for i in range(n)]
            except (KeyError, TypeError, ValueError) as exc:
                raise client.ModelError("rerank shape differs: ask owner") from exc

        client.parse_rerank = parse_rerank
    elif name == "auth_removed":
        original = client.ModelClient.__init__

        def init(self, settings):
            original(self, settings)
            self._http.headers.pop("Authorization", None)

        client.ModelClient.__init__ = init
    elif name == "no_confirm":
        gpuqueue.require_confirmed = lambda settings, binding_id: None
    else:
        raise SystemExit(f"unknown mutant {name}")
