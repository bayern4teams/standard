"""P0-S07 contract tests T20-T23: the SKOS-RDF loader on the two official NACE releases
(10-phase-0.md P0-S07, source row 'NACE Rev. 2 / 2.1'; owner decision 2026-12-03,
docs/decision-log.md: the official SKOS RDF is accepted, the loader reads it).

The releases are the registered files of $STD_DATA_DIR (03 §9): nace2 is the EU Vocabularies
`skos_core` distribution `ESTAT-NACE2.rdf`, nace21 is the ShowVoc distribution
`dist_29_9_2026.rdf`. Both are RDF/XML with several `<rdf:Description rdf:about="...">` per
concept, so the test reads its own expectations by grouping every `rdf:Description` by its
`rdf:about` (subject) with stdlib `xml.etree` (L2): a subject typed `skos:Concept` is a concept;
`skos:notation` is the code, `skos:prefLabel xml:lang` the label, `skos:broader` the parent link.
Everything else (Collections, ConceptScheme, xkos ConceptAssociations of the embedded
crosswalks) is not a concept, even when it carries a `skos:notation`.

These tests parse and pin the releases; they build no database (the loaders run through
`refdata.stage.parse_release`, which touches no connection). A missing release fails through
`support.containers.release_dir` with `release <source>/<version> missing` (03 §9), naming the
register command; it is never skipped.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import pytest
from support.containers import release_dir

from standard.refdata.stage import Parsed, parse_release

# The registered versions (STD_DATA_DIR releases/nace2/20261118-0/, releases/nace21/20260929-0/).
VERSIONS = {"nace2": "20261118-0", "nace21": "20260929-0"}
FILE_NAMES = {"nace2": "ESTAT-NACE2.rdf", "nace21": "dist_29_9_2026.rdf"}

# The origin of the ACTUAL file (owner decision 2026-12-03): nace2 comes from the Cellar
# distribution of the EU Vocabularies NACE2 dataset, nace21 from the ShowVoc dataset page.
ORIGIN_URLS = {
    "nace2": (
        "http://publications.europa.eu/resource/distribution/nace2/20261118-0/rdf/skos_core/"
        "ESTAT-NACE2.rdf"
    ),
    "nace21": (
        "https://showvoc.op.europa.eu/#/datasets/ESTAT_Statistical_Classification_of_Economic"
        "_Activities_in_the_European_Community_Rev._2.1._%28NACE_2.1%29/downloads"
    ),
}

RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
SKOS = "{http://www.w3.org/2004/02/skos/core#}"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
CONCEPT = "http://www.w3.org/2004/02/skos/core#Concept"

# What the test measured in the two registered files on 2026-12-03 (xml.etree, subject-grouped).
# nace2: 996 concepts = 21 sections (A-U) + 88 divisions + 272 groups + 615 classes, the NACE
# Rev. 2 structure. nace21: 1047 concepts = 22 sections (A-U plus the new V) + 87 divisions +
# 287 groups + 651 classes.
CONCEPT_COUNTS = {"nace2": 996, "nace21": 1047}
# The notation shapes the official files hold: dotted codes ('01.11', not '0111'); nace2 stays
# in A-U, nace21 adds the section V, so its pattern is A-V. Every concept carries exactly one
# skos:notation and one English skos:prefLabel; the English labels include the code as a prefix
# ('C MANUFACTURING'), which is the file's text, not a loader artifact.
NOTATION_PATTERNS = {
    "nace2": re.compile(r"^[A-U]$|^[0-9]{2}(\.[0-9]+){0,3}$"),
    "nace21": re.compile(r"^[A-V]$|^[0-9]{2}(\.[0-9]+){0,3}$"),
}
# English prefLabels, verbatim from the registered files (pinned facts of the plan row).
EN_LABELS = {
    ("nace2", "01.11"): "01.11 Growing of cereals (except rice), leguminous crops and oil seeds",
    ("nace2", "C"): "C MANUFACTURING",
    ("nace21", "01.11"): "01.11 Growing of cereals, other than rice, "
    "leguminous crops and oil seeds",  # fmt: skip
    ("nace21", "C"): "C MANUFACTURING",
}
# A code the 2.1 file holds and the 2 file does not (the test re-derives the whole set
# difference from both files; these two are the pinned witnesses: the class 62.10 and the new
# section V; nace2 splits 62.10 into 62.01/62.02 and has no section V).
NACE21_ONLY = ("62.10", "V")


def parse(source: str, folder: Path) -> Parsed:
    """`refdata.stage.parse_release` for the SKOS loader. No loader registered is a failure that
    names what the owner decision 2026-12-03 asked for."""
    from standard.refdata.stage import LOADER_MODULES

    if source not in LOADER_MODULES:
        pytest.fail(
            f"no loader is registered for {source!r} in refdata.stage.LOADER_MODULES: the "
            "SKOS-RDF loader (owner decision 2026-12-03: official NACE RDF accepted) is missing",
            pytrace=False,
        )
    return parse_release(source, folder)


@dataclass
class SkosSubject:
    types: set[str] = field(default_factory=set)
    notations: set[str] = field(default_factory=set)
    labels: dict[str | None, set[str]] = field(default_factory=lambda: defaultdict(set))
    broader: set[str] = field(default_factory=set)


@cache
def subjects(path: Path) -> dict[str, SkosSubject]:
    """The test's SKOS reader: every `rdf:Description` grouped by `rdf:about` (the files state a
    concept's properties over several Descriptions of the same subject)."""
    grouped: dict[str, SkosSubject] = {}
    for element in ET.parse(path).getroot():
        about = element.get(RDF + "about")
        if about is None:
            continue  # rdf:nodeID list nodes of the OrderedCollections (first/rest), no subject
        subject = grouped.setdefault(about, SkosSubject())
        for child in element:
            if child.tag == RDF + "type":
                subject.types.add(child.get(RDF + "resource") or "")
            elif child.tag == SKOS + "notation":
                subject.notations.add(child.text or "")
            elif child.tag == SKOS + "prefLabel":
                subject.labels[child.get(XML_LANG)].add(child.text or "")
            elif child.tag == SKOS + "broader":
                subject.broader.add(child.get(RDF + "resource") or "")
    return grouped


