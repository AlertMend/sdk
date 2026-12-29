'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { withoutRoutineConnects } = require('../lib/connect-steps');

const step = (name, ms, over = {}) => ({
  name,
  duration: [Math.floor(ms / 1000), (ms % 1000) * 1e6],
  status: { code: 0 },
  attributes: { 'db.system': 'postgresql' },
  ...over,
});

test('taking a connection from the pool is sent only when it was slow or failed', () => {
  const sent = [];
  const processor = withoutRoutineConnects({ onEnd: (s) => sent.push(s) });
  const keep = [
    step('pg-pool.connect', 250),
    step('pg-pool.connect', 0.1, { status: { code: 2 } }),
    step('pg.query:SELECT shop', 0.1),
    step('connect', 0.1, { attributes: {} }), // the app's own step, not a database's
  ];
  const drop = [
    step('pg-pool.connect', 0.03),
    step('pg.connect', 4),
    step('redis-connect', 1, { attributes: { 'db.system.name': 'redis' } }),
  ];
  for (const s of [...drop, ...keep]) processor.onEnd(s);
  assert.deepEqual(sent, keep);
});
