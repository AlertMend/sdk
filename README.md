# AlertMend SDKs

[![CI](https://github.com/AlertMend/sdk/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/AlertMend/sdk/actions/workflows/ci.yml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)

Send traces, logs and crash reports from your app to [AlertMend](https://alertmend.io), with no code changes.
Built on [OpenTelemetry](https://opentelemetry.io).

| Language | Package | Runs on | Documentation |
|---|---|---|---|
| Node.js | `@alertmend/node` | Node 18.19, 20.6 and later | [node/README.md](node/README.md) |
| Python | `alertmend` | Python 3.10 to 3.14 | [python/README.md](python/README.md) |

Both are tested on Linux and macOS. Windows is not tested yet.

> **Beta.** Settings and behaviour may still change before 1.0. See the [changelog](CHANGELOG.md).
> The packages are not on npm and PyPI yet. Until they are, [install from source](#install-from-source).

## Quick start

AlertMend shows these two values when you connect an app. Set them where your app runs:

```sh
export ALERTMEND_URL=<address>
export ALERTMEND_KEY=<key>
```

**Node.js**

```sh
npm install @alertmend/node@beta
node --import @alertmend/node app.js
```

**Python**

```sh
pip install --pre alertmend
alertmend-run python app.py
```

## What is sent

- **Traces:** requests, with their database, cache, queue and outgoing calls. This includes URLs and database statements.
- **Logs:** the lines your app logs or prints, tied to the request that wrote them.
- **Crashes:** the error, its stack trace and what was still waiting to be sent.
- **About the app:** its name, version and environment, the host name, the process ID and the language version.

HTTP bodies are not recorded.

There is **no redaction yet**: log lines, URLs and database statements are sent as they are. Keep secrets and personal
data out of them, or turn off a part with [`ALERTMEND_SEND`](node/README.md#settings).

Data goes only to the address you set, and the key is never sent over plain `http` to another machine unless you allow it.

## Install from source

```sh
git clone https://github.com/AlertMend/sdk.git

# Node.js: builds alertmend-node-<version>.tgz, which you install in your app
(cd sdk/node && npm pack)
npm install ./sdk/node/alertmend-node-*.tgz

# Python
pip install ./sdk/python
```

## Contributing

Bug reports and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).
Report a vulnerability privately, as described in [SECURITY.md](SECURITY.md).

## Licence

[Apache 2.0](LICENSE)
