'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('path');
const { spawn } = require('child_process');
const { receiver } = require('./receiver');

const APPS = path.join(__dirname, 'apps');
const PKG = '@alertmend/node';

function run(args, env, { onOut } = {}) {
  return new Promise((ok) => {
    const base = { PATH: process.env.PATH, HOME: process.env.HOME };
    const child = spawn(process.execPath, args, { cwd: APPS, env: { ...base, ...env } });
    const started = Date.now(); let out = '', err = '';
    child.stdout.on('data', (d) => { out += d; if (onOut) onOut(String(d), child); });
    child.stderr.on('data', (d) => { err += d; });
    const guard = setTimeout(() => child.kill('SIGKILL'), 25000);
    child.on('close', (code, signal) => { clearTimeout(guard); ok({ code, signal, out, err, ms: Date.now() - started }); });
  });
}
async function withReceiver(opts, fn) {
  const got = await receiver(opts);
  try { await fn(got, { ALERTMEND_URL: got.url, ALERTMEND_KEY: 'test-key' }); } finally { await got.close(); }
}
const serverSpan = (got) => got.spans.find((s) => s.name === 'GET /orders/:id');

const WAYS = [
  ['--import, CommonJS app', ['--import', PKG, 'plain.js']],
  ['--require, CommonJS app', ['--require', PKG, 'plain.js']],
  ['first line in code', ['in-code.js']],
  ['--import, ES module app', ['--import', PKG, 'plain.mjs']],
];

for (const [name, args] of WAYS) {
  test(`${name}: traces with routes, and every kind of log`, () => withReceiver({}, async (got, env) => {
    const r = await run(args, env);
    assert.equal(r.code, 0, r.err);
    assert.equal(r.err.includes('[alertmend]'), false, r.err);
    assert.deepEqual([...got.keys], ['Bearer test-key']);

    const span = serverSpan(got);
    assert.ok(span, `no route span in: ${got.spans.map((s) => s.name)}`);
    assert.equal(span.resource['service.name'], 'checkout');
    assert.equal(span.resource['service.version'], '2.3.1');
    assert.equal(span.resource['deployment.environment'], 'production');
    assert.equal(span.resource['telemetry.distro.name'], PKG);
    assert.deepEqual(got.spans.filter((x) => /query|expressInit/.test(x.name)), []);

    for (const [text, severity] of [['order 7', 'INFO'], ['slow stock', 'WARN'], ['winston line', 'info'], ['pino line', 'info']]) {
      const lines = got.logs.filter((l) => l.body === text);
      assert.equal(lines.length, 1, `"${text}" arrived ${lines.length} times`);
      assert.equal(lines[0].severity.toLowerCase(), severity.toLowerCase());
      assert.equal(lines[0].traceId, span.traceId, `"${text}" is not tied to its request`);
    }
    // The app still prints as before, colours included.
    assert.match(r.out, /order 7/);
    assert.match(r.err, /\u001b\[33mslow/);
  }));
}

test('the Connect an app settings work as they are', () => withReceiver({}, async (got) => {
  const r = await run(['--import', PKG, 'plain.mjs'], {
    OTEL_EXPORTER_OTLP_ENDPOINT: got.url, OTEL_EXPORTER_OTLP_PROTOCOL: 'http/protobuf', OTEL_EXPORTER_OTLP_HEADERS: 'Authorization=Bearer screen-key',
    OTEL_SERVICE_NAME: 'a-1', OTEL_RESOURCE_ATTRIBUTES: 'deployment.environment=production,alertmend.app=a-1',
    OTEL_TRACES_EXPORTER: 'otlp', OTEL_LOGS_EXPORTER: 'otlp', OTEL_METRICS_EXPORTER: 'none',
  });
  assert.doesNotMatch(r.err, /alertmend\]/);
  assert.deepEqual([...got.keys], ['Bearer screen-key']);
  assert.equal(serverSpan(got).resource['service.name'], 'a-1');
  assert.equal(got.logs.find((l) => l.body === 'order 7').resource['service.name'], 'a-1');
}));

