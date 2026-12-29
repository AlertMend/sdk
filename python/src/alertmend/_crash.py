"""Reports an error nobody caught. Python still prints it and ends as it would without this package, and an
app's own sys.excepthook still runs. What is waiting is sent as the process ends (_exit.py)."""

from __future__ import annotations

import sys
import threading
from typing import Any

from ._logs import ERROR, FATAL, Emit, error_attributes, muted

_reported: BaseException | None = None


def crashed() -> bool:
    return _reported is not None


def _report(emit: Emit, error: BaseException | None) -> None:
    global _reported
    # Ctrl+C is not a crash.
    if error is None or error is _reported or isinstance(error, (KeyboardInterrupt, SystemExit)):
        return
    _reported = error
    emit(
        FATAL,
        f"App crashed: {type(error).__name__}: {error}",
        {"log.source": "uncaught error", **error_attributes(error)},
    )


def report_last(emit: Emit) -> None:
    """At the end of the process: a crash whose hook the app replaced with its own."""
    _report(emit, getattr(sys, "last_value", None))


def watch_crashes(emit: Emit) -> None:
    before = sys.excepthook

    def excepthook(kind: Any, error: Any, tb: Any) -> None:
        try:
            _report(emit, error)
        except Exception:  # the app is ending anyway
            pass
        with muted():
            before(kind, error, tb)

    sys.excepthook = excepthook
    thread_before = threading.excepthook

    def thread_excepthook(args: Any) -> None:
        try:
            if args.exc_value is not None and not isinstance(args.exc_value, SystemExit):
                name = args.thread.name if args.thread else ""
                emit(
                    ERROR,
                    f"Thread stopped: {type(args.exc_value).__name__}: {args.exc_value}",
                    {"log.source": "uncaught error", "thread.name": name, **error_attributes(args.exc_value)},
                )
        except Exception:  # never the app's problem
            pass
        with muted():
            thread_before(args)

    threading.excepthook = thread_excepthook
