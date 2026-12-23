/*
 * Where the simulated world is on screen.
 *
 * Three separate places used to answer this question and all three answered it
 * differently: the lore overlay spread longitude across its own SVG box, the
 * cell inspector spread it across the image's letterboxed pixels, and the
 * terrain editor spread it across the raw element rectangle. None of them
 * accounted for the fact that an analytical sheet draws the world into an
 * axes box inset in a page that also carries a title, tick labels and a colour
 * bar, so a marker or a click could land tens of degrees from where it looked.
 *
 * There is one answer, and it is here: given an element rectangle, the
 * raster's natural size, and the geographic frame the server measured for that
 * raster, return the rectangle that holds exactly -180..180 by 90..-90.
 *
 * Pure functions on plain numbers, so the same code runs in the browser and
 * under `node` in the test suite.
 */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapGeometry = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;

  const FULL_FRAME = { x0: 0, y0: 0, x1: 1, y1: 1 };

  /** Clamp a server-supplied frame to something usable, or fall back to full. */
  function normaliseFrame(frame) {
    if (!frame) return FULL_FRAME;
    const x0 = Number(frame.x0), y0 = Number(frame.y0);
    const x1 = Number(frame.x1), y1 = Number(frame.y1);
    if (![x0, y0, x1, y1].every(Number.isFinite)) return FULL_FRAME;
    const left = Math.max(0, Math.min(1, x0));
    const top = Math.max(0, Math.min(1, y0));
    const right = Math.max(0, Math.min(1, x1));
    const bottom = Math.max(0, Math.min(1, y1));
    if (!(right > left) || !(bottom > top)) return FULL_FRAME;
    return { x0: left, y0: top, x1: right, y1: bottom };
  }

  /**
   * The pixel rectangle of the world inside a rendered sheet, or null for a
   * bare plate. A globe wraps only this rectangle: wrapping the whole page
   * folds the title band and the colour bar around the sphere.
   */
  function frameCropRect(frame, naturalWidth, naturalHeight) {
    if (!(naturalWidth > 0) || !(naturalHeight > 0)) return null;
    const f = normaliseFrame(frame);
    const x = Math.round(f.x0 * naturalWidth);
    const y = Math.round(f.y0 * naturalHeight);
    const width = Math.max(1, Math.round((f.x1 - f.x0) * naturalWidth));
    const height = Math.max(1, Math.round((f.y1 - f.y0) * naturalHeight));
    if (x === 0 && y === 0 && width === naturalWidth && height === naturalHeight) {
      return null;
    }
    return { x, y, width, height };
  }

  /**
   * The pixels of an `object-fit: contain` image inside its element box.
   * `box` is {left, top, width, height}; the result is in the same units.
   */
  function containedRect(box, naturalWidth, naturalHeight) {
    if (!box || !(box.width > 0) || !(box.height > 0)) return null;
    if (!(naturalWidth > 0) || !(naturalHeight > 0)) return null;
    const scale = Math.min(box.width / naturalWidth, box.height / naturalHeight);
    const width = naturalWidth * scale;
    const height = naturalHeight * scale;
    return {
      left: box.left + (box.width - width) / 2,
      top: box.top + (box.height - height) / 2,
      width,
      height,
    };
  }

  /** The rectangle that holds the whole world: contain-fit, then the frame. */
  function geoRect(box, naturalWidth, naturalHeight, frame) {
    const content = containedRect(box, naturalWidth, naturalHeight);
    if (!content) return null;
    const f = normaliseFrame(frame);
    return {
      left: content.left + content.width * f.x0,
      top: content.top + content.height * f.y0,
      width: content.width * (f.x1 - f.x0),
      height: content.height * (f.y1 - f.y0),
    };
  }

  /* One box per element per mouse move. A move over the map reaches the
     coordinate readout and the hover reading, which each place the pointer
     on the plate; the first wrote its readout before the second read the
     map's box, so every move laid the whole page out a second time. Nothing
     a mousemove listener does moves the map -- a pan is applied at the next
     frame (map-interactions.js) -- so the box read first holds for the rest
     of that event's dispatch. Any other event, a move handled again later
     (the hover reading's throttle), or none, reads the box afresh. */
  const moveBoxes = typeof WeakMap === 'function' ? new WeakMap() : null;
  function boxDuring(element, event) {
    if (!moveBoxes || typeof event !== 'object' || !event || event.type !== 'mousemove'
        || !event.eventPhase) {
      return element.getBoundingClientRect();
    }
    let boxes = moveBoxes.get(event);
    if (!boxes) {
      boxes = new WeakMap();
      moveBoxes.set(event, boxes);
    }
    let box = boxes.get(element);
    if (!box) {
      box = element.getBoundingClientRect();
      boxes.set(element, box);
    }
    return box;
  }

  /** Read the geographic rectangle of a live <img>, in client coordinates. */
  function geoRectForImage(image, frame, event = null) {
    if (!image) return null;
    const box = boxDuring(image, event);
    return geoRect(box, image.naturalWidth, image.naturalHeight, frame);
  }

  // Overlays use the same untransformed plate. Limit reuse to one explicit
  // draw, since a dock can resize the plate twice in the same event turn.
  let layoutBatch = null;
  function withLayoutBatch(draw) {
    if (layoutBatch) return draw();
    layoutBatch = new WeakMap();
    try { return draw(); }
    finally { layoutBatch = null; }
  }

  /**
   * The same rectangle in the untransformed layout space of the image's
   * offset parent. Pan and zoom are a transform on a shared ancestor, so an
   * overlay positioned from these numbers stays registered at any zoom
   * without being recomputed on every frame.
   */
  function geoRectInLayout(image, frame) {
    let box = layoutBatch?.get(image);
    if (!box) {
      if (!image?.offsetParent) return null;
      box = {
        left: image.offsetLeft, top: image.offsetTop,
        width: image.offsetWidth, height: image.offsetHeight,
      };
      layoutBatch?.set(image, box);
    }
    return geoRect(box, image.naturalWidth, image.naturalHeight, frame);
  }

  /*
   * A tool's overlay laid over the plate, drawn as sharp as the map under it.
   *
   * The plate's overlays sit in the map's stage, which the zoom scales. Laid
   * out at the plate's size there, an SVG with a drop shadow (the Sculptor's
   * footprints and markers, the brush ring, the measuring line) was drawn at
   * the stage's pixels and magnified: at 8x a tester saw soft blobs over a
   * crisp HD map (Delta V14). Laid out at its size on screen and scaled back
   * down by the zoom, as the map's own tiles are (map-tiles.js fit), the
   * browser draws it at the screen's pixels. Its viewBox stays the plate's,
   * so what is drawn in it does not move. Placed by a translation, not left
   * and top, so no rounded layout offset moves it off the plate deep in the
   * zoom. `unzoom` is what a mark drawn at a point is scaled by to keep its
   * size on screen (--plate-unzoom, styles.css).
   */
  const OVERLAY_LAYOUT_LIMIT = 16e6;

  function plateOverlayLayout(plate, zoom) {
    const seen = Math.max(0.05, Number(zoom) || 1);
    const largest = Math.max(Number(plate?.width) || 0, Number(plate?.height) || 0, 1);
    const scale = Math.max(1, Math.min(seen, OVERLAY_LAYOUT_LIMIT / largest));
    return {
      translate: `${Number(plate.left) || 0}px ${Number(plate.top) || 0}px`,
      width: plate.width * scale,
      height: plate.height * scale,
      scale,
      transform: scale > 1 ? `scale(${1 / scale})` : '',
      unzoom: 1 / seen,
    };
  }

  function fitPlateOverlay(element, plate, zoom) {
    if (!element?.style || !plate) return null;
    const layout = plateOverlayLayout(plate, zoom);
    Object.assign(element.style, {
      left: '0px', top: '0px', translate: layout.translate,
      width: `${layout.width}px`, height: `${layout.height}px`,
      transformOrigin: '0 0', transform: layout.transform,
    });
    element.style.setProperty('--plate-unzoom', String(layout.unzoom));
    if (element.dataset) element.dataset.layoutScale = String(layout.scale);
    return layout;
  }

  /* A mark drawn at a point of a fitted overlay: `inner` is drawn round
     0,0 in screen pixels, and keeps that size at any zoom (.plate-mark is
     scaled by --plate-unzoom about the point). A group, not a scale on the
     circle or text itself: WebKit drew no text scaled about its own box. */
  function plateMarkMarkup(point, inner, className = '') {
    if (!point || !Number.isFinite(point.x) || !Number.isFinite(point.y)) return '';
    return `<g transform="translate(${point.x.toFixed(2)} ${point.y.toFixed(2)})">`
      + `<g class="plate-mark${className ? ` ${className}` : ''}">${inner}</g></g>`;
  }

  /**
   * Client point to degrees. Returns null outside the plate unless `clamp`.
   * `slack` is a tolerance in the rectangle's own units — the plate edge now
   * falls on a measured sub-pixel boundary, and a point half a pixel outside
   * it is the corner of the map, not a miss.
   */
  function pointToLatLon(rect, clientX, clientY, options) {
    if (!rect || !(rect.width > 0) || !(rect.height > 0)) return null;
    let nx = (clientX - rect.left) / rect.width;
    let ny = (clientY - rect.top) / rect.height;
    if (!(options && options.clamp)) {
      const slack = Number(options && options.slack) || 0;
      const sx = slack / rect.width;
      const sy = slack / rect.height;
      if (nx < -sx || nx > 1 + sx || ny < -sy || ny > 1 + sy) return null;
    }
    nx = Math.max(0, Math.min(1, nx));
    ny = Math.max(0, Math.min(1, ny));
    const projection = activeProjection();
    if (projection) return projection.activeFromFraction(nx, ny);
    return { lon: nx * 360.0 - 180.0, lat: 90.0 - ny * 180.0 };
  }

  /* The world's presentation projection, when one other than the
     simulation's own sheet is active. */
  function activeProjection() {
    const projection = typeof globalThis !== 'undefined' ? globalThis.AtlasMapProjection : null;
    if (flatSheet() && projection?.activeId?.() !== 'equirectangular') return null;
    return projection?.isActive?.() ? projection : null;
  }

  /** Degrees to a fraction of the plate, 0..1 from its top left corner. */
  function latLonToFraction(lat, lon) {
    const projection = activeProjection();
    if (projection) return projection.activeToFraction(lon, lat);
    return {
      x: (Number(lon) + 180.0) / 360.0,
      y: (90.0 - Number(lat)) / 180.0,
    };
  }

  /** Degrees to a client point inside a geographic rectangle. */
  function latLonToPoint(rect, lat, lon) {
    if (!rect) return null;
    const fraction = latLonToFraction(lat, lon);
    return {
      x: rect.left + fraction.x * rect.width,
      y: rect.top + fraction.y * rect.height,
    };
  }

  /** Resolve authored degrees to the same wrapped saved-grid cell as Python. */
  function latLonToGridCell(lat, lon, width, height) {
    const latitude = Number(lat);
    const longitude = Number(lon);
    const columns = Math.floor(Number(width));
    const rows = Math.floor(Number(height));
    if (!Number.isFinite(latitude) || !Number.isFinite(longitude)
        || latitude < -90 || latitude > 90
        || !(columns > 0) || !(rows > 0)) return null;
    const wrapped = ((longitude + 180) % 360 + 360) % 360;
    return {
      row: Math.max(0, Math.min(
        rows - 1, Math.floor((90 - latitude) / 180 * rows))),
      column: Math.max(0, Math.min(
        columns - 1, Math.floor(wrapped / 360 * columns))),
    };
  }

  /** Keep a longitude on the authored -180..180 map plate. */
  function normaliseLongitude(lon) {
    const value = Number(lon);
    if (!Number.isFinite(value)) return null;
    const wrapped = ((value + 180.0) % 360.0 + 360.0) % 360.0 - 180.0;
    // Keep a point authored on the east edge on that edge rather than moving
    // it to the visually equivalent west edge.
    return wrapped === -180.0 && value > 0 ? 180.0 : wrapped;
  }

  /** The shorter spherical angle between two authored map coordinates. */
  function centralAngleRadians(from, to) {
    const lat1 = Number(from && from.lat);
    const lon1 = Number(from && from.lon);
    const lat2 = Number(to && to.lat);
    const lon2 = Number(to && to.lon);
    if (![lat1, lon1, lat2, lon2].every(Number.isFinite)) return null;
    const radians = Math.PI / 180.0;
    const dLat = (lat2 - lat1) * radians;
    const dLon = normaliseLongitude(lon2 - lon1) * radians;
    const phi1 = lat1 * radians;
    const phi2 = lat2 * radians;
    const haversine = Math.sin(dLat / 2) ** 2
      + Math.cos(phi1) * Math.cos(phi2) * Math.sin(dLon / 2) ** 2;
    const bounded = Math.max(0, Math.min(1, haversine));
    return 2 * Math.atan2(Math.sqrt(bounded), Math.sqrt(1 - bounded));
  }

  /* A flat world's sheet while one is open (web/flat-world-map.js): its
     points are frame degrees, the sheet laid over the map's frame, and a
     distance on it is a straight line in km, not an arc of a sphere
     (docs/design/flat-worlds.md). Null on a globe or a disc. */
  function flatSheet() {
    const sheet = typeof globalThis !== 'undefined' ? globalThis.AtlasFlatSheet : null;
    return sheet && Number(sheet.width_km) > 0 && Number(sheet.height_km) > 0 ? sheet : null;
  }

  /** Frame-degree offsets on an unrolled sheet, using only its actual joins. */
  function sheetStep(a, b, sheet) {
    let x = b.lon - a.lon, y = b.lat - a.lat;
    if (sheet.wraps) x -= 360 * Math.round(x / 360);
    if (sheet.wraps_y) y -= 180 * Math.round(y / 180);
    return { x, y };
  }

  // Sculpt paths are straight on the sheet. Split at either join and
  // clip at a real edge; crossing a belt wall never reflects a brush.
  function sheetSegments(points, sheet = flatSheet()) {
    const lens = activeProjection();
    const cx = lens?.centreLongitude?.() || 0;
    const cy = lens?.centreLatitude?.() || 0;
    const runs = [];
    let run = null;
    for (let i = 1; i < points.length; i += 1) {
      const a = points[i - 1], b = points[i];
      const { x, y } = sheetStep(a, b, sheet);
      let u = a.lon - cx, v = a.lat - cy;
      if (sheet.wraps) u -= 360 * Math.floor((u + 180) / 360);
      if (sheet.wraps_y) v -= 180 * Math.floor((v + 90) / 180);
      const cuts = [0, 1];
      for (const t of [(-180 - u) / x, (180 - u) / x, (-90 - v) / y, (90 - v) / y]) {
        if (t > 0 && t < 1) cuts.push(t);
      }
      cuts.sort((p, q) => p - q);
      for (let j = 1; j < cuts.length; j += 1) {
        const start = cuts[j - 1], end = cuts[j], mid = (start + end) / 2;
        const ix = Math.floor((u + mid * x + 180) / 360);
        const iy = Math.floor((v + mid * y + 90) / 180);
        if ((ix && !sheet.wraps) || (iy && !sheet.wraps_y) || start === end) continue;
        // Stay on this side of a turned map's exact seam.
        const point = t => ({
          lon: cx + Math.max(-179.99999999, Math.min(179.99999999, u + t * x - ix * 360)),
          lat: cy + Math.max(-89.99999999, Math.min(89.99999999, v + t * y - iy * 180)),
        });
        const first = point(start), previous = run?.[run.length - 1];
        if (!previous || Math.abs(first.lon - previous.lon) + Math.abs(first.lat - previous.lat) > 1e-6) {
          run = [first];
          runs.push(run);
        }
        run.push(point(end));
      }
    }
    return runs;
  }

  /** A frame-degree point on a flat sheet, as km east and north of its middle. */
  function sheetPointKm(point, sheet = flatSheet()) {
    if (!sheet || !point) return null;
    const lat = Number(point.lat);
    const lon = Number(point.lon);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
    return {
      x: (lon + 180.0) / 360.0 * sheet.width_km - sheet.width_km / 2.0,
      y: lat / 90.0 * (sheet.height_km / 2.0),
    };
  }

  /** The straight distance between two points of a flat sheet, the nearest
      way round a sheet that wraps. */
  function sheetDistanceKm(from, to, sheet = flatSheet()) {
    const a = sheetPointKm(from, sheet);
    const b = sheetPointKm(to, sheet);
    if (!a || !b) return null;
    let dx = b.x - a.x;
    let dy = b.y - a.y;
    if (sheet.wraps) {
      dx -= sheet.width_km * Math.round(dx / sheet.width_km);
      if (sheet.edge !== 'ring' && sheet.wraps_y !== false) dy -= sheet.height_km * Math.round(dy / sheet.height_km);
    }
    return Math.hypot(dx, dy);
  }

  /** A pointer's place on a flat sheet in words ("412 km E · 1,050 km S"),
      or null on a globe. `sheet` is the World map's unless given (a closer
      map's frame sheet, groundSheet: the same sheet, in the same degrees). */
  function sheetPointText(point, sheet = flatSheet()) {
    const at = sheetPointKm(point, sheet);
    if (!at) return null;
    const figure = value => Units.format('distance-km', Math.abs(value));
    const direction = word => globalThis.AtlasInterfaceLanguage?.t?.(word) ?? word;
    return `${figure(at.x)} ${direction(at.x >= 0 ? 'E' : 'W')} · ${figure(at.y)} ${direction(at.y >= 0 ? 'N' : 'S')}`;
  }

  /** A place on a flat sheet as km east or west and north or south of the
      middle, or null on a globe or a disc. */
  function sheetMiddleText(point, sheet = flatSheet()) {
    const at = sheetPointKm(point, sheet);
    if (!at) return null;
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const values = { east: Math.round(Math.abs(at.x)), north: Math.round(Math.abs(at.y)) };
    if (at.x >= 0) {
      return at.y >= 0
        ? t('{east} km east and {north} km north of the middle', values)
        : t('{east} km east and {north} km south of the middle', values);
    }
    return at.y >= 0
      ? t('{east} km west and {north} km north of the middle', values)
      : t('{east} km west and {north} km south of the middle', values);
  }

  /** The open disc, or null on a globe or a flat sheet. */
  function openDisc() {
    const maps = typeof globalThis !== 'undefined' ? globalThis.AtlasContinentMaps : null;
    const disc = maps?.instance?.disc?.() || null;
    return disc && Number(disc.globe_radius_km) > 0 ? disc : null;
  }

  /** A place on the open disc as km from the hub and a bearing, or null
      on a globe or a flat sheet. Uses discPlane when that map is loaded. */
  function discPointKm(point) {
    const disc = openDisc();
    if (!disc || !point) return null;
    const lat = Number(point.lat);
    const lon = Number(point.lon);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
    const plane = globalThis.AtlasContinentMaps?.discPlane;
    if (plane?.reading) {
      const at = plane.reading(disc, lat, lon);
      return { distance_km: at.distance_km, bearing_deg: at.bearing_deg };
    }
    const back = disc.face === 'back';
    const arc = back ? 90 + lat : 90 - lat;
    const rho = 2 * Number(disc.globe_radius_km) * Math.sin(arc * Math.PI / 360);
    const turn = lon * Math.PI / 180;
    const x = back ? -rho * Math.sin(turn) : rho * Math.sin(turn);
    const y = back ? -rho * Math.cos(turn) : -rho * Math.cos(turn);
    return {
      distance_km: Math.hypot(x, y),
      bearing_deg: (Math.atan2(x, y) * 180 / Math.PI + 360) % 360,
    };
  }

  /** A hub distance and bearing back to a disc place, or null off a disc.
      Uses discPlane when that map is loaded. */
  function discLatLon(distance, bearing) {
    const disc = openDisc();
    if (!disc) return null;
    const turn = Number(bearing) * Math.PI / 180;
    const far = Math.max(0, Number(distance));
    if (!Number.isFinite(turn) || !Number.isFinite(far)) return null;
    const x = far * Math.sin(turn);
    const y = far * Math.cos(turn);
    const plane = globalThis.AtlasContinentMaps?.discPlane;
    if (plane?.inverse) return plane.inverse(disc, x, y);
    const back = disc.face === 'back';
    const rho = Math.hypot(x, y);
    const arc = 2 * Math.asin(Math.min(1, rho / (2 * Number(disc.globe_radius_km))));
    const lon = rho > 1e-9 ? (back ? Math.atan2(-x, -y) : Math.atan2(x, -y)) * 180 / Math.PI : 0;
    return { lat: back ? -90 + arc * 180 / Math.PI : 90 - arc * 180 / Math.PI, lon };
  }

  /** Km east and north of a flat sheet's middle, back to a frame-degree
      place, or null off a sheet. */
  function sheetLatLon(east, north, sheet = flatSheet()) {
    if (!sheet) return null;
    const x = Number(east);
    const y = Number(north);
    if (!Number.isFinite(x) || !Number.isFinite(y)) return null;
    return {
      lon: (x + sheet.width_km / 2) / sheet.width_km * 360 - 180,
      lat: y / (sheet.height_km / 2) * 90,
    };
  }

  /** A pointer's place on a disc in words (km from the hub, bearing),
      or null on a globe or a flat sheet. */
  function discPointText(point) {
    const at = discPointKm(point);
    if (!at) return null;
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    return t('{distance} from the hub, bearing {bearing}°', {
      distance: Units.format('distance-km', at.distance_km),
      bearing: Math.round(at.bearing_deg) % 360,
    });
  }

  /** A disc or flat-sheet place in the world's own words, or null on a globe. */
  function shapedPointText(point) {
    return discPointText(point) || sheetMiddleText(point);
  }

  /* The flat sheet the open map measures on, for every overlay drawn in
     km (True size, Measure, brush footprints): a continent or region map's
     own frame sheet while one is open (null there on a globe or a disc),
     else the World map's (flatSheet). A closer map of a ring or a flat
     world is the same flat sheet in km as its World map, so nothing drawn
     on it may take a globe's latitude stretch. wraps_y is false on a ring
     (its rims are walls) and true on a torus or a wrapping sheet. */
  function groundSheet() {
    const maps = typeof globalThis !== 'undefined' ? globalThis.AtlasContinentMaps?.instance : null;
    const sheet = maps?.isOpen?.() && typeof maps.sheet === 'function' ? maps.sheet() : flatSheet();
    if (!sheet || !(Number(sheet.width_km) > 0) || !(Number(sheet.height_km) > 0)) return null;
    const wraps = Boolean(sheet.wraps);
    return {
      width_km: Number(sheet.width_km), height_km: Number(sheet.height_km), wraps,
      wraps_y: wraps && sheet.edge !== 'ring' && sheet.wraps_y !== false,
      ...(sheet.edge ? { edge: sheet.edge } : {}),
    };
  }

  /** Straight km east and north from one frame point to another on a
      sheet, the nearest way round its joins. */
  function groundOffsetKm(from, to, sheet = groundSheet()) {
    if (!sheet || !from || !to) return null;
    let east = (Number(to.lon) - Number(from.lon)) / 360 * sheet.width_km;
    let north = (Number(to.lat) - Number(from.lat)) / 180 * sheet.height_km;
    if (!Number.isFinite(east) || !Number.isFinite(north)) return null;
    if (sheet.wraps) east -= sheet.width_km * Math.round(east / sheet.width_km);
    if (sheet.wraps_y) north -= sheet.height_km * Math.round(north / sheet.height_km);
    return { east, north };
  }

  /** The frame point `east` and `north` km from `from` on a sheet. Not
      folded back across a join: a shape stays one piece, and the map's
      own frame (map-projection-laea.js sheetForward) takes the nearest way
      round when it places it. */
  function groundPoint(from, east, north, sheet = groundSheet()) {
    if (!sheet || !from) return null;
    return { lat: Number(from.lat) + north / sheet.height_km * 180,
      lon: Number(from.lon) + east / sheet.width_km * 360 };
  }

  /** A circle of `radiusKm` round `centre` on a sheet, as frame points. */
  function groundCircle(centre, radiusKm, steps = 64, sheet = groundSheet()) {
    if (!sheet || !centre || !(Number(radiusKm) > 0)) return null;
    const out = [];
    for (let k = 0; k <= steps; k += 1) {
      const angle = k / steps * 2 * Math.PI;
      out.push(groundPoint(centre, radiusKm * Math.sin(angle), radiusKm * Math.cos(angle), sheet));
    }
    return out;
  }

  /** A path's straight length in km on a sheet, each step the nearest way round. */
  function groundPathKm(points, sheet = groundSheet()) {
    if (!sheet || !Array.isArray(points)) return null;
    let total = 0;
    for (let i = 1; i < points.length; i += 1) {
      const step = groundOffsetKm(points[i - 1], points[i], sheet);
      if (step) total += Math.hypot(step.east, step.north);
    }
    return total;
  }

  /** A closed outline's area in km² on a sheet: its corners unrolled
      step by step from the first, then the shoelace. */
  function groundAreaKm2(points, sheet = groundSheet()) {
    if (!sheet || !Array.isArray(points) || points.length < 3) return null;
    const chain = [{ x: 0, y: 0 }];
    for (let i = 1; i < points.length; i += 1) {
      const step = groundOffsetKm(points[i - 1], points[i], sheet);
      if (!step) return null;
      const last = chain[chain.length - 1];
      chain.push({ x: last.x + step.east, y: last.y + step.north });
    }
    let twice = 0;
    for (let i = 0; i < chain.length; i += 1) {
      const a = chain[i], b = chain[(i + 1) % chain.length];
      twice += a.x * b.y - b.x * a.y;
    }
    return Math.abs(twice) / 2;
  }

  /** Km per degree north and east at a latitude: on a flat world's sheet, or
      on the saved world's globe as the server frames a working map there
      (world/regions.py km_per_degree: 111.2 km on an Earth). */
  function degreeKm(lat, radiusKm, sheet = flatSheet()) {
    if (sheet) return { north: sheet.height_km / 180, east: sheet.width_km / 360 };
    const north = 111.2 * (Number(radiusKm) / 6371);
    return { north, east: north * Math.cos(Number(lat) * Math.PI / 180) };
  }

  /** How far a realm's homeland reaches when its border says so: half the
      border's longer side in degrees, or in km on a flat world's sheet, within
      the roster's own limits. */
  function borderReachKm(latSpan, lonSpan, radiusKm, sheet = flatSheet()) {
    const degree = Math.PI * (Number(radiusKm) || 6371) / 180;
    const side = sheet
      ? Math.max(latSpan * sheet.height_km / 180, lonSpan * sheet.width_km / 360)
      : Math.max(latSpan, lonSpan) * degree;
    return Math.max(150, Math.min(3000, Math.round(side / 2)));
  }

  /** Great-circle distance on the saved world's sphere, never an Earth
      default; on a flat world's sheet, the straight distance across it. */
  function greatCircleDistanceKm(from, to, radiusKm) {
    if (flatSheet()) return sheetDistanceKm(from, to);
    const radius = Number(radiusKm);
    const angle = centralAngleRadians(from, to);
    if (!(radius > 0) || angle == null) return null;
    return radius * angle;
  }

  /** Compass bearing at the first point of the shorter great-circle arc. */
  function initialBearingDegrees(from, to) {
    const sheet = flatSheet();
    if (sheet && from && to) {
      const { x, y } = sheetStep(from, to, sheet);
      return (Math.atan2(x * sheet.width_km / 360, y * sheet.height_km / 180) * 180 / Math.PI + 360) % 360;
    }
    const lat1 = Number(from && from.lat);
    const lon1 = Number(from && from.lon);
    const lat2 = Number(to && to.lat);
    const lon2 = Number(to && to.lon);
    if (![lat1, lon1, lat2, lon2].every(Number.isFinite)) return null;
    const radians = Math.PI / 180.0;
    const phi1 = lat1 * radians;
    const phi2 = lat2 * radians;
    const delta = normaliseLongitude(lon2 - lon1) * radians;
    const east = Math.sin(delta) * Math.cos(phi2);
    const north = Math.cos(phi1) * Math.sin(phi2)
      - Math.sin(phi1) * Math.cos(phi2) * Math.cos(delta);
    if (Math.abs(east) < 1e-12 && Math.abs(north) < 1e-12) return 0;
    return (Math.atan2(east, north) * 180.0 / Math.PI + 360.0) % 360.0;
  }

  /** End point after travelling an angular distance along a compass bearing. */
  function destinationPoint(from, bearingDegrees, distanceDegrees, radiusKm) {
    const lat = Number(from && from.lat);
    const lon = Number(from && from.lon);
    const bearing = Number(bearingDegrees);
    const distance = Number(distanceDegrees);
    if (![lat, lon, bearing, distance].every(Number.isFinite)) return null;
    const radians = Math.PI / 180.0;
    const phi1 = lat * radians;
    const lambda1 = lon * radians;
    const theta = bearing * radians;
    const delta = distance * radians;
    const sheet = radiusKm && flatSheet();
    if (sheet) {
      const km = delta * radiusKm;
      return { lat: lat + km * Math.cos(theta) * 180 / sheet.height_km,
        lon: lon + km * Math.sin(theta) * 360 / sheet.width_km };
    }
    const sinPhi2 = Math.sin(phi1) * Math.cos(delta)
      + Math.cos(phi1) * Math.sin(delta) * Math.cos(theta);
    const phi2 = Math.asin(Math.max(-1, Math.min(1, sinPhi2)));
    const lambda2 = lambda1 + Math.atan2(
      Math.sin(theta) * Math.sin(delta) * Math.cos(phi1),
      Math.cos(delta) - Math.sin(phi1) * Math.sin(phi2));
    return {
      lat: phi2 / radians,
      lon: normaliseLongitude(lambda2 / radians),
    };
  }

  /* A rhumb line holds one compass bearing all the way, so due east follows
     its parallel. `stretch` is the Mercator latitude that makes it straight. */
  const stretch = phi => Math.log(Math.tan(Math.PI / 4 + phi / 2));

  /** Constant compass bearing and angular length (radians) from one place to another. */
  function rhumbLine(from, to) {
    const lat1 = Number(from && from.lat), lon1 = Number(from && from.lon);
    const lat2 = Number(to && to.lat), lon2 = Number(to && to.lon);
    if (![lat1, lon1, lat2, lon2].every(Number.isFinite)
        || Math.abs(lat1) >= 90 || Math.abs(lat2) >= 90) return null;
    const radians = Math.PI / 180.0;
    const phi1 = lat1 * radians, phi2 = lat2 * radians;
    const dPhi = phi2 - phi1, dLambda = normaliseLongitude(lon2 - lon1) * radians;
    const dPsi = stretch(phi2) - stretch(phi1);
    const q = Math.abs(dPsi) > 1e-12 ? dPhi / dPsi : Math.cos(phi1);
    return {
      bearing: (Math.atan2(dLambda, dPsi) * 180.0 / Math.PI + 360.0) % 360.0,
      distance: Math.hypot(dPhi, q * dLambda),
    };
  }

  /** End point after an angular distance (radians) along a constant bearing. */
  function rhumbDestination(from, bearingDegrees, distanceRadians) {
    const lat = Number(from && from.lat), lon = Number(from && from.lon);
    const theta = Number(bearingDegrees) * Math.PI / 180.0, distance = Number(distanceRadians);
    if (![lat, lon, theta, distance].every(Number.isFinite) || Math.abs(lat) >= 90) return null;
    const radians = Math.PI / 180.0, phi1 = lat * radians;
    const limit = Math.PI / 2 - 1e-9;
    const phi2 = Math.max(-limit, Math.min(limit, phi1 + distance * Math.cos(theta)));
    const dPsi = stretch(phi2) - stretch(phi1);
    const q = Math.abs(dPsi) > 1e-12 ? (phi2 - phi1) / dPsi : Math.cos(phi1);
    const east = distance * Math.sin(theta);
    const dLambda = Math.abs(east) < 1e-15 ? 0 : east / q;
    return { lat: phi2 / radians, lon: normaliseLongitude(lon + dLambda / radians) };
  }

  function pathDistanceKm(points, radiusKm) {
    if (!Array.isArray(points) || points.length < 2) return 0;
    let total = 0;
    for (let index = 1; index < points.length; index += 1) {
      const distance = greatCircleDistanceKm(points[index - 1], points[index], radiusKm);
      if (distance == null) return null;
      total += distance;
    }
    return total;
  }

  /* Area of a closed spherical polygon in square kilometres: the standard
     signed sum over edges, which is exact on the sphere for polygons whose
     edges are short in longitude and is insensitive to winding. The
     closing edge is implied. */
  function sphericalPolygonAreaKm2(points, radiusKm) {
    if (!Array.isArray(points) || points.length < 3) return null;
    const radius = Number(radiusKm);
    if (!Number.isFinite(radius) || radius <= 0) return null;
    const rad = Math.PI / 180;
    let sum = 0;
    for (let index = 0; index < points.length; index += 1) {
      const from = points[index];
      const to = points[(index + 1) % points.length];
      const lat1 = Number(from.lat) * rad;
      const lat2 = Number(to.lat) * rad;
      if (!Number.isFinite(lat1) || !Number.isFinite(lat2)) return null;
      let dLon = (normaliseLongitude(to.lon) - normaliseLongitude(from.lon)) * rad;
      if (dLon > Math.PI) dLon -= 2 * Math.PI;
      if (dLon < -Math.PI) dLon += 2 * Math.PI;
      sum += dLon * (2 + Math.sin(lat1) + Math.sin(lat2));
    }
    return Math.abs(sum) * radius * radius / 2;
  }

  function unitVector(point) {
    const radians = Math.PI / 180.0;
    const lat = Number(point.lat) * radians;
    const lon = Number(point.lon) * radians;
    const cosLat = Math.cos(lat);
    return [cosLat * Math.cos(lon), cosLat * Math.sin(lon), Math.sin(lat)];
  }

  function normaliseVector(vector) {
    const length = Math.hypot(vector[0], vector[1], vector[2]);
    if (!(length > 0)) return null;
    return vector.map(value => value / length);
  }

  function cross(left, right) {
    return [
      left[1] * right[2] - left[2] * right[1],
      left[2] * right[0] - left[0] * right[2],
      left[0] * right[1] - left[1] * right[0],
    ];
  }

  /**
   * Sample the shorter great-circle arc. The deterministic antipodal fallback
   * matters because two exactly opposite clicks do not define a unique route.
   */
  function sampleGreatCircle(from, to, stepDegrees) {
    const sheet = flatSheet();
    if (sheet && from && to) {
      const { x, y } = sheetStep(from, to, sheet);
      const n = Math.max(1, Math.ceil(Math.max(Math.abs(x), Math.abs(y)) / (stepDegrees || 1)));
      return Array.from({ length: n + 1 }, (_, i) => ({
        lat: Number(from.lat) + y * i / n, lon: Number(from.lon) + x * i / n,
      }));
    }
    const angle = centralAngleRadians(from, to);
    if (angle == null) return [];
    const step = Math.max(0.25, Number(stepDegrees) || 2) * Math.PI / 180.0;
    const samples = Math.max(1, Math.min(720, Math.ceil(angle / step)));
    if (angle < 1e-12) {
      return [{ lat: Number(from.lat), lon: normaliseLongitude(from.lon) }];
    }
    const start = unitVector(from);
    const finish = unitVector(to);
    const cosine = Math.max(-1, Math.min(1,
      start[0] * finish[0] + start[1] * finish[1] + start[2] * finish[2]));
    let tangent = normaliseVector([
      finish[0] - cosine * start[0],
      finish[1] - cosine * start[1],
      finish[2] - cosine * start[2],
    ]);
    if (!tangent) {
      const reference = Math.abs(start[2]) < 0.9 ? [0, 0, 1] : [0, 1, 0];
      tangent = normaliseVector(cross(reference, start));
    }
    const result = [];
    for (let index = 0; index <= samples; index += 1) {
      const along = angle * index / samples;
      const vector = normaliseVector([
        Math.cos(along) * start[0] + Math.sin(along) * tangent[0],
        Math.cos(along) * start[1] + Math.sin(along) * tangent[1],
        Math.cos(along) * start[2] + Math.sin(along) * tangent[2],
      ]);
      result.push({
        lat: Math.asin(Math.max(-1, Math.min(1, vector[2]))) * 180.0 / Math.PI,
        lon: normaliseLongitude(Math.atan2(vector[1], vector[0]) * 180.0 / Math.PI),
      });
    }
    // Floating-point sampling should not rewrite the author's endpoints.
    result[0] = { lat: Number(from.lat), lon: normaliseLongitude(from.lon) };
    result[result.length - 1] = { lat: Number(to.lat), lon: normaliseLongitude(to.lon) };
    return result;
  }

  /** Split a geographic line at the map seam, adding matching edge points. */
  function splitAtAntimeridian(points) {
    if (!Array.isArray(points) || !points.length) return [];
    if (flatSheet()) return sheetSegments(points);
    // A flat sheet about another meridian is parted at its own seam.
    const lens = activeProjection();
    if (lens?.isAtlasProjection?.(lens.activeId?.())) {
      return lens.activeLineRuns(points.map(point => [point.lon, point.lat]));
    }
    if (lens?.activeMeridian?.()) {
      return lens.activeLineRuns(points.map(point => [point.lon, point.lat]), 360);
    }
    const first = {
      lat: Number(points[0].lat),
      lon: normaliseLongitude(points[0].lon),
    };
    const segments = [];
    let current = [first];
    let previous = first;
    for (const raw of points.slice(1)) {
      const next = { lat: Number(raw.lat), lon: normaliseLongitude(raw.lon) };
      let unwrapped = next.lon;
      const delta = unwrapped - previous.lon;
      if (delta > 180) unwrapped -= 360;
      else if (delta < -180) unwrapped += 360;
      if (Math.abs(delta) > 180) {
        // The sampled point itself can land exactly on -180 while arriving
        // from the east (or +180 from the west). Detect from the wrapped jump,
        // not only from an adjusted value outside the range, so that exact
        // seam hits still become two short edge segments.
        const edge = delta < -180 ? 180 : -180;
        const span = unwrapped - previous.lon;
        const ratio = span ? (edge - previous.lon) / span : 0;
        const latitude = previous.lat + (next.lat - previous.lat) * ratio;
        current.push({ lat: latitude, lon: edge });
        segments.push(current);
        current = [{ lat: latitude, lon: -edge }];
        if (Math.abs(next.lat - latitude) > 1e-10
            || Math.abs(next.lon + edge) > 1e-10) current.push(next);
      } else {
        current.push(next);
      }
      previous = next;
    }
    if (current.length) segments.push(current);
    return partAtSheetCuts(segments);
  }

  /* Geographic segments ({lat, lon} lists) parted again wherever they step
     between faces the active butterfly or icosahedron sheet has parted,
     each part carried to its lobe's edge (map-projection.js lineRuns), so a
     line drawn through latLonToPoint never runs over the sky between two
     lobes; unchanged on every other sheet. */
  function partAtSheetCuts(segments) {
    const projection = activeProjection();
    if (!projection?.activeLineRuns || !projection.activeOutlines?.()) return segments;
    return segments.flatMap(segment => (segment.length < 2 ? [segment] : projection.activeLineRuns(
      segment.map(point => [Number(point.lon), Number(point.lat)]))));
  }

  /** Great-circle display segments ready for an equirectangular SVG plate. */
  function greatCircleSegments(points, stepDegrees) {
    if (!Array.isArray(points) || points.length < 2) return [];
    if (flatSheet()) return sheetSegments(points);
    const sampled = [];
    for (let index = 1; index < points.length; index += 1) {
      const leg = sampleGreatCircle(points[index - 1], points[index], stepDegrees);
      if (leg.length) sampled.push(...(sampled.length ? leg.slice(1) : leg));
    }
    return splitAtAntimeridian(sampled).filter(segment => segment.length > 1);
  }

  /* A wall's symbol, in units of the width a map gives a wall: line width,
     tooth length, tooth width, tooth spacing (world/route_kinds.py
     WALL_SYMBOL, the same numbers every map draws with). */
  const WALL_SYMBOL = Object.freeze({
    great_wall: Object.freeze([1.0, 1.25, 1.25, 2.6]),
    sea_wall: Object.freeze([1.0, 2.0, 0.45, 1.9]),
    earthwork: Object.freeze([0.6, 1.0, 0.6, 1.4]),
  });

  /** A wall's teeth along a screen polyline ({x, y}, y downwards), as SVG
      path data: one short stroke every few units, from the line's edge out
      to the left of the way the wall was drawn (route_kinds.wall_ticks). */
  function wallTeethPath(points, kind, unit) {
    const [line, length, , spacing] = WALL_SYMBOL[kind] || WALL_SYMBOL.great_wall;
    const step = spacing * unit;
    if (!(step > 0) || !Array.isArray(points) || points.length < 2) return '';
    const edge = line * unit * 0.5;
    const reach = (line * 0.5 + length) * unit;
    let carry = step * 0.5;
    let d = '';
    for (let index = 1; index < points.length; index += 1) {
      const a = points[index - 1];
      const b = points[index];
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const run = Math.hypot(dx, dy);
      if (!(run > 1e-9)) continue;
      const ux = dx / run;
      const uy = dy / run;
      let at = carry;
      while (at <= run) {
        const x = a.x + ux * at;
        const y = a.y + uy * at;
        d += `M${(x + uy * edge).toFixed(2)},${(y - ux * edge).toFixed(2)}`
          + `L${(x + uy * reach).toFixed(2)},${(y - ux * reach).toFixed(2)}`;
        at += step;
      }
      carry = at - run;
    }
    return d;
  }

  return {
    FULL_FRAME,
    WALL_SYMBOL,
    wallTeethPath,
    normaliseFrame,
    containedRect,
    frameCropRect,
    geoRect,
    geoRectForImage,
    geoRectInLayout,
    withLayoutBatch,
    boxDuring,
    plateOverlayLayout,
    fitPlateOverlay,
    plateMarkMarkup,
    pointToLatLon,
    latLonToFraction,
    latLonToPoint,
    latLonToGridCell,
    normaliseLongitude,
    centralAngleRadians,
    borderReachKm,
    degreeKm,
    greatCircleDistanceKm,
    flatSheet,
    groundSheet,
    groundOffsetKm,
    groundPoint,
    groundCircle,
    groundPathKm,
    groundAreaKm2,
    sheetPointKm,
    sheetLatLon,
    sheetDistanceKm,
    sheetPointText,
    sheetMiddleText,
    openDisc,
    discPointKm,
    discLatLon,
    discPointText,
    shapedPointText,
    initialBearingDegrees,
    destinationPoint,
    rhumbLine,
    rhumbDestination,
    pathDistanceKm,
    sphericalPolygonAreaKm2,
    sampleGreatCircle,
    splitAtAntimeridian,
    greatCircleSegments,
  };
}));
