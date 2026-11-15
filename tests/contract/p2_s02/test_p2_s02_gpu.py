"""P2-S02 contract tests T01 to T06 (30-phase-2.md P2-S02, marker `gpu`, 03 §5).

They read the endpoints from the owner's `.env` and fail when an endpoint is down or not
configured; they never skip. They check contracts (shapes, lengths, sums), not model quality.
Expected values come from the plan and the endpoint standards (L2): L2 norm 1 for a normalizing
server, the document equal to the query scores highest, probabilities sum to 1, a JSON schema.
No assertion message prints a URL, a model name or a key.
"""

from __future__ import annotations

import json
import math
from typing import Any

import httpx
import pytest
from p2_s02_world import gpu_client, gpu_settings, served_model
from support.evidence import record_fact

ENGINES = {"llamacpp", "vllm"}
# pgvector: halfvec HNSW indexes hold at most 4,000 dimensions (30-phase-2.md P2-S01).
MAX_DIMS = 4000


@pytest.mark.gpu
def test_P2_S02_T01_embeddings_for_three_inputs() -> None:
    client = gpu_client("embed")
    vectors = client.embed(["the capital of France", "Paris", "software engineer"])
    assert len(vectors) == 3, "expected one vector per input"
    dims = len(vectors[0])
    assert 0 < dims <= MAX_DIMS, f"vector length {dims} is not in 1..{MAX_DIMS}"
    assert all(len(v) == dims for v in vectors), "the vectors differ in length"
    norms = [math.sqrt(sum(x * x for x in v)) for v in vectors]
    engine = client.engine("embed")
    if engine == "llamacpp":  # documented to normalize
        assert all(abs(n - 1) <= 1e-3 for n in norms), f"L2 norms {norms}, expected 1 +- 1e-3"
    else:  # vLLM: record, do not assert (T01 of the plan)
        record_fact("embed_norm", engine, norms)


@pytest.mark.gpu
def test_P2_S02_T02_rerank_puts_the_query_text_first() -> None:
    client = gpu_client("rerank")
    query = "senior data engineer"
    docs = [
        "dairy farm worker",
        "wedding photographer",
        query,
        "long haul truck driver",
        "kindergarten teacher",
    ]
    scores = client.rerank(query, docs)
    assert len(scores) == len(docs), "expected one score per document"
    best = max(range(len(docs)), key=lambda i: scores[i])
    assert best == docs.index(query), f"the document equal to the query ranks {best}, expected 2"


@pytest.mark.gpu
def test_P2_S02_T03_models_lists_the_configured_model_and_the_engine_is_known() -> None:
    client = gpu_client("llm")
    ids = client.models("llm")
    served = served_model("llm") in ids
    assert served, "/v1/models does not list the configured STD_LLM_MODEL"
    engine = client.engine("llm")
    known = engine in ENGINES
    assert known, "engine detection found neither llamacpp nor vllm: stop and ask the owner"
    # The plan: another model name fails with "endpoint serves <ids>, expected <model>".
    wrong = gpu_settings("llm", std_llm_model="no-such-model-p2s02")
    from standard.models.client import ModelClient

    try:
        ModelClient(wrong).models("llm")
    except Exception as e:  # the type is not named by the plan
        message = str(e)
    else:
        pytest.fail("a model the endpoint does not serve was accepted")
    has_expected = "expected no-such-model-p2s02" in message and "endpoint serves" in message
    assert has_expected, "the error is not 'endpoint serves <ids>, expected <model>'"


@pytest.mark.gpu
def test_P2_S02_T04_rerank_response_shape() -> None:
    gpu_client("rerank")  # the 03 §5 check of the endpoint
    settings = gpu_settings("rerank")
    key = settings.std_gpu_api_key.get_secret_value()
    response = httpx.post(
        f"{settings.std_rerank_url.rstrip('/')}/rerank",
        json={
            "model": settings.std_rerank_model,
            "query": "q",
            "documents": ["a", "b"],
            "top_n": 2,
        },
        headers={"Authorization": f"Bearer {key}"} if key else {},
        timeout=settings.std_gpu_read_timeout_s,
    )
    body: Any = response.json() if response.status_code == 200 else None
    results = body.get("results") if isinstance(body, dict) else None
    ok = (
        isinstance(results, list)
        and len(results) == 2
        and all(
            isinstance(r, dict)
            and isinstance(r.get("index"), int)
            and isinstance(r.get("relevance_score"), (int, float))
            for r in results
        )
    )
    assert ok, "rerank shape differs: ask owner"
    record_fact("rerank_shape", "results[].index+relevance_score", True)


@pytest.mark.gpu
def test_P2_S02_T05_chat_with_a_json_schema_returns_valid_content() -> None:
    client = gpu_client("llm")
    schema = {
        "type": "object",
        "properties": {
            "answer": {"type": "string", "enum": ["yes", "no"]},
            "confidence": {"type": "number"},
        },
        "required": ["answer"],
        "additionalProperties": False,
    }
    message = client.chat(
        [{"role": "user", "content": "Is Paris the capital of France? Reply as JSON."}],
        schema=schema,
    )
    content = json.loads(message["content"])
    assert isinstance(content, dict), "the content is not a JSON object"
    assert set(content) <= set(schema["properties"]), "the content has keys outside the schema"
    assert "answer" in content, "the required key 'answer' is missing"
    assert content["answer"] in ("yes", "no"), "'answer' is not in the enum"
    if "confidence" in content:
        assert isinstance(content["confidence"], (int, float)), "'confidence' is not a number"


@pytest.mark.gpu
def test_P2_S02_T06_systemone_probabilities_sum_to_one() -> None:
    from standard.models.systemone import ask

    client = gpu_client("decision")
    answers = ask(
        client,
        "The capital of France is Paris.",
        [
            {
                "id": "q1",
                "type": "choice",
                "criteria": {
                    "yes": "the state says that Paris is the capital of France",
                    "no": "the state does not say that",
                },
            }
        ],
    )
    probabilities = answers["q1"]
    assert set(probabilities) == {"yes", "no"}, "the options of the question are not answered"
    total = sum(probabilities.values())
    assert abs(total - 1) <= 1e-3, f"probabilities sum to {total}, expected 1 +- 1e-3"
