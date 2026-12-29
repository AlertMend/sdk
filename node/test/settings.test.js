'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('path');
const { readSettings, baseUrl, nodeSupported } = require('../lib/settings');

const APPS = path.join(__dirname, 'apps');
const read = (env, o) => readSettings(env, { appDir: APPS, nodeVersion: '20.20.2', ...o });
const OK = { ALERTMEND_URL: 'https://gw.example.com', ALERTMEND_KEY: 'k1' };

test('a key and an address are enough; name and version come from package.json', () => {
  const s = read(OK);
  assert.equal(s.ok, true);
  assert.deepEqual(
    [s.url, s.headers.Authorization, s.traces, s.logs],
    ['https://gw.example.com', 'Bearer k1', true, true],
  );
  assert.deepEqual([s.service, s.version, s.environment], ['checkout', '2.3.1', 'production']);
});

test('what is missing or wrong is named', () => {
  const reason = (env, o) => {
    const s = read(env, o);
    assert.equal(s.ok, false);
    return s.reason;
  };
  assert.match(reason({}), /ALERTMEND_URL is not set/);
  assert.match(reason({ ALERTMEND_URL: 'gw.example.com', ALERTMEND_KEY: 'k' }), /not a valid http or https address/);
  assert.match(reason({ ALERTMEND_URL: OK.ALERTMEND_URL }), /ALERTMEND_KEY is not set/);
  assert.match(reason({ ...OK, ALERTMEND_KEY: 'a b' }), /space or line break/);
  assert.match(reason({ ...OK, ALERTMEND_SEND: 'metrics' }), /both, traces or logs/);
  assert.match(reason(OK, { nodeVersion: '16.15.1' }), /Node 16\.15\.1 is not supported/);
  assert.equal(reason({ ...OK, ALERTMEND_ENABLED: 'false' }), '');
});

test('no reason ever repeats the key', () => {
  for (const env of [
    { ALERTMEND_KEY: 'sec ret' },
    { ...OK, ALERTMEND_KEY: 'sec ret' },
    { ...OK, ALERTMEND_KEY: 'secret', ALERTMEND_SEND: 'x' },
  ]) {
    assert.doesNotMatch(read(env).reason, /sec/);
  }
});

test('traces or logs alone', () => {
  const t = read({ ...OK, ALERTMEND_SEND: 'traces' });
  assert.deepEqual([t.traces, t.logs], [true, false]);
  const l = read({ ...OK, ALERTMEND_SEND: 'Logs' });
  assert.deepEqual([l.traces, l.logs], [false, true]);
});

test('through the agent no key is needed, and logs stay off unless asked for', () => {
  const s = read({ ALERTMEND_AGENT_URL: 'http://localhost:4318' });
  assert.deepEqual([s.ok, s.url, s.traces, s.logs, s.headers], [true, 'http://localhost:4318', true, false, {}]);
  assert.equal(read({ ALERTMEND_AGENT_URL: 'http://localhost:4318', ALERTMEND_SEND: 'both' }).logs, true);
});

test('settings win over package.json and OTEL_SERVICE_NAME', () => {
  assert.equal(read({ ...OK, OTEL_SERVICE_NAME: 'otel' }).service, 'otel');
  const s = read({
    ...OK,
    OTEL_SERVICE_NAME: 'otel',
    ALERTMEND_SERVICE: 'pay',
    ALERTMEND_VERSION: '9',
    ALERTMEND_ENV: 'qa',
  });
  assert.deepEqual([s.service, s.version, s.environment], ['pay', '9', 'qa']);
});

// The block AlertMend's "Connect an app" screen gives, as it is.
const SCREEN = {
  OTEL_EXPORTER_OTLP_ENDPOINT: 'https://gw.example.com',
  OTEL_EXPORTER_OTLP_PROTOCOL: 'http/protobuf',
  OTEL_EXPORTER_OTLP_HEADERS: 'Authorization=Bearer k1',
  OTEL_SERVICE_NAME: 'a-1',
  OTEL_RESOURCE_ATTRIBUTES: 'deployment.environment=staging,alertmend.app=a-1',
  OTEL_TRACES_EXPORTER: 'otlp',
  OTEL_LOGS_EXPORTER: 'otlp',
  OTEL_METRICS_EXPORTER: 'none',
};

