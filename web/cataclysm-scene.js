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
        const below = ground.image.data;
        const above = cloud.image.data;
        const drift = state.clock * 0.6;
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
            if (settled > 0.03) {
              // Drawn to darken (multiply) so the ground's relief reads
              // through: a pale grey dusting, darker where it lies deep.
              const shade = 214 - 120 * settled ** 1.3 + noise * 10;
              below[i * 4] = shade + 4;
              below[i * 4 + 1] = shade + 1;
              below[i * 4 + 2] = shade - 4;
              alpha = Math.min(0.9, 1.1 * settled ** 0.9);
            }
            below[i * 4 + 3] = alpha * fade * 255;
            const thick = between(air, n, fx, fy);
            alpha = 0;
            if (thick > 0.1) {
              // The cloud's top in billows: lit on its north-west side,
              // shadowed in the folds between them; a thin veil the ground
              // reads through, and the umbrella with a clear edge, densest
              // over its core.
              const slope = between(air, n, fx - 1.4, fy - 1.4) - between(air, n, fx + 1.4, fy + 1.4);
              const lit = Math.max(-1, Math.min(1, slope * 9));
              // Rounded billows with darker seams between them.
              const billow = 1 - 2 * Math.abs(grain[(i + Math.floor(drift) * 3) % grain.length]);
              const body = smoothstep(0.46, 0.53, thick + noise * 0.06);
              const core = smoothstep(0.6, 0.95, thick);
              // Bright tops, a darker rim where the umbrella thins out.
              const rim = body * (1 - smoothstep(0.5, 0.62, thick));
              const light = 178 + 46 * lit + 48 * billow * body + 14 * noise - 26 * core - 44 * rim;
              above[i * 4] = light + 8;
              above[i * 4 + 1] = light + 3;
              above[i * 4 + 2] = light - 8;
              const veil = 0.2 * smoothstep(0.1, 0.4, thick);
              alpha = Math.max(veil, body * (0.62 + 0.3 * core));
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
                  // Grey pumice and ash, streaked out from the vent as it
                  // settled, and still hot for a while.
                  const angle = Math.atan2(fy - c, fx - c);
                  const streak = 0.5 + 0.5 * Math.sin(angle * 38 + noise * 4);
                  const hot = clamp01(1 - age / 5);
                  let fr = 196 + 18 * streak + noise * 24 + 50 * hot;
                  let fg = 186 + 16 * streak + noise * 24 + 6 * hot;
                  let fb = 166 + 12 * streak + noise * 20 - 40 * hot;
                  let a = 0.93 * edge * shown;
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
        const r = Math.max(6, across / 2 * pixelsPerKm(at)) * ratio;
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
        ctx.lineWidth = Math.max(2, r * 0.09);
        const wall = ctx.createLinearGradient(x - r, y - r, x + r, y + r);
        wall.addColorStop(0, 'rgba(24,20,18,0.85)');
        wall.addColorStop(0.5, 'rgba(120,108,96,0.6)');
        wall.addColorStop(1, 'rgba(236,224,204,0.85)');
        ctx.strokeStyle = wall;
        ctx.beginPath();
        ctx.ellipse(x, y, r * 0.95, r * 0.87, 0.3, 0, Math.PI * 2);
        ctx.stroke();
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
        const strength = explosive ? (live ? 1 : 0.35 * fade) : (live ? 0.9 : 0.3 * fade);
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
        if (explosive && live) drawColumn(ctx, x, y, scale, ratio, strength);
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
      function drawColumn(ctx, x, y, scale, ratio, strength) {
        const meta = state.meta;
        const t = state.motion ? state.clock : 0;
        const radius = columnRadius(scale, meta) * ratio;
        const rise = Math.min(1, state.hours / 0.6);
        const size = radius * (0.35 + 0.65 * rise);
        ctx.save();
        ctx.globalAlpha = strength;
        // A soft shadow under the column on the cloud and the ground.
        halo(ctx, x + size * 0.35, y + size * 0.45, size * 1.6,
          [[0, 'rgba(20,18,16,0.38)'], [0.6, 'rgba(20,18,16,0.14)'], [1, 'rgba(20,18,16,0)']]);
        // Billows rolling round the dome.
        for (let k = 0; k < 9; k += 1) {
          const angle = k / 9 * Math.PI * 2 + t * 0.25 * (k % 2 ? 1 : -1);
          const swell = 0.5 + 0.5 * Math.sin(t * 1.3 + k * 1.7);
          const r = size * (0.42 + 0.12 * swell);
          const px = x + Math.cos(angle) * size * 0.55;
          const py = y + Math.sin(angle) * size * 0.55;
          const light = ctx.createRadialGradient(px - r * 0.35, py - r * 0.35, r * 0.1, px, py, r);
          light.addColorStop(0, 'rgba(236,232,224,0.96)');
          light.addColorStop(0.55, 'rgba(170,164,154,0.92)');
          light.addColorStop(1, 'rgba(112,106,98,0)');
          ctx.fillStyle = light;
          ctx.beginPath();
          ctx.arc(px, py, r, 0, Math.PI * 2);
          ctx.fill();
        }
        const crown = ctx.createRadialGradient(x - size * 0.25, y - size * 0.3, size * 0.05, x, y, size * 0.75);
        crown.addColorStop(0, 'rgba(250,248,242,1)');
        crown.addColorStop(0.6, 'rgba(196,190,180,0.95)');
        crown.addColorStop(1, 'rgba(140,134,124,0)');
        ctx.fillStyle = crown;
        ctx.beginPath();
        ctx.arc(x, y, size * 0.75, 0, Math.PI * 2);
        ctx.fill();
        // Lightning in the ash of a big eruption.
        if ((meta.vei || 0) >= 5 && state.motion) {
          if (Math.random() < 0.09) {
            const angle = Math.random() * Math.PI * 2;
            const points = [[x + Math.cos(angle) * size * 0.2, y + Math.sin(angle) * size * 0.2]];
            let heading = angle;
            for (let k = 0; k < 7; k += 1) {
              heading += (Math.random() - 0.5) * 1.2;
              const [px, py] = points[points.length - 1];
              points.push([px + Math.cos(heading) * size * 0.16, py + Math.sin(heading) * size * 0.16]);
            }
            state.bolts.push({ points, born: state.clock });
          }
          state.bolts = state.bolts.filter(bolt => state.clock - bolt.born < 0.16);
          ctx.globalCompositeOperation = 'lighter';
          for (const bolt of state.bolts) {
            const flicker = 1 - (state.clock - bolt.born) / 0.16;
            ctx.globalAlpha = strength * flicker;
            halo(ctx, bolt.points[0][0], bolt.points[0][1], size * 0.7,
              [[0, 'rgba(200,214,255,0.55)'], [1, 'rgba(160,180,255,0)']]);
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
        drawCaldera(ctx, at, ratio);
        // The cloud, and its shadow cast to the south-east on what is below.
        const sky = warped(2, at, cloud.canvas, state.meta.local, ratio);
        ctx.save();
        ctx.globalAlpha = 0.24;
        ctx.filter = `brightness(0) blur(${Math.round(3 * ratio)}px)`;
        ctx.drawImage(sky, 9 * ratio, 12 * ratio);
        ctx.restore();
        ctx.drawImage(sky, 0, 0);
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

    return { create, framePosition, arrivalHours, lavaColour, placeLabel, FATE_COLOURS };
  }));
