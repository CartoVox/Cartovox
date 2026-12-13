/* CartoVox map aid: True size.

   "toggle a draggable, true-spherical equal-area silhouette of Europe,
   Britain, Japan, the Mediterranean, USA, Australia, India, France, Italy,
   or Texas directly on your World, Continent, or Region map ... so authors
   immediately feel the real scale of their kingdoms and voyages" (owner
   idea, 26 November 2026).

   The outlines are our own coarse tracings (web/assets/reference/
   true-size-shapes.json says how they were made). A shape is carried to
   where the author drags it without changing its size on the ground: each
   point is laid flat on Earth's sphere about the shape's own middle by a
   Lambert azimuthal equal-area plane, in kilometres, turned by the
   author's bearing, and lifted off the same plane about the new middle on
   this world's sphere. On an Earth-sized world that is exactly the
   great-circle move of every point; on a smaller planet the same
   kilometres cover more of its sphere, so Britain looks bigger, as it
   would. Areas are kept exactly: both planes are equal-area. A flat
   world's sheet is a plane already, so the kilometres are laid on it.

   The placed outline is drawn through whatever the map is drawn in: the
   World map's active projection (map-projection.js, through map-geometry.js
   latLonToFraction, split at its seams), or a continent's, region's or
   disc's own frame (continent-maps.js setToolLayer, which projects the
   globe's degrees through that frame). Nothing is saved: it is a
   comparison held over the map, as the grid is.

   Loads with the World workspace (index.html, data-workspace-asset). */
