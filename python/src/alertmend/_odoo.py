"""Odoo's page requests and scheduled jobs, for Odoo 17 to 20.

Odoo has a web layer of its own that no OpenTelemetry package knows, so its queries had nothing to belong
to. Every request passes one function and every job another, and those two are recorded here. Nothing below
may be a reason for Odoo to fail: what cannot be read is left out.
"""

from __future__ import annotations

import atexit
import functools
import os
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import wrapt
from opentelemetry import context, trace
from opentelemetry.trace import SpanKind, Status, StatusCode

from ._quiet import quiet
from ._sender import _start_thread

# A page loads dozens of these. They are files on the disk, without a single query.
_FILES = re.compile(r"/[^/]+/static/")


def _request() -> Any:
    """The request or job that is running, not the step in it."""
    span = trace.get_current_span()
    return getattr(span, "_alertmend_request", None) or span


@quiet
def _name(span: Any, route: str) -> None:
    method = span.attributes.get("http.method") or span.attributes.get("http.request.method")
    span.set_attribute("http.route", route)
    span.update_name(f"{method} {route}")


@quiet
def _failed(error: BaseException) -> None:
    span = _request()
    span.record_exception(error)
    span.set_status(Status(StatusCode.ERROR, f"{type(error).__name__}: {error}"))


class _TimeLimit:
    """Odoo kills a worker that is busy for too long (limit_time_real, 120 s), and its log does not say with what.
    The recording ends just before that, so the request is there with the query it was waiting for."""

    # Odoo's clock starts up to 4 s before the request does, and sending takes a second or two.
    EARLY = 8

    def __init__(self, cut: Callable[..., None]):
        self._cut = cut
        self._pid = 0
        self._running: dict[Any, tuple[float, int]] = {}

    def watch(self, span: Any, setting: str) -> None:
        import odoo  # type: ignore[import-not-found]
        from odoo.tools import config  # type: ignore[import-not-found]

        limit = config[setting]
        if limit == -1:  # jobs: the same as for requests
            limit = config["limit_time_real"]
        # Without workers nothing is killed, and the process for the chat has no limit.
        if not config["workers"] or getattr(odoo, "evented", False) or not limit or limit <= self.EARLY:
            return
        if self._pid != os.getpid():
            self._pid, self._running = os.getpid(), {}
            _start_thread(self._look, ())
        self._running[span] = (time.monotonic() + limit - self.EARLY, limit)

    def _look(self) -> None:
        while True:
            time.sleep(1)
            quiet(self._end_late)()

    def _end_late(self) -> None:
        for span, (until, limit) in list(self._running.items()):
            late = time.monotonic() > until
            if late or span.end_time:
                del self._running[span]
            if late and not span.end_time:
                self._cut(f"Still running just before Odoo's time limit of {limit} s, where Odoo stops it.", span)
                trace.get_tracer_provider().force_flush(4000)  # type: ignore[attr-defined]


# ---- requests --------------------------------------------------------------------------------------------


@quiet
def _began(span: Any, _environ: Any) -> None:
    # The address can hold the key to a customer's order, or the one to set a new password.
    for name in ("http.target", "http.url", "url.full"):
        if "?" in span.attributes.get(name, ""):
            span.set_attribute(name, span.attributes[name].partition("?")[0])
    if span.attributes.get("url.query"):
        span.set_attribute("url.query", "")
    # Until its route is known. The address itself would be a new name for every one a crawler tries.
    span.update_name(span.name.partition(" ")[0])


@quiet
def _answered(span: Any, environ: Any, status: str, _headers: Any) -> None:
    # Pages made in Odoo's website editor have no route, only an address.
    if "http.route" not in span.attributes and status.startswith("2"):
        _name(span, environ.get("PATH_INFO") or "/")


@quiet
def _matched(request: Any, rule: Any) -> None:
    span = _request()
    _name(span, rule.rule)
    if request.db:
        span.set_attribute("odoo.database", request.db)


def _is_failure(error: BaseException) -> bool:
    """What Odoo itself logs as an error. Not what it only tells the user: a missing field, no access, signed out."""
    from odoo import exceptions, http  # type: ignore[import-not-found]
    from werkzeug.exceptions import HTTPException

    if isinstance(error, HTTPException):
        return (error.code or 0) >= 500
    signed_out = getattr(http, "session", http).SessionExpiredException
    return not isinstance(error, (exceptions.UserError, exceptions.RedirectWarning, signed_out))


