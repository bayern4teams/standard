"""Shared helpers of the P0-S12 contract tests (10-phase-0.md P0-S12: Wikidata extract and
vocabulary loader).

The staging-flow helpers of P0-S07 are reused, not copied (F5): a fresh migrated stdref per test,
`std refdata load` in a subprocess, the test's own SQL on `ref.*`
(`tests/contract/p0_s07/p0_s07_refdata.py`). This module adds:

- the twelve Wikidata properties of reference-data-setup.md §4.11 and a static reader of the
  committed `.rq` files (`queries/wikidata/`);
- a writer of generated Wikidata releases in the SPARQL 1.1 TSV results format (W3C
  Recommendation "SPARQL 1.1 Query Results CSV and TSV Formats", 2013, §4: one line of `?`-prefixed
  variables, then one line per solution; IRIs in `<...>`, literals in double quotes with an
  optional `@lang`), one `<P>.tsv` per property as in the example of reference-data-setup §4.11;
- a writer and reader of vocabulary YAML files in the item format of P0-S12, and
  `approve_vocab`, which runs the owner-only `std vocab approve` under a pseudo-terminal (02 §4:
  owner-only commands need a TTY and a typed confirmation; P1-S03 T04 uses `pty` the same way).

Nothing here imports `standard.*`. Expected values come from the plan text, the standards and the
generated inputs (L2).
"""

from __future__ import annotations

import json
import os
import re
import select
import subprocess
import time
from datetime import date
from pathlib import Path
from random import Random
from typing import Any

import psycopg
import yaml
from contract.p0_s07.p0_s07_refdata import RECORDS_SQL, active_release, write_sums_and_manifest
from support.cli import REPO, child_env
from support.containers import WorkDb
from support.gen import rand_name

# --------------------------------------------------------------------------- Wikidata

SOURCE = "wikidata"

# 10-phase-0.md P0-S12 and reference-data-setup.md §4.11 ("These property IDs were checked on
# Wikidata"), in the plan's order.
PROPERTIES = (
    "P4652",  # ESCO occupation
    "P4644",  # ESCO skill
    "P8283",  # ISCO-08
    "P4496",  # NACE Rev.2
    "P3224",  # NAICS
    "P1796",  # ISIC Rev.4
    "P2357",  # CIP
    "P1278",  # LEI
    "P6782",  # ROR
    "P1566",  # GeoNames
    "P856",  # website (URL datatype: the value is an IRI)
    "P249",  # ticker
)

QUERIES_DIR = REPO / "queries" / "wikidata"
REFERENCE_SETUP = REPO / "docs" / "reference-data-setup.md"

# 10-phase-0.md P0-S12 T02: the header of every TSV (`?item ?id ?name ?lang`), tab-separated as the
# W3C TSV format writes the variables line.
TSV_HEADER = "?item\t?id\t?name\t?lang"

# 10-phase-0.md P0-S12 T01.
GATE_MESSAGE = "QLever terms unverified"

# The entity IRI prefix of Wikidata items (the `?item` values of the queries).
ENTITY_PREFIX = "http://www.wikidata.org/entity/"

# A well-formed item ID: wmde/WikibaseDataModel `src/Entity/ItemId.php`, `ItemId::PATTERN =
# '/^Q[1-9]\d{0,9}\z/i'` (read 2026-10-28). Generated IDs are upper case, so the test matches the
# canonical upper-case form.
QID = re.compile(r"Q[1-9][0-9]{0,9}")

# 10-phase-0.md P0-S12: the name kinds of a `wikidata_item` (all untrusted, #125; P0-S13 trust
# table: `wikidata_label, wikidata_alias | alias | no`).
WIKIDATA_KINDS = frozenset({"wikidata_label", "wikidata_alias"})

# Languages of the generated names (Wikidata language codes).
LANGS = ("en", "de", "fr", "es", "it", "ru", "ja", "zh", "ar")

_WDT = re.compile(r"(?:\bwdt:|<http://www\.wikidata\.org/prop/direct/)(P[0-9]+)\b")
_SELECT = re.compile(
    r"\bSELECT\s+\?item\s+\?id\s+\?name\s+\(\s*LANG\s*\(\s*\?name\s*\)\s+AS\s+\?lang\s*\)",
    re.IGNORECASE,
)
_LABEL = re.compile(r"\brdfs:label\b|<http://www\.w3\.org/2000/01/rdf-schema#label>")
_ALT = re.compile(r"\bskos:altLabel\b|<http://www\.w3\.org/2004/02/skos/core#altLabel>")


