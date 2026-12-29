from __future__ import annotations

import importlib.util
import signal
import time

import pytest
from conftest import APPS, PYTHON, RUN, run, serve
from receiver import Receiver

DEAD = {"ALERTMEND_URL": "http://127.0.0.1:9", "ALERTMEND_KEY": "test-key"}

WEB = {
    "FastAPI": ([*RUN, "uvicorn", "web_fastapi:app", "--port", "{port}"], "/orders/7", "GET /orders/{order_id}"),
    "FastAPI, async": ([*RUN, "uvicorn", "web_fastapi:app", "--port", "{port}"], "/async/7", "GET /async/{order_id}"),
    "FastAPI, in code": (["uvicorn", "in_code_fastapi:app", "--port", "{port}"], "/orders/7", "GET /orders/{order_id}"),
    "Starlette": (
        [*RUN, "uvicorn", "web_starlette:app", "--port", "{port}"],
        "/orders/7",
        "GET /orders/{order_id:int}",
    ),
    "Flask, own server": (
        [*RUN, "flask", "--app", "web_flask", "run", "--port", "{port}"],
        "/orders/7",
        "GET /orders/<int:order_id>",
    ),
    "Flask, gunicorn": (
        [*RUN, "gunicorn", "web_flask:app", "-b", "127.0.0.1:{port}"],
        "/orders/7",
        "GET /orders/<int:order_id>",
    ),
    "Django, gunicorn": (
        [*RUN, "gunicorn", "web_django", "-b", "127.0.0.1:{port}"],
        "/orders/7",
        "GET orders/<int:order_id>",
    ),
    "Django, runserver": (
        [*RUN, *PYTHON, "web_django.py", "runserver", "--noreload", "{port}"],
        "/orders/7",
        "GET orders/<int:order_id>",
    ),
}


@pytest.mark.parametrize("how", WEB)
def test_web_apps(how, receiver):
    command, path, name = WEB[how]
    r = serve(command, receiver.env, [path])
    assert r.status == [200], r.out
    assert "[alertmend]" not in r.out
    assert receiver.keys == {"Bearer test-key"}

    assert [s.name for s in receiver.requests()] == [name], r.out
    request = receiver.requests()[0]
    assert request.parent == ""
    expected = {
        "service.name": "checkout",
        "service.version": "2.3.1",
        "deployment.environment": "production",
        "alertmend.app": "checkout",
        "telemetry.sdk.language": "python",
        "telemetry.distro.name": "alertmend",
    }
    assert {k: request.resource[k] for k in expected} == expected
    # The query belongs to the request, and nothing but queries (and the handled error) is below it.
    below = [s for s in receiver.spans if s.trace == request.trace and s is not request]
    queries = [s for s in below if s.kind == 3]
    assert queries and {s.attributes.get("db.system") or s.attributes.get("db.system.name") for s in queries} == {
        "sqlite"
    }
    assert [s.name for s in below if "http send" in s.name or "http receive" in s.name] == []

    for body, level, source in [
        ("order 7", "INFO", "logging"),
        ("slow stock", "WARN", "logging"),
        ("loguru line", "INFO", "loguru"),
        ("print line 7", "INFO", "print"),
    ]:
        lines = receiver.lines(body)
        assert [(x.level, x.attributes["log.source"]) for x in lines] == [(level, source)], body
        assert lines[0].trace == request.trace, f'"{body}" is not tied to its request'
    assert receiver.lines("order 7")[0].attributes["order_id"] == 7
    assert receiver.lines("hidden line") == []


@pytest.mark.parametrize("how", ["FastAPI", "FastAPI, in code", "Starlette", "Flask, gunicorn", "Django, gunicorn"])
def test_an_error_in_a_request(how, receiver):
    command, _, _ = WEB[how]
    r = serve(command, receiver.env, ["/orders/7", "/orders/13", "/orders/8"])
    assert r.status == [200, 500, 200]
    failed = [s for s in receiver.requests() if s.error]
    assert len(failed) == 1
    # uvicorn logs it past the root logger, and only after the request has ended.
    lines = [x for x in receiver.logs if x.attributes.get("exception.type") == "ValueError"]
    assert [(x.level, x.attributes["exception.message"], x.trace) for x in lines] == [
        ("ERROR", "bad stock", failed[0].trace)
    ]
    assert "work.py" in lines[0].attributes["exception.stacktrace"]
    assert all(not x.trace for x in receiver.logs if "Shutting down" in x.body or "Worker exiting" in x.body)


