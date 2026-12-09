/* CartoVox Regions: the author's own regions, and their edits to the
   natural ones, in one panel.

   A tester: "V16 introduced terrain region names ... based on altitude
   similarity more than cultural identity. Add an option to change and add
   regions that don't follow terrain -- like the US 'West Coast'."

   * Your regions: draw one on the map -- a lasso, a polygon or a brush --
     name it, say what kind it is and give it a colour. It may cross the
     natural regions, the realms and your other regions, land and sea.
     Paint ground onto it or off it, split it, merge two, mark it for an
     atlas plate, write notes.
   * Natural regions: rename one, paint ground onto it or off it, merge it
     into another, split a part off as a region of its own, or hide it.

   Every change is saved at once (POST .../own-regions, world/own_regions.py)
   and nothing is simulated: the map names, the gazetteer, the search and
   the exports read the regions from the saved shapes. The map tint is drawn
   here from GET .../own-regions/field, warped to the sheet's projection
   when one is active, as the Nations panel draws its own.

   On a continent's, a region's or a disc's own map (continent-maps.js) the
   panel draws on that map, through its own plane: the shapes are read off
   it in the world's degrees (a polygon's edges followed point by point, so
   they are the plane's straight lines), saved with `map` so the server
   reads them on the map's own cells, and the tint is that map's field
   (?map=), laid on its frame as a tool layer. Shown in another projection
   (Albers, a globe) the map carries the pointer and the tint through that
   projection. One set of regions serves the whole world, whichever map
   drew them.

   Drawing needs no mouse: with a drawing tool chosen the arrow keys move a
   cursor over the map (Shift for longer steps), Space sets a polygon's
   corner or puts the lasso or the brush down and lifts it, Enter closes
   the shape and Escape stops; each step is said in the panel's status
   line, which screen readers announce.

   Loads with the World workspace, not at Library start. */