def query_files() -> dict[str, Path]:
    """Property -> its `.rq` file in `queries/wikidata/`, checked statically against P0-S12: one
    file per property, each selecting `?item ?id ?name (LANG(?name) AS ?lang)` over `rdfs:label`
    and `skos:altLabel`. The plan does not name the files, so a file's property is the one direct
    property (`wdt:P…`) its text uses."""
    assert QUERIES_DIR.is_dir(), (
        f"{QUERIES_DIR} does not exist: P0-S12 puts one `.rq` file per property there "
        f"({', '.join(PROPERTIES)})"
    )
    files = sorted(QUERIES_DIR.glob("*.rq"))
    found: dict[str, Path] = {}
    for path in files:
        text = path.read_text(encoding="utf-8")
        props = set(_WDT.findall(text))
        assert len(props) == 1, (
            f"{path.name} uses the direct properties {sorted(props)}, not exactly one of "
            f"{', '.join(PROPERTIES)} (one query per property, P0-S12)"
        )
        prop = props.pop()
        assert prop in PROPERTIES, f"{path.name} queries {prop}, not a property of P0-S12"
        assert prop not in found, f"{prop} is queried by {found[prop].name} and {path.name}"
        assert _SELECT.search(text), (
            f"{path.name} does not select `?item ?id ?name (LANG(?name) AS ?lang)` (P0-S12)"
        )
        assert _LABEL.search(text) and _ALT.search(text), (
            f"{path.name} does not read both rdfs:label and skos:altLabel (P0-S12)"
        )
        found[prop] = path
    missing = [p for p in PROPERTIES if p not in found]
    assert not missing, f"no `.rq` file in {QUERIES_DIR} for {', '.join(missing)}"
    return found


def tsv_name(prop: str) -> str:
    """The release file of one property: `<P>.tsv`, as in reference-data-setup §4.11
    (`… > "$STD_DATA_DIR/releases/wikidata/$(date +%F)/P4652.tsv"`)."""
    return f"{prop}.tsv"


def tsv_data_rows(path: Path) -> tuple[str, int]:
    """(header line, number of solution lines) of a SPARQL TSV result (W3C TSV §4: one line per
    solution; tabs and newlines inside literals are escaped, so a line is a solution)."""
    lines = path.read_text(encoding="utf-8").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    header = lines[0].rstrip("\r") if lines else ""
    return header, sum(1 for ln in lines[1:] if ln.rstrip("\r") != "")


def gen_version(r: Random) -> str:
    """A generated release version: today's date (the Wikidata extract is versioned by the date it
    ran, reference-data-setup §4.11) and a random suffix."""
    return f"{date.today().isoformat()}-t{r.getrandbits(32):08x}"


def _id_value(r: Random, prop: str) -> str:
    """A generated `?id` value of `prop` in TSV form (never copied from real data, 03 §9)."""
    digits = "0123456789"
    alnum = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    if prop in ("P4652", "P4644"):
        h = f"{r.getrandbits(128):032x}"
        text = f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"
    elif prop in ("P8283", "P1796"):
        text = "".join(r.choice(digits) for _ in range(4))
    elif prop == "P4496":
        text = f"{r.randint(1, 99):02d}.{r.randint(0, 99):02d}"
    elif prop == "P3224":
        text = "".join(r.choice(digits) for _ in range(6))
    elif prop == "P2357":
        text = f"{r.randint(1, 60):02d}.{r.randint(0, 9999):04d}"
    elif prop == "P1278":
        text = "".join(r.choice(alnum) for _ in range(20))
    elif prop == "P6782":
        text = "0" + "".join(r.choice("abcdefghjkmnpqrstvwxyz0123456789") for _ in range(6))
        text += f"{r.randint(0, 99):02d}"
    elif prop == "P1566":
        text = str(r.randint(1, 12_000_000))
    elif prop == "P856":
        return f"<https://{r.choice('abcdefghij')}{r.getrandbits(24):06x}.example/>"
    else:  # P249
        text = "".join(r.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(r.randint(1, 5)))
    return f'"{text}"'


