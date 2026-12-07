"""P1-S10 red team round 4 (evidence/P1-S10/REDTEAM.md, Round 4): attacks on the RT-14 fix
(`3335b82`: `load_undo` carries every key shape of the batch's history; `row_key_join` OR-groups
them, parenthesized, over `keys_statement`'s not-history guard, `rows_statement` and both
`held_statement` counts).

R0: the RT-14 repro (`probe_s10_r3_new.py::test_n2`) byte-level, with the fix's full-fidelity
    expectations: exit 0, EVERY row back under its own chunk's shape, honest counts, inert retry.
N1: THREE chunks, TWO re-keys mid-batch (`[id]` -> `[id,note]` -> back to `[id]`): the history
    holds a shape that is not first and not last; `load_undo`'s first-seen order and the OR-group
    must join every row anyway (the last-row default of round 3 would pick `[id]` here and leave
    chunk 2's rows behind, a partial undo that exits 0 — RT-14's class with a different shape set).
N2: the degenerate OR-group: a mid-batch re-key to the SAME stored shape spelled in the other
    order (`[id,note]` -> `[note,id]`); `write_history.row_key` is jsonb (canonical order), so
    both name-lists build key expressions equal to every such history row: no double counting
    (the UPDATE counts distinct rows, the held counts must not inflate), no false refusal, every
    row back exactly once.
N3: lock semantics on a mixed-shape batch (RT-5's lock, held until `work` closes): a hand-held
    advisory lock refuses BOTH a new apply and the undo with the coded message and changes
    nothing; after the release the undo of the mixed-shape batch runs to full fidelity.

Every assertion is my own SQL (per-row restore, `work.write_history`, `work.write_batch`) and
the CLI's own reported numbers. Run from the repo root:
`pytest evidence/P1-S10/redteam/probe_s10_r4_new.py -s` — the `PROBE` lines go into REDTEAM.md.
"""

from __future__ import annotations

import random
import re
from pathlib import Path

import psycopg
import pytest

REPO = Path(__file__).resolve().parents[3]
import sys  # noqa: E402

sys.path[:0] = [
    str(REPO / "tests"),
    *[str(REPO / "tests" / "contract" / d) for d in sorted(
        p.name for p in (REPO / "tests" / "contract").iterdir()
        if p.is_dir() and any(p.glob("*_world.py"))
    )],
]  # fmt: skip

import os  # noqa: E402

os.environ["RYUK_CONTAINER_IMAGE"] = (
    "testcontainers/ryuk:0.8.1"
    "@sha256:bf3f74a47dee0acda89aba4b2fc9c7fdcf994a084db02a2d06566f07baae022e"
)
os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"

from p1_s09_world import CRASH, connect, work_rows  # noqa: E402
from p1_s10_world import assert_undone, batches, history_of, reported_skipped, table_hash, undo  # noqa: E402
from p1_s11_world import Unit, english, entities, source_rows, spellings, world  # noqa: E402
from support.containers import PgServer, WorkDb  # noqa: E402

pytest_plugins = ["support.containers"]
SEED = 20261208
LOCK_CLASS = 0x57424B  # pg.LOCK_CLASS of writeback (apply and undo share it, RT-5)
EXIT_CRASH = 70
REPORT = re.compile(r"(\d+) rows? put back, rows? skipped: (\d+)")


@pytest.fixture
def rng() -> random.Random:
    return random.Random(SEED)


def say(msg: str) -> None:
    print("PROBE " + msg, flush=True)


def last(printed: str) -> str:
    lines = printed.strip().splitlines()
    return lines[-1][:200] if lines else ""


def set_key(work: WorkDb, binding_id: int, key: list[str]) -> None:
    """The DBA re-keys the binding (what a profile re-run stores in the binding)."""
    with psycopg.connect(work.admin_url(), autocommit=True) as c:
        c.execute(
            "UPDATE work.source_binding SET row_key = %s WHERE binding_id = %s", [key, binding_id]
        )


def stored_shapes(work: WorkDb, batch_id: int) -> dict[tuple[str, ...], int]:
    """{jsonb-canonical key-name set -> rows} of the batch's history (the storage view)."""
    return {
        tuple(r["ks"]): r["count"]
        for r in work_rows(
            work,
            "SELECT (SELECT array_agg(k) FROM jsonb_object_keys(row_key) k) AS ks, count(*) "
            "FROM work.write_history WHERE batch_id=%s GROUP BY 1",
            [batch_id],
        )
    }


def counts(printed: str) -> tuple[int, int]:
    """(put back, skipped) from the undo's own report line (its last match)."""
    hits = REPORT.findall(printed)
    assert hits, f"the undo never printed a put-back/skipped report:\n{printed[-400:]}"
    return int(hits[-1][0]), int(hits[-1][1])


def two_units() -> tuple[list[list[str]], list[tuple[list[str], str, str, int]]]:
    """Two name sets (entities()) and the decision-unit spec (round-3 N2 shape: raws, state,
    match, entity index) — the tests map the index through the ids from entities()."""
    return (
        [[english("canon a")], [english("canon b")]],
        [(spellings("red one"), "resolved", "exact", 0),
         (spellings("green one"), "resolved", "exact", 1)],
    )  # fmt: skip


