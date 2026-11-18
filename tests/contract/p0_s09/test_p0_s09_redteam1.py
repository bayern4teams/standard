"""P0-S09 red team round 1, RT-09-01: a NUL byte in the ELF (legal form list) file.

PostgreSQL text cannot hold a NUL byte (0x00). A value the database cannot store must be refused
at load/validation time, as `gleif` and `ror` records already are (the release ends `rejected`),
with a one-line error that names the file and the fix (J11). The release must not become
`validated`, the outbox must hold no event, and a later clean load must still succeed. Small
generated releases only (03 §9); no real ROR data.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from random import Random

import psycopg
from contract.p0_s07.p0_s07_refdata import fresh_stdref, load, load_first, out, release_row
from p0_s09_refdata import (
    ELF_FILE,
    elf_records,
    ror_records_generated,
    write_elf_release,
    write_psl_release,
    write_ror_release,
)
from support.containers import PgServer, WorkDb

LOCAL = "Entity Legal Form name Local name"
NUL_NAME = "Gesellschaft\x00mbH"
PENDING_SQL = "SELECT event_id FROM work.outbox_state WHERE applied_at IS NULL ORDER BY event_id"
LEGAL_FORM_COUNT_SQL = "SELECT count(*) FROM ref.legal_form"


def _write_nul_elf(data_dir: Path, rng: Random) -> str:
    """A generated ELF release in which one local name holds a NUL byte; returns its version."""
    version = f"1.6-nul{rng.getrandbits(32):08x}"
    rows = elf_records(rng, 8)
    rows[2][LOCAL] = NUL_NAME
    write_elf_release(data_dir, version, rows)
    write_psl_release(data_dir, datetime.now(UTC).date().isoformat())  # ROR loader reads the PSL
    return version


def test_P0_S09_RT1_T01_elf_with_nul_byte_is_refused_naming_file_and_fix(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    data_dir = tmp_path / "data"
    version = _write_nul_elf(data_dir, rng)
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, _ref_url):
        result = load(env, "gleif_elf", version)
    text = out(result)
    assert result.returncode != 0, (
        f"`std refdata load --source gleif_elf --version {version}` exited 0 for a file with a "
        f"NUL byte in one local name; output:\n{text[-3000:]}"
    )
    named = [ln for ln in text.splitlines() if ELF_FILE in ln and "fix" in ln.lower()]
    assert named, (
        f"no output line names the file {ELF_FILE!r} and a fix (J11: say how to fix the problem); "
        f"output:\n{text[-3000:]}"
    )
    assert "Traceback" not in text and "DataError" not in text, (
        f"the NUL byte was refused by a database error, not at load time; output:\n{text[-3000:]}"
    )


def test_P0_S09_RT1_T02_elf_with_nul_byte_is_not_validated_and_leaves_no_outbox_event(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    data_dir = tmp_path / "data"
    version = _write_nul_elf(data_dir, rng)
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        load(env, "gleif_elf", version)
        row = release_row(ref_url, "gleif_elf", version)
        with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
            pending = conn.execute(PENDING_SQL).fetchall()
        with psycopg.connect(ref_url, autocommit=True) as conn:
            legal_forms = conn.execute(LEGAL_FORM_COUNT_SQL).fetchone()
    assert row is not None, f"no ref.authority_release row for gleif_elf {version} after the load"
    assert row["status"] == "rejected", (
        f"gleif_elf {version} ended with status {row['status']!r}; a release whose file holds a "
        "value PostgreSQL cannot store ends `rejected` (as the gleif and ror loaders do), "
        "never `validated` or `active`"
    )
    assert pending == [], (
        f"work.outbox_state has unapplied events after the refused load: {pending}"
    )
    assert legal_forms == (0,), f"ref.legal_form has rows {legal_forms} of a refused release"


def test_P0_S09_RT1_T03_clean_loads_succeed_after_a_refused_elf_with_nul_byte(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    data_dir = tmp_path / "data"
    nul_version = _write_nul_elf(data_dir, rng)
    ror_version = f"2.14-nul{rng.getrandbits(32):08x}"
    write_ror_release(data_dir, ror_version, ror_records_generated(rng, 9))
    clean_version = f"1.6-clean{rng.getrandbits(32):08x}"
    clean_rows = elf_records(rng, 8)
    write_elf_release(data_dir, clean_version, clean_rows)
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        load(env, "gleif_elf", nul_version)
        load_first(env, ref_url, "ror", ror_version)  # exit 0 and `active`, or the test fails
        elf = load(env, "gleif_elf", clean_version)
        with psycopg.connect(ref_url, autocommit=True) as conn:
            legal_forms = conn.execute(LEGAL_FORM_COUNT_SQL).fetchone()
    assert elf.returncode == 0, (
        f"`std refdata load --source gleif_elf --version {clean_version}` (clean file) exited "
        f"{elf.returncode} after a refused NUL release:\n{out(elf)[-3000:]}"
    )
    assert legal_forms == (len(clean_rows),), (
        f"ref.legal_form has {legal_forms} rows after the clean ELF load; the clean file has "
        f"{len(clean_rows)} data rows"
    )
