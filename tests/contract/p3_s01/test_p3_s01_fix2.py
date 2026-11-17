"""P3-S01 fix round 2, tests X07 to X09 (evidence/P3-S01/REDTEAM.md "Round 2", F7 and F8).

The plan (40-phase-3.md P3-S01) says: step 4 a changed automatic source is fetched and then loaded
(stage + validate), step 5 a failing source is reported and the exit code is non-zero.

- X07 (F7): GLEIF takes its version from the API and refuses an explicit one (`std refdata fetch
  --source gleif` works, `--version V` does not). A changed GLEIF source must still be fetched and
  loaded by the daily job. The API is a local `http.server` behind the seam
  `STD_TEST_SOURCE_URL_GLEIF`; it lists two generated golden-copy zips (lei2, rr) of the loader
  format of P0-S09 and a `publish_date`.
- X08 and X09 (F8): a release that is fetched but not active must not be downloaded again on every
  due run. The source is psl (probe `etag`, no fixed version: the version of a download is the
  date of the day). The seam is `STD_TEST_SOURCE_URL_PSL`. The setup uses the owner's commands
  (`std refdata fetch`, `std refdata load`) with explicit old versions, so that a second download
  would be a release of another version (the day's date), visible on disk and in stdref.
  X08: a second release of an authority stays `validated` (it waits for the apply step of P3-S04).
  X09: a release was fetched and never loaded (the load of an earlier run failed).
  In both, the manifest holds the ETag of the remote, so the probe says "unchanged": whatever the
  job does must come from the release already on disk. The job is run twice (the second run on the
  next day: the check rows of the source are reset to "400 days ago" before each run, as
  `seed_all_but` does, so the source is due again).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from random import Random
from typing import Any

import psycopg
import pytest
from contract.p0_s07.p0_s07_refdata import fresh_stdref
from contract.p0_s09.p0_s09_refdata import gleif_records, gleif_relationships, write_gleif_release
from p3_s01_world import seed, seed_all_but, utc_now, work_conn
from support.cli import run_std
from support.containers import WorkDb
from test_p3_s01_fix1 import Remote

GLEIF_SEAM = "STD_TEST_SOURCE_URL_GLEIF"
GLEIF_PUBLISH = "2026-11-16 00:00:00"  # the API's publish_date; the version is its date part
GLEIF_VERSION = "2026-11-16"
GLEIF_LEIS = 16  # the test's own count: gleif_records(rng, 16), one gleif_lei concept per LEI

PSL_SEAM = "STD_TEST_SOURCE_URL_PSL"
PSL_PATH = "/public_suffix_list.dat"
PSL_FILE = "public_suffix_list.dat"
PSL_BODY = b"// ===BEGIN ICANN DOMAINS===\ncom\norg\n// ===END ICANN DOMAINS===\n"
V1, V2 = "2026-11-10", "2026-11-12"  # explicit old versions, never today's date (17 November 2026)


def _out(r: Any) -> str:
    return (r.stdout or "") + (r.stderr or "")


def _releases(ref_admin_url: str, code: str) -> list[tuple[Any, ...]]:
    with psycopg.connect(ref_admin_url, autocommit=True) as conn:
        return conn.execute(
            "SELECT r.version, r.status::text FROM ref.authority_release r "
            "JOIN ref.authority a ON a.authority_id = r.authority_id WHERE a.code = %s "
            "ORDER BY r.release_id",
            (code,),
        ).fetchall()


def _folders(data_dir: Path, code: str) -> list[str]:
    base = data_dir / "releases" / code
    return sorted(p.name for p in base.iterdir()) if base.is_dir() else []


def _world(
    refdb: Any, work_db: WorkDb, tmp_path: Path, due: str
) -> Iterator[tuple[Path, Path, WorkDb, str]]:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_admin_url):
        with work_conn(work_db) as conn:
            seed_all_but(conn, {due})
        yield env, data_dir, work_db, ref_admin_url


@pytest.fixture
def gleif_world(
    refdb: Any, work_db: WorkDb, tmp_path: Path
) -> Iterator[tuple[Path, Path, WorkDb, str]]:
    """(.env, data dir, work db, admin URL of the test's own stdref). Only gleif is due."""
    yield from _world(refdb, work_db, tmp_path, "gleif")


@pytest.fixture
def psl_world(
    refdb: Any, work_db: WorkDb, tmp_path: Path
) -> Iterator[tuple[Path, Path, WorkDb, str]]:
    """Same, with only psl due."""
    yield from _world(refdb, work_db, tmp_path, "psl")


def test_P3_S01_X07_changed_gleif_is_fetched_and_loaded_by_the_job(
    gleif_world: tuple[Path, Path, WorkDb, str], tmp_path: Path
) -> None:
    env, data_dir, work_db, ref_admin_url = gleif_world
    rng = Random(20261116)  # fixed seed: the generated release is the same on every run
    records = gleif_records(rng, GLEIF_LEIS)
    gen = write_gleif_release(
        tmp_path / "gen", GLEIF_PUBLISH, records, gleif_relationships(rng, records)
    )
    zips = {p.name: p.read_bytes() for p in sorted(gen.glob("*.zip"))}
    assert len(zips) == 2, f"the generator wrote {sorted(zips)}, expected the lei2 and rr zips"
    lei2 = next(n for n in zips if "-lei2-" in n)
    rr = next(n for n in zips if "-rr-" in n)
    since = utc_now()
    with Remote({}) as remote:
        routes = {f"/{name}": (200, {}, body) for name, body in zips.items()}
        api = {
            "data": {
                "publish_date": GLEIF_PUBLISH,
                "lei2": {"full_file": {"csv": {"url": remote.url(f"/{lei2}")}}},
                "rr": {"full_file": {"csv": {"url": remote.url(f"/{rr}")}}},
            }
        }
        routes["/api"] = (200, {"Content-Type": "application/json"}, json.dumps(api).encode())
        remote.routes.update(routes)
        r = run_std(["release", "daily"], env, extra_env={GLEIF_SEAM: remote.url("/api")})
        file_gets = [p for m, p in remote.hits if m == "GET" and p != "/api"]
    text = _out(r)

    # step 4 and step 5: the source succeeded, so no failure and exit 0
    assert r.returncode == 0, f"`std release daily` exited {r.returncode}:\n{text[-2000:]}"
    assert "fail" not in text.lower(), f"a changed GLEIF source is reported failed:\n{text}"
    # step 4, fetch: both files of the API's lists, under the version of its publish_date
    assert sorted(file_gets) == sorted(f"/{n}" for n in zips), f"GET requests: {file_gets}"
    folder = data_dir / "releases" / "gleif" / GLEIF_VERSION
    for name, body in zips.items():
        assert (folder / name).read_bytes() == body, f"{folder / name} is not the served file"
    sums = (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    want = {f"{hashlib.sha256(body).hexdigest()}  {name}" for name, body in zips.items()}
    assert set(sums) == want and len(sums) == 2, f"SHA256SUMS {sums}, expected {sorted(want)}"
    assert (folder / "MANIFEST.json").is_file(), f"no MANIFEST.json in {folder}"
    # step 4, load: a first release of an authority ends active (P0-S07), one concept per LEI
    assert _releases(ref_admin_url, "gleif") == [(GLEIF_VERSION, "active")], (
        f"gleif releases in stdref: {_releases(ref_admin_url, 'gleif')}"
    )
    with psycopg.connect(ref_admin_url, autocommit=True) as conn:
        row = conn.execute(
            "SELECT count(*) FROM ref.external_concept ec "
            "JOIN ref.authority a ON a.authority_id = ec.authority_id "
            "WHERE a.code = 'gleif' AND ec.concept_type = 'gleif_lei'"
        ).fetchone()
    assert row is not None and row[0] == GLEIF_LEIS, f"{row} gleif_lei concepts, want {GLEIF_LEIS}"
    # step 2: the check row records the changed release
    with work_conn(work_db) as conn:
        rows = conn.execute(
            "SELECT remote_version, changed, event_id FROM work.release_check "
            "WHERE source = 'gleif' AND checked_at > %s",
            (since,),
        ).fetchall()
    assert rows == [(GLEIF_VERSION, True, None)], f"release_check rows of gleif: {rows}"


def _due_again(work_db: WorkDb) -> None:
    """The next day, as far as the due rule goes: the last check of psl was 400 days ago."""
    with work_conn(work_db) as conn:
        conn.execute("DELETE FROM work.release_check WHERE source = 'psl'")
        seed(conn, [("psl", utc_now() - timedelta(days=400), "-", False)])


def _owner(env: Path, args: list[str], seam: str) -> None:
    r = run_std(["refdata", *args], env, extra_env={PSL_SEAM: seam})
    assert r.returncode == 0, f"`std refdata {' '.join(args)}` exited {r.returncode}:\n{_out(r)}"


def _two_due_runs(
    env: Path, work_db: WorkDb, seam: str, remote: Remote
) -> tuple[list[Any], list[int]]:
    """Two daily runs (the source due each time); returns the results and the GET counts after
    each run."""
    results, gets = [], []
    for _ in range(2):
        _due_again(work_db)
        results.append(run_std(["release", "daily"], env, extra_env={PSL_SEAM: seam}))
        gets.append(remote.count("GET"))
    return results, gets


def _reported_or_ok(results: list[Any]) -> None:
    for n, r in enumerate(results, 1):
        text = _out(r)
        failed = [ln for ln in text.splitlines() if "psl" in ln and "fail" in ln.lower()]
        # step 5: a source that fails is reported by name with a non-zero exit; else exit 0
        assert (r.returncode == 0) != bool(failed), (
            f"run {n}: exit {r.returncode} and failed lines {failed}:\n{text[-2000:]}"
        )


def test_P3_S01_X08_validated_release_is_not_downloaded_again_on_every_run(
    psl_world: tuple[Path, Path, WorkDb, str],
) -> None:
    env, data_dir, work_db, ref_admin_url = psl_world
    with Remote({PSL_PATH: (200, {"ETag": '"p1"'}, PSL_BODY)}) as remote:
        seam = remote.url(PSL_PATH)
        for version in (V1, V2):  # the second release of psl stays `validated` (apply is P3-S04)
            _owner(env, ["fetch", "--source", "psl", "--version", version], seam)
            _owner(env, ["load", "--source", "psl", "--version", version], seam)
        assert _releases(ref_admin_url, "psl") == [(V1, "active"), (V2, "validated")], (
            f"setup: psl releases {_releases(ref_admin_url, 'psl')}"
        )
        after_setup = remote.count("GET")
        assert after_setup == 2, f"setup: {after_setup} GET requests, expected 2 (one per fetch)"
        results, gets = _two_due_runs(env, work_db, seam, remote)

    # F8: the remote did not change and the newest release waits for apply: no new download
    assert gets == [after_setup, after_setup], (
        f"GET requests after the setup and after run 1 and 2: {after_setup}, {gets}: a release "
        "that is fetched and validated is downloaded again by the daily job"
    )
    assert _folders(data_dir, "psl") == [V1, V2], (
        f"release folders of psl {_folders(data_dir, 'psl')}, expected only {[V1, V2]}: the job "
        "fetched a new release under another version"
    )
    assert _releases(ref_admin_url, "psl") == [(V1, "active"), (V2, "validated")], (
        f"psl releases after two runs: {_releases(ref_admin_url, 'psl')}, expected the two of "
        "the setup unchanged"
    )
    _reported_or_ok(results)


def test_P3_S01_X09_fetched_never_loaded_release_is_loaded_not_downloaded_again(
    psl_world: tuple[Path, Path, WorkDb, str],
) -> None:
    env, data_dir, work_db, ref_admin_url = psl_world
    with Remote({PSL_PATH: (200, {"ETag": '"p1"'}, PSL_BODY)}) as remote:
        seam = remote.url(PSL_PATH)
        _owner(env, ["fetch", "--source", "psl", "--version", V1], seam)  # fetched, never loaded
        assert _releases(ref_admin_url, "psl") == [], "setup: psl is already in stdref"
        assert remote.count("GET") == 1, f"setup: {remote.count('GET')} GET requests, expected 1"
        results, gets = _two_due_runs(env, work_db, seam, remote)

    # F8: the job loads the release it found on disk, with no second download
    assert gets == [1, 1], (
        f"GET requests after run 1 and 2: {gets}, expected the one of the setup only: the job "
        "downloads a fetched release again instead of loading it"
    )
    assert _folders(data_dir, "psl") == [V1], (
        f"release folders of psl {_folders(data_dir, 'psl')}, expected only {[V1]}: the version "
        "of the release changed with the day"
    )
    assert _releases(ref_admin_url, "psl") == [(V1, "active")], (
        f"psl in stdref after two runs: {_releases(ref_admin_url, 'psl')}, expected {V1} active "
        "(the first release of an authority; loaded once, not again)"
    )
    for n, r in enumerate(results, 1):
        assert r.returncode == 0, f"run {n} exited {r.returncode}:\n{_out(r)[-2000:]}"


def test_P3_S01_X10_validated_release_is_not_restaged_or_re_evented(
    psl_world: tuple[Path, Path, WorkDb, str],
) -> None:
    """F11 (REDTEAM round 3): a release that waits for apply (P3-S04) is loaded, not pending. The
    plan (step 4) stages and validates it once; a later due run with an unchanged remote does
    nothing to it: no new decision event, `changed = false`."""
    env, _data_dir, work_db, ref_admin_url = psl_world
    with Remote({PSL_PATH: (200, {"ETag": '"p1"'}, PSL_BODY)}) as remote:
        seam = remote.url(PSL_PATH)
        for version in (V1, V2):
            _owner(env, ["fetch", "--source", "psl", "--version", version], seam)
            _owner(env, ["load", "--source", "psl", "--version", version], seam)
        assert _releases(ref_admin_url, "psl") == [(V1, "active"), (V2, "validated")], (
            f"setup: psl releases {_releases(ref_admin_url, 'psl')}"
        )
        with work_conn(work_db) as conn:
            row = conn.execute(
                "SELECT count(*) FROM work.decision_event WHERE action LIKE 'release.%'"
            ).fetchone()
        assert row is not None
        events_after_setup = row[0]
        since = utc_now()
        results, _gets = _two_due_runs(env, work_db, seam, remote)

    with work_conn(work_db) as conn:
        row = conn.execute(
            "SELECT count(*) FROM work.decision_event WHERE action LIKE 'release.%'"
        ).fetchone()
        checks = conn.execute(
            "SELECT changed FROM work.release_check WHERE source = 'psl' AND checked_at > %s",
            (since,),
        ).fetchall()
    assert row is not None
    assert row[0] == events_after_setup, (
        f"release.* events: {events_after_setup} after the setup, {row[0]} after two due runs: "
        "the job staged and validated the waiting release again"
    )
    # the due rows of the runs: `_due_again` deletes the earlier row, so only run 2's row remains
    assert checks == [(False,)], (
        f"release_check rows of psl after run 2: {checks}, expected one row with changed false: "
        "the remote did not change and the release on disk is already loaded"
    )
    assert _releases(ref_admin_url, "psl") == [(V1, "active"), (V2, "validated")]
    for n, r in enumerate(results, 1):
        assert r.returncode == 0, f"run {n} exited {r.returncode}:\n{_out(r)[-2000:]}"
