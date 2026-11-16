"""Red-team probes of P2-S03 (round 1). Not a contract test. Run by path on the server:
`pytest -q -p no:randomly -n 0 evidence/P2-S03/redteam/test_rt_p2s03.py -s`. Every probe prints
`RT <id> ...` lines; the verdict is read from those lines (the probes assert almost nothing, so that
every probe runs). Real Postgres (`refdb`), real `std` command, nothing mocked; planted rows live in
rolled-back transactions or in a throw-away database.
"""

from __future__ import annotations

import contextlib
import itertools
import os
import re
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"  # as tests/conftest.py (not loaded here)
HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[3] / "tests")]

from contract.p0_s07.p0_s07_refdata import fresh_stdref  # noqa: E402
from contract.p2_s03.test_p2_s03_analyze import fix1  # noqa: E402, F401
from support.cli import run_std  # noqa: E402
from support.containers import PgServer, WorkDb, refdb, refdb_loaded, work_db  # noqa: E402, F401

from standard.match import tier1  # noqa: E402
from standard.norm import norm_value, translit_key  # noqa: E402

Conn = psycopg.Connection[Any]
ID_COUNTER = itertools.count(-20_000_000, -1)
SECRETS: list[str] = []


def emit(rt: str, text: str) -> None:
    for s in SECRETS:
        text = text.replace(s, "<secret>")
    print(f"RT {rt} {text}", flush=True)


def attack(rt: str, fn: Callable[[], Any]) -> None:
    try:
        fn()
    except Exception as exc:  # the probe reports it; the verdict is read from the line
        emit(rt, f"EXC {type(exc).__name__}: {str(exc)[:300]!r}")


@contextlib.contextmanager
def sandbox(server: PgServer) -> Iterator[tuple[Conn, Conn]]:
    ref = psycopg.connect(server.admin_url("stdref"))
    work = psycopg.connect(server.admin_url("stdwork"))
    try:
        yield ref, work
    finally:
        ref.rollback()
        work.rollback()
        ref.close()
        work.close()


def plant(
    ref: Conn,
    etype: str,
    names: list[dict[str, Any]],
    *,
    status: str = "active",
    attrs: list[tuple[str, str, bool]] | None = None,
) -> int:
    """names: dict(norm, trusted, scope, translit, closed). attrs: (key, value, closed)."""
    eid = next(ID_COUNTER)
    ref.execute(
        "INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id) "
        "VALUES (%s, %s, %s, 1, 0)",
        [eid, etype, status],
    )
    for n in names:
        norm = n["norm"]
        if n.get("closed"):
            ref.execute(
                "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, name_type, "
                "source_kind, trusted, scope_binding_id, translit_name, valid_from, valid_to) "
                "VALUES (%s, %s, %s, %s, 'alias', 'rt', true, NULL, %s, now() - interval '2 day', "
                "now() - interval '1 day')",
                [eid, etype, norm, norm, n.get("translit")],
            )
        else:
            ref.execute(
                "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, name_type, "
                "source_kind, trusted, scope_binding_id, translit_name) "
                "VALUES (%s, %s, %s, %s, 'alias', 'rt', %s, %s, %s)",
                [eid, etype, norm, norm, n.get("trusted", True), n.get("scope"), n.get("translit")],
            )
    for key, value, closed in attrs or []:
        ref.execute(
            "INSERT INTO ref.entity_attribute (entity_id, key, value, valid_from, valid_to) "
            "VALUES (%s, %s, %s, now() - interval '2 day', "
            + ("now() - interval '1 day')" if closed else "NULL)"),
            [eid, key, value],
        )
    return eid


def retr(
    ref: Conn,
    work: Conn,
    etype: str,
    q: str,
    ctx: dict[str, Any] | None = None,
    thr: Any = None,
    binding: int = 7301,
) -> list[dict[str, Any]]:
    return tier1.retrieve(
        ref,
        work,
        binding={"binding_id": binding, "entity_type": etype},
        norm_value=q,
        context=ctx or {},
        policy={"trgm_threshold": thr},
    )


def ids(c: list[dict[str, Any]]) -> list[int]:
    return [int(x["entity_id"]) for x in c]


def uniq(prefix: str = "zqx") -> str:
    return f"{prefix} {uuid.uuid4().hex[:12]}"


# --------------------------------------------------------------------------- RT-01 org_key


