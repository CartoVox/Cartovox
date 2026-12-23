/* The bestiary: the author's own creatures, the ground each can live on and
   its range read from the world (world/bestiary.py). Beside the campaign's
   roll tables; never in a player handout. */
(function attach(root, factory) {
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasBestiary = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

  const LIMITS = [
    ['temp', 'Yearly temperature, {unit}', -60, 60, 1],
    ['rain', 'Yearly rain, mm', 0, 12000, 50],
    ['elevation', 'Height, m', -500, 9000, 50],
    ['canopy', 'Tree cover, 0 to 1', 0, 1, 0.05],
  ];
  const PROFILES = {'': 'From its lair', quadruped: 'Four-legged', winged: 'Winged', serpentine: 'Serpentine', finned: 'Finned'};
  const LAIRS = {'': 'No lair', cave: 'A cave', crag: 'A high crag', forest: 'Deep forest', water: 'Rivers and lakes'};

  function create({document: doc, state, fetch: request, escapeHtml: escape, openSpecies, previewCreature, requestConfirmation, instance = ''}) {
    let panel, world = null, data = null, selected = '', busy = false, embedded = false;
    const t = (key, values) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (values && name in values ? String(values[name]) : match));
    /* A second mount (the Compendium's species tab) carries its own prefix,
       so it never takes the campaign panel's ids. */
    const prefix = instance ? `${instance}-` : '';
    const nodeId = name => `${prefix}bestiary-${name}`;
    const node = name => doc.getElementById(nodeId(name));
    const message = text => { if (node('status')) node('status').textContent = text; };
    const url = path => `/api/worlds/${encodeURIComponent(world)}/bestiary${path || ''}`;
    const current = () => data?.creatures.find(row => row.id === selected);

    /* A creature being written is kept on this computer, by world and
       creature ('new' for one not saved yet), until it is saved or its
       changes are discarded. */
    const UNSAVED = 'cartovox:creature-unsaved';
    let editing = '', saved = '';
    function kept() {
      try { return JSON.parse(globalThis.localStorage?.getItem(UNSAVED) || '{}') || {}; } catch (_error) { return {}; }
    }
    function keep(row) {
      const all = kept();
      all[world] = {...all[world]};
      if (row) all[world][editing] = row; else delete all[world][editing];
      if (!Object.keys(all[world]).length) delete all[world];
      try { globalThis.localStorage?.setItem(UNSAVED, JSON.stringify(all)); } catch (_error) { /* It stays in the form. */ }
    }
    function typed() {
      const row = draft(), changed = JSON.stringify(row) !== saved;
      keep(changed ? row : null);
      node('discard').hidden = !changed;
      message(changed ? t('Not saved yet.') : '');
    }

    function notifyChanged() {
      const EventClass = doc.defaultView?.CustomEvent || globalThis.CustomEvent;
      if (EventClass && typeof doc.dispatchEvent === 'function') {
        doc.dispatchEvent(new EventClass('atlas:bestiary-saved', {detail: {worldId: world}}));
      }
    }

    function mount(parent, container = null) {
      if (panel || !(parent || container)) return;
      embedded = Boolean(container);
      panel = doc.createElement(embedded ? 'div' : 'details');
      panel.id = instance ? `${instance}-bestiary` : 'campaign-bestiary';
      panel.className = 'campaign-disclosure';
      panel.innerHTML = `${embedded ? '' : `<summary>${escape(t('Bestiary'))}</summary>`}
        <p class="side-note">${escape(t('Your own creatures and the ground they live on. Each range is read from the world, and a creature joins the encounter tables wherever its range reaches.'))}</p>
        <div class="btn-row"><label>${escape(t('Creature'))} <select id="${nodeId('select')}"></select></label>
          <button type="button" id="${nodeId('new')}" class="btn btn-ghost btn-sm">${escape(t('New creature'))}</button>
          <button type="button" id="${nodeId('food-web')}" class="btn btn-ghost btn-sm"
            title="${escape(t('Who eats whom here, and what would follow if a species vanished or arrived'))}">${escape(t('Food web'))}</button></div>
        <div id="${nodeId('editor')}"></div>
        <div id="${nodeId('species')}" hidden></div>
        <p id="${nodeId('status')}" role="status" class="side-note"></p>`;
      if (embedded) container.append(panel); else parent.before(panel);
      if (!embedded) {
        panel.addEventListener('toggle', () => { if (panel.open && !data && !busy) load(); });
      }
      doc.addEventListener('atlas:wildlife-saved', ({detail}) => {
        if (!data || detail.worldId !== world) return;
        data.species = detail.species;
        renderSpecies();
      });
      node('editor').addEventListener('input', () => { typed(); if (previewCreature) readDraft(); });
      node('select').addEventListener('change', () => { selected = node('select').value; message(''); renderEditor(); });
      node('new').addEventListener('click', () => { selected = ''; message(''); renderEditor(true); });
      panel.addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button || busy || state.campaignPlayerMode) return;
        if (button.id === nodeId('save')) save();
        else if (button.id === nodeId('delete')) remove();
        else if (button.id === nodeId('discard')) {
          keep(null); message(''); renderEditor(editing === 'new'); node('name').focus();
        }
        else if (button.id === nodeId('food-web')) {
          const biome = current()?.biomes?.[0] || '';
          globalThis.AtlasFoodWeb?.open({document: doc, fetch: request, worldId: world, biome});
        }
        else if (button.dataset.bestiarySpecies) openSpecies?.(button.dataset.bestiarySpecies);
        // The creature on a printed prop (web/props-studio.js).
        else if (button.dataset.bestiaryProp && current()) {
          globalThis.AtlasPropsStudio?.open({document: doc, worldId: world, kind: button.dataset.bestiaryProp,
            subject: `creature:${current().id}`});
        } else if (button.dataset.bestiaryToken && current()) {
          globalThis.AtlasTokenComposer?.open({worldId: world, subjectKind: 'creature',
            subjectKey: current().id, subjectName: current().name, contentKind: 'creature'});
        }
      });
      render();
    }

    function field(id, label, value, attrs = '') {
      return `<label>${escape(t(label))} <input id="${nodeId(id)}" value="${escape(value ?? '')}" ${attrs}></label>`;
    }

    function renderEditor(fresh = false) {
      const editor = node('editor'), row = fresh ? null : current();
      if (!fresh && !row) {
        editor.innerHTML = `<p class="side-note">${escape(t(data?.creatures.length ? 'Choose a creature.' : 'No creatures yet. Add one to give it a range.'))}</p>`;
        return;
      }
      editing = row ? row.id : 'new';
      node('select').value = row ? row.id : '';
      const blank = {name: '', description: '', danger: 2, lair: '', biomes: [], near_volcanoes: false, near_power: false};
      fillEditor(row, row || blank);
      saved = JSON.stringify(draft());
      const waiting = kept()[world]?.[editing];
      if (!waiting) return;
      fillEditor(row, {...(row || blank), ...waiting});
      typed();
    }

    function fillEditor(row, value) {
      const editor = node('editor');
      const limits = LIMITS.map(([key, label, low, high, step]) => `<div class="btn-row"><span>${escape(t(label, {unit: Units.unit('temperature-c', 'metric')}))}</span>
        <input id="${nodeId(key + '_min')}" type="number" min="${low}" max="${high}" step="${globalThis.AtlasFormatting?.decimalStep(value[key + '_min'], low) ?? step}" value="${value[key + '_min'] ?? ''}" placeholder="${escape(t('lowest'))}" aria-label="${escape(t('{limit}: lowest', {limit: t(label, {unit: Units.unit('temperature-c', 'metric')})}))}">
        <input id="${nodeId(key + '_max')}" type="number" min="${low}" max="${high}" step="${globalThis.AtlasFormatting?.decimalStep(value[key + '_max'], low) ?? step}" value="${value[key + '_max'] ?? ''}" placeholder="${escape(t('highest'))}" aria-label="${escape(t('{limit}: highest', {limit: t(label, {unit: Units.unit('temperature-c', 'metric')})}))}"></div>`).join('');
      const biomes = (data?.biomes || []).map(item => `<option value="${escape(item.id)}"${value.biomes.includes(item.id) ? ' selected' : ''}>${escape(t(item.name))}</option>`).join('');
      const page = row ? `<figure class="bestiary-range"><img src="${escape(url('/range?id=' + encodeURIComponent(row.id) + '&r=' + data.revision))}" alt="${escape(t('Where {name} lives', {name: row.name}))}" width="360" height="180">
          <figcaption>${escape(t('{share}% of the land', {share: decimalText((row.range_share * 100).toFixed(1))}))}${row.realms?.length ? ' · ' + escape(t('Met in {realms}', {realms: row.realms.join(', ')})) : ''}${row.lairs?.length ? ' · ' + escape(t('Lairs: {lairs}', {lairs: row.lairs.join(', ')})) : ''}</figcaption></figure>` : '';
      const heading = label => previewCreature ? `<h4>${escape(t(label))}</h4>` : '';
      editor.innerHTML = `${page}
        ${heading('Details')}
        ${field('name', 'Name', value.name, 'maxlength="80" required')}
        <label>${escape(t('Description'))} <textarea id="${nodeId('description')}" rows="3" maxlength="4000">${escape(value.description)}</textarea></label>
        ${heading('Stats')}
        <label>${escape(t('Stat line, one per row as Name: value (any rules system)'))} <textarea id="${nodeId('stats')}" rows="3" maxlength="6000" placeholder="${escape(t('Armour: 14'))}">${escape((value.stats || []).map(row => `${row.name}: ${row.value}`).join('\n'))}</textarea></label>
        <div class="btn-row"><label>${escape(t('Danger'))} <select id="${nodeId('danger')}">${[1, 2, 3, 4, 5].map(n => `<option value="${n}"${value.danger === n ? ' selected' : ''}>${n}</option>`).join('')}</select></label>
          <label>${escape(t('Lair'))} <select id="${nodeId('lair')}">${Object.entries(LAIRS).map(([key, label]) => `<option value="${key}"${value.lair === key ? ' selected' : ''}>${escape(t(label))}</option>`).join('')}</select></label></div>
        <label>${escape(t('Printed silhouette'))} <select id="${nodeId('profile')}">${Object.entries(PROFILES).map(([key, label]) => `<option value="${key}"${(value.profile || '') === key ? ' selected' : ''}>${escape(t(label))}</option>`).join('')}</select></label>
        ${heading('Habitat')}
        ${limits}
        ${field('sea_km_max', 'Strays at most this far from the sea, km', value.sea_km_max, 'type="number" min="0" max="5000" step="0.001"')}
        <label>${escape(t('Biomes it keeps to (none: any)'))} <select id="${nodeId('biomes')}" multiple size="5">${biomes}</select></label>
        <label><input id="${nodeId('near_volcanoes')}" type="checkbox"${value.near_volcanoes ? ' checked' : ''}> ${escape(t('Keeps near volcanoes'))}</label>
        <label><input id="${nodeId('near_power')}" type="checkbox"${value.near_power ? ' checked' : ''}> ${escape(t('Keeps near places of power'))}</label>
        ${previewCreature ? `<details id="${nodeId('preview')}"><summary>${escape(t('Preview'))}</summary><article></article></details>` : ''}
        <div class="btn-row"><button type="button" id="${nodeId('save')}" class="btn btn-secondary btn-sm">${escape(t('Save creature'))}</button>
          <button type="button" id="${nodeId('discard')}" class="btn btn-ghost btn-sm" hidden>${escape(t('Discard changes'))}</button>
          ${row ? `<button type="button" id="${nodeId('delete')}" class="btn btn-ghost btn-sm">${escape(t('Delete creature'))}</button>` : ''}
          ${row && previewCreature && (globalThis.AtlasPropsStudio || globalThis.AtlasTokenComposer) ? '</div>' + heading('Links') + '<div class="btn-row">' : ''}
          ${row && globalThis.AtlasPropsStudio ? `<button type="button" class="btn btn-ghost btn-sm" data-bestiary-prop="field_plate">${escape(t('Field plate'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-bestiary-prop="wanted">${escape(t('Wanted poster'))}</button>` : ''}
          ${row && globalThis.AtlasTokenComposer ? `<button type="button" class="btn btn-ghost btn-sm" data-bestiary-token="1">${escape(t('Token & medallion'))}</button>` : ''}</div>`;
      if (previewCreature) node('preview').addEventListener('toggle', readDraft);
    }

    function readDraft() {
      const preview = node('preview');
      if (preview?.open) previewCreature(preview.querySelector('article'), draft());
    }

    function display() {
      if (!current() && selected) selected = '';
      const writing = !selected && kept()[world]?.new;
      if (!selected && !writing) selected = data.creatures[0]?.id || '';
      node('select').innerHTML = data.creatures.map(row => `<option value="${escape(row.id)}">${escape(row.name)}</option>`).join('');
      renderSpecies();
      renderEditor(Boolean(writing));
    }

    function renderSpecies() {
      const species = node('species');
      species.hidden = !data.species?.length || !openSpecies;
      species.innerHTML = species.hidden ? '' : `<h4>${escape(t('Your species'))}</h4>
        <div class="btn-row">${data.species.map(row => `<button type="button" class="btn btn-ghost btn-sm"
          data-bestiary-species="${escape(row.id)}">${escape(row.name)}</button>`).join('')}</div>`;
    }

    async function response(path, options) {
      const result = await request(url(path), options);
      const value = await result.json();
      if (!result.ok) throw Error(value.error || t('The bestiary could not be read.'));
      return value;
    }

    async function load() {
      if (!world || state.campaignPlayerMode || busy) return;
      busy = true; message(t('Reading the bestiary and its ranges…'));
      try { data = await response(''); message(''); display(); }
      catch (error) { message(error.message); }
      finally { busy = false; }
    }

    /* "Armour: 14" rows as the bestiary keeps them; a row with no colon
       is a name with no value. */
    function statRows(text) {
      return String(text || '').split('\n').map(line => line.trim()).filter(Boolean).map(line => {
        const at = line.indexOf(':');
        return at < 0 ? {name: line, value: ''} : {name: line.slice(0, at).trim(), value: line.slice(at + 1).trim()};
      });
    }

    function draft() {
      const number = id => (node(id).value === '' ? null : Number(node(id).value));
      const row = {id: selected || undefined, name: node('name').value, description: node('description').value,
        danger: Number(node('danger').value), lair: node('lair').value, profile: node('profile').value,
        biomes: Array.from(node('biomes').selectedOptions, option => option.value),
        near_volcanoes: node('near_volcanoes').checked, near_power: node('near_power').checked,
        sea_km_max: number('sea_km_max'), stats: statRows(node('stats').value)};
      for (const [key] of LIMITS) { row[key + '_min'] = number(key + '_min'); row[key + '_max'] = number(key + '_max'); }
      if (!row.id) delete row.id;
      return row;
    }

    async function save() {
      if (!data) return;
      busy = true; message(t('Reading where it can live…'));
      try {
        const before = new Set(data.creatures.map(row => row.id));
        await response('', {method: 'PATCH', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({revision: data.revision, action: 'save', creature: draft()})});
        data = await response('');
        keep(null);
        selected = selected || data.creatures.find(row => !before.has(row.id))?.id || '';
        display(); message(t('Creature saved. New encounter tables include it where its range reaches.'));
        notifyChanged();
      } catch (error) { message(error.message); }
      finally { busy = false; }
    }

    async function remove() {
      const row = current(); if (!row) return;
      if (requestConfirmation && !await requestConfirmation({title: t('Delete {name}? This cannot be undone.', {name: row.name}),
        confirmLabel: t('Delete creature')})) return;
      busy = true;
      try {
        await response('', {method: 'PATCH', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({revision: data.revision, action: 'delete', id: row.id})});
        data = await response(''); keep(null); selected = ''; display(); message(t('Creature deleted.'));
        notifyChanged();
      } catch (error) { message(error.message); }
      finally { busy = false; }
    }

    function render() {
      if (!panel) return;
      panel.hidden = Boolean(state.campaignPlayerMode);
      if (world !== state.activeWorldId) {
        world = state.activeWorldId; data = null; selected = '';
        node('editor').innerHTML = ''; node('select').innerHTML = ''; message('');
        node('species').innerHTML = ''; node('species').hidden = true;
      }
      if (!embedded && !panel.hidden && panel.open && !data && !busy) load();
    }

    /* The Compendium's species tab opens the editor on one creature without
       the campaign's disclosure (web/app-compendium-content.js). */
    async function open(creatureId = '') {
      if (!panel || state.campaignPlayerMode) return false;
      render();
      if (!data && !busy) await load();
      if (!data) return false;
      selected = data.creatures.some(row => row.id === creatureId)
        ? creatureId : (data.creatures[0]?.id || '');
      display();
      node('name')?.focus?.();
      return true;
    }

    async function fresh() {
      if (!panel || state.campaignPlayerMode) return false;
      render();
      if (!data && !busy) await load();
      if (!data) return false;
      selected = '';
      renderSpecies();
      renderEditor(true);
      node('name')?.focus?.();
      return true;
    }

    return Object.freeze({mount, render, open, fresh});
  }
  return {create};
}));
