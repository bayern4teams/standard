"""Unit tests of standard.ops.backup: the pure parts and the folder handling (P3-S09)."""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

from standard.ops import backup

TODAY = date(2026, 11, 18)


def test_retention_keeps_today_and_the_6_days_before_not_the_7th() -> None:
    names = ["20261112-010000", "20261111-010000", "20261118-230000", "20261112-020000"]
    # Nov 11 (7 days back) is dropped; Nov 1 is kept as the first backup of November.
    assert backup.retention(["20261101-010000", *names], TODAY) == {
        "20261101-010000",
        "20261112-010000",
        "20261118-230000",
        "20261112-020000",
    }


def test_retention_first_of_a_month_is_the_earliest_name_not_the_earliest_day_of_the_calendar() -> (
    None
):
    names = ["20260903-150000", "20260903-030000", "20260920-030000"]
    assert backup.retention(names, TODAY) == {"20260903-030000"}


def test_retention_of_nothing_is_nothing() -> None:
    assert backup.retention([], TODAY) == set()


def make_folder(base: Path, name: str, files: dict[str, bytes], listed: bool = True) -> Path:
    folder = base / name
    folder.mkdir(parents=True)
    for file_name, data in files.items():
        (folder / file_name).write_bytes(data)
    if listed:
        (folder / "SHA256SUMS").write_text(
            "".join(f"{backup.sha256_of(folder / n)}  {n}\n" for n in files), encoding="utf-8"
        )
    return folder


def test_sums_and_sha_mismatches(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, "20261118-030000", {"a.dump": b"abc", "MANIFEST.json": b"{}"})
    assert set(backup.sums(folder)) == {"a.dump", "MANIFEST.json"}
    assert backup.sums(folder)["a.dump"] == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"  # SHA-256 of "abc"
    )
    assert backup.sha_mismatches(folder) == []
    (folder / "a.dump").write_bytes(b"abd")
    (folder / "MANIFEST.json").unlink()
    found = backup.sha_mismatches(folder)
    assert len(found) == 2
    assert all("SHA-256 mismatch" in line for line in found)
    assert any("a.dump differs" in line for line in found)
    assert any("MANIFEST.json is missing" in line for line in found)


def test_folders_lists_only_backup_folders_oldest_first(tmp_path: Path) -> None:
    for name in ("20261102-030000", "20261101-030000", "notes", "20261101-0300"):
        (tmp_path / name).mkdir()
    (tmp_path / "20261103-030000").write_text("a file, not a folder", encoding="utf-8")
    assert [f.name for f in backup.folders(tmp_path)] == ["20261101-030000", "20261102-030000"]
    assert backup.folders(tmp_path / "missing") == []


def test_prune_deletes_old_dailies_and_reports_size_and_sha(tmp_path: Path) -> None:
    # C5: reason=since P3-S09 round 2 prune deletes only tool-made folders, identified by their
    # MANIFEST.json, so the folders here hold one (make_folder lists it in SHA256SUMS);
    # approved=owner 2026-11-18: "I approve the fixture edit to
    # tests/unit/test_ops_backup.py::test_prune_deletes_old_dailies_and_reports_size_and_sha: give
    # its backup folders the MANIFEST the prune now needs, and update its expected file list to
    # match."; review=2026-12-18
    keep = ["20260301-030000", "20261117-030000"]
    old = make_folder(tmp_path, "20260302-030000", {"x.dump": b"12345", "MANIFEST.json": b"{}"})
    for name in keep:
        make_folder(tmp_path, name, {"x.dump": b"1", "MANIFEST.json": b"{}"})
    sums_size = (old / "SHA256SUMS").stat().st_size
    deleted = backup.prune(tmp_path, TODAY)
    assert deleted == [
        {
            "folder": "20260302-030000",
            "files": [
                {"name": "MANIFEST.json", "size": 2, "sha256": hashlib.sha256(b"{}").hexdigest()},
                {"name": "SHA256SUMS", "size": sums_size, "sha256": None},
                {"name": "x.dump", "size": 5, "sha256": hashlib.sha256(b"12345").hexdigest()},
            ],
        }
    ]
    assert not old.exists()
    assert [f.name for f in backup.folders(tmp_path)] == keep
