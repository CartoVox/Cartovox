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

  const DEG = Math.PI / 180;
  const TWO_PI = 2 * Math.PI;

  /* ---------------------------------------------------------------------
     The grid: cell centres exactly as world/sphere.py places them. */
  function createGrid(width, height, radiusKm) {
    const w = Math.max(2, Math.trunc(width));
    const h = Math.max(2, Math.trunc(height));
    const radius = Number(radiusKm);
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
    const dlatKm = Math.PI * radius / h;
    for (let r = 0; r < h; r += 1) {
      latDeg[r] = 90.0 - (r + 0.5) * (180.0 / h);
      lat[r] = latDeg[r] * DEG;
      sinLat[r] = Math.sin(lat[r]);
      cosLat[r] = Math.cos(lat[r]);
      dlonKm[r] = Math.max(2.0 * Math.PI * radius / w * cosLat[r], 1e-6);
      cellAreaKm2[r] = dlatKm * dlonKm[r];
    }
    for (let c = 0; c < w; c += 1) {
      lonDeg[c] = -180.0 + (c + 0.5) * (360.0 / w);
      lon[c] = lonDeg[c] * DEG;
      sinLon[c] = Math.sin(lon[c]);
      cosLon[c] = Math.cos(lon[c]);
    }
    return Object.freeze({
      w, h, size: w * h, radiusKm: radius, latDeg, lonDeg, lat, lon,
      sinLat, cosLat, sinLon, cosLon, dlatKm, dlonKm, cellAreaKm2,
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
      const from = ((r - shift) % h + h) % h;
      out.set(src.subarray(from * w, from * w + w), r * w);
    }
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
  const STROKE_TOOLS = Object.freeze([
    'raise', 'lower', 'smooth', 'flatten', 'noise', 'mountains', 'coast',
    'land', 'sea', 'terrace', 'cliff', 'forest', 'clearing', 'canyon', 'mesa',
  ]);
  /* Forest and clearing paint the biomes (world/sculpt_stroke.py,
     woodland_from_strokes), never the ground: the live terrain is untouched
     and the trees show in Quick look and after Apply. */
  const WOODLAND_TOOLS = Object.freeze(['forest', 'clearing']);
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
    const polygonFalloff = op.polygon_falloff || 'hard';
    if (!['hard', 'inward-v1'].includes(polygonFalloff)) {
      throw new Error('Polygon falloff must be hard or inward-v1');
    }
    const nodes = (op.path || []).slice(0, MAX_STROKE_NODES).map(node => {
      const raw = node.p === undefined || node.p === null ? 1 : Number(node.p);
      return [Number(node.lat), Number(node.lon),
        clip(Number.isFinite(raw) ? raw : 1, MIN_PRESSURE, 1)];
    }).filter(node => Number.isFinite(node[0]) && Number.isFinite(node[1]));
    return {
      tool: STROKE_TOOLS.includes(op.tool) ? op.tool : 'raise',
      nodes,
      radiusKm: numberIn(op.radius_km, 100, 5, 1500),
      hardness: numberIn(op.hardness, 0.35, 0, 1),
      strength: numberIn(op.strength, 1, 0, 1),
      deltaM: numberIn(op.delta_m, 400, -12000, 12000),
      targetM: numberIn(op.target_m, 0, -12000, 12000),
      stepM: numberIn(op.step_m, 250, 10, 5000),
      scaleKm: numberIn(op.scale_km, 0, 0, 5000),
      affect: ['all', 'land', 'sea'].includes(op.affect) ? op.affect : 'all',
      keepCoast: Boolean(op.keep_coast),
      pressure: ['none', 'strength', 'size', 'both'].includes(op.pressure)
        ? op.pressure : 'none',
      side: op.side === 'right' ? 'right' : 'left',
      polygonFalloff,
      // A filled polygon's corners (world/sculpt_stroke.py: fill "polygon").
      polygon: op.fill === 'polygon' && op.tool !== 'cliff'
        ? nodes.map(node => ({ lat: node[0], lon: node[1] })) : null,
      seed: pathSeed((op.path || []).map(node => ({ lat: node.lat, lon: node.lon })),
        op.detail_seed),
    };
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
  function strokeWeights(grid, params, weights, segmentFrom = 0, side = null) {
    if (params.polygon) return polygonWeights(grid, params.polygon, weights, params);
    const { nodes, radiusKm, hardness, pressure } = params;
    const sizeByPressure = pressure === 'size' || pressure === 'both';
    const strengthByPressure = pressure === 'strength' || pressure === 'both';
    const planet = grid.radiusKm;
    const reach = radiusKm / planet;
    // A cliff judges its side on the nearest segment (world/sculpt_stroke.py
    // says why), so it carries two more arrays than the plain maximum.
    if (params.tool === 'cliff' && !side) side = strokeSide(grid, params);
    const flip = params.side === 'right' ? -1 : 1;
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
        const scale = Math.cos(lat * Math.PI / 180);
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

  function noiseFrequency(radiusKm, scaleKm, planetRadiusKm) {
    const wavelength = scaleKm ? scaleKm : Math.max(10, radiusKm * 0.45);
    return clip(planetRadiusKm / Math.max(1, wavelength), 2, 400);
  }

  /** The new height of one cell under a stroke. `base` is its height before
      the stroke, `weight` its capsule weight, `soft` the smoothed field
      (smooth tool only). Returns NaN when the cell is filtered out. */
  function strokeCell(grid, params, base, weight, index, soft, noise, freq, offset) {
    if (weight <= 0) return NaN;
    if (WOODLAND_TOOLS.includes(params.tool)) return NaN;
    if (params.affect === 'land' && !(base > 0)) return NaN;
    if (params.affect === 'sea' && !(base <= 0)) return NaN;
    const { tool, strength } = params;
    const amount = Math.abs(params.deltaM);
    let next;
    if (tool === 'raise') next = base + weight * amount;
    else if (tool === 'lower') next = base - weight * amount;
    else if (tool === 'smooth') next = base + (soft[index] - base) * weight * strength;
    else if (tool === 'flatten') next = base + (params.targetM - base) * weight * strength;
    else if (tool === 'coast') next = base + (0.0 - base) * weight * strength;
    else if (tool === 'land') {
      next = base < params.targetM
        ? base + (params.targetM - base) * weight * strength : base;
    } else if (tool === 'sea') {
      next = base > params.targetM
        ? base + (params.targetM - base) * weight * strength : base;
    } else if (tool === 'terrace') {
      next = base + (terraceHeight(base, params.stepM) - base) * weight * strength;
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
      const x = cl * grid.cosLon[column];
      const y = cl * grid.sinLon[column];
      const z = grid.sinLat[row];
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
    if (params.tool === 'smooth') {
      extras.soft = smoothKm(grid, field, smoothLengthKm(grid, params.radiusKm));
    }
    if (params.tool === 'noise' || params.tool === 'mountains') {
      extras.noise = makeNoise(params.seed);
      extras.freq = noiseFrequency(params.radiusKm, params.scaleKm || 0, grid.radiusKm);
      extras.offset = (params.seed % 997) * 0.013;
    }
    return extras;
  }

  function applyStroke(grid, out, op) {
    const params = strokeParams(op);
    if (!params.nodes.length) return null;
    const weights = new Float64Array(grid.size);
    const span = strokeWeights(grid, params, weights, 0, strokeSide(grid, params));
    if (!span) return null;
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
    const points = nodes.map(node => unit(node.lat, node.lon));
    const heights = nodes.map(node => (node.height === null ? defaultM : node.height));
    const spans = [];
    for (let i = 0; i + 1 < points.length; i += 1) {
      spans.push(Math.acos(clip(dot(points[i], points[i + 1]), -1, 1)) * grid.radiusKm);
    }
    // Widest reach any segment can have: half-width * 1.3 * RANGE_REACH.
    const reach = radiusKm * 1.3 * 2.0 / grid.radiusKm;
    const best = new Map();
    let travelled = 0;
    for (let s = 0; s + 1 < points.length; s += 1) {
      const start = points[s];
      const end = points[s + 1];
      const chord = [end[0] - start[0], end[1] - start[1], end[2] - start[2]];
      const chordSq = dot(chord, chord);
      // Python skips a doubled peak without adding its (zero) leg.
      if (chordSq <= 1e-18) continue;
      const startDotChord = dot(start, chord);
      const { points: along, pad } = slerpPoints(start, end, reach * 0.5);
      const segmentTravelled = travelled;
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
    if (aspect > 1.0 || irregularity > 0.0) {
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
  function polygonCorners(points) {
    if (!Array.isArray(points) || points.length < 3 || points.length > 200) return null;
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
  function polygonCells(grid, points) {
    const corners = polygonCorners(points);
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
        for (const turn of [-360, 0, 360]) {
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
      throw new Error('Levelled land stands 20 to 3000 m above the sea');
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
      throw new Error(`A built island stands ${BUILT_MIN_M} to ${BUILT_MAX_M} m above the sea`);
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
    } else if (mode === 'built_island') {
      span = applyStroke(grid, out, builtIslandStroke(op));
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
    strokeWeights,
    strokeSide,
    strokeExtras,
    strokeCell,
    applyStroke,
    isWoodlandStroke,
    woodlandFactor,
    applyWoodland,
    woodlandField,
    rangeChange,
    applyBrush,
    applyFootprint,
    levelLand,
    levelHeight,
    capCells,
    isBuiltIsland,
    builtIslandHeight,
    builtIslandStroke,
    polygonCorners,
    polygonCells,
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
    FOREST_GAIN,
    CLEARING_FLOOR,
    MAX_STROKE_NODES,
  };
}));