(function attachAtlasTrueSize(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTrueSize = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function trueSizeModule() {
  'use strict';

  const EARTH_KM = 6371.0088;
  const DATA_URL = 'assets/reference/true-size-shapes.json';
  const RAD = Math.PI / 180;
  /* Edges are walked in steps no longer than this on Earth before they are
     moved, so a shape bends with the map's projection. */
  const STEP_DEG = 0.5;
  /* The turn handle stands this far past the shape's farthest point. */
  const HANDLE_REACH = 1.18;
  /* The inks the silhouette is drawn in: map content, over sea and land. */
  const FILL = 'rgba(255, 107, 107, 0.26)';
  const LINE = '#ff6b6b';
  const HALO = 'rgba(12, 14, 20, 0.85)';
  // A figure as the reader's language writes it (web/formatting.js).
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);

  function wrapLon(lon) {
    return ((((Number(lon) + 180) % 360) + 360) % 360) - 180;
  }

  function toVector(lon, lat) {
    const phi = lat * RAD;
    const lambda = lon * RAD;
    return [Math.cos(phi) * Math.cos(lambda), Math.cos(phi) * Math.sin(lambda), Math.sin(phi)];
  }

  function fromVector([x, y, z]) {
    const length = Math.hypot(x, y, z) || 1;
    return { lon: Math.atan2(y, x) / RAD, lat: Math.asin(Math.max(-1, Math.min(1, z / length))) / RAD };
  }

  /* A shape's middle: the mean of its points on the sphere, each weighted
     by the edges either side of it, so a coast traced in many short steps
     does not pull the middle towards itself. */
  function centroid(rings) {
    const sum = [0, 0, 0];
    for (const ring of rings || []) {
      ring.forEach(([lon, lat], index) => {
        const before = ring[(index + ring.length - 1) % ring.length];
        const after = ring[(index + 1) % ring.length];
        const weight = Math.hypot(after[0] - before[0], after[1] - before[1]) || 1e-6;
        const v = toVector(lon, lat);
        for (let k = 0; k < 3; k += 1) sum[k] += v[k] * weight;
      });
    }
    return fromVector(sum);
  }

  /* Lambert azimuthal equal-area about `centre`, on a unit sphere: [x, y],
     y to the north. */
  function laeaForward(centre, lon, lat) {
    const phi1 = centre.lat * RAD;
    const phi = lat * RAD;
    const dl = (lon - centre.lon) * RAD;
    const cosC = Math.sin(phi1) * Math.sin(phi) + Math.cos(phi1) * Math.cos(phi) * Math.cos(dl);
    const k = Math.sqrt(2 / Math.max(1e-12, 1 + cosC));
    return [k * Math.cos(phi) * Math.sin(dl),
      k * (Math.cos(phi1) * Math.sin(phi) - Math.sin(phi1) * Math.cos(phi) * Math.cos(dl))];
  }

  /* Back off the plane about `centre`. A point past the plane's rim (two
     radii out: the far pole) is held at the rim. */
  function laeaInverse(centre, x, y) {
    const rho = Math.min(2, Math.hypot(x, y));
    if (rho < 1e-12) return { lon: centre.lon, lat: centre.lat };
    const c = 2 * Math.asin(rho / 2);
    const phi1 = centre.lat * RAD;
    const sinPhi = Math.cos(c) * Math.sin(phi1) + (y * Math.sin(c) * Math.cos(phi1)) / rho;
    const lat = Math.asin(Math.max(-1, Math.min(1, sinPhi))) / RAD;
    const lon = centre.lon + Math.atan2(x * Math.sin(c),
      rho * Math.cos(phi1) * Math.cos(c) - y * Math.sin(phi1) * Math.sin(c)) / RAD;
    return { lon: wrapLon(lon), lat };
  }

  /* A ring walked in steps of at most `step` degrees. */
  function densify(ring, step = STEP_DEG) {
    const out = [];
    ring.forEach(([lon, lat], index) => {
      const [nextLon, nextLat] = ring[(index + 1) % ring.length];
      const span = Math.max(Math.abs(nextLon - lon), Math.abs(nextLat - lat));
      const count = Math.max(1, Math.ceil(span / step));
      for (let k = 0; k < count; k += 1) {
        out.push([lon + (nextLon - lon) * k / count, lat + (nextLat - lat) * k / count]);
      }
    });
    return out;
  }

  /* A ring's area on a sphere of `radiusKm` (the signed sum over edges,
     map-geometry.js sphericalPolygonAreaKm2), whichever way it winds. */
  function ringAreaKm2(ring, radiusKm) {
    let sum = 0;
    ring.forEach(([lon, lat], index) => {
      const [nextLon, nextLat] = ring[(index + 1) % ring.length];
      let dl = (nextLon - lon) * RAD;
      if (dl > Math.PI) dl -= 2 * Math.PI;
      if (dl < -Math.PI) dl += 2 * Math.PI;
      sum += dl * (2 + Math.sin(lat * RAD) + Math.sin(nextLat * RAD));
    });
    return Math.abs(sum) * radiusKm * radiusKm / 2;
  }

  /* A shape ready to move: its rings walked fine, each point as km east
     and north of its own middle on Earth's equal-area plane, and how far
     its farthest point lies from that middle. */
  function prepare(shape, earthKm = EARTH_KM) {
    const home = centroid(shape.rings);
    let reach = 0;
    const rings = shape.rings.map(ring => densify(ring).map(([lon, lat]) => {
      const [x, y] = laeaForward(home, lon, lat);
      const km = [x * earthKm, y * earthKm];
      reach = Math.max(reach, Math.hypot(km[0], km[1]));
      return km;
    }));
    const drawnKm2 = shape.rings.reduce((sum, ring) => sum + ringAreaKm2(densify(ring), earthKm), 0);
    return { id: shape.id, name: shape.name, areaKm2: Number(shape.area_km2) || drawnKm2, drawnKm2, home, rings, reachKm: reach };
  }

  /* A prepared shape laid down at `centre` ({lon, lat}) turned clockwise
     by `bearing` degrees, on a sphere of `radiusKm`: its rings in degrees.
     `flat` ({width_km, height_km}) lays it on a flat world's sheet instead,
     whose frame degrees are kilometres scaled. */
  function place(prepared, { centre, bearing = 0, radiusKm = EARTH_KM, flat = null }) {
    const turn = Number(bearing) * RAD;
    const cos = Math.cos(turn);
    const sin = Math.sin(turn);
    const turned = ([x, y]) => [x * cos + y * sin, -x * sin + y * cos];
    if (flat) {
      const width = Number(flat.width_km);
      const height = Number(flat.height_km);
      const middle = [(centre.lon + 180) / 360 * width - width / 2, centre.lat / 90 * (height / 2)];
      return prepared.rings.map(ring => ring.map(point => {
        const [x, y] = turned(point);
        const east = middle[0] + x;
        const north = middle[1] + y;
        return [(east + width / 2) / width * 360 - 180, Math.max(-90, Math.min(90, north / (height / 2) * 90))];
      }));
    }
    const radius = Number(radiusKm) > 0 ? Number(radiusKm) : EARTH_KM;
    return prepared.rings.map(ring => ring.map(point => {
      const [x, y] = turned(point);
      const at = laeaInverse(centre, x / radius, y / radius);
      return [at.lon, at.lat];
    }));
  }

  /* Where the turn handle stands: past the shape's farthest point along
     its bearing, on the world's sphere (or the flat sheet). */
  function handlePoint(prepared, { centre, bearing = 0, radiusKm = EARTH_KM, flat = null }) {
    const distance = prepared.reachKm * HANDLE_REACH;
    const [ring] = place({ rings: [[[0, distance]]] },
      { centre, bearing, radiusKm, flat });
    return { lon: ring[0][0], lat: ring[0][1] };
  }

  /* The point `point` moved by the turn of the sphere that takes `from`
     to `to` (both {lon, lat}): a drag carries the shape's middle with the
     pointer as the globe would turn under it. */
  function carry(point, from, to) {
    const a = toVector(from.lon, from.lat);
    const b = toVector(to.lon, to.lat);
    const p = toVector(point.lon, point.lat);
    const axis = [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
    const sinAngle = Math.hypot(...axis);
    const cosAngle = a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    if (sinAngle < 1e-12) return { lon: point.lon, lat: point.lat };
    const k = axis.map(value => value / sinAngle);
    const kp = [k[1] * p[2] - k[2] * p[1], k[2] * p[0] - k[0] * p[2], k[0] * p[1] - k[1] * p[0]];
    const kDotP = k[0] * p[0] + k[1] * p[1] + k[2] * p[2];
    const turned = [0, 1, 2].map(i => p[i] * cosAngle + kp[i] * sinAngle + k[i] * kDotP * (1 - cosAngle));
    const at = fromVector(turned);
    return { lon: wrapLon(at.lon), lat: at.lat };
  }

  /* A flat sheet's drag: the middle moves by the pointer's step, in frame
     degrees, held on the sheet. */
  function slide(point, from, to) {
    return {
      lon: wrapLon(point.lon + (to.lon - from.lon)),
      lat: Math.max(-90, Math.min(90, point.lat + (to.lat - from.lat))),
    };
  }

  /* Compass bearing from `from` to `to`, degrees clockwise from north. */
  function bearingTo(from, to, flat = null) {
    if (flat) {
      const east = (wrapLon(to.lon - from.lon)) / 360 * Number(flat.width_km);
      const north = (to.lat - from.lat) / 90 * (Number(flat.height_km) / 2);
      return (Math.atan2(east, north) / RAD + 360) % 360;
    }
    const phi1 = from.lat * RAD;
    const phi2 = to.lat * RAD;
    const dl = wrapLon(to.lon - from.lon) * RAD;
    const east = Math.sin(dl) * Math.cos(phi2);
    const north = Math.cos(phi1) * Math.sin(phi2) - Math.sin(phi1) * Math.cos(phi2) * Math.cos(dl);
    return (Math.atan2(east, north) / RAD + 360) % 360;
  }

  /* Whether (x, y) lies inside any of `polygons` (lists of [x, y]),
     counted even-odd so a lake in a shape would be a hole. */
  function inside(x, y, polygons) {
    let hit = false;
    for (const polygon of polygons) {
      for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i, i += 1) {
        const [xi, yi] = polygon[i];
        const [xj, yj] = polygon[j];
        if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi || 1e-12) + xi) hit = !hit;
      }
    }
    return hit;
  }

  /* A placed ring on the World map's sheet, as what to fill and what to
     stroke, each a list of [x, y] sheet fractions. `lens` is the active
     projection (map-projection.js) or null for the plain sheet;
     `toFraction(lon, lat)` the sheet's own. A ring the sheet cuts is
     stroked in its pieces and filled where the cut can be closed: on a
     flat sheet by drawing it again one sheet-width over (the seam is a
     meridian), on a butterfly or icosahedron in its faces' pieces. */
  function sheetPieces(ring, lens, toFraction, split) {
    const facePieces = lens?.isActive?.() ? lens.activeRingPieces?.(ring) : null;
    const points = ring.map(([lon, lat]) => {
      const f = toFraction(lon, lat);
      return f && Number.isFinite(f.x) && Number.isFinite(f.y) ? [f.x, f.y] : null;
    });
    const lines = (split ? split(ring.concat([ring[0]]).map(([lon, lat]) => ({ lon, lat }))) : [ring])
      .map(run => run.map(point => {
        const f = toFraction(point.lon ?? point[0], point.lat ?? point[1]);
        return f && Number.isFinite(f.x) && Number.isFinite(f.y) ? [f.x, f.y] : null;
      }).filter(Boolean)).filter(run => run.length > 1);
    if (facePieces) return { fills: facePieces.filter(piece => piece.length >= 3), lines };
    if (points.some(point => !point)) return { fills: [], lines };
    const flat = !lens?.isActive?.() || lens.canTurn?.();
    if (lines.length <= 1 && !flat) return { fills: [points], lines };
    if (!flat) return { fills: [], lines };
    // A flat sheet's seam is one meridian: the ring unwrapped across it and
    // drawn twice, a sheet apart, fills both sides of the cut. A ring round
    // a pole comes back a whole sheet over and has no inside to fill.
    const unwrapped = [points[0]];
    for (let index = 1; index < points.length; index += 1) {
      const [x, y] = points[index];
      const previous = unwrapped[index - 1][0];
      unwrapped.push([x + Math.round(previous - x), y]);
    }
    if (Math.round(unwrapped[unwrapped.length - 1][0] - unwrapped[0][0]) !== 0) return { fills: [], lines };
    const fills = [unwrapped];
    const xs = unwrapped.map(([x]) => x);
    if (Math.min(...xs) < 0) fills.push(unwrapped.map(([x, y]) => [x + 1, y]));
    if (Math.max(...xs) > 1) fills.push(unwrapped.map(([x, y]) => [x - 1, y]));
    return { fills, lines };
  }

  /* "551,695 km²", the figure rounded to three significant figures above
     a million. */
  function areaText(km2) {
    const value = Number(km2) || 0;
    const shown = value >= 1e6 ? Math.round(value / 1e4) * 1e4 : Math.round(value);
    return `${localeNumber(shown, { maximumFractionDigits: 0 })} km²`;
  }

  /* The share of a world's whole surface a shape covers, in words. */
  function shareOfWorld(km2, radiusKm, flat = null) {
    const surface = flat ? Number(flat.width_km) * Number(flat.height_km)
      : 4 * Math.PI * Number(radiusKm) * Number(radiusKm);
    return surface > 0 ? Number(km2) / surface : 0;
  }

  function create({ doc, win }) {
    const el = id => doc.getElementById(id);
    const t = (key, values = {}) => win.AtlasInterfaceLanguage?.t?.(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const appState = () => globalThis.AtlasHelpers?.appState?.() || win.AtlasEditorBridge?.state || win.state || {};
    const geometry = () => win.AtlasMapGeometry || null;
    const lens = () => win.AtlasMapProjection || null;
    const closer = () => {
      const maps = win.AtlasContinentMaps?.instance;
      return maps?.isOpen?.() && maps.current?.() ? maps : null;
    };
    const state = {
      on: false, shapes: null, loading: null, chosen: 'britain', centre: null, bearing: 0,
      prepared: new Map(), drag: null, frame: 0, card: null, nodes: {}, svg: null, error: '',
    };
    let started = false;

    function make(tag, className, attrs = {}) {
      const node = doc.createElement(tag);
      if (className) node.className = className;
      for (const [key, value] of Object.entries(attrs)) {
        if (value == null) continue;
        if (key === 'text') node.textContent = value; else node.setAttribute(key, value);
      }
      return node;
    }

    function load() {
      if (state.shapes) return Promise.resolve(state.shapes);
      if (!state.loading) {
        state.loading = win.fetch(DATA_URL).then(response => {
          if (!response.ok) throw new Error(String(response.status));
          return response.json();
        }).then(body => {
          state.shapes = (body.shapes || []).filter(row => row && row.id && Array.isArray(row.rings));
          return state.shapes;
        }).catch(error => {
          state.loading = null;
          throw error;
        });
      }
      return state.loading;
    }

    function shape() {
      const row = (state.shapes || []).find(item => item.id === state.chosen) || (state.shapes || [])[0];
      if (!row) return null;
      if (!state.prepared.has(row.id)) state.prepared.set(row.id, prepare(row));
      return state.prepared.get(row.id);
    }

    /* The sphere the shape is laid on: the world's, or a disc's hidden
       globe's while a disc's own map is open. */
    function radiusKm() {
      const disc = closer()?.current?.()?.disc;
      if (disc && Number(disc.globe_radius_km) > 0) return Number(disc.globe_radius_km);
      const world = appState().activeWorldData || {};
      const found = [world.planet_radius_km, world.manifest?.resolved_config?.radius_km, world.summary?.planet?.radius_km]
        .map(Number).find(value => Number.isFinite(value) && value > 0);
      return found || EARTH_KM;
    }

    /* The flat sheet the shape is laid on, in km, on the World map and on
       a continent or region map alike (map-geometry.js groundSheet); null
       on a globe or a disc, where it is laid on the sphere. */
    function flatSheet() {
      return geometry()?.groundSheet?.() || null;
    }

    function layout() {
      return { centre: state.centre, bearing: state.bearing, radiusKm: radiusKm(), flat: flatSheet() };
    }

    /* ---------------------------------------------------------------- card */
    function ensureCard() {
      if (state.card) return state.card;
      const host = el('map-viewport');
      if (!host) return null;
      const card = make('div', 'map-grid-card true-size-card', { id: 'true-size-card', role: 'group',
        'aria-label': t('True size'), hidden: '' });
      const title = make('strong', null, { text: t('True size') });
      const pick = make('select', 'map-grid-pick', { id: 'true-size-pick', 'aria-label': t('Place to compare'),
        'data-tip': 'Drawn at its real size on this world: drag it to move it, and its round handle to turn it.' });
      const here = make('button', 'map-grid-mode', { type: 'button', id: 'true-size-here', text: t('Bring here'),
        'data-tip': 'Move it to the middle of the view.' });
      const note = make('span', 'map-grid-note', { id: 'true-size-note', role: 'status' });
      const close = make('button', 'map-grid-off', { type: 'button', 'data-panel-close': '',
        'aria-label': t('Close True size'), text: '×' });
      card.append(title, pick, here, note, close);
      host.appendChild(card);
      for (const type of ['pointerdown', 'mousedown', 'click', 'wheel', 'dblclick']) {
        card.addEventListener(type, event => event.stopPropagation());
      }
      pick.addEventListener('change', () => {
        state.chosen = pick.value;
        draw();
      });
      here.addEventListener('click', () => {
        state.centre = viewCentre() || state.centre;
        draw();
      });
      close.addEventListener('click', () => setOn(false));
      card.addEventListener('keydown', event => {
        if (event.key !== 'Escape') return;
        event.preventDefault();
        setOn(false);
        el('btn-map-true-size')?.focus?.();
      });
      state.card = card;
      state.nodes = { pick, note, here };
      return card;
    }

    function fillPicker() {
      const pick = state.nodes.pick;
      if (!pick || !state.shapes || pick.options.length === state.shapes.length) return;
      pick.replaceChildren(...state.shapes.map(row => {
        const option = make('option', null, { value: row.id, text: t(row.name) });
        option.dataset.i18n = row.name;
        return option;
      }));
      pick.value = state.chosen;
    }

    function sayNote() {
      const note = state.nodes.note;
      const prepared = shape();
      if (!note) return;
      if (state.error) { note.textContent = state.error; return; }
      if (!prepared) { note.textContent = ''; return; }
      const share = shareOfWorld(prepared.areaKm2, radiusKm(), flatSheet());
      note.textContent = share >= 1
        ? t('{area}: larger than this whole world', { area: areaText(prepared.areaKm2) })
        : t('{area} · {share} of this world', { area: areaText(prepared.areaKm2),
          share: `${localeNumber(share * 100, { maximumFractionDigits: share < 0.001 ? 3 : share < 0.01 ? 2 : 1 })}%` });
    }

    /* ------------------------------------------------------ where things are */
    /* The place at the middle of what the map shows. */
    function viewCentre() {
      const host = el('map-viewport')?.getBoundingClientRect?.();
      if (!host) return null;
      const x = host.left + host.width / 2;
      const y = host.top + host.height / 2;
      const maps = closer();
      if (maps) {
        const place = maps.placeAt?.(x, y);
        return place && Number.isFinite(place.lat) ? { lon: place.lon, lat: place.lat } : null;
      }
      return placeOnWorld(x, y, true);
    }

    function plateRect() {
      const image = el('active-map-img');
      if (!image?.naturalWidth) return null;
      return geometry()?.geoRectForImage?.(image, win.AtlasEditorBridge?.currentGeoFrame?.() || null) || null;
    }

    function placeOnWorld(clientX, clientY, clamp = false) {
      const rect = plateRect();
      const at = rect ? geometry()?.pointToLatLon?.(rect, clientX, clientY, { clamp }) : null;
      return at && Number.isFinite(at.lat) && Number.isFinite(at.lon) ? { lon: at.lon, lat: at.lat } : null;
    }

    /* ------------------------------------------------------------- drawing */
    function draw() {
      if (state.frame) return;
      const schedule = win.requestAnimationFrame || (fn => win.setTimeout(fn, 16));
      state.frame = schedule(() => {
        state.frame = 0;
        paint();
      });
    }

    /* Under the grid's card when both are out. Its height is only known
       once it has laid out (a phone wraps it onto two rows), so it is
       measured rather than guessed. */
    function placeCard() {
      const card = state.card;
      if (!card) return;
      const grid = [...(card.parentElement?.children || [])].find(node => node !== card
        && node.classList?.contains('map-grid-card') && !node.hidden && node.offsetParent);
      if (grid) card.style.setProperty('--true-size-top', `${grid.offsetTop + grid.offsetHeight + 6}px`);
      else card.style.removeProperty('--true-size-top');
    }

    function paint() {
      placeCard();
      const maps = closer();
      const prepared = state.on ? shape() : null;
      if (!state.on || !prepared || !state.centre) {
        hideWorld();
        if (maps) maps.setToolLayer?.('true-size', null);
        return;
      }
      sayNote();
      const placed = place(prepared, layout());
      const handle = handlePoint(prepared, layout());
      if (maps) {
        hideWorld();
        paintCloser(maps, prepared, placed, handle);
      } else {
        paintWorld(prepared, placed, handle);
      }
    }

    function ensureSvg() {
      if (state.svg) return state.svg;
      const stage = el('map-container');
      if (!stage) return null;
      const svg = doc.createElementNS('http://www.w3.org/2000/svg', 'svg');
      svg.setAttribute('class', 'true-size-overlay');
      svg.setAttribute('id', 'true-size-overlay');
      svg.setAttribute('preserveAspectRatio', 'none');
      svg.setAttribute('role', 'img');
      svg.setAttribute('hidden', '');
      stage.appendChild(svg);
      svg.addEventListener('pointerdown', onWorldDown);
      for (const type of ['mousedown', 'click', 'dblclick']) {
        svg.addEventListener(type, event => {
          if (event.target?.closest?.('[data-true-size]')) event.stopPropagation();
        });
      }
      state.svg = svg;
      return svg;
    }

    function hideWorld() {
      state.svg?.setAttribute('hidden', '');
    }

    /* A composite sheet (four globes, an atlas plate) is not one map of the
       world in one projection: nothing can lie true on it. */
    function fitsWorldView() {
      const s = appState();
      const view = (s.mapCatalog || []).find(row => row.id === s.activeLayer) || null;
      return !view || (view.inspectable !== false && !win.AtlasMapKeyView?.enabled?.(s, view));
    }

    function paintWorld(prepared, placed, handle) {
      const svg = ensureSvg();
      const image = el('active-map-img');
      const plate = image ? geometry()?.geoRectInLayout?.(image, win.AtlasEditorBridge?.currentGeoFrame?.() || null) : null;
      if (!svg || !plate || !(plate.width > 0) || !fitsWorldView()) {
        hideWorld();
        if (state.nodes.note && !fitsWorldView()) {
          state.nodes.note.textContent = t('Not on this sheet: it is not one map of the world. Choose a single map, such as Physical relief.');
        }
        return;
      }
      geometry().fitPlateOverlay?.(svg, plate, Number(appState().mapZoom) || 1);
      svg.setAttribute('viewBox', `0 0 ${plate.width.toFixed(3)} ${plate.height.toFixed(3)}`);
      const w = plate.width;
      const h = plate.height;
      const toFraction = (lon, lat) => geometry().latLonToFraction(lat, lon);
      const split = points => geometry().splitAtAntimeridian(points).map(run => run.map(point => [point.lon, point.lat]));
      const path = (runs, closed) => runs.map(run => run.map(([x, y], index) => `${index ? 'L' : 'M'}${(x * w).toFixed(2)} ${(y * h).toFixed(2)}`).join(' ')
        + (closed ? ' Z' : '')).join(' ');
      let fills = '';
      let lines = '';
      for (const ring of placed) {
        const pieces = sheetPieces(ring, lens(), toFraction, split);
        fills += path(pieces.fills, true) + ' ';
        lines += path(pieces.lines, false) + ' ';
      }
      const label = `${t(prepared.name)} · ${areaText(prepared.areaKm2)}`;
      const at = toFraction(state.centre.lon, state.centre.lat);
      const grip = toFraction(handle.lon, handle.lat);
      const mark = geometry().plateMarkMarkup;
      const escape = text => String(text).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
      let markup = `<path class="true-size-fill" data-true-size="shape" d="${fills.trim()}" fill="${FILL}" fill-rule="evenodd" />`
        + `<path class="true-size-line" d="${lines.trim()}" fill="none" stroke="${HALO}" stroke-width="3.2" />`
        + `<path class="true-size-line" data-true-size="shape" d="${lines.trim()}" fill="none" stroke="${LINE}" stroke-width="1.6" />`;
      if (grip && Number.isFinite(grip.x) && at && Number.isFinite(at.x) && mark) {
        markup += `<line class="true-size-arm" x1="${(at.x * w).toFixed(2)}" y1="${(at.y * h).toFixed(2)}" x2="${(grip.x * w).toFixed(2)}" y2="${(grip.y * h).toFixed(2)}" stroke="${LINE}" stroke-width="1" stroke-dasharray="4 4" />`;
        markup += mark({ x: grip.x * w, y: grip.y * h },
          `<circle data-true-size="handle" r="7" fill="${LINE}" stroke="${HALO}" stroke-width="2"><title>${escape(t('Drag to turn'))}</title></circle>`, 'true-size-handle');
      }
      if (at && Number.isFinite(at.x) && mark) {
        markup += mark({ x: at.x * w, y: at.y * h },
          `<text class="true-size-label" text-anchor="middle" y="4" stroke="${HALO}" stroke-width="3" paint-order="stroke" fill="#fff4ec">${escape(label)}</text>`);
      }
      svg.innerHTML = markup;
      svg.setAttribute('aria-label', label);
      svg.removeAttribute('hidden');
    }

    /* On a continent's, region's or disc's own map, through its tool layer
       (continent-maps.js setToolLayer): the outline in the globe's degrees,
       filled, the name at its middle and the turn handle. */
    function paintCloser(maps, prepared, placed, handle) {
      const label = `${t(prepared.name)} · ${areaText(prepared.areaKm2)}`;
      const lines = [];
      for (const ring of placed) {
        const closed = ring.concat([ring[0]]);
        lines.push({ points: closed, colour: HALO, width: 3.2 });
        lines.push({ points: closed, colour: LINE, width: 1.6, fill: FILL });
      }
      maps.setToolLayer?.('true-size', {
        lines,
        points: [
          { id: 'true-size-handle', lat: handle.lat, lon: handle.lon, colour: LINE, radius: 7 },
          { id: 'true-size-middle', lat: state.centre.lat, lon: state.centre.lon, colour: LINE, radius: 2.5, label },
        ],
        pointer: { down: closerDown, move: closerMove, up: closerUp },
      });
    }

    /* -------------------------------------------------------------- moving */
    function beginDrag(kind, at) {
      state.drag = { kind, from: at, centre: { ...state.centre } };
    }

    function dragTo(at) {
      const drag = state.drag;
      if (!drag || !at) return;
      const flat = flatSheet();
      if (drag.kind === 'turn') {
        state.bearing = bearingTo(state.centre, at, flat);
      } else {
        state.centre = flat ? slide(drag.centre, drag.from, at) : carry(drag.centre, drag.from, at);
      }
      draw();
    }

    function onWorldDown(event) {
      const target = event.target?.closest?.('[data-true-size]');
      if (!target || event.button !== 0) return;
      const at = placeOnWorld(event.clientX, event.clientY, true);
      if (!at) return;
      event.preventDefault();
      event.stopPropagation();
      beginDrag(target.dataset.trueSize === 'handle' ? 'turn' : 'move', at);
      const move = moveEvent => dragTo(placeOnWorld(moveEvent.clientX, moveEvent.clientY, true));
      const up = () => {
        state.drag = null;
        win.removeEventListener('pointermove', move);
        win.removeEventListener('pointerup', up);
        win.removeEventListener('pointercancel', up);
      };
      win.addEventListener('pointermove', move);
      win.addEventListener('pointerup', up);
      win.addEventListener('pointercancel', up);
    }

    /* Where the placed shape and its handle stand on the closer map's
       screen (client pixels), for finding what a press took. */
    function closerHit(maps, clientX, clientY) {
      const prepared = shape();
      if (!prepared || !state.centre) return null;
      const grip = handlePoint(prepared, layout());
      const handleAt = maps.screenAt?.(grip.lat, grip.lon);
      if (handleAt && Math.hypot(handleAt.x - clientX, handleAt.y - clientY) <= 12) return 'turn';
      const polygons = place(prepared, layout()).map(ring => ring.map(([lon, lat]) => {
        const at = maps.screenAt?.(lat, lon);
        return at ? [at.x, at.y] : null;
      }).filter(Boolean)).filter(polygon => polygon.length > 2);
      return inside(clientX, clientY, polygons) ? 'move' : null;
    }

    function closerDown(info) {
      const maps = closer();
      if (!maps || !state.on || info.event?.button !== 0 || !info.place) return false;
      const kind = closerHit(maps, info.event.clientX, info.event.clientY);
      if (!kind) return false;
      beginDrag(kind, { lon: info.place.lon, lat: info.place.lat });
      return true;
    }

    function closerMove(info) {
      if (!state.drag || !info.place) return false;
      dragTo({ lon: info.place.lon, lat: info.place.lat });
      return true;
    }

    function closerUp() {
      const was = Boolean(state.drag);
      state.drag = null;
      return was;
    }

    /* ------------------------------------------------------------ switching */
    function setOn(on) {
      state.on = Boolean(on);
      el('btn-map-true-size')?.setAttribute('aria-pressed', String(state.on));
      const card = ensureCard();
      if (card) card.hidden = !state.on;
      if (!state.on) {
        draw();
        return;
      }
      state.error = '';
      load().then(() => {
        fillPicker();
        if (!state.centre) state.centre = viewCentre() || { lon: 0, lat: 30 };
        draw();
      }).catch(() => {
        state.error = t('The outlines could not be read.');
        sayNote();
      });
    }

    function init() {
      if (started) return;
      const button = el('btn-map-true-size');
      if (!button) return;
      started = true;
      button.addEventListener('click', () => setOn(!state.on));
      el('btn-map-grid')?.addEventListener('click', () => { if (state.on) draw(); });
      // A continent's map opened or closed, the sheet reprojected or
      // turned, the map moved or a new picture laid: drawn again there.
      for (const type of ['cartovox:own-map', 'cartovox:projection-changed', 'cartovox:map-turned', 'cartovox:map-moved']) {
        doc.addEventListener(type, () => { if (state.on) draw(); });
      }
      el('active-map-img')?.addEventListener('load', () => { if (state.on) draw(); });
      win.addEventListener('atlas:interface-language-changed', () => {
        if (state.nodes.pick) state.nodes.pick.replaceChildren();
        fillPicker();
        if (state.on) draw();
      });
    }

    return Object.freeze({
      init, setOn, isOn: () => state.on,
      /* What the journeys read: the shape, its middle and its turn. */
      current: () => (state.on ? { id: shape()?.id || null, centre: state.centre ? { ...state.centre } : null, bearing: state.bearing } : null),
      /* The outline as it is laid now, rings of [lon, lat]: what is drawn. */
      outline: () => (state.on && shape() && state.centre ? place(shape(), layout()) : null),
      moveTo: (lon, lat) => { state.centre = { lon: wrapLon(lon), lat: Math.max(-90, Math.min(90, lat)) }; draw(); },
      choose: id => { state.chosen = String(id); if (state.nodes.pick) state.nodes.pick.value = state.chosen; draw(); },
    });
  }

  const api = {
    EARTH_KM, DATA_URL, centroid, laeaForward, laeaInverse, densify, ringAreaKm2, prepare, place, handlePoint,
    carry, slide, bearingTo, inside, sheetPieces, areaText, shareOfWorld, create,
  };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = create({ doc: document, win: window });
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return Object.freeze(api);
}));