def gen_items(r: Random, n: int) -> dict[str, dict[str, Any]]:
    """`n` generated items: QID -> {props: {P: [TSV id values]}, names: [(text, lang)]}. Every item
    is in one or more property files with one or two values each, and has one to three names of
    distinct (text, lang)."""
    items: dict[str, dict[str, Any]] = {}
    while len(items) < n:
        qid = f"Q{r.randint(1, 999_999_999)}"
        if qid in items:
            continue
        props = r.sample(PROPERTIES, r.randint(1, 2))
        names: set[tuple[str, str]] = set()
        n_names = r.randint(1, 3)
        while len(names) < n_names:
            names.add((rand_name(r), r.choice(LANGS)))
        items[qid] = {
            "props": {p: [_id_value(r, p) for _ in range(r.randint(1, 2))] for p in props},
            "names": sorted(names),
        }
    # Every property file holds at least one item, as a real extract does.
    for prop in PROPERTIES:
        if not any(prop in item["props"] for item in items.values()):
            item = items[r.choice(sorted(items))]
            item["props"][prop] = [_id_value(r, prop)]
    return items


def malformed_qid(r: Random) -> str:
    """An item ID that `ItemId::PATTERN` rejects: a leading zero, a letter inside the digits, a
    wrong prefix letter, or more than ten digits."""
    n = r.randint(1, 99_999)
    return r.choice(
        [
            f"Q0{n}",
            f"Q{n}x{r.randint(1, 99)}",
            f"X{n}",
            f"Q{r.randint(10**10, 10**11 - 1)}",
        ]
    )


def tsv_row(qid: str, id_value: str, text: str, lang: str) -> str:
    """One solution line: `?item ?id ?name ?lang` in TSV form (W3C TSV §4.2)."""
    return f'<{ENTITY_PREFIX}{qid}>\t{id_value}\t"{text}"@{lang}\t"{lang}"'


def write_wikidata_release(
    data_dir: Path,
    version: str,
    items: dict[str, dict[str, Any]],
    extra_rows: dict[str, list[str]] | None = None,
) -> Path:
    """A generated Wikidata release: one `<P>.tsv` per property (the join of each item's values
    of P with each of its names), `extra_rows` appended per property, then SHA256SUMS and
    MANIFEST.json in the P0-S06 format."""
    folder = data_dir / "releases" / SOURCE / version
    folder.mkdir(parents=True)
    for prop in PROPERTIES:
        lines = [TSV_HEADER]
        for qid, item in items.items():
            for value in item["props"].get(prop, []):
                lines.extend(tsv_row(qid, value, text, lang) for text, lang in item["names"])
        lines.extend((extra_rows or {}).get(prop, []))
        (folder / tsv_name(prop)).write_text("\n".join(lines) + "\n", encoding="utf-8")
    write_sums_and_manifest(folder, SOURCE, version)
    return folder


def concepts_of(ref_url: str, authority: str) -> list[tuple[str, str, str]]:
    """(external_id, concept_type, status) of every `ref.external_concept` of `authority`."""
    query = (
        "SELECT ec.external_id, ec.concept_type, ec.status::text FROM ref.external_concept ec "
        "JOIN ref.authority a ON a.authority_id = ec.authority_id WHERE a.code = %s "
        "ORDER BY ec.external_id"
    )
    with psycopg.connect(ref_url, autocommit=True) as conn:
        return [(r[0], r[1], r[2]) for r in conn.execute(query, [authority]).fetchall()]


def releases_of(ref_url: str, authority: str) -> list[dict[str, Any]]:
    """Every `ref.authority_release` row of `authority`: release_id, version, status, counts."""
    query = (
        "SELECT r.release_id, r.version, r.status::text, r.counts FROM ref.authority_release r "
        "JOIN ref.authority a ON a.authority_id = r.authority_id WHERE a.code = %s "
        "ORDER BY r.release_id"
    )
    with psycopg.connect(ref_url, autocommit=True) as conn:
        rows = conn.execute(query, [authority]).fetchall()
    return [{"release_id": a, "version": b, "status": c, "counts": d} for a, b, c, d in rows]


def name_triples(content: dict[str, Any]) -> list[tuple[Any, Any, Any]]:
    """(text, lang, kind) of every name of a stored ConceptRecord (P0-S07 `Name`)."""
    assert isinstance(content.get("names"), list), f"ConceptRecord without names: {content}"
    return [(n.get("text"), n.get("lang"), n.get("kind")) for n in content["names"]]


