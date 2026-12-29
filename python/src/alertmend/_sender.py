"""Keeps what the app produced and sends it in the background.

The app's threads only ever append to a list. They take no lock, so a request never waits for AlertMend, a
log line written inside a signal handler cannot block, and a fork cannot copy a lock that someone holds.
"""

from __future__ import annotations

import gzip
import os
import sys
import time
from _queue import Empty, SimpleQueue  # the C one: gevent replaces the one in `queue`
from collections import deque
from collections.abc import Callable, Sequence
from typing import Any

TIMEOUT = 10.0
RETRY = (429, 500, 502, 503, 504)
WAITS = (1, 2, 4, 8)
#: A problem is said again at most this often, so an early blip does not hide a later one.
SAY_EVERY = 300.0
#: The longest Retry-After that is honoured; longer ones wait this long.
MAX_RETRY_AFTER = 60.0


def _native_start() -> Callable[..., Any]:
    """Starts a real thread, also in an app where gevent has replaced threads: ours must not block its loop."""
    monkey = sys.modules.get("gevent.monkey")
    if monkey is not None:
        return monkey.get_original("_thread", "start_new_thread")
    import _thread

    return _thread.start_new_thread


# As this process had it before anything could replace it.
_start_thread = _native_start()


def _native_lock() -> Any:
    monkey = sys.modules.get("gevent.monkey")
    if monkey is not None:
        return monkey.get_original("_thread", "allocate_lock")()
    import _thread

    return _thread.allocate_lock()


def _retry_after(value: str | None) -> float | None:
    """Seconds from a Retry-After header: a number, or an HTTP date."""
    if not value:
        return None
    try:
        return max(0.0, min(float(value), MAX_RETRY_AFTER))
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime

        return max(0.0, min(parsedate_to_datetime(value).timestamp() - time.time(), MAX_RETRY_AFTER))
    except (TypeError, ValueError, OverflowError):
        return None


def _opener() -> Any:
    import ssl
    import urllib.request

    import certifi

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        # Following one would turn the POST into a GET, and take the key to another address.
        def redirect_request(self, *_args: Any) -> None:
            return None

    tls = ssl.create_default_context()
    if not os.environ.get("SSL_CERT_FILE"):
        tls.load_verify_locations(certifi.where())
    # Only the environment: asking macOS for its proxy settings crashes in a forked process.
    proxies = urllib.request.ProxyHandler(urllib.request.getproxies_environment())
    return urllib.request.build_opener(proxies, urllib.request.HTTPSHandler(context=tls), NoRedirect)


