from __future__ import annotations

import json
import os
import time

from alertmend._sender import Sender
from receiver import Receiver


def make(url, said, **options):
    encode = lambda items: json.dumps({"resourceLogs": [{"resource": {"attributes": []}, "scopeLogs": [{"scope": {"name": "t"}, "logRecords": [{"severityText": "INFO", "body": {"stringValue": i}, "attributes": []} for i in items]}]}]}).encode()  # noqa: E731
    return Sender("logs", url, {"Authorization": "Bearer k"}, encode, said.append, **{"delay": 0.05, "batch": 10, **options})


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
    assert len(said) == 1
    r.close()


def test_a_full_list_drops_the_newest_and_keeps_the_app_going():
    said = []
    s = make("http://127.0.0.1:9", said, limit=20, delay=60, batch=1000)
    for i in range(50):
        s.put(str(i))
    assert len(s._items) == 20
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
