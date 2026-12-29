'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { networkEnv } = require('../lib/crash');

test('the crash sender keeps proxy and certificate settings, and nothing else', () => {
  const env = networkEnv({
    HTTPS_PROXY: 'http://proxy:3128',
    NO_PROXY: 'localhost',
    NODE_EXTRA_CA_CERTS: '/ca.pem',
    SystemRoot: 'C:\\Windows',
    NODE_OPTIONS: '--import @alertmend/node',
    ALERTMEND_KEY: 'k1',
    DATABASE_URL: 'postgres://secret',
  });
  assert.deepEqual(env, {
    HTTPS_PROXY: 'http://proxy:3128',
    NO_PROXY: 'localhost',
    NODE_EXTRA_CA_CERTS: '/ca.pem',
    SystemRoot: 'C:\\Windows',
    NODE_USE_ENV_PROXY: '1',
  });
  assert.deepEqual(networkEnv({ PATH: '/usr/bin' }), { PATH: '/usr/bin' });
});
