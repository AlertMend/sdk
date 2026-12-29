"""Sends what the app logs (logging, loguru) and prints as log lines. The app's own output is untouched:
it always comes first, and nothing below may raise into the app."""

from __future__ import annotations

import builtins
import functools
import json
import logging
import re
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

import wrapt

from ._encode import LogLine

MAX_LENGTH = 32 * 1024
DEBUG, INFO, WARN, ERROR, FATAL = (5, "DEBUG"), (9, "INFO"), (13, "WARN"), (17, "ERROR"), (21, "FATAL")
_COLOURS = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_NAMES = {
    "trace": DEBUG,
    "debug": DEBUG,
    "info": INFO,
    "success": INFO,
    "warn": WARN,
    "warning": WARN,
    "error": ERROR,
    "exception": ERROR,
    "critical": FATAL,
    "fatal": FATAL,
}

Emit = Callable[..., None]


class _State(threading.local):
    #: Lines sent by this thread. Many apps hand the lines of logging over to loguru; only loguru's is sent.
    sent = 0
    muted = False

    def __init__(self) -> None:
        self.unfinished: dict[str, str] = {}


_state = _State()

#: The request that last began here. Servers log an error nobody caught just after its request has ended.
last_request: ContextVar[Any] = ContextVar("alertmend_last_request", default=None)


@contextmanager
def muted() -> Iterator[None]:
    """Nothing this thread prints or logs meanwhile is sent: it already is, in another form."""
    before, _state.muted = _state.muted, True
    try:
        yield
    finally:
        _state.muted = before


def level_of(number: int) -> tuple[int, str]:
    return DEBUG if number < 20 else INFO if number < 30 else WARN if number < 40 else ERROR if number < 50 else FATAL


def error_attributes(error: BaseException | None, stack: str | None = None) -> dict[str, Any]:
    if error is None:
        return {}
    kind = type(error)
    name = (
        kind.__qualname__ if kind.__module__ in ("builtins", "__main__") else f"{kind.__module__}.{kind.__qualname__}"
    )
    stack = stack or "".join(traceback.format_exception(kind, error, error.__traceback__))
    return {"exception.type": name, "exception.message": str(error), "exception.stacktrace": stack[-MAX_LENGTH:]}


def _failed_request() -> Any:
    span = last_request.get()
    if span is None or not span.end_time or span.status.is_ok or time.time_ns() - span.end_time > 1_000_000_000:
        return None
    last_request.set(None)
    return span


def make_emit(put: Callable[[LogLine], None]) -> Emit:
    from opentelemetry import trace

    def emit(
        level: tuple[int, str],
        body: str,
        attributes: dict[str, Any],
        *,
        scope: str = "alertmend",
        time_ns: int | None = None,
    ) -> None:
        if _state.muted:
            return
        body = _COLOURS.sub("", body)[:MAX_LENGTH]
        if not body.strip():
            return
        ctx = trace.get_current_span().get_span_context()
        if not ctx.is_valid and "exception.type" in attributes and (request := _failed_request()) is not None:
            ctx = request.get_span_context()
        ids = (ctx.trace_id, ctx.span_id, int(ctx.trace_flags)) if ctx.is_valid else (0, 0, 0)
        put(LogLine(time_ns or time.time_ns(), *level, body, attributes, scope, *ids))
        _state.sent += 1

    return emit


# ---- logging ---------------------------------------------------------------------------------------------

_OWN_FIELDS = {
    *logging.LogRecord("", 0, "", 0, "", (), None).__dict__,
    "message",
    "asctime",
    "taskName",
    "color_message",
}


def _extra(record: logging.LogRecord) -> dict[str, Any]:
    """What the app passed as extra={...}. Only plain values: the text of any object could be slow to make."""
    return {k: v for k, v in record.__dict__.items() if k not in _OWN_FIELDS and isinstance(v, (str, int, float))}


def capture_logging(emit: Emit) -> None:
    """Every line a logger lets through, at the one point they all pass. A handler on the root logger would
    miss those of uvicorn and gunicorn, which do not reach it, would be removed by the app's own logging
    configuration, and would turn logging.basicConfig() into a no-op."""
    original = logging.Logger.callHandlers

    @functools.wraps(original)
    def callHandlers(self: logging.Logger, record: logging.LogRecord) -> None:
        before = _state.sent
        original(self, record)
        if _state.sent != before or _state.muted or record.name.startswith("opentelemetry"):
            return
        try:
            error = record.exc_info[1] if record.exc_info else None
            attributes = {
                "log.source": "logging",
                "code.file.path": record.pathname,
                "code.function.name": record.funcName,
                "code.line.number": record.lineno,
                **_extra(record),
                **error_attributes(error),
            }
            emit(
                level_of(record.levelno),
                record.getMessage(),
                attributes,
                scope=record.name,
                time_ns=int(record.created * 1e9),
            )
        except Exception:  # never the app's problem
            pass

    logging.Logger.callHandlers = callHandlers  # type: ignore[method-assign]


# ---- loguru ----------------------------------------------------------------------------------------------


def capture_loguru(emit: Emit) -> None:
    wrapt.register_post_import_hook(lambda module: _watch_loguru(module.logger, emit), "loguru")