def concepts(source: str, folder: Path) -> dict[str, SkosSubject]:
    """The subjects typed skos:Concept of the release, by notation (the test's oracle)."""
    by_notation: dict[str, SkosSubject] = {}
    for uri, subject in subjects(folder / FILE_NAMES[source]).items():
        if CONCEPT not in subject.types:
            continue
        assert len(subject.notations) == 1, (
            f"{source}: concept {uri} has notations {sorted(subject.notations)}"
        )
        (notation,) = subject.notations
        by_notation[notation] = subject
    return by_notation


def en_label(subject: SkosSubject) -> set[str]:
    return subject.labels.get("en", set())


def uri_notations(path: Path) -> dict[str, str]:
    """Concept URI -> its notation, for resolving `skos:broader` links."""
    return {
        uri: next(iter(subject.notations))
        for uri, subject in subjects(path).items()
        if CONCEPT in subject.types and len(subject.notations) == 1
    }


def parent_notations(path: Path, subject: SkosSubject) -> set[str]:
    """The notations the file's `skos:broader` URIs point at."""
    links = uri_notations(path)
    out: set[str] = set()
    for uri in subject.broader:
        assert uri in links, f"broader {uri} is no notated concept of {path.name}"
        out.add(links[uri])
    return out


# ------------------------------------------------------------------ T20 nace2 real release


