"""Sets up OpenTelemetry from the settings. Only loaded once the settings are fine."""

from __future__ import annotations

import logging
import os
import platform
import socket
import time
from collections.abc import Callable, Mapping
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.trace import SpanKind, Status, StatusCode

from . import _crash, _encode, _exit, _logs
from ._libraries import record_libraries
from ._sender import Sender
from ._settings import Settings


def _routine(span: Any) -> bool:
    """Steps that come with every request and say nothing about it."""
    a = span.attributes or {}
    # One for every message of a request and its answer.
    if span.kind is SpanKind.INTERNAL and "asgi.event.type" in a:
        return True
    # asyncpg cleans a connection each time it goes back to the pool. It would count as a second query.
    query = a.get("db.statement") or a.get("db.query.text") or ""
    return span.kind is SpanKind.CLIENT and str(query).rstrip().endswith("RESET ALL;")


class _Spans(SpanProcessor):
    """Remembers which request a span belongs to, and hands over the finished ones."""

    def __init__(self, sender: Sender):
        self._sender = sender

    def on_start(self, span: Any, parent_context: Any = None) -> None:
        # A call from another service starts a request of its own here: such a parent has no mark.
        request = getattr(trace.get_current_span(parent_context), "_alertmend_request", None)
        span._alertmend_request = span if request is None else request
        if span.kind in (SpanKind.SERVER, SpanKind.CONSUMER):
            _logs.last_request.set(span)

    def on_end(self, span: Any) -> None:
        if not span.context.trace_flags.sampled:
            return
        if not _routine(span):
            self._sender.put(span)

    def shutdown(self) -> None:
        pass

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._sender.flush(timeout_millis / 1000)


class _Running:
    def __init__(self, senders: list[Sender], emit: _logs.Emit | None):
        self._senders = senders
        self._emit = emit

    def flush(self, timeout: float) -> bool:
        """All of them at the same time, so one that cannot be sent does not take the time of the other."""
        end = time.monotonic() + timeout
        for s in self._senders[1:]:
            s.hurry(timeout)
        results = [s.flush(max(0.05, end - time.monotonic())) for s in self._senders]
        return all(results)

    def set_attributes(self, attributes: Mapping[str, Any]) -> None:
        # On the request itself, which is what people open, not on the framework's step that is running.
        span = trace.get_current_span()
        request = getattr(span, "_alertmend_request", None)
        target = request if request is not None and request.is_recording() else span
        target.set_attributes({k: v for k, v in attributes.items() if v is not None})

    def capture_error(self, error: BaseException, attributes: Mapping[str, Any]) -> None:
        span = trace.get_current_span()
        span.set_attributes({k: v for k, v in attributes.items() if v is not None})
        span.record_exception(error)
        # The step failed, but the app handled it: the request fails only if it answers with an error.
        if getattr(span, "_alertmend_request", None) is not span:
            span.set_status(Status(StatusCode.ERROR, f"{type(error).__name__}: {error}"))
        if self._emit:
            self._emit(_logs.ERROR, f"{type(error).__name__}: {error}", {"log.source": "capture_error", **attributes, **_logs.error_attributes(error)})


def start(s: Settings, warn: Callable[[str], None], version: str) -> _Running:
    # What OpenTelemetry itself has to say would otherwise appear in the app's output.
    otel = logging.getLogger("opentelemetry")
    if not s.debug and otel.level == logging.NOTSET:
        otel.setLevel(logging.CRITICAL + 1)

    # OTEL_RESOURCE_ATTRIBUTES still adds to these; what is set here wins.
    fixed = dict(
        Resource.create(
            {
                "service.name": s.service,
                **({"service.version": s.version} if s.version else {}),
                "deployment.environment": s.environment,
                "alertmend.app": s.service,
                "host.name": socket.gethostname(),
                "process.runtime.name": platform.python_implementation().lower(),
                "process.runtime.version": platform.python_version(),
                "telemetry.distro.name": "alertmend",
                "telemetry.distro.version": version,
            }
        ).attributes
    )

    def resource() -> dict[str, Any]:
        return {**fixed, "process.pid": os.getpid()}  # a forked worker has its own

    senders = []
    emit = None
    if s.logs:
        logs = Sender("logs", s.url, s.headers, lambda items: _encode.encode_logs(resource(), items), warn, delay=1.0, batch=512)
        senders.append(logs)
        emit = _logs.make_emit(logs.put)
    if s.traces:
        spans = Sender("traces", s.url, s.headers, lambda items: _encode.encode_spans(resource(), items), warn, delay=5.0, batch=1024)
        senders.append(spans)
        provider = TracerProvider(resource=Resource(fixed), shutdown_on_exit=False)
        provider.add_span_processor(_Spans(spans))
        trace.set_tracer_provider(provider)
        record_libraries(warn if s.debug else lambda _message: None)

    running = _Running(senders, emit)
    if hasattr(os, "register_at_fork"):
        for x in senders:
            os.register_at_fork(after_in_child=x.after_fork)
    if emit:
        _logs.capture_logging(emit)
        _logs.capture_loguru(emit)
        if s.print_logs:
            _logs.capture_print(emit)
        _crash.watch_crashes(emit)
    _exit.flush_on_exit(running.flush, (lambda: _crash.report_last(emit)) if emit else (lambda: None), _crash.crashed)
    return running