test('the settings from the Connect an app screen work as they are', () => {
  const s = read({ ...SCREEN, NODE_ENV: 'development' });
  assert.deepEqual(
    [s.ok, s.url, s.headers, s.traces, s.logs],
    [true, 'https://gw.example.com', { Authorization: 'Bearer k1' }, true, true],
  );
  assert.deepEqual([s.service, s.environment], ['a-1', 'staging']);
  const l = read({ ...SCREEN, OTEL_TRACES_EXPORTER: 'none' });
  assert.deepEqual([l.traces, l.logs], [false, true]);
  const t = read({ ...SCREEN, OTEL_LOGS_EXPORTER: 'none' });
  assert.deepEqual([t.traces, t.logs], [true, false]);
  assert.match(read({ ...SCREEN, OTEL_TRACES_EXPORTER: 'none', OTEL_LOGS_EXPORTER: 'none' }).reason, /nothing to send/);
  assert.equal(
    read({ ...SCREEN, OTEL_EXPORTER_OTLP_HEADERS: 'Authorization=Bearer%20k1' }).headers.Authorization,
    'Bearer k1',
  );
});

test('ALERTMEND_ settings win over OTEL_ ones, and only AlertMend itself always needs a key', () => {
  const s = read({
    ...SCREEN,
    ALERTMEND_URL: 'https://other.example.com',
    ALERTMEND_KEY: 'k2',
    ALERTMEND_SEND: 'logs',
    ALERTMEND_ENV: 'qa',
  });
  assert.deepEqual(
    [s.url, s.headers, s.traces, s.environment],
    ['https://other.example.com', { Authorization: 'Bearer k2' }, false, 'qa'],
  );
  assert.equal(read({ OTEL_EXPORTER_OTLP_ENDPOINT: 'http://collector:4318' }).ok, true);
  assert.match(read({ ALERTMEND_URL: 'https://gw.example.com' }).reason, /ALERTMEND_KEY is not set/);
  // A key meant for AlertMend directly is not handed to the agent.
  assert.deepEqual(read({ ...SCREEN, ALERTMEND_AGENT_URL: 'http://localhost:4318' }).headers, {});
});

test('addresses are tidied, and a pasted Bearer is dropped', () => {
  assert.equal(baseUrl('https://gw.example.com/'), 'https://gw.example.com');
  assert.equal(baseUrl(' http://1.2.3.4:14318/v1/traces '), 'http://1.2.3.4:14318');
  assert.equal(baseUrl('https://x.example.com/otlp/'), 'https://x.example.com/otlp');
  assert.equal(baseUrl('ftp://x'), '');
  assert.equal(read({ ...OK, ALERTMEND_KEY: 'Bearer k1' }).headers.Authorization, 'Bearer k1');
});

test('supported Node versions', () => {
  assert.deepEqual(['18.18.0', '18.19.0', '19.9.0', '20.5.1', '20.6.0', '22.0.0', '25.9.0'].map(nodeSupported), [
    false,
    true,
    false,
    false,
    true,
    true,
    true,
  ]);
});

test('every library in the list can be loaded and is a pinned dependency', () => {
  const { instrumentations, LIBRARIES, LOGGERS } = require('../lib/instrumentations');
  const problems = [];
  const names = Object.keys({ ...LIBRARIES, ...LOGGERS });
  const loaded = instrumentations(true, (m) => problems.push(m));
  loaded.forEach((i) => i.disable());
  assert.deepEqual(problems, []);
  assert.equal(loaded.length, names.length);
  const deps = require('../package.json').dependencies;
  for (const n of names) assert.match(deps[`@opentelemetry/instrumentation-${n}`] || '', /^\d+\.\d+\.\d+$/, n);
  for (const [n, v] of Object.entries(deps)) assert.match(v, /^\d/, `${n} must be an exact version`);
});

test('a key is never sent over plain http, except to this machine or when allowed', () => {
  const r = read({ ALERTMEND_URL: 'http://gw.example.com', ALERTMEND_KEY: 'k1' });
  assert.equal(r.ok, false);
  assert.match(r.reason, /ALERTMEND_URL uses http/);
  assert.doesNotMatch(r.reason, /k1/);
  assert.match(
    read({
      OTEL_EXPORTER_OTLP_ENDPOINT: 'http://collector:4318',
      OTEL_EXPORTER_OTLP_HEADERS: 'Authorization=Bearer k1',
    }).reason,
    /OTEL_EXPORTER_OTLP_ENDPOINT uses http/,
  );
  for (const url of ['http://localhost:4318', 'http://127.0.0.1:4318', 'http://[::1]:4318', 'http://otel.localhost']) {
    assert.equal(read({ ALERTMEND_URL: url, ALERTMEND_KEY: 'k1' }).ok, true, url);
  }
  assert.equal(
    read({ ALERTMEND_URL: 'http://gw.example.com', ALERTMEND_KEY: 'k1', ALERTMEND_ALLOW_INSECURE: 'true' }).ok,
    true,
  );
  // No key, nothing to protect: a plain collector stays fine.
  assert.equal(read({ OTEL_EXPORTER_OTLP_ENDPOINT: 'http://collector:4318' }).ok, true);
});
