'use strict';
// Sends what is still waiting when the app ends on its own or is told to stop.

const { isMainThread } = require('worker_threads');

const FLUSH_MS = 1500;

function within(promise, ms) {
  let timer;
  const limit = new Promise((resolve) => {
    timer = setTimeout(resolve, ms);
  });
  return Promise.race([Promise.resolve(promise).catch(() => {}), limit]).finally(() => clearTimeout(timer));
}

function flushOnExit(flush) {
  let flushed = false;
  // beforeExit means the app has nothing left to do. It comes back once the flush is done.
  process.on('beforeExit', () => {
    if (flushed) return;
    flushed = true;
    // When AlertMend cannot be reached, the retries would keep the finished app alive for
    // several more seconds. Nobody else asked to run at this point, so it can end here; with
    // another beforeExit listener the app may have started new work, and is left alone.
    const onlyUs = process.listenerCount('beforeExit') === 1;
    within(flush(), FLUSH_MS).then(() => {
      if (onlyUs && isMainThread) process.exit();
    });
  });
  if (!isMainThread) return;
  for (const signal of ['SIGTERM', 'SIGINT']) {
    // Listening for a signal cancels Node's own "stop now". So when the app has no handler of
    // its own, the signal is sent again after the flush and stops the app as usual.
    process.once(signal, () => {
      const appHandlesIt = process.listenerCount(signal) > 0;
      within(flush(), FLUSH_MS).then(() => {
        if (!appHandlesIt) process.kill(process.pid, signal);
      });
    });
  }
}

module.exports = { flushOnExit, within };
