from __future__ import annotations

import json
import os
import time

from receiver import Receiver

from alertmend import _sender
from alertmend._sender import Sender, _retry_after


def make(url, said, **options):
    def encode(items):
        lines = [{"severityText": "INFO", "body": {"stringValue": i}, "attributes": []} for i in items]
        scopes = [{"scope": {"name": "t"}, "logRecords": lines}]
        return json.dumps({"resourceLogs": [{"resource": {"attributes": []}, "scopeLogs": scopes}]}).encode()

    return Sender(
        "logs", url, {"Authorization": "Bearer k"}, encode, said.append, **{"delay": 0.05, "batch": 10, **options}
    )


def wait(until, seconds=10):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        time.sleep(0.01)
    assert until()


def test_everything_arrives_once_and_in_order():
    r, said = Receiver(), []
    s = make(r.url, said)
    for i in range(95):
        s.put(str(i))
    assert s.flush(5)
    assert [x.body for x in r.logs] == [str(i) for i in range(95)]
    s.put("later")
    wait(lambda: r.lines("later"))
    assert said == []
    r.close()


def test_a_busy_app_loses_nothing():
    r, said = Receiver(), []
    s = make(r.url, said, delay=60, batch=500)  # so only full batches go out by themselves
    for i in range(60_000):
        s.put(str(i))
        if i % 500 == 0:
            time.sleep(0.005)  # about 60,000 a second at most
    assert s.flush(10)
    assert len(r.logs) == 60_000
    r.close()


def test_tries_again_when_the_gateway_is_busy():
    r, said = Receiver(fail_first=1), []
    s = make(r.url, said)
    s.put("a")
    wait(lambda: r.lines("a"))
    assert len(r.paths) == 2
    wait(lambda: len(said) == 2)
    assert said[0].startswith("Could not send logs: Service Unavailable (503)")
    assert said[1] == "Sending logs again."
    r.close()


def test_a_full_list_drops_the_newest_and_keeps_the_app_going():
    said = []
    s = make("http://127.0.0.1:9", said, limit=20, delay=60, batch=1000)
    for i in range(50):
        s.put(str(i))
    assert len(s._items) == 20
    assert s._dropped == 30
    began = time.monotonic()
    assert not s.flush(1)
    assert time.monotonic() - began < 1.5


def test_flush_keeps_to_its_time_when_nobody_answers():
    r, said = Receiver(delay=5), []
    s = make(r.url, said, delay=60)
    s.put("a")
    began = time.monotonic()
    assert not s.flush(0.5)
    assert time.monotonic() - began < 1
    r.close()


def test_one_value_that_cannot_be_sent_does_not_end_the_sending():
    r, said = Receiver(), []
    s = make(r.url, said)
    s.put(object())
    assert s.flush(5)
    s.put("after")
    assert s.flush(5)
    assert r.lines("after")
    assert "TypeError" in said[0]
    r.close()


def test_a_forked_child_sends_its_own_and_not_the_parents():
    r, said = Receiver(), []
    s = make(r.url, said, delay=60)
    s.put("parent")
    pid = os.fork()
    if pid == 0:
        s.after_fork()
        s.put("child")
        os._exit(0 if s.flush(5) else 1)
    assert os.waitpid(pid, 0)[1] == 0
    assert s.flush(5)
    assert sorted(x.body for x in r.logs) == ["child", "parent"]
    r.close()


def test_a_full_list_is_said_with_its_count_from_the_sending_thread():
    r, said = Receiver(), []
    s = make(r.url, said, limit=5, delay=60, batch=100)
    for i in range(8):
        s.put(str(i))
    assert said == []  # never from the app's own thread
    assert s.flush(5)
    assert any("3 dropped because 5 were already waiting" in x for x in said)
    r.close()


def test_retry_after_is_honoured_up_to_a_limit():
    assert _retry_after("2") == 2.0
    assert _retry_after("3600") == _sender.MAX_RETRY_AFTER
    assert _retry_after("-5") == 0.0
    assert _retry_after("soon") is None
    assert _retry_after(None) is None
    r, said = Receiver(fail_first=1, retry_after="0"), []
    s = make(r.url, said)
    began = time.monotonic()
    s.put("a")
    wait(lambda: r.lines("a"))
    assert time.monotonic() - began < 0.9  # the 1 s default wait was replaced by the server's 0
    r.close()


def test_the_same_problem_is_said_again_only_after_a_while(monkeypatch):
    said = []
    s = make("http://127.0.0.1:9", said)
    clock = [1000.0]
    monkeypatch.setattr(_sender.time, "monotonic", lambda: clock[0])
    s._say("down")
    s._say("down")
    clock[0] += _sender.SAY_EVERY
    s._say("still down")
    assert said == ["Could not send logs: down", "Could not send logs: still down"]


def test_a_second_thread_never_starts_a_second_sender(monkeypatch):
    started = []
    monkeypatch.setattr(_sender, "_start_thread", lambda f, a: started.append(1))
    s = make("http://127.0.0.1:9", [])
    # Another thread is in the middle of starting the sender: this one must not start one too,
    # and must not wait for it either.
    assert s._starting.acquire(False)
    began = time.monotonic()
    assert s._ensure_thread()
    assert time.monotonic() - began < 0.1
    assert started == []
    s._starting.release()
    assert s._ensure_thread()
    assert s._ensure_thread()
    assert started == [1]


def test_a_fork_waits_until_the_modules_are_loaded(monkeypatch):
    r, said = Receiver(), []
    opener = _sender._opener

    def slow():
        time.sleep(0.4)
        return opener()

    monkeypatch.setattr(_sender, "_opener", slow)
    s = make(r.url, said)
    s.put("a")
    wait(lambda: s._loading)
    s.before_fork()
    assert s._http is not None
    assert s.flush(5)
    assert r.lines("a")
    r.close()
