"""Unit tests of standard.refdata.fetch against the real servers of reference-data-setup §4.

Like the contract tests T02-T06 they use the real network (no fake server, 00-README Forbidden).
They use the small files: the Public Suffix List (about 340 kB) and the HEAD answers of a few
others. Expected values are measured by the test itself, from a plain download of the same file,
or come from the format the plan states (L2).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import httpx
import pytest

PSL = "https://publicsuffix.org/list/public_suffix_list.dat"


def plain_get(url: str) -> bytes:
    response = httpx.get(url, headers={"Accept-Encoding": "identity"}, timeout=60)
    response.raise_for_status()
    return response.content


def log_lines(text: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in text.splitlines() if line.startswith("{")]


def write_manifest(data_dir: Path, code: str, version: str, files: list[dict[str, object]]) -> None:
    folder = data_dir / "releases" / code / version
    folder.mkdir(parents=True)
    manifest = {"retrieved_at": "2026-01-01T00:00:00+00:00", "files": files}
    (folder / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_new_client_follows_redirects_and_asks_for_the_stored_bytes() -> None:
    from standard.refdata.fetch import new_client

    with new_client() as client:
        assert client.follow_redirects
        assert client.headers["Accept-Encoding"] == "identity"
        assert client.headers["User-Agent"].startswith("standard-refdata/")
        assert client.timeout == httpx.Timeout(60.0)


def test_head_size_reads_content_length_and_gives_none_for_an_error() -> None:
    from standard.refdata.fetch import head_size, new_client

    expected = len(plain_get(PSL))
    with new_client() as client:
        assert head_size(client, PSL) == expected
        assert head_size(client, "https://publicsuffix.org/list/no-such-file.dat") is None


def test_download_writes_the_file_and_its_manifest_entry(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from standard.refdata.fetch import download, new_client

    expected = plain_get(PSL)
    dest = tmp_path / "psl.dat"

    with new_client() as client:
        entry = download(client, PSL, dest)

    assert dest.read_bytes() == expected
    assert not (tmp_path / "psl.dat.part").exists()
    assert entry["name"] == "psl.dat"
    assert entry["url"] == PSL
    assert entry["bytes"] == len(expected)
    assert entry["sha256"] == hashlib.sha256(expected).hexdigest()
    assert entry["etag"].startswith('"')  # the PSL server sends an ETag and a Last-Modified
    assert entry["last_modified"].endswith("GMT")
    rows = log_lines(capsys.readouterr().err)
    assert [(r["method"], r["url"], r["status"]) for r in rows] == [("GET", PSL, 200)]


def test_download_discards_a_partial_file_of_an_earlier_run(tmp_path: Path) -> None:
    from standard.refdata.fetch import download, new_client

    expected = plain_get(PSL)
    dest = tmp_path / "psl.dat"
    (tmp_path / "psl.dat.part").write_bytes(b"stale bytes of an earlier run")

    with new_client() as client:
        download(client, PSL, dest)

    assert dest.read_bytes() == expected


def test_download_of_a_missing_file_names_the_status_and_the_fix(tmp_path: Path) -> None:
    from standard.refdata.fetch import RefdataError, download, new_client

    url = "https://publicsuffix.org/list/no-such-file.dat"
    with new_client() as client, pytest.raises(RefdataError, match="HTTP 404") as excinfo:
        download(client, url, tmp_path / "x")

    assert url in str(excinfo.value)
    assert "Fix:" in str(excinfo.value)
    assert not (tmp_path / "x").exists()


def test_attempt_resumes_a_partial_file_when_the_validator_still_matches(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from standard.refdata.fetch import _attempt, new_client

    expected = plain_get(PSL)
    part = tmp_path / "psl.dat.part"
    part.write_bytes(expected[:1000])
    validator: list[str] = []
    with new_client() as client:
        _attempt(client, PSL, tmp_path / "other.part", validator)  # learns the validator
        capsys.readouterr()
        meta = _attempt(client, PSL, part, validator)

    assert part.read_bytes() == expected
    assert meta["etag"] == validator[0]
    assert [r["status"] for r in log_lines(capsys.readouterr().err)] == [206]


def test_attempt_restarts_when_the_file_changed(tmp_path: Path) -> None:
    from standard.refdata.fetch import _attempt, new_client

    expected = plain_get(PSL)
    part = tmp_path / "psl.dat.part"
    part.write_bytes(b"tail of an older version")

    with new_client() as client:
        _attempt(client, PSL, part, ['"not-the-etag-of-the-file"'])

    assert part.read_bytes() == expected  # If-Range failed: the whole file came back


def test_attempt_restarts_without_a_validator(tmp_path: Path) -> None:
    from standard.refdata.fetch import _attempt, new_client

    expected = plain_get(PSL)
    part = tmp_path / "psl.dat.part"
    part.write_bytes(b"partial file, no validator")

    with new_client() as client:
        _attempt(client, PSL, part, [])

    assert part.read_bytes() == expected


def test_attempt_retries_a_range_the_server_cannot_satisfy(tmp_path: Path) -> None:
    from standard.refdata.fetch import _attempt, _Retry, new_client

    expected = plain_get(PSL)
    part = tmp_path / "psl.dat.part"
    part.write_bytes(b"x" * (len(expected) + 10))  # longer than the file: HTTP 416
    validator: list[str] = []

    with new_client() as client:
        _attempt(client, PSL, tmp_path / "other.part", validator)  # learns the validator
        with pytest.raises(_Retry, match="416"):
            _attempt(client, PSL, part, validator)

    assert not part.exists()


def test_fetch_downloads_checks_and_then_finds_the_release_present(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from standard.refdata.fetch import fetch, mismatches, today

    expected = plain_get(PSL)

    first = fetch("psl", tmp_path)

    folder = tmp_path / "releases" / "psl" / today()
    assert first == f"psl {today()}: fetched 1 file(s), {len(expected)} bytes"
    assert (folder / "public_suffix_list.dat").read_bytes() == expected
    assert mismatches(folder) == []
    assert sorted(p.name for p in folder.iterdir()) == [
        "MANIFEST.json",
        "SHA256SUMS",
        "public_suffix_list.dat",
    ]
    methods = [(r["method"], r["status"]) for r in log_lines(capsys.readouterr().err)]
    assert methods == [("HEAD", 200), ("GET", 200)]
    assert fetch("psl", tmp_path) == f"psl {today()}: already present in {folder}"
    assert log_lines(capsys.readouterr().err) == []  # a present release needs no request


def test_fetch_of_a_second_version_keeps_the_first(tmp_path: Path) -> None:
    from standard.refdata.fetch import fetch

    fetch("psl", tmp_path, "v1")
    fetch("psl", tmp_path, "v2")

    assert sorted(p.name for p in (tmp_path / "releases" / "psl").iterdir()) == ["v1", "v2"]


def test_gleif_latest_reads_the_version_and_the_two_csv_files() -> None:
    from standard.refdata.fetch import gleif_latest, new_client
    from standard.refdata.sources import GLEIF_API

    with new_client() as client:
        version, urls = gleif_latest(client, GLEIF_API)

    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", version)  # §4.6 publish_date
    assert len(urls) == 2
    assert "lei2-golden-copy.csv.zip" in urls[0]
    assert "rr-golden-copy.csv.zip" in urls[1]


def test_resolve_gleif_uses_publish_date_as_the_version() -> None:
    from standard.refdata.fetch import new_client, resolve
    from standard.refdata.sources import SOURCES

    with new_client() as client:
        version, urls = resolve(SOURCES["gleif"], client)

    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", version)
    assert all(u.startswith("https://goldencopy.gleif.org/") for u in urls)


def test_etag_probe_compares_the_remote_etag_with_the_recorded_one(tmp_path: Path) -> None:
    from standard.refdata.fetch import check

    rows, failures = check(tmp_path, "psl")
    assert failures == []
    first = rows[0]
    assert (first.current_local, first.changed) == ("-", True)
    assert first.latest_remote.startswith('"')

    entry = {
        "url": PSL,
        "etag": first.latest_remote,
        "last_modified": "Mon, 01 Jan 2024 00:00:00 GMT",
    }
    write_manifest(tmp_path, "psl", "2026-01-01", [entry])
    same = check(tmp_path, "psl")[0][0]
    assert (same.current_local, same.latest_remote, same.changed) == (
        "2026-01-01",
        first.latest_remote,
        False,
    )

    (tmp_path / "releases" / "psl" / "2026-01-01" / "MANIFEST.json").write_text(
        json.dumps(
            {"retrieved_at": "2026-01-01T00:00:00+00:00", "files": [{**entry, "etag": '"old"'}]}
        ),
        encoding="utf-8",
    )
    assert check(tmp_path, "psl")[0][0].changed is True


def test_last_modified_probe_reads_the_header_the_manifest_recorded(tmp_path: Path) -> None:
    from standard.refdata.fetch import check
    from standard.refdata.sources import SOURCES

    url = SOURCES["iso639_3"].files[0]
    first = check(tmp_path, "iso639_3")[0][0]
    assert first.latest_remote.endswith("GMT")

    write_manifest(
        tmp_path, "iso639_3", "2026-07-22", [{"url": url, "last_modified": first.latest_remote}]
    )
    row = check(tmp_path, "iso639_3")[0][0]

    assert (row.current_local, row.changed) == ("2026-07-22", False)


def test_probe_of_a_server_without_last_modified_reports_unknown(tmp_path: Path) -> None:
    from standard.refdata.fetch import check

    row = check(tmp_path, "iscedf2013")[0][0]  # the Eurostat SDMX API sends no Last-Modified

    assert (row.latest_remote, row.changed) == ("-", None)


def test_gleif_probe_compares_publish_date_with_the_local_version(tmp_path: Path) -> None:
    from standard.refdata.fetch import check

    first = check(tmp_path, "gleif")[0][0]
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", first.latest_remote)
    assert first.changed is True

    write_manifest(tmp_path, "gleif", first.latest_remote, [])
    again = check(tmp_path, "gleif")[0][0]

    assert (again.current_local, again.changed) == (first.latest_remote, False)


def test_listing_probe_compares_the_listing_date_with_the_local_version(tmp_path: Path) -> None:
    from standard.refdata.fetch import check

    first = check(tmp_path / "none", "geonames")[0][0]
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", first.latest_remote)
    assert first.changed is True

    write_manifest(tmp_path / "old", "geonames", "2000-01-01", [])
    write_manifest(tmp_path / "future", "geonames", "9999-01-01", [])
    assert check(tmp_path / "old", "geonames")[0][0].changed is True
    assert check(tmp_path / "future", "geonames")[0][0].changed is False


def test_check_of_an_unknown_source_names_the_known_ones(tmp_path: Path) -> None:
    from standard.refdata.fetch import RefdataError, check

    with pytest.raises(RefdataError, match="unknown source 'nope'"):
        check(tmp_path, "nope")


def test_fetch_warns_when_a_server_does_not_say_how_big_the_file_is(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from standard.refdata.fetch import fetch

    # The Eurostat SDMX API answers HEAD with Content-Length: 0 for a file that has a body.
    message = fetch("isced2011", tmp_path)

    assert message.startswith("isced2011 2011: fetched 1 file(s), ")
    folder = tmp_path / "releases" / "isced2011" / "2011"
    assert (folder / "ISCED11.xml").stat().st_size > 0
    assert {"event": "size_unknown", "source": "isced2011"} in log_lines(capsys.readouterr().err)


def test_head_size_counts_a_zero_content_length_as_unknown() -> None:
    from standard.refdata.fetch import head_size, new_client
    from standard.refdata.sources import SOURCES

    with new_client() as client:
        assert head_size(client, SOURCES["isced2011"].files[0]) is None


def test_fetch_into_an_unfinished_release_folder(tmp_path: Path) -> None:
    from standard.refdata.fetch import fetch, mismatches

    folder = tmp_path / "releases" / "psl" / "v1"
    folder.mkdir(parents=True)
    (folder / "public_suffix_list.dat.part").write_bytes(b"left over from a crash")

    fetch("psl", tmp_path, "v1")

    assert mismatches(folder) == []
    assert not (folder / "public_suffix_list.dat.part").exists()


def test_fetch_wraps_a_network_failure_with_the_fix(tmp_path: Path) -> None:
    import httpx

    from standard.refdata.fetch import RefdataError, fetch

    client = httpx.Client(timeout=0.001)  # no connection can be made in a millisecond
    with pytest.raises(RefdataError) as excinfo:
        fetch("gleif", tmp_path, client=client)

    assert str(excinfo.value).startswith("gleif: ")
    assert str(excinfo.value).endswith(
        ". Fix: check the network and the URL in refdata/sources.py, "
        "then run the same command again"
    )


def test_check_wraps_a_probe_failure_with_the_fix(tmp_path: Path) -> None:
    import httpx

    from standard.refdata.fetch import check

    client = httpx.Client(timeout=0.001)
    rows, failures = check(tmp_path, "psl", client)

    assert rows == []
    assert len(failures) == 1
    assert failures[0].startswith("psl: ")
    assert failures[0].endswith(
        ". Fix: check the network and the URL in refdata/sources.py, then run the check again"
    )
