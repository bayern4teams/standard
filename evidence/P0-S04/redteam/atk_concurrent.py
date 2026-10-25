"""RT-concurrent migrate: N processes started behind a barrier-like fan-out on fresh databases.

usage: atk_concurrent.py <container> <port> <procs> <trials> [<repo_root>]
repo_root lets the same script drive a scratch clone with a mutated migrate.py.
"""
import os, subprocess, sys, time
import psycopg

cname, port, procs, trials = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
root = sys.argv[5] if len(sys.argv) > 5 else "/home/user/standard"
admin = f"postgresql://std_admin:rtadmin@127.0.0.1:{port}/postgres"
bad = 0
for t in range(trials):
    suf = f"{os.getpid()}_{t}"
    ref, work = f"rt_ref_{suf}", f"rt_work_{suf}"
    with psycopg.connect(admin, autocommit=True) as c:
        for d in (ref, work):
            c.execute(f'CREATE DATABASE "{d}"')
    for d, exts in ((ref, ("vector", "pg_trgm", "unaccent", "btree_gist")), (work, ("pg_trgm", "btree_gist"))):
        with psycopg.connect(admin.replace("/postgres", f"/{d}"), autocommit=True) as c:
            for e in exts:
                c.execute(f"CREATE EXTENSION {e}")
    env = dict(os.environ,
        STD_ADMIN_URL=admin,
        STD_REF_URL=f"postgresql://std_app:rtapp@127.0.0.1:{port}/{ref}",
        STD_WORK_URL=f"postgresql://std_app:rtapp@127.0.0.1:{port}/{work}",
        STD_REF_READER_PASSWORD="rtreader", PYTHONPATH=f"{root}/src")
    ps = [subprocess.Popen([f"/home/user/standard/.venv/bin/python", "-m", "standard.cli", "db", "migrate"],
          env=env, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for _ in range(procs)]
    outs = [(p.wait(), p.stdout.read().strip().splitlines()[-1:]) for p in ps]
    rows = {}
    for d in (ref, work):
        with psycopg.connect(admin.replace("/postgres", f"/{d}")) as c:
            rows[d] = c.execute("select version, count(*) from public.schema_migrations group by 1").fetchall()
    codes = [o[0] for o in outs]
    ok = all(x == 0 for x in codes) and all(r == [(1, 1)] for r in rows.values())
    bad += not ok
    print(f"trial {t}: exit codes {codes} rows(version,count) ref={rows[ref]} work={rows[work]} -> {'OK' if ok else 'BROKEN'}; sample={outs[0][1]} {outs[-1][1]}")
print(f"RESULT procs={procs} trials={trials} broken={bad}")
