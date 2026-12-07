# ruff: noqa: S101  (C5: reason=red-team probes, not shipped tests; approval=lead task P0-S09
# round 2 confirmation, 2026-12-08; review=2027-01-08)
"""Red-team probes of P0-S09, round 2 (confirmation): attack the NEW T90-T95 regions — the
in-process record builders `ror.record/read_json` and `gleif.records/csv_rows/relationships` —
by (a) probing edges T90-T95 do not cover and (b) hand-executing the surviving mutants of
`evidence/P0-S09/mutation.json` (a90d732) from patched copies of the loader sources to see which
"survivors" are real behaviour changes that a one-line test case would kill (mutation-equivalence
hunt). No containers, no mocks (03 §4; same harness class as test_p0_s09_mutants.py). The mutants
are run by exec'ing a patched copy of the loader source into a fresh module — src/ is not edited.

Run: `pytest -q -p no:randomly -n 0 evidence/P0-S09/redteam/test_rt2b_p0s09.py -s`.
Each probe prints `RT2B <id> ...`; the assert encodes the expected outcome.
"""

from __future__ import annotations

import csv
import io
import json
import types
import zipfile
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[3]

OTHER = "Entity.OtherEntityNames.OtherEntityName"
TRANSLIT = "Entity.TransliteratedOtherEntityNames.TransliteratedOtherEntityName"
LEI2_HEADER = [
    "LEI",
    "Entity.LegalName",
    "Entity.LegalName.xmllang",
    f"{OTHER}.10",
    f"{OTHER}.10.xmllang",
    f"{OTHER}.10.type",
    f"{OTHER}.2",
    f"{OTHER}.2.xmllang",
    f"{OTHER}.2.type",
    f"{TRANSLIT}.1",
    f"{TRANSLIT}.1.type",
    "Entity.LegalAddress.Country",
    "Entity.LegalForm.EntityLegalFormCode",
    "Entity.EntityStatus",
    "Registration.RegistrationStatus",
]
RR_HEADER = [
    "Relationship.RelationshipType",
    "Relationship.RelationshipStatus",
    "Relationship.StartNode.NodeID",
    "Relationship.EndNode.NodeID",
]


# ---------------------------------------------------------------- builders (own, plan formats)


def _csv_bytes(header: list[str], rows: list[list[str]]) -> bytes:
    buf = io.StringIO(newline="")
    w = csv.writer(buf, quoting=csv.QUOTE_ALL)
    w.writerow(header)
    w.writerows(rows)
    text = "\r\n".join(buf.getvalue().splitlines()) + "\r\n"
    return text.encode("utf-8")


def _zip_csv(folder: Path, name: str, text: bytes) -> None:
    with zipfile.ZipFile(folder / name, "w") as zf:
        zf.writestr(name.removesuffix(".zip"), text)


def gleif_folder(folder: Path, lei2: bytes, rr: bytes) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    _zip_csv(folder, "2026-11-08-gleif-goldencopy-lei2-golden-copy.csv.zip", lei2)
    _zip_csv(folder, "2026-11-08-gleif-goldencopy-rr-golden-copy.csv.zip", rr)
    return folder


def _row(
    lei: str, legal: str = "", lang: str = "", registration: str = ""
) -> list[str]:
    return [
        lei,
        legal,
        lang,
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "ACTIVE",
        registration,
    ]


