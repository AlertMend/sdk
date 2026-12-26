# AlertMend SDKs

Send traces, logs and crash reports from your app to [AlertMend](https://alertmend.io), with no code changes. Built on OpenTelemetry.

| Language | Package | Install | Docs |
|---|---|---|---|
| Node.js | [`@alertmend/node`](https://www.npmjs.com/package/@alertmend/node) | `npm install @alertmend/node@beta` | [node/README.md](node/README.md) |
| Python | [`alertmend`](https://pypi.org/project/alertmend/) | `pip install --pre alertmend` | [python/README.md](python/README.md) |

These are **beta** releases. They are safe to run in production (they never stop or change your app), but settings and behaviour may still change before 1.0. See [CHANGELOG.md](CHANGELOG.md).

## Quick start

Set the two values AlertMend shows when you connect an app:

```
ALERTMEND_URL=<address>
ALERTMEND_KEY=<key>
```

Then start your app with the SDK:

```
node --import @alertmend/node app.js
alertmend-run python app.py
```

## Licence

Apache-2.0. See [SECURITY.md](SECURITY.md) to report a vulnerability.
