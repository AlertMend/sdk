"""Sends what is still waiting when the app ends on its own or is told to stop."""

from __future__ import annotations

import atexit
import os
import signal
import threading
from collections.abc import Callable
from typing import Any

import wrapt

WAIT = 1.5
WAIT_AFTER_CRASH = 3.0


class _Anchor:
    """multiprocessing keeps its after-fork calls for as long as their object lives."""


_anchor = _Anchor()


def flush_on_exit(flush: Callable[[float], Any], at_end: Callable[[], None], crashed: Callable[[], bool]) -> None:
    def last() -> None:
        try:
            at_end()
            flush(WAIT_AFTER_CRASH if crashed() else WAIT)
        except Exception:  # the app is ending anyway
            pass

    # Registered before the app's own, so it runs after them.
    atexit.register(last)

    # Python ends at once on SIGTERM, without atexit, unless the app handles it. An app that does replaces
    # this; uvicorn puts it back and sends the signal again when it is done.
    if threading.current_thread() is threading.main_thread() and signal.getsignal(signal.SIGTERM) is signal.SIG_DFL:

        def on_term(signum: int, _frame: Any) -> None:
            try:
                flush(WAIT)
            finally:
                signal.signal(signum, signal.SIG_DFL)
                os.kill(os.getpid(), signum)

        signal.signal(signal.SIGTERM, on_term)

    # A forked multiprocessing or Celery worker ends with os._exit(), which skips atexit.
    def in_children(util: Any) -> None:
        util.register_after_fork(_anchor, lambda _: util.Finalize(None, flush, args=(WAIT,), exitpriority=-1000))

    for name in ("multiprocessing.util", "billiard.util"):
        wrapt.register_post_import_hook(in_children, name)

    def in_celery(signals: Any) -> None:
        signals.worker_process_shutdown.connect(lambda **_: flush(WAIT), weak=False)

    wrapt.register_post_import_hook(in_celery, "celery.signals")
