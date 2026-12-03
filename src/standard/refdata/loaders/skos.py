"""SKOS-RDF loader for the NACE sources (10-phase-0.md P0-S07; owner decision 2026-12-03,
docs/decision-log.md #287: the official SKOS RDF of NACE Rev. 2 / 2.1 is accepted).

Both releases are RDF/XML in which a concept's properties are spread over several
`<rdf:Description rdf:about=\"...\">` elements of the same subject: the loader groups the
elements by subject, keeps the subjects typed `skos:Concept`, takes `skos:notation` as the
code, every `skos:prefLabel` as a name and resolves each `skos:broader` URI to the target's
notation. Everything else (the Collections, the ConceptScheme, the xkos ConceptAssociations)
is ignored even when it carries a `skos:notation`. The NACE 2 -> NACE 2.1 crosswalk of the
2.1 file is not loaded here: `ref.concept_crosswalk` gets it from the official table when
handoff 02 delivers it (like the CHAINS note in `refdata/seed.py`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from standard.refdata.loaders import LoaderError
from standard.refdata.stage import ConceptRecord, Name, Parsed

RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
SKOS = "{http://www.w3.org/2004/02/skos/core#}"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
CONCEPT = SKOS[1:-1] + "Concept"
# The files are checksum-verified registrations; the parser still reads no entity and no network.
PARSER = etree.XMLParser(resolve_entities=False, no_network=True)

# source -> (registered file name, base URI of its concept URIs). The two releases are the same
# SKOS shape in two vocabulary spaces (STD_DATA_DIR releases/, registered 2026-12-03).
SPEC = {
    "nace2": ("ESTAT-NACE2.rdf", "http://data.europa.eu/ux2/nace2"),
    "nace21": ("dist_29_9_2026.rdf", "http://data.europa.eu/ux2/nace2.1"),
}


@dataclass
class _Subject:
    """What one `rdf:about` states, merged over all of its `rdf:Description` elements."""

    types: set[str] = field(default_factory=set)
    notations: set[str] = field(default_factory=set)
    labels: list[tuple[str, str | None]] = field(default_factory=list)
    broader: list[str] = field(default_factory=list)


def subjects(path: Path) -> dict[str, _Subject]:
    """Every `rdf:Description` with an `rdf:about`, grouped by subject, in file order."""
    try:
        root = etree.parse(str(path), PARSER).getroot()
    except (OSError, etree.XMLSyntaxError) as exc:
        raise LoaderError(
            f"{path.name} cannot be read as XML ({exc}). Fix: register the release again from "
            "the official file"
        ) from exc
    grouped: dict[str, _Subject] = {}
    for element in root:
        if element.tag != RDF + "Description":
            continue
        about = element.get(RDF + "about")
        if about is None:
            continue  # `rdf:nodeID` list nodes of the OrderedCollections (first/rest)
        subject = grouped.setdefault(about, _Subject())
        for prop in element:
            if prop.tag == RDF + "type":
                subject.types.add(prop.get(RDF + "resource") or "")
            elif prop.tag == SKOS + "notation":
                subject.notations.add(prop.text or "")
            elif prop.tag == SKOS + "prefLabel":
                subject.labels.append((prop.text or "", prop.get(XML_LANG)))
            elif prop.tag == SKOS + "broader":
                subject.broader.append(prop.get(RDF + "resource") or "")
    return grouped


def parse_skos(source: str, folder: Path) -> Parsed:
    file, base = SPEC[source]
    grouped = subjects(folder / file)
    concepts = {uri: s for uri, s in grouped.items() if CONCEPT in s.types}
    notation_of: dict[str, str] = {}
    for uri, subject in concepts.items():
        if len(subject.notations) != 1:  # the official files hold exactly one per concept
            raise LoaderError(
                f"{file}: the skos:Concept {uri} has {len(subject.notations)} skos:notation "
                "values, not one. Fix: stop and ask the owner; the official file changed"
            )
        notation_of[uri] = next(iter(subject.notations))
    records: list[ConceptRecord] = []
    for uri, subject in concepts.items():
        notation = notation_of[uri]
        parents: list[str] = []
        for target in dict.fromkeys(subject.broader):
            parent = notation_of.get(target)
            if parent is None:
                raise LoaderError(
                    f"{file}: concept {notation} is skos:broader {target}, no notated concept "
                    f"of {base}/. Fix: stop and ask the owner; the official file changed"
                )
            parents.append(parent)
        records.append(
            ConceptRecord(
                authority=source,
                external_id=notation,
                concept_type=f"{source}_code",
                names=[
                    Name(text=text, lang=lang, kind="nace_title") for text, lang in subject.labels
                ]
                + [Name(text=notation, kind="nace_code")],
                parents=parents,
            )
        )
    return Parsed(
        records=records,
        crosswalks=[],
        rows=len(grouped),
        expected=len(concepts),
        excluded=len(grouped) - len(concepts),
    )


def parse_nace2(folder: Path) -> Parsed:
    return parse_skos("nace2", folder)


def parse_nace21(folder: Path) -> Parsed:
    return parse_skos("nace21", folder)


PARSERS = {"nace2": parse_nace2, "nace21": parse_nace21}
