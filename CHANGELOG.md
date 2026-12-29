# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-12-29

First release of `@alertmend/node` and `alertmend`. `@alertmend/node` 0.1.0-beta.1 was a trial of the same code.

### Added

- Traces for requests, database, cache, queue and outgoing calls; log lines tied to their request; crash reports with the
  last traces and logs before the crash.
- Start without code changes: `node --import @alertmend/node` and `alertmend-run`.
- OpenAI calls, with their model, tokens, errors and how long a streamed answer took to begin. Questions and answers are
  not sent by default.
- Python: Odoo 17 to 20, with requests, scheduled jobs, database queries and errors.
- Python: past 100 times in one request, the same database query is added up into one step.
- The key is never sent over plain `http` to another machine, unless `ALERTMEND_ALLOW_INSECURE=true`.
- Problems with sending are reported at most every five minutes, and so is the recovery.
- Node.js: crash reports keep the proxy and certificate settings (`HTTPS_PROXY`, `NO_PROXY`, `NODE_EXTRA_CA_CERTS`,
  `SSL_CERT_FILE`).
- Python: a full queue reports how many items it dropped; `Retry-After` is honoured on 429 and 503.

### Known limits

- No redaction yet: log lines, URLs and database statements are sent as they are.
- Node.js: regular sending does not go through an HTTP proxy yet. Crash reports do on Node 22.21, 24.5 and later.
- Node.js: items dropped when the queue is full are not counted yet.
- Windows is not tested yet.

[Unreleased]: https://github.com/AlertMend/sdk/commits/main
[0.1.0]: https://github.com/AlertMend/sdk/releases/tag/v0.1.0
