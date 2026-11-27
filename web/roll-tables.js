/* Author-owned story tables, beside the campaign; never in a player handout. */
(function attach(root, factory) {
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRollTables = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function weighted(entries, random = Math.random) {
    if (!Array.isArray(entries) || !entries.length || entries.some(row => !row.text?.trim()
      || !Number.isInteger(row.weight) || row.weight < 1 || row.weight > 100)) throw Error(t('Each result needs text and an integer weight from 1 to 100.'));
    const total = entries.reduce((sum, row) => sum + row.weight, 0);
    const sample = random();
    if (!(sample >= 0 && sample < 1)) throw Error('The random source is out of range.');
    const roll = Math.floor(sample * total) + 1;
    let end = 0;
    const index = entries.findIndex(row => { end += row.weight; return roll <= end; });
    return {roll, total, index, text: entries[index].text};
  }

  function create({document: doc, state, fetch: request, escapeHtml: escape, requestConfirmation}) {
    let panel, world = null, data = null, selected = '', busy = false, serial = 0;
    const drafts = new Map();
    const draftKey = 'cartovox.rollTableDrafts.v1';
    let sessionStorage = null, recovered = false;
    try {
      sessionStorage = doc.defaultView?.sessionStorage;
      const value = JSON.parse(sessionStorage?.getItem(draftKey) || '[]');
      if (Array.isArray(value) && value.length <= 100) value.forEach(row => {
        const draft = row?.[1];
        if (typeof row?.[0] === 'string' && typeof draft?.id === 'string' && typeof draft.title === 'string'
            && typeof draft.notes === 'string' && Array.isArray(draft.entries) && draft.entries.length <= 100
            && draft.entries.every(entry => typeof entry?.text === 'string' && entry.text.length <= 1000
              && (typeof entry.weight === 'number' || entry.weight === null))) drafts.set(row[0], draft);
      });
      recovered = drafts.size > 0;
    } catch (_) { /* Keep in-memory drafts if this browser cannot use tab storage. */ }
    const node = id => doc.getElementById('roll-table-' + id);
    const message = (text, values) => { if (node('status')) node('status').textContent = t(text, values); };
    const key = id => world + ':' + id;
    const current = () => data?.tables.find(row => row.id === selected);
    const dirty = () => Boolean(drafts.get(key(selected)));
    function keepDrafts() {
      if (!sessionStorage) return;
      try {
        const value = JSON.stringify(Array.from(drafts));
        if (value.length > 2_000_000) throw Error('Draft recovery storage is full.');
        sessionStorage.setItem(draftKey, value);
      } catch (_) { message('Draft kept in this tab, but browser recovery storage is unavailable. Save the table to keep it with the world.'); }
    }

    function mount(parent) {
      if (panel || !parent) return;
      panel = doc.createElement('details');
      panel.id = 'campaign-roll-tables'; panel.className = 'campaign-disclosure';
      panel.innerHTML = `<summary data-i18n="Roll tables">Roll tables</summary>
        <p class="side-note" data-keep-note data-i18n="Encounters, foraging, hazards, weather, rumours, loot and travel events for the GM, read from your world. Story suggestions, not simulated events. Review and edit for your campaign.">Encounters, foraging, hazards, weather, rumours, loot and travel events for the GM, read from your world. Story suggestions, not simulated events. Review and edit for your campaign.</p>
        <label data-i18n="Biome or region">Biome or region <select id="roll-table-scope" aria-label="Roll table biome or region" data-i18n-attrs="aria-label"></select></label>
        <label data-i18n="Kind">Kind <select id="roll-table-kind" aria-label="Roll table kind" data-i18n-attrs="aria-label"><option value="encounters" data-i18n="Encounters">Encounters</option><option value="foraging" data-i18n="Foraging">Foraging</option><option value="hazards" data-i18n="Hazards">Hazards</option><option value="weather" data-i18n="Weather">Weather</option><option value="rumours" data-i18n="Rumours">Rumours</option><option value="loot" data-i18n="Loot">Loot</option><option value="travel" data-i18n="Travel events">Travel events</option></select></label>
        <label id="roll-table-season-row" hidden><span data-i18n="Season">Season</span> <select id="roll-table-season" aria-label="Season of the weather table" data-i18n-attrs="aria-label"><option value="" data-i18n="The whole year">The whole year</option><option value="spring" data-i18n="Spring">Spring</option><option value="summer" data-i18n="Summer">Summer</option><option value="autumn" data-i18n="Autumn">Autumn</option><option value="winter" data-i18n="Winter">Winter</option></select></label>
        <div class="btn-row"><button type="button" id="roll-table-generate" class="btn btn-ghost btn-sm" data-i18n="Create suggested table">Create suggested table</button>
          <button type="button" id="roll-table-reload" class="btn btn-ghost btn-sm" data-i18n="Reload tables">Reload tables</button></div>
        <label data-i18n="Saved table">Saved table <select id="roll-table-select" aria-label="Saved roll table" data-i18n-attrs="aria-label"></select></label>
        <div id="roll-table-editor"></div>
        <p id="roll-table-result" role="status" class="side-note" data-keep-note></p>
        <p id="roll-table-status" role="status" class="side-note" data-keep-note></p>`;
      parent.before(panel);
      panel.addEventListener('toggle', () => { if (panel.open && !data && !busy) load(); });
      panel.addEventListener('input', event => {
        if (event.target.closest('#roll-table-editor')) { capture(); message('Draft changed. Save to keep it with the world.'); }
      });
      node('select').addEventListener('change', () => { capture(); selected = node('select').value; renderEditor(); });
      node('kind').addEventListener('change', () => { node('season-row').hidden = node('kind').value !== 'weather'; });
      panel.addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button || busy || state.campaignPlayerMode) return;
        if (button.id === 'roll-table-generate') mutate({action:'generate', scope:node('scope').value, kind:node('kind').value,
          ...(node('kind').value === 'weather' && node('season').value ? {season:node('season').value} : {})});
        else if (button.id === 'roll-table-reload') load();
        else if (button.id === 'roll-table-save') save();
        else if (button.id === 'roll-table-roll') roll();
        else if (button.id === 'roll-table-export') download();
        else if (button.id === 'roll-table-delete') remove();
        else if (button.id === 'roll-table-reset') { drafts.delete(key(selected)); keepDrafts(); renderEditor(); message('Saved edition restored.'); }
        else if (button.id === 'roll-table-add' || button.dataset.rollRemove !== undefined) {
          const draft = capture();
          if (!draft) return;
          if (button.id === 'roll-table-add') { if (draft.entries.length < 100) draft.entries.push({text:'Your result', weight:1, ...(current().kind === 'foraging' ? {days:0} : {})}); }
          else if (draft.entries.length > 1) draft.entries.splice(Number(button.dataset.rollRemove), 1);
          drafts.set(key(selected), draft); keepDrafts(); renderEditor(); message('Draft changed. Save to keep it with the world.');
        }
      });
      render();
    }

    function capture() {
      if (!current() || !node('title')) return null;
      const draft = {id:selected, title:node('title').value, notes:node('notes').value,
        entries:Array.from(node('editor').querySelectorAll('[data-roll-row]')).map(row => {
          const days = row.querySelector('[data-roll-days]');
          return {text:row.querySelector('textarea').value, weight:Number(row.querySelector('[data-roll-weight]').value),
            ...(days && days.value !== '' ? {days:Number(days.value)} : {})};
        })};
      const saved = current();
      if (draft.title !== saved.title || draft.notes !== saved.notes || JSON.stringify(draft.entries) !== JSON.stringify(saved.entries)) drafts.set(key(selected), draft);
      else drafts.delete(key(selected));
      keepDrafts();
      return draft;
    }

    function renderEditor() {
      const table = current(), editor = node('editor');
      node('result').textContent = '';
      if (!table) { editor.innerHTML = '<p class="side-note" data-i18n="Create a table from an available saved biome or region.">Create a table from an available saved biome or region.</p>'; return; }
      const draft = drafts.get(key(selected)) || table;
      let end = 0;
      editor.innerHTML = `<p class="side-note" data-keep-note>${escape(table.scope.name)} · ${table.scope.biomes.map(row => escape(row.name) + ' ' + Math.round(row.share * 100) + '%').join(', ')}
        ${table.stale ? ` · ${escape(t('Context is from an older world revision; your entries are preserved.'))}` : ''}</p>
        <label data-i18n="Title">Title <input id="roll-table-title" maxlength="160" value="${escape(draft.title)}" aria-label="Roll table title" data-i18n-attrs="aria-label"></label>
        <label data-i18n="GM notes">GM notes <textarea id="roll-table-notes" rows="2" maxlength="4000" aria-label="Roll table GM notes" data-i18n-attrs="aria-label">${escape(draft.notes)}</textarea></label>
        <div class="campaign-table-list">${draft.entries.map((row, index) => {
          const start = end + 1; end += row.weight;
          return `<div class="campaign-table-row" data-roll-row="${index}"><span>${escape(t('Result {number} · range {start}–{end}', {number: index + 1, start, end}))}</span>
            <textarea rows="2" maxlength="1000" aria-label="${escape(t('Roll result {number}', {number: index + 1}))}">${escape(row.text)}</textarea>
            <label data-i18n="Weight">Weight <input type="number" min="1" max="100" step="1" value="${row.weight}" data-roll-weight aria-label="${escape(t('Weight for result {number}', {number: index + 1}))}"></label>
            ${table.kind === 'foraging' ? `<label><span data-i18n="Days of supplies">Days of supplies</span> <input type="number" min="0" max="30" step="1" value="${row.days ?? ''}" data-roll-days aria-label="${escape(t('Days of supplies result {number} restocks', {number: index + 1}))}"></label>` : ''}
            <button type="button" class="btn btn-ghost btn-sm" data-roll-remove="${index}"${draft.entries.length === 1 ? ' disabled' : ''}>${escape(t('Remove result {number}', {number: index + 1}))}</button></div>`;
        }).join('')}</div>
        <div class="btn-row"><button type="button" id="roll-table-add" class="btn btn-ghost btn-sm"${draft.entries.length >= 100 ? ' disabled' : ''} data-i18n="Add result">Add result</button>
          <button type="button" id="roll-table-save" class="btn btn-ghost btn-sm" data-i18n="Save table">Save table</button>
          <button type="button" id="roll-table-roll" class="btn btn-ghost btn-sm" data-i18n="Roll">Roll</button>
          <button type="button" id="roll-table-export" class="btn btn-ghost btn-sm" data-i18n="Foundry RollTable JSON">Foundry RollTable JSON</button>
          <button type="button" id="roll-table-reset" class="btn btn-ghost btn-sm" data-i18n="Restore saved edition">Restore saved edition</button>
          <button type="button" id="roll-table-delete" class="btn btn-ghost btn-sm" data-i18n="Delete table">Delete table</button></div>`;
      if (dirty()) message(recovered ? 'Recovered unsaved draft from this browser tab. Save it or restore the saved edition.'
        : 'Unsaved draft retained. Compare with or restore the saved edition before saving.');
    }

    /* Biomes, realms and regions each under their own heading, rather than
       a raw "· biome" after every name (English in every language); a biome
       is named in the reader's language. */
    function scopeOptions(scopes) {
      const groups = [['biome', t('Biomes')], ['realm', t('Realms')], ['region', t('Regions')]];
      const option = row => `<option value="${escape(row.id)}">${escape(row.id.startsWith('biome:') ? t(row.name) : row.name)}</option>`;
      const known = new Set(groups.map(([kind]) => kind));
      const grouped = groups.map(([kind, label]) => {
        const rows = scopes.filter(row => row.id.split(':')[0] === kind);
        return rows.length ? `<optgroup label="${escape(label)}">${rows.map(option).join('')}</optgroup>` : '';
      }).join('');
      return grouped + scopes.filter(row => !known.has(row.id.split(':')[0])).map(option).join('');
    }

    function display() {
      if (!current()) selected = data.tables[0]?.id || '';
      const scope = node('scope').value || current()?.scope.id;
      node('scope').innerHTML = scopeOptions(data.scopes || []);
      if ((data.scopes || []).some(row => row.id === scope)) node('scope').value = scope;
      node('select').innerHTML = data.tables.map(row => `<option value="${row.id}">${escape(row.title)}${drafts.has(key(row.id)) ? ` · ${escape(t('draft'))}` : ''}</option>`).join('');
      node('select').value = selected;
      renderEditor();
    }

    async function response(url, options) {
      const result = await request(url, options);
      const value = await result.json();
      if (!result.ok) throw Error(value.error || t('Roll table request failed.'));
      return value;
    }

    function running(value) {
      busy = value; panel.setAttribute('aria-busy', String(value));
      panel.querySelectorAll('button, input, select, textarea').forEach(control => {
        if (value) { control.dataset.rollDisabled = String(control.disabled); control.disabled = true; }
        else if (control.dataset.rollDisabled !== undefined) { control.disabled = control.dataset.rollDisabled === 'true'; delete control.dataset.rollDisabled; }
      });
      if (!value) {
        node('generate').disabled = !data?.scopes?.length;
        node('scope').disabled = !data?.scopes?.length;
        node('select').disabled = !data?.tables?.length;
      }
    }

    async function load() {
      if (!world || state.campaignPlayerMode || busy) return;
      capture();
      const target = world, token = ++serial;
      running(true); message('Reading saved biomes and tables…');
      try {
        const value = await response(`/api/worlds/${encodeURIComponent(target)}/roll-tables`);
        if (world !== target || token !== serial) return;
        data = value; display();
        if (!dirty()) message('Tables loaded. Suggested events remain fiction for the GM to edit.');
      } catch (error) { if (world === target) message(error.message); }
      finally { if (token === serial) running(false); }
    }

    async function mutate(body) {
      if (!world || !data || busy || state.campaignPlayerMode) return false;
      const target = world, token = ++serial;
      running(true);
      try {
        const value = await response(`/api/worlds/${encodeURIComponent(target)}/roll-tables`, {
          method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify({revision:data.revision, ...body}),
        });
        if (world !== target || token !== serial) return false;
        const old = new Set(data.tables.map(row => row.id));
        data = {...data, ...value};
        if (body.action === 'generate') selected = data.tables.find(row => !old.has(row.id))?.id || selected;
        if (body.id) { drafts.delete(key(body.id)); keepDrafts(); }
        display(); message(body.action === 'delete' ? 'Table deleted.' : 'Table saved with the world.');
        return true;
      } catch (error) { if (world === target) message(error.message); return false; }
      finally { if (token === serial) running(false); }
    }

    function save() { const draft = capture(); return draft ? mutate({action:'save', ...draft}) : Promise.resolve(false); }
    function roll() {
      try {
        const draft = capture(); if (!draft) return;
        const result = weighted(draft.entries);
        node('result').textContent = `${t('Rolled {roll} of {total}: {text}', {roll: result.roll, total: result.total, text: result.text})}${dirty() ? ` ${t('(unsaved draft)')}` : ''}`;
      } catch (error) { message(error.message); }
    }
    async function remove() {
      const table = current(); if (!table) return;
      const target = world, id = table.id;
      if (await requestConfirmation(t('Delete {title}?', {title: table.title}), {confirmLabel:t('Delete table')}) && target === world && selected === id) mutate({action:'delete', id});
    }
    async function download() {
      capture();
      const target = world, id = selected;
      if (!id || (dirty() && !(await save())) || target !== world || id !== selected) return;
      const token = ++serial;
      running(true);
      try {
        const value = await response(`/api/worlds/${encodeURIComponent(target)}/export/roll-table?id=${encodeURIComponent(id)}`);
        if (target !== world || token !== serial) return;
        const win = doc.defaultView;
        const url = win.URL.createObjectURL(new win.Blob([JSON.stringify(value, null, 2)], {type:'application/json'}));
        try { const link = doc.createElement('a'); link.href = url; link.download = `roll-table-${id}.json`; link.click(); }
        finally { win.URL.revokeObjectURL(url); }
        message('Downloaded. In Foundry create a RollTable, then import this JSON. Saved tables also travel in the world module.');
      } catch (error) { if (target === world && token === serial) message(error.message); }
      finally { if (target === world && token === serial) running(false); }
    }
    function render() {
      if (!panel) return;
      panel.hidden = Boolean(state.campaignPlayerMode);
      if (world !== state.activeWorldId) {
        capture(); serial++; running(false); world = state.activeWorldId; data = null; selected = '';
        node('editor').innerHTML = ''; node('select').innerHTML = ''; node('scope').innerHTML = '';
        node('result').textContent = ''; message('Open Roll tables to read this world.');
      }
      if (!panel.hidden && panel.open && !data && !busy) load();
    }
    return Object.freeze({mount, render});
  }
  return {create, weighted};
}));
