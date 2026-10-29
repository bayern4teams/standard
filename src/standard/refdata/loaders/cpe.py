"""CPE loader (10-phase-0.md P0-S11, CPE rules, #125, #213).

One concept `cpe_product` per distinct vendor:product of the NVD CPE dictionary; versions are
dropped. Values are read as NISTIR 7695 §6.2 unbinds them (quoting backslashes removed).
"""

from __future__ import annotations

import json
import tarfile
from pathlib import Path

from standard.refdata.loaders import LoaderError
from standard.refdata.stage import ConceptRecord, Name, Parsed

FILE = "nvdcpe-2.0.tar.gz"
FIELDS = 13  # `cpe`, `2.3`, then 11 attributes
PART, VENDOR, PRODUCT, VERSION = 2, 3, 4, 5
NO_VERSION = ("*", "-")  # ANY and NA: no version token in the title


def split_fs(name: str) -> list[str]:
    """Split a CPE 2.3 formatted string at the colons a backslash does not quote."""
    if "\\" not in name:
        return name.split(":")
    fields, cur, i = [], [], 0
    while i < len(name):
        if name[i] == "\\" and i + 1 < len(name):
            cur.append(name[i : i + 2])
            i += 2
        elif name[i] == ":":
            fields.append("".join(cur))
            cur, i = [], i + 1
        else:
            cur.append(name[i])
            i += 1
    return [*fields, "".join(cur)]


def unquote(value: str) -> str:
    """Remove the quoting backslashes (the character after a backslash is kept as it is)."""
    if "\\" not in value:
        return value
    out, i = [], 0
    while i < len(value):
        if value[i] == "\\" and i + 1 < len(value):
            i += 1
        out.append(value[i])
        i += 1
    return "".join(out)


def quote(value: str) -> str:
    """Quote `\\` and `:` so that `vendor:product` has one reading."""
    return value.replace("\\", "\\\\").replace(":", "\\:")


def derived_title(title: str, version: str) -> str:
    """The title without its version token (the last word, if it is the version)."""
    title = title.strip()
    if version not in NO_VERSION and title.endswith(" " + version):
        title = title[: -len(version) - 1].rstrip()
    return title


class Product:
    """What the names of one vendor:product add up to."""

    def __init__(self) -> None:
        self.titles: dict[tuple[str, str | None], None] = {}  # (text, lang), in order, no repeats
        self.all_deprecated = True


def products(folder: Path) -> tuple[dict[tuple[str, str], Product], int]:
    """The products by (vendor, product), unquoted, and the number of CPE names read."""
    found: dict[tuple[str, str], Product] = {}
    count = 0
    with tarfile.open(folder / FILE, "r:gz") as tar:
        for member in tar:
            if not member.isfile() or (stream := tar.extractfile(member)) is None:
                continue
            items = json.load(stream).get("products")
            if not isinstance(items, list):
                raise LoaderError(
                    f"{member.name} has no `products` list. Fix: stop and ask the owner; the "
                    "feed format changed"
                )
            for item in items:
                cpe = item["cpe"]
                fields = split_fs(cpe["cpeName"])
                if len(fields) != FIELDS or fields[:2] != ["cpe", "2.3"]:
                    raise LoaderError(
                        f"{cpe['cpeName']!r} is not a CPE 2.3 formatted string. Fix: stop and "
                        "ask the owner; the feed format changed"
                    )
                key = (unquote(fields[VENDOR]), unquote(fields[PRODUCT]))
                product = found.setdefault(key, Product())
                product.all_deprecated &= cpe["deprecated"]
                version = unquote(fields[VERSION])
                for t in cpe["titles"]:
                    title = derived_title(t["title"], version)
                    if title:
                        product.titles[(title, t.get("lang"))] = None
                count += 1
    return found, count


def parse(folder: Path) -> Parsed:
    found, count = products(folder)
    records = [
        ConceptRecord(
            authority="cpe",
            external_id=f"{quote(vendor)}:{quote(product)}",
            concept_type="cpe_product",
            status="deprecated" if p.all_deprecated else "active",
            # Names are untrusted (#125): titles come from the feed, the key from `product`.
            names=[Name(text=t, lang=lang, kind="cpe_derived_title") for t, lang in p.titles]
            + [Name(text=product.replace("_", " "), kind="cpe_derived_key")],
            attributes={"vendor": vendor, "product": product},
        )
        for (vendor, product), p in found.items()
    ]
    return Parsed(
        records=records,
        crosswalks=[],
        rows=count,
        expected=len(records),
        excluded=count - len(records),  # a product has many versions: they are dropped
    )


PARSERS = {"cpe": parse}
