/* The contagion map for the Journey Lab (world/contagion.py), opened from
   its "From this town" buttons and from the news table.

   A plague, a heresy, the printing press, gunpowder or a rumour let loose
   in one town on a Chronicle date spreads town to town over the saved
   ground: by the carrier's roads and rivers between towns whose ground
   meets, by ship between ports, held back by quarantined realms' borders.
   The panel sits beside the map; the run is drawn on the map as each
   town's share infectious, with the link that brought it, and a scrubber
   plays it day by day. The table lists every town's arrival, peak and toll.

   Downloads: the table as CSV and the run as a GIF, WebP, MP4 or WebM
   (world/animation_exports.py). Logging writes the run into the Chronicle
   as one era through its own edit, which one Undo there takes back. */
(function attachAtlasTravelContagion(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTravelContagion = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function travelContagionModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  // The app's state is a script-level binding in app.js, not a window property.
  const appState = () => (typeof state !== 'undefined' ? state : globalThis.state) || {};
  const language = () => globalThis.__atlasInterfaceLanguage?.language?.() || 'en';
  const count = value => {
    try { return new Intl.NumberFormat(language()).format(Math.round(Number(value) || 0)); } catch (_error) { return String(Math.round(Number(value) || 0)); }
  };

  // world/contagion.py KINDS: what each kind starts from.
  const KINDS = Object.freeze({
    plague: Object.freeze({ carrier: 'caravan', spread: 2.2, incubation: 5, contagious: 8, mortality: 35, maritime: 1.5, traffic: 1, horizon: 540 }),
    heresy: Object.freeze({ carrier: 'foot', spread: 2.5, incubation: 21, contagious: 90, mortality: 0, maritime: 0.8, traffic: 1, horizon: 1460 }),
    printing: Object.freeze({ carrier: 'caravan', spread: 2.6, incubation: 45, contagious: 180, mortality: 0, maritime: 1.3, traffic: 1, horizon: 7300 }),
    gunpowder: Object.freeze({ carrier: 'march', spread: 2.4, incubation: 30, contagious: 120, mortality: 0, maritime: 1, traffic: 1, horizon: 3650 }),
    rumour: Object.freeze({ carrier: 'courier', spread: 3, incubation: 0.5, contagious: 4, mortality: 0, maritime: 1, traffic: 1, horizon: 60 }),
  });
  const kindWord = id => ({
    plague: t('A plague'), heresy: t('A heresy'), printing: t('The printing press'),
    gunpowder: t('Gunpowder'), rumour: t('A rumour'),
  }[id] || id);
  // world/contagion.py CARRIERS.
  const CARRIERS = Object.freeze(['foot', 'horse', 'caravan', 'courier', 'march', 'riverboat']);
  // The numbers a run takes: [field, label, step, lowest, highest].
  const NUMBERS = Object.freeze([
    ['threshold', 'Neighbours needed to adopt (%)', 1, 1, 100],
    ['spread', 'Each carrier passes it to', 0.1, 0.1, 12],
    ['incubation', 'Days before it shows', 0.5, 0, 400],
    ['contagious', 'Days it is passed on', 0.5, 0.5, 4000],
    ['mortality', 'Of those who catch it, die (%)', 1, 0, 100],
    ['maritime', 'Weight of sea trade', 0.1, 0, 5],
    ['traffic', 'Traffic between towns', 0.1, 0.1, 10],
    ['horizon', 'Days to follow', 1, 7, 36500],
  ]);
  // The wave on the map: a plague's red, a rumour's amber, an idea's gold.
  const HOT = Object.freeze({ plague: 'var(--danger)', rumour: 'var(--warning)' });

  let doc = null;
  let panel = null;
  let view = null;
  let version = 0;
  let animation = null;

  function base(worldId) {
    return `/api/worlds/${encodeURIComponent(worldId)}/travel`;
  }

  function node(id) {
    return panel?.querySelector(`#${id}`) || null;
  }

  function status(text) {
    const el = node('travel-contagion-status');
    if (el) el.textContent = text;
  }

  function activeSubject() {
    const closer = ownMap()?.subjectKey?.();
    if (closer) return closer;
    if (!planetShown()) {
      const cat = appState().travelCatalog;
      if (cat?.scope === 'region' && cat.region) return `region:${cat.region}:${cat.level || 'standard'}`;
      return 'region';
    }
    return '';
  }

  function catalog() {
    if (view?.catalog) return view.catalog;
    return appState().travelCatalog || { places: [], modes: [], seasons: [] };
  }

  function numberField([field, label, step, low, high]) {
    return `<label><span data-i18n="${escape(label)}">${escape(t(label))}</span>
      <input id="travel-contagion-${field}" data-contagion-number="${field}" type="number" step="${step}" min="${low}" max="${high}"></label>`;
  }

  function buildPanel() {
    if (panel?.isConnected) return panel;
    panel = doc.createElement('dialog');
    panel.id = 'travel-contagion';
    panel.className = 'society-dialog travel-sheet-panel travel-contagion-panel';
    panel.setAttribute('aria-labelledby', 'travel-contagion-title');
    panel.innerHTML = `<div class="modal-head"><div><span class="eyebrow" data-i18n="Journey laboratory">${escape(t('Journey laboratory'))}</span>
      <h2 id="travel-contagion-title" data-i18n="Contagion map">${escape(t('Contagion map'))}</h2></div>
      <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close contagion map'))}" data-i18n-attrs="aria-label">&times;</button></div>
      <div class="modal-body society-body">
        <p id="travel-contagion-model" class="side-note" aria-live="polite"></p>
        <div id="travel-contagion-way-choice" class="travel-contagion-way-choice" hidden>
          <label><input type="checkbox" id="travel-contagion-way" checked> <span data-i18n="Carried along your drawn route">${escape(t('Carried along your drawn route'))}</span></label>
          <p class="side-note" data-i18n="A party sets out from the first town on your line and brings it to every town the line passes, on the day it gets there. From each it spreads as usual. Closed borders do not stop the party.">${escape(t('A party sets out from the first town on your line and brings it to every town the line passes, on the day it gets there. From each it spreads as usual. Closed borders do not stop the party.'))}</p>
        </div>
        <div class="society-controls" data-field-tip="Set {field} for the route simulation.">
          <label><span data-i18n="Spreading">${escape(t('Spreading'))}</span><select data-tip="Choose what travels between settlements." id="travel-contagion-kind">${Object.keys(KINDS).map(id =>
            `<option value="${id}">${escape(kindWord(id))}</option>`).join('')}</select></label>
          <label><span data-i18n="Starts in">${escape(t('Starts in'))}</span><select data-tip="Choose the settlement where the route simulation begins." id="travel-contagion-origin"></select></label>
          <label><span data-i18n="Chronicle year">${escape(t('Chronicle year'))}</span>
            <input id="travel-contagion-year" type="number" step="1" value="1"></label>
          <label><span data-i18n="Day of the year">${escape(t('Day of the year'))}</span>
            <input id="travel-contagion-day" type="number" step="1" min="1" value="1"></label>
          <label><span data-i18n="Season">${escape(t('Season'))}</span><select id="travel-contagion-season"></select></label>
          <label><span data-i18n="Carried by">${escape(t('Carried by'))}</span><select id="travel-contagion-carrier"></select></label>
          ${NUMBERS.map(numberField).join('')}
        </div>
        <details class="travel-contagion-borders">
          <summary data-i18n="Closed borders">${escape(t('Closed borders'))}</summary>
          <p class="side-note" data-i18n="A quarantined realm lets only what the strictness allows across its borders, both ways.">${escape(t('A quarantined realm lets only what the strictness allows across its borders, both ways.'))}</p>
          <div id="travel-contagion-realms" class="travel-contagion-realms"></div>
          <div class="society-controls" data-field-tip="Set {field} for the route simulation.">
            <label><span data-i18n="Strictness (%)">${escape(t('Strictness (%)'))}</span>
              <input id="travel-contagion-strictness" type="number" step="1" min="0" max="100" value="90"></label>
            <label><span data-i18n="Borders close">${escape(t('Borders close'))}</span><select id="travel-contagion-closing">
              <option value="start" data-i18n="From the first day">${escape(t('From the first day'))}</option>
              <option value="arrival" data-i18n="Once it reaches the realm">${escape(t('Once it reaches the realm'))}</option></select></label>
          </div>
        </details>
        <div class="travel-contagion-run">
          <button type="button" data-tip="Run the map to read arrival dates along the routes." id="travel-contagion-start" class="btn btn-primary btn-sm" data-i18n="Let it spread">${escape(t('Let it spread'))}</button>
        </div>
        <div id="travel-contagion-body"></div>
        <details id="travel-contagion-export" class="animation-export">
          <summary data-i18n="Export animation">${escape(t('Export animation'))}</summary>
          <p class="side-note" data-i18n="The spread as it plays here, drawn on the relief, with the date and the toll beneath.">${escape(t('The spread as it plays here, drawn on the relief, with the date and the toll beneath.'))}</p>
          <div class="animation-export-options">
            <label data-i18n="Format">${escape(t('Format'))} <select data-animation-format><option value="gif" data-i18n="GIF loop">${escape(t('GIF loop'))}</option><option value="webp" data-i18n="Animated WebP">${escape(t('Animated WebP'))}</option><option value="mp4" selected data-i18n="MP4 video">${escape(t('MP4 video'))}</option><option value="webm" data-i18n="WebM video">${escape(t('WebM video'))}</option></select></label>
            <label data-i18n="Width">${escape(t('Width'))} <select data-animation-width><option value="640">640 px</option><option value="960" selected>960 px</option><option value="1280">1280 px</option></select></label>
            <label data-i18n="Frames">${escape(t('Frames'))} <input data-animation-frames type="number" min="4" max="96" value="60" step="1"></label>
            <label data-i18n="Frames / second">${escape(t('Frames / second'))} <input data-animation-fps type="number" min="1" max="12" value="8" step="1"></label>
          </div>
          <div class="animation-export-actions">
            <button data-animation-start type="button" class="btn btn-ghost btn-sm" data-i18n="Export the spread">${escape(t('Export the spread'))}</button>
            <button data-animation-stop type="button" class="btn btn-ghost btn-sm" hidden data-i18n="Stop export">${escape(t('Stop export'))}</button>
            <a data-animation-download class="btn btn-ghost btn-sm" download hidden data-i18n="Download animation">${escape(t('Download animation'))}</a>
            <a data-animation-info class="btn btn-ghost btn-sm" download hidden data-i18n="Export details">${escape(t('Export details'))}</a>
          </div>
          <p data-animation-status class="side-note" role="status" aria-live="polite"></p>
        </details>
      </div>
      <div class="modal-foot society-actions">
        <button type="button" class="btn btn-ghost btn-sm" id="travel-contagion-csv" disabled data-i18n="Table as CSV">${escape(t('Table as CSV'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" id="travel-contagion-log" disabled data-i18n="Log it in the Chronicle">${escape(t('Log it in the Chronicle'))}</button>
        <p id="travel-contagion-status" role="status" aria-live="polite"></p></div>`;
    (doc.getElementById('app') || doc.body).append(panel);
    // Not modal, so the browser's Escape does not reach it: closed here.
    panel.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      event.preventDefault();
      close();
    });
    panel.querySelector('[data-panel-close]').addEventListener('click', close);
    panel.addEventListener('close', () => { stopPlaying(); hideLayer(); });
    panel.addEventListener('change', event => {
      if (event.target.id === 'travel-contagion-kind') fillKind(event.target.value);
      if (event.target.id === 'travel-contagion-way') syncWay();
      if (event.target.id === 'travel-contagion-frame') showFrame(Number(event.target.value));
    });
    panel.addEventListener('input', event => {
      if (event.target.id === 'travel-contagion-frame') {
        stopPlaying();
        showFrame(Number(event.target.value));
      }
    });
    panel.addEventListener('click', event => {
      if (event.target.closest?.('#travel-contagion-start')) run();
      if (event.target.closest?.('#travel-contagion-play')) togglePlay();
      if (event.target.closest?.('#travel-contagion-csv')) download();
      if (event.target.closest?.('#travel-contagion-log')) logChronicle();
    });
    const Animations = typeof module !== 'undefined' && module.exports
      ? require('./animation-exports.js') : globalThis.AtlasAnimationExports;
    animation = Animations?.create({ document: doc, window: doc.defaultView || globalThis,
      fetch: (...args) => view.fetch(...args), id: 'travel-contagion-export',
      source: () => ({ kind: 'contagion', world_id: view?.worldId || '', spread: inputs(),
        ...globalThis.AtlasContinentMaps?.discSheet?.named() }) });
    animation?.init();
    return panel;
  }

  function fillKind(kind) {
    const preset = KINDS[kind] || KINDS.plague;
    const rumour = kind === 'rumour';
    const idea = !rumour && kind !== 'plague';
    const model = rumour ? 'Maki–Thompson rumour. A teller falls silent after meeting someone who already knows.'
      : idea ? 'Threshold model. The first town starts adopting. Other towns follow when enough of their neighbours have adopted.'
      : 'SEIR model. People move from susceptible to exposed, infectious and then removed.';
    const explanation = node('travel-contagion-model');
    explanation.dataset.i18n = model;
    explanation.textContent = t(model);
    for (const [field, originalLabel] of NUMBERS) {
      const input = node(`travel-contagion-${field}`);
      if (!input) continue;
      const label = input.closest('label');
      const hidden = (field === 'threshold' && !idea)
        || (field === 'spread' && idea) || (field === 'incubation' && rumour)
        || (['mortality', 'contagious'].includes(field) && (idea || rumour));
      label.hidden = hidden;
      input.disabled = hidden;
      const key = rumour && field === 'spread' ? 'Conversations per teller per day'
        : idea && field === 'incubation' ? 'Typical days to adopt' : originalLabel;
      const caption = label.querySelector('span');
      caption.dataset.i18n = key;
      caption.textContent = t(key);
      input.value = String(field === 'threshold' ? 25 : preset[field]);
    }
    const carrier = node('travel-contagion-carrier');
    if (carrier && [...carrier.options].some(option => option.value === preset.carrier)) carrier.value = preset.carrier;
  }

  function fillControls(origin) {
    const data = catalog();
    const select = node('travel-contagion-origin');
    select.innerHTML = data.places.map(place => `<option value="${escape(place.id)}">${escape(place.name)}${
      place.realm ? ` · ${escape(place.realm)}` : ''}</option>`).join('');
    if (origin && data.places.some(place => place.id === origin)) select.value = origin;
    const season = node('travel-contagion-season');
    const prior = season.value || doc.getElementById('travel-season')?.value || 'annual';
    season.innerHTML = (data.seasons || []).map(row => `<option value="${escape(row.id)}">${escape(t(row.label))}</option>`).join('');
    season.value = (data.seasons || []).some(row => row.id === prior) ? prior : 'annual';
    const carrier = node('travel-contagion-carrier');
    const modes = (data.modes || []).filter(mode => CARRIERS.includes(mode.id));
    carrier.innerHTML = modes.map(mode => `<option value="${escape(mode.id)}">${escape(t(mode.label))}</option>`).join('');
    const realms = [...new Set(data.places.map(place => place.realm).filter(Boolean))].sort((a, b) => a.localeCompare(b));
    const host = node('travel-contagion-realms');
    const kept = new Set(chosenRealms());
    host.innerHTML = realms.length ? realms.map(name => `<label class="travel-contagion-realm"><input type="checkbox" value="${escape(name)}"${
      kept.has(name) ? ' checked' : ''}> <span>${escape(name)}</span></label>`).join('')
      : `<p class="side-note">${escape(t('This world has no realms to close.'))}</p>`;
    fillKind(node('travel-contagion-kind').value);
  }

  /* The line drawn by hand in Travel (travel.js), if this map can use it:
     the party's way is over the whole planet. */
  function drawnWay() {
    const drawn = appState().travelDrawn;
    return drawn && drawn.worldId === view?.worldId && !(view.subject || activeSubject()) ? drawn.points : null;
  }

  function usesWay() {
    return Boolean(drawnWay() && node('travel-contagion-way')?.checked);
  }

  function syncWay() {
    const choice = node('travel-contagion-way-choice');
    if (choice) choice.hidden = !drawnWay();
    const origin = node('travel-contagion-origin');
    // Its first town is where it starts.
    if (origin) origin.closest('label').hidden = usesWay();
  }

  function chosenRealms() {
    return [...(panel?.querySelectorAll('#travel-contagion-realms input:checked') || [])].map(input => input.value);
  }

  function inputs() {
    const value = id => node(`travel-contagion-${id}`)?.value ?? '';
    const out = {
      kind: value('kind') || 'plague', origin: value('origin'), season: value('season') || 'annual',
      carrier: value('carrier'), year: value('year'), day: value('day'), strictness: value('strictness'),
      closing: value('closing') || 'start', quarantine: chosenRealms().join('|'),
      subject: view?.subject || activeSubject(),
    };
    for (const [field] of NUMBERS) {
      if (!node(`travel-contagion-${field}`)?.disabled) out[field] = value(field);
    }
    if (usesWay()) {
      out.way = drawnWay().map(([lon, lat]) => `${lon.toFixed(4)},${lat.toFixed(4)}`).join(';');
      out.origin = '';
    }
    return out;
  }

  function query(values) {
    return new URLSearchParams(Object.entries(values).filter(([, value]) => value !== '' && value != null)).toString();
  }

  /* --- the map layer ------------------------------------------------------ */

  /* The towns on the Journey Lab's map, which is the whole planet's plate
     in the world's projection, as the reach map's bands are laid. */
  function planetShown() {
    const scope = doc.getElementById('travel-scope');
    return !scope || scope.hidden || doc.getElementById('travel-scope-planet')?.getAttribute('aria-pressed') === 'true';
  }

  function overlay() {
    const stage = doc.getElementById('travel-map-stage');
    if (!stage) return null;
    let svg = doc.getElementById('travel-contagion-overlay');
    if (!svg) {
      svg = doc.createElementNS('http://www.w3.org/2000/svg', 'svg');
      svg.id = 'travel-contagion-overlay';
      svg.setAttribute('class', 'travel-contagion-overlay');
      svg.setAttribute('viewBox', '0 0 1000 500');
      svg.setAttribute('preserveAspectRatio', 'none');
      svg.setAttribute('aria-hidden', 'true');
      stage.append(svg);
    }
    return svg;
  }

  function regionBox(frame) {
    if (!frame || !(frame.width > 0) || !(frame.height > 0)) return { left: 0, top: 0, width: 1, height: 1 };
    const aspect = (frame.width / frame.height) / 2;
    return aspect <= 1 ? { left: (1 - aspect) / 2, top: 0, width: aspect, height: 1 }
      : { left: 0, top: (1 - 1 / aspect) / 2, width: 1, height: 1 / aspect };
  }

  function fraction(row, frame) {
    if (!planetShown() && Array.isArray(row.at) && row.at.length === 2) {
      const box = regionBox(frame || appState().travelCatalog?.frame);
      return { x: (box.left + Number(row.at[0]) * box.width) * 1000, y: (box.top + Number(row.at[1]) * box.height) * 500 };
    }
    const projection = String(appState().mapPresentation?.projection || 'equal-earth');
    const lens = globalThis.AtlasMapProjection;
    const lon = Number(row.lon);
    const lat = Number(row.lat);
    if (!Number.isFinite(lon) || !Number.isFinite(lat)) return null;
    if (lens?.toFraction) {
      const point = lens.toFraction(projection, lon, lat);
      return point && Number.isFinite(point.x) && Number.isFinite(point.y) ? { x: point.x * 1000, y: point.y * 500 } : null;
    }
    return { x: (lon + 180) / 360 * 1000, y: (90 - lat) / 180 * 500 };
  }

  /* A continent or region map open in the World workspace gets the reached
     towns and transmission links directly on its frame. */
  function ownMap() {
    const maps = globalThis.AtlasContinentMaps?.instance;
    return maps?.isOpen?.() ? maps : null;
  }

  function hideLayer() {
    const svg = doc?.getElementById?.('travel-contagion-overlay');
    if (svg) svg.innerHTML = '';
    globalThis.AtlasContinentMaps?.instance?.setToolLayer?.('travel-contagion', null);
  }

  /* The drawn way itself, bent as the map's projection bends the ground and
     parted where the map's edge parts it. */
  function wayMarkup(data) {
    const points = data.way?.points;
    if (!points) return [];
    const edge = appState().activeWorldData?.flat_world?.edge;
    const along = globalThis.AtlasTravelDraw?.linePoints?.(points, { wraps: edge !== 'sea', wrapsY: edge === 'wrap' }) || points;
    const runs = [[]];
    along.forEach(([lon, lat]) => {
      const at = fraction({ lon, lat }, data.frame);
      const last = runs.at(-1).at(-1);
      if (!at || (last && Math.hypot(last.x - at.x, last.y - at.y) > 200)) runs.push([]);
      if (at) runs.at(-1).push(at);
    });
    return runs.filter(run => run.length > 1).map(run => `<polyline class="travel-contagion-way" points="${
      run.map(at => `${at.x.toFixed(1)},${at.y.toFixed(1)}`).join(' ')}"></polyline>`);
  }

  function drawLayer(index) {
    const data = view?.data;
    if (!data) return;
    const day = data.frames.days[index] ?? 0;
    const towns = view.byId;
    const biggest = Math.max(1, ...data.towns.map(row => row.population || 0));
    const hot = HOT[data.kind] || 'var(--accent)';
    const svg = overlay();
    if (svg) {
      const lines = wayMarkup(data);
      const dots = [];
      data.frames.order.forEach((id, position) => {
        const row = towns.get(id);
        const at = view.points.get(id);
        if (!row || !at) return;
        const reached = row.day != null && row.day <= day;
        if (!reached) {
          dots.push(`<circle class="travel-contagion-quiet" cx="${at.x.toFixed(1)}" cy="${at.y.toFixed(1)}" r="1.6"></circle>`);
          return;
        }
        const from = row.from ? view.points.get(row.from) : null;
        if (from && row.by !== 'way' && Math.abs(from.x - at.x) < 500) {
          lines.push(`<line class="travel-contagion-link${row.by === 'sea' ? ' is-sea' : ''}" x1="${from.x.toFixed(1)}" y1="${from.y.toFixed(1)}" x2="${at.x.toFixed(1)}" y2="${at.y.toFixed(1)}"></line>`);
        }
        const share = Math.min(1, (data.frames.infectious[index]?.[position] || 0) / 100);
        const radius = 2.5 + 7 * Math.sqrt((row.population || 0) / biggest);
        dots.push(`<circle class="travel-contagion-town" cx="${at.x.toFixed(1)}" cy="${at.y.toFixed(1)}" r="${radius.toFixed(1)}"
          style="fill:color-mix(in srgb, ${hot} ${Math.round(20 + share * 80)}%, var(--sheet))"></circle>`);
      });
      const origin = view.points.get(data.origin.id);
      const star = origin ? `<circle class="travel-contagion-origin" cx="${origin.x.toFixed(1)}" cy="${origin.y.toFixed(1)}" r="11"></circle>` : '';
      svg.innerHTML = lines.join('') + dots.join('') + star;
    }
    const maps = ownMap();
    if (maps) {
      const spreadLines = [];
      const spreadPoints = [];
      const colour = data.kind === 'plague' ? '#c83d32' : data.kind === 'rumour' ? '#d98a2b' : '#d4a63a';
      data.frames.order.forEach((id, position) => {
        const row = towns.get(id);
        if (!row) return;
        const reached = row.day != null && row.day <= day;
        if (!reached) return;
        const fromRow = row.from && row.by !== 'way' ? towns.get(row.from) : null;
        if (fromRow) {
          spreadLines.push({
            points: [[fromRow.lon, fromRow.lat], [row.lon, row.lat]],
            colour: row.by === 'sea' ? '#3f86b8' : colour,
            width: 2,
            ...(row.by === 'sea' ? { dash: [6, 4] } : {}),
          });
        }
        const share = Math.min(1, (data.frames.infectious[index]?.[position] || 0) / 100);
        spreadPoints.push({
          id: String(row.id),
          lat: row.lat,
          lon: row.lon,
          colour,
          radius: Math.round(4 + 5 * Math.sqrt((row.population || 0) / biggest) + share * 3),
          label: row.name,
        });
      });
      maps.setToolLayer?.('travel-contagion', {
        lines: spreadLines.slice(0, 600),
        points: spreadPoints.slice(0, 400),
      });
    }
  }

  /* --- the panel's reading ---------------------------------------------- */

  function curve(data) {
    const totals = data.frames.totals;
    const plague = data.kind === 'plague';
    const top = Math.max(1, ...totals.map(row => (plague ? row.dead : row.cases)));
    const towns = Math.max(1, data.totals.of);
    const last = Math.max(1, totals.length - 1);
    const path = values => values.map((value, index) => `${(index / last * 300).toFixed(1)},${(58 - value * 56).toFixed(1)}`).join(' ');
    return `<svg class="travel-contagion-curve" viewBox="0 0 300 60" preserveAspectRatio="none" role="img"
        aria-label="${escape(t('Towns reached and the toll over the days'))}" data-i18n-attrs="aria-label">
      <polyline class="travel-contagion-curve-towns" points="${path(totals.map(row => row.towns / towns))}"></polyline>
      <polyline class="travel-contagion-curve-toll" points="${path(totals.map(row => (plague ? row.dead : row.cases) / top))}"></polyline>
      <line id="travel-contagion-now" class="travel-contagion-now" x1="0" x2="0" y1="0" y2="60"></line></svg>`;
  }

  function markup(data) {
    const plague = data.kind === 'plague';
    const names = view.byId;
    const totals = data.totals;
    const realms = data.by_realm.map(row => `<li><strong>${escape(row.realm)}</strong>
      <span class="side-note">${escape(t('day {day} · {towns} towns · {toll}', { day: row.day, towns: row.towns,
        toll: plague ? t('{dead} dead', { dead: count(row.dead) }) : t('{people} people', { people: count(row.cases) }) }))}</span></li>`).join('');
    const rows = data.towns.slice(0, 300).map(row => `<tr><td>${escape(row.name)}</td><td class="side-note">${escape(row.realm || '')}</td>
      <td>${row.day == null ? '—' : `${escape(row.date || '')} <span class="side-note">${escape(t('day {day}', { day: row.day }))}</span>`}</td>
      <td>${row.from ? `${escape(names.get(row.from)?.name || '')} <span class="side-note">${escape(row.by === 'sea' ? t('by sea') : row.by === 'way' ? t('on your drawn route') : t('by land'))}</span>` : '—'}</td>
      <td class="society-num">${row.day == null ? '—' : `${escape(String(row.peak_share))}%`}</td>
      <td class="society-num">${row.day == null ? '—' : escape(count(plague ? row.dead : row.cases))}</td></tr>`).join('');
    return `<p class="side-note">${escape(t('{thing} from {town} on {date}, carried by {carrier}: {towns} of {of} towns reached, the last on day {day}.', {
      thing: kindWord(data.kind), town: data.origin.name, date: data.start_date, carrier: t(data.carrier_label),
      towns: totals.towns, of: totals.of, day: totals.last_day }))}</p>
      <div class="travel-contagion-timeline">
        <button type="button" id="travel-contagion-play" class="btn btn-ghost btn-sm" aria-pressed="false" data-i18n="Play">${escape(t('Play'))}</button>
        <input id="travel-contagion-frame" type="range" min="0" max="${data.frames.days.length - 1}" step="1" value="0"
          aria-label="${escape(t('Day of the spread'))}" data-i18n-attrs="aria-label">
      </div>
      <p id="travel-contagion-when" class="travel-contagion-when" aria-live="off"></p>
      ${curve(data)}
      <p class="side-note travel-contagion-key"><span class="travel-contagion-key-towns"></span>${escape(t('Towns reached'))}
        <span class="travel-contagion-key-toll"></span>${escape(plague ? t('The dead') : t('People reached'))}</p>
      ${realms ? `<ul class="travel-reach-bands">${realms}</ul>` : ''}
      <div class="society-table"><table><thead><tr><th data-i18n="Town">${escape(t('Town'))}</th><th data-i18n="Realm">${escape(t('Realm'))}</th>
        <th data-i18n="Arrives">${escape(t('Arrives'))}</th><th data-i18n="Brought from">${escape(t('Brought from'))}</th>
        <th data-i18n="Peak">${escape(t('Peak'))}</th><th>${escape(plague ? t('Dead') : t('Reached'))}</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  }

  function showFrame(index) {
    const data = view?.data;
    if (!data) return;
    const last = data.frames.days.length - 1;
    const at = Math.max(0, Math.min(last, Math.round(index) || 0));
    view.frame = at;
    const slider = node('travel-contagion-frame');
    if (slider && Number(slider.value) !== at) slider.value = String(at);
    const total = data.frames.totals[at] || {};
    const when = node('travel-contagion-when');
    const reading = t('Day {day}: {towns} towns reached, {sick} carrying it, {toll}', {
      day: data.frames.days[at], towns: total.towns || 0, sick: count(total.sick),
      toll: data.kind === 'plague' ? t('{dead} dead', { dead: count(total.dead) }) : t('{people} people', { people: count(total.cases) }) });
    if (when) when.textContent = reading;
    // The slider says the day and the toll, not the frame's number.
    slider?.setAttribute('aria-valuetext', reading);
    const now = node('travel-contagion-now');
    if (now) {
      const x = (at / Math.max(1, last) * 300).toFixed(1);
      now.setAttribute('x1', x);
      now.setAttribute('x2', x);
    }
    drawLayer(at);
  }

  function stopPlaying() {
    if (!view) return;
    view.playing = false;
    if (view.timer) (doc?.defaultView || globalThis).clearTimeout(view.timer);
    view.timer = 0;
    const button = node('travel-contagion-play');
    if (button) {
      button.setAttribute('aria-pressed', 'false');
      button.textContent = t('Play');
    }
  }

  function togglePlay() {
    if (!view?.data) return;
    if (view.playing) { stopPlaying(); drawLayer(view.frame); return; }
    const last = view.data.frames.days.length - 1;
    if (view.frame >= last) showFrame(0);
    view.playing = true;
    const button = node('travel-contagion-play');
    button?.setAttribute('aria-pressed', 'true');
    if (button) button.textContent = t('Pause');
    const win = doc.defaultView || globalThis;
    const tick = () => {
      if (!view?.playing || !panel?.open) return;
      if (view.frame >= last) { stopPlaying(); drawLayer(view.frame); return; }
      showFrame(view.frame + 1);
      view.timer = win.setTimeout(tick, 110);
    };
    view.timer = win.setTimeout(tick, 110);
  }

  async function run() {
    if (!view || !panel?.open) return;
    syncWay();
    const value = inputs();
    if (!value.origin && !value.way) { status(t('Choose the town it starts in')); return; }
    const token = ++version;
    stopPlaying();
    status(t('Following it from town to town…'));
    node('travel-contagion-start').disabled = true;
    try {
      const response = await view.fetch(`${base(view.worldId)}/contagion?${query({ ...value, lang: language() === 'en' ? '' : language() })}`);
      const body = await response.json().catch(() => ({}));
      if (token !== version) return;
      if (!response.ok) throw new Error(globalThis.AtlasInterfaceLanguage?.say?.(body.i18n?.error, body.error) || body.error
        || t('The spread could not be reckoned'));
      // The dates and labels are the server's words, said in the reader's language.
      const data = globalThis.AtlasInterfaceLanguage?.sayAll?.(body) ?? body;
      view.data = data;
      view.byId = new Map(data.towns.map(row => [row.id, row]));
      view.points = new Map(data.towns.map(row => [row.id, fraction(row, data.frame)]).filter(([, at]) => at));
      node('travel-contagion-body').innerHTML = markup(data);
      node('travel-contagion-csv').disabled = false;
      node('travel-contagion-log').disabled = false;
      showFrame(data.frames.days.length - 1);
      status('');
    } catch (error) {
      if (token === version) {
        hideLayer();
        status(error.message);
      }
    } finally {
      if (token === version) node('travel-contagion-start').disabled = false;
    }
  }

  async function download() {
    if (!view?.data) return;
    status(t('Preparing the download…'));
    try {
      const settings = view.data.settings;
      const response = await view.fetch(`${base(view.worldId)}/contagion/file?${query({ ...settings,
        quarantine: (settings.quarantine || []).join('|'), format: 'csv' })}`);
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.error || t('The download could not be made'));
      }
      const Helpers = globalThis.AtlasHelpers;
      const stem = t('{thing} from {town}', { thing: kindWord(view.data.kind), town: view.data.origin.name });
      Helpers.saveBlob(await response.blob(), `${Helpers.safeFilename(stem)}.csv`, { document: doc });
      status(t('Downloaded.'));
    } catch (error) {
      status(error.message);
    }
  }

  /* The run as one era of the Chronicle, through the Chronicle's own edit;
     writing the same run again adds nothing. */
  async function logChronicle() {
    const record = view?.data?.chronicle;
    if (!record) return;
    status(t('Writing it into the Chronicle…'));
    try {
      const response = await view.fetch(`/api/worlds/${encodeURIComponent(view.worldId)}/historical-map`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'write_events', era: record.era, events: record.events }),
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.error || t('The Chronicle could not be written'));
      status(t('Written into the Chronicle as “{era}”: {events} dated events. Undo in the Chronicle takes it back.', {
        era: record.era.title, events: record.events.length }));
    } catch (error) {
      status(error.message);
    }
  }

  async function loadCatalog(worldId, fetcher, subject = '') {
    const endpoint = subject
      ? `${base(worldId)}/contagion/places?${query({ subject })}`
      : `${base(worldId)}/places`;
    const response = await fetcher(endpoint);
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.error || t('The spread could not be reckoned'));
    return body;
  }

  /* Opens the panel: { document, fetch, worldId, origin, kind, subject }. */
  async function open(options = {}) {
    doc = options.document || globalThis.document;
    const worldId = options.worldId || appState().activeWorldId;
    if (!doc || !worldId) return null;
    const fetcher = options.fetch || ((...args) => globalThis.fetch(...args));
    const subject = options.subject !== undefined ? String(options.subject || '') : activeSubject();
    if (!view || view.worldId !== worldId || view.subject !== subject) {
      if (view) stopPlaying();
      view = { worldId, subject, fetch: fetcher, data: null, catalog: null, frame: 0, playing: false, timer: 0,
        byId: new Map(), points: new Map() };
      if (panel) {
        node('travel-contagion-body').innerHTML = '';
        node('travel-contagion-csv').disabled = true;
        node('travel-contagion-log').disabled = true;
      }
      hideLayer();
    }
    buildPanel();
    const onMapStudio = Boolean(doc.getElementById('tab-studio')?.classList?.contains('active'));
    if (onMapStudio) panel.dataset.mapAnchored = '1';
    else delete panel.dataset.mapAnchored;
    // The From-town sheets sit in the same place beside the map.
    globalThis.AtlasTravelReach?.close?.();
    if (options.kind && KINDS[options.kind]) node('travel-contagion-kind').value = options.kind;
    if (!panel.open) panel.show?.();
    try {
      if (subject) {
        view.catalog = await loadCatalog(worldId, fetcher, subject);
      } else if (!appState().travelCatalog?.places?.length && !view.catalog) {
        view.catalog = await loadCatalog(worldId, fetcher, '');
      }
      fillControls(options.origin || doc.getElementById('travel-start')?.value || '');
      syncWay();
      if (view.data) showFrame(view.frame);
    } catch (error) {
      status(error.message);
    }
    return panel;
  }

  function close() {
    version++;
    stopPlaying();
    hideLayer();
    if (panel?.open) panel.close();
  }

  function install(target = globalThis.document) {
    const group = target?.getElementById?.('travel-sheets');
    if (group && !group.dataset.travelContagionBound) {
      group.dataset.travelContagionBound = '1';
      group.addEventListener('click', event => {
        const button = event.target.closest?.('[data-travel-contagion]');
        if (button && !button.disabled) open({ document: target });
      });
    }
    const toolBtn = target?.getElementById?.('btn-contagion-map');
    if (toolBtn && !toolBtn.dataset.travelContagionBound) {
      toolBtn.dataset.travelContagionBound = '1';
      toolBtn.addEventListener('click', () => open({ document: target }));
    }
    if (target && !target.__atlasContagionOwnMapBound) {
      target.__atlasContagionOwnMapBound = true;
      target.addEventListener('cartovox:own-map', () => {
        globalThis.AtlasContinentMaps?.instance?.setToolLayer?.('travel-contagion', null);
        if (panel?.open && view?.data) drawLayer(view.frame);
      });
    }
  }

  if (globalThis.document) {
    if (globalThis.document.readyState === 'loading') {
      globalThis.document.addEventListener('DOMContentLoaded', () => install(globalThis.document), { once: true });
    } else install(globalThis.document);
  }

  return { open, close, install, KINDS, CARRIERS };
}));
