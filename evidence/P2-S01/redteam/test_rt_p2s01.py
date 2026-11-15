"""Red-team probes of P2-S01 (round 1). Not a contract test. Run by path on the server:
`pytest -q -p no:randomly -n 0 evidence/P2-S01/redteam/test_rt_p2s01.py -s`. Every probe prints
`RT <id> ...` lines; the verdict is read from those lines. Probes assert nothing about the
verdict, so that every probe runs and prints; they only fail on a probe error."""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path
from typing import Any

import psycopg

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"  # as tests/conftest.py (not loaded here)
HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[3] / "tests"), str(HERE.parents[3] / "tests/contract/p2_s01")]

import p2_s01_world as w  # noqa: E402
from support.cli import run_std  # noqa: E402
from support.containers import PgServer, WorkDb, refdb, work_db  # noqa: E402, F401

PLAN_COLS = {
    "model": {"model_key", "role", "family", "served_name", "dims", "licence", "event_id"},
    "suggestion": {
        "suggestion_id", "value_id", "run_id", "tier", "model_key", "prompt_sha256", "entity_id",
        "match_type", "probability", "rank", "evidence", "ref_fingerprint", "event_id",
        "created_at",
    },
    "candidate_set": {"value_id", "ref_fingerprint", "stage", "candidates", "created_at"},
    "work_queue": {"value_id", "phase", "reason", "attempts", "next_try_at", "enqueued_event"},
}
POLICY_ADDED = {
    "tier3_band_low", "tier3_band_high", "embedder_model", "reranker_model", "calibration",
    "trgm_threshold",
}


def q(work: WorkDb, sql: str, args: list[Any] | None = None) -> list[tuple[Any, ...]]:
    with psycopg.connect(work.admin_url(), autocommit=True) as c:
        return c.execute(sql, args).fetchall()


def state(work: WorkDb) -> tuple[list[tuple[Any, ...]], int]:
    return (
        q(work, "SELECT model_key, role, dims FROM work.model ORDER BY 1"),
        q(work, "SELECT count(*) FROM work.decision_event WHERE action='model.register'")[0][0],
    )


def wrong_run(env: Path, args: list[str], typed: str) -> tuple[int, str]:
    """Like owner_run but types `typed` instead of the printed confirmation."""
    import os
    import pty
    import select
    import subprocess

    from support.cli import REPO, child_env

    master, slave = pty.openpty()
    proc = subprocess.Popen(
        ["uv", "run", "--frozen", "--project", str(REPO), "std", *args],
        cwd=env.parent, env=child_env(), stdin=slave, stdout=slave, stderr=slave,
        start_new_session=True, close_fds=True,
    )  # fmt: skip
    os.close(slave)
    buf = b""
    sent = False
    while True:
        ready, _, _ = select.select([master], [], [], 0.5)
        if ready:
            try:
                chunk = os.read(master, 65536)
            except OSError:
                chunk = b""
            if not chunk:
                break
            buf += chunk
            if b"type exactly" in buf and not sent:
                os.write(master, typed.encode())
                sent = True
        elif proc.poll() is not None:
            break
    code = proc.wait(timeout=60)
    os.close(master)
    return code, buf.decode("utf-8", "replace")


def test_rt01_ddl_equals_plan(refdb: PgServer, work_db: WorkDb) -> None:
    for t, cols in PLAN_COLS.items():
        got = {r[0] for r in q(work_db, "SELECT column_name FROM information_schema.columns "
                               "WHERE table_schema='work' AND table_name=%s", [t])}
        print(f"RT01a {t} cols_equal={got == cols} extra={got - cols} missing={cols - got}")
    got = {r[0] for r in q(work_db, "SELECT column_name FROM information_schema.columns WHERE "
                           "table_schema='work' AND table_name='match_policy_version'")}
    print(f"RT01b policy_added_present={POLICY_ADDED <= got}")
    for r in q(work_db, "SELECT conrelid::regclass, contype, pg_get_constraintdef(oid) FROM "
               "pg_constraint WHERE conrelid IN ('work.model'::regclass,'work.suggestion'::regclass,"
               "'work.candidate_set'::regclass,'work.work_queue'::regclass) ORDER BY 1,2,3"):
        print(f"RT01c {r}")
    for r in q(work_db, "SELECT pg_get_triggerdef(oid) FROM pg_trigger WHERE NOT tgisinternal AND "
               "tgrelid IN ('work.suggestion'::regclass,'work.model'::regclass)"):
        print(f"RT01d {r[0]}")
    for r in q(work_db, "SELECT indexdef FROM pg_indexes WHERE schemaname='work' AND "
               "tablename='suggestion'"):
        print(f"RT01e {r[0]}")
    for r in q(work_db, "SELECT column_name, data_type, is_nullable, column_default FROM "
               "information_schema.columns WHERE table_schema='work' AND table_name IN "
               "('model','suggestion') ORDER BY table_name, ordinal_position"):
        print(f"RT01f {r}")
    print(f"RT01g actions={q(work_db, 'SELECT code, applies_to_ref FROM work.action_type WHERE code IN (%s,%s,%s,%s,%s,%s) ORDER BY 1', ['model.register','index.build','phase.start','phase.end','benchmark.run','benchmark.final'])}")


