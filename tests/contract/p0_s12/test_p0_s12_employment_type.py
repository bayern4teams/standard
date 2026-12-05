"""P0-S12 tests T11-T12: the employment_type third vocabulary kind (decision-log #291, owner
2026-12-03, Q3: "employment type becomes a separate third axis (full-time/part-time/contract/
temporary/seasonal)"; owner answer to progress.md question 16: "yes add third axis", ids emp_*).

The kind set stays a CLOSED set of exactly {seniority, job_function, employment_type}: T11 shows
a YAML file with emp_* items of kind employment_type passes approve + `std vocab load` and lands
as concepts carrying that kind (a two-kinds-only schema refuses the same file), T12 guards the
close: every other kind string is still refused, named, with nothing loaded (the all-or-nothing
rule of T07/T09). The tests pin the observable surface only — CLI exit code and message,
`ref.external_concept` rows, stored names — not where the set lives in `src/`.

Fixtures and flow as in `test_p0_s12_vocab.py`: a fresh migrated stdref per test
(`p0_s07_refdata.fresh_stdref`), the test's own `work_db`, the owner's approval run under a
pseudo-terminal (`p0_s12_refdata.approve_or_fail`).
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from random import Random
from typing import Any

import yaml
from contract.p0_s07.p0_s07_refdata import fresh_stdref, out
from p0_s12_refdata import (
    VOCAB_AUTHORITY,
    approve_or_fail,
    check_items_loaded,
    concepts_of,
    gen_vocab,
    vocab_load,
    write_vocab,
)
from support.containers import PgServer, WorkDb
from support.gen import rand_name

# #291 owner 2026-12-03 Q3: employment_type third axis. The set is closed: exactly these three,
# no fourth; `emp_*` is the id prefix of the approved five employment-type items.
CLOSED_KINDS = frozenset({"seniority", "job_function", "employment_type"})

# The 7-item fixture file; its header comment is the source of the expected counts per kind.
FIXTURE = Path(__file__).parent / "fixtures" / "three_kind_vocab.yaml"
EXPECTED_COUNTS = {"seniority": 1, "job_function": 1, "employment_type": 5}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _actor(rng: Random) -> str:
    return f"test-owner-{rng.getrandbits(32):08x}"


def _read_three_kind(path: Path) -> list[dict[str, Any]]:
    """The test's own reader of a three-kind YAML file (P0-S12 item format, kinds widened by
    #291 Q3 — `p0_s12_refdata.read_vocab`'s two-kind guard must not see this file)."""
    items = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(items, list) and items, f"{path} is not a non-empty YAML list of items"
    keys = {"id", "kind", "label_en", "definition", "aliases", "maps_to"}
    for item in items:
        assert isinstance(item, dict), f"{path}: item {item!r} is not a mapping"
        assert set(item) == keys, f"{path}: item keys {sorted(item)} != {sorted(keys)} (P0-S12)"
        kind = item["kind"]
        assert kind in CLOSED_KINDS, (
            f"{path}: kind {kind!r} outside the closed set {sorted(CLOSED_KINDS)} (#291 Q3)"
        )
    return items


# --------------------------------------------------------------------------- T11


def test_P0_S12_T11_employment_type_items_load_as_concepts(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    """#291 Q3: the fixture's emp_* items of kind employment_type pass approve +
    `std vocab load`; every item is a concept with its kind, names, and the counts per kind."""
    items = _read_three_kind(FIXTURE)
    emp = [i for i in items if i["kind"] == "employment_type"]
    assert len(emp) == EXPECTED_COUNTS["employment_type"], "fixture lost its third-axis items"
    for item in emp:
        assert str(item["id"]).startswith("emp_"), (
            f"employment_type item id {item['id']!r} lacks the emp_* prefix (#291 slug ids)"
        )
    (tmp_path / "data").mkdir()

    with fresh_stdref(refdb, work_db, tmp_path / "env", tmp_path / "data") as (env, ref_url):
        approve_or_fail(env, work_db, FIXTURE, _sha256(FIXTURE), _actor(rng))
        r = vocab_load(env, FIXTURE)
        assert r.returncode == 0, (
            f"`std vocab load --file {FIXTURE.name}` (kind employment_type, #291 Q3) exited "
            f"{r.returncode}:\n{out(r)[-3000:]}"
        )
        rows = concepts_of(ref_url, VOCAB_AUTHORITY)
        inactive = [(e, k) for e, k, status in rows if status != "active"]
        assert inactive == [], f"non-active std_vocab concepts after the load: {inactive}"
        check_items_loaded(ref_url, items, FIXTURE.name)

    want = sorted((str(i["id"]), str(i["kind"])) for i in items)
    got = sorted((e, k) for e, k, _status in rows)
    assert got == want, (
        f"{FIXTURE.name}: concepts (external_id, kind) differ from the 7 items: missing "
        f"{sorted(set(want) - set(got))}, extra {sorted(set(got) - set(want))}"
    )
    by_kind: dict[str, int] = {}
    for _external_id, kind, _status in rows:
        by_kind[kind] = by_kind.get(kind, 0) + 1
    assert by_kind == EXPECTED_COUNTS, (
        f"concepts per kind {by_kind} != the fixture's {EXPECTED_COUNTS} (#291 Q3 third axis)"
    )


# --------------------------------------------------------------------------- T12


def test_P0_S12_T12_unknown_kind_still_refused(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    """Guard regression for #291 Q3: widening to three kinds does not open the set — every kind
    string outside {seniority, job_function, employment_type} is refused by the load, named in
    the message, and nothing of that file loads (all-or-nothing, as T07/T09)."""
    bad_kinds = ["employment_types", "Employment_type", "employment type"]
    base = gen_vocab(rng, 3)
    files: list[tuple[str, Path, str]] = []
    for n, kind in enumerate(bad_kinds):
        broken = [dict(item) for item in base]
        bad_id = f"bad-{n}-{rng.getrandbits(24):06x}"
        broken.append(
            {
                "id": bad_id,
                "kind": kind,
                "label_en": rand_name(rng),
                "definition": rand_name(rng),
                "aliases": [],
                "maps_to": [],
            }
        )
        path = write_vocab(tmp_path / "vocab" / f"unknown-kind-{n}.yaml", broken)
        files.append((kind, path, bad_id))
    (tmp_path / "data").mkdir()

    with fresh_stdref(refdb, work_db, tmp_path / "env", tmp_path / "data") as (env, ref_url):
        for kind, path, bad_id in files:
            approve_or_fail(env, work_db, path, _sha256(path), _actor(rng))
            r = vocab_load(env, path)
            loaded = concepts_of(ref_url, VOCAB_AUTHORITY)
            assert r.returncode != 0, (
                f"`std vocab load` of a file with the unknown kind {kind!r} exited 0 — the kind "
                f"set must stay closed to {sorted(CLOSED_KINDS)} (#291 Q3):\n{out(r)[-2000:]}"
            )
            assert kind in out(r), (
                f"`std vocab load` of the unknown kind {kind!r} did not name it "
                f"(#224-style message):\n{out(r)[-2000:]}"
            )
            assert bad_id in out(r), (
                f"`std vocab load` of the unknown kind {kind!r} did not name the item "
                f"{bad_id!r}:\n{out(r)[-2000:]}"
            )
            assert loaded == [], (
                f"{len(loaded)} std_vocab concepts loaded from a file with the unknown kind "
                f"{kind!r} (exit {r.returncode})"
            )
