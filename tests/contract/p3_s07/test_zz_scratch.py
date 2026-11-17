"""SCRATCH (removed before the TEST commit): proves the stop and restart helpers of T03."""

from __future__ import annotations

from pathlib import Path

from p3_s07_world import new_tag, own_pg_server, pg_prop, restart_source, stop_source
from support.containers import PgServer, WorkDb


def test_scratch_restart(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    tag = new_tag()
    with (
        own_pg_server() as srv,
        pg_prop(refdb, srv, work_db, tmp_path, tag, [f"{tag} a"], mode="W") as p,
    ):
        a = p.plant(f"{tag} a")
        p.run()
        p.apply()
        assert p.state() == {1: (a, "resolved")}
        stop_source(srv)
        restart_source(srv, p)
        assert p.state() == {1: (a, "resolved")}
        p.apply()
        assert p.state() == {1: (a, "resolved")}
