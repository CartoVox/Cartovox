/*
 * CartoVox World map names.
 *
 * The oceans, seas, bays, continents, mountain ranges and their summits,
 * rivers, lakes and deserts of the World map, lettered as vectors over
 * whatever map is shown
 * (GET /api/worlds/<id>/map-names?z=, world/world_labels.py). The server
 * places every name once for every label zoom, clear of the others at each
 * zoom it shows at, with the continent maps' own engine
 * (world/continent_labels.py); this module draws the names of the label
 * zoom the screen is at, through web/continent-labels.js's geometry, so a
 * river's or a range's name follows its line and every name keeps its size
 * on screen.
 *
 * Positions come as fractions of the world and go through the map's own
 * projection and turn (AtlasMapGeometry.latLonToFraction), so the names
 * follow Equal Earth, Mollweide and the rest as the terrain does. A name
 * whose letters would straddle a cut of the projection is left out.
 *
 * Realm and town names belong to the political maps and the Landmarks
 * overlay; a sheet drawn in a cartographer's style carries its own. Neither
 * is lettered again here, until a style's sheet is zoomed into and drawn
 * afresh over the view without its names (web/map-sharpen.js).
 *
 * Loads with the World workspace, not at Library start.
 */
(function attachAtlasMapNames(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapNames = api;
  if (root?.document && typeof module === 'undefined') {
    // The running lettering, for the picture of the map as shown.
    root.AtlasMapNames = Object.freeze({ ...api, instance: api.start(root) });
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function mapNamesModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const SVG = 'http://www.w3.org/2000/svg';
  const STORE_KEY = 'cartovox.mapNames';
  /* Whether each summit's height is written after its name. */
  const HEIGHTS_KEY = 'cartovox.mapNames.heights';
  /* Whether the regions are named: the natural ones and the author's own
     (world/own_regions.py). */
  const REGIONS_KEY = 'cartovox.mapNames.regions';
  const REGION_KINDS = new Set(['region', 'author_region']);
  const LAYOUT_LIMIT = 16e6;
  const SETTLE_MS = 160;
  /* Maps that letter their own names: the political maps (the lore overlay
     names realms and towns there) and the cartographers' sheets. */
  const OWN_LETTERING = new Set(['realms', 'states', 'counties', 'vector_sheet']);
  /* Looks whose ground is dark: the names are set light on a dark halo. */
  const DARK_LOOKS = new Set(['satellite', 'graphical', 'blueprint', 'night']);
  const DARK = Object.freeze({ ink: 'rgb(246, 242, 232)', water: 'rgb(196, 226, 246)', halo: 'rgba(12, 18, 26, 0.82)' });
  /* Names set on the open water (oceans, seas, bays, straits): on a map
     whose deep sea is dark they are lettered pale on a soft dark halo, as a
     chart letters its oceans, not as dark stickers on white. */
  const ON_WATER = new Set(['ocean', 'sea', 'bay', 'sound', 'cove', 'strait']);
  const SEA_SHADED_VIEWS = new Set(['relief', 'natural_colour', 'biomes', 'civilization', 'bathymetry', 'seafloor']);
  /* Cartographers' sheets whose sea is deep navy or black (world/styles.py
     SEA_COLOR_RAMP, the grimdark sea), lettered over once magnified: their
     water names are pale on the dark halo too. Dark ink on a cream halo read
     as hollow outlines over Modern's navy sea. */
  const DARK_SEA_STYLES = new Set(['style_modern', 'style_grimdark']);
  /* Looks whose open sea is pale: their water names stay dark. */
  const PALE_SEA_LOOKS = new Set(['paper', 'parchment', 'fantasy', 'vintage', 'ink_wash', 'minimal',
    'woodcut', 'watercolour', 'portolan', 'admiralty']);
  const OPEN_WATER = Object.freeze({ ink: 'rgb(218, 234, 244)', halo: 'rgba(8, 28, 48, 0.55)' });
  /* Light looks whose paper is not the cream the halo is by default: the
     halo is the look's own paper, and its width (in type sizes) the look's,
     so a name sits on its map rather than on a sticker. Exports letter the
     same way (world/large_maps.py LOOK_LETTERING). */
  const LOOK_HALOS = Object.freeze({
    paper: { halo: 'rgba(239, 226, 194, 0.9)' },
    parchment: { halo: 'rgba(236, 222, 190, 0.9)' },
    vintage: { halo: 'rgba(240, 231, 208, 0.9)' },
    ink_wash: { halo: 'rgba(242, 238, 228, 0.88)', ink: 'rgb(38, 36, 34)', width: 0.2 },
    minimal: { halo: 'rgba(255, 255, 255, 0.82)', width: 0.16 },
    fantasy: { halo: 'rgba(252, 249, 236, 0.9)' },
    woodcut: { halo: 'rgba(241, 230, 204, 0.9)', ink: 'rgb(27, 23, 20)', width: 0.2 },
    watercolour: { halo: 'rgba(251, 247, 238, 0.88)' },
    portolan: { halo: 'rgba(239, 227, 200, 0.9)' },
    admiralty: { halo: 'rgba(246, 241, 227, 0.9)' },
  });
  /* A cartographer's sheet zoomed into and lettered here (map-sharpen.js):
     the ink and the paper its own names are set in (world/styles.py
     ``sh.label``), so the names drawn over its sharpened windows match the
     ones on the sheet, and a summit's name stands clear of Tolkien's
     hatching on the parchment rather than on a white sticker. */
  const STYLE_LETTERING = Object.freeze({
    style_tolkien: { ink: 'rgb(52, 40, 26)', halo: 'rgb(242, 232, 208)', seaInk: 'rgb(96, 82, 60)', seaHalo: 'rgb(232, 222, 198)' },
    style_nautical: { ink: 'rgb(56, 46, 34)', halo: 'rgb(240, 232, 210)', seaInk: 'rgb(48, 78, 92)', seaHalo: 'rgb(226, 236, 234)' },
    style_modern: { ink: 'rgb(250, 250, 250)', halo: 'rgb(30, 40, 52)', seaInk: 'rgb(232, 244, 250)', seaHalo: 'rgb(20, 44, 70)' },
    style_ink: { ink: 'rgb(0, 0, 0)', halo: 'rgb(255, 255, 255)', seaInk: 'rgb(54, 54, 54)', seaHalo: 'rgb(255, 255, 255)' },
    style_grimdark: { ink: 'rgb(222, 220, 216)', halo: 'rgb(10, 12, 16)', seaInk: 'rgb(150, 158, 172)', seaHalo: 'rgb(8, 10, 14)' },
    style_imhof: { ink: 'rgb(62, 54, 48)', halo: 'rgb(236, 236, 232)', seaInk: 'rgb(64, 92, 122)', seaHalo: 'rgb(222, 232, 240)' },
  });
  /* The default light lettering's paper: a warm cream, opaque, so the
     ground under a halo does not show through it as a muddy band. */
  const PAPER_HALO = 'rgb(248, 243, 230)';
  /* Mountain names in a deep sepia: the continent maps' relief brown read
     muddy on the brown of high ground. */
  const RELIEF_INK = 'rgb(66, 42, 22)';
  /* A halo's reach each side of a letter's stroke, in screen pixels; on a
     cartographer's sheet a little more, to part a name from its hatching. */
  const HALO_PX = [1, 1.5];
  const SHEET_HALO_PX = [2, 2.5];
  const SERIF_ITALIC = 'Newsreader, Georgia, serif';
  const ARCHED = new Set(['ocean', 'sea']);

  /* The label zoom a plate this many CSS pixels wide is at: zoom 0 holds
     the world's longer side in one 512-pixel tile (continent_labels). */
  function labelZoom(screenWidth, frame, zooms) {
    const longer = Math.max(frame.width, frame.height);
    const across = screenWidth * longer / Math.max(1, frame.width);
    const zoom = Math.floor(Math.log2(Math.max(1, across) / 512) + 1e-9);
    const [first, last] = zooms || [0, 9];
    return Math.max(first, Math.min(last, Number.isFinite(zoom) ? zoom : 0));
  }

  /* The label zoom whose names a plate this wide asks for: the nearer
     zoom, so a view half way to the next zoom already shows its names.
     They are drawn at their own size; any that would then touch are left
     out on screen (`declutter`), so zooming in reveals names between those
     already shown rather than the same few spread wider. */
  function nameZoom(screenWidth, frame, zooms) {
    const longer = Math.max(frame.width, frame.height);
    const across = screenWidth * longer / Math.max(1, frame.width);
    const zoom = Math.round(Math.log2(Math.max(1, across) / 512));
    const [first, last] = zooms || [0, 9];
    return Math.max(first, Math.min(last, Number.isFinite(zoom) ? zoom : 0));
  }

  /* Screen pixels kept clear round every name on screen. */
  const CLEAR_PX = 2;
  /* Screen pixels a name keeps inside the drawn world's edge, past its
     letters' halo: corners only just on the map left "Aearond Horn" sitting
     on the top edge of Equal Earth, its halo cut by the outline (QA116S). */
  const EDGE_PX = 6;
  /* The workspace's own panels over the map (the task rail, the Planet
     card, the dock and its key): a name under one could not be read, so
     each counts as a name already set (here and in the Landmarks overlay,
     web/world-exploration.js). */
  const CHROME_SELECTOR = '#world-task-rail, #world-planet, #map-dock-readout > *, #map-dock, #map-dock-corner';

  /* Every name kept clear of every other on screen, greatest first, and of
     the map's edge: the server places them apart on the world's grid, but
     the projection draws that grid narrower towards the poles and a deeper
     zoom's names at this zoom's size, so two names placed apart can still
     meet on screen ("Ithiwen Spir" over "SELION" at the top of Equal
     Earth). `entries`: { label, boxes: [[x0, y0, x1, y1]] } in screen
     pixels of the plate; `onMap(x, y)`: whether a point lies on the drawn
     world (inside the plate and the projection's outline); `obstacles`:
     boxes already taken (the Landmarks' town marks). Returns the entries
     kept, in the order given. */
  function declutter(entries, onMap, obstacles = []) {
    const CELL = 64;
    const cells = new Map();
    const keys = box => {
      const out = [];
      for (let x = Math.floor(box[0] / CELL); x <= Math.floor(box[2] / CELL); x += 1) {
        for (let y = Math.floor(box[1] / CELL); y <= Math.floor(box[3] / CELL); y += 1) out.push(`${x},${y}`);
      }
      return out;
    };
    const meets = (a, b) => a[0] - CLEAR_PX < b[2] && a[2] + CLEAR_PX > b[0]
      && a[1] - CLEAR_PX < b[3] && a[3] + CLEAR_PX > b[1];
    const hits = box => keys(box).some(key => (cells.get(key) || []).some(other => meets(box, other)));
    const file = box => keys(box).forEach(key => {
      if (cells.has(key)) cells.get(key).push(box); else cells.set(key, [box]);
    });
    obstacles.forEach(file);
    const kept = new Set();
    const order = [...entries].sort((a, b) => (Number(b.label.priority) - Number(a.label.priority))
      || String(a.label.id).localeCompare(String(b.label.id)));
    const clear = boxes => boxes.length && boxes.every(([x0, y0, x1, y1]) => onMap(x0 - EDGE_PX, y0 - EDGE_PX)
      && onMap(x1 + EDGE_PX, y0 - EDGE_PX) && onMap(x0 - EDGE_PX, y1 + EDGE_PX)
      && onMap(x1 + EDGE_PX, y1 + EDGE_PX)) && !boxes.some(hits);
    for (const entry of order) {
      // Where it was set, or else the first of its `moves` (each { boxes })
      // that is clear: a continent's name steps off the towns it would
      // cross rather than being drawn over them or left out.
      const at = [entry, ...(entry.moves || [])].find(place => clear(place.boxes || []));
      if (!at) continue;
      at.boxes.forEach(file);
      entry.moved = at === entry ? null : at;
      kept.add(entry);
    }
    return entries.filter(entry => kept.has(entry));
  }

  /* The plate can extend far beyond the viewport after a pan. Use screen
     pixels, including the letter halo and the rise of a curved sea name. */
  function insideCloseView(shape, screen, viewport, halo, bow) {
    if (!screen || !viewport) return true;
    const left = viewport.left - screen.left;
    const top = viewport.top - screen.top;
    const right = viewport.right - screen.left;
    const bottom = viewport.bottom - screen.top;
    return shape.boxes.every(box => box[0] - halo >= left && box[1] - halo - bow >= top
      && box[2] + halo <= right && box[3] + halo <= bottom);
  }

  /* A frame fraction (x across from 180° W, y down from the pole) as
     degrees. */
  function fractionToLatLon(fx, fy) {
    return { lat: 90 - fy * 180, lon: fx * 360 - 180 };
  }

  /* True where neighbouring letters of one name lie further apart than any
     setting would put them: the name crosses a cut of the projection or the
     map's seam. `parted(a, b)`, when given, says whether two letters lie
     on faces a butterfly's or the icosahedron's sheet has parted, which a
     narrow gap between lobes can bring close enough to pass the first test. */
  function broken(shape, parted = null) {
    const glyphs = shape.glyphs.filter(glyph => String(glyph.ch).trim());
    for (let i = 1; i < glyphs.length; i += 1) {
      const gap = Math.hypot(glyphs[i].x - glyphs[i - 1].x, glyphs[i].y - glyphs[i - 1].y);
      if (gap > shape.size * 3 + (glyphs[i].advance || 0) * 2) return true;
      if (parted && parted(glyphs[i - 1], glyphs[i])) return true;
    }
    return false;
  }

  /* Whether two letters (screen points) stand on pieces of a butterfly's
     or the icosahedron's sheet that are parted: each read back to the
     ground it shows (`ground(x, y)`, null off the world), then asked of the
     projection. A letter in the gap between two lobes reads as no ground,
     and the name is parted there as surely as across two parted faces.
     Null on every other sheet. */
  function partedOn(lens, ground) {
    const faceted = Boolean(lens?.activeTears && lens.isActive?.())
      && (lens.isAtlasProjection?.(lens.activeId?.())
        || ['cahill', 'waterman', 'icosahedron', 'dymaxion'].includes(lens.base?.(lens.activeId?.())));
    if (!faceted) return null;
    return (a, b) => {
      const from = ground(a.x, a.y);
      const to = ground(b.x, b.y);
      if (!from || !to) return true;
      return Boolean(lens.activeTears(from.lon, from.lat, to.lon, to.lat));
    };
  }

  /* A straight name over a cut of the sheet, stepped onto one piece of it
     nearby: down or up a line, or along by a quarter or a half of its
     width, the first place where it stands whole. Null when none does, or
     when the name belongs to a mark it must stay beside. */
  const CUT_STEPS = [[0, 1], [0, -1], [-0.25, 0], [0.25, 0], [-0.5, 0], [0.5, 0],
    [0, 2], [0, -2], [-0.25, 1], [0.25, 1], [-0.25, -1], [0.25, -1]];
  function shifted(shape, dx, dy) {
    return {
      ...shape,
      glyphs: shape.glyphs.map(glyph => ({ ...glyph, x: glyph.x + dx, y: glyph.y + dy })),
      boxes: (shape.boxes || []).map(([x0, y0, x1, y1]) => [x0 + dx, y0 + dy, x1 + dx, y1 + dy]),
      textBox: shape.textBox && [shape.textBox[0] + dx, shape.textBox[1] + dy,
        shape.textBox[2] + dx, shape.textBox[3] + dy],
      anchor: shape.anchor && [shape.anchor[0] + dx, shape.anchor[1] + dy],
    };
  }

  /* A name's shape stepped by CUT_STEPS: down or up a line, or along by a
     quarter or a half of its width. */
  function steps(shape) {
    const width = shape.glyphs.reduce((sum, glyph) => sum + (glyph.advance || 0), 0);
    const height = shape.size * 1.25;
    return CUT_STEPS.map(([across, down]) => shifted(shape, across * width, down * height));
  }

  function stepClear(shape, parted) {
    if (shape.mark) return null;
    return steps(shape).find(moved => !broken(moved, parted)) || null;
  }

  /* The names that step aside for the towns rather than give way to them:
     the land's and the water's broad names, which no point fixes. */
  const MOVABLE = new Set(['continent', 'realm', 'region', 'ocean', 'sea']);

  /* The line a name is set along, in the layer's units (`k` per screen
     pixel): through its letters' centres, carried on past the first and
     the last by half a letter and more, and rounded at each letter so the
     type turns smoothly. `bow` (px) arches a straight name, highest at its
     middle, as an atlas sets an ocean's name across its water. */
  function coordinatePlaces(scale) {
    return scale < 0.05 ? Math.min(10, Math.ceil(-Math.log10(scale)) + 2) : 2;
  }

  function namePath(shape, k, bow = 0) {
    const places = coordinatePlaces(k);
    const points = shape.glyphs.map(glyph => [glyph.x, glyph.y]);
    // Read upright: a line that runs leftward (or straight up), as one on a
    // butterfly's or the icosahedron's turned lobe can, is set from its
    // other end, its angle brought into (-90°, 90°].
    const head = points[0];
    const tail = points[points.length - 1];
    if (tail[0] < head[0] || (tail[0] === head[0] && tail[1] < head[1])) points.reverse();
    if (points.length === 1) points.push([points[0][0] + 1, points[0][1]]);
    if (bow && points.length > 2) {
      const x0 = points[0][0];
      const span = points[points.length - 1][0] - x0;
      if (span > 0) {
        for (const point of points) {
          const t = (point[0] - x0) / span * 2 - 1;
          point[1] -= bow * (1 - t * t);
        }
      }
    }
    const first = points[0];
    const second = points[1];
    const last = points[points.length - 1];
    const before = points[points.length - 2];
    const reach = shape.size * 2;
    const extend = (a, b) => {
      const length = Math.hypot(a[0] - b[0], a[1] - b[1]) || 1;
      return [a[0] + (a[0] - b[0]) / length * reach, a[1] + (a[1] - b[1]) / length * reach];
    };
    const line = [extend(first, second), ...points, extend(last, before)];
    const at = p => `${(p[0] * k).toFixed(places)} ${(p[1] * k).toFixed(places)}`;
    let d = `M ${at(line[0])} L ${at([(line[0][0] + line[1][0]) / 2, (line[0][1] + line[1][1]) / 2])}`;
    for (let i = 1; i < line.length - 1; i += 1) {
      const mid = [(line[i][0] + line[i + 1][0]) / 2, (line[i][1] + line[i + 1][1]) / 2];
      d += ` Q ${at(line[i])} ${at(mid)}`;
    }
    return `${d} L ${at(line[line.length - 1])}`;
  }

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const storage = context.storage;
    const request = context.fetch;
    const geometry = context.mapGeometry || {};
    const lettering = context.labels || {};
    const currentGeoFrame = context.currentGeoFrame || (() => null);
    const currentMapView = context.currentMapView || (() => null);
    const setTimer = context.setTimeout || ((callback, delay) => setTimeout(callback, delay));
    const clearTimer = context.clearTimeout || (timer => clearTimeout(timer));
    const listeners = [];
    const zoomsHeld = new Map();
    const nameReads = new Map();
    let initialized = false;
    let enabled = true;
    let heights = false;
    let regions = true;
    let worldOf = null;
    let revision = null;
    let ground = '';
    let zooms = null;
    let layer = null;
    let svg = null;
    let timer = null;
    let token = 0;
    let drawn = null;
    // The width on screen of the sheet the names were last set for.
    let drawnWidth = 0;
    let observer = null;
    let unplaced = 0;
    const nativeBacking = doc.defaultView?.CSS?.supports?.('font', '-apple-system-body');
    let backingFrame = null;

    const node = id => doc.getElementById?.(id) || null;

    function listen(target, type, handler, options) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, handler, options);
      listeners.push({ target, type, handler, options });
    }

    function restore() {
      let saved = null;
      try { saved = storage?.getItem?.(STORE_KEY); } catch (_) { saved = null; }
      enabled = saved !== 'off';
      let shown = null;
      try { shown = storage?.getItem?.(HEIGHTS_KEY); } catch (_) { shown = null; }
      heights = shown === 'on';
      let named = null;
      try { named = storage?.getItem?.(REGIONS_KEY); } catch (_) { named = null; }
      regions = named !== 'off';
    }

    /* The unit system summit heights are asked in, or '' for none. */
    function heightUnits() {
      if (!heights) return '';
      return (context.units?.current?.() || 'metric') === 'imperial' ? 'imperial' : 'metric';
    }

    function updateControl() {
      const input = node('map-names-toggle');
      if (input) {
        input.checked = enabled;
        input.disabled = !state.activeWorldId;
      }
      const heightInput = node('map-names-heights');
      if (heightInput) {
        heightInput.checked = heights;
        heightInput.disabled = !state.activeWorldId || !enabled;
      }
      const regionInput = node('map-names-regions');
      if (regionInput) {
        regionInput.checked = regions;
        regionInput.disabled = !state.activeWorldId || !enabled;
      }
    }

    function canShow() {
      const view = currentMapView();
      return Boolean(enabled && state.activeWorldId && view && view.layout === 'world-map'
        && !view.key_mode && view.inspectable !== false
        && (!String(view.id || '').startsWith('style_') || styleSharpened())
        && !OWN_LETTERING.has(view.id)
        && state.mapLettering?.text !== false);
    }

    /* A sheet drawn in a cartographer's style carries its own names; zoomed
       in, its sharpened windows (web/map-sharpen.js) are drawn without them,
       and the names are lettered here instead. */
    function styleSharpened() {
      const sharpened = doc.defaultView?.AtlasMapSharpen?.instance?.status?.();
      return Boolean(sharpened && ['sharp', 'loading'].includes(sharpened.state)
        && sharpened.source === 'style');
    }

    function hide() {
      token += 1;
      layer?.classList.add('hidden');
    }

    function ensureLayer() {
      if (layer?.isConnected) return;
      const container = node('map-container');
      if (!container) return;
      layer = doc.createElement('div');
      layer.className = 'map-name-layer hidden';
      layer.id = 'map-name-layer';
      layer.setAttribute('aria-hidden', 'true');
      svg = doc.createElementNS(SVG, 'svg');
      svg.setAttribute('preserveAspectRatio', 'none');
      layer.appendChild(svg);
      container.appendChild(layer);
    }

    /* Lays the layer over the plate at the size it is seen (as the map
       symbols are), so the letters are drawn at screen resolution. */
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
        transform: `scale(${1 / scale}) var(--map-raster-depth, scale(1))`, transformOrigin: '0 0' });
      svg.setAttribute('viewBox', `0 0 ${plate.width.toFixed(3)} ${plate.height.toFixed(3)}`);
      holdSize(plate.width * zoom);
      return plate;
    }

    /* The names keep their size on screen while the map zooms: each is
       scaled about its own middle by the zoom since it was drawn, so it
       stays on its place and neither swells nor shrinks until the map
       rests and they are set again for the new zoom. */
    function holdSize(screenWidth) {
      if (!drawnWidth || !(screenWidth > 0) || !svg) return;
      const ratio = drawnWidth / screenWidth;
      const held = Math.abs(ratio - 1) < 1e-3 ? '' : ratio.toPrecision(7);
      if (svg.dataset.held === held) return;
      svg.dataset.held = held;
      for (const group of svg.querySelectorAll('g.map-name')) {
        if (!held) { group.removeAttribute('transform'); continue; }
        const x = group.dataset.cx, y = group.dataset.cy;
        group.setAttribute('transform', `translate(${x} ${y}) scale(${held}) translate(${-x} ${-y})`);
      }
    }

    async function names(zoom) {
      const worldId = state.activeWorldId;
      const units = heightUnits();
      const key = `${worldId}|${zoom}|${units}`;
      if (zoomsHeld.has(key)) return zoomsHeld.get(key);
      if (nameReads.has(key)) return nameReads.get(key);
      const read = (async () => {
        const response = await request(
          `/api/worlds/${encodeURIComponent(worldId)}/map-names?z=${zoom}${units ? `&heights=${units}` : ''}`);
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || t('Could not read the map names'));
        // A world switch or a name edit can invalidate this read in flight.
        if (nameReads.get(key) === read && state.activeWorldId === worldId) {
          if (revision && body.revision !== revision) zoomsHeld.clear();
          revision = body.revision;
          zooms = body.zooms;
          zoomsHeld.set(key, body);
        }
        return body;
      })();
      nameReads.set(key, read);
      try { return await read; }
      finally { if (nameReads.get(key) === read) nameReads.delete(key); }
    }

    function look() {
      const style = node('map-style-select')?.value || '';
      return DARK_LOOKS.has(style) || currentMapView()?.id === 'natural_colour';
    }

    /* Whether the open sea under the water names is drawn dark. */
    function darkSea() {
      const style = node('map-style-select')?.value || '';
      const id = currentMapView()?.id;
      return DARK_SEA_STYLES.has(id) || (SEA_SHADED_VIEWS.has(id) && !PALE_SEA_LOOKS.has(style));
    }

    /* The workspace's panels over the map and the Landmarks overlay's town
       marks on screen, as boxes in the plate's screen pixels: the names
       keep clear of them. */
    function townMarks(screen) {
      if (!screen) return [];
      const out = [];
      const take = element => {
        const rect = element.getBoundingClientRect?.();
        if (!rect?.width || !element.offsetParent) return;
        out.push([rect.left - screen.left, rect.top - screen.top, rect.right - screen.left, rect.bottom - screen.top]);
      };
      // The towns' names and their marks' dots: a name across a dot read
      // as a broken word (web/map-sharpen.js clearOfMarks).
      doc.querySelectorAll?.('[data-settlement-places] text, [data-settlement-places] [data-mark-box]')?.forEach(element => {
        const rect = element.getBoundingClientRect();
        if (rect.width) out.push([rect.left - screen.left, rect.top - screen.top, rect.right - screen.left, rect.bottom - screen.top]);
      });
      doc.querySelectorAll?.(CHROME_SELECTOR)?.forEach(take);
      const overlay = node('lore-map-overlay');
      if (!overlay || overlay.classList?.contains('hidden')) return out;
      overlay.querySelectorAll?.('.lore-marker:not(.lore-label):not(.is-crowded-mark) .lore-marker-ring')
        ?.forEach(ring => {
          const rect = ring.getBoundingClientRect?.();
          if (!rect?.width) return;
          out.push([rect.left - screen.left, rect.top - screen.top, rect.right - screen.left, rect.bottom - screen.top]);
        });
      return out;
    }

    /* Whether the Landmarks overlay draws the towns: the World map's own
       settlement names then stand aside, so no town is named twice. */
    function landmarksDrawTowns() {
      if (doc.querySelector?.('[data-settlement-places] [data-place]')) return true;
      const overlay = node('lore-map-overlay');
      return Boolean(overlay && !overlay.classList?.contains('hidden')
        && overlay.querySelector?.('.lore-marker[data-lore-category="capitals"], .lore-marker[data-lore-category="settlements"]'));
    }

    /* The face a name is lettered in. An ocean is lettered as the continent
       maps letter a sea; water is lettered in an italic face, its capitals
       included: a display face's capitals do not slope. */
    function faceOf(label, choice, styles) {
      const base = lettering.letteringFor?.(label.kind === 'ocean' ? { ...label, kind: 'sea' } : label, {}) || {};
      const face = choice ? styles.lettering(base, choice) : base;
      const family = face.italic && (!choice || choice.font === 'look') ? SERIF_ITALIC : face.family;
      return { ...face, family: family || 'Georgia, serif', weight: face.weight || 500 };
    }

    /* The width a name runs to in its own face, in ems, at the size it is
       read at (`size`, px): a face with optical sizes is wider when small. */
    let pen;
    const emWidths = new Map();
    function emWidth(text, face, size) {
      if (pen === undefined) pen = doc.createElement('canvas').getContext?.('2d') || null;
      if (!pen) return 0;
      const px = Math.max(1, Math.round(size));
      const font = `${face.italic ? 'italic ' : ''}${face.weight} ${px}px ${face.family}`;
      const key = `${font}|${text}`;
      if (emWidths.has(key)) return emWidths.get(key);
      pen.font = font;
      const width = pen.measureText(String(text)).width / px;
      // A face still loading is measured in its stand-in: not kept.
      if (doc.fonts?.check?.(font) !== false) emWidths.set(key, width);
      return width;
    }

    /* `sheet`: the lettering of a picture of the whole sheet (letterSheet),
       which has no close view to keep to and its own names for its lines. */
    function draw(body, zoom, plate, screenWidth, screen = null, setZoom = zoom, whole = false) {
      const frame = body.frame;
      const k = plate.width / screenWidth;
      const screenHeight = plate.height / k;
      // Coordinate serialization must retain a fraction of a screen pixel
      // even when a 13px letter is less than 0.001 in the fitted sheet.
      const places = coordinatePlaces(k);
      const coordinate = value => (value * k).toFixed(places);
      const dimension = value => (value * k).toFixed(Math.max(places, 3));
      const styles = globalThis.AtlasMapNameStyle;
      const choice = styles?.style(state.mapPresentation?.map_names);
      const textScale = Math.max(0.6, Math.min(1.8, Number(state.mapLettering?.textSize) || 1));
      const view = {
        frame,
        scale: screenWidth / frame.width,
        toScreen(cellX, cellY) {
          const { lat, lon } = fractionToLatLon(cellX / frame.width, cellY / frame.height);
          const f = geometry.latLonToFraction?.(lat, lon) || { x: cellX / frame.width, y: cellY / frame.height };
          return [f.x * screenWidth, f.y * screenHeight];
        },
        measure: (label, text, size) => size * (emWidth(text, faceOf(label, choice, styles), size)
          + Number(label.style?.tracking_em || 0) * (Array.from(String(text)).length - 1)),
      };
      const dark = look();
      const sea = darkSea();
      const sheet = STYLE_LETTERING[currentMapView()?.id || ''] || null;
      const paper = dark ? null : LOOK_HALOS[node('map-style-select')?.value || ''] || null;
      const towns = !landmarksDrawTowns();
      // The drawn world: inside the plate and the projection's outline.
      const plateRect = { left: 0, top: 0, width: screenWidth, height: screenHeight };
      const onMap = (x, y) => (geometry.pointToLatLon
        ? Boolean(geometry.pointToLatLon(plateRect, x, y))
        : x >= 0 && y >= 0 && x <= screenWidth && y <= screenHeight);
      const parted = geometry.pointToLatLon
        ? partedOn(globalThis.AtlasMapProjection, (x, y) => geometry.pointToLatLon(plateRect, x, y))
        : null;
      // Lowest priority first, so the most important names are drawn on top.
      const lens = globalThis.AtlasMapProjection;
      const atlas = lens?.isAtlasProjection?.(lens.activeId?.());
      const labels = [...(body.labels || [])]
        .filter(label => (regions || !REGION_KINDS.has(label.kind)) && (towns || label.kind !== 'place'))
        .sort((a, b) => (a.priority - b.priority)
        || String(b.id).localeCompare(String(a.id)));
      const entries = [];
      const close = !whole && Number(state.mapZoom) >= 4;
      const visible = close ? node('map-viewport')?.getBoundingClientRect?.() : null;
      for (const raw of labels) {
        const size = Number(raw.style?.size_px || 10);
        const label = { ...raw, set_zoom: setZoom,
          style: { ...(raw.style || {}), size_px: (close ? Math.max(13, size) : size) * textScale } };
        let shape = lettering.geometry?.(label, { ...view, nameScale: (choice?.scale ?? 100) / 100 });
        if (!shape || !shape.glyphs.length || shape.glyphs.some(glyph => !Number.isFinite(glyph.x + glyph.y))) continue;
        const lines = Array.isArray(label.lines) && label.lines.length > 1;
        if (!lines && broken(shape, parted)) {
          // Over a cut of the sheet: a straight name steps onto one piece of
          // it nearby; a name along its river or range is left out.
          shape = parted && !Array.isArray(label.glyphs) ? stepClear(shape, parted) : null;
          if (!shape) continue;
        }
        const bow = ARCHED.has(label.kind) ? shape.size * 0.6 : 0;
        const halo = sheet ? SHEET_HALO_PX[1] : HALO_PX[1];
        if (atlas && !shape.boxes.every(([x0, y0, x1, y1]) => lens.atlasBoxOnSheet(lens.activeId(),
          (x0 - halo) / screenWidth, (y0 - halo - bow) / screenHeight,
          (x1 + halo) / screenWidth, (y1 + halo) / screenHeight))) continue;
        if (!insideCloseView(shape, screen, visible, halo, bow)) continue;
        const moves = MOVABLE.has(label.kind) && !shape.mark
          ? steps(shape).filter(moved => !broken(moved, parted)
            && insideCloseView(moved, screen, visible, halo, bow)
            && (!atlas || moved.boxes.every(([x0, y0, x1, y1]) => lens.atlasBoxOnSheet(lens.activeId(),
              (x0 - halo) / screenWidth, (y0 - halo - bow) / screenHeight,
              (x1 + halo) / screenWidth, (y1 + halo) / screenHeight))))
            .map(moved => ({ shape: moved, boxes: moved.boxes || [] }))
          : [];
        entries.push({ label, shape, boxes: shape.boxes || [], moves });
      }
      const fragment = doc.createDocumentFragment();
      const defs = doc.createElementNS(SVG, 'defs');
      fragment.appendChild(defs);
      let drawnCount = 0;
      const kept = [];
      for (const { label, shape: set, moved } of declutter(entries, onMap, townMarks(screen))) {
        const shape = moved ? moved.shape : set;
        shape.width = shape.glyphs.reduce((sum, glyph) => sum + (glyph.advance || 0), 0);
        const face = faceOf(label, choice, styles);
        const water = face.group === 'water';
        const open = sea && ON_WATER.has(label.kind);
        const ink = sheet ? (water ? sheet.seaInk : sheet.ink)
          : open ? OPEN_WATER.ink : dark ? (water ? DARK.water : DARK.ink)
            : paper?.ink || (face.group === 'relief' ? RELIEF_INK : face.ink);
        const halo = sheet ? (water ? sheet.seaHalo : sheet.halo)
          : open ? OPEN_WATER.halo : dark ? DARK.halo : paper?.halo || PAPER_HALO;
        // A clean halo a pixel to a pixel and a half wide each side, in the
        // map's paper: enough to part the name from the ground, not a band
        // round it that smudges small type.
        const reach = sheet ? SHEET_HALO_PX : HALO_PX;
        const haloPx = Math.max(reach[0], Math.min(reach[1], shape.size * (paper?.width || 0.1)));
        const group = doc.createElementNS(SVG, 'g');
        group.setAttribute('class', `map-name is-${label.kind}`);
        group.dataset.name = label.id;
        group.dataset.kind = label.kind;
        group.setAttribute('font-family', face.family);
        group.setAttribute('font-size', dimension(shape.size));
        // Drawn in the sheet's own small units, a letter is a fraction of its
        // size on screen: the face's cut is chosen for the size it is read at,
        // not the wide one of the smallest print.
        group.style?.setProperty?.('font-variation-settings', `"opsz" ${Math.round(shape.size)}`);
        group.setAttribute('font-weight', String(face.weight));
        if (face.italic) group.setAttribute('font-style', 'italic');
        group.setAttribute('fill', ink);
        group.setAttribute('stroke', halo);
        group.setAttribute('stroke-width', dimension(haloPx * 2 * (choice ? styles.outline(choice) : 1)));
        const opacity = choice ? styles.background(choice) : 0;
        if (opacity) {
          for (const [left, top, right, bottom] of lettering.namePlates(shape)) {
            const plate = doc.createElementNS(SVG, 'rect');
            plate.setAttribute('class', 'map-name-background');
            plate.setAttribute('x', coordinate(left));
            plate.setAttribute('y', coordinate(top));
            plate.setAttribute('width', dimension(right - left));
            plate.setAttribute('height', dimension(bottom - top));
            plate.setAttribute('fill', halo);
            plate.setAttribute('fill-opacity', String(opacity));
            plate.setAttribute('stroke', 'none');
            group.appendChild(plate);
          }
        }
        if (shape.mark) {
          const r = shape.mark.size / 2;
          const { x, y } = shape.mark;
          const town = label.kind === 'place';
          const mark = doc.createElementNS(SVG, town ? 'circle' : 'path');
          mark.setAttribute('class', 'map-name-mark');
          if (town) {
            // A town's mark: a ring in the name's ink, a capital's filled.
            mark.setAttribute('cx', coordinate(x));
            mark.setAttribute('cy', coordinate(y));
            mark.setAttribute('r', coordinate(r));
            if (label.class !== 'capital') mark.setAttribute('fill', halo);
            mark.setAttribute('stroke', ink);
          } else {
            // A summit's mark: a small triangle on the peak, in the name's
            // ink on its halo, as the continent maps draw it.
            mark.setAttribute('d', `M ${(x * k).toFixed(2)} ${coordinate(y - r)} `
              + `L ${coordinate(x + r)} ${coordinate(y + r * 0.8)} `
              + `L ${coordinate(x - r)} ${((y + r * 0.8) * k).toFixed(2)} Z`);
          }
          mark.setAttribute('stroke-width', dimension(1.6));
          group.appendChild(mark);
        }
        if (Array.isArray(label.lines) && label.lines.length > 1) {
          // A long place name on two lines beside its mark: each line set
          // straight, centred on its own letters.
          let start = 0;
          for (const line of label.lines) {
            const count = Array.from(String(line)).length;
            const row = shape.glyphs.slice(start, start + count);
            start += count;
            if (!row.length) continue;
            const left = row[0].x - (row[0].advance || 0) / 2;
            const right = row[row.length - 1].x + (row[row.length - 1].advance || 0) / 2;
            const text = doc.createElementNS(SVG, 'text');
            text.setAttribute('x', coordinate((left + right) / 2));
            text.setAttribute('y', coordinate(row[0].y));
            text.setAttribute('textLength', coordinate(right - left));
            text.setAttribute('lengthAdjust', 'spacing');
            text.textContent = String(line);
            group.appendChild(text);
          }
        } else {
          // The name set along a line through its letters' centres, in the
          // face's own spacing stretched to the width the placement kept
          // clear, so letters neither crowd nor gape as single glyphs did.
          const pathId = `cvx-map-${whole ? 'sheet-' : ''}name-${drawnCount}`;
          const line = doc.createElementNS(SVG, 'path');
          line.id = pathId;
          // Oceans and seas arch gently across their water; the arch stays
          // within the room the placement kept round the name's box.
          const straight = shape.glyphs.every(glyph => !glyph.angle);
          const bow = straight && ARCHED.has(label.kind) ? Math.min(shape.width * 0.04, shape.size * 0.6) : 0;
          line.setAttribute('d', namePath(shape, k, bow));
          defs.appendChild(line);
          const text = doc.createElementNS(SVG, 'text');
          const along = doc.createElementNS(SVG, 'textPath');
          along.setAttribute('href', `#${pathId}`);
          along.setAttribute('startOffset', '50%');
          along.setAttribute('textLength', coordinate(shape.width));
          along.setAttribute('lengthAdjust', 'spacing');
          along.textContent = String(label.text || '');
          text.appendChild(along);
          group.appendChild(text);
        }
        // Its middle, about which it is held at its size while the map
        // zooms (holdSize).
        const xs = shape.glyphs.map(glyph => glyph.x), ys = shape.glyphs.map(glyph => glyph.y);
        group.dataset.cx = coordinate((Math.min(...xs) + Math.max(...xs)) / 2);
        group.dataset.cy = coordinate((Math.min(...ys) + Math.max(...ys)) / 2);
        drawnCount += 1;
        fragment.appendChild(group);
        kept.push({ id: label.id, kind: label.kind, text: label.text });
      }
      if (whole) { svg.replaceChildren(fragment); return; }
      const camera = screen && `${screen.left},${screen.top},${screenWidth}`;
      if (nativeBacking && node('map-viewport')?.classList?.contains('is-close-zoom')
          && backingFrame && backingFrame !== camera && !state.isPanning && !state.zoomDrag) {
        // The new lettering arrives whole, on a fresh WebKit backing for
        // this camera. There is never an empty lettering layer to paint.
        const fresh = svg.cloneNode(false);
        fresh.appendChild(fragment);
        svg.replaceWith(fresh);
        svg = fresh;
      } else {
        svg.replaceChildren(fragment);
      }
      backingFrame = camera;
      drawnWidth = screenWidth;
      svg.dataset.held = '';
      layer.dataset.zoom = String(zoom);
      layer.dataset.count = String(kept.length);
      drawn = { zoom, count: kept.length, names: kept };
      // The Landmarks' names keep clear of these, so they are set again.
      const Event = doc.defaultView?.CustomEvent;
      if (Event) doc.dispatchEvent?.(new Event('cartovox:map-names-drawn'));
    }

    async function render() {
      if (!canShow()) { hide(); return false; }
      ensureLayer();
      const plate = fit();
      if (!plate) {
        // The picture is not laid out yet: try again shortly.
        if (unplaced++ < 40) schedule();
        return 'unplaced';
      }
      unplaced = 0;
      const image = node('active-map-img');
      const screen = geometry.geoRectForImage?.(image, currentGeoFrame());
      const screenWidth = screen?.width || plate.width * Math.max(0.1, state.mapZoom || 1);
      const frame = { width: 2, height: 1 };
      // The names of the nearer label zoom, set at the size the zoom below
      // gives them (``nameZoom``).
      const setZoom = labelZoom(screenWidth, frame, zooms);
      const zoom = Math.max(setZoom, nameZoom(screenWidth, frame, zooms));
      const mine = ++token;
      try {
        const body = await names(zoom);
        if (mine !== token || !canShow()) return true;
        const current = fit();
        if (!current) return 'unplaced';
        const now = geometry.geoRectForImage?.(image, currentGeoFrame());
        const currentWidth = now?.width || current.width * Math.max(0.1, state.mapZoom || 1);
        const currentSetZoom = labelZoom(currentWidth, frame, zooms);
        const currentZoom = Math.max(currentSetZoom, nameZoom(currentWidth, frame, zooms));
        // Fit can change bands while a deep-zoom request is still reading.
        // Keep the existing lettering until the current band can replace it.
        if (currentZoom !== zoom) {
          schedule();
          return true;
        }
        draw(body, zoom, current, currentWidth, now, currentSetZoom);
        layer.classList.remove('hidden');
        return true;
      } catch (_error) {
        // Old lettering belongs to the same sheet and stays registered while
        // a zoom band's names are unavailable. reset() handles a new world.
        return false;
      }
    }

    /* The names of the whole sheet as it reads at the fit, set out of sight
       over the plate, for a picture of the map as shown: the picture is of
       the whole world however far in the view is, and the workspace's panels
       are not in it. Null while the map shows no names. */
    async function letterSheet() {
      if (!canShow() || !layer || layer.classList.contains('hidden') || !zooms) return null;
      const image = node('active-map-img');
      const plate = geometry.geoRectInLayout?.(image, currentGeoFrame());
      if (!plate || !(plate.width > 0) || !(plate.height > 0)) return null;
      const frame = { width: 2, height: 1 };
      const setZoom = labelZoom(plate.width, frame, zooms);
      const zoom = Math.max(setZoom, nameZoom(plate.width, frame, zooms));
      const body = await names(zoom);
      if (!layer?.isConnected) return null;
      const sheet = doc.createElement('div');
      sheet.className = 'map-name-layer';
      sheet.setAttribute('aria-hidden', 'true');
      Object.assign(sheet.style, { left: '0px', top: '0px', opacity: '0', pointerEvents: 'none',
        width: `${plate.width}px`, height: `${plate.height}px` });
      const drawing = doc.createElementNS(SVG, 'svg');
      drawing.setAttribute('preserveAspectRatio', 'none');
      drawing.setAttribute('viewBox', `0 0 ${plate.width.toFixed(3)} ${plate.height.toFixed(3)}`);
      Object.assign(drawing.style, { width: `${plate.width}px`, height: `${plate.height}px` });
      sheet.appendChild(drawing);
      layer.parentNode.appendChild(sheet);
      const onScreen = svg;
      svg = drawing;
      try {
        draw(body, zoom, plate, plate.width, null, setZoom, true);
      } catch (error) {
        sheet.remove();
        throw error;
      } finally { svg = onScreen; }
      return { svg: drawing, remove: () => sheet.remove() };
    }

    function schedule() {
      if (timer) clearTimer(timer);
      timer = setTimer(() => { timer = null; render(); }, SETTLE_MS);
    }

    /* The map moved: the box follows now, the names when it rests. */
    function moved() {
      if (!canShow()) { hide(); return; }
      if (layer && !layer.classList.contains('hidden')) fit();
      schedule();
    }

    function reset() {
      worldOf = state.activeWorldId || null;
      ground = groundShown();
      zoomsHeld.clear();
      nameReads.clear();
      revision = null;
      zooms = null;
      restore();
      hide();
      updateControl();
      if (state.activeWorldId) schedule();
    }

    /* Which save of the world the sheet on screen was drawn from. */
    function groundShown() {
      const source = node('active-map-img')?.getAttribute?.('src') || '';
      return /[?&]world_revision=([^&]+)/.exec(source)?.[1] || '';
    }

    function sync() {
      if (worldOf !== (state.activeWorldId || null)) { reset(); return; }
      // The same world drawn again from new ground (a Sketch refined to
      // Quick, a rebuild): names read for the old one sat out at sea.
      const shown = groundShown();
      if (shown && shown !== ground) {
        const redrawn = Boolean(ground);
        ground = shown;
        if (redrawn) invalidateNames();
      }
      updateControl();
      moved();
    }

    function setEnabled(value) {
      enabled = Boolean(value);
      try { storage?.setItem?.(STORE_KEY, enabled ? 'on' : 'off'); } catch (_) { /* local only */ }
      updateControl();
      if (enabled) render();
      else hide();
    }

    function setHeights(value) {
      heights = Boolean(value);
      try { storage?.setItem?.(HEIGHTS_KEY, heights ? 'on' : 'off'); } catch (_) { /* local only */ }
      updateControl();
      if (enabled) render();
    }

    function setRegions(value) {
      regions = Boolean(value);
      try { storage?.setItem?.(REGIONS_KEY, regions ? 'on' : 'off'); } catch (_) { /* local only */ }
      updateControl();
      if (enabled) render();
    }

    /* A saved rename or region edit can change lettering at every zoom. */
    function invalidateNames() {
      token += 1;
      zoomsHeld.clear();
      nameReads.clear();
      revision = null;
      if (enabled) render();
    }

    function init() {
      if (initialized) return controller;
      initialized = true;
      listen(node('map-names-toggle'), 'change', event => setEnabled(event.target.checked));
      listen(node('map-names-heights'), 'change', event => setHeights(event.target.checked));
      listen(node('map-names-regions'), 'change', event => setRegions(event.target.checked));
      listen(doc, 'cartovox:regions-changed', invalidateNames);
      listen(doc, 'cartovox:map-names-changed', invalidateNames);
      listen(doc, 'cartovox:map-name-style', sync);
      // The lettering switches (Text, Text size) govern these names too.
      listen(node('map-lettering-text'), 'change', () => setTimer(sync, 0));
      listen(node('map-lettering-textSize'), 'change', () => setTimer(sync, 0));
      listen(node('map-style-select'), 'change', () => setTimer(sync, 0));
      listen(doc, 'cartovox:map-moved', moved);
      listen(doc, 'cartovox:map-turned', sync);
      listen(doc, 'cartovox:projection-changed', sync);
      listen(doc, 'cartovox:map-sharpened', sync);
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
      nameReads.clear();
      token += 1;
      layer?.remove();
      layer = null;
      svg = null;
      initialized = false;
    }

    const controller = {
      init, dispose, reset, sync, render, letterSheet, setEnabled, setHeights, setRegions,
      isEnabled: () => enabled,
      showsHeights: () => heights,
      namesRegions: () => regions,
      drawn: () => drawn,
    };
    return controller;
  }

  /* Started by its own loading, after web/continent-labels.js (both are
     World workspace assets, index.html), through the one published bridge. */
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
      labels: root.AtlasContinentLabels,
      units: root.AtlasUnits,
      currentGeoFrame: () => bridge.currentGeoFrame?.(),
      currentMapView: () => {
        const view = state.mapCatalog?.find(row => row.id === state.activeLayer) || null;
        return root.AtlasMapKeyView?.display?.(state, view) || view;
      },
      setTimeout: (callback, delay) => root.setTimeout(callback, delay),
      clearTimeout: timer => root.clearTimeout(timer),
    });
    return controller.init();
  }

  return { create, start, labelZoom, nameZoom, declutter, steps, MOVABLE, EDGE_PX, insideCloseView, CHROME_SELECTOR, fractionToLatLon, broken, partedOn, stepClear, namePath, STORE_KEY, HEIGHTS_KEY, REGIONS_KEY };
}));
