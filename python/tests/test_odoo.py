"""Odoo's pages and jobs, against a stand-in with the same functions (apps/odoo_like). It is also tried with the
real one: ODOO is not on PyPI and needs PostgreSQL, so that is done by hand."""

from __future__ import annotations

import importlib.util
import json
import signal
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request

import pytest
from conftest import APPS, PYTHON, RUN, environment, run, serve

FOLDER = APPS / "odoo_like"
CALL = "/web/dataset/call_kw/sale.order"

pytestmark = pytest.mark.skipif(importlib.util.find_spec("werkzeug") is None, reason="werkzeug is not installed")


class Odoo:
    """A running server. A path with a model's method in it is a screen's own call."""

    def __init__(self, env):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.process = subprocess.Popen(
            [*RUN, *PYTHON, "serve.py", str(self.port)],
            cwd=FOLDER,
            env=environment(env),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        for _ in range(200):
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.05)

    def _open(self, path, headers=None):
        body = (
            json.dumps({"params": {"model": "sale.order", "method": path.rpartition("/")[2]}}).encode()
            if path.startswith(CALL)
            else None
        )
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", body, {"Content-Type": "application/json", **(headers or {})}
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
        except OSError:
            return None

    def ask(self, paths, headers=None):
        """Asks for one after the other, and then stops the server."""
        status = [self._open(path, headers) for path in paths]
        self.process.send_signal(signal.SIGTERM)
        out, _ = self.process.communicate(timeout=30)
        assert "[alertmend]" not in out
        return status

    def leave(self, path):
        """Asks without waiting for the answer."""
        threading.Thread(target=self._open, args=(path,), daemon=True).start()


BOTH = pytest.mark.parametrize("server", [{"ODOO": "18"}, {"ODOO": "20"}], indirect=True, ids=["18", "20"])


@pytest.fixture
def server(receiver, request):
    o = Odoo({**receiver.env, **getattr(request, "param", {})})
    yield o
    o.process.kill()


@pytest.fixture
def odoo(server):
    return server.ask


@BOTH
def test_a_screen_with_its_queries(odoo, receiver):
    assert odoo([f"{CALL}/web_search_read"]) == [200]
    [request] = receiver.requests()
    assert request.name == f"POST {CALL}/web_search_read"
    assert request.parent == "" and not request.error
    wanted = {
        "http.route": f"{CALL}/web_search_read",
        "odoo.model": "sale.order",
        "odoo.method": "web_search_read",
        "odoo.database": "shop",
    }
    assert {k: request.attributes.get(k) for k in wanted} == wanted
    queries = [s for s in receiver.spans if s.kind == 3]
    assert [(q.trace, q.parent) for q in queries] == [(request.trace, request.id)] * 3
    assert receiver.lines("orders read")[0].trace == request.trace


def test_the_same_query_for_every_row_is_added_up(odoo, receiver):
    assert odoo([f"{CALL}/once_per_row"]) == [200]
    [request] = receiver.requests()
    queries = [s for s in receiver.spans if s.kind == 3]
    more = {
        s.attributes["db.statement"]: (s.name, s.attributes["alertmend.repeated"])
        for s in queries
        if "alertmend.repeated" in s.attributes
    }
    assert more == {
        "select abs(?)": ("select, 1,050 more times", 1050),
        "select 0": ("select, 284 more times", 284),
        "select 1": ("select, 283 more times", 283),
        "select 2": ("select, 283 more times", 283),
    }
    assert len(queries) == 4 * 101 + 2 and {(q.trace, q.parent) for q in queries} == {(request.trace, request.id)}
    assert sum(q.error for q in queries) == 2, "one that failed is always there by itself"


@BOTH
def test_a_screen_that_fails_with_200_is_a_failure(odoo, receiver):
    assert odoo([f"{CALL}/broken", f"{CALL}/refused", f"{CALL}/signed_out"]) == [200, 200, 200]
    said = {
        s.name.rpartition("/")[2]: (s.error, [e.attributes["exception.type"] for e in s.events])
        for s in receiver.requests()
    }
    assert said == {"broken": (True, ["KeyError"]), "refused": (False, []), "signed_out": (False, [])}, (
        "a message for the user is no failure"
    )


