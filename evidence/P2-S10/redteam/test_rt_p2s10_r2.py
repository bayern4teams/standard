"""Red-team probes of P2-S10, round 2 (attacks on the fix round: `audit/pause.py::NEW_VERSION_SQL`
with jsonb_populate_record, `cli.py::_rate`, the UniqueViolation message, the family rule). Not a
contract test. Run by path on the server:
`pytest -q -p no:randomly -n 0 evidence/P2-S10/redteam/test_rt_p2s10_r2.py -s`.
Every probe prints `RT2 <id> ...`; the verdict is read from those lines. DDL probes run inside a
transaction that is rolled back. Real command under a pty, real migrated work DB, no mocks.
Needs only `refdb` and `work_db` (the small fixtures).
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any

import psycopg

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"  # as tests/conftest.py (not loaded here)
HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[3] / "tests"), str(HERE.parents[3] / "tests/contract/p2_s10")]

from p2_s10_world import (  # noqa: E402
    ACTOR,
    RECOMMENDATION,
    TYPE,
    approve_args,
    make_env,
    owner_run,
    policy_rows,
    register_args,
    register_models,
    sha256,
    write_report,
)
from support.containers import PgServer, WorkDb, refdb, work_db  # noqa: E402, F401

MEANT = {"version", "tier0_paused", "event_id"}
FIG = {"n": 100, "x": 9, "lower": 0.05, "upper": 0.2, "target": 0.01}
BASE_COLS = ["entity_type", "version", "error_target", "audit_rate", "k", "tier2_model",
             "tier3_model", "enabled_tiers", "tier0_paused", "event_id", "tier3_band_low",
             "tier3_band_high", "embedder_model", "reranker_model", "calibration",
             "trgm_threshold"]  # fmt: skip
VIEW = ("CREATE OR REPLACE VIEW work.match_policy AS SELECT DISTINCT ON (entity_type) * "
        "FROM work.match_policy_version ORDER BY entity_type, version DESC")


def emit(rt: str, text: str) -> None:
    print(f"RT2 {rt} {text}", flush=True)


def cols_of(conn: psycopg.Connection[Any]) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT attname FROM pg_attribute WHERE attrelid = 'work.match_policy_version'::regclass "
        "AND attnum > 0 AND NOT attisdropped ORDER BY attnum")]  # fmt: skip


def snap(conn: psycopg.Connection[Any], version: int) -> dict[str, str | None]:
    cols = cols_of(conn)
    row = conn.execute(
        "SELECT " + ", ".join('"' + c.replace('"', '""') + '"::text' for c in cols) + " FROM work.match_policy_version "
        "WHERE entity_type = %s AND version = %s", [TYPE, version]).fetchone()  # fmt: skip
    assert row is not None, f"no version {version}"
    return dict(zip(cols, row))


def latest(conn: psycopg.Connection[Any]) -> int:
    r = conn.execute("SELECT max(version) FROM work.match_policy_version WHERE entity_type=%s",
                     [TYPE]).fetchone()  # fmt: skip
    return int(r[0])  # type: ignore[index]


def insert_next(conn: psycopg.Connection[Any], over: dict[str, str]) -> int:
    """A new version (latest + 1) copied column by column from the latest, with `over` as SQL
    expressions for some columns (so a value is written directly, not through jsonb)."""
    v = latest(conn)
    exprs = {c: ("version + 1" if c == "version" else c) for c in BASE_COLS}
    exprs.update(over)
    names = list(exprs)
    conn.execute(
        f"INSERT INTO work.match_policy_version ({', '.join(names)}) SELECT "
        f"{', '.join(exprs[n] for n in names)} FROM work.match_policy_version "
        "WHERE entity_type = %s AND version = %s", [TYPE, v])  # fmt: skip
    return v + 1


def diff(conn: psycopg.Connection[Any], old: int, new: int) -> dict[str, tuple[Any, Any]]:
    a, b = snap(conn, old), snap(conn, new)
    return {c: (a.get(c), b.get(c)) for c in b if c not in MEANT and a.get(c) != b.get(c)}


def pause_probe(admin_url: str, label: str, setup: list[str], over: dict[str, str] | None = None,
                ) -> None:  # fmt: skip
    """setup SQL, optionally a new latest version with `over`, then the real pause, all in one
    transaction that is rolled back. Prints what changed between the latest and the pause row."""
    from standard.audit import pause as audit_pause

    with psycopg.connect(admin_url) as conn:
        try:
            for s in setup:
                conn.execute(s)
            start = insert_next(conn, over) if over else latest(conn)
            audit_pause.pause(conn, TYPE, FIG)
            new = latest(conn)
            d = diff(conn, start, new)
            paused = snap(conn, new)["tier0_paused"]
            emit(label, f"v{start}->v{new} paused={paused} changed={d if d else 'nothing'}")
        except Exception as exc:  # the probe's finding: the pause crashed
            emit(label, f"PAUSE FAILED {type(exc).__name__}: {str(exc).splitlines()[0][:200]}")
        finally:
            conn.rollback()


def n_events(url: str, action: str) -> int:
    with psycopg.connect(url, autocommit=True) as conn:
        return int(conn.execute("SELECT count(*) FROM work.decision_event WHERE action=%s",
                                [action]).fetchone()[0])  # type: ignore[index]


def test_rt2_pause_copy(refdb: PgServer, work_db: WorkDb, tmp_path: Path, monkeypatch: Any) -> None:  # noqa: F811
    from standard.audit import pause as audit_pause

    env = make_env(tmp_path, refdb, work_db)
    register_models(env)
    rep = write_report(tmp_path / "rep")
    code, printed = owner_run(env, approve_args(rep))
    emit("setup.approve", f"exit={code}")
    assert code == 0, printed[-1500:]
    monkeypatch.chdir(tmp_path)
    url = work_db.admin_url()
    with psycopg.connect(url, autocommit=True) as conn:
        # version 3 = approved v2 plus a trgm_threshold (no command sets it yet)
        conn.execute("INSERT INTO work.match_policy_version SELECT (jsonb_populate_record("
                     "NULL::work.match_policy_version, to_jsonb(t) || jsonb_build_object("
                     "'version', 3, 'trgm_threshold', 0.42::float8))).* FROM "
                     "work.match_policy_version t WHERE entity_type=%s AND version=2", [TYPE])
        approved = snap(conn, 3)
    emit("base.v3", json.dumps({k: v for k, v in approved.items() if k in
                                 ("embedder_model", "reranker_model", "tier3_band_low",
                                  "tier3_band_high", "calibration", "trgm_threshold")}))

    # ---- (2a) the plain pause path (F1 closure incl. trgm_threshold)
    pause_probe(url, "P01.plain_pause", [])

    # ---- (2b) a future column, view NOT recreated (a migration that only does ALTER TABLE) and
    # view recreated (as stdwork/0012 did)
    for tag, setup in (
        ("nullable_default", ["ALTER TABLE work.match_policy_version ADD COLUMN ex text DEFAULT 'dflt'"]),
        ("notnull_default", ["ALTER TABLE work.match_policy_version ADD COLUMN ex int NOT NULL DEFAULT 5"]),
        ("generated_stored", ["ALTER TABLE work.match_policy_version ADD COLUMN ex int GENERATED ALWAYS AS (coalesce(k,0) * 2) STORED"]),
        ("identity_always", ["ALTER TABLE work.match_policy_version ADD COLUMN ex bigint GENERATED ALWAYS AS IDENTITY"]),
        ("identity_by_default", ["ALTER TABLE work.match_policy_version ADD COLUMN ex bigint GENERATED BY DEFAULT AS IDENTITY"]),
    ):  # fmt: skip
        for view in ("view_stale", "view_refreshed"):
            su = list(setup) + ([VIEW] if view == "view_refreshed" else [])
            over = None
            if tag == "nullable_default":
                over = {"ex": "'custom'"}
            elif tag == "notnull_default":
                over = {"ex": "77"}
            pause_probe(url, f"P02.{tag}.{view}", su, over)

    # ---- (2c) dropped column in the middle (attnum gap), view refreshed
    pause_probe(url, "P03.dropped_column_gap",
                ["ALTER TABLE work.match_policy_version ADD COLUMN tmp text",
                 "ALTER TABLE work.match_policy_version DROP COLUMN tmp",
                 "ALTER TABLE work.match_policy_version ADD COLUMN ex text",
                 VIEW], {"ex": "'kept'"})

    # ---- (2d) types that may not round-trip through jsonb; view refreshed; value written directly
    typed: list[tuple[str, str, str]] = [  # (id, column type, SQL literal)
        ("numeric_30_25", "numeric(30,25)", "0.1234567890123456789012345"),
        ("numeric_nan", "numeric", "'NaN'::numeric"),
        ("numeric_huge", "numeric", "1e100000"),
        ("timestamptz_us", "timestamptz", "'2020-01-02 03:04:05.123456+05:30'"),
        ("timestamptz_infinity", "timestamptz", "'infinity'"),
        ("timestamp_bc", "timestamp", "'0044-03-15 12:00:00 BC'"),
        ("date_infinity", "date", "'infinity'"),
        ("interval", "interval", "'1 year 2 mons 3 days 04:05:06.789'"),
        ("text_array_hostile", "text[]", "ARRAY['a,b','\"q\"','',NULL,'back\\slash','{x}',' sp ']"),
        ("int_array_2d", "int[]", "'{{1,2},{3,4}}'"),
        ("int_array_lower_bound", "int[]", "'[0:1]={1,2}'"),
        ("int_array_empty", "int[]", "'{}'"),
        ("bytea", "bytea", "'\\xdeadbeef'::bytea"),
        ("float8_sum", "float8", "(0.1::float8 + 0.2::float8)"),
        ("float8_negzero", "float8", "'-0'::float8"),
        ("float8_nan", "float8", "'NaN'::float8"),
        ("float8_inf", "float8", "'-Infinity'::float8"),
        ("float8_tiny", "float8", "'4.9e-324'::float8"),
        ("float4", "float4", "0.1::float4"),
        ("jsonb_json_null", "jsonb", "'null'::jsonb"),
        ("jsonb_nested_null", "jsonb", "'{\"a\":null,\"b\":[null]}'::jsonb"),
        ("jsonb_string", "jsonb", "'\"s\"'::jsonb"),
        ("jsonb_number_bignum", "jsonb", "'1e400'::jsonb"),
        ("json", "json", "'{ \"a\" : 1 }'::json"),
        ("int4range", "int4range", "'[1,5)'"),
        ("bit8", "bit(8)", "B'10100101'"),
        ("money", "money", "'$12.34'"),
        ("inet", "inet", "'10.1.2.3/24'"),
        ("uuid", "uuid", "'123e4567-e89b-12d3-a456-426614174000'"),
        ("tsvector", "tsvector", "to_tsvector('simple','a b c')"),
        ("char5_padding", "char(5)", "'ab'"),
        ("text_unicode", "text", "E'\\u00e9\\U0001F600 \\\\ \"'"),
    ]
    for tid, typ, lit in typed:
        pause_probe(url, f"P04.type.{tid}",
                    [f"ALTER TABLE work.match_policy_version ADD COLUMN ex {typ}", VIEW],
                    {"ex": lit})
    pause_probe(url, "P05.type.enum",
                ["CREATE TYPE rt_e AS ENUM ('a','b')",
                 "ALTER TABLE work.match_policy_version ADD COLUMN ex rt_e", VIEW], {"ex": "'b'"})
    pause_probe(url, "P05.type.composite",
                ["CREATE TYPE rt_c AS (a int, b text)",
                 "ALTER TABLE work.match_policy_version ADD COLUMN ex rt_c", VIEW],
                {"ex": "ROW(1,'x')::rt_c"})

    # ---- (2e) the existing columns with hostile values
    pause_probe(url, "P06.band_0.1+0.2", [], {"tier3_band_low": "(0.1::float8+0.2::float8)",
                                               "tier3_band_high": "0.9999999999999999::float8"})
    pause_probe(url, "P06.band_nan_inf", [], {"tier3_band_low": "'NaN'::float8",
                                               "tier3_band_high": "'Infinity'::float8"})
    pause_probe(url, "P06.calibration_json_null", [], {"calibration": "'null'::jsonb"})
    pause_probe(url, "P06.calibration_sql_null", [], {"calibration": "NULL::jsonb"})
    pause_probe(url, "P06.calibration_scalar", [], {"calibration": "'7'::jsonb"})
    pause_probe(url, "P06.enabled_tiers_2d", [], {"enabled_tiers": "'{{0,1},{2,3}}'::smallint[]"})
    pause_probe(url, "P06.enabled_tiers_null_element", [], {"enabled_tiers": "'{0,NULL}'::smallint[]"})
    pause_probe(url, "P06.enabled_tiers_empty", [], {"enabled_tiers": "'{}'::smallint[]"})
    pause_probe(url, "P06.models_hostile_text", [], {"tier2_model": "E'a\"b\\\\c\\n{}[],'",
                                                      "embedder_model": "''"})
    pause_probe(url, "P06.error_target_precision", [],
                {"error_target": "0.0123456789012345678901234567890123456789"})
    pause_probe(url, "P06.k_max", [], {"k": "2147483647"})
    # session settings that change the text of floats and timestamps
    pause_probe(url, "P07.extra_float_digits_0",
                ["SET LOCAL extra_float_digits = 0", "SET LOCAL TimeZone = 'Asia/Kolkata'"],
                {"tier3_band_low": "(0.1::float8+0.2::float8)",
                 "trgm_threshold": "0.123456789012345678::float8"})

    # ---- (2f) pause -> resume -> pause again, committed, against the approved v3
    with psycopg.connect(url) as conn:
        audit_pause.pause(conn, TYPE, FIG)
        conn.commit()
    code, printed = owner_run(env, ["audit", "resume", "--type", TYPE, "--actor", ACTOR,
                                    "--actor-type", "human"])
    emit("P08.resume", f"exit={code} :: {printed.strip().splitlines()[-1][:120]}")
    with psycopg.connect(url) as conn:
        audit_pause.pause(conn, TYPE, FIG)
        conn.commit()
    with psycopg.connect(url, autocommit=True) as conn:
        top = latest(conn)
        flags = [(v, snap(conn, v)["tier0_paused"], snap(conn, v)["event_id"])
                 for v in range(3, top + 1)]
        emit("P08.chain", f"versions 3..{top} (version, paused, event_id) = {flags}")
        emit("P08.final_vs_approved_v3", f"changed={diff(conn, 3, top) or 'nothing'}")
        for v in range(4, top + 1):
            emit(f"P08.step_v{v - 1}_v{v}", f"changed={diff(conn, v - 1, v) or 'nothing'}")

    # ---- (2g) two concurrent pauses: A holds an uncommitted pause, B pauses meanwhile
    ev0 = n_events(url, "audit.pause")
    a = psycopg.connect(url)
    audit_pause.pause(a, TYPE, FIG)  # not committed: holds version top+1
    got: dict[str, str] = {}

    def second() -> None:
        with psycopg.connect(url) as b:
            try:
                audit_pause.pause(b, TYPE, FIG)
                b.commit()
                got["b"] = "committed"
            except Exception as exc:
                got["b"] = f"{type(exc).__name__}: {str(exc).splitlines()[0][:160]}"
                b.rollback()

    t = threading.Thread(target=second)
    t.start()
    with psycopg.connect(url, autocommit=True) as w:
        for _ in range(100):
            if w.execute("SELECT count(*) FROM pg_locks WHERE NOT granted AND "
                         "locktype='transactionid'").fetchone()[0] >= 1:  # type: ignore[index]
                break
            time.sleep(0.1)
    a.commit()
    t.join(60)
    a.close()
    with psycopg.connect(url, autocommit=True) as conn:
        top2 = latest(conn)
    emit("P09.two_pauses", f"B result: {got.get('b')}; top version {top}->{top2}; "
         f"audit.pause events +{n_events(url, 'audit.pause') - ev0} (1 expected: B rolled back)")
    emit("done", "pause copy probes ran")


# ---------------------------------------------------------------------------------------------


def make_report(folder: Path, mutate: Any = None) -> Path:
    shutil.rmtree(folder, ignore_errors=True)
    write_report(folder)
    rec = copy.deepcopy(RECOMMENDATION)
    if mutate:
        mutate(rec[TYPE])
    (folder / "recommendation.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
    run = json.loads((folder / "run.json").read_text())
    run["sha256"] = {n: sha256(folder / n) for n in ("metrics.json", "recommendation.json")}
    (folder / "run.json").write_text(json.dumps(run), encoding="utf-8")
    return folder


def go(env: Path, work: WorkDb, label: str, args: list[str]) -> tuple[int, str]:
    url = work.admin_url()
    v0 = len(policy_rows(work))
    e0 = n_events(url, "benchmark.approve") + n_events(url, "policy.change")
    code, printed = owner_run(env, args)
    dv = len(policy_rows(work)) - v0
    de = n_events(url, "benchmark.approve") + n_events(url, "policy.change") - e0
    tail = " | ".join(printed.strip().splitlines()[-2:])[:260]
    tb = " TRACEBACK" if "Traceback" in printed else ""
    emit(label, f"exit={code} versions+{dv} events+{de}{tb} :: {tail}")
    return code, printed


def stored(work: WorkDb, cols: str) -> Any:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        return conn.execute(f"SELECT version, {cols} FROM work.match_policy WHERE entity_type=%s",
                            [TYPE]).fetchone()


def test_rt2_cli(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:  # noqa: F811
    from standard.cli import _rate, build_parser

    # ---- (3) the argparse type, no DB
    big = "0." + "1" * 1_000_000
    values = ["0.01 ", " 0.01", "+.5", "1e-2", "١", "٠.٥", "１", "0,01", "True", "-0", "-0.0",
              "+0", "0.999999999999999999999", "0." + "9" * 40, "1E-3", "1_0", "", " ", "inf",
              "-inf", "+Infinity", "nan", "-nan", "snan", ".", "1e", "e1", "0x10",
              "%s %(x)s %d", "1" * 100_000, big, "9" * 5000 + "e-9999", "1e999999999999999999",
              "1e-999999999999999999", "0.5\n", "½", "٣", "0.5 0.5"]
    for v in values:
        t0 = time.monotonic()
        try:
            r = _rate(v)
            res = f"ACCEPT {str(r)[:40]!r} (len {len(str(r))})"
        except Exception as exc:
            res = f"{type(exc).__name__}: {str(exc)[:70]!r} (len {len(str(exc))})"
        shown = v if len(v) < 40 else f"<{len(v)} chars>"
        emit(f"R01.rate[{shown!r}]", f"{res} {time.monotonic() - t0:.2f}s")
    parser = build_parser()
    for v in ["-0", "-.5", "-1e-2", "-nan", "--x", "-"]:
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err):
                ns = parser.parse_args(["policy", "approve", "--error-target", v])
            emit(f"R02.parse[{v!r}]", f"ACCEPT {ns.error_target!r}")
        except SystemExit as exc:
            last = err.getvalue().strip().splitlines()[-1][:120]
            emit(f"R02.parse[{v!r}]", f"exit={exc.code} :: {last}")
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            parser.parse_args(["policy", "approve", "--error-target", "%s %(x)s %d"])
    except SystemExit as exc:
        last = err.getvalue().strip().splitlines()[-1][:160]
        emit("R02.percent_in_message", f"exit={exc.code} :: {last}")
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            parser.parse_args(["policy", "approve", "--error-target", big])
    except SystemExit as exc:
        emit("R02.long_message_size", f"exit={exc.code} stderr {len(err.getvalue())} bytes")

    env = make_env(tmp_path, refdb, work_db)
    register_models(env)
    rep = make_report(tmp_path / "rep")

    # ---- (3b) error targets that pass argparse, through the real command
    for v in ["0.01 ", "+.5", "1e-2", "٠.٥", "١", "0.999999999999999999999", "1e-100000", "-0",
              "0." + "1" * 20000, "0." + "0" * 20000 + "1", "1E-16384", "1e-16383"]:
        shown = v if len(v) < 40 else f"<{len(v)} chars>"
        code, _ = go(env, work_db, f"R03.cli[{shown!r}]",
                     approve_args(rep, TYPE, "--error-target", v))
        if code == 0:
            r = stored(work_db, "error_target::text")
            emit(f"R03.cli[{shown!r}].stored",
                 f"version {r[0]} error_target={str(r[1])[:50]!r} (len {len(str(r[1]))})")
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        p = conn.execute("SELECT payload->>'error_target' FROM work.decision_event WHERE "
                         "action='policy.change' AND payload ? 'error_target' "
                         "ORDER BY event_id DESC LIMIT 1").fetchone()
        emit("R03.payload_of_last", f"{str(p)[:80]}")

    # ---- (5) the family rule
    fam = [("g-up", "llm", "Gemma"), ("g-sp", "llm", "gemma "), ("g-ver", "llm", "gemma-3"),
           ("g-blank1", "llm", ""), ("g-blank2", "decision", ""), ("q-ok", "llm", "qwen"),
           ("g-other-decision", "decision", "gemma")]
    for key, role, family in fam:
        code, printed = owner_run(env, register_args(key, role, family))
        emit(f"F00.register[{key},{family!r}]", f"exit={code}")
    # tier2 = gemma-3-27b (family gemma) in the base recommendation
    cases: dict[str, dict[str, Any]] = {
        "F01.case_Gemma": {"tier3_model": "g-up"},
        "F02.trailing_space_family": {"tier3_model": "g-sp"},
        "F03.gemma-3_vs_gemma": {"tier3_model": "g-ver"},
        "F04.both_blank_family": {"tier2_model": "g-blank2", "tier3_model": "g-blank1"},
        "F05.other_family_ok": {"tier3_model": "q-ok"},
        "F06.tier2_disabled_same_family": {"enabled_tiers": [0, 1, 3],
                                           "tier3_model": "g-other-decision"},
        "F07.both_disabled_same_family": {"enabled_tiers": [0, 1],
                                          "tier3_model": "g-other-decision"},
        "F08.tier3_missing_but_enabled": {"tier3_model": None},
        "F09.tier2_missing_tier3_set": {"tier2_model": None},
        "F10.both_missing_tiers_enabled": {"tier2_model": None, "tier3_model": None},
        "F11.same_model_twice": {"tier3_model": "gemma-3-27b"},
        "F12.tier3_is_the_embedder": {"tier3_model": "bge-m3"},
    }
    for label, change in cases.items():
        r = make_report(tmp_path / "rfam", lambda rec, c=change: rec.update(c))
        code, _ = go(env, work_db, label, approve_args(r))
        if code == 0:
            s = stored(work_db, "tier2_model, tier3_model, enabled_tiers::text")
            emit(f"{label}.stored", f"v{s[0]} tier2={s[1]!r} tier3={s[2]!r} enabled={s[3]}")
    # calibration null in the recommendation (a plausible report for a type without calibration)
    r = make_report(tmp_path / "rcal", lambda rec: rec.update({"calibration": None}))
    go(env, work_db, "C01.calibration_null_in_report", approve_args(r))
    s = stored(work_db, "calibration IS NULL, calibration::text, jsonb_typeof(calibration)")
    emit("C01.stored", f"v{s[0]} sql_null={s[1]} text={s[2]!r} type={s[3]!r}")
    emit("done", "cli probes ran")


def test_rt2_other_unique_constraint(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:  # noqa: F811
    """Is any unique violation reported as 'another approval was written first'? Needs a second
    unique constraint, which the schema does not have: added here by the probe (LIMIT at most)."""
    env = make_env(tmp_path, refdb, work_db)
    register_models(env)
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        cons = conn.execute("SELECT conname, contype FROM pg_constraint WHERE conrelid = "
                            "'work.match_policy_version'::regclass").fetchall()
        idx = conn.execute("SELECT indexname FROM pg_indexes "
                           "WHERE tablename='match_policy_version'").fetchall()
        emit("U00.existing_constraints", f"{cons} indexes={idx}")
        conn.execute("CREATE UNIQUE INDEX rt_dup ON work.match_policy_version (entity_type, k) "
                     "WHERE k IS NOT NULL")
    rep = make_report(tmp_path / "rep")
    go(env, work_db, "U01.first_approval", approve_args(rep))
    url = work_db.admin_url()
    a0, c0 = n_events(url, "benchmark.approve"), n_events(url, "policy.change")
    v0 = len(policy_rows(work_db))
    code, printed = owner_run(env, approve_args(rep))
    emit("U02.second_approval_other_constraint",
         f"exit={code} versions+{len(policy_rows(work_db)) - v0} "
         f"approve-events+{n_events(url, 'benchmark.approve') - a0} "
         f"change-events+{n_events(url, 'policy.change') - c0} :: "
         f"{' | '.join(printed.strip().splitlines()[-2:])[:300]}")


def test_rt2_followup(refdb: PgServer, work_db: WorkDb, tmp_path: Path, monkeypatch: Any) -> None:  # noqa: F811
    """Probes added after reading the first run: float digits setting, JSON null as seen by the
    Python reader, a quoted column name, and an approval racing a pause."""
    from standard.audit import pause as audit_pause

    env = make_env(tmp_path, refdb, work_db)
    register_models(env)
    rep = make_report(tmp_path / "rep")
    code, _ = owner_run(env, approve_args(rep))
    assert code == 0
    monkeypatch.chdir(tmp_path)
    url = work_db.admin_url()

    # extra_float_digits = 0 and 3: compare the stored bits (float8send), not the text
    for efd in (0, -15, 3):
        with psycopg.connect(url) as conn:
            conn.execute(f"SET LOCAL extra_float_digits = {efd}")
            start = insert_next(conn, {"tier3_band_low": "(0.1::float8+0.2::float8)",
                                       "trgm_threshold": "0.123456789012345678::float8"})
            audit_pause.pause(conn, TYPE, FIG)
            new = latest(conn)
            r = conn.execute(
                "SELECT a.tier3_band_low = b.tier3_band_low, a.trgm_threshold = b.trgm_threshold, "
                "b.tier3_band_low - 0.30000000000000004::float8 FROM work.match_policy_version a "
                "JOIN work.match_policy_version b ON a.entity_type = b.entity_type "
                "WHERE a.entity_type=%s AND a.version=%s AND b.version=%s", [TYPE, start, new]).fetchone()
            emit(f"Q01.extra_float_digits={efd}",
                 f"band equal={r[0]} trgm equal={r[1]} band-0.30000000000000004={r[2]}")  # type: ignore[index]
            conn.rollback()

    # JSON null calibration: what the Python reader (psycopg) sees for jsonb 'null' and SQL NULL
    with psycopg.connect(url, autocommit=True) as conn:
        r = conn.execute("SELECT 'null'::jsonb, NULL::jsonb").fetchone()
        emit("Q02.psycopg_reads", f"jsonb 'null' -> {r[0]!r}; SQL NULL -> {r[1]!r}")  # type: ignore[index]

    # a column with a name that needs quoting, view refreshed
    pause_probe(url, "Q03.quoted_column_name",
                ['ALTER TABLE work.match_policy_version ADD COLUMN "Ex.Col ""q"""  text', VIEW],
                {'"Ex.Col ""q"""': "'kept'"})

    # an approval blocked behind an uncommitted pause (the version race between the two writers)
    a = psycopg.connect(url)
    audit_pause.pause(a, TYPE, FIG)
    out: dict[str, tuple[int, str]] = {}
    rep2 = make_report(tmp_path / "rep2", lambda r: r.update({"k": 33}))
    v0 = len(policy_rows(work_db))
    a0 = n_events(url, "benchmark.approve")
    t = threading.Thread(target=lambda: out.update(x=owner_run(env, approve_args(rep2))))
    t.start()
    with psycopg.connect(url, autocommit=True) as w:
        for _ in range(300):
            if w.execute("SELECT count(*) FROM pg_locks WHERE NOT granted AND "
                         "locktype='transactionid'").fetchone()[0] >= 1:  # type: ignore[index]
                break
            time.sleep(0.2)
    a.commit()
    t.join(120)
    a.close()
    code, printed = out["x"]
    emit("Q04.approve_behind_pause", f"exit={code} versions+{len(policy_rows(work_db)) - v0} "
         f"(1 = the pause only) approve-events+{n_events(url, 'benchmark.approve') - a0} :: "
         f"{' | '.join(printed.strip().splitlines()[-2:])[:300]}")

    # type confusion in the recommendation (the new int checks cover k and enabled_tiers only)
    def whole(entry: Any) -> Any:
        def f(folder: Path) -> Path:
            make_report(folder)
            (folder / "recommendation.json").write_text(json.dumps({TYPE: entry}), encoding="utf-8")
            run = json.loads((folder / "run.json").read_text())
            run["sha256"]["recommendation.json"] = sha256(folder / "recommendation.json")
            (folder / "run.json").write_text(json.dumps(run), encoding="utf-8")
            return folder
        return f

    odd = {
        "T01.entry_null": whole(None), "T02.entry_list": whole([]), "T03.entry_string": whole("k"),
        "T04.entry_number": whole(7),
    }
    for label, build in odd.items():
        go(env, work_db, label, approve_args(build(tmp_path / f"o_{label}")))
    muts: dict[str, Any] = {
        "T05.tier2_model_int": {"tier2_model": 5},
        "T06.tier2_model_list": {"tier2_model": ["gemma-3-27b"]},
        "T07.tier2_model_empty_string": {"tier2_model": ""},
        "T08.band_low_string": {"tier3_band_low": "x"},
        "T09.band_low_bool": {"tier3_band_low": True},
        "T10.k_2_pow_40": {"k": 2**40},
        "T11.k_bool": {"k": True},
        "T12.enabled_dupes": {"enabled_tiers": [0, 0, 1, 1]},
        "T13.enabled_unsorted_with_4": {"enabled_tiers": [3, 4, 0]},
        "T14.calibration_huge_nested": {"calibration": {"a": [[[[1]]]] * 1000}},
        "T15.embedder_model_int": {"embedder_model": 3},
    }
    for label, change in muts.items():
        r = make_report(tmp_path / "rt", lambda rec, c=change: rec.update(c))
        go(env, work_db, label, approve_args(r))
