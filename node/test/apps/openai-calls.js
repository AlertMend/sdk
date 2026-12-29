'use strict';
// Every way an app can call OpenAI's library, against a stand-in for its API. The model's name
// says what goes wrong, and finds the call among the recorded ones. Prints what the app got.
const http = require('http');

const usage = {
  prompt_tokens: 5,
  completion_tokens: 2,
  total_tokens: 7,
  input_tokens: 5,
  output_tokens: 2,
  prompt_tokens_details: { cached_tokens: 3, cache_write_tokens: 1 },
  input_tokens_details: { cached_tokens: 3, cache_write_tokens: 1 },
};
const words = ['Hello', ' there'];
const chat = (model, choice, more) => ({
  id: 'c1',
  model,
  created: 1,
  choices: [{ index: 0, finish_reason: 'stop', logprobs: null, ...choice }],
  ...more,
});
const message = {
  id: 'm1',
  type: 'message',
  role: 'assistant',
  status: 'completed',
  content: [{ type: 'output_text', text: words.join(''), annotations: [] }],
};
const response = (model, more) => ({
  id: 'r1',
  object: 'response',
  created_at: 1,
  model,
  status: 'completed',
  error: null,
  output: [message],
  usage,
  ...more,
});
const broken = { status: 'failed', output: [], error: { code: 'server_error', message: 'The model failed' } };

function chatParts(model) {
  const parts = words.map((content) => ({
    ...chat(model, { delta: { role: 'assistant', content }, finish_reason: null }),
    object: 'chat.completion.chunk',
  }));
  return [
    ...parts,
    { ...chat(model, { delta: {} }), object: 'chat.completion.chunk' },
    { ...chat(model), object: 'chat.completion.chunk', choices: [], usage },
  ];
}
function responseParts(model) {
  const at = { item_id: 'm1', output_index: 0, content_index: 0 };
  const start = [
    { type: 'response.created', response: response(model, { status: 'in_progress', output: [], usage: null }) },
    { type: 'response.output_item.added', output_index: 0, item: { ...message, status: 'in_progress', content: [] } },
    { type: 'response.content_part.added', ...at, part: { type: 'output_text', text: '', annotations: [] } },
    ...words.map((delta) => ({ type: 'response.output_text.delta', ...at, delta, logprobs: [] })),
  ];
  if (model.includes('failed')) return [...start, { type: 'response.failed', response: response(model, broken) }];
  if (model.includes('error-event'))
    return [...start, { type: 'error', code: 'server_error', message: 'The model failed', param: null }];
  if (model.includes('limit'))
    return [...start, { type: 'response.incomplete', response: response(model, { status: 'incomplete' }) }];
  return [
    ...start,
    { type: 'response.output_item.done', output_index: 0, item: message },
    { type: 'response.completed', response: response(model) },
  ];
}

const api = http.createServer(async (req, res) => {
  let raw = '';
  for await (const c of req) raw += c;
  const { model, stream } = JSON.parse(raw);
  const send = (status, body) => {
    res.writeHead(status, { 'content-type': 'application/json', 'x-request-id': 'req_1' });
    res.end(JSON.stringify(body));
  };
  if (model.includes('refused')) return send(429, { error: { message: 'Slow down', type: 'rate_limit' } });
  const forChat = req.url === '/chat/completions';
  if (req.url === '/embeddings')
    return send(200, { object: 'list', model, data: [{ object: 'embedding', index: 0, embedding: [1, 2] }], usage });
  if (!stream)
    return send(
      200,
      forChat
        ? {
            ...chat(model, { message: { role: 'assistant', content: '{"a":1}', refusal: null } }),
            object: 'chat.completion',
            usage,
          }
        : response(model, model.includes('failed') ? broken : {}),
    );
  res.writeHead(200, { 'content-type': 'text/event-stream', 'x-request-id': 'req_1' });
  for (const part of forChat ? chatParts(model) : responseParts(model)) {
    if (textOf(part)) await new Promise((ok) => setTimeout(ok, 15));
    res.write(`${part.type ? `event: ${part.type}\n` : ''}data: ${JSON.stringify(part)}\n\n`);
    if (model.includes('cut')) return setTimeout(() => res.destroy(), 30);
  }
  return res.end('data: [DONE]\n\n');
});

const textOf = (part) =>
  part.choices?.[0]?.delta?.content || (part.type === 'response.output_text.delta' ? part.delta : '') || '';
