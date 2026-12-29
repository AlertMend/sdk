"""Calls to OpenAI: Responses, Chat Completions and Embeddings, each a step with its model and tokens.

However the app makes one (sync, async, streamed, `.parse()`, `.stream()`, a raw answer), it passes one function
of OpenAI's library, and is recorded there. That covers the Responses API and version 3 of the library, and the app
always gets the library's own objects. Questions and answers are not sent.
"""

from __future__ import annotations

import datetime
import json
import time
import weakref
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from typing import Any

import wrapt
from opentelemetry import trace
from opentelemetry.trace import SpanKind, Status, StatusCode

from ._quiet import quiet

#: Where the library sends a call -> what it is. Responses are a chat too, as in OpenTelemetry's conventions.
CALLS = {"/responses": "chat", "/chat/completions": "chat", "/embeddings": "embeddings"}
#: How many seconds a streamed answer took to begin.
FIRST_WORD = "gen_ai.response.time_to_first_chunk"


def _get(o: Any, *names: str) -> Any:
    """The first of these that is there, in an answer as an object or as plain JSON."""
    for name in names:
        value = o.get(name) if isinstance(o, dict) else getattr(o, name, None)
        if value is not None:
            return value
    return None


def _known(attributes: dict[str, Any]) -> dict[str, Any]:
    # Older versions of the library mark what the app left out with an object of their own.
    return {k: v for k, v in attributes.items() if isinstance(v, (str, int, float))}


def _has_words(kind: Any, part: Any) -> bool:
    """Whether this part of a streamed answer has something of the answer: text, thoughts or a tool to call."""
    if kind:
        return str(kind).endswith(".delta")
    for choice in _get(part, "choices") or []:
        delta = _get(choice, "delta")
        words = (
            delta
            if isinstance(delta, dict)
            else getattr(delta, "__dict__", {}) | (getattr(delta, "model_extra", None) or {})
        )
        if any(value for name, value in words.items() if name != "role"):
            return True
    return False


class _Step:
    """One call, until the app has the whole answer."""

    def __init__(self, operation: str, client: Any, body: Any):
        model = _get(body, "model")
        url = getattr(client, "base_url", None)
        attributes = {
            "gen_ai.operation.name": operation,
            "gen_ai.system": "openai",
            "gen_ai.request.model": model,
            "gen_ai.request.max_tokens": _get(body, "max_output_tokens", "max_completion_tokens", "max_tokens"),
            "gen_ai.request.temperature": _get(body, "temperature"),
            "gen_ai.request.top_p": _get(body, "top_p"),
            "server.address": _get(url, "host"),
            "server.port": _get(url, "port"),
        }
        self._span: Any = trace.get_tracer("alertmend.openai").start_span(
            f"{operation} {model}", kind=SpanKind.CLIENT, attributes=_known(attributes)
        )
        self._answer: dict[str, Any] = {}
        self._reasons: list[str] = []
        self._streamed = False
        self._last: int | None = None  # when the last part of a streamed answer came

    @contextmanager
    def until_error(self) -> Iterator[None]:
        try:
            yield
        except GeneratorExit:  # the app left its loop, and may go on reading
            raise
        except BaseException as e:
            if isinstance(e, Exception) and not isinstance(e, (StopIteration, StopAsyncIteration)):  # nor if cancelled
                self.fail(type(e).__qualname__, str(e))
            self.end()
            raise

    @contextmanager
    def sending(self) -> Iterator[None]:
        with self.until_error(), trace.use_span(self._span, record_exception=False, set_status_on_exception=False):
            yield

    @quiet
    def fail(self, kind: str, message: str) -> None:
        self._span.set_attribute("error.type", kind)
        self._span.set_status(Status(StatusCode.ERROR, message))

    @quiet
    def end(self, at: int | None = None) -> None:
        if self._span.is_recording():
            self._span.set_attributes(self._answer)
            if self._reasons:
                self._span.set_attribute("gen_ai.response.finish_reasons", self._reasons)
            self._span.end(at)

    @quiet
    def watch(self, answer: Any) -> None:
        """What the library hands to the app."""
        http = getattr(answer, "http_response", None)
        if http is not None:
            self._raw(answer, http)
        elif hasattr(answer, "_iterator"):
            self.watch_stream(answer)
        else:
            self._read(answer)
            self.end()

    @quiet
    def _read(self, r: Any) -> None:
        usage, status, choices = _get(r, "usage"), _get(r, "status"), _get(r, "choices")
        asked = _get(usage, "input_tokens_details", "prompt_tokens_details")
        self._answer |= _known(
            {
                "gen_ai.response.id": _get(r, "id"),
                "gen_ai.response.model": _get(r, "model"),
                "gen_ai.usage.input_tokens": _get(usage, "input_tokens", "prompt_tokens"),
                "gen_ai.usage.output_tokens": _get(usage, "output_tokens", "completion_tokens"),
                # Parts of the question: what the provider still had from an earlier call, and what it keeps.
                "gen_ai.usage.cache_read.input_tokens": _get(asked, "cached_tokens"),
                "gen_ai.usage.cache_creation.input_tokens": _get(asked, "cache_write_tokens"),
            }
        )
        if choices:
            self._reasons += [reason for c in choices if (reason := _get(c, "finish_reason"))]
        elif status == "completed":
            output = _get(r, "output")
            self._reasons = ["tool_call" if output and _get(output[-1], "type") == "function_call" else "stop"]
        elif status == "incomplete":
            self._reasons = [_get(_get(r, "incomplete_details"), "reason") or status]
        if error := _get(r, "error"):
            self.fail(str(_get(error, "code") or "error"), str(_get(error, "message") or ""))

    def _raw(self, answer: Any, http: Any) -> None:
        """The app asked for the raw answer. It is all here already, or the app reads it by itself, or it makes a
        stream of it, which _on_init sees."""
        http._alertmend_step = self
        gone = weakref.finalize(answer, self._raw_end, http)
        try:
            _ = http.content
        except Exception:  # not read yet
            return
        gone()

    @quiet
    def _raw_end(self, http: Any) -> None:
        if self._streamed:
            return
        at = None
        try:
            at = self._span.start_time + http.elapsed // datetime.timedelta(microseconds=1) * 1000
            self._read(json.loads(http.content))
        except Exception:  # the app did not read it, or it is a stream's text
            pass
        self.end(at)

    @quiet
    def watch_stream(self, stream: Any) -> None:
        self._streamed = True
        self._last = time.time_ns()
        stream._alertmend_step = self
        # An app that leaves its loop early tells nobody, and Python may notice much later.
        weakref.finalize(stream, self.left)

    def left(self) -> None:
        self.end(self._last)

    @quiet
    def part(self, part: Any) -> None:
        self._last = time.time_ns()
        kind = _get(part, "type")
        if FIRST_WORD not in self._answer and _has_words(kind, part):
            self._answer[FIRST_WORD] = (self._last - self._span.start_time) / 1e9
        if kind == "error":
            self.fail(str(_get(part, "code") or "error"), str(_get(part, "message") or ""))
        # Parts of a chat are answers themselves. Of a Response, only its beginning and its end have one.
        r = _get(part, "response") if kind else part
        if r is not None:
            self._read(r)


