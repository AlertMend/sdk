// Used by `node --import @alertmend/node app.js`, for CommonJS and ES module apps alike, and by
// `import '@alertmend/node'`.
import * as nodeModule from 'node:module';

const require = nodeModule.createRequire(import.meta.url);
const sdk = require('./index.js');

// ES modules are loaded past require(), so libraries in them are only seen through this hook.
if (sdk.started && typeof nodeModule.register === 'function') {
  try {
    nodeModule.register('@opentelemetry/instrumentation/hook.mjs', import.meta.url);
  } catch (_e) {
    /* requests are still recorded, without route names */
  }
}

export const started = sdk.started;
export const flush = sdk.flush;
export const setAttributes = sdk.setAttributes;
export const captureError = sdk.captureError;
