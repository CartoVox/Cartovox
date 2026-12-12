/* CartoVox Cataclysm Lab scene: an eruption drawn live over the World map.

   The server plays the eruption (world/eruption.py) and sends it as one
   sheet of tiles (world/cataclysm.py scene_image): frame by frame the ash
   aloft and the ash on the ground over a wide square about the vent, and a
   last tile, on a finer near square, of the hour lava, pyroclastic flows
   and lahars reached each cell. This module blends those for any hour and
   draws them on a canvas laid over the map in its projection: the ash on
   the ground, the flows, their heat, and the cloud over all. The vent's
   glow and sparks and the churn of a flow's front are illustration; where
   the ash and the flows go, and the towns' readings, are the simulation's.

   Nothing here fetches or decides: cataclysm-lab.js loads the sheet, sets
   the hour and the towns, and says when to draw. */
(function attachAtlasCataclysmScene(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCataclysmScene = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function cataclysmSceneModule() {
    'use strict';
    /* Patches a side the square is warped in: each is drawn with its own
       affine map, so the square follows any projection. */
    const PATCHES = 8;
    /* The drawn field is this many times finer than the simulated one, its
       edges broken by a fixed grain. */
    const DETAIL = 2;
    const FATE_COLOURS = Object.freeze({
      buried: '#e0442e', cut_off: '#f08a24', spoiled: '#e8c547', dusted: '#c9c3b6', safe: '#6fd08c',
    });

    /* A frame's blend weights: the two tiles either side of an hour and
       how far between them it falls. Exported for tests. */
    function framePosition(hours, endHours, frames) {
      const span = Math.max(1e-6, Number(endHours) || 1);
      const position = Math.max(0, Math.min(1, (Number(hours) || 0) / span)) * (frames - 1);
      const index = Math.min(frames - 2, Math.floor(position));
      return { index, mix: position - index };
    }

    /* A byte of the sheet's buried tile as an hour; Infinity where the
       ground was never buried. Exported for tests. */
    function arrivalHours(byte, endHours) {
      return byte > 0 ? (byte - 1) / 253 * endHours : Infinity;
    }

    /* Lava's colour as it cools: white-yellow at the vent's mouth, orange,
       a dull red and then a dark crust, by hours since it arrived. */
    function lavaColour(age) {
      const stops = [[0, [255, 236, 150]], [2, [255, 150, 40]], [12, [214, 62, 20]],
        [48, [110, 30, 22]], [160, [52, 40, 38]]];
      let i = 0;
      while (i < stops.length - 2 && age > stops[i + 1][0]) i += 1;
      const [a, ca] = stops[i];
      const [b, cb] = stops[i + 1];
      const f = Math.max(0, Math.min(1, (age - a) / (b - a)));
      return ca.map((v, k) => v + (cb[k] - v) * f);
    }

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const node = id => doc.getElementById?.(id) || null;
      const state = {
        meta: null, tiles: null, n: 0, hours: 0, places: [], visible: false,
        motion: true, clock: 0, frameId: null, last: 0, sparks: [], onTick: null,
      };
      let canvas = null;
      // Offscreen layers: the ash on the ground and the cloud on the wide
      // square, the flows and their heat on the near one.
      let ground = null;
      let cloud = null;
      let flowsLayer = null;
      let glow = null;
      let grain = null;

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

      /* The sheet as plain byte arrays, one per tile. */
      function load(meta, image) {
        const n = meta.local.cells;
        const tiles = meta.tiles;
        const sheet = doc.createElement('canvas');
        sheet.width = n * tiles;
        sheet.height = n * tiles;
        const ctx = sheet.getContext('2d', { willReadFrequently: true });
        ctx.drawImage(image, 0, 0);
        const pixels = ctx.getImageData(0, 0, sheet.width, sheet.height).data;
        const count = meta.frames + 1;
        const out = [];
        for (let index = 0; index < count; index += 1) {
          const row = Math.floor(index / tiles);
          const col = index % tiles;
          const tile = new Uint8Array(n * n * 3);
          for (let y = 0; y < n; y += 1) {
            const from = ((row * n + y) * sheet.width + col * n) * 4;
            for (let x = 0; x < n; x += 1) {
              tile[(y * n + x) * 3] = pixels[from + x * 4];
              tile[(y * n + x) * 3 + 1] = pixels[from + x * 4 + 1];
              tile[(y * n + x) * 3 + 2] = pixels[from + x * 4 + 2];
            }
          }
          out.push(tile);
        }
        state.meta = meta;
        state.tiles = out;
        state.n = n;
        state.sparks = [];
        const size = n * DETAIL;
        const layerOf = (side) => {
          const made = doc.createElement('canvas');
          made.width = side;
          made.height = side;
          return { canvas: made, image: made.getContext('2d').createImageData(side, side) };
        };
        ground = layerOf(size);
        cloud = layerOf(size);
        flowsLayer = layerOf(size);
        glow = layerOf(Math.max(8, Math.round(n / 2)));
        grain = makeGrain(size, meta.local.lat * 1000 + meta.local.lon);
      }

      /* A fixed fractal grain, -1..1, that warps where the field is read so
         a cloud's edge frays instead of showing the simulated cells. */
      function makeGrain(size, seed) {
        let s = Math.abs(Math.floor(seed * 9301 + 49297)) % 233280 || 1;
        const random = () => { s = (s * 9301 + 49297) % 233280; return s / 233280 - 0.5; };
        const out = new Float32Array(size * size);
        for (const step of [32, 16, 8, 4, 2]) {
          const stride = Math.ceil(size / step) + 1;
          const lattice = Float32Array.from({ length: stride * stride }, random);
          const weight = (step / 32) ** 0.6;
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

      /* Fade towards a square's edge, so what it holds thins away instead
         of stopping at a line. */
      function edgeFade(n, fx, fy) {
        const edge = Math.min(fx, fy, n - fx, n - fy) / (n * 0.14);
        if (edge >= 1) return 1;
        const soft = Math.max(0, edge);
        return soft * soft * (3 - 2 * soft);
      }

      /* The wide square at the current hour: the ash on the ground (a warm
         grey darkening as it deepens) and the cloud, lit from the north-west
         so it reads as a body of smoke rather than a stain. */
      function paintAsh() {
        const meta = state.meta;
        const n = state.n;
        const size = n * DETAIL;
        const { index, mix } = framePosition(state.hours, meta.end_h, meta.frames);
        const a = state.tiles[index];
        const b = state.tiles[index + 1];
        const air = new Float32Array(n * n);
        const down = new Float32Array(n * n);
        for (let k = 0; k < n * n; k += 1) {
          air[k] = (a[k * 3] * (1 - mix) + b[k * 3] * mix) / 255;
          down[k] = (a[k * 3 + 1] * (1 - mix) + b[k * 3 + 1] * mix) / 255;
        }
        const below = ground.image.data;
        const above = cloud.image.data;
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
            if (settled > 0.02) {
              const shade = 168 - 92 * settled + noise * 16;
              below[i * 4] = shade + 8;
              below[i * 4 + 1] = shade + 2;
              below[i * 4 + 2] = shade - 8;
              alpha = Math.min(0.88, 0.78 * settled ** 1.25);
            }
            below[i * 4 + 3] = alpha * fade * 255;
            const thick = between(air, n, fx, fy);
            alpha = 0;
            if (thick > 0.015) {
              const slope = between(air, n, fx - 1.2, fy - 1.2) - between(air, n, fx + 1.2, fy + 1.2);
              const lit = Math.max(-1, Math.min(1, slope * 3));
              const body = Math.min(1, thick * 1.25);
              const light = 66 + 92 * (1 - body) ** 1.5 + 42 * lit + noise * 12;
              above[i * 4] = light + 9;
              above[i * 4 + 1] = light + 5;
              above[i * 4 + 2] = light + 2;
              alpha = Math.max(0, Math.min(0.94, (thick ** 0.8) * 1.1 + noise * 0.08 * thick));
            }
            above[i * 4 + 3] = alpha * fade * 255;
          }
        }
        ground.canvas.getContext('2d').putImageData(ground.image, 0, 0);
        cloud.canvas.getContext('2d').putImageData(cloud.image, 0, 0);
      }

      /* The near square at the current hour: lava cooling from white heat
         to a dark crust, a pyroclastic flow's churning front and the pale
         ground it leaves, lahars of grey-brown mud down the channels; and
         their heat into the glow layer. */
      function paintFlows() {
        const meta = state.meta;
        const n = state.n;
        const size = n * DETAIL;
        const end = meta.end_h;
        const hours = state.hours;
        const still = state.tiles[meta.frames];
        const pixels = flowsLayer.image.data;
        const heat = glow.image.data;
        heat.fill(0);
        const glowSize = glow.canvas.width;
        const glowScale = glowSize / n;
        const warm = (sx, sy, r, g, b, a) => {
          const gi = (Math.floor(sy * glowScale) * glowSize + Math.floor(sx * glowScale)) * 4;
          if (a <= heat[gi + 3]) return;
          heat[gi] = r; heat[gi + 1] = g; heat[gi + 2] = b; heat[gi + 3] = a;
        };
        const t = state.clock;
        // Which cells each flow has reached by now, read between cells so
        // the edges are smooth, and when, read at the nearest cell.
        const reachedLava = new Float32Array(n * n);
        const reachedFlow = new Float32Array(n * n);
        const reachedMud = new Float32Array(n * n);
        let any = false;
        for (let k = 0; k < n * n; k += 1) {
          reachedLava[k] = arrivalHours(still[k * 3], end) <= hours ? 1 : 0;
          reachedFlow[k] = arrivalHours(still[k * 3 + 1], end) <= hours ? 1 : 0;
          reachedMud[k] = arrivalHours(still[k * 3 + 2], end) <= hours ? 1 : 0;
          any = any || reachedLava[k] > 0 || reachedFlow[k] > 0 || reachedMud[k] > 0;
        }
        if (!any) {
          pixels.fill(0);
        } else {
          for (let y = 0; y < size; y += 1) {
            for (let x = 0; x < size; x += 1) {
              const i = y * size + x;
              const noise = grain[i];
              const twist = grain[(i + 7919) % grain.length];
              // A finer fray than the ash's: flows have sharper edges.
              const fx = (x + 0.5 + noise * 1.6) / DETAIL;
              const fy = (y + 0.5 + twist * 1.6) / DETAIL;
              const sx = Math.min(n - 1, Math.max(0, Math.floor(fx)));
              const sy = Math.min(n - 1, Math.max(0, Math.floor(fy)));
              const k = (sy * n + sx) * 3;
              const edge = cover => Math.max(0, Math.min(1, (cover - 0.35) / 0.3));
              let r = 0; let g = 0; let b = 0; let alpha = 0;
              const mudCover = edge(between(reachedMud, n, fx, fy));
              if (mudCover > 0) {
                const age = Math.max(0, hours - arrivalHours(still[k + 2], end));
                const wet = Math.max(0, 1 - age / 24);
                r = 92 - 22 * wet + noise * 12; g = 76 - 20 * wet + noise * 10; b = 60 - 16 * wet + noise * 8;
                if (age < 1.5) {
                  // The front: a churning brown surge.
                  const churn = 0.5 + 0.5 * Math.sin(t * 6 + noise * 9);
                  r += 50 * churn; g += 38 * churn; b += 22 * churn;
                }
                alpha = 0.92 * mudCover;
              }
              const flowCover = edge(between(reachedFlow, n, fx, fy));
              if (flowCover > 0) {
                const age = Math.max(0, hours - arrivalHours(still[k + 1], end));
                const hot = Math.max(0, 1 - age / 4);
                // Grey pumice and ash, streaked as it settled.
                const streak = 0.5 + 0.5 * Math.sin((fx + fy * 0.6) * 1.7 + noise * 6);
                let fr = 152 + 12 * streak + 60 * hot + noise * 16;
                let fg = 146 + 11 * streak + 10 * hot + noise * 16;
                let fb = 138 + 10 * streak - 40 * hot + noise * 16;
                if (age < 1) {
                  // The front: a billowing grey cloud racing over the ground.
                  const churn = 0.5 + 0.5 * Math.sin(t * 7 + noise * 11 + twist * 7);
                  const shade = 120 + 110 * churn;
                  fr = shade; fg = shade - 4; fb = shade - 10;
                }
                r = r * (1 - flowCover) + fr * flowCover;
                g = g * (1 - flowCover) + fg * flowCover;
                b = b * (1 - flowCover) + fb * flowCover;
                alpha = Math.max(alpha, 0.94 * flowCover);
                if (hot > 0) warm(sx, sy, 255, 110 * hot + 40, 30, 190 * hot * flowCover);
              }
              const lavaCover = edge(between(reachedLava, n, fx, fy));
              if (lavaCover > 0) {
                const age = Math.max(0, hours - arrivalHours(still[k], end));
                const [lr, lg, lb] = lavaColour(age);
                const crack = age > 8 && noise > 0.25 ? 0.6 : 1;
                r = r * (1 - lavaCover) + lr * crack * lavaCover;
                g = g * (1 - lavaCover) + lg * crack * lavaCover;
                b = b * (1 - lavaCover) + lb * crack * lavaCover;
                alpha = Math.max(alpha, 0.97 * lavaCover);
                if (age < 72) {
                  const heatLeft = Math.max(0, 1 - age / 72);
                  warm(sx, sy, 255, 120 * heatLeft, 24, 255 * heatLeft * lavaCover);
                }
              }
              pixels[i * 4] = r;
              pixels[i * 4 + 1] = g;
              pixels[i * 4 + 2] = b;
              pixels[i * 4 + 3] = alpha * 255;
            }
          }
        }
        flowsLayer.canvas.getContext('2d').putImageData(flowsLayer.image, 0, 0);
        glow.canvas.getContext('2d').putImageData(glow.image, 0, 0);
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
         next and no seam shows; then the layer onto the map. */
      let layer = null;
      function drawWarped(ctx, at, source, overlap, square) {
        const target = ctx.canvas;
        if (!layer) layer = doc.createElement('canvas');
        if (layer.width !== target.width || layer.height !== target.height) {
          layer.width = target.width;
          layer.height = target.height;
        }
        const flat = layer.getContext('2d');
        flat.setTransform(1, 0, 0, 1, 0, 0);
        flat.clearRect(0, 0, layer.width, layer.height);
        const ratio = target.width / Math.max(1, at.view.width);
        flat.scale(ratio, ratio);
        flat.imageSmoothingEnabled = true;
        flat.globalCompositeOperation = 'lighter';
        warpInto(flat, at, source, overlap, square);
        flat.globalCompositeOperation = 'source-over';
        ctx.save();
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.drawImage(layer, 0, 0);
        ctx.restore();
      }

      function warpInto(ctx, at, source, overlap, square) {
        const local = square;
        const half = local.half_km;
        const size = source.width;
        const step = size / PATCHES;
        const km = 2 * half / PATCHES;
        for (let pi = 0; pi < PATCHES; pi += 1) {
          for (let pj = 0; pj < PATCHES; pj += 1) {
            const east = -half + pj * km;
            const north = half - pi * km;
            const p00 = squarePoint(at, east, north, local);
            const p10 = squarePoint(at, east + km, north, local);
            const p01 = squarePoint(at, east, north - km, local);
            const p11 = squarePoint(at, east + km, north - km, local);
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
            const cx = (p00.x + p10.x + p01.x + p11.x) / 4;
            const cy = (p00.y + p10.y + p01.y + p11.y) / 4;
            const grow = (p) => {
              const dx = p.x - cx; const dy = p.y - cy;
              const length = Math.hypot(dx, dy) || 1;
              return [p.x + dx / length * overlap, p.y + dy / length * overlap];
            };
            ctx.beginPath();
            ctx.moveTo(...grow(p00));
            ctx.lineTo(...grow(p10));
            ctx.lineTo(...grow(p11));
            ctx.lineTo(...grow(p01));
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

      /* The vent: a pulsing glow, a shock ring at the first blast and
         sparks thrown out while it erupts. Illustration, sized to the map. */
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
        const base = Math.max(explosive ? 13 : 9, Math.min(90, (explosive ? 5 : 2.5) * scale)) * ratio;
        const strength = explosive ? (live ? 1 : 0.35 * fade) : (live ? 0.85 : 0.3 * fade);
        if (strength <= 0.01) return;
        ctx.save();
        ctx.globalCompositeOperation = 'lighter';
        const halo = (radius, stops) => {
          const light = ctx.createRadialGradient(vent.x * ratio, vent.y * ratio, 0,
            vent.x * ratio, vent.y * ratio, radius);
          stops.forEach(([offset, colour]) => light.addColorStop(offset, colour));
          ctx.fillStyle = light;
          ctx.fillRect(vent.x * ratio - radius, vent.y * ratio - radius, radius * 2, radius * 2);
        };
        ctx.globalAlpha = strength;
        halo(base * 3.2 * pulse, [[0, 'rgba(255,90,20,0.55)'], [0.4, 'rgba(255,60,0,0.18)'], [1, 'rgba(255,40,0,0)']]);
        halo(base * pulse, [[0, 'rgba(255,255,235,1)'], [0.25, 'rgba(255,214,90,0.95)'], [0.6, 'rgba(255,90,10,0.5)'], [1, 'rgba(255,60,0,0)']]);
        // The first blast's shock ring, out over the first hour.
        if (explosive && hours < 1.2) {
          const f = hours / 1.2;
          ctx.globalAlpha = (1 - f) * 0.8;
          ctx.strokeStyle = 'rgba(255,226,160,1)';
          ctx.lineWidth = (1 + 3 * (1 - f)) * ratio;
          ctx.beginPath();
          ctx.arc(vent.x * ratio, vent.y * ratio, base * (1 + 9 * f), 0, Math.PI * 2);
          ctx.stroke();
        }
        if (state.motion && live) {
          const want = explosive ? 160 : 90;
          while (state.sparks.length < want) {
            state.sparks.push({ a: Math.random() * Math.PI * 2, t: Math.random(), speed: 0.25 + Math.random() * 0.5,
              reach: (explosive ? 2.6 : 1.4) * (0.4 + Math.random() ** 2 * 1.6), size: 0.6 + Math.random() ** 3 * 1.8 });
          }
          for (const spark of state.sparks) {
            const f = (spark.t + t * spark.speed) % 1;
            const r = base * (0.3 + spark.reach * f);
            const x = vent.x * ratio + Math.cos(spark.a) * r;
            const y = vent.y * ratio + Math.sin(spark.a) * r - base * 0.6 * f * f;
            ctx.globalAlpha = strength * (1 - f * f);
            ctx.fillStyle = spark.size > 1.6 ? '#ffe9a0' : '#ff8c2e';
            ctx.fillRect(x, y, spark.size * ratio, spark.size * 1.4 * ratio);
          }
        }
        ctx.restore();
      }

      /* The towns the reading names: a ring in the colour of their fate and
         the ash on them, as the panel lists them. */
      function drawPlaces(ctx, at, ratio) {
        ctx.save();
        ctx.font = `${Math.round(11 * ratio)}px system-ui, -apple-system, sans-serif`;
        ctx.textBaseline = 'middle';
        for (const place of state.places) {
          const point = project(at, place.lat, place.lon);
          if (!point || point.x < -40 || point.y < -40 || point.x > at.view.width + 40
              || point.y > at.view.height + 40) continue;
          const shown = place.from_h == null || state.hours >= place.from_h;
          const colour = shown ? (FATE_COLOURS[place.fate] || '#ffffff') : '#ffffff';
          const x = point.x * ratio;
          const y = point.y * ratio;
          ctx.lineWidth = 2.2 * ratio;
          ctx.strokeStyle = 'rgba(12,14,18,0.85)';
          ctx.beginPath();
          ctx.arc(x, y, 6 * ratio, 0, Math.PI * 2);
          ctx.stroke();
          ctx.lineWidth = 1.6 * ratio;
          ctx.strokeStyle = colour;
          ctx.stroke();
          if (place.text && shown) {
            // A small tag under the ring, clear of the map's own name.
            const width = ctx.measureText(place.text).width + 10 * ratio;
            const height = 15 * ratio;
            const left = x - width / 2;
            const top = y + 9 * ratio;
            ctx.fillStyle = 'rgba(14,16,20,0.82)';
            ctx.beginPath();
            if (ctx.roundRect) ctx.roundRect(left, top, width, height, 7 * ratio);
            else ctx.rect(left, top, width, height);
            ctx.fill();
            ctx.fillStyle = colour;
            ctx.textAlign = 'center';
            ctx.fillText(place.text, x, top + height / 2 + 0.5 * ratio);
            ctx.textAlign = 'start';
          }
        }
        ctx.restore();
      }

      function draw() {
        const surface = ensureCanvas();
        if (!surface) return;
        const at = state.visible && state.meta ? screen() : null;
        if (!at) {
          surface.classList.add('hidden');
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
        const near = state.meta.near || state.meta.local;
        paintFlows();
        ctx.save();
        ctx.scale(ratio, ratio);
        ctx.imageSmoothingEnabled = true;
        drawWarped(ctx, at, ground.canvas, 0, state.meta.local);
        drawWarped(ctx, at, flowsLayer.canvas, 0, near);
        // Fresh lava and hot flows light the ground about them.
        ctx.globalCompositeOperation = 'lighter';
        ctx.globalAlpha = state.motion ? 0.55 + 0.12 * Math.sin(state.clock * 5.3) : 0.6;
        drawWarped(ctx, at, glow.canvas, 0, near);
        ctx.globalCompositeOperation = 'source-over';
        ctx.globalAlpha = 1;
        drawWarped(ctx, at, cloud.canvas, 0, state.meta.local);
        ctx.restore();
        drawVent(ctx, at, ratio);
        drawPlaces(ctx, at, ratio);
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
          state.tiles = null;
          state.visible = false;
          canvas?.classList.add('hidden');
        },
        isShown: () => state.visible,
        /* Where the vent and the square's corners fall on screen (tests). */
        layout() {
          const at = state.meta ? screen() : null;
          if (!at) return null;
          const half = state.meta.local.half_km;
          return { vent: squarePoint(at, 0, 0), northWest: squarePoint(at, -half, half),
            southEast: squarePoint(at, half, -half), view: { width: at.view.width, height: at.view.height } };
        },
        meta: () => state.meta,
        dispose() {
          stop();
          canvas?.remove?.();
          canvas = null;
        },
      });
    }

    return { create, framePosition, arrivalHours, lavaColour, FATE_COLOURS };
  }));
