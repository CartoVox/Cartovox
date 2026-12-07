/* CartoVox Colour ramp studio: an author's own colour ramps, kept with the
   world (world/colour_ramps.py, GET/PATCH /api/worlds/<id>/colour-ramps).

   "Interactive gradient stop editor (elevation in metres, bathymetry in
   metres, temperature, precipitation, realm palettes) with save/share JSON
   presets" (owner idea #12, 26 November 2026).

   Five kinds: colours by height (land above the sea, the sea below it, in
   metres: Render Studio's Colours by height takes one as its own),
   canonical temperature and rain a year (they join the Colour gradient
   choices of the maps read in those units), relative ramps over 0-100% of
   any scalar map, and realm palettes (colours handed out in order).
   Export writes them all as one preset file; Import adds a file's ramps to
   the world's. The server checks every rule again.

   Opened by any [data-colour-ramps-open] control (the map key beside a
   Colour gradient, Render Studio's Colours by height, the command
   palette). Loads with the World workspace. */
(function attachAtlasColourRampStudio(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasColourRampStudio = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function colourRampStudioModule() {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c]));
  const PRESET_FORMAT = 'cartovox-colour-ramps';
  const MAX_STOPS = 16;
  const KINDS = Object.freeze([
    ['height', 'Colours by height'], ['temperature', 'Temperature'],
    ['precipitation', 'Rain (mm a year)'], ['relative', 'Any map (0–100%)'], ['realms', 'Realm palette'],
  ]);
  /* Each value kind's units and range: world/colour_ramps.py LIMITS. */
  const LIMITS = Object.freeze({
    temperature: [Units.unit('temperature-c', 'metric'), -90, 70], precipitation: ['mm', 0, 15000], relative: ['%', 0, 100],
    land: ['m', 0, 9000], sea: ['m', -11000, 0],
  });
  /* What a new ramp of each kind starts as. */
  const STARTS = Object.freeze({
    height: { land: [[0, '#5b8a4a'], [500, '#a8b46a'], [1500, '#c49a62'], [3000, '#8a6e5a'], [5000, '#f4f1ea']],
      sea: [[-6000, '#0b2a52'], [-1000, '#1f5a92'], [0, '#7fb6dc']] },
    temperature: [[-30, '#3b4cc0'], [0, '#e8f1f6'], [15, '#f6d27a'], [35, '#b40426']],
    precipitation: [[0, '#f2e6c4'], [500, '#c7d98a'], [1500, '#4fa36a'], [4000, '#1d4f7a']],
    relative: [[0, '#21313f'], [50, '#d9a441'], [100, '#fbf4e2']],
    realms: ['#b5453a', '#3a6fb5', '#5f9a43', '#c9a227', '#7c4fa3', '#3a9a94'],
  });

  /* A CSS gradient over a ramp's own value range. */
  function gradient(stops) {
    const low = stops[0][0];
    const span = (stops[stops.length - 1][0] - low) || 1;
    return `linear-gradient(to right, ${stops.map(([at, colour]) => `${colour} ${((at - low) / span * 100).toFixed(1)}%`).join(', ')})`;
  }

  /* Bands of colour for a realm palette. */
  function bands(colours) {
    const share = 100 / colours.length;
    return `linear-gradient(to right, ${colours.map((colour, index) => `${colour} ${(index * share).toFixed(1)}% ${((index + 1) * share).toFixed(1)}%`).join(', ')})`;
  }

  /* A new stop halfway up the widest gap, in the colour of the stop below. */
  /* A new ramp's name: the kind's own name, numbered ("Colours by height 2")
     once a ramp already has it. */
  function freshName(label, ramps) {
    const taken = new Set((ramps || []).map(ramp => String(ramp.name || '').trim()));
    if (!taken.has(label)) return label;
    let count = 2;
    while (taken.has(`${label} ${count}`)) count += 1;
    return `${label} ${count}`;
  }

  function withStop(stops) {
    if (stops.length >= MAX_STOPS) return stops;
    let at = 0;
    for (let i = 1; i < stops.length - 1; i += 1) {
      if (stops[i + 1][0] - stops[i][0] > stops[at + 1][0] - stops[at][0]) at = i;
    }
    const value = Math.round((stops[at][0] + stops[at + 1][0]) / 2);
    return [...stops.slice(0, at + 1), [value, stops[at][1]], ...stops.slice(at + 1)];
  }

  /* The rules the server applies, said before a save: rising stops within
     the kind's range, six-digit colours. Null when the ramp is good. */
  function problem(ramp) {
    if (!String(ramp?.name || '').trim()) return t('Give the ramp a name.');
    const check = (stops, [, low, high]) => {
      if (!Array.isArray(stops) || stops.length < 2 || stops.length > MAX_STOPS) return t('A ramp needs 2 to {count} stops.', { count: MAX_STOPS });
      for (let i = 0; i < stops.length; i += 1) {
        const [value, colour] = stops[i];
        if (!Number.isFinite(value) || value < low || value > high) return t('Stops lie between {low} and {high}.', { low, high });
        if (!/^#[0-9a-f]{6}$/i.test(colour)) return t('Each colour is six hexadecimal digits, like #3a7bd5.');
        if (i && value <= stops[i - 1][0]) return t('Stops must rise, each above the one before.');
      }
      return null;
    };
    if (ramp.kind === 'height') return check(ramp.stops?.land, LIMITS.land) || check(ramp.stops?.sea, LIMITS.sea);
    if (ramp.kind === 'realms') {
      const colours = ramp.colours || [];
      if (colours.length < 2 || colours.length > 32) return t('A realm palette needs 2 to 32 colours.');
      return colours.every(colour => /^#[0-9a-f]{6}$/i.test(colour)) ? null : t('Each colour is six hexadecimal digits, like #3a7bd5.');
    }
    return check(ramp.stops, LIMITS[ramp.kind]);
  }

  /* A preset file's ramps, or an Error saying why the file is not one. */
  function readPreset(text) {
    let body;
    try { body = JSON.parse(text); } catch (_error) { throw new Error(t('This file is not a CartoVox colour ramp preset.')); }
    if (!body || body.format !== PRESET_FORMAT || !Array.isArray(body.ramps)) throw new Error(t('This file is not a CartoVox colour ramp preset.'));
    return body;
  }

  function presetOf(ramps) {
    return { format: PRESET_FORMAT, schema_version: 1, ramps };
  }

  const clone = value => JSON.parse(JSON.stringify(value));

  function create({ doc, win }) {
    const state = () => win.AtlasEditorBridge?.state || globalThis.AtlasHelpers?.appState?.() || {};
    const fetcher = (...args) => (win.AtlasEditorBridge?.fetch || win.fetch.bind(win))(...args);
    const session = { worldId: null, ramps: [], chosen: 0, loading: null, dirty: false, status: '' };
    let host = null;
    let returnFocus = null;

    const route = () => `/api/worlds/${encodeURIComponent(session.worldId)}/colour-ramps`;

    function load(force = false) {
      const worldId = state().activeWorldId || null;
      if (!worldId) return Promise.resolve([]);
      if (!force && session.worldId === worldId && !session.loading && session.loaded) return Promise.resolve(session.ramps);
      if (session.worldId === worldId && session.loading) return session.loading;
      session.worldId = worldId;
      session.loading = fetcher(route()).then(response => response.json()).then(body => {
        session.ramps = Array.isArray(body.ramps) ? body.ramps : [];
        session.loaded = true;
        return session.ramps;
      }).finally(() => { session.loading = null; });
      return session.loading;
    }

    async function persist(ramps, extra = null) {
      const response = await fetcher(route(), {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(extra || { ramps }),
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.error || t('The colour ramps could not be saved.'));
      session.ramps = body.ramps || [];
      session.dirty = false;
      // The maps' Colour gradient choices and Render Studio read them again.
      doc.dispatchEvent(new win.CustomEvent('cartovox:colour-ramps-changed', { detail: { worldId: session.worldId } }));
      return session.ramps;
    }

    /* ----------------------------------------------------------- the panel */
    function build() {
      if (host?.isConnected) return host;
      host = doc.createElement('dialog');
      host.id = 'colour-ramp-studio';
      host.className = 'colour-ramp-studio';
      host.setAttribute('aria-labelledby', 'colour-ramp-studio-title');
      host.innerHTML = `<div class="modal-head"><div><span class="eyebrow" data-i18n="This world">${escape(t('This world'))}</span>
          <h2 id="colour-ramp-studio-title" data-i18n="Colour ramps">${escape(t('Colour ramps'))}</h2></div>
          <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close Colour ramps'))}" data-i18n-attrs="aria-label">&times;</button></div>
        <div class="modal-body colour-ramp-body">
          <div class="colour-ramp-side">
            <ul class="colour-ramp-list" id="colour-ramp-list" aria-label="${escape(t('This world’s colour ramps'))}"></ul>
            <label class="colour-ramp-new"><span data-i18n="New ramp">${escape(t('New ramp'))}</span>
              <select id="colour-ramp-kind">${KINDS.map(([key, label]) => `<option value="${key}" data-i18n="${escape(label)}">${escape(t(label))}</option>`).join('')}</select></label>
            <button type="button" class="btn btn-ghost btn-sm" data-ramp-action="new" data-i18n="Add the ramp">${escape(t('Add the ramp'))}</button>
            <div class="colour-ramp-files">
              <button type="button" class="btn btn-ghost btn-sm" data-ramp-action="export" data-i18n="Export as a preset file">${escape(t('Export as a preset file'))}</button>
              <label class="btn btn-ghost btn-sm colour-ramp-import"><span data-i18n="Import a preset file">${escape(t('Import a preset file'))}</span>
                <input type="file" accept=".json,application/json" id="colour-ramp-import" hidden></label>
            </div>
          </div>
          <div class="colour-ramp-editor" id="colour-ramp-editor"></div>
        </div>
        <div class="modal-foot">
          <button type="button" class="btn btn-primary btn-sm" data-ramp-action="save" data-i18n="Save to this world">${escape(t('Save to this world'))}</button>
          <p id="colour-ramp-status" role="status" aria-live="polite"></p>
        </div>`;
      (doc.getElementById('app') || doc.body).append(host);
      host.querySelector('[data-panel-close]').addEventListener('click', () => close());
      host.addEventListener('cancel', event => { event.preventDefault(); close(); });
      host.addEventListener('click', onClick);
      host.addEventListener('input', onInput);
      host.addEventListener('change', onChange);
      return host;
    }

    function say(text) {
      session.status = text || '';
      const line = host?.querySelector('#colour-ramp-status');
      if (line) line.textContent = session.status;
    }

    function preview(ramp) {
      if (ramp.kind === 'realms') return bands(ramp.colours);
      if (ramp.kind === 'height') return gradient([...ramp.stops.sea, ...ramp.stops.land.filter(([at]) => at > 0)]);
      return gradient(ramp.stops);
    }

    function renderList() {
      const list = host.querySelector('#colour-ramp-list');
      if (!session.ramps.length) {
        list.innerHTML = `<li class="side-note">${escape(t('No ramps yet. Choose a kind and add one.'))}</li>`;
        return;
      }
      list.innerHTML = session.ramps.map((ramp, index) => `<li><button type="button" class="colour-ramp-pick${index === session.chosen ? ' is-active' : ''}"
          data-ramp-pick="${index}" aria-pressed="${index === session.chosen}"><span class="colour-ramp-chip" style="background:${preview(ramp)}"></span>
          <span>${escape(ramp.name)}</span><small>${escape(t(KINDS.find(([key]) => key === ramp.kind)?.[1] || ramp.kind))}</small></button></li>`).join('');
    }

    function stopRows(stops, group, unit) {
      return stops.map(([value, colour], index) => `<div class="colour-ramp-row">
          <input type="number" step="0.001" value="${escape(value)}" data-ramp-value="${group}:${index}" aria-label="${escape(t('Stop {number} value ({unit})', { number: index + 1, unit }))}">
          <span>${escape(unit)}</span>
          <input type="color" value="${escape(colour)}" data-ramp-colour="${group}:${index}" aria-label="${escape(t('Stop {number} colour', { number: index + 1 }))}">
          <button type="button" class="text-btn" data-ramp-remove="${group}:${index}" ${stops.length <= 2 ? 'disabled' : ''}
            aria-label="${escape(t('Remove stop {number}', { number: index + 1 }))}">${escape(t('Remove'))}</button></div>`).join('')
        + `<button type="button" class="btn btn-ghost btn-sm" data-ramp-add="${group}" ${stops.length >= MAX_STOPS ? 'disabled' : ''}>${escape(t('Add a stop'))}</button>`;
    }

    function renderEditor() {
      const editor = host.querySelector('#colour-ramp-editor');
      const ramp = session.ramps[session.chosen];
      if (!ramp) { editor.innerHTML = ''; return; }
      const where = {
        height: 'Use it in Render Studio, under Colours by height; its sea half joins the Colour gradient choices of the Ocean depth map.',
        temperature: 'It joins the Colour gradient choices of this world’s temperature maps.',
        precipitation: 'It joins the Colour gradient choices of this world’s maps measured in millimetres.',
        relative: 'It joins the Colour gradient choices of every map with a colour scale.',
        realms: 'A palette to keep and share: its colours in the order realms take them.',
      }[ramp.kind];
      let body = '';
      if (ramp.kind === 'height') {
        body = `<fieldset class="render-ramp"><legend>${escape(t('Land, by height above the sea'))}</legend>
            <div class="render-ramp-strip" style="background:${gradient(ramp.stops.land)}"></div>${stopRows(ramp.stops.land, 'land', 'm')}</fieldset>
          <fieldset class="render-ramp"><legend>${escape(t('Sea, by depth below it'))}</legend>
            <div class="render-ramp-strip" style="background:${gradient(ramp.stops.sea)}"></div>${stopRows(ramp.stops.sea, 'sea', 'm')}</fieldset>`;
      } else if (ramp.kind === 'realms') {
        body = `<div class="render-ramp-strip" style="background:${bands(ramp.colours)}"></div>
          <div class="colour-ramp-swatches">${ramp.colours.map((colour, index) => `<span class="colour-ramp-row">
            <input type="color" value="${escape(colour)}" data-ramp-colour="realms:${index}" aria-label="${escape(t('Realm colour {number}', { number: index + 1 }))}">
            <button type="button" class="text-btn" data-ramp-remove="realms:${index}" ${ramp.colours.length <= 2 ? 'disabled' : ''}
              aria-label="${escape(t('Remove realm colour {number}', { number: index + 1 }))}">${escape(t('Remove'))}</button></span>`).join('')}</div>
          <button type="button" class="btn btn-ghost btn-sm" data-ramp-add="realms" ${ramp.colours.length >= 32 ? 'disabled' : ''}>${escape(t('Add a colour'))}</button>`;
      } else {
        body = `<div class="render-ramp-strip" style="background:${gradient(ramp.stops)}"></div>${stopRows(ramp.stops, 'stops', LIMITS[ramp.kind][0])}`;
      }
      editor.innerHTML = `<label class="colour-ramp-name"><span>${escape(t('Name'))}</span>
          <input type="text" maxlength="60" value="${escape(ramp.name)}" data-ramp-name></label>
        <p class="side-note">${escape(t(where))}</p>${body}
        <button type="button" class="text-btn colour-ramp-delete" data-ramp-action="delete">${escape(t('Delete this ramp'))}</button>`;
    }

    function render() {
      if (!host) return;
      renderList();
      renderEditor();
      say(session.status);
    }

    /* --------------------------------------------------------------- edits */
    function stopsOf(ramp, group) {
      if (group === 'realms') return ramp.colours;
      if (group === 'stops') return ramp.stops;
      return ramp.stops[group];
    }

    function touched(text = t('Not saved yet.')) {
      session.dirty = true;
      session.status = text;
    }

    function onClick(event) {
      const target = event.target;
      const pick = target.closest?.('[data-ramp-pick]');
      if (pick) { session.chosen = Number(pick.dataset.rampPick); render(); return; }
      const ramp = session.ramps[session.chosen];
      const add = target.closest?.('[data-ramp-add]');
      if (add && ramp) {
        const group = add.dataset.rampAdd;
        if (group === 'realms') ramp.colours.push(ramp.colours[ramp.colours.length - 1]);
        else if (group === 'stops') ramp.stops = withStop(ramp.stops);
        else ramp.stops[group] = withStop(ramp.stops[group]);
        touched();
        render();
        return;
      }
      const remove = target.closest?.('[data-ramp-remove]');
      if (remove && ramp) {
        const [group, index] = remove.dataset.rampRemove.split(':');
        stopsOf(ramp, group).splice(Number(index), 1);
        touched();
        render();
        return;
      }
      const action = target.closest?.('[data-ramp-action]')?.dataset.rampAction;
      if (action === 'new') {
        const kind = host.querySelector('#colour-ramp-kind').value;
        const label = t(KINDS.find(([key]) => key === kind)?.[1] || kind);
        const row = { name: freshName(label, session.ramps), kind };
        if (kind === 'realms') row.colours = clone(STARTS.realms);
        else row.stops = clone(STARTS[kind]);
        session.ramps.push(row);
        session.chosen = session.ramps.length - 1;
        touched();
        render();
      } else if (action === 'delete' && ramp) {
        session.ramps.splice(session.chosen, 1);
        session.chosen = Math.max(0, session.chosen - 1);
        touched();
        render();
      } else if (action === 'save') {
        save();
      } else if (action === 'export') {
        exportPreset();
      }
    }

    function onInput(event) {
      const ramp = session.ramps[session.chosen];
      if (!ramp) return;
      if (event.target.matches?.('[data-ramp-name]')) {
        ramp.name = event.target.value;
        touched();
        renderList();
        say(session.status);
      }
    }

    function onChange(event) {
      const target = event.target;
      if (target.id === 'colour-ramp-import') { importPreset(target.files?.[0]); target.value = ''; return; }
      const ramp = session.ramps[session.chosen];
      const field = target.dataset?.rampValue || target.dataset?.rampColour;
      if (!ramp || !field) return;
      const [group, index] = field.split(':');
      const list = stopsOf(ramp, group);
      if (group === 'realms') list[Number(index)] = target.value;
      else if (target.dataset.rampValue) list[Number(index)][0] = Number(target.value);
      else list[Number(index)][1] = target.value;
      touched();
      render();
    }

    async function save() {
      const wrong = session.ramps.map(problem).findIndex(Boolean);
      if (wrong >= 0) {
        session.chosen = wrong;
        session.status = `${session.ramps[wrong].name || t('A ramp')}: ${problem(session.ramps[wrong])}`;
        render();
        return;
      }
      try {
        say(t('Saving…'));
        await persist(session.ramps);
        session.chosen = Math.min(session.chosen, Math.max(0, session.ramps.length - 1));
        session.status = t('Saved with this world.');
      } catch (error) {
        session.status = error.message;
      }
      render();
    }

    function exportPreset() {
      if (!session.ramps.length) { say(t('There are no ramps to export yet.')); return; }
      const blob = new win.Blob([JSON.stringify(presetOf(session.ramps), null, 2)], { type: 'application/json' });
      const name = `${String(state().activeWorldData?.name || 'world').replace(/[^\w.-]+/g, '-')}-colour-ramps.json`;
      const helpers = globalThis.AtlasHelpers;
      if (helpers?.saveBlob) {
        helpers.saveBlob(blob, name, { document: doc });
      } else {
        const link = doc.createElement('a');
        link.href = win.URL.createObjectURL(blob);
        link.download = name;
        link.click();
        win.setTimeout(() => win.URL.revokeObjectURL(link.href), 1000);
      }
      say(t('Exported {count} ramps.', { count: session.ramps.length }));
    }

    async function importPreset(file) {
      if (!file) return;
      try {
        const body = readPreset(await file.text());
        // Unsaved edits go first, then the file's ramps join them.
        if (session.dirty) await persist(session.ramps);
        const before = session.ramps.length;
        await persist(null, { preset: body });
        session.chosen = before;
        session.status = t('Added {count} ramps from the file.', { count: session.ramps.length - before });
      } catch (error) {
        session.status = error.message;
      }
      render();
    }

    /* ---------------------------------------------------------- open/close */
    async function open(trigger = null) {
      if (!state().activeWorldId) return;
      returnFocus = trigger || doc.activeElement;
      build();
      // An unsaved draft of this world's ramps is picked up where it was
      // left (close() says so); anything else is read afresh.
      const draft = session.dirty && session.worldId === state().activeWorldId;
      session.status = draft ? t('Not saved yet.') : '';
      if (!draft) {
        try { await load(true); } catch (_error) { session.status = t('The colour ramps could not be read.'); }
        session.dirty = false;
      }
      session.chosen = Math.min(session.chosen, Math.max(0, session.ramps.length - 1));
      render();
      if (!host.open) host.showModal?.();
    }

    function close() {
      if (session.dirty) {
        // Kept until the next open of this world: a draft, not a loss.
        say(t('Not saved yet.'));
      }
      host?.close?.();
      returnFocus?.focus?.();
    }

    /* Height ramps for Render Studio's Colours by height. */
    function heightRamps() {
      return session.worldId === state().activeWorldId ? session.ramps.filter(row => row.kind === 'height') : [];
    }

    /* A composition's colours by height kept as one of the world's ramps. */
    async function keep(ramp) {
      await load();
      const ramps = [...session.ramps, ramp];
      const issue = problem(ramp);
      if (issue) throw new Error(issue);
      return persist(ramps);
    }

    function init() {
      doc.addEventListener('click', event => {
        const opener = event.target?.closest?.('[data-colour-ramps-open]');
        if (!opener) return;
        event.preventDefault();
        open(opener);
      });
    }

    return Object.freeze({ init, open, close, load, heightRamps, keep, isOpen: () => Boolean(host?.open) });
  }

  const api = { create, gradient, bands, freshName, withStop, problem, readPreset, presetOf, KINDS, LIMITS, STARTS, PRESET_FORMAT };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    api.instance = create({ doc: document, win: window });
    api.instance.init();
  }
  return Object.freeze(api);
}));
