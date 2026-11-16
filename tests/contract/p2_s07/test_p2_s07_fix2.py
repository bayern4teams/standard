"""P2-S07 fix round 2: tests X09 to X11 for the red-team findings F10 and F11 of round 2
(evidence/P2-S07/REDTEAM.md, "Round 2"; 30-phase-2.md P2-S07), marker `review`. F12 to F14 are
accepted lows and have no test. Real Postgres, real Argilla, real `std` command; no model.

Oracles (L2), none read from the code under test:

- X09 (F10, round-1 attack RT-6h, finding "a candidate name with a line break"): the names of a
  record's candidates are lines of the `candidates` field (`p2_s07_world` docstring, P1-S13
  schema), so a candidate must be one line; a name that `ref.entity_name` already holds (loaded
  from a release) with a line break or another control character is data, not a reason to fail the
  push of the whole type. The planted names are the test's own: the pushed label holds the same
  words on one line, with no control character (Unicode category Cc), and the entity ID stays in
  `review_item.candidates`.
- X10, X11 (F11): decision #120 and playbook RT-RULE-08 ("Global alias for a non-unique name
  through review: stored as scoped, with the message"); plan row `choice = c<n>`: global "**and**
  the name is unique among the current trusted names of the type". A `new_entity` answer gives the
  new entity the display value as a trusted global `common` name, so a global alias of the same
  name for another entity in the same pull makes the name global for two entities. As for two
  aliases (X06, F3): at most one entity holds the name globally. When the new entity comes first it
  holds it, and the alias is stored scoped to its binding with the "global blocked" note. When the
  alias comes first the plan fixes no rule for the new entity (its name is never scoped), so only
  the count of global holders is asserted.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from pathlib import Path
from typing import Any

import pytest
from p2_s07_world import (
    GLOBAL_BLOCKED,
    by_value,
    event_text,
    events_of,
    label_of,
    names_of,
    numbered,
    plant_candidates,
    plant_entity,
    push,
    ref_rows,
    review_answer,
    review_event_of,
    server_records,
    submit,
    value_ids,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb
from test_p2_s07_fix1 import add_rows, choose, mapping, pull, record_of, std, vids_for, world


def flat_ints(value: Any) -> set[int]:
    """Every integer in a JSON value, whatever its shape."""
    if isinstance(value, bool):
        return set()
    if isinstance(value, int):
        return {value}
    if isinstance(value, dict):
        return set().union(set(), *(flat_ints(v) for v in value.values()))
    if isinstance(value, list):
        return set().union(set(), *(flat_ints(v) for v in value))
    return set()


# --------------------------------------------------------------------------- X09 F10


@pytest.mark.review
def test_P2_S07_X09_reference_names_with_control_characters_do_not_fail_the_push(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> None:
    """Three reference entities named with `\\n`, `\\r\\n` and a control character, all candidates
    of one value (F10, RT-6h): the push succeeds, each pushed label is one clean line with the same
    words, the IDs stay in `review_item.candidates`, and an answer for a clean label is applied."""
    etype = "seniority"
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest):
        tag = w.prefix
        # (planted name, the words the label must hold). The control character of the third name
        # sits next to a space, so dropping it or turning it into a space gives the same words.
        planted = [
            (f"{tag} one\nline", f"{tag} one line"),
            (f"{tag} cr\r\nlf", f"{tag} cr lf"),
            (f"{tag} ctl\x01 end", f"{tag} ctl end"),
        ]
        ids = [plant_entity(w, etype, name) for name, _ in planted]
        for eid, (name, _) in zip(ids, planted, strict=True):
            stored = [r["name"] for r in names_of(w, eid)]
            assert stored == [name], f"precondition: entity {eid} holds {stored!r}, not {name!r}"
        (vid,) = value_ids(w)
        plant_candidates(w, vid, ids)
        r = run_std(["review", "push", "--type", etype], w.env)
        text = ((r.stdout or "") + (r.stderr or "")).strip()
        assert r.returncode == 0, (
            f"`std review push --type {etype}` exited {r.returncode} with reference names that "
            f"hold a line break or a control character (the whole type is not pushed): {text}"
        )
        record = by_value(server_records(rest, f"std_review_{etype}")).get(vid)
        assert record is not None, f"the value {vid} is not in Argilla after the push: {text}"
        lines = numbered(str(record["fields"]["candidates"]), "c")
        assert len(lines) == len(ids), (
            f"the candidates field has {len(lines)} numbered lines {lines}, expected {len(ids)}"
        )
        label_of_id: dict[int, str] = {}
        for n, line in lines.items():
            m = re.fullmatch(r"\s*(.*?)\s*\(id (\d+)\)\s*", line)
            assert m is not None, f"line c{n} {line!r} is not `<name> (id <n>)`"
            label_of_id[int(m.group(2))] = m.group(1)
        assert sorted(label_of_id) == sorted(ids), f"label IDs {label_of_id}, expected {ids}"
        for eid, (name, words) in zip(ids, planted, strict=True):
            label = label_of_id[eid]
            control = [c for c in label if unicodedata.category(c) == "Cc"]
            assert not control and label.split() == words.split(), (
                f"entity {eid} (planted {name!r}) is pushed as {label!r}: control characters "
                f"{control!r}; expected the words {words!r} on one line"
            )
        item = w.rows("SELECT candidates FROM work.review_item WHERE value_id = %s", [vid])
        assert len(item) == 1, f"{len(item)} review_item rows for value {vid}"
        stored_ids = flat_ints(item[0]["candidates"])
        assert set(ids) <= stored_ids, (
            f"review_item.candidates {json.dumps(item[0]['candidates'])} lacks the entity IDs "
            f"{ids}: the IDs must stay as they are"
        )
        rev = rest.new_user()
        record = record_of(w, rest, etype, vid)
        submit(rest, rev, record, review_answer(label_of(record, "c", planted[0][1])))
        rc, text = pull(w, etype)
        assert rc == 0, f"`std review pull` exited {rc}: {text}"
        assert mapping(w, vid)[:2] == ("resolved", ids[0]), (
            f"the answer for the clean label of entity {ids[0]} gives {mapping(w, vid)}"
        )


# --------------------------------------------------------------------------- X10, X11 F11


def twin_world(w: Any, rest: Any, etype: str, order: str) -> tuple[str, int, int, int, list[Any]]:
    """Twin values (same text, countries DE and FR); the DE twin is answered `new_entity`, the FR
    twin `global` for an existing entity, in the given order, one second apart. Returns the name,
    the DE and FR value IDs, the existing entity and the pull result."""
    tag = w.prefix
    twin = f"{tag} mix {order}"
    add_rows(w, [(twin, "DE"), (twin, "FR")])
    de, fr = vids_for(w, twin)
    z = plant_entity(w, etype, f"{tag} z {order}")
    plant_candidates(w, fr, [z])
    push(w, etype)
    rev = rest.new_user()
    steps = [
        lambda: submit(rest, rev, record_of(w, rest, etype, de), review_answer("new_entity")),
        lambda: choose(w, rest, rev, etype, fr, z, scope="global"),
    ]
    for step in steps if order == "new_first" else reversed(steps):
        step()
        time.sleep(1.1)  # the order of the answers is the order of `inserted_at`
    rc, text = pull(w, etype)
    rc2, text2 = std(w, "events", "apply")
    assert rc2 == 0, f"`std events apply` exited {rc2}: {text2}"
    return twin, de, fr, z, [rc, text]


def global_holders(w: Any, etype: str, twin: str) -> list[dict[str, Any]]:
    return ref_rows(
        w,
        "SELECT entity_id, name_type, scope_binding_id FROM ref.entity_name WHERE entity_type = %s "
        "AND norm_name = %s AND trusted AND valid_to IS NULL AND scope_binding_id IS NULL "
        "ORDER BY entity_id",
        [etype, twin],
    )


@pytest.mark.review
def test_P2_S07_X10_new_entity_then_global_alias_for_one_name_in_one_pull(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> None:
    """`new_entity` for the DE twin, then `global` for the FR twin, one pull (F11): one entity holds
    the name globally (the new one); the alias is scoped to its binding with "global blocked"."""
    etype = "industry"
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest):
        twin, de, fr, z, (rc, text) = twin_world(w, rest, etype, "new_first")
        assert rc == 0, f"`std review pull` exited {rc}: {text}"
        state, new_id, *_ = mapping(w, de)
        assert state == "resolved" and new_id not in (None, z), (
            f"the DE twin {de} is {mapping(w, de)}, expected resolved to a new entity"
        )
        holders = global_holders(w, etype, twin)
        owners = sorted({h["entity_id"] for h in holders})
        assert len(owners) <= 1, (
            f"{twin!r} is a global trusted name of entities {owners} {holders}: #120, a name is "
            "global only while no other entity has it"
        )
        alias = ref_rows(
            w,
            "SELECT scope_binding_id FROM ref.entity_name WHERE entity_id = %s AND norm_name = %s "
            "AND name_type = 'alias' AND trusted AND valid_to IS NULL",
            [z, twin],
        )
        assert [a["scope_binding_id"] for a in alias] == [w.binding_id], (
            f"alias rows of entity {z}: {alias}, expected one scoped to binding {w.binding_id}"
        )
        carried = GLOBAL_BLOCKED in event_text(review_event_of(w, fr)) + "".join(
            event_text(e) for e in events_of(w, "alias.add") if e["subject_id"] == str(z)
        )
        assert carried, f"no event of the FR twin {fr} carries {GLOBAL_BLOCKED!r}"


@pytest.mark.review
def test_P2_S07_X11_global_alias_then_new_entity_for_one_name_in_one_pull(
    request: pytest.FixtureRequest,
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
) -> None:
    """`global` for the FR twin, then `new_entity` for the DE twin, one pull (F11): at most one
    entity holds the name globally."""
    etype = "industry"
    with world(request, refdb, src_pg, work_db, tmp_path, etype) as (w, rest):
        twin, *_ = twin_world(w, rest, etype, "alias_first")
        holders = global_holders(w, etype, twin)
        owners = sorted({h["entity_id"] for h in holders})
        assert len(owners) <= 1, (
            f"{twin!r} is a global trusted name of entities {owners} {holders}: #120, a name is "
            "global only while no other entity has it"
        )
