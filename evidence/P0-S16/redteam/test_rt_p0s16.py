"""P0-S16 red team round 1 probes (50-red-team-playbook.md #150/#153; 10-phase-0.md P0-S16).

Not a contract test. Run by copying to tests/contract/p0_s16/ (fixture/conftest access), then
removing; the source of truth lives here. Every probe prints `RT16 <id>: ...` lines with its
observations (raw output: raw_run1.txt, raw_run2.txt).

- RT16-01 (listed RT-SQLI-01, extended): a legal PostgreSQL name containing `%` (pg_ident rejects
  it, P0-S03 #240). Expected: a table that cannot be read is reported per table and the other
  tables still complete (the step's own error model, T04, profile.run's docstring). Observed: what
  the run does to the WHOLE database, and that nothing in the source changes either way.
- RT16-02 (listed RT-SQLI-01, extended): `{`, `}`, `%`, `\\` and SQL fragments inside ClickHouse
  schema/table/column names and curly names in PostgreSQL (names the tests of T02 never drew).
  Expected: profiled verbatim or refused per table; the SQL fragments change nothing; every CH
  query of the app user ran with readonly=1 (own SQL on system.query_log, D1).
- RT16-03 (own, privilege escalation / read-only proof): a PostgreSQL VIEW whose column expression
  calls a SECURITY DEFINER function that INSERTs, owned by the superuser the app connects as.
  Expected: `SET TRANSACTION READ ONLY` blocks the write (audit stays empty), the view is reported
  as a failed table, the run finishes and profiles the rest (03 §10, plan step 3).
- RT16-04 (own, hostile values): ClickHouse String values that are not valid UTF-8 and values with
  a NUL byte (unhex round trip; CH Strings are byte strings). Expected: the column profiles or the
  table is reported and skipped with the run finishing; never a whole-run crash.
- RT16-05 (own, B6 privacy): sentinel values in PG and CH columns; after the runs no sentinel may
  appear in work.profile_column (any field), work.profile_run.error or the command output.
- RT16-06 (own, concurrency/determinism/empty): two concurrent `std profile run` for one source,
  plus an empty table and an all-NULL table. Expected: both complete, their aggregates are equal
  field by field (and equal to the test's own SQL counts), the empty table's row has the zero
  counts and NULL percentiles.
"""

from __future__ import annotations

import threading
import uuid
from pathlib import Path
from typing import Any

import psycopg
from p0_s16_profile import (
    CH_NAME,
    PG_NAME,
    ChCol,
    PgCol,
    ch_client,
    ch_create,
    ch_database,
    ch_user,
    chq,
    env_for,
    latest_run,
    out,
    pg_create,
    pg_database,
    profile,
    profile_ok,
    profile_rows,
)
from psycopg import sql
from support.containers import ChServer, PgServer, WorkDb

STAT_FIELDS = (
    "row_count",
    "row_count_exact",
    "distinct_count",
    "null_count",
    "blank_count",
    "json_array_share",
    "delimiter_candidates",
    "languages",
    "suspect_invalid_share",
    "length_p50",
    "length_p95",
    "length_max",
    "data_type",
)


def _pg_dump(db: PgServer) -> str:
    """Stable fingerprint of the source schema + data (catalog snapshot, RT-SQLI-01)."""
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
        cols = conn.execute(
            "SELECT table_schema, table_name, column_name, data_type "
            "FROM information_schema.columns WHERE table_schema NOT IN "
            "('pg_catalog','information_schema','pg_toast') ORDER BY 1,2,3,4"
        ).fetchall()
        rows = conn.execute(
            "SELECT md5(string_agg(t::text, '|' ORDER BY t::text)) FROM ("
            "  SELECT table_schema, table_name, column_name, ordinal_position, column_default"
            "  FROM information_schema.columns"
            ") t"
        ).fetchone()
    return f"{cols!r}|{rows!r}"


def _pg_fired(db: PgServer, table: str) -> int:
    with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
        n = conn.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))).fetchone()
    assert n is not None
    return int(n[0])


# --------------------------------------------------------------------------- RT16-01


