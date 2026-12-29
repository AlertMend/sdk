'use strict';
// Extends @opentelemetry/instrumentation-openai:
// - version 7 of OpenAI's library is covered as well;
// - an answer is read when the app reads it, so .parse(), .asResponse() and .withResponse() work as usual;
// - a streamed call that is refused, breaks off or is not read to its end is recorded too;
// - the instructions of a Responses call are left out like all other texts, unless texts are asked for;
// - cached tokens and the time to the first part of a streamed answer are recorded.
// It relies on internals of that package, so its version is pinned; test/openai.test.js guards an update.

const { performance } = require('perf_hooks');
const { context, SpanStatusCode } = require('@opentelemetry/api');
const original = require('@opentelemetry/instrumentation-openai');

const failed = (span, { code, message } = {}) => {
  span.setStatus({ code: SpanStatusCode.ERROR, message });
  if (code) span.setAttribute('error.type', code);
};

/** The part of the question the provider still had from an earlier call, and the part it keeps for the next ones. */
const cacheUse = (usage) => {
  const details = usage?.prompt_tokens_details ?? usage?.input_tokens_details;
  return {
    'gen_ai.usage.cache_read.input_tokens': details?.cached_tokens,
    'gen_ai.usage.cache_creation.input_tokens': details?.cache_write_tokens,
  };
};

/** Whether this part of a streamed answer has something of the answer: text, thoughts or a tool to call. */
const hasWords = ({ type, choices }) =>
  type
    ? type.endsWith('.delta')
    : Boolean(
        choices?.some(({ delta }) =>
          Object.entries(delta || {}).some(([name, value]) => name !== 'role' && value?.length),
        ),
      );

class OpenAIInstrumentation extends original.OpenAIInstrumentation {
  init() {
    const definitions = super.init();
    definitions[0].supportedVersions = ['>=4.19.0 <8'];
    return definitions;
  }

  _getPatchedChatCompletionsCreate() {
    return this._record(
      '_startChatCompletionsSpan',
      '_onChatCompletionsCreateResult',
      '_onChatCompletionsStreamIterator',
    );
  }

  _getPatchedResponsesCreate() {
    return this._record('_startResponsesSpan', '_onResponsesCreateResult', '_onResponsesStreamIterator');
  }

  _getPatchedEmbeddingsCreate() {
    return this._record('_startEmbeddingsSpan', '_onEmbeddingsCreateResult');
  }

  _record(start, onResult, onStream) {
    const self = this;
    return (original) =>
      function create(...args) {
        if (!self.isEnabled()) return original.apply(this, args);
        const [params] = args;
        const config = self.getConfig();
        const startNow = performance.now();
        let call;
        try {
          const url = this?._client?.baseURL;
          call = onStream ? self[start](params, config, url) : self[start](params, url);
        } catch (_e) {
          return original.apply(this, args);
        }
        const { span, ctx, commonAttrs } = call;
        const close = self._createAPIPromiseRejectionHandler(startNow, span, commonAttrs);
        const onError = (e) => {
          if (span.isRecording()) close(e);
        };
        const answer = context.with(ctx, () => original.apply(this, args));
        if (typeof answer?.parseResponse !== 'function') {
          span.end();
          return answer;
        } // not OpenAI's own promise
        const onAnswer = (result) => {
          if (!onStream || !params?.stream) {
            span.setAttributes(cacheUse(result?.usage));
            return self[onResult](span, startNow, commonAttrs, result, config, ctx);
          }
          // OpenAI 7 gives chat streams a reader of their own, which tidies the parts. Others use
          // `iterator`, also for tee(). It is set on both, or OpenAI 7 takes a shortcut past it.
          const own = Object.hasOwn(result, Symbol.asyncIterator);
          const read = (own ? result[Symbol.asyncIterator] : result.iterator).bind(result);
          const reader = () =>
            self._untilClosed(
              self[onStream](self._watched(read(), span, startNow), span, startNow, config, commonAttrs, ctx),
              span,
              onError,
            );
          if (!own) result.iterator = reader;
          result[Symbol.asyncIterator] = reader;
          return undefined;
        };
        let recorded = false;
        const record = (result) => {
          if (!recorded) {
            recorded = true;
            try {
              onAnswer(result);
            } catch (_e) {
              span.end();
            } // never the app's problem
          }
          return result;
        };

        let parsed = false;
        const watch = (promise) => {
          const { parseResponse, asResponse, _thenUnwrap: thenUnwrap } = promise;
          // Where the library turns the answer into what the app gets.
          promise.parseResponse = async (...given) => {
            parsed = true;
            try {
              return record(await parseResponse.apply(promise, given));
            } catch (e) {
              onError(e);
              throw e;
            }
          };
          // The app reads the raw answer itself, so its tokens are not known.
          promise.asResponse = () => {
            const response = asResponse.call(promise);
            response.then(
              () => {
                if (!parsed) span.end();
              },
              () => {},
            );
            return response;
          };
          // How .parse() and the like make their own promise. In OpenAI 7 it goes past the first two.
          promise._thenUnwrap = (change) =>
            watch(thenUnwrap.call(promise, (result, props) => change(record(result), props)));
          return promise;
        };
        answer.responsePromise.catch(onError); // refused, or not reached
        return watch(answer);
      };
  }

  _startResponsesSpan(params, config, ...rest) {
    return super._startResponsesSpan(
      config.captureMessageContent ? params : { ...params, instructions: undefined },
      config,
      ...rest,
    );
  }

  async *_untilClosed(parts, span, onError) {
    try {
      yield* parts;
    } catch (e) {
      onError(e);
      throw e;
    } finally {
      if (span.isRecording()) span.end(); // the app stopped reading
    }
  }

  _onResponsesCreateResult(span, startNow, commonAttrs, result, ...rest) {
    if (result.error) failed(span, result.error);
    super._onResponsesCreateResult(span, startNow, commonAttrs, result, ...rest);
  }

  /** What the original does not look at: the first word, cached tokens, and any end but `response.completed`. */
  async *_watched(parts, span, startNow) {
    let waiting = true;
    for await (const event of { [Symbol.asyncIterator]: () => parts }) {
      if (waiting && hasWords(event)) {
        waiting = false;
        span.setAttribute('gen_ai.response.time_to_first_chunk', (performance.now() - startNow) / 1000);
      }
      const used = event.usage ?? event.response?.usage;
      if (used) span.setAttributes(cacheUse(used));
      if (event.type === 'error') failed(span, event);
      if (event.type === 'response.failed' || event.type === 'response.incomplete') {
        const { error, usage } = event.response;
        if (error) failed(span, error);
        if (usage)
          span.setAttributes({
            'gen_ai.usage.input_tokens': usage.input_tokens,
            'gen_ai.usage.output_tokens': usage.output_tokens,
          });
      }
      yield event;
    }
  }
}

module.exports = { OpenAIInstrumentation };