def test_rt02_append_only_and_grants(refdb: PgServer, work_db: WorkDb) -> None:
    from support.containers import PgServer as _  # noqa: F401

    def ev(c: psycopg.Connection[Any]) -> int:
        return c.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('rt','system','suggestion.record','run','rt') RETURNING event_id"
        ).fetchone()[0]  # type: ignore[index]

    with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
        db = c.execute("INSERT INTO work.source_db (name, kind, env_prefix) VALUES ('rt','postgres','RT') RETURNING db_id").fetchone()[0]  # type: ignore[index]
        b = c.execute("INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, data_type, status, event_id) VALUES (%s,'p','t','c','text','suggested',%s) RETURNING binding_id", [db, ev(c)]).fetchone()[0]  # type: ignore[index]
        v = c.execute("INSERT INTO work.observed_value (binding_id, norm_value, context_hash, display_value, occurrences) VALUES (%s,'a','h','A',1) RETURNING value_id", [b]).fetchone()[0]  # type: ignore[index]
        c.execute("INSERT INTO work.model (model_key, role, family, served_name, licence, event_id) VALUES ('m','reranker','q','m','x',%s)", [ev(c)])
        sid = c.execute("INSERT INTO work.suggestion (value_id, tier, model_key, ref_fingerprint, event_id) VALUES (%s,1,'m','f',%s) RETURNING suggestion_id", [v, ev(c)]).fetchone()[0]  # type: ignore[index]
        for label, sql in [
            ("admin UPDATE", "UPDATE work.suggestion SET rank=1"),
            ("admin DELETE", "DELETE FROM work.suggestion"),
            ("admin TRUNCATE", "TRUNCATE work.suggestion"),
            ("admin UPDATE model", "UPDATE work.model SET licence='y'"),
            ("admin DELETE model", "DELETE FROM work.model"),
            ("admin tier=4 insert", f"INSERT INTO work.suggestion (value_id,tier,model_key,ref_fingerprint,event_id) VALUES ({v},4,'m','f',{ev(c)})"),
            ("admin match_type bad", f"INSERT INTO work.suggestion (value_id,tier,model_key,ref_fingerprint,event_id,match_type) VALUES ({v},1,'m','f',{ev(c)},'xx')"),
            ("admin unknown model_key", f"INSERT INTO work.suggestion (value_id,tier,model_key,ref_fingerprint,event_id) VALUES ({v},1,'nope','f',{ev(c)})"),
        ]:
            try:
                c.execute(sql)  # type: ignore[arg-type]
                print(f"RT02 {label}: ALLOWED")
            except psycopg.Error as e:
                print(f"RT02 {label}: refused {type(e).__name__}: {str(e).splitlines()[0][:90]}")
        print(f"RT02 suggestion_rows_after={c.execute('SELECT count(*) FROM work.suggestion').fetchone()}")
    with psycopg.connect(work_db.app_url(), autocommit=True) as a:
        for label, sql in [
            ("app UPDATE suggestion", "UPDATE work.suggestion SET rank=1"),
            ("app DELETE suggestion", "DELETE FROM work.suggestion"),
            ("app TRUNCATE suggestion", "TRUNCATE work.suggestion"),
            ("app UPDATE model", "UPDATE work.model SET licence='z'"),
            ("app DELETE model", "DELETE FROM work.model"),
            ("app TRUNCATE queue", "TRUNCATE work.work_queue"),
            ("app DELETE queue", "DELETE FROM work.work_queue"),
            ("app DELETE candidate_set", "DELETE FROM work.candidate_set"),
            ("app INSERT action_type", "INSERT INTO work.action_type VALUES ('x.y', false)"),
        ]:
            try:
                a.execute(sql)  # type: ignore[arg-type]
                print(f"RT02 {label}: ALLOWED")
            except psycopg.Error as e:
                print(f"RT02 {label}: refused {type(e).__name__}")
    for r in q(work_db, "SELECT table_name, string_agg(privilege_type, ',' ORDER BY privilege_type) FROM information_schema.role_table_grants WHERE grantee='std_app' AND table_schema='work' AND table_name IN ('model','suggestion','candidate_set','work_queue','audit_item','recovery_suggestion','write_history','merge_suggestion') GROUP BY 1 ORDER BY 1"):
        print(f"RT02g {r}")


