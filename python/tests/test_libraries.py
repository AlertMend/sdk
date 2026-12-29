"""Every library in the list is really recorded. Those that are not installed are skipped, and the databases
run only where their address is given, such as POSTGRES=postgresql://user:password@localhost/db."""

from __future__ import annotations

import importlib.util
import os

import pytest
from conftest import PYTHON, RUN, run

from alertmend._libraries import LIBRARIES

OTHERS = ["django", "fastapi", "starlette.applications"]


def installed(name):
    return importlib.util.find_spec(name.split(".")[0]) is not None


@pytest.mark.parametrize("name", [*LIBRARIES, *OTHERS[1:]])
def test_it_can_be_recorded(name, receiver):
    if not installed(name):
        pytest.skip("not installed")
    code = f"""
import importlib, {name}
from alertmend._libraries import LIBRARIES
for module, cls in LIBRARIES.get("{name}", []):
    instrumentor = getattr(importlib.import_module("opentelemetry.instrumentation." + module), cls)()
    print(cls, instrumentor.is_instrumented_by_opentelemetry)
"""
    r = run([*RUN, *PYTHON, "-c", code], {**receiver.env, "ALERTMEND_DEBUG": "true", "ALERTMEND_CONSOLE_LOGS": "false"})
    assert r.code == 0, r.err
    assert "is not recorded" not in r.err
    assert r.out.split()[1::2] == ["True"] * len(LIBRARIES.get(name, [])), r.err


@pytest.mark.parametrize("order", ["httpx, httpx2", "httpx2, httpx", "httpx", "httpx2"])
def test_httpx_and_httpx2(order, receiver):
    if not all(installed(name) for name in order.split(", ")):
        pytest.skip("not installed")
    code = (
        f"import {order}\nfor m in ({order},):\n    try: m.get('http://127.0.0.1:9')\n    except m.ConnectError: pass"
    )
    r = run([*RUN, *PYTHON, "-c", code], {**receiver.env, "ALERTMEND_DEBUG": "true", "ALERTMEND_SEND": "traces"})
    assert r.code == 0, r.err
    assert "is not recorded" not in r.err
    assert len(receiver.spans) == len(order.split(", "))


DATABASES = {
    "psycopg": (
        "POSTGRES",
        "import psycopg\nc = psycopg.connect(URL)\nc.execute(SQL).fetchall()\nc.cursor().execute(SQL)",
        2,
    ),
    "psycopg2": ("POSTGRES", "import psycopg2\nc = psycopg2.connect(URL).cursor()\nc.execute(SQL)\nc.fetchall()", 1),
    "asyncpg": (
        "POSTGRES",
        "import asyncio, asyncpg\nasync def f():\n    p = await asyncpg.create_pool(URL, min_size=1)\n"
        "    async with p.acquire() as c: await c.fetch(SQL)\n    await p.close()\nasyncio.run(f())",
        1,
    ),
    "pymysql": ("MYSQL", "import pymysql\nc = pymysql.connect(**ARGS).cursor()\nc.execute(SQL)\nc.fetchall()", 1),
    "mysql.connector": (
        "MYSQL",
        "import mysql.connector\nk = mysql.connector.connect(**ARGS)\nc = k.cursor()\nc.execute(SQL)\nc.fetchall()",
        1,
    ),
    "sqlalchemy": (
        "POSTGRES",
        "import sqlalchemy as sa\ne = sa.create_engine(URL.replace('postgresql', 'postgresql+psycopg'))\n"
        "with e.connect() as c: c.execute(sa.text(SQL)).fetchall()",
        None,
    ),
    "redis": ("REDIS", "import redis\nr = redis.Redis.from_url(URL)\nr.set('a', 1)\nr.get('a')", 2),
    "pymongo": ("MONGO", "import pymongo\npymongo.MongoClient(URL).shop.orders.find_one({'id': 7})", 1),
}


@pytest.mark.parametrize("name", DATABASES)
def test_a_real_database(name, receiver):
    where, code, calls = DATABASES[name]
    url = os.environ.get(where)
    if not url or not installed(name):
        pytest.skip(f"{where} is not set, or {name} is not installed")
    setup = f"""
from urllib.parse import urlsplit
URL = {url!r}
SQL = "select 40 + 2"
u = urlsplit(URL)
ARGS = dict(host=u.hostname, port=u.port or 0, user=u.username, password=u.password, database=u.path[1:])
"""
    r = run([*RUN, *PYTHON, "-c", setup + code], {**receiver.env, "ALERTMEND_SEND": "traces"})
    assert r.code == 0, r.err
    queries = [s for s in receiver.spans if s.kind == 3]
    said = [str(s.attributes.get("db.statement") or s.attributes.get("db.query.text") or s.name) for s in queries]
    assert all(s.attributes.get("db.system") or s.attributes.get("db.system.name") for s in receiver.spans), [
        s.name for s in receiver.spans
    ]
    if calls is None:  # SQLAlchemy asks the server a few things first; the query itself must be there once
        assert said.count("select 40 + 2") == 1, said
    else:
        assert len(queries) == calls, said
