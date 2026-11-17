"""Delta releases (40-phase-3.md P3-S02; D23): read a delta folder and apply what it carries to the
active record of a concept. A delta holds only changed records plus deletes, so a field its files
cannot know keeps its old value."""

from __future__ import annotations

import importlib
from pathlib import Path

from standard.refdata import stage
from standard.refdata.loaders import LoaderError
from standard.refdata.stage import ConceptRecord, Delta


def read_delta(source: str, folder: Path) -> Delta:
    """Run the delta parser of `source` (`DELTAS` of its loader module) on a release folder."""
    module = importlib.import_module(f"standard.refdata.loaders.{stage.LOADER_MODULES[source]}")
    parsers = getattr(module, "DELTAS", {})
    if source not in parsers:
        raise LoaderError(
            f"{source} has no delta diff: only gleif and geonames publish deltas (D23). Fix: "
            "drop --delta and load the full release with `std refdata load`"
        )
    try:
        return parsers[source](folder)  # type: ignore[no-any-return]
    except LoaderError:
        raise
    except Exception as exc:  # ponytail: as in stage.parse_release, a bad file is not a crash
        raise stage.bad_files(folder, exc) from exc


def merged(old: ConceptRecord | None, new: ConceptRecord | None, delta: Delta) -> ConceptRecord:
    """The record after the delta: `old` (None for a new concept) updated by the delta record `new`
    (None when only alternate names changed) and by the alternate-name rows of the delta."""
    base = old or new
    if base is None:
        raise ValueError("a delta record needs the old record or the delta record")
    replaced = delta.replace_kinds
    names = (
        list(base.names)
        if old is None or new is None
        else [n for n in old.names if replaced is not None and n.kind not in replaced] + new.names
    )
    gone = set(delta.names_deleted.get(base.external_id, ()))
    names = [n for n in names if n.text not in gone or n.kind in (replaced or ())]
    names += [n for n in delta.names_added.get(base.external_id, ()) if n not in names]
    if new is None or old is None:
        return base.model_copy(update={"names": names})
    return old.model_copy(
        update={
            "names": names,
            "status": new.status,
            "parents": new.parents or old.parents,
            "relations": new.relations or old.relations,
            "attributes": {**old.attributes, **new.attributes},
        }
    )
