'use strict';
// Finds the span for the whole request from any step inside it. Frameworks add their own steps, so
// the running span is usually one of those, and what an app says about a request belongs on the request.

const { trace } = require('@opentelemetry/api');

const requestOf = new WeakMap();

/** Notes, as each span starts, which one its request began with. Calls from other services start a new one. */
const trackRequests = {
  onStart(span, parentContext) {
    const parent = trace.getSpan(parentContext);
    requestOf.set(span, (parent && requestOf.get(parent)) || span);
  },
  onEnd() {},
  forceFlush: () => Promise.resolve(),
  shutdown: () => Promise.resolve(),
};

/** The request's span, or the given one when the request has already ended. */
function requestSpan(span) {
  const request = span && requestOf.get(span);
  return request && request.isRecording() ? request : span;
}

module.exports = { trackRequests, requestSpan };
