# ruff: noqa: S101, S311  (C5: reason=probe asserts and seeded Random, not shipped; approval=lead task P0-S09 round 2, 2026-11-18; review=2026-12-18)
"""Red-team probes of P0-S09 (round 2): the fix of RT-09-01 (ELF rows refused at load when the
database cannot store them). Not a contract test. Run by path on the server:
`pytest -q -p no:randomly -n 0 evidence/P0-S09/redteam/test_rt2_p0s09.py -s`. Each probe prints
`RT2 <id> ...` lines and asserts the expected outcome; the ROR loader is never loaded here."""

from __future__ import annotations

import csv
import io
import os
import sys
from pathlib import Path
from random import Random
from typing import Any

import psycopg

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"  # as tests/conftest.py (not loaded here)
HERE = Path(__file__).resolve()
TESTS = HERE.parents[3] / "tests"
sys.path[:0] = [str(TESTS), str(TESTS / "contract" / "p0_s09")]

from contract.p0_s07.p0_s07_refdata import (  # noqa: E402
    fresh_stdref,
    load,
    out,
    release_row,
    write_sums_and_manifest,
)
from p0_s09_refdata import (  # noqa: E402
    ELF_FILE,
    ELF_HEADER,
    elf_records,
    gleif_records,
    gleif_relationships,
    write_elf_release,
    write_gleif_release,
)
from support.containers import PgServer, WorkDb, refdb, work_db  # noqa: E402, F401

PENDING_SQL = "SELECT event_id FROM work.outbox_state WHERE applied_at IS NULL ORDER BY event_id"
STAGE_SQL = "SELECT tablename FROM pg_tables WHERE schemaname = 'ref' AND tablename LIKE 'stage%'"
LOCAL = "Entity Legal Form name Local name"
COLUMNS = {
    "elf_code": "ELF Code",
    "country": "Country Code (ISO 3166-1)",
    "lang": "Language Code (ISO 639-1)",
    "translit": "Entity Legal Form name Transliterated name (per ISO 01-140-10)",
    "abbr_local": "Abbreviations Local language",
    "abbr_translit": "Abbreviations transliterated",
}


def say(tag: str, text: str) -> None:
    print(f"RT2 {tag} {text}", flush=True)


def squash(text: str, tail: int = 400) -> str:
    return " ".join(text.split())[-tail:]


def elf_with(data_dir: Path, version: str, column: str, value: str) -> Path:
    rows = elf_records(Random(11), 8)
    rows[2][column] = value
    return write_elf_release(data_dir, version, rows)


def state(work_url: str, ref_url: str, source: str, version: str) -> tuple[Any, ...]:
    row = release_row(ref_url, source, version)
    with psycopg.connect(work_url, autocommit=True) as conn:
        pending = conn.execute(PENDING_SQL).fetchall()
    with psycopg.connect(ref_url, autocommit=True) as conn:
        staging = conn.execute(STAGE_SQL).fetchall()
        forms = conn.execute("SELECT count(*) FROM ref.legal_form").fetchone()
    return (row["status"] if row else None, pending, staging, forms)


