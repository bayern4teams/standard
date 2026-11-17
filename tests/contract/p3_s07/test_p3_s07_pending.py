"""P3-S07 contract tests T03 and T05 (40-phase-3.md P3-S07, propagation).

T03: the source database is stopped when propagation runs. The mapping change stays, the binding is
in `work.writeback_pending`, and `std writeback apply --pending` after the restart writes it. The
source is a PostgreSQL container that the test starts, stops and starts again itself (the session's
`src_pg` serves other tests and stays up); Docker gives the restarted container a new host port, so
the test moves the `.env` of its world to it.

T05: mode R. Propagation writes nothing, proved as 03 §10 says for PostgreSQL: the counters
`n_tup_ins`, `n_tup_upd`, `n_tup_del` of `pg_stat_user_tables` and `information_schema.columns` are
the same before and after (plus the rows), and the command reports "stdwork only". The app user owns
the table, so only the mode keeps the source untouched (P1-S04 T02).
"""

from __future__ import annotations

from pathlib import Path

from contract.p3_s04.p3_s04_world import events_apply
from p3_s07_world import (
    current_entities,
    merge,
    new_tag,
    own_pg_server,
    pending_rows,
    pg_prop,
    pg_read_only,
    redirects,
    restart_source,
    source_counters,
    std_ok,
    stop_source,
    write_batches,
)
from support.containers import PgServer, WorkDb

RESOLVED = "resolved"


def test_P3_S07_T03_a_stopped_source_keeps_the_mapping_change_and_pending_writes_it_later(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    tag = new_tag()
    values = [f"{tag} alpha", f"{tag} alpha", f"{tag} beta"]
    with own_pg_server() as srv, pg_prop(refdb, srv, work_db, tmp_path, tag, values, mode="W") as p:
        a = p.plant(f"{p.tag} alpha")
        b = p.plant(f"{p.tag} beta")
        p.run()
        p.apply()
        written = {1: (a, RESOLVED), 2: (a, RESOLVED), 3: (b, RESOLVED)}
        assert p.state() == written, f"rows written before the stop: {p.state()}"

        stop_source(srv)
        try:  # the source is started again whatever happens, so that the world can be removed
            merge(p.env, a, b)  # the plan names no exit code for a failed write-back
            events_apply(p.env)  # the outbox needs stdref only; the source stays down

            # The mapping change stays: A is merged into B, and the values of A are mapped to B.
            assert redirects(p.ref_url) == [(a, b)], (
                f"redirects after the merge: {redirects(p.ref_url)}"
            )
            assert current_entities(p.work_url, p.binding_id) == {
                f"{tag} alpha": b,
                f"{tag} beta": b,
            }, "the mapping change was rolled back or never made"
            found = pending_rows(p.work_url)
            assert [r[0] for r in found] == [p.binding_id], f"work.writeback_pending rows: {found}"
            assert found[0][1] is not None and str(found[0][2]).strip(), f"since/reason: {found[0]}"
        finally:
            restart_source(srv, p)
        assert p.state() == written, "the source changed while it was down"

        std_ok(p.env, "writeback", "apply", "--pending")

        want = {1: (b, RESOLVED), 2: (b, RESOLVED), 3: (b, RESOLVED)}
        assert p.state() == want, f"rows after `--pending`: {p.state()}, expected {want}"
        assert pending_rows(p.work_url) == [], f"still pending: {pending_rows(p.work_url)}"


def test_P3_S07_T05_mode_r_propagation_writes_nothing_and_reports_stdwork_only(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    tag = new_tag()
    values = [f"{tag} alpha", f"{tag} alpha", f"{tag} beta", f"{tag} stray"]
    with pg_read_only(refdb, src_pg, work_db, tmp_path, tag, values) as w:
        p = w.prop
        a = p.plant(f"{tag} alpha")
        b = p.plant(f"{tag} beta")
        p.run()
        assert current_entities(p.work_url, p.binding_id)[f"{tag} alpha"] == a
        before = source_counters(w.db)

        code, printed = merge(p.env, a, b)

        assert code == 0, f"`std entity merge` in mode R exited {code}:\n{printed[-2000:]}"
        assert "stdwork only" in printed.lower(), (
            f"the merge does not report that the results are in stdwork only:\n{printed[-1500:]}"
        )
        assert source_counters(w.db) == before, "the source changed in mode R"
        assert write_batches(p.work_url, p.binding_id) == 0, "a write batch exists in mode R"
        assert current_entities(p.work_url, p.binding_id)[f"{tag} alpha"] == b, (
            "the mapping change was not made"
        )
