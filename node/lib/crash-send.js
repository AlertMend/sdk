'use strict';
// Run by crash.js in its own process: reads what to send from stdin and posts it. Exits with 0
// only when all of it was accepted.
let input = '';
process.stdin.on('data', (d) => {
  input += d;
});
process.stdin.on('end', () => {
  const { headers, posts } = JSON.parse(input);
  let left = posts.length;
  let failed = false;
  const done = (ok) => {
    failed = failed || !ok;
    left -= 1;
    if (!left) process.exit(failed ? 1 : 0);
  };
  for (const post of posts) {
    const body = Buffer.from(post.body, 'base64');
    const client = post.url.startsWith('https:') ? require('https') : require('http');
    const req = client.request(
      post.url,
      {
        method: 'POST',
        headers: { ...headers, 'content-type': 'application/x-protobuf', 'content-length': body.length },
        timeout: 2500,
      },
      (res) => {
        res.resume();
        res.on('end', () => done(res.statusCode < 300));
      },
    );
    req.on('timeout', () => req.destroy(new Error('timeout')));
    req.on('error', () => done(false));
    req.end(body);
  }
});
