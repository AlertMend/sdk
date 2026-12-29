'use strict';
// Reports an uncaught error, together with the traces and logs still waiting to be sent: those
// are from the seconds before the crash, the ones that explain it. The process is about to end,
// so nothing sent in the background would leave it: a short-lived child process sends it all
// while this one waits, at most WAIT_MS. uncaughtExceptionMonitor only watches, so Node still
// prints the error and exits as it would without this package, and an app's own
// uncaughtException handler still runs.

const path = require('path');
const { spawnSync } = require('child_process');
const { SeverityNumber } = require('@opentelemetry/api-logs');
const { errorAttributes } = require('./console-logs');

const WAIT_MS = 3000;
// What the sender needs to reach AlertMend from a locked-down network, and nothing else: no
// NODE_OPTIONS, so the child cannot load this package again.
const NETWORK_ENV = [
  'HTTPS_PROXY',
  'https_proxy',
  'HTTP_PROXY',
  'http_proxy',
  'NO_PROXY',
  'no_proxy',
  'NODE_EXTRA_CA_CERTS',
  'NODE_USE_ENV_PROXY',
  'NODE_USE_SYSTEM_CA',
  'SSL_CERT_FILE',
  'SSL_CERT_DIR',
  'SystemRoot',
  'SYSTEMROOT',
  'PATH',
  'TMPDIR',
  'TEMP',
  'TMP',
];

function networkEnv(env) {
  const out = {};
  for (const name of NETWORK_ENV) if (typeof env[name] === 'string') out[name] = env[name];
  // Node 22.21, 24.5 and later then send through the proxy; older versions ignore it.
  if (out.HTTPS_PROXY || out.https_proxy || out.HTTP_PROXY || out.http_proxy)
    out.NODE_USE_ENV_PROXY = out.NODE_USE_ENV_PROXY || '1';
  return out;
}
// The newest ones, so a full queue cannot outlast WAIT_MS.
const MAX_ITEMS = 4096;

function report(logger, err, origin) {
  const e =
    err instanceof Error
      ? err
      : new Error(typeof err === 'string' ? err : 'The app stopped on a value that is not an Error');
  logger.emit({
    severityNumber: SeverityNumber.FATAL,
    severityText: 'FATAL',
    body: `App crashed: ${e.name}: ${e.message}`,
    attributes: { 'log.source': origin || 'uncaughtException', ...errorAttributes(e) },
  });
}

/**
 * queues: [{ url, processor, field, serialize }]. `field` is where OpenTelemetry's batch
 * processor keeps what is waiting. It is private, so the pinned versions and the crash tests are
 * what keep this right; if it ever moves, only this last batch is lost.
 */
function watchCrashes({ headers, logger, queues }) {
  const onCrash = (err, origin) => {
    try {
      if (logger) report(logger, err, origin);
      const full = queues.filter((q) => Array.isArray(q.processor[q.field]) && q.processor[q.field].length);
      if (!full.length) return;
      const posts = full.map((q) => ({
        url: q.url,
        body: Buffer.from(q.serialize(q.processor[q.field].slice(-MAX_ITEMS))).toString('base64'),
      }));
      const sent = spawnSync(process.execPath, [path.join(__dirname, 'crash-send.js')], {
        // Through stdin, so the key is never in a process list.
        input: JSON.stringify({ headers, posts }),
        env: networkEnv(process.env),
        stdio: ['pipe', 'ignore', 'ignore'],
        timeout: WAIT_MS,
        windowsHide: true,
      });
      // An app that handles the error itself keeps running: do not send these a second time.
      if (sent.status === 0) for (const q of full) q.processor[q.field] = [];
    } catch (_e) {
      /* the app is ending anyway */
    }
  };
  process.on('uncaughtExceptionMonitor', onCrash);
}

module.exports = { watchCrashes, networkEnv };
