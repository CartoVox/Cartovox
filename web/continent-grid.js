/* CartoVox continent and region map grid: the World map's grid on a
   continent's or a region's own map.

   "add grid lines to continent and region maps too" (the owner, 5 November
   2026). The World map's grid (map-extras.js) draws its squares through the
   World map's projection; a continent or region map is drawn on its own
   Lambert azimuthal equal-area frame (map-projection-laea.js), so here the
   same lines -- parallels and meridians every chosen spacing, thinned while
   they would crowd, a heavier line every 10° (every 1° under a degree), the
   degrees where the view begins -- are traced through that frame and drawn
   on the viewer's canvas, crisp at any zoom. A region is often under a
   degree across, so its grid offers tenths and quarters of a degree; the
   spacings a map offers follow its size.

   The marked lines are the world's (presentation.json `graticule`, kept by
   map-extras.js `createLinesPanel`): its equator, tropics and polar circles
   from its tilt, and the author's own lines. A line marked here is marked on
   the World map too, and a region world's are kept with the region world,
   its parallels from its planet's tilt.

   The viewer (continent-maps.js) owns the canvas: it asks this module to
   paint and passes it the projection; the grid's switch, spacing and Lines
   sit in the viewer's bar. The grid's on/off and spacings are this window's
   (localStorage `cartovox.continentGrid`), as the World map's are.

   A disc world's map (docs/design/disc-worlds.md; the view's `disc`) has
   no degrees: its grid is rings round the hub every chosen distance and
   spokes every 30°, named in km and in degrees of bearing, and its own lines
   are rings at the distances the author gives. The disc's plane is centred
   on its hidden globe's pole, so a ring is a parallel and a spoke a
   meridian, drawn by the same tracing.

   Loads with the World workspace, before continent-maps.js. */
