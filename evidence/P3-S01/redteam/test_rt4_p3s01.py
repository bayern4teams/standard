"""Red-team probes of P3-S01 round 4 (F11 fix, commit c1b8fd8: `release_loaded` counts `validated` as
loaded). Not a contract test. Real CLI, real work DB, a fresh stdref per test, loopback servers only.
Run by path on the server: `pytest -q -p no:randomly -n 0 evidence/P3-S01/redteam/test_rt4_p3s01.py -s`.
Every probe prints `RT2 RT4n ...` (emit of the round-2 module).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"
HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent)]

from test_rt3_p3s01 import (  # noqa: E402, F401
    PSL, PSL_PATH, V1, V2, Srv, emit, events, failed_lines, flip, out, refdb, rels, ref_sql,
    ref_sql_work, rows, run_job, send, seam, setup_validated, short, w, work_db,
)


class State:
    etag = '"p1"'


def mutable_srv() -> Srv:
    return Srv(lambda h, n: send(h, 200, {"ETag": State.etag}, PSL) if h.path == PSL_PATH else send(h, 404))


def stage_tables(w: SimpleNamespace) -> list[str]:
    return [r[0] for r in ref_sql(w, "SELECT relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                                     "WHERE n.nspname='ref' AND position('stage_' in relname)=1 ORDER BY 1")]


def snap(w: SimpleNamespace) -> str:
    return (f"rels={rels(w,'psl')} stage_tables={stage_tables(w)} "
            f"release.*={ref_sql_work(w, 'SELECT action,count(*) FROM work.decision_event WHERE action LIKE %s GROUP BY 1 ORDER BY 1', ('release.%',))} "
            f"check_rows={ref_sql_work(w, 'SELECT count(*), count(*) FILTER (WHERE changed) FROM work.release_check WHERE source=%s', ('psl',))}")


def set_status(w: SimpleNamespace, version: str, status: str) -> None:
    ref_sql(w, "UPDATE ref.authority_release SET status=%s::ref.release_status WHERE version=%s RETURNING 1", (status, version))


def runs(w: SimpleNamespace, extra: dict[str, str], srv: Srv, tag: str, n: int = 3) -> None:
    for i in range(1, n + 1):
        g, es, ev = srv.count("GET"), events(w, "release.stage"), events(w, "release.validate")
        r, since = run_job(w, extra, {"psl"})
        emit(tag, f"run {i}: rc={r.returncode} new GETs={srv.count('GET')-g} rows={rows(w,'psl',since)} "
             f"stage+{events(w,'release.stage')-es} validate+{events(w,'release.validate')-ev} "
             f"fail=[{failed_lines(r)[:200]}] out=[{short(out(r),140)}]")


def test_rt4_validated_three_runs(w: SimpleNamespace) -> None:
    srv = mutable_srv(); extra = seam(srv)
    try:
        setup_validated(w, extra)
        emit("RT41", "before " + snap(w))
        runs(w, extra, srv, "RT41")
        emit("RT41", "after  " + snap(w))
    finally:
        srv.close()


def test_rt4_staged_release_still_retried_then_settles(w: SimpleNamespace) -> None:
    """A load that died after the INSERT leaves the release `staged`: it must still be retried once, then settle."""
    srv = mutable_srv(); extra = seam(srv)
    try:
        setup_validated(w, extra)
        set_status(w, V2, "staged")
        emit("RT42", "before " + snap(w))
        runs(w, extra, srv, "RT42")
        emit("RT42", "after  " + snap(w))
    finally:
        srv.close()


def test_rt4_rejected_release(w: SimpleNamespace) -> None:
    """A validated release that apply (P3-S04) later rejects: pending again, reported or restaged each run (known LIMIT)."""
    srv = mutable_srv(); extra = seam(srv)
    try:
        setup_validated(w, extra)
        set_status(w, V2, "rejected")
        emit("RT43", "before " + snap(w))
        runs(w, extra, srv, "RT43")
        emit("RT43", "after  " + snap(w))
    finally:
        srv.close()


def test_rt4_newer_version_while_older_validated(w: SimpleNamespace) -> None:
    srv = mutable_srv(); extra = seam(srv)
    try:
        setup_validated(w, extra)
        State.etag = '"p2"'  # the remote changed while V2 waits for apply
        emit("RT44", "before " + snap(w))
        runs(w, extra, srv, "RT44", 3)
        emit("RT44", "after  " + snap(w) + f" folders={sorted(p.name for p in (w.data/'releases'/'psl').iterdir())}")
        State.etag = '"p3"'
        runs(w, extra, srv, "RT44b", 2)
        emit("RT44b", "after  " + snap(w))
    finally:
        State.etag = '"p1"'
        srv.close()


def test_rt4_corrupt_validated_release_now(w: SimpleNamespace) -> None:
    srv = mutable_srv(); extra = seam(srv)
    try:
        setup_validated(w, extra)
        flip(w.data / "releases" / "psl" / V2)
        emit("RT45", "before " + snap(w))
        runs(w, extra, srv, "RT45", 2)
        emit("RT45", "after  " + snap(w))
        # what apply would do: the staged rows came from the good bytes; the load-time checksum check is skipped now
    finally:
        srv.close()


def test_rt4_failed_stage_then_validated_state(w: SimpleNamespace) -> None:
    """A never-loaded release: first run loads it (validated/active), second run does nothing."""
    srv = mutable_srv(); extra = seam(srv)
    try:
        from test_rt3_p3s01 import owner
        f = owner(w, extra, "fetch", "--source", "psl", "--version", V1)
        assert f.returncode == 0
        emit("RT46", "before " + snap(w))
        runs(w, extra, srv, "RT46", 2)
        emit("RT46", "after  " + snap(w))
    finally:
        srv.close()
