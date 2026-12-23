/* CartoVox Advanced Settings schema, help, rendering, and input lifecycle. */
(function attachAtlasAdvancedSettings(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAdvancedSettings = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function advancedSettingsModule() {
    'use strict';
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

    // The group on screen, so the sheet reopens on it. Recipes is the
    // list's first entry and is shown like a group.
    const GROUP_KEY = 'cartovox.advancedGroup.v1';
    const RECIPES = 'recipes';
    // The group a first visit opens on: the planet, not the one-field grid.
    const FIRST_GROUP = 'THE PLANET';
    /* The rules of the world: the settings that change how the world works
       rather than what it starts from (world/config.py RULE_FIELDS). An
       author keeps them as named sets in this browser and shares a set as a
       small file. */
    const RULES_GROUP = 'RULES OF THE WORLD';
    const RULES_KEY = 'cartovox.worldRules.v1';
    const RULES_KIND = 'cartovox-world-rules';
    // 2 carries an author's own biomes beside the rules (world/custom_biomes.py).
    const RULES_SCHEMA = 2;
    const RULES_LIMIT = 40;
    const RULES_NAME_MAX = 60;

    const fill = (key, values = {}) => String(key).replace(/\{(\w+)\}/g,
      (match, name) => (name in values ? String(values[name]) : match));
    // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
    const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? fill(key, values);

    function cleanRulesName(value) {
      return String(value || '').replace(/\s+/g, ' ').trim().slice(0, RULES_NAME_MAX);
    }

    /* A rules file as it is written: its kind, so Import can tell it from a
       recipe, a name, and each rule's value. */
    function rulesDocument(name, rules, biomes = null, species = []) {
      return { kind: RULES_KIND, schema: RULES_SCHEMA, name: cleanRulesName(name), rules: { ...rules },
        ...(Array.isArray(biomes) ? { biomes: biomes.map(biome => ({ ...biome })) } : {}),
        ...(species.length ? { custom_species: species } : {}) };
    }

    /* The rules a file or a saved set holds, read against the group the
       sheet has loaded: only that group's settings, as numbers inside each
       one's range. Anything else is named as skipped, never applied. */
    function readRulesDocument(raw, fields) {
      const source = typeof raw === 'string' ? JSON.parse(raw) : raw;
      if (!source || typeof source !== 'object' || source.kind !== RULES_KIND
          || !source.rules || typeof source.rules !== 'object') {
        throw new Error(t('not a rules file'));
      }
      const known = new Map((fields || []).map(field => [field.name, field]));
      const rules = {};
      const skipped = [];
      Object.entries(source.rules).forEach(([name, value]) => {
        const field = known.get(name);
        let number = typeof value === 'number' ? value : Number.NaN;
        if (!field || !Number.isFinite(number)) {
          skipped.push(name);
          return;
        }
        if (field.min !== null && field.min !== undefined) number = Math.max(Number(field.min), number);
        if (field.max !== null && field.max !== undefined) number = Math.min(Number(field.max), number);
        if (field.type === 'int') number = Math.round(number);
        rules[name] = number;
      });
      const biomes = Array.isArray(source.biomes) ? source.biomes : null;
      return { name: cleanRulesName(source.name), rules, skipped, biomes,
        ...(Array.isArray(source.custom_species) ? { custom_species: source.custom_species } : {}) };
    }

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const storage = context.storage || {};
      const elements = context.elements || {};
      const fetch = context.fetch || (async () => ({
        ok: false,
        json: async () => ({}),
      }));
      const escapeHtml = context.escapeHtml || (value => String(value));
      // A translated sentence with markup standing where its placeholders are.
      const marked = (message, markup) => Object.entries(markup).reduce(
        (text, [name, html]) => text.replace(`{${name}}`, html), escapeHtml(t(message)));
      const cssApi = context.CSS || { escape: value => String(value) };
      const schedule = context.setTimeout || setTimeout;
      const cancel = context.clearTimeout || clearTimeout;
      const collectSettingsOverrides = context.collectSettingsOverrides
        || (() => ({}));
      const readRecipes = context.readRecipes || (() => []);
      const queueSettingsDraft = context.queueSettingsDraft || (() => {});
      const renderCreateContractInputs = context.renderCreateContractInputs
        || (() => {});
      /* What the sheet's starting values are composed from besides the
         preset: the brief and the planet type (world/composition.py). */
      const compositionInputs = context.compositionInputs || (() => ({}));
      /* The author's own biomes (web/custom-biomes.js), kept beside the
         sheet: ``get()`` the list, ``set(list)`` a new one. */
      const customBiomes = context.customBiomes || { get: () => [], set: () => {} };
      const wildlife = context.wildlife || { get: () => ({}), set: () => {} };
      let biomeEditor = null;
      function signatureOptions(list) {
        const species = wildlife.get().custom_species || [];
        return species.length || list.some(row => row.signature_species?.length)
          ? species.filter(row => row.domain === 'land').map(row => ({ id: row.id, name: row.name, author: true }))
          : null;
      }

      function setBiomes(list) {
        customBiomes.set(Array.isArray(list) ? list : []);
        biomeEditor?.setSpecies(signatureOptions(customBiomes.get()));
        biomeEditor?.set(customBiomes.get());
      }

      function currentRulesDocument(name) {
        const list = customBiomes.get();
        const records = globalThis.AtlasCustomBiomes?.signatureRecords(list, wildlife.get().custom_species) || [];
        return rulesDocument(name, currentRules(), list, records);
      }
      let settingsHelpTimer = null;
      let rebaseTimer = null;
      let loadedComposition = null;
      /* The settings changed while a sheet of starting values is on its way,
         one set per request: the reply must not put them back. */
      const loadsUnderWay = new Set();
      function tellChange(name, value) {
        loadsUnderWay.forEach(changed => changed.add(name));
        context.onSettingChange?.(name, value);
      }
      // The last measured help and the request it answered (loadSettingsHelp).
      let lastHelp = null;

      /* Undo for the sheet. Each step is a whole copy of the values before an
         edit made here -- a control on the sheet, a group applied by name,
         the celestial controls, Reset to preset -- labelled with what it did.
         A drag on one control is one step. A change from anywhere else (a
         preset or recipe loading, an imported map writing its settings)
         starts the history afresh, because undoing past it would quietly
         take back something the author did not do on this sheet. */
      const HISTORY_LIMIT = 50;
      const COALESCE_MS = 1500;
      const history = { undo: [], redo: [], current: null, pending: null, open: null, applying: false };
      const historyListeners = [];
      const now = context.now || (() => Date.now());
      // Node tests have no window; the task simply runs there.
      const trackWork = (task, options) => Helpers.trackWork(task, options);

      function snapshot() {
        return JSON.parse(JSON.stringify(state.settingsValues || {}));
      }

      function sameValues(a, b) {
        return JSON.stringify(a) === JSON.stringify(b);
      }

      function settingLabel(name) {
        return state.settingsHelp?.[name]?.label || fallbackSettingLabel(name);
      }

      /* Name the next change made through the sheet. */
      function noteChange(label) {
        history.pending = String(label || t('changing the settings'));
      }

      function trackHistory() {
        const values = snapshot();
        const label = history.pending;
        history.pending = null;
        if (history.current === null || history.applying) {
          history.current = values;
          renderHistory();
          return;
        }
        if (sameValues(values, history.current)) return;
        if (!label) {
          history.undo = [];
          history.redo = [];
          history.open = null;
        } else if (history.open && history.open.label === label && now() - history.open.at < COALESCE_MS) {
          history.open.at = now();
        } else {
          history.undo.push({ values: history.current, label });
          if (history.undo.length > (globalThis.AtlasUndoDepth?.steps?.(HISTORY_LIMIT) ?? HISTORY_LIMIT)) history.undo.shift();
          history.open = { label, at: now() };
        }
        if (label) history.redo = [];
        history.current = values;
        renderHistory();
      }

      function resetHistory() {
        history.undo = [];
        history.redo = [];
        history.open = null;
        history.pending = null;
        history.current = snapshot();
        renderHistory();
      }

      function renderHistory() {
        const name = (id, verb, stack) => {
          const button = doc.getElementById?.(id);
          if (!button) return;
          button.disabled = !stack.length;
          const label = stack.length ? stack[stack.length - 1].label : '';
          const text = verb === 'Undo' ? (label ? t('Undo {label}', { label }) : t('Nothing to undo'))
            : (label ? t('Redo {label}', { label }) : t('Nothing to redo'));
          const describe = () => {
            button.title = text;
            button.setAttribute?.('aria-description', text);
          };
          describe();
          // Enabling a control makes the disabled-reason layer clear its
          // description in its own mutation callback; say it again after.
          if (typeof queueMicrotask === 'function') queueMicrotask(describe);
        };
        name('btn-settings-undo', 'Undo', history.undo);
        name('btn-settings-redo', 'Redo', history.redo);
      }

      function stepHistory(direction) {
        const from = direction === 'undo' ? history.undo : history.redo;
        const to = direction === 'undo' ? history.redo : history.undo;
        const step = from.pop();
        if (!step) return null;
        const before = history.current || snapshot();
        to.push({ values: before, label: step.label });
        history.applying = true;
        try {
          state.settingsValues = JSON.parse(JSON.stringify(step.values));
          history.current = snapshot();
          history.open = null;
          if (doc.getElementById?.('settings-body')?.children?.length) renderSettings();
          else updateOverrideCount();
          const names = new Set([...Object.keys(before), ...Object.keys(step.values)]);
          names.forEach(name => {
            if (String(before[name]) !== String(step.values[name])) {
              tellChange(name, state.settingsValues[name]);
            }
          });
          if (state.settingsHelpMeta) scheduleSettingsHelpRefresh();
        } finally {
          history.applying = false;
        }
        renderHistory();
        const status = doc.getElementById?.('settings-draft-status');
        if (status) status.textContent = direction === 'undo'
          ? t('Undid {change}.', { change: step.label }) : t('Redid {change}.', { change: step.label });
        return step;
      }

      for (const [id, direction] of [['btn-settings-undo', 'undo'], ['btn-settings-redo', 'redo']]) {
        const button = doc.getElementById?.(id);
        if (!button?.addEventListener) continue;
        const handler = () => stepHistory(direction);
        button.addEventListener('click', handler);
        historyListeners.push([button, handler]);
      }
      const changedOnly = doc.getElementById?.('settings-changed-only');
      const pane = doc.getElementById?.('brief-section-advanced');
      if (changedOnly?.addEventListener && pane) {
        const onReturn = () => {
          changedOnly.checked = changes().length > 0;
          if (searchInput) searchInput.value = '';
          applySettingsSearch();
        };
        changedOnly.addEventListener('change', applySettingsSearch);
        pane.addEventListener('atlas:advanced-open', onReturn);
        historyListeners.push([changedOnly, applySettingsSearch, 'change'], [pane, onReturn, 'atlas:advanced-open']);
      }
      const searchInput = doc.getElementById?.('settings-search');
      if (searchInput?.addEventListener) {
        const onSearch = () => {
          if (changedOnly) changedOnly.checked = false;
          applySettingsSearch();
        };
        const onSearchKey = event => {
          if (event.key === 'Escape' && isSearching()) {
            event.preventDefault?.();
            clearSearch();
          } else if (event.key === 'Enter') {
            // Enter takes you to the first match, in its own group.
            const first = doc.querySelector?.('#settings-body [data-setting-row]:not([hidden])');
            if (first) revealSetting(first.dataset.settingRow, { clearSearch: true });
          }
        };
        searchInput.addEventListener('input', onSearch);
        searchInput.addEventListener('keydown', onSearchKey);
        historyListeners.push([searchInput, onSearch, 'input'],
          [searchInput, onSearchKey, 'keydown']);
      }
      // The sheet's group names and field words were said when it was
      // drawn: a new interface language draws it again.
      const view = doc.defaultView;
      if (view?.addEventListener) {
        const onLanguage = () => {
          if (doc.getElementById?.('settings-body')?.children?.length) renderSettings();
        };
        view.addEventListener('atlas:interface-language-changed', onLanguage);
        historyListeners.push([view, onLanguage, 'atlas:interface-language-changed']);
      }

      state.settingsSchema = [];
      state.settingsValues = {};
      state.settingsBaseline = {};
      // Who set each starting value: the land shape, the planet or the brief.
      state.settingsSources = {};
      state.settingsPreset = null;
      state.settingsHelp = {};
      state.settingsHelpMeta = null;
      state.settingsHelpOpen = new Set();
      state.settingsGroup = null;
      try {
        state.settingsGroup = storage.getItem?.(GROUP_KEY) || null;
      } catch (_error) {
        // Without storage the sheet opens on its first group.
      }
      installRulesControls();

      async function loadSettingsSchema(options = {}) {
        const { signal } = options;
        if (signal?.aborted) return;
        const body = doc.getElementById?.('settings-body');
        const changedMeanwhile = new Set();
        loadsUnderWay.add(changedMeanwhile);
        try {
          // The picker can name a saved recipe. Resolve it to the recipe's
          // real preset before asking the server for that preset's schema.
          const selected = elements.headerPresetSelect?.value || '';
          const recipe = selected
            ? readRecipes().find(entry => entry.id === selected) : null;
          const preset = (recipe ? recipe.preset : selected)
            || state.activePreset || 'balanced';
          /* The sheet starts from what the world is built from: the land
             shape, the planet type and the brief's choices composed, not the
             bare preset, so the settings the brief and planet reach show
             their real values and an edit here is the one thing that wins
             after them. */
          const composition = compositionInputs() || {};
          const request = {
            preset,
            brief: composition.brief ?? null,
            planet_profile: composition.planet_profile ?? null,
          };
          // The sheet already on screen is the old preset's until the new
          // schema lands; it breathes rather than sitting there as if final.
          const data = await trackWork(async () => {
            const res = await fetch('/api/config', {
              method: 'POST',
              signal,
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(request),
            });
            return res.json();
          }, { region: body, notice: false });
          if (signal?.aborted) return;
          const previous = state.settingsBaseline || {};
          state.settingsSchema = data.groups || [];
          state.settingsSources = data.sources || {};
          state.settingsBaseline = {};
          const reset = !!options.reset
            || (state.settingsPreset !== null
              && state.settingsPreset !== preset);
          // A reset drops what was set before it was asked for. What the
          // author changed while the reply was on its way is newer: it stays.
          const newer = Object.entries(state.settingsValues || {}).filter(([name, value]) =>
            changedMeanwhile.has(name) && String(value) !== String(previous[name]));
          if (reset) state.settingsValues = {};
          state.settingsSchema.forEach(group => group.fields.forEach(field => {
            const current = state.settingsValues[field.name];
            // A value the author never moved follows its new starting value;
            // an Advanced change stays theirs.
            const unmoved = previous[field.name] !== undefined
              && String(current) === String(previous[field.name]);
            if (reset || current === undefined || unmoved) {
              state.settingsValues[field.name] = field.value;
            }
            state.settingsBaseline[field.name] = field.value;
          }));
          loadedComposition = compositionKey(request);
          if (options.values) {
            Object.entries(options.values).forEach(([key, value]) => {
              if (state.settingsBaseline[key] !== undefined) {
                state.settingsValues[key] = value;
              }
            });
            // A recipe's own biomes come with it; one without has none.
            const biomes = options.values.custom_biomes;
            let list = biomes || [];
            if (typeof biomes === 'string') {
              try { list = JSON.parse(biomes || '[]'); } catch (_error) { list = []; }
            }
            wildlife.set(options.values);
            setBiomes(list);
          }
          newer.forEach(([name, value]) => {
            if (state.settingsBaseline[name] !== undefined) state.settingsValues[name] = value;
          });
          state.settingsPreset = preset;
          renderSettings();
          resetHistory();
          // Help is larger than the schema. Let controls become usable while
          // their measured explanations continue loading.
          loadSettingsHelp();
        } catch (error) {
          if (signal?.aborted) return;
          if (body) {
            body.innerHTML = '<div class="empty-state"><p>'
              + escapeHtml(t('Could not load settings: {error}', { error: String(error) }))
              + '</p></div>';
          }
        } finally {
          loadsUnderWay.delete(changedMeanwhile);
        }
      }

      /* The composition a sheet was loaded for, as text: the brief's words
         do not change a starting value, so the thesis is left out. */
      function compositionKey(request) {
        const brief = request.brief && typeof request.brief === 'object'
          ? { ...request.brief, thesis: '' } : request.brief;
        try {
          return JSON.stringify([request.preset, brief, request.planet_profile]);
        } catch (_error) {
          return null;
        }
      }

      /* The brief or the planet changed: move every value the author never
         touched to its new starting value, keep their Advanced changes, and
         say again who set each. Only once the sheet has loaded at all, and
         only when the composition really moved. */
      function rebase() {
        if (!state.settingsSchema?.length) return false;
        cancel(rebaseTimer);
        rebaseTimer = schedule(() => {
          rebaseTimer = null;
          const composition = compositionInputs() || {};
          const key = compositionKey({
            preset: state.settingsPreset || state.activePreset || 'balanced',
            brief: composition.brief ?? null,
            planet_profile: composition.planet_profile ?? null,
          });
          if (key !== null && key === loadedComposition) return;
          loadSettingsSchema();
        }, 250);
        return true;
      }

      async function loadSettingsHelp(options = {}) {
        const preset = state.settingsPreset || 'balanced';
        const composition = compositionInputs() || {};
        try {
          const request = JSON.stringify({
            preset,
            values: state.settingsValues || {},
            brief: composition.brief ?? null,
            planet_profile: composition.planet_profile ?? null,
          });
          // The help is the server's reading of exactly this request, and
          // every world opened resets the sheet to the same one: each open
          // asked again for the same 1.5 MB answer.
          let answer = lastHelp?.request === request ? lastHelp.answer : null;
          if (!answer) {
            const res = await fetch('/api/settings-help', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: request,
            });
            if (!res.ok) return;
            answer = await res.json();
            lastHelp = { request, answer };
          }
          // The help's sentences come with their messages (world/ui_text.py):
          // said here in the interface language, English when it is English.
          const data = globalThis.AtlasInterfaceLanguage?.sayAll?.(answer) ?? answer;
          const byField = {};
          (data.groups || []).forEach(group => {
            (group.fields || []).forEach(field => {
              byField[field.field] = field;
            });
          });
          state.settingsHelp = byField;
          state.settingsHelpMeta = data;
          globalThis.AtlasSettingsQuestions?.render(state);
          if (options.inPlace) refreshSettingHelpBlocks();
          else renderSettings();
          updateOverrideCount();
        } catch (_error) {
          // An unexplained sheet is still usable; no blocking banner needed.
        }
      }

      /* Group names arrive as the config's own section banners, in
         capitals ("IDENTITY AND GRID", "TECTONICS — plates"). The sheet
         reads them in sentence case: every word lowered, the first raised.
         Lowering only the long words left "Identity And Grid" and
         "Presentation OF The Sphere". */
      /* A group's name in the reader's language: the schema sends it in
         capitals ("THE PLANET"), the catalogue holds it as a title. */
      function groupTitle(name) {
        const text = String(name || '').trim().toLowerCase();
        return t(text.charAt(0).toUpperCase() + text.slice(1));
      }

      function changedIn(group) {
        return group.fields.filter(field => String(state.settingsValues[field.name])
          !== String(state.settingsBaseline[field.name])).length;
      }

      function groupCountText(group) {
        const changed = changedIn(group);
        return changed ? t('{count} changed', { count: changed }) : String(group.fields.length);
      }

      /* The sheet is a third of the page's elements. Opening a world resets
         it to the world's preset and draws it twice -- the schema, then its
         explanations -- while it sits out of sight in Create, the longest
         two tasks of the whole open. A sheet already drawn and out of sight
         is drawn again when Advanced next opens (or something reads it),
         from the state as it is then; values, counts and the history are
         kept current meanwhile, as they always were. */
      let drawPending = false;
      function sheetOutOfSight(body) {
        // The Create workspace says when Advanced is on screen
        // (create-workspace.js syncAdvanced); without it, always draw.
        const create = doc.getElementById?.('tab-explorer');
        return Boolean(create?.dataset && body.children?.length
          && doc.body?.classList?.contains('create-workspace-ready'))
          && create.dataset.advancedOpen !== 'true';
      }

      function flushSettings() {
        if (drawPending) drawSettings();
      }

      function renderSettings() {
        const body = doc.getElementById?.('settings-body');
        if (body && sheetOutOfSight(body)) {
          drawPending = true;
          updateOverrideCount();
          return;
        }
        drawSettings();
      }

      /* The sheet: the list of groups beside one group's settings. Every
         group is rendered and one is shown; a search shows every match. */
      function drawSettings() {
        const body = doc.getElementById?.('settings-body');
        const nav = doc.getElementById?.('settings-group-nav');
        const select = doc.getElementById?.('settings-group-select');
        if (!body) return;
        drawPending = false;
        const groups = state.settingsSchema || [];
        const navItem = (id, title, count) => `<button type="button" class="settings-nav-link"
            data-settings-group-link="${escapeHtml(id)}" tabindex="-1"><span class="settings-nav-name">${
            escapeHtml(title)}</span><span class="settings-nav-count" data-group-count="${
            escapeHtml(id)}">${escapeHtml(count)}</span></button>`;
        if (nav) {
          nav.innerHTML = navItem(RECIPES, t('Recipes'), String(readRecipes().length || ''))
            + groups.map(group => navItem(group.id, groupTitle(group.name),
              groupCountText(group))).join('');
        }
        if (select) {
          select.innerHTML = `<option value="${RECIPES}" data-i18n="Recipes">Recipes</option>${
            groups.map(group => `<option value="${escapeHtml(group.id)}">${
              escapeHtml(groupTitle(group.name))}</option>`).join('')}`;
        }
        // A group's own extras (the year kept in step with the orbit) are
        // markup that stands under that group's heading; they are lifted
        // out before the groups are redrawn and put back after.
        const extras = [...(doc.querySelectorAll?.('[data-settings-extra]') || [])];
        extras.forEach(extra => body.parentElement?.appendChild?.(extra));
        body.innerHTML = groups.map(group => `
          <section class="settings-group" id="sg-${cssId(group.id)}"
                   data-settings-group="${escapeHtml(group.id)}"
                   data-layout-label="${escapeHtml(groupTitle(group.name))}"
                   aria-labelledby="sg-title-${cssId(group.id)}" hidden>
            <header class="settings-group-head">
              <h3 id="sg-title-${cssId(group.id)}">${escapeHtml(groupTitle(group.name))}</h3>
              <span class="settings-group-count">${group.fields.length}</span>
              <button type="button" class="text-btn settings-group-reset"
                      data-settings-reset-group="${escapeHtml(group.id)}" hidden data-i18n="Reset group">Reset group</button>
            </header>
            <div class="settings-fields">
              ${group.fields.map(renderSettingField).join('')}
            </div>
          </section>
        `).join('');
        extras.forEach(extra => {
          const head = body.querySelector?.(`[data-settings-group="${
            cssApi.escape(extra.dataset.settingsExtra)}"] > .settings-group-head`);
          head?.insertAdjacentElement?.('afterend', extra);
        });
        body.querySelectorAll('[data-setting]').forEach(control => {
          control.addEventListener('change', onSettingChange);
          control.addEventListener('input', onSettingChange);
        });
        body.querySelectorAll('[data-help]').forEach(disclosure => {
          disclosure.addEventListener('toggle', () => {
            if (disclosure.open) {
              state.settingsHelpOpen.add(disclosure.dataset.help);
            } else {
              state.settingsHelpOpen.delete(disclosure.dataset.help);
            }
          });
        });
        body.querySelectorAll('[data-demo-for]').forEach(button => {
          button.addEventListener('click', () =>
            showSettingDemo(button.dataset.demoFor));
        });
        body.querySelectorAll('[data-jump-setting]').forEach(button => {
          button.addEventListener('click', () =>
            revealSetting(button.dataset.jumpSetting, { clearSearch: true }));
        });
        body.querySelectorAll('[data-settings-reset-group]').forEach(button => {
          button.addEventListener('click', () =>
            resetGroup(button.dataset.settingsResetGroup));
        });
        nav?.querySelectorAll('[data-settings-group-link]').forEach(link => {
          link.addEventListener('click', () => {
            clearSearch();
            showGroup(link.dataset.settingsGroupLink);
          });
          link.addEventListener('keydown', onGroupKey);
        });
        if (select && select.dataset && !select.dataset.wired) {
          select.dataset.wired = 'true';
          select.addEventListener?.('change', () => {
            clearSearch();
            showGroup(select.value);
          });
        }
        applySettingsSearch();
        updateOverrideCount();
      }

      /* The group on screen: the remembered one if the schema still has it,
         else the planet, else the first. */
      function currentGroup() {
        const groups = state.settingsSchema || [];
        const wanted = state.settingsGroup;
        if (wanted === RECIPES) return RECIPES;
        if (groups.some(group => group.id === wanted)) return wanted;
        return (groups.find(group => group.id === FIRST_GROUP) || groups[0])?.id || RECIPES;
      }

      function isSearching() {
        return Boolean(changedOnly?.checked || String(doc.getElementById?.('settings-search')?.value || '').trim());
      }

      function clearSearch() {
        const search = doc.getElementById?.('settings-search');
        if (search && isSearching()) {
          if (changedOnly) changedOnly.checked = false;
          search.value = '';
          applySettingsSearch();
        }
      }

      /* Show one group, or Recipes. The list marks it; the pane starts at
         its top unless the same group is only being redrawn. While a search
         runs every group with a match stays shown and none is marked. */
      function showGroup(id, options = {}) {
        flushSettings();
        const groups = state.settingsSchema || [];
        const target = id === RECIPES || groups.some(group => group.id === id)
          ? id : currentGroup();
        const changed = state.settingsGroup !== target;
        state.settingsGroup = target;
        const searching = isSearching();
        doc.querySelectorAll?.('#settings-body [data-settings-group]')?.forEach?.(section => {
          if (!searching) section.hidden = section.dataset.settingsGroup !== target;
        });
        const recipes = doc.getElementById?.('settings-recipes');
        if (recipes) recipes.hidden = searching || target !== RECIPES;
        // Extras stand inside their group; a search shows rows only.
        doc.querySelectorAll?.('[data-settings-extra]')?.forEach?.(extra => {
          extra.hidden = searching || extra.dataset.settingsExtra !== target;
        });
        doc.querySelectorAll?.('#settings-group-nav [data-settings-group-link]')?.forEach?.(link => {
          const mine = link.dataset.settingsGroupLink === target;
          if (mine && !searching) link.setAttribute('aria-current', 'true');
          else link.removeAttribute('aria-current');
          link.tabIndex = mine ? 0 : -1;
        });
        const select = doc.getElementById?.('settings-group-select');
        if (select && select.value !== target) select.value = target;
        if (changed && !options.keepScroll) {
          const pane = doc.getElementById?.('settings-body')?.closest?.('.advanced-pane');
          if (pane) pane.scrollTop = 0;
        }
        if (options.remember !== false) {
          try { storage.setItem?.(GROUP_KEY, target); } catch (_error) {
            // The group holds for the session.
          }
        }
        if (options.focus) {
          doc.querySelector?.(`#settings-group-nav [data-settings-group-link="${
            cssApi.escape(target)}"]`)?.focus?.();
        }
        context.onGroupShown?.(target);
        return target;
      }

      function onGroupKey(event) {
        const links = [...(doc.querySelectorAll?.('#settings-group-nav [data-settings-group-link]') || [])];
        const index = links.indexOf(event.currentTarget);
        const next = {
          ArrowDown: links[index + 1], ArrowUp: links[index - 1],
          Home: links[0], End: links[links.length - 1],
        }[event.key];
        if (!next) return;
        event.preventDefault?.();
        clearSearch();
        showGroup(next.dataset.settingsGroupLink, { focus: true });
      }

      /* Every setting of one group back to what the preset asks for: one
         step of Undo. */
      function resetGroup(id) {
        const group = (state.settingsSchema || []).find(item => item.id === id);
        if (!group) return [];
        const names = group.fields.map(field => field.name).filter(name =>
          String(state.settingsValues[name]) !== String(state.settingsBaseline[name]));
        if (!names.length) return names;
        noteChange(t('resetting {group}', { group: groupTitle(group.name) }));
        names.forEach(name => { state.settingsValues[name] = state.settingsBaseline[name]; });
        renderSettings();
        names.forEach(name => tellChange(name, state.settingsValues[name]));
        if (state.settingsHelpMeta) scheduleSettingsHelpRefresh();
        return names;
      }

      /* ---- the rules of the world, kept as named sets ---------------- */

      function rulesFields() {
        return (state.settingsSchema || []).find(group => group.id === RULES_GROUP)?.fields || [];
      }

      function currentRules() {
        const rules = {};
        rulesFields().forEach(field => { rules[field.name] = state.settingsValues[field.name]; });
        return rules;
      }

      function ruleSets() {
        try {
          const list = JSON.parse(storage.getItem?.(RULES_KEY) || '[]');
          return Array.isArray(list) ? list.filter(set => set && typeof set === 'object'
            && cleanRulesName(set.name) && set.rules && typeof set.rules === 'object') : [];
        } catch (_error) {
          return [];
        }
      }

      function writeRuleSets(list) {
        try {
          storage.setItem?.(RULES_KEY, JSON.stringify(list.slice(0, RULES_LIMIT)));
          return true;
        } catch (_error) {
          return false;
        }
      }

      function setRulesStatus(message) {
        const status = doc.getElementById?.('rules-preset-status');
        if (status) status.textContent = message;
      }

      /* Earth's rules: every rule's own default, which is Earth's (its
         multipliers are Earth's 1, its lines Earth's own; world/config.py). */
      function earthRules() {
        const rules = {};
        rulesFields().forEach((field) => {
          const value = field.type === 'int' ? parseInt(field.value, 10)
            : field.type === 'float' ? parseFloat(field.value) : field.value;
          if (value !== undefined && !Number.isNaN(value)) rules[field.name] = value;
        });
        return rules;
      }

      /* Which rules on the sheet differ from Earth's, by name. */
      function rulesOffEarth() {
        const earth = earthRules();
        return Object.entries(currentRules())
          .filter(([name, value]) => name in earth && String(value) !== String(earth[name]))
          .map(([name]) => name);
      }

      /* A line under the rules saying how far the sheet is from Earth's,
         and the button back to them only when there is somewhere to go. */
      function renderEarthNote() {
        const note = doc.getElementById?.('rules-earth-note');
        const button = doc.getElementById?.('btn-rules-earth');
        if (!rulesFields().length) return;
        const off = rulesOffEarth();
        if (button) button.disabled = !off.length;
        if (!note) return;
        note.textContent = !off.length
          ? t('These are Earth’s rules.')
          : off.length === 1
            ? t('One rule differs from Earth’s: {names}.', { names: settingLabel(off[0]) })
            : t('{count} rules differ from Earth’s: {names}.', {
              count: off.length, names: off.map(settingLabel).join(', ') });
      }

      /* Put Earth's rules back on the sheet: one step of Undo. */
      function useEarthRules() {
        const applied = applyValues(earthRules(), t('using Earth’s rules'));
        setRulesStatus(applied.length ? t('Using Earth’s rules.') : t('These are Earth’s rules.'));
        renderEarthNote();
        return applied;
      }

      function renderRuleSets(selected = '') {
        renderEarthNote();
        const select = doc.getElementById?.('rules-preset-select');
        if (!select) return;
        const sets = ruleSets();
        const wanted = selected || select.value || '';
        select.innerHTML = sets.length
          ? sets.map(set => `<option value="${escapeHtml(set.name)}">${escapeHtml(set.name)}</option>`).join('')
          : `<option value="">${escapeHtml(t('No saved rules yet'))}</option>`;
        if (sets.some(set => set.name === wanted)) select.value = wanted;
        select.disabled = !sets.length;
        ['btn-rules-load', 'btn-rules-delete'].forEach(id => {
          const button = doc.getElementById?.(id);
          if (button) button.disabled = !sets.length;
        });
      }

      /* Save the sheet's rules under a name; the same name is replaced. */
      function saveRules(name) {
        const clean = cleanRulesName(name);
        if (!clean) {
          setRulesStatus(t('Name these rules first.'));
          return null;
        }
        if (!rulesFields().length) return null;
        const set = currentRulesDocument(clean);
        const others = ruleSets().filter(item => item.name.toLowerCase() !== clean.toLowerCase());
        if (!writeRuleSets([set, ...others])) {
          setRulesStatus(t('This browser could not keep the rules.'));
          return null;
        }
        renderRuleSets(clean);
        setRulesStatus(t('Saved the rules as “{name}”.', { name: clean }));
        return set;
      }

      /* Put a set's rules on the sheet: one step of Undo. ``alsoSkipped``
         names what an imported file held that the set could not keep. */
      function useRules(source, label, alsoSkipped = []) {
        const read = readRulesDocument(source, rulesFields());
        read.skipped = [...alsoSkipped, ...read.skipped];
        const applied = applyValues(read.rules, label || t('using the rules “{name}”', { name: read.name }));
        // A set saved with biomes of its own brings them; an older set keeps
        // the biomes on the sheet.
        if (read.custom_species) {
          const current = wildlife.get();
          const records = new Map(read.custom_species.filter(row => row?.id).map(row => [row.id, row]));
          for (const row of current.custom_species || []) records.set(row.id, row);
          wildlife.set({ ...current, custom_species: [...records.values()] });
        }
        if (read.biomes) setBiomes(read.biomes);
        const skipped = read.skipped.length
          ? ` ${t('Skipped {count} it does not know: {names}.', {
            count: read.skipped.length, names: read.skipped.join(', ') })}` : '';
        setRulesStatus(applied.length
          ? `${t('Using the rules “{name}”: {count} changed.', { name: read.name, count: applied.length })}${skipped}`
          : `${t('The rules “{name}” are already on the sheet.', { name: read.name })}${skipped}`);
        renderEarthNote();
        return { ...read, applied };
      }

      function selectedRuleSet() {
        const name = doc.getElementById?.('rules-preset-select')?.value || '';
        return ruleSets().find(set => set.name === name) || null;
      }

      function deleteRules(name) {
        const sets = ruleSets();
        const kept = sets.filter(set => set.name !== name);
        if (kept.length === sets.length) return false;
        writeRuleSets(kept);
        renderRuleSets();
        setRulesStatus(t('Deleted the rules “{name}”.', { name }));
        return true;
      }

      /* The sheet's rules as a small file anyone can import in Create. */
      function exportRules(name) {
        const clean = cleanRulesName(name) || t('My rules');
        const BlobClass = context.Blob || globalThis.Blob;
        const urlApi = context.URL || globalThis.URL;
        try {
          const text = JSON.stringify(currentRulesDocument(clean), null, 2);
          const url = urlApi.createObjectURL(new BlobClass([text], { type: 'application/json' }));
          const link = doc.createElement?.('a');
          link.href = url;
          link.download = `${clean.replace(/[^a-z0-9]+/gi, '-').replace(/^-+|-+$/g, '')
            .toLowerCase() || 'world-rules'}.cartovox-rules.json`;
          link.click?.();
          urlApi.revokeObjectURL?.(url);
          setRulesStatus(t('Exported the rules as “{name}”.', { name: clean }));
          return text;
        } catch (_error) {
          setRulesStatus(t('Could not start the download.'));
          return null;
        }
      }

      /* A rules file brought in: kept as a set and put on the sheet. */
      function importRules(text) {
        let read;
        try {
          read = readRulesDocument(text, rulesFields());
        } catch (_error) {
          setRulesStatus(t('That file is not a CartoVox rules file.'));
          return null;
        }
        const name = read.name || t('Imported rules');
        const set = rulesDocument(name, read.rules, read.biomes, read.custom_species);
        const others = ruleSets().filter(item => item.name.toLowerCase() !== name.toLowerCase());
        writeRuleSets([set, ...others]);
        renderRuleSets(name);
        return useRules(set, t('importing the rules “{name}”', { name }), read.skipped);
      }

      function installRulesControls() {
        const on = (id, type, handler) => {
          const element = doc.getElementById?.(id);
          if (!element?.addEventListener) return;
          element.addEventListener(type, handler);
          historyListeners.push([element, handler, type]);
        };
        const nameInput = () => doc.getElementById?.('rules-preset-name');
        on('btn-rules-save', 'click', () => saveRules(nameInput()?.value));
        on('btn-rules-earth', 'click', useEarthRules);
        // A rule moved on the sheet changes how far it is from Earth's.
        on('settings-body', 'input', (event) => {
          if (event.target?.dataset?.setting in earthRules()) renderEarthNote();
        });
        on('btn-rules-load', 'click', () => {
          const set = selectedRuleSet();
          if (set) useRules(set);
        });
        on('btn-rules-delete', 'click', () => {
          const set = selectedRuleSet();
          if (set) deleteRules(set.name);
        });
        on('btn-rules-export', 'click', () => exportRules(nameInput()?.value
          || selectedRuleSet()?.name));
        on('btn-rules-import', 'click', () => doc.getElementById?.('rules-preset-file')?.click?.());
        on('rules-preset-file', 'change', async event => {
          const file = event.target?.files?.[0];
          if (!file) return;
          importRules(await file.text());
          event.target.value = '';
        });
        on('btn-rules-code-make', 'click', makeRulesCode);
        on('btn-rules-code-use', 'click', () => useRulesCode(doc.getElementById?.('rules-code')?.value));
        const Biomes = globalThis.AtlasCustomBiomes;
        const host = doc.getElementById?.('custom-biomes-editor');
        if (Biomes && host && !biomeEditor) {
          biomeEditor = Biomes.createEditor({ host, escapeHtml, biomes: customBiomes.get(),
            species: signatureOptions(customBiomes.get()),
            onChange: list => customBiomes.set(list) });
        }
        renderRuleSets();
      }

      /* The sheet's rules and biomes as a code to paste into another copy
         of CartoVox (web/custom-biomes.js). */
      /* The clipboard may be refused (a browser's permission, a desktop
         web view): the code is already selected in its field, so say so
         rather than showing the browser's own English error. */
      async function copyCode(code) {
        try {
          const clipboard = globalThis.navigator?.clipboard;
          if (!clipboard?.writeText) return false;
          await clipboard.writeText(code);
          return true;
        } catch (_error) {
          return false;
        }
      }

      async function makeRulesCode() {
        const Biomes = globalThis.AtlasCustomBiomes;
        if (!Biomes || !rulesFields().length) return null;
        const name = cleanRulesName(doc.getElementById?.('rules-preset-name')?.value)
          || selectedRuleSet()?.name || t('My rules');
        try {
          const code = Biomes.encodeCode(currentRulesDocument(name));
          const field = doc.getElementById?.('rules-code');
          if (field) {
            field.value = code;
            field.select?.();
          }
          setRulesStatus(await copyCode(code)
            ? t('The rules code is copied.') : t('Select the code and copy it.'));
          return code;
        } catch (error) {
          setRulesStatus(error.message || t('Select the code and copy it.'));
          return null;
        }
      }

      /* A pasted code: kept as a set and put on the sheet, like a file. */
      function useRulesCode(code) {
        const Biomes = globalThis.AtlasCustomBiomes;
        if (!Biomes) return null;
        let document;
        try {
          document = Biomes.decodeCode(code);
        } catch (error) {
          setRulesStatus(error.message);
          return null;
        }
        return importRules(document);
      }

      /* One setting back to the preset's value, from the changed list. */
      function revertSetting(name) {
        if (state.settingsBaseline[name] === undefined) return false;
        if (String(state.settingsValues[name]) === String(state.settingsBaseline[name])) return false;
        noteChange(t('returning {setting} to its starting value', { setting: settingLabel(name) }));
        state.settingsValues[name] = state.settingsBaseline[name];
        if (doc.getElementById?.('settings-body')?.children?.length) renderSettings();
        else updateOverrideCount();
        tellChange(name, state.settingsValues[name]);
        if (state.settingsHelpMeta) scheduleSettingsHelpRefresh();
        return true;
      }

      /* What differs from the preset, in the sheet's order. */
      function changes() {
        const out = [];
        (state.settingsSchema || []).forEach(group => group.fields.forEach(field => {
          const value = state.settingsValues[field.name];
          const preset = state.settingsBaseline[field.name];
          if (preset === undefined || String(value) === String(preset)) return;
          out.push({
            name: field.name, label: settingLabel(field.name), group: group.id,
            groupTitle: groupTitle(group.name), preset, value,
            unit: state.settingsHelp?.[field.name]?.unit?.label || '',
            choices: field.choices || null,
            // What the setting reaches, from the measured help (empty until
            // it has loaded).
            affects: (state.settingsHelp?.[field.name]?.affects || []).map(item => item.name),
          });
        }));
        return out;
      }

      /* Show a setting's group, open its explanation, and mark it for a
         moment: where a "Works with" chip or a search result leads. */
      function revealSetting(name, options = {}) {
        flushSettings();
        const row = doc.querySelector?.(
          `[data-setting-row="${cssApi.escape(name)}"]`);
        if (!row) return false;
        if (row.hidden || options.clearSearch) clearSearch();
        const group = row.closest?.('[data-settings-group]');
        if (group) showGroup(group.dataset.settingsGroup);
        const help = row.querySelector?.('details.setting-help');
        if (help && !help.open && options.help !== false) help.open = true;
        row.scrollIntoView?.({ block: 'center', behavior: 'smooth' });
        row.classList.add('is-revealed');
        (context.setTimeout || setTimeout)(() => row.classList.remove('is-revealed'), 1800);
        row.querySelector?.('[data-setting]')?.focus?.({ preventScroll: true });
        return true;
      }

      /* "A search function in the advanced settings menu would be a massive
         help." Every word must appear somewhere in the setting's name, id,
         explanation, the systems it changes or the settings it works with. */
      function applySettingsSearch() {
        const input = doc.getElementById?.('settings-search');
        const count = doc.getElementById?.('settings-search-count');
        const body = doc.getElementById?.('settings-body');
        if (!input || !body) return;
        // A question (settings-questions.js) is one search word.
        const asked = globalThis.AtlasSettingsQuestions?.fields(state, input.value);
        const words = asked ? [asked] : String(input.value || '').toLowerCase()
          .split(/\s+/).filter(Boolean);
        const starts = words.map(word => new RegExp(`(^|[^\\p{L}\\p{N}])${
          String(word).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`, 'u'));
        const active = isSearching();
        let shown = 0;
        body.querySelectorAll('[data-setting-row]').forEach(row => {
          const text = row.dataset.search || '';
          const match = changedOnly?.checked ? row.classList.contains('dirty') : asked ? asked.has(row.dataset.settingRow)
            : starts.every(start => start.test(text));
          row.hidden = !match;
          if (match) shown += 1;
        });
        // A search reads across every group: each one with a match shows,
        // under its heading. Clearing it returns to the group that was open.
        body.querySelectorAll('[data-settings-group]').forEach(group => {
          const any = group.querySelector('[data-setting-row]:not([hidden])');
          if (active) group.hidden = !any;
        });
        body.classList.toggle('is-searching', active);
        doc.getElementById?.('settings-layout')?.classList?.toggle(
          'is-searching', active);
        showGroup(currentGroup(), { remember: false, keepScroll: true });
        if (count) {
          count.textContent = active
            ? (shown === 1 ? t('1 setting match') : t('{count} settings match', { count: shown })) : '';
        }
      }

      function cssId(value) {
        return String(value).toLowerCase().replace(/[^a-z0-9]+/g, '-');
      }

      function renderSettingChoiceOptions(choices, selectedValue) {
        return (choices || []).map(choice => {
          const value = typeof choice === 'string' ? choice : choice.value;
          // The schema's choice names are English; the catalogue says them.
          const label = typeof choice === 'string'
            ? choice : t(choice.label || choice.value);
          const selected = String(value) === String(selectedValue)
            ? ' selected' : '';
          return `<option value="${escapeHtml(value)}"${selected}>${
            escapeHtml(label)}</option>`;
        }).join('');
      }

      function fallbackSettingLabel(name) {
        const acronyms = {
          sst: 'SST', itcz: 'ITCZ', au: 'AU', json: 'JSON', koppen: 'Köppen',
        };
        const words = String(name || '').split('_').filter(Boolean)
          .map((word, index) => {
            if (acronyms[word]) return acronyms[word];
            if (word === 'n' && index === 0) return 'Number of';
            if (word === 'w' && index === 0) return '';
            if (word === 'min') return 'minimum';
            if (word === 'max') return 'maximum';
            return word;
          }).filter(Boolean);
        if (String(name || '').startsWith('w_')) words.push('weight');
        const label = words.join(' ');
        return label
          ? label[0].toUpperCase() + label.slice(1) : String(name || '');
      }

      function renderSettingField(field) {
        const value = state.settingsValues[field.name];
        const dirty = String(value)
          !== String(state.settingsBaseline[field.name]);
        const hasRange = field.min !== null && field.min !== undefined;
        const help = state.settingsHelp[field.name];
        const id = `set-${cssId(field.name)}`;
        let control = '';
        if (field.type === 'bool') {
          control = `<input type="checkbox" id="${id}" data-setting="${
            field.name}" data-type="bool" ${value ? 'checked' : ''}>`;
        } else if (field.type === 'int' || field.type === 'float') {
          const range = hasRange
            ? ` min="${field.min}" max="${field.max}"` : '';
          const step = field.type === 'int' ? '1'
            : globalThis.AtlasFormatting?.decimalStep(value, field.min) ?? 'any';
          control = `<input type="number" id="${id}" data-setting="${
            field.name}" data-type="${field.type}" value="${value}" step="${
            escapeHtml(step)}"${range}>`;
        } else if (field.type === 'str' && field.choices?.length) {
          control = `<select id="${id}" data-setting="${field.name}" data-type="str">${
            renderSettingChoiceOptions(field.choices, value)}</select>`;
        } else if (field.type === 'colour') {
          // A colour is picked from a well, not typed (the rings' colour).
          control = `<input type="color" id="${id}" data-setting="${
            field.name}" data-type="colour" value="${escapeHtml(value ?? '')}">`;
        } else {
          control = `<input type="text" id="${id}" data-setting="${
            field.name}" data-type="${field.type}" value="${
            value == null ? '' : escapeHtml(value)}">`;
        }
        const label = help?.label || fallbackSettingLabel(field.name);
        const unit = help?.unit?.label;
        const showUnit = unit
          && !['on/off', 'choice', 'text', 'dimensionless'].includes(unit);
        const unitMarkup = showUnit
          ? `<span class="setting-unit">${escapeHtml(unit)}</span>` : '';
        const limit = hasRange
          ? `<span class="setting-range">${escapeHtml(field.min)} – ${
            escapeHtml(field.max)}</span>` : '';
        /* The hover line only: a setting whose name, unit and range say
           what it does has none, so it carries no mark. The full definition
           is in the disclosure below and in search. */
        const summary = help?.hint || '';
        const source = settingSourceText(field.name);
        return `
          <div class="setting-row ${dirty ? 'dirty' : ''} ${
            help ? `cost-${help.cost.id}` : ''}"
               data-setting-row="${escapeHtml(field.name)}"
               data-search="${escapeHtml(settingSearchText(field, label, help))}">
            <label class="setting-meta" for="${id}">
              <span class="setting-name">${escapeHtml(label)}${
                unitMarkup}${limit}</span>
              ${summary ? `<span class="setting-note">${
                escapeHtml(summary)}</span>` : ''}
              <span class="setting-source" data-source="${
                escapeHtml(field.name)}"${source ? '' : ' hidden'}>${escapeHtml(source)}</span>
            </label>
            ${control}
              <div class="setting-warnings" data-warnings="${field.name}">${
                renderSettingWarnings(help)}</div>
            ${renderSettingHelp(field, help)}
          </div>`;
      }

      /* Who set a value: "Set in Advanced" once the author has moved it,
         else the land shape, planet or brief choice it starts from. A value
         nothing set (CartoVox's own default) says nothing. */
      /* Who set a field, as POST /api/config wrote it: interface text
         (world/composition.py) said in the reader's language at display,
         so a language switch needs no new request. */
      function sourceText(name) {
        const source = state.settingsSources?.[name];
        if (!source) return '';
        return (globalThis.AtlasInterfaceLanguage?.sayAll?.(source) ?? source).text || '';
      }

      function settingSourceText(name) {
        const baseline = state.settingsBaseline?.[name];
        if (baseline !== undefined
            && String(state.settingsValues?.[name]) !== String(baseline)) {
          return t('Set in Advanced');
        }
        const text = sourceText(name);
        return text ? text.charAt(0).toUpperCase() + text.slice(1) : '';
      }

      function settingSearchText(field, label, help) {
        return [
          label, field.name, field.name.replace(/_/g, ' '),
          help?.definition || field.note || '',
          ...(help?.affects || []).map(item => item.name),
          ...(help?.related || []).map(item => settingLabel(item.field)),
          // The reason a pair works together names the outcome ("the desert
          // levers", "the tides"), which is what an author searches for.
          ...(help?.related || []).filter(item => item.kind === 'interaction')
            .map(item => item.reason),
          help?.unit?.label || '',
          ...(help?.keywords || []),
        ].join(' ').toLowerCase();
      }

      function renderSettingRelated(help) {
        if (!help?.related?.length) return '';
        const reasons = new Map();
        help.related.forEach(item => {
          if (!reasons.has(item.reason)) reasons.set(item.reason, []);
          reasons.get(item.reason).push(item.field);
        });
        return `<div class="help-line help-related"><span class="help-label" data-i18n="Works with">Works with</span>${
          [...reasons.entries()].map(([reason, names]) => `
            <span class="setting-related-group">${names.map(name =>
              `<button type="button" class="affect-chip chip-link" data-jump-setting="${
                escapeHtml(name)}" title="${escapeHtml(reason)}">${
                escapeHtml(settingLabel(name))}</button>`).join('')}
              <small>${escapeHtml(reason)}</small></span>`).join('')}</div>`;
      }

      function renderSettingCostBadge(help) {
        if (!help) return '';
        return `<span class="setting-cost setting-cost-${help.cost.id}">${
          escapeHtml(help.cost.label)}</span>`;
      }

      function renderSettingHelp(field, help) {
        if (!help) return '';
        const open = state.settingsHelpOpen.has(field.name);
        // Shown in full only here, where the author asked for it; a
        // definition that is the hover line again adds nothing. It is said
        // in the interface language where the catalogue has it (the
        // authored definitions of world/setting_help.py), else in English.
        const full = help.definition || field.note || '';
        const definition = full && full !== help.hint ? full : '';
        const chips = help.affects.map(affect =>
          `<span class="affect-chip kind-${affect.kind}" title="${
            escapeHtml(affect.detail)}">${escapeHtml(affect.name)}</span>`
        ).join('');
        const negative = help.does_not_affect.length
          ? `<div class="help-line help-negative"><span class="help-label" data-i18n="Does not affect">Does not affect</span>
               ${help.does_not_affect.map(affect =>
                 `<span class="affect-chip chip-off">${
                   escapeHtml(affect.name)}</span>`).join('')}</div>`
          : '';
        return `
          <details class="setting-help" data-help="${field.name}" ${
            open ? 'open' : ''}>
            <summary>
              ${renderSettingCostBadge(help)}
              <span class="setting-help-toggle sr-only" data-i18n="What does this change?">What does this change?</span>
            </summary>
            <div class="setting-help-body">
              ${definition ? `<p class="help-definition" data-i18n="${
                escapeHtml(definition)}">${escapeHtml(definition)}</p>` : ''}
              <p class="help-cost">${escapeHtml(help.cost.detail)}</p>
              ${chips
                ? `<div class="help-line"><span class="help-label" data-i18n="Affects">Affects</span>${chips}</div>`
                : '<div class="help-line"><span class="help-label" data-i18n="Affects">Affects</span>'
                  + '<span class="affect-chip chip-off" data-i18n="nothing">nothing</span></div>'}
              ${negative}
              ${renderSettingRelated(help)}
              ${renderSettingProvenance(help)}
              <p class="help-prov help-id">${marked('Setting ID: {id}', { id: `<code>${escapeHtml(field.name)}</code>` })}</p>
              ${renderSettingDemoSlot(field)}
            </div>
          </details>`;
      }

      function renderSettingDemoSlot(field) {
        const previewable = (state.settingsHelpMeta || {}).previewable || [];
        if (!previewable.includes(field.name)) return '';
        return `<div class="setting-demo" data-demo="${field.name}">
                  <button type="button" class="text-btn demo-btn"
                          data-demo-for="${field.name}" data-i18n="Show me what this does">Show me what this does</button>
                </div>`;
      }

      async function showSettingDemo(name) {
        const slot = doc.querySelector?.(`[data-demo="${name}"]`);
        if (!slot) return;
        slot.innerHTML = '<p class="help-prov" data-i18n="Working it out…">Working it out…</p>';
        const value = state.settingsValues[name];
        const params = new URLSearchParams({
          field: name,
          preset: state.settingsPreset || 'balanced',
        });
        if (value !== undefined && value !== null) {
          params.set('value', String(value));
        }
        try {
          const res = await fetch(`/api/setting-preview?${params}`);
          const data = await res.json();
          slot.innerHTML = data.available
            ? renderSettingChart(data)
            : `<p class="help-prov">${escapeHtml(data.why_not || '')}</p>`;
        } catch (error) {
          slot.innerHTML = `<p class="help-prov">${
            escapeHtml(t('Could not work that out: {error}', { error: String(error) }))}</p>`;
        }
      }

      function renderSettingChart(data) {
        const width = 300;
        const height = 92;
        const pad = 4;
        const all = data.series.flatMap(series => series.y);
        const low = Math.min(...all);
        const high = Math.max(...all);
        const span = (high - low) || 1;
        const count = data.x.length;
        const path = values => values.map((value, index) => {
          const x = pad + (index / (count - 1)) * (width - 2 * pad);
          const y = height - pad
            - ((value - low) / span) * (height - 2 * pad);
          return `${index ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`;
        }).join('');
        const lines = data.series.map(series =>
          `<path d="${path(series.y)}" class="demo-line demo-${
            series.role}" fill="none"/>`).join('');
        const legend = data.series.map(series =>
          `<span class="demo-key demo-${series.role}">${
            escapeHtml(series.label)}</span>`).join('');
        const axis = `${escapeHtml(data.x[0])} → ${
          escapeHtml(data.x[count - 1])} ${escapeHtml(data.x_label)}`;
        return `
          <figure class="setting-chart">
            <figcaption>${escapeHtml(data.title)}</figcaption>
            <svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" role="img"
                 aria-label="${escapeHtml(data.title)}">${lines}</svg>
            <div class="demo-scale">
              <span>${escapeHtml(t('top {value} {unit}', { value: decimalText(unsignedZero(high.toFixed(1))), unit: data.y_label }))}</span>
              <span>${escapeHtml(axis)}</span>
              <span>${escapeHtml(t('bottom {value}', { value: decimalText(unsignedZero(low.toFixed(1))) }))}</span>
            </div>
            <div class="demo-legend">${legend}</div>
            <p class="demo-source">${escapeHtml(data.source || '')}</p>
            ${data.caveat
              ? `<p class="demo-source demo-caveat">${
                escapeHtml(data.caveat)}</p>` : ''}
          </figure>`;
      }

      function renderSettingWarnings(help) {
        if (!help || !help.warnings.length) return '';
        return help.warnings.map(warning =>
          `<p class="help-warning warn-${warning.kind}">${
            escapeHtml(warning.text)}</p>`).join('');
      }

      function renderSettingProvenance(help) {
        if (!help.provenance) return '';
        return `<p class="help-prov" data-prov="${help.field}">${
          settingProvenanceText(help)}</p>`;
      }

      function settingProvenanceText(help) {
        const provenance = help.provenance;
        const live = state.settingsValues[help.field];
        const changed = live !== undefined
          && String(live) !== String(provenance.preset);
        /* Where the starting value came from, when a land shape, planet or
           brief choice set it (POST /api/config). */
        const source = sourceText(help.field);
        if (source) {
          const start = `<strong>${escapeHtml(String(provenance.preset))}</strong>`;
          return changed
            ? marked('You changed this to {value}. It starts at {start}, {source}.', {
              value: `<strong>${escapeHtml(String(live))}</strong>`, start, source: escapeHtml(source) })
            : marked('Starts at {start}, {source}; the built-in default is {default}.', {
              start, source: escapeHtml(source), default: escapeHtml(String(provenance.default)) });
        }
        if (changed) {
          return provenance.from_preset
            ? marked('You changed this to {value}. The starting value was {start}.', {
              value: `<strong>${escapeHtml(String(live))}</strong>`, start: escapeHtml(String(provenance.preset)) })
            : marked('You changed this to {value}. The default is {default}.', {
              value: `<strong>${escapeHtml(String(live))}</strong>`, default: escapeHtml(String(provenance.default)) });
        }
        if (provenance.from_preset) {
          return marked('Starts at {start}; the built-in default is {default}.', {
            start: `<strong>${escapeHtml(String(provenance.preset))}</strong>`,
            default: escapeHtml(String(provenance.default)) });
        }
        return escapeHtml(t('This is the built-in default.'));
      }

      function refreshSettingHelpBlocks() {
        const body = doc.getElementById?.('settings-body');
        if (!body) return;
        body.querySelectorAll('[data-warnings]').forEach(node => {
          node.innerHTML = renderSettingWarnings(
            state.settingsHelp[node.dataset.warnings]);
        });
        body.querySelectorAll('[data-setting-row]').forEach(node => {
          const help = state.settingsHelp[node.dataset.settingRow];
          if (!help) return;
          node.className = node.className.replace(/\bcost-\S+/g, '').trim()
            + ` cost-${help.cost.id}`;
        });
      }

      function clampSetting(input) {
        if (input.type !== 'number') return null;
        const low = input.min === '' ? null : parseFloat(input.min);
        const high = input.max === '' ? null : parseFloat(input.max);
        const value = parseFloat(input.value);
        if (!Number.isFinite(value)) return null;
        let output = value;
        if (low !== null && value < low) output = low;
        if (high !== null && value > high) output = high;
        if (output === value) {
          input.classList.remove('out-of-range');
          return null;
        }
        input.value = output;
        input.classList.add('out-of-range');
        schedule(() => input.classList.remove('out-of-range'), 900);
        return output;
      }

      function onSettingChange(event) {
        const control = event.target;
        const name = control.dataset.setting;
        const type = control.dataset.type;
        if (event.type === 'change') clampSetting(control);
        let value;
        if (type === 'bool') value = !!control.checked;
        else if (type === 'int') value = parseInt(control.value, 10);
        else if (type === 'float') value = parseFloat(control.value);
        else value = control.value;
        state.settingsValues[name] = value;
        // The Creation checklist sends its own fields here too, and those sit
        // in a label.checklist-field, not a .setting-row: Delta V1 threw
        // "Cannot read properties of null (reading 'classList')" on every
        // change made in the checklist.
        control.closest?.('.setting-row, .checklist-field')?.classList.toggle('dirty',
          String(value) !== String(state.settingsBaseline[name]));
        refreshSettingRowHelp(name);
        noteChange(t('changing {setting}', { setting: settingLabel(name) }));
        if (event.type === 'change') keepYearInStep(name);
        updateOverrideCount();
        tellChange(name, value);
        if (state.settingsHelpMeta && isSettingsGate(name)) {
          scheduleSettingsHelpRefresh();
        }
      }

      /* "If I set the planet orbits to 1.31, then days would be set to 511."
         The year is its own setting, so moving the orbit, the star's mass or
         the day length used to leave a calendar the orbit could not have.
         While "Keep the year in step" is on (the default) the year follows
         Kepler's law in local days; typing a year yourself turns it off. */
      // Kepler's year, one formula for every Star and orbit panel
      // (celestial-settings.js; loaded after this module, read when used).
      function keplerLocalDays(values) {
        const Celestial = typeof module !== 'undefined' && module.exports
          ? require('./celestial-settings.js') : globalThis.AtlasCelestialSettings;
        return Celestial.keplerLocalDays(values);
      }

      function yearLinked() {
        const box = doc.getElementById?.('settings-link-year');
        return box ? Boolean(box.checked) : true;
      }

      function keepYearInStep(name) {
        if (name === 'year_length_days') {
          const box = doc.getElementById?.('settings-link-year');
          if (box && box.checked) {
            box.checked = false;
            announceLink(t('Year length is yours now; it no longer follows the orbit.'));
          }
          return;
        }
        if (!['orbital_distance_au', 'star_mass_solar', 'day_length_hours']
          .includes(name) || !yearLinked()) return;
        // The year control's limits are read from the sheet.
        flushSettings();
        const days = keplerLocalDays(state.settingsValues);
        if (days === null || state.settingsValues.year_length_days === undefined) return;
        const control = doc.querySelector?.('[data-setting="year_length_days"]');
        const min = Number(control?.min);
        const max = Number(control?.max);
        let next = days;
        if (Number.isFinite(min) && control?.min !== '') next = Math.max(min, next);
        if (Number.isFinite(max) && control?.max !== '') next = Math.min(max, next);
        if (String(next) === String(state.settingsValues.year_length_days)) return;
        noteChange(t('keeping the year in step with the orbit'));
        state.settingsValues.year_length_days = next;
        if (control) {
          control.value = String(next);
          control.step = globalThis.AtlasFormatting?.decimalStep(next, control.min) ?? 'any';
          control.closest('.setting-row')?.classList.toggle('dirty',
            String(next) !== String(state.settingsBaseline.year_length_days));
        }
        tellChange('year_length_days', next);
        announceLink(t('Year length set to {days} local days to match the orbit.', { days: Number(next.toFixed(3)) })
          + (next !== days ? ` ${t('(clamped to its range)')}` : ''));
      }

      function announceLink(message) {
        const note = doc.getElementById?.('settings-link-year-note');
        if (note) note.textContent = message;
      }

      function refreshSettingRowHelp(name) {
        const escaped = cssApi.escape(name);
        const sourceNode = doc.querySelector?.(`[data-source="${escaped}"]`);
        if (sourceNode) {
          const text = settingSourceText(name);
          sourceNode.textContent = text;
          sourceNode.hidden = !text;
        }
        const help = state.settingsHelp[name];
        if (!help) return;
        const provenance = doc.querySelector?.(`[data-prov="${escaped}"]`);
        if (provenance) provenance.innerHTML = settingProvenanceText(help);
        const demo = doc.querySelector?.(`[data-demo="${escaped}"]`);
        if (demo && demo.querySelector('svg')) {
          demo.innerHTML = `<button type="button" class="text-btn demo-btn"
                              data-demo-for="${name}" data-i18n="Show me what this does">Show me what this does</button>`;
          demo.querySelector('button').addEventListener(
            'click', () => showSettingDemo(name));
        }
      }

      function isSettingsGate(name) {
        const help = state.settingsHelp[name];
        return !!(help && help.warnings.some(
          warning => warning.kind === 'gate'));
      }

      function scheduleSettingsHelpRefresh() {
        cancel(settingsHelpTimer);
        settingsHelpTimer = schedule(
          () => loadSettingsHelp({ inPlace: true }), 200);
      }

      /* Write a group of settings from outside the sheet — a thesis cue, or
         anything else that names Advanced fields. A name the loaded schema
         does not know is refused rather than stored, because an unknown key
         would count as an override, travel in the recipe and never reach a
         control the author could see or undo. */
      function applyValues(values, label = '') {
        const applied = [];
        Object.entries(values || {}).forEach(([name, value]) => {
          if (state.settingsBaseline[name] === undefined) return;
          state.settingsValues[name] = value;
          applied.push(name);
        });
        if (!applied.length) return applied;
        noteChange(label || (applied.length === 1 ? t('changing {setting}', { setting: settingLabel(applied[0]) })
          : t('applying {count} settings', { count: applied.length })));
        if (doc.getElementById?.('settings-body')?.children?.length) {
          renderSettings();
        } else {
          updateOverrideCount();
        }
        applied.forEach(name => tellChange(name,
          state.settingsValues[name]));
        return applied;
      }

      function updateOverrideCount() {
        const count = Object.keys(collectSettingsOverrides()).length;
        const status = doc.getElementById?.('settings-override-count');
        if (status) {
          const drawn = state.terrainImportUpload?.drawn;
          status.textContent = state.terrainImportUpload
            ? (!count
              ? (drawn ? t('Drawn terrain will apply to the next generate.')
                : t('Imported terrain will apply to the next generate.'))
              : count === 1
                ? (drawn ? t('Drawn terrain plus 1 setting override will apply to the next generate.')
                  : t('Imported terrain plus 1 setting override will apply to the next generate.'))
                : (drawn ? t('Drawn terrain plus {count} setting overrides will apply to the next generate.', { count })
                  : t('Imported terrain plus {count} setting overrides will apply to the next generate.', { count })))
            : count
              ? (count === 1 ? t('1 override will apply to the next generate.')
                : t('{count} overrides will apply to the next generate.', { count }))
              : t('No overrides — using starting values.');
        }
        // The index entry's word: the preset's, or how many differ from it.
        const badge = doc.getElementById?.('advanced-settings-count');
        if (badge) {
          const fields = (state.settingsSchema || []).reduce((total, group) => total + group.fields.length, 0);
          const fromStory = globalThis.AtlasCreateBriefControls?.count(doc, 'advanced');
          const total = fields ? t('{count} settings, searchable', { count: fields }) : t('Search settings');
          const changed = fromStory ? t('{count} from your story', { count: fromStory })
            : count ? t('{count} changed', { count }) : '';
          const text = [total, changed].filter(Boolean).join(' · ');
          if (badge.textContent !== text) badge.textContent = text;
          // The brief's reading counts the changes; the words now also hold
          // the field total, so the number travels on its own.
          if (badge.dataset) badge.dataset.changed = String(count || 0);
        }
        (state.settingsSchema || []).forEach(group => {
          const changed = changedIn(group);
          const id = cssApi.escape(group.id);
          const slot = doc.querySelector?.(`#settings-group-nav [data-group-count="${id}"]`);
          if (slot) {
            const text = changed ? t('{count} changed', { count: changed }) : String(group.fields.length);
            if (slot.textContent !== text) slot.textContent = text;
            slot.classList?.toggle('is-changed', Boolean(changed));
          }
          const reset = doc.querySelector?.(`#settings-body [data-settings-reset-group="${id}"]`);
          if (reset) reset.hidden = !changed;
        });
        trackHistory();
        queueSettingsDraft();
        renderResolvedSettings();
        renderCreateContractInputs();
        context.onOverridesChanged?.();
      }

      function renderResolvedSettings() {
        const host = doc.getElementById?.('settings-resolved');
        if (!host) return;
        const help = state.settingsHelp || {};
        if (!Object.keys(help).length) {
          host.innerHTML = '';
          return;
        }
        const overrides = collectSettingsOverrides();
        const names = Object.keys(overrides);
        const fromPreset = Object.values(help).filter(field =>
          field.provenance && field.provenance.from_preset
          && !names.includes(field.field));
        const costs = {};
        names.forEach(name => {
          const record = help[name];
          if (!record) return;
          costs[record.cost.id] = (costs[record.cost.id] || 0) + 1;
        });
        const inert = names.filter(name =>
          (help[name] || {}).cost && help[name].cost.id === 'none');
        const ignored = names.filter(name =>
          (help[name] || {}).warnings
          && help[name].warnings.some(warning => warning.kind === 'ignored'));
        const rows = [];
        // Each count stands in bold where its sentence puts it.
        const counted = (message, count, values = {}) => Object.entries(values).reduce(
          (text, [name, value]) => text.replace(`{${name}}`, escapeHtml(value)),
          escapeHtml(t(message))).replace('{count}', `<strong>${count}</strong>`);
        rows.push(`<li>${counted('{count} set by the land shape, planet type or brief', fromPreset.length)}</li>`);
        rows.push(`<li>${counted('{count} changed by you', names.length)}</li>`);
        if (costs.deep) {
          rows.push(`<li class="resolved-deep">${counted('{count} of yours reach the physical simulation — a full rebuild', costs.deep)}</li>`);
        }
        if (costs.late) {
          rows.push(`<li>${counted('{count} move people and places only', costs.late)}</li>`);
        }
        if (costs.presentation || costs.narrative) {
          rows.push(`<li>${counted('{count} change only how the world is drawn or written',
            (costs.presentation || 0) + (costs.narrative || 0))}</li>`);
        }
        if (ignored.length) {
          rows.push(`<li class="resolved-warn">${counted(ignored.length === 1
            ? '{count} of yours is switched off by another setting: {settings}'
            : '{count} of yours are switched off by another setting: {settings}',
          ignored.length, { settings: ignored.join(', ') })}</li>`);
        }
        if (inert.length) {
          rows.push(`<li class="resolved-warn">${counted(inert.length === 1
            ? '{count} of yours does nothing at all: {settings}'
            : '{count} of yours do nothing at all: {settings}',
          inert.length, { settings: inert.join(', ') })}</li>`);
        }
        host.innerHTML = `<h4 data-i18n="Resolved settings">Resolved settings</h4><ul>${
          rows.join('')}</ul>`;
      }

      function dispose() {
        if (settingsHelpTimer) cancel(settingsHelpTimer);
        settingsHelpTimer = null;
        if (rebaseTimer) cancel(rebaseTimer);
        rebaseTimer = null;
        for (const [button, handler, type] of historyListeners.splice(0)) {
          button.removeEventListener?.(type || 'click', handler);
        }
      }

      return Object.freeze({
        loadSettingsSchema,
        rebase,
        loadSettingsHelp,
        renderSettings,
        flushSettings,
        cssId,
        renderSettingChoiceOptions,
        fallbackSettingLabel,
        renderSettingField,
        renderSettingCostBadge,
        renderSettingHelp,
        renderSettingDemoSlot,
        showSettingDemo,
        renderSettingChart,
        renderSettingWarnings,
        renderSettingProvenance,
        settingProvenanceText,
        refreshSettingHelpBlocks,
        clampSetting,
        onSettingChange,
        refreshSettingRowHelp,
        isSettingsGate,
        scheduleSettingsHelpRefresh,
        updateOverrideCount,
        applyValues,
        renderResolvedSettings,
        revealSetting,
        showGroup,
        currentGroup,
        resetGroup,
        ruleSets,
        saveRules,
        useRules,
        useEarthRules,
        rulesOffEarth,
        deleteRules,
        exportRules,
        importRules,
        makeRulesCode,
        useRulesCode,
        revertSetting,
        changes,
        groupTitle,
        noteChange,
        keepYearInStep,
        noteSettingChange: name => noteChange(t('changing {setting}', { setting: settingLabel(name) })),
        undo: () => stepHistory('undo'),
        redo: () => stepHistory('redo'),
        historyState: () => ({ undo: history.undo.map(step => step.label), redo: history.redo.map(step => step.label) }),
        dispose,
      });
    }

    return { create, rulesDocument, readRulesDocument, RULES_GROUP };
  }));
