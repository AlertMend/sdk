'use strict';
// Database clients also record a step each time they take a connection from their pool: one more
// for every query, and almost always instant. Only the slow and the failed ones say anything.

const { SpanStatusCode } = require('@opentelemetry/api');

const NAMES = new Set([
  'pg-pool.connect',
  'pg.connect',
  'redis-connect',
  'connect',
  'oracledb.getConnection',
  'oracledb.Pool.getConnection',
]);
const SLOW_MS = 10;

function isRoutineConnect(span) {
  if (!NAMES.has(span.name) || span.status.code === SpanStatusCode.ERROR) return false;
  if (!span.attributes['db.system'] && !span.attributes['db.system.name']) return false;
  const [seconds, nanos] = span.duration;
  return seconds * 1e3 + nanos / 1e6 < SLOW_MS;
}

/** Keeps routine connection steps out of what this processor sends. */
function withoutRoutineConnects(processor) {
  const onEnd = processor.onEnd.bind(processor);
  processor.onEnd = (span) => {
    if (!isRoutineConnect(span)) onEnd(span);
  };
  return processor;
}

module.exports = { withoutRoutineConnects, isRoutineConnect };
