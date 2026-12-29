// Answers one request, whose timer throws a moment later. With "handled", the app catches it
// itself and goes on.
const http = require('http');
const express = require('express');
const app = express();
app.get('/orders/:id', (req, res) => {
  console.log(`handling order ${req.params.id}`);
  res.send('ok');
  setTimeout(() => {
    throw new Error('no stock data');
  }, 300);
});
const server = app.listen(0, '127.0.0.1', () =>
  http.get(`http://127.0.0.1:${server.address().port}/orders/7`, (r) => r.resume()),
);
if (process.argv[2] === 'handled') {
  process.on('uncaughtException', () => {
    console.log('still running');
    server.close();
    server.closeAllConnections();
  });
}