test('your own data and handled errors are on the request', () => withReceiver({}, async (got, env) => {
  await run(['in-code.js'], env);
  // On the request itself, which is what people open, not on the framework step that was running.
  assert.equal(serverSpan(got).attributes.order_id, '7');
  const failed = got.spans.find((s) => s.attributes.provider === 'acme');
  assert.equal(failed.error, true);
  assert.equal(failed.events.find((e) => e.name === 'exception').attributes['exception.message'], 'card declined');
  const line = got.logs.find((l) => l.body === 'TypeError: card declined');
  assert.match(line.attributes['exception.stacktrace'], /body\.js/);
}));

test('traces only and logs only send nothing else', async () => {
  await withReceiver({}, async (got, env) => {
    await run(['--import', PKG, 'plain.js'], { ...env, ALERTMEND_SEND: 'traces' });
    assert.ok(serverSpan(got)); assert.equal(got.paths.includes('/v1/logs'), false);
  });
  await withReceiver({}, async (got, env) => {
    await run(['--import', PKG, 'plain.js'], { ...env, ALERTMEND_SEND: 'logs' });
    assert.equal(got.paths.includes('/v1/traces'), false);
    assert.deepEqual(['order 7', 'slow stock', 'winston line', 'pino line'].filter((t) => !got.logs.some((l) => l.body === t)), []);
  });
});

test('console logs can be turned off', () => withReceiver({}, async (got, env) => {
  await run(['--import', PKG, 'plain.js'], { ...env, ALERTMEND_CONSOLE_LOGS: 'false' });
  assert.equal(got.logs.some((l) => l.body === 'order 7'), false);
  assert.ok(got.logs.some((l) => l.body === 'winston line'));
}));

for (const how of ['throw', 'reject']) {
  test(`a crash (${how}) is reported, and the app ends exactly as without the package`, () => withReceiver({}, async (got, env) => {
    const without = await run(['crash.js', how], {});
    const r = await run(['--import', PKG, 'crash.js', how], env);
    assert.equal(r.code, without.code);
    assert.match(r.err, /RangeError: bad stock/);
    const line = got.logs.find((l) => l.severity === 'FATAL');
    assert.equal(line.body, 'App crashed: RangeError: bad stock');
    assert.match(line.attributes['exception.stacktrace'], /crash\.js/);
    assert.equal(line.resource['service.name'], 'checkout');
    assert.deepEqual([...got.keys], ['Bearer test-key']);
  }));
}

for (const how of ['crash', 'handled']) {
  test(`the request just before an uncaught error is not lost (${how})`, () => withReceiver({}, async (got, env) => {
    const r = await run(['--import', PKG, 'crash-late.js', how], env);
    const spans = got.spans.filter((s) => s.name === 'GET /orders/:id');
    assert.equal(spans.length, 1, `the request arrived ${spans.length} times`);
    for (const body of ['handling order 7', 'App crashed: Error: no stock data']) {
      const lines = got.logs.filter((l) => l.body === body);
      assert.equal(lines.length, 1, `"${body}" arrived ${lines.length} times`);
      assert.equal(lines[0].traceId, spans[0].traceId, `"${body}" is not tied to the request`);
    }
    if (how === 'crash') assert.equal(r.code, 1);
    else { assert.equal(r.code, 0); assert.match(r.out, /still running/); }
  }));
}

test('with traces only, a crash still sends the last requests', () => withReceiver({}, async (got, env) => {
  await run(['--import', PKG, 'crash-late.js', 'crash'], { ...env, ALERTMEND_SEND: 'traces' });
  assert.equal(got.spans.filter((s) => s.name === 'GET /orders/:id').length, 1);
  assert.equal(got.paths.includes('/v1/logs'), false);
}));

