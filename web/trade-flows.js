/* Trade flows for one good (world/trade_flows.py), opened from World ›
   Tools › Trade flows. Pick a good and the map shows the towns that make it
   (gold rounds, larger for more), the markets that buy it from elsewhere
   (squares) and the roads and sea lanes it travels to them, thicker where it
   fetches more. A panel beside the map lists them, and the commodity sheet
   lists every good: how many towns make it, where it is cheapest and
   dearest. Downloads: the map as PNG, the sheet as CSV. Nothing is saved.

   The overlay is its own SVG beside the deposits layer, placed the way
   that layer is (map-geometry.js geoRectInLayout and fitPlateOverlay), so
   it follows every projection, turn, pan and zoom. */
(function attachAtlasTradeFlows(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTradeFlows = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function tradeFlowsModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  // The app's state is a script-level binding in app.js, not a window property.
  const appState = () => (typeof state !== 'undefined' ? state : globalThis.state) || {};
  const SVG_NS = 'http://www.w3.org/2000/svg';

  let doc = null;
  let panel = null;
  let overlay = null;
  let view = null;
  let routeEditor = null;
  let activeTab = 'flows';
  let version = 0;
  let bound = false;

  function url(worldId, good = '', format = '') {
    const query = new URLSearchParams({ ...(good ? { good } : {}), ...(format ? { format } : {}) });
    const tail = format ? '/file' : '';
    return `/api/worlds/${encodeURIComponent(worldId)}/trade-flows${tail}${query.toString() ? `?${query}` : ''}`;
  }

  /* A route as plate fractions, broken where it crosses the sheet's edge
     (a wrap at the date line, or the edge of a projection). */
  function segments(points, toFraction) {
    const out = [];
    let run = [];
    let last = null;
    let previous = null;
    // A step between faces a butterfly's or the icosahedron's sheet has
    // parted is broken however short it looks on the sheet.
    const lens = typeof globalThis !== 'undefined' ? globalThis.AtlasMapProjection : null;
    const tears = (a, b) => Boolean(lens?.isActive?.() && lens.activeTears?.(a[1], a[0], b[1], b[0]));
    for (const [lat, lon] of points) {
      const at = toFraction(lat, lon);
      if (!at || !Number.isFinite(at.x) || !Number.isFinite(at.y)) { if (run.length > 1) out.push(run); run = []; last = null; continue; }
      if (last && (Math.abs(at.x - last.x) > 0.5 || Math.abs(at.y - last.y) > 0.5
        || tears(previous, [lat, lon]))) {
        if (run.length > 1) out.push(run);
        run = [];
      }
      run.push(at);
      last = at;
      previous = [lat, lon];
    }
    if (run.length > 1) out.push(run);
    return out;
  }

  function node(id) {
    return panel?.querySelector(`#${id}`) || null;
  }

  function status(text) {
    const el = node('trade-flows-status');
    if (el) el.textContent = text;
  }

  function buildPanel() {
    if (panel?.isConnected) return panel;
    panel = doc.createElement('dialog');
    panel.id = 'trade-flows';
    panel.className = 'society-dialog trade-flows-panel';
    panel.setAttribute('aria-labelledby', 'trade-flows-title');
    panel.innerHTML = `<div class="modal-head"><div><span class="eyebrow" data-i18n="Peoples">${escape(t('Peoples'))}</span>
      <h2 id="trade-flows-title" data-i18n="Trade flows">${escape(t('Trade flows'))}</h2></div>
      <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close trade flows'))}" data-i18n-attrs="aria-label">&times;</button></div>
      <div class="trade-flow-tabs" role="tablist" aria-label="${escape(t('Trade'))}">
        <button type="button" id="trade-tab-flows" role="tab" aria-controls="trade-flow-content" aria-selected="true" data-trade-tab="flows" class="btn btn-ghost btn-sm" data-i18n="Trade flows">${escape(t('Trade flows'))}</button>
        <button type="button" id="trade-tab-routes" role="tab" aria-controls="trade-route-content" aria-selected="false" tabindex="-1" data-trade-tab="routes" class="btn btn-ghost btn-sm" data-i18n="Trade routes">${escape(t('Trade routes'))}</button>
      </div>
      <div class="modal-body society-body" role="tabpanel" id="trade-flow-content" aria-labelledby="trade-tab-flows">
        <div class="society-controls"><label><span data-i18n="Good">${escape(t('Good'))}</span><select id="trade-flows-good"></select></label></div>
        <p class="side-note" id="trade-flows-summary"></p>
        <div id="trade-flows-detail"></div>
        <details id="trade-flows-sheet-box"><summary data-i18n="Every good: where it is made and where it is dear">${escape(t('Every good: where it is made and where it is dear'))}</summary>
          <div class="society-table" id="trade-flows-sheet"></div></details>
      </div>
      <div class="modal-body society-body" role="tabpanel" id="trade-route-content" aria-labelledby="trade-tab-routes" hidden></div>
      <div class="modal-foot society-actions" id="trade-flow-actions">
        <button type="button" class="btn btn-ghost btn-sm" data-trade-file="png" data-i18n="Map as PNG">${escape(t('Map as PNG'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-trade-file="csv" data-i18n="Commodity sheet as CSV">${escape(t('Commodity sheet as CSV'))}</button>
        <p id="trade-flows-status" role="status" aria-live="polite"></p></div>`;
    (doc.getElementById('app') || doc.body).append(panel);
    panel.querySelector('[data-panel-close]').addEventListener('click', close);
    panel.addEventListener('close', () => { routeEditor?.close(); hideOverlay(); });
    /* Shown beside the map, not as a modal, so the browser gives Escape no
       meaning here; it closed every other tool panel but not this one
       (fresh-eyes walk, Delta V16). Focus goes back to its button. */
    doc.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || event.defaultPrevented || !panel?.open) return;
      // A modal over it (a confirmation, another dialog) takes Escape first.
      try { if (doc.querySelector(':modal')) return; } catch (_error) { /* no :modal: go on */ }
      event.preventDefault();
      close();
      doc.getElementById?.('btn-trade-flows')?.focus?.();
    });
    node('trade-flows-good').addEventListener('change', event => show(event.target.value));
    panel.addEventListener('click', event => {
      const tab = event.target.closest?.('[data-trade-tab]');
      if (tab && activeTab !== tab.dataset.tradeTab) void showTab(tab.dataset.tradeTab);
      const file = event.target.closest?.('[data-trade-file]');
      if (file) download(file.dataset.tradeFile);
      const pick = event.target.closest?.('[data-trade-good]');
      if (pick) { node('trade-flows-good').value = pick.dataset.tradeGood; show(pick.dataset.tradeGood); }
    });
    panel.addEventListener('keydown', event => {
      if (!event.target.matches('[data-trade-tab]') || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const next = event.key === 'Home' ? 'flows' : event.key === 'End' ? 'routes' : activeTab === 'flows' ? 'routes' : 'flows';
      node(`trade-tab-${next}`).focus();
      if (next !== activeTab) void showTab(next);
    });
    return panel;
  }

  function buildOverlay() {
    if (overlay?.isConnected) return overlay;
    const beside = doc.getElementById('deposit-map-overlay');
    if (!beside?.parentNode) return null;
    overlay = doc.createElementNS(SVG_NS, 'svg');
    overlay.id = 'trade-flow-overlay';
    overlay.setAttribute('class', 'trade-flow-overlay hidden');
    overlay.setAttribute('role', 'img');
    overlay.setAttribute('aria-label', t('Trade flows'));
    overlay.setAttribute('preserveAspectRatio', 'none');
    beside.parentNode.insertBefore(overlay, beside);
    overlay.addEventListener('pointerdown', event => {
      if (event.target.closest('[data-trade-waypoint]')) event.stopPropagation();
    });
    overlay.addEventListener('click', event => {
      const point = event.target.closest('[data-trade-waypoint]');
      if (point) routeEditor?.choose(Number(point.dataset.tradeWaypoint));
    });
    return overlay;
  }

  function geoFrame() {
    const current = appState();
    const row = current.mapCatalog?.find?.(item => item.id === current.activeLayer) || null;
    return (globalThis.AtlasMapKeyView?.display?.(current, row) || row)?.geo_frame || null;
  }

  function hideOverlay() {
    overlay?.classList.add('hidden');
    globalThis.AtlasContinentMaps?.instance?.setToolLayer('trade-flows', null);
  }

  function syncRoutes() {
    const svg = buildOverlay();
    const {lines, editing, selected} = routeEditor?.layer() || {lines: []};
    const maps = globalThis.AtlasContinentMaps?.instance;
    if (maps?.isOpen?.()) {
      svg?.classList.add('hidden');
      maps.setToolLayer('trade-flows', {
        lines: lines.map(row => ({points: row.coordinates, colour: '#e7ab61', width: 2, clipToFrame: true})),
        points: (editing?.coordinates || []).map(([lon, lat], index) => ({ id: String(index), lat, lon,
          colour: index === selected ? '#fef2cb' : '#e7ab61', radius: 6 })),
        onPick: id => routeEditor.choose(Number(id)),
        ...(routeEditor?.isDrawing() ? {onPlace: (lat, lon) => routeEditor.pick({lat, lon})} : {}),
      });
      return;
    }
    const geometry = globalThis.AtlasMapGeometry;
    const plate = geometry?.geoRectInLayout?.(doc.getElementById('active-map-img'), geoFrame());
    if (!svg || !plate?.width || !plate.height) { hideOverlay(); return; }
    geometry.fitPlateOverlay(svg, plate, appState().mapZoom || 1);
    svg.setAttribute('viewBox', `0 0 ${plate.width} ${plate.height}`);
    const toFraction = (lat, lon) => geometry.latLonToFraction(lat, lon);
    const lineRuns = globalThis.AtlasWorldExploration?.linePlateRuns;
    const paths = lines.map(route => (lineRuns?.(route.coordinates, plate.width, plate.height, toFraction) || [])
      .map(run => `<polyline class="trade-route-line${route === editing ? ' is-draft' : ''}" points="${run.map(at => `${at.x.toFixed(1)},${at.y.toFixed(1)}`).join(' ')}">
        <title>${escape(route.title)}</title></polyline>`).join('')).join('');
    const points = (editing?.coordinates || []).map(([lon, lat], index) => {
      const at = toFraction(lat, lon);
      if (!at || !Number.isFinite(at.x) || !Number.isFinite(at.y)) return '';
      return `<circle class="trade-waypoint${index === selected ? ' is-selected' : ''}" data-trade-waypoint="${index}"
        cx="${at.x * plate.width}" cy="${at.y * plate.height}" r="7"><title>${escape(t('Point {number}', { number: index + 1 }))}</title></circle>`;
    }).join('');
    svg.innerHTML = paths + points;
    svg.classList.remove('hidden');
  }

  function drawCloser(maps, data) {
    overlay?.classList.add('hidden');
    const lines = data.flows.map(flow => ({
      points: flow.points.map(([lat, lon]) => [lon, lat]),
      width: 1.2 + 4 * flow.weight,
      colour: 'rgba(243, 164, 64, 0.82)',
      clipToFrame: true,
    }));
    const points = [...data.makers.map(row => ({
      lat: row.lat, lon: row.lon, id: `maker-${row.name}`,
      radius: 2.5 + Math.min(4, row.weight / 2), colour: '#f3a440',
    })), ...data.markets.filter(row => !row.local).map(row => ({
      lat: row.lat, lon: row.lon, id: `market-${row.name}`, radius: 4, colour: '#7ad0f8',
      shape: 'M-4 -4H4V4H-4Z',
    }))];
    maps.setToolLayer('trade-flows', { lines, points });
  }

  /* Lay the flows over the map at its present projection, zoom and frame. */
  function sync() {
    if (!panel?.open || view?.worldId !== appState().activeWorldId) { hideOverlay(); return; }
    if (activeTab === 'routes') { syncRoutes(); return; }
    const maps = globalThis.AtlasContinentMaps?.instance;
    if (maps?.isOpen() && view?.flows && panel?.open) {
      drawCloser(maps, view.flows);
      return;
    }
    const svg = buildOverlay();
    const image = doc.getElementById('active-map-img');
    const geometry = globalThis.AtlasMapGeometry;
    if (!svg || !image || !geometry || !view?.flows || !panel?.open) { hideOverlay(); return; }
    const plate = geometry.geoRectInLayout?.(image, geoFrame());
    if (!plate || !(plate.width > 0) || !(plate.height > 0)) { hideOverlay(); return; }
    geometry.fitPlateOverlay?.(svg, plate, appState().mapZoom || 1);
    svg.setAttribute('viewBox', `0 0 ${plate.width.toFixed(3)} ${plate.height.toFixed(3)}`);
    const toFraction = (lat, lon) => geometry.latLonToFraction?.(Number(lat), Number(lon));
    const scale = at => `${(at.x * plate.width).toFixed(1)},${(at.y * plate.height).toFixed(1)}`;
    const data = view.flows;
    const lines = data.flows.map(flow => segments(flow.points, toFraction).map(run =>
      `<polyline class="trade-flow-line" points="${run.map(scale).join(' ')}" style="--flow-weight:${(1.2 + 4 * flow.weight).toFixed(2)}">
        <title>${escape(t('{good} from {maker} to {market}: {word}', { good: data.label, maker: flow.from_name, market: flow.to_name, word: t(flow.word) }))}</title></polyline>`).join('')).join('');
    const mark = (row, cls, size, label) => {
      const at = toFraction(row.lat, row.lon);
      if (!at || !Number.isFinite(at.x)) return '';
      const [x, y] = [at.x * plate.width, at.y * plate.height];
      const shape = cls === 'is-market'
        ? `<rect x="${(x - size).toFixed(1)}" y="${(y - size).toFixed(1)}" width="${(2 * size).toFixed(1)}" height="${(2 * size).toFixed(1)}"/>`
        : `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${size.toFixed(1)}"/>`;
      return `<g class="trade-flow-mark ${cls}">${shape}<title>${escape(label)}</title></g>`;
    };
    const makers = data.makers.map(row => mark(row, 'is-maker', 2.5 + Math.min(4, row.weight / 2),
      t('{town} makes {good}', { town: row.name, good: data.label })));
    const markets = data.markets.filter(row => !row.local).map(row => mark(row, 'is-market', 4,
      t('{market} buys {good}: {word}', { market: row.name, good: data.label, word: t(row.word) })));
    svg.innerHTML = lines + makers.join('') + markets.join('');
    svg.classList.remove('hidden');
  }

  function renderDetail() {
    const data = view?.flows;
    const detail = node('trade-flows-detail');
    if (!detail || !data) return;
    const bought = data.markets.filter(row => !row.local);
    node('trade-flows-summary').textContent = t('{makers} towns make {good}; {markets} markets buy it from elsewhere.',
      { makers: data.makers.length, good: data.label, markets: bought.length });
    detail.innerHTML = `<p class="side-note">${escape(data.caveat)}</p>
      <h3 data-i18n="Where it is sold">${escape(t('Where it is sold'))}</h3>
      <div class="society-table"><table><tbody>${data.markets.map(row => `<tr><td>${escape(row.name)}</td>
        <td>${escape(t(row.word))}</td><td class="side-note">${row.local ? escape(t('made at home')) : escape(t('from {town}', { town: row.origin }))}</td></tr>`).join('')}</tbody></table></div>
      <h3 data-i18n="Where it is made">${escape(t('Where it is made'))}</h3>
      <p>${escape(data.makers.slice(0, 40).map(row => row.name).join(', '))}${data.makers.length > 40 ? '…' : ''}</p>`;
  }

  function renderSheet() {
    const box = node('trade-flows-sheet');
    if (!box || !view?.sheet) return;
    box.innerHTML = `<table><thead><tr><th data-i18n="Good">${escape(t('Good'))}</th><th data-i18n="Towns">${escape(t('Towns'))}</th>
      <th data-i18n="Cheapest at">${escape(t('Cheapest at'))}</th><th data-i18n="Dearest at">${escape(t('Dearest at'))}</th></tr></thead><tbody>
      ${view.sheet.goods.map(row => `<tr><td><button type="button" class="text-btn" data-trade-good="${escape(row.id)}">${escape(row.label)}</button></td>
        <td class="society-num">${escape(row.makers)}</td><td>${escape(row.cheapest.market)}</td>
        <td>${escape(row.dearest.market)} <span class="side-note">${escape(t(row.dearest.word))}</span></td></tr>`).join('')}</tbody></table>`;
  }

  async function show(good) {
    if (!view || !good) return;
    const token = ++version;
    status(t('Reading the markets…'));
    try {
      const response = await view.fetch(url(view.worldId, good));
      const body = await response.json().catch(() => ({}));
      if (token !== version) return;
      if (!response.ok) throw new Error(body.error || t('The trade could not be read'));
      view.flows = body;
      view.good = good;
      renderDetail();
      sync();
      status('');
    } catch (error) {
      if (token === version) status(error.message);
    }
  }

  async function loadSheet() {
    const held = view;
    const response = await held.fetch(url(held.worldId));
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.error || t('The trade could not be read'));
    if (view !== held) return body;
    held.sheet = body;
    const select = node('trade-flows-good');
    const groups = new Map();
    for (const row of body.goods || []) {
      if (!groups.has(row.category)) groups.set(row.category, []);
      groups.get(row.category).push(row);
    }
    select.innerHTML = [...groups].map(([group, rows]) => `<optgroup label="${escape(t(group))}">${rows.map(row =>
      `<option value="${escape(row.id)}">${escape(row.label)}</option>`).join('')}</optgroup>`).join('');
    renderSheet();
    return body;
  }

  async function download(format) {
    if (!view) return;
    status(t('Preparing the download…'));
    try {
      const response = await view.fetch(url(view.worldId, format === 'png' ? view.good : '', format));
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.error || t('The download could not be made'));
      }
      const Helpers = globalThis.AtlasHelpers;
      const stem = format === 'png' ? `${t('Trade flows')} — ${view.flows?.label || view.good}` : t('Commodity sheet');
      Helpers.saveBlob(await response.blob(), `${Helpers.safeFilename(stem)}.${format}`, { document: doc });
      status(t('Downloaded.'));
    } catch (error) {
      status(error.message);
    }
  }

  function bind() {
    if (bound) return;
    bound = true;
    for (const name of ['cartovox:projection-changed', 'cartovox:map-turned', 'cartovox:map-moved', 'cartovox:own-map']) {
      doc.addEventListener(name, () => { if (panel?.open) sync(); });
    }
    doc.defaultView?.addEventListener('cartovox:world-opened', () => {
      if (panel?.open && view?.worldId !== appState().activeWorldId) close();
    });
    doc.defaultView?.addEventListener('atlas:interface-language-changed', () => {
      if (panel?.open && activeTab === 'routes') routeEditor?.render();
    });
    doc.getElementById('active-map-img')?.addEventListener('load', () => { if (panel?.open) sync(); });
    doc.getElementById('lore-map-overlay')?.addEventListener('click', event => {
      if (!panel?.open || activeTab !== 'routes' || appState().mapPickHandler !== routeEditor?.pick
          || !routeEditor?.isDrawing()) return;
      const marker = event.target.closest('[data-lore-feature][data-lat][data-lon]');
      if (!marker) return;
      event.stopPropagation();
      routeEditor.pick({ lat: Number(marker.dataset.lat), lon: Number(marker.dataset.lon) });
    }, true);
  }

  async function showTab(tab, chosenGood = '') {
    activeTab = tab;
    const routes = tab === 'routes';
    const token = ++version;
    for (const button of panel.querySelectorAll('[data-trade-tab]')) {
      const selected = button.dataset.tradeTab === tab;
      button.setAttribute('aria-selected', String(selected));
      button.tabIndex = selected ? 0 : -1;
    }
    node('trade-flow-content').hidden = routes;
    node('trade-flow-actions').hidden = routes;
    node('trade-route-content').hidden = !routes;
    if (routes) {
      routeEditor ||= globalThis.AtlasTradeRoutes.create({host: node('trade-route-content'), state: appState(),
        fetch: (...args) => view.fetch(...args), escape, redraw: sync,
        confirm: options => requestConfirmation(options)});
      return routeEditor.open(view.worldId);
    }
    routeEditor?.pause();
    try {
      if (!view.sheet) await loadSheet();
      if (token !== version || !panel.open) return;
      const good = chosenGood || view.good || view.sheet?.goods?.[0]?.id || '';
      panel.classList.toggle('is-empty', !good);
      if (!good) {
        node('trade-flows-summary').textContent = `${t('No market in this world trades anything yet.')} ${t('Trade flows show where each good is made and where it sells once the world has towns with markets.')}`;
        const routes = doc.createElement('button');
        routes.className = 'btn btn-ghost btn-sm';
        routes.type = 'button';
        routes.dataset.tip = t('See the roads between markets.');
        routes.textContent = t('Trade routes');
        routes.onclick = () => node('trade-tab-routes')?.click();
        node('trade-flows-summary').append(' ', routes);
        node('trade-flows-detail').innerHTML = '';
        status('');
        hideOverlay();
        return;
      }
      node('trade-flows-good').value = good;
      await show(good);
    } catch (error) {
      if (token === version) status(error.message);
    }
  }

  /* Opens the panel: { document, fetch, worldId, good? }. */
  async function open(options = {}) {
    doc = options.document || globalThis.document;
    const worldId = options.worldId || appState().activeWorldId;
    if (!doc || !worldId) return null;
    buildPanel();
    bind();
    const fresh = !view || view.worldId !== worldId;
    if (fresh) view = { worldId, fetch: options.fetch || ((...args) => globalThis.fetch(...args)), flows: null, sheet: null, good: '' };
    if (!panel.open) panel.show?.();
    await showTab(options.tab === 'routes' ? 'routes' : 'flows', options.good);
    return panel;
  }

  function close() {
    version++;
    routeEditor?.close();
    hideOverlay();
    if (panel?.open) panel.close();
  }

  function install(target = globalThis.document) {
    const button = target?.getElementById?.('btn-trade-flows');
    if (!button || button.dataset.tradeFlowsBound) return;
    button.dataset.tradeFlowsBound = '1';
    button.addEventListener('click', () => (panel?.open ? close() : open({ document: target })));
  }

  if (globalThis.document) {
    if (globalThis.document.readyState === 'loading') {
      globalThis.document.addEventListener('DOMContentLoaded', () => install(globalThis.document), { once: true });
    } else install(globalThis.document);
  }

  return { open, close, install, segments, url };
}));
