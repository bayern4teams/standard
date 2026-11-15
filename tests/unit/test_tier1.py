"""Unit tests of `match/tier1.py` choices that the plan does not fix (P2-S03) and of the translit
backfill of `refdata/seed.py`."""

from __future__ import annotations

import psycopg
import pytest
from support.containers import PgServer

from standard.match.tier1 import org_key
from standard.norm import translit_key
from standard.refdata.seed import backfill_translit_batch


@pytest.mark.parametrize(
    ("value", "forms", "expected"),
    [
        ("Microsoft Corp.", ["Corp"], "microsoft"),  # punctuation does not hide a form
        ("Acme S.A.", ["SA"], "acme"),
        ("Acme, Inc.", ["inc."], "acme"),  # the comma that stood before the form goes too
        ("AG", ["AG"], "ag"),  # only a form: kept
        ("AG Siemens GmbH", ["AG", "GmbH"], "ag siemens"),  # one form goes, the end first
        ("AG Siemens", ["AG", "GmbH"], "siemens"),  # no form at the end: the start
        ("Bayerische Motoren Werke AG", ["AG", "Werke AG"], "bayerische motoren"),  # longest
        ("Siemens", [], "siemens"),
        ("", ["AG"], ""),
    ],
)
def test_org_key_choices(value: str, forms: list[str], expected: str) -> None:
    assert org_key(value, forms) == expected


def test_backfill_gives_every_name_without_a_key_its_translit_key_in_batches(
    refdb: PgServer,
) -> None:
    names = ["Москва", "plain ascii", "Ελλάδα"]
    with psycopg.connect(refdb.admin_url("stdref")) as ref:
        try:
            ref.execute(
                "INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id)"
                " VALUES (-9000001, 'skill', 'active', 1, 0)"
            )
            for name in names:
                ref.execute(
                    "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, "
                    "name_type, source_kind, trusted) VALUES (-9000001, 'skill', %s, %s, 'alias', "
                    "'unit', true)",
                    [name, name.casefold()],
                )
            ref.execute(  # a name that has its key already is left alone
                "UPDATE ref.entity_name SET translit_name = 'kept' WHERE name = 'plain ascii'"
            )
            after, total = 0, 0
            while True:  # size 1: three batches, then an empty one
                after, n = backfill_translit_batch(ref, after, 1)
                if not n:
                    break
                total += n
            rows = dict(
                ref.execute(
                    "SELECT name, translit_name FROM ref.entity_name WHERE entity_id = -9000001"
                ).fetchall()
            )
        finally:
            ref.rollback()
    assert total == 2
    assert rows["Москва"] == translit_key("Москва") == "moskva"
    assert rows["Ελλάδα"] == translit_key("Ελλάδα")
    assert rows["plain ascii"] == "kept"