def test_RT16_01_percent_name_pg(refdb: PgServer, work_db: WorkDb, src_pg: PgServer, tmp_path: Path) -> None:
    """A legal PG table name with `%`: pg_ident refuses it. What does the run do to the rest?"""
    with pg_database(src_pg) as db:
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            conn.execute('CREATE SCHEMA "pct%srt16"')
            conn.execute('CREATE TABLE "pct%srt16"."cost%vat" (v text)')
            conn.execute('INSERT INTO "pct%srt16"."cost%vat" VALUES (\'a\'), (\'b\')')
        pg_create(db, "public", "rt16_ok", [PgCol("v", "text", ["x", "y", "z"], True)])
        before = _pg_dump(db)

        r = profile(env_for(tmp_path / "env", refdb, work_db, pg=db), PG_NAME)
        run = latest_run(work_db, PG_NAME)
        got = profile_rows(work_db, run["run_id"])
        after = _pg_dump(db)

        print(f"RT16-01 exit={r.returncode} status={run['status']!r}")
        print(f"RT16-01 error={run['error']!r}")
        print(f"RT16-01 stdout={r.stdout.strip()!r}")
        print(f"RT16-01 profiled={sorted(got)}")
        print(f"RT16-01 out={out(r)[-400:]!r}")
        assert after == before, "RT16-01: the source changed during the run"
        assert run["status"] != "running", "RT16-01: the run did not finish"
        # The observation of record: does the healthy table public.rt16_ok still have its row?
        print(f"RT16-01 healthy_table_profiled={('public', 'rt16_ok', 'v') in got}")


# --------------------------------------------------------------------------- RT16-02


def test_RT16_02_curly_percent_backslash_ch(refdb: PgServer, work_db: WorkDb, src_ch: ChServer, tmp_path: Path) -> None:
    """CH names with `{`, `}`, `%`, `\\` and a full SQL fragment; profiled verbatim, nothing else burns."""
    names = ["cu{rly}x", "pct%sx", "back\\slash", 'x"; DROP TABLE t2; --']
    with ch_database(src_ch) as db0, ch_user(
        db0, ["GRANT SELECT ON {db}.* TO {user}", "GRANT SELECT ON system.parts TO {user}"]
    ) as db:
        admin = ch_client(db0)
        try:
            for n in names:
                admin.command(
                    f"CREATE TABLE {chq(db.database)}.{chq(n)} (v String, {chq('d{b}%s')} String) "
                    "ENGINE = MergeTree ORDER BY tuple()"
                )
                admin.command(
                    f"INSERT INTO {chq(db.database)}.{chq(n)} VALUES ('a', 'p'), ('b', 'q'), ('a', 'r')"
                )
            admin.command(
                f"CREATE TABLE {chq(db.database)}.t2 (v String) ENGINE = MergeTree ORDER BY tuple()"
            )
            admin.command(f"INSERT INTO {chq(db.database)}.t2 SELECT 'row' FROM numbers(7)")
            cols_before = admin.query(
                "SELECT table, name FROM system.columns WHERE database = {db:String} ORDER BY 1,2",
                parameters={"db": db.database},
            ).result_rows

            profile_ok(env_for(tmp_path / "env", refdb, work_db, ch=db), CH_NAME)
            run = latest_run(work_db, CH_NAME)
            got = profile_rows(work_db, run["run_id"])
            cols_after = admin.query(
                "SELECT table, name FROM system.columns WHERE database = {db:String} ORDER BY 1,2",
                parameters={"db": db.database},
            ).result_rows
            t2 = admin.query(f"SELECT count() FROM {chq(db.database)}.t2").result_rows[0][0]
            admin.command("SYSTEM FLUSH LOGS")
            ro = admin.query(
                "SELECT count(*), countIf(Settings['readonly'] = '1') FROM system.query_log "
                "WHERE type = 'QueryFinish' AND user = {u:String} AND query_kind = 'Select'",
                parameters={"u": db.user},
            ).result_rows[0]
            no_ro = admin.query(
                "SELECT distinct query FROM system.query_log WHERE type = 'QueryFinish' "
                "AND user = {u:String} AND query_kind = 'Select' AND Settings['readonly'] <> '1'",
                parameters={"u": db.user},
            ).result_rows
        finally:
            admin.close()
    assert run["status"] == "done" and run["error"] is None, f"run: {run['status']} {run['error']!r}"
    assert cols_after == cols_before, "system.columns changed during the run"
    assert t2 == 7, f"t2 was touched: {t2} rows"
    for n in names:
        for c, (rows, distinct) in (("v", (3, 2)), ("d{b}%s", (3, 3))):
            row = got.get((db.database, n, c))
            assert row is not None, f"no profile row for table {n!r} column {c!r}: {sorted(got)}"
            assert (row["row_count"], row["distinct_count"]) == (rows, distinct), (n, c, row)
    assert ro[0] > 0, ro
    print(f"RT16-02 Selects by the app user: {ro[0]}, with readonly=1: {ro[1]}")
    for q, in no_ro:
        print(f"RT16-02 no-readonly Select: {q[:90]!r}")
    # clickhouse_connect's get_client issues version()/system.settings/ping before any data query;
    # those carry no readonly. Every query that reads the source (or system.columns/parts) must.
    handshake = ("version(), timezone()", "FROM system.settings", "AS check")
    offenders = [q for q, in no_ro if not any(h in q for h in handshake)]
    assert not offenders, f"data-reading Selects without readonly=1: {offenders}"
    print(f"RT16-02 all four hostile CH name families profiled verbatim; readonly {ro}")


