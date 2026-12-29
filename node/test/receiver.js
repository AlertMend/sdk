'use strict';
// A stand-in for AlertMend's gateway: keeps what arrives and reads it back as plain objects.
const http = require('http');
const zlib = require('zlib');

function fields(buf) {
  const out = [];
  let i = 0;
  const varint = () => {
    let r = 0n,
      s = 0n,
      b;
    do {
      b = buf[i];
      i += 1;
      r |= BigInt(b & 127) << s;
      s += 7n;
    } while (b & 128);
    return r;
  };
  while (i < buf.length) {
    const tag = Number(varint());
    const no = tag >> 3;
    const type = tag & 7;
    if (type === 0) out.push([no, varint()]);
    else if (type === 1) {
      out.push([no, buf.subarray(i, i + 8)]);
      i += 8;
    } else if (type === 5) {
      out.push([no, buf.subarray(i, i + 4)]);
      i += 4;
    } else {
      const n = Number(varint());
      out.push([no, buf.subarray(i, i + n)]);
      i += n;
    }
  }
  return out;
}
const all = (f, no) => f.filter(([n]) => n === no).map(([, v]) => v);
const one = (f, no) => all(f, no)[0];
const text = (v) => (v === undefined ? '' : v.toString('utf8'));
const hex = (v) => (v === undefined ? '' : v.toString('hex'));
function anyValue(v) {
  if (!v) return undefined;
  const [[no, x] = []] = fields(v);
  return no === 1 ? text(x) : no === 2 ? Boolean(x) : no === 3 ? Number(x) : no === 4 ? x.readDoubleLE(0) : undefined;
}
const attrs = (list) =>
  Object.fromEntries(
    list.map((kv) => {
      const f = fields(kv);
      return [text(one(f, 1)), anyValue(one(f, 2))];
    }),
  );
const resourceOf = (f) => (one(f, 1) ? attrs(all(fields(one(f, 1)), 1)) : {});

function readTraces(body) {
  return all(fields(body), 1).flatMap((rs) => {
    const r = fields(rs);
    const resource = resourceOf(r);
    return all(r, 2).flatMap((ss) => {
      const s = fields(ss);
      const scope = text(one(fields(one(s, 1)), 1));
      return all(s, 2).map((sp) => {
        const f = fields(sp);
        const st = one(f, 15);
        return {
          resource,
          scope,
          traceId: hex(one(f, 1)),
          spanId: hex(one(f, 2)),
          name: text(one(f, 5)),
          ms: Number(one(f, 8).readBigUInt64LE(0) - one(f, 7).readBigUInt64LE(0)) / 1e6,
          kind: Number(one(f, 6) || 0),
          attributes: attrs(all(f, 9)),
          events: all(f, 11).map((e) => ({ name: text(one(fields(e), 2)), attributes: attrs(all(fields(e), 3)) })),
          error: st ? Number(one(fields(st), 3) || 0) === 2 : false,
        };
      });
    });
  });
}
function readLogs(body) {
  return all(fields(body), 1).flatMap((rl) => {
    const r = fields(rl);
    const resource = resourceOf(r);
    return all(r, 2).flatMap((sl) => {
      const s = fields(sl);
      const scope = text(one(fields(one(s, 1)), 1));
      return all(s, 2).map((lr) => {
        const f = fields(lr);
        return {
          resource,
          scope,
          severity: text(one(f, 3)),
          body: anyValue(one(f, 5)),
          attributes: attrs(all(f, 6)),
          traceId: hex(one(f, 9)),
          spanId: hex(one(f, 10)),
        };
      });
    });
  });
}
function readJsonLogs(body) {
  const a = (list) => Object.fromEntries((list || []).map((x) => [x.key, x.value.stringValue]));
  return JSON.parse(body).resourceLogs.flatMap((rl) =>
    rl.scopeLogs.flatMap((sl) =>
      sl.logRecords.map((l) => ({
        resource: a(rl.resource.attributes),
        scope: sl.scope.name,
        severity: l.severityText,
        body: l.body.stringValue,
        attributes: a(l.attributes),
        traceId: '',
      })),
    ),
  );
}

async function receiver({ status = 200, delay = 0 } = {}) {
  const got = { spans: [], logs: [], keys: new Set(), paths: [] };
  const server = http.createServer((req, res) => {
    const chunks = [];
    req.on('data', (c) => chunks.push(c));
    req.on('end', () =>
      setTimeout(() => {
        let body = Buffer.concat(chunks);
        if (req.headers['content-encoding'] === 'gzip') body = zlib.gunzipSync(body);
        got.paths.push(req.url);
        got.keys.add(req.headers.authorization);
        if (status === 200) {
          if (req.url === '/v1/traces') got.spans.push(...readTraces(body));
          else if (req.headers['content-type'] === 'application/json') got.logs.push(...readJsonLogs(body.toString()));
          else got.logs.push(...readLogs(body));
        }
        res.writeHead(status, { 'content-type': 'application/x-protobuf' });
        res.end();
      }, delay),
    );
  });
  await new Promise((ok) => server.listen(0, '127.0.0.1', ok));
  got.url = `http://127.0.0.1:${server.address().port}`;
  got.close = () =>
    new Promise((ok) => {
      server.closeAllConnections();
      server.close(ok);
    });
  return got;
}
module.exports = { receiver };