def test_your_own_data_and_handled_errors_are_on_the_request(receiver):
    command, path, _ = WEB["FastAPI, in code"]
    serve(command, receiver.env, [path])
    request = receiver.requests()[0]
    assert request.attributes["order_id"] == 7
    assert request.attributes["provider"] == "acme"
    assert [e.attributes["exception.message"] for e in request.events if e.name == "exception"] == ["card declined"]
    assert not request.error, "the app handled it, and answered 200"
    line = receiver.lines("TypeError: card declined")[0]
    assert (line.level, line.trace) == ("ERROR", request.trace)
    assert "in_code_fastapi.py" in line.attributes["exception.stacktrace"]


def test_a_call_from_another_service_goes_on_in_its_trace(receiver, tmp_path):
    (tmp_path / "call.py").write_text("import sys, requests\nrequests.get(sys.argv[1])\n")
    command, _, _ = WEB["Flask, gunicorn"]
    import conftest

    original = conftest.urllib.request.urlopen

    def call(url, timeout):
        out = run([*RUN, *PYTHON, tmp_path / "call.py", url], {**receiver.env, "ALERTMEND_SERVICE": "web"})
        assert out.code == 0, out.err
        return original(url, timeout=timeout)

    conftest.urllib.request.urlopen = call
    try:
        serve(command, receiver.env)
    finally:
        conftest.urllib.request.urlopen = original
    caller = [s for s in receiver.spans if s.resource["service.name"] == "web"]
    assert [s.kind for s in caller] == [3], "requests and urllib3 must not both be recorded"
    assert [s.parent for s in receiver.requests() if s.trace == caller[0].trace] == [caller[0].id]


MANY = [f"/orders/{i}" for i in range(20, 60)]


@pytest.mark.parametrize(
    "command",
    [
        [*RUN, "uvicorn", "web_fastapi:app", "--port", "{port}", "--workers", "3"],
        [*RUN, "gunicorn", "web_flask:app", "-b", "127.0.0.1:{port}", "-w", "3"],
        [*RUN, "gunicorn", "web_flask:app", "-b", "127.0.0.1:{port}", "-w", "3", "--preload"],
        [*RUN, "gunicorn", "web_flask:app", "-b", "127.0.0.1:{port}", "-w", "2", "--threads", "4"],
        [
            *RUN,
            "gunicorn",
            "web_flask:app",
            "-b",
            "127.0.0.1:{port}",
            "-w",
            "2",
            "-k",
            "gevent",
            "--graceful-timeout",
            "8",
        ],  # on Linux such a worker often does not stop by itself, with or without us
        ["gunicorn", "in_code_fastapi:app", "-k", "uvicorn_worker.UvicornWorker", "-b", "127.0.0.1:{port}", "-w", "2"],
    ],
    ids=[
        "uvicorn workers",
        "gunicorn workers",
        "gunicorn preload",
        "gunicorn threads",
        "gunicorn gevent",
        "gunicorn with uvicorn, in code",
    ],
)
def test_every_worker_sends_every_request_once(command, receiver):
    if "gevent" in command and not importlib.util.find_spec("gevent"):
        pytest.skip("gevent has no build for this Python")
    r = serve(command, receiver.env, MANY)
    assert set(r.status) == {200}, r.out
    assert len(receiver.requests()) == len(MANY), r.out[-3000:]
    bodies = [x.body for x in receiver.logs if x.body.startswith("order ")]
    assert sorted(bodies) == sorted(f"order {i}" for i in range(20, 60))
    # Each worker is known by its own process.
    traces = {s.trace: s.resource["process.pid"] for s in receiver.requests()}
    assert all(x.resource["process.pid"] == traces[x.trace] for x in receiver.logs if x.body.startswith("order "))


def test_the_connect_an_app_settings_work_as_they_are(receiver):
    env = {
        "OTEL_EXPORTER_OTLP_ENDPOINT": receiver.url,
        "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
        "OTEL_EXPORTER_OTLP_HEADERS": "Authorization=Bearer screen-key",
        "OTEL_SERVICE_NAME": "a-1",
        "OTEL_RESOURCE_ATTRIBUTES": "deployment.environment=production,alertmend.app=a-1",
        "OTEL_TRACES_EXPORTER": "otlp",
        "OTEL_LOGS_EXPORTER": "otlp",
        "OTEL_METRICS_EXPORTER": "none",
    }
    r = serve(WEB["Flask, gunicorn"][0], env)
    assert "[alertmend]" not in r.out
    assert receiver.keys == {"Bearer screen-key"}
    assert (
        receiver.requests()[0].resource["service.name"]
        == receiver.lines("order 7")[0].resource["service.name"]
        == "a-1"
    )


