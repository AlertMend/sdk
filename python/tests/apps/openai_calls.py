"""Every way an app can call OpenAI's library, sync and async, against a stand-in for its API. The model's
name says what goes wrong, and finds the call among the recorded ones. Prints what the app got."""

import asyncio
import inspect
import json
import threading
import time
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import openai
from pydantic import BaseModel

USAGE = {
    "prompt_tokens": 5,
    "completion_tokens": 2,
    "total_tokens": 7,
    "input_tokens": 5,
    "output_tokens": 2,
    "input_tokens_details": {"cached_tokens": 3, "cache_write_tokens": 1},
    "prompt_tokens_details": {"cached_tokens": 3, "cache_write_tokens": 1},
    "output_tokens_details": {"reasoning_tokens": 1},
}
WORDS = ['{"a":', " 1}"]
MESSAGE = {
    "id": "m1",
    "type": "message",
    "role": "assistant",
    "status": "completed",
    "content": [{"type": "output_text", "text": "".join(WORDS), "annotations": []}],
}
TOOL = {"type": "function_call", "id": "f1", "call_id": "c1", "name": "find", "arguments": "{}", "status": "completed"}
BROKEN = {"status": "failed", "output": [], "error": {"code": "server_error", "message": "The model failed"}}


def chat(model, choice, **more):
    return {
        "id": "c1",
        "object": "chat.completion",
        "model": model,
        "created": 1,
        "choices": [{"index": 0, "finish_reason": "stop", "logprobs": None, **choice}],
        **more,
    }


def response(model, **more):
    return {
        "id": "r1",
        "object": "response",
        "created_at": 1,
        "model": model,
        "status": "completed",
        "error": None,
        "output": [MESSAGE],
        "usage": USAGE,
        "tools": [],
        "tool_choice": "auto",
        "parallel_tool_calls": True,
        **more,
    }


def chat_parts(model):
    chunk = {"object": "chat.completion.chunk"}
    parts = [chat(model, {"delta": {"role": "assistant", "content": w}, "finish_reason": None}, **chunk) for w in WORDS]
    return [*parts, chat(model, {"delta": {}}, **chunk), {**chat(model, {}, usage=USAGE, **chunk), "choices": []}]


def response_parts(model):
    at = {"item_id": "m1", "output_index": 0, "content_index": 0}
    start = [
        {"type": "response.created", "response": response(model, status="in_progress", output=[], usage=None)},
        {
            "type": "response.output_item.added",
            "output_index": 0,
            "item": {**MESSAGE, "status": "in_progress", "content": []},
        },
        {"type": "response.content_part.added", **at, "part": {"type": "output_text", "text": "", "annotations": []}},
        *[{"type": "response.output_text.delta", **at, "delta": w, "logprobs": []} for w in WORDS],
    ]
    if "failed" in model:
        end = [{"type": "response.failed", "response": response(model, **BROKEN)}]
    elif "error-event" in model:
        end = [{"type": "error", "code": "server_error", "message": "The model failed", "param": None}]
    elif "limit" in model:
        end = [{"type": "response.incomplete", "response": response(model, status="incomplete")}]
    else:
        end = [
            {"type": "response.output_item.done", "output_index": 0, "item": MESSAGE},
            {"type": "response.completed", "response": response(model)},
        ]
    return [{**part, "sequence_number": i} for i, part in enumerate([*start, *end])]