@pytest.mark.refdata
def test_P0_S07_T20_nace2_release_concepts_labels_and_parents() -> None:
    folder = release_dir("nace2", VERSIONS["nace2"])
    file_concepts = concepts("nace2", folder)
    # The measured count, pinned (996 = 21 + 88 + 272 + 615 of NACE Rev. 2). Every concept of
    # the file carries exactly one notation and one English prefLabel.
    assert len(file_concepts) == CONCEPT_COUNTS["nace2"], len(file_concepts)
    missing_en = [n for n, c in file_concepts.items() if not en_label(c)]
    assert not missing_en, f"nace2 concepts without an en prefLabel: {missing_en[:10]}"
    # The plan's facts, checked against the file before the loader sees them (L2).
    assert en_label(file_concepts["01.11"]) == {EN_LABELS[("nace2", "01.11")]}
    assert en_label(file_concepts["C"]) == {EN_LABELS[("nace2", "C")]}
    nace2_path = folder / FILE_NAMES["nace2"]
    assert parent_notations(nace2_path, file_concepts["01.11"]) == {"01.1"}
    assert parent_notations(nace2_path, file_concepts["C"]) == set()

    parsed = parse("nace2", folder)
    records = {r.external_id: r for r in parsed.records}
    assert len(records) == CONCEPT_COUNTS["nace2"], (
        f"the loader built {len(records)} records, the file holds "
        f"{CONCEPT_COUNTS['nace2']} skos:Concept subjects; missing "
        f"{sorted(set(file_concepts) - set(records))[:10]}, extra "
        f"{sorted(set(records) - set(file_concepts))[:10]}"
    )
    assert all(r.authority == "nace2" and r.concept_type == "nace2_code" for r in parsed.records)
    # Non-concept subjects (the 150 Collections and ConceptScheme entries with their own
    # skos:notations, the 3809 xkos ConceptAssociations) are not records: an aggregate like
    # '2a' or the scheme code 'NACE 2' must not appear.
    assert not {"2a", "44a", "NACE 2"} & set(records), sorted(
        {"2a", "44a", "NACE 2"} & set(records)
    )
    assert records["01.11"].parents == ["01.1"], records["01.11"].parents
    assert records["C"].parents == [], records["C"].parents
    assert EN_LABELS[("nace2", "01.11")] in {
        n.text for n in records["01.11"].names if n.lang == "en"
    }, [n.text for n in records["01.11"].names if n.lang == "en"]
    assert EN_LABELS[("nace2", "C")] in {n.text for n in records["C"].names if n.lang == "en"}, [
        n.text for n in records["C"].names if n.lang == "en"
    ]
    # Every loader parent is the parent the file states (skos:broader resolved to notations).
    for notation, record in records.items():
        expected = parent_notations(nace2_path, file_concepts[notation])
        assert set(record.parents) == expected, (
            f"{notation}: loader parents {record.parents}, file broader {sorted(expected)}"
        )


# ------------------------------------------------------------------ T21 nace21 real release


@pytest.mark.refdata
def test_P0_S07_T21_nace21_release_counts_new_section_and_new_class() -> None:
    folder21 = release_dir("nace21", VERSIONS["nace21"])
    folder2 = release_dir("nace2", VERSIONS["nace2"])
    c21, c2 = concepts("nace21", folder21), concepts("nace2", folder2)
    assert len(c21) == CONCEPT_COUNTS["nace21"], len(c21)
    assert len(c2) == CONCEPT_COUNTS["nace2"], len(c2)
    # The set difference the test derives from the two files itself; the pinned witnesses must be
    # in it (2.1 restructured section 62 and added the section V).
    only21 = set(c21) - set(c2)
    for code in NACE21_ONLY:
        assert code in only21, f"{code!r} is not a nace21-only code of the files"
        assert code not in c2
    assert en_label(c21["01.11"]) == {EN_LABELS[("nace21", "01.11")]}
    nace21_path = folder21 / FILE_NAMES["nace21"]
    assert parent_notations(nace21_path, c21["62.10"]) == {"62.1"}
    assert parent_notations(nace21_path, c21["V"]) == set()

    parsed = parse("nace21", folder21)
    records = {r.external_id: r for r in parsed.records}
    assert len(records) == CONCEPT_COUNTS["nace21"], (
        f"the loader built {len(records)} records, the file holds "
        f"{CONCEPT_COUNTS['nace21']} skos:Concept subjects"
    )
    assert all(r.authority == "nace21" and r.concept_type == "nace21_code" for r in parsed.records)
    assert set(records) == set(c21), (
        f"nace21 codes differ from the file: missing {sorted(set(c21) - set(records))[:10]}, "
        f"extra {sorted(set(records) - set(c21))[:10]}"
    )
    assert set(records) >= {"62.10", "V"}, sorted({"62.10", "V"} - set(records))
    assert records["V"].parents == [], records["V"].parents
    assert EN_LABELS[("nace21", "01.11")] in {
        n.text for n in records["01.11"].names if n.lang == "en"
    }, [n.text for n in records["01.11"].names if n.lang == "en"]


