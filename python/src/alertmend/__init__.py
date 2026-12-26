"""Sends traces, logs and crashes from a Python app to AlertMend.

Importing this starts it: through `alertmend-run python app.py`, or with `import alertmend` as the first
line of the app. It must never break or stop the app it is loaded into.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from typing import Any

__all__ = ["capture_error", "flush", "set_attributes", "started"]


def _version() -> str:
    try:
        from importlib.metadata import version

        return version("alertmend")
    except Exception:  # run from a source folder that was never installed
        return "0.0.0"


__version__ = _version()


def _warn(message: str) -> None:
    try:
        sys.stderr.write(f"[alertmend] {message}\n")
    except Exception:  # nowhere to say it
        pass


def _other_tracer() -> str:
    """Another tracer already in this process. Two would record every request twice."""
    api = sys.modules.get("opentelemetry.trace")
    if api is not None and not isinstance(api.get_tracer_provider(), api.ProxyTracerProvider):
        return "OpenTelemetry"
    if "ddtrace" in sys.modules:
        return "Datadog"
    return ""


def _load() -> Any:
    try:
        from ._settings import read_settings

        settings = read_settings()
        if not settings.ok:
            if settings.reason:
                _warn(f"Not started: {settings.reason}")
            return None
        other = _other_tracer()
        if other:
            _warn(f"Not started: {other} is already running in this app.")
            return None
        from ._start import start

        running = start(settings, _warn, __version__)
        if settings.debug:
            what = " and ".join([s for s, on in (("traces", settings.traces), ("logs", settings.logs)) if on])
            _warn(f'Sending {what} for "{settings.service}" to {settings.url}.')
        return running
    except Exception as e:
        _warn(f"Not started: {e}")
        return None


_running = _load()

#: False when it is turned off, a setting is missing or another tracer is already running.
started: bool = _running is not None


def set_attributes(attributes: Mapping[str, Any]) -> None:
    """Adds your own data, such as an order ID, to the request being handled."""
    if _running:
        _running.set_attributes(attributes)


def capture_error(error: BaseException, attributes: Mapping[str, Any] | None = None) -> None:
    """Reports an error your code handled, with the request it happened in."""
    if _running:
        _running.capture_error(error, attributes or {})


def flush(timeout: float = 5.0) -> bool:
    """Sends everything still waiting. Call it before os._exit(). False when it could not in time."""
    return _running.flush(timeout) if _running else True