def fidelity(w, binding_id: int, batch_id: int, rows0, before: str, n_batches: int, hist0) -> None:
    """The full-fidelity undo assertions of the fix (per-row, my own SQL, honest counts)."""
    code, printed = undo(w.env, binding_id, batch_id)
    put_back, skipped = (counts(printed) if code == 0 else (-1, -1))
    rows_b = source_rows(w.db)
    changed = [rid for rid in rows0 if rows0[rid] != rows_b.get(rid)]
    written = {
        r["new_value"]
        for r in work_rows(
            w.work,
            "SELECT DISTINCT new_value FROM work.write_history WHERE batch_id=%s",
            [batch_id],
        )
    }
    left = sum(1 for v in rows_b.values() if v[0] in written)
    say(f"undo: exit {code}, put back {put_back}, skipped {skipped}, rows differing per-row "
        f"{len(changed)}, rows holding a written name {left}, hash restored "
        f"{table_hash(w.db) == before}: {last(printed)}")
    assert code == 0, f"undo exited {code}:\n{printed[-1500:]}"
    assert not changed, f"{len(changed)} rows differ from the loaded table per-row"
    assert left == 0, f"{left} rows still hold a written name"
    assert table_hash(w.db) == before, "the table hash differs from before the apply"
    n_hist = sum(stored_shapes(w.work, batch_id).values())
    assert (put_back, skipped) == (n_hist, 0), (
        f"the undo reported {put_back}/{skipped}, my history holds {n_hist} rows"
    )
    assert reported_skipped(w.work, printed) in (0, None), "the event reports a non-zero skipped"
    assert_undone(w.work, binding_id, batch_id, hist0, n_batches)
    code2, printed2 = undo(w.env, binding_id, batch_id)  # inert retry
    st = [x["status"] for x in batches(w.work, binding_id)]
    say(f"retry of the undone batch: exit {code2}, statuses {st}, hash still restored "
        f"{table_hash(w.db) == before}: {last(printed2)}")
    assert code2 == 1 and table_hash(w.db) == before, "the retry changed the table"


def test_r0_rt14_repro_byte_level(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """RT-14 repro byte-level (crash after chunk 1, re-key, resume, undo) with the fix's
    fidelity: no partial undo that exits 0 — now every row is back."""
    name_sets, spec = two_units()
    with entities(refdb, "skill", name_sets) as ids:
        units = [Unit(r, s, m, None if e is None else ids[e]) for r, s, m, e in spec]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=200) as w:
            before = table_hash(w.db)
            rows0 = source_rows(w.db)
            crashed = w.apply(chunk_rows=100, extra_env={CRASH: "1"})
            [b] = w.batches()
            say(f"R0 crash apply exit {crashed.returncode}: batch {b['status']}, "
                f"chunks {b['chunks_done']}/{b['chunks_total']}")
            set_key(w.work, w.binding_id, ["id", "note"])
            w.apply_ok(chunk_rows=100)  # the same batch resumes with the new key shape
            shapes = stored_shapes(w.work, b["batch_id"])
            say(f"R0 resumed: history key shapes {shapes}")
            assert len(shapes) == 2, f"the batch history does not hold two shapes: {shapes}"
            hist0 = history_of(w.work, b["batch_id"])
            fidelity(w, w.binding_id, b["batch_id"], rows0, before, 1, hist0)


def test_n1_two_rekeys_three_shapes_two_lists(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """TWO re-keys in a 9-chunk batch: `[id]` (chunk 1), `[id,note]` (chunk 2), `[id]` again
    (chunks 3..9). The last history row is shape `[id]` — the round-3 bug class in its strongest
    form (the first fix would have restored the majority and silently dropped chunk 2)."""
    name_sets, spec = two_units()
    with entities(refdb, "skill", name_sets) as ids:
        units = [Unit(r, s, m, None if e is None else ids[e]) for r, s, m, e in spec]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=150) as w:
            before = table_hash(w.db)
            rows0 = source_rows(w.db)
            key0 = [
                k for k in work_rows(
                    w.work, "SELECT row_key FROM work.source_binding WHERE binding_id=%s",
                    [w.binding_id],
                )[0]["row_key"]
            ]  # fmt: skip
            say(f"N1 binding row key before the apply: {key0}")
            c1 = w.apply(chunk_rows=100, extra_env={CRASH: "1"})
            [b] = w.batches()
            assert c1.returncode == EXIT_CRASH, f"run 1 exit {c1.returncode}"
            set_key(w.work, w.binding_id, ["id", "note"])
            c2 = w.apply(chunk_rows=100, extra_env={CRASH: "2"})
            assert c2.returncode == EXIT_CRASH, f"run 2 exit {c2.returncode}"
            set_key(w.work, w.binding_id, key0)  # back to the original key for chunks 3..9
            w.apply_ok(chunk_rows=100)
            shapes = stored_shapes(w.work, b["batch_id"])
            say(f"N1 double re-key: history key shapes {shapes}")
            assert len(shapes) == 2 and tuple(sorted(key0)) in shapes and ("id", "note") in shapes, (
                f"unexpected shape set: {shapes}"
            )
            hist0 = history_of(w.work, b["batch_id"])
            fidelity(w, w.binding_id, b["batch_id"], rows0, before, 1, hist0)