async function read(stream) {
  let out = '';
  for await (const part of stream) out += textOf(part);
  return out;
}

module.exports = async function run(OpenAI) {
  await new Promise((ok) => api.listen(0, '127.0.0.1', ok));
  const open = (port) => new OpenAI({ apiKey: 'x', baseURL: `http://127.0.0.1:${port}`, maxRetries: 0 });
  const ai = open(api.address().port);
  const messages = [{ role: 'user', content: 'Hi' }];
  const got = {};
  const attempt = async (name, fn) => {
    try {
      got[name] = await fn(name);
    } catch (e) {
      got[name] = `${e.constructor.name}: ${e.message}`;
    }
  };
  const kinds = { chat: (o, more) => ai.chat.completions.create({ messages, ...o }, more) };
  if (ai.responses)
    kinds.responses = (o, more) => ai.responses.create({ input: 'Hi', instructions: 'Be secret', ...o }, more);
  for (const [kind, call] of Object.entries(kinds)) {
    const stream = (model, more) => call({ model, stream: true }, more);
    await attempt(`${kind}`, async (model) => {
      const r = await call({ model });
      return r.output_text || r.choices[0].message.content;
    });
    await attempt(`${kind}-refused`, (model) => call({ model }));
    await attempt(`${kind}-raw`, async (model) => {
      const r = await call({ model }).asResponse();
      await new Promise((ok) => setTimeout(ok, 20));
      return (await r.json()).model;
    });
    await attempt(`${kind}-with`, async (model) => {
      const r = await call({ model }).withResponse();
      return `${r.data.model} ${r.request_id}`;
    });
    await attempt(`${kind}-stream`, async (model) => read(await stream(model)));
    await attempt(`${kind}-stream-then`, (model) => stream(model).then(read));
    await attempt(`${kind}-stream-with`, async (model) => {
      const r = await stream(model).withResponse();
      return `${await read(r.data)} ${r.request_id}`;
    });
    await attempt(`${kind}-stream-raw`, async (model) =>
      (await (await stream(model).asResponse()).text()).includes('there'),
    );
    await attempt(`${kind}-stream-tee`, async (model) =>
      (await Promise.all((await stream(model)).tee().map(read))).join('|'),
    );
    await attempt(`${kind}-stream-refused`, async (model) => read(await stream(model)));
    await attempt(`${kind}-stream-cut`, async (model) => {
      try {
        return await read(await stream(model));
      } catch (_e) {
        return 'broke off';
      }
    });
    await attempt(`${kind}-stream-stopped`, async (model) => {
      for await (const part of await stream(model)) if (textOf(part)) return textOf(part);
      return '';
    });
    await attempt(`${kind}-stream-twice`, async (model) => {
      const s = await stream(model);
      await read(s);
      return read(s);
    });
  }
  if (ai.responses) {
    await attempt('responses-failed', async (model) => (await kinds.responses({ model })).status);
    for (const model of ['responses-stream-failed', 'responses-stream-limit', 'responses-stream-error-event']) {
      await attempt(model, async () => read(await kinds.responses({ model, stream: true })));
    }
    await attempt(
      'responses-helper',
      async (model) => (await ai.responses.stream({ model, input: 'Hi' }).finalResponse()).output_text,
    );
    await attempt('responses-parse', async (model) => (await ai.responses.parse({ model, input: 'Hi' })).output_text);
  }
  const completions = ai.chat.completions.parse ? ai.chat.completions : ai.beta.chat.completions;
  await attempt(
    'chat-parse',
    async (model) => (await completions.parse({ model, messages })).choices[0].message.content,
  );
  await attempt('chat-helper', async (model) => completions.stream({ model, messages }).finalContent());
  for (const model of ['embed', 'embed-refused'])
    await attempt(model, async () =>
      (await ai.embeddings.create({ model, input: 'Hi', encoding_format: 'float' })).data[0].embedding.join(),
    );
  await attempt(
    'embed-raw',
    async (model) =>
      (await (await ai.embeddings.create({ model, input: 'Hi', encoding_format: 'float' }).asResponse()).json()).model,
  );
  await attempt('chat-unreachable', (model) => open(1).chat.completions.create({ model, messages }));
  await attempt('chat-stream-unreachable', (model) =>
    open(1).chat.completions.create({ model, messages, stream: true }),
  );
  process.stdout.write(`${JSON.stringify(got)}\n`);
  api.closeAllConnections();
  api.close();
};
