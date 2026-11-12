/* CartoVox — edited ground at the screen's resolution.

   The live Sculpt terrain (sculpt-live.js) is the world's cells, sampled
   smoothly between them. Zoomed in, a new stroke reads as a soft swelling in
   soft ground: a tester could not tell what had just been painted. This
   draws the ground an edit changed again, at about one sample per screen
   pixel, in tiles of TILE x TILE cells:

   * The change is upsampled with a smooth (Catmull-Rom) curve and given a
     little procedural relief in proportion to it, as Show real detail and a
     refined child map add relief below the cells. Then it is corrected, a
     few times smoothly and once exactly, until the mean change over every
     cell is the cell's own change: the fine patch conserves the edit. It is
     how the edit may look finer, never a different edit -- the rebuild
     still works on the cells.
   * It is shaded per sample through the ramps and the sun the cells use
     (sculpt-live.js palette), or, over a map in another view, as the light
     and shadow the edit adds; with a "changed here" hatch (rising stripes
     where ground rises, falling where it sinks) or a heat colour by metres.

   Pure arithmetic on plain arrays, so it runs the same in the page, in
   sculpt-fine-worker.js and in node tests. */
(function attachAtlasSculptFinePatch(root, factory) {
  'use strict';
  const api = Object.freeze(factory(root));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSculptFinePatch = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function sculptFinePatch(root) {
  'use strict';

  /* Cells a side per tile, cells of saved ground read beyond it (the cubic
     curve reaches two cells, the gradients one sample more), and the finest
     sampling: past 32 samples a cell the browser's own smoothing is enough. */
  const TILE = 32;
  const MARGIN = 3;
  const MAX_SUB = 32;
  /* Fine samples across every tile drawn at once. */
  const SAMPLE_BUDGET = 6000000;
  const CHANGE_EPSILON_M = 0.05;
  /* The relief added below the cells, as a share of the change there. */
  const DETAIL_SHARE = 0.14;
  const SMOOTH_CORRECTIONS = 3;
  /* The "changed here" mark starts at half a metre of change. */
  const MARK_FROM_M = 0.5;
  /* An island drawn with Exact shape (world/crisp_coasts.py
     EDGE_BAND_CELLS): within this many cells of its edge the land and the
     sea are the edge's two sides, sample by sample, so its straight sides
     and sharp corners read at any zoom instead of the cells' soft blob. */
  const EDGE_BAND_CELLS = 1.5;
  const RAISED = [240, 151, 65];
  const LOWERED = [64, 178, 224];
  /* Heat by metres changed: [metres, colour] for raised and for lowered. */
  const HEAT_RAISED = [[0, [255, 236, 150]], [100, [250, 186, 70]], [600, [232, 98, 44]], [2500, [160, 22, 52]]];
  const HEAT_LOWERED = [[0, [178, 232, 255]], [100, [92, 172, 232]], [600, [44, 92, 204]], [2500, [36, 30, 132]]];

  /** Samples per cell for a cell `cellPx` device pixels wide on screen,
      kept inside the budget across `tiles` tiles: the resolution follows
      the zoom. 1 means the cells are already as fine as the screen. */
  function subsampleFor(cellPx, tiles = 1, budget = SAMPLE_BUDGET) {
    const wanted = Math.round(Number(cellPx) || 0);
    const fits = Math.floor(Math.sqrt(budget / (Math.max(1, tiles) * TILE * TILE)));
    return Math.max(1, Math.min(MAX_SUB, wanted, fits));
  }

  /** The tiles whose ground differs between `saved` and `current`, keyed by
      tile number, each with a signature that moves when its change does. */
  function changedTiles(w, h, saved, current, epsilon = CHANGE_EPSILON_M) {
    const columns = Math.ceil(w / TILE);
    const tiles = new Map();
    for (let r = 0; r < h; r += 1) {
      const tr = (r / TILE) | 0;
      for (let c = 0; c < w; c += 1) {
        const i = r * w + c;
        const delta = current[i] - saved[i];
        if (!(Math.abs(delta) > epsilon)) continue;
        const tc = (c / TILE) | 0;
        const key = tr * columns + tc;
        let tile = tiles.get(key);
        if (!tile) {
          tile = { key, tr, tc, signature: 0, raised: 0, lowered: 0 };
          tiles.set(key, tile);
        }
        tile.signature += delta * ((i % 251) + 1);
        if (delta > tile.raised) tile.raised = delta;
        if (-delta > tile.lowered) tile.lowered = -delta;
      }
    }
    return tiles;
  }

  /** What a tile is drawn from, MARGIN cells beyond it: the saved and the
      edited heights, whether low ground there is sea, and the cell sizes.
      Columns wrap round the world; rows stop at the poles. */
  function sliceTile(source, tr, tc) {
    const { w, h, saved, current, lowWet, dlonKm, dlatKm } = source;
    const r0 = tr * TILE;
    const c0 = tc * TILE;
    const rows = Math.min(TILE, h - r0);
    const cols = Math.min(TILE, w - c0);
    const sw = cols + 2 * MARGIN;
    const sh = rows + 2 * MARGIN;
    const before = new Float64Array(sw * sh);
    const after = new Float64Array(sw * sh);
    const wet = new Uint8Array(sw * sh);
    const kmEast = new Float64Array(sh);
    for (let y = 0; y < sh; y += 1) {
      const r = Math.min(h - 1, Math.max(0, r0 + y - MARGIN));
      kmEast[y] = dlonKm[r];
      for (let x = 0; x < sw; x += 1) {
        const c = ((c0 + x - MARGIN) % w + w) % w;
        const i = r * w + c;
        const o = y * sw + x;
        before[o] = saved[i];
        after[o] = current[i];
        wet[o] = lowWet ? lowWet[i] : 1;
      }
    }
    return { tr, tc, r0, c0, rows, cols, sw, sh, w, h, before, after, wet, kmEast, kmNorth: dlatKm };
  }

  function catmullRom(p0, p1, p2, p3, t) {
    const t2 = t * t;
    return 0.5 * (2 * p1 + (p2 - p0) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2
      + (3 * p1 - p0 - 3 * p2 + p3) * t2 * t);
  }

  /** Upsample `src` (srcW x srcH values at cell centres) onto fw x fh fine
      samples, s to a cell, the first fine sample `offset` cells in from the
      source's first cell edge, with a Catmull-Rom curve each way (edges
      clamped). Added to `out` when `add`, else written. */
  function upsample(src, srcW, srcH, offset, out, fw, fh, s, add = false) {
    const index = (fine, size) => {
      const centre = offset + (fine + 0.5) / s - 0.5;
      const base = Math.floor(centre);
      return { base, t: centre - base, size };
    };
    const xs = Array.from({ length: fw }, (_, i) => index(i, srcW));
    const clampX = k => (k < 0 ? 0 : k >= srcW ? srcW - 1 : k);
    const clampY = k => (k < 0 ? 0 : k >= srcH ? srcH - 1 : k);
    // Along x first, every source row, then along y.
    const rowsX = new Float64Array(srcH * fw);
    for (let y = 0; y < srcH; y += 1) {
      const row = y * srcW;
      for (let i = 0; i < fw; i += 1) {
        const { base, t } = xs[i];
        rowsX[y * fw + i] = catmullRom(src[row + clampX(base - 1)], src[row + clampX(base)],
          src[row + clampX(base + 1)], src[row + clampX(base + 2)], t);
      }
    }
    for (let j = 0; j < fh; j += 1) {
      const { base, t } = index(j, srcH);
      const a = clampY(base - 1) * fw;
      const b = clampY(base) * fw;
      const c = clampY(base + 1) * fw;
      const d = clampY(base + 2) * fw;
      const line = j * fw;
      for (let i = 0; i < fw; i += 1) {
        const value = catmullRom(rowsX[a + i], rowsX[b + i], rowsX[c + i], rowsX[d + i], t);
        out[line + i] = add ? out[line + i] + value : value;
      }
    }
    return out;
  }

  function hash(x, y, seed) {
    let n = Math.imul(x | 0, 374761393) ^ Math.imul(y | 0, 668265263) ^ Math.imul(seed | 0, 1442695041);
    n = Math.imul(n ^ (n >>> 13), 1274126177);
    return ((n ^ (n >>> 16)) >>> 0) / 4294967295 * 2 - 1;
  }

  /** Value noise in [-1, 1] at a point in cells, with octaves of 1/2, 1/4,
      ... a cell down to two fine samples, periodic round the world so
      neighbouring tiles and the seam meet. */
  function detailNoise(x, y, s, w, seed) {
    let total = 0;
    let weight = 0;
    let amplitude = 1;
    for (let frequency = 2; frequency * 2 <= s; frequency *= 2) {
      const fx = x * frequency;
      const fy = y * frequency;
      const ix = Math.floor(fx);
      const iy = Math.floor(fy);
      const tx = fx - ix;
      const ty = fy - iy;
      const period = w * frequency;
      const x0 = ((ix % period) + period) % period;
      const x1 = (x0 + 1) % period;
      const sx = tx * tx * (3 - 2 * tx);
      const sy = ty * ty * (3 - 2 * ty);
      const top = hash(x0, iy, seed + frequency) * (1 - sx) + hash(x1, iy, seed + frequency) * sx;
      const bottom = hash(x0, iy + 1, seed + frequency) * (1 - sx) + hash(x1, iy + 1, seed + frequency) * sx;
      total += (top * (1 - sy) + bottom * sy) * amplitude;
      weight += amplitude;
      amplitude *= 0.55;
    }
    return weight ? total / weight : 0;
  }

  /** Hold each fine sample of `out` between the least and the greatest of
      the four source cells around it: a cubic curve overshoots at a hard
      edge (a flattened polygon's rim), and the overshoot would read as
      ground changed the other way. Same mapping as upsample. */
  function limit(src, srcW, srcH, offset, out, fw, fh, s) {
    const clampX = k => (k < 0 ? 0 : k >= srcW ? srcW - 1 : k);
    const clampY = k => (k < 0 ? 0 : k >= srcH ? srcH - 1 : k);
    const columns = Array.from({ length: fw }, (_, i) => {
      const base = Math.floor(offset + (i + 0.5) / s - 0.5);
      return [clampX(base), clampX(base + 1)];
    });
    for (let j = 0; j < fh; j += 1) {
      const base = Math.floor(offset + (j + 0.5) / s - 0.5);
      const top = clampY(base) * srcW;
      const bottom = clampY(base + 1) * srcW;
      const line = j * fw;
      for (let i = 0; i < fw; i += 1) {
        const [left, right] = columns[i];
        const a = src[top + left];
        const b = src[top + right];
        const c = src[bottom + left];
        const d = src[bottom + right];
        const low = Math.min(a, b, c, d);
        const high = Math.max(a, b, c, d);
        const value = out[line + i];
        out[line + i] = value < low ? low : value > high ? high : value;
      }
    }
    return out;
  }

  /** Each cell's mean over its s x s block of `fine` (cw x ch cells). */
  function blockMeans(fine, fw, cw, ch, s) {
    const means = new Float64Array(cw * ch);
    const share = 1 / (s * s);
    for (let cy = 0; cy < ch; cy += 1) {
      for (let cx = 0; cx < cw; cx += 1) {
        let sum = 0;
        for (let j = cy * s; j < (cy + 1) * s; j += 1) {
          const line = j * fw;
          for (let i = cx * s; i < (cx + 1) * s; i += 1) sum += fine[line + i];
        }
        means[cy * cw + cx] = sum * share;
      }
    }
    return means;
  }

  /** The fine patch of one tile at s samples a cell: the saved ground and
      the edit's change on (cols + 2) x (rows + 2) cells -- the tile and a
      ring of one cell, so its gradients reach its edge -- with the change's
      mean over every cell equal to that cell's change. */
  function buildPatch(slice, s, seed = 0, edges = null) {
    const { sw, sh, cols, rows, before, after, w, c0, r0 } = slice;
    const cw = cols + 2;
    const ch = rows + 2;
    const fw = cw * s;
    const fh = ch * s;
    // The ring's first cell edge is MARGIN - 1 cells into the slice.
    const offset = MARGIN - 1;
    const change = new Float64Array(sw * sh);
    for (let k = 0; k < change.length; k += 1) change[k] = after[k] - before[k];
    const ground = limit(before, sw, sh, offset,
      upsample(before, sw, sh, offset, new Float64Array(fw * fh), fw, fh, s), fw, fh, s);
    const delta = limit(change, sw, sh, offset,
      upsample(change, sw, sh, offset, new Float64Array(fw * fh), fw, fh, s), fw, fh, s);
    // The change each cell must keep: the slice's, on the patch's cells.
    const target = new Float64Array(cw * ch);
    for (let cy = 0; cy < ch; cy += 1) {
      for (let cx = 0; cx < cw; cx += 1) target[cy * cw + cx] = change[(cy + offset) * sw + cx + offset];
    }
    if (s > 1) {
      // Smoothly towards the cells' change, never past the cells around a
      // sample: a hard rim stays a sharp line where the cells change.
      for (let pass = 0; pass < SMOOTH_CORRECTIONS; pass += 1) {
        const means = blockMeans(delta, fw, cw, ch, s);
        for (let k = 0; k < means.length; k += 1) means[k] = target[k] - means[k];
        upsample(means, cw, ch, 0, delta, fw, fh, s, true);
        limit(target, cw, ch, 0, delta, fw, fh, s);
      }
    }
    if (s >= 4) {
      // Relief below the cells, in proportion to the change at each sample,
      // with what it adds to each cell's mean smoothly taken out again.
      const relief = new Float64Array(fw * fh);
      for (let j = 0; j < fh; j += 1) {
        const y = r0 - 1 + (j + 0.5) / s;
        for (let i = 0; i < fw; i += 1) {
          const p = j * fw + i;
          const amount = Math.abs(delta[p]);
          if (amount <= CHANGE_EPSILON_M) continue;
          const x = c0 - 1 + (i + 0.5) / s;
          relief[p] = amount * DETAIL_SHARE * detailNoise(x, y, s, w, seed);
        }
      }
      for (let pass = 0; pass < 2; pass += 1) {
        const means = blockMeans(relief, fw, cw, ch, s);
        for (let k = 0; k < means.length; k += 1) means[k] = -means[k];
        upsample(means, cw, ch, 0, relief, fw, fh, s, true);
      }
      for (let p = 0; p < relief.length; p += 1) delta[p] += relief[p];
    }
    // Then exactly. A cell the edit did not change stays unchanged, and a
    // cell changed one way is changed only that way: its samples leaning
    // the other way are dropped and the rest scaled to the cell's change
    // (or, where too little is left to scale, the cell takes its change
    // whole). A shift would sink the rim of a cell beside a raised one to
    // keep its mean, and the rim would read as lowered ground.
    for (let cy = 0; cy < ch; cy += 1) {
      for (let cx = 0; cx < cw; cx += 1) {
        const want = target[cy * cw + cx];
        let sum = 0;
        for (let j = cy * s; j < (cy + 1) * s; j += 1) {
          for (let i = cx * s; i < (cx + 1) * s; i += 1) {
            const p = j * fw + i;
            if (!(delta[p] * want > 0)) delta[p] = 0;
            sum += delta[p];
          }
        }
        const mean = sum / (s * s);
        if (mean === want) continue;
        const scale = mean && want / mean <= 4 ? want / mean : 0;
        for (let j = cy * s; j < (cy + 1) * s; j += 1) {
          for (let i = cx * s; i < (cx + 1) * s; i += 1) {
            const p = j * fw + i;
            delta[p] = scale ? delta[p] * scale : want;
          }
        }
      }
    }
    // Last, the exact shapes' sides: the shape is the coast, whatever the
    // cells under it smooth to.
    const side = edges && edges.length ? edgeSides(slice, s, fw, fh, edges) : null;
    if (side) {
      for (let p = 0; p < side.length; p += 1) {
        if (!side[p]) continue;
        const after = ground[p] + delta[p];
        delta[p] = (side[p] > 0 ? Math.max(after, 1) : Math.min(after, -1)) - ground[p];
      }
    }
    return { s, fw, fh, cw, ch, cols, rows, ground, delta, slice, side };
  }

  /** Each sample's side of the nearest exact-shape edge within
      EDGE_BAND_CELLS of it: 1 land, -1 sea, 0 none. `edges` are
      [{corners: [[lat, lon], ...], land}], an island's outline and a ring's
      lagoon, measured on a plane at each outline's centre as
      world/crisp_coasts.signed_distance_km measures them. As the maps do
      (crisp_coasts.agreement), an edge is drawn only through cells that
      agree with it -- land on its land side, sea on the other: where old
      land the island did not replace runs on past it, the coast there is
      the ground's. */
  function edgeSides(slice, s, fw, fh, edges) {
    const { w, h, c0, r0, kmNorth, sw, after } = slice;
    const cw = fw / s;
    const ch = fh / s;
    const side = new Int8Array(fw * fh);
    const best = new Float64Array(fw * fh).fill(Infinity);
    const band = EDGE_BAND_CELLS * kmNorth;
    // Kilometres a degree of latitude: a cell's height over its degrees.
    const k = kmNorth * h / 180;
    for (const edge of edges) {
      const corners = edge?.corners;
      if (!Array.isArray(corners) || corners.length < 3) continue;
      const lats = corners.map(c => c[0]);
      const lons = corners.map(c => c[1]);
      const centreLat = (Math.min(...lats) + Math.max(...lats)) / 2;
      const centreLon = (Math.min(...lons) + Math.max(...lons)) / 2;
      const cosC = Math.cos(centreLat * Math.PI / 180);
      const planeX = lon => ((((lon - centreLon + 180) % 360) + 360) % 360 - 180) * cosC * k;
      const vertices = corners.map(([lat, lon]) => [planeX(lon), (lat - centreLat) * k]);
      const xs = vertices.map(v => v[0]);
      const ys = vertices.map(v => v[1]);
      const [x0, x1] = [Math.min(...xs) - band, Math.max(...xs) + band];
      const [y0, y1] = [Math.min(...ys) - band, Math.max(...ys) + band];
      const land = edge.land !== false;
      // [distance to the outline, inside it] of a place on the plane.
      const measure = (x, y) => {
        let distance = Infinity;
        let inside = false;
        for (let e = 0; e < vertices.length; e += 1) {
          const [ax, ay] = vertices[(e + vertices.length - 1) % vertices.length];
          const [bx, by] = vertices[e];
          const dx = bx - ax;
          const dy = by - ay;
          const length = dx * dx + dy * dy;
          const t = length <= 0 ? 0 : Math.min(1, Math.max(0, ((x - ax) * dx + (y - ay) * dy) / length));
          distance = Math.min(distance, Math.hypot(x - ax - t * dx, y - ay - t * dy));
          if ((by > y) !== (ay > y) && x < (ax - bx) * (y - by) / (ay - by) + bx) inside = !inside;
        }
        return [distance, inside];
      };
      // Which of the patch's cells agree with the edge: a cell whose centre
      // is on its land side is land, one on its sea side is sea.
      const agrees = new Uint8Array(cw * ch);
      for (let cy = 0; cy < ch; cy += 1) {
        const y = (90 - (r0 - 1 + cy + 0.5) * 180 / h - centreLat) * k;
        for (let cx = 0; cx < cw; cx += 1) {
          const [, inside] = measure(planeX(-180 + (c0 - 1 + cx + 0.5) * 360 / w), y);
          const cellLand = after[(cy + MARGIN - 1) * sw + cx + MARGIN - 1] > 0;
          agrees[cy * cw + cx] = (inside === land) === cellLand ? 1 : 0;
        }
      }
      for (let j = 0; j < fh; j += 1) {
        const lat = 90 - (r0 - 1 + (j + 0.5) / s) * 180 / h;
        const y = (lat - centreLat) * k;
        if (y < y0 || y > y1) continue;
        for (let i = 0; i < fw; i += 1) {
          const x = planeX(-180 + (c0 - 1 + (i + 0.5) / s) * 360 / w);
          if (x < x0 || x > x1) continue;
          if (!agrees[Math.floor(j / s) * cw + Math.floor(i / s)]) continue;
          const [distance, inside] = measure(x, y);
          const p = j * fw + i;
          if (distance > band || distance >= best[p]) continue;
          best[p] = distance;
          side[p] = inside === land ? 1 : -1;
        }
      }
    }
    return side;
  }

  function heatColour(stops, metres) {
    if (metres <= stops[0][0]) return stops[0][1];
    for (let k = 1; k < stops.length; k += 1) {
      if (metres <= stops[k][0]) {
        const [m0, a] = stops[k - 1];
        const [m1, b] = stops[k];
        const t = (metres - m0) / (m1 - m0);
        return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
      }
    }
    return stops[stops.length - 1][1];
  }

  /** The relief of the changed ground, cols*s x rows*s RGBA, unmarked.
      options.view is 'terrain' (the relief in the cells' colours, where it
      changed) or 'overlay' (the light and shadow the edit adds, over a map
      in any view). */
  function shadePatch(patch, options = {}) {
    const palette = options.palette || root.AtlasSculptLive?.palette;
    const { s, fw, cols, rows, ground, delta, slice } = patch;
    const terrain = options.view !== 'overlay';
    // Exact shapes draw their sides over the terrain only (buildPatch).
    const sides = terrain ? patch.side : null;
    const width = cols * s;
    const height = rows * s;
    const pixels = new Uint8ClampedArray(width * height * 4);
    if (!palette) return { width, height, pixels };
    const { LAND_RAMP, SEA_RAMP, BELOW_SEA_LAND, rampIndex, HILLSHADE_EXAGGERATION,
      SUN_SIN, SUN_COS, SUN_SIN_AZ, SUN_COS_AZ } = palette;
    const lit = (sx, sy) => {
      const value = (SUN_SIN + SUN_COS * (SUN_SIN_AZ * sy - SUN_COS_AZ * sx)) / Math.sqrt(1 + sx * sx + sy * sy);
      return value < 0 ? 0 : value > 1 ? 1 : value;
    };
    const dyScale = HILLSHADE_EXAGGERATION / (2 * slice.kmNorth / s * 1000);
    for (let y = 0; y < height; y += 1) {
      // The ring of one cell is s samples on every side.
      const j = y + s;
      const cellRow = Math.floor(j / s) + MARGIN - 1;
      const dxScale = HILLSHADE_EXAGGERATION / (2 * slice.kmEast[cellRow] / s * 1000);
      for (let x = 0; x < width; x += 1) {
        const i = x + s;
        const p = j * fw + i;
        const change = delta[p];
        const amount = Math.abs(change);
        const edge = sides ? sides[p] : 0;
        if (amount <= CHANGE_EPSILON_M && !edge) continue;
        const o = (y * width + x) * 4;
        const after = ground[p] + change;
        const sx = (ground[p + 1] + delta[p + 1] - ground[p - 1] - delta[p - 1]) * dxScale;
        const sy = (ground[p + fw] + delta[p + fw] - ground[p - fw] - delta[p - fw]) * dyScale;
        const light = lit(sx, sy);
        if (terrain) {
          const cell = cellRow * slice.sw + Math.floor(i / s) + MARGIN - 1;
          const land = edge ? edge > 0 : !(after <= 0 && slice.wet[cell] === 1);
          const ramp = land ? LAND_RAMP : SEA_RAMP;
          const k = rampIndex(ramp, after);
          const tone = land && after < 0 ? BELOW_SEA_LAND : null;
          let factor = land ? (light - 0.5) * 0.75 + 1 : (light - 0.5) * 0.35 + 1;
          factor = land ? Math.min(1.4, Math.max(0.4, factor)) : Math.min(1.2, Math.max(0.7, factor));
          pixels[o] = (tone ? tone[0] : ramp.table[k]) * factor;
          pixels[o + 1] = (tone ? tone[1] : ramp.table[k + 1]) * factor;
          pixels[o + 2] = (tone ? tone[2] : ramp.table[k + 2]) * factor;
          // Fades in over the first two metres, so the patch meets the
          // ground drawn under it where the change runs out.
          pixels[o + 3] = edge ? 255 : 255 * Math.min(1, amount / 2);
        } else {
          const bx = (ground[p + 1] - ground[p - 1]) * dxScale;
          const by = (ground[p + fw] - ground[p - fw]) * dyScale;
          const added = light - lit(bx, by);
          const shade = added > 0 ? 255 : 0;
          pixels[o] = shade;
          pixels[o + 1] = shade;
          pixels[o + 2] = shade;
          pixels[o + 3] = 255 * Math.min(0.62, Math.abs(added) * 1.6);
        }
      }
    }
    return { width, height, pixels };
  }

  /** Lay the "changed here" mark on pixel o of `pixels`: a hatch, rising
      stripes where the ground rose and falling where it sank, `period`
      screen pixels apart at screen pixel (x, y); or a heat colour by the
      metres changed. Over the terrain it tints; over a map it is alpha. */
  function markPixel(pixels, o, change, x, y, mark, period, terrain) {
    const amount = Math.abs(change);
    if (amount < MARK_FROM_M || mark === 'none') return;
    const raised = change > 0;
    let tint;
    let mix;
    if (mark === 'heat') {
      tint = heatColour(raised ? HEAT_RAISED : HEAT_LOWERED, amount);
      // Light enough that the relief under it still reads.
      mix = 0.25 + 0.3 * Math.min(1, amount / 60);
    } else {
      tint = raised ? RAISED : LOWERED;
      const band = Math.max(1, Math.round(period * 0.3));
      const diagonal = raised ? x + y : x - y + period * 1000000;
      const stripe = diagonal % period < band;
      mix = (stripe ? 0.62 : 0.1) * (0.35 + 0.65 * Math.min(1, Math.sqrt(amount / 400)));
    }
    const alpha = pixels[o + 3] / 255;
    if (terrain) {
      pixels[o] += (tint[0] - pixels[o]) * mix;
      pixels[o + 1] += (tint[1] - pixels[o + 1]) * mix;
      pixels[o + 2] += (tint[2] - pixels[o + 2]) * mix;
      pixels[o + 3] = 255 * Math.max(alpha, mix);
      return;
    }
    const total = mix + alpha * (1 - mix);
    pixels[o] = (tint[0] * mix + pixels[o] * alpha * (1 - mix)) / total;
    pixels[o + 1] = (tint[1] * mix + pixels[o + 1] * alpha * (1 - mix)) / total;
    pixels[o + 2] = (tint[2] * mix + pixels[o + 2] * alpha * (1 - mix)) / total;
    pixels[o + 3] = 255 * total;
  }

  /* A shaped projection's inverse is solved on a lattice this many pixels
     apart and interpolated between, exactly only where the lattice meets
     the sheet's edge: the lens is smooth across one tile. */
  const WARP_STEP = 8;

  /** The tile drawn at the screen's pixels: warp.width x warp.height
      pixels covering the sheet fractions warp.x0..x1, warp.y0..y1, each
      sampled between the tile's samples, then marked in screen pixels so
      the hatch is as fine at every zoom. `inverse(fx, fy)` gives {lat, lon}
      on the sheet, or null off it. */
  function warpPicture(picture, patch, warp, inverse, options = {}) {
    const { width, height, x0, y0, x1, y1 } = warp;
    const { s, fw, delta, slice } = patch;
    const { w, h, c0, r0 } = slice;
    const out = new Uint8ClampedArray(width * height * 4);
    const source = picture.pixels;
    const pw = picture.width;
    const ph = picture.height;
    const terrain = options.view !== 'overlay';
    const mark = options.mark || 'hatch';
    const period = Math.max(4, Math.round(options.hatchPx || 8));
    // Screen pixels from the sheet's corner, so neighbouring tiles' stripes
    // meet.
    const originX = Math.round(x0 / (x1 - x0) * width);
    const originY = Math.round(y0 / (y1 - y0) * height);
    // The tile's cells, from a point on the sheet: columns taken the short
    // way round the world from the tile's first.
    const local = (px, py) => {
      const point = inverse(x0 + (px + 0.5) / width * (x1 - x0), y0 + (py + 0.5) / height * (y1 - y0));
      if (!point) return null;
      let column = ((point.lon + 180) / 360 * w - c0) % w;
      if (column < 0) column += w;
      if (column > w / 2) column -= w;
      return [column, (90 - point.lat) / 180 * h - r0];
    };
    const gw = Math.ceil(width / WARP_STEP) + 1;
    const gh = Math.ceil(height / WARP_STEP) + 1;
    const lattice = new Array(gw * gh);
    for (let gy = 0; gy < gh; gy += 1) {
      for (let gx = 0; gx < gw; gx += 1) {
        lattice[gy * gw + gx] = local(Math.min(gx * WARP_STEP, width - 1), Math.min(gy * WARP_STEP, height - 1));
      }
    }
    for (let y = 0; y < height; y += 1) {
      const gy = Math.min(gh - 2, Math.floor(y / WARP_STEP));
      const yA = gy * WARP_STEP;
      const yB = Math.min((gy + 1) * WARP_STEP, height - 1);
      const ty = yB > yA ? (y - yA) / (yB - yA) : 0;
      for (let x = 0; x < width; x += 1) {
        const gx = Math.min(gw - 2, Math.floor(x / WARP_STEP));
        const a = lattice[gy * gw + gx];
        const b = lattice[gy * gw + gx + 1];
        const c = lattice[(gy + 1) * gw + gx];
        const d = lattice[(gy + 1) * gw + gx + 1];
        let cell;
        if (a && b && c && d && Math.abs(a[0] - d[0]) < w / 4) {
          const xA = gx * WARP_STEP;
          const xB = Math.min((gx + 1) * WARP_STEP, width - 1);
          const tx = xB > xA ? (x - xA) / (xB - xA) : 0;
          cell = [
            (a[0] * (1 - tx) + b[0] * tx) * (1 - ty) + (c[0] * (1 - tx) + d[0] * tx) * ty,
            (a[1] * (1 - tx) + b[1] * tx) * (1 - ty) + (c[1] * (1 - tx) + d[1] * tx) * ty,
          ];
        } else {
          cell = local(x, y);
          if (!cell) continue;
        }
        // Bilinear between the tile's own samples.
        const u = cell[0] * s - 0.5;
        const v = cell[1] * s - 0.5;
        if (u < -0.5 || v < -0.5 || u > pw - 0.5 || v > ph - 0.5) continue;
        const ua = Math.max(0, Math.min(pw - 1, Math.floor(u)));
        const va = Math.max(0, Math.min(ph - 1, Math.floor(v)));
        const ub = Math.min(pw - 1, ua + 1);
        const vb = Math.min(ph - 1, va + 1);
        const fx = Math.max(0, Math.min(1, u - ua));
        const fy = Math.max(0, Math.min(1, v - va));
        const w00 = (1 - fx) * (1 - fy);
        const w10 = fx * (1 - fy);
        const w01 = (1 - fx) * fy;
        const w11 = fx * fy;
        const o = (y * width + x) * 4;
        const p00 = (va * pw + ua) * 4;
        const p10 = (va * pw + ub) * 4;
        const p01 = (vb * pw + ua) * 4;
        const p11 = (vb * pw + ub) * 4;
        for (let k = 0; k < 4; k += 1) {
          out[o + k] = source[p00 + k] * w00 + source[p10 + k] * w10 + source[p01 + k] * w01 + source[p11 + k] * w11;
        }
        // The change here, from the patch's samples (s past its ring).
        const change = delta[(va + s) * fw + ua + s] * w00 + delta[(va + s) * fw + ub + s] * w10
          + delta[(vb + s) * fw + ua + s] * w01 + delta[(vb + s) * fw + ub + s] * w11;
        markPixel(out, o, change, originX + x, originY + y, mark, period, terrain);
      }
    }
    return { width, height, pixels: out };
  }

  /** Slice, refine and shade one tile, and lay it on the sheet where
      slice.warp says, at the screen's pixels: what the worker does per
      tile. A flat sheet (warp.flat) is degrees on both axes, turned by
      warp.centre; any other is the projection's own inverse. */
  function renderTile(slice, s, options = {}) {
    const patch = buildPatch(slice, s, options.seed || 0, options.edges || null);
    const picture = shadePatch(patch, options);
    const warp = slice.warp || options.warp;
    if (!warp) return picture;
    const projection = root.AtlasMapProjection;
    const centre = warp.centre || 0;
    const inverse = warp.flat
      ? (fx, fy) => ({ lon: fx * 360 - 180 + centre, lat: 90 - fy * 180 })
      : (fx, fy) => {
        const point = projection?.fromFraction(warp.id, fx, fy);
        return point ? { lat: point.lat, lon: point.lon + centre } : null;
      };
    return warpPicture(picture, patch, warp, inverse, options);
  }

  /** Where the change crosses +level (sign 1) or -level (sign -1), as line
      segments [u0, v0, u1, v1, ...] in grid cells (u = c, v = r at a cell's
      centre), by marching squares over rows r0..r1 and columns c0..c1. */
  function contourSegments(w, h, saved, current, level, sign, box = null) {
    const r0 = Math.max(0, box ? box.r0 : 0);
    const r1 = Math.min(h - 1, box ? box.r1 : h - 1);
    const c0 = Math.max(0, box ? box.c0 : 0);
    const c1 = Math.min(w - 1, box ? box.c1 : w - 1);
    const value = (r, c) => {
      const i = r * w + c;
      return sign * (current[i] - saved[i]) - level;
    };
    const still = (r, c) => {
      const i = r * w + c;
      return !(Math.abs(current[i] - saved[i]) > CHANGE_EPSILON_M);
    };
    const out = [];
    // Where the line crosses from one cell centre to the next. Between a
    // changed cell and one the edit did not touch it goes no further than
    // their shared edge: the change stops at the cells it changed, as the
    // fine patch draws it, however smoothly the cells blend between them.
    const cross = (a, b, aStill, bStill) => {
      const t = a === b ? 0.5 : a / (a - b);
      if (bStill && !aStill) return Math.min(t, 0.5);
      if (aStill && !bStill) return Math.max(t, 0.5);
      return t;
    };
    for (let r = r0; r < r1; r += 1) {
      for (let c = c0; c < c1; c += 1) {
        const tl = value(r, c);
        const tr = value(r, c + 1);
        const br = value(r + 1, c + 1);
        const bl = value(r + 1, c);
        const code = (tl > 0 ? 8 : 0) | (tr > 0 ? 4 : 0) | (br > 0 ? 2 : 0) | (bl > 0 ? 1 : 0);
        if (code === 0 || code === 15) continue;
        const [sTl, sTr, sBr, sBl] = [still(r, c), still(r, c + 1), still(r + 1, c + 1), still(r + 1, c)];
        // The four edges' crossings: top, right, bottom, left.
        const top = [c + cross(tl, tr, sTl, sTr), r];
        const right = [c + 1, r + cross(tr, br, sTr, sBr)];
        const bottom = [c + cross(bl, br, sBl, sBr), r + 1];
        const left = [c, r + cross(tl, bl, sTl, sBl)];
        const centre = (tl + tr + br + bl) / 4 > 0;
        const lines = {
          1: [[left, bottom]], 2: [[bottom, right]], 3: [[left, right]], 4: [[top, right]],
          5: centre ? [[left, top], [bottom, right]] : [[left, bottom], [top, right]],
          6: [[top, bottom]], 7: [[left, top]], 8: [[left, top]], 9: [[top, bottom]],
          10: centre ? [[top, right], [left, bottom]] : [[left, top], [bottom, right]],
          11: [[top, right]], 12: [[left, right]], 13: [[bottom, right]], 14: [[left, bottom]],
        }[code];
        for (const [a, b] of lines) out.push(a[0], a[1], b[0], b[1]);
      }
    }
    return out;
  }

  return {
    TILE, MARGIN, MAX_SUB, SAMPLE_BUDGET, CHANGE_EPSILON_M, MARK_FROM_M,
    subsampleFor, changedTiles, sliceTile, buildPatch, shadePatch, markPixel, warpPicture, renderTile,
    blockMeans, contourSegments, edgeSides, EDGE_BAND_CELLS,
  };
}));