(function attachAtlasRegionsPanel(root, factory) {
  'use strict';
  const api = Object.freeze(factory(root));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRegionsPanel = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function regionsPanelModule(root) {
  'use strict';
  const t = (key, values = {}) => root?.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // A sentence the server wrote, in the reader's language (web/interface-language.js).
  const say = (record, field) => root?.AtlasInterfaceLanguage?.say?.(record?.i18n?.[field], record?.[field])
    ?? record?.[field] ?? '';
  const localeNumber = (value, options) => (root?.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-GB', given)))(value, options, 'en-GB');

  const FIELD_MAGIC = 'CVRF';
  const KINDS = Object.freeze(['cultural', 'political', 'historical', 'informal', 'other', 'biome']);
  const KIND_LABELS = Object.freeze({
    cultural: 'Cultural region', political: 'Political region', historical: 'Historical region',
    informal: 'Informal region', other: 'Region', natural: 'Natural region',
    biome: 'Biome region',
  });
  const TOOLS = Object.freeze(['lasso', 'polygon', 'brush']);
  const MIN_BRUSH_KM = 10;
  const MAX_BRUSH_KM = 2000;
  const DEFAULT_BRUSH_KM = 200;
  // On a finer map: no smaller than this (world/own_regions.MIN_BRUSH_KM),
  // and at most a quarter of the map across.
  const FINEST_BRUSH_KM = 0.5;
  const MAX_POINTS = 2000;
  // The keyboard cursor's step across the map, screen pixels: an arrow
  // key, and with Shift held.
  const KEY_STEP_PX = 8;
  const KEY_LONG_STEP_PX = 48;
  const KEY_ARROWS = Object.freeze({
    ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1],
  });
  const NATURAL_RGB = Object.freeze([226, 196, 120]);
  const DEFAULT_RGB = Object.freeze([217, 164, 65]);

  function escape(value) {
    return String(value ?? '').replace(/[&<>"']/g, character => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[character]);
  }

  function hexToRgb(hex) {
    const match = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(String(hex || '').trim());
    return match ? [1, 2, 3].map(index => Number.parseInt(match[index], 16)) : null;
  }

  /** The packed regions field (world/own_regions.field_payload). */
  function parseField(buffer) {
    const bytes = new Uint8Array(buffer);
    if (String.fromCharCode(...bytes.subarray(0, 4)) !== FIELD_MAGIC) {
      throw new Error(t('The regions map could not be read.'));
    }
    const view = new DataView(buffer);
    const length = view.getUint32(4, true);
    const header = JSON.parse(new TextDecoder().decode(bytes.subarray(8, 8 + length)));
    const size = header.width * header.height;
    let at = 8 + length;
    const naturalBytes = bytes.slice(at, at + size * 2);
    const natural = new Int16Array(naturalBytes.buffer, naturalBytes.byteOffset, size);
    at += size * 2;
    const land = bytes.slice(at, at + size);
    at += size;
    const stride = Math.ceil(size / 8);
    const masks = new Map();
    for (const id of header.regions || []) {
      masks.set(id, bytes.slice(at, at + stride));
      at += stride;
    }
    if (land.length !== size) throw new Error(t('The regions map is incomplete.'));
    return { width: header.width, height: header.height, radiusKm: Number(header.radius_km) || 6371,
      revision: header.revision, natural, land, masks,
      // A finer map's own plane, the field's cells on it (?map=).
      frame: header.frame || null, map: header.map || null };
  }

  function bit(mask, index) {
    return (mask[index >> 3] >> (7 - (index & 7))) & 1;
  }

  function areaText(km2) {
    const value = Math.max(0, Number(km2) || 0);
    const units = root?.AtlasUnits?.format?.('area-km2', value, { digits: 0 });
    return units || `${localeNumber(Math.round(value))} km²`;
  }

  function kmText(km) {
    // A small brush on a region world's own map is said to the half km.
    const raw = Math.max(0, Number(km) || 0);
    const digits = raw < 10 ? 1 : 0;
    const value = digits ? Math.round(raw * 10) / 10 : Math.round(raw);
    return root?.AtlasUnits?.format?.('distance-km', value, { digits })
      || `${localeNumber(value, { maximumFractionDigits: digits })} km`;
  }

  function kindLabel(kind) {
    return t(KIND_LABELS[kind] || 'Region');
  }

  /* A drawn path thinned to at most `limit` points, its ends kept. */
  function thin(points, limit) {
    if (points.length <= limit) return points;
    const step = (points.length - 1) / (limit - 1);
    return Array.from({ length: limit }, (_, index) => points[Math.round(index * step)]);
  }

  /* What a finished drawing sends: a ring for a lasso or a polygon, a path
     and a brush size for a brush. */
  function shapeOf(stroke, radiusKm) {
    const points = thin(stroke.points, MAX_POINTS).map(point => [Number(point.lon.toFixed(4)), Number(point.lat.toFixed(4))]);
    if (stroke.tool === 'brush') return { path: points, radius_km: radiusKm };
    return points.length >= 3 ? { ring: points } : null;
  }

  function create(context = {}) {
    const doc = context.document || root.document;
    const win = context.window || root;
    const state = context.state || {};
    const transport = { fetch: context.fetch || ((...args) => win.fetch(...args)) };
    const geometry = () => win.AtlasMapGeometry || null;
    const projection = () => win.AtlasOverlayProjection || null;
    const node = id => doc.getElementById?.(id) || null;
    // A continent's, region's or disc's own map open over the World map,
    // on its own plane or shown in another projection (Albers, a globe):
    // the panel draws there, the map reading the pointer back to degrees.
    const closer = () => {
      const maps = win.AtlasContinentMaps?.instance;
      return maps?.isOpen?.() && maps.current?.() ? maps : null;
    };
    const mapRef = () => closer()?.subjectKey?.() || null;

    const ui = {
      world: null, map: null, data: null, field: null, loading: false, busy: false, error: '', status: '',
      selected: null, filter: '', showNatural: false,
      // What the map is doing: drawing a new region, painting, or cutting.
      mode: null, tool: 'lasso', paint: 'add', radiusKm: DEFAULT_BRUSH_KM,
      stroke: null, pending: null, draft: { name: '', kind: 'cultural', colour: '', biome: 'temperate_forest' },
      swallowClickUntil: 0, cursorAt: null,
      // The keyboard's cursor over the map (client pixels, the place under
      // it) and whether its pen is down; null until an arrow key moves it.
      keys: null,
    };
    let initialized = false;
    let version = 0;
    let frame = 0;
    let watch = 0;
    // The tint laid on a finer map, drawn again only when what it shows
    // changes, and the finer map the panel's tool layer is on.
    let fieldVersion = 0;
    let tint = { key: '', canvas: null };
    let onCloser = null;
    const listeners = [];

    function listen(target, type, handler, options) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, handler, options);
      listeners.push([target, type, handler, options]);
    }

    function panel() { return node('regions-panel'); }
    function body() { return node('regions-body'); }
    function isOpen() { return Boolean(panel() && !panel().classList.contains('hidden')); }
    function worldId() { return state.activeWorldId || null; }

    function setStatus(text) {
      ui.status = String(text || '');
      const line = node('regions-status');
      if (line) line.textContent = ui.status;
    }

    function own() { return ui.data?.regions || []; }
    function natural() { return ui.data?.natural || []; }
    function region(id) {
      return own().find(row => row.id === id) || natural().find(row => row.id === id) || null;
    }
    function isOwn(id) { return String(id || '').startsWith('own_'); }

    /* ---- reading -------------------------------------------------------- */

    /* The map the panel reads and draws on, as a query: ?map= names a
       finer map, and none the World map. */
    function mapQuery(map) {
      return encodeURIComponent(map || '');
    }

    async function load({ force = false } = {}) {
      const id = worldId();
      const map = mapRef();
      if (!id) {
        ui.world = null; ui.data = null; ui.field = null;
        render();
        return;
      }
      if (!force && ui.world === id && ui.map === map && ui.data) return;
      const mine = ++version;
      ui.loading = true;
      ui.error = '';
      render();
      try {
        const [listing, packed] = await Promise.all([
          transport.fetch(`/api/worlds/${encodeURIComponent(id)}/own-regions?map=${mapQuery(map)}`).then(async response => {
            const data = await response.json();
            if (!response.ok) throw new Error(say(data, 'error') || t('The regions could not be read.'));
            return data;
          }),
          transport.fetch(`/api/worlds/${encodeURIComponent(id)}/own-regions/field?map=${mapQuery(map)}`).then(async response => {
            if (!response.ok) throw new Error(t('The regions map could not be read.'));
            return response.arrayBuffer();
          }),
        ]);
        if (mine !== version || worldId() !== id || mapRef() !== map) return;
        ui.world = id;
        ui.map = map;
        ui.data = listing;
        ui.field = parseField(packed);
        fieldVersion += 1;
        if (ui.selected && !region(ui.selected)) ui.selected = null;
      } catch (error) {
        if (mine !== version) return;
        ui.error = error.message || t('The regions could not be read.');
      } finally {
        if (mine === version) {
          ui.loading = false;
          render();
        }
      }
    }

    /* One change, saved at once; the field is read again after it. */
    async function send(change) {
      const id = worldId();
      if (!id || ui.busy) return false;
      const map = ui.map;
      ui.busy = true;
      render();
      try {
        const response = await transport.fetch(`/api/worlds/${encodeURIComponent(id)}/own-regions`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ revision: ui.data?.revision, ...(map ? { map } : {}), ...change }),
        });
        const data = await response.json();
        if (response.status === 409 && data.conflict) {
          ui.data = data.conflict;
          setStatus(say(data, 'error'));
          await load({ force: true });
          return false;
        }
        if (!response.ok) throw new Error(say(data, 'error') || t('The change could not be saved.'));
        ui.data = data;
        if (data.selected !== undefined) ui.selected = data.selected;
        setStatus(say(data, 'message'));
        context.announce?.('saved', t('Regions'), say(data, 'message'));
        // The names on the map and the gazetteer read the regions again.
        context.regionsChanged?.();
        closer()?.refreshNames?.();
        const packed = await transport.fetch(`/api/worlds/${encodeURIComponent(id)}/own-regions/field?map=${mapQuery(map)}`);
        if (packed.ok && worldId() === id && ui.map === map) {
          ui.field = parseField(await packed.arrayBuffer());
          fieldVersion += 1;
        }
        return true;
      } catch (error) {
        setStatus(error.message);
        return false;
      } finally {
        ui.busy = false;
        render();
      }
    }

    /* ---- drawing on the map --------------------------------------------- */

    /* The brush sizes the map open offers: the World map's, or on a finer
       map from a cell or two up to a quarter of the map across. */
    function brushRange() {
      const frame = ui.map ? closer()?.frame?.() : null;
      if (!frame) return { min: MIN_BRUSH_KM, max: MAX_BRUSH_KM, step: 10 };
      const across = Math.max(Number(frame.width), Number(frame.height)) * Number(frame.cell_km);
      const max = Math.max(5, Math.min(MAX_BRUSH_KM, Math.round(across / 4)));
      const min = Math.max(FINEST_BRUSH_KM, Math.min(max / 10, Math.round(Number(frame.cell_km) * 3 * 2) / 2));
      const step = Math.max(0.5, Math.round((max - min) / 200 * 2) / 2);
      return { min, max, step };
    }

    function startDraw(mode, extra = {}) {
      endMode();
      ui.mode = mode;
      Object.assign(ui, extra);
      const range = brushRange();
      ui.radiusKm = Math.max(range.min, Math.min(range.max, ui.radiusKm));
      setStatus(modeHint());
      render();
    }

    function modeHint() {
      if (ui.tool === 'polygon') return t('Click each corner on the map; click the first corner, double-click or press Enter to close it. Backspace takes back a corner, Escape stops.');
      if (ui.tool === 'brush') return t('Drag on the map to paint. Escape stops.');
      return t('Drag round the ground on the map; let go to close the shape. Escape stops.');
    }

    function endMode() {
      ui.stroke = null;
      ui.mode = null;
      ui.pending = null;
      ui.keys = null;
      hideCursor();
      scheduleOverlay();
    }

    function wantsMap() {
      return Boolean(ui.mode) && !ui.pending;
    }

    function mapPoint(event) {
      return worldPointAt(event.clientX, event.clientY);
    }

    function worldPointAt(clientX, clientY) {
      const img = node('active-map-img');
      const geo = geometry();
      if (!img || !geo) return null;
      const rect = geo.geoRectForImage(img, context.currentGeoFrame?.() || null);
      return geo.pointToLatLon(rect, clientX, clientY, { slack: 1 });
    }

    function corner(point) {
      return { lat: Number(point.lat.toFixed(4)), lon: Number(point.lon.toFixed(4)) };
    }

    function onPointerDown(event) {
      if (!isOpen() || !wantsMap() || event.button !== 0 || closer()) return;
      if (!event.target?.closest?.('#map-container')) return;
      const point = mapPoint(event);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      ui.swallowClickUntil = Date.now() + 1000;
      if (ui.tool === 'polygon') {
        addCorner(event, point);
        return;
      }
      event.target.setPointerCapture?.(event.pointerId);
      ui.stroke = { tool: ui.tool, points: [corner(point)], last: { x: event.clientX, y: event.clientY }, dragging: true };
      scheduleOverlay();
    }

    function addCorner(event, point) {
      const stroke = ui.stroke?.tool === 'polygon' ? ui.stroke : null;
      if (!stroke) {
        ui.stroke = { tool: 'polygon', points: [corner(point)], first: { x: event.clientX, y: event.clientY } };
      } else {
        const near = Math.hypot(event.clientX - stroke.first.x, event.clientY - stroke.first.y) <= 12;
        if (near && stroke.points.length >= 3) { finishStroke(); return; }
        if (stroke.points.length >= MAX_POINTS) return;
        stroke.points.push(corner(point));
      }
      setStatus(t('{count} corners. Click the first corner or press Enter to close the shape.', { count: ui.stroke.points.length }));
      scheduleOverlay();
    }

    function onPointerMove(event) {
      if (!isOpen() || !ui.mode || closer()) return;
      const point = mapPoint(event);
      const stroke = ui.stroke;
      if (stroke?.dragging && point && stroke.points.length < MAX_POINTS
          && Math.hypot(event.clientX - stroke.last.x, event.clientY - stroke.last.y) >= 3) {
        stroke.last = { x: event.clientX, y: event.clientY };
        stroke.points.push(corner(point));
        event.preventDefault();
        scheduleOverlay();
      }
      if (stroke?.tool === 'polygon' && point) {
        stroke.hover = corner(point);
        scheduleOverlay();
      }
      if (ui.tool === 'brush' && !ui.pending) drawCursor(point);
    }

    function onPointerUp(event) {
      if (!ui.stroke?.dragging || closer()) return;
      event.preventDefault();
      finishStroke();
    }

    function onDoubleClick(event) {
      if (!isOpen() || ui.stroke?.tool !== 'polygon') return;
      event.preventDefault();
      event.stopPropagation();
      finishStroke();
    }

    function onClickCapture(event) {
      const swallowed = Date.now() < (ui.swallowClickUntil || 0);
      ui.swallowClickUntil = 0;
      if (!isOpen() || !(wantsMap() || swallowed)) return;
      if (!event.target?.closest?.('#map-container')) return;
      event.preventDefault();
      event.stopPropagation();
    }

    function onKey(event) {
      if (!isOpen() || !ui.mode) return;
      if (event.target?.closest?.('input, textarea, select')) return;
      if (onDrawingKey(event)) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        endMode();
        setStatus('');
        render();
      } else if (event.key === 'Enter' && ui.stroke?.tool === 'polygon') {
        event.preventDefault();
        finishStroke();
      } else if (event.key === 'Backspace' && ui.stroke?.tool === 'polygon') {
        event.preventDefault();
        ui.stroke.points.pop();
        if (!ui.stroke.points.length) ui.stroke = null;
        scheduleOverlay();
      }
    }

    /* ---- drawing with the keyboard --------------------------------------- */

    /* Where the keyboard's cursor may go: the open map's own canvas, or
       the World map's frame, in client pixels. */
    function keyBounds() {
      const maps = closer();
      const box = (maps ? maps.canvas?.() : node('map-container'))?.getBoundingClientRect?.();
      return box && box.width > 0 && box.height > 0 ? box : null;
    }

    function placeAtClient(x, y) {
      const maps = closer();
      return maps ? maps.placeAt?.(x, y) || null : worldPointAt(x, y);
    }

    function placeText(point) {
      const decimal = value => root?.AtlasFormatting?.localDecimal?.(value) ?? value;
      return `${decimal(Math.abs(point.lat).toFixed(2))}°${point.lat >= 0 ? 'N' : 'S'}, ${decimal(Math.abs(point.lon).toFixed(2))}°${point.lon >= 0 ? 'E' : 'W'}`;
    }

    /* The keys that draw: the arrows move the cursor, Space sets a corner
       or puts the pen down and lifts it, Enter closes the shape. Whether
       the key was taken. Keys in the panel's own controls are theirs, but
       on the panel's map pad (#regions-keypad) and over the map. */
    function onDrawingKey(event) {
      if (!wantsMap() || event.altKey || event.ctrlKey || event.metaKey) return false;
      const onPad = event.target?.id === 'regions-keypad';
      if (!onPad && panel()?.contains?.(event.target) && event.target?.closest?.('button, a, summary, [tabindex]')) return false;
      const arrow = KEY_ARROWS[event.key];
      if (arrow) {
        event.preventDefault();
        event.stopPropagation();
        const step = event.shiftKey ? KEY_LONG_STEP_PX : KEY_STEP_PX;
        moveKeys(arrow[0] * step, arrow[1] * step);
        return true;
      }
      if (!ui.keys) return false;
      if (event.key === ' ' || event.key === 'Spacebar') {
        event.preventDefault();
        event.stopPropagation();
        pressKeys();
        return true;
      }
      if (event.key === 'Enter' && ui.stroke && ui.stroke.tool !== 'polygon') {
        event.preventDefault();
        event.stopPropagation();
        ui.keys.down = false;
        finishStroke();
        return true;
      }
      return false;
    }

    /* The cursor moved by (dx, dy) screen pixels, kept on the map's frame;
       first shown at its middle. With the pen down the shape follows it. */
    function moveKeys(dx, dy) {
      const box = keyBounds();
      if (!box) return;
      if (!ui.keys) {
        ui.keys = { x: box.left + box.width / 2, y: box.top + box.height / 2, place: null, down: false };
        dx = 0;
        dy = 0;
      }
      const keys = ui.keys;
      keys.x = Math.max(box.left + 1, Math.min(box.right - 1, keys.x + dx));
      keys.y = Math.max(box.top + 1, Math.min(box.bottom - 1, keys.y + dy));
      keys.place = placeAtClient(keys.x, keys.y);
      const stroke = ui.stroke;
      if (keys.place && keys.down && stroke && stroke.tool !== 'polygon' && stroke.points.length < MAX_POINTS) {
        stroke.points.push(corner(keys.place));
      }
      if (stroke?.tool === 'polygon') stroke.hover = keys.place ? corner(keys.place) : null;
      ui.cursorAt = ui.tool === 'brush' && keys.place ? keys.place : ui.cursorAt;
      setStatus(keys.place ? t('Cursor at {place}.', { place: placeText(keys.place) })
        : t('The cursor is off the map.'));
      showKeyCursor();
      scheduleOverlay();
    }

    /* Space: a polygon's corner at the cursor, or the lasso's or the
       brush's pen put down or lifted (a lifted brush saves its stroke). */
    function pressKeys() {
      const keys = ui.keys;
      if (!keys.place) {
        setStatus(t('The cursor is off the map.'));
        return;
      }
      if (ui.tool === 'polygon') {
        addCorner({ clientX: keys.x, clientY: keys.y }, keys.place);
        return;
      }
      if (!keys.down) {
        keys.down = true;
        const stroke = ui.stroke?.tool === ui.tool ? ui.stroke : null;
        if (stroke) stroke.points.push(corner(keys.place));
        else ui.stroke = { tool: ui.tool, points: [corner(keys.place)], last: { x: keys.x, y: keys.y }, dragging: false };
        setStatus(ui.tool === 'brush'
          ? t('Brush down: the arrow keys paint. Space lifts it and saves the stroke.')
          : t('Pen down: the arrow keys draw. Space lifts it; Enter closes the shape.'));
        scheduleOverlay();
        return;
      }
      keys.down = false;
      if (ui.tool === 'brush') {
        finishStroke();
        return;
      }
      setStatus(t('Pen lifted: move the cursor, then Space to go on drawing or Enter to close the shape.'));
    }

    function showKeyCursor() {
      if (closer()) return;
      if (ui.tool === 'brush') drawCursor(ui.keys?.place || null);
      else drawCross(ui.keys?.place || null);
    }

    /* The keyboard's cursor on the World map, for a lasso or a polygon: a
       small cross over the place. */
    function drawCross(point) {
      const svg = node('regions-brush-cursor');
      const img = node('active-map-img');
      if (!svg || !img || !point || !wantsMap()) { hideCursor(); return; }
      const plate = geometry()?.geoRectInLayout?.(img, context.currentGeoFrame?.() || null);
      const fraction = geometry()?.latLonToFraction?.(point.lat, point.lon);
      if (!plate || !fraction) { hideCursor(); return; }
      geometry().fitPlateOverlay?.(svg, plate, state.mapZoom || 1);
      svg.setAttribute('viewBox', `0 0 ${plate.width.toFixed(2)} ${plate.height.toFixed(2)}`);
      const x = fraction.x * plate.width;
      const y = fraction.y * plate.height;
      const arm = 9 / Math.max(0.25, Number(state.mapZoom) || 1);
      svg.innerHTML = `<path d="M${(x - arm).toFixed(2)} ${y.toFixed(2)}H${(x + arm).toFixed(2)}M${x.toFixed(2)} ${(y - arm).toFixed(2)}V${(y + arm).toFixed(2)}"></path>`;
      svg.classList.remove('hidden');
    }

    /* ---- drawing on a finer map (continent-maps.js setToolLayer) -------- */

    function closerDown(info) {
      if (!isOpen() || !wantsMap() || info.event?.button !== 0 || !info.place) return false;
      ui.swallowClickUntil = Date.now() + 1000;
      if (ui.tool === 'polygon') {
        addCorner({ clientX: info.x, clientY: info.y }, info.place);
        return true;
      }
      ui.stroke = { tool: ui.tool, points: [corner(info.place)], last: { x: info.x, y: info.y }, dragging: true };
      scheduleOverlay();
      return true;
    }

    function closerMove(info) {
      if (!isOpen() || !ui.mode) return false;
      const stroke = ui.stroke;
      const point = info.place;
      if (stroke?.dragging && point && stroke.points.length < MAX_POINTS
          && Math.hypot(info.x - stroke.last.x, info.y - stroke.last.y) >= 3) {
        stroke.last = { x: info.x, y: info.y };
        stroke.points.push(corner(point));
      }
      if (stroke?.tool === 'polygon' && point) stroke.hover = corner(point);
      ui.cursorAt = ui.tool === 'brush' && !ui.pending ? point : null;
      scheduleOverlay();
      return Boolean(stroke?.dragging);
    }

    function closerUp() {
      if (ui.stroke?.dragging) finishStroke();
      return true;
    }

    /* A polygon's corners on a finer map with a point every few screen
       pixels along each edge between them, so its edges are the map's own
       straight lines however its plane bends the globe's degrees. */
    function followPlane(points) {
      const maps = closer();
      if (!maps?.screenAt || !maps.placeAt || points.length < 2) return points;
      const out = [];
      for (let index = 0; index < points.length; index += 1) {
        const a = points[index];
        const b = points[(index + 1) % points.length];
        out.push(a);
        const from = maps.screenAt(a.lat, a.lon);
        const to = maps.screenAt(b.lat, b.lon);
        if (!from || !to) continue;
        const steps = Math.min(64, Math.floor(Math.hypot(to.x - from.x, to.y - from.y) / 8));
        for (let step = 1; step < steps; step += 1) {
          const place = maps.placeAt(from.x + (to.x - from.x) * step / steps, from.y + (to.y - from.y) * step / steps);
          if (place) out.push(corner(place));
        }
      }
      return out;
    }

    async function finishStroke() {
      const stroke = ui.stroke;
      ui.stroke = null;
      if (ui.keys) ui.keys.down = false;
      if (!stroke) return;
      if (stroke.tool === 'polygon' && ui.map) stroke.points = followPlane(stroke.points);
      const shape = shapeOf(stroke, ui.radiusKm);
      if (!shape) {
        setStatus(t('A drawn outline needs at least three points.'));
        scheduleOverlay();
        return;
      }
      if (ui.mode === 'paint') {
        // Painting keeps going: each stroke is saved as it ends.
        await send({ action: 'paint', id: ui.selected, mode: ui.paint, shape });
        scheduleOverlay();
        return;
      }
      // A new region or a split names what was drawn before it is saved.
      ui.pending = { shape, points: stroke.points, tool: stroke.tool };
      setStatus(ui.mode === 'split' ? t('Name the part you cut off, then save it.') : t('Name the region, then save it.'));
      render();
      scheduleOverlay();
      win.setTimeout?.(() => node('regions-new-name')?.focus?.(), 0);
    }

    /* ---- the map's tint ------------------------------------------------- */

    function overlayPixels() {
      const field = ui.field;
      if (!field) return null;
      const size = field.width * field.height;
      const pixels = new Uint8ClampedArray(size * 4);
      const selected = ui.selected;
      // Every own region in its colour, the chosen one stronger; a chosen
      // natural region in pale gold.
      for (const row of own()) {
        const mask = field.masks.get(row.id);
        if (!mask) continue;
        const rgb = hexToRgb(row.colour) || DEFAULT_RGB;
        const alpha = row.id === selected ? 170 : (selected ? 50 : 95);
        for (let index = 0; index < size; index += 1) {
          if (!bit(mask, index)) continue;
          const at = index * 4;
          pixels[at] = rgb[0]; pixels[at + 1] = rgb[1]; pixels[at + 2] = rgb[2];
          pixels[at + 3] = Math.max(pixels[at + 3], alpha);
        }
      }
      if (selected && !isOwn(selected)) {
        const value = Number(String(selected).replace(/^phys_/, ''));
        for (let index = 0; index < size; index += 1) {
          if (field.natural[index] !== value) continue;
          const at = index * 4;
          pixels[at] = NATURAL_RGB[0]; pixels[at + 1] = NATURAL_RGB[1]; pixels[at + 2] = NATURAL_RGB[2];
          pixels[at + 3] = 150;
        }
      }
      return pixels;
    }

    function scheduleOverlay() {
      if (frame) return;
      const raf = win.requestAnimationFrame || (fn => win.setTimeout(fn, 16));
      frame = raf(() => {
        frame = 0;
        syncOverlay();
      });
    }

    /* The tint, the shape being drawn and the brush laid on a finer map
       as the panel's tool layer, in the map's own plane. */
    function syncCloserOverlay(maps) {
      const field = ui.field;
      const show = isOpen() && field?.frame && ui.world === worldId() && ui.map && ui.map === mapRef();
      if (!show) {
        if (onCloser) onCloser.setToolLayer?.('regions', null);
        onCloser = null;
        return;
      }
      const key = `${fieldVersion}|${ui.selected || ''}|${own().map(row => `${row.id}${row.colour || ''}`).join(',')}`;
      if (tint.key !== key && doc.createElement) {
        const pixels = overlayPixels();
        const canvas = doc.createElement('canvas');
        canvas.width = field.width;
        canvas.height = field.height;
        const paint = canvas.getContext?.('2d');
        if (paint && pixels) {
          const image = paint.createImageData(field.width, field.height);
          image.data.set(pixels);
          paint.putImageData(image, 0, 0);
        }
        tint = { key, canvas };
      }
      // The field's cells on the open map's frame: the same plane, so a
      // rectangle of it in fractions of the frame.
      const open = maps.frame?.() || {};
      const grid = field.frame;
      const across = Number(open.width) * Number(open.cell_km);
      const down = Number(open.height) * Number(open.cell_km);
      const rect = across > 0 && down > 0 ? {
        fx: (grid.x_min_km - open.x_min_km) / across, fy: (open.y_max_km - grid.y_max_km) / down,
        fw: grid.width * grid.cell_km / across, fh: grid.height * grid.cell_km / down,
      } : { fx: 0, fy: 0, fw: 1, fh: 1 };
      const kmPerPixel = Number(maps.kmPerPixel?.()) || 0;
      const brushPx = kmPerPixel > 0 ? ui.radiusKm / kmPerPixel : 6;
      const stroke = ui.stroke || (ui.pending ? { tool: ui.pending.tool, points: ui.pending.points } : null);
      const lines = [];
      if (stroke?.points?.length) {
        const points = [...stroke.points, ...(stroke.hover ? [stroke.hover] : [])].map(point => [point.lon, point.lat]);
        if (stroke.tool === 'brush') {
          lines.push({ points, colour: 'rgba(217, 164, 65, 0.45)', width: Math.max(2, brushPx * 2) });
        } else {
          if (!ui.stroke || stroke.tool === 'lasso') points.push(points[0]);
          lines.push({ points, colour: 'rgba(250, 247, 238, 0.95)', width: 2.4 });
          lines.push({ points, colour: 'rgba(120, 82, 44, 0.95)', width: 1.2, dash: [5, 4] });
        }
      }
      const points = ui.cursorAt && wantsMap() && ui.tool === 'brush'
        ? [{ id: 'regions-brush', lat: ui.cursorAt.lat, lon: ui.cursorAt.lon, radius: Math.max(2, brushPx),
          colour: 'rgba(217, 164, 65, 0.25)' }] : [];
      // The keyboard's cursor, a cross over its place.
      const keyed = ui.keys?.place;
      if (keyed && wantsMap() && ui.tool !== 'brush') {
        points.push({ id: 'regions-keys', lat: keyed.lat, lon: keyed.lon, colour: 'rgba(120, 82, 44, 0.95)',
          shape: 'M-9 0H9M0-9V9' });
      }
      maps.setToolLayer?.('regions', {
        framePicture: { canvas: tint.canvas, rect, opacity: 1 },
        lines, points,
        pointer: { down: closerDown, move: closerMove, up: closerUp },
      });
      onCloser = maps;
    }

    function syncOverlay() {
      const canvas = node('regions-map-overlay');
      const img = node('active-map-img');
      const maps = closer();
      if (maps || onCloser) {
        // On a finer map the World map's tint and outlines stand down.
        canvas?.classList.add('hidden');
        node('regions-draw-overlay')?.classList.add('hidden');
        node('regions-brush-cursor')?.classList.add('hidden');
        syncCloserOverlay(maps || onCloser);
        if (maps) return;
      }
      if (!canvas || !img) return;
      const show = isOpen() && ui.field && ui.world === worldId();
      if (!show) {
        canvas.classList.add('hidden');
        node('regions-draw-overlay')?.classList.add('hidden');
        return;
      }
      const plate = geometry()?.geoRectInLayout?.(img, context.currentGeoFrame?.() || null);
      if (!plate || !(plate.width > 0) || !(plate.height > 0)) return;
      const field = ui.field;
      const pixels = overlayPixels();
      if (!pixels) return;
      const lens = projection();
      let width = field.width;
      let height = field.height;
      let data = pixels;
      if (lens?.lensKey?.()) {
        width = Math.max(64, Math.min(2048, field.width * 2));
        height = Math.max(32, Math.round(width * plate.height / plate.width));
        data = lens.warpPixels({ data: pixels, width: field.width, height: field.height }, width, height);
      }
      if (canvas.width !== width) canvas.width = width;
      if (canvas.height !== height) canvas.height = height;
      const paint = canvas.getContext('2d');
      const image = paint.createImageData(width, height);
      image.data.set(data);
      paint.putImageData(image, 0, 0);
      Object.assign(canvas.style, { left: `${plate.left}px`, top: `${plate.top}px`,
        width: `${plate.width}px`, height: `${plate.height}px` });
      canvas.classList.remove('hidden');
      drawStroke(plate);
    }

    /* The shape being drawn, or the one waiting for its name, as a line
       over the map in screen pixels. */
    function drawStroke(plate) {
      const svg = node('regions-draw-overlay');
      if (!svg) return;
      const stroke = ui.stroke || (ui.pending ? { tool: ui.pending.tool, points: ui.pending.points, closed: true } : null);
      if (!stroke || !stroke.points?.length) {
        svg.classList.add('hidden');
        return;
      }
      const geo = geometry();
      const at = point => {
        const fraction = geo?.latLonToFraction?.(point.lat, point.lon);
        return fraction ? `${(fraction.x * plate.width).toFixed(1)},${(fraction.y * plate.height).toFixed(1)}` : null;
      };
      const points = [...stroke.points, ...(stroke.hover ? [stroke.hover] : [])].map(at).filter(Boolean);
      geo?.fitPlateOverlay?.(svg, plate, state.mapZoom || 1);
      svg.setAttribute('viewBox', `0 0 ${plate.width.toFixed(2)} ${plate.height.toFixed(2)}`);
      const degrees = ui.radiusKm / (Math.PI * (ui.field?.radiusKm || 6371) / 180);
      const brushPx = Math.max(2, degrees * plate.height / 180 * 2);
      const closed = stroke.tool !== 'brush';
      // On a butterfly or the icosahedron a shape is filled on each face it
      // reaches and a brush line parted at each cut, never drawn over the
      // gap between two lobes (map-projection.js ringPieces, lineRuns).
      const lens = globalThis.AtlasMapProjection;
      const faceted = Boolean(lens?.isActive?.() && lens.activeOutlines?.());
      const drawn = [...stroke.points, ...(stroke.hover ? [stroke.hover] : [])].map(point => [point.lon, point.lat]);
      const pieces = !faceted ? [points]
        : closed ? (lens.activeRingPieces(drawn) || []).map(piece => piece.map(([x, y]) =>
          `${(x * plate.width).toFixed(1)},${(y * plate.height).toFixed(1)}`))
          : lens.activeLineRuns(drawn).map(run => run.map(at).filter(Boolean));
      svg.innerHTML = pieces.map(piece => (closed
        ? `<polygon points="${piece.join(' ')}" class="regions-draw-shape"></polygon>`
        : `<polyline points="${piece.join(' ')}" class="regions-draw-brush" style="stroke-width:${brushPx.toFixed(1)}px"></polyline>`)).join('');
      svg.classList.remove('hidden');
    }

    function hideCursor() {
      ui.cursorAt = null;
      node('regions-brush-cursor')?.classList.add('hidden');
    }

    function drawCursor(point) {
      const svg = node('regions-brush-cursor');
      const img = node('active-map-img');
      if (!svg || !img || !point || !ui.field || !wantsMap()) { hideCursor(); return; }
      ui.cursorAt = point;
      const plate = geometry()?.geoRectInLayout?.(img, context.currentGeoFrame?.() || null);
      const fraction = geometry()?.latLonToFraction?.(point.lat, point.lon);
      if (!plate || !fraction) { hideCursor(); return; }
      const degrees = ui.radiusKm / (Math.PI * ui.field.radiusKm / 180);
      const stretch = projection()?.lensKey?.() ? 1 : 1 / Math.max(0.15, Math.cos(point.lat * Math.PI / 180));
      geometry().fitPlateOverlay?.(svg, plate, state.mapZoom || 1);
      svg.setAttribute('viewBox', `0 0 ${plate.width.toFixed(2)} ${plate.height.toFixed(2)}`);
      svg.innerHTML = `<ellipse cx="${(fraction.x * plate.width).toFixed(2)}" cy="${(fraction.y * plate.height).toFixed(2)}" rx="${(degrees * stretch * plate.width / 360).toFixed(2)}" ry="${(degrees * plate.height / 180).toFixed(2)}"></ellipse>`;
      svg.classList.remove('hidden');
    }

    /* ---- markup --------------------------------------------------------- */

    function swatch(colour) {
      return `<span class="regions-swatch" style="background:${escape(colour)}" aria-hidden="true"></span>`;
    }

    function toolMarkup() {
      const tools = TOOLS.map(tool => `<button type="button" class="btn btn-ghost btn-sm" role="radio"
        aria-checked="${ui.tool === tool}" data-regions-action="tool" data-tool="${tool}">${escape(
        tool === 'lasso' ? t('Lasso') : tool === 'polygon' ? t('Polygon') : t('Brush'))}</button>`).join('');
      const brush = ui.tool === 'brush' ? `<label class="regions-brush">${escape(t('Brush size'))}
          <input id="regions-brush-size" type="range" min="${brushRange().min}" max="${brushRange().max}" step="${brushRange().step}" value="${ui.radiusKm}" data-regions-field="radius">
          <output for="regions-brush-size">${escape(kmText(ui.radiusKm))}</output></label>` : '';
      return `<div class="regions-shape" role="radiogroup" aria-label="${escape(t('How to draw'))}">${tools}</div>${brush}`;
    }

    function kindOptions(selected) {
      return KINDS.map(kind => `<option value="${kind}"${kind === selected ? ' selected' : ''}>${escape(kindLabel(kind))}</option>`).join('');
    }

    function biomeChoices() {
      return [
        ['ice_cap', t('Ice cap')],
        ['polar_desert', t('Polar desert')],
        ['tundra', t('Tundra')],
        ['alpine', t('Alpine zone')],
        ['taiga', t('Boreal forest')],
        ['cold_steppe', t('Cold steppe')],
        ['cold_desert', t('Cold desert')],
        ['temperate_forest', t('Temperate broadleaf forest')],
        ['temperate_rain', t('Temperate rainforest')],
        ['temperate_grass', t('Temperate grassland')],
        ['mediterranean', t('Mediterranean woodland')],
        ['hot_desert', t('Subtropical desert')],
        ['semi_arid', t('Semi-arid scrub')],
        ['savanna', t('Tropical savanna')],
        ['monsoon_forest', t('Monsoon forest')],
        ['tropical_rain', t('Tropical rainforest')],
        ['marsh', t('Marsh')],
        ['mangrove', t('Mangrove coast')],
        ['swamp', t('Swamp forest')],
        ['bog', t('Bog and fen')],
        ['salt_marsh', t('Salt marsh')],
        ['sand_dunes', t('Sand dune desert')],
        ['tall_grass_prairie', t('Tall-grass prairie')],
        ['short_grass_prairie', t('Short-grass prairie')],
        ['flooded_grassland', t('Flooded grassland')],
        ['montane_grassland', t('Montane grassland')],
      ];
    }

    function biomeOptions(selected) {
      const choice = selected || 'temperate_forest';
      return biomeChoices().map(([key, label]) =>
        `<option value="${key}"${key === choice ? ' selected' : ''}>${escape(label)}</option>`).join('');
    }

    function modeMarkup() {
      if (!ui.mode) return '';
      if (ui.pending) {
        const split = ui.mode === 'split';
        const draft = ui.draft;
        return `<div class="regions-mode" role="group" aria-label="${escape(split ? t('The part you cut off') : t('New region'))}">
          <label>${escape(t('Name'))} <input id="regions-new-name" type="text" maxlength="120" value="${escape(draft.name)}" autocomplete="off" data-regions-field="draft-name"></label>
          ${split ? '' : `<label>${escape(t('Kind'))} <select data-regions-field="draft-kind">${kindOptions(draft.kind)}</select></label>
          ${draft.kind === 'biome' ? `<label>${escape(t('Biome'))} <select data-regions-field="draft-biome">${biomeOptions(draft.biome)}</select></label>` : ''}
          <label class="regions-colour-field">${escape(t('Colour'))} <input type="color" value="${escape(draft.colour || '#d9a441')}" data-regions-field="draft-colour"></label>`}
          <div class="regions-row-buttons">
            <button type="button" class="btn btn-primary btn-sm" data-regions-action="save-new"${ui.busy ? ' disabled' : ''}>${escape(split ? t('Split it off') : t('Save the region'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-regions-action="redraw">${escape(t('Draw again'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-regions-action="cancel">${escape(t('Cancel'))}</button>
          </div></div>`;
      }
      const target = region(ui.selected);
      const heading = ui.mode === 'draw' ? t('Draw the new region on the map.')
        : ui.mode === 'split' ? t('Draw round the part of {name} to cut off.', { name: target?.name || '' })
          : ui.paint === 'add' ? t('Paint ground onto {name}.', { name: target?.name || '' })
            : t('Paint ground off {name}.', { name: target?.name || '' });
      const paintSwitch = ui.mode === 'paint' ? `<div class="regions-shape" role="radiogroup" aria-label="${escape(t('Add or take away'))}">
          <button type="button" class="btn btn-ghost btn-sm" role="radio" aria-checked="${ui.paint === 'add'}" data-regions-action="paint-mode" data-mode="add">${escape(t('Add ground'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" role="radio" aria-checked="${ui.paint === 'remove'}" data-regions-action="paint-mode" data-mode="remove">${escape(t('Take ground away'))}</button>
        </div>` : '';
      return `<div class="regions-mode" role="group" aria-label="${escape(t('Drawing on the map'))}">
        <p>${escape(heading)}</p>${paintSwitch}${toolMarkup()}
        <p class="side-note">${escape(modeHint())}</p>
        <div id="regions-keypad" class="regions-keypad" tabindex="0" role="application"
          aria-label="${escape(t('Draw with the keyboard'))}"
          aria-describedby="regions-keypad-hint"><span id="regions-keypad-hint">${escape(t('Draw with the keyboard: focus here, then the arrow keys move a cursor over the map (Shift for longer steps), Space sets a corner or puts the pen down and lifts it, Enter closes the shape and Escape stops.'))}</span></div>
        ${ui.stroke?.tool === 'polygon' ? `<button type="button" class="btn btn-ghost btn-sm" data-regions-action="close-polygon">${escape(t('Close the shape'))}</button>` : ''}
        <button type="button" class="btn btn-primary btn-sm" data-regions-action="cancel">${escape(ui.mode === 'paint' ? t('Done painting') : t('Stop drawing'))}</button></div>`;
    }

    function mergeOptions(row) {
      const pool = isOwn(row.id) ? own() : natural().filter(other => !other.hidden && !other.merged_into);
      return pool.filter(other => other.id !== row.id)
        .map(other => `<option value="${escape(other.id)}">${escape(other.name)}</option>`).join('');
    }

    function sharedButtons(row) {
      const merges = mergeOptions(row);
      return `<div class="regions-row-buttons">
          <button type="button" class="btn btn-ghost btn-sm" data-regions-action="paint" data-mode="add" data-id="${escape(row.id)}">${escape(t('Add ground'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-regions-action="paint" data-mode="remove" data-id="${escape(row.id)}">${escape(t('Take ground away'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-regions-action="split" data-id="${escape(row.id)}">${escape(t('Split'))}</button>
        </div>
        ${merges ? `<div class="regions-row-buttons"><label class="regions-merge">${escape(t('Merge into'))}
          <select data-regions-field="merge" data-id="${escape(row.id)}">${merges}</select></label>
          <button type="button" class="btn btn-ghost btn-sm" data-regions-action="merge" data-id="${escape(row.id)}"${ui.busy ? ' disabled' : ''}>${escape(t('Merge'))}</button></div>` : ''}
        <div class="regions-row-buttons">
          <button type="button" class="btn btn-ghost btn-sm" data-regions-action="show" data-id="${escape(row.id)}">${escape(t('Show on the map'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-regions-action="dossier" data-id="${escape(row.id)}">${escape(t('Open its page'))}</button>
        </div>`;
    }

    function ownRowMarkup(row) {
      const selected = row.id === ui.selected;
      const share = Number(row.land_share);
      const sub = `${kindLabel(row.kind)} · ${areaText(row.area_km2)}${Number.isFinite(share) && share < 0.995
        ? ` · ${t('{share}% land', { share: Math.round(share * 100) })}` : ''}${row.elsewhere
        ? ` · ${t('not on this map')}` : ''}`;
      return `<li class="regions-row${selected ? ' is-selected' : ''}">
        <button type="button" class="regions-row-main" data-regions-action="select" data-id="${escape(row.id)}" aria-expanded="${selected}">
          ${swatch(row.colour || '#d9a441')}
          <span class="regions-name"><strong>${escape(row.name)}</strong><small>${escape(sub)}</small></span>
        </button>
        ${selected ? `<div class="regions-row-actions">
          <label>${escape(t('Name'))} <span class="regions-inline"><input type="text" maxlength="120" value="${escape(row.name)}" data-regions-field="name" data-id="${escape(row.id)}" aria-label="${escape(t('Name of {name}', { name: row.name }))}">
            <button type="button" class="btn btn-ghost btn-sm" data-regions-action="rename" data-id="${escape(row.id)}">${escape(t('Rename'))}</button></span></label>
          ${row.kind === 'natural' ? '' : `<label>${escape(t('Kind'))} <select data-regions-field="kind" data-id="${escape(row.id)}">${kindOptions(row.kind)}</select></label>`}
          ${row.kind === 'biome' ? `<label>${escape(t('Biome'))} <select data-regions-field="biome" data-id="${escape(row.id)}">${biomeOptions(row.biome)}</select></label>` : ''}
          <div class="regions-row-buttons">
            <label class="regions-colour-field">${escape(t('Colour'))} <input type="color" value="${escape(row.colour || '#d9a441')}" data-regions-field="colour" data-id="${escape(row.id)}" aria-label="${escape(t('Colour of {name}', { name: row.name }))}"></label>
            <label class="regions-check"><input type="checkbox" data-regions-field="plate" data-id="${escape(row.id)}"${row.plate ? ' checked' : ''}> ${escape(t('Give it an atlas plate'))}</label>
          </div>
          <label>${escape(t('Notes'))} <textarea rows="3" maxlength="4000" data-regions-field="notes" data-id="${escape(row.id)}">${escape(row.notes || '')}</textarea></label>
          ${sharedButtons(row)}
          <div class="regions-row-buttons">
            <button type="button" class="btn btn-ghost btn-sm regions-danger" data-regions-action="delete" data-id="${escape(row.id)}">${escape(t('Delete'))}</button>
          </div>
        </div>` : ''}
      </li>`;
    }

    function naturalStatus(row) {
      if (row.merged_into) return t('merged into {name}', { name: region(row.merged_into)?.name || row.merged_into });
      if (row.hidden) return t('hidden');
      if (row.edited) return t('edited');
      return '';
    }

    function naturalRowMarkup(row) {
      const selected = row.id === ui.selected;
      const status = naturalStatus(row);
      const changed = row.edited || row.hidden || row.merged_into;
      return `<li class="regions-row${selected ? ' is-selected' : ''}">
        <button type="button" class="regions-row-main" data-regions-action="select" data-id="${escape(row.id)}" aria-expanded="${selected}">
          <span class="regions-name"><strong>${escape(row.name)}</strong><small>${escape(`${row.label || t('natural region')} · ${areaText(row.area_km2)}`)}</small></span>
          ${status ? `<span class="regions-status-tag">${escape(status)}</span>` : ''}
        </button>
        ${selected ? `<div class="regions-row-actions">
          <label>${escape(t('Name'))} <span class="regions-inline"><input type="text" maxlength="120" value="${escape(row.name)}" data-regions-field="name" data-id="${escape(row.id)}" aria-label="${escape(t('Name of {name}', { name: row.name }))}">
            <button type="button" class="btn btn-ghost btn-sm" data-regions-action="rename" data-id="${escape(row.id)}">${escape(t('Rename'))}</button></span></label>
          ${row.merged_into ? '' : sharedButtons(row)}
          <div class="regions-row-buttons">
            <button type="button" class="btn btn-ghost btn-sm" data-regions-action="${row.hidden ? 'unhide' : 'hide'}" data-id="${escape(row.id)}">${escape(row.hidden ? t('Show it again') : t('Hide it'))}</button>
            ${changed ? `<button type="button" class="btn btn-ghost btn-sm" data-regions-action="reset" data-id="${escape(row.id)}">${escape(t('Put back as the world made it'))}</button>` : ''}
          </div>
        </div>` : ''}
      </li>`;
    }

    function listMarkup() {
      const filter = ui.filter.trim().toLowerCase();
      const match = row => !filter || String(row.name).toLowerCase().includes(filter)
        || String(row.label || '').toLowerCase().includes(filter);
      const mine = own().filter(match);
      const theirs = natural().filter(match);
      const search = own().length + natural().length > 8
        ? `<input type="search" class="regions-filter" data-regions-field="filter" value="${escape(ui.filter)}" placeholder="${escape(t('Find a region'))}" aria-label="${escape(t('Find a region'))}">` : '';
      const ownList = own().length
        ? `<ul class="regions-list" aria-label="${escape(t('Your regions'))}">${mine.map(ownRowMarkup).join('')}</ul>`
        : `<div class="panel-empty"><strong>${escape(t('No regions of your own yet'))}</strong>
            <p>${escape(t('Choose Draw a region, pick a lasso, a polygon or a brush, and draw it on the map: a West Coast, an old kingdom’s bounds, the lands a people calls home. Name it and it is saved at once.'))}</p></div>`;
      const waiting = Number(ui.data?.waiting) || 0;
      return `${search}
        <section class="regions-section" aria-label="${escape(t('Your regions'))}">
          <h4>${escape(t('Your regions'))}</h4>${ownList}
        </section>
        <section class="regions-section" aria-label="${escape(t('Natural regions'))}">
          <details class="regions-natural"${ui.showNatural || filter ? ' open' : ''} data-regions-natural>
            <summary>${escape(t('Natural regions ({count})', { count: natural().length }))}</summary>
            <p class="side-note">${escape(t('The regions the ground makes. Your changes to them are kept on top of the world, and a rebuild keeps them.'))}</p>
            ${theirs.length ? `<ul class="regions-list" aria-label="${escape(t('Natural regions'))}">${theirs.map(naturalRowMarkup).join('')}</ul>` : ''}
          </details>
          ${waiting ? `<p class="regions-warning" role="note">${escape(waiting === 1
            ? t('1 edit waits for a natural region this world no longer has.')
            : t('{count} edits wait for natural regions this world no longer has.', { count: waiting }))}
            <button type="button" class="btn btn-ghost btn-sm" data-regions-action="forget">${escape(t('Drop them'))}</button></p>` : ''}
        </section>`;
    }

    function render() {
      const host = body();
      if (!host) return;
      const keep = globalThis.AtlasHelpers?.keepFocus;
      if (keep) keep(host, () => draw(host));
      else draw(host);
    }

    function draw(host) {
      if (!worldId()) {
        host.innerHTML = `<p class="side-note">${escape(t('Open a saved world to draw its regions.'))}</p>`;
        syncButtons();
        return;
      }
      if (ui.error && !ui.data) {
        host.innerHTML = `<p class="side-note">${escape(ui.error)}</p>
          <button type="button" class="btn btn-ghost btn-sm" data-regions-action="reload">${escape(t('Try again'))}</button>`;
        syncButtons();
        return;
      }
      if (!ui.data) {
        host.innerHTML = `<p class="side-note">${escape(t('Reading this world’s regions…'))}</p>`;
        syncButtons();
        return;
      }
      host.innerHTML = `<p class="regions-explainer">${escape(t('Regions of your own sit over the natural ones and need not follow the ground: they may cross realms, coasts and each other. Every change is saved at once; nothing is simulated.'))}</p>
        <div class="regions-tools">
          <button type="button" class="btn btn-primary btn-sm" data-regions-action="draw"${ui.busy ? ' disabled' : ''}>${escape(t('Draw a region'))}</button>
        </div>
        ${modeMarkup()}
        ${listMarkup()}`;
      syncButtons();
      scheduleOverlay();
    }

    function syncButtons() {
      node('btn-regions')?.setAttribute?.('aria-pressed', String(isOpen()));
      const line = node('regions-status');
      if (line && line.textContent !== ui.status) line.textContent = ui.status;
    }

    /* ---- events --------------------------------------------------------- */

    function fieldValue(field, id) {
      return panel()?.querySelector?.(`[data-regions-field="${field}"][data-id="${id}"]`)?.value;
    }

    function onClick(event) {
      const control = event.target?.closest?.('[data-regions-action]');
      if (!control || !panel()?.contains(control) || control.disabled) return;
      const action = control.dataset.regionsAction;
      const id = control.dataset.id || null;
      if (action === 'select') {
        ui.selected = ui.selected === id ? null : id;
        if (ui.mode && !ui.pending) endMode();
        render();
      } else if (action === 'draw') {
        ui.draft = { name: '', kind: 'cultural', colour: '' };
        startDraw('draw');
      } else if (action === 'tool') {
        ui.tool = TOOLS.includes(control.dataset.tool) ? control.dataset.tool : 'lasso';
        ui.stroke = null;
        hideCursor();
        setStatus(modeHint());
        render();
      } else if (action === 'paint') {
        ui.selected = id;
        startDraw('paint', { paint: control.dataset.mode === 'remove' ? 'remove' : 'add' });
      } else if (action === 'paint-mode') {
        ui.paint = control.dataset.mode === 'remove' ? 'remove' : 'add';
        render();
      } else if (action === 'split') {
        ui.selected = id;
        ui.draft = { name: '', kind: 'cultural', colour: '' };
        startDraw('split');
      } else if (action === 'close-polygon') finishStroke();
      else if (action === 'save-new') saveNew();
      else if (action === 'redraw') { ui.pending = null; setStatus(modeHint()); render(); scheduleOverlay(); }
      else if (action === 'cancel') { endMode(); setStatus(''); render(); }
      else if (action === 'rename') rename(id, fieldValue('name', id));
      else if (action === 'merge') {
        const into = fieldValue('merge', id);
        if (into) send({ action: 'merge', id, into });
      } else if (action === 'delete') {
        const row = region(id);
        if (row && win.confirm?.(t('Delete {name}? This cannot be undone.', { name: row.name })) !== false) {
          send({ action: 'delete', id });
        }
      } else if (action === 'hide') send({ action: 'hide', id });
      else if (action === 'unhide') send({ action: 'show', id });
      else if (action === 'reset') send({ action: 'reset', id });
      else if (action === 'forget') send({ action: 'forget' });
      else if (action === 'show') {
        const row = region(id);
        const at = row?.anchor || row?.centroid;
        const maps = closer();
        const frame = maps?.frame?.();
        const fraction = at && frame ? win.AtlasLaea?.toFraction?.(frame, at.latitude_deg, at.longitude_deg) : null;
        if (fraction && maps.flyTo) maps.flyTo(fraction.fx, fraction.fy);
        else if (at) context.focusMap?.(at.latitude_deg, at.longitude_deg, row.name);
      } else if (action === 'dossier') {
        // On a finer map, that map's own card of the region.
        const maps = closer();
        if (maps?.openCard && !region(id)?.elsewhere) maps.openCard(id);
        else context.openDossier?.(`lands:${id}`);
      }
      else if (action === 'reload') load({ force: true });
    }

    async function rename(id, value) {
      const name = String(value || '').trim();
      const row = region(id);
      if (!row || !name || name === row.name) return;
      if (isOwn(id)) {
        await send({ action: 'update', id, name });
        return;
      }
      // A natural region's name is canon: the same durable rename the
      // Lands pages make (lore-editor.js renameEntity).
      ui.busy = true;
      render();
      try {
        const done = await context.renameRegion?.(id, name, row.name);
        if (done === false) throw new Error(t('The name could not be saved.'));
        setStatus(t('Renamed {old} to {name}.', { old: row.name, name }));
        context.regionsChanged?.();
      } catch (error) {
        setStatus(error.message || t('The name could not be saved.'));
      } finally {
        ui.busy = false;
        await load({ force: true });
      }
    }

    async function saveNew() {
      const pending = ui.pending;
      if (!pending) return;
      const name = String(node('regions-new-name')?.value || ui.draft.name || '').trim();
      if (!name) {
        setStatus(t('Give the region a name.'));
        node('regions-new-name')?.focus?.();
        return;
      }
      const done = ui.mode === 'split'
        ? await send({ action: 'split', id: ui.selected, shape: pending.shape, name })
        : await send({
          action: 'create', name, kind: ui.draft.kind, colour: ui.draft.colour || undefined, shape: pending.shape,
          ...(ui.draft.kind === 'biome' ? { biome: ui.draft.biome || 'temperate_forest' } : {}),
        });
      if (done) {
        endMode();
        render();
      }
    }

    function onInput(event) {
      const field = event.target?.dataset?.regionsField;
      if (!field || !panel()?.contains(event.target)) return;
      if (field === 'radius') {
        const range = brushRange();
        ui.radiusKm = Math.max(range.min, Math.min(range.max, Number(event.target.value) || range.min));
        const output = event.target.parentElement?.querySelector?.('output');
        if (output) output.textContent = kmText(ui.radiusKm);
        if (ui.cursorAt) drawCursor(ui.cursorAt);
      } else if (field === 'filter') {
        ui.filter = String(event.target.value || '');
        render();
      } else if (field === 'draft-name') ui.draft.name = String(event.target.value || '');
    }

    function onChange(event) {
      const field = event.target?.dataset?.regionsField;
      if (!field || !panel()?.contains(event.target)) return;
      const id = event.target.dataset.id;
      if (field === 'draft-kind') {
        ui.draft.kind = event.target.value;
        if (ui.draft.kind === 'biome' && !ui.draft.biome) ui.draft.biome = 'temperate_forest';
        render();
      } else if (field === 'draft-biome') ui.draft.biome = event.target.value;
      else if (field === 'draft-colour') ui.draft.colour = event.target.value;
      else if (field === 'kind') {
        const kind = event.target.value;
        send({
          action: 'update', id, kind,
          ...(kind === 'biome' ? { biome: region(id)?.biome || 'temperate_forest' } : {}),
        });
      } else if (field === 'biome') send({ action: 'update', id, biome: event.target.value });
      else if (field === 'colour') send({ action: 'update', id, colour: event.target.value });
      else if (field === 'plate') send({ action: 'update', id, plate: Boolean(event.target.checked) });
      else if (field === 'notes') send({ action: 'update', id, notes: String(event.target.value || '') });
    }

    function onKeyInPanel(event) {
      if (event.key !== 'Enter') return;
      if (event.target?.id === 'regions-new-name') {
        event.preventDefault();
        saveNew();
      } else if (event.target?.dataset?.regionsField === 'name') {
        event.preventDefault();
        rename(event.target.dataset.id, event.target.value);
      }
    }

    function onToggle(event) {
      if (event.target?.matches?.('[data-regions-natural]')) ui.showNatural = event.target.open;
    }

    function open() {
      const host = panel();
      if (!host) return;
      context.claimPanel?.('regions-panel');
      host.classList.remove('hidden');
      syncButtons();
      render();
      load();
      if (!watch) {
        // Another world, or one rebuilt: read the regions again.
        let seen = state.activeWorldData?.active_revision;
        watch = win.setInterval(() => {
          if (!isOpen()) return;
          const now = state.activeWorldData?.active_revision;
          if (ui.world !== worldId() || ui.map !== mapRef() || now !== seen) {
            seen = now;
            load({ force: true });
          }
        }, 1500);
      }
    }

    function close() {
      endMode();
      panel()?.classList.add('hidden');
      if (watch) { win.clearInterval(watch); watch = 0; }
      syncButtons();
      scheduleOverlay();
    }

    function toggle() {
      if (isOpen()) close(); else open();
    }

    function init() {
      if (initialized) return controller;
      const host = panel();
      if (!host) return controller;
      initialized = true;
      listen(node('btn-regions'), 'click', toggle);
      listen(node('btn-close-regions'), 'click', close);
      listen(host, 'click', onClick);
      listen(host, 'input', onInput);
      listen(host, 'change', onChange);
      listen(host, 'keydown', onKeyInPanel);
      listen(host, 'toggle', onToggle, true);
      // The map swallows presses for panning; the panel keeps its own.
      ['pointerdown', 'mousedown', 'wheel', 'dblclick'].forEach(type => {
        listen(host, type, event => event.stopPropagation());
      });
      const container = node('map-container');
      listen(container, 'pointerdown', onPointerDown, true);
      listen(container, 'click', onClickCapture, true);
      listen(container, 'dblclick', onDoubleClick, true);
      listen(win, 'pointermove', onPointerMove);
      listen(win, 'pointerup', onPointerUp);
      listen(win, 'pointercancel', onPointerUp);
      listen(doc, 'keydown', onKey, true);
      listen(doc, 'cartovox:map-turned', scheduleOverlay);
      // A finer map opened or closed (continent-maps.js): the panel reads
      // the regions on the map now showing and draws there.
      listen(doc, 'cartovox:own-map', () => {
        onCloser = null;
        tint = { key: '', canvas: null };
        if (ui.mode) endMode();
        if (isOpen()) load({ force: true });
        scheduleOverlay();
      });
      listen(doc, 'cartovox:map-moved', () => { if (ui.cursorAt) drawCursor(ui.cursorAt); scheduleOverlay(); });
      listen(win, 'resize', scheduleOverlay);
      listen(node('active-map-img'), 'load', scheduleOverlay);
      return controller;
    }

    function dispose() {
      for (const [target, type, handler, options] of listeners.splice(0)) {
        target.removeEventListener?.(type, handler, options);
      }
      if (watch) { win.clearInterval(watch); watch = 0; }
      initialized = false;
    }

    const controller = {
      init, dispose, open, close, toggle, render, load, isOpen, sync: scheduleOverlay,
      select: id => { ui.selected = id || null; render(); },
      state: () => ({ ...ui, field: undefined }),
    };
    return controller;
  }

  return { create, parseField, shapeOf, thin, hexToRgb, bit, KINDS, TOOLS };
}));
