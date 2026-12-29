'use strict';
// Sets up OpenTelemetry from the settings. Only loaded once the settings are fine.

const os = require('os');
const { trace, context, diag, DiagConsoleLogger, DiagLogLevel, SpanStatusCode } = require('@opentelemetry/api');
const { logs, SeverityNumber } = require('@opentelemetry/api-logs');
const { registerInstrumentations } = require('@opentelemetry/instrumentation');
const { defaultResource, resourceFromAttributes, detectResources, envDetector } = require('@opentelemetry/resources');
const { NodeTracerProvider, BatchSpanProcessor } = require('@opentelemetry/sdk-trace-node');
const { LoggerProvider, BatchLogRecordProcessor } = require('@opentelemetry/sdk-logs');
const { OTLPTraceExporter } = require('@opentelemetry/exporter-trace-otlp-proto');
const { OTLPLogExporter } = require('@opentelemetry/exporter-logs-otlp-proto');
const { ProtobufTraceSerializer, ProtobufLogsSerializer } = require('@opentelemetry/otlp-transformer');

const { instrumentations } = require('./instrumentations');
const { captureConsole, errorAttributes } = require('./console-logs');
const { watchCrashes } = require('./crash');
const { flushOnExit } = require('./exit');
const { trackRequests, requestSpan } = require('./request-span');
const { withoutRoutineConnects } = require('./connect-steps');
const pkg = require('../package.json');

function resourceAttributes(s) {
  return {
    'service.name': s.service,
    'service.version': s.version || undefined,
    'deployment.environment': s.environment,
    'alertmend.app': s.service,
    'host.name': os.hostname(),
    'process.pid': process.pid,
    'process.runtime.name': 'nodejs',
    'process.runtime.version': process.versions.node,
    'telemetry.distro.name': pkg.name,
    'telemetry.distro.version': pkg.version,
  };
}

const SAY_EVERY_MS = 5 * 60 * 1000;

/**
 * Says why data does not arrive, at most once every five minutes, and says when it arrives
 * again. A wrong key or address is otherwise silent, and a blip at start-up must not hide a
 * later problem.
 */
function reportFailures(exporter, what, url, warn, now = Date.now) {
  const send = exporter.export.bind(exporter);
  let saidAt = -Infinity;
  let failing = false;
  exporter.export = (items, done) =>
    send(items, (result) => {
      try {
        if (result && result.code !== 0) {
          failing = true;
          if (now() - saidAt >= SAY_EVERY_MS) {
            saidAt = now();
            const { code, message } = result.error || {};
            const why =
              code === 401 || code === 403
                ? `AlertMend did not accept the key (${code}). Check ALERTMEND_KEY.`
                : `${message || 'no answer'}${code ? ` (${code})` : ''}. Check that ${url} can be reached.`;
            warn(`Could not send ${what}: ${why}`);
          }
        } else if (failing) {
          failing = false;
          saidAt = -Infinity;
          warn(`Sending ${what} again.`);
        }
      } catch (_e) {
        /* saying it must never stop the export */
      }
      done(result);
    });
  return exporter;
}

function start(s, warn) {
  if (s.debug) diag.setLogger(new DiagConsoleLogger(), DiagLogLevel.INFO);
  const attributes = resourceAttributes(s);
  // OTEL_RESOURCE_ATTRIBUTES still adds to these; what is set here wins.
  const resource = defaultResource()
    .merge(detectResources({ detectors: [envDetector] }))
    .merge(resourceFromAttributes(attributes));
  const target = (signal) => ({ url: `${s.url}/v1/${signal}`, headers: s.headers, compression: 'gzip' });
  const providers = [];
  const queues = [];

  if (s.logs) {
    const processor = new BatchLogRecordProcessor({
      exporter: reportFailures(new OTLPLogExporter(target('logs')), 'logs', s.url, warn),
      scheduledDelayMillis: 1000,
    });
    const provider = new LoggerProvider({ resource, processors: [processor] });
    logs.setGlobalLoggerProvider(provider);
    providers.push(provider);
    queues.push({
      url: target('logs').url,
      processor,
      field: '_finishedLogRecords',
      serialize: ProtobufLogsSerializer.serializeRequest,
    });
  }
  if (s.traces) {
    // OpenTelemetry's own limits (2048 waiting, 512 at a time) drop traces from about 1500
    // requests a second in one process.
    const processor = new BatchSpanProcessor(
      reportFailures(new OTLPTraceExporter(target('traces')), 'traces', s.url, warn),
      { maxQueueSize: 16384, maxExportBatchSize: 2048 },
    );
    const provider = new NodeTracerProvider({
      resource,
      spanProcessors: [trackRequests, withoutRoutineConnects(processor)],
    });
    provider.register();
    providers.push(provider);
    queues.push({
      url: target('traces').url,
      processor,
      field: '_finishedSpans',
      serialize: ProtobufTraceSerializer.serializeRequest,
    });
  }

  // For logs only, the logging libraries are all that needs watching.
  registerInstrumentations({ instrumentations: instrumentations(s.traces, s.debug ? warn : () => {}) });

  const logger = s.logs ? logs.getLogger(pkg.name, pkg.version) : null;
  if (logger && s.consoleLogs) captureConsole(logger);
  watchCrashes({ headers: s.headers, logger, queues });

  const flush = () => Promise.all(providers.map((p) => p.forceFlush().catch(() => {}))).then(() => {});
  flushOnExit(flush);

  return {
    flush,
    setAttributes(values) {
      const span = requestSpan(trace.getSpan(context.active()));
      if (span) span.setAttributes(values || {});
    },
    captureError(err, values) {
      const e = err instanceof Error ? err : new Error(String(err));
      const span = trace.getSpan(context.active());
      if (span) {
        if (values) span.setAttributes(values);
        span.recordException(e);
        span.setStatus({ code: SpanStatusCode.ERROR, message: e.message });
      }
      if (logger) {
        logger.emit({
          severityNumber: SeverityNumber.ERROR,
          severityText: 'ERROR',
          body: `${e.name}: ${e.message}`,
          attributes: { 'log.source': 'captureError', ...values, ...errorAttributes(e) },
        });
      }
    },
  };
}

module.exports = { start, reportFailures };
