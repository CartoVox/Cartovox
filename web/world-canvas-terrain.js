/* Heightfield coasts, mountains, starter shapes and conserved HD grids. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasTerrain = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function terrainModule() {
    'use strict';
    const {
      clamp01, mulberry32, smoothstep, valueNoise, wrapX,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    const {
      ABYSS_LEVEL, CANVAS_HEIGHT, CANVAS_WIDTH, HD_MAX_FACTOR, HD_MAX_HEIGHT, HD_MAX_WIDTH,
      ISLAND_FLOOR, ISLAND_GAIN, ISLAND_TOP, LAND_LEVEL, OCEAN_LEVEL, RANGE_BASE, SEA_LEVEL,
      TEMPLATES,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;


    /* Even-odd scanline fill of one closed outline into a byte mask. The
       canvas wraps east to west, so x is wrapped rather than clipped. */
    function rasterOutline(points, width, height, mask) {
      const n = points.length;
      if (n < 3) return;
      let minY = height; let maxY = -1;
      for (const point of points) { minY = Math.min(minY, point[1]); maxY = Math.max(maxY, point[1]); }
      const y0 = Math.max(0, Math.floor(minY));
      const y1 = Math.min(height - 1, Math.ceil(maxY));
      const crossings = [];
      for (let py = y0; py <= y1; py += 1) {
        const yc = py + 0.5;
        crossings.length = 0;
        for (let i = 0; i < n; i += 1) {
          const a = points[i];
          const b = points[(i + 1) % n];
          if ((a[1] <= yc && b[1] > yc) || (b[1] <= yc && a[1] > yc)) {
            crossings.push(a[0] + (yc - a[1]) / (b[1] - a[1]) * (b[0] - a[0]));
          }
        }
        crossings.sort((u, v) => u - v);
        for (let c = 0; c + 1 < crossings.length; c += 2) {
          const xs = Math.max(-width, Math.round(crossings[c]));
          const xe = Math.min(2 * width, Math.round(crossings[c + 1]) - 1);
          for (let px = xs; px <= xe; px += 1) mask[py * width + wrapX(px, width)] = 1;
        }
      }
    }


    /* A separable box blur of a mask, wrapping in x, returning 0..1. */
    function blurMask(mask, width, height, radius) {
      const r = Math.max(1, Math.round(radius));
      const tmp = new Float32Array(width * height);
      const out = new Float32Array(width * height);
      const span = 2 * r + 1;
      for (let y = 0; y < height; y += 1) {
        const row = y * width;
        let acc = 0;
        for (let k = -r; k <= r; k += 1) acc += mask[row + wrapX(k, width)];
        for (let x = 0; x < width; x += 1) {
          tmp[row + x] = acc / span;
          acc += mask[row + wrapX(x + r + 1, width)] - mask[row + wrapX(x - r, width)];
        }
      }
      for (let x = 0; x < width; x += 1) {
        let acc = 0;
        for (let k = -r; k <= r; k += 1) acc += tmp[Math.min(height - 1, Math.max(0, k)) * width + x];
        for (let y = 0; y < height; y += 1) {
          out[y * width + x] = acc / span;
          const add = Math.min(height - 1, y + r + 1);
          const drop = Math.max(0, y - r);
          acc += tmp[add * width + x] - tmp[drop * width + x];
        }
      }
      return out;
    }


    /* Fill closed outlines with land, or cut them as water, with the kernel
       the Land and Water brushes use: a soft band hugging the drawn line,
       and nothing beyond it touched. The first version raised a fixed
       16-pixel shelf around every fill and flattened any land near a cut,
       which left a ring no brush ever makes -- "removing land with the
       outline tool leaves marks behind, adding it leaves an extra line".

       `options.exact` (the Outline tool's Exact shape box) keeps the drawn
       line itself as the coast: every pixel whose centre the outline holds
       is filled, none beyond it is touched, and the fill is level lowland
       or open sea with no noise along the shore. `options.overwrite`
       replaces the ground instead of building on it, as the Sculptor's
       Overwrite does: inside, higher ground comes down to lowland (or deep
       sea up to the ocean floor), and round a land fill, old land the
       outline does not cover goes under the sea, fading back into the old
       ground over the margin's outer part, so a coast drawn over an old one
       is the new coast alone. */
    function fillOutlines(field, width, height, outlines, mode = 'land', seed = 1,
                          feather = 2.5, options = {}) {
      const exact = Boolean(options.exact);
      const overwrite = Boolean(options.overwrite);
      const mask = new Uint8Array(width * height);
      outlines.forEach(outline => rasterOutline(outline.points, width, height, mask));
      const soft = exact ? null : blurMask(mask, width, height, Math.max(1, feather));
      // How far round a land fill Overwrite clears the old coast: a few
      // shores' widths, never less than a few pixels.
      const margin = overwrite && mode === 'land' ? Math.max(6, feather * 3) : 0;
      const near = margin ? blurMask(mask, width, height, margin) : null;
      let x0 = width; let y0 = height; let x1 = -1; let y1 = -1; let changed = false;
      // The depth the Water brush returns land to, so a cut reads as the
      // same sea as the ocean beside it rather than a paler patch.
      const waterFloor = OCEAN_LEVEL;
      for (let y = 0; y < height; y += 1) {
        for (let x = 0; x < width; x += 1) {
          const i = y * width + x;
          // The blurred mask is one half on the drawn line. The ramps are
          // offset so that open ocean filled to lowland (or lowland cut to
          // ocean) crosses sea level on the line itself: the coast lands
          // where it was traced, not a feather's width inside it.
          const weight = exact ? mask[i] : mode === 'land'
            ? smoothstep(0.1, 0.7, soft[i]) : smoothstep(0.3, 0.9, soft[i]);
          // The share of the old ground Overwrite puts under the sea: all
          // of it near the line, none at the margin's edge.
          const clear = near && !mask[i] ? smoothstep(0, 0.15, near[i]) * (1 - weight) : 0;
          if (weight <= 0 && clear <= 0) continue;
          const current = field[i];
          let next = current;
          if (mode === 'land') {
            const texture = exact ? 0
              : (valueNoise(x / width * 40, y / height * 20, 40, seed) - 0.5) * 0.05;
            const target = LAND_LEVEL + texture;
            if (current < target || overwrite) next = current + (target - current) * weight;
            if (clear > 0) next += (Math.min(next, waterFloor) - next) * clear;
          } else if (current > waterFloor || overwrite) {
            next = current - (current - waterFloor) * weight;
          }
          if (next !== current) {
            field[i] = clamp01(next);
            changed = true;
            if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
          }
        }
      }
      return changed ? { x0, y0, x1, y1, changed } : null;
    }


    /* Break straight coasts into inlets and headlands: fractal noise, spent
       only in the band around sea level so the interior keeps its relief. */
    function roughenCoasts(field, width, height, seed = 1, amount = 12) {
      /* Domain warp: every cell near the shore reads its height from a
         nearby point chosen by low-frequency noise, so the coastline itself
         wanders into inlets and headlands instead of the ground merely
         getting bumpy. Two octaves so bays carry smaller notches. */
      const band = 0.2;
      const source = Float32Array.from(field);
      let changed = false;
      for (let y = 0; y < height; y += 1) {
        for (let x = 0; x < width; x += 1) {
          const i = y * width + x;
          const d = source[i] - SEA_LEVEL;
          if (Math.abs(d) >= band) continue;
          const weight = 1 - Math.abs(d) / band;
          const u = x / width; const v = y / height;
          const dx = (valueNoise(u * 36, v * 18, 36, seed) - 0.5) * 2 * amount
            + (valueNoise(u * 110, v * 55, 110, seed + 5) - 0.5) * amount * 0.6;
          const dy = (valueNoise(u * 36, v * 18 + 0.37, 36, seed + 11) - 0.5) * 2 * amount
            + (valueNoise(u * 110, v * 55 + 0.61, 110, seed + 17) - 0.5) * amount * 0.6;
          const sx = wrapX(Math.round(x + dx * weight), width);
          const sy = Math.min(height - 1, Math.max(0, Math.round(y + dy * weight)));
          const next = source[sy * width + sx];
          if (next !== field[i]) { field[i] = next; changed = true; }
        }
      }
      return changed;
    }

    function raiseRange(layer, width, height, points, options = {}) {
      if (!Array.isArray(points) || points.length < 2) return null;
      const half = Math.max(4, Number(options.halfWidth) || 30);
      const reach = half * 1.9;
      const crest = 0.16 + 0.26 * clamp01(Number(options.strength ?? 0.7));
      const seed = Number(options.seed) || 1;
      const joinStart = Boolean(options.joinStart);
      const joinEnd = Boolean(options.joinEnd);
      const lengths = [0];
      for (let i = 1; i < points.length; i += 1) {
        lengths.push(lengths[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]));
      }
      const total = lengths[lengths.length - 1] || 1;
      let bx0 = Infinity; let by0 = Infinity; let bx1 = -Infinity; let by1 = -Infinity;
      for (const point of points) {
        bx0 = Math.min(bx0, point[0]); bx1 = Math.max(bx1, point[0]);
        by0 = Math.min(by0, point[1]); by1 = Math.max(by1, point[1]);
      }
      const x0 = Math.floor(bx0 - reach); const x1 = Math.ceil(bx1 + reach);
      const y0 = Math.max(0, Math.floor(by0 - reach)); const y1 = Math.min(height - 1, Math.ceil(by1 + reach));
      let changed = false;
      for (let py = y0; py <= y1; py += 1) {
        for (let px = x0; px <= x1; px += 1) {
          const cx = px + 0.5; const cy = py + 0.5;
          let best = Infinity; let along = 0;
          for (let i = 1; i < points.length; i += 1) {
            const ax = points[i - 1][0]; const ay = points[i - 1][1];
            const dx = points[i][0] - ax; const dy = points[i][1] - ay;
            const len2 = dx * dx + dy * dy || 1;
            const t = Math.max(0, Math.min(1, ((cx - ax) * dx + (cy - ay) * dy) / len2));
            const d = Math.hypot(cx - (ax + dx * t), cy - (ay + dy * t));
            if (d < best) { best = d; along = (lengths[i - 1] + t * Math.sqrt(len2)) / total; }
          }
          if (best > reach) continue;
          const index = py * width + wrapX(px, width);
          const wobble = (valueNoise(px / width * 90, py / height * 45, 90, seed + 3) - 0.5) * half * 0.5;
          const u = clamp01((best + wobble) / half);
          const taper = (joinStart ? 1 : smoothstep(0, 0.1, along))
            * (joinEnd ? 1 : smoothstep(1, 0.9, along));
          const peaks = 0.65 + 0.7 * valueNoise(px / width * 70, py / height * 35, 70, seed);
          const ridge = u < 1 ? Math.pow(1 - u * u, 1.6) * crest * peaks : 0;
          const base = RANGE_BASE * Math.pow(1 - clamp01(best / reach), 1.5);
          const uplift = (ridge + base) * taper;
          if (uplift > layer[index]) { layer[index] = uplift; changed = true; }
        }
      }
      return changed ? { x0, y0, x1, y1, changed } : null;
    }


    /* The nearest point on any existing range spine, when one is within
       `tolerance` canvas pixels -- where a new range's end snaps to join. */
    function rangeSnapPoint(ranges, point, tolerance, except = -1) {
      let best = null;
      let bestDistance = tolerance;
      ranges.forEach((range, index) => {
        if (index === except) return;
        const spine = range.points || [];
        for (let i = 0; i < spine.length; i += 1) {
          const d = Math.hypot(spine[i][0] - point[0], spine[i][1] - point[1]);
          if (d < bestDistance) { bestDistance = d; best = [spine[i][0], spine[i][1]]; }
        }
        for (let i = 1; i < spine.length; i += 1) {
          const [ax, ay] = spine[i - 1];
          const dx = spine[i][0] - ax; const dy = spine[i][1] - ay;
          const len2 = dx * dx + dy * dy;
          if (!len2) continue;
          const t = Math.max(0, Math.min(1, ((point[0] - ax) * dx + (point[1] - ay) * dy) / len2));
          const x = ax + dx * t; const y = ay + dy * t;
          const d = Math.hypot(x - point[0], y - point[1]);
          // A vertex within reach wins over a segment only a little nearer.
          if (d < bestDistance * 0.7) {
            bestDistance = d;
            best = [Math.round(x * 100) / 100, Math.round(y * 100) / 100];
          }
        }
      });
      return best;
    }

    function islandHeightOf(mass) {
      return ISLAND_FLOOR + (ISLAND_TOP - ISLAND_FLOOR) * (1 - Math.exp(-ISLAND_GAIN * mass));
    }

    function islandMassOf(height) {
      if (!(height > ISLAND_FLOOR)) return 0;
      const f = Math.min(0.995, (height - ISLAND_FLOOR) / (ISLAND_TOP - ISLAND_FLOOR));
      return -Math.log(1 - f) / ISLAND_GAIN;
    }

    function sprinkleIslands(field, width, height, cx, cy, radius, strength, seed, options = {}) {
      const random = mulberry32(seed);
      const rough = clamp01(Number(options.rough ?? 0));
      const wrap = options.wrap !== false;
      const base = options.base || Float32Array.from(field);
      const mass = options.mass || new Float32Array(width * height);
      const power = clamp01(Number(strength ?? 0.7));
      let bx0 = Infinity; let by0 = Infinity; let bx1 = -Infinity; let by1 = -Infinity;
      /* Overwrite (the Islands tool's box): under the brush, old land and
         shallows go down to the open ocean's floor before the islets rise,
         fading out over the brush's outer fifth, so the islets stand alone
         in the sea instead of joining the coast beneath them. The stroke's
         base is cleared as it goes, so later dabs build on cleared ground. */
      const cleared = options.overwrite ? new Set() : null;
      if (cleared) {
        const x0 = Math.floor(cx - radius); const x1 = Math.ceil(cx + radius);
        const y0 = Math.max(0, Math.floor(cy - radius)); const y1 = Math.min(height - 1, Math.ceil(cy + radius));
        for (let py = y0; py <= y1; py += 1) {
          for (let px = x0; px <= x1; px += 1) {
            if (!wrap && (px < 0 || px >= width)) continue;
            const reach = Math.hypot(px + 0.5 - cx, py + 0.5 - cy) / radius;
            if (reach >= 1) continue;
            const index = py * width + (wrap ? wrapX(px, width) : px);
            const ground = base[index];
            if (!(ground > OCEAN_LEVEL)) continue;
            base[index] = ground + (OCEAN_LEVEL - ground) * smoothstep(1, 0.8, reach);
            cleared.add(index);
            if (px < bx0) bx0 = px; if (px > bx1) bx1 = px;
            if (py < by0) by0 = py; if (py > by1) by1 = py;
          }
        }
      }
      // Rougher brushes scatter more, smaller islets.
      const count = Math.max(1, Math.round((1 + radius / 18) * (0.5 + power) * (1 + rough * 0.8)));
      // Coast noise at the scale of the brush, shared by every islet in it,
      // so neighbouring islets fray along one coherent coastline.
      const edgeScale = Math.max(3, radius * 0.24);
      const period = Math.max(1, Math.round(width / edgeScale));
      const wobble = 0.1 + rough * 0.55;
      const noiseSeed = (Number(options.noiseSeed ?? seed) || 1) >>> 0;
      for (let k = 0; k < count; k += 1) {
        const angle = random() * Math.PI * 2;
        const distance = Math.sqrt(random()) * radius * 0.85;
        const size = Math.max(2.5, radius * (0.07 + random() * 0.14) * (1 - rough * 0.25));
        // The mound's reach: its coast sits a little past half of it.
        const reach = size * 1.8;
        const amplitude = (0.75 + 0.5 * power) * (0.8 + random() * 0.4);
        // Elongated a little, at a random bearing, so islets are not discs.
        const stretch = 1 + random() * (0.35 + rough * 0.5);
        const bearing = random() * Math.PI;
        const cosB = Math.cos(bearing); const sinB = Math.sin(bearing);
        const ix = cx + Math.cos(angle) * distance;
        const iy = cy + Math.sin(angle) * distance;
        const extent = reach * stretch * (1 + wobble);
        const x0 = Math.floor(ix - extent); const x1 = Math.ceil(ix + extent);
        const y0 = Math.max(0, Math.floor(iy - extent)); const y1 = Math.min(height - 1, Math.ceil(iy + extent));
        for (let py = y0; py <= y1; py += 1) {
          for (let px = x0; px <= x1; px += 1) {
            if (!wrap && (px < 0 || px >= width)) continue;
            const column = wrap ? wrapX(px, width) : px;
            const dx = px + 0.5 - ix; const dy = py + 0.5 - iy;
            const along = (dx * cosB + dy * sinB) / stretch;
            const across = -dx * sinB + dy * cosB;
            let t = Math.hypot(along, across) / reach;
            if (t >= 1 + wobble) continue;
            const u = column / edgeScale; const v = py / edgeScale;
            const n = valueNoise(u, v, period, noiseSeed + 71) * 0.6
              + valueNoise(u * 2.1, v * 2.1, period * 2, noiseSeed + 73) * 0.3
              + valueNoise(u * 4.3, v * 4.3, period * 4, noiseSeed + 79) * 0.1;
            t = Math.max(0, t + wobble * (n - 0.5) * 2);
            if (t >= 1) continue;
            const q = 1 - t * t;
            const index = py * width + column;
            mass[index] += amplitude * q * q;
            if (px < bx0) bx0 = px; if (px > bx1) bx1 = px;
            if (py < by0) by0 = py; if (py > by1) by1 = py;
          }
        }
      }
      if (!Number.isFinite(bx0)) {
        return {
          x0: Math.floor(cx), y0: Math.floor(cy), x1: Math.floor(cx), y1: Math.floor(cy),
          changed: false,
        };
      }
      let changed = false;
      for (let py = by0; py <= by1; py += 1) {
        for (let px = bx0; px <= bx1; px += 1) {
          if (!wrap && (px < 0 || px >= width)) continue;
          const index = py * width + (wrap ? wrapX(px, width) : px);
          if (!(mass[index] > 0) && !cleared?.has(index)) continue;
          const ground = base[index];
          // A cleared cell no islet reaches is the cleared sea floor itself.
          const next = Math.fround(clamp01(mass[index] > 0 ? Math.max(ground,
            islandHeightOf(islandMassOf(ground) + mass[index])) : ground));
          if (next !== field[index]) {
            field[index] = next;
            changed = true;
          }
        }
      }
      return { x0: bx0, y0: by0, x1: bx1, y1: by1, changed };
    }


    /* Thermal weathering: ground steeper than the talus angle sheds material
       downhill. A few passes turn painted walls into slopes and give ranges
       their foothills, without touching the sea floor. */
    function weatherField(field, width, height, passes = 12, talus = null, rate = 0.6) {
      /* The talus angle is per cell, so it scales with the canvas: a finer
         canvas has gentler steps for the same slope. */
      const slopeLimit = talus == null ? 0.014 * (1024 / Math.max(1, width)) : talus;
      let changed = false;
      const delta = new Float32Array(width * height);
      for (let pass = 0; pass < passes; pass += 1) {
        delta.fill(0);
        for (let y = 0; y < height; y += 1) {
          for (let x = 0; x < width; x += 1) {
            const i = y * width + x;
            const h = field[i];
            if (h <= SEA_LEVEL - 0.02) continue;
            let lowest = h; let target = -1;
            const neighbours = [
              y > 0 ? i - width : -1, y < height - 1 ? i + width : -1,
              y * width + wrapX(x - 1, width), y * width + wrapX(x + 1, width),
            ];
            for (const n of neighbours) {
              if (n >= 0 && field[n] < lowest) { lowest = field[n]; target = n; }
            }
            const drop = h - lowest;
            if (target < 0 || drop <= slopeLimit) continue;
            const move = (drop - slopeLimit) * rate * 0.5;
            delta[i] -= move;
            delta[target] += move;
          }
        }
        for (let i = 0; i < field.length; i += 1) {
          if (delta[i] !== 0) { field[i] = clamp01(field[i] + delta[i]); changed = true; }
        }
      }
      return changed;
    }


    /* Bilinear resample of the heightfield to a new canvas size. */
    function resampleField(field, width, height, newWidth, newHeight) {
      const out = new Float32Array(newWidth * newHeight);
      for (let y = 0; y < newHeight; y += 1) {
        const sy = Math.min(height - 1, (y + 0.5) * height / newHeight - 0.5);
        const y0 = Math.max(0, Math.floor(sy)); const y1 = Math.min(height - 1, y0 + 1); const fy = sy - y0;
        for (let x = 0; x < newWidth; x += 1) {
          const sx = (x + 0.5) * width / newWidth - 0.5;
          const x0 = Math.floor(sx); const fx = sx - x0;
          const xa = wrapX(x0, width); const xb = wrapX(x0 + 1, width);
          const top = field[y0 * width + xa] * (1 - fx) + field[y0 * width + xb] * fx;
          const bottom = field[y1 * width + xa] * (1 - fx) + field[y1 * width + xb] * fx;
          out[y * newWidth + x] = top * (1 - fy) + bottom * fy;
        }
      }
      return out;
    }


    /* ---- HD region maths ------------------------------------------------ */

    /* A rectangle of a field. The HD patch is one piece of ground, so no
       edge of it wraps. */
    function cropField(field, width, x0, y0, w, h) {
      const out = new Float32Array(w * h);
      for (let y = 0; y < h; y += 1) {
        const start = (y0 + y) * width + x0;
        out.set(field.subarray(start, start + w), y * w);
      }
      return out;
    }


    /* Bilinear enlargement by a whole factor, clamped at the edges. */
    function enlargeField(field, w, h, factor) {
      const nw = w * factor;
      const nh = h * factor;
      const out = new Float32Array(nw * nh);
      for (let y = 0; y < nh; y += 1) {
        const sy = Math.min(h - 1, Math.max(0, (y + 0.5) / factor - 0.5));
        const y0 = Math.floor(sy); const y1 = Math.min(h - 1, y0 + 1); const fy = sy - y0;
        for (let x = 0; x < nw; x += 1) {
          const sx = Math.min(w - 1, Math.max(0, (x + 0.5) / factor - 0.5));
          const x0 = Math.floor(sx); const x1 = Math.min(w - 1, x0 + 1); const fx = sx - x0;
          const top = field[y0 * w + x0] * (1 - fx) + field[y0 * w + x1] * fx;
          const bottom = field[y1 * w + x0] * (1 - fx) + field[y1 * w + x1] * fx;
          out[y * nw + x] = top * (1 - fy) + bottom * fy;
        }
      }
      return out;
    }


    /* Detail the coarse canvas never held. Fractal noise, scaled by the
       relief already present in each coarse cell's neighbourhood (a plain
       stays a plain, a range gets crags) and faded to nothing along the
       coast, so the shoreline the author drew is exactly what folds back. */
    function amplifyDetail(fine, nw, nh, coarse, w, h, factor, seed) {
      const relief = new Float32Array(w * h);
      for (let y = 0; y < h; y += 1) {
        for (let x = 0; x < w; x += 1) {
          let lo = 1; let hi = 0;
          for (let dy = -1; dy <= 1; dy += 1) {
            const yy = Math.min(h - 1, Math.max(0, y + dy));
            for (let dx = -1; dx <= 1; dx += 1) {
              const xx = Math.min(w - 1, Math.max(0, x + dx));
              const value = coarse[yy * w + xx];
              if (value < lo) lo = value;
              if (value > hi) hi = value;
            }
          }
          relief[y * w + x] = hi - lo;
        }
      }
      const fineRelief = enlargeField(relief, w, h, factor);
      const period = 1 << 20;
      const base = 1 / (factor * 3);
      let changed = 0;
      for (let y = 0; y < nh; y += 1) {
        for (let x = 0; x < nw; x += 1) {
          const i = y * nw + x;
          const value = fine[i];
          const coast = smoothstep(0.015, 0.09, Math.abs(value - SEA_LEVEL));
          if (coast <= 0) continue;
          const amplitude = (value >= SEA_LEVEL ? 0.02 + 1.3 * fineRelief[i] : 0.008) * coast;
          let noise = 0; let weight = 0.5; let frequency = base;
          for (let octave = 0; octave < 3; octave += 1) {
            noise += (valueNoise(x * frequency, y * frequency, period, seed + octave * 17) - 0.5) * weight;
            weight *= 0.5;
            frequency *= 2;
          }
          const next = clamp01(value + noise * amplitude);
          if (next !== value) { fine[i] = next; changed += 1; }
        }
      }
      return changed;
    }


    /* Fold a fine patch back: each coarse cell becomes the mean of its
       factor x factor block. */
    function foldRegion(field, width, fine, x0, y0, w, h, factor) {
      const nw = w * factor;
      const count = factor * factor;
      for (let y = 0; y < h; y += 1) {
        for (let x = 0; x < w; x += 1) {
          let sum = 0;
          for (let dy = 0; dy < factor; dy += 1) {
            const row = (y * factor + dy) * nw + x * factor;
            for (let dx = 0; dx < factor; dx += 1) sum += fine[row + dx];
          }
          field[(y0 + y) * width + x0 + x] = sum / count;
        }
      }
      return field;
    }


    /* Put the coarse means back: every factor x factor block averages to
       the canvas cell it came from, so an HD region entered and left
       without a stroke folds back to exactly the world it came from. */
    function conserveBlocks(fine, coarse, w, h, factor) {
      const nw = w * factor;
      const count = factor * factor;
      for (let y = 0; y < h; y += 1) {
        for (let x = 0; x < w; x += 1) {
          let sum = 0;
          for (let dy = 0; dy < factor; dy += 1) {
            const row = (y * factor + dy) * nw + x * factor;
            for (let dx = 0; dx < factor; dx += 1) sum += fine[row + dx];
          }
          const shift = coarse[y * w + x] - sum / count;
          if (Math.abs(shift) < 1e-7) continue;
          for (let dy = 0; dy < factor; dy += 1) {
            const row = (y * factor + dy) * nw + x * factor;
            for (let dx = 0; dx < factor; dx += 1) fine[row + dx] = clamp01(fine[row + dx] + shift);
          }
        }
      }
      return fine;
    }


    function hdFactor(w, h) {
      return Math.min(HD_MAX_FACTOR,
        Math.floor(HD_MAX_WIDTH / Math.max(1, w)),
        Math.floor(HD_MAX_HEIGHT / Math.max(1, h)));
    }

    function templateMask(kind, width, height, seed) {
      if (!TEMPLATES[kind] || kind === 'scatter' || kind === 'archipelago') return null;
      const mask = new Float32Array(width * height);
      const blob = (u, v, cx, cy, rx, ry) => Math.hypot((u - cx) / rx, (v - cy) / ry);
      for (let y = 0; y < height; y += 1) {
        const v = y / height;
        for (let x = 0; x < width; x += 1) {
          const u = x / width;
          const wobble = (valueNoise(u * 6, v * 3, 6, seed + 7) - 0.5) * 0.36;
          let r;
          if (kind === 'pangaea') r = blob(u, v, 0.5, 0.5, 0.33, 0.34);
          else if (kind === 'twin') r = Math.min(blob(u, v, 0.27, 0.46, 0.17, 0.3), blob(u, v, 0.73, 0.54, 0.17, 0.3));
          else if (kind === 'inland') r = 2.2 - blob(u, v, 0.5, 0.5, 0.26, 0.3);
          else if (kind === 'ring') r = 1 + Math.abs(blob(u, v, 0.5, 0.5, 0.36, 0.38) - 1) * 4 - 0.55;
          else r = 1.3 - Math.abs(v - 0.5) * 3.2;
          mask[y * width + x] = 1 - smoothstep(0.86, 1.14, r + wobble);
        }
      }
      return mask;
    }

    function templateField(kind, width, height, seed) {
      const spec = TEMPLATES[kind] || TEMPLATES.scatter;
      const field = starterField(width, height, seed, { landShare: spec.landShare, octaves: spec.octaves });
      const mask = templateMask(kind, width, height, seed);
      if (!mask) return field;
      for (let i = 0; i < field.length; i += 1) {
        const m = mask[i];
        field[i] = clamp01(OCEAN_LEVEL + (field[i] - OCEAN_LEVEL) * m);
      }
      return field;
    }


    /** A seeded starting planet: fractal noise cut at the percentile that
        gives the requested land share, with real relief above the coast. */
    function starterField(width = CANVAS_WIDTH, height = CANVAS_HEIGHT,
                          seed = 1, options = {}) {
      const landShare = clamp01(Number(options.landShare ?? 0.3));
      const octaves = Math.max(1, Math.min(8, Number(options.octaves) || 6));
      const basePeriod = 3;
      const noise = new Float32Array(width * height);
      const random = mulberry32(seed);
      const offsets = [];
      for (let octave = 0; octave < octaves; octave += 1) {
        offsets.push(random() * 1000);
      }
      for (let y = 0; y < height; y += 1) {
        const latitude = (0.5 - y / height) * 2;
        const polar = 1 - 0.35 * Math.pow(Math.abs(latitude), 6);
        for (let x = 0; x < width; x += 1) {
          let value = 0;
          let amplitude = 1;
          let total = 0;
          let period = basePeriod;
          for (let octave = 0; octave < octaves; octave += 1) {
            value += amplitude * valueNoise(
              (x / width) * period,
              (y / height) * (period / 2) + offsets[octave],
              period, seed + octave * 97);
            total += amplitude;
            amplitude *= 0.5;
            period *= 2;
          }
          noise[y * width + x] = (value / total) * polar;
        }
      }
      const sorted = Float32Array.from(noise).sort();
      const cut = sorted[Math.min(sorted.length - 1,
        Math.floor((1 - landShare) * sorted.length))];
      const lowest = sorted[0];
      const highest = sorted[sorted.length - 1];
      const field = new Float32Array(width * height);
      for (let i = 0; i < field.length; i += 1) {
        const value = noise[i];
        if (value < cut) {
          const depth = (cut - value) / Math.max(1e-6, cut - lowest);
          field[i] = SEA_LEVEL - 0.012 - Math.pow(depth, 0.8)
            * (SEA_LEVEL - 0.012 - ABYSS_LEVEL);
        } else {
          const rise = (value - cut) / Math.max(1e-6, highest - cut);
          field[i] = SEA_LEVEL + 0.012 + Math.pow(rise, 1.35) * 0.43;
        }
      }
      return field;
    }
    return {
      rasterOutline, blurMask, fillOutlines, roughenCoasts, raiseRange, rangeSnapPoint,
      islandHeightOf, islandMassOf, sprinkleIslands, weatherField, resampleField, cropField,
      enlargeField, amplifyDetail, foldRegion, conserveBlocks, hdFactor, templateMask,
      templateField, starterField,
    };
}));
