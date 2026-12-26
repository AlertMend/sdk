# alertmend

Sends traces, logs and crashes from a Python app to AlertMend. No code changes needed.
Built on OpenTelemetry. Needs Python 3.10 or later.

## Set up

```
pip install alertmend
```

Set these where your app runs. AlertMend shows both values when you connect an app.

```
ALERTMEND_URL=<address>
ALERTMEND_KEY=<key>
```

Put `alertmend-run` in front of the command that starts your app:

```
alertmend-run python app.py
alertmend-run gunicorn shop.wsgi
alertmend-run uvicorn shop:app --workers 4
alertmend-run celery -A shop worker
```

Can't change how it starts? Make this the first line of your app instead:

```python
import alertmend
```

It has to come before every other import. Only loading a `.env` file may come first.

## What it sends

- Requests, with their database, cache, queue and outgoing calls
- Log lines from `logging`, loguru and `print()`, tied to the request that wrote them
- Crashes, with the stack trace

Recorded: FastAPI, Starlette, Django, Flask, Falcon, Pyramid, Tornado, aiohttp, gRPC, Celery, requests,
httpx, urllib, urllib3, psycopg, psycopg2, asyncpg, PyMySQL, mysqlclient, MySQL Connector, pymssql, sqlite3,
PyMongo, redis, pymemcache, Cassandra, Kafka (kafka-python, confluent-kafka, aiokafka), RabbitMQ (pika,
aio-pika), boto3 and OpenAI. SQLAlchemy and the Django ORM are covered by the database library they use.

## Settings

| Setting | What it does | Default |
|---|---|---|
| `ALERTMEND_SERVICE` | Name shown in AlertMend | `name` in pyproject.toml |
| `ALERTMEND_VERSION` | App version | `version` in pyproject.toml |
| `ALERTMEND_ENV` | Environment | `production` |
| `ALERTMEND_SEND` | `both`, `traces` or `logs` | `both` |
| `ALERTMEND_CONSOLE_LOGS` | `false` stops sending `print()` output | on |
| `ALERTMEND_AGENT_URL` | Send through the AlertMend agent instead, such as `http://localhost:4318`. No key needed. Logs are off unless `ALERTMEND_SEND` asks for them, because the agent already collects them | |
| `ALERTMEND_ENABLED` | `false` turns everything off | on |
| `ALERTMEND_DEBUG` | `true` prints what it is doing | off |
| `ALERTMEND_ALLOW_INSECURE` | `true` lets the key go over plain `http` to a host other than this machine. Only for a trusted private network | off |

OpenTelemetry's own settings (`OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_HEADERS`,
`OTEL_SERVICE_NAME`, `OTEL_RESOURCE_ATTRIBUTES`, `OTEL_TRACES_EXPORTER`, `OTEL_LOGS_EXPORTER`) work
too. An `ALERTMEND_` setting wins over them.

## Add your own data

```python
import alertmend

alertmend.set_attributes({"order_id": order.id})      # on the current request
alertmend.capture_error(err, {"provider": "acme"})    # an error your code handled
alertmend.flush()                                     # before calling os._exit()
```

## Good to know

- It never stops or changes your app. If something is wrong, it prints one line starting with `[alertmend]` and stays off.
- It stays off when OpenTelemetry or Datadog is already running in the app.
- Log lines your app does not show, because of its log level, are not sent.
- `print()` to stderr is sent as an error. Text written with `sys.stdout.write()` is not sent.
- When the app is told to stop (SIGTERM), it first sends what is left, for 1.5 seconds at most.
- An app that is killed from outside (out of memory, `kill -9`) loses its last 5 seconds of traces and last second of logs.
- Not recorded yet: Oracle and ODBC databases, and sqlite3 queries that do not use a cursor.

## Licence

Apache 2.0. See [LICENSE](LICENSE).