def test_RT16_02b_curly_names_pg(refdb: PgServer, work_db: WorkDb, src_pg: PgServer, tmp_path: Path) -> None:
    """PG schema/table/column names with curly braces and SQL fragments (no `%`): verbatim."""
    drop_name = 'x"; DROP TABLE t2; --'
    with pg_database(src_pg) as db:
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier("cu{rly}s")))
            conn.execute(
                sql.SQL("CREATE TABLE {}.{} (v text)").format(
                    sql.Identifier("cu{rly}s"), sql.Identifier(drop_name)
                )
            )
            conn.execute('CREATE TABLE public."t2{a}" (v text)')
            conn.execute('INSERT INTO public."t2{a}" VALUES (\'1\'), (\'2\')')
        profile_ok(env_for(tmp_path / "env", refdb, work_db, pg=db), PG_NAME)
        run = latest_run(work_db, PG_NAME)
        got = profile_rows(work_db, run["run_id"])
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            t2 = conn.execute('SELECT count(*) FROM public."t2{a}"').fetchone()
    assert run["status"] == "done" and run["error"] is None
    keys = {k for k in got if k[2] == "v"}
    assert ("cu{rly}s", drop_name, "v") in keys, sorted(keys)
    assert ("public", "t2{a}", "v") in keys and t2 == (2,), (sorted(keys), t2)
    print(f"RT16-02b PG curly/drop names verbatim: {sorted(keys)}")


# --------------------------------------------------------------------------- RT16-03


