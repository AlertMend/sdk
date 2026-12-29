'use strict';
// Reads the ALERTMEND_* settings, and OpenTelemetry's own OTEL_* ones where those are not set, so
// the settings AlertMend's "Connect an app" shows work as they are. No OpenTelemetry code here, so
// it can run (and say what is wrong) on a Node version or a setup the rest cannot load in.

const fs = require('fs');
const path = require('path');

const SEND = { both: ['traces', 'logs'], traces: ['traces'], logs: ['logs'] };

function clean(v) {
  return v === undefined || v === null ? '' : String(v).trim();
}

function isOff(v) {
  return /^(false|0|off|no)$/i.test(clean(v));
}

function isOn(v) {
  return /^(true|1|on|yes)$/i.test(clean(v));
}

/** http(s) base address without a trailing slash or a /v1/traces style path; '' when unusable. */
function baseUrl(v) {
  const raw = clean(v);
  if (!raw) return '';
  try {
    const u = new URL(raw);
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return '';
    const p = u.pathname.replace(/\/+$/, '').replace(/\/v1\/(traces|logs|metrics)$/, '');
    return u.origin + p;
  } catch (_e) {
    return '';
  }
}

/** OpenTelemetry's list form: `a=1,b=2`, values possibly percent-encoded. */
function parseList(v) {
  const out = {};
  for (const part of clean(v).split(',')) {
    const i = part.indexOf('=');
    if (i < 1) continue;
    const value = part.slice(i + 1).trim();
    try {
      out[part.slice(0, i).trim()] = decodeURIComponent(value);
    } catch (_e) {
      out[part.slice(0, i).trim()] = value;
    }
  }
  return out;
}

/** Name and version from the app's own package.json: the one nearest to its entry file. */
function appPackage(start) {
  let dir = start;
  for (let i = 0; dir && i < 12; i += 1) {
    try {
      const p = JSON.parse(fs.readFileSync(path.join(dir, 'package.json'), 'utf8'));
      if (p && (p.name || p.version)) return { name: clean(p.name), version: clean(p.version) };
    } catch (_e) {
      /* keep looking further up */
    }
    const up = path.dirname(dir);
    if (up === dir) break;
    dir = up;
  }
  return { name: '', version: '' };
}

/** Loopback only: a key sent over plain http to any other host can be read on the way. */
function isLocal(url) {
  try {
    const host = new URL(url).hostname.replace(/^\[|\]$/g, '').toLowerCase();
    return host === 'localhost' || host.endsWith('.localhost') || host === '::1' || /^127\.\d+\.\d+\.\d+$/.test(host);
  } catch (_e) {
    return false;
  }
}

function nodeSupported(version) {
  const [major, minor] = String(version || '')
    .split('.')
    .map(Number);
  if (major === 18) return minor >= 19;
  if (major === 20) return minor >= 6;
  return major > 20;
}

/**
 * { ok: true, ...settings } or { ok: false, reason }. An empty reason means it was turned off on
 * purpose, which needs no message.
 */
function readSettings(env, opts) {
  const o = opts || {};
  if (isOff(env.ALERTMEND_ENABLED)) return { ok: false, reason: '' };

  const nodeVersion = o.nodeVersion || process.versions.node;
  if (!nodeSupported(nodeVersion)) {
    return { ok: false, reason: `Node ${nodeVersion} is not supported. Use Node 18.19, 20.6 or later.` };
  }

  // Through AlertMend's agent (or an OpenTelemetry collector) next to the app, which holds the
  // key itself; otherwise straight to AlertMend with a key.
  const viaAgent = Boolean(clean(env.ALERTMEND_AGENT_URL));
  const name = viaAgent
    ? 'ALERTMEND_AGENT_URL'
    : clean(env.ALERTMEND_URL) || !clean(env.OTEL_EXPORTER_OTLP_ENDPOINT)
      ? 'ALERTMEND_URL'
      : 'OTEL_EXPORTER_OTLP_ENDPOINT';
  const url = baseUrl(env[name]);
  if (!url) {
    return {
      ok: false,
      reason: clean(env[name]) ? `${name} is not a valid http or https address.` : 'ALERTMEND_URL is not set.',
    };
  }
  const key = clean(env.ALERTMEND_KEY).replace(/^Bearer\s+/i, '');
  if (/\s/.test(key)) return { ok: false, reason: 'ALERTMEND_KEY has a space or line break in it.' };
  const headers = viaAgent ? {} : parseList(env.OTEL_EXPORTER_OTLP_HEADERS);
  if (key) {
    for (const h of Object.keys(headers)) if (h.toLowerCase() === 'authorization') delete headers[h];
    headers.Authorization = `Bearer ${key}`;
  }
  // An OTEL_* address may well be a collector that needs no key; AlertMend's own always does.
  const hasKey = Object.keys(headers).some((h) => h.toLowerCase() === 'authorization');
  if (name === 'ALERTMEND_URL' && !hasKey) {
    return { ok: false, reason: 'ALERTMEND_KEY is not set.' };
  }
  if (hasKey && url.startsWith('http:') && !isLocal(url) && !isOn(env.ALERTMEND_ALLOW_INSECURE)) {
    return {
      ok: false,
      reason:
        `${name} uses http, which would send the key unencrypted. ` +
        'Use https, or set ALERTMEND_ALLOW_INSECURE=true if this network is trusted.',
    };
  }

  // The agent already collects what the app prints, so logs sent from here as well would be
  // stored twice.
  const wanted = clean(env.ALERTMEND_SEND).toLowerCase();
  let send = wanted ? SEND[wanted] : viaAgent ? SEND.traces : SEND.both;
  if (!send) return { ok: false, reason: 'ALERTMEND_SEND must be both, traces or logs.' };
  if (!wanted) {
    const none = (v) => clean(v).toLowerCase() === 'none';
    send = send.filter((x) => !none(x === 'traces' ? env.OTEL_TRACES_EXPORTER : env.OTEL_LOGS_EXPORTER));
    if (!send.length)
      return {
        ok: false,
        reason: 'OTEL_TRACES_EXPORTER and OTEL_LOGS_EXPORTER are both none, so there is nothing to send.',
      };
  }

  const resource = parseList(env.OTEL_RESOURCE_ATTRIBUTES);
  const pkg = appPackage(o.appDir || process.cwd());
  return {
    ok: true,
    url,
    headers,
    traces: send.includes('traces'),
    logs: send.includes('logs'),
    consoleLogs: !isOff(env.ALERTMEND_CONSOLE_LOGS),
    service:
      clean(env.ALERTMEND_SERVICE) ||
      clean(env.OTEL_SERVICE_NAME) ||
      resource['service.name'] ||
      pkg.name ||
      'node-app',
    version: clean(env.ALERTMEND_VERSION) || resource['service.version'] || pkg.version,
    environment:
      clean(env.ALERTMEND_ENV) ||
      resource['deployment.environment'] ||
      resource['deployment.environment.name'] ||
      clean(env.NODE_ENV) ||
      'production',
    debug: Boolean(clean(env.ALERTMEND_DEBUG)) && !isOff(env.ALERTMEND_DEBUG),
  };
}

module.exports = { readSettings, baseUrl, appPackage, nodeSupported, isLocal };
