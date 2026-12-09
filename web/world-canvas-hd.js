/* Per-editor hd actions for the blank canvas. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasHd = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function hdModule() {
    'use strict';
    const { clampRadius, screenToCanvas } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    const {
      CANVAS_SIZES, COVER_NONE, HD_MIN_SIDE, HISTORY_LIMIT, MAX_ZOOM, MIN_ZOOM,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;
    const {
      amplifyDetail, conserveBlocks, cropField, enlargeField, foldRegion, hdFactor, resampleField,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-terrain.js') : globalThis.AtlasWorldCanvasTerrain;
    const { fieldSummary } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-paint.js') : globalThis.AtlasWorldCanvasPaint;
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    function create(environment) {
      const { actions, state } = environment;


      function visibleCanvasRect() {
        const { width: sw, height: sh } = actions.stageSize();
        const [ax, ay] = screenToCanvas(state.view, 0, 0);
        const [bx, by] = screenToCanvas(state.view, sw, sh);
        const x0 = Math.max(0, Math.floor(ax));
        const y0 = Math.max(0, Math.floor(ay));
        const x1 = Math.min(state.width, Math.ceil(bx));
        const y1 = Math.min(state.height, Math.ceil(by));
        return { x0, y0, w: Math.max(0, x1 - x0), h: Math.max(0, y1 - y0) };
      }


      function mapVectors(rivers, labels, outlines, map) {
        return {
          rivers: actions.cloneVectors(rivers).map(river => ({ ...river, points: river.points.map(map) })),
          outlines: actions.cloneVectors(outlines).map(outline => ({ ...outline, points: outline.points.map(map) })),
          labels: actions.cloneVectors(labels).map(label => {
            const [x, y] = map([label.x, label.y]);
            return { ...label, x, y };
          }),
        };
      }


      function enterHd() {
        if (state.hd) return false;
        actions.ensureField();
        const rect = visibleCanvasRect();
        if (rect.w >= state.width * 0.9 && rect.h >= state.height * 0.9) {
          actions.notice(t('Zoom into a region first, then press Sculpt finer.'));
          return false;
        }
        if (rect.w < HD_MIN_SIDE || rect.h < HD_MIN_SIDE / 2) {
          actions.notice(t('Zoom out a touch — the region is too small.'));
          return false;
        }
        const factor = hdFactor(rect.w, rect.h);
        if (factor < 2) {
          actions.notice(t('Zoom in further — a region this large is already as fine as the HD grid goes.'));
          return false;
        }
        const { x0, y0, w, h } = rect;
        const parentSnapshot = actions.snapshot();
        const coarse = cropField(state.field, state.width, x0, y0, w, h);
        const fine = enlargeField(coarse, w, h, factor);
        amplifyDetail(fine, w * factor, h * factor, coarse, w, h, factor,
          ((state.starterSeed || 1) * 31 + x0 * 7 + y0 * 13) % 2147483647);
        conserveBlocks(fine, coarse, w, h, factor);
        const map = point => [(point[0] - x0) * factor, (point[1] - y0) * factor];
        const vectors = mapVectors(state.rivers, state.labels, state.outlines, map);
        const ranges = actions.cloneVectors(state.ranges).map(range => ({
          ...range, points: range.points.map(map), halfWidth: range.halfWidth * factor }));
        // The world's land outside the patch, in its own cells: Use this
        // drawing takes the whole world, so its count stays the world's
        // while the canvas shows only the patch (world-canvas-controls.js).
        const parentShare = fieldSummary(state.field).land_share;
        const outsideLand = parentShare * state.width * state.height
          - fieldSummary(coarse).land_share * w * h;
        state.hd = {
          x0, y0, w, h, factor, outsideLand,
          parent: {
            width: state.width, height: state.height, snapshot: parentSnapshot,
            history: state.history, future: state.future, radius: state.radius,
          },
        };
        state.field = fine;
        state.width = w * factor;
        state.height = h * factor;
        state.rivers = vectors.rivers;
        state.outlines = vectors.outlines;
        state.labels = vectors.labels;
        state.ranges = ranges;
        state.shown = null;
        actions.rebuildRangeLayer();
        state.regionMask = null;
        state.coverShown = null;
        state.history = [];
        state.future = [];
        // The grid under the brush just got `factor` times finer, so the same
        // brush has to get `factor` times wider to cover the same ground. The
        // ceiling is a share of the canvas, and the canvas has just grown.
        state.radius = clampRadius(state.radius * factor, state.height);
        state.activeRiver = null;
        state.activeOutline = null;
        state.activeRange = null;
        state.selected = null;
        actions.closeLabelEditor();
        state.surface = null;
        state.surfaceImage = null;
        actions.rebuildSurface();
        actions.fit();
        actions.notice(t('Sculpt finer {factor}×: {cellsWide} × {cellsHigh} cells of the world are now {width} × {height}. Sculpt as normal; press Fold back to fold it back into the world.', {
          factor, cellsWide: w, cellsHigh: h, width: w * factor, height: h * factor }), 9000);
        actions.scheduleDraft();
        return true;
      }


      /* The whole world as it stands, with the HD patch folded in, without
         leaving the region. */
      function foldCurrent() {
        const hd = state.hd;
        const parent = hd.parent;
        const field = Float32Array.from(parent.snapshot.field);
        foldRegion(field, parent.width, state.field, hd.x0, hd.y0, hd.w, hd.h, hd.factor);
        const unmap = point => [
          Math.round((point[0] / hd.factor + hd.x0) * 100) / 100,
          Math.round((point[1] / hd.factor + hd.y0) * 100) / 100];
        const vectors = mapVectors(state.rivers, state.labels, state.outlines, unmap);
        const ranges = actions.cloneVectors(state.ranges).map(range => ({
          ...range, points: range.points.map(unmap),
          halfWidth: Math.max(4, Math.round(range.halfWidth / hd.factor * 100) / 100) }));
        const pending = Object.fromEntries(['activeRiver', 'activeOutline', 'activeRealm',
          'activeRoad', 'activeRange', 'activeRegion'].map(key => [key, state[key]
          ? {...state[key], points: state[key].points.map(unmap)} : null]));
        return { field, width: parent.width, height: parent.height, ...vectors, ranges, ...pending };
      }


      function leaveHd() {
        const hd = state.hd;
        if (!hd) return false;
        const whole = foldCurrent();
        const parent = hd.parent;
        state.hd = null;
        state.history = parent.history;
        state.history.push(parent.snapshot);
        if (state.history.length > (globalThis.AtlasUndoDepth?.steps?.(HISTORY_LIMIT) ?? HISTORY_LIMIT)) state.history.shift();
        state.future = [];
        state.field = whole.field;
        state.width = whole.width;
        state.height = whole.height;
        state.rivers = whole.rivers;
        state.outlines = whole.outlines;
        state.labels = whole.labels;
        state.ranges = whole.ranges;
        state.shown = null;
        actions.rebuildRangeLayer();
        actions.rebuildRegionMask();
        state.coverShown = null;
        state.radius = parent.radius;
        state.activeRiver = null;
        state.activeOutline = null;
        state.activeRange = null;
        state.selected = null;
        actions.closeLabelEditor();
        state.surface = null;
        state.surfaceImage = null;
        actions.rebuildSurface();
        const { width: sw, height: sh } = actions.stageSize();
        const zoom = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM,
          Math.min(sw / Math.max(1, hd.w), sh / Math.max(1, hd.h)) * 0.9));
        state.view = {
          zoom,
          x: sw / 2 - (hd.x0 + hd.w / 2) * zoom,
          y: sh / 2 - (hd.y0 + hd.h / 2) * zoom,
        };
        actions.notice(t('Folded the finer patch back into the world. Undo restores the world as it was before.'));
        actions.requestDraw();
        actions.scheduleDraft();
        return true;
      }


      function toggleHd() {
        return state.hd ? leaveHd() : enterHd();
      }


      function resizeCanvas(key) {
        const size = CANVAS_SIZES[key];
        if (!size) return false;
        const [newWidth, newHeight] = size;
        if (state.hd) leaveHd();
        if (newWidth === state.width && newHeight === state.height) return false;
        actions.ensureField();
        actions.pushHistory();
        const sx = newWidth / state.width;
        const sy = newHeight / state.height;
        const scalePoints = rows => rows.forEach(row => {
          row.points = row.points.map(point => [
            Math.round(point[0] * sx * 100) / 100, Math.round(point[1] * sy * 100) / 100]);
        });
        state.field = resampleField(state.field, state.width, state.height, newWidth, newHeight);
        scalePoints(state.rivers);
        scalePoints(state.outlines);
        scalePoints(state.realms);
        scalePoints(state.roads);
        scalePoints(state.ranges);
        scalePoints(state.regions);
        state.ranges.forEach(range => { range.halfWidth = Math.max(4, Math.round(range.halfWidth * sx)); });
        state.labels.forEach(label => {
          label.x = Math.round(label.x * sx * 100) / 100;
          label.y = Math.round(label.y * sy * 100) / 100;
        });
        state.cities.forEach(city => {
          city.x = Math.round(city.x * sx * 100) / 100;
          city.y = Math.round(city.y * sy * 100) / 100;
        });
        if (state.cover) {
          // Nearest-neighbour: a class raster must not be blended.
          const resized = new Uint8Array(newWidth * newHeight).fill(COVER_NONE);
          for (let y = 0; y < newHeight; y += 1) {
            const srcY = Math.min(state.height - 1, Math.floor(y / sy));
            for (let x = 0; x < newWidth; x += 1) {
              resized[y * newWidth + x] = state.cover[srcY * state.width + Math.min(state.width - 1, Math.floor(x / sx))];
            }
          }
          state.cover = resized;
          state.coverSurface = null;
        }
        if (state.biomes) {
          const resizedBiomes = new Uint8Array(newWidth * newHeight).fill(COVER_NONE);
          for (let y = 0; y < newHeight; y += 1) {
            const srcY = Math.min(state.height - 1, Math.floor(y / sy));
            for (let x = 0; x < newWidth; x += 1) {
              resizedBiomes[y * newWidth + x] = state.biomes[srcY * state.width + Math.min(state.width - 1, Math.floor(x / sx))];
            }
          }
          state.biomes = resizedBiomes;
          state.biomeSurface = null;
        }
        state.width = newWidth;
        state.height = newHeight;
        // After the new size, not before: the brush ceiling is a share of the
        // canvas, so clamping against the old height would cap the brush at
        // the old canvas's maximum on the way up.
        state.radius = clampRadius(state.radius * sx, state.height);
        state.surface = null;
        state.surfaceImage = null;
        state.shown = null;
        state.activeOutline = null;
        state.activeRiver = null;
        state.activeRange = null;
        state.activeRegion = null;
        actions.rebuildRangeLayer();
        actions.rebuildRegionMask();
        state.coverShown = null;
        actions.rebuildSurface();
        actions.fit();
        actions.scheduleDraft();
        return true;
      }
      return { visibleCanvasRect, mapVectors, enterHd, foldCurrent, leaveHd, toggleHd, resizeCanvas };
    }
    return { create };
}));