def test_rt01_org_key() -> None:
    cases: list[tuple[str, str, list[str]]] = [
        ("01a only-a-form", "AG", ["AG"]),
        ("01b empty", "", ["AG"]),
        ("01c whitespace", "   \t ", ["AG"]),
        ("01d ampersand form", "Acme GmbH & Co. KG", ["GmbH & Co. KG", "KG", "GmbH"]),
        ("01d2 ampersand form only", "Acme GmbH & Co. KG", ["GmbH & Co. KG"]),
        ("01e fullwidth", "ＡＢＣ ＡＧ", ["AG"]),
        ("01f cyrillic lookalike A in name", "Siemens АG", ["AG"]),
        ("01g cyrillic lookalike A in form", "Siemens AG", ["АG"]),
        ("01h greek AE greek form", "Acme ΑΕ", ["ΑΕ"]),
        ("01i greek AE latin form", "Acme ΑΕ", ["AE"]),
        ("01j turkish AS", "Yildiz Insaat A.Ş.", ["A.Ş."]),
        ("01k turkish name form", "ACME ANONİM ŞİRKETİ", ["Anonim Şirketi"]),
        ("01l NFKC composed form", "Acme Sá", ["Sá"]),
        ("01m CJK glued", "トヨタ自動車株式会社", ["株式会社"]),
        ("01n CJK spaced", "トヨタ 株式会社", ["株式会社"]),
        ("01o blank forms", "Acme", ["", "  ", ".", "&"]),
        ("01p both ends", "AG Siemens AG", ["AG"]),
        ("01q hyphenated form", "Siemens A-G", ["AG"]),
        ("01r co ltd", "Acme Co., Ltd.", ["Co., Ltd.", "Ltd"]),
        ("01s punct only", "&", ["AG"]),
        ("01t comma", "AG,", ["AG"]),
        ("01u sql metachar", "x'); DROP TABLE ref.entity_name; -- AG", ["AG"]),
    ]
    for rt, value, forms in cases:
        attack(rt, lambda: emit(rt, f"{value!r} forms={forms!r} -> {tier1.org_key(value, forms)!r}"))
    t = time.monotonic()
    many = " ".join(["abc"] * 100_000) + " AG"
    r = tier1.org_key(many, ["AG", "Gesellschaft mit beschraenkter Haftung"])
    emit("01v", f"100k tokens + AG: {time.monotonic() - t:.2f}s, len out {len(r)}, ends ag: {r.endswith('ag')}")
    t = time.monotonic()
    r = tier1.org_key("a" * 100_000 + " AG", ["AG"])
    emit("01w", f"100k-char token + AG: {time.monotonic() - t:.2f}s, len out {len(r)}")


# --------------------------------------------------------------------------- RT-02 hostile values


def test_rt02_hostile_values(refdb: PgServer) -> None:
    values = [
        "x'); DROP TABLE ref.entity_name; --",
        "%s", "%(q)s", "'; select pg_sleep(5); --", "\\", "$$ x $$", 'a"b"c', "ab%", "_%",
        "a\nb", "''''", "ｘｙｚｗ 日本語", "ıİ i̇", "é́́",
    ]  # fmt: skip
    for etype in ("skill", "organization", "location"):
        with sandbox(refdb) as (ref, work):
            ref.execute("SELECT 1")
            before = ref.execute("SELECT count(*) FROM ref.entity_name").fetchone()[0]  # type: ignore[index]
            planted = {v: plant(ref, etype, [{"norm": norm_value(v)}]) for v in values}
            for v in values:
                def one(v: str = v) -> None:
                    got = ids(retr(ref, work, etype, norm_value(v), {"country": v}))
                    emit(
                        f"02.{etype}",
                        f"{v!r}: {len(got)} candidates, own entity found={planted[v] in got}",
                    )
                attack(f"02.{etype}", one)
            after = ref.execute("SELECT count(*) FROM ref.entity_name").fetchone()[0]  # type: ignore[index]
            emit(f"02.{etype}.table", f"entity_name rows before {before} planted {len(values)} after {after}")


# --------------------------------------------------------------------------- RT-03 empty/long