def _start(client: Any, args: Any, kwargs: Any) -> _Step | None:
    try:
        path = args[0] if args else kwargs["path"]
        operation = CALLS.get(path.split("?")[0])
        return _Step(operation, client, kwargs.get("body")) if operation else None
    except Exception:
        return None


def _post(post: Any, client: Any, args: Any, kwargs: Any) -> Any:
    step = _start(client, args, kwargs)
    if step is None:
        return post(*args, **kwargs)
    with step.sending():
        answer = post(*args, **kwargs)
    step.watch(answer)
    return answer


async def _post_async(post: Any, client: Any, args: Any, kwargs: Any) -> Any:
    step = _start(client, args, kwargs)
    if step is None:
        return await post(*args, **kwargs)
    with step.sending():
        answer = await post(*args, **kwargs)
    step.watch(answer)
    return answer


def _of(o: Any) -> _Step | None:
    return getattr(o, "_alertmend_step", None)


def _on_init(init: Any, stream: Any, args: Any, kwargs: Any) -> None:
    init(*args, **kwargs)
    if step := _of(getattr(stream, "response", None)):
        step.watch_stream(stream)


def _on_close(close: Any, stream: Any, args: Any, kwargs: Any) -> Any:
    if step := _of(stream):
        step.left()
    return close(*args, **kwargs)


# These two take the place of the library's own, which do the same. One generator more around an async stream,
# and Python complains more often when it closes a stream that the app left.
def _each(own: Any, stream: Any, args: Any, kwargs: Any) -> Any:
    step = _of(stream)
    return own(*args, **kwargs) if step is None else _parts(step, stream)


def _parts(step: _Step, stream: Any) -> Iterator[Any]:
    with step.until_error():
        for part in stream._iterator:
            step.part(part)
            yield part
    step.end()


def _each_async(own: Any, stream: Any, args: Any, kwargs: Any) -> Any:
    step = _of(stream)
    return own(*args, **kwargs) if step is None else _parts_async(step, stream)


async def _parts_async(step: _Step, stream: Any) -> AsyncIterator[Any]:
    with step.until_error():
        async for part in stream._iterator:
            step.part(part)
            yield part
    step.end()


def _next(own: Any, stream: Any, args: Any, kwargs: Any) -> Any:
    step = _of(stream)
    if step is None:
        return own(*args, **kwargs)
    with step.until_error():
        part = own(*args, **kwargs)
    step.part(part)
    return part


async def _next_async(own: Any, stream: Any, args: Any, kwargs: Any) -> Any:
    step = _of(stream)
    if step is None:
        return await own(*args, **kwargs)
    with step.until_error():
        part = await own(*args, **kwargs)
    step.part(part)
    return part


STREAMS: dict[str, Any] = {
    "Stream.__init__": _on_init,
    "Stream.__iter__": _each,
    "Stream.__next__": _next,
    "Stream.close": _on_close,
    "AsyncStream.__init__": _on_init,
    "AsyncStream.__aiter__": _each_async,
    "AsyncStream.__anext__": _next_async,
    "AsyncStream.close": _on_close,
}


def record_openai(say: Callable[[str], None]) -> None:
    def on_import(_module: Any) -> None:
        try:
            for name, wrapper in STREAMS.items():
                wrapt.wrap_function_wrapper("openai._streaming", name, wrapper)
            wrapt.wrap_function_wrapper("openai._base_client", "SyncAPIClient.post", _post)
            wrapt.wrap_function_wrapper("openai._base_client", "AsyncAPIClient.post", _post_async)
        except Exception as e:
            say(f"openai is not recorded: {e}")

    wrapt.register_post_import_hook(on_import, "openai")