def active_records(ref_url: str, authority: str) -> dict[str, dict[str, Any]]:
    """external_id -> stored ConceptRecord of the active release of `authority` ({} if none)."""
    release_id = active_release(ref_url, authority)
    if release_id is None:
        return {}
    with psycopg.connect(ref_url, autocommit=True) as conn:
        rows = conn.execute(RECORDS_SQL, [authority, release_id]).fetchall()
    found: dict[str, dict[str, Any]] = {}
    for external_id, _type, _status, content in rows:
        assert isinstance(content, dict), f"content of {external_id!r} is not a ConceptRecord"
        found[external_id] = content
    return found


def int_maps(obj: Any, depth: int = 2) -> list[dict[str, Any]]:
    """`obj` and the dicts nested in it up to `depth` levels (where `counts` may keep a mapping)."""
    if not isinstance(obj, dict):
        return []
    found = [obj]
    if depth > 0:
        for value in obj.values():
            found.extend(int_maps(value, depth - 1))
    return found


# --------------------------------------------------------------------------- vocabulary

VOCAB_AUTHORITY = "std_vocab"
# 10-phase-0.md P0-S12 and 90-owner-actions.md §1: the owner-approved list (gate G-VOCAB).
VOCAB_FILE = REPO / "docs" / "vocab" / "seniority-function.yaml"
VOCAB_KINDS = ("seniority", "job_function")
# 10-phase-0.md P0-S12 T05.
APPROVAL_MISSING = "owner approval missing"
# 02 §4: owner-only commands print the confirmation to type, e.g. `approve policy 7`; for
# `std vocab approve` the test types the first `approve vocab <token>` the command prints.
CONFIRM = re.compile(r"approve vocab [^\s`'\"]+")
APPROVE_TIMEOUT_S = 600


def gen_vocab(r: Random, n: int) -> list[dict[str, Any]]:
    """`n` generated items in the P0-S12 YAML item format `{id, kind: seniority|job_function,
    label_en, definition, aliases: [{text, lang}], maps_to: [{authority, external_id}]}`; ids are
    distinct, and no item has the same (text, lang) twice among its label and aliases. `maps_to`
    stays empty: the plan gives no rule for a target concept that is not loaded."""
    items: list[dict[str, Any]] = []
    ids: set[str] = set()
    while len(items) < n:
        kind = r.choice(VOCAB_KINDS)
        item_id = f"{kind}-{r.getrandbits(32):08x}"
        if item_id in ids:
            continue
        ids.add(item_id)
        label = rand_name(r)
        seen = {(label, "en")}
        aliases = []
        for _ in range(r.randint(0, 3)):
            alias = (rand_name(r), r.choice(LANGS))
            if alias not in seen:
                seen.add(alias)
                aliases.append({"text": alias[0], "lang": alias[1]})
        items.append(
            {
                "id": item_id,
                "kind": kind,
                "label_en": label,
                "definition": rand_name(r),
                "aliases": aliases,
                "maps_to": [],
            }
        )
    return items


