"""Unit tests of standard.config: the rules of 02 §3 that the contract tests T01-T03 only touch."""

from __future__ import annotations

import contextlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from standard.config import (
    ConfigError,
    Settings,
    check_env_file_mode,
    check_source_kind,
    collect_sources,
)

URLS = {
    "STD_ADMIN_URL": "postgresql://std_admin:adminpw@127.0.0.1:5433/postgres",
    "STD_REF_URL": "postgresql://std_app:refpw@127.0.0.1:5433/stdref",
    "STD_WORK_URL": "postgresql://std_app:workpw@127.0.0.1:5433/stdwork",
}


def block(name: str, **over: str) -> dict[str, str]:
    values = {
        "KIND": "postgres",
        "HOST": "db.example.org",
        "PORT": "5432",
        "DATABASE": "sales",
        "USER": "reader",
        "PASSWORD": "pw-" + name.lower(),
    }
    values.update(over)
    return {f"SRC_{name}_{k}": v for k, v in values.items()}


def load(folder: Path, values: dict[str, str], mode: int = 0o600) -> Settings:
    path = folder / ".env"
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    path.chmod(mode)
    with contextlib.chdir(folder):
        return Settings()


def test_defaults_and_empty_values_count_as_not_set(tmp_path: Path) -> None:
    s = load(tmp_path, {**URLS, "STD_GPU_MAX_RETRIES": "", "STD_DATA_DIR": ""})

    assert s.std_data_dir is None
    assert s.std_gpu_max_retries == 5
    assert s.std_gpu_max_concurrency == 4
    assert s.std_gpu_connect_timeout_s == 5
    assert s.std_gpu_read_timeout_s == 120
    assert s.std_argilla_url == "http://127.0.0.1:6900"
    assert s.std_argilla_workspace == "standard"
    assert s.std_libpostal_url == "http://127.0.0.1:8090"
    assert s.sources == {}


def test_values_are_read_with_their_types(tmp_path: Path) -> None:
    s = load(
        tmp_path,
        {
            **URLS,
            "STD_DATA_DIR": "/data/std",
            "STD_GPU_READ_TIMEOUT_S": "2.5",
            "STD_GPU_MAX_CONCURRENCY": "7",
            "STD_GPU_API_KEY": "key-123",
        },
    )

    assert s.std_data_dir == Path("/data/std")
    assert s.std_gpu_read_timeout_s == 2.5
    assert s.std_gpu_max_concurrency == 7
    assert s.std_gpu_api_key.get_secret_value() == "key-123"
    assert s.std_ref_url.get_secret_value() == URLS["STD_REF_URL"]


def test_source_block_fields_and_name_with_underscores(tmp_path: Path) -> None:
    values = {**URLS, **block("MY_DB", KIND="clickhouse", PORT="8443", SECURE="true")}
    s = load(tmp_path, values)

    src = s.sources["my_db"]
    assert (src.kind, src.host, src.port, src.database, src.user) == (
        "clickhouse",
        "db.example.org",
        8443,
        "sales",
        "reader",
    )
    assert src.secure is True
    assert src.password.get_secret_value() == "pw-my_db"
    assert set(s.sources) == {"my_db"}


def test_secure_defaults_to_false(tmp_path: Path) -> None:
    s = load(tmp_path, {**URLS, **block("A")})

    assert s.sources["a"].secure is False


def test_a_block_without_kind_is_not_a_source(tmp_path: Path) -> None:
    values = {**URLS, **block("A"), "SRC_B_HOST": "h", "SRC_B_PORT": "1"}

    assert set(load(tmp_path, values).sources) == {"a"}


def test_incomplete_block_names_the_field_and_hides_secrets(tmp_path: Path) -> None:
    values = {**URLS, **block("A")}
    del values["SRC_A_HOST"]

    with pytest.raises(ValidationError) as excinfo:
        load(tmp_path, values)

    text = str(excinfo.value)
    assert "sources.a.host" in text
    assert "pw-a" not in text
    assert "adminpw" not in text


