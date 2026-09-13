/* Atlas Studio Advanced Settings schema, help, rendering, and input lifecycle. */
(function attachAtlasAdvancedSettings(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAdvancedSettings = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function advancedSettingsModule() {
    'use strict';

    const OPEN_GROUPS_KEY = 'atlasStudio.openSettingsGroups';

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
      const cssApi = context.CSS || { escape: value => String(value) };
      const schedule = context.setTimeout || setTimeout;
      const cancel = context.clearTimeout || clearTimeout;
      const collectSettingsOverrides = context.collectSettingsOverrides
        || (() => ({}));
      const readRecipes = context.readRecipes || (() => []);
      const queueSettingsDraft = context.queueSettingsDraft || (() => {});
      const renderCreateContractInputs = context.renderCreateContractInputs
        || (() => {});
      let settingsHelpTimer = null;

      state.settingsSchema = [];
      state.settingsValues = {};
      state.settingsBaseline = {};
      state.settingsPreset = null;
      state.settingsHelp = {};
      state.settingsHelpMeta = null;
      state.settingsHelpOpen = new Set();
      state.settingsGroupOpen = new Set();
      try {
        state.settingsGroupOpen = new Set(JSON.parse(
          storage.getItem?.(OPEN_GROUPS_KEY) || '[]'));
      } catch (_error) {
        // Use the compact default when storage is unavailable.
      }

      async function loadSettingsSchema(options = {}) {
        const body = doc.getElementById?.('settings-body');
        try {
          // The picker can name a saved recipe. Resolve it to the recipe's
          // real preset before asking the server for that preset's schema.
          const selected = elements.headerPresetSelect?.value || '';
          const recipe = selected
            ? readRecipes().find(entry => entry.id === selected) : null;
          const preset = (recipe ? recipe.preset : selected)
            || state.activePreset || 'balanced';
          const res = await fetch(`/api/config?preset=${
            encodeURIComponent(preset)}`);
          const data = await res.json();
          state.settingsSchema = data.groups || [];
          state.settingsBaseline = {};
          const reset = !!options.reset
            || (state.settingsPreset !== null
              && state.settingsPreset !== preset);
          if (reset) state.settingsValues = {};
          state.settingsSchema.forEach(group => group.fields.forEach(field => {
            if (reset || state.settingsValues[field.name] === undefined) {
              state.settingsValues[field.name] = field.value;
            }
            state.settingsBaseline[field.name] = field.value;
          }));
          if (options.values) {
            Object.entries(options.values).forEach(([key, value]) => {
              if (state.settingsBaseline[key] !== undefined) {
                state.settingsValues[key] = value;
              }
            });
          }
          state.settingsPreset = preset;
          renderSettings();
          // Help is larger than the schema. Let controls become usable while
          // their measured explanations continue loading.
          loadSettingsHelp();
        } catch (error) {
          if (body) {
            body.innerHTML = '<div class="empty-state"><p>'
              + `Could not load settings: ${escapeHtml(String(error))}`
              + '</p></div>';
          }
        }
      }

      async function loadSettingsHelp(options = {}) {
        const preset = state.settingsPreset || 'balanced';
        try {
          const res = await fetch('/api/settings-help', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              preset,
              values: state.settingsValues || {},
            }),
          });
          if (!res.ok) return;
          const data = await res.json();
          const byField = {};
          (data.groups || []).forEach(group => {
            (group.fields || []).forEach(field => {
              byField[field.field] = field;
            });
          });
          state.settingsHelp = byField;
          state.settingsHelpMeta = data;
          if (options.inPlace) refreshSettingHelpBlocks();
          else renderSettings();
          updateOverrideCount();
        } catch (_error) {
          // An unexplained sheet is still usable; no blocking banner needed.
        }
      }

      function renderSettings() {
        const body = doc.getElementById?.('settings-body');
        const nav = doc.getElementById?.('settings-group-nav');
        if (!body) return;
        const groups = state.settingsSchema || [];
        /* Group names arrive as the config's own section banners, in
           capitals. The sheet reads them in sentence case. */
        const groupTitle = name => {
          const text = String(name || '').replace(/\b([A-Z]{3,})\b/g,
            word => word.charAt(0) + word.slice(1).toLowerCase());
          return text.charAt(0).toUpperCase() + text.slice(1);
        };
        if (nav) {
          nav.innerHTML = groups.map(group =>
            `<a href="#sg-${cssId(group.id)}" class="settings-nav-link">${
              escapeHtml(groupTitle(group.name))} <span>${group.fields.length}</span></a>`
          ).join('');
        }
        body.innerHTML = groups.map(group => `
          <details class="settings-group" id="sg-${cssId(group.id)}"
                   data-settings-group="${escapeHtml(group.id)}"
                   ${state.settingsGroupOpen.has(group.id) ? 'open' : ''}>
            <summary><h3>${escapeHtml(groupTitle(group.name))}</h3><span class="settings-group-count">${
              group.fields.length} options</span></summary>
            <div class="settings-fields">
              ${group.fields.map(renderSettingField).join('')}
            </div>
          </details>
        `).join('');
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
        body.querySelectorAll('[data-settings-group]').forEach(disclosure => {
          disclosure.addEventListener('toggle', () => {
            const id = disclosure.dataset.settingsGroup;
            if (disclosure.open) state.settingsGroupOpen.add(id);
            else state.settingsGroupOpen.delete(id);
            try {
              storage.setItem?.(OPEN_GROUPS_KEY,
                JSON.stringify(Array.from(state.settingsGroupOpen)));
            } catch (_error) {
              // Persistence is optional.
            }
          });
        });
        nav?.querySelectorAll('.settings-nav-link').forEach(link => {
          link.addEventListener('click', () => {
            const group = doc.querySelector?.(link.getAttribute('href'));
            if (group?.tagName === 'DETAILS') group.open = true;
          });
        });
        updateOverrideCount();
      }

      function cssId(value) {
        return String(value).toLowerCase().replace(/[^a-z0-9]+/g, '-');
      }

      function renderSettingChoiceOptions(choices, selectedValue) {
        return (choices || []).map(choice => {
          const value = typeof choice === 'string' ? choice : choice.value;
          const label = typeof choice === 'string'
            ? choice : (choice.label || choice.value);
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
          const step = help?.step ?? (field.type === 'int' ? '1' : 'any');
          control = `<input type="number" id="${id}" data-setting="${
            field.name}" data-type="${field.type}" value="${value}" step="${
            escapeHtml(step)}"${range}>`;
        } else if (field.type === 'str' && field.choices?.length) {
          control = `<select id="${id}" data-setting="${field.name}" data-type="str">${
            renderSettingChoiceOptions(field.choices, value)}</select>`;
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
        const summary = (help && help.definition) || field.note || '';
        return `
          <div class="setting-row ${dirty ? 'dirty' : ''} ${
            help ? `cost-${help.cost.id}` : ''}"
               data-setting-row="${field.name}">
            <label class="setting-meta" for="${id}">
              <span class="setting-name" title="Setting ID: ${
                escapeHtml(field.name)}">${escapeHtml(label)}${
                unitMarkup}${limit}</span>
              ${summary ? `<span class="setting-note">${
                escapeHtml(summary)}</span>` : ''}
            </label>
            ${control}
            ${renderSettingHelp(field, help)}
          </div>`;
      }

      function renderSettingCostBadge(help) {
        if (!help) return '';
        return `<span class="setting-cost setting-cost-${help.cost.id}"
                      title="${escapeHtml(help.cost.detail)}">${
          escapeHtml(help.cost.label)}</span>`;
      }

      function renderSettingHelp(field, help) {
        if (!help) return '';
        const open = state.settingsHelpOpen.has(field.name);
        const chips = help.affects.map(affect =>
          `<span class="affect-chip kind-${affect.kind}" title="${
            escapeHtml(affect.detail)}">${escapeHtml(affect.name)}</span>`
        ).join('');
        const negative = help.does_not_affect.length
          ? `<div class="help-line help-negative"><span class="help-label">Does not affect</span>
               ${help.does_not_affect.map(affect =>
                 `<span class="affect-chip chip-off">${
                   escapeHtml(affect.name)}</span>`).join('')}</div>`
          : '';
        return `
          <details class="setting-help" data-help="${field.name}" ${
            open ? 'open' : ''}>
            <summary>
              ${renderSettingCostBadge(help)}
              <span class="setting-help-toggle">What does this change?</span>
            </summary>
            <div class="setting-help-body">
              <p class="help-cost">${escapeHtml(help.cost.detail)}</p>
              ${chips
                ? `<div class="help-line"><span class="help-label">Affects</span>${chips}</div>`
                : '<div class="help-line"><span class="help-label">Affects</span>'
                  + '<span class="affect-chip chip-off">nothing</span></div>'}
              ${negative}
              <div class="setting-warnings" data-warnings="${field.name}">${
                renderSettingWarnings(help)}</div>
              ${renderSettingProvenance(help)}
              ${renderSettingDemoSlot(field)}
            </div>
          </details>`;
      }

      function renderSettingDemoSlot(field) {
        const previewable = (state.settingsHelpMeta || {}).previewable || [];
        if (!previewable.includes(field.name)) return '';
        return `<div class="setting-demo" data-demo="${field.name}">
                  <button type="button" class="text-btn demo-btn"
                          data-demo-for="${field.name}">Show me what this does</button>
                </div>`;
      }

      async function showSettingDemo(name) {
        const slot = doc.querySelector?.(`[data-demo="${name}"]`);
        if (!slot) return;
        slot.innerHTML = '<p class="help-prov">Working it out…</p>';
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
          slot.innerHTML = `<p class="help-prov">Could not work that out: ${
            escapeHtml(String(error))}</p>`;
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
              <span>top ${escapeHtml(high.toFixed(1))} ${escapeHtml(data.y_label)}</span>
              <span>${escapeHtml(axis)}</span>
              <span>bottom ${escapeHtml(low.toFixed(1))}</span>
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
        if (changed) {
          return `You changed this to <strong>${
            escapeHtml(String(live))}</strong>. `
            + (provenance.from_preset
              ? `The preset asked for ${
                escapeHtml(String(provenance.preset))}.`
              : `The default is ${
                escapeHtml(String(provenance.default))}.`);
        }
        if (provenance.from_preset) {
          return `The preset set this to <strong>${
            escapeHtml(String(provenance.preset))}</strong>; `
            + `the built-in default is ${
              escapeHtml(String(provenance.default))}.`;
        }
        return 'This is the built-in default.';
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
        control.closest('.setting-row').classList.toggle('dirty',
          String(value) !== String(state.settingsBaseline[name]));
        refreshSettingRowHelp(name);
        updateOverrideCount();
        context.onSettingChange?.(name, value);
        if (state.settingsHelpMeta && isSettingsGate(name)) {
          scheduleSettingsHelpRefresh();
        }
      }

      function refreshSettingRowHelp(name) {
        const help = state.settingsHelp[name];
        if (!help) return;
        const escaped = cssApi.escape(name);
        const provenance = doc.querySelector?.(`[data-prov="${escaped}"]`);
        if (provenance) provenance.innerHTML = settingProvenanceText(help);
        const demo = doc.querySelector?.(`[data-demo="${escaped}"]`);
        if (demo && demo.querySelector('svg')) {
          demo.innerHTML = `<button type="button" class="text-btn demo-btn"
                              data-demo-for="${name}">Show me what this does</button>`;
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
      function applyValues(values) {
        const applied = [];
        Object.entries(values || {}).forEach(([name, value]) => {
          if (state.settingsBaseline[name] === undefined) return;
          state.settingsValues[name] = value;
          applied.push(name);
        });
        if (!applied.length) return applied;
        if (doc.getElementById?.('settings-body')?.children?.length) {
          renderSettings();
        } else {
          updateOverrideCount();
        }
        applied.forEach(name => context.onSettingChange?.(name,
          state.settingsValues[name]));
        return applied;
      }

      function updateOverrideCount() {
        const count = Object.keys(collectSettingsOverrides()).length;
        const status = doc.getElementById?.('settings-override-count');
        if (status) {
          status.textContent = state.terrainImportUpload
            ? `${state.terrainImportUpload.drawn ? 'Drawn' : 'Imported'} terrain${
              count ? ` plus ${count} setting override${
              count === 1 ? '' : 's'}` : ''} will apply to the next generate.`
            : count
              ? `${count} override${count === 1 ? '' : 's'} will apply to the next generate.`
              : 'No overrides — using preset defaults.';
        }
        const badge = doc.getElementById?.('advanced-settings-count');
        if (badge) {
          badge.textContent = count ? String(count) : '';
          badge.hidden = !count;
        }
        queueSettingsDraft();
        renderResolvedSettings();
        renderCreateContractInputs();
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
        rows.push(`<li><strong>${fromPreset.length}</strong> set by the
                   ${escapeHtml(state.settingsPreset || 'balanced')} preset</li>`);
        rows.push(`<li><strong>${names.length}</strong> changed by you</li>`);
        if (costs.deep) {
          rows.push(`<li class="resolved-deep"><strong>${costs.deep}</strong> of yours
                     reach the physical simulation — a full rebuild</li>`);
        }
        if (costs.late) {
          rows.push(`<li><strong>${costs.late}</strong> move people and places only</li>`);
        }
        if (costs.presentation || costs.narrative) {
          rows.push(`<li><strong>${
            (costs.presentation || 0) + (costs.narrative || 0)}</strong>
                     change only how the world is drawn or written</li>`);
        }
        if (ignored.length) {
          rows.push(`<li class="resolved-warn"><strong>${ignored.length}</strong> of yours
                     ${ignored.length === 1 ? 'is' : 'are'} switched off by another
                     setting: ${ignored.map(escapeHtml).join(', ')}</li>`);
        }
        if (inert.length) {
          rows.push(`<li class="resolved-warn"><strong>${inert.length}</strong> of yours
                     ${inert.length === 1 ? 'does' : 'do'} nothing at all:
                     ${inert.map(escapeHtml).join(', ')}</li>`);
        }
        host.innerHTML = `<h4>Resolved settings</h4><ul>${
          rows.join('')}</ul>`;
      }

      function dispose() {
        if (settingsHelpTimer) cancel(settingsHelpTimer);
        settingsHelpTimer = null;
      }

      return Object.freeze({
        loadSettingsSchema,
        loadSettingsHelp,
        renderSettings,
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
        dispose,
      });
    }

    return { create };
  }));
