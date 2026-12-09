/* CartoVox region maps on an existing world (docs/region-worlds.md, R1/R2):
   the Region maps section of World › Tools › Continents & regions.

   Lists the world's region maps (GET /api/worlds/{id}/region-maps,
   world/region_maps.py) with each detail level's status and estimate, and
   makes new ones two ways: draw a rectangle on the World map, or "Region map
   here", a region of a chosen size round the middle of the view. Generate
   builds a level through the region map job (followed in the build dock; a
   level that will not fit this machine is refused with its estimate), Open
   shows it in the continent viewer (continent-maps.js openRegion), and
   Delete moves it to the regions' Trash. High and Ultra can also be built
   only where the author looks (the viewer's Finer detail here on a coarser
   level): such a level reads Partly built, Finish generating builds the
   rest, and the card's budget caps what they take, as a continent's.

   Loads with the World workspace, not at Library start. */
(function attachAtlasRegionMaps(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRegionMaps = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function regionMapsModule() {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-US's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const LEVELS = Object.freeze(['standard', 'high', 'ultra']);
  const LEVEL_NAMES = Object.freeze({ standard: 'Standard', high: 'High', ultra: 'Ultra (16K)' });
  const STATUS_LABELS = Object.freeze({
    not_generated: 'Not built', partial: 'Partly built', generated: 'Built', out_of_date: 'Out of date',
    building: 'Building…',
  });
  /* "Region map here" sizes in the author's units (Settings › Units), so
     the picker and the card beside it say the same unit. */
  const HERE_SIZES = Object.freeze({
    imperial: Object.freeze([50, 100, 300]),
    metric: Object.freeze([80, 160, 480]),
  });
  const KM_PER_MI = 1.609344;

  function unitSystem() {
    return globalThis.AtlasUnits?.current?.()
      || (globalThis.document?.documentElement?.dataset?.unitSystem === 'imperial' ? 'imperial' : 'metric');
  }

  function sideText(widthKm, heightKm, system = unitSystem()) {
    return system === 'imperial'
      ? t('{width} × {height} mi', { width: grouped(widthKm / KM_PER_MI), height: grouped(heightKm / KM_PER_MI) })
      : t('{width} × {height} km', { width: grouped(widthKm), height: grouped(heightKm) });
  }

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[ch]);
  }

  function grouped(value, digits = 0) {
    return localeNumber(Number(value || 0), {
      minimumFractionDigits: digits, maximumFractionDigits: digits, signDisplay: 'negative',
    });
  }

  function bytesText(bytes) {
    const value = Number(bytes) || 0;
    return value >= 1024 ** 3 ? `${grouped(value / 1024 ** 3, 1)} GB` : `${grouped(Math.max(1, value / 1024 ** 2))} MB`;
  }

  function timeText(seconds) {
    const value = Math.max(1, Math.round(Number(seconds) || 0));
    if (value < 90) return t('about {count} s', { count: value });
    if (value < 5400) return t('about {count} min', { count: Math.round(value / 60) });
    return t('about {count} h', { count: grouped(value / 3600, 1) });
  }

  function cellText(km) {
    const value = Number(km) || 0;
    return value >= 1 ? t('{size} cells', { size: Units.format('distance-km', value, { digits: 1 }) })
      : t('{size} cells', { size: Units.format('length-m', value * 1000, { digits: value < 0.01 ? 1 : 0 }) });
  }

  /* What one region's card says, from the listing; `building` holds the
     levels whose job runs, which the listing does not know of. */
  function cardModel(row, index, building = new Set()) {
    const side = row?.frame?.bounds_km || [0, 0, 0, 0];
    const levels = LEVELS.map(level => {
      const entry = row?.levels?.[level] || {};
      const status = building.has(level) ? 'building' : String(entry.status || 'not_generated');
      const steps = entry.steps || [];
      const finest = steps[steps.length - 1] || {};
      const estimate = entry.estimate || {};
      const forecast = estimate.cost;
      const costText = globalThis.AtlasJobCosts?.text(forecast, forecast?.fits === false ? 'error' : 'text');
      const detail = status === 'building' ? t('follow it in the build dock')
        : status === 'generated' ? t('{size} on disk', { size: bytesText(entry.disk_bytes) })
        : estimate.refusal?.reason === 'disk' ? estimate.refusal.message
        : t('{size} on disk. {cost}', {
          size: bytesText(estimate.disk_bytes), cost: costText || timeText(estimate.seconds) });
      return {
        level, name: t(LEVEL_NAMES[level]), status, statusLabel: t(STATUS_LABELS[status] || STATUS_LABELS.not_generated),
        cell: cellText(finest.cell_km), detail, refused: estimate.fits === false,
        open: status === 'generated' || status === 'out_of_date',
        generate: status !== 'generated' && status !== 'building',
        // Built where the author looked (Finer detail here): the rest is
        // built whole from here.
        finish: status === 'partial',
        // A finer level built goes alone, as a continent's finer detail does;
        // Standard stays.
        free: level !== 'standard' && status !== 'not_generated' && status !== 'building',
      };
    });
    // The disk High and Ultra built where the author looked may use.
    const finer = row?.finer_detail || null;
    const budget = finer && levels.some(level => level.status !== 'not_generated') ? {
      chosen: Math.round(Number(finer.budget_bytes) / 1024 ** 2),
      choices: (finer.budget_choices_mb || []).map(Number),
    } : null;
    return {
      id: String(row?.id || ''),
      name: row?.name || t('Region {number}', { number: index + 1 }),
      size: sideText(side[1] - side[0], side[3] - side[2]),
      levels, budget, earthTiles: row?.earth_tiles || null,
    };
  }

  function earthOfferHtml(card) {
    const offer = card.earthTiles;
    if (!offer) return '';
    if (card.earthRunning) {
      return `<p class="region-earth-offer" role="status">${escapeHtml(t('Downloading finer Earth data…'))}
        <button type="button" class="btn btn-ghost btn-sm" data-region-action="earth-cancel" data-region="${escapeHtml(card.id)}">${escapeHtml(t('Cancel download'))}</button></p>`;
    }
    if (offer.complete) {
      return `<p class="region-earth-offer" role="status">${escapeHtml(t('Finer Earth data is ready offline ({size}).', { size: bytesText(offer.cached_bytes) }))}</p>`;
    }
    const resumed = offer.partial_bytes
      ? ` <span>${escapeHtml(t('Resumes {size} already downloaded.', { size: bytesText(offer.partial_bytes) }))}</span>` : '';
    return `<p class="region-earth-offer">${resumed}<button type="button" class="btn btn-ghost btn-sm" data-region-action="earth-tiles" data-region="${escapeHtml(card.id)}">${escapeHtml(t('Download finer Earth data ({size}, NOAA ETOPO 2022, CC0)', { size: bytesText(offer.missing_bytes) }))}</button></p>`;
  }

  function create(doc, win) {
    const el = id => doc.getElementById(id);
    const appState = () => globalThis.AtlasHelpers?.appState?.() || win.state || {};
    const bridge = () => win.AtlasEditorBridge || {};
    const viewer = () => win.AtlasContinentMaps?.instance;
    const body = () => el('region-maps-body');
    let initialized = false;
    let listing = null;
    let listingWorld = null;
    let message = '';
    let drawing = null;
    // The levels being built, as world|region|level: the card says so and
    // offers no second Generate while the job runs.
    const building = new Set();
    // The regions whose explicit finer Earth data download runs.
    const earthRunning = new Set();

    async function request(url, options) {
      const response = await win.fetch(url, options);
      let data = {};
      try { data = await response.json(); } catch (_error) { data = {}; }
      return { ok: response.ok, status: response.status, body: data };
    }

    function worldUrl(path) {
      return `/api/worlds/${encodeURIComponent(appState().activeWorldId || '')}/${path}`;
    }

    function say(text) {
      message = text || '';
      const line = el('region-maps-status');
      if (line) line.textContent = message;
    }

    function render() {
      const host = body();
      if (!host) return;
      const rows = listing?.regions || [];
      const unit = unitSystem() === 'imperial' ? 'mi' : 'km';
      const sizes = HERE_SIZES[unitSystem()].map(size => `<option value="${size}">${escapeHtml(
        unit === 'mi' ? t('{size} × {size} mi', { size }) : t('{size} × {size} km', { size }))}</option>`).join('');
      host.innerHTML = `<p class="region-maps-note">${escapeHtml(t('Any part of the world as its own map, from a few miles across to a continent, at up to 16K detail.'))}</p>
        <div class="region-maps-actions">
          <button type="button" class="btn btn-primary btn-sm" data-region-action="draw">${escapeHtml(t('Draw a region'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-region-action="here">${escapeHtml(t('Region map here'))}</button>
          <select id="region-here-size" aria-label="${escapeHtml(t('Size of a region made here'))}">${sizes}</select>
        </div>
        ${listing?.error ? `<p class="region-maps-note">${escapeHtml(listing.error)}</p>` : ''}
        ${rows.length ? `<ul class="continent-list">${rows.map((row, index) => {
          const card = cardModel(row, index, new Set(LEVELS.filter(level => building.has(`${listingWorld}|${row?.id}|${level}`))));
          card.earthRunning = earthRunning.has(`${listingWorld}|${card.id}`);
          return `<li class="continent-card" data-region-map="${escapeHtml(card.id)}">
            <div class="continent-card-head">
              <strong class="continent-card-name">${escapeHtml(card.name)}</strong>
              <span class="continent-card-status">${escapeHtml(card.size)}</span>
            </div>
            ${card.levels.map(level => `<div class="region-level-row" data-level="${level.level}">
              <strong>${escapeHtml(level.name)}</strong>
              <span>${escapeHtml(`${level.statusLabel} · ${level.cell} · ${level.detail}`)}</span>
              ${level.open ? `<button type="button" class="btn btn-primary btn-sm" data-region-action="open" data-region="${escapeHtml(card.id)}" data-level="${level.level}">${escapeHtml(t('Open'))}</button>` : ''}
              ${level.generate && !level.refused ? `<button type="button" class="btn btn-ghost btn-sm" data-region-action="generate" data-region="${escapeHtml(card.id)}" data-level="${level.level}">${escapeHtml(level.status === 'not_generated' ? t('Generate') : level.finish ? t('Finish generating') : t('Update'))}</button>` : ''}
              ${level.free ? `<button type="button" class="btn btn-ghost btn-sm" data-region-action="free" data-region="${escapeHtml(card.id)}" data-level="${level.level}" title="${escapeHtml(t('Free the disk this finer level takes; Standard stays'))}">${escapeHtml(t('Free finer detail'))}</button>` : ''}
            </div>`).join('')}
            ${card.budget ? `<label class="continent-field continent-card-budget"><span>${escapeHtml(t('Finer detail may use'))}</span>
              <select data-region-budget="${escapeHtml(card.id)}">${card.budget.choices.map(mb => `<option value="${mb}"${mb === card.budget.chosen ? ' selected' : ''}>${escapeHtml(bytesText(mb * 1024 ** 2))}</option>`).join('')}</select></label>` : ''}
            ${earthOfferHtml(card)}
            <div class="continent-card-actions"><button type="button" class="btn btn-ghost btn-sm" data-region-action="delete" data-region="${escapeHtml(card.id)}">${escapeHtml(t('Delete'))}</button></div>
          </li>`;
        }).join('')}</ul>` : ''}
        <p class="side-note continents-status" id="region-maps-status" role="status" aria-live="polite">${escapeHtml(message)}</p>`;
    }

    async function load() {
      const worldId = appState().activeWorldId;
      if (!worldId) return;
      if (listingWorld !== worldId) { listing = null; message = ''; }
      const { ok, status, body: data } = await request(worldUrl('region-maps')).catch(error => ({
        ok: false, status: 0, body: { error: String(error?.message || error) } }));
      if (appState().activeWorldId !== worldId) return;
      listingWorld = worldId;
      listing = ok ? data : { error: status === 409 && data.needs_update
        ? t('This world was made before region maps. Update it to this version first.')
        : (data.error || t('The region maps could not be read.')) };
      render();
    }

    async function make(extent) {
      say(t('Framing the region…'));
      const { ok, body: data } = await request(worldUrl('region-maps'), {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ extent }),
      });
      say(ok ? t('Region framed: choose a detail level and Generate it.') : (data.error || t('That region could not be made.')));
      await load();
      return ok ? data : null;
    }

    async function generate(region, level) {
      const worldId = appState().activeWorldId;
      say(t('Starting the region map…'));
      const { ok, body: data } = await request(worldUrl(`region-maps/${encodeURIComponent(region)}/generate`), {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ level }),
      });
      if (!ok) { say(win.AtlasJobCosts?.text(data.cost, 'error') || data.error || t('The region map could not start.')); return; }
      if (data.status === 'ready') { say(t('The region map is ready')); load(); return; }
      say(t('Building the region map; follow it in the build dock.'));
      const key = `${worldId}|${region}|${level}`;
      building.add(key);
      const after = () => {
        building.delete(key);
        if (appState().activeWorldId === worldId) load();
      };
      const done = () => {
        say(t('The region map is ready'));
        // The dock's Open the map opens this region, not the world.
        viewer()?.finishedInDock?.(worldId, 'region_map', () => viewer()?.openRegion?.(region, level));
        after();
      };
      bridge().pollGenerationLogs?.(worldId, { kind: 'region_map', onComplete: done, onFailure: after, onCancel: after });
      render();
    }

    async function remove(region) {
      const { ok, body: data } = await request(worldUrl(`region-maps/${encodeURIComponent(region)}`), { method: 'DELETE' });
      say(ok ? t('The region map is in the Trash') : (data.error || t('The region map could not be deleted.')));
      load();
    }

    /* Free finer detail: one finer level of a region goes to the regions'
       Trash; its Standard stays. */
    async function freeLevel(region, level) {
      const viewer_ = viewer();
      const current = viewer_?.current?.();
      if (current?.region === region && current.level === level) viewer_.close?.();
      const { ok, body: data } = await request(
        worldUrl(`region-maps/${encodeURIComponent(region)}?level=${encodeURIComponent(level)}`),
        { method: 'DELETE' });
      say(ok ? t('That finer detail is in the Trash') : (data.error || t('The finer detail could not be freed.')));
      // A coarser level open in the viewer stops drawing it.
      if (ok && current?.region === region && current.level !== level) viewer_.refreshDetail?.();
      load();
    }

    /* The disk a region's High and Ultra built where the author looked may
       use (as a continent's finer detail). */
    async function setBudget(region, megabytes) {
      const { ok, body: data } = await request(worldUrl(`region-maps/${encodeURIComponent(region)}/generate`), {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ level: 'high', budget_mb: megabytes, build: false }),
      });
      say(ok ? t('Finer detail may now use {size}', { size: bytesText(megabytes * 1024 ** 2) })
        : (data.error || t('The disk budget could not be kept.')));
      load();
    }

    async function earthTiles(region) {
      const worldId = appState().activeWorldId;
      say(t('Starting the finer Earth data download…'));
      const { ok, body: data } = await request(worldUrl(`region-maps/${encodeURIComponent(region)}/earth-tiles`), {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
      });
      if (!ok) { say(data.error || t('The finer Earth data could not be started.')); return; }
      if (data.status === 'ready') { say(t('Finer Earth data is already ready offline')); load(); return; }
      const key = `${worldId}|${region}`;
      earthRunning.add(key);
      const after = () => {
        earthRunning.delete(key);
        if (appState().activeWorldId === worldId) load();
      };
      say(t('Downloading finer Earth data; follow it in the build dock.'));
      bridge().pollGenerationLogs?.(worldId, { kind: 'earth_tiles',
        onComplete: () => { say(t('Finer Earth data is ready offline')); after(); },
        onFailure: () => { say(t('The finer Earth data could not be downloaded.')); after(); },
        onCancel: after });
      render();
    }

    async function cancelEarth(region) {
      const worldId = appState().activeWorldId;
      const { ok, body: data } = await request('/api/generate/cancel', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ world_id: worldId }),
      });
      say(ok ? t('Stopping the download; what arrived is kept.')
        : (data.error || t('The download could not be stopped.')));
    }

    function onChange(event) {
      const control = event.target.closest?.('[data-region-budget]');
      if (!control || !body()?.contains(control)) return;
      setBudget(control.dataset.regionBudget, Number(control.value));
    }

    // -- where on the World map ----------------------------------------------

    function latLonAt(clientX, clientY) {
      const geometry = win.AtlasMapGeometry;
      const image = el('active-map-img');
      if (!geometry || !image) return null;
      const rect = geometry.geoRectForImage(image, bridge().currentGeoFrame?.() || null);
      return geometry.pointToLatLon(rect, clientX, clientY);
    }

    function hereExtent(point) {
      const system = unitSystem();
      const size = Number(el('region-here-size')?.value) || HERE_SIZES[system][0];
      return { kind: 'centre', lat: point.lat, lon: point.lon, width: size, height: size,
        unit: system === 'imperial' ? 'mi' : 'km' };
    }

    /* Zoomed in, the region goes round the middle of the view. At the
       whole world's zoom the middle is as often open ocean (the fresh-eyes
       walkthrough built an all-blue region), so the author clicks the land
       the region should frame instead. */
    function here() {
      const viewport = el('map-viewport');
      if (!viewport) return;
      if (!(Number(appState().mapZoom) > 1.05)) { pickHere(viewport); return; }
      const box = viewport.getBoundingClientRect();
      const point = latLonAt(box.left + box.width / 2, box.top + box.height / 2);
      if (!point) { say(t('Open the world map first.')); return; }
      make(hereExtent(point));
    }

    function pickHere(viewport) {
      if (drawing) return;
      viewer()?.close?.();
      const layer = doc.createElement('div');
      layer.className = 'region-draw-layer';
      layer.id = 'region-draw-layer';
      layer.innerHTML = `<p class="region-draw-hint">${escapeHtml(t('Click the land the region should frame, or zoom in and choose Region map here again. Esc cancels.'))}</p>`;
      viewport.appendChild(layer);
      layer.addEventListener('pointerup', event => {
        if (event.button !== 0) return;
        event.preventDefault();
        event.stopPropagation();
        const point = latLonAt(event.clientX, event.clientY);
        stopDrawing();
        if (!point) { say(t('Click on the world map.')); return; }
        make(hereExtent(point));
      });
      // The map's own wheel zoom passes through, so zooming in is a way on.
      for (const type of ['pointerdown', 'mousedown', 'dblclick', 'click']) {
        layer.addEventListener(type, event => event.stopPropagation());
      }
      const onKey = event => {
        if (event.key !== 'Escape') return;
        event.preventDefault();
        event.stopPropagation();
        stopDrawing();
        say('');
      };
      doc.addEventListener('keydown', onKey, true);
      drawing = { layer, onKey };
      say(t('Click the land the region should frame.'));
    }

    function stopDrawing() {
      if (!drawing) return;
      drawing.layer.remove();
      doc.removeEventListener('keydown', drawing.onKey, true);
      drawing = null;
    }

    function startDrawing() {
      const viewport = el('map-viewport');
      if (!viewport || drawing) return;
      viewer()?.close?.();
      const layer = doc.createElement('div');
      layer.className = 'region-draw-layer';
      layer.id = 'region-draw-layer';
      layer.innerHTML = `<p class="region-draw-hint">${escapeHtml(t('Drag a rectangle over the region. Esc cancels.'))}</p><div class="region-draw-box" hidden></div>`;
      viewport.appendChild(layer);
      const boxNode = layer.querySelector('.region-draw-box');
      let start = null;
      const local = event => {
        const rect = layer.getBoundingClientRect();
        return { x: event.clientX - rect.left, y: event.clientY - rect.top, cx: event.clientX, cy: event.clientY };
      };
      layer.addEventListener('pointerdown', event => {
        if (event.button !== 0) return;
        event.preventDefault();
        event.stopPropagation();
        start = local(event);
        layer.setPointerCapture?.(event.pointerId);
      });
      layer.addEventListener('pointermove', event => {
        if (!start) return;
        const now = local(event);
        boxNode.hidden = false;
        boxNode.style.left = `${Math.min(start.x, now.x)}px`;
        boxNode.style.top = `${Math.min(start.y, now.y)}px`;
        boxNode.style.width = `${Math.abs(now.x - start.x)}px`;
        boxNode.style.height = `${Math.abs(now.y - start.y)}px`;
      });
      layer.addEventListener('pointerup', event => {
        if (!start) return;
        const end = local(event);
        const first = latLonAt(start.cx, start.cy);
        const second = latLonAt(end.cx, end.cy);
        start = null;
        stopDrawing();
        if (!first || !second) { say(t('Draw the rectangle on the world map.')); return; }
        if (Math.abs(first.lat - second.lat) < 1e-3 || Math.abs(first.lon - second.lon) < 1e-3) {
          say(t('Drag a larger rectangle.'));
          return;
        }
        make({ kind: 'rectangle', west: Math.min(first.lon, second.lon), east: Math.max(first.lon, second.lon),
          south: Math.min(first.lat, second.lat), north: Math.max(first.lat, second.lat) });
      });
      for (const type of ['mousedown', 'wheel', 'dblclick', 'click']) {
        layer.addEventListener(type, event => event.stopPropagation());
      }
      const onKey = event => {
        if (event.key !== 'Escape') return;
        event.preventDefault();
        event.stopPropagation();
        stopDrawing();
        say('');
      };
      doc.addEventListener('keydown', onKey, true);
      drawing = { layer, onKey };
      say(t('Drag a rectangle over the region on the map.'));
    }

    function onClick(event) {
      const control = event.target.closest?.('[data-region-action]');
      if (!control || !body()?.contains(control)) return;
      const action = control.dataset.regionAction;
      if (action === 'draw') startDrawing();
      else if (action === 'here') here();
      else if (action === 'generate') generate(control.dataset.region, control.dataset.level);
      else if (action === 'open') viewer()?.openRegion?.(control.dataset.region, control.dataset.level);
      else if (action === 'delete') remove(control.dataset.region);
      else if (action === 'free') freeLevel(control.dataset.region, control.dataset.level);
      else if (action === 'earth-tiles') earthTiles(control.dataset.region);
      else if (action === 'earth-cancel') cancelEarth(control.dataset.region);
    }

    function init() {
      if (initialized) return;
      const panel = el('continents-panel');
      if (!panel || !body()) return;
      initialized = true;
      body().addEventListener('click', onClick);
      body().addEventListener('change', onChange);
      render();
      // The drawer opening (continent-maps.js) reads the list afresh.
      let shown = !panel.classList.contains('hidden');
      if (win.MutationObserver) {
        new win.MutationObserver(() => {
          const now = !panel.classList.contains('hidden');
          if (now && !shown) load();
          shown = now;
        }).observe(panel, { attributes: true, attributeFilter: ['class'] });
      }
      if (!panel.classList.contains('hidden')) load();
    }

    return Object.freeze({ init, load, make, generate, startDrawing, here, pickHere, stopDrawing });
  }

  const api = { create, cardModel };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = create(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return Object.freeze(api);
}));