def test_traces_only_logs_only_and_no_print(receiver):
    command = WEB["Flask, gunicorn"][0]
    serve(command, {**receiver.env, "ALERTMEND_SEND": "traces"})
    assert receiver.requests() and set(receiver.paths) == {"/v1/traces"}
    receiver.paths.clear()
    serve(command, {**receiver.env, "ALERTMEND_SEND": "logs"})
    assert set(receiver.paths) == {"/v1/logs"}
    assert receiver.lines("order 7") and receiver.lines("loguru line") and receiver.lines("print line 7")
    receiver.logs.clear()
    serve(command, {**receiver.env, "ALERTMEND_CONSOLE_LOGS": "false"})
    assert receiver.lines("order 7") and not receiver.lines("print line 7")


def test_the_app_prints_exactly_the_same(receiver):
    without = run([*PYTHON, "output.py"], {})
    r = run([*RUN, *PYTHON, "output.py"], receiver.env)
    assert (r.code, r.out, r.err) == (without.code, without.out, without.err)
    got = [(x.level, x.body) for x in sorted(receiver.logs, key=lambda x: x.time)]
    assert got == [
        ("INFO", "first 1"),
        ("INFO", "does not reach the root"),
        ("ERROR", "no such item"),
        ("ERROR", "KeyError: 'sku'"),
        ("WARN", "loguru shown"),
        ("ERROR", "loguru error"),
        ("INFO", "half a line, and the rest"),
        ("ERROR", "to stderr"),
        ("ERROR", '{"level": "error", "event": "json line"}'),
        ("INFO", "red-text"),
        ("WARN", "through both"),
    ]
    assert receiver.lines("loguru shown")[0].attributes["order_id"] == 9
    assert receiver.lines("loguru error")[0].attributes["exception.type"] == "ValueError"
    assert "output.py" in receiver.lines("KeyError: 'sku'")[0].attributes["exception.stacktrace"]


@pytest.mark.parametrize("how", ["plain", "own_hook", "thread", "ctrl_c"])
def test_a_crash_is_reported_and_the_app_ends_as_without_the_package(how, receiver):
    without = run([*PYTHON, "crash.py", how], {})
    r = run([*RUN, *PYTHON, "crash.py", how], receiver.env)
    assert (r.code, r.out) == (without.code, without.out)
    if how == "thread":  # the stack of a thread has one more step in it
        assert r.err.splitlines()[-1] == without.err.splitlines()[-1]
    else:
        assert r.err == without.err
    crashes = [(x.level, x.body) for x in receiver.logs if x.attributes.get("exception.type")]
    assert (
        crashes
        == {
            "plain": [("FATAL", "App crashed: LookupError: bad stock")],
            "own_hook": [("FATAL", "App crashed: LookupError: bad stock")],
            "thread": [("ERROR", "Thread stopped: ZeroDivisionError: division by zero")],
            "ctrl_c": [],
        }[how]
    )
    if crashes:
        assert (
            "crash.py" in next(x for x in receiver.logs if x.body == crashes[0][1]).attributes["exception.stacktrace"]
        )
    assert len(receiver.lines("about to crash")) == 1


def test_it_never_holds_up_an_app_that_ends():
    for script in (["crash.py", "plain"], ["output.py"]):
        r = run([*RUN, *PYTHON, *script], DEAD)
        assert r.seconds < 6, f"{script} took {r.seconds} s"
        assert r.err.count("Could not send logs") == 1
        assert "test-key" not in r.err + r.out
    silent = Receiver(delay=30)
    r = run([*RUN, *PYTHON, "output.py"], {"ALERTMEND_URL": silent.url, "ALERTMEND_KEY": "k"})
    assert r.code == 0 and r.seconds < 6, r.seconds


def test_a_wrong_key_is_said_once():
    refused = Receiver(status=401)
    r = run([*RUN, *PYTHON, "output.py"], {"ALERTMEND_URL": refused.url, "ALERTMEND_KEY": "test-key"})
    assert r.code == 0
    assert r.err.count("AlertMend did not accept the key (401). Check ALERTMEND_KEY.") == 1
    assert "test-key" not in r.err


def test_exit_codes_stay(receiver, tmp_path):
    (tmp_path / "job.py").write_text("import sys\nprint('quick job')\nsys.exit(3)\n")
    r = run([*RUN, *PYTHON, tmp_path / "job.py"], receiver.env)
    assert r.code == 3 and len(receiver.lines("quick job")) == 1
    assert run([*RUN, "no-such-command"], receiver.env).code == 127
    assert "Usage" in run(RUN, receiver.env).err


