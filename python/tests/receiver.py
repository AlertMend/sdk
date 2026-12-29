"""A stand-in for AlertMend's gateway: keeps what arrives and reads it back as plain objects."""

from __future__ import annotations

import gzip
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace


def _value(v):
    if "arrayValue" in v:
        return [_value(x) for x in v["arrayValue"]["values"]]
    return int(v["intValue"]) if "intValue" in v else next(iter(v.values()), None)


def _attributes(items):
    return {x["key"]: _value(x["value"]) for x in items or []}


class Receiver:
    def __init__(self, status=200, delay=0.0, fail_first=0, retry_after=None):
        self.spans, self.logs, self.keys, self.paths = [], [], set(), []
        me = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["content-length"]))
                time.sleep(delay)
                me.paths.append(self.path)
                me.keys.add(self.headers.get("authorization"))
                code = 503 if len(me.paths) <= fail_first else status
                if code == 200:
                    me.read(self.path, json.loads(gzip.decompress(body)))
                try:
                    self.send_response(code)
                    if code != 200 and retry_after is not None:
                        self.send_header("Retry-After", retry_after)
                    self.send_header("content-length", "0")
                    self.end_headers()
                except OSError:
                    pass

            def log_message(self, *_args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def read(self, path, data):
        if path == "/v1/traces":
            for rs in data["resourceSpans"]:
                resource = _attributes(rs["resource"]["attributes"])
                for ss in rs["scopeSpans"]:
                    for s in ss["spans"]:
                        events = [
                            SimpleNamespace(name=e["name"], attributes=_attributes(e["attributes"]))
                            for e in s.get("events", [])
                        ]
                        self.spans.append(
                            SimpleNamespace(
                                resource=resource,
                                scope=ss["scope"]["name"],
                                name=s["name"],
                                kind=s["kind"],
                                trace=s["traceId"],
                                id=s["spanId"],
                                parent=s.get("parentSpanId", ""),
                                ms=(int(s["endTimeUnixNano"]) - int(s["startTimeUnixNano"])) // 1_000_000,
                                attributes=_attributes(s["attributes"]),
                                events=events,
                                error=s.get("status", {}).get("code") == 2,
                                message=s.get("status", {}).get("message", ""),
                            )
                        )
        else:
            for rl in data["resourceLogs"]:
                resource = _attributes(rl["resource"]["attributes"])
                for sl in rl["scopeLogs"]:
                    for r in sl["logRecords"]:
                        self.logs.append(
                            SimpleNamespace(
                                time=int(r.get("timeUnixNano", 0)),
                                resource=resource,
                                scope=sl["scope"]["name"],
                                level=r["severityText"],
                                body=r["body"]["stringValue"],
                                attributes=_attributes(r["attributes"]),
                                trace=r.get("traceId", ""),
                            )
                        )

    def requests(self):
        """The spans of requests that came in."""
        return [s for s in self.spans if s.kind == 2]

    def lines(self, body):
        return [x for x in self.logs if x.body == body]

    def close(self):
        self._server.shutdown()
        self._server.server_close()
