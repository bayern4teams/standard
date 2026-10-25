"""Pair-of-databases attacks: --target all with an edited stdwork and a pending stdref; status writes nothing."""
import os, pathlib, shutil, subprocess, sys, tempfile
import psycopg
port = int(sys.argv[1]); REPO = pathlib.Path("/home/user/standard"); STD = str(REPO / ".venv/bin/std")
admin = f"postgresql://std_admin:rtadmin@127.0.0.1:{port}/postgres"
suf = str(os.getpid())
ref, work = f"rt_r2ref_{suf}", f"rt_r2work_{suf}"
with psycopg.connect(admin, autocommit=True) as c:
    for d in (ref, work): c.execute(f'CREATE DATABASE "{d}"')
for d, exts in ((ref, ("vector", "pg_trgm", "unaccent", "btree_gist")), (work, ("pg_trgm", "btree_gist"))):
    with psycopg.connect(admin.replace("/postgres", f"/{d}"), autocommit=True) as c:
        for e in exts: c.execute(f"CREATE EXTENSION {e}")
m = pathlib.Path(tempfile.mkdtemp(prefix="rt-mig-")) / "m"; shutil.copytree(REPO / "src/standard/migrations", m)
def std(*a):
    env = dict(os.environ, STD_ADMIN_URL=admin, STD_REF_URL=f"postgresql://std_app:rtapp@127.0.0.1:{port}/{ref}",
               STD_WORK_URL=f"postgresql://std_app:rtapp@127.0.0.1:{port}/{work}", STD_REF_READER_PASSWORD="x", STD_MIGRATIONS_DIR=str(m))
    r = subprocess.run([STD, "db", *a], env=env, capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip().replace("\n", " | ")
def q(db, sql):
    with psycopg.connect(admin.replace("/postgres", f"/{db}"), autocommit=True) as c: return c.execute(sql).fetchall()
print("status on never-migrated pair:", std("status")); 
print("schema_migrations exists after status (must be none):", q(ref, "select to_regclass('public.schema_migrations')"), q(work, "select to_regclass('public.schema_migrations')"))
print("migrate stdwork only:", std("migrate", "--target", "stdwork"))
(m / "stdwork/0001_core.sql").write_bytes((m / "stdwork/0001_core.sql").read_bytes() + b"-- edited\n")
(m / "stdref/0002_new.sql").write_text("CREATE TABLE ref.rt_new(a int);\n")
print("migrate all, stdwork edited, stdref has pending 0002:", std("migrate"))
print("stdref versions after (partial apply across DBs?):", q(ref, "select version from public.schema_migrations order by 1") if q(ref, "select to_regclass('public.schema_migrations')")[0][0] else "no table")
print("status:", std("status"))
print("hostile target:", std("migrate", "--target", "stdref; DROP TABLE x"))
print("hostile target 2:", std("migrate", "--target", "../.."))
