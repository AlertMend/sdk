'use strict';
// Runs one of the apps next to a stand-in for AlertMend's gateway.
const path = require('path');
const { spawn } = require('child_process');
const { receiver } = require('./receiver');

const APPS = path.join(__dirname, 'apps');
const PKG = '@alertmend/node';

function run(args, env, { onOut } = {}) {
  return new Promise((ok) => {
    const base = { PATH: process.env.PATH, HOME: process.env.HOME };
    const child = spawn(process.execPath, args, { cwd: APPS, env: { ...base, ...env } });
    const started = Date.now();
    let out = '',
      err = '';
    child.stdout.on('data', (d) => {
      out += d;
      if (onOut) onOut(String(d), child);
    });
    child.stderr.on('data', (d) => {
      err += d;
    });
    const guard = setTimeout(() => child.kill('SIGKILL'), 25000);
    child.on('close', (code, signal) => {
      clearTimeout(guard);
      ok({ code, signal, out, err, ms: Date.now() - started });
    });
  });
}
async function withReceiver(opts, fn) {
  const got = await receiver(opts);
  try {
    await fn(got, { ALERTMEND_URL: got.url, ALERTMEND_KEY: 'test-key' });
  } finally {
    await got.close();
  }
}
module.exports = { run, withReceiver, PKG };
