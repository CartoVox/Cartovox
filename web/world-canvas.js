/* CartoVox blank canvas: an empty ocean the author raises land out of.

   The drawing is a heightfield, not a picture. Land, Water, Raise, Lower,
   Smooth and Flatten brushes edit one Float32 surface whose sea level sits at
   0.5, and "Use this drawing" hands that surface to the import workshop as a
   grayscale PNG. From there it is read, previewed, confirmed and simulated
   exactly like an uploaded heightmap, so the provenance, the coastline check
   and every downstream stage are shared rather than duplicated. */
(function attachAtlasWorldCanvas(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvas = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function worldCanvasModule() {
    'use strict';
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    const {
      colourTable, coverDataUrl, coverSummary, fieldFromPixels, fieldSummary, heightfieldDataUrl,
      paintRegion, stampCover,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-paint.js') : globalThis.AtlasWorldCanvasPaint;
    const {
      CANVAS_HEIGHT, CANVAS_SIZES, CANVAS_WIDTH, CITY_KINDS, COVER_NONE, COVER_TOOLS,
      COVER_TOOL_IDS, HD_MAX_FACTOR, HD_MAX_HEIGHT, HD_MAX_WIDTH, LABEL_KINDS,
      LABEL_KIND_IDS, LAND_LEVEL, MAX_CITIES, MAX_LABELS, MAX_REALMS, MAX_RIVERS, MAX_ROADS,
      OCEAN_LEVEL, PAINT_TOOLS, RAIL_GROUPS, REALM_PALETTE, SEA_LEVEL, TEMPLATES, TOOLS,
      TOOL_GROUPS, TOOL_IDS,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;
    const {
      canvasToGeo, canvasToScreen, createField, falloff, fitView, screenToCanvas, zoomAt,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    const { stamp, strokeSegment } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-brushes.js') : globalThis.AtlasWorldCanvasBrushes;
    const {
      amplifyDetail, conserveBlocks, cropField, enlargeField, fillOutlines, foldRegion, hdFactor,
      raiseRange, rangeSnapPoint, rasterOutline, resampleField, roughenCoasts, sprinkleIslands,
      starterField, templateField, weatherField,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-terrain.js') : globalThis.AtlasWorldCanvasTerrain;
    const { deserializeDraft, serializeDraft } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-draft-codec.js') : globalThis.AtlasWorldCanvasDraftCodec;
    const AtlasWorldCanvasDrafts = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-drafts.js') : globalThis.AtlasWorldCanvasDrafts;
    const {
      buildRangeLayer, carveRiver, decimatePoints, normaliseCities, normaliseLabels,
      normaliseOutlines, normaliseRanges, normaliseRealms, normaliseRegions, normaliseRivers,
      normaliseRoads, pointInPolygon, polygonCentroid, resamplePolyline,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-vectors.js') : globalThis.AtlasWorldCanvasVectors;
    const AtlasWorldCanvasSurface = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-surface.js') : globalThis.AtlasWorldCanvasSurface;
    const AtlasWorldCanvasHistory = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-history.js') : globalThis.AtlasWorldCanvasHistory;
    const AtlasWorldCanvasDrawing = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-drawing.js') : globalThis.AtlasWorldCanvasDrawing;
    const AtlasWorldCanvasSelection = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-selection.js') : globalThis.AtlasWorldCanvasSelection;
    const AtlasWorldCanvasEditing = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-editing.js') : globalThis.AtlasWorldCanvasEditing;
    const AtlasWorldCanvasMinimap = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-minimap.js') : globalThis.AtlasWorldCanvasMinimap;
    const AtlasWorldCanvasGeography = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-geography.js') : globalThis.AtlasWorldCanvasGeography;
    const AtlasWorldCanvasControls = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-controls.js') : globalThis.AtlasWorldCanvasControls;
    const AtlasWorldCanvasHd = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-hd.js') : globalThis.AtlasWorldCanvasHd;
    const AtlasWorldCanvasFiles = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-files.js') : globalThis.AtlasWorldCanvasFiles;
    const AtlasWorldCanvasLabels = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-labels.js') : globalThis.AtlasWorldCanvasLabels;
    const AtlasWorldCanvasPointer = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-pointer.js') : globalThis.AtlasWorldCanvasPointer;
    const AtlasWorldCanvasCommands = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-commands.js') : globalThis.AtlasWorldCanvasCommands;
    const AtlasWorldCanvasLifecycle = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-lifecycle.js') : globalThis.AtlasWorldCanvasLifecycle;

    const { DRAFT_KEY } = AtlasWorldCanvasHistory;

    function create(context = {}) {
      const doc = context.document || {};
      const storage = context.storage || null;
      const createCanvas = context.createCanvas
        || (() => doc.createElement?.('canvas'));
      const raf = context.requestAnimationFrame
        || (callback => setTimeout(callback, 16));
      const schedule = context.setTimeout || setTimeout;
      const cancel = context.clearTimeout || clearTimeout;
      const ImageClass = context.Image;
      const FileReaderClass = context.FileReader;
      const win = context.window
        || (typeof globalThis !== 'undefined' ? globalThis : null);
      const onApply = typeof context.onApply === 'function'
        ? context.onApply : null;
      const table = colourTable();
      const trackWork = (task, options) => Helpers.trackWork(task, options);
      const state = {
        open: false,
        tool: 'land',
        group: 'land',
        groupTools: {},
        radius: 40,
        strength: 0.7,
        hardness: 0.5,
        affect: 'all',        // relief brushes: 'all' | 'land' | 'water'
        keepCoast: false,     // relief brushes never push a cell across sea level
        flattenLevel: LAND_LEVEL, // the height Flatten levels to: low plains
        flattenFromStart: false,  // Flatten to where each stroke starts instead
        rough: 0,             // 0..1: how ragged the brush's edge is
        mirror: 'off',        // 'off' | 'x' (east-west) | 'y' (north-south) | 'xy': strokes painted again reflected
        wrapEdges: false,     // brushes carry across the east-west seam
        // Each tool's Overwrite box (OVERWRITE_TOOLS): new ground replaces
        // what is under it instead of building on it. Kept with the drawing.
        overwrite: { land: false, water: false, islands: false, outline: false },
        exactOutline: false,  // the Outline tool's Exact shape box: the drawn line is the coast
        altHeld: false,       // Alt inverts land/water and raise/lower
        width: CANVAS_WIDTH,
        height: CANVAS_HEIGHT,
        field: null,
        surface: null,        // offscreen canvas holding the coloured surface
        surfaceImage: null,   // its ImageData
        view: { zoom: 1, x: 0, y: 0 },
        drag: null,
        pointer: null,        // last pointer position in canvas pixels
        history: [],
        future: [],
        strokes: 0,
        tools: new Set(),
        starterSeed: null,
        rivers: [],
        riverSources: [],     // { id, x, y, kind, regime, strength_m3s, radius_km, trace }
        activeSource: null,   // river source being placed/dragged live
        sourceKind: 'spring',
        sourceRegime: 'perennial',
        sourceStrength: 300,
        labels: [],
        activeRiver: null,    // river being drawn
        outlines: [],         // closed coasts waiting to be filled
        exactCoasts: [],      // Exact land fills and water cuts in whole-canvas coordinates
        activeOutline: null,  // outline being traced
        cover: null,          // one class per cell, COVER_NONE where unpainted
        coverSurface: null,   // its tinted image
        biomes: null,         // painted biome index, 255 where unpainted
        biomeSurface: null,
        biomeId: 12,          // temperate broadleaf forest
        realms: [],           // { name, colour, points }
        activeRealm: null,    // border being drawn
        cities: [],           // { name, kind, realm, x, y }
        roads: [],            // { points }
        activeRoad: null,     // road being drawn
        lastCityKind: 'capital',
        activeRange: null,    // mountain spine being drawn
        ranges: [],           // { points, halfWidth, strength, seed }: raised ranges, still movable
        rangeLayer: null,     // the ground the ranges make, over open ocean
        shown: null,          // the sculpted ground with ranges over it and rivers carved: what is drawn and exported
        regions: [],          // { cover, points }: cover regions, movable
        activeRegion: null,   // region being outlined
        regionCover: 'forest',
        regionMask: null,     // one class per cell from the regions, COVER_NONE elsewhere
        coverShown: null,     // painted cover with the regions over it
        rangeRefresh: null,   // timer while the brush sliders reshape a selected range
        islandSeed: 1,
        trace: null,          // reference image drawn over the canvas
        traceOpacity: 0.5,
        drawingBeforeTrace: null,
        traceEdges: null,
        selected: null,       // { kind: 'river' | 'label', index }
        labelEditor: null,    // { index } for an existing label, { x, y } for a new one
        lastLabelKind: 'place',
        showGrid: true,
        spaceHeld: false,
        hd: null,             // { x0, y0, w, h, factor, parent } while sculpting finer
        notice: null,         // { text, until } shown in the status line
        frame: 0,
        draftTimer: null,
        draftLoaded: false,
      };
      const removeListeners = [];
      function node(id) {
        return doc.getElementById?.(id) || null;
      }
      function listen(target, name, handler, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(name, handler, options);
        removeListeners.push(
          () => target.removeEventListener?.(name, handler, options));
      }

      const session = { initialized: false, traceLoadId: 0, coastline: null };
      const actions = {};
      const environment = {
        context, doc, storage, createCanvas, raf, schedule, cancel, ImageClass, FileReaderClass,
        win, onApply, table, trackWork, state, removeListeners, node, listen, session, actions,
      };
      Object.assign(actions, AtlasWorldCanvasSurface.create(environment));
      Object.assign(actions, AtlasWorldCanvasHistory.create(environment));
      Object.assign(actions, AtlasWorldCanvasDrawing.create(environment));
      Object.assign(actions, AtlasWorldCanvasSelection.create(environment));
      Object.assign(actions, AtlasWorldCanvasEditing.create(environment));
      Object.assign(actions, AtlasWorldCanvasMinimap.create(environment));
      Object.assign(actions, AtlasWorldCanvasGeography.create(environment));
      Object.assign(actions, AtlasWorldCanvasControls.create(environment));
      Object.assign(actions, AtlasWorldCanvasHd.create(environment));
      Object.assign(actions, AtlasWorldCanvasFiles.create(environment));
      Object.assign(actions, AtlasWorldCanvasLabels.create(environment));
      Object.assign(actions, AtlasWorldCanvasPointer.create(environment));
      Object.assign(actions, AtlasWorldCanvasCommands.create(environment));
      Object.assign(actions, AtlasWorldCanvasLifecycle.create(environment));
      Object.assign(actions, AtlasWorldCanvasDrafts.create(environment));
      actions.buildSourceField = function buildSourceField() {
        const shown = actions.shownField?.();
        if (!shown) return null;
        const w0 = state.width, h0 = state.height;
        const step = Math.max(1, Math.ceil(w0 / 160));
        const ws = Math.max(16, Math.floor(w0 / step));
        const hs = Math.max(8, Math.floor(h0 / step));
        const elev = new Float32Array(ws * hs);
        const land = new Uint8Array(ws * hs);
        const isRiver = new Uint8Array(ws * hs);
        for (let r = 0; r < hs; r += 1) {
          const r0 = Math.min(h0 - 1, r * step);
          for (let c = 0; c < ws; c += 1) {
            const c0 = Math.min(w0 - 1, c * step);
            const v = shown[r0 * w0 + c0];
            const idx = r * ws + c;
            if (v > SEA_LEVEL) {
              land[idx] = 1;
              elev[idx] = ((v - SEA_LEVEL) / Math.max(1 - SEA_LEVEL, 1e-4)) * 5000.0;
            } else {
              land[idx] = 0;
              elev[idx] = ((v - SEA_LEVEL) / Math.max(SEA_LEVEL, 1e-4)) * 4000.0;
            }
          }
        }
        for (const river of state.rivers || []) {
          for (const pt of river.points || []) {
            const cc = Math.max(0, Math.min(ws - 1, Math.floor((pt[0] / w0) * ws)));
            const rr = Math.max(0, Math.min(hs - 1, Math.floor((pt[1] / h0) * hs)));
            isRiver[rr * ws + cc] = 1;
          }
        }
        const towns = (state.cities || []).map(city => {
          const cc = Math.max(0, Math.min(ws - 1, Math.floor((city.x / w0) * ws)));
          const rr = Math.max(0, Math.min(hs - 1, Math.floor((city.y / h0) * hs)));
          return { cell: rr * ws + cc, name: city.name || '' };
        });
        return {
          width: ws, height: hs,
          cell_km: Math.round((40000 / Math.max(ws, 1)) * 10) / 10,
          wraps_x: Boolean(state.wrapEdges),
          seed: Number(state.starterSeed || 1),
          elevation: elev, land, is_river: isRiver, towns,
        };
      };
      actions.traceCanvasSource = function traceCanvasSource(source, cachedField = null) {
        const tracer = win?.AtlasRiverSourceTrace || globalThis.AtlasRiverSourceTrace;
        if (!tracer || !source) return null;
        const field = cachedField || actions.buildSourceField();
        if (!field) return null;
        const col = Math.max(0, Math.min(field.width - 1, Math.floor((source.x / state.width) * field.width)));
        const row = Math.max(0, Math.min(field.height - 1, Math.floor((source.y / state.height) * field.height)));
        const trace = tracer.traceRiverSource(field, {
          col, row,
          kind: source.kind || 'spring',
          regime: source.regime || 'perennial',
          strength_m3s: Number(source.strength_m3s || 300),
          radius_km: source.kind === 'spring' ? 0 : Number(source.radius_km || 160),
        });
        source.trace = trace;
        return trace;
      };
      actions.retraceCanvasSources = function retraceCanvasSources() {
        if (!(state.riverSources?.length || state.activeSource)) return;
        const field = actions.buildSourceField();
        if (!field) return;
        for (const src of state.riverSources || []) actions.traceCanvasSource(src, field);
        if (state.activeSource) actions.traceCanvasSource(state.activeSource, field);
      };
      actions.sourceAt = function sourceAt(sx, sy) {
        for (let i = (state.riverSources?.length || 0) - 1; i >= 0; i -= 1) {
          const src = state.riverSources[i];
          const px = state.view.x + src.x * state.view.zoom;
          const py = state.view.y + src.y * state.view.zoom;
          if (Math.hypot(sx - px, sy - py) <= 14) return i;
        }
        return -1;
      };
      session.coastline = context.coastlineDetection?.create({
        document: doc, Image: ImageClass, createCanvas, AbortController: context.AbortController,
        fetch: (...args) => context.fetch(...args),
        getSize: () => ({ width: state.width, height: state.height }),
        isHd: () => Boolean(state.hd), redraw: () => { actions.requestDraw(); actions.scheduleDraft(); },
        applyMask: actions.applyDetectedCoastline,
        requestConfirmation: context.requestConfirmation,
      });

      return Object.freeze({
        open: actions.open,
        close: actions.close,
        init: actions.init,
        dispose: actions.dispose,
        apply: actions.apply,
        download: actions.download,
        undo: actions.undo,
        redo: actions.redo,
        clear: actions.clear,
        clearDraft: () => actions.resetDrawingDraft ? actions.resetDrawingDraft() : actions.clearDraft(),
        hasDraft: actions.hasDraft,
        restoreDraft: actions.restoreDraft,
        saveDraft: actions.saveDraft,
        draftText: actions.draftText,
        flushDraft: actions.flushDraft,
        flushBeforeClose: actions.flushBeforeClose,
        openLibrary: actions.openDrawingLibrary,
        scatterContinents: actions.scatterContinents,
        setTool: actions.setTool, setGroup: actions.setGroup, setRadius: actions.setRadius,
        drawingResult: actions.drawingResult,
        openDrawingFile: actions.openDrawingFile,
        openTraceFile: actions.openTraceFile,
        removeTrace: actions.removeTrace,
        applyDetectedCoastline: actions.applyDetectedCoastline,
        finishRiver: actions.finishRiver,
        cancelRiver: actions.cancelRiver,
        finishRange: actions.finishRange,
        bakeRanges: actions.bakeRanges,
        finishRegion: actions.finishRegion,
        setRegionCover: actions.setRegionCover,
        shownField: actions.shownField,
        deleteSelected: actions.deleteSelected,
        openLabelEditor: actions.openLabelEditor,
        closeLabelEditor: actions.closeLabelEditor,
        saveLabel: actions.saveLabel,
        enterHd: actions.enterHd,
        leaveHd: actions.leaveHd,
        toggleHd: actions.toggleHd,
        setZoom: actions.setZoom,
        fit: actions.fit,
        get state() { return state; },
      });
    }

    return {
      create,
      createField,
      falloff,
      stamp,
      strokeSegment,
      fieldSummary,
      starterField,
      colourTable,
      paintRegion,
      serializeDraft,
      deserializeDraft,
      heightfieldDataUrl,
      cropField, enlargeField, amplifyDetail, foldRegion, conserveBlocks, hdFactor,
      HD_MAX_WIDTH, HD_MAX_HEIGHT, HD_MAX_FACTOR,
      fieldFromPixels,
      canvasToGeo,
      resamplePolyline,
      decimatePoints,
      carveRiver,
      normaliseRivers,
      normaliseLabels,
      normaliseRealms,
      normaliseCities,
      normaliseRoads,
      normaliseRanges,
      normaliseRegions,
      buildRangeLayer,
      rangeSnapPoint,
      canvasToScreen,
      screenToCanvas,
      pointInPolygon,
      polygonCentroid,
      stampCover,
      coverSummary,
      coverDataUrl,
      COVER_TOOLS,
      COVER_TOOL_IDS,
      TOOL_GROUPS,
      RAIL_GROUPS,
      COVER_NONE,
      CITY_KINDS,
      REALM_PALETTE,
      MAX_REALMS,
      MAX_CITIES,
      MAX_ROADS,
      fitView,
      zoomAt,
      screenToCanvas,
      canvasToScreen,
      TOOLS,
      TOOL_IDS,
      PAINT_TOOLS,
      LABEL_KINDS,
      LABEL_KIND_IDS,
      MAX_RIVERS,
      MAX_LABELS,
      CANVAS_WIDTH,
      CANVAS_HEIGHT,
      SEA_LEVEL,
      OCEAN_LEVEL,
      LAND_LEVEL,
      DRAFT_KEY,
      fillOutlines,
      rasterOutline,
      raiseRange,
      sprinkleIslands,
      weatherField,
      resampleField,
      CANVAS_SIZES,
      roughenCoasts,
      templateField,
      TEMPLATES,
      normaliseOutlines,
    };
  }));
