/* CartoVox Render Studio live preview.

   The server draws the preview's layers once (POST render-studio/preview-
   layers, world/render_studio.preview_layers), stopped short of each layer's
   colour, opacity and blend and of the sheet's filter. This module lays those
   on and flattens the sheet in the browser, by the same arithmetic as the
   server (cartography.finish_layer, render_studio.flatten and
   cartography.filter_image), so a colour, opacity, blend or visibility tweak
   is painted at once. Any other edit asks the server for new layers, once the
   author pauses. Exports are untouched: they are still drawn on the server. */
(function attachAtlasRenderLivePreview(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRenderLivePreview = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function renderLivePreviewModule() {
    'use strict';

    // np.rint: halves go to the even neighbour.
    function rint(value) {
      const rounded = Math.round(value);
      return rounded - value === .5 && rounded % 2 !== 0 ? rounded - 1 : rounded;
    }
    function rgbOf(colour) {
      const hex = String(colour || '').replace('#', '');
      return [0, 2, 4].map(at => parseInt(hex.slice(at, at + 2), 16));
    }
    const lum = (r, g, b) => r * .3 + g * .59 + b * .11;

    /* cartography.finish_layer's colour and opacity: "tint" is the W3C
       Color blend of the colour over each pixel (cartography.recolour),
       "flat" fills, and the alpha is scaled and rounded as numpy does. */
    function finishLayer(raw, kind, colour, opacity) {
      const tint = Boolean(colour) && kind === 'tint';
      const flat = Boolean(colour) && kind === 'flat';
      const scale = Number.isFinite(opacity) ? opacity : 1;
      if (!tint && !flat && scale === 1) return raw;
      const out = new Uint8Array(raw.length);
      const [cr, cg, cb] = rgbOf(colour);
      const sr = cr / 255, sg = cg / 255, sb = cb / 255;
      const sourceLum = lum(sr, sg, sb);
      for (let i = 0; i < raw.length; i += 4) {
        if (flat) {
          out[i] = cr; out[i + 1] = cg; out[i + 2] = cb;
        } else if (tint) {
          const shift = lum(raw[i] / 255, raw[i + 1] / 255, raw[i + 2] / 255) - sourceLum;
          let r = sr + shift, g = sg + shift, b = sb + shift;
          const l = lum(r, g, b);
          const low = Math.min(r, g, b), high = Math.max(r, g, b);
          if (low < 0) {
            const k = l / Math.max(l - low, 1e-9);
            r = l + (r - l) * k; g = l + (g - l) * k; b = l + (b - l) * k;
          }
          if (high > 1) {
            const k = (1 - l) / Math.max(high - l, 1e-9);
            r = l + (r - l) * k; g = l + (g - l) * k; b = l + (b - l) * k;
          }
          out[i] = Math.min(255, Math.max(0, rint(r * 255)));
          out[i + 1] = Math.min(255, Math.max(0, rint(g * 255)));
          out[i + 2] = Math.min(255, Math.max(0, rint(b * 255)));
        } else {
          out[i] = raw[i]; out[i + 1] = raw[i + 1]; out[i + 2] = raw[i + 2];
        }
        out[i + 3] = scale === 1 ? raw[i + 3] : rint(raw[i + 3] * scale);
      }
      return out;
    }

    // render_studio.blend_colours, one channel in 0..1.
    const BLENDS = {
      multiply: (b, s) => b * s,
      screen: (b, s) => b + s - b * s,
      overlay: (b, s) => (b <= .5 ? 2 * b * s : 1 - 2 * (1 - b) * (1 - s)),
      'soft-light': (b, s) => {
        const lifted = b <= .25 ? ((16 * b - 12) * b + 4) * b : Math.sqrt(b);
        return s <= .5 ? b - (1 - 2 * s) * b * (1 - b) : b + (2 * s - 1) * (lifted - b);
      },
      darken: (b, s) => Math.min(b, s),
      lighten: (b, s) => Math.max(b, s),
      'color-burn': (b, s) => (b >= 1 ? 1 : 1 - Math.min(1, s > 0 ? (1 - b) / s : Infinity)),
    };

    /* One layer onto the running sheet, as render_studio.flatten does it:
       the blended colour stands in for the layer's own where there is
       backdrop under it, then source-over. */
    function blendInto(sheet, pixels, mode) {
      const blend = BLENDS[mode] || null;
      for (let i = 0; i < pixels.length; i += 4) {
        const sa = pixels[i + 3];
        if (sa === 0) continue;
        const a = sa / 255;
        const ba = sheet[i + 3] / 255;
        if (!blend && sa === 255) {
          sheet[i] = pixels[i]; sheet[i + 1] = pixels[i + 1]; sheet[i + 2] = pixels[i + 2];
          sheet[i + 3] = 255;
          continue;
        }
        const outAlpha = a + ba * (1 - a);
        const keep = ba * (1 - a);
        for (let c = 0; c < 3; c += 1) {
          const source = pixels[i + c];
          const tinted = blend
            ? source * (1 - ba) + blend(sheet[i + c] / 255, source / 255) * 255 * ba
            : source;
          sheet[i + c] = outAlpha > 0 ? (sheet[i + c] * keep + tinted * a) / outAlpha : 0;
        }
        sheet[i + 3] = outAlpha * 255;
      }
    }

    // render_studio.flatten's last step and cartography.filter_image.
    function finishSheet(sheet, filter, out) {
      for (let i = 0; i < sheet.length; i += 4) {
        let r = Math.min(255, Math.max(0, sheet[i]));
        let g = Math.min(255, Math.max(0, sheet[i + 1]));
        let b = Math.min(255, Math.max(0, sheet[i + 2]));
        r = Math.trunc(r); g = Math.trunc(g); b = Math.trunc(b);
        if (filter === 'grayscale' || filter === 'sepia') {
          const gray = r * .2126 + g * .7152 + b * .0722;
          const tone = filter === 'sepia' ? [1.08, .94, .74] : [1, 1, 1];
          r = Math.trunc(Math.min(255, Math.fround(gray * tone[0])));
          g = Math.trunc(Math.min(255, Math.fround(gray * tone[1])));
          b = Math.trunc(Math.min(255, Math.fround(gray * tone[2])));
        }
        out[i] = r; out[i + 1] = g; out[i + 2] = b;
        out[i + 3] = Math.trunc(Math.min(255, Math.max(0, sheet[i + 3])));
      }
      return out;
    }

    /* A PNG of stored (uncompressed) deflate blocks: no encoder to wait on,
       and the picture keeps every value, alpha included. */
    const CRC_TABLE = (() => {
      const table = new Uint32Array(256);
      for (let n = 0; n < 256; n += 1) {
        let c = n;
        for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
        table[n] = c >>> 0;
      }
      return table;
    })();
    function crc32(bytes, start, end, seed = 0xffffffff) {
      let c = seed;
      for (let i = start; i < end; i += 1) c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
      return c;
    }
    function encodePng(width, height, rgba) {
      const row = width * 4 + 1;
      // The filtered image: each row behind a "no filter" byte.
      const raw = new Uint8Array(row * height);
      for (let y = 0; y < height; y += 1) {
        raw.set(rgba.subarray(y * width * 4, (y + 1) * width * 4), y * row + 1);
      }
      let a = 1, b = 0;
      for (let i = 0; i < raw.length; i += 1) {
        a += raw[i]; if (a >= 65521) a -= 65521;
        b += a; if (b >= 65521) b -= 65521;
      }
      const BLOCK = 65535;
      const blocks = Math.max(1, Math.ceil(raw.length / BLOCK));
      const idat = 2 + raw.length + blocks * 5 + 4;
      const png = new Uint8Array(8 + 25 + 12 + idat + 12);
      const view = new DataView(png.buffer);
      png.set([137, 80, 78, 71, 13, 10, 26, 10], 0);
      let at = 8;
      const chunk = (type, length, fill) => {
        view.setUint32(at, length);
        for (let k = 0; k < 4; k += 1) png[at + 4 + k] = type.charCodeAt(k);
        fill(at + 8);
        view.setUint32(at + 8 + length, (crc32(png, at + 4, at + 8 + length) ^ 0xffffffff) >>> 0);
        at += 12 + length;
      };
      chunk('IHDR', 13, start => {
        view.setUint32(start, width); view.setUint32(start + 4, height);
        png.set([8, 6, 0, 0, 0], start + 8);
      });
      chunk('IDAT', idat, start => {
        png[start] = 0x78; png[start + 1] = 0x01;
        let out = start + 2;
        for (let block = 0; block < blocks; block += 1) {
          const from = block * BLOCK;
          const size = Math.min(BLOCK, raw.length - from);
          png[out] = block === blocks - 1 ? 1 : 0;
          view.setUint16(out + 1, size, true);
          view.setUint16(out + 3, ~size & 0xffff, true);
          png.set(raw.subarray(from, from + size), out + 5);
          out += 5 + size;
        }
        view.setUint32(out, ((b << 16) | a) >>> 0);
      });
      chunk('IEND', 0, () => {});
      return png;
    }

    async function inflate(bytes) {
      const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('deflate'));
      return new Uint8Array(await new Response(stream).arrayBuffer());
    }
    /* The server's reply: four bytes giving the header's length, the JSON
       header, then each layer's RGBA pixels. */
    async function decodePackage(buffer) {
      const view = new DataView(buffer);
      const size = view.getUint32(0, true);
      const header = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, size)));
      const base = 4 + size;
      const layers = new Map();
      await Promise.all(header.layers.map(async entry => {
        const bytes = new Uint8Array(buffer, base + entry.offset, entry.length);
        layers.set(entry.id, header.encoding === 'deflate' ? await inflate(bytes) : bytes);
      }));
      return {header, layers};
    }

    function stable(value) {
      if (Array.isArray(value)) return `[${value.map(stable).join(',')}]`;
      if (value && typeof value === 'object') {
        return `{${Object.keys(value).sort().map(key => `${JSON.stringify(key)}:${stable(value[key])}`).join(',')}}`;
      }
      return JSON.stringify(value ?? null);
    }

    /* What the drawn layers depend on: the composition less what the
       browser lays on itself. `strict` keeps what other layers read: a
       legend's swatches read every layer's colour, and some layers' presence
       moves others (`shared`). The loose key drops all of that, so a tweak
       can be painted from the layers in hand while the server redraws. */
    function geometryKey(settings, info, strict) {
      const copy = JSON.parse(JSON.stringify(settings || {}));
      delete copy.resolution;
      const styles = copy.appearance?.layer_styles || {};
      for (const [id, spec] of Object.entries(styles)) {
        drawnStyle(spec, id, info, strict);
        if (!Object.keys(spec).length) delete styles[id];
      }
      if (copy.appearance) delete copy.appearance.filter;
      if (Array.isArray(copy.layers)) {
        copy.layers = strict ? copy.layers.filter(id => info.shared.has(id)).sort() : '*';
      }
      return stable(copy);
    }

    // A layer's style less what the browser lays on (in place).
    function drawnStyle(spec, id, info, strict) {
      delete spec.opacity;
      delete spec.blend;
      if (info.colour.get(id) && !(strict && info.colourRead)) delete spec.color;
      return spec;
    }

    /* The layers to draw again when an edit changed only layers' styles
       (a line's width, a symbol's size): each whose own style moved and
       each drawn from one of those (`style_reads`: the legend, the
       furniture, the names). null when anything else changed too. */
    function restyled(before, after, info) {
      const unstyled = value => {
        const copy = JSON.parse(JSON.stringify(value || {}));
        if (copy.appearance) delete copy.appearance.layer_styles;
        return geometryKey(copy, info, true);
      };
      if (unstyled(before) !== unstyled(after)) return null;
      const was = before?.appearance?.layer_styles || {};
      const now = after?.appearance?.layer_styles || {};
      const drawn = (styles, id) => stable(drawnStyle(JSON.parse(JSON.stringify(styles[id] || {})), id, info, true));
      const changed = new Set([...Object.keys(was), ...Object.keys(now)]
        .filter(id => drawn(was, id) !== drawn(now, id)));
      if (!changed.size) return null;
      const chosen = Array.isArray(after?.layers) ? after.layers : info.layerIds;
      return chosen.filter(id => changed.has(id)
        || (info.styleReads.get(id) || []).some(read => read === '*' || changed.has(read)));
    }

    function orderedLayers(chosen, order, catalog) {
      const picked = catalog.filter(id => chosen.includes(id));
      if (!Array.isArray(order)) return picked;
      return [...order.filter(id => picked.includes(id)), ...picked.filter(id => !order.includes(id))];
    }

    function create(context = {}) {
      const startTimer = context.setTimeout || setTimeout;
      const stopTimer = context.clearTimeout || clearTimeout;
      const now = context.now || (() => (globalThis.performance?.now?.() ?? Date.now()));
      const settings = context.settings;
      const worldId = context.worldId || (() => '');
      const wait = context.debounce ?? 350;
      let held = null;   // {world, looseKey, strictKey, header, info, raw}
      let prepared = new Map();
      let below = null;  // the sheet under one layer, kept while it is tweaked
      let timer = null;
      let version = 0;   // the newest explicit preview or reset
      let refreshing = 0; // the newest redraw after an edit
      let lastPaint = null;
      let sheet = null;
      let fetches = 0;

      function infoOf(header, previous) {
        const colour = new Map(previous?.colour || []);
        const blend = new Map(previous?.blend || []);
        for (const entry of header.layers) {
          colour.set(entry.id, entry.colour || null);
          blend.set(entry.id, entry.blend || 'normal');
        }
        return {colour, blend, shared: new Set(header.shared || []),
          colourRead: Boolean(header.colour_read), catalog: header.catalog_order,
          styleReads: new Map(Object.entries(header.style_reads || {})),
          width: header.width, height: header.height, layerIds: header.layer_ids};
      }

      function stackFor(value) {
        const chosen = Array.isArray(value.layers) ? value.layers : held.info.layerIds;
        const order = orderedLayers(chosen, value.layer_order, held.info.catalog);
        if (order.some(id => !held.raw.has(id))) return null;
        const styles = value.appearance?.layer_styles || {};
        return order.map(id => {
          const spec = styles[id] || {};
          const kind = held.info.colour.get(id);
          const colour = kind ? spec.color || null : null;
          const opacity = spec.opacity ?? 1;
          return {id, kind, colour, opacity: Number(opacity),
            blend: spec.blend || held.info.blend.get(id) || 'normal',
            key: `${id}|${colour}|${opacity}`};
        });
      }

      function compose(stack, filter) {
        const {width, height} = held.info;
        const size = width * height * 4;
        if (!sheet || sheet.length !== size) sheet = new Float32Array(size);
        const layerKeys = stack.map(item => `${item.key}|${item.blend}`);
        // Start from the kept sheet when everything under it is unchanged.
        let first = 0;
        if (below && below.keys.length <= layerKeys.length
            && below.keys.every((key, index) => key === layerKeys[index])) {
          sheet.set(below.sheet);
          first = below.keys.length;
        } else {
          sheet.fill(0);
        }
        // Keep the sheet under the first layer that changed since the last paint.
        const previous = lastPaint?.keys || [];
        let changed = layerKeys.findIndex((key, index) => key !== previous[index]);
        if (changed < 0) changed = layerKeys.length;
        for (let index = first; index < stack.length; index += 1) {
          if (index === changed && index > first && index > 0) {
            below = {keys: layerKeys.slice(0, index), sheet: new Float32Array(sheet)};
          }
          const item = stack[index];
          let entry = prepared.get(item.id);
          if (!entry || entry.key !== item.key) {
            entry = {key: item.key, pixels: finishLayer(held.raw.get(item.id), item.kind, item.colour, item.opacity)};
            prepared.set(item.id, entry);
          }
          if (index === 0) {
            for (let i = 0; i < size; i += 1) sheet[i] = entry.pixels[i];
          } else {
            blendInto(sheet, entry.pixels, item.blend);
          }
        }
        const out = finishSheet(sheet, filter || 'none', new Uint8Array(size));
        return {keys: layerKeys, pixels: out};
      }

      /* Paint the composition from the layers in hand, if they serve. */
      function paint(value) {
        const started = now();
        const stack = held && stackFor(value);
        if (!stack || !stack.length) return false;
        const {pixels, keys} = compose(stack, value.appearance?.filter);
        const {width, height} = held.info;
        lastPaint = {keys, ms: now() - started, at: now()};
        // The sheet's pixels to paint at once, and as a PNG for the picture.
        context.show?.({pixels, width, height, ms: lastPaint.ms, png: () => encodePng(width, height, pixels)});
        context.state?.('painted');
        return true;
      }

      async function fetchLayers(value, only) {
        fetches += 1;
        context.state?.('drawing');
        const deflate = typeof DecompressionStream === 'function';
        const buffer = await context.fetchLayers({...value, ...(only ? {only} : {}),
          ...(deflate ? {encoding: 'deflate'} : {})});
        return decodePackage(buffer);
      }

      function install(world, value, pkg, merge) {
        const info = infoOf(pkg.header, merge ? held.info : null);
        const redrawn = merge && [...pkg.layers.keys()].some(id => held.raw.has(id));
        const raw = merge ? new Map([...held.raw, ...pkg.layers]) : pkg.layers;
        // A layer drawn again is not the one the kept sheets were made with.
        if (!merge || redrawn) { below = null; lastPaint = null; }
        if (!merge) prepared = new Map();
        else for (const id of pkg.layers.keys()) prepared.delete(id);
        held = {world, raw, info, header: pkg.header, value: JSON.parse(JSON.stringify(value || {})),
          looseKey: geometryKey(value, info, false), strictKey: geometryKey(value, info, true)};
      }

      /* An explicit preview: new layers for the composition as it stands. */
      async function open() {
        if (timer) { stopTimer(timer); timer = null; }
        const mine = ++version;
        refreshing += 1;
        const world = worldId();
        const value = settings();
        const pkg = await fetchLayers(value);
        if (mine !== version || world !== worldId()) return false;
        install(world, value, pkg, false);
        // An edit made while the layers were drawn is painted, or redrawn for.
        return update() !== 'pending';
      }

      async function refresh(only) {
        const mine = ++refreshing;
        const opened = version;
        const world = worldId();
        const value = settings();
        const current = () => mine === refreshing && opened === version && world === worldId();
        try {
          const draw = async () => {
            const partial = await fetchLayers(value, only);
            if (only && current() && (partial.header.width !== held.info.width
                || partial.header.height !== held.info.height)) {
              // Adding layers can lower the server's per-preview memory cap.
              // The layers we already hold were drawn on a different grid.
              only = null;
              return fetchLayers(value);
            }
            return partial;
          };
          const pkg = await (context.busy ? context.busy(draw) : draw());
          if (!current()) return;
          install(world, value, pkg, Boolean(only));
          update();
        } catch (error) {
          if (current()) context.failed?.(error);
        }
      }

      /* After an edit: paint now what the layers in hand can show, and ask
         the server, once the author pauses, for anything they cannot. A
         preview nobody can see is not redrawn: `redraw: false` lets the
         preview go instead, as it did before it was live. */
      function update({redraw = true, sizeOnly = false} = {}) {
        if (!held) return 'inactive';
        const value = settings();
        if (held.world !== worldId()) { reset(); return 'inactive'; }
        if (sizeOnly && value.width === held.value.width && !timer) return 'instant';
        const loose = geometryKey(value, held.info, false) === held.looseKey;
        const strict = loose && geometryKey(value, held.info, true) === held.strictKey;
        if (!strict && !redraw) { reset(); return 'inactive'; }
        const painted = loose && paint(value);
        let only = null;
        const chosen = Array.isArray(value.layers) ? value.layers : held.info.layerIds;
        if (strict && !painted) {
          only = chosen.filter(id => !held.raw.has(id));
          if (!only.length) return 'instant';
          if (!redraw) { reset(); return 'inactive'; }
        }
        if (!strict) {
          // Only some layers' styles changed: those layers are drawn again
          // and the rest kept, with any chosen layer not drawn yet.
          const some = restyled(held.value, value, held.info);
          if (some) {
            const wanted = new Set([...some, ...chosen.filter(id => !held.raw.has(id))]);
            if (wanted.size < chosen.length) only = chosen.filter(id => wanted.has(id));
          }
        }
        if (strict && painted) {
          if (timer) { stopTimer(timer); timer = null; }
          // Layers still being drawn for an edit since undone are not needed.
          refreshing += 1;
          return 'instant';
        }
        if (timer) stopTimer(timer);
        timer = startTimer(() => { timer = null; refresh(only); }, wait);
        context.state?.('waiting');
        return painted ? 'instant-pending' : 'pending';
      }

      function reset() {
        if (timer) { stopTimer(timer); timer = null; }
        version += 1;
        held = null; prepared = new Map(); below = null; lastPaint = null; sheet = null;
      }

      return {open, update, reset, active: () => Boolean(held), stats: () => ({paintMs: lastPaint?.ms ?? null, fetches, waiting: Boolean(timer)})};
    }

    return {create, decodePackage, finishLayer, blendInto, finishSheet, encodePng, geometryKey, restyled, orderedLayers, rint};
  }));
