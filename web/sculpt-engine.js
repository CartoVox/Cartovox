/* CartoVox — the terrain sculpt engine, in the browser.

   The Sculptor used to show outlines while you worked and ask the server
   what the terrain would look like: a round trip that reloaded the saved
   world from disk and re-applied every pending edit over the whole planet,
   after a quarter-second pause, every time anything changed. Painting a
   stroke meant watching circles appear and waiting to find out what they
   had done. A tester put it plainly: "if there's no visual representation
   of what's being sculpted then that's kinda not worth anything."

   This module is the same arithmetic as `world/override.py`
   (`apply_elevation_nudges`), `world/range_brush.py` and
   `world/sculpt_stroke.py`, written so the browser can run it under the
   pointer. Parity is not a hope: `tests/test_sculpt_engine_parity.py`
   applies every mode in both languages to the same grid and compares the
   fields. What differs is the loop, not the maths — the server sweeps the
   whole planet in NumPy, and this visits only the rows and columns a
   footprint can reach, which is why a dab costs a millisecond here.

   Nothing here touches the DOM. `web/sculpt-live.js` owns the field, the
   canvas and the pointer; this is pure functions over Float64Arrays. */
(function attachAtlasSculptEngine(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSculptEngine = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function sculptEngine() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const DEG = Math.PI / 180;
  const TWO_PI = 2 * Math.PI;

  /* ---------------------------------------------------------------------
     The grid: cell centres exactly as world/sphere.py places them, and
     the planet's surface gravity (null when not known: Earth's), which
     an impact crater's shape reads. */
  function createGrid(width, height, radiusKm, gravityMs2 = null, sheet = null) {
    const w = Math.max(2, Math.trunc(width));
    const h = Math.max(2, Math.trunc(height));
    const radius = sheet ? sheet.height_km / Math.PI : Number(radiusKm);
    const latDeg = new Float64Array(h);
    const lonDeg = new Float64Array(w);
    const lat = new Float64Array(h);
    const lon = new Float64Array(w);
    const sinLat = new Float64Array(h);
    const cosLat = new Float64Array(h);
    const sinLon = new Float64Array(w);
    const cosLon = new Float64Array(w);
    const dlonKm = new Float64Array(h);
    const cellAreaKm2 = new Float64Array(h);
    const dlatKm = sheet ? sheet.height_km / h : Math.PI * radius / h;
    const outside = sheet?.outside?.length ? new Uint8Array(w * h) : null;
    for (const [start, length] of sheet?.outside || []) outside.fill(1, start, start + length);
    const gravity = gravityMs2 === null || gravityMs2 === undefined ? NaN : Number(gravityMs2);
    for (let r = 0; r < h; r += 1) {
      latDeg[r] = 90.0 - (r + 0.5) * (180.0 / h);
      lat[r] = latDeg[r] * DEG;
      sinLat[r] = Math.sin(lat[r]);
      cosLat[r] = Math.cos(lat[r]);
      dlonKm[r] = sheet ? sheet.width_km / w : Math.max(2.0 * Math.PI * radius / w * cosLat[r], 1e-6);
      cellAreaKm2[r] = dlatKm * dlonKm[r];
    }
    for (let c = 0; c < w; c += 1) {
      lonDeg[c] = -180.0 + (c + 0.5) * (360.0 / w);
      lon[c] = lonDeg[c] * DEG;
      sinLon[c] = Math.sin(lon[c]);
      cosLon[c] = Math.cos(lon[c]);
    }
    // world/planar_grid.py points(): use one continuous plane for texture.
    const noiseScale = sheet ? Math.sqrt(sheet.width_km * sheet.height_km / (4 * Math.PI)) : 0;
    return Object.freeze({
      w, h, sheet, outside, noiseScale, size: w * h, radiusKm: radius, latDeg, lonDeg, lat, lon,
      sinLat, cosLat, sinLon, cosLon, dlatKm, dlonKm, cellAreaKm2,
      gravityMs2: Number.isFinite(gravity) ? gravity : null,
    });
  }

  function unit(latDegrees, lonDegrees) {
    const a = latDegrees * DEG;
    const b = lonDegrees * DEG;
    return [Math.cos(a) * Math.cos(b), Math.cos(a) * Math.sin(b), Math.sin(a)];
  }

  function dot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }

  function clip(value, low, high) {
    return value < low ? low : value > high ? high : value;
  }

  /* Rows whose centre lies within `reach` radians of latitude band
     [south, north], padded by a row either side. */
  function rowSpan(grid, north, south) {
    const cell = Math.PI / grid.h;
    let first = Math.floor((Math.PI / 2 - north) / cell - 0.5) - 1;
    let last = Math.ceil((Math.PI / 2 - south) / cell - 0.5) + 1;
    if (north >= Math.PI / 2 - cell) first = 0;
    if (south <= -Math.PI / 2 + cell) last = grid.h - 1;
    return [Math.max(0, first), Math.min(grid.h - 1, last)];
  }

  /* Column interval of a spherical cap (centre lat/lon in radians, angular
     radius rho) on row r: null when the row misses it, 'all' when it wraps. */
  function capColumns(grid, row, centreLat, centreLon, rho) {
    const phi = grid.lat[row];
    if (Math.abs(phi - centreLat) > rho) return null;
    const denominator = Math.cos(phi) * Math.cos(centreLat);
    if (denominator <= 1e-12) return 'all';
    const c = (Math.cos(rho) - Math.sin(phi) * Math.sin(centreLat)) / denominator;
    if (c <= -1) return 'all';
    const half = Math.acos(Math.min(1, c)) + Math.PI / grid.w * 1.01;
    if (half >= Math.PI) return 'all';
    return [centreLon - half, centreLon + half];
  }

  /* Call fn(index, row, column) once for each cell whose longitude lies in
     any of the intervals (radians, possibly past ±pi) of a row. */
  function visitRow(grid, row, intervals, fn) {
    const w = grid.w;
    if (intervals === 'all') {
      const base = row * w;
      for (let c = 0; c < w; c += 1) fn(base + c, row, c);
      return;
    }
    const seen = intervals.length > 1 ? new Uint8Array(w) : null;
    const step = TWO_PI / w;
    for (const [west, east] of intervals) {
      // Column c's centre is -pi + (c + 0.5) * step.
      const first = Math.floor((west + Math.PI) / step - 0.5);
      const last = Math.ceil((east + Math.PI) / step - 0.5);
      if (last - first + 1 >= w) {
        const base = row * w;
        for (let c = 0; c < w; c += 1) {
          if (seen) { if (seen[c]) continue; seen[c] = 1; }
          fn(base + c, row, c);
        }
        continue;
      }
      for (let k = first; k <= last; k += 1) {
        const c = ((k % w) + w) % w;
        if (seen) { if (seen[c]) continue; seen[c] = 1; }
        fn(row * w + c, row, c);
      }
    }
  }

  /** Visit every cell within angular radius `rho` of any of `centres`
      ([lat, lon] radians). Superset-exact: it never misses a cell. */
  function visitCaps(grid, centres, rho, fn) {
    if (!centres.length) return null;
    let north = -Infinity;
    let south = Infinity;
    for (const [la] of centres) {
      north = Math.max(north, la + rho);
      south = Math.min(south, la - rho);
    }
    north = Math.min(Math.PI / 2, north);
    south = Math.max(-Math.PI / 2, south);
    const [r0, r1] = rowSpan(grid, north, south);
    for (let r = r0; r <= r1; r += 1) {
      let all = false;
      const intervals = [];
      for (const [la, lo] of centres) {
        const span = capColumns(grid, r, la, lo, rho);
        if (span === null) continue;
        if (span === 'all') { all = true; break; }
        intervals.push(span);
      }
      if (all) visitRow(grid, r, 'all', fn);
      else if (intervals.length) visitRow(grid, r, mergeIntervals(intervals), fn);
    }
    return [r0, r1];
  }

  function mergeIntervals(intervals) {
    if (intervals.length < 2) return intervals;
    const sorted = intervals.slice().sort((a, b) => a[0] - b[0]);
    const out = [sorted[0].slice()];
    for (let i = 1; i < sorted.length; i += 1) {
      const last = out[out.length - 1];
      if (sorted[i][0] <= last[1]) last[1] = Math.max(last[1], sorted[i][1]);
      else out.push(sorted[i].slice());
    }
    return out;
  }

  /* ---------------------------------------------------------------------
     Smoothing — Grid.smooth and Grid.smooth_km, element for element. */
  function rollX(grid, src, n, out) {
    const { w, h } = grid;
    if (grid.sheet && !grid.sheet.wraps) {
      for (let i = 0; i < grid.size; i += 1) out[i] = src[i - i % w + clip(i % w - n, 0, w - 1)];
      return out;
    }
    const shift = ((n % w) + w) % w;
    for (let r = 0; r < h; r += 1) {
      const base = r * w;
      for (let c = 0; c < w; c += 1) {
        out[base + c] = src[base + ((c - shift + w) % w)];
      }
    }
    return out;
  }

  function rollY(grid, src, n, out) {
    const { w, h } = grid;
    const half = Math.trunc(w / 2);
    const shift = ((n % h) + h) % h;
    for (let r = 0; r < h; r += 1) {
      const from = grid.sheet && !grid.sheet.wraps_y ? clip(r - n, 0, h - 1) : ((r - shift) % h + h) % h;
      out.set(src.subarray(from * w, from * w + w), r * w);
    }
    if (grid.sheet) return out;
    if (n > 0) {
      for (let r = 0; r < n; r += 1) {
        const from = n - 1 - r;
        for (let c = 0; c < w; c += 1) {
          out[r * w + c] = src[from * w + ((c - half) % w + w) % w];
        }
      }
    } else if (n < 0) {
      const count = -n;
      for (let k = 0; k < count; k += 1) {
        const r = h - count + k;
        const from = h - 1 - k;
        for (let c = 0; c < w; c += 1) {
          out[r * w + c] = src[from * w + ((c - half) % w + w) % w];
        }
      }
    }
    return out;
  }

  function smoothPasses(grid, field, passes, weight) {
    const size = grid.size;
    let out = Float64Array.from(field);
    if (passes <= 0) return out;
    const north = new Float64Array(size);
    const south = new Float64Array(size);
    const card = new Float64Array(size);
    const diag = new Float64Array(size);
    const tmp = new Float64Array(size);
    const keep = 1.0 - weight;
    for (let pass = 0; pass < passes; pass += 1) {
      rollY(grid, out, 1, north);
      rollY(grid, out, -1, south);
      rollX(grid, out, -1, tmp);
      for (let i = 0; i < size; i += 1) card[i] = north[i] + tmp[i];
      for (let i = 0; i < size; i += 1) card[i] = card[i] + south[i];
      rollX(grid, out, 1, tmp);
      for (let i = 0; i < size; i += 1) card[i] = (card[i] + tmp[i]) * 0.175;
      rollX(grid, north, -1, diag);
      rollX(grid, south, -1, tmp);
      for (let i = 0; i < size; i += 1) diag[i] = diag[i] + tmp[i];
      rollX(grid, south, 1, tmp);
      for (let i = 0; i < size; i += 1) diag[i] = diag[i] + tmp[i];
      rollX(grid, north, 1, tmp);
      for (let i = 0; i < size; i += 1) diag[i] = (diag[i] + tmp[i]) * 0.075;
      for (let i = 0; i < size; i += 1) {
        out[i] = out[i] * keep + (card[i] + diag[i]) * weight;
      }
    }
    return out;
  }

  function smoothKm(grid, field, lengthKm) {
    const cellKm = Math.PI * grid.radiusKm / grid.h;
    let o = Math.max(1, Math.round(lengthKm / cellKm));
    let out = field;
    const size = grid.size;
    const a = new Float64Array(size);
    const b = new Float64Array(size);
    const c = new Float64Array(size);
    const d = new Float64Array(size);
    while (o >= 1) {
      rollX(grid, out, o, a);
      rollX(grid, out, -o, b);
      rollY(grid, out, o, c);
      rollY(grid, out, -o, d);
      const next = new Float64Array(size);
      for (let i = 0; i < size; i += 1) {
        next[i] = ((((out[i] + a[i]) + b[i]) + c[i]) + d[i]) / 5.0;
      }
      out = next;
      o = Math.floor(o / 2);
    }
    return out === field ? Float64Array.from(field) : out;
  }

  /* ---------------------------------------------------------------------
     Portable noise — world/sculpt_stroke.py PortableNoise, exactly. */
  const GRAD3 = [
    [1, 1, 0], [-1, 1, 0], [1, -1, 0], [-1, -1, 0],
    [1, 0, 1], [-1, 0, 1], [1, 0, -1], [-1, 0, -1],
    [0, 1, 1], [0, -1, 1], [0, 1, -1], [0, -1, -1],
  ];

  function permutation(seed) {
    let state = (Number(seed) >>> 0);
    const table = Array.from({ length: 256 }, (_, i) => i);
    for (let index = 255; index > 0; index -= 1) {
      state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
      const other = state % (index + 1);
      const swap = table[index];
      table[index] = table[other];
      table[other] = swap;
    }
    const out = new Int32Array(512);
    for (let i = 0; i < 512; i += 1) out[i] = table[i & 255];
    return out;
  }

  function fade(t) { return t * t * t * (t * (t * 6 - 15) + 10); }

  const noiseCache = new Map();
  function makeNoise(seed) {
    const key = Number(seed) >>> 0;
    if (noiseCache.has(key)) return noiseCache.get(key);
    const p = permutation(key);
    function grad(xi, yi, zi, dx, dy, dz, xf, yf, zf) {
      const hash = p[(p[(p[(xi + dx) & 255] + ((yi + dy) & 255)) & 511]
        + ((zi + dz) & 255)) & 511] % 12;
      const g = GRAD3[hash];
      return g[0] * (dx ? xf - 1 : xf) + g[1] * (dy ? yf - 1 : yf)
        + g[2] * (dz ? zf - 1 : zf);
    }
    function sample(x, y, z) {
      const xi = Math.floor(x);
      const yi = Math.floor(y);
      const zi = Math.floor(z);
      const xf = x - xi;
      const yf = y - yi;
      const zf = z - zi;
      const u = fade(xf);
      const v = fade(yf);
      const w = fade(zf);
      const n000 = grad(xi, yi, zi, 0, 0, 0, xf, yf, zf);
      const n100 = grad(xi, yi, zi, 1, 0, 0, xf, yf, zf);
      const n010 = grad(xi, yi, zi, 0, 1, 0, xf, yf, zf);
      const n110 = grad(xi, yi, zi, 1, 1, 0, xf, yf, zf);
      const n001 = grad(xi, yi, zi, 0, 0, 1, xf, yf, zf);
      const n101 = grad(xi, yi, zi, 1, 0, 1, xf, yf, zf);
      const n011 = grad(xi, yi, zi, 0, 1, 1, xf, yf, zf);
      const n111 = grad(xi, yi, zi, 1, 1, 1, xf, yf, zf);
      const x00 = n000 + u * (n100 - n000);
      const x10 = n010 + u * (n110 - n010);
      const x01 = n001 + u * (n101 - n001);
      const x11 = n011 + u * (n111 - n011);
      const y0 = x00 + v * (x10 - x00);
      const y1 = x01 + v * (x11 - x01);
      return (y0 + w * (y1 - y0)) * 1.4;
    }
    function fbm(x, y, z, octaves, freq, lacunarity = 2.0, gain = 0.5, offset = 0) {
      let total = 0;
      let amp = 1.0;
      let f = freq;
      let norm = 0.0;
      for (let octave = 0; octave < octaves; octave += 1) {
        const shift = offset + octave * 17.31;
        total = total + amp * sample(x * f + shift, y * f + shift, z * f + shift);
        norm += amp;
        amp *= gain;
        f *= lacunarity;
      }
      return total / Math.max(norm, 1e-9);
    }
    function ridged(x, y, z, octaves, freq, lacunarity = 2.0, gain = 0.5, offset = 0) {
      let total = 0;
      let amp = 1.0;
      let f = freq;
      let norm = 0.0;
      for (let octave = 0; octave < octaves; octave += 1) {
        const shift = offset + octave * 23.77;
        const n = 1.0 - Math.abs(sample(x * f + shift, y * f + shift, z * f + shift));
        total = total + amp * (n * n);
        norm += amp;
        amp *= gain;
        f *= lacunarity;
      }
      return total / Math.max(norm, 1e-9);
    }
    const noise = Object.freeze({ sample, fbm, ridged });
    if (noiseCache.size > 64) noiseCache.clear();
    noiseCache.set(key, noise);
    return noise;
  }

  /* ---------------------------------------------------------------------
     Brush falloff for painted strokes (world/sculpt_stroke.falloff). */
  function falloff(t, hardness) {
    const inner = Math.min(0.95, Math.max(0, Number(hardness) || 0) * 0.95);
    if (t >= 1) return 0;
    if (t <= inner) return 1;
    const u = clip((t - inner) / (1 - inner), 0, 1);
    return 0.5 * (1 + Math.cos(Math.PI * u));
  }

  /* numpy.percentile (method "linear") and numpy.median. */
  function percentile(values, q) {
    const sorted = Float64Array.from(values).sort();
    const n = sorted.length;
    if (!n) return NaN;
    const quantile = q / 100;
    const virtual = n * quantile + (1 + quantile * (1 - 1 - 1)) - 1;
    let previous = Math.floor(virtual);
    const gamma = virtual - previous;
    let next = previous + 1;
    previous = clip(previous, 0, n - 1);
    next = clip(next, 0, n - 1);
    const a = sorted[previous];
    const b = sorted[next];
    const diff = b - a;
    return gamma >= 0.5 ? b - diff * (1 - gamma) : a + diff * gamma;
  }

  function median(values) {
    const sorted = Float64Array.from(values).sort();
    const n = sorted.length;
    if (!n) return NaN;
    if (n % 2) return sorted[(n - 1) / 2];
    return (sorted[n / 2 - 1] + sorted[n / 2]) / 2;
  }

  /* ---------------------------------------------------------------------
     Seeds shared with the Python side. */
  function brushDetailSeed(lat, lon, supplied) {
    if (supplied !== undefined && supplied !== null && Number.isFinite(Number(supplied))) {
      return Math.trunc(Number(supplied)) & 0x7fffffff;
    }
    const a = Math.round((lat + 90) * 1000);
    const b = Math.round((lon + 180) * 1000);
    return Math.trunc((a * 1000003 + b * 97) % 2147483648);
  }

  function pathSeed(nodes, supplied) {
    if (supplied !== undefined && supplied !== null && Number.isFinite(Number(supplied))) {
      return Math.trunc(Number(supplied)) & 0x7fffffff;
    }
    const first = nodes[0] || { lat: 0, lon: 0 };
    const a = Math.round((Number(first.lat) + 90) * 1000);
    const b = Math.round((Number(first.lon) + 180) * 1000);
    return Math.trunc((a * 1000003 + b * 97 + nodes.length * 131) % 2147483648);
  }

  /* ---------------------------------------------------------------------
     Painted strokes (world/sculpt_stroke.py). */
  /* Paintable biomes, in the same order and colours as world/biomes.py.
     Water and built ground are not here: a stroke never paints them. */
  const PAINT_BIOMES = Object.freeze([
    ['ice_cap', 5, 246, 249, 252],
    ['polar_desert', 6, 206, 214, 222],
    ['tundra', 7, 150, 158, 136],
    ['alpine', 8, 176, 172, 170],
    ['taiga', 9, 44, 86, 68],
    ['cold_steppe', 10, 158, 156, 112],
    ['cold_desert', 11, 188, 172, 146],
    ['temperate_forest', 12, 78, 124, 60],
    ['temperate_rain', 13, 36, 100, 72],
    ['temperate_grass', 14, 154, 172, 88],
    ['mediterranean', 15, 132, 146, 74],
    ['hot_desert', 16, 232, 202, 132],
    ['semi_arid', 17, 197, 179, 106],
    ['savanna', 18, 176, 172, 76],
    ['monsoon_forest', 19, 96, 146, 62],
    ['tropical_rain', 20, 30, 104, 52],
    ['marsh', 21, 96, 132, 112],
    ['mangrove', 22, 74, 139, 113],
    ['swamp', 23, 74, 108, 82],
    ['bog', 24, 116, 100, 104],
    ['salt_marsh', 25, 122, 152, 140],
    ['sand_dunes', 26, 217, 175, 108],
    ['tall_grass_prairie', 27, 137, 179, 84],
    ['short_grass_prairie', 28, 172, 173, 109],
    ['flooded_grassland', 29, 112, 160, 128],
    ['montane_grassland', 30, 144, 166, 118],
  ]);
  const BIOME_BY_KEY = new Map(PAINT_BIOMES.map(row => [row[0], row[1]]));
  const BIOME_RGB = new Uint8Array(256 * 3);
  PAINT_BIOMES.forEach(row => {
    BIOME_RGB[row[1] * 3] = row[2];
    BIOME_RGB[row[1] * 3 + 1] = row[3];
    BIOME_RGB[row[1] * 3 + 2] = row[4];
  });
  function biomeKey(value) {
    const key = String(value || '');
    return BIOME_BY_KEY.has(key) ? key : null;
  }
  function biomeId(value) {
    const key = biomeKey(value);
    return key ? BIOME_BY_KEY.get(key) : null;
  }

  const STROKE_TOOLS = Object.freeze([
    'raise', 'lower', 'smooth', 'flatten', 'noise', 'mountains', 'coast',
    'land', 'sea', 'terrace', 'cliff', 'forest', 'clearing', 'biome', 'canyon', 'mesa', 'weather',
    'crater', 'erode', 'shore', 'stamp', 'landform', 'island_outline',
    'coast_lasso', 'deterrace', 'reterrace',
  ]);
  /* Erode routes the whole planet's water (world/sculpt_stroke.eroded_ground),
     which the browser does not run under the pointer: the server measures
     the stroke once it is down (world/sculpt_preview.measure_stroke) and the
     record carries that change, cell for cell, as `measured`. Until then it
     moves nothing here. */
  const MEASURED_TOOLS = Object.freeze(['erode']);
  /* Forest and clearing paint the biomes (world/sculpt_stroke.py,
     woodland_from_strokes), never the ground: the live terrain is untouched
     and the trees show in Quick look and after Apply. */
  const WOODLAND_TOOLS = Object.freeze(['forest', 'clearing']);
  /* Paint land only raises and Paint sea only sinks, unless the stroke
     overwrites (world/sculpt_stroke.OVERWRITE_TOOLS). */
  const OVERWRITE_TOOLS = Object.freeze(['land', 'sea']);
  /* What a full-strength forest and clearing do to `forest_cover`
     (world/sculpt_stroke.py FOREST_GAIN, CLEARING_FLOOR). */
  const FOREST_GAIN = 2.0;
  const CLEARING_FLOOR = 0.35;
  const KEEP_COAST_MARGIN_M = 1.0;
  const SMOOTH_LENGTH_SHARE = 0.35;
  const CLIFF_FACE_SHARE = 0.05;
  const MIN_PRESSURE_SIZE = 0.2;
  const MIN_PRESSURE = 0.05;
  const MAX_STROKE_NODES = 1500;

  function numberIn(value, fallback, low, high) {
    const number = Number(value === undefined || value === null ? fallback : value);
    return Number.isFinite(number) ? clip(number, low, high) : fallback;
  }

  function strokeParams(op) {
    const lasso = op.tool === 'coast_lasso';
    const polygonFalloff = lasso ? 'inward-v1' : op.polygon_falloff || 'hard';
    if (!['hard', 'inward-v1'].includes(polygonFalloff)) {
      throw new Error('Polygon falloff must be hard or inward-v1');
    }
    const nodes = (op.path || []).slice(0, MAX_STROKE_NODES).map(node => {
      const raw = node.p === undefined || node.p === null ? 1 : Number(node.p);
      return [Number(node.lat), Number(node.lon),
        clip(Number.isFinite(raw) ? raw : 1, MIN_PRESSURE, 1)];
    }).filter(node => Number.isFinite(node[0]) && Number.isFinite(node[1]));
    const params = {
      tool: STROKE_TOOLS.includes(op.tool) ? op.tool : 'raise',
      biome: op.tool === 'biome' ? biomeKey(op.biome) : null,
      nodes,
      radiusKm: numberIn(op.radius_km, 100, 5, 1500),
      hardness: numberIn(op.hardness, 0.35, 0, 1),
      strength: numberIn(op.strength, 1, 0, 1),
      deltaM: numberIn(op.delta_m, 400, -12000, 12000),
      targetM: numberIn(op.target_m, 0, -12000, 12000),
      heightMode: ['raise', 'lower', 'flatten'].includes(op.tool)
        && ['set', 'raise-to', 'lower-to'].includes(op.height_mode) ? op.height_mode : null,
      stepM: numberIn(op.step_m, 250, 10, 5000),
      softness: numberIn(op.softness, 0.2, 0, 1),
      scaleKm: numberIn(op.scale_km, 0, 0, 5000),
      affect: op.tool === 'deterrace' ? 'land'
        : ['all', 'land', 'sea'].includes(op.affect) ? op.affect : 'all',
      keepCoast: op.tool !== 'deterrace' && Boolean(op.keep_coast),
      // Overwrite: Paint land and Paint sea set the ground to their target
      // both ways (world/sculpt_stroke.OVERWRITE_TOOLS).
      overwrite: op.overwrite === true && OVERWRITE_TOOLS.includes(op.tool),
      pressure: ['none', 'strength', 'size', 'both'].includes(op.pressure)
        ? op.pressure : 'none',
      side: op.side === 'right' ? 'right' : 'left',
      polygonFalloff,
      // A filled polygon's corners (world/sculpt_stroke.py: fill "polygon").
      polygon: op.fill === 'polygon' && op.tool !== 'cliff'
        ? nodes.map(node => ({ lat: node[0], lon: node[1] })) : null,
      whole: op.fill === 'whole' && ['deterrace', 'reterrace'].includes(op.tool),
      area: op.terrace_area,
      seed: pathSeed((op.path || []).map(node => ({ lat: node.lat, lon: node.lon })),
        op.detail_seed),
      // A crater's own settings (world/craters.py).
      craterKind: CRATER_KINDS.includes(op.crater_kind) ? op.crater_kind : 'impact',
      depthShare: numberIn(op.depth_share, CRATER.depthShare, CRATER.minShare, CRATER.maxShare),
      keepLake: Boolean(op.keep_lake),
      // A stamp's shape, blend, turn and level (world/sculpt_stamp.py).
      ...(op.tool === 'stamp' ? stampSettings(op) : {}),
      // A measured landform or a real island outline (world/landform_stamps.py).
      ...(op.tool === 'landform' || op.tool === 'island_outline' ? measuredSettings(op) : {}),
    };
    if (op.tool === 'landform' || op.tool === 'island_outline') {
      // The 1,500 km brush clamp has already run. These two keep the
      // footprint's own reach, which is how a cordillera stays true size.
      params.radiusKm = params.reachKm;
      params.affect = 'all';
      params.keepCoast = false;
      params.hardness = 1;
    }
    if (lasso) {
      Object.assign(params, {
        roughnessKm: numberIn(op.roughness_km, 250, 0, 1500),
        baysKm: numberIn(op.bays_km, 500, 0, 1500),
        islandsKm: numberIn(op.islands_km, 250, 0, 1500),
        shelfDepthM: numberIn(op.shelf_depth_m, 120, 0, 1000),
        affect: 'all', keepCoast: false, hardness: 0.35,
      });
      params.radiusKm = Math.max(0.01,
        Math.max(params.roughnessKm, params.baysKm, params.islandsKm) / 4);
    }
    return params;
  }

  function cliffFaceKm(grid, radiusKm) {
    return Math.max(Math.PI * grid.radiusKm / grid.h, radiusKm * CLIFF_FACE_SHARE);
  }

  /** 0 on the low side, 1 on the raised side, a smoothstep across the line. */
  function cliffFace(signedKm, faceKm) {
    const t = clip(signedKm / faceKm + 0.5, 0, 1);
    return t * t * (3 - 2 * t);
  }

  /** A cliff's working arrays: the plain capsule weight (max over segments)
      and the signed distance to the nearest segment, positive on the side
      that rises. Null for every other tool. The live layer keeps them for
      the length of a stroke so segments can be added one at a time. */
  function strokeSide(grid, params) {
    if (params.tool !== 'cliff') return null;
    return { plain: new Float64Array(grid.size),
      signed: new Float64Array(grid.size).fill(Infinity) };
  }

  function slerpPoints(a, b, stepAngle) {
    const angle = Math.acos(clip(dot(a, b), -1, 1));
    if (angle < 1e-12) return { points: [a], pad: 0 };
    const count = Math.max(1, Math.ceil(angle / Math.max(stepAngle, 1e-9)));
    const sine = Math.sin(angle);
    const points = [];
    for (let i = 0; i <= count; i += 1) {
      const s = i / count;
      const wa = Math.sin((1 - s) * angle) / sine;
      const wb = Math.sin(s * angle) / sine;
      points.push([wa * a[0] + wb * b[0], wa * a[1] + wb * b[1], wa * a[2] + wb * b[2]]);
    }
    return { points, pad: angle / count * 0.5 };
  }

  function toLatLon(v) {
    return [Math.asin(clip(v[2], -1, 1)), Math.atan2(v[1], v[0])];
  }

  /** Stroke weights: a Map-like pair of typed arrays over the cells it can
      touch. `segmentRange` limits evaluation to segments [from, to) so a
      live stroke can add one segment at a time. */
  // Frame degrees locate a point on a sheet. All brush distances and
  // bearings are in the chart's km, even on a doughnut's inner rows.
  const near = (d, period, wraps) => wraps ? d - period * Math.floor(d / period + 0.5) : d;

  function sheetOffset(grid, row, col, lat, lon) {
    const s = grid.sheet;
    return [near((grid.lonDeg[col] - lon) * s.width_km / 360, s.width_km, s.wraps),
      near((grid.latDeg[row] - lat) * s.height_km / 180, s.height_km, s.wraps_y)];
  }

  // Unwrap about the segment midpoint. Visiting just its expanded box
  // keeps painting proportional to the brush size (world/sculpt_sheet.py).
  function visitSheet(grid, a, b, reach, visit) {
    const { width_km: w, height_km: h, wraps, wraps_y: wrapY } = grid.sheet;
    const dx = near((b[1] - a[1]) * w / 360, w, wraps);
    const dy = near((b[0] - a[0]) * h / 180, h, wrapY);
    const x = (a[1] + 180) / 360 * w - w / 2 + dx / 2;
    const y = a[0] / 90 * (h / 2) + dy / 2;
    const cols = [];
    for (let c = 0; c < grid.w; c += 1) {
      const east = near((c + 0.5) * grid.dlatKm - w / 2 - x, w, wraps);
      if (Math.abs(east) <= reach + Math.abs(dx) / 2) cols.push([c, east + dx / 2]);
    }
    if (!cols.length) return;
    for (let r = 0; r < grid.h; r += 1) {
      const north = near(h / 2 - (r + 0.5) * grid.dlatKm - y, h, wrapY);
      if (Math.abs(north) > reach + Math.abs(dy) / 2) continue;
      for (const [c, u] of cols) {
        const index = r * grid.w + c;
        if (!grid.outside?.[index]) visit(index, r, c, u, north + dy / 2, dx, dy);
      }
    }
  }

  function sheetStroke(grid, params, weights, segmentFrom, side) {
    const { nodes, radiusKm, pressure, hardness } = params;
    const flip = params.side === 'right' ? -1 : 1;
    const face = cliffFaceKm(grid, radiusKm);
    let first = Infinity, last = -1;
    for (let k = segmentFrom; k < Math.max(1, nodes.length - 1); k += 1) {
      const a = nodes[k], b = nodes[k + 1] || a;
      visitSheet(grid, a, b, radiusKm, (i, r, c, u, v, dx, dy) => {
        const length2 = dx * dx + dy * dy;
        const along = length2 ? clip((u * dx + v * dy) / length2, 0, 1) : 0;
        const distance = Math.hypot(u - along * dx, v - along * dy);
        const p = a[2] + (b[2] - a[2]) * along;
        const size = pressure === 'size' || pressure === 'both'
          ? MIN_PRESSURE_SIZE + (1 - MIN_PRESSURE_SIZE) * p : 1;
        let weight = falloff(distance / (radiusKm * size), hardness);
        if (pressure === 'strength' || pressure === 'both') weight *= p;
        if (side) {
          side.plain[i] = Math.max(side.plain[i], weight);
          if (distance < Math.abs(side.signed[i])) side.signed[i] = (dx * v - dy * u >= 0 ? flip : -flip) * distance;
          weights[i] = side.plain[i] * cliffFace(side.signed[i], face);
        } else weights[i] = Math.max(weights[i], weight);
        first = Math.min(first, r);
        last = Math.max(last, r);
      });
    }
    return last < 0 ? null : [first, last];
  }

  function sheetLocal(grid, params, row, col) {
    const [east, north] = sheetOffset(grid, row, col, ...params.nodes[0]);
    const turn = params.stampBearingDeg * DEG;
    const ct = Math.cos(turn), st = Math.sin(turn);
    const u = east * ct - north * st, v = north * ct + east * st;
    if (params.tool !== 'stamp') return [u, v];
    return [u / (params.radiusKm * params.stampExtent[0]), v / (params.radiusKm * params.stampExtent[1])];
  }

  function strokeWeights(grid, params, weights, segmentFrom = 0, side = null) {
    if (params.whole) {
      if (!params.area) weights.fill(1);
      else {
        const { lat, lon, boxes, outline_km: outline, reach_km: reach, sheet } = params.area;
        const laea = globalThis.AtlasLaea || (typeof module !== 'undefined'
          ? require('./map-projection-laea.js') : null);
        if (!laea) return null;
        for (let row = 0; row < grid.h; row += 1) {
          for (let col = 0; col < grid.w; col += 1) {
            const a = grid.latDeg[row], b = grid.lonDeg[col];
            const point = sheet ? laea.sheetForward(a, b, lat, lon, sheet)
              : laea.forward(a, b, lat, lon, grid.radiusKm);
            if (!point) continue;
            const { x, y } = point;
            let inside = false;
            if (boxes) {
              inside = (reach == null || Math.hypot(x, y) <= reach)
                && boxes.some(([x0, x1, y0, y1]) => x >= x0 && x < x1 && y > y0 && y <= y1);
            } else {
              for (let i = 0, j = outline.length - 1; i < outline.length; j = i, i += 1) {
                const [ax, ay] = outline[i], [bx, by] = outline[j];
                if ((ay > y) !== (by > y) && x < ax + (y - ay) * (bx - ax) / (by - ay)) inside = !inside;
              }
            }
            if (inside) weights[row * grid.w + col] = 1;
          }
        }
      }
      return [0, grid.h - 1];
    }
    if (params.polygon) return polygonWeights(grid, params.polygon, weights, params);
    if (params.tool === 'stamp') return stampWeights(grid, params, weights);
    if (params.tool === 'landform' || params.tool === 'island_outline') {
      return landformWeights(grid, params, weights);
    }
    const { nodes, radiusKm, hardness, pressure } = params;
    const sizeByPressure = pressure === 'size' || pressure === 'both';
    const strengthByPressure = pressure === 'strength' || pressure === 'both';
    const planet = grid.radiusKm;
    const reach = radiusKm / planet;
    // A cliff judges its side on the nearest segment (world/sculpt_stroke.py
    // says why), so it carries two more arrays than the plain maximum.
    if (params.tool === 'cliff' && !side) side = strokeSide(grid, params);
    const flip = params.side === 'right' ? -1 : 1;
    if (grid.sheet) return sheetStroke(grid, params, weights, segmentFrom, side);
    const faceKm = cliffFaceKm(grid, radiusKm);
    const vectors = nodes.map(node => unit(node[0], node[1]));
    const segments = [];
    if (vectors.length === 1) segments.push([0, 0]);
    else for (let i = 0; i + 1 < vectors.length; i += 1) segments.push([i, i + 1]);
    let r0 = Infinity;
    let r1 = -Infinity;
    for (let s = Math.max(0, segmentFrom); s < segments.length; s += 1) {
      const [ia, ib] = segments[s];
      const start = vectors[ia];
      const end = vectors[ib];
      const pa = nodes[ia][2];
      const pb = nodes[ib][2];
      const { points, pad } = slerpPoints(start, end, reach * 0.5);
      const centres = points.map(toLatLon);
      const chord = [end[0] - start[0], end[1] - start[1], end[2] - start[2]];
      const chordSq = dot(chord, chord);
      const startDotChord = dot(start, chord);
      // Left of the drawing direction is where start x end points.
      const normal = [start[1] * end[2] - start[2] * end[1],
        start[2] * end[0] - start[0] * end[2],
        start[0] * end[1] - start[1] * end[0]];
      const span = visitCaps(grid, centres, reach + pad, (index, row, column) => {
        const cl = grid.cosLat[row];
        const x = cl * grid.cosLon[column];
        const y = cl * grid.sinLon[column];
        const z = grid.sinLat[row];
        const toStart = x * start[0] + y * start[1] + z * start[2];
        let along = 0;
        let cosine;
        let sign = 1;
        if (chordSq <= 1e-18) {
          cosine = clip(toStart, -1, 1);
        } else {
          const toChord = x * chord[0] + y * chord[1] + z * chord[2];
          along = clip((toChord - startDotChord) / chordSq, 0, 1);
          const length = Math.sqrt(Math.max(1e-18,
            1.0 + 2.0 * along * startDotChord + along * along * chordSq));
          cosine = clip((toStart + along * toChord) / length, -1, 1);
          sign = (x * normal[0] + y * normal[1] + z * normal[2]) >= 0 ? flip : -flip;
        }
        const distance = Math.acos(cosine) * planet;
        const p = pa + (pb - pa) * along;
        const size = sizeByPressure
          ? MIN_PRESSURE_SIZE + (1 - MIN_PRESSURE_SIZE) * p : 1.0;
        let weight = falloff(distance / (radiusKm * size), hardness);
        if (strengthByPressure) weight *= p;
        if (side) {
          if (weight > side.plain[index]) side.plain[index] = weight;
          if (distance < Math.abs(side.signed[index])) side.signed[index] = sign * distance;
          weights[index] = side.plain[index] * cliffFace(side.signed[index], faceKm);
        } else if (weight > weights[index]) {
          weights[index] = weight;
        }
      });
      if (span) { r0 = Math.min(r0, span[0]); r1 = Math.max(r1, span[1]); }
    }
    return Number.isFinite(r0) ? [r0, r1] : null;
  }

  /** A filled polygon: legacy hard fill or explicitly versioned inward falloff. */
  function polygonWeights(grid, corners, weights, params = {}) {
    const unwrapped = params.polygonFalloff === 'inward-v1' ? polygonCorners(corners) : null;
    const kmPerDegree = Math.PI * grid.radiusKm / 180;
    let r0 = Infinity;
    let r1 = -Infinity;
    for (const index of polygonCells(grid, corners)) {
      const row = Math.floor(index / grid.w);
      let weight = 1;
      if (unwrapped) {
        const lat = grid.latDeg[row], lon = grid.lonDeg[index % grid.w];
        const scale = grid.sheet ? grid.sheet.width_km / (2 * grid.sheet.height_km)
          : Math.cos(lat * Math.PI / 180);
        let distance = params.radiusKm;
        for (let edge = 0; edge < unwrapped.length; edge += 1) {
          const [ay, ax] = unwrapped[edge];
          const [by, bx] = unwrapped[(edge + 1) % unwrapped.length];
          const dx = (bx - ax) * scale, dy = by - ay;
          const lengthSq = dx * dx + dy * dy;
          for (const turn of [-360, 0, 360]) {
            const sx = (ax - lon - turn) * scale, sy = ay - lat;
            const along = lengthSq > 0 ? clip(-(sx * dx + sy * dy) / lengthSq, 0, 1) : 0;
            distance = Math.min(distance, Math.hypot(sx + along * dx, sy + along * dy) * kmPerDegree);
          }
        }
        weight = falloff(Math.max(0, 1 - distance / params.radiusKm), params.hardness);
      }
      weights[index] = weight;
      if (row < r0) r0 = row;
      if (row > r1) r1 = row;
    }
    return Number.isFinite(r0) ? [r0, r1] : null;
  }

  const WEATHER_FILL = 0.35;
  /* Smooth coast (world/sculpt_stroke.SHORE_BAND_M, shore_share): Smooth at
     full share on the shoreline, none this far above or below it. */
  const SHORE_BAND_M = 400.0;

  function shoreShare(height) {
    const t = Math.min(1, Math.max(0, Math.abs(height) / SHORE_BAND_M));
    return 0.5 * (1.0 + Math.cos(Math.PI * t));
  }

  function smoothLengthKm(grid, radiusKm) {
    const cellKm = Math.PI * grid.radiusKm / grid.h;
    return Math.min(radiusKm * SMOOTH_LENGTH_SHARE,
      cellKm * Math.max(1, Math.floor(grid.h / 4)));
  }

  function terraceHeight(height, stepM) {
    const level = height / stepM;
    const floor = Math.floor(level);
    const fraction = level - floor;
    let riser = clip((fraction - 0.8) / 0.2, 0, 1);
    riser = riser * riser * (3 - 2 * riser);
    return (floor + riser) * stepM;
  }

  // world/sculpt_terrace.py. A soft riser widens from a sharp jump to
  // the original slope; the centre always sits at the half-step.
  function reterraceHeight(height, stepM, softness) {
    if (softness === 1) return height;
    const level = height / stepM;
    if (softness === 0) return Math.floor(level + 0.5) * stepM;
    const lower = Math.floor(level);
    const riser = clip((level - lower - (1 - softness) / 2) / softness, 0, 1);
    const eased = riser * riser * (3 - 2 * riser);
    return (lower + riser * softness + eased * (1 - softness)) * stepM;
  }

  /** Reconstruct flat treads from their two flanks, as sculpt_terrace.py
      does. Scan rows from a break so a tread joining across the seam is
      one run. Keep a one-cell ring at the shoreline at its original height. */
  function deterracedGround(grid, field) {
    const { w, h } = grid;
    const epsilon = 0.05;
    const change = new Float64Array(field.length);
    const votes = new Uint8Array(field.length);
    function scan(origin, length, stride, wrap) {
      const value = i => field[origin + (i % length) * stride];
      let start = 0;
      if (wrap) {
        while (start < length && Math.abs(value(start + length - 1) - value(start)) <= epsilon) {
          start += 1;
        }
        if (start === length) return;
      }
      const stop = start + length;
      for (let from = start; from < stop;) {
        let end = from + 1;
        while (end < stop && Math.abs(value(end) - value(end - 1)) <= epsilon) end += 1;
        if (end - from >= 2 && (wrap || (from > 0 && end < stop))) {
          const a = value(from + length - 1), b = value(end);
          if (a > 0 && b > 0) {
            for (let i = from; i < end; i += 1) {
              const first = a - value(i), last = b - value(i);
              if ((first < -epsilon && last > epsilon) || (last < -epsilon && first > epsilon)) {
                const at = origin + (i % length) * stride;
                const along = (i - from + 0.5) / (end - from);
                change[at] += 0.5 * (first + (last - first) * along);
                votes[at] += 1;
              }
            }
          }
        }
        from = end;
      }
    }
    const wrapX = grid.wraps !== false, wrapY = grid.wrapsY === true;
    for (let row = 0; row < h; row += 1) scan(row * w, w, 1, wrapX);
    for (let col = 0; col < w; col += 1) scan(col, h, w, wrapY);
    for (let row = 0; row < h; row += 1) {
      for (let col = 0; col < w; col += 1) {
        const i = row * w + col;
        let inland = votes[i] > 0 && field[i] > 0
          && (wrapY || (row > 0 && row < h - 1)) && (wrapX || (col > 0 && col < w - 1));
        for (let dy = -1; dy <= 1 && inland; dy += 1) {
          for (let dx = -1; dx <= 1; dx += 1) {
            inland = inland && field[((row + dy + h) % h) * w + (col + dx + w) % w] > 0;
          }
        }
        change[i] = inland ? field[i] + change[i] / votes[i] : field[i];
      }
    }
    return change;
  }

  function noiseFrequency(radiusKm, scaleKm, planetRadiusKm) {
    const wavelength = scaleKm ? scaleKm : Math.max(10, radiusKm * 0.45);
    return clip(planetRadiusKm / Math.max(1, wavelength), 2, 400);
  }

  function heightGap(ground, mode, target) {
    const gap = target - ground;
    if (mode === 'raise-to') return Math.max(gap, 0);
    if (mode === 'lower-to') return Math.min(gap, 0);
    return gap;
  }

  /** The new height of one cell under a stroke. `base` is its height before
      the stroke, `weight` its capsule weight, `soft` the smoothed field
      (smooth tool only). Returns NaN when the cell is filtered out. */
  function strokeCell(grid, params, base, weight, index, soft, noise, freq, offset) {
    if (weight <= 0) return NaN;
    if (WOODLAND_TOOLS.includes(params.tool) || params.tool === 'biome') return NaN;
    // Measured once the stroke is down (applyMeasured), never cell by cell.
    if (MEASURED_TOOLS.includes(params.tool)) return NaN;
    if (params.affect === 'land' && !(base > 0)) return NaN;
    if (params.affect === 'sea' && !(base <= 0)) return NaN;
    const { tool, strength } = params;
    const amount = Math.abs(params.deltaM);
    let next;
    if (params.heightMode) next = base + heightGap(base, params.heightMode, params.targetM) * weight * strength;
    else if (tool === 'raise') next = base + weight * amount;
    else if (tool === 'lower') next = base - weight * amount;
    else if (tool === 'smooth') next = base + (soft[index] - base) * weight * strength;
    else if (tool === 'shore') {
      next = base + (soft[index] - base) * weight * strength * shoreShare(base);
    }
    else if (tool === 'weather') {
      // Crests worn to the smoothed ground, hollows filled toward it at a
      // share (world/sculpt_stroke.WEATHER_FILL).
      const share = soft[index] < base ? 1 : WEATHER_FILL;
      next = base + (soft[index] - base) * weight * strength * share;
    }
    else if (tool === 'flatten') next = base + (params.targetM - base) * weight * strength;
    else if (tool === 'coast') next = base + (0.0 - base) * weight * strength;
    else if (params.overwrite) next = base + (params.targetM - base) * weight * strength;
    else if (tool === 'land') {
      next = base < params.targetM
        ? base + (params.targetM - base) * weight * strength : base;
    } else if (tool === 'sea') {
      next = base > params.targetM
        ? base + (params.targetM - base) * weight * strength : base;
    } else if (tool === 'terrace') {
      next = base + (terraceHeight(base, params.stepM) - base) * weight * strength;
    } else if (tool === 'reterrace') {
      next = base + (reterraceHeight(base, params.stepM, params.softness) - base) * weight * strength;
    } else if (tool === 'deterrace') {
      next = base + (soft[index] - base) * weight * strength;
    } else if (tool === 'cliff') {
      // The weight already carries the face and the tableland (strokeWeights).
      next = base + weight * amount;
    } else if (tool === 'canyon' || tool === 'mesa') {
      const face = weight ** 4;
      const target = tool === 'canyon' ? base - amount : params.targetM;
      next = base > 0
        ? Math.max(KEEP_COAST_MARGIN_M, base + (target - base) * face * strength)
        : base;
    } else {
      const row = Math.floor(index / grid.w);
      const column = index - row * grid.w;
      const cl = grid.cosLat[row];
      const x = grid.sheet ? ((column + .5) * grid.dlatKm - grid.sheet.width_km / 2) / grid.noiseScale
        : cl * grid.cosLon[column];
      const y = grid.sheet ? (grid.sheet.height_km / 2 - (row + .5) * grid.dlatKm) / grid.noiseScale
        : cl * grid.sinLon[column];
      const z = grid.sheet ? .318 : grid.sinLat[row];
      if (tool === 'noise') {
        next = base + noise.fbm(x, y, z, 4, freq, 2.0, 0.5, offset)
          * amount * weight * strength;
      } else {
        next = base + (0.25 + 0.75 * noise.ridged(x, y, z, 5, freq, 2.0, 0.5, offset))
          * amount * weight * strength;
      }
    }
    if (params.keepCoast) {
      next = base > 0 ? Math.max(next, KEEP_COAST_MARGIN_M)
        : Math.min(next, -KEEP_COAST_MARGIN_M);
    }
    return next;
  }

  function strokeExtras(grid, params, field) {
    const extras = { soft: null, noise: null, freq: 0, offset: 0 };
    if (params.tool === 'smooth' || params.tool === 'weather' || params.tool === 'shore') {
      extras.soft = smoothKm(grid, field, smoothLengthKm(grid, params.radiusKm));
    }
    if (params.tool === 'deterrace') extras.soft = deterracedGround(grid, field);
    if (params.tool === 'noise' || params.tool === 'mountains') {
      extras.noise = makeNoise(params.seed);
      extras.freq = noiseFrequency(params.radiusKm, params.scaleKm || 0, grid.radiusKm);
      extras.offset = (params.seed % 997) * 0.013;
    }
    return extras;
  }

  /* ---------------------------------------------------------------------
     Craters (world/craters.py): a caldera, an impact crater or a maar,
     placed at one centre. The same radial profiles, cell for cell. */
  const CRATER_KINDS = Object.freeze(['caldera', 'impact', 'maar']);
  const CRATER = Object.freeze({
    reach: 1.6, depthShare: 0.3, minShare: 0.05, maxShare: 0.9,
    calderaFloor: 0.7, freeboard: 0.25, freeboardM: 20.0, rimWidth: 0.12, rimCells: 0.75,
    simpleComplexKm: 4.0, earthGravityMs2: 9.80665, minGravityMs2: 0.5, maxGravityMs2: 40.0,
    simpleDepth: 0.2, simpleRim: 0.036,
    depthPower: 0.3, rimPower: 0.4, complexFloor: 0.5, peakRadius: 0.25, peakHeight: 0.5,
    maxImpactDepthM: 7000.0, maarDepth: 0.1, maarRim: 0.02, maarMaxDepthM: 250.0,
    maarMaxRimM: 60.0, maarFloor: 0.4, blendInner: 0.85, blendOuter: 1.15, keptRadius: 1.3,
  });

  function smoothstep(t) {
    const u = clip(t, 0, 1);
    return u * u * (3 - 2 * u);
  }

  /** The simple-to-complex transition diameter on a planet of this
      surface gravity: Earth's 4 km times Earth's gravity over it
      (world/craters.py transition_km); Earth's when not known. */
  function craterTransitionKm(gravityMs2) {
    const gravity = gravityMs2 === null || gravityMs2 === undefined ? NaN : Number(gravityMs2);
    if (!Number.isFinite(gravity) || gravity <= 0) return CRATER.simpleComplexKm;
    const held = Math.min(CRATER.maxGravityMs2, Math.max(CRATER.minGravityMs2, gravity));
    return CRATER.simpleComplexKm * (CRATER.earthGravityMs2 / held);
  }

  /** An impact crater's or a maar's height above the ground round it, on a
      planet whose craters turn complex past `simpleComplexKm`. */
  function craterProfile(kind, diameterKm, r, simpleComplexKm = CRATER.simpleComplexKm) {
    let depth;
    let rim;
    let floor = null;
    let peak = false;
    if (kind === 'maar') {
      depth = Math.min(CRATER.maarDepth * diameterKm * 1000, CRATER.maarMaxDepthM);
      rim = Math.min(CRATER.maarRim * diameterKm * 1000, CRATER.maarMaxRimM);
      floor = CRATER.maarFloor;
    } else if (diameterKm <= simpleComplexKm) {
      depth = CRATER.simpleDepth * diameterKm * 1000;
      rim = CRATER.simpleRim * diameterKm * 1000;
    } else {
      const ratio = diameterKm / simpleComplexKm;
      depth = Math.min(CRATER.simpleDepth * simpleComplexKm * 1000
        * ratio ** CRATER.depthPower, CRATER.maxImpactDepthM);
      rim = CRATER.simpleRim * simpleComplexKm * 1000 * ratio ** CRATER.rimPower;
      floor = CRATER.complexFloor;
      peak = true;
    }
    if (r <= 1) {
      const bottom = rim - depth;
      let inside = floor === null ? bottom + depth * r * r
        : bottom + depth * smoothstep((r - floor) / (1 - floor));
      if (peak) {
        inside += CRATER.peakHeight * depth
          * 0.5 * (1 + Math.cos(Math.PI * Math.min(r / CRATER.peakRadius, 1)));
      }
      return inside;
    }
    const far = CRATER.reach ** -3;
    return Math.max(rim * (r ** -3 - far) / (1 - far), 0);
  }

  /** The cells a crater reaches (weight > 0), their distance on the ground
      from its centre, and its new heights over `field`. */
  function craterChange(grid, params, field, weights, span) {
    const centre = unit(params.nodes[0][0], params.nodes[0][1]);
    const rimKm = params.radiusKm / CRATER.reach;
    const cells = [];
    const ratio = [];
    const heights = [];
    for (let i = span[0] * grid.w; i < (span[1] + 1) * grid.w; i += 1) {
      if (!(weights[i] > 0)) continue;
      const row = Math.floor(i / grid.w);
      const column = i - row * grid.w;
      const cl = grid.cosLat[row];
      const cosine = clip(cl * grid.cosLon[column] * centre[0]
        + cl * grid.sinLon[column] * centre[1] + grid.sinLat[row] * centre[2], -1, 1);
      cells.push(i);
      ratio.push((grid.sheet ? Math.hypot(...sheetOffset(grid, row, column, ...params.nodes[0]))
        : Math.acos(cosine) * grid.radiusKm) / rimKm);
      heights.push(field[i]);
    }
    return { cells, next: craterHeights(params, heights, ratio, grid.dlatKm, grid.gravityMs2) };
  }

  /** A crater's new heights on cells of ground `heights` at `ratio` times
      its rim's radius from its centre, on a map of `cellKm` cells (the
      crest band is never narrower than they are) and a planet of surface
      gravity `gravityMs2` (Earth's when not known): world/craters.py
      crater_heights, on the World map's cells or any map's. */
  function craterHeights(params, heights, ratio, cellKm, gravityMs2) {
    const rimKm = params.radiusKm / CRATER.reach;
    const next = new Float64Array(heights.length);
    if (params.craterKind === 'caldera') {
      let summit = -Infinity;
      let low = Infinity;
      let all = -Infinity;
      heights.forEach((h, k) => {
        if (ratio[k] <= 1 && h > summit) summit = h;
        if (ratio[k] >= 1.2 && h < low) low = h;
        if (h > all) all = h;
      });
      if (!Number.isFinite(summit)) summit = all;
      if (!Number.isFinite(low)) low = summit;
      const height = summit > 0 ? summit : summit - low;
      const depth = params.depthShare * Math.max(height, 0);
      const floor = summit - depth;
      const crest = floor + Math.max(CRATER.freeboard * depth, CRATER.freeboardM);
      // The crest band is never narrower than the map's cells (world/craters.py).
      const band = Math.max(CRATER.rimWidth, CRATER.rimCells * cellKm / rimKm);
      heights.forEach((h, k) => {
        const r = ratio[k];
        let value = h;
        if (r <= 1) {
          const bowl = floor + (h - floor) * smoothstep((r - CRATER.calderaFloor) / (1 - CRATER.calderaFloor));
          value = Math.min(h, bowl);
        }
        if (r > CRATER.calderaFloor && value < crest) {
          const ring = Math.exp(-0.5 * (Math.max(Math.abs(r - 1) - band, 0) / CRATER.rimWidth) ** 2);
          value = Math.max(value, value + (crest - value) * ring);
        }
        next[k] = value;
      });
      return next;
    }
    let sum = 0;
    let count = 0;
    let total = 0;
    heights.forEach((h, k) => {
      total += h;
      if (ratio[k] >= 1) { sum += h; count += 1; }
    });
    const level = count ? sum / count : total / Math.max(heights.length, 1);
    const transition = craterTransitionKm(gravityMs2);
    heights.forEach((h, k) => {
      const r = ratio[k];
      const z = craterProfile(params.craterKind, 2 * rimKm, r, transition);
      const blend = smoothstep((r - CRATER.blendInner) / (CRATER.blendOuter - CRATER.blendInner));
      next[k] = (1 - blend) * (level + z) + blend * (h + z);
    });
    return next;
  }

  /** The highest cell of `field` within `reachKm` of a point, where a
      caldera snaps (world/craters.summit_near); null when none is. */
  function summitNear(grid, field, lat, lon, reachKm) {
    const centre = unit(lat, lon);
    const reach = Number(reachKm) / grid.radiusKm;
    let best = null;
    visitCaps(grid, [[lat * DEG, lon * DEG]], reach, (index, row, column) => {
      const cl = grid.cosLat[row];
      const cosine = clip(cl * grid.cosLon[column] * centre[0]
        + cl * grid.sinLon[column] * centre[1] + grid.sinLat[row] * centre[2], -1, 1);
      if (Math.acos(cosine) > reach) return;
      if (best === null || field[index] > field[best]) best = index;
    });
    if (best === null) return null;
    const row = Math.floor(best / grid.w);
    return { lat: grid.latDeg[row], lon: grid.lonDeg[best % grid.w], height: field[best] };
  }

  /* ---------------------------------------------------------------------
     Heightmap stamps (world/sculpt_stamp.py): a whole landform, or the
     author's own grayscale image, set down on a square round one centre.
     The same arithmetic, cell for cell. */
  const STAMP_SHAPES = Object.freeze([
    'volcano', 'caldera', 'crater', 'mesa', 'butte', 'fjord', 'rift',
    'atoll', 'meteor_scar', 'ridge_spur', 'dune_field', 'cirque',
    'cenote', 'sinkhole_field', 'blue_hole', 'karst_towers', 'tepui',
    'inselberg', 'canyon', 'badlands', 'sea_stacks', 'tombolo', 'maar',
    'cinder_cone', 'drumlins', 'esker', 'moraine', 'salt_flat', 'crater_lake',
  ]);
  const STAMP_BLENDS = Object.freeze(['add', 'raise', 'lower', 'replace', 'max', 'min']);
  /* The blends whose surface stands on a level (the others only add). */
  const STAMP_LEVELLED = Object.freeze(['raise', 'lower', 'replace']);
  const STAMP_MAX_SIDE = 256;
  const STAMP_MIN_SIDE = 2;
  const stampImages = new Map();

  function stampTaper(t, start, width) {
    return 1.0 - smoothstep((t - start) / width);
  }

  /** A number in [0, 1) for lattice cell i, j (integers) and channel k:
      32-bit integer arithmetic, bit for bit world/sculpt_stamp._hash. */
  function stampHash(i, j, k) {
    let h = (Math.imul(i, 374761393) + Math.imul(j, 668265263)
      + Math.imul(k, 2246822519)) >>> 0;
    h = Math.imul(h ^ (h >>> 13), 1274126177) >>> 0;
    h = (h ^ (h >>> 16)) >>> 0;
    return h / 4294967296;
  }

  /** The lattice cell of side `spacing` (u, v) lies in, its feature's
      centre (0.2 to 0.8 of the way across) and the offset to it
      (world/sculpt_stamp._scatter). */
  function stampScatter(u, v, spacing, k) {
    const cu = Math.floor(clip(u, -2, 2) / spacing);
    const cv = Math.floor(clip(v, -2, 2) / spacing);
    const x = (cu + 0.2 + 0.6 * stampHash(cu, cv, k)) * spacing;
    const y = (cv + 0.2 + 0.6 * stampHash(cu, cv, k + 1)) * spacing;
    return { i: cu, j: cv, x, y, du: u - x, dv: v - y };
  }

  /* Five sea stacks off the shore, in the stamp's top half: across, out,
     radius and height (world/sculpt_stamp._SEA_STACKS). */
  const STAMP_SEA_STACKS = Object.freeze([0, 1, 2, 3, 4].map(k => {
    const h = [0, 1, 2, 3].map(n => stampHash(k, 0, 41 + n));
    return [-0.6 + 0.3 * k + 0.12 * (h[0] - 0.5), 0.2 + 0.5 * h[1],
      0.06 + 0.05 * h[2], 0.6 + 0.4 * h[3]];
  }));

  const STAMP_FUNCTIONS = Object.freeze({
    volcano: (u, v, r) => Math.max(0, 1 - r) ** 1.6 - 0.28 * Math.exp(-((r / 0.09) ** 2)),
    caldera: (u, v, r) => Math.max(0, 1 - r) ** 0.7 - 0.55 * stampTaper(r, 0.28, 0.1),
    crater: (u, v, r) => (r < 0.62 ? -(1 - (r / 0.62) ** 2) : 0)
      + 0.3 * Math.exp(-(((r - 0.62) / 0.12) ** 2)),
    mesa: (u, v, r) => stampTaper(r, 0.55, 0.18),
    butte: (u, v, r) => Math.max(stampTaper(r, 0.28, 0.08), 0.35 * stampTaper(r, 0.3, 0.45)),
    fjord: (u, v) => -stampTaper(Math.abs(u), 0.1, 0.12) * stampTaper(Math.abs(v), 0.7, 0.28),
    rift: (u, v) => {
      const across = Math.abs(u);
      const floor = -stampTaper(across, 0.14, 0.06);
      const shoulders = 0.4 * Math.exp(-(((across - 0.32) / 0.1) ** 2));
      return (floor + shoulders) * stampTaper(Math.abs(v), 0.65, 0.3);
    },
    atoll: (u, v, r) => Math.exp(-(((r - 0.68) / 0.07) ** 2)) - 0.2 * stampTaper(r, 0.5, 0.12),
    meteor_scar: (u, v) => {
      const e = Math.sqrt((u / 0.25) ** 2 + (v / 0.8) ** 2);
      return (e < 1 ? -(1 - e * e) : 0) + 0.25 * Math.exp(-(((e - 1) / 0.15) ** 2));
    },
    ridge_spur: (u, v) => {
      const t = (v + 1) * 0.5;
      const width = 0.1 + 0.2 * (1 - t);
      return (1 - 0.7 * t) * Math.exp(-((u / width) ** 2)) * stampTaper(Math.abs(v), 0.8, 0.2);
    },
    dune_field: (u, v, r) => {
      const phase = v * 4.5 + 0.35 * Math.sin(u * 3.1);
      const p = phase - Math.floor(phase);
      return (p < 0.7 ? p / 0.7 : (1 - p) / 0.3) * stampTaper(r, 0.65, 0.35);
    },
    cirque: (u, v) => {
      const d = Math.sqrt(u * u + (v * 0.8 + 0.1) ** 2);
      const opening = v > -0.2 ? 1 : stampTaper(-v, 0.2, 0.4);
      return -stampTaper(d, 0.35, 0.25) * opening
        + 0.35 * Math.exp(-(((d - 0.62) / 0.1) ** 2)) * smoothstep((v + 0.1) / 0.3);
    },
    cenote: (u, v, r) => -stampTaper(r, 0.3, 0.06),
    sinkhole_field: (u, v) => {
      const c = stampScatter(u, v, 0.25, 11);
      const size = 0.25 * (0.08 + 0.12 * stampHash(c.i, c.j, 13));
      const depth = 0.45 + 0.55 * stampHash(c.i, c.j, 14);
      if (!(stampHash(c.i, c.j, 15) < 0.7 && c.x * c.x + c.y * c.y < 0.72)) return 0;
      const d = Math.sqrt(c.du * c.du + c.dv * c.dv) / size;
      return -depth * stampTaper(d, 0.55, 0.45);
    },
    blue_hole: (u, v, r) => -stampTaper(r, 0.24, 0.05)
      + 0.15 * Math.exp(-(((r - 0.36) / 0.07) ** 2)),
    karst_towers: (u, v) => {
      const c = stampScatter(u, v, 0.2, 21);
      const size = 0.2 * (0.12 + 0.08 * stampHash(c.i, c.j, 23));
      const height = 0.45 + 0.55 * stampHash(c.i, c.j, 24);
      if (!(stampHash(c.i, c.j, 25) < 0.75 && c.x * c.x + c.y * c.y < 0.81)) return 0;
      const d = Math.sqrt(c.du * c.du + c.dv * c.dv) / size;
      return height * (1 - 0.3 * d * d) * stampTaper(d, 0.7, 0.3);
    },
    tepui: (u, v, r) => Math.max(stampTaper(r, 0.5, 0.05), 0.2 * stampTaper(r, 0.5, 0.3)),
    inselberg: (u, v, r) => Math.max(0, 1 - (r / 0.55) ** 2) ** 0.6,
    canyon: (u, v) => {
      const x = Math.abs(u - 0.06 * Math.sin(v * 5));
      const cut = 0.55 * stampTaper(x, 0.11, 0.03) + 0.45 * stampTaper(x, 0.045, 0.02);
      return -cut * stampTaper(Math.abs(v), 0.8, 0.2);
    },
    badlands: (u, v, r) => {
      const ridges = 1 - Math.abs(Math.cos(u * 13 + 1.1 * Math.sin(v * 3.7 + 0.6 * Math.sin(u * 5.3))));
      const spurs = 1 - Math.abs(Math.cos((u + v) * 8.3 + 0.8 * Math.sin((u - v) * 6.7)));
      const gullies = Math.abs(Math.sin(v * 10 + 0.9 * Math.sin(u * 4.9)));
      const rills = Math.abs(Math.sin(u * 31 + 2 * Math.sin(v * 7)));
      const relief = 0.45 * ridges + 0.2 * spurs + 0.2 * gullies + 0.15 * rills;
      return -(1 - relief) * stampTaper(r, 0.7, 0.3);
    },
    sea_stacks: (u, v) => {
      let out = 0;
      for (const [x, y, size, height] of STAMP_SEA_STACKS) {
        const d = Math.sqrt((u - x) ** 2 + (v - y) ** 2) / size;
        out = Math.max(out, height * stampTaper(d, 0.6, 0.4));
      }
      return out;
    },
    tombolo: (u, v) => {
      const d = Math.sqrt(u * u + (v - 0.5) ** 2);
      const island = Math.max(0, 1 - (d / 0.32) ** 2) ** 0.7;
      const x = u - 0.07 * Math.sin((v + 1) * 2.1);
      const bar = 0.22 * Math.exp(-((x / 0.07) ** 2)) * stampTaper(v, 0.5, 0.1);
      return Math.max(island, bar);
    },
    maar: (u, v, r) => -0.6 * stampTaper(r, 0.42, 0.25)
      + 0.18 * Math.exp(-(((r - 0.74) / 0.1) ** 2)),
    cinder_cone: (u, v, r) => clip((0.72 - r) / 0.52, 0, 1) - 0.3 * stampTaper(r, 0.08, 0.1),
    drumlins: (u, v) => {
      const across = 0.22;
      const along = 0.34;
      const cv = Math.floor(clip(v, -2, 2) / along);
      const shift = 0.5 * (((cv % 2) + 2) % 2);
      const cu = Math.floor(clip(u, -2, 2) / across + shift);
      const x = (cu - shift + 0.4 + 0.2 * stampHash(cu, cv, 31)) * across;
      const y = (cv + 0.5) * along;
      const a = across * (0.26 + 0.1 * stampHash(cu, cv, 32));
      const b = along * (0.28 + 0.1 * stampHash(cu, cv, 33));
      const dv = v - y;
      const lengthwise = dv > 0 ? dv / b : dv / (1.25 * b);
      const e2 = ((u - x) / a) ** 2 + lengthwise ** 2;
      const height = 0.55 + 0.45 * stampHash(cu, cv, 34);
      if (!(stampHash(cu, cv, 35) < 0.85 && x * x + y * y < 0.72)) return 0;
      return height * Math.max(0, 1 - e2) ** 0.75;
    },
    esker: (u, v) => {
      const c = 0.22 * Math.sin(v * 3.3) + 0.07 * Math.sin(v * 8.1 + 1);
      return stampTaper(Math.abs(u - c), 0.015, 0.05) * stampTaper(Math.abs(v), 0.8, 0.2);
    },
    moraine: (u, v) => {
      const d = Math.sqrt(u * u + (v - 0.3) ** 2);
      const ridge = Math.exp(-(((d - 0.6) / 0.09) ** 2)) * smoothstep((0.45 - v) / 0.5);
      return ridge - 0.3 * stampTaper(d, 0.35, 0.2);
    },
    salt_flat: (u, v, r) => -stampTaper(r, 0.62, 0.22),
    crater_lake: (u, v, r) => {
      const shield = 0.75 * Math.max(0, 1 - r) ** 1.3;
      const inside = stampTaper(r, 0.3, 0.07);
      return shield * (1 - inside) - 0.3 * inside;
    },
  });

  /** An image stamp's pixels, 0 black to 1 white, top row first; null when
      the record does not hold a readable image of its own size. */
  function stampPixels(image) {
    const width = Math.trunc(Number(image?.width));
    const height = Math.trunc(Number(image?.height));
    const data = typeof image?.data === 'string' ? image.data : '';
    if (!(width >= STAMP_MIN_SIDE && width <= STAMP_MAX_SIDE
      && height >= STAMP_MIN_SIDE && height <= STAMP_MAX_SIDE) || !data) return null;
    const key = `${width}x${height}:${data}`;
    if (stampImages.has(key)) return stampImages.get(key);
    let binary;
    try { binary = globalThis.atob(data); } catch (error) { return null; }
    if (binary.length !== width * height) return null;
    const values = new Float64Array(width * height);
    for (let i = 0; i < values.length; i += 1) values[i] = binary.charCodeAt(i) / 255;
    const pixels = { width, height, values };
    if (stampImages.size >= 16) stampImages.delete(stampImages.keys().next().value);
    stampImages.set(key, pixels);
    return pixels;
  }

  /** The stamp's own settings, as world/sculpt_stamp.validate reads them. */
  function stampSettings(op) {
    const shape = op.stamp_shape === 'image' || STAMP_SHAPES.includes(op.stamp_shape)
      ? op.stamp_shape : 'volcano';
    const pixels = shape === 'image' ? stampPixels(op.stamp_image) : null;
    const longer = pixels ? Math.max(pixels.width, pixels.height) : 1;
    const bearing = Number(op.bearing_deg ?? 0);
    const base = op.base_m === undefined || op.base_m === null ? NaN : Number(op.base_m);
    return {
      stampShape: shape,
      stampBlend: STAMP_BLENDS.includes(op.stamp_blend) ? op.stamp_blend : 'add',
      stampBearingDeg: Number.isFinite(bearing) ? ((bearing % 360) + 360) % 360 : 0,
      stampPixels: pixels,
      stampExtent: pixels ? [pixels.width / longer, pixels.height / longer] : [1, 1],
      stampBaseM: Number.isFinite(base) ? clip(base, -12000, 12000) : null,
    };
  }

  /** The angular radius (radians) of a cap holding the whole square. */
  function stampReach(params, planetKm) {
    const [ex, ey] = params.stampExtent;
    const ratio = params.radiusKm * Math.sqrt(ex * ex + ey * ey) / planetKm;
    return ratio < 1 ? Math.asin(ratio) : Math.PI / 2;
  }

  /** The square's own coordinates [u, v] (right and up, -1 to 1 at its
      sides) of the cell at unit vector (x, y, z); null behind the planet. */
  function stampFrame(params, x, y, z, planetKm) {
    const [lat, lon] = params.nodes[0];
    const a = lat * DEG;
    const b = lon * DEG;
    const ca = Math.cos(a);
    const sa = Math.sin(a);
    const cb = Math.cos(b);
    const sb = Math.sin(b);
    if (x * ca * cb + y * ca * sb + z * sa <= 0) return null;
    const east = (x * -sb + y * cb + z * 0.0) * planetKm;
    const north = (x * (-sa * cb) + y * (-sa * sb) + z * ca) * planetKm;
    const turn = params.stampBearingDeg * DEG;
    const ct = Math.cos(turn);
    const st = Math.sin(turn);
    const up = north * ct + east * st;
    const right = east * ct - north * st;
    const [ex, ey] = params.stampExtent;
    return [right / (params.radiusKm * ex), up / (params.radiusKm * ey)];
  }

  /** Weight in [0, 1]: 0 outside the square, the brush falloff across it. */
  function stampEdge(params, uv) {
    if (!uv) return 0;
    return falloff(Math.max(Math.abs(uv[0]), Math.abs(uv[1])), params.hardness);
  }

  /** The stamp's shape at [u, v] (inside the square). */
  function stampValue(params, uv) {
    const [u, v] = uv;
    const pixels = params.stampPixels;
    if (!pixels) {
      const shape = STAMP_FUNCTIONS[params.stampShape] || STAMP_FUNCTIONS.volcano;
      return shape(u, v, Math.sqrt(u * u + v * v));
    }
    const { width: cols, height: rows, values } = pixels;
    const px = clip((u + 1) * 0.5 * cols - 0.5, 0, cols - 1);
    const py = clip((1 - v) * 0.5 * rows - 0.5, 0, rows - 1);
    const x0 = Math.min(Math.floor(px), cols - 2);
    const y0 = Math.min(Math.floor(py), rows - 2);
    const fx = px - x0;
    const fy = py - y0;
    const at = (r, c) => values[r * cols + c];
    const top = at(y0, x0) * (1 - fx) + at(y0, x0 + 1) * fx;
    const bottom = at(y0 + 1, x0) * (1 - fx) + at(y0 + 1, x0 + 1) * fx;
    return top * (1 - fy) + bottom * fy;
  }

  /** The ground's own level under a stamp: heights `hs` weighted by `ws`. */
  function stampFooting(hs, ws) {
    let total = 0;
    let sum = 0;
    for (let k = 0; k < ws.length; k += 1) {
      total += ws[k];
      sum += ws[k] * hs[k];
    }
    return total > 0 ? sum / total : 0;
  }

  /** New heights of cells on ground `hs`, with edge weights `ws` (> 0) and
      the shape's values `ss` there (world/sculpt_stamp.heights). */
  function stampHeights(params, hs, ws, ss) {
    const blend = params.stampBlend;
    const out = new Float64Array(hs.length);
    let level = 0;
    if (STAMP_LEVELLED.includes(blend)) {
      level = params.stampBaseM === null ? stampFooting(hs, ws) : params.stampBaseM;
    }
    for (let k = 0; k < hs.length; k += 1) {
      const h = hs[k];
      const lift = params.deltaM * ss[k];
      const share = ws[k] * params.strength;
      let gap;
      if (blend === 'add') gap = lift;
      else if (blend === 'max') gap = Math.max(lift, 0);
      else if (blend === 'min') gap = Math.min(lift, 0);
      else {
        gap = level + lift - h;
        if (blend === 'raise') gap = Math.max(gap, 0);
        else if (blend === 'lower') gap = Math.min(gap, 0);
      }
      let next = h + share * gap;
      if (params.keepCoast) {
        next = h > 0 ? Math.max(next, KEEP_COAST_MARGIN_M) : Math.min(next, -KEEP_COAST_MARGIN_M);
      }
      out[k] = next;
    }
    return out;
  }

  /** A stamp's edge weights onto `weights` over the cells its square can
      reach; answers the rows it touched, as strokeWeights does. */
  function stampWeights(grid, params, weights) {
    if (!params.nodes.length) return null;
    const [lat, lon] = params.nodes[0];
    let r0 = Infinity;
    let r1 = -Infinity;
    const take = (index, row, column) => {
        const cl = grid.cosLat[row];
        const weight = stampEdge(params, grid.sheet ? sheetLocal(grid, params, row, column) : stampFrame(params, cl * grid.cosLon[column],
          cl * grid.sinLon[column], grid.sinLat[row], grid.radiusKm));
        if (!(weight > 0)) return;
        weights[index] = Math.max(weights[index], weight);
        if (row < r0) r0 = row;
        if (row > r1) r1 = row;
    };
    if (grid.sheet) visitSheet(grid, params.nodes[0], params.nodes[0], params.radiusKm * Math.SQRT2, take);
    else visitCaps(grid, [[lat * DEG, lon * DEG]], stampReach(params, grid.radiusKm), take);
    return Number.isFinite(r0) ? [r0, r1] : null;
  }

  /** A stamp applied to `out` (world/sculpt_stroke.apply_stroke). */
  function applyStamp(grid, out, params, weights, span) {
    const cells = [];
    const hs = [];
    const ws = [];
    const ss = [];
    for (let i = span[0] * grid.w; i < (span[1] + 1) * grid.w; i += 1) {
      const weight = weights[i];
      if (!(weight > 0)) continue;
      const h = out[i];
      if (params.affect === 'land' && !(h > 0)) continue;
      if (params.affect === 'sea' && !(h <= 0)) continue;
      const row = Math.floor(i / grid.w);
      const column = i - row * grid.w;
      const cl = grid.cosLat[row];
      cells.push(i);
      hs.push(h);
      ws.push(weight);
      ss.push(stampValue(params, grid.sheet ? sheetLocal(grid, params, row, column) : stampFrame(params, cl * grid.cosLon[column],
        cl * grid.sinLon[column], grid.sinLat[row], grid.radiusKm)));
    }
    const next = stampHeights(params, hs, ws, ss);
    cells.forEach((i, k) => { out[i] = next[k]; });
  }

  /* A measured landform or a real island outline (world/landform_stamps.py).
     The relief is metres above the stamp's own edge. Jitter 0 is that
     measurement exactly. The library arrives as globalThis.AtlasLandformLibrary
     with decoded grids; this file never fetches it. */
  const LANDFORM_BLENDS = Object.freeze(['raise', 'lower', 'replace', 'max', 'min']);
  const ISLAND_COAST_M = 48;
  const ISLAND_CREST_M = 280;

  function landformSeed(op) {
    const raw = op.jitter_seed;
    if (raw !== undefined && raw !== null && Number.isFinite(Number(raw))) {
      return Math.trunc(Number(raw)) & 0x7fffffff;
    }
    const node = (op.path || [])[0] || {};
    const lat = Number(node.lat);
    const lon = Number(node.lon);
    const a = Math.trunc(((Number.isFinite(lat) ? lat : 0) + 90) * 10);
    const b = Math.trunc(((Number.isFinite(lon) ? lon : 0) + 180) * 10);
    return ((Math.imul(a, 374761393) + Math.imul(b, 668265263)) >>> 0) & 0x7fffffff;
  }

  function landformSigned(seed, channel) {
    return stampHash(seed | 0, channel | 0, 0) * 2 - 1;
  }

  function landformJitter(u, v, jitter, seed) {
    if (!(jitter > 0)) return [u, v];
    const du = landformSigned(seed, 1) * jitter * 0.06;
    const dv = landformSigned(seed, 2) * jitter * 0.06;
    const angle = landformSigned(seed, 3) * jitter * (6 * Math.PI / 180);
    const scale = 1 + landformSigned(seed, 4) * jitter * 0.08;
    const ct = Math.cos(angle);
    const st = Math.sin(angle);
    return [(u * ct - v * st) * scale + du, (u * st + v * ct) * scale + dv];
  }

  function landformJitterKm(x, y, jitter, seed, widthKm) {
    if (!(jitter > 0)) return [x, y];
    const du = landformSigned(seed, 1) * jitter * 0.06 * widthKm;
    const dv = landformSigned(seed, 2) * jitter * 0.06 * widthKm;
    const angle = landformSigned(seed, 3) * jitter * (6 * Math.PI / 180);
    const scale = 1 + landformSigned(seed, 4) * jitter * 0.08;
    const ct = Math.cos(angle);
    const st = Math.sin(angle);
    return [(x * ct - y * st) * scale + du, (x * st + y * ct) * scale + dv];
  }

  function landformEdge(u, v) {
    if (!Number.isFinite(u) || !Number.isFinite(v)) return 0;
    const t = Math.max(Math.abs(u), Math.abs(v));
    if (t >= 1) return 0;
    if (t <= 0.94) return 1;
    const feather = (t - 0.94) / 0.06;
    const shaped = feather * feather * (3 - 2 * feather);
    return 1 - shaped;
  }

  function landformSample(grid, u, v) {
    const { rows, cols, values } = grid;
    const px = clip((u + 1) * 0.5 * cols - 0.5, 0, cols - 1);
    const py = clip((1 - v) * 0.5 * rows - 0.5, 0, rows - 1);
    const x0 = Math.min(Math.floor(px), cols - 2);
    const y0 = Math.min(Math.floor(py), rows - 2);
    const fx = px - x0;
    const fy = py - y0;
    const at = (r, c) => values[r * cols + c];
    const top = at(y0, x0) * (1 - fx) + at(y0, x0 + 1) * fx;
    const bottom = at(y0 + 1, x0) * (1 - fx) + at(y0 + 1, x0 + 1) * fx;
    return top * (1 - fy) + bottom * fy;
  }

  function landformLocal(params, x, y, z, planetKm) {
    const [lat, lon] = params.nodes[0];
    const a = lat * DEG;
    const b = lon * DEG;
    const ca = Math.cos(a);
    const sa = Math.sin(a);
    const cb = Math.cos(b);
    const sb = Math.sin(b);
    if (x * ca * cb + y * ca * sb + z * sa <= 0) return null;
    const east = (x * -sb + y * cb) * planetKm;
    const north = (x * (-sa * cb) + y * (-sa * sb) + z * ca) * planetKm;
    const turn = params.stampBearingDeg * DEG;
    const ct = Math.cos(turn);
    const st = Math.sin(turn);
    return [east * ct - north * st, north * ct + east * st];
  }

  /* landformLocal on a flat sheet's chart (`params.sheet`, [width_km,
     height_km, wraps, wraps_y], set by sculpt-ground-live.js on a continent
     or region map): straight km from the stamp, turned by its bearing, as
     world/landform_stamps.py _cell_km measures them. */
  function chartLocal(params, lat, lon) {
    const [width, height, wraps, wrapsY] = params.sheet;
    const [lat0, lon0] = params.nodes[0];
    let east = (lon - lon0) * width / 360.0;
    let north = (lat - lat0) * height / 180.0;
    if (wraps) east -= width * Math.floor(east / width + 0.5);
    if (wrapsY) north -= height * Math.floor(north / height + 0.5);
    const turn = params.stampBearingDeg * DEG;
    const ct = Math.cos(turn);
    const st = Math.sin(turn);
    return [east * ct - north * st, north * ct + east * st];
  }

  function measuredSettings(op) {
    const library = globalThis.AtlasLandformLibrary || null;
    const bearing = Number(op.bearing_deg ?? 0);
    const stampBearingDeg = Number.isFinite(bearing) ? ((bearing % 360) + 360) % 360 : 0;
    const jitter = numberIn(op.jitter, 0, 0, 1);
    const jitterSeed = landformSeed(op);
    const base = op.base_m === undefined || op.base_m === null ? NaN : Number(op.base_m);
    const stampBaseM = Number.isFinite(base) ? clip(base, -12000, 12000) : null;
    const absent = {
      missing: true, reachKm: 5, widthKm: 10, heightKm: 10, stampBlend: 'replace',
      stampBearingDeg, jitter, jitterSeed, stampBaseM, relief: null, ring: null, featherKm: 1,
    };
    if (!library) return absent;
    if (op.tool === 'landform') {
      const entry = (library.landforms || []).find(item => item.id === op.landform);
      const grid = entry && library.grids ? library.grids[entry.id] : null;
      if (!entry || !grid || grid.cols < 2 || grid.rows < 2) return absent;
      const widthKm = Number(entry.width_km);
      const heightKm = Number(entry.height_km);
      return {
        missing: false, widthKm, heightKm,
        reachKm: 0.5 * Math.hypot(widthKm, heightKm),
        stampBlend: LANDFORM_BLENDS.includes(op.stamp_blend) ? op.stamp_blend : 'replace',
        stampBearingDeg, jitter, jitterSeed, stampBaseM, relief: grid, ring: null, featherKm: 1,
      };
    }
    const entry = (library.islands || []).find(item => item.id === op.island);
    if (!entry || !Array.isArray(entry.ring) || entry.ring.length < 3) return absent;
    const scale = numberIn(op.scale, 1, 0.1, 8);
    const widthKm = Number(entry.width_km) * scale;
    const heightKm = Number(entry.height_km) * scale;
    return {
      missing: false, widthKm, heightKm,
      reachKm: 0.5 * Math.hypot(widthKm, heightKm) + Math.max(1, 0.02 * Math.max(widthKm, heightKm)),
      stampBlend: 'replace', stampBearingDeg, jitter, jitterSeed, stampBaseM: null,
      relief: null, featherKm: Math.max(1, 0.02 * Math.max(widthKm, heightKm)),
      ring: entry.ring.map(point => [Number(point[0]) * scale, Number(point[1]) * scale]),
    };
  }

  function islandInside(x, y, ring) {
    let inside = false;
    const count = ring.length;
    for (let index = 0; index < count; index += 1) {
      const previous = (index + count - 1) % count;
      const xi = ring[index][0];
      const yi = ring[index][1];
      const xj = ring[previous][0];
      const yj = ring[previous][1];
      const cross = (yi > y) !== (yj > y);
      const den = yj - yi;
      const xcross = (xj - xi) * (y - yi) / (den !== 0 ? den : 1) + xi;
      if (cross && x < xcross) inside = !inside;
    }
    return inside;
  }

  function islandDistance(x, y, ring) {
    let best = Infinity;
    const count = ring.length;
    for (let index = 0; index < count; index += 1) {
      const next = (index + 1) % count;
      const x0 = ring[index][0];
      const y0 = ring[index][1];
      const dx = ring[next][0] - x0;
      const dy = ring[next][1] - y0;
      const lengthSq = dx * dx + dy * dy;
      let dist;
      if (lengthSq <= 0) dist = Math.hypot(x - x0, y - y0);
      else {
        const along = clip(((x - x0) * dx + (y - y0) * dy) / lengthSq, 0, 1);
        dist = Math.hypot(x - (x0 + along * dx), y - (y0 + along * dy));
      }
      if (dist < best) best = dist;
    }
    return best;
  }

  function islandWeight(params, x, y) {
    const [sx, sy] = landformJitterKm(x, y, params.jitter, params.jitterSeed, params.widthKm);
    if (!islandInside(sx, sy, params.ring)) return 0;
    return clip(islandDistance(sx, sy, params.ring) / params.featherKm, 0, 1);
  }

  function islandHeight(params, h, x, y) {
    const [sx, sy] = landformJitterKm(x, y, params.jitter, params.jitterSeed, params.widthKm);
    if (!islandInside(sx, sy, params.ring)) return null;
    const distance = islandDistance(sx, sy, params.ring);
    const weight = clip(distance / params.featherKm, 0, 1);
    if (!(weight > 0)) return null;
    const span = 0.35 * Math.max(params.widthKm, params.heightKm);
    const t = clip(distance / span, 0, 1);
    const dome = ISLAND_COAST_M + (ISLAND_CREST_M - ISLAND_COAST_M) * t * t * (3 - 2 * t);
    return h + weight * params.strength * Math.max(dome - h, 0);
  }

  function landformWeights(grid, params, weights) {
    if (params.missing || !params.nodes.length) return null;
    const [lat, lon] = params.nodes[0];
    const ratio = params.reachKm / grid.radiusKm;
    const reach = ratio >= 1 ? Math.PI / 2 : Math.asin(Math.min(1, ratio));
    let r0 = Infinity;
    let r1 = -Infinity;
    const take = (index, row, column) => {
      const cl = grid.cosLat[row];
      const local = grid.sheet ? sheetLocal(grid, params, row, column) : landformLocal(params, cl * grid.cosLon[column],
        cl * grid.sinLon[column], grid.sinLat[row], grid.radiusKm);
      if (!local) return;
      const weight = params.tool === 'landform'
        ? landformEdge(local[0] / (params.widthKm / 2), local[1] / (params.heightKm / 2))
        : islandWeight(params, local[0], local[1]);
      if (!(weight > 0)) return;
      weights[index] = Math.max(weights[index], weight);
      if (row < r0) r0 = row;
      if (row > r1) r1 = row;
    };
    if (grid.sheet) visitSheet(grid, params.nodes[0], params.nodes[0], params.reachKm, take);
    else visitCaps(grid, [[lat * DEG, lon * DEG]], reach, take);
    return Number.isFinite(r0) ? [r0, r1] : null;
  }

  function applyLandform(grid, out, params, weights, span) {
    if (params.missing) return;
    const cells = [];
    const hs = [];
    const ws = [];
    const ss = [];
    for (let i = span[0] * grid.w; i < (span[1] + 1) * grid.w; i += 1) {
      const weight = weights[i];
      if (!(weight > 0)) continue;
      const row = Math.floor(i / grid.w);
      const column = i - row * grid.w;
      const cl = grid.cosLat[row];
      const local = grid.sheet ? sheetLocal(grid, params, row, column) : landformLocal(params, cl * grid.cosLon[column],
        cl * grid.sinLon[column], grid.sinLat[row], grid.radiusKm);
      if (!local) continue;
      if (params.tool === 'island_outline') {
        const next = islandHeight(params, out[i], local[0], local[1]);
        if (next !== null) out[i] = next;
        continue;
      }
      const [su, sv] = landformJitter(local[0] / (params.widthKm / 2),
        local[1] / (params.heightKm / 2), params.jitter, params.jitterSeed);
      cells.push(i);
      hs.push(out[i]);
      ws.push(weight);
      ss.push(landformSample(params.relief, su, sv));
    }
    if (!cells.length || params.tool !== 'landform') return;
    const next = stampHeights({
      stampBlend: params.stampBlend, deltaM: 1, strength: params.strength,
      stampBaseM: params.stampBaseM == null ? null : params.stampBaseM, keepCoast: false,
    }, hs, ws, ss);
    cells.forEach((i, k) => { out[i] = next[k]; });
  }

  /** One landform or island on a continent tile's own cells
      (world/landform_stamps.paint_cells). `reached` skips cells the map
      does not hold. */
  function paintMeasured(params, lat, lon, z, reached) {
    const out = Float64Array.from(z);
    if (!params || params.missing || !params.nodes.length) return out;
    const planet = params.planetKm;
    const cells = [];
    const hs = [];
    const ws = [];
    const ss = [];
    for (let i = 0; i < out.length; i += 1) {
      if (reached && !reached[i]) continue;
      const local = params.sheet ? chartLocal(params, lat[i], lon[i])
        : landformLocal(params, ...unit(lat[i], lon[i]), planet);
      if (!local) continue;
      if (params.tool === 'island_outline') {
        const next = islandHeight(params, out[i], local[0], local[1]);
        if (next !== null) out[i] = next;
        continue;
      }
      const weight = landformEdge(local[0] / (params.widthKm / 2), local[1] / (params.heightKm / 2));
      if (!(weight > 0)) continue;
      const [su, sv] = landformJitter(local[0] / (params.widthKm / 2),
        local[1] / (params.heightKm / 2), params.jitter, params.jitterSeed);
      cells.push(i);
      hs.push(out[i]);
      ws.push(weight);
      ss.push(landformSample(params.relief, su, sv));
    }
    if (cells.length && params.tool === 'landform') {
      const next = stampHeights({
        stampBlend: params.stampBlend, deltaM: 1, strength: params.strength,
        stampBaseM: params.stampBaseM == null ? null : params.stampBaseM, keepCoast: false,
      }, hs, ws, ss);
      cells.forEach((i, k) => { out[i] = next[k]; });
    }
    return out;
  }

  /* A measured stroke's change, in its place in the list: exactly what the
     rebuild applies there, when the edits before it are the ones it was
     measured after (the editor measures again when they change). */
  function applyMeasured(grid, out, op) {
    const measured = op?.measured || {};
    const shape = Array.isArray(measured.grid) ? measured.grid.map(Number) : [];
    if (shape[0] !== grid.h || shape[1] !== grid.w) return null;
    const cells = measured.cells || [];
    const change = measured.delta_m || [];
    let r0 = Infinity;
    let r1 = -Infinity;
    for (let k = 0; k < cells.length; k += 1) {
      const i = Number(cells[k]);
      if (!(i >= 0 && i < grid.size)) continue;
      out[i] += Number(change[k]) || 0;
      const row = Math.floor(i / grid.w);
      if (row < r0) r0 = row;
      if (row > r1) r1 = row;
    }
    return Number.isFinite(r0) ? [r0, r1] : null;
  }

  /* The World preview uses the same relief and inward falloff as
     world/coast_lasso.py. Finer maps preview their server-measured fold. */
  function applyCoastLasso(grid, out, params, weights, span) {
    const { roughnessKm, baysKm, islandsKm, shelfDepthM, seed } = params;
    const noise = makeNoise(seed);
    const offset = (seed % 997) * 0.013;
    const share = value => {
      const t = clip(value, 0, 1);
      return t * t * (3 - 2 * t);
    };
    for (let i = span[0] * grid.w; i < (span[1] + 1) * grid.w; i += 1) {
      const weight = weights[i], base = out[i];
      if (!(weight > 0) || base >= 650 || base <= -1000) continue;
      const row = Math.floor(i / grid.w), col = i % grid.w;
      const x = grid.cosLat[row] * grid.cosLon[col];
      const y = grid.cosLat[row] * grid.sinLon[col];
      const z = grid.sinLat[row];
      const texture = (km, phase) => noise.fbm(x, y, z, 2, grid.radiusKm / km, 2, 0.5, offset + phase);
      const coast = share(1 - Math.abs(base) / 650);
      let height = base;
      if (roughnessKm > 0 && coast > 0) {
        height += weight * coast * Math.min(420, roughnessKm * 18) * texture(roughnessKm, 0);
      }
      if (baysKm > 0 && coast > 0) {
        const inlets = share((texture(baysKm, 37) + 0.15) / 0.55);
        height -= weight * coast * Math.min(950, baysKm * 50) * inlets;
      }
      if (islandsKm > 0 && base < -25 && base > -700) {
        const offshore = share((-base - 25) / 95) * share((base + 700) / 480);
        const banks = share((texture(islandsKm, 79) - 0.06) / 0.36);
        height += weight * offshore * Math.min(1050, islandsKm * 100) * banks;
      }
      if (shelfDepthM > 0) {
        const depth = -height;
        height += weight * share(depth / 60) * share((1000 - depth) / 580) * (-shelfDepthM - height);
      }
      out[i] = height;
    }
  }

  function applyStroke(grid, out, op) {
    if (MEASURED_TOOLS.includes(op?.tool)) return applyMeasured(grid, out, op);
    const params = strokeParams(op);
    if (!params.nodes.length && !params.whole) return null;
    if (params.tool === 'coast_lasso' && !params.polygon) return null;
    const weights = new Float64Array(grid.size);
    const span = strokeWeights(grid, params, weights, 0, strokeSide(grid, params));
    if (!span) return null;
    if (params.tool === 'coast_lasso') {
      applyCoastLasso(grid, out, params, weights, span);
      return span;
    }
    if (params.tool === 'crater') {
      const { cells, next } = craterChange(grid, params, out, weights, span);
      cells.forEach((i, k) => { out[i] = next[k]; });
      return span;
    }
    if (params.tool === 'stamp') {
      applyStamp(grid, out, params, weights, span);
      return span;
    }
    if (params.tool === 'landform' || params.tool === 'island_outline') {
      applyLandform(grid, out, params, weights, span);
      return span;
    }
    const extras = strokeExtras(grid, params, out);
    const [r0, r1] = span;
    for (let i = r0 * grid.w; i < (r1 + 1) * grid.w; i += 1) {
      const weight = weights[i];
      if (!(weight > 0)) continue;
      const next = strokeCell(grid, params, out[i], weight, i, extras.soft,
        extras.noise, extras.freq, extras.offset);
      if (!Number.isNaN(next)) out[i] = next;
    }
    return span;
  }

  /* ---------------------------------------------------------------------
     Painted woodland (world/sculpt_stroke.py, woodland_from_strokes).

     A forest or clearing moves no ground, so the live terrain alone cannot
     show one. This is the multiplier on `forest_cover` the rebuild will
     hand to the biome classifier, cell for cell, so the Sculptor can draw
     where the trees are asked for while the author is still painting. */

  /** Whether a record is a woodland stroke the rebuild will act on. */
  function isWoodlandStroke(op) {
    return Boolean(op) && op.enabled !== false && op.mode === 'stroke'
      && WOODLAND_TOOLS.includes(op.tool) && op.affect !== 'sea';
  }

  /** What one stroke does to `forest_cover` where it reaches `reach`
      (its weight times its strength). */
  function woodlandFactor(tool, reach) {
    return tool === 'forest'
      ? 1.0 + (FOREST_GAIN - 1.0) * reach
      : 1.0 - (1.0 - CLEARING_FLOOR) * reach;
  }

  /** Multiply one woodland stroke into `field` (Float64Array of ones to
      start). Answers the rows it touched, or null. `weights` may be passed
      in to reuse an allocation; it is cleared over the touched rows. */
  function applyWoodland(grid, field, op, weights = null) {
    if (!isWoodlandStroke(op)) return null;
    const params = strokeParams(op);
    if (!params.nodes.length) return null;
    const scratch = weights || new Float64Array(grid.size);
    const span = strokeWeights(grid, params, scratch, 0, null);
    if (!span) return null;
    const [r0, r1] = span;
    for (let i = r0 * grid.w; i < (r1 + 1) * grid.w; i += 1) {
      const weight = scratch[i];
      if (weight > 0) field[i] *= woodlandFactor(params.tool, weight * params.strength);
      scratch[i] = 0;
    }
    return span;
  }

  /** The per-cell multiplier on `forest_cover` from every enabled forest and
      clearing stroke, in record order, or null when there are none. */
  function woodlandField(grid, operations) {
    let field = null;
    let weights = null;
    for (const op of operations || []) {
      if (!isWoodlandStroke(op)) continue;
      if (!field) {
        field = new Float64Array(grid.size).fill(1);
        weights = new Float64Array(grid.size);
      }
      applyWoodland(grid, field, op, weights);
    }
    return field;
  }

  /* A painted biome (world/biome_author.py). The cell holds the biome
     index, or 255 where the author has not painted. Later strokes win.
     Sea is left alone when `ground` is the height field. */

  function isBiomeStroke(op) {
    return Boolean(op) && op.enabled !== false && op.mode === 'stroke'
      && op.tool === 'biome' && op.affect !== 'sea' && biomeKey(op.biome);
  }

  function applyBiome(grid, field, op, ground = null, weights = null) {
    if (!isBiomeStroke(op)) return null;
    const params = strokeParams(op);
    const index = biomeId(params.biome);
    if (index == null || !params.nodes.length) return null;
    const scratch = weights || new Float64Array(grid.size);
    const span = strokeWeights(grid, params, scratch, 0, null);
    if (!span) return null;
    const [r0, r1] = span;
    for (let i = r0 * grid.w; i < (r1 + 1) * grid.w; i += 1) {
      if (scratch[i] > 0 && (!ground || ground[i] > 0)) field[i] = index;
      scratch[i] = 0;
    }
    return span;
  }

  function biomeField(grid, operations, ground = null) {
    let field = null;
    let weights = null;
    for (const op of operations || []) {
      if (!isBiomeStroke(op)) continue;
      if (!field) {
        field = new Uint8Array(grid.size);
        field.fill(255);
        weights = new Float64Array(grid.size);
      }
      applyBiome(grid, field, op, ground, weights);
    }
    return field;
  }

  /* ---------------------------------------------------------------------
     Drawn ranges (world/range_brush.py). */
  function crestProfile(arcKm, radiusKm, roughness, seed) {
    const first = (seed % 360) * DEG;
    const second = (Math.floor(seed / 7) % 360) * DEG;
    const third = (Math.floor(seed / 31) % 360) * DEG;
    const turn = 2.0 * Math.PI * arcKm;
    const wave = 0.55 * Math.sin(turn / (2.6 * radiusKm) + first)
      + 0.30 * Math.sin(turn / (1.3 * radiusKm) + second)
      + 0.15 * Math.sin(turn / (0.65 * radiusKm) + third);
    return clip(1.0 + roughness * 0.42 * wave, 0.42, 1.45);
  }

  function widthProfile(arcKm, radiusKm, roughness, seed) {
    const shifted = Math.floor(seed / 3) + 17;
    const first = (shifted % 360) * DEG;
    const second = (Math.floor(shifted / 7) % 360) * DEG;
    const turn = 2.0 * Math.PI * arcKm;
    const wave = 0.62 * Math.sin(turn / (3.4 * radiusKm) + first)
      + 0.38 * Math.sin(turn / (1.7 * radiusKm) + second);
    return clip(1.0 + roughness * 0.22 * wave, 0.7, 1.3);
  }

  function rangeNodes(op) {
    return (op.path || []).map(node => ({
      lat: Number(node.lat), lon: Number(node.lon),
      height: node.height_m === null || node.height_m === undefined
        || node.height_m === '' ? null : Number(node.height_m),
    })).filter(node => Number.isFinite(node.lat) && Number.isFinite(node.lon));
  }

  /** Returns {cells: Int32Array, change: Float64Array} for a drawn range. */
  function rangeChange(grid, op) {
    const nodes = rangeNodes(op);
    if (nodes.length < 2) return null;
    const radiusKm = Number(op.radius_km);
    const defaultM = Number(op.delta_m ?? 1500);
    const roughness = clip(Number(op.roughness ?? 0.45) || 0, 0, 1);
    const seed = pathSeed(nodes, op.detail_seed);
    const saddleDepth = 0.12 + 0.28 * roughness;
    const points = grid.sheet ? nodes.map(n => [n.lat, n.lon]) : nodes.map(n => unit(n.lat, n.lon));
    const heights = nodes.map(node => (node.height === null ? defaultM : node.height));
    const spans = [];
    for (let i = 0; i + 1 < points.length; i += 1) {
      if (grid.sheet) {
        const { width_km: w, height_km: h, wraps, wraps_y: wrapY } = grid.sheet;
        spans.push(Math.hypot(near((points[i + 1][1] - points[i][1]) * w / 360, w, wraps),
          near((points[i + 1][0] - points[i][0]) * h / 180, h, wrapY)));
      } else spans.push(Math.acos(clip(dot(points[i], points[i + 1]), -1, 1)) * grid.radiusKm);
    }
    // Widest reach any segment can have: half-width * 1.3 * RANGE_REACH.
    const reach = radiusKm * 1.3 * 2.0 / grid.radiusKm;
    const best = new Map();
    let travelled = 0;
    for (let s = 0; s + 1 < points.length; s += 1) {
      const start = points[s];
      const end = points[s + 1];
      const segmentTravelled = travelled;
      const record = (index, separation, fraction) => {
        const previous = best.get(index);
        if (previous && !(separation < previous.distance)) return;
        const arcKm = segmentTravelled + fraction * spans[s];
        const crest = heights[s] + (heights[s + 1] - heights[s]) * fraction;
        const saddle = 1.0 - saddleDepth * Math.sin(Math.PI * fraction);
        best.set(index, {
          distance: separation,
          amplitude: crest * saddle * crestProfile(arcKm, radiusKm, roughness, seed),
          halfWidth: radiusKm * widthProfile(arcKm, radiusKm, roughness, seed),
        });
      };
      if (grid.sheet) {
        if (!spans[s]) continue;
        visitSheet(grid, start, end, reach * grid.radiusKm, (i, r, c, u, v, dx, dy) => {
          const t = clip((u * dx + v * dy) / (dx * dx + dy * dy), 0, 1);
          record(i, Math.hypot(u - t * dx, v - t * dy), t);
        });
        travelled += spans[s];
        continue;
      }
      const chord = [end[0] - start[0], end[1] - start[1], end[2] - start[2]];
      const chordSq = dot(chord, chord);
      // Python skips a doubled peak without adding its (zero) leg.
      if (chordSq <= 1e-18) continue;
      const startDotChord = dot(start, chord);
      const { points: along, pad } = slerpPoints(start, end, reach * 0.5);
      visitCaps(grid, along.map(toLatLon), reach + pad, (index, row, column) => {
        const cl = grid.cosLat[row];
        const x = cl * grid.cosLon[column];
        const y = cl * grid.sinLon[column];
        const z = grid.sinLat[row];
        const toStart = x * start[0] + y * start[1] + z * start[2];
        const toChord = x * chord[0] + y * chord[1] + z * chord[2];
        const fraction = clip((toChord - startDotChord) / chordSq, 0, 1);
        const length = Math.sqrt(Math.max(1e-18,
          1.0 + 2.0 * fraction * startDotChord + fraction * fraction * chordSq));
        const cosine = clip((toStart + fraction * toChord) / length, -1, 1);
        const separation = Math.acos(cosine) * grid.radiusKm;
        record(index, separation, fraction);
      });
      travelled += spans[s];
    }
    const cells = [];
    const change = [];
    for (const [index, value] of best) {
      if (!(value.distance < value.halfWidth * 2.0)) continue;
      const sigma = value.halfWidth * 0.5;
      cells.push(index);
      change.push(value.amplitude * Math.exp(-0.5 * (value.distance / sigma) ** 2));
    }
    return { cells: Int32Array.from(cells), change: Float64Array.from(change) };
  }

  /* ---------------------------------------------------------------------
     Round and shaped brushes (the body of apply_elevation_nudges). */
  function irregularBoundaryFactor(angle, amount, seed) {
    const phase1 = (seed % 360) * DEG;
    const phase2 = (Math.floor(seed / 7) % 360) * DEG;
    const phase3 = (Math.floor(seed / 31) % 360) * DEG;
    const warp = 0.56 * Math.sin(3.0 * angle + phase1)
      + 0.29 * Math.sin(5.0 * angle + phase2)
      + 0.15 * Math.sin(8.0 * angle + phase3);
    return clip(1.0 + amount * 0.34 * warp, 0.66, 1.34);
  }

  /** The cells of a round/elliptical brush with their distances, using the
      same metric the engine uses for that brush. */
  function brushCells(grid, op) {
    const lat = Number(op.lat ?? 0);
    const lon = Number(op.lon ?? 0);
    const radiusKm = Math.max(10, Number(op.radius_km ?? 200));
    const aspect = clip(Number(op.aspect ?? 1), 1, 8);
    const irregularity = clip(Number(op.irregularity ?? 0), 0, 1);
    const bearing = Number(op.bearing_deg ?? 0) * DEG;
    const r = grid.radiusKm;
    const cells = [];
    const distances = [];
    const limit = radiusKm * 2.0;
    const targetLat = lat * DEG;
    const targetLon = lon * DEG;
    if (grid.sheet) {
      const seed = brushDetailSeed(lat, lon, op.detail_seed);
      const ct = Math.cos(bearing), st = Math.sin(bearing);
      visitSheet(grid, [lat, lon], [lat, lon], limit * 1.34 * aspect, (i, row, col, east, north) => {
        const along = (north * ct + east * st) / aspect;
        const across = -north * st + east * ct;
        let d = Math.hypot(along, across);
        if (irregularity) d /= irregularBoundaryFactor(Math.atan2(across, along), irregularity, seed);
        if (d < limit) { cells.push(i); distances.push(d); }
      });
    } else if (aspect > 1.0 || irregularity > 0.0) {
      const seed = brushDetailSeed(lat, lon, op.detail_seed);
      // No cell of the shape lies further over the ground than this, so the
      // cap around the click holds every cell it can reach.
      const bound = limit * 1.34 * (aspect + 1);
      const cosB = Math.cos(bearing);
      const sinB = Math.sin(bearing);
      const sinT = Math.sin(targetLat);
      const cosT = Math.cos(targetLat);
      const sinL = Math.sin(targetLon);
      const cosL = Math.cos(targetLon);
      visitCaps(grid, [[targetLat, targetLon]], Math.min(Math.PI, bound / r), (index, row, column) => {
        // world.sphere.ground_offsets_km: true distance, true direction.
        const cl = grid.cosLat[row];
        const x = cl * grid.cosLon[column];
        const y = cl * grid.sinLon[column];
        const z = grid.sinLat[row];
        let east = y * cosL - x * sinL;
        let northKm = z * cosT - (x * cosL + y * sinL) * sinT;
        const toward = (x * cosL + y * sinL) * cosT + z * sinT;
        let span = Math.hypot(east, northKm);
        const ground = Math.atan2(span, toward) * r;
        if (span <= 0.0) { span = 1.0; east = 1.0; northKm = 0.0; }
        east *= ground / span;
        northKm *= ground / span;
        const along = northKm * cosB + east * sinB;
        const across = -northKm * sinB + east * cosB;
        const shapedAlong = along / aspect;
        let distance = Math.sqrt(shapedAlong ** 2 + across ** 2);
        if (irregularity > 0.0) {
          const angle = Math.atan2(across, shapedAlong);
          distance = distance / irregularBoundaryFactor(angle, irregularity, seed);
        }
        if (distance < limit) { cells.push(index); distances.push(distance); }
      });
    } else {
      const target = unit(lat, lon);
      visitCaps(grid, [[targetLat, targetLon]], limit / r, (index, row, column) => {
        const cl = grid.cosLat[row];
        const d = clip(cl * grid.cosLon[column] * target[0]
          + cl * grid.sinLon[column] * target[1]
          + grid.sinLat[row] * target[2], -1, 1);
        const distance = Math.acos(d) * r;
        if (distance < limit) { cells.push(index); distances.push(distance); }
      });
    }
    return { cells, distances, radiusKm };
  }

  /* ---------------------------------------------------------------------
     world/crisp_coasts.py: an island built from an outline -- a crisp one,
     a ring or a drawn polygon -- raised inside it from a low shore to the
     summit, the cells touching it outside on the shelf. */
  const ISLAND_ROUND_CORNERS = 96;
  const ISLAND_RING_INNER = 0.5;
  const ISLAND_SHORE_M = 20.0;
  const ISLAND_SHELF_M = -240.0;
  /* An overwriting island (crisp_coasts.overwrites): its margin, the share
     of it over which the cleared ground fades back into the old, and the
     round dome's fade over the last quarter of its footprint. */
  const OVERWRITE_MARGIN_SHARE = 0.25;
  const OVERWRITE_MARGIN_CELLS = 2.0;
  const OVERWRITE_FADE_START = 0.6;
  const DOME_FADE_START = 0.75;

  function islandOverwrites(op) {
    return Boolean(op) && op.mode === 'island' && op.overwrite === true;
  }

  function overwriteGroup(op) {
    return typeof op?.overwrite_group === 'string' && op.overwrite_group ? op.overwrite_group : null;
  }

  /** crisp_coasts.surrounding_sea_m: the median sea cell, or the shelf. */
  function surroundingSeaM(heights) {
    const sea = [];
    for (const value of heights) if (value <= 0) sea.push(value);
    return sea.length ? median(sea) : ISLAND_SHELF_M;
  }

  /** crisp_coasts.overwrite_fade. */
  function overwriteFade(t, start) {
    if (t >= 1) return 0;
    const u = clip((t - start) / (1 - start), 0, 1);
    return 0.5 * (1 + Math.cos(Math.PI * u));
  }

  /** crisp_coasts._clear_margin, in place: old ground outside the outline
      and within the margin standing above the sea round the island comes
      down to it, fading back into the old ground over the margin's outer
      part; `keep` (or null) holds the cells of the island's siblings.
      Returns the row span. */
  function clearIslandMargin(grid, out, op, corners, plane, outline, keep) {
    const radius = Math.max(10, Number(op.radius_km ?? 200));
    const cellKm = Math.PI * grid.radiusKm / grid.h;
    // Drawn ground (crisp_coasts.margin_km): the canvas cleared the old
    // coast at its own scale, so only a few cells round it here.
    const margin = op.ground_drawn === true ? OVERWRITE_MARGIN_CELLS * cellKm
      : Math.max(OVERWRITE_MARGIN_CELLS * cellKm, OVERWRITE_MARGIN_SHARE * radius);
    const reachDeg = margin / (Math.PI * grid.radiusKm / 180);
    const lats = corners.map(c => c[0]);
    const lo = Math.min(...lats) - reachDeg;
    const hi = Math.max(...lats) + reachDeg;
    const vertices = corners.map(([la, lon]) => plane(la, lon));
    const xs = vertices.map(v => v[0]);
    const ys = vertices.map(v => v[1]);
    const x0 = Math.min(...xs) - margin;
    const x1 = Math.max(...xs) + margin;
    const y0 = Math.min(...ys) - margin;
    const y1 = Math.max(...ys) + margin;
    const cells = [];
    const distances = [];
    for (let row = 0; row < grid.h; row += 1) {
      const lat = grid.latDeg[row];
      if (lat < lo || lat > hi) continue;
      for (let col = 0; col < grid.w; col += 1) {
        const i = row * grid.w + col;
        if (outline[i] || (keep && keep[i])) continue;
        const [x, y] = plane(lat, grid.lonDeg[col]);
        if (!(x > x0 && x < x1 && y > y0 && y < y1)) continue;
        let best = Infinity;
        for (let e = 0; e < vertices.length; e += 1) {
          const [ax, ay] = vertices[(e + vertices.length - 1) % vertices.length];
          const [bx, by] = vertices[e];
          const dx = bx - ax;
          const dy = by - ay;
          const length = dx * dx + dy * dy;
          const t = length <= 0 ? 0 : clip(((x - ax) * dx + (y - ay) * dy) / length, 0, 1);
          best = Math.min(best, Math.hypot(x - ax - t * dx, y - ay - t * dy));
        }
        if (best < margin) { cells.push(i); distances.push(best); }
      }
    }
    if (!cells.length) return null;
    const floor = Math.max(surroundingSeaM(cells.map(i => out[i])), ISLAND_SHELF_M);
    let r0 = Infinity;
    let r1 = -Infinity;
    cells.forEach((i, n) => {
      const old = out[i];
      if (old > floor) out[i] = old + (floor - old) * overwriteFade(distances[n] / margin, OVERWRITE_FADE_START);
      const row = Math.floor(i / grid.w);
      if (row < r0) r0 = row;
      if (row > r1) r1 = row;
    });
    return [r0, r1];
  }

  function islandShape(op) {
    const shape = String(op?.shape || 'round');
    return ['round', 'ring', 'polygon'].includes(shape) ? shape : null;
  }

  function isOutlinedIsland(op) {
    if (op?.mode === 'cut_water') return op.shape === 'polygon' && op.crisp === true;
    if (!op || op.mode !== 'island') return false;
    const shape = islandShape(op);
    return Boolean(shape) && (op.crisp === true || shape !== 'round');
  }

  /** The round outline's corners, (east, north) km from its centre. */
  function islandRoundOffsets(op, scale) {
    const radius = Math.max(10, Number(op.radius_km ?? 200));
    const aspect = clip(Number(op.aspect ?? 1), 1, 8);
    const irregularity = clip(Number(op.irregularity ?? 0), 0, 1);
    const bearing = Number(op.bearing_deg ?? 0) * DEG;
    const seed = irregularity > 0
      ? brushDetailSeed(Number(op.lat ?? 0), Number(op.lon ?? 0), op.detail_seed) : 0;
    const out = [];
    for (let k = 0; k < ISLAND_ROUND_CORNERS; k += 1) {
      const angle = k * (2 * Math.PI / ISLAND_ROUND_CORNERS);
      let reach = radius * scale;
      if (irregularity > 0) reach *= irregularBoundaryFactor(angle, irregularity, seed);
      const along = reach * Math.cos(angle) * aspect;
      const across = reach * Math.sin(angle);
      out.push([along * Math.sin(bearing) + across * Math.cos(bearing),
        along * Math.cos(bearing) - across * Math.sin(bearing)]);
    }
    return out;
  }

  /** Places (east, north) km from a point on the ground, as {lat, lon}. */
  function islandDestination(lat, lon, offsets, radiusKm) {
    const phi = lat * DEG;
    return offsets.map(([east, north]) => {
      const distance = Math.hypot(east, north) / radiusKm;
      const azimuth = Math.atan2(east, north);
      const sinLat = clip(Math.sin(phi) * Math.cos(distance)
        + Math.cos(phi) * Math.sin(distance) * Math.cos(azimuth), -1, 1);
      const outLon = lon * DEG + Math.atan2(Math.sin(azimuth) * Math.sin(distance) * Math.cos(phi),
        Math.cos(distance) - Math.sin(phi) * sinLat);
      const degrees = outLon / DEG;
      return { lat: Math.asin(sinLat) / DEG, lon: (((degrees + 180) % 360) + 360) % 360 - 180 };
    });
  }

  /** The island's outline (crisp_coasts.loops): [{points, land}], land
      inside the first, a ring's lagoon second. */
  function islandOutlines(op, radiusKm) {
    const shape = islandShape(op);
    if (!shape) return [];
    if (shape === 'polygon') {
      return polygonCorners(op.polygon) ? [{ points: op.polygon, land: op.mode !== 'cut_water' }] : [];
    }
    const lat = Number(op.lat ?? 0);
    const lon = Number(op.lon ?? 0);
    const out = [{ points: islandDestination(lat, lon, islandRoundOffsets(op, 1), radiusKm), land: true }];
    if (shape === 'ring') {
      const share = clip(Number(op.inner_share ?? ISLAND_RING_INNER), 0.2, 0.85);
      out.push({ points: islandDestination(lat, lon, islandRoundOffsets(op, share), radiusKm), land: false });
    }
    return out;
  }

  /** ``mask`` and every cell touching it: columns wrap, rows stop. */
  function grownMask(grid, mask) {
    const out = Uint8Array.from(mask);
    for (let i = 0; i < grid.size; i += 1) {
      if (!mask[i]) continue;
      const row = Math.floor(i / grid.w);
      const col = i - row * grid.w;
      for (let dy = -1; dy <= 1; dy += 1) {
        const r = clip(row + dy, 0, grid.h - 1);
        for (let dx = -1; dx <= 1; dx += 1) {
          out[r * grid.w + ((col + dx + grid.w) % grid.w)] = 1;
        }
      }
    }
    return out;
  }

  /** crisp_coasts.apply, in place. An overwriting island spares the cells
      of `keep` (its siblings', or null) and marks its own in `raised`. */
  function applyOutlinedIsland(grid, out, op, keep = null, raised = null) {
    const loops = islandOutlines(op, grid.radiusKm).map(loop => ({
      corners: polygonCorners(loop.points), cells: polygonCells(grid, loop.points), land: loop.land }));
    if (!loops.length || !loops[0].corners) return null;
    const replace = islandOverwrites(op);
    const summit = Math.max(50.0, Math.abs(Number(op.delta_m ?? 1500)));
    const inside = new Uint8Array(grid.size);
    for (const i of loops[0].cells) inside[i] = 1;
    if (op.mode === 'cut_water') {
      const nearOutside = grownMask(grid, Uint8Array.from(inside, value => value ? 0 : 1));
      const nearInside = op.surrounding_land === true ? grownMask(grid, inside) : null;
      let first = grid.h;
      let last = -1;
      for (let i = 0; i < grid.size; i += 1) {
        if (inside[i] && nearOutside[i]) out[i] = Math.min(out[i], ISLAND_SHELF_M);
        else if (!inside[i] && nearInside?.[i]) out[i] = Math.max(out[i], ISLAND_SHORE_M);
        else continue;
        const row = Math.floor(i / grid.w);
        first = Math.min(first, row);
        last = Math.max(last, row);
      }
      return last >= first ? [first, last] : null;
    }
    const outline = replace ? Uint8Array.from(inside) : null;
    let lagoon = null;
    if (loops[1]) {
      lagoon = new Uint8Array(grid.size);
      for (const i of loops[1].cells) { lagoon[i] = 1; inside[i] = 0; }
    }
    // Distances on a plane at the outline's centre, longitude scaled by its
    // latitude (crisp_coasts._plane).
    const corners = loops[0].corners;
    const lats = corners.map(c => c[0]);
    const lons = corners.map(c => c[1]);
    const centreLat = (Math.min(...lats) + Math.max(...lats)) / 2;
    const centreLon = (Math.min(...lons) + Math.max(...lons)) / 2;
    const k = Math.PI * grid.radiusKm / 180;
    const cosC = Math.cos(centreLat * DEG);
    const plane = (lat, lon) => [((((lon - centreLon + 180) % 360) + 360) % 360 - 180) * cosC * k,
      (lat - centreLat) * k];
    let r0 = Infinity;
    let r1 = -Infinity;
    if (replace) {
      // Overwrite (crisp_coasts.apply): the margin is cleared first; it
      // lies outside the outline, so the island's own cells are untouched.
      const span = clearIslandMargin(grid, out, op, corners, plane, outline, keep);
      if (span) { r0 = span[0]; r1 = span[1]; }
    }
    const edges = loops.filter(loop => loop.corners).map(loop => loop.corners.map(([la, lo]) => plane(la, lo)));
    const cells = [];
    const distances = [];
    // Drawn ground (crisp_coasts.ground_drawn): only the cells along the
    // inside of the edge are made land; the drawing's own ground is kept.
    const drawn = op.ground_drawn === true;
    const rim = drawn ? grownMask(grid, Uint8Array.from(inside, value => (value ? 0 : 1))) : null;
    for (let i = 0; i < grid.size; i += 1) {
      if (!inside[i]) continue;
      if (drawn) {
        if (rim[i]) out[i] = Math.max(out[i], ISLAND_SHORE_M);
        const row = Math.floor(i / grid.w);
        if (row < r0) r0 = row;
        if (row > r1) r1 = row;
        continue;
      }
      const row = Math.floor(i / grid.w);
      const [x, y] = plane(grid.latDeg[row], grid.lonDeg[i - row * grid.w]);
      let best = Infinity;
      for (const vertices of edges) {
        for (let e = 0; e < vertices.length; e += 1) {
          const [x0, y0] = vertices[(e + vertices.length - 1) % vertices.length];
          const [x1, y1] = vertices[e];
          const dx = x1 - x0;
          const dy = y1 - y0;
          const length = dx * dx + dy * dy;
          const t = length <= 0 ? 0 : clip(((x - x0) * dx + (y - y0) * dy) / length, 0, 1);
          best = Math.min(best, Math.hypot(x - x0 - t * dx, y - y0 - t * dy));
        }
      }
      cells.push(i);
      distances.push(best);
      if (row < r0) r0 = row;
      if (row > r1) r1 = row;
    }
    const furthest = Math.max(1e-6, ...distances);
    cells.forEach((i, n) => {
      const share = clip(distances[n] / furthest, 0, 1);
      const height = ISLAND_SHORE_M + (summit - ISLAND_SHORE_M) * (1 - (1 - share) ** 2);
      out[i] = replace ? height : Math.max(out[i], height);
    });
    if (replace) {
      // A lagoon drawn over old land is a lagoon: water on the shelf.
      if (lagoon) {
        for (let i = 0; i < grid.size; i += 1) if (lagoon[i]) out[i] = Math.min(out[i], ISLAND_SHELF_M);
      }
      if (raised) for (let i = 0; i < grid.size; i += 1) if (inside[i]) raised[i] = 1;
    }
    const shelf = grownMask(grid, inside);
    if (lagoon) {
      const open = new Uint8Array(grid.size);
      for (let i = 0; i < grid.size; i += 1) open[i] = lagoon[i] ? 0 : 1;
      const shore = grownMask(grid, open);
      for (let i = 0; i < grid.size; i += 1) if (lagoon[i] && shore[i]) shelf[i] = 1;
    }
    // Drawn ground with sea all round (crisp_coasts.apply): the cells beside
    // the line are sea, on the shelf, where the import read land.
    const openSea = drawn && op.open_sea === true;
    for (let i = 0; i < grid.size; i += 1) {
      if (!shelf[i] || inside[i]) continue;
      out[i] = openSea ? ISLAND_SHELF_M : Math.max(out[i], ISLAND_SHELF_M);
      const row = Math.floor(i / grid.w);
      if (row < r0) r0 = row;
      if (row > r1) r1 = row;
    }
    return Number.isFinite(r0) ? [r0, r1] : null;
  }

  function applyBrush(grid, out, op) {
    const mode = String(op.mode || 'delta');
    const { cells, distances, radiusKm } = brushCells(grid, op);
    if (!cells.length) return null;
    const deltaM = Number(op.delta_m ?? 1500);
    const strength = clip(Number(op.strength ?? 0.7), 0.05, 1);
    const sigma = radiusKm * 0.5;
    const n = cells.length;
    const weight = new Float64Array(n);
    let r0 = Infinity;
    let r1 = -Infinity;
    for (let k = 0; k < n; k += 1) {
      weight[k] = Math.exp(-0.5 * (distances[k] / sigma) ** 2);
      const row = Math.floor(cells[k] / grid.w);
      if (row < r0) r0 = row;
      if (row > r1) r1 = row;
    }
    if (mode === 'smooth') {
      const passes = Math.max(1, Math.min(12, Math.round(radiusKm / Math.max(grid.dlatKm, 1.0))));
      const softened = smoothPasses(grid, out, passes, 0.45);
      for (let k = 0; k < n; k += 1) {
        const alpha = clip(weight[k] * strength, 0, 1);
        const i = cells[k];
        out[i] = out[i] * (1.0 - alpha) + softened[i] * alpha;
      }
    } else if (mode === 'flatten' || mode === 'coast') {
      const values = cells.map(i => out[i]);
      const target = op.target_m !== undefined && op.target_m !== null
        ? Number(op.target_m) : (mode === 'coast' ? 0.0 : median(values));
      for (let k = 0; k < n; k += 1) {
        const alpha = clip(weight[k] * strength, 0, 1);
        const i = cells[k];
        out[i] = out[i] * (1.0 - alpha) + target * alpha;
      }
    } else if (mode === 'basin') {
      const amount = Math.abs(deltaM);
      for (let k = 0; k < n; k += 1) {
        const i = cells[k];
        out[i] -= weight[k] * amount * strength;
        const rim = Math.exp(-0.5 * ((distances[k] / radiusKm - 1.0) / 0.20) ** 2);
        out[i] += rim * amount * strength * 0.22;
      }
    } else if (mode === 'plateau') {
      const target = op.target_m !== undefined && op.target_m !== null
        ? Number(op.target_m)
        : percentile(cells.map(i => out[i]), 62) + Math.abs(deltaM) * 0.55;
      for (let k = 0; k < n; k += 1) {
        const i = cells[k];
        const raised = Math.max(out[i], target);
        const alpha = clip(weight[k] * strength, 0, 1);
        out[i] = out[i] * (1.0 - alpha) + raised * alpha;
      }
    } else if (mode === 'island' && islandOverwrites(op)) {
      // Overwrite (crisp_coasts.overwrite_dome): the land the dome stands
      // for exactly; old ground below its coast brought down to its shelf,
      // fading into the old ground over the footprint's last quarter.
      const summit = Math.max(50.0, Math.abs(deltaM));
      const shelf = ISLAND_SHELF_M;
      const target = Float64Array.from(weight, value => shelf + (summit - shelf) * value);
      const below = [];
      for (let k = 0; k < n; k += 1) if (!(target[k] > 0)) below.push(out[cells[k]]);
      const seaM = surroundingSeaM(below);
      for (let k = 0; k < n; k += 1) {
        const i = cells[k];
        if (target[k] > 0) {
          out[i] = target[k];
          continue;
        }
        const floor = Math.max(target[k], seaM);
        const old = out[i];
        out[i] = old > floor
          ? old + (floor - old) * overwriteFade(distances[k] / (2 * radiusKm), DOME_FADE_START)
          : Math.max(old, target[k]);
      }
    } else if (mode === 'island') {
      const summit = Math.max(50.0, Math.abs(deltaM));
      const shelf = -240.0;
      for (let k = 0; k < n; k += 1) {
        const i = cells[k];
        out[i] = Math.max(out[i], shelf + (summit - shelf) * weight[k]);
      }
    } else if (mode === 'roughen') {
      const seed = brushDetailSeed(Number(op.lat ?? 0), Number(op.lon ?? 0), op.detail_seed);
      const wavelength = Math.max(radiusKm * 0.22, grid.dlatKm * 2.5);
      const frequency = clip(2.0 * Math.PI * grid.radiusKm / wavelength, 8.0, 180.0);
      const noise = makeNoise(seed);
      for (let k = 0; k < n; k += 1) {
        const i = cells[k];
        const row = Math.floor(i / grid.w);
        const column = i - row * grid.w;
        const cl = grid.cosLat[row];
        const texture = noise.fbm(cl * grid.cosLon[column], cl * grid.sinLon[column],
          grid.sinLat[row], 4, frequency, 2.05, 0.52, seed % 997);
        out[i] += texture * Math.abs(deltaM) * weight[k] * strength;
      }
    } else {
      for (let k = 0; k < n; k += 1) out[cells[k]] += weight[k] * deltaM;
    }
    return [r0, r1];
  }

  /* ---------------------------------------------------------------------
     Exact feature footprints (world/terrain_footprint.decode_mask). */
  function decodeFootprint(grid, value) {
    if (!value || value.encoding !== 'row_spans_v1') return null;
    const sw = Math.trunc(Number(value.width));
    const sh = Math.trunc(Number(value.height));
    if (!(sw > 0 && sh > 0)) return null;
    const mask = new Uint8Array(grid.size);
    for (const span of value.spans || []) {
      const [row, start, end] = span.map(Number);
      const y0 = Math.floor(row * grid.h / sh);
      const y1 = Math.ceil((row + 1) * grid.h / sh);
      const x0 = Math.floor(start * grid.w / sw);
      const x1 = Math.ceil(end * grid.w / sw);
      for (let y = y0; y < Math.max(y0 + 1, y1) && y < grid.h; y += 1) {
        for (let x = x0; x < Math.max(x0 + 1, x1) && x < grid.w; x += 1) {
          mask[y * grid.w + x] = 1;
        }
      }
    }
    return mask;
  }

  /* A stroke painted on a continent map (world/continent_sculpt.py
     apply_fold): each world cell its fold names changes by the stroke's
     mean over its fine cells. Folded on another grid, the stroke itself is
     painted instead. Returns the touched row span or null. */
  function applyFold(grid, out, op) {
    const fold = op?.fold || {};
    const shape = Array.isArray(fold.grid) ? fold.grid.map(Number) : [];
    if (shape[0] !== grid.h || shape[1] !== grid.w) {
      // A region island's move has no stroke to paint on another grid
      // (continent_sculpt.apply_fold).
      return op.tool === 'move_island' ? null : applyStroke(grid, out, { ...op, mode: 'stroke' });
    }
    const cells = fold.cells || [];
    const change = fold.delta_m || [];
    let r0 = Infinity;
    let r1 = -Infinity;
    for (let k = 0; k < cells.length; k += 1) {
      const i = Number(cells[k]);
      if (!(i >= 0 && i < grid.w * grid.h)) continue;
      out[i] += Number(change[k]) || 0;
      const row = Math.floor(i / grid.w);
      if (row < r0) r0 = row;
      if (row > r1) r1 = row;
    }
    return Number.isFinite(r0) ? [r0, r1] : null;
  }

  function applyFootprint(grid, out, op) {
    const mask = decodeFootprint(grid, op.footprint);
    if (!mask) return null;
    const mode = String(op.mode);
    const strength = clip(Number(op.strength ?? 0.7), 0.05, 1);
    const radiusKm = Math.max(10, Number(op.radius_km ?? 200));
    const softened = mode === 'footprint_smooth'
      ? smoothKm(grid, out, Math.max(10, Number(op.smoothing_km ?? radiusKm * 0.35)))
      : null;
    let r0 = Infinity;
    let r1 = -Infinity;
    for (let i = 0; i < grid.size; i += 1) {
      if (!mask[i]) continue;
      const row = Math.floor(i / grid.w);
      if (row < r0) r0 = row;
      if (row > r1) r1 = row;
      if (mode === 'footprint_target') {
        out[i] = out[i] * (1.0 - strength) + Number(op.target_m ?? 0) * strength;
      } else if (mode === 'footprint_delta') {
        let changed = out[i] + Number(op.delta_m ?? 1500) * strength;
        if (op.floor_m !== undefined && op.floor_m !== null) changed = Math.max(changed, Number(op.floor_m));
        if (op.ceiling_m !== undefined && op.ceiling_m !== null) changed = Math.min(changed, Number(op.ceiling_m));
        out[i] = changed;
      } else if (softened) {
        out[i] = out[i] * (1.0 - strength) + softened[i] * strength;
      }
    }
    return Number.isFinite(r0) ? [r0, r1] : null;
  }

  /* ---------------------------------------------------------------------
     Protected areas. */
  /* A drawn kept area: its corners as [lat, lon], longitudes unwrapped from
     the first, or null when it is not a shape (mirrors protection_polygon
     in world/terrain_protection.py). */
  function polygonCorners(points, limit = 200) {
    if (!Array.isArray(points) || points.length < 3 || points.length > limit) return null;
    const corners = [];
    for (const point of points) {
      const lat = Number(point && point.lat);
      const lon = Number(point && point.lon);
      if (!Number.isFinite(lat) || !Number.isFinite(lon)
        || lat < -90 || lat > 90 || lon < -180 || lon > 180) return null;
      corners.push([lat, lon]);
    }
    const out = [corners[0]];
    for (const [lat, lon] of corners.slice(1)) {
      let step = lon - out[out.length - 1][1];
      while (step > 180) step -= 360;
      while (step < -180) step += 360;
      out.push([lat, out[out.length - 1][1] + step]);
    }
    let closing = corners[0][1] - out[out.length - 1][1];
    while (closing > 180) closing -= 360;
    while (closing < -180) closing += 360;
    if (Math.abs(out[out.length - 1][1] + closing - out[0][1]) > 1e-9) return null;
    return out;
  }

  function lowerBound(values, target) {
    let low = 0;
    let high = values.length;
    while (low < high) {
      const mid = (low + high) >> 1;
      if (values[mid] < target) low = mid + 1; else high = mid;
    }
    return low;
  }

  /* Cells whose centres are inside the shape, by the even-odd rule, row by
     row; the same arithmetic as polygon_mask, so both keep the same cells. */
  function polygonCells(grid, points, limit = 200) {
    const corners = polygonCorners(points, limit);
    const cells = [];
    if (!corners) return cells;
    const count = corners.length;
    let low = Infinity;
    let high = -Infinity;
    for (const [lat] of corners) { low = Math.min(low, lat); high = Math.max(high, lat); }
    for (let row = 0; row < grid.h; row += 1) {
      const y = grid.latDeg[row];
      if (y < low || y > high) continue;
      const crossings = [];
      for (let i = 0, j = count - 1; i < count; j = i, i += 1) {
        const [yi, xi] = corners[i];
        const [yj, xj] = corners[j];
        if ((yi > y) !== (yj > y)) crossings.push((xj - xi) * (y - yi) / (yj - yi) + xi);
      }
      crossings.sort((a, b) => a - b);
      const inside = new Set();
      for (let k = 0; k + 1 < crossings.length; k += 2) {
        const firstTurn = Math.ceil((crossings[k] - grid.lonDeg[grid.w - 1]) / 360);
        const lastTurn = Math.floor((crossings[k + 1] - grid.lonDeg[0]) / 360);
        for (let winding = firstTurn; winding <= lastTurn; winding++) {
          const turn = 360 * winding;
          const last = lowerBound(grid.lonDeg, crossings[k + 1] - turn);
          for (let c = lowerBound(grid.lonDeg, crossings[k] - turn); c < last; c += 1) inside.add(c);
        }
      }
      for (const c of [...inside].sort((a, b) => a - b)) cells.push(row * grid.w + c);
    }
    return cells;
  }

  function capCells(grid, op) {
    // A selected feature's exact kept footprint, such as a kept river's
    // valley (sculpt_protection_mask in world/terrain_protection.py).
    if (op.footprint != null) {
      const mask = decodeFootprint(grid, op.footprint);
      const cells = [];
      if (mask) for (let i = 0; i < grid.size; i += 1) if (mask[i]) cells.push(i);
      return cells;
    }
    if (op.polygon != null) return polygonCells(grid, op.polygon);
    const lat = Number(op.lat);
    const lon = Number(op.lon);
    const radius = Number(op.radius_km);
    const cells = [];
    if (![lat, lon, radius].every(Number.isFinite)) return cells;
    if (grid.sheet) {
      visitSheet(grid, [lat, lon], [lat, lon], radius, (index, r, c, x, y) => {
        if (Math.hypot(x, y) <= radius) cells.push(index);
      });
      return cells;
    }
    const centre = unit(lat, lon);
    visitCaps(grid, [[lat * DEG, lon * DEG]], radius / grid.radiusKm, (index, row, column) => {
      const cl = grid.cosLat[row];
      const d = clip(cl * grid.cosLon[column] * centre[0]
        + cl * grid.sinLon[column] * centre[1] + grid.sinLat[row] * centre[2], -1, 1);
      if (Math.acos(d) * grid.radiusKm <= radius) cells.push(index);
    });
    return cells;
  }

  /* ---------------------------------------------------------------------
     world/flat_land.level_land: every land cell levelled to a plain that
     rises from the shore to the chosen height about 800 km inland, keeping
     2% of the relief it replaces so water still drains. Sea is untouched. */
  const LEVEL_SHORE_M = 10.0;
  const LEVEL_REACH_KM = 800.0;
  const LEVEL_TRACE = 0.02;
  const LEVEL_DEFAULT_M = 200.0;

  function levelHeight(op) {
    const raw = op?.target_m;
    const value = Number(raw === undefined || raw === null ? LEVEL_DEFAULT_M : raw);
    if (!Number.isFinite(value) || value < 20 || value > 3000) {
      throw new Error(t('Levelled land stands 20 to 3000 m above the sea'));
    }
    return value;
  }

  /* world/terrain_import.coast_distance_cells: steps from the nearest water
     through land, four neighbours, wrapping east-west but not over a pole;
     water reads 0 and land past the cap reads the cap. */
  function coastDistance(grid, land, limit) {
    const { w, h } = grid;
    const distance = new Int32Array(w * h);
    let frontier = [];
    for (let i = 0; i < w * h; i += 1) {
      if (!land[i]) continue;
      distance[i] = limit;
      const row = Math.floor(i / w);
      const col = i - row * w;
      if (!land[row * w + (col + 1) % w] || !land[row * w + (col + w - 1) % w]
          || (row > 0 && !land[i - w]) || (row < h - 1 && !land[i + w])) {
        frontier.push(i);
      }
    }
    for (const i of frontier) distance[i] = 1;
    let step = 1;
    while (frontier.length && step < limit - 1) {
      const next = [];
      for (const i of frontier) {
        const row = Math.floor(i / w);
        const col = i - row * w;
        const around = [row * w + (col + 1) % w, row * w + (col + w - 1) % w];
        if (row > 0) around.push(i - w);
        if (row < h - 1) around.push(i + w);
        for (const j of around) {
          if (land[j] && distance[j] === limit) {
            distance[j] = step + 1;
            next.push(j);
          }
        }
      }
      frontier = next;
      step += 1;
    }
    return distance;
  }

  function levelLand(grid, out, op) {
    const height = levelHeight(op);
    const land = new Uint8Array(grid.size);
    let any = false;
    for (let i = 0; i < grid.size; i += 1) {
      if (out[i] > 0.0) { land[i] = 1; any = true; }
    }
    if (!any) return null;
    const cellKm = Math.PI * grid.radiusKm / grid.h;
    const limit = Math.ceil(LEVEL_REACH_KM / cellKm) + 2;
    const distance = coastDistance(grid, land, limit);
    for (let i = 0; i < grid.size; i += 1) {
      if (!land[i]) continue;
      const reach = clip((distance[i] - 1) * cellKm / LEVEL_REACH_KM, 0.0, 1.0);
      const rise = reach * reach * (3.0 - 2.0 * reach);
      out[i] = (LEVEL_SHORE_M + (height - LEVEL_SHORE_M) * rise) + LEVEL_TRACE * out[i];
    }
    return [0, grid.h - 1];
  }

  function enabled(op) { return op && op.enabled !== false; }

  /* ---------------------------------------------------------------------
     world/built_islands.py: a built island is a hard-edged filled polygon
     set to its height, held there by the preserved terrain from then on. */
  const BUILT_DEFAULT_M = 4.0;
  const BUILT_MIN_M = 1.0;
  const BUILT_MAX_M = 120.0;

  function isBuiltIsland(op) {
    return Boolean(op) && op.mode === 'built_island';
  }

  function builtIslandHeight(op) {
    const raw = op?.height_m;
    const value = Number(raw === undefined || raw === null ? BUILT_DEFAULT_M : raw);
    if (!Number.isFinite(value) || value < BUILT_MIN_M || value > BUILT_MAX_M) {
      throw new Error(t('A built island stands {min} to {max} m above the sea', { min: BUILT_MIN_M, max: BUILT_MAX_M }));
    }
    return value;
  }

  /** The stroke a built island compiles to (built_islands.ground_stroke). */
  function builtIslandStroke(op) {
    return {
      mode: 'stroke', tool: 'flatten', fill: 'polygon', polygon_falloff: 'hard',
      affect: 'all', path: (op.polygon || []).map(point => ({ lat: point.lat, lon: point.lon })),
      target_m: builtIslandHeight(op), strength: 1, hardness: 1, radius_km: 5,
    };
  }

  /* ---------------------------------------------------------------------
     world/island_moves.py: a landmass picked up and set down elsewhere on
     the sphere by one rotation, so it keeps its shape and its true size.
     The old site sinks to the floor round it; the new one reads the old
     site's ground through the inverse rotation. Same arithmetic, step for
     step, as the rebuild (tests/test_sculpt_engine_parity.py). */
  const MOVE_MAX_CORNERS = 400;
  const MOVE_SHELF_KM = 120.0;
  const MOVE_MIN_SHELF = 2;
  const MOVE_MAX_SHELF = 12;
  const MOVE_FRINGE = 2;
  const MOVE_RING = 128;
  const MOVE_FILL_CEILING_M = -10.0;
  const MOVE_EMPTY_FLOOR_M = -200.0;

  function isIslandMove(op) {
    return Boolean(op) && op.mode === 'island_move';
  }

  function cross(a, b) {
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  }

  function rodrigues(axis, cosT, sinT) {
    const [x, y, z] = axis;
    const one = 1.0 - cosT;
    return [
      [cosT + x * x * one, x * y * one - z * sinT, x * z * one + y * sinT],
      [y * x * one + z * sinT, cosT + y * y * one, y * z * one - x * sinT],
      [z * x * one - y * sinT, z * y * one + x * sinT, cosT + z * z * one],
    ];
  }

  function matMul(a, b) {
    const out = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
    for (let i = 0; i < 3; i += 1) {
      for (let j = 0; j < 3; j += 1) {
        out[i][j] = a[i][0] * b[0][j] + a[i][1] * b[1][j] + a[i][2] * b[2][j];
      }
    }
    return out;
  }

  /** The rotation carrying `source` to `target` along their great circle,
      then turning `turnDeg` clockwise on the map about `target`. */
  function moveRotation(source, target, turnDeg = 0) {
    const s = unit(source.lat, source.lon);
    const t = unit(target.lat, target.lon);
    const axis = cross(s, t);
    const sinT = Math.sqrt(dot(axis, axis));
    const cosT = clip(dot(s, t), -1.0, 1.0);
    let carry;
    if (sinT > 1e-12) {
      carry = rodrigues(axis.map(v => v / sinT), cosT, sinT);
    } else if (cosT > 0.0) {
      carry = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
    } else {
      // Antipodal: any great circle through both will do; this one is fixed.
      let other = cross(s, [0.0, 0.0, 1.0]);
      if (dot(other, other) < 1e-18) other = cross(s, [1.0, 0.0, 0.0]);
      const length = Math.sqrt(dot(other, other));
      carry = rodrigues(other.map(v => v / length), -1.0, 0.0);
    }
    const angle = -(Number(turnDeg) || 0) * DEG;
    return matMul(rodrigues(t, Math.cos(angle), Math.sin(angle)), carry);
  }

  /** Where a moved-island record carries points: its rotation, or for a
      landmass that reaches all the way round the world (`wraps`) a shift
      in latitude and longitude (island_moves.Placement). */
  function moveOf(record) {
    if (record && record.wraps) {
      return { shiftDeg: [Number(record.target.lat) - Number(record.source.lat),
        Number(record.target.lon) - Number(record.source.lon)] };
    }
    return moveRotation(record.source, record.target, record.rotation_deg || 0);
  }

  function wrapLon(lon) {
    return lon - 360 * Math.floor((lon + 180) / 360);
  }

  /** A point carried by the rotation (or taken back, with `inverse`). */
  function movePoint(matrix, lat, lon, inverse = false) {
    if (matrix.shiftDeg) {
      const sign = inverse ? -1 : 1;
      return { lat: clip(lat + sign * matrix.shiftDeg[0], -90, 90),
        lon: wrapLon(lon + sign * matrix.shiftDeg[1]) };
    }
    const v = unit(lat, lon);
    const p = [0, 0, 0];
    for (let j = 0; j < 3; j += 1) {
      p[j] = inverse
        ? v[0] * matrix[0][j] + v[1] * matrix[1][j] + v[2] * matrix[2][j]
        : matrix[j][0] * v[0] + matrix[j][1] * v[1] + matrix[j][2] * v[2];
    }
    return { lat: Math.asin(clip(p[2], -1, 1)) * (180 / Math.PI),
      lon: Math.atan2(p[1], p[0]) * (180 / Math.PI) };
  }

  function islandMoveParams(op) {
    if (!isIslandMove(op)) return null;
    const point = raw => {
      const lat = Number(raw && raw.lat);
      const lon = Number(raw && raw.lon);
      return Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90
        && Math.abs(lon) <= 180 ? { lat, lon } : null;
    };
    const source = point(op.source);
    const target = point(op.target);
    const turn = Number(op.rotation_deg || 0);
    if (!source || !target || !Number.isFinite(turn)
        || !polygonCorners(op.polygon, MOVE_MAX_CORNERS)) return null;
    if (op.wraps && turn) return null;
    return { source, target, turn, wraps: Boolean(op.wraps) };
  }

  /* world/sea_basins.py INLAND_SEA_MIN_AREA_KM2: an enclosed basin this
     large stays sea; smaller water the ocean does not reach is land. */
  const INLAND_SEA_MIN_AREA_KM2 = 90000.0;

  /** Which water is sea on ``field``, by the rule the rebuild draws land
      with (world/sea_basins.land_mask): ground at or under the datum is sea
      only where the ocean reaches it -- the largest body on the
      surface-water graph (eight neighbours, longitude wrapping, the poles
      folded, world/surface_topology.py) -- or where it lies in an enclosed
      basin as large as an inland sea. Per cell: 0 above the datum, 1 sea,
      2 land below the datum. ``scratch`` reuses buffers between floods. */
  function seaWater(grid, field, scratch = {}) {
    const { w, h, size } = grid;
    if (!(scratch.label?.length === size)) {
      scratch.label = new Int32Array(size);
      scratch.stack = new Int32Array(size);
    }
    const { label, stack } = scratch;
    label.fill(-1);
    const half = Math.trunc(w / 2);
    // Across a pole a row meets itself half a turn round; at an odd width
    // the reciprocal graph has a fourth such neighbour.
    const polar = [-half - 1, -half, -half + 1, ...(w % 2 ? [half - 1] : [])];
    const areas = [];
    for (let seed = 0; seed < size; seed += 1) {
      if (label[seed] !== -1 || field[seed] > 0) continue;
      const body = areas.length;
      let area = 0;
      let top = 0;
      label[seed] = body;
      stack[top++] = seed;
      while (top) {
        const i = stack[--top];
        const r = (i / w) | 0;
        const c = i - r * w;
        area += grid.cellAreaKm2[r];
        for (let dr = -1; dr <= 1; dr += 1) {
          const rr = r + dr;
          if (rr < 0 || rr >= h) {
            for (const offset of polar) {
              const j = r * w + ((c + offset) % w + w) % w;
              if (label[j] === -1 && !(field[j] > 0)) { label[j] = body; stack[top++] = j; }
            }
            continue;
          }
          for (let dc = -1; dc <= 1; dc += 1) {
            if (!dr && !dc) continue;
            const cc = c + dc;
            const j = rr * w + (cc < 0 ? cc + w : cc >= w ? cc - w : cc);
            if (label[j] === -1 && !(field[j] > 0)) { label[j] = body; stack[top++] = j; }
          }
        }
      }
      areas.push(area);
    }
    // The ocean is the largest body whatever its size; equal areas keep the
    // first found, as world/sea_basins.water_components numbers them.
    let ocean = -1;
    for (let k = 0; k < areas.length; k += 1) if (ocean < 0 || areas[k] > areas[ocean]) ocean = k;
    const sea = areas.map((area, k) => k === ocean || area >= INLAND_SEA_MIN_AREA_KM2);
    const out = new Uint8Array(size);
    for (let i = 0; i < size; i += 1) {
      const body = label[i];
      if (body >= 0) out[i] = sea[body] ? 1 : 2;
    }
    return out;
  }

  function shelfCells(grid) {
    const cells = Math.floor(MOVE_SHELF_KM / grid.dlatKm + 0.5);
    return Math.min(MOVE_MAX_SHELF, Math.max(MOVE_MIN_SHELF, cells));
  }

  /* The eight neighbours of each cell in `cells` that `accept` takes and
     `mark` does not hold yet; they are marked. Longitude wraps, the poles
     do not. */
  function growCells(grid, cells, accept, mark) {
    const { w, h } = grid;
    const added = [];
    for (const i of cells) {
      const row = (i / w) | 0;
      const col = i - row * w;
      for (let dr = -1; dr <= 1; dr += 1) {
        const r = row + dr;
        if (r < 0 || r >= h) continue;
        for (let dc = -1; dc <= 1; dc += 1) {
          const j = r * w + ((col + dc + w) % w);
          if (mark[j] || !accept(j)) continue;
          mark[j] = 1;
          added.push(j);
        }
      }
    }
    return added;
  }

  /** The world's land on ``field`` (island_moves._land): ground above the
      datum and every hollow below it the sea does not reach (seaWater). */
  function landOf(grid, field) {
    const water = seaWater(grid, field);
    const land = new Uint8Array(grid.size);
    for (let i = 0; i < grid.size; i += 1) land[i] = water[i] === 1 ? 0 : 1;
    return land;
  }

  /** island_moves.footprint: the island's weight (1 on it, fading over its
      shelf), whether each cell has any of it, those cells ascending, and the
      land it was read on (``land``: landOf ``field``, worked out if not given). */
  function islandFootprint(grid, field, polygon, land = null, selection = null) {
    land = land || landOf(grid, field);
    const region = new Uint8Array(grid.size);
    let frontier = selection ? [] : polygonCells(grid, polygon, MOVE_MAX_CORNERS);
    if (selection && selection.width === grid.w && selection.height === grid.h) {
      for (const [start, count] of selection.runs) {
        if (start < 0 || start + count > grid.size) continue;
        for (let i = start; i < start + count; ++i) region[i] = land[i];
      }
    }
    for (const i of frontier) region[i] = 1;
    for (let step = 0; !selection && step < MOVE_FRINGE; step += 1) {
      const added = growCells(grid, frontier, j => land[j] === 1, region);
      if (!added.length) break;
      frontier = added;
    }
    const steps = shelfCells(grid);
    const reached = Uint8Array.from(region);
    const level = new Int32Array(grid.size);
    frontier = [];
    for (let i = 0; i < grid.size; i += 1) if (region[i]) frontier.push(i);
    for (let k = 1; k <= steps; k += 1) {
      const added = growCells(grid, frontier, j => land[j] === 0, reached);
      if (!added.length) break;
      for (const j of added) level[j] = k;
      frontier = added;
    }
    const weight = new Float64Array(grid.size);
    const cells = [];
    for (let i = 0; i < grid.size; i += 1) {
      if (!reached[i]) continue;
      cells.push(i);
      if (region[i]) {
        weight[i] = 1.0;
      } else {
        const s = 1.0 - level[i] / (steps + 1);
        weight[i] = s * s * (3.0 - 2.0 * s);
      }
    }
    return { weight, reached, cells, land };
  }

  function cellXyz(grid, i) {
    const row = (i / grid.w) | 0;
    const col = i - row * grid.w;
    return [grid.cosLat[row] * grid.cosLon[col], grid.cosLat[row] * grid.sinLon[col],
      grid.sinLat[row]];
  }

  /** island_moves.apply, in place; returns the touched row span or null.
      ``ride``, when given, is told the island's share of each cell and
      each cell its land landed on with the cell it came from. */
  function applyIslandMove(grid, out, op, ride = null) {
    const params = islandMoveParams(op);
    if (!params) return null;
    const before = Float64Array.from(out);
    const { weight, reached, cells, land } = islandFootprint(grid, before, op.polygon, null, op.family_selection);
    if (!cells.length) return null;
    // The old site: the floor round it, interpolated from the sea outside.
    const ring = growCells(grid, cells, j => land[j] === 0, Uint8Array.from(reached))
      .sort((a, b) => a - b);
    const count = ring.length;
    const samples = Math.min(count, MOVE_RING);
    const ringXyz = [];
    const ringZ = [];
    for (let k = 0; k < samples; k += 1) {
      const i = ring[Math.floor((k * count) / samples)];
      ringXyz.push(cellXyz(grid, i));
      ringZ.push(before[i]);
    }
    let r0 = Infinity;
    let r1 = -Infinity;
    for (const i of cells) {
      let floor = MOVE_EMPTY_FLOOR_M;
      if (samples) {
        const here = cellXyz(grid, i);
        let top = 0;
        let bottom = 0;
        for (let k = 0; k < samples; k += 1) {
          const a = here[0] - ringXyz[k][0];
          const b = here[1] - ringXyz[k][1];
          const c = here[2] - ringXyz[k][2];
          const share = 1.0 / (a ** 2 + b ** 2 + c ** 2 + 1e-12);
          top += share * ringZ[k];
          bottom += share;
        }
        floor = Math.min(top / bottom, MOVE_FILL_CEILING_M);
      }
      out[i] = before[i] + weight[i] * (floor - before[i]);
      const row = (i / grid.w) | 0;
      if (row < r0) r0 = row;
      if (row > r1) r1 = row;
    }
    // The new site, through the inverse rotation: the island's land stands
    // whole, its shelf fades into the floor already there.
    // A landmass round the world reads it through the shift back instead.
    const { w, h } = grid;
    const wraps = params.wraps;
    const dLat = params.target.lat - params.source.lat;
    const dLon = params.target.lon - params.source.lon;
    const matrix = wraps ? null : moveRotation(params.source, params.target, params.turn);
    const s = unit(params.source.lat, params.source.lon);
    const t = unit(params.target.lat, params.target.lon);
    let reach = Math.PI;
    let cap = -Infinity;
    if (!wraps) {
      let lowest = Infinity;
      for (const i of cells) lowest = Math.min(lowest, dot(cellXyz(grid, i), s));
      reach = Math.acos(clip(lowest, -1.0, 1.0)) + 2.0 * Math.PI / grid.h;
      cap = Math.cos(Math.min(Math.PI, reach));
    }
    const targetLat = params.target.lat * DEG;
    const corners = [0, 0, 0, 0];
    const ks = [0, 0, 0, 0];
    for (let row = 0; row < h; row += 1) {
      if (wraps) {
        const back = grid.latDeg[row] - dLat;
        if (back < -90.0 || back > 90.0) continue;
      } else if (Math.abs(grid.lat[row] - targetLat) > reach + 1e-9) {
        continue;
      }
      for (let col = 0; col < w; col += 1) {
        let lat;
        let lon;
        if (wraps) {
          lat = grid.latDeg[row] - dLat;
          lon = grid.lonDeg[col] - dLon;
        } else {
          const x = grid.cosLat[row] * grid.cosLon[col];
          const y = grid.cosLat[row] * grid.sinLon[col];
          const z = grid.sinLat[row];
          if (x * t[0] + y * t[1] + z * t[2] < cap) continue;
          const px = x * matrix[0][0] + y * matrix[1][0] + z * matrix[2][0];
          const py = x * matrix[0][1] + y * matrix[1][1] + z * matrix[2][1];
          const pz = x * matrix[0][2] + y * matrix[1][2] + z * matrix[2][2];
          lat = Math.asin(clip(pz, -1.0, 1.0)) * (180.0 / Math.PI);
          lon = Math.atan2(py, px) * (180.0 / Math.PI);
        }
        const fr = (90.0 - lat) / 180.0 * h - 0.5;
        const fc = (lon + 180.0) / 360.0 * w - 0.5;
        const rf = Math.floor(fr);
        const tr = fr - rf;
        const cf = Math.floor(fc);
        const tc = fc - cf;
        const ra = clip(rf, 0, h - 1);
        const rb = clip(rf + 1, 0, h - 1);
        const ca = ((cf % w) + w) % w;
        const cb = (((cf + 1) % w) + w) % w;
        corners[0] = ra * w + ca;
        corners[1] = ra * w + cb;
        corners[2] = rb * w + ca;
        corners[3] = rb * w + cb;
        ks[0] = (1.0 - tr) * (1.0 - tc);
        ks[1] = (1.0 - tr) * tc;
        ks[2] = tr * (1.0 - tc);
        ks[3] = tr * tc;
        let share = 0;
        let landWeight = 0;
        let landSum = 0;
        let restSum = 0;
        for (let k = 0; k < 4; k += 1) {
          const j = corners[k];
          share += ks[k] * weight[j];
          if (reached[j] && land[j] === 1) {
            landWeight += ks[k];
            landSum += ks[k] * before[j];
          } else {
            restSum += ks[k] * before[j];
          }
        }
        if (!(share > 0.0)) continue;
        const onLand = landWeight >= 0.5;
        const ground = onLand ? landSum / landWeight : restSum / (1.0 - landWeight);
        const rise = onLand ? 1.0 : share;
        const i = row * w + col;
        if (op.family_selection && land[i] && !reached[i]) continue;
        const sample = op.family_selection && !onLand ? Math.min(0, ground) : ground;
        out[i] += rise * Math.max(0.0, sample - out[i]);
        if (row < r0) r0 = row;
        if (row > r1) r1 = row;
        if (ride && onLand) {
          let source = -1;
          let most = -1;
          for (let k = 0; k < 4; k += 1) {
            const j = corners[k];
            const pull = reached[j] && land[j] === 1 ? ks[k] : 0.0;
            if (pull > most) {
              most = pull;
              source = j;
            }
          }
          if (weight[source] >= 1.0) {
            ride.cells.push(i);
            ride.sources.push(source);
          }
        }
      }
    }
    if (ride) ride.weight = weight;
    return [r0, r1];
  }

  /* Held ground on a moved island goes with it (island_moves._ride): the old
     site lets go of the kept and built cells on the island, and the cells its
     land landed on hold them at the height it set down there. */
  function rideIsland(sequence, out, ride) {
    const { weight, cells, sources } = ride;
    if (!weight) return;
    const carry = (index, values) => {
      const held = new Map();
      for (let k = 0; k < index.length; k += 1) held.set(index[k], values[k]);
      const riding = cells.filter((_cell, k) => held.has(sources[k]));
      for (const i of [...held.keys()]) if (weight[i] >= 1.0) held.delete(i);
      for (const i of riding) held.set(i, out[i]);
      return held;
    };
    const kept = carry(sequence.protectedIndex, sequence.protectedValues);
    sequence.protectedIndex = [...kept.keys()];
    sequence.protectedValues = [...kept.values()];
    sequence.protectedSet = new Set(kept.keys());
    const preserved = carry(sequence.preserveIndex, sequence.preserveValues);
    const order = [...preserved.keys()].sort((a, b) => a - b);
    sequence.preserveIndex = Int32Array.from(order);
    sequence.preserveValues = Float64Array.from(order, i => preserved.get(i));
  }

  /* The Move island tool's pick: the landmass under a point and an outline
     one cell out from its coast, in latitude and longitude, so the record
     holds through a rebuild and a change of resolution. */
  const MOVE_OUTLINE_CORNERS = 360;

  function cellIndexAt(grid, lat, lon) {
    const row = clip(Math.floor((90 - lat) / 180 * grid.h), 0, grid.h - 1);
    const column = ((Math.floor((lon + 180) / 360 * grid.w) % grid.w) + grid.w) % grid.w;
    return row * grid.w + column;
  }

  /** Whether a point lies inside an outline (island_moves.inside). */
  function insideOutline(polygon, lat, lon) {
    const corners = polygonCorners(polygon, MOVE_MAX_CORNERS);
    if (!corners) return false;
    const longitudes = corners.map(point => point[1]);
    const firstTurn = Math.ceil((Math.min(...longitudes) - lon) / 360);
    const lastTurn = Math.floor((Math.max(...longitudes) - lon) / 360);
    for (let winding = firstTurn; winding <= lastTurn; winding++) {
      const x = lon + 360 * winding;
      let hit = false;
      for (let i = 0, j = corners.length - 1; i < corners.length; j = i, i += 1) {
        const [yi, xi] = corners[i];
        const [yj, xj] = corners[j];
        if ((yi > lat) !== (yj > lat) && x < (xj - xi) * (lat - yi) / (yj - yi) + xi) hit = !hit;
      }
      if (hit) return true;
    }
    return false;
  }

  /* Douglas-Peucker on an open run of [x, y] points, ends kept. */
  function simplifyRun(points, tolerance) {
    if (points.length < 3) return points.slice();
    const [ax, ay] = points[0];
    const [bx, by] = points[points.length - 1];
    const length = Math.hypot(bx - ax, by - ay) || 1e-12;
    let worst = -1;
    let index = 0;
    for (let k = 1; k < points.length - 1; k += 1) {
      const [px, py] = points[k];
      const away = Math.abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / length;
      if (away > worst) { worst = away; index = k; }
    }
    if (worst <= tolerance) return [points[0], points[points.length - 1]];
    const left = simplifyRun(points.slice(0, index + 1), tolerance);
    const right = simplifyRun(points.slice(index), tolerance);
    return left.slice(0, -1).concat(right);
  }

  function simplifyLoop(points, limit) {
    let far = 0;
    let best = -1;
    for (let k = 1; k < points.length; k += 1) {
      const away = Math.hypot(points[k][0] - points[0][0], points[k][1] - points[0][1]);
      if (away > best) { best = away; far = k; }
    }
    let tolerance = 0.5;
    let loop = points;
    while (loop.length > limit && tolerance < 1e6) {
      const one = simplifyRun(points.slice(0, far + 1), tolerance);
      const two = simplifyRun(points.slice(far).concat([points[0]]), tolerance);
      loop = one.slice(0, -1).concat(two.slice(0, -1));
      tolerance *= 1.5;
    }
    return loop;
  }

  /** The outline of cells that reach all the way round the world (every
      column holds some of `grown`), as region_island_moves._band_outline
      traces it: the cell-edge loop round their north side from the map's
      west edge to its east (a row of cell edges along the pole where they
      reach it), then the loop round their south side back, as [x, row]
      corners with x from 0 to the width; null when they are not one band. */
  function bandOutline(grid, grown, limit) {
    const { w, h } = grid;
    const at = (row, x) => row >= 0 && row < h && grown[row * w + (((x % w) + w) % w)] === 1;
    const next = new Map();
    const add = (r0, x0, r1, x1, dx) => {
      const key = r0 * w + (((x0 % w) + w) % w);
      if (!next.has(key)) next.set(key, []);
      next.get(key).push([r1 * w + (((x1 % w) + w) % w), dx]);
    };
    for (let row = 0; row < h; row += 1) {
      for (let x = 0; x < w; x += 1) {
        if (!at(row, x)) continue;
        if (!at(row - 1, x)) add(row, x, row, x + 1, 1);
        if (!at(row, x + 1)) add(row, x + 1, row + 1, x + 1, 0);
        if (!at(row + 1, x)) add(row + 1, x + 1, row + 1, x, -1);
        if (!at(row, x - 1)) add(row + 1, x, row, x, 0);
      }
    }
    const bands = [];
    for (const first of [...next.keys()]) {
      while (next.get(first)?.length) {
        const loop = [first];
        const steps = [];
        let [vertex, dx] = next.get(first).pop();
        steps.push(dx);
        while (vertex !== first) {
          loop.push(vertex);
          const out = next.get(vertex);
          if (!out || !out.length) break;
          [vertex, dx] = out.pop();
          steps.push(dx);
        }
        const net = steps.reduce((sum, step) => sum + step, 0);
        if (Math.abs(net) === w) bands.push([loop, steps]);
      }
    }
    if (bands.length !== 2) return null;
    const run = (loop, steps) => {
      const start = loop.findIndex(key => key % w === 0);
      const keys = loop.slice(start).concat(loop.slice(0, start));
      const moves = steps.slice(start).concat(steps.slice(0, start));
      let x = 0;
      let points = [];
      for (let k = 0; k < keys.length; k += 1) {
        points.push([x, Math.floor(keys[k] / w)]);
        x += moves[k];
      }
      points.push([x, Math.floor(keys[0] / w)]);
      if (x < 0) points = points.map(([px, py]) => [px + w, py]);
      return points;
    };
    const meanRow = points => points.reduce((sum, point) => sum + point[1], 0) / points.length;
    let [north, south] = bands.map(([loop, steps]) => run(loop, steps))
      .sort((a, b) => meanRow(a) - meanRow(b));
    if (north[0][0] !== 0) north = north.reverse();
    if (south[0][0] === 0) south = south.reverse();
    const corners = points => points.filter((point, k) => k === 0 || k === points.length - 1
      || (point[0] - points[k - 1][0]) * (points[k + 1][1] - point[1])
        !== (point[1] - points[k - 1][1]) * (points[k + 1][0] - point[0]));
    north = corners(north);
    south = corners(south);
    let tolerance = 0.5;
    let one = north;
    let two = south;
    while (one.length + two.length > limit && tolerance < 1e6) {
      one = simplifyRun(north, tolerance);
      two = simplifyRun(south, tolerance);
      tolerance *= 1.5;
    }
    // No two corners a quarter of the world apart, or more: an outline read
    // corner to corner takes the shorter way round between them, and along
    // a pole the band's edge is one straight run.
    const dense = points => {
      const out = [points[0]];
      for (const [x, r] of points.slice(1)) {
        const [px, pr] = out[out.length - 1];
        const pieces = Math.max(1, Math.ceil((Math.abs(x - px) * 4) / w));
        for (let k = 1; k < pieces; k += 1) {
          out.push([px + ((x - px) * k) / pieces, pr + ((r - pr) * k) / pieces]);
        }
        out.push([x, r]);
      }
      return out;
    };
    return dense(one).concat(dense(two));
  }

  /** Cells that every column holds some of but that do not close round the
      world, laid out flat as they join (four-connected, columns wrapping)
      from the first of them: { cells, width, offset } on a strip `width`
      columns wide whose column 0 is the world's column `offset` (mod its
      width); null when the cells close around the world.
      As region_island_moves._open_strip lays it. */
  function openStrip(grid, grown) {
    const { w, h } = grid;
    const first = grown.indexOf(1);
    if (first < 0) return null;
    const placed = new Int32Array(grid.size).fill(-2147483648);
    placed[first] = first % w;
    const queue = [first];
    let low = first % w;
    let high = low;
    for (let k = 0; k < queue.length; k += 1) {
      const i = queue[k];
      const row = (i / w) | 0;
      const x = placed[i];
      for (const [dr, dx] of [[-1, 0], [1, 0], [0, 1], [0, -1]]) {
        const r = row + dr;
        if (r < 0 || r >= h) continue;
        const j = r * w + ((((x + dx) % w) + w) % w);
        if (grown[j] !== 1) continue;
        if (placed[j] === -2147483648) {
          placed[j] = x + dx;
          low = Math.min(low, x + dx);
          high = Math.max(high, x + dx);
          queue.push(j);
        } else if (placed[j] !== x + dx) {
          return null;
        }
      }
    }
    const width = high - low + 1;
    const cells = new Set(queue.map(i => Math.floor(i / w) * width + placed[i] - low));
    return { cells, width, offset: low };
  }

  /** An open strip's outline (`points`, [x, row] on a strip `width` wide on
      a world `w` wide) started at the corner nearest its middle and with
      no two corners a quarter of the world apart, or more: read corner to
      corner it takes the shorter way round between them, and its parts lie
      within half the strip of its first corner. */
  function openStripLoop(points, width, w) {
    let start = 0;
    for (let k = 1; k < points.length; k += 1) {
      if (Math.abs(points[k][0] - width / 2) < Math.abs(points[start][0] - width / 2)) start = k;
    }
    const loop = points.slice(start).concat(points.slice(0, start));
    const out = [];
    for (let k = 0; k < loop.length; k += 1) {
      const [x, r] = loop[k];
      const [nx, nr] = loop[(k + 1) % loop.length];
      out.push([x, r]);
      const pieces = Math.max(1, Math.ceil((Math.abs(nx - x) * 4) / w));
      for (let j = 1; j < pieces; j += 1) {
        out.push([x + ((nx - x) * j) / pieces, r + ((nr - r) * j) / pieces]);
      }
    }
    return out;
  }

  /* The authored islands' own cells go with a move (island_moves.apply); one
     detached from its chain has none where it lands. */
  function carryTags(tags, ride, op) {
    if (!ride.weight) return;
    const carried = ride.sources.map(source => tags[source]);
    for (let i = 0; i < tags.length; i += 1) if (ride.weight[i] >= 1) tags[i] = 0;
    if (!op.family_selection?.detach) ride.cells.forEach((cell, k) => { tags[cell] = carried[k]; });
  }

  /** The authored islands standing on the ground a list of edits makes, an
      archipelago's of that list included, as rows of world/island_families.py
      Family.built; ``families`` are the ones the saved ground has. */
  function islandFamilies(grid, elevation, operations, families = []) {
    const members = [null];
    const tags = new Int32Array(grid.size);
    for (const member of families) {
      for (const [start, count] of member.runs) tags.fill(members.length, start, start + count);
      members.push(member);
    }
    const list = (operations || []).filter(enabled);
    const out = Float64Array.from(elevation);
    const sequence = createSequence(grid, elevation, list);
    sequence.tags = tags;
    restoreProtection(sequence, out);
    for (const op of list) {
      if (op.mode !== 'archipelago' || !op.group_id) {
        applyOperation(sequence, out, op);
        continue;
      }
      // Each island owns the sea it raised, the first of two where they meet.
      const { islands } = archGenerate(op, grid.radiusKm, Math.PI * grid.radiusKm / grid.h);
      const ground = Float64Array.from(out);
      const wet = Uint8Array.from(ground, value => (value <= 0 ? 1 : 0));
      islands.forEach((island, index) => {
        applyOutlinedIsland(grid, ground, island);
        for (let i = 0; i < grid.size; i += 1) {
          if (wet[i] && ground[i] > 0) { tags[i] = members.length; wet[i] = 0; }
        }
        members.push({ id: `${op.group_id}:${index + 1}`, group: op.group_id });
      });
      applyOperation(sequence, out, op);
    }
    const land = landOf(grid, out);
    const joined = new Set();
    const runs = members.map(() => []);
    const group = tag => members[tag]?.group || '';
    for (let i = 0; i < grid.size; i += 1) {
      if (!land[i]) continue;
      const row = Math.floor(i / grid.w);
      const col = i - row * grid.w;
      const mine = tags[i];
      if (mine) {
        const last = runs[mine].at(-1);
        if (last && last[0] + last[1] === i) last[1] += 1;
        else runs[mine].push([i, 1]);
      }
      const east = (col + 1) % grid.w;
      const near = [row * grid.w + east];
      if (row + 1 < grid.h) {
        for (const c of [(col + grid.w - 1) % grid.w, col, east]) near.push((row + 1) * grid.w + c);
      }
      for (const j of near) {
        if (land[j] && tags[j] !== mine && group(tags[j]) !== group(mine)) { joined.add(mine); joined.add(tags[j]); }
      }
    }
    return members.slice(1).map((member, k) => ({ id: member.id, group: member.group, runs: runs[k + 1],
      status: member.status === 'unknown' ? 'unknown'
        : !runs[k + 1].length ? 'submerged' : joined.has(k + 1) ? 'joined' : 'present' }));
  }

  /** The outline of every island in a chain's saved cells (a move's
      ``family_selection``): one closed loop each, one cell out from its
      coast. Read from the cells alone, so a move already applied, whose old
      place is sea now, is outlined as well. */
  function selectionOutlines(grid, selection) {
    if (!selection || selection.width !== grid.w || selection.height !== grid.h) return [];
    const land = new Uint8Array(grid.size);
    for (const [start, count] of selection.runs) land.fill(1, start, start + count);
    const outlines = [];
    for (const [start, count] of selection.runs) {
      for (let i = start; i < start + count; i += 1) {
        if (!land[i]) continue;
        const row = Math.floor(i / grid.w);
        const trace = traceLandmass(grid, null, grid.latDeg[row], grid.lonDeg[i - row * grid.w], land);
        for (const cell of trace.cells) land[cell] = 0;
        if (trace.outline) outlines.push(trace.outline);
      }
    }
    return outlines;
  }

  /** Whether a move takes the point (at its old place) along: a chain's by
      its own cells, as island_moves._Move.on_source reads them. */
  function moveHolds(op, lat, lon) {
    const chosen = op.family_selection;
    if (!chosen) return insideOutline(op.polygon, lat, lon);
    const cell = cellIndexAt({ w: chosen.width, h: chosen.height }, lat, lon);
    return chosen.runs.some(([start, count]) => start <= cell && cell < start + count);
  }

  /** The landmass under (lat, lon): its cells (four-connected land, as
      world/analysis.label_components joins them), its area, its centre on
      the sphere and its outline; or { error: 'sea' | 'wraps' }. A landmass
      that reaches all the way round the world is traced as a band
      (`wraps`), its middle on its mean latitude where it was picked up.
      Land is landOf ``field`` (``land``, when given): a dry hollow below
      the datum belongs to the land round it. */
  function traceLandmass(grid, field, lat, lon, land = null) {
    const { w, h } = grid;
    const start = cellIndexAt(grid, lat, lon);
    land = land || landOf(grid, field);
    if (!land[start]) return { error: 'sea' };
    const inside = new Uint8Array(grid.size);
    const cells = [start];
    inside[start] = 1;
    for (let k = 0; k < cells.length; k += 1) {
      const i = cells[k];
      const row = (i / w) | 0;
      const col = i - row * w;
      const around = [row > 0 ? i - w : -1, row < h - 1 ? i + w : -1,
        row * w + ((col + 1) % w), row * w + ((col - 1 + w) % w)];
      for (const j of around) {
        if (j >= 0 && !inside[j] && land[j]) { inside[j] = 1; cells.push(j); }
      }
    }
    let area = 0;
    const sum = [0, 0, 0];
    for (const i of cells) {
      const a = grid.cellAreaKm2[(i / w) | 0];
      const v = cellXyz(grid, i);
      area += a;
      sum[0] += a * v[0];
      sum[1] += a * v[1];
      sum[2] += a * v[2];
    }
    const norm = Math.sqrt(dot(sum, sum)) || 1;
    const centre = { lat: Math.asin(clip(sum[2] / norm, -1, 1)) * (180 / Math.PI),
      lon: Math.atan2(sum[1], sum[0]) * (180 / Math.PI) };
    // One cell out, so every coast cell is well inside the outline.
    const grown = Uint8Array.from(inside);
    growCells(grid, cells, () => true, grown);
    const used = new Uint8Array(w);
    for (let i = 0; i < grid.size; i += 1) if (grown[i]) used[i % w] = 1;
    const empty = used.indexOf(0);
    const band = empty < 0 ? bandOutline(grid, grown, MOVE_OUTLINE_CORNERS) : null;
    // Every column holds some of it, but it may not close round the world:
    // then it is laid out flat as its cells join, and outlined as any
    // island is.
    const strip = empty < 0 && !band ? openStrip(grid, grown) : null;
    if (empty < 0 && !band && !strip) return { error: 'wraps', cells, areaKm2: area, centre };
    if (band) {
      let latSum = 0;
      for (const i of cells) latSum += grid.cellAreaKm2[(i / w) | 0] * grid.latDeg[(i / w) | 0];
      const middle = { lat: latSum / Math.max(area, 1e-12), lon: grid.lonDeg[start % w] };
      const roundBand = value => Math.round(value * 10000) / 10000;
      const outline = band.map(([x, row]) => ({
        lat: roundBand(clip(90 - (row * 180) / h, -90, 90)),
        lon: roundBand(-180 + (x * 360) / w) }));
      return { cells, areaKm2: area, centre: middle, outline, wraps: true };
    }
    // Columns counted from the one after an empty column: nothing crosses
    // the edge of that strip, so the outline is one plain loop.
    const shift = strip ? strip.offset : empty + 1;
    const width = strip ? strip.width : w;
    const at = strip
      ? (row, x) => row >= 0 && row < h && x >= 0 && x < width && strip.cells.has(row * width + x)
      : (row, x) => row >= 0 && row < h && x >= 0 && x < w
        && grown[row * w + ((x + shift) % w)] === 1;
    const stride = width + 1;
    const next = new Map();
    const add = (r0, x0, r1, x1) => {
      const key = r0 * stride + x0;
      if (!next.has(key)) next.set(key, []);
      next.get(key).push(r1 * stride + x1);
    };
    const addEdges = (row, x) => {
      if (!at(row - 1, x)) add(row, x, row, x + 1);
      if (!at(row, x + 1)) add(row, x + 1, row + 1, x + 1);
      if (!at(row + 1, x)) add(row + 1, x + 1, row + 1, x);
      if (!at(row, x - 1)) add(row + 1, x, row, x);
    };
    if (strip) {
      for (const key of [...strip.cells].sort((a, b) => a - b)) {
        addEdges(Math.floor(key / width), key % width);
      }
    } else {
      for (let row = 0; row < h; row += 1) {
        for (let x = 0; x < width; x += 1) if (at(row, x)) addEdges(row, x);
      }
    }
    // Chain the cell edges into loops; the outer coast is the largest one
    // going round the right way (a lake inside goes round the other way).
    let outer = null;
    let outerArea = 0;
    for (const first of [...next.keys()]) {
      while (next.get(first)?.length) {
        const loop = [first];
        let vertex = next.get(first).pop();
        while (vertex !== first) {
          loop.push(vertex);
          const out = next.get(vertex);
          if (!out || !out.length) break;
          vertex = out.pop();
        }
        let twice = 0;
        for (let k = 0; k < loop.length; k += 1) {
          const a = loop[k];
          const b = loop[(k + 1) % loop.length];
          twice += (a % stride) * Math.floor(b / stride) - (b % stride) * Math.floor(a / stride);
        }
        if (twice > outerArea) { outerArea = twice; outer = loop; }
      }
    }
    if (!outer) return { error: 'sea' };
    // Corners only, then fewer of them on a long coast.
    let points = outer.map(key => [key % stride, Math.floor(key / stride)]);
    points = points.filter((point, k) => {
      const before = points[(k - 1 + points.length) % points.length];
      const after = points[(k + 1) % points.length];
      return (point[0] - before[0]) * (after[1] - point[1])
        !== (point[1] - before[1]) * (after[0] - point[0]);
    });
    if (points.length > MOVE_OUTLINE_CORNERS) points = simplifyLoop(points, MOVE_OUTLINE_CORNERS);
    if (strip) points = openStripLoop(points, width, w);
    const round = value => Math.round(value * 10000) / 10000;
    const outline = points.map(([x, row]) => {
      const lonDeg = -180 + ((x + shift) * 360) / w;
      return { lat: round(clip(90 - (row * 180) / h, -90, 90)),
        lon: round(lonDeg - 360 * Math.floor((lonDeg + 180) / 360)) };
    });
    return { cells, areaKm2: area, centre, outline };
  }

  /* ---------------------------------------------------------------------
     The Archipelago brush (world/archipelago.py): one record produces a
     seeded family of ordinary Island outlines, then joins their shelves. */
  const ARCH_FOLLOWS = ['arc', 'line', 'cluster'];
  const ARCH_LOOKS = ['volcanic', 'skerries', 'atolls', 'fragments'];
  const ARCH_ALIASES = {
    volcanic_arc: 'volcanic', 'volcanic-arc': 'volcanic',
    drowned: 'skerries', drowned_coast: 'skerries', skerry: 'skerries',
    atoll: 'atolls', coral: 'atolls',
    fragment: 'fragments', continental: 'fragments',
  };
  const ARCH_DEFAULTS = {
    volcanic: { count: 7, min: 60, max: 180, shelf: 0.55 },
    skerries: { count: 20, min: 24, max: 60, shelf: 0.7 },
    atolls: { count: 10, min: 32, max: 80, shelf: 0.7 },
    fragments: { count: 6, min: 70, max: 200, shelf: 0.45 },
  };
  const archHash = (seed, i, k) => stampHash(i, k, seed);
  function archKm(lat1, lon1, lat2, lon2, radiusKm) {
    const p1 = lat1 * DEG, p2 = lat2 * DEG;
    const dp = p2 - p1, dl = (lon2 - lon1) * DEG;
    const a = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
    return 2 * radiusKm * Math.asin(Math.sqrt(Math.min(1, Math.max(0, a))));
  }
  function archDestination(lat, lon, east, north, radiusKm) {
    const phi = lat * DEG, distance = Math.hypot(east, north) / radiusKm;
    const azimuth = Math.atan2(east, north);
    const sinLat = clip(Math.sin(phi) * Math.cos(distance)
      + Math.cos(phi) * Math.sin(distance) * Math.cos(azimuth), -1, 1);
    const outLat = Math.asin(sinLat);
    const outLon = lon * DEG + Math.atan2(Math.sin(azimuth) * Math.sin(distance) * Math.cos(phi),
      Math.cos(distance) - Math.sin(phi) * sinLat);
    return [outLat / DEG, (((outLon / DEG + 180) % 360) + 360) % 360 - 180];
  }
  function archAlong(a, b, t) {
    const lat1 = a[0], lon1 = a[1], lat2 = b[0], lon2 = b[1];
    let step = lon2 - lon1;
    while (step > 180) step -= 360;
    while (step < -180) step += 360;
    const lon = lon1 + step * t;
    return [lat1 + (lat2 - lat1) * t, (((lon + 180) % 360) + 360) % 360 - 180];
  }
  function archPathSample(points, t, radiusKm) {
    if (points.length === 1) return points[0];
    const lengths = [];
    let total = 0;
    for (let i = 0; i + 1 < points.length; i += 1) {
      const d = archKm(points[i][0], points[i][1], points[i + 1][0], points[i + 1][1], radiusKm);
      lengths.push(d); total += d;
    }
    if (total <= 1e-9) return archAlong(points[0], points[points.length - 1], t);
    let aim = Math.max(0, Math.min(1, t)) * total;
    for (let i = 0; i < lengths.length; i += 1) {
      if (aim <= lengths[i] || i === lengths.length - 1) {
        return archAlong(points[i], points[i + 1], lengths[i] > 1e-9 ? aim / lengths[i] : 0);
      }
      aim -= lengths[i];
    }
    return points[points.length - 1];
  }
  function archCentroid(points) {
    const lat = points.reduce((sum, p) => sum + p[0], 0) / points.length;
    const first = points[0][1], lons = [];
    for (const p of points) {
      let step = p[1] - first;
      while (step > 180) step -= 360;
      while (step < -180) step += 360;
      lons.push(first + step);
    }
    let lon = lons.reduce((sum, value) => sum + value, 0) / lons.length;
    lon = ((((lon + 180) % 360) + 360) % 360) - 180;
    return [lat, lon];
  }
  function archipelagoParams(op) {
    const raw = op && op.polygon != null ? op.polygon : (op && (op.path ?? op.points));
    if (!Array.isArray(raw) || !raw.length) throw new Error(t('An archipelago needs a stroke path or painted area'));
    const points = raw.map(point => {
      const lat = Number(point?.lat), lon = Number(point?.lon);
      if (!Number.isFinite(lat) || lat < -90 || lat > 90 || !Number.isFinite(lon) || lon < -180 || lon > 180) {
        throw new Error(t('An archipelago point must lie at latitude -90 to 90 and longitude -180 to 180'));
      }
      return [lat, lon];
    });
    let look = String(op.look ?? op.origin_look ?? op.origin ?? 'volcanic').trim().toLowerCase().replace(/ /g, '_');
    look = ARCH_ALIASES[look] || look;
    if (!ARCH_LOOKS.includes(look)) throw new Error(t('An archipelago origin look is volcanic, skerries, atolls or fragments'));
    const defaults = ARCH_DEFAULTS[look];
    const follow = String(op.follow ?? 'arc').trim().toLowerCase();
    if (!ARCH_FOLLOWS.includes(follow)) throw new Error(t('An archipelago follows the stroke as an arc, line or cluster'));
    const density = numberIn(op.density, 0.5, 0, 1);
    const count = op.count == null ? Math.max(1, Math.round(4 + 12 * density))
      : Math.round(Number(op.count));
    if (!(count >= 1 && count <= 80)) throw new Error(t('An archipelago has 1 to 80 islands'));
    const low = numberIn(op.min_size_km ?? op.size_min_km, defaults.min, 4, 800);
    const high = numberIn(op.max_size_km ?? op.size_max_km, defaults.max, 4, 800);
    if (high < low) throw new Error(t('An archipelago largest island cannot be smaller than its smallest'));
    const spacing = numberIn(op.spacing, 1, 0.1, 4);
    const shelfAmount = numberIn(op.shelf_amount ?? op.shelf, defaults.shelf, 0, 1);
    const shelfM = op.shelf_m == null
      ? -(80 + 300 * (1 - shelfAmount)) * (shelfAmount > 0 ? 1 : 0)
      : -numberIn(op.shelf_m, 240, 20, 1200);
    const seed = (Math.trunc(Number(op.seed ?? 1)) >>> 0);
    return { points, look, follow, count, minSize: low, maxSize: high, spacing,
      shelfAmount, shelfM, seed };
  }
  function archGenerate(op, radiusKm, cellKm = 0) {
    const params = archipelagoParams(op);
    const { points, look, follow, count, spacing, minSize, maxSize, seed } = params;
    const [latC, lonC] = archCentroid(points);
    let clusterReach = 0;
    for (const p of points) clusterReach = Math.max(clusterReach, archKm(p[0], p[1], latC, lonC, radiusKm));
    if (points.length === 1) clusterReach = Math.max(minSize, maxSize) * 2;
    const islands = [];
    for (let index = 0; index < count; index += 1) {
      const r = [1, 2, 3, 4, 5].map(k => archHash(seed, index, k));
      const [r1, r2, r3, r4, r5] = r;
      const size = minSize + (maxSize - minSize) * r1;
      let radius = Math.max(4, size / 2);
      if (cellKm > 0) radius = Math.max(radius, 0.8 * Math.min(cellKm, radiusKm / 8));
      let lat, lon;
      if (follow === 'cluster') {
        const angle = 2 * Math.PI * (index + r2) / count;
        const reach = Math.min(1, 0.35 + 0.65 * r3) * clusterReach * spacing;
        [lat, lon] = archDestination(latC, lonC, Math.cos(angle) * reach, Math.sin(angle) * reach, radiusKm);
      } else {
        const f = (index + 0.5 + (r2 - 0.5) * Math.min(0.35, 0.18 * spacing)) / count;
        [lat, lon] = follow === 'line' && points.length > 1
          ? archAlong(points[0], points[points.length - 1], f)
          : archPathSample(points, f, radiusKm);
      }
      const record = { mode: 'island', crisp: true, lat, lon, radius_km: radius,
        ...(op.group_id ? {group_id: op.group_id, member_id: op.group_id + ':' + (index+1)} : {}),
        detail_seed: (seed + index * 17) >>> 0 };
      if (look === 'volcanic') Object.assign(record, { shape: 'round', delta_m: 1200 + 1800 * r3,
        aspect: 1.15 + 0.9 * r4, bearing_deg: 360 * r5, irregularity: 0.35 + 0.35 * r4 });
      else if (look === 'skerries') Object.assign(record, { shape: 'round', delta_m: 80 + 200 * r3,
        aspect: 1 + 0.8 * r4, bearing_deg: 360 * r5, irregularity: 0.5 + 0.35 * r4 });
      else if (look === 'atolls') {
        const ringRadius = cellKm > 0 ? Math.max(radius, 2.5 * Math.min(cellKm, radiusKm / 8)) : radius;
        record.radius_km = ringRadius;
        Object.assign(record, { shape: 'ring', delta_m: 40 + 80 * r3,
          aspect: 1 + 0.5 * r4, bearing_deg: 360 * r5, irregularity: 0.2 + 0.25 * r4,
          inner_share: 0.45 + 0.2 * r5 });
      }
      else {
        const corners = [], sides = 6 + (index % 3);
        for (let side = 0; side < sides; side += 1) {
          const angle = 2 * Math.PI * (side + 0.15 * (r2 - 0.5)) / sides;
          const reach = radius * (0.72 + 0.48 * archHash(seed, index * 13 + side, 9));
          const [a, b] = archDestination(lat, lon, Math.cos(angle) * reach, Math.sin(angle) * reach, radiusKm);
          corners.push({ lat: a, lon: b });
        }
        Object.assign(record, { shape: 'polygon', delta_m: 280 + 420 * r3, polygon: corners });
      }
      islands.push(record);
    }
    return { params, islands };
  }
  function applyArchipelago(grid, out, op) {
    const { params, islands } = archGenerate(op, grid.radiusKm, Math.PI * grid.radiusKm / grid.h);
    let first = Infinity, last = -Infinity;
    for (const island of islands) {
      const span = applyOutlinedIsland(grid, out, island);
      if (span) { first = Math.min(first, span[0]); last = Math.max(last, span[1]); }
    }
    if (params.shelfM < 0) {
      for (let i = 0; i < grid.size; i += 1) {
        if (out[i] > 0) continue;
        const row = Math.floor(i / grid.w), lat = grid.latDeg[row] * DEG, lon = grid.lonDeg[i - row * grid.w] * DEG;
        for (const island of islands) {
          const reach = island.radius_km * (1.25 + params.shelfAmount) * (1 + 0.18 * params.spacing);
          const clat = island.lat * DEG, clon = island.lon * DEG;
          const dp = clat - lat, dl = lon - clon;
          const a = Math.sin(dp / 2) ** 2 + Math.cos(lat) * Math.cos(clat) * Math.sin(dl / 2) ** 2;
          const distance = 2 * grid.radiusKm * Math.asin(Math.sqrt(Math.min(1, Math.max(0, a))));
          if (distance <= reach) { out[i] = Math.max(out[i], params.shelfM); break; }
        }
      }
    }
    return Number.isFinite(first) ? [first, last] : null;
  }

  /* ---------------------------------------------------------------------
     A sequence of operations, as apply_elevation_nudges runs it. */
  function createSequence(grid, elevation, operations) {
    // Preserved terrain is captured from the elevation the sequence starts
    // from and restored after every operation; a built island's cells hold
    // its height instead (the later island's where two overlap).
    const preserveCells = new Set();
    const built = new Map();
    for (const op of operations) {
      if (enabled(op) && op.mode === 'protect' && op.protection_scope === 'terrain') {
        for (const i of capCells(grid, op)) preserveCells.add(i);
      } else if (enabled(op) && isBuiltIsland(op)) {
        const height = builtIslandHeight(op);
        for (const i of polygonCells(grid, op.polygon)) {
          preserveCells.add(i);
          built.set(i, height);
        }
      }
    }
    const preserveIndex = Int32Array.from([...preserveCells].sort((a, b) => a - b));
    const preserveValues = Float64Array.from(preserveIndex,
      i => (built.has(i) ? built.get(i) : elevation[i]));
    return {
      grid,
      preserveIndex,
      preserveValues,
      protectedIndex: [],
      protectedValues: [],
      protectedSet: new Set(),
      rangeRaise: null,
      rangeCut: null,
      islandGroups: new Map(),
    };
  }

  function restoreProtection(sequence, out) {
    const { preserveIndex, preserveValues, protectedIndex, protectedValues } = sequence;
    for (let k = 0; k < protectedIndex.length; k += 1) {
      out[protectedIndex[k]] = protectedValues[k];
    }
    for (let k = 0; k < preserveIndex.length; k += 1) {
      out[preserveIndex[k]] = preserveValues[k];
    }
  }

  /** Apply one operation in place. Returns the touched row span or null. */
  function applyOperation(sequence, out, op) {
    const { grid } = sequence;
    if (!enabled(op)) return null;
    const mode = String(op.mode || 'delta');
    // A plate's motion is read by the tectonics, before there is ground to
    // move (world/plate_motion.py); the rebuild is what shows it.
    if (mode === 'plate_motion') return null;
    // A mountain guide is read by the tectonics too (world/mountain_guide.py).
    if (mode === 'mountain_guide') return null;
    if (mode === 'protect') {
      for (const i of capCells(grid, op)) {
        if (sequence.protectedSet.has(i)) continue;
        sequence.protectedSet.add(i);
        sequence.protectedIndex.push(i);
        sequence.protectedValues.push(out[i]);
      }
      return null;
    }
    let span = null;
    if (mode === 'level') {
      span = levelLand(grid, out, op);
    } else if (mode === 'stroke') {
      span = applyStroke(grid, out, op);
    } else if (mode === 'fold') {
      span = applyFold(grid, out, op);
    } else if (mode === 'built_island') {
      span = applyStroke(grid, out, builtIslandStroke(op));
    } else if (mode === 'archipelago') {
      span = applyArchipelago(grid, out, op);
    } else if (isOutlinedIsland(op)) {
      // Overwriting islands placed together from one drawing spare each
      // other (crisp_coasts.overwrite_group).
      const group = islandOverwrites(op) ? overwriteGroup(op) : null;
      let raised = null;
      if (group) {
        if (!sequence.islandGroups.has(group)) sequence.islandGroups.set(group, new Uint8Array(grid.size));
        raised = sequence.islandGroups.get(group);
      }
      span = applyOutlinedIsland(grid, out, op, raised ? Uint8Array.from(raised) : null, raised);
    } else if (mode === 'island_move') {
      const ride = { cells: [], sources: [], weight: null };
      span = applyIslandMove(grid, out, op, ride);
      rideIsland(sequence, out, ride);
      if (sequence.tags) carryTags(sequence.tags, ride, op);
    } else if (mode === 'range') {
      const result = rangeChange(grid, op);
      if (result && result.cells.length) {
        if (!sequence.rangeRaise) {
          sequence.rangeRaise = new Float64Array(grid.size);
          sequence.rangeCut = new Float64Array(grid.size);
        }
        let r0 = Infinity;
        let r1 = -Infinity;
        for (let k = 0; k < result.cells.length; k += 1) {
          const i = result.cells[k];
          const change = result.change[k];
          const raisedBefore = sequence.rangeRaise[i];
          const cutBefore = sequence.rangeCut[i];
          const raisedAfter = Math.max(raisedBefore, Math.max(change, 0.0));
          const cutAfter = Math.min(cutBefore, Math.min(change, 0.0));
          out[i] += (raisedAfter - raisedBefore) + (cutAfter - cutBefore);
          sequence.rangeRaise[i] = raisedAfter;
          sequence.rangeCut[i] = cutAfter;
          const row = Math.floor(i / grid.w);
          if (row < r0) r0 = row;
          if (row > r1) r1 = row;
        }
        span = [r0, r1];
      }
    } else if (mode.startsWith('footprint_')) {
      span = applyFootprint(grid, out, op);
    } else {
      span = applyBrush(grid, out, op);
    }
    restoreProtection(sequence, out);
    return span;
  }

  /* A kept area's soft edge (world/terrain_protection.soften_kept_edges):
     the band outside it grows one grid step at a time, edges before
     corners, each new cell taking the height of the kept cell it grew from,
     and is pulled toward that height -- fully at the edge, not at all past
     the band. Kept cells never move. */
  const BLEND_OFFSETS = [[-1, 0], [1, 0], [0, -1], [0, 1], [-1, -1], [-1, 1], [1, -1], [1, 1]];
  function blendSteps(grid, blendKm) {
    return Math.max(1, Math.min(64, Math.floor(Number(blendKm) / (Math.PI * grid.radiusKm / grid.h) + 0.5)));
  }
  function hasSoftEdge(operations) {
    return (operations || []).some(op => enabled(op) && op.mode === 'protect'
      && op.protection_scope === 'terrain' && Number(op.blend_km) > 0);
  }
  function softenKeptEdges(grid, out, operations, sequence) {
    const kept = new Uint8Array(grid.size);
    for (const i of sequence.preserveIndex) kept[i] = 1;
    for (const op of operations) {
      if (!(enabled(op) && op.mode === 'protect' && op.protection_scope === 'terrain')) continue;
      const blend = Number(op.blend_km);
      if (!(blend > 0)) continue;
      const steps = blendSteps(grid, blend);
      const source = capCells(grid, op);
      if (!source.length) continue;
      const value = new Float64Array(grid.size);
      const reached = Uint8Array.from(kept);
      const distance = new Int32Array(grid.size);
      for (const i of source) { value[i] = out[i]; reached[i] = 1; }
      let frontier = source;
      for (let step = 1; step <= steps && frontier.length; step += 1) {
        const next = [];
        for (const [dr, dc] of BLEND_OFFSETS) {
          for (const from of frontier) {
            const row = Math.floor(from / grid.w) + dr;
            if (row < 0 || row >= grid.h) continue;
            const col = ((from % grid.w) + dc + grid.w) % grid.w;
            const to = row * grid.w + col;
            if (reached[to]) continue;
            reached[to] = 1;
            value[to] = value[from];
            distance[to] = step;
            next.push(to);
          }
        }
        frontier = next;
      }
      for (let i = 0; i < grid.size; i += 1) {
        if (distance[i] > 0) out[i] = value[i] + (out[i] - value[i]) * (distance[i] / (steps + 1));
      }
    }
  }

  function applyOperations(grid, elevation, operations) {
    const out = Float64Array.from(elevation);
    const list = (operations || []).filter(enabled);
    const sequence = createSequence(grid, elevation, list);
    restoreProtection(sequence, out);
    let r0 = Infinity;
    let r1 = -Infinity;
    for (const op of list) {
      const span = applyOperation(sequence, out, op);
      if (span) { r0 = Math.min(r0, span[0]); r1 = Math.max(r1, span[1]); }
    }
    if (hasSoftEdge(list)) {
      softenKeptEdges(grid, out, list, sequence);
      r0 = 0;
      r1 = grid.h - 1;
    }
    return { field: out, sequence, span: Number.isFinite(r0) ? [r0, r1] : null };
  }

  /* world/sculpt_preview._summary, so the numbers beside the map are the
     numbers the review will quote. */
  function summarise(grid, before, after) {
    const epsilon = 0.05;
    let affected = 0;
    let area = 0;
    let minimum = Infinity;
    let maximum = -Infinity;
    let raised = 0;
    let lowered = 0;
    let seaToLand = 0;
    let landToSea = 0;
    for (let i = 0; i < grid.size; i += 1) {
      const delta = after[i] - before[i];
      if (Math.abs(delta) > epsilon) {
        affected += 1;
        area += grid.cellAreaKm2[Math.floor(i / grid.w)];
        if (delta < minimum) minimum = delta;
        if (delta > maximum) maximum = delta;
      }
      if (delta > epsilon) raised += 1;
      if (delta < -epsilon) lowered += 1;
      if (before[i] <= 0 && after[i] > 0) seaToLand += 1;
      if (before[i] > 0 && after[i] <= 0) landToSea += 1;
    }
    return {
      affected_cells: affected,
      affected_area_km2: area,
      minimum_change_m: affected ? minimum : 0,
      maximum_change_m: affected ? maximum : 0,
      raised_cells: raised,
      lowered_cells: lowered,
      sea_to_land_cells: seaToLand,
      land_to_sea_cells: landToSea,
    };
  }

  /** Height at a lat/lon, nearest cell (the eyedropper). */
  function sampleAt(grid, field, lat, lon) {
    const row = clip(Math.floor((90 - lat) / 180 * grid.h), 0, grid.h - 1);
    const column = ((Math.floor((lon + 180) / 360 * grid.w) % grid.w) + grid.w) % grid.w;
    return field[row * grid.w + column];
  }

  return {
    createGrid,
    applyOperation,
    applyOperations,
    createSequence,
    restoreProtection,
    strokeParams,
    // The per-cell rules a continent or region stroke reuses
    // (sculpt-ground-live.js, world/continent_sculpt.stroke_ground).
    shoreShare,
    terraceHeight,
    reterraceHeight,
    noiseFrequency,
    cliffFace,
    KEEP_COAST_MARGIN_M,
    SMOOTH_LENGTH_SHARE,
    CLIFF_FACE_SHARE,
    MIN_PRESSURE_SIZE,
    WEATHER_FILL,
    strokeWeights,
    strokeSide,
    strokeExtras,
    strokeCell,
    applyStroke,
    isWoodlandStroke,
    MEASURED_TOOLS,
    woodlandFactor,
    applyWoodland,
    woodlandField,
    rangeChange,
    craterChange,
    craterHeights,
    craterProfile,
    craterTransitionKm,
    summitNear,
    CRATER,
    CRATER_KINDS,
    STAMP_SHAPES,
    STAMP_BLENDS,
    STAMP_LEVELLED,
    STAMP_MAX_SIDE,
    stampSettings,
    stampReach,
    stampFrame,
    stampEdge,
    stampValue,
    stampFooting,
    stampHeights,
    paintMeasured,
    applyBrush,
    applyFootprint,
    applyFold,
    heightGap,
    levelLand,
    levelHeight,
    capCells,
    isBuiltIsland,
    builtIslandHeight,
    builtIslandStroke,
    polygonCorners,
    polygonCells,
    islandOutlines,
    isOutlinedIsland,
    isIslandMove,
    archipelagoParams,
    archGenerate,
    applyArchipelago,
    moveRotation,
    moveOf,
    movePoint,
    seaWater,
    landOf,
    islandFootprint,
    applyIslandMove,
    traceLandmass,
    selectionOutlines,
    islandFamilies,
    moveHolds,
    insideOutline,
    cellIndexAt,
    MOVE_MAX_CORNERS,
    hasSoftEdge,
    softenKeptEdges,
    smoothKm,
    smoothPasses,
    makeNoise,
    permutation,
    falloff,
    percentile,
    median,
    summarise,
    sampleAt,
    visitCaps,
    STROKE_TOOLS,
    WOODLAND_TOOLS,
    PAINT_BIOMES,
    BIOME_RGB,
    biomeKey,
    biomeId,
    isBiomeStroke,
    applyBiome,
    biomeField,
    FOREST_GAIN,
    CLEARING_FLOOR,
    MAX_STROKE_NODES,
  };
}));
