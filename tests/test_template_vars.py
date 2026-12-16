"""
Variables of the per-entity templates besides the action details: logs, links,
name generator, roles and the `types` section.
"""

from app.lib import specs as specs_lib

from tests.test_routers import client  # noqa: F401
from tests.test_routers import log_recorder  # noqa: F401
from tests.test_routers import login  # noqa: F401
from tests.test_routers import repo_session  # noqa: F401


def _host() -> dict:
    return specs_lib._RAW_DATA["types"][0]


async def test_log_details_get_type_context_and_perms(client, login, log_recorder):  # noqa: F811
    specs_lib._RAW_DATA["context"] = {"tier": "gold"}
    login("carol")
    r = await client.get("/entity/host/web02/logs")
    assert r.status_code == 200, r.text
    props = log_recorder.props
    assert props["type"] == "host"
    assert props["context"] == {"tier": "gold"}
    assert props["user"]["perms"] == ["see"]
    assert props["old"]["data"] == {"owner": "bob"}

    r = await client.get("/entity/host/web02/logs/install/content")
    assert r.status_code == 200, r.text
    assert log_recorder.props["user"]["perms"] == ["see"]


async def test_link_url_gets_context_and_perms(client, login):  # noqa: F811
    specs_lib._RAW_DATA["context"] = {"base": "https://x.example"}
    _host()["links"] = [
        {
            "name": "admin",
            "title": "Admin",
            "url": "{{ context.base ~ '/' ~ type ~ '/' ~ name"
            " if 'adm' in user.perms else omit }}",
        }
    ]
    login("alice")
    r = await client.get("/entity/host/web02")
    assert r.json()["links"] == {"admin": "https://x.example/host/web02"}
    r = await client.get("/entity/host")
    listed = {e["name"]: e["links"] for e in r.json()["list"]}
    assert listed["web02"] == {"admin": "https://x.example/host/web02"}

    login("carol")
    assert (await client.get("/entity/host/web02")).json()["links"] == {}
    listed = {e["name"]: e["links"] for e in (await client.get("/entity/host")).json()["list"]}
    assert listed["web02"] == {}


async def test_name_generator_gets_type_context_and_copy_source(client, login):  # noqa: F811
    specs_lib._RAW_DATA["context"] = {"tier": "gold"}
    _host()["name_generated"] = "optional"
    _host()["name_generator"] = (
        "type ~ '-' ~ context.tier ~ '-' ~ (old.name or new.data.owner)"
    )
    login("alice")
    r = await client.post("/entity/host", json={"name": None, "copy": "web02"})
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "host-gold-web02"
    r = await client.post("/entity/host", json={"name": None, "yaml": "owner: zoe\n"})
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "host-gold-zoe"


async def test_roles_and_sets_get_context(client, login):  # noqa: F811
    specs_lib._RAW_DATA["context"] = {"viewers": ["dave"], "owners": ["bob"]}
    specs_lib._RAW_DATA["sets"] = {"host": {"owned": "old.data.owner in context.owners"}}
    specs_lib._RAW_DATA["roles"].append({"host:owned:see": "user.name in context.viewers"})
    login("dave")
    assert (await client.get("/entity/host/web02")).status_code == 200
    assert (await client.get("/entity/host/web01")).status_code == 403


async def test_types_section_gets_context(client, login):  # noqa: F811
    specs_lib._RAW_DATA["context"] = {"tier": "gold"}
    _host()["title"] = "{{ context.tier }} hosts"
    login("carol")
    r = await client.get("/entity")
    assert r.json()[0]["title"] == "gold hosts"