def test_rt2_elf_unstorable_values(
    refdb: PgServer,  # noqa: F811
    work_db: WorkDb,  # noqa: F811
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    cases: dict[str, tuple[str, str]] = {
        f"nul_{key}": (col, "ab\x00cd") for key, col in COLUMNS.items()
    }
    cases["nul_local"] = (LOCAL, "Gesellschaft\x00mbH")
    cases["nul_first_char"] = (LOCAL, "\x00")
    for n, (_, (col, value)) in enumerate(cases.items()):
        elf_with(data_dir, f"1.6-bad{n}", col, value)
    # lone surrogate: invalid UTF-8 bytes in the file (a str cannot be written to a UTF-8 file)
    sur = elf_with(data_dir, "1.6-sur", LOCAL, "MARK")
    csv_path = sur / ELF_FILE
    csv_path.write_bytes(csv_path.read_bytes().replace(b"MARK", b"x\xed\xa0\x80y"))
    write_sums_and_manifest(sur, "gleif_elf", "1.6-sur")
    # NUL in two columns that are not stored in ref.legal_form
    elf_with(data_dir, "1.6-unstored", "Reason", "ab\x00cd")
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        work_url = work_db.admin_url()
        for n, (label, _) in enumerate(cases.items()):
            version = f"1.6-bad{n}"
            result = load(env, "gleif_elf", version)
            text = out(result)
            status, pending, staging, forms = state(work_url, ref_url, "gleif_elf", version)
            say(
                f"{label}",
                f"exit={result.returncode} status={status} pending={pending} "
                f"staging={staging} forms={forms}",
            )
            say(f"{label}", f"output: {squash(text)}")
            assert result.returncode != 0, label
            assert status == "rejected", (label, status)
            assert pending == [] and staging == [] and forms == (0,), (label, pending, staging)
            assert "Traceback" not in text and ELF_FILE in text and "Fix:" in text, text[-800:]
        result = load(env, "gleif_elf", "1.6-sur")
        text = out(result)
        say(
            "surrogate",
            f"exit={result.returncode} state={state(work_url, ref_url, 'gleif_elf', '1.6-sur')}",
        )
        say("surrogate", f"output: {squash(text)}")
        assert result.returncode != 0 and "Traceback" not in text
        result = load(env, "gleif_elf", "1.6-unstored")
        say(
            "unstored",
            f"exit={result.returncode} "
            f"state={state(work_url, ref_url, 'gleif_elf', '1.6-unstored')}",
        )
        say("unstored", f"output: {squash(out(result))}")


def test_rt2_elf_hostile_but_storable(
    refdb: PgServer,  # noqa: F811
    work_db: WorkDb,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Round 2 OUTCOME (finding RT2B-07, low): the load is REFUSED — `csv_text_rows` reads with
    the stdlib csv reader at its default 128 KB field limit, so one legitimate >128 KB field
    rejects the whole release (clean `rejected`, no stuck state; the message misleads: "the
    publisher's file is damaged"). The plan names no field bound and real ELF fields are far
    smaller, so this stays low. Round 2 first ran this expecting `active` (storable in the DB):
    measured rejected; the assert now pins the OBSERVED behaviour, not the hoped-for one."""
    data_dir = tmp_path / "data"
    # the probe's OWN file check below needs over the stdlib 128 KB limit; the loader raises
    # exactly that limit and refuses the release (RT2B-07, asserted under)
    csv.field_size_limit(10**9)
    value = "line1\nline2\r\n\"q\" 's' ,; " + "é\U0001f600" * 5 + "x" * 3_000_000
    rows = elf_records(Random(12), 8)
    rows[2][LOCAL] = value
    folder = write_elf_release(data_dir, "1.6-hostile", rows)
    # read bytes: Path.read_text would translate the embedded CRLF (universal newlines)
    reader = csv.reader(io.StringIO((folder / ELF_FILE).read_bytes().decode("utf-8"), newline=""))
    assert next(reader) == ELF_HEADER
    assert [r[ELF_HEADER.index(LOCAL)] for r in reader][2] == value  # the file really holds it
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        result = load(env, "gleif_elf", "1.6-hostile")
        status, pending, staging, forms = state(
            work_db.admin_url(), ref_url, "gleif_elf", "1.6-hostile"
        )
        with psycopg.connect(ref_url, autocommit=True) as conn:
            got = conn.execute(
                "SELECT local_name = %s, length(local_name) FROM ref.legal_form WHERE row_no = 2",
                [value],
            ).fetchone()
        say(
            "hostile",
            f"exit={result.returncode} status={status} forms={forms} "
            f"pending={pending} output={out(result)[-300:]}",
        )
        # RT2B-07 observed: the whole release is rejected by the csv field limit (finding, low)
        assert result.returncode == 1 and status == "rejected", out(result)[-800:]
        assert "field larger than field limit" in out(result)
        assert got is None and pending == [] and forms == (0,)


def test_rt2_gleif_nul_and_reload_of_rejected_version(
    refdb: PgServer,  # noqa: F811
    work_db: WorkDb,  # noqa: F811
    tmp_path: Path,
) -> None:
    """The shared `create_stage` path for a GLEIF record (NUL in a legal name), the staging
    tables afterwards, and a second load of the same rejected version."""
    data_dir = tmp_path / "data"
    rng = Random(13)
    recs = gleif_records(rng, 16)
    recs[0]["legal"] = "ACME\x00 Corp"
    write_gleif_release(data_dir, "2026-02-01 00:00:00", recs, gleif_relationships(rng, recs))
    write_elf_release(data_dir, "1.6-rejected-again", _nul_rows())
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        work_url = work_db.admin_url()
        first = load(env, "gleif", "2026-02-01 00:00:00")
        s1 = state(work_url, ref_url, "gleif", "2026-02-01 00:00:00")
        say("gleif_nul", f"exit={first.returncode} state={s1} output: {squash(out(first))}")
        assert first.returncode != 0 and s1[0] == "rejected"
        assert s1[1] == [] and s1[2] == [] and "Traceback" not in out(first)
        again = load(env, "gleif_elf", "1.6-rejected-again")
        again2 = load(env, "gleif_elf", "1.6-rejected-again")
        s2 = state(work_url, ref_url, "gleif_elf", "1.6-rejected-again")
        say("reload", f"first exit={again.returncode}; second exit={again2.returncode} state={s2}")
        say("reload", f"second output: {squash(out(again2))}")
        assert again.returncode != 0 and again2.returncode != 0
        assert "Traceback" not in out(again2) and s2[1] == [] and s2[2] == []


def _nul_rows() -> list[dict[str, str]]:
    rows = elf_records(Random(14), 8)
    rows[3][LOCAL] = "a\x00b"
    return rows
