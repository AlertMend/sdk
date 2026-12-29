"""Spans and log lines in OpenTelemetry's JSON format (OTLP).

Written here because OpenTelemetry's own sender needs protobuf and requests, and a Python app has one copy
of each package: their versions would have to suit the app too. A test compares this with OpenTelemetry's.
"""

from __future__ import annotations

import base64
import json
import math
from collections.abc import Iterable, Mapping
from typing import Any, NamedTuple


class LogLine(NamedTuple):
    time_ns: int
    severity: int
    level: str
    body: str
    attributes: dict[str, Any]
    #: The logger's name, as OpenTelemetry has it.
    scope: str
    trace_id: int = 0
    span_id: int = 0
    flags: int = 0


def value(v: Any) -> dict[str, Any]:
    if isinstance(v, bool):
        return {"boolValue": v}
    if isinstance(v, int):
        return {"intValue": str(v)}
    if isinstance(v, float):
        if math.isfinite(v):
            return {"doubleValue": v}
        return {"doubleValue": "NaN" if math.isnan(v) else "Infinity" if v > 0 else "-Infinity"}
    if isinstance(v, (bytes, bytearray)):
        return {"bytesValue": base64.b64encode(v).decode()}
    if isinstance(v, Mapping):
        return {"kvlistValue": {"values": attributes(v)}}
    if isinstance(v, (list, tuple)):
        return {"arrayValue": {"values": [value(x) for x in v]}}
    return {} if v is None else {"stringValue": str(v)}


def attributes(values: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    return [{"key": str(k), "value": value(v)} for k, v in (values or {}).items() if v is not None]


def _span(s: Any) -> dict[str, Any]:
    ctx = s.context
    out = {
        "traceId": f"{ctx.trace_id:032x}",
        "spanId": f"{ctx.span_id:016x}",
        "name": s.name,
        "kind": s.kind.value + 1,
        "startTimeUnixNano": str(s.start_time),
        "endTimeUnixNano": str(s.end_time),
        "attributes": attributes(s.attributes),
        # Sampled, and whether the caller is in another process.
        "flags": 0x100 | (0x200 if s.parent and s.parent.is_remote else 0),
    }
    if s.parent:
        out["parentSpanId"] = f"{s.parent.span_id:016x}"
    if ctx.trace_state:
        out["traceState"] = ctx.trace_state.to_header()
    if s.events:
        out["events"] = [
            {"timeUnixNano": str(e.timestamp), "name": e.name, "attributes": attributes(e.attributes)} for e in s.events
        ]
    if s.links:
        out["links"] = [
            {
                "traceId": f"{x.context.trace_id:032x}",
                "spanId": f"{x.context.span_id:016x}",
                "attributes": attributes(x.attributes),
                "flags": 0x100 | (0x200 if x.context.is_remote else 0),
            }
            for x in s.links
        ]
    if s.status.status_code.value or s.status.description:
        out["status"] = {
            "code": s.status.status_code.value,
            **({"message": s.status.description} if s.status.description else {}),
        }
    return out


def _line(r: LogLine) -> dict[str, Any]:
    out = {
        "timeUnixNano": str(r.time_ns),
        "observedTimeUnixNano": str(r.time_ns),
        "severityNumber": r.severity,
        "severityText": r.level,
        "body": {"stringValue": r.body},
        "attributes": attributes(r.attributes),
    }
    if r.trace_id:
        out.update(traceId=f"{r.trace_id:032x}", spanId=f"{r.span_id:016x}", flags=r.flags)
    return out


def encode_spans(resource: Mapping[str, Any], spans: Iterable[Any]) -> bytes:
    scopes: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for s in spans:
        scope = s.instrumentation_scope
        scopes.setdefault((scope.name, scope.version or "") if scope else ("", ""), []).append(_span(s))
    body = [{"scope": {"name": n, "version": v}, "spans": items} for (n, v), items in scopes.items()]
    return _dump({"resourceSpans": [{"resource": {"attributes": attributes(resource)}, "scopeSpans": body}]})


def encode_logs(resource: Mapping[str, Any], lines: Iterable[LogLine]) -> bytes:
    scopes: dict[str, list[dict[str, Any]]] = {}
    for r in lines:
        scopes.setdefault(r.scope, []).append(_line(r))
    body = [{"scope": {"name": n}, "logRecords": items} for n, items in scopes.items()]
    return _dump({"resourceLogs": [{"resource": {"attributes": attributes(resource)}, "scopeLogs": body}]})


def _dump(data: Any) -> bytes:
    return json.dumps(data, separators=(",", ":")).encode()