def stop(args, env):
    import subprocess

    from conftest import environment

    p = subprocess.Popen([str(a) for a in args], cwd=APPS, env=environment(env), stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline() == "ready\n"
    # Python handles a signal between two of its steps. One that arrives in the few microseconds before a long
    # wait is handled after it, in any app with a handler; at the very moment of the first line that is likely.
    time.sleep(0.3)
    p.send_signal(signal.SIGTERM)
    out, _ = p.communicate(timeout=20)
    return p.returncode, out


def test_sigterm_stops_the_app_after_sending_what_is_left(receiver):
    assert stop([*RUN, *PYTHON, "stop.py"], receiver.env) == (-signal.SIGTERM, "")
    assert receiver.lines("ready")
    assert stop([*RUN, *PYTHON, "stop.py", "own"], receiver.env) == (7, "closing\n")
    assert receiver.lines("closing")


@pytest.mark.parametrize("method", ["fork", "spawn", "forkserver"])
def test_child_processes_send_theirs(method, receiver):
    r = run([*RUN, *PYTHON, "children.py", method], receiver.env)
    assert "codes [0, 0, 0]" in r.out, r.out + r.err
    assert sorted(x.body for x in receiver.logs if x.body.startswith("in child")) == [
        "in child 0",
        "in child 1",
        "in child 2",
    ]
    assert len(receiver.lines("parent line")) == 1


def test_queries_in_other_threads_belong_to_the_request(receiver):
    r = run([*RUN, *PYTHON, "threads.py"], receiver.env)
    assert r.code == 0, r.err
    request = next(s for s in receiver.spans if s.name == "the request")
    queries = [s for s in receiver.spans if s.kind == 3]
    assert {s.trace for s in queries} == {request.trace}
    said = [str(s.attributes.get("db.statement") or s.attributes.get("db.query.text")) for s in queries]
    assert any("pool" in x for x in said) and any("async" in x for x in said)


def test_celery(receiver, tmp_path):
    for d in ("queue", "control", "results"):
        (tmp_path / d).mkdir()
    env = {**receiver.env, "BROKER_DIR": str(tmp_path)}
    sent = run([*RUN, *PYTHON, "-c", "from tasks import charge; [charge.delay(i) for i in range(3)]"], env)
    assert sent.code == 0, sent.err
    import subprocess

    from conftest import environment

    p = subprocess.Popen(
        [*RUN, "celery", "-A", "tasks", "worker", "-c", "2", "-l", "INFO"],
        cwd=APPS,
        env=environment(env),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    end = time.monotonic() + 30
    while len(list((tmp_path / "results").iterdir())) < 3 and time.monotonic() < end:
        time.sleep(0.2)
    p.send_signal(signal.SIGTERM)
    out, _ = p.communicate(timeout=30)
    runs = [s for s in receiver.spans if s.kind == 5]
    assert [s.name for s in runs] == ["run/tasks.charge"] * 3, out
    # Tied to the process that asked for them.
    assert {s.parent for s in runs} == {s.id for s in receiver.spans if s.kind == 4}
    lines = [x for x in receiver.logs if x.body.startswith("charging")]
    assert sorted(x.body for x in lines) == ["charging 0", "charging 1", "charging 2"], (
        "Celery logs prints too; each must be there once"
    )
    assert {x.trace for x in lines} == {s.trace for s in runs}


def test_without_settings_the_app_runs_as_usual():
    r = run([*RUN, *PYTHON, "crash.py", "thread"], {})
    assert r.code == 0 and "still running" in r.out
    assert "[alertmend] Not started: ALERTMEND_URL is not set." in r.err
    assert "alertmend" not in run([*RUN, *PYTHON, "-c", "print(1)"], {"ALERTMEND_ENABLED": "false"}).err


def test_it_stays_off_next_to_another_tracer_and_starts_once(receiver, tmp_path):
    (tmp_path / "both.py").write_text(
        "from opentelemetry import trace\nfrom opentelemetry.sdk.trace import TracerProvider\n"
        "trace.set_tracer_provider(TracerProvider())\nimport alertmend\nprint(alertmend.started)\n"
        "alertmend.set_attributes({'a': 1}); alertmend.flush()\n"
    )
    r = run([*PYTHON, tmp_path / "both.py"], receiver.env)
    assert r.out == "False\n" and "Not started: OpenTelemetry is already running" in r.err
    r = serve([*RUN, "uvicorn", "in_code_fastapi:app", "--port", "{port}"], receiver.env)
    assert len(receiver.requests()) == 1 and len(receiver.lines("order 7")) == 1


def test_an_installations_own_sitecustomize_still_runs(receiver, tmp_path):
    (tmp_path / "sitecustomize.py").write_text("import builtins\nbuiltins.mine = 'mine ran'\n")
    r = run([*RUN, *PYTHON, "-c", "print(mine)"], {**receiver.env, "PYTHONPATH": str(tmp_path)})
    assert r.out == "mine ran\n", r.err
    assert receiver.lines("mine ran")
