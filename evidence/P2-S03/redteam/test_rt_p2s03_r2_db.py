"""Red-team probes of P2-S03 (round 2): own SQL checks (D1) of the `&` form claim (F1) and of the
FIX1 ANALYZE claim. Run on the server: `pytest -q -p no:randomly -n 0 <this file> -s`.
Prints `RT2 <id> ...` lines. Small fixtures only (`refdb`), never `refdb_loaded`."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"
T = Path(__file__).resolve().parents[3] / "tests"
sys.path[:0] = [str(T), str(T / "contract" / "p2_s03")]

from contract.p2_s03.test_p2_s03_analyze import fix1, statistics  # noqa: E402, F401
from contract.p2_s03.test_p2_s03_round1_planted import plant_forms  # noqa: E402
from p2_s03_world import ids_of, retrieve, sandbox  # noqa: E402
from support.containers import PgServer, WorkDb, refdb, work_db  # noqa: E402, F401


def emit(rt: str, text: str) -> None:
    print(f"RT2 {rt} {text}", flush=True)


def test_r2_amp_form_own_sql(refdb: PgServer) -> None:
    form = "gmbh & co. kg"
    with sandbox(refdb) as box:
        plant_forms(box, [("XA", "Zzq Handel & Co. KG", "zzq handel & co. kg", ["Zzq & Co."])])
        org = box.entity("organization", [("zorbvex plimta", True)], attributes={"country": "XA"})
        other = box.entity("organization", [("zorbvex plimta", True)], attributes={"country": "XB"})
        q = "Zorbvex Plimta Zzq Handel & Co. KG"
        # own SQL: the plant, the similarities, the forms the active release holds for XA
        sims = box.ref.execute(
            "SELECT similarity(%s, 'zorbvex plimta'), similarity('zorbvex plimta','zorbvex plimta')",
            [q.lower()],
        ).fetchone()
        forms = box.ref.execute(
            "SELECT u FROM ref.legal_form f JOIN ref.authority_release r USING (release_id) "
            "JOIN ref.authority a USING (authority_id) CROSS JOIN LATERAL "
            "unnest(ARRAY[f.local_name, f.translit_name] || f.abbreviations) u "
            "WHERE a.code='gleif_elf' AND r.status='active' AND f.country='XA'"
        ).fetchall()
        in_a = ids_of(retrieve(box.ref, box.work, "organization", q, context={"country": "XA"}))
        in_b = ids_of(retrieve(box.ref, box.work, "organization", q, context={"country": "XB"}))
        none = ids_of(retrieve(box.ref, box.work, "organization", q))
        in_db = box.ref.execute(
            "SELECT entity_id FROM ref.entity_name WHERE norm_name = 'zorbvex plimta' "
            "AND entity_type='organization' AND valid_to IS NULL ORDER BY 1"
        ).fetchall()
        emit("l1", f"sim(full,bare)={sims[0]:.3f} (<0.3 needed) forms XA={[f[0] for f in forms]}")
        emit("l2", f"planted ids {org},{other} in db {[r[0] for r in in_db]}; ctx XA -> {in_a}; "
                   f"ctx XB -> {in_b}; no ctx -> {none}")


def test_r2_analyze_own_sql(fix1) -> None:  # noqa: ANN001
    import psycopg

    with psycopg.connect(fix1.ref_url) as c:
        own = c.execute(
            "SELECT relname, GREATEST(last_analyze, last_autoanalyze), analyze_count, "
            "n_live_tup, (SELECT reloptions FROM pg_class WHERE oid = relid) "
            "FROM pg_stat_user_tables WHERE schemaname='ref' ORDER BY relname"
        ).fetchall()
        nd = c.execute(
            "SELECT n_distinct FROM pg_stats WHERE schemaname='ref' AND "
            "tablename='external_concept_version' AND attname='release_id' AND NOT inherited"
        ).fetchall()
        rel = c.execute("SELECT count(DISTINCT release_id) FROM ref.external_concept_version").fetchone()
    for r in own:
        emit("m1", f"{r[0]} last={r[1]} analyze_count={r[2]} live={r[3]} reloptions={r[4]} t0={fix1.t0}")
    emit("m2", f"n_distinct release_id {nd}; distinct releases with versions {rel}")