(function attachAtlasContinentGrid(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasContinentGrid = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function continentGridModule() {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-US's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
  const Extras = () => (typeof module !== 'undefined' && module.exports
    ? require('./map-extras.js') : globalThis.AtlasMapExtras);
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* Every spacing a continent or region map can offer, finest first: a
     region 50 miles across spans under a degree of an Earth-sized planet. */
  const SPACINGS = Object.freeze([0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30]);
  /* A map offers the spacings that put between 1.5 and 200 lines across it. */
  const FEWEST_LINES = 1.5;
  const MOST_LINES = 200;
  /* The spacing a map opens with puts about this many lines across it. */
  const OPENING_LINES = 10;
  const STORAGE_KEY = 'cartovox.continentGrid';
  /* The World map grid's inks (web/survey-sheet.css .map-grid-overlay). */
  const MINOR_INK = 'rgba(244, 236, 216, 0.42)';
  const MAJOR_INK = 'rgba(244, 236, 216, 0.7)';
  /* A meridian or parallel is traced through the frame in this many steps. */
  const SAMPLES = 96;
  // Hex width is flat side to flat side, as in world/hexcrawl.py.
  const HEX_PRESETS = Object.freeze({ metric: [2, 5, 10, 20, 40], imperial: [1, 3, 6, 12, 24] });
  const MAX_HEXES_DRAWN = 12000;
  const MIN_HEX_PIXELS = 7;
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;

  function hexWidthKm(width, system) {
    const km = Number(width) / Units.convert('distance-km', 1, system);
    return Number.isFinite(km) && km >= 1 && km <= 2000 ? Number(km.toFixed(9)) : null;
  }

  /* The typed width's bounds in the reader's unit, on the field's 0.001
     step. A number field's step counts from its min: 1 km in miles
     (0.621371...) left 12.5 mi between two allowed values, so a typed
     width in miles was refused. Rounded inward, every three-decimal width
     from 1 km to 2,000 km is allowed. */
  function hexWidthBounds(system) {
    const scale = Units.convert('distance-km', 1, system);
    return { min: Math.ceil(scale * 1000) / 1000, max: Math.floor(2000 * scale * 1000) / 1000 };
  }

  function hexRows(box, width) {
    const radius = width / Math.sqrt(3);
    const pitch = radius * 1.5;
    const first = Math.floor((box.top - radius) / pitch);
    const last = Math.ceil((box.bottom + radius) / pitch);
    const across = Math.ceil((box.right - box.left) / width) + 3;
    if ((last - first + 1) * across > MAX_HEXES_DRAWN) return null;
    return Array.from({ length: last - first + 1 }, (_, index) => {
      const row = first + index;
      const shift = (row & 1) * width / 2;
      return { y: row * pitch, left: Math.floor((box.left - shift) / width) * width + shift, across };
    });
  }

  function paintHexes(ctx, view, width, spacing, look) {
    const rows = hexRows(view.hexBounds, width);
    if (!rows) return null;
    const radius = width / Math.sqrt(3);
    const corners = [[0, -radius], [width/2, -radius/2], [width/2, radius/2],
      [0, radius], [-width/2, radius/2], [-width/2, -radius/2]];
    ctx.save();
    if (view.frame) {
      ctx.beginPath();
      ctx.rect(view.frame.x, view.frame.y, view.frame.width, view.frame.height);
      ctx.clip();
    }
    ctx.beginPath();
    let count = 0;
    // Each edge belongs to one hex. The coordinates stay in the saved map's
    // frame so a pan, zoom or a change of projection cannot shift the grid.
    for (const row of rows) {
      for (let col = 0; col < row.across; col += 1) {
        const x = row.left + col * width;
        const points = corners.slice(0, 4).map(([dx, dy]) => view.hexProject(x + dx, row.y + dy));
        for (let at = 1; at < points.length; at += 1) {
          const a = points[at - 1], b = points[at];
          if (!a || !b || Math.hypot(a[0] - b[0], a[1] - b[1]) > Math.max(80, spacing * 4)) continue;
          ctx.moveTo(...a);
          ctx.lineTo(...b);
          count += 1;
        }
      }
    }
    ctx.strokeStyle = look?.satellite ? 'rgba(244, 236, 216, .7)' : 'rgba(38, 48, 50, .65)';
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.restore();
    return count;
  }

  /* A disc's ring spacings, km, and the bearing between its spokes. */
  const DISC_SPACINGS = Object.freeze([25, 50, 100, 200, 250, 500, 1000]);
  const DISC_SPOKE_DEG = 30;

  /* A disc's plane distance from the hub as its globe's latitude, and back:
     the plane is equal-area round the pole, so r = 2R sin(colatitude / 2). */
  function discLatitude(km, radiusKm) {
    const share = Math.min(1, Math.max(0, Number(km) / (2 * (Number(radiusKm) || 1))));
    return 90 - 2 * Math.asin(share) * 180 / Math.PI;
  }

  function discDistance(lat, radiusKm) {
    return 2 * (Number(radiusKm) || 0) * Math.sin((90 - Number(lat)) * Math.PI / 360);
  }

  /* A spoke's bearing (clockwise from the top of the map) as its meridian:
     the plane's top is longitude 180 (frames.LAEAFrame centred on the pole). */
  function discLongitude(bearing) {
    return ((((180 - Number(bearing)) + 180) % 360) + 360) % 360 - 180;
  }

  /* The ring spacings a disc offers: two to twelve rings inside its rim. */
  function discSpacings(rimKm) {
    const rim = Number(rimKm) || 0;
    const fits = DISC_SPACINGS.filter(step => rim / step >= 2 && rim / step <= 12);
    return fits.length ? fits : [DISC_SPACINGS[rim / DISC_SPACINGS[0] < 2 ? 0 : DISC_SPACINGS.length - 1]];
  }

  /* A disc's grid: rings every `step` km inside the rim, each named, and the
     spokes, every 90° heavier. */
  function discPlan(disc, radiusKm, step) {
    const rim = Number(disc.rim_km) || 0;
    const lines = [];
    // Rings are named along the spoke to the left of the hub, spokes just
    // past the rim, over the Edge.
    const named = discLongitude(270);
    const past = discLatitude(rim * 1.025, radiusKm);
    for (let k = 1; k * step < rim - 1e-6 && lines.length < 200; k += 1) {
      const lat = discLatitude(k * step, radiusKm);
      lines.push({ axis: 'lat', value: lat, major: false,
        text: `${localeNumber((k * step))} km`, at: [named, lat] });
    }
    for (let bearing = 0; bearing < 360; bearing += DISC_SPOKE_DEG) {
      const lon = discLongitude(bearing);
      lines.push({ axis: 'lon', value: lon, major: bearing % 90 === 0, text: `${bearing}°`, at: [lon, past] });
    }
    return { step, thinned: false, lines };
  }

  /* The ground a disc's lines are traced over: every bearing, hub to rim. */
  function discSpan(disc, radiusKm) {
    return { west: -180, arc: 360, south: discLatitude(disc.rim_km, radiusKm), north: 90 };
  }

  function kmPerDegree(radiusKm) {
    return (Number(radiusKm) || 6371) * Math.PI / 180;
  }

  /* How many degrees of latitude the frame's longer side spans. */
  function frameExtentDeg(frame) {
    const km = Math.max(Number(frame.width) || 0, Number(frame.height) || 0) * (Number(frame.cell_km) || 0);
    return km / kmPerDegree(frame.radius_km);
  }

  /* The spacings a map of `extent` degrees offers; the finest alone when
     it is smaller still. */
  function offeredSpacings(extent) {
    const span = Number(extent) || 0;
    const fits = SPACINGS.filter(step => span / step >= FEWEST_LINES && span / step <= MOST_LINES);
    return fits.length ? fits : [span < SPACINGS[0] * FEWEST_LINES ? SPACINGS[0] : SPACINGS[SPACINGS.length - 1]];
  }

  /* The spacing a map opens with: the finest offered that puts no more
     than OPENING_LINES across it. */
  function openingSpacing(extent, offered = offeredSpacings(extent)) {
    const span = Number(extent) || 0;
    return offered.find(step => span / step <= OPENING_LINES) || offered[offered.length - 1];
  }

  /* Screen pixels per degree of latitude at a camera's scale (screen pixels
     per frame cell). */
  function pixelsPerDegree(frame, scale) {
    return (Number(scale) || 0) / (Number(frame.cell_km) || 1) * kmPerDegree(frame.radius_km);
  }

  /* A heavier line every degree under a degree, every 10° under 10°; the
     equator and the prime meridian are always heavier. */
  function majorSpacing(step) {
    return step < 1 ? 1 : step < 10 ? 10 : 0;
  }

  function multipleOf(value, every) {
    if (!(every > 0)) return false;
    const ratio = value / every;
    return Math.abs(ratio - Math.round(ratio)) < 1e-6;
  }

  /* The grid's lines in a view: `span` is what the view shows
     (map-extras.js visibleSpan), `chosen` the spacing asked for, `offered`
     the map's spacings and `ppd` screen pixels per degree. */
  function gridPlan(span, chosen, offered, ppd) {
    const wanted = offered.includes(Number(chosen)) ? Number(chosen) : offered[0];
    const fitted = Extras().fittedSpacing(wanted, ppd, SPACINGS);
    const step = fitted.step;
    const every = majorSpacing(step);
    const lines = [];
    if (!span) return { step, thinned: fitted.thinned, lines };
    for (const lat of valuesIn(span.south, span.north, step)) {
      if (Math.abs(lat) >= 90) continue;
      lines.push({ axis: 'lat', value: lat, major: lat === 0 || multipleOf(lat, every) });
    }
    const seen = new Set();
    for (const raw of valuesIn(span.west, span.west + span.arc, step)) {
      const lon = Math.round(((((raw + 180) % 360) + 360) % 360 - 180) * 1000) / 1000;
      if (seen.has(lon)) continue;
      seen.add(lon);
      lines.push({ axis: 'lon', value: lon, major: lon === 0 || multipleOf(lon, every) });
    }
    return { step, thinned: fitted.thinned, lines };
  }

  /* The multiples of `step` from `low` to `high`, each as an exact count
     of steps so a tenth of a degree does not drift. */
  function valuesIn(low, high, step) {
    const values = [];
    const first = Math.ceil(low / step - 1e-9);
    const last = Math.floor(high / step + 1e-9);
    for (let k = first; k <= last && values.length < 2000; k += 1) values.push(Math.round(k * step * 1000) / 1000);
    return values;
  }

  /* One line across a view through `project(lon, lat)` (screen pixels, or
     null where the frame does not reach): its pieces, each a run of points. */
  function traceLine(axis, value, span, project, samples = SAMPLES) {
    const pieces = [];
    let piece = [];
    for (let k = 0; k <= samples; k += 1) {
      const lon = axis === 'lat' ? span.west + span.arc * k / samples : value;
      const lat = axis === 'lat' ? value : span.south + (span.north - span.south) * k / samples;
      const at = project((((lon + 180) % 360) + 360) % 360 - 180, lat);
      if (!at || !Number.isFinite(at[0]) || !Number.isFinite(at[1])) {
        if (piece.length > 1) pieces.push(piece);
        piece = [];
        continue;
      }
      piece.push(at);
    }
    if (piece.length > 1) pieces.push(piece);
    return pieces;
  }

  function stroke(ctx, pieces) {
    ctx.beginPath();
    for (const piece of pieces) {
      piece.forEach(([x, y], i) => {
        if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y);
      });
    }
    ctx.stroke();
  }

  /* The marked lines' dashes, as the World map's grid draws them. */
  function markStyle(kind) {
    if (kind === 'tropic') return { width: 1.8, dash: [8, 5] };
    if (kind === 'polar') return { width: 2.2, dash: [2, 4] };
    return { width: 1.8, dash: [] };
  }

  /* The grid and the marked lines on a canvas in screen pixels (the
     caller's transform), and their names where they enter the view.
     `view` is { width, height, span, project, ppd, frame, avoid }: the
     lines stop at `frame` (the map's own rectangle on screen) and the
     names stand clear of the `avoid` rectangles (the bar over the map);
     `plan` from gridPlan (null for no squares); `marks` from map-extras.js
     markedLines. Returns how many squares' lines and marked lines it drew. */
  function paint(ctx, view, plan, marks, look = {}) {
    const { width, height, span, project, frame, avoid = [] } = view;
    if (!span) return { lines: 0, marks: 0 };
    let drawn = 0;
    const within = (box, x, y) => x >= box.x && x <= box.x + box.width && y >= box.y && y <= box.y + box.height;
    const screen = { x: 0, y: 0, width, height };
    // A line counts as drawn when some of it is on the map and in view.
    const shows = pieces => pieces.some(piece => piece.some(([x, y]) => within(screen, x, y)
      && (!frame || within(frame, x, y))));
    ctx.save();
    if (frame) {
      ctx.beginPath();
      ctx.rect(frame.x, frame.y, frame.width, frame.height);
      ctx.clip();
    }
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    ctx.setLineDash([]);
    for (const major of [false, true]) {
      const pieces = [];
      for (const line of plan?.lines || []) {
        if (line.major !== major) continue;
        const traced = traceLine(line.axis, line.value, span, project);
        if (shows(traced)) drawn += 1;
        pieces.push(...traced);
      }
      ctx.strokeStyle = major ? MAJOR_INK : MINOR_INK;
      ctx.lineWidth = major ? 1.4 : 1;
      if (pieces.length) stroke(ctx, pieces);
    }
    let marked = 0;
    for (const mark of marks || []) {
      const pieces = traceLine(mark.axis, mark.value, span, project, SAMPLES * 2);
      if (!pieces.length) continue;
      if (shows(pieces)) marked += 1;
      const style = markStyle(mark.kind);
      ctx.strokeStyle = mark.ink;
      ctx.globalAlpha = 0.95;
      ctx.lineWidth = style.width;
      ctx.setLineDash(style.dash);
      stroke(ctx, pieces);
    }
    ctx.globalAlpha = 1;
    ctx.setLineDash([]);
    // The degrees where the view begins, and each marked line's name.
    const labels = [];
    if (plan) {
      const every = Extras().labelSpacing(plan.step, view.ppd);
      for (const line of plan.lines) {
        // A disc's lines carry their own names (km, bearing).
        if (line.text) {
          labels.push({ axis: line.axis, value: line.value, text: line.text, kind: 'degrees', at: line.at });
        } else if (!plan.planar && every && multipleOf(line.value, every)) {
          labels.push({ axis: line.axis, value: line.value, text: Extras().degreesText(line.axis, line.value), kind: 'degrees' });
        }
      }
    }
    (marks || []).forEach(mark => labels.push({ ...mark, text: mark.name }));
    // A name is set where its line first shows on the map, clear of the bar
    // and of any panel over the map (`view.cover`, found where a name would
    // lie under one): "the sculpt terrain box covers up the latitude
    // markings" (Delta V16 tester).
    ctx.font = `600 11px ${look.sans || 'Archivo, sans-serif'}`;
    ctx.lineWidth = 3;
    ctx.strokeStyle = look.halo || 'rgba(8, 12, 20, 0.8)';
    const covers = [...avoid];
    for (const label of labels) {
      if (!label.text) continue;
      const textWidth = ctx.measureText(label.text).width;
      const boxAt = ([sx, sy]) => {
        const x = sx + (label.axis === 'lat' ? 2 : 4);
        const y = sy + (label.axis === 'lat' ? -2 : 0);
        return { x, y: label.axis === 'lat' ? y - 12 : y, width: textWidth, height: 12 };
      };
      const overlaps = (box, other) => box.x < other.x + other.width && other.x < box.x + box.width
        && box.y < other.y + other.height && other.y < box.y + box.height;
      const toScreen = (lon, lat) => {
        const at = project(lon, lat);
        if (!at || (frame && !within(frame, at[0], at[1]))) return [NaN, NaN];
        const labelBox = boxAt(at);
        // The canvas clips both grids to the frame. Move the whole name
        // inside that clip, including the halo around the letters.
        if (plan?.planar && frame && (!within(frame, labelBox.x - 2, labelBox.y - 2)
            || !within(frame, labelBox.x + labelBox.width + 2, labelBox.y + labelBox.height + 2))) return [NaN, NaN];
        if (covers.some(box => overlaps(labelBox, box))) return [NaN, NaN];
        return at;
      };
      for (let tries = 0; tries < 6; tries += 1) {
        const spot = label.at ? toScreen(label.at[0], label.at[1])
          : Extras().lineEntry(label.axis, label.value, span, toScreen, width, height);
        if (!spot || !Number.isFinite(spot[0])) break;
        const box = boxAt(spot);
        const cover = view.cover?.(box);
        if (cover) {
          covers.push(cover);
          continue;
        }
        ctx.fillStyle = label.ink || (label.kind === 'degrees' ? 'rgba(244, 236, 216, 0.85)' : 'rgb(244, 236, 216)');
        ctx.textAlign = 'left';
        ctx.textBaseline = label.axis === 'lat' ? 'bottom' : 'top';
        ctx.strokeText(label.text, box.x, label.axis === 'lat' ? box.y + 12 : box.y);
        ctx.fillText(label.text, box.x, label.axis === 'lat' ? box.y + 12 : box.y);
        break;
      }
    }
    ctx.restore();
    return { lines: drawn, marks: marked };
  }

  /* A short fingerprint of the marked lines, so a reprojected sheet's
     address changes when they do (its picture is cached by address). */
  function marksKey(marks) {
    const text = JSON.stringify((marks || []).map(mark => [mark.axis, mark.value, mark.ink, mark.kind]));
    let hash = 5381;
    for (let i = 0; i < text.length; i += 1) hash = ((hash * 33) ^ text.charCodeAt(i)) >>> 0;
    return hash.toString(36);
  }

  function spacingLabel(step) {
    return `${step}°`;
  }

  /* The grid's card and its state. `viewer`:
     current() (the open map: info, camera, worldId, region), view() (the
     screen: width, height, project, unproject), redraw(), stage(). */
  function create({ doc, win, viewer }) {
    const el = id => doc.getElementById(id);
    const appState = () => globalThis.AtlasHelpers?.appState?.() || win.state || {};
    const worldId = () => viewer.current()?.worldId || null;
    const grid = { on: false, size: { continent: '', region: '', disc: '' },
      mode: {}, hex: {}, nodes: {}, lines: null, built: false };

    function remembered() {
      try {
        const saved = JSON.parse(win.localStorage.getItem(STORAGE_KEY) || '{}') || {};
        grid.on = saved.on === true;
        for (const kind of ['continent', 'region']) {
          if (SPACINGS.includes(Number(saved[kind]))) grid.size[kind] = String(Number(saved[kind]));
        }
        if (DISC_SPACINGS.includes(Number(saved.disc))) grid.size.disc = String(Number(saved.disc));
        if (Extras().sheetChoices(Infinity).includes(Number(saved.sheet))) grid.size.sheet = String(saved.sheet);
        for (const kind of ['continent', 'region', 'disc', 'sheet']) {
          if (saved.mode?.[kind] === 'hex') grid.mode[kind] = 'hex';
          const km = hexWidthKm(saved.hex?.[kind], 'metric');
          if (km) grid.hex[kind] = km;
        }
      } catch (_error) { /* private mode, or a damaged record */ }
    }

    function remember() {
      try {
        win.localStorage.setItem(STORAGE_KEY, JSON.stringify({ on: grid.on, ...grid.size,
          mode: grid.mode, hex: grid.hex }));
      } catch (_error) { /* private mode */ }
    }

    function disc() {
      return viewer.current()?.info?.disc || null;
    }

    const flat = () => viewer.current()?.info?.frame?.sheet;

    function kind() {
      if (flat()) return 'sheet';
      if (disc()) return 'disc';
      return viewer.current()?.region ? 'region' : 'continent';
    }

    const hexMode = () => grid.mode[kind()] === 'hex';
    const hexKm = () => grid.hex[kind()] || hexWidthKm(HEX_PRESETS[Units.current()][2], Units.current());

    function setMode(mode) {
      grid.mode[kind()] = mode === 'hex' ? 'hex' : 'square';
      if (hexMode()) grid.hex[kind()] ??= hexKm();
      setOn(true);
    }

    function saveHexWidth(width) {
      const km = hexWidthKm(width, Units.current());
      if (km) {
        grid.hex[kind()] = km;
        remember();
        syncControls();
        viewer.redraw();
      }
    }

    function offered() {
      if (disc()) return discSpacings(disc().rim_km);
      const frame = viewer.current()?.info?.frame;
      if (frame?.sheet) return Extras().sheetChoices(Math.max(frame.width, frame.height) * frame.cell_km);
      return frame ? offeredSpacings(frameExtentDeg(frame)) : SPACINGS.slice(3);
    }

    /* The spacing chosen for this kind of map, when this map offers it;
       else the one it opens with. */
    function chosen() {
      const choices = offered();
      const asked = Number(grid.size[kind()]);
      if (choices.includes(asked)) return asked;
      // A disc opens with about five rings.
      if (disc()) return choices.find(step => Number(disc().rim_km) / step <= 6) || choices[choices.length - 1];
      const frame = viewer.current()?.info?.frame;
      if (frame?.sheet) return choices.find(n => n >= Math.max(frame.width, frame.height) * frame.cell_km / 10) || choices.at(-1);
      return frame ? openingSpacing(frameExtentDeg(frame), choices) : choices[0];
    }

    /* The world's presentation as the page holds it: the marked lines and
       the parallels its tilt draws. */
    function presentation() {
      return appState().mapPresentation || null;
    }

    /* The marked lines: a disc's are the author's own rings (lines of its
       globe's latitude), named by their distance from the hub; its globe's
       tropics and meridians mean nothing on it. */
    function marks() {
      const shown = disc();
      if (!shown) return Extras().markedLines(presentation(), t);
      const radius = viewer.current()?.info?.frame?.radius_km;
      return (presentation()?.graticule?.lines || [])
        .filter(line => line.shown !== false && line.axis !== 'lon' && Number.isFinite(Number(line.value)))
        .map(line => ({ axis: 'lat', value: Number(line.value), kind: 'own',
          name: line.name || t('{distance} km from the hub', {
            distance: localeNumber(Math.round(discDistance(line.value, radius))) }),
          ink: Extras().GRATICULE_INKS?.[line.colour] || Extras().GRATICULE_INKS?.red || 'rgb(214, 64, 64)' }));
    }

    /* The Lines panel's rings on a disc: a distance from the hub kept as its
       globe's latitude (map-extras.js createLinesPanel `ring`). */
    function ring() {
      const shown = disc();
      if (!shown) return null;
      const radius = viewer.current()?.info?.frame?.radius_km;
      return {
        rimKm: Number(shown.rim_km),
        toLatitude: km => discLatitude(km, radius),
        toKm: lat => discDistance(lat, radius),
      };
    }

    /* The spacing and Lines in a grid card where the World map's stands,
       at the top of the map (one map shell); Map aids' Grid switches it. */
    function build() {
      if (grid.built) return;
      const host = el('map-viewport');
      if (!host || !Extras()?.createLinesPanel) return;
      grid.built = true;
      const make = (tag, className, attrs = {}) => {
        const node = doc.createElement(tag);
        if (className) node.className = className;
        Object.entries(attrs).forEach(([key, value]) => {
          if (key === 'text') node.textContent = value; else node.setAttribute(key, value);
        });
        return node;
      };
      const card = make('div', 'map-grid-card continent-grid', { id: 'continent-grid', role: 'group',
        'aria-label': t('Map grid'), hidden: '' });
      grid.nodes.card = card;
      grid.nodes.title = make('strong', null, { text: t('Grid') });
      grid.nodes.size = make('select', 'map-grid-pick', { id: 'continent-grid-size', 'aria-label': t('Grid cell size'),
        'data-tip': 'Squares are degrees of latitude and longitude, finer than a degree on a small region.' });
      grid.lines = Extras().createLinesPanel({
        doc, win, t, id: 'continent-grid-lines-panel', worldId,
        presentation, ring,
        changed: () => viewer.redraw(),
        measure: () => viewer.measure?.(),
      });
      const option = (value, caption) => make('option', null, { value, text: t(caption) });
      const mode = make('select', 'map-grid-pick', { id: 'continent-grid-mode', 'aria-label': t('Grid shape') });
      mode.append(option('square', 'Graticule'), option('hex', 'Hexes'));
      const preset = make('select', 'map-grid-pick', { id: 'continent-hex-preset', 'aria-label': t('Hex width preset') });
      const width = make('input', 'map-grid-pick continent-hex-width', { id: 'continent-hex-width',
        type: 'number', inputmode: 'decimal', step: '0.001' });
      const hexControls = make('div', 'continent-hex-controls');
      const units = make('label', null, { for: width.id });
      const exportButton = make('button', 'text-btn', { type: 'button',
        id: 'continent-hex-export', text: t('Export hex map') });
      hexControls.append(preset, width, units, exportButton);
      Object.assign(grid.nodes, { mode, preset, width, units, hexControls, exportButton });
      grid.nodes.note = make('span', 'map-grid-note', { role: 'status' });
      card.append(grid.nodes.title, mode, grid.nodes.size, grid.lines.toggle, hexControls, grid.nodes.note, grid.lines.panel);
      host.appendChild(card);
      // The map under the card pans on a press: the card keeps its own.
      for (const type of ['pointerdown', 'mousedown', 'wheel', 'dblclick', 'click']) {
        card.addEventListener(type, event => event.stopPropagation());
      }
      mode.addEventListener('change', () => setMode(mode.value));
      preset.addEventListener('change', () => {
        if (preset.value === 'custom') width.focus();
        else saveHexWidth(preset.value);
      });
      width.addEventListener('change', () => {
        if (width.validity.valid && width.value) saveHexWidth(width.value);
        else width.reportValidity();
      });
      exportButton.addEventListener('click', () => viewer.exportHex?.(hexKm()));
      if (win.MutationObserver) {
        new win.MutationObserver(() => {
          if (viewer.current() && grid.on) { syncControls(); viewer.redraw(); }
        }).observe(doc.documentElement, { attributes: true, attributeFilter: ['data-unit-system'] });
      }
      grid.nodes.size.addEventListener('change', () => {
        grid.size[kind()] = grid.nodes.size.value;
        remember();
        viewer.redraw();
      });
      card.addEventListener('keydown', event => {
        if (event.key === 'Escape' && grid.lines.isOpen()) {
          event.preventDefault();
          event.stopPropagation();
          grid.lines.setOpen(false);
          grid.lines.toggle.focus?.();
        }
      });
    }

    function syncControls() {
      build();
      if (!grid.built) return;
      grid.nodes.card.hidden = !grid.on || !viewer.current();
      if (!grid.on) grid.lines.setOpen(false);
      const choices = offered().map(String);
      const key = [kind(), Units.current(), ...choices].join(',');
      if (grid.nodes.size.dataset.choices !== key) {
        grid.nodes.size.replaceChildren(...choices.map(value => {
          const option = doc.createElement('option');
          option.value = value;
          option.textContent = flat() ? Extras().sheetDistance(Number(value)) : disc() ? `${localeNumber(Number(value))} km` : spacingLabel(value);
          return option;
        }));
        grid.nodes.size.dataset.choices = key;
      }
      grid.nodes.size.value = String(chosen());
      const hex = hexMode();
      const nodes = grid.nodes;
      nodes.mode.value = hex ? 'hex' : 'square';
      nodes.size.hidden = hex;
      nodes.mode.options[0].textContent = flat() ? t('Squares') : t('Graticule');
      nodes.size.dataset.tip = flat() ? t('Grid spacing on the sheet, measured from its centre.')
        : disc() ? t('Grid spacing on the disc, measured from the hub.')
        : t('Squares are degrees of latitude and longitude, finer than a degree on a small region.');
      grid.lines.toggle.hidden = hex || Boolean(flat());
      if (grid.lines.toggle.hidden) grid.lines.setOpen(false);
      nodes.hexControls.hidden = !hex;
      if (hex) {
        const system = Units.current();
        const unit = t(Units.unit('distance-km', system));
        const match = HEX_PRESETS[system].find(width => hexWidthKm(width, system) === hexKm());
        if (nodes.preset.dataset.system !== system) {
          nodes.preset.replaceChildren(...[...HEX_PRESETS[system], 'custom'].map(width => {
            const option = doc.createElement('option');
            option.value = String(width);
            option.textContent = width === 'custom' ? t('Custom')
              : Units.format('distance-km', hexWidthKm(width, system), { system });
            return option;
          }));
          nodes.preset.dataset.system = system;
        }
        nodes.preset.value = match === undefined ? 'custom' : String(match);
        nodes.width.value = String(Number(Units.convert('distance-km', hexKm(), system).toFixed(3)));
        const bounds = hexWidthBounds(system);
        nodes.width.min = String(bounds.min);
        nodes.width.max = String(bounds.max);
        // HTML measures a numeric step from min. One kilometre in miles is
        // fractional, so a fixed 0.001 step would reject even 2.5 miles.
        nodes.width.step = win.AtlasFormatting?.decimalStep(nodes.width.value, nodes.width.min) || 'any';
        nodes.width.setAttribute('aria-label', t('Hex width ({unit})', { unit }));
        nodes.units.textContent = unit;
      }
      el('btn-map-grid')?.setAttribute('aria-pressed', String(grid.on));
      grid.lines.sync();
    }

    function setOn(on) {
      grid.on = Boolean(on);
      remember();
      syncControls();
      viewer.redraw();
    }

    /* The grid and the marked lines over the map as the viewer shows it;
       the stage says what was drawn (data-grid-step, -lines, -marks). */
    function paintOver(ctx, look) {
      const current = viewer.current();
      const stage = viewer.stage();
      if (!current || !grid.on) {
        for (const key of ['step', 'mode', 'lines', 'marks']) stage?.removeAttribute(`data-grid-${key}`);
        return;
      }
      const view = viewer.view();
      if (hexMode()) {
        const hex = viewer.hexView?.();
        const km = hexKm();
        const spacing = km / (hex?.kmPerPixel || Infinity);
        const width = km / current.info.frame.cell_km;
        const drawn = spacing >= MIN_HEX_PIXELS && hex ? paintHexes(ctx, hex, width, spacing, look) : null;
        grid.nodes.note.textContent = drawn === null ? t('Zoom in to see hexes at this size.') : '';
        stage?.setAttribute('data-grid-step', String(km));
        stage?.setAttribute('data-grid-mode', 'hex');
        stage?.setAttribute('data-grid-lines', String(drawn || 0));
        stage?.setAttribute('data-grid-marks', '0');
        return;
      }
      stage?.setAttribute('data-grid-mode', 'square');
      const shown = disc();
      const span = shown ? discSpan(shown, current.info.frame.radius_km)
        : Extras().visibleSpan(view.width, view.height, view.unproject);
      const ppd = pixelsPerDegree(current.info.frame, current.camera.scale);
      const plan = shown ? discPlan(shown, current.info.frame.radius_km, chosen())
        : flat() ? Extras().sheetPlan(flat(), chosen(), current.camera.scale / current.info.frame.cell_km, span)
        : gridPlan(span, chosen(), offered(), ppd);
      const drawn = paint(ctx, { ...view, span, ppd }, plan, flat() ? [] : marks(), look);
      if (grid.nodes.note) {
        grid.nodes.note.textContent = plan.thinned
          ? flat() ? t('Showing every {step}. Zoom in for {chosen}.', {
            step: Extras().sheetDistance(plan.step), chosen: Extras().sheetDistance(chosen()) })
          : t('Showing every {step}°: zoom in for {chosen}°', { chosen: chosen(), step: plan.step })
          : '';
      }
      stage?.setAttribute('data-grid-step', String(plan.step));
      stage?.setAttribute('data-grid-lines', String(drawn.lines));
      stage?.setAttribute('data-grid-marks', String(drawn.marks));
    }

    /* A reprojected sheet's grid, drawn by the server: its spacing and the
       marked lines' fingerprint, or nothing while the grid is off. */
    function sheetQuery() {
      if (!grid.on || !viewer.current() || flat() || hexMode()) return '';
      return `&grid=${encodeURIComponent(chosen())}&marks=${marksKey(marks())}`;
    }

    /* The grid an export carries: its spacing while it is on, else null. */
    function exportGrid() {
      if (!grid.on || !viewer.current() || hexMode()) return null;
      // A disc's export draws its own rings (world/large_maps.py disc_graticule).
      return { step: disc() || flat() ? null : chosen() };
    }

    /* A map opened, or the viewer closed. */
    function sync() {
      if (viewer.current()) {
        syncControls();
        return;
      }
      grid.lines?.setOpen(false);
      if (grid.nodes.card) grid.nodes.card.hidden = true;
    }

    remembered();
    return {
      sync, setOn, setMode, hexMode, hexKm, toggle: () => setOn(!grid.on), isOn: () => grid.on, paintOver, sheetQuery, exportGrid,
      spacing: () => chosen(), offered,
      closeLines: () => {
        if (!grid.lines?.isOpen()) return false;
        grid.lines.setOpen(false);
        return true;
      },
    };
  }

  return Object.freeze({
    create, SPACINGS, kmPerDegree, frameExtentDeg, offeredSpacings, openingSpacing, pixelsPerDegree,
    majorSpacing, gridPlan, traceLine, paint, marksKey, STORAGE_KEY, HEX_PRESETS, hexWidthKm, hexWidthBounds, hexRows,
    DISC_SPACINGS, discLatitude, discDistance, discLongitude, discSpacings, discPlan, discSpan,
  });
}));
