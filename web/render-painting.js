/* Painting in Render Studio: brushes, erasers and stamp scatter on drawing layers.

   A painting is the strokes that made it. Every stroke keeps its path (sheet
   percentages, with the pen's pressure at each point) and the brush it was
   painted with, and this file and world/map_painting.py turn the same record
   into the same dabs, the same scattered stamps and the same pixels at any
   size. The shared part avoids anything two languages might round
   differently: positions are interpolated in one order of operations,
   randomness is a 32-bit integer hash, there is no trigonometry and every
   value is rounded half up. tests/test_map_painting.py and
   tests/test_map_painting_parity.py hold the two sides to each other. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRenderPainting = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-US's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
  // Interface text in the reader's language (web/interface-language.js).
  const uiText = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const TOOLS = ['brush', 'erase', 'stamp'];
  const PRESSURE_MODES = ['both', 'size', 'opacity', 'none'];
  const TREE_STAMPS = {pine: 0, broadleaf: 1, tropical: 2, dead: 3, reeds: 4};
  const RELIEF_STAMPS = {mountain: 0, hill: 1, volcano: 2};
  // 'art' scatters one of the sheet's own artwork assets (stroke.asset).
  // Subjects only the painted set draws (world/map_painted_stamps.py).
  const PAINTED_TREE_STAMPS = {swamp: 5, grass: 6};
  const STAMPS = ['forest', 'range', 'mountain', 'hill', 'volcano', 'pine', 'broadleaf', 'tropical', 'dead', 'reeds',
    'swamp', 'grass', 'dune', 'town', 'city', 'castle', 'ruins', 'hamlet', 'village', 'port', 'open_city', 'capital',
    'serpent', 'whale', 'kraken', 'galleon', 'wind_head', 'rose', 'art'];
  // Sea ornaments (world/sea_ornaments.py); "Decorate the seas" lays them as
  // one-stamp strokes whose ids start `seas-` until the author keeps them.
  const SEA_STAMPS = ['serpent', 'whale', 'kraken', 'galleon', 'wind_head', 'rose'];
  const ROLLED = 'seas-', KEPT = 'kept-sea-';
  const COMMON = ['id', 'layer', 'tool', 'points', 'size', 'opacity', 'pressure'];
  const KEYS = {
    brush: [...COMMON, 'hardness', 'grain', 'color'].sort().join(','),
    erase: [...COMMON, 'hardness', 'grain'].sort().join(','),
    stamp: [...COMMON, 'stamp', 'seed', 'spacing', 'jitter', 'scale_jitter', 'snow'].sort().join(','),
  };
  const LIMITS = {strokes: 2000, stroke_points: 256, points: 60000, dabs: 6000, stamps: 600};
  // A stamp stroke's turn (degrees either way) and colour variation (0-1),
  // 0 when left out (world/map_painting.py STAMP_VARIATION).
  const STAMP_VARIATION = {rotate_jitter: [0, 180, 'rotation'], color_jitter: [0, 1, 'colour variation']};
  const SHADE_RANGE = .3, WARMTH_RANGE = .15;
  const DAB_SPACING = .1, MIN_STEP = 1e-4, MIN_PRESSURE_SIZE = .2, MIN_PRESSURE_STAMP = .4;
  const GRAIN_CELLS = 360, MIN_TREE_PX = 3, MIN_RELIEF_PX = 6;

  function number(value, lo, hi, label) {
    if (typeof value !== 'number' || !Number.isFinite(value) || value < lo || value > hi) {
      throw Error(uiText('Painting {label} must be a number from {min} to {max}.', {label, min: lo, max: hi}));
    }
    return value;
  }

  const ART_KEYS = [...KEYS.stamp.split(','), 'asset'].sort().join(',');
  /* The fields a stroke has: an artwork stamp also names its artwork, and a
     stamp stroke may carry its turn and colour variation. */
  function keysOf(raw) {
    if (raw.tool !== 'stamp') return KEYS[raw.tool];
    const keys = (raw.stamp === 'art' ? ART_KEYS : KEYS.stamp).split(',');
    for (const key of Object.keys(STAMP_VARIATION)) if (Object.hasOwn(raw, key)) keys.push(key);
    return keys.sort().join(',');
  }
  /* `assetIds`: the sheet's artwork, which an artwork stamp must name (not
     checked when left out). */
  function validate(value, layerIds = ['base'], assetIds = null) {
    if (value == null) return [];
    if (!Array.isArray(value) || value.length > LIMITS.strokes) throw Error(uiText('A sheet holds at most {count} painted strokes.', {count: LIMITS.strokes}));
    const layers = new Set(layerIds), seen = new Set(), assets = assetIds ? new Set(assetIds) : null;
    let total = 0;
    const result = value.map(raw => {
      if (!raw || typeof raw !== 'object' || Array.isArray(raw) || !TOOLS.includes(raw.tool)
          || Object.keys(raw).sort().join(',') !== keysOf(raw)) throw Error(uiText('Invalid painted stroke.'));
      const item = {...raw};
      if (typeof item.id !== 'string' || !/^[a-zA-Z0-9_-]{1,80}$/.test(item.id) || seen.has(item.id)) throw Error(uiText('Invalid or duplicate painted stroke ID.'));
      seen.add(item.id);
      if (!layers.has(item.layer)) throw Error(uiText('Painting references a missing drawing layer.'));
      if (!PRESSURE_MODES.includes(item.pressure)) throw Error(uiText('Unknown pen pressure setting.'));
      if (!Array.isArray(item.points) || !item.points.length || item.points.length > LIMITS.stroke_points) {
        throw Error(uiText('Painted strokes need 1–{count} points.', {count: LIMITS.stroke_points}));
      }
      item.points = item.points.map(point => {
        if (!Array.isArray(point) || point.length !== 3) throw Error(uiText('Invalid painted point.'));
        return [number(point[0], 0, 100, 'x'), number(point[1], 0, 100, 'y'), number(point[2], 0, 1, uiText('pressure'))];
      });
      total += item.points.length;
      number(item.size, .05, 25, uiText('size'));
      number(item.opacity, 0, 1, uiText('opacity'));
      if (item.tool === 'stamp') {
        if (!STAMPS.includes(item.stamp)) throw Error(uiText('Unknown painting stamp.'));
        if (item.stamp === 'art' && (typeof item.asset !== 'string' || !/^[a-zA-Z0-9_-]{1,80}$/.test(item.asset) || (assets && !assets.has(item.asset)))) {
          throw Error(uiText('An artwork stamp names artwork that is not on this sheet.'));
        }
        if (!Number.isInteger(item.seed) || item.seed < 0 || item.seed > 2147483647) throw Error(uiText('A painting seed is a whole number from 0 to 2147483647.'));
        if (!Number.isInteger(item.snow) || item.snow < 0 || item.snow > 3) throw Error(uiText('Stamp snow is a whole number from 0 to 3.'));
        number(item.spacing, .1, 4, uiText('spacing'));
        number(item.jitter, 0, 4, uiText('scatter'));
        number(item.scale_jitter, 0, 1, uiText('size variation'));
        for (const [key, [lo, hi, label]] of Object.entries(STAMP_VARIATION)) item[key] = number(item[key] ?? 0, lo, hi, uiText(label));
      } else {
        number(item.hardness, 0, 1, uiText('hardness'));
        number(item.grain, 0, 1, uiText('texture'));
        if (item.tool === 'brush') {
          if (typeof item.color !== 'string' || !/^#[0-9a-f]{6}$/i.test(item.color)) throw Error(uiText('Paint colour must be a six-digit hex colour.'));
          item.color = item.color.toLowerCase();
        }
      }
      return item;
    });
    if (total > LIMITS.points) throw Error(uiText('A sheet\'s painting is limited to {count} points.', {count: LIMITS.points}));
    return result;
  }

  /* ----- the shared geometry (mirrors world/map_painting.py) ---------- */

  function mix(h) {
    h >>>= 0;
    h ^= h >>> 16; h = Math.imul(h, 0x7feb352d) >>> 0;
    h ^= h >>> 15; h = Math.imul(h, 0x846ca68b) >>> 0;
    h ^= h >>> 16;
    return h >>> 0;
  }
  function rand(seed, index, stream) {
    return mix(mix(mix(seed) ^ (Math.imul(index, 0x9e3779b1) >>> 0)) ^ (Math.imul(stream, 0x85ebca6b) >>> 0)) / 4294967296;
  }

  function walk(points, ratio, step, limit) {
    const xs = points.map(p => p[0] / 100), ys = points.map(p => p[1] / 100), ps = points.map(p => p[2]);
    let ux = 1, uy = 0;
    for (let i = 1; i < points.length; i++) {
      const dx = xs[i] - xs[i - 1], dy = (ys[i] - ys[i - 1]) * ratio, length = Math.sqrt(dx * dx + dy * dy);
      if (length > 0) { ux = dx / length; uy = dy / length; break; }
    }
    const out = [[xs[0], ys[0], ps[0], ux, uy, 0]];
    let travelled = 0, carry = 0;
    for (let i = 1; i < points.length; i++) {
      if (out.length >= limit) break;
      const ax = xs[i - 1], ay = ys[i - 1], pa = ps[i - 1], bx = xs[i], by = ys[i], pb = ps[i];
      const dx = bx - ax, dy = (by - ay) * ratio, length = Math.sqrt(dx * dx + dy * dy);
      if (length <= 0) continue;
      ux = dx / length; uy = dy / length;
      let at = step - carry;
      while (at <= length && out.length < limit) {
        const f = at / length;
        out.push([ax + (bx - ax) * f, ay + (by - ay) * f, pa + (pb - pa) * f, ux, uy, travelled + at]);
        at += step;
      }
      carry = length - (at - step);
      travelled += length;
    }
    return out;
  }
  const sizeFactor = (mode, p, floor) => (mode === 'both' || mode === 'size') ? floor + (1 - floor) * p : 1;
  const alphaFactor = (mode, p) => (mode === 'both' || mode === 'opacity') ? p : 1;

  function dabs(stroke, ratio) {
    const base = stroke.size / 100, step = Math.max(base * DAB_SPACING, MIN_STEP), mode = stroke.pressure;
    return walk(stroke.points, ratio, step, LIMITS.dabs).map(([x, y, p]) =>
      [x, y, base * sizeFactor(mode, p, MIN_PRESSURE_SIZE), stroke.opacity * alphaFactor(mode, p)]);
  }

  function strokeLength(points, ratio) {
    let total = 0;
    for (let i = 1; i < points.length; i++) {
      const dx = points[i][0] / 100 - points[i - 1][0] / 100, dy = (points[i][1] / 100 - points[i - 1][1] / 100) * ratio;
      total += Math.sqrt(dx * dx + dy * dy);
    }
    return total;
  }

  function scatter(stroke, ratio) {
    const kind = stroke.stamp, size = stroke.size / 100, step = Math.max(size * stroke.spacing, MIN_STEP);
    const mode = stroke.pressure, seed = stroke.seed, jitter = stroke.jitter;
    const total = kind === 'range' ? strokeLength(stroke.points, ratio) : 0;
    const placed = walk(stroke.points, ratio, step, LIMITS.stamps).map(([x, y, p, ux, uy, s], index) => {
      const rPerp = rand(seed, index, 0), rAlong = rand(seed, index, 1), rScale = rand(seed, index, 2);
      const rVariant = rand(seed, index, 3), rMirror = rand(seed, index, 4), rKind = rand(seed, index, 5);
      let scale = (1 + (rScale * 2 - 1) * stroke.scale_jitter) * sizeFactor(mode, p, MIN_PRESSURE_STAMP);
      let perp = (rPerp * 2 - 1) * jitter * size;
      const along = (rAlong - .5) * step * Math.min(1, jitter);
      let base = kind, snow = stroke.snow;
      if (kind === 'forest') base = rKind < .45 ? 'pine' : 'broadleaf';
      else if (kind === 'range') {
        const t = total > 0 ? s / total : .5;
        scale *= .55 + .45 * (4 * t * (1 - t));
        if (rKind < .28) {
          const side = rMirror < .5 ? -1 : 1;
          base = 'hill'; scale = scale * .5;
          perp = side * (.45 + .35 * rPerp) * size;
        } else {
          base = 'mountain';
          snow = scale >= .9 ? snow : Math.max(0, snow - 1);
        }
      }
      if (base !== 'mountain') snow = 0;
      const nx = -uy, ny = ux;
      const instance = {x: x + nx * perp + ux * along, y: y + (ny * perp + uy * along) / ratio, kind: base,
        variant: Math.floor(rVariant * 4) % 4, mirror: rMirror < .5, size: size * scale, snow,
        alpha: stroke.opacity * alphaFactor(mode, p), i: index};
      if (kind === 'art') instance.asset = stroke.asset;
      const turn = stroke.rotate_jitter || 0, colour = stroke.color_jitter || 0;
      if (turn > 0) instance.angle = (rand(seed, index, 6) * 2 - 1) * turn;
      if (colour > 0) {
        instance.shade = 1 + (rand(seed, index, 7) * 2 - 1) * colour * SHADE_RANGE;
        instance.warmth = (rand(seed, index, 8) * 2 - 1) * colour * WARMTH_RANGE;
      }
      return instance;
    });
    return placed.sort((a, b) => (a.y - b.y) || (a.x - b.x) || (a.i - b.i));
  }

  function lattice(a, b) {
    return mix(mix((a >>> 0) ^ 0x68e31da4) ^ (Math.imul(b, 0x1b56c4e9) >>> 0)) / 4294967296;
  }
  function grain(x, y, ratio) {
    const gx = x * GRAIN_CELLS, gy = y * ratio * GRAIN_CELLS, ix = Math.floor(gx), iy = Math.floor(gy);
    const fx = gx - ix, fy = gy - iy, wx = fx * fx * (3 - 2 * fx), wy = fy * fy * (3 - 2 * fy);
    const n00 = lattice(ix, iy), n10 = lattice(ix + 1, iy), n01 = lattice(ix, iy + 1), n11 = lattice(ix + 1, iy + 1);
    const top = n00 + (n10 - n00) * wx, bottom = n01 + (n11 - n01) * wx;
    return top + (bottom - top) * wy;
  }

  function hex(color) { return [1, 3, 5].map(i => parseInt(color.slice(i, i + 2), 16)); }

  /* Lay one brush or eraser stroke into straight-alpha RGBA pixels, in place.
     `pixels` is cols × rows covering the sheet (width × height) from `origin`;
     pixels the stroke does not reach are left exactly as they were. */
  function paintStroke(pixels, cols, rows, stroke, width, height, ratio, origin = [0, 0], dabList = null) {
    const [ox, oy] = origin, list = dabList || dabs(stroke, ratio), boxes = [];
    for (const [x, y, diameter, alpha] of list) {
      const cx = x * width, cy = y * height, r = Math.max(diameter * width / 2, .5);
      const feather = Math.max((1 - stroke.hardness) * r, 1);
      const x0 = Math.max(Math.floor(cx - r - 1) - ox, 0), x1 = Math.min(Math.ceil(cx + r + 1) - ox, cols);
      const y0 = Math.max(Math.floor(cy - r - 1) - oy, 0), y1 = Math.min(Math.ceil(cy + r + 1) - oy, rows);
      if (x1 > x0 && y1 > y0 && alpha > 0) boxes.push([x0, x1, y0, y1, cx, cy, r, feather, alpha]);
    }
    if (!boxes.length) return null;
    let bx0 = Infinity, bx1 = -Infinity, by0 = Infinity, by1 = -Infinity;
    for (const b of boxes) { bx0 = Math.min(bx0, b[0]); bx1 = Math.max(bx1, b[1]); by0 = Math.min(by0, b[2]); by1 = Math.max(by1, b[3]); }
    const bw = bx1 - bx0, cover = new Float64Array(bw * (by1 - by0));
    for (const [x0, x1, y0, y1, cx, cy, r, feather, alpha] of boxes) {
      for (let Y = y0; Y < y1; Y++) {
        const py = Y + oy + .5 - cy, row = (Y - by0) * bw - bx0;
        for (let X = x0; X < x1; X++) {
          const px = X + ox + .5 - cx, d = Math.sqrt(px * px + py * py);
          let s = (r - d) / feather;
          if (s <= 0) continue;
          if (s > 1) s = 1;
          const value = s * s * (3 - 2 * s) * alpha;
          if (value > cover[row + X]) cover[row + X] = value;
        }
      }
    }
    const color = stroke.tool === 'brush' ? hex(stroke.color) : null;
    for (let Y = by0; Y < by1; Y++) {
      for (let X = bx0; X < bx1; X++) {
        let a = cover[(Y - by0) * bw + X - bx0];
        if (!(a > 0)) continue;
        if (stroke.grain > 0) {
          a = a * (1 - stroke.grain * grain((X + ox + .5) / width, (Y + oy + .5) / height, ratio));
          if (!(a > 0)) continue;
        }
        const k = (Y * cols + X) * 4, ad = pixels[k + 3] / 255;
        if (!color) { pixels[k + 3] = Math.floor(ad * (1 - a) * 255 + .5); continue; }
        const outA = a + ad * (1 - a);
        for (let c = 0; c < 3; c++) pixels[k + c] = Math.floor((color[c] * a + pixels[k + c] * ad * (1 - a)) / outA + .5);
        pixels[k + 3] = Math.floor(outA * 255 + .5);
      }
    }
    return [bx0, by0, bx1, by1];
  }

  /* The size and anchor of a stamp drawn `px` big from a stamp-sheet entry
     (trees by height, glyphs by width, from `reference`) or from an
     artwork's own picture (by width, centred): the width is rounded first
     and the height follows it, as world/map_painting.py draws artwork. */
  function spriteFrame(entry, px, mirror) {
    const k = px / (entry.art ? entry.width : entry.reference);
    const w = Math.max(1, Math.round(entry.width * k)), h = Math.max(1, Math.round(entry.height * k));
    const ax = entry.art ? Math.floor(w / 2) : Math.round((mirror ? entry.width - 1 - entry.ax : entry.ax) * k);
    const ay = entry.art ? Math.floor(h / 2) : Math.round(entry.ay * k);
    return {w, h, ax, ay};
  }

  /* The turn and colour an instance is drawn with: whole degrees and
     fiftieths, so stamps that differ by less share one drawing. */
  function variationKey(instance) {
    return [Math.round(instance.angle || 0), Math.round((instance.shade ?? 1) * 50) / 50,
      Math.round((instance.warmth || 0) * 50) / 50];
  }

  /* A stamp's straight-alpha pixels {data, width, height, ax, ay} shaded,
     warmed and turned about its anchor, as world/map_painting.py
     vary_sprite does it: colour first, then the turn, sampled bilinearly in
     premultiplied colour. */
  function varySprite(art, [degrees, shade, warmth]) {
    const {width: w, height: h, ax, ay} = art;
    let data = art.data;
    if (shade !== 1 || warmth !== 0) {
      const gains = [shade * (1 + warmth), shade, shade * (1 - warmth)];
      data = Uint8ClampedArray.from(data);
      for (let k = 0; k < data.length; k += 4) {
        for (let c = 0; c < 3; c++) data[k + c] = Math.min(255, Math.max(0, Math.floor(data[k + c] * gains[c] + .5)));
      }
    }
    if (!degrees) return {data, width: w, height: h, ax, ay};
    const turn = degrees * Math.PI / 180, cos = Math.cos(turn), sin = Math.sin(turn);
    const corners = [[-ax, -ay], [-ax, h - ay], [w - ax, -ay], [w - ax, h - ay]];
    const xs = corners.map(([x, y]) => x * cos - y * sin), ys = corners.map(([x, y]) => x * sin + y * cos);
    const left = Math.floor(Math.min(...xs)), top = Math.floor(Math.min(...ys));
    const nw = Math.ceil(Math.max(...xs)) - left, nh = Math.ceil(Math.max(...ys)) - top;
    const out = new Uint8ClampedArray(nw * nh * 4);
    const sample = (x, y, c) => {
      if (x < 0 || x >= w || y < 0 || y >= h) return 0;
      const k = (y * w + x) * 4;
      return c === 3 ? data[k + 3] : data[k + c] * data[k + 3] / 255;
    };
    for (let Y = 0; Y < nh; Y++) {
      for (let X = 0; X < nw; X++) {
        const gx = X + left + .5, gy = Y + top + .5;
        const sx = gx * cos + gy * sin + ax - .5, sy = -gx * sin + gy * cos + ay - .5;
        const x0 = Math.floor(sx), y0 = Math.floor(sy), fx = sx - x0, fy = sy - y0;
        const value = [0, 1, 2, 3].map(c => sample(x0, y0, c) * (1 - fx) * (1 - fy) + sample(x0 + 1, y0, c) * fx * (1 - fy)
          + sample(x0, y0 + 1, c) * (1 - fx) * fy + sample(x0 + 1, y0 + 1, c) * fx * fy);
        const k = (Y * nw + X) * 4, alpha = value[3];
        for (let c = 0; c < 3; c++) out[k + c] = alpha > 0 ? Math.floor(value[c] * 255 / alpha + .5) : 0;
        out[k + 3] = Math.floor(alpha + .5);
      }
    }
    return {data: out, width: nw, height: nh, ax: -left, ay: -top};
  }
  // Turned and tinted drawings, kept beside the sprite they were made from.
  const varied = new WeakMap();
  function variedSprite(art, instance) {
    const key = variationKey(instance);
    if (key[0] === 0 && key[1] === 1 && key[2] === 0) return art;
    let held = varied.get(art);
    if (!held) { held = new Map(); varied.set(art, held); }
    const id = key.join(',');
    if (!held.has(id)) held.set(id, varySprite(art, key));
    return held.get(id);
  }

  function spriteKey(instance) {
    return instance.kind === 'mountain' ? `mountain-${instance.snow}` : instance.kind;
  }

  /* Composite scattered stamps. `sprite(instance, px)` returns straight-alpha
     pixels {data, width, height, ax, ay} at that size, or null while loading. */
  function paintStamps(pixels, cols, rows, instances, width, height, sprite, origin = [0, 0]) {
    const [ox, oy] = origin;
    let complete = true;
    for (const instance of instances) {
      const cx = instance.x * width, cy = instance.y * height, reach = instance.size * width * 1.9 + 4;
      if (cx + reach < ox || cx - reach > ox + cols || cy + reach < oy || cy - reach > oy + rows) continue;
      const tree = Object.hasOwn(TREE_STAMPS, instance.kind) || Object.hasOwn(PAINTED_TREE_STAMPS, instance.kind);
      const px = Math.max(Math.round(instance.size * width), tree ? MIN_TREE_PX : MIN_RELIEF_PX);
      const drawn = sprite(instance, px);
      if (!drawn) { complete = false; continue; }
      const art = variedSprite(drawn, instance);
      const left = Math.floor(cx + .5) - art.ax - ox, top = Math.floor(cy + .5) - art.ay - oy;
      for (let y = Math.max(0, -top); y < art.height && top + y < rows; y++) {
        for (let x = Math.max(0, -left); x < art.width && left + x < cols; x++) {
          const s = (y * art.width + x) * 4, sa = art.data[s + 3] / 255 * instance.alpha;
          if (!(sa > 0)) continue;
          const k = ((top + y) * cols + left + x) * 4, da = pixels[k + 3] / 255, outA = sa + da * (1 - sa);
          for (let c = 0; c < 3; c++) pixels[k + c] = Math.floor((art.data[s + c] * sa + pixels[k + c] * da * (1 - sa)) / outA + .5);
          pixels[k + 3] = Math.floor(outA * 255 + .5);
        }
      }
    }
    return complete;
  }

  function sheetRatio(appearance, layers) {
    const scene = appearance?.scene || {};
    if (scene.space === 'local' || layers.includes('scene') || layers.includes('scene_grid')) {
      const [x, y] = ratioOf(scene.canvas || 'wide');
      return y / x;
    }
    return .5;
  }
  function ratioOf(canvas) {
    const named = {wide: [2, 1], landscape: [3, 2], square: [1, 1], portrait: [2, 3], tall: [1, 2]};
    if (named[canvas]) return named[canvas];
    const match = /^(\d{1,2}):(\d{1,2})$/.exec(String(canvas));
    return match ? [Number(match[1]), Number(match[2])] : [2, 1];
  }

  /* ----- the editor ---------------------------------------------------- */

  const PREVIEW_WIDTH = 1600;
  const round = (value, places) => Math.round(value * 10 ** places) / 10 ** places;

  function editor({document: doc, studio, canvas, canvasHeight, activeLayer, drawingLayers, shownFloor,
                   change, message, redraw, requestConfirmation, request = null, ownerId = () => '',
                   renderOptions = null}) {
    const node = id => doc.getElementById(id);
    const view = doc.defaultView;
    const listeners = [];
    const cache = new Map(), keys = new WeakMap(), sprites = new Map(), scaled = new Map();
    let live = null, cursor = null, frame = null, waiting = false, alive = true;

    const painting = () => studio.appearance?.painting || [];
    const ratio = () => sheetRatio(studio.appearance, studio.layers || []);
    const sheet = () => ({width: PREVIEW_WIDTH, height: Math.round(PREVIEW_WIDTH * ratio())});
    const tool = () => node('render-paint-tool')?.value || 'brush';
    const value = (id, lo, hi, fallback) => {
      const n = Number(node(id)?.value);
      return Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : fallback;
    };
    function listen(target, type, fn, options) {
      if (!target) return;
      target.addEventListener(type, fn, options);
      listeners.push([target, type, fn, options]);
    }
    function status(text) { const el = node('render-paint-status'); if (el) el.textContent = text; }
    function keyOf(stroke) {
      let key = keys.get(stroke);
      if (!key) { key = JSON.stringify(stroke); keys.set(stroke, key); }
      return key;
    }

    /* The stamp sheet for the sheet's look: painted stamps take the colours
       the look gives the Illustrated artwork, as the export draws them. The
       server draws the sheet for a look once; until it arrives, stamps wait. */
    let lookKey = null, lookSheet = null;
    function stampSheet() {
      const appearance = studio.appearance || {};
      const style = appearance.map_style || 'world', ramp = appearance.custom_ramp || null;
      const stamps = appearance.stamp_style || 'drawn';
      const key = JSON.stringify([style, ramp, stamps, style === 'world' ? ownerId() : '']);
      if (!request) return studio.catalog?.painting;
      if (key !== lookKey) {
        lookKey = key; lookSheet = null; sprites.clear(); scaled.clear();
        for (const entry of cache.values()) entry.stale = true;
        const query = new URLSearchParams({painting_look: style, stamp_style: stamps, world_id: ownerId() || ''});
        if (ramp) query.set('ramp', JSON.stringify(ramp));
        request(`/api/render-studio?${query}`).then(async response => {
          const value = await response.json();
          if (!response.ok) throw Error(value.error || uiText('The stamps for this look could not be drawn.'));
          if (!alive || key !== lookKey) return;
          lookSheet = value.painting; waiting = false; redraw();
        }).catch(() => { if (alive && key === lookKey) { lookSheet = studio.catalog?.painting; redraw(); } });
      }
      return lookSheet;
    }
    /* An artwork stamp's picture: the sheet's own artwork asset. */
    function artSource(instance) {
      const asset = (studio.appearance?.assets || []).find(item => item.id === instance.asset);
      if (!asset) return null;
      const id = `art:${asset.id}:${asset.data.length}`;
      let image = sprites.get(id);
      if (!image) {
        image = new view.Image();
        image.onload = () => { if (!waiting) return; waiting = false; redraw(); };
        image.src = asset.data;
        sprites.set(id, image);
      }
      return image.complete && image.naturalWidth ? {image, entry: {width: image.naturalWidth, height: image.naturalHeight, art: true}} : null;
    }
    /* Stamp art from the catalogue, decoded once and scaled on demand. */
    function spriteSource(instance) {
      if (instance.kind === 'art') return artSource(instance);
      const entry = stampSheet()?.sprites?.[spriteKey(instance)]?.[instance.variant];
      if (!entry) return null;
      const id = `${spriteKey(instance)}:${instance.variant}`;
      let image = sprites.get(id);
      if (!image) {
        image = new view.Image();
        image.onload = () => { if (!waiting) return; waiting = false; redraw(); };
        image.src = entry.src;
        sprites.set(id, image);
      }
      return image.complete && image.naturalWidth ? {image, entry} : null;
    }
    function sprite(instance, px) {
      const id = `${instance.kind === 'art' ? 'art:' + instance.asset : spriteKey(instance)}:${instance.variant}:${instance.mirror}:${px}`;
      if (scaled.has(id)) return scaled.get(id);
      const source = spriteSource(instance);
      if (!source) { waiting = true; return null; }
      const {image, entry} = source;
      // Artwork sits centred on its place; the Illustrated stamps on their own anchors.
      const {w, h, ax, ay} = spriteFrame(entry, px, instance.mirror);
      const c = doc.createElement('canvas'); c.width = w; c.height = h;
      const ctx = c.getContext('2d', {willReadFrequently: true});
      if (instance.mirror) { ctx.translate(w, 0); ctx.scale(-1, 1); }
      ctx.drawImage(image, 0, 0, w, h);
      const art = {data: ctx.getImageData(0, 0, w, h).data, width: w, height: h, ax, ay};
      if (scaled.size > 2000) scaled.clear();
      scaled.set(id, art);
      return art;
    }

    function rasterise(pixels, stroke, size) {
      if (stroke.tool === 'stamp') return paintStamps(pixels, size.width, size.height, scatter(stroke, ratio()), size.width, size.height, sprite);
      paintStroke(pixels, size.width, size.height, stroke, size.width, size.height, ratio());
      return true;
    }

    /* A drawing layer's paint, kept between redraws: new strokes are laid on
       what is already there; anything else (undo, a changed stroke) paints the
       layer again from nothing. */
    function layerEntry(layerId) {
      // A new look (or colours by height) repaints stamp strokes in its colours.
      if (painting().some(stroke => stroke.tool === 'stamp' && stroke.stamp !== 'art')) stampSheet();
      const size = sheet();
      let entry = cache.get(layerId);
      if (!entry || entry.width !== size.width || entry.height !== size.height || entry.ratio !== ratio()) {
        const element = doc.createElement('canvas');
        element.width = size.width; element.height = size.height;
        element.setAttribute('data-paint-canvas', layerId);
        element.style.cssText = 'display:block;width:100%;height:100%;pointer-events:none';
        entry = {...size, ratio: ratio(), keys: [], pixels: new Uint8ClampedArray(size.width * size.height * 4),
          canvas: element, context: element.getContext('2d')};
        cache.set(layerId, entry);
      }
      const strokes = painting().filter(stroke => stroke.layer === layerId);
      const next = strokes.map(keyOf);
      // A layer drawn while some stamp art was still loading is stale: it is
      // painted again from nothing once the art arrives.
      const prefix = !entry.stale && entry.keys.length <= next.length && entry.keys.every((key, i) => key === next[i]);
      if (!prefix) { entry.pixels.fill(0); entry.keys = []; }
      if (entry.keys.length !== next.length) {
        let complete = true;
        for (const stroke of strokes.slice(entry.keys.length)) complete = rasterise(entry.pixels, stroke, entry) && complete;
        entry.keys = next;
        entry.stale = !complete;
        entry.canvas.dataset.complete = String(complete);
        entry.shown = null;
      }
      const shown = live?.layer === layerId ? live : null;
      if (shown || entry.shown !== 'committed') {
        let pixels = entry.pixels;
        if (shown) {
          pixels = entry.pixels.slice();
          for (const piece of [...live.pieces, live.stroke]) rasterise(pixels, piece, entry);
        }
        entry.context.putImageData(new view.ImageData(pixels, entry.width, entry.height), 0, 0);
        // The cache keeps the revision token, never an old full-size canvas.
        entry.canvas.paintRevision = {};
        entry.shown = shown ? 'live' : 'committed';
      }
      return entry;
    }

    /* Called by the decoration editor for each drawing layer it draws, before
       the layer's objects, so the layer's opacity, blend and mask apply. */
    function drawLayer(svg, parent, layer) {
      const holder = layerHolder(svg, layer);
      if (holder) parent.append(holder);
    }
    /* The element that shows a layer's paint, kept with its canvas so a
       redraw of the decorations leaves an unchanged painting where it is. */
    function layerHolder(svg, layer) {
      if (!studio.appearance || !view?.ImageData) return null;
      const has = painting().some(stroke => stroke.layer === layer.id) || live?.layer === layer.id;
      if (!has) { cache.delete(layer.id); return null; }
      const entry = layerEntry(layer.id);
      if (!entry.holder) {
        entry.holder = svg('foreignObject', {x: 0, y: 0, width: 1000, height: canvasHeight(), 'data-paint-layer': layer.id,
          'pointer-events': 'none'});
        entry.holder.append(entry.canvas);
      }
      if (entry.holder.getAttribute('height') !== String(canvasHeight())) entry.holder.setAttribute('height', String(canvasHeight()));
      return entry.holder;
    }

    function forget(layerId) {
      cache.delete(layerId);
    }

    /* ----- strokes ----- */

    function pointOf(event) {
      const rect = canvas().getBoundingClientRect();
      const x = Math.min(100, Math.max(0, (event.clientX - rect.left) / rect.width * 100));
      const y = Math.min(100, Math.max(0, (event.clientY - rect.top) / rect.height * 100));
      return [round(x, 3), round(y, 3), pressureOf(event)];
    }
    function pressureOf(event) {
      if (event?.pointerType !== 'pen') return 1;
      const pressure = Number(event.pressure);
      if (!Number.isFinite(pressure) || pressure <= 0) return .5;
      return round(Math.max(.05, Math.min(1, pressure)), 2);
    }
    function brush(point, pieceIndex = 0) {
      const kind = tool(), layer = activeLayer();
      const common = {id: view.crypto?.randomUUID?.() || `paint-${Date.now()}-${Math.random().toString(36).slice(2)}`,
        layer, tool: kind, points: [point], opacity: value('render-paint-opacity', 0, 100, 80) / 100,
        pressure: node('render-paint-pressure')?.value || 'both'};
      if (kind === 'stamp') {
        const seed = Math.round(value('render-paint-seed', 0, 2147483647, 1));
        const stamp = node('render-paint-stamp')?.value || 'forest';
        return {...common, size: value('render-paint-stamp-size', .05, 25, 1.5), stamp,
          ...(stamp === 'art' ? {asset: node('render-paint-art')?.value || ''} : {}),
          seed: (seed + pieceIndex) % 2147483648, spacing: value('render-paint-spacing', .1, 4, .5),
          jitter: value('render-paint-jitter', 0, 4, .5), scale_jitter: value('render-paint-scale-jitter', 0, 100, 25) / 100,
          rotate_jitter: value('render-paint-rotate-jitter', 0, 180, 0), color_jitter: value('render-paint-color-jitter', 0, 100, 0) / 100,
          snow: Math.round(value('render-paint-snow', 0, 3, 0))};
      }
      const stroke = {...common, size: value('render-paint-size', .05, 25, 1.5),
        hardness: value('render-paint-hardness', 0, 100, 60) / 100, grain: value('render-paint-grain', 0, 100, 0) / 100};
      if (kind === 'brush') stroke.color = (node('render-paint-color')?.value || '#6b4f2a').toLowerCase();
      return stroke;
    }
    function usableLayer() {
      const layer = drawingLayers().find(item => item.id === activeLayer());
      if (!layer || !layer.visible || layer.locked || Number(layer.level || 0) !== shownFloor()) {
        message(uiText('Choose a visible, unlocked drawing layer on this floor before painting.'));
        return null;
      }
      return layer;
    }
    /* True when adding this point keeps the stroke inside what one stroke may
       hold; past that the drag carries on as a new stroke. */
    function fits(stroke) {
      if (stroke.points.length > LIMITS.stroke_points) return false;
      const ratioValue = ratio();
      if (stroke.tool === 'stamp') {
        const step = Math.max(stroke.size / 100 * stroke.spacing, MIN_STEP);
        return strokeLength(stroke.points, ratioValue) / step < LIMITS.stamps - 1;
      }
      const step = Math.max(stroke.size / 100 * DAB_SPACING, MIN_STEP);
      return strokeLength(stroke.points, ratioValue) / step < LIMITS.dabs - 1;
    }

    function pointerDown(event) {
      if (!studio.appearance) return;
      if (tool() === 'pick') { pick(event); return; }
      if (!usableLayer()) return;
      const used = painting().reduce((n, stroke) => n + stroke.points.length, 0);
      if (painting().length >= LIMITS.strokes || used >= LIMITS.points) {
        message(uiText('This sheet already holds as much painting as it can ({strokes} strokes, {points} points). Clear a layer\'s painting or merge work into artwork first.', {strokes: LIMITS.strokes, points: LIMITS.points}));
        return;
      }
      live = {id: event.pointerId, layer: activeLayer(), pieces: [], stroke: brush(pointOf(event))};
      try { canvas().setPointerCapture?.(event.pointerId); } catch (_) { /* synthetic events have no capture */ }
      schedule();
    }
    function pointerMove(event) {
      showCursor(event);
      if (!live || event.pointerId !== live.id) return;
      const events = event.getCoalescedEvents?.().length ? event.getCoalescedEvents() : [event];
      for (const item of events) {
        const point = pointOf(item), last = live.stroke.points.at(-1);
        const dx = (point[0] - last[0]) / 100, dy = (point[1] - last[1]) / 100 * ratio();
        const gap = Math.max(live.stroke.size / 100 * .04, 2e-4);
        if (Math.sqrt(dx * dx + dy * dy) < gap) { if (point[2] !== last[2] && live.stroke.points.length === 1) last[2] = point[2]; continue; }
        const next = {...live.stroke, points: [...live.stroke.points, point]};
        if (fits(next)) live.stroke = next;
        else {
          live.pieces.push(live.stroke);
          live.stroke = {...brush(last, live.pieces.length), points: [last, point]};
        }
      }
      schedule();
    }
    function pointerUp(event, cancel = false) {
      if (!live || event.pointerId !== live.id) return;
      const done = live;
      live = null;
      if (cancel) { redraw(); return; }
      const strokes = [...done.pieces, done.stroke];
      const before = painting();
      const label = done.stroke.tool === 'erase' ? 'erase paint' : done.stroke.tool === 'stamp' ? `scatter ${node('render-paint-stamp')?.selectedOptions?.[0]?.textContent?.toLowerCase() || 'stamps'}` : 'paint stroke';
      let next;
      try {
        next = validate([...before, ...strokes], drawingLayers().map(layer => layer.id), (studio.appearance.assets || []).map(asset => asset.id));
      } catch (error) { message(error.message); redraw(); return; }
      const ok = change(() => { studio.appearance.painting = next; }, label);
      if (!ok) { studio.appearance.painting = before; return; }
      if (done.stroke.tool === 'stamp' && node('render-paint-seed')) {
        node('render-paint-seed').value = String((done.stroke.seed + 1) % 2147483648);
      }
      const count = strokes.length;
      const verb = done.stroke.tool === 'erase' ? 'Erased' : done.stroke.tool === 'stamp' ? 'Scattered stamps' : 'Painted';
      status(uiText(count > 1 ? `${verb} on {layer} as {count} strokes (one stroke holds up to {points} points, {dabs} brush dabs or {stamps} stamps).` : `${verb} on {layer}.`,
        {layer: drawingLayers().find(l => l.id === done.layer)?.name || uiText('the layer'), count, points: LIMITS.stroke_points, dabs: LIMITS.dabs, stamps: LIMITS.stamps}) + ' ' + summary());
    }
    function schedule() {
      if (frame !== null || !alive) return;
      if (!view?.requestAnimationFrame) { redraw(); return; }
      frame = view.requestAnimationFrame(() => { frame = null; if (alive) redraw(); });
    }

    function summary() {
      const strokes = painting(), points = strokes.reduce((n, stroke) => n + stroke.points.length, 0);
      const count = localeNumber(strokes.length), one = strokes.length === 1;
      // The sheet's limits are said only when they come near; until then
      // "2 / 2000 strokes, 6 / 60000 points" read as a quota to watch.
      const near = strokes.length >= LIMITS.strokes * 0.8 || points >= LIMITS.points * 0.8;
      return near
        ? uiText(one ? '1 stroke on this sheet, near its limit of {strokes} strokes and {points} points.' : '{count} strokes on this sheet, near its limit of {strokes} strokes and {points} points.',
          {count, strokes: localeNumber(LIMITS.strokes), points: localeNumber(LIMITS.points)})
        : one ? uiText('1 stroke on this sheet.') : uiText('{count} strokes on this sheet.', {count});
    }

    /* ----- cursor and colour picker ----- */

    function showCursor(event) {
      const stage = canvas();
      if (!stage || !isPaintMode()) { cursor?.remove(); cursor = null; return; }
      const rect = stage.getBoundingClientRect();
      const x = (event.clientX - rect.left) / rect.width * 1000, y = (event.clientY - rect.top) / rect.height * canvasHeight();
      if (!cursor || !cursor.isConnected) {
        cursor = doc.createElementNS('http://www.w3.org/2000/svg', 'circle');
        cursor.setAttribute('data-paint-cursor', '');
        cursor.setAttribute('fill', 'none'); cursor.setAttribute('stroke', '#1b2028'); cursor.setAttribute('stroke-dasharray', '3 2');
        cursor.setAttribute('pointer-events', 'none'); cursor.setAttribute('vector-effect', 'non-scaling-stroke');
        stage.append(cursor);
      }
      const radius = tool() === 'stamp' ? Math.max(.5, value('render-paint-stamp-size', .05, 25, 1.5) * (1 + value('render-paint-jitter', 0, 4, .5))) * 5
        : tool() === 'pick' ? 3 : value('render-paint-size', .05, 25, 1.5) * 5;
      cursor.setAttribute('cx', x); cursor.setAttribute('cy', y); cursor.setAttribute('r', Math.max(1.5, radius));
    }
    const isPaintMode = () => node('render-object-mode')?.value === 'paint';

    async function pick(event) {
      const stage = canvas(), rect = stage.getBoundingClientRect();
      const fx = (event.clientX - rect.left) / rect.width, fy = (event.clientY - rect.top) / rect.height;
      const size = sheet(), probe = doc.createElement('canvas');
      probe.width = size.width; probe.height = size.height;
      const ctx = probe.getContext('2d', {willReadFrequently: true});
      ctx.fillStyle = studio.layers?.includes('scene') ? (studio.appearance.scene?.background || '#ddd3bd') : '#e8e3d6';
      ctx.fillRect(0, 0, size.width, size.height);
      const backdrop = [...stage.children].find(el => el.tagName.toLowerCase() === 'image' && !el.hasAttribute('data-reference-map'));
      const href = backdrop?.getAttribute('href');
      if (href) {
        const image = new view.Image();
        image.src = href;
        try { await image.decode(); ctx.drawImage(image, 0, 0, size.width, size.height); } catch (_) { /* the paper colour stands */ }
      }
      for (const layer of drawingLayers()) {
        const entry = cache.get(layer.id);
        if (!entry || !layer.visible || Number(layer.level || 0) !== shownFloor()) continue;
        ctx.globalAlpha = Number(layer.opacity ?? 1);
        ctx.drawImage(entry.canvas, 0, 0);
      }
      ctx.globalAlpha = 1;
      const [r, g, b] = ctx.getImageData(Math.min(size.width - 1, Math.floor(fx * size.width)), Math.min(size.height - 1, Math.floor(fy * size.height)), 1, 1).data;
      const color = '#' + [r, g, b].map(v => v.toString(16).padStart(2, '0')).join('');
      if (node('render-paint-color')) node('render-paint-color').value = color;
      if (node('render-paint-tool')) node('render-paint-tool').value = 'brush';
      sync();
      status(uiText('Picked {color} from the map. The brush paints with it now.', {color}));
    }

    /* ----- panel ----- */

    function sync() {
      if (!studio.appearance) return;
      const kind = tool();
      if (node('render-paint-brush-options')) node('render-paint-brush-options').hidden = kind === 'stamp' || kind === 'pick';
      if (node('render-paint-color-row')) node('render-paint-color-row').hidden = kind !== 'brush' && kind !== 'pick';
      if (node('render-paint-stamp-options')) node('render-paint-stamp-options').hidden = kind !== 'stamp';
      syncArt();
      const layer = drawingLayers().find(item => item.id === activeLayer());
      const here = painting().filter(stroke => stroke.layer === layer?.id).length;
      if (node('btn-paint-clear')) node('btn-paint-clear').disabled = !here || !layer || layer.locked;
      if (!live && node('render-paint-status')) {
        status((here === 1 ? uiText('1 painted stroke on {layer}.', {layer: layer?.name || uiText('this layer')}) : uiText('{count} painted strokes on {layer}.', {count: here, layer: layer?.name || uiText('this layer')})) + ' ' + summary());
      }
    }
    /* The sheet's artwork, offered as a stamp; artwork brought in from the
       shared library appears here too. */
    function syncArt() {
      const select = node('render-paint-art'), row = node('render-paint-art-row');
      if (!select) return;
      const assets = studio.appearance?.assets || [], chosen = select.value;
      const art = node('render-paint-stamp')?.value === 'art';
      if (row) row.hidden = !art;
      if (node('render-paint-snow')) node('render-paint-snow').disabled = art;
      const signature = assets.map(asset => `${asset.id}\u0000${asset.name}`).join('\u0001');
      if (select.dataset.signature !== signature) {
        select.dataset.signature = signature;
        select.replaceChildren(...assets.map(asset => {
          const option = doc.createElement('option'); option.value = asset.id;
          option.textContent = asset.pack ? `${asset.pack} / ${asset.name}` : asset.name; return option;
        }));
        if (assets.some(asset => asset.id === chosen)) select.value = chosen;
      }
      if (art && !assets.length) status(uiText('Add artwork to this map (Custom art library, or Saved artwork across maps) to scatter it.'));
    }
    /* Scatter one of this map's artwork assets (the shared artwork library's
       Scatter with the paint brush comes here). */
    function scatterArtwork(assetId) {
      if (node('render-paint-tool')) node('render-paint-tool').value = 'stamp';
      if (node('render-paint-stamp')) { node('render-paint-stamp').value = 'art'; stampDefaults(); }
      syncArt();
      if (node('render-paint-art')) node('render-paint-art').value = assetId;
      const panel = doc.querySelector('details.render-painting');
      if (panel) panel.open = true;
      if (node('render-object-mode') && !isPaintMode()) { node('render-object-mode').value = 'paint'; node('render-object-mode').dispatchEvent(new view.Event('change')); }
      sync();
    }
    function stampDefaults() {
      const kind = node('render-paint-stamp')?.value, defaults = studio.catalog?.painting?.defaults?.[kind];
      if (!defaults) return;
      node('render-paint-stamp-size').value = String(defaults.size);
      node('render-paint-spacing').value = String(defaults.spacing);
      node('render-paint-jitter').value = String(defaults.jitter);
      node('render-paint-scale-jitter').value = String(Math.round(defaults.scale_jitter * 100));
      if (node('render-paint-rotate-jitter')) node('render-paint-rotate-jitter').value = String(defaults.rotate_jitter ?? 0);
      if (node('render-paint-color-jitter')) node('render-paint-color-jitter').value = String(Math.round((defaults.color_jitter ?? 0) * 100));
    }
    function clearLayer() {
      const layer = drawingLayers().find(item => item.id === activeLayer());
      const count = painting().filter(stroke => stroke.layer === layer?.id).length;
      if (!layer || layer.locked || !count) return;
      const run = () => {
        const before = painting();
        const ok = change(() => { studio.appearance.painting = before.filter(stroke => stroke.layer !== layer.id); }, 'clear layer painting');
        if (!ok) studio.appearance.painting = before;
        else status(count === 1 ? uiText('Cleared 1 painted stroke from {layer}. Undo brings them back.', {layer: layer.name}) : uiText('Cleared {count} painted strokes from {layer}. Undo brings them back.', {count, layer: layer.name}));
      };
      Helpers.confirmThen(requestConfirmation, {eyebrow: 'Render Studio', title: count === 1 ? uiText('Clear 1 painted stroke on “{layer}”?', {layer: layer.name}) : uiText('Clear {count} painted strokes on “{layer}”?', {count, layer: layer.name}),
        description: 'Brush strokes, erasing and scattered stamps on this layer are removed. Undo restores them.', confirmLabel: 'Clear painting'}, run);
    }

    /* Decorate the seas: 3-8 ornaments on open water, clear of coasts, sea
       lanes, names and the ornaments already kept. Each roll replaces the
       last one's; Keep these makes them ordinary strokes a roll leaves be. */
    async function decorateSeas() {
      const layer = drawingLayers().find(item => item.id === activeLayer());
      const worldId = ownerId();
      if (!layer || layer.locked) { status(uiText('Choose a visible, unlocked drawing layer first.')); return; }
      if (!worldId || !request || !renderOptions) { status(uiText('Decorating the seas needs a world map under the sheet.')); return; }
      const button = node('btn-paint-decorate-seas');
      // Busy, not disabled: a disabled button would drop the keyboard's focus.
      if (button?.getAttribute('aria-busy') === 'true') return;
      button?.setAttribute('aria-busy', 'true');
      status(uiText('Finding open water…'));
      try {
        const kept = painting().filter(stroke => stroke.tool === 'stamp' && SEA_STAMPS.includes(stroke.stamp)
          && !stroke.id.startsWith(ROLLED)).map(stroke => stroke.points[0].slice(0, 2));
        const options = renderOptions();
        options.appearance = {...options.appearance, painting: []};
        const seed = Math.floor(Math.random() * 2147483647);
        const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/render-studio/decorate-seas`, {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({...options, seed, layer: layer.id, keep: kept})});
        const value = await response.json();
        if (!response.ok) throw Error(value.error || uiText('The seas could not be decorated.'));
        if (!alive || ownerId() !== worldId) return;
        const before = painting();
        const next = [...before.filter(stroke => !stroke.id.startsWith(ROLLED)), ...value.strokes];
        if (!value.strokes.length) { status(uiText('No open water on this sheet is wide enough for an ornament.')); return; }
        if (!change(() => { studio.appearance.painting = next; }, 'decorate the seas')) { studio.appearance.painting = before; return; }
        status(uiText('Laid {count} sea ornaments. Decorate again for another arrangement, or keep these.', {count: value.strokes.length}));
      } catch (error) {
        status(error.message);
      } finally {
        button?.removeAttribute('aria-busy');
        sync();
      }
    }
    function keepSeas() {
      const before = painting();
      const rolled = before.filter(stroke => stroke.id.startsWith(ROLLED));
      if (!rolled.length) { status(uiText('Decorate the seas first; there is nothing new to keep.')); return; }
      const next = before.map(stroke => stroke.id.startsWith(ROLLED) ? {...stroke, id: KEPT + stroke.id.slice(ROLLED.length)} : stroke);
      if (change(() => { studio.appearance.painting = next; }, 'keep sea ornaments')) {
        status(uiText('Kept {count} sea ornaments. Decorate the seas again to add more around them.', {count: rolled.length}));
      } else studio.appearance.painting = before;
    }

    function init() {
      listen(node('btn-paint-decorate-seas'), 'click', decorateSeas);
      listen(node('btn-paint-keep-seas'), 'click', keepSeas);
      listen(canvas(), 'pointermove', pointerMove);
      listen(canvas(), 'pointerup', event => pointerUp(event));
      listen(canvas(), 'pointercancel', event => pointerUp(event, true));
      listen(canvas(), 'pointerleave', () => { cursor?.remove(); cursor = null; });
      listen(canvas(), 'keydown', event => { if (event.key === 'Escape' && live) { event.preventDefault(); pointerUp({pointerId: live.id}, true); status(uiText('Stroke cancelled. Nothing was painted.')); } });
      listen(node('render-paint-tool'), 'change', () => { sync(); if (node('render-object-mode') && !isPaintMode()) { node('render-object-mode').value = 'paint'; node('render-object-mode').dispatchEvent(new view.Event('change')); } });
      listen(node('render-paint-stamp'), 'change', () => { stampDefaults(); sync(); });
      listen(node('render-object-mode'), 'change', () => {
        if (!isPaintMode()) { cursor?.remove(); cursor = null; return; }
        const panel = doc.querySelector('details.render-painting');
        if (panel) panel.open = true;
        sync();
      });
      listen(node('btn-paint-clear'), 'click', clearLayer);
      listen(node('btn-paint-seed'), 'click', () => { node('render-paint-seed').value = String(Math.floor(Math.random() * 2147483647)); });
      stampDefaults();
      sync();
    }
    function dispose() {
      alive = false;
      if (frame !== null) view?.cancelAnimationFrame?.(frame);
      for (const [target, type, fn, options] of listeners) target.removeEventListener(type, fn, options);
      listeners.length = 0;
      cache.clear();
    }
    return {init, dispose, drawLayer, layerHolder, pointerDown, forget, sync, scatterArtwork, isPainting: () => Boolean(live)};
  }

  return {TOOLS, STAMPS, TREE_STAMPS, RELIEF_STAMPS, LIMITS, validate, mix, rand, walk, dabs, scatter, grain,
    paintStroke, paintStamps, sheetRatio, ratioOf, spriteKey, spriteFrame, variationKey, varySprite, editor};
}));
