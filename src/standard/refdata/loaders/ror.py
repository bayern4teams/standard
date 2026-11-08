"""ROR loader (10-phase-0.md P0-S09): the v2 JSON array in the release zip."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

from standard import norm
from standard.refdata.loaders import LoaderError
from standard.refdata.stage import ConceptRecord, Name, Parsed, Rel

AUTHORITY = "ror"
KEYS = ("id", "names", "status", "locations", "links", "external_ids", "relationships")
KINDS = {"ror_display": "ror_display", "label": "ror_label", "alias": "ror_alias",
         "acronym": "ror_acronym"}  # fmt: skip
STATUS = {"active": "active", "inactive": "deprecated", "withdrawn": "deprecated"}


def read_json(folder: Path) -> list[dict[str, Any]]:
    """The array of the one `.json` member without `schema_v1` of the one zip (the v1-schema copy
    is skipped); any other layout stops the load, naming the members (#206).

    ponytail: the whole array is parsed in memory (the release has ~145k records, a few hundred
    MB); upgrade path: a streaming JSON parser."""
    zips = sorted(folder.glob("*.zip"))
    if len(zips) != 1:
        raise LoaderError(
            f"{folder.name} must hold one ROR zip, it has {[p.name for p in zips]}. Fix: run "
            "`std refdata fetch` again"
        )
    with zipfile.ZipFile(zips[0]) as zf:
        members = [i.filename for i in zf.infolist() if not i.is_dir()]
        v2 = [m for m in members if m.endswith(".json") and "schema_v1" not in m]
        if len(v2) != 1:
            raise LoaderError(
                f"{zips[0].name} must hold one v2 JSON member, its members are {members}. Fix: "
                "stop and ask the owner; the file format changed"
            )
        data = json.loads(zf.read(v2[0]).decode("utf-8-sig"))
    if not isinstance(data, list):
        raise LoaderError(
            f"{v2[0]} is a JSON {type(data).__name__}, not an array. Fix: stop and ask the "
            "owner; the file format changed"
        )
    return data


def record(raw: dict[str, Any]) -> ConceptRecord:
    missing = [k for k in KEYS if k not in raw]
    if missing:
        raise LoaderError(
            f"a ROR record ({raw.get('id')}) lacks the keys {missing}. Fix: stop and ask the "
            "owner; the file format changed"
        )
    if raw["status"] not in STATUS or any(t not in KINDS for n in raw["names"] for t in n["types"]):
        raise LoaderError(
            f"ROR record {raw['id']} has status {raw['status']!r} or a name type outside the "
            f"known ones {sorted(KINDS)}. Fix: stop and ask the owner; the file format changed"
        )
    names = [
        Name.model_construct(text=n["value"], lang=n.get("lang"), kind=KINDS[t])
        for n in raw["names"]
        for t in n["types"]
        if n["value"]
    ]
    attributes: dict[str, str | list[str]] = {}
    if raw["locations"]:
        country = raw["locations"][0].get("geonames_details", {}).get("country_code")
        if country:
            attributes["country"] = country
    # ponytail: the first website link only; a record with several has one domain here
    websites = [link["value"] for link in raw["links"] if link["type"] == "website"]
    try:
        domain = norm.registered_domain(websites[0]) if websites else ""
    except norm.PslError as exc:
        raise LoaderError(str(exc)) from exc
    if domain:
        attributes["domain"] = domain
    for ext in raw["external_ids"]:
        if ext["type"] in ("lei", "wikidata") and (
            value := ext.get("preferred") or (ext["all"] or [""])[0]
        ):
            attributes[ext["type"]] = value
    return ConceptRecord.model_construct(
        authority=AUTHORITY,
        external_id=raw["id"],
        concept_type="ror_org",
        status=STATUS[raw["status"]],
        names=names,
        relations=[
            Rel.model_construct(
                type="parent", target_authority=AUTHORITY, target_external_id=r["id"]
            )
            for r in raw["relationships"]
            if r["type"] == "parent"
        ],
        attributes=attributes,
    )


def parse(folder: Path) -> Parsed:
    raw = read_json(folder)
    return Parsed(records=[record(r) for r in raw], crosswalks=[], rows=len(raw), expected=len(raw))


PARSERS = {"ror": parse}
