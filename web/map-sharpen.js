/* Sharpen as I zoom (View menu). Zoomed into the World map past the point
   where its saved cells show as blocks, the ground on screen is laid over
   with finer ground: a generated continent or region map's own where one
   holds the view, anywhere else the view re-simulated as the HD region
   re-simulates it (GET …/downscale/sharpen, world/sharpen_window.py). No
   rectangle to draw, and nothing is saved with the world. The physical
   relief, the biomes, the temperature and the rainfall maps are sharpened,
   and the land views read off the same finer ground (world/sharpen_views.py:
   soils, vegetation, natural colour, Köppen climates, aridity, snow,
   roughness and growing seasons), each plate drawn as its map is.

   On a curved World map (Equal Earth, the two disks, a butterfly, a turned
   sheet...) the plate is warped as the map's own sheet is, by the server
   (world/sharpen_projection.py): the window lies on the sheet in one piece,
   or one piece each side of a cut, each an <svg> laid on the sheet where
   the projection puts it.

   The coarse map shows at once and the finer plate replaces it when it is
   ready. A window is asked for once the map comes to rest, one at a time,
   and one no longer wanted is cancelled. Windows are whole steps of a
   lattice a little larger than the view, so a pan within one asks for
   nothing and a pan back finds it kept; plates are kept by their decoded
   bytes. The plate is ground: it lies under the markers, labels, grid and
   edit handles drawn on the map, and its coast and rivers are lines drawn
   at the screen's own pixels. */
