/* Per-editor surface actions for the blank canvas. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasSurface = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function surfaceModule() {
    'use strict';
    const { createField } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    const {
      buildRangeLayer, carveRiver, rectsTouch, riverBounds, unionRect,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-vectors.js') : globalThis.AtlasWorldCanvasVectors;
    const { paintRegion } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-paint.js') : globalThis.AtlasWorldCanvasPaint;
    const {
      COVER_COLOURS, COVER_NONE, COVER_TOOLS, PAINT_BIOMES, SEA_LEVEL,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;
    const { rasterOutline } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-terrain.js') : globalThis.AtlasWorldCanvasTerrain;
    function create(environment) {
      const { actions, createCanvas, state, table } = environment;


      /* ---- surface ----------------------------------------------------- */

      function ensureField() {
        if (state.field) return;
        state.field = createField(state.width, state.height);
      }


      /* ---- the composite: ground, then ranges over it, then rivers ------
         `state.field` is the sculpted ground and stays the target of every
         brush. Ranges live as vectors and make their own layer; rivers are
         carved into the picture, not the ground. So a range or a river can
         be moved, and the ground beneath it is still there. */
      function rebuildRangeLayer() {
        state.rangeLayer = state.ranges.length
          ? buildRangeLayer(state.ranges, state.width, state.height) : null;
      }


      function clampRect(rect) {
        if (!rect) return { x0: 0, y0: 0, x1: state.width - 1, y1: state.height - 1 };
        const wraps = rect.x0 < 0 || rect.x1 >= state.width;
        return {
          x0: wraps ? 0 : Math.max(0, rect.x0), x1: wraps ? state.width - 1 : Math.min(state.width - 1, rect.x1),
          y0: Math.max(0, rect.y0), y1: Math.min(state.height - 1, rect.y1),
        };
      }


      /* Refresh the composite inside a rect, or all of it. A river that
         touches the rect is carved whole from fresh ground, so its bed is
         never deepened twice; the rect grows to hold every such river. */
      function recomposite(rect = null) {
        ensureField();
        const size = state.width * state.height;
        if (!state.shown || state.shown.length !== size) {
          state.shown = new Float32Array(size);
          rect = null;
        }
        if (state.rangeLayer && state.rangeLayer.length !== size) rebuildRangeLayer();
        let area = clampRect(rect);
        let rivers;
        if (rect) {
          rivers = [];
          let grew = true;
          while (grew) {
            grew = false;
            for (const river of state.rivers) {
              if (rivers.includes(river)) continue;
              const bounds = riverBounds(river, state.height);
              if (rectsTouch(area, bounds)) {
                rivers.push(river);
                area = clampRect(unionRect(area, bounds));
                grew = true;
              }
            }
          }
        } else {
          rivers = state.rivers;
        }
        const layer = state.rangeLayer;
        for (let y = area.y0; y <= area.y1; y += 1) {
          const row = y * state.width;
          for (let x = area.x0; x <= area.x1; x += 1) {
            const i = row + x;
            const ground = state.field[i];
            state.shown[i] = layer && layer[i] > 0 ? Math.min(1, ground + layer[i]) : ground;
          }
        }
        // An author who has asked CartoVox to decide where the water runs
        // gets no valleys cut for their lines: the ground that leaves here
        // is the ground they sculpted, and the lines travel as a record.
        // The drawn rivers stay on screen either way -- they are an overlay
        // on the canvas, not a shadow in the surface.
        if (riversMode() === 'author') {
          for (const river of rivers) {
            carveRiver(state.shown, state.width, state.height, river.points);
          }
        }
        return area;
      }


      /* Whose rivers the world built from this drawing gets. Matches the
         choice the map-import panel offers, minus its third answer: a stroke
         drawn with the river tool is a river, so there is no "that blue was
         never a river" to ask about here. */
      function riversMode() {
        return state.riversMode === 'generated' ? 'generated' : 'author';
      }


      function shownField() {
        if (!state.shown || state.shown.length !== state.width * state.height) recomposite();
        return state.shown;
      }


      function ensureSurface() {
        ensureField();
        if (state.surface) return true;
        const surface = createCanvas();
        if (!surface) return false;
        surface.width = state.width;
        surface.height = state.height;
        state.surface = surface;
        state.surfaceImage = surface.getContext('2d')
          .createImageData(state.width, state.height);
        recomposite();
        paintRegion(state.shown, state.width, state.height,
          state.surfaceImage.data, table, null);
        surface.getContext('2d').putImageData(state.surfaceImage, 0, 0);
        return true;
      }


      function ensureCover() {
        if (!state.cover || state.cover.length !== state.width * state.height) {
          state.cover = new Uint8Array(state.width * state.height).fill(COVER_NONE);
          state.coverSurface = null;
        }
        return state.cover;
      }

      function ensureBiomes() {
        if (!state.biomes || state.biomes.length !== state.width * state.height) {
          state.biomes = new Uint8Array(state.width * state.height).fill(COVER_NONE);
          state.biomeSurface = null;
        }
        return state.biomes;
      }

      function rebuildBiome() {
        const raster = state.biomes;
        if (!raster || !raster.some(value => value !== COVER_NONE)) {
          state.biomeSurface = null;
          return;
        }
        const surface = state.biomeSurface || createCanvas();
        const ctx = surface?.getContext?.('2d');
        if (!surface || !ctx) return;
        if (surface.width !== state.width || surface.height !== state.height) {
          surface.width = state.width; surface.height = state.height;
        }
        const image = ctx.createImageData(state.width, state.height);
        const data = image.data;
        const colours = new Map(PAINT_BIOMES.map(row => [row.id, row.rgb]));
        for (let i = 0; i < raster.length; i += 1) {
          const colour = colours.get(raster[i]);
          if (!colour) continue;
          data[i * 4] = colour[0]; data[i * 4 + 1] = colour[1]; data[i * 4 + 2] = colour[2];
          data[i * 4 + 3] = 128;
        }
        ctx.putImageData(image, 0, 0);
        state.biomeSurface = surface;
      }


      /* The regions as a class raster, rebuilt only when a region changes. */
      function rebuildRegionMask() {
        if (!state.regions.length) { state.regionMask = null; return; }
        const size = state.width * state.height;
        const mask = new Uint8Array(size).fill(COVER_NONE);
        const scratch = new Uint8Array(size);
        for (const region of state.regions) {
          const value = COVER_TOOLS.indexOf(region.cover);
          if (value < 0) continue;
          scratch.fill(0);
          rasterOutline(region.points, state.width, state.height, scratch);
          for (let i = 0; i < size; i += 1) if (scratch[i]) mask[i] = value;
        }
        state.regionMask = mask;
      }


      /* Painted cover with the regions laid over it, on land only. */
      function rebuildCoverShown() {
        const size = state.width * state.height;
        if (!state.cover && !state.regionMask) { state.coverShown = null; return null; }
        const shown = new Uint8Array(size);
        const ground = shownField();
        for (let i = 0; i < size; i += 1) {
          const region = state.regionMask ? state.regionMask[i] : COVER_NONE;
          shown[i] = region !== COVER_NONE && ground[i] >= SEA_LEVEL
            ? region : (state.cover ? state.cover[i] : COVER_NONE);
        }
        state.coverShown = shown;
        return shown;
      }


      /* The tinted cover image: rebuilt whole (it is one pass over the
         raster) whenever a stroke, a region, an undo or a resize touches
         the cover. */
      function rebuildCover() {
        const cover = rebuildCoverShown();
        if (!cover) { state.coverSurface = null; return; }
        const surface = state.coverSurface || createCanvas();
        const ctx = surface?.getContext?.('2d');
        if (!surface || !ctx) return;
        if (surface.width !== state.width || surface.height !== state.height) {
          surface.width = state.width; surface.height = state.height;
        }
        const image = ctx.createImageData(state.width, state.height);
        const data = image.data;
        for (let i = 0; i < cover.length; i += 1) {
          const value = cover[i];
          if (value === COVER_NONE) continue;
          const colour = COVER_COLOURS[COVER_TOOLS[value]];
          if (!colour) continue;
          data[i * 4] = colour[0]; data[i * 4 + 1] = colour[1]; data[i * 4 + 2] = colour[2];
          data[i * 4 + 3] = 128;
        }
        ctx.putImageData(image, 0, 0);
        state.coverSurface = surface;
      }


      /* Cover is what grows on land. Painting it on water was already refused,
         but land that became water later -- the Water brush, Cut water, a
         deleted range -- kept its forest or ice, still tinted over the sea
         and still sent with the drawing (a tester: "removing land where used
         a cover like ice and forest won't remove the cover"). Whatever turns
         the ground to sea now clears the cover on it. Undo brings both back,
         because a history entry holds the field and the cover together. */
      function pruneCover(rect = null) {
        const cover = state.cover;
        const width = state.width;
        const height = state.height;
        if (!cover || cover.length !== width * height) return false;
        const ground = shownField();
        let x0 = 0; let x1 = width - 1; let y0 = 0; let y1 = height - 1;
        if (rect) {
          y0 = Math.max(0, rect.y0);
          y1 = Math.min(height - 1, rect.y1);
          if (rect.x0 >= 0 && rect.x1 < width) { x0 = rect.x0; x1 = rect.x1; }
        }
        const regions = state.regionMask;
        const shown = state.coverShown;
        let changed = false;
        let regionsMoved = false;
        for (let y = y0; y <= y1; y += 1) {
          for (let x = x0; x <= x1; x += 1) {
            const i = y * width + x;
            if (!(ground[i] < SEA_LEVEL)) continue;
            if (cover[i] !== COVER_NONE) { cover[i] = COVER_NONE; changed = true; }
            if (state.biomes && state.biomes[i] !== COVER_NONE) {
              state.biomes[i] = COVER_NONE;
              changed = true;
            }
            // A drawn region only covers land, so its tint leaves with it too.
            if (regions && shown && shown[i] !== COVER_NONE) regionsMoved = true;
          }
        }
        if (changed || regionsMoved) {
          state.coverShown = null;
          rebuildCover();
          if (state.biomes) rebuildBiome();
        }
        return changed;
      }


      function rebuildSurface(rect = null) {
        const existed = Boolean(state.surface);
        if (!ensureSurface()) return;
        if (!existed) { pruneCover(null); return; }
        rect = rect ? recomposite(rect) : (recomposite(null), null);
        pruneCover(rect);
        paintRegion(state.shown, state.width, state.height,
          state.surfaceImage.data, table, rect);
        const ctx = state.surface.getContext('2d');
        if (rect) {
          const wraps = rect.x0 < 0 || rect.x1 >= state.width;
          const x0 = wraps ? 0 : Math.max(0, rect.x0);
          const x1 = wraps ? state.width - 1 : Math.min(state.width - 1, rect.x1);
          const y0 = Math.max(0, rect.y0);
          const y1 = Math.min(state.height - 1, rect.y1);
          if (x1 >= x0 && y1 >= y0) {
            ctx.putImageData(state.surfaceImage, 0, 0,
              x0, y0, x1 - x0 + 1, y1 - y0 + 1);
          }
        } else {
          ctx.putImageData(state.surfaceImage, 0, 0);
        }
      }


      function replaceField(field, options = {}) {
        state.exactCoasts = [];
        state.field = field;
        state.surface = null;
        state.surfaceImage = null;
        if (options.starterSeed !== undefined) state.starterSeed = options.starterSeed;
        rebuildSurface();
        actions.requestDraw();
        actions.scheduleDraft();
      }
      return {
        ensureField, rebuildRangeLayer, clampRect, recomposite, riversMode, shownField,
        ensureSurface, ensureCover, ensureBiomes, rebuildBiome, rebuildRegionMask, rebuildCoverShown, rebuildCover, pruneCover,
        rebuildSurface, replaceField,
      };
    }
    return { create };
}));
