'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { reportFailures } = require('../lib/start');

test('failures are said at most every five minutes, and recovery is said once', () => {
  let t = 0;
  const said = [];
  const results = [];
  const exporter = { export: (items, done) => done(results.shift()) };
  reportFailures(
    exporter,
    'traces',
    'https://gw.example.com',
    (m) => said.push(m),
    () => t,
  );
  const fail = { code: 1, error: { message: 'connect ECONNREFUSED' } };
  const send = (r) => {
    results.push(r);
    exporter.export([], () => {});
  };

  send(fail);
  t += 1000;
  send(fail);
  assert.equal(said.length, 1);
  assert.match(said[0], /Could not send traces: connect ECONNREFUSED/);
  t += 5 * 60 * 1000;
  send({ code: 1, error: { code: 401 } });
  assert.match(said[1], /did not accept the key \(401\)/);
  send({ code: 0 });
  assert.equal(said[2], 'Sending traces again.');
  send({ code: 0 });
  assert.equal(said.length, 3);
  send(fail);
  assert.equal(said.length, 4, 'a new failure after recovery is said at once');
});
