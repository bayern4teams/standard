"""P0-S12 contract tests T05-T07, T09, T10: the vocabulary loader `std vocab load --file F` and its
owner approval (10-phase-0.md P0-S12, gate G-VOCAB; 02 §4; 90-owner-actions.md §1).

Each test runs against a fresh migrated stdref (`p0_s07_refdata.fresh_stdref`) and the test's own
`work_db`, where the approvals the test records live. An approval is the owner-only
`std vocab approve --file F --actor-type human`, run under a pseudo-terminal with the typed
confirmation `approve vocab <sha256>` (#221, `p0_s12_refdata.approve_vocab`). Generated YAML
files hold random items in the P0-S12 item format. T06 also loads the owner's list
`docs/vocab/seniority-function.yaml` (G-VOCAB): until the owner approves it, T06 fails on its
absence (deferral class "Owner gate", 60-cloud-run.md §5).
"""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path
from random import Random

from contract.p0_s07.p0_s07_refdata import (
    cip_rows,
    fresh_stdref,
    load_first,
    out,
    write_cip_release,
)
from p0_s12_refdata import (
    APPROVAL_MISSING,
    VOCAB_AUTHORITY,
    VOCAB_FILE,
    active_records,
    approve_or_fail,
    check_items_loaded,
    concepts_of,
    gen_vocab,
    read_vocab,
    vocab_load,
    write_vocab,
)
from support.containers import PgServer, WorkDb
from support.gen import rand_name


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _actor(rng: Random) -> str:
    return f"test-owner-{rng.getrandbits(32):08x}"


# --------------------------------------------------------------------------- T05


