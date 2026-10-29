/* CartoVox continent maps: the Continents tool and the continent viewer.

   World › Tools › Continents lists the world's continents
   (GET /api/worlds/{id}/continents, world/continents.py) with each one's
   size, status, estimate and disk use, and offers Generate (a cancellable
   job followed in the build dock), Open and Delete (to the continents'
   Trash). A world made before continent maps is offered Update to this
   version instead.

   Open shows the continent in the World map's own shell: a canvas over the
   map, with a scope switch "World · <continent>" in its bar. It draws the
   continent's own tiles on its Lambert azimuthal equal-area frame
   (GET …/continent-tile, world/continent_views.py), deeper tiles as the
   author zooms, the coast as vectors, and the world's places, realm
   borders and rivers projected through the frame (map-projection-laea.js).
   A click reads the fine cell into the cell inspector. The layer browser
   still chooses the view: views the continent cannot draw yet are greyed
   out. Esc, or World in the switch, goes back to the world exactly as it
   was: the world map is never touched while a continent is open.

   Loads with the World workspace, not at Library start. */
(function attachAtlasContinentMaps(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasContinentMaps = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function continentMapsModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const SEASON_LABELS = Object.freeze({
    midwinter: 'Midwinter', spring: 'Spring', midsummer: 'Midsummer', autumn: 'Autumn',
  });
  const STATUS_LABELS = Object.freeze({
    not_generated: 'Not generated',
    partial: 'Partly generated',
    generated: 'Generated',
    out_of_date: 'Out of date',
  });
  /* Lore-map places drawn on a continent, by how readily they are named:
     capitals first, then towns and ports, then landmarks once zoomed in. */
  const PLACE_RANKS = Object.freeze({
    capitals: 0, settlements: 1, ports: 1, wonders: 2, passes: 2,
    volcanoes: 3, active_volcanoes: 3, caves: 3, hot_springs: 3,
  });
  const UNAVAILABLE = 'Not on continent maps yet';

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[ch]);
  }

  function grouped(value, digits = 0) {
    return Number(value).toLocaleString('en-US', {
      minimumFractionDigits: digits, maximumFractionDigits: digits,
    });
  }

  function areaText(km2) {
    const value = Number(km2) || 0;
    return value >= 1e6 ? `${grouped(value / 1e6, 1)} M km²` : `${grouped(value)} km²`;
  }

  function bytesText(bytes) {
    const value = Number(bytes) || 0;
    if (value >= 1024 ** 3) return `${grouped(value / 1024 ** 3, 1)} GB`;
    if (value >= 1024 ** 2) return `${grouped(value / 1024 ** 2, value >= 100 * 1024 ** 2 ? 0 : 1)} MB`;
    return `${grouped(value / 1024, 0)} KB`;
  }

  function secondsText(seconds) {
    const value = Math.max(1, Math.round(Number(seconds) || 0));
    if (value < 90) return t('about {count} s', { count: value });
    return t('about {count} min', { count: Math.round(value / 60) });
  }

  /* What a card says about one continent, from the listing. */
  function cardModel(row) {
    const standard = row?.levels?.standard || {};
    const status = String(row?.status || 'not_generated');
    const measured = standard.measured || null;
    const estimate = standard.estimate || {};
    const facts = [
      { label: t('Area'), value: areaText(row?.area_km2) },
      { label: t('Detail'), value: t('{cell} km cells · {tiles} tiles', {
        cell: grouped(standard.cell_km || 0, 1), tiles: grouped(standard.tile_count || 0) }) },
    ];
    if (measured && status !== 'not_generated') {
      facts.push({ label: t('On disk'), value: bytesText(measured.disk_bytes) });
    } else {
      facts.push({ label: t('Estimate'), value: t('{time} · {size} on disk', {
        time: secondsText(estimate.seconds), size: bytesText(estimate.disk_bytes) }) });
    }
    const actions = [];
    if (status === 'generated' || status === 'out_of_date' || status === 'partial') {
      if (status !== 'partial') actions.push({ action: 'open', label: t('Open'), primary: true });
    }
    if (status === 'not_generated') actions.push({ action: 'generate', label: t('Generate'), primary: true });
    if (status === 'partial') actions.push({ action: 'generate', label: t('Finish generating'), primary: true });
    if (status === 'out_of_date') actions.push({ action: 'generate', label: t('Update'), primary: false });
    if (status !== 'not_generated') actions.push({ action: 'delete', label: t('Delete'), primary: false });
    return {
      number: Number(row?.number), name: row?.name || t('Continent {number}', { number: row?.number }),
      status, statusLabel: t(STATUS_LABELS[status] || STATUS_LABELS.not_generated), facts, actions,
    };
  }

  /* Which continent view a catalogue view stands for, or null. */
  function continentViewFor(catalogView, info) {
    const row = info?.catalog_views?.[catalogView];
    return row ? { view: row.view, season: row.season || null } : null;
  }

  /* The tile level for a zoom: the shallowest whose pixels are at least as
     fine as the screen's. `scale` is screen pixels per frame cell. */
  function levelFor(info, scale, pixelRatio = 1) {
    const wanted = Math.max(scale * pixelRatio, 1e-9);
    const level = Math.ceil(Math.log2(wanted / info.base_pixels_per_cell));
    return Math.max(0, Math.min(info.max_level, Number.isFinite(level) ? level : 0));
  }

  /* Tiles of a level covering a rectangle of frame cells. */
  function tilesFor(info, level, x0, y0, x1, y1) {
    const perCell = info.base_pixels_per_cell * 2 ** level;
    const span = info.tile_size / perCell;
    const columns = Math.ceil(info.frame.width * perCell / info.tile_size);
    const rows = Math.ceil(info.frame.height * perCell / info.tile_size);
    const out = [];
    const c0 = Math.max(0, Math.floor(x0 / span));
    const c1 = Math.min(columns - 1, Math.floor(x1 / span));
    const r0 = Math.max(0, Math.floor(y0 / span));
    const r1 = Math.min(rows - 1, Math.floor(y1 / span));
    for (let y = r0; y <= r1; y += 1) {
      for (let x = c0; x <= c1; x += 1) out.push({ level, x, y, span, cellX: x * span, cellY: y * span });
    }
    return out;
  }

  function create(doc, win) {
    const el = id => doc.getElementById(id);
    const appState = () => globalThis.AtlasHelpers?.appState?.() || win.state || {};
    const bridge = () => win.AtlasEditorBridge || {};
    const laea = () => win.AtlasLaea;
    const panel = () => el('continents-panel');
    const button = () => el('btn-continents');
    let initialized = false;
    let listing = null;
    let listingWorld = null;
    let busy = false;
    // The open continent, or null.
    let open = null;
    let stage = null;
    let canvas = null;
    let frameRequest = 0;
    let libraryObserver = null;
    let inspectorOpened = false;

    function announce(text) {
      const status = el('continents-status');
      if (status) status.textContent = text || '';
    }

    async function getJson(url, options) {
      const response = await win.fetch(url, options);
      let body = {};
      try { body = await response.json(); } catch (_) { body = {}; }
      return { ok: response.ok, status: response.status, body };
    }

    // -- the Continents panel ----------------------------------------------

    function renderList() {
      const host = el('continents-body');
      if (!host) return;
      if (busy && !listing) {
        host.innerHTML = `<p class="continents-note">${escapeHtml(t('Reading the continents…'))}</p>`;
        return;
      }
      if (listing?.needsUpdate) {
        host.innerHTML = `<div class="continents-update">
            <p>${escapeHtml(t('This world was made before continent maps. Update it to this version to frame its continents.'))}</p>
            <button type="button" class="btn btn-primary btn-sm" data-ui-action="update-world-version">${escapeHtml(t('Update to this version'))}</button>
          </div>`;
        return;
      }
      if (listing?.error) {
        host.innerHTML = `<p class="continents-note">${escapeHtml(listing.error)}</p>`;
        return;
      }
      const rows = listing?.continents || [];
      if (!rows.length) {
        host.innerHTML = `<p class="continents-note">${escapeHtml(t('This world has no landmass large enough to be a continent.'))}</p>`;
        return;
      }
      host.innerHTML = `<p class="continents-intro">${escapeHtml(t('Each continent can be built at several times the world’s detail and opened as its own map.'))}</p>
        <ul class="continent-list">${rows.map(row => {
          const card = cardModel(row);
          return `<li class="continent-card" data-continent="${card.number}">
            <div class="continent-card-head">
              <strong class="continent-card-name">${escapeHtml(card.name)}</strong>
              <span class="continent-card-status" data-status="${escapeHtml(card.status)}">${escapeHtml(card.statusLabel)}</span>
            </div>
            <dl class="continent-card-facts">${card.facts.map(fact => `<div><dt>${escapeHtml(fact.label)}</dt><dd>${escapeHtml(fact.value)}</dd></div>`).join('')}</dl>
            <div class="continent-card-actions">${card.actions.map(action => `<button type="button" class="btn ${action.primary ? 'btn-primary' : 'btn-ghost'} btn-sm" data-continent-action="${action.action}" data-number="${card.number}">${escapeHtml(action.label)}</button>`).join('')}</div>
          </li>`;
        }).join('')}</ul>`;
    }

    async function load() {
      const worldId = appState().activeWorldId;
      if (!worldId) return;
      busy = true;
      if (listingWorld !== worldId) listing = null;
      renderList();
      try {
        const { ok, status, body } = await getJson(`/api/worlds/${encodeURIComponent(worldId)}/continents`);
        if (appState().activeWorldId !== worldId) return;
        listingWorld = worldId;
        if (status === 409 && body.needs_update) listing = { needsUpdate: true };
        else if (!ok) listing = { error: body.error || t('The continents could not be read.') };
        else listing = body;
      } catch (error) {
        listing = { error: String(error?.message || error) };
      } finally {
        busy = false;
        renderList();
      }
    }

    function showPanel() {
      panel()?.classList.remove('hidden');
      button()?.setAttribute('aria-pressed', 'true');
      load();
    }

    function hidePanel() {
      panel()?.classList.add('hidden');
      button()?.setAttribute('aria-pressed', 'false');
    }

    function togglePanel() {
      if (panel()?.classList.contains('hidden')) showPanel(); else hidePanel();
    }

    async function generate(number) {
      const worldId = appState().activeWorldId;
      if (!worldId) return;
      announce(t('Starting the continent map…'));
      const { ok, body } = await getJson(
        `/api/worlds/${encodeURIComponent(worldId)}/continents/${number}/generate`,
        { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      if (!ok) {
        announce(body.error || t('The continent map could not start.'));
        return;
      }
      if (body.status === 'ready') {
        announce(t('The continent map is ready'));
        load();
        return;
      }
      announce(t('Building the continent map; follow it in the build dock.'));
      const after = () => { if (appState().activeWorldId === worldId) load(); };
      bridge().pollGenerationLogs?.(worldId, {
        kind: 'continent_map', onComplete: after, onFailure: after, onCancel: after,
      });
      load();
    }

    async function remove(number) {
      const worldId = appState().activeWorldId;
      if (!worldId) return;
      if (open && open.number === number) close();
      const { ok, body } = await getJson(
        `/api/worlds/${encodeURIComponent(worldId)}/continents/${number}`, { method: 'DELETE' });
      announce(ok ? t('The continent map is in the Trash') : (body.error || t('The continent map could not be deleted.')));
      load();
    }

    function onPanelClick(event) {
      const control = event.target.closest?.('[data-continent-action]');
      if (!control || !panel()?.contains(control)) return;
      const number = Number(control.dataset.number);
      const action = control.dataset.continentAction;
      if (action === 'generate') generate(number);
      else if (action === 'open') openContinent(number);
      else if (action === 'delete') remove(number);
    }

    // -- the viewer --------------------------------------------------------

    function buildStage() {
      if (stage) return stage;
      const viewport = el('map-viewport');
      if (!viewport) return null;
      stage = doc.createElement('div');
      stage.id = 'continent-stage';
      stage.className = 'continent-stage';
      stage.hidden = true;
      stage.setAttribute('role', 'region');
      stage.setAttribute('aria-label', t('Continent map'));
      stage.innerHTML = `
        <canvas class="continent-canvas" id="continent-canvas" tabindex="0"
                aria-label="${escapeHtml(t('Continent map: drag to pan, scroll to zoom, click for a reading'))}"></canvas>
        <div class="continent-bar" id="continent-bar">
          <div class="continent-scope" role="group" aria-label="${escapeHtml(t('Map scope'))}">
            <button type="button" class="continent-scope-world" id="continent-scope-world"
                    title="${escapeHtml(t('Back to the world (Esc)'))}">${escapeHtml(t('World'))}</button>
            <span class="continent-scope-dot" aria-hidden="true">·</span>
            <button type="button" class="continent-scope-here" id="continent-scope-here" aria-current="page"></button>
          </div>
          <label class="continent-field"><span>${escapeHtml(t('View'))}</span>
            <select id="continent-view-select"></select></label>
          <label class="continent-field" id="continent-season-field" hidden><span>${escapeHtml(t('Season'))}</span>
            <select id="continent-season-select"></select></label>
          <fieldset class="continent-overlays">
            <legend class="sr-only">${escapeHtml(t('Overlays'))}</legend>
            <label><input type="checkbox" data-overlay="places" checked> ${escapeHtml(t('Places'))}</label>
            <label><input type="checkbox" data-overlay="borders" checked> ${escapeHtml(t('Borders'))}</label>
            <label><input type="checkbox" data-overlay="rivers" checked> ${escapeHtml(t('Rivers'))}</label>
          </fieldset>
        </div>
        <p class="continent-note" id="continent-note" role="status" aria-live="polite"></p>`;
      const container = el('map-container');
      if (container?.parentElement === viewport) container.after(stage); else viewport.prepend(stage);
      canvas = stage.querySelector('canvas');
      wireStage();
      return stage;
    }

    function note(text) {
      const line = el('continent-note');
      if (line) line.textContent = text || '';
    }

    function syncBar() {
      if (!open) return;
      el('continent-scope-here').textContent = open.info.name || t('Continent {number}', { number: open.number });
      const views = el('continent-view-select');
      views.innerHTML = open.info.views.map(view => `<option value="${escapeHtml(view.id)}"${view.id === open.view ? ' selected' : ''}>${escapeHtml(t(view.title))}</option>`).join('');
      const seasonal = open.info.views.find(view => view.id === open.view)?.seasonal;
      el('continent-season-field').hidden = !seasonal;
      el('continent-season-select').innerHTML = [`<option value="">${escapeHtml(t('The year'))}</option>`,
        ...open.info.seasons.map(season => `<option value="${season}"${season === open.season ? ' selected' : ''}>${escapeHtml(t(SEASON_LABELS[season] || season))}</option>`)].join('');
    }

    function setView(view, season = null) {
      if (!open || !open.info.views.some(row => row.id === view)) return;
      open.view = view;
      open.season = open.info.views.find(row => row.id === view)?.seasonal ? season : null;
      syncBar();
      markLibrary();
      draw();
    }

    async function openContinent(number) {
      const worldId = appState().activeWorldId;
      if (!worldId || !buildStage()) return false;
      // From a dossier in another workspace: the World map first.
      if (!el('tab-studio')?.classList.contains('active')) await win.switchTab?.('studio');
      hidePanel();
      note(t('Opening the continent…'));
      const { ok, body } = await getJson(`/api/worlds/${encodeURIComponent(worldId)}/continent-map?number=${number}`);
      if (!ok) {
        note('');
        announce(body.error || t('The continent map could not be opened.'));
        showPanel();
        return false;
      }
      const catalogue = continentViewFor(appState().activeLayer, body);
      open = {
        worldId, number, info: body, view: catalogue?.view || 'relief', season: catalogue?.season || null,
        overlays: { places: true, borders: true, rivers: true },
        images: new Map(), coasts: new Map(), places: null, lines: null,
        camera: null,
        // The world's own view, put back on the way out: a category chosen
        // in the layer browser meanwhile selects one behind the continent.
        worldLayer: appState().activeLayer || null,
      };
      stage.hidden = false;
      doc.body.classList.add('continent-map-open');
      fit();
      syncBar();
      markLibrary();
      loadOverlays(open);
      draw();
      note(t('{name}: the continent’s own fields at {cell} km cells', {
        name: body.name || '', cell: grouped(body.frame.cell_km, 1) }));
      canvas?.focus({ preventScroll: true });
      return true;
    }

    function close() {
      if (!open) return;
      const worldLayer = open.worldLayer;
      open = null;
      if (worldLayer && appState().activeLayer !== worldLayer) win.selectMapView?.(worldLayer);
      if (stage) stage.hidden = true;
      doc.body.classList.remove('continent-map-open');
      unmarkLibrary();
      if (inspectorOpened) {
        el('cell-inspector')?.classList.add('hidden');
        inspectorOpened = false;
      }
    }

    function size() {
      const rect = canvas.getBoundingClientRect();
      return { width: Math.max(1, rect.width), height: Math.max(1, rect.height) };
    }

    function fit() {
      if (!open) return;
      const { width, height } = size();
      const frame = open.info.frame;
      const scale = 0.94 * Math.min(width / frame.width, height / frame.height);
      open.camera = { scale, cx: frame.width / 2, cy: frame.height / 2, fit: scale };
    }

    function zoomBy(factor, px = null, py = null) {
      if (!open) return;
      const { width, height } = size();
      const camera = open.camera;
      const ax = px ?? width / 2;
      const ay = py ?? height / 2;
      // The cell under the pointer stays under it.
      const cellX = camera.cx + (ax - width / 2) / camera.scale;
      const cellY = camera.cy + (ay - height / 2) / camera.scale;
      const deepest = open.info.base_pixels_per_cell * 2 ** open.info.max_level;
      const next = Math.max(camera.fit * 0.5, Math.min(deepest, camera.scale * factor));
      camera.cx = cellX - (ax - width / 2) / next;
      camera.cy = cellY - (ay - height / 2) / next;
      camera.scale = next;
      draw();
    }

    function tileUrl(tile, kind) {
      const info = open.info;
      const base = `/api/worlds/${encodeURIComponent(open.worldId)}/continent-tile?number=${open.number}`
        + `&level=${tile.level}&x=${tile.x}&y=${tile.y}&rev=${info.revision}`;
      if (kind === 'geography') return `${base}&kind=geography`;
      return `${base}&view=${encodeURIComponent(open.view)}${open.season ? `&season=${open.season}` : ''}`;
    }

    function image(tile) {
      const key = `${open.view}|${open.season || ''}|${tile.level}|${tile.x}|${tile.y}`;
      let entry = open.images.get(key);
      if (!entry) {
        const picture = new win.Image();
        entry = { picture, ready: false };
        const current = open;
        picture.onload = () => { entry.ready = true; if (open === current) draw(); };
        picture.src = tileUrl(tile, 'raster');
        open.images.set(key, entry);
      }
      return entry;
    }

    function coast(tile) {
      const key = `${tile.level}|${tile.x}|${tile.y}`;
      let entry = open.coasts.get(key);
      if (!entry) {
        entry = { paths: null };
        open.coasts.set(key, entry);
        const current = open;
        getJson(tileUrl(tile, 'geography')).then(({ ok, body }) => {
          entry.paths = ok ? (body.paths || []).map(path => new win.Path2D(path.d)) : [];
          if (open === current) draw();
        }).catch(() => { entry.paths = []; });
      }
      return entry;
    }

    async function loadOverlays(current) {
      const worldId = encodeURIComponent(current.worldId);
      const [places, lines] = await Promise.all([
        getJson(`/api/worlds/${worldId}/lore-map`).catch(() => ({ ok: false, body: {} })),
        getJson(`/api/worlds/${worldId}/continent-overlays?number=${current.number}`).catch(() => ({ ok: false, body: {} })),
      ]);
      if (open !== current) return;
      const frame = current.info.frame;
      const project = (lat, lon) => {
        const point = laea()?.toFraction(frame, lat, lon);
        return point && point.fx > -0.05 && point.fx < 1.05 && point.fy > -0.05 && point.fy < 1.05
          ? [point.fx * frame.width, point.fy * frame.height] : null;
      };
      current.places = (places.ok ? places.body.features || [] : []).map(row => {
        const rank = row.category === 'realm_borders' ? -1 : PLACE_RANKS[row.category];
        if (rank === undefined) return null;
        const at = project(Number(row.lat), Number(row.lon));
        return at ? { name: row.name, rank, x: at[0], y: at[1] } : null;
      }).filter(Boolean).sort((a, b) => a.rank - b.rank);
      const line = points => points.map(([lat, lon]) => project(lat, lon));
      current.lines = {
        rivers: (lines.ok ? lines.body.rivers || [] : []).map(row => ({ weight: row.weight, points: line(row.points) })),
        borders: (lines.ok ? lines.body.borders || [] : []).map(points => ({ points: line(points) })),
      };
      draw();
    }

    function draw() {
      if (!open || frameRequest) return;
      frameRequest = (win.requestAnimationFrame || (fn => win.setTimeout(fn, 16)))(() => {
        frameRequest = 0;
        paint();
      });
    }

    function paint() {
      if (!open || !canvas) return;
      if (appState().activeWorldId !== open.worldId) { close(); return; }
      const ratio = win.devicePixelRatio || 1;
      const { width, height } = size();
      if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
        canvas.width = Math.round(width * ratio);
        canvas.height = Math.round(height * ratio);
      }
      const ctx = canvas.getContext('2d');
      const camera = open.camera;
      const info = open.info;
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      // Screen px of frame cell (x, y): (x - cx) * scale + width / 2.
      const left = camera.cx - width / 2 / camera.scale;
      const top = camera.cy - height / 2 / camera.scale;
      const right = camera.cx + width / 2 / camera.scale;
      const bottom = camera.cy + height / 2 / camera.scale;
      const level = levelFor(info, camera.scale, ratio);
      ctx.imageSmoothingEnabled = true;
      ctx.imageSmoothingQuality = 'high';
      let waiting = 0;
      // Coarser tiles first, so a tile still loading shows its parent.
      for (let depth = 0; depth <= level; depth += 1) {
        for (const tile of tilesFor(info, depth, left, top, right, bottom)) {
          const entry = image(tile);
          if (!entry.ready) { if (depth === level) waiting += 1; continue; }
          const sx = ((tile.cellX - camera.cx) * camera.scale + width / 2) * ratio;
          const sy = ((tile.cellY - camera.cy) * camera.scale + height / 2) * ratio;
          const extent = tile.span * camera.scale * ratio;
          ctx.drawImage(entry.picture, sx, sy, extent + 0.5, extent + 0.5);
        }
      }
      // The coast, as vectors traced at this level.
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      for (const tile of tilesFor(info, level, left, top, right, bottom)) {
        const entry = coast(tile);
        if (!entry.paths) continue;
        const pixel = tile.span * camera.scale * ratio / info.tile_size;
        ctx.setTransform(pixel, 0, 0, pixel,
          ((tile.cellX - camera.cx) * camera.scale + width / 2) * ratio,
          ((tile.cellY - camera.cy) * camera.scale + height / 2) * ratio);
        ctx.strokeStyle = 'rgba(38, 52, 42, 0.9)';
        ctx.lineWidth = 0.9 * ratio / pixel;
        for (const path of entry.paths) ctx.stroke(path);
      }
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      const toScreen = (x, y) => [(x - camera.cx) * camera.scale + width / 2,
        (y - camera.cy) * camera.scale + height / 2];
      paintLines(ctx, toScreen);
      paintPlaces(ctx, toScreen, width, height);
      placeBar();
      if (stage) stage.setAttribute('aria-busy', waiting ? 'true' : 'false');
      stage?.setAttribute('data-level', String(level));
      stage?.setAttribute('data-view', open.view);
    }

    /* The bar sits beside the World/Maps pill that floats over the map, in
       the same row, so the drawers under the pill never cover it. */
    function placeBar() {
      const bar = el('continent-bar');
      const rail = el('world-task-rail');
      if (!bar || !stage) return;
      const box = stage.getBoundingClientRect();
      if (!rail || !rail.offsetParent) {
        bar.style.top = '8px';
        bar.style.left = '8px';
        return;
      }
      const pill = rail.getBoundingClientRect();
      const left = Math.round(pill.right - box.left + 8);
      // Too narrow beside it: under it instead.
      const beside = box.width - left > 320;
      bar.style.left = `${beside ? left : 8}px`;
      bar.style.top = `${Math.max(8, Math.round((beside ? pill.top : pill.bottom + 8) - box.top))}px`;
      bar.style.maxWidth = `${Math.max(200, Math.round(box.width - (beside ? left : 8) - 8))}px`;
    }

    function polyline(ctx, points, toScreen) {
      let pen = false;
      ctx.beginPath();
      for (const point of points) {
        if (!point) { pen = false; continue; }
        const [x, y] = toScreen(point[0], point[1]);
        if (pen) ctx.lineTo(x, y); else ctx.moveTo(x, y);
        pen = true;
      }
      ctx.stroke();
    }

    function paintLines(ctx, toScreen) {
      const lines = open.lines;
      if (!lines) return;
      const zoom = Math.max(1, open.camera.scale / open.camera.fit);
      if (open.overlays.rivers) {
        ctx.strokeStyle = 'rgba(54, 118, 178, 0.9)';
        for (const river of lines.rivers) {
          ctx.lineWidth = Math.min(4, river.weight * (0.7 + 0.25 * Math.log2(zoom)));
          polyline(ctx, river.points, toScreen);
        }
      }
      if (open.overlays.borders) {
        ctx.strokeStyle = 'rgba(122, 32, 52, 0.85)';
        ctx.lineWidth = 1.3;
        ctx.setLineDash([5, 3]);
        for (const border of lines.borders) polyline(ctx, border.points, toScreen);
        ctx.setLineDash([]);
      }
    }

    function paintPlaces(ctx, toScreen, width, height) {
      if (!open.overlays.places || !open.places) return;
      const zoom = open.camera.scale / open.camera.fit;
      const shownRank = zoom >= 6 ? 3 : zoom >= 3 ? 2 : 1;
      const taken = [];
      const fits = box => !taken.some(other => box[0] < other[2] && box[2] > other[0]
        && box[1] < other[3] && box[3] > other[1]);
      for (const place of open.places) {
        if (place.rank > shownRank) continue;
        const [x, y] = toScreen(place.x, place.y);
        if (x < -40 || y < -20 || x > width + 40 || y > height + 20) continue;
        const realm = place.rank < 0;
        ctx.font = realm ? '600 13px Archivo, sans-serif' : `${place.rank === 0 ? 600 : 500} 12px Archivo, sans-serif`;
        const text = realm ? String(place.name || '').toUpperCase() : String(place.name || '');
        const textWidth = ctx.measureText(text).width;
        const box = realm ? [x - textWidth / 2 - 2, y - 9, x + textWidth / 2 + 2, y + 9]
          : [x - 4, y - 8, x + 8 + textWidth, y + 8];
        if (!fits(box)) continue;
        taken.push(box);
        ctx.lineWidth = 3;
        ctx.strokeStyle = 'rgba(250, 247, 238, 0.9)';
        ctx.fillStyle = realm ? 'rgba(102, 30, 48, 0.95)' : 'rgba(24, 26, 30, 0.95)';
        if (realm) {
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.strokeText(text, x, y);
          ctx.fillText(text, x, y);
          continue;
        }
        ctx.beginPath();
        ctx.arc(x, y, place.rank === 0 ? 3.5 : 2.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.strokeText(text, x + 6, y);
        ctx.fillText(text, x + 6, y);
      }
    }

    // -- reading a cell ----------------------------------------------------

    async function readAt(px, py) {
      if (!open) return;
      const { width, height } = size();
      const camera = open.camera;
      const frame = open.info.frame;
      const fx = (camera.cx + (px - width / 2) / camera.scale) / frame.width;
      const fy = (camera.cy + (py - height / 2) / camera.scale) / frame.height;
      if (fx < 0 || fx > 1 || fy < 0 || fy > 1) return;
      const current = open;
      const { ok, body } = await getJson(`/api/worlds/${encodeURIComponent(current.worldId)}`
        + `/continent-cell?number=${current.number}&fx=${fx.toFixed(6)}&fy=${fy.toFixed(6)}`);
      if (open !== current || !ok) return;
      showReading(body);
    }

    function showReading(cell) {
      const inspector = el('cell-inspector');
      const host = el('cell-inspector-body');
      if (!inspector || !host) return;
      const title = el('cell-inspector-title');
      if (title) title.textContent = t('{name} · fine cell', { name: open?.info?.name || t('Continent') });
      const rows = [
        [t('Where'), `${grouped(Math.abs(cell.latitude), 2)}°${cell.latitude >= 0 ? 'N' : 'S'}, ${grouped(Math.abs(cell.longitude), 2)}°${cell.longitude >= 0 ? 'E' : 'W'}`],
        [t('Ground'), cell.land ? t('Land') : t('Sea')],
        [t('Height'), `${grouped(cell.elevation_m)} m`],
        [t('Temperature'), t('{mean} °C a year · {cold} to {warm} °C', {
          mean: grouped(cell.temperature_c, 1), cold: grouped(cell.coldest_c, 1), warm: grouped(cell.warmest_c, 1) })],
        [t('Rain'), `${grouped(cell.precipitation_mm)} mm`],
      ];
      if (cell.koppen) rows.push([t('Köppen'), `${cell.koppen.code} · ${cell.koppen.name}`]);
      if (cell.rock) rows.push([t('Rock'), cell.rock]);
      if (cell.bedrock) rows.push([t('Bedrock'), cell.bedrock]);
      const world = cell.world_cell || {};
      const worldRows = [
        [t('Height'), `${grouped(world.elevation_m)} m`],
        [t('Temperature'), `${grouped(world.temperature_c, 1)} °C`],
        [t('Rain'), `${grouped(world.precipitation_mm)} mm`],
      ];
      if (world.biome) worldRows.push([t('Biome'), world.biome]);
      const table = list => `<dl class="continent-reading">${list.map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`).join('')}</dl>`;
      host.innerHTML = `<p class="continent-reading-note">${escapeHtml(t('A {cell} km cell of the continent map', { cell: grouped(cell.cell_km, 1) }))}</p>
        ${table(rows)}
        <h4 class="continent-reading-head">${escapeHtml(t('The world cell it lies in (row {row}, column {col})', { row: world.row, col: world.col }))}</h4>
        ${table(worldRows)}`;
      host.dataset.continentCell = `${cell.row},${cell.col}`;
      if (inspector.classList.contains('hidden')) {
        inspector.classList.remove('hidden');
        inspectorOpened = true;
      }
    }

    // -- the layer browser -------------------------------------------------

    function markLibrary() {
      const library = el('generated-map-library');
      if (!library || !open) return;
      for (const control of library.querySelectorAll('[data-layer]')) {
        const target = continentViewFor(control.dataset.layer, open.info);
        // A seasonal catalogue view is current while a season is shown.
        const active = Boolean(target && target.view === open.view
          && Boolean(target.season) === Boolean(open.season));
        control.classList.toggle('continent-unavailable', !target);
        control.classList.toggle('continent-current', active);
        if (!target) {
          if (!control.dataset.continentTitle) control.dataset.continentTitle = control.getAttribute('title') || '';
          control.setAttribute('aria-disabled', 'true');
          control.setAttribute('title', t(UNAVAILABLE));
          if (!control.querySelector('.continent-unavailable-note')) {
            const span = doc.createElement('span');
            span.className = 'continent-unavailable-note';
            span.textContent = t(UNAVAILABLE);
            control.appendChild(span);
          }
        }
      }
      if (!libraryObserver && win.MutationObserver) {
        libraryObserver = new win.MutationObserver(() => {
          if (!open) return;
          libraryObserver.disconnect();
          markLibrary();
          libraryObserver.observe(library, { childList: true, subtree: true });
        });
      }
      libraryObserver?.observe(library, { childList: true, subtree: true });
    }

    function unmarkLibrary() {
      libraryObserver?.disconnect();
      const library = el('generated-map-library');
      if (!library) return;
      for (const control of library.querySelectorAll('.continent-unavailable, .continent-current')) {
        control.classList.remove('continent-unavailable', 'continent-current');
        if (control.dataset.continentTitle !== undefined) {
          if (control.dataset.continentTitle) control.setAttribute('title', control.dataset.continentTitle);
          else control.removeAttribute('title');
          delete control.dataset.continentTitle;
          control.removeAttribute('aria-disabled');
        }
        control.querySelector('.continent-unavailable-note')?.remove();
      }
    }

    function onLibraryClick(event) {
      if (!open) return;
      const control = event.target.closest?.('#generated-map-library [data-layer]');
      if (!control || control.closest('[data-map-key]')) return;
      event.preventDefault();
      event.stopPropagation();
      const target = continentViewFor(control.dataset.layer, open.info);
      if (!target) {
        note(t(UNAVAILABLE));
        return;
      }
      setView(target.view, target.season);
    }

    // -- input -------------------------------------------------------------

    function wireStage() {
      let drag = null;
      canvas.addEventListener('pointerdown', event => {
        if (event.button !== 0 || !open) return;
        drag = { x: event.clientX, y: event.clientY, cx: open.camera.cx, cy: open.camera.cy, moved: false };
        canvas.setPointerCapture?.(event.pointerId);
      });
      canvas.addEventListener('pointermove', event => {
        if (!drag || !open) return;
        const dx = event.clientX - drag.x;
        const dy = event.clientY - drag.y;
        if (Math.hypot(dx, dy) > 4) drag.moved = true;
        open.camera.cx = drag.cx - dx / open.camera.scale;
        open.camera.cy = drag.cy - dy / open.camera.scale;
        draw();
      });
      canvas.addEventListener('pointerup', event => {
        if (!drag) return;
        const moved = drag.moved;
        drag = null;
        if (!moved) {
          const rect = canvas.getBoundingClientRect();
          readAt(event.clientX - rect.left, event.clientY - rect.top);
        }
      });
      canvas.addEventListener('pointercancel', () => { drag = null; });
      canvas.addEventListener('wheel', event => {
        if (!open) return;
        event.preventDefault();
        const rect = canvas.getBoundingClientRect();
        zoomBy(Math.exp(-event.deltaY * 0.0022), event.clientX - rect.left, event.clientY - rect.top);
      }, { passive: false });
      canvas.addEventListener('keydown', event => {
        if (event.key === '+' || event.key === '=') zoomBy(1.5);
        else if (event.key === '-' || event.key === '_') zoomBy(1 / 1.5);
        else return;
        event.preventDefault();
      });
      stage.querySelector('#continent-scope-world').addEventListener('click', close);
      stage.querySelector('#continent-view-select').addEventListener('change', event => setView(event.target.value, null));
      stage.querySelector('#continent-season-select').addEventListener('change', event => {
        if (!open) return;
        open.season = event.target.value || null;
        markLibrary();
        draw();
      });
      stage.querySelector('.continent-overlays').addEventListener('change', event => {
        const key = event.target?.dataset?.overlay;
        if (!open || !key) return;
        open.overlays[key] = Boolean(event.target.checked);
        draw();
      });
      // The map swallows pointer events for panning; keep the stage's own.
      for (const type of ['pointerdown', 'mousedown', 'wheel', 'dblclick', 'click']) {
        stage.addEventListener(type, event => event.stopPropagation());
      }
      if (typeof win.ResizeObserver === 'function') new win.ResizeObserver(() => draw()).observe(stage);
    }

    /* The map's own zoom buttons zoom the continent while it is open. */
    function onZoomButton(event) {
      if (!open) return;
      const id = event.target.closest?.('button')?.id;
      const factor = { 'btn-zoom-in': 1.6, 'btn-zoom-out': 1 / 1.6 }[id];
      if (!factor && id !== 'btn-zoom-reset') return;
      event.preventDefault();
      event.stopImmediatePropagation();
      if (factor) zoomBy(factor); else { fit(); draw(); }
    }

    function onKey(event) {
      if (!open || event.key !== 'Escape' || event.defaultPrevented) return;
      if (doc.querySelector('dialog[open], .map-dock-menu[open]')) return;
      event.preventDefault();
      close();
    }

    function init() {
      if (initialized) return;
      const host = panel();
      const toggle = button();
      if (!host || !toggle) return;
      initialized = true;
      toggle.addEventListener('click', togglePanel);
      el('btn-close-continents')?.addEventListener('click', hidePanel);
      host.addEventListener('click', onPanelClick);
      ['pointerdown', 'mousedown', 'wheel', 'dblclick'].forEach(type => {
        host.addEventListener(type, event => event.stopPropagation());
      });
      doc.addEventListener('click', onZoomButton, true);
      doc.addEventListener('click', onLibraryClick, true);
      doc.addEventListener('keydown', onKey);
      // A continent's dossier, or any other door, opens its map.
      doc.addEventListener('click', event => {
        const door = event.target.closest?.('[data-open-continent-map]');
        if (!door) return;
        const number = Number(door.dataset.openContinentMap);
        if (Number.isFinite(number) && number > 0) openContinent(number);
      });
    }

    return Object.freeze({
      init, load, openContinent, close, setView, zoomBy, fit,
      isOpen: () => Boolean(open), current: () => (open ? { number: open.number, view: open.view, season: open.season } : null),
      showPanel, hidePanel,
    });
  }

  const api = { create, cardModel, continentViewFor, levelFor, tilesFor };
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
