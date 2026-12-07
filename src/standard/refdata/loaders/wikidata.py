"""Wikidata extract loader (10-phase-0.md P0-S12): one SPARQL TSV file per property, in the W3C
"SPARQL 1.1 Query Results CSV and TSV Formats" form (a line of `?` variables, then one line per
solution; IRIs in `<...>`, literals in quotes with an optional `@lang`).

The queries are `queries/wikidata/*.rq`; their results are `<P>.tsv` with the columns
`?item ?id ?name ?lang ?src`. An item is one concept `wikidata_item`; its names are the labels and
aliases (`?src`), its attributes the external IDs found in the files of the properties it has.
"""

from __future__ import annotations

import re
from pathlib import Path

from standard.refdata.loaders import LoaderError
from standard.refdata.stage import MAX_LISTED, ConceptRecord, Name, Parsed

AUTHORITY = "wikidata"
HEADER = "?item\t?id\t?name\t?lang\t?src"
ENTITY_PREFIX = "http://www.wikidata.org/entity/"
# wmde/WikibaseDataModel ItemId::PATTERN is /^Q[1-9]\d{0,9}\z/i; the extract is upper case.
QID = re.compile(r"Q[1-9][0-9]{0,9}")
# The properties of reference-data-setup.md §4.11 and the attribute each ID is stored under (the
# plan's list names 11 attributes for 12 properties: both ESCO properties give `esco_uri`).
ATTRIBUTES = {
    "P4652": "esco_uri",
    "P4644": "esco_uri",
    "P8283": "isco",
    "P4496": "nace2",
    "P3224": "naics",
    "P1796": "isic4",
    "P2357": "cip",
    "P1278": "lei",
    "P6782": "ror",
    "P1566": "geonames_id",
    "P856": "website",
    "P249": "ticker",
}
KINDS = {"label": "wikidata_label", "alias": "wikidata_alias"}
ESCAPES = {"t": "\t", "n": "\n", "r": "\r", "b": "\b", "f": "\f", '"': '"', "'": "'", "\\": "\\"}
LITERAL = re.compile(r'"((?:[^"\\]|\\.)*)"(?:@[A-Za-z0-9-]+|\^\^<[^>]*>)?')
# Turtle's full escape set (W3C TSV §4.1.2 serializes literals "in the format specified by
# Turtle"): one-char escapes plus \uXXXX and \UXXXXXXXX (lower-case u, upper-case U).
_TURTLE_ESCAPE = re.compile(r"\\(u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|.)")


def decode_escapes(text: str) -> str:
    """Decode one Turtle string body (W3C TSV §4.1.2). `\\t` `\\n` `\\r` `\\b` `\\f` `\\"`
    `\\'` `\\\\` and `\\uXXXX` / `\\UXXXXXXXX` decode; anything else keeps its backslash. The plan
    is silent on escapes outside Turtle's set, and a value that is not a character at all (a
    surrogate or a code point above U+10FFFF): silently dropping the backslash corrupts a
    round-trippable byte sequence into different text (red team P0-S12 round 1, F1), so the
    bytes survive verbatim and stay detectable."""

    def one(match: re.Match[str]) -> str:
        escape = match[1]
        if len(escape) == 1:
            return ESCAPES.get(escape, "\\" + escape)
        code_point = int(escape[1:], 16)
        if code_point > 0x10FFFF or 0xD800 <= code_point <= 0xDFFF:
            return "\\" + escape
        return chr(code_point)

    return _TURTLE_ESCAPE.sub(one, text)


def term(raw: str, file: str) -> str:
    """The value of one TSV term: `<iri>` gives the IRI, `"text"@lang` the decoded text
    (`decode_escapes`), anything else (a number, a boolean) itself."""
    if raw.startswith("<") and raw.endswith(">"):
        return raw[1:-1]
    if raw.startswith('"'):
        m = LITERAL.fullmatch(raw)
        if m is None:
            raise LoaderError(
                f"{file} has a literal that is not W3C TSV: {raw[:80]!r}. Fix: stop and ask the "
                "owner; the query result format changed"
            )
        return decode_escapes(m[1])
    return raw


def parse(folder: Path) -> Parsed:
    """ponytail: all items are held in memory (the full extract is millions of items); upgrade
    path: sort the files by item and stream the merge."""
    names: dict[str, set[tuple[str, str | None, str]]] = {}
    attributes: dict[str, dict[str, set[str]]] = {}
    per_property: dict[str, int] = {}
    malformed: dict[str, None] = {}  # "<item> (<file>)", in order of appearance
    for prop, attribute in ATTRIBUTES.items():
        file = f"{prop}.tsv"
        path = folder / file
        if not path.is_file():
            raise LoaderError(
                f"{file} is missing from the release. Fix: run the query of {prop} in "
                "queries/wikidata/ again and store its result there"
            )
        # newline="\n": a line is a solution; other line breaks inside a value are escaped
        with path.open(encoding="utf-8", newline="\n") as lines:
            found = lines.readline().rstrip("\r\n")
            if found != HEADER:
                raise LoaderError(
                    f"{file} has header {found!r}, not {HEADER!r}. Fix: run the query of {prop} "
                    "in queries/wikidata/ again (it must select ?item ?id ?name ?lang ?src)"
                )
            rows = 0
            for line in lines:
                line = line.rstrip("\r\n")
                if not line:
                    continue
                rows += 1
                fields = line.split("\t")
                if len(fields) != 5:
                    raise LoaderError(
                        f"{file} has a row with {len(fields)} fields, not 5: {line[:80]!r}. Fix: "
                        "stop and ask the owner; the query result format changed"
                    )
                item, ident, name, lang, src = (term(f, file) for f in fields)
                qid = item.removeprefix(ENTITY_PREFIX)
                if not item.startswith(ENTITY_PREFIX) or not QID.fullmatch(qid):
                    malformed.setdefault(f"{qid} ({file})")
                    continue
                if src not in KINDS:
                    raise LoaderError(
                        f"{file} has ?src {src!r} for {qid}, not label or alias. Fix: the query "
                        'must bind ?src to "label" or "alias" (queries/wikidata/)'
                    )
                names.setdefault(qid, set()).add((name, lang or None, KINDS[src]))
                attributes.setdefault(qid, {}).setdefault(attribute, set()).add(ident)
            per_property[prop] = rows
    records = [
        ConceptRecord.model_construct(
            authority=AUTHORITY,
            external_id=qid,
            concept_type="wikidata_item",
            status="active",
            replaced_by=None,
            names=[
                Name.model_construct(text=text, lang=lang, kind=kind)
                for text, lang, kind in sorted(names[qid], key=lambda n: (n[2], n[1] or "", n[0]))
            ],
            parents=[],
            relations=[],
            attributes={a: sorted(v) for a, v in sorted(attributes[qid].items())},
            flags=[],
        )
        for qid in sorted(names)
    ]
    # An item is a malformed one by its ID; the count of items is not the count of rows.
    excluded = len({m.rsplit(" (", 1)[0] for m in malformed})
    return Parsed(
        records=records,
        crosswalks=[],
        rows=len(records) + excluded,
        expected=len(records),
        excluded=excluded,
        counts={
            "per_property": per_property,
            # replaces the plain number of `stage.build_counts`: the exclusion names its items
            "excluded": {"count": excluded, "malformed_qid": list(malformed)[:MAX_LISTED]},
        },
    )


PARSERS = {"wikidata": parse}
