"""Red-team probes of P2-S10, round 3 (attacks on 3b2e70f: `audit/pause.py::NEW_VERSION_SQL` reads the
table, highest version; `match/policy.py` family compare strip().casefold()). Not a contract test.
Run by path on the server:
`pytest -q -p no:randomly -n 0 evidence/P2-S10/redteam/test_rt_p2s10_r3.py -s`.
Every probe prints `RT3 <id> ...`. Real commands, real migrated work DB, no mocks. Small fixtures only.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

import psycopg

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"
HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[3] / "tests"), str(HERE.parents[3] / "tests/contract/p2_s10"),
                str(HERE.parent)]  # fmt: skip

from p2_s10_world import (  # noqa: E402
    ACTOR,
    OTHER_TYPE,
    TYPE,
    approve_args,
    make_env,
    owner_run,
    register_args,
    register_models,
    write_report,
)
from support.containers import PgServer, WorkDb, refdb, work_db  # noqa: E402, F401
from test_rt_p2s10_r2 import (  # noqa: E402
    FIG,
    cols_of,
    go,
    make_report,
    n_events,
    stored,
)

MEANT = {"version", "tier0_paused", "event_id"}


def emit(rt: str, text: str) -> None:
    print(f"RT3 {rt} {text}", flush=True)


def row(conn: psycopg.Connection[Any], etype: str, version: int) -> dict[str, str | None]:
    cols = cols_of(conn)
    r = conn.execute(
        "SELECT " + ", ".join(f'"{c}"::text' for c in cols) + " FROM work.match_policy_version "
        "WHERE entity_type=%s AND version=%s", [etype, version]).fetchone()  # fmt: skip
    assert r is not None, f"no {etype} v{version}"
    return dict(zip(cols, r))


def top(conn: psycopg.Connection[Any], etype: str) -> int:
    r = conn.execute("SELECT max(version) FROM work.match_policy_version WHERE entity_type=%s",
                     [etype]).fetchone()  # fmt: skip
    return int(r[0]) if r and r[0] is not None else -1  # type: ignore[index]


def changed(conn: psycopg.Connection[Any], etype: str, a: int, b: int) -> Any:
    ra, rb = row(conn, etype, a), row(conn, etype, b)
    return {c: (ra[c], rb[c]) for c in rb if c not in MEANT and ra[c] != rb[c]} or "nothing"


def clone(conn: psycopg.Connection[Any], etype: str, src: int, version: int,
          over: dict[str, Any]) -> None:  # fmt: skip
    """A new version row = row src with `over` set (jsonb, so NULL stays NULL for any column)."""
    import json

    conn.execute(
        "INSERT INTO work.match_policy_version SELECT (jsonb_populate_record("
        "NULL::work.match_policy_version, to_jsonb(t) || %s::jsonb)).* FROM "
        "work.match_policy_version t WHERE entity_type=%s AND version=%s",
        [json.dumps({"version": version, **over}), etype, src])  # fmt: skip


def test_rt3_pause_columns_and_versions(refdb: PgServer, work_db: WorkDb, tmp_path: Path,  # noqa: F811
                                        monkeypatch: Any) -> None:  # fmt: skip
    from standard.audit import pause as audit_pause

    env = make_env(tmp_path, refdb, work_db)
    register_models(env)
    rep = make_report(tmp_path / "rep")
    code, printed = owner_run(env, approve_args(rep))
    assert code == 0, printed[-1500:]
    monkeypatch.chdir(tmp_path)
    url = work_db.admin_url()
    with psycopg.connect(url, autocommit=True) as conn:
        # ---- (1) columns added later by ALTER TABLE alone (the view is NOT recreated)
        conn.execute("ALTER TABLE work.match_policy_version ADD COLUMN ex1 text DEFAULT 'dflt'")
        conn.execute("ALTER TABLE work.match_policy_version ADD COLUMN ex2 int NOT NULL DEFAULT 5")
        conn.execute("ALTER TABLE work.match_policy_version ADD COLUMN ex3 text")
        # (2) several versions with different values; a version inserted later but LOWER than the
        # highest; a gap; each with its own marker in every added column.
        clone(conn, TYPE, 2, 3, {"ex1": "v3", "ex2": 30, "ex3": "v3", "tier3_band_low": 0.31})
        clone(conn, TYPE, 2, 4, {"ex1": None, "ex2": 40, "ex3": "v4", "tier3_band_low": 0.41})
        clone(conn, TYPE, 2, 10, {"ex1": "v10", "ex2": 100, "ex3": None, "tier3_band_low": 0.101,
                                  "trgm_threshold": 0.77})  # fmt: skip
        clone(conn, TYPE, 2, 7, {"ex1": "v7", "ex2": 70, "ex3": "v7", "tier3_band_low": 0.07})  # inserted after v10
        # a second entity type with its own values (seed v1, plus a distinct v2)
        conn.execute("SELECT 1")
        clone(conn, OTHER_TYPE, 1, 2, {"ex1": "skill2", "ex2": 222, "ex3": "skill2",
                                       "embedder_model": "skill-embed", "tier3_band_low": 0.22})  # fmt: skip
        e0 = {t: top(conn, t) for t in (TYPE, OTHER_TYPE)}
        emit("A00.start", f"tops={e0}")
    with psycopg.connect(url) as conn:
        audit_pause.pause(conn, TYPE, FIG)
        conn.commit()
    with psycopg.connect(url, autocommit=True) as conn:
        t = top(conn, TYPE)
        emit("A01.pause_of_v10", f"{TYPE} top 10 -> {t} paused={row(conn, TYPE, t)['tier0_paused']} "
             f"vs v10: {changed(conn, TYPE, 10, t)}; skill top {top(conn, OTHER_TYPE)} (was "
             f"{e0[OTHER_TYPE]})")  # fmt: skip
    code, printed = owner_run(env, ["audit", "resume", "--type", TYPE, "--actor", ACTOR,
                                    "--actor-type", "human"])  # fmt: skip
    emit("A02.resume", f"exit={code} :: {printed.strip().splitlines()[-1][:100]}")
    with psycopg.connect(url) as conn:
        audit_pause.pause(conn, TYPE, FIG)
        conn.commit()
    with psycopg.connect(url, autocommit=True) as conn:
        t2 = top(conn, TYPE)
        emit("A03.chain", f"{[(v, row(conn, TYPE, v)['tier0_paused']) for v in range(10, t2 + 1)]}")
        emit("A03.final_vs_v10", f"{changed(conn, TYPE, 10, t2)}")
        # (2b) the other type: its pause copies skill v2, not occupation's v10 or skill's seed v1
    with psycopg.connect(url) as conn:
        audit_pause.pause(conn, OTHER_TYPE, FIG)
        conn.commit()
    with psycopg.connect(url, autocommit=True) as conn:
        st = top(conn, OTHER_TYPE)
        emit("A04.skill_pause", f"skill v2 -> v{st}: {changed(conn, OTHER_TYPE, 2, st)}; "
             f"occupation top still {top(conn, TYPE)} (was {t2})")  # fmt: skip
        # an approve after pauses: version numbering continues from the highest (via the CLI)
    code, printed = owner_run(env, ["audit", "resume", "--type", OTHER_TYPE, "--actor", ACTOR,
                                    "--actor-type", "human"])  # fmt: skip
    emit("A05.skill_resume", f"exit={code}")
    with psycopg.connect(url, autocommit=True) as conn:
        a = top(conn, OTHER_TYPE)
        emit("A05.skill_after_resume", f"v{a} {changed(conn, OTHER_TYPE, 2, a)}")
    # the approve after a pause of occupation: pause then approve then pause
    with psycopg.connect(url) as conn:
        audit_pause.pause(conn, TYPE, FIG)
        conn.commit()
    code, printed = owner_run(env, ["audit", "resume", "--type", TYPE, "--actor", ACTOR,
                                    "--actor-type", "human"])  # fmt: skip
    rep2 = make_report(tmp_path / "rep2", lambda r: r.update({"k": 9}))
    code2, printed2 = owner_run(env, approve_args(rep2, TYPE))
    emit("A06.approve_after_chain", f"exit={code2} :: {' | '.join(printed2.strip().splitlines()[-2:])[:200]}")
    with psycopg.connect(url, autocommit=True) as conn:
        a2 = top(conn, TYPE)
        r = row(conn, TYPE, a2)
        emit("A06.top_row", f"v{a2} k={r['k']} paused={r['tier0_paused']} ex1={r['ex1']} ex2={r['ex2']} "
             f"ex3={r['ex3']}")  # fmt: skip
    with psycopg.connect(url) as conn:
        audit_pause.pause(conn, TYPE, FIG)
        conn.commit()
    with psycopg.connect(url, autocommit=True) as conn:
        a3 = top(conn, TYPE)
        emit("A06.pause_after_approve", f"v{a2}->v{a3}: {changed(conn, TYPE, a2, a3)}")

    # ---- hostile / absent entity types
    with psycopg.connect(url) as conn:
        for et in ("no_such_type", "OCCUPATION", "occupation' OR '1'='1", "occupation ", "%", ""):
            before = conn.execute("SELECT count(*) FROM work.match_policy_version").fetchone()[0]  # type: ignore[index]
            ev0 = conn.execute("SELECT count(*) FROM work.decision_event WHERE action='audit.pause'"
                               ).fetchone()[0]  # type: ignore[index]  # fmt: skip
            try:
                audit_pause.pause(conn, et, FIG)
                after = conn.execute("SELECT count(*) FROM work.match_policy_version").fetchone()[0]  # type: ignore[index]
                ev1 = conn.execute("SELECT count(*) FROM work.decision_event WHERE action='audit.pause'"
                                   ).fetchone()[0]  # type: ignore[index]  # fmt: skip
                emit(f"A07.pause_unknown_type[{et!r}]", f"returned; versions +{after - before}; "
                     f"audit.pause events +{ev1 - ev0}")  # fmt: skip
            except Exception as exc:
                emit(f"A07.pause_unknown_type[{et!r}]", f"{type(exc).__name__}: {str(exc).splitlines()[0][:120]}")
            conn.rollback()
    (tmp_path / "audit-reports").exists()
    emit("done", "pause columns probes ran")


def test_rt3_concurrent(refdb: PgServer, work_db: WorkDb, tmp_path: Path, monkeypatch: Any) -> None:  # noqa: F811
    from standard.audit import pause as audit_pause

    env = make_env(tmp_path, refdb, work_db)
    register_models(env)
    code, _ = owner_run(env, approve_args(write_report(tmp_path / "rep")))
    assert code == 0
    monkeypatch.chdir(tmp_path)
    url = work_db.admin_url()
    with psycopg.connect(url, autocommit=True) as conn:
        v0 = top(conn, TYPE)
        s0 = top(conn, OTHER_TYPE)
        e0 = n_events(url, "audit.pause")
    # N threads pause the same type at once, plus one thread pausing the other type
    results: dict[str, str] = {}
    barrier = threading.Barrier(7)

    def worker(name: str, etype: str) -> None:
        with psycopg.connect(url) as c:
            try:
                barrier.wait()
                audit_pause.pause(c, etype, FIG)
                c.commit()
                results[name] = "committed"
            except Exception as exc:
                results[name] = f"{type(exc).__name__}"
                c.rollback()

    ths = [threading.Thread(target=worker, args=(f"w{i}", TYPE)) for i in range(6)]
    ths.append(threading.Thread(target=worker, args=("other", OTHER_TYPE)))
    for t in ths:
        t.start()
    for t in ths:
        t.join(90)
    with psycopg.connect(url, autocommit=True) as conn:
        vs = [r[0] for r in conn.execute("SELECT version FROM work.match_policy_version WHERE "
                                         "entity_type=%s ORDER BY version", [TYPE])]  # fmt: skip
        dupe_events = n_events(url, "audit.pause") - e0
        paused = conn.execute("SELECT tier0_paused FROM work.match_policy WHERE entity_type=%s",
                              [TYPE]).fetchone()[0]  # type: ignore[index]  # fmt: skip
        gaps = vs != list(range(vs[0], vs[-1] + 1))
        emit("B01.six_pauses", f"results={sorted(results.items())}; occupation versions {v0}->{vs[-1]} "
             f"gaps={gaps}; skill {s0}->{top(conn, OTHER_TYPE)}; audit.pause events +{dupe_events} "
             f"(committed {sum(1 for v in results.values() if v == 'committed')}); current paused={paused}")  # fmt: skip
        ev_ids = conn.execute("SELECT event_id, count(*) FROM work.match_policy_version "
                              "GROUP BY event_id HAVING count(*) > 1").fetchall()
        emit("B02.event_reuse", f"event ids used by more than one version: {ev_ids}")
        # the pause rows must all carry the same non-meant columns as v-start
        emit("B03.copy_equal", f"{changed(conn, TYPE, v0, vs[-1])}")
    # lock hold: one pause uncommitted, a second waits then fails; time to the failure
    a = psycopg.connect(url)
    audit_pause.pause(a, TYPE, FIG)
    t0 = time.monotonic()
    got: dict[str, str] = {}

    def second() -> None:
        with psycopg.connect(url) as b:
            try:
                audit_pause.pause(b, TYPE, FIG)
                b.commit()
                got["b"] = "committed"
            except Exception as exc:
                got["b"] = type(exc).__name__
                b.rollback()

    th = threading.Thread(target=second)
    th.start()
    time.sleep(1.0)
    a.rollback()  # A gives up: B must now succeed (the version number is free)
    th.join(30)
    a.close()
    emit("B04.waiter_after_rollback", f"B={got.get('b')} after {time.monotonic() - t0:.1f}s; "
         f"top={top(psycopg.connect(url, autocommit=True), TYPE)}")  # fmt: skip
    emit("done", "concurrent probes ran")


def test_rt3_family(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:  # noqa: F811
    env = make_env(tmp_path, refdb, work_db)
    register_models(env)  # tier2 = gemma-3-27b, family 'gemma'
    fam = [("g-up", "GEMMA"), ("g-mixed", "gEmMa"), ("g-nbsp", "gemma "), ("g-tab", "gemma\t"),
           ("g-nl", "gemma\n"), ("g-ideo", "　gemma　"), ("g-zw", "gemma​"),
           ("g-bom", "﻿gemma"), ("g-wj", "gem⁠ma"), ("g-inner", "gem ma"),
           ("g-full", "ｇｅｍｍａ"), ("g-latin-g", "ɡemma"),
           ("g-comb", "gemmȧ"), ("g-ss", "gemma"), ("q-ok", "qwen"), ("g-prefix", "gem"),
           ("g-suffix", "gemmaa"), ("g-dash", "gemma-2"), ("g-ucyr", "гemma")]  # fmt: skip
    for key, family in fam:
        code, _ = owner_run(env, register_args(key, "llm", family))
        emit(f"F00.register[{key},{family!r}]", f"exit={code}")
    # a second tier-2 pair in a family with a Turkish letter and the German sharp s
    for key, family in (("tr-lo", "istanbul"), ("tr-up", "İSTANBUL"), ("tr-dotless", "ıstanbul"),
                        ("tr-UP-ascii", "ISTANBUL"), ("de-lo", "strasse"), ("de-ss", "STRAßE"),
                        ("de-sharp", "straße"), ("de-cap", "ẞ")):  # fmt: skip
        code, _ = owner_run(env, register_args(key, "llm", family))
        emit(f"F00.register[{key},{family!r}]", f"exit={code}")
    cases: list[tuple[str, dict[str, Any]]] = [(f"F01.{k}", {"tier3_model": k}) for k, _ in fam]
    cases += [("F02.tier2_istanbul_vs_ISTANBUL", {"tier2_model": "tr-lo", "tier3_model": "tr-UP-ascii"}),
              ("F02.tier2_istanbul_vs_İSTANBUL", {"tier2_model": "tr-lo", "tier3_model": "tr-up"}),
              ("F02.tier2_istanbul_vs_ıstanbul", {"tier2_model": "tr-lo", "tier3_model": "tr-dotless"}),
              ("F03.strasse_vs_STRAẞE", {"tier2_model": "de-lo", "tier3_model": "de-ss"}),
              ("F03.strasse_vs_straße", {"tier2_model": "de-lo", "tier3_model": "de-sharp"}),
              ("F03.straße_vs_ẞ", {"tier2_model": "de-sharp", "tier3_model": "de-cap"}),
              ("F04.symmetric_tier2_has_NBSP", {"tier2_model": "g-nbsp", "tier3_model": "gemma-3-27b"})]  # fmt: skip
    for label, change in cases:
        r = make_report(tmp_path / "rfam", lambda rec, c=change: rec.update(c))
        code, printed = go(env, work_db, label, approve_args(r))
        if code == 0:
            s = stored(work_db, "tier2_model, tier3_model")
            emit(f"{label}.stored", f"v{s[0]} tier2={s[1]!r} tier3={s[2]!r}")
    emit("done", "family probes ran")
