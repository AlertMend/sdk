# @alertmend/node

Sends traces, logs and crashes from a Node.js app to AlertMend. No code changes needed.
Built on OpenTelemetry. Needs Node 18.19, 20.6 or later. Tested on Linux and macOS, not on Windows yet.

> **Beta.** Settings and behaviour may still change before 1.0. See the [changelog](https://github.com/AlertMend/sdk/blob/main/CHANGELOG.md).

## Set up

```
npm install @alertmend/node@beta
```

Set these where your app runs. AlertMend shows both values when you connect an app.

```
ALERTMEND_URL=<address>
ALERTMEND_KEY=<key>
```

Start your app with it. This works for CommonJS and ES module apps:

```
node --import @alertmend/node app.js
```

In Docker, or anywhere else you only control the environment:

```
NODE_OPTIONS="--import @alertmend/node"
```

Can't change how it starts at all? In a CommonJS app, make this the first line instead:

```js
require('@alertmend/node');
```

It has to come before every other `require`. Only loading a `.env` file may come first.

## What it sends

- Requests, with their database, cache, queue and outgoing calls
- Log lines from `console`, winston, pino and bunyan, tied to the request that wrote them
- Crashes, with the stack trace and the last requests and log lines before them

HTTP bodies are not recorded. There is **no redaction yet**: log lines, URLs and database statements are sent as they
are. Keep secrets and personal data out of them, or turn off a part with `ALERTMEND_SEND`.

Recorded libraries:

| Kind | Libraries |
|---|---|
| Servers | http, Express, Koa, hapi, Restify, Connect, NestJS, GraphQL, gRPC, Socket.IO |
| Outgoing calls | http, https, fetch (undici), gRPC, AWS SDK, OpenAI |
| Databases and caches | PostgreSQL (pg), MySQL (mysql, mysql2), MongoDB, Mongoose, Redis (redis, ioredis), Knex, SQL Server (tedious), Oracle, Cassandra, Memcached |
| Queues | Kafka (kafkajs), RabbitMQ (amqplib) |
| Logs | console, winston, pino, bunyan |

## Settings

| Setting | What it does | Default |
|---|---|---|
| `ALERTMEND_SERVICE` | Name shown in AlertMend | `name` in package.json |
| `ALERTMEND_VERSION` | App version | `version` in package.json |
| `ALERTMEND_ENV` | Environment | `NODE_ENV`, or `production` |
| `ALERTMEND_SEND` | `both`, `traces` or `logs` | `both` |
| `ALERTMEND_CONSOLE_LOGS` | `false` stops sending `console` output | on |
| `ALERTMEND_AGENT_URL` | Send through the AlertMend agent instead, such as `http://localhost:4318`. No key needed. Logs are off unless `ALERTMEND_SEND` asks for them, because the agent already collects them | |
| `ALERTMEND_ENABLED` | `false` turns everything off | on |
| `ALERTMEND_DEBUG` | `true` prints what it is doing | off |
| `ALERTMEND_ALLOW_INSECURE` | `true` lets the key go over plain `http` to a host other than this machine. Only for a trusted private network | off |

OpenTelemetry's own settings (`OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_HEADERS`,
`OTEL_SERVICE_NAME`, `OTEL_RESOURCE_ATTRIBUTES`, `OTEL_TRACES_EXPORTER`, `OTEL_LOGS_EXPORTER`) work
too. An `ALERTMEND_` setting wins over them.

## Add your own data

```js
const { setAttributes, captureError, flush } = require('@alertmend/node');

setAttributes({ order_id: order.id });        // on the current request
captureError(err, { provider: 'acme' });      // an error your code handled
await flush();                                // before calling process.exit()
```

## Good to know

- It is built never to stop or change your app. If something is wrong, it prints one line starting with `[alertmend]` and stays off.
- It stays off when OpenTelemetry or Datadog is already running in the app.
- Calls to OpenAI are recorded with their model, tokens (also those from its cache), errors and how long a streamed answer took to begin, for versions 4.19 to 7 of its library. Questions and answers are left out unless you set `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true`.
- An app that is killed from outside (out of memory, `kill -9`) loses its last 5 seconds of traces and last second of logs.
- Importing it inside an ES module app records requests without route names. Use the start command there.
- Bundled apps (webpack, esbuild) need their libraries left out of the bundle to be recorded.

## Licence

Apache 2.0. See [LICENSE](LICENSE).
