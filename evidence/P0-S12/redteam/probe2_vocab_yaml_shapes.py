# RT-P0S12 probe 2: vocab loader parse() — YAML hostile shapes (pure, no DB)
# Expected: silent data loss is the failure mode to hunt (duplicate mapping keys, falsy
# non-list aliases); closed sets stay closed; malformed items are rejected, never loaded.
import sys
import time
from pathlib import Path

sys.path.insert(0, "/home/bayern/Projects/standard/src")

import yaml

from standard.refdata.loaders import LoaderError
from standard.refdata.loaders.vocab import parse

BASE = Path("/home/bayern/.hermes/cache/scratch/rt12-vocab")


def run(name: str, text: str):
    folder = BASE / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "vocabulary.yaml").write_text(text, encoding="utf-8")
    try:
        p = parse(folder)
        return ("ok", p)
    except LoaderError as e:
        return ("LoaderError", str(e)[:160])
    except Exception as e:  # noqa: BLE001 - the probe wants to see raw failure kinds
        return (type(e).__name__, str(e)[:160])


ITEM = "- id: a\n  kind: seniority\n  label_en: A\n  definition: d\n  aliases: []\n  maps_to: []\n"

# 1. duplicate mapping keys inside one item (two different id: values)
r1 = run(
    "dupkey",
    "- id: lost_id\n  id: kept_id\n  kind: seniority\n  label_en: A\n"
    "  definition: d\n  aliases: []\n  maps_to: []\n",
)
print("1 duplicate id: keys ->", r1)
if r1[0] == "ok":
    print("   ids parsed:", [x.external_id for x in r1[1].records])

# 2. aliases given as a scalar 0 / empty string / null (falsy non-list)
for v in ("0", '""', "null"):
    r = run("falsy" + v, f"- id: a\n  kind: seniority\n  label_en: A\n  definition: d\n"
                         f"  aliases: {v}\n  maps_to: []\n")
    print(f"2 aliases: {v} ->", r[0], "" if r[0] != "ok" else
          f"(names={[n.text for n in r[1].records[0].names]})")

# 3. aliases: a non-empty string / alias entry with extra keys / int lang
r = run("strlist", "- id: a\n  kind: seniority\n  label_en: A\n  definition: d\n"
                   "  aliases: hello\n  maps_to: []\n")
print("3 aliases: hello ->", r)
r = run("extrakey", "- id: a\n  kind: seniority\n  label_en: A\n  definition: d\n"
                   "  aliases: [{text: x, lang: en, note: ignored}]\n  maps_to: []\n")
print("3 alias with extra key ->", r[0])
r = run("intlang", "- id: a\n  kind: seniority\n  label_en: A\n  definition: d\n"
                   "  aliases: [{text: x, lang: 5}]\n  maps_to: []\n")
print("3 alias lang: 5 ->", r)

# 4. numeric id and whitespace-only definition
r = run("numid", "- id: 123\n  kind: seniority\n  label_en: A\n  definition: d\n"
                 "  aliases: []\n  maps_to: []\n")
print("4 id: 123 ->", r)
r = run("wsdef", '- id: a\n  kind: seniority\n  label_en: A\n  definition: "   "\n'
                 "  aliases: []\n  maps_to: []\n")
print("4 blank definition ->", r)

# 5. same id twice (different kinds) - must be rejected naming it
r = run("dupid", ITEM + "- id: a\n  kind: job_function\n  label_en: B\n  definition: e\n"
                      "  aliases: []\n  maps_to: []\n")
print("5 duplicate id ->", r)

# 6. YAML anchor expansion (billion laughs), bounded probe: measure expansion size/time
bomb = ("a: &a ['x','x','x','x','x','x','x','x','x']\n"
        "b: &b [*a,*a,*a,*a,*a,*a,*a,*a,*a]\n"
        "c: &c [*b,*b,*b,*b,*b,*b,*b,*b,*b]\n")
(BASE / "bomb").mkdir(parents=True, exist_ok=True)
(BASE / "bomb" / "vocabulary.yaml").write_text(bomb, encoding="utf-8")
t0 = time.monotonic()
try:
    parse(BASE / "bomb")
    print("6 bomb -> ok?", f"{time.monotonic() - t0:.2f}s")
except LoaderError as e:
    print(f"6 bomb -> LoaderError after {time.monotonic() - t0:.2f}s:", str(e)[:80])
except MemoryError:
    print(f"6 bomb -> MemoryError after {time.monotonic() - t0:.2f}s")

# 7. does the helper reader agree? (duplicate-key item under read_vocab-style check)
print("7 PyYAML duplicate-key behaviour:", yaml.safe_load("- {id: x, id: y}") )
