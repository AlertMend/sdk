'use strict';
module.exports = ({ express, http, alertmend, winston, pino }) => {
  const app = express();
  const log = winston && winston.createLogger({ transports: [new winston.transports.Console()] });
  const plog = pino && pino();
  app.get('/orders/:id', (req, res) => {
    console.log('order %s', req.params.id);
    console.warn('\u001b[33mslow\u001b[39m stock');
    if (log) log.info('winston line');
    if (plog) plog.info('pino line');
    if (alertmend) {
      alertmend.setAttributes({ order_id: req.params.id });
      alertmend.captureError(new TypeError('card declined'), { provider: 'acme' });
    }
    res.send('ok');
  });
  const server = app.listen(0, '127.0.0.1', () => {
    http.get(`http://127.0.0.1:${server.address().port}/orders/7`, (res) => {
      res.resume();
      res.on('end', () => {
        server.close();
        server.closeAllConnections();
      });
    });
  });
};
