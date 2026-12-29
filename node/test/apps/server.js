// Runs until it is stopped. With "own", the app has its own SIGTERM handler.
const server = require('http')
  .createServer((q, r) => r.end('ok'))
  .listen(0, () => {
    console.log('ready');
  });
if (process.argv[2] === 'own')
  process.on('SIGTERM', () => {
    console.log('closing');
    server.close(() => setTimeout(() => process.exit(7), 300));
  });