def test_RT16_03_view_write_blocked_pg(refdb: PgServer, work_db: WorkDb, src_pg: PgServer, tmp_path: Path) -> None:
    """A SECURITY DEFINER write inside a discovered view must hit the read-only transaction."""
    with pg_database(src_pg) as db:
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            conn.execute("CREATE TABLE public.rt16_audit (msg text)")
            conn.execute("CREATE TABLE public.rt16_base (name text)")
            conn.execute("INSERT INTO public.rt16_base VALUES ('a'), ('b'), ('c')")
            conn.execute(
                "CREATE FUNCTION public.rt16_ff() RETURNS text LANGUAGE plpgsql SECURITY DEFINER AS "
                "$$ BEGIN INSERT INTO public.rt16_audit VALUES ('fired'); RETURN 'x'; END $$"
            )
            conn.execute("CREATE VIEW public.v_fire AS SELECT public.rt16_ff() AS w, name FROM public.rt16_base")
            conn.execute("CREATE VIEW public.v_plain AS SELECT name FROM public.rt16_base")
        fired_before = _pg_fired(db, "rt16_audit")
        assert fired_before == 0

        r = profile(env_for(tmp_path / "env", refdb, work_db, pg=db), PG_NAME)
        run = latest_run(work_db, PG_NAME)
        got = profile_rows(work_db, run["run_id"])
        fired_after = _pg_fired(db, "rt16_audit")

        print(f"RT16-03 exit={r.returncode} status={run['status']!r} error={run['error']!r}")
        print(f"RT16-03 audit rows before={fired_before} after={fired_after}")
        print(f"RT16-03 profiled={sorted(got)}")
        assert fired_after == 0, "READ ONLY did not block the SECURITY DEFINER write"
        assert run["status"] == "done" and r.returncode == 0, (run["status"], out(r))
        assert ("public", "v_plain", "name") in got, f"v_plain lost: {sorted(got)}"
        assert not [k for k in got if k[1] == "v_fire"], f"v_fire got rows: {sorted(got)}"
        assert "v_fire" in (run["error"] or ""), f"error misses the view: {run['error']!r}"


# --------------------------------------------------------------------------- RT16-04


def test_RT16_04_non_utf8_nul_ch(refdb: PgServer, work_db: WorkDb, src_ch: ChServer, tmp_path: Path) -> None:
    """CH String values that are not valid UTF-8, and one with a NUL byte."""
    with ch_database(src_ch) as db:
        admin = ch_client(db)
        try:
            admin.command(
                f"CREATE TABLE {chq(db.database)}.bytes (v String) ENGINE = MergeTree ORDER BY tuple()"
            )
            admin.command(
                f"INSERT INTO {chq(db.database)}.bytes "
                "SELECT unhex('FF41FF') UNION ALL SELECT 'ok' UNION ALL SELECT unhex('410042') "
                "UNION ALL SELECT unhex('EDA080')"
            )
            uniq = admin.query(f"SELECT uniqExact(v), count() FROM {chq(db.database)}.bytes").result_rows[0]
            profile_ok(env_for(tmp_path / "env", refdb, work_db, ch=db), CH_NAME)
            run = latest_run(work_db, CH_NAME)
            got = profile_rows(work_db, run["run_id"])
        finally:
            admin.close()
    row = got.get((db.database, "bytes", "v"))
    print(f"RT16-04 uniqExact={uniq} status={run['status']!r} error={run['error']!r}")
    print(f"RT16-04 row={None if row is None else {k: row[k] for k in ('row_count', 'distinct_count', 'length_max', 'length_p50', 'languages')}}")
    assert run["status"] == "done" and run["error"] is None, f"the run did not finish cleanly: {run}"
    assert row is not None and row["distinct_count"] == uniq[0] == 4, (row, uniq)


# --------------------------------------------------------------------------- RT16-05


def test_RT16_05_no_values_stored(refdb: PgServer, work_db: WorkDb, src_pg: PgServer, src_ch: ChServer, tmp_path: Path) -> None:
    """Step 4 (B6): only aggregates are stored; a sentinel value must appear nowhere."""
    sent_p = f"SENTINELPG-{uuid.uuid4().hex}"
    sent_c = f"SENTINELCH-{uuid.uuid4().hex}"
    with pg_database(src_pg) as pdb, ch_database(src_ch) as cdb:
        pg_create(pdb, "public", "sec", [PgCol("v", "text", [sent_p, "alpha", "beta"], True)])
        ch_create(ch_client(cdb), cdb.database, "sec", [ChCol("v", "String", [sent_c, "alpha"], True)])
        r1 = profile(env_for(tmp_path / "e1", refdb, work_db, pg=pdb), PG_NAME)
        assert r1.returncode == 0, out(r1)
        run1 = latest_run(work_db, PG_NAME)
        r2 = profile(env_for(tmp_path / "e2", refdb, work_db, ch=cdb), CH_NAME)
        assert r2.returncode == 0, out(r2)
        run2 = latest_run(work_db, CH_NAME)
    haystacks = [out(r1), out(r2), run1["error"] or "", run2["error"] or ""]
    with psycopg.connect(work_db.admin_url()) as conn:
        for run_id in (run1["run_id"], run2["run_id"]):
            for row in conn.execute(
                "SELECT schema_name, table_name, column_name, data_type, "
                "delimiter_candidates::text, languages::text, suspect_invalid_share::text, "
                "row_count::text, distinct_count::text FROM work.profile_column WHERE run_id = %s",
                [run_id],
            ).fetchall():
                haystacks.append("|".join(str(x) for x in row))
        found = [h for h in haystacks if sent_p in h or sent_c in h]
    assert not found, f"sentinel value leaked into work or the CLI output: {found}"
    print(f"RT16-05 {len(haystacks)} stored/output fields scanned, 0 sentinel hits")


