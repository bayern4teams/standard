"""Regression tests of the red-team findings S13-RT3, RT4 and RT5 (evidence/P1-S13/REDTEAM.md):

- RT3: suggestion values went to Argilla unescaped, against the plan's "every text sent goes
  through `html.escape`".
- RT4: a reused dataset with other settings gave a bare `KeyError` (or silently kept Markdown on).
- RT5: the adapter did not enforce its own limits (20 candidates, no line break inside a
  candidate, the length of a cut candidate noted).

Expected values come from the tests' own input and the standard library's `html.escape`.
"""

from __future__ import annotations

from typing import Any

import pytest
from p1_s13_world import Rest, adapter, escaped, new_type
from support.containers import HttpService

HOSTILE = '<img src=x onerror="window.__xss=1">'


def _review(candidates: list[str], **extra: Any) -> dict[str, Any]:
    return {"value_id": 1, "batch": 1, "value": "v", "context": "{}", "candidates": candidates,
            "ai_opinions": "o", **extra}  # fmt: skip


@pytest.mark.review
def test_RT3_suggestion_values_are_escaped(argilla: HttpService) -> None:
    rest = Rest(argilla)
    rest.wait_ready()
    hostile = {"note": HOSTILE, "other_entity_id": '</textarea><b>"x"</b> & y'}
    name = adapter(argilla).push_review(
        new_type(), [_review(["a"], suggestions=hostile)], agent="claude-opus"
    )
    ds_id = rest.must_dataset(name)["id"]
    by_id = {q["id"]: n for n, q in rest.questions(ds_id).items()}

    stored = rest.records(ds_id, "suggestions")[0]["suggestions"]

    got = {by_id[s["question_id"]]: s["value"] for s in stored}
    assert got == {q: escaped(v) for q, v in hostile.items()}, got  # before the fix: raw text


@pytest.mark.review
def test_RT5_more_candidates_than_labels_are_refused(argilla: HttpService) -> None:
    rest = Rest(argilla)
    rest.wait_ready()
    etype = new_type()

    with pytest.raises(ValueError, match="Fix:") as err:
        adapter(argilla).push_review(etype, [_review([f"cand{i}" for i in range(1, 26)])])

    assert "25" in str(err.value) and "20" in str(err.value), err.value
    assert rest.dataset(f"std_review_{etype}") is None  # nothing is created for a refused push


@pytest.mark.review
def test_RT5_a_candidate_with_a_line_break_is_refused(argilla: HttpService) -> None:
    rest = Rest(argilla)
    rest.wait_ready()
    etype = new_type()

    with pytest.raises(ValueError, match="Fix:") as err:
        adapter(argilla).push_review(etype, [_review(["Alpha", "Beta\nc1: Gamma (spoofed)"])])

    assert "c2" in str(err.value), err.value  # names the candidate
    assert rest.dataset(f"std_review_{etype}") is None


@pytest.mark.review
def test_RT5_a_cut_candidate_notes_the_full_length(argilla: HttpService) -> None:
    rest = Rest(argilla)
    rest.wait_ready()
    candidates = ["short", "a" * 5000, "last"]
    name = adapter(argilla).push_review(new_type(), [_review(candidates)])

    rec = rest.records(rest.must_dataset(name)["id"])[0]

    stored = rec["fields"]["candidates"]
    assert "a" * 2000 in stored and "a" * 2001 not in stored, len(stored)
    full = len("\n".join(f"c{i}: {c}" for i, c in enumerate(candidates, 1)))
    assert rec["metadata"].get("candidates_full_length") == full, rec["metadata"]


def _foreign_dataset(rest: Rest, name: str, field_names: list[str], markdown: bool) -> None:
    ds = rest.ok("POST", "/api/v1/datasets", {"name": name, "workspace_id": rest.workspace_id()})
    for f in field_names:
        rest.ok(
            "POST",
            f"/api/v1/datasets/{ds['id']}/fields",
            {"name": f, "title": f, "required": True,
             "settings": {"type": "text", "use_markdown": markdown}},
        )  # fmt: skip
    verdict = {
        "type": "label_selection",
        "options": [{"value": v, "text": v} for v in ("correct", "wrong")],  # at least two
    }
    for q, settings in (("verdict", verdict), ("note", {"type": "text", "use_markdown": False})):
        rest.ok(
            "POST",
            f"/api/v1/datasets/{ds['id']}/questions",
            {"name": q, "title": q, "required": q == "verdict", "settings": settings},
        )
    rest.ok("PUT", f"/api/v1/datasets/{ds['id']}/publish")


@pytest.mark.review
@pytest.mark.parametrize(
    ("field_names", "markdown"),
    [(["other"], False), (["value", "context", "approved_entity"], True)],
    ids=["other-fields", "markdown-on"],
)
def test_RT4_a_reused_dataset_with_other_settings_is_refused_with_a_fix(
    argilla: HttpService, field_names: list[str], markdown: bool
) -> None:
    rest = Rest(argilla)
    rest.wait_ready()
    etype = new_type()
    name = f"std_audit_{etype}"
    _foreign_dataset(rest, name, field_names, markdown)
    record = {"value_id": 1, "batch": 1, "value": "v", "context": "{}", "approved_entity": "1: x"}

    with pytest.raises(ValueError, match="Fix:") as err:  # before the fix: KeyError / no error
        adapter(argilla).push_audit(etype, [record])

    assert name in str(err.value), err.value
