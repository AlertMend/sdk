"""What is sent must be what OpenTelemetry's own sender sends."""

from __future__ import annotations

import base64
import json

from google.protobuf.json_format import MessageToDict
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans as official
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import (
    Link,
    NonRecordingSpan,
    SpanContext,
    SpanKind,
    Status,
    StatusCode,
    TraceFlags,
    TraceState,
)

from alertmend import _encode


def spans():
    out = InMemorySpanExporter()
    provider = TracerProvider(resource=Resource({"service.name": "checkout", "n": 3}))
    provider.add_span_processor(SimpleSpanProcessor(out))
    caller = SpanContext(0xABC, 0xDEF, is_remote=True, trace_flags=TraceFlags(1), trace_state=TraceState([("a", "1")]))
    a, b = provider.get_tracer("lib.a", "1.0"), provider.get_tracer("lib.b")
    with a.start_as_current_span(
        "GET /orders/{id}", context=trace.set_span_in_context(NonRecordingSpan(caller)), kind=SpanKind.SERVER
    ) as s:
        s.set_attributes(
            {
                "text": 'é 😀 "q"',
                "yes": True,
                "int": 2**60,
                "float": 1.5,
                "list": ["a", "b"],
                "ints": [1, 2],
                "bytes": b"\x00\xff",
            }
        )
        with b.start_as_current_span("SELECT", kind=SpanKind.CLIENT, links=[Link(caller, {"k": "v"})]) as q:
            q.add_event("wait", {"ms": 4})
            q.set_status(Status(StatusCode.ERROR, "timeout"))
        for kind in (SpanKind.PRODUCER, SpanKind.CONSUMER, SpanKind.INTERNAL):
            a.start_span(kind.name, kind=kind).end()
    return out.get_finished_spans()


def normal(data):
    """Protobuf's own JSON has ids in base64, and leaves out what is empty or zero."""
    kinds = {
        f"SPAN_KIND_{n}": i
        for i, n in enumerate(("UNSPECIFIED", "INTERNAL", "SERVER", "CLIENT", "PRODUCER", "CONSUMER"))
    }
    codes = {"STATUS_CODE_OK": 1, "STATUS_CODE_ERROR": 2}

    def walk(x, key=""):
        if isinstance(x, dict):
            return {k: w for k, v in x.items() if (w := walk(v, k)) not in (None, "", [], {}, 0) or k.endswith("Value")}
        if isinstance(x, list):
            return [walk(v) for v in x]
        if key in ("traceId", "spanId", "parentSpanId") and len(x) not in (16, 32):
            return base64.b64decode(x).hex()
        return kinds.get(x, codes.get(x, x)) if isinstance(x, str) else x

    return walk(data)


def test_spans_are_the_same_as_opentelemetrys():
    done = spans()
    ours = json.loads(_encode.encode_spans(dict(done[0].resource.attributes), done))
    theirs = MessageToDict(official(done))
    assert len(ours["resourceSpans"][0]["scopeSpans"]) == 2
    assert normal(ours) == normal(theirs)


def test_values_that_json_does_not_have():
    got = [_encode.value(v) for v in (float("nan"), float("inf"), float("-inf"), None, {"a": [1]}, object)]
    assert got[:5] == [
        {"doubleValue": "NaN"},
        {"doubleValue": "Infinity"},
        {"doubleValue": "-Infinity"},
        {},
        {"kvlistValue": {"values": [{"key": "a", "value": {"arrayValue": {"values": [{"intValue": "1"}]}}}]}},
    ]
    json.loads(_encode.encode_logs({}, [_encode.LogLine(1, 9, "INFO", "half \ud83d", {"x": float("nan")}, "s")]))