def write_vocab(path: Path, items: list[dict[str, Any]]) -> Path:
    """The YAML file: a top-level list of items (the plan names the item fields only)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(items, allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8"
    )
    return path


def read_vocab(path: Path) -> list[dict[str, Any]]:
    """The test's own reader of a vocabulary YAML file (`yaml.safe_load`), checked against the
    P0-S12 item format."""
    items = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(items, list) and items, f"{path} is not a non-empty YAML list of items"
    for item in items:
        assert isinstance(item, dict), f"{path}: item {item!r} is not a mapping"
        keys = {"id", "kind", "label_en", "definition", "aliases", "maps_to"}
        assert set(item) == keys, f"{path}: item keys {sorted(item)} != {sorted(keys)} (P0-S12)"
        assert item["kind"] in VOCAB_KINDS, f"{path}: kind {item['kind']!r} (P0-S12)"
    return items


def expected_names(item: dict[str, Any]) -> set[tuple[str, str, str]]:
    """(text, lang, kind) of an item's names: `label_en` as `vocab_label` in English, every alias
    as `vocab_alias` in its language (the P0-S13 trust table kinds of `std_vocab`)."""
    found = {(item["label_en"], "en", "vocab_label")}
    found |= {(a["text"], a["lang"], "vocab_alias") for a in item["aliases"]}
    return found


def vocab_load(env: Path, path: Path) -> subprocess.CompletedProcess[str]:
    from support.cli import run_std

    return run_std(["vocab", "load", "--file", str(path)], env)


def approve_vocab(env: Path, path: Path, actor: str) -> tuple[int, str]:
    """`std vocab approve --file F --actor A --actor-type human` under a pseudo-terminal, typing
    the confirmation the command prints (02 §4). Returns (exit code, everything it printed). The
    command runs in the `.env` folder, as `run_std` runs commands (02 §3.1)."""
    import pty

    master, slave = pty.openpty()
    cmd = ["uv", "run", "--frozen", "--project", str(REPO), "std", "vocab", "approve"]
    cmd += ["--file", str(path), "--actor", actor, "--actor-type", "human"]
    proc = subprocess.Popen(
        cmd,
        cwd=env.parent,
        env=child_env(),
        stdin=slave,
        stdout=slave,
        stderr=slave,
        start_new_session=True,
        close_fds=True,
    )
    os.close(slave)
    buf = b""
    typed = False
    deadline = time.monotonic() + APPROVE_TIMEOUT_S
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], 0.5)
            if ready:
                try:
                    chunk = os.read(master, 65536)
                except OSError:  # EIO: the command exited and closed the terminal
                    chunk = b""
                if not chunk:
                    break
                buf += chunk
                if not typed:
                    m = CONFIRM.search(buf.decode("utf-8", "replace"))
                    if m:
                        os.write(master, (m.group(0) + "\n").encode("utf-8"))
                        typed = True
            elif proc.poll() is not None:
                break
        else:
            proc.kill()
        code = proc.wait(timeout=60)
    finally:
        os.close(master)
    return code, buf.decode("utf-8", "replace")


def approval_events(work_db: WorkDb) -> list[dict[str, Any]]:
    """Every `vocab.approve` event: actor_type and the text of subject_id, evidence and payload."""
    query = (
        "SELECT event_id, actor_type, subject_kind, subject_id, evidence::text, payload::text "
        "FROM work.decision_event WHERE action = 'vocab.approve' ORDER BY event_id"
    )
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        rows = conn.execute(query).fetchall()
    return [
        {"event_id": r[0], "actor_type": r[1], "text": " ".join(str(v) for v in r[2:])}
        for r in rows
    ]


def approve_or_fail(env: Path, work_db: WorkDb, path: Path, sha256: str, actor: str) -> None:
    """Approve `path` as the owner and check with the test's own SQL that one `vocab.approve`
    event with actor type `human` names the file's SHA-256 (P0-S12 T05: the event is "for the same
    file SHA-256")."""
    before = len(approval_events(work_db))
    code, printed = approve_vocab(env, path, actor)
    assert code == 0, (
        f"`std vocab approve --file {path.name} --actor-type human` exited {code} under a "
        f"pseudo-terminal:\n{printed[-3000:]}"
    )
    events = approval_events(work_db)
    new = events[before:]
    assert len(new) == 1, f"{len(new)} new vocab.approve events after one approval: {new}"
    assert new[0]["actor_type"] == "human", f"vocab.approve recorded with {new[0]['actor_type']!r}"
    assert sha256 in new[0]["text"], (
        f"the vocab.approve event does not record the file's SHA-256 {sha256}: "
        f"{new[0]['text'][:2000]}"
    )


def check_items_loaded(ref_url: str, items: list[dict[str, Any]], what: str) -> None:
    """P0-S12 T06: every YAML item exists as a concept of `std_vocab` (external_id = the item's
    `id`) with exactly its names (`expected_names`)."""
    stored = active_records(ref_url, VOCAB_AUTHORITY)
    missing = [i["id"] for i in items if i["id"] not in stored]
    assert not missing, (
        f"{len(missing)} of {len(items)} items of {what} are no concept of the active "
        f"std_vocab release, e.g. {missing[:5]}; stored: {sorted(stored)[:10]}"
    )
    for item in items:
        got = set(name_triples(stored[item["id"]]))
        want = expected_names(item)
        assert got == want, (
            f"{what}: concept {item['id']} names differ: missing "
            f"{json.dumps(sorted(want - got), ensure_ascii=False)}, extra "
            f"{json.dumps(sorted(got - want), ensure_ascii=False)}"
        )
