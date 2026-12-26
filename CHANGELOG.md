# Changelog

## 0.1.0 beta 1 (`@alertmend/node@0.1.0-beta.1`, `alertmend==0.1.0b1`)

First public release.

- Traces for requests, database, cache, queue and outgoing calls; log lines tied to their request; crash reports with the last traces and logs before the crash.
- Zero-code start: `node --import @alertmend/node` and `alertmend-run`.
- The key is never sent over plain `http` to a host other than this machine, unless `ALERTMEND_ALLOW_INSECURE=true`.
- Send problems are repeated at most every five minutes, and recovery is reported.
- Node: crash reports keep proxy and certificate settings (`HTTPS_PROXY`, `NO_PROXY`, `NODE_EXTRA_CA_CERTS`, `SSL_CERT_FILE`).
- Python: a full queue reports how many items it dropped; `Retry-After` is honoured on 429 and 503.

### Known limits in this beta

- No redaction yet: log lines, URLs and database statements are sent as they are. Avoid logging secrets, or keep the SDK off for services that do until the privacy layer lands.
- Node: regular sending does not go through an HTTP proxy yet. Crash reports do on Node 22.21, 24.5 and later.
- Node: items dropped when the queue is full are not yet counted.