# ------------------------------------------------------------------ T22 notation formats


@pytest.mark.refdata
def test_P0_S07_T22_nace_notation_formats_are_the_dotted_codes() -> None:
    # A file-fact test (it passes before the loader exists): it pins what the plan row's 'Format
    # ... stop and ask' resolved to on 2026-12-03 - dotted codes, no aggregate letters inside
    # A-U except the nace21 section V, nothing else.
    for source, pattern in NOTATION_PATTERNS.items():
        folder = release_dir(source, VERSIONS[source])
        found = concepts(source, folder)
        outside = sorted(n for n in found if not pattern.match(n))
        assert not outside, f"{source}: notations outside {pattern.pattern}: {outside[:20]}"
    # Rev. 2 keeps the letters A-U; Rev. 2.1 holds exactly one concept with the letter V.
    assert "V" not in concepts("nace2", release_dir("nace2", VERSIONS["nace2"]))
    assert "V" in concepts("nace21", release_dir("nace21", VERSIONS["nace21"]))

    # Level counts the notation shape implies (measured): nace2 21/88/272/615, nace21 22/87/287/651.
    def level(notation: str) -> int:
        for depth, pattern in enumerate(
            (r"[A-V]", r"\d\d", r"\d\d\.\d", r"\d\d\.\d\d", r"\d\d\.\d\d\.\d"), start=1
        ):
            if re.fullmatch(pattern, notation):
                return depth
        raise AssertionError(f"notation {notation!r} matches no level")

    def levels(source: str) -> dict[int, int]:
        folder = release_dir(source, VERSIONS[source])
        out: dict[int, int] = defaultdict(int)
        for notation in concepts(source, folder):
            out[level(notation)] += 1
        return dict(out)

    assert levels("nace2") == {1: 21, 2: 88, 3: 272, 4: 615}, levels("nace2")
    assert levels("nace21") == {1: 22, 2: 87, 3: 287, 4: 651}, levels("nace21")


# ------------------------------------------------------------------ T23 manifest origins


@pytest.mark.refdata
def test_P0_S07_T23_nace_manifests_record_their_actual_origin() -> None:
    # The release folder's MANIFEST.json is written by the P0-S06 registry. For a manual source
    # `register-manual` stores `manual:<the source's manual URL>` (refdata/fetch.py), so the URL
    # the manifest names is only right when sources.py names the actual origin of the file. The
    # nace2 file was NOT downloaded from the ShowVoc Rev. 2.1 page it currently records; it came
    # from the Cellar distribution URL of the EU Vocabularies NACE2 dataset (2026-12-03).
    for source in ("nace2", "nace21"):
        folder = release_dir(source, VERSIONS[source])
        manifest = json.loads((folder / "MANIFEST.json").read_text(encoding="utf-8"))
        assert manifest["source"] == source and manifest["version"] == VERSIONS[source]
        (entry,) = manifest["files"]
        assert entry["name"] == FILE_NAMES[source], entry["name"]
        expected = ORIGIN_URLS[source]
        assert entry["url"] in (expected, f"manual:{expected}"), (
            f"{source} MANIFEST.json records url {entry['url']!r}, but the file's actual origin "
            f"is {expected!r}: fix sources.py and register the release again"
        )