def ror_folder(folder: Path, records: list[dict[str, Any]]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(folder / "v2-2026-10-06-ror.zip", "w") as zf:
        zf.writestr("v2-2026-10-06-ror.json", json.dumps(records).encode("utf-8"))
    return folder


def _mutated(name: str, replacements: list[tuple[str, str]]) -> types.ModuleType:
    """A patched copy of `standard.refdata.loaders.<name>` exec'd as a fresh module (the loader
    sources use absolute imports, so its own imports bind to the real package). src/ untouched."""
    path = REPO / "src" / "standard" / "refdata" / "loaders" / f"{name}.py"
    text = path.read_text(encoding="utf-8")
    for old, new in replacements:
        assert old in text, f"{name}: pattern not found: {old!r}"
        text = text.replace(old, new, 1)
    mod = types.ModuleType(f"rt2b_mut_{name}")
    mod.__file__ = str(path)
    exec(compile(text, f"{path} (rt2b mutant copy)", "exec"), mod.__dict__)  # noqa: S102
    return mod


# --------------------------------------------------------------------------- gleif edges


def test_rt2b_01_gleif_guard_only_fires_when_both_name_groups_are_missing(tmp_path: Path) -> None:
    """T95's no-name-columns case removes BOTH name groups, so the survivor
    `x_records__mutmut_92` (`or` -> `and` in `if not others or not translits`) survives: a lei2
    with OtherEntityName columns but NO TransliteratedOtherEntityName columns is a format break
    the real loader refuses, and the mutant parses it green without any transliterated name."""
    from standard.refdata.loaders import LoaderError

    rr_ok = _csv_bytes(RR_HEADER, [])
    values = _row("C1", "N", "en", "ISSUED")
    pairs = [(c, v) for c, v in zip(LEI2_HEADER, values, strict=True) if TRANSLIT not in c]
    header = [c for c, _ in pairs]
    lei2 = _csv_bytes(header, [[v for _, v in pairs]])

    folder = tmp_path / "no-translit-column"
    from standard.refdata.loaders.gleif import parse

    gleif_folder(folder, lei2, rr_ok)
    try:
        list(parse(folder).stream or [])
        msg = "PARSED (no error)"
    except LoaderError as exc:
        msg = str(exc)
    print(f"RT2B-01 orig: {msg[:120]}")
    assert "no OtherEntityName or TransliteratedOtherEntityName columns" in msg

    mod = _mutated(
        "gleif", [("if not others or not translits:", "if not others and not translits:")]
    )
    got = list(mod.parse(folder).stream or [])  # the survivor: no refusal
    print(f"RT2B-01 mutant#92: parsed {len(got)} record(s), names={[n.kind for n in got[0].names]}")
    assert len(got) == 1  # green on a file the real loader refuses -> not mutation-equivalent


def test_rt2b_02_gleif_empty_file_arms_are_uncovered_in_the_gate_selection(
    tmp_path: Path,
) -> None:
    """`the lei2 file is empty` / `the rr file is empty` (gleif.records/x_relationships): no
    T90-T95 node builds a header-less CSV member, so survivors #16/#17/#14/#15 (message
    mutations of exactly these texts) prove the arms unasserted. The arms ARE reachable with a
    0-byte CSV member, so one assert per arm would kill all four."""
    from standard.refdata.loaders import LoaderError
    from standard.refdata.loaders.gleif import parse

    lei2_good = _csv_bytes(LEI2_HEADER, [_row("C1", "N", "en", "ISSUED")])

    folder = tmp_path / "empty-lei2"
    gleif_folder(folder, b"", _csv_bytes(RR_HEADER, []))
    try:
        list(parse(folder).stream or [])
        msg = "PARSED (no error)"
    except LoaderError as exc:
        msg = str(exc)
    print(f"RT2B-02 lei2 empty: {msg}")
    assert msg == "the lei2 file is empty. Fix: run `std refdata fetch` again"

    folder = tmp_path / "empty-rr"
    gleif_folder(folder, lei2_good, b"")
    try:
        list(parse(folder).stream or [])
        msg = "PARSED (no error)"
    except LoaderError as exc:
        msg = str(exc)
    print(f"RT2B-02 rr empty: {msg}")
    assert msg == "the rr file is empty. Fix: run `std refdata fetch` again"


def test_rt2b_03_gleif_csv_row_splitter_survivors_rewrite_embedded_newlines(
    tmp_path: Path,
) -> None:
    """Survivors `x_csv_rows__mutmut_28` (newline="" -> newline=None) and `_31` (newline= dropped)
    are called format-literal variants in progress.md — they are NOT equivalent: `newline=None`
    turns every CRLF inside a QUOTED field into LF, so a stored legal name is no longer
    byte-faithful to the file. T90-T95 never put a newline inside a value, so both survive."""
    from standard.refdata.loaders.gleif import parse

    rr_ok = _csv_bytes(RR_HEADER, [])
    lei2 = _csv_bytes(LEI2_HEADER, [_row("C1", "Line1\r\nLine2", "en", "ISSUED")])
    folder = tmp_path / "crlf-in-name"
    gleif_folder(folder, lei2, rr_ok)

    orig = list(parse(folder).stream or [])
    text_orig = orig[0].names[0].text
    print(f"RT2B-03 orig name: {text_orig!r}")
    assert text_orig == "Line1\r\nLine2"  # byte-faithful: the CRLF inside the quotes is kept

    for label, repl in (
        ("#28", [('encoding="utf-8-sig", newline=""', 'encoding="utf-8-sig", newline=None')]),
        ("#31", [('encoding="utf-8-sig", newline=""', 'encoding="utf-8-sig"')]),
    ):
        mod = _mutated("gleif", repl)
        got = list(mod.parse(folder).stream or [])
        text_mut = got[0].names[0].text
        print(f"RT2B-03 mutant{label} name: {text_mut!r}")
        assert text_mut == "Line1\nLine2"  # the stored value silently differs from the file


# --------------------------------------------------------------------------- ror edges


def test_rt2b_04_ror_record_crashes_on_a_location_without_geonames_details() -> None:
    """Survivors `x_record__mutmut_49/_51` (`.get("geonames_details", {})` -> default `None`) are
    real behaviour changes: T90's locations always carry the key and T91 has no locations, so no
    selected test has a location dict WITHOUT the key — where the original returns the record
    with no country and the mutants raise AttributeError. (Round 1 RT-09-06 probed this input
    through stage.parse_release only; the gate selection never runs it.)"""
    from standard.refdata.loaders.ror import record

    raw = {
        "id": "https://ror.org/0abcd1234",
        "names": [{"value": "N", "types": ["ror_display"], "lang": "en"}],
        "status": "active",
        "locations": [
            {"note": "no geonames_details here"},
            {"geonames_details": {"country_code": "FR"}},
        ],
        "links": [],
        "external_ids": [],
        "relationships": [],
    }
    rec = record(raw)
    print(f"RT2B-04 orig: attributes={dict(rec.attributes)}")
    # plan rule: the FIRST location only, even when it holds no country
    assert "country" not in rec.attributes

    mod = _mutated(
        "ror", [('.get("geonames_details", {})', '.get("geonames_details", None)')]
    )
    try:
        mod.record(raw)
        outcome = "PARSED (no error)"
    except AttributeError as exc:
        outcome = f"AttributeError: {exc}"
    print(f"RT2B-04 mutant#49/#51: {outcome}")
    assert outcome.startswith("AttributeError")


def test_rt2b_05_ror_missing_key_message_loses_the_record_id() -> None:
    """Survivors `x_record__mutmut_4/_5/_6` mutate `raw.get('id')` inside the missing-keys
    message to `raw.get(None/'XXidXX'/'ID')`: T92 deletes one key at a time FROM A RECORD THAT
    STILL HAS its id and asserts only the `lacks the keys [...]` substring, so the mutants print
    `(None)` where the real loader names the record. Message-only (low), but a one-clause assert
    (`raw['id'] in str(exc)`) kills all three — T92 already holds a record WITH an id."""
    from standard.refdata.loaders import LoaderError
    from standard.refdata.loaders.ror import record

    base: dict[str, Any] = {
        "id": "https://ror.org/0abcd1234",
        "names": [{"value": "N", "types": ["label"], "lang": "en"}],
        "status": "active",
        "locations": [],
        "external_ids": [],
        "relationships": [],
    }
    try:
        record({k: v for k, v in base.items() if k != "links"})
        msg = "PARSED (no error)"
    except LoaderError as exc:
        msg = str(exc)
    print(f"RT2B-05 orig: {msg[:120]}")
    assert "https://ror.org/0abcd1234" in msg  # the real message identifies the record

    mod = _mutated("ror", [("raw.get('id')", "raw.get(None)")]
    )
    try:
        mod.record({k: v for k, v in base.items() if k != "links"})
        msg = "PARSED (no error)"
    except LoaderError as exc:
        msg = str(exc)
    print(f"RT2B-05 mutant#4: {msg[:120]}")
    assert "https://ror.org/0abcd1234" not in msg  # the mutant names no record


def test_rt2b_06_ror_status_third_arm_and_lei_preferred() -> None:
    """Edges T90-T95 leave to T06/nowhere: the third status arm (`withdrawn` -> deprecated, T91's
    comment defers it to 'the status check test' = T06, which covers it, so no gap inside the
    selection) and the `lei` attribute when `preferred` is non-empty (T90 pins only wikidata
    preferred-wins and lei preferred-empty; a mutant taking all[0] over a non-empty preferred
    for lei specifically survives the T90-T95 file alone)."""
    from standard.refdata.loaders.ror import record

    base: dict[str, Any] = {
        "id": "https://ror.org/0abcd1234",
        "names": [{"value": "N", "types": ["label"], "lang": "en"}],
        "locations": [],
        "links": [],
        "relationships": [],
    }
    rec = record(dict(base, status="withdrawn", external_ids=[]))
    print(f"RT2B-06 withdrawn -> {rec.status}")
    assert rec.status == "deprecated"

    rec = record(
        dict(
            base,
            status="active",
            external_ids=[{"type": "lei", "all": ["LEI1", "LEI2"], "preferred": "LEI-P"}],
        )
    )
    print(f"RT2B-06 lei preferred non-empty -> {dict(rec.attributes)}")
    # preferred wins over all[0] for lei too, not just wikidata
    assert rec.attributes["lei"] == "LEI-P"
