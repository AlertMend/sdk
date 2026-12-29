'use strict';
// Sends what the app prints with console.* as log lines. The app's own output is untouched.

const util = require('util');
const { SeverityNumber } = require('@opentelemetry/api-logs');

const MAX_LENGTH = 32 * 1024;
const LEVELS = {
  debug: [SeverityNumber.DEBUG, 'DEBUG'],
  log: [SeverityNumber.INFO, 'INFO'],
  info: [SeverityNumber.INFO, 'INFO'],
  warn: [SeverityNumber.WARN, 'WARN'],
  error: [SeverityNumber.ERROR, 'ERROR'],
};

function errorAttributes(err) {
  if (!err || typeof err !== 'object' || !(err instanceof Error || (err.stack && err.message))) return {};
  return {
    'exception.type': String(err.name || (err.constructor && err.constructor.name) || 'Error'),
    'exception.message': String(err.message || ''),
    'exception.stacktrace': String(err.stack || '').slice(0, MAX_LENGTH),
  };
}

/** Wraps console.*; returns a function that puts the original methods back. */
function captureConsole(logger) {
  const originals = {};
  let busy = false;
  for (const method of Object.keys(LEVELS)) {
    const original = console[method];
    if (typeof original !== 'function') continue;
    originals[method] = original;
    const [severityNumber, severityText] = LEVELS[method];
    const wrapped = function (...args) {
      // First and outside the try: whatever happens below, the app prints as before.
      const result = original.apply(this, args);
      // Sending a line must not log a line that is sent in turn.
      if (busy) return result;
      busy = true;
      try {
        const body = util.stripVTControlCharacters(util.format(...args)).slice(0, MAX_LENGTH);
        if (body) {
          logger.emit({
            severityNumber,
            severityText,
            body,
            attributes: { 'log.source': `console.${method}`, ...errorAttributes(args.find((a) => a instanceof Error)) },
          });
        }
      } catch (_e) {
        /* never the app's problem */
      } finally {
        busy = false;
      }
      return result;
    };
    console[method] = wrapped;
  }
  return () => {
    for (const [m, fn] of Object.entries(originals)) console[m] = fn;
  };
}

module.exports = { captureConsole, errorAttributes };
