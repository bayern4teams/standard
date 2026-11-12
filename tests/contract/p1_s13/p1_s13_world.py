"""Shared helpers of the P1-S13 contract tests (20-phase-1.md P1-S13, Argilla adapter, hardening,
XSS attack; design.md #70, #80, #105).

The plan names no function of `review/argilla_adapter.py`, so the tests fix the smallest surface
that the plan's text needs (evidence/P1-S13/progress.md, "Choices"):

    ArgillaAdapter(url=, api_key=, workspace=)
    .push_audit(entity_type, records) -> "std_audit_<type>"
    .push_review(entity_type, records, agent=None) -> "std_review_<type>"
    .pull(dataset_name) -> list of dicts (one per submitted response)

Every outcome is read back with the tests' own REST calls (`Rest`), as the Argilla server shows
it, never through the adapter (D1). Expected field texts come from `html.escape(text, quote=True)`
of the standard library (L2). Nothing here imports `standard.*` at module level (03 §2); the
adapter is imported inside the test bodies by `adapter()`.
"""

from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from support import gen
from support.containers import HttpService

READY_TIMEOUT_S = 300
HEADER = "X-Argilla-Api-Key"


def new_type() -> str:
    """A fresh entity type name (lower case letters and digits): datasets never collide."""
    return f"t{uuid.uuid4().hex[:10]}"


def escaped(text: str) -> str:
    """The plan's escaping rule: `html.escape(text, quote=True)`."""
    return html.escape(text, quote=True)


def adapter(argilla: HttpService) -> Any:
    """The adapter under test, on the session's Argilla stack. Imported here so that a missing
    module fails the test that needs it, not the collection (03 §2)."""
    from standard.review.argilla_adapter import ArgillaAdapter

    return ArgillaAdapter(
        url=argilla.url, api_key=argilla.api_key, workspace=argilla.env["WORKSPACE"]
    )


def utc(value: Any) -> datetime:
    """A timestamp from the adapter or REST (datetime or ISO string; naive means UTC)."""
    dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class Rest:
    """The Argilla REST API as the test's own client (urllib, JSON), authenticated by API key."""

    def __init__(self, svc: HttpService) -> None:
        self.url = svc.url
        self.key = svc.api_key
        self.workspace = svc.env["WORKSPACE"]
        self.admin_user = svc.env["USERNAME"]
        self.admin_password = svc.env["PASSWORD"]

    def call(
        self, method: str, path: str, body: Any = None, key: str | None = None
    ) -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(  # noqa: S310 (a loopback URL of the test's own stack)
            self.url + path,
            data=data,
            method=method,
            headers={HEADER: key or self.key, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
                raw = r.read()
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, raw.decode(errors="replace")

    def ok(self, method: str, path: str, body: Any = None, key: str | None = None) -> Any:
        status, payload = self.call(method, path, body, key)
        assert status in (200, 201), f"{method} {path}: HTTP {status}: {str(payload)[:500]}"
        return payload

    def wait_ready(self) -> None:
        deadline = time.monotonic() + READY_TIMEOUT_S
        status = 0
        while time.monotonic() < deadline:
            try:
                status, _ = self.call("GET", "/api/v1/me")
            except OSError:
                status = 0
            if status == 200:
                return
            time.sleep(2)
        pytest.fail(f"argilla: GET /api/v1/me gave {status} within {READY_TIMEOUT_S} s")

    def workspace_id(self) -> str:
        items = self.ok("GET", "/api/v1/me/workspaces")["items"]
        ids = [w["id"] for w in items if w["name"] == self.workspace]
        names = [w["name"] for w in items]
        assert ids, f"workspace {self.workspace!r} not found; workspaces: {names}"
        return str(ids[0])

    def new_user(self) -> dict[str, str]:
        """A fresh annotator in the workspace: id, username, password, api_key."""
        username = f"rev{uuid.uuid4().hex[:8]}"
        password = gen.secret()
        user = self.ok(
            "POST",
            "/api/v1/users",
            {"first_name": "Reviewer", "username": username, "password": password,
             "role": "annotator"},
        )  # fmt: skip
        self.ok("POST", f"/api/v1/workspaces/{self.workspace_id()}/users", {"user_id": user["id"]})
        return {
            "id": str(user["id"]),
            "username": username,
            "password": password,
            "api_key": str(user["api_key"]),
        }

    def dataset(self, name: str) -> dict[str, Any] | None:
        wid = self.workspace_id()
        for ds in self.ok("GET", "/api/v1/me/datasets")["items"]:
            if ds["name"] == name and ds["workspace_id"] == wid:
                return dict(ds)
        return None

    def must_dataset(self, name: str) -> dict[str, Any]:
        ds = self.dataset(name)
        assert ds is not None, f"dataset {name!r} not found in workspace {self.workspace!r}"
        return ds

    def fields(self, dataset_id: str) -> dict[str, dict[str, Any]]:
        items = self.ok("GET", f"/api/v1/datasets/{dataset_id}/fields")["items"]
        return {f["name"]: f for f in items}

    def questions(self, dataset_id: str) -> dict[str, dict[str, Any]]:
        items = self.ok("GET", f"/api/v1/datasets/{dataset_id}/questions")["items"]
        return {q["name"]: q for q in items}

    def records(self, dataset_id: str, *include: str) -> list[dict[str, Any]]:
        """Every record of the dataset, as the server stores it (paged)."""
        query = "".join(f"&include={i}" for i in include)
        out: list[dict[str, Any]] = []
        while True:
            page = self.ok(
                "GET", f"/api/v1/datasets/{dataset_id}/records?offset={len(out)}&limit=200{query}"
            )["items"]
            out += page
            if len(page) < 200:
                return out

    def submit(
        self, user: dict[str, str], record_id: str, values: dict[str, Any], status: str
    ) -> None:
        body = {"values": {q: {"value": v} for q, v in values.items()}, "status": status}
        self.ok("POST", f"/api/v1/records/{record_id}/responses", body, key=user["api_key"])


def by_value_id(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Server records keyed by `metadata.value_id` (as text)."""
    out = {}
    for rec in records:
        assert "value_id" in (rec.get("metadata") or {}), f"record without metadata.value_id: {rec}"
        out[str(rec["metadata"]["value_id"])] = rec
    return out


WS = re.compile(r"\s+")


def squash(text: str) -> str:
    """White space collapsed, for comparing rendered page text."""
    return WS.sub(" ", text).strip()