class Sender:
    """Sends one kind of data: 'traces' or 'logs'."""

    def __init__(
        self,
        what: str,
        url: str,
        headers: dict[str, str],
        encode: Callable[[Sequence[Any]], bytes],
        warn: Callable[[str], None],
        *,
        delay: float,
        batch: int,
        limit: int = 16384,
    ):
        self.what = what
        self._base = url
        self._url = f"{url}/v1/{what}"
        self._headers = {**headers, "Content-Type": "application/json", "Content-Encoding": "gzip"}
        self._encode = encode
        self._warn = warn
        self._delay, self._batch, self._limit = delay, batch, limit
        self._http: Any = None
        self._said_at: dict[str, float] = {}
        self._failing = False
        self._dropped = 0
        self._reset()

    def _reset(self) -> None:
        self._items: deque[Any] = deque()
        # None: items are waiting. A queue: send now, and say so there.
        self._work: SimpleQueue = SimpleQueue()
        self._hurry: SimpleQueue = SimpleQueue()
        self._asked = False
        self._hurried = False
        self._running = False
        self._loading = False
        self._deadline: float | None = None
        # Only ever tried without waiting, so a request, a signal handler or gevent never blocks on it.
        self._starting = _native_lock()

    def before_fork(self) -> None:
        """Waits for the thread if it is loading modules, which it does once. The child would copy the lock of
        such a module, and wait for it forever. Odoo and gunicorn fork each of their workers."""
        end = time.monotonic() + 2
        while self._loading and time.monotonic() < end:
            time.sleep(0.001)

    def after_fork(self) -> None:
        """In a forked child: the waiting items are the parent's to send, and its thread is not here."""
        self._http = None
        self._reset()

    def put(self, item: Any) -> None:
        if len(self._items) >= self._limit:
            self._dropped += 1  # said from the sender's thread, never from here
            return
        self._items.append(item)
        if not self._asked:
            self._asked = True
            self._work.put(None)
            self._ensure_thread()
        # A full batch does not wait for the delay. In an app this busy the list would run over.
        if len(self._items) >= self._batch and not self._hurried:
            self._hurried = True
            self._hurry.put(None)

    def _ensure_thread(self) -> bool:
        if self._running:
            return True
        # Two threads logging at the same moment must not start two senders. The one that loses
        # goes on: its item is in the list, and the winner's thread sends it.
        if not self._starting.acquire(False):
            return True
        try:
            if self._running:
                return True
            self._running = True
            try:
                _start_thread(self._run, (self._work,))
            except RuntimeError:  # the interpreter is ending; flush() sends from its own thread
                self._running = False
            return self._running
        finally:
            self._starting.release()

    def _run(self, work: SimpleQueue) -> None:
        _not_recorded()
        while True:
            answer = work.get()
            if answer is None:
                try:
                    self._hurry.get(timeout=self._delay)
                except Empty:
                    pass
            self._asked = self._hurried = False
            self._send_waiting()
            if answer is not None:
                answer.put(not self._items)

    def hurry(self, timeout: float) -> None:
        """Starts sending what is waiting, without waiting for it. flush() comes next."""
        self._deadline = time.monotonic() + timeout
        if self._items and self._ensure_thread():
            self._hurry.put(None)

    def flush(self, timeout: float) -> bool:
        """Sends what is waiting, at most this long."""
        self._deadline = time.monotonic() + timeout
        try:
            if not self._ensure_thread():
                _not_recorded()
                self._send_waiting()
                return not self._items
            answer: SimpleQueue = SimpleQueue()
            self._work.put(answer)
            self._hurry.put(None)
            return bool(answer.get(timeout=timeout))
        except Empty:
            return False
        finally:
            self._deadline = None

    def _send_waiting(self) -> None:
        if self._dropped:
            dropped, self._dropped = self._dropped, 0
            self._say(
                f"{dropped} dropped because {self._limit} were already waiting. "
                "The app produces more than can be sent.",
                kind="dropped",
            )
        for _ in range(len(self._items) // self._batch + 1):
            batch: list[Any] = []
            while self._items and len(batch) < self._batch:
                batch.append(self._items.popleft())
            if not batch:
                return
            try:
                sent = self._post(gzip.compress(self._encode(batch), 5))
            except Exception as e:  # a value that cannot be sent must not end the thread
                self._say(f"{type(e).__name__}: {e}")
                sent = True
            if not sent and self._deadline is not None:
                self._items.extendleft(reversed(batch))
                return

    def _post(self, body: bytes) -> bool:
        self._loading = self._http is None
        try:
            import urllib.error
            import urllib.request

            if self._http is None:
                self._http = _opener()
        finally:
            self._loading = False
        for wait in (*WAITS, None):
            left = TIMEOUT if self._deadline is None else self._deadline - time.monotonic()
            if left <= 0:
                return False
            try:
                with self._http.open(
                    urllib.request.Request(self._url, body, self._headers), timeout=min(TIMEOUT, left)
                ) as r:
                    r.read()
                if self._failing:
                    self._failing = False
                    self._said_at.pop("failed", None)
                    self._warn(f"Sending {self.what} again.")
                return True
            except urllib.error.HTTPError as e:
                with e:
                    code, why = e.code, str(e.reason)
                    asked = (
                        _retry_after(e.headers.get("Retry-After") if e.headers else None)
                        if code in (429, 503)
                        else None
                    )
            except Exception as e:  # no connection, a timeout, a wrong certificate
                code, why = 0, str(getattr(e, "reason", "") or e or type(e).__name__)
                asked = None
            self._failing = True
            if code in (401, 403):
                self._say(f"AlertMend did not accept the key ({code}). Check ALERTMEND_KEY.")
                return False
            self._say(f"{why}{f' ({code})' if code else ''}. Check that {self._base} can be reached.")
            # Trying again cannot help, or the app is ending.
            if (code and code not in RETRY) or wait is None or self._deadline is not None:
                return False
            try:
                self._hurry.get(timeout=wait if asked is None else asked)
            except Empty:
                pass
        return False

    def _say(self, why: str, kind: str = "failed") -> None:
        """Says why data does not arrive, at most once every SAY_EVERY seconds for each kind of problem."""
        now = time.monotonic()
        if now - self._said_at.get(kind, -SAY_EVERY) >= SAY_EVERY:
            self._said_at[kind] = now
            self._warn(f"Could not send {self.what}: {why}" if kind == "failed" else f"{self.what.capitalize()}: {why}")


def _not_recorded() -> None:
    """The requests this makes are not the app's."""
    from opentelemetry import context
    from opentelemetry.context import _SUPPRESS_INSTRUMENTATION_KEY

    context.attach(context.set_value(_SUPPRESS_INSTRUMENTATION_KEY, True))