@BOTH
def test_a_page_that_crashes_is_a_failure(odoo, receiver):
    assert odoo(["/crash", "/nowhere"]) == [500, 404]
    assert [(s.name, s.error) for s in receiver.requests()] == [("GET /crash", True), ("GET", False)]


@BOTH
def test_names_stay_few_and_addresses_keep_no_keys(odoo, receiver):
    assert odoo(["/odoo/orders/7?access_token=SECRET", "/about-us?token=SECRET", "/nowhere/1?token=SECRET"]) == [
        200,
        200,
        404,
    ]
    assert [s.name for s in receiver.requests()] == ["GET /odoo/<path:subpath>", "GET /about-us", "GET"]
    assert "SECRET" not in str([s.attributes for s in receiver.spans])
    assert "/odoo/orders/7" in receiver.requests()[0].attributes.values()


def test_files_are_left_out(odoo, receiver):
    assert odoo(["/web/static/src/app.js", "/odoo/orders"]) == [200, 200]
    assert [s.name for s in receiver.requests()] == ["GET /odoo/<path:subpath>"]


def test_the_open_line_of_the_chat_is_left_out(odoo, receiver):
    assert odoo(["/websocket"], {"Upgrade": "websocket"}) == [200]
    assert receiver.spans == []


def stuck(receiver):
    [request] = receiver.requests()
    [query] = [s for s in receiver.spans if s.kind == 3]
    assert (request.name, request.error, query.attributes["db.statement"], query.parent) == (
        f"POST {CALL}/stuck",
        True,
        "select wait(30)",
        request.id,
    )
    return request


@pytest.mark.parametrize("server", [{"WORKERS": "2"}], indirect=True)
def test_a_request_is_there_before_odoo_kills_its_worker(server, receiver):
    server.leave(f"{CALL}/stuck")
    for _ in range(100):
        if receiver.requests():
            break
        time.sleep(0.1)
    server.process.kill()
    assert "time limit of 10 s" in stuck(receiver).message


@pytest.mark.parametrize("server", [{"WORKERS": "0"}], indirect=True)
def test_a_request_is_there_when_its_worker_ends(server, receiver):
    server.leave(f"{CALL}/stuck")
    time.sleep(3)
    assert receiver.requests() == [], "without workers there is no limit"
    server.process.send_signal(signal.SIGXCPU)
    server.process.wait(timeout=20)
    assert "stopped its worker" in stuck(receiver).message


@pytest.mark.parametrize("version", ["17", "18", "20"])
def test_jobs(version, receiver):
    r = run([*RUN, *PYTHON, "jobs.py"], {**receiver.env, "ODOO": version}, cwd=FOLDER)
    assert r.code == 0, r.err
    jobs = [s for s in receiver.spans if s.kind == 5]
    assert [(s.name, s.error, s.attributes["odoo.job"], s.attributes["odoo.database"]) for s in jobs] == [
        ("Scheduled job: Daily orders", False, "Daily orders", "shop"),
        ("Scheduled job: Broken job", True, "Broken job", "shop"),
    ]
    assert len({s.trace for s in jobs}) == 2
    queries = [s for s in receiver.spans if s.kind == 3]
    assert [q.parent for q in queries] == [s.id for s in jobs], (
        "only the jobs' own queries, not the one that looks for work"
    )
    [line] = [x for x in receiver.logs if x.level == "ERROR"]
    assert line.trace == jobs[1].trace


def test_switched_off_it_is_plain_odoo(receiver):
    r = serve(
        [*RUN, *PYTHON, "serve.py", "{port}"],
        {**receiver.env, "ALERTMEND_ENABLED": "false"},
        ["/odoo/orders"],
        cwd=FOLDER,
    )
    assert r.status == [200]
    assert receiver.spans == []
