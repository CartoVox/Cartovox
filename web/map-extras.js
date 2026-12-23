/* CartoVox map extras: minimap, split view, and the time strip.

   Three instruments that sit on the World map without changing how the map
   itself pans, zooms or loads:

     * the minimap: the whole world in a corner, the visible window drawn on
       it, click or drag to jump;
     * split view: a second generated map on the same stage, clipped at a
       divider you drag, so two readings of one world line up exactly --
       or stacked over the first at an opacity, so they read as one map
       ("I'd love to be able to stack Köppen view with mountain ridge lines
       and rivers", tester round 2026-09-23);
     * the time strip: Chronicle eras (and a Deep Time history when one is
       saved) scrubbed over the map -- events of the era drawn in place, the
       geological frame of the era shown beneath.

   The stage (`#map-container`) carries the pan/zoom transform. Everything
   drawn here lives inside it, so it moves with the map for free; the
   minimap reads the transform back through the image's screen rectangle. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapExtras = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-US's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  const PLAY_INTERVAL_MS = 1600;

  /* The world plate is equirectangular and drawn with object-fit: contain,
     so the plate's box inside the stage is the largest 2:1 (or the image's
     own ratio) rectangle centred in it. */
  function plateBox(stageWidth, stageHeight, naturalWidth, naturalHeight) {
    const ratio = naturalWidth > 0 && naturalHeight > 0 ? naturalWidth / naturalHeight : 2;
    let width = stageWidth;
    let height = width / ratio;
    if (height > stageHeight) { height = stageHeight; width = height * ratio; }
    return {
      left: (stageWidth - width) / 2, top: (stageHeight - height) / 2, width, height,
    };
  }

  function lonLatToPlate(lon, lat) {
    const projection = typeof globalThis !== 'undefined' ? globalThis.AtlasMapProjection : null;
    if (projection?.isActive?.()) {
      const fraction = projection.activeToFraction(lon, lat);
      return { x: fraction.x * 1000, y: fraction.y * 500 };
    }
    return { x: (Number(lon) + 180) / 360 * 1000, y: (90 - Number(lat)) / 180 * 500 };
  }

  /* Sheet fractions to degrees on the active projection; null off the world. */
  function plateFractionToLonLat(fx, fy) {
    const projection = typeof globalThis !== 'undefined' ? globalThis.AtlasMapProjection : null;
    if (projection?.isActive?.()) return projection.activeFromFraction(fx, fy);
    return { lon: fx * 360 - 180, lat: 90 - fy * 180 };
  }

  /* The grid's pattern in plate units (1000 x 500 for the whole world). */
  function gridPatternMarkup(mode, sizeValue, radiusKm, sheet = null) {
    if (mode === 'square') {
      const step = Number(sizeValue) || 10;
      const unit = step / 360 * 1000;
      return {
        width: unit, height: unit,
        shapes: `<path d="M ${unit.toFixed(3)} 0 L 0 0 L 0 ${unit.toFixed(3)}" />`,
      };
    }
    const km = Number(sizeValue) || 500;
    const degrees = km / (2 * Math.PI * radiusKm / 360);
    const w = sheet ? km / sheet.width_km * 1000 : degrees / 360 * 1000;             // across flats, pointy-top
    const r = w / Math.sqrt(3);                  // circumradius
    const vertical = sheet ? sheet.width_km / (2 * sheet.height_km) : 1;
    const h = 3 * r * vertical;                             // two rows per tile
    const hex = (cx, cy) => {
      const points = [];
      for (let k = 0; k < 6; k += 1) {
        const angle = Math.PI / 6 + k * Math.PI / 3;
        points.push(`${(cx + r * Math.cos(angle)).toFixed(3)},${((cy + r * Math.sin(angle)) * vertical).toFixed(3)}`);
      }
      return `<polygon points="${points.join(' ')}" />`;
    };
    return {
      width: w, height: h,
      shapes: hex(w / 2, r) + hex(0, r * 2.5) + hex(w, r * 2.5),
    };
  }

  /* A square graticule drawn through the active projection, in plate units:
     every `step` degrees a meridian and a parallel, sampled each degree so
     they curve with an Equal Earth or Robinson sheet and end at the world's
     own edge, broken where the sheet cuts them (sheetTracer). `majorEvery`
     degrees (or only the equator and the prime meridian) are heavier.
     Returns '' when no projection is active: the plain sheet uses the
     cheaper pattern. */
  function projectedGraticule(step, projection, majorEvery = 0) {
    if (!projection?.isActive?.()) return { lines: '', major: '' };
    const spacing = Math.max(1, Number(step) || 10);
    const { meridian, parallel, seam, mercator } = sheetTracer(projection);
    let lines = '';
    const first = Math.ceil((seam + 0.001) / spacing) * spacing;
    for (let lon = first; lon < seam + 360; lon += spacing) lines += meridian(lon);
    lines += meridian(seam + 0.001) + meridian(seam + 359.999);
    for (let lat = -90 + spacing; lat < 90; lat += spacing) {
      if (mercator && Math.abs(lat) > 75) continue;
      lines += parallel(lat);
    }
    let major = `${meridian(0)} ${parallel(0)}`;
    if (majorEvery > 0) {
      const from = Math.ceil((seam + 0.001) / majorEvery) * majorEvery;
      for (let lon = from; lon < seam + 360; lon += majorEvery) if (lon % 360) major += meridian(lon);
      for (let lat = -90 + majorEvery; lat < 90; lat += majorEvery) {
        if (lat && !(mercator && Math.abs(lat) > 75)) major += parallel(lat);
      }
    }
    return { lines: lines.trim(), major: major.trim() };
  }

  /* The square grid's spacings in degrees, finest first. */
  const GRID_SPACINGS = Object.freeze([1, 2, 5, 10, 15, 30]);
  /* Lines closer than this on screen are a grey wash, not a grid. */
  const GRID_MIN_GAP_PX = 6;
  /* Degree labels stand at least this far apart. */
  const GRID_LABEL_GAP_PX = 56;
  const MAX_OWN_LINES = 40;
  /* The inks of the marked lines: the world's parallels, then the author's
     palette (world/presentation.py MARKED_LINE_INKS draws the exports in
     the same). Readable over sea and land, as the measurements are. */
  const GRATICULE_INKS = Object.freeze({
    equator: '#f2c86d', tropic: '#ffa25c', polar: '#8fd3ff',
    red: '#ff6b6b', gold: '#f2c86d', blue: '#6cc4ff', green: '#74e3a6', violet: '#c9a7ff', white: '#f4ecd8',
  });
  const LINE_COLOURS = Object.freeze([['red', 'Red'], ['gold', 'Gold'], ['blue', 'Blue'], ['green', 'Green'],
    ['violet', 'Violet'], ['white', 'White']]);

  const plainText = (key, values = {}) => key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* The spacing the square grid is drawn at: the chosen one, or the
     nearest wider one whose lines stand GRID_MIN_GAP_PX apart at this zoom,
     so a 1° grid zoomed out is a grid and not a grey wash. `spacings` are
     the grid's own, finest first (a region's go finer than a degree). */
  function fittedSpacing(chosen, pixelsPerDegree, spacings = GRID_SPACINGS) {
    const wanted = spacings.includes(Number(chosen)) ? Number(chosen) : 10;
    const gap = Number(pixelsPerDegree) || 0;
    const fits = spacings.find(step => step >= wanted && step * gap >= GRID_MIN_GAP_PX);
    const step = fits || spacings[spacings.length - 1];
    return { step: Math.max(step, wanted), thinned: Math.max(step, wanted) !== wanted };
  }

  /* Fine squares have a heavier line every 10°; coarser ones keep the
     equator and the prime meridian heavier, as they always have. */
  function majorSpacing(step) {
    return Number(step) < 10 ? 10 : 0;
  }

  /* The spacing of the degree labels: the lines drawn, or as many of them
     as stand GRID_LABEL_GAP_PX apart. */
  function labelSpacing(step, pixelsPerDegree) {
    const gap = Number(pixelsPerDegree) || 0;
    // Whole multiples of the step, a tenth or a quarter of a degree too.
    const multiple = every => Math.abs(every / step - Math.round(every / step)) < 1e-6;
    const candidates = [0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 90].filter(every => every >= step && multiple(every));
    return candidates.find(every => every * gap >= GRID_LABEL_GAP_PX) || candidates[candidates.length - 1] || 0;
  }

  // Sheet coordinates share the inspector's origin at the centre. Only
  // the projector uses frame degrees, never the spacing or the labels.
  const SHEET_STEPS = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000, 100000];
  const Units = typeof module !== 'undefined' && module.exports ? require('./units.js') : globalThis.AtlasUnits;
  function sheetDistance(km) {
    return Units.format('distance-km', km, { digits: Units.current() === 'imperial' && Math.abs(km) < 10 ? 1 : 0 });
  }

  function sheetChoices(extentKm) {
    return SHEET_STEPS.filter(step => step === 1 || step < extentKm / 2);
  }

  function sheetPlan(sheet, chosen, pixelsPerKm, span = null, labels = true) {
    const {width_km: width, height_km: height} = sheet;
    const fitted = fittedSpacing(chosen, pixelsPerKm, SHEET_STEPS);
    const step = fitted.step;
    const stride = Math.max(1, Math.ceil(GRID_LABEL_GAP_PX / (step * pixelsPerKm || 1)));
    const lines = [];
    function axisLines(axis, length, degrees, lo, hi) {
      const scale = length / degrees;
      const start = Math.ceil(Math.max(lo * scale, -length / 2) / step);
      const end = Math.floor(Math.min(hi * scale, length / 2) / step);
      for (let i = start; i <= end && lines.length < 4000; i++) {
        const km = i * step;
        lines.push({axis, value: km / scale, major: i % 5 === 0,
          text: labels && i % stride === 0 ? (axis === 'lat' ? 'Y ' : 'X ') + sheetDistance(km) : ''});
      }
    }
    axisLines('lat', height, 180, span?.south ?? -90, span?.north ?? 90);
    const west = span?.west ?? -180;
    const east = west + (span?.arc ?? 360);
    axisLines('lon', width, 360, west, east);
    if (west < -180) axisLines('lon', width, 360, west + 360, 180);
    if (east > 180) axisLines('lon', width, 360, -180, east - 360);
    return {...fitted, lines, planar: true};
  }

  function sheetPaths(plan) {
    const paths = {lines: '', major: '', clip: null};
    for (const line of plan.lines) {
      paths[line.major ? 'major' : 'lines'] += line.axis === 'lat'
        ? `M 0 ${(250 - line.value * 500 / 180).toFixed(4)} H 1000 `
        : `M ${(500 + line.value * 1000 / 360).toFixed(4)} 0 V 500 `;
    }
    return paths;
  }

  function formatDegrees(value, digits = 2) {
    const scale = 10 ** digits;
    return String(Math.round(Math.abs(Number(value) || 0) * scale) / scale);
  }

  /* "66.5° N", "45° W", "0°". */
  function degreesText(axis, value, digits = 2) {
    const number = Number(value) || 0;
    const shown = formatDegrees(number, digits);
    if (Number(shown) === 0) return '0°';
    const side = axis === 'lat' ? (number > 0 ? 'N' : 'S') : (number > 0 ? 'E' : 'W');
    return `${shown}° ${side}`;
  }

  /* The lines marked over the grid, from the world's presentation: its
     equator, tropics and polar circles when they are switched on, then the
     author's shown lines. Each is { axis, value, name, kind, ink }. */
  function markedLines(presentation, t = plainText) {
    const graticule = presentation?.graticule || {};
    const rows = [];
    if (graticule.parallels) {
      for (const row of presentation?.parallels?.rows || []) {
        const latitude = degreesText('lat', row.lat, 1);
        const name = row.kind === 'equator' ? t('Equator')
          : row.kind === 'tropic' ? t('Tropic {latitude}', { latitude })
            : t('Polar circle {latitude}', { latitude });
        rows.push({ axis: 'lat', value: Number(row.lat), name, kind: row.kind, ink: GRATICULE_INKS[row.kind] });
      }
    }
    for (const line of graticule.lines || []) {
      if (line.shown === false) continue;
      rows.push({ axis: line.axis === 'lon' ? 'lon' : 'lat', value: Number(line.value),
        name: line.name || degreesText(line.axis, line.value), kind: 'own',
        ink: GRATICULE_INKS[line.colour] || GRATICULE_INKS.red });
    }
    return rows.filter(row => Number.isFinite(row.value));
  }

  /* Meridians and parallels traced through the active projection (or the
     plain sheet), in plate units. A line is broken where the sheet cuts it:
     a jump across the sheet, or a step whose middle does not land between
     its ends (a butterfly's fold, where both ends sit on the sheet but on
     lobes the fold has parted). */
  function sheetTracer(projection) {
    const active = Boolean(projection?.isActive?.());
    const centre = active ? Number(projection.centreLongitude?.()) || 0 : 0;
    const point = active
      ? (lon, lat) => {
        const f = projection.activeToFraction(lon, lat);
        return [f.x * 1000, f.y * 500];
      }
      : (lon, lat) => [(lon + 180) / 360 * 1000, (90 - lat) / 180 * 500];
    const atlas = active && projection.isAtlasProjection?.(projection.activeId?.());
    const trace = samples => {
      if (atlas) {
        const runs = projection.activeLineRuns(samples.map(([, , lon, lat]) => [lon, lat]), 1);
        return runs.map(run => run.map(({ lon, lat }, i) => {
          const [x, y] = point(lon, lat);
          return ` ${i ? 'L' : 'M'} ${x.toFixed(3)} ${y.toFixed(3)}`;
        }).join('')).join('');
      }
      let d = '';
      let previous = null;
      for (const sample of samples) {
        const [x, y, lon, lat] = sample;
        if (!Number.isFinite(x) || !Number.isFinite(y)) { previous = null; continue; }
        let broken = previous && Math.hypot(x - previous[0], y - previous[1]) > 60;
        if (previous && !broken && active && Number.isFinite(lon)) {
          broken = Boolean(projection.activeTears?.(previous[2], previous[3], lon, lat));
        }
        if (previous && !broken && Number.isFinite(lon)) {
          const [mx, my] = point((lon + previous[2]) / 2, (lat + previous[3]) / 2);
          broken = Math.hypot(mx - (x + previous[0]) / 2, my - (y + previous[1]) / 2) > 4;
        }
        d += `${!previous || broken ? ' M' : ' L'} ${x.toFixed(1)} ${y.toFixed(1)}`;
        previous = sample;
      }
      return d;
    };
    const sampled = (lon, lat) => atlas ? [0, 0, lon, lat] : [...point(lon, lat), lon, lat];
    // Meridians run between the seam's two sides, never on the seam itself.
    const seam = centre - 180;
    const meridian = lon => {
      const samples = [];
      for (let lat = -90; lat <= 90; lat += 1) samples.push(sampled(lon, lat));
      return trace(samples);
    };
    const parallel = lat => {
      const samples = [];
      for (let k = 0; k <= 360; k += 1) samples.push(sampled(seam + Math.min(359.999, Math.max(0.001, k)), lat));
      return trace(samples);
    };
    const mercator = active && ['mercator', 'web-mercator'].includes(projection.activeId?.());
    return { meridian, parallel, seam, mercator };
  }

  /* One marked line through the sheet as shown: a parallel, or a meridian
     (on the seam, both of its edges). '' where the sheet does not reach it. */
  function sheetLine(axis, value, projection) {
    const tracer = sheetTracer(projection);
    const degrees = Number(value);
    if (!Number.isFinite(degrees)) return '';
    if (axis === 'lat') {
      if (Math.abs(degrees) >= 90 || (tracer.mercator && Math.abs(degrees) > 75.9)) return '';
      return tracer.parallel(degrees).trim();
    }
    const offset = (((degrees - tracer.seam) % 360) + 360) % 360;
    if (offset < 0.001 || offset > 359.999) {
      return `${tracer.meridian(tracer.seam + 0.001)} ${tracer.meridian(tracer.seam + 359.999)}`.trim();
    }
    return tracer.meridian(tracer.seam + offset).trim();
  }

  /* The heavier lines of the plain sheet, straight: the equator and the
     prime meridian, and every `every` degrees when fine squares want it. */
  function plainMajor(every = 0) {
    const parts = ['M 0 250 H 1000', 'M 500 0 V 500'];
    if (every > 0) {
      for (let lon = -180 + every; lon < 180; lon += every) {
        if (lon) parts.push(`M ${((lon + 180) / 360 * 1000).toFixed(3)} 0 V 500`);
      }
      for (let lat = -90 + every; lat < 90; lat += every) {
        if (lat) parts.push(`M 0 ${((90 - lat) / 180 * 500).toFixed(3)} H 1000`);
      }
    }
    return parts.join(' ');
  }

  /* What of the world a window shows, from a few points of it turned back
     into degrees: its latitudes, and the arc of longitudes it spans (the
     whole circle when it shows the world round). Null off the world. */
  function visibleSpan(width, height, fromScreen) {
    const lats = [];
    const lons = [];
    for (let i = 0; i <= 8; i += 1) {
      for (let j = 0; j <= 8; j += 1) {
        const at = fromScreen(width * i / 8, height * j / 8);
        if (!at || !Number.isFinite(at.lat) || !Number.isFinite(at.lon)) continue;
        lats.push(at.lat);
        lons.push((((at.lon + 180) % 360) + 360) % 360 - 180);
      }
    }
    if (!lats.length) return null;
    const sorted = [...new Set(lons.map(lon => Math.round(lon * 1000) / 1000))].sort((a, b) => a - b);
    // The arc is the circle less its widest empty gap; a world seen whole
    // (or a pole in view) leaves no gap wide enough to be outside it.
    let west = -180;
    let arc = 360;
    if (sorted.length > 1) {
      let widest = 360 - (sorted[sorted.length - 1] - sorted[0]);
      let after = sorted[0];
      for (let k = 1; k < sorted.length; k += 1) {
        const gap = sorted[k] - sorted[k - 1];
        if (gap > widest) { widest = gap; after = sorted[k]; }
      }
      if (widest > 60 && Math.max(...lats.map(Math.abs)) < 80) { west = after; arc = 360 - widest; }
    }
    const pad = Math.max(1, arc / 8);
    const south = Math.max(-90, Math.min(...lats) - 2);
    const north = Math.min(90, Math.max(...lats) + 2);
    return {
      south, north, west: arc >= 360 ? -180 : west - pad, arc: Math.min(360, arc + 2 * pad),
      lons(every) {
        const values = [];
        const start = Math.ceil(this.west / every) * every;
        for (let lon = start; lon < this.west + this.arc && values.length < 361; lon += every) {
          const wrapped = (((lon + 180) % 360) + 360) % 360 - 180;
          if (!values.includes(wrapped)) values.push(wrapped);
        }
        return values;
      },
    };
  }

  function multiplesIn(low, high, every) {
    const values = [];
    for (let value = Math.ceil(low / every) * every; value <= high && values.length < 181; value += every) {
      values.push(Math.round(value * 1000) / 1000);
    }
    return values;
  }

  /* What stands over a label on a map ("the sculpt terrain box covers up
     the latitude markings", Delta V16 tester): `label` is the label's box
     ({left, top, right, bottom}) in the pixels of the surface whose client
     rectangle is `box`. The box, in the same pixels, of the panel, bar or
     card over any of its corners, or null where the map shows there.
     `isMap(element)` says what is the map's own (its picture and what is
     drawn on it): those never hide a name. */
  function coverOver(doc, win, label, box, isMap) {
    if (typeof doc?.elementFromPoint !== 'function') return null;
    const corners = [[label.left + 1, label.top + 1], [label.right - 1, label.top + 1],
      [label.left + 1, label.bottom - 1], [label.right - 1, label.bottom - 1]];
    for (const [x, y] of corners) {
      const hit = doc.elementFromPoint(box.left + x, box.top + y);
      const panel = hit && !isMap(hit) ? coveringPanel(doc, win, hit, box, box.left + x, box.top + y) : null;
      if (!panel) continue;
      const rect = panel.getBoundingClientRect();
      return { left: rect.left - box.left, top: rect.top - box.top,
        right: rect.right - box.left, bottom: rect.bottom - box.top };
    }
    return null;
  }

  /* The panel `hit` belongs to: its outermost box still smaller than most
     of the map (not the page's layout), still over the point (x, y) that
     was hit, and not a full-view layer the clicks pass through; null when
     even `hit` is that large. A popover standing outside its card (the
     grid's Lines) is its own cover: the card's box would not hold the
     name's spot, and the name stayed under the popover. */
  function coveringPanel(doc, win, hit, box, x, y) {
    const most = box.width * box.height * 0.7;
    const area = node => {
      const rect = node.getBoundingClientRect();
      return rect.width * rect.height;
    };
    const holds = node => {
      const rect = node.getBoundingClientRect();
      return x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom;
    };
    let panel = hit;
    while (panel.parentElement && panel.parentElement !== doc.body && panel.parentElement !== doc.documentElement) {
      const parent = panel.parentElement;
      if (area(parent) > most || !holds(parent) || win?.getComputedStyle?.(parent)?.pointerEvents === 'none') break;
      panel = parent;
    }
    return area(panel) > most ? null : panel;
  }

  /* Where a line enters a window: the leftmost point of a parallel and the
     topmost of a meridian that lie inside it, in window pixels. */
  function lineEntry(axis, value, span, toScreen, width, height) {
    const inside = ([x, y]) => Number.isFinite(x) && Number.isFinite(y)
      && x >= 4 && x <= width - 48 && y >= 16 && y <= height - 6;
    let best = null;
    const steps = 160;
    for (let k = 0; k <= steps; k += 1) {
      const spot = axis === 'lat'
        ? toScreen((((span.west + span.arc * k / steps + 180) % 360) + 360) % 360 - 180, value)
        : toScreen(value, span.south + (span.north - span.south) * k / steps);
      if (!inside(spot)) continue;
      if (!best || (axis === 'lat' ? spot[0] < best[0] : spot[1] < best[1])) best = spot;
    }
    return best;
  }

  /* The grid the screen shows, as lines in plate units (1000 × 500), for a
     drawing that is saved rather than shown (the vector map, the map saved
     as shown). The screen tiles an SVG pattern; a saved picture has no pattern to tile, so
     each tile is laid down here: the same squares from the same corner, the
     same three hexes per tile. `clip` is the world's outline the hexes stay
     inside on an oval sheet, as on screen. */
  function gridLines(mode, sizeValue, radiusKm, projection, sheet = null) {
    if (mode !== 'square' && mode !== 'hex') return null;
    if (mode === 'square') {
      const graticule = projectedGraticule(sizeValue, projection, majorSpacing(sizeValue));
      if (graticule.lines) return { lines: graticule.lines, major: graticule.major, clip: null };
    }
    const pattern = gridPatternMarkup(mode, sizeValue, radiusKm, sheet);
    const { width: w, height: h } = pattern;
    const across = Math.ceil(1000 / w) + 1;
    const down = Math.ceil(500 / h) + 1;
    const parts = [];
    if (mode === 'square') {
      // The right and bottom edges are the left and top again (the seam,
      // the pole): drawn once, at the left and top.
      for (let k = 0; k * w < 1000 - 1e-6; k += 1) parts.push(`M ${(k * w).toFixed(3)} 0 V 500`);
      for (let k = 0; k * h < 500 - 1e-6; k += 1) parts.push(`M 0 ${(k * h).toFixed(3)} H 1000`);
      return { lines: parts.join(' '), major: plainMajor(majorSpacing(sizeValue)), clip: null };
    }
    const r = w / Math.sqrt(3);
    const ry = sheet ? h / 3 : r;
    const hex = (cx, cy) => {
      const points = [];
      for (let k = 0; k < 6; k += 1) {
        const angle = Math.PI / 6 + k * Math.PI / 3;
        points.push(`${(cx + r * Math.cos(angle)).toFixed(3)} ${(cy + ry * Math.sin(angle)).toFixed(3)}`);
      }
      return `M ${points.join(' L ')} Z`;
    };
    for (let row = 0; row < down; row += 1) {
      for (let column = 0; column < across; column += 1) {
        const x = column * w;
        const y = row * h;
        parts.push(hex(x + w / 2, y + ry), hex(x, y + ry * 2.5), hex(x + w, y + ry * 2.5));
      }
    }
    const outline = projectedOutline(projection);
    return { lines: parts.join(' '), major: '', clip: outline ? [].concat(outline) : null };
  }

  /* The world's outline on the active projection, for clipping a hex grid
     to an oval sheet; '' where the sheet is its own outline. The double disk
     is two outlines, returned as a list. */
  function projectedOutline(projection) {
    const id = projection?.activeId?.();
    const faces = projection?.isActive?.() ? projection.activeOutlines?.() : null;
    if (faces) {
      return faces.map(face => face.map(([x, y]) => `${(x * 1000).toFixed(1)},${(y * 500).toFixed(1)}`).join(' '));
    }
    if (projection?.isActive?.() && id === 'gott') {
      const disk = cx => Array.from({ length: 180 }, (_, k) => {
        const a = k / 180 * Math.PI * 2;
        return `${(cx + Math.cos(a) * 250).toFixed(1)},${(250 + Math.sin(a) * 250).toFixed(1)}`;
      }).join(' ');
      return [disk(250), disk(750)];
    }
    if (!projection?.isActive?.() || !['equal-earth', 'robinson', 'mollweide'].includes(id)) return '';
    const centre = Number(projection.centreLongitude?.()) || 0;
    const points = [];
    const add = (lon, lat) => {
      const f = projection.activeToFraction(lon, lat);
      points.push(`${(f.x * 1000).toFixed(1)},${(f.y * 500).toFixed(1)}`);
    };
    for (let lat = 90; lat >= -90; lat -= 1) add(centre - 179.999, lat);
    for (let lat = -90; lat <= 90; lat += 1) add(centre + 179.999, lat);
    return points.join(' ');
  }

  function makeNode(doc, tag, className, attrs = {}) {
    const node = doc.createElement(tag);
    if (className) node.className = className;
    Object.entries(attrs).forEach(([key, value]) => {
      if (value == null) return;
      if (key === 'text') node.textContent = value;
      else node.setAttribute(key, value);
    });
    return node;
  }

  /* "45° N · Mid-latitudes", or the degrees alone. */
  function lineTitle(line) {
    const where = degreesText(line.axis, line.value);
    return line.name ? `${where} · ${line.name}` : where;
  }

  /* A grid card's Lines toggle and popover: the world's parallels, the
     author's own lines, and the way to Measure for "i cant measure this
     island". The lines are the world's, kept in its presentation, so the
     World map's grid and a continent's or region's (continent-grid.js) show
     and change one list. `presentation()` is the world's presentation as
     the page holds it, `changed()` redraws the grid the card belongs to,
     `measure()` starts measuring on the map shown and `place(panel)` sets
     the popover where it opens. */
  function createLinesPanel({ doc, win, t, id, worldId, presentation, changed, measure, ring = () => null,
    place = null }) {
    const make = (tag, className, attrs) => makeNode(doc, tag, className, attrs);
    const own = { saving: false, listed: '' };
    const n = {};
    const toggle = make('button', 'map-grid-mode map-grid-lines-toggle', { type: 'button', text: t('Lines'),
      'aria-expanded': 'false', 'aria-controls': id,
      'data-tip': 'Mark the tropics and polar circles, or lines of latitude and longitude of your own.' });
    const panel = make('div', 'map-grid-lines-panel', { id, hidden: '' });
    const parallels = make('label', 'map-grid-check');
    n.parallels = make('input', null, { type: 'checkbox' });
    parallels.append(n.parallels, make('span', null, { text: t('Tropics and polar circles') }));
    n.parallelsNote = make('p', 'map-grid-hint');
    n.ownTitle = make('strong', 'map-grid-lines-title', { text: t('Your lines') });
    n.list = make('ul', 'map-grid-line-list');
    const form = make('form', 'map-grid-line-form');
    n.axis = make('select', 'map-grid-pick', { 'aria-label': t('Line of') });
    n.axis.append(make('option', null, { value: 'lat', text: t('Latitude') }),
      make('option', null, { value: 'lon', text: t('Longitude') }));
    n.value = make('input', 'map-grid-field map-grid-degrees', { type: 'number', step: '0.001', min: '-90', max: '90',
      required: '', inputmode: 'decimal', placeholder: '66.5', 'aria-label': t('Degrees') });
    n.name = make('input', 'map-grid-field map-grid-name', { type: 'text', maxlength: '60',
      placeholder: t('Name (optional)'), 'aria-label': t('Line name') });
    n.colour = make('select', 'map-grid-pick', { 'aria-label': t('Line colour') });
    LINE_COLOURS.forEach(([value, label]) => n.colour.appendChild(make('option', null, { value, text: t(label) })));
    n.add = make('button', 'map-grid-mode', { type: 'submit', text: t('Add line') });
    form.append(n.axis, n.value, n.colour, n.name, n.add);
    n.status = make('p', 'map-grid-hint map-grid-line-status', { role: 'status' });
    const measureRow = make('p', 'map-grid-hint map-grid-measure');
    n.measure = make('button', 'map-grid-link', { type: 'button', text: t('Measure distance') });
    measureRow.append(make('span', null, { text: t('To measure an island or a voyage:') }), ' ', n.measure);
    panel.append(parallels, n.parallelsNote, n.ownTitle, n.list, form, n.status, measureRow);
    toggle.addEventListener('click', () => setOpen(panel.hidden));
    n.parallels.addEventListener('change', () => save({ ...saved(), parallels: n.parallels.checked }));
    n.axis.addEventListener('change', () => {
      const lat = n.axis.value === 'lat';
      n.value.min = lat ? '-90' : '-180';
      n.value.max = lat ? '90' : '180';
      n.value.placeholder = lat ? '66.5' : '-45';
    });
    form.addEventListener('submit', event => {
      event.preventDefault();
      addLine();
    });
    n.measure.addEventListener('click', () => {
      setOpen(false);
      measure?.();
    });

    function setOpen(open) {
      panel.hidden = !open;
      toggle.setAttribute('aria-expanded', String(Boolean(open)));
      if (open) {
        place?.(panel);
        sync();
      }
    }

    /* The world's saved marked lines, as the presentation holds them. */
    function saved() {
      const graticule = presentation()?.graticule || {};
      return { parallels: Boolean(graticule.parallels), lines: (graticule.lines || []).map(line => ({ ...line })) };
    }

    /* A disc world's map (continent-grid.js `ring`): its lines are rings
       at a distance from the hub, kept as its hidden globe's latitude; its
       globe's tropics and meridians mean nothing on it. */
    function syncRing(rings) {
      parallels.hidden = Boolean(rings);
      n.parallelsNote.hidden = Boolean(rings);
      n.axis.hidden = Boolean(rings);
      if (rings) {
        n.axis.value = 'lat';
        n.value.min = '1';
        n.value.max = String(Math.floor(rings.rimKm));
        n.value.placeholder = String(Math.round(rings.rimKm / 2));
        n.value.setAttribute('aria-label', t('Distance from the hub in km'));
        toggle.setAttribute('data-tip', t('Mark rings at a distance from the hub, or lines of your own.'));
      } else {
        n.value.setAttribute('aria-label', t('Degrees'));
        toggle.setAttribute('data-tip', t('Mark the tropics and polar circles, or lines of latitude and longitude of your own.'));
      }
    }

    function title(line) {
      const rings = ring();
      if (!rings || line.axis === 'lon') return lineTitle(line);
      const where = t('{distance} km from the hub', {
        distance: localeNumber(Math.round(rings.toKm(line.value))) });
      return line.name ? `${where} · ${line.name}` : where;
    }

    function sync() {
      if (panel.hidden) return;
      const shown = presentation() || {};
      const current = saved();
      syncRing(ring());
      const sky = shown.parallels || null;
      const tilt = Number(sky?.tilt_deg);
      n.parallels.checked = current.parallels;
      n.parallels.disabled = own.saving || !worldId();
      if (!sky) n.parallelsNote.textContent = '';
      else if (!(tilt >= 0.05)) {
        n.parallelsNote.textContent = t('This world has no axial tilt, so it has no tropics or polar circles: only its equator.');
      } else {
        n.parallelsNote.textContent = t('Tilt {tilt}°: the tropics at {tropic}, the polar circles at {polar}.', {
          tilt: formatDegrees(tilt, 1), tropic: `${formatDegrees(tilt, 1)}°`, polar: `${formatDegrees(90 - tilt, 1)}°` });
      }
      n.list.hidden = !current.lines.length;
      n.add.disabled = own.saving || !worldId() || current.lines.length >= MAX_OWN_LINES;
      // The list is built again only when the lines change, so a redraw
      // of the grid never takes the focus from a row.
      const listed = `${worldId()}|${own.saving}|${Boolean(ring())}|${JSON.stringify(current.lines)}`;
      if (listed === own.listed) return;
      own.listed = listed;
      n.list.replaceChildren();
      current.lines.forEach(line => {
        const row = make('li', 'map-grid-line-row');
        const box = make('input', null, { type: 'checkbox',
          'aria-label': t('Show {line}', { line: title(line) }) });
        box.checked = line.shown !== false;
        const swatch = make('span', 'map-grid-swatch');
        swatch.style.background = GRATICULE_INKS[line.colour] || GRATICULE_INKS.red;
        const text = make('span', 'map-grid-line-name', { text: title(line) });
        const remove = make('button', 'map-grid-link', { type: 'button', text: t('Remove'),
          'aria-label': t('Remove {line}', { line: title(line) }) });
        box.addEventListener('change', () => {
          const next = saved();
          next.lines = next.lines.map(other => (other.id === line.id ? { ...other, shown: box.checked } : other));
          save(next);
        });
        remove.addEventListener('click', () => {
          const next = saved();
          next.lines = next.lines.filter(other => other.id !== line.id);
          save(next);
        });
        box.disabled = own.saving;
        remove.disabled = own.saving;
        row.append(box, swatch, text, remove);
        n.list.appendChild(row);
      });
    }

    function addLine() {
      const rings = ring();
      if (rings) {
        // A ring: so many km from the hub, inside the rim.
        const km = Number(String(n.value.value).replace(',', '.'));
        if (String(n.value.value).trim() === '' || !Number.isFinite(km) || km <= 0 || km >= rings.rimKm) {
          n.status.textContent = t('A ring is between 0 and {rim} km from the hub.', {
            rim: localeNumber(Math.floor(rings.rimKm)) });
          n.value.focus?.();
          return;
        }
        const next = saved();
        if (next.lines.length >= MAX_OWN_LINES) return;
        const lineId = `line-${Date.now().toString(36)}-${Math.floor(Math.random() * 1e6).toString(36)}`;
        next.lines.push({ id: lineId, axis: 'lat', value: Math.round(rings.toLatitude(km) * 1e4) / 1e4,
          name: n.name.value.trim().slice(0, 60), colour: n.colour.value, shown: true });
        save(next).then(done => {
          if (!done) return;
          n.value.value = '';
          n.name.value = '';
        });
        return;
      }
      const axis = n.axis.value === 'lon' ? 'lon' : 'lat';
      const value = Number(String(n.value.value).replace(',', '.'));
      const limit = axis === 'lat' ? 90 : 180;
      if (String(n.value.value).trim() === '' || !Number.isFinite(value) || Math.abs(value) > limit
          || (axis === 'lat' && Math.abs(value) > 89.99)) {
        n.status.textContent = axis === 'lat'
          ? t('A latitude is between -90 and 90 degrees: 66.5 is north, -66.5 south.')
          : t('A longitude is between -180 and 180 degrees: 45 is east, -45 west.');
        n.value.focus?.();
        return;
      }
      const next = saved();
      if (next.lines.length >= MAX_OWN_LINES) return;
      const lineId = `line-${Date.now().toString(36)}-${Math.floor(Math.random() * 1e6).toString(36)}`;
      next.lines.push({ id: lineId, axis, value: Math.round(value * 100) / 100, name: n.name.value.trim().slice(0, 60),
        colour: n.colour.value, shown: true });
      save(next).then(done => {
        if (!done) return;
        n.value.value = '';
        n.name.value = '';
      });
    }

    /* Keep the world's marked lines: the whole set, in its presentation.
       The maps themselves are not redrawn; only the grid is. */
    async function save(value) {
      const world = worldId();
      if (!world || own.saving) return false;
      // Shown at once, and put back if the world will not keep it.
      const held = presentation();
      const before = held?.graticule;
      if (held) held.graticule = value;
      own.saving = true;
      n.status.textContent = t('Saving…');
      sync();
      try {
        const response = await win.fetch(`/api/worlds/${encodeURIComponent(world)}/presentation`, {
          method: 'PATCH', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ graticule: value }) });
        const body = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(body.error || t('The server answered {status}.', { status: response.status }));
        if (worldId() !== world) return false;
        const current = presentation();
        if (current) {
          if (body.graticule) current.graticule = body.graticule; else delete current.graticule;
        }
        n.status.textContent = '';
        return true;
      } catch (error) {
        const current = worldId() === world ? presentation() : null;
        if (current?.graticule === value) {
          if (before) current.graticule = before; else delete current.graticule;
        }
        n.status.textContent = t('The lines could not be saved. {error}', { error: error.message });
        return false;
      } finally {
        own.saving = false;
        changed?.();
        sync();
      }
    }

    return { toggle, panel, setOpen, sync, isOpen: () => !panel.hidden };
  }

  function createApi(doc, win) {
    let active = false;
    let observer = null;
    let resizer = null;
    /* The cards at the top right grow and shrink with what they say (an HD
       region's title, its caption, a note), and the planet below them has
       to follow, or a card that grew after it was measured covers it. */
    let cardResizer = null;
    /* The clearance is written at the next frame, never inside a resize
       observation: writing it there moved the planet (which the panel mover
       observes) after its observation had been delivered, and WebKit reported
       "ResizeObserver loop completed with undelivered notifications". */
    let clearanceFrame = 0;
    function queueCardClearance() {
      if (clearanceFrame) return;
      clearanceFrame = (win.requestAnimationFrame || (fn => win.setTimeout(fn, 16)))(() => {
        clearanceFrame = 0;
        syncCardClearance();
      });
    }
    function watchCard(node) {
      if (!node || typeof win.ResizeObserver !== 'function') return;
      if (!cardResizer) cardResizer = new win.ResizeObserver(queueCardClearance);
      cardResizer.observe(node);
    }
    const nodes = {};
    const appState = Helpers.appState;
    const g = name => (typeof win[name] === 'function' ? win[name] : null);
    const el = id => doc.getElementById(id);
    const viewport = () => el('map-viewport');
    const stage = () => el('map-container');
    const image = () => el('active-map-img');
    const worldId = () => appState().activeWorldId || null;
    // The cards' words in the interface language (web/interface-language.js);
    // their tips are said when they show (ui-hints.js).
    const t = (key, values = {}) => win.AtlasInterfaceLanguage?.t?.(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    function make(tag, className, attrs = {}) {
      return makeNode(doc, tag, className, attrs);
    }

    /* Where the picture is really drawn inside the stage: the image's own
       laid-out box (transform-free, so zoom and pan carry the overlay with
       it) with the sheet contained in it at its natural proportions. The
       stage's size was only a stand-in for that box, and an overlay fitted
       from it, or before the picture had a size, stayed on a stale box --
       the tester's grid that stopped short of the map's edges until another
       view happened to refit it. */
    function currentPlate() {
      const host = stage();
      const img = image();
      if (!host || !img) return null;
      const width = Number(img.offsetWidth) || host.clientWidth;
      const height = Number(img.offsetHeight) || host.clientHeight;
      const box = plateBox(width, height, img.naturalWidth, img.naturalHeight);
      if (!img.offsetWidth) return box;
      return { left: (Number(img.offsetLeft) || 0) + box.left, top: (Number(img.offsetTop) || 0) + box.top,
        width: box.width, height: box.height };
    }

    /* Whether the picture in the stage has its size yet. */
    function imageReady() {
      const img = image();
      return !img || !img.getAttribute?.('src') || Boolean(img.naturalWidth && img.naturalHeight);
    }

    function fitToPlate(node) {
      const plate = currentPlate();
      if (!plate || !node) return;
      node.style.left = `${plate.left}px`;
      node.style.top = `${plate.top}px`;
      node.style.width = `${plate.width}px`;
      node.style.height = `${plate.height}px`;
    }

    /* ------------------------------------------------------------ toolbar */
    /* The page's own aids stand in web/index.html, so the dock gathers them
       before this module loads with the World workspace; one missing (a
       bare test page) is made here. */
    function hudButton(id, label, tip) {
      const existing = el(id);
      if (existing) return existing;
      const tools = viewport()?.querySelector('.map-hud-tools');
      if (!tools) return null;
      // Its words are catalogue messages, said in the interface language
      // and again whenever it changes (web/interface-language.js); the tip
      // is said when it shows (ui-hints.js).
      const button = make('button', 'hud-action', {
        id, type: 'button', 'aria-pressed': 'false', 'data-tip': tip, 'aria-label': label,
        'data-i18n': label, 'data-i18n-attrs': 'aria-label',
      });
      button.textContent = label;
      const zoom = tools.querySelector('.zoom-controls');
      if (zoom) tools.insertBefore(button, zoom); else tools.appendChild(button);
      return button;
    }

    /* ============================================================ minimap */
    const mini = { on: false, card: null, img: null, frame: null, drag: false };

    function ensureMinimap() {
      if (mini.card) return mini.card;
      const host = viewport();
      if (!host) return null;
      mini.card = make('div', 'map-minimap', { hidden: '', 'aria-label': t('Minimap'), role: 'group' });
      mini.img = make('img', 'map-minimap-img', { alt: '' });
      mini.frame = make('div', 'map-minimap-frame');
      const hint = make('span', 'map-minimap-hint', { text: 'Drag to move the view' });
      /* Its own way off the map. Until now the minimap closed only from the
         Tools menu that opened it, which is two clicks away and not obvious
         to be the same button. */
      const close = make('button', 'map-minimap-close', { type: 'button', 'aria-label': t('Close minimap'), 'data-tip': 'Close the minimap', 'data-panel-close': '', text: '×' });
      close.addEventListener('pointerdown', event => event.stopPropagation());
      close.addEventListener('click', () => setMinimap(false));
      const heading = make('div', 'map-instrument-heading map-minimap-head');
      heading.append(make('span', '', {'data-i18n': 'Minimap', text: t('Minimap')}), close);
      // The viewport frame uses percentages of the image, independently of
      // its toolbar and the space around it when the instrument is docked.
      const sheet = make('div', 'map-minimap-sheet');
      sheet.append(mini.img, mini.frame, hint);
      mini.card.append(heading, sheet);
      host.appendChild(mini.card);
      const jump = event => {
        const box = mini.img.getBoundingClientRect();
        if (!box.width) return;
        const fx = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
        const fy = Math.min(1, Math.max(0, (event.clientY - box.top) / box.height));
        centreOn(fx, fy);
      };
      sheet.addEventListener('pointerdown', event => {
        if (event.button !== 0) return;
        event.preventDefault();
        mini.drag = true;
        sheet.setPointerCapture?.(event.pointerId);
        jump(event);
      });
      sheet.addEventListener('pointermove', event => { if (mini.drag) jump(event); });
      const stop = () => { mini.drag = false; };
      sheet.addEventListener('pointerup', stop);
      sheet.addEventListener('pointercancel', stop);
      return mini.card;
    }

    /* Put the image point (fx, fy) at the viewport centre by moving the pan
       the map already owns, then let the map clamp and redraw itself. */
    function centreOn(fx, fy) {
      const img = image();
      const host = viewport();
      const st = appState();
      if (!img || !host || !st.mapPan) return;
      const plate = plateRectOnScreen();
      if (!plate) return;
      const box = host.getBoundingClientRect();
      const targetX = plate.left + fx * plate.width;
      const targetY = plate.top + fy * plate.height;
      st.mapPan = {
        x: st.mapPan.x + (box.left + box.width / 2 - targetX),
        y: st.mapPan.y + (box.top + box.height / 2 - targetY),
      };
      g('clampPan')?.();
      g('updateMapTransform')?.();
      syncMinimap();
    }

    /* The plate's rectangle on screen: the image's box shrunk to the plate
       it contains (object-fit: contain leaves letterbox around it). */
    function plateRectOnScreen() {
      const img = image();
      if (!img?.naturalWidth) return null;
      const box = img.getBoundingClientRect();
      if (!box.width) return null;
      const plate = plateBox(box.width, box.height, img.naturalWidth, img.naturalHeight);
      return { left: box.left + plate.left, top: box.top + plate.top, width: plate.width, height: plate.height };
    }

    function syncMinimap() {
      if (!mini.on || !mini.card) return;
      const img = image();
      const host = viewport();
      if (!img?.src || !host) return;
      if (mini.img.getAttribute('src') !== img.getAttribute('src')) mini.img.src = img.src;
      const plate = plateRectOnScreen();
      if (!plate) return;
      const box = host.getBoundingClientRect();
      const left = Math.max(0, (box.left - plate.left) / plate.width);
      const top = Math.max(0, (box.top - plate.top) / plate.height);
      const right = Math.min(1, (box.right - plate.left) / plate.width);
      const bottom = Math.min(1, (box.bottom - plate.top) / plate.height);
      mini.frame.style.left = `${(left * 100).toFixed(2)}%`;
      mini.frame.style.top = `${(top * 100).toFixed(2)}%`;
      mini.frame.style.width = `${(Math.max(0, right - left) * 100).toFixed(2)}%`;
      mini.frame.style.height = `${(Math.max(0, bottom - top) * 100).toFixed(2)}%`;
      mini.card.classList.toggle('is-whole', left <= 0.001 && top <= 0.001 && right >= 0.999 && bottom >= 0.999);
    }

    function setMinimap(on) {
      ensureMinimap();
      if (!mini.card) return;
      const planet = el('btn-toggle-planet');
      if (on && planet?.getAttribute('aria-pressed') === 'true') planet.click();
      mini.on = on;
      mini.card.hidden = !on;
      el('btn-map-minimap')?.setAttribute('aria-pressed', String(on));
      try { win.localStorage.setItem('cartovox.mapMinimap', on ? 'on' : 'off'); } catch (_error) { /* private mode */ }
      if (on) syncMinimap();
    }

    /* ========================================================== split view */
    const split = { on: false, img: null, divider: null, pick: null, labels: null, fraction: 0.5, view: null, drag: false,
      mode: 'split', opacity: 0.55, multiply: false, modeButtons: null, stackControls: null,
      tiles: undefined, sharpTimer: null, sharpRun: 0 };

    /* The compared map sharpens as the map shown does. Its picture is the
       view's whole-world drawing, magnified by the zoom into blocks; past
       the zoom where that drawing is as fine as the screen, the view's own
       tiles are drawn over it (map-tiles.js, as a second pane: its own
       layer, quiet, pictures rather than GPU fields) for the part of the
       map the divider leaves it (1.3.1 owner report: Compare with stayed
       blurred). */
    function splitTiles() {
      if (split.tiles !== undefined) return split.tiles;
      const Tiles = win.AtlasMapTiles;
      if (!Tiles?.create || !win.AtlasMapGeometry) { split.tiles = null; return null; }
      // What the pane writes of the map's state stays its own; the zoom
      // and the pan are read from the map's.
      const own = {};
      const paneState = new Proxy(own, {
        get: (target, key) => (key in own ? own[key] : appState()[key]),
        set: (target, key, value) => { own[key] = value; return true; },
      });
      const quiet = () => {};
      split.tiles = Tiles.create({
        pane: 'compare', layerClass: 'map-split-sharp',
        document: doc, state: paneState,
        elements: { get activeMapImg() { return split.img; } },
        mapGeometry: win.AtlasMapGeometry, projection: win.AtlasMapProjection,
        currentMapView: splitViewRow,
        mapViewUrl: view => g('mapViewUrl')?.(view) || view.url,
        selection: () => 'auto',
        fetch: (...args) => win.fetch(...args), URL: win.URL, AbortController: win.AbortController,
        devicePixelRatio: () => win.devicePixelRatio || 1,
        viewportBox: splitScreenBox,
        setStatus: quiet, hideStatusSoon: quiet, updateResolutionBadge: quiet,
        updateDrawingActions: quiet, originalScale: () => 1,
      });
      return split.tiles;
    }

    function splitViewRow() {
      return catalogViews().find(view => view.id === split.view) || null;
    }

    /* The part of the map the compared view shows: right of the divider,
       or all of it when stacked. */
    function splitScreenBox() {
      const box = viewport()?.getBoundingClientRect();
      if (!box) return null;
      if (split.mode === 'stack') return box;
      const x = box.width * split.fraction;
      return { left: box.left + x, top: box.top, width: Math.max(1, box.width - x), height: box.height,
        right: box.right, bottom: box.bottom };
    }

    /* The tiles take the picture's cut and look: clipped at the divider in
       their own box, see-through and multiplied when stacked. */
    function clipSplitTiles() {
      const layer = split.tiles?.layer?.();
      if (!layer) return;
      layer.hidden = !split.on || Boolean(split.img?.hidden);
      const stacked = split.mode === 'stack';
      layer.style.opacity = stacked ? String(split.opacity) : '';
      layer.style.mixBlendMode = stacked && split.multiply ? 'multiply' : '';
      if (stacked) { layer.style.clipPath = 'none'; return; }
      const host = viewport()?.getBoundingClientRect();
      const plate = layer.getBoundingClientRect();
      if (!host || !plate.width) return;
      const local = Math.min(1, Math.max(0, (host.left + host.width * split.fraction - plate.left) / plate.width));
      layer.style.clipPath = `inset(0 0 0 ${(local * 100).toFixed(3)}%)`;
    }

    function clearSplitTiles() {
      if (split.sharpTimer) win.clearTimeout(split.sharpTimer);
      split.sharpTimer = null;
      split.sharpRun += 1;
      split.tiles?.clear?.();
    }

    function sharpenSplitSoon(delay = 160) {
      if (!split.on) return;
      if (split.sharpTimer) win.clearTimeout(split.sharpTimer);
      split.sharpTimer = win.setTimeout(() => { split.sharpTimer = null; sharpenSplit(); }, delay);
    }

    async function sharpenSplit() {
      const tiles = splitTiles();
      if (!tiles || !split.on || !split.img) return;
      const s = appState();
      if (s.isPanning || s.zoomDrag) { sharpenSplitSoon(); return; }
      const view = splitViewRow();
      const box = split.img.getBoundingClientRect();
      const dpr = win.devicePixelRatio || 1;
      // Until the drawing is magnified past the screen's pixels it is as
      // sharp as tiles would be.
      if (!view || split.img.hidden || !split.img.naturalWidth || !tiles.eligible(view)
          || box.width * dpr <= split.img.naturalWidth * 1.05) {
        clearSplitTiles();
        return;
      }
      const mine = ++split.sharpRun;
      const drawing = tiles.render(view);
      clipSplitTiles();
      let handled;
      try { handled = await drawing; } catch (_error) { handled = false; }
      if (mine !== split.sharpRun || !split.on) return;
      clipSplitTiles();
      if (handled === 'unplaced') sharpenSplitSoon(100);
      else if (handled === true && tiles.refineWanted?.()) {
        // Drawn for fewer pixels while the map moved: the screen's own once it rests.
        split.sharpTimer = win.setTimeout(() => {
          split.sharpTimer = null;
          tiles.settle?.();
          sharpenSplit();
        }, 250);
      }
    }

    function catalogViews() {
      const views = Array.isArray(appState().mapCatalog) ? appState().mapCatalog : [];
      return views.filter(view => view.available !== false && view.url);
    }

    function ensureSplit() {
      if (split.divider) return split.divider;
      const host = viewport();
      const st = stage();
      if (!host || !st) return null;
      split.img = make('img', 'map-split-img', { alt: 'Second map view for comparison', hidden: '' });
      split.img.addEventListener('load', () => {
        split.img.hidden = !split.on;
        fitToPlate(split.img);
        syncSplit();
      });
      st.appendChild(split.img);
      split.divider = make('div', 'map-split-divider', { hidden: '', role: 'separator', 'aria-orientation': 'vertical', 'aria-label': t('Split view divider') });
      const handle = make('div', 'map-split-handle');
      handle.setAttribute('data-tip', 'Drag to move the divider');
      split.divider.appendChild(handle);
      split.labels = make('div', 'map-split-labels', { hidden: '' });
      watchCard(split.labels);
      const left = make('span', 'map-split-label map-split-label-left');
      const rightWrap = make('div', 'map-split-label map-split-label-right');
      const rightCaption = make('span', null, { text: t('Compare with'), 'data-i18n': 'Compare with' });
      split.pick = make('select', 'map-split-pick', { 'aria-label': t('Second map view'),
        'data-tip': 'This map is drawn beside the first one, or over it.' });
      rightWrap.append(rightCaption, split.pick);
      /* Split at a divider, or stacked over the whole map. */
      const modes = make('span', 'map-split-modes', { role: 'group', 'aria-label': t('How the second map is shown') });
      split.modeButtons = ['split', 'stack'].map(mode => {
        const button = make('button', 'map-split-mode', {
          type: 'button', 'data-split-mode': mode,
          'data-tip': mode === 'split' ? 'Side by side at a divider' : 'Drawn over the whole map, see-through',
          text: mode === 'split' ? t('Split') : t('Stack'), 'data-i18n': mode === 'split' ? 'Split' : 'Stack',
        });
        button.addEventListener('click', event => {
          event.stopPropagation();
          setSplitMode(mode);
        });
        modes.appendChild(button);
        return button;
      });
      split.stackControls = make('span', 'map-split-stack', { hidden: '' });
      const opacity = make('input', 'map-split-opacity', {
        type: 'range', min: '0.1', max: '1', step: '0.05', value: String(split.opacity),
        'aria-label': t('Opacity of the stacked map'),
      });
      opacity.addEventListener('input', event => {
        split.opacity = Number(event.target.value) || 0.55;
        syncSplit();
      });
      const multiplyLabel = make('label', 'map-split-multiply', { 'data-tip': 'Darken through: lines and shading on the stacked map show over the colours beneath' });
      const multiply = make('input', null, { type: 'checkbox' });
      multiply.addEventListener('change', event => {
        split.multiply = Boolean(event.target.checked);
        syncSplit();
      });
      multiplyLabel.append(multiply, make('span', null, { text: t('Multiply'), 'data-i18n': 'Multiply' }));
      split.stackControls.append(opacity, multiplyLabel);
      const closeSplit = make('button', 'map-split-close', { type: 'button', 'aria-label': t('Close split view'), 'data-tip': 'Go back to one map.', 'data-panel-close': '', text: '×' });
      closeSplit.addEventListener('click', () => setSplit(false));
      rightWrap.append(modes, split.stackControls, closeSplit);
      split.labels.append(left, rightWrap);
      host.append(split.divider, split.labels);
      resizer?.observe(split.labels);
      /* The map pans on pointerdown anywhere in the viewport and swallows
         the event; the picker must keep its own. */
      ['pointerdown', 'mousedown', 'click', 'wheel', 'dblclick'].forEach(type => {
        split.labels.addEventListener(type, event => event.stopPropagation());
      });
      split.pick.addEventListener('change', event => {
        event.stopPropagation();
        setSplitView(split.pick.value);
      });
      const drag = event => {
        const box = host.getBoundingClientRect();
        split.fraction = Math.min(0.96, Math.max(0.04, (event.clientX - box.left) / box.width));
        syncSplit();
      };
      split.divider.addEventListener('pointerdown', event => {
        if (event.button !== 0) return;
        event.preventDefault();
        event.stopPropagation();
        split.drag = true;
        split.divider.setPointerCapture?.(event.pointerId);
        split.divider.classList.add('is-dragging');
      });
      split.divider.addEventListener('pointermove', event => { if (split.drag) drag(event); });
      const stop = () => { split.drag = false; split.divider.classList.remove('is-dragging'); };
      split.divider.addEventListener('pointerup', stop);
      split.divider.addEventListener('pointercancel', stop);
      split.divider.addEventListener('keydown', event => {
        if (event.key === 'ArrowLeft') { split.fraction = Math.max(0.04, split.fraction - 0.02); syncSplit(); }
        if (event.key === 'ArrowRight') { split.fraction = Math.min(0.96, split.fraction + 0.02); syncSplit(); }
      });
      split.divider.tabIndex = 0;
      return split.divider;
    }

    function fillSplitPicker() {
      const views = catalogViews();
      const current = appState().activeLayer || null;
      split.pick.replaceChildren();
      views.forEach(view => {
        const option = make('option', null, { value: view.id, text: view.title ? t(view.title) : view.id,
          ...(view.description ? { title: t(view.description) } : {}) });
        split.pick.appendChild(option);
      });
      if (!split.view || !views.some(view => view.id === split.view)) {
        const other = views.find(view => view.id !== current && /biome|realm|climate|koppen|drain/i.test(view.id))
          || views.find(view => view.id !== current) || views[0];
        split.view = other ? other.id : null;
      }
      if (split.view) split.pick.value = split.view;
    }

    function setSplitView(id) {
      const view = catalogViews().find(row => row.id === id);
      split.view = view ? view.id : null;
      if (view && split.img) {
        const address = new (win.URL || URL)(g('mapViewUrl')?.(view) || view.url, win.location?.href || 'http://atlas.local');
        address.searchParams.set('projection', win.AtlasMapProjection?.activeId?.() || 'equirectangular');
        address.searchParams.set('centre_lon', String(win.AtlasMapProjection?.centreLongitude?.() || 0));
        const source = `${address.pathname}${address.search}`;
        if (split.img.getAttribute('src') !== source) {
          split.img.hidden = true;
          clearSplitTiles();
          split.img.src = source;
        } else if (split.img.complete && split.img.naturalWidth) split.img.hidden = !split.on;
      }
      syncSplit();
    }

    function setSplitMode(mode) {
      split.mode = mode === 'stack' ? 'stack' : 'split';
      syncSplit();
    }

    function syncSplit() {
      if (!split.on || !split.divider) return;
      const host = viewport();
      if (!host) return;
      const stacked = split.mode === 'stack';
      split.modeButtons?.forEach(button => button.setAttribute(
        'aria-pressed', String(button.dataset.splitMode === split.mode)));
      if (split.stackControls) split.stackControls.hidden = !stacked;
      split.divider.hidden = stacked;
      split.labels.classList.toggle('is-stacked', stacked);
      queueCardClearance();
      split.img.style.opacity = stacked ? String(split.opacity) : '';
      split.img.style.mixBlendMode = stacked && split.multiply ? 'multiply' : '';
      clipSplitTiles();
      sharpenSplitSoon();
      if (stacked) {
        split.img.style.clipPath = 'none';
        const leftLabel = split.labels.querySelector('.map-split-label-left');
        if (leftLabel) {
          leftLabel.textContent = el('map-view-name')?.textContent?.trim()
            || el('active-map-view-title')?.textContent?.trim() || t('Current view');
        }
        return;
      }
      const box = host.getBoundingClientRect();
      const x = box.width * split.fraction;
      split.divider.style.left = `${x}px`;
      split.labels.style.setProperty('--split-x', `${x}px`);
      /* The clip is in the image's own box; translate the divider's screen x
         into that box so the seam stays put while the map pans. */
      const plate = split.img.getBoundingClientRect();
      if (plate.width) {
        const local = Math.min(1, Math.max(0, (box.left + x - plate.left) / plate.width));
        split.img.style.clipPath = `inset(0 0 0 ${(local * 100).toFixed(3)}%)`;
      }
      const leftLabel = split.labels.querySelector('.map-split-label-left');
      const activeTitle = el('map-view-name')?.textContent?.trim() || el('active-map-view-title')?.textContent?.trim() || t('Current view');
      if (leftLabel) leftLabel.textContent = activeTitle;
      split.divider.setAttribute('aria-valuenow', String(Math.round(split.fraction * 100)));
    }

    function setSplit(on) {
      ensureSplit();
      if (!split.divider) return;
      split.on = on;
      split.divider.hidden = !on || split.mode === 'stack';
      split.labels.hidden = !on;
      split.img.hidden = !on;
      if (!on) clearSplitTiles();
      el('btn-map-split')?.setAttribute('aria-pressed', String(on));
      if (on) {
        fillSplitPicker();
        if (split.view) setSplitView(split.view);
        fitToPlate(split.img);
        syncSplit();
      }
    }

    /* Split view with a chosen second map: the Maps list's Compare with
       picker opens it this way (map-compare.js). */
    function showSplit(viewId) {
      ensureSplit();
      if (viewId) split.view = viewId;
      if (!split.on) {
        setSplit(true);
        return;
      }
      if (split.pick && split.view) split.pick.value = split.view;
      setSplitView(split.view);
    }

    /* ========================================================= time strip */
    const time = {
      on: false, strip: null, overlay: null, frame: null, lanes: [], lane: 0, index: -1,
      playing: false, timer: 0, loadedFor: null, nodes: {}, hasHistory: false,
    };

    // Read each time the strip is opened: a history run again, or an era
    // written since, was never shown until another world had been opened.
    async function loadTimeline() {
      const id = worldId();
      if (!id) return false;
      time.loadedFor = id;
      // A slow answer of an earlier opening, or of the world before, is dropped.
      const run = time.reading = {};
      const lanes = [];
      let hasHistory = false;
      const calendar = win.AtlasWorldCalendar;
      try {
        await calendar?.load?.(id);
        const response = await win.fetch(`/api/worlds/${encodeURIComponent(id)}/historical-map`);
        const data = await response.json();
        const eras = Array.isArray(data.eras) ? data.eras : [];
        if (eras.length) {
          lanes.push({
            id: 'chronicle', label: 'Chronicle', kind: 'events',
            steps: eras.map(era => ({
              id: era.id, ...eraWords(era, calendar),
              events: Array.isArray(era.events) ? era.events : [],
            })),
          });
        }
      } catch (_error) { /* no chronicle for this world */ }
      /* The Deep Time lane is this world's own history -- the one it was
         promoted from -- and nothing else. The newest history in the library
         used to stand in for it, so a world that never went through Deep
         Time showed whichever plates had been simulated last, over its own
         map, and every world showed the same one. A world without a history
         has no lane and says so. */
      try {
        const recordResponse = await win.fetch(`/api/worlds/${encodeURIComponent(id)}/build-record`);
        const record = await recordResponse.json();
        const historyId = record?.geologic_history_id;
        if (historyId) {
          const response = await win.fetch(`/api/geologic-history/${encodeURIComponent(historyId)}`);
          if (response.ok) {
            const history = await response.json();
            const present = Number(history.selected_foundation?.selected_age_myr
              ?? record.geologic_foundation_age_myr);
            const snapshots = (history.snapshots || []).filter(row => row.frame_url);
            if (snapshots.length) {
              hasHistory = true;
              lanes.push({
                id: 'deep-time', label: 'Deep Time · this world’s plates', kind: 'frames',
                steps: snapshots.map(row => deepTimeStep(row, present)),
              });
            }
          }
        }
      } catch (_error) { /* no saved deep-time history */ }
      if (time.reading !== run) return false;
      time.lanes = lanes;
      time.hasHistory = hasHistory;
      return true;
    }

    /* An era as the strip names it, its years in the world's calendar. Under
       its dot a run's era ("Years 0–99: the rise of Arn") is its years alone:
       the whole name of the chosen one stands above the rail. */
    function eraWords(era, calendar) {
      const title = era.title || 'Era';
      const caption = calendar?.eraLabel?.(era.year_label || '') ?? (era.year_label || '');
      return { title: calendar?.eraTitle?.(title) ?? title, caption,
        tick: caption && /^Years -?\d+–-?\d+:/.test(title) ? caption : null };
    }

    /* The scheduled phase an era is saved under (world/geologic_history.py
       cycle_phase), as the Deep Time viewer already names it. The generator
       stores the lower-case English; the strip says it in the reader's
       language. */
    const PHASE_WORDS = Object.freeze({
      'assembled supercontinent': 'Assembled supercontinent', breakup: 'Breakup',
      dispersal: 'Dispersal', reassembly: 'Reassembly',
    });

    function phaseName(phase) {
      if (!phase) return '';
      const named = String(phase);
      return t(PHASE_WORDS[named] || named);
    }

    /* A history's clock runs from the first assembly, but the reader is
       standing in the era the world was built from: everything is said
       relative to that present, and the frames beyond it are the future.
       The words are made when the strip draws, so a language change
       rewrites the same steps. */
    function deepTimeStep(row, presentAge) {
      const age = Number(row.age_myr || 0);
      const offset = Number.isFinite(presentAge) ? Math.round(age - presentAge) : null;
      return {
        id: String(row.age_myr ?? row.index ?? ''),
        age, offset, phase: row.phase || '',
        frameUrl: row.frame_url, present: offset === 0, frames: true,
      };
    }

    function deepTimeWords(step) {
      const age = Math.round(Number(step.age) || 0);
      const offset = step.offset;
      const phase = step.phase ? ` · ${phaseName(step.phase)}` : '';
      let title, caption;
      if (offset === null) {
        title = t('{age} Myr', { age });
        caption = t('{years} million years after the first assembly', { years: age }) + phase;
      } else if (offset === 0) {
        title = t('The present');
        caption = t('The era this world was built from') + phase;
      } else if (offset < 0) {
        title = t('{age} Myr before', { age: -offset });
        caption = t('{years} million years before the present', { years: -offset }) + phase;
      } else {
        title = t('{age} Myr ahead', { age: offset });
        caption = t('{years} million years after the present', { years: offset }) + phase;
      }
      return { title, caption };
    }

    function stepShown(step) {
      return step?.frames ? { ...step, ...deepTimeWords(step) } : step;
    }

    function ensureTimeline() {
      if (time.strip) return time.strip;
      const host = viewport();
      const st = stage();
      if (!host || !st) return null;
      time.overlay = doc.createElementNS('http://www.w3.org/2000/svg', 'svg');
      time.overlay.setAttribute('class', 'map-timeline-overlay');
      time.overlay.setAttribute('viewBox', '0 0 1000 500');
      time.overlay.setAttribute('preserveAspectRatio', 'none');
      time.overlay.setAttribute('aria-hidden', 'true');
      time.overlay.setAttribute('hidden', '');
      time.frame = make('img', 'map-timeline-frame', { alt: '', hidden: '' });
      st.append(time.frame, time.overlay);

      time.strip = make('div', 'map-timeline', { hidden: '', role: 'region', 'aria-label': t('Time strip') });
      const head = make('div', 'map-timeline-head');
      const play = make('button', 'map-timeline-play', { type: 'button', 'aria-label': t('Play'), 'data-tip': 'Show each point in time on the map in turn; press again to stop.' });
      const lanePick = make('select', 'map-timeline-lane', { 'aria-label': t('Timeline source') });
      const title = make('strong', 'map-timeline-title');
      const caption = make('span', 'map-timeline-caption');
      const close = make('button', 'map-timeline-close', { type: 'button', 'aria-label': t('Close time strip'), 'data-panel-close': '', text: '×' });
      head.append(play, lanePick, title, caption, close);
      const rail = make('div', 'map-timeline-rail');
      const ticks = make('div', 'map-timeline-ticks');
      const range = make('input', 'map-timeline-range', { type: 'range', min: '0', max: '0', step: '1', value: '0', 'aria-label': t('Scrub through time'),
        'data-tip': 'Drag to choose the point in time the map shows.' });
      rail.append(ticks, range);
      const legend = make('div', 'map-timeline-legend');
      time.strip.append(head, rail, legend);
      host.appendChild(time.strip);
      time.nodes = { play, lanePick, title, caption, close, ticks, range, legend };
      if (typeof win.ResizeObserver === 'function') new win.ResizeObserver(placeTickNames).observe(rail);

      play.addEventListener('click', () => setPlaying(!time.playing));
      close.addEventListener('click', () => setTimeline(false));
      lanePick.addEventListener('change', () => { time.lane = Number(lanePick.value) || 0; time.index = 0; renderTimeline(); });
      range.addEventListener('input', () => { time.index = Number(range.value); renderStep(); });
      ticks.addEventListener('click', event => {
        const tick = event.target.closest('[data-step]');
        if (!tick) return;
        time.index = Number(tick.dataset.step);
        range.value = String(time.index);
        renderStep();
      });
      return time.strip;
    }

    function setPlaying(on) {
      time.playing = on;
      time.nodes.play.classList.toggle('is-playing', on);
      time.nodes.play.setAttribute('aria-label', on ? t('Pause') : t('Play'));
      win.clearInterval(time.timer);
      if (on) {
        time.timer = win.setInterval(() => {
          const lane = time.lanes[time.lane];
          if (!lane) { setPlaying(false); return; }
          time.index = (time.index + 1) % lane.steps.length;
          time.nodes.range.value = String(time.index);
          renderStep();
        }, PLAY_INTERVAL_MS);
      }
    }

    function onTimelineLanguage() {
      if (time.on && time.strip) renderTimeline();
    }

    /* A disc's own map stands where the World map would: the strip plays on
       it, through the disc's plane, on the face it shows
       (continent-maps.js setToolLayer). Null on any other map. */
    function discMap() {
      const maps = win.AtlasContinentMaps?.instance;
      const sheet = win.AtlasContinentMaps?.discSheet;
      const disc = maps?.setToolLayer && sheet ? maps.disc?.() : null;
      return disc ? { maps, sheet, disc } : null;
    }
    const clearDiscMap = () => {
      if (time.onDisc) win.AtlasContinentMaps?.instance?.setToolLayer?.('time-strip', null);
      time.onDisc = false;
    };

    /* One event's marks on the disc: a point on this face, a line's runs
       to the rim, an area cut along it. */
    function discMarks(open, event, current, into) {
      const { sheet, disc } = open;
      const coords = event.geometry.coordinates;
      const colour = event.colour || '#e4b85f';
      const type = event.geometry.type || 'point';
      // The canvas takes no color-mix() in every window: an alpha on the hex.
      const thin = alpha => (/^#[0-9a-f]{6}$/i.test(colour) ? colour + alpha : colour);
      const faded = thin('73');
      if (type === 'point') {
        const [lon, lat] = Array.isArray(coords[0]) ? coords[0] : coords;
        into.points.push({ id: event.id, lat: Number(lat), lon: Number(lon), colour: current ? colour : faded, radius: current ? 7 : 4 });
        return;
      }
      const stroke = { colour: current ? colour : faded, width: type === 'area' ? 2 : 3 };
      if (type !== 'area') {
        sheet.lineRuns(disc, coords).forEach(run => into.lines.push({ ...stroke, points: run.map(at => [at.lon, at.lat]) }));
        return;
      }
      const side = sheet.sideKm(disc);
      sheet.ringPieces(disc, coords).forEach(piece => {
        // A hair inside the rim, where the map still draws.
        const points = piece.map(([fx, fy]) => sheet.placeAt(disc, (fx - 0.5) * side * 0.9999, (0.5 - fy) * side * 0.9999))
          .map(at => [at.lon, at.lat]);
        into.lines.push({ ...stroke, points: [...points, points[0]],
          fill: thin(current ? '47' : '21') });
      });
    }

    /* Why an event of the era is not on the face shown, or nothing. */
    function discAway(open, event) {
      const { sheet, disc } = open;
      const coords = event.geometry?.coordinates || [];
      const points = Array.isArray(coords[0]) ? coords : [coords];
      const faces = new Set(points.map(([lon, lat]) => sheet.faceOf(disc, Number(lat), Number(lon))).filter(Boolean));
      if (!faces.size) return t('past the rim, off the map');
      if (disc.faces !== 'two' || faces.has(disc.face || 'front')) return '';
      return faces.has('back') ? t('on the back') : t('on the front');
    }

    function renderTimeline() {
      clearDiscMap();
      const lane = time.lanes[time.lane];
      const n = time.nodes;
      n.lanePick.replaceChildren();
      time.lanes.forEach((row, index) => {
        n.lanePick.appendChild(make('option', null, {
          value: String(index),
          text: row.id === 'deep-time' ? t('Deep Time · this world’s plates') : row.label,
        }));
      });
      n.lanePick.value = String(time.lane);
      n.lanePick.hidden = time.lanes.length < 2;
      n.ticks.replaceChildren();
      if (!lane) {
        n.title.textContent = t('Nothing to scrub yet');
        n.caption.textContent = time.hasHistory
          ? t('Add eras in Write · Chronicle to see events over the map.')
          : t('Add eras in Write · Chronicle. This world was not built through Deep Time, so it has no plate history to scrub; a world promoted from an era shows its own plates here.');
        n.range.max = '0';
        n.range.disabled = true;
        n.legend.replaceChildren();
        time.overlay.setAttribute('hidden', '');
        time.frame.hidden = true;
        return;
      }
      n.range.disabled = false;
      n.range.max = String(Math.max(0, lane.steps.length - 1));
      if (time.index < 0 || time.index >= lane.steps.length) time.index = 0;
      n.range.value = String(time.index);
      lane.steps.forEach((raw, index) => {
        const step = stepShown(raw);
        const tick = make('button', 'map-timeline-tick', { type: 'button', 'data-step': String(index), 'data-tip': t('Show the map at this point in time: {name}', { name: `${step.title}${step.caption ? ' · ' + step.caption : ''}` }) });
        if (step.present) tick.classList.add('is-present');
        tick.style.left = `${lane.steps.length > 1 ? (index / (lane.steps.length - 1)) * 100 : 50}%`;
        const dot = make('i');
        const label = make('span', null, { text: step.tick || step.title });
        tick.append(dot, label);
        n.ticks.appendChild(tick);
      });
      renderStep();
    }

    /* The names under the dots are written whole or not at all: the chosen
       era's first, then the two ends, then each that touches no other. */
    function placeTickNames() {
      const ticks = [...(time.nodes.ticks?.querySelectorAll('.map-timeline-tick') || [])];
      const rail = time.nodes.ticks?.getBoundingClientRect?.();
      if (!ticks.length || !rail?.width) return;
      const taken = [];
      const last = ticks.length - 1;
      for (const index of new Set([time.index, 0, last, ...ticks.keys()])) {
        const name = ticks[index]?.querySelector('span');
        if (!name) continue;
        const box = name.getBoundingClientRect();
        const clear = box.left >= rail.left - 8 && box.right <= rail.right + 8
          && taken.every(row => box.right + 8 <= row.left || box.left >= row.right + 8);
        name.style.visibility = clear ? '' : 'hidden';
        if (clear) taken.push(box);
      }
    }

    function renderStep() {
      const lane = time.lanes[time.lane];
      const n = time.nodes;
      if (!lane) return;
      const step = stepShown(lane.steps[time.index]);
      if (!step) return;
      n.title.textContent = step.title;
      n.caption.textContent = step.caption || '';
      n.ticks.querySelectorAll('.map-timeline-tick').forEach(tick => {
        const index = Number(tick.dataset.step);
        tick.classList.toggle('is-current', index === time.index);
        tick.classList.toggle('is-past', index < time.index);
      });
      placeTickNames();
      const open = discMap();
      if (lane.kind === 'frames') {
        time.overlay.setAttribute('hidden', '');
        time.frame.hidden = Boolean(open);
        if (open) {
          time.onDisc = true;
          open.maps.setToolLayer('time-strip', { picture: { url: step.frameUrl, opacity: 0.92 } });
        } else {
          fitToPlate(time.frame);
          if (time.frame.getAttribute('src') !== step.frameUrl) time.frame.src = step.frameUrl;
        }
        n.legend.replaceChildren(make('span', 'map-timeline-note', {
          text: step.present
            ? t('The plates this world was built from, drawn over its map. Frames to the right are its future.')
            : t('Geological frame drawn over the present-day map. Close the strip to return to the present.'),
        }));
        return;
      }
      time.frame.hidden = true;
      time.overlay.toggleAttribute('hidden', Boolean(open));
      if (!open) fitOnScreen(time.overlay);
      drawEvents(lane, time.index, open);
    }

    function drawEvents(lane, upto, open = null) {
      const svgNS = 'http://www.w3.org/2000/svg';
      // The overlay is stretched from a 2:1 box over the map: on a ringworld's
      // long belt a circle came out as a flat dash.
      const plate = currentPlate();
      const upright = plate?.width && plate?.height ? plate.width / plate.height / 2 : 1;
      time.overlay.replaceChildren();
      const shown = [];
      const onDisc = { points: [], lines: [] };
      lane.steps.forEach((step, index) => {
        step.events.forEach(event => {
          const current = index === upto;
          const persists = event.persistent && index < upto;
          if (!current && !persists) return;
          const coords = event.geometry?.coordinates;
          if (!Array.isArray(coords) || !coords.length) return;
          if (open) {
            discMarks(open, event, current, onDisc);
            shown.push({ event, current, away: discAway(open, event) });
            return;
          }
          const colour = event.colour || '#e4b85f';
          const type = event.geometry?.type || 'point';
          const opacity = current ? 1 : 0.45;
          if (type === 'point') {
            const pair = Array.isArray(coords[0]) ? coords[0] : coords;
            const point = lonLatToPlate(pair[0], pair[1]);
            if (!Number.isFinite(point.x) || !Number.isFinite(point.y)) return;
            const radius = current ? 7 : 4;
            const ring = doc.createElementNS(svgNS, 'ellipse');
            ring.setAttribute('cx', point.x.toFixed(2)); ring.setAttribute('cy', point.y.toFixed(2));
            ring.setAttribute('rx', String(radius)); ring.setAttribute('ry', (radius * upright).toFixed(2));
            ring.setAttribute('class', `map-timeline-point${current ? ' is-current' : ''}`);
            ring.style.setProperty('--event-colour', colour);
            ring.style.opacity = String(opacity);
            time.overlay.appendChild(ring);
          } else {
            // On a butterfly or the icosahedron a line is parted at each cut
            // and an area filled on each face it reaches, never drawn over
            // the gap between two lobes (map-annotations.js).
            const marks = globalThis.AtlasMapAnnotations;
            const faceted = Boolean(marks?.ringRuns && globalThis.AtlasMapProjection?.isActive?.()
              && globalThis.AtlasMapProjection.activeOutlines?.());
            const pieces = !faceted ? [coords.map(pair => lonLatToPlate(pair[0], pair[1]))]
              : type === 'area' ? marks.ringRuns(coords) : marks.segments(coords);
            for (const points of pieces) {
              const shape = doc.createElementNS(svgNS, type === 'area' ? 'polygon' : 'polyline');
              shape.setAttribute('points', points.map(p => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(' '));
              shape.setAttribute('class', `map-timeline-${type === 'area' ? 'area' : 'line'}${current ? ' is-current' : ''}`);
              shape.style.setProperty('--event-colour', colour);
              shape.style.opacity = String(opacity);
              time.overlay.appendChild(shape);
            }
          }
          shown.push({ event, current });
        });
      });
      if (open) {
        time.onDisc = true;
        open.maps.setToolLayer('time-strip', onDisc);
      }
      const legend = time.nodes.legend;
      legend.replaceChildren();
      if (!shown.length) {
        legend.appendChild(make('span', 'map-timeline-note', { text: 'No mapped events in this era. Draw one in Write · Chronicle.' }));
        return;
      }
      shown.filter(row => row.current).slice(0, 8).forEach(row => {
        const chip = make('span', 'map-timeline-event');
        const swatch = make('i');
        swatch.style.setProperty('--event-colour', row.event.colour || '#e4b85f');
        const name = win.AtlasWorldCalendar?.told?.(row.event, 'title') || row.event.title || row.event.type || 'Event';
        chip.append(swatch, make('span', null, { text: row.away ? `${name} · ${row.away}` : name }));
        legend.appendChild(chip);
      });
    }

    async function setTimeline(on) {
      ensureTimeline();
      if (!time.strip) return;
      time.on = on;
      el('btn-map-timeline')?.setAttribute('aria-pressed', String(on));
      if (!on) {
        setPlaying(false);
        time.strip.hidden = true;
        time.overlay.setAttribute('hidden', '');
        time.frame.hidden = true;
        clearDiscMap();
        viewport()?.classList.remove('has-timeline');
        return;
      }
      time.strip.hidden = false;
      viewport()?.classList.add('has-timeline');
      time.nodes.title.textContent = t('Reading the world’s history…');
      time.nodes.caption.textContent = '';
      const requestedWorld = worldId();
      if (!await loadTimeline() || !time.on || worldId() !== requestedWorld) return;
      time.lane = 0;
      renderTimeline();
    }


    /* ========================================================== HD region */
    /* Choose a rectangle of the world and that patch is re-simulated at
       two to eight times the saved grid: relief generated inside each
       coarse cell (mean-preserving, so the world's own ground is kept),
       with temperature, rainfall and drainage solved on the finer ground.
       The plate is laid over the map exactly where it belongs, so it pans
       and zooms with the world, and leaves without a trace. */
    const HD_STYLES = ['relief', 'temperature', 'rainfall', 'drainage'];
    const HD_SCALES = [2, 4, 8];
    // world/downscale.py MAX_FINE_CELLS and MARGIN_CELLS: the fine cells one
    // window may hold. A window past it was served coarser, so choosing 8x
    // on a wide view re-drew the same 4x picture and seemed to do nothing.
    const HD_MAX_FINE_CELLS = 700000;
    const HD_MARGIN_CELLS = 6;
    // world/downscale.py MAX_DRAWN_WIDTH: the widest plate drawn.
    const HD_MAX_PIXELS = 4096;
    const hd = {
      on: false, arming: false, img: null, select: null, box: null, card: null,
      nodes: {}, bounds: null, scale: 4, style: 'relief', summary: null,
      request: 0, drag: null, worldId: null,
      waitingForFlatMap: false, pendingBounds: null,
      // What is on screen (the window and scale of the picture drawn), the
      // pixels it was drawn at, its ink, and the finer steps still to come.
      shown: null, served: 0, pixels: 0, ink: null, progress: null, sharpen: null,
    };

    function hdButton() { return el('btn-map-hd'); }

    function screenToGeo(clientX, clientY) {
      const plate = plateRectOnScreen();
      if (!plate) return null;
      const fx = (clientX - plate.left) / plate.width;
      const fy = (clientY - plate.top) / plate.height;
      const geo = plateFractionToLonLat(fx, fy) || { lon: fx * 360 - 180, lat: 90 - fy * 180 };
      return { lon: geo.lon, lat: geo.lat, fx, fy };
    }

    /* The part of the plate the viewport shows, in degrees, or null when
       the whole world (or most of it) is on screen. */
    function visibleBounds() {
      const host = viewport();
      const plate = plateRectOnScreen();
      if (!host || !plate) return null;
      const box = host.getBoundingClientRect();
      const left = Math.max(box.left, plate.left);
      const right = Math.min(box.right, plate.right ?? plate.left + plate.width);
      const top = Math.max(box.top, plate.top);
      const bottom = Math.min(box.bottom, plate.top + plate.height);
      if (right - left < 4 || bottom - top < 4) return null;
      if ((right - left) / plate.width > 0.5 && (bottom - top) / plate.height > 0.5) return null;
      const a = screenToGeo(left, top);
      const b = screenToGeo(right, bottom);
      return { north: a.lat, south: b.lat, west: a.lon, east: b.lon };
    }

    function ensureHd() {
      if (hd.card) return hd.card;
      const host = viewport();
      const st = stage();
      if (!host || !st) return null;
      hd.img = make('img', 'map-hd-img', { alt: t('Re-simulated high-detail region'), hidden: '' });
      st.appendChild(hd.img);
      // The region's coast and rivers, as lines over its picture.
      hd.ink = doc.createElementNS('http://www.w3.org/2000/svg', 'svg');
      hd.ink.setAttribute('class', 'map-hd-ink');
      hd.ink.setAttribute('aria-hidden', 'true');
      hd.ink.setAttribute('preserveAspectRatio', 'none');
      hd.ink.setAttribute('hidden', '');
      st.appendChild(hd.ink);

      // The region's edge is drawn outside the zoomed stage: an outline on
      // the picture is rounded up to a whole pixel before the zoom scales
      // it, so deep in it read as a thick band whatever width it was given.
      hd.edge = make('div', 'map-hd-edge', { hidden: '', 'aria-hidden': 'true' });
      host.appendChild(hd.edge);

      hd.select = make('div', 'map-hd-select', { hidden: '' });
      hd.box = make('div', 'map-hd-box', { hidden: '' });
      hd.select.append(hd.box, make('span', 'map-hd-prompt', {
        text: t('Drag a rectangle over the map to rebuild it in high detail · click uses the view you are zoomed into · Esc cancels') }));
      host.appendChild(hd.select);

      hd.card = make('div', 'map-hd-card', { hidden: '', role: 'group', 'aria-label': t('Detail preview') });
      watchCard(hd.card);
      const head = make('div', 'map-hd-head');
      hd.nodes.title = make('strong', null, { text: t('Detail preview') });
      hd.nodes.caption = make('span', 'map-hd-caption', { text: '' });
      head.append(hd.nodes.title, hd.nodes.caption);
      const controls = make('div', 'map-hd-controls');
      hd.nodes.style = make('select', 'map-hd-pick', { 'aria-label': t('What the detail preview shows'),
        'data-tip': 'Relief is the re-simulated ground; the others are the temperature, rainfall and drainage solved on it.' });
      const styleWords = {
        relief: t('Relief'), temperature: t('Temperature'), rainfall: t('Rainfall'), drainage: t('Drainage'),
      };
      HD_STYLES.forEach(id => hd.nodes.style.appendChild(make('option', null, { value: id, text: styleWords[id] })));
      hd.nodes.scale = make('select', 'map-hd-pick', { 'aria-label': t('Detail preview refinement'),
        'data-tip': 'How many times finer than the saved grid. Larger windows are served coarser to stay quick.' });
      HD_SCALES.forEach(s => hd.nodes.scale.appendChild(make('option', null, { value: String(s), text: `${s}×` })));
      hd.nodes.scale.value = String(hd.scale);
      hd.nodes.save = make('a', 'map-hd-link', { text: t('Save PNG'), download: 'hd-region.png', href: '#',
        'data-tip': 'Download the HD plate at its full drawn size.' });
      hd.nodes.redo = make('button', 'map-hd-again', { type: 'button', text: t('New rectangle'),
        'data-tip': 'Choose another rectangle.' });
      hd.nodes.leave = make('button', 'map-hd-leave', { type: 'button', text: t('Leave detail preview'),
        'data-tip': 'Return to the whole map. The preview is dropped; the saved world stays unchanged.' });
      hd.nodes.prepare = make('button', 'map-hd-again map-hd-prepare', { type: 'button', text: t('Use Stretched & draw'), hidden: '',
        'data-tip': 'Switch the map to the Stretched projection at its original meridian, then draw the rectangle to refine.' });
      controls.append(hd.nodes.style, hd.nodes.scale, hd.nodes.save, hd.nodes.redo, hd.nodes.prepare, hd.nodes.leave);
      hd.nodes.note = make('p', 'map-hd-note', { text: '' });
      hd.card.append(head, controls, hd.nodes.note);
      host.appendChild(hd.card);
      resizer?.observe(hd.card);
      // Moved by its header and folded to its title and controls
      // (map-panel-move.js), like the tool drawers beside it.
      win.AtlasMapPanelMove?.install?.(doc, win)?.attach(hd.card, {
        key: 'map-hd-card', head, home: 'right', onChange: syncCardClearance });

      ['pointerdown', 'mousedown', 'click', 'wheel', 'dblclick'].forEach(type => {
        hd.card.addEventListener(type, event => event.stopPropagation());
      });
      hd.nodes.style.addEventListener('change', () => {
        hd.style = hd.nodes.style.value;
        if (hd.bounds) loadHdImage();
      });
      hd.nodes.scale.addEventListener('change', () => {
        hd.scale = Number(hd.nodes.scale.value) || 4;
        if (hd.bounds) buildHd(hd.bounds);
      });
      hd.nodes.leave.addEventListener('click', () => setHd(false));
      hd.nodes.redo.addEventListener('click', () => armHd());
      hd.nodes.prepare.addEventListener('click', () => {
        // Use the presentation owner's normal save/redraw path. The next image
        // load arms selection only while this same world and request are open.
        hd.waitingForFlatMap = true;
        const wasTurned = Boolean(Number(win.AtlasMapProjection?.centreLongitude?.()));
        el('btn-zoom-reset')?.click();
        if (stepTowardFlatMap()) {
          // Redrawn; the image load finishes the job (onImageLoad).
        } else if (hdUsesFlatMap() && !wasTurned) {
          hd.waitingForFlatMap = false;
          armHd();
        }
      });

      hd.select.addEventListener('pointerdown', event => {
        if (event.button !== 0) return;
        event.preventDefault();
        event.stopPropagation();
        hd.drag = { x: event.clientX, y: event.clientY };
        hd.select.setPointerCapture?.(event.pointerId);
        hd.box.hidden = false;
        syncHdBox(event.clientX, event.clientY);
      });
      hd.select.addEventListener('pointermove', event => {
        if (!hd.drag) return;
        event.stopPropagation();
        syncHdBox(event.clientX, event.clientY);
      });
      const finish = event => {
        if (!hd.drag) return;
        event.stopPropagation?.();
        const start = hd.drag;
        hd.drag = null;
        hd.box.hidden = true;
        const width = Math.abs(event.clientX - start.x);
        const height = Math.abs(event.clientY - start.y);
        if (width < 10 || height < 10) {
          const window_ = visibleBounds();
          if (window_) { buildHd(window_); return; }
          hd.select.querySelector('.map-hd-prompt').textContent =
            t('Drag a rectangle over the map, or zoom into a region first and click');
          hd.select.classList.add('is-nudged');
          return;
        }
        const a = screenToGeo(Math.min(start.x, event.clientX), Math.min(start.y, event.clientY));
        const b = screenToGeo(Math.max(start.x, event.clientX), Math.max(start.y, event.clientY));
        if (!a || !b) return;
        buildHd({ north: a.lat, south: b.lat, west: a.lon, east: b.lon });
      };
      hd.select.addEventListener('pointerup', finish);
      hd.select.addEventListener('pointercancel', () => { hd.drag = null; hd.box.hidden = true; });
      ['wheel', 'dblclick', 'contextmenu'].forEach(type => hd.select.addEventListener(type, event => event.stopPropagation()));
      return hd.card;
    }

    function syncHdBox(clientX, clientY) {
      const host = viewport();
      if (!host || !hd.drag) return;
      const box = host.getBoundingClientRect();
      const left = Math.min(hd.drag.x, clientX) - box.left;
      const top = Math.min(hd.drag.y, clientY) - box.top;
      hd.box.style.left = `${left}px`;
      hd.box.style.top = `${top}px`;
      hd.box.style.width = `${Math.abs(clientX - hd.drag.x)}px`;
      hd.box.style.height = `${Math.abs(clientY - hd.drag.y)}px`;
    }

    /* One step toward the plain Stretched map at the prime meridian: the
       projection first, then the world's own central meridian. False when
       there is no step to take. */
    function stepTowardFlatMap() {
      const lens = win.AtlasMapProjection;
      const projection = el('map-projection-select');
      if (lens?.base?.(lens.activeId?.()) !== 'equirectangular' && projection && !projection.disabled) {
        projection.value = 'equirectangular';
        projection.dispatchEvent(new win.Event('change', { bubbles: true }));
        return true;
      }
      const meridian = el('map-meridian-range');
      if (lens?.meridianOf?.(lens.activeId?.()) && meridian && !meridian.disabled) {
        meridian.value = '0';
        meridian.dispatchEvent(new win.Event('change', { bubbles: true }));
        return true;
      }
      return false;
    }

    function hdUsesFlatMap() {
      const projection = win.AtlasMapProjection;
      return (!projection?.activeId || projection.activeId() === 'equirectangular')
        && !Number(projection?.centreLongitude?.());
    }

    function hdProjectionPrompt() {
      hd.request += 1;
      hd.on = false;
      hd.worldId = worldId();
      disarmHd();
      hd.img.hidden = true;
      if (hd.edge) hd.edge.hidden = true;
      hd.card.hidden = false;
      viewport()?.classList.remove('has-hd');
      hd.nodes.title.textContent = t('Draw a detail preview on a flat map');
      hd.nodes.caption.textContent = t('Use Stretched at the original meridian to keep the refined terrain aligned.');
      hd.nodes.note.textContent = '';
      [hd.nodes.style, hd.nodes.scale, hd.nodes.save, hd.nodes.redo].forEach(node => { node.hidden = true; });
      hd.nodes.prepare.hidden = false;
    }

    function armHd() {
      ensureHd();
      if (!hd.select) return;
      if (!hdUsesFlatMap()) { hdProjectionPrompt(); return; }
      hd.waitingForFlatMap = false;
      hd.worldId = worldId();
      hd.nodes.prepare.hidden = true;
      [hd.nodes.style, hd.nodes.scale, hd.nodes.save, hd.nodes.redo].forEach(node => { node.hidden = false; });
      hd.card.hidden = true;
      hd.arming = true;
      hd.select.hidden = false;
      hd.select.classList.remove('is-nudged');
      hd.select.querySelector('.map-hd-prompt').textContent =
        t('Drag a rectangle over the map to rebuild it in high detail · click uses the view you are zoomed into · Esc cancels');
      hdButton()?.setAttribute('aria-pressed', 'true');
      viewport()?.classList.add('is-hd-arming');
    }

    function disarmHd() {
      hd.arming = false;
      hd.drag = null;
      if (hd.select) { hd.select.hidden = true; hd.box.hidden = true; }
      viewport()?.classList.remove('is-hd-arming');
      if (!hd.on) hdButton()?.setAttribute('aria-pressed', 'false');
    }

    function hdQuery(bounds) {
      const id = worldId();
      return `north=${bounds.north.toFixed(3)}&south=${bounds.south.toFixed(3)}&west=${bounds.west.toFixed(3)}&east=${bounds.east.toFixed(3)}&scale=${hd.scale}`
        + (id ? `&world=${encodeURIComponent(id)}` : '');
    }

    function fitHdImage() {
      if (!hd.on || !hd.img || !(hd.shown || hd.bounds)) return;
      const plate = currentPlate();
      if (!plate) return;
      const { north, south, west, east } = hd.shown || hd.bounds;
      const fx0 = (west + 180) / 360;
      const fx1 = (east + 180) / 360;
      const fy0 = (90 - north) / 180;
      const fy1 = (90 - south) / 180;
      hd.img.style.left = `${plate.left + fx0 * plate.width}px`;
      hd.img.style.top = `${plate.top + fy0 * plate.height}px`;
      hd.img.style.width = `${Math.max(1, (fx1 - fx0) * plate.width)}px`;
      hd.img.style.height = `${Math.max(1, (fy1 - fy0) * plate.height)}px`;
      fitHdInk(plate.left + fx0 * plate.width, plate.top + fy0 * plate.height,
        Math.max(1, (fx1 - fx0) * plate.width), Math.max(1, (fy1 - fy0) * plate.height));
      sharpenHdSoon();
      // The edge is a hairline on screen whatever the zoom, and gone while
      // the region fills the view.
      const view = viewport()?.getBoundingClientRect();
      const drawn = hd.img.getBoundingClientRect();
      const covering = Boolean(view && drawn.width
        && drawn.left <= view.left + 1 && drawn.right >= view.right - 1
        && drawn.top <= view.top + 1 && drawn.bottom >= view.bottom - 1);
      hd.img.classList.toggle('is-covering', covering);
      if (hd.edge) {
        hd.edge.hidden = hd.img.hidden || covering || !view || !drawn.width;
        if (!hd.edge.hidden) {
          hd.edge.style.left = `${drawn.left - view.left}px`;
          hd.edge.style.top = `${drawn.top - view.top}px`;
          hd.edge.style.width = `${drawn.width}px`;
          hd.edge.style.height = `${drawn.height}px`;
        }
      }
    }

    /* The ink is laid out at its size on screen and scaled back down by the
       zoom (as map-tiles.js lays out its tiles), so the browser draws its
       lines at the screen's pixels, not magnified from the stage's. */
    function fitHdInk(left, top, width, height) {
      if (!hd.ink) return;
      const zoom = Math.max(0.1, Number(appState().mapZoom) || 1);
      Object.assign(hd.ink.style, { left: `${left}px`, top: `${top}px`,
        width: `${width * zoom}px`, height: `${height * zoom}px`,
        transformOrigin: '0 0', transform: `scale(${1 / zoom})` });
    }

    /* The window's width on screen in the screen's own pixels, rounded up
       to a power of two as the server rounds it. */
    function hdPixels() {
      const plate = plateRectOnScreen();
      const bounds = hd.shown || hd.bounds;
      if (!plate || !bounds) return 0;
      const wanted = (bounds.east - bounds.west) / 360 * plate.width * (win.devicePixelRatio || 1);
      if (!(wanted > 0)) return 0;
      return Math.min(HD_MAX_PIXELS, 2 ** Math.ceil(Math.log2(Math.max(64, wanted))));
    }

    /* Zoomed in past the pixels the picture was drawn at, draw it again at
       the screen's, once the map comes to rest: the window's simulation is
       kept, so only the picture is drawn. */
    function sharpenHdSoon() {
      if (!hd.on || !hd.shown || !hd.pixels) return;
      if (hdPixels() <= hd.pixels) return;
      if (hd.sharpen) win.clearTimeout(hd.sharpen);
      hd.sharpen = win.setTimeout(() => {
        hd.sharpen = null;
        const s = appState();
        if (s.isPanning || s.zoomDrag) { sharpenHdSoon(); return; }
        if (hd.on && hd.shown && hdPixels() > hd.pixels) loadHdImage();
      }, 300);
    }

    function simulationSize() {
      const s = appState();
      const view = (s.mapCatalog || []).find(row => row.id === s.activeLayer);
      const size = view?.resolution?.simulation_dimensions;
      return size?.width > 0 && size?.height > 0 ? size : null;
    }

    /* Whether one HD region re-simulates `bounds` whole at `scale`. */
    function hdFits(bounds, scale) {
      const size = simulationSize();
      if (!size) return true;
      const rows = (bounds.north - bounds.south) / (180 / size.height) + 2 * HD_MARGIN_CELLS;
      const columns = (bounds.east - bounds.west) / (360 / size.width) + 2 * HD_MARGIN_CELLS;
      return rows * columns * scale * scale <= HD_MAX_FINE_CELLS;
    }

    /* `bounds` at `scale`, or the largest window about its middle that one
       HD region holds at that scale (marked `shrunk`). */
    function fitHdBounds(bounds, scale) {
      if (hdFits(bounds, scale)) return bounds;
      const lat = (bounds.north + bounds.south) / 2, lon = (bounds.west + bounds.east) / 2;
      let half = { lat: (bounds.north - bounds.south) / 2, lon: (bounds.east - bounds.west) / 2 };
      for (let step = 0; step < 60; step++) {
        half = { lat: half.lat * 0.92, lon: half.lon * 0.92 };
        const smaller = { north: lat + half.lat, south: lat - half.lat,
          west: lon - half.lon, east: lon + half.lon, shrunk: true };
        if (hdFits(smaller, scale)) return smaller;
      }
      return null;
    }

    /* Zoom the map so the region fills most of the viewport, through the
       pan and zoom the map already owns. */
    function zoomToBounds(bounds) {
      const host = viewport();
      const plate = plateRectOnScreen();
      const st = appState();
      if (!host || !plate || !st.mapPan) return;
      const zoom = Number(st.mapZoom) || 1;
      const box = host.getBoundingClientRect();
      const dfx = (bounds.east - bounds.west) / 360;
      const dfy = (bounds.north - bounds.south) / 180;
      const widthAtOne = plate.width / zoom * dfx;
      const heightAtOne = plate.height / zoom * dfy;
      if (!(widthAtOne > 0) || !(heightAtOne > 0)) return;
      const target = Math.min(win.AtlasMapWorkspace?.DEEP_ZOOM || 6, Math.max(0.6,
        Math.min(box.width * 0.82 / widthAtOne, box.height * 0.82 / heightAtOne)));
      st.mapZoom = target;
      g('updateMapTransform')?.();
      centreOn(((bounds.west + bounds.east) / 2 + 180) / 360, (90 - (bounds.north + bounds.south) / 2) / 180);
    }

    /* Zoom and centre so the view shows no more than `bounds`: the
       stretched map comes back to the ground the author was looking at,
       inside the window refined around it. */
    function coverBounds(bounds) {
      const host = viewport();
      const plate = plateRectOnScreen();
      const st = appState();
      if (!host || !plate || !st.mapPan || !bounds) return;
      const zoom = Number(st.mapZoom) || 1;
      const box = host.getBoundingClientRect();
      const widthAtOne = plate.width / zoom * (bounds.east - bounds.west) / 360;
      const heightAtOne = plate.height / zoom * (bounds.north - bounds.south) / 180;
      if (!(widthAtOne > 0) || !(heightAtOne > 0)) return;
      st.mapZoom = Math.min(win.AtlasMapWorkspace?.DEEP_ZOOM || 6,
        Math.max(box.width / widthAtOne, box.height / heightAtOne));
      g('updateMapTransform')?.();
      centreOn(((bounds.west + bounds.east) / 2 + 180) / 360, (90 - (bounds.north + bounds.south) / 2) / 180);
    }

    function loadHdImage() {
      const id = worldId();
      if (!id || !hd.bounds || !hd.img) return;
      // The window as it was asked for: the server clamps it the same way
      // for the picture as for the summary, so both are one simulation.
      const query = hdQuery(hd.asked || hd.bounds);
      // Drawn at the screen's pixels with its coast and rivers as lines;
      // the picture on screen stays until the new one is ready.
      const bounds = hd.bounds, served = Number(hd.summary?.scale) || hd.scale;
      const was = hd.shown;
      hd.shown = bounds;
      const pixels = hdPixels();
      hd.shown = was;
      // No width while the map is being laid out: the plate as simulated.
      const base = `/api/worlds/${encodeURIComponent(id)}/downscale/image?${query}`
        + (pixels > 0 ? `&px=${pixels}` : '');
      const url = `${base}&style=${encodeURIComponent(hd.style)}`;
      const request = hd.request;
      if (!hd.shown) hd.img.classList.add('is-loading');
      const next = new win.Image();
      next.onload = async () => {
        if (request !== hd.request || !hd.on) return;
        let geography = null;
        try {
          const answer = await win.fetch(`${base}&kind=geography`);
          if (answer.ok) geography = await answer.json();
        } catch (_error) {
          // The picture alone still shows the region.
        }
        if (request !== hd.request || !hd.on) return;
        hd.img.src = url;
        hd.img.hidden = false;
        hd.img.classList.remove('is-loading');
        // Where the raster lies: the window grown to whole saved cells.
        const extent = geography?.extent;
        hd.shown = Array.isArray(extent) && extent.length === 4
          ? { north: extent[0], south: extent[1], west: extent[2], east: extent[3] } : bounds;
        hd.served = served;
        hd.pixels = pixels;
        drawHdInk(geography);
        fitHdImage();
        syncRealDetail();
        continueHd();
      };
      next.onerror = () => {
        if (request === hd.request) hd.img.classList.remove('is-loading');
      };
      next.src = url;
      hd.nodes.save.href = url;
      hd.nodes.save.download = `hd-region-${hd.style}-${served}x.png`;
    }

    function drawHdInk(geography) {
      if (!hd.ink) return;
      hd.ink.replaceChildren();
      if (!geography?.paths?.length) { hd.ink.setAttribute('hidden', ''); return; }
      hd.ink.setAttribute('viewBox', `0 0 ${geography.width} ${geography.height}`);
      const svgNS = 'http://www.w3.org/2000/svg';
      const rivers = geography.paths.filter(path => path.kind === 'rivers');
      // Casing under every river core keeps confluences from cutting one
      // another, as the map's own tiles draw them.
      const layers = [...geography.paths.filter(path => path.kind !== 'rivers'),
        ...rivers.map(path => ({ ...path, casing: true })), ...rivers];
      for (const path of layers) {
        const line = doc.createElementNS(svgNS, 'path');
        line.setAttribute('d', path.d);
        line.setAttribute('fill', 'none');
        line.setAttribute('stroke', path.casing ? '#244354' : path.colour);
        line.setAttribute('stroke-opacity', path.casing ? '0.55' : '1');
        line.setAttribute('stroke-width', String(Math.min(4, Number(path.width) || 0.7) + (path.casing ? 0.6 : 0)));
        line.setAttribute('stroke-linecap', 'round');
        line.setAttribute('stroke-linejoin', 'round');
        line.setAttribute('vector-effect', 'non-scaling-stroke');
        line.dataset.geography = path.kind;
        hd.ink.appendChild(line);
      }
      hd.ink.removeAttribute('hidden');
    }

    /* The next finer step of a refinement shown coarse first. */
    function continueHd() {
      const progress = hd.progress;
      if (!progress || !hd.on) return;
      const next = progress.scales.shift();
      if (!next) { hd.progress = null; return; }
      buildHd(progress.bounds, { keepView: true, scale: next, progressive: true });
    }

    async function buildHd(bounds, { keepView = false, scale = null, progressive = false } = {}) {
      const id = worldId();
      ensureHd();
      if (!id || !hd.card) return;
      if (!hdUsesFlatMap()) { hdProjectionPrompt(); return; }
      disarmHd();
      if (!progressive) hd.progress = null;
      if (scale) { hd.scale = scale; hd.nodes.scale.value = String(scale); }
      // A window wider than one HD region holds at this scale was served
      // coarser, and 8x looked like nothing happened: ask for the middle of
      // it at the scale chosen instead, and say so.
      const fitted = fitHdBounds(bounds, hd.scale) || bounds;
      bounds = { north: fitted.north, south: fitted.south, west: fitted.west, east: fitted.east };
      if (hd.worldId !== id) { hd.shown = null; hd.served = 0; }
      hd.on = true;
      hd.worldId = id;
      hd.bounds = bounds;
      hd.asked = bounds;
      hd.summary = null;
      hd.card.hidden = false;
      // The picture on screen stays until the finer one replaces it.
      if (!hd.shown) {
        hd.img.hidden = true;
        hd.ink?.setAttribute('hidden', '');
        if (hd.edge) hd.edge.hidden = true;
      }
      hdButton()?.setAttribute('aria-pressed', 'true');
      viewport()?.classList.add('has-hd');
      // The HD region holds the view now; the sharpened plate steps aside.
      win.AtlasMapSharpen?.instance?.sync?.();
      hd.nodes.title.textContent = t('Re-simulating at {scale}×…', { scale: hd.scale });
      hd.nodes.caption.textContent = t('generated relief, solved climate and drainage');
      hd.nodes.note.textContent = '';
      if (!keepView) zoomToBounds(bounds);
      const request = ++hd.request;
      try {
        const response = await win.fetch(`/api/worlds/${encodeURIComponent(id)}/downscale?${hdQuery(bounds)}`);
        const data = await response.json();
        if (request !== hd.request || !hd.on) return;
        if (!response.ok) throw new Error(data.error || t('The region could not be re-simulated'));
        hd.summary = data;
        const [north, south, west, east] = data.bounds || [bounds.north, bounds.south, bounds.west, bounds.east];
        hd.bounds = { north, south, west, east };
        const served = Number(data.scale) || hd.scale;
        hd.nodes.title.textContent = t('Detail preview · {scale}×', { scale: served });
        const parts = [];
        if (data.km_per_cell) parts.push(t('{km} km per cell', { km: decimalText(Number(data.km_per_cell).toFixed(1)) }));
        if (data.shape) parts.push(t('{columns} × {rows} cells', { columns: data.shape[1], rows: data.shape[0] }));
        if (data.river_cells) parts.push(t('{count} river cells', { count: deviceNumber(data.river_cells) }));
        if (data.relief_gain_m) parts.push(t('relief +{metres} m', { metres: Math.round(data.relief_gain_m) }));
        if (data.bifurcation_ratio) {
          parts.push(t('Horton ratio {ratio} (Earth 3–5)', { ratio: decimalText(Number(data.bifurcation_ratio).toFixed(1)) }));
        }
        hd.nodes.caption.textContent = parts.join(' · ');
        hd.nodes.note.textContent = served < hd.scale
          ? `${t('Served at {served}× because the rectangle is large; choose a smaller one for {scale}×.', { served, scale: hd.scale })} ${data.provenance?.note || ''}`
          : fitted.shrunk
            ? `${t('{scale}× covers the middle of the view, the most one detail preview re-simulates at {scale}×. Zoom in to refine all of it.', { scale: served })} ${data.provenance?.note || ''}`
            : (data.provenance?.note || '');
        loadHdImage();
        syncRealDetail();
      } catch (error) {
        if (request !== hd.request) return;
        hd.nodes.title.textContent = t('Detail preview unavailable');
        hd.nodes.caption.textContent = '';
        hd.nodes.note.textContent = error?.message || String(error);
      }
    }

    function setHd(on) {
      ensureHd();
      if (!hd.card) return;
      if (on) {
        if (hd.on || hd.arming) return;
        armHd();
        return;
      }
      hd.request += 1;
      hd.waitingForFlatMap = false;
      hd.pendingBounds = null;
      hd.on = false;
      hd.worldId = null;
      hd.bounds = null;
      hd.asked = null;
      hd.summary = null;
      hd.card.hidden = true;
      hd.img.hidden = true;
      if (hd.edge) hd.edge.hidden = true;
      hd.img.removeAttribute('src');
      hd.shown = null;
      hd.served = 0;
      hd.pixels = 0;
      hd.progress = null;
      hd.ink?.replaceChildren();
      hd.ink?.setAttribute('hidden', '');
      disarmHd();
      viewport()?.classList.remove('has-hd');
      hdButton()?.setAttribute('aria-pressed', 'false');
      win.AtlasMapSharpen?.instance?.sync?.();
      syncRealDetail();
    }

    function toggleHd() {
      if (hd.on || (hd.card && !hd.card.hidden)) { setHd(false); return; }
      if (hd.arming) { disarmHd(); return; }
      setHd(true);
    }

    function onHdKey(event) {
      if (event.key !== 'Escape') return;
      if (hd.arming) { disarmHd(); event.stopPropagation(); }
    }

    /* ======================================================= real detail */
    /* A few screen pixels per simulation cell on, the map can only magnify
       what was saved: its tiles interpolate between cells. Sharpen as I
       zoom (web/map-sharpen.js) lays finer ground over the view by itself;
       where it does not (turned off, a curved map, a map other than the
       relief), offer the real thing for the ground on screen -- the HD
       region, re-simulated there. */
    const REAL_DETAIL_CELL_PX = 5;
    const REAL_DETAIL_SNAP_DEG = 2;
    // A tenth of the view on every side: a small pan stays on refined ground.
    const REAL_DETAIL_MARGIN = 0.1;
    // world/downscale.py MAX_SPAN_DEG, the widest window re-simulated whole.
    const REAL_DETAIL_MAX_SPAN_DEG = 90;
    const real = { card: null, nodes: {}, dismissed: false, text: '' };

    function ensureRealDetail() {
      if (real.card) return real.card;
      const host = viewport();
      if (!host) return null;
      real.card = make('div', 'map-real-detail', { hidden: '', role: 'group', 'aria-label': t('Real detail') });
      watchCard(real.card);
      real.nodes.text = make('span', 'map-real-detail-text', { role: 'status' });
      real.nodes.show = make('button', 'map-real-detail-show', { type: 'button', text: t('Show real detail'),
        'data-tip': 'Re-simulate the ground on screen as a detail preview. The saved world stays unchanged.' });
      real.nodes.close = make('button', 'map-real-detail-close', { type: 'button', text: '×',
        'aria-label': t('Close real detail'), 'data-tip': 'Hide this offer until you zoom out', 'data-panel-close': '' });
      real.card.append(real.nodes.text, real.nodes.show, real.nodes.close);
      host.appendChild(real.card);
      ['pointerdown', 'mousedown', 'click', 'wheel', 'dblclick'].forEach(type => {
        real.card.addEventListener(type, event => event.stopPropagation());
      });
      real.nodes.show.addEventListener('click', showRealDetail);
      real.nodes.close.addEventListener('click', () => {
        real.dismissed = true;
        syncRealDetail();
      });
      resizer?.observe(real.card);
      return real.card;
    }

    /* Screen pixels one simulation cell spans, on a map the tiles redraw;
       0 for every other picture. */
    function cellPixels() {
      const s = appState();
      const view = (s.mapCatalog || []).find(row => row.id === s.activeLayer);
      const columns = Number(view?.resolution?.simulation_dimensions?.width);
      // Language families follow saved territories. The terrain detail
      // preview cannot infer new language boundaries between those cells.
      if (!view?.resolution?.tiles || view.id === 'languages' || view.layout !== 'world-map' || !(columns > 0)) return 0;
      const plate = plateRectOnScreen();
      return plate ? plate.width / columns : 0;
    }

    /* The window on screen with a margin, so a small pan stays inside the
       refined ground, grown to whole steps of a few degrees so it asks for
       the same window again and finds it cached. `seen` is the bare view. */
    function realDetailBounds() {
      const seen = visibleBounds();
      if (!seen) return null;
      const step = REAL_DETAIL_SNAP_DEG;
      const padX = (seen.east - seen.west) * REAL_DETAIL_MARGIN;
      const padY = (seen.north - seen.south) * REAL_DETAIL_MARGIN;
      return { north: Math.min(90, Math.ceil((seen.north + padY) / step) * step),
        south: Math.max(-90, Math.floor((seen.south - padY) / step) * step),
        west: Math.floor((seen.west - padX) / step) * step,
        east: Math.ceil((seen.east + padX) / step) * step, seen };
    }

    /* Whether a window fits what the HD region will re-simulate whole;
       wider, the server would shrink it and leave magnified cells showing. */
    function fitsRealDetail(bounds, scale = 2) {
      return bounds.east - bounds.west <= REAL_DETAIL_MAX_SPAN_DEG
        && bounds.north - bounds.south <= REAL_DETAIL_MAX_SPAN_DEG
        && hdFits(bounds, scale);
    }

    /* The refinement a view wants: 2x once a cell is five pixels, 4x at
       ten, 8x at twenty, each as much finer as the screen can show. */
    function wantedScale(pixels = cellPixels()) {
      return pixels >= 20 ? 8 : pixels >= 10 ? 4 : 2;
    }

    function refined(bounds) {
      const asked = hd.on && hd.asked;
      const seen = bounds.seen || bounds;
      const scale = Math.max(hd.served || 0, hd.progress ? 8 : 0, hd.summary ? 0 : hd.scale);
      return Boolean(asked && seen.north <= asked.north && seen.south >= asked.south
        && seen.west >= asked.west && seen.east <= asked.east
        && (scale >= wantedScale() || !fitsRealDetail(bounds, wantedScale())));
    }

    /* Whether the picture on screen already covers `bounds`. */
    function refinedWindow(bounds) {
      const shown = hd.on && hd.shown;
      const seen = bounds.seen || bounds;
      return Boolean(shown && seen.north <= shown.north && seen.south >= shown.south
        && seen.west >= shown.west && seen.east <= shown.east);
    }

    function syncRealDetail() {
      if (!active) return;
      const pixels = cellPixels();
      // Most of the world on screen is not a close look, however coarse
      // its grid (visibleBounds is null then).
      const bounds = pixels >= REAL_DETAIL_CELL_PX && worldId() ? realDetailBounds() : null;
      // Zooming back out ends a dismissal; the next deep zoom offers again.
      if (!bounds) real.dismissed = false;
      // A window being built, one already covering the view, or a view
      // Sharpen as I zoom is sharpening, is not offered.
      const sharpen = win.AtlasMapSharpen?.instance;
      const wanted = Boolean(bounds && !hd.arming && !refined(bounds) && !(hd.on && !hd.summary)
        && !sharpen?.handles?.());
      if (!wanted && !real.card) return;
      ensureRealDetail();
      // Wider than one HD region, the view would be only partly refined:
      // say how to get there rather than offer half of it.
      const fits = wanted && fitsRealDetail(bounds);
      // The HD card, when it is up, is where its region is managed.
      const show = wanted && !real.dismissed && (!hd.card || hd.card.hidden);
      if (show) {
        const values = { pixels: Math.round(pixels) };
        // Sharpen as I zoom works on every projection; a view a little too
        // wide for one of its windows is sharpened a zoom step further in.
        // It used to say Sharpen worked on the Stretched map only and offer
        // to switch the projection, when a little more zoom was the answer.
        const nearly = sharpen?.enabled?.() && sharpen.reason?.() === 'wide';
        const text = nearly ? t('Magnified: one cell is {pixels} px. Zoom in a little more to sharpen it.', values)
          : !fits ? t('Magnified: one cell is {pixels} px. Zoom in a little more for real detail.', values)
            : t('Magnified: one cell is {pixels} px', values);
        if (real.text !== text) { real.text = text; real.nodes.text.textContent = text; }
        const label = hdUsesFlatMap() ? t('Show real detail') : t('Stretch and show real detail');
        if (real.nodes.show.textContent !== label) real.nodes.show.textContent = label;
        real.nodes.show.hidden = !fits || nearly;
      }
      if (real.card.hidden === show) {
        real.card.hidden = !show;
        queueCardClearance();
      }
    }

    function showRealDetail() {
      const bounds = realDetailBounds();
      if (!bounds || !fitsRealDetail(bounds) || !ensureHd()) return;
      // Coarse first, then finer: 2x is a second or two for a screenful
      // and shows at once, 4x and 8x replace it as they arrive. Each step
      // is as fine as one HD region holds over the whole view.
      const target = wantedScale();
      const scales = HD_SCALES.filter(scale => scale <= target && hdFits(bounds, scale)
        && scale > (refinedWindow(bounds) ? hd.served : 0));
      if (!scales.length) return;
      hd.scale = scales[0];
      hd.nodes.scale.value = String(hd.scale);
      if (hdUsesFlatMap()) {
        hd.progress = { bounds, scales: scales.slice(1) };
        buildHd(bounds, { keepView: true, scale: scales[0], progressive: true });
      } else {
        // The HD region is drawn on the flat map: the card's own switch to
        // it, then this window once that map is drawn.
        hd.pendingBounds = bounds;
        hd.nodes.prepare.click();
      }
      syncRealDetail();
    }


    /* ============================================================== grid */
    /* A square (graticule) or hex grid over the plate, cycled with one
       button. Drawn as an SVG pattern so a fine hex grid costs one tile,
       and sized in degrees or kilometres of this world, not pixels. Over
       either grid the author can mark lines: the world's own equator,
       tropics and polar circles, and lines of their own ("i cant tell where
       my polar circle is cus theres no way to draw a specific latitude
       line", Delta V14 tester). Those are kept with the world, in its
       presentation; the grid's kind and spacing are this window's. */
    const GRID_MODES = ['off', 'square', 'hex'];
    const GRID_SIZES = Object.freeze({
      square: GRID_SPACINGS.map(step => [String(step), `${step}°`]),
      hex: [['250', '250 km'], ['500', '500 km'], ['1000', '1,000 km'], ['2000', '2,000 km']],
    });
    const grid = { mode: 'off', size: { square: '10', hex: '1000' }, svg: null, card: null, nodes: {},
      drawn: '', labels: null, labelPool: [], lines: null, covers: null, coverWatch: false };

    function planetRadiusKm() {
      const world = appState().activeWorldData || {};
      const candidates = [world.planet_radius_km, world.manifest?.resolved_config?.radius_km, world.summary?.planet?.radius_km];
      const radius = candidates.map(Number).find(value => Number.isFinite(value) && value > 0);
      return radius || 6371;
    }

    const sheet = () => win.AtlasFlatSheet;
    const sizeKey = () => sheet() ? (grid.mode === 'square' ? 'sheet' : 'sheetHex') : grid.mode;
    function sheetSpacing() {
      const current = sheet();
      const extent = Math.max(current.width_km, current.height_km);
      const choices = sheetChoices(extent);
      const picked = Number(grid.size[sizeKey()]);
      const size = choices.includes(picked) ? picked : choices.find(n => n >= extent / 16) || choices.at(-1);
      const rect = plateRectOnScreen();
      const scale = rect && Math.min(rect.width / current.width_km, rect.height / current.height_km);
      return {size, choices, scale, ...fittedSpacing(size, scale, SHEET_STEPS)};
    }

    function squarePaths(spacing) {
      return sheetPaths(sheetPlan(sheet(), spacing.size, spacing.scale, null, false));
    }

    function ensureGrid() {
      if (grid.card) return grid.card;
      const host = viewport();
      const st = stage();
      if (!host || !st) return null;
      grid.svg = doc.createElementNS('http://www.w3.org/2000/svg', 'svg');
      grid.svg.setAttribute('class', 'map-grid-overlay');
      grid.svg.setAttribute('viewBox', '0 0 1000 500');
      grid.svg.setAttribute('preserveAspectRatio', 'none');
      grid.svg.setAttribute('aria-hidden', 'true');
      /* An SVG element has no `hidden` property, only the attribute: setting
         the property made a plain expando and the grid never went away. */
      grid.svg.setAttribute('hidden', '');
      st.appendChild(grid.svg);
      // The degrees and the marked lines' names, over the viewport rather
      // than in the zoomed stage, so they stay one size at any zoom.
      grid.labels = make('div', 'map-grid-labels', { 'aria-hidden': 'true', hidden: '' });
      host.appendChild(grid.labels);
      watchCovers();
      grid.card = make('div', 'map-grid-card', { hidden: '', role: 'group', 'aria-label': t('Map grid') });
      grid.nodes.title = make('strong', null, { text: t('Grid') });
      grid.nodes.size = make('select', 'map-grid-pick', { 'aria-label': t('Grid cell size'),
        'data-tip': 'Squares are degrees of latitude and longitude; hexes are sized in kilometres on this world.' });
      grid.nodes.mode = make('button', 'map-grid-mode', { type: 'button', text: t('Hex'),
        'data-tip': 'Switch between a square graticule and a hex grid.' });
      // The Lines popover, shared with the continent and region maps' grid.
      grid.lines = createLinesPanel({
        doc, win, t, id: 'map-grid-lines-panel', worldId,
        presentation: () => appState().mapPresentation,
        changed: () => {
          grid.drawn = '';
          renderGrid();
        },
        measure: () => {
          const button = el('btn-map-measure');
          if (button && button.getAttribute('aria-pressed') !== 'true') button.click();
        },
        place: placeLines,
      });
      grid.nodes.lines = grid.lines.toggle;
      grid.nodes.off = make('button', 'map-grid-off', { type: 'button', text: t('Off'),
        'data-tip': t('Remove the measurement grid from the map.') });
      grid.nodes.note = make('span', 'map-grid-note', { role: 'status' });
      grid.card.append(grid.nodes.title, grid.nodes.size, grid.nodes.mode, grid.nodes.lines, grid.nodes.off,
        grid.nodes.note, grid.lines.panel);
      host.appendChild(grid.card);
      ['pointerdown', 'mousedown', 'click', 'wheel', 'dblclick', 'keydown'].forEach(type => {
        grid.card.addEventListener(type, event => event.stopPropagation());
      });
      grid.nodes.size.addEventListener('change', () => {
        grid.size[sizeKey()] = grid.nodes.size.value;
        renderGrid();
        rememberGrid();
      });
      grid.nodes.mode.addEventListener('click', () => setGrid(grid.mode === 'hex' ? 'square' : 'hex'));
      grid.nodes.off.addEventListener('click', () => setGrid('off'));
      return grid.card;
    }

    /* A composite or illustrated sheet (four globes, an atlas plate) is not
       one map of the world in one projection, so no grid can lie true on it. */
    function gridFitsView() {
      const s = appState();
      const view = (s.mapCatalog || []).find(row => row.id === s.activeLayer) || null;
      return !view || (view.inspectable !== false && !globalThis.AtlasMapKeyView?.enabled(s, view));
    }

    /* Screen pixels per degree of longitude on the sheet as shown. */
    function pixelsPerDegree() {
      const plate = plateRectOnScreen();
      return plate ? plate.width / 360 : 0;
    }

    /* The spacing the squares are drawn at now: thinned while zoomed out. */
    function shownSpacing() {
      return fittedSpacing(grid.size.square, pixelsPerDegree());
    }

    function currentProjection() {
      return typeof globalThis !== 'undefined' ? globalThis.AtlasMapProjection : null;
    }

    function renderGrid() {
      if (!grid.svg) return;
      if (grid.mode === 'off') {
        grid.svg.setAttribute('hidden', '');
        grid.svg.innerHTML = '';
        grid.drawn = '';
        grid.labels?.setAttribute('hidden', '');
        return;
      }
      const fits = gridFitsView();
      grid.card?.classList?.toggle('is-unavailable', !fits);
      if (!fits) {
        if (grid.nodes.note) {
          grid.nodes.note.textContent = t('No grid on this sheet: it is not one map of the world. Choose a single map, such as Physical relief.');
        }
        grid.svg.setAttribute('hidden', '');
        grid.svg.innerHTML = '';
        grid.drawn = '';
        grid.labels?.setAttribute('hidden', '');
        return;
      }
      const flat = sheet();
      const projection = flat ? null : currentProjection();
      const spacing = flat ? sheetSpacing() : grid.mode === 'square' ? shownSpacing() : { step: 0, thinned: false };
      if (grid.nodes.note) {
        grid.nodes.note.textContent = spacing.thinned
          ? flat ? t('Showing every {step}. Zoom in for {chosen}.', {
            step: sheetDistance(spacing.step), chosen: sheetDistance(spacing.size) })
          : t('Showing every {step}°: zoom in for {chosen}°', { chosen: grid.size.square, step: spacing.step })
          : '';
      }
      const marked = flat ? [] : markedLines(appState().mapPresentation, t);
      // Drawn again only when what it shows has changed: a zoom that keeps
      // the spacing keeps the drawing.
      const key = [flat?.width_km, flat?.height_km, grid.mode, grid.size[sizeKey()], spacing.step, projection?.activeId?.() || '',
        projection?.isActive?.() ? Number(projection.centreLongitude?.()) || 0 : 'plain',
        JSON.stringify(marked)].join('|');
      if (key !== grid.drawn) {
        grid.drawn = key;
        const majorEvery = majorSpacing(spacing.step);
        const graticule = grid.mode === 'square'
          ? flat ? squarePaths(spacing) : projectedGraticule(spacing.step, projection, majorEvery) : { lines: '' };
        let markup;
        if (graticule.lines || (flat && grid.mode === 'square')) {
          markup = `<path class="map-grid-lines" d="${graticule.lines}" />`
            + `<path class="map-grid-major" d="${graticule.major}" />`;
        } else {
          const size = flat || grid.mode === 'square' ? spacing.step : grid.size.hex;
          const pattern = gridPatternMarkup(grid.mode, size, planetRadiusKm(), flat);
          const outline = grid.mode === 'hex' ? projectedOutline(projection) : '';
          markup = `<defs><pattern id="map-grid-pattern" patternUnits="userSpaceOnUse" width="${pattern.width.toFixed(3)}" height="${pattern.height.toFixed(3)}">${pattern.shapes}</pattern>`
            + (outline ? `<clipPath id="map-grid-world">${[].concat(outline).map(points => `<polygon points="${points}" />`).join('')}</clipPath>` : '')
            + '</defs>'
            + `<rect x="0" y="0" width="1000" height="500" fill="url(#map-grid-pattern)"${outline ? ' clip-path="url(#map-grid-world)"' : ''} />`
            + (grid.mode === 'square' ? `<path class="map-grid-major" d="${plainMajor(majorEvery)}" />` : '');
        }
        markup += marked.map(line => {
          const d = sheetLine(line.axis, line.value, projection);
          return d ? `<path class="map-grid-mark is-${line.kind}" style="stroke: ${line.ink}" d="${d}" />` : '';
        }).join('');
        grid.svg.innerHTML = markup;
      }
      // Over an HD region's picture, which may have joined the stage later.
      if (hd.img && grid.svg.compareDocumentPosition?.(hd.img) & 4) hd.img.after?.(grid.svg);
      grid.svg.removeAttribute('hidden');
      fitGrid();
      const keyForSize = flat ? [sizeKey(), Units.current(), spacing.choices.length].join(':') : grid.mode;
      if (grid.nodes.size.dataset.mode !== keyForSize) {
        const choices = flat ? spacing.choices.map(n => [String(n), sheetDistance(n)]) : GRID_SIZES[grid.mode];
        grid.nodes.size.replaceChildren(...choices.map(([value, text]) => make('option', null, {value, text})));
        grid.nodes.size.dataset.mode = keyForSize;
        grid.nodes.size.dataset.tip = flat ? t('Grid spacing on the sheet, measured from its centre.')
          : t('Squares are degrees of latitude and longitude; hexes are sized in kilometres on this world.');
        grid.nodes.mode.dataset.tip = flat ? t('Switch between squares and hexes on this sheet.')
          : t('Switch between a square graticule and a hex grid.');
        grid.nodes.lines.hidden = Boolean(flat);
        if (flat) grid.lines.setOpen(false);
      }
      grid.nodes.size.value = flat ? String(spacing.size) : grid.size[grid.mode];
      grid.nodes.title.dataset.i18n = grid.mode === 'hex' ? 'Hex grid' : 'Square grid';
      grid.nodes.title.textContent = t(grid.nodes.title.dataset.i18n);
      grid.nodes.mode.textContent = grid.mode === 'hex' ? t('Squares') : t('Hexes');
      scheduleGridLabels();
      grid.lines?.sync();
    }

    /* The labels follow a pan at the next frame, once however many stage
       changes the frame brought. */
    function scheduleGridLabels() {
      if (typeof win.requestAnimationFrame !== 'function') { syncGridLabels(); return; }
      if (grid.labelFrame) return;
      grid.labelFrame = win.requestAnimationFrame(() => {
        grid.labelFrame = 0;
        syncGridLabels();
      });
    }

    /* Until the picture has its size the grid waits unseen: drawn on a
       guessed box it is the grid that stops short of the map.
       Laid out at the plate's size on screen and scaled back down by the
       zoom (map-geometry.js fitPlateOverlay), as the measuring line and the
       HD region's ink are: laid out at the plate's unzoomed size, the zoom
       magnified lines already drawn, and at 1° zoomed in a tester saw thick
       soft bands where hairlines belong (Delta V16). Its viewBox stays the
       plate's, so nothing in it moves; its strokes (non-scaling) are screen
       pixels at every zoom. */
    function fitGrid() {
      if (!grid.svg) return;
      if (!imageReady()) { grid.svg.setAttribute('data-waiting', ''); return; }
      grid.svg.removeAttribute('data-waiting');
      fitOnScreen(grid.svg);
    }

    /* An overlay of the plate drawn at the screen's pixels, or fitted to
       the plate where the geometry module is not loaded (a bare page). */
    function fitOnScreen(node) {
      const plate = currentPlate();
      const geometry = win.AtlasMapGeometry;
      if (!plate || !node || typeof geometry?.fitPlateOverlay !== 'function') {
        fitToPlate(node);
        if (node?.style) Object.assign(node.style, { translate: '', transform: '' });
        return;
      }
      geometry.fitPlateOverlay(node, plate, Number(appState().mapZoom) || 1);
    }

    /* The degrees at the left and top of what is in view, and each marked
       line's name where it enters the view. Found by walking each line on
       the sheet as shown, so they sit right in every projection. */
    function syncGridLabels() {
      const layer = grid.labels;
      if (!layer) return;
      const host = viewport();
      const plate = plateRectOnScreen();
      if (grid.mode === 'off' || !plate || !host || !gridFitsView() || !imageReady()
          || grid.svg?.hasAttribute?.('hidden')) {
        layer.setAttribute('hidden', '');
        return;
      }
      const box = host.getBoundingClientRect();
      const projection = currentProjection();
      const toScreen = (lon, lat) => {
        const at = lonLatToPlate(lon, lat);
        return [plate.left - box.left + at.x / 1000 * plate.width, plate.top - box.top + at.y / 500 * plate.height];
      };
      const fromScreen = (x, y) => plateFractionToLonLat((x + box.left - plate.left) / plate.width,
        (y + box.top - plate.top) / plate.height);
      const span = visibleSpan(box.width, box.height, fromScreen);
      const rows = [];
      if (span && sheet() && grid.mode === 'square') {
        const {size, scale} = sheetSpacing();
        for (const line of sheetPlan(sheet(), size, scale, span).lines) {
          if (line.text) rows.push({...line, kind: 'distance'});
        }
      } else if (span && grid.mode === 'square') {
        const every = labelSpacing(shownSpacing().step, pixelsPerDegree());
        if (every) {
          for (const lat of multiplesIn(span.south, span.north, every)) {
            if (Math.abs(lat) < 90) rows.push({ axis: 'lat', value: lat, text: degreesText('lat', lat), kind: 'degrees' });
          }
          for (const lon of span.lons(every)) rows.push({ axis: 'lon', value: lon, text: degreesText('lon', lon), kind: 'degrees' });
        }
      }
      if (span && !sheet()) {
        markedLines(appState().mapPresentation, t).forEach(line => rows.push({ ...line, text: line.name }));
      }
      const placed = [];
      // The names already set: a later one stands clear of them as of a panel.
      const taken = [];
      const mercator = ['mercator', 'web-mercator'].includes(projection?.activeId?.());
      // Keep the full label inside the sheet, not just its anchor. Clip
      // its shadow too: the label layer spans the viewport, unlike the SVG.
      const left = plate.left - box.left, top = plate.top - box.top;
      const right = left + plate.width, bottom = top + plate.height;
      layer.style.clipPath = sheet()
        ? `inset(${top}px ${box.width - right}px ${box.height - bottom}px ${left}px)` : '';
      const fits = sheet() ? label => label.left >= left + 2 && label.top >= top + 2
        && label.right <= right - 2 && label.bottom <= bottom - 2
        : projection?.isAtlasProjection?.(projection.activeId?.()) ? label => projection.atlasBoxOnSheet(
        projection.activeId(),
        (label.left + box.left - plate.left) / plate.width, (label.top + box.top - plate.top) / plate.height,
        (label.right + box.left - plate.left) / plate.width, (label.bottom + box.top - plate.top) / plate.height,
      ) : null;
      for (const row of rows) {
        if (row.axis === 'lat' && mercator && Math.abs(row.value) > 75.9) continue;
        const spot = clearEntry(row, span, toScreen, box, taken, fits);
        if (spot) placed.push({ ...row, x: spot[0], y: spot[1] });
      }
      while (grid.labelPool.length < placed.length) {
        const node = make('span', 'map-grid-label');
        layer.appendChild(node);
        grid.labelPool.push(node);
      }
      grid.labelPool.forEach((node, index) => {
        const row = placed[index];
        node.hidden = !row;
        if (!row) return;
        if (node.textContent !== row.text) node.textContent = row.text;
        node.className = `map-grid-label is-${row.axis} is-${row.kind}`;
        node.style.color = row.ink || '';
        node.style.transform = `translate(${row.x.toFixed(1)}px, ${row.y.toFixed(1)}px)`;
      });
      layer.toggleAttribute?.('hidden', !placed.length);
    }

    /* Where a line's name can be read: where the line enters the view,
       past whatever stands over that edge -- the Sculpt terrain panel, a
       drawer, the map's own bars ("the sculpt terrain box covers up the
       latitude markings. so i cant see the numbers", Delta V16 tester).
       What covers a name is found where the name would lie under it, and
       kept (grid.covers) until a panel opens, closes or the view changes
       size. A name also stands clear of those already set (`taken`, which
       it joins). Null when the line shows nowhere clear. */
    function clearEntry(row, span, toScreen, box, taken = [], fits = null) {
      grid.covers ||= [];
      const width = labelWidth(row.text);
      const labelAt = (x, y) => (row.axis === 'lat'
        ? { left: x + 2, top: y - 16, right: x + 4 + width, bottom: y }
        : { left: x + 4, top: y, right: x + 6 + width, bottom: y + 14 });
      const meets = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
      const clear = (lon, lat) => {
        const at = toScreen(lon, lat);
        const label = labelAt(at[0], at[1]);
        return (fits && !fits(label)) || grid.covers.some(cover => meets(label, cover))
          || taken.some(other => meets(label, other))
          ? [NaN, NaN] : at;
      };
      for (let tries = 0; tries < 6; tries += 1) {
        const spot = lineEntry(row.axis, row.value, span, clear, box.width, box.height);
        if (!spot) return null;
        const host = viewport();
        const cover = coverOver(doc, win, labelAt(spot[0], spot[1]), box, hit => hit === host
          || hit.contains?.(host) || Boolean(stage()?.contains?.(hit)) || Boolean(grid.labels?.contains?.(hit)));
        if (!cover) {
          taken.push(labelAt(spot[0], spot[1]));
          return spot;
        }
        grid.covers.push(cover);
      }
      return null;
    }

    /* A name's width on screen, near enough (web/survey-sheet.css
       .map-grid-label: 11 to 12 px type): measuring each would lay the page
       out again on every frame of a pan. */
    function labelWidth(text) {
      return String(text || '').length * 7 + 4;
    }

    /* On a phone the Lines popover is a sheet over the map's bottom bars
       (web/survey-sheet.css): its foot is the map's own, which the
       stylesheet cannot know (the app's tab bar lies under it). */
    function placeLines(panel) {
      const box = viewport()?.getBoundingClientRect?.();
      if (!box || !panel?.style) return;
      const foot = Math.max(0, Math.round((win.innerHeight || box.bottom) - box.bottom)) + 8;
      panel.style.setProperty('--map-grid-sheet-foot', `${foot}px`);
    }

    /* The covers found are kept until something over the map opens,
       closes or changes size; then the names are placed again, though the
       map has not moved. */
    function watchCovers() {
      const host = viewport();
      if (!host || grid.coverWatch) return;
      const again = () => {
        grid.covers = null;
        if (grid.lines && !grid.lines.panel.hidden) placeLines(grid.lines.panel);
        if (grid.mode !== 'off') scheduleGridLabels();
      };
      grid.coverWatch = true;
      if (typeof win.ResizeObserver === 'function') new win.ResizeObserver(again).observe(host);
      const layout = host.closest?.('.studio-layout') || host;
      if (typeof win.MutationObserver === 'function') {
        new win.MutationObserver(changes => {
          // The map's own pan and zoom change the stage's style on every
          // frame; the names follow those already.
          const st = stage();
          if (changes.some(change => !st?.contains?.(change.target) && !grid.labels?.contains?.(change.target))) again();
        }).observe(layout, { subtree: true, attributes: true, attributeFilter: ['class', 'hidden', 'open'] });
      }
    }

    function rememberGrid() {
      try { win.localStorage.setItem('cartovox.mapGrid', JSON.stringify({ mode: grid.mode, size: grid.size })); } catch (_error) { /* private mode */ }
    }

    function setGrid(mode) {
      ensureGrid();
      if (!grid.card) return;
      grid.mode = GRID_MODES.includes(mode) ? mode : 'off';
      grid.card.hidden = grid.mode === 'off';
      if (grid.mode === 'off') grid.lines?.setOpen(false);
      el('btn-map-grid')?.setAttribute('aria-pressed', String(grid.mode !== 'off'));
      renderGrid();
      rememberGrid();
    }

    function cycleGrid() {
      const next = GRID_MODES[(GRID_MODES.indexOf(grid.mode) + 1) % GRID_MODES.length];
      setGrid(next);
    }

    function captureGrid() { return {mode: grid.mode, size: {...grid.size}}; }
    /* The grid as it is on screen now, for the vector map and the map saved
       as shown: null when it is off or cannot lie true on this sheet, so a
       saved drawing never carries a grid the author does not see. The
       saved picture has every line at the chosen spacing: it is not zoomed
       out. */
    function gridDrawing() {
      if (grid.mode === 'off' || !gridFitsView()) return null;
      const projection = currentProjection();
      if (sheet()) {
        const spacing = sheetSpacing();
        const lines = grid.mode === 'square' ? squarePaths(spacing)
          : gridLines('hex', spacing.step, planetRadiusKm(), null, sheet());
        return {...lines, marks: [], mode: grid.mode, sizeKm: spacing.step, label: sheetDistance(spacing.step)};
      }
      const size = grid.size[grid.mode];
      const lines = gridLines(grid.mode, size, planetRadiusKm(), projection);
      if (!lines) return null;
      const label = GRID_SIZES[grid.mode].find(row => row[0] === size)?.[1] || size;
      const marks = markedLines(appState().mapPresentation, t)
        .map(line => ({ d: sheetLine(line.axis, line.value, projection), ink: line.ink, name: line.name }))
        .filter(line => line.d);
      return { ...lines, marks, mode: grid.mode, size, label: grid.mode === 'hex' ? `${label} hexes` : `${label} grid` };
    }
    function transientView() { return time.on ? 'Time strip' : split.on ? 'Compare' : hd.on || hd.arming || (hd.card && !hd.card.hidden) ? 'Detail preview' : ''; }
    function showMainMap() {
      if (split.on) setSplit(false);
      if (time.on) setTimeline(false);
      if (hd.on || hd.arming || (hd.card && !hd.card.hidden)) setHd(false);
    }
    function restoreSheetSizes(size) {
      for (const key of ['sheet', 'sheetHex']) {
        if (SHEET_STEPS.includes(Number(size?.[key]))) grid.size[key] = String(size[key]);
      }
    }

    function applyGrid(value) {
      restoreSheetSizes(value?.size);
      for (const key of ['square', 'hex']) {
        if (GRID_SIZES[key].some(row => row[0] === value?.size?.[key])) grid.size[key] = value.size[key];
      }
      setGrid(value?.mode);
    }

    function restoreGrid() {
      let saved = null;
      try { saved = JSON.parse(win.localStorage.getItem('cartovox.mapGrid') || 'null'); } catch (_error) { saved = null; }
      if (!saved || typeof saved !== 'object') return;
      if (saved.size && typeof saved.size === 'object') {
        restoreSheetSizes(saved.size);
        Object.keys(GRID_SIZES).forEach(mode => {
          const value = String(saved.size[mode] ?? '');
          if (GRID_SIZES[mode].some(([option]) => option === value)) grid.size[mode] = value;
        });
      }
      if (GRID_MODES.includes(saved.mode) && saved.mode !== 'off') setGrid(saved.mode);
    }

    /* ============================================================ wiring */
    function syncCardClearance() {
      const layout = viewport()?.closest?.('.studio-layout');
      if (!layout) return;
      const top = layout.getBoundingClientRect().top;
      const below = nodes => `${Math.ceil(Math.max(0, ...nodes
        .filter(node => node && !node.hidden)
        .map(node => node.getBoundingClientRect().bottom - top))) + 8}px`;
      // The planet clears both cards at the top right; the left column (and
      // the HD card) clear only the comparison labels, which span the map.
      // A card the author has dragged elsewhere leaves its home free, and
      // the comparison labels dock at the bottom edge (map-panel-move.js):
      // there they are no card above the planet, which they pushed off the
      // bottom of the map.
      const docked = node => ['bottom', 'left', 'floating'].includes(node?.dataset?.panelDock);
      const cards = below([docked(split.labels) ? null : split.labels,
        hd.card?.classList.contains('is-panel-moved') ? null : hd.card, real.card]);
      const compare = below([split.labels]);
      if (layout.style.getPropertyValue('--map-tool-card-bottom') !== cards) {
        layout.style.setProperty('--map-tool-card-bottom', cards);
      }
      if (layout.style.getPropertyValue('--map-compare-bottom') !== compare) {
        layout.style.setProperty('--map-compare-bottom', compare);
      }
    }

    // The line above the cards changed height: they moved, so the planet
    // under them is placed again once the new layout is drawn.
    function onChromeMoved() {
      (win.requestAnimationFrame || (fn => win.setTimeout(fn, 16)))(() => syncCardClearance());
    }

    function onStageChange() {
      syncMinimap();
      if (split.on) syncSplit();
      if (hd.on) fitHdImage();
      win.AtlasMapSharpen?.instance?.sync?.();
      syncRealDetail();
      if (grid.mode !== 'off') {
        fitGrid();
        // A zoom that changes how far apart the lines stand changes which
        // are drawn; renderGrid keeps the drawing when it does not.
        renderGrid();
      }
      if (time.on) {
        const lane = time.lanes[time.lane];
        if (lane?.kind === 'frames') fitToPlate(time.frame); else fitOnScreen(time.overlay);
      }
      // The stage's style changes on every frame of a pan or zoom. Measuring
      // the cards here forced the page's layout in the middle of the frame,
      // once per change; at the frame it is measured once, with the layout
      // the frame computes anyway.
      queueCardClearance();
    }

    /* A turned sheet, or one drawn in another projection, puts every
       meridian somewhere else. */
    function onMapTurned() {
      win.AtlasMapSharpen?.instance?.sync?.();
      if (grid.mode !== 'off') renderGrid();
      if (split.on && split.img) { split.img.hidden = true; clearSplitTiles(); }
      if ((hd.on || hd.arming) && !hdUsesFlatMap()) hdProjectionPrompt();
    }

    function onImageLoad() {
      const gridButton = el('btn-map-grid');
      if (gridButton?.dataset) gridButton.dataset.tip = sheet()
        ? t('Switch between squares and hexes on this sheet.')
        : t('Square graticule, hex grid in kilometres, or none');
      if (split.on) {
        fillSplitPicker();
        setSplitView(split.view);
        fitToPlate(split.img);
      }
      if (grid.mode !== 'off') renderGrid();
      if (hd.worldId && hd.worldId !== worldId()) setHd(false);
      if (hd.waitingForFlatMap && !hdUsesFlatMap()) stepTowardFlatMap();
      if (hd.waitingForFlatMap && hdUsesFlatMap()) {
        // Real detail asked for on a curved map: build the window the
        // author was looking at, now that the flat map is drawn.
        const pending = hd.pendingBounds;
        hd.pendingBounds = null;
        if (pending) {
          hd.waitingForFlatMap = false;
          // Back to the ground that was on screen, then refine what the
          // stretched map shows of it (its shape on screen is not the
          // curved map's), in place.
          coverBounds(pending.seen);
          const shown = realDetailBounds();
          buildHd(shown && fitsRealDetail(shown) ? shown : pending, { keepView: true });
        } else armHd();
      }
      if (time.loadedFor && time.loadedFor !== worldId()) { time.loadedFor = null; if (time.on) setTimeline(true); }
      onStageChange();
    }

    function init() {
      if (active) return;
      const host = viewport();
      const st = stage();
      if (!host || !st) return;
      active = true;
      // The resolution line's place is map-dock.js's: the map's top right.
      el('btn-toggle-planet')?.addEventListener('click', () => {
        if (mini.on) setMinimap(false);
      }, true);
      hudButton('btn-map-minimap', 'Minimap', 'The whole world with your view on it')
        ?.addEventListener('click', () => setMinimap(!mini.on));
      hudButton('btn-map-split', 'Split view', 'A second map view, divided where you drag')
        ?.addEventListener('click', () => setSplit(!split.on));
      hudButton('btn-map-timeline', 'Time strip', 'Scrub Chronicle eras and Deep Time frames')
        ?.addEventListener('click', () => setTimeline(!time.on));
      // A disc's map opened, closed or turned over: its layers were cleared.
      time.follow = () => {
        if (!time.on) return;
        if (time.loadedFor !== worldId()) setTimeline(true);
        else if (time.lanes.length) renderStep();
      };
      doc.addEventListener?.('cartovox:own-map', time.follow);
      hudButton('btn-map-hd', 'Detail preview', 'Finer ground re-simulated for a rectangle you draw, up to 8×, while you look; nothing is kept')
        ?.addEventListener('click', toggleHd);
      hudButton('btn-map-grid', 'Grid', 'Square graticule, hex grid in kilometres, or none')
        ?.addEventListener('click', cycleGrid);
      // Rivers are part of the world's look (presentation.json), so the
      // switch is the map catalogue's: it saves the choice and redraws.
      // The button only stands with the other aids; map-catalog.js listens.
      const rivers = hudButton('btn-map-rivers', 'Rivers',
        'Show or hide the rivers on every map of this world. Lakes and the sea stay; the rivers stay in the world.');
      rivers?.setAttribute('aria-pressed', 'true');
      doc.addEventListener('keydown', onHdKey, true);
      doc.addEventListener('cartovox:map-turned', onMapTurned);
      doc.addEventListener('cartovox:projection-changed', onMapTurned);
      win.addEventListener?.('atlas:map-chrome-moved', onChromeMoved);
      win.addEventListener?.('atlas:interface-language-changed', onTimelineLanguage);
      if (typeof win.MutationObserver === 'function') {
        observer = new win.MutationObserver(onStageChange);
        observer.observe(st, { attributes: true, attributeFilter: ['style'] });
        if (doc.documentElement) observer.observe(doc.documentElement, { attributes: true, attributeFilter: ['data-unit-system'] });
      }
      if (typeof win.ResizeObserver === 'function') {
        resizer = new win.ResizeObserver(onStageChange);
        // The stage and the picture change size without the viewport doing so.
        [host, st, image()].forEach(node => { if (node) resizer.observe(node); });
      }
      image()?.addEventListener('load', onImageLoad);
      let remembered = 'off';
      try { remembered = win.localStorage.getItem('cartovox.mapMinimap') || 'off'; } catch (_error) { remembered = 'off'; }
      if (remembered === 'on') setMinimap(true);
      restoreGrid();
    }

    function dispose() {
      if (!active) return;
      active = false;
      observer?.disconnect();
      resizer?.disconnect();
      image()?.removeEventListener('load', onImageLoad);
      doc.removeEventListener('keydown', onHdKey, true);
      doc.removeEventListener('cartovox:map-turned', onMapTurned);
      doc.removeEventListener('cartovox:projection-changed', onMapTurned);
      win.removeEventListener?.('atlas:map-chrome-moved', onChromeMoved);
      win.removeEventListener?.('atlas:interface-language-changed', onTimelineLanguage);
      if (time.follow) doc.removeEventListener('cartovox:own-map', time.follow);
      setPlaying(false);
      setHd(false);
      clearSplitTiles();
    }

    /* What Sharpen as I zoom (web/map-sharpen.js, loaded with the world
       workspace) reads of the map: where the plate lies, how large a cell
       is on screen, and whether the HD region holds the view. */
    function sharpenHost() {
      return Object.freeze({
        appState, worldId, stage, image, currentPlate, plateRectOnScreen, visibleBounds, cellPixels, simulationSize,
        viewportRect: () => viewport()?.getBoundingClientRect() || null,
        flatMap: hdUsesFlatMap,
        fits: hdFits,
        hdBusy: () => Boolean(hd.on || hd.arming),
        syncRealDetail,
      });
    }

    return Object.freeze({
      init, dispose, setMinimap, setSplit, showSplit, setTimeline, setHd, buildHd, setGrid, cycleGrid, gridPatternMarkup,
      syncRealDetail, showRealDetail, sharpenHost,
      syncMinimap, plateBox, lonLatToPlate, plateFractionToLonLat, visibleBounds,
      captureGrid, applyGrid, gridDrawing,
      transientView, showMainMap,
    });
  }

  const api = { create: createApi, plateBox, lonLatToPlate, plateFractionToLonLat, gridPatternMarkup,
    projectedGraticule, projectedOutline, gridLines, fittedSpacing, majorSpacing, labelSpacing, markedLines,
    sheetLine, plainMajor, degreesText, sheetChoices, sheetPlan, sheetDistance, visibleSpan, lineEntry, coverOver, createLinesPanel, GRID_SPACINGS,
    GRATICULE_INKS };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = createApi(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return Object.freeze(api);
}));
