"""Unit tests of standard.refdata.fetch that need no network (10-phase-0.md P0-S06).

Downloads and probes against the real servers are covered by the contract tests T02-T06. These
tests drive the release folder rules, manual registration, the version rules and the `std refdata`
command line on generated files. `standard.refdata` is imported inside the tests (see
test_refdata_sources.py).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest


def make_files(folder: Path, files: dict[str, bytes]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)
    return folder


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_sums_and_mismatches_follow_the_sha256sum_format(tmp_path: Path) -> None:
    from standard.refdata.fetch import mismatches, read_sums, sha256_file

    folder = make_files(tmp_path, {"a.csv": b"alpha", "b dir.csv": b"beta"})
    (folder / "SHA256SUMS").write_text(
        f"{sha(b'alpha')}  a.csv\n{sha(b'beta')} *b dir.csv\n", encoding="utf-8"
    )

    assert sha256_file(folder / "a.csv") == sha(b"alpha")
    assert read_sums(folder / "SHA256SUMS") == {"a.csv": sha(b"alpha"), "b dir.csv": sha(b"beta")}
    assert mismatches(folder) == []
    (folder / "a.csv").write_bytes(b"alphb")
    (folder / "b dir.csv").unlink()
    assert mismatches(folder) == ["a.csv", "b dir.csv"]


def test_a_sums_file_in_another_format_is_refused(tmp_path: Path) -> None:
    from standard.refdata.fetch import RefdataError, read_sums

    (tmp_path / "SHA256SUMS").write_text("not a checksum line\n", encoding="utf-8")

    with pytest.raises(RefdataError, match="sha256sum format"):
        read_sums(tmp_path / "SHA256SUMS")


def test_file_name_refuses_a_name_that_leaves_the_folder() -> None:
    from standard.refdata.fetch import RefdataError, file_name
    from standard.refdata.sources import SOURCES

    psl = SOURCES["psl"]

    assert file_name(psl, psl.files[0]) == "public_suffix_list.dat"
    for url in ("https://x.org/a%2Fb", "https://x.org/", "https://x.org/%2E%2E"):
        with pytest.raises(RefdataError, match="cannot name a file"):
            file_name(psl, url)


def test_write_release_then_check_existing(tmp_path: Path) -> None:
    from standard.refdata.fetch import DIFFERENT, RefdataError, check_existing, write_release
    from standard.refdata.sources import SOURCES

    psl = SOURCES["psl"]
    folder = make_files(tmp_path / "psl" / "2026-01-01", {"x.dat": b"data"})
    entry = {
        "name": "x.dat",
        "url": "https://u/x.dat",
        "bytes": 4,
        "sha256": sha(b"data"),
        "last_modified": None,
        "etag": '"e"',
    }
    assert check_existing(folder, "psl 2026-01-01") is None  # no SHA256SUMS: not a release yet

    before = datetime.now(UTC).replace(microsecond=0)
    write_release(folder, psl, "2026-01-01", [entry])

    manifest = json.loads((folder / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["files"] == [entry]
    assert (manifest["source"], manifest["version"]) == ("psl", "2026-01-01")
    assert (manifest["license"], manifest["attribution"]) == (psl.license, psl.attribution)
    assert datetime.fromisoformat(manifest["retrieved_at"]) >= before
    assert (folder / "SHA256SUMS").read_text(encoding="utf-8") == f"{sha(b'data')}  x.dat\n"
    assert "already present" in str(check_existing(folder, "psl 2026-01-01"))
    (folder / "x.dat").write_bytes(b"dat4")
    with pytest.raises(RefdataError, match=DIFFERENT) as excinfo:
        check_existing(folder, "psl 2026-01-01")
    assert "x.dat" in str(excinfo.value)


def test_require_free_refuses_below_twice_the_expected_size(tmp_path: Path) -> None:
    from standard.refdata.fetch import RefdataError, require_free

    free = shutil.disk_usage(tmp_path).free

    require_free(tmp_path / "new" / "data", 0)  # creates the folder, nothing needed
    require_free(tmp_path, free // 2 - 1_000_000)  # 2x fits
    with pytest.raises(RefdataError, match="not enough free disk"):
        require_free(tmp_path, free // 2 + 1_000_000)


def test_resolve_version_rules() -> None:
    from standard.refdata.fetch import RefdataError, new_client, resolve, today
    from standard.refdata.sources import SOURCES

    with new_client() as client:
        assert resolve(SOURCES["onet"], client)[0] == "31.0"
        assert resolve(SOURCES["onet"], client, "31.0")[0] == "31.0"
        assert resolve(SOURCES["psl"], client)[0] == today()
        assert resolve(SOURCES["psl"], client, "2026-01-01b")[0] == "2026-01-01b"
        assert len(resolve(SOURCES["onet"], client)[1]) == 3
        with pytest.raises(RefdataError, match="fixed version 31.0"):
            resolve(SOURCES["onet"], client, "31.1")
        with pytest.raises(RefdataError, match="register-manual"):
            resolve(SOURCES["esco"], client)
        with pytest.raises(RefdataError, match="Wikidata"):
            resolve(SOURCES["wikidata"], client)
        with pytest.raises(RefdataError, match="omit --version"):
            resolve(SOURCES["gleif"], client, "2026-01-01")


def test_today_is_an_iso_date_in_utc() -> None:
    from standard.refdata.fetch import today

    assert today() == datetime.now(UTC).date().isoformat()


def test_unknown_source_lists_the_known_ones() -> None:
    from standard.refdata.fetch import RefdataError, get_source

    with pytest.raises(RefdataError, match="psl"):
        get_source("nope")


def test_register_manual_copies_and_writes_the_manual_manifest(tmp_path: Path) -> None:
    from standard.refdata.fetch import register_manual

    src = make_files(tmp_path / "dl", {"skills_en.csv": b"s", "occupations_en.csv": b"o"})
    data = tmp_path / "data"

    msg = register_manual("esco", "1.2.1", src, data)

    folder = data / "releases" / "esco" / "1.2.1"
    assert "registered 2 file(s) (copied)" in msg
    assert sorted(p.name for p in src.iterdir()) == ["occupations_en.csv", "skills_en.csv"]
    assert (folder / "skills_en.csv").read_bytes() == b"s"
    manifest = json.loads((folder / "MANIFEST.json").read_text(encoding="utf-8"))
    assert {f["url"] for f in manifest["files"]} == {
        "manual:https://esco.ec.europa.eu/en/use-esco/download"
    }
    assert [f["name"] for f in manifest["files"]] == ["occupations_en.csv", "skills_en.csv"]
    assert {f["name"]: f["bytes"] for f in manifest["files"]} == {
        "occupations_en.csv": 1,
        "skills_en.csv": 1,
    }
    assert (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines() == [
        f"{sha(b'o')}  occupations_en.csv",
        f"{sha(b's')}  skills_en.csv",
    ]


def test_register_manual_moves_on_request(tmp_path: Path) -> None:
    from standard.refdata.fetch import register_manual

    src = make_files(tmp_path / "dl", {"a.csv": b"a"})

    msg = register_manual("nace2", "2", src, tmp_path / "data", move=True)

    assert "(moved)" in msg
    assert list(src.iterdir()) == []
    assert (tmp_path / "data" / "releases" / "nace2" / "2" / "a.csv").read_bytes() == b"a"


def test_register_manual_twice_is_a_noop_and_changed_files_are_refused(tmp_path: Path) -> None:
    from standard.refdata.fetch import DIFFERENT, RefdataError, register_manual

    src = make_files(tmp_path / "dl", {"a.csv": b"a"})
    data = tmp_path / "data"
    register_manual("esco", "1.2.1", src, data)
    folder = data / "releases" / "esco" / "1.2.1"
    before = {p.name: p.stat().st_mtime_ns for p in folder.iterdir()}

    assert "already present" in register_manual("esco", "1.2.1", src, data)
    assert {p.name: p.stat().st_mtime_ns for p in folder.iterdir()} == before

    (src / "a.csv").write_bytes(b"changed")
    with pytest.raises(RefdataError, match=DIFFERENT):
        register_manual("esco", "1.2.1", src, data)
    (src / "a.csv").write_bytes(b"a")
    (src / "b.csv").write_bytes(b"b")
    with pytest.raises(RefdataError, match=DIFFERENT):
        register_manual("esco", "1.2.1", src, data)
    assert (folder / "a.csv").read_bytes() == b"a"


def test_register_manual_refuses_bad_input_with_a_fix(tmp_path: Path) -> None:
    from standard.refdata.fetch import RefdataError, register_manual

    empty = tmp_path / "empty"
    empty.mkdir()
    nested = make_files(tmp_path / "nested", {"a.csv": b"a"})
    (nested / "sub").mkdir()

    with pytest.raises(RefdataError, match="not a manual source"):
        register_manual("psl", "1", empty, tmp_path)
    with pytest.raises(RefdataError, match="not a folder"):
        register_manual("esco", "1", tmp_path / "missing", tmp_path)
    with pytest.raises(RefdataError, match="only files, at least one"):
        register_manual("esco", "1", empty, tmp_path)
    with pytest.raises(RefdataError, match="only files, at least one"):
        register_manual("esco", "1", nested, tmp_path)
    assert not (tmp_path / "releases").exists()


def test_latest_local_picks_the_most_recent_retrieval(tmp_path: Path) -> None:
    from standard.refdata.fetch import latest_local
    from standard.refdata.sources import SOURCES

    psl = SOURCES["psl"]
    assert latest_local(tmp_path, psl) is None
    for version, at in (
        ("v-old", "2026-01-01T00:00:00+00:00"),
        ("v-new", "2026-02-01T00:00:00+00:00"),
    ):
        folder = make_files(tmp_path / "releases" / "psl" / version, {})
        (folder / "MANIFEST.json").write_text(json.dumps({"retrieved_at": at}), encoding="utf-8")
    (tmp_path / "releases" / "psl" / "no-manifest").mkdir()

    found = latest_local(tmp_path, psl)

    assert found is not None
    assert found[0] == "v-new"
    assert found[1] == {"retrieved_at": "2026-02-01T00:00:00+00:00"}


def test_listing_date_reads_an_apache_listing() -> None:
    from standard.refdata.fetch import listing_date

    html = (
        '<a href="allCountries.zip">allCountries.zip</a>        2026-10-25 12:10  403M  \n'
        '<a href="readme.txt">readme.txt</a>              2026-10-24 12:00  8.6K  \n'
    )

    assert listing_date(html, "allCountries.zip") == "2026-10-25"
    assert listing_date(html, "readme.txt") == "2026-10-24"
    assert listing_date(html, "hierarchy.zip") is None


def test_tag_has_version_matches_whole_versions_only() -> None:
    from standard.refdata.fetch import tag_has_version

    assert tag_has_version("v2.14-2026-10-06", "2.14")
    assert tag_has_version("2.14", "2.14")
    assert not tag_has_version("v2.140", "2.14")
    assert not tag_has_version("v12.14", "2.14")
    assert not tag_has_version("v2.15-2026-10-20", "2.14")


def test_every_http_request_logs_one_json_line(capsys: pytest.CaptureFixture[str]) -> None:
    from standard.refdata.fetch import _log_response

    request = httpx.Request("HEAD", "https://example.org/a%20b.csv")
    _log_response(httpx.Response(304, request=request))

    lines = capsys.readouterr().err.splitlines()
    assert [json.loads(line) for line in lines] == [
        {"event": "http", "method": "HEAD", "url": "https://example.org/a%20b.csv", "status": 304}
    ]


def test_check_names_the_page_of_a_manual_source_without_a_request(tmp_path: Path) -> None:
    from standard.refdata.fetch import check

    rows, failures = check(tmp_path, "esco")

    assert failures == []
    assert [(r.source, r.current_local, r.changed) for r in rows] == [("esco", "-", None)]
    assert rows[0].latest_remote == "https://esco.ec.europa.eu/en/use-esco/download"
    rows, _ = check(tmp_path, "wikidata")
    assert rows[0].changed is None
    assert "no remote version" in rows[0].latest_remote


# --- the command line -----------------------------------------------------------------------


def write_env(folder: Path, data_dir: Path | None) -> None:
    lines = [
        "STD_ADMIN_URL=postgresql://admin:adminpw@h:1/postgres",
        "STD_REF_URL=postgresql://app:refpw@h:1/stdref",
        "STD_WORK_URL=postgresql://app:workpw@h:1/stdwork",
    ]
    if data_dir:
        lines.append(f"STD_DATA_DIR={data_dir}")
    (folder / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (folder / ".env").chmod(0o600)


def run_main(folder: Path, *argv: str) -> int:
    """`std ...` in-process in `folder`, with STD_DATA_DIR taken from its .env only."""
    from standard.cli import main

    saved = {k: os.environ.pop(k) for k in list(os.environ) if k.upper() == "STD_DATA_DIR"}
    try:
        with contextlib.chdir(folder):
            return main(list(argv))
    finally:
        os.environ.update(saved)


def test_cli_register_manual_and_check(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    env = tmp_path / "env"
    env.mkdir()
    data = tmp_path / "data"
    write_env(env, data)
    src = make_files(tmp_path / "dl", {"a.csv": b"a"})

    code = run_main(env, "refdata", "register-manual", "--source", "esco", "--version", "1.2.1",
                    "--path", str(src), "--copy")  # fmt: skip
    out = capsys.readouterr().out
    assert code == 0
    assert "registered 1 file(s) (copied)" in out
    assert (data / "releases" / "esco" / "1.2.1" / "a.csv").is_file()

    code = run_main(env, "refdata", "check", "--source", "esco")
    out = capsys.readouterr().out
    assert code == 0
    assert out.splitlines() == [
        "source\tcurrent_local\tlatest_remote\tchanged",
        "esco\t1.2.1\thttps://esco.ec.europa.eu/en/use-esco/download\tunknown",
    ]


def test_cli_refuses_a_changed_release_with_exit_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = tmp_path / "env"
    env.mkdir()
    write_env(env, tmp_path / "data")
    src = make_files(tmp_path / "dl", {"a.csv": b"a"})
    args = ("refdata", "register-manual", "--source", "esco", "--version", "1", "--path", str(src))
    assert run_main(env, *args) == 0
    (src / "a.csv").write_bytes(b"b")
    capsys.readouterr()

    assert run_main(env, *args, "--move") == 1

    assert "release exists with different content" in capsys.readouterr().err


def test_cli_names_the_missing_option_and_the_missing_data_dir(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = tmp_path / "env"
    env.mkdir()
    write_env(env, None)

    assert run_main(env, "refdata", "fetch") == 2
    assert "std refdata fetch needs --source" in capsys.readouterr().err
    assert run_main(env, "refdata", "register-manual", "--source", "esco") == 2
    assert "needs --version --path" in capsys.readouterr().err
    assert run_main(env, "refdata", "fetch", "--source", "psl") == 1
    assert "STD_DATA_DIR is not set" in capsys.readouterr().err
    assert run_main(env, "refdata", "load") == 2
    assert "std refdata load needs --source --version" in capsys.readouterr().err
    # `std refdata seed` is built (P0-S13); `--type` must be an entity type of the seed table.
    assert run_main(env, "refdata", "seed", "--type", "nonsense") == 2
    assert "not a seeded entity type" in capsys.readouterr().err


def test_cli_copy_and_move_exclude_each_other(capsys: pytest.CaptureFixture[str]) -> None:
    from standard.cli import build_parser

    with pytest.raises(SystemExit) as excinfo:
        build_parser().parse_args(["refdata", "register-manual", "--copy", "--move"])

    assert excinfo.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err


# --- exact messages and folder rules ---------------------------------------------------------


def test_retry_policy_is_five_retries_with_backoff() -> None:
    import httpx

    from standard.refdata.fetch import _Retry, retry_policy

    policy = retry_policy()

    assert policy.stop.max_attempt_number == 6  # type: ignore[attr-defined]  # 1 try + 5 retries
    assert (policy.wait.multiplier, policy.wait.max) == (1, 30)  # type: ignore[attr-defined]
    assert policy.retry.exception_types == (_Retry, httpx.TransportError)  # type: ignore[attr-defined]
    assert policy.reraise is True


def test_resolve_messages_name_the_fix() -> None:
    from standard.refdata.fetch import RefdataError, new_client, resolve
    from standard.refdata.sources import SOURCES

    expected = {
        "esco": (
            "esco is a manual download. Fix: get the files from "
            "https://esco.ec.europa.eu/en/use-esco/download, then run "
            "`std refdata register-manual --source esco --version V --path P`"
        ),
        "wikidata": (
            "wikidata has no files to download here (reference-data-setup.md §4.11: the Wikidata "
            "extract comes from its queries, P0-S12)"
        ),
    }
    with new_client() as client:
        for code, message in expected.items():
            with pytest.raises(RefdataError) as excinfo:
                resolve(SOURCES[code], client)
            assert str(excinfo.value) == message
        with pytest.raises(RefdataError) as excinfo:
            resolve(SOURCES["onet"], client, "31.1")
        assert str(excinfo.value) == (
            "onet has the fixed version 31.0, not 31.1. Fix: omit --version, or change the version "
            "and URLs in refdata/sources.py (owner decision)"
        )
        with pytest.raises(RefdataError) as excinfo:
            resolve(SOURCES["gleif"], client, "x")
        assert str(excinfo.value) == "gleif takes its version from the API. Fix: omit --version"


def test_register_manual_messages_name_the_fix(tmp_path: Path) -> None:
    from standard.refdata.fetch import RefdataError, get_source, register_manual

    empty = tmp_path / "empty"
    empty.mkdir()
    messages = {}
    for key, call in {
        "unknown": lambda: get_source("nope"),
        "not_manual": lambda: register_manual("psl", "1", empty, tmp_path),
        "not_folder": lambda: register_manual("esco", "1", tmp_path / "x", tmp_path),
        "empty": lambda: register_manual("esco", "1", empty, tmp_path),
    }.items():
        with pytest.raises(RefdataError) as excinfo:
            call()
        messages[key] = str(excinfo.value)

    assert messages["unknown"].startswith("unknown source 'nope'. Fix: use one of ")
    assert messages["unknown"].endswith("wikidata")  # the sorted list ends with the last code
    assert messages["not_manual"] == (
        "psl is not a manual source. Fix: use `std refdata fetch --source psl`"
    )
    assert messages["not_folder"] == (
        f"{tmp_path / 'x'} is not a folder. Fix: pass the folder with the unzipped files"
    )
    assert messages["empty"] == (
        f"{empty} must hold only files, at least one. Fix: unzip the download there and move "
        "any sub-folder's files up"
    )


def test_register_manual_into_an_unfinished_release_folder(tmp_path: Path) -> None:
    from standard.refdata.fetch import register_manual

    src = make_files(tmp_path / "dl", {"a.csv": b"a"})
    folder = make_files(tmp_path / "data" / "releases" / "esco" / "1", {"stray.part": b"x"})

    msg = register_manual("esco", "1", src, tmp_path / "data")

    assert msg == "esco 1: registered 1 file(s) (copied)"
    assert (folder / "SHA256SUMS").is_file()  # no SHA256SUMS before: the folder was not a release
    assert register_manual("esco", "1", src, tmp_path / "data") == (
        f"esco 1: already present in {folder}"
    )


def test_manifest_and_sums_are_written_in_a_fixed_text_format(tmp_path: Path) -> None:
    from standard.refdata.fetch import register_manual

    src = make_files(tmp_path / "dl", {"a.csv": b"a"})
    register_manual("esco", "1", src, tmp_path / "data")
    folder = tmp_path / "data" / "releases" / "esco" / "1"

    text = (folder / "MANIFEST.json").read_text(encoding="utf-8")

    assert text.startswith('{\n  "source": "esco",\n  "version": "1",\n  "files": [\n    {\n')
    assert text.endswith("  }\n}\n") is False  # the last key is attribution, then the brace
    assert text.endswith("\n}\n")
    assert list(json.loads(text)) == [
        "source",
        "version",
        "files",
        "retrieved_at",
        "license",
        "attribution",
    ]
    assert list(json.loads(text)["files"][0]) == [
        "name",
        "url",
        "bytes",
        "sha256",
        "last_modified",
        "etag",
    ]


def test_sums_error_and_difference_messages(tmp_path: Path) -> None:
    from standard.refdata.fetch import DIFFERENT, RefdataError, check_existing, read_sums

    (tmp_path / "SHA256SUMS").write_text("x\n", encoding="utf-8")
    with pytest.raises(RefdataError) as excinfo:
        read_sums(tmp_path / "SHA256SUMS")
    assert str(excinfo.value) == (
        f"{tmp_path / 'SHA256SUMS'} is not in sha256sum format. Fix: ask the owner; do not edit "
        "a release"
    )

    (tmp_path / "SHA256SUMS").write_text(f"{'0' * 64}  gone.csv\n", encoding="utf-8")
    with pytest.raises(RefdataError) as excinfo:
        check_existing(tmp_path, "l")
    assert str(excinfo.value) == f"{DIFFERENT}. Files that differ from SHA256SUMS: gone.csv"
    assert DIFFERENT == (
        "release exists with different content; fetch as a new version or ask owner"
    )  # P0-S06 Fetch step 4


def test_require_free_message_and_the_exact_boundary(tmp_path: Path) -> None:
    import shutil

    from standard.refdata.fetch import RefdataError, require_free

    free = shutil.disk_usage(tmp_path).free
    with pytest.raises(RefdataError) as excinfo:
        require_free(tmp_path, free)  # 2 x free bytes are needed

    message = str(excinfo.value)
    assert message.startswith(f"not enough free disk in {tmp_path}: ")
    assert (
        f"2 x {free} bytes needed. Fix: free space or point STD_DATA_DIR at a bigger disk"
        in message
    )


def test_file_name_error_names_the_fix() -> None:
    from standard.refdata.fetch import RefdataError, file_name
    from standard.refdata.sources import SOURCES

    with pytest.raises(RefdataError) as excinfo:
        file_name(SOURCES["psl"], "https://x.org/")

    assert str(excinfo.value) == (
        "cannot name a file from https://x.org/. Fix: add it to local_names in refdata/sources.py"
    )


def test_json_lines_go_to_stderr_only(capsys: pytest.CaptureFixture[str]) -> None:
    from standard.refdata.fetch import log

    log.info('{"event": "probe"}')

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == '{"event": "probe"}\n'


def test_latest_local_reads_the_manifests_it_finds(tmp_path: Path) -> None:
    from standard.refdata.fetch import latest_local
    from standard.refdata.sources import SOURCES

    for source, version in (("psl", "a"), ("onet", "b")):
        folder = make_files(tmp_path / "releases" / source / version, {})
        (folder / "MANIFEST.json").write_text(
            json.dumps({"retrieved_at": "2026-01-01T00:00:00+00:00", "who": source}),
            encoding="utf-8",
        )

    found = latest_local(tmp_path, SOURCES["onet"])

    assert found == ("b", {"retrieved_at": "2026-01-01T00:00:00+00:00", "who": "onet"})


# --- round-1 red team fixes: S06-01, S06-03, S06-04 --------------------------------------------

UNSAFE_VERSIONS = ["../x", "../../../escaped", "/abs/path", "", ".", "..", "a/b", "a\\b", "a\nb"]


@pytest.mark.parametrize("version", UNSAFE_VERSIONS)
def test_register_manual_refuses_a_version_that_is_not_one_folder_name(
    tmp_path: Path, version: str
) -> None:
    from standard.refdata.fetch import RefdataError, register_manual

    src = make_files(tmp_path / "dl", {"a.csv": b"a"})
    data = tmp_path / "work" / "data"
    before = sorted(tmp_path.rglob("*"))

    with pytest.raises(RefdataError, match=r"cannot be a folder name\. Fix: use one name"):
        register_manual("esco", version, src, data)

    assert sorted(tmp_path.rglob("*")) == before  # nothing written, inside or outside data/


@pytest.mark.parametrize("version", UNSAFE_VERSIONS[:3])
def test_fetch_refuses_a_version_that_is_not_one_folder_name(tmp_path: Path, version: str) -> None:
    from standard.refdata.fetch import RefdataError, fetch

    data = tmp_path / "work" / "data"

    with pytest.raises(RefdataError, match="cannot be a folder name"):
        fetch("psl", data, version)  # refused before any request: no network is needed

    assert not (tmp_path / "work").exists()


def test_release_dir_keeps_the_versions_of_the_registry_and_of_gleif(tmp_path: Path) -> None:
    from standard.refdata.fetch import release_dir
    from standard.refdata.sources import SOURCES

    for version in ("08-2021", "2013-v2.3", "1.2.1", "2026-10-25 16:00:00"):
        folder = release_dir(tmp_path, SOURCES["gleif"], version)
        assert folder == tmp_path / "releases" / "gleif" / version


def test_register_manual_refuses_the_names_of_the_release_files(tmp_path: Path) -> None:
    from standard.refdata.fetch import RefdataError, register_manual

    for reserved in ("SHA256SUMS", "MANIFEST.json"):
        src = make_files(tmp_path / reserved / "dl", {"a.csv": b"a", reserved: b"owner's own"})
        data = tmp_path / reserved / "data"

        with pytest.raises(RefdataError, match=rf"{reserved}.*Fix: rename or remove"):
            register_manual("esco", "1", src, data)

        assert not data.exists()
        assert (src / reserved).read_bytes() == b"owner's own"


def release_with(tmp_path: Path) -> Path:
    """A finished psl release made by write_release, to damage in the tests below."""
    from standard.refdata.fetch import write_release
    from standard.refdata.sources import SOURCES

    folder = make_files(tmp_path / "data" / "releases" / "psl" / "2026-01-01", {"x.dat": b"data"})
    entry = {"name": "x.dat", "url": "https://u/x.dat", "bytes": 4, "sha256": sha(b"data"),
             "last_modified": None, "etag": None}  # fmt: skip
    write_release(folder, SOURCES["psl"], "2026-01-01", [entry])
    return folder


def test_a_release_with_an_empty_sha256sums_is_not_present(tmp_path: Path) -> None:
    from standard.refdata.fetch import DIFFERENT, RefdataError, check_existing, fetch

    folder = release_with(tmp_path)
    (folder / "SHA256SUMS").write_text("", encoding="utf-8")  # what a full disk leaves
    (folder / "x.dat").write_bytes(b"corrupt")

    with pytest.raises(RefdataError, match=DIFFERENT) as excinfo:
        check_existing(folder, "psl 2026-01-01")
    assert "SHA256SUMS is empty" in str(excinfo.value)
    with pytest.raises(RefdataError, match=DIFFERENT):  # before any request
        fetch("psl", tmp_path / "data", "2026-01-01")
    assert (folder / "x.dat").read_bytes() == b"corrupt"


@pytest.mark.parametrize("manifest", ['{"corrupt": true}', "not json", "[]", None])
def test_a_release_without_a_readable_manifest_is_not_present(
    tmp_path: Path, manifest: str | None
) -> None:
    from standard.refdata.fetch import DIFFERENT, RefdataError, check_existing, fetch

    folder = release_with(tmp_path)
    if manifest is None:
        (folder / "MANIFEST.json").unlink()
    else:
        (folder / "MANIFEST.json").write_text(manifest, encoding="utf-8")

    with pytest.raises(RefdataError, match=DIFFERENT) as excinfo:
        check_existing(folder, "psl 2026-01-01")
    assert "MANIFEST.json" in str(excinfo.value)
    with pytest.raises(RefdataError, match=DIFFERENT):
        fetch("psl", tmp_path / "data", "2026-01-01")


def test_register_manual_does_not_call_a_release_with_a_broken_manifest_present(
    tmp_path: Path,
) -> None:
    from standard.refdata.fetch import DIFFERENT, RefdataError, register_manual

    src = make_files(tmp_path / "dl", {"a.csv": b"a"})
    register_manual("esco", "1", src, tmp_path / "data")
    (tmp_path / "data" / "releases" / "esco" / "1" / "MANIFEST.json").write_text("{}")

    with pytest.raises(RefdataError, match=DIFFERENT):
        register_manual("esco", "1", src, tmp_path / "data")


def test_cli_exits_1_for_a_bad_version_and_for_an_empty_sha256sums(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = tmp_path / "env"
    env.mkdir()
    write_env(env, tmp_path / "data")
    src = make_files(tmp_path / "dl", {"a.csv": b"a"})
    base = ("refdata", "register-manual", "--source", "esco", "--path", str(src))

    assert run_main(env, *base, "--version", "../x") == 1
    assert "cannot be a folder name" in capsys.readouterr().err
    assert not (tmp_path / "data" / "releases" / "x").exists()

    assert run_main(env, *base, "--version", "1") == 0
    (tmp_path / "data" / "releases" / "esco" / "1" / "SHA256SUMS").write_text("")
    capsys.readouterr()
    assert run_main(env, *base, "--version", "1") == 1
    assert "release exists with different content" in capsys.readouterr().err


def test_gleif_version_is_the_publish_date_without_the_time() -> None:
    """GLEIF-VERSION: the API's `publish_date` has a time; the version (folder name) is the date."""
    from standard.refdata.fetch import gleif_latest, resolve
    from standard.refdata.sources import GLEIF_API, SOURCES

    answer = {
        "data": {
            "publish_date": "2026-11-08 00:00:00",
            "lei2": {"full_file": {"csv": {"url": "https://x/lei2.zip"}}},
            "rr": {"full_file": {"csv": {"url": "https://x/rr.zip"}}},
        }
    }
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=answer))
    with httpx.Client(transport=transport) as client:
        assert gleif_latest(client, GLEIF_API) == (
            "2026-11-08",
            ["https://x/lei2.zip", "https://x/rr.zip"],
        )
        assert resolve(SOURCES["gleif"], client)[0] == "2026-11-08"
