/* Per-editor history actions for the blank canvas. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasHistory = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function historyModule() {
    'use strict';
    const { DRAFT_DELAY_MS, HISTORY_LIMIT } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;
    const { createField } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    const { templateField } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-terrain.js') : globalThis.AtlasWorldCanvasTerrain;
    const { deserializeDraft, serializeDraft } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-draft-codec.js') : globalThis.AtlasWorldCanvasDraftCodec;
    const { fieldSummary } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-paint.js') : globalThis.AtlasWorldCanvasPaint;
    const DRAFT_KEY = 'cartovox.worldCanvasDraft';

    function create(environment) {
      const { actions, cancel, context, node, schedule, session, state, storage } = environment;


      /* A history entry is the surface plus the starter seed it was built
         on, so undoing a scattered shape also withdraws the seed claim. */
      function cloneVectors(rows) {
        return JSON.parse(JSON.stringify(rows));
      }


      function snapshot() {
        actions.ensureField();
        return {
          field: Float32Array.from(state.field),
          width: state.width,
          height: state.height,
          starterSeed: state.starterSeed,
          rivers: cloneVectors(state.rivers),
          riverSources: (state.riverSources || []).map(src => ({
            id: src.id, x: src.x, y: src.y, kind: src.kind, regime: src.regime,
            strength_m3s: src.strength_m3s, radius_km: src.radius_km,
          })),
          labels: cloneVectors(state.labels),
          outlines: cloneVectors(state.outlines),
          exactCoasts: cloneVectors(state.exactCoasts || []),
          realms: state.realms.map(realm => ({ ...realm, points: realm.points.map(p => [p[0], p[1]]) })),
          cities: state.cities.map(city => ({ ...city })),
          roads: cloneVectors(state.roads),
          ranges: cloneVectors(state.ranges),
          regions: cloneVectors(state.regions),
          cover: state.cover ? Uint8Array.from(state.cover) : null,
          biomes: state.biomes && state.biomes.some(value => value !== 255)
            ? Uint8Array.from(state.biomes) : null,
        };
      }


      function restore(entry) {
        state.field = entry.field;
        if (entry.width && entry.height && (entry.width !== state.width || entry.height !== state.height)) {
          state.width = entry.width;
          state.height = entry.height;
          state.surface = null;
          state.surfaceImage = null;
        }
        state.starterSeed = entry.starterSeed;
        state.activeRange = null;
        state.rivers = cloneVectors(entry.rivers || []);
        state.riverSources = (entry.riverSources || []).map(src => ({ ...src }));
        state.activeSource = null;
        state.labels = cloneVectors(entry.labels || []);
        state.outlines = cloneVectors(entry.outlines || []);
        state.exactCoasts = cloneVectors(entry.exactCoasts || []);
        state.realms = (entry.realms || []).map(realm => ({ ...realm, points: realm.points.map(p => [p[0], p[1]]) }));
        state.cities = (entry.cities || []).map(city => ({ ...city }));
        state.roads = cloneVectors(entry.roads || []);
        state.ranges = cloneVectors(entry.ranges || []);
        state.regions = cloneVectors(entry.regions || []);
        state.cover = entry.cover ? Uint8Array.from(entry.cover) : null;
        state.coverSurface = null;
        state.biomes = entry.biomes ? Uint8Array.from(entry.biomes) : null;
        state.biomeSurface = null;
        state.selected = null;
        state.activeRiver = null;
        state.activeOutline = null;
        state.activeRealm = null;
        state.activeRoad = null;
        state.activeRegion = null;
        actions.closeLabelEditor();
        actions.rebuildRangeLayer();
        actions.rebuildRegionMask();
        actions.rebuildSurface();
        actions.rebuildCover();
        actions.retraceCanvasSources?.();
        actions.requestDraw();
        scheduleDraft();
      }


      function pushHistory() {
        state.history.push({...snapshot(), tool: state.tool});
        if (state.history.length > (globalThis.AtlasUndoDepth?.steps?.(HISTORY_LIMIT) ?? HISTORY_LIMIT)) state.history.shift();
        state.future = [];
      }


      function undo() {
        if (!state.history.length) return false;
        state.future.push({...snapshot(), tool: state.history.at(-1).tool});
        restore(state.history.pop());
        return true;
      }


      function redo() {
        if (!state.future.length) return false;
        state.history.push({...snapshot(), tool: state.future.at(-1).tool});
        restore(state.future.pop());
        return true;
      }


      function clear() {
        if (state.hd) actions.leaveHd();
        pushHistory();
        state.field = createField(state.width, state.height);
        state.starterSeed = null;
        state.rivers = [];
        state.labels = [];
        state.realms = [];
        state.cities = [];
        state.roads = [];
        state.ranges = [];
        state.exactCoasts = [];
        state.rangeLayer = null;
        state.regions = [];
        state.regionMask = null;
        state.cover = null;
        state.coverSurface = null;
        state.coverShown = null;
        state.biomes = null;
        state.biomeSurface = null;
        state.selected = null;
        state.activeRiver = null;
        state.activeRealm = null;
        state.activeRoad = null;
        state.activeRegion = null;
        actions.closeLabelEditor();
        actions.rebuildSurface();
        actions.requestDraw();
        scheduleDraft();
      }


      function scatterContinents(seed) {
        const resolved = Number.isInteger(seed)
          ? seed : Math.floor(Math.random() * 1e6);
        const kind = node('world-canvas-template')?.value || 'scatter';
        if (state.hd) actions.leaveHd();
        pushHistory();
        actions.replaceField(
          templateField(kind, state.width, state.height, resolved),
          { starterSeed: resolved });
        const seedInput = node('world-canvas-seed');
        if (seedInput) seedInput.value = String(resolved);
        return resolved;
      }


      /* ---- undo kept between sessions ---------------------------------- */

      /* The history is kept beside the draft and names the draft it leads
         to, so a draft another window wrote since, or one cleared, never
         gets it back. Surfaces are kept as the cells each step changed
         against the step after it, the newest against the present. Inside
         an HD region the steps are the region's own; what is kept is what
         folding it back would leave: the world's steps and the region as one. */
      const undoTools = globalThis.AtlasPersistentUndo || null;

      const keptHistory = context.keptHistory !== undefined ? context.keptHistory
        : (undoTools?.store?.() || null);

      const KEPT_HISTORY_KEY = 'world-canvas:draft';
      let restoreGeneration = 0;

      function cancelHistoryRestore() { restoreGeneration += 1; }

      function listenForHistoryClears() {
        return keptHistory?.onCleared?.(detail => {
          if (detail?.world) return; // This canvas is an app draft, not a world.
          cancelHistoryRestore();
          state.history = [];
          state.future = [];
          if (state.hd) {
            state.hd.parent.history = [];
            state.hd.parent.future = [];
          }
          if (state.open) actions.syncControls();
        }) || (() => {});
      }


      function encodeKeptSteps(tip, rows) {
        const fields = undoTools.encodeChain(tip.field, rows.map(row => row.field));
        const covers = undoTools.encodeChain(tip.cover, rows.map(row => row.cover || null));
        const encoded = rows.map((row, index) => ({ ...row, field: fields[index], cover: covers[index] }));
        if (tip.biomes || rows.some(row => row.biomes)) {
          const biomes = undoTools.encodeChain(tip.biomes || null, rows.map(row => row.biomes || null));
          encoded.forEach((row, index) => { row.biomes = biomes[index]; });
        }
        return encoded;
      }


      function decodeKeptSteps(tip, rows) {
        const fields = undoTools.decodeChain(tip.field, rows.map(row => row.field));
        const covers = undoTools.decodeChain(tip.cover || null, rows.map(row => row.cover || null));
        const decoded = rows.map((row, index) => ({ ...row, field: fields[index], cover: covers[index] }));
        if (tip.biomes || rows.some(row => row.biomes)) {
          const biomes = undoTools.decodeChain(tip.biomes || null, rows.map(row => row.biomes || null));
          decoded.forEach((row, index) => { row.biomes = biomes[index]; });
        }
        return decoded;
      }


      function keepHistory(text, whole) {
        if (!keptHistory || !undoTools) return;
        const parent = state.hd?.parent;
        const undo = parent ? [...parent.history, parent.snapshot] : state.history;
        const redo = parent ? [] : state.future;
        if (!undo.length && !redo.length) {
          keptHistory.later(KEPT_HISTORY_KEY, () => null, 0);
          return;
        }
        // Encoded now: the surface under the brush changes in place.
        const tip = { field: Float32Array.from(whole.field), cover: state.cover ? Uint8Array.from(state.cover) : null };
        if (state.biomes && state.biomes.some(value => value !== 255)) {
          tip.biomes = Uint8Array.from(state.biomes);
        }
        const plan = {
          description: { editor: 'world-canvas', scope: 'app', base: undoTools.hashText(text) },
          stacks: { undo: encodeKeptSteps(tip, undo), redo: encodeKeptSteps(tip, redo), extra: tip },
          limits: { steps: (globalThis.AtlasUndoDepth?.steps?.(HISTORY_LIMIT) ?? HISTORY_LIMIT) },
        };
        keptHistory.later(KEPT_HISTORY_KEY, () => plan, 0);
      }


      async function restoreKeptHistory(text, {exactField = false} = {}) {
        if (!keptHistory || !undoTools) return;
        const generation = restoreGeneration;
        const current = draftText(true);
        const kept = await keptHistory.take(KEPT_HISTORY_KEY, undoTools.hashText(text));
        // Only onto the draft as it was read, with nothing drawn since.
        if (generation !== restoreGeneration || current !== draftText(true)
            || state.history.length || state.future.length || state.hd || !state.field) return;
        const sameCells = (left, right) => left == null && right == null
          || left != null && right != null && left.length === right.length
            && typeof left.every === 'function' && left.every((value, index) => value === right[index]);
        const paintedCover = cover => cover?.some(value => value !== 255) ? cover : null;
        // The browser base is quantized. A disk edit smaller than one byte
        // still changes the drawing, so its exact surface must match too.
        if (kept.status === 'stale' || (kept.status === 'ok' && exactField
            && (!sameCells(kept.extra?.field, state.field)
              || !sameCells(paintedCover(kept.extra?.cover), paintedCover(state.cover))
              || !sameCells(paintedCover(kept.extra?.biomes), paintedCover(state.biomes))))) {
          actions.notice('Undo steps from an earlier session were set aside: this drawing was changed elsewhere since they were kept.');
          return;
        }
        if (kept.status !== 'ok' || !kept.extra?.field) return;
        try {
          state.history = decodeKeptSteps(kept.extra, kept.undo);
          state.future = decodeKeptSteps(kept.extra, kept.redo);
        } catch (_error) {
          state.history = [];
          state.future = [];
        }
        if (state.open) actions.syncControls();
      }


      /* ---- drafts ------------------------------------------------------ */

      function draftText(lossless = false) {
        if (!state.field) return null;
          const whole = state.hd ? actions.foldCurrent() : state;
          return serializeDraft(
            whole.field, whole.width, whole.height, {
              strokes: state.strokes,
              tools: [...state.tools],
              starterSeed: state.starterSeed,
              rivers: whole.rivers,
              riverSources: whole.riverSources || state.riverSources || [],
              riversMode: actions.riversMode(),
              labels: whole.labels,
              outlines: whole.outlines,
              exactCoasts: state.exactCoasts,
              realms: state.realms,
              cities: state.cities,
              roads: state.roads,
              ranges: whole.ranges,
              regions: state.regions,
              cover: state.cover,
              biomes: state.biomes,
              lossless,
              reference: state.trace?.src || null,
              traceOpacity: state.traceOpacity,
              traceName: state.traceName, traceHidden: state.traceHidden, traceLocked: state.traceLocked,
              detection: session.coastline?.snapshot?.() || null,
              drawingBeforeTrace: state.drawingBeforeTrace,
              tool: state.tool,
              shapeOptions: { overwrite: state.overwrite, exactOutline: state.exactOutline },
              pending: Object.fromEntries(['activeRiver', 'activeOutline', 'activeRealm',
                'activeRoad', 'activeRange', 'activeRegion'].map(key => [key, whole[key] || null])),
            });
      }

      function saveDraft() {
        if (!state.field) return false;
        if (state.draftTimer) cancel(state.draftTimer);
        state.draftTimer = null;
        // The disk save is independent of the small browser cache. A full
        // drawing can exceed localStorage's quota and still be kept on disk.
        actions.durableChanged?.(draftText(true));
        const text = draftText();
        // Undo steps are kept apart from the browser copy, so a drawing too
        // large for the browser's quota still keeps them.
        keepHistory(text, state.hd ? actions.foldCurrent() : state);
        return cacheDraft(text);
      }


      /* The small browser copy of the open drawing. When it cannot be
         written, the older one is removed rather than left to be read as
         this drawing's latest edits. */
      function cacheDraft(text = draftText()) {
        if (!text || !storage?.setItem) return false;
        try {
          storage.setItem(DRAFT_KEY, text);
          return true;
        } catch (_error) {
          try { storage.removeItem?.(DRAFT_KEY); } catch (_ignored) { /* only a stale cache */ }
          return false;
        }
      }


      function scheduleDraft() {
        if (state.draftTimer) cancel(state.draftTimer);
        state.draftTimer = schedule(() => {
          state.draftTimer = null;
          saveDraft();
        }, DRAFT_DELAY_MS);
      }


      function restoreDraft(supplied) {
        const explicit = typeof supplied === 'string';
        if (!explicit && state.draftLoaded) return Boolean(state.field);
        state.draftLoaded = true;
        if (!explicit && !storage?.getItem) return false;
        let draft = null;
        let text = '';
        try {
          text = explicit ? supplied : storage.getItem(DRAFT_KEY) || '';
          draft = deserializeDraft(text);
        } catch (_error) {
          draft = null;
        }
        if (!draft) return false;
        cancelHistoryRestore();
        session.draftLoadId = (session.draftLoadId || 0) + 1;
        if (explicit) { state.history = []; state.future = []; }
        state.width = draft.width;
        state.height = draft.height;
        state.field = draft.field;
        state.strokes = draft.strokes;
        state.tools = new Set(draft.tools);
        state.starterSeed = draft.starterSeed;
        state.rivers = draft.rivers;
        state.riverSources = draft.riverSources || [];
        state.activeSource = null;
        state.riversMode = draft.riversMode || 'author';
        state.labels = draft.labels;
        state.outlines = draft.outlines || [];
        state.exactCoasts = draft.exactCoasts || [];
        state.realms = draft.realms || [];
        state.cities = draft.cities || [];
        state.roads = draft.roads || [];
        state.ranges = draft.ranges || [];
        state.regions = draft.regions || [];
        state.cover = draft.cover || null;
        state.biomes = draft.biomes || null;
        state.biomeSurface = null;
        for (const key of ['activeRiver', 'activeOutline', 'activeRealm', 'activeRoad', 'activeRange', 'activeRegion']) {
          state[key] = draft.pending?.[key] || null;
        }
        state.tool = draft.tool;
        state.overwrite = draft.shapeOptions.overwrite;
        state.exactOutline = draft.shapeOptions.exactOutline;
        state.traceOpacity = draft.traceOpacity;
        state.traceName = draft.traceName;
        state.traceHidden = draft.traceHidden;
        state.traceLocked = draft.traceLocked;
        state.trace = null;
        state.traceEdges = null;
        state.drawingBeforeTrace = draft.drawingBeforeTrace;
        state.coverShown = null;
        state.coverSurface = null;
        state.surface = null;
        state.surfaceImage = null;
        state.shown = null;
        actions.rebuildRangeLayer();
        actions.rebuildRegionMask();
        // Disk recovery chooses the authority before reading kept undo.
        // Otherwise a stale browser cache could consume the disk's history.
        if (!explicit && !context.durableDrafts) void restoreKeptHistory(text);
        return true;
      }


      function clearDraft() {
        cancelHistoryRestore();
        session.draftLoadId = (session.draftLoadId || 0) + 1;
        if (state.draftTimer) cancel(state.draftTimer);
        state.draftTimer = null;
        state.field = null;
        state.surface = null;
        state.surfaceImage = null;
        state.history = [];
        state.future = [];
        state.strokes = 0;
        state.tools = new Set();
        state.starterSeed = null;
        state.rivers = [];
        state.labels = [];
        for (const key of ['outlines', 'realms', 'cities', 'roads', 'ranges', 'regions']) state[key] = [];
        for (const key of ['activeOutline', 'activeRealm', 'activeRoad', 'activeRange', 'activeRegion',
          'rangeLayer', 'regionMask', 'cover', 'coverShown', 'coverSurface', 'biomes', 'biomeSurface', 'shown', 'trace', 'traceEdges']) state[key] = null;
        if (state.hd) { state.width = state.hd.parent.width; state.height = state.hd.parent.height; state.hd = null; }
        state.selected = null;
        state.activeRiver = null;
        state.drawingBeforeTrace = null;
        state.draftLoaded = false;
        keptHistory?.remove?.(KEPT_HISTORY_KEY);
        try {
          storage?.removeItem?.(DRAFT_KEY);
        } catch (_error) {
          /* a draft that cannot be removed is only a stale cache */
        }
        if (state.open) {
          actions.rebuildSurface();
          actions.requestDraw();
        }
        return true;
      }


      function hasDraft() {
        if (state.field) return fieldSummary(actions.shownField()).land_share > 0;
        try {
          return Boolean(storage?.getItem?.(DRAFT_KEY));
        } catch (_error) {
          return false;
        }
      }
      return {
        cloneVectors, snapshot, restore, pushHistory, undo, redo, clear, scatterContinents,
        encodeKeptSteps, decodeKeptSteps, keepHistory, restoreKeptHistory, cancelHistoryRestore, saveDraft,
        cacheDraft, draftText, scheduleDraft, restoreDraft, clearDraft, hasDraft, listenForHistoryClears,
      };
    }
    return { create, DRAFT_KEY };
}));
