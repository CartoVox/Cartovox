/* Portable blank canvas draft serialization. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasDraftCodec = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function draft_codecModule() {
    'use strict';
    const { DRAFT_VERSION, MAX_OUTLINES, MAX_OUTLINE_POINTS, OVERWRITE_TOOLS, TOOL_IDS } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;
    const {
      normaliseCities, normaliseLabels, normaliseOutlines, normaliseRanges, normaliseRealms,
      normaliseRegions, normaliseRivers, normaliseRoads,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-vectors.js') : globalThis.AtlasWorldCanvasVectors;
    const { coverSummary, quantize } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-paint.js') : globalThis.AtlasWorldCanvasPaint;


    function toBase64(bytes) {
      if (typeof Buffer !== 'undefined' && Buffer.from) {
        return Buffer.from(bytes).toString('base64');
      }
      let binary = '';
      for (let i = 0; i < bytes.length; i += 0x8000) {
        binary += String.fromCharCode.apply(
          null, bytes.subarray(i, i + 0x8000));
      }
      return globalThis.btoa(binary);
    }


    function fromBase64(text) {
      if (typeof Buffer !== 'undefined' && Buffer.from) {
        return new Uint8Array(Buffer.from(text, 'base64'));
      }
      const binary = globalThis.atob(text);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
      return bytes;
    }


    function serializeDraft(field, width, height, extra = {}) {
      return JSON.stringify({
        version: DRAFT_VERSION,
        width,
        height,
        strokes: Number(extra.strokes) || 0,
        tools: Array.isArray(extra.tools) ? extra.tools : [],
        starter_seed: Number.isInteger(extra.starterSeed) ? extra.starterSeed : null,
        rivers: normaliseRivers(extra.rivers, width, height),
        river_sources: Array.isArray(extra.riverSources) ? extra.riverSources.slice(0, 64).map(src => ({
          id: src.id, x: Number(src.x) || 0, y: Number(src.y) || 0,
          kind: src.kind || 'spring', regime: src.regime || 'perennial',
          strength_m3s: Number(src.strength_m3s) || 300, radius_km: Number(src.radius_km) || 0,
        })) : [],
        rivers_mode: extra.riversMode === 'generated' ? 'generated' : 'author',
        labels: normaliseLabels(extra.labels, width, height),
        outlines: normaliseOutlines(extra.outlines, width, height),
        // Land filled with Exact shape, in longitude and latitude, which the
        // build makes the world's own exact coasts (world/recipe_coasts.py).
        exact_coasts: normaliseExactCoasts(extra.exactCoasts),
        realms: normaliseRealms(extra.realms, width, height),
        cities: normaliseCities(extra.cities, width, height),
        roads: normaliseRoads(extra.roads, width, height),
        ranges: normaliseRanges(extra.ranges, width, height),
        regions: normaliseRegions(extra.regions, width, height),
        cover: extra.cover && extra.cover.length === width * height
          && coverSummary(extra.cover).painted_share > 0 ? toBase64(extra.cover) : null,
        ...(extra.biomes && extra.biomes.length === width * height
          && extra.biomes.some(value => value !== 255) ? { biomes: toBase64(extra.biomes) } : {}),
        field: toBase64(quantize(field)),
        ...(extra.lossless ? {field_float32: toBase64(new Uint8Array(
          field.buffer, field.byteOffset, field.byteLength))} : {}),
        pending: extra.pending || {},
        tool: extra.tool || 'land',
        // The shape boxes the author ticked, kept with the drawing: the
        // tools whose Overwrite is on, and the Outline tool's Exact shape.
        shape_options: shapeOptionsFor(extra.shapeOptions),
        reference: extra.lossless ? extra.reference || null : null,
        trace_opacity: extra.traceOpacity ?? 0.5,
        ...(extra.traceName ? {source_name: extra.traceName} : {}),
        ...(extra.traceHidden ? {trace_hidden: true} : {}),
        ...(extra.traceLocked ? {trace_locked: true} : {}),
        detection: extra.lossless ? extra.detection || null : null,
        // The exact drawing before tracing is as large as the drawing itself:
        // it is kept on disk, never in the small browser copy.
        ...(extra.lossless && extra.drawingBeforeTrace ? {drawing_before_trace: extra.drawingBeforeTrace} : {}),
      });
    }


    function deserializeDraft(text, allowPrevious = true) {
      let draft = null;
      try {
        draft = JSON.parse(text);
      } catch (_error) {
        return null;
      }
      // Version 1 drafts carried the surface alone; they still open, with
      // no rivers or labels.
      if (!draft || ![1, 2, 3, DRAFT_VERSION].includes(draft.version)) return null;
      const previous = draft.drawing_before_trace;
      if (previous != null && (!allowPrevious || typeof previous !== 'string'
          || !deserializeDraft(previous, false))) return null;
      const width = Number(draft.width);
      const height = Number(draft.height);
      if (!Number.isInteger(width) || !Number.isInteger(height)
          || width < 16 || height < 8 || width > 3072 || height > 1536
          || typeof draft.field !== 'string') {
        return null;
      }
      const bytes = fromBase64(draft.field);
      if (bytes.length !== width * height) return null;
      const field = new Float32Array(bytes.length);
      for (let i = 0; i < bytes.length; i += 1) field[i] = bytes[i] / 255;
      if (typeof draft.field_float32 === 'string') {
        const floats = fromBase64(draft.field_float32);
        if (floats.length !== bytes.length * 4) return null;
        const values = new Float32Array(floats.buffer.slice(floats.byteOffset, floats.byteOffset + floats.byteLength));
        if (values.some(value => !Number.isFinite(value) || value < 0 || value > 1)) return null;
        field.set(values);
      }
      let cover = null;
      if (typeof draft.cover === 'string') {
        const coverBytes = fromBase64(draft.cover);
        if (coverBytes.length === width * height) cover = Uint8Array.from(coverBytes);
      }
      let biomes = null;
      if (typeof draft.biomes === 'string') {
        const biomeBytes = fromBase64(draft.biomes);
        if (biomeBytes.length === width * height) biomes = Uint8Array.from(biomeBytes);
      }
      const pending = draft.pending || {};
      if (typeof pending !== 'object' || Array.isArray(pending)) return null;
      for (const shape of Object.values(pending)) {
        if (shape === null) continue;
        if (!Array.isArray(shape?.points) || !shape.points.length || shape.points.length > 4096
            || shape.points.some(point => !Array.isArray(point) || point.length !== 2 || point.some(value => !Number.isFinite(value)))) return null;
      }
      return {
        realms: normaliseRealms(draft.realms, width, height),
        cities: normaliseCities(draft.cities, width, height),
        roads: normaliseRoads(draft.roads, width, height),
        ranges: normaliseRanges(draft.ranges, width, height),
        regions: normaliseRegions(draft.regions, width, height),
        cover,
        biomes,
        width,
        height,
        field,
        strokes: Number(draft.strokes) || 0,
        tools: Array.isArray(draft.tools)
          ? draft.tools.filter(tool => TOOL_IDS.includes(tool)) : [],
        starterSeed: Number.isInteger(draft.starter_seed) ? draft.starter_seed : null,
        rivers: normaliseRivers(draft.rivers, width, height),
        riverSources: Array.isArray(draft.river_sources) ? draft.river_sources.slice(0, 64).map(src => ({
          id: src.id || '', x: Math.max(0, Math.min(width, Number(src.x) || 0)),
          y: Math.max(0, Math.min(height, Number(src.y) || 0)),
          kind: src.kind || 'spring', regime: src.regime || 'perennial',
          strength_m3s: Number(src.strength_m3s) || 300, radius_km: Number(src.radius_km) || 0,
        })) : [],
        // A draft saved before the choice existed had its rivers carved, so
        // that is the answer it kept.
        riversMode: draft.rivers_mode === 'generated' ? 'generated' : 'author',
        labels: normaliseLabels(draft.labels, width, height),
        outlines: normaliseOutlines(draft.outlines, width, height),
        exactCoasts: normaliseExactCoasts(draft.exact_coasts),
        pending,
        tool: TOOL_IDS.includes(draft.tool) || draft.tool === 'pan' ? draft.tool : 'land',
        shapeOptions: shapeOptionsFrom(draft.shape_options),
        reference: typeof draft.reference === 'string' ? draft.reference : null,
        drawingBeforeTrace: previous || null,
        traceName: typeof draft.source_name === 'string' ? draft.source_name : '',
        traceHidden: draft.trace_hidden === true, traceLocked: draft.trace_locked === true,
        traceOpacity: Number.isFinite(draft.trace_opacity) ? clampOpacity(draft.trace_opacity) : 0.5,
      };
    }
    function clampOpacity(value) { return Math.min(1, Math.max(0, value)); }


    /* Exact coasts as the draft keeps them: finite corners on the globe,
       as many as the canvas holds outlines, each its Overwrite box. */
    function normaliseExactCoasts(raw) {
      if (!Array.isArray(raw)) return [];
      const coasts = [];
      for (const coast of raw) {
        const geo = (Array.isArray(coast?.geo) ? coast.geo : []).slice(0, MAX_OUTLINE_POINTS)
          .map(point => [Number(point?.[0]), Number(point?.[1])])
          .filter(([lon, lat]) => Number.isFinite(lon) && Number.isFinite(lat)
            && Math.abs(lon) <= 180 && Math.abs(lat) <= 90);
        if (geo.length >= 3) coasts.push({ geo, overwrite: coast.overwrite === true,
          coastId: Number.isSafeInteger(coast.coastId) && coast.coastId > 0 ? coast.coastId : coasts.length + 1,
          ...(coast.water === true ? { water: true } : {}) });
        if (coasts.length >= MAX_OUTLINES) break;
      }
      return coasts;
    }


    /* The canvas's shape boxes as the draft writes them: the tools with
       Overwrite ticked, by name, and the Exact shape box. */
    function shapeOptionsFor(options) {
      const overwrite = options?.overwrite || {};
      return {
        overwrite: OVERWRITE_TOOLS.filter(tool => overwrite[tool] === true),
        exact_outline: options?.exactOutline === true,
      };
    }


    /* The boxes as the canvas holds them: every Overwrite tool answered,
       unticked unless the draft named it. */
    function shapeOptionsFrom(raw) {
      const ticked = Array.isArray(raw?.overwrite) ? raw.overwrite : [];
      return {
        overwrite: Object.fromEntries(OVERWRITE_TOOLS.map(tool => [tool, ticked.includes(tool)])),
        exactOutline: raw?.exact_outline === true,
      };
    }
    return { toBase64, fromBase64, serializeDraft, deserializeDraft };
}));
