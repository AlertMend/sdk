"""The libraries that are recorded, each from the moment the app imports it.

Only then: loading all of them as the app starts, as OpenTelemetry's own command does, imports every
library that happens to be installed. One that cannot be recorded is left out; the others still work.
"""

from __future__ import annotations

import importlib
import sys
from collections.abc import Callable
from typing import Any

import wrapt

from ._odoo import record_odoo
from ._openai import record_openai

#: The app's import -> OpenTelemetry's module and class.
LIBRARIES: dict[str, list[tuple[str, str]]] = {
    # servers
    "flask": [("flask", "FlaskInstrumentor")],
    "falcon": [("falcon", "FalconInstrumentor")],
    "pyramid.config": [("pyramid", "PyramidInstrumentor")],
    "tornado.web": [("tornado", "TornadoInstrumentor")],
    "aiohttp.web": [("aiohttp_server", "AioHttpServerInstrumentor")],
    "grpc": [
        ("grpc", "GrpcInstrumentorServer"),
        ("grpc", "GrpcAioInstrumentorServer"),
        ("grpc", "GrpcInstrumentorClient"),
        ("grpc", "GrpcAioInstrumentorClient"),
    ],
    # calls
    "aiohttp": [("aiohttp_client", "AioHttpClientInstrumentor")],
    "requests": [("requests", "RequestsInstrumentor")],
    "urllib3": [("urllib3", "URLLib3Instrumentor")],
    "urllib.request": [("urllib", "URLLibInstrumentor")],
    # databases and caches. Not SQLAlchemy: it uses these, and every query would be there twice.
    "asyncpg": [("asyncpg", "AsyncPGInstrumentor")],
    "psycopg": [("psycopg", "PsycopgInstrumentor")],
    "psycopg2": [("psycopg2", "Psycopg2Instrumentor")],
    "pymysql": [("pymysql", "PyMySQLInstrumentor")],
    "MySQLdb": [("mysqlclient", "MySQLClientInstrumentor")],
    "mysql.connector": [("mysql", "MySQLInstrumentor")],
    "pymssql": [("pymssql", "PyMSSQLInstrumentor")],
    "sqlite3": [("sqlite3", "SQLite3Instrumentor")],
    "pymongo": [("pymongo", "PymongoInstrumentor")],
    "redis": [("redis", "RedisInstrumentor")],
    "pymemcache": [("pymemcache", "PymemcacheInstrumentor")],
    "cassandra.cluster": [("cassandra", "CassandraInstrumentor")],
    # queues and services
    "celery": [("celery", "CeleryInstrumentor")],
    "kafka": [("kafka", "KafkaInstrumentor")],
    "confluent_kafka": [("confluent_kafka", "ConfluentKafkaInstrumentor")],
    "aiokafka": [("aiokafka", "AIOKafkaInstrumentor")],
    "pika": [("pika", "PikaInstrumentor")],
    "aio_pika": [("aio_pika", "AioPikaInstrumentor")],
    "botocore.client": [("botocore", "BotocoreInstrumentor")],
    # keeps the request known in the threads it starts
    "threading": [("threading", "ThreadingInstrumentor")],
}


def record_libraries(say: Callable[[str], None], cut: Callable[..., None]) -> None:
    def record(module: str, cls: str, **options: Any) -> None:
        try:
            instrumentor = getattr(importlib.import_module(f"opentelemetry.instrumentation.{module}"), cls)()
            if not instrumentor.is_instrumented_by_opentelemetry:
                instrumentor.instrument(**options)
        except Exception as e:
            say(f"{module} is not recorded: {e}")

    def hook(entries: list[tuple[str, str]]) -> Callable[[Any], None]:
        def on_import(imported: Any) -> None:
            # Python sets `mysql.connector` on `mysql` only after this; the recording already needs it.
            parent, _, child = imported.__name__.rpartition(".")
            if parent in sys.modules and not hasattr(sys.modules[parent], child):
                setattr(sys.modules[parent], child, imported)
            for module, cls in entries:
                record(module, cls)

        return on_import

    for name, entries in LIBRARIES.items():
        wrapt.register_post_import_hook(hook(entries), name)

    # OpenTelemetry's package for httpx loads httpx2 as well, and the other way round. The second one gets here
    # while that package is still loading, so the first records both.
    def on_httpx(_module: Any) -> None:
        package = "opentelemetry.instrumentation.httpx"
        if package in sys.modules and not hasattr(sys.modules[package], "HTTPXClientInstrumentor"):
            return
        try:
            importlib.import_module(package)
        except Exception:  # record() says why
            pass
        for name, cls in (("httpx", "HTTPXClientInstrumentor"), ("httpx2", "HTTPX2ClientInstrumentor")):
            if name in sys.modules:
                record("httpx", cls)

    wrapt.register_post_import_hook(on_httpx, "httpx")
    wrapt.register_post_import_hook(on_httpx, "httpx2")

    # FastAPI is built on Starlette. Recording Starlette first would make FastAPI's apps count twice.
    def starlette() -> None:
        record("starlette", "StarletteInstrumentor")

    def on_fastapi(_module: Any) -> None:
        record("fastapi", "FastAPIInstrumentor", exclude_spans=["receive", "send"])
        starlette()

    def on_starlette(_module: Any) -> None:
        if "fastapi" in sys.modules:
            return  # it is importing Starlette right now, and on_fastapi follows
        try:
            importlib.import_module("fastapi")
        except ImportError:
            starlette()

    wrapt.register_post_import_hook(on_fastapi, "fastapi")
    wrapt.register_post_import_hook(on_starlette, "starlette.applications")

    # Django's is added to its settings, which are known only once it builds its middleware.
    def on_django(module: Any) -> None:
        load = module.BaseHandler.load_middleware

        def load_middleware(self: Any, *args: Any, **kwargs: Any) -> Any:
            record("django", "DjangoInstrumentor")
            return load(self, *args, **kwargs)

        module.BaseHandler.load_middleware = load_middleware

    wrapt.register_post_import_hook(on_django, "django.core.handlers.base")

    # aiosqlite runs each query in a thread of its own, where the request is not known.
    def on_aiosqlite(module: Any) -> None:
        import contextvars

        execute = module.Connection._execute

        def _execute(self: Any, fn: Any, *args: Any, **kwargs: Any) -> Any:
            return execute(self, contextvars.copy_context().run, fn, *args, **kwargs)

        module.Connection._execute = _execute

    wrapt.register_post_import_hook(on_aiosqlite, "aiosqlite.core")

    record_openai(say)
    record_odoo(say, cut)
