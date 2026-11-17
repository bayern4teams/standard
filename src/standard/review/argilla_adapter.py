"""The Argilla adapter (20-phase-1.md P1-S13): the only module that imports `argilla`.

Push goes through the SDK, pull through the REST API because the SDK `Response` has no
timestamps. Every text goes through `standard.review.text.prepare` (cut, then escaped), and all
text fields have `use_markdown=False`: a record can carry hostile text (#105).
"""

from __future__ import annotations

from collections.abc import Iterator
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
SUGGEST_KINDS = ("relation_suggest", "merge_suggest")  # the datasets std_<kind>
GUIDELINES = (
    "To mark a candidate as wrong, write `reject:c<n>` in the note (for example `reject:c2`); "
    "several may be written, separated by spaces. The rejected candidate is not shown for this "
    "value again."
)


def _fields(*names: str) -> list[Any]:
    return [rg.TextField(name=n, use_markdown=False) for n in names]


def _label(name: str, labels: list[str]) -> Any:
    return rg.LabelQuestion(name=name, labels=labels, required=True)


def _note(name: str) -> Any:
    return rg.TextQuestion(name=name, required=False, use_markdown=False)


AUDIT_SETTINGS: dict[str, Any] = {
    "fields": ("value", "context", "approved_entity"),
    "questions": lambda: [_label("verdict", AUDIT_VERDICTS), _note("note")],
}
REVIEW_SETTINGS: dict[str, Any] = {
    "fields": ("value", "context", "candidates", "ai_opinions"),
    "questions": lambda: [
        _label("choice", REVIEW_CHOICES),
        _label("match_type", MATCH_TYPES),
        _note("other_entity_id"),
        _label("alias_scope", ["binding", "global"]),  # #120
        _note("note"),
    ],
    "guidelines": GUIDELINES,
}
SUGGEST_SETTINGS: dict[str, Any] = {
    "fields": ("first", "second", "reason"),
    "questions": lambda: [_label("decision", ["accept", "reject"])],
}


IMPACT_CHOICES = ["accept_change", "keep"]  # P3-S04
IMPACT_SETTINGS: dict[str, Any] = {
    "fields": ("change", "values", "mapping"),
    "questions": lambda: [_label("decision", IMPACT_CHOICES)],
}


def _job_title_settings(vocabulary: dict[str, list[str]]) -> dict[str, Any]:
    """The review layout of job titles (#114): the occupation candidates `o1 ... o20` in the field
    `occupations`, and the questions `occupation`, `seniority` and `job_function`, the last two over
    the approved vocabulary (`vocabulary`: the names by question). Each has the label `none`."""
    return {
        "fields": (*REVIEW_SETTINGS["fields"], "occupations"),
        "questions": lambda: [
            *REVIEW_SETTINGS["questions"](),
            _label("occupation", [*(f"o{i}" for i in range(1, MAX_CANDIDATES + 1)), "none"]),
            _label("seniority", [*vocabulary["seniority"], "none"]),
            _label("job_function", [*vocabulary["job_function"], "none"]),
        ],
        "guidelines": GUIDELINES,
    }


def _signature(settings: Any) -> tuple[list[Any], list[Any]]:
    """What must match for a dataset to be reused: field names with `use_markdown`, question names
    with their labels."""
    return (
        sorted((f.name, f.use_markdown) for f in settings.fields),
        sorted((q.name, sorted(getattr(q, "labels", None) or [])) for q in settings.questions),
    )


def _candidates(candidates: list[str], letter: str = "c") -> tuple[str, int | None]:
    """The numbered plain text of the candidates (`c1: ...`, or `o1: ...` for `letter` "o") and,
    when one was cut, the full length of the text (S13-RT5). Refused: more candidates than labels,
    a line break inside a candidate (it would fake a numbered line). An empty list gives the text
    `(none)`: Argilla refuses an empty text. ponytail: the plan sets no limit for a candidate list
    as a whole; each candidate is cut like any text, so the field holds at most 20 x 2,000
    characters."""
    if len(candidates) > MAX_CANDIDATES:
        raise ValueError(
            f"{len(candidates)} candidates, but the review choices stop at "
            f"{letter}{MAX_CANDIDATES}. Fix: push at most {MAX_CANDIDATES} candidates per record"
        )
    for i, cand in enumerate(candidates, 1):
        if "\n" in cand or "\r" in cand:
            raise ValueError(
                f"candidate {letter}{i} contains a line break, which would fake a numbered line. "
                "Fix: remove the line break from the candidate before the push"
            )
    if not candidates:
        return "(none)", None
    parts = [prepare(c) for c in candidates]
    text = "\n".join(f"{letter}{i}: {p}" for i, (p, _) in enumerate(parts, 1))
    full = "\n".join(f"{letter}{i}: {c}" for i, c in enumerate(candidates, 1))
    return text, (len(full) if any(cut for _, cut in parts) else None)


