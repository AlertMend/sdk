'use strict';
// Calls to OpenAI: each is recorded once, and the app gets what it gets without AlertMend.
// OPENAI_LIB=<folder of another version> node --test test/openai.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const { run, withReceiver, PKG } = require('./run-app');

const lib = process.env.OPENAI_LIB ? { OPENAI_LIB: process.env.OPENAI_LIB } : {};
const skip = !process.env.OPENAI_LIB && Number(process.versions.node.split('.')[0]) < 22 && 'OpenAI 7 needs Node 22';
const results = (r) => {
  assert.equal(r.code, 0, r.err);
  return JSON.parse(r.out);
};

for (const [name, args] of [
  ['CommonJS app', ['openai.js']],
  ['ES module app', ['openai.mjs']],
]) {
  test(
    `every kind of OpenAI call is recorded, and the app does not notice (${name})`,
    { skip: skip || (lib.OPENAI_LIB && name.startsWith('ES')) },
    () =>
      withReceiver({}, async (got, env) => {
        const [without, withIt] = await Promise.all([
          run(args, lib),
          run(['--import', PKG, ...args], {
            ...env,
            ...lib,
            OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT: 'true',
          }),
        ]);
        const expected = results(without);
        assert.deepEqual(results(withIt), expected);
        assert.equal(withIt.err, '');

        const calls = got.spans.filter((s) => s.attributes['gen_ai.operation.name']);
        const byModel = (list) => list.map((s) => s.attributes['gen_ai.request.model']).sort();
        assert.deepEqual(byModel(calls), Object.keys(expected).sort());
        const wentWrong = (n) => /refused|cut|failed|error-event|unreachable/.test(n);
        assert.deepEqual(byModel(calls.filter((s) => s.error)), Object.keys(expected).filter(wentWrong).sort());
        // Tokens are unknown when the app reads the raw answer itself, or stops early.
        const noTokens = byModel(calls.filter((s) => s.attributes['gen_ai.usage.input_tokens'] !== 5));
        assert.deepEqual(
          noTokens,
          Object.keys(expected)
            .filter(
              (n) =>
                /-raw|stopped/.test(n) ||
                (wentWrong(n) && !['responses-failed', 'responses-stream-failed'].includes(n)),
            )
            .sort(),
        );

        // Cached tokens are a part of those that were asked, and only a streamed answer has a first word.
        for (const { attributes: a, ms } of calls) {
          const name = a['gen_ai.request.model'];
          const known = a['gen_ai.usage.input_tokens'] === 5;
          assert.deepEqual(
            [a['gen_ai.usage.cache_read.input_tokens'], a['gen_ai.usage.cache_creation.input_tokens']],
            known ? [3, 1] : [undefined, undefined],
            name,
          );
          const first = a['gen_ai.response.time_to_first_chunk'];
          const streamed = /-stream|-helper/.test(name) && !/refused|unreachable|-raw|^responses-stream-cut/.test(name);
          assert.equal(typeof first, streamed ? 'number' : 'undefined', name);
          if (streamed) assert.ok(first >= 0.014 && first * 1000 <= ms + 5, `${name}: ${first} s of ${ms} ms`);
        }

        // The question and the answer.
        for (const s of calls.filter((c) =>
          /^(chat|responses)(-stream|-parse|-stream-tee)?$/.test(c.attributes['gen_ai.request.model']),
        )) {
          assert.ok(
            got.logs.filter((l) => l.traceId === s.traceId).length >= 2,
            `no texts for ${s.attributes['gen_ai.request.model']}`,
          );
        }
      }),
  );
}

test('questions and answers stay in the app unless they are asked for', { skip }, () =>
  withReceiver({}, async (got, env) => {
    results(await run(['--import', PKG, 'openai.js'], { ...env, ...lib }));
    assert.ok(got.spans.length);
    assert.doesNotMatch(JSON.stringify([got.spans, got.logs]), /Be secret|"Hi"|Hello/);
  }),
);
