/*
 * CartoVox map symbols.
 *
 * Mountains, forests, marshes, dunes, glaciers, reefs and the rest drawn
 * over the world map from a saved library of vector symbols
 * (world/map_symbols.py), where the world's own fields put them
 * (world/symbol_placement.py, GET /api/worlds/<id>/map-symbols). Nothing is
 * a picture: every symbol is an SVG path redrawn at the size it is seen, so
 * no zoom ever shows one pixelated (docs/continent-maps.md, decision 6).
 *
 * Detail comes in levels. The level follows the zoom; each level's tiles
 * hold that level's symbols and every coarser one's, and a coarser symbol
 * keeps its place at every finer level (rule 9), so zooming in only adds
 * smaller symbols between the ones already drawn.
 *
 * The layer is an overlay of its own over the map's stage; it never touches
 * the deep-zoom tiles (web/map-tiles.js). Like them it is laid out at the
 * size it is seen and scaled back down by the zoom, so the browser draws its
 * paths at screen resolution.
 */
(function attachAtlasMapSymbols(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapSymbols = api;
  if (root?.document && typeof module === 'undefined') api.start(root);
}(typeof globalThis !== 'undefined' ? globalThis : this, function mapSymbolsModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const SVG = 'http://www.w3.org/2000/svg';
  const STORAGE_PREFIX = 'cartovox.mapSymbols.';
  // How the symbols are drawn, per world: the look's own set, or line art.
  const DRAWING_PREFIX = 'cartovox.mapSymbolDrawing.';
  const DRAWINGS = Object.freeze(['', 'line_art']);
  // Or one of the author's own symbol packs (world/symbol_packs.py).
  const PACK_DRAWING = /^pack:pack_[0-9a-f]{16}$/;
  const drawable = value => DRAWINGS.includes(value) || PACK_DRAWING.test(String(value || ''));
  // A level is shown once its candidate cells are this many CSS pixels wide
  // (a level's symbols are about a cell across): at the whole world's fit a
  // few hundred small symbols, each zoom past twice adding a finer level.
  const MIN_CELL_PX = 10;
  // Laid out at the size it is seen, short of the browser's layout limit
  // (map-tiles.js fit).
  const LAYOUT_LIMIT = 16e6;
  const SETTLE_MS = 140;
  const TILE_CACHE = 600;
  const MAX_TILES = 64;
  const FETCHES = 4;

  /* The level whose cells are at least MIN_CELL_PX wide on a plate this
     many CSS pixels across. */
  function levelFor(plateWidth, capability) {
    const across = (capability.base_tiles?.[0] || 2) * (capability.lattice || 16) * MIN_CELL_PX;
    const level = Math.floor(Math.log2(Math.max(1, plateWidth) / across));
    return Math.max(0, Math.min(capability.max_level ?? 9, Number.isFinite(level) ? level : 0));
  }

  /* The size a symbol is drawn at, in CSS pixels on screen: its own size on
     the ground, but no larger than `cap` cells of the level shown, which
     is how far it keeps finer symbols away (symbol_placement.CAP), and no
     larger than its kind's own cap (map_symbols.DRAWN_CAP: ground cover is
     drawn smaller than relief). */
  function drawnPx(symbol, plateScreenWidth, level, capability, library = null) {
    const across = (capability.base_tiles?.[0] || 2) * (capability.lattice || 16) * 2 ** level;
    const cell = plateScreenWidth / across;
    const cap = capability.cap || 2;
    const own = Number(library?.drawn_cap?.[String(symbol.id || '').split('.')[0]]);
    return Math.min(Number(symbol.s) * plateScreenWidth, (own > 0 ? Math.min(cap, own) : cap) * cell);
  }

  function lodFor(px, library) {
    const from = library?.lod_from_px || [0, 18, 44];
    let lod = 0;
    for (let index = 1; index < from.length; index++) {
      if (px >= from[index]) lod = index;
    }
    return lod;
  }

  function safeId(id) {
    return `cvx-sym-${String(id).replace(/[^A-Za-z0-9_-]/g, '_')}`;
  }

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const storage = context.storage;
    const request = context.fetch;
    const geometry = context.mapGeometry || {};
    const currentGeoFrame = context.currentGeoFrame || (() => null);
    const currentMapView = context.currentMapView || (() => null);
    const setTimer = context.setTimeout || ((callback, delay) => setTimeout(callback, delay));
    const clearTimer = context.clearTimeout || (timer => clearTimeout(timer));
    const listeners = [];
    const tiles = new Map();
    let initialized = false;
    let enabled = false;
    // What a flat world says it does not have yet (web/shared-helpers.js
    // notOnFlatWorld): the toggle is off and says why, nothing is asked again.
    let unavailable = '';
    let explicit = false;
    let drawing = '';
    let capability = null;
    let library = null;
    let loading = null;
    let loadVersion = 0;
    let stale = false;
    let timer = null;
    let token = 0;
    let layer = null;
    let svg = null;
    let defs = null;
    let drawn = null;
    let built = new Set();
    let worldOf = null;
    let observer = null;

    const node = id => doc.getElementById?.(id) || null;

    function listen(target, type, handler, options) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, handler, options);
      listeners.push({ target, type, handler, options });
    }

    function storageKey(worldId = state.activeWorldId) {
      return `${STORAGE_PREFIX}${worldId || 'none'}`;
    }

    function restore() {
      let saved = null;
      try { saved = storage?.getItem?.(storageKey()); } catch (_) { saved = null; }
      explicit = saved === '1' || saved === '0';
      enabled = saved === '1';
      let chosen = '';
      try { chosen = storage?.getItem?.(`${DRAWING_PREFIX}${state.activeWorldId || 'none'}`) || ''; } catch (_) { chosen = ''; }
      drawing = drawable(chosen) ? chosen : '';
    }

    function save() {
      if (!state.activeWorldId) return;
      try { storage?.setItem?.(storageKey(), enabled ? '1' : '0'); } catch (_) { /* local only */ }
    }

    function endpoint(params) {
      return `/api/worlds/${encodeURIComponent(state.activeWorldId)}/map-symbols?${params}`;
    }

    function load(options = {}) {
      if (!state.activeWorldId || unavailable) return Promise.resolve(null);
      if (capability && capability.worldId === state.activeWorldId && !stale && !options.force) {
        return Promise.resolve(capability);
      }
      if (loading && !options.force) return loading;
      const worldId = state.activeWorldId;
      const version = ++loadVersion;
      loading = request(endpoint(drawing ? `kind=library&set=${encodeURIComponent(drawing)}` : 'kind=library')).then(async response => {
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || t('Could not read the map symbols'));
        if (version !== loadVersion || state.activeWorldId !== worldId) return null;
        unavailable = globalThis.AtlasHelpers?.notOnFlatWorld?.(body) || '';
        if (unavailable) {
          updateControl();
          return null;
        }
        const { library: drawings, ...rest } = body;
        if (capability?.revision !== rest.revision || capability?.set !== rest.set) tiles.clear();
        capability = { ...rest, worldId };
        library = drawings;
        stale = false;
        clearDefs();
        if (!explicit) enabled = Boolean(capability.shown_by_default);
        await listPacks();
        updateControl();
        return capability;
      }).catch(() => null).finally(() => { if (version === loadVersion) loading = null; });
      return loading;
    }

    /* The author's symbol packs, offered beside the look's own drawings and
       line art. Read once; a pack imported later is offered next session. */
    let packsListed = false;
    async function listPacks() {
      const select = node('map-symbols-drawing');
      if (packsListed || !select) return;
      packsListed = true;
      try {
        const response = await request('/api/symbol-packs');
        const body = await response.json();
        if (!response.ok) return;
        for (const pack of body.packs || []) {
          const option = doc.createElement('option');
          option.value = `pack:${pack.id}`;
          option.textContent = pack.name;
          option.dataset.i18nIgnore = '';
          select.appendChild(option);
        }
      } catch (_) { /* the built-in drawings stay */ }
    }

    function updateControl() {
      const input = node('map-symbols-toggle');
      if (input) {
        input.checked = enabled && !unavailable;
        input.disabled = !state.activeWorldId || Boolean(unavailable);
        input.title = unavailable;
      }
      const select = node('map-symbols-drawing');
      if (select) {
        select.value = drawing;
        select.disabled = !state.activeWorldId || Boolean(unavailable);
      }
    }

    /* The look's own drawings or line art: the library is asked again in
       the chosen family, and choosing a drawing shows the symbols. */
    function setDrawing(value) {
      drawing = drawable(value) ? value : '';
      if (state.activeWorldId) {
        try { storage?.setItem?.(`${DRAWING_PREFIX}${state.activeWorldId}`, drawing); } catch (_) { /* local only */ }
      }
      stale = true;
      if (drawing && !enabled) {
        setEnabled(true);
        return;
      }
      schedule();
    }

    function canShow() {
      const view = currentMapView();
      return Boolean(enabled && state.activeWorldId && view && view.layout === 'world-map'
        && !view.key_mode && view.inspectable !== false);
    }

    function hide() {
      token++;
      layer?.classList.add('hidden');
    }

    function clearDefs() {
      built = new Set();
      defs?.replaceChildren();
    }

    function ensureLayer() {
      if (layer?.isConnected) return;
      const container = node('map-container');
      if (!container) return;
      layer = doc.createElement('div');
      layer.className = 'map-symbol-layer hidden';
      layer.id = 'map-symbol-layer';
      layer.setAttribute('aria-hidden', 'true');
      svg = doc.createElementNS(SVG, 'svg');
      svg.setAttribute('preserveAspectRatio', 'none');
      defs = doc.createElementNS(SVG, 'defs');
      svg.appendChild(defs);
      svg.appendChild(doc.createElementNS(SVG, 'g'));
      layer.appendChild(svg);
      container.appendChild(layer);
      built = new Set();
    }

    /* One symbol at one level of detail, defined once and used everywhere. */
    function define(id, lod) {
      const key = `${safeId(id)}-${lod}`;
      if (built.has(key)) return key;
      const drawing = library?.symbols?.[id];
      if (!drawing) return null;
      const paint = library.paint || {};
      const group = doc.createElementNS(SVG, 'g');
      group.id = key;
      for (const part of drawing.layers) {
        if (part.lod > lod) continue;
        if (part.href) {
          // A picture from the author's symbol pack, its anchor (a sketched
          // stamp's baseline, a Wonderdraft offset) on its place, else its centre.
          const picture = doc.createElementNS(SVG, 'image');
          picture.setAttribute('href', part.href);
          picture.setAttribute('x', String(-part.w * (part.anchor_x ?? 0.5)));
          picture.setAttribute('y', String(-part.h * (part.anchor_y ?? 0.5)));
          picture.setAttribute('width', String(part.w));
          picture.setAttribute('height', String(part.h));
          group.appendChild(picture);
          continue;
        }
        const path = doc.createElementNS(SVG, 'path');
        path.setAttribute('d', part.d);
        const colour = paint[part.role] || '#555';
        if (part.stroke) {
          path.setAttribute('fill', 'none');
          path.setAttribute('stroke', colour);
          path.setAttribute('stroke-width', String(part.width));
          path.setAttribute('stroke-linecap', 'round');
          path.setAttribute('stroke-linejoin', 'round');
        } else {
          path.setAttribute('fill', colour);
        }
        if (part.opacity != null) path.setAttribute('opacity', String(part.opacity));
        group.appendChild(path);
      }
      defs.appendChild(group);
      built.add(key);
      return key;
    }

    /* Lays the layer over the plate at the size it is seen. Cheap: only the
       box changes, so a zoom is sharp at once and the symbols follow when
       the map comes to rest. */
    function fit() {
      const image = node('active-map-img');
      if (!layer || !svg || !image) return null;
      const plate = geometry.geoRectInLayout?.(image, currentGeoFrame());
      if (!plate || !(plate.width > 0) || !(plate.height > 0)) return null;
      const zoom = Math.max(0.1, state.mapZoom || 1);
      const scale = Math.max(1, Math.min(zoom, LAYOUT_LIMIT / Math.max(plate.width, plate.height, 1)));
      Object.assign(layer.style, { left: '0px', top: '0px', translate: `${plate.left}px ${plate.top}px`,
        width: `${plate.width}px`, height: `${plate.height}px` });
      Object.assign(svg.style, { width: `${plate.width * scale}px`, height: `${plate.height * scale}px`,
        transform: `scale(${1 / scale})`, transformOrigin: '0 0' });
      svg.setAttribute('viewBox', `0 0 ${plate.width.toFixed(3)} ${plate.height.toFixed(3)}`);
      layer.dataset.scale = String(scale);
      return plate;
    }

    /* The tiles of `level` under the viewport, from the viewport's own
       points read back to latitude and longitude. */
    function visible(level) {
      const image = node('active-map-img');
      const viewport = node('map-viewport');
      if (!image || !viewport) return [];
      const plate = geometry.geoRectForImage?.(image, currentGeoFrame());
      const box = viewport.getBoundingClientRect();
      if (!plate || !(plate.width > 0)) return [];
      const [baseX, baseY] = capability.base_tiles || [2, 1];
      const columns = baseX * 2 ** level, rows = baseY * 2 ** level;
      const found = new Set();
      const step = Math.max(24, Math.min(96, plate.width / columns / 3));
      // A margin round the viewport for the symbols standing just outside
      // it that lean in: a symbol is at most CAP cells across.
      const margin = 2 * (capability.cap || 2) * plate.width / (columns * (capability.lattice || 16));
      const left = box.left - margin, right = box.right + margin;
      const top = box.top - margin, bottom = box.bottom + margin;
      for (let y = top; y <= bottom + step / 2; y += step) {
        for (let x = left; x <= right + step / 2; x += step) {
          const point = geometry.pointToLatLon?.(plate, Math.min(x, right), Math.min(y, bottom),
            { slack: 0 });
          if (!point || !Number.isFinite(point.lat) || !Number.isFinite(point.lon)) continue;
          const tx = Math.floor(((point.lon + 180) / 360) * columns);
          const ty = Math.floor(((90 - point.lat) / 180) * rows);
          if (ty < 0 || ty >= rows) continue;
          found.add(`${((tx % columns) + columns) % columns},${ty}`);
        }
      }
      return Array.from(found, key => key.split(',').map(Number));
    }

    async function tile(level, x, y, signal) {
      const key = `${capability.revision}:${level}:${x}:${y}`;
      if (tiles.has(key)) {
        const held = tiles.get(key);
        tiles.delete(key);
        tiles.set(key, held);
        return held;
      }
      const response = await request(endpoint(
        `kind=tile&level=${level}&x=${x}&y=${y}&rev=${encodeURIComponent(capability.revision)}`), { signal });
      const body = await response.json();
      if (!response.ok) {
        throw Object.assign(new Error(body.error || t('Could not place the map symbols')),
          { status: response.status });
      }
      tiles.set(key, body.symbols || []);
      while (tiles.size > TILE_CACHE) tiles.delete(tiles.keys().next().value);
      return body.symbols || [];
    }

    function draw(symbols, level, plate) {
      const group = svg.lastChild;
      const image = node('active-map-img');
      const screen = geometry.geoRectForImage?.(image, currentGeoFrame());
      const zoom = Math.max(0.1, state.mapZoom || 1);
      const screenWidth = screen?.width || plate.width * zoom;
      const placed = [];
      for (const symbol of symbols) {
        const fraction = geometry.latLonToFraction?.(Number(symbol.lat), Number(symbol.lon));
        if (!fraction || !Number.isFinite(fraction.x) || !Number.isFinite(fraction.y)) continue;
        const px = drawnPx(symbol, screenWidth, level, capability, library);
        if (!(px > 1)) continue;
        placed.push({ symbol, x: fraction.x * plate.width, y: fraction.y * plate.height, px });
      }
      placed.sort((a, b) => a.y - b.y || a.x - b.x);
      const fragment = doc.createDocumentFragment();
      for (const { symbol, x, y, px } of placed) {
        const lod = lodFor(px, library);
        const key = define(symbol.id, lod);
        if (!key) continue;
        // Its size in the plate's own units: the layer is scaled by the zoom.
        const size = px * plate.width / screenWidth;
        const use = doc.createElementNS(SVG, 'use');
        use.setAttribute('href', `#${key}`);
        const turn = symbol.r ? ` rotate(${symbol.r})` : '';
        const flip = symbol.m ? -1 : 1;
        use.setAttribute('transform', `translate(${x.toFixed(2)} ${y.toFixed(2)})${turn} scale(${(size * flip).toFixed(3)} ${size.toFixed(3)})`);
        use.dataset.symbol = symbol.id;
        use.dataset.level = String(symbol.l);
        use.dataset.lat = String(symbol.lat);
        use.dataset.lon = String(symbol.lon);
        use.dataset.lod = String(lod);
        fragment.appendChild(use);
      }
      group.replaceChildren(fragment);
      layer.dataset.level = String(level);
      layer.dataset.count = String(placed.length);
      layer.dataset.zoom = String(state.mapZoom || 1);
      drawn = { level, count: placed.length, zoom: state.mapZoom || 1 };
    }

    async function render({ retried = false } = {}) {
      if (!canShow()) { hide(); return false; }
      await load();
      if (!capability || !library || !canShow()) { hide(); return false; }
      ensureLayer();
      const plate = fit();
      if (!plate) return 'unplaced';
      const image = node('active-map-img');
      const screen = geometry.geoRectForImage?.(image, currentGeoFrame());
      let level = levelFor(screen?.width || plate.width, capability);
      let wanted = visible(level);
      while (wanted.length > MAX_TILES && level > 0) wanted = visible(--level);
      const mine = ++token;
      const controller = context.AbortController ? new context.AbortController() : null;
      layer.dataset.pending = 'true';
      try {
        const results = new Array(wanted.length);
        let next = 0;
        async function worker() {
          while (next < wanted.length && mine === token) {
            const index = next++;
            const [x, y] = wanted[index];
            results[index] = await tile(level, x, y, controller?.signal);
          }
        }
        await Promise.all(Array.from({ length: Math.min(FETCHES, wanted.length) }, worker));
        if (mine !== token || !canShow()) return true;
        const current = fit();
        if (!current) return 'unplaced';
        draw(results.flat(), level, current);
        layer.classList.remove('hidden');
        delete layer.dataset.pending;
        return true;
      } catch (error) {
        if (mine !== token) return false;
        delete layer.dataset.pending;
        // A rebuilt world places its symbols again: ask for its library
        // and revision once more, then the tiles.
        if (error?.status === 409 && !retried) {
          stale = true;
          return render({ retried: true });
        }
        return false;
      }
    }

    function schedule() {
      if (timer) clearTimer(timer);
      timer = setTimer(() => { timer = null; render(); }, SETTLE_MS);
    }

    /* The map moved: the box follows now, the symbols when it rests. */
    function moved() {
      if (!canShow()) { hide(); return; }
      if (layer && !layer.classList.contains('hidden')) fit();
      schedule();
    }

    function sync() {
      // Another world opened (or none is): its own choice and symbols.
      if (worldOf !== (state.activeWorldId || null)) { reset(); return; }
      if (!canShow()) { hide(); return; }
      moved();
    }

    function setEnabled(value) {
      enabled = Boolean(value && state.activeWorldId);
      explicit = true;
      save();
      updateControl();
      if (enabled) render();
      else hide();
    }

    function reset() {
      worldOf = state.activeWorldId || null;
      loadVersion += 1;
      unavailable = '';
      capability = null;
      library = null;
      loading = null;
      tiles.clear();
      clearDefs();
      restore();
      hide();
      updateControl();
      if (state.activeWorldId) load().then(() => sync());
    }

    function init() {
      if (initialized) return controller;
      initialized = true;
      listen(node('map-symbols-toggle'), 'change', event => setEnabled(event.target.checked));
      listen(node('map-symbols-drawing'), 'change', event => setDrawing(event.target.value));
      // A new look may draw with another set: ask again when the map next draws.
      listen(node('map-style-select'), 'change', () => { stale = true; });
      listen(doc, 'cartovox:map-moved', moved);
      listen(doc, 'cartovox:map-turned', sync);
      listen(doc, 'cartovox:projection-changed', sync);
      // A new picture is a new view, world or layout: the symbols follow it.
      const image = node('active-map-img');
      listen(image, 'load', sync);
      const Observer = doc.defaultView?.MutationObserver;
      if (image && Observer) {
        observer = new Observer(sync);
        observer.observe(image, { attributes: true, attributeFilter: ['src'] });
      }
      reset();
      return controller;
    }

    function dispose() {
      for (const entry of listeners.splice(0).reverse()) {
        entry.target.removeEventListener?.(entry.type, entry.handler, entry.options);
      }
      if (timer) clearTimer(timer);
      observer?.disconnect();
      observer = null;
      token++;
      layer?.remove();
      layer = null; svg = null; defs = null;
      initialized = false;
    }

    const controller = {
      init, dispose, reset, sync, render, setEnabled, load,
      isEnabled: () => enabled,
      drawn: () => drawn,
    };
    return controller;
  }

  /* Started by its own loading. The World workspace loads this file
     (index.html, data-workspace-asset="world"), so nothing of it weighs on
     the Library's eager scripts (tests/test_startup_payload_policy.py); it
     reaches the app through the one published bridge. */
  function start(root) {
    const bridge = root?.AtlasEditorBridge;
    if (!bridge?.state || !root.document) return null;
    const state = bridge.state;
    const controller = create({
      document: root.document,
      state,
      storage: root.localStorage,
      fetch: (...args) => root.fetch(...args),
      mapGeometry: root.AtlasMapGeometry,
      currentGeoFrame: () => bridge.currentGeoFrame?.(),
      currentMapView: () => {
        const view = state.mapCatalog?.find(row => row.id === state.activeLayer) || null;
        return root.AtlasMapKeyView?.display?.(state, view) || view;
      },
      AbortController: root.AbortController,
      setTimeout: (callback, delay) => root.setTimeout(callback, delay),
      clearTimeout: timer => root.clearTimeout(timer),
    });
    return controller.init();
  }

  return { create, start, levelFor, drawnPx, lodFor, STORAGE_PREFIX, MIN_CELL_PX };
}));
