"""RT-S17-05: does the phase-0 exit gate certify what the plan table says?

Own SQL against the cached refdb volume std-test-refdb-357229ba (reused exactly as the
refdb_loaded fixture does: same pinned image, same init dir mount, same local-socket password
reset; the container is mine and is stopped+removed after, the volume is never touched).
Run from the repository root: flock /tmp/std-heavy-2.lock .venv/bin/python evidence/P0-S17/redteam/probe_sql.py
Raw output: evidence/P0-S17/redteam/raw/live_sql_check.txt
"""
import json
import os
import re
import subprocess
import time
from pathlib import Path

import psycopg

EV = Path("evidence/P0-S17")
NAME = "rt-s17-probe-refdb"
PORT = "55432"
PW = "rt-s17-probe-pw"
IMAGE = "pgvector/pgvector:0.8.7-pg17-trixie@sha256:7a7e9f22015b67edb4bef5c59daeebcd7e74bfa570df6ce60ae01237c8648a84"
subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
subprocess.run(
    ["docker", "run", "-d", "--name", NAME, "-p", f"127.0.0.1:{PORT}:5432",
     "-v", "std-test-refdb-357229ba:/var/lib/postgresql/data",
     "-v", os.path.abspath("docker/refdb/init") + ":/docker-entrypoint-initdb.d:ro",
     "-e", "POSTGRES_USER=std_admin", "-e", f"POSTGRES_PASSWORD={PW}", "-e", "POSTGRES_DB=std",
     "--shm-size", "1g", "--memory", "4g", IMAGE],
    check=True, capture_output=True)
try:
    deadline = time.time() + 600
    while time.time() < deadline:
        rc = subprocess.run(["docker", "exec", NAME, "pg_isready", "-h", "127.0.0.1", "-U", "std_admin"],
                            capture_output=True).returncode
        if rc == 0:
            break
        time.sleep(2)
    else:
        raise SystemExit("refdb not ready")
    # same as _reset_refdb_passwords: local socket trust, password via psql variable
    subprocess.run(
        ["docker", "exec", "-e", f"A={PW}", NAME, "sh", "-c",
         'psql -v ON_ERROR_STOP=1 -q -U std_admin -d postgres -v a="$A" <<\'EOF\'\n'
         "ALTER ROLE std_admin PASSWORD :'a';\nEOF\n"],
        check=True, capture_output=True)
    conn = psycopg.connect(f"postgresql://std_admin:{PW}@127.0.0.1:{PORT}/stdref")
    with conn:
        active = conn.execute(
            "SELECT a.code, r.version, r.sha256, r.counts FROM ref.authority_release r "
            "JOIN ref.authority a ON a.authority_id = r.authority_id "
            "WHERE r.status = 'active' ORDER BY a.code").fetchall()
        types = conn.execute(
            "WITH e AS (SELECT entity_type, count(*) AS n FROM ref.entity GROUP BY entity_type), "
            "nm AS (SELECT entity_type, count(*) AS cur, count(*) FILTER (WHERE trusted) AS trusted "
            "FROM ref.entity_name WHERE valid_to IS NULL GROUP BY entity_type) "
            "SELECT t.code, coalesce(e.n, 0), coalesce(nm.cur, 0), coalesce(nm.trusted, 0), "
            "CASE WHEN t.uses_vectors THEN coalesce(nm.cur, 0) ELSE 0 END "
            "FROM ref.entity_type t LEFT JOIN e ON e.entity_type = t.code "
            "LEFT JOIN nm ON nm.entity_type = t.code ORDER BY t.code").fetchall()
        dbs = conn.execute("SELECT pg_database_size('stdref'), pg_database_size('stdwork')").fetchone()
        top = conn.execute(
            "SELECT n.nspname || '.' || c.relname, pg_total_relation_size(c.oid) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind IN ('r','p','m') "
            "AND n.nspname NOT IN ('pg_catalog','information_schema','pg_toast') "
            "ORDER BY 2 DESC, 1 LIMIT 10").fetchall()
finally:
    subprocess.run(["docker", "stop", NAME], capture_output=True)
    subprocess.run(["docker", "rm", NAME], capture_output=True)

ref_json = json.loads((EV / "refdata.json").read_text())
after = (EV / "sql" / "T01_active_releases.txt").read_text().split("-- rows", 1)[1]
t01sql = {c: (v, s) for c, v, s in (json.loads(m) for m in re.findall(r"^\[.*\]$", after, re.M))}

print("live active rows:", len(active), "| committed T01 sql rows:", len(t01sql))
print("live-vs-t01sql identical (code,version,sha256):", {c: (v, s) for c, v, s, _ in active} == t01sql)
print("authorities in refdata.json missing live:", sorted(set(ref_json["authorities"]) - {a[0] for a in active}))
mism = [c for c, v, s, cnts in active if c in ref_json["authorities"]
        and (ref_json["authorities"][c]["version"], ref_json["authorities"][c]["sha256"], ref_json["authorities"][c]["counts"]) != (v, s, cnts)]
print("authority field mismatches (17 shared):", mism or "none")
print("live nace rows:", [(c, v, cnt) for c, v, _, cnt in active if c.startswith("nace")])
seeded = sum(t[1] for t in types)
print("total entities on volume:", seeded, "->", "seeded" if seeded else "UNSEEDED (load-only)")
if seeded:
    tm = [t[0] for t in types if ref_json["entity_types"].get(t[0]) and (ref_json["entity_types"][t[0]]["entities"], ref_json["entity_types"][t[0]]["current_names"], ref_json["entity_types"][t[0]]["trusted_names"], ref_json["entity_types"][t[0]]["vector_candidate_names"]) != tuple(t[1:])]
    print("entity-type mismatches vs refdata.json:", tm or "none")
print("live sizes stdref/stdwork:", list(dbs), "| refdata.json:", ref_json["database_bytes"])
print("live top10 relations == refdata.json top10:", [(n, b) for n, b in top] == [(t["relation"], t["bytes"]) for t in ref_json["top_relations"]])