def test_unknown_kind_message_says_how_to_fix(tmp_path: Path) -> None:
    with pytest.raises(ValidationError) as excinfo:
        load(tmp_path, {**URLS, **block("X", KIND="oracle")})

    text = str(excinfo.value)
    assert "must be one of: postgres, clickhouse" in text
    assert "Fix the kind of this block in .env" in text
    assert "pw-x" not in text


def test_missing_reference_url_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ValidationError) as excinfo:
        load(tmp_path, {"STD_ADMIN_URL": URLS["STD_ADMIN_URL"]})

    assert "std_ref_url" in str(excinfo.value)
    assert "adminpw" not in str(excinfo.value)


def test_unrelated_env_keys_do_not_reach_repr(tmp_path: Path) -> None:
    s = load(tmp_path, {**URLS, "SOME_OTHER_TOKEN": "leaky-value-1"})

    assert "leaky-value-1" not in repr(s)
    assert "some_other_token" not in repr(s)
    assert s.model_extra == {}


def test_repr_hides_every_secret(tmp_path: Path) -> None:
    s = load(tmp_path, {**URLS, **block("A"), "STD_GPU_API_KEY": "key-123"})

    text = repr(s)
    for secret in ("adminpw", "refpw", "workpw", "pw-a", "key-123"):
        assert secret not in text


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o660, 0o666, 0o400, 0o700, 0o601])
def test_any_mode_but_600_is_refused_with_the_fix(tmp_path: Path, mode: int) -> None:
    with pytest.raises(ConfigError) as excinfo:
        load(tmp_path, URLS, mode)

    message = str(excinfo.value)
    assert f"mode {mode:03o}" in message
    assert "Fix: chmod 600 .env" in message


def test_missing_env_file_is_not_an_error(tmp_path: Path) -> None:
    check_env_file_mode(tmp_path / ".env")

    with contextlib.chdir(tmp_path), pytest.raises(ValidationError):
        Settings()  # no file: the required URLs are missing, but the mode check did not fail


@pytest.mark.parametrize("kind", ["postgres", "clickhouse"])
def test_check_source_kind_passes_known_kinds_through(kind: str) -> None:
    assert check_source_kind(kind) == kind


@pytest.mark.parametrize("kind", ["oracle", "Postgres", "", None, 5])
def test_check_source_kind_refuses_others_naming_the_allowed_kinds(kind: object) -> None:
    with pytest.raises(ValueError, match=r"must be one of: postgres, clickhouse\.") as excinfo:
        check_source_kind(kind)

    assert str(excinfo.value).endswith("Fix the kind of this block in .env.")


def test_collect_sources_groups_keys_by_name_and_keeps_only_fields() -> None:
    data = {
        "std_ref_url": "u",
        "src_a_kind": "postgres",
        "src_a_host": "h",
        "src_my_db_kind": "clickhouse",
        "src_my_db_user": "x",
        "src_my_db_password": "p",
        "src_orphan_host": "h",
        "some_other_token": "t",
        "sources": {"injected": {"kind": "postgres"}},
    }

    out = collect_sources(data, {"std_ref_url", "sources"})

    assert out == {
        "std_ref_url": "u",
        "sources": {
            "a": {"kind": "postgres", "host": "h"},
            "my_db": {"kind": "clickhouse", "user": "x", "password": "p"},
        },
    }


def test_collect_sources_ignores_keys_that_only_look_like_blocks() -> None:
    data = {"src_a_other": "x", "xsrc_a_kind": "postgres", "src__kind": "postgres", "src_kind": "p"}

    assert collect_sources(data, set()) == {"sources": {}}


def test_collect_sources_does_not_change_its_input() -> None:
    data = {"src_a_kind": "postgres", "std_ref_url": "u"}

    collect_sources(data, {"std_ref_url"})

    assert data == {"src_a_kind": "postgres", "std_ref_url": "u"}


@pytest.mark.parametrize("value", ["0", "-1"])
def test_gpu_concurrency_below_one_is_refused_with_a_fix(tmp_path: Path, value: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        load(tmp_path, {**URLS, "STD_GPU_MAX_CONCURRENCY": value})

    text = str(excinfo.value)
    assert "STD_GPU_MAX_CONCURRENCY must be at least 1" in text
    assert "Fix:" in text
