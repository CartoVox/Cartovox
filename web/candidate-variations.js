/* Nearby-variation choices on Create's Candidates step.

   The studio serves the dimensions and the values it accepts
   (GET /api/variation-controls, world/variation_controls.py), and the
   panel's rows and menus are built from that list, so the page can never
   offer a value the server refuses. One shape is remembered in the
   candidate workspace, sent with Find variations and carried in a world
   recipe: the request's variation options plus the result count. */
(function attachAtlasCandidateVariations(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCandidateVariations = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function candidateVariationsModule() {
    'use strict';

    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) =>
        Object.hasOwn(values, name) ? String(values[name]) : match);
    const plain = value => Boolean(value) && typeof value === 'object' && !Array.isArray(value);
    const finite = value => typeof value === 'number' && Number.isFinite(value);
    const escape = value => String(value).replace(/[&<>"']/g, char =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));

    // Words for the values the server lists; a value it adds later still
    // shows as a multiplier.
    const STRENGTH_WORDS = { 0.25: 'Very subtle · ¼×', 0.5: 'Subtle · ½×', 1: 'Normal',
      2: 'Broad · 2×', 3: 'Exploratory · 3×' };
    const SCALE_WORDS = { 0.25: '¼×', 0.5: '½×', 1: 'Use global strength', 2: '2×', 3: '3×' };
    const DIRECTION_WORDS = { both: 'Either direction', increase: 'Increase only',
      decrease: 'Decrease only' };
    const RANKING_WORDS = { likeness: 'Closest to this world', fit: 'Best brief fit' };

    /* A remembered or imported set of choices, checked for shape, and
       against the server's list when it is known. Anything else is null:
       the caller keeps what it had. */
    function clean(raw, catalog = null) {
      if (!plain(raw)) return null;
      const known = catalog ? new Set(catalog.dimensions.map(row => row.key)) : null;
      const allowed = (list, value) => !catalog || list.includes(value);
      const { axes, strength, ranking, count } = raw;
      if (!Array.isArray(axes) || !axes.length || axes.length > 64
          || !axes.every(key => typeof key === 'string' && (!known || known.has(key)))) return null;
      if (!finite(strength) || !allowed(catalog?.strengths, strength)) return null;
      if (typeof ranking !== 'string' || !allowed(catalog?.rankings, ranking)) return null;
      if (!Number.isInteger(count) || !allowed(catalog?.counts, count)) return null;
      if (typeof raw.keep_disabled !== 'boolean') return null;
      const out = { axes: [...new Set(axes)], strength, ranking, keep_disabled: raw.keep_disabled, count };
      if (raw.dimensions != null) {
        if (!plain(raw.dimensions)) return null;
        const dimensions = {};
        for (const [key, value] of Object.entries(raw.dimensions)) {
          if ((known && !known.has(key)) || !plain(value) || !finite(value.strength)
              || !allowed(catalog?.strengths, value.strength)
              || !allowed(catalog?.directions, value.direction)
              || typeof value.direction !== 'string') return null;
          if (value.strength !== 1 || value.direction !== 'both') {
            dimensions[key] = { strength: value.strength, direction: value.direction };
          }
        }
        if (Object.keys(dimensions).length) out.dimensions = dimensions;
      }
      if (raw.amount_mode === 'relative') {
        const limits = catalog?.relative_percent;
        const percent = raw.relative_percent;
        if (!finite(percent) || (limits && (percent < limits.min || percent > limits.max))) return null;
        Object.assign(out, { amount_mode: 'relative', relative_percent: percent });
      } else if (raw.amount_mode != null && raw.amount_mode !== 'standard') return null;
      if (raw.trial_budget != null) {
        if (!Number.isInteger(raw.trial_budget)
            || !allowed(catalog?.trial_budgets, raw.trial_budget)
            || raw.trial_budget < count) return null;
        out.trial_budget = raw.trial_budget;
      }
      if (raw.sequence_seed != null) {
        const limits = catalog?.sequence_seed;
        if (!Number.isSafeInteger(raw.sequence_seed) || raw.sequence_seed < 0
            || (limits && raw.sequence_seed > limits.max)) return null;
        out.sequence_seed = raw.sequence_seed;
      }
      return out;
    }

    /** The request's variation options: the choices without the count. */
    function requestOptions(choices) {
      const { count: _count, ...options } = choices;
      return options;
    }

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const request = context.fetch;
      const saveWorkspace = context.saveWorkspace || (() => true);
      const onChange = context.onChange || (() => {});
      const freshSeed = context.freshSeed || (() => 1);
      const node = id => doc.getElementById?.(id) || null;
      const listeners = [];
      let catalog = null;
      let loading = null;
      let busy = false;

      function listen(target, type, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        listeners.push([target, type, handler]);
      }

      /* Options for the server's values, in its order. A value with words
         is translated and stays translatable; any other reads as itself, or
         as a multiplier where the menu holds multipliers. */
      function options(values, words, unit = '') {
        return values.map(value => {
          const word = words[value];
          return `<option value="${escape(value)}"${word ? ` data-i18n="${escape(word)}"` : ''}>${
            escape(word ? t(word) : `${value}${unit}`)}</option>`;
        }).join('');
      }

      function fill(id, markup) {
        const select = node(id);
        if (select) select.innerHTML = markup;
      }

      function dimensionRow(row) {
        const key = escape(row.key);
        const label = t(row.label);
        const strengthLabel = `${t('Dimension strength')} · ${label}`;
        const directionLabel = `${t('Change direction')} · ${label}`;
        return `<div class="candidate-dimension" data-dimension="${key}">
          <label class="candidate-dimension-pick"><input type="checkbox" id="candidate-variation-${key}"
            data-variation-axis="${key}"> <span data-i18n="${escape(row.label)}">${escape(label)}</span></label>
          <span class="candidate-dimension-tuning" hidden>
            <select id="candidate-dimension-${key}-strength" data-dimension-strength="${key}"
              aria-label="${escape(strengthLabel)}">${options(catalog.strengths, SCALE_WORDS, '×')}</select>
            <select id="candidate-dimension-${key}-direction" data-dimension-direction="${key}"
              aria-label="${escape(directionLabel)}">${options(catalog.directions, DIRECTION_WORDS)}</select>
          </span>
        </div>`;
      }

      /* The panel's menus and rows, from the server's list. */
      function build() {
        fill('candidate-variation-strength', options(catalog.strengths, STRENGTH_WORDS, '×'));
        fill('candidate-variation-ranking', options(catalog.rankings, RANKING_WORDS));
        fill('candidate-variation-count', options(catalog.counts, {}));
        fill('candidate-variation-trials', options(['auto', ...catalog.trial_budgets],
          { auto: 'Automatic trial depth' }));
        const percent = node('candidate-variation-relative-percent');
        if (percent) {
          percent.min = String(catalog.relative_percent.min);
          percent.max = String(catalog.relative_percent.max);
        }
        const seed = node('candidate-variation-sequence-seed');
        if (seed) seed.max = String(catalog.sequence_seed.max);
        const rows = node('candidate-dimension-rows');
        if (rows) rows.innerHTML = catalog.dimensions.map(dimensionRow).join('');
      }

      function defaults() {
        return catalog ? { ...catalog.defaults } : null;
      }

      /** The choices a search and a recipe use: the remembered ones, or the
          server's defaults, or none (the server applies its own). */
      function choices() {
        return clean(state.candidateVariationOptions, catalog) || defaults();
      }

      function restore(raw = choices()) {
        if (!catalog || !raw) return;
        const set = (id, value) => { const control = node(id); if (control) control.value = String(value); };
        set('candidate-variation-strength', raw.strength);
        set('candidate-variation-ranking', raw.ranking);
        set('candidate-variation-count', raw.count);
        set('candidate-variation-amount-mode', raw.amount_mode === 'relative' ? 'relative' : 'standard');
        set('candidate-variation-relative-percent', raw.relative_percent ?? catalog.relative_percent.default);
        set('candidate-variation-trials', raw.trial_budget ?? 'auto');
        set('candidate-variation-sequence-source', raw.sequence_seed == null ? 'parent' : 'custom');
        set('candidate-variation-sequence-seed', raw.sequence_seed ?? 0);
        const keep = node('candidate-variation-keep-disabled');
        if (keep) keep.checked = raw.keep_disabled !== false;
        for (const row of catalog.dimensions) {
          const pick = node(`candidate-variation-${row.key}`);
          if (pick) pick.checked = raw.axes.includes(row.key);
          const tuning = raw.dimensions?.[row.key] || {};
          set(`candidate-dimension-${row.key}-strength`, tuning.strength ?? 1);
          set(`candidate-dimension-${row.key}-direction`, tuning.direction ?? 'both');
        }
      }

      /* The controls as choices, or an Error naming what to fix; `part`
         says which fold holds the control. */
      function read() {
        const fail = (message, part = '') => Object.assign(new Error(t(message)), { part });
        const value = id => node(id)?.value ?? '';
        const axes = catalog.dimensions.map(row => row.key)
          .filter(key => node(`candidate-variation-${key}`)?.checked);
        if (!axes.length) throw fail('Choose at least one variation dimension.');
        const raw = {
          axes,
          strength: Number(value('candidate-variation-strength')),
          ranking: value('candidate-variation-ranking'),
          keep_disabled: node('candidate-variation-keep-disabled')?.checked !== false,
          count: Number(value('candidate-variation-count')),
          dimensions: Object.fromEntries(axes.map(key => [key, {
            strength: Number(value(`candidate-dimension-${key}-strength`) || 1),
            direction: value(`candidate-dimension-${key}-direction`) || 'both' }])),
        };
        if (value('candidate-variation-amount-mode') === 'relative') {
          const text = String(value('candidate-variation-relative-percent')).trim();
          const percent = Number(text);
          const { min, max } = catalog.relative_percent;
          if (!text || !Number.isFinite(percent) || percent < min || percent > max) {
            throw fail('Use a relative variation amount from 1 to 100 percent.');
          }
          Object.assign(raw, { amount_mode: 'relative', relative_percent: percent });
        }
        const trials = value('candidate-variation-trials');
        if (trials !== 'auto') {
          raw.trial_budget = Number(trials);
          if (raw.trial_budget < raw.count) {
            throw fail('Choose 24–512 variation trials, with at least as many trials as requested results.', 'sampling');
          }
        }
        if (value('candidate-variation-sequence-source') === 'custom') {
          const text = String(value('candidate-variation-sequence-seed')).trim();
          const seed = Number(text);
          if (!text || !Number.isSafeInteger(seed) || seed < 0 || seed > catalog.sequence_seed.max) {
            throw fail('Use a whole-number variation sequence seed from 0 to 2,147,483,647.', 'sampling');
          }
          raw.sequence_seed = seed;
        }
        const out = clean(raw, catalog);
        if (!out) throw fail('Choose a supported variation sequence.');
        return out;
      }

      function showProblem(error) {
        const status = node('candidate-variation-status');
        if (status) status.textContent = error ? error.message : '';
        if (error?.part === 'sampling') node('candidate-variation-sampling')?.setAttribute?.('open', '');
      }

      function syncControls() {
        if (!catalog) return;
        const relative = node('candidate-variation-amount-mode')?.value === 'relative';
        const field = node('candidate-variation-relative-field');
        if (field) field.hidden = !relative;
        const custom = node('candidate-variation-sequence-source')?.value === 'custom';
        for (const id of ['candidate-variation-strength', 'candidate-variation-ranking',
          'candidate-variation-count', 'candidate-variation-amount-mode',
          'candidate-variation-keep-disabled', 'candidate-variation-trials',
          'candidate-variation-sequence-source', 'candidate-variation-new-sequence']) {
          const control = node(id);
          if (control) control.disabled = busy;
        }
        const percent = node('candidate-variation-relative-percent');
        if (percent) percent.disabled = busy || !relative;
        const seed = node('candidate-variation-sequence-seed');
        if (seed) seed.disabled = busy || !custom;
        for (const row of catalog.dimensions) {
          const pick = node(`candidate-variation-${row.key}`);
          if (pick) pick.disabled = busy;
          const tuning = pick?.closest?.('.candidate-dimension')?.querySelector?.('.candidate-dimension-tuning');
          if (tuning) tuning.hidden = !pick.checked;
        }
        const trials = node('candidate-variation-sampling-status');
        if (trials) {
          const count = Number(node('candidate-variation-count')?.value || 24);
          const chosen = node('candidate-variation-trials')?.value;
          trials.textContent = t('{trials} trials · up to {count} variations · time not measured', {
            trials: chosen && chosen !== 'auto' ? chosen : Math.max(24, count * 2), count });
        }
      }

      /** Whatever changed, keep the last good choices and say what is wrong. */
      function onInput() {
        if (!catalog) return;
        syncControls();
        try {
          state.candidateVariationOptions = read();
          showProblem(null);
          saveWorkspace();
        } catch (error) {
          showProblem(error);
        }
        onChange();
      }

      function newSequence() {
        if (busy || !catalog) return;
        const source = node('candidate-variation-sequence-source');
        const seed = node('candidate-variation-sequence-seed');
        if (source) source.value = 'custom';
        if (seed) seed.value = String(freshSeed());
        onInput();
      }

      /** For Find variations: the request's options and count, or an Error
          naming the control to fix. With nothing chosen yet the server's
          defaults apply, at the count asked for. */
      function forSearch(count = 24) {
        if (!catalog) {
          const chosen = choices();
          return chosen ? { options: requestOptions(chosen), count: chosen.count }
            : { options: {}, count };
        }
        try {
          const chosen = read();
          showProblem(null);
          return { options: requestOptions(chosen), count: chosen.count };
        } catch (error) {
          showProblem(error);
          throw error;
        }
      }

      /** A recipe's choices, checked against the server's list. */
      function apply(raw) {
        const chosen = clean(raw, catalog);
        if (!chosen) return false;
        state.candidateVariationOptions = chosen;
        restore(chosen);
        syncControls();
        showProblem(null);
        saveWorkspace();
        onChange();
        return true;
      }

      function sync(isBusy = Boolean(state.isScanning)) {
        busy = Boolean(isBusy);
        syncControls();
      }

      async function load() {
        if (catalog || !request) return catalog;
        if (!loading) {
          loading = (async () => {
            const response = await request('/api/variation-controls');
            if (!response.ok) throw new Error(t('variation controls returned {status}', { status: response.status }));
            catalog = await response.json();
            build();
            const remembered = clean(state.candidateVariationOptions, catalog);
            state.candidateVariationOptions = remembered;
            restore(remembered || defaults());
            sync();
            return catalog;
          })().catch(error => {
            loading = null;
            throw error;
          });
        }
        return loading;
      }

      /* The list loads when the panel is first opened: until then a search
         sends the remembered choices, or none for the server's defaults. */
      function init() {
        listen(node('candidate-variation-panel'), 'change', onInput);
        listen(node('candidate-variation-new-sequence'), 'click', newSequence);
        listen(node('btn-variation-controls'), 'click', () => load()
          .catch(error => context.logError?.('Variation controls failed to load:', error)));
      }

      function dispose() {
        listeners.splice(0).forEach(([target, type, handler]) =>
          target.removeEventListener?.(type, handler));
      }

      return Object.freeze({ init, dispose, load, sync, choices, forSearch, apply, restore,
        catalog: () => catalog });
    }

    return { clean, requestOptions, create };
  }));
