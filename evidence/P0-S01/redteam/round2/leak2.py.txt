import os, subprocess, sys
from pathlib import Path
CLONE, work = sys.argv[1], Path(sys.argv[2])
A, B = "AAAAhalfOne12", "BBBBhalfTwo34"
OK = "postgresql://a:@127.0.0.1:1/x"
for name, url in {"uri pw with space": f"postgresql://u:{A} {B}@127.0.0.1:1/db",
                  "uri pw with @": f"postgresql://u:{A}@{B}@127.0.0.1:1/db",
                  "kv pw with space": f"host=127.0.0.1 port=1 password={A} {B}"}.items():
    d = work / name.replace(" ", "_"); d.mkdir(parents=True, exist_ok=True)
    (d / ".env").write_text(f"STD_ADMIN_URL={OK}\nSTD_REF_URL={url}\nSTD_WORK_URL={OK}\n"); (d / ".env").chmod(0o600)
    e = {k: v for k, v in os.environ.items() if not k.startswith(("STD_", "SRC_"))}
    r = subprocess.run(["uv", "run", "--frozen", "--project", CLONE, "std", "db", "status", "--verbose"], cwd=d, env=e, capture_output=True, text=True)
    print(name, "->", [l for l in r.stderr.splitlines() if l.startswith("detail")])
