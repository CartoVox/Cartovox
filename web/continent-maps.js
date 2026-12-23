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
   author zooms, the coast as vectors, the world's places and rivers
   projected through the frame (map-projection-laea.js), and the
   continent's own realm, state and county borders and its roads, railways
   and sea lanes laid on its fine ground (…/continent-overlays `settled`,
   world/continent_peoples.py), shown by the Borders and Roads switches.
   A click reads the fine cell into the cell inspector. The layer browser
   still chooses the view: views the continent cannot draw yet are greyed
   out. Esc, or World in the switch, goes back to the world exactly as it
   was: the world map is never touched while a continent is open.

   The continent's names (phase C6) are drawn over it by
   continent-labels.js, tile by tile at the label zoom the screen is at; the
   Labels switch in the bar hides them, Places its towns and landmarks. A
   double-click on a name opens its card (continent-gazetteer.js markup, from
   GET …/continents/{n}/feature?id=); Find searches the continent's names
   (…/features?q=) and flies to one; Focus on a region's, range's or
   valley's card frames it, dims the rest and opens its summary
   (…/focus?id=) beside it. Esc leaves the focus, then the card, then the
   continent.

   A region map (world/region_views.py) opens in the same viewer from its
   own routes (…/region-view, region-tile, region-cell, region-overlays):
   the subject of `open` is a continent's number or a region's id and
   detail level. A region's own places, divisions and roads (phase R4) come
   from …/region-maps/{id}/labels, places, roads, features and feature,
   drawn and carded like a continent's names; Plan this settlement on a
   region place opens Settlement Studio on the region's ground. A region
   world's region is its home map: opening the world
   opens it (openHome), "Planet" in the scope switch shows the host planet,
   and a chip on the planet's map goes back to the region.

   A disc world's region (docs/design/disc-worlds.md; the view's `disc`) is
   the world itself: its hidden globe is never offered (no "Show the
   planet", Esc stays on the disc, no projection but its own plane), and a
   reading says how far from the hub a place is and its bearing.

   The living world rides over the map (continent-weather.js): the Weather
   panel's year played on the map's frame with its storms, the Satellite
   look's clouds and night side, and the weather year's day in a reading and
   on a place's card.

   Loads with the World workspace, not at Library start. */
(function attachAtlasContinentMaps(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasContinentMaps = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function continentMapsModule() {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  const measure = (kind, value, digits, options = {}) => Units.format(kind, value, { digits, ...options });
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-US's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const SEASON_LABELS = Object.freeze({
    midwinter: 'Midwinter', spring: 'Spring', midsummer: 'Midsummer', autumn: 'Autumn',
  });
  const STATUS_LABELS = Object.freeze({
    not_generated: 'Not generated',
    building: 'Building…',
    partial: 'Partly generated',
    generated: 'Generated',
    out_of_date: 'Out of date',
  });
  /* A flight to a found place, in ms (none with reduced motion). */
  const FLIGHT_MS = 420;
  // How much closer Tools > Close-up brings the spot clicked on this map.
  const CLOSE_UP_ZOOM = 4;
  // A map opened from the World map dives in from where the World map
  // shows it, over this long; from this much further out than its fit
  // when the World map does not show it.
  const DIVE_MS = 760;
  // The Compare divider's line keeps this far from the bar and the dock.
  const SWIPE_CLEAR_PX = 6;
  const DIVE_FROM = 0.55;
  const DIVE_WAIT_MS = 1500;
  // Tiles still coming this long after a move: the map says it is drawing.
  const DRAWING_AFTER_MS = 600;
  const UNAVAILABLE = 'Not on continent maps yet';
  /* The World map's vector sheet: Export › Large map (SVG or PDF) here. */
  const VECTOR_SHEET = 'vector_sheet';
  /* The world's landmarks drawn on a region map; its settlements are the
     region's own names (R4, world/region_gazetteer.py). */
  // A built city's outline shows once it is this many screen pixels across;
  // its main streets, docks and bridges from the second, its quarters' names
  // once a quarter is the third.
  const CITY_OUTLINE_PX = 14;
  const CITY_STREETS_PX = 48;
  const CITY_QUARTER_NAME_PX = 90;
  /* A built city in the map's look (world/map_appearance.py MAP_STYLES): sepia
     ink on the paper looks, light lines on the dark ones, the plan's own
     browns elsewhere. `quarters` tints a quarter by what it is. */
  const CITY_PAPER_LOOKS = new Set(['parchment', 'paper', 'vintage', 'ink_wash', 'fantasy', 'illustrated', 'classic',
    'woodcut', 'watercolour', 'portolan', 'admiralty']);
  const CITY_DARK_LOOKS = new Set(['satellite', 'night', 'dusk', 'ember', 'aurora', 'blueprint']);
  const CITY_INKS = Object.freeze({
    plan: { built: 'rgba(186, 150, 112, 0.28)', edge: 'rgba(70, 54, 38, 0.85)', wall: 'rgba(92, 78, 60, 0.95)',
      high: 'rgba(250, 238, 214, 0.95)', main: 'rgba(240, 226, 198, 0.9)', casing: 'rgba(92, 72, 50, 0.7)',
      dock: 'rgba(84, 92, 104, 0.95)', bridge: 'rgba(70, 54, 38, 0.95)', name: 'rgba(58, 44, 30, 0.95)',
      halo: 'rgba(250, 244, 230, 0.8)',
      quarters: { docks: 'rgba(132, 150, 170, 0.3)', warehouse: 'rgba(150, 140, 124, 0.3)',
        wealthy: 'rgba(196, 160, 120, 0.3)', temple: 'rgba(206, 184, 140, 0.32)', castle: 'rgba(120, 104, 86, 0.38)',
        'old-town': 'rgba(176, 124, 92, 0.34)', market: 'rgba(214, 180, 120, 0.32)', suburb: 'rgba(200, 186, 150, 0.2)',
        slum: 'rgba(160, 130, 100, 0.26)', industry: 'rgba(130, 120, 110, 0.3)' } },
    paper: { built: 'rgba(150, 110, 70, 0.2)', edge: 'rgba(74, 53, 35, 0.9)', wall: 'rgba(59, 42, 26, 0.95)',
      high: 'rgba(107, 74, 46, 0.95)', main: 'rgba(107, 74, 46, 0.75)', casing: null,
      dock: 'rgba(74, 53, 35, 0.95)', bridge: 'rgba(59, 42, 26, 0.95)', name: 'rgba(74, 53, 35, 0.95)',
      halo: 'rgba(240, 228, 200, 0.75)',
      quarters: { docks: 'rgba(110, 120, 120, 0.18)', 'old-town': 'rgba(140, 90, 50, 0.22)',
        castle: 'rgba(90, 60, 36, 0.28)', temple: 'rgba(150, 110, 70, 0.22)', wealthy: 'rgba(150, 110, 70, 0.2)' } },
    dark: { built: 'rgba(255, 214, 150, 0.16)', edge: 'rgba(255, 228, 184, 0.8)', wall: 'rgba(250, 244, 230, 0.95)',
      high: 'rgba(255, 236, 200, 0.95)', main: 'rgba(255, 226, 180, 0.75)', casing: null,
      dock: 'rgba(170, 210, 236, 0.95)', bridge: 'rgba(250, 244, 230, 0.95)', name: 'rgba(250, 244, 230, 0.95)',
      halo: 'rgba(8, 12, 20, 0.8)',
      quarters: { docks: 'rgba(140, 190, 230, 0.2)', 'old-town': 'rgba(255, 200, 130, 0.24)',
        castle: 'rgba(255, 240, 210, 0.26)', market: 'rgba(255, 210, 140, 0.22)' } },
  });
  const PLACE_RANKS = Object.freeze({
    wonders: 2, passes: 2, volcanoes: 3, active_volcanoes: 3, caves: 3, hot_springs: 3,
  });
  /* A region's roads by rank: line width, dash and the zoom (times the
     whole region's) they show from. */
  const ROAD_STYLES = Object.freeze({
    main_road: { width: 2.2, dash: [], zoom: 1 },
    road: { width: 1.4, dash: [], zoom: 2 },
    track: { width: 1, dash: [4, 3], zoom: 4 },
  });
  // A region's roads at its whole zoom: this share of their width and ink.
  const ROAD_FIT_WEIGHT = 0.55;
  // Matches continent_views.OVERLAY_VIEW_PX, which assigns reach visibility.
  const RIVER_REFERENCE_PX = 1400;
  const REGION_ROAD_MIN_PX = 18;
  /* A continent's routes laid on its fine ground (phase C6,
     world/continent_peoples.py): the world's road ranks, its railways and
     sea lanes, all of them from the whole continent's view. */
  const ROUTE_STYLES = Object.freeze({
    trunk: { width: 2.2, dash: [], ink: 'rgba(120, 82, 44, 0.85)' },
    spur: { width: 1.4, dash: [], ink: 'rgba(120, 82, 44, 0.85)' },
    track: { width: 1, dash: [4, 3], ink: 'rgba(120, 82, 44, 0.85)' },
    railway: { width: 1.6, dash: [6, 2], ink: 'rgba(52, 52, 58, 0.9)' },
    sea_lane: { width: 1.2, dash: [5, 4], ink: 'rgba(58, 130, 168, 0.85)' },
  });
  /* A continent's borders by level, and the zoom (times the whole
     continent's) a level shows from; its river crossings show from
     CROSSING_ZOOM. */
  const BORDER_STYLES = Object.freeze({
    county: { width: 0.6, dash: [1.5, 2.5], zoom: 2 },
    state: { width: 0.9, dash: [3, 3], zoom: 1 },
    realm: { width: 1.3, dash: [5, 3], zoom: 1 },
  });
  const CROSSING_ZOOM = 4;
  /* Sharpen as I zoom on a continent: a Standard cell this many screen
     pixels wide reads as coarse (web/map-sharpen.js CELL_PX less one), and
     the map is at rest once it has not moved for this long. */
  const DETAIL_CELL_PX = 4;
  const DETAIL_SETTLE_MS = 700;
  /* Taking over from the World map where Sharpen as I zoom
     (web/map-sharpen.js) stops gaining detail over a built continent: there
     it draws the continent's own picture (world/sharpen_window.py), each
     of the continent's cells with at most HANDOFF_CONTINENT_CELL_PX pixels
     (its MAX_CELL_PX), so once a continent cell is that wide on screen the
     World map only magnifies it, while the continent's own map goes on
     drawing its ground at the pixels. That zoom depends on the continent's
     cells and latitude (52 pixels a World cell on the sandbox's continent
     of 6.65 km cells at 48 S); it is looked for from HANDOFF_CELL_PX, where
     the 16x refinement starts, and taken at HANDOFF_LATEST_CELL_PX (where
     the 32x one starts) if the continent's description has not come. The
     map fades in at once (and out on the way back) over this long, laid
     into the World map's projection by a mesh of cells about
     HANDOFF_MESH_PX wide with the World map showing through until its
     tiles are in, and then eases into its own projection over
     HANDOFF_RELAX_MS; zoomed out this much past where it took over, the
     World map takes over again. The continent's description is read ahead
     from HANDOFF_AHEAD of the zoom, however the World map is zoomed. */
  const HANDOFF_CELL_PX = 40;
  const HANDOFF_CONTINENT_CELL_PX = 8;
  const HANDOFF_LATEST_CELL_PX = 80;
  const HANDOFF_FADE_MS = 220;
  const HANDOFF_RELAX_MS = 420;
  const HANDOFF_MESH_PX = 120;
  const HANDOFF_BACK = 1.15;
  const HANDOFF_AHEAD = 0.1;
  // ... and the middle tiles it takes over with from this share of it.
  const HANDOFF_WARM = 0.5;
  const HANDOFF_WARM_TILES = 4;
  /* The tile pictures a map holds (each a 512-pixel square, about a
     megabyte decoded) and fetches at once; a tile asked for and then off
     the view this long is let go, its fetch stopped; a tile that failed is
     asked for again after this long, up to TILE_TRIES in all. */
  const TILES_HELD = 192;
  const TILES_AT_ONCE = 4;
  const TILE_LET_GO_MS = 250;
  const TILE_RETRY_MS = 4000;
  const TILE_TRIES = 2;
  // The coasts' vectors held, tile by tile.
  const COASTS_HELD = 600;
  /* A level that comes fades in over what stood in for it, over this long. */
  const TILE_FADE_MS = 180;
  /* Resting this long, the map fetches ahead: the tiles round the view and
     the next level's under its middle, this many at most. */
  const AHEAD_AFTER_MS = 260;
  // A tool's picture warped onto a projection sheet: this many pixels along
  // its longer side, drawn once and scaled with the sheet.
  const SHEET_WARP_PX = 720;
  const AHEAD_TILES = 12;
  // Tiles fetched ahead take at most this many of the fetches at once, and
  // are asked for at priorities from AHEAD_PRIORITY (after every tile in view).
  const AHEAD_AT_ONCE = 2;
  const AHEAD_PRIORITY = 1000;
  /* Moving, the tiles are drawn with quicker smoothing until the map has
     rested this long. */
  const MOVING_MS = 150;
  // While the map moves, the names and lines are held on their own layer
  // and laid out again once it has been scaled past this either way, or an
  // edge of it has come this share of the view in from the view's edge.
  const OVER_SCALE_LIMIT = 1.45;
  const OVER_EDGE = 0.06;
  /* The held layer reaches this share of the view past each of its edges,
     so a drag of up to about half a screen never lays it out again (at the
     view's size it was laid out again some 80 px into a drag, mid-pan). Its
     backing is at most OVER_MAX_PIXELS device pixels: past that it is laid
     out at fewer pixels than the screen's while it moves (at rest the map
     draws it on its own canvas, at the screen's). */
  const OVER_MARGIN = 0.5;
  const OVER_MAX_PIXELS = 16 * 1024 * 1024;
  /* Held, the names and marks keep their screen size (each lettered once
     and set down every frame where its place has moved), and the lines are
     laid out again once scaled past LINE_DRIFT, so their widths stay within
     12% of their width at rest, as often as LINE_BUDGET times the last
     layout's own time allows (a quarter of the frames' time at most). */
  const LINE_DRIFT = 1.12;
  const LINE_BUDGET = 3;
  /* While a finer-detail job runs, how often the map looks for tiles it
     has finished. */
  const DETAIL_WATCH_MS = 2500;
  // How often a map being brought up to date is read again (followUpdate).
  const UPDATE_WATCH_MS = 2000;

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[ch]);
  }

  function grouped(value, digits = 0) {
    return localeNumber(Number(value), {
      minimumFractionDigits: digits, maximumFractionDigits: digits, signDisplay: 'negative',
    });
  }

  function areaText(km2) {
    const value = Number(km2) || 0;
    return value >= 1e6 ? measure('million-area-km2', value / 1e6, 1, { fixed: true })
      : measure('area-km2', value, 0);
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

  /* What a card says about one continent, from the listing; `building`
     while its map's job runs, which the listing does not know of. */
  function cardModel(row, building = false) {
    const standard = row?.levels?.standard || {};
    const status = building ? 'building' : String(row?.status || 'not_generated');
    const measured = standard.measured || null;
    const estimate = standard.estimate || {};
    const facts = [
      { label: t('Area'), value: areaText(row?.area_km2) },
      { label: t('Detail'), value: standard.tile_count === 1
        ? t('{cell} cells · 1 tile', { cell: measure('distance-km', standard.cell_km || 0, 2) })
        : t('{cell} cells · {tiles} tiles', {
          cell: measure('distance-km', standard.cell_km || 0, 2), tiles: grouped(standard.tile_count || 0) }) },
    ];
    const forecast = standard.cost;
    const cost = globalThis.AtlasJobCosts?.text(forecast, forecast?.fits === false ? 'error' : 'text');
    if (measured && status !== 'not_generated' && status !== 'building') {
      facts.push({ label: t('On disk'), value: bytesText(measured.disk_bytes) });
      if (cost && status !== 'generated') facts.push({ label: t('Estimate'), value: cost });
    } else {
      facts.push({ label: t('Estimate'), value: t('{size} on disk. {cost}', {
        size: bytesText(estimate.disk_bytes), cost: cost || secondsText(estimate.seconds) }) });
    }
    const name = row?.name || t('Continent {number}', { number: row?.number });
    const actions = [];
    if (status === 'generated' || status === 'out_of_date') {
      actions.push({ action: 'open', label: t('Open'),
        tip: t('Open the continent map of {name}', { name }), primary: true });
    }
    if (status === 'not_generated') actions.push({ action: 'generate', label: t('Generate'),
        tip: t('Build a detailed map of this continent.'), primary: true });
    if (status === 'partial') actions.push({ action: 'generate', label: t('Finish generating'),
        tip: t('Build the missing tiles of this continent map.'), primary: true });
    if (status === 'out_of_date') actions.push({ action: 'generate', label: t('Update'),
        tip: t('Rebuild this continent map with the latest world changes.'), primary: false });
    // Its Fine and Finest tiles, built where the author zoomed in
    // (world/continent_detail.py): what they take, and freeing them.
    const detail = row?.detail || null;
    if (detail && Number(detail.disk_bytes) > 0) {
      facts.push({ label: t('Finer detail'), value: t('{size} of {budget}', {
        size: bytesText(detail.disk_bytes), budget: bytesText(detail.budget_bytes) }) });
      actions.push({ action: 'free-detail', label: t('Free finer detail'),
        tip: t('Remove the finer tiles and keep the standard map.'), primary: false });
    }
    if (status !== 'not_generated' && status !== 'building') actions.push({ action: 'delete', label: t('Delete'),
        tip: t('Move this continent map to the Trash.'), primary: false });
    const budget = detail && status !== 'not_generated' && status !== 'building' ? {
      chosen: Math.round(Number(detail.budget_bytes) / 1024 ** 2),
      choices: (detail.budget_choices_mb || []).map(Number),
    } : null;
    return {
      number: Number(row?.number), name,
      status, statusLabel: t(STATUS_LABELS[status] || STATUS_LABELS.not_generated), facts, actions,
      budget,
    };
  }

  /* The finer level a view of Standard cells [top, bottom, left, right]
     asks for: Fine where none is built under its middle, Finest where Fine
     is and Finest is not, none where Finest is. `coverage` is the
     describe's, each level's built tiles in Standard cells. A region map's
     finer levels are High and Ultra over the level open (`levels`). */
  function nextDetailLevel(coverage, box, levels = ['fine', 'finest']) {
    const middle = [(box[0] + box[1]) / 2, (box[2] + box[3]) / 2];
    const holds = level => (coverage?.[level] || []).some(([r0, r1, c0, c1]) =>
      middle[0] >= r0 && middle[0] < r1 && middle[1] >= c0 && middle[1] < c1);
    return levels.find(level => !holds(level)) || null;
  }

  /* Which continent view a catalogue view stands for (and the projection a
     globe becomes), or null. */
  function continentViewFor(catalogView, info) {
    const row = info?.catalog_views?.[catalogView];
    return row ? { view: row.view, season: row.season || null, projection: row.projection || null } : null;
  }

  /* The View list's options, grouped as on the World map. */
  function viewOptions(info, current) {
    const option = view => `<option value="${escapeHtml(view.id)}"${view.id === current ? ' selected' : ''}>${escapeHtml(t(view.title))}</option>`;
    const groups = info?.groups || [];
    if (!groups.length) return (info?.views || []).map(option).join('');
    return groups.map(group => {
      const rows = info.views.filter(view => view.group === group.id);
      return rows.length ? `<optgroup label="${escapeHtml(t(group.title))}">${rows.map(option).join('')}</optgroup>` : '';
    }).join('');
  }

  /* The tile level for a zoom: the shallowest whose pixels are at least as
     fine as the screen's. `scale` is screen pixels per frame cell. The zoom
     stops at `max_level`; a screen with more device pixels than CSS pixels
     asks for the levels past it (`screen_levels`) there, so the deepest
     zoom is drawn at its own pixels. */
  function levelFor(info, scale, pixelRatio = 1) {
    const wanted = Math.max(scale * pixelRatio, 1e-9);
    const level = Math.ceil(Math.log2(wanted / info.base_pixels_per_cell) - 1e-9);
    return Math.max(0, Math.min(deepestLevel(info), Number.isFinite(level) ? level : 0));
  }

  /* The deepest tile level a map's server draws. */
  function deepestLevel(info) {
    return info.max_level + (Number(info.screen_levels) || 0);
  }

  /* The part of the nearest coarser tile whose picture is held that lies
     under `tile` ({level, x, y}): that tile's level, x and y, and the
     square of its pixels over `tile` (sx, sy, size); null when no coarser
     tile's picture is held. `held(level, x, y)` says whether one is. */
  function coarserPart(tileSize, tile, held) {
    for (let level = tile.level - 1; level >= 0; level -= 1) {
      const factor = 2 ** (tile.level - level);
      const x = Math.floor(tile.x / factor);
      const y = Math.floor(tile.y / factor);
      if (held(level, x, y)) {
        const size = tileSize / factor;
        return { level, x, y, sx: (tile.x - x * factor) * size, sy: (tile.y - y * factor) * size, size };
      }
    }
    return null;
  }

  /* A tile's square on the canvas in whole device pixels (`camera` the
     map's centre in frame cells and its scale, `width` and `height` the
     canvas in CSS pixels): neighbours share their edges exactly, neither
     overlapping nor leaving a hairline between them. */
  function tileRect(tile, camera, width, height, ratio) {
    const x = cell => Math.round(((cell - camera.cx) * camera.scale + width / 2) * ratio);
    const y = cell => Math.round(((cell - camera.cy) * camera.scale + height / 2) * ratio);
    const x0 = x(tile.cellX);
    const y0 = y(tile.cellY);
    return { x: x0, y: y0, w: x(tile.cellX + tile.span) - x0, h: y(tile.cellY + tile.span) - y0 };
  }

  /* A warp of the view laid on a grid of `cols` x `rows` cells over
     width x height (CSS px): each grid point taken to `to(x, y)` ([x, y] or
     null), drawn as two triangles a cell, each moved by the affine map its
     three corners fix (meshAffine). Being exact at every grid point, it
     carries a projection the view's whole width does not fit (a fitted
     projective map left 25-34 px at a full screen's corners far from the
     equator) to within a fraction of a pixel. Null where any point has no
     place. */
  function warpMesh(width, height, cols, rows, to) {
    const points = [];
    for (let j = 0; j <= rows; j += 1) {
      for (let i = 0; i <= cols; i += 1) {
        const x = width * i / cols;
        const y = height * j / rows;
        const at = to(x, y);
        if (!at || !Number.isFinite(at[0]) || !Number.isFinite(at[1])) return null;
        points.push([x, y, at[0] - x, at[1] - y]);
      }
    }
    return { width, height, cols, rows, points };
  }

  /* The mesh's (warpMesh) triangles, its moves scaled by `strength` (1 the
     whole warp, 0 none): [[sx, sy], [sx, sy], [sx, sy], [dx, dy], [dx, dy],
     [dx, dy]] for each, from where it is on the view to where it is drawn. */
  function meshTriangles(mesh, strength = 1) {
    const { cols, rows, points } = mesh;
    const at = (i, j) => points[j * (cols + 1) + i];
    const src = p => [p[0], p[1]];
    const dst = p => [p[0] + p[2] * strength, p[1] + p[3] * strength];
    const out = [];
    for (let j = 0; j < rows; j += 1) {
      for (let i = 0; i < cols; i += 1) {
        const a = at(i, j);
        const b = at(i + 1, j);
        const c = at(i + 1, j + 1);
        const d = at(i, j + 1);
        out.push([src(a), src(b), src(c), dst(a), dst(b), dst(c)]);
        out.push([src(a), src(c), src(d), dst(a), dst(c), dst(d)]);
      }
    }
    return out;
  }

  /* The affine map [a, b, c, d, e, f] (a canvas transform: x' = a x + c y
     + e, y' = b x + d y + f) taking triangle s0 s1 s2 to d0 d1 d2. */
  function meshAffine(s0, s1, s2, d0, d1, d2) {
    const ux = s1[0] - s0[0];
    const uy = s1[1] - s0[1];
    const vx = s2[0] - s0[0];
    const vy = s2[1] - s0[1];
    const det = ux * vy - vx * uy;
    if (!det) return null;
    const px = d1[0] - d0[0];
    const py = d1[1] - d0[1];
    const qx = d2[0] - d0[0];
    const qy = d2[1] - d0[1];
    const a = (px * vy - qx * uy) / det;
    const c = (qx * ux - px * vx) / det;
    const b = (py * vy - qy * uy) / det;
    const d = (qy * ux - py * vx) / det;
    return [a, b, c, d, d0[0] - a * s0[0] - c * s0[1], d0[1] - b * s0[0] - d * s0[1]];
  }

  /* The map's picture (drawn on `scratch`) set on its canvas through the
     hand-off's mesh at `strength`: each triangle moved by its own affine
     map, its edges moved out by a device pixel so neighbours overlap
     rather than leave a seam of half-covered pixels between them. */
  function drawWarped(ctx, scratch, mesh, strength, ratio) {
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'low';
    for (const [s0, s1, s2, d0, d1, d2] of meshTriangles(mesh, strength)) {
      const m = meshAffine(s0, s1, s2, d0, d1, d2);
      if (!m) continue;
      // Grown about its incentre, each edge moves out by the same distance.
      const a = Math.hypot(d1[0] - d2[0], d1[1] - d2[1]);
      const b = Math.hypot(d0[0] - d2[0], d0[1] - d2[1]);
      const c = Math.hypot(d0[0] - d1[0], d0[1] - d1[1]);
      const round = a + b + c;
      const area = Math.abs((d1[0] - d0[0]) * (d2[1] - d0[1]) - (d2[0] - d0[0]) * (d1[1] - d0[1])) / 2;
      if (!(round > 0) || !(area > 0)) continue;
      const mx = (a * d0[0] + b * d1[0] + c * d2[0]) / round;
      const my = (a * d0[1] + b * d1[1] + c * d2[1]) / round;
      const grow = 1 + 1 / ratio / (2 * area / round);
      ctx.save();
      ctx.beginPath();
      [d0, d1, d2].forEach(([x, y], k) => {
        const px = (mx + (x - mx) * grow) * ratio;
        const py = (my + (y - my) * grow) * ratio;
        if (k) ctx.lineTo(px, py); else ctx.moveTo(px, py);
      });
      ctx.closePath();
      ctx.clip();
      ctx.setTransform(m[0], m[1], m[2], m[3], m[4] * ratio, m[5] * ratio);
      // Only the triangle's own part of the picture, with a pixel round it.
      const left = Math.max(0, Math.floor(Math.min(s0[0], s1[0], s2[0]) * ratio) - 2);
      const top = Math.max(0, Math.floor(Math.min(s0[1], s1[1], s2[1]) * ratio) - 2);
      const right = Math.min(scratch.width, Math.ceil(Math.max(s0[0], s1[0], s2[0]) * ratio) + 2);
      const bottom = Math.min(scratch.height, Math.ceil(Math.max(s0[1], s1[1], s2[1]) * ratio) + 2);
      if (right > left && bottom > top) {
        ctx.drawImage(scratch, left, top, right - left, bottom - top, left, top, right - left, bottom - top);
      }
      ctx.restore();
    }
  }

  /* Where the mesh (warpMesh) takes the view's point x, y at full strength. */
  function meshAt(mesh, x, y) {
    const { width, height, cols, rows, points } = mesh;
    const fx = Math.max(0, Math.min(cols - 1e-9, x / width * cols));
    const fy = Math.max(0, Math.min(rows - 1e-9, y / height * rows));
    const i = Math.floor(fx);
    const j = Math.floor(fy);
    const u = fx - i;
    const v = fy - j;
    const at = (di, dj) => points[(j + dj) * (cols + 1) + i + di];
    // The cell's lower-left triangle (a c d) or upper-right one (a b c).
    const [a, b, c, d] = [at(0, 0), at(1, 0), at(1, 1), at(0, 1)];
    const move = u >= v
      ? [a[2] + (b[2] - a[2]) * u + (c[2] - b[2]) * v, a[3] + (b[3] - a[3]) * u + (c[3] - b[3]) * v]
      : [a[2] + (c[2] - d[2]) * u + (d[2] - a[2]) * v, a[3] + (c[3] - d[3]) * u + (d[3] - a[3]) * v];
    return [x + move[0], y + move[1]];
  }

  /* Where each stamp (a box in screen px: a name, a mark) is lettered on one
     sheet of device pixels, in rows up to `across` wide: its place there
     (sx, sy, w, h) and the device pixel of the screen its box starts on
     (ox, oy), so that set down unmoved it covers the same pixels it would
     have been drawn on. */
  function packStamps(boxes, ratio, across) {
    const items = [];
    let x = 0;
    let y = 0;
    let row = 0;
    for (const box of boxes) {
      const ox = Math.floor(box[0] * ratio);
      const oy = Math.floor(box[1] * ratio);
      const w = Math.max(1, Math.min(across, Math.ceil(box[2] * ratio) - ox));
      const h = Math.max(1, Math.ceil(box[3] * ratio) - oy);
      if (x + w > across) {
        x = 0;
        y += row;
        row = 0;
      }
      items.push({ sx: x, sy: y, w, h, ox, oy });
      x += w;
      row = Math.max(row, h);
    }
    return { items, width: across, height: y + row };
  }

  /* Where a stamp (packStamps) laid out at one camera is set down at
     `camera` (device px): moved with the ground under its anchor (frame
     cells item.fx, item.fy; device px item.ax, item.ay when laid out) and
     at its own pixels, shrunk only below the zoom its name was set at
     (`ppc`, as the names are drawn at rest; `shrink` its shrink when laid). */
  function stampRect(item, camera, width, height, ratio) {
    const ax = ((item.fx - camera.cx) * camera.scale + width / 2) * ratio;
    const ay = ((item.fy - camera.cy) * camera.scale + height / 2) * ratio;
    const s = item.ppc > 0 ? Math.min(1, camera.scale / item.ppc) / item.shrink : 1;
    if (Math.abs(s - 1) < 1e-6) {
      // Whole device pixels, so a name set down is as crisp as one drawn.
      return { x: item.ox + Math.round(ax - item.ax), y: item.oy + Math.round(ay - item.ay), w: item.w, h: item.h, s: 1 };
    }
    return { x: ax + (item.ox - item.ax) * s, y: ay + (item.oy - item.ay) * s, w: item.w * s, h: item.h * s, s };
  }

  /* Tiles nearest the middle of the view (frame cells cx, cy) first. */
  function byCentre(tiles, cx, cy) {
    const away = tile => Math.hypot(tile.cellX + tile.span / 2 - cx, tile.cellY + tile.span / 2 - cy);
    return tiles.map(tile => [away(tile), tile]).sort((a, b) => a[0] - b[0]).map(row => row[1]);
  }

  /* A line's extent in frame cells, kept on it: [left, top, right, bottom]. */
  function lineBox(points) {
    if (points.box) return points.box;
    let left = Infinity;
    let top = Infinity;
    let right = -Infinity;
    let bottom = -Infinity;
    for (const point of points) {
      if (!point) continue;
      if (point[0] < left) left = point[0];
      if (point[0] > right) right = point[0];
      if (point[1] < top) top = point[1];
      if (point[1] > bottom) bottom = point[1];
    }
    Object.defineProperty(points, 'box', { value: [left, top, right, bottom], enumerable: false });
    return points.box;
  }

  /* Kilometres per screen pixel at the middle of the view, for the
     distance scale (map-scale.js): `frame` the map's equal-area frame,
     `camera` its centre in frame cells (cx, cy) and screen pixels per cell
     (scale), `width` and `height` the canvas in pixels. Two points either
     side of the middle are read back to degrees on the frame, so its own
     scale there is in it: cell_km / scale at the frame's centre, a little
     more or less away from it. Null when the probe leaves the frame's
     reach. On a flat world's, a ring's or a torus's sheet (`sheet`,
     map-geometry.js groundSheet) the two points are straight km apart and
     there is no parallel to name, as on the World map's own sheet
     (flat-world-map.js sheetMeasure). */
  function frameScale(laea, geometry, frame, camera, width, height, probe = 40, sheet = null) {
    if (!laea || !geometry || !frame || !camera || !(camera.scale > 0)) return null;
    if (!sheet && !(frame.radius_km > 0)) return null;
    const at = (x, y) => laea.fromFraction(frame, (camera.cx + (x - width / 2) / camera.scale) / frame.width,
      (camera.cy + (y - height / 2) / camera.scale) / frame.height);
    const centre = at(width / 2, height / 2);
    if (!centre) return null;
    for (let reach = probe; reach >= 4; reach /= 2) {
      const west = at(width / 2 - reach, height / 2);
      const east = at(width / 2 + reach, height / 2);
      if (!west || !east) continue;
      const step = sheet ? geometry.groundOffsetKm?.(west, east, sheet) : null;
      const km = sheet ? (step ? Math.hypot(step.east, step.north) : 0)
        : geometry.greatCircleDistanceKm(west, east, frame.radius_km);
      if (km > 0) return { kmPerPixel: km / (2 * reach), lat: sheet ? NaN : centre.lat };
    }
    return null;
  }

  /* A disc world's plane (docs/design/disc-worlds.md): its hidden globe's
     cap laid flat round its pole, the equal-area plane the disc's map is
     drawn on (world/disc_worlds.py plane_km). `disc` is the world's disc
     record (globe_radius_km, rim_km). A place in the globe's degrees is
     km right of the hub and toward the top of the map, and back. */
  const discPlane = Object.freeze({
    /* A two-sided disc's back (disc.face 'back', world/disc_faces.py) is
       its globe's south cap, framed turned half round so that seen standing
       on it the point behind the front's (x, y) is its (-x, y). */
    forward(disc, lat, lon) {
      const back = disc?.face === 'back';
      const arc = back ? 90 + Number(lat) : 90 - Number(lat);
      const rho = 2 * Number(disc.globe_radius_km) * Math.sin(arc * Math.PI / 360);
      const turn = Number(lon) * Math.PI / 180;
      return back ? { x: -rho * Math.sin(turn), y: -rho * Math.cos(turn) }
        : { x: rho * Math.sin(turn), y: -rho * Math.cos(turn) };
    },
    inverse(disc, x, y) {
      const back = disc?.face === 'back';
      const rho = Math.hypot(x, y);
      const arc = 2 * Math.asin(Math.min(1, rho / (2 * Number(disc.globe_radius_km))));
      const lon = rho > 1e-9 ? (back ? Math.atan2(-x, -y) : Math.atan2(x, -y)) * 180 / Math.PI : 0;
      return { lat: back ? -90 + arc * 180 / Math.PI : 90 - arc * 180 / Math.PI, lon };
    },
    /* Its distance from the hub, km, and its bearing, degrees clockwise
       from the top of the map (world/disc_worlds.py hub_reading). */
    reading(disc, lat, lon) {
      const { x, y } = discPlane.forward(disc, lat, lon);
      return { distance_km: Math.hypot(x, y), bearing_deg: (Math.atan2(x, y) * 180 / Math.PI + 360) % 360 };
    },
    where(disc, lat, lon) {
      const at = discPlane.reading(disc, lat, lon);
      return t('{distance} from the hub, bearing {bearing}°', {
        distance: measure('distance-km', at.distance_km), bearing: Math.round(at.bearing_deg) % 360 });
    },
    inside(disc, lat, lon) {
      return discPlane.reading(disc, lat, lon).distance_km <= Number(disc.rim_km);
    },
  });
  /* The disc picture's reach past the rim (world/disc_worlds.py FRAME_PAST_RIM). */
  const DISC_PAST_RIM = 1.06;
  /* One whole face of a disc as a square picture (world/disc_sheet.py): the
     hub in the middle, the rim 1/1.06 of the way out. The Chronicle's map,
     the weather year's recording and season map and the time strip place
     their marks on it; a disc's hidden globe is never a picture of it. */
  const discSheet = Object.freeze({
    /* The disc the open world is, with the face its map shows, or null on
       any other world: `disc.face` is set on a two-sided disc alone. */
    of(world, instance = globalThis.AtlasContinentMaps?.instance) {
      const record = world?.region_world;
      const disc = record?.built ? record.disc : null;
      if (!disc?.globe_radius_km || !(Number(disc.rim_km) > 0)) return null;
      const two = disc.faces === 'two';
      return { worldId: world.id, two, disc: two ? { ...disc, face: instance?.disc?.()?.face || 'front' } : disc };
    },
    /* The face an export of the open map is drawn on: a two-sided disc's. */
    named(instance = globalThis.AtlasContinentMaps?.instance) {
      const face = instance?.disc?.()?.face;
      return face ? { face } : {};
    },
    facing: (disc, face) => (disc?.faces === 'two' ? { ...disc, face } : disc),
    /* The face a place lies on, or null past the rim of both. */
    faceOf(disc, lat, lon) {
      const faces = disc?.faces === 'two' ? ['front', 'back'] : ['front'];
      return faces.find(face => discPlane.inside(discSheet.facing(disc, face), lat, lon)) || null;
    },
    toFraction(disc, lat, lon) {
      if (!Number.isFinite(lat) || !Number.isFinite(lon) || !discPlane.inside(disc, lat, lon)) return null;
      return discSheet.spot(disc, lat, lon);
    },
    /* Where a place of the hidden globe falls on the square, past the rim
       too, for a picture clipped to it. */
    spot(disc, lat, lon) {
      const { x, y } = discPlane.forward(disc, lat, lon);
      const side = discSheet.sideKm(disc);
      return { x: 0.5 + x / side, y: 0.5 - y / side };
    },
    sideKm: disc => 2 * DISC_PAST_RIM * Number(disc.rim_km),
    placeAt: (disc, x, y) => discPlane.inverse(disc, x, y),
    fromFraction(disc, fx, fy) {
      const side = discSheet.sideKm(disc);
      const x = (fx - 0.5) * side;
      const y = (0.5 - fy) * side;
      return Math.hypot(x, y) > Number(disc.rim_km) ? null : discPlane.inverse(disc, x, y);
    },
    /* Where the way between two places of the hidden globe crosses the rim,
       found on the globe itself so both faces end a line at one place. */
    crossing(disc, a, b) {
      const vector = ([lon, lat]) => {
        const [p, l] = [lat * Math.PI / 180, lon * Math.PI / 180];
        return [Math.cos(p) * Math.cos(l), Math.cos(p) * Math.sin(l), Math.sin(p)];
      };
      const [from, to] = [vector(a), vector(b)];
      const at = share => {
        const v = from.map((value, axis) => value + (to[axis] - value) * share);
        return { lat: Math.atan2(v[2], Math.hypot(v[0], v[1])) * 180 / Math.PI, lon: Math.atan2(v[1], v[0]) * 180 / Math.PI };
      };
      const starts = discPlane.inside(disc, a[1], a[0]);
      let [low, high] = [0, 1];
      for (let step = 0; step < 40; step += 1) {
        const middle = (low + high) / 2;
        const point = at(middle);
        if (discPlane.inside(disc, point.lat, point.lon) === starts) low = middle; else high = middle;
      }
      return at(starts ? low : high);
    },
    /* A line ([lon, lat] points) as the runs of it on this face, each
       ending on the rim where the line leaves it. */
    lineRuns(disc, points) {
      const runs = [];
      let run = [];
      let from = null;
      for (const point of points || []) {
        const to = [Number(point?.[0]), Number(point?.[1])];
        if (!Number.isFinite(to[0]) || !Number.isFinite(to[1])) continue;
        const here = discPlane.inside(disc, to[1], to[0]);
        if (from && here !== from.here) run.push(discSheet.crossing(disc, from.at, to));
        if (here) run.push({ lon: to[0], lat: to[1] });
        else if (run.length) { runs.push(run); run = []; }
        from = { at: to, here };
      }
      runs.push(run);
      return runs.filter(row => row.length > 1);
    },
    /* A filled ring's shape on this face as fractions of the square: what
       lies past the rim is drawn back onto it, on its own bearing. */
    ringPieces(disc, points) {
      const rim = Number(disc.rim_km);
      const side = discSheet.sideKm(disc);
      let seen = false;
      const piece = (points || []).map(([lon, lat]) => {
        const { x, y } = discPlane.forward(disc, Number(lat), Number(lon));
        const reach = Math.hypot(x, y);
        seen ||= reach <= rim;
        const hold = reach > rim ? rim / reach : 1;
        return [0.5 + x * hold / side, 0.5 - y * hold / side];
      });
      return seen ? [piece] : [];
    },
    url: (worldId, disc, view, size = 1024) => `/api/worlds/${encodeURIComponent(worldId)}/disc-sheet?`
      + new URLSearchParams({ face: disc?.face || 'front', view, size: String(size) }),
  });
  const WORLD_TOOL_REASONS = Object.freeze({
    'btn-turn-world': 'Open the World map to turn the planet.',
    'btn-vector-editor': 'Open the World map to edit the world’s vectors.',
    'world-sketch-toggle': 'Open Render Studio to draw on this map, or return to the World map to sketch there.',
    'btn-director-audit': 'Open the World map to inspect the planet’s plates.',
    'btn-political-hierarchy': 'Open the Compendium to edit the world’s political tiers.',
    'btn-climate-lab': 'Open the World map to adjust the whole planet’s climate.',
    'btn-map-hd': 'Use Finer detail here, at the top right of this map.',
    'btn-tool-detail-preview': 'Use Finer detail here, at the top right of this map.',
  });
  // Tools that work on a picture of the whole planet alone: a disc has none
  // behind it to go to, so these rest on a disc's own map too.
  const WHOLE_PLANET_TOOLS = Object.freeze({
    'btn-turn-world': 'A disc has one way up: there is no planet to turn.',
    'btn-map-hd': 'Use Finer detail here, at the top right of this map.',
    'btn-tool-detail-preview': 'Use Finer detail here, at the top right of this map.',
  });
  const DISC_VOID = [13, 16, 24];

  /* The pixels of an equirectangular picture of a whole globe, or null. */
  function globePixels(image) {
    const width = image.naturalWidth || image.width;
    const height = image.naturalHeight || image.height;
    if (!(width > 0 && height > 0) || typeof document === 'undefined') return null;
    const source = document.createElement('canvas');
    source.width = width;
    source.height = height;
    const ctx = source.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(image, 0, 0);
    return { width, height, data: ctx.getImageData(0, 0, width, height).data };
  }

  /* A picture of a hidden globe laid onto a plane: `place(fx, fy)` gives
     the globe's degrees under a fraction of the picture, or null where it
     shows nothing; those pixels keep `empty` (RGBA). */
  function layFlat(pixels, size, place, empty) {
    const canvas = document.createElement('canvas');
    canvas.width = size.width;
    canvas.height = size.height;
    const ctx = canvas.getContext('2d');
    const out = ctx.createImageData(size.width, size.height);
    for (let row = 0; row < size.height; row += 1) {
      for (let col = 0; col < size.width; col += 1) {
        const at = place((col + 0.5) / size.width, (row + 0.5) / size.height);
        const index = (row * size.width + col) * 4;
        if (!at || !Number.isFinite(at.lat)) {
          out.data[index] = empty[0]; out.data[index + 1] = empty[1];
          out.data[index + 2] = empty[2]; out.data[index + 3] = empty[3];
          continue;
        }
        // Between the four pixels round the place, so a coarse picture is
        // not drawn in blocks; longitude wraps, latitude stops at the poles.
        const u = ((((at.lon + 180) % 360) + 360) % 360) / 360 * pixels.width - 0.5;
        const v = Math.min(pixels.height - 1, Math.max(0, (90 - at.lat) / 180 * pixels.height - 0.5));
        const u0 = Math.floor(u);
        const v0 = Math.floor(v);
        const du = u - u0;
        const dv = v - v0;
        const c0 = ((u0 % pixels.width) + pixels.width) % pixels.width;
        const c1 = (c0 + 1) % pixels.width;
        const r1 = Math.min(pixels.height - 1, v0 + 1);
        const corner = (row, col) => (row * pixels.width + col) * 4;
        const [a, b, c, d] = [corner(v0, c0), corner(v0, c1), corner(r1, c0), corner(r1, c1)];
        for (let k = 0; k < 4; k += 1) {
          out.data[index + k] = (pixels.data[a + k] * (1 - du) + pixels.data[b + k] * du) * (1 - dv)
            + (pixels.data[c + k] * (1 - du) + pixels.data[d + k] * du) * dv;
        }
      }
    }
    ctx.putImageData(out, 0, 0);
    return canvas;
  }

  function loadImage(url) {
    return new Promise((resolve, reject) => {
      const image = new Image();
      image.onload = () => resolve(image);
      image.onerror = () => reject(new Error(t('the picture could not load')));
      image.src = url;
    });
  }

  /* A panel's picture of the hidden globe (the Climate Lab's maps, the
     saved plate map), as the disc: a square round the hub a little past
     the rim, the dark beyond the Edge outside it. Resolves to a PNG data
     URL. */
  async function discPicture(url, disc, pixels = 320) {
    const source = globePixels(await loadImage(url));
    if (!source) throw new Error(t('the picture could not be read'));
    const half = Number(disc.rim_km) * DISC_PAST_RIM;
    const canvas = layFlat(source, { width: pixels, height: pixels }, (fx, fy) => {
      const x = (2 * fx - 1) * half;
      const y = (1 - 2 * fy) * half;
      return Math.hypot(x, y) > Number(disc.rim_km) ? null : discPlane.inverse(disc, x, y);
    }, [...DISC_VOID, 255]);
    return canvas.toDataURL('image/png');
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

  /* The locator card's geometry round a continent's frame (paintLocator):
     its size in CSS pixels, where a place (degrees) falls on it, the world
     picture's rectangles and the place under a point of the card given as
     fractions of its size. `outline` is the frame's edge in [lat, lon].

     A globe's card is 200 x 100, a 2:1 window of degrees about two and a
     half times the frame's reach. A flat world's sheet, a ring's belt or a
     torus (`frame.sheet`, map-projection-laea.js) is laid out in its own
     km, so its true length and width keep their proportions: the window is
     as long as the frame's reach asks, at most the sheet, and the card
     follows the belt's width between LOCATOR_MIN_H and LOCATOR_MAX_H
     pixels, letterboxed past a narrow belt's long edges and held to a wide
     sheet's. Columns wrap where the sheet does (a ring along its length, a
     torus both ways); a sheet with edges stops at them. */
  const LOCATOR_W = 200;
  const LOCATOR_H = 100;
  const LOCATOR_MIN_H = 48;
  const LOCATOR_MAX_H = 150;
  function locatorGeometry(frame, outline) {
    const lonC = frame.lon0;
    const wrap = lon => ((lon - lonC + 540) % 360) - 180;
    const sheet = frame.sheet;
    if (!sheet || !(sheet.width_km > 0) || !(sheet.height_km > 0)) {
      const reach = outline.reduce((most, [lat, lon]) => Math.max(most, Math.abs(wrap(lon)),
        2 * Math.abs(lat - frame.lat0)), 0);
      const spanLon = Math.min(360, Math.max(30, reach * 2 * 2.4));
      const spanLat = spanLon / 2;
      const latC = Math.max(-90 + spanLat / 2, Math.min(90 - spanLat / 2, frame.lat0));
      const y = lat => LOCATOR_H / 2 + (latC - lat) / spanLat * LOCATOR_H;
      return {
        width: LOCATOR_W, height: LOCATOR_H, sheet: false,
        x: lon => LOCATOR_W / 2 + wrap(lon) / spanLon * LOCATOR_W, y,
        pictures: [-360, 0, 360].map(turn => ({
          x: LOCATOR_W / 2 + (-180 - lonC + turn) / spanLon * LOCATOR_W, y: y(90),
          width: 360 / spanLon * LOCATOR_W, height: 180 / spanLat * LOCATOR_H })),
        place: (fx, fy) => ({ lat: latC - (fy - 0.5) * spanLat, lon: lonC + (fx - 0.5) * spanLon }),
      };
    }
    const W = sheet.width_km;
    const H = sheet.height_km;
    const wrapsX = Boolean(sheet.wraps);
    const wrapsY = wrapsX && sheet.edge !== 'ring' && sheet.wraps_y !== false;
    // Plane km with the sheet's middle at 0 and north up; a wrapping
    // length is measured from the frame's middle the short way round.
    const X = lon => (wrapsX ? wrap(lon) : lon) / 360 * W;
    const Y = lat => lat / 180 * H;
    const x0 = wrapsX ? 0 : X(lonC);
    const y0 = Y(frame.lat0);
    const reach = outline.reduce((most, [lat, lon]) => Math.max(most, Math.abs(X(lon) - x0),
      Math.abs(Y(lat) - y0)), 0);
    const spanX = Math.min(W, Math.max(reach * 2 * 2.4, Math.min(W, H) / 2));
    const km = spanX / LOCATOR_W;
    const height = Math.round(Math.max(LOCATOR_MIN_H, Math.min(LOCATOR_MAX_H, H / km)));
    const spanY = height * km;
    const held = (middle, span, whole) => (span >= whole ? 0
      : Math.max(-whole / 2 + span / 2, Math.min(whole / 2 - span / 2, middle)));
    const xC = wrapsX ? 0 : held(x0, spanX, W);
    const yC = wrapsY ? y0 : held(y0, spanY, H);
    const x = lon => LOCATOR_W / 2 + (X(lon) - xC) / km;
    const y = lat => height / 2 - (Y(lat) - yC) / km;
    const left = (wrapsX ? (-180 - lonC) / 360 * W : -W / 2) - xC;
    const pictures = [];
    for (const across of wrapsX ? [-W, 0, W] : [0]) {
      for (const down of wrapsY ? [-H, 0, H] : [0]) {
        pictures.push({ x: LOCATOR_W / 2 + (left + across) / km, y: height / 2 - (H / 2 - yC + down) / km,
          width: W / km, height: H / km });
      }
    }
    return {
      width: LOCATOR_W, height, sheet: true, x, y, pictures,
      place: (fx, fy) => {
        const px = xC + (fx - 0.5) * LOCATOR_W * km;
        const py = yC + (0.5 - fy) * height * km;
        const lon = (wrapsX ? lonC : 0) + px / W * 360;
        const lat = py / H * 180;
        return { lon: ((lon + 540) % 360) - 180,
          lat: wrapsY ? ((((lat + 90) % 180) + 180) % 180) - 90 : Math.max(-90, Math.min(90, lat)) };
      },
    };
  }

  /* The continent whose built map holds a point (degrees) well inside its
     frame, the smallest frame where several do, from the Continents
     listing's rows; null where none does. `laea` is the browser's
     equal-area projection (map-projection-laea.js). */
  function continentAt(rows, lat, lon, laea) {
    let best = null;
    for (const row of rows || []) {
      const status = String(row?.status || '');
      const f = row?.frame;
      if ((status !== 'generated' && status !== 'partial') || !f || !(f.width_km > 0) || !(f.height_km > 0)) continue;
      const frame = { lat0: f.lat0, lon0: f.lon0, radius_km: f.radius_km, cell_km: 1,
        width: f.width_km, height: f.height_km, x_min_km: f.x_min_km, y_max_km: f.y_max_km,
        sheet: f.sheet || null };
      const at = laea.toFraction(frame, lat, lon);
      if (!at || !(at.fx > 0.04 && at.fx < 0.96 && at.fy > 0.04 && at.fy < 0.96)) continue;
      const area = f.width_km * f.height_km;
      if (!best || area < best.area) best = { row, area };
    }
    return best ? best.row : null;
  }

  /* A projection sheet's projection about the map, forward and inverse on a
     unit sphere, from what the server says of it
     (world/continent_projections.py sheet_geometry, the same Projection):
     `forward(lat, lon)` the sheet's projected [x, y] (y up), null on a
     globe's far side; `inverse(x, y)` the globe's { lat, lon }, null where
     the projection does not reach; `box` the projected [x0, x1, y0, y1]
     the sheet shows. */
  function sheetProjection(spec) {
    if (!spec || !Array.isArray(spec.box) || spec.box.length !== 4) return null;
    const rad = Math.PI / 180;
    const kind = spec.projection;
    const lat0 = Number(spec.lat0) * rad;
    const lon0 = Number(spec.lon0) * rad;
    const n = Number(spec.n);
    const c = Number(spec.c);
    const rho0 = Number(spec.rho0);
    const k = Number(spec.k);
    const turn = 2 * Math.PI;
    const dlon = lon => ((lon - lon0 + Math.PI) % turn + turn) % turn - Math.PI;
    const place = (lat, lon) => ({ lat: lat / rad, lon: ((lon / rad + 180) % 360 + 360) % 360 - 180 });
    function forward(latDeg, lonDeg) {
      const lat = latDeg * rad;
      const d = dlon(lonDeg * rad);
      if (kind === 'equirectangular') return [d * k, lat];
      if (kind === 'albers') {
        const rho = Math.sqrt(Math.max(c - 2 * n * Math.sin(lat), 0)) / n;
        return [rho * Math.sin(n * d), rho0 - rho * Math.cos(n * d)];
      }
      // A globe: the far side is not on the sheet.
      if (Math.sin(lat0) * Math.sin(lat) + Math.cos(lat0) * Math.cos(lat) * Math.cos(d) < 0) return null;
      return [Math.cos(lat) * Math.sin(d), Math.cos(lat0) * Math.sin(lat) - Math.sin(lat0) * Math.cos(lat) * Math.cos(d)];
    }
    function inverse(x, y) {
      if (!Number.isFinite(x) || !Number.isFinite(y)) return null;
      if (kind === 'equirectangular') {
        if (Math.abs(y) > Math.PI / 2 || Math.abs(x / k) > Math.PI) return null;
        return place(y, x / k + lon0);
      }
      if (kind === 'albers') {
        const sign = n > 0 ? 1 : -1;
        const rho = sign * Math.hypot(x, rho0 - y);
        const theta = Math.atan2(sign * x, sign * (rho0 - y));
        const value = (c - (rho * n) ** 2) / (2 * n);
        if (Math.abs(value) > 1 || Math.abs(theta / n) > Math.PI) return null;
        return place(Math.asin(value), lon0 + theta / n);
      }
      const rho = Math.hypot(x, y);
      if (rho > 1) return null;
      if (rho === 0) return place(lat0, lon0);
      const arc = Math.asin(rho);
      const lat = Math.asin(Math.max(-1, Math.min(1, Math.cos(arc) * Math.sin(lat0)
        + y * Math.sin(arc) * Math.cos(lat0) / rho)));
      return place(lat, lon0 + Math.atan2(x * Math.sin(arc),
        rho * Math.cos(arc) * Math.cos(lat0) - y * Math.sin(arc) * Math.sin(lat0)));
    }
    return { kind, forward, inverse, box: spec.box.map(Number), aspect: Number(spec.aspect) || 1,
      places: spec.places || [] };
  }

  function create(doc, win) {
    const el = id => doc.getElementById(id);
    const appState = () => globalThis.AtlasHelpers?.appState?.() || win.state || {};
    const bridge = () => win.AtlasEditorBridge || {};
    const laea = () => win.AtlasLaea;
    // The distance scale beside the readout (map-scale.js), measured on this
    // map's own frame while it is open.
    const distanceScale = () => win.AtlasMapScale?.instance;
    const panel = () => el('continents-panel');
    const button = () => el('btn-continents');
    let initialized = false;
    let listing = null;
    let listingWorld = null;
    let busy = false;
    // The open continent, or null.
    let open = null;
    let reliefRenderer = null;
    let gpuMode = win.atlasAppSettings?.get()?.workspace?.gpuMap || 'auto';
    // The closer map's frame, where its names sit, and the Biomes sliders.
    // A reset clears the look. The last view and a Library jump last only
    // for this window.
    const SUBMAP_LOOK_KEY = 'cartovox.submapLook';
    const LAST_SUBMAP_KEY = 'cartovox.lastSubmap';
    const PENDING_SUBMAP_KEY = 'cartovox.pendingSubmap';
    const BIOME_TINTS = Object.freeze([
      ['deserts', 'Deserts'],
      ['scrub', 'Scrub and steppe'],
      ['forests', 'Forests and jungle'],
      ['wetlands', 'Wetlands'],
      ['grasslands', 'Grasslands'],
      ['tundra', 'Tundra and ice'],
    ]);
    const FRAME_THEMES = Object.freeze({
      parchment: { ink: 'rgba(92, 64, 32, 0.92)', paper: 'rgba(236, 220, 184, 0.94)', rule: 'rgba(120, 84, 42, 0.85)' },
      nautical: { ink: 'rgba(16, 48, 82, 0.94)', paper: 'rgba(214, 228, 236, 0.94)', rule: 'rgba(16, 64, 104, 0.82)' },
      brass: { ink: 'rgba(88, 58, 22, 0.94)', paper: 'rgba(214, 176, 96, 0.92)', rule: 'rgba(122, 84, 28, 0.86)' },
      blueprint: { ink: 'rgba(214, 232, 255, 0.95)', paper: 'rgba(18, 52, 102, 0.9)', rule: 'rgba(150, 196, 255, 0.86)' },
      telemetry: { ink: 'rgba(140, 255, 206, 0.95)', paper: 'rgba(8, 28, 24, 0.9)', rule: 'rgba(80, 220, 170, 0.82)' },
    });
    // The Tree canopy view's opacity, in percent (world/tree_canopy.py).
    const CANOPY_VIEW = 'tree_canopy';
    const CANOPY_OPACITY = Object.freeze({ min: 10, max: 100, step: 5, fallback: 70 });
    let submapLook = readStoredLook();
    let pendingJumpWorld = '';
    // A world opened out of sight (the app's quiet reopen at start, behind
    // the Library) keeps its last closer map until the World workspace shows.
    let heldSubmapWorld = '';
    let studioObserver = null;
    let hoverTimer = 0;
    let hoverToken = 0;
    const hoverHeights = new Map();
    let openRequest = 0;
    let stage = null;
    let canvas = null;
    let frameRequest = 0;
    let libraryObserver = null;
    let inspectorOpened = false;
    // The continent's names (continent-labels.js), one layer for the viewer.
    let labelLayer = null;
    let findRequest = 0;
    let findTimer = 0;
    let flight = 0;
    // A region world's own region: { worldId, region, level, name }.
    let homeRegion = null;
    let homeChip = null;
    // Region worlds whose region is being built again as they open.
    let openingHome = null;
    // No tile asked for while the open map is rebuilt under it (holdTiles).
    let tilesHeld = false;
    // The open map read again while an update brings it up to date (followUpdate).
    let updateWatch = 0;
    // Export › Large map… (large-map-export.js), made when first asked for.
    let exporter = null;
    // Sculpting on the continent (continent-sculpt.js), made with the stage.
    let sculptor = null;
    // The weather year, clouds and night over the map (continent-weather.js).
    let livingLayer = null;
    // The grid and its marked lines (continent-grid.js), and Measure
    // distance (continent-measure.js), made with the stage.
    let gridLayer = null;
    let measurer = null;
    // What the World tools draw on the open map, by tool (setToolLayer).
    const toolLayers = new Map();
    // A tool point's `shape` parsed once, and a label's width measured
    // once (paintToolLayers): both were made again for every point on every
    // frame of a pan.
    const toolShapes = new Map();
    const toolLabelWidths = new Map();
    // While the held layer is laid out (holdOver), how far past the view it
    // reaches on each side (CSS px), so the tools' points there are drawn.
    let bakeMargin = null;
    // The finer-detail job in flight, the places Sharpen as I zoom has
    // asked for, and its wait for the map to come to rest.
    let detailJob = null;
    const detailAsked = new Set();
    // The continents whose map is being built, as world|number: the card
    // says so and offers no second Generate while the job runs.
    const building = new Set();
    // The continent or region map last finished in the build dock, which
    // the dock's Open the map then opens: { worldId, kind, open }.
    let finished = null;

    /* A continent or region map finished building: the dock's Open opens
       it (``open``) rather than the world it was built from. */
    function finishedInDock(worldId, kind, opener) {
      finished = { worldId, kind, open: opener };
    }
    let detailTimer = 0;
    let detailPending = false;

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
            <button type="button" class="btn btn-primary btn-sm" data-tip="Review the update plan before rebuilding this world with the current version." data-ui-action="update-world-version">${escapeHtml(t('Update to this version'))}</button>
          </div>`;
        return;
      }
      if (listing?.error) {
        host.innerHTML = `<p class="continents-note">${escapeHtml(listing.error)}</p>`;
        return;
      }
      const built = row => ['generated', 'out_of_date', 'partial'].includes(row.status);
      const rows = [...(listing?.continents || [])].sort((a, b) => built(b) - built(a));
      if (!rows.length) {
        host.innerHTML = `<p class="continents-note">${escapeHtml(t('This world has no landmass large enough to be a continent.'))}</p>`;
        return;
      }
      host.innerHTML = `<p class="continents-intro">${escapeHtml(t('Each continent can be built at several times the world’s detail and opened as its own map.'))} ${escapeHtml(t('Apply terrain edits to the world. The detailed map is rebuilt with it.'))}</p>
        <ul class="continent-list">${rows.map(row => {
          const card = cardModel(row, building.has(`${listingWorld}|${row?.number}`));
          return `<li class="continent-card" data-continent="${card.number}"${card.status === 'building' ? ' aria-busy="true"' : ''}>
            <div class="continent-card-head">
              <strong class="continent-card-name">${escapeHtml(card.name)}</strong>
              <span class="continent-card-status" data-status="${escapeHtml(card.status)}">${escapeHtml(card.statusLabel)}</span>
            </div>
            <dl class="continent-card-facts">${card.facts.map(fact => `<div><dt>${escapeHtml(fact.label)}</dt><dd>${escapeHtml(fact.value)}</dd></div>`).join('')}</dl>
            <div class="continent-card-actions">${card.actions.map(action => `<button type="button" class="btn ${action.primary ? 'btn-primary' : 'btn-ghost'} btn-sm" data-continent-action="${action.action}" data-number="${card.number}" data-tip="${escapeHtml(action.tip)}">${escapeHtml(action.label)}</button>`).join('')}</div>
            ${card.budget ? `<label class="continent-field continent-card-budget"><span>${escapeHtml(t('Finer detail may use'))}</span>
              <select data-continent-budget="${card.number}" data-tip="${escapeHtml(t('Limit the disk space used by finer tiles on this continent.'))}">${card.budget.choices.map(mb => `<option value="${mb}"${mb === card.budget.chosen ? ' selected' : ''}>${escapeHtml(bytesText(mb * 1024 ** 2))}</option>`).join('')}</select></label>` : ''}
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
        const { ok, body } = await getJson(`/api/worlds/${encodeURIComponent(worldId)}/continents`);
        if (appState().activeWorldId !== worldId) return;
        listingWorld = worldId;
        if (body.needs_update) listing = { needsUpdate: true };
        else if (!ok) listing = { error: body.error || t('The continents could not be read.') };
        else listing = body;
      } catch (error) {
        listing = { error: String(error?.message || error) };
      } finally {
        busy = false;
        renderList();
      }
    }

    let hexWidthWorld = null;
    function showPanel() {
      panel()?.classList.remove('hidden');
      button()?.setAttribute('aria-pressed', 'true');
      load();
    }

    function hidePanel() {
      hexWidthWorld = null;
      panel()?.classList.add('hidden');
      button()?.setAttribute('aria-pressed', 'false');
    }

    function openHexWidth() {
      if (open) {
        grid()?.setMode('hex');
        el('continent-hex-width')?.focus();
      } else {
        hexWidthWorld = appState().activeWorldId;
        showPanel();
      }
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
        announce(win.AtlasJobCosts?.text(body.cost, 'error') || body.error || t('The continent map could not start.'));
        return;
      }
      if (body.status === 'ready') {
        announce(t('The continent map is ready'));
        load();
        return;
      }
      announce(t('Building the continent map; follow it in the build dock.'));
      const key = `${worldId}|${number}`;
      building.add(key);
      // The "follow it in the build dock" line gives way to how it ended.
      const after = said => {
        building.delete(key);
        if (appState().activeWorldId !== worldId) return;
        announce(said);
        load();
      };
      bridge().pollGenerationLogs?.(worldId, {
        kind: 'continent_map',
        onFailure: () => after(t('The continent map could not be built. Details in the build dock says why.')),
        onCancel: () => after(t('The continent map was stopped.')),
        onComplete: () => {
          // Rebuilt while it is the map on screen: there is nothing to open.
          if (open && !open.region && open.number === number && appState().activeWorldId === worldId) {
            if (el('generation-dock')?.dataset.jobKind === 'continent_map') el('btn-dock-dismiss')?.click();
          } else {
            finishedInDock(worldId, 'continent_map', () => openContinent(number));
          }
          after(t('The continent map is ready'));
        },
      });
      load();
    }

    async function remove(number) {
      const worldId = appState().activeWorldId;
      if (!worldId) return;
      if (open && !open.region && open.number === number) close();
      const { ok, body } = await getJson(
        `/api/worlds/${encodeURIComponent(worldId)}/continents/${number}`, { method: 'DELETE' });
      announce(ok ? t('The continent map is in the Trash') : (body.error || t('The continent map could not be deleted.')));
      load();
    }

    /* Free finer detail: the continent's Fine and Finest tiles go; they are
       built again where the author zooms in. */
    async function freeDetail(number) {
      const worldId = appState().activeWorldId;
      if (!worldId) return;
      const { ok, body } = await getJson(
        `/api/worlds/${encodeURIComponent(worldId)}/continents/${number}/detail`, { method: 'DELETE' });
      announce(ok ? t('Finer detail freed: {size}', { size: bytesText(body.freed_bytes) })
        : (body.error || t('The finer detail could not be freed.')));
      if (ok && open && !open.region && open.number === number) refreshDetail();
      load();
    }

    async function setBudget(number, megabytes) {
      const worldId = appState().activeWorldId;
      if (!worldId) return;
      const { ok, body } = await getJson(
        `/api/worlds/${encodeURIComponent(worldId)}/continents/${number}/detail`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ budget_mb: megabytes, build: false }) });
      announce(ok ? t('Finer detail may now use {size}', { size: bytesText(megabytes * 1024 ** 2) })
        : (body.error || t('The disk budget could not be kept.')));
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
      else if (action === 'free-detail') freeDetail(number);
    }

    function onPanelChange(event) {
      const control = event.target.closest?.('[data-continent-budget]');
      if (!control || !panel()?.contains(control)) return;
      setBudget(Number(control.dataset.continentBudget), Number(control.value));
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
        <div class="continent-sheet" id="continent-sheet">
          <canvas class="continent-canvas" id="continent-canvas" tabindex="0"
                  aria-label="${escapeHtml(t('Continent map: drag to pan, scroll to zoom, double-click for a reading'))}"
                  aria-description="${escapeHtml(t('Arrow keys pan, + and − zoom, Enter opens the selected place or reads the middle of the map'))}"></canvas>
          <div class="continent-selection" id="continent-selection" aria-hidden="true" hidden></div>
          <canvas class="continent-over" id="continent-over" aria-hidden="true" hidden></canvas>
          <canvas class="continent-over continent-names" id="continent-names" aria-hidden="true" hidden></canvas>
        </div>
        <div class="continent-swipe" id="continent-swipe" hidden>
          <div class="continent-swipe-line" aria-hidden="true"></div>
          <div class="continent-swipe-chip" role="group" aria-label="${escapeHtml(t('Compare'))}">
            <span class="continent-swipe-left" id="continent-swipe-left"></span>
            <button type="button" class="continent-swipe-grip" id="continent-swipe-grip" role="slider"
                    aria-label="${escapeHtml(t('Divider between the two views'))}" aria-valuemin="5" aria-valuemax="95"
                    aria-valuenow="50">⟷</button>
            <label><span class="sr-only">${escapeHtml(t('Compare with'))}</span>
              <select id="continent-swipe-select"></select></label>
            <button type="button" class="continent-swipe-close" id="continent-swipe-close" data-panel-close
                    aria-label="${escapeHtml(t('Close Compare'))}">×</button>
          </div>
        </div>
        <div class="disc-faces" id="disc-faces" role="group" hidden
             aria-label="${escapeHtml(t('Faces of the disc'))}">
          <button type="button" class="btn btn-ghost btn-sm" data-disc-face="front" aria-pressed="false">${escapeHtml(t('The front'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-disc-face="back" aria-pressed="false">${escapeHtml(t('The back'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-disc-face="both" aria-pressed="false">${escapeHtml(t('Both side by side'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-disc-face="rim" aria-pressed="false">${escapeHtml(t('The rim'))}</button>
        </div>
        <figure class="disc-faces-picture" id="disc-faces-picture" hidden>
          <button type="button" class="disc-faces-close" id="disc-faces-close" data-panel-close
                  aria-label="${escapeHtml(t('Close Both faces'))}">×</button>
          <img id="disc-faces-image" alt="">
          <figcaption id="disc-faces-caption"></figcaption>
          <a class="text-btn" id="disc-faces-save" download>${escapeHtml(t('Save this picture'))}</a>
        </figure>
        <aside class="continent-panel continent-dossier" id="continent-dossier" hidden
               aria-labelledby="continent-dossier-title"></aside>
        <aside class="continent-panel continent-focus" id="continent-focus" hidden
               aria-labelledby="continent-focus-title"></aside>
        <aside class="continent-panel continent-plates" id="continent-plates" hidden
               aria-labelledby="continent-plates-title"></aside>
        <canvas class="continent-locator" id="continent-locator" hidden
                aria-label="${escapeHtml(t('Where this map lies on the world: click to go there'))}"></canvas>
        <p class="continent-note" id="continent-note" role="status" aria-live="polite"></p>
        <p class="continent-handoff" id="continent-handoff" hidden>
          <span id="continent-handoff-text"></span>
          <button type="button" class="continent-handoff-back" id="continent-handoff-back"
                  title="${escapeHtml(t('Back to the World map'))}"
                  aria-label="${escapeHtml(t('Back to the World map'))}">${escapeHtml(t('World map'))}</button>
        </p>
        <p class="continent-drawing" id="continent-drawing" role="status" hidden>${escapeHtml(t('Drawing the map…'))}</p>
        <div class="continent-find-pop" id="continent-find" role="search" hidden>
          <div class="continent-find-row">
            <label class="continent-field"><span class="sr-only">${escapeHtml(t('Find'))}</span>
              <input type="search" id="continent-find-input" autocomplete="off" spellcheck="false"
                     placeholder="${escapeHtml(t('A name on this continent'))}"
                     aria-controls="continent-find-results"></label>
            <button type="button" class="continent-panel-close" id="continent-find-close" data-panel-close
                    aria-label="${escapeHtml(t('Close Find places'))}">×</button>
          </div>
          <button type="button" class="text-btn continent-find-world" id="continent-find-world">${escapeHtml(t('Search every place of the world'))}</button>
          <div class="continent-find-results" id="continent-find-results" hidden
               aria-label="${escapeHtml(t('Places found'))}"></div>
        </div>`;
      const container = el('map-container');
      if (container?.parentElement === viewport) container.after(stage); else viewport.prepend(stage);
      // The status line ("Leonida: 791 m cells, simulated") reads with the
      // World map's own key and scale in the readout stack at the bottom
      // left: at the foot of the map's middle it stood over the map itself.
      const readout = el('map-dock-readout');
      if (readout) readout.prepend(el('continent-note'));
      canvas = stage.querySelector('canvas');
      fitIntoShell();
      wireStage();
      return stage;
    }

    /* One map shell (docs/design/one-map-shell.md): what only a closer map
       has stands in the World map's own slots, beside the World control it
       stands for, and shows while a closer map is open
       (body.continent-map-open, continent-maps.css). */
    function fitIntoShell() {
      const part = (html) => {
        const holder = doc.createElement('div');
        holder.innerHTML = html.trim();
        return holder.firstElementChild;
      };
      // The scope, after Find places at the end of the top rail (on a phone
      // that is the rail's second row): World › continent › here.
      const scope = part(`<nav class="continent-scope" id="continent-scope" aria-label="${escapeHtml(t('Map scope'))}">
          <button type="button" class="continent-scope-world" id="continent-scope-world"
                  title="${escapeHtml(t('Back to the world (Esc)'))}">${escapeHtml(t('World'))}</button>
          <span class="continent-scope-dot" aria-hidden="true">›</span>
          <button type="button" class="continent-scope-continent" id="continent-scope-continent" hidden></button>
          <span class="continent-scope-dot continent-scope-dot-continent" aria-hidden="true" hidden>›</span>
          <span class="continent-scope-here" id="continent-scope-here" aria-current="page"></span>
        </nav>`);
      const finder = el('btn-place-finder');
      if (finder) finder.after(scope); else (el('world-task-rail') || stage).appendChild(scope);
      // The season of a layer that has seasons, beside its title in Map layers.
      const season = part(`<label class="continent-season" id="continent-season-field" hidden>
          <span>${escapeHtml(t('Season'))}</span>
          <select id="continent-season-select"></select></label>`);
      const title = el('active-map-view-title');
      if (title) title.after(season); else stage.appendChild(season);
      // The map's own projections where Map appearance has the World's.
      const projection = part(`<label class="map-detail-control map-projection-control continent-projection-control"
                 id="continent-projection-control">
          <span>${escapeHtml(t('Projection'))}</span>
          <select id="continent-projection-select" aria-label="${escapeHtml(t('Map projection'))}"></select></label>`);
      const worldProjection = el('map-projection-control');
      if (worldProjection) worldProjection.after(projection); else stage.appendChild(projection);
      // The map's own detail in the resolution line at the top right.
      const resolution = part(`<span class="map-resolution-badge continent-resolution" id="continent-resolution"
                role="status" aria-live="polite">
          <span class="continent-cells" id="continent-cells" hidden></span>
          <span class="continent-detail" id="continent-detail" hidden
                title="${escapeHtml(t('This view’s field is computed on the world and resampled; the coast, rivers and names are the map’s own'))}">${escapeHtml(t('Drawn at world detail'))}</span>
          <button type="button" class="text-btn continent-finer" id="continent-finer" hidden
                  title="${escapeHtml(t('Build finer detail for the place on screen, within the disk budget'))}">${escapeHtml(t('Finer detail here'))}</button>
        </span>`);
      const badge = el('map-resolution-badge');
      if (badge) badge.after(resolution); else stage.appendChild(resolution);
      // The map's own names, places, borders and roads where Map appearance
      // has the World's Borders and places; its rivers are Map aids' Rivers.
      const overlays = part(`<div class="map-political-layers continent-overlay-layers" id="continent-overlay-layers">
          <details class="map-political-fold continent-overlays">
            <summary><strong class="map-political-title">${escapeHtml(t('Borders and places'))}</strong></summary>
            <div class="map-political-list">
              <label><input type="checkbox" id="continent-labels-toggle" data-overlay="labels" checked> <span>${escapeHtml(t('Names'))}</span></label>
              <label><input type="checkbox" data-overlay="places" checked> <span>${escapeHtml(t('Places'))}</span></label>
              <label><input type="checkbox" data-overlay="borders" checked> <span>${escapeHtml(t('Borders'))}</span></label>
              <label><input type="checkbox" data-overlay="roads" checked> <span>${escapeHtml(t('Roads'))}</span></label>
            </div>
          </details>
          <button type="button" class="text-btn" data-style-packs-open>${escapeHtml(t('Style packs'))}</button>
          <button type="button" class="text-btn" data-colour-ramps-open>${escapeHtml(t('Colour ramps'))}</button>
          <details class="map-political-fold continent-shores" id="continent-shores" hidden>
            <summary><strong class="map-political-title">${escapeHtml(t('Blocky coasts'))}</strong></summary>
            <div class="map-political-list">
              <button type="button" class="text-btn" id="continent-shore-scan">${escapeHtml(t('Scan coasts'))}</button>
              <button type="button" class="text-btn" id="continent-shore-rebuild" hidden>${escapeHtml(t('Regenerate selected'))}</button>
              <p class="side-note" id="continent-shore-note" hidden></p>
              <div class="continent-shore-list" id="continent-shore-list"></div>
            </div>
          </details>
          <details class="map-political-fold continent-mountains" id="continent-mountains" hidden>
            <summary><strong class="map-political-title">${escapeHtml(t('Mountains and foothills'))}</strong></summary>
            <div class="map-political-list">
              <p class="side-note">${escapeHtml(t('Finest detail along every range, its foothills and the plain at their foot, ringed by Fine detail; the rest of the map stays as it is.'))}</p>
              <button type="button" class="text-btn" id="continent-mountains-build">${escapeHtml(t('Build mountain detail'))}</button>
            </div>
          </details>
          <details class="map-political-fold continent-look" id="continent-look">
            <summary><strong class="map-political-title">${escapeHtml(t('Map frame'))}</strong></summary>
            <div class="map-political-list continent-look-controls">
              <label>
                <span>${escapeHtml(t('Map frame'))}</span>
                <select id="continent-frame-select" aria-label="${escapeHtml(t('Map frame'))}">
                  <option value="none">${escapeHtml(t('None'))}</option>
                  <option value="parchment">${escapeHtml(t('Parchment'))}</option>
                  <option value="nautical">${escapeHtml(t('Nautical chart'))}</option>
                  <option value="brass">${escapeHtml(t('Antique brass'))}</option>
                  <option value="blueprint">${escapeHtml(t('Survey blueprint'))}</option>
                  <option value="telemetry">${escapeHtml(t('Sci-fi telemetry'))}</option>
                </select>
              </label>
              <label>
                <span>${escapeHtml(t('Name placement'))}</span>
                <select id="continent-name-place" aria-label="${escapeHtml(t('Name placement'))}">
                  <option value="map">${escapeHtml(t('On map only'))}</option>
                  <option value="border">${escapeHtml(t('On the map border'))}</option>
                </select>
              </label>
            </div>
          </details>
          <details class="map-political-fold continent-biome-tints" id="continent-biome-tints">
            <summary><strong class="map-political-title">${escapeHtml(t('Biome tints'))}</strong></summary>
            <div class="map-political-list">
              <p class="side-note">${escapeHtml(t('These sliders tint the Biomes view. The saved world stays as it is.'))}</p>
              ${BIOME_TINTS.map(([id, label]) => `<label class="continent-tint"><span>${escapeHtml(t(label))}</span><input type="range" min="0" max="100" value="100" data-biome-tint="${id}" aria-label="${escapeHtml(t(label))}"></label>`).join('')}
            </div>
          </details>
          <details class="map-political-fold continent-canopy" id="continent-canopy">
            <summary><strong class="map-political-title">${escapeHtml(t('Tree canopy'))}</strong></summary>
            <div class="map-political-list continent-canopy-controls">
              <p class="side-note">${escapeHtml(t('Close up, tree crowns from this map’s tree, shrub and grass cover, thinner on steep ground and along streams. The saved world stays as it is.'))}</p>
              <button type="button" class="text-btn" id="continent-canopy-show" aria-pressed="false"
                      data-tip="Show this map’s Tree canopy view; press again for the view you had.">${escapeHtml(t('Show tree canopy'))}</button>
              <label class="continent-tint" for="continent-canopy-opacity">
                <span class="continent-canopy-label"><span>${escapeHtml(t('Canopy opacity'))}</span>
                  <output id="continent-canopy-value" for="continent-canopy-opacity"></output></span>
                <input type="range" id="continent-canopy-opacity" min="${CANOPY_OPACITY.min}" max="${CANOPY_OPACITY.max}"
                       step="${CANOPY_OPACITY.step}" value="${CANOPY_OPACITY.fallback}" aria-label="${escapeHtml(t('Canopy opacity'))}">
              </label>
            </div>
          </details>
          <p class="side-note continent-appearance-note">${escapeHtml(t('The World map’s detail, sharpening, detail preview, time strip, lettering and symbols wait on the World map; this map’s finer detail is in the line at the top right, and its symbols are drawn on its large map and Render Studio sheet.'))}</p>
        </div>`);
      doc.addEventListener('cartovox:map-name-style', () => {
        if (!open) return;
        if (overLayer?.names) overLayer.names.zoom = null;
        draw();
      });
      const political = el('map-political-layers');
      if (political) political.after(overlays); else stage.appendChild(overlays);
      // The map's own exports open from the dock's Export.
      const exports = part(`<div class="continent-export-items" id="continent-export-items" role="menu" hidden
             aria-label="${escapeHtml(t('Export this map'))}">
          <button type="button" role="menuitem" data-continent-export="large-map">${escapeHtml(t('Large map'))}</button>
          <button type="button" role="menuitem" data-continent-export="seasonal-plates"
                  id="continent-export-seasonal-plates" hidden>${escapeHtml(t('Seasonal plates'))}</button>
          <button type="button" role="menuitem" data-continent-export="plates">${escapeHtml(t('Atlas plates'))}</button>
          <button type="button" role="menuitem" data-continent-export="field-plate">${escapeHtml(t('Field plate'))}</button>
          <button type="button" role="menuitem" data-continent-export="heightmap"
                  id="continent-export-heightmap">${escapeHtml(t('Heightmap, 16-bit greyscale PNG'))}</button>
          <button type="button" role="menuitem" data-continent-export="engine-pack"
                  id="continent-export-engine-pack">${escapeHtml(t('Game engine pack'))}</button>
          <button type="button" role="menuitem" data-continent-export="hex">
            ${escapeHtml(t('Hexcrawl or hex map'))}</button>
          <button type="button" role="menuitem" data-continent-export="print-tiles"
                  id="continent-export-print-tiles">${escapeHtml(t('Interlocking map tiles'))}</button>
          <button type="button" role="menuitem" data-continent-export="world" data-world-format="btn-dl-sea-chart">${escapeHtml(t('Sea chart poster of the whole world'))}</button>
          <button type="button" role="menuitem" data-continent-export="world">${escapeHtml(t('Exports of the whole world'))}</button>
        </div>`);
      const dropdown = el('btn-export-dropdown')?.parentElement;
      if (dropdown) dropdown.appendChild(exports); else stage.appendChild(exports);
      // Explore in 3D is a viewer, not a file: it stands in Tools › Viewing
      // beside the World map's 3D terrain, not in Export (UI audit 2.2).
      const explore = part(`<button type="button" class="btn btn-ghost btn-sm world-task-action"
                  id="continent-explore-3d" aria-haspopup="dialog"
                  title="${escapeHtml(t('Fly over this map in 3D, keep views and film a flight'))}">
          <svg class="icon" aria-hidden="true"><use href="#i-route"/></svg>
          <span>${escapeHtml(t('Explore in 3D'))}</span></button>`);
      explore.setAttribute('aria-label', t('Explore in 3D'));
      const voxels = el('btn-open-voxels');
      if (voxels) voxels.after(explore); else exports.prepend(explore);
      explore.addEventListener('click', () => openExplore3d());
      for (const node of [scope, season, projection, resolution, overlays, exports, explore]) {
        node.classList.add('continent-shell-part');
      }
    }

    /* The living world over the open map: the Weather panel's year, the
       Satellite look's clouds and night, the weather at a point. */
    function living() {
      if (!livingLayer && win.AtlasContinentWeather) {
        livingLayer = win.AtlasContinentWeather.create({ document: doc, window: win,
          redraw: () => draw(), current: () => open });
      }
      return livingLayer;
    }

    /* The screen as the open map shows it, for the grid and Measure: its
       size, and latitude and longitude to and from its pixels through the
       map's own frame. */
    function screenView() {
      const { width, height } = size();
      const frame = open.info.frame;
      const camera = open.camera;
      const box = canvas.getBoundingClientRect();
      const relative = node => {
        const rect = node?.offsetParent ? node.getBoundingClientRect() : null;
        return rect ? { x: rect.left - box.left, y: rect.top - box.top, width: rect.width, height: rect.height } : null;
      };
      return {
        width, height,
        // The map's own rectangle on screen, and what floats over it.
        frame: { x: (0 - camera.cx) * camera.scale + width / 2, y: (0 - camera.cy) * camera.scale + height / 2,
          width: frame.width * camera.scale, height: frame.height * camera.scale },
        avoid: [el('world-task-rail'), el('continent-find')].map(relative).filter(Boolean),
        // Whatever panel stands over a name's box ({x, y, width, height} on
        // the canvas), found as on the World map (map-extras.js coverOver).
        cover(label) {
          const sheet = el('continent-sheet');
          const found = win.AtlasMapExtras?.coverOver?.(doc, win,
            { left: label.x, top: label.y, right: label.x + label.width, bottom: label.y + label.height }, box,
            hit => Boolean(sheet?.contains?.(hit)) || hit === stage || Boolean(hit.contains?.(stage)));
          return found ? { x: found.left, y: found.top, width: found.right - found.left, height: found.bottom - found.top } : null;
        },
        project(lon, lat) {
          const at = laea()?.toFraction(frame, lat, lon);
          if (!at) return null;
          return [(at.fx * frame.width - camera.cx) * camera.scale + width / 2,
            (at.fy * frame.height - camera.cy) * camera.scale + height / 2];
        },
        unproject(x, y) {
          const place = laea()?.fromFraction(frame, (camera.cx + (x - width / 2) / camera.scale) / frame.width,
            (camera.cy + (y - height / 2) / camera.scale) / frame.height);
          return place && Number.isFinite(place.lat) ? place : null;
        },
      };
    }

    /* -- the World tools on the open map ---------------------------------

       Landmarks, Deposits and the Erosion Lab's overlay are drawn on the
       World map; while this map is open over it (a disc, whose hidden globe
       is never shown, or a continent or region), each hands its things here
       in the globe's degrees and they are drawn through the map's own
       plane, as its rivers and places are:

         points  [{ id, lat, lon, colour, shape?, radius?, label? }], a
                 `shape` an SVG path (a deposit's cut) round the place;
         lines   [{ points: [[lon, lat], ...], colour, width?, dash?, fill? }],
                 a `fill` colour filling the closed ring under its line;
         picture { url, opacity? }, an equirectangular picture of the whole
                 globe, laid on the frame;
         framePicture { canvas, rect, opacity? }, a picture already on this
                 map's plane: `rect` the part of the frame it covers, in
                 fractions of it ({ fx, fy, fw, fh });
         pointer { down, move, up } (info) => boolean, a tool drawing on the
                 map: each gets { x, y, place, event } (canvas pixels and the
                 globe's degrees under them, null off the map); a `down`
                 that answers true takes the press, so the map does not pan,
                 and the `move`s and the `up` that follow;
         onPick  (id) => void, for a point clicked;
         onPlace (lat, lon) => void, while the tool places something (a
                 deposit being added or moved): the next click on the map
                 is its spot, in the globe's degrees.

       Nothing past the rim is drawn. `null` takes the tool's layer away. */
    function setToolLayer(id, spec) {
      if (spec) toolLayers.set(id, { ...spec, laid: toolLayers.get(id)?.laid || null });
      else toolLayers.delete(id);
      draw();
    }

    function onMap(lat, lon) {
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) return false;
      const disc = open?.info.disc;
      if (disc?.globe_radius_km) return discPlane.inside(disc, lat, lon);
      const at = laea()?.toFraction(open.info.frame, lat, lon);
      return Boolean(at && at.fx >= 0 && at.fx <= 1 && at.fy >= 0 && at.fy <= 1);
    }

    /* A tool's picture of the globe laid on the frame once, masked to the
       disc; redrawn when it is ready. */
    function laidPicture(layer) {
      const url = layer.picture?.url;
      if (!url) return null;
      if (layer.laid?.url === url) return layer.laid.canvas;
      const current = open;
      layer.laid = { url, canvas: null };
      loadImage(url).then(image => {
        if (open !== current || layer.laid?.url !== url) return;
        const pixels = globePixels(image);
        const frame = current.info.frame;
        const scale = Math.min(1, 768 / Math.max(frame.width, frame.height));
        const disc = current.info.disc;
        layer.laid.canvas = pixels && layFlat(pixels, {
          width: Math.max(1, Math.round(frame.width * scale)), height: Math.max(1, Math.round(frame.height * scale)),
        }, (fx, fy) => {
          const place = laea()?.fromFraction(frame, fx, fy);
          return place && (!disc?.globe_radius_km || discPlane.inside(disc, place.lat, place.lon)) ? place : null;
        }, [0, 0, 0, 0]);
        draw();
      }).catch(() => { if (layer.laid?.url === url) layer.laid = null; });
      return null;
    }

    /* Where each of a tool layer's points and line vertices sits on the
       open map's frame (fractions of it) and whether it is on the map:
       found once per layer and frame, not twice a point every frame of a
       pan (perf review P7, Dec 2026). */
    function toolPlaces(layer) {
      const frame = open.info.frame;
      const disc = open.info.disc?.globe_radius_km ? open.info.disc : null;
      const held = layer.places;
      if (held && held.frame === frame && held.disc === disc && held.points === layer.points
        && held.lines === layer.lines) return held;
      const projection = laea();
      const fraction = (lat, lon) => {
        if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
        const at = projection?.toFraction(frame, lat, lon);
        return at && Number.isFinite(at.fx) && Number.isFinite(at.fy) ? at : null;
      };
      const inside = (at, lat, lon) => Boolean(at) && (disc ? discPlane.inside(disc, lat, lon)
        : at.fx >= 0 && at.fx <= 1 && at.fy >= 0 && at.fy <= 1);
      const rows = [];
      for (const point of layer.points || []) {
        const at = fraction(point.lat, point.lon);
        if (inside(at, point.lat, point.lon)) rows.push({ point, fx: at.fx, fy: at.fy });
      }
      const lines = new Map();
      for (const line of layer.lines || []) {
        lines.set(line, (line.points || []).map(([lon, lat]) => {
          const at = fraction(lat, lon);
          return at ? [at.fx, at.fy, inside(at, lat, lon)] : null;
        }));
      }
      layer.places = { frame, disc, points: layer.points, lines: layer.lines, rows, vertices: lines };
      return layer.places;
    }

    function paintToolLayers(ctx, view) {
      for (const layer of toolLayers.values()) {
        // On the map's own plane (not a projection sheet), each point's
        // place on the frame is held (toolPlaces).
        const places = view.sheet ? null : toolPlaces(layer);
        const placed = places ? { points: places.rows } : null;
        const vertex = (line, index, lon, lat, needInside) => {
          if (!places) {
            if (needInside && !onMap(lat, lon)) return null;
            return view.project(lon, lat);
          }
          const at = places.vertices.get(line)?.[index];
          if (!at || (needInside && !at[2])) return null;
          return [view.frame.x + at[0] * view.frame.width, view.frame.y + at[1] * view.frame.height];
        };
        const own = layer.framePicture;
        if (own?.canvas && view.sheet) {
          // On a projection sheet the picture is warped onto it once.
          const warped = sheetPicture(own, view.sheet);
          if (warped) {
            ctx.save();
            ctx.globalAlpha = Number(own.opacity ?? 1);
            ctx.imageSmoothingEnabled = true;
            ctx.drawImage(warped, view.sheet.box.x, view.sheet.box.y, view.sheet.box.width, view.sheet.box.height);
            ctx.restore();
          }
        } else if (own?.canvas) {
          const rect = own.rect || { fx: 0, fy: 0, fw: 1, fh: 1 };
          ctx.save();
          ctx.globalAlpha = Number(own.opacity ?? 1);
          ctx.imageSmoothingEnabled = false;
          ctx.drawImage(own.canvas, view.frame.x + rect.fx * view.frame.width, view.frame.y + rect.fy * view.frame.height,
            rect.fw * view.frame.width, rect.fh * view.frame.height);
          ctx.restore();
        }
        const laid = view.sheet ? null : laidPicture(layer);
        if (laid) {
          ctx.save();
          ctx.globalAlpha = Number(layer.picture.opacity ?? 0.75);
          ctx.imageSmoothingEnabled = true;
          ctx.drawImage(laid, view.frame.x, view.frame.y, view.frame.width, view.frame.height);
          ctx.restore();
        }
        for (const line of layer.lines || []) {
          ctx.save();
          if (line.clipToFrame && !view.sheet) {
            ctx.beginPath();
            ctx.rect(view.frame.x, view.frame.y, view.frame.width, view.frame.height);
            ctx.clip();
          }
          if (line.fill) {
            // A filled line (True size's silhouette) is filled through every
            // point the frame can project, held to the map's own rectangle,
            // so a shape half off the map is still filled where it shows.
            ctx.beginPath();
            ctx.rect(view.frame.x, view.frame.y, view.frame.width, view.frame.height);
            ctx.clip();
            ctx.beginPath();
            let started = false;
            for (const [index, [lon, lat]] of (line.points || []).entries()) {
              const at = vertex(line, index, lon, lat, false);
              if (!at) continue;
              if (started) ctx.lineTo(at[0], at[1]); else ctx.moveTo(at[0], at[1]);
              started = true;
            }
            ctx.closePath();
            ctx.fillStyle = line.fill;
            ctx.fill('evenodd');
          }
          ctx.strokeStyle = line.colour || 'rgba(120, 82, 44, 0.85)';
          ctx.lineWidth = line.width || 1.4;
          ctx.setLineDash(line.dash || []);
          ctx.beginPath();
          let pen = false;
          for (const [index, [lon, lat]] of (line.points || []).entries()) {
            const at = vertex(line, index, lon, lat, !line.clipToFrame);
            if (!at) { pen = false; continue; }
            if (pen) ctx.lineTo(at[0], at[1]); else ctx.moveTo(at[0], at[1]);
            pen = true;
          }
          ctx.stroke();
          ctx.restore();
        }
        // Taken label boxes in a grid of LABEL_CELL px cells: one look at
        // the few boxes near a label, not at every label drawn before it.
        const taken = new Map();
        const LABEL_CELL = 64;
        const clash = box => {
          for (let cx = Math.floor(box[0] / LABEL_CELL); cx <= Math.floor(box[2] / LABEL_CELL); cx += 1) {
            for (let cy = Math.floor(box[1] / LABEL_CELL); cy <= Math.floor(box[3] / LABEL_CELL); cy += 1) {
              for (const other of taken.get(`${cx}|${cy}`) || []) {
                if (box[0] < other[2] && box[2] > other[0] && box[1] < other[3] && box[3] > other[1]) return true;
              }
            }
          }
          return false;
        };
        const take = box => {
          for (let cx = Math.floor(box[0] / LABEL_CELL); cx <= Math.floor(box[2] / LABEL_CELL); cx += 1) {
            for (let cy = Math.floor(box[1] / LABEL_CELL); cy <= Math.floor(box[3] / LABEL_CELL); cy += 1) {
              const key = `${cx}|${cy}`;
              if (!taken.has(key)) taken.set(key, []);
              taken.get(key).push(box);
            }
          }
        };
        const mx = 20 + (bakeMargin?.x || 0);
        const my = 20 + (bakeMargin?.y || 0);
        layer.drawn = [];
        for (const row of placed ? placed.points : (layer.points || [])) {
          let point, x, y;
          if (placed) {
            // Camera arithmetic only: where the point sits on the frame was
            // found once (toolPlaces).
            point = row.point;
            x = view.frame.x + row.fx * view.frame.width;
            y = view.frame.y + row.fy * view.frame.height;
            if (x < -mx || y < -my || x > view.width + mx || y > view.height + my) continue;
          } else {
            point = row;
            if (!onMap(point.lat, point.lon)) continue;
            const at = view.project(point.lon, point.lat);
            if (!at || at[0] < -mx || at[1] < -my || at[0] > view.width + mx || at[1] > view.height + my) continue;
            [x, y] = at;
          }
          ctx.save();
          ctx.translate(x, y);
          ctx.fillStyle = point.colour || '#e4b85f';
          ctx.strokeStyle = 'rgba(250, 247, 238, 0.95)';
          ctx.lineWidth = 2;
          if (point.shape && typeof Path2D !== 'undefined') {
            let path = toolShapes.get(point.shape);
            if (!path) {
              if (toolShapes.size > 4096) toolShapes.clear();
              path = new Path2D(point.shape);
              toolShapes.set(point.shape, path);
            }
            ctx.stroke(path);
            ctx.fill(path);
          } else {
            ctx.beginPath();
            ctx.arc(0, 0, point.radius || 4.5, 0, Math.PI * 2);
            ctx.stroke();
            ctx.fill();
          }
          ctx.restore();
          layer.drawn.push({ id: point.id, x, y });
          if (!point.label) continue;
          ctx.font = '500 12px Archivo, sans-serif';
          // Measured again once the interface's fonts have loaded.
          const widthKey = `${doc.fonts?.status === 'loaded' ? 1 : 0}|${point.label}`;
          let textWidth = toolLabelWidths.get(widthKey);
          if (textWidth === undefined) {
            if (toolLabelWidths.size > 20000) toolLabelWidths.clear();
            textWidth = ctx.measureText(point.label).width;
            toolLabelWidths.set(widthKey, textWidth);
          }
          const box = [x + 6, y - 8, x + 10 + textWidth, y + 8];
          if (clash(box)) continue;
          take(box);
          ctx.lineWidth = 3;
          ctx.strokeStyle = 'rgba(250, 247, 238, 0.9)';
          ctx.fillStyle = 'rgba(24, 26, 30, 0.95)';
          ctx.textAlign = 'left';
          ctx.textBaseline = 'middle';
          ctx.strokeText(point.label, x + 8, y);
          ctx.fillText(point.label, x + 8, y);
        }
      }
    }

    /* A tool drawing on the map (a layer's `pointer`): the press it took,
       and the place under the pointer for it. */
    let toolPress = null;

    function toolPointer(phase, event) {
      if (!open || !canvas || (open.projection !== 'laea' && !sheetGeometry())) return false;
      const rect = canvas.getBoundingClientRect();
      const x = event.clientX - rect.left;
      const y = event.clientY - rect.top;
      const info = { x, y, place: placeAt(event.clientX, event.clientY), event };
      if (phase === 'down') {
        for (const layer of toolLayers.values()) {
          if (layer.pointer?.down?.(info)) {
            toolPress = layer;
            return true;
          }
        }
        return false;
      }
      const layer = toolPress || [...toolLayers.values()].find(row => row.pointer?.move);
      if (!layer?.pointer) return false;
      if (phase === 'up') {
        toolPress = null;
        return Boolean(layer.pointer.up?.(info));
      }
      return Boolean(layer.pointer.move?.(info)) && layer === toolPress;
    }

    /* The globe's degrees under a point of the screen (client pixels), on
       the map's own frame or the projection sheet shown; null off the map,
       past a disc's rim or past the map on a sheet. */
    function placeAt(clientX, clientY) {
      if (!open?.camera || !canvas) return null;
      const rect = canvas.getBoundingClientRect();
      if (open.projection !== 'laea') return sheetPlaceAt(clientX - rect.left, clientY - rect.top);
      const { width, height } = size();
      const camera = open.camera;
      const frame = open.info.frame;
      const fx = (camera.cx + (clientX - rect.left - width / 2) / camera.scale) / frame.width;
      const fy = (camera.cy + (clientY - rect.top - height / 2) / camera.scale) / frame.height;
      if (!(fx >= 0 && fx <= 1 && fy >= 0 && fy <= 1)) return null;
      const place = laea()?.fromFraction(frame, fx, fy);
      return place && onMap(place.lat, place.lon) ? place : null;
    }

    /* How the open projection sheet carries points to and from the globe
       (world/continent_projections.py sheet_geometry, sheetProjection),
       fetched once per projection; null until it has come, and on the
       map's own frame. */
    function sheetGeometry() {
      if (!open || open.projection === 'laea') return null;
      const held = open.sheetGeometry;
      if (held?.projection === open.projection) return held.value;
      const current = open;
      const entry = { projection: open.projection, value: null };
      open.sheetGeometry = entry;
      void getJson(`${subjectRoute(open, 'tile')}&kind=projection-geometry&projection=${encodeURIComponent(open.projection)}&symbols=1`
        + `&rev=${open.info.revision}`).then(({ ok, body }) => {
        if (!ok || open !== current || current.sheetGeometry !== entry) return;
        entry.value = sheetProjection(body);
        draw();
      });
      return null;
    }

    /* The globe's degrees under a point of the canvas (CSS pixels) on the
       projection sheet; null past the map or before the sheet is drawn. */
    function sheetPlaceAt(x, y) {
      const geometry = sheetGeometry();
      const box = open?.sheetBox;
      if (!geometry || !box || !(box.width > 0) || !(box.height > 0)) return null;
      const sx = (x - box.x) / box.width;
      const sy = (y - box.y) / box.height;
      if (!(sx >= 0 && sx <= 1 && sy >= 0 && sy <= 1)) return null;
      const [x0, x1, y0, y1] = geometry.box;
      const place = geometry.inverse(x0 + sx * (x1 - x0), y1 - sy * (y1 - y0));
      return place && onMap(place.lat, place.lon) ? place : null;
    }

    /* A point of the globe on the projection sheet, in the canvas's CSS
       pixels; null on a globe's far side or before the sheet is drawn. */
    function sheetScreen(lat, lon) {
      const geometry = sheetGeometry();
      const box = open?.sheetBox;
      if (!geometry || !box) return null;
      const at = geometry.forward(lat, lon);
      if (!at) return null;
      const [x0, x1, y0, y1] = geometry.box;
      return [box.x + (at[0] - x0) / (x1 - x0) * box.width, box.y + (y1 - at[1]) / (y1 - y0) * box.height];
    }

    /* Kilometres per screen pixel across the middle of the projection
       sheet shown, along the ground. */
    function sheetKmPerPixel() {
      const box = open?.sheetBox;
      if (!box) return null;
      const reach = Math.max(4, Math.min(40, box.width / 8));
      const cx = box.x + box.width / 2;
      const cy = box.y + box.height / 2;
      const a = sheetPlaceAt(cx - reach / 2, cy);
      const b = sheetPlaceAt(cx + reach / 2, cy);
      if (!a || !b) return null;
      const rad = Math.PI / 180;
      const h = Math.sin((b.lat - a.lat) * rad / 2) ** 2
        + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin((b.lon - a.lon) * rad / 2) ** 2;
      const km = 2 * Number(open.info.frame.radius_km || 6371) * Math.asin(Math.min(1, Math.sqrt(h)));
      return km > 0 ? km / reach : null;
    }

    /* The tool layers' view of a projection sheet: points through its
       projection, pictures warped onto it. */
    function sheetView(width, height) {
      const geometry = sheetGeometry();
      if (!geometry || !open.sheetBox) return null;
      return { width, height, sheet: { geometry, box: open.sheetBox },
        project: (lon, lat) => sheetScreen(lat, lon), unproject: sheetPlaceAt };
    }

    /* A tool's picture on the map's own plane (a layer's `framePicture`)
       warped onto the projection sheet: each of its pixels read back to the
       globe and on to the frame. Kept until the picture or the sheet
       changes. */
    const warpedPictures = new WeakMap();
    function sheetPicture(own, sheetInfo) {
      const rect = own.rect || { fx: 0, fy: 0, fw: 1, fh: 1 };
      const key = `${rect.fx}|${rect.fy}|${rect.fw}|${rect.fh}`;
      const held = warpedPictures.get(own.canvas);
      if (held && held.geometry === sheetInfo.geometry && held.key === key) return held.canvas;
      const source = own.canvas.getContext?.('2d');
      if (!source || !doc.createElement || !(own.canvas.width > 0) || !(own.canvas.height > 0)) return null;
      const pixels = source.getImageData(0, 0, own.canvas.width, own.canvas.height).data;
      const aspect = sheetInfo.box.width / sheetInfo.box.height || sheetInfo.geometry.aspect;
      const width = aspect >= 1 ? SHEET_WARP_PX : Math.max(1, Math.round(SHEET_WARP_PX * aspect));
      const height = aspect >= 1 ? Math.max(1, Math.round(SHEET_WARP_PX / aspect)) : SHEET_WARP_PX;
      const out = doc.createElement('canvas');
      out.width = width;
      out.height = height;
      const paint = out.getContext('2d');
      const image = paint.createImageData(width, height);
      const [x0, x1, y0, y1] = sheetInfo.geometry.box;
      const frame = open.info.frame;
      const sw = own.canvas.width;
      const sh = own.canvas.height;
      for (let row = 0; row < height; row += 1) {
        const y = y1 - (row + 0.5) / height * (y1 - y0);
        for (let col = 0; col < width; col += 1) {
          const place = sheetInfo.geometry.inverse(x0 + (col + 0.5) / width * (x1 - x0), y);
          const at = place && laea()?.toFraction(frame, place.lat, place.lon);
          if (!at) continue;
          const u = Math.floor((at.fx - rect.fx) / rect.fw * sw);
          const v = Math.floor((at.fy - rect.fy) / rect.fh * sh);
          if (u < 0 || v < 0 || u >= sw || v >= sh) continue;
          const from = (v * sw + u) * 4;
          const to = (row * width + col) * 4;
          image.data[to] = pixels[from];
          image.data[to + 1] = pixels[from + 1];
          image.data[to + 2] = pixels[from + 2];
          image.data[to + 3] = pixels[from + 3];
        }
      }
      paint.putImageData(image, 0, 0);
      warpedPictures.set(own.canvas, { geometry: sheetInfo.geometry, key, canvas: out });
      return out;
    }

    /* A click on a tool's point: the last drawn, nearest, within reach. */
    function pickToolPoint(x, y) {
      let best = null;
      for (const layer of toolLayers.values()) {
        if (!layer.onPick) continue;
        for (const point of layer.drawn || []) {
          const far = Math.hypot(point.x - x, point.y - y);
          if (far <= 9 && (!best || far <= best.far)) best = { layer, id: point.id, far };
        }
      }
      if (!best) return false;
      best.layer.onPick(best.id);
      return true;
    }

    /* Tools > Close-up armed while this map is open (world-exploration.js
       setRegionLensArmed): the click is the spot to look closer at, on this
       map. The World map's close-up reads the coarse world cells, coarser
       than this map's own, and its lens left armed fired on the World map
       after the map was left (YouTube stream, 1:07). The map flies in on
       the spot; past Standard's cells its finer detail is built there
       (scheduleDetail, run when the flight comes to rest). */
    function closeUpAt(x, y) {
      if (!open || !appState().regionLensArmed) return false;
      win.setRegionLensArmed?.(false);
      if (open.projection !== 'laea') {
        zoomBy(CLOSE_UP_ZOOM, x, y);
        return true;
      }
      const { width, height } = size();
      const camera = open.camera;
      const frame = open.info.frame;
      const fx = (camera.cx + (x - width / 2) / camera.scale) / frame.width;
      const fy = (camera.cy + (y - height / 2) / camera.scale) / frame.height;
      flyTo(Math.min(1, Math.max(0, fx)), Math.min(1, Math.max(0, fy)), camera.scale * CLOSE_UP_ZOOM);
      return true;
    }

    /* A click while a tool places something: its spot, on the frame; on a
       projection sheet, the spot of the map's own frame the server reads
       under it (world/continent_projections.py sheet_point), as a reading
       of a sheet is taken. */
    function placeToolPoint(x, y) {
      const [layerId, layer] = [...toolLayers.entries()].find(([, row]) => row.onPlace) || [];
      if (!layer || !open) return false;
      if (open.projection !== 'laea') {
        const box = open.sheetBox;
        if (!box || open.sheet?.key !== sheet().key) return false;
        const sx = (x - box.x) / box.width;
        const sy = (y - box.y) / box.height;
        if (sx < 0 || sx > 1 || sy < 0 || sy > 1) return false;
        const current = open;
        void getJson(`${subjectRoute(current, 'cell')}&projection=${encodeURIComponent(current.projection)}`
          + `&sx=${sx.toFixed(6)}&sy=${sy.toFixed(6)}`).then(({ ok, body }) => {
          const placing = toolLayers.get(layerId)?.onPlace;
          if (open !== current || !placing) return;
          const lat = Number(body.latitude);
          const lon = Number(body.longitude);
          if (!ok || !onMap(lat, lon)) { note(t(body.error || 'That point is beyond this map; place it on the map itself.')); return; }
          placing(lat, lon);
        });
        return true;
      }
      const { width, height } = size();
      const camera = open.camera;
      const frame = open.info.frame;
      const fx = (camera.cx + (x - width / 2) / camera.scale) / frame.width;
      const fy = (camera.cy + (y - height / 2) / camera.scale) / frame.height;
      const place = fx >= 0 && fx <= 1 && fy >= 0 && fy <= 1 ? laea()?.fromFraction(frame, fx, fy) : null;
      if (!place || !onMap(place.lat, place.lon)) return false;
      layer.onPlace(place.lat, place.lon);
      return true;
    }

    function samplesInView(view) {
      if (!view) return [];
      const box = view.frame || view.sheet.box;
      const left = Math.max(0, box.x), top = Math.max(0, box.y);
      const right = Math.min(view.width, box.x + box.width);
      const bottom = Math.min(view.height, box.y + box.height);
      if (right <= left || bottom <= top) return [];
      const places = [];
      for (let row = 0; row <= 8; row++) {
        for (let col = 0; col <= 8; col++) {
          const place = view.unproject(left + (right - left) * col / 8, top + (bottom - top) * row / 8);
          if (place && onMap(place.lat, place.lon)) places.push(place);
        }
      }
      return places;
    }

    function hexView() {
      if (!open) return null;
      const frame = open.info.frame;
      const { width, height } = size();
      if (open.projection === 'laea') {
        const view = screenView();
        const box = view.frame;
        const scale = open.camera.scale;
        return {
          frame: box, kmPerPixel: frame.cell_km / scale,
          hexBounds: {
            left: Math.max(0, -box.x / scale), top: Math.max(0, -box.y / scale),
            right: Math.min(frame.width, (width - box.x) / scale),
            bottom: Math.min(frame.height, (height - box.y) / scale),
          },
          hexProject: (x, y) => [box.x + x * scale, box.y + y * scale],
        };
      }
      const view = sheetView(width, height);
      const points = samplesInView(view).map(({ lat, lon }) => laea()?.toFraction(frame, lat, lon)).filter(Boolean);
      if (!points.length) return null;
      const xs = points.map(point => point.fx * frame.width);
      const ys = points.map(point => point.fy * frame.height);
      return {
        kmPerPixel: sheetKmPerPixel(),
        hexBounds: { left: Math.min(...xs), top: Math.min(...ys), right: Math.max(...xs), bottom: Math.max(...ys) },
        hexProject(x, y) {
          const place = laea()?.fromFraction(frame, x / frame.width, y / frame.height);
          return place && onMap(place.lat, place.lon) ? view.project(place.lon, place.lat) : null;
        },
      };
    }

    function exportHexMap(km = grid()?.hexKm()) {
      if (!open) return;
      const { width, height } = size();
      const view = open.projection === 'laea' ? screenView() : sheetView(width, height);
      const places = samplesInView(view);
      if (places.length < 3) {
        note(t('Move the view onto the map before exporting hexes.'));
        return;
      }
      // Use the viewport's shortest arc so a region that straddles the
      // antimeridian exports its view instead of almost the whole planet.
      const lons = places.map(place => place.lon).sort((a, b) => a - b);
      const lats = places.map(place => place.lat);
      let widest = lons[0] + 360 - lons[lons.length - 1];
      let west = lons[0];
      for (let i = 1; i < lons.length; i++) {
        const gap = lons[i] - lons[i - 1];
        if (gap > widest) { west = lons[i]; widest = gap; }
      }
      const rounded = value => Number(value.toFixed(6));
      closeExportMenu();
      bridge().openHexMap?.({ km, bounds: { west: rounded(west), east: rounded(west + 360 - widest),
        north: rounded(Math.max(...lats)), south: rounded(Math.min(...lats)) } });
    }

    function viewerFor() {
      return Object.freeze({
        current: () => open,
        stage: () => stage,
        view: screenView, hexView, exportHex: exportHexMap,
        redraw: () => draw(),
        measure: () => measuring()?.setOn(true),
      });
    }

    function grid() {
      if (!gridLayer && win.AtlasContinentGrid && stage) {
        gridLayer = win.AtlasContinentGrid.create({ doc, win, viewer: viewerFor() });
      }
      return gridLayer;
    }

    function measuring() {
      if (!measurer && win.AtlasContinentMeasure && stage) {
        measurer = win.AtlasContinentMeasure.create({ doc, win, viewer: viewerFor() });
      }
      return measurer;
    }

    /* What continent-sculpt.js reads of the viewer and asks of it. */
    function sculpt() {
      if (!sculptor && win.AtlasContinentSculpt) {
        sculptor = win.AtlasContinentSculpt.create({ doc, win, viewer: Object.freeze({
          current: () => open,
          stage: () => stage,
          canvas: () => canvas,
          draw,
          reload,
          holdTiles,
          followUpdate,
          waitForHome: subject => matchesHome(subject, openingHome) ? openingHome.promise : null,
          kmToScreen: km => (open ? km / open.info.frame.cell_km * open.camera.scale : 0),
          /* The map's own pictures over a rectangle of frame cells, at the
             level the view draws, in frame cells under the caller's
             transform: a held island is drawn moved and turned with them. */
          groundPictures(ctx, rect) {
            if (!open) return;
            const level = levelFor(open.info, open.camera.scale, win.devicePixelRatio || 1);
            for (let depth = 0; depth <= level; depth += 1) {
              for (const tile of tilesFor(open.info, depth, rect.left, rect.top, rect.right, rect.bottom)) {
                const entry = image(tile);
                // Half a pixel over, as the map's own tiles are drawn.
                const extent = tile.span + 0.5 / open.camera.scale;
                if (entry.ready) ctx.drawImage(entry.picture, tile.cellX, tile.cellY, extent, extent);
              }
            }
          },
          screenToPlace(px, py) {
            if (!open) return null;
            const { width, height } = size();
            const frame = open.info.frame;
            const x = open.camera.cx + (px - width / 2) / open.camera.scale;
            const y = open.camera.cy + (py - height / 2) / open.camera.scale;
            const place = laea()?.fromFraction(frame, x / frame.width, y / frame.height);
            return place && Number.isFinite(place.lat) ? { lat: place.lat, lon: place.lon, x, y } : null;
          },
        }) });
      }
      return sculptor;
    }

    /* The open continent read again after its tiles were rebuilt: its new
       revision names new tiles, so the drawn ones are let go. */
    /* The continent's finer detail built or freed: its tiles are asked for
       again with the new revision, each drawn over the one it replaces until
       it comes, and its names, places and lines stay where they are (they
       do not depend on the detail). Anything more changed: reload. */
    async function refreshDetail() {
      if (!open) return false;
      const current = open;
      const { ok, body } = await getJson(current.region
        ? `/api/worlds/${encodeURIComponent(current.worldId)}/region-view?${subjectQuery(current)}`
        : `/api/worlds/${encodeURIComponent(current.worldId)}/continent-map?number=${current.number}`);
      if (!ok || open !== current) return false;
      if (body.revision !== current.info.revision) return reload();
      const before = current.info.detail?.revision;
      current.info = body;
      syncBar();
      if (body.detail?.revision !== before) current.sheet = null;
      draw();
      return true;
    }

    /* While the open map is brought up to date (an edit applied from its
       Sculpt), it is read again every UPDATE_WATCH_MS: each tile the update
       has finished moves its revision on (region_generation.shown_record),
       and the tiles are asked for again, each drawn over the one it
       replaces until it comes, so the map comes up to date tile by tile.
       Its names, places and lines wait for the update's end (reload). */
    function followUpdate(on) {
      win.clearInterval(updateWatch);
      updateWatch = 0;
      if (!on || !open) return;
      const current = open;
      let reading = false;
      const timer = win.setInterval(async () => {
        if (updateWatch !== timer || reading) return;
        if (open !== current) {
          followUpdate(false);
          return;
        }
        reading = true;
        try {
          const { ok, body } = await getJson(current.region
            ? `/api/worlds/${encodeURIComponent(current.worldId)}/region-view?${subjectQuery(current)}`
            : `/api/worlds/${encodeURIComponent(current.worldId)}/continent-map?number=${current.number}`);
          if (!ok || open !== current || updateWatch !== timer || !body.revision
            || body.revision === current.info.revision
            || JSON.stringify(body.frame) !== JSON.stringify(current.info.frame)) return;
          current.info = { ...current.info, revision: body.revision };
          stage?.setAttribute('data-revision', String(body.revision));
          draw();
        } finally {
          reading = false;
        }
      }, UPDATE_WATCH_MS);
      updateWatch = timer;
    }

    /* The open map read again whole. `standing`: its pictures stand until
       the new revision's come (the end of an update followed tile by tile,
       followUpdate), rather than the map going blank first. */
    async function reload({ standing = false } = {}) {
      if (!open) return false;
      const current = open;
      const { ok, body } = await getJson(current.region
        ? `/api/worlds/${encodeURIComponent(current.worldId)}/region-view?${subjectQuery(current)}`
        : `/api/worlds/${encodeURIComponent(current.worldId)}/continent-map?number=${current.number}`);
      if (!ok || open !== current) return false;
      const sameFrame = JSON.stringify(body.frame) === JSON.stringify(current.info.frame);
      current.info = body;
      if (!(standing && sameFrame)) dropTiles(current);
      if (!sameFrame && !current.region) fit();
      current.sheet = null;
      layer().reset(current.worldId, current.region
        ? { region: current.region, level: current.level } : current.number);
      syncBar();
      loadOverlays(current);
      draw();
      stage?.setAttribute('data-revision', String(body.revision || ''));
      return true;
    }

    function note(text) {
      const line = el('continent-note');
      if (line) line.textContent = text || '';
      // The line grows the readout stack, and the panels stand above it.
      if (stage && !stage.hidden) placePanels();
    }

    /* An unnamed region is called by its number in the region list
       (world/region_maps.py region_number), as its card there is. */
    function regionTitle(info) {
      return info?.name || (Number(info?.number) > 0
        ? t('Region {number}', { number: info.number }) : t('Region'));
    }

    /* A two-sided disc's face switch: shown on either face's map, the open
       face pressed (or the picture of both, while it is up). */
    function syncDiscFaces() {
      const box = el('disc-faces');
      if (!box) return;
      const disc = open?.info.disc;
      const sided = Boolean(open?.home && disc?.faces === 'two' && disc.back_region);
      box.hidden = !sided;
      if (!sided) {
        el('disc-faces-picture').hidden = true;
        return;
      }
      const picture = el('disc-faces-picture');
      const shown = picture.hidden ? (disc.face || 'front') : picture.dataset.view;
      for (const button of box.querySelectorAll('[data-disc-face]')) {
        button.setAttribute('aria-pressed', String(button.dataset.discFace === shown));
      }
    }

    async function showDiscFace(face) {
      const disc = open?.info.disc;
      if (!disc?.back_region) return;
      const picture = el('disc-faces-picture');
      if (face === 'front' || face === 'back') {
        picture.hidden = true;
        const region = face === 'back' ? disc.back_region : disc.region;
        if (region !== open.region) await openRegion(region, open.level, { home: true });
        syncDiscFaces();
        return;
      }
      const worldId = appState().activeWorldId;
      const url = `/api/worlds/${encodeURIComponent(worldId)}/disc-faces?view=${face}&size=720`;
      const image = el('disc-faces-image');
      image.src = url;
      image.alt = face === 'rim' ? t('The rim unrolled: the front’s margin above the Edge, the back’s below it')
        : t('The front and the back side by side, the back turned over so the rims meet');
      el('disc-faces-caption').textContent = face === 'rim'
        ? t('The Edge unrolled round the disc: the front’s margin above it, the back’s below, each column the same place round the rim.')
        : t('The front, and beside it the back as you would see it standing on it: the disc turned over, so the rims meet in the middle.');
      const save = el('disc-faces-save');
      save.href = url;
      save.setAttribute('download', face === 'rim' ? 'disc_rim.png' : 'disc_both_faces.png');
      picture.dataset.view = face;
      picture.hidden = false;
      syncDiscFaces();
    }

    function syncBar() {
      if (!open) return;
      syncDiscFaces();
      el('continent-scope-here').textContent = open.region ? regionTitle(open.info)
        : open.info.name || t('Continent {number}', { number: open.number });
      // A region or disc world's own map is the whole world, not a region of it.
      const disc = Boolean(open.home && open.info.disc);
      // Its name is the world's, already at the top of the window: said again
      // here, a long one folded the rail into two rows.
      const named = open.home && !disc;
      el('continent-scope-here').hidden = named;
      el('continent-find-input')?.setAttribute('placeholder', disc ? t('A name on this disc')
        : open.home ? t('A name in this world')
          : open.region ? t('A name in this region') : t('A name on this continent'));
      const back = el('continent-scope-world');
      // A region world's planet is shown only when asked for, by name; a
      // disc world's globe never: the disc is the world.
      back.hidden = disc;
      el('continent-scope')?.querySelector('.continent-scope-dot')?.toggleAttribute('hidden', disc || named);
      back.textContent = open.home ? t('Show the planet') : t('World');
      back.title = open.home ? t('Show the planet this region lies on (Esc)') : t('Back to the world (Esc)');
      // World › continent › region: the continent a region lies on, a step
      // up from it (its map, or the Continents panel where it is not built).
      const crumb = el('continent-scope-continent');
      const continent = open.region && !open.home ? open.info.continent : null;
      crumb.hidden = !continent;
      el('continent-scope')?.querySelector('.continent-scope-dot-continent')?.toggleAttribute('hidden', !continent);
      if (continent) {
        const name = continent.name || t('Continent {number}', { number: continent.number });
        crumb.textContent = name;
        crumb.dataset.number = String(continent.number);
        crumb.title = continent.status === 'generated' || continent.status === 'partial'
          ? t('Open the continent map of {name}', { name })
          : t('{name} has no continent map yet: build it in the Continents panel', { name });
      }
      const current = open.info.views.find(view => view.id === open.view);
      // Map layers' head names the open map's view, as it names the World's.
      const title = el('active-map-view-title');
      if (title && current) title.textContent = t(current.title);
      const seasonal = current?.seasonal;
      el('continent-season-field').hidden = !seasonal;
      el('continent-detail').hidden = current?.detail !== 'world';
      // A continent's Fine and Finest; a region's High and Ultra over the
      // level open (none over Ultra).
      el('continent-finer').hidden = !open.info.detail;
      syncFiner();
      // A disc is drawn on its own plane only: its globe's projections
      // would show the globe.
      // A flat world's map is its sheet: nothing to project.
      const sheetMap = Boolean(open.info.frame?.sheet);
      el('continent-projection-control').hidden = Boolean(open.info.disc) || sheetMap;
      // A disc's world is its disc: no exports of a globe behind it.
      const exports = el('continent-export-items');
      for (const item of exports?.querySelectorAll('[data-continent-export="world"]') || []) {
        item.hidden = Boolean(open.info.disc) || sheetMap;
      }
      const seasonalItem = el('continent-export-seasonal-plates');
      if (seasonalItem) seasonalItem.hidden = !(Boolean(open.info.disc) || sheetMap);
      el('continent-projection-select').innerHTML = (open.info.projections || [{ id: 'laea', title: 'Lambert azimuthal equal-area' }])
        .map(row => `<option value="${escapeHtml(row.id)}"${row.id === open.projection ? ' selected' : ''}>${escapeHtml(t(row.title))}</option>`).join('');
      syncCompare();
      syncCells();
      syncShell();
      el('continent-season-select').innerHTML = [`<option value="">${escapeHtml(t('The year'))}</option>`,
        ...open.info.seasons.map(season => `<option value="${season}"${season === open.season ? ' selected' : ''}>${escapeHtml(t(SEASON_LABELS[season] || season))}</option>`)].join('');
    }

    function setView(view, season = null, projection = undefined) {
      if (!open || !open.info.views.some(row => row.id === view)) return;
      // The view before the canopy, for its button's way back.
      if (view === CANOPY_VIEW && open.view !== CANOPY_VIEW) open.beforeCanopy = open.view;
      open.view = view;
      open.season = open.info.views.find(row => row.id === view)?.seasonal ? season : null;
      syncCanopy();
      if (projection !== undefined) open.projection = open.info.disc || open.info.frame?.sheet ? 'laea' : projection || 'laea';
      syncBar();
      markLibrary();
      win.renderMapLayerLegend?.(null);
      draw();
    }

    // -- Compare: two views either side of a divider ----------------------

    /* Compare (as the swipe of a GIS viewer): the View list's view left of
       a divider and a second view right of it, on the same ground and
       under the same names, rivers and borders; the divider is dragged
       across the map, or moved with the arrow keys. On the map's own frame
       only: a reprojected sheet is one picture. */
    function setCompare(on, view = null) {
      if (!open) return;
      if (!on) {
        open.compare = null;
      } else {
        const fallback = open.view === 'relief' ? 'biomes' : 'relief';
        const wanted = view || open.compare?.view || fallback;
        const row = open.info.views.find(item => item.id === wanted)
          || open.info.views.find(item => item.id !== open.view);
        if (!row) return;
        if (open.projection !== 'laea') setProjection('laea');
        open.compare = { view: row.id, at: open.compare?.at ?? 0.5 };
      }
      syncCompare();
      draw();
    }

    function syncCompare() {
      const swipe = el('continent-swipe');
      if (!swipe) return;
      const on = Boolean(open?.compare);
      if (open) win.AtlasMapShell?.instance?.press('btn-map-split', on);
      swipe.hidden = !on;
      if (!on) return;
      const left = open.info.views.find(row => row.id === open.view);
      el('continent-swipe-left').textContent = left ? t(left.title) : '';
      el('continent-swipe-select').innerHTML = viewOptions(open.info, open.compare.view);
      el('continent-swipe-grip').setAttribute('aria-valuenow', String(Math.round(open.compare.at * 100)));
    }

    /* The divider where the split is; hidden on a reprojected sheet. Its
       line runs from under the top rail to over the World dock at the
       foot of the map where it passes them, so it never crosses their
       controls. */
    function placeSwipe(width) {
      const swipe = el('continent-swipe');
      if (!swipe) return;
      const on = Boolean(open?.compare) && open.projection === 'laea';
      if (swipe.hidden === on) swipe.hidden = !on;
      if (!on) return;
      const left = Math.round(open.compare.at * width);
      swipe.style.left = `${left}px`;
      const box = stage.getBoundingClientRect();
      const x = box.left + left;
      const across = node => {
        const rect = node?.getBoundingClientRect();
        return rect && rect.height > 0 && x >= rect.left - SWIPE_CLEAR_PX && x <= rect.right + SWIPE_CLEAR_PX
          ? rect : null;
      };
      const bar = across(el('world-task-rail'));
      const dock = across(doc.getElementById('map-dock'));
      const top = bar ? Math.max(0, bar.bottom - box.top + SWIPE_CLEAR_PX) : 0;
      const bottom = dock && dock.top > box.top + top ? Math.max(0, box.bottom - dock.top + SWIPE_CLEAR_PX) : 0;
      swipe.style.top = `${Math.round(top)}px`;
      swipe.style.bottom = `${Math.round(bottom)}px`;
      fitSelect(el('continent-swipe-select'));
    }

    function moveSwipe(at) {
      if (!open?.compare) return;
      open.compare.at = Math.max(0.05, Math.min(0.95, at));
      el('continent-swipe-grip')?.setAttribute('aria-valuenow', String(Math.round(open.compare.at * 100)));
      draw();
    }

    function wireSwipe() {
      const grip = stage.querySelector('#continent-swipe-grip');
      let dragging = false;
      grip.addEventListener('pointerdown', event => {
        if (event.button !== 0) return;
        dragging = true;
        grip.setPointerCapture?.(event.pointerId);
        event.preventDefault();
      });
      grip.addEventListener('pointermove', event => {
        if (!dragging) return;
        const box = canvas.getBoundingClientRect();
        moveSwipe((event.clientX - box.left) / Math.max(1, box.width));
      });
      const end = () => { dragging = false; };
      grip.addEventListener('pointerup', end);
      grip.addEventListener('pointercancel', end);
      grip.addEventListener('keydown', event => {
        const step = { ArrowLeft: -0.02, ArrowRight: 0.02, PageDown: -0.1, PageUp: 0.1 }[event.key];
        if (!step || !open?.compare) return;
        event.preventDefault();
        moveSwipe(open.compare.at + step);
      });
      stage.querySelector('#continent-swipe-select').addEventListener('change', event => {
        setCompare(true, event.target.value);
      });
      stage.querySelector('#continent-swipe-close').addEventListener('click', () => setCompare(false));
      // A two-sided disc's faces (world/disc_faces.py): the front and the
      // back are each a map of their own; both at once is one picture.
      stage.querySelector('#disc-faces').addEventListener('click', event => {
        const face = event.target.closest?.('[data-disc-face]')?.dataset.discFace;
        if (face) showDiscFace(face);
      });
      stage.querySelector('#disc-faces-close').addEventListener('click', () => {
        el('disc-faces-picture').hidden = true;
        syncDiscFaces();
      });
      // The hand-off's way back: the World map where this map is looking.
      stage.querySelector('#continent-handoff-back').addEventListener('click', () => {
        if (open?.handoff) returnToWorld();
        else close();
      });
    }

    function setProjection(projection) {
      if (!open) return;
      open.projection = open.info.disc || open.info.frame?.sheet ? 'laea' : projection || 'laea';
      syncBar();
      win.renderMapLayerLegend?.(null);
      draw();
    }

    /* A reprojected sheet of the open view (world/continent_projections.py),
       fetched once for the view, projection and look it was drawn in. */
    function sheet() {
      // The grid's spacing and marked lines are drawn into the sheet.
      const lines = grid()?.sheetQuery() || '';
      const look = appearanceQuery();
      const key = `${open.view}|${open.season || ''}|${open.projection}|${choicesQuery()}|${open.overlays.labels}|${lines}|${detailQuery()}${look}`;
      if (open.sheet?.key === key) return open.sheet;
      const picture = new win.Image();
      const entry = { key, picture, ready: false, failed: false };
      const current = open;
      picture.onload = () => { entry.ready = true; if (open === current) draw(); };
      picture.onerror = () => {
        entry.failed = true;
        if (open !== current) return;
        note(t('This projection could not be drawn.'));
        draw();
      };
      picture.src = `${subjectRoute(open, 'tile')}&kind=projection&projection=${encodeURIComponent(open.projection)}`
        + `&view=${encodeURIComponent(open.view)}${open.season ? `&season=${open.season}` : ''}&px=1600&rev=${open.info.revision}${detailQuery()}${choicesQuery()}`
        + `&labels=${open.overlays.labels ? 1 : 0}&lang=${encodeURIComponent(win.__atlasInterfaceLanguage?.language?.() || 'en')}${lines}${look}`;
      open.sheet = entry;
      return entry;
    }

    /* The sheet over the canvas: as wide as the frame, centred on it, so
       panning and zooming move it as they move the map. */
    function paintSheet(ctx, width, height, ratio) {
      const entry = sheet();
      const camera = open.camera;
      const frame = open.info.frame;
      if (entry.ready && entry.picture.naturalWidth) {
        const cells = frame.width;
        const tall = cells * entry.picture.naturalHeight / entry.picture.naturalWidth;
        const x = ((0 - camera.cx) * camera.scale + width / 2) * ratio;
        const y = ((frame.height / 2 - tall / 2 - camera.cy) * camera.scale + height / 2) * ratio;
        ctx.drawImage(entry.picture, x, y, cells * camera.scale * ratio, tall * camera.scale * ratio);
        // Where the sheet lies on screen (CSS pixels), for readings on it.
        open.sheetBox = { x: x / ratio, y: y / ratio, width: cells * camera.scale, height: tall * camera.scale };
      }
      return entry.ready || entry.failed ? 0 : 1;
    }

    /* The query naming what is open: a continent's number, or a region's
       id and detail level. */
    function subjectQuery(current) {
      return current.region
        ? `region=${encodeURIComponent(current.region)}&level=${encodeURIComponent(current.level)}`
        : `number=${current.number}`;
    }

    function subjectRoute(current, name) {
      return `/api/worlds/${encodeURIComponent(current.worldId)}/${current.region ? 'region' : 'continent'}-${name}?${subjectQuery(current)}`;
    }

    /* The saved look, or the plain map when nothing has been chosen. */
    function readStoredLook() {
      let raw = null;
      try { raw = localStorage.getItem(SUBMAP_LOOK_KEY); } catch (_error) { raw = null; }
      let parsed = null;
      if (raw) {
        try { parsed = JSON.parse(raw); } catch (_error) { parsed = null; }
      }
      const theme = parsed && (parsed.theme === 'none' || FRAME_THEMES[parsed.theme]) ? parsed.theme : 'none';
      const names = parsed && parsed.names === 'border' ? 'border' : 'map';
      const tints = BIOME_TINTS.map((_, index) => {
        const number = Math.round(Number(parsed && parsed.tints ? parsed.tints[index] : NaN));
        return number >= 0 && number <= 100 ? number : 100;
      });
      return { theme, names, tints, canopy: canopyOpacity(parsed && parsed.canopy) };
    }

    /* An opacity held to the slider's range and steps; the default when
       none or an unreadable one is given. */
    function canopyOpacity(value) {
      const number = Number(value);
      if (value == null || value === '' || !Number.isFinite(number)) return CANOPY_OPACITY.fallback;
      const stepped = Math.round(number / CANOPY_OPACITY.step) * CANOPY_OPACITY.step;
      return Math.max(CANOPY_OPACITY.min, Math.min(CANOPY_OPACITY.max, stepped));
    }

    /* The Tree canopy's opacity on its tiles' addresses (`view`: the view
       a tile shows); every other view's address is as it was. */
    function canopyQuery(view) {
      return view === CANOPY_VIEW ? `&co=${submapLook.canopy}` : '';
    }

    function syncCanopy() {
      const slider = el('continent-canopy-opacity');
      if (slider) slider.value = String(submapLook.canopy);
      const shown = el('continent-canopy-value');
      if (shown) shown.textContent = localeNumber(submapLook.canopy / 100, { style: 'percent' });
      const button = el('continent-canopy-show');
      if (!button) return;
      const offered = Boolean(open?.info?.views?.some(row => row.id === CANOPY_VIEW));
      button.hidden = !offered;
      button.setAttribute('aria-pressed', String(open?.view === CANOPY_VIEW));
    }

    function writeLook() {
      try {
        localStorage.setItem(SUBMAP_LOOK_KEY, JSON.stringify(submapLook));
      } catch (_error) { /* a private window keeps the look for this sitting */ }
    }

    function syncLookControls() {
      const frame = el('continent-frame-select');
      if (frame) frame.value = submapLook.theme;
      const names = el('continent-name-place');
      if (names) names.value = submapLook.names;
      for (const slider of stage?.querySelectorAll('[data-biome-tint]') || []) {
        const index = BIOME_TINTS.findIndex(([id]) => id === slider.dataset.biomeTint);
        if (index >= 0) slider.value = String(submapLook.tints[index]);
      }
      syncCanopy();
    }

    /* Strengths below 100 tint only the Biomes view. All at 100 is the
       same tile address the view already used. */
    function biomeTintQuery() {
      if (!open || open.view !== 'biomes') return '';
      if (submapLook.tints.every(value => Number(value) === 100)) return '';
      return `&bt=${submapLook.tints.map(value => Math.round(Number(value))).join(',')}`;
    }

    function rememberSubmap() {
      const spec = captureMap();
      if (!spec || !open) return;
      try {
        sessionStorage.setItem(LAST_SUBMAP_KEY, JSON.stringify({ ...spec, worldId: open.worldId }));
      } catch (_error) { /* this window keeps the view until it closes */ }
    }

    function readLastSubmap(worldId) {
      let raw = null;
      try { raw = sessionStorage.getItem(LAST_SUBMAP_KEY); } catch (_error) { return null; }
      if (!raw) return null;
      try {
        const spec = JSON.parse(raw);
        return spec && spec.worldId === worldId ? spec : null;
      } catch (_error) {
        return null;
      }
    }

    function holdLastSubmap(worldId) {
      const tab = el('tab-studio');
      if (!tab || !win.MutationObserver) return;
      heldSubmapWorld = worldId;
      studioObserver ||= new win.MutationObserver(() => {
        if (!heldSubmapWorld || !tab.classList.contains('active')) return;
        const held = heldSubmapWorld;
        heldSubmapWorld = '';
        studioObserver.disconnect();
        if (open || appState().activeWorldId !== held) return;
        const last = readLastSubmap(held);
        if (last) restoreMap(last);
      });
      studioObserver.disconnect();
      studioObserver.observe(tab, { attributes: true, attributeFilter: ['class'] });
    }

    /* A Library card's closer map, taken once for the world just opened. */
    function takePendingSubmap(worldId) {
      let raw = null;
      try { raw = sessionStorage.getItem(PENDING_SUBMAP_KEY); } catch (_error) { return null; }
      if (!raw) return null;
      let spec = null;
      try { spec = JSON.parse(raw); } catch (_error) { spec = null; }
      if (!spec || spec.worldId !== worldId) {
        if (!spec) {
          try { sessionStorage.removeItem(PENDING_SUBMAP_KEY); } catch (_error) { /* junk */ }
        }
        return null;
      }
      try { sessionStorage.removeItem(PENDING_SUBMAP_KEY); } catch (_error) { /* read once */ }
      pendingJumpWorld = worldId;
      return spec;
    }

    function resetHover() {
      win.clearTimeout(hoverTimer);
      hoverTimer = 0;
      hoverToken += 1;
      hoverHeights.clear();
    }

    /* Height at the pointer, from the cell the map already reads. The
       coordinates stay up while the cell is on its way. */
    function scheduleHeight(fx, fy, usable, base) {
      win.clearTimeout(hoverTimer);
      if (!usable || !open) return;
      const key = `${Math.round(fx * 32)}|${Math.round(fy * 32)}`;
      const known = hoverHeights.get(key);
      const readout = el('map-mouse-coords');
      if (known != null && readout) {
        const next = `${base} · ${measure('length-m', known)}`;
        if (readout.textContent !== next) readout.textContent = next;
        return;
      }
      const current = open;
      const token = ++hoverToken;
      hoverTimer = win.setTimeout(() => {
        if (!open || open !== current || token !== hoverToken) return;
        getJson(`${subjectRoute(current, 'cell')}&fx=${fx}&fy=${fy}`).then(({ ok, body }) => {
          if (!ok || !open || open !== current || token !== hoverToken) return;
          const height = Number(body.elevation_m);
          if (!Number.isFinite(height)) return;
          hoverHeights.set(key, height);
          if (hoverHeights.size > 256) hoverHeights.clear();
          const line = el('map-mouse-coords');
          if (line && line.textContent === base) {
            line.textContent = `${base} · ${measure('length-m', height)}`;
          }
        }).catch(() => {});
      }, 75);
    }

    /* A decorative frame on the map's own sheet, and its title across the
       bottom edge. A reprojected sheet keeps the picture it already has. */
    function paintFrame(ctx, view) {
      const theme = FRAME_THEMES[submapLook.theme];
      if (!theme || !open || open.projection !== 'laea') return;
      const edge = frameEdge(view);
      const width = edge.right - edge.left;
      const height = edge.bottom - edge.top;
      if (!(width > 8 && height > 8)) return;
      const band = 10;
      ctx.save();
      ctx.setTransform(view.ratio, 0, 0, view.ratio, 0, 0);
      ctx.strokeStyle = theme.rule;
      ctx.lineWidth = 3;
      ctx.strokeRect(edge.left, edge.top, width, height);
      ctx.lineWidth = 1;
      ctx.strokeRect(edge.left - band, edge.top - band, width + band * 2, height + band * 2);
      ctx.strokeStyle = theme.ink;
      ctx.globalAlpha = 0.35;
      ctx.lineWidth = band;
      ctx.strokeRect(edge.left - band / 2, edge.top - band / 2, width + band, height + band);
      ctx.globalAlpha = 1;
      paintCartouche(ctx, edge, theme);
      ctx.restore();
    }

    function paintCartouche(ctx, edge, theme) {
      const title = String(open.region ? regionTitle(open.info) : (open.info.name || t('Continent'))).slice(0, 80);
      ctx.save();
      ctx.font = `600 13px ${look().sans}`;
      const pad = 14;
      const boxWidth = Math.min(Math.max(0, edge.right - edge.left - 24), ctx.measureText(title).width + pad * 2);
      const boxHeight = 24;
      const x = (edge.left + edge.right) / 2 - boxWidth / 2;
      const y = edge.bottom - boxHeight / 2;
      ctx.fillStyle = theme.paper;
      ctx.fillRect(x, y, boxWidth, boxHeight);
      ctx.strokeStyle = theme.ink;
      ctx.lineWidth = 1;
      ctx.strokeRect(x, y, boxWidth, boxHeight);
      ctx.fillStyle = theme.ink;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(title, x + boxWidth / 2, y + boxHeight / 2, Math.max(0, boxWidth - pad));
      ctx.restore();
    }

    async function openContinent(number) {
      return openSubject({ number }, `continent-map?number=${number}`);
    }

    /* What a saved view (map-saved-views.js, world/map_views.py) keeps of
       the open map: which map, its view, and where it looks in fractions
       of its frame and multiples of its fitted zoom; null with none open. */
    function captureMap() {
      if (!open?.camera || open.camera.pending) return null;
      const frame = open.info.frame;
      return {
        kind: open.region ? 'region' : 'continent', number: open.region ? null : open.number,
        region: open.region || null, level: open.region ? open.level : null,
        name: String(open.info.name || '').slice(0, 120), view: open.view, season: open.season || null,
        projection: open.projection || 'laea',
        fx: open.camera.cx / frame.width, fy: open.camera.cy / frame.height,
        zoom: open.camera.scale / open.camera.fit,
      };
    }

    function viewCentre() {
      if (!open || !canvas) return null;
      const box = canvas.getBoundingClientRect();
      return placeAt(box.left + box.width / 2, box.top + box.height / 2);
    }

    function projectGlobePicture(pixels) {
      if (!open) return null;
      const frame = open.info.frame;
      const scale = Math.min(1, 360 / Math.max(frame.width, frame.height));
      return layFlat(pixels, {
        width: Math.max(1, Math.round(frame.width * scale)),
        height: Math.max(1, Math.round(frame.height * scale)),
      }, (fx, fy) => {
        const point = laea()?.fromFraction(frame, fx, fy);
        return point && onMap(point.lat, point.lon) ? point : null;
      }, [0, 0, 0, 0]);
    }

    function capturePicture(target) {
      if (!open || !canvas?.width || !canvas.height) return false;
      const frame = canvas.getBoundingClientRect();
      if (!(frame.width > 0 && frame.height > 0)) return false;
      target.width = Math.min(canvas.width, 1600);
      target.height = Math.round(target.width * frame.height / frame.width);
      const ctx = target.getContext('2d');
      const scale = target.width / frame.width;
      for (const layer of [canvas, el('continent-over'), el('continent-names')]) {
        if (!layer || layer.hidden || !layer.width || !layer.height) continue;
        const box = layer.getBoundingClientRect();
        if (box.width > 0 && box.height > 0) {
          ctx.drawImage(layer, (box.left - frame.left) * scale, (box.top - frame.top) * scale,
            box.width * scale, box.height * scale);
        }
      }
      return true;
    }

    /* A saved view's map opened again where it looked; false when it can
       no longer be opened (deleted, or not built). */
    async function restoreMap(spec) {
      if (!spec) return false;
      const home = spec.kind === 'region' && homeRegion?.region === spec.region
        && homeRegion.worldId === appState().activeWorldId;
      const already = open && (spec.kind === 'region'
        ? open.region === spec.region && open.level === spec.level
        : !open.region && open.number === spec.number);
      if (!already) {
        const opened = spec.kind === 'region' ? await openRegion(spec.region, spec.level, { home })
          : await openContinent(spec.number);
        if (!opened || !open) return false;
      }
      if (open.info.views.some(row => row.id === spec.view)) setView(spec.view, spec.season, spec.projection);
      if (open.camera.pending) fit();
      const frame = open.info.frame;
      // A sheet may still be waiting for tiles before its opening dive,
      // or already flying to fit. Neither may replace the saved camera.
      if (frame.sheet && stage.hasAttribute('data-flying')) {
        stopFlight();
        open.skipDive = true;
        stage.style.opacity = '';
        stage.removeAttribute('data-flying');
      }
      const camera = open.camera;
      const deepest = open.info.base_pixels_per_cell * 2 ** open.info.max_level;
      camera.cx = Number(spec.fx) * frame.width;
      camera.cy = Number(spec.fy) * frame.height;
      camera.scale = Math.max(camera.fit * 0.5, Math.min(deepest, camera.fit * Number(spec.zoom || 1)));
      draw();
      return true;
    }

    /* The breadcrumb's continent, from a region map: its map where it is
       built, else the Continents panel to build it. */
    function openParent() {
      const continent = open?.region ? open.info.continent : null;
      if (!continent) return;
      if (continent.status !== 'generated' && continent.status !== 'partial') {
        showPanel();
        announce(t('{name} has no continent map yet: build it in the Continents panel', {
          name: continent.name || t('Continent {number}', { number: continent.number }) }));
        return;
      }
      closeCard();
      closeFind();
      if (open.focus) leaveFocus();
      openContinent(continent.number);
    }

    /* A built region map in the viewer; `home` for a region world's own. */
    async function openRegion(region, level, { home = false, signal, waitForGround, view } = {}) {
      return openSubject({ region: String(region), level: String(level || 'standard'), home, signal, waitForGround, view },
        `region-view?region=${encodeURIComponent(region)}&level=${encodeURIComponent(level || 'standard')}`);
    }

    async function openSubject(subject, describe) {
      const worldId = appState().activeWorldId;
      if (!worldId || !buildStage()) return false;
      const request = ++openRequest;
      // From a dossier in another workspace: the World map first. A region
      // world's home opens wherever the world is opened to.
      if (!subject.home && !el('tab-studio')?.classList.contains('active')) await win.switchTab?.('studio');
      const focusHexWidth = hexWidthWorld === worldId && !subject.handoff && !subject.home;
      hidePanel();
      note(subject.region ? t('Opening the region…') : t('Opening the continent…'));
      // The stage, and the note in it, show only once the map is read: the
      // World map's busy card says so meanwhile, or the click on Open
      // looked like nothing for the seconds a region takes to describe.
      // Taking over from the World map's zoom, nothing says so: the map
      // fades in where the World map was.
      const busy = subject.handoff ? null : el('map-loading-state');
      if (busy) {
        busy.querySelector('strong').textContent = subject.region ? t('Opening the region map')
          : t('Opening the continent map');
        busy.querySelector('small').textContent = t('Reading its ground, names and routes…');
        busy.classList.remove('hidden');
      }
      // Read ahead of taking over from the World map, or read now.
      const { ok, body } = subject.described ? { ok: true, body: subject.described }
        : await getJson(`/api/worlds/${encodeURIComponent(worldId)}/${describe}`, { signal: subject.signal })
          .finally(() => { if (request === openRequest) busy?.classList.add('hidden'); });
      if (request !== openRequest || appState().activeWorldId !== worldId) return false;
      if (!ok) {
        note('');
        if (subject.handoff) return false;
        announce(body.error || (subject.region ? t('The region map could not be opened.')
          : t('The continent map could not be opened.')));
        if (!subject.home) showPanel();
        return false;
      }
      // From another continent or region map (its breadcrumb, a card, a
      // saved view), the view open on it where this map draws it too; else
      // the World map's.
      const kept = open && !subject.handoff && body.views?.some(row => row.id === open.view)
        ? { view: open.view, season: open.season || null, projection: null } : null;
      const catalogue = kept || continentViewFor(subject.view || appState().activeLayer, body);
      // The World map's view not on this map, or on it in another
      // projection: no taking over, which would change what is shown.
      if (subject.handoff && (!catalogue || catalogue.projection || body.disc)) {
        note('');
        return false;
      }
      // The map open before lets go of what it was fetching.
      if (open) {
        open.firstGround?.();
        dropTiles(open);
      }
      open = {
        worldId, number: subject.number ?? null, region: subject.region || null,
        level: subject.level || null, home: Boolean(subject.home),
        // Come in from the World map's deepest zoom (continueFromWorld):
        // the World map's zoom and the scale the map took over at.
        handoff: subject.handoff || null,
        info: body, view: catalogue?.view || 'relief', season: catalogue?.season || null,
        // The map's own frame, or a reprojected sheet of it (and that sheet).
        projection: (!body.disc && !body.frame?.sheet && catalogue?.projection) || 'laea', sheet: null,
        overlays: { labels: true, places: true, borders: true, roads: true },
        tiles: tileStore(), coasts: new Map(), shown: new Map(), places: null, lines: null, cities: null,
        // Each view's key as its tiles draw it, by view, season and choices.
        keys: new Map(),
        // The map's own classes of a view classed by its own things.
        classes: new Map(),
        camera: null,
        // The name chosen (its card is open), and the focus, if any.
        chosen: null, focus: null,
        // The world's own view, put back on the way out: a category chosen
        // in the layer browser meanwhile selects one behind the continent.
        worldLayer: appState().activeLayer || null,
      };
      living()?.reset();
      resetHover();
      stage.hidden = false;
      syncLookControls();
      stage.dataset.subject = open.region ? 'region' : 'continent';
      shoreRows = [];
      const mountainPanel = el('continent-mountains');
      if (mountainPanel) mountainPanel.hidden = Boolean(open.region);
      const shorePanel = el('continent-shores');
      if (shorePanel) {
        shorePanel.hidden = Boolean(open.region);
        const shoreList = el('continent-shore-list');
        if (shoreList) shoreList.replaceChildren();
        const shoreNote = el('continent-shore-note');
        if (shoreNote) {
          shoreNote.hidden = true;
          shoreNote.textContent = '';
        }
        const shoreRebuild = el('continent-shore-rebuild');
        if (shoreRebuild) shoreRebuild.hidden = true;
      }
      if (homeChip) homeChip.hidden = true;
      doc.body.classList.add('continent-map-open');
      // A disc world's disc is open: its hidden globe's card and readouts
      // give way (continent-maps.css).
      doc.body.classList.toggle('disc-world-open', Boolean(open.info.disc));
      announceMap();
      // C6's names and Find on a continent; a region's own places and
      // divisions (R4) on a region map, and Focus on its divisions (R5).
      layer().reset(worldId, open.region ? { region: open.region, level: open.level } : open.number);
      stage.setAttribute('data-revision', String(body.revision || ''));
      for (const box of el('continent-overlay-layers').querySelectorAll('[data-overlay]')) box.checked = true;
      measuring()?.reset();
      grid()?.sync();
      fit();
      rememberSubmap();
      distanceScale()?.useMeasurer(measureScale);
      syncBar();
      markLibrary();
      win.renderMapLayerLegend?.(null);
      const opened = open;
      if (!subject.waitForGround) loadOverlays(opened);
      draw();
      note(open.region ? regionNote(body) : t('{name}: the continent’s own fields at {cell} cells', {
        name: body.name || '', cell: measure('distance-km', body.frame.cell_km, 1) }));
      if (focusHexWidth) openHexWidth();
      else canvas?.focus({ preventScroll: true });
      dive();
      if (subject.waitForGround) {
        await waitForFirstGround(opened, subject.signal);
        if (open !== opened || subject.signal?.aborted) return false;
        loadOverlays(opened);
      }
      // A world edit made since its tiles were built: the tiles it reaches
      // are built again now, the rest kept (world/continent_generation.py,
      // region_generation.py); a region world's region settles its peoples
      // again where the ground changed.
      if (body.status === 'out_of_date' && sculpt()) {
        note(t('The world changed since this map was built; updating the tiles it reaches…'));
        sculpt().bringUpToDate(opened).then(() => {
          if (open !== opened) return;
          note(opened.region ? regionNote(opened.info) : t('{name}: the continent’s own fields at {cell} cells', {
            name: opened.info.name || '', cell: measure('distance-km', opened.info.frame.cell_km, 1) }));
        });
      }
      return true;
    }

    function waitForFirstGround(opened, signal) {
      if (signal?.aborted) return Promise.resolve();
      return new Promise(resolve => {
        const finish = () => {
          win.clearTimeout(timer);
          signal?.removeEventListener('abort', finish);
          delete opened.firstGround;
          resolve();
        };
        // An unavailable tile or a hidden map must not hold the world open.
        const timer = win.setTimeout(finish, 2500);
        signal?.addEventListener('abort', finish, { once: true });
        opened.firstGround = finish;
      });
    }

    /* Opened from the World map, the map comes in as a dive (Google Earth's
       fly-in): it starts over its own place on the World map, at the size
       the World map shows it, fades in over the World map and zooms to its
       fit. Where the World map does not show it (another projection, off
       screen, across the date line), it comes in from further out, centred.
       A region world's own region opens still, as does every map for an
       author who reduces motion. */
    function dive() {
      if (!open || open.home || open.camera.pending) return;
      if (open.handoff) {
        takeOver();
        return;
      }
      const reduced = doc.documentElement?.dataset?.motion === 'reduced'
        || Boolean(win.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);
      if (reduced) return;
      const frame = open.info.frame;
      const start = diveStart() || { cx: frame.width / 2, cy: frame.height / 2,
        scale: open.camera.fit * DIVE_FROM };
      Object.assign(open.camera, start);
      // Held unseen over the World map until the tiles at the start are
      // drawn (or DIVE_WAIT_MS has passed), so the dive starts from the
      // map's own picture rather than an empty sheet; busy meanwhile.
      const opened = open;
      const clock = () => win.performance?.now?.() ?? Date.now();
      const began = clock();
      const frameLater = win.requestAnimationFrame || (fn => win.setTimeout(fn, 16));
      stage.style.opacity = '0';
      stage.setAttribute('data-flying', 'true');
      const go = () => {
        if (opened.skipDive) return;
        if (open !== opened) {
          stage.style.opacity = '';
          stage.removeAttribute('data-flying');
          return;
        }
        if (tilesWaiting && clock() - began < DIVE_WAIT_MS) {
          frameLater(go);
          return;
        }
        stage.style.opacity = '';
        stage.animate?.([{ opacity: 0 }, { opacity: 1 }],
          { duration: Math.round(DIVE_MS * 0.45), easing: 'ease-out' });
        flyTo(0.5, 0.5, open.camera.fit, DIVE_MS);
      };
      draw();
      frameLater(go);
    }

    /* The camera that lays the open map over its place on the World map
       underneath: its frame's outline taken through the World map's
       projection to the screen, its middle under the outline's and its
       scale the outline's. Null where the World map does not show it. */
    function diveStart() {
      const geometry = win.AtlasMapGeometry;
      const image = el('active-map-img');
      const laeaApi = laea();
      if (!geometry || !image || !laeaApi || !canvas) return null;
      const rect = geometry.geoRectForImage(image, bridge().currentGeoFrame?.() || null);
      if (!rect || !(rect.width > 0) || !(rect.height > 0)) return null;
      const frame = open.info.frame;
      const onWorld = (fx, fy) => {
        const at = laeaApi.fromFraction(frame, fx, fy);
        return at && Number.isFinite(at.lat) ? geometry.latLonToPoint(rect, at.lat, at.lon) : null;
      };
      const xs = [];
      const ys = [];
      for (const [ax, ay, bx, by] of [[0, 0, 1, 0], [1, 0, 1, 1], [1, 1, 0, 1], [0, 1, 0, 0]]) {
        for (let k = 0; k < 8; k += 1) {
          const point = onWorld(ax + (bx - ax) * k / 8, ay + (by - ay) * k / 8);
          if (!point || !Number.isFinite(point.x) || !Number.isFinite(point.y)) return null;
          xs.push(point.x);
          ys.push(point.y);
        }
      }
      const middle = onWorld(0.5, 0.5);
      const across = Math.max(...xs) - Math.min(...xs);
      const down = Math.max(...ys) - Math.min(...ys);
      // Split by the date line, or too small to see on the World map.
      if (!middle || across > rect.width / 2 || across < 2 || down < 2) return null;
      const box = canvas.getBoundingClientRect();
      if (middle.x < box.left || middle.x > box.right || middle.y < box.top || middle.y > box.bottom) return null;
      const fitScale = open.camera.fit;
      const scale = Math.max(fitScale * 0.02, Math.min(fitScale,
        Math.sqrt((across / frame.width) * (down / frame.height))));
      return {
        cx: frame.width / 2 - (middle.x - (box.left + box.width / 2)) / scale,
        cy: frame.height / 2 - (middle.y - (box.top + box.height / 2)) / scale,
        scale,
      };
    }

    /* Zoomed in on the World map past where its own ground gains detail
       (the continent's cells HANDOFF_CONTINENT_CELL_PX screen pixels
       across, beyond the finest Sharpen as I zoom draws them) over a
       continent whose map is built,
       the zoom carries on into that map: it takes over laid over the World
       map's view (handoffCamera), the World map's view on it, and fades in
       once its tiles there are drawn, so the zoom goes on into the
       continent's finer ground without a jump. Zoomed back out past where
       it took over, the World map takes over again where the map was
       looking. */
    let handingOff = false;

    function onWorldWheel(event) {
      // Only a zoom in that the World map took.
      if (open || handingOff || event.deltaY >= 0 || !event.defaultPrevented
          || !event.target?.closest?.('#map-viewport')) return;
      const frameLater = win.requestAnimationFrame || (fn => win.setTimeout(fn, 16));
      frameLater(() => frameLater(() => {
        if (open || handingOff) return;
        const cell = worldCellPx();
        if (cell >= HANDOFF_CELL_PX) {
          // The continent's cells on screen, from its description read
          // ahead; without it, the latest zoom.
          const body = readAheadMap?.world === appState().activeWorldId ? readAheadMap.body : null;
          const scale = body ? handoffCamera(body)?.scale || 0 : 0;
          if (scale >= HANDOFF_CONTINENT_CELL_PX || (!body && cell >= HANDOFF_LATEST_CELL_PX)) {
            continueFromWorld();
          } else {
            readAhead();
            warmAhead();
          }
        } else if (cell >= HANDOFF_CELL_PX * HANDOFF_AHEAD) {
          // Nearing it: the continents, and the map under the middle, are
          // read now, so taking over waits for neither.
          readAhead();
          if (cell >= HANDOFF_CELL_PX * HANDOFF_WARM) warmAhead();
        }
      }));
    }

    /* Any move of the World map (buttons, keys, a pinch, a pan): nearing
       the hand-off zoom, the map under the middle is read ahead, and nearer
       still its tiles where it will take over, once a frame at most. */
    let movedFrame = 0;

    function onWorldMoved() {
      if (open || handingOff || movedFrame) return;
      movedFrame = (win.requestAnimationFrame || (fn => win.setTimeout(fn, 16)))(() => {
        movedFrame = 0;
        if (open || handingOff || !el('tab-studio')?.classList.contains('active')) return;
        const cell = worldCellPx();
        if (cell >= HANDOFF_CELL_PX * HANDOFF_AHEAD) readAhead();
        if (cell >= HANDOFF_CELL_PX * HANDOFF_WARM) warmAhead();
      });
    }

    /* The tiles the map will take over with, asked for once ahead of the
       hand-off (the server draws and keeps them; the answers are dropped):
       those under the World map's view at the level its zoom at the
       hand-off draws, so taking over does not wait on the server drawing
       them (DIVE_WAIT_MS). */
    let warmed = '';

    async function warmAhead() {
      const ahead = readAheadMap;
      const body = ahead ? await ahead.read : null;
      if (!body || open || readAheadMap !== ahead) return;
      const catalogue = continentViewFor(appState().activeLayer, body);
      if (!catalogue || catalogue.projection || body.disc) return;
      const now = handoffCamera(body);
      const cell = worldCellPx();
      if (!now || !(cell > 0)) return;
      // The scale it will take over at: its cells HANDOFF_CONTINENT_CELL_PX wide.
      const scale = Math.min(body.base_pixels_per_cell * 2 ** body.max_level,
        Math.max(now.scale, HANDOFF_CONTINENT_CELL_PX));
      const level = levelFor(body, scale, win.devicePixelRatio || 1);
      const box = el('map-viewport')?.getBoundingClientRect();
      if (!box) return;
      const halfW = box.width / 2 / scale;
      const halfH = box.height / 2 / scale;
      // The middle ones only: the browser fetches six at a time from the
      // app, and a flood of them held back the map's own when it opened.
      const rect = [now.cx - halfW, now.cy - halfH, now.cx + halfW, now.cy + halfH];
      const tiles = byCentre(tilesFor(body, level, ...rect), now.cx, now.cy).slice(0, HANDOFF_WARM_TILES);
      // ... and the next level up's over the whole view, a quarter as many,
      // which cover it the moment it takes over while the rest come.
      const parents = level > 0 ? byCentre(tilesFor(body, level - 1, ...rect), now.cx, now.cy) : [];
      const key = `${ahead.world}|${body.number}|${catalogue.view}|${level}|${tiles.map(tile => `${tile.x},${tile.y}`).join(';')}`;
      if (!tiles.length || key === warmed) return;
      warmed = key;
      const base = `/api/worlds/${encodeURIComponent(ahead.world)}/continent-tile?number=${body.number}`;
      const look = appearanceQuery();
      const picture = `&view=${encodeURIComponent(catalogue.view)}${catalogue.season ? `&season=${catalogue.season}` : ''}${look}${canopyQuery(catalogue.view)}`;
      for (const tile of tiles) {
        const at = `${base}&level=${tile.level}&x=${tile.x}&y=${tile.y}&rev=${body.revision}`;
        win.fetch(`${at}${picture}`, { priority: 'low' }).catch(() => {});
        win.fetch(`${at}&kind=geography${look}`, { priority: 'low' }).catch(() => {});
      }
      for (const tile of parents) {
        win.fetch(`${base}&level=${tile.level}&x=${tile.x}&y=${tile.y}&rev=${body.revision}${picture}`,
          { priority: 'low' }).catch(() => {});
      }
    }

    /* Screen pixels across one of the World map's own cells, or 0. */
    function worldCellPx() {
      const geometry = win.AtlasMapGeometry;
      const image = el('active-map-img');
      const resolution = win.currentMapView?.()?.resolution;
      // A flat world's sheet names its cells as its simulation's (world/flat_library.py).
      const columns = Number(resolution?.simulation_dimensions?.width ?? resolution?.simulation?.width);
      if (!geometry?.geoRectInLayout || !image || !(columns > 0)) return 0;
      // A map between views has no laid-out picture yet: nothing to measure.
      const plate = geometry.geoRectInLayout(image, null);
      if (!(plate?.width > 0)) return 0;
      return plate.width * (Number(appState().mapZoom) || 1) / columns;
    }

    /* The World map's middle in degrees, or null. */
    function worldMiddle() {
      const geometry = win.AtlasMapGeometry;
      const image = el('active-map-img');
      const box = el('map-viewport')?.getBoundingClientRect();
      if (!geometry || !image || !box) return null;
      const rect = geometry.geoRectForImage(image, bridge().currentGeoFrame?.() || null);
      return geometry.pointToLatLon(rect, box.left + box.width / 2, box.top + box.height / 2);
    }

    // The description read ahead of taking over: { world, describe, read },
    // `read` the promise of its body (null when it could not be read).
    let readAheadMap = null;

    /* The continent under the World map's middle, once the continents are
       read; null where none is built. */
    function continentUnderWorld() {
      const middle = worldMiddle();
      return middle && laea() ? continentAt(listing?.continents || [], middle.lat, middle.lon, laea()) : null;
    }

    async function readAhead() {
      const worldId = appState().activeWorldId;
      if (!worldId || busy) return;
      if (listingWorld !== worldId) {
        // The continents first, then at once the map under the middle.
        await load();
        if (listingWorld !== worldId || open) return;
      }
      const row = continentUnderWorld();
      const describe = row ? `continent-map?number=${row.number}` : null;
      if (!describe || (readAheadMap?.world === worldId && readAheadMap.describe === describe)) return;
      const entry = { world: worldId, describe, body: null };
      entry.read = getJson(`/api/worlds/${encodeURIComponent(worldId)}/${describe}`)
        .then(({ ok, body }) => (ok ? body : null), () => null)
        .then(body => {
          entry.body = body;
          return body;
        });
      readAheadMap = entry;
    }

    async function continueFromWorld() {
      const worldId = appState().activeWorldId;
      if (!worldId || open || handingOff || !el('tab-studio')?.classList.contains('active')) return;
      handingOff = true;
      try {
        // A world whose continents need an update has said so once; asking
        // again on every zoom only repeats the 409.
        if (listingWorld !== worldId || (!listing?.continents && !listing?.needsUpdate)) await load();
        const row = continentUnderWorld();
        if (!row || open) return;
        const describe = `continent-map?number=${row.number}`;
        const ahead = readAheadMap?.world === worldId && readAheadMap.describe === describe
          ? await readAheadMap.read : null;
        readAheadMap = null;
        if (open || appState().activeWorldId !== worldId) return;
        await openSubject({ number: row.number, handoff: { worldZoom: Number(appState().mapZoom) || 1 },
          described: ahead }, describe);
      } finally {
        handingOff = false;
      }
    }

    /* The camera that lays the open map over the World map's view: its
       middle at the World map's middle, and as many screen pixels to its
       cell as the World map gives that much ground there (the mean of the
       two directions: the World map's sheet is not equal-area). Null where
       the World map's middle is off this map. */
    function handoffCamera(info = open.info) {
      const geometry = win.AtlasMapGeometry;
      const image = el('active-map-img');
      const laeaApi = laea();
      const middle = worldMiddle();
      if (!geometry || !image || !laeaApi || !middle) return null;
      const frame = info.frame;
      const at = laeaApi.toFraction(frame, middle.lat, middle.lon);
      if (!at || !(at.fx > 0 && at.fx < 1 && at.fy > 0 && at.fy < 1)) return null;
      const rect = geometry.geoRectForImage(image, bridge().currentGeoFrame?.() || null);
      const cx = at.fx * frame.width;
      const cy = at.fy * frame.height;
      const reach = 4;
      const onWorld = (x, y) => {
        const place = laeaApi.fromFraction(frame, x / frame.width, y / frame.height);
        return place && Number.isFinite(place.lat) ? geometry.latLonToPoint(rect, place.lat, place.lon) : null;
      };
      const [west, east, north, south] = [onWorld(cx - reach, cy), onWorld(cx + reach, cy),
        onWorld(cx, cy - reach), onWorld(cx, cy + reach)];
      if (!west || !east || !north || !south) return null;
      const across = Math.hypot(east.x - west.x, east.y - west.y) / (2 * reach);
      const down = Math.hypot(south.x - north.x, south.y - north.y) / (2 * reach);
      const scale = Math.sqrt(across * down);
      if (!(scale > 0)) return null;
      const deepest = info.base_pixels_per_cell * 2 ** info.max_level;
      return { cx, cy, scale: Math.min(deepest, scale) };
    }

    /* The map taking over from the World map: laid over its place there,
       warped into the World map's projection (handoffWarp), and faded in
       at once, the World map showing through wherever its tiles have not
       come, so they refine it in place; once they are in (or DIVE_WAIT_MS
       has passed) it eases into its own projection. */
    function takeOver() {
      const start = handoffCamera();
      if (!start) {
        // The World map's middle is not on it after all: no taking over.
        close();
        return;
      }
      Object.assign(open.camera, start);
      open.handoff.scale = start.scale;
      const opened = open;
      const began = clock();
      const frameLater = win.requestAnimationFrame || (fn => win.setTimeout(fn, 16));
      // Laid into the World map's projection while it fades in, so nothing
      // shifts under the fade.
      const warp = handoffWarp();
      open.warp = warp ? { mesh: warp.mesh, began, shown: 0, relaxFrom: 0, strength: 1 } : null;
      // How far any point of the view would have shifted under the fade
      // unwarped, and how far it is left warped (pixels), for the journeys.
      stage.setAttribute('data-handoff-shift', warp ? String(Math.round(warp.unwarped * 10) / 10) : '');
      stage.setAttribute('data-handoff-warp', warp ? String(Math.round(warp.residual * 10) / 10) : '');
      stage.removeAttribute('data-handoff-first');
      // The World map shows through until the map's own tiles are in.
      stage.setAttribute('data-handoff-under', 'true');
      stage.style.opacity = '0';
      const go = () => {
        if (open !== opened) {
          stage.style.opacity = '';
          stage.removeAttribute('data-handoff-under');
          return;
        }
        stage.style.opacity = '';
        stage.animate?.([{ opacity: 0 }, { opacity: 1 }], { duration: HANDOFF_FADE_MS, easing: 'ease-out' });
        if (open.warp) open.warp.shown = clock();
        // How long the fade waited after taking over (ms), for the journeys.
        stage.setAttribute('data-handoff-wait', String(Math.round(clock() - began)));
        showHandoffChip();
        if (!open.warp) stage.removeAttribute('data-handoff-under');
        draw();
      };
      draw();
      frameLater(go);
    }

    /* While the hand-off's warp lasts: how strongly it is laid into the
       World map's projection this frame (1 whole, 0 its own), and whether
       it is done. It holds until the fade is over and the view's tiles are
       in (or DIVE_WAIT_MS has passed), then eases off over HANDOFF_RELAX_MS. */
    function warpStrength(now, tilesIn) {
      const warp = open.warp;
      if (!warp.relaxFrom && warp.shown && now - warp.shown >= HANDOFF_FADE_MS
          && (tilesIn || now - warp.began >= DIVE_WAIT_MS)) {
        warp.relaxFrom = now;
      }
      if (!warp.relaxFrom) return 1;
      const t = Math.min(1, (now - warp.relaxFrom) / HANDOFF_RELAX_MS);
      // Ease in and out.
      return 1 - (t < 0.5 ? 2 * t * t : 1 - 2 * (1 - t) ** 2);
    }

    /* The mesh (warpMesh) that lays this map's view onto the World map's
       projection under it (CSS pixels of the canvas), its cells about
       HANDOFF_MESH_PX wide, each grid point taken to its place on the World
       map; the largest distance a point between the grid's is left from
       its place there (`residual`, pixels, over a grid four times as fine)
       and how far any would have shifted unwarped (`unwarped`). Null where
       the World map does not show the view. */
    function handoffWarp() {
      const geometry = win.AtlasMapGeometry;
      const image = el('active-map-img');
      const laeaApi = laea();
      if (!geometry || !image || !laeaApi || !canvas || !open?.camera) return null;
      const rect = geometry.geoRectForImage(image, bridge().currentGeoFrame?.() || null);
      if (!rect) return null;
      const box = canvas.getBoundingClientRect();
      const { width, height } = size();
      const frame = open.info.frame;
      const camera = open.camera;
      const toWorld = (x, y) => {
        const cx = camera.cx + (x - width / 2) / camera.scale;
        const cy = camera.cy + (y - height / 2) / camera.scale;
        const place = laeaApi.fromFraction(frame, cx / frame.width, cy / frame.height);
        const point = place && Number.isFinite(place.lat) ? geometry.latLonToPoint(rect, place.lat, place.lon) : null;
        return point && Number.isFinite(point.x) && Number.isFinite(point.y) ? [point.x - box.left, point.y - box.top] : null;
      };
      const cols = Math.max(2, Math.ceil(width / HANDOFF_MESH_PX));
      const rows = Math.max(2, Math.ceil(height / HANDOFF_MESH_PX));
      const mesh = warpMesh(width, height, cols, rows, toWorld);
      if (!mesh) return null;
      let residual = 0;
      let unwarped = 0;
      for (let j = 0; j <= rows * 4; j += 1) {
        for (let i = 0; i <= cols * 4; i += 1) {
          const x = width * i / (cols * 4);
          const y = height * j / (rows * 4);
          const place = toWorld(x, y);
          if (!place) continue;
          const [X, Y] = meshAt(mesh, x, y);
          residual = Math.max(residual, Math.hypot(X - place[0], Y - place[1]));
          unwarped = Math.max(unwarped, Math.hypot(x - place[0], y - place[1]));
        }
      }
      return { mesh, residual, unwarped };
    }

    /* The hand-off's chip: which map shows, and the way back. */
    function showHandoffChip() {
      const chip = el('continent-handoff');
      if (!chip || !open?.handoff) return;
      el('continent-handoff-text').textContent = t('Showing the {name} continent map', { name: open.info.name || '' });
      chip.hidden = false;
      placeHandoffChip();
    }

    function hideHandoffChip() {
      const chip = el('continent-handoff');
      if (chip) chip.hidden = true;
    }

    /* Zoomed out past where the map took over: the World map again, at the
       zoom it gave over at, its middle where this map's was. */
    function returnToWorld() {
      const handoff = open.handoff;
      const frame = open.info.frame;
      const middle = laea()?.fromFraction(frame, open.camera.cx / frame.width, open.camera.cy / frame.height);
      const geometry = win.AtlasMapGeometry;
      const image = el('active-map-img');
      const container = el('map-container');
      const state = appState();
      if (middle && Number.isFinite(middle.lat) && geometry?.geoRectInLayout && image && container) {
        const plate = geometry.geoRectInLayout(image, null);
        const at = geometry.latLonToFraction(middle.lat, middle.lon);
        const x = plate.left + at.x * plate.width;
        const y = plate.top + at.y * plate.height;
        // The World map at the zoom that gives this map's scale.
        state.mapZoom = handoff.worldZoom * open.camera.scale / handoff.scale;
        state.mapPan = { x: -(x - container.clientWidth / 2) * state.mapZoom,
          y: -(y - container.clientHeight / 2) * state.mapZoom };
        win.updateMapTransform?.();
      }
      // The World map is in place under the map, which fades off it.
      hideHandoffChip();
      open.warp = null;
      const closing = open;
      const fade = stage.animate?.([{ opacity: 1 }, { opacity: 0 }], { duration: HANDOFF_FADE_MS, easing: 'ease-in' });
      if (!fade) {
        close();
        return;
      }
      closing.handoff = null;
      fade.onfinish = () => {
        if (open === closing) close();
      };
    }

    /* The map opened or closed: the World tools that draw on the World
       map (Landmarks, Deposits, the Erosion Lab's overlay) draw on this one
       instead while it is open (setToolLayer), and the tools that read the
       hidden globe behind a disc read it as the disc. */
    function syncMapToolAvailability() {
      // A disc is its world's own map, with no World map behind it to send
      // the author to: its tools stay on it.
      const disc = Boolean(open?.info?.disc);
      const setDisabled = win.AtlasInteractionState?.setDisabled;
      if (!setDisabled) return;
      for (const [id, worldReason] of Object.entries(WORLD_TOOL_REASONS)) {
        const control = el(id);
        if (!control) continue;
        // A region world's climate is changed from its own map: the panel
        // reads and rebuilds the planet under it, then the region follows.
        const rests = disc ? Object.hasOwn(WHOLE_PLANET_TOOLS, id)
          : Boolean(open) && !(open.home && id === 'btn-climate-lab');
        if (rests) {
          // Turn view waits, disabled, for the World sheet behind this map
          // (map-interactions.js): taken now, or it came on once that loaded.
          if (control.disabled && id !== 'btn-turn-world' && !Object.hasOwn(control.dataset, 'closerDisabled')) continue;
          control.dataset.closerDisabled = '';
          let reason = disc ? WHOLE_PLANET_TOOLS[id] : worldReason;
          if (open.home && id === 'btn-director-audit') {
            reason = 'Choose Show the planet to inspect plates across the whole world.';
          }
          setDisabled(control, true, reason);
          // Task menus and shortcuts read data-tip directly, even while
          // the disabled tooltip keeps its own description.
          control.dataset.tip = t(reason);
        } else if (Object.hasOwn(control.dataset, 'closerDisabled')) {
          delete control.dataset.closerDisabled;
          if (control.dataset.originalDisabledTitle) control.dataset.tip = control.dataset.originalDisabledTitle;
          setDisabled(control, false);
        }
      }
    }

    function announceMap() {
      syncMapToolAvailability();
      toolLayers.clear();
      const detail = { open: Boolean(open), disc: open?.info.disc || null };
      if (typeof win.CustomEvent === 'function') {
        doc.dispatchEvent?.(new win.CustomEvent('cartovox:own-map', { detail }));
      }
    }

    /* What a region's detail is: simulated down to about 1 km, drawn finer. */
    function regionNote(info) {
      const finest = info.frame.cell_km;
      const simulated = (info.steps || []).filter(step => step.kind === 'simulated').pop();
      const cell = value => (value >= 1 ? measure('distance-km', value, 1) : measure('length-m', value * 1000));
      return simulated && simulated.cell_km > finest * 1.01
        ? t('{name}: {cell} cells; climate and water are simulated at {climate}, finer relief and coasts are drawn to match', {
          name: regionTitle(info), cell: cell(finest), climate: cell(simulated.cell_km) })
        : t('{name}: {cell} cells, simulated', { name: regionTitle(info), cell: cell(finest) });
    }

    /* Kilometres per screen pixel at the middle of the view, on the frame:
       its cell_km over the camera's scale, as the frame has it there. */
    function measureScale() {
      if (!open?.camera || open.camera.pending || !canvas) return null;
      // A disc's plane is its own ground: its km are the frame's cells,
      // with no parallel to name.
      if (open.info.disc) return { kmPerPixel: open.info.frame.cell_km / open.camera.scale, lat: NaN };
      const { width, height } = size();
      const sheet = open.info.frame?.sheet ? win.AtlasMapGeometry?.groundSheet?.() || null : null;
      return frameScale(laea(), win.AtlasMapGeometry, open.info.frame, open.camera,
        width, height, Math.min(40, width / 4), sheet);
    }

    function close() {
      openRequest += 1;
      if (!open) return;
      selected = null;
      placeSelection();
      rememberSubmap();
      resetHover();
      // A Close-up armed on this map is put down with it: armed, it took
      // the next click on the World map, far from where the author was.
      if (appState().regionLensArmed) win.setRegionLensArmed?.(false);
      if (appState().climateExplainArmed) win.setClimateExplainArmed?.(false);
      appState().reportPlace = null;
      const worldLayer = open.worldLayer;
      closeCard();
      closeFind(true);
      closeExportMenu();
      closePlates();
      exporter?.close();
      el('export-dropdown-menu')?.classList.remove('continent-world-exports');
      const focusPanel = el('continent-focus');
      if (focusPanel) {
        focusPanel.hidden = true;
        focusPanel.innerHTML = '';
      }
      stage?.removeAttribute('data-focus');
      const input = el('continent-find-input');
      if (input) input.value = '';
      if (flight) win.cancelAnimationFrame?.(flight);
      flight = 0;
      layer().reset(null);
      sculptor?.reset();
      livingLayer?.reset();
      measurer?.reset();
      releasePlanet();
      hideLocator();
      if (el('continent-swipe')) el('continent-swipe').hidden = true;
      showDrawing(false);
      releaseOver();
      clearShores();
      hideHandoffChip();
      stage?.removeAttribute('data-handoff-under');
      const wasHome = open.home;
      open.firstGround?.();
      dropTiles(open);
      reliefRenderer?.dispose();
      reliefRenderer = null;
      win.AtlasMapGpu?.report('closer', null);
      open = null;
      // The shell's toggles say the World map's states again, and the
      // resolution line stands where the World map has it.
      win.AtlasMapShell?.instance?.release();
      const line = el('continent-resolution')?.parentElement;
      for (const name of ['top', 'left', 'right']) line?.style.removeProperty(name);
      if (line) delete line.dataset.scopeKey;
      gridLayer?.sync();
      // The World map's Grid and Measure buttons say the World map's again,
      // and its grid is drawn again with any line marked meanwhile.
      const extras = win.AtlasMapExtras?.instance;
      const worldGrid = extras?.captureGrid?.().mode || 'off';
      if (worldGrid !== 'off') extras.setGrid(worldGrid);
      el('btn-map-grid')?.setAttribute('aria-pressed', String(worldGrid !== 'off'));
      el('btn-map-measure')?.setAttribute('aria-pressed', String(Boolean(appState().mapMeasureEnabled)));
      distanceScale()?.useMeasurer(null);
      if (wasHome) showHomeChip();
      if (worldLayer && appState().activeLayer !== worldLayer) win.selectMapView?.(worldLayer);
      if (stage) stage.hidden = true;
      doc.body.classList.remove('continent-map-open');
      doc.body.classList.remove('disc-world-open');
      announceMap();
      unmarkLibrary();
      // The World map's key, and Map layers' head, show the world's view again.
      const worldView = win.currentMapView?.();
      win.renderMapLayerLegend?.(worldView);
      if (worldView?.title && el('active-map-view-title')) el('active-map-view-title').textContent = t(worldView.title);
      if (inspectorOpened) {
        el('cell-inspector')?.classList.add('hidden');
        inspectorOpened = false;
      }
      el('cell-inspector')?.style?.removeProperty?.('top');
      el('cell-inspector')?.style?.removeProperty?.('max-height');
    }

    function size() {
      // The layout size, whatever transform the stage is drawn with.
      const rect = canvas.clientWidth ? { width: canvas.clientWidth, height: canvas.clientHeight }
        : canvas.getBoundingClientRect();
      return { width: Math.max(1, rect.width), height: Math.max(1, rect.height) };
    }

    function fit() {
      if (!open) return;
      const { width, height } = size();
      const frame = open.info.frame;
      const scale = 0.94 * Math.min(width / frame.width, height / frame.height);
      // Opened while the World map is not on screen: fit when it is.
      const pending = width < 4 || height < 4;
      open.camera = { scale, cx: frame.width / 2, cy: frame.height / 2, fit: scale, pending };
      if (!pending && open.landing) {
        const { fx, fy, zoom } = open.landing;
        open.camera.cx = fx * frame.width;
        open.camera.cy = fy * frame.height;
        open.camera.scale = Math.max(scale, Math.min(open.info.base_pixels_per_cell * 2 ** open.info.max_level, scale * zoom));
        delete open.landing;
      }
    }

    function frameRegionPoint(fx, fy, zoom) {
      if (!open?.region) return;
      // A saved home can already be open behind the title. Its first
      // measurable frame must use the point the author just picked.
      open.landing = { fx, fy, zoom };
      fit();
      draw();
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
      if (open.handoff?.scale && factor < 1 && next < open.handoff.scale / HANDOFF_BACK) {
        returnToWorld();
        return;
      }
      camera.cx = cellX - (ax - width / 2) / next;
      camera.cy = cellY - (ay - height / 2) / next;
      camera.scale = next;
      draw();
    }

    /* The World map's key for the open view: the World map view it stands
       for, with only the choices this map's tiles honour
       (world/continent_catalog.py `filters`). Its classes, property,
       parameters and switches are the World map's own state for that view
       (map-catalog.js `dynamicMapFilter`), so a class turned off here is
       off on the world too. Undefined while no map is open; null when the
       open view has no such key. */
    function worldKeyView() {
      if (!open) return undefined;
      const filters = open.info.views.find(row => row.id === open.view)?.filters;
      const full = filters && (appState().mapCatalog || [])
        .find(view => view.id === filters.catalogue && view.dynamic);
      if (!full) return null;
      const overlays = new Set(filters.overlays || []);
      const parameters = new Set(filters.parameters || []);
      const dynamic = full.dynamic;
      // A view classed by the map's own things (its drainage basins) lists
      // them once they come (`ownClasses`), and the World map's state for
      // it is kept over the world's classes and the map's together
      // (`filterCategories`, map-catalog.js `dynamicMapFilter`).
      const own = filters.own_classes ? ownClasses() : null;
      const known = new Set((own || []).map(row => row.key));
      const kept = own ? { ...full, dynamic: { ...dynamic, filterCategories: [
        ...(dynamic.categories || []).filter(row => !known.has(row.key)), ...own] } } : full;
      // The World map's state for the view, made from its whole key first.
      win.dynamicMapFilter?.(kept);
      return { ...kept, continentKey: !filters.variants, dynamic: { ...kept.dynamic,
        categories: filters.classes ? own || dynamic.categories : [],
        overlays: (dynamic.overlays || []).filter(row => overlays.has(row.key)),
        parameters: (dynamic.parameters || []).filter(row => parameters.has(row.key)),
        ...(filters.variants ? {} : { variants: [] }) } };
    }

    /* The open view's own classes (world/continent_catalog.py `key`, its
       `categories`), fetched once per view and look with the view's defaults; null
       until they come, when the key and the tiles are drawn again. */
    function ownClasses() {
      const held = open.classes.get(open.view);
      if (held) return held.categories;
      const entry = { categories: null };
      open.classes.set(open.view, entry);
      const current = open;
      const view = open.view;
      getJson(`${subjectRoute(open, 'tile')}&kind=key&view=${encodeURIComponent(view)}`
        + `&rev=${open.info.revision}${appearanceQuery()}`)
        .then(({ ok, body }) => {
          if (!ok || open !== current || open.classes.get(view) !== entry || !Array.isArray(body.categories)) return;
          entry.categories = body.categories;
          if (open.view === view) refreshChoices();
        })
        .catch(() => {});
      return null;
    }

    /* The open view's key as its tiles draw it (world/continent_views.py
       `continent_key`, region_views.py `region_key`): its range, ramp and
       classes on this map. Fetched once per view, season and choices; the
       key is shown again when it comes. */
    function drawnKey() {
      if (!open) return null;
      const id = `${open.view}|${open.season || ''}|${choicesQuery()}`;
      const held = open.keys.get(id);
      if (held) return held.body;
      const entry = { body: null };
      open.keys.set(id, entry);
      const current = open;
      getJson(`${subjectRoute(open, 'tile')}&kind=key&view=${encodeURIComponent(open.view)}`
        + `${open.season ? `&season=${open.season}` : ''}&rev=${open.info.revision}${choicesQuery()}${appearanceQuery()}`)
        .then(({ ok, body }) => {
          if (!ok || open !== current || open.keys.get(id) !== entry) return;
          entry.body = body;
          if (`${open.view}|${open.season || ''}|${choicesQuery()}` === id) win.renderMapLayerLegend?.(null);
        })
        .catch(() => {});
      return null;
    }

    /* A key the World map has no view for, in its key's forms
       (map-legend.js): a ramp and its range, swatches, or the rainfall
       bands; its words in the reader's language. */
    function ownKeyView(body) {
      const view = { id: body.id, title: t(body.title || ''), continentKey: true };
      if (body.value_scale) view.value_scale = { ...body.value_scale, label: t(body.value_scale.label || '') };
      if (body.legend) view.legend = body.legend;
      if (body.entries) view.entries = body.entries.map(([colour, label, values]) => [colour, t(label, values || {})]);
      return view;
    }

    /* The open view's key, shown in the World map's own key
       (#map-layer-legend, app-world-maps.js asks for it here): the World
       map's key where it has one for the view, over the range this map
       draws it on; otherwise the map's own (`drawnKey`). Undefined while no
       map is open; null while the key is on its way. */
    function legendView() {
      const view = worldKeyView();
      if (view === undefined) return undefined;
      const drawn = drawnKey();
      const marks = [];
      if (open.projection === 'laea' && open.overlays.roads) {
        if (open.lines?.roads.length || open.lines?.routes.some(route =>
          route.category === 'roads')) marks.push({ label: 'Road', colour: ROUTE_STYLES.trunk.ink, symbol: 'line' });
        if (open.lines?.routes.some(route => route.category === 'railways')) {
          marks.push({ label: 'Railway', colour: ROUTE_STYLES.railway.ink, symbol: 'dashed', dash: ROUTE_STYLES.railway.dash });
        }
        if (open.lines?.routes.some(route => route.category === 'sea_lanes')) {
          marks.push({ label: 'Sea lane', colour: ROUTE_STYLES.sea_lane.ink, symbol: 'dashed', dash: ROUTE_STYLES.sea_lane.dash });
        }
      }
      if (open.overlays.labels && (open.projection !== 'laea' || open.overlays.places)) {
        if (!open.region) marks.push({ label: 'Capital', colour: 'currentColor', symbol: 'dot' });
        marks.push({ label: 'Settlement', colour: 'currentColor', symbol: 'dot' });
      }
      if (!view) return { ...(drawn ? ownKeyView(drawn) : {}), marks };
      if (view.dynamic.mode === 'scalar' && drawn?.value_scale) {
        const scale = view.dynamic.value_scale || drawn.value_scale;
        return { ...view, marks, dynamic: { ...view.dynamic, value_scale: { ...scale,
          minimum: drawn.value_scale.minimum, maximum: drawn.value_scale.maximum } } };
      }
      return { ...view, marks };
    }

    /* The key's choices for the open view, as its tiles and exports carry
       them (world/continent_catalog.py `Choices`); null for none. Classes
       are sent only when they differ from the view's defaults. */
    function choices() {
      const view = worldKeyView();
      const filter = view && win.dynamicMapFilter?.(view);
      if (!filter) return null;
      const dynamic = view.dynamic;
      const defaults = (dynamic.categories || []).filter(row => row.default !== false).map(row => row.key).sort();
      // The classes this map lists: the World map's state may hold others.
      const listed = new Set((dynamic.categories || []).map(row => row.key));
      const selected = [...filter.selected].filter(key => listed.has(key)).sort();
      return {
        variant: (dynamic.variants || []).length ? filter.variant || null : null,
        rulesRevision: dynamic.parameters?.find(row => row.key === 'species')?.rules_revision,
        include: (dynamic.categories || []).length && selected.join(',') !== defaults.join(',') ? selected : null,
        parameters: Object.fromEntries((dynamic.parameters || [])
          .filter(row => filter.parameters?.[row.key]).map(row => [row.key, filter.parameters[row.key]])),
        overlays: Object.fromEntries((dynamic.overlays || []).map(row => [row.key, Boolean(filter.overlays?.[row.key])])),
      };
    }

    function choicesQuery() {
      const chosen = choices();
      const parts = open?.info.paint_revision ? [`paint=${encodeURIComponent(open.info.paint_revision)}`] : [];
      if (!chosen) return parts.length ? `&${parts[0]}` : '';
      if (chosen.variant) parts.push(`variant=${encodeURIComponent(chosen.variant)}`);
      if (chosen.rulesRevision) parts.push(`rules_rev=${encodeURIComponent(chosen.rulesRevision)}`);
      if (chosen.include) parts.push(`include=${encodeURIComponent(chosen.include.join(',') || '_none')}`);
      for (const [key, value] of Object.entries(chosen.parameters)) parts.push(`p_${key}=${encodeURIComponent(value)}`);
      for (const [key, on] of Object.entries(chosen.overlays)) parts.push(`o_${key}=${on ? 1 : 0}`);
      return parts.length ? `&${parts.join('&')}` : '';
    }

    /* A choice made in the key: the map drawn again with it. */
    function refreshChoices() {
      if (!open) return;
      win.renderMapLayerLegend?.(null);
      draw();
    }

    /* A continent's finer detail is drawn into its tiles and sheets where
       it is built: their addresses name its revision. */
    function detailQuery() {
      const info = open.info;
      return info.detail?.status === 'current'
        ? `&detail=${encodeURIComponent(info.detail.revision)}` : '';
    }

    function tileUrl(tile, kind, side = null) {
      const info = open.info;
      const base = subjectRoute(open, 'tile')
        + `&${open.region ? 'z' : 'level'}=${tile.level}&x=${tile.x}&y=${tile.y}&rev=${info.revision}${detailQuery()}`;
      // The coast carries the look's ripple lines (Shallows), so a new look
      // is a new address for it too.
      if (kind === 'geography') return `${base}&kind=geography${appearanceQuery()}`;
      // The right of Compare's divider: its own view, on its defaults.
      if (side) return `${base}&view=${encodeURIComponent(side.view)}${appearanceQuery()}${canopyQuery(side.view)}`;
      return `${base}&view=${encodeURIComponent(open.view)}${open.season ? `&season=${open.season}` : ''}${choicesQuery()}${appearanceQuery()}${biomeTintQuery()}${canopyQuery(open.view)}`;
    }

    /* The World map's look as its tiles are drawn in: a new look (the
       Satellite look's ground) is a new picture. */
    function appearanceQuery() {
      const revision = appState().mapPresentation?.appearance_revision;
      const realms = appState().mapPresentation?.realm_palette_revision;
      return (revision ? `&appearance=${encodeURIComponent(revision)}` : '')
        + (realms ? `&realm_palette_revision=${encodeURIComponent(realms)}` : '');
    }

    /* The open map's tile pictures (`open.tiles`): each asked for by the
       paint that draws it, nearest the middle of the view first, a few at a
       time; let go once off the view (its fetch stopped); decoded off the
       page's thread; held up to TILES_HELD, the longest unused let go
       first. `shown` keeps each place's last picture, so a tile whose finer
       detail changed is drawn from the one it replaces until it comes. */
    function tileStore() {
      return { entries: new Map(), loading: 0, frame: 0, failures: new Map() };
    }

    const clock = () => win.performance?.now?.() ?? Date.now();

    /* A picture's place and what it is drawn from: the detail, and the
       map's revision, which an update under way moves on as each of its
       tiles lands (followUpdate). */
    function pictureKey(place) {
      const tint = place.startsWith('coast|') || place.startsWith('compare|') ? '' : biomeTintQuery();
      // A new opacity is a new picture; the place's last one stands in
      // until it comes, so the canopy fades without the map going blank.
      const canopy = place.startsWith(`${CANOPY_VIEW}|`) || place.startsWith(`compare|${CANOPY_VIEW}|`)
        ? canopyQuery(CANOPY_VIEW) : '';
      const renderer = place.startsWith('relief|') ? `|${gpuMode}` : '';
      return `${place}|${detailQuery()}|${open.info.revision}${tint ? `|${tint}` : ''}${canopy}${renderer}`;
    }

    /* A tile's place (what it shows, and where) and the detail it is drawn
       with; what it shows is read once a paint, not once a tile. */
    function tilePlace(tile, side) {
      const store = open.tiles;
      if (store.namedAt !== store.frame) {
        store.namedAt = store.frame;
        store.appearance = appearanceQuery();
        store.shows = `${open.view}|${open.season || ''}|${choicesQuery()}${store.appearance}`;
        store.detail = detailQuery();
      }
      return side ? `compare|${side.view}|${store.appearance}|${tile.level}|${tile.x}|${tile.y}`
        : `${store.shows}|${tile.level}|${tile.x}|${tile.y}`;
    }

    /* A tile's picture, asked for by this paint at `priority` (lower comes
       first); until it comes, the place's last picture stands in. */
    function image(tile, side = null, priority = 0) {
      const store = open.tiles;
      const place = tilePlace(tile, side);
      const key = pictureKey(place);
      let entry = store.entries.get(key);
      if (entry) {
        store.entries.delete(key);
      } else {
        entry = { key, place, relief: !side && open.view === 'relief', url: tileUrl(tile, 'raster', side), state: 'queued', ready: false,
          picture: null, priority, frame: -1, seen: 0, readyAt: 0, controller: null };
      }
      // Most recently wanted last: the store lets the first go first.
      store.entries.set(key, entry);
      entry.priority = entry.frame === store.frame ? Math.min(entry.priority, priority) : priority;
      entry.frame = store.frame;
      entry.seen = clock();
      if (entry.ready) {
        if (!side && priority < AHEAD_PRIORITY) win.AtlasMapGpu?.report('closer', entry.renderer);
        return entry;
      }
      const stand = open.shown.get(place);
      return stand?.ready ? { picture: stand.picture, ready: true, standing: true, state: entry.state } : entry;
    }

    /* The picture held for a tile, without asking for it; kept from being
       let go while this paint draws it. */
    function heldImage(level, x, y, side = null) {
      const store = open.tiles;
      const place = tilePlace({ level, x, y }, side);
      const entry = store.entries.get(pictureKey(place));
      if (!entry?.ready) return null;
      entry.frame = store.frame;
      return entry;
    }

    function decodePicture(blob) {
      if (typeof win.createImageBitmap === 'function') return win.createImageBitmap(blob);
      return new Promise((resolve, reject) => {
        const url = win.URL.createObjectURL(blob);
        const picture = new win.Image();
        picture.onload = () => { win.URL.revokeObjectURL(url); resolve(picture); };
        picture.onerror = () => { win.URL.revokeObjectURL(url); reject(new Error()); };
        picture.src = url;
      });
    }

    // The server projects the same samples (including refined coasts) for
    // either renderer. Only the last colouring pass changes.
    async function fetchPicture(entry, current) {
      const options = entry.controller ? { signal: entry.controller.signal } : {};
      const api = win.AtlasMapGpu;
      entry.renderer = 'view';
      if (api && entry.relief) {
        const renderer = reliefRenderer ||= api.local(doc);
        if (renderer.enabled()) {
          try {
            const tile = await api.read(await win.fetch(entry.url + '&kind=fields', options));
            if (entry.state !== 'loading' || current !== open || renderer !== reliefRenderer) throw Error('Stale');
            const picture = await renderer.paint(tile);
            entry.renderer = 'gpu';
            return picture;
          } catch (error) {
            if (entry.state !== 'loading' || current !== open || renderer !== reliefRenderer) throw error;
            if (error.message !== 'Unavailable field tile') renderer.reject(error);
          }
        }
        entry.renderer = api.preference() === 'off' ? 'off' : renderer.reason() || 'view';
      }
      const response = await win.fetch(entry.url, options);
      if (!response.ok) throw Error(String(response.status));
      return decodePicture(await response.blob());
    }

    function fetchTile(entry) {
      const store = open.tiles;
      const current = open;
      entry.state = 'loading';
      store.loading += 1;
      entry.controller = typeof win.AbortController === 'function' ? new win.AbortController() : null;
      fetchPicture(entry, current)
        .then(picture => {
          if (entry.state !== 'loading') {
            picture.close?.();
            return;
          }
          store.loading -= 1;
          Object.assign(entry, { state: 'ready', ready: true, picture, readyAt: clock(), controller: null });
          current.shown.set(entry.place, entry);
          // A tile fetched ahead (off the view) changes nothing drawn: the
          // next one is fetched without painting the view again at its best.
          if (open === current && entry.priority >= AHEAD_PRIORITY) pumpTiles();
          else if (open === current) drawTiles();
        })
        .catch(() => {
          if (entry.state !== 'loading') return;
          store.loading -= 1;
          Object.assign(entry, { state: 'failed', seen: clock(), failedAt: clock(), controller: null });
          // A tile in view that failed was asked for again only once the
          // view had not drawn it for a while: at rest, never, and the
          // coarser ground stood in for good with nothing said (Delta V16
          // tester on a disc world). It is asked for again after its wait;
          // after its last try the map's line says part of it is coarser.
          const tries = (store.failures.get(entry.key) || 0) + 1;
          store.failures.set(entry.key, tries);
          if (tries < TILE_TRIES) win.setTimeout(() => { if (open === current) drawTiles(); }, TILE_RETRY_MS + 20);
          else if (open === current) note(t('Part of this map could not be drawn at full detail'));
          if (open === current) drawTiles();
        });
    }

    function letGo(entry) {
      if (entry.state === 'loading') entry.controller?.abort();
      entry.picture?.close?.();
      Object.assign(entry, { state: 'gone', ready: false, picture: null });
    }

    /* While the world and this map are rebuilt under it (an edit applied
       from its Sculpt), no tile is asked for: the map's tiles are being
       written again, and the drawn ones stand until it reloads. */
    function holdTiles(on) {
      tilesHeld = Boolean(on);
      if (!tilesHeld && open) draw();
    }

    /* After a paint: tiles off the view let go, the wanted ones started in
       order, and the held pictures past TILES_HELD let go, longest unused
       first, never one drawn now. */
    function pumpTiles(current = open) {
      const store = current.tiles;
      const now = clock();
      let retried = false;
      for (const entry of store.entries.values()) {
        const stale = entry.frame !== store.frame && now - entry.seen > TILE_LET_GO_MS;
        // A failed tile in view is asked for again after its wait while it
        // has tries left; one off the view is let go, and has them all again
        // when the view comes back to it.
        const failed = entry.state === 'failed' && now - entry.failedAt > TILE_RETRY_MS;
        const retry = failed && (store.failures.get(entry.key) || 0) < TILE_TRIES;
        if (failed && stale) store.failures.delete(entry.key);
        if ((stale && (entry.state === 'loading' || entry.state === 'queued')) || retry || (failed && stale)) {
          if (entry.state === 'loading') store.loading -= 1;
          letGo(entry);
          store.entries.delete(entry.key);
          retried ||= retry && !stale;
        }
      }
      if (store.loading < TILES_AT_ONCE && !tilesHeld) {
        const wanted = [...store.entries.values()]
          .filter(entry => entry.state === 'queued' && entry.frame === store.frame)
          .sort((a, b) => a.priority - b.priority);
        for (const entry of wanted) {
          if (store.loading >= TILES_AT_ONCE) break;
          // Fetching ahead keeps slots free for the tiles a move asks for.
          if (entry.priority >= AHEAD_PRIORITY && store.loading >= AHEAD_AT_ONCE) break;
          fetchTile(entry);
        }
      }
      let held = 0;
      for (const entry of store.entries.values()) if (entry.ready) held += 1;
      for (const entry of store.entries.values()) {
        if (held <= TILES_HELD) break;
        if (!entry.ready || entry.frame === store.frame) continue;
        letGo(entry);
        store.entries.delete(entry.key);
        held -= 1;
      }
      // A coast asked for and then off the view: its fetch stopped; past
      // COASTS_HELD, the longest unused let go.
      const coasts = current.coasts;
      for (const [key, entry] of coasts) {
        if (entry.frame === store.frame) continue;
        if (entry.controller && now - entry.seen > TILE_LET_GO_MS) {
          entry.controller.abort();
          coasts.delete(key);
        } else if (!entry.controller && coasts.size > COASTS_HELD) {
          coasts.delete(key);
        }
      }
      // A tile let go for its next try is asked for by the next paint.
      if (retried && current === open) drawTiles();
      // The places' last pictures, without those let go.
      if (current.shown.size > TILES_HELD) {
        for (const [place, entry] of current.shown) {
          if (entry.state === 'gone') current.shown.delete(place);
        }
      }
    }

    /* Everything a map was fetching stopped, and its pictures let go. */
    function dropTiles(current) {
      if (!current?.tiles) return;
      for (const entry of current.tiles.entries.values()) letGo(entry);
      for (const entry of current.shown.values()) if (entry.state === 'gone') entry.picture = null;
      for (const entry of current.coasts.values()) entry.controller?.abort();
      current.tiles = tileStore();
      current.shown = new Map();
      current.coasts = new Map();
    }

    function coastPlace(tile) {
      return `coast|${appearanceQuery()}|${tile.level}|${tile.x}|${tile.y}`;
    }

    /* Ask for the vectors of this exact revision. The previous complete
       level already carries its own matching coasts. */
    function coast(tile) {
      const place = coastPlace(tile);
      const key = pictureKey(place);
      const coasts = open.coasts;
      let entry = coasts.get(key);
      if (entry) {
        coasts.delete(key);
        coasts.set(key, entry);
      } else {
        entry = { paths: null, frame: 0, seen: 0, controller: null };
        coasts.set(key, entry);
        const current = open;
        entry.controller = typeof win.AbortController === 'function' ? new win.AbortController() : null;
        getJson(tileUrl(tile, 'geography'), entry.controller ? { signal: entry.controller.signal } : undefined)
          .then(({ ok, body }) => {
            const paths = ok ? body.paths || [] : [];
            entry.paths = paths.filter(path => path.kind !== 'ripples').map(path => new win.Path2D(path.d));
            // The World map's ripple lines (Shallows: Ripple lines), each in
            // its own ink and opacity, drawn under the coast.
            entry.ripples = paths.filter(path => path.kind === 'ripples').map(path => ({
              path: new win.Path2D(path.d), colour: path.colour, opacity: Number(path.opacity) || 0.5,
              width: Number(path.width) || 0.7,
            }));
            entry.controller = null;
            if (open === current) draw();
          }).catch(() => {
            entry.controller = null;
            entry.paths = entry.paths || [];
            if (open === current) draw();
          });
      }
      entry.frame = open.tiles.frame;
      entry.seen = clock();
      return entry;
    }

    /* The coast held for a tile, without asking for it. */
    function heldCoast(level, x, y) {
      const place = coastPlace({ level, x, y });
      const entry = open.coasts.get(pictureKey(place));
      if (entry?.paths) {
        entry.frame = open.tiles.frame;
        return entry;
      }
      return null;
    }

    async function loadOverlays(current) {
      const worldId = encodeURIComponent(current.worldId);
      const missing = Promise.resolve({ ok: false, body: {} });
      // A region map's own roads and divisions (settled on first read).
      const peoples = current.region
        ? `/api/worlds/${worldId}/region-maps/${encodeURIComponent(current.region)}` : null;
      const level = encodeURIComponent(current.level || 'standard');
      // The world's lore map: a region's landmarks, and on both the cities
      // the author built (world/city_world.py map_marks).
      const [places, lines, roads, divisions] = await Promise.all([
        getJson(`/api/worlds/${worldId}/lore-map`).catch(() => ({ ok: false, body: {} })),
        getJson(subjectRoute(current, 'overlays')).catch(() => ({ ok: false, body: {} })),
        peoples ? getJson(`${peoples}/roads?level=${level}`).catch(() => missing) : missing,
        peoples ? getJson(`${peoples}/places?level=${level}&class=division`).catch(() => missing) : missing,
      ]);
      if (open !== current) return;
      const frame = current.info.frame;
      const project = (lat, lon) => {
        const point = laea()?.toFraction(frame, lat, lon);
        return point && point.fx > -0.05 && point.fx < 1.05 && point.fy > -0.05 && point.fy < 1.05
          ? [point.fx * frame.width, point.fy * frame.height] : null;
      };
      const line = points => points.map(([lat, lon]) => project(lat, lon));
      const lore = places?.ok ? places.body.features || [] : [];
      // A built city's outline and standing walls, on the frame.
      const lonlat = points => points.map(([lon, lat]) => project(lat, lon));
      // Its main streets, quarters, docks and bridges too, drawn once it is
      // large enough on screen (world/city_world.py map_drawing).
      const closed = ring => lonlat([...ring, ring[0]]);
      current.cities = lore.filter(row => row.city?.footprint?.length || row.city?.walls?.length).map(row => ({
        id: row.id,
        name: row.name,
        footprint: (row.city.footprint || []).map(closed),
        walls: (row.city.walls || []).map(lonlat),
        streets: (row.city.streets || []).map(street => ({ rank: street.rank, points: lonlat(street.line) })),
        quarters: (row.city.quarters || []).map(quarter => ({ type: quarter.type, name: quarter.name || '',
          points: closed(quarter.ring) })),
        docks: (row.city.docks || []).map(lonlat),
        bridges: (row.city.bridges || []).map(lonlat),
      }));
      current.places = (current.region ? lore : []).map(row => {
        const rank = PLACE_RANKS[row.category];
        if (rank === undefined) return null;
        const at = project(Number(row.lat), Number(row.lon));
        return at ? { name: row.name, rank, x: at[0], y: at[1] } : null;
      }).filter(Boolean).sort((a, b) => a.rank - b.rank);
      const onFrame = points => points.map(([fx, fy]) => [fx * frame.width, fy * frame.height]);
      // A continent's own borders and routes, settled on its fine ground
      // (C6), in place of the world's borders projected through the frame.
      const settled = lines.ok ? lines.body.settled || null : null;
      current.lines = {
        // A continent's or region's own rivers, routed on its fine ground,
        // each from the zoom its scale draws it at; else the world's.
        rivers: [
          ...(lines.ok ? lines.body.rivers || [] : []).map(row => ({ weight: row.weight, points: line(row.points) })),
          ...(settled?.rivers || []).map(row => ({ weight: row.weight, zoom: row.zoom || 1, points: onFrame(row.points) })),
        ],
        borders: (lines.ok ? lines.body.borders || [] : []).map(points => ({ points: line(points) })),
        levels: Object.keys(BORDER_STYLES).map(level => ({
          level, lines: (settled?.borders?.[level] || []).map(points => onFrame(points)),
        })),
        roads: (roads.ok ? roads.body.roads || [] : []).map(road =>
          win.AtlasMapMarkReading.line({ ...road, kind: road.rank }, onFrame(road.path))),
        routes: (settled?.routes || []).map(route => win.AtlasMapMarkReading.line(route, onFrame(route.path))),
        crossings: (settled?.crossings || []).map(row => ({ kind: row.kind, at: onFrame([row.at])[0] })),
        divisions: (divisions.ok ? divisions.body.divisions || [] : []).flatMap(row => (row.outline || [])
          .map(ring => onFrame([...ring, ring[0]]))),
      };
      stage?.setAttribute('data-routes', String(current.lines.routes.length));
      win.renderMapLayerLegend?.(null);
      draw();
    }

    // Whether anything over the ground may have changed since it was last
    // laid out (anything but a tile coming or fading in).
    let overDirty = true;

    function draw() {
      overDirty = true;
      drawTiles();
    }

    /* A paint for the tiles alone: what lies over them is kept as laid out
       while the view still waits for tiles (holdOver). */
    function drawTiles() {
      if (!open || frameRequest) return;
      frameRequest = (win.requestAnimationFrame || (fn => win.setTimeout(fn, 16)))(() => {
        frameRequest = 0;
        paint();
        placeSelection();
      });
    }

    // When the camera last moved, its pose then, and the repaint at rest.
    let lastMove = 0;
    let lastPose = '';
    let restTimer = 0;

    /* A view changes resolution as a whole. Mixing a close tile with its
       parent leaves a rectangle of different shading, and the parent's
       water lines are twice as far apart. Keep asking in centre order,
       but show the nearest complete level until the new one covers the
       view. Compare has its own set to the right of the divider. */
    function paintGround(ctx, tiles, side, view, bounds) {
      const { camera, width, height, ratio, level } = view;
      const store = open.tiles;
      const key = side ? 'comparison' : 'ground';
      const previous = store[key];
      let waiting = 0;
      let newest = 0;
      const requested = tiles.map((tile, order) => {
        const entry = image(tile, side, order);
        if (!entry.ready || entry.standing) {
          if (entry.state !== 'failed') waiting += 1;
          return null;
        }
        newest = Math.max(newest, entry.readyAt);
        // Fetch the vectors after the picture frees its connection.
        const lines = side ? null : coast(tile);
        if (lines && !lines.paths) waiting += 1;
        return { tile, entry, lines };
      });
      const complete = requested.every(Boolean);
      let fade = complete ? Math.min(1, (view.now - newest) / TILE_FADE_MS) : 0;
      let base = null;
      if (fade < 1 && tiles.length) {
        // A new revision of the same view can replace its tiles in any
        // order. Keep the previous complete drawing while that happens.
        if (previous && previous.length === tiles.length && previous.every(({ tile, entry }, i) =>
          entry.ready && tile.level === level && tile.x === tiles[i].x && tile.y === tiles[i].y)) {
          base = previous;
        }
        if (!base) base = sharedParent(level, side, bounds);
        if (!complete && level && (!base || level - base[0].tile.level > 2)) {
          // Keep a single whole-map fallback for a jump beyond the cache.
          if (!base && level > 1) image({ level: 0, x: 0, y: 0 }, side, -1001);
          tiles.forEach((tile, order) => {
            image({ level: level - 1, x: Math.floor(tile.x / 2), y: Math.floor(tile.y / 2) },
              side, open.warp ? HANDOFF_WARM_TILES - 0.5 + order / 1000 : order - 1000);
          });
        }
      }
      function drawLevel(rows) {
        for (const { tile, entry } of rows) {
          entry.frame = store.frame;
          const rect = tileRect(tile, camera, width, height, ratio);
          ctx.drawImage(entry.picture, rect.x, rect.y, rect.w, rect.h);
        }
      }
      if (base) drawLevel(base);
      if (complete) {
        if (!base) fade = 1;
        ctx.globalAlpha = fade;
        drawLevel(requested);
        ctx.globalAlpha = 1;
        if (fade === 1) store[key] = requested;
      }
      const rows = complete ? requested : base;
      // No isolated patch of water lines while neighbouring vectors load.
      const coasts = rows?.every(row => row.lines?.paths) ? rows : [];
      return { waiting, fading: complete && fade < 1, pictures: rows?.length || 0, coasts };
    }

    /* Draw each parent once at its own bounds. Cutting its image into
       separate source rectangles can clamp smoothing at the cuts. */
    function sharedParent(depth, side, bounds) {
      for (let level = depth - 1; level >= 0; level -= 1) {
        const rows = tilesFor(open.info, level, ...bounds).map(tile => ({
          tile, entry: heldImage(level, tile.x, tile.y, side),
          lines: side ? null : heldCoast(level, tile.x, tile.y),
        }));
        if (rows.length && rows.every(row => row.entry)) return rows;
      }
      return null;
    }

    /* Coast paths extend into their tracing halo. Clip every stroke to its
       tile, or the same ripples are inked twice along the joins. */
    function strokeCoast(ctx, entry, at, clip, view) {
      const { camera, width, height, ratio } = view;
      const pixel = at.span * camera.scale * ratio / open.info.tile_size;
      ctx.save();
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.beginPath();
      ctx.rect(clip.x, clip.y, clip.w, clip.h);
      ctx.clip();
      ctx.setTransform(pixel, 0, 0, pixel,
        ((at.cellX - camera.cx) * camera.scale + width / 2) * ratio,
        ((at.cellY - camera.cy) * camera.scale + height / 2) * ratio);
      // As on the World map, only the relief carries them.
      for (const ripple of open.view === 'relief' ? entry.ripples || [] : []) {
        ctx.globalAlpha = ripple.opacity;
        ctx.strokeStyle = ripple.colour;
        ctx.lineWidth = ripple.width * ratio / pixel;
        ctx.stroke(ripple.path);
      }
      ctx.globalAlpha = 1;
      ctx.strokeStyle = 'rgba(38, 52, 42, 0.9)';
      ctx.lineWidth = 0.9 * ratio / pixel;
      for (const path of entry.paths) ctx.stroke(path);
      ctx.restore();
    }

    /* The tiles fetched ahead at rest: those round the view at its level
       and the next level's under the middle of the view, nearest first. */
    function fetchAhead(view, left, top, right, bottom) {
      const info = open.info;
      const { camera, level } = view;
      const span = info.tile_size / (info.base_pixels_per_cell * 2 ** level);
      const inView = tile => tile.cellX + tile.span > left && tile.cellX < right
        && tile.cellY + tile.span > top && tile.cellY < bottom;
      const ahead = tilesFor(info, level, left - span, top - span, right + span, bottom + span)
        .filter(tile => !inView(tile));
      if (level < deepestLevel(info)) {
        const qx = (right - left) / 4;
        const qy = (bottom - top) / 4;
        ahead.push(...tilesFor(info, level + 1, camera.cx - qx, camera.cy - qy, camera.cx + qx, camera.cy + qy));
      }
      byCentre(ahead, camera.cx, camera.cy).slice(0, AHEAD_TILES)
        .forEach((tile, order) => {
          image(tile, null, AHEAD_PRIORITY + order);
          // Its coast too, once its picture is in: the held layer reaches
          // past the view (OVER_MARGIN) and inks the coasts it holds there.
          if (tile.level === level && heldImage(tile.level, tile.x, tile.y)) coast(tile);
        });
    }

    /* The frame's edge on screen (CSS px). */
    function frameEdge(view) {
      const { camera, width, height } = view;
      const frame = open.info.frame;
      const x = cell => (cell - camera.cx) * camera.scale + width / 2;
      const y = cell => (cell - camera.cy) * camera.scale + height / 2;
      return { left: x(0), top: y(0), right: x(frame.width), bottom: y(frame.height) };
    }

    /* A disc's rim on screen (CSS px): its hub, at the plane's (0, 0), and
       its radius; null on any other map. */
    function discRim(view) {
      const disc = open.info.disc;
      const frame = open.info.frame;
      if (!disc?.rim_km || !(frame.cell_km > 0)) return null;
      const { camera, width, height } = view;
      return { x: (-frame.x_min_km / frame.cell_km - camera.cx) * camera.scale + width / 2,
        y: (frame.y_max_km / frame.cell_km - camera.cy) * camera.scale + height / 2,
        radius: Number(disc.rim_km) / frame.cell_km * camera.scale };
    }

    /* What lies past the frame's edge: the colour the view gives the frame's
       corners, which its sea margin makes open water (the most common of the
       four, read off the whole frame's picture once it is held), so a map
       narrower than the screen stands on its own sea rather than on black.
       Null until that picture is in. The view's own level is drawn without
       its parents once it is complete (paintGround), so the whole frame's
       picture is asked for here, after the view's tiles: held only when a
       coarser level happened to be, a view chosen at a closer level stood
       on black. */
    function marginColour() {
      const entry = image({ level: 0, x: 0, y: 0 }, null, AHEAD_PRIORITY - 1);
      if (!entry?.ready || !entry.picture) return entry?.state === 'failed' ? null : undefined;
      if (open.margin?.picture === entry.picture) return open.margin.colour;
      const info = open.info;
      const base = info.base_pixels_per_cell;
      const across = Math.max(1, Math.floor(info.frame.width * base));
      const down = Math.max(1, Math.floor(info.frame.height * base));
      let colour = null;
      try {
        const probe = doc.createElement('canvas');
        probe.width = info.tile_size;
        probe.height = info.tile_size;
        const context = probe.getContext('2d', { willReadFrequently: true });
        context.drawImage(entry.picture, 0, 0, info.tile_size, info.tile_size);
        const counts = new Map();
        for (const [cx, cy] of [[2, 2], [across - 3, 2], [2, down - 3], [across - 3, down - 3]]) {
          const [r, g, b, a] = context.getImageData(Math.max(0, cx), Math.max(0, cy), 1, 1).data;
          if (a < 250) continue;
          const key = `rgb(${r}, ${g}, ${b})`;
          counts.set(key, (counts.get(key) || 0) + 1);
        }
        colour = [...counts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] || null;
      } catch (_error) {
        colour = null;
      }
      open.margin = { picture: entry.picture, colour };
      return colour;
    }

    /* Past the frame's edge, the margin colour (marginColour). Returns
       whether the paint still waits for that colour. */
    function paintMargin(ctx, view) {
      const { width, height, ratio } = view;
      const box = frameEdge(view);
      if (box.left <= 0 && box.top <= 0 && box.right >= width && box.bottom >= height) return false;
      const colour = marginColour();
      if (!colour) return colour === undefined;
      ctx.save();
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.fillStyle = colour;
      ctx.beginPath();
      ctx.rect(0, 0, width, height);
      ctx.rect(box.left, box.top, box.right - box.left, box.bottom - box.top);
      ctx.fill('evenodd');
      ctx.restore();
      return false;
    }

    // How many tiles the last paint was still waiting for.
    let tilesWaiting = 0;
    // Whether the last paint was fading a tile in.
    let lastFading = false;

    function paint() {
      if (!open || !canvas) return;
      if (appState().activeWorldId !== open.worldId) { close(); return; }
      const keyboard = el('keyboard-map-control');
      if (keyboard?.open) el('map-viewport')?.dispatchEvent(new win.Event('cartovox:keyboard-map-repaint'));
      const ratio = win.devicePixelRatio || 1;
      const { width, height } = size();
      if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
        canvas.width = Math.round(width * ratio);
        canvas.height = Math.round(height * ratio);
      }
      if (open.camera.pending) {
        fit();
        if (open.camera.pending) return;
      }
      // While the hand-off's warp lasts, the map is drawn on a canvas of its
      // own and set on the map's through the warp's mesh (drawWarped).
      const warped = Boolean(open.warp) && open.projection === 'laea';
      const shown = canvas.getContext('2d');
      const ctx = warped ? scratchContext(canvas.width, canvas.height) : shown;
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
      stage?.setAttribute('data-projection', open.projection);
      stage?.setAttribute('data-view', open.view);
      if (open.projection !== 'laea') {
        // A reprojected sheet: a whole picture, with no layers over it.
        const busy = paintSheet(ctx, width, height, ratio);
        if (open.sheet?.ready) open.firstGround?.();
        placeSwipe(width);
        ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        // The World tools drawing on the map (the Regions panel) draw on
        // the sheet through its projection.
        const onSheet = toolLayers.size ? sheetView(width, height) : null;
        if (onSheet) paintToolLayers(ctx, onSheet);
        if (grid()?.hexMode()) grid().paintOver(ctx, look());
        placeShell();
        stage?.setAttribute('aria-busy', busy ? 'true' : 'false');
        // The map's own tiles are not drawn: their fetches stop.
        releaseOver();
        open.tiles.frame += 1;
        pumpTiles();
        return;
      }
      open.tiles.frame += 1;
      const now = clock();
      // Moving: the tiles drawn with quicker smoothing, and once the map
      // has rested a moment it is drawn again at its best and fetches ahead.
      const pose = `${camera.cx}|${camera.cy}|${camera.scale}|${width}|${height}|${open.view}`;
      if (pose !== lastPose) {
        lastPose = pose;
        lastMove = now;
        win.clearTimeout(restTimer);
        restTimer = win.setTimeout(draw, AHEAD_AFTER_MS + 20);
      }
      const resting = now - lastMove >= MOVING_MS;
      // The still picture is drawn at its best. Moving or fading tiles in,
      // it stays at its best where this computer can afford it (Settings ›
      // Performance › Smoothing while the map moves, web/pan-smoothing.js:
      // measured, not guessed); elsewhere it is bilinear, since 'high' on a
      // software canvas builds mip levels for every tile, every frame, and
      // cost more than half the frame.
      const still = resting && !lastFading;
      const quality = still ? 'high' : (win.AtlasPanSmoothing?.movingQuality?.() || 'low');
      ctx.imageSmoothingQuality = quality;
      stage?.setAttribute('data-smoothing', still ? 'rest' : quality);
      const view = { camera, width, height, ratio, now, level };
      // Taking over from the World map, the World map shows past the frame.
      // A continent's frame has a sea margin all round; a region's or a
      // disc's corners may be land, and keep the stage's own ground.
      const marginWaits = !warped && !open.region && !info.disc && !stage?.hasAttribute('data-handoff-under')
        && paintMargin(ctx, view);
      const tiles = byCentre(tilesFor(info, level, left, top, right, bottom), camera.cx, camera.cy);
      const ground = paintGround(ctx, tiles, null, view, [left, top, right, bottom]);
      let { waiting, fading } = ground;
      if (marginWaits) waiting += 1;
      const { pictures, coasts } = ground;
      if (pictures) open.firstGround?.();
      // Compare: right of the divider, the second view's tiles.
      if (open.compare) {
        const split = Math.round(open.compare.at * width * ratio);
        ctx.save();
        ctx.beginPath();
        ctx.rect(split, 0, canvas.width - split, canvas.height);
        ctx.clip();
        const visible = tiles.filter(tile => {
          const rect = tileRect(tile, camera, width, height, ratio);
          return rect.x + rect.w >= split;
        });
        const divider = left + split / (ratio * camera.scale);
        const compared = paintGround(ctx, visible, open.compare, view, [divider, top, right, bottom]);
        waiting += compared.waiting;
        fading ||= compared.fading;
        ctx.restore();
      }
      // At rest with the view drawn: the tiles round it and the next
      // level's under its middle are fetched ahead, so a pan or a zoom in
      // finds them held.
      if (!waiting && now - lastMove >= AHEAD_AFTER_MS) fetchAhead(view, left, top, right, bottom);
      // Fading in, drawn again next frame; done fading, once more at its best.
      if (fading || (resting && !still)) drawTiles();
      lastFading = fading;
      const tilesIn = !waiting;
      placeSwipe(width);
      // The weather year's frame (continent-weather.js), under the coast.
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      if (living()?.paintUnder(ctx, width, height)) waiting += 1;
      // What lies over the ground: drawn here once the map is still and
      // its tiles are in; while it moves or tiles still come, held on its
      // own layer (holdOver), so a tile coming in repaints only the tiles.
      let over = null;
      if (warped || (resting && !waiting && !fading)) {
        releaseOver();
        over = paintOverGround(ctx, view, coasts, left, top, right, bottom);
        overDirty = false;
      } else {
        over = holdOver(view, coasts, left, top, right, bottom, resting);
        // Held, the names and lines are drawn on the map once it is still.
        waiting += 1;
      }
      if (over?.waiting) waiting += 1;
      paintShores(ctx, camera, width, height, ratio);
      paintFrame(ctx, view);
      if (warped) setWarped(shown, ratio, now, tilesIn, pictures);
      placeShell();
      distanceScale()?.schedule();
      // A flight (flyTo) is busy until the map comes to rest.
      tilesWaiting = waiting;
      if (open.home && !waiting) {
        const preview = el('home-map-preview');
        if (preview?.dataset.worldId === open.worldId) preview.hidden = true;
      }
      if (stage) stage.setAttribute('aria-busy', waiting || stage.hasAttribute('data-flying') ? 'true' : 'false');
      showDrawing(waiting > 0);
      stage?.setAttribute('data-level', String(level));
      stage?.setAttribute('data-view', open.view);
      if (over?.names) {
        stage?.setAttribute('data-label-zoom', over.names.zoom === null ? '' : String(over.names.zoom));
        stage?.setAttribute('data-labels', over.names.complete ? 'ready' : 'loading');
      }
      pumpTiles();
      syncCells();
      scheduleDetail();
      schedulePlanet();
      // A moving frame's time, for Auto's measurement.
      if (!still) win.AtlasPanSmoothing?.record?.({ quality, cost: clock() - now, at: now });
    }

    /* The canvas the map is drawn on while the hand-off's warp lasts. */
    let scratch = null;

    function scratchContext(width, height) {
      scratch = scratch || doc.createElement('canvas');
      if (scratch.width !== width || scratch.height !== height) {
        scratch.width = width;
        scratch.height = height;
      }
      return scratch.getContext('2d');
    }

    /* The frame drawn on the scratch canvas set on the map's through the
       hand-off's mesh, at this frame's strength; the warp let go once it
       has eased off, and the World map no longer shown through. When the
       first of the map's own tile pictures shows after taking over is kept
       (ms, for the journeys). */
    function setWarped(shown, ratio, now, tilesIn, pictures) {
      const warp = open.warp;
      if (pictures && warp.shown && !stage.hasAttribute('data-handoff-first')) {
        stage.setAttribute('data-handoff-first', String(Math.round(now - warp.began)));
      }
      const strength = warpStrength(now, tilesIn);
      drawWarped(shown, scratch, warp.mesh, strength, ratio);
      if (warp.relaxFrom && strength <= 0) {
        open.warp = null;
        scratch.width = 0;
        scratch.height = 0;
        scratch = null;
        stage.removeAttribute('data-handoff-under');
        draw();
      } else {
        drawTiles();
      }
    }

    /* Everything over the ground, in order: the coast, the lines, the
       living world's sky, the World tools' points, a sculpt, a focus, a
       region's places, the grid, the names and Measure. Returns how the
       names came out and whether anything is still coming. With `stamps`
       (an array), the places and names are laid out into it rather than
       drawn; null, they are left out. */
    function paintOverGround(ctx, view, tiles, left, top, right, bottom, stamps) {
      const info = open.info;
      const { camera, width, height, ratio } = view;
      let waiting = 0;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      // Only vectors from the same complete level as the ground.
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      // Traced on the tiles' pixels, which run on past the frame's edge,
      // where the ground is the edge's own cells drawn out: a coast meeting
      // the edge stops at it rather than running on in straight lines.
      const edge = frameEdge(view);
      ctx.save();
      ctx.beginPath();
      ctx.rect(edge.left, edge.top, edge.right - edge.left, edge.bottom - edge.top);
      ctx.clip();
      const rim = discRim(view);
      if (rim) {
        // A disc's frame is square round it: its corners hold the hidden
        // globe's ground, whose coast is not the disc's.
        ctx.beginPath();
        ctx.arc(rim.x, rim.y, rim.radius, 0, 2 * Math.PI);
        ctx.clip();
      }
      for (const { tile, lines } of tiles) {
        strokeCoast(ctx, lines, tile, tileRect(tile, camera, width, height, ratio), view);
      }
      ctx.restore();
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      const toScreen = (x, y) => [(x - camera.cx) * camera.scale + width / 2,
        (y - camera.cy) * camera.scale + height / 2];
      // A line's width past the view's edge is margin enough; the held
      // layer reaches past the view by bakeMargin as well (holdOver).
      const wide = bakeMargin;
      const reachX = (8 + (wide?.x || 0)) / camera.scale;
      const reachY = (8 + (wide?.y || 0)) / camera.scale;
      lineView = { left: left - reachX, top: top - reachY, right: right + reachX, bottom: bottom + reachY };
      paintLines(ctx, toScreen);
      lineView = null;
      // Clouds, night and storms over the ground, under the names.
      if (living()?.paintOver(ctx, width, height, toScreen)) waiting += 1;
      if (toolLayers.size) paintToolLayers(ctx, screenView());
      // How many of the World tools' points are drawn, for the journeys.
      stage?.setAttribute('data-tool-points', String([...toolLayers.values()]
        .reduce((sum, row) => sum + (row.drawn?.length || 0), 0)));
      sculptor?.paint(ctx, toScreen);
      paintFocus(ctx, toScreen, width, height);
      if (open.region && stamps !== null) paintPlaces(ctx, toScreen, width, height, stamps);
      // The grid and its marked lines over the ground, under the names.
      grid()?.paintOver(ctx, look());
      let names = null;
      if (stamps !== null) {
        // Held, the names are laid out over the margin too, on a sheet
        // that wide (letterStamps), so a drag finds them already there.
        const named = wide ? {
          width: width + 2 * wide.x, height: height + 2 * wide.y,
          toScreen: (x, y) => { const at = toScreen(x, y); return [at[0] + wide.x, at[1] + wide.y]; },
          rect: { left: left - wide.x / camera.scale, top: top - wide.y / camera.scale,
            right: right + wide.x / camera.scale, bottom: bottom + wide.y / camera.scale },
        } : { width, height, toScreen, rect: { left, top, right, bottom } };
        names = layer().paint(ctx, {
          frame: info.frame, scale: camera.scale, base: info.base_pixels_per_cell, ...named,
        }, { hidden: !open.overlays.labels, places: open.overlays.places, look: look(), chosen: open.chosen,
          collect: Boolean(stamps), borderNames: submapLook.names === 'border' });
        if (stamps) stamps.push(...layer().stamps());
      }
      measurer?.paintOver(ctx);
      return { names, waiting };
    }

    /* While the map moves, what lies over the ground is not laid out again
       every frame: its names, halos and lines were most of the frame's
       drawing. Its lines (the coast, rivers, borders, the tools' points) are
       drawn on a layer of their own over the map's canvas, moved and scaled
       with the map by the compositor, and laid out again once scaled past
       LINE_DRIFT as the frames' time allows (LINE_BUDGET), so their widths
       hardly change, and always once drifted far (OVER_SCALE_LIMIT,
       OVER_EDGE) or, at rest (`resting`), when the map has moved at all or
       anything over the ground changed. The names and marks are lettered once
       on a sheet (packStamps) and set down every frame on a layer of their
       own, unscaled, where the ground under each has moved (stampRect), so
       they keep their screen size as they do at rest; they are lettered
       again on the same terms as the lines' far drift, or when the zoom the
       names are chosen at changes. Returns how the names came out when laid
       out now, else null. */
    let overLayer = null;
    // The scales the held names and lines are shown at this frame (1 is
    // their size at rest), for the journeys; null while nothing is held.
    let heldNow = null;

    function holdOver(view, tiles, left, top, right, bottom, resting) {
      const { camera, width, height, ratio, now } = view;
      const layerCanvas = el('continent-over');
      const namesCanvas = el('continent-names');
      if (!layerCanvas || !namesCanvas) return paintOverGround(canvas.getContext('2d'), view, tiles, left, top, right, bottom);
      overLayer = overLayer || { canvas: layerCanvas, laid: null, names: null };
      const laid = overLayer.laid;
      const k = laid ? camera.scale / laid.scale : 0;
      // Where the view's corner as laid falls on screen now (CSS pixels);
      // the layer reaches laid.mx, laid.my past it (OVER_MARGIN).
      const dx = laid ? width / 2 * (1 - k) + (laid.cx - camera.cx) * camera.scale : 0;
      const dy = laid ? height / 2 * (1 - k) + (laid.cy - camera.cy) * camera.scale : 0;
      const lx = laid ? dx - k * laid.mx : 0;
      const ly = laid ? dy - k * laid.my : 0;
      const edge = OVER_EDGE * Math.max(width, height);
      const exact = laid && laid.cx === camera.cx && laid.cy === camera.cy && laid.scale === camera.scale;
      const coastLevel = tiles[0]?.tile.level;
      const holds = laid && laid.coastLevel === coastLevel
        && laid.width === width && laid.height === height && laid.ratio === ratio
        && (resting ? exact && !overDirty
          : k < OVER_SCALE_LIMIT && k > 1 / OVER_SCALE_LIMIT
            && lx < edge && ly < edge && lx + (width + 2 * laid.mx) * k > width - edge
            && ly + (height + 2 * laid.my) * k > height - edge);
      // Scaled past LINE_DRIFT with time enough since the last layout.
      const due = holds && !resting && Math.abs(Math.log(k)) > Math.log(LINE_DRIFT)
        && now - laid.at >= laid.cost * LINE_BUDGET;
      const zoom = win.AtlasContinentLabels?.labelZoom?.(camera.scale, open.info.base_pixels_per_cell) ?? null;
      const lettered = overLayer.names;
      const reletter = !holds || !lettered || lettered.zoom !== zoom;
      let drawn = null;
      if (!holds || due || reletter) {
        const began = clock();
        const mx = Math.round(width * OVER_MARGIN);
        const my = Math.round(height * OVER_MARGIN);
        const bake = Math.min(ratio, Math.sqrt(OVER_MAX_PIXELS / ((width + 2 * mx) * (height + 2 * my))));
        const w = Math.round((width + 2 * mx) * bake);
        const h = Math.round((height + 2 * my) * bake);
        if (layerCanvas.width !== w || layerCanvas.height !== h) {
          layerCanvas.width = w;
          layerCanvas.height = h;
        }
        layerCanvas.style.width = `${width + 2 * mx}px`;
        layerCanvas.style.height = `${height + 2 * my}px`;
        const ctx = layerCanvas.getContext('2d');
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.clearRect(0, 0, w, h);
        const stamps = reletter ? [] : null;
        // Everything over the ground is drawn in the view's own CSS pixels
        // at the screen's ratio; on this layer each transform its painters
        // set is moved into the margin and scaled to the layer's backing.
        const shift = bake / ratio;
        const setTransform = ctx.setTransform;
        ctx.setTransform = function (a, b, c, d, e, f) {
          return setTransform.call(this, a * shift, b * shift, c * shift, d * shift,
            e * shift + mx * bake, f * shift + my * bake);
        };
        // The coasts held past the view, at the coasts' level.
        const wideTiles = tiles.slice();
        if (tiles.length) {
          const seen = new Set(tiles.map(({ tile }) => `${tile.x}|${tile.y}`));
          for (const tile of tilesFor(open.info, coastLevel, left - mx / camera.scale, top - my / camera.scale,
            right + mx / camera.scale, bottom + my / camera.scale)) {
            if (seen.has(`${tile.x}|${tile.y}`)) continue;
            const lines = heldCoast(tile.level, tile.x, tile.y);
            if (lines) wideTiles.push({ tile, lines });
          }
        }
        bakeMargin = { x: mx, y: my };
        try {
          drawn = paintOverGround(ctx, view, wideTiles, left, top, right, bottom, stamps);
        } finally {
          delete ctx.setTransform;
          bakeMargin = null;
        }
        if (stamps) letterStamps(stamps, { ...view, width: width + 2 * mx, height: height + 2 * my }, zoom);
        overDirty = false;
        overLayer.laid = { coastLevel, cx: camera.cx, cy: camera.cy, scale: camera.scale, width, height, ratio,
          mx, my, at: clock(), cost: clock() - began };
        layerCanvas.style.transform = `matrix(1, 0, 0, 1, ${-mx}, ${-my})`;
      } else {
        layerCanvas.style.transform = `matrix(${k}, 0, 0, ${k}, ${lx}, ${ly})`;
      }
      layerCanvas.hidden = false;
      const namesScale = setDownStamps(namesCanvas, view);
      heldNow = { names: namesScale, lines: camera.scale / overLayer.laid.scale };
      return drawn;
    }

    /* The names and marks laid out (`stamps`, paintOverGround) lettered on
       one sheet of device pixels, each with the ground point it keeps its
       pixels about. */
    function letterStamps(stamps, view, zoom) {
      const { camera, width, height, ratio } = view;
      const across = Math.max(2048, Math.ceil(width * ratio) + 64);
      const packed = packStamps(stamps.map(stamp => stamp.box), ratio, across);
      const sheet = overLayer.names?.sheet || doc.createElement('canvas');
      // A sheet past what a canvas may hold drops the rows past it.
      const tall = Math.min(8192, Math.max(1, packed.height));
      sheet.width = across;
      sheet.height = tall;
      const ctx = sheet.getContext('2d');
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, across, tall);
      const items = [];
      stamps.forEach((stamp, index) => {
        const item = packed.items[index];
        if (item.sy + item.h > tall) return;
        ctx.save();
        ctx.beginPath();
        ctx.rect(item.sx, item.sy, item.w, item.h);
        ctx.clip();
        ctx.setTransform(ratio, 0, 0, ratio, item.sx - item.ox, item.sy - item.oy);
        stamp.draw(ctx);
        ctx.restore();
        const [ax, ay] = stamp.anchor;
        items.push({
          ...item, ax: ax * ratio, ay: ay * ratio, ppc: stamp.ppc || 0,
          shrink: stamp.ppc > 0 ? Math.min(1, camera.scale / stamp.ppc) : 1,
          fx: camera.cx + (ax - width / 2) / camera.scale, fy: camera.cy + (ay - height / 2) / camera.scale,
        });
      });
      overLayer.names = { sheet, items, zoom, pose: '', scale: 1 };
    }

    /* The lettered names set down on their layer where the map now has
       them, at their own pixels; the mean scale they are shown at (1 but
       below the zoom they were set at). */
    function setDownStamps(namesCanvas, view) {
      const { camera, width, height, ratio } = view;
      const names = overLayer.names;
      if (!names) return null;
      const pose = `${camera.cx}|${camera.cy}|${camera.scale}|${width}|${height}|${ratio}`;
      namesCanvas.hidden = false;
      if (names.pose === pose) return names.scale;
      names.pose = pose;
      const w = Math.round(width * ratio);
      const h = Math.round(height * ratio);
      if (namesCanvas.width !== w || namesCanvas.height !== h) {
        namesCanvas.width = w;
        namesCanvas.height = h;
      }
      const ctx = namesCanvas.getContext('2d');
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, w, h);
      let sum = 0;
      for (const item of names.items) {
        const rect = stampRect(item, camera, width, height, ratio);
        sum += rect.s;
        if (rect.x > w || rect.y > h || rect.x + rect.w < 0 || rect.y + rect.h < 0) continue;
        ctx.drawImage(names.sheet, item.sx, item.sy, item.w, item.h, rect.x, rect.y, rect.w, rect.h);
      }
      names.scale = names.items.length ? sum / names.items.length : 1;
      return names.scale;
    }

    /* The map at rest: everything is drawn on its canvas again and the
       held layers are let go (their memory too). */
    function releaseOver() {
      heldNow = null;
      if (!overLayer) return;
      for (const layerCanvas of [overLayer.canvas, el('continent-names')]) {
        if (!layerCanvas) continue;
        layerCanvas.hidden = true;
        layerCanvas.style.transform = '';
        layerCanvas.style.width = '';
        layerCanvas.style.height = '';
        layerCanvas.width = 0;
        layerCanvas.height = 0;
      }
      if (overLayer.names?.sheet) {
        overLayer.names.sheet.width = 0;
        overLayer.names.sheet.height = 0;
      }
      overLayer = null;
    }

    /* Tiles still coming a moment after the map moved (a view worked out
       for the first time takes seconds): "Drawing the map…" under the bar,
       so a slow step is not mistaken for a blank one. */
    let drawingTimer = 0;
    function showDrawing(busy) {
      const chip = el('continent-drawing');
      if (!chip) return;
      if (!busy) {
        win.clearTimeout(drawingTimer);
        drawingTimer = 0;
        chip.hidden = true;
        return;
      }
      if (drawingTimer || !chip.hidden) return;
      drawingTimer = win.setTimeout(() => {
        drawingTimer = 0;
        if (stage?.getAttribute('aria-busy') !== 'true' || !open) return;
        const rail = el('world-task-rail');
        const bar = rail?.offsetParent ? rail.getBoundingClientRect() : null;
        const box = stage.getBoundingClientRect();
        chip.style.top = `${Math.max(8, Math.round((bar ? bar.bottom : box.top) - box.top + 8))}px`;
        chip.hidden = false;
      }, DRAWING_AFTER_MS);
    }

    /* The cells the open view is worked out on at this zoom, in km: a
       region's step that draws it (its own views from the step that suits
       the zoom, the rest from its first step and, zoomed in, its finer
       simulated step: world/region_views.py step_for, finer_step), a
       continent's Standard or the finer level built under the middle of
       the view (continent_detail.level_for); null for a view drawn at
       world detail. */
    function workedCellKm() {
      const row = open?.info.views.find(item => item.id === open.view);
      if (!row || row.detail === 'world' || !open.camera) return null;
      const scale = open.camera.scale;
      if (open.region) {
        const steps = open.info.steps || [];
        if (!steps.length) return open.info.frame.cell_km;
        const finest = steps[steps.length - 1].cell_km;
        const units = step => step.cell_km / finest;
        if (row.own) {
          const pixel = 1 / Math.max(scale, 1e-9);
          return (steps.find(step => units(step) <= Math.max(pixel, 1)) || steps[steps.length - 1]).cell_km;
        }
        let chosen = steps[0];
        if (scale * units(steps[0]) > 1) {
          for (const step of steps.slice(1)) {
            if (step.kind !== 'simulated') continue;
            chosen = step;
            if (scale * units(step) <= 1) break;
          }
        }
        // High or Ultra built under the middle of the view, simulating
        // finer cells than the level open (a large region's finer physics).
        let km = chosen.cell_km;
        const pixelKm = finest / Math.max(scale, 1e-9);
        for (const [name, level] of Object.entries(open.info.detail?.levels || {})) {
          if (km <= pixelKm) break;
          if (!underView(name)) continue;
          for (const cell of level.simulated_km || []) {
            if (cell >= km * (1 - 1e-6)) continue;
            km = cell;
            if (cell <= pixelKm) break;
          }
        }
        return km;
      }
      const detail = open.info.detail;
      const levels = Object.entries(detail?.levels || {})
        .sort((a, b) => Number(a[1]?.per_standard || 0) - Number(b[1]?.per_standard || 0));
      if (!levels.length || scale <= 1) return open.info.frame.cell_km;
      const built = levels.filter(([name]) => underView(name));
      if (!built.length) return open.info.frame.cell_km;
      const [, level] = built.find(([, item]) => item.per_standard >= scale) || built[built.length - 1];
      return level.cell_km || open.info.frame.cell_km / level.per_standard;
    }

    /* Whether a finer level is built under the middle of the view. */
    function underView(name) {
      return (open.info.detail?.coverage?.[name] || []).some(([r0, r1, c0, c1]) =>
        open.camera.cy >= r0 && open.camera.cy < r1 && open.camera.cx >= c0 && open.camera.cx < c1);
    }

    function syncCells() {
      const badge = el('continent-cells');
      if (!badge) return;
      const km = open?.projection === 'laea' ? workedCellKm() : null;
      badge.hidden = !km;
      if (!km) return;
      const cell = km >= 1 ? measure('distance-km', km, km >= 10 ? 0 : 1) : measure('length-m', km * 1000);
      const text = t('{cell} cells', { cell });
      if (badge.textContent !== text) {
        badge.textContent = text;
        badge.title = t('At this zoom the view is worked out on cells of {cell}; zoom in for finer ones where the map has them', { cell });
      }
    }

    // -- the Planet follows the open map (globe.js showPlace) -------------

    /* The Planet turns to the open map and outlines on its sphere the part
       of the map on screen, so it says where on the world the author is
       looking; a view smaller than a few pixels of the planet is ringed.
       Asked at most ten times a second while the map moves. */
    let planetKey = '';
    let planetTimer = 0;
    const PLANET_RING_DEG = 1.5;
    // The Planet follows the map this long after it last moved.
    const PLANET_AFTER_MS = 180;
    /* The Planet follows the map once it rests: turning the globe while a
       zoom runs cost the zoom its frames. */
    function schedulePlanet() {
      const rest = lastMove + PLANET_AFTER_MS - clock();
      win.clearTimeout(planetTimer);
      planetTimer = win.setTimeout(() => {
        planetTimer = 0;
        syncPlanet();
      }, Math.max(0, rest));
    }

    function syncPlanet() {
      const globe = win.planetGlobe;
      if (!open?.camera || open.camera.pending || open.info.disc || open.projection !== 'laea') {
        hideLocator();
        return;
      }
      // The Planet shows the place where it is on screen; where it is put
      // away or folded, the locator in the map's corner does.
      const globeShown = Boolean(globe?.showPlace && globe.canvas?.offsetParent);
      const view = screenView();
      const frame = view.frame;
      // The part of the screen the map covers.
      const x0 = Math.max(0, frame.x);
      const y0 = Math.max(0, frame.y);
      const x1 = Math.min(view.width, frame.x + frame.width);
      const y1 = Math.min(view.height, frame.y + frame.height);
      if (!(x1 > x0 && y1 > y0)) return;
      const key = [x0, y0, x1, y1, open.camera.cx * 100, open.camera.cy * 100, open.camera.scale * 1e4,
        view.width, view.height, globeShown ? 1 : 0, open.minimap === undefined ? 2 : Number(open.minimap)]
        .map(Math.round).join(',');
      if (key === planetKey) return;
      const middle = view.unproject((x0 + x1) / 2, (y0 + y1) / 2);
      if (!middle) return;
      planetKey = key;
      const ring = [];
      const steps = 12;
      const edge = (ax, ay, bx, by) => {
        for (let k = 0; k < steps; k += 1) {
          const at = view.unproject(ax + (bx - ax) * k / steps, ay + (by - ay) * k / steps);
          if (at) ring.push([at.lat, at.lon]);
        }
      };
      edge(x0, y0, x1, y0);
      edge(x1, y0, x1, y1);
      edge(x1, y1, x0, y1);
      edge(x0, y1, x0, y0);
      const cosine = Math.max(0.05, Math.cos(middle.lat * Math.PI / 180));
      const reach = ring.reduce((most, [lat, lon]) => Math.max(most,
        Math.hypot(lat - middle.lat, (((lon - middle.lon + 540) % 360) - 180) * cosine)), 0);
      if (reach < PLANET_RING_DEG) {
        ring.length = 0;
        for (let k = 0; k < 32; k += 1) {
          const angle = k / 32 * 2 * Math.PI;
          ring.push([middle.lat + PLANET_RING_DEG * Math.cos(angle),
            middle.lon + PLANET_RING_DEG * Math.sin(angle) / cosine]);
        }
      }
      if (globeShown) globe.showPlace(middle.lat, middle.lon, ring);
      // Map aids' Minimap shows or puts away the locator; untouched, it
      // shows while the Planet is put away.
      if (open.minimap ?? !globeShown) paintLocator(middle, ring); else hideLocator();
      win.AtlasMapShell?.instance?.press('btn-map-minimap', locatorShown());
    }

    function locatorShown() {
      const node = el('continent-locator');
      return Boolean(node && !node.hidden);
    }

    // -- the locator: where the map lies on the world, without the Planet --

    /* A small map of the world round the open map, in its corner above the
       zoom buttons, while the Planet is put away: the world's natural
       colour, the open map's frame and, in gold, the part of it on screen.
       A click there moves the map to that place. */
    let locatorPicture = null;
    let locatorBox = null;

    function hideLocator() {
      const node = el('continent-locator');
      if (node) node.hidden = true;
      locatorBox = null;
    }

    function locatorImage() {
      const world = `/api/worlds/${encodeURIComponent(open.worldId)}`;
      // Read the host terrain as a 2:1 sheet. The Natural Colour globe's
      // snow and ice wash can hide the coastline on a cold region's inset.
      const url = open.region ? `${world}/map-thumbnail?file=01_relief.png&opening=1`
        : `${world}/dynamic-map?view=natural_colour&globe=1`;
      if (locatorPicture?.url !== url) {
        const picture = new win.Image();
        locatorPicture = { url, picture, ready: false };
        const entry = locatorPicture;
        picture.onload = () => {
          if (locatorPicture !== entry) return;
          entry.ready = true;
          planetKey = '';
          schedulePlanet();
        };
        picture.src = url;
      }
      return locatorPicture.ready ? locatorPicture.picture : null;
    }

    function paintLocator(middle, ring) {
      const node = el('continent-locator');
      const laeaApi = laea();
      if (!node || !laeaApi) return;
      const frame = open.info.frame;
      // The frame's outline in degrees, and the window round it
      // (locatorGeometry).
      const outline = [];
      for (const [ax, ay, bx, by] of [[0, 0, 1, 0], [1, 0, 1, 1], [1, 1, 0, 1], [0, 1, 0, 0]]) {
        for (let k = 0; k < 16; k += 1) {
          const at = laeaApi.fromFraction(frame, ax + (bx - ax) * k / 16, ay + (by - ay) * k / 16);
          if (at && Number.isFinite(at.lat)) outline.push([at.lat, at.lon]);
        }
      }
      const geometry = locatorGeometry(frame, outline);
      const { width, height, x, y } = geometry;
      locatorBox = geometry;
      const ratio = win.devicePixelRatio || 1;
      if (node.width !== width * ratio || node.height !== height * ratio) {
        node.width = width * ratio;
        node.height = height * ratio;
      }
      // The stylesheet's 100 px is a globe's; a sheet's card follows it.
      node.style.height = geometry.sheet ? `${height}px` : '';
      const ctx = node.getContext('2d');
      if (!ctx) return;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.clearRect(0, 0, width, height);
      // Past a sheet's edges is nothing, not sea.
      ctx.fillStyle = geometry.sheet ? 'rgb(8, 12, 18)' : 'rgb(12, 35, 64)';
      ctx.fillRect(0, 0, width, height);
      const picture = locatorImage();
      if (picture) {
        for (const rect of geometry.pictures) ctx.drawImage(picture, rect.x, rect.y, rect.width, rect.height);
      }
      const ringPath = points => {
        ctx.beginPath();
        points.forEach(([lat, lon], i) => (i ? ctx.lineTo(x(lon), y(lat)) : ctx.moveTo(x(lon), y(lat))));
        ctx.closePath();
      };
      ctx.lineWidth = 1;
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.7)';
      ringPath(outline);
      ctx.stroke();
      ctx.fillStyle = 'rgba(255, 214, 102, 0.25)';
      ctx.strokeStyle = 'rgb(255, 214, 102)';
      ctx.lineWidth = 1.5;
      ringPath(ring);
      ctx.fill();
      ctx.stroke();
      node.hidden = false;
      placeLocator();
    }

    /* In the corner above the zoom buttons and the living world's line. */
    function placeLocator() {
      const node = el('continent-locator');
      if (!node || node.hidden || !stage) return;
      const box = stage.getBoundingClientRect();
      const above = ['#map-viewport .zoom-controls', '#continent-living']
        .map(selector => doc.querySelector(selector))
        .filter(item => item?.offsetParent && !item.hidden)
        .reduce((least, item) => Math.min(least, item.getBoundingClientRect().top), box.bottom);
      node.style.bottom = `${Math.max(8, Math.round(box.bottom - above + 8))}px`;
    }

    function onLocatorClick(event) {
      if (!open || !locatorBox) return;
      const rect = event.currentTarget.getBoundingClientRect();
      const { lat, lon } = locatorBox.place((event.clientX - rect.left) / rect.width,
        (event.clientY - rect.top) / rect.height);
      const at = laea()?.toFraction(open.info.frame, lat, ((lon + 540) % 360) - 180);
      if (!at || !(at.fx >= 0 && at.fx <= 1 && at.fy >= 0 && at.fy <= 1)) {
        note(t('That place is off this map'));
        return;
      }
      stopFlight();
      flyTo(at.fx, at.fy, open.camera.scale);
    }

    function releasePlanet() {
      win.clearTimeout(planetTimer);
      planetTimer = 0;
      planetKey = '';
      win.planetGlobe?.clearPlace?.();
    }

    // -- finer detail where the author looks (world/continent_detail.py) ---

    /* The Standard cells on screen, [top, bottom, left, right], inside the
       frame. */
    function viewBox() {
      const { width, height } = size();
      const { cx, cy, scale } = open.camera;
      const frame = open.info.frame;
      return [Math.max(0, cy - height / 2 / scale), Math.min(frame.height, cy + height / 2 / scale),
        Math.max(0, cx - width / 2 / scale), Math.min(frame.width, cx + width / 2 / scale)];
    }

    function sharpening() {
      const sharpen = win.AtlasMapSharpen?.instance;
      if (sharpen?.enabled) return Boolean(sharpen.enabled());
      try { return win.localStorage.getItem('cartovox.mapSharpen') !== 'off'; } catch (_error) { return true; }
    }

    /* Sharpen as I zoom (View menu), on a continent the author has given
       finer detail (Finer detail here, once): once the map rests zoomed in
       past Standard's cells with no finer tile under the middle of the
       view, the finer level is built there too (one request at a time, each
       place asked for once, within the disk budget). A continent with none
       builds nothing until asked: the job takes minutes and the machine. */
    /* The finer levels the open map builds, coarsest first. */
    function detailLevels(current = open) {
      return current?.region ? Object.keys(current.info.detail?.levels || {}) : ['fine', 'finest'];
    }

    function scheduleDetail() {
      win.clearTimeout(detailTimer);
      // A region's High and Ultra are built only when asked for: each is a
      // chain of steps from the world, minutes of the machine.
      if (!open || open.region || open.projection !== 'laea' || !open.info.detail) return;
      if (open.info.detail.status !== 'current') return;
      // Do not silently re-build flat full-res tiles when the author manages
      // detail with the sparse Slope Detail Curve.
      if (open.info.detail.slope_curve_active) return;
      detailTimer = win.setTimeout(() => {
        if (!open || open.region || detailJob || !sharpening()) return;
        const info = open.info;
        if (!(open.camera.scale >= DETAIL_CELL_PX) || info.detail.status !== 'current') return;
        if (Number(info.detail.disk_bytes) >= Number(info.detail.budget_bytes)) return;
        const box = viewBox();
        const levels = detailLevels();
        const level = nextDetailLevel(info.detail.coverage, box, levels);
        // The finer of them is asked for only once its cells would show.
        if (!level || (level !== levels[0] && open.camera.scale
            < DETAIL_CELL_PX * (info.detail.levels?.[levels[0]]?.per_standard || 2))) return;
        const key = `${open.worldId}|${open.region || open.number}|${level}|${box.map(v => Math.round(v / 64)).join(',')}`;
        if (detailAsked.has(key)) return;
        detailAsked.add(key);
        addDetail(level, box, true);
      }, DETAIL_SETTLE_MS);
    }

    /* Finer detail here says so while its job runs on this map, and takes
       no second press: the first is building (one job at a time). */
    function syncFiner() {
      const button = el('continent-finer');
      if (!button) return;
      const mine = Boolean(detailJob && open && detailJob.worldId === open.worldId
        && detailJob.region === open.region && detailJob.number === open.number);
      button.disabled = Boolean(detailJob);
      button.setAttribute('aria-busy', String(mine));
      button.textContent = mine ? t('Building finer detail…') : t('Finer detail here');
      const ranges = el('continent-mountains-build');
      if (ranges) {
        ranges.disabled = Boolean(detailJob);
        ranges.setAttribute('aria-busy', String(mine));
      }
    }

    let shoreRows = [];

    function clearShores() {
      shoreRows = [];
      const list = el('continent-shore-list');
      if (list) list.replaceChildren();
      const note = el('continent-shore-note');
      if (note) {
        note.hidden = true;
        note.textContent = '';
      }
      const rebuild = el('continent-shore-rebuild');
      if (rebuild) rebuild.hidden = true;
      const panel = el('continent-shores');
      if (panel) panel.hidden = true;
      const ranges = el('continent-mountains');
      if (ranges) ranges.hidden = true;
    }

    function syncShoreRebuild() {
      const rebuild = el('continent-shore-rebuild');
      if (rebuild) rebuild.hidden = !shoreRows.some(row => row.checked);
    }

    function renderShoreList() {
      const list = el('continent-shore-list');
      const note = el('continent-shore-note');
      if (!list || !note) return;
      list.replaceChildren();
      if (!shoreRows.length) {
        note.hidden = false;
        note.textContent = t('No stair-stepped shore is waiting for finer tiles.');
      } else {
        note.hidden = true;
        note.textContent = '';
        for (const row of shoreRows) {
          const label = doc.createElement('label');
          const box = doc.createElement('input');
          box.type = 'checkbox';
          box.checked = row.checked !== false;
          box.dataset.shore = row.tile_id;
          const text = doc.createElement('span');
          text.textContent = t('Shore {tile}, score {score}', { tile: row.tile_id, score: row.score });
          label.append(box, text);
          list.appendChild(label);
        }
      }
      syncShoreRebuild();
    }

    async function scanShores() {
      if (!open || open.region) return;
      const button = el('continent-shore-scan');
      if (button) button.setAttribute('aria-busy', 'true');
      const world = `/api/worlds/${encodeURIComponent(open.worldId)}`;
      const { ok, body } = await getJson(
        `${world}/continent-blocky-shores?number=${encodeURIComponent(open.number)}&level=fine`);
      if (button) button.setAttribute('aria-busy', 'false');
      if (!open || open.region) return;
      if (!ok) {
        shoreRows = [];
        el('continent-shore-list')?.replaceChildren();
        const note = el('continent-shore-note');
        if (note) {
          note.hidden = false;
          note.textContent = t('The coast scan could not be read.');
        }
        syncShoreRebuild();
        draw();
        return;
      }
      shoreRows = (body.tiles || []).map(row => ({ ...row, checked: true }));
      renderShoreList();
      draw();
    }

    /* Checked stair-stepped shores, in the frame the map is panning. */
    function paintShores(ctx, camera, width, height, ratio) {
      if (!open || open.region || open.projection !== 'laea') return;
      const rows = shoreRows.filter(row => row.checked);
      if (!rows.length) return;
      const frame = open.info.frame;
      ctx.save();
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.setLineDash([5, 4]);
      for (const row of rows) {
        const x0 = (row.fx0 * frame.width - camera.cx) * camera.scale + width / 2;
        const y0 = (row.fy0 * frame.height - camera.cy) * camera.scale + height / 2;
        const x1 = (row.fx1 * frame.width - camera.cx) * camera.scale + width / 2;
        const y1 = (row.fy1 * frame.height - camera.cy) * camera.scale + height / 2;
        ctx.lineWidth = 2.5;
        ctx.strokeStyle = 'rgba(42, 32, 18, 0.9)';
        ctx.strokeRect(x0, y0, x1 - x0, y1 - y0);
        ctx.lineWidth = 1.25;
        ctx.strokeStyle = 'rgb(255, 214, 102)';
        ctx.strokeRect(x0, y0, x1 - x0, y1 - y0);
      }
      ctx.restore();
    }

    /* Build `level` (fine or finest; the next one the view asks for when
       none) under the view's Standard cells `box` (the screen's when none).
       `tileIds` rebuilds those finer tiles and no others. */
    async function addDetail(level = null, box = null, auto = false, tileIds = null, mountains = false) {
      if (!open || detailJob || detailPending || !open.info.detail) return;
      const current = open;
      const levels = detailLevels(current);
      const chosen = Array.isArray(tileIds) && tileIds.length ? tileIds.map(String) : null;
      // Mountains and foothills: the whole continent's ranges, at Finest.
      const ranges = Boolean(mountains) && !chosen && !current.region;
      box = chosen || ranges ? null : (box || viewBox());
      level = chosen ? (level || 'fine') : ranges ? 'finest'
        : (level || nextDetailLevel(current.info.detail?.coverage, box, levels) || levels[levels.length - 1]);
      const window = chosen || ranges ? null : box.map(v => Math.round(v * 100) / 100);
      // A region's finer level is built through its own job, under the
      // view of the level open (world/region_generation.py plan_window).
      const world = `/api/worlds/${encodeURIComponent(current.worldId)}`;
      const url = current.region
        ? `${world}/region-maps/${encodeURIComponent(current.region)}/generate`
        : `${world}/continents/${current.number}/detail`;
      const payload = current.region ? { level, window, from: current.level }
        : (chosen ? { level, tile_ids: chosen } : ranges ? { level, mountains: true } : { level, window });
      const send = asked => getJson(asked.estimate_only ? `${url}?estimate=1` : url, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(asked) });
      const costs = win.AtlasJobCosts;
      detailPending = true;
      const { ok, body } = await (costs ? costs.start(send, payload, said => {
        if (open === current && said) note(said);
      }) : send(payload)).finally(() => { detailPending = false; });
      if (open !== current) return;
      if (!ok) {
        // A zoom reports limits that the author can act on.
        if (!auto || body.status === 'over_budget' || body.cost?.fits === false) {
          note(body.status === 'over_budget'
            ? t('The finer detail has reached its disk budget; free some or raise it in the Continents panel')
            : (win.AtlasJobCosts?.text(body.cost, 'error') || body.error || t('The finer detail could not start.')));
        }
        return;
      }
      if (body.status === 'ready') {
        if (!auto) note(t('Finer detail is already built here'));
        return;
      }
      detailJob = { worldId: current.worldId, number: current.number, region: current.region };
      stage?.setAttribute('data-finer', 'building');
      syncFiner();
      // The tile nearest the middle is finished first: take each tile in
      // as it is (continent_detail._build_level).
      const watch = win.setInterval(() => {
        if (open === current && detailJob) refreshDetail();
      }, DETAIL_WATCH_MS);
      if (ranges) note(t('Mountain detail is coming for the ranges and their foothills…'));
      else note({ finest: t('Finest detail is coming for this place…'), high: t('High detail is coming for this place…'),
        ultra: t('Ultra detail is coming for this place…') }[level] || t('Fine detail is coming for this place…'));
      const done = async (message) => {
        win.clearInterval(watch);
        detailJob = null;
        stage?.setAttribute('data-finer', 'idle');
        syncFiner();
        if (open !== current) return;
        if (message) note(message);
        await refreshDetail();
        if (chosen && open === current && !current.region) await scanShores();
      };
      bridge().pollGenerationLogs?.(current.worldId, {
        kind: current.region ? 'region_map' : 'continent_detail',
        onComplete: () => done(t('Finer detail is ready')),
        onFailure: () => done(t('The finer detail could not be built.')),
        onCancel: () => done(t('Stopped; the finished tiles are kept')),
      });
    }

    /* A region's places: a mark and a name beside it. With `stamps`, each is
       laid out into it to be lettered later (paintOverGround). */
    function paintPlaces(ctx, toScreen, width, height, stamps) {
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
        const font = ctx.font;
        const letter = c => {
          c.font = font;
          c.lineWidth = 3;
          c.strokeStyle = 'rgba(250, 247, 238, 0.9)';
          c.fillStyle = realm ? 'rgba(102, 30, 48, 0.95)' : 'rgba(24, 26, 30, 0.95)';
          if (realm) {
            c.textAlign = 'center';
            c.textBaseline = 'middle';
            c.strokeText(text, x, y);
            c.fillText(text, x, y);
            return;
          }
          c.beginPath();
          c.arc(x, y, place.rank === 0 ? 3.5 : 2.5, 0, Math.PI * 2);
          c.fill();
          c.textAlign = 'left';
          c.textBaseline = 'middle';
          c.strokeText(text, x + 6, y);
          c.fillText(text, x + 6, y);
        };
        if (stamps) stamps.push({ box: [box[0] - 4, box[1] - 4, box[2] + 4, box[3] + 4], anchor: [x, y], ppc: 0, draw: letter });
        else letter(ctx);
      }
    }

    function layer() {
      if (!labelLayer) {
        labelLayer = win.AtlasContinentLabels.createLayer({ fetchJson: url => getJson(url), onLoad: () => draw() });
      }
      return labelLayer;
    }

    /* The lettering the map's look asks for: the Satellite look's light
       names on a dark halo, read from the theme; the drawn looks' inks. */
    function look() {
      const satellite = appState().mapPresentation?.map_style === 'satellite';
      const styles = win.getComputedStyle?.(doc.documentElement);
      const token = (name, fallback) => (styles?.getPropertyValue(name) || '').trim() || fallback;
      return {
        satellite,
        names: appState().mapPresentation?.map_names,
        sans: token('--sans', 'Archivo, sans-serif'),
        ink: token('--map-rail-symbol', 'rgb(244, 240, 230)'),
        halo: token('--map-scrim', 'rgba(8, 12, 20, 0.8)'),
      };
    }

    /* A focus dims all but its ground and outlines it. */
    function paintFocus(ctx, toScreen, width, height) {
      const rings = open.focus?.rings;
      if (!rings?.length) return;
      const frame = open.info.frame;
      const path = new win.Path2D();
      path.rect(0, 0, width, height);
      for (const ring of rings) {
        ring.forEach(([fx, fy], i) => {
          const [x, y] = toScreen(fx * frame.width, fy * frame.height);
          if (i) path.lineTo(x, y); else path.moveTo(x, y);
        });
        path.closePath();
      }
      ctx.save();
      ctx.fillStyle = 'rgba(12, 16, 22, 0.55)';
      ctx.fill(path, 'evenodd');
      ctx.strokeStyle = 'rgba(250, 247, 238, 0.95)';
      ctx.lineWidth = 1.6;
      ctx.setLineDash([6, 3]);
      for (const ring of rings) {
        ctx.beginPath();
        ring.forEach(([fx, fy], i) => {
          const [x, y] = toScreen(fx * frame.width, fy * frame.height);
          if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y);
        });
        ctx.closePath();
        ctx.stroke();
      }
      ctx.restore();
    }

    /* The foot of the World/Maps pill with the tools it floats (Saved
       views, Find places wrap to a row of their own under it on a phone). */
    function railBottom(rail) {
      let bottom = rail.getBoundingClientRect().bottom;
      for (const child of rail.querySelectorAll('*')) {
        if (child.offsetParent) bottom = Math.max(bottom, child.getBoundingClientRect().bottom);
      }
      return bottom;
    }

    /* A select as wide as the choice it shows, not its longest option:
       the Compare chip's list holds long names. */
    let measureContext = null;
    function fitSelect(select) {
      const chosen = select?.selectedOptions?.[0];
      if (!chosen || !select.offsetParent) return;
      const style = win.getComputedStyle(select);
      measureContext = measureContext || doc.createElement('canvas').getContext('2d');
      if (!measureContext) return;
      measureContext.font = style.font;
      const text = measureContext.measureText(chosen.textContent || '').width;
      const edges = ['paddingLeft', 'paddingRight', 'borderLeftWidth', 'borderRightWidth']
        .reduce((sum, name) => sum + (parseFloat(style[name]) || 0), 0);
      select.style.width = `${Math.ceil(text + edges + 4)}px`;
    }

    /* What only a closer map has stands in the World map's own slots
       (fitIntoShell); what floats over the map -- the search under Find
       places, the panels, the results -- is placed under the top rail. */
    function placeShell() {
      if (!stage) return;
      const box = stage.getBoundingClientRect();
      placeFind(box);
      placeResolution();
      placePanels(box);
      placeGridCard();
    }

    /* On a phone the scope wraps onto a row of its own under the rail, where
       the resolution line stands: the line steps down under it. */
    function placeResolution() {
      const line = el('continent-resolution')?.parentElement;
      const scope = el('continent-scope');
      if (!line || !scope?.offsetParent) return;
      const crumbs = scope.getBoundingClientRect();
      // Measured again only when the scope moved or changed size.
      const key = `${Math.round(crumbs.right)},${Math.round(crumbs.bottom)}`;
      if (line.dataset.scopeKey === key) return;
      line.dataset.scopeKey = key;
      for (const name of ['top', 'left', 'right']) line.style.removeProperty(name);
      const at = line.getBoundingClientRect();
      if (at.left >= crumbs.right || at.right <= crumbs.left || at.top >= crumbs.bottom || at.bottom <= crumbs.top) return;
      const host = line.offsetParent?.getBoundingClientRect();
      if (!host) return;
      // Under the scope at its left: the Planet's chip holds the right.
      line.style.top = `${Math.round(crumbs.bottom - host.top + 4)}px`;
      line.style.left = `${Math.round(crumbs.left - host.left)}px`;
      line.style.right = 'auto';
    }

    /* The grid card stands at the top middle, as the World map's does; a
       rail grown by the scope would run under it, so it stands below it. */
    function placeGridCard() {
      const card = el('continent-grid');
      const rail = el('world-task-rail');
      if (!card || card.hidden || !rail?.offsetParent) return;
      const at = card.getBoundingClientRect();
      const under = rail.getBoundingClientRect();
      if (at.left >= under.right || at.right <= under.left || at.top >= under.bottom || at.bottom <= under.top) return;
      const host = card.parentElement.getBoundingClientRect();
      card.style.top = `${Math.round(under.bottom - host.top + 8)}px`;
    }

    /* The card and the focus summary stand at the left, under the top rail
       and the search under Find places: the map's own panels (the Planet,
       the inspector) hold the right. */
    function placePanels(box = stage.getBoundingClientRect()) {
      const rail = el('world-task-rail');
      const search = el('continent-find');
      const narrow = box.width <= 760;
      const under = Math.max(box.top,
        rail?.offsetParent ? (narrow ? railBottom(rail) : rail.getBoundingClientRect().bottom) : box.top,
        search && !search.hidden ? search.getBoundingClientRect().bottom : box.top);
      const top = Math.max(8, Math.round(under - box.top + 8));
      // Above the scale and readout in the bottom-left corner.
      const readout = el('map-dock-readout');
      const floor = readout?.offsetParent ? Math.min(box.bottom, readout.getBoundingClientRect().top) : box.bottom;
      const bottom = Math.max(8, Math.round(box.bottom - floor + 8));
      const resolution = narrow && el('continent-resolution')?.getBoundingClientRect();
      for (const id of ['continent-dossier', 'continent-focus', 'continent-export', 'continent-sculpt', 'continent-plates']) {
        const panel = el(id);
        if (!panel || panel.hidden) continue;
        if (panel.dataset.panelDock) {
          for (const name of ['top','bottom','max-height']) panel.style.removeProperty(name);
          continue;
        }
        const bounds = resolution?.width > 0 && panel.getBoundingClientRect();
        const overlapsResolution = bounds
          && bounds.left < resolution.right && bounds.right > resolution.left;
        const panelTop = overlapsResolution ? Math.max(top, Math.ceil(resolution.bottom - box.top + 8)) : top;
        panel.style.top = `${panelTop}px`;
        panel.style.maxHeight = `${Math.max(160, Math.round(box.height - panelTop - bottom))}px`;
        if (id === 'continent-focus') panel.style.bottom = `${bottom}px`;
      }
      // The World map's cell inspector stands at the map's top left: a fine
      // cell's reading covered the scope in the rail. It stands under the
      // rail too while a reading of this map is open.
      const inspector = el('cell-inspector');
      if (inspector?.dataset.panelDock) {
        inspector.style.removeProperty('top');
        inspector.style.removeProperty('max-height');
        return;
      }
      const host = inspector?.offsetParent;
      if (host && !inspector.classList.contains('hidden') && el('cell-inspector-body')?.dataset.continentCell) {
        const frame = host.getBoundingClientRect();
        const below = Math.max(8, Math.round(under - frame.top + 8));
        inspector.style.top = `${below}px`;
        inspector.style.maxHeight = `${Math.max(160, Math.round(floor - frame.top - below - 8))}px`;
      }
      placeHandoffChip(box);
    }

    /* The hand-off's chip stands above the World dock at the foot of the
       map, centred: at the stage's foot it sat under the dock. The status
       line it once stood over reads in the readout stack (buildStage). */
    function placeHandoffChip(box = stage?.getBoundingClientRect()) {
      const chip = el('continent-handoff');
      if (!chip || chip.hidden || !box) return;
      // The dock and the grip that raises the World drawer above it.
      const top = ['map-dock', 'map-dock-grip'].map(el).filter(node => node?.offsetParent)
        .reduce((least, node) => Math.min(least, node.getBoundingClientRect().top), box.bottom);
      chip.style.bottom = `${Math.max(8, Math.round(box.bottom - top + 8))}px`;
      chip.style.maxWidth = `${Math.max(160, Math.round(box.width - 32))}px`;
    }

    // The view in frame cells while a paint draws its lines: a line wholly
    // off it is not laid at all (thousands of rivers on a continent).
    let lineView = null;

    function polyline(ctx, points, toScreen) {
      if (lineView) {
        const box = lineBox(points);
        if (box[0] > lineView.right || box[2] < lineView.left
            || box[1] > lineView.bottom || box[3] < lineView.top) return;
      }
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
      if (appState().mapPresentation?.rivers !== false) {
        const framePixels = Math.max(open.info.frame.width, open.info.frame.height) * open.camera.scale;
        const riverZoom = open.region ? framePixels / RIVER_REFERENCE_PX : zoom;
        ctx.strokeStyle = 'rgba(54, 118, 178, 0.9)';
        for (const river of lines.rivers) {
          if (river.zoom && riverZoom < river.zoom) continue;
          ctx.lineWidth = Math.min(4, river.weight * (0.7 + 0.25 * Math.log2(zoom)));
          polyline(ctx, river.points, toScreen);
        }
      }
      let borders = 0;
      if (open.overlays.borders) {
        ctx.strokeStyle = 'rgba(122, 32, 52, 0.85)';
        ctx.lineWidth = 1.3;
        ctx.setLineDash([5, 3]);
        for (const border of lines.borders) polyline(ctx, border.points, toScreen);
        // A continent's counties, states and realms on its fine ground.
        for (const { level, lines: drawn } of lines.levels || []) {
          const style = BORDER_STYLES[level];
          if (zoom < style.zoom) continue;
          ctx.lineWidth = style.width;
          ctx.setLineDash(style.dash);
          for (const points of drawn) polyline(ctx, points, toScreen);
          borders += drawn.length;
        }
        // A region's own divisions, finer than the realms' borders.
        ctx.lineWidth = 1;
        ctx.setLineDash([2, 3]);
        for (const ring of lines.divisions || []) polyline(ctx, ring, toScreen);
        ctx.setLineDash([]);
      }
      let routes = 0;
      if (open.overlays.roads && lines.roads?.length) {
        // A region's roads: main roads first seen, tracks once zoomed in.
        // At the whole region's zoom they are lighter and thinner, so the
        // network does not cover the ground it runs over; they come to
        // full weight by four times in.
        const weight = Math.max(ROAD_FIT_WEIGHT, Math.min(1, ROAD_FIT_WEIGHT
          + (1 - ROAD_FIT_WEIGHT) * Math.log2(zoom) / 2));
        ctx.strokeStyle = 'rgba(120, 82, 44, 0.85)';
        ctx.globalAlpha = weight;
        for (const road of lines.roads) {
          if (!visibleRegionRoad(road)) continue;
          const style = ROAD_STYLES[road.rank] || ROAD_STYLES.track;
          ctx.lineWidth = style.width * weight;
          ctx.setLineDash(style.dash);
          polyline(ctx, road.points, toScreen);
          routes += 1;
        }
        ctx.setLineDash([]);
        ctx.globalAlpha = 1;
      }
      if (open.overlays.roads && lines.routes?.length) {
        // A continent's roads, railways and sea lanes on its fine ground,
        // and where they bridge, ford or ferry a river once zoomed in.
        for (const route of lines.routes) {
          const style = ROUTE_STYLES[route.rank] || ROUTE_STYLES.track;
          ctx.strokeStyle = style.ink;
          ctx.lineWidth = style.width;
          ctx.setLineDash(style.dash);
          polyline(ctx, route.points, toScreen);
          routes += 1;
        }
        ctx.setLineDash([]);
        if (zoom >= CROSSING_ZOOM) paintCrossings(ctx, lines.crossings || [], toScreen);
      }
      stage?.setAttribute('data-borders-drawn', String(borders));
      stage?.setAttribute('data-routes-drawn', String(routes));
      paintCities(ctx, toScreen);
    }

    /* The inks a built city is drawn in on the map's look. */
    function cityInks() {
      const style = appState().mapPresentation?.map_style || 'natural';
      return CITY_INKS[CITY_DARK_LOOKS.has(style) ? 'dark' : CITY_PAPER_LOOKS.has(style) ? 'paper' : 'plan'];
    }

    /* Screen pixels across a set of frame lines, the widest way. */
    function screenSpan(lines, toScreen) {
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (const line of lines) {
        for (const point of line) {
          if (!point) continue;
          const [x, y] = toScreen(point[0], point[1]);
          if (x < x0) x0 = x;
          if (x > x1) x1 = x;
          if (y < y0) y0 = y;
          if (y > y1) y1 = y;
        }
      }
      return x1 >= x0 ? { span: Math.max(x1 - x0, y1 - y0), x: (x0 + x1) / 2, y: (y0 + y1) / 2 } : null;
    }

    /* A city's line as a path, filled or stroked by its caller. */
    function cityPath(ctx, points, toScreen) {
      let pen = false;
      ctx.beginPath();
      for (const point of points) {
        if (!point) { pen = false; continue; }
        const [x, y] = toScreen(point[0], point[1]);
        if (pen) ctx.lineTo(x, y); else ctx.moveTo(x, y);
        pen = true;
      }
    }

    /* The cities the author built, as the city builder left them: the built
       area once the town is more than its mark, then its quarters, main
       streets, walls, docks and bridges, and the quarters' names closer in.
       Read from the lore map, which follows every save of the city. */
    function paintCities(ctx, toScreen) {
      let drawn = 0;
      const inks = cityInks();
      for (const city of open.overlays.places ? open.cities || [] : []) {
        const reach = screenSpan(city.footprint.length ? city.footprint : city.walls, toScreen);
        if (!reach || reach.span < CITY_OUTLINE_PX) continue;
        const near = reach.span >= CITY_STREETS_PX;
        ctx.save();
        ctx.setLineDash([]);
        ctx.lineJoin = 'round';
        ctx.lineCap = 'round';
        ctx.lineWidth = 1.2;
        ctx.strokeStyle = inks.edge;
        ctx.fillStyle = inks.built;
        for (const ring of city.footprint) {
          cityPath(ctx, ring, toScreen);
          ctx.fill();
          ctx.stroke();
        }
        if (near) {
          for (const quarter of city.quarters) {
            const tint = inks.quarters[quarter.type];
            if (!tint) continue;
            ctx.fillStyle = tint;
            cityPath(ctx, quarter.points, toScreen);
            ctx.fill();
          }
          // The main streets: a pale road in a dark casing on the plan's
          // look, a single inked line on the paper and dark ones.
          const width = Math.max(1, Math.min(4, reach.span / 120));
          for (const pass of inks.casing ? ['casing', 'road'] : ['road']) {
            for (const street of city.streets) {
              const high = street.rank === 'high';
              ctx.strokeStyle = pass === 'casing' ? inks.casing : high ? inks.high : inks.main;
              ctx.lineWidth = (high ? 1.4 : 1) * width + (pass === 'casing' ? 1.6 : 0);
              cityPath(ctx, street.points, toScreen);
              ctx.stroke();
            }
          }
          ctx.strokeStyle = inks.dock;
          ctx.lineWidth = Math.max(1.2, width);
          for (const dock of city.docks) {
            cityPath(ctx, dock, toScreen);
            ctx.stroke();
          }
        }
        ctx.lineWidth = near ? Math.max(2.4, Math.min(5, reach.span / 90)) : 2.4;
        ctx.strokeStyle = inks.wall;
        for (const wall of city.walls) {
          cityPath(ctx, wall, toScreen);
          ctx.stroke();
        }
        if (near) {
          ctx.strokeStyle = inks.bridge;
          ctx.lineWidth = Math.max(2, Math.min(5, reach.span / 100));
          ctx.lineCap = 'butt';
          for (const bridge of city.bridges) {
            cityPath(ctx, bridge, toScreen);
            ctx.stroke();
          }
          paintQuarterNames(ctx, city, inks, toScreen);
        }
        ctx.restore();
        drawn += 1;
      }
      stage?.setAttribute('data-cities-drawn', String(drawn));
    }

    /* A named quarter's name at its middle, once the quarter is large enough
       on screen to hold it. */
    function paintQuarterNames(ctx, city, inks, toScreen) {
      const named = city.quarters.filter(quarter => quarter.name);
      if (!named.length) return;
      ctx.font = `italic 11px ${look().sans}`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.lineWidth = 3;
      ctx.strokeStyle = inks.halo;
      ctx.fillStyle = inks.name;
      for (const quarter of named) {
        const at = screenSpan([quarter.points], toScreen);
        if (!at || at.span < CITY_QUARTER_NAME_PX || ctx.measureText(quarter.name).width > at.span * 0.9) continue;
        ctx.strokeText(quarter.name, at.x, at.y);
        ctx.fillText(quarter.name, at.x, at.y);
      }
    }

    /* A bridge as a short bar across the road, a ford as a ring, a ferry as
       a diamond, each with a light halo. */
    function paintCrossings(ctx, crossings, toScreen) {
      ctx.lineWidth = 1.2;
      for (const crossing of crossings) {
        if (!crossing.at) continue;
        const [x, y] = toScreen(crossing.at[0], crossing.at[1]);
        ctx.beginPath();
        if (crossing.kind === 'ford') {
          ctx.arc(x, y, 2.6, 0, Math.PI * 2);
        } else if (crossing.kind === 'ferry') {
          ctx.moveTo(x, y - 3.2);
          ctx.lineTo(x + 3.2, y);
          ctx.lineTo(x, y + 3.2);
          ctx.lineTo(x - 3.2, y);
          ctx.closePath();
        } else {
          ctx.rect(x - 3, y - 1.6, 6, 3.2);
        }
        ctx.fillStyle = 'rgba(250, 247, 238, 0.92)';
        ctx.fill();
        ctx.strokeStyle = crossing.kind === 'ferry' ? 'rgba(58, 130, 168, 0.95)' : 'rgba(120, 82, 44, 0.95)';
        ctx.stroke();
      }
    }

    // -- reading a cell ----------------------------------------------------

    async function readAt(px, py, mark) {
      if (!open) return;
      if (open.projection !== 'laea') {
        // On a sheet: the reading of the map's own cell shown there.
        const box = open.sheetBox;
        if (!box || open.sheet?.key !== sheet().key) return;
        const sx = (px - box.x) / box.width;
        const sy = (py - box.y) / box.height;
        if (sx < 0 || sx > 1 || sy < 0 || sy > 1) return;
        const current = open;
        const { ok, body } = await getJson(`${subjectRoute(current, 'cell')}&projection=${encodeURIComponent(current.projection)}`
          + `&sx=${sx.toFixed(6)}&sy=${sy.toFixed(6)}`);
        if (open !== current) return;
        if (!ok) { note(t(body.error || '')); return; }
        showReading(body);
        return;
      }
      const { width, height } = size();
      const camera = open.camera;
      const frame = open.info.frame;
      const fx = (camera.cx + (px - width / 2) / camera.scale) / frame.width;
      const fy = (camera.cy + (py - height / 2) / camera.scale) / frame.height;
      if (fx < 0 || fx > 1 || fy < 0 || fy > 1) return;
      const current = open;
      const { ok, body } = await getJson(`${subjectRoute(current, 'cell')}&fx=${fx.toFixed(6)}&fy=${fy.toFixed(6)}`);
      if (open !== current || !ok) return;
      showReading(body, mark);
    }

    /* A place given in the world's degrees (a World facts record, an
       Advisor finding, a deposit), found on the open map: flown to and
       read there. False when no map is open on its own plane or the place
       lies off it, so the World map finds it instead. */
    function focusPlace(lat, lon) {
      if (!open || !open.camera) return false;
      const frame = open.info.frame;
      const at = laea()?.toFraction(frame, Number(lat), Number(lon));
      if (!at || !(at.fx >= 0 && at.fx <= 1 && at.fy >= 0 && at.fy <= 1)) return false;
      // A place on the map shown in another projection: back to the map's
      // own plane, where its camera can fly to it.
      if (open.projection !== 'laea') setProjection('laea');
      flyTo(at.fx, at.fy, Math.max(open.camera.scale, open.camera.fit * 4));
      const current = open;
      getJson(`${subjectRoute(current, 'cell')}&fx=${at.fx.toFixed(6)}&fy=${at.fy.toFixed(6)}`)
        .then(({ ok, body }) => { if (open === current && ok) showReading(body); });
      return true;
    }

    function showReading(cell, mark) {
      const inspector = el('cell-inspector');
      const host = el('cell-inspector-body');
      if (!inspector || !host) return;
      const title = el('cell-inspector-title');
      if (title) title.textContent = win.AtlasMapMarkReading?.text(mark)
        || t('{name} · fine cell', { name: open?.region ? regionTitle(open.info) : open?.info?.name || t('Continent') });
      // On a disc a place is so far from the hub, on a bearing; past the
      // rim is the Edge.
      const where = cell.hub
        ? t('{distance} from the hub, bearing {bearing}°', {
          distance: measure('distance-km', cell.hub.distance_km), bearing: grouped(cell.hub.bearing_deg) })
        : sheetWhere({ lat: cell.latitude, lon: cell.longitude }) || `${grouped(Math.abs(cell.latitude), 2)}°${cell.latitude >= 0 ? 'N' : 'S'}, ${grouped(Math.abs(cell.longitude), 2)}°${cell.longitude >= 0 ? 'E' : 'W'}`;
      const rows = [
        [t('Where'), where],
        // A two-sided disc's cell says which face it is on.
        ...(cell.hub?.face ? [[t('Face'), cell.hub.face === 'back' ? t('The back') : t('The front')]] : []),
        [t('Ground'), cell.edge ? t('The Edge') : cell.land ? t('Land') : t('Sea')],
        [t('Height'), measure('length-m', cell.elevation_m)],
        [t('Temperature'), t('{mean} a year · {range}', {
          mean: measure('temperature-c', cell.temperature_c, 1, { fixed: true }),
          range: Units.range('temperature-c', [cell.coldest_c, cell.warmest_c], {
            digits: 1, fixed: true, separator: ` ${t('to')} ` }) })],
        [t('Rain'), measure('precipitation-mm', cell.precipitation_mm, Units.current() === 'imperial' ? 1 : 0)],
      ];
      if (cell.koppen) rows.push([t('Köppen'), `${cell.koppen.code} · ${cell.koppen.name}`]);
      // A continent's reading is of the finest level built where it lies.
      if (!cell.region && cell.level) {
        rows.push([t('Detail'), cell.level === 'finest' ? t('Finest')
          : cell.level === 'fine' ? t('Fine') : t('Standard')]);
      }
      // A region's reading is of the finest level built where it lies too.
      if (cell.region && cell.read_level && cell.read_level !== cell.level) {
        rows.push([t('Detail level'), t({ high: 'High', ultra: 'Ultra' }[cell.read_level] || 'Standard')]);
      }
      if (cell.detail) {
        rows.push([t('Detail'), cell.detail === 'procedural'
          ? t('Drawn to match its {cell} climate cell', { cell: measure('distance-km', cell.climate_cell_km, 2) })
          : t('Simulated')]);
      }
      if (cell.rock) rows.push([t('Rock'), cell.rock]);
      if (cell.bedrock) rows.push([t('Bedrock'), cell.bedrock]);
      if (cell.biome) rows.push([t('Biome'), cell.biome]);
      if (cell.soil) rows.push([t('Soil'), cell.soil]);
      // The author's own regions that take in this cell (world/own_region_maps.py).
      if (cell.own_regions?.length) rows.push([t('Your regions'), cell.own_regions.map(row => row.name).join(', ')]);
      const world = cell.world_cell || {};
      const worldRows = [
        [t('Height'), measure('length-m', world.elevation_m)],
        [t('Temperature'), measure('temperature-c', world.temperature_c, 1, { fixed: true })],
        [t('Rain'), measure('precipitation-mm', world.precipitation_mm, Units.current() === 'imperial' ? 1 : 0)],
      ];
      if (world.biome) worldRows.push([t('Biome'), world.biome]);
      const table = list => `<dl class="continent-reading">${list.map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`).join('')}</dl>`;
      const lead = cell.region
        ? t('A {cell} cell of the region map', { cell: cell.cell_km >= 1
          ? measure('distance-km', cell.cell_km, 2)
          : measure('length-m', cell.cell_km * 1000, cell.cell_km < 0.01 ? 1 : 0) })
        : t('A {cell} cell of the continent map', { cell: measure('distance-km', cell.cell_km, 1) });
      host.innerHTML = `<p class="continent-reading-note">${escapeHtml(lead)}</p>
        ${table(rows)}
        <h4 class="continent-reading-head">${escapeHtml(cell.hub ? t('The climate cell it lies in')
          : t('The world cell it lies in (row {row}, column {col})', { row: world.row, col: world.col }))}</h4>
        ${table(worldRows)}`;
      host.dataset.continentCell = `${cell.row},${cell.col}`;
      if (!cell.edge && Number.isFinite(cell.latitude) && Number.isFinite(cell.longitude)) {
        appState().reportPlace = {
          latitude: cell.latitude, longitude: cell.longitude,
          layer: `${open.info.name || t(open.region ? 'Region' : 'Continent')} · ${t(open.info.views.find(row => row.id === open.view)?.title || open.view)}`,
        };
      }
      // The reading uses the finer cell. Attribution uses the world's
      // climate run at those same coordinates.
      if (!cell.edge && appState().climateExplainArmed && win.explainCellClimate) {
        if (!cell.hub) {
          const source = doc.createElement('p');
          source.className = 'continent-reading-note';
          source.textContent = t('The explanation uses the world climate model at this point.');
          host.appendChild(source);
        }
        host.insertAdjacentHTML('beforeend', '<div id="cell-why" class="cell-why"></div>');
        win.explainCellClimate(cell.latitude, cell.longitude);
      }
      living()?.annotateReading(host, cell);
      if (inspector.classList.contains('hidden')) {
        inspector.classList.remove('hidden');
        inspectorOpened = true;
      }
      placePanels();
    }

    // -- names: cards, Find and Focus --------------------------------------

    const gazetteer = () => win.AtlasContinentGazetteer;

    function readUrl(read, query) {
      const world = `/api/worlds/${encodeURIComponent(open.worldId)}`;
      if (open.region) {
        return `${world}/region-maps/${encodeURIComponent(open.region)}/${read}?${new URLSearchParams({ ...query, level: open.level || 'standard' })}`;
      }
      return `${world}/continents/${open.number}/${read}?${new URLSearchParams(query)}`;
    }

    /* A named feature's or place's card, beside the map. */
    async function openCard(id) {
      if (!open || !id) return;
      const current = open;
      open.chosen = id;
      draw();
      const card = el('continent-dossier');
      const { ok, body } = await getJson(readUrl('feature', { id }));
      if (open !== current || open.chosen !== id) return;
      if (!ok) {
        note(body.error || t('That place could not be read.'));
        return;
      }
      card.innerHTML = gazetteer().cardHtml(body, { worldId: open.worldId,
        region: open.region ? `${open.region}:${open.level || 'standard'}` : null });
      card.dataset.feature = id;
      card.dataset.kind = body.type === 'place' ? `place:${body.place?.class || ''}` : body.kind;
      living()?.annotateCard(card, body);
      card.hidden = false;
      placePanels();
    }

    function closeCard() {
      const card = el('continent-dossier');
      if (card) {
        card.hidden = true;
        card.innerHTML = '';
        delete card.dataset.feature;
        delete card.dataset.kind;
      }
      if (open) {
        open.chosen = null;
        draw();
      }
    }

    /* The results go; `away` puts the search itself away too. */
    function closeFind(away = false) {
      const results = el('continent-find-results');
      if (results) {
        results.hidden = true;
        results.innerHTML = '';
      }
      win.clearTimeout(findTimer);
      if (!away) return;
      const search = el('continent-find');
      if (search && !search.hidden) {
        search.hidden = true;
        const finder = el('btn-place-finder');
        finder?.setAttribute('aria-expanded', 'false');
        finder?.classList.remove('is-active');
        if (stage && !stage.hidden) placePanels();
      }
    }

    async function find(text) {
      if (!open) return;
      const query = String(text || '').trim();
      const results = el('continent-find-results');
      if (!query) { closeFind(); return; }
      const asked = ++findRequest;
      const current = open;
      const { ok, body } = await getJson(readUrl('features', { q: query }));
      if (open !== current || asked !== findRequest) return;
      results.innerHTML = ok ? gazetteer().resultsHtml(body, 12, { region: Boolean(current.region) })
        : `<p class="continent-find-empty">${escapeHtml(body.error || t('The names could not be read.'))}</p>`;
      results.hidden = false;
    }

    /* The search under Find places in the top rail, where the World map's
       place finder opens: this map's own names. */
    function placeFind(box = stage.getBoundingClientRect()) {
      const search = el('continent-find');
      if (!search || search.hidden) return;
      if (search.dataset.panelDock) {
        search.style.removeProperty('top');
        search.style.removeProperty('left');
        return;
      }
      const rail = el('world-task-rail');
      const anchor = el('btn-place-finder');
      const under = rail?.offsetParent ? railBottom(rail) : box.top;
      const from = anchor?.offsetParent ? anchor.getBoundingClientRect().left : box.left + 8;
      const left = Math.max(8, Math.min(Math.round(from - box.left), Math.round(box.width - search.offsetWidth - 8)));
      search.style.left = `${left}px`;
      search.style.top = `${Math.max(8, Math.round(under - box.top + 4))}px`;
    }

    function toggleFind() {
      const search = el('continent-find');
      if (!search) return;
      if (!search.hidden) {
        closeFind(true);
        return;
      }
      search.hidden = false;
      const finder = el('btn-place-finder');
      finder?.setAttribute('aria-expanded', 'true');
      finder?.classList.add('is-active');
      placeShell();
      el('continent-find-input')?.focus({ preventScroll: true });
    }

    /* A drag or a wheel takes the camera back from a flight. */
    function stopFlight() {
      if (!flight) return;
      win.cancelAnimationFrame?.(flight);
      flight = 0;
      stage?.removeAttribute('data-flying');
    }

    /* Fly the camera to a point of the frame (fractions), at a scale. */
    function flyTo(fx, fy, scale, duration = FLIGHT_MS) {
      if (!open) return;
      const camera = open.camera;
      const frame = open.info.frame;
      const deepest = open.info.base_pixels_per_cell * 2 ** open.info.max_level;
      const target = { cx: fx * frame.width, cy: fy * frame.height,
        scale: Math.max(camera.fit, Math.min(deepest, scale || camera.scale)) };
      const from = { cx: camera.cx, cy: camera.cy, scale: camera.scale };
      const reduced = doc.documentElement?.dataset?.motion === 'reduced'
        || Boolean(win.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);
      if (flight) win.cancelAnimationFrame?.(flight);
      const clock = () => win.performance?.now?.() ?? Date.now();
      const started = clock();
      const step = () => {
        if (!open || open.camera !== camera) return;
        const f = reduced || !duration ? 1 : Math.min(1, (clock() - started) / duration);
        const ease = f < 0.5 ? 2 * f * f : 1 - (-2 * f + 2) ** 2 / 2;
        camera.cx = from.cx + (target.cx - from.cx) * ease;
        camera.cy = from.cy + (target.cy - from.cy) * ease;
        camera.scale = Math.exp(Math.log(from.scale) + (Math.log(target.scale) - Math.log(from.scale)) * ease);
        paint();
        placeSelection();
        if (f < 1) {
          flight = (win.requestAnimationFrame || (fn => win.setTimeout(fn, 16)))(step);
        } else {
          flight = 0;
          stage?.removeAttribute('data-flying');
          // Busy no longer: the map rests where the flight ended.
          draw();
        }
      };
      stage?.setAttribute('data-flying', 'true');
      step();
    }

    /* The scale that shows a thing of `areaKm2` well: a third of the
       screen across, or close in on a point. */
    function scaleFor(areaKm2) {
      const { width, height } = size();
      const info = open.info;
      const across = Math.sqrt(Math.max(0, Number(areaKm2) || 0)) / info.frame.cell_km;
      const close = info.base_pixels_per_cell * 2 ** Math.min(3, info.max_level);
      return across > 2 ? Math.min(close, Math.min(width, height) * 0.34 / across) : close;
    }

    /* A found or listed thing: fly to it and open its card. */
    function goTo(control) {
      const id = control.dataset.continentFeature;
      const at = String(control.dataset.at || '').split(',').map(Number);
      if (at.length === 2 && at.every(Number.isFinite)) flyTo(at[0], at[1], scaleFor(control.dataset.area));
      openCard(id);
    }

    // -- focus on a sub-region ---------------------------------------------

    async function enterFocus(id) {
      if (!open || !id) return;
      const current = open;
      note(t('Reading the region…'));
      const { ok, body } = await getJson(readUrl('focus', { id }));
      if (open !== current) return;
      note('');
      if (!ok) {
        note(body.error || t('That region could not be read.'));
        return;
      }
      const panel = el('continent-focus');
      const catalogue = appState().mapCatalog || [];
      panel.innerHTML = gazetteer().focusHtml(body, {
        title: viewId => catalogue.find(row => row.id === viewId)?.title || viewId,
        viewFor: viewId => continentViewFor(viewId, open.info),
      });
      panel.dataset.feature = id;
      panel.hidden = false;
      placePanels();
      closeCard();
      closeFind();
      // The camera before the first focus is where Esc goes back to.
      open.focus = { id, rings: body.frame?.outline || [], camera: open.focus?.camera || { ...open.camera } };
      stage.setAttribute('data-focus', id);
      frameBox(body.frame?.bbox, panel.getBoundingClientRect().width);
    }

    /* Fit the camera to a box of the frame (fractions), clear of a panel
       `aside` px wide on the left. */
    function frameBox(bbox, aside = 0) {
      if (!open || !Array.isArray(bbox)) return;
      const { width, height } = size();
      const frame = open.info.frame;
      const w = Math.max(1, (bbox[2] - bbox[0]) * frame.width);
      const h = Math.max(1, (bbox[3] - bbox[1]) * frame.height);
      const start = Math.min(width - 160, aside + 16);
      const room = width - start - 8;
      const deepest = open.info.base_pixels_per_cell * 2 ** open.info.max_level;
      const scale = Math.max(open.camera.fit * 0.5,
        Math.min(deepest, 0.86 * Math.min(room / w, Math.max(120, height - 96) / h)));
      // The box's centre sits in the middle of the room right of the panel.
      const across = (start + room / 2 - width / 2) / scale;
      flyTo(((bbox[0] + bbox[2]) / 2 * frame.width - across) / frame.width, (bbox[1] + bbox[3]) / 2, scale);
    }

    function leaveFocus() {
      if (!open?.focus) return;
      const back = open.focus.camera;
      open.focus = null;
      const panel = el('continent-focus');
      panel.hidden = true;
      panel.innerHTML = '';
      delete panel.dataset.feature;
      stage.removeAttribute('data-focus');
      if (back) flyTo(back.cx / open.info.frame.width, back.cy / open.info.frame.height, back.scale);
      else draw();
    }

    // -- Export › Large map… ------------------------------------------------

    function closeExportMenu() {
      const items = el('continent-export-items');
      if (!items || items.hidden) return;
      items.hidden = true;
      el('btn-export-dropdown')?.setAttribute('aria-expanded', 'false');
    }

    /* The world's own exports, from a continent or region map: the World
       map's Export menu opens over the map, which stays open. A disc's
       world is its disc, so a disc does not offer them. */
    function worldExports(format) {
      closeExportMenu();
      if (!open || open.info.disc) return;
      if (format) {
        win.AtlasMapShell?.instance?.worldClick(format);
        return;
      }
      el('export-dropdown-menu')?.classList.add('continent-world-exports');
      // After this click has finished: the World menu closes on a click
      // outside it, and this one is.
      win.setTimeout(() => win.AtlasMapShell?.instance?.worldClick('btn-export-dropdown'), 0);
    }

    function toggleExportMenu() {
      const items = el('continent-export-items');
      if (!items) return;
      items.hidden = !items.hidden;
      // One Export menu at a time: the world's, opened over this map, goes.
      if (!items.hidden) el('export-dropdown-menu')?.classList.add('hidden');
      el('btn-export-dropdown')?.setAttribute('aria-expanded', items.hidden ? 'false' : 'true');
      if (!items.hidden) items.querySelector('[role="menuitem"]')?.focus({ preventScroll: true });
    }

    /* The export panels stand at the map's left edge, where the Map layers
       drawer opens over them: the drawer is put away when one is chosen, as
       the World map's Render Studio puts it away, so the chosen panel is on
       top and in reach. */
    function yieldMapLayers() {
      const library = el('generated-map-library');
      if (!library || library.classList.contains('is-panel-collapsed')) return;
      win.atlasLayout?.setCollapsedPanel?.('generated-map-library', true);
    }

    /* Export › Large map; with `studio`, Render Studio's sheet of the open
       map: the same panel with a live preview, a map look for the picture
       alone, a title and, on a disc, a round sheet (large-map-export.js).
       One export panel at a time: the atlas plates go. */
    function openLargeMap({ studio = false } = {}) {
      closeExportMenu();
      if (!open || !win.AtlasLargeMapExport) return;
      if (!exporter) {
        exporter = win.AtlasLargeMapExport.createPanel({
          doc, win, host: stage, getJson,
          poll: (worldId, options) => bridge().pollGenerationLogs?.(worldId, options),
          onLayout: () => placePanels(),
        });
      }
      closeCard();
      closePlates();
      yieldMapLayers();
      // A region map exports with its own names, roads and divisions (R4).
      exporter.open({
        worldId: open.worldId,
        subject: open.region ? { kind: 'region', id: open.region, level: open.level || 'standard' }
          : { kind: 'continent', number: open.number },
        name: open.region ? regionTitle(open.info) : open.info.name || t('Continent {number}', { number: open.number }),
        views: open.info.views.map(view => ({ ...view, title: t(view.title) })),
        seasons: open.info.seasons,
        seasonLabels: Object.fromEntries(open.info.seasons.map(season => [season, t(SEASON_LABELS[season] || season)])),
        view: open.view, season: open.season,
        // The key's choices, for an export of the view on screen.
        choices: choices(),
        // The grid at its spacing, with the world's marked lines, while it
        // is on.
        grid: grid()?.exportGrid() || null,
        studio, disc: Boolean(open.info.disc),
        // Render Studio paints with the World map's brushes and stamps
        // (render-painting.js, loaded with Render Studio's own scripts).
        ensurePainting: () => bridge().ensureWorkspace?.('render'),
        requestConfirmation: options => bridge().requestConfirmation?.(options),
        // The World map's looks, the one it wears chosen first.
        styles: [...(el('map-style-select')?.options || [])]
          .map(option => ({ value: option.value, label: option.textContent.trim() })),
        style: el('map-style-select')?.value || '',
      });
    }

    /* Export › Atlas plates: a continent's plates (the whole continent,
       then each realm framed whole, world/continent_atlas.py) or a region
       map's (world/region_atlas.py), each drawn when first asked for and
       saved as a PNG. */
    async function openPlates() {
      closeExportMenu();
      if (!open) return;
      closeCard();
      exporter?.close();
      yieldMapLayers();
      const panel = el('continent-plates');
      const current = open;
      const language = win.__atlasInterfaceLanguage?.language?.() || 'en';
      const worldId = encodeURIComponent(current.worldId);
      const where = current.region
        ? `region-atlas?region=${encodeURIComponent(current.region)}&level=${encodeURIComponent(current.level || 'standard')}`
        : `continent-atlas?number=${current.number}`;
      panel.hidden = false;
      panel.innerHTML = `<header class="continent-panel-head">
          <div class="continent-panel-title"><span class="continent-panel-kind">${escapeHtml(t('Export'))}</span>
            <h3 id="continent-plates-title">${escapeHtml(t('Atlas plates'))}</h3></div>
          <button type="button" class="continent-panel-close" data-panel-close data-continent-plates-close
                  aria-label="${escapeHtml(t('Close atlas plates'))}">×</button>
        </header>
        <div class="continent-panel-body"><p class="continent-export-intro" role="status">${escapeHtml(t('Reading the plates…'))}</p></div>`;
      placePanels();
      const { ok, body } = await getJson(`/api/worlds/${worldId}/${where}&lang=${encodeURIComponent(language)}`);
      if (open !== current || panel.hidden) return;
      const list = panel.querySelector('.continent-panel-body');
      const rows = ok ? body.plates || [] : [];
      if (!rows.length) {
        list.innerHTML = `<p class="continent-export-intro">${escapeHtml(t(body.error || (body.updating
          ? 'The region is being brought up to date; its plates follow.' : 'This map has no atlas plates yet.')))}</p>`;
        return;
      }
      const said = plate => globalThis.AtlasInterfaceLanguage?.say(plate.i18n?.subtitle, plate.subtitle || '') ?? (plate.subtitle || '');
      const address = plate => (plate.url ? plate.url
        : `/api/worlds/${worldId}/continent-atlas/plate?number=${current.number}&id=${encodeURIComponent(plate.id)}`
          + `&rev=${encodeURIComponent(plate.revision)}${language !== 'en' ? `&lang=${encodeURIComponent(language)}` : ''}`);
      list.innerHTML = `<p class="continent-export-intro">${escapeHtml(t('Each plate is drawn when first shown, then kept. Choose one to save it.'))}</p>
        <ul class="continent-plate-list">${rows.map(plate => `
          <li><a class="continent-plate" href="${escapeHtml(address(plate))}" download="${escapeHtml(`${plate.title}.png`)}"
                 data-continent-plate="${escapeHtml(plate.id)}">
            <img src="${escapeHtml(plate.thumb_url || `${address(plate)}&thumb=1`)}" alt="" loading="lazy">
            <span class="continent-plate-title">${escapeHtml(plate.title)}</span>
            <span class="continent-plate-subtitle">${escapeHtml(said(plate))}</span>
          </a></li>`).join('')}</ul>`;
    }

    function closePlates() {
      const panel = el('continent-plates');
      if (!panel) return;
      panel.hidden = true;
      panel.innerHTML = '';
    }

    /* A region's or a continent's ground as a 16-bit greyscale PNG on its
       own plane, for terrain tools (GET …/region-heightmap,
       …/continent-heightmap); its scale is in its text. */
    function downloadHeightmap() {
      closeExportMenu();
      if (!open) return;
      const fallback = open.region ? 'region' : `continent-${open.number}`;
      const name = String(open.info.name || fallback).toLowerCase()
        .normalize('NFKD').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || fallback;
      const world = encodeURIComponent(open.worldId);
      const link = doc.createElement('a');
      link.href = open.region
        ? `/api/worlds/${world}/region-heightmap?region=${encodeURIComponent(open.region)
        }&level=${encodeURIComponent(open.level || 'standard')}`
        : `/api/worlds/${world}/continent-heightmap?number=${encodeURIComponent(open.number)}`;
      link.download = `${name}_heightmap_16bit.png`;
      doc.body.appendChild(link);
      link.click();
      link.remove();
    }

    /* The region's or continent's ground for a game engine: a RAW
       heightmap at an engine's size, splatmaps, rivers and settlements
       (web/engine-pack.js, world/engine_pack.py). */
    function openEnginePack() {
      closeExportMenu();
      if (!open) return;
      win.AtlasEnginePack?.open({
        document: doc, worldId: open.worldId, name: open.info.name || '',
        menuButton: el('btn-export-dropdown'), disc: Boolean(open.info?.disc),
        twoFaces: open.info?.disc?.faces === 'two',
        ...(open.region ? {scope: 'region', region: open.region, level: open.level || 'standard'}
          : {scope: 'continent', number: open.number}),
      });
    }

    /* The region's or continent's ground cut into numbered tiles that lock
       together, to 3D-print (web/print-tiles.js, world/print_tiles.py). */
    function openPrintTiles() {
      closeExportMenu();
      if (!open) return;
      win.AtlasPrintTiles?.open({
        document: doc, worldId: open.worldId, name: open.info.name || '',
        menuButton: el('btn-export-dropdown'), disc: Boolean(open.info?.disc),
        ...(open.region ? {scope: 'region', region: open.region, level: open.level || 'standard'}
          : {scope: 'continent', number: open.number}),
      });
    }

    /* The open map as ground to fly over (web/flythrough.js): its heights
       (…/continent-terrain3d, …/region-terrain3d), its tiles stitched into
       the picture it wears, in any of its views, its names as pins and
       their cards. */
    async function openExplore3d() {
      closeExportMenu();
      if (!open) return null;
      // three.js comes with the planet (index.html); a map opened before the
      // planet was drawn waits for it here.
      if (!win.THREE && typeof workspaceAssets === 'object') await workspaceAssets.ensure('planet');
      if (!open || !win.AtlasFlythrough) return null;
      const current = open;
      const info = current.info;
      const seasonal = new Set((info.views || []).filter(row => row.seasonal).map(row => row.id));
      const tile = (view, season, level, x, y) => {
        const base = subjectRoute(current, 'tile')
          + `&${current.region ? 'z' : 'level'}=${level}&x=${x}&y=${y}&rev=${info.revision}${detailQuery()}`;
        // The view on screen keeps its key's choices; another its defaults.
        if (view === current.view && (!seasonal.has(view) || season === current.season)) {
          return `${base}&view=${encodeURIComponent(view)}${current.season ? `&season=${current.season}` : ''}${choicesQuery()}${appearanceQuery()}${canopyQuery(view)}`;
        }
        return `${base}&view=${encodeURIComponent(view)}${seasonal.has(view) ? `&season=${encodeURIComponent(season)}` : ''}${appearanceQuery()}${canopyQuery(view)}`;
      };
      const pyramid = { tile_size: info.tile_size, base_pixels_per_cell: info.base_pixels_per_cell,
        max_level: info.max_level, width: info.frame.width, height: info.frame.height };
      return win.AtlasFlythrough.open({
        kind: current.region ? 'region' : 'continent',
        title: info.name || (current.region ? t('Region') : t('Continent')),
        worldId: current.worldId,
        season: current.season || 'midsummer',
        view: current.view,
        // Over the middle of the map as it is framed; on leaving, the map
        // is centred where the camera was (the grid spans the map's frame).
        start: { fx: current.camera.cx / info.frame.width, fy: current.camera.cy / info.frame.height },
        onClose: where => {
          if (open === current && where) flyTo(where.fx, where.fy, current.camera.scale, 0);
        },
        views: (info.views || []).map(row => ({ value: row.id, label: row.title, seasonal: Boolean(row.seasonal) })),
        async loadGround({ nodes, signal }) {
          const response = await win.fetch(`${subjectRoute(current, 'terrain3d')}&nodes=${nodes}`, { signal });
          if (!response.ok) {
            const body = await response.json().catch(() => ({}));
            throw new Error(body.error || t('The ground could not be loaded.'));
          }
          return response.arrayBuffer();
        },
        loadPicture: ({ view, season, maxSide, signal, onProgress }) => win.AtlasFlythrough.stitchTiles({
          pyramid, maxSide, signal, onProgress, tileUrl: (level, x, y) => tile(view, season, level, x, y) }),
        async pins() {
          const { ok, body } = await getJson(readUrl('features', {}));
          if (!ok) return [];
          const row = (item, kind) => ({ id: item.id, name: item.name, kind, rank: item.rank ?? 9,
            fx: item.at?.[0], fy: item.at?.[1] });
          const places = (body.places || []).map(item => row(item, item.class));
          const features = (body.features || []).filter(item => item.name && item.at
            && !['continent', 'realm', 'division', 'author_region'].includes(item.kind)).map(item => row(item, item.kind));
          const order = { capital: 0, city: 1, town: 3, village: 5, hamlet: 6 };
          return [...places, ...features].filter(item => Number.isFinite(item.fx) && Number.isFinite(item.fy))
            .sort((a, b) => (order[a.kind] ?? 2 + a.rank) - (order[b.kind] ?? 2 + b.rank));
        },
        async card(id) {
          const { ok, body } = await getJson(readUrl('feature', { id }));
          if (!ok) return null;
          return gazetteer().cardHtml(body, { worldId: current.worldId,
            region: current.region ? `${current.region}:${current.level || 'standard'}` : null });
        },
      });
    }

    function onStageClick(event) {
      const target = event.target;
      const exportItem = target.closest?.('[data-continent-export]');
      if (exportItem) {
        const kind = exportItem.dataset.continentExport;
        if (kind === 'plates') openPlates();
        else if (kind === 'seasonal-plates' && open) {
          closeExportMenu();
          win.AtlasSeasonalPlatesExport?.open?.({
            worldId: open.worldId,
            face: open.info?.disc?.face || 'front',
            trigger: el('btn-export-dropdown'),
          });
        }
        else if (kind === 'field-plate' && open) {
          closeExportMenu();
          const scope = open.region ? `region:${open.region}:${open.level || 'standard'}` : `continent:${open.number}`;
          win.AtlasPropsStudio?.open({document: doc, worldId: open.worldId, kind: 'field_plate', scope});
        }
        else if (kind === 'hex') exportHexMap();
        else if (kind === 'heightmap') downloadHeightmap();
        else if (kind === 'engine-pack') openEnginePack();
        else if (kind === 'print-tiles') openPrintTiles();
        else if (kind === 'world') worldExports(exportItem.dataset.worldFormat);
        else openLargeMap();
        return;
      }
      if (target.closest?.('[data-continent-plates-close]')) { closePlates(); return; }
      if (!target.closest?.('#continent-export-items')) closeExportMenu();
      const closer = target.closest?.('[data-continent-close]');
      if (closer) {
        if (closer.dataset.continentClose === 'focus') leaveFocus(); else closeCard();
        return;
      }
      const focus = target.closest?.('[data-continent-focus]');
      if (focus) { enterFocus(focus.dataset.continentFocus); return; }
      const mapType = target.closest?.('[data-continent-map-type]');
      if (mapType) {
        const view = continentViewFor(mapType.dataset.continentMapType, open?.info);
        if (view) setView(view.view, view.season);
        return;
      }
      const thing = target.closest?.('[data-continent-feature]');
      if (thing) {
        // A name chosen puts the search away under Find places, as the
        // place finder closes once a place is chosen.
        if (thing.closest('#continent-find-results')) closeFind(true);
        goTo(thing);
      }
    }

    // -- the layer browser -------------------------------------------------

    function markLibrary() {
      const library = el('generated-map-library');
      if (!library || !open) return;
      for (const control of library.querySelectorAll('[data-layer]')) {
        // The vector sheet is the large-map export as SVG or PDF here.
        const exported = control.dataset.layer === VECTOR_SHEET;
        const target = exported ? null : continentViewFor(control.dataset.layer, open.info);
        // A seasonal catalogue view is current while a season is shown, a
        // globe while the map is shown as one.
        const active = Boolean(target && target.view === open.view
          && Boolean(target.season) === Boolean(open.season)
          && (target.projection || 'laea') === open.projection);
        control.classList.toggle('continent-unavailable', !target && !exported);
        if (exported) continue;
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
      if (control.dataset.layer === VECTOR_SHEET) {
        openLargeMap();
        return;
      }
      const target = continentViewFor(control.dataset.layer, open.info);
      if (!target) {
        note(t(UNAVAILABLE));
        return;
      }
      setView(target.view, target.season, target.projection || 'laea');
    }

    // -- input -------------------------------------------------------------

    /* The pointer's place in the readout under the map key, as the World
       map says it: degrees, or on a disc its distance from the hub and its
       bearing, as the cell card says. A continent, region or disc map left
       "Hover for coordinates" standing however the pointer moved. A map
       shown in another projection is a sheet read only by a click. */
    function visibleRegionRoad(road) {
      const style = ROAD_STYLES[road.rank] || ROAD_STYLES.track;
      const [left, top, right, bottom] = road.bounds;
      const camera = open.camera;
      return camera.scale / camera.fit >= style.zoom
        && Math.hypot(right - left, bottom - top) * camera.scale >= REGION_ROAD_MIN_PX;
    }

    function roadAt(x, y) {
      if (!open?.lines || open.projection !== 'laea' || !open.overlays.roads) return null;
      const { width, height } = size();
      const { cx, cy, scale } = open.camera;
      const fx = cx + (x - width / 2) / scale, fy = cy + (y - height / 2) / scale;
      const reading = win.AtlasMapMarkReading;
      return reading.hitLine(open.lines.roads, fx, fy, scale, scale, visibleRegionRoad)
        || reading.hitLine(open.lines.routes, fx, fy, scale, scale);
    }

    function sheetPlaceMark(x, y) {
      const box = open.sheetBox;
      if (!open.overlays.labels || !box || !sheet().ready) return null;
      const places = sheetGeometry()?.places;
      if (!places?.length) return null;
      return win.AtlasMapMarkReading.hitPlace(places, (x - box.x) / box.width,
        (y - box.y) / box.height, box.width, box.height);
    }

    /* A place on a flat world's, a ring's or a torus's sheet in km from
       its middle, as the World map's own readout says it
       (map-geometry.js sheetPointText); null on a globe or a disc, whose
       places are in degrees. */
    function sheetWhere(place) {
      if (!open?.info?.frame?.sheet || !place) return null;
      const geometry = win.AtlasMapGeometry;
      const sheet = geometry?.groundSheet?.();
      return sheet ? geometry.sheetPointText?.(place, sheet) || null : null;
    }

    function showHoverPlace(event) {
      const readout = el('map-mouse-coords');
      if (!readout || !open?.camera) return;
      if (measurer?.isOn() || appState().regionLensArmed) return;
      const rect = canvas.getBoundingClientRect();
      const x = event.clientX - rect.left, y = event.clientY - rect.top;
      const projected = open.projection !== 'laea';
      const { width, height } = size();
      const camera = open.camera;
      const frame = open.info.frame;
      const fx = (camera.cx + (x - width / 2) / camera.scale) / frame.width;
      const fy = (camera.cy + (y - height / 2) / camera.scale) / frame.height;
      const inside = fx >= 0 && fx <= 1 && fy >= 0 && fy <= 1;
      const place = projected ? sheetPlaceAt(x, y) : inside ? laea()?.fromFraction(frame, fx, fy) : null;
      let text = t('Move onto the map');
      const disc = open.info.disc;
      if (disc?.globe_radius_km && place && Number.isFinite(place.lat)) {
        text = discPlane.inside(disc, place.lat, place.lon) ? discPlane.where(disc, place.lat, place.lon)
          : t('The Edge');
      } else if (place && Number.isFinite(place.lat) && Number.isFinite(place.lon) && sheetWhere(place)) {
        text = sheetWhere(place);
      } else if (place && Number.isFinite(place.lat) && Number.isFinite(place.lon)) {
        const decimal = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
        const lat = Math.abs(place.lat).toFixed(1);
        const lon = Math.abs(place.lon).toFixed(1);
        text = `${decimal(lat)}°${place.lat >= 0 ? 'N' : 'S'} ${decimal(lon)}°${place.lon >= 0 ? 'E' : 'W'}`;
      }
      if (place && !appState().mapPickHandler && !appState().climateExplainArmed) {
        const placeLabel = !projected && open.overlays.labels && open.overlays.places ? layer().hit(x, y) : null;
        const mark = projected ? sheetPlaceMark(x, y)
          : placeLabel?.place ? { name: placeLabel.text, kind: placeLabel.class } : roadAt(x, y);
        const description = win.AtlasMapMarkReading?.text(mark);
        if (description) text = description;
      }
      if (readout.textContent !== text) readout.textContent = text;
      scheduleHeight(fx, fy, Boolean(inside && !projected && place), text);
    }

    /* A click selects a place: a ring that follows the map, and the
       readout's line saying how to open it. A double-click, or Enter on the
       map, opens it (owner, 19 Dec, as on the World map). */
    function screenAt(lat, lon) {
      if (!open?.camera || !canvas) return null;
      const at = open.projection === 'laea' ? screenView().project(lon, lat) : sheetScreen(lat, lon);
      if (!at) return null;
      const rect = canvas.getBoundingClientRect();
      return { x: rect.left + at[0], y: rect.top + at[1] };
    }
    let selected = null, selectionHint = {};
    function placeSelection() {
      const ring = el('continent-selection');
      if (!ring) return;
      const at = selected && open && screenAt(selected.lat, selected.lon);
      const rect = canvas?.getBoundingClientRect();
      ring.hidden = !at || !rect;
      if (ring.hidden) return;
      ring.style.left = `${Math.round(at.x - rect.left)}px`;
      ring.style.top = `${Math.round(at.y - rect.top)}px`;
    }
    function selectAt(clientX, clientY) {
      const place = placeAt(clientX, clientY);
      selected = place && Number.isFinite(place.lat) && Number.isFinite(place.lon)
        ? { lat: place.lat, lon: place.lon } : null;
      placeSelection();
      const readout = el('map-mouse-coords');
      if (selected && readout) {
        // A double-click selects twice: the hint is not added to itself.
        const shown = readout.textContent.trim();
        const name = shown && shown === selectionHint.text ? selectionHint.name : shown;
        readout.textContent = name
          ? t('{name} · Double-click to open', { name })
          : t('Double-click to open');
        selectionHint = { name, text: readout.textContent.trim() };
      }
    }
    /* A click on the map, from the pointer or the keyboard's map cursor
       (map-keyboard.js). Tools > Close-up looks closer here; measuring takes
       the click as a point; with no tool waiting it selects the place, and
       a double-click opens it. Reports whether a tool took it. */
    function pressAt(clientX, clientY) {
      const rect = canvas.getBoundingClientRect();
      const x = clientX - rect.left;
      const y = clientY - rect.top;
      if (closeUpAt(x, y) || measurer?.click(x, y) || placeToolPoint(x, y)) return true;
      if (appState().climateExplainArmed) { readAt(x, y); return true; }
      if (pickToolPoint(x, y)) return true;
      selectAt(clientX, clientY);
      return false;
    }
    /* What a double-click opens at a point of the canvas: a name's or a
       mark's card, else a reading. */
    function openAt(x, y) {
      if (!open) return;
      if (open.projection !== 'laea') {
        const mark = sheetPlaceMark(x, y);
        if (mark) openCard(mark.id);
        else readAt(x, y);
        return;
      }
      const label = open.overlays.labels ? layer().hit(x, y) : null;
      if (label?.place) openCard(label.place);
      else {
        const road = roadAt(x, y);
        if (label && !road) openCard(label.feature || label.id);
        else readAt(x, y, road);
      }
    }

    function wireStage() {
      let drag = null;
      // A press that panned, or a click a tool took, never opens anything
      // as half of a double-click.
      const DOUBLE_CLICK_MS = 700;
      let pressNotOpening = -Infinity;
      canvas.addEventListener('pointerdown', event => {
        if (event.button !== 0 || !open) return;
        // A World tool drawing on the map (the Regions panel) takes the press.
        if (toolPointer('down', event)) {
          event.preventDefault();
          canvas.setPointerCapture?.(event.pointerId);
          return;
        }
        // Sculpting paints or places with a plain drag; Shift-drag pans.
        if (sculptor?.pointerDown(event)) {
          canvas.setPointerCapture?.(event.pointerId);
          return;
        }
        stopFlight();
        drag = { x: event.clientX, y: event.clientY, cx: open.camera.cx, cy: open.camera.cy, moved: false };
        canvas.setPointerCapture?.(event.pointerId);
      });
      canvas.addEventListener('pointermove', event => {
        if (toolPointer('move', event)) return;
        if (sculptor?.pointerMove(event)) return;
        if (!drag) showHoverPlace(event);
        if (!drag || !open) return;
        const dx = event.clientX - drag.x;
        const dy = event.clientY - drag.y;
        if (Math.hypot(dx, dy) > 4) drag.moved = true;
        open.camera.cx = drag.cx - dx / open.camera.scale;
        open.camera.cy = drag.cy - dy / open.camera.scale;
        draw();
      });
      canvas.addEventListener('pointerup', event => {
        if (toolPress) {
          toolPointer('up', event);
          return;
        }
        if (sculptor?.pointerUp(event)) return;
        if (!drag) return;
        const moved = drag.moved;
        drag = null;
        if (moved) {
          pressNotOpening = event.timeStamp ?? Date.now();
          rememberSubmap();
          draw();
          return;
        }
        if (pressAt(event.clientX, event.clientY)) pressNotOpening = event.timeStamp ?? Date.now();
      });
      canvas.addEventListener('dblclick', event => {
        if (!open || toolPress || drag?.moved || sculptor?.active?.()) return;
        if ((event.timeStamp ?? Date.now()) - pressNotOpening < DOUBLE_CLICK_MS) return;
        if (appState().regionLensArmed || appState().mapMeasureEnabled || appState().climateExplainArmed
            || measurer?.isOn?.()) return;
        const rect = canvas.getBoundingClientRect();
        openAt(event.clientX - rect.left, event.clientY - rect.top);
      });
      canvas.addEventListener('pointercancel', event => {
        sculptor?.cancelLasso(event);
        drag = null;
        toolPress = null;
      });
      canvas.addEventListener('pointerleave', () => {
        win.clearTimeout(hoverTimer);
        const readout = el('map-mouse-coords');
        if (readout && open && !appState().regionLensArmed) readout.textContent = t('Hover for coordinates');
      });
      canvas.addEventListener('wheel', event => {
        if (!open) return;
        event.preventDefault();
        const rect = canvas.getBoundingClientRect();
        stopFlight();
        zoomBy(Math.exp(-event.deltaY * 0.0022), event.clientX - rect.left, event.clientY - rect.top);
        rememberSubmap();
      }, { passive: false });
      // The keyboard's pan, zoom and reading: the arrows move the map an
      // eighth of the window (Shift, half), + and − zoom, and Enter reads
      // the ground at the middle of the map.
      const PAN_KEYS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
      canvas.addEventListener('keydown', event => {
        const pan = PAN_KEYS[event.key];
        if (event.ctrlKey || event.metaKey || event.altKey) return;
        if (event.key === '+' || event.key === '=') zoomBy(1.5);
        else if (event.key === '-' || event.key === '_') zoomBy(1 / 1.5);
        else if (pan && open) {
          const { width, height } = size();
          const share = event.shiftKey ? 0.5 : 0.125;
          stopFlight();
          open.camera.cx += pan[0] * width * share / open.camera.scale;
          open.camera.cy += pan[1] * height * share / open.camera.scale;
          draw();
          rememberSubmap();
        } else if (event.key === 'Enter' && open) {
          const at = selected && screenAt(selected.lat, selected.lon);
          const rect = canvas.getBoundingClientRect();
          if (at) openAt(at.x - rect.left, at.y - rect.top);
          else {
            const { width, height } = size();
            if (!closeUpAt(width / 2, height / 2)) readAt(width / 2, height / 2);
          }
        } else if (event.key === 'Escape' && selected) {
          selected = null;
          placeSelection();
        } else return;
        event.preventDefault();
      });
      el('continent-scope-world').addEventListener('click', close);
      el('continent-scope-continent').addEventListener('click', openParent);
      wireSwipe();
      stage.querySelector('#continent-locator').addEventListener('click', onLocatorClick);
      el('continent-finer').addEventListener('click', () => addDetail());
      el('continent-mountains-build').addEventListener('click', () => addDetail('finest', null, false, null, true));
      el('continent-shore-scan').addEventListener('click', () => scanShores());
      el('continent-shore-rebuild').addEventListener('click', () => {
        const ids = shoreRows.filter(row => row.checked).map(row => row.tile_id);
        if (ids.length) addDetail('fine', null, false, ids);
      });
      el('continent-shore-list').addEventListener('change', event => {
        const box = event.target;
        if (!box?.dataset?.shore) return;
        const row = shoreRows.find(item => item.tile_id === box.dataset.shore);
        if (row) row.checked = box.checked;
        syncShoreRebuild();
        draw();
      });
      el('continent-projection-select').addEventListener('change', event => setProjection(event.target.value));
      el('continent-season-select').addEventListener('change', event => {
        if (!open) return;
        open.season = event.target.value || null;
        markLibrary();
        // The season's key: its own range.
        win.renderMapLayerLegend?.(null);
        draw();
      });
      stage.addEventListener('click', onStageClick);
      el('continent-export-items').addEventListener('click', onStageClick);
      el('continent-find-close').addEventListener('click', () => {
        closeFind(true);
        el('btn-place-finder')?.focus?.({ preventScroll: true });
      });
      el('continent-find-world').addEventListener('click', () => {
        closeFind(true);
        win.AtlasMapShell?.instance?.worldClick('btn-place-finder');
      });
      const input = el('continent-find-input');
      input.addEventListener('input', () => {
        win.clearTimeout(findTimer);
        findTimer = win.setTimeout(() => find(input.value), 180);
      });
      input.addEventListener('keydown', event => {
        if (event.key === 'Enter') {
          event.preventDefault();
          win.clearTimeout(findTimer);
          find(input.value);
        } else if (event.key === 'Escape') {
          // Esc clears the search, then puts the search away, before it
          // leaves anything else.
          event.preventDefault();
          event.stopPropagation();
          if (input.value || !el('continent-find-results').hidden) {
            input.value = '';
            closeFind();
          } else {
            closeFind(true);
          }
        }
      });
      el('continent-overlay-layers').addEventListener('change', event => {
        const key = event.target?.dataset?.overlay;
        if (!open || !key) return;
        open.overlays[key] = Boolean(event.target.checked);
        win.renderMapLayerLegend?.(null);
        draw();
      });
      let tintTimer = 0;
      el('continent-overlay-layers').addEventListener('input', event => {
        const tint = event.target?.dataset?.biomeTint;
        if (!tint) return;
        const index = BIOME_TINTS.findIndex(([id]) => id === tint);
        if (index < 0) return;
        const number = Math.round(Number(event.target.value));
        submapLook.tints[index] = number >= 0 && number <= 100 ? number : 100;
        writeLook();
        if (open?.view !== 'biomes') return;
        win.clearTimeout(tintTimer);
        tintTimer = win.setTimeout(() => {
          if (open?.view !== 'biomes') return;
          dropTiles(open);
          draw();
        }, 120);
      });
      el('continent-frame-select').addEventListener('change', event => {
        const value = event.target.value;
        submapLook.theme = value === 'none' || FRAME_THEMES[value] ? value : 'none';
        writeLook();
        draw();
      });
      el('continent-name-place').addEventListener('change', event => {
        submapLook.names = event.target.value === 'border' ? 'border' : 'map';
        writeLook();
        draw();
      });
      el('continent-canopy-show').addEventListener('click', () => {
        if (!open) return;
        if (open.view === CANOPY_VIEW) setView(open.beforeCanopy || 'relief');
        else setView(CANOPY_VIEW);
      });
      let canopyTimer = 0;
      el('continent-canopy-opacity').addEventListener('input', event => {
        submapLook.canopy = canopyOpacity(event.target.value);
        writeLook();
        syncCanopy();
        win.clearTimeout(canopyTimer);
        canopyTimer = win.setTimeout(() => {
          if (open?.view === CANOPY_VIEW || open?.compare?.view === CANOPY_VIEW) draw();
        }, 120);
      });
      // The map swallows pointer events for panning; keep the stage's own.
      // A card's place actions are carried by place-actions.js's listener
      // on the document, so their clicks go on up.
      for (const type of ['pointerdown', 'mousedown', 'wheel', 'dblclick', 'click']) {
        stage.addEventListener(type, event => {
          if (type === 'click' && event.target.closest?.('.place-actions')) return;
          event.stopPropagation();
        });
      }
      if (typeof win.ResizeObserver === 'function') new win.ResizeObserver(() => draw()).observe(stage);
    }

    /* The open map as the shell's engine (map-shell.js): the World map's
       zoom, Map aids, Sculpt terrain, Export, Find places and Render Studio
       act on this map while it is open. */
    function shellEngine() {
      return Object.freeze({
        isOpen: () => Boolean(open),
        zoomIn: () => zoomBy(1.6),
        zoomOut: () => zoomBy(1 / 1.6),
        fit: () => { fit(); draw(); },
        grid: () => grid()?.toggle(),
        measure: () => measuring()?.toggle(),
        // Its own Sculpt, whose strokes reach the world through its tiles,
        // not the World Sculptor, which paints on the world sheet.
        sculpt: () => (win.AtlasContinentSculpt ? sculpt()?.toggle() : null),
        // One Export door: the map's own, whose last item leads to the
        // world's (fresh-eyes walkthrough, Delta V16).
        exports: () => toggleExportMenu(),
        compare: () => setCompare(!open?.compare),
        minimap: () => {
          // A disc has no globe to place itself on.
          if (open.info.disc) return;
          open.minimap = !locatorShown();
          planetKey = '';
          syncPlanet();
        },
        // Rivers belongs to the saved presentation. Let the click reach
        // map-catalog.js, which also redraws this map on map-look-changed.
        find: () => toggleFind(),
        // Render Studio draws this map's own sheet: its ground, names and
        // lines at its own detail, a look for the picture, a live preview.
        render: () => {
          if (exporter?.isOpen() && exporter.studio()) exporter.close();
          else openLargeMap({ studio: true });
        },
        offers: layerId => {
          if (layerId === VECTOR_SHEET) return true;
          const target = continentViewFor(layerId, open?.info);
          // A disc is drawn on its own plane only: no globe views.
          return Boolean(target) && !(open?.info.disc && target.projection && target.projection !== 'laea');
        },
      });
    }

    /* The shell's toggles say this map's state while it is open. */
    function syncShell() {
      const shell = win.AtlasMapShell?.instance;
      if (!shell || !open) return;
      shell.press('btn-map-split', Boolean(open.compare));
      shell.press('btn-map-minimap', locatorShown());
    }

    /* Map modes, as a strategy game's map has them (Crusader Kings' realm,
       faith and culture keys): 1 to 9 open the views a map-maker turns to
       most, where the open map has them, and [ and ] step through the View
       list. Not while typing, in a dialog, or sculpting (its brush has
       [ and ]). Taken before the World map's own keys, which an author may
       have bound to a digit. */
    const MAP_MODES = Object.freeze(['relief', 'natural_colour', 'biomes', 'temperature',
      'precipitation', 'koppen', 'realms', 'rock_types', 'civilization']);

    function listedViews() {
      const groups = open.info.groups || [];
      if (!groups.length) return open.info.views;
      return groups.flatMap(group => open.info.views.filter(view => view.group === group.id));
    }

    function onModeKey(event) {
      if (!open || stage?.hidden || event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.target?.closest?.('input, textarea, select, [contenteditable="true"]')) return;
      if (doc.querySelector('dialog[open]') || sculptor?.active?.()) return;
      const digit = /^Digit([1-9])$/.exec(event.code || '');
      let view = null;
      if (digit && !event.shiftKey) {
        view = MAP_MODES[Number(digit[1]) - 1];
      } else if (event.key === '[' || event.key === ']') {
        const rows = listedViews();
        const at = rows.findIndex(row => row.id === open.view);
        view = rows[(at + (event.key === ']' ? 1 : -1) + rows.length) % rows.length]?.id;
      } else {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      showMapView(view);
    }

    /* A view asked for by its key or from Ask or do anything. A continent's
       or region's map that has no such view gives way to the World map, which
       has them all; a world that is one region has no other map to give. */
    function showMapView(view, title = '') {
      const row = open.info.views.find(item => item.id === view);
      if (row) {
        setView(view, null);
        note(t('Map mode: {view}', { view: t(row.title) }));
        return true;
      }
      if (title && !open.home) {
        close();
        return false;
      }
      note(t('This map has no {view} view', { view: title || t(MAP_MODE_TITLES[view] || view) }));
      return true;
    }

    const MAP_MODE_TITLES = Object.freeze({ realms: 'Realm territories', civilization: 'Settlement',
      rock_types: 'Rock types', koppen: 'Köppen climates', natural_colour: 'Natural colour' });

    function onKey(event) {
      if (!open || event.key !== 'Escape' || event.defaultPrevented) return;
      // Settings is a lazy aside with role=dialog. Its Escape listener
      // may have been registered after this one.
      if (el('app-settings')?.hidden === false) return;
      // The World map's Export menu, opened over this map for the world's
      // exports, closes on its own Esc.
      if (doc.querySelector('dialog[open], .map-dock-menu[open], #export-dropdown-menu.continent-world-exports:not(.hidden)')) return;
      event.preventDefault();
      // Esc steps back one thing at a time: a line being drawn or the
      // Sculpt panel, the export menu and panels, the focus, the card, the
      // World map's own panels, the continent.
      if (el('continent-export-items')?.hidden === false) {
        closeExportMenu();
        el('btn-export-dropdown')?.focus({preventScroll:true});
        return;
      }
      if (sculptor?.key(event)) return;
      if (gridLayer?.closeLines()) return;
      if (appState().atlasRectangleArmed) bridge().cancelAtlasPlateRectangle?.();
      else if (appState().climateExplainArmed) win.setClimateExplainArmed?.(false);
      else if (appState().regionLensArmed) win.setRegionLensArmed?.(false);
      else if (measurer?.isOn()) measurer.setOn(false);
      else if (sculptor?.active()) sculptor.hide();
      else if (!el('continent-find')?.hidden) closeFind(true);
      else if (open.compare) setCompare(false);
      else if (exporter?.isOpen()) exporter.close();
      else if (!el('continent-plates')?.hidden) closePlates();
      else if (open.focus) leaveFocus();
      else if (!el('continent-dossier')?.hidden) closeCard();
      // Map layers, Saved views or another of the World map's panels, open
      // over this map: it goes before the map under it does.
      else if (win.AtlasWorldWorkspaceController?.closeOpenPanel?.()) return;
      // A disc world's disc is the world: Esc does not leave it for its globe.
      else if (!(open.home && open.info.disc)) close();
    }

    // -- a region world's home ---------------------------------------------

    function showHomeChip() {
      const viewport = el('map-viewport');
      if (!homeRegion || !viewport || appState().activeWorldId !== homeRegion.worldId) return;
      if (!homeChip) {
        homeChip = doc.createElement('button');
        homeChip.type = 'button';
        homeChip.id = 'region-home-chip';
        homeChip.className = 'btn btn-primary btn-sm region-home-chip';
        homeChip.dataset.i18nAttrs = 'data-tip';
        homeChip.dataset.tip = 'Return to the home region of this world.';
        homeChip.addEventListener('click', event => {
          event.stopPropagation();
          if (homeRegion && appState().activeWorldId === homeRegion.worldId) {
            openRegion(homeRegion.region, homeRegion.level, { home: true });
          } else homeChip.hidden = true;
        });
        for (const type of ['pointerdown', 'mousedown', 'wheel', 'dblclick']) {
          homeChip.addEventListener(type, event => event.stopPropagation());
        }
      }
      if (homeChip.parentElement !== viewport) viewport.appendChild(homeChip);
      homeChip.textContent = t('Back to {name}', { name: homeRegion.name || t('the region') });
      homeChip.hidden = false;
    }

    function matchesHome(subject, home) {
      return Boolean(subject?.home && home && subject.worldId === home.worldId
        && subject.region === home.region && subject.level === home.level);
    }

    /* The home reopen runs alongside the world catalogue load. A caller
       waiting on the sculpt can follow this same open through the region job. */
    function openHome(world, options = {}) {
      if (pendingJumpWorld) {
        const jumping = pendingJumpWorld === world?.id;
        pendingJumpWorld = '';
        if (jumping) return Promise.resolve(false);
      }
      const record = world?.region_world;
      if (!record?.region || (!record.built && record.status !== 'rebuild_needed')) {
        openingHome = null;
        homeRegion = null;
        if (homeChip) homeChip.hidden = true;
        return Promise.resolve(false);
      }
      const subject = { worldId: world.id, region: record.region, level: record.level || 'standard', home: true };
      if (matchesHome(subject, openingHome)) return openingHome.promise;
      const opening = { ...subject, promise: null };
      openingHome = opening;
      const request = openRequest;
      const stillHere = () => openingHome === opening && appState().activeWorldId === world.id
        && request === openRequest;
      opening.promise = Promise.resolve().then(() => {
        if (!stillHere()) return false;
        return record.status === 'rebuild_needed' ? rebuildHome(world, stillHere) : showHome(world, options);
      }).finally(() => {
        if (openingHome === opening) openingHome = null;
      });
      return opening.promise;
    }

    function showHome(world, options = {}) {
      const record = world.region_world;
      homeRegion = { worldId: world.id, region: record.region, level: record.level, name: world.name };
      if (open) close();
      return openRegion(record.region, record.level, { ...options, home: true });
    }

    /* Build the saved home extent again when its tiles do not match the
       world. On completion, open the actual new region once. */
    async function rebuildHome(world, stillHere) {
      const record = world.region_world;
      homeRegion = null;
      if (homeChip) homeChip.hidden = true;
      const title = t('Rebuilding the region map of {name}', { name: world.name || t('this world') });
      const url = `/api/worlds/${encodeURIComponent(world.id)}/region-maps/${encodeURIComponent(record.region)}/generate`;
      const send = asked => getJson(asked.estimate_only ? `${url}?estimate=1` : url, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(asked) });
      const payload = { level: record.level };
      const costs = win.AtlasJobCosts;
      const { ok, body } = await (costs ? costs.start(send, payload, said => {
        if (stillHere() && said) bridge().notify?.('loading', title, said);
      }) : send(payload)).catch(() => ({ ok: false, body: {} }));
      const reopen = async () => {
        if (!stillHere()) return false;
        await bridge().reloadWorld?.(world.id);
        const now = appState().activeWorldData;
        return stillHere() && now?.id === world.id && now.region_world?.built ? showHome(now) : false;
      };
      if (!ok) {
        bridge().notify?.('failed', t('The region map could not be rebuilt'),
          costs?.text(body.cost, 'error') || body.error || t('The region map could not start.'), t('Open the world again to try once more.'));
        return false;
      }
      if (body.status === 'ready') return reopen();
      bridge().notify?.('loading', title, t('Its region is built again from the world as it is now; follow it in the build dock.'));
      return new Promise(resolve => {
        if (!bridge().pollGenerationLogs) { resolve(false); return; }
        bridge().pollGenerationLogs(world.id, {
          kind: 'region_map', onComplete: () => { reopen().then(resolve, () => resolve(false)); },
          onFailure: () => resolve(false), onCancel: () => resolve(false),
        });
      });
    }

    function init() {
      if (initialized) return;
      const host = panel();
      const toggle = button();
      if (!host || !toggle) return;
      initialized = true;
      win.addEventListener?.('atlas:preferences-changed', () => {
        const mode = win.AtlasMapGpu?.preference();
        if (!mode || mode === gpuMode) return;
        gpuMode = mode;
        reliefRenderer?.dispose();
        reliefRenderer = null;
        // Retain the previous complete ground and its coast vectors until
        // the new pictures are ready, just like an appearance change.
        if (open?.view === 'relief') draw();
      });
      toggle.addEventListener('click', togglePanel);
      el('btn-close-continents')?.addEventListener('click', hidePanel);
      host.addEventListener('click', onPanelClick);
      host.addEventListener('change', onPanelChange);
      ['pointerdown', 'mousedown', 'wheel', 'dblclick'].forEach(type => {
        host.addEventListener(type, event => event.stopPropagation());
      });
      win.AtlasMapShell?.instance?.attach(shellEngine());
      // A new map look (Classic, Parchment…) redraws the open sheet and its key.
      doc.addEventListener('cartovox:map-look-changed', event => {
        if (!open || event.detail?.worldId !== open.worldId) return;
        open.keys.clear();
        open.classes.clear();
        win.renderMapLayerLegend?.(null);
        draw();
      });
      // A click anywhere but the map's own Export menu puts it away (the
      // stage's own clicks are onStageClick's).
      doc.addEventListener('cartovox:colour-ramps-changed', event => {
        if (open && event.detail?.worldId === open.worldId) {
          open.keys.clear();
          reload({ standing: true });
        }
      });
      doc.addEventListener('click', event => {
        if (!event.target.closest?.('#continent-export-items')) closeExportMenu();
      });
      doc.addEventListener('click', onLibraryClick, true);
      doc.addEventListener('keydown', onKey);
      doc.addEventListener('keydown', onModeKey, true);
      // The World map zoomed past its deepest over a built continent.
      doc.addEventListener('wheel', onWorldWheel, { passive: true });
      doc.addEventListener('cartovox:map-moved', onWorldMoved);
      /* Find places opens under the top rail (placeFind) before the panel
         dock takes it, on the next frame. The dock places it by its own
         inset, which the search's first top and left would outweigh: on a
         globe the map then shrinks and placeShell clears them, but beside a
         flat world's card, already in the right dock, nothing resizes and
         the search stayed over the app's header. */
      doc.addEventListener('atlas:map-panels-placed', () => {
        if (stage && !stage.hidden) placeFind();
      });
      win.addEventListener('atlas:interface-language-changed', syncMapToolAvailability);
      win.addEventListener('cartovox:world-opened', event => {
        if (homeChip && homeRegion?.worldId !== event.detail?.id) homeChip.hidden = true;
        const worldId = event.detail?.id;
        if (!worldId) return;
        heldSubmapWorld = '';
        const pending = takePendingSubmap(worldId);
        if (open && open.worldId !== worldId) close();
        if (pending) {
          restoreMap(pending);
          return;
        }
        if (open) return;
        // A region world's own map opens itself. Restoring the last view
        // here would race that open.
        if (appState().activeWorldData?.region_world) return;
        if (!readLastSubmap(worldId)) return;
        // Opening a closer map switches to the World workspace. The app's
        // quiet reopen at start fires this behind the Library, which must
        // stay the first screen: the map waits until the world is shown.
        if (!el('tab-studio')?.classList.contains('active')) {
          holdLastSubmap(worldId);
          return;
        }
        restoreMap(readLastSubmap(worldId));
      });
      // A city saved in the city builder: its town is drawn and named as it
      // stands now, with no rebuild of the map.
      doc.addEventListener('cartovox:city-saved', event => {
        if (!open || (event.detail?.worldId && event.detail.worldId !== open.worldId)) return;
        layer().reset(open.worldId, open.region ? { region: open.region, level: open.level } : open.number);
        loadOverlays(open);
      });
      doc.addEventListener('click', event => {
        if (!open || !event.target.closest?.('#btn-fold-planet, #btn-toggle-planet, #world-planet .panel-close, [aria-controls~="world-planet"]')) return;
        win.setTimeout(() => {
          planetKey = '';
          syncPlanet();
        }, 60);
      });
      /* The dock's Open the map after a continent or region build opens
         that map, not the world map it was built from: the click is taken
         before the dock's own handler, which would reopen the world. */
      doc.addEventListener('click', event => {
        if (!event.target.closest?.('#btn-dock-open')) return;
        const dock = el('generation-dock');
        if (!finished || dock?.dataset.jobKind !== finished.kind
            || finished.worldId !== appState().activeWorldId) return;
        event.stopPropagation();
        event.preventDefault();
        const opener = finished.open;
        finished = null;
        el('btn-dock-dismiss')?.click();
        opener();
      }, true);
      // A continent's dossier, or any other door, opens its map.
      doc.addEventListener('click', event => {
        const door = event.target.closest?.('[data-open-continent-map]');
        if (!door) return;
        const number = Number(door.dataset.openContinentMap);
        if (Number.isFinite(number) && number > 0) openContinent(number);
      });
    }

    return Object.freeze({
      init, load, openContinent, openRegion, openHome, close, setView, showMapView, zoomBy, fit, finishedInDock,
      openHexWidth, setGridMode: mode => grid()?.setMode(mode),
      isOpen: () => Boolean(open),
      /* The open map's flat sheet in km (a flat world's, a ring's, a
         torus's), null on a globe or a disc: what map-geometry.js
         groundSheet measures every km overlay on. */
      sheet: () => open?.info?.frame?.sheet || null,
      current: () => (open ? { number: open.number, region: open.region, level: open.level, home: open.home,
        view: open.view, season: open.season, projection: open.projection, disc: open.info.disc || null } : null),
      setProjection,
      /* Read the open continent's finer tiles again (slope-detail-curve.js, after its job). */
      refreshDetail: () => (open && !open.region ? refreshDetail() : null),
      camera: () => (open ? { ...open.camera, frame: { width: open.info.frame.width, height: open.info.frame.height } } : null),
      /* The locator card as last drawn (locatorGeometry): its CSS size and the world picture's rectangles. */
      locator: () => (locatorBox ? { width: locatorBox.width, height: locatorBox.height, sheet: locatorBox.sheet,
        pictures: locatorBox.pictures.map(rect => ({ ...rect })) } : null),
      /* Where a projection sheet lies on the canvas, in its CSS pixels; null on the map's own frame. */
      sheetBox: () => (open && open.projection !== 'laea' && open.sheetBox ? { ...open.sheetBox } : null),
      labelsDrawn: () => (open ? layer().drawn() : []),
      /* While the map moves: the scales its held names and lines are shown
         at (1 their size at rest); null at rest. */
      heldScales: () => (heldNow ? { ...heldNow } : null),
      openCard, closeCard, find, enterFocus, leaveFocus, flyTo, frameRegionPoint, focusPlace, setToolLayer,
      /* Explore in 3D on the open map (web/flythrough.js). */
      explore3d: openExplore3d,
      /* The globe's degrees under a point of the screen (client pixels), and
         a point of the globe on the screen; the km one screen pixel spans. */
      placeAt,
      screenAt,
      pressKeyboardPlace: pressAt,
      keyboardPlaceOnMap: (lat, lon) => Boolean(open && onMap(lat, lon)
        && (open.projection === 'laea' || sheetScreen(lat, lon))),
      panKeyboardPlace: (lat, lon, onlyOutside = false) => {
        if (!open?.camera || open.projection !== 'laea' || !onMap(lat, lon)) return;
        if (onlyOutside) {
          const point = screenView().project(lon, lat);
          const {width, height} = size();
          if (point && point[0] > 16 && point[0] < width - 16
              && point[1] > 16 && point[1] < height - 16) return;
        }
        const at = laea()?.toFraction(open.info.frame, lat, lon);
        if (at) flyTo(at.fx, at.fy, open.camera.scale, 0);
      },
      readKeyboardCell: async (lat, lon, options) => {
        if (!open || !onMap(lat, lon)) return null;
        const at = laea()?.toFraction(open.info.frame, lat, lon);
        if (!at) return null;
        const {ok, body} = await getJson(`${subjectRoute(open, 'cell')}&fx=${at.fx}&fy=${at.fy}`, options);
        return ok ? body : null;
      },
      kmPerPixel: () => (open?.projection && open.projection !== 'laea' ? sheetKmPerPixel()
        : measureScale()?.kmPerPixel || null),
      /* The open map's own frame, and which map it is for the World tools
         that read it (``continent:3``, ``region:<id>:<level>``). */
      frame: () => (open ? { ...open.info.frame } : null),
      subjectKey: () => (open ? (open.region ? `region:${open.region}:${open.level || 'standard'}`
        : `continent:${open.number}`) : null),
      /* Its names read again: an author's regions changed under them. */
      refreshNames: () => {
        if (!open) return;
        layer().reset(open.worldId, open.region ? { region: open.region, level: open.level } : open.number);
        draw();
      },
      /* The open disc's own record, or null when no disc is open. */
      disc: () => (open?.info.disc || null),
      focused: () => open?.focus?.id || null,
      showPanel, hidePanel, openLargeMap, openPlates, closePlates, reload, refreshDetail,
      /* The Continents panel's Generate, for the Submaps sheet's rows. */
      generateContinent: number => generate(number),
      sculpt: () => sculpt(),
      living: () => livingLayer?.state() || null,
      legendView, refreshChoices, captureMap, capturePicture, projectGlobePicture, restoreMap, viewCentre,
      openCatalogView: id => {
        const target = open && continentViewFor(id, open.info);
        if (!target) return false;
        setView(target.view, target.season, target.projection || 'laea');
        return true;
      },
      /* The open view's title, as the View list shows it. */
      viewTitle: () => (open ? t(open.info.views.find(row => row.id === open.view)?.title || open.view) : ''),
      /* The open map's canvas, for a saved view's preview. */
      canvas: () => (open ? canvas : null),
    });
  }

  const api = { create, cardModel, continentViewFor, sheetProjection, viewOptions, levelFor, tilesFor, frameScale,
    deepestLevel, coarserPart, tileRect, byCentre, lineBox, continentAt, locatorGeometry,
    discPlane, discSheet, discPicture, nextDetailLevel, warpMesh, meshTriangles, meshAffine, meshAt, drawWarped, packStamps, stampRect };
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