def test_rt03_register_edges(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    env = w.make_env(tmp_path, refdb, work_db)
    cases = [
        ("dims4001", w.register_args("d4001", dims=4001)),
        ("dims4000", w.register_args("d4000", dims=4000)),
        ("reranker_dims9999", w.register_args("r9999", role="reranker", dims=9999)),
        ("llm_dims5000", w.register_args("l5000", role="llm", dims=5000)),
        ("embedder_nodims", w.register_args("enodims")),
        ("embedder_dims0", w.register_args("e0", dims=0)),
        ("embedder_dimsneg", w.register_args("eneg", dims=-5)),
        ("reranker_dims_int4overflow", w.register_args("rbig", role="reranker", dims=3000000000)),
        ("empty_key", w.register_args("")),
        ("sqlkey", w.register_args("x'); DROP TABLE work.model;--", dims=8)),
        ("empty_family", w.register_args("efam", family="")),
        ("newline_key", w.register_args("a\nb", dims=8)),
        ("bad_role", [*w.register_args("br")[:4], "--role", "wizard", *w.register_args("br")[6:]]),
    ]
    for label, args in cases:
        before = state(work_db)
        code, out = w.owner_run(env, args)
        after = state(work_db)
        dm = after[1] - before[1]
        dr = len(after[0]) - len(before[0])
        print(f"RT03 {label}: exit={code} new_rows={dr} new_events={dm} last={out.strip().splitlines()[-1][:110] if out.strip() else ''!r}")
    print(f"RT03 final rows={state(work_db)[0]}")
    # event and row agree
    for r in q(work_db, "SELECT m.model_key, e.subject_id, e.actor_type, e.payload FROM work.model m JOIN work.decision_event e USING (event_id) ORDER BY 1"):
        print(f"RT03e {r}")


def test_rt04_confirmation_and_tty(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    env = w.make_env(tmp_path, refdb, work_db)
    for label, typed in [("wrong", "register model other\n"), ("empty", "\n"), ("eof", "\x04"),
                         ("prefix_space", " register model c1\n"), ("trailing_space", "register model c1 \n"),
                         ("uppercase", "REGISTER MODEL c1\n")]:
        before = state(work_db)
        code, out = wrong_run(env, w.register_args("c1", dims=8), typed)
        after = state(work_db)
        print(f"RT04 {label}: exit={code} rows+={len(after[0]) - len(before[0])} events+={after[1] - before[1]} msg={out.strip().splitlines()[-1][:100]!r}")
    # no TTY, actor-type not human, no actor
    for label, args in [("notty_human", w.register_args("n1", dims=8)),
                        ("notty_system", [*w.register_args("n2", dims=8)[:-1], "system"]),
                        ("no_actor_type", w.register_args("n3", dims=8)[:-2])]:
        before = state(work_db)
        r = run_std(args, env)
        after = state(work_db)
        print(f"RT04 {label}: exit={r.returncode} rows+={len(after[0]) - len(before[0])} events+={after[1] - before[1]} err={(r.stderr or r.stdout).strip().splitlines()[-1][:100]!r}")
    code, out = w.owner_run(env, [*w.register_args("na")[:-4], "--actor", "", "--actor-type", "human"])
    print(f"RT04 empty_actor: exit={code} state={state(work_db)} last={out.strip().splitlines()[-1][:100]!r}")


def test_rt05_race_same_key(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    env = w.make_env(tmp_path, refdb, work_db)
    res: list[tuple[int, str]] = []
    ts = [threading.Thread(target=lambda i=i: res.append(w.owner_run(env, w.register_args("race", served_name=f"s{i}", dims=8)))) for i in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    rows = q(work_db, "SELECT model_key, served_name, event_id FROM work.model")
    evs = q(work_db, "SELECT event_id, subject_id FROM work.decision_event WHERE action='model.register'")
    print(f"RT05 exits={sorted(c for c, _ in res)} rows={rows} events={evs}")
    print(f"RT05 orphan_events={[e for e in evs if e[0] not in {r[2] for r in rows}]}")
