"""Red-team probes of P3-S01 round 3 (`std release daily`, fix commits 16d40b2 and 6a1ba4e). Not a
contract test. Real CLI, a real migrated work DB and a fresh stdref DB per test on the test server,
local loopback HTTP servers only, small fixtures, never `refdb_loaded`.
Run by path on the server: `pytest -q -p no:randomly -n 0 evidence/P3-S01/redteam/test_rt3_p3s01.py -s`.
Every probe prints `RT3 <id> ...`.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"
HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent)]

from test_rt2_p3s01 import (  # noqa: E402, F401
    GOOD, MOD, PATH, PSL, Srv, due, emit, events, failed_lines, folder_state, go, isco_server,
    ok_get, ok_head, out, refdb, rels, rows, send, short, w, work_db,
)
from p3_s01_world import registry_codes, utc_now, work_conn  # noqa: E402
from support.cli import run_std  # noqa: E402

PSL_PATH = "/public_suffix_list.dat"
V1, V2 = "2026-11-10", "2026-11-12"


def psl_srv() -> Srv:
    return Srv(lambda h, n: send(h, 200, {"ETag": '"p1"'}, PSL) if h.path == PSL_PATH else send(h, 404))


def seam(srv: Srv) -> dict[str, str]:
    return {"STD_TEST_SOURCE_URL_PSL": srv.url(PSL_PATH)}


def owner(w: SimpleNamespace, extra: dict[str, str], *args: str) -> Any:
    return run_std(["refdata", *args], w.env, extra_env=extra)


def setup_validated(w: SimpleNamespace, extra: dict[str, str]) -> None:
    """V1 active, V2 validated (the X08 state)."""
    for v in (V1, V2):
        f = owner(w, extra, "fetch", "--source", "psl", "--version", v)
        ld = owner(w, extra, "load", "--source", "psl", "--version", v)
        assert f.returncode == 0 and ld.returncode == 0, (out(f), out(ld))


def ref_sql(w: SimpleNamespace, query: str, args: tuple[Any, ...] = ()) -> list[Any]:
    with psycopg.connect(w.ref, autocommit=True) as c:
        return c.execute(query, args).fetchall()


def run_job(w: SimpleNamespace, extra: dict[str, str], codes: set[str]) -> tuple[Any, Any]:
    due(w, codes)
    since = utc_now()
    return go(w, extra), since


def still_due(w: SimpleNamespace, code: str) -> bool:
    return f"DUE: {code}" in go(w, {}, ["--dry-run"]).stdout


# ---------------------------------------------------------------- RT31 version policy per source

def test_rt3_version_policy_every_source(tmp_path: Path) -> None:
    """For every automatic source: what `resolve` does with the daily job's `None` (the same call the
    CLI makes without --version) and with an explicit version; REQUIRE / REFUSE / OPTIONAL."""
    import httpx

    from standard.refdata import fetch
    from standard.refdata.sources import SOURCES

    api = Srv(lambda h, n: send(h, 200, {"Content-Type": "application/json"}, json.dumps(
        {"data": {"publish_date": "2026-11-16 00:00:00",
                  "lei2": {"full_file": {"csv": {"url": "http://x/lei2.csv"}}},
                  "rr": {"full_file": {"csv": {"url": "http://x/rr.csv"}}}}}).encode()))
    os.environ["STD_TEST_SOURCE_URL_GLEIF"] = api.url("/api")
    lines = []
    try:
        with fetch.new_client() as c:
            for s in SOURCES.values():
                if s.manual:
                    continue
                res = {}
                for label, ov in (("none", None), ("explicit", "9.9-test")):
                    try:
                        res[label] = fetch.resolve(s, c, ov)[0]
                    except fetch.RefdataError as exc:
                        res[label] = "ERR:" + short(str(exc), 60)
                    except httpx.HTTPError as exc:
                        res[label] = f"NET:{type(exc).__name__}"
                policy = ("REQUIRE" if res["none"].startswith("ERR") and not res["explicit"].startswith("ERR")
                          else "REFUSE" if res["explicit"].startswith("ERR") and not res["none"].startswith("ERR")
                          else "NEITHER-WORKS" if res["none"].startswith("ERR") else "OPTIONAL")
                lines.append(f"{s.code}:{policy}(none->{res['none']})")
    finally:
        del os.environ["STD_TEST_SOURCE_URL_GLEIF"]
        api.close()
    emit("RT31", "daily passes None to fetch_release; CLI without --version passes None: " + "; ".join(lines))


# ---------------------------------------------------------------- RT32 `fetch` wrapper, CLI

def test_rt3_cli_fetch_wrapper(w: SimpleNamespace) -> None:
    srv = psl_srv()
    isco = isco_server(ok_head, ok_get)
    extra = {**seam(srv), "STD_TEST_SOURCE_URL_ISCO08": isco.url(PATH)}
    try:
        for name, args in (
            ("psl no version", ["fetch", "--source", "psl"]),
            ("psl again (present)", ["fetch", "--source", "psl"]),
            ("psl --version 2026-01-01", ["fetch", "--source", "psl", "--version", "2026-01-01"]),
            ("isco08 no version", ["fetch", "--source", "isco08"]),
            ("isco08 --version 08-2021", ["fetch", "--source", "isco08", "--version", "08-2021"]),
            ("isco08 --version 9", ["fetch", "--source", "isco08", "--version", "9"]),
            ("esco manual", ["fetch", "--source", "esco"]),
            ("wikidata (no files / qlever gate)", ["fetch", "--source", "wikidata"]),
            ("unknown source", ["fetch", "--source", "nope"]),
        ):
            r = owner(w, extra, *args)
            emit("RT32", f"{name}: rc={r.returncode} [{short(out(r),230)}]")
    finally:
        srv.close()
        isco.close()
    emit("RT32", f"files psl={folder_state(w,'psl')} isco08={folder_state(w,'isco08')}")


# ---------------------------------------------------------------- RT33 first time, never seen

def test_rt3_first_fetch_never_seen(w: SimpleNamespace) -> None:
    srv = psl_srv()
    isco = isco_server(ok_head, ok_get)
    extra = {**seam(srv), "STD_TEST_SOURCE_URL_ISCO08": isco.url(PATH)}
    try:
        r, since = run_job(w, extra, {"psl", "isco08"})
        emit("RT33", f"first job: rc={r.returncode} psl_rows={rows(w,'psl',since)} psl_rels={rels(w,'psl')} "
             f"isco_rows={rows(w,'isco08',since)} isco_rels={rels(w,'isco08')} files_psl={folder_state(w,'psl')} "
             f"GET psl={srv.count('GET')} isco={isco.count('GET')} out=[{short(out(r),250)}]")
        r, since = run_job(w, extra, {"psl", "isco08"})
        emit("RT33", f"second job (due again, remote unchanged): rc={r.returncode} psl_rows={rows(w,'psl',since)} "
             f"isco_rows={rows(w,'isco08',since)} GET psl={srv.count('GET')} isco={isco.count('GET')} "
             f"stage events={events(w,'release.stage')}")
    finally:
        srv.close()
        isco.close()


# ---------------------------------------------------------------- RT34 validated: reloaded every run

def test_rt3_validated_reloaded_each_run(w: SimpleNamespace) -> None:
    srv = psl_srv()
    extra = seam(srv)
    try:
        setup_validated(w, extra)
        rid = ref_sql(w, "SELECT release_id FROM ref.authority_release WHERE version=%s", (V2,))[0][0]
        emit("RT34", f"before: rels={rels(w,'psl')} release_id(V2)={rid}")
        for i in (1, 2, 3):
            g, es, ev = srv.count("GET"), events(w, "release.stage"), events(w, "release.validate")
            oid = ref_sql(w, "SELECT oid FROM pg_class WHERE relname=%s", (f"stage_{rid}",))
            t0 = time.time()
            r, since = run_job(w, extra, {"psl"})
            oid2 = ref_sql(w, "SELECT oid FROM pg_class WHERE relname=%s", (f"stage_{rid}",))
            emit("RT34", f"run {i}: rc={r.returncode} {time.time()-t0:.1f}s new GETs={srv.count('GET')-g} "
                 f"rows={rows(w,'psl',since)} rels={rels(w,'psl')} release.stage +{events(w,'release.stage')-es} "
                 f"release.validate +{events(w,'release.validate')-ev} stage table oid {oid}->{oid2} "
                 f"out=[{short(out(r),160)}]")
        emit("RT34", f"D1 sql: release_check rows psl={ref_sql_work(w, 'SELECT count(*), count(*) FILTER (WHERE changed) FROM work.release_check WHERE source=%s', ('psl',))}")
    finally:
        srv.close()


def ref_sql_work(w: SimpleNamespace, query: str, args: tuple[Any, ...] = ()) -> list[Any]:
    with work_conn(w.work) as c:
        return c.execute(query, args).fetchall()


# ---------------------------------------------------------------- RT35 corrupt release on disk

def flip(folder: Path) -> None:
    p = folder / "public_suffix_list.dat"
    b = bytearray(p.read_bytes())
    b[5] ^= 0x01
    p.write_bytes(bytes(b))


VARIANTS: dict[str, Any] = {
    "a data file: one byte flipped, same size (sha mismatch)": flip,
    "b data file truncated to 20 bytes": lambda f: (f / "public_suffix_list.dat").write_bytes(PSL[:20]),
    "c data file deleted (MANIFEST and SHA256SUMS kept)": lambda f: (f / "public_suffix_list.dat").unlink(),
    "d SHA256SUMS empty (interrupted write)": lambda f: (f / "SHA256SUMS").write_text(""),
    "e SHA256SUMS missing (crash between MANIFEST and SHA256SUMS)": lambda f: (f / "SHA256SUMS").unlink(),
    "f MANIFEST.json truncated (crash mid-write)": lambda f: (f / "MANIFEST.json").write_text('{"source": "psl", "ver'),
    "g MANIFEST.json without retrieved_at": lambda f: (f / "MANIFEST.json").write_text('{"source": "psl"}'),
}


def test_rt3_corrupt_validated_release(w: SimpleNamespace) -> None:
    srv = psl_srv()
    extra = seam(srv)
    try:
        setup_validated(w, extra)
        folder = w.data / "releases" / "psl" / V2
        backup = w.tmp / "backup"
        shutil.copytree(folder, backup)
        for name, damage in VARIANTS.items():
            damage(folder)
            g, es = srv.count("GET"), events(w, "release.stage")
            res = []
            for i in (1, 2):
                r, since = run_job(w, extra, {"psl"})
                res.append(f"run{i} rc={r.returncode} rows={rows(w,'psl',since)} fail=[{failed_lines(r)[:260]}]")
            dry = still_due(w, "psl")
            chk = owner(w, extra, "check", "--source", "psl")
            fetch2 = owner(w, extra, "fetch", "--source", "psl")
            emit("RT35", f"{name}: " + " | ".join(res) + f" | new GETs by the job={srv.count('GET')-g}"
                 f" (incl. owner fetch) release.stage +{events(w,'release.stage')-es} due_again={dry} "
                 f"rels={rels(w,'psl')} files={folder_state(w,'psl')} | `std refdata check` rc={chk.returncode} "
                 f"[{short(out(chk),150)}] | `std refdata fetch` rc={fetch2.returncode} [{short(out(fetch2),150)}]")
            # restore state: drop any folder the owner fetch made and restore V2
            for p in (w.data / "releases" / "psl").iterdir():
                if p.name not in (V1, V2):
                    shutil.rmtree(p)
            shutil.rmtree(folder)
            shutil.copytree(backup, folder)
    finally:
        srv.close()


# ---------------------------------------------------------------- RT36 operator deletes a release folder

def test_rt3_operator_deletes_folder_active_fixed_version(w: SimpleNamespace) -> None:
    isco = isco_server(ok_head, ok_get)
    extra = {"STD_TEST_SOURCE_URL_ISCO08": isco.url(PATH)}
    try:
        r, since = run_job(w, extra, {"isco08"})
        emit("RT36", f"initial: rc={r.returncode} rels={rels(w,'isco08')} GETs={isco.count('GET')}")
        shutil.rmtree(w.data / "releases" / "isco08")
        for i in (1, 2, 3):
            g = isco.count("GET")
            r, since = run_job(w, extra, {"isco08"})
            emit("RT36", f"folder deleted, run {i}: rc={r.returncode} new GETs={isco.count('GET')-g} "
                 f"rows={rows(w,'isco08',since)} rels={rels(w,'isco08')} files={folder_state(w,'isco08')} "
                 f"fail=[{failed_lines(r)[:250]}]")
    finally:
        isco.close()


def test_rt3_operator_deletes_folder_validated_psl(w: SimpleNamespace) -> None:
    srv = psl_srv()
    extra = seam(srv)
    try:
        setup_validated(w, extra)
        shutil.rmtree(w.data / "releases" / "psl" / V2)
        for i in (1, 2):
            g = srv.count("GET")
            r, since = run_job(w, extra, {"psl"})
            emit("RT36", f"psl V2 folder deleted, run {i}: rc={r.returncode} new GETs={srv.count('GET')-g} "
                 f"rows={rows(w,'psl',since)} rels={rels(w,'psl')} files={folder_state(w,'psl')} "
                 f"fail=[{failed_lines(r)[:250]}]")
    finally:
        srv.close()


# ---------------------------------------------------------------- RT37 concurrency on one release

def concurrent(w: SimpleNamespace, extra: dict[str, str], n: int) -> list[Any]:
    import threading

    res: list[Any] = [None] * n

    def job(i: int) -> None:
        res[i] = go(w, extra)

    ts = [threading.Thread(target=job, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return res


def test_rt3_concurrent_load_of_unloaded_release(w: SimpleNamespace) -> None:
    srv = psl_srv()
    extra = seam(srv)
    try:
        f = owner(w, extra, "fetch", "--source", "psl", "--version", V1)  # fetched, never loaded
        assert f.returncode == 0, out(f)
        due(w, {"psl"})
        since = utc_now()
        res = concurrent(w, extra, 3)
        emit("RT37", f"3 jobs, V1 fetched never loaded: rcs={[r.returncode for r in res]} rels={rels(w,'psl')} "
             f"rows={rows(w,'psl',since)} activate={events(w,'release.activate')} stage={events(w,'release.stage')} "
             f"validate={events(w,'release.validate')} versions_rows="
             f"{ref_sql(w, 'SELECT release_id, count(*) FROM ref.external_concept_version GROUP BY 1 ORDER BY 1')}")
        for i, r in enumerate(res):
            emit("RT37", f"job {i}: [{short(out(r),350)}]")
    finally:
        srv.close()


def test_rt3_concurrent_reload_of_validated_release(w: SimpleNamespace) -> None:
    srv = psl_srv()
    extra = seam(srv)
    try:
        setup_validated(w, extra)
        for attempt in (1, 2):
            due(w, {"psl"})
            since = utc_now()
            res = concurrent(w, extra, 3)
            emit("RT37", f"3 jobs, V2 validated (attempt {attempt}): rcs={[r.returncode for r in res]} "
                 f"rels={rels(w,'psl')} rows={rows(w,'psl',since)} stage={events(w,'release.stage')} "
                 f"validate={events(w,'release.validate')} stage tables="
                 f"{ref_sql(w, 'SELECT relname FROM pg_class WHERE relname LIKE %s ORDER BY 1', ('stage_%',))}")
            for i, r in enumerate(res):
                emit("RT37", f"  job {i}: [{short(out(r),300)}]")
    finally:
        srv.close()
