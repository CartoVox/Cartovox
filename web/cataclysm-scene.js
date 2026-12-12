/* CartoVox Cataclysm Lab scene: an eruption drawn live over the World map.

   The server plays the eruption (world/eruption.py, world/eruption_flows.py)
   and sends it as one sheet (world/cataclysm.py scene_image): frame by
   frame the ash aloft and the ash on the ground over a wide square about
   the vent, and under them a strip on a finer near square of the hour
   lava, pyroclastic flows and lahars reached each cell, how much of the
   cell each covers and how much of it ran there. This module blends those
   for any hour and draws them on a canvas laid over the map in its
   projection: the ash on the ground, the flows and their heat, steam where
   lava meets the sea, the cloud and its shadow, the eruption column and
   its lightning, and the towns with what befell them.

   The column, its lightning, the sparks and the churn of a flow's front
   are illustration; where the ash and the flows go, and the towns'
   readings, are the simulation's. Nothing here fetches or decides:
   cataclysm-lab.js loads the sheet, sets the hour and the towns, and says
   when to draw. */
(function attachAtlasCataclysmScene(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCataclysmScene = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function cataclysmSceneModule() {
    'use strict';
    /* Patches a side a square is warped in: each is drawn with its own
       affine map, so the square follows any projection. */
    const PATCHES = 8;
    /* The ash is drawn this many times finer than it was simulated, the
       flows this many times finer than their near square: both read
       between cells, their edges frayed by a fixed grain. */
    const DETAIL = 2;
    const FLOW_DETAIL = 2;
    const NEVER = 1e9;
    const FATE_COLOURS = Object.freeze({
      buried: '#e0442e', cut_off: '#f08a24', spoiled: '#e8c547', dusted: '#c9c3b6', safe: '#6fd08c',
    });
    const LAVA = 0;
    const FLOW = 1;
    const MUD = 2;

    /* A frame's blend weights: the two tiles either side of an hour and
       how far between them it falls. Exported for tests. */
    function framePosition(hours, endHours, frames) {
      const span = Math.max(1e-6, Number(endHours) || 1);
      const position = Math.max(0, Math.min(1, (Number(hours) || 0) / span)) * (frames - 1);
      const index = Math.min(frames - 2, Math.floor(position));
      return { index, mix: position - index };
    }

    /* A byte of the sheet's arrival tile as an hour; Infinity where the
       ground was never reached. Exported for tests. */
    function arrivalHours(byte, endHours) {
      return byte > 0 ? (byte - 1) / 253 * endHours : Infinity;
    }

    /* Lava's colour as it cools: white-yellow at the vent's mouth, orange,
       a dull red and then a dark crust, by hours since it arrived. */
    function lavaColour(age) {
      const stops = [[0, [255, 240, 170]], [1.5, [255, 168, 52]], [8, [232, 78, 22]],
        [30, [128, 34, 22]], [90, [58, 40, 38]], [400, [44, 38, 38]]];
      let i = 0;
      while (i < stops.length - 2 && age > stops[i + 1][0]) i += 1;
      const [a, ca] = stops[i];
      const [b, cb] = stops[i + 1];
      const f = Math.max(0, Math.min(1, (age - a) / (b - a)));
      return [ca[0] + (cb[0] - ca[0]) * f, ca[1] + (cb[1] - ca[1]) * f, ca[2] + (cb[2] - ca[2]) * f];
    }

    const clamp01 = value => (value <= 0 ? 0 : value >= 1 ? 1 : value);
    const smoothstep = (low, high, value) => {
      const f = clamp01((value - low) / (high - low));
      return f * f * (3 - 2 * f);
    };

    /* Where a town's name and its fate go beside its ring: the first of
       right, left, below and above that keeps clear of the boxes already
       placed, the vent and the view's edge. Exported for tests. */
    function placeLabel(x, y, width, height, taken, view, gap = 10) {
      const options = [
        [x + gap, y - height / 2], [x - gap - width, y - height / 2],
        [x - width / 2, y + gap], [x - width / 2, y - gap - height],
      ];
      const fits = ([left, top]) => left >= 2 && top >= 2 && left + width <= view.width - 2
        && top + height <= view.height - 2
        && taken.every(box => left + width <= box.left || left >= box.right
          || top + height <= box.top || top >= box.bottom);
      const [left, top] = options.find(fits) || options[0];
      return { left, top, right: left + width, bottom: top + height };
    }

    /* How far the umbrella's edge has run from the column by an hour, in
       km (world/eruption.py umbrella_at): out as the two-thirds power of
       time, to its full reach once it has spread. Exported for tests. */
    function umbrellaKm(meta, hours) {
      const share = Math.max(0, Math.min(1, hours / Math.max(Number(meta.spread_h) || 1, 1e-6)));
      return (Number(meta.umbrella_km) || 0) * Math.max(share ** (2 / 3), 0.04);
    }

    /* Where a field crosses a level: marching squares over an n x n grid
       of cell-centred values, as segments [x0, y0, x1, y1] in cell units
       (centres at whole numbers + 0.5). Exported for tests. */
    function contourSegments(values, n, level) {
      const out = [];
      const at = (x, y) => values[y * n + x];
      const cross = (a, b) => (level - a) / ((b - a) || 1e-12);
      for (let y = 0; y < n - 1; y += 1) {
        for (let x = 0; x < n - 1; x += 1) {
          const a = at(x, y); const b = at(x + 1, y); const c = at(x + 1, y + 1); const d = at(x, y + 1);
          const code = (a >= level ? 8 : 0) | (b >= level ? 4 : 0) | (c >= level ? 2 : 0) | (d >= level ? 1 : 0);
          if (code === 0 || code === 15) continue;
          const top = [x + 0.5 + cross(a, b), y + 0.5];
          const right = [x + 1.5, y + 0.5 + cross(b, c)];
          const bottom = [x + 0.5 + cross(d, c), y + 1.5];
          const left = [x + 0.5, y + 0.5 + cross(a, d)];
          const pairs = {
            1: [[left, bottom]], 2: [[bottom, right]], 3: [[left, right]], 4: [[top, right]],
            5: [[left, top], [bottom, right]], 6: [[top, bottom]], 7: [[left, top]], 8: [[left, top]],
            9: [[top, bottom]], 10: [[top, right], [left, bottom]], 11: [[top, right]], 12: [[left, right]],
            13: [[bottom, right]], 14: [[left, bottom]],
          }[code];
          for (const [p, q] of pairs) out.push([p[0], p[1], q[0], q[1]]);
        }
      }
      return out;
    }

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const node = id => doc.getElementById?.(id) || null;
      const state = {
        meta: null, frames: null, n: 0, flows: null, hours: 0, places: [], visible: false,
        motion: true, clock: 0, frameId: null, last: 0, sparks: [], bolts: [], onTick: null,
        hiddenNames: '',
      };
      let canvas = null;
      // Offscreen layers: the ash on the ground and the cloud on the wide
      // square, the flows and their heat on the near one.
      let ground = null;
      let cloud = null;
      let flowsLayer = null;
      let heat = null;
      let grain = null;
      let fine = null;
      let flowGrain = null;

      function ensureCanvas() {
        if (canvas) return canvas;
        const host = node('map-viewport');
        if (!host || typeof doc.createElement !== 'function') return null;
        canvas = doc.createElement('canvas');
        canvas.id = 'cataclysm-scene';
        canvas.className = 'cataclysm-scene hidden';
        canvas.setAttribute('aria-hidden', 'true');
        const stage = node('map-container');
        if (stage?.nextSibling && stage.parentNode === host) host.insertBefore(canvas, stage.nextSibling);
        else host.appendChild(canvas);
        return canvas;
      }

      /* The sheet as plain arrays: the frames' ash, and the flows' hours,
         cover and channels. */
      function load(meta, image) {
        const n = meta.local.cells;
        const tiles = meta.tiles;
        const sheet = doc.createElement('canvas');
        sheet.width = image.naturalWidth || image.width;
        sheet.height = image.naturalHeight || image.height;
        const ctx = sheet.getContext('2d', { willReadFrequently: true });
        ctx.drawImage(image, 0, 0);
        const pixels = ctx.getImageData(0, 0, sheet.width, sheet.height).data;
        const frames = [];
        for (let index = 0; index < meta.frames; index += 1) {
          const row = Math.floor(index / tiles);
          const col = index % tiles;
          const air = new Float32Array(n * n);
          const down = new Float32Array(n * n);
          for (let y = 0; y < n; y += 1) {
            const from = ((row * n + y) * sheet.width + col * n) * 4;
            for (let x = 0; x < n; x += 1) {
              air[y * n + x] = pixels[from + x * 4] / 255;
              down[y * n + x] = pixels[from + x * 4 + 1] / 255;
            }
          }
          frames.push({ air, down });
        }
        const flows = meta.flows ? readFlows(pixels, sheet.width, meta) : null;
        state.meta = meta;
        state.frames = frames;
        state.n = n;
        state.flows = flows;
        state.sparks = [];
        state.bolts = [];
        state.ramp = Math.max(0.2, meta.end_h * 0.01);
        const size = n * DETAIL;
        const layerOf = (side) => {
          const made = doc.createElement('canvas');
          made.width = side;
          made.height = side;
          return { canvas: made, image: made.getContext('2d').createImageData(side, side) };
        };
        ground = layerOf(size);
        cloud = layerOf(size);
        const seed = meta.local.lat * 1000 + meta.local.lon;
        grain = makeGrain(size, seed, [32, 16, 8, 4, 2]);
        fine = makeGrain(size, seed + 17, [6, 3]);
        if (flows) {
          flowsLayer = layerOf(flows.n * FLOW_DETAIL);
          heat = layerOf(Math.max(8, Math.round(flows.n / 2)));
          flowGrain = makeGrain(flows.n * FLOW_DETAIL, seed + 5, [24, 12, 6, 3]);
        }
      }

      function readFlows(pixels, width, meta) {
        const n = meta.flows.cells;
        const top = meta.flows.top;
        const kinds = [0, 1, 2].map(() => ({
          at: new Float32Array(n * n), cover: new Float32Array(n * n), channel: new Float32Array(n * n), any: false,
        }));
        const end = meta.end_h;
        for (let y = 0; y < n; y += 1) {
          const row = (top + y) * width;
          for (let x = 0; x < n; x += 1) {
            const k = y * n + x;
            for (let c = 0; c < 3; c += 1) {
              const kind = kinds[c];
              const byte = pixels[(row + x) * 4 + c];
              kind.at[k] = byte > 0 ? (byte - 1) / 253 * end : NEVER;
              kind.cover[k] = pixels[(row + n + x) * 4 + c] / 255;
              kind.channel[k] = pixels[(row + 2 * n + x) * 4 + c] / 255;
              if (kind.cover[k] > 0.3) kind.any = true;
            }
          }
        }
        // Which cells any flow touches: the rest of the square is skipped.
        const touched = new Uint8Array(n * n);
        for (let k = 0; k < n * n; k += 1) {
          if (kinds[0].cover[k] > 0.15 || kinds[1].cover[k] > 0.1 || kinds[2].cover[k] > 0.15) touched[k] = 1;
        }
        // Grown by a cell, so a pixel between two cells sees its neighbour.
        const grown = touched.slice();
        for (let y = 0; y < n; y += 1) {
          for (let x = 0; x < n; x += 1) {
            if (!touched[y * n + x]) continue;
            for (let dy = -1; dy <= 1; dy += 1) {
              for (let dx = -1; dx <= 1; dx += 1) {
                const yy = y + dy; const xx = x + dx;
                if (yy >= 0 && yy < n && xx >= 0 && xx < n) grown[yy * n + xx] = 1;
              }
            }
          }
        }
        return { n, kinds, touched: grown };
      }

      /* A fixed fractal grain, -1..1, at the given lattice steps. */
      function makeGrain(size, seed, steps) {
        let s = Math.abs(Math.floor(seed * 9301 + 49297)) % 233280 || 1;
        const random = () => { s = (s * 9301 + 49297) % 233280; return s / 233280 - 0.5; };
        const out = new Float32Array(size * size);
        const largest = steps[0];
        for (const step of steps) {
          const stride = Math.ceil(size / step) + 1;
          const lattice = Float32Array.from({ length: stride * stride }, random);
          const weight = (step / largest) ** 0.6;
          for (let y = 0; y < size; y += 1) {
            const gy = Math.floor(y / step);
            const fy = (y % step) / step;
            for (let x = 0; x < size; x += 1) {
              const gx = Math.floor(x / step);
              const fx = (x % step) / step;
              const j = gy * stride + gx;
              out[y * size + x] += weight * ((1 - fy) * (lattice[j] * (1 - fx) + lattice[j + 1] * fx)
                + fy * (lattice[j + stride] * (1 - fx) + lattice[j + stride + 1] * fx));
            }
          }
        }
        return out;
      }

      /* A tile's values read between cells, so a field is smooth at any
         zoom. */
      function between(values, n, fx, fy) {
        const x = Math.max(0, Math.min(n - 1.001, fx - 0.5));
        const y = Math.max(0, Math.min(n - 1.001, fy - 0.5));
        const x0 = Math.floor(x); const y0 = Math.floor(y);
        const tx = x - x0; const ty = y - y0;
        const i = y0 * n + x0;
        return (values[i] * (1 - tx) + values[i + 1] * tx) * (1 - ty)
          + (values[i + n] * (1 - tx) + values[i + n + 1] * tx) * ty;
      }

      /* An hour read between cells, from the cells that have one. */
      function hourBetween(values, n, fx, fy) {
        const x = Math.max(0, Math.min(n - 1.001, fx - 0.5));
        const y = Math.max(0, Math.min(n - 1.001, fy - 0.5));
        const x0 = Math.floor(x); const y0 = Math.floor(y);
        const tx = x - x0; const ty = y - y0;
        const i = y0 * n + x0;
        const corners = [values[i], values[i + 1], values[i + n], values[i + n + 1]];
        const weights = [(1 - tx) * (1 - ty), tx * (1 - ty), (1 - tx) * ty, tx * ty];
        let sum = 0; let weight = 0;
        for (let k = 0; k < 4; k += 1) {
          if (corners[k] < NEVER) { sum += corners[k] * weights[k]; weight += weights[k]; }
        }
        return weight > 0 ? sum / weight : NEVER;
      }

      /* Fade towards a square's edge, so what it holds thins away instead
         of stopping at a line. */
      function edgeFade(n, fx, fy) {
        const edge = Math.min(fx, fy, n - fx, n - fy) / (n * 0.14);
        if (edge >= 1) return 1;
        const soft = Math.max(0, edge);
        return soft * soft * (3 - 2 * soft);
      }

      /* The wide square at the current hour: the ash fallen on the ground,
         and the cloud -- a thin veil the ground shows through, and the
         umbrella with a clear edge, lit from the north-west in billows. */
      function paintAsh() {
        const meta = state.meta;
        const n = state.n;
        const size = n * DETAIL;
        const { index, mix } = framePosition(state.hours, meta.end_h, meta.frames);
        const a = state.frames[index];
        const b = state.frames[index + 1];
        const air = new Float32Array(n * n);
        const down = new Float32Array(n * n);
        for (let k = 0; k < n * n; k += 1) {
          air[k] = a.air[k] * (1 - mix) + b.air[k] * mix;
          down[k] = a.down[k] * (1 - mix) + b.down[k] * mix;
        }
        state.down = down;
        // Where the cloud's ash is centred now, km east and north of the
        // vent: the umbrella's edge is drawn about it as it drifts.
        {
          const [lo, hi] = meta.air_log || [-3, 0];
          const half = meta.local.half_km;
          let mass = 0; let east = 0; let north = 0;
          for (let k = 0; k < n * n; k += 1) {
            if (air[k] <= 0.004) continue;
            const w = 10 ** (lo + (air[k] * 255 - 1) / 254 * (hi - lo));
            mass += w;
            east += w * (((k % n) + 0.5) / n * 2 - 1) * half;
            north += w * (1 - (Math.floor(k / n) + 0.5) / n * 2) * half;
          }
          state.airCentre = mass > 0 ? [east / mass, north / mass] : [0, 0];
        }
        const below = ground.image.data;
        const above = cloud.image.data;
        const drift = state.clock * 0.6;
        const [low, high] = meta.deposit_log || [-4, 0];
        for (let y = 0; y < size; y += 1) {
          for (let x = 0; x < size; x += 1) {
            const i = y * size + x;
            const noise = grain[i];
            const twist = grain[(i + 7919) % grain.length];
            const fx = (x + 0.5 + noise * 2.6) / DETAIL;
            const fy = (y + 0.5 + twist * 2.6) / DETAIL;
            const fade = edgeFade(n, fx, fy);
            const settled = between(down, n, fx, fy);
            let alpha = 0;
            if (meta.style === 'effusive' && settled > 0.03) {
              // Lava's ash: a pale grey dusting, darker where it lies deep.
              const shade = 214 - 120 * settled ** 1.3 + noise * 10;
              below[i * 4] = shade + 4;
              below[i * 4 + 1] = shade + 1;
              below[i * 4 + 2] = shade - 4;
              alpha = Math.min(0.9, 1.1 * settled ** 0.9);
            } else if (meta.style !== 'effusive' && settled > 0.003) {
              // Drawn to darken (multiply) so the ground's relief reads
              // through: a pale blanket where a dusting fell, darker in
              // steps through each tenfold of depth (the isopachs).
              const metres = 10 ** (low + Math.max(0, settled * 255 - 1) / 254 * (high - low));
              const depth = Math.max(0, Math.min(1, (Math.log10(Math.max(metres, 1e-6)) + 3.6) / 3.6));
              const band = Math.max(0, Math.min(4, Math.log10(Math.max(metres, 1e-6)) + 3.3));
              const step = smoothstep(0.7, 1, band % 1);
              const shade = 228 - 132 * depth ** 0.8 - 10 * step + noise * 8;
              below[i * 4] = shade + 4;
              below[i * 4 + 1] = shade + 1;
              below[i * 4 + 2] = shade - 5;
              alpha = Math.min(0.92, 0.5 + 0.45 * depth) * smoothstep(-3.4, -3.1, Math.log10(Math.max(metres, 1e-6)));
            }
            below[i * 4 + 3] = alpha * fade * 255;
            const thick = between(air, n, fx, fy);
            alpha = 0;
            if (thick > 0.08) {
              // The cloud in tones by how much ash it holds: a thin tan
              // haze the land reads through at its edges and down its
              // drifting tail, thickening to bright billowed tops over the
              // column, lit on their north-west sides. The umbrella's own
              // edge is drawn crisp over it (drawUmbrella).
              const slope = between(air, n, fx - 1.4, fy - 1.4) - between(air, n, fx + 1.4, fy + 1.4);
              const lit = Math.max(-1, Math.min(1, slope * 9));
              const billow = 1 - 2 * Math.abs(grain[(i + Math.floor(drift) * 3) % grain.length]);
              const density = smoothstep(0.25, 0.95, thick + noise * 0.05);
              const light = 160 + 64 * density + 34 * lit + 34 * billow * density + 10 * noise;
              above[i * 4] = light + 12 - 6 * density;
              above[i * 4 + 1] = light + 4 - 2 * density;
              above[i * 4 + 2] = light - 12 + 4 * density;
              alpha = 0.16 * smoothstep(0.08, 0.3, thick) + 0.7 * density ** 1.3;
            }
            above[i * 4 + 3] = alpha * fade * 255;
          }
        }
        ground.canvas.getContext('2d').putImageData(ground.image, 0, 0);
        cloud.canvas.getContext('2d').putImageData(cloud.image, 0, 0);
      }

      /* The near square at the current hour: lava as a glowing channel in
         a crust that darkens behind its front, pyroclastic flows as grey
         lobes with a billowing front, lahars as mud down the channels; and
         their heat into the glow layer. */
      function paintFlows() {
        const flows = state.flows;
        const n = flows.n;
        const size = n * FLOW_DETAIL;
        const hours = state.hours;
        const ramp = state.ramp;
        const t = state.clock;
        const pixels = flowsLayer.image.data;
        pixels.fill(0);
        const [lava, flow, mud] = flows.kinds;
        const c = n / 2;
        for (let y = 0; y < size; y += 1) {
          for (let x = 0; x < size; x += 1) {
            const i = y * size + x;
            const noise = flowGrain[i];
            const twist = flowGrain[(i + 104729) % flowGrain.length];
            const fx = (x + 0.5 + noise * 0.7) / FLOW_DETAIL;
            const fy = (y + 0.5 + twist * 0.7) / FLOW_DETAIL;
            const cx = Math.min(n - 1, Math.max(0, Math.floor(fx)));
            const cy = Math.min(n - 1, Math.max(0, Math.floor(fy)));
            if (!flows.touched[cy * n + cx]) continue;
            let r = 0; let g = 0; let b = 0; let alpha = 0;
            const over = (cr, cg, cb, a) => {
              r = r * (1 - a) + cr * a; g = g * (1 - a) + cg * a; b = b * (1 - a) + cb * a;
              alpha = alpha + a * (1 - alpha);
            };
            if (mud.any) {
              const cover = between(mud.cover, n, fx, fy);
              if (cover > 0.3) {
                const age = hours - hourBetween(mud.at, n, fx, fy);
                const shown = clamp01((age + ramp) / ramp);
                if (shown > 0) {
                  const edge = smoothstep(0.38, 0.6, cover);
                  const wet = clamp01(1 - age / 36);
                  const sheen = between(mud.channel, n, fx, fy);
                  let mr = 112 - 34 * wet + 18 * sheen * wet + noise * 14;
                  let mg = 92 - 28 * wet + 14 * sheen * wet + noise * 12;
                  let mb = 70 - 20 * wet + 10 * sheen * wet + noise * 10;
                  if (age < 4 * ramp) {
                    // The front: a churning surge of tan mud.
                    const churn = 0.5 + 0.5 * Math.sin(t * 6 + noise * 9 + twist * 5);
                    const k = 1 - Math.max(0, age) / (4 * ramp);
                    mr += (78 + 40 * churn) * k; mg += (62 + 30 * churn) * k; mb += (40 + 18 * churn) * k;
                  }
                  over(mr, mg, mb, 0.94 * edge * shown);
                }
              }
            }
            if (flow.any) {
              const cover = between(flow.cover, n, fx, fy);
              if (cover > 0.2) {
                const age = hours - hourBetween(flow.at, n, fx, fy);
                const front = age > -ramp && age < 5 * ramp;
                if (age > -ramp) {
                  const shown = clamp01((age + ramp) / ramp);
                  const edge = smoothstep(0.36, 0.58, cover);
                  // Ignimbrite: a warm pinkish-tan sheet of pumice and ash,
                  // streaked out from the vent, deepest (and darkest) where
                  // it ponded in the valleys, with a darker rim where it
                  // thins out; still hot for a while.
                  const angle = Math.atan2(fy - c, fx - c);
                  const streak = 0.5 + 0.5 * Math.sin(angle * 38 + noise * 4);
                  const hot = clamp01(1 - age / 5);
                  const valley = clamp01(between(flow.channel, n, fx, fy) * 1.4);
                  const rim = 1 - smoothstep(0.36, 0.62, cover);
                  let fr = 216 - 30 * valley + 14 * streak + noise * 18 - 34 * rim + 40 * hot;
                  let fg = 174 - 38 * valley + 10 * streak + noise * 16 - 40 * rim + 18 * hot;
                  let fb = 146 - 40 * valley + 8 * streak + noise * 14 - 40 * rim - 30 * hot;
                  let a = 0.95 * edge * shown;
                  if (front) {
                    // The moving front: a billowing grey cloud racing over
                    // the ground, puffing out past the deposit's edge.
                    const k = 1 - Math.max(0, age) / (5 * ramp);
                    const puff = 0.5 + 0.5 * Math.sin(t * 5 + noise * 11 + twist * 7);
                    const shade = 176 + 66 * puff;
                    fr = fr * (1 - k) + shade * k; fg = fg * (1 - k) + (shade - 3) * k; fb = fb * (1 - k) + (shade - 9) * k;
                    const billow = smoothstep(0.2, 0.42, cover + 0.12 * puff);
                    a = Math.max(a, 0.9 * k * billow * shown);
                  }
                  if (a > 0) over(fr, fg, fb, a);
                }
              }
            }
            if (lava.any) {
              const cover = between(lava.cover, n, fx, fy);
              if (cover > 0.3) {
                const age = hours - hourBetween(lava.at, n, fx, fy);
                const shown = clamp01((age + ramp) / ramp);
                if (shown > 0) {
                  const edge = smoothstep(0.38, 0.6, cover);
                  const channel = between(lava.channel, n, fx, fy);
                  // The channel down the middle stays molten while the
                  // margins crust over.
                  const live = hours <= state.meta.duration_h + 6;
                  const cooling = Math.max(0, age) * (live ? 1 - 0.85 * channel ** 1.3 : 1);
                  let [lr, lg, lb] = lavaColour(cooling);
                  if (cooling > 6) {
                    // Crust, broken by cracks the heat still shows through.
                    const crack = Math.abs(fine[i % fine.length]);
                    const glowing = clamp01(1 - cooling / 160);
                    if (crack < 0.06 && glowing > 0) {
                      const k = (1 - crack / 0.06) * glowing;
                      lr += (255 - lr) * k; lg += (110 - lg) * k * 0.8; lb *= 1 - k;
                    } else {
                      const rough = 0.86 + 0.14 * noise;
                      lr *= rough; lg *= rough; lb *= rough;
                    }
                  }
                  if (age < 3 * ramp) {
                    const k = 1 - Math.max(0, age) / (3 * ramp);
                    lr += (255 - lr) * k; lg += (246 - lg) * k; lb += (196 - lb) * k;
                  }
                  over(lr, lg, lb, 0.97 * edge * shown);
                }
              }
            }
            if (alpha > 0) {
              pixels[i * 4] = r; pixels[i * 4 + 1] = g; pixels[i * 4 + 2] = b;
              pixels[i * 4 + 3] = alpha * 255;
            }
          }
        }
        flowsLayer.canvas.getContext('2d').putImageData(flowsLayer.image, 0, 0);
        // The heat, cell by cell: fresh lava and its channel, a pyroclastic
        // flow's first hours.
        const side = heat.canvas.width;
        const warm = heat.image.data;
        warm.fill(0);
        const step = n / side;
        for (let y = 0; y < side; y += 1) {
          for (let x = 0; x < side; x += 1) {
            const k = Math.floor((y + 0.5) * step) * n + Math.floor((x + 0.5) * step);
            let level = 0;
            if (lava.any && lava.cover[k] > 0.5 && lava.at[k] <= hours) {
              const age = hours - lava.at[k];
              const live = hours <= state.meta.duration_h + 6;
              const cooling = age * (live ? 1 - 0.85 * lava.channel[k] ** 1.3 : 1);
              level = Math.max(level, clamp01(1 - cooling / 60));
            }
            if (flow.any && flow.cover[k] > 0.5 && flow.at[k] <= hours) {
              level = Math.max(level, 0.7 * clamp01(1 - (hours - flow.at[k]) / 4));
            }
            if (level > 0) {
              const j = (y * side + x) * 4;
              warm[j] = 255; warm[j + 1] = 70 + 110 * level; warm[j + 2] = 20; warm[j + 3] = 255 * level;
            }
          }
        }
        heat.canvas.getContext('2d').putImageData(heat.image, 0, 0);
      }

      /* Plate geometry on screen: the map image's box and the viewport's. */
      function screen() {
        const image = node('active-map-img');
        const geometry = win.AtlasMapGeometry;
        const host = node('map-viewport');
        if (!image || !geometry || !host || !image.naturalWidth) return null;
        const frame = win.AtlasEditorBridge?.currentGeoFrame?.() || null;
        const rect = geometry.geoRectForImage(image, frame);
        const view = host.getBoundingClientRect();
        if (!rect || !(rect.width > 0) || !view.width) return null;
        return { rect, view, geometry };
      }

      function project(at, lat, lon) {
        const point = at.geometry.latLonToPoint(at.rect, lat, lon);
        return point ? { x: point.x - at.view.left, y: point.y - at.view.top } : null;
      }

      /* A point of a square (the wide one unless told), east and north km
         of the vent, on screen. */
      function squarePoint(at, east, north, square = state.meta.local) {
        const local = square;
        const lat = Math.max(-89.9, Math.min(89.9, local.lat + north / local.km_per_degree));
        const cos = Math.max(0.02, Math.cos(lat * Math.PI / 180));
        const lon = local.lon + east / (local.km_per_degree * cos);
        return project(at, lat, ((lon + 540) % 360) - 180);
      }

      /* The square drawn patch by patch into an empty screen-sized layer.
         Neighbouring patches share their edges exactly and add up there
         ('lighter'), so the soft edge of one fills the soft edge of the
         next and no seam shows. Returns the layer. */
      const layers = [];
      function warped(slot, at, source, square, ratio) {
        const target = canvas;
        if (!layers[slot]) layers[slot] = doc.createElement('canvas');
        const layer = layers[slot];
        if (layer.width !== target.width || layer.height !== target.height) {
          layer.width = target.width;
          layer.height = target.height;
        }
        const flat = layer.getContext('2d');
        flat.setTransform(1, 0, 0, 1, 0, 0);
        flat.clearRect(0, 0, layer.width, layer.height);
        flat.scale(ratio, ratio);
        flat.imageSmoothingEnabled = true;
        flat.globalCompositeOperation = 'lighter';
        warpInto(flat, at, source, square);
        flat.globalCompositeOperation = 'source-over';
        return layer;
      }

      function warpInto(ctx, at, source, square) {
        const half = square.half_km;
        const size = source.width;
        const step = size / PATCHES;
        const km = 2 * half / PATCHES;
        for (let pi = 0; pi < PATCHES; pi += 1) {
          for (let pj = 0; pj < PATCHES; pj += 1) {
            const east = -half + pj * km;
            const north = half - pi * km;
            const p00 = squarePoint(at, east, north, square);
            const p10 = squarePoint(at, east + km, north, square);
            const p01 = squarePoint(at, east, north - km, square);
            const p11 = squarePoint(at, east + km, north - km, square);
            if (!p00 || !p10 || !p01 || !p11) continue;
            // A patch the projection tears across its seam is skipped.
            if (Math.abs(p10.x - p00.x) > at.rect.width / 3) continue;
            const sx = pj * step;
            const sy = pi * step;
            const a = (p10.x - p00.x) / step;
            const b = (p10.y - p00.y) / step;
            const c = (p01.x - p00.x) / step;
            const d = (p01.y - p00.y) / step;
            ctx.save();
            ctx.beginPath();
            ctx.moveTo(p00.x, p00.y);
            ctx.lineTo(p10.x, p10.y);
            ctx.lineTo(p11.x, p11.y);
            ctx.lineTo(p01.x, p01.y);
            ctx.closePath();
            ctx.clip();
            ctx.transform(a, b, c, d, p00.x - a * sx - c * sy, p00.y - b * sx - d * sy);
            const x0 = Math.max(0, sx - 2);
            const y0 = Math.max(0, sy - 2);
            const w0 = Math.min(size, sx + step + 2) - x0;
            const h0 = Math.min(size, sy + step + 2) - y0;
            ctx.drawImage(source, x0, y0, w0, h0, x0, y0, w0, h0);
            ctx.restore();
          }
        }
      }

      /* How many screen pixels a kilometre is at the vent. */
      function pixelsPerKm(at) {
        const local = state.meta.local;
        const a = squarePoint(at, 0, 0);
        const b = squarePoint(at, local.half_km, 0);
        return a && b ? Math.hypot(b.x - a.x, b.y - a.y) / local.half_km : 0;
      }

      function halo(ctx, x, y, radius, stops) {
        const light = ctx.createRadialGradient(x, y, 0, x, y, radius);
        stops.forEach(([offset, colour]) => light.addColorStop(offset, colour));
        ctx.fillStyle = light;
        ctx.fillRect(x - radius, y - radius, radius * 2, radius * 2);
      }

      /* Steam where lava pours into the sea, while it is hot. */
      function drawSteam(ctx, at, ratio) {
        const meta = state.meta;
        const near = meta.near;
        const t = state.clock;
        ctx.save();
        for (const [east, north, from] of meta.sea || []) {
          const age = state.hours - from;
          if (age < 0 || age > meta.duration_h + 24) continue;
          const point = squarePoint(at, east, north, near);
          if (!point) continue;
          const strength = age < 1 ? age : Math.max(0, 1 - Math.max(0, state.hours - meta.duration_h) / 24);
          for (let k = 0; k < 6; k += 1) {
            const phase = ((t * 0.35 + k / 6) % 1);
            const radius = (6 + 22 * phase) * ratio;
            const x = point.x * ratio + Math.sin(k * 2.1 + t * 0.4) * 6 * ratio + phase * 10 * ratio;
            const y = point.y * ratio - phase * 26 * ratio;
            ctx.globalAlpha = strength * 0.55 * (1 - phase);
            halo(ctx, x, y, radius, [[0, 'rgba(250,250,248,0.95)'], [0.6, 'rgba(236,238,240,0.5)'], [1, 'rgba(230,232,236,0)']]);
          }
        }
        ctx.restore();
      }

      const hash = k => { const v = Math.sin(k * 12.9898 + 4.1414) * 43758.5453; return v - Math.floor(v); };

      /* A square's cell coordinates (0..n across, west to east and north
         to south) on screen, read between a lattice of projected points
         so long lines cost a handful of projections. */
      function latticeOf(at, square, n, steps = 16) {
        const points = [];
        for (let j = 0; j <= steps; j += 1) {
          for (let i = 0; i <= steps; i += 1) {
            points.push(squarePoint(at, (i / steps * 2 - 1) * square.half_km,
              (1 - j / steps * 2) * square.half_km, square));
          }
        }
        if (points.some(point => !point)) return null;
        return (u, v) => {
          const gx = Math.max(0, Math.min(steps - 1e-6, u / n * steps));
          const gy = Math.max(0, Math.min(steps - 1e-6, v / n * steps));
          const i = Math.floor(gx); const j = Math.floor(gy);
          const fx = gx - i; const fy = gy - j;
          const p00 = points[j * (steps + 1) + i]; const p10 = points[j * (steps + 1) + i + 1];
          const p01 = points[(j + 1) * (steps + 1) + i]; const p11 = points[(j + 1) * (steps + 1) + i + 1];
          return [(p00.x * (1 - fx) + p10.x * fx) * (1 - fy) + (p01.x * (1 - fx) + p11.x * fx) * fy,
            (p00.y * (1 - fx) + p10.y * fx) * (1 - fy) + (p01.y * (1 - fx) + p11.y * fx) * fy];
        };
      }

      /* The fallen ash's isopachs: a line where it lies a millimetre, a
         centimetre, ten centimetres and a metre deep, read on the ash
         square three times finer than it was simulated. */
      const LEVELS_M = [0.001, 0.01, 0.1, 1];
      function isopachs() {
        const meta = state.meta;
        const down = state.down;
        const n = state.n;
        const { index, mix } = framePosition(state.hours, meta.end_h, meta.frames);
        const key = `${index}:${Math.round(mix * 40)}`;
        if (state.isopachKey === key) return state.isopachLines;
        const up = 3;
        const m = n * up;
        const fine = new Float32Array(m * m);
        for (let y = 0; y < m; y += 1) {
          for (let x = 0; x < m; x += 1) fine[y * m + x] = between(down, n, (x + 0.5) / up, (y + 0.5) / up);
        }
        const [low, high] = meta.deposit_log || [-4, 0];
        const lines = [];
        LEVELS_M.forEach((metres, rank) => {
          const level = (1 + 254 * (Math.log10(metres) - low) / Math.max(high - low, 1e-6)) / 255;
          if (!(level > 0.004 && level < 0.999)) return;
          const segments = contourSegments(fine, m, level).map(seg => seg.map(value => value / up));
          if (segments.length) lines.push({ rank, segments });
        });
        state.isopachKey = key;
        state.isopachLines = lines;
        return lines;
      }

      function drawIsopachs(ctx, at, ratio) {
        if (!state.down || state.meta.style === 'effusive') return;
        const lines = isopachs();
        if (!lines.length) return;
        const toScreen = latticeOf(at, state.meta.local, state.n);
        if (!toScreen) return;
        ctx.save();
        ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        ctx.lineCap = 'round';
        ctx.lineJoin = 'round';
        for (const { rank, segments } of lines) {
          ctx.beginPath();
          for (const [x0, y0, x1, y1] of segments) {
            const [ax, ay] = toScreen(x0, y0);
            const [bx, by] = toScreen(x1, y1);
            ctx.moveTo(ax, ay);
            ctx.lineTo(bx, by);
          }
          ctx.lineWidth = 2.6 + 0.4 * rank;
          ctx.strokeStyle = 'rgba(250,247,238,0.28)';
          ctx.stroke();
          ctx.lineWidth = 0.8 + 0.3 * rank;
          ctx.strokeStyle = `rgba(58,52,46,${0.4 + 0.12 * rank})`;
          ctx.stroke();
        }
        ctx.restore();
      }

      /* The umbrella cloud's spreading edge: a gravity current running out
         from the column, drifting downwind, its rim a crisp row of lit
         billows over a thickened head, a shadow on the land below. It
         fades as the column wanes and the cloud breaks up downwind. */
      function drawUmbrella(ctx, at, ratio, part) {
        const meta = state.meta;
        if (meta.style !== 'explosive' || !(Number(meta.umbrella_km) > 0)) return;
        const t = state.hours;
        const duration = Number(meta.duration_h) || 1;
        const strength = 1 - smoothstep(duration, duration + Math.max(12, 0.5 * duration), t);
        if (t <= 0.02 || strength <= 0.01) return;
        const radius = umbrellaKm(meta, t);
        // Centred on the column while it spreads, then on its drifting ash.
        const [ae, an] = state.airCentre || [0, 0];
        const follow = smoothstep(0, Number(meta.spread_h) || duration, t);
        const ce = ae * follow;
        const cn = an * follow;
        const centre = squarePoint(at, ce, cn);
        if (!centre) return;
        const clock = state.motion ? state.clock : 0;
        // The edge in rounded lobes (the current's head breaking into
        // billows) over a few broad lumps, all slowly turning over.
        const roughly = radius * pixelsPerKm(at);
        const lobes = Math.max(28, Math.min(140, Math.round(roughly / 6)));
        const count = Math.max(240, lobes * 8);
        const points = [];
        for (let k = 0; k < count; k += 1) {
          const angle = k / count * Math.PI * 2;
          const lump = 0.03 * Math.sin(7 * angle + 1.3 + 0.08 * t + 0.2 * clock)
            + 0.02 * Math.sin(13 * angle + 4.1 - 0.11 * t) + 0.012 * Math.sin(23 * angle + 2.2 + 0.3 * clock);
          const scallop = 0.014 * (Math.abs(Math.sin(lobes * angle / 2 + 0.4 * Math.sin(3 * angle) + 0.05 * t)) ** 0.6 - 0.75);
          const r = radius * (1 + lump + scallop);
          const point = squarePoint(at, ce + r * Math.cos(angle), cn + r * Math.sin(angle));
          if (!point) return;
          points.push(point);
        }
        const across = points.reduce((sum, p) => sum + Math.hypot(p.x - centre.x, p.y - centre.y), 0) / count;
        if (across < 4) return;
        const outline = (dx = 0, dy = 0) => {
          ctx.beginPath();
          points.forEach((p, k) => (k ? ctx.lineTo(p.x + dx, p.y + dy) : ctx.moveTo(p.x + dx, p.y + dy)));
          ctx.closePath();
        };
        ctx.save();
        ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        const vent = squarePoint(at, 0, 0) || centre;
        if (part === 'body') {
          // Its shadow on the land to the south-east.
          ctx.save();
          ctx.filter = 'blur(6px)';
          ctx.fillStyle = `rgba(28,24,20,${0.16 * strength})`;
          outline(8, 11);
          ctx.fill();
          ctx.restore();
          // The body: thick and bright over the column, thinning outward
          // so the land shows through, and thickening again in the head of
          // the current at its edge.
          const body = ctx.createRadialGradient(vent.x, vent.y, 0, centre.x, centre.y, across);
          body.addColorStop(0, `rgba(236,230,220,${0.78 * strength})`);
          body.addColorStop(0.3, `rgba(226,220,208,${0.5 * strength})`);
          body.addColorStop(0.65, `rgba(214,206,194,${0.24 * strength})`);
          body.addColorStop(0.9, `rgba(224,218,208,${0.34 * strength})`);
          body.addColorStop(1, `rgba(236,232,224,${0.5 * strength})`);
          ctx.fillStyle = body;
          outline();
          ctx.fill();
          // Its top in broad soft billows, lit from the north-west with a
          // shadow to the south-east, thickest over the column.
          ctx.save();
          outline();
          ctx.clip();
          const tops = Math.max(18, Math.min(110, Math.round(across / 5)));
          for (let k = 0; k < tops; k += 1) {
            const share = Math.sqrt(hash(k + 101)) * 0.9;
            const angle = hash(k + 211) * Math.PI * 2 + 0.02 * clock;
            const x = centre.x + (vent.x - centre.x) * (1 - share) + share * across * Math.cos(angle);
            const y = centre.y + (vent.y - centre.y) * (1 - share) + share * across * Math.sin(angle);
            const b = across * (0.07 + 0.1 * hash(k + 307)) * (1.2 - 0.5 * share);
            const a = (0.42 - 0.3 * share) * strength;
            halo(ctx, x + 0.3 * b, y + 0.35 * b, b, [[0, `rgba(96,88,78,${0.5 * a})`], [1, 'rgba(96,88,78,0)']]);
            halo(ctx, x - 0.15 * b, y - 0.2 * b, 0.85 * b, [[0, `rgba(255,253,248,${a})`], [0.6, `rgba(250,247,240,${0.45 * a})`], [1, 'rgba(250,247,240,0)']]);
          }
          // Waves running out through the umbrella's top from the pulsing
          // column, as rings of light and shade.
          for (let k = 0; k < 4; k += 1) {
            const share = ((k + 0.35 * t + (state.motion ? 0.05 * clock : 0)) % 4) / 4 * 0.85 + 0.1;
            const fade = Math.sin(Math.PI * (share - 0.1) / 0.85) * strength;
            ctx.beginPath();
            points.forEach((p, i) => {
              const x = vent.x + (p.x - vent.x) * share;
              const y = vent.y + (p.y - vent.y) * share;
              if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y);
            });
            ctx.closePath();
            ctx.lineWidth = Math.max(2, across * 0.025);
            ctx.strokeStyle = `rgba(250,248,242,${0.18 * fade})`;
            ctx.stroke();
            ctx.save();
            ctx.translate(0.6 * ctx.lineWidth, 0.8 * ctx.lineWidth);
            ctx.lineWidth *= 0.6;
            ctx.strokeStyle = `rgba(110,100,88,${0.1 * fade})`;
            ctx.stroke();
            ctx.restore();
          }
          ctx.restore();
          ctx.restore();
          return;
        }
        // The rim: the gravity current's head, a band thicker and brighter
        // than the cloud behind it, lit on its north-west side and in shade
        // on its south-east, its lobes catching the light.
        ctx.lineWidth = 2;
        ctx.strokeStyle = `rgba(66,58,50,${0.3 * strength})`;
        outline(1.5, 2);
        ctx.stroke();
        ctx.save();
        outline();
        ctx.clip();
        const width = Math.max(4, Math.min(36, across * 0.05));
        const sun = ctx.createLinearGradient(centre.x - across, centre.y - across, centre.x + across, centre.y + across);
        sun.addColorStop(0, `rgba(252,250,245,${0.92 * strength})`);
        sun.addColorStop(0.5, `rgba(232,227,218,${0.86 * strength})`);
        sun.addColorStop(1, `rgba(178,170,158,${0.86 * strength})`);
        ctx.filter = `blur(${Math.max(1, width * 0.25)}px)`;
        ctx.lineWidth = 2 * width;
        ctx.strokeStyle = sun;
        ctx.globalAlpha = 0.55;
        outline();
        ctx.stroke();
        ctx.filter = 'none';
        ctx.globalAlpha = 1;
        ctx.lineWidth = 0.9 * width;
        outline();
        ctx.stroke();
        // Each lobe lit on its sunward face.
        const step = count / lobes;
        for (let k = 0; k < lobes; k += 1) {
          const p = points[Math.round((k + 0.5) * step) % count];
          const b = (0.6 + 0.5 * hash(k + 17)) * Math.PI * across / lobes;
          const x = centre.x + (p.x - centre.x) * 0.98;
          const y = centre.y + (p.y - centre.y) * 0.98;
          halo(ctx, x + 0.3 * b, y + 0.35 * b, b, [[0, `rgba(110,100,88,${0.14 * strength})`], [1, 'rgba(110,100,88,0)']]);
          halo(ctx, x - 0.2 * b, y - 0.25 * b, 0.9 * b, [[0, `rgba(255,254,250,${0.4 * strength})`], [1, 'rgba(255,254,250,0)']]);
        }
        ctx.restore();
        // A crisp edge.
        ctx.lineWidth = 1;
        ctx.strokeStyle = `rgba(150,140,128,${0.55 * strength})`;
        outline();
        ctx.stroke();
        ctx.restore();
      }

      /* A great eruption's column falling all round at its climax: a ring
         of pyroclastic flows racing out from the vent wherever the flows
         reached, billowing grey over a glowing base. */
      function drawCollapseRing(ctx, at, ratio) {
        const meta = state.meta;
        if (meta.style !== 'explosive' || (meta.vei || 0) < 6 || !state.flows) return;
        const climax = Number(meta.climax_h);
        const reach = Number(meta.pdc_km) || 0;
        const onset = 0.01 * (Number(meta.duration_h) || 0);
        if (!(climax > onset) || !(reach > 0)) return;
        // The front is seven tenths out at the climax (eruption.flows).
        const kmh = 0.7 * reach / (climax - onset);
        const r = (state.hours - onset) * kmh;
        if (r <= 0 || r > reach) return;
        const strength = 1 - (r / reach) ** 3;
        const near = meta.near;
        const cover = state.flows.kinds[FLOW].cover;
        const nn = state.flows.n;
        const scale = pixelsPerKm(at);
        const clock = state.motion ? state.clock : 0;
        const vent = squarePoint(at, 0, 0, near);
        if (!vent) return;
        // How far the flows ran along each bearing: a front stalls there,
        // against the ridges that held it.
        const puffs = 120;
        if (!state.flowReach || state.flowReach.cover !== cover) {
          const reachOf = new Float32Array(puffs);
          for (let k = 0; k < puffs; k += 1) {
            const angle = (k + hash(k)) / puffs * Math.PI * 2;
            for (let step = 1; step <= 60; step += 1) {
              const rr = reach * step / 60;
              const fx = (rr * Math.cos(angle) + near.half_km) / (2 * near.half_km) * nn;
              const fy = (near.half_km - rr * Math.sin(angle)) / (2 * near.half_km) * nn;
              if (between(cover, nn, fx, fy) >= 0.15) reachOf[k] = rr;
            }
          }
          state.flowReach = { cover, reachOf };
        }
        const placed = [];
        for (let k = 0; k < puffs; k += 1) {
          const angle = (k + hash(k)) / puffs * Math.PI * 2;
          const ran = state.flowReach.reachOf[k];
          if (ran <= 0) continue;
          // Some heads lead, some lag; each is held where its flow stopped.
          const lead = 0.86 + 0.2 * hash(k + 7) + 0.05 * Math.sin(5 * angle + clock * 1.7);
          const rr = Math.min(r * lead, ran);
          const stalled = r * lead > ran ? clamp01(1 - (r * lead - ran) / (0.3 * reach)) : 1;
          if (stalled <= 0.02) continue;
          const east = rr * Math.cos(angle);
          const north = rr * Math.sin(angle);
          const p = squarePoint(at, east, north, near);
          const back = squarePoint(at, 0.3 * east, 0.3 * north, near);
          if (!p || !back) continue;
          placed.push({ p, back, b: Math.max(4, 0.17 * rr * scale * (0.55 + 0.9 * hash(k + 13) ** 2)), stalled });
        }
        if (!placed.length) return;
        ctx.save();
        ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        // Each flow's trail streaming back toward the vent: dark, hot ash
        // racing over the ground, the outward rush seen even held still.
        ctx.lineCap = 'round';
        for (const { p, back, b, stalled } of placed) {
          const trail = ctx.createLinearGradient(back.x, back.y, p.x, p.y);
          trail.addColorStop(0, 'rgba(70,58,48,0)');
          trail.addColorStop(0.55, `rgba(84,70,58,${0.5 * strength * stalled})`);
          trail.addColorStop(1, `rgba(110,94,80,${0.8 * strength * stalled})`);
          ctx.strokeStyle = trail;
          ctx.lineWidth = 0.9 * b;
          ctx.beginPath();
          ctx.moveTo(back.x, back.y);
          ctx.lineTo(p.x, p.y);
          ctx.stroke();
        }
        ctx.globalCompositeOperation = 'lighter';
        for (const { p, b, stalled } of placed) {
          halo(ctx, p.x, p.y, b * 1.6, [[0, `rgba(255,120,40,${0.36 * strength * stalled})`], [1, 'rgba(255,80,20,0)']]);
        }
        ctx.globalCompositeOperation = 'source-over';
        // The fronts: billowing grey-brown heads, lit on their sunward side.
        for (const { p, b, stalled } of placed) {
          const light = ctx.createRadialGradient(p.x - 0.3 * b, p.y - 0.35 * b, 0.1 * b, p.x, p.y, b);
          light.addColorStop(0, `rgba(232,222,208,${0.95 * strength * stalled})`);
          light.addColorStop(0.55, `rgba(146,132,116,${0.92 * strength * stalled})`);
          light.addColorStop(1, 'rgba(84,72,62,0)');
          ctx.fillStyle = light;
          ctx.beginPath();
          ctx.arc(p.x, p.y, b, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      }

      /* A collapsing caldera: as the eruption empties the chamber the
         summit drops into a ring-faulted basin, its walls lit on the far
         side and shadowed on the near, still steaming. */
      function drawCaldera(ctx, at, ratio) {
        const meta = state.meta;
        const across = Number(meta.caldera_km) || 0;
        if (!(across > 0)) return;
        const begin = 0.35 * meta.duration_h;
        const done = 0.9 * meta.duration_h;
        if (state.hours <= begin) return;
        const vent = project(at, meta.local.lat, meta.local.lon);
        if (!vent) return;
        const f = smoothstep(begin, done, state.hours);
        const r = Math.max(7, across / 2 * pixelsPerKm(at)) * ratio;
        const x = vent.x * ratio;
        const y = vent.y * ratio;
        ctx.save();
        ctx.globalAlpha = 0.25 + 0.75 * f;
        const floor = ctx.createRadialGradient(x + r * 0.15, y + r * 0.18, r * 0.1, x, y, r);
        floor.addColorStop(0, 'rgba(46,40,36,0.95)');
        floor.addColorStop(0.75, 'rgba(66,58,50,0.9)');
        floor.addColorStop(1, 'rgba(90,80,70,0)');
        ctx.fillStyle = floor;
        ctx.beginPath();
        ctx.ellipse(x, y, r, r * 0.92, 0.3, 0, Math.PI * 2);
        ctx.fill();
        // The ring fault's walls: the south-east face lit, the north-west
        // in shadow (the light comes from the north-west).
        ctx.lineWidth = Math.max(2.5, r * 0.16);
        const wall = ctx.createLinearGradient(x - r, y - r, x + r, y + r);
        wall.addColorStop(0, 'rgba(24,20,18,0.85)');
        wall.addColorStop(0.5, 'rgba(120,108,96,0.6)');
        wall.addColorStop(1, 'rgba(236,224,204,0.85)');
        ctx.strokeStyle = wall;
        ctx.beginPath();
        ctx.ellipse(x, y, r * 0.95, r * 0.87, 0.3, 0, Math.PI * 2);
        ctx.stroke();
        // After the eruption rain and ground water fill the floor: a dark
        // lake inside the walls.
        const filled = smoothstep(meta.duration_h, meta.duration_h + 0.4 * (meta.end_h - meta.duration_h), state.hours);
        if (filled > 0) {
          const lake = ctx.createRadialGradient(x - r * 0.2, y - r * 0.2, r * 0.05, x, y, r * 0.8);
          lake.addColorStop(0, `rgba(58,98,118,${filled})`);
          lake.addColorStop(0.85, `rgba(28,52,70,${filled})`);
          lake.addColorStop(1, 'rgba(36,62,78,0)');
          ctx.fillStyle = lake;
          ctx.beginPath();
          ctx.ellipse(x, y, r * 0.8, r * 0.73, 0.3, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      }

      /* The vent: its fire, a shock ring at the first blast and sparks
         thrown out while it erupts; over an explosive one, the eruption
         column's boiling top and, in a big one, lightning in it.
         Illustration, sized to the map. */
      function drawVent(ctx, at, ratio) {
        const meta = state.meta;
        const vent = project(at, meta.local.lat, meta.local.lon);
        if (!vent) return;
        const hours = state.hours;
        const duration = meta.duration_h;
        const explosive = meta.style === 'explosive';
        const scale = pixelsPerKm(at);
        const live = hours <= duration;
        const fade = live ? 1 : Math.max(0, 1 - (hours - duration) / Math.max(24, duration));
        const t = state.clock;
        const pulse = state.motion ? 1 + 0.1 * Math.sin(t * 3.1) + 0.06 * Math.cos(t * 7.3) : 1;
        const base = Math.max(explosive ? 13 : 9, Math.min(90, (explosive ? 3 : 2) * scale)) * ratio;
        // An explosive vent wanes after its climax rather than going out:
        // the glow and a dimming, shrinking plume go on for a while.
        const wane = live ? 1 : Math.exp(-(hours - duration) / (duration + 12));
        const strength = explosive ? (live ? 1 : Math.max(0.2, 0.9 * wane)) : (live ? 0.9 : 0.3 * fade);
        if (strength <= 0.01) return;
        const x = vent.x * ratio;
        const y = vent.y * ratio;
        ctx.save();
        ctx.globalCompositeOperation = 'lighter';
        ctx.globalAlpha = strength;
        halo(ctx, x, y, base * 3.4 * pulse, [[0, 'rgba(255,96,20,0.6)'], [0.4, 'rgba(255,60,0,0.2)'], [1, 'rgba(255,40,0,0)']]);
        halo(ctx, x, y, base * pulse, [[0, 'rgba(255,255,240,1)'], [0.25, 'rgba(255,214,90,0.95)'], [0.6, 'rgba(255,90,10,0.5)'], [1, 'rgba(255,60,0,0)']]);
        // The first blast's shock ring, out over the first hour.
        if (explosive && hours < 1.2) {
          const f = hours / 1.2;
          ctx.globalAlpha = (1 - f) * 0.8;
          ctx.strokeStyle = 'rgba(255,226,160,1)';
          ctx.lineWidth = (1 + 3 * (1 - f)) * ratio;
          ctx.beginPath();
          ctx.arc(x, y, base * (1 + 9 * f), 0, Math.PI * 2);
          ctx.stroke();
        }
        if (state.motion && live) {
          const want = explosive ? 160 : 110;
          while (state.sparks.length < want) {
            state.sparks.push({ a: Math.random() * Math.PI * 2, t: Math.random(), speed: 0.25 + Math.random() * 0.5,
              reach: (explosive ? 2.6 : 1.6) * (0.4 + Math.random() ** 2 * 1.6), size: 0.6 + Math.random() ** 3 * 1.8 });
          }
          for (const spark of state.sparks) {
            const f = (spark.t + t * spark.speed) % 1;
            const r = base * (0.3 + spark.reach * f);
            ctx.globalAlpha = strength * (1 - f * f);
            ctx.fillStyle = spark.size > 1.6 ? '#ffe9a0' : '#ff8c2e';
            ctx.fillRect(x + Math.cos(spark.a) * r, y + Math.sin(spark.a) * r - base * 0.6 * f * f,
              spark.size * ratio, spark.size * 1.4 * ratio);
          }
        }
        ctx.restore();
        if (explosive && (live || wane > 0.08)) drawColumn(ctx, x, y, scale, ratio, strength, wane);
      }

      /* The column's top on screen: wider for a higher column, and never
         lost in a great eruption's wide view. */
      function columnRadius(scale, meta) {
        const view = canvas ? Math.min(canvas.clientWidth || 0, canvas.clientHeight || 0) : 0;
        const least = (meta.vei || 0) >= 6 ? Math.max(18, 0.05 * view) : 18;
        return Math.max(least, Math.min(170, (2 + 0.6 * meta.plume_km) * scale));
      }

      /* The column's top seen from above: a dome of boiling ash, lit from
         the north-west, over the vent; lightning flickers in a big one. */
      function drawColumn(ctx, x, y, scale, ratio, strength, wane = 1) {
        const meta = state.meta;
        const t = state.motion ? state.clock : 0;
        const radius = columnRadius(scale, meta) * ratio;
        const rise = Math.min(1, state.hours / 0.6);
        const size = radius * (0.35 + 0.65 * rise) * (0.45 + 0.55 * wane);
        ctx.save();
        ctx.globalAlpha = strength;
        // A soft shadow under the column on the cloud and the ground.
        halo(ctx, x + size * 0.35, y + size * 0.45, size * 1.6,
          [[0, 'rgba(20,18,16,0.38)'], [0.6, 'rgba(20,18,16,0.14)'], [1, 'rgba(20,18,16,0)']]);
        const blazing = state.hours <= meta.duration_h ? 1 : wane;
        // The vent's fire lighting the cloud round the column's foot, and
        // the dark skirt of ash where the column boils up out of it.
        ctx.globalCompositeOperation = 'lighter';
        halo(ctx, x, y, size * 1.9, [[0, 'rgba(255,120,40,0)'], [0.5, `rgba(255,120,40,${0.55 * blazing})`],
          [0.7, `rgba(255,84,20,${0.3 * blazing})`], [1, 'rgba(255,60,0,0)']]);
        ctx.globalCompositeOperation = 'source-over';
        halo(ctx, x + size * 0.08, y + size * 0.1, size * 1.25, [[0, 'rgba(46,38,32,0.9)'],
          [0.7, 'rgba(62,52,44,0.72)'], [0.88, 'rgba(84,70,58,0.3)'], [1, 'rgba(84,70,58,0)']]);
        // Billows rolling round the dome.
        for (let k = 0; k < 9; k += 1) {
          const angle = k / 9 * Math.PI * 2 + t * 0.25 * (k % 2 ? 1 : -1);
          const swell = 0.5 + 0.5 * Math.sin(t * 1.3 + k * 1.7);
          const r = size * (0.42 + 0.12 * swell);
          const px = x + Math.cos(angle) * size * 0.55;
          const py = y + Math.sin(angle) * size * 0.55;
          const light = ctx.createRadialGradient(px - r * 0.35, py - r * 0.35, r * 0.1, px, py, r);
          light.addColorStop(0, 'rgba(236,232,224,0.96)');
          light.addColorStop(0.55, 'rgba(150,142,132,0.92)');
          light.addColorStop(1, 'rgba(84,76,68,0)');
          ctx.fillStyle = light;
          ctx.beginPath();
          ctx.arc(px, py, r, 0, Math.PI * 2);
          ctx.fill();
        }
        const crown = ctx.createRadialGradient(x - size * 0.25, y - size * 0.3, size * 0.05, x, y, size * 0.75);
        crown.addColorStop(0, 'rgba(240,236,228,1)');
        crown.addColorStop(0.6, 'rgba(178,170,160,0.95)');
        crown.addColorStop(1, 'rgba(140,134,124,0)');
        ctx.fillStyle = crown;
        ctx.beginPath();
        ctx.arc(x, y, size * 0.75, 0, Math.PI * 2);
        ctx.fill();
        // Lightning in the ash of a big eruption.
        if ((meta.vei || 0) >= 5 && state.hours <= meta.duration_h) {
          // Bolts from the column out through the ash. Playing, they
          // flicker at random; held still, the hour's own few stand, so a
          // paused picture shows them too.
          const bolt = (random, born) => {
            const angle = random() * Math.PI * 2;
            const points = [[x + Math.cos(angle) * size * 0.25, y + Math.sin(angle) * size * 0.25]];
            let heading = angle;
            for (let k = 0; k < 8; k += 1) {
              heading += (random() - 0.5) * 1.2;
              const [px, py] = points[points.length - 1];
              points.push([px + Math.cos(heading) * size * 0.19, py + Math.sin(heading) * size * 0.19]);
            }
            return { points, born };
          };
          const seed = Math.floor(state.hours * 6) * 7;
          let k = 0;
          const random = () => { k += 1; return hash(seed + k); };
          const bolts = [bolt(random, state.clock), bolt(random, state.clock)];
          if (state.motion) {
            if (Math.random() < 0.16) state.bolts.push(bolt(Math.random, state.clock));
            state.bolts = state.bolts.filter(one => state.clock - one.born < 0.16);
            bolts.push(...state.bolts);
          }
          ctx.globalCompositeOperation = 'lighter';
          for (const bolt of bolts) {
            const flicker = Math.max(0.6, 1 - (state.clock - bolt.born) / 0.16);
            ctx.globalAlpha = strength * flicker;
            const tip = bolt.points[bolt.points.length - 1];
            halo(ctx, tip[0], tip[1], size * 0.35, [[0, 'rgba(200,214,255,0.14)'], [1, 'rgba(160,180,255,0)']]);
            for (const [width, colour] of [[4, 'rgba(150,170,255,0.5)'], [1.4, 'rgba(250,252,255,1)']]) {
              ctx.lineWidth = width * ratio;
              ctx.strokeStyle = colour;
              ctx.beginPath();
              bolt.points.forEach(([px, py], k) => (k ? ctx.lineTo(px, py) : ctx.moveTo(px, py)));
              ctx.stroke();
            }
          }
        }
        ctx.restore();
      }

      /* The map's own names of the towns the scene names, hidden while it
         shows so the two never print over each other. */
      function hideMapNames(on) {
        const layer = node('map-name-layer');
        if (!layer?.querySelectorAll) return;
        const squash = text => String(text || '').replace(/\s+/g, '');
        const names = new Set(on ? state.places.map(place => squash(place.name)) : []);
        const key = on ? `${layer.dataset?.zoom}|${layer.dataset?.count}|${[...names].join(',')}` : '';
        if (key && key === state.hiddenNames && layer.querySelector?.('[data-cataclysm-hidden]')) return;
        state.hiddenNames = key;
        for (const group of layer.querySelectorAll('.map-name.is-place, [data-cataclysm-hidden]')) {
          const hide = names.has(squash(group.textContent));
          if (hide) {
            group.setAttribute('data-cataclysm-hidden', '');
            group.style.visibility = 'hidden';
          } else if (group.hasAttribute?.('data-cataclysm-hidden')) {
            group.removeAttribute('data-cataclysm-hidden');
            group.style.visibility = '';
          }
        }
      }

      /* The towns the reading names: a ring in the colour of their fate,
         the name and, beside it, what befell the town, placed clear of each
         other and of the column. */
      function drawPlaces(ctx, at, ratio) {
        const view = { width: at.view.width, height: at.view.height };
        const vent = project(at, state.meta.local.lat, state.meta.local.lon);
        const taken = [];
        if (vent) {
          const r = state.meta.style === 'explosive' && state.hours <= state.meta.duration_h
            ? 0.8 * columnRadius(pixelsPerKm(at), state.meta) : 12;
          taken.push({ left: vent.x - r, right: vent.x + r, top: vent.y - r, bottom: vent.y + r });
        }
        const nameFont = '600 12.5px Georgia, "Iowan Old Style", "Times New Roman", serif';
        const chipFont = '600 10.5px system-ui, -apple-system, "Segoe UI", sans-serif';
        const rows = [];
        for (const place of state.places) {
          const point = project(at, place.lat, place.lon);
          if (!point || point.x < -20 || point.y < -20 || point.x > view.width + 20 || point.y > view.height + 20) continue;
          rows.push({ place, point });
          taken.push({ left: point.x - 7, right: point.x + 7, top: point.y - 7, bottom: point.y + 7 });
        }
        ctx.save();
        ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        ctx.textBaseline = 'middle';
        for (const { place, point } of rows) {
          const shown = place.from_h == null || state.hours >= place.from_h;
          const colour = shown ? (FATE_COLOURS[place.fate] || '#ffffff') : '#f3efe6';
          ctx.lineWidth = 3;
          ctx.strokeStyle = 'rgba(12,14,18,0.85)';
          ctx.beginPath();
          ctx.arc(point.x, point.y, 5.5, 0, Math.PI * 2);
          ctx.stroke();
          ctx.lineWidth = 1.8;
          ctx.strokeStyle = colour;
          ctx.stroke();
          ctx.font = nameFont;
          const nameWidth = ctx.measureText(place.name).width;
          ctx.font = chipFont;
          const chip = place.text && shown ? place.text : '';
          const chipWidth = chip ? ctx.measureText(chip).width + 12 : 0;
          const width = nameWidth + (chip ? 6 + chipWidth : 0);
          const box = placeLabel(point.x, point.y, width, 17, taken, view);
          taken.push(box);
          const middle = (box.top + box.bottom) / 2;
          ctx.font = nameFont;
          ctx.lineJoin = 'round';
          ctx.lineWidth = 3.2;
          ctx.strokeStyle = 'rgba(246,241,229,0.92)';
          ctx.strokeText(place.name, box.left, middle + 0.5);
          ctx.fillStyle = '#211d18';
          ctx.fillText(place.name, box.left, middle + 0.5);
          if (chip) {
            const left = box.left + nameWidth + 6;
            ctx.fillStyle = 'rgba(14,16,20,0.86)';
            ctx.beginPath();
            if (ctx.roundRect) ctx.roundRect(left, box.top + 1, chipWidth, 15, 7.5);
            else ctx.rect(left, box.top + 1, chipWidth, 15);
            ctx.fill();
            ctx.font = chipFont;
            ctx.fillStyle = colour;
            ctx.fillText(chip, left + 6, middle + 0.5);
          }
        }
        ctx.restore();
        state.labels = taken.slice(rows.length + (vent ? 1 : 0));
      }

      function draw() {
        const surface = ensureCanvas();
        if (!surface) return;
        const at = state.visible && state.meta ? screen() : null;
        if (!at) {
          surface.classList.add('hidden');
          hideMapNames(false);
          return;
        }
        const ratio = Math.min(2, win.devicePixelRatio || 1);
        const width = Math.round(at.view.width * ratio);
        const height = Math.round(at.view.height * ratio);
        if (surface.width !== width || surface.height !== height) {
          surface.width = width;
          surface.height = height;
        }
        surface.style.width = `${at.view.width}px`;
        surface.style.height = `${at.view.height}px`;
        surface.classList.remove('hidden');
        const ctx = surface.getContext('2d');
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.clearRect(0, 0, width, height);
        paintAsh();
        // The fallen ash darkens and greys the ground without hiding it.
        const fallen = warped(0, at, ground.canvas, state.meta.local, ratio);
        ctx.save();
        ctx.globalCompositeOperation = 'multiply';
        ctx.drawImage(fallen, 0, 0);
        ctx.globalCompositeOperation = 'source-over';
        ctx.globalAlpha = 0.3;
        ctx.drawImage(fallen, 0, 0);
        ctx.restore();
        if (state.flows) {
          paintFlows();
          // A soft shadow under the flows lifts them off the ground.
          ctx.save();
          ctx.filter = `drop-shadow(0 ${ratio}px ${1.5 * ratio}px rgba(20,14,10,0.7))`;
          ctx.drawImage(warped(1, at, flowsLayer.canvas, state.meta.near, ratio), 0, 0);
          ctx.restore();
          // Fresh lava and hot flows light the ground about them.
          const glow = warped(1, at, heat.canvas, state.meta.near, ratio);
          ctx.save();
          ctx.globalCompositeOperation = 'lighter';
          ctx.globalAlpha = state.motion ? 0.5 + 0.1 * Math.sin(state.clock * 5.3) : 0.55;
          ctx.filter = `blur(${Math.round(5 * ratio)}px)`;
          ctx.drawImage(glow, 0, 0);
          ctx.restore();
          drawSteam(ctx, at, ratio);
        }
        drawIsopachs(ctx, at, ratio);
        drawCaldera(ctx, at, ratio);
        // The cloud, and its shadow cast to the south-east on what is below.
        const sky = warped(2, at, cloud.canvas, state.meta.local, ratio);
        ctx.save();
        ctx.globalAlpha = 0.24;
        ctx.filter = `brightness(0) blur(${Math.round(3 * ratio)}px)`;
        ctx.drawImage(sky, 9 * ratio, 12 * ratio);
        ctx.restore();
        drawUmbrella(ctx, at, ratio, 'body');
        ctx.drawImage(sky, 0, 0);
        drawUmbrella(ctx, at, ratio, 'rim');
        drawCollapseRing(ctx, at, ratio);
        drawVent(ctx, at, ratio);
        drawPlaces(ctx, at, ratio);
        hideMapNames(true);
      }

      function tick(now) {
        state.frameId = null;
        const elapsed = Math.min(0.1, state.last ? (now - state.last) / 1000 : 0);
        if (!state.last || elapsed >= 1 / 40) {
          state.last = now;
          state.clock += elapsed;
          state.onTick?.(elapsed);
          draw();
        }
        schedule();
      }

      function schedule() {
        if (state.frameId !== null || !state.visible || !state.motion || doc.hidden) return;
        const request = win.requestAnimationFrame?.bind(win);
        if (request) state.frameId = request(tick);
      }

      function stop() {
        if (state.frameId !== null) win.cancelAnimationFrame?.(state.frameId);
        state.frameId = null;
        state.last = 0;
      }

      return Object.freeze({
        load,
        draw,
        /* Show or hide the scene; shown with motion, it animates itself. */
        show(visible) {
          state.visible = Boolean(visible) && Boolean(state.meta);
          if (!state.visible) {
            stop();
            canvas?.classList.add('hidden');
            hideMapNames(false);
          } else {
            schedule();
            draw();
          }
        },
        setHours(hours) {
          state.hours = Math.max(0, Number(hours) || 0);
          if (!state.motion) draw();
        },
        setPlaces(rows) { state.places = Array.isArray(rows) ? rows : []; },
        setMotion(on) {
          state.motion = Boolean(on);
          if (state.motion) schedule();
          else {
            stop();
            draw();
          }
        },
        /* Called with the seconds since the last drawn frame. */
        onTick(handler) { state.onTick = handler; },
        clear() {
          stop();
          state.meta = null;
          state.frames = null;
          state.flows = null;
          state.visible = false;
          canvas?.classList.add('hidden');
          hideMapNames(false);
        },
        isShown: () => state.visible,
        /* Where the vent and the square's corners fall on screen, and the
           towns' name boxes (tests). */
        layout() {
          const at = state.meta ? screen() : null;
          if (!at) return null;
          const half = state.meta.local.half_km;
          return { vent: squarePoint(at, 0, 0), northWest: squarePoint(at, -half, half),
            southEast: squarePoint(at, half, -half), view: { width: at.view.width, height: at.view.height },
            labels: state.labels || [] };
        },
        meta: () => state.meta,
        dispose() {
          stop();
          hideMapNames(false);
          canvas?.remove?.();
          canvas = null;
        },
      });
    }

    return { create, framePosition, arrivalHours, lavaColour, placeLabel, umbrellaKm, contourSegments, FATE_COLOURS };
  }));
