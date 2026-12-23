/* Travel sheets for the Journey Lab (world/travel_reach.py and its
   neighbours), opened from the Journey Lab's "From this town" buttons.

   Reach: how far a traveller gets from one town in 1, 3, 7, 14 and 30 days
   by any mode in any season, laid over the Journey Lab's map as coloured
   bands, with the towns inside each band listed nearest first.
   News: the day word by courier, an army on the march and a plague reach
   every town from a starting day, in the world's calendar.

   The panel sits beside the map, not over it, so the bands stay in view.
   Downloads: the reach as a PNG map or CSV, the news table as CSV. Nothing
   is saved. */
(function attachAtlasTravelReach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTravelReach = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function travelReachModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  // The app's state is a script-level binding in app.js, not a window property.
  const appState = () => (typeof state !== 'undefined' ? state : globalThis.state) || {};
  const km = value => globalThis.AtlasUnits?.format?.('distance-km', value, { digits: 0 }) ?? `${Math.round(value)} km`;

  const SHEETS = Object.freeze(['reach', 'news', 'chart', 'pointcrawl']);
  // A pointcrawl walks or rides its roads (world/travel_settings.py LAND_COSTS).
  const OVERLAND = Object.freeze(['foot', 'horse', 'caravan', 'wagon', 'courier', 'march']);
  const COUNTS = Object.freeze([6, 8, 10, 12, 16, 20]);
  const DAYS = Object.freeze([3, 7, 14, 30, 60]);
  // Band fills, nearest first (world/travel_reach.py BAND_COLOURS).
  const BAND_FILLS = Object.freeze(['rgb(122 38 32)', 'rgb(196 92 44)', 'rgb(231 165 70)',
    'rgb(126 160 112)', 'rgb(70 112 150)', 'rgb(112 84 134)']);
  // world/travel_reach.py CARRIERS, said in the reader's language.
  const carrierWord = value => ({
    news: t('Word by courier'), army: t('An army on the march'), plague: t('A plague'),
  }[value] || value);

  let doc = null;
  let panel = null;
  let view = null;
  let version = 0;
  let layerUrl = '';

  function base(worldId) {
    return `/api/worlds/${encodeURIComponent(worldId)}/travel`;
  }

  function query(values) {
    return new URLSearchParams(Object.entries(values).filter(([, value]) => value !== '' && value != null)).toString();
  }

  function node(id) {
    return panel?.querySelector(`#${id}`) || null;
  }

  function status(text) {
    const el = node('travel-sheet-status');
    if (el) el.textContent = text;
  }

  function catalog() {
    return appState().travelCatalog || view?.catalog || { places: [], modes: [], seasons: [] };
  }

  function buildPanel() {
    if (panel?.isConnected) return panel;
    panel = doc.createElement('dialog');
    panel.id = 'travel-sheet';
    panel.className = 'society-dialog travel-sheet-panel';
    panel.setAttribute('aria-labelledby', 'travel-sheet-title');
    panel.innerHTML = `<div class="modal-head"><div><span class="eyebrow" data-i18n="Journey laboratory">${escape(t('Journey laboratory'))}</span>
      <h2 id="travel-sheet-title" data-i18n="From this town">${escape(t('From this town'))}</h2></div>
      <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close travel sheets'))}" data-i18n-attrs="aria-label">&times;</button></div>
      <div class="travel-sheet-tabs" role="tablist" aria-label="${escape(t('Travel sheets'))}" data-i18n-attrs="aria-label">
        <button type="button" role="tab" data-travel-sheet-tab="reach" data-i18n="Reach">${escape(t('Reach'))}</button>
        <button type="button" role="tab" data-travel-sheet-tab="news" data-i18n="News spread">${escape(t('News spread'))}</button>
        <button type="button" role="tab" data-travel-sheet-tab="chart" data-i18n="Distance chart">${escape(t('Distance chart'))}</button>
        <button type="button" role="tab" data-travel-sheet-tab="pointcrawl" data-i18n="Pointcrawl">${escape(t('Pointcrawl'))}</button>
      </div>
      <div class="modal-body society-body">
        <div class="society-controls">
          <label data-travel-sheet-only="reach news"><span data-i18n="Town">${escape(t('Town'))}</span><select id="travel-sheet-origin"></select></label>
          <label data-travel-sheet-only="chart pointcrawl"><span data-i18n="Realm">${escape(t('Realm'))}</span><select id="travel-sheet-realm"></select></label>
          <label data-travel-sheet-only="chart"><span data-i18n="Towns">${escape(t('Towns'))}</span><select id="travel-sheet-count">${COUNTS.map(value =>
            `<option value="${value}" ${value === 10 ? 'selected' : ''}>${value}</option>`).join('')}</select></label>
          <label data-travel-sheet-only="reach pointcrawl"><span data-i18n="Mode">${escape(t('Mode'))}</span><select id="travel-sheet-mode"></select></label>
          <label><span data-i18n="Season">${escape(t('Season'))}</span><select id="travel-sheet-season"></select></label>
          <label data-travel-sheet-only="reach"><span data-i18n="Days">${escape(t('Days'))}</span><select id="travel-sheet-days">${DAYS.map(value =>
            `<option value="${value}" ${value === 30 ? 'selected' : ''}>${escape(t('{days} days', { days: value }))}</option>`).join('')}</select></label>
          <label data-travel-sheet-only="pointcrawl"><span data-i18n="For">${escape(t('For'))}</span><select id="travel-sheet-audience">
            <option value="gm">${escape(t('The game master'))}</option><option value="players">${escape(t('The players'))}</option></select></label>
          <label data-travel-sheet-only="news"><span data-i18n="Starting day">${escape(t('Starting day'))}</span>
            <input id="travel-sheet-start" type="number" min="0" max="100000" step="1" value="0"></label>
        </div>
        <div id="travel-sheet-body"></div>
      </div>
      <div class="modal-foot society-actions">
        <button type="button" class="btn btn-ghost btn-sm" data-travel-sheet-file="png" data-travel-sheet-only="reach" data-i18n="Map as PNG">${escape(t('Map as PNG'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-travel-sheet-file="pdf" data-travel-sheet-only="chart" data-i18n="Chart as PDF">${escape(t('Chart as PDF'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-travel-sheet-file="svg" data-travel-sheet-only="chart" data-i18n="Chart as SVG">${escape(t('Chart as SVG'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-travel-sheet-file="md" data-travel-sheet-only="chart" data-i18n="Tables as Markdown">${escape(t('Tables as Markdown'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-travel-sheet-file="pdf" data-travel-sheet-only="pointcrawl" data-i18n="Sheet as PDF">${escape(t('Sheet as PDF'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-travel-sheet-file="svg" data-travel-sheet-only="pointcrawl" data-i18n="Sheet as SVG">${escape(t('Sheet as SVG'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-travel-sheet-file="md" data-travel-sheet-only="pointcrawl" data-i18n="Key as Markdown">${escape(t('Key as Markdown'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-travel-sheet-file="json" data-travel-sheet-only="pointcrawl" data-i18n="JSON">${escape(t('JSON'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-travel-sheet-file="foundry" data-travel-sheet-only="pointcrawl" data-i18n="Foundry scene">${escape(t('Foundry scene'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-travel-sheet-file="csv" data-travel-sheet-only="reach news chart" data-i18n="Table as CSV">${escape(t('Table as CSV'))}</button>
        <p id="travel-sheet-status" role="status" aria-live="polite"></p></div>`;
    (doc.getElementById('app') || doc.body).append(panel);
    // Not modal, so the browser's Escape does not reach it: closed here.
    panel.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      event.preventDefault();
      close();
    });
    panel.querySelector('[data-panel-close]').addEventListener('click', close);
    panel.addEventListener('close', () => hideLayer());
    panel.addEventListener('change', event => {
      if (event.target.id === 'travel-sheet-origin') fillModes();
      if (event.target.closest?.('.society-controls')) show();
    });
    panel.addEventListener('click', event => {
      const tab = event.target.closest?.('[data-travel-sheet-tab]');
      if (tab) choose(tab.dataset.travelSheetTab);
      const file = event.target.closest?.('[data-travel-sheet-file]');
      if (file) download(file.dataset.travelSheetFile);
      // The news table's spread, played out (travel-contagion.js).
      if (event.target.closest?.('[data-travel-contagion-open]')) {
        globalThis.AtlasTravelContagion?.open?.({ document: doc, worldId: view?.worldId, origin: inputs().origin, kind: 'plague' });
      }
    });
    return panel;
  }

  function fillControls(origin) {
    const data = catalog();
    const select = node('travel-sheet-origin');
    select.innerHTML = data.places.map(place => `<option value="${escape(place.id)}">${escape(place.name)}${
      place.realm ? ` · ${escape(place.realm)}` : ''}</option>`).join('');
    if (origin && data.places.some(place => place.id === origin)) select.value = origin;
    const season = node('travel-sheet-season');
    const prior = season.value || doc.getElementById('travel-season')?.value || 'annual';
    season.innerHTML = (data.seasons || []).map(row => `<option value="${escape(row.id)}">${escape(t(row.label))}</option>`).join('');
    season.value = (data.seasons || []).some(row => row.id === prior) ? prior : 'annual';
    const realm = node('travel-sheet-realm');
    const realms = [...new Set(data.places.map(place => place.realm).filter(Boolean))].sort((a, b) => a.localeCompare(b));
    const home = data.places.find(place => place.id === select.value)?.realm || '';
    realm.innerHTML = `<option value="">${escape(t('The world’s capitals'))}</option>${realms.map(name =>
      `<option value="${escape(name)}">${escape(name)}</option>`).join('')}`;
    // The chart starts from the world's capitals; a pointcrawl from the
    // From town's own realm (choose).
    realm.dataset.home = home;
    realm.value = '';
    fillModes();
  }

  function fillModes() {
    const data = catalog();
    const place = data.places.find(row => row.id === node('travel-sheet-origin').value);
    const select = node('travel-sheet-mode');
    const prior = select.value || doc.getElementById('travel-mode')?.value || 'foot';
    const modes = view?.sheet === 'pointcrawl'
      ? (data.modes || []).filter(mode => OVERLAND.includes(mode.id))
      : (data.modes || []).filter(mode => place?.modes?.includes(mode.id));
    select.innerHTML = modes.map(mode => `<option value="${escape(mode.id)}">${escape(t(mode.label))}</option>`).join('');
    select.value = modes.some(mode => mode.id === prior) ? prior : (modes[0]?.id || '');
  }

  function inputs() {
    return {
      origin: node('travel-sheet-origin')?.value || '',
      mode: node('travel-sheet-mode')?.value || 'foot',
      season: node('travel-sheet-season')?.value || 'annual',
      days: node('travel-sheet-days')?.value || '30',
      start_day: Math.max(0, Number.parseInt(node('travel-sheet-start')?.value || '0', 10) || 0),
      realm: node('travel-sheet-realm')?.value || '',
      count: node('travel-sheet-count')?.value || '10',
      audience: node('travel-sheet-audience')?.value || 'gm',
    };
  }

  // A drawn sheet says its own words (title, key, caption) in the reader's
  // language; the tables and the map layer carry none.
  const DRAWN = Object.freeze(['png', 'pdf', 'svg', 'foundry']);
  function drawnLanguage(format) {
    const language = globalThis.__atlasInterfaceLanguage?.language?.() || 'en';
    return DRAWN.includes(format) && language !== 'en' ? language : '';
  }

  function sheetUrl(kind, format = '') {
    const value = inputs();
    const lang = drawnLanguage(format);
    if (kind === 'reach') {
      const values = { origin: value.origin, mode: value.mode, season: value.season, days: value.days, format, lang };
      return `${base(view.worldId)}/reach${format ? '/file' : ''}?${query(values)}`;
    }
    if (kind === 'pointcrawl') {
      const values = { realm: value.realm, mode: value.mode, season: value.season, audience: value.audience, format, lang };
      return `${base(view.worldId)}/pointcrawl${format ? '/file' : ''}?${query(values)}`;
    }
    if (kind === 'chart') {
      const values = { realm: value.realm, count: value.count, season: value.season, format, lang };
      return `${base(view.worldId)}/distances${format ? '/file' : ''}?${query(values)}`;
    }
    return `${base(view.worldId)}/news?${query({ origin: value.origin, start_day: value.start_day, season: value.season, format })}`;
  }

  function choose(kind) {
    view.sheet = SHEETS.includes(kind) ? kind : 'reach';
    panel.querySelectorAll('[data-travel-sheet-tab]').forEach(button =>
      button.setAttribute('aria-selected', String(button.dataset.travelSheetTab === view.sheet)));
    panel.querySelectorAll('[data-travel-sheet-only]').forEach(element => {
      element.hidden = !element.dataset.travelSheetOnly.split(' ').includes(view.sheet);
    });
    if (view.sheet !== 'reach') hideLayer();
    // A pointcrawl is one realm's: the world's capitals are the chart's alone.
    const realm = node('travel-sheet-realm');
    const everyone = realm?.querySelector('option[value=""]');
    if (everyone) everyone.disabled = view.sheet === 'pointcrawl';
    if (realm && view.sheet === 'pointcrawl' && !realm.value) {
      const home = realm.dataset.home;
      realm.value = [...realm.options].some(option => option.value === home) && home
        ? home : ([...realm.options].find(option => option.value)?.value || '');
    }
    fillModes();
    show();
  }

  /* The bands as a clear layer on the Journey Lab's map, which is the whole
     planet's plate; a region's own map is not, so none is laid on it. */
  function planetShown() {
    const scope = doc.getElementById('travel-scope');
    return !scope || scope.hidden || doc.getElementById('travel-scope-planet')?.getAttribute('aria-pressed') === 'true';
  }

  function layer() {
    const stage = doc.getElementById('travel-map-stage');
    if (!stage) return null;
    let image = doc.getElementById('travel-reach-layer');
    if (!image) {
      image = doc.createElement('img');
      image.id = 'travel-reach-layer';
      image.className = 'travel-reach-layer';
      image.alt = '';
      image.hidden = true;
      // Over the map's tiles (tile-picture.js) as well as its picture.
      const beneath = doc.getElementById('travel-map-tiles') || doc.getElementById('travel-map-image');
      if (beneath?.nextSibling) stage.insertBefore(image, beneath.nextSibling);
      else stage.append(image);
    }
    return image;
  }

  /* A continent or region map open in the World workspace (continent-maps.js)
     gets the bands too, laid on its own frame as the Erosion Lab's are, so
     the panel left open beside it shows the reach there as well. */
  function ownMap() {
    const maps = globalThis.AtlasContinentMaps?.instance;
    return maps?.isOpen?.() ? maps : null;
  }

  function showLayer(url) {
    const image = layer();
    if (!image || !planetShown()) return;
    if (layerUrl !== url) {
      layerUrl = url;
      image.src = url;
    }
    image.hidden = false;
  }

  function showOnOwnMap(maps, data) {
    const origin = data?.origin || {};
    const url = `${sheetUrl('reach', 'layer')}&projection=equirectangular&caption=0`;
    maps.setToolLayer?.('travel-reach', {
      picture: { url, opacity: 0.8 },
      points: Number.isFinite(origin.lat) && Number.isFinite(origin.lon)
        ? [{ id: String(origin.id || 'origin'), lat: origin.lat, lon: origin.lon, colour: '#fbf8f0', label: origin.name }]
        : [],
    });
  }

  function hideLayer() {
    const image = doc?.getElementById?.('travel-reach-layer');
    if (image) image.hidden = true;
    ownMap()?.setToolLayer?.('travel-reach', null);
  }

  function reachMarkup(data) {
    const bands = data.bands.map((band, index) => `<li><span class="travel-reach-swatch" style="background:${BAND_FILLS[Math.min(index, BAND_FILLS.length - 1)]}"></span>
      <strong>${escape(t('Within {days} days', { days: band.days }))}</strong>
      <span class="side-note">${escape(t('{towns} towns', { towns: band.towns }))}</span></li>`).join('');
    const rows = data.places.slice(0, 200).map(row => `<tr><td>${escape(row.name)}</td><td class="side-note">${escape(row.realm || '')}</td>
      <td class="society-num">${escape(t('{days} days', { days: row.days }))}</td><td class="society-num">${escape(km(row.km))}</td></tr>`).join('');
    return `<p class="side-note">${escape(t('{mode} from {town}, {season}: by the quickest way over the saved ground.', {
      mode: t(data.mode_label), town: data.origin.name, season: t(data.season_label) }))}</p>
      <ul class="travel-reach-bands">${bands}</ul>
      ${data.places.length ? `<div class="society-table"><table><thead><tr><th data-i18n="Town">${escape(t('Town'))}</th><th data-i18n="Realm">${escape(t('Realm'))}</th>
        <th data-i18n="Days">${escape(t('Days'))}</th><th data-i18n="Distance">${escape(t('Distance'))}</th></tr></thead><tbody>${rows}</tbody></table></div>`
        : `<p data-i18n="No other town lies within reach.">${escape(t('No other town lies within reach.'))}</p>`}`;
  }

  function newsMarkup(data) {
    const carriers = data.carriers;
    const cell = arrival => (arrival ? `${escape(t('day {day}', { day: arrival.day }))}${arrival.by === 'sea'
      ? ` <span class="side-note">${escape(t('by sea'))}</span>` : ''}` : '—');
    const rows = data.places.slice(0, 250).map(row => `<tr><td>${escape(row.name)}</td>${carriers.map(carrier =>
      `<td class="society-num" title="${escape((row.arrivals[carrier.id] || {}).date || '')}">${cell(row.arrivals[carrier.id])}</td>`).join('')}</tr>`).join('');
    return `<p class="side-note">${escape(t('From {town} on {date}. A plague moves at a caravan’s pace and stops to take hold in every town it reaches.', {
      town: data.origin.name, date: data.start_date }))}</p>
      <p><button type="button" class="btn btn-ghost btn-sm" data-travel-contagion-open data-i18n="Play it town by town on the contagion map">${escape(t('Play it town by town on the contagion map'))}</button></p>
      <div class="society-table"><table><thead><tr><th data-i18n="Town">${escape(t('Town'))}</th>${carriers.map(carrier =>
        `<th>${escape(carrierWord(carrier.id))}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table></div>`;
  }

  /* The staircase: each pair's square holds its km and each mode's days. */
  function chartMarkup(data) {
    const towns = data.towns;
    const pairs = new Map();
    for (const row of data.pairs) {
      pairs.set(`${row.a}|${row.b}`, row);
      pairs.set(`${row.b}|${row.a}`, row);
    }
    const value = number => (number == null ? '—' : String(number));
    const body = towns.slice(1).map((town, index) => `<tr><th scope="row">${escape(town.name)}</th>${towns.slice(0, index + 1).map(other => {
      const row = pairs.get(`${town.id}|${other.id}`);
      return `<td><strong>${escape(row.km == null ? '—' : km(row.km))}</strong>${data.modes.map(mode =>
        `<span>${escape(value(row.days[mode.id]))}</span>`).join('')}</td>`;
    }).join('')}</tr>`).join('');
    return `<p class="side-note">${escape(t('Each square: the distance, then days {modes}.', {
      modes: data.modes.map(mode => t(mode.label)).join(' · ') }))}</p>
      <div class="society-table"><table class="travel-distance-chart"><thead><tr><th></th>${towns.slice(0, -1).map(town =>
        `<th scope="col">${escape(town.name)}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>`;
  }

  function pointcrawlMarkup(sheet) {
    // A pass's or a place of power's name is the sheet's own words.
    const data = globalThis.AtlasInterfaceLanguage?.sayAll?.(sheet) ?? sheet;
    const names = new Map(data.nodes.map(node => [node.id, node.name]));
    const players = Boolean(data.players);
    const rows = data.edges.map(edge => `<tr><td class="society-num">${edge.n}</td><td>${escape(names.get(edge.a))} – ${escape(names.get(edge.b))}</td>
      <td class="society-num">${escape(t('{days} days', { days: edge.days }))}</td>${players ? '' : `<td>${edge.dangerous
        ? `<strong>${escape(t('dangerous'))}</strong> ` : ''}<span class="side-note">${escape((edge.hazards || []).map(word => t(word)).join(', '))}</span></td>`}</tr>`).join('');
    return `<p class="side-note">${escape(t('{points} points and {links} numbered links in {realm}; days {mode} on roads and tracks, by ship on sea lanes.', {
      points: data.nodes.length, links: data.edges.length, realm: data.realm, mode: t(data.mode_label) }))}</p>
      <figure class="society-figure"><img alt="${escape(t('Pointcrawl'))}" src="${escape(sheetUrl('pointcrawl', 'png'))}"></figure>
      ${data.edges.length ? `<div class="society-table"><table><thead><tr><th>#</th><th data-i18n="Link">${escape(t('Link'))}</th><th data-i18n="Days">${escape(t('Days'))}</th>${players ? ''
        : `<th data-i18n="Hazards">${escape(t('Hazards'))}</th>`}</tr></thead><tbody>${rows}</tbody></table></div>`
        : `<p>${escape(t('No recorded road or sea lane touches this realm.'))}</p>`}`;
  }

  async function show() {
    if (!view || !panel?.open) return;
    const value = inputs();
    if (!value.origin && view.sheet !== 'chart') { status(t('Choose a town to set out from')); return; }
    const token = ++version;
    const kind = view.sheet;
    status(t('Reckoning the days…'));
    try {
      const response = await view.fetch(sheetUrl(kind));
      const body = await response.json().catch(() => ({}));
      if (token !== version) return;
      if (!response.ok) throw new Error(body.error || t('The travel sheet could not be made'));
      view.data = body;
      node('travel-sheet-body').innerHTML = kind === 'reach' ? reachMarkup(body)
        : kind === 'chart' ? chartMarkup(body) : kind === 'pointcrawl' ? pointcrawlMarkup(body) : newsMarkup(body);
      if (kind === 'reach') {
        // The Journey Lab draws its map in the world's projection without
        // the data sheets' caption (travel.js presentedQuery); so is the layer.
        const projection = String(appState().mapPresentation?.projection || 'equal-earth');
        showLayer(`${sheetUrl('reach', 'layer')}&projection=${encodeURIComponent(projection)}&caption=0`);
        const maps = ownMap();
        if (maps) showOnOwnMap(maps, body);
      }
      status('');
    } catch (error) {
      if (token === version) {
        hideLayer();
        status(error.message);
      }
    }
  }

  async function download(format) {
    if (!view) return;
    status(t('Preparing the download…'));
    try {
      const response = await view.fetch(view.sheet === 'news' ? sheetUrl('news', 'csv') : sheetUrl(view.sheet, format));
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.error || t('The download could not be made'));
      }
      const Helpers = globalThis.AtlasHelpers;
      const town = view.data?.origin?.name || inputs().origin;
      const stem = view.sheet === 'reach' ? t('Reach from {town}', { town })
        : view.sheet === 'chart' ? t('Distance chart')
          : view.sheet === 'pointcrawl' ? t('Pointcrawl of {realm}', { realm: view.data?.realm || inputs().realm })
            : t('News from {town}', { town });
      const extension = format === 'foundry' ? 'zip' : format;
      Helpers.saveBlob(await response.blob(), `${Helpers.safeFilename(stem)}.${extension}`, { document: doc });
      status(t('Downloaded.'));
    } catch (error) {
      status(error.message);
    }
  }

  async function loadCatalog(worldId, fetcher) {
    const response = await fetcher(`${base(worldId)}/places`);
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.error || t('The travel sheet could not be made'));
    return body;
  }

  /* Opens the panel: { document, fetch, worldId, sheet, origin }. */
  async function open(options = {}) {
    doc = options.document || globalThis.document;
    const worldId = options.worldId || appState().activeWorldId;
    if (!doc || !worldId) return null;
    buildPanel();
    // The contagion map (travel-contagion.js) sits in the same place.
    globalThis.AtlasTravelContagion?.close?.();
    const fetcher = options.fetch || ((...args) => globalThis.fetch(...args));
    if (!view || view.worldId !== worldId) {
      view = { worldId, fetch: fetcher, sheet: 'reach', data: null, catalog: null };
      layerUrl = '';
    }
    if (!panel.open) panel.show?.();
    try {
      if (!appState().travelCatalog?.places?.length && !view.catalog) view.catalog = await loadCatalog(worldId, fetcher);
      fillControls(options.origin || doc.getElementById('travel-start')?.value || '');
      choose(options.sheet || view.sheet);
    } catch (error) {
      status(error.message);
    }
    return panel;
  }

  function close() {
    version++;
    hideLayer();
    if (panel?.open) panel.close();
  }

  function install(target = globalThis.document) {
    const group = target?.getElementById?.('travel-sheets');
    if (!group || group.dataset.travelSheetsBound) return;
    group.dataset.travelSheetsBound = '1';
    group.addEventListener('click', event => {
      const button = event.target.closest?.('[data-travel-sheet]');
      if (button && !button.disabled) open({ document: target, sheet: button.dataset.travelSheet });
    });
    // A continent or region map opened after the reach was drawn takes the
    // bands at once; an opening map starts with no tool layers of its own.
    target.addEventListener?.('cartovox:own-map', event => {
      const maps = ownMap();
      if (!event.detail?.open || !maps || !panel?.open || view?.sheet !== 'reach' || !view.data?.bands) return;
      showOnOwnMap(maps, view.data);
    });
  }

  if (globalThis.document) {
    if (globalThis.document.readyState === 'loading') {
      globalThis.document.addEventListener('DOMContentLoaded', () => install(globalThis.document), { once: true });
    } else install(globalThis.document);
  }

  return { open, close, install, SHEETS };
}));
