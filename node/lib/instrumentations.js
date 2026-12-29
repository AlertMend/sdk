'use strict';
// The libraries that are recorded. Listed one by one instead of depending on
// @opentelemetry/auto-instrumentations-node, to keep the install small and to leave out file reads, DNS
// lookups and sockets: many spans that say little about a request.

const LOGGERS = {
  winston: 'WinstonInstrumentation',
  pino: 'PinoInstrumentation',
  bunyan: 'BunyanInstrumentation',
};
const LIBRARIES = {
  // servers and calls
  http: 'HttpInstrumentation',
  undici: 'UndiciInstrumentation',
  grpc: 'GrpcInstrumentation',
  express: 'ExpressInstrumentation',
  router: 'RouterInstrumentation',
  connect: 'ConnectInstrumentation',
  koa: 'KoaInstrumentation',
  hapi: 'HapiInstrumentation',
  restify: 'RestifyInstrumentation',
  'nestjs-core': 'NestInstrumentation',
  graphql: 'GraphQLInstrumentation',
  'socket.io': 'SocketIoInstrumentation',
  // databases and caches
  pg: 'PgInstrumentation',
  mysql: 'MySQLInstrumentation',
  mysql2: 'MySQL2Instrumentation',
  mongodb: 'MongoDBInstrumentation',
  mongoose: 'MongooseInstrumentation',
  redis: 'RedisInstrumentation',
  ioredis: 'IORedisInstrumentation',
  knex: 'KnexInstrumentation',
  tedious: 'TediousInstrumentation',
  oracledb: 'OracleInstrumentation',
  'cassandra-driver': 'CassandraDriverInstrumentation',
  memcached: 'MemcachedInstrumentation',
  // queues and services
  kafkajs: 'KafkaJsInstrumentation',
  amqplib: 'AmqplibInstrumentation',
  'aws-sdk': 'AwsInstrumentation',
  openai: 'OpenAIInstrumentation',
};

/** Extended here; see the file. */
const OWN = { openai: './openai' };

const OPTIONS = {
  // Express runs these two on every request itself; a span for each doubles the data.
  express: { ignoreLayers: ['middleware - query', 'middleware - expressInit'] },
};

/** One that cannot load is left out; the others still work. */
function instrumentations(traces, onError) {
  const out = [];
  for (const [name, cls] of Object.entries(traces ? { ...LIBRARIES, ...LOGGERS } : LOGGERS)) {
    try {
      out.push(new (require(OWN[name] || `@opentelemetry/instrumentation-${name}`)[cls])(OPTIONS[name]));
    } catch (e) {
      onError(`${name} is not recorded: ${e.message}`);
    }
  }
  return out;
}

module.exports = { instrumentations, LIBRARIES, LOGGERS };
