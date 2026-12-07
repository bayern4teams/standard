# RT-P0S12 probe 1: wikidata loader parse() — W3C TSV escapes + QID boundaries (pure, no DB)
# Expected: per the loader's own docstring the TSVs are W3C "SPARQL 1.1 Query Results CSV and TSV
# Formats" §4; §4 allows \\uXXXX and \\UXXXXXXXX escapes in TSV literals. Names must round-trip
# byte-exact (RT-SQLI-02). Malformed item IRI -> excluded and named, never a concept.
import sys
from pathlib import Path

sys.path.insert(0, "/home/bayern/Projects/standard/.venv/lib/python3.14/site-packages")
sys.path.insert(0, "/home/bayern/Projects/standard/src")

from standard.refdata.loaders.wikidata import AUTHORITY, HEADER, parse

FOLDER = Path("/home/bayern/.hermes/cache/scratch/rt12-rel1/releases/wikidata/2026-12-07-rt1")
FOLDER.mkdir(parents=True, exist_ok=True)

PROPS = [
    "P4652", "P4644", "P8283", "P4496", "P3224", "P1796",
    "P2357", "P1278", "P6782", "P1566", "P856", "P249",
]
E = "http://www.wikidata.org/entity/"


def row(qid_iri, ident='"x"', name='"n"@en', lang='"en"', src='"label"'):
    return f"{qid_iri}\t{ident}\t{name}\t{lang}\t{src}"


rows = {
    "P249": [
        # W3C TSV-legal unicode escapes (spec section 4.1): must decode to café / 😀
        row("<" + E + "Q101>", '"T1"', '"caf\\u00e9"@fr'),
        row("<" + E + "Q101>", '"T1"', '"\\U0001F600 emoji"@en'),
        # standard escapes: tab and newline must decode to real control chars
        row("<" + E + "Q102>", '"T2"', '"a\\tb"@en'),
        row("<" + E + "Q102>", '"T2"', '"c\\nd"@en'),
        # escaped quote round-trips
        row("<" + E + "Q103>", '"T3"', '"say \\"hi\\""@en'),
        # undefined escape \\x: what does the loader do?
        row("<" + E + "Q104>", '"T4"', '"a\\xb"@en'),
    ],
    "P1566": [
        # QID boundaries: 10 digits legal, 11 digits malformed
        row("<" + E + "Q9999999999>", '"1"', '"ten digits"@en'),
        row("<" + E + "Q10000000000>", '"2"', '"eleven digits"@en'),
        # case + https + bare forms (wmde pattern is case-insensitive; loader comment says upper)
        row("<" + E + "q105>", '"3"', '"lower case"@en'),
        row("<https://www.wikidata.org/entity/Q106>", '"4"', '"https iri"@en'),
        row("Q107", '"5"', '"bare qid no iri"@en'),
    ],
}
for p in PROPS:
    lines = [HEADER] + rows.get(p, [])
    (FOLDER / f"{p}.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")

parsed = parse(FOLDER)
names = {r.external_id: [(n.text, n.lang, n.kind) for n in r.names] for r in parsed.records}
print("records:", sorted(names))
for qid in sorted(names):
    print(f"  {qid}: {names[qid]!r}")
print("counts:", parsed.counts)
print("rows/expected/excluded:", parsed.rows, parsed.expected, parsed.excluded)

# assertions (spec expectations)
fails = []
cafe = [t for t, l, k in names.get("Q101", []) if l == "fr"]
if cafe != ["café"]:
    fails.append(f"W3C \\uXXXX escape corrupted: {cafe!r} != ['café']")
emoji = [t for t, l, k in names.get("Q101", []) if "emoji" in t]
if emoji != ["\U0001F600 emoji"]:
    fails.append(f"W3C \\UXXXXXXXX escape corrupted: {emoji!r}")
tb = [t for t, l, k in names.get("Q102", []) if "b" in t and l == "en"]
if tb != ["a\tb"]:
    fails.append(f"\\t escape: {tb!r} != ['a\\tb']")
nl = [t for t, l, k in names.get("Q102", []) if "\n" in t or "d" in t]
if nl != ["c\nd"]:
    fails.append(f"\\n escape: {nl!r} != ['c\\nd']")
if "Q9999999999" not in names:
    fails.append("10-digit QID (legal) not loaded")
if "Q10000000000" in names:
    fails.append("11-digit QID (illegal) loaded")
print()
print("PROBE1 RESULT:", "FAIL" if fails else "PASS")
for f in fails:
    print("  -", f)
