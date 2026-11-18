/* Heightfield brush dabs and strokes. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasBrushes = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function brushesModule() {
    'use strict';
    const { clamp01, falloff, valueNoise, wrapX } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    const {
      LAND_LEVEL, OCEAN_LEVEL, PAINT_TOOLS, RELIEF_STEP, RELIEF_TOOLS, SEA_LEVEL,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;


    /** Separable box blur of one region, wrapping across the seam and
        clamping at the poles. Returns the blurred region row-major. */
    function regionBlur(field, width, height, x0, y0, x1, y1, radius) {
      const columns = x1 - x0 + 1;
      const rows = y1 - y0 + 1;
      const k = Math.max(1, Math.round(radius));
      const horizontal = new Float32Array(columns * rows);
      for (let row = 0; row < rows; row += 1) {
        const y = Math.min(height - 1, Math.max(0, y0 + row));
        for (let column = 0; column < columns; column += 1) {
          let total = 0;
          for (let dx = -k; dx <= k; dx += 1) {
            total += field[y * width + wrapX(x0 + column + dx, width)];
          }
          horizontal[row * columns + column] = total / (2 * k + 1);
        }
      }
      const blurred = new Float32Array(columns * rows);
      for (let row = 0; row < rows; row += 1) {
        for (let column = 0; column < columns; column += 1) {
          let total = 0;
          for (let dy = -k; dy <= k; dy += 1) {
            const sample = Math.min(rows - 1, Math.max(0, row + dy));
            total += horizontal[sample * columns + column];
          }
          blurred[row * columns + column] = total / (2 * k + 1);
        }
      }
      return blurred;
    }


    /** One dab of the brush. Mutates `field`; returns the dirty rectangle
        (inclusive, in canvas pixels, x possibly outside 0..width-1 where the
        dab crosses the seam).

        `affect` ('all' | 'land' | 'water') and `keepCoast` restrict the
        relief brushes; `rough` (0..1) frays the brush's edge with noise
        anchored to the canvas, so a stroke of dabs shares one ragged coast
        instead of every dab being its own clean circle.

        `overwrite` (the Land and Water brushes' Overwrite box) replaces the
        ground instead of building on it: Land brings higher ground down to
        lowland as well as raising the sea, and Water brings deep sea up to
        the open ocean's floor as well as drowning land, so what is under
        the brush becomes the brush's own ground. */
    function stamp(field, width, height, brush) {
      const tool = (PAINT_TOOLS.includes(brush.tool) || brush.tool === 'carve')
        ? brush.tool : 'land';
      const radius = Math.max(0.5, Number(brush.radius) || 1);
      const strength = clamp01(Number(brush.strength ?? 1));
      const hardness = clamp01(Number(brush.hardness ?? 0.5));
      const rough = clamp01(Number(brush.rough ?? 0));
      const relief = RELIEF_TOOLS.includes(tool);
      const affect = relief && ['land', 'water'].includes(brush.affect) ? brush.affect : 'all';
      const keepCoast = relief && Boolean(brush.keepCoast);
      const overwrite = (tool === 'land' || tool === 'water') && Boolean(brush.overwrite);
      const noiseSeed = (Number(brush.seed) || 1) >>> 0;
      const cx = Number(brush.x) || 0;
      const cy = Number(brush.y) || 0;
      // A frayed edge reaches a little past the nominal rim.
      const reach = radius * (1 + rough * 0.45);
      const y0 = Math.max(0, Math.floor(cy - reach));
      const y1 = Math.min(height - 1, Math.ceil(cy + reach));
      const x0 = Math.floor(cx - reach);
      const x1 = Math.ceil(cx + reach);
      if (y1 < y0) return { x0, y0, x1, y1, changed: false };
      const columns = x1 - x0 + 1;
      const blurred = tool === 'smooth'
        ? regionBlur(field, width, height, x0, y0, x1, y1,
          Math.max(1, radius / 5))
        : null;
      const target = clamp01(Number(brush.target ?? LAND_LEVEL));
      const wrap = brush.wrap !== false;
      // Noise scales follow the brush: ragged edges a fraction of its size,
      // mountain grain a little finer than the brush itself.
      const edgeScale = Math.max(2, radius * 0.45);
      const grainScale = Math.max(2.5, radius * 0.38);
      const period = Math.max(1, Math.round(width / edgeScale));
      let changed = false;
      for (let py = y0; py <= y1; py += 1) {
        const dy = py + 0.5 - cy;
        for (let px = x0; px <= x1; px += 1) {
          if (!wrap && (px < 0 || px >= width)) continue;
          const dx = px + 0.5 - cx;
          let distance = Math.hypot(dx, dy) / radius;
          const column = wrap ? wrapX(px, width) : px;
          if (rough > 0) {
            const u = column / edgeScale;
            const v = py / edgeScale;
            const n = valueNoise(u, v, period, noiseSeed + 7) * 0.65
              + valueNoise(u * 2.7, v * 2.7, period * 3, noiseSeed + 13) * 0.35;
            distance += rough * (n - 0.5) * 0.9;
          }
          const weight = falloff(distance, hardness);
          if (weight <= 0) continue;
          const amount = weight * strength;
          const index = py * width + column;
          const value = field[index];
          if (affect === 'land' && value < SEA_LEVEL) continue;
          if (affect === 'water' && value >= SEA_LEVEL) continue;
          let next = value;
          if (tool === 'land') {
            if (value < LAND_LEVEL || overwrite) {
              next = value + (LAND_LEVEL - value) * Math.min(1, amount * 1.6);
            }
          } else if (tool === 'water') {
            if (value > OCEAN_LEVEL || overwrite) {
              next = value - (value - OCEAN_LEVEL) * Math.min(1, amount * 1.6);
            }
          } else if (tool === 'raise') {
            next = value + amount * RELIEF_STEP;
          } else if (tool === 'lower') {
            next = value - amount * RELIEF_STEP;
          } else if (tool === 'smooth') {
            const mean = blurred[(py - y0) * columns + (px - x0)];
            next = value + (mean - value) * Math.min(1, amount);
          } else if (tool === 'flatten') {
            next = value + (target - value) * Math.min(1, amount);
          } else if (tool === 'carve') {
            if (value > target) next = value - (value - target) * Math.min(1, amount);
          } else if (tool === 'mountains' || tool === 'roughen') {
            const u = column / grainScale;
            const v = py / grainScale;
            const grainPeriod = Math.max(1, Math.round(width / grainScale));
            if (tool === 'mountains') {
              // Ridged: sharp crests where the noise crosses its middle.
              const a = 1 - Math.abs(valueNoise(u, v, grainPeriod, noiseSeed + 31) * 2 - 1);
              const b = 1 - Math.abs(valueNoise(u * 2.3, v * 2.3, grainPeriod * 2, noiseSeed + 37) * 2 - 1);
              const ridge = a * a * 0.7 + b * b * 0.3;
              next = value + amount * RELIEF_STEP * (0.35 + 2.4 * ridge);
            } else {
              const n = valueNoise(u * 1.6, v * 1.6, grainPeriod * 2, noiseSeed + 41) * 0.6
                + valueNoise(u * 4.1, v * 4.1, grainPeriod * 5, noiseSeed + 43) * 0.4;
              next = value + amount * RELIEF_STEP * 1.6 * (n - 0.5) * 2;
            }
          }
          if (keepCoast) {
            next = value >= SEA_LEVEL ? Math.max(next, SEA_LEVEL + 0.001)
              : Math.min(next, SEA_LEVEL - 0.001);
          }
          // Compare at the surface's own precision: a dab that only moves a
          // value by less than float32 can hold is no change, and must not
          // cost the author an undo step.
          next = Math.fround(clamp01(next));
          if (next !== value) {
            field[index] = next;
            changed = true;
          }
        }
      }
      return { x0, y0, x1, y1, changed };
    }


    /** Dabs along a segment so a fast drag still leaves a continuous stroke. */
    function strokeSegment(field, width, height, from, to, brush) {
      const spacing = Math.max(1, brush.radius * 0.22);
      const distance = Math.hypot(to[0] - from[0], to[1] - from[1]);
      const steps = Math.max(1, Math.ceil(distance / spacing));
      let dirty = null;
      for (let step = 1; step <= steps; step += 1) {
        const t = step / steps;
        const rect = stamp(field, width, height, {
          ...brush,
          x: from[0] + (to[0] - from[0]) * t,
          y: from[1] + (to[1] - from[1]) * t,
        });
        dirty = dirty ? {
          x0: Math.min(dirty.x0, rect.x0), y0: Math.min(dirty.y0, rect.y0),
          x1: Math.max(dirty.x1, rect.x1), y1: Math.max(dirty.y1, rect.y1),
          changed: dirty.changed || rect.changed,
        } : rect;
      }
      return dirty;
    }
    return { regionBlur, stamp, strokeSegment };
}));
