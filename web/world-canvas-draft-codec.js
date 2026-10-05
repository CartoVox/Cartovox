/* Portable blank canvas draft serialization. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasDraftCodec = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function draft_codecModule() {
    'use strict';
    const { DRAFT_VERSION, TOOL_IDS } = typeof module !== 'undefined' && module.exports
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
        rivers_mode: extra.riversMode === 'generated' ? 'generated' : 'author',
        labels: normaliseLabels(extra.labels, width, height),
        outlines: normaliseOutlines(extra.outlines, width, height),
        realms: normaliseRealms(extra.realms, width, height),
        cities: normaliseCities(extra.cities, width, height),
        roads: normaliseRoads(extra.roads, width, height),
        ranges: normaliseRanges(extra.ranges, width, height),
        regions: normaliseRegions(extra.regions, width, height),
        cover: extra.cover && extra.cover.length === width * height
          && coverSummary(extra.cover).painted_share > 0 ? toBase64(extra.cover) : null,
        field: toBase64(quantize(field)),
      });
    }


    function deserializeDraft(text) {
      let draft = null;
      try {
        draft = JSON.parse(text);
      } catch (_error) {
        return null;
      }
      // Version 1 drafts carried the surface alone; they still open, with
      // no rivers or labels.
      if (!draft || ![1, 2, 3, DRAFT_VERSION].includes(draft.version)) return null;
      const width = Number(draft.width);
      const height = Number(draft.height);
      if (!Number.isInteger(width) || !Number.isInteger(height)
          || width < 16 || height < 8 || typeof draft.field !== 'string') {
        return null;
      }
      const bytes = fromBase64(draft.field);
      if (bytes.length !== width * height) return null;
      const field = new Float32Array(bytes.length);
      for (let i = 0; i < bytes.length; i += 1) field[i] = bytes[i] / 255;
      let cover = null;
      if (typeof draft.cover === 'string') {
        const coverBytes = fromBase64(draft.cover);
        if (coverBytes.length === width * height) cover = Uint8Array.from(coverBytes);
      }
      return {
        realms: normaliseRealms(draft.realms, width, height),
        cities: normaliseCities(draft.cities, width, height),
        roads: normaliseRoads(draft.roads, width, height),
        ranges: normaliseRanges(draft.ranges, width, height),
        regions: normaliseRegions(draft.regions, width, height),
        cover,
        width,
        height,
        field,
        strokes: Number(draft.strokes) || 0,
        tools: Array.isArray(draft.tools)
          ? draft.tools.filter(tool => TOOL_IDS.includes(tool)) : [],
        starterSeed: Number.isInteger(draft.starter_seed) ? draft.starter_seed : null,
        rivers: normaliseRivers(draft.rivers, width, height),
        // A draft saved before the choice existed had its rivers carved, so
        // that is the answer it kept.
        riversMode: draft.rivers_mode === 'generated' ? 'generated' : 'author',
        labels: normaliseLabels(draft.labels, width, height),
        outlines: normaliseOutlines(draft.outlines, width, height),
      };
    }
    return { toBase64, fromBase64, serializeDraft, deserializeDraft };
}));
