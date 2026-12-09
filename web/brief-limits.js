/* Guided Limits controls write the same rules used by search and saved worlds. */
(function(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasBriefLimits = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function() {
  const MODES = {must_have: 'Must have', prefer: 'Prefer', avoid: 'Avoid'};
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
  const words = rule => typeof rule === 'string' ? rule : rule?.rule || rule?.label || rule?.metric || '';
  const WEIGHTS = [[1,'Normal'],[2,'Important · 2×'],[3,'Strong · 3×'],[5,'Very strong · 5×'],[10,'Highest · 10×']];
  const weighted = (rule, weight) => Number(weight) > 1 ? {...rule, weight:Number(weight)} : rule;
  function weightOptions(weight = 1) {
    const rows = WEIGHTS.some(([value]) => value === Number(weight)) ? WEIGHTS : [...WEIGHTS,[Number(weight),`${weight}×`]];
    return rows.map(([value,label])=>`<option value="${value}" data-i18n="${escape(label)}" ${value===Number(weight)?'selected':''}>${escape(label)}</option>`).join('');
  }

  function rangeRule(metric, minimum, maximum) {
    const read = text => text === '' || text == null ? null : Number(text);
    const min = read(minimum), max = read(maximum);
    const integer = metric?.integer || ['major_continent_count', 'island_count', 'land_component_count'].includes(metric?.id);
    if (!metric || (min == null && max == null) || (metric.both && (min == null || max == null))) {
      throw Error(metric?.both ? t('Set both bounds for a continent range.') : t('Enter a minimum, a maximum, or both.'));
    }
    for (const value of [min, max]) {
      if (value == null) continue;
      if (!Number.isFinite(value) || value < metric.min || value > metric.max
          || (integer && !Number.isInteger(value))) {
        throw Error(t(integer ? 'Use {min}–{max}{unit}, in whole numbers.' : 'Use {min}–{max}{unit}.',
          { min: metric.min, max: metric.max, unit: metric.unit ? ' ' + metric.unit : '' }));
      }
    }
    if (min != null && max != null && min > max) throw Error(t('The minimum cannot exceed the maximum.'));
    if (metric.id === 'major_continent_count') {
      const rule = min === max ? `exactly ${min} major continents` : `${min} to ${max} major continents`;
      return {rule};
    }
    const unit = metric.unit ? ` ${metric.unit}` : '';
    const bounds = min != null && max != null ? `${min}–${max}${unit}`
      : min != null ? `at least ${min}${unit}` : `at most ${max}${unit}`;
    const label = `${metric.label}: ${bounds}`;
    const scale = metric.percent ? 100 : 1;
    return {rule: label, label, metric: metric.id,
      ...(min != null ? {min: min / scale} : {}), ...(max != null ? {max: max / scale} : {}),
      unit: metric.percent ? '%' : metric.unit ? ` ${metric.unit}` : ''};
  }

  function reviseRule(previous, label, metric, minimum, maximum) {
    const held = typeof previous==='string'?{rule:previous}:previous;
    if (held?.metric) {
      if (!metric) throw Error(t('This measurement is unavailable. Add a supported range check instead.'));
      const result = rangeRule(metric,minimum,maximum);
      if (!result.metric) Object.assign(result,{metric:metric.id,
        ...(minimum!==''?{min:Number(minimum)}:{}),...(maximum!==''?{max:Number(maximum)}:{}),unit:metric.unit || ''});
      let generated='';
      try { generated=rangeRule(metric,held.min==null?'':held.min*(metric.percent?100:1),held.max==null?'':held.max*(metric.percent?100:1)).rule; }
      catch (_) { /* Invalid imported bounds can still be repaired. */ }
      const automatic=label.trim()===words(held) && words(held)===generated;
      if (label.trim() && !automatic) result.rule=result.label=label.trim().slice(0,2000);
      if (held.weight!=null) result.weight=held.weight;
      return result;
    }
    if (!label.trim()) throw Error(t('Write a request before saving the check.'));
    return {...held,rule:label.trim().slice(0,2000),...(held?.label?{label:label.trim().slice(0,2000)}:{})};
  }

  function create({document: doc, read, write, loadCatalog, refreshReading}) {
    const node = id => doc.getElementById?.(id);
    let catalog = null, loading = null, initialized = false;
    let checks = [];
    const listeners = [];
    function status(text, error = false) {
      const host = node('brief-limits-status');
      if (host) { host.textContent = t(text); host.classList?.toggle('is-error', error); }
    }
    function listen(id, event, action) {
      const element = node(id); if (!element) return;
      element.addEventListener(event, action); listeners.push(() => element.removeEventListener(event, action));
    }
    function addRows(rows) {
      const next = Object.fromEntries(Object.keys(MODES).map(key => [key, [...(read()[key] || [])]]));
      for (const [mode, rule] of rows) {
        if (!next[mode]) continue;
        if (!next[mode].some(held => JSON.stringify(held) === JSON.stringify(rule) || words(held) === words(rule))) next[mode].push(rule);
      }
      if (Object.values(next).reduce((sum, rows) => sum + rows.length, 0) > 40) {
        status('Keep 40 checks or fewer. Remove a check before adding another.', true); return false;
      }
      const saved = write(next); render();
      status(saved === false ? 'Checks updated, but the brief could not be saved. Keep the app open and export a recipe before closing.'
        : 'Checks added. Review the list and any conflicting requests below.', saved === false);
      return true;
    }
    // The server's notes are English (world/brief_limits.py): each sentence
    // is said from the catalogue.
    const said = note => String(note || '').split(/(?<=\.)\s+(?=[A-Z])/).map(sentence => t(sentence)).join(' ');
    function metricHint() {
      const metric = catalog?.metrics.find(row => row.id === node('brief-limit-metric')?.value);
      if (!metric) return;
      for (const id of ['brief-limit-min', 'brief-limit-max']) {
        const input = node(id); if (!input) continue;
        input.min = metric.min; input.max = metric.max; input.step = metric.integer ? 1 : 'any';
        input.value = ''; input.placeholder = metric.unit || t('count');
      }
      const hint = node('brief-limit-metric-note'); if (hint) hint.textContent = said(metric.note);
    }
    function featureHint() {
      const feature = catalog?.features.find(row => row.id === node('brief-limit-feature')?.value);
      const mode = node('brief-limit-feature-mode'); if (!feature || !mode) return;
      for (const option of mode.options) option.disabled = !feature.modes.includes(option.value);
      if (!feature.modes.includes(mode.value)) mode.value = 'prefer';
      const hint = node('brief-limit-feature-note');
      const metric = catalog.metrics.find(row => row.id === feature.metric);
      if (hint) hint.textContent = `${t('{mode} checks {target}.', { mode: t(MODES[mode.value]), target: feature.targets[mode.value] })}${
        metric ? ' ' + said(metric.note) : ''}${feature.note ? ' ' + t('Avoid is unavailable: {reason}', { reason: t(feature.note) }) : ''}`;
      importanceHint();
    }
    function importanceHint() {
      for (const kind of ['feature','range']) {
        const input = node(`brief-limit-${kind}-weight`);
        if (input) input.disabled = node(`brief-limit-${kind}-mode`)?.value !== 'prefer';
      }
    }
    function editFields(rule,mode,index) {
      const metric = catalog?.metrics.find(row=>row.id===rule?.metric);
      const scale = metric?.percent?100:1;
      const bound = key => rule?.[key]==null?'':String(rule[key]*scale);
      return `<details class="brief-limit-editor" data-limit-editor><summary data-i18n="Edit check">Edit check</summary>
        <label class="brief-field"><span data-i18n="Check wording">Check wording</span><input type="text" data-limit-edit-field="label" value="${escape(words(rule))}" maxlength="2000"></label>
        ${metric?`<p class="side-note">${escape(t(metric.label))}${metric.unit?' ('+escape(metric.unit)+')':''} · ${escape(said(metric.note))}</p><div class="brief-limit-bounds">
          ${[['min','Minimum'],['max','Maximum']].map(([key,label])=>`<label class="brief-field"><span data-i18n="${label}">${label}</span><input type="number" data-limit-edit-field="${key}" value="${bound(key)}" min="${metric.min}" max="${metric.max}" step="${metric.integer ? 1 : '0.001'}"></label>`).join('')}</div>`:''}
        <p class="brief-message error" data-limit-edit-error role="alert" hidden></p>
        <div class="brief-limit-edit-actions"><button type="button" class="btn btn-ghost btn-sm" data-limit-save="${mode}" data-limit-index="${index}" data-i18n="Save check">Save check</button>
        <button type="button" class="text-btn" data-limit-cancel data-i18n="Cancel">Cancel</button></div></details>`;
    }
    function render({background=false}={}) {
      const host = node('brief-limit-list'); if (!host) return;
      if (background && host.querySelector?.('[data-limit-editor][open]')) return;
      const brief = read();
      const rows = Object.keys(MODES).flatMap(mode => (brief[mode] || []).map((rule, index) => {
        const spec = checks.find(row => row.mode === {must_have:'must', prefer:'prefer', avoid:'avoid'}[mode]
          && (row.label === words(rule) || row.label === 'Avoid: ' + words(rule)));
        const note = spec ? `<small class="side-note" data-keep-note>${escape(spec.scored ? t('Target: {target}', { target: spec.target })
          : t('Author review: {note}', { note: spec.unmeasured || t('This request is not measured by candidate search.') }))}</small>` : '';
        const weight = typeof rule === 'object' ? rule.weight || 1 : 1;
        return `<li class="brief-limit-row"><span><strong>${escape(t(MODES[mode]))}</strong> ${escape(words(rule))}${note}</span>
          <div class="brief-limit-adjust">
          <label class="brief-field"><span data-i18n="Requirement">Requirement</span><select data-limit-mode="${mode}" data-limit-index="${index}" aria-label="${escape(t('Requirement type for {check}', { check: words(rule) }))}">
            ${Object.entries(MODES).map(([value,label])=>`<option value="${value}" data-i18n="${escape(label)}" ${value===mode?'selected':''}>${escape(label)}</option>`).join('')}</select></label>
          <label class="brief-field"><span data-i18n="Preference importance">Preference importance</span><select data-limit-weight="${mode}" data-limit-index="${index}" ${mode==='prefer'?'':'disabled'} aria-label="${escape(t('Preference importance for {check}', { check: words(rule) }))}">${weightOptions(weight)}</select></label>
          <button type="button" class="btn btn-ghost btn-sm" data-limit-remove="${mode}" data-limit-index="${index}"
            aria-label="${escape(t('Remove {mode}: {check}', { mode: t(MODES[mode]), check: words(rule) }))}" data-i18n="Remove">Remove</button></div>${editFields(rule,mode,index)}</li>`;
      }));
      host.innerHTML = rows.length ? rows.join('') : '<li class="side-note" data-i18n="No additional checks yet. The selected land shape and planet still supply their own checks.">No additional checks yet. The selected land shape and planet still supply their own checks.</li>';
    }
    function reading(plan, error = '') {
      checks = plan?.checks || [];
      const host = node('brief-limit-conflicts');
      const messages = error ? [error] : plan?.conflicts || [];
      if (host) { host.hidden = !messages.length; host.innerHTML = messages.map(text => `<li>${escape(text)}</li>`).join(''); }
      const retry = node('brief-limit-refresh'); if (retry) retry.hidden = !error;
      render({background:true});
    }
    async function load() {
      if (catalog) return catalog;
      if (loading) return loading;
      loading = (async () => {
        try {
          const data = await loadCatalog();
          if (!data?.features?.length || !data?.metrics?.length) throw Error(t('The supported choices could not be read.'));
          catalog = data;
          const feature = node('brief-limit-feature');
          if (feature) feature.innerHTML = [...new Set(data.features.map(row => row.group))].map(group =>
            `<optgroup label="${escape(t(group))}">${data.features.filter(row => row.group === group).map(row =>
              `<option value="${escape(row.id)}" data-i18n="${escape(row.label)}">${escape(t(row.label))}</option>`).join('')}</optgroup>`).join('');
          const metric = node('brief-limit-metric');
          if (metric) metric.innerHTML = data.metrics.map(row => `<option value="${escape(row.id)}">${escape(t(row.label))}${row.unit ? ' (' + escape(row.unit) + ')' : ''}</option>`).join('');
          const presets = node('brief-limit-presets');
          if (presets) presets.innerHTML = data.presets.map(row => `<button type="button" class="btn btn-ghost btn-sm" data-tip="${escape(t('Add the {name} rules to the world brief.', {name: t(row.label)}))}" data-limit-preset="${escape(row.id)}" data-i18n="${escape(row.label)}">${escape(t(row.label))}</button>`).join('');
          for (const id of ['brief-limit-add-feature', 'brief-limit-add-range']) if (node(id)) node(id).disabled = false;
          if (node('brief-limit-retry')) node('brief-limit-retry').hidden = true;
          for (const kind of ['feature','range']) {
            const input = node(`brief-limit-${kind}-weight`);
            if (input) input.innerHTML = weightOptions();
          }
          metricHint(); featureHint(); status('Supported features and measured ranges are ready.'); render(); return catalog;
        } catch (error) {
          if (node('brief-limit-retry')) node('brief-limit-retry').hidden = false;
          status(`${error.message} ${t('Your existing text rules still work. Use Retry choices.')}`, true); return null;
        }
        finally { loading = null; }
      })();
      return loading;
    }
    function init() {
      if (initialized || !node('brief-limit-list')) return;
      initialized = true;
      listen('brief-limit-add-feature', 'click', () => {
        const feature = catalog?.features.find(row => row.id === node('brief-limit-feature')?.value);
        const mode = node('brief-limit-feature-mode')?.value;
        if (feature && feature.modes.includes(mode)) addRows([[mode, weighted({rule: feature.rule}, mode==='prefer'?node('brief-limit-feature-weight')?.value:1)]]);
      });
      listen('brief-limit-feature', 'change', featureHint);
      listen('brief-limit-feature-mode', 'change', featureHint);
      listen('brief-limit-range-mode', 'change', importanceHint);
      listen('brief-limit-metric', 'change', metricHint);
      listen('brief-limit-add-range', 'click', () => {
        try {
          const metric = catalog?.metrics.find(row => row.id === node('brief-limit-metric')?.value);
          const rule = rangeRule(metric, node('brief-limit-min')?.value, node('brief-limit-max')?.value);
          const mode = node('brief-limit-range-mode')?.value;
          addRows([[mode, weighted(rule, mode==='prefer'?node('brief-limit-range-weight')?.value:1)]]);
        } catch (error) { status(error.message, true); }
      });
      listen('brief-limit-presets', 'click', event => {
        const preset = catalog?.presets.find(row => row.id === event.target.closest?.('[data-limit-preset]')?.dataset.limitPreset);
        if (preset) addRows(Object.keys(MODES).flatMap(mode => (preset[mode] || []).map(rule => [mode, {rule}])));
      });
      listen('brief-limit-list', 'click', event => {
        const cancel = event.target.closest?.('[data-limit-cancel]');
        if (cancel) { render(); return; }
        const save = event.target.closest?.('[data-limit-save]');
        if (save) {
          const mode=save.dataset.limitSave,index=Number(save.dataset.limitIndex);
          if (!MODES[mode] || !Number.isInteger(index)) return;
          const next=Object.fromEntries(Object.keys(MODES).map(key=>[key,[...(read()[key] || [])]]));
          const held=next[mode][index],editor=save.closest('[data-limit-editor]');
          if (!held || !editor) return;
          const value=key=>editor.querySelector(`[data-limit-edit-field="${key}"]`)?.value || '';
          try {
            const metric=catalog?.metrics.find(row=>row.id===held?.metric);
            next[mode][index]=reviseRule(held,value('label'),metric,value('min'),value('max'));
            const saved=write(next);render();
            status(saved===false?'Check updated, but could not be saved. Export a recipe before closing.':'Check updated.',saved===false);
          } catch(error) {
            const message=editor.querySelector('[data-limit-edit-error]');
            if (message) {message.textContent=error.message;message.hidden=false;}
          }
          return;
        }
        const button = event.target.closest?.('[data-limit-remove]'); if (!button) return;
        const mode = button.dataset.limitRemove, index = Number(button.dataset.limitIndex);
        if (!MODES[mode] || !Number.isInteger(index)) return;
        const next = Object.fromEntries(Object.keys(MODES).map(key => [key, [...(read()[key] || [])]]));
        next[mode].splice(index, 1); write(next); render(); status('Check removed.');
      });
      listen('brief-limit-list', 'change', event => {
        const input = event.target;
        const mode = input.dataset?.limitMode || input.dataset?.limitWeight;
        const index = Number(input.dataset?.limitIndex);
        if (!MODES[mode] || !Number.isInteger(index)) return;
        const next = Object.fromEntries(Object.keys(MODES).map(key => [key,[...(read()[key] || [])]]));
        const held = next[mode][index];
        if (!held) return;
        if (input.dataset.limitMode && MODES[input.value]) {
          next[mode].splice(index,1); next[input.value].push(held);
        } else if (input.dataset.limitWeight) {
          const weight = Number(input.value);
          if (!Number.isFinite(weight) || weight<1 || weight>10) return;
          next[mode][index] = {...(typeof held==='string'?{rule:held}:held),weight};
        } else return;
        const saved = write(next); render();
        status(saved===false?'Check updated, but could not be saved. Export a recipe before closing.':'Check updated. Required checks still decide whether a candidate passes.',saved===false);
      });
      listen('brief-limit-retry', 'click', load);
      listen('brief-limit-refresh', 'click', () => refreshReading?.());
      // The choices load once, when Limits is first opened or reached (by
      // pointer, keyboard or a restored section), never on every brief init.
      let opened = false;
      const open = () => { if (!opened) { opened = true; void load(); } };
      listen('brief-tab-limits', 'click', load);
      listen('brief-tab-limits', 'focus', open);
      listen('brief-section-limits', 'focusin', open);
      listen('brief-section-limits', 'pointerdown', open);
      render();
      if (node('brief-tab-limits')?.getAttribute?.('aria-selected') === 'true') open();
    }
    function dispose() { while (listeners.length) listeners.pop()(); initialized = false; }
    return {init, dispose, render, load, addRows, reading};
  }
  return {create, rangeRule, reviseRule};
});