def test_P0_S12_T05_vocab_load_without_approval_of_the_same_sha256_fails(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    items = gen_vocab(rng, rng.randint(3, 8))
    path = write_vocab(tmp_path / "vocab" / "list.yaml", items)
    (tmp_path / "data").mkdir()

    with fresh_stdref(refdb, work_db, tmp_path / "env", tmp_path / "data") as (env, ref_url):
        # No vocab.approve event at all.
        r = vocab_load(env, path)
        loaded_none = concepts_of(ref_url, VOCAB_AUTHORITY)
        assert r.returncode != 0, f"`std vocab load` without any approval exited 0:\n{out(r)}"
        assert APPROVAL_MISSING in out(r), (
            f"`std vocab load` without any approval did not say {APPROVAL_MISSING!r}:\n"
            f"{out(r)[-2000:]}"
        )
        assert loaded_none == [], f"{len(loaded_none)} std_vocab concepts loaded without approval"

        # An approval of the file, then the file changes: the event is for another SHA-256.
        approve_or_fail(env, work_db, path, _sha256(path), _actor(rng))
        changed = copy.deepcopy(items)
        target = rng.choice(changed)
        target["definition"] = rand_name(rng) + " " + target["definition"]
        write_vocab(path, changed)
        r = vocab_load(env, path)
        loaded_changed = concepts_of(ref_url, VOCAB_AUTHORITY)

    assert r.returncode != 0, (
        f"`std vocab load` of a file changed after its approval exited 0:\n{out(r)[-2000:]}"
    )
    assert APPROVAL_MISSING in out(r), (
        f"`std vocab load` of a file changed after its approval did not say "
        f"{APPROVAL_MISSING!r}:\n{out(r)[-2000:]}"
    )
    assert loaded_changed == [], (
        f"{len(loaded_changed)} std_vocab concepts loaded from a file whose SHA-256 is not approved"
    )


# --------------------------------------------------------------------------- T06


def test_P0_S12_T06_approved_yaml_items_exist_as_concepts_with_their_names(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    # A generated list first: approval, load, every item a concept with its names.
    items = gen_vocab(rng, rng.randint(5, 12))
    path = write_vocab(tmp_path / "vocab" / "list.yaml", items)
    assert read_vocab(path) == items
    (tmp_path / "data").mkdir()
    (tmp_path / "data-owner").mkdir()
    with fresh_stdref(refdb, work_db, tmp_path / "env", tmp_path / "data") as (env, ref_url):
        approve_or_fail(env, work_db, path, _sha256(path), _actor(rng))
        r = vocab_load(env, path)
        assert r.returncode == 0, (
            f"`std vocab load` of an approved file exited {r.returncode}:\n{out(r)[-3000:]}"
        )
        check_items_loaded(ref_url, items, "the generated list")

    # Then the owner's list (G-VOCAB): it exists only after handoff 03 and the owner's approval.
    assert VOCAB_FILE.is_file(), (
        f"G-VOCAB: {VOCAB_FILE.relative_to(VOCAB_FILE.parents[2])} missing: the owner runs "
        "handoff 03 and approves the list with `std vocab approve --file "
        "docs/vocab/seniority-function.yaml` (90-owner-actions.md §1)"
    )
    owner_items = read_vocab(VOCAB_FILE)
    with fresh_stdref(refdb, work_db, tmp_path / "env-owner", tmp_path / "data-owner") as (
        env,
        ref_url,
    ):
        approve_or_fail(env, work_db, VOCAB_FILE, _sha256(VOCAB_FILE), _actor(rng))
        r = vocab_load(env, VOCAB_FILE)
        assert r.returncode == 0, (
            f"`std vocab load --file {VOCAB_FILE.name}` exited {r.returncode}:\n{out(r)[-3000:]}"
        )
        check_items_loaded(ref_url, owner_items, VOCAB_FILE.name)


# --------------------------------------------------------------------------- T07


def test_P0_S12_T07_duplicate_item_id_rejected(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    items = gen_vocab(rng, rng.randint(3, 8))
    dup = copy.deepcopy(rng.choice(items))
    dup["label_en"] = rand_name(rng)  # another item under an existing id
    dup["definition"] = rand_name(rng)
    with_dup = copy.deepcopy(items)
    with_dup.insert(rng.randint(0, len(with_dup)), dup)
    bad = write_vocab(tmp_path / "vocab" / "duplicate.yaml", with_dup)
    good = write_vocab(tmp_path / "vocab" / "unique.yaml", items)
    (tmp_path / "data").mkdir()

    with fresh_stdref(refdb, work_db, tmp_path / "env", tmp_path / "data") as (env, ref_url):
        # #264: `std vocab approve` only records the file's SHA-256, so the approval of the file
        # with the duplicate id succeeds; the load validates the items.
        approve_or_fail(env, work_db, bad, _sha256(bad), _actor(rng))
        r = vocab_load(env, bad)
        after_bad = concepts_of(ref_url, VOCAB_AUTHORITY)
        assert r.returncode != 0, (
            f"`std vocab load` of a file with the duplicate id {dup['id']} exited 0 (#224):\n"
            f"{out(r)[-2000:]}"
        )
        assert dup["id"] in out(r), (
            f"`std vocab load` of a file with a duplicate id did not name the id {dup['id']!r} "
            f"(#224):\n{out(r)[-2000:]}"
        )
        assert after_bad == [], (
            f"{len(after_bad)} std_vocab concepts loaded from a file with the duplicate id "
            f"{dup['id']} (exit {r.returncode}):\n{out(r)[-2000:]}"
        )

        # The same items without the duplicate load (the rejection is the duplicate's).
        approve_or_fail(env, work_db, good, _sha256(good), _actor(rng))
        r = vocab_load(env, good)
        assert r.returncode == 0, (
            f"`std vocab load` of the same items without the duplicate exited {r.returncode}:\n"
            f"{out(r)[-3000:]}"
        )
        check_items_loaded(ref_url, items, "the list without the duplicate")


# --------------------------------------------------------------------------- T09


def test_P0_S12_T09_maps_to_target_not_loaded_fails_naming_it(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    # The targets live in a generated cip2020 release, which `std refdata load` loads (P0-S07).
    rows = cip_rows(rng)
    codes = [row["CIPCode"] for row in rows]
    cip_version = f"2020-t{rng.getrandbits(32):08x}"
    data_dir = tmp_path / "data"
    write_cip_release(data_dir, cip_version, rows)
    # CIP families run 01..60 in the generated rows: a family 61..99 code is no loaded concept.
    absent = f"{rng.randint(61, 99)}.{rng.randint(0, 99):02d}{rng.randint(1, 99):02d}"
    assert absent not in codes

    items = gen_vocab(rng, rng.randint(3, 8))
    for item in items:  # valid targets on every item, so the one missing target decides
        item["maps_to"] = [{"authority": "cip2020", "external_id": rng.choice(codes)}]
    good = write_vocab(tmp_path / "vocab" / "good.yaml", items)
    broken = copy.deepcopy(items)
    broken[rng.randrange(len(broken))]["maps_to"].append(
        {"authority": "cip2020", "external_id": absent}
    )
    bad = write_vocab(tmp_path / "vocab" / "missing-target.yaml", broken)

    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        load_first(env, ref_url, "cip2020", cip_version)
        approve_or_fail(env, work_db, bad, _sha256(bad), _actor(rng))
        r = vocab_load(env, bad)
        after_bad = concepts_of(ref_url, VOCAB_AUTHORITY)
        assert r.returncode != 0, (
            f"`std vocab load` of a file whose maps_to target cip2020/{absent} is not a loaded "
            f"concept exited 0 (#222):\n{out(r)[-2000:]}"
        )
        assert absent in out(r), (
            f"`std vocab load` did not name the missing maps_to target {absent!r} (#222):\n"
            f"{out(r)[-2000:]}"
        )
        # Lead default 2026-11-08 (P0-S12-Q 2): a failed load is all-or-nothing, like T07.
        assert after_bad == [], (
            f"{len(after_bad)} std_vocab concepts loaded from a file with the missing maps_to "
            f"target {absent} (exit {r.returncode}):\n{out(r)[-2000:]}"
        )

        # The same items with only loaded targets load (the failure is the missing target's).
        approve_or_fail(env, work_db, good, _sha256(good), _actor(rng))
        r = vocab_load(env, good)
        assert r.returncode == 0, (
            f"`std vocab load` of a file whose maps_to targets are all loaded exited "
            f"{r.returncode}:\n{out(r)[-3000:]}"
        )
        check_items_loaded(ref_url, items, "the list with loaded maps_to targets")


# --------------------------------------------------------------------------- T10


def test_P0_S12_T10_loaded_concepts_store_their_definition(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    items = gen_vocab(rng, rng.randint(5, 12))
    path = write_vocab(tmp_path / "vocab" / "list.yaml", items)
    (tmp_path / "data").mkdir()
    with fresh_stdref(refdb, work_db, tmp_path / "env", tmp_path / "data") as (env, ref_url):
        approve_or_fail(env, work_db, path, _sha256(path), _actor(rng))
        r = vocab_load(env, path)
        assert r.returncode == 0, (
            f"`std vocab load` of an approved file exited {r.returncode}:\n{out(r)[-3000:]}"
        )
        stored = active_records(ref_url, VOCAB_AUTHORITY)

    missing = [i["id"] for i in items if i["id"] not in stored]
    assert not missing, f"{len(missing)} items are no concept, e.g. {missing[:5]}"
    for item in items:
        attrs = stored[item["id"]].get("attributes") or {}
        assert attrs.get("definition") == item["definition"], (
            f"concept {item['id']} does not store its definition {item['definition']!r} as "
            f"attributes['definition'] (#264); attributes: {attrs}"
        )
