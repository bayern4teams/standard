"""System-One adapter (30-phase-2.md P2-S02): choice questions answered with probabilities by a
decision model, `POST <base>/decide` on the owner's live decision service
(`docs/implementation/local/EXECUTE-2026-12-03.md` Q3, probed live 2026-12-03)."""

from __future__ import annotations

from typing import Any

from standard.models import ModelError
from standard.models.client import ModelClient


def ask(
    client: ModelClient, state: str, questions: list[dict[str, Any]]
) -> dict[str, dict[str, float]]:
    """`{question id: {option: probability}}` for questions `{"id", "type": "choice",
    "criteria": {option: description}}` about `state`. The accepted surface keeps the list
    form; the live wire wants `questions` as a dict keyed by question id with no `id`
    inside, so this adapter converts."""
    body = {
        "model": client.settings.std_decision_model,
        "state": state,
        "questions": {q["id"]: {k: v for k, v in q.items() if k != "id"} for q in questions},
    }
    answers = client.request("decision", "POST", "/decide", body).get("answers") or {}
    try:
        return {
            q["id"]: {k: float(v) for k, v in answers[q["id"]]["probabilities"].items()}
            for q in questions
        }
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ModelError(
            "systemone answer shape differs: ask owner (expected answers[id].probabilities)"
        ) from exc