(function attach(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapSharpen = api;
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const start = () => {
      if (api.instance || !root.AtlasMapExtras?.instance?.sharpenHost) return;
      api.instance = api.create(document, window, root.AtlasMapExtras.instance.sharpenHost());
      api.instance.init();
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const SVG = 'http://www.w3.org/2000/svg';
  const STORE_KEY = 'cartovox.mapSharpen';
  // web/map-extras.js REAL_DETAIL_CELL_PX: a cell this many screen pixels
  // wide reads as a block.
  const CELL_PX = 5;
  // world/downscale.py MAX_SPAN_DEG and MIN_SPAN_DEG.
  const MAX_SPAN_DEG = 90;
  const MIN_SPAN_DEG = 2;
  const SCALES = [2, 4, 8];
  // world/downscale.py MAX_DRAWN_WIDTH and MARGIN_CELLS.
  const MAX_PIXELS = 4096;
  // studio_routes/world_map_reads.py: the widest sheet a curved window is
  // warped for. A piece is at most 4,096 pixels whatever the sheet, so a
  // deeper zoom gains nothing past it; asked for wider, the route refused
  // and the town-plan zoom on Equal Earth logged a 400.
  const MAX_SHEET = 1 << 20;
  const MARGIN_CELLS = 6;
  // The map is at rest once it has not moved for this long.
  const SETTLE_MS = 350;
  // Decoded plates kept: a few screenfuls at Retina sizes.
  const CACHE_BYTES = 64 * 1024 * 1024;
  // The spans a window is sized from, in degrees: a few to a zoom step, so
  // a small zoom keeps the window and the widest still fits MAX_SPAN_DEG
  // with its lattice's part.
  const SIZES = [2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 80];
  // The World map's views a plate is drawn for: its ground, biomes,
  // temperature and rainfall (world/downscale.py MAP_STYLES), and the land
  // views read off the window's finer ground (world/sharpen_views.py
  // VIEWS). The others, the planet's currents, winds, storms and ice among
  // them, keep the world's own cells.
  const VIEWS = ['relief', 'biomes', 'temperature', 'precipitation',
    'soils', 'soil_properties', 'vegetation_types', 'natural_colour', 'koppen',
    'aridity', 'snow_depth', 'snow_season', 'rugosity', 'agricultural_calendar',
    // The Settlement sheet: its suitability a plate, its towns, roads and
    // sea lanes lines over it (world/sharpen_views.py SETTLEMENT).
    'civilization'];
  // The views that follow the World map's Rivers switch, as their tiles do.
  const SWITCHED_RIVERS = ['relief', 'biomes'];
  // The choices a plate follows, read off its map's picture URL: the
  // classes shown, the property, season and gradient, rivers and lakes.
  const CHOICES = ['include', 'lakes', 'rivers', 'variant', 'season', 'palette'];
  // The views drawn from the map's own picture with none of those choices.
  const PLAIN = ['relief', 'temperature', 'precipitation', 'civilization'];
  // A town's mark on the Settlement plate, in screen pixels across, its
  // fill and its name's size (world/render.py render_civilization).
  const PLACE_MARKS = {
    capital: { size: 9, fill: '#ffd447', text: 11, weight: 700 },
    centre: { size: 6.5, fill: '#ffffff', text: 10, weight: 600 },
    town: { size: 4.5, fill: '#f6efe0', text: 9, weight: 400 },
  };
  // Points across the view, each way, read back to degrees on a curved map.
  const PROBES = 9;

  /* One side of the window around a view's [low, high] in degrees: the
     first size at least the view's span, laid on a lattice of a part of it
     and a part wider, so any view of that span lies inside one window and a
     pan of less than the part keeps it. A quarter, or an eighth where a
     quarter would pass `limit`: every degree more is ground re-simulated. */
  function axisWindow(low, high, limit = MAX_SPAN_DEG) {
    const size = SIZES.find(value => value >= Math.max(high - low, MIN_SPAN_DEG));
    if (!size) return null;
    for (const parts of [4, 8]) {
      const width = size * (1 + 1 / parts);
      if (width > limit) continue;
      const step = size / parts;
      const start = Math.floor(low / step) * step;
      return { low: start, high: start + width };
    }
    return null;
  }

  /* The window refined around `seen` ({north, south, west, east}), or null
     when the view is wider than one window may be. */
  function windowFor(seen) {
    if (!seen) return null;
    const lon = axisWindow(seen.west, seen.east);
    const lat = axisWindow(seen.south, seen.north);
    if (!lon || !lat) return null;
    return { north: Math.min(90, lat.high), south: Math.max(-90, lat.low), west: lon.low, east: lon.high };
  }

  /* The refinement a view wants: 2x once a cell is five pixels, 4x at ten,
     8x at twenty (web/map-extras.js wantedScale). */
  function wantedScale(cellPixels) {
    return cellPixels >= 20 ? 8 : cellPixels >= 10 ? 4 : 2;
  }

  /* The window's width on the screen in its own pixels, to the nearest
     power of two: rounded up, as the HD region rounds it, a window a little
     wider than 2,048 pixels was drawn at 4,096 and held four times the
     memory for detail the screen could not show. */
  function platePixels(bounds, plateWidth, dpr = 1) {
    const wanted = (bounds.east - bounds.west) / 360 * plateWidth * Math.max(1, dpr);
    if (!(wanted > 0)) return 0;
    return Math.min(MAX_PIXELS, 2 ** Math.round(Math.log2(Math.max(64, wanted))));
  }

  /* Where a window's raster lies (world/downscale.py ``extent``): the
     window grown to whole saved cells of a `size` grid, its margin kept
     inside the poles. For a plate drawn before its lines say so. */
  function cellExtent(bounds, size) {
    if (!(size?.width > 0 && size?.height > 0)) return bounds;
    const latStep = 180 / size.height, lonStep = 360 / size.width;
    const row0 = Math.max(0, Math.floor((90 - bounds.north) / latStep) - MARGIN_CELLS);
    const row1 = Math.min(size.height, Math.ceil((90 - bounds.south) / latStep) + MARGIN_CELLS);
    const col0 = Math.floor((bounds.west + 180) / lonStep) - MARGIN_CELLS;
    const col1 = Math.ceil((bounds.east + 180) / lonStep) + MARGIN_CELLS;
    return { north: 90 - (row0 + MARGIN_CELLS) * latStep, south: 90 - (row1 - MARGIN_CELLS) * latStep,
      west: (col0 + MARGIN_CELLS) * lonStep - 180, east: (col1 - MARGIN_CELLS) * lonStep - 180 };
  }

  function contains(outer, inner) {
    return Boolean(outer && inner && inner.north <= outer.north && inner.south >= outer.south
      && inner.west >= outer.west && inner.east <= outer.east);
  }

  function create(doc, win, host) {
    const cache = new Map();
    let cacheBytes = 0;
    let enabled = true;
    let layer = null;
    let front = null;
    let timer = null;
    let pending = null;
    let active = false;
    let checkbox = null;
    let shownWorld = null;
    // What the map shows and why, for the honesty line, the real-detail
    // card and the browser journeys.
    const status = { state: 'off', reason: '', key: '', source: '', scale: 0 };
    // `firstMs` and `detailMs`: from the map coming to rest to the first
    // plate and to the one the view wants, for the last window asked for.
    const stats = { requests: 0, plates: 0, reused: 0, cancelled: 0, failed: 0, firstMs: 0, detailMs: 0 };
    const now = () => win.performance?.now?.() ?? Date.now();

    function readEnabled() {
      try { return win.localStorage.getItem(STORE_KEY) !== 'off'; } catch (_error) { return true; }
    }

    function setEnabled(on) {
      enabled = Boolean(on);
      try { win.localStorage.setItem(STORE_KEY, enabled ? 'on' : 'off'); } catch (_error) {
        // Private browsing can refuse it; the choice holds for this visit.
      }
      if (checkbox && checkbox.checked !== enabled) checkbox.checked = enabled;
      sync();
    }

    function ensureLayer() {
      if (layer?.isConnected) return layer;
      const stage = host.stage();
      if (!stage) return null;
      layer = doc.createElement('div');
      layer.className = 'map-sharpen-layer';
      layer.setAttribute('aria-hidden', 'true');
      // First after the picture, so every overlay drawn on the map (town
      // plans, markers, the grid, sculpt handles) stays over it.
      const picture = host.image();
      if (picture?.parentNode === stage) picture.after(layer); else stage.prepend(layer);
      return layer;
    }

    function dropEntry(key) {
      const entry = cache.get(key);
      if (!entry) return;
      if (entry.url) win.URL.revokeObjectURL(entry.url);
      for (const piece of entry.pieces || []) win.URL.revokeObjectURL(piece.url);
      cacheBytes -= entry.bytes;
      cache.delete(key);
    }

    function trim() {
      for (const key of [...cache.keys()]) {
        if (cacheBytes <= CACHE_BYTES) break;
        if (front && front.key === key) continue;
        dropEntry(key);
      }
    }

    function clearCache() {
      for (const key of [...cache.keys()]) dropEntry(key);
    }

    function hide(state, reason = '') {
      if (front) {
        front.node.remove();
        front = null;
      }
      setStatus(state, reason);
    }

    /* `state` is sharp (the plate the view wants is shown), loading (it is
       asked for; a coarser plate may show meanwhile), unavailable (with the
       reason) or off. */
    function setStatus(state, reason = '') {
      const entry = front?.entry || null;
      const changed = status.state !== state || status.reason !== reason || status.key !== (entry?.key || '');
      Object.assign(status, { state, reason, key: entry?.key || '', source: entry?.source || '', scale: entry?.scale || 0 });
      // What is on screen, for the honesty line.
      host.appState().mapSharpened = entry
        ? { source: entry.source, scale: entry.scale, name: entry.name || '' } : null;
      // A finer plate asked for: the line says it is coming, since the
      // first one can take several seconds to re-simulate.
      host.appState().mapSharpening = state === 'loading';
      if (layer) layer.dataset.state = state;
      if (changed) {
        win.updateMapResolutionBadge?.();
        host.syncRealDetail?.();
      }
    }

    /* The view's ground in the map's own terms: its cells' size on screen
       and the window and refinement it wants, or why there is none. */
    function plan() {
      const app = host.appState();
      if (!enabled) return { reason: 'off' };
      if (!host.worldId()) return { reason: 'no-world' };
      const view = (app.mapCatalog || []).find(row => row.id === app.activeLayer);
      if (!VIEWS.includes(view?.id)) return { reason: 'view' };
      // A framed sheet (the Settlement view) draws the world flat inside
      // its frame whatever the map's projection: its window lies on that.
      const frame = view.geo_frame || null;
      const lens = frame ? false : curvedLens();
      if (lens === null) return { reason: 'projection' };
      const seen = lens ? curvedSeen() : frame ? framedSeen(frame) : host.visibleBounds();
      if (!seen) return { reason: 'coarse' };
      const cellPixels = lens ? curvedCellPixels(seen) : viewCellPixels(view, frame);
      if (!(cellPixels >= CELL_PX)) return { reason: 'coarse' };
      if (host.hdBusy()) return { reason: 'hd' };
      const bounds = windowFor(seen);
      const scale = bounds && [...SCALES].reverse()
        .find(value => value <= wantedScale(cellPixels) && host.fits(bounds, value));
      if (!scale) return { reason: 'wide' };
      const plate = framed(host.plateRectOnScreen(), frame);
      const dpr = win.devicePixelRatio || 1;
      // On a curved map the window's width on screen is its cells' there.
      const columns = Number(host.simulationSize()?.width) || 0;
      const pixels = lens && columns
        ? platePixels(bounds, cellPixels * columns, dpr)
        : platePixels(bounds, plate?.width || 0, dpr);
      if (!pixels) return { reason: 'coarse' };
      const want = { bounds, seen, scale, pixels, world: host.worldId(), view: view.id,
        choices: viewChoices(view), revision: revisionOf(view), frame,
        lens: lens ? { ...lens, sheet: sheetPixels(plate, dpr) } : null };
      return { ...want, key: keyOf(want) };
    }

    /* The part of a rectangle a framed sheet draws the world in (its
       ``geo_frame``, fractions of the picture), or the rectangle. */
    function framed(rect, frame) {
      if (!rect || !frame) return rect;
      return { left: rect.left + rect.width * frame.x0, top: rect.top + rect.height * frame.y0,
        width: rect.width * (frame.x1 - frame.x0), height: rect.height * (frame.y1 - frame.y0) };
    }

    /* The view on a framed sheet, in degrees, or null when most of the
       world is on screen. */
    function framedSeen(frame) {
      const plate = framed(host.plateRectOnScreen(), frame);
      const box = host.viewportRect?.();
      if (!plate || !box || !(plate.width > 0)) return null;
      const left = Math.max(box.left, plate.left), right = Math.min(box.right, plate.left + plate.width);
      const top = Math.max(box.top, plate.top), bottom = Math.min(box.bottom, plate.top + plate.height);
      if (right - left < 4 || bottom - top < 4) return null;
      if ((right - left) / plate.width > 0.5 && (bottom - top) / plate.height > 0.5) return null;
      return { west: -180 + (left - plate.left) / plate.width * 360,
        east: -180 + (right - plate.left) / plate.width * 360,
        north: 90 - (top - plate.top) / plate.height * 180,
        south: 90 - (bottom - plate.top) / plate.height * 180 };
    }

    /* What the view was drawn from: its tiles' revision, or for a saved
       sheet the world's, so a rebuild in place asks for its windows again. */
    function revisionOf(view) {
      if (view.resolution?.tiles?.revision) return view.resolution.tiles.revision;
      try {
        return new win.URL(view.url || '', 'http://atlas.local').searchParams.get('world_revision') || '';
      } catch (_error) {
        return '';
      }
    }

    /* The World map's lens: false on the Stretched map unturned (the plate
       lies on it as drawn), else its projection and the meridian the sheet
       is opened at; null where the map's projection cannot be read back. */
    function curvedLens() {
      if (host.flatMap()) return false;
      const projection = win.AtlasMapProjection;
      if (!projection?.activeFromFraction || !projection.activeToFraction) return null;
      return { id: projection.activeId(), centre: Number(projection.centreLongitude?.()) || 0 };
    }

    /* The sheet's width on screen in its own pixels, to a power of two:
       the server draws each piece at its share of it. */
    function sheetPixels(plate, dpr) {
      const wanted = (plate?.width || 0) * Math.max(1, dpr);
      return Math.min(MAX_SHEET, 2 ** Math.round(Math.log2(Math.max(256, wanted))));
    }

    /* The view on a curved map, in degrees: points across the viewport read
       back through the projection, each longitude taken the short way from
       the middle's. Null when most of the sheet is on screen. */
    function curvedSeen() {
      const plate = host.plateRectOnScreen();
      const box = host.viewportRect?.();
      const projection = win.AtlasMapProjection;
      if (!plate || !box || !(plate.width > 0)) return null;
      const left = Math.max(box.left, plate.left), right = Math.min(box.right, plate.left + plate.width);
      const top = Math.max(box.top, plate.top), bottom = Math.min(box.bottom, plate.top + plate.height);
      if (right - left < 4 || bottom - top < 4) return null;
      if ((right - left) / plate.width > 0.5 && (bottom - top) / plate.height > 0.5) return null;
      const read = (x, y) => projection.activeFromFraction((x - plate.left) / plate.width,
        (y - plate.top) / plate.height);
      const middle = read((left + right) / 2, (top + bottom) / 2);
      if (!middle) return null;
      const seen = { north: -90, south: 90, west: Infinity, east: -Infinity };
      for (let i = 0; i < PROBES; i += 1) {
        for (let j = 0; j < PROBES; j += 1) {
          const point = read(left + (right - left) * i / (PROBES - 1),
            top + (bottom - top) * j / (PROBES - 1));
          if (!point) continue;
          const lon = middle.lon + ((point.lon - middle.lon + 540) % 360) - 180;
          seen.north = Math.max(seen.north, point.lat);
          seen.south = Math.min(seen.south, point.lat);
          seen.west = Math.min(seen.west, lon);
          seen.east = Math.max(seen.east, lon);
        }
      }
      return seen.east > seen.west && seen.north > seen.south ? seen : null;
    }

    /* A saved cell's size on a curved map at the middle of the view: the
       square root of the area its sides span on screen. */
    function curvedCellPixels(seen) {
      const size = host.simulationSize();
      const plate = host.plateRectOnScreen();
      const projection = win.AtlasMapProjection;
      if (!size || !plate) return 0;
      const lat = Math.max(-89, Math.min(89, (seen.north + seen.south) / 2));
      const lon = (seen.west + seen.east) / 2;
      const a = projection.activeToFraction(lon, lat);
      const b = projection.activeToFraction(lon + 360 / size.width, lat);
      const c = projection.activeToFraction(lon, lat - 180 / size.height);
      if (![a, b, c].every(point => Number.isFinite(point?.x) && Number.isFinite(point?.y))) return 0;
      const ex = (b.x - a.x) * plate.width, ey = (b.y - a.y) * plate.height;
      const nx = (c.x - a.x) * plate.width, ny = (c.y - a.y) * plate.height;
      return Math.sqrt(Math.abs(ex * ny - ey * nx));
    }

    /* A saved cell's width on screen. A map drawn as tiles says it; a
       single picture (the temperature and rainfall maps) spans the plate
       as the tiles do, so its cells are the plate's width over the
       simulation's; a framed sheet's, its frame's width. */
    function viewCellPixels(view, frame = null) {
      const tiled = host.cellPixels();
      if (tiled > 0 || view?.resolution?.tiles) return tiled;
      const columns = Number(host.simulationSize()?.width);
      const plate = framed(host.plateRectOnScreen(), frame);
      return columns > 0 && plate ? plate.width / columns : 0;
    }

    /* The map's classes, property, season, gradient, lakes and rivers as
       its picture asks for them, so the plate shows what the map does. */
    function viewChoices(view) {
      if (PLAIN.includes(view?.id)) return '';
      let query;
      try {
        query = new win.URL(host.image()?.currentSrc || host.image()?.src || '', 'http://atlas.local').searchParams;
      } catch (_error) {
        return '';
      }
      const kept = new win.URLSearchParams();
      for (const name of CHOICES) if (query.has(name)) kept.set(name, query.get(name));
      return kept.toString();
    }

    function keyOf(want) {
      const b = want.bounds;
      const lens = want.lens ? [want.lens.id, want.lens.centre, want.lens.sheet].join(',') : 'flat';
      return [want.world, want.revision, want.view, want.choices, b.north, b.south, b.west, b.east,
        want.scale, want.pixels, lens].join('|');
    }

    function url(want, kind = '', piece = null) {
      const b = want.bounds;
      const lens = want.lens ? `&projection=${encodeURIComponent(want.lens.id)}`
        + `&centre_lon=${want.lens.centre}&sheet=${want.lens.sheet}` : '';
      return `/api/worlds/${encodeURIComponent(want.world)}/downscale/sharpen`
        + `?north=${b.north}&south=${b.south}&west=${b.west}&east=${b.east}`
        + `&scale=${want.scale}&px=${want.pixels}&rev=${encodeURIComponent(want.revision)}`
        + `&view=${encodeURIComponent(want.view)}` + (want.choices ? `&${want.choices}` : '')
        + lens + (kind ? `&kind=${kind}` : '') + (piece === null ? '' : `&piece=${piece}`);
    }

    /* The plate and its lines, fetched one after the other: the second
       finds the window the first re-simulated still held by the server. A
       plate shown only until a finer one comes is fetched without them. */
    async function load(want, signal, withLines = true) {
      if (want.lens) return loadCurved(want, signal);
      stats.requests += 1;
      const picture = await win.fetch(url(want), { signal });
      if (!picture.ok) throw new Error('The ground here could not be sharpened');
      const blob = await picture.blob();
      let geography;
      if (withLines) {
        stats.requests += 1;
        const lines = await win.fetch(url(want, 'geography'), { signal });
        if (!lines.ok) throw new Error('The ground here could not be sharpened');
        geography = await lines.json();
      } else {
        const bitmap = await win.createImageBitmap(blob);
        geography = { width: bitmap.width, height: bitmap.height, paths: [] };
        bitmap.close?.();
      }
      if (signal.aborted) throw new Error('replaced');
      return remember(want, geography, {
        url: win.URL.createObjectURL(blob),
        // Budget the decoded pixels as well as the compressed bytes held.
        bytes: (Number(geography.width) || 1) * (Number(geography.height) || 1) * 4 + blob.size,
      });
    }

    /* On a curved map: where the window's pieces lie on the sheet and their
       lines, then each piece's picture. */
    async function loadCurved(want, signal) {
      stats.requests += 1;
      const lines = await win.fetch(url(want, 'geography'), { signal });
      if (!lines.ok) throw new Error('The ground here could not be sharpened');
      const geography = await lines.json();
      const pieces = [];
      let bytes = 0;
      try {
        for (const [index, piece] of (geography.pieces || []).entries()) {
          stats.requests += 1;
          const picture = await win.fetch(url(want, '', index), { signal });
          if (!picture.ok) throw new Error('The ground here could not be sharpened');
          const blob = await picture.blob();
          pieces.push({ ...piece, url: win.URL.createObjectURL(blob) });
          bytes += (Number(piece.width) || 1) * (Number(piece.height) || 1) * 4 + blob.size;
        }
        if (signal.aborted || !pieces.length) throw new Error('replaced');
      } catch (error) {
        for (const piece of pieces) win.URL.revokeObjectURL(piece.url);
        throw error;
      }
      const boxes = pieces.map(piece => piece.box);
      const box = [Math.min(...boxes.map(b => b[0])), Math.min(...boxes.map(b => b[1])),
        Math.max(...boxes.map(b => b[2])), Math.max(...boxes.map(b => b[3]))];
      return remember(want, geography, { url: null, pieces, box, bytes });
    }

    function remember(want, geography, drawn) {
      const extent = Array.isArray(geography.extent) && geography.extent.length === 4
        ? { north: geography.extent[0], south: geography.extent[1], west: geography.extent[2], east: geography.extent[3] }
        : cellExtent(want.bounds, host.simulationSize());
      const entry = {
        key: want.key, world: want.world, geography, extent,
        scale: want.scale, view: want.view, choices: want.choices, frame: want.frame || null,
        source: geography.source || 'downscale', name: geography.name || '', ...drawn,
      };
      cache.set(want.key, entry);
      cacheBytes += entry.bytes;
      stats.plates += 1;
      return entry;
    }

    /* One picture and its lines as one SVG, the picture an <image> beside
       its lines, so both share one transform. */
    async function pictureSvg(href, width, height, lines, rivers, places = []) {
      const decoded = doc.createElement('img');
      decoded.src = href;
      if (decoded.decode) await decoded.decode().catch(() => {});
      const svg = doc.createElementNS(SVG, 'svg');
      svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
      svg.setAttribute('preserveAspectRatio', 'none');
      const image = doc.createElementNS(SVG, 'image');
      for (const [name, value] of [['href', href], ['x', '0'], ['y', '0'],
        ['width', String(width)], ['height', String(height)], ['preserveAspectRatio', 'none']]) {
        image.setAttribute(name, value);
      }
      svg.appendChild(image);
      const paths = (lines || []).filter(path => rivers || path.kind !== 'rivers');
      const flowing = paths.filter(path => path.kind === 'rivers');
      // Casing under every river core keeps confluences from cutting one
      // another, as the HD region's ink draws them.
      const layers = [...paths.filter(path => path.kind !== 'rivers'),
        ...flowing.map(path => ({ ...path, casing: true })), ...flowing];
      for (const path of layers) {
        const line = doc.createElementNS(SVG, 'path');
        line.setAttribute('d', path.d);
        line.setAttribute('fill', 'none');
        line.setAttribute('stroke', path.casing ? '#244354' : path.colour);
        line.setAttribute('stroke-opacity', path.casing ? '0.55' : String(path.opacity ?? 1));
        if (Array.isArray(path.dash) && !path.casing) line.setAttribute('stroke-dasharray', path.dash.join(' '));
        line.setAttribute('stroke-width', String(Math.min(4, Number(path.width) || 0.7) + (path.casing ? 0.6 : 0)));
        line.setAttribute('stroke-linecap', 'round');
        line.setAttribute('stroke-linejoin', 'round');
        line.setAttribute('vector-effect', 'non-scaling-stroke');
        line.dataset.geography = path.kind;
        svg.appendChild(line);
      }
      for (const place of places || []) svg.appendChild(placeMark(place));
      return svg;
    }

    /* A town on the Settlement plate: its mark, a ring round a dot that
       keeps its size on the screen (a zero-length stroke, round-capped),
       and its name, set at the screen's size by fitLabels. */
    function placeMark(place) {
      const style = PLACE_MARKS[place.mark] || PLACE_MARKS.town;
      const group = doc.createElementNS(SVG, 'g');
      group.dataset.place = place.mark;
      for (const [width, colour] of [[style.size + 1.8, '#1b1714'], [style.size, style.fill]]) {
        const dot = doc.createElementNS(SVG, 'path');
        dot.setAttribute('d', `M${place.x} ${place.y}h0`);
        dot.setAttribute('stroke', colour);
        dot.setAttribute('stroke-width', String(width));
        dot.setAttribute('stroke-linecap', 'round');
        dot.setAttribute('vector-effect', 'non-scaling-stroke');
        group.appendChild(dot);
      }
      if (place.name) {
        const label = doc.createElementNS(SVG, 'text');
        label.textContent = place.name;
        label.dataset.x = String(place.x);
        label.dataset.y = String(place.y);
        label.dataset.size = String(style.text);
        label.dataset.offset = String(style.size / 2 + 3);
        label.setAttribute('font-family', 'Archivo, sans-serif');
        label.setAttribute('font-weight', String(style.weight));
        label.setAttribute('fill', '#231d18');
        label.setAttribute('stroke', '#ffffff');
        label.setAttribute('stroke-linejoin', 'round');
        label.setAttribute('paint-order', 'stroke');
        group.appendChild(label);
      }
      return group;
    }

    /* The plate's names at their size on the screen: `unit` is the plate's
       pixels to one screen pixel at the zoom it is laid out for. */
    function fitLabels(node, unit) {
      if (!(unit > 0) || node.dataset.unit === String(unit)) return;
      node.dataset.unit = String(unit);
      for (const label of node.querySelectorAll('text[data-size]')) {
        const offset = Number(label.dataset.offset) * unit;
        label.setAttribute('x', String(Number(label.dataset.x) + offset));
        label.setAttribute('y', String(Number(label.dataset.y) - offset * 0.4));
        label.setAttribute('font-size', String(Number(label.dataset.size) * unit));
        label.setAttribute('stroke-width', String(2.6 * unit));
      }
    }

    /* The plate, laid out at its size on the screen and scaled back down by
       the zoom, so the browser draws its lines at the screen's pixels
       (web/map-tiles.js lays its tiles out the same way). On a curved map
       it holds a piece for each part of the window on the sheet, each laid
       where it lies within the pieces' box. */
    async function plateNode(entry) {
      const rivers = riversShown(entry);
      let node;
      if (entry.pieces) {
        node = doc.createElement('div');
        const [x0, y0, x1, y1] = entry.box;
        for (const piece of entry.pieces) {
          const svg = await pictureSvg(piece.url, Number(piece.width) || 1, Number(piece.height) || 1,
            piece.paths, rivers);
          svg.setAttribute('class', 'map-sharpen-piece');
          const [a, b, c, d] = piece.box;
          Object.assign(svg.style, {
            left: `${(a - x0) / (x1 - x0) * 100}%`, top: `${(b - y0) / (y1 - y0) * 100}%`,
            width: `${(c - a) / (x1 - x0) * 100}%`, height: `${(d - b) / (y1 - y0) * 100}%`,
          });
          node.appendChild(svg);
        }
      } else {
        const g = entry.geography;
        node = await pictureSvg(entry.url, Number(g.width) || 1, Number(g.height) || 1, g.paths, rivers,
          g.places);
      }
      node.setAttribute('class', 'map-sharpen-plate');
      node.dataset.source = entry.source;
      node.dataset.scale = String(entry.scale);
      node.dataset.view = entry.view;
      return node;
    }

    /* Lay the plate where its ground is on the plate in the stage: by its
       latitude and longitude on the Stretched map (inside its frame on a
       framed sheet), by its pieces' box on a curved map's sheet. */
    function place() {
      if (!front) return;
      const plate = framed(host.currentPlate(), front.entry.frame);
      if (!plate) return;
      let left, top, width, height;
      if (front.entry.box) {
        const [x0, y0, x1, y1] = front.entry.box;
        left = plate.left + x0 * plate.width;
        top = plate.top + y0 * plate.height;
        width = Math.max(1, (x1 - x0) * plate.width);
        height = Math.max(1, (y1 - y0) * plate.height);
      } else {
        const { north, south, west, east } = front.entry.extent;
        left = plate.left + (west + 180) / 360 * plate.width;
        top = plate.top + (90 - north) / 180 * plate.height;
        width = Math.max(1, (east - west) / 360 * plate.width);
        height = Math.max(1, (north - south) / 180 * plate.height);
      }
      const zoom = Math.max(0.1, Number(host.appState().mapZoom) || 1);
      Object.assign(front.node.style, { left: `${left}px`, top: `${top}px`,
        width: `${width * zoom}px`, height: `${height * zoom}px`,
        transformOrigin: '0 0', transform: `scale(${1 / zoom})` });
      if (front.entry.geography?.places?.length) {
        fitLabels(front.node, (Number(front.entry.geography.width) || 1) / (width * zoom));
      }
    }

    /* Whether the plate's river lines show: the server sends them only for
       a view whose map draws rivers; the map's own rivers choice can hide
       them, and the relief and biomes follow the World map's Rivers switch
       (map-catalog.js) as their tiles do. */
    function riversShown(entry) {
      if (new win.URLSearchParams(entry?.choices || '').get('rivers') === '0') return false;
      if (!SWITCHED_RIVERS.includes(entry?.view || 'relief')) return true;
      return host.appState().mapPresentation?.rivers !== false;
    }

    async function show(entry) {
      if (front?.key === entry.key && front.rivers === riversShown(entry)) { place(); return; }
      const rivers = riversShown(entry);
      const node = await plateNode(entry);
      // A newer view may have shown another plate, or none, meanwhile.
      if (!active || !cache.has(entry.key) || status.state === 'off') return;
      if (!ensureLayer()) return;
      front?.node.remove();
      front = { key: entry.key, entry, node, rivers };
      layer.appendChild(node);
      place();
    }

    function cancel() {
      if (pending) {
        pending.controller.abort();
        stats.cancelled += 1;
        pending = null;
      }
    }

    /* The map came to rest: the window it wants, kept or asked for. */
    async function settle() {
      timer = null;
      const app = host.appState();
      if (app.isPanning || app.zoomDrag) { schedule(); return; }
      const want = plan();
      if (!want.key) {
        cancel();
        hide(want.reason === 'off' ? 'off' : 'unavailable', want.reason);
        return;
      }
      if (cache.has(want.key)) {
        cancel();
        const entry = cache.get(want.key);
        cache.delete(want.key);
        cache.set(want.key, entry);
        stats.reused += 1;
        await show(entry);
        setStatus('sharp');
        return;
      }
      if (pending?.key === want.key) return;
      cancel();
      // Until the finer plate comes, the one on screen stays while it still
      // covers the view and shows the same map; otherwise the saved map
      // shows alone.
      if (front && (front.entry.view !== want.view || front.entry.choices !== want.choices
        || !contains(front.entry.extent, want.seen))) hide('loading');
      setStatus('loading');
      const controller = new win.AbortController();
      pending = { key: want.key, controller };
      const started = now();
      stats.firstMs = 0;
      try {
        if (want.scale > 2 && !front) {
          // Nothing finer on screen: the window at 2x first, a sixteenth of
          // an 8x window's work, then the refinement the view wants.
          const quick = { ...want, scale: 2 };
          quick.key = keyOf(quick);
          const first = cache.get(quick.key) || await load(quick, controller.signal, false);
          if (pending?.key !== want.key) return;
          if (plan().key === want.key) {
            await show(first);
            stats.firstMs = Math.round(now() - started);
            setStatus('loading');
          }
        }
        const entry = await load(want, controller.signal);
        if (pending?.key !== want.key) return;
        pending = null;
        trim();
        // The map may have moved on while it loaded: the plate is kept,
        // and shown only if the view still wants it.
        if (plan().key !== want.key) { schedule(); return; }
        await show(entry);
        stats.detailMs = Math.round(now() - started);
        stats.firstMs ||= stats.detailMs;
        setStatus('sharp');
      } catch (_error) {
        if (controller.signal.aborted) return;
        if (pending?.key === want.key) pending = null;
        stats.failed += 1;
        // The saved map underneath is whole; say why there is no plate.
        hide('unavailable', 'failed');
      }
    }

    function schedule() {
      if (timer) win.clearTimeout(timer);
      timer = win.setTimeout(settle, SETTLE_MS);
    }

    /* Every change of the stage: the plate follows the pan and zoom at once,
       and the window is chosen again once the map is still. */
    function sync() {
      if (!active) return;
      if (host.worldId() !== shownWorld) {
        // Another world, or this one rebuilt into a new folder: start over.
        cancel();
        hide(enabled ? 'unavailable' : 'off');
        clearCache();
        shownWorld = host.worldId();
      }
      place();
      if (!enabled) {
        cancel();
        if (timer) { win.clearTimeout(timer); timer = null; }
        if (status.state !== 'off' || front) hide('off');
        return;
      }
      // Zoomed back out, or onto another map, the plate goes at once.
      const want = plan();
      if (!want.key && front) { cancel(); hide('unavailable', want.reason); }
      else if (front && (front.entry.view !== want.view || front.entry.choices !== want.choices)) hide('loading');
      schedule();
    }

    /* Whether this view is being sharpened (or would be once it settles):
       the real-detail card then has nothing to offer. */
    function handles() {
      return Boolean(active && plan().key);
    }

    function reason() {
      return plan().reason || '';
    }

    /* Whether the map is at rest with nothing asked for: what is on screen
       is what this view will show. */
    function settled() {
      return Boolean(active && !timer && !pending);
    }

    function init() {
      if (active) return;
      active = true;
      enabled = readEnabled();
      checkbox = doc.getElementById('map-sharpen-zoom');
      if (checkbox) {
        checkbox.checked = enabled;
        checkbox.disabled = false;
        checkbox.addEventListener('change', () => setEnabled(checkbox.checked));
      }
      shownWorld = host.worldId();
      sync();
    }

    function dispose() {
      if (!active) return;
      active = false;
      cancel();
      if (timer) { win.clearTimeout(timer); timer = null; }
      hide('off');
      clearCache();
      layer?.remove();
      layer = null;
    }

    return Object.freeze({
      init, dispose, sync, handles, reason, settled, setEnabled,
      enabled: () => enabled,
      status: () => ({ ...status }),
      stats: () => ({ ...stats, cachedPlates: cache.size, cachedBytes: cacheBytes }),
    });
  }

  return { create, axisWindow, windowFor, wantedScale, platePixels, cellExtent, contains, STORE_KEY, CACHE_BYTES, SIZES, VIEWS };
}));
