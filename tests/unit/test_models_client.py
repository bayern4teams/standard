"""Unit tests of the pure parts of standard.models.client and systemone (30-phase-2.md P2-S02).

The endpoints are not needed: each function takes the JSON body the plan names (the shapes of
llama.cpp and vLLM) and returns what the client uses. The expected values are written from the
plan's table, not taken from the code.
"""

from __future__ import annotations

import pytest

from standard.models import ModelError
from standard.models.client import (
    detect_engine,
    parse_embeddings,
    parse_rerank,
    response_format,
)

SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}}


def test_embeddings_come_back_in_input_order_whatever_the_response_order() -> None:
    body = {
        "data": [
            {"index": 2, "embedding": [3.0]},
            {"index": 0, "embedding": [1.0]},
            {"index": 1, "embedding": [2.0]},
        ]
    }

    assert parse_embeddings(body, 3) == [[1.0], [2.0], [3.0]]


def test_rerank_scores_come_back_in_document_order() -> None:
    body = {
        "results": [
            {"index": 1, "relevance_score": 0.9},
            {"index": 2, "relevance_score": 0.1},
            {"index": 0, "relevance_score": 0.5},
        ]
    }

    assert parse_rerank(body, 3) == [0.5, 0.9, 0.1]


@pytest.mark.parametrize(
    "body",
    [
        {"data": []},  # another key
        {"results": [{"index": 0}]},  # no score
        {"results": [{"index": 5, "relevance_score": 1}]},  # a document without a score
    ],
)
def test_rerank_of_another_shape_says_ask_owner(body: dict[str, object]) -> None:
    with pytest.raises(ModelError, match="rerank shape differs: ask owner"):
        parse_rerank(body, 1)


@pytest.mark.parametrize(
    ("body", "engine"),
    [
        ({"data": [{"id": "m", "owned_by": "vllm", "max_model_len": 4096}]}, "vllm"),
        ({"data": [{"id": "m", "max_model_len": 4096}]}, "vllm"),
        ({"data": [{"id": "m", "architecture": {"modality": "text"}}]}, "llamacpp"),
        ({"data": [{"id": "m", "owned_by": "llamacpp"}]}, "llamacpp"),
        ({"data": [{"id": "m", "owned_by": "someone"}]}, None),
        ({"data": []}, None),
    ],
)
def test_engine_is_known_from_the_models_entries(body: dict[str, object], engine: str) -> None:
    assert detect_engine(body) == engine


def test_structured_output_has_the_form_of_each_engine() -> None:
    assert response_format("llamacpp", SCHEMA) == {"type": "json_schema", "schema": SCHEMA}
    assert response_format("vllm", SCHEMA) == {
        "type": "json_schema",
        "json_schema": {"name": "answer", "schema": SCHEMA},
    }
