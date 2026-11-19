/*
 * CartoVox optional local diagnostics.
 *
 * Nothing is recorded until the author opts in.  Events stay in this browser
 * profile, are aggressively allowlisted, and can leave it only through the
 * explicit support-bundle download control in App settings.
 */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasDiagnostics = api;
  if (root && root.document) root.atlasDiagnostics = api.install(root);
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const SCHEMA_VERSION = 1;
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const ENABLED_KEY = 'cartovox.localDiagnosticsEnabled.v1';
  const JOURNAL_KEY = 'cartovox.localDiagnostics.v1';
  const MAX_EVENTS = 500;
  const MAX_BYTES = 256 * 1024;
  const RETENTION_DAYS = 14;
  const RETENTION_MS = RETENTION_DAYS * 24 * 60 * 60 * 1000;
  const EVENT_TYPES = Object.freeze([
    'time_to_first_preview',
    'feature_use',
    'api_failure',
    'job_status',
    'ui_error',
  ]);
  const JOB_STATUSES = Object.freeze(['completed', 'cancelled', 'failed']);
  const SAFE_STAGES = Object.freeze([
    'setup', 'geology', 'terrain', 'climate', 'water', 'life',
    'civilization', 'atlas', 'render', 'export', 'save', 'unknown',
  ]);

  function storageFor(context) {
    try { return context && context.localStorage; }
    catch (_error) { return null; }
  }

  function byteLength(value) {
    try { return new TextEncoder().encode(value).length; }
    catch (_error) { return value.length * 2; }
  }

  function safeToken(value, fallback = 'unknown', maxLength = 80) {
    const token = String(value == null ? '' : value).trim().toLowerCase();
    return /^[a-z0-9][a-z0-9._:-]*$/.test(token) && token.length <= maxLength
      ? token : fallback;
  }

  function safeInteger(value, minimum, maximum, fallback = 0) {
    const number = Math.round(Number(value));
    return Number.isFinite(number)
      ? Math.max(minimum, Math.min(maximum, number)) : fallback;
  }

  function safeStage(value) {
    const text = String(value || '').toLowerCase();
    const rules = [
      ['geology', /tectonic|geolog|plate|crust|volcan/],
      ['terrain', /terrain|relief|elevat|erosion|glacial/],
      ['climate', /climate|temperature|rain|precip|wind|season|ocean|tide/],
      ['water', /hydrolog|river|lake|aquifer|drainage|water/],
      ['life', /biome|soil|resource|domestication|crop/],
      ['civilization', /civil|settlement|realm|name|lore|campaign/],
      ['atlas', /atlas|plate|label/],
      ['render', /render|drawing|map|style|projection/],
      ['export', /export|archive|bundle|zip/],
      ['save', /save|commit|revision|checkpoint|manifest|index/],
      ['setup', /start|prepar|queue|setup|config/],
    ];
    const found = rules.find(([_name, pattern]) => pattern.test(text));
    return found ? found[0] : 'unknown';
  }

  function normaliseApiRoute(input, baseUrl) {
    try {
      const url = new URL(String(input && input.url || input),
        baseUrl || 'http://atlas.local/');
      const base = new URL(baseUrl || 'http://atlas.local/');
      if (url.origin !== base.origin || !url.pathname.startsWith('/api/')) {
        return null;
      }
      const parts = url.pathname.split('/').filter(Boolean);
      for (let index = 0; index < parts.length; index += 1) {
        if (parts[index] === 'worlds' && parts[index + 1]) {
          parts[index + 1] = '{world_id}';
        }
        if (parts[index] === 'geologic-history' && parts[index + 1]
            && !['initial-continent', 'initial-plates'].includes(parts[index + 1])) {
          parts[index + 1] = '{history_id}';
        }
        if (parts[index] === 'trash' && parts[index + 1]) {
          parts[index + 1] = '{entry_id}';
        }
        if (['file', 'styles', 'revisions'].includes(parts[index])
            && parts[index + 1]) {
          parts.splice(index + 1, parts.length - index - 1, '{path}');
        }
      }
      // Query values can carry coordinates, search prose, names, or tokens.
      // The route shape is sufficient to diagnose a failed action, so the
      // entire query is omitted rather than attempting a partial redaction.
      return `/${parts.join('/')}`;
    } catch (_error) {
      return null;
    }
  }

  function controlIdentity(control) {
    if (!control || typeof control.getAttribute !== 'function') return null;
    const id = safeToken(control.id, '');
    if (id) return `id:${id}`;
    const stableData = [
      'workspace', 'tab', 'settingsSection', 'settingsLayout',
      'themeAction', 'updateAction', 'desktopOpen', 'action',
    ];
    for (let index = 0; index < stableData.length; index += 1) {
      const key = stableData[index];
      const value = safeToken(control.dataset && control.dataset[key], '');
      if (value) return `data:${key}:${value}`;
    }
    const name = safeToken(control.getAttribute('name'), '');
    return name ? `name:${name}` : null;
  }

  function cleanEvent(type, data, at) {
    if (!EVENT_TYPES.includes(type)) return null;
    const source = data && typeof data === 'object' ? data : {};
    const event = {
      schema_version: SCHEMA_VERSION,
      type,
      at: new Date(at).toISOString(),
      data: {},
    };
    if (type === 'time_to_first_preview') {
      event.data.duration_ms = safeInteger(
        source.duration_ms, 0, 24 * 60 * 60 * 1000);
    } else if (type === 'feature_use') {
      const control = safeToken(source.control, '', 120);
      if (!control) return null;
      event.data.control = control;
    } else if (type === 'api_failure') {
      const route = normaliseApiRoute(source.route, source.base_url);
      if (!route) return null;
      event.data.method = safeToken(source.method, 'get', 8).toUpperCase();
      event.data.route = route;
      event.data.status = safeInteger(source.status, 0, 599);
      event.data.stage = safeStage(source.stage);
    } else if (type === 'job_status') {
      const status = safeToken(source.status);
      if (!JOB_STATUSES.includes(status)) return null;
      event.data.status = status;
      event.data.stage = safeStage(source.stage);
    } else if (type === 'ui_error') {
      event.data.kind = safeToken(source.kind, 'error', 32);
      event.data.name = safeToken(source.name, 'error', 48);
      const file = String(source.source || '').split(/[\\/]/).pop() || '';
      event.data.source = /^[a-z0-9._-]+\.js$/i.test(file) ? file : 'unknown';
      event.data.line = safeInteger(source.line, 0, 1000000);
      event.data.column = safeInteger(source.column, 0, 1000000);
    }
    return event;
  }

  function pruneEvents(events, now) {
    const earliest = now - RETENTION_MS;
    const safe = (Array.isArray(events) ? events : []).map(event => {
      const at = Date.parse(event && event.at);
      if (!EVENT_TYPES.includes(event && event.type)
          || !Number.isFinite(at) || at < earliest || at > now + 60000) {
        return null;
      }
      // Re-apply the allowlist on read. A record from a development build or
      // an edited browser profile cannot smuggle raw fields into an export.
      return cleanEvent(event.type, event.data, at);
    }).filter(Boolean).slice(-MAX_EVENTS);
    while (safe.length && byteLength(JSON.stringify({
      schema_version: SCHEMA_VERSION, events: safe,
    })) > MAX_BYTES) safe.shift();
    return safe;
  }

  function readEnabled(storage) {
    try { return Boolean(storage && storage.getItem(ENABLED_KEY) === 'true'); }
    catch (_error) { return false; }
  }

  function readEvents(storage, now = Date.now()) {
    try {
      const saved = JSON.parse(storage && storage.getItem(JOURNAL_KEY) || '{}');
      return pruneEvents(saved.events, now);
    } catch (_error) { return []; }
  }

  function createController(storage, clock) {
    const now = typeof clock === 'function' ? clock : () => Date.now();
    let enabled = readEnabled(storage);
    let events = readEvents(storage, now());

    // Retention applies while collection is off too. Opening CartoVox prunes an
    // existing journal instead of waiting for another event to be recorded.
    try {
      if (storage && storage.getItem(JOURNAL_KEY)) {
        if (events.length) {
          storage.setItem(JOURNAL_KEY, JSON.stringify({
            schema_version: SCHEMA_VERSION, events,
          }));
        } else {
          storage.removeItem(JOURNAL_KEY);
        }
      }
    } catch (_error) { /* private mode keeps the in-memory safe copy */ }

    function persist() {
      events = pruneEvents(events, now());
      try {
        if (storage) storage.setItem(JOURNAL_KEY, JSON.stringify({
          schema_version: SCHEMA_VERSION, events,
        }));
      } catch (_error) { /* diagnostics can never stop CartoVox */ }
    }

    const controller = {
      isEnabled() { return enabled; },
      setEnabled(value) {
        enabled = value === true;
        try {
          if (storage) storage.setItem(ENABLED_KEY, String(enabled));
        } catch (_error) { /* the session still follows the explicit choice */ }
        return enabled;
      },
      reload() {
        enabled = readEnabled(storage);
        events = readEvents(storage, now());
        return controller.summary();
      },
      record(type, data) {
        if (!enabled) return false;
        const event = cleanEvent(type, data, now());
        if (!event) return false;
        events.push(event);
        persist();
        return true;
      },
      clear() {
        events = [];
        try { if (storage) storage.removeItem(JOURNAL_KEY); }
        catch (_error) { /* an in-memory clear still honours the click */ }
        return controller.summary();
      },
      events() { return events.map(event => JSON.parse(JSON.stringify(event))); },
      summary() {
        events = pruneEvents(events, now());
        return {
          enabled, count: events.length,
          max_events: MAX_EVENTS, max_bytes: MAX_BYTES,
          retention_days: RETENTION_DAYS,
          location: `Browser storage key ${JOURNAL_KEY}`,
        };
      },
      supportBundle() {
        return {
          schema_version: SCHEMA_VERSION,
          product: 'CartoVox local diagnostics',
          generated_at: new Date(now()).toISOString(),
          privacy: {
            local_only: true,
            automatic_upload: false,
            world_content_included: false,
            world_identifiers_included: false,
            paths_included: false,
            request_or_response_bodies_included: false,
          },
          retention: {
            days: RETENTION_DAYS,
            max_events: MAX_EVENTS,
            max_bytes: MAX_BYTES,
          },
          summary: controller.summary(),
          events: controller.events(),
        };
      },
    };
    return controller;
  }

  function install(context) {
    const doc = context.document;
    const controller = createController(storageFor(context));
    const started = typeof context.performance?.now === 'function'
      ? context.performance.now() : Date.now();
    let firstPreviewRecorded = false;
    const seenJobs = new Set();

    function renderSurface(message) {
      const summary = controller.summary();
      doc.querySelectorAll('input[name="local-diagnostics"]').forEach(input => {
        input.checked = input.value === (summary.enabled ? 'on' : 'off');
      });
      const output = doc.getElementById('settings-diagnostics-summary');
      if (output) {
        output.textContent = summary.enabled
          ? t('On · {count} of {max} retained events · {days}-day limit', {
            count: summary.count, max: summary.max_events, days: summary.retention_days })
          : t('Off · {count} retained events', { count: summary.count });
      }
      const feedback = doc.getElementById('settings-diagnostics-feedback');
      if (feedback && message !== undefined) feedback.textContent = message;
      const exportButton = doc.querySelector('[data-diagnostics-action="export"]');
      const deleteButton = doc.querySelector('[data-diagnostics-action="delete"]');
      if (exportButton) exportButton.disabled = summary.count === 0;
      if (deleteButton) deleteButton.disabled = summary.count === 0;
    }

    function observeJob(row, fallbackIndex) {
      if (!row || typeof row !== 'object') return;
      const status = safeToken(row.status);
      if (!JOB_STATUSES.includes(status)) return;
      const volatileId = String(row.world_id || row.id || fallbackIndex || 'job');
      const key = `${volatileId}:${status}`;
      if (seenJobs.has(key)) return;
      seenJobs.add(key);
      controller.record('job_status', { status, stage: row.current_step });
    }

    function observeJobPayload(data) {
      if (!controller.isEnabled() || !data || typeof data !== 'object') return;
      observeJob(data, 0);
      (data.running || []).forEach(observeJob);
      (data.finished || []).forEach(observeJob);
    }

    if (typeof context.fetch === 'function') {
      const originalFetch = context.fetch.bind(context);
      context.fetch = (input, init = {}) => {
        const method = String(
          init.method || (typeof input !== 'string' && input.method) || 'GET',
        ).toUpperCase();
        const route = normaliseApiRoute(input, context.location?.href);
        return originalFetch(input, init).then(response => {
          if (!controller.isEnabled() || !route) return response;
          if (!response.ok) {
            controller.record('api_failure', {
              method, route, status: response.status,
              stage: route,
              base_url: context.location?.href,
            });
          }
          const path = route.split('?', 1)[0];
          if (!firstPreviewRecorded && response.ok && method === 'POST'
              && path === '/api/preview') {
            const end = typeof context.performance?.now === 'function'
              ? context.performance.now() : Date.now();
            controller.record('time_to_first_preview', {
              duration_ms: Math.max(0, end - started),
            });
            firstPreviewRecorded = true;
          }
          if (response.ok && (
              path === '/api/generate/status'
              || path === '/api/generate/active')) {
            try {
              response.clone().json().then(observeJobPayload, () => {});
            } catch (_error) { /* observing must never consume the response */ }
          }
          renderSurface();
          return response;
        }, error => {
          if (controller.isEnabled() && route) {
            controller.record('api_failure', {
              method, route, status: 0, stage: 'network',
              base_url: context.location?.href,
            });
            renderSurface();
          }
          throw error;
        });
      };
    }

    doc.addEventListener('click', event => {
      if (!controller.isEnabled()) return;
      const control = event.target?.closest?.(
        'button, a[href], input[type="button"], input[type="submit"]');
      const identity = controlIdentity(control);
      if (identity) {
        controller.record('feature_use', { control: identity });
        renderSurface();
      }
    }, true);

    context.addEventListener?.('error', event => {
      controller.record('ui_error', {
        kind: 'error', name: event.error?.name || 'error',
        source: event.filename, line: event.lineno, column: event.colno,
      });
      renderSurface();
    });
    context.addEventListener?.('unhandledrejection', event => {
      controller.record('ui_error', {
        kind: 'unhandledrejection', name: event.reason?.name || typeof event.reason,
      });
      renderSurface();
    });

    doc.addEventListener('change', event => {
      if (event.target?.name !== 'local-diagnostics') return;
      const enabled = controller.setEnabled(event.target.value === 'on');
      renderSurface(enabled
        ? t('Local diagnostics enabled. Nothing will be uploaded automatically.')
        : t('Local diagnostics off. Existing events remain until you delete them.'));
    });

    doc.addEventListener('click', event => {
      const action = event.target?.closest?.('[data-diagnostics-action]')
        ?.dataset.diagnosticsAction;
      if (action === 'delete') {
        controller.clear();
        renderSurface(t('Recorded local diagnostics deleted.'));
      } else if (action === 'export') {
        const payload = JSON.stringify(controller.supportBundle(), null, 2);
        try {
          const blob = new context.Blob([payload], { type: 'application/json' });
          const url = context.URL.createObjectURL(blob);
          const link = doc.createElement('a');
          link.href = url;
          link.download = `atlas-local-diagnostics-${
            new Date().toISOString().slice(0, 10)}.json`;
          link.click();
          context.URL.revokeObjectURL(url);
          renderSurface(t('Local diagnostics support bundle exported. Inspect it before sharing.'));
        } catch (_error) {
          renderSurface(t('Could not start the local diagnostics download.'));
        }
      }
    });

    context.addEventListener?.('atlas:preferences-changed', () => {
      const enabled = controller.isEnabled();
      controller.reload();
      renderSurface(controller.isEnabled() === enabled ? undefined : '');
    });
    // The Settings markup mounts on first open, after this install has run.
    context.addEventListener?.('atlas:settings-mounted', () => renderSurface());
    renderSurface();
    return Object.assign(controller, { renderSurface });
  }

  return {
    SCHEMA_VERSION,
    ENABLED_KEY,
    JOURNAL_KEY,
    MAX_EVENTS,
    MAX_BYTES,
    RETENTION_DAYS,
    EVENT_TYPES,
    JOB_STATUSES,
    SAFE_STAGES,
    safeStage,
    normaliseApiRoute,
    controlIdentity,
    cleanEvent,
    pruneEvents,
    readEnabled,
    readEvents,
    createController,
    install,
  };
}));