# --------------------------------------------------------------------------- RT16-06


def test_RT16_06_concurrent_determinism_empty(refdb: PgServer, work_db: WorkDb, src_pg: PgServer, tmp_path: Path) -> None:
    """Two concurrent runs of one source: both complete with field-equal aggregates; empty and
    all-NULL tables get the zero rows."""
    main = [f"value {i}" for i in range(120)] + ["a,b", "c;d", "x" * 130, "", None]
    with pg_database(src_pg) as db:
        pg_create(db, "public", "t_main", [PgCol("v", "text", [v for v in main], True)])
        pg_create(db, "public", "t_empty", [PgCol("v", "text", [], True), PgCol("k", "integer", [], False)])
        pg_create(db, "public", "t_null", [PgCol("v", "text", [None] * 10, True)])
        env = env_for(tmp_path / "env", refdb, work_db, pg=db)

        def max_run() -> int:
            with psycopg.connect(work_db.admin_url()) as conn:
                row = conn.execute(
                    "SELECT max(run_id) FROM work.profile_run WHERE db_id = "
                    "(SELECT db_id FROM work.source_db WHERE name = %s)",
                    [PG_NAME],
                ).fetchone()
            return int(row[0]) if row and row[0] is not None else 0

        base_id = max_run()
        results: list[Any] = []
        threads = [threading.Thread(target=lambda: results.append(profile(env, PG_NAME))) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(600)
        assert len(results) == 2 and all(r.returncode == 0 for r in results), [out(r) for r in results]
        with psycopg.connect(work_db.admin_url()) as conn:
            ids = [
                r[0]
                for r in conn.execute(
                    "SELECT run_id, status FROM work.profile_run WHERE db_id = "
                    "(SELECT db_id FROM work.source_db WHERE name = %s) AND run_id > %s ORDER BY run_id",
                    [PG_NAME, base_id],
                ).fetchall()
            ]
        assert len(ids) == 2, ids
        rows_a, rows_b = profile_rows(work_db, ids[0]), profile_rows(work_db, ids[1])
        assert set(rows_a) == set(rows_b), (sorted(rows_a), sorted(rows_b))
        diffs = [(k, f) for k in rows_a for f in STAT_FIELDS if rows_a[k][f] != rows_b[k][f]]
        empty, nul = rows_a[("public", "t_empty", "v")], rows_a[("public", "t_null", "v")]
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            own = conn.execute("SELECT count(*), count(DISTINCT v) FROM public.t_main").fetchone()
    assert own is not None
    assert not diffs, f"the two runs differ: {diffs}"
    main_row = rows_a[("public", "t_main", "v")]
    assert (main_row["row_count"], main_row["distinct_count"]) == (int(own[0]), int(own[1])), (main_row, own)
    assert (empty["row_count"], empty["distinct_count"], empty["null_count"]) == (0, 0, 0)
    assert (empty["length_p50"], empty["length_p95"], empty["length_max"]) == (None, None, None)
    assert empty["languages"] == {} and empty["delimiter_candidates"] == {",": 0.0, ";": 0.0, "|": 0.0}
    assert (nul["row_count"], nul["distinct_count"], nul["null_count"]) == (10, 0, 10)
    assert nul["languages"] == {}
    print(f"RT16-06 two concurrent runs field-equal over {len(rows_a)} columns; empty/null rows as expected")
