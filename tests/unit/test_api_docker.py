"""P3-S13 (7): the docker deliverables — api image + compose service + never-pull coverage.

What the machine checks here (the running container smoke is evidence/P3-S13, not a unit
test): the compose file of the repo stack really carries the `std-api` service with the
three STD_WEB_* knobs, its URLs point at the compose-network refdb (never a hard-coded
host), it depends on refdb, and its image is pinned — so `std up`'s image pre-check lists
it and the OFFLINE-SAFE rule keeps holding (missing image -> docker-load Fix, never pull).
"""

from __future__ import annotations

from pathlib import Path

import yaml

from standard.ops.startup import STACK_DEFAULT, docker_images

REPO = Path(__file__).resolve().parents[2]
COMPOSE = REPO / "docker" / "refdb" / "compose.yml"
DOCKERFILE = REPO / "docker" / "api" / "Dockerfile"


def _services() -> dict:
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]


def test_api_service_joins_the_refdb_stack() -> None:
    services = _services()
    assert "std-api" in services, sorted(services)
    api = services["std-api"]
    assert "refdb" in api["depends_on"], api["depends_on"]
    assert api["restart"] == "unless-stopped"


def test_api_image_is_pinned_and_built_from_the_repo() -> None:
    api = _services()["std-api"]
    image = api["image"]
    assert image.startswith("std-api:"), image
    repo, _, tag = image.partition(":")
    assert repo == "std-api" and tag not in ("", "latest"), f"image must be tagged: {image}"
    build = api["build"]
    dockerfile = build["dockerfile"] if isinstance(build, dict) else build
    assert (REPO / dockerfile).is_file()


def test_the_api_image_is_pre_checked_by_std_up() -> None:
    """The OFFLINE-SAFE net: `std up` inspects every image of the stack before starting, so
    a missing std-api image fails with the docker-load Fix instead of pulling."""
    images = docker_images(STACK_DEFAULT)
    assert any(img.startswith("std-api:") or "std-api" in img for img in images), images


def test_web_knobs_read_the_env_and_the_urls_read_the_network() -> None:
    env = _services()["std-api"]["environment"]
    assert "STD_WEB_TOKEN" in env and "STD_WEB_BIND" in env and "STD_WEB_PORT" in env
    for key in ("STD_REF_URL", "STD_WORK_URL"):
        assert "refdb:5432" in env[key], (key, env[key])
        assert "127.0.0.1" not in env[key]
    ports = _services()["std-api"]["ports"]
    assert len(ports) == 1 and "8000" in ports[0]


def test_dockerfile_pins_a_digest_base() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    froms = [ln for ln in text.splitlines() if ln.startswith("FROM ")]
    assert froms, "no FROM"
    assert all("@sha256:" in ln for ln in froms), "every FROM must pin a digest"
    assert "uv sync --frozen" in text  # the lockfile is the source of truth, offline
