"""RT-OWN-13 re-check: hostile STD_REF_URL / SRC_* values, `std db status --verbose`, grep for the secret.
Prints only counts and a sha256 prefix of the secret, never the secret."""
import hashlib, os, secrets, string, subprocess, sys
from pathlib import Path
from urllib.parse import quote
CLONE = sys.argv[1]
work = Path(sys.argv[2])
alphabet = string.ascii_letters + string.digits
S = "".join(secrets.choice(alphabet) for _ in range(24))
A, B = S[:12], S[12:]
print("secret sha256 prefix", hashlib.sha256(S.encode()).hexdigest()[:12])
OK = "postgresql://a:@127.0.0.1:1/x"
cases = {
    "ipv6 broken host": f"postgresql://u:{S}@[::1/db",
    "ipv6 ok host closed": f"postgresql://u:{S}@[::1]:1/db",
    "bad port": f"postgresql://u:{S}@127.0.0.1:notaport/db",
    "bad percent": f"postgresql://u:{S}%zz@127.0.0.1:1/db",
    "query password": f"postgresql://u@127.0.0.1:1/db?password={S}&sslmode=bogus",
    "query password bad opt": f"postgresql://u@127.0.0.1:1/db?password={S}&bogus=1",
    "kv password": f"host=127.0.0.1 port=1 password={S} sslmode=bogus",
    "kv password quoted": f"host=127.0.0.1 port=1 password='{S}' sslmode=bogus",
    "kv password with space (unquoted)": f"host=127.0.0.1 port=1 password={A} {B}",
    "kv password quoted with space": f"host=127.0.0.1 port=1 password='{A} {B}' sslmode=bogus",
    "kv quoted escaped quote": f"host=127.0.0.1 port=1 password='{A}\\'{B}' sslmode=bogus",
    "kv upper-case PASSWORD": f"host=127.0.0.1 port=1 PASSWORD={S}",
    "kv sslpassword": f"host=127.0.0.1 port=1 sslpassword={S} sslmode=bogus",
    "uri password with @": f"postgresql://u:{A}@{B}@127.0.0.1:1/db",
    "uri password with /": f"postgresql://u:{A}/{B}@127.0.0.1:1/db",
    "uri password with #": f"postgresql://u:{A}#{B}@127.0.0.1:1/db",
    "uri password with ?": f"postgresql://u:{A}?{B}@127.0.0.1:1/db",
    "uri password with :": f"postgresql://u:{A}:{B}@127.0.0.1:1/db",
    "uri password with space": f"postgresql://u:{A} {B}@127.0.0.1:1/db",
    "uri password pct-encoded": f"postgresql://u:{quote(S, safe='')}@127.0.0.1:1/db?sslmode=bogus",
    "uri fully pct-encoded pw": "postgresql://u:" + "".join(f"%{ord(c):02X}" for c in S) + "@127.0.0.1:1/db?sslmode=bogus",
    "uri multi-host": f"postgresql://u:{S}@127.0.0.1:1,127.0.0.2:x/db",
    "postgres:// scheme": f"postgres://u:{S}@127.0.0.1:1/db?sslmode=bogus",
    "unknown scheme": f"mysql://u:{S}@127.0.0.1:1/db",
    "no scheme user:pw@": f"u:{S}@127.0.0.1:1/db",
    "service file option": f"service={S}",
    "passfile option": f"host=127.0.0.1 port=1 passfile=/nonexistent/{S}",
    "options with secret": f"postgresql://u:@127.0.0.1:1/db?options=-c%20x%3D{S}&sslmode=bogus",
    "application_name secret": f"postgresql://u:{S}@127.0.0.1:1/db?application_name={S}&sslmode=bogus",
}
hits = 0
for name, url in cases.items():
    d = work / f"c{abs(hash(name))}"
    d.mkdir(parents=True, exist_ok=True)
    env = d / ".env"
    env.write_text(f"STD_ADMIN_URL={OK}\nSTD_REF_URL={url}\nSTD_WORK_URL={OK}\n")
    env.chmod(0o600)
    e = {k: v for k, v in os.environ.items() if not k.startswith(("STD_", "SRC_"))}
    r = subprocess.run(["uv", "run", "--frozen", "--project", CLONE, "std", "db", "status", "--verbose"],
                       cwd=d, env=e, capture_output=True, text=True, timeout=120)
    out = r.stdout + r.stderr
    full, ha, hb = out.count(S), out.count(A), out.count(B)
    hits += full
    flag = "LEAK" if full else ("PART" if ha or hb else "ok")
    detail = [l for l in out.splitlines() if l.startswith(("detail", "error", "Traceback"))][:2]
    red = " | ".join(detail).replace(S, "<S>").replace(A, "<A>").replace(B, "<B>")[:170]
    print(f"{flag:4} rc={r.returncode} full={full} halfA={ha} halfB={hb}  {name}: {red}")
print("total full hits", hits)