def _watch_loguru(logger: Any, emit: Emit) -> None:
    """loguru writes by itself, not through logging. Its levels belong to its outputs, so a line is sent when
    at least one of the app's own outputs shows it."""
    cls = type(logger)
    add, remove = cls.add, cls.remove

    def number(level: Any) -> int:
        return level if isinstance(level, int) else logger.level(level).no

    from loguru import _defaults

    outputs = {0: number(_defaults.LOGURU_LEVEL)} if _defaults.LOGURU_AUTOINIT else {}

    def sink(message: Any) -> None:
        try:
            r = message.record
            if not outputs or r["level"].no < min(outputs.values()):
                return
            attributes = {
                "log.source": "loguru",
                "code.file.path": r["file"].path,
                "code.function.name": r["function"],
                "code.line.number": r["line"],
                **{k: v for k, v in r["extra"].items() if isinstance(v, (str, int, float))},
                **error_attributes(r["exception"].value if r["exception"] else None),
            }
            emit(
                level_of(r["level"].no),
                r["message"],
                attributes,
                scope=r["name"] or "loguru",
                time_ns=int(r["time"].timestamp() * 1e9),
            )
        except Exception:  # never the app's problem
            pass

    def watch() -> None:
        add(logger, sink, level=0, format="{message}")

    @functools.wraps(add)
    def added(self: Any, *args: Any, **kwargs: Any) -> int:
        number_of = add(self, *args, **kwargs)
        outputs[number_of] = number(kwargs.get("level", _defaults.LOGURU_LEVEL))
        return number_of

    @functools.wraps(remove)
    def removed(self: Any, handler_id: int | None = None) -> None:
        remove(self, handler_id)
        if handler_id is None:  # all of them, which most apps start with
            outputs.clear()
            watch()
        else:
            outputs.pop(handler_id, None)

    cls.add, cls.remove = added, removed
    watch()


# ---- print -----------------------------------------------------------------------------------------------


def _level_in_json(text: str) -> tuple[int, str] | None:
    """Apps that print JSON (structlog does) have the level in it."""
    if not (text.startswith("{") and text.endswith("}")):
        return None
    try:
        data = json.loads(text)
        return _NAMES.get(str(data.get("level") or data.get("severity") or "").lower())
    except ValueError:
        return None


def capture_print(emit: Emit) -> None:
    original = builtins.print

    @functools.wraps(original)
    def print(*args: Any, **kwargs: Any) -> None:
        file = kwargs.get("file")
        name = "stdout" if file is None or file is sys.stdout else "stderr" if file is sys.stderr else ""
        if _state.muted or not name:
            return original(*args, **kwargs)
        # Once here, so that a value's own text is not made twice.
        args = tuple([a if type(a) is str else str(a) for a in args])
        # Celery turns what a task prints into log lines, one for each piece. It is sent as printed.
        with muted():
            original(*args, **kwargs)
        try:
            sep, end = kwargs.get("sep"), kwargs.get("end")
            text = (" " if sep is None else sep).join(args) + ("\n" if end is None else end)
            # print("..", end="") writes part of a line; it is sent once the line is complete.
            text = _state.unfinished.pop(name, "") + text
            if not text.endswith("\n") and len(text) < MAX_LENGTH:
                _state.unfinished[name] = text
                return
            text = text.rstrip("\r\n")
            emit(
                _level_in_json(text) or (ERROR if name == "stderr" else INFO),
                text,
                {"log.source": "print"},
                scope="print",
            )
        except Exception:  # never the app's problem
            pass

    builtins.print = print

    # traceback.print_exc() prints an error line by line; it is sent as one.
    if not hasattr(traceback.TracebackException, "print"):  # Python 3.10
        _watch_print_exception(emit)
        return
    show = traceback.TracebackException.print

    @functools.wraps(show)
    def shown(self: Any, *args: Any, **kwargs: Any) -> None:
        with muted():
            show(self, *args, **kwargs)
        try:
            if _state.muted or kwargs.get("file") not in (None, sys.stdout, sys.stderr):
                return
            last = "".join(self.format_exception_only()).strip()
            name, _, message = last.partition(": ")
            attributes = {
                "log.source": "traceback",
                "exception.type": name,
                "exception.message": message,
                "exception.stacktrace": "".join(self.format())[-MAX_LENGTH:],
            }
            emit(ERROR, last, attributes, scope="traceback")
        except Exception:  # never the app's problem
            pass

    traceback.TracebackException.print = shown  # type: ignore[method-assign]


def _watch_print_exception(emit: Emit) -> None:
    original = traceback.print_exception

    @functools.wraps(original)
    def print_exception(*args: Any, **kwargs: Any) -> None:
        with muted():
            original(*args, **kwargs)
        try:
            file = kwargs.get("file", args[4] if len(args) > 4 else None)
            error = next((a for a in (*args[:2], kwargs.get("value")) if isinstance(a, BaseException)), None)
            if _state.muted or error is None or file not in (None, sys.stdout, sys.stderr):
                return
            last = "".join(traceback.format_exception_only(type(error), error)).strip()
            emit(ERROR, last, {"log.source": "traceback", **error_attributes(error)}, scope="traceback")
        except Exception:  # never the app's problem
            pass

    traceback.print_exception = print_exception