def _on_http(http: Any, limit: _TimeLimit) -> None:
    from opentelemetry.instrumentation.wsgi import OpenTelemetryMiddleware

    # One file until Odoo 19, a package since 20.
    router, dispatchers = getattr(http, "router", http), getattr(http, "dispatcher", http)._dispatchers
    serve = router.Application.__call__

    def began(span: Any, environ: Any) -> None:
        _began(span, environ)
        quiet(limit.watch)(span, "limit_time_real")

    # One for each Odoo server in this process, of which there is one.
    @functools.cache
    def recorded(app: Any) -> Any:
        return OpenTelemetryMiddleware(functools.partial(serve, app), began, _answered)

    @functools.wraps(serve)
    def __call__(self: Any, environ: Any, start_response: Any) -> Any:
        # A websocket stays open for hours, for the chat. It would be the slowest request of all.
        if _FILES.match(environ.get("PATH_INFO") or "") or environ.get("HTTP_UPGRADE", "").lower() == "websocket":
            return serve(self, environ, start_response)
        return recorded(self)(environ, start_response)

    router.Application.__call__ = __call__

    chooser = router if hasattr(router, "_set_request_dispatcher") else http.Request
    choose = chooser._set_request_dispatcher

    @functools.wraps(choose)
    def _set_request_dispatcher(request: Any, rule: Any) -> Any:
        _matched(request, rule)
        return choose(request, rule)

    chooser._set_request_dispatcher = _set_request_dispatcher

    # A screen that fails still gets "200 OK", with the error in the text of the answer.
    def watch(dispatcher: Any) -> None:
        handle = dispatcher.handle_error

        @functools.wraps(handle)
        def handle_error(self: Any, exc: Exception) -> Any:
            _note_error(exc)
            return handle(self, exc)

        dispatcher.handle_error = handle_error

    for dispatcher in {*dispatchers.values()}:
        if "handle_error" in vars(dispatcher):
            watch(dispatcher)


@quiet
def _note_error(error: BaseException) -> None:
    if _is_failure(error):
        _failed(error)


@quiet
def _called(model: Any, method: str) -> None:
    """All screens load and save through one address. The model and its method say which one it was."""
    span = _request()
    if "odoo.model" in span.attributes or not hasattr(model, method):
        return
    span.set_attributes({"odoo.model": model._name, "odoo.method": method})
    if span.kind is SpanKind.SERVER:
        _name(span, f"{span.attributes['http.route'].partition('/<')[0]}/{model._name}/{method}")


def _on_calls(module: Any) -> None:
    call = getattr(module, "call_kw", None)
    if call is None:  # it moved from odoo.api to odoo.service.model in Odoo 19
        return

    @functools.wraps(call)
    def call_kw(model: Any, name: str, *args: Any, **kwargs: Any) -> Any:
        _called(model, name)
        return call(model, name, *args, **kwargs)

    module.call_kw = call_kw


# ---- scheduled jobs --------------------------------------------------------------------------------------


@contextmanager
def _job(name: str, database: str, limit: _TimeLimit) -> Iterator[None]:
    # A context of its own: the loop that looks for jobs is not recorded, the job is.
    token = context.attach(context.Context())
    try:
        with trace.get_tracer("alertmend.odoo").start_as_current_span(
            f"Scheduled job: {name}", kind=SpanKind.CONSUMER, attributes={"odoo.job": name, "odoo.database": database}
        ) as span:
            quiet(limit.watch)(span, "limit_time_real_cron")
            yield
    finally:
        context.detach(token)


def _on_jobs(module: Any, limit: _TimeLimit) -> None:
    from opentelemetry.instrumentation.utils import suppress_instrumentation

    cls: Any = next(c for c in vars(module).values() if isinstance(c, type) and "_callback" in vars(c))
    run, looking = cls._callback, vars(cls)["_process_jobs"]
    look = looking.__func__

    @functools.wraps(run)
    def _callback(self: Any, cron_name: str, *args: Any, **kwargs: Any) -> Any:
        with _job(str(cron_name), self.env.cr.dbname, limit):
            return run(self, cron_name, *args, **kwargs)

    # Odoo asks its database for work every minute. Without this each of those queries is a trace.
    @functools.wraps(look)
    def _process_jobs(*args: Any, **kwargs: Any) -> Any:
        with suppress_instrumentation():
            return look(*args, **kwargs)

    cls._callback = _callback
    cls._process_jobs = type(looking)(_process_jobs)  # a class method until Odoo 19, a static one since 20

    # Odoo 17 does not pass the error on.
    handle = getattr(cls, "_handle_callback_exception", None)
    if handle is not None:

        @functools.wraps(handle)
        def _handle_callback_exception(self: Any, cron_name: str, action: Any, job: Any, error: Any) -> Any:
            _failed(error)
            return handle(self, cron_name, action, job, error)

        cls._handle_callback_exception = _handle_callback_exception


def record_odoo(say: Callable[[str], None], cut: Callable[..., None]) -> None:
    limit = _TimeLimit(cut)

    def hook(name: str, record: Callable[[Any], None]) -> None:
        def on_import(module: Any) -> None:
            try:
                record(module)
            except Exception as e:
                say(f"{name} is not recorded: {e}")

        wrapt.register_post_import_hook(on_import, name)

    def on_http(module: Any) -> None:
        _on_http(module, limit)
        # A worker past limit_time_cpu ends by itself, in the middle of its request.
        atexit.register(cut, "Odoo stopped its worker while this was still running.")

    hook("odoo.http", on_http)
    hook("odoo.api", _on_calls)
    hook("odoo.service.model", _on_calls)
    hook("odoo.addons.base.models.ir_cron", lambda module: _on_jobs(module, limit))