class ArgillaAdapter:
    def __init__(self, url: str, api_key: str, workspace: str) -> None:
        self.workspace = workspace
        self.client = rg.Argilla(api_url=url, api_key=api_key)
        self.http = httpx.Client(base_url=url, headers={"X-Argilla-Api-Key": api_key}, timeout=60.0)

    def push_audit(self, entity_type: str, records: list[dict[str, Any]]) -> str:
        """Records: value_id, batch, value, context, approved_entity. Returns the dataset name."""
        return self._push(f"std_audit_{entity_type}", AUDIT_SETTINGS, records, None)

    def push_review(
        self,
        entity_type: str,
        records: list[dict[str, Any]],
        agent: str | None = None,
        vocabulary: dict[str, list[str]] | None = None,
    ) -> str:
        """Records: value_id, batch, value, context, candidates (a list, numbered c1 ... c20),
        ai_opinions, and optional `suggestions` ({question: label}, attributed to `agent`, or to
        the record's own `agent`), `priority` (metadata). Job titles (`vocabulary` given: the
        names of `seniority` and `job_function`) also need `occupations` (a list, o1 ... o20)."""
        layout = REVIEW_SETTINGS if vocabulary is None else _job_title_settings(vocabulary)
        return self._push(f"std_review_{entity_type}", layout, records, agent)

    def push_impact(self, entity_type: str, records: list[dict[str, Any]]) -> str:
        """`std_release_impact_<type>` (P3-S04). Records: value_id (here the item's external ID),
        batch (the release ID), change, values, mapping. One question, `decision`."""
        return self._push(f"std_release_impact_{entity_type}", IMPACT_SETTINGS, records, None)

    def push_suggestions(self, kind: str, records: list[dict[str, Any]]) -> str:
        """`kind` is `relation_suggest` or `merge_suggest`. Records: value_id (here the suggestion
        ID), batch, first, second, reason. One question, `decision`: accept or reject."""
        if kind not in SUGGEST_KINDS:
            raise ValueError(
                f"unknown suggestion dataset {kind!r}. Fix: use one of {SUGGEST_KINDS}"
            )
        return self._push(f"std_{kind}", SUGGEST_SETTINGS, records, None)

    def _push(
        self, name: str, layout: dict[str, Any], records: list[dict[str, Any]], agent: str | None
    ) -> str:
        built = [self._record(r, agent) for r in records]  # a bad record stops before any dataset
        # ponytail: value_id, batch and <field>_full_length are extra metadata, so the UI
        # cannot filter by them; declare them as metadata properties if reviewers need that.
        settings = rg.Settings(
            fields=_fields(*layout["fields"]),
            questions=layout["questions"](),
            guidelines=layout.get("guidelines"),
            allow_extra_metadata=True,
        )
        dataset = self.client.datasets(name=name, workspace=self.workspace)
        if dataset is not None and _signature(dataset.settings) != _signature(settings):
            raise ValueError(
                f"dataset {name!r} in workspace {self.workspace!r} exists with other settings "
                f"{_signature(dataset.settings)} than the adapter's {_signature(settings)}. "
                "Fix: delete or rename that dataset in Argilla, then push again"
            )
        if dataset is None:
            dataset = rg.Dataset(
                name=name, workspace=self.workspace, settings=settings, client=self.client
            )
            dataset.create()
        dataset.records.log(built)
        return name

    @staticmethod
    def _record(rec: dict[str, Any], agent: str | None) -> Any:
        agent = rec.get("agent", agent)
        metadata: dict[str, Any] = {"value_id": str(rec["value_id"]), "batch": str(rec["batch"])}
        if "priority" in rec:
            metadata["priority"] = rec["priority"]
        fields: dict[str, str] = {}
        for key, raw in rec.items():
            if key in ("value_id", "batch", "suggestions", "agent", "priority"):
                continue
            if key in ("candidates", "occupations"):  # numbered text; each is cut and escaped
                fields[key], full = _candidates(raw, key[0])
                if full is not None:
                    metadata[f"{key}_full_length"] = full
                continue
            fields[key], full = prepare(raw)
            if full is not None:
                metadata[f"{key}_full_length"] = full
        suggestions = [
            rg.Suggestion(question_name=q, value=prepare(v)[0], agent=agent)
            for q, v in (rec.get("suggestions") or {}).items()
        ]
        return rg.Record(fields=fields, metadata=metadata, suggestions=suggestions)

    def _dataset(self, dataset_name: str) -> Any:
        dataset = self.client.datasets(name=dataset_name, workspace=self.workspace)
        if dataset is None:
            raise LookupError(
                f"no dataset {dataset_name!r} in workspace {self.workspace!r}; "
                "push records first (push_audit or push_review)"
            )
        return dataset

    def _records(self, dataset: Any, include_responses: bool) -> Iterator[dict[str, Any]]:
        """Every record of the dataset as the server stores it (paged)."""
        offset = 0
        while True:
            params: dict[str, Any] = {"offset": offset, "limit": PAGE}
            if include_responses:
                params["include"] = "responses"
            resp = self.http.get(f"/api/v1/datasets/{dataset.id}/records", params=params)
            resp.raise_for_status()
            items = resp.json()["items"]
            yield from items
            if len(items) < PAGE:
                return
            offset += PAGE

    def record_ids(self, dataset_name: str, batch: int) -> dict[str, str]:
        """The server ID of each record of one push (`batch`), by its `value_id` metadata."""
        return {
            rec["metadata"]["value_id"]: rec["id"]
            for rec in self._records(self._dataset(dataset_name), False)
            if (rec.get("metadata") or {}).get("batch") == str(batch)
        }

    def pull(self, dataset_name: str) -> list[dict[str, Any]]:
        """One item per submitted response: record_id, value_id, batch, user_id, username, status,
        inserted_at, updated_at, values ({question: value}). `value_id` and `batch` are None for a
        record that was not pushed by this adapter (no metadata)."""
        usernames: dict[str, str] = {}
        out: list[dict[str, Any]] = []
        for rec in self._records(self._dataset(dataset_name), True):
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
        return out
