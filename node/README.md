# @alertmend/node

Sends traces, logs and crashes from a Node.js app to AlertMend. No code changes needed.
Built on OpenTelemetry. Needs Node 18.19, 20.6 or later.

## Set up

```
npm install @alertmend/node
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

- It never stops or changes your app. If something is wrong, it prints one line starting with `[alertmend]` and stays off.
- It stays off when OpenTelemetry or Datadog is already running in the app.
- An app that is killed from outside (out of memory, `kill -9`) loses its last 5 seconds of traces and last second of logs.
- Importing it inside an ES module app records requests without route names. Use the start command there.
- Bundled apps (webpack, esbuild) need their libraries left out of the bundle to be recorded.

## Licence

Apache 2.0. See [LICENSE](LICENSE).
