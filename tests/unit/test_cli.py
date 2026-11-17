"""Unit tests of standard.cli: the command table, the placeholder exit code and secret redaction."""

from __future__ import annotations

import contextlib
from pathlib import Path

import pytest
from pydantic import SecretStr

from standard.cli import EXIT_NOT_IMPLEMENTED, PLANNED, build_parser, main, redact
from standard.config import Settings


def make_settings(folder: Path) -> Settings:
    (folder / ".env").write_text(
        "STD_ADMIN_URL=postgresql://admin:adminpw@h:1/postgres\n"
        "STD_REF_URL=postgresql://app:refpw@h:1/stdref\n"
        "STD_WORK_URL=postgresql://app:workpw@h:1/stdwork\n"
        "STD_GPU_API_KEY=gpukey\n"
        "SRC_A_KIND=postgres\nSRC_A_HOST=h\nSRC_A_PORT=1\nSRC_A_DATABASE=d\n"
        "SRC_A_USER=u\nSRC_A_PASSWORD=srcpw\n",
        encoding="utf-8",
    )
    (folder / ".env").chmod(0o600)
    with contextlib.chdir(folder):
        return Settings()


def test_redact_removes_every_secret_and_keeps_the_rest(tmp_path: Path) -> None:
    s = make_settings(tmp_path)
    text = "a adminpw b refpw c workpw d gpukey e srcpw f postgresql://app:refpw@h:1/stdref g"

    out = redact(text, s)

    for secret in ("adminpw", "refpw", "workpw", "gpukey", "srcpw", "postgresql://"):
        assert secret not in out
    assert out.startswith("a *** b *** c *** d *** e *** f ")
    assert out.endswith(" g")


def test_every_planned_command_parses() -> None:
    parser = build_parser()
    for group, commands in PLANNED.items():
        for command in commands or (None,):
            argv = [group] + ([command] if command else [])
            assert parser.parse_args(argv).group == group


@pytest.mark.parametrize(
    "argv",
    [
        ["bench", "report"],
        ["run", "--db", "x"],
        ["entity", "at", "--entity", "1"],  # P3-S05, P3-S06 built merge and split; `at` is P3-S07
    ],
)
def test_unbuilt_commands_exit_2(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    code = main(argv)

    assert code == EXIT_NOT_IMPLEMENTED == 2
    assert "not implemented in this version" in capsys.readouterr().out


def test_unknown_command_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["nonsense"])

    assert excinfo.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


# RT-OWN-13: hostile STD_REF_URL values. Each secret must reach neither stdout nor stderr,
# also when redact() meets a URL that urlsplit refuses.
CANARY = "sEcr3tPw9"  # a distinctive test value
HOSTILE_REF_URLS = [
    f"postgresql://u:{CANARY}@127.0.0.1:notaport/db",
    f"postgresql://u:{CANARY}@127.0.0.1:99999/db",
    f"postgresql://u:{CANARY}%zz@127.0.0.1:1/db",
    f"postgresql://u:{CANARY}@[::1/db",
    f"postgresql://u:{CANARY}@::1]/db",
    f"postgresql://u:{CANARY}@x@127.0.0.1:1/db",
    f"postgresql://u:{CANARY}/x@127.0.0.1:1/db",
    f"postgresql://u@127.0.0.1:1/db?password={CANARY}",
    f"postgresql://u@127.0.0.1:1/db?password={CANARY}&sslmode=bogus",
    f"postgresql://u:{CANARY}@127.0.0.1:1/db?sslmode=bogus",
    f"foo://u:{CANARY}@127.0.0.1:1/db",
    f"host=127.0.0.1 port=1 password={CANARY} bogus=1",
    f"host=127.0.0.1 port=1 password='{CANARY} zz",
    f"host=127.0.0.1 port=notaport password={CANARY}",
]


# Round 2 of RT-OWN-13: a password with a space or a raw `@` must not leak, whole or in part.
HALF_A, HALF_B = "sEcrPartA7", "sEcrPartB8"  # distinctive test values
SPLIT_REF_URLS = [
    f"postgresql://u:{HALF_A} {HALF_B}@127.0.0.1:1/db",
    f"postgresql://u:{HALF_A}@{HALF_B}@127.0.0.1:1/db",
    f"postgresql://u:{HALF_A}\t{HALF_B}@127.0.0.1:1/db",
    f"host=127.0.0.1 port=1 password={HALF_A} {HALF_B}",
    f"host=127.0.0.1 port=1 password='{HALF_A} {HALF_B}'",
]


@pytest.mark.parametrize("ref_url", SPLIT_REF_URLS)
def test_db_status_verbose_never_prints_part_of_the_secret(
    ref_url: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / ".env").write_text(
        f"STD_ADMIN_URL=postgresql://a:adminpw@h:1/postgres\nSTD_REF_URL={ref_url}\n"
        "STD_WORK_URL=postgresql://a:workpw@h:1/stdwork\n",
        encoding="utf-8",
    )
    (tmp_path / ".env").chmod(0o600)
    with contextlib.chdir(tmp_path):
        code = main(["db", "status", "--verbose"])

    out, err = capsys.readouterr()
    seen = out + err
    assert code == 1
    assert "detail:" in err
    assert HALF_A not in seen
    assert HALF_B not in seen


@pytest.mark.parametrize("ref_url", HOSTILE_REF_URLS)
def test_db_status_verbose_never_prints_the_secret(
    ref_url: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / ".env").write_text(
        "STD_ADMIN_URL=postgresql://a:adminpw@h:1/postgres\n"
        f"STD_REF_URL={ref_url}\n"
        "STD_WORK_URL=postgresql://a:workpw@h:1/stdwork\n",
        encoding="utf-8",
    )
    (tmp_path / ".env").chmod(0o600)
    with contextlib.chdir(tmp_path):
        code = main(["db", "status", "--verbose"])

    seen = capsys.readouterr()
    assert code == 1
    assert CANARY not in seen.out + seen.err


@pytest.mark.parametrize("ref_url", HOSTILE_REF_URLS)
def test_redact_never_raises_and_removes_the_secret(ref_url: str, tmp_path: Path) -> None:
    s = make_settings(tmp_path)
    s = s.model_copy(update={"std_ref_url": SecretStr(ref_url)})

    out = redact(f'invalid connection string: "{ref_url}"', s)

    assert CANARY not in out


def test_db_migrate_connect_failure_is_one_line_with_the_fix(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    make_settings(tmp_path)
    with contextlib.chdir(tmp_path):
        code = main(["db", "migrate", "--target", "stdwork"])

    out, err = capsys.readouterr()
    assert code == 1
    assert out == ""
    assert err.count("\n") == 1
    assert "Fix:" in err
    assert "adminpw" not in err
