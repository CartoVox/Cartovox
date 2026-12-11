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

   The finer ground comes as tiles: each refinement has its own lattice of
   windows a fixed number of fine cells across (TILE_FINE), so a tile is
   between a half and a whole screen wide whatever the zoom, a view needs a
   handful, and a pan asks only for the ground it brings on screen. Their
   ground matches where they meet: the server's noise and rivers are
   anchored to the world's cells, not to the window (world/downscale.py
   lattice_noise). Each tile reaches one saved cell under its neighbours,
   so no hairline of the map below shows between them, and its lines stop
   at its own edge so none is drawn twice.

   Tiles are asked for while the map moves slowly and at once when it
   rests, the middle of the view first, two at a time; one that leaves the
   view is cancelled. A plate that would be wider than the widest drawn
   whole (2,048 pixels: a 16x or 32x tile on large cells at Retina density)
   is asked for in parts, each drawn alone by the server and only those on
   screen or beside it, so it keeps a pixel for each of the screen's.
   Resting, the ring of tiles round the view and the
   finer tiles under its middle are fetched ahead, one at a time. Until a
   tile comes the finest one held under it shows (a coarser refinement, or
   a finer one when zooming out), and a new tile fades in over it, so the
   ground never falls back to the saved cells and nothing pops. Tiles are
   kept by their decoded bytes. A tile is laid out at its size on screen
   when the map rests and every time the zoom has moved half as far again,
   so a zoom gesture rescales laid-out tiles rather than redrawing them on
   every frame.

   The plate is ground: it lies under the markers, labels, grid and edit
   handles drawn on the map, and its coast and rivers are lines drawn at
   the screen's own pixels. */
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
  // world/downscale.py ALLOWED_SCALES: past 8x the World map keeps
  // refining, to 16x and 32x, rather than magnify 8x's cells.
  const SCALES = [2, 4, 8, 16, 32];
  // Fine cells along a tile's side. A refinement is chosen when a fine cell
  // is 2.5 to 5 screen pixels (wantedScale), so a tile is 640 to 1,280
  // pixels on screen: a view needs four to twelve of them.
  const TILE_FINE = 256;
  // world/downscale.py MAX_SPAN_DEG keeps a window under 90 degrees; a
  // Sketch world's 2x tile is halved to stay well inside it.
  const MAX_TILE_DEG = 64;
  // Saved cells a tile reaches under each neighbour. Its west and north
  // reaches fade in from clear across both tiles' reach (the server's
  // ``feather``): two tiles are separate re-simulations, and their biomes
  // and rainfall can differ where they meet.
  const OVERLAP_CELLS = 2;
  // The plate's pixels: the tile's width on the screen in device pixels to
  // the nearest power of two, within these.
  const MIN_PIXELS = 256;
  const MAX_PIXELS = 2048;
  // A plate wider than that is asked for in parts, up to this many each
  // way, each drawn alone (world/downscale.py ``render_part``, PART_COUNTS)
  // and only those on screen or about it: capped whole at 2,048, a 32x tile
  // on large cells at Retina density had half a pixel for each of the
  // screen's. A part is asked for at its width on the screen, to this step.
  const MAX_PARTS = 4;
  const PART_STEP = 128;
  // A tile drawn at fewer pixels than this share of the screen's is asked
  // for again at the screen's. A whole plate's widths step by doubling; a
  // part's by PART_STEP, and at 1.6 a part a third short was kept.
  const PIXEL_SLACK = 1.25;
  // A full native drawing may replace a refinement only when its pixels
  // are close to device resolution and the refinement cannot match them.
  const NATIVE_DENSITY = 0.75;
  const NATIVE_REASON = 'native';
  const REFINE_DENSITY_FLOOR = 0.65;
  // studio_routes/world_map_reads.py: the widest sheet a curved window is
  // warped for.
  const MAX_SHEET = 1 << 20;
  // The map is at rest once it has not moved for this long; moving, the
  // tiles are chosen again this often.
  const SETTLE_MS = 150;
  // A zoom faster than this ratio between two choices is passing through:
  // it shows what is held and asks for nothing.
  const PASSING_ZOOM = 1.3;
  // Tiles fetched at once for the view, and ahead of it.
  const CONCURRENCY = 2;
  // A tile not drawn by then is given up, so one the server cannot finish
  // never holds the view's others back.
  const GIVE_UP_MS = 90000;
  // A tile that failed is asked for again this long after, once more: a
  // busy server or a dropped answer is no reason to leave the view coarse
  // for the rest of the visit (Delta V16 tester on a disc world: "it almost
  // puts the high res then defaults back to blurry ... it doesn't tell me").
  const RETRY_MS = 4000;
  const TRIES = 2;
  const AHEAD = 6;
  // How long a new tile takes to fade in (web/survey-sheet.css).
  const FADE_MS = 180;
  // A tile is laid out again once the zoom has moved this far since.
  const RELAYOUT = 1.5;
  // The widest a tile is laid out, in CSS pixels (the browser's layout
  // limit is some 33 million): a coarse tile far past its zoom is
  // magnified past it instead.
  const LAYOUT_LIMIT = 16384;
  // Decoded plates kept: two Retina screenfuls of tiles and their ring.
  const CACHE_BYTES = 160 * 1024 * 1024;
  // Windows whose lines are kept for the parts of their plates still to come.
  const LINES_HELD = 24;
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
  // A flat world's own views (world/flat_library.py VIEWS) are sharpened
  // as the globe's of the same name: its window re-simulated on the sheet
  // (docs/design/flat-worlds.md section 15).
  const FLAT_VIEWS = { flat_relief: 'relief', flat_biomes: 'biomes',
    flat_temperature: 'temperature', flat_rain: 'precipitation', flat_koppen: 'koppen' };
  const sharpenedId = view => FLAT_VIEWS[view?.id] || view?.id;
  // The sheets drawn in a cartographer's style (world/styles.py
  // STYLE_RENDERERS): once magnified, the window on screen is drawn again in
  // the style at the screen's pixels, its names left to the World map's
  // lettering (web/map-names.js), and fades in over the sheet.
  const STYLE_VIEWS = ['style_tolkien', 'style_nautical', 'style_modern', 'style_political',
    'style_realms', 'style_ink', 'style_grimdark', 'style_imhof'];
  // A style's sheet is drawn again once it is magnified this much: any
  // magnification past a rounding's worth, so a 1,440-pixel sheet is never
  // stretched over a wider screen (2560 or Retina), it is drawn at the
  // screen's own pixels.
  const STYLE_MAGNIFIED = 1.02;
  // A style's window is drawn whole at the screen's own device pixels,
  // rounded up to STYLE_STEP, up to the server's widest window
  // (world/styles.py STYLE_WINDOW_MAX_PX, ``style_window_pixels``): rounded
  // to a power of two, a Retina laptop's 2,880 pixels were drawn 2,048 wide
  // and stretched, and a 2560 screen at 2x was capped at 4,096.
  const STYLE_MAX_PIXELS = 6144;
  const STYLE_STEP = 256;
  // The views that follow the World map's Rivers switch, as their tiles do.
  const SWITCHED_RIVERS = ['relief', 'biomes'];
  // The choices a plate follows, read off its map's picture URL: the
  // classes shown, the property, season and gradient, rivers and lakes.
  const CHOICES = ['include', 'lakes', 'rivers', 'variant', 'season', 'palette'];
  // The views drawn from the map's own picture with none of those choices.
  const PLAIN = ['relief', 'temperature', 'precipitation', 'civilization', ...STYLE_VIEWS];
  // A town's mark on the Settlement plate, in screen pixels across, its
  // fill and its name's size (world/render.py render_civilization).
  const PLACE_MARKS = {
    capital: { size: 9, fill: '#ffd447', text: 11, weight: 700 },
    centre: { size: 6.5, fill: '#ffffff', text: 10, weight: 600 },
    town: { size: 4.5, fill: '#f6efe0', text: 9, weight: 400 },
    wall: { size: 0, text: 9, weight: 400 },
  };
  // Points across the view, each way, read back to degrees on a curved map.
  const PROBES = 9;

  /* A town on the Settlement plate: its mark, a ring round a dot that
     keeps its size on the screen (a zero-length stroke, round-capped),
     and its name, set at the screen's size by fitLabels. */
  function placeMark(doc, place) {
    const style = PLACE_MARKS[place.mark] || PLACE_MARKS.town;
    const group = doc.createElementNS(SVG, 'g');
    group.dataset.place = place.mark;
    for (const [width, colour] of place.mark === 'wall' ? [] : [[style.size + 1.8, '#1b1714'], [style.size, style.fill]]) {
      const dot = doc.createElementNS(SVG, 'path');
      dot.setAttribute('d', `M${place.x} ${place.y}h0`);
      dot.setAttribute('stroke', colour);
      dot.setAttribute('stroke-width', String(width));
      dot.setAttribute('stroke-linecap', 'round');
      dot.setAttribute('vector-effect', 'non-scaling-stroke');
      group.appendChild(dot);
    }
    if (place.mark !== 'wall') {
      // The dot's extent, which a zero-length stroke does not give: other
      // towns' names and the World map's keep off it (clearOfMarks).
      const extent = doc.createElementNS(SVG, 'circle');
      extent.setAttribute('cx', String(place.x));
      extent.setAttribute('cy', String(place.y));
      extent.setAttribute('r', String((style.size + 1.8) / 2));
      extent.setAttribute('fill', 'none');
      extent.setAttribute('stroke', 'none');
      extent.dataset.markBox = '';
      group.appendChild(extent);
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
      const size = Number(label.dataset.size) * unit;
      // Right of its mark, or (settlementPlaces) left, above or below it
      // where the right would cross another town's mark.
      const side = label.dataset.side || 'right';
      const x = Number(label.dataset.x), y = Number(label.dataset.y);
      label.setAttribute('x', String(side === 'left' ? x - offset : side === 'right' ? x + offset : x));
      label.setAttribute('text-anchor', side === 'left' ? 'end' : side === 'right' ? 'start' : 'middle');
      label.setAttribute('y', String(side === 'above' ? y - offset : side === 'below' ? y + offset + size * 0.7
        : y - offset * 0.4));
      label.setAttribute('font-size', String(size));
      label.setAttribute('stroke-width', String(2.6 * unit));
    }
  }

  /* The entries (`{ boxes, own }`, screen px) whose name is clear of every
     town's mark but its own (`own`, an index into `marks`, or -1): a name
     set through another town's dot read as a broken word, "Rhosamro h"
     (world sweep, 2026-12-11). Marks are always drawn, so the name yields. */
  function clearOfMarks(entries, marks) {
    const meets = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
    return entries.filter(entry => !marks.some((mark, index) => index !== entry.own
      && entry.boxes.some(box => meets(box, mark))));
  }

  /* Place the full batch's lettering above its pictures so a name can
     cross the edge of its tile. Coordinates and type are in screen pixels. */
  function settlementPlaces(doc, group, tiles, shapes) {
    const width = parseFloat(group.style.width);
    const height = parseFloat(group.style.height);
    if (!(width > 0 && height > 0)) return;
    const svg = doc.createElementNS(SVG, 'svg');
    svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
    svg.setAttribute('preserveAspectRatio', 'none');
    svg.setAttribute('width', '100%');
    svg.setAttribute('height', '100%');
    svg.style.position = 'absolute';
    svg.dataset.settlementPlaces = '';
    for (let i = 0; i < tiles.length; i++) {
      const tile = tiles[i];
      for (const place of shapes[i]?.places || []) {
        const x = (tile.left + tile.width * place.x / 512) * width;
        const y = (tile.top + tile.height * place.y / 512) * height;
        svg.appendChild(placeMark(doc, { ...place, x, y }));
      }
    }
    fitLabels(svg, 1);
    group.appendChild(svg);
    const names = doc.defaultView?.AtlasMapNames;
    if (!names) return;
    const frame = svg.getBoundingClientRect();
    const box = el => {
      const r = el.getBoundingClientRect();
      return [r.left, r.top, r.right, r.bottom];
    };
    const obstacles = Array.from(doc.querySelectorAll(names.CHROME_SELECTOR), box);
    const extents = Array.from(svg.querySelectorAll('[data-mark-box]'));
    const marks = extents.map(box);
    const entries = Array.from(svg.querySelectorAll('text'), text => ({
      text, label: { id: text.textContent, priority: PLACE_MARKS[text.parentNode.dataset.place]?.size || 0 },
      boxes: [box(text)], own: extents.indexOf(text.parentNode.querySelector('[data-mark-box]')),
    }));
    // A name whose right side crosses another town's mark tries its left,
    // then above and below it.
    for (const side of ['left', 'above', 'below']) {
      const clear = new Set(clearOfMarks(entries, marks));
      const blocked = entries.filter(entry => !clear.has(entry));
      if (!blocked.length) break;
      blocked.forEach(entry => { entry.text.dataset.side = side; });
      delete svg.dataset.unit;
      fitLabels(svg, 1);
      blocked.forEach(entry => { entry.boxes = [box(entry.text)]; });
    }
    const kept = new Set(names.declutter(clearOfMarks(entries, marks),
      (x, y) => x >= frame.left && x <= frame.right && y >= frame.top && y <= frame.bottom, obstacles));
    for (const entry of entries) {
      if (!kept.has(entry)) entry.text.remove();
    }
  }

  /* The refinement a view wants: 2x once a cell is five pixels, 4x at ten,
     8x at twenty (web/map-extras.js wantedScale), 16x at forty, 32x at
     eighty: a fine cell is 2.5 to 5 screen pixels, until 32x's grow past
     that. */
  function wantedScale(cellPixels) {
    return cellPixels >= 80 ? 32 : cellPixels >= 40 ? 16 : cellPixels >= 20 ? 8
      : cellPixels >= 10 ? 4 : 2;
  }

  /* Saved cells along a tile's side at `scale` on a grid of `size`: a
     power of two, so each refinement's tiles split into the next's. */
  function tileCells(scale, size) {
    const cellDeg = 360 / size.width;
    let cells = TILE_FINE / scale;
    while (cells > 1 && cells * cellDeg > MAX_TILE_DEG) cells /= 2;
    return Math.max(1, cells);
  }

  /* The tiles at `scale` that cover `seen` ({north, south, west, east}),
     with `ring` more on every side, nearest the view's middle first. Each
     has its lattice place (`i`, `j`), its own ground (`core`) and the
     window asked for (`bounds`, a saved cell more on every side). On the
     flat map (`flat`) tiles stop at the sheet's edges; on a curved one a
     tile may run past 180 degrees east, which the server wraps. With
     `split`, each tile's plate is asked for in `split` by `split` parts
     (`part`: column, row, count), each with its own ground, and only the
     parts that reach the view or its ring. */
  function tilesFor(seen, scale, size, { ring = 0, flat = true, split = 1 } = {}) {
    if (!seen || !(size?.width > 0 && size?.height > 0)) return [];
    const cells = tileCells(scale, size);
    const lonCell = 360 / size.width, latCell = 180 / size.height;
    const lonDeg = cells * lonCell, latDeg = cells * latCell;
    const columns = Math.ceil(size.width / cells), rows = Math.ceil(size.height / cells);
    let i0 = Math.floor((seen.west + 180) / lonDeg) - ring;
    let i1 = Math.ceil((seen.east + 180) / lonDeg) - 1 + ring;
    if (flat) {
      i0 = Math.max(0, i0);
      i1 = Math.min(columns - 1, i1);
    }
    const j0 = Math.max(0, Math.floor((90 - seen.north) / latDeg) - ring);
    const j1 = Math.min(rows - 1, Math.ceil((90 - seen.south) / latDeg) - 1 + ring);
    const middle = { lon: (seen.west + seen.east) / 2, lat: (seen.north + seen.south) / 2 };
    const tiles = [];
    for (let j = j0; j <= j1; j += 1) {
      for (let i = i0; i <= i1; i += 1) {
        let west = -180 + i * lonDeg;
        let east = west + lonDeg;
        const north = 90 - j * latDeg;
        const south = Math.max(-90, north - latDeg);
        if (flat) east = Math.min(180, east);
        const lat = (north + south) / 2, lon = (west + east) / 2;
        const distance = Math.hypot((lon - middle.lon) / lonDeg, (lat - middle.lat) / latDeg);
        // One lattice place, whichever side of the cut it was reached from.
        const shift = west < -180 ? 360 : west >= 180 ? -360 : 0;
        west += shift;
        east += shift;
        const place = ((i % columns) + columns) % columns;
        const grow = OVERLAP_CELLS;
        const bounds = {
          north: Math.min(90, north + grow * latCell), south: Math.max(-90, south - grow * latCell),
          west: flat ? Math.max(-180, west - grow * lonCell) : west - grow * lonCell,
          east: flat ? Math.min(180, east + grow * lonCell) : east + grow * lonCell,
        };
        // Faded in across its west and north reaches, where a tile lies
        // under it; not at the flat sheet's edge.
        const feather = [bounds.west < west ? 2 * grow : 0, bounds.north > north ? 2 * grow : 0];
        const tile = { scale, cells, i: place, j, distance, core: { north, south, west, east }, bounds, feather };
        if (split > 1) tiles.push(...partsOf(tile, size, split, seen, ring, middle));
        else tiles.push(tile);
      }
    }
    return tiles.sort((a, b) => a.distance - b.distance);
  }

  /* The fine cells, first and one past last, of part `part` of `count`
     along a side `cells` long (world/downscale.py ``part_cells``). */
  function partCells(cells, part, count) {
    return [Math.floor(part * cells / count), Math.floor((part + 1) * cells / count)];
  }

  /* A tile's parts that reach `seen` grown by `ring` parts: each the tile
     with its `part`, the plate's share it draws (`rect`, where the server's
     split of the window's fine cells puts it) and its own ground there. */
  function partsOf(tile, size, split, seen, ring, middle) {
    const extent = cellExtent(tile.bounds, size);
    const lonCell = 360 / size.width, latCell = 180 / size.height;
    const fineX = Math.round((extent.east - extent.west) / lonCell) * tile.scale;
    const fineY = Math.round((extent.north - extent.south) / latCell) * tile.scale;
    const reachLon = ring * (extent.east - extent.west) / split;
    const reachLat = ring * (extent.north - extent.south) / split;
    const parts = [];
    for (let row = 0; row < split; row += 1) {
      for (let column = 0; column < split; column += 1) {
        const [x0, x1] = partCells(fineX, column, split);
        const [y0, y1] = partCells(fineY, row, split);
        const rect = {
          west: extent.west + (extent.east - extent.west) * x0 / fineX,
          east: extent.west + (extent.east - extent.west) * x1 / fineX,
          north: extent.north - (extent.north - extent.south) * y0 / fineY,
          south: extent.north - (extent.north - extent.south) * y1 / fineY,
        };
        if (rect.east < seen.west - reachLon || rect.west > seen.east + reachLon
          || rect.south > seen.north + reachLat || rect.north < seen.south - reachLat) continue;
        const core = {
          west: Math.max(tile.core.west, rect.west), east: Math.min(tile.core.east, rect.east),
          north: Math.min(tile.core.north, rect.north), south: Math.max(tile.core.south, rect.south),
        };
        if (!(core.east > core.west && core.north > core.south)) continue;
        const lonDeg = tile.core.east - tile.core.west, latDeg = tile.core.north - tile.core.south;
        const distance = Math.hypot(((core.west + core.east) / 2 - middle.lon) / lonDeg,
          ((core.north + core.south) / 2 - middle.lat) / latDeg);
        parts.push({ ...tile, part: [column, row, split], rect, core, distance });
      }
    }
    return parts;
  }

  /* A style window's width: the screen's device pixels, never fewer,
     rounded up to STYLE_STEP, at most STYLE_MAX_PIXELS. */
  function stylePixels(screenWidth, dpr = 1) {
    const wanted = screenWidth * Math.max(1, dpr);
    if (!(wanted > 0)) return 0;
    return Math.min(STYLE_MAX_PIXELS, Math.max(STYLE_STEP, Math.ceil(wanted / STYLE_STEP) * STYLE_STEP));
  }

  /* A tile's plate width: its width on the screen in device pixels, to the
     nearest power of two, at most `limit` (a plate asked for in parts may
     be MAX_PARTS times the widest drawn whole). */
  function tilePixels(screenWidth, dpr = 1, limit = MAX_PIXELS) {
    const wanted = screenWidth * Math.max(1, dpr);
    if (!(wanted > 0)) return 0;
    return Math.min(limit, Math.max(MIN_PIXELS, 2 ** Math.round(Math.log2(wanted))));
  }

  /* Where a window's raster lies (world/downscale.py ``extent``): the
     window grown to whole saved cells of a `size` grid, up to the pole
     beside one. For a plate drawn before its lines say so. */
  function cellExtent(bounds, size) {
    if (!(size?.width > 0 && size?.height > 0)) return bounds;
    const latStep = 180 / size.height, lonStep = 360 / size.width;
    const row0 = Math.max(0, Math.floor((90 - bounds.north) / latStep));
    const row1 = Math.min(size.height, Math.ceil((90 - bounds.south) / latStep));
    const col0 = Math.floor((bounds.west + 180) / lonStep);
    const col1 = Math.ceil((bounds.east + 180) / lonStep);
    return { north: 90 - row0 * latStep, south: 90 - row1 * latStep,
      west: col0 * lonStep - 180, east: col1 * lonStep - 180 };
  }

  function contains(outer, inner) {
    return Boolean(outer && inner && inner.north <= outer.north && inner.south >= outer.south
      && inner.west >= outer.west && inner.east <= outer.east);
  }

  function create(doc, win, host) {
    // Plates held, by key (a tile at a refinement and a width).
    const cache = new Map();
    // Windows' lines asked for, by address: a plate's parts share them.
    const linesHeld = new Map();
    let cacheBytes = 0;
    // Plates on screen, by key: { node, entry, zoom (laid out for), rivers }.
    const drawn = new Map();
    // Tiles being fetched, by key: { controller, visible }.
    const pending = new Map();
    // Tiles waiting for a fetch, the view's first.
    let queue = [];
    // Tiles that could not be drawn, by key: { count, at }. One is asked
    // for again RETRY_MS later, up to TRIES in all (failedNow).
    const failed = new Map();
    let enabled = true;
    let layer = null;
    let timer = null;
    let lastMove = 0;
    let lastZoom = 0;
    let active = false;
    let checkbox = null;
    let shownWorld = null;
    let current = null;
    let nativeCamera = '';
    let nativeWait = null;
    // When the map last came to rest with tiles to fetch, for the timings.
    let restedAt = 0;
    let clipCount = 0;
    let lastRest = '';
    // What the map shows and why, for the honesty line, the real-detail
    // card and the browser journeys.
    const status = { state: 'off', reason: '', key: '', source: '', scale: 0, lost: 0 };
    // `firstMs` and `detailMs`: from the map coming to rest to the first
    // tile and to every tile the view wants, for the last rest.
    const stats = { requests: 0, plates: 0, reused: 0, cancelled: 0, failed: 0, ahead: 0, firstMs: 0, detailMs: 0 };
    const now = () => win.performance?.now?.() ?? Date.now();
    const frame = win.requestAnimationFrame?.bind(win) || (fn => win.setTimeout(fn, 16));

    function readEnabled() {
      try { return win.localStorage.getItem(STORE_KEY) !== 'off'; } catch (_error) { return true; }
    }

    /* Whether a view's picture is redrawn at the screen's pixels however
       far in (the land views and the Settlement sheet; the relief and the
       other tiled maps zoom deep on their own): the map may go as deep on
       it as on a tiled map (web/map-workspace.js maxZoomFor). */
    function deepens(view) {
      return Boolean(enabled && view && VIEWS.includes(sharpenedId(view)));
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

    /* Oldest first, never a plate on screen or on its way there, nor
       `fresh`, the one just fetched: evicted before the screen took it,
       it was fetched again, and again. */
    function trim(fresh = '') {
      for (const key of [...cache.keys()]) {
        if (cacheBytes <= CACHE_BYTES) break;
        if (key === fresh || drawn.has(key) || current?.wanted.has(key)) continue;
        dropEntry(key);
      }
    }

    /* Whether a tile is not to be asked for now: it failed and is waiting
       for its next try, or has had all of them. */
    function failedNow(key) {
      const failure = failed.get(key);
      return Boolean(failure && (failure.count >= TRIES || now() - failure.at < RETRY_MS));
    }

    /* Whether a tile has failed every try: the view goes without it. */
    function gaveUp(key) {
      return (failed.get(key)?.count || 0) >= TRIES;
    }

    function clearCache() {
      for (const key of [...cache.keys()]) dropEntry(key);
      failed.clear();
      linesHeld.clear();
    }

    /* A plate leaves the screen: at once, or once the tiles fading in over
       it have come in. */
    function retire(key, later = false) {
      const item = drawn.get(key);
      if (!item) return;
      drawn.delete(key);
      const remove = () => {
        item.node.remove();
        item.labels?.remove();
      };
      // A plate let go once the newer one has faded in over it stays a
      // moment under it, marked as going.
      if (later) {
        item.node.dataset.leaving = '';
        win.setTimeout(remove, FADE_MS + 40);
      } else {
        remove();
      }
    }

    function hide(state, reason = '') {
      for (const key of [...drawn.keys()]) retire(key);
      current = null;
      setStatus(state, reason);
    }

    /* `state` is sharp (every tile the view wants is shown), loading (some
       are asked for; coarser ground may show meanwhile), unavailable (with
       the reason) or off. */
    function setStatus(state, reason = '', entry = null, lost = 0) {
      const shown = state === 'off' || state === 'unavailable' ? null : entry;
      const changed = status.state !== state || status.reason !== reason || status.key !== (shown?.key || '')
        || status.lost !== lost;
      Object.assign(status, { state, reason, key: shown?.key || '', source: shown?.source || '',
        scale: shown?.scale || 0, lost });
      // What is on screen, for the honesty line.
      host.appState().mapSharpened = shown
        ? { source: shown.source, scale: shown.scale, name: shown.name || '' } : null;
      // Finer tiles asked for: the line says they are coming.
      host.appState().mapSharpening = state === 'loading';
      // Tiles of the view the server could not draw, after a second try:
      // the line says so, rather than the view settling coarse in silence.
      host.appState().mapSharpenLost = lost;
      if (layer) layer.dataset.state = state;
      if (changed) {
        win.updateMapResolutionBadge?.();
        host.syncRealDetail?.();
        // The World map's names letter a style's sharpened windows
        // (web/map-names.js).
        if (win.CustomEvent) doc.dispatchEvent?.(new win.CustomEvent('cartovox:map-sharpened'));
      }
    }

    /* The view's ground in the map's own terms: its cells' size on screen,
       the refinement it wants and the tiles that cover it, or why there
       are none. */
    function plan() {
      const app = host.appState();
      if (!enabled) return { reason: 'off' };
      if (!host.worldId()) return { reason: 'no-world' };
      const view = (app.mapCatalog || []).find(row => row.id === app.activeLayer);
      const styled = STYLE_VIEWS.includes(view?.id);
      if (!VIEWS.includes(sharpenedId(view)) && !styled) return { reason: 'view' };
      if (styled && !styleMagnified()) return { reason: 'coarse' };
      // A framed sheet (the Settlement view) draws the world flat inside
      // its frame whatever the map's projection: its tiles lie on that.
      const frame = view.geo_frame || null;
      const lens = frame ? false : curvedLens();
      if (lens === null) return { reason: 'projection' };
      const size = host.simulationSize();
      if (!size) return { reason: 'coarse' };
      const seen = lens ? curvedSeen() : frame ? framedSeen(frame) : host.visibleBounds();
      if (!seen) return { reason: 'coarse' };
      const cellPixels = lens ? curvedCellPixels(seen) : viewCellPixels(view, frame);
      if (!(cellPixels >= CELL_PX)) return { reason: 'coarse' };
      if (host.hdBusy()) return { reason: 'hd' };
      const detail = doc.getElementById('map-detail-select');
      const autoTiles = view.resolution?.tiles && detail?.value === 'auto';
      const nativePlan = () => ({ reason: NATIVE_REASON, view: view.id,
        base: { world: host.worldId(), view: sharpenedId(view), choices: viewChoices(view),
          revision: revisionOf(view), lens } });
      // Auto Physical relief already draws a screen-density tile from the
      // saved ground, with its continuous shores, river ink and seabed light.
      // Keep the regional solver for explicit detail and native failures.
      if (autoTiles && sharpenedId(view) === 'relief' && view.layout === 'world-map' && !app.mapTilesLost) {
        return nativePlan();
      }
      const dpr = win.devicePixelRatio || 1;
      // The refinement is chosen for the screen's own pixels: chosen for
      // CSS pixels, a Retina screen had a fine cell 5 to 10 of its pixels
      // wide, and at one cell to 14 pixels a tester saw coasts in blocks
      // under a crisp grid (Delta V16). The refinement CSS pixels want
      // (`first`) is fetched first where the view has nothing finer, so the
      // view sharpens as soon as it did and turns crisp as the rest comes.
      const first = wantedScale(cellPixels);
      const fitting = [wantedScale(cellPixels * Math.min(2, Math.max(1, dpr))), first].find(step => {
        const tile = tilesFor(seen, step, size, { flat: !lens })[0];
        return tile && host.fits(tile.bounds, step);
      });
      if (!fitting) return { reason: 'wide' };
      const scale = fitting;
      const sample = tilesFor(seen, scale, size, { flat: !lens })[0];
      // A tile's width on the screen, with its reach under its neighbours:
      // its cells' there.
      // Past the widest plate drawn whole, in parts (flat sheets only), as
      // few as hold the screen's pixels, each asked for at its width.
      const screen = cellPixels * (sample.cells + 2 * OVERLAP_CELLS);
      const wanted = screen * Math.max(1, dpr);
      // Every view's ground is drawn in parts (world/downscale.py
      // ``render_part``, world/sharpen_views.py ``draw``); a style's whole.
      const parted = !lens && VIEWS.includes(sharpenedId(view)) && wanted > MAX_PIXELS;
      const split = parted ? Math.min(MAX_PARTS, Math.ceil(wanted / MAX_PIXELS)) : 1;
      if (autoTiles && !app.mapTilesLost && MAX_PIXELS * split < wanted * REFINE_DENSITY_FLOOR) {
        return nativePlan();
      }
      const pixels = parted ? Math.min(MAX_PIXELS, Math.ceil(wanted / split / PART_STEP) * PART_STEP)
        : styled ? stylePixels(screen, dpr) : tilePixels(screen, dpr, MAX_PIXELS);
      if (!pixels) return { reason: 'coarse' };
      const base = { world: host.worldId(), view: sharpenedId(view), choices: viewChoices(view),
        revision: revisionOf(view), frame, lens: lens || null, size, dpr };
      // The coarser first step, a whole plate at its width on the screen.
      const quick = first < scale ? {
        scale: first,
        pixels: styled ? stylePixels(cellPixels * (tileCells(first, size) + 2 * OVERLAP_CELLS), dpr)
          : tilePixels(cellPixels * (tileCells(first, size) + 2 * OVERLAP_CELLS), dpr, MAX_PIXELS),
      } : null;
      return { ...base, seen, scale, pixels, split, cellPixels, quick, base };
    }

    /* Whether a style's sheet is magnified on screen: drawn at its own
       density (1,440 pixels across a world, or the denser drawing the
       author chose), past STYLE_MAGNIFIED of the screen's pixels it softens. */
    function styleMagnified() {
      const plate = host.plateRectOnScreen();
      const natural = Number(host.image()?.naturalWidth) || 0;
      if (!plate || !(natural > 0)) return false;
      return plate.width * Math.max(1, win.devicePixelRatio || 1) > natural * STYLE_MAGNIFIED;
    }

    /* One tile asked for: what it is and the window, at `pixels`. */
    function want(base, tile, pixels) {
      const lens = base.lens ? { ...base.lens, sheet: sheetFor(tile, pixels, base.size) } : null;
      const item = { ...base, ...tile, pixels, lens };
      item.id = idOf(item);
      item.key = `${item.id}|${pixels}`;
      return item;
    }

    /* The sheet a curved tile is warped for: as wide as makes the tile
       `pixels` across at its own latitude band. */
    function sheetFor(tile, pixels, size) {
      const share = (tile.cells + 2 * OVERLAP_CELLS) / size.width;
      return Math.min(MAX_SHEET, Math.max(256, 2 ** Math.round(Math.log2(pixels / share))));
    }

    function idOf(item) {
      const lens = item.lens ? [item.lens.id, item.lens.centre].join(',') : 'flat';
      return [item.world, item.revision, item.view, item.choices, item.scale, item.cells, item.i, item.j,
        lens, item.part ? item.part.join(':') : ''].join('|');
    }

    /* The best plate held for a tile, at any width: the widest; for a part
       of one, the part's, else the whole tile's. */
    function held(base, tile) {
      const best = widest(want(base, tile, MIN_PIXELS).id);
      return best || (tile.part ? held(base, { ...tile, part: null }) : null);
    }

    /* Whether a plate is of the view `base` is: the same world, revision,
       map, choices and lens, at any refinement and place. */
    function sameGround(entry, base) {
      const theirs = String(entry?.id || '').split('|');
      const ours = idOf({ ...base, scale: 0, cells: 0, i: 0, j: 0, part: null }).split('|');
      return theirs.length === ours.length && [0, 1, 2, 3, 8].every(index => theirs[index] === ours[index]);
    }

    /* Whether a tile's ground (`core`) reaches the view (`seen`), either
       side of 180 degrees. */
    function overlapsView(core, seen) {
      if (!core || !seen || core.south >= seen.north || core.north <= seen.south) return false;
      return [-360, 0, 360].some(shift => core.west + shift < seen.east && core.east + shift > seen.west);
    }

    /* The widest plate held for a tile's id (a part's width is any step). */
    function widest(id) {
      let best = null;
      for (const entry of cache.values()) {
        if (entry.id === id && (!best || entry.pixels > best.pixels)) best = entry;
      }
      return best;
    }

    /* A plate's pixels across the share of its tile `tile` asks for: a
       whole tile's plate holds a part's share at a part of its width. */
    function heldPixels(entry, tile) {
      if (!entry) return 0;
      return entry.part || !tile.part ? entry.pixels : entry.pixels / tile.part[2];
    }

    /* The parts held of a tile, or of the part of one `tile` is, at the
       splits the view no longer cuts it into (a zoom that changed how many
       parts a plate is asked for in): they show until the new ones come.
       `covered`: one split's parts hold all of it; else the split's that
       hold the most of it, the ground under them showing between. */
    function otherSplits(base, tile, size) {
      const extent = cellExtent(tile.bounds, size);
      const fineX = Math.round((extent.east - extent.west) * size.width / 360) * tile.scale;
      const fineY = Math.round((extent.north - extent.south) * size.height / 180) * tile.scale;
      const own = tile.part ? tile.part[2] : 1;
      const [x0, x1] = tile.part ? partCells(fineX, tile.part[0], own) : [0, fineX];
      const [y0, y1] = tile.part ? partCells(fineY, tile.part[1], own) : [0, fineY];
      let best = { parts: [], covered: false };
      for (let split = 2; split <= MAX_PARTS; split += 1) {
        if (split === own) continue;
        const parts = [];
        let needed = 0;
        for (let row = 0; row < split; row += 1) {
          const [b0, b1] = partCells(fineY, row, split);
          if (b1 <= y0 || b0 >= y1) continue;
          for (let column = 0; column < split; column += 1) {
            const [a0, a1] = partCells(fineX, column, split);
            if (a1 <= x0 || a0 >= x1) continue;
            needed += 1;
            const found = widest(want(base, { ...tile, part: [column, row, split] }, MIN_PIXELS).id);
            if (found) parts.push(found);
          }
        }
        if (parts.length && parts.length === needed) return { parts, covered: true };
        if (parts.length > best.parts.length) best = { parts, covered: false };
      }
      return best;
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

    function url(item, kind = '', piece = null) {
      const b = item.bounds;
      const lens = item.lens ? `&projection=${encodeURIComponent(item.lens.id)}`
        + `&centre_lon=${item.lens.centre}&sheet=${item.lens.sheet}` : '';
      // A part's lines are the whole plate's, laid on the whole plate.
      const parts = item.part ? item.part[2] : 1;
      const pixels = kind === 'geography' ? item.pixels * parts : item.pixels;
      const parted = !item.part ? '' : kind === 'geography' ? '&parts=1' : `&part=${item.part.join(',')}`;
      return `/api/worlds/${encodeURIComponent(item.world)}/downscale/sharpen`
        + `?north=${b.north}&south=${b.south}&west=${b.west}&east=${b.east}`
        + `&scale=${item.scale}&px=${pixels}&rev=${encodeURIComponent(item.revision)}` + parted
        + `&view=${encodeURIComponent(item.view)}` + (item.choices ? `&${item.choices}` : '')
        + (item.feather?.some(Boolean) && kind !== 'geography' ? `&feather=${item.feather.join(',')}` : '')
        + lens + (kind ? `&kind=${kind}` : '') + (piece === null ? '' : `&piece=${piece}`);
    }

    /* The plate and its lines, fetched one after the other: the second
       finds the window the first re-simulated still held by the server. */
    async function load(item, signal) {
      if (item.lens) return loadCurved(item, signal);
      stats.requests += 1;
      const picture = await win.fetch(url(item), { signal });
      if (!picture.ok) throw new Error('The ground here could not be sharpened');
      const blob = await picture.blob();
      const geography = await linesOf(item, signal);
      if (signal.aborted) throw new Error('replaced');
      const partBox = item.part ? partFrame(geography, item.part) : null;
      const width = partBox ? partBox[2] : Number(geography.width) || 1;
      const height = partBox ? partBox[3] : Number(geography.height) || 1;
      return remember(item, geography, {
        url: win.URL.createObjectURL(blob), partBox,
        // Budget the decoded pixels as well as the compressed bytes held.
        bytes: width * height * 4 + blob.size,
      });
    }

    /* A window's lines, fetched once for all the parts of its plate that
       ask for them. */
    async function linesOf(item, signal) {
      const address = url(item, 'geography');
      let job = linesHeld.get(address);
      if (!job) {
        stats.requests += 1;
        job = win.fetch(address).then(lines => {
          if (!lines.ok) throw new Error('The ground here could not be sharpened');
          return lines.json();
        });
        linesHeld.set(address, job);
        job.catch(() => linesHeld.delete(address));
        // The lines of the last few windows are enough to share.
        while (linesHeld.size > LINES_HELD) linesHeld.delete(linesHeld.keys().next().value);
      }
      const geography = await job;
      if (signal.aborted) throw new Error('replaced');
      return geography;
    }

    /* Where a part of a plate lies on the whole plate its lines are laid
       on, [x, y, width, height] in its pixels: the server's split of the
       window's fine cells, drawn `factor` pixels each. */
    function partFrame(geography, part) {
      const [column, row, count] = part;
      const factor = Number(geography.factor) || 1;
      const width = Number(geography.width) || 1, height = Number(geography.height) || 1;
      const [x0, x1] = partCells(Math.round(width / factor), column, count);
      const [y0, y1] = partCells(Math.round(height / factor), row, count);
      return [x0 * factor, y0 * factor, (x1 - x0) * factor, (y1 - y0) * factor];
    }

    /* On a curved map: where the window's pieces lie on the sheet and their
       lines, then each piece's picture. */
    async function loadCurved(item, signal) {
      stats.requests += 1;
      const lines = await win.fetch(url(item, 'geography'), { signal });
      if (!lines.ok) throw new Error('The ground here could not be sharpened');
      const geography = await lines.json();
      const pieces = [];
      let bytes = 0;
      try {
        for (const [index, piece] of (geography.pieces || []).entries()) {
          stats.requests += 1;
          const picture = await win.fetch(url(item, '', index), { signal });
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
      return remember(item, geography, { url: null, pieces, box, bytes });
    }

    function remember(item, geography, pictured) {
      const plateExtent = Array.isArray(geography.extent) && geography.extent.length === 4
        ? { north: geography.extent[0], south: geography.extent[1], west: geography.extent[2], east: geography.extent[3] }
        : cellExtent(item.bounds, host.simulationSize());
      // A part lies on its share of the whole plate's ground.
      let extent = plateExtent;
      if (pictured.partBox) {
        const [x, y, w, h] = pictured.partBox;
        const width = Number(geography.width) || 1, height = Number(geography.height) || 1;
        const lon = (plateExtent.east - plateExtent.west) / width;
        const lat = (plateExtent.north - plateExtent.south) / height;
        extent = { west: plateExtent.west + x * lon, east: plateExtent.west + (x + w) * lon,
          north: plateExtent.north - y * lat, south: plateExtent.north - (y + h) * lat };
      }
      const entry = {
        key: item.key, id: item.id, world: item.world, geography, extent, plateExtent, core: item.core,
        part: item.part || null,
        row: item.j, column: item.i,
        scale: Number(geography.scale) || item.scale, tileScale: item.scale, pixels: item.pixels,
        view: item.view, choices: item.choices, frame: item.frame || null,
        source: geography.source || 'downscale', name: geography.name || '', ...pictured,
      };
      cache.set(item.key, entry);
      cacheBytes += entry.bytes;
      stats.plates += 1;
      return entry;
    }

    /* One picture and its lines as one SVG, the picture an <image> beside
       its lines, so both share one transform. `core` ([x, y, width,
       height] in the picture's pixels, or on a curved sheet a polygon of
       [x, y] points) keeps the lines to the tile's own ground: the picture
       runs under its neighbours, the lines stop. */
    function rasterEdgeBleed(svg, image, frame, part) {
      const [column, row, count] = part;
      const east = column + 1 < count, south = row + 1 < count;
      if (!east && !south) return;
      const [x, y, width, height] = frame;
      const id = `map-sharpen-image-${++clipCount}`;
      image.setAttribute('id', id);
      const strips = [];
      // Repeat the edge texel under the original raster's antialias fringe.
      // The strip bites one raster pixel into the part so its edge blends
      // with the image. Ink still uses the unmodified part frame.
      for (const [right, bottom] of [[true, false], [false, true], [true, true]]) {
        if ((right && !east) || (bottom && !south)) continue;
        const strip = doc.createElementNS(SVG, 'svg');
        const left = right ? x + width - 1 : x;
        const top = bottom ? y + height - 1 : y;
        strip.setAttribute('x', String(left));
        strip.setAttribute('y', String(top));
        strip.setAttribute('viewBox', `${left} ${top} ${right ? 1 : width} ${bottom ? 1 : height}`);
        strip.setAttribute('preserveAspectRatio', 'none');
        strip.setAttribute('overflow', 'hidden');
        const copy = doc.createElementNS(SVG, 'use');
        copy.setAttribute('href', `#${id}`);
        strip.appendChild(copy);
        svg.appendChild(strip);
        strips.push({ strip, right, bottom });
      }
      svg.sharpenRasterEdges = strips;
    }

    async function pictureSvg(href, width, height, lines, rivers, places = [], core = null, frame = null, part = null) {
      const decoded = doc.createElement('img');
      decoded.src = href;
      if (decoded.decode) await decoded.decode();
      const svg = doc.createElementNS(SVG, 'svg');
      // A part of a plate shows its share of the whole plate (`frame`), its
      // lines the whole plate's, cut at the frame.
      const [x, y, w, h] = frame || [0, 0, width, height];
      svg.setAttribute('viewBox', `${x} ${y} ${w} ${h}`);
      svg.setAttribute('preserveAspectRatio', 'none');
      const image = doc.createElementNS(SVG, 'image');
      for (const [name, value] of [['href', href], ['x', String(x)], ['y', String(y)],
        ['width', String(w)], ['height', String(h)], ['preserveAspectRatio', 'none']]) {
        image.setAttribute(name, value);
      }
      if (part && frame) rasterEdgeBleed(svg, image, frame, part);
      svg.appendChild(image);
      let ink = svg;
      if (Array.isArray(core?.[0])) {
        clipCount += 1;
        const id = `map-sharpen-clip-${clipCount}`;
        const clip = doc.createElementNS(SVG, 'clipPath');
        clip.setAttribute('id', id);
        const shape = doc.createElementNS(SVG, 'polygon');
        shape.setAttribute('points', core.map(([x, y]) => `${x},${y}`).join(' '));
        clip.appendChild(shape);
        svg.appendChild(clip);
        ink = doc.createElementNS(SVG, 'g');
        ink.setAttribute('clip-path', `url(#${id})`);
        svg.appendChild(ink);
      } else if (core) {
        ink = doc.createElementNS(SVG, 'svg');
        const [x, y, w, h] = core;
        for (const [name, value] of [['x', x], ['y', y], ['width', w], ['height', h],
          ['viewBox', `${x} ${y} ${w} ${h}`], ['overflow', 'hidden']]) ink.setAttribute(name, String(value));
        svg.appendChild(ink);
      }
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
        ink.appendChild(line);
      }
      for (const place of places || []) svg.appendChild(placeMark(doc, place));
      return svg;
    }

    /* The Settlement plate's towns as an SVG of their own, laid over every
       plate: drawn in the plate's SVG, a name running over the tile's edge
       was cut off by the next tile's picture. Each town is drawn by the
       tile whose own ground holds it. */
    function labelsNode(entry) {
      const g = entry.geography;
      const core = coreBox(entry);
      const places = (g.places || []).filter(place => !core || (place.x >= core[0] && place.x < core[0] + core[2]
        && place.y >= core[1] && place.y < core[1] + core[3]));
      if (!places.length) return null;
      const width = Number(g.width) || 1;
      const height = Number(g.height) || 1;
      let labelHeight = height;
      let marks = places;
      if (entry.box) {
        // Coordinates in the geographic tile are rectangular. Put the
        // marks through the same projection as the ground and the routes.
        const [left, top, right, bottom] = entry.box;
        const projection = win.AtlasMapProjection;
        const extent = entry.plateExtent;
        const aspect = projection.describe(g.projection).aspect;
        labelHeight = width * (bottom - top) / ((right - left) * aspect);
        marks = places.flatMap(place => {
          const lon = extent.west + place.x / width * (extent.east - extent.west);
          const lat = extent.north - place.y / height * (extent.north - extent.south);
          const point = projection.toFraction(g.projection, lon - g.centre_lon, lat);
          if (!Number.isFinite(point?.x) || !Number.isFinite(point?.y)) return [];
          return [{ ...place, x: (point.x - left) / (right - left) * width,
            y: (point.y - top) / (bottom - top) * labelHeight }];
        });
      }
      const svg = doc.createElementNS(SVG, 'svg');
      svg.setAttribute('viewBox', `0 0 ${width} ${labelHeight}`);
      svg.setAttribute('preserveAspectRatio', 'none');
      svg.setAttribute('class', 'map-sharpen-places');
      for (const mark of marks) svg.appendChild(placeMark(doc, mark));
      return svg;
    }

    /* A curved piece's own ground: the tile's edges drawn through the
       projection into the piece's pixels, or null where the tile crosses
       the sheet's cut (its lines are then left whole). */
    function corePolygon(entry, piece) {
      const projection = win.AtlasMapProjection;
      const core = entry.core;
      if (!core || !projection?.activeToFraction) return null;
      const [a, b, c, d] = piece.box;
      const width = Number(piece.width) || 1, height = Number(piece.height) || 1;
      const steps = 16;
      const ring = [];
      for (let k = 0; k <= steps; k += 1) ring.push([core.west + (core.east - core.west) * k / steps, core.north]);
      for (let k = 0; k <= steps; k += 1) ring.push([core.east, core.north - (core.north - core.south) * k / steps]);
      for (let k = 0; k <= steps; k += 1) ring.push([core.east - (core.east - core.west) * k / steps, core.south]);
      for (let k = 0; k <= steps; k += 1) ring.push([core.west, core.south + (core.north - core.south) * k / steps]);
      const points = [];
      for (const [lon, lat] of ring) {
        const at = projection.activeToFraction(((lon + 540) % 360) - 180, lat);
        if (!Number.isFinite(at?.x) || !Number.isFinite(at?.y)) return null;
        points.push([(at.x - a) / (c - a) * width, (at.y - b) / (d - b) * height]);
      }
      // A ring that jumps across the sheet crosses its cut, as does one that
      // steps between faces a butterfly or the icosahedron has parted,
      // however narrow the gap between them.
      for (let k = 1; k < points.length; k += 1) {
        if (Math.abs(points[k][0] - points[k - 1][0]) > width * 0.5) return null;
        if (projection.activeTears?.(ring[k - 1][0], ring[k - 1][1], ring[k][0], ring[k][1])) return null;
      }
      return points;
    }

    /* A flat plate's own ground within its picture, in the picture's
       pixels: the tile less the cell it reaches under each neighbour. */
    function coreBox(entry) {
      const core = entry.core;
      const extent = entry.plateExtent || entry.extent;
      const width = Number(entry.geography.width) || 1, height = Number(entry.geography.height) || 1;
      if (!core || !(extent.east > extent.west) || !(extent.north > extent.south)) return null;
      const x0 = (Math.max(core.west, extent.west) - extent.west) / (extent.east - extent.west) * width;
      const x1 = (Math.min(core.east, extent.east) - extent.west) / (extent.east - extent.west) * width;
      const y0 = (extent.north - Math.min(core.north, extent.north)) / (extent.north - extent.south) * height;
      const y1 = (extent.north - Math.max(core.south, extent.south)) / (extent.north - extent.south) * height;
      return x1 > x0 && y1 > y0 ? [x0, y0, x1 - x0, y1 - y0] : null;
    }

    /* The plate, laid out at its size on the screen and scaled back down by
       the zoom, so the browser draws its lines at the screen's pixels
       (web/map-tiles.js lays its tiles out the same way). On a curved map
       it holds a piece for each part of the window on the sheet, each laid
       where it lies within the pieces' box. */
    async function plateNode(entry, rivers) {
      let node;
      if (entry.pieces) {
        node = doc.createElement('div');
        const [x0, y0, x1, y1] = entry.box;
        for (const piece of entry.pieces) {
          const svg = await pictureSvg(piece.url, Number(piece.width) || 1, Number(piece.height) || 1,
            piece.paths, rivers, [], entry.pieces.length === 1 ? corePolygon(entry, piece) : null);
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
          [], coreBox(entry), entry.partBox || null, entry.part);
      }
      node.setAttribute('class', 'map-sharpen-plate is-entering');
      node.dataset.source = entry.source;
      node.dataset.scale = String(entry.tileScale);
      node.dataset.view = entry.view;
      node.dataset.pixels = String(entry.pixels);
      node.dataset.row = String(entry.row);
      node.dataset.column = String(entry.column);
      if (entry.part) node.dataset.part = entry.part.join(',');
      return node;
    }

    /* Lay a plate where its ground is on the plate in the stage: by its
       latitude and longitude on the Stretched map (inside its frame on a
       framed sheet), by its pieces' box on a curved map's sheet. Laid out
       again for the zoom only once it has moved RELAYOUT since, or when
       `exact`, so a zoom gesture scales it rather than redrawing it. */
    function place(item, exact = false) {
      const plate = framed(host.currentPlate(), item.entry.frame);
      if (!plate) return;
      const entry = item.entry;
      let left, top, width, height;
      if (entry.box) {
        const [x0, y0, x1, y1] = entry.box;
        left = plate.left + x0 * plate.width;
        top = plate.top + y0 * plate.height;
        width = Math.max(1, (x1 - x0) * plate.width);
        height = Math.max(1, (y1 - y0) * plate.height);
      } else {
        const { north, south, west, east } = entry.extent;
        left = plate.left + (west + 180) / 360 * plate.width;
        top = plate.top + (90 - north) / 180 * plate.height;
        width = Math.max(1, (east - west) / 360 * plate.width);
        height = Math.max(1, (north - south) / 180 * plate.height);
      }
      const zoom = Math.max(0.1, Number(host.appState().mapZoom) || 1);
      const limit = LAYOUT_LIMIT / Math.max(width, height);
      const target = Math.min(zoom, limit);
      const laid = item.zoom || 0;
      const dpr = win.devicePixelRatio || 1;
      const box = `${left},${top},${width},${height},${dpr}`;
      if (!exact && laid && item.box === box && Math.max(target / laid, laid / target) < RELAYOUT) return;
      if (laid === target && item.box === box) return;
      item.zoom = target;
      item.box = box;
      // Layout rounds an absolute offset before the camera magnifies it.
      // Keep the origins of whole curved plates precise as well as parts.
      const style = { left: '0px', top: '0px', translate: `${left}px ${top}px`,
        width: `${width * target}px`, height: `${height * target}px`,
        transformOrigin: '0 0', transform: `scale(${1 / target})` };
      Object.assign(item.node.style, style);
      if (item.node.sharpenRasterEdges) {
        const [, , w, h] = entry.partBox;
        const bleedX = 2 * w / (width * zoom * dpr);
        const bleedY = 2 * h / (height * zoom * dpr);
        for (const { strip, right, bottom } of item.node.sharpenRasterEdges) {
          strip.setAttribute('width', String(right ? 1 + bleedX : w));
          strip.setAttribute('height', String(bottom ? 1 + bleedY : h));
        }
      }
      if (item.labels) {
        Object.assign(item.labels.style, style);
        fitLabels(item.labels, (Number(entry.geography.width) || 1) / (width * target));
      }
    }

    function placeAll(exact = false) {
      for (const item of drawn.values()) place(item, exact);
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

    /* Put a plate on screen, finer ones over coarser, fading in. */
    async function show(entry) {
      const rivers = riversShown(entry);
      let node;
      try {
        node = await plateNode(entry, rivers);
      } catch (_error) {
        const attempt = (failed.get(entry.key)?.count || 0) + 1;
        failed.set(entry.key, { count: attempt, at: now() });
        dropEntry(entry.key);
        stats.failed += 1;
        if (attempt < TRIES) win.setTimeout(refresh, RETRY_MS + 20);
        return false;
      }
      // The view may have moved on meanwhile.
      if (!active || drawn.has(entry.key) || !cache.has(entry.key) || !current?.wanted.has(entry.key)) return false;
      if (!ensureLayer()) return false;
      const item = { node, entry, zoom: 0, rivers, labels: labelsNode(entry) };
      // Coarser under finer, and within a refinement north to south and
      // west to east, so each tile fades in over its west and north
      // neighbours' reach under it. A tile's parts lie over its whole
      // plate, and the newest parts over any of another split.
      const order = child => [Number(child.dataset.scale), Number(child.dataset.row), Number(child.dataset.column),
        child.dataset.part ? 1 : 0];
      const mine = [entry.tileScale, entry.row, entry.column, entry.part ? 1 : 0];
      const after = (a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2] || a[3] - b[3];
      const above = [...layer.children].find(child => child.classList.contains('map-sharpen-places')
        || after(order(child), mine) > 0);
      layer.insertBefore(node, above || null);
      if (item.labels) layer.appendChild(item.labels);
      drawn.set(entry.key, item);
      if (entry.shown) stats.reused += 1;
      entry.shown = true;
      place(item, true);
      frame(() => node.classList.remove('is-entering'));
      return true;
    }

    /* What the screen should hold for the view: every tile held at the
       refinement it wants; where one is missing, the finest ground held
       under it: the next finer tiles inside it when all are held (zooming
       out), else the nearest coarser tile holding its middle. */
    function compose(p) {
      const wanted = new Map();
      const flat = !p.lens;
      const tiles = tilesFor(p.seen, p.scale, p.size, { flat, split: p.split });
      let missing = 0;
      const finer = SCALES.find(scale => scale > p.scale);
      const coarser = SCALES.filter(scale => scale < p.scale).reverse();
      for (const tile of tiles) {
        const own = widest(want(p.base, tile, MIN_PIXELS).id);
        if (own) {
          wanted.set(own.key, own);
          continue;
        }
        missing += 1;
        // The parts held at another split stand in, over the whole tile's
        // plate or the ground below where they hold only some of it.
        const others = flat ? otherSplits(p.base, tile, p.size) : { parts: [], covered: false };
        for (const part of others.parts) wanted.set(part.key, part);
        if (others.covered) continue;
        const whole = tile.part ? widest(want(p.base, { ...tile, part: null }, MIN_PIXELS).id) : null;
        if (whole) {
          wanted.set(whole.key, whole);
          continue;
        }
        // The finer tiles inside it (zooming out), each held whole or in
        // parts: those held show over the coarser ground below, so a zoom
        // out of plates held only in parts never drops to the sheet.
        const children = finer ? tilesFor(tile.core, finer, p.size, { flat }) : [];
        let covered = children.length > 0;
        for (const child of children) {
          const whole = held(p.base, child);
          const parts = whole ? { parts: [whole], covered: true }
            : flat ? otherSplits(p.base, child, p.size) : { parts: [], covered: false };
          for (const part of parts.parts) wanted.set(part.key, part);
          covered &&= parts.covered;
        }
        if (covered) continue;
        const middle = { north: (tile.core.north + tile.core.south) / 2, south: (tile.core.north + tile.core.south) / 2,
          west: (tile.core.west + tile.core.east) / 2, east: (tile.core.west + tile.core.east) / 2 };
        for (const scale of coarser) {
          const parent = tilesFor(middle, scale, p.size, { flat })[0];
          const under = parent && held(p.base, parent);
          if (under) { wanted.set(under.key, under); break; }
        }
      }
      // Ground on screen finer than the view now wants stays while it is in
      // view: let go at once, a zoom out past a step dropped what it had
      // shown to the coarser ground or the saved sheet under it, and a zoom
      // about a step's edge flickered between sharp and blurry (Delta V16
      // tester). Two steps finer while the view's own tiles are coming; one
      // once they are all held, so a long zoom out does not hold every plate
      // it passed. Not the plates' budget: a Retina view's plates and the
      // ring fetched round it fill it, and over it the finer ground on
      // screen was swapped for the coarser the moment that came in, a sharp
      // view turning blurry at rest (Delta V16 tester). trim() never lets a
      // plate on screen go, so the budget is over by those plates at most.
      const uncovered = tiles.some(tile => {
        const entry = held(p.base, tile);
        return !entry || !drawn.has(entry.key) || heldPixels(entry, tile) * PIXEL_SLACK < p.pixels;
      });
      for (const [key, item] of drawn) {
        const entry = item.entry;
        if (wanted.has(key) || !sameGround(entry, p.base) || !overlapsView(entry.core, p.seen)) continue;
        const finer = entry.tileScale > p.scale && entry.tileScale <= p.scale * 2;
        // Keep a decoded predecessor until its replacement is drawn. Do
        // not hold tiles from a former style, projection or revision.
        if (uncovered || finer) wanted.set(key, entry);
      }
      current = { plan: p, wanted, tiles, missing };
      const fresh = [...wanted.values()].filter(entry => !drawn.has(entry.key));
      const stale = [...drawn].filter(([key, item]) => !wanted.has(key) || item.rivers !== riversShown(item.entry))
        .map(([key]) => key);
      // Another map, or nothing to show: the old plates go at once. Ground
      // under tiles still to come goes once they have faded in over it.
      const otherView = [...drawn.values()].some(item => item.entry.view !== p.view
        || item.entry.choices !== p.choices);
      if (!fresh.length || otherView || !wanted.size) {
        for (const key of stale) retire(key, !otherView && wanted.size > 0);
        // Plates let go may be what held the budget over.
        if (stale.length) trim();
      }
      const shows = fresh.sort((a, b) => a.tileScale - b.tileScale).map(entry => show(entry));
      if (shows.length) {
        Promise.all(shows).then(() => {
          for (const key of stale) if (!current?.wanted.has(key)) retire(key, true);
          trim();
          report();
          if (current?.plan === p && uncovered) refresh();
        });
      }
      report();
      return { tiles, missing };
    }

    /* The status for what is on screen now. */
    function report() {
      if (!current) return;
      const { plan: p, tiles } = current;
      let ready = 0;
      let middle = null;
      for (const tile of tiles) {
        const entry = held(p.base, tile);
        // A part counts once its own plate is shown, unless it cannot come.
        const own = entry && (!tile.part || entry.part)
          && heldPixels(entry, tile) * PIXEL_SLACK >= p.pixels;
        if (own && drawn.has(entry.key)) {
          ready += 1;
          middle ||= entry;
        }
      }
      const shownAny = middle || [...drawn.values()].sort((a, b) => b.entry.tileScale - a.entry.tileScale)[0]?.entry;
      if (ready === tiles.length && tiles.length) {
        if (restedAt) {
          stats.detailMs = Math.round(now() - restedAt);
          stats.firstMs ||= stats.detailMs;
          restedAt = 0;
        }
        setStatus('sharp', '', middle);
        return;
      }
      if (ready && restedAt && !stats.firstMs) stats.firstMs = Math.round(now() - restedAt);
      // Every tile still missing could not be drawn after its tries and
      // nothing is on its way: what is on screen is all this view will
      // show, and the line says part of it could not be sharpened. A tile
      // waiting for its second try is still coming.
      const lost = tiles.filter(tile => gaveUp(want(p.base, tile, p.pixels).key)).length;
      const waiting = [...pending.values()].some(job => job.visible);
      if (lost && ready + lost === tiles.length && !waiting) {
        if (shownAny) setStatus('sharp', 'failed', middle || shownAny, lost);
        else setStatus('unavailable', 'failed', null, lost);
        return;
      }
      setStatus('loading', '', shownAny || null, lost);
    }

    function cancel(key) {
      const job = pending.get(key);
      if (!job) return;
      job.controller.abort();
      pending.delete(key);
      stats.cancelled += 1;
    }

    function cancelAll() {
      for (const key of [...pending.keys()]) cancel(key);
      queue = [];
    }

    /* Start fetches: the view's two at a time, then one ahead of it. */
    function pump() {
      const visible = [...pending.values()].filter(job => job.visible).length;
      let room = CONCURRENCY - visible;
      while (room > 0 && queue.length && queue[0].visible) {
        start(queue.shift());
        room -= 1;
      }
      if (!pending.size && queue.length) start(queue.shift());
    }

    function start(item) {
      if (pending.has(item.key) || cache.has(item.key)) { pump(); return; }
      const controller = new win.AbortController();
      pending.set(item.key, { controller, id: item.id, visible: Boolean(item.visible) });
      if (!item.visible) stats.ahead += 1;
      let gaveUp = false;
      const clock = win.setTimeout(() => {
        gaveUp = true;
        controller.abort();
      }, GIVE_UP_MS);
      load(item, controller.signal).then(() => {
        win.clearTimeout(clock);
        if (pending.get(item.key)?.controller !== controller) return;
        pending.delete(item.key);
        refresh();
        trim(item.key);
      }).catch(() => {
        win.clearTimeout(clock);
        if (controller.signal.aborted && !gaveUp) return;
        if (pending.get(item.key)?.controller === controller) pending.delete(item.key);
        const count = (failed.get(item.key)?.count || 0) + 1;
        failed.set(item.key, { count, at: now() });
        stats.failed += 1;
        refresh();
        // Asked for again once its wait is over, if the view still wants it.
        if (count < TRIES) win.setTimeout(refresh, RETRY_MS + 20);
      });
    }

    /* A tile came, or failed: the screen and the queue again. */
    function refresh() {
      if (!active) return;
      work(resting());
    }

    function resting() {
      const app = host.appState();
      return now() - lastMove >= SETTLE_MS - 5 && !app.isPanning && !app.zoomDrag;
    }

    function cameraKey(view) {
      const app = host.appState();
      const fit = host.plateRectOnScreen();
      const lens = curvedLens();
      return [host.worldId(), view, app.mapZoom, fit?.left, fit?.top, fit?.width, fit?.height,
        lens?.id, lens?.centre].join('|');
    }

    function nativeCompleted(event) {
      const app = host.appState();
      const { view, zoom } = event.detail || {};
      if (view !== app.activeLayer || zoom !== app.mapZoom) return;
      nativeCamera = cameraKey(view);
      if (enabled && status.reason === NATIVE_REASON) refresh();
    }

    function holdForNative(p) {
      cancelAll();
      current = null;
      const app = host.appState();
      const drawing = app.mapViewportDrawing;
      const plate = host.plateRectOnScreen();
      const dpr = Math.max(1, win.devicePixelRatio || 1);
      const camera = cameraKey(p.view);
      if (nativeWait?.camera !== camera) nativeWait = { camera, since: now() };
      const sameCamera = nativeCamera === camera && drawing?.view === p.view;
      const density = plate ? Number(drawing?.width) / (plate.width * dpr) : 0;
      // Only a fully published native batch owns these screen pixels.
      if (sameCamera && density >= NATIVE_DENSITY) {
        hide('unavailable', NATIVE_REASON);
        return;
      }
      const held = [...drawn.values()].find(item => sameGround(item.entry, p.base));
      for (const [key, item] of drawn) {
        if (!sameGround(item.entry, p.base)) retire(key);
      }
      placeAll(true);
      if (sameCamera || app.mapTilesLost || now() - nativeWait.since >= GIVE_UP_MS) {
        // The native batch was too sparse or did not arrive. Keep the held
        // view without promising another impossible sharp raster.
        setStatus('unavailable', NATIVE_REASON, held?.entry);
      } else {
        setStatus('loading', NATIVE_REASON, held?.entry);
      }
    }

    /* Choose the tiles again. `resting`: the map has stopped, so fetch
       everything the view wants and the tiles ahead of it; moving, fetch
       only while the zoom is slow, and show what is held. */
    function work(resting) {
      const p = plan();
      if (p.reason === NATIVE_REASON) {
        cancelAll();
        holdForNative(p);
        return;
      }
      nativeWait = null;
      if (!p.scale) {
        cancelAll();
        if (drawn.size || status.state !== (p.reason === 'off' ? 'off' : 'unavailable') || status.reason !== p.reason) {
          hide(p.reason === 'off' ? 'off' : 'unavailable', p.reason);
        }
        return;
      }
      const zoom = Number(host.appState().mapZoom) || 1;
      const passing = !resting && lastZoom && Math.max(zoom / lastZoom, lastZoom / zoom) > PASSING_ZOOM;
      lastZoom = zoom;
      const { tiles, missing } = compose(p);
      if (resting) placeAll(true);
      if (passing) return;
      const asked = (tile, visible) => {
        const item = want(p.base, tile, p.pixels);
        const entry = held(p.base, tile);
        const enough = (!tile.part || entry?.part)
          && heldPixels(entry, tile) * PIXEL_SLACK >= p.pixels;
        return enough || failedNow(item.key) ? null : { ...item, visible };
      };
      const placeOf = tile => `${tile.i},${tile.j},${tile.part || ''}`;
      const next = [...quickTiles(p, placeOf), ...tiles.map(tile => asked(tile, true)).filter(Boolean)];
      const restKey = tiles.map(tile => `${tile.scale},${placeOf(tile)}`).join(';');
      if (resting && missing && restKey !== lastRest) {
        restedAt = now();
        stats.firstMs = 0;
      }
      if (resting) lastRest = restKey;
      // Ahead only with room in the budget: tiles fetched ahead into a
      // full one would push each other out and be fetched again.
      if (resting && cacheBytes < CACHE_BYTES * 0.75) {
        // Ahead: the finer tiles under the middle of the view, then the
        // ring round it, nearest first.
        const ahead = [];
        const finer = SCALES.find(scale => scale > p.scale);
        if (finer) {
          const middle = { north: (p.seen.north + p.seen.south) / 2, south: (p.seen.north + p.seen.south) / 2,
            west: (p.seen.west + p.seen.east) / 2, east: (p.seen.west + p.seen.east) / 2 };
          for (const tile of tilesFor(middle, finer, p.size, { flat: !p.lens, ring: 1 }).slice(0, 4)) {
            ahead.push(asked(tile, false));
          }
        }
        const seen = new Set(tiles.map(placeOf));
        for (const tile of tilesFor(p.seen, p.scale, p.size, { flat: !p.lens, ring: 1, split: p.split })) {
          if (!seen.has(placeOf(tile))) ahead.push(asked(tile, false));
        }
        next.push(...ahead.filter(Boolean).slice(0, AHEAD));
      }
      // Anything asked for that this view and the ring round it no longer
      // want goes; one of them at another width is let finish.
      const near = new Set(tilesFor(p.seen, p.scale, p.size, { flat: !p.lens, ring: 1, split: p.split })
        .map(tile => want(p.base, tile, p.pixels).id));
      for (const item of next) near.add(item.id);
      const visibleIds = new Set(next.filter(item => item.visible).map(item => item.id));
      for (const [key, job] of [...pending]) {
        if (near.has(job.id)) job.visible = visibleIds.has(job.id);
        else if (job.visible || resting) cancel(key);
      }
      const asking = new Set([...pending.values()].map(job => job.id));
      queue = next.filter(item => !asking.has(item.id));
      pump();
    }

    /* The coarser first step (plan `quick`) for the view's tiles that have
       nothing on screen or held, coarser or finer, to stand in while they
       come: asked for before them, once for each coarser tile. */
    function quickTiles(p, placeOf) {
      if (!p.quick) return [];
      const flat = !p.lens;
      const asked = new Map();
      for (const tile of current?.tiles || []) {
        if (held(p.base, tile)) continue;
        const middle = { north: (tile.core.north + tile.core.south) / 2, south: (tile.core.north + tile.core.south) / 2,
          west: (tile.core.west + tile.core.east) / 2, east: (tile.core.west + tile.core.east) / 2 };
        const standIn = [...current.wanted.values()].some(entry => entry.core && overlapsView(entry.core, middle));
        if (standIn) continue;
        const parent = tilesFor(middle, p.quick.scale, p.size, { flat })[0];
        if (!parent || asked.has(placeOf(parent))) continue;
        const item = want(p.base, parent, p.quick.pixels);
        if (held(p.base, parent) || failedNow(item.key)) continue;
        asked.set(placeOf(parent), { ...item, visible: true });
      }
      return [...asked.values()];
    }

    function tick() {
      timer = null;
      const still = resting();
      work(still);
      if (!still || (status.state === 'loading' && status.reason === NATIVE_REASON)) {
        timer = win.setTimeout(tick, SETTLE_MS);
      }
    }

    /* Every change of the stage: the plates follow the pan and zoom at
       once, and the tiles are chosen again soon. */
    function sync() {
      if (!active) return;
      if (host.worldId() !== shownWorld) {
        // Another world, or this one rebuilt into a new folder: start over.
        cancelAll();
        hide(enabled ? 'unavailable' : 'off');
        clearCache();
        shownWorld = host.worldId();
      }
      placeAll();
      if (!enabled) {
        cancelAll();
        if (timer) { win.clearTimeout(timer); timer = null; }
        if (status.state !== 'off' || drawn.size) hide('off');
        return;
      }
      lastMove = now();
      // Zoomed back out, or onto another map, the plates go at once.
      const view = host.appState().activeLayer;
      if (drawn.size && [...drawn.values()].some(item => item.entry.view !== view)) work(false);
      if (!timer) timer = win.setTimeout(tick, SETTLE_MS);
    }

    /* Whether this view is being sharpened (or would be once it settles):
       the real-detail card then has nothing to offer. */
    function handles() {
      const p = active ? plan() : null;
      return Boolean(p?.scale || p?.reason === NATIVE_REASON);
    }

    function reason() {
      return plan().reason || '';
    }

    /* Whether the map is at rest with nothing asked for on screen: what is
       on screen is what this view will show. Tiles fetched ahead of the
       view do not count. */
    function settled() {
      return Boolean(active && !timer && ![...pending.values()].some(job => job.visible)
        && !(queue[0]?.visible));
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
      doc.addEventListener?.('cartovox:map-native-tiles-drawn', nativeCompleted);
      sync();
    }

    function dispose() {
      if (!active) return;
      active = false;
      doc.removeEventListener?.('cartovox:map-native-tiles-drawn', nativeCompleted);
      cancelAll();
      if (timer) { win.clearTimeout(timer); timer = null; }
      hide('off');
      clearCache();
      layer?.remove();
      layer = null;
    }

    return Object.freeze({
      init, dispose, sync, handles, reason, settled, setEnabled, deepens,
      enabled: () => enabled,
      status: () => ({ ...status }),
      stats: () => ({ ...stats, cachedPlates: cache.size, cachedBytes: cacheBytes, shown: drawn.size,
        pending: pending.size }),
    });
  }

  return { create, settlementPlaces, clearOfMarks, wantedScale, tileCells, tilesFor, tilePixels, cellExtent, contains, partCells,
    MAX_PIXELS, MAX_PARTS, STORE_KEY, STYLE_MAX_PIXELS, stylePixels,
    CACHE_BYTES, TILE_FINE, SCALES, VIEWS };
}));
