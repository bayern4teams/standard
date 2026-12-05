"""Helpers of the P3-S05 owner-decision tests 12 to 14 (decision-log #286; 40-phase-3.md P3-S05).

The three decisions (HANDOFF 2026-11-18 16:20Z, items 12, 13, 14, confirmed as #286):

- (12) Survivor: "the suggestion's target": a suggestion "B into A" keeps A, and the reviewer
  chooses the direction when accepting. `work.merge_suggestion` has no direction column (its
  CHECK only orders the pair), so the tests pin the direction the reviewer chose as the payload
  key `into` of the `review.approve` event of the suggestion (an owner item: the plan names no
  column and no key; the value is the surviving entity_id).
- (13) Executor: `std entity merge --accepted --actor NAME --actor-type human` (owner-only, under
  a terminal like a manual merge) performs every accepted `std_merge_suggest` item through the
  existing merge code — no second merge surface. The tests pin the command name as an option of
  the existing `entity merge` leaf (an owner item: the plan names no command).
- (14) GLEIF `MERGED`: loading a release whose record has `RegistrationStatus` `MERGED` with a
  successor creates a merge suggestion for review; it never merges anything. The successor column
  of the golden copy (LEI-CDF 3.1 CSV export, "GC Export Breaking Changes") is
  `Entity.SuccessorEntity.1.SuccessorLEI`; the generated release below carries it.

Reviewer decisions and suggestions are planted with the test's own SQL, in the shape
`std review pull` leaves them (`src/standard/review/queue.py` `_apply_suggestion`): a
`merge_suggestion` row with a `merge.suggest` event, then a status flip and a `review.approve` /
`review.reject` event of subject `(merge_suggestion, <suggestion_id>)`. Nothing here imports
`standard.*` (03 §2); expected values are the test's own calculation from its planted input (L2).
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path
from random import Random
from typing import Any

from contract.p0_s07.p0_s07_refdata import write_sums_and_manifest
from contract.p0_s09.p0_s09_refdata import lei as gen_lei
from contract.p2_s10.p2_s10_world import owner_run
from contract.p3_s04.p3_s04_world import rows
from contract.p3_s05.p3_s05_world import OWNER, MWorld, events_apply

REVIEWER = "p3s05-reviewer"
SUGGEST_REASON = "identical_trusted_name"  # a reason the locked 0003 CHECK allows

EVENT_SQL = (
    "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id, "
    "reason, evidence, payload) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb) "
    "RETURNING event_id"
)
SUGGESTION_SQL = (
    "INSERT INTO work.merge_suggestion (entity_a, entity_b, reason, evidence, event_id) "
    "VALUES (%s, %s, %s, %s::jsonb, %s) RETURNING suggestion_id"
)


def _insert_event(
    w: MWorld,
    actor: str,
    actor_type: str,
    action: str,
    subject_kind: str,
    subject_id: str,
    *,
    reason: str | None = None,
    evidence: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
) -> int:
    (row,) = rows(
        w.work_url,
        EVENT_SQL,
        (
            actor,
            actor_type,
            action,
            subject_kind,
            subject_id,
            reason,
            json.dumps(evidence or {}),
            json.dumps(payload or {}),
        ),  # fmt: skip
    )
    return int(row[0])


def plant_suggestion(w: MWorld, x: int, y: int, evidence: dict[str, Any]) -> int:
    """An `open` `work.merge_suggestion` row for the pair {x, y} (the row is ordered by the
    table's CHECK; its direction comes only from the accept) and its `merge.suggest` event."""
    event = _insert_event(
        w, "std refdata suggest", "system", "merge.suggest", "run", "refdata-suggest",
        payload={"counts": {SUGGEST_REASON: 1}},
    )  # fmt: skip
    (row,) = rows(
        w.work_url,
        SUGGESTION_SQL,
        (min(x, y), max(x, y), SUGGEST_REASON, json.dumps(evidence), event),
    )
    return int(row[0])


def decide(w: MWorld, suggestion_id: int, accept: bool, into: int | None = None) -> int:
    """The reviewer's decision, in the shape of P2-S07's pull: the status flip and one
    `review.approve` / `review.reject` event. An accept carries the chosen direction as
    payload `into` = the survivor (decision 12: the suggestion's target survives)."""
    action = "review.approve" if accept else "review.reject"
    event = _insert_event(
        w, REVIEWER, "human", action, "merge_suggestion", str(suggestion_id),
        evidence={"decision": "accept" if accept else "reject"},
        payload={"suggestion_id": suggestion_id, **({"into": into} if accept else {})},
    )  # fmt: skip
    rows(
        w.work_url,
        "UPDATE work.merge_suggestion SET status = %s WHERE suggestion_id = %s RETURNING status",
        ("accepted" if accept else "rejected", suggestion_id),
    )
    return event


def accept(w: MWorld, suggestion_id: int, into: int) -> int:
    return decide(w, suggestion_id, accept=True, into=into)


def reject(w: MWorld, suggestion_id: int) -> int:
    return decide(w, suggestion_id, accept=False)


def suggestion_row(w: MWorld, suggestion_id: int) -> tuple[Any, ...]:
    (row,) = rows(
        w.work_url,
        "SELECT entity_a, entity_b, status FROM work.merge_suggestion WHERE suggestion_id = %s",
        (suggestion_id,),
    )
    return row


def run_executor(w: MWorld) -> tuple[int, str]:
    """`std entity merge --accepted` (owner-only, under a terminal), then `std events apply`
    (idempotent, so the checks see the state whether or not the command applies itself). Returns
    (exit code, everything printed) without asserting the code: every test names its own
    expectation, so a missing command shows as a non-zero exit, not a helper error."""
    code, printed = owner_run(
        w.env, ["entity", "merge", "--accepted", "--actor", OWNER, "--actor-type", "human"]
    )
    events_apply(w.env)
    return code, printed


# --------------------------------------------------------------------------- GLEIF (decision 14)


def merge_ok_zip(path: Path, header: list[str], rows_: list[list[str]]) -> None:
    """A golden-copy zip: one CSV member named as the zip without `.zip`, every field quoted
    (the shape of `p0_s09_refdata._zip_csv`, copied because that module is locked)."""
    buf = io.StringIO(newline="")
    w = csv.writer(buf, quoting=csv.QUOTE_ALL)
    w.writerow(header)
    w.writerows(rows_)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(path.name.removesuffix(".zip"), buf.getvalue().encode("utf-8"))


# The lei2 columns a generated record fills: the set `write_gleif_release` writes (names empty),
# plus the LEI-CDF 3.1 CSV successor column of a `MERGED` record.
GLEIF_LEI_HEADER = (
    ["LEI", "Entity.LegalName", "Entity.LegalName.xmllang"]
    + [
        f"{base}.{n}{suffix}"
        for base in (
            "Entity.OtherEntityNames.OtherEntityName",
            "Entity.TransliteratedOtherEntityNames.TransliteratedOtherEntityName",
        )
        for n in range(1, 6)
        for suffix in ("", ".xmllang", ".type")
    ]
    + [
        "Entity.LegalAddress.Country",
        "Entity.LegalForm.EntityLegalFormCode",
        "Entity.EntityStatus",
        "Registration.RegistrationStatus",
        "Entity.SuccessorEntity.1.SuccessorLEI",
    ]  # fmt: skip
)
RR_HEADER = [
    "Relationship.StartNode.NodeID",
    "Relationship.EndNode.NodeID",
    "Relationship.RelationshipType",
    "Relationship.RelationshipStatus",
]


def gleif_record(lei: str, legal: str, status: str, successor: str = "") -> dict[str, str]:
    return {"lei": lei, "legal": legal, "status": status, "successor": successor}


def write_gleif_merged_release(data_dir: Path, version: str, records: list[dict[str, str]]) -> Path:
    """A generated gleif release (the shape of `p0_s09_refdata.write_gleif_release`) whose lei2
    header carries `Entity.SuccessorEntity.1.SuccessorLEI`; the rr file has only its header."""
    folder = data_dir / "releases" / "gleif" / version
    folder.mkdir(parents=True)
    stamp = version[:16].replace("-", "").replace(":", "").replace(" ", "-")
    body = []
    for rec in records:
        row = [rec["lei"], rec["legal"], "en"] + [""] * 30
        row += ["US", "", "ACTIVE", rec["status"], rec["successor"]]
        body.append(row)
    merge_ok_zip(
        folder / f"{stamp}-gleif-goldencopy-lei2-golden-copy.csv.zip", GLEIF_LEI_HEADER, body
    )
    merge_ok_zip(folder / f"{stamp}-gleif-goldencopy-rr-golden-copy.csv.zip", RR_HEADER, [])
    write_sums_and_manifest(folder, "gleif", version)
    return folder


# Two distinct generated LEIs with valid ISO 17442 check digits (the P0-S09 helper's rule), drawn
# with a fixed seed so the test's own input is reproducible. LEI_OTHER is a control record that
# never merges.
_LEI_RANDOM = Random(20261205)
LEI_MERGED = gen_lei(_LEI_RANDOM)
LEI_SUCCESSOR = gen_lei(_LEI_RANDOM)
LEI_OTHER = gen_lei(_LEI_RANDOM)
assert len({LEI_MERGED, LEI_SUCCESSOR, LEI_OTHER}) == 3
