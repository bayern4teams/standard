"""Shared helpers of the P1-S10 contract tests (20-phase-1.md P1-S10, undo; X1.2, design.md D14,
D17, #31, #128).

Every test drives the `std` CLI in a subprocess (03 §1.1): `std writeback undo --binding ID --batch
BATCH_ID` (owner-only, because it changes source data) puts back what the batch `BATCH_ID` wrote.
The worlds are the ones of the locked tests of the steps that write: `p1_s09_world.world`
(PostgreSQL, ID and status), `p1_s11_world.world` (PostgreSQL, in-place correction) and
`p1_s12_world.ch_world` (ClickHouse map); the test applies with `std writeback apply`, changes
the source or the mapping with its own SQL, runs the undo as the owner (a pseudo-terminal and a
typed confirmation, 02 §4) and reads the result with its own SQL as the server's admin (D1).

Expected values come from the plan's text and from the test's own calculation over the table it
loaded and over stdwork (L2). Nothing here imports `standard.*` (03 §2). The readings of the plan
the tests lock are in evidence/P1-S10/progress.md.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from p1_s04_world import owner_args, owner_run
from p1_s09_world import connect, work_rows
from support.containers import PgServer, WorkDb

SKIPPED_WORD = "skipped"


def table_hash(db: PgServer) -> str:
    """The SHA-256 of all rows of `public.t` with all columns (the plan's snapshot): the rows
    are read in full, sorted by their text, hashed one per line."""
    with connect(db, autocommit=True) as conn:
        rows = conn.execute("SELECT * FROM public.t").fetchall()
    text = "\n".join(sorted(repr(row) for row in rows))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- the CLI


def undo_text(binding_id: int, batch_id: int) -> str:
    """The confirmation of `std writeback undo` (progress.md choice 2): like `confirm action <id>
    add-id-columns` of P1-S04."""
    return f"confirm undo {binding_id} {batch_id}"


def undo(env: Path, binding_id: int, batch_id: int) -> tuple[int, str]:
    """`std writeback undo --binding ID --batch BATCH_ID` as the owner: (exit code, output)."""
    return owner_run(
        env,
        owner_args("writeback", "undo", "--binding", str(binding_id), "--batch", str(batch_id)),
        undo_text(binding_id, batch_id),
    )


def undo_ok(env: Path, binding_id: int, batch_id: int) -> str:
    code, printed = undo(env, binding_id, batch_id)
    assert code == 0, f"`std writeback undo` exited {code}:\n{printed[-2000:]}"
    return printed


# --------------------------------------------------------------------------- stdwork


def batches(work: WorkDb, binding_id: int) -> list[dict[str, Any]]:
    return work_rows(
        work, "SELECT * FROM work.write_batch WHERE binding_id = %s ORDER BY batch_id", [binding_id]
    )


def history_of(work: WorkDb, batch_id: int) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    """The history of one batch as stored: the per-row rows and the per-key rows (without the
    counter `rows_updated`, the only column that may change)."""
    rows = work_rows(
        work,
        "SELECT row_key::text, column_name, old_value, new_value, at FROM work.write_history "
        "WHERE batch_id = %s ORDER BY row_key::text, column_name",
        [batch_id],
    )
    keys = work_rows(
        work,
        "SELECT raw_value, context::text, old_entity::text, new_entity::text "
        "FROM work.write_history_key WHERE batch_id = %s ORDER BY raw_value, context::text",
        [batch_id],
    )
    return [tuple(r.values()) for r in rows], [tuple(r.values()) for r in keys]


def assert_undone(
    work: WorkDb,
    binding_id: int,
    batch_id: int,
    history_before: tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]],
    n_batches_before: int,
) -> dict[str, Any]:
    """The bookkeeping of the plan: the original batch is `undone`, exactly one new batch of kind
    `undo` is `done` and points to a `writeback.undo` event, and no history row of the original
    batch is gone or changed. Returns the undo batch."""
    after = batches(work, binding_id)
    by_id = {b["batch_id"]: b for b in after}
    assert by_id[batch_id]["status"] == "undone", f"batch {batch_id} is {by_id[batch_id]['status']}"
    assert len(after) == n_batches_before + 1, f"{len(after)} batches, {n_batches_before} before"
    [undo_batch] = [b for b in after if b["kind"] == "undo"]
    assert undo_batch["status"] == "done", undo_batch
    events = work_rows(
        work, "SELECT action FROM work.decision_event WHERE event_id = %s", [undo_batch["event_id"]]
    )
    assert events == [{"action": "writeback.undo"}], f"the undo batch has event {events}"
    assert history_of(work, batch_id) == history_before, "history rows of the batch changed"
    return undo_batch


def reported_skipped(work: WorkDb, printed: str) -> int | None:
    """The number of rows the undo reports as skipped (changed since the batch): an integer under a
    key that contains `skipped` in the payload of a `writeback.undo` event (summed), else the number
    next to the word `skipped` in what the command printed. None if it is neither (the plan says
    only that the count is reported, progress.md choice 3)."""
    found: list[int] = []

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            for k, v in x.items():
                if SKIPPED_WORD in str(k) and isinstance(v, int) and not isinstance(v, bool):
                    found.append(v)
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    for row in work_rows(
        work, "SELECT payload FROM work.decision_event WHERE action = 'writeback.undo'"
    ):
        walk(row["payload"])
    if found:
        return sum(found)
    for pattern in (rf"{SKIPPED_WORD}\W{{1,4}}(\d+)", rf"(\d+)\s+(?:\w+\s+){{0,2}}{SKIPPED_WORD}"):
        hits = [int(m) for m in re.findall(pattern, printed)]
        if hits:
            return sum(hits)
    return None
