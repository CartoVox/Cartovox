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
  if (root?.document && typeof module === 'undefined') api.start(root);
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
  const SEA_SHADED_VIEWS = new Set(['relief', 'natural_colour', 'biomes', 'bathymetry', 'seafloor']);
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

  /* A frame fraction (x across from 180° W, y down from the pole) as
     degrees. */
  function fractionToLatLon(fx, fy) {
    return { lat: 90 - fy * 180, lon: fx * 360 - 180 };
  }

  /* True where neighbouring letters of one name lie further apart than any
     setting would put them: the name crosses a cut of the projection or the
     map's seam. */
  function broken(shape) {
    const glyphs = shape.glyphs.filter(glyph => String(glyph.ch).trim());
    for (let i = 1; i < glyphs.length; i += 1) {
      const gap = Math.hypot(glyphs[i].x - glyphs[i - 1].x, glyphs[i].y - glyphs[i - 1].y);
      if (gap > shape.size * 3 + (glyphs[i].advance || 0) * 2) return true;
    }
    return false;
  }

  /* The line a name is set along, in the layer's units (`k` per screen
     pixel): through its letters' centres, carried on past the first and
     the last by half a letter and more, and rounded at each letter so the
     type turns smoothly. `bow` (px) arches a straight name, highest at its
     middle, as an atlas sets an ocean's name across its water. */
  function namePath(shape, k, bow = 0) {
    const points = shape.glyphs.map(glyph => [glyph.x, glyph.y]);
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
    const at = p => `${(p[0] * k).toFixed(2)} ${(p[1] * k).toFixed(2)}`;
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
    let initialized = false;
    let enabled = true;
    let heights = false;
    let regions = true;
    let worldOf = null;
    let revision = null;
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
        transform: `scale(${1 / scale})`, transformOrigin: '0 0' });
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
      const held = Math.abs(ratio - 1) < 1e-3 ? '' : ratio.toFixed(4);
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
      const response = await request(
        `/api/worlds/${encodeURIComponent(worldId)}/map-names?z=${zoom}${units ? `&heights=${units}` : ''}`);
      const body = await response.json();
      if (!response.ok) throw new Error(body.error || t('Could not read the map names'));
      if (revision && body.revision !== revision) zoomsHeld.clear();
      revision = body.revision;
      zooms = body.zooms;
      zoomsHeld.set(key, body);
      return body;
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

    function draw(body, zoom, plate, screenWidth) {
      const frame = body.frame;
      const k = plate.width / screenWidth;
      const screenHeight = plate.height / k;
      const textScale = Math.max(0.6, Math.min(1.8, Number(state.mapLettering?.textSize) || 1));
      const view = {
        frame,
        scale: screenWidth / frame.width,
        toScreen(cellX, cellY) {
          const { lat, lon } = fractionToLatLon(cellX / frame.width, cellY / frame.height);
          const f = geometry.latLonToFraction?.(lat, lon) || { x: cellX / frame.width, y: cellY / frame.height };
          return [f.x * screenWidth, f.y * screenHeight];
        },
      };
      const dark = look();
      const sea = darkSea();
      const paper = dark ? null : LOOK_HALOS[node('map-style-select')?.value || ''] || null;
      const fragment = doc.createDocumentFragment();
      const defs = doc.createElementNS(SVG, 'defs');
      fragment.appendChild(defs);
      let drawnCount = 0;
      const kept = [];
      // Lowest priority first, so the most important names are drawn on top.
      const labels = [...(body.labels || [])].filter(label => regions || !REGION_KINDS.has(label.kind))
        .sort((a, b) => (a.priority - b.priority)
        || String(b.id).localeCompare(String(a.id)));
      for (const raw of labels) {
        const label = { ...raw, set_zoom: zoom,
          style: { ...(raw.style || {}), size_px: Number(raw.style?.size_px || 10) * textScale } };
        const shape = lettering.geometry?.(label, view);
        if (!shape || !shape.glyphs.length || broken(shape)) continue;
        shape.width = shape.glyphs.reduce((sum, glyph) => sum + (glyph.advance || 0), 0);
        // An ocean is lettered as the continent maps letter a sea.
        const face = lettering.letteringFor?.(label.kind === 'ocean' ? { ...label, kind: 'sea' } : label, {}) || {};
        const water = face.group === 'water';
        const open = sea && ON_WATER.has(label.kind);
        const ink = open ? OPEN_WATER.ink : dark ? (water ? DARK.water : DARK.ink)
          : paper?.ink || face.ink;
        const halo = open ? OPEN_WATER.halo : dark ? DARK.halo : paper?.halo || face.halo;
        // A tight halo: enough paper to part the name from the ground, not
        // a band round it that smudges small type.
        const haloWidth = open ? 0.18 : paper?.width || 0.2;
        // Water is lettered in an italic face, its capitals included: a
        // display face's capitals do not slope.
        const family = face.italic ? SERIF_ITALIC : face.family;
        const group = doc.createElementNS(SVG, 'g');
        group.setAttribute('class', `map-name is-${label.kind}`);
        group.dataset.name = label.id;
        group.dataset.kind = label.kind;
        group.setAttribute('font-family', family || 'Georgia, serif');
        group.setAttribute('font-size', (shape.size * k).toFixed(3));
        group.setAttribute('font-weight', String(face.weight || 500));
        if (face.italic) group.setAttribute('font-style', 'italic');
        group.setAttribute('fill', ink);
        group.setAttribute('stroke', halo);
        group.setAttribute('stroke-width', (Math.max(1.8, shape.size * haloWidth) * k).toFixed(3));
        // The name set along a line through its letters' centres, in the
        // face's own spacing stretched to the width the placement kept
        // clear, so letters neither crowd nor gape as single glyphs did.
        const pathId = `cvx-map-name-${drawnCount}`;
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
        along.setAttribute('textLength', (shape.width * k).toFixed(2));
        along.setAttribute('lengthAdjust', 'spacing');
        along.textContent = String(label.text || '');
        text.appendChild(along);
        if (shape.mark) {
          // A summit's mark: a small triangle on the peak, in the name's
          // ink on its halo, as the continent maps draw it.
          const r = shape.mark.size / 2;
          const { x, y } = shape.mark;
          const mark = doc.createElementNS(SVG, 'path');
          mark.setAttribute('class', 'map-name-mark');
          mark.setAttribute('d', `M ${(x * k).toFixed(2)} ${((y - r) * k).toFixed(2)} `
            + `L ${((x + r) * k).toFixed(2)} ${((y + r * 0.8) * k).toFixed(2)} `
            + `L ${((x - r) * k).toFixed(2)} ${((y + r * 0.8) * k).toFixed(2)} Z`);
          mark.setAttribute('stroke-width', (1.6 * k).toFixed(3));
          group.appendChild(mark);
        }
        group.appendChild(text);
        // Its middle, about which it is held at its size while the map
        // zooms (holdSize).
        const xs = shape.glyphs.map(glyph => glyph.x), ys = shape.glyphs.map(glyph => glyph.y);
        group.dataset.cx = ((Math.min(...xs) + Math.max(...xs)) / 2 * k).toFixed(2);
        group.dataset.cy = ((Math.min(...ys) + Math.max(...ys)) / 2 * k).toFixed(2);
        drawnCount += 1;
        fragment.appendChild(group);
        kept.push({ id: label.id, kind: label.kind, text: label.text });
      }
      svg.replaceChildren(fragment);
      drawnWidth = screenWidth;
      svg.dataset.held = '';
      layer.dataset.zoom = String(zoom);
      layer.dataset.count = String(kept.length);
      drawn = { zoom, count: kept.length, names: kept };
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
      const zoom = labelZoom(screenWidth, frame, zooms);
      const mine = ++token;
      try {
        const body = await names(zoom);
        if (mine !== token || !canShow()) return true;
        const current = fit();
        if (!current) return 'unplaced';
        const now = geometry.geoRectForImage?.(image, currentGeoFrame());
        draw(body, zoom, current, now?.width || screenWidth);
        layer.classList.remove('hidden');
        return true;
      } catch (_error) {
        if (mine === token) hide();
        return false;
      }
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
      zoomsHeld.clear();
      revision = null;
      zooms = null;
      restore();
      hide();
      updateControl();
      if (state.activeWorldId) schedule();
    }

    function sync() {
      if (worldOf !== (state.activeWorldId || null)) { reset(); return; }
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

    /* A region drawn, renamed or hidden: the names are placed again. */
    function regionsChanged() {
      zoomsHeld.clear();
      revision = null;
      if (enabled) render();
    }

    function init() {
      if (initialized) return controller;
      initialized = true;
      listen(node('map-names-toggle'), 'change', event => setEnabled(event.target.checked));
      listen(node('map-names-heights'), 'change', event => setHeights(event.target.checked));
      listen(node('map-names-regions'), 'change', event => setRegions(event.target.checked));
      listen(doc, 'cartovox:regions-changed', regionsChanged);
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
      token += 1;
      layer?.remove();
      layer = null;
      svg = null;
      initialized = false;
    }

    const controller = {
      init, dispose, reset, sync, render, setEnabled, setHeights, setRegions,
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

  return { create, start, labelZoom, fractionToLatLon, broken, namePath, STORE_KEY, HEIGHTS_KEY, REGIONS_KEY };
}));
