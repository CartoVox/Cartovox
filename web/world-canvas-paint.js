/* Heightfield and cover pixels, summaries and image encoding. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasPaint = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function paintModule() {
    'use strict';
    const { COVER_NONE, COVER_TOOLS, RAMP, SEA_LEVEL } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;
    const { clamp01, wrapX } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;


    /* Paint one disc of cover into the class raster; land only, hard edged
       at half the brush's falloff, wrapping east to west. */
    function stampCover(cover, field, width, height, x, y, radius, value, wrap = true) {
      const r = Math.max(1, radius);
      const x0 = Math.floor(x - r); const x1 = Math.ceil(x + r);
      const y0 = Math.max(0, Math.floor(y - r)); const y1 = Math.min(height - 1, Math.ceil(y + r));
      let changed = false;
      for (let py = y0; py <= y1; py += 1) {
        for (let px = x0; px <= x1; px += 1) {
          if (Math.hypot(px - x, py - y) > r) continue;
          const cx = wrap ? ((px % width) + width) % width : px;
          if (cx < 0 || cx >= width) continue;
          const index = py * width + cx;
          if (field[index] < SEA_LEVEL && value !== COVER_NONE) continue;
          if (cover[index] !== value) { cover[index] = value; changed = true; }
        }
      }
      return changed ? { x0, y0, x1, y1, changed } : null;
    }


    function coverDataUrl(cover, width, height, createCanvas) {
      const canvas = createCanvas?.();
      const ctx = canvas?.getContext?.('2d');
      if (!canvas || !ctx) return '';
      canvas.width = width; canvas.height = height;
      const image = ctx.createImageData(width, height);
      for (let i = 0; i < cover.length; i += 1) {
        const value = cover[i];
        image.data[i * 4] = value; image.data[i * 4 + 1] = value; image.data[i * 4 + 2] = value;
        image.data[i * 4 + 3] = 255;
      }
      ctx.putImageData(image, 0, 0);
      return canvas.toDataURL('image/png');
    }


    function coverSummary(cover) {
      const counts = {};
      let painted = 0;
      for (let i = 0; i < cover.length; i += 1) {
        const value = cover[i];
        if (value === COVER_NONE) continue;
        painted += 1;
        const id = COVER_TOOLS[value];
        if (id) counts[id] = (counts[id] || 0) + 1;
      }
      return { painted_share: cover.length ? painted / cover.length : 0, counts };
    }


    function fieldSummary(field) {
      let land = 0;
      let highest = 0;
      let lowest = 1;
      for (let i = 0; i < field.length; i += 1) {
        const value = field[i];
        if (value > SEA_LEVEL) land += 1;
        if (value > highest) highest = value;
        if (value < lowest) lowest = value;
      }
      return {
        land_share: field.length ? land / field.length : 0,
        highest,
        lowest,
      };
    }


    function colourTable() {
      const table = new Uint8ClampedArray(256 * 3);
      for (let i = 0; i < 256; i += 1) {
        const value = i / 255;
        let low = RAMP[0];
        let high = RAMP[RAMP.length - 1];
        for (let k = 0; k + 1 < RAMP.length; k += 1) {
          if (value >= RAMP[k][0] && value <= RAMP[k + 1][0]) {
            low = RAMP[k];
            high = RAMP[k + 1];
            break;
          }
        }
        const span = Math.max(1e-6, high[0] - low[0]);
        const t = clamp01((value - low[0]) / span);
        for (let channel = 0; channel < 3; channel += 1) {
          table[i * 3 + channel] = Math.round(
            low[channel + 1] + (high[channel + 1] - low[channel + 1]) * t);
        }
      }
      return table;
    }


    /** Colours one rectangle of `pixels` (RGBA, canvas-sized) from the
        surface: a hypsometric tint with a light hillshade from the
        north-west so relief reads while it is being sculpted. */
    function paintRegion(field, width, height, pixels, table, rect) {
      const y0 = Math.max(0, rect?.y0 ?? 0);
      const y1 = Math.min(height - 1, rect?.y1 ?? height - 1);
      const wraps = !rect || rect.x0 < 0 || rect.x1 >= width;
      const x0 = wraps ? 0 : Math.max(0, rect.x0);
      const x1 = wraps ? width - 1 : Math.min(width - 1, rect.x1);
      for (let y = y0; y <= y1; y += 1) {
        const up = Math.max(0, y - 1) * width;
        const down = Math.min(height - 1, y + 1) * width;
        for (let x = x0; x <= x1; x += 1) {
          const index = y * width + x;
          const value = field[index];
          const entry = Math.max(0, Math.min(255, Math.round(value * 255))) * 3;
          let shade = 1;
          if (value > SEA_LEVEL) {
            const slope = (field[up + x] - field[down + x])
              + (field[y * width + wrapX(x - 1, width)]
                - field[y * width + wrapX(x + 1, width)]);
            shade = Math.max(0.6, Math.min(1.35, 1 + slope * 9));
          }
          const offset = index * 4;
          pixels[offset] = table[entry] * shade;
          pixels[offset + 1] = table[entry + 1] * shade;
          pixels[offset + 2] = table[entry + 2] * shade;
          pixels[offset + 3] = 255;
        }
      }
    }


    /* ---- persistence and export ------------------------------------------ */

    function quantize(field) {
      const bytes = new Uint8Array(field.length);
      for (let i = 0; i < field.length; i += 1) {
        bytes[i] = Math.max(0, Math.min(255, Math.round(field[i] * 255)));
      }
      return bytes;
    }


    /** The heightfield as a grayscale PNG data URL: exactly what the import
        workshop reads as `heightfield` with sea level 0.5. */
    function heightfieldDataUrl(field, width, height, createCanvas) {
      const canvas = createCanvas?.();
      if (!canvas) return '';
      canvas.width = width;
      canvas.height = height;
      const ctx = canvas.getContext('2d');
      const image = ctx.createImageData(width, height);
      const bytes = quantize(field);
      for (let i = 0; i < bytes.length; i += 1) {
        const value = bytes[i];
        image.data[i * 4] = value;
        image.data[i * 4 + 1] = value;
        image.data[i * 4 + 2] = value;
        image.data[i * 4 + 3] = 255;
      }
      ctx.putImageData(image, 0, 0);
      return canvas.toDataURL('image/png');
    }


    /** Luminance of an RGBA buffer back into a surface, for reopening a
        saved drawing. */
    function fieldFromPixels(pixels, width, height) {
      const field = new Float32Array(width * height);
      for (let i = 0; i < field.length; i += 1) {
        const offset = i * 4;
        field[i] = (pixels[offset] * 0.299 + pixels[offset + 1] * 0.587
          + pixels[offset + 2] * 0.114) / 255;
      }
      return field;
    }
    return {
      stampCover, coverDataUrl, coverSummary, fieldSummary, colourTable, paintRegion, quantize,
      heightfieldDataUrl, fieldFromPixels,
    };
}));
