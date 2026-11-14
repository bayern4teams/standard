"""The Argilla adapter (20-phase-1.md P1-S13): the only module that imports `argilla`.

Push goes through the SDK, pull through the REST API because the SDK `Response` has no
timestamps. Every text goes through `standard.review.text.prepare` (cut, then escaped), and all
text fields have `use_markdown=False`: a record can carry hostile text (#105).
"""

from __future__ import annotations

from typing import Any

import argilla as rg
import httpx

from standard.review.text import prepare

AUDIT_VERDICTS = ["correct", "wrong_entity", "wrong_match_type", "invalid_value", "unsure"]
MATCH_TYPES = ["exact", "value_narrower", "value_broader", "related", "none"]  # D27
MAX_CANDIDATES = 20
REVIEW_CHOICES = [
    *(f"c{i}" for i in range(1, MAX_CANDIDATES + 1)),
    "other_entity",
    "none",
    "invalid",
    "ambiguous",
    "new_entity",
]
PAGE = 200


def _fields(*names: str) -> list[Any]:
    return [rg.TextField(name=n, use_markdown=False) for n in names]


def _label(name: str, labels: list[str]) -> Any:
    return rg.LabelQuestion(name=name, labels=labels, required=True)


def _note(name: str) -> Any:
    return rg.TextQuestion(name=name, required=False, use_markdown=False)


AUDIT_SETTINGS = {
    "fields": ("value", "context", "approved_entity"),
    "questions": lambda: [_label("verdict", AUDIT_VERDICTS), _note("note")],
}
REVIEW_SETTINGS = {
    "fields": ("value", "context", "candidates", "ai_opinions"),
    "questions": lambda: [
        _label("choice", REVIEW_CHOICES),
        _label("match_type", MATCH_TYPES),
        _note("other_entity_id"),
        _label("alias_scope", ["binding", "global"]),  # #120
        _note("note"),
    ],
}


class ArgillaAdapter:
    def __init__(self, url: str, api_key: str, workspace: str) -> None:
        self.workspace = workspace
        self.client = rg.Argilla(api_url=url, api_key=api_key)
        self.http = httpx.Client(base_url=url, headers={"X-Argilla-Api-Key": api_key}, timeout=60.0)

    def push_audit(self, entity_type: str, records: list[dict[str, Any]]) -> str:
        """Records: value_id, batch, value, context, approved_entity. Returns the dataset name."""
        return self._push(f"std_audit_{entity_type}", AUDIT_SETTINGS, records, None)

    def push_review(
        self, entity_type: str, records: list[dict[str, Any]], agent: str | None = None
    ) -> str:
        """Records: value_id, batch, value, context, candidates (a list, numbered c1 ... c20),
        ai_opinions, and optional `suggestions` ({question: label}, attributed to `agent`)."""
        return self._push(f"std_review_{entity_type}", REVIEW_SETTINGS, records, agent)

    def _push(
        self, name: str, layout: dict[str, Any], records: list[dict[str, Any]], agent: str | None
    ) -> str:
        dataset = self.client.datasets(name=name, workspace=self.workspace)
        if dataset is None:
            # ponytail: value_id, batch and <field>_full_length are extra metadata, so the UI
            # cannot filter by them; declare them as metadata properties if reviewers need that.
            settings = rg.Settings(
                fields=_fields(*layout["fields"]),
                questions=layout["questions"](),
                allow_extra_metadata=True,
            )
            dataset = rg.Dataset(
                name=name, workspace=self.workspace, settings=settings, client=self.client
            )
            dataset.create()
        dataset.records.log([self._record(r, agent) for r in records])
        return name

    @staticmethod
    def _record(rec: dict[str, Any], agent: str | None) -> Any:
        metadata: dict[str, Any] = {"value_id": str(rec["value_id"]), "batch": str(rec["batch"])}
        fields: dict[str, str] = {}
        for key, raw in rec.items():
            if key in ("value_id", "batch", "suggestions"):
                continue
            if key == "candidates":  # numbered plain text; each candidate is cut and escaped
                raw = "\n".join(f"c{i}: {prepare(c)[0]}" for i, c in enumerate(raw, 1))
                fields[key] = raw
                continue
            fields[key], full = prepare(raw)
            if full is not None:
                metadata[f"{key}_full_length"] = full
        suggestions = [
            rg.Suggestion(question_name=q, value=v, agent=agent)
            for q, v in (rec.get("suggestions") or {}).items()
        ]
        return rg.Record(fields=fields, metadata=metadata, suggestions=suggestions)

    def pull(self, dataset_name: str) -> list[dict[str, Any]]:
        """One item per submitted response: record_id, value_id, batch, user_id, username, status,
        inserted_at, updated_at, values ({question: value}). `value_id` and `batch` are None for a
        record that was not pushed by this adapter (no metadata)."""
        dataset = self.client.datasets(name=dataset_name, workspace=self.workspace)
        if dataset is None:
            raise LookupError(
                f"no dataset {dataset_name!r} in workspace {self.workspace!r}; "
                "push records first (push_audit or push_review)"
            )
        usernames: dict[str, str] = {}
        out: list[dict[str, Any]] = []
        offset = 0
        while True:
            resp = self.http.get(
                f"/api/v1/datasets/{dataset.id}/records",
                params={"include": "responses", "offset": offset, "limit": PAGE},
            )
            resp.raise_for_status()
            items = resp.json()["items"]
            for rec in items:
                meta = rec.get("metadata") or {}
                for r in rec.get("responses", []):
                    if r["status"] != "submitted":
                        continue
                    uid = str(r["user_id"])
                    if uid not in usernames:
                        user = self.http.get(f"/api/v1/users/{uid}")
                        user.raise_for_status()
                        usernames[uid] = user.json()["username"]
                    out.append(
                        {
                            "record_id": rec["id"],
                            "value_id": meta.get("value_id"),
                            "batch": meta.get("batch"),
                            "user_id": uid,
                            "username": usernames[uid],
                            "status": r["status"],
                            "inserted_at": r["inserted_at"],
                            "updated_at": r["updated_at"],
                            "values": {q: v["value"] for q, v in r["values"].items()},
                        }
                    )
            if len(items) < PAGE:
                return out
            offset += PAGE
