"""System-One adapter (30-phase-2.md P2-S02): choice questions answered with probabilities by a
decision model, `POST <url>/systemone` (documented for llama.cpp and vLLM)."""

from __future__ import annotations

from typing import Any

from standard.models import ModelError
from standard.models.client import ModelClient


def ask(
    client: ModelClient, state: str, questions: list[dict[str, Any]]
) -> dict[str, dict[str, float]]:
    """`{question id: {option: probability}}` for questions `{"id", "type": "choice",
    "criteria": {option: description}}` about `state`."""
    body = {
        "model": client.settings.std_decision_model,
        "state": state,
        "questions": questions,
    }
    answers = client.request("decision", "POST", "/systemone", body).get("answers") or {}
    try:
        return {
            q["id"]: {k: float(v) for k, v in answers[q["id"]]["probabilities"].items()}
            for q in questions
        }
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ModelError(
            "systemone answer shape differs: ask owner (expected answers[id].probabilities)"
        ) from exc
