/* What the Advanced settings do, beside them.

   While Describe's Advanced section is open, "Your world so far" becomes
   this panel: a quick rough map of one seed drawn with the author's settings
   or with the preset's (the same /api/preview request Choose sharpens its
   map with), each changed setting with the preset's value and a way back,
   and what a build with these settings costs (the preflight the Build step
   quotes).

   The map follows the settings on its own: about a second and a half after
   the last change one request goes out, and only the latest change is ever
   drawn. The old map stays in place until the new one has decoded, so
   nothing moves. */
(function attachAtlasAdvancedPreview(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAdvancedPreview = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function advancedPreviewModule() {
    'use strict';

    // How long the settings must stay still before the map is redrawn.
    const SETTLE_MS = 1500;
    // The size Choose's first sharp pass draws: about three seconds.
    const SIZE = Object.freeze({ width: 480, height: 240 });
    // Maps kept for flipping between Preset and Yours, or undoing a change.
    const CACHE = 8;
    const MODES = Object.freeze(['preset', 'yours']);
    const MAX_SEED = 2147483647;
    // The quick map is the planet's structure: plates, relief, land and sea.
    // A setting reaches it when the measured help says it moves one of these.
    const MAP_SYSTEMS = Object.freeze(['Plate tectonics', 'Candidate preview']);

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const request = context.fetch || null;
      const ImageConstructor = context.Image || null;
      const settings = context.settings || {};
      const escapeHtml = context.escapeHtml || (value => String(value));
      // Interface text in the reader's language (web/interface-language.js).
      const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
      const collectSettingsOverrides = context.collectSettingsOverrides || (() => ({}));
      // The build's structural inputs (AtlasCreateWorkflow.generationInputs)
      // with this side's settings in place of the Advanced changes: both maps
      // stand on the planet and the tectonic drawing the build will use.
      const generationInputs = context.generationInputs || (() => ({}));
      const refreshCost = context.refreshCost || (() => {});
      const schedule = context.setTimeout || ((callback, delay) => setTimeout(callback, delay));
      const cancel = context.clearTimeout || (timer => clearTimeout(timer));
      const now = context.now || (() => Date.now());
      const node = id => doc.getElementById?.(id) || null;
      const listeners = [];
      const cache = new Map();

      let active = false;
      let mode = 'yours';
      let typedSeed = null;
      let timer = null;
      let pumping = false;
      let latest = null;
      let shownKey = '';
      let lastLatency = null;

      function listen(target, type, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        listeners.push([target, type, handler]);
      }

      /* The seed the map is drawn for: one the author typed here, else the
         chosen candidate's, else the search's own. */
      function subject() {
        if (typedSeed !== null) return { seed: typedSeed, source: 'typed' };
        const chosen = state.candidateSelected;
        if (chosen !== null && chosen !== undefined && Number.isFinite(Number(chosen))) {
          return { seed: Number(chosen), source: 'chosen' };
        }
        const searchSeed = parseInt(node('header-seed-input')?.value, 10);
        return {
          seed: Number.isFinite(searchSeed) ? searchSeed : 60613,
          source: 'search',
        };
      }

      // Which seed the map is of, as the seed field's own label.
      const SOURCE_TEXT = Object.freeze({
        typed: 'Your seed',
        chosen: 'Chosen seed',
        search: 'Search seed',
      });

      /* Whether a setting can change the quick map: true, false, or null
         while its help has not loaded. */
      function reachesMap(name) {
        const affects = state.settingsHelp?.[name]?.affects;
        if (!Array.isArray(affects)) return null;
        return affects.some(item => MAP_SYSTEMS.includes(item.name));
      }

      /* The preset's map keeps only what the sheet does not hold (a brief
         option such as farming hearths); the author's map keeps every
         setting that can change it, so a change to climate or names does
         not redraw a map it cannot alter. */
      function overridesFor(which) {
        const all = collectSettingsOverrides() || {};
        const baseline = state.settingsBaseline || {};
        return Object.fromEntries(Object.entries(all).filter(([name]) => {
          if (baseline[name] === undefined) return true;
          return which === 'yours' && reachesMap(name) !== false;
        }));
      }

      function requestFor(which) {
        const { seed } = subject();
        const body = {
          seed,
          preset: state.settingsPreset || state.activePreset || 'balanced',
          width: SIZE.width,
          height: SIZE.height,
          ...generationInputs({ settingsOverrides: overridesFor(which) }),
        };
        return { key: JSON.stringify(body), body };
      }

      function remember(key, data) {
        cache.delete(key);
        cache.set(key, data);
        while (cache.size > CACHE) cache.delete(cache.keys().next().value);
      }

      function setState(text, kind = '') {
        const line = node('advanced-preview-state');
        if (line && line.textContent !== text) line.textContent = text;
        const host = node('advanced-consequence');
        if (host?.dataset) {
          if (kind) host.dataset.preview = kind;
          else delete host.dataset.preview;
        }
      }

      async function decode(url) {
        if (!ImageConstructor) return;
        await new Promise((resolve, reject) => {
          const image = new ImageConstructor();
          image.onload = resolve;
          image.onerror = () => reject(new Error(t('The preview image could not be decoded.')));
          image.src = url;
        });
      }

      function show(key, data) {
        const image = node('advanced-preview-image');
        if (image) {
          if (image.getAttribute('src') !== data.thumbnail) image.setAttribute('src', data.thumbnail);
          image.hidden = false;
          const { seed } = subject();
          image.alt = mode === 'yours' ? t('Seed {seed}, drawn with your settings', { seed })
            : t('Seed {seed}, drawn with the starting values', { seed });
        }
        shownKey = key;
        setState('');
      }

      /* One request at a time; whatever changed meanwhile is drawn next and
         anything older is dropped. */
      async function pump() {
        pumping = true;
        try {
          while (active && latest && latest.key !== shownKey) {
            const wanted = latest;
            let data = cache.get(wanted.key) || null;
            if (!data) {
              setState(t('Drawing…'), 'loading');
              const started = now();
              try {
                const response = await request('/api/preview', {
                  method: 'POST',
                  headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify(wanted.body),
                });
                const payload = await response.json();
                if (!response.ok || typeof payload?.thumbnail !== 'string'
                    || !payload.thumbnail.startsWith('data:image/')) {
                  throw new Error(payload?.error || t('The preview returned no map.'));
                }
                await decode(payload.thumbnail);
                data = payload;
                lastLatency = now() - started;
                const host = node('advanced-consequence');
                if (host?.dataset) host.dataset.latencyMs = String(Math.round(lastLatency));
                remember(wanted.key, data);
              } catch (_error) {
                if (latest === wanted) {
                  setState(t('Could not draw this map'), 'failed');
                  latest = null;
                }
                continue;
              }
            }
            if (latest === wanted && active) show(wanted.key, data);
          }
        } finally {
          pumping = false;
        }
      }

      function draw() {
        cancel(timer);
        timer = null;
        if (!active || !request) return;
        renderSource();
        const values=mode==='yours'?state.settingsValues:state.settingsBaseline;
        if(Number(values?.plate_speed_min)>Number(values?.plate_speed_max)) {
          latest=null;
          const message='Minimum plate motion exceeds the maximum. Review both motion rates.';
          setState(globalThis.AtlasInterfaceLanguage?.t(message) ?? message,'failed');
          return;
        }
        latest = requestFor(mode);
        if (latest.key === shownKey) {
          setState('');
          return;
        }
        if (cache.has(latest.key)) {
          show(latest.key, cache.get(latest.key));
          return;
        }
        if (!pumping) pump();
      }

      function queue(delay = SETTLE_MS) {
        cancel(timer);
        timer = schedule(draw, delay);
      }

      function renderSource() {
        const { seed, source } = subject();
        const input = node('advanced-preview-seed');
        if (input && doc.activeElement !== input) input.value = String(seed);
        const line = node('advanced-preview-seed-label');
        const text = SOURCE_TEXT[source] || '';
        if (line && line.textContent !== text) line.textContent = text;
      }

      function renderMode() {
        for (const which of MODES) {
          const button = doc.querySelector?.(`[data-advanced-preview="${which}"]`);
          if (!button) continue;
          const on = which === mode;
          button.setAttribute('aria-checked', String(on));
          button.tabIndex = on ? 0 : -1;
        }
      }

      function setMode(which, options = {}) {
        if (!MODES.includes(which)) return mode;
        mode = which;
        renderMode();
        if (options.draw !== false) draw();
        return mode;
      }

      /* A value as the sheet would show it: a choice by its label, a switch
         as on or off, a number with its unit. */
      function valueText(change, value) {
        if (typeof value === 'boolean') return value ? t('on') : t('off');
        const choice = (change.choices || []).find(item =>
          String(typeof item === 'string' ? item : item.value) === String(value));
        if (choice && typeof choice !== 'string' && choice.label) return choice.label;
        const shown = change.unit && !['on/off', 'choice', 'text', 'dimensionless'].includes(change.unit);
        // Degrees and percentages sit against the number; words stand apart.
        const unit = !shown ? '' : /^[°%]/.test(change.unit) ? change.unit : ` ${change.unit}`;
        return `${value}${unit}`;
      }

      /* Under the map, only when it is true: nothing changed can be drawn
         on it. */
      function renderReach(changed) {
        const line = node('advanced-preview-reach');
        if (!line) return;
        const offMap = changed.length && changed.every(change => reachesMap(change.name) === false);
        const text = offMap ? t('This map shows land and relief only') : '';
        if (line.textContent !== text) line.textContent = text;
      }

      function renderChanges() {
        const list = node('advanced-changes');
        if (!list) return [];
        const changed = settings.changes?.() || [];
        renderReach(changed);
        const count = node('advanced-changes-count');
        if (count) count.textContent = changed.length ? String(changed.length) : '';
        list.innerHTML = changed.length ? changed.map(change => `
          <li class="advanced-change${reachesMap(change.name) === false ? ' is-off-map' : ''}"
              data-change="${escapeHtml(change.name)}">
            <button type="button" class="advanced-change-name"
                    data-reveal-setting="${escapeHtml(change.name)}"
                    data-tip="${escapeHtml(change.groupTitle)}">${escapeHtml(change.label)}</button>
            <span class="advanced-change-values"><span class="advanced-change-preset">${
              escapeHtml(valueText(change, change.preset))}</span><span aria-hidden="true"> → </span><span
              class="advanced-change-yours">${escapeHtml(valueText(change, change.value))}</span></span>
            <button type="button" class="icon-btn advanced-change-revert"
                    data-revert-setting="${escapeHtml(change.name)}"
                    aria-label="${escapeHtml(t('Return {setting} to its starting value', { setting: change.label }))}"
                    data-tip="${escapeHtml(t('Back to the starting value'))}">↺</button>
          </li>`).join('')
          : '<li class="advanced-changes-none" data-i18n="Nothing changed from the starting values">Nothing changed from the starting values</li>';
        return changed;
      }

      function setActive(on) {
        const next = Boolean(on);
        const host = node('advanced-consequence');
        if (host) host.hidden = !next;
        if (next === active) return active;
        active = next;
        if (!active) {
          cancel(timer);
          timer = null;
          return active;
        }
        renderMode();
        renderChanges();
        refreshCost();
        draw();
        return active;
      }

      /* Anything on the sheet moved: the list and Build cost follow at once,
         the map once the settings have settled. */
      function settingsChanged() {
        if (!active) return;
        renderChanges();
        refreshCost();
        queue();
      }

      function wire() {
        listen(node('advanced-consequence'), 'click', event => {
          const revert = event.target?.closest?.('[data-revert-setting]');
          if (revert) {
            settings.revertSetting?.(revert.dataset.revertSetting);
            return;
          }
          const reveal = event.target?.closest?.('[data-reveal-setting]');
          if (reveal) {
            settings.revealSetting?.(reveal.dataset.revealSetting, { clearSearch: true, help: false });
            return;
          }
          const toggle = event.target?.closest?.('[data-advanced-preview]');
          if (toggle) setMode(toggle.dataset.advancedPreview);
        });
        listen(doc.querySelector?.('.advanced-preview-toggle'), 'keydown', event => {
          const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
          if (!step) return;
          event.preventDefault?.();
          const next = MODES[(MODES.indexOf(mode) + step + MODES.length) % MODES.length];
          setMode(next);
          doc.querySelector?.(`[data-advanced-preview="${next}"]`)?.focus?.();
        });
        const seed = node('advanced-preview-seed');
        listen(seed, 'input', () => {
          const text = String(seed.value || '').trim();
          const value = /^\d+$/.test(text) ? Number(text) : NaN;
          const valid = text === '' || (Number.isSafeInteger(value) && value <= MAX_SEED);
          seed.setAttribute('aria-invalid', String(!valid));
          if (!valid) return;
          typedSeed = text === '' ? null : value;
          queue(600);
        });
        listen(seed, 'blur', renderSource);
      }

      function init() {
        wire();
        renderMode();
        return controller;
      }

      function dispose() {
        cancel(timer);
        timer = null;
        active = false;
        for (const [target, type, handler] of listeners.splice(0)) {
          target.removeEventListener?.(type, handler);
        }
      }

      const controller = Object.freeze({
        init,
        dispose,
        setActive,
        settingsChanged,
        renderChanges,
        setMode,
        draw,
        subject,
        isActive: () => active,
        mode: () => mode,
        lastLatency: () => lastLatency,
      });
      return controller;
    }

    return { create, SETTLE_MS, SIZE };
  }));
