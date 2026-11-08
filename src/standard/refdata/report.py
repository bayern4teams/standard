"""`std refdata status --report`: the phase-0 size report (X0.3, 10-phase-0.md P0-S17).

Per authority: the active version, sha256 and counts. Per entity type: entity, current-name,
trusted-name and vector-candidate name counts. The size of `stdref` and `stdwork` and the 10
largest relations of `stdref`. Counts and sizes only: no names or values (B6).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import psycopg

from standard.config import Settings

# Relative to the working directory, as the plan spells it; run from the repository root it lands
# in the committed evidence.
REPORT_PATH = Path("evidence/P0-S17/refdata.json")

AUTHORITY_SQL = (
    "SELECT a.code, r.version, r.sha256, r.counts FROM ref.authority_release r "
    "JOIN ref.authority a ON a.authority_id = r.authority_id WHERE r.status = 'active' "
    "ORDER BY a.code"
)
# A current name has valid_to NULL. A vector candidate is a current name of a type with
# uses_vectors (D32); the other types report 0.
ENTITY_TYPE_SQL = (
    "WITH e AS (SELECT entity_type, count(*) AS n FROM ref.entity GROUP BY entity_type), "
    "nm AS (SELECT entity_type, count(*) AS cur, count(*) FILTER (WHERE trusted) AS trusted "
    "FROM ref.entity_name WHERE valid_to IS NULL GROUP BY entity_type) "
    "SELECT t.code, coalesce(e.n, 0), coalesce(nm.cur, 0), coalesce(nm.trusted, 0), "
    "CASE WHEN t.uses_vectors THEN coalesce(nm.cur, 0) ELSE 0 END "
    "FROM ref.entity_type t LEFT JOIN e ON e.entity_type = t.code "
    "LEFT JOIN nm ON nm.entity_type = t.code ORDER BY t.code"
)
DATABASE_SQL = "SELECT pg_database_size('stdref'), pg_database_size('stdwork')"
# ponytail: relations are the tables, partitioned tables and materialized views of stdref; an
# index counts inside its table's total size. Upgrade: list indexes too if the owner asks.
RELATION_SQL = (
    "SELECT n.nspname || '.' || c.relname, pg_total_relation_size(c.oid) FROM pg_class c "
    "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind IN ('r', 'p', 'm') "
    "AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
    "ORDER BY 2 DESC, 1 LIMIT 10"
)


def build(ref: psycopg.Connection[Any]) -> dict[str, Any]:
    stdref, stdwork = ref.execute(DATABASE_SQL).fetchall()[0]
    return {
        "authorities": {
            code: {"version": version, "sha256": sha256, "counts": counts}
            for code, version, sha256, counts in ref.execute(AUTHORITY_SQL).fetchall()
        },
        "entity_types": {
            code: {
                "entities": entities,
                "current_names": current,
                "trusted_names": trusted,
                "vector_candidate_names": vector,
            }
            for code, entities, current, trusted, vector in ref.execute(ENTITY_TYPE_SQL).fetchall()
        },
        "database_bytes": {"stdref": stdref, "stdwork": stdwork},
        "top_relations": [
            {"relation": name, "bytes": size} for name, size in ref.execute(RELATION_SQL).fetchall()
        ],
    }


def write(settings: Settings) -> Path:
    """Write the report to REPORT_PATH (made if missing) and return the path."""
    with psycopg.connect(settings.std_ref_url.get_secret_value()) as ref:
        report = build(ref)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return REPORT_PATH
