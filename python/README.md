# alertmend

Sends traces, logs and crashes from a Python app to AlertMend. No code changes needed.
Built on OpenTelemetry. Needs Python 3.10 or later. Tested on Linux and macOS, not on Windows yet.

> **Beta.** Settings and behaviour may still change before 1.0. See the [changelog](https://github.com/AlertMend/sdk/blob/main/CHANGELOG.md).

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

HTTP bodies are not recorded. There is **no redaction yet**: log lines, URLs and database statements are sent as they
are. Keep secrets and personal data out of them, or turn off a part with `ALERTMEND_SEND`.

Recorded: FastAPI, Starlette, Django, Flask, Falcon, Pyramid, Tornado, aiohttp, gRPC, Celery, requests,
httpx, httpx2, urllib, urllib3, psycopg, psycopg2, asyncpg, PyMySQL, mysqlclient, MySQL Connector, pymssql, sqlite3,
PyMongo, redis, pymemcache, Cassandra, Kafka (kafka-python, confluent-kafka, aiokafka), RabbitMQ (pika,
aio-pika), boto3 and OpenAI (see below). SQLAlchemy and the Django ORM are covered by the database library they use.
Odoo has a section of its own below.

OpenAI: Responses, Chat Completions and Embeddings, with their model, tokens (also those from its cache), errors and how
long a streamed answer took to begin. Questions and answers are not sent. Images, audio, video and realtime are not recorded, apart from their network calls.
A streamed chat has its tokens only if the app asks OpenAI for them: `stream_options={"include_usage": True}`.

## Odoo

For Odoo 17, 18, 19 and 20 on your own server. Each was tested with Odoo's official Docker image.

- Every request, named by its page or by the model and method it calls, such as
  `POST /web/dataset/call_kw/sale.order/web_search_read`, with its database queries
- Scheduled jobs, each with its queries and its error
- Errors that Odoo answers with "200 OK". A message meant for the user, such as "Choose a customer first", is not an error
- A request that Odoo stops because of `limit_time_cpu` or `limit_time_real`, with the query it was waiting for

Not recorded: files under `/static/`, the live chat connection, and Odoo's own look for due jobs every minute.
Addresses are sent without what follows the `?`, because Odoo puts access keys there.

Odoo installed on the server, as a systemd service. Python packages go in a folder of their own:

```
python3 -m venv --system-site-packages /opt/alertmend-python
/opt/alertmend-python/bin/pip install alertmend
```

Put the two settings in `/etc/odoo/alertmend.env`, readable by root only. Then run `systemctl edit odoo` and add
these lines. Keep the options that your own `ExecStart` has:

```
[Service]
EnvironmentFile=/etc/odoo/alertmend.env
ExecStart=
ExecStart=/opt/alertmend-python/bin/alertmend-run /opt/alertmend-python/bin/python /usr/bin/odoo --config /etc/odoo/odoo.conf --logfile /var/log/odoo/odoo-server.log
```

Odoo in Docker. Build an image on top of the one you use, and give it the two settings:

```
FROM odoo:18
USER root
RUN PIP_BREAK_SYSTEM_PACKAGES=1 pip install --no-cache-dir alertmend
USER odoo
ENTRYPOINT ["alertmend-run", "/entrypoint.sh"]
CMD ["odoo"]
```

Set `ALERTMEND_SEND` to `traces` if the AlertMend agent on that server already collects the containers' logs.

When it starts, Odoo's log shows Python's warning "use of fork() may lead to deadlocks". It comes from the thread
that sends to AlertMend, which takes care not to be in the way of a fork.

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

alertmend.set_attributes({"order_id": order.id})  # on the current request
alertmend.capture_error(err, {"provider": "acme"})  # an error your code handled
alertmend.flush()  # before calling os._exit()
```

## Good to know

- It is built never to stop or change your app. If something is wrong, it prints one line starting with `[alertmend]` and stays off.
- It stays off when OpenTelemetry or Datadog is already running in the app.
- Log lines your app does not show, because of its log level, are not sent.
- `print()` to stderr is sent as an error. Text written with `sys.stdout.write()` is not sent.
- When the app is told to stop (SIGTERM), it first sends what is left, for 1.5 seconds at most. It uses a Python signal handler for this, unless your app has its own. Python runs signal handlers in the main thread, so the app stops once its main thread is free to run.
- An app that is killed from outside (out of memory, `kill -9`) loses its last 5 seconds of traces and last second of logs.
- Past 100 times in one request, the same database query is added up into one step, such as "SELECT, 1,050 more times".
- Not recorded yet: Oracle and ODBC databases, and sqlite3 queries that do not use a cursor.

## Licence

Apache 2.0. See [LICENSE](LICENSE).
