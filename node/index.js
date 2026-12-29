'use strict';
// Loading this file starts it: `node --import @alertmend/node app.js`, or as the first line of
// the app, require('@alertmend/node'). It must never break or stop the app it is loaded into.

const { readSettings } = require('./lib/settings');

const SELF = Symbol.for('alertmend.node');
const OTEL_API = Symbol.for('opentelemetry.js.api.1');

const warn = (message) => {
  try {
    process.stderr.write(`[alertmend] ${message}\n`);
  } catch (_e) {
    /* nowhere to say it */
  }
};

/** Another tracer already in this process. Two would record every request twice. */
function otherTracer() {
  const otel = globalThis[OTEL_API];
  if (otel && otel.trace) return 'OpenTelemetry';
  if (globalThis[Symbol.for('dd-trace')] || globalThis._ddtrace) return 'Datadog';
  return '';
}

function load() {
  const idle = { started: false, flush: () => Promise.resolve(), setAttributes() {}, captureError() {} };
  try {
    const entry = process.argv[1];
    const settings = readSettings(process.env, {
      appDir: entry ? require('path').dirname(require('path').resolve(entry)) : undefined,
    });
    if (!settings.ok) {
      if (settings.reason) warn(`Not started: ${settings.reason}`);
      return idle;
    }
    const other = otherTracer();
    if (other) {
      warn(`Not started: ${other} is already running in this app.`);
      return idle;
    }
    const running = require('./lib/start').start(settings, warn);
    if (settings.debug) {
      const what = [settings.traces && 'traces', settings.logs && 'logs'].filter(Boolean).join(' and ');
      warn(`Sending ${what} for "${settings.service}" to ${settings.url}.`);
    }
    return { started: true, ...running };
  } catch (e) {
    warn(`Not started: ${(e && e.message) || e}`);
    return idle;
  }
}

// Once per process, however often and from wherever it is loaded.
if (!globalThis[SELF]) Object.defineProperty(globalThis, SELF, { value: load(), enumerable: false });
module.exports = globalThis[SELF];
