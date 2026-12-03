"""Settings from `.env` (02-stack-and-layout.md §3).

`Settings()` reads `.env` from the working directory. It refuses a `.env` that group or others
can read (§3.1) and finds the input-database blocks `SRC_<NAME>_*` (design.md D2).
Secrets are `SecretStr`: they never appear in `repr()` or in error messages (§3.2).
"""

from __future__ import annotations

import re
import stat
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(".env")
SOURCE_KINDS = ("postgres", "clickhouse")
# NAME = [A-Z0-9_]+ (02 §3.2). The settings sources lower-case every key, and the field names are
# fixed words, so NAME ends before the field name.
# Lazy NAME: `SRC_X_DICT_PASSWORD` is the `dict_password` of block X, not the `password` of block
# `X_DICT` (ponytail: a block named `<x>_dict` must not use the key `PASSWORD`).
_SRC_KEY = re.compile(
    r"^src_([a-z0-9_]+?)_(kind|host|port|database|user|password|secure|dict_password)$"
)


class ConfigError(ValueError):
    """A `.env` problem. The message says how to fix it (J11)."""


class SourceDbSettings(BaseModel):
    """One input database: the block `SRC_<NAME>_*` of `.env`."""

    model_config = ConfigDict(hide_input_in_errors=True)

    kind: Literal["postgres", "clickhouse"]
    host: str
    port: int
    database: str
    user: str
    password: SecretStr
    secure: bool = False  # clickhouse: https
    dict_password: SecretStr | None = None  # clickhouse mode W: password of `std_dict` (P1-S08)

    @field_validator("kind", mode="before")
    @classmethod
    def _known_kind(cls, value: object) -> object:
        return check_source_kind(value)


class Settings(BaseSettings):
    """Every key of `.env.example` (02 §3.2). Empty values count as not set."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_ignore_empty=True,
        extra="allow",  # the dotenv source hands over the SRC_* keys as extras
        hide_input_in_errors=True,
    )

    # paths
    std_data_dir: Path | None = None
    backup_dir: Path | None = None
    std_backup_lock_wait_s: int = Field(3600, ge=1)  # P3-S09: a starting value
    # #285 item 9: the ONE shared advisory-lock wait (`db/lockwait.py`); backup keeps its own key
    std_lock_wait_s: int = Field(60, ge=1)
    # reference server; the URLs carry passwords
    std_admin_url: SecretStr
    std_ref_url: SecretStr
    std_work_url: SecretStr
    std_ref_reader_password: SecretStr = SecretStr("")
    # input databases, key = NAME in lower case
    sources: dict[str, SourceDbSettings] = {}
    # GPU endpoint
    std_gpu_api_key: SecretStr = SecretStr("")
    std_embed_url: str = ""
    std_embed_model: str = ""
    std_rerank_url: str = ""
    std_rerank_model: str = ""
    std_decision_url: str = ""
    std_decision_model: str = ""
    std_llm_url: str = ""
    std_llm_model: str = ""
    std_gpu_connect_timeout_s: float = 5
    std_gpu_read_timeout_s: float = 120
    std_gpu_max_retries: int = 5
    std_gpu_max_concurrency: int = 4
    std_tier3_max_tool_calls: int = 10  # P2-S06: a starting value, measured in P2-S09
    std_log_prompts: bool = False  # P2-S06: with 1, `std run` logs every model request on stderr
    # review (Argilla)
    std_argilla_url: str = "http://127.0.0.1:6900"
    std_argilla_api_key: SecretStr = SecretStr("")
    std_argilla_workspace: str = "standard"
    # libpostal
    std_libpostal_url: str = "http://127.0.0.1:8090"
    # ground truth (read only)
    std_ground_truth_dir: Path | None = None

    def __init__(self, **values: Any) -> None:
        check_env_file_mode(ENV_FILE)
        super().__init__(**values)

    @field_validator("std_gpu_max_concurrency")
    @classmethod
    def _concurrency_at_least_one(cls, value: int) -> int:
        if value < 1:  # a semaphore of 0 would wait forever
            raise ValueError(
                "STD_GPU_MAX_CONCURRENCY must be at least 1. Fix: set it to 1 or more in .env"
            )
        return value

    @model_validator(mode="before")
    @classmethod
    def _collect_sources(cls, data: dict[str, Any]) -> dict[str, Any]:
        return collect_sources(data, set(cls.model_fields))


def check_source_kind(value: object) -> object:
    """Pass a known kind through; refuse any other with the allowed kinds named."""
    if value not in SOURCE_KINDS:
        raise ValueError(
            f"SRC_<NAME>_KIND must be one of: {', '.join(SOURCE_KINDS)}. "
            "Fix the kind of this block in .env."
        )
    return value


# ponytail: SRC_* blocks come from the .env file only, not from the process environment.
def collect_sources(data: dict[str, Any], fields: set[str]) -> dict[str, Any]:
    """Turn the lower-cased `src_<name>_<field>` keys into `sources`, and drop unknown keys.

    A block counts only if it has a `kind` (D2). Dropping every key that is not a field keeps
    unrelated `.env` keys out of `repr()` and error messages.
    """
    blocks: dict[str, dict[str, Any]] = {}
    for key, value in data.items():
        if match := _SRC_KEY.match(key):
            blocks.setdefault(match[1], {})[match[2]] = value
    known = {k: v for k, v in data.items() if k in fields}
    known["sources"] = {name: block for name, block in blocks.items() if "kind" in block}
    return known


def check_env_file_mode(path: Path) -> None:
    """Refuse an existing `.env` whose mode is not 600 (02 §3.1)."""
    if not path.exists():
        return
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode != 0o600:
        raise ConfigError(
            f"{path} has mode {mode:03o}, but it holds secrets and must be 600. "
            f"Fix: chmod 600 {path}"
        )
