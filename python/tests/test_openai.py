"""Calls to OpenAI: each is recorded once, and the app gets what it gets without AlertMend."""

from __future__ import annotations

import importlib.util
import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import PYTHON, RUN, run

pytestmark = pytest.mark.skipif(importlib.util.find_spec("openai") is None, reason="not installed")


def results(r):
    assert r.code == 0, r.err
    # OpenAI 3 itself complains now and then about an async stream that the app left without closing it.
    assert "alertmend" not in r.err, r.err
    return json.loads(r.out)


def models(steps):
    return sorted(s.attributes["gen_ai.request.model"] for s in steps)


def test_every_kind_of_call_is_recorded_and_the_app_does_not_notice(receiver):
    app = [*PYTHON, "openai_calls.py"]
    with ThreadPoolExecutor() as pool:
        without = pool.submit(run, app, {})
        with_it = pool.submit(run, [*RUN, *app], {**receiver.env, "ALERTMEND_CONSOLE_LOGS": "false"})
        expected = results(without.result())
        assert results(with_it.result()) == expected

    calls = [s for s in receiver.spans if s.attributes.get("gen_ai.operation.name")]
    assert models(calls) == sorted(expected)
    assert {s.attributes["gen_ai.system"] for s in calls} == {"openai"}
    # Its network call belongs to it, so the time is not counted twice.
    network = Counter(s.parent for s in receiver.spans if s not in calls)
    assert [n for s in calls if network[s.id] != 1 for n in models([s])] == []

    def went_wrong(name):
        return re.search("refused|cut|failed|error-event|unreachable", name)

    assert models(s for s in calls if s.error) == sorted(n for n in expected if went_wrong(n))
    # Unknown if the app stops early or reads the stream's text by itself.
    no_tokens = models(
        s
        for s in calls
        if (s.attributes.get("gen_ai.usage.input_tokens"), s.attributes.get("gen_ai.usage.output_tokens"))
        != (5, None if "embed" in s.name else 2)
    )
    assert no_tokens == sorted(
        n
        for n in expected
        if re.search("stopped|lines-unread", n) or (went_wrong(n) and not re.search("responses(-stream)?-failed", n))
    )
    # Cached tokens are a part of those that were asked, and only a streamed answer has a first word.
    for s in calls:
        name = s.attributes["gen_ai.request.model"]
        cached = tuple(s.attributes.get(f"gen_ai.usage.cache_{k}.input_tokens") for k in ("read", "creation"))
        assert cached == ((None, None) if name in no_tokens or "embed" in name else (3, 1)), name
    first = {
        s.attributes["gen_ai.request.model"]: s.attributes.get("gen_ai.response.time_to_first_chunk") for s in calls
    }
    assert sorted(n for n in first if first[n] is not None) == sorted(
        n
        for n in expected
        if re.search("-stream(-|$)|helper", n)
        and not re.search("refused|unreachable|responses-stream-(cut|app-error)", n)
    )
    # A chat's first part has words already, a Response begins with three parts that have none.
    assert [n for n, s in first.items() if s is not None and not (0.019 if "responses" in n else 0.004) < s < 5] == []
    # What was asked and answered stays in the app.
    assert not re.search('Be secret|"Hi"', json.dumps([[s.name, s.attributes] for s in receiver.spans]))

    reasons = {s.attributes["gen_ai.request.model"]: s.attributes.get("gen_ai.response.finish_reasons") for s in calls}
    assert reasons["chat"] == reasons["chat-stream"] == ["stop"]
    if "responses" in reasons:
        assert reasons["responses"] == reasons["responses-stream"] == ["stop"]
        assert reasons["responses-tool"] == ["tool_call"]
        assert reasons["responses-stream-limit"] == ["incomplete"]