class Api(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def answer(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.send_header("x-request-id", "req_1")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        model = body["model"]
        for_chat = self.path == "/chat/completions"
        if "refused" in model:
            return self.answer(429, {"error": {"message": "Slow down", "type": "rate_limit"}})
        if self.path == "/embeddings":
            return self.answer(
                200,
                {
                    "object": "list",
                    "model": model,
                    "data": [{"object": "embedding", "index": 0, "embedding": [1, 2]}],
                    "usage": {"prompt_tokens": 5, "total_tokens": 5},
                },
            )
        if not body.get("stream"):
            message = {"message": {"role": "assistant", "content": "".join(WORDS), "refusal": None}}
            return self.answer(
                200,
                chat(model, message, usage=USAGE)
                if for_chat
                else response(
                    model, **(BROKEN if "failed" in model else {"output": [TOOL]} if "tool" in model else {})
                ),
            )
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("transfer-encoding", "chunked")
        self.send_header("x-request-id", "req_1")
        self.end_headers()
        for part in chat_parts(model) if for_chat else response_parts(model):
            time.sleep(0.005)
            self.part(f"event: {part['type']}\n" if "type" in part else "", json.dumps(part))
            if "cut" in model:
                self.close_connection = True
                return None
        self.part("", "[DONE]")
        self.wfile.write(b"0\r\n\r\n")
        return None

    def part(self, event, data):
        text = f"{event}data: {data}\n\n".encode()
        self.wfile.write(f"{len(text):x}\r\n".encode() + text + b"\r\n")


class A(BaseModel):
    a: int


def text_of(part):
    if getattr(part, "type", "") == "response.output_text.delta":
        return part.delta
    choices = getattr(part, "choices", None)
    return (choices[0].delta.content or "") if choices else ""


def answer_of(r):
    return r.output_text if hasattr(r, "output_text") else r.choices[0].message.content


async def now(value):
    """Lets one list of calls serve both clients: a sync call is already done."""
    return await value if inspect.isawaitable(value) else value


async def each_sync(stream):
    for part in stream:
        yield part


async def each_async(stream):
    async for part in stream:
        yield part


@asynccontextmanager
async def within_sync(manager):
    with manager as m:
        yield m


@asynccontextmanager
async def within_async(manager):
    async with manager as m:
        yield m


async def calls(ai, nobody, name, got):
    each, within = (each_async, within_async) if name else (each_sync, within_sync)

    def helpers(api):
        """Where `.parse()` and `.stream()` are: until 1.92 in beta, before 1.40 nowhere."""
        return api if hasattr(api, "parse") else getattr(getattr(ai.beta, "chat", None), "completions", None)

    async def read(stream):
        return "".join([text_of(part) async for part in each(stream)])

    async def attempt(kind, fn):
        try:
            got[f"{name}{kind}"] = await fn(f"{name}{kind}")
        except Exception as e:  # what the app would see
            got[f"{name}{kind}"] = f"{type(e).__name__}: {e}"

    messages = [{"role": "system", "content": "Be secret"}, {"role": "user", "content": "Hi"}]
    kinds = {"chat": (ai.chat.completions, {"messages": messages}, {"response_format": A})}
    if hasattr(ai, "responses"):  # since 1.66
        kinds["responses"] = (ai.responses, {"input": "Hi", "instructions": "Be secret"}, {"text_format": A})
    for kind, (api, base, shape) in kinds.items():

        async def plain(model, api=api, base=base):
            return answer_of(await now(api.create(model=model, **base)))

        async def raw(model, api=api, base=base):
            r = await now(api.with_raw_response.create(model=model, **base))
            return [type(r).__name__, r.request_id, r.http_response.json()["model"], answer_of(r.parse())]

        async def raw_unread(model, api=api, base=base):
            r = await now(api.with_raw_response.create(model=model, **base))
            return [r.status_code, len(r.content) > 0]

        async def streamed_raw(model, api=api, base=base):
            async with within(api.with_streaming_response.create(model=model, **base)) as r:
                return [type(r).__name__, r.request_id, answer_of(await now(r.parse()))]

        async def streamed_lines(model, api=api, base=base):
            async with within(api.with_streaming_response.create(model=model, stream=True, **base)) as r:
                return len([line async for line in each(r.iter_lines())]) > 0

        async def stream(model, api=api, base=base):
            return await read(await now(api.create(model=model, stream=True, **base)))

        async def stream_with(model, api=api, base=base):
            async with within(await now(api.create(model=model, stream=True, **base))) as s:
                return [type(s).__name__, s.response.headers["x-request-id"], await read(s)]

        async def stream_raw(model, api=api, base=base):
            r = await now(api.with_raw_response.create(model=model, stream=True, **base))
            return [r.request_id, await read(r.parse())]

        async def stream_streamed_raw(model, api=api, base=base):
            async with within(api.with_streaming_response.create(model=model, stream=True, **base)) as r:
                return [r.request_id, await read(await now(r.parse()))]

        async def stream_next(model, api=api, base=base):
            s = await now(api.create(model=model, stream=True, **base))
            out = [await now(s.__anext__() if name else next(s))]
            out += [part async for part in each(s)]
            return "".join(map(text_of, out))

        async def stream_cut(model, api=api, base=base):
            try:
                return await read(await now(api.create(model=model, stream=True, **base)))
            except Exception:  # its words depend on the network library
                return "broke off"

        async def stream_stopped(model, api=api, base=base):
            async for part in each(s := await now(api.create(model=model, stream=True, **base))):
                if text_of(part):
                    await now(s.close())
                    return text_of(part)

        async def stream_dropped(model, api=api, base=base):
            async for part in each(await now(api.create(model=model, stream=True, **base))):
                if text_of(part):
                    return text_of(part)

        async def stream_app_error(model, api=api, base=base):
            async with within(await now(api.create(model=model, stream=True, **base))) as s:
                async for _part in each(s):
                    raise KeyError("the app's own")

        async def parse(model, api=api, base=base, shape=shape):
            r = await now(helpers(api).parse(model=model, **base, **shape))
            return repr(r.output_parsed if hasattr(r, "output_parsed") else r.choices[0].message.parsed)

        async def helper(model, api=api, base=base, shape=shape):
            async with within(helpers(api).stream(model=model, **base, **shape)) as s:
                types = [part.type async for part in each(s)]
                final = await now(
                    s.get_final_response() if hasattr(s, "get_final_response") else s.get_final_completion()
                )
                return [len(types) > 3, answer_of(final)]

        async def helper_text(model, api=api, base=base):
            async with within(helpers(api).stream(model=model, **base)) as s:
                return [
                    answer_of(
                        await now(
                            s.get_final_response() if hasattr(s, "get_final_response") else s.get_final_completion()
                        )
                    )
                ]

        async def unreachable(model, base=base, kind=kind):
            api = nobody.responses if kind == "responses" else nobody.chat.completions
            return await now(api.create(model=model, **base))

        for what, fn in {
            "": plain,
            "-refused": plain,
            "-raw": raw,
            "-raw-unread": raw_unread,
            "-raw-refused": raw,
            "-streamed-raw": streamed_raw,
            "-streamed-lines-unread": streamed_lines,
            "-stream": stream,
            "-stream-with": stream_with,
            "-stream-raw": stream_raw,
            "-stream-streamed-raw": stream_streamed_raw,
            "-stream-next": stream_next,
            "-stream-refused": stream,
            "-stream-cut": stream_cut,
            "-stream-stopped": stream_stopped,
            "-stream-dropped-stopped": stream_dropped,
            "-stream-app-error-stopped": stream_app_error,
            "-parse": parse,
            "-parse-refused": parse,
            "-helper": helper,
            "-helper-text": helper_text,
            "-helper-refused": helper,
            "-unreachable": unreachable,
        }.items():
            if helpers(api) or not what.startswith(("-parse", "-helper")):
                await attempt(kind + what, fn)
        if kind == "responses":
            for what in ["failed", "tool"]:
                await attempt(f"responses-{what}", lambda model, api=api, base=base: _status(api, model, base))
            for what in ["failed", "limit", "error-event"]:
                await attempt(f"responses-stream-{what}", stream)

    async def embed(model):
        return (await now(ai.embeddings.create(model=model, input="Hi", encoding_format="float"))).data[0].embedding

    async def embed_raw(model):
        r = await now(ai.embeddings.with_raw_response.create(model=model, input="Hi", encoding_format="float"))
        return [r.request_id, r.parse().data[0].embedding]

    await attempt("embed", embed)
    await attempt("embed-refused", embed)
    await attempt("embed-raw", embed_raw)


async def _status(api, model, base):
    return (await now(api.create(model=model, **base))).status


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Api)
    server.handle_error = lambda *_: None  # an app that stops reading
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    here = {"api_key": "x", "base_url": f"http://127.0.0.1:{server.server_port}", "max_retries": 0}
    nowhere = {**here, "base_url": "http://127.0.0.1:1"}
    got = {}
    asyncio.run(calls(openai.OpenAI(**here), openai.OpenAI(**nowhere), "", got))

    async def on_async():
        async with openai.AsyncOpenAI(**here) as ai, openai.AsyncOpenAI(**nowhere) as nobody:
            await calls(ai, nobody, "async-", got)

    asyncio.run(on_async())
    print(json.dumps(got))


if __name__ == "__main__":
    main()
