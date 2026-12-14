"""
Type switch `enabled`: rendered per caller, a disabled type does not exist for
that caller (left out of the type list, 404 on every type endpoint).
"""

import copy
import uuid

import httpx
import pytest

from app.lib import repo as repo_lib
from app.lib import specs as specs_lib
from app.lib.auth import get_current_user
from app.main import yac
from app.model.out import User
from tests.test_routers import FakeRepoHandler, WritableRepoSession

ADMIN_ONLY = "{{ 'admins' in user.token.groups|default([]) }}"

RAW_SPECS = {
    "version": 0,
    "repo": {"connection": {}, "plugin": "git_direct"},
    "auth": {},
    "request": {},
    "context": {},
    "sets": {},
    "roles": [
        {"public:all:see+add+edt+del": "true"},
        {"internal:all:see+add+edt+del": "true"},
    ],
    "types": [
        {"name": "public", "title": "Public"},
        {"name": "internal", "title": "Internal", "enabled": ADMIN_ONLY},
    ],
    "schema": {"type": "object", "properties": {"owner": {"type": "string"}}},
}


@pytest.fixture
def repo_session(monkeypatch):
    sess = WritableRepoSession(
        files={"app01": "owner: alice\n"}, repo_hash=f"hash-{uuid.uuid4().hex}"
    )
    monkeypatch.setattr(specs_lib, "_RAW_DATA", copy.deepcopy(RAW_SPECS))
    monkeypatch.setattr(specs_lib, "_STATIC_REPO", copy.deepcopy(RAW_SPECS["repo"]))
    monkeypatch.setattr(repo_lib, "handler", FakeRepoHandler(sess))
    return sess


@pytest.fixture
def login():
    def _login(groups: list[str]) -> None:
        user = User(
            name="alice",
            full_name="Alice",
            email="alice@example.com",
            token={"sub": f"alice-{uuid.uuid4().hex}", "aud": "test", "groups": groups},
        )
        yac.dependency_overrides[get_current_user] = lambda: user

    yield _login
    yac.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
async def client(repo_session, login):
    transport = httpx.ASGITransport(app=yac)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


PUT_BODY = {"name": "app01", "yaml_old": "owner: alice\n", "yaml_new": "owner: x\n"}


def _validate(type_name: str, operation: str = "read") -> dict:
    body = {"operation": operation, "type": type_name}
    if operation == "create":
        body["entity"] = {"name": "app02", "yaml": "owner: alice\n"}
    else:
        body["name"] = "app01"
    return body


async def test_type_list_depends_on_the_caller(client, login):
    login(["admins"])
    resp = await client.get("/entity")
    assert resp.status_code == 200
    assert [t["name"] for t in resp.json()] == ["public", "internal"]
    assert "enabled" not in resp.json()[1]

    login([])
    resp = await client.get("/entity")
    assert [t["name"] for t in resp.json()] == ["public"]


async def test_disabled_type_is_not_found(client, login, repo_session):
    login([])
    for method, url, body in (
        ("GET", "/entity/internal", None),
        ("GET", "/entity/internal/app01", None),
        ("POST", "/entity/internal", {"name": "app02", "yaml": "owner: x\n"}),
        ("PUT", "/entity/internal/app01", PUT_BODY),
        ("PATCH", "/entity/internal/app01", {"name": "app01", "data": {"owner": "x"}}),
        ("POST", "/entity/internal/app01/run/deploy", None),
        ("GET", "/entity/internal/app01/logs", None),
        ("DELETE", "/entity/internal/app01", None),
        ("POST", "/validate", _validate("internal")),
        ("POST", "/validate", _validate("internal", "create")),
    ):
        resp = await client.request(method, url, json=body)
        assert resp.status_code == 404, (method, url, resp.text)
        assert "app01" not in resp.text and "alice" not in resp.text
    assert repo_session.files == {"app01": "owner: alice\n"}


async def test_enabled_type_works(client, login):
    login(["admins"])
    resp = await client.get("/entity/internal")
    assert resp.status_code == 200
    assert [e["name"] for e in resp.json()["list"]] == ["app01"]
    resp = await client.get("/entity/internal/app01")
    assert resp.status_code == 200
    resp = await client.post("/validate", json=_validate("internal"))
    assert resp.status_code == 200
    assert resp.json()["request"]["valid"]
