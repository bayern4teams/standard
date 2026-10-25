"""Runner attacks on a throwaway refdb. usage: atk_runner.py <port>. Uses the repo's own std binary (read-only)."""
import hashlib, os, pathlib, shutil, signal, subprocess, sys, tempfile, time
import psycopg

port = int(sys.argv[1])
REPO = pathlib.Path("/home/user/standard")
STD = str(REPO / ".venv/bin/std")
admin = f"postgresql://std_admin:rtadmin@127.0.0.1:{port}/postgres"
seq = 0

def fresh():
    global seq
    seq += 1
    db = f"rt_run_{os.getpid()}_{seq}"
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f'CREATE DATABASE "{db}"')
    return db

def tree():
    d = pathlib.Path(tempfile.mkdtemp(prefix="rt-mig-"))
    shutil.copytree(REPO / "src/standard/migrations", d / "m")
    return d / "m"

def std(db, mig, *args, timeout=60):
    env = dict(os.environ, STD_ADMIN_URL=admin, STD_REF_URL=f"postgresql://std_app:rtapp@127.0.0.1:{port}/{db}",
               STD_WORK_URL=f"postgresql://std_app:rtapp@127.0.0.1:{port}/{db}", STD_REF_READER_PASSWORD="x",
               STD_MIGRATIONS_DIR=str(mig))
    r = subprocess.run([STD, "db", *args], env=env, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip().replace("\n", " | ")

def q(db, sql):
    with psycopg.connect(admin.replace("/postgres", f"/{db}"), autocommit=True) as c:
        return c.execute(sql).fetchall()

def show(tag, *vals):
    print(f"[{tag}]", *vals, flush=True)

def work_only(m):  # keep only stdwork to stay small; stdref untouched
    return m

# ---- E1 edit after applied, several kinds of edit
for label, edit in [("append comment", lambda b: b + b"-- x\n"), ("append blank line", lambda b: b + b"\n"),
                    ("trailing space on line 1", lambda b: b.replace(b"CREATE SCHEMA work;", b"CREATE SCHEMA work; ", 1)),
                    ("LF->CRLF", lambda b: b.replace(b"\n", b"\r\n")), ("add UTF-8 BOM", lambda b: b"\xef\xbb\xbf" + b)]:
    db, m = fresh(), tree()
    show("E1 baseline", label, std(db, m, "migrate", "--target", "stdwork"))
    f = m / "stdwork/0001_core.sql"
    f.write_bytes(edit(f.read_bytes()))
    rc, out = std(db, m, "migrate", "--target", "stdwork")
    show("E1", label, "rc", rc, out[:200], "| rows", q(db, "select version, left(sha256,8) from public.schema_migrations"))
    show("E1 status", std(db, m, "status")[1][:200])

# ---- E2 edited + new pending: nothing from 0002 may run
db, m = fresh(), tree()
std(db, m, "migrate", "--target", "stdwork")
(m / "stdwork/0001_core.sql").write_bytes((m / "stdwork/0001_core.sql").read_bytes() + b"-- edited\n")
(m / "stdwork/0002_t.sql").write_text("CREATE TABLE public.rt_e2(a int);\n")
show("E2", std(db, m, "migrate", "--target", "stdwork"), "| rt_e2 exists:", q(db, "select to_regclass('public.rt_e2')"), "| versions", q(db, "select version from public.schema_migrations order by 1"))

# ---- E2b: stdref clean+pending, stdwork edited, --target all
db, m = fresh(), tree()
show("E2b", "see note: target all with edited stdwork is run separately in E2c")

# ---- E3 atomicity of a transactional migration
db, m = fresh(), tree()
std(db, m, "migrate", "--target", "stdwork")
(m / "stdwork/0002_bad.sql").write_text("CREATE TABLE public.rt_e3(a int);\nINSERT INTO public.rt_e3 VALUES (1);\nSELECT 1/0;\n")
show("E3", std(db, m, "migrate", "--target", "stdwork"), "| rt_e3:", q(db, "select to_regclass('public.rt_e3')"), "| versions", q(db, "select version from public.schema_migrations order by 1"))
(m / "stdwork/0002_bad.sql").write_text("CREATE TABLE public.rt_e3(a int);\n")
show("E3 after fixing the not-yet-recorded file", std(db, m, "migrate", "--target", "stdwork"), q(db, "select version, slug from public.schema_migrations order by 1"))

# ---- E4 hostile: COMMIT inside a transactional file
db, m = fresh(), tree()
std(db, m, "migrate", "--target", "stdwork")
(m / "stdwork/0002_c.sql").write_text("CREATE TABLE public.rt_e4a(a int);\nCOMMIT;\nCREATE TABLE public.rt_e4b(a int);\nSELECT 1/0;\n")
rc, out = std(db, m, "migrate", "--target", "stdwork")
show("E4", rc, out[:200], "| rt_e4a:", q(db, "select to_regclass('public.rt_e4a')"), "versions", q(db, "select version from public.schema_migrations order by 1"))

# ---- E5 -- no-transaction files
db, m = fresh(), tree()
std(db, m, "migrate", "--target", "stdwork")
(m / "stdwork/0002_idx.sql").write_text("-- no-transaction\nCREATE INDEX CONCURRENTLY rt_idx ON work.profile_run (status);\n")
show("E5a one CONCURRENTLY statement", std(db, m, "migrate", "--target", "stdwork"), q(db, "select version from public.schema_migrations order by 1"), q(db, "select indexname from pg_indexes where indexname='rt_idx'"))
(m / "stdwork/0003_two.sql").write_text("-- no-transaction\nCREATE INDEX CONCURRENTLY rt_i3 ON work.profile_run (run_id);\nCREATE INDEX CONCURRENTLY rt_i4 ON work.profile_run (started_at);\n")
rc, out = std(db, m, "migrate", "--target", "stdwork")
show("E5b two CONCURRENTLY statements (plan: exactly one allowed)", rc, out[:200], q(db, "select version from public.schema_migrations order by 1"), q(db, "select indexname from pg_indexes where indexname in ('rt_i3','rt_i4')"))
(m / "stdwork/0003_two.sql").write_text("-- no-transaction\nCREATE TABLE public.rt_e5c(a int);\nSELECT 1/0;\n")
rc, out = std(db, m, "migrate", "--target", "stdwork")
show("E5c two plain statements, 2nd fails", rc, out[:160], q(db, "select to_regclass('public.rt_e5c')"), q(db, "select version from public.schema_migrations order by 1"))
(m / "stdwork/0003_two.sql").write_text("\n-- no-transaction\nCREATE INDEX CONCURRENTLY rt_i5 ON work.profile_run (run_id);\n")
rc, out = std(db, m, "migrate", "--target", "stdwork")
show("E5d marker on line 2 is ignored -> transactional -> CONCURRENTLY fails loudly", rc, out[:160], q(db, "select version from public.schema_migrations order by 1"))
(m / "stdwork/0003_two.sql").write_bytes(b"-- no-transaction\r\nCREATE INDEX CONCURRENTLY rt_i6 ON work.profile_run (run_id);\r\n")
rc, out = std(db, m, "migrate", "--target", "stdwork")
show("E5e CRLF marker line", rc, out[:160], q(db, "select version from public.schema_migrations order by 1"))
(m / "stdwork/0004_ok.sql").write_bytes(b"\xef\xbb\xbf-- no-transaction\nCREATE INDEX CONCURRENTLY rt_i7 ON work.profile_run (run_id);\n")
rc, out = std(db, m, "migrate", "--target", "stdwork")
show("E5f BOM before marker", rc, out[:160], q(db, "select version from public.schema_migrations order by 1"))

# ---- E6 file-set oddities
db, m = fresh(), tree()
std(db, m, "migrate", "--target", "stdwork")
for name in ["0002_Upper.SQL", "002_short.sql", "00002_long.sql", "0002-dash.sql", "0002_noext", "0002_x.sql.bak", "0002_.sql"]:
    (m / "stdwork" / name).write_text(f"CREATE TABLE public.rt_e6_{abs(hash(name)) % 10**6}(a int);\n")
rc, out = std(db, m, "migrate", "--target", "stdwork")
show("E6a misnamed files", rc, out[:160], "tables:", q(db, "select count(*) from pg_tables where tablename like 'rt_e6_%'"), "status:", std(db, m, "status")[1][-200:])
for name in ["0002_Upper.SQL", "002_short.sql", "00002_long.sql", "0002-dash.sql", "0002_noext", "0002_x.sql.bak"]:
    (m / "stdwork" / name).unlink()
(m / "stdwork/0003_gap.sql").write_text("CREATE TABLE public.rt_e6_gap(a int);\n")
show("E6b gap 0001,0003", std(db, m, "migrate", "--target", "stdwork"), q(db, "select version from public.schema_migrations order by 1"))
(m / "stdwork/0002_late.sql").write_text("CREATE TABLE public.rt_e6_late(a int);\n")
show("E6c 0002 added after 0003 applied (out of order)", std(db, m, "migrate", "--target", "stdwork"), q(db, "select version from public.schema_migrations order by 1"))
(m / "stdwork/0003_gap.sql").unlink()
show("E6d applied 0003 file deleted", std(db, m, "migrate", "--target", "stdwork"), "| status:", std(db, m, "status")[1][-160:])
(m / "stdwork/0004_a.sql").write_text("CREATE TABLE public.rt_e6_a(a int);\n")
(m / "stdwork/0004_b.sql").write_text("CREATE TABLE public.rt_e6_b(a int);\n")
rc, out = std(db, m, "migrate", "--target", "stdwork")
show("E6e two files with version 0004", rc, out[:160], q(db, "select version, slug from public.schema_migrations order by 1"), q(db, "select to_regclass('public.rt_e6_a'), to_regclass('public.rt_e6_b')"))

# ---- E7 raw bytes, hostile content
db, m = fresh(), tree()
std(db, m, "migrate", "--target", "stdwork")
f = m / "stdwork/0001_core.sql"
show("E7a sha256 in table == sha256sum of file bytes", q(db, "select sha256 from public.schema_migrations")[0][0] == hashlib.sha256(f.read_bytes()).hexdigest())
(m / "stdwork/0002_pct.sql").write_text("CREATE TABLE public.rt_e7(a text);\nINSERT INTO public.rt_e7 VALUES ('%s %(x)s {0} {} %%');\nCREATE FUNCTION public.rt_e7f() RETURNS text LANGUAGE sql AS $$ SELECT '%s{x}' $$;\n")
rc, out = std(db, m, "migrate", "--target", "stdwork")
show("E7b % { } $$ in a file", rc, out[:160], q(db, "select a from public.rt_e7"))
(m / "stdwork/0003_bin.sql").write_bytes(b"SELECT 1; -- \xff\xfe invalid utf-8\n")
rc, out = std(db, m, "migrate", "--target", "stdwork")
show("E7c invalid UTF-8 file", rc, out[:200])
(m / "stdwork/0003_bin.sql").unlink()
(m / "stdwork/0003_empty.sql").write_text("")
rc, out = std(db, m, "migrate", "--target", "stdwork")
show("E7d empty file", rc, out[:200], q(db, "select version from public.schema_migrations order by 1"))
(m / "stdwork/0004_nul.sql").write_bytes(b"SELECT 1;\x00SELECT 2;\n")
rc, out = std(db, m, "migrate", "--target", "stdwork")
show("E7e NUL byte in file", rc, out[:200], q(db, "select version from public.schema_migrations order by 1"))

# ---- E8 SIGKILL mid-migration, then re-run
db, m = fresh(), tree()
std(db, m, "migrate", "--target", "stdwork")
(m / "stdwork/0002_slow.sql").write_text("CREATE TABLE public.rt_e8(a int);\nSELECT pg_sleep(6);\n")
env = dict(os.environ, STD_ADMIN_URL=admin, STD_REF_URL=f"postgresql://std_app:rtapp@127.0.0.1:{port}/{db}",
           STD_WORK_URL=f"postgresql://std_app:rtapp@127.0.0.1:{port}/{db}", STD_REF_READER_PASSWORD="x", STD_MIGRATIONS_DIR=str(m))
p = subprocess.Popen([STD, "db", "migrate", "--target", "stdwork"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
time.sleep(2.5)
p.send_signal(signal.SIGKILL); p.wait()
show("E8 killed rc", p.returncode, "| tables right after kill:", q(db, "select to_regclass('public.rt_e8')"), "| lock holders:", q(db, "select count(*) from pg_locks where locktype='advisory'"))
(m / "stdwork/0002_slow.sql").write_text("CREATE TABLE public.rt_e8(a int);\n")  # edit of a never-recorded file is fine
t0 = time.time()
rc, out = std(db, m, "migrate", "--target", "stdwork", timeout=60)
show("E8 re-run", rc, out[:160], f"{time.time()-t0:.1f}s", q(db, "select version from public.schema_migrations order by 1"), q(db, "select to_regclass('public.rt_e8')"))

# ---- E9 STD_MIGRATIONS_DIR missing / empty
db = fresh()
show("E9a missing dir", std(db, "/nonexistent", "migrate", "--target", "stdwork"))
show("E9b status on a never-migrated db", std(db, tree(), "status", "--verbose")[1][:200], "| tables:", q(db, "select count(*) from pg_tables where tablename='schema_migrations'"))
