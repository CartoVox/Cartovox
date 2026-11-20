/* The World map's tiles (world/map_tiles.py, web/map-tiles.js) drawn into
   the smaller maps beside it: the journey map, the campaign's map and its
   template cards, the Compendium's home map and locators.

   Those maps were whole-world pictures magnified to fit their frame, soft
   and blotchy next to the World map. A layer here lays the same tiles the
   World map asks for over the frame's picture, chosen for the frame's size
   in device pixels and only where it is on screen, with the coasts and
   rivers inked as vectors. The picture under it stays, so the frame is
   never empty while tiles load and a tile that fails leaves it showing.

   A layer fills its map's plate (the whole sheet, in the sheet's own
   projection), so a mark placed on the plate in percent (a route, a pin, a
   locator dot) sits on the same ground in the tiles. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTilePicture = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function tilePictureModule() {
  'use strict';
  const SVG = 'http://www.w3.org/2000/svg';
  const TILE_PX = 512;
  // The tile query keys a view's own address carries over: its classes,
  // overlays and painted measure (as web/map-tiles.js copies them).
  const CARRIED = ['include', 'rivers', 'lakes', 'graticule', 'variant', 'palette'];
  // Geography (coast and river vectors) by tile address, shared by every
  // layer: the template cards and a locator often ask for the same tiles.
  const GEOGRAPHY_KEPT = 160;
  const geography = new Map();
  // Laid out at its size on screen at most this large (map-tiles.js fit).
  const LAYOUT_LIMIT = 16e6;
  // The narrowest whole-sheet plate, in CSS pixels, drawn with its ink.
  const INKED_PLATE_PX = 480;
  const layers = typeof WeakMap === 'function' ? new WeakMap() : new Map();

  /* The level whose whole sheet is at least `plateWidth` device pixels
     wide (a level's sheet is 1024 x 2^level pixels across), as the World
     map chooses (map-tiles.js visibleTiles). */
  function levelFor(plateWidth, plateHeight, dpr = 1, maxLevel = 6) {
    const wanted = Math.max(Number(plateWidth) || 0, (Number(plateHeight) || 0) * 2) * Math.max(1, Number(dpr) || 1);
    if (!(wanted > 0)) return 0;
    return Math.max(0, Math.min(Number(maxLevel) || 0, Math.ceil(Math.log2(wanted / 1024))));
  }

  /* The tiles of a whole-sheet plate that the viewport shows, each placed
     in percent of the plate. `plate` and `viewport` are boxes in one
     space (client pixels); the plate's own size picks the level. */
  function plateTiles({ plate, viewport = plate, dpr = 1, maxLevel = 6 }) {
    if (!plate || !(plate.width > 0 && plate.height > 0) || !viewport) return null;
    const level = levelFor(plate.width, plate.height, dpr, maxLevel);
    const columns = 2 ** (level + 1), rows = 2 ** level;
    const left = Math.max(0, (viewport.left - plate.left) / plate.width);
    const right = Math.min(1, (viewport.left + viewport.width - plate.left) / plate.width);
    const top = Math.max(0, (viewport.top - plate.top) / plate.height);
    const bottom = Math.min(1, (viewport.top + viewport.height - plate.top) / plate.height);
    if (right <= left || bottom <= top) return null;
    const tiles = [];
    for (let y = Math.floor(top * rows); y < Math.min(rows, Math.ceil(bottom * rows)); y++) {
      for (let x = Math.floor(left * columns); x < Math.min(columns, Math.ceil(right * columns)); x++) {
        tiles.push({ level, x, y, left: x / columns * 100, top: y / rows * 100,
          width: 100 / columns, height: 100 / rows });
      }
    }
    return { level, tiles };
  }

  /* A catalogue view's tiles, or null when the view is not drawn as tiles
     (web/map-catalog.js, world/map_catalog.py resolution.tiles). */
  function capability(view) {
    const tiles = view?.resolution?.tiles;
    return tiles?.endpoint ? tiles : null;
  }

  /* The open world's catalogue view `id` when it is drawn as tiles; null
     otherwise, or while the catalogue still describes another world. */
  function catalogueView(state, id, worldId = state?.activeWorldId) {
    if (!worldId) return null;
    const view = (state?.mapCatalog || []).find(row => row.id === id);
    const tiles = capability(view);
    return tiles && String(tiles.endpoint).startsWith(`/api/worlds/${encodeURIComponent(worldId)}/`) ? view : null;
  }

  /* The query every tile of a view shares: the view's own carried keys,
     its revision and the projection the plate is drawn in. */
  function baseQuery(view, projection) {
    const tiles = capability(view);
    if (!tiles) return null;
    const query = new URLSearchParams();
    try {
      const own = new URL(String(view.url || ''), 'http://atlas.local').searchParams;
      for (const key of CARRIED) if (own.has(key)) query.set(key, own.get(key));
    } catch (_error) { /* a view without an address keeps the defaults */ }
    query.set('view', view.id);
    query.set('rev', tiles.revision || '');
    query.set('projection', projection || 'equirectangular');
    return query;
  }

  function tileUrl(view, projection, tile) {
    const query = baseQuery(view, projection);
    if (!query) return '';
    query.set('level', tile.level);
    query.set('x', tile.x);
    query.set('y', tile.y);
    return `${capability(view).endpoint}?${query}`;
  }

  async function readGeography(fetcher, url, signal) {
    if (geography.has(url)) {
      const kept = geography.get(url);
      geography.delete(url);
      geography.set(url, kept);
      return kept;
    }
    const response = await fetcher(`${url}&kind=geography`, { signal });
    // Never shown: a failed tile leaves the picture under it.
    if (!response.ok) throw new Error(String(response.status));
    const body = await response.json();
    geography.set(url, body);
    while (geography.size > GEOGRAPHY_KEPT) geography.delete(geography.keys().next().value);
    return body;
  }

  /* One tile: its picture and its ink in one SVG, so the two share one
     transform and the coast never slides off its land (map-tiles.js). */
  function tileNode(doc, tile, url, shape, inked) {
    const div = doc.createElement('div');
    div.className = 'tile-picture-tile';
    Object.assign(div.style, { left: `${tile.left}%`, top: `${tile.top}%`,
      width: `${tile.width}%`, height: `${tile.height}%` });
    const svg = doc.createElementNS(SVG, 'svg');
    svg.setAttribute('viewBox', `0 0 ${TILE_PX} ${TILE_PX}`);
    svg.setAttribute('preserveAspectRatio', 'none');
    // The picture runs under its neighbours by the tiles' bleed, so no
    // hairline of sea shows between two of them.
    const bleed = Math.max(0, Number(shape?.bleed) || 0);
    const image = doc.createElementNS(SVG, 'image');
    image.setAttribute('href', url);
    image.setAttribute('x', String(-bleed));
    image.setAttribute('y', String(-bleed));
    image.setAttribute('width', String(TILE_PX + 2 * bleed));
    image.setAttribute('height', String(TILE_PX + 2 * bleed));
    image.setAttribute('preserveAspectRatio', 'none');
    svg.appendChild(image);
    const paths = inked ? (shape?.paths || []) : [];
    if (paths.length) {
      const ink = doc.createElementNS(SVG, 'svg');
      for (const [name, value] of [['x', '0'], ['y', '0'], ['width', String(TILE_PX)],
        ['height', String(TILE_PX)], ['viewBox', `0 0 ${TILE_PX} ${TILE_PX}`], ['overflow', 'hidden']]) {
        ink.setAttribute(name, value);
      }
      // The polygon is tile-local. The default SVG reference box follows
      // the paths, which can extend far past this tile or leave parts empty.
      if (shape.limb_clip) ink.style.clipPath = `${shape.limb_clip} view-box`;
      const rivers = paths.filter(path => path.kind === 'rivers');
      const others = paths.filter(path => path.kind !== 'rivers');
      // Every river's casing before any river's core, so a confluence is
      // not cut by its tributary's casing.
      const strokes = [...others.map(path => [path, false]), ...rivers.map(path => [path, true]),
        ...rivers.map(path => [path, false])];
      for (const [path, casing] of strokes) {
        const element = doc.createElementNS(SVG, 'path');
        element.setAttribute('d', path.d);
        element.setAttribute('fill', 'none');
        element.setAttribute('stroke', casing ? '#244354' : path.colour);
        element.setAttribute('stroke-opacity', casing ? '0.65'
          : String(Number.isFinite(path.opacity) ? path.opacity : 1));
        // The layer is laid out at its size on screen (fit), so a
        // non-scaling stroke is this many screen pixels wide.
        const width = Math.min(4, Math.max(0.35, Number(path.width) || 0.7) + (casing ? 0.65 : 0));
        element.setAttribute('stroke-width', String(width));
        element.setAttribute('stroke-linecap', 'round');
        element.setAttribute('stroke-linejoin', 'round');
        element.setAttribute('vector-effect', 'non-scaling-stroke');
        ink.appendChild(element);
      }
      svg.appendChild(ink);
    }
    div.append(svg);
    return div;
  }

  /* The group of tiles laid out at the size it is seen and scaled back by
     the zoom of the stage it sits in, so the browser rounds each tile's box
     to screen pixels, not to the stage's (map-tiles.js fit). */
  function fit(group, layer, zoom) {
    const width = layer.offsetWidth || 0, height = layer.offsetHeight || 0;
    const scale = Math.max(1, Math.min(Number(zoom) || 1, LAYOUT_LIMIT / Math.max(width, height, 1)));
    // Unzoomed, the group is the layer's own size whatever it becomes (a
    // card drawn while its tab is hidden has no size yet).
    if (scale === 1 || !width) {
      Object.assign(group.style, { width: '100%', height: '100%', transform: '' });
      return;
    }
    Object.assign(group.style, { width: `${width * scale}px`, height: `${height * scale}px`,
      transform: `scale(${1 / scale})` });
  }

  /* Draws `tiles` (each placed in percent of the layer) into the layer.
     The tiles on screen stay until every new one has loaded, so a pan or
     zoom never flashes the picture under them. Resolves true once drawn,
     false when replaced or failed (the layer keeps what it had). */
  async function paint(layer, tiles, options = {}) {
    if (!layer) return false;
    const doc = layer.ownerDocument || options.document;
    const fetcher = options.fetch || globalThis.fetch?.bind(globalThis);
    const view = options.view;
    const urls = (tiles || []).map(tile => tileUrl(view, options.projection, tile));
    if (!doc || !fetcher || !urls.length || urls.some(url => !url)) {
      clear(layer);
      return false;
    }
    const inked = options.ink !== false && capability(view)?.vector_geography !== false;
    const zoom = Number(options.zoom) || 1;
    const key = JSON.stringify([urls, tiles.map(tile => [tile.left, tile.top]), inked]);
    const own = layers.get(layer) || {};
    if (own.key === key) {
      if (own.group) fit(own.group, layer, zoom);
      return own.pending || true;
    }
    own.abort?.abort?.();
    const abort = typeof AbortController === 'function' ? new AbortController() : null;
    const signal = abort?.signal;
    const job = (async () => {
      const nodes = await Promise.all(tiles.map(async (tile, index) => {
        const url = urls[index];
        const [shape] = await Promise.all([
          inked ? readGeography(fetcher, url, signal).catch(() => null) : null,
          decoded(doc, url),
        ]);
        return tileNode(doc, tile, url, shape, inked);
      }));
      if (layers.get(layer)?.key !== key || signal?.aborted) return false;
      const group = doc.createElement('div');
      group.className = 'tile-picture-group';
      group.append(...nodes);
      fit(group, layer, zoom);
      layer.replaceChildren(group);
      layer.dataset.tileLevel = String(tiles[0].level);
      layers.set(layer, { key, group });
      return true;
    })().catch(() => {
      // Failed: what was on screen stays, and the next paint asks again.
      if (layers.get(layer)?.key === key) layers.set(layer, { group: own.group });
      return false;
    });
    layers.set(layer, { key, abort, group: own.group, pending: job });
    return job;
  }

  /* A tile's picture decoded before it is shown, so none appears half
     drawn. The browser keeps it: the tiles are immutable at a revision. */
  function decoded(doc, url) {
    const ImageConstructor = doc.defaultView?.Image || globalThis.Image;
    if (!ImageConstructor) return Promise.resolve();
    const image = new ImageConstructor();
    image.decoding = 'async';
    image.src = url;
    if (image.decode) return image.decode();
    return new Promise((resolve, reject) => {
      image.onload = resolve;
      image.onerror = reject;
    });
  }

  function clear(layer) {
    if (!layer) return;
    layers.get(layer)?.abort?.abort?.();
    layers.delete(layer);
    layer.replaceChildren?.();
    if (layer.dataset) delete layer.dataset.tileLevel;
  }

  /* Paints a whole-sheet layer from where it is on screen: the plate is
     the layer's own box unless the caller knows better (a stage mid-way
     through a zoom's transition), and only the part in the viewport is
     asked for. */
  function paintPlate(layer, options = {}) {
    if (!layer || !capability(options.view)) { clear(layer); return Promise.resolve(false); }
    const plate = options.plate || layer.getBoundingClientRect?.();
    const win = layer.ownerDocument?.defaultView || globalThis;
    const batch = plateTiles({ plate, viewport: options.viewport || plate,
      dpr: options.dpr ?? win.devicePixelRatio ?? 1, maxLevel: capability(options.view).max_level ?? 6 });
    if (!batch) return Promise.resolve(false);
    // A whole world smaller than this on screen (a dossier's locator) is
    // drawn without the coast and river ink: at that size the lines, kept
    // at their World-map width, outweigh the land they outline.
    const ink = options.ink ?? plate.width >= INKED_PLATE_PX;
    return paint(layer, batch.tiles, { ...options, ink });
  }

  /* Paints a whole-sheet layer now and again whenever its size changes:
     a frame drawn while hidden has no size yet, and a fullscreen map or a
     narrowed column wants another level. `options` is asked each time;
     null clears the layer. */
  const watched = typeof WeakMap === 'function' ? new WeakMap() : new Map();
  function watch(layer, options) {
    if (!layer) return;
    const win = layer.ownerDocument?.defaultView || globalThis;
    const run = () => {
      const now = options();
      if (now) paintPlate(layer, now);
      else clear(layer);
    };
    let entry = watched.get(layer);
    if (!entry && win.ResizeObserver) {
      entry = { options, timer: 0 };
      entry.observer = new win.ResizeObserver(() => {
        win.clearTimeout(entry.timer);
        entry.timer = win.setTimeout(() => entry.run(), 120);
      });
      entry.observer.observe(layer);
      watched.set(layer, entry);
    }
    if (entry) entry.run = run;
    run();
  }

  return { levelFor, plateTiles, capability, catalogueView, tileUrl, paint, paintPlate, watch, clear, TILE_PX };
}));
