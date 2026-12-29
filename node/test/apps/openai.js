'use strict';
// OPENAI_LIB tries another version, given as the folder it is in.
require('./openai-calls')(require(process.env.OPENAI_LIB || 'openai').OpenAI);
