"""Unit tests for the SKOS-RDF loader of the NACE sources (P0-S07, owner decision 2026-12-03:
the official SKOS RDF is accepted). They drive `refdata.stage.parse_release` on tiny release
folders written in the shape of the two registered files: RDF/XML, one or more
`<rdf:Description rdf:about="...">` per subject, `skos:notation` as the code,
`skos:prefLabel xml:lang` as the label, `skos:broader` as the parent link. Every expectation is
worked out by hand from the file the test writes (AGENTS.md L2); the contract tests T20-T23 run
the same loader on the real releases.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from standard.refdata.loaders import LoaderError
from standard.refdata.stage import LOADER_MODULES, Parsed, parse_release

NS_RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
NS_SKOS = "http://www.w3.org/2004/02/skos/core#"
CONCEPT = NS_SKOS + "Concept"

# The registered file names: a release folder of nace2 holds ESTAT-NACE2.rdf, one of nace21
# holds dist_29_9_2026.rdf (STD_DATA_DIR releases/, 2026-12-03). The loader must read those.
NACE2_FILE = "ESTAT-NACE2.rdf"
NACE21_FILE = "dist_29_9_2026.rdf"


def parse(source: str, folder: Path) -> Parsed:
    """`refdata.stage.parse_release` for the SKOS loader. No loader registered is a failure that
    names what the owner decision 2026-12-03 asked for, not an import error."""
    if source not in LOADER_MODULES:
        pytest.fail(
            f"no loader is registered for {source!r} in refdata.stage.LOADER_MODULES: the "
            "SKOS-RDF loader (owner decision 2026-12-03: official NACE RDF accepted) is missing",
            pytrace=False,
        )
    return parse_release(source, folder)


def rdf_doc(descriptions: list[str]) -> str:
    body = "\n\n".join(descriptions)
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>\n<rdf:RDF xmlns:rdf="{NS_RDF}">\n{body}\n'
        "</rdf:RDF>\n"
    )


def description(about: str, lines: list[str]) -> str:
    props = "".join(f"\t{line}\n" for line in lines)
    return f'<rdf:Description rdf:about="{about}">\n{props}</rdf:Description>'


def concept_lines(notation: str | None, labels: list[tuple[str | None, str]], broader: str | None):
    lines = [f'<rdf:type rdf:resource="{CONCEPT}"/>']
    if notation is not None:
        lines.append(f'<skos:notation xmlns:skos="{NS_SKOS}">{notation}</skos:notation>')
    lines += [
        f'<skos:prefLabel xmlns:skos="{NS_SKOS}"'
        + (f' xml:lang="{lang}"' if lang else "")
        + f">{text}</skos:prefLabel>"
        for lang, text in labels
    ]
    if broader is not None:
        lines.append(f'<skos:broader xmlns:skos="{NS_SKOS}" rdf:resource="{broader}"/>')
    return lines


def put(folder: Path, name: str, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")
    return folder


def loader_error(source: str, folder: Path) -> str:
    try:
        parse(source, folder)
    except LoaderError as exc:
        return str(exc)
    return ""


# --------------------------------------------------------------------------- registration


def test_nace2_and_nace21_have_a_loader_registered() -> None:
    assert "nace2" in LOADER_MODULES, (
        "refdata.stage.LOADER_MODULES has no entry 'nace2': the SKOS-RDF loader of the owner "
        "decision 2026-12-03 is missing"
    )
    assert "nace21" in LOADER_MODULES, (
        "refdata.stage.LOADER_MODULES has no entry 'nace21': the SKOS-RDF loader of the owner "
        "decision 2026-12-03 is missing"
    )


# --------------------------------------------------------------------------- nace2 shape


def nace2_doc() -> str:
    base = "http://data.europa.eu/ux2/nace2/"
    return rdf_doc(
        [
            # a section: notation and labels in one Description, no broader
            description(
                base + "C",
                concept_lines(
                    "C",
                    [("en", "C MANUFACTURING"), ("de", "C VERARBEITENDES GEWERBE")],
                    None,
                ),
            ),  # fmt: skip
            # a division split over TWO Descriptions of the same subject (the real files do this)
            description(
                base + "01",
                concept_lines(None, [("en", "01 Crop and animal production")], base + "C"),
            ),
            description(base + "01", concept_lines("01", [], None)),  # fmt: skip
            # a group and a class, each in one Description; notation form is the dotted code
            description(
                base + "011",
                concept_lines("01.1", [("en", "01.1 Growing of cereals")], base + "01"),
            ),
            description(
                base + "0111",
                concept_lines(
                    "01.11",
                    [("en", "01.11 Growing of cereals (except rice)")],
                    base + "011",
                ),
            ),  # fmt: skip
            # NOT concepts even though they carry a notation: the loader must ignore them
            description(
                base + "A10_2a",
                [
                    '<rdf:type rdf:resource="' + NS_SKOS + 'Collection"/>',
                    f'<skos:notation xmlns:skos="{NS_SKOS}">2a</skos:notation>',
                    f'<skos:prefLabel xmlns:skos="{NS_SKOS}"'
                    ' xml:lang="en">Aggregate</skos:prefLabel>',
                ],
            ),
            description(
                base + "nace2",
                [
                    '<rdf:type rdf:resource="' + NS_SKOS + 'ConceptScheme"/>',
                    f'<skos:notation xmlns:skos="{NS_SKOS}">NACE 2</skos:notation>',
                ],
            ),
        ]
    )


def test_skos_loader_builds_records_from_notation_labels_and_broader(tmp_path: Path) -> None:
    parsed = parse("nace2", put(tmp_path / "nace2", NACE2_FILE, nace2_doc()))
    found = {r.external_id: r for r in parsed.records}
    # external_id is the skos:notation; the non-concept subjects ('2a', 'NACE 2') are not records.
    assert sorted(found) == ["01", "01.1", "01.11", "C"], sorted(found)
    assert {r.authority for r in parsed.records} == {"nace2"}
    assert {r.concept_type for r in parsed.records} == {"nace2_code"}
    assert {code: found[code].parents for code in found} == {
        "C": [],
        "01": ["C"],
        "01.1": ["01"],
        "01.11": ["01.1"],
    }
    # The properties of the two Descriptions of subject '01' are merged into one record.
    names = [(n.text, n.lang) for n in found["01"].names]
    assert ("01 Crop and animal production", "en") in names, names
    # A non-English prefLabel may be kept or dropped; the English one must be there verbatim.
    assert "01.11 Growing of cereals (except rice)" in {
        n.text for n in found["01.11"].names if n.lang == "en"
    }
    assert parsed.crosswalks == []


def test_skos_loader_parses_a_nace21_folder_with_its_authority(tmp_path: Path) -> None:
    base = "http://data.europa.eu/ux2/nace2.1/"
    doc = rdf_doc(
        [
            # 2.1 adds the section V; the URI host part carries the dotted version 'nace2.1'
            description(
                base + "V",
                concept_lines("V", [("en", "V Other service activities")], None),
            ),
            description(
                base + "6210",
                concept_lines("62.10", [("en", "62.10 Programming")], base + "621"),
            ),
            description(
                base + "621",
                concept_lines("62.1", [("en", "62.1 Software development")], base + "62"),
            ),
            description(
                base + "62",
                concept_lines("62", [("en", "62 Computer programming")], base + "V"),
            ),
        ]
    )
    parsed = parse("nace21", put(tmp_path / "nace21", NACE21_FILE, doc))
    found = {r.external_id: r for r in parsed.records}
    assert sorted(found) == ["62", "62.1", "62.10", "V"], sorted(found)
    assert {r.authority for r in parsed.records} == {"nace21"}
    assert {r.concept_type for r in parsed.records} == {"nace21_code"}
    assert {code: found[code].parents for code in found} == {
        "V": [],
        "62": ["V"],
        "62.1": ["62"],
        "62.10": ["62.1"],
    }


# --------------------------------------------------------------------------- failures


def test_skos_loader_fails_on_a_concept_without_notation(tmp_path: Path) -> None:
    base = "http://data.europa.eu/ux2/nace2/"
    doc = rdf_doc(
        [
            description(base + "C", concept_lines("C", [("en", "C MANUFACTURING")], None)),
            description(base + "X", concept_lines(None, [("en", "no code here")], base + "C")),
        ]
    )
    message = loader_error("nace2", put(tmp_path, NACE2_FILE, doc))
    assert message, "a skos:Concept without skos:notation must fail the load"
    assert "notation" in message.lower(), message
    assert "\n" not in message.strip(), f"the error must be one line, it is: {message!r}"