test('a crash does not hang when AlertMend cannot be reached', async () => {
  const r = await run(['--import', PKG, 'crash-late.js', 'crash'], { ALERTMEND_URL: 'http://127.0.0.1:9', ALERTMEND_KEY: 'k' });
  assert.equal(r.code, 1);
  assert.ok(r.ms < 5000, `took ${r.ms} ms to end`);
});

test('a short job sends its logs before it ends', () => withReceiver({}, async (got, env) => {
  const r = await run(['--import', PKG, 'quick.js'], env);
  assert.equal(r.code, 0);
  assert.ok(got.logs.some((l) => l.body === 'quick job'));
}));

test('ending early keeps the exit code, and leaves other beforeExit work alone', async () => {
  const dead = { ALERTMEND_URL: 'http://127.0.0.1:9', ALERTMEND_KEY: 'test-key' };
  const r = await run(['--import', PKG, 'late-work.js', 'code'], dead);
  assert.equal(r.code, 3);
  const late = await run(['--import', PKG, 'late-work.js', 'work'], dead);
  assert.match(late.out, /late work done/);
});

test('SIGTERM still stops the app, after sending what is left', () => withReceiver({}, async (got, env) => {
  const r = await run(['--import', PKG, 'server.js'], env, { onOut: (_t, child) => child.kill('SIGTERM') });
  assert.equal(r.signal, 'SIGTERM');
  assert.ok(got.logs.some((l) => l.body === 'ready'));
}));

test("an app's own SIGTERM handler decides how it ends", () => withReceiver({}, async (_got, env) => {
  const r = await run(['--import', PKG, 'server.js', 'own'], env, { onOut: (t, child) => { if (t.includes('ready')) child.kill('SIGTERM'); } });
  assert.equal(r.code, 7);
  assert.match(r.out, /closing/);
}));

test('a wrong key, or an address nobody answers, is said once and does not touch the app', async () => {
  await withReceiver({ status: 401 }, async (_got, env) => {
    const r = await run(['--import', PKG, 'plain.js'], env);
    assert.equal(r.code, 0);
    assert.match(r.err, /did not accept the key \(401\)\. Check ALERTMEND_KEY/);
    assert.equal(r.err.match(/Could not send logs/g).length, 1);
    assert.doesNotMatch(r.err + r.out, /test-key/);
  });
  const r = await run(['--import', PKG, 'plain.js'], { ALERTMEND_URL: 'http://127.0.0.1:9', ALERTMEND_KEY: 'test-key' });
  assert.equal(r.code, 0);
  assert.match(r.out, /order 7/);
  assert.ok(r.ms < 5000, `took ${r.ms} ms to end`);
});

test('without settings the app runs as usual', async () => {
  const r = await run(['--import', PKG, 'plain.mjs'], {});
  assert.equal(r.code, 0);
  assert.match(r.out, /order 7/);
  assert.match(r.err, /\[alertmend\] Not started: ALERTMEND_URL is not set\./);
  const quiet = await run(['--import', PKG, 'plain.js'], { ALERTMEND_ENABLED: 'false' });
  assert.doesNotMatch(quiet.err, /alertmend/);
});

test('it stays off next to OpenTelemetry, and is loaded only once', async () => {
  await withReceiver({}, async (got, env) => {
    const r = await run(['--require', '@opentelemetry/auto-instrumentations-node/register', '--import', PKG, 'quick.js'],
      { ...env, OTEL_TRACES_EXPORTER: 'otlp', OTEL_LOGS_EXPORTER: 'none', OTEL_METRICS_EXPORTER: 'none', OTEL_EXPORTER_OTLP_ENDPOINT: got.url, OTEL_NODE_RESOURCE_DETECTORS: 'env' });
    assert.match(r.err, /Not started: OpenTelemetry is already running/);
  });
  await withReceiver({}, async (got, env) => {
    const r = await run(['--import', PKG, 'in-code.js'], env);
    assert.doesNotMatch(r.err, /Not started/);
    assert.equal(got.logs.filter((l) => l.body === 'order 7').length, 1);
    assert.equal(got.spans.filter((s) => s.name === 'GET /orders/:id').length, 1);
  });
});