def test_n2_degenerate_same_shape_rekey(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """Mid-batch re-key `[id,note]` -> `[note,id]`: the two name-lists build key expressions
    that are equal as jsonb for EVERY such history row (jsonb canonicalizes key order), so the
    OR-group arms overlap completely. The undo must not double-count a row (UPDATE counts
    distinct; `held_statement` counts must stay exact) and must not refuse a clean batch."""
    name_sets, spec = two_units()
    with entities(refdb, "skill", name_sets) as ids:
        units = [Unit(r, s, m, None if e is None else ids[e]) for r, s, m, e in spec]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=100) as w:
            before = table_hash(w.db)
            rows0 = source_rows(w.db)
            c1 = w.apply(chunk_rows=100, extra_env={CRASH: "1"})
            [b] = w.batches()
            assert c1.returncode == EXIT_CRASH, f"run 1 exit {c1.returncode}"
            set_key(w.work, w.binding_id, ["id", "note"])
            c2 = w.apply(chunk_rows=100, extra_env={CRASH: "2"})
            assert c2.returncode == EXIT_CRASH, f"run 2 exit {c2.returncode}"
            set_key(w.work, w.binding_id, ["note", "id"])  # the same stored shape, other order
            w.apply_ok(chunk_rows=100)
            shapes = stored_shapes(w.work, b["batch_id"])
            say(f"N2 same-shape re-key: history key shapes {shapes}")
            assert set(shapes) == {("id",), ("id", "note")}, (
                f"unexpected shape set: {shapes}"
            )
            n_hist = sum(shapes.values())
            hist0 = history_of(w.work, b["batch_id"])
            fidelity(w, w.binding_id, b["batch_id"], rows0, before, 1, hist0)
            say(f"N2 honest counts held: {n_hist} history rows, one UPDATE each")


def test_n3_lock_holds_over_a_mixed_shape_batch(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """The undo of a batch that holds two key shapes takes the SAME per-binding advisory lock
    as apply (one lock for both databases, held until `work` closes). Hand-held lock: a new
    apply and the undo are both refused with the coded message, the batch stays `done`, the
    table unchanged; after the release the undo runs to full fidelity (no false refusal)."""
    name_sets, spec = two_units()
    with entities(refdb, "skill", name_sets) as ids:
        units = [Unit(r, s, m, None if e is None else ids[e]) for r, s, m, e in spec]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=50) as w:
            before = table_hash(w.db)
            rows0 = source_rows(w.db)
            c1 = w.apply(chunk_rows=100, extra_env={CRASH: "1"})
            [b] = w.batches()
            assert c1.returncode == EXIT_CRASH, f"run 1 exit {c1.returncode}"
            set_key(w.work, w.binding_id, ["id", "note"])
            w.apply_ok(chunk_rows=100)
            assert len(stored_shapes(w.work, b["batch_id"])) == 2, "not a mixed-shape batch"
            after_apply = table_hash(w.db)  # the written state the refusals must not move
            hold = psycopg.connect(work_db.admin_url(), autocommit=True)
            got = hold.execute(
                "SELECT pg_try_advisory_lock(%s, %s::int)", [LOCK_CLASS, w.binding_id]
            ).fetchone()[0]
            assert got is True, "could not take the writeback advisory lock by hand"
            try:
                a = w.apply(chunk_rows=100)  # a NEW apply must not start while a run holds it
                u_code, u_printed = undo(w.env, w.binding_id, b["batch_id"])
                after = [x["status"] for x in batches(w.work, w.binding_id)]
                say(f"N3 lock held: apply exit {a.returncode}, undo exit {u_code}, statuses "
                    f"{after}, written table unchanged {table_hash(w.db) == after_apply}")
                assert a.returncode == 1 and "is running for binding" in (a.stdout + a.stderr) \
                    and "Fix:" in (a.stdout + a.stderr), (  # fmt: skip
                    f"apply while locked: exit {a.returncode}\n{(a.stdout + a.stderr)[-400:]}"
                )
                assert u_code == 1 and "command is running" in u_printed and "Fix:" in u_printed, (
                    f"undo while locked: exit {u_code}: {last(u_printed)}"
                )
                this_batch = [x for x in batches(w.work, w.binding_id) if x["batch_id"] == b["batch_id"]]
                assert [x["status"] for x in this_batch] == ["done"], after  # fmt: skip
                assert table_hash(w.db) != before, "the source table was already restored"
            finally:
                hold.execute(
                    "SELECT pg_advisory_unlock(%s, %s::int)", [LOCK_CLASS, w.binding_id]
                )
                hold.close()
            hist0 = history_of(w.work, b["batch_id"])
            fidelity(w, w.binding_id, b["batch_id"], rows0, before, 1, hist0)