def test_rt03_empty_and_long(refdb: PgServer) -> None:
    with sandbox(refdb) as (ref, work):
        ref.execute("SET statement_timeout = '90s'")
        for i in range(300):
            plant(ref, "skill", [{"norm": f"rt03 name {uuid.uuid4().hex} {i}"}])
            plant(ref, "organization", [{"norm": f"rt03 org {uuid.uuid4().hex} {i}"}])
        ref.execute("ANALYZE ref.entity_name")
        for etype in ("skill", "organization", "location"):
            for q in ("", "   ", "\t\n"):
                def one(q: str = q, etype: str = etype) -> None:
                    emit(f"03.empty.{etype}", f"{q!r} -> {retr(ref, work, etype, q)}")
                attack(f"03.empty.{etype}", one)
        for n in (5_000, 100_000):
            for etype in ("skill", "organization"):
                def big(n: int = n, etype: str = etype) -> None:
                    q = ("rt03name" * (n // 8 + 1))[:n]
                    t = time.monotonic()
                    got = retr(ref, work, etype, q)
                    emit(f"03.long.{etype}", f"{n} chars one token: {time.monotonic() - t:.2f}s, {len(got)} candidates")
                    q = " ".join(["rt03", "name"] * (n // 10))
                    t = time.monotonic()
                    got = retr(ref, work, etype, q)
                    emit(f"03.long.{etype}", f"{len(q)} chars many tokens: {time.monotonic() - t:.2f}s, {len(got)} candidates")
                attack(f"03.long.{etype}", big)
        def nul() -> None:
            retr(ref, work, "skill", "ab\x00cd")
        attack("03.nul", nul)
        ref.rollback()
        work.rollback()


# --------------------------------------------------------------------------- RT-04 blocking


def test_rt04_blocking(refdb: PgServer) -> None:
    with sandbox(refdb) as (ref, work):
        q = uniq("blk")
        e: dict[str, int] = {}
        e["org_fr_lower"] = plant(ref, "organization", [{"norm": q}], attrs=[("country", "fr", False)])
        e["org_de"] = plant(ref, "organization", [{"norm": q}], attrs=[("country", "DE", False)])
        e["org_none"] = plant(ref, "organization", [{"norm": q}])
        e["org_fr_closed"] = plant(
            ref, "organization", [{"norm": q}], attrs=[("country", "FR", True), ("country", "DE", False)]
        )
        e["org_fr_and_de"] = plant(
            ref, "organization", [{"norm": q}], attrs=[("country", "FR", False), ("country", "DE", False)]
        )
        e["loc_fr"] = plant(ref, "location", [{"norm": q}], attrs=[("country", "FR", False)])
        e["loc_de"] = plant(ref, "location", [{"norm": q}], attrs=[("country", "DE", False)])
        e["skill_fr"] = plant(ref, "skill", [{"norm": q}], attrs=[("country", "FR", False)])
        e["skill_de"] = plant(ref, "skill", [{"norm": q}], attrs=[("country", "DE", False)])
        back = {v: k for k, v in e.items()}
        ctxs: list[tuple[str, Any]] = [
            ("FR", {"country": "FR"}), ("' fr '", {"country": " fr "}), ("ZZ unknown", {"country": "ZZ"}),
            ("none", {}), ("list", {"country": ["FR", "DE"]}), ("empty", {"country": ""}),
            ("blank", {"country": "   "}), ("null", {"country": None}), ("int", {"country": 33}),
            ("inj", {"country": "FR' OR '1'='1"}), ("pct", {"country": "%"}),
            ("case", {"country": "Fr"}),
        ]  # fmt: skip
        for etype in ("organization", "location", "skill"):
            for label, ctx in ctxs:
                def one(etype: str = etype, label: str = label, ctx: Any = ctx) -> None:
                    got = sorted(back[i] for i in ids(retr(ref, work, etype, q, ctx)))
                    emit("04", f"{etype} ctx {label}: {got}")
                attack("04", one)


# --------------------------------------------------------------------------- RT-05 union, merged, closed


def test_rt05_union_merged_closed(refdb: PgServer) -> None:
    with sandbox(refdb) as (ref, work):
        auth = ref.execute("SELECT authority_id FROM ref.authority WHERE code = 'gleif_elf'").fetchone()
        assert auth is not None
        rel = ref.execute(
            "INSERT INTO ref.authority_release (authority_id, version, retrieved_at, local_path, "
            "sha256, status) VALUES (%s, 'rt05', now(), '/none', 'x', 'active') RETURNING release_id",
            [auth[0]],
        ).fetchone()
        assert rel is not None
        ref.execute(
            "INSERT INTO ref.legal_form (release_id, row_no, elf_code, country, lang, local_name, "
            "translit_name, abbreviations, status) VALUES (%s, 1, 'RT05', 'XA', 'xx', "
            "'Zwei Wort Gesellschaft', 'zwei wort gesellschaft', ARRAY['ZWG'], 'inactive')",
            [rel[0]],
        )
        base = "qvxkjwzt"
        org = plant(ref, "organization", [{"norm": base}], attrs=[("country", "XA", False)])
        q = f"{base} zwei wort gesellschaft"
        sim = ref.execute("SELECT similarity(%s, %s)", [base, q]).fetchone()[0]  # type: ignore[index]
        emit("05.union", f"similarity(entity, full query)={sim:.3f} (control must be < 0.3)")
        for label, ctx in (("XA", {"country": "XA"}), ("none", {}), ("XB", {"country": "XB"})):
            got = ids(retr(ref, work, "organization", q, ctx))
            emit("05.union", f"ctx {label}: found org={org in got}")
        # strip too much: the key without the form is shorter; the full key must still find a
        # long entity name
        full = plant(ref, "organization", [{"norm": q}], attrs=[("country", "XA", False)])
        got = ids(retr(ref, work, "organization", q, {"country": "XA"}))
        emit("05.union", f"full-name entity found={full in got}, stripped-name entity found={org in got}")

        # merged / inactive survivors
        m = uniq("mrg")
        c = plant(ref, "skill", [])  # final survivor, no name of its own
        b = plant(ref, "skill", [], status="merged")
        a1 = plant(ref, "skill", [{"norm": m}], status="merged")
        a2 = plant(ref, "skill", [{"norm": m + " x"}], status="merged")
        for old, new in ((a1, b), (a2, c), (b, c)):
            ref.execute(
                "INSERT INTO ref.entity_redirect (old_entity_id, new_entity_id, event_id) VALUES (%s, %s, 0)",
                [old, new],
            )
        plain_merged = plant(ref, "skill", [{"norm": m}], status="merged")
        dep = plant(ref, "skill", [{"norm": m}], status="deprecated")
        prop = plant(ref, "skill", [{"norm": m}], status="proposed")
        got = retr(ref, work, "skill", m)
        label = {c: "C(survivor)", b: "B(merged)", a1: "A1", a2: "A2", plain_merged: "merged-no-redirect", dep: "deprecated", prop: "proposed"}
        emit("05.merged", f"candidates {[(label.get(x['entity_id']), round(x['lexical'], 2)) for x in got]}")

        # closed names
        cq = uniq("cls")
        only_closed = plant(ref, "skill", [{"norm": cq, "closed": True, "translit": cq}])
        mixed = plant(ref, "skill", [{"norm": cq, "closed": True}, {"norm": cq + " b"}])
        got = retr(ref, work, "skill", cq)
        emit("05.closed", f"only_closed found={only_closed in ids(got)}, mixed found={mixed in ids(got)}, rows of mixed={[x for x in got if x['entity_id'] == mixed]}")
        cyr = "кварцлуг" + uuid.uuid4().hex[:4]
        lat = translit_key(cyr)
        closed_tr = plant(ref, "skill", [{"norm": lat, "closed": True, "translit": lat}])
        got = retr(ref, work, "skill", cyr)
        emit("05.closed.translit", f"closed latin name found via translit={closed_tr in ids(got)}")


# --------------------------------------------------------------------------- RT-06 ties, threshold


def test_rt06_ties_and_threshold(refdb: PgServer) -> None:
    with sandbox(refdb) as (ref, work):
        q = uniq("tie")
        pool = [plant(ref, "skill", [{"norm": q}]) for _ in range(60)]
        runs = [ids(retr(ref, work, "skill", q)) for _ in range(4)]
        emit("06.ties", f"stable across 4 runs={all(r == runs[0] for r in runs)}, len={len(runs[0])}, "
             f"equals lowest-50-entity_id={runs[0] == sorted(pool)[:50]}")
        ref.rollback()
        q = uniq("tie")
        pool = [plant(ref, "skill", [{"norm": q}]) for _ in range(3)]
        near = plant(ref, "skill", [{"norm": q[:-2] + "zz"}])
        for thr in (None, 0, 0.0, 0.3, 0.99, 1, 1.0, 1.5, -0.1, float("nan"), Decimal("0.5"), "abc", True):
            def one(thr: Any = thr) -> None:
                got = ids(retr(ref, work, "skill", q, thr=thr))
                emit("06.thr", f"threshold {thr!r}: {len(got)} candidates, near found={near in got}")
                ref.execute("SELECT 1")
            attack("06.thr", one)
        # leakage of the setting
        ref.execute("SET pg_trgm.similarity_threshold = 0.9")
        retr(ref, work, "skill", q, thr=0.2)
        shown = ref.execute("SHOW pg_trgm.similarity_threshold").fetchone()[0]  # type: ignore[index]
        retr(ref, work, "skill", q, thr=None)
        shown2 = ref.execute("SHOW pg_trgm.similarity_threshold").fetchone()[0]  # type: ignore[index]
        emit("06.leak", f"caller set 0.9; after retrieve(thr=0.2): {shown}; after retrieve(None): {shown2}")


# --------------------------------------------------------------------------- RT-07 translit


def test_rt07_translit(refdb: PgServer) -> None:
    with sandbox(refdb) as (ref, work):
        cyr = "кварцлуг" + uuid.uuid4().hex[:4]
        lat = translit_key(cyr)
        e_cyr = plant(ref, "skill", [{"norm": cyr, "translit": lat}])
        e_lat = plant(ref, "skill", [{"norm": lat, "translit": lat}])
        e_lat_null = plant(ref, "skill", [{"norm": lat + "x"}])  # translit_name NULL (not backfilled)
        for label, q in (("cyrillic query", cyr), ("latin query", lat)):
            got = ids(retr(ref, work, "skill", q))
            emit("07", f"{label}: cyr entity={e_cyr in got}, latin entity={e_lat in got}, latin-null-translit={e_lat_null in got}")
        for q in ("☃☃☃", "​", "日本語", "ｘｙｚ"):
            attack("07.odd", lambda q=q: emit("07.odd", f"{q!r} translit {translit_key(q)!r}: {len(retr(ref, work, 'skill', q))} candidates"))


# --------------------------------------------------------------------------- RT-08 save


def test_rt08_save(refdb: PgServer) -> None:
    with sandbox(refdb) as (ref, work):
        ev = work.execute("SELECT min(event_id) FROM work.decision_event").fetchone()[0]  # type: ignore[index]
        db = work.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES (%s, 'postgres', %s) RETURNING db_id",
            [uniq("rtdb"), "RT" + uuid.uuid4().hex[:8].upper()],
        ).fetchone()[0]  # type: ignore[index]
        bnd = work.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, data_type, "
            "entity_type, status, event_id) VALUES (%s, 'public', 't', 'c', 'text', 'skill', 'suggested', %s) "
            "RETURNING binding_id",
            [db, ev],
        ).fetchone()[0]  # type: ignore[index]
        val = work.execute(
            "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, display_value, occurrences) "
            "VALUES (%s, 'x', 'h', 'x', 1) RETURNING value_id",
            [bnd],
        ).fetchone()[0]  # type: ignore[index]
        c1 = [{"entity_id": 1, "name_id": 1, "lexical": 0.9}]
        c2 = [{"entity_id": 2, "name_id": 2, "lexical": 0.8}, {"entity_id": 3, "name_id": 3, "lexical": 0.7}]
        tier1.save_retrieved(work, val, "fpA", c1)
        tier1.save_retrieved(work, val, "fpA", c1)
        tier1.save_retrieved(work, val, "fpA", c2)
        tier1.save_retrieved(work, val, "fpB", c1)
        work.execute(
            "INSERT INTO work.candidate_set (value_id, ref_fingerprint, stage, candidates) "
            "VALUES (%s, 'fpA', 'reranked', '[]')",
            [val],
        )
        tier1.save_retrieved(work, val, "fpA", c1)
        rows = work.execute(
            "SELECT ref_fingerprint, stage, jsonb_array_length(candidates) FROM work.candidate_set "
            "WHERE value_id = %s ORDER BY 1, 2",
            [val],
        ).fetchall()
        emit("08", f"rows after 3 saves fpA, 1 save fpB, 1 reranked fpA: {rows}")
        def bad() -> None:
            tier1.save_retrieved(work, -5, "fpA", c1)
        attack("08.fk", bad)
        work.rollback()
        work.execute("SELECT 1")


# --------------------------------------------------------------------------- RT-09 index


def test_rt09_explain(refdb: PgServer) -> None:
    with sandbox(refdb) as (ref, work):
        for i in range(2000):
            n = f"rt09 {uuid.uuid4().hex[:10]} {i}"
            plant(ref, "skill", [{"norm": n, "translit": n}])
        ref.execute("ANALYZE ref.entity_name")
        for col in ("norm_name", "translit_name"):
            for setting in ("default", "seqscan+indexscan off"):
                if setting != "default":
                    ref.execute("SET LOCAL enable_seqscan = off")
                    ref.execute("SET LOCAL enable_indexscan = off")
                query = sql.SQL("EXPLAIN ") + sql.SQL(tier1.SEARCH_SQL).format(col=sql.Identifier(col))
                plan = ref.execute(
                    query, {"q": "rt09 abcdef", "type": "skill", "binding": 7301, "country": None, "limit": 50}
                ).fetchall()
                text = " | ".join(r[0].strip() for r in plan if "Index" in r[0] or "Scan" in r[0])
                emit("09", f"{col} {setting}: {text[:400]}")
            ref.execute("RESET enable_seqscan")
            ref.execute("RESET enable_indexscan")
        ref.execute("SET LOCAL enable_seqscan = off")
        for col in ("norm_name", "translit_name"):
            plan = ref.execute(
                f"EXPLAIN SELECT entity_id FROM ref.entity_name n WHERE n.valid_to IS NULL AND n.{col} % 'rt09 abcdef'"
            ).fetchall()
            emit("09.plain", f"{col} plain query, seqscan off: " + " | ".join(r[0].strip() for r in plan if "Scan" in r[0]))
        ref.execute("DROP INDEX ref.entity_name_tier0")  # rolled back with the sandbox
        ref.execute("DROP INDEX ref.entity_name_entity")
        for col in ("norm_name", "translit_name"):
            plan = ref.execute(
                f"EXPLAIN SELECT entity_id FROM ref.entity_name n WHERE n.valid_to IS NULL AND n.{col} % 'rt09 abcdef'"
            ).fetchall()
            emit("09.plain_gin_only", f"{col} plain query, only the GIN indexes left, seqscan off: " + " | ".join(r[0].strip() for r in plan if "Scan" in r[0]))
        for col in ("norm_name", "translit_name"):
            query = sql.SQL("EXPLAIN ") + sql.SQL(tier1.SEARCH_SQL).format(col=sql.Identifier(col))
            plan = ref.execute(
                query, {"q": "rt09 abcdef", "type": "skill", "binding": 7301, "country": None, "limit": 50}
            ).fetchall()
            emit("09.notier0", f"{col} full search SQL, tier0 and entity btree indexes dropped, seqscan off: " + " | ".join(r[0].strip() for r in plan if "Scan" in r[0]))
        idx = ref.execute(
            "SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'entity_name' AND indexname LIKE '%trgm'"
        ).fetchall()
        for name, d in idx:
            emit("09.def", f"{name}: {d}")


# --------------------------------------------------------------------------- RT-10 backfill


def test_rt10_backfill(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    from standard.refdata import seed

    SECRETS.extend([refdb.admin_password, refdb.app_password])
    names = ["Москва", "☃", "​", "", "日本語", "plain ascii", "Ελλάδα", "ß straße", "x" * 2000] + [
        f"название {i}" for i in range(6000)
    ]
    with fresh_stdref(refdb, work_db, tmp_path / "env", tmp_path / "data") as (env, admin_url):
        dbname = admin_url.rsplit("/", 1)[1]
        with psycopg.connect(admin_url, autocommit=True) as a:
            a.execute(
                "INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id) "
                "VALUES (-1, 'skill', 'active', 1, 0)"
            )
            with a.cursor() as cur:
                cur.executemany(
                    "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, name_type, "
                    "source_kind, trusted) VALUES (-1, 'skill', %s, %s, 'alias', 'rt', true)",
                    [(n, norm_value(n)) for n in names],
                )
            total = a.execute("SELECT count(*) FROM ref.entity_name").fetchone()[0]  # type: ignore[index]
            nulls = lambda: a.execute(  # noqa: E731
                "SELECT count(*) FROM ref.entity_name WHERE translit_name IS NULL"
            ).fetchone()[0]  # type: ignore[index]
            emit("10.setup", f"rows {total}, translit NULL {nulls()}")

            r = run_std(["refdata", "seed", "--type", "skill", "--backfill-translit"], env)
            emit("10.type", f"rc={r.returncode} out={(r.stdout + r.stderr)[-250:]!r} NULL after={nulls()}")

            with psycopg.connect(refdb.app_url(dbname)) as app:  # as std_app, 10 batches of 100
                after = 0
                for _ in range(10):
                    after, n = seed.backfill_translit_batch(app, after, 100)
                    app.commit()
            emit("10.partial", f"after 10 batches of 100 (killed): NULL left {nulls()}")

            outs: list[str] = []
            def cli() -> None:
                r = run_std(["refdata", "seed", "--backfill-translit"], env)
                outs.append(f"rc={r.returncode} {(r.stdout + r.stderr).strip()[-120:]!r}")
            ts = [threading.Thread(target=cli) for _ in range(2)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            emit("10.concurrent_cli", f"{outs}; NULL left {nulls()}")
            bad = [
                (n, k)
                for n, k in a.execute("SELECT name, translit_name FROM ref.entity_name").fetchall()
                if k != translit_key(n)
            ]
            emit("10.values", f"{len(bad)} names whose translit_name differs from translit_key(name): {bad[:3]!r}")
            empties = a.execute("SELECT count(*) FROM ref.entity_name WHERE translit_name = ''").fetchone()[0]  # type: ignore[index]
            emit("10.empty", f"names with empty translit_name (not NULL): {empties}")
            xmin1 = a.execute("SELECT sum(xmin::text::bigint) FROM ref.entity_name").fetchone()[0]  # type: ignore[index]
            r = run_std(["refdata", "seed", "--backfill-translit"], env)
            xmin2 = a.execute("SELECT sum(xmin::text::bigint) FROM ref.entity_name").fetchone()[0]  # type: ignore[index]
            emit("10.idempotent", f"rc={r.returncode} out={r.stdout.strip()[-60:]!r} rows rewritten={xmin1 != xmin2}")

            # race of two batch loops (the CLI loops) on a table with every key NULL again
            a.execute("UPDATE ref.entity_name SET translit_name = NULL")
            errs: list[str] = []
            def loop() -> None:
                try:
                    with psycopg.connect(refdb.app_url(dbname)) as c:
                        after = 0
                        while True:
                            after, n = seed.backfill_translit_batch(c, after, 200)
                            c.commit()
                            if not n:
                                break
                except Exception as exc:
                    errs.append(f"{type(exc).__name__}: {str(exc)[:100]}")
            ts = [threading.Thread(target=loop) for _ in range(3)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            emit("10.race", f"3 loops, errors {errs}, NULL left {nulls()}")
            pre = a.execute("SELECT count(*) FROM pg_stat_user_tables WHERE relname = 'entity_name' AND last_analyze IS NOT NULL").fetchone()[0]  # type: ignore[index]
            emit("10.analyze", f"entity_name analyzed after backfill: {pre}")


# --------------------------------------------------------------------------- RT-11 view


def test_rt11_view(work_db: WorkDb) -> None:
    cols = (
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'work' "
        "AND table_name = %s ORDER BY ordinal_position"
    )
    with psycopg.connect(work_db.admin_url()) as a:
        t = [c for (c,) in a.execute(cols, ["match_policy_version"]).fetchall()]
        v = [c for (c,) in a.execute(cols, ["match_policy"]).fetchall()]
        emit("11.cols", f"view==table order: {t == v}; view cols {v}")
        a.execute(
            "INSERT INTO work.match_policy_version (entity_type, version, error_target, audit_rate, "
            "enabled_tiers, tier0_paused, event_id, trgm_threshold) "
            "SELECT entity_type, version + 1, error_target, audit_rate, enabled_tiers, tier0_paused, "
            "event_id, 0.55 FROM work.match_policy WHERE entity_type = 'skill'"
        )
        row = a.execute("SELECT version, trgm_threshold FROM work.match_policy WHERE entity_type = 'skill'").fetchone()
        n = a.execute("SELECT count(*) FROM work.match_policy").fetchone()[0]  # type: ignore[index]
        emit("11.rows", f"skill current row {row}, rows in view {n}")
        priv = a.execute(
            "SELECT " + ", ".join(f"has_table_privilege('std_app', 'work.match_policy', '{p}')" for p in ("SELECT", "INSERT", "UPDATE", "DELETE"))
        ).fetchone()
        emit("11.grants", f"std_app SELECT/INSERT/UPDATE/DELETE on view: {priv}")
        own = a.execute("SELECT pg_get_userbyid(relowner), reloptions FROM pg_class WHERE oid = 'work.match_policy'::regclass").fetchone()
        emit("11.owner", f"{own}")
        a.rollback()
        # 0012 twice
        mig = (HERE.parents[3] / "src/standard/migrations/stdwork/0012_match_policy_view.sql").read_text()
        a.execute(mig)
        a.execute(mig)
        v2 = [c for (c,) in a.execute(cols, ["match_policy"]).fetchall()]
        emit("11.twice", f"0012 applied twice, columns same: {v2 == v}")
        a.rollback()


# --------------------------------------------------------------------------- RT-12 FIX1


def test_rt12_fix1(fix1: Any, refdb: PgServer) -> None:  # noqa: F811
    from contract.p0_s13.p0_s13_refdata import seed as run_seed

    SECRETS.extend([refdb.admin_password, refdb.app_password])
    emit("12.first", f"first seed rc={fix1.first.returncode}")
    dbname = fix1.ref_url.rsplit("/", 1)[1]
    with psycopg.connect(fix1.ref_url, autocommit=True) as a:
        total, nulls = a.execute(
            "SELECT count(*), count(*) FILTER (WHERE translit_name IS NULL) FROM ref.entity_name"
        ).fetchone()  # type: ignore[misc]
        rows = a.execute("SELECT name, translit_name FROM ref.entity_name").fetchall()
        bad = [(n, k) for n, k in rows if k != translit_key(n)]
        non_ascii = sum(1 for n, _ in rows if not n.isascii())
        emit("12.seed_translit", f"names {total}, NULL {nulls}, differ from translit_key {len(bad)}, non-ascii names {non_ascii}")
        owners = a.execute(
            "SELECT relname, pg_get_userbyid(relowner) FROM pg_class WHERE oid = ANY(ARRAY["
            "'ref.external_concept'::regclass, 'ref.external_concept_version'::regclass, 'ref.entity_external_map'::regclass, "
            "'ref.concept_crosswalk'::regclass, 'ref.entity'::regclass, 'ref.entity_name'::regclass, "
            "'ref.entity_attribute'::regclass, 'ref.entity_relation'::regclass])"
        ).fetchall()
        emit("12.owners", f"{owners}")
        attrs = a.execute(
            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls, rolinherit FROM pg_roles WHERE rolname = 'std_app'"
        ).fetchone()
        members = a.execute(
            "SELECT count(*) FROM pg_auth_members WHERE member = (SELECT oid FROM pg_roles WHERE rolname = 'std_app')"
        ).fetchone()[0]  # type: ignore[index]
        emit("12.std_app", f"super/createdb/createrole/bypassrls/inherit {attrs}; member of {members} roles")
    # std_app cannot analyze (what the admin connection is for): a notice, not an error
    notices: list[str] = []
    with psycopg.connect(refdb.app_url(dbname), autocommit=True) as app:
        app.add_notice_handler(lambda d: notices.append(d.message_primary or ""))
        app.execute("ANALYZE ref.entity_name")
    emit("12.app_analyze", f"std_app ANALYZE raised nothing; notices {notices}")
    # failing owner connection: a wrong password for STD_ADMIN_URL
    bad_url = re.sub(r":[^:@/]+@", ":wrongpw@", fix1.ref_url)
    with psycopg.connect(fix1.ref_url, autocommit=True) as a:
        e0 = a.execute("SELECT count(*) FROM ref.entity").fetchone()[0]  # type: ignore[index]
    r = run_std(["refdata", "seed"], fix1.env, extra_env={"STD_ADMIN_URL": bad_url})
    with psycopg.connect(fix1.ref_url, autocommit=True) as a:
        e1 = a.execute("SELECT count(*) FROM ref.entity").fetchone()[0]  # type: ignore[index]
    emit("12.bad_admin", f"rc={r.returncode} entities {e0}->{e1} stderr={(r.stderr or r.stdout)[-420:]!r}")
    r = run_seed(fix1.env)
    emit("12.second", f"second seed rc={r.returncode} out={r.stdout.strip()[-80:]!r}")


# --------------------------------------------------------------------------- RT-13 real volume (read-only)


def test_rt13_real_volume_plans(refdb_loaded: PgServer) -> None:
    """Read-only: counts, EXPLAIN (ANALYZE) of the two searches, and timed retrieve() calls on the
    loaded reference volume. Nothing is written; one statement may run 120 s at most."""
    SECRETS.extend([refdb_loaded.admin_password, refdb_loaded.app_password])
    ref = psycopg.connect(refdb_loaded.app_url("stdref"), autocommit=True)
    work = psycopg.connect(refdb_loaded.app_url("stdwork"), autocommit=True)
    ref.execute("SET statement_timeout = '120s'")
    def counts() -> None:
        row = ref.execute(
            "SELECT reltuples::bigint, pg_size_pretty(pg_total_relation_size('ref.entity_name')) "
            "FROM pg_class WHERE oid = 'ref.entity_name'::regclass"
        ).fetchone()
        emit("13.size", f"entity_name reltuples/size {row}")
        row = ref.execute(
            "SELECT count(*) FILTER (WHERE translit_name IS NULL), count(*) FILTER (WHERE valid_to IS NOT NULL), count(*) "
            "FROM ref.entity_name"
        ).fetchone()
        emit("13.nulls", f"translit NULL / closed names / all: {row}")
        row = ref.execute(
            "SELECT last_analyze, last_autoanalyze FROM pg_stat_user_tables WHERE relname = 'entity_name'"
        ).fetchone()
        emit("13.stats", f"entity_name last_analyze/last_autoanalyze {row}")
    attack("13.counts", counts)
    cases = [
        ("skill", "python programming", {}),
        ("organization", "microsoft corp.", {"country": "US"}),
        ("organization", "siemens aktiengesellschaft", {}),
        ("location", "москва", {}),
        ("location", "munchen", {"country": "DE"}),
        ("skill", "pythn programing " * 300, {}),
    ]
    for etype, q, ctx in cases:
        def one(etype: str = etype, q: str = q, ctx: dict[str, Any] = ctx) -> None:
            t = time.monotonic()
            got = retr(ref, work, etype, q, ctx)
            emit("13.retrieve", f"{etype} {q[:30]!r} ({len(q)} chars) ctx={ctx}: {time.monotonic() - t:.2f}s, {len(got)} candidates")
        attack("13.retrieve", one)
    for etype, col, q in (("organization", "norm_name", "microsoft"), ("organization", "translit_name", "moskva"), ("location", "translit_name", "moskva")):
        def plan(etype: str = etype, col: str = col, q: str = q) -> None:
            query = sql.SQL("EXPLAIN (ANALYZE, BUFFERS) ") + sql.SQL(tier1.SEARCH_SQL).format(col=sql.Identifier(col))
            rows = ref.execute(query, {"q": q, "type": etype, "binding": 1, "country": None, "limit": 50}).fetchall()
            keep = [r[0].strip() for r in rows if "Scan" in r[0] or "Execution Time" in r[0] or "Planning Time" in r[0]]
            emit("13.plan", f"{etype} {col} {q!r}: {' | '.join(keep)[:600]}")
        attack("13.plan", plan)
