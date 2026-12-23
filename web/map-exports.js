/* CartoVox map, provenance, scientific, and project export ownership. */
(function attachAtlasMapExports(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapExports = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function mapExportsModule() {
    'use strict';
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    // A figure as the reader's language writes it (web/formatting.js): an
    // English interface keeps en-US's own "2,000".
    const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
      ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

    const SHEET_EXCLUSIONS = new Set([
      'btn-dl-gpkg', 'btn-dl-fgu-module', 'btn-dl-owlbear-pack', 'btn-dl-roll20-pack',
      'btn-dl-world-website', 'btn-dl-world-bible', 'btn-dl-treasure-map', 'btn-dl-engine-pack',
    ]);

    const LAYER_PRESETS = Object.freeze({
      blender: ['heightmap', 'land', 'sea', 'water', 'biome', 'night-lights', 'hillshade'],
      unreal: ['heightmap', 'land', 'sea', 'water', 'biome', 'rainfall', 'temperature'],
      tabletop: ['land', 'water', 'biome', 'rivers', 'contours', 'hillshade'],
    });

    /* The printable solid, mirrored from world/terrain_interchange.py so the
       setup can say what a download will be before it is made. */
    const PRINT_LIMITS = Object.freeze({
      width_mm: [50, 500, 'Model width'],
      relief_mm: [1, 60, 'Relief height'],
      base_mm: [1, 20, 'Base thickness'],
    });
    const PRINT_DETAIL = Object.freeze({ full: 1, half: 0.5, quarter: 0.25, preview: 256 });

    function printPlan(options = {}) {
      const values = {};
      for (const [key, [low, high, name]] of Object.entries(PRINT_LIMITS)) {
        const number = Number(options[key]);
        if (options[key] === '' || options[key] == null || !Number.isFinite(number)) {
          return { error: `${name} must be a number of millimetres` };
        }
        if (number < low || number > high) return { error: `${name} must be between ${low} and ${high} mm` };
        values[key] = number;
      }
      const round1 = value => Math.round(value * 10) / 10;
      // A saved world is always a 2:1 sheet; the grid, when the library knows
      // it, also says how many samples and triangles the file will hold.
      const [w, h] = (options.grid || []).map(Number);
      const known = w >= 2 && h >= 2;
      const plan = {
        size_mm: [round1(values.width_mm), round1(values.width_mm * (known ? h / w : 0.5)),
          round1(values.base_mm + values.relief_mm)],
        samples: null, triangles: null, bytes: null, within_limit: true, exaggeration: null,
      };
      if (known) {
        const share = PRINT_DETAIL[options.detail] ?? PRINT_DETAIL.half;
        const columns = Math.max(2, Math.min(w, share > 1 ? share : Math.max(2, Math.round(w * share))));
        const rows = Math.max(2, Math.min(h, Math.round(columns * h / w)));
        plan.samples = [columns, rows];
        plan.triangles = 2 * (columns - 1) * (rows - 1) + 3 * (2 * (columns + rows) - 4);
        plan.bytes = 84 + 50 * plan.triangles;
        plan.within_limit = plan.triangles <= 2200000;
      }
      const high = Number(options.highest);
      if (Number.isFinite(high) && high > 0) {
        const low = options.sea === 'floor' ? Math.min(0, Number(options.deepest) || 0) : 0;
        const radius = Number(options.radiusKm) || 6371;
        const trueMmPerM = values.width_mm / (2 * Math.PI * radius * 1000);
        plan.exaggeration = Math.round(values.relief_mm / (Math.max(high - low, 1e-6) * trueMmPerM));
      }
      return plan;
    }

    /* A printable globe, mirrored from world/print_globe.py. The file's
       triangle count is estimated from the surface areas at the edge length
       the server will choose, which lands within a few per cent: close
       enough to say how big a download will be. */
    const GLOBE_LIMITS = Object.freeze({
      diameter_mm: [50, 300, 'Globe diameter', ' mm'],
      exaggeration: [1, 100, 'Relief exaggeration', ' times'],
      wall_mm: [1.2, 10, 'Wall thickness', ' mm'],
    });
    const GLOBE_MIN_EDGE_MM = 0.3;
    const GLOBE_MIN_AROUND = 256;
    const GLOBE_TRIANGLE_BUDGET = 2000000;
    const EVEREST_M = 8849;

    function globePlan(options = {}) {
      const values = {};
      for (const [key, [low, high, name, unit]] of Object.entries(GLOBE_LIMITS)) {
        const number = Number(options[key]);
        if (options[key] === '' || options[key] == null || !Number.isFinite(number)) {
          return { error: `${name} must be a number` };
        }
        if (number < low || number > high) return { error: `${name} must be between ${low} and ${high}${unit}` };
        values[key] = number;
      }
      const diameter = values.diameter_mm;
      const radius = diameter / 2;
      const [w, h] = (options.grid || []).map(Number);
      const known = w >= 2 && h >= 2;
      const share = PRINT_DETAIL[options.detail] ?? PRINT_DETAIL.half;
      // An unknown grid (a world the library has not described) is planned
      // at the fewest samples, and the file's size is not claimed.
      const columns = known
        ? Math.max(2, Math.min(w, share > 1 ? share : Math.max(2, Math.round(w * share))))
        : GLOBE_MIN_AROUND;
      const edge = Math.max(Math.PI * diameter / Math.max(columns, GLOBE_MIN_AROUND), GLOBE_MIN_EDGE_MM,
        Math.sqrt(8 * Math.PI * radius * radius / GLOBE_TRIANGLE_BUDGET));
      const mmPerM = radius / ((Number(options.radiusKm) || 6371) * 1000) * values.exaggeration;
      const highest = Number(options.highest);
      const deepest = Number(options.deepest);
      const floor = options.sea === 'floor';
      const hollow = options.body !== 'solid';
      const halves = options.split === 'halves';
      // Two triangles for every square edge of surface: the relief, then the
      // smooth inner wall (coarser: it carries no relief), then the faces the
      // cut and the joiner add.
      let triangles = 8 * Math.PI * radius * radius / (edge * edge);
      const sink = floor && Number.isFinite(deepest) ? Math.max(0, -deepest * mmPerM) : 0;
      const inner = radius - sink - values.wall_mm;
      if (hollow) {
        const innerEdge = Math.max(edge, Math.sqrt(0.16 * inner));
        triangles += 8 * Math.PI * inner * inner / (innerEdge * innerEdge);
      }
      // The cut faces reach out to where the sea floor meets the equator.
      const cut = radius - sink;
      if (halves && hollow) {
        const lip = Math.min(4, 0.1 * inner);
        const around = 2 * Math.round(Math.PI * inner / edge);
        triangles += 4 * Math.PI * (cut * cut - inner * inner) / (edge * edge)
          + 8 * Math.PI * radius / edge
          + 2 * around * (2 * Math.ceil(2 / edge) + 2 * Math.ceil(2 * lip / edge));
      } else if (halves) {
        triangles += 4 * Math.PI * cut * cut / (edge * edge) + 8 * Math.PI * radius / edge;
      }
      triangles = Math.round(triangles);
      return {
        shape: 'globe', diameter_mm: diameter, exaggeration: values.exaggeration,
        wall_mm: values.wall_mm, hollow, halves, edge_mm: Math.round(edge * 1000) / 1000,
        triangles: known ? triangles : null, bytes: known ? 84 + 50 * triangles : null,
        within_limit: triangles <= 2200000,
        mm_per_m: mmPerM,
        peak_m: Number.isFinite(highest) && highest > 0 ? highest : null,
        peak_mm: (Number.isFinite(highest) && highest > 0 ? highest : EVEREST_M) * mmPerM,
        floor_mm: floor && Number.isFinite(deepest) && deepest < 0 ? -deepest * mmPerM : null,
      };
    }

    /* A hexcrawl's size, mirrored from world/hexcrawl.py plan(): a
       flat-top sheet is a pointy-top one with its axes swapped. */
    const MAX_HEXES = 100000;
    function hexPlan(radiusKm, sizeKm, bounds, grid = 'pointy', sheetKm = null) {
      const size = Number(sizeKm);
      if (!(size >= 1 && size <= 2000)) return { error: 'A hex must be 1 to 2,000 km across' };
      const b = bounds || { north: 90, south: -90, west: -180, east: 180 };
      if (![b.north, b.south, b.west, b.east].every(Number.isFinite)
        || !(b.south >= -90 && b.north <= 90 && b.south < b.north && b.east > b.west && b.east - b.west <= 360)) {
        return {error:'Choose valid latitude bounds and at most 360° of longitude.'};
      }
      const kmPerDegree = 2 * Math.PI * (Number(radiusKm) || 6371) / 360;
      const middle = (b.north + b.south) / 2 * Math.PI / 180;
      const widthKm = (b.east - b.west) * (sheetKm ? sheetKm[0] / 360 : kmPerDegree * Math.max(Math.cos(middle), 0.05));
      const heightKm = (b.north - b.south) * (sheetKm ? sheetKm[1] / 180 : kmPerDegree);
      const [across, down] = grid === 'flat' ? [heightKm, widthKm] : [widthKm, heightKm];
      const first = Math.floor(across / size + 1e-10) + 1;
      const second = Math.floor(down / (grid === 'square' ? size : size * Math.sqrt(3) / 2) + 1e-10) + 1;
      const odd = grid === 'square' ? first : Math.max(0, Math.floor(across / size - .5 + 1e-10) + 1);
      const hexes = Math.ceil(second / 2) * first + Math.floor(second / 2) * odd;
      const [columns, rows] = grid === 'flat' ? [second, first] : [first, second];
      return { columns, rows, hexes, within_limit: hexes <= MAX_HEXES };
    }

    /* An illustrated hex map's picture, mirrored from world/hex_map.py
       pixel_plan(): hexes a whole number of pixels across, so a VTT grid can
       match them. The arithmetic runs in the same order so both round alike. */
    const HEX_MAP_MIN_PX = 24;
    const HEX_MAP_MAX_PIXELS = 180000000;
    function hexMapPlan(columns, rows, longSide, minimum = HEX_MAP_MIN_PX, grid = 'pointy') {
      const side = Number(longSide);
      const margin = Math.round(side * 0.02);
      const room = side - 2 * margin;
      // A flat-top sheet is a pointy-top one turned; squares fill a plain grid.
      if (grid === 'flat') [columns, rows] = [rows, columns];
      const across = grid === 'square' ? columns : columns + 0.5;
      const down = grid === 'square' ? rows : (2 + 1.5 * (rows - 1)) / Math.sqrt(3);
      const hexPx = Math.floor(room / Math.max(across, down));
      let width = Math.ceil(hexPx * across) + 2 * margin;
      let height = Math.ceil(hexPx * down) + 2 * margin;
      if (grid === 'flat') [width, height] = [height, width];
      let reason = '';
      if (hexPx < minimum) {
        reason = `Each hex would be ${hexPx} px across, too small to paint; choose a larger picture, larger hexes or a smaller region (at least ${minimum} px a hex).`;
      } else if (width * height > HEX_MAP_MAX_PIXELS) {
        reason = `That picture is ${localeNumber(width)} × ${localeNumber(height)} px, more than ${HEX_MAP_MAX_PIXELS / 1000000} million pixels; choose a smaller one.`;
      }
      return { hex_px: hexPx, width, height, margin, ok: !reason, reason };
    }

    function create(context = {}) {
      const doc = context.document || {};
      // Interface text in the reader's language (web/interface-language.js).
      const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
      const state = context.state || {};
      // Direct aliases keep all routes visible to endpoint governance.
      const request = context.fetch;
      let guide;
      const openExternal = context.openExternal;
      const urlApi = context.URL || {};
      const formatBytes = context.formatBytes || (bytes => {
        const value = Number(bytes || 0);
        if (value >= 1e9) return `${decimalText((value / 1e9).toFixed(1))} GB`;
        if (value >= 1e6) return `${decimalText((value / 1e6).toFixed(1))} MB`;
        if (value >= 1e3) return `${Math.round(value / 1e3)} KB`;
        return `${value} bytes`;
      });
      const setIntervalFn = context.setInterval || setInterval;
      const clearIntervalFn = context.clearInterval || clearInterval;
      const now = context.now || (() => Date.now());
      // Work the author starts and then waits on says so on the control that
      // started it.
      const trackWork = context.track
        || ((task, options) => Helpers.trackWork(task, options, doc));
      const listeners = [];
      let initialized = false;
      let operationVersion = 0;
      let pdfPlanVersion = 0;
      let pdfExportVersion = 0;
      let pdfTimer = null;
      let pdfPlan = null;
      let pdfJobWorld = null;

      let foundationWorld = null;
      let foundationRevision = 'legacy';
      let reviewedPlateMap = null;
      let plateReviewVersion = 0;

      function clearPlateReview() {
        plateReviewVersion += 1;
        reviewedPlateMap = null;
        node('terrain-foundation-apply').disabled = true;
        node('terrain-foundation-preview').hidden = true;
        node('terrain-foundation-status').textContent = t('Choose a PNG or JPEG and review its plate regions.');
      }

      const say = (sidecar, english) => globalThis.AtlasInterfaceLanguage?.say?.(sidecar, english) ?? english;

      async function foundationRequest(worldId, body) {
        const ringId = state.activeWorldData?.ring_system?.active_ring_id || '';
        const query = ringId ? `?ring=${encodeURIComponent(ringId)}` : '';
        const payload = ringId ? { ...body, ring: ringId } : body;
        const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/terrain-foundation${query}`, {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(say(data.i18n?.error, data.error) || t('Could not update the terrain foundation.'));
        return data;
      }

      async function keepCurrentTerrain(event, preserveWorld = false) {
        event?.preventDefault?.();
        const id = state.activeWorldId;
        const revision = String(state.activeWorldData?.active_revision || 'legacy');
        if (!id || state.isGenerating) return;
        if (!await context.requestConfirmation?.({title: t(preserveWorld ? 'Keep world features?' : 'Keep terrain only?'),
          description: preserveWorld
            ? t('Saved rivers, settlements, their names and IDs, generated and authored lore, and the complete numerical world are preserved. Rebuilds redraw maps and books from these records. Apply pending Sculpt edits first. To simulate changes later, choose World overview → Rebuild settings → Keep terrain only. A restore point is kept first.')
            : t('This switches to terrain-only preservation: rivers, settlements and generated lore may be re-simulated. The saved heights and coastline, including applied Sculpt edits, become the foundation for future rebuilds and version updates. Existing terrain edits are baked once. Climate, rivers and settlements are simulated again. A restore point is kept; restore it to remove baked terrain edits. Apply pending Sculpt edits first.'),
          confirmLabel: t('Keep and rebuild')})) return;
        if (!initialized) return;
        if (state.activeWorldId !== id || state.isGenerating
            || String(state.activeWorldData?.active_revision || 'legacy') !== revision) {
          context.announce?.('cancelled', t('Rebuild not started'),
            t('The active world or revision changed, or a build started. Review its rebuild settings and try again.'));
          return;
        }
        try {
          await foundationRequest(id, {action: 'keep', active_revision: revision, preserve_world: preserveWorld});
          context.holdWorldDrawing?.(id);
          context.followJob?.(id);
        } catch (error) { context.announce?.('failed', t('Could not keep terrain'), error.message); }
      }

      async function reviewPlateMap() {
        const file = node('terrain-foundation-file').files?.[0];
        if (!file) { node('terrain-foundation-status').textContent = t('Choose a plate map first.'); return; }
        clearPlateReview();
        const version = plateReviewVersion;
        node('terrain-foundation-status').textContent = t('Reading plate regions…');
        try {
          const uploader = globalThis.AtlasUploadStream;
          let payload;
          if (uploader?.uploadFile && typeof file.slice === 'function' && file.size > 0) {
            const uploaded = await uploader.uploadFile(file, {
              fetch: request,
              purpose: 'terrain_foundation',
              worldId: foundationWorld,
              onProgress: info => {
                if (version === plateReviewVersion) node('terrain-foundation-status').textContent = info.text;
              },
            });
            payload = {name: file.name, upload_id: uploaded.upload_id,
              format: node('terrain-foundation-format').value, active_revision: foundationRevision};
          } else {
            if (file.size > 18 * 1024 * 1024) throw new Error(t('Choose a plate map under 18 MB.'));
            const dataUrl = await new Promise((resolve, reject) => {
              const reader = new FileReader(); reader.onload = () => resolve(reader.result);
              reader.onerror = () => reject(new Error(t('Could not read this file.'))); reader.readAsDataURL(file);
            });
            payload = {name: file.name, data_url: dataUrl,
              format: node('terrain-foundation-format').value, active_revision: foundationRevision};
          }
          const data = await foundationRequest(foundationWorld, {...payload, action: 'inspect'});
          if (version !== plateReviewVersion) return;
          reviewedPlateMap = payload;
          node('terrain-foundation-preview').src = data.preview_data_url;
          node('terrain-foundation-preview').hidden = false;
          node('terrain-foundation-status').textContent = data.report.summary;
          node('terrain-foundation-apply').disabled = false;
        } catch (error) {
          if (version === plateReviewVersion) node('terrain-foundation-status').textContent = error.message;
        }
      }

      async function applyPlateMap() {
        if (!reviewedPlateMap || state.isGenerating || foundationWorld !== state.activeWorldId) return;
        node('terrain-foundation-apply').disabled = true;
        try {
          await foundationRequest(foundationWorld, {...reviewedPlateMap, action: 'apply'});
          node('terrain-foundation-dialog').close();
          context.holdWorldDrawing?.(foundationWorld);
          context.followJob?.(foundationWorld);
        } catch (error) {
          node('terrain-foundation-status').textContent = error.message;
          node('terrain-foundation-apply').disabled = false;
        }
      }

      // Handlers bind to the original controls inside each inert sheet. Mounting
      // moves those exact nodes, retaining their handlers and current values.
      const printControls = new Map();
      for (const sheet of doc.querySelectorAll?.('template[data-panel-markup="map-printing"]') || []) {
        for (const control of sheet.content?.querySelectorAll('[id]') || []) printControls.set(control.id, control);
      }

      function node(id) {
        return doc.getElementById?.(id) || printControls.get(id) || null;
      }

      function mountSheet(id) {
        const modal = node(id);
        const sheet = modal?.querySelector?.('template[data-panel-markup="map-printing"]');
        if (sheet) sheet.replaceWith(sheet.content);
        return modal;
      }

      function listen(target, type, handler, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler, options);
        listeners.push({ target, type, handler, options });
      }

      function explainExportChoices(menu) {
        if (!menu) return;
        for (const item of menu.querySelectorAll?.('a.export-item[id], button.export-item[id]') || []) {
          if (item.dataset.tip || item.title) continue;
          const note = item.querySelector('.export-item-note');
          const name = item.querySelector('.export-item-title')?.textContent.trim();
          const format = item.querySelector('.export-badge')?.textContent.trim();
          if (note) item.dataset.tip = t(note.dataset.i18n || note.textContent.trim());
          else if (name && format) item.dataset.tip = t('Export {name} from this world in {format} format.', {name, format});
        }
        for (const chip of menu.querySelectorAll?.('.export-chip[data-projection]') || []) {
          if (chip.dataset.tip || chip.title) continue;
          chip.dataset.tip = t('Save the current map as a PNG in the {projection} projection.', {projection: t(chip.dataset.i18n || chip.textContent.trim())});
        }
        for (const format of ['stl', 'obj', 'glb']) {
          const chip = node(`btn-dl-${format}`);
          if (chip) chip.dataset.tip = t('Save the terrain surface as a {format} model.', {format: format.toUpperCase()});
        }
        for (const report of ['tectonics', 'orbit', 'health']) {
          const chip = node(`btn-dl-${report}`);
          if (chip) chip.dataset.tip = t('Save the {name} report for this world as JSON.', {name: t(chip.dataset.i18n || chip.textContent.trim())});
        }
        // The task shortcuts launch the very same controls as All formats.
        for (const shortcut of menu.querySelectorAll?.('[data-export-format]') || []) {
          const action = node(shortcut.dataset.exportFormat);
          const tip = action?.dataset.tip || action?.title;
          if (tip) shortcut.dataset.tip = tip;
        }
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        context.setupMapCatalog?.();
        const menu = node('export-dropdown-menu');
        explainExportChoices(menu);
        guide = globalThis.AtlasExportGuide?.mount({
          doc, state, formatBytes, source:exportSource, tone:toneQuery, close:closeMenu,
          showHex: plan => showHexSetup(null,{plan}),
          openLarge: pixels => openWorldLargeMap(null,pixels),
          openLayout: ({width, height}) => {
            if (!showVectorSetup()) return;
            node('vector-map-size').value = 'custom';
            node('vector-map-page-unit').value = 'mm';
            node('vector-map-page-width').value = String(width);
            node('vector-map-page-height').value = String(height);
            renderVectorSetup();
          },
          currentPreview: () => context.viewPicture?.preview?.({grey:Boolean(toneQuery())}),
        });
        for (const fold of menu?.querySelectorAll?.('details[name="export-intent"]') || []) {
          listen(fold, 'toggle', () => {
            fold.querySelector('summary').setAttribute('aria-expanded', String(fold.open));
            if (!menuOpen()) return;
            if (fold.open) {
              const image = fold.querySelector('.export-intent-preview');
              if (image && !fold.querySelector('#export-intent-table')) {
                const view = state.mapCatalog?.find(row => row.id === (fold.dataset.previewView || state.activeLayer));
                const src = globalThis.AtlasMapCatalog?.thumbnailUrl?.(state.activeWorldId, view)
                  || node('active-map-img')?.currentSrc;
                image.hidden = !src;
                if (src) image.src = src;
              }
              guide?.show(fold);
            }
            placeMenu(); shadeMenu();
          });
        }

        listen(node('btn-dl-rebuild-map'), 'click', event => {
          event.preventDefault();
          const id = requireWorld(t('Rebuild map needs a saved world'), t('Open a saved world first.'));
          if (id) {
            const query = ringQuery('&');
            exportWork('the rebuild map', () => openExternal(`/api/worlds/${id}/export/heightmap?format=rebuild${query}`, '_blank'));
          }
        });
        listen(node('btn-keep-current-terrain'), 'click', keepCurrentTerrain);
        listen(node('btn-keep-current-world'), 'click', event => keepCurrentTerrain(event, true));
        listen(node('btn-apply-plate-map'), 'click', event => {
          event.preventDefault();
          if (!state.activeWorldId || state.isGenerating) return;
          foundationWorld = state.activeWorldId;
          foundationRevision = String(state.activeWorldData?.active_revision || 'legacy');
          node('terrain-foundation-file').value = '';
          clearPlateReview();
          node('terrain-foundation-dialog').showModal();
        });
        listen(node('terrain-foundation-close'), 'click', () => node('terrain-foundation-dialog').close());
        listen(node('terrain-foundation-file'), 'change', clearPlateReview);
        listen(node('terrain-foundation-format'), 'change', clearPlateReview);
        listen(node('terrain-foundation-review'), 'click', reviewPlateMap);
        listen(node('terrain-foundation-apply'), 'click', applyPlateMap);
        listen(node('btn-export-dropdown'), 'click', toggleMenu);
        listen(node('btn-export-dropdown'), 'keydown', onButtonKey);
        listen(node('export-dropdown-menu'), 'keydown', onMenuKey);
        listen(menuScroller(), 'scroll', shadeMenu);
        listen(doc, 'click', closeMenu);
        listen(doc, 'keydown', onDocumentKey);
        listen(node('btn-dl-vector-map'), 'click', showVectorSetup);
        listen(node('btn-dl-sea-chart'), 'click', showSeaChartSetup);
        listen(node('vector-map-style'), 'change', applyVectorLook);
        for (const id of ['vector-map-format', 'vector-map-land', 'vector-map-realm-palette', 'vector-map-size', 'vector-map-layers',
          'vector-map-themes', 'vector-map-wind-season', 'vector-map-edges', 'vector-map-colour',
          'vector-map-page-unit', 'vector-map-poster-inset']) {
          listen(node(id), 'change', renderVectorSetup);
        }
        for (const id of ['vector-map-page-width', 'vector-map-page-height']) {
          listen(node(id), 'input', renderVectorSetup);
        }
        listen(node('vector-preview-button'), 'click', previewVector);
        listen(node('btn-vector-map-export'), 'click', startVectorDownload);
        listen(node('btn-vector-map-defaults'), 'click', saveVectorDefaults);
        listen(node('btn-vector-map-close'), 'click', closeVectorSetup);
        listen(node('btn-vector-map-cancel'), 'click', closeVectorSetup);
        listen(node('btn-dl-stretched'), 'click', event =>
          exportProjection(event, 'equirectangular'));
        listen(node('btn-dl-mercator'), 'click', exportMercator);
        listen(node('btn-dl-mercator-shown'), 'click', saveOnScreen);
        listen(node('btn-dl-equal-earth'), 'click', event =>
          exportProjection(event, 'equal-earth'));
        listen(node('btn-dl-mollweide'), 'click', event =>
          exportProjection(event, 'mollweide'));
        listen(node('btn-dl-robinson'), 'click', event =>
          exportProjection(event, 'robinson'));
        for (const id of ['orthographic', 'winkel-tripel', 'sinusoidal', 'goode-homolosine']) {
          listen(node(`btn-dl-${id}`), 'click', event => exportProjection(event, id));
        }
        listen(node('btn-dl-gott'), 'click', event =>
          exportProjection(event, 'gott'));
        listen(node('btn-dl-cahill'), 'click', event =>
          exportProjection(event, 'cahill'));
        listen(node('btn-dl-waterman'), 'click', event =>
          exportProjection(event, 'waterman'));
        listen(node('btn-dl-icosahedron'), 'click', event =>
          exportProjection(event, 'icosahedron'));
        listen(node('btn-dl-polyhedral-map'), 'click', showPolyhedralSetup);
        listen(node('btn-dl-large-map'), 'click', openWorldLargeMap);
        listen(node('btn-dl-planet-turntable'), 'click', openTurntable);
        for (const id of ['polyhedral-map-format', 'polyhedral-map-land', 'polyhedral-map-hexes',
          'polyhedral-map-orientation', 'polyhedral-map-bands']) {
          listen(node(id), 'change', renderPolyhedralSetup);
        }
        listen(node('btn-polyhedral-map-export'), 'click', startPolyhedralDownload);
        listen(node('btn-dl-globe-gores'), 'click', showGoreSetup);
        for (const id of ['globe-gores-format', 'globe-gores-count', 'globe-gores-paper', 'globe-gores-orientation',
          'globe-gores-fit', 'globe-gores-source', 'globe-gores-caps']) {
          listen(node(id), 'change', renderGoreSetup);
        }
        listen(node('btn-globe-gores-export'), 'click', startGoreDownload);
        listen(node('btn-dl-schematic-map'), 'click', showSchematicSetup);
        for (const id of ['schematic-map-format', 'schematic-map-network', 'schematic-map-scope',
          'schematic-map-stations', 'schematic-map-pace', 'schematic-map-size']) {
          listen(node(id), 'change', renderSchematicSetup);
        }
        listen(node('btn-schematic-map-export'), 'click', startSchematicDownload);
        listen(node('btn-schematic-map-close'), 'click', closeSchematicSetup);
        listen(node('btn-schematic-map-cancel'), 'click', closeSchematicSetup);
        listen(node('btn-globe-gores-close'), 'click', closeGoreSetup);
        listen(node('btn-globe-gores-cancel'), 'click', closeGoreSetup);
        listen(node('btn-polyhedral-map-close'), 'click', closePolyhedralSetup);
        listen(node('btn-polyhedral-map-cancel'), 'click', closePolyhedralSetup);
        listen(node('btn-dl-greyscale'), 'click', toggleGreyscale);
        listen(node('btn-dl-view-svg'), 'click', exportViewSvg);
        listen(node('btn-dl-heightmap-16'), 'click', event => exportHeightmap(event, 16));
        listen(node('btn-dl-heightmap-8'), 'click', event => exportHeightmap(event, 8));
        listen(node('btn-dl-heightmap-bed'), 'click', event => exportHeightmap(event, 16, 'bed'));
        listen(node('btn-dl-layer-zip'), 'click', showLayerExport);
        listen(node('btn-dl-seasonal-plates'), 'click', openSeasonalPlates);
        const layerDialog = node('import-export-page');
        listen(layerDialog, 'close', () => {
          const back = layerDialog?.dataset?.returnFocus;
          (back && node(back) || node('btn-export-dropdown'))?.focus?.();
        });
        listen(node('export-layers-close'), 'click', () => layerDialog.close());
        for (const preset of layerDialog?.querySelectorAll('[data-layer-preset]') || []) {
          listen(preset, 'click', () => applyLayerPreset(preset.dataset.layerPreset));
        }
        listen(node('export-layers-form'), 'change', syncLayerExport);
        listen(layerDialog, 'change', syncLayerExport);
        listen(node('export-layers-form'), 'submit', downloadLayers);
        listen(doc, 'click', event => {
          const opener = event.target?.closest?.('[data-open-import-export]');
          if (!opener) return;
          event.preventDefault();
          if (!requireWorld(t('Open a saved world first.'),
            t('Open or generate a saved world before exporting its terrain.'))) return;
          closeMenu();
          if (doc.querySelectorAll) {
            for (const other of doc.querySelectorAll('dialog[open]')) other.close();
          }
          const ticks = (opener.getAttribute('data-open-import-export') || '').split(/\s+/).filter(Boolean);
          globalThis.AtlasImportExport?.open?.({
            ticks, clearLayers: true, returnFocus: opener.id || '',
          });
        });
        globalThis.AtlasImportExportDestination = openTransferDestination;
        globalThis.AtlasImportExportNeedsGlobe = (id, body) => {
          if (!SHEET_EXCLUSIONS.has(id)) return false;
          const system = state.activeWorldData?.ring_system;
          return body && system ? body !== system.planet?.id : Boolean(state.activeWorldData?.flat_world);
        };
        globalThis.AtlasImportExportWorld = () => state.activeWorldId || '';
        globalThis.AtlasImportExportRingSystem = () => state.activeWorldData?.ring_system || null;
        listen(node('btn-dl-tectonics'), 'click', downloadTectonics);
        listen(node('btn-dl-orbit'), 'click', downloadOrbit);
        listen(node('btn-dl-health'), 'click', downloadHealth);
        listen(node('btn-download-map-provenance'), 'click',
          downloadMapProvenance);
        listen(node('btn-dl-svg'), 'click', exportSvg);
        listen(node('btn-dl-ring-system-sheet'), 'click', exportRingSystemSheet);
        listen(node('btn-dl-geojson'), 'click', exportGeoJson);
        listen(node('btn-dl-geojson-rivers'), 'click', event => exportGeoJson(event, 'rivers'));
        listen(node('btn-dl-geojson-outline'), 'click', event => exportGeoJson(event, 'outline'));
        listen(node('btn-dl-kml'), 'click', exportKml);
        listen(node('btn-dl-gpkg'), 'click', exportGeoPackage);
        listen(node('btn-dl-interactive'), 'click', exportInteractive);
        listen(node('btn-dl-world-bible'), 'click', openWorldBible);
        listen(node('world-bible-close'), 'click', () => node('world-bible-dialog')?.close());
        listen(node('world-bible-form'), 'submit', exportWorldBible);
        listen(node('world-bible-contents'), 'toggle', previewBible);
        listen(node('world-bible-players'), 'change', previewBible);
        listen(node('btn-dl-offline-web-map'), 'click', event => exportOfflineMap(event, false));
        listen(node('btn-dl-player-web-map'), 'click', event => exportOfflineMap(event, true));
        listen(node('btn-dl-foundry-module'), 'click', exportFoundryModule);
        listen(node('btn-dl-treasure-map'), 'click', showTreasureSetup);
        listen(node('btn-dl-props'), 'click', event => showPropsStudio(event, 'broadsheet'));
        listen(node('btn-dl-gm-screen'), 'click', event => showPropsStudio(event, 'gm_screen'));
        listen(node('btn-dl-standees'), 'click', event => showPropsStudio(event, 'standees'));
        listen(node('btn-dl-mbtiles'), 'click', exportTiles);
        listen(node('btn-dl-xyz-tiles'), 'click', exportTileFolders);
        listen(node('btn-dl-map-pack'), 'click', exportMapPack);
        listen(node('btn-dl-stl'), 'click', event => exportTerrainMesh(event, 'stl'));
        listen(node('btn-dl-obj'), 'click', event => exportTerrainMesh(event, 'obj'));
        listen(node('btn-dl-glb'), 'click', event => exportTerrainMesh(event, 'glb'));
        listen(node('btn-dl-print-stl'), 'click', showPrintSetup);
        listen(node('btn-dl-hexcrawl'), 'click', showHexSetup);
        for (const id of ['hexcrawl-size', 'hexcrawl-region', 'hexcrawl-format', 'hexcrawl-pixels',
          'hexcrawl-stamps', 'hexcrawl-names', 'hexcrawl-numbers', 'hexcrawl-borders', 'hexcrawl-compass',
          'hexcrawl-pins', 'hexcrawl-pin-names', 'hexcrawl-players', 'hexcrawl-vtt-map', 'hexcrawl-world-material', 'hexcrawl-vtt-pins',
          'hexcrawl-grid', 'hexcrawl-numbering', 'hexcrawl-nest', 'hexcrawl-poster-scale']) {
          listen(node(id), 'input', renderHexPlan);
          listen(node(id), 'change', renderHexPlan);
        }
        listen(node('btn-hexcrawl-export'), 'click', startHexDownload);
        listen(node('btn-hexcrawl-key-save'), 'click', saveHexKey);
        listen(node('btn-hexcrawl-key-undo'), 'click', undoHexKey);
        listen(node('btn-hexcrawl-key-clear'), 'click', clearHexKey);
        listen(node('btn-hexcrawl-key-pdf'), 'click', event => printHexKey(event, false));
        listen(node('btn-hexcrawl-key-players-pdf'), 'click', event => printHexKey(event, true));
        listen(node('hexcrawl-key-hex'), 'change', loadHexKey);
        listen(node('hexcrawl-key'), 'toggle', loadHexKey);
        listen(node('hexcrawl-key-colour-on'), 'change', syncHexColourControl);
        listen(node('hexcrawl-preview'), 'click', onHexPreviewClick);
        listen(node('btn-hexcrawl-close'), 'click', closeHexSetup);
        listen(node('btn-hexcrawl-cancel'), 'click', closeHexSetup);
        for (const id of ['print-stl-width', 'print-stl-relief', 'print-stl-base', 'print-stl-sea',
          'print-stl-detail', 'print-stl-shape', 'print-stl-format', 'print-stl-diameter',
          'print-stl-exaggeration', 'print-stl-body', 'print-stl-wall', 'print-stl-stand',
          'print-stl-drain', 'print-stl-split']) {
          listen(node(id), 'input', renderPrintPlan);
          listen(node(id), 'change', renderPrintPlan);
        }
        listen(node('btn-print-stl-export'), 'click', startPrintDownload);
        listen(node('btn-print-stl-close'), 'click', closePrintSetup);
        listen(node('btn-print-stl-cancel'), 'click', closePrintSetup);
        listen(node('btn-dl-atlas-pdf-quick'), 'click', exportPdfAtlasQuick);
        listen(node('btn-dl-atlas-pdf'), 'click', exportPdfAtlas);
        listen(node('atlas-pdf-page'), 'change', loadPdfPlan);
        listen(node('atlas-pdf-labels'), 'change', loadPdfPlan);
        listen(node('atlas-pdf-edges'), 'change', loadPdfPlan);
        listen(node('atlas-pdf-colour'), 'change', loadPdfPlan);
        listen(node('atlas-pdf-older'), 'change', loadPdfPlan);
        listen(node('atlas-pdf-example-page'), 'change', drawPdfPage);
        listen(node('btn-atlas-pdf-review'), 'click', loadPdfPlan);
        listen(node('btn-atlas-pdf-refresh'), 'click', () => startConfiguredPdf(null, true));
        listen(node('btn-atlas-pdf-stop'), 'click', stopPdfExport);
        listen(node('btn-atlas-pdf-export'), 'click', startConfiguredPdf);
        listen(node('btn-atlas-pdf-close'), 'click', closePdfSetup);
        listen(node('btn-atlas-pdf-cancel'), 'click', closePdfSetup);
        listen(node('btn-dl-vector-zip'), 'click', exportVectorBundle);
        listen(node('btn-dl-scientific-zip'), 'click', exportScientificBundle);
        listen(node('btn-dl-terrain-kit'), 'click', exportTerrainKit);
        listen(node('btn-dl-project-backup'), 'click', exportProjectBackup);
        // The Library's Import project backup control is bound once, at
        // startup (app-startup.js), so a backup can be chosen before this
        // module loads; it hands the chosen file to importProjectBackup.
        return controller;
      }

      function dispose() {
        clearVectorPreview();
        if (!initialized) return;
        initialized = false;
        operationVersion += 1;
        pdfPlanVersion += 1;
        pdfExportVersion += 1;
        clearPdfTimer();
        for (const entry of listeners.splice(0).reverse()) {
          entry.target.removeEventListener?.(
            entry.type, entry.handler, entry.options);
        }
        closeMenu();
        resetImportControl();
      }

      function announce(kind, title, detail, recovery = '') {
        return context.announce?.(kind, title, detail, recovery);
      }

      function requireWorld(title, detail) {
        if (state.activeWorldId) return state.activeWorldId;
        announce('unavailable', title, detail);
        return null;
      }

      function sheetWorld() {
        return Boolean(state.activeWorldData?.flat_world || globalThis.AtlasFlatSheet);
      }

      /* A projection, globe gores and the polyhedral sheet unroll a globe
         (world/globe_only.py); a disc and a flat surface have none to unroll.
         Says so and answers true on such a world. */
      function hasNoGlobe(title) {
        const disc = globalThis.AtlasContinentMaps?.instance?.disc?.();
        if (!state.activeWorldId || !(disc || sheetWorld())) return false;
        announce('unavailable', title, disc
          ? t('A disc is flat, so it has no globe to unroll. Its Large map holds the whole disc and its Edge.')
          : t('This world is a flat surface, so it has no globe to unroll. Its Large map and its heightmap hold the whole surface.'));
        return true;
      }

      function syncSheetExports(menu) {
        const flat = sheetWorld();
        const turn = node('btn-dl-planet-turntable');
        if (turn) turn.hidden = flat;
        for (const shortcut of menu.querySelectorAll?.('[data-export-format="btn-dl-planet-turntable"]') || []) {
          shortcut.hidden = flat;
        }
        const tip = flat ? t('Save only the terrain. Importing it simulates a new world. Use Project backup to keep this world.')
          : t('Download saved terrain, edits, rivers, settlements and lore to recreate this world through Import a map.');
        for (const item of menu.querySelectorAll?.('#btn-dl-rebuild-map, [data-export-format="btn-dl-rebuild-map"]') || []) {
          item.dataset.tip = tip;
          const title = item.querySelector('.export-item-title');
          if (title) {
            title.dataset.i18n = flat ? 'Rebuild map (terrain only)' : 'Rebuild map';
            title.textContent = t(title.dataset.i18n);
          }
        }
      }

      function toggleMenu(event) {
        event?.stopPropagation?.();
        const menu = node('export-dropdown-menu');
        const button = node('btn-export-dropdown');
        if (!menu?.classList) return;
        const opening = menu.classList.contains('hidden');
        if (opening) {
          syncSheetExports(menu);
          for (const fold of menu.querySelectorAll?.('details[name="export-intent"][open]') || []) fold.open = false;
          offerViewSvg();
          offerIceBed();
          for (const [id, sheetNote, worldNote] of [
            ['export-intent-table-note', 'Hex maps and Foundry modules.',
              'Hex maps and modules for Foundry, Fantasy Grounds, Owlbear Rodeo and Roll20.'],
            ['export-intent-share-note', 'Export seasonal plates', 'A website, a book or a turning globe to show others.'],
          ]) {
            const note = node(id);
            if (!note) continue;
            const key = state.activeWorldData?.flat_world ? sheetNote : worldNote;
            note.dataset.i18n = key;
            note.textContent = t(key);
          }
          guide?.reset();
          markCurrentProjection();
        }
        menu.classList[opening ? 'remove' : 'add']('hidden');
        button?.setAttribute?.('aria-expanded', String(opening));
        // A click from the keyboard (Enter or Space on the button) has no
        // pointer detail; it moves focus into the menu so arrows work.
        if (opening) afterOpen(event?.detail === 0 ? 'first' : null);
      }

      /* A click inside the menu that is not on a format (a heading, the
         gap between sections) leaves it open; a format, or anywhere else,
         closes it. */
      function closeMenu(event) {
        const target = event?.target;
        if (target?.closest?.('[data-export-fold]')) return;
        if (target?.closest?.('#export-dropdown-menu')
            && !target.closest('[role="menuitem"], [data-capability-task]')) return;
        node('export-dropdown-menu')?.classList?.add('hidden');
        node('btn-export-dropdown')?.setAttribute?.('aria-expanded', 'false');
      }

      function menuScroller() {
        return node('export-dropdown-menu')?.querySelector?.('.export-menu-scroll') || null;
      }

      function menuItems(menu = node('export-dropdown-menu')) {
        // The collapsed All formats sheet can keep layout boxes for every
        // download. Its nested menus have their own arrow-key traversal.
        return [...(menu?.querySelectorAll?.('[role="menuitem"]') || [])]
          .filter(item => item.closest('[role="menu"]') === menu
            && !item.hidden && item.getClientRects().length && item.checkVisibility?.() !== false);
      }

      /* The menu says when it holds more than it shows: a fade and a line
         at whichever edge has more beyond it, gone at the end. */
      function shadeMenu() {
        const menu = node('export-dropdown-menu');
        const scroller = menuScroller();
        if (!menu?.classList || !scroller) return;
        const below = scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop;
        menu.classList.toggle('can-scroll-up', scroller.scrollTop > 2);
        menu.classList.toggle('can-scroll-down', below > 2);
      }

      /* Kept inside the window and clear of the section bar: the menu is
         wider than the button it hangs from, and the button moves with the
         dock. What does not fit scrolls inside the card. */
      function placeMenu() {
        const menu = node('export-dropdown-menu');
        if (!menu?.getBoundingClientRect || !menu.style) return;
        menu.style.translate = '';
        menu.style.maxHeight = '';
        let rect = menu.getBoundingClientRect();
        const width = doc.documentElement?.clientWidth || 0;
        const height = doc.documentElement?.clientHeight || 0;
        if (!width || !rect.width) return;
        // The section bar, and the World/Maps pill where it sits over the
        // menu's columns (narrow windows), are the ceiling.
        let ceiling = 8;
        for (const selector of ['.context-nav-row', '#world-task-rail']) {
          const box = doc.querySelector?.(selector)?.getBoundingClientRect?.();
          if (!box?.height || box.right <= rect.left || box.left >= rect.right) continue;
          ceiling = Math.max(ceiling, box.bottom + 8);
        }
        if (rect.top < ceiling) {
          menu.style.maxHeight = `${Math.max(200, Math.floor(rect.bottom - ceiling))}px`;
        } else if (height && rect.bottom > height - 8) {
          menu.style.maxHeight = `${Math.max(200, Math.floor(height - 8 - rect.top))}px`;
        }
        rect = menu.getBoundingClientRect();
        let shift = 0;
        if (rect.right > width - 8) shift = width - 8 - rect.right;
        if (rect.left + shift < 8) shift = 8 - rect.left;
        if (shift) menu.style.translate = `${Math.round(shift)}px 0`;
      }

      function afterOpen(focusItem) {
        placeMenu();
        const scroller = menuScroller();
        if (scroller) scroller.scrollTop = 0;
        shadeMenu();
        if (focusItem) {
          // The dock places the cards after the click. Move focus once
          // they are in place, before the first paint.
          requestAnimationFrame(() => {
            if (!menuOpen() || doc.activeElement !== node('btn-export-dropdown')) return;
            const items = menuItems();
            (focusItem === 'last' ? items.at(-1) : items[0])?.focus();
          });
        }
      }

      function menuOpen() {
        const menu = node('export-dropdown-menu');
        return Boolean(menu?.classList && !menu.classList.contains('hidden'));
      }

      /* Arrow keys on the closed button open the menu at its first or last
         format, as a menu button does. */
      function onButtonKey(event) {
        if (!['ArrowDown', 'ArrowUp'].includes(event?.key)) return;
        event.preventDefault?.();
        if (!menuOpen()) toggleMenu({ stopPropagation() {}, detail: 1 });
        afterOpen(event.key === 'ArrowUp' ? 'last' : 'first');
      }

      function onMenuKey(event) {
        // Inside a sheet only the download menus take arrow keys. Let
        // selects, text fields and the other controls keep their own keys.
        const menu = event.target.closest('[role="menu"]');
        if (!menu) return;
        const items = menuItems(menu);
        if (!items.length) return;
        const index = items.indexOf(doc.activeElement);
        const move = to => {
          event.preventDefault?.();
          items[(to + items.length) % items.length]?.focus?.();
        };
        switch (event.key) {
          case 'ArrowDown': case 'ArrowRight': move(index + 1); break;
          case 'ArrowUp': case 'ArrowLeft': move(index < 0 ? items.length - 1 : index - 1); break;
          case 'Home': move(0); break;
          case 'End': move(items.length - 1); break;
          case ' ':
            if (index >= 0) { event.preventDefault?.(); items[index].click?.(); }
            break;
          default: break;
        }
      }

      /* Escape closes the menu and gives focus back to the Export button.
         The vector setup is a modal; modal-focus.js closes it on Escape. */
      function onDocumentKey(event) {
        if (event?.key !== 'Escape' || event.defaultPrevented) return;
        if (!menuOpen()) return;
        event.preventDefault?.();
        closeMenu();
        node('btn-export-dropdown')?.focus?.();
      }

      /* The menu closes as soon as a format is chosen, so the Export button
         is what stays on screen to say the file is being made. The download
         helper shows its own "Preparing your export…" notice for the first
         seconds; the held notice takes over once that one has gone. */
      /* The name the server gave an attachment (its Content-Disposition,
         the world's export stem: world/world_ids.py export_stem), so a file
         fetched here is named as the same file opened from its address is;
         ``fallback`` when it gave none. */
      function attachmentName(response, fallback) {
        const disposition = response?.headers?.get?.('Content-Disposition') || '';
        const extended = /(?:^|;)\s*filename\*=UTF-8''([^;]+)/i.exec(disposition);
        if (extended) {
          try { return decodeURIComponent(extended[1].trim()); } catch (_) { /* damaged: the plain name */ }
        }
        const named = /(?:^|;)\s*filename="([^"]+)"/i.exec(disposition);
        return named ? named[1] : fallback;
      }

      function exportWork(what, task) {
        return trackWork(task, {
          control: node('btn-export-dropdown'),
          working: 'Exporting…',
          notice: {
            after: 8000,
            title: t('Still exporting {what}', { what: t(what) }),
            detail: 'A large world takes a while to write. The file saves as soon as it is ready; you can keep working.',
          },
        });
      }

      /* What a projected export draws: a saved sheet (relief, biomes, the
         cartographic styles), or a map drawn on request with the choices on
         screen -- the species, the property, the classes and overlays shown.
         Null when the open map is neither. The choices go as the same query
         the map itself was drawn with, less where it is viewed from. */
      const VIEWING_PARAMETERS = new Set(['projection', 'centre_lon', 'caption',
        'world_revision', 'appearance', 'appearance_revision', 'view', 'scale', 'key']);
      function exportSource() {
        const selected = state.activeLayer || 'relief';
        if (selected === 'relief' || selected === 'biomes' || selected.startsWith('style_')) {
          return { selected, choices: '' };
        }
        const view = context.currentMapView?.();
        const address = view?.dynamic && view.id === selected ? context.mapViewUrl?.(view) : null;
        if (!address) return null;
        const params = new (context.URLSearchParams || URLSearchParams)(String(address).split('?')[1] || '');
        const kept = [...params.entries()].filter(([name]) => !VIEWING_PARAMETERS.has(name));
        const choices = kept.map(([name, value]) =>
          `&${encodeURIComponent(name)}=${encodeURIComponent(value)}`).join('');
        return { selected, choices };
      }

      /* The Web Mercator square, to 85°: the sheet web maps and tiles use.
         The Mercator on screen is a 3:2 sheet cut at 76°; Mercator (as
         shown) saves that one. */
      function exportMercator(event) {
        event?.preventDefault?.();
        if (hasNoGlobe(t('Mercator'))) return;
        const worldId = requireWorld(
          t('Mercator export needs a saved world'),
          t('Open or generate a committed world before exporting it.'));
        if (!worldId) return;
        const source = exportSource();
        if (!source) {
          announce(
            'unavailable', 'This map cannot be exported to Mercator',
            'Mercator export is available for Relief, Biomes, the cartographic styles and the maps drawn on request.',
            'Choose a supported map view, then export again.');
          return;
        }
        const { selected, choices } = source;
        exportWork('the Mercator map', () => openExternal(
          `/api/worlds/${worldId}/export/mercator?source=${encodeURIComponent(selected)}${choices}${toneQuery()}`,
          '_blank'));
      }

      /* The map as it is on screen (map-view-picture.js), when the open map
         is a whole-world sheet; null otherwise. */
      function onScreen(projection) {
        const described = context.viewPicture?.describe?.() || null;
        const lens = vectorLens();
        return described && (!projection || described.projection === projection
          || (lens?.isAtlasProjection?.(projection) && lens.base(described.projection) === projection))
          ? described : null;
      }

      /* The chip for the projection on screen saves the map as shown: the
         3:2 Mercator, the turn, the look and filters, the grid while it is
         on. The Greyscale toggle still applies. */
      function saveOnScreen(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('Saving the map needs a saved world'),
          t('Open or generate a committed world before saving its map.'));
        if (!worldId) return null;
        if (!onScreen()) {
          announce(
            'unavailable', 'There is no world map on screen to save',
            'Choose one of this world’s maps, then save it.');
          return null;
        }
        closeMenu();
        const grey = Boolean(toneQuery());
        return exportWork('the map as shown', async () => {
          try {
            const saved = await context.viewPicture.save({ grey });
            announce('completed', t('Saved {name}', { name: saved.name }),
              'It is in your Downloads folder, or wherever your system saves downloads.');
            return saved;
          } catch (error) {
            const notice = announce('failed', 'Could not save the map as shown', error?.message || String(error),
              'Try again; if it keeps failing, report it from Help.');
            if (notice?.firstElementChild) {
              const retry = doc.createElement('button');
              retry.type = 'button';
              retry.className = 'btn btn-ghost btn-sm';
              retry.textContent = t('Retry');
              retry.dataset.tip = t('Save the map exactly as it is shown on screen.');
              retry.onclick = () => {
                notice.remove();
                if (worldId === state.activeWorldId) saveOnScreen();
              };
              notice.firstElementChild.append(retry);
            }
            return null;
          }
        });
      }

      /* The projection on screen, marked among the pictures' projections;
         its chip says it saves the map as shown. Mercator on screen is the
         3:2 sheet, offered as its own chip beside the square Web Mercator. */
      function markCurrentProjection() {
        const current = state.mapPresentation?.projection || '';
        const shown = node('btn-dl-mercator-shown');
        shown?.classList?.toggle?.('hidden', !(current === 'mercator' && onScreen('mercator')));
        for (const chip of doc.querySelectorAll?.('#export-dropdown-menu [data-projection]') || []) {
          const on = Boolean(current) && chip.dataset?.projection === current;
          chip.classList?.toggle?.('is-current', on);
          if (on) chip.setAttribute('aria-current', 'true');
          else chip.removeAttribute?.('aria-current');
          // The chip's own words come back when it is no longer on screen.
          const dataset = chip.dataset || {};
          if (!('plainLabel' in dataset)) {
            dataset.plainLabel = chip.getAttribute('aria-label') || '';
            dataset.plainTip = chip.getAttribute('data-tip') || '';
          }
          const asShown = on ? onScreen(current)?.label || '' : '';
          const restore = (name, plain) => (plain ? chip.setAttribute(name, plain) : chip.removeAttribute?.(name));
          if (asShown) {
            chip.setAttribute('aria-label', asShown);
            // The name carries the "as shown" detail; the tip says what
            // clicking the chip saves, rather than repeating its name.
            chip.setAttribute('data-tip', t('Save the map exactly as it is shown on screen.'));
          } else {
            restore('aria-label', dataset.plainLabel);
            restore('data-tip', dataset.plainTip);
          }
        }
      }

      function exportProjection(event, projection) {
        event?.preventDefault?.();
        if (state.activeWorldId && onScreen(projection)) return saveOnScreen(event);
        const labels = {
          equirectangular:'Stretched',
          'equal-earth':'Equal Earth', mollweide:'Mollweide', robinson:'Robinson',
          orthographic:'Orthographic', 'winkel-tripel':'Winkel tripel',
          sinusoidal:'Sinusoidal', 'goode-homolosine':'Interrupted Goode homolosine',
          gott:'Gott double disk', cahill:'Cahill butterfly', waterman:'Waterman butterfly',
          icosahedron:'Polyhedral',
        };
        const label = t(labels[projection] || 'Projection');
        if (hasNoGlobe(label)) return;
        const worldId = requireWorld(
          t('{label} export needs a saved world', { label }),
          t('Open or generate a committed world before exporting it.'));
        if (!worldId) return;
        const source = exportSource();
        if (!source) {
          announce(
            'unavailable', t('This map cannot be exported to {label}', { label }),
            'Projection export is available for Relief, Biomes, the cartographic styles and the maps drawn on request.',
            'Choose a supported map view, then export again.');
          return;
        }
        const { selected, choices } = source;
        exportWork(t('the {label} map', { label }), () => openExternal(
          `/api/worlds/${worldId}/export/projection?projection=${projection}&source=${encodeURIComponent(selected)}${choices}${toneQuery()}`,
          '_blank'));
      }

      /* Greyscale: the picture export as plain luminance. A toggle, so the
         menu stays open for the projection that follows. */
      function toggleGreyscale(event) {
        event?.preventDefault?.();
        const chip = node('btn-dl-greyscale');
        if (!chip) return;
        chip.setAttribute('aria-checked', String(chip.getAttribute('aria-checked') !== 'true'));
      }

      function toneQuery() {
        return node('btn-dl-greyscale')?.getAttribute?.('aria-checked') === 'true' ? '&tone=grey' : '';
      }

      /* The vector layer that draws the open map, if one does; mirrored from
         world/vector_map.py LAYERS. */
      const VECTOR_FOR_VIEW = {
        bedrock: { layer: 'geology' }, geological_survey: { layer: 'geology' },
        soils: { layer: 'soils' }, soil_properties: { layer: 'soils' },
        koppen: { layer: 'climate' }, resources: { layer: 'resources' },
        floodplain_exposure: { layer: 'floodplains' }, currents: { layer: 'currents' },
        wind_midwinter: { layer: 'winds', season: 'midwinter' },
        wind_spring: { layer: 'winds', season: 'spring' },
        wind_midsummer: { layer: 'winds', season: 'midsummer' },
        wind_autumn: { layer: 'winds', season: 'autumn' },
        biomes: { land: 'biomes' }, realms: { layer: 'realm-fills' },
      };

      function viewVector() {
        return VECTOR_FOR_VIEW[state.activeLayer || 'relief'] || null;
      }

      function offerViewSvg() {
        node('btn-dl-view-svg')?.classList?.toggle('hidden', !viewVector());
      }

      /* The bed under the ice is the heightmap itself on a world without
         ice sheets, so its chip shows only where some ground lies under one. */
      function offerIceBed() {
        const iceKm2 = Number(state.activeWorldData?.summary?.planet?.ice_sheet_area_km2);
        node('btn-dl-heightmap-bed')?.classList?.toggle('hidden', !(iceKm2 > 0));
      }

      function exportViewSvg(event) {
        event?.preventDefault?.();
        const match = viewVector();
        if (!showVectorSetup(event)) return;
        if (match?.layer) {
          const box = doc.querySelector?.(`input[name="vector-map-layer"][value="${match.layer}"]`);
          if (box) box.checked = true;
        }
        const season = node('vector-map-wind-season');
        if (match?.season && season) season.value = match.season;
        const land = node('vector-map-land');
        if (match?.land && land) land.value = match.land;
        renderVectorSetup();
      }

      /* The heights are the top of any ice sheet; `bed` asks for the ground
         under the ice instead (world/heightmap.py). */
      function exportHeightmap(event, bits, ground = '') {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('Heightmap export needs a saved world'),
          t('Open or generate a committed world before exporting it.'));
        if (!worldId) return;
        const under = ground === 'bed' ? '&ground=bed' : '';
        const body = ringQuery('&');
        exportWork('the heightmap', () => openExternal(
          `/api/worlds/${worldId}/export/heightmap?bits=${bits === 8 ? 8 : 16}${under}${body}`, '_blank'));
      }

      function layerChoices() {
        const form = node('export-layers-form');
        return form?.querySelectorAll ? [...form.querySelectorAll('input[name="layer"]')] : [];
      }

      function kindChoices() {
        const host = node('import-export-page');
        return host?.querySelectorAll ? [...host.querySelectorAll('input[data-kind]')] : [];
      }

      function applyLayerPreset(preset) {
        const layers = LAYER_PRESETS[preset];
        for (const input of layerChoices()) input.checked = preset === 'files' || layers.includes(input.value);
        syncLayerExport();
      }

      function syncLayerExport() {
        const choices = layerChoices();
        const dialog = node('import-export-page');
        for (const button of dialog?.querySelectorAll?.('[data-layer-preset]') || []) {
          const preset = button.dataset.layerPreset;
          button.dataset.tip = t('Select the suggested map layers for {name}.', {name: button.textContent.trim()});
          const layers = LAYER_PRESETS[preset];
          const matches = choices.every(input => input.checked === (preset === 'files' || layers.includes(input.value)));
          button.setAttribute('aria-pressed', String(matches));
        }
        const download = node('export-layers-download');
        if (download) download.disabled = !choices.some(input => input.checked)
          && !kindChoices().some(input => input.checked);
      }

      async function openTransferDestination(destination) {
        try {
          await context.openTransferDestination(destination);
        } catch (error) {
          if (error.name !== 'AbortError') announce('unavailable', t('Import and export'), error.message);
        }
      }

      function showLayerExport(event) {
        event.preventDefault();
        if (!requireWorld(t('This world has no saved terrain to export'),
          t('Open or generate a saved world before exporting its terrain.'))) return;
        const dialog = node('import-export-page');
        if (dialog?.open) return;
        closeMenu();
        if (globalThis.AtlasImportExport?.open) {
          globalThis.AtlasImportExport.open({ preset: 'files' });
          return;
        }
        applyLayerPreset('files');
        dialog?.showModal?.();
      }

      function openSeasonalPlates(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(t('Seasonal plates need a saved world'),
          t('Open or generate a saved world before exporting seasonal plates.'));
        if (!worldId) return;
        closeMenu();
        const lens = context.projection || globalThis.AtlasMapProjection;
        const projection = lens?.activeId?.() || 'equal-earth';
        globalThis.AtlasSeasonalPlatesExport?.open?.({
          worldId,
          projection,
          trigger: node('btn-export-dropdown'),
        });
      }

      function downloadLayers(event) {
        event.preventDefault();
        const worldId = state.activeWorldId;
        const query = new URLSearchParams(new FormData(event.currentTarget));
        if (!worldId || !query.has('layer')) return;
        const ringId = exportRingId();
        if (ringId) query.set('ring', ringId);
        node('import-export-page').close();
        node('btn-export-dropdown')?.focus({ preventScroll: true });
        return exportWork('the layer ZIP', () => openExternal(
          `/api/worlds/${encodeURIComponent(worldId)}/export/layers?${query}`, '_blank'));
      }

      /* What a file exported from the open world is called: its name made
         safe (world/world_ids.py export_stem, sent with the world), as the
         server names the downloads it makes; the id before it arrives. */
      function exportStem(worldId) {
        const world = state.activeWorldData;
        return (world?.id === worldId && world.export_stem) || worldId;
      }

      async function saveJsonResponse(response, worldId, suffix) {
        const href = urlApi.createObjectURL(await response.blob());
        const link = doc.createElement?.('a');
        if (!link) {
          urlApi.revokeObjectURL?.(href);
          return;
        }
        link.href = href;
        link.download = `${exportStem(worldId)}_${suffix}.json`;
        link.click?.();
        urlApi.revokeObjectURL?.(href);
      }

      function downloadMapProvenance(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('Map provenance needs a saved world'),
          t('Open a committed world and choose a map before exporting its evidence.'));
        if (!worldId) return;
        const view = (state.mapCatalog || []).find(
          row => row.id === state.activeLayer);
        const evidence = view?.contract?.evidence;
        if (!view || !evidence) {
          announce(
            'unavailable', 'Map provenance is unavailable',
            'The selected map predates the evidence contract.',
            'Reload the saved world, then choose the map again.');
          return;
        }
        const payload = {
          schema_version: 1,
          kind: 'atlas-map-provenance',
          world_id: worldId,
          map: {
            id: view.id,
            title: view.title,
            description: view.description,
            active_url: state.mapDetailActiveUrl || view.url || null,
            projection: view.projection || view.contract.projection || null,
          },
          evidence,
          source: view.contract.source,
          resolution: view.contract.resolution,
          visual_encoding: view.contract.visual_encoding,
          export_contract: view.contract.export,
        };
        if (evidence.primary_class === 'scenario') {
          const filter = state.dynamicMapFilters?.[`${worldId}:${view.id}`]
            || {};
          const parameters = Object.fromEntries(
            (view.dynamic?.parameters || []).map(parameter => {
              const value = filter.parameters?.[parameter.key]
                || parameter.default || parameter.options?.[0]?.key || '';
              const option = (parameter.options || []).find(
                row => row.key === value) || null;
              return [parameter.key, {
                value, label: option?.label || value,
                metrics: option?.metrics || [],
              }];
            }));
          payload.scenario = {
            ...(view.dynamic?.scenario_contract || {}),
            selected_parameters: parameters,
          };
        }
        if (view.id === 'species_ranges') {
          const filter = state.dynamicMapFilters?.[`${worldId}:${view.id}`] || {};
          payload.habitat_comparison = {
            ...(view.dynamic?.comparison_contract || {}),
            variant: filter.variant || 'suitability',
            selected_parameters: Object.fromEntries((view.dynamic?.parameters || []).map(parameter => {
              const value = filter.parameters?.[parameter.key] || parameter.default;
              const option = parameter.options?.find(row => row.key === value);
              return [parameter.key, {value, label: option?.label || value, domain: option?.domain || null}];
            })),
          };
        }
        const BlobConstructor = context.Blob || globalThis.Blob;
        const blob = new BlobConstructor(
          [JSON.stringify(payload, null, 2) + '\n'],
          { type: 'application/json' });
        const href = urlApi.createObjectURL(blob);
        const link = doc.createElement?.('a');
        if (!link) {
          urlApi.revokeObjectURL?.(href);
          return;
        }
        link.href = href;
        link.download = `${exportStem(worldId)}_${view.id}_provenance.json`;
        link.click?.();
        urlApi.revokeObjectURL?.(href);
        announce(
          'completed', 'Map provenance downloaded',
          t('{title}: evidence class, inputs, scale, encoding, and limitations.', { title: t(view.title) }));
      }

      async function downloadTectonics(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('Tectonic provenance needs a saved world'),
          t('Open or generate a committed world before downloading its report.'));
        if (!worldId) return;
        await exportWork('the tectonic provenance report', async () => {
          const response = await request(
            `/api/worlds/${worldId}/file/tectonic_provenance.json`);
          if (!response.ok) {
            announce(
              'unavailable', 'Tectonic provenance was not recorded',
              'This world predates the tectonic provenance report.',
              'Re-simulate it once to create and save that report.');
            return;
          }
          await saveJsonResponse(response, worldId, 'tectonic_provenance');
        });
      }

      async function downloadOrbit(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('Orbital provenance needs a saved world'),
          t('Open or generate a committed world before downloading its report.'));
        if (!worldId) return;
        await exportWork('the orbital provenance report', async () => {
          const response = await request(
            `/api/worlds/${worldId}/file/orbital_forcing.json`);
          if (!response.ok) {
            announce(
              'unavailable', 'Orbital provenance was not recorded',
              'This world predates the orbital provenance report.',
              'Re-simulate it once to create and save that report.');
            return;
          }
          await saveJsonResponse(response, worldId, 'orbital_forcing');
        });
      }

      async function downloadHealth(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('Simulation health needs a saved world'),
          t('Open or generate a committed world before downloading its report.'));
        if (!worldId) return;
        await exportWork('the simulation health report', async () => {
          const response = await request(`/api/worlds/${worldId}/health`);
          if (!response.ok) {
            announce(
              'unavailable', 'Simulation health was not recorded',
              'A simulation health report is not available for this world.',
              'Re-simulate the world to run the current validation checks.');
            return;
          }
          await saveJsonResponse(response, worldId, 'simulation_health');
        });
      }
      function exportRingId() {
        const system = state.activeWorldData?.ring_system;
        if (!system || !Array.isArray(system.rings) || (system.rings.length < 2 && !system.planet)) return '';
        const chosen = globalThis.AtlasImportExport?.selectedBody?.();
        if (chosen && (system.planet?.id === chosen || system.rings.some(r => r.id === chosen))) return chosen;
        return String(system.active_ring_id || '');
      }

      function ringQuery(sep = '?') {
        const ringId = exportRingId();
        return ringId ? `${sep}ring=${encodeURIComponent(ringId)}` : '';
      }

      function exportRingSystemSheet(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('Ring system sheet needs a saved world'),
          t('Open a ring system before exporting its system sheet.'));
        if (!worldId) return;
        if (!state.activeWorldData?.ring_system) {
          announce('unavailable', t('Ring system sheet'),
            t('Open a ring system to export its system sheet.'));
          return;
        }
        const lang = globalThis.__atlasInterfaceLanguage?.language?.() || 'en';
        exportWork('the ring system sheet', () => openExternal(
          `/api/worlds/${encodeURIComponent(worldId)}/export/ring-system-sheet?format=svg&lang=${encodeURIComponent(lang)}`,
          '_blank'));
      }

      /* The vector map with its usual layers, straight to a file, in the
         projection and turn on screen. The setup below chooses the rest. */
      function exportSvg(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('SVG export needs a saved world'),
          t('Open or generate a committed world before exporting it.'));
        if (worldId) {
          const query = vectorQuery({ ...vectorView(), land: 'bands', size: 'a3', layers: null }) + ringQuery('&');
          exportWork('the vector map', () => openExternal(
            `/api/worlds/${worldId}/export/vector-map/svg?${query}`, '_blank'));
        }
      }

      const VECTOR_BUTTERFLIES = new Set(['cahill', 'waterman']);

      function vectorLens() {
        return context.projection || globalThis.AtlasMapProjection || null;
      }

      /* The map as it is on screen: its projection, and the turn of the
         plain grid (the only sheet that turns). */
      function vectorView() {
        const lens = vectorLens();
        const projection = lens?.activeId?.() || 'equirectangular';
        const centre = lens?.canTurn?.() ? Number(lens.centreLongitude?.()) || 0 : 0;
        return { projection, centre };
      }

      function vectorChoices() {
        const boxes = [...(doc.querySelectorAll?.('input[name="vector-map-layer"]') || [])];
        const style = starPoster ? 'standard' : node('vector-map-style')?.value || 'standard';
        const view = vectorView();
        if (style === 'sea-chart' && !VECTOR_BUTTERFLIES.has(view.projection)) {
          // The butterfly the author made their default, or Cahill's.
          const chosen = savedVectorDefaults()?.seaChartProjection;
          view.projection = VECTOR_BUTTERFLIES.has(chosen) ? chosen : 'cahill';
          view.centre = 0;
        }
        return {
          ...view,
          starPoster: Boolean(starPoster),
          inset: Boolean(starPoster?.allowInset && node('vector-map-poster-inset')?.checked),
          day: starPoster?.day || 0,
          style,
          format: (starPoster || node('vector-map-format')?.value === 'pdf') ? 'pdf' : 'svg',
          land: node('vector-map-land')?.value || 'bands',
          realmPalette: node('vector-map-realm-palette')?.value || '',
          size: node('vector-map-size')?.value || 'a3',
          layers: !starPoster && boxes.length ? boxes.filter(box => box.checked).map(box => box.value) : null,
          windSeason: node('vector-map-wind-season')?.value || 'annual',
          edges: node('vector-map-edges')?.value === 'bleed' ? 'bleed' : 'margins',
          colour: node('vector-map-colour')?.value === 'cmyk' ? 'cmyk' : 'srgb',
          pageWidth: String(node('vector-map-page-width')?.value ?? '').trim(),
          pageHeight: String(node('vector-map-page-height')?.value ?? '').trim(),
          pageUnit: node('vector-map-page-unit')?.value === 'mm' ? 'mm' : 'in',
        };
      }

      /* The sheets whose page is exactly the size named (world/vector_map.py
         POSTER_IN and "custom"); the others are a width, the height following
         the map. A custom side is 100 to 2,000 mm (CUSTOM_MM). */
      const VECTOR_EXACT_SIZES = new Set(['poster-18x24', 'poster-24x36', 'poster-27x40', 'custom']);
      function customSizeProblem(choices) {
        if (choices.size !== 'custom') return '';
        const factor = choices.pageUnit === 'mm' ? 1 : 25.4;
        const sides = [choices.pageWidth, choices.pageHeight].map(value => Number(value) * factor);
        const fits = sides.every(side => String(side) !== '' && Number.isFinite(side)
          && side >= 100 - 1e-6 && side <= 2000 + 1e-6);
        return fits && choices.pageWidth && choices.pageHeight ? ''
          : t('A custom sheet is 100 to 2,000 mm (about 4 to 78 in) on each side.');
      }

      function vectorQuery(choices) {
        let query = `projection=${encodeURIComponent(choices.projection)}`
          + `&land=${encodeURIComponent(choices.land)}&size=${encodeURIComponent(choices.size)}`;
        if (choices.size === 'custom') {
          query += `&page_width=${encodeURIComponent(choices.pageWidth)}`
            + `&page_height=${encodeURIComponent(choices.pageHeight)}&page_unit=${choices.pageUnit}`;
        }
        if (choices.realmPalette) query += `&realm_palette=${encodeURIComponent(choices.realmPalette)}`;
        if (choices.style && choices.style !== 'standard') query += `&style=${encodeURIComponent(choices.style)}`;
        if (choices.style === 'sea-chart') query += `&lang=${encodeURIComponent(doc.documentElement?.lang || 'en')}`;
        if (choices.centre) query += `&centre_lon=${Math.round(choices.centre * 100) / 100}`;
        // Bleed and crop marks are a printed page's; an SVG is a drawing.
        if (choices.format === 'pdf' && choices.edges === 'bleed') query += '&edges=bleed';
        // So is print colour: a press's CMYK, separated for coated paper.
        if (choices.format === 'pdf' && choices.colour === 'cmyk') query += '&colour=cmyk';
        if (choices.layers) query += `&layers=${encodeURIComponent(choices.layers.join(','))}`;
        if (choices.layers?.includes('winds') && choices.windSeason && choices.windSeason !== 'annual') {
          query += `&wind_season=${encodeURIComponent(choices.windSeason)}`;
        }
        // The graticule at the square grid's own spacing while it is shown.
        const grid = choices.layers?.includes('graticule') ? context.extras?.()?.gridDrawing?.() : null;
        if (grid?.mode === 'square' && grid.size && grid.size !== '30') {
          query += `&graticule_step=${encodeURIComponent(grid.size)}`;
        }
        return query;
      }

      function starPosterQuery(choices) {
        const params = new URLSearchParams({size: choices.size, colour: choices.colour,
          lang: globalThis.__atlasInterfaceLanguage?.language?.() || 'en'});
        if (choices.size === 'custom') {
          params.set('page_width', choices.pageWidth);
          params.set('page_height', choices.pageHeight);
          params.set('page_unit', choices.pageUnit);
        }
        if (choices.inset) {
          params.set('orrery', '1');
          params.set('day', choices.day);
        }
        return params;
      }

      function setVectorStatus(message, error = false) {
        const status = node('vector-map-status');
        if (!status) return;
        status.textContent = message || '';
        status.classList?.toggle('is-error', Boolean(error));
      }

      /* The wall map recipe (world/vector_map.py WALL_LAYERS and STYLES): one
         choice that sets a printed wall map up, a 24 x 36 in CMYK PDF of
         height bands, hill shading, water, roads, rail, borders, places,
         names, graticule, key and frame. Every choice stays the author's to
         change afterwards; going back to the standard sheet ticks the
         standard layers again. */
      const VECTOR_WALL_LAYERS = ['ocean', 'sea-depths', 'land', 'shaded-relief', 'lakes',
        'realm-borders', 'coastline', 'rivers', 'routes', 'railways', 'river_services', 'walls', 'graticule',
        'settlements', 'pins', 'labels', 'frame', 'key'];
      const VECTOR_SEA_CHART_LAYERS = ['ocean', 'sea-depths', 'land', 'lakes', 'coastline',
        'routes', 'graticule', 'harbours', 'labels', 'soundings', 'frame', 'key'];
      function tickLookLayers(style) {
        const layers = style === 'sea-chart' ? VECTOR_SEA_CHART_LAYERS : VECTOR_WALL_LAYERS;
        const boxes = [...(doc.querySelectorAll?.('input[name="vector-map-layer"]') || [])];
        for (const box of boxes) {
          box.checked = style === 'sea-chart' || style === 'wall'
            ? layers.includes(box.value) : Boolean(box.defaultChecked);
        }
      }
      function applyVectorLook() {
        const style = node('vector-map-style')?.value;
        const chart = style === 'sea-chart';
        const pick = (id, value) => {
          const select = node(id);
          if (!select) return;
          const option = [...(select.options || [])].find(item => item.value === value);
          if (!select.options || (option && !option.disabled)) select.value = value;
        };
        if (chart || style === 'wall') {
          pick('vector-map-format', 'pdf');
          if (!VECTOR_EXACT_SIZES.has(node('vector-map-size')?.value)) pick('vector-map-size', 'poster-24x36');
          pick('vector-map-colour', 'cmyk');
          pick('vector-map-land', chart ? 'flat' : 'bands');
        }
        tickLookLayers(style);
        return renderVectorSetup();
      }

      let vectorImageUrl, vectorImageVersion = 0;
      function clearVectorPreview() {
        vectorImageVersion++;
        if (vectorImageUrl) urlApi.revokeObjectURL(vectorImageUrl);
        vectorImageUrl = null;
        const image = node('vector-sheet-preview');
        if (image) image.hidden = true;
        const button = node('vector-preview-button');
        if (button) button.disabled = false;
      }

      async function previewVector() {
        const choices = renderVectorSetup();
        const button = node('vector-preview-button');
        const image = node('vector-sheet-preview');
        const world = node('vector-map-modal').dataset.worldId;
        if (!world || choices.starPoster || node('btn-vector-map-export').disabled) return;
        const version = vectorImageVersion;
        button.disabled = true;
        setVectorStatus(t('Drawing…'));
        try {
          const response = await request(`/api/worlds/${encodeURIComponent(world)}/export/vector-map/plan?preview=1&${vectorQuery(choices)}`);
          if (!response.ok) throw new Error((await response.json()).error);
          const blob = await response.blob();
          if (version !== vectorImageVersion) return;
          // Decode only as an image. Never insert user-authored SVG as markup.
          vectorImageUrl = urlApi.createObjectURL(blob.slice(0, blob.size, 'image/svg+xml'));
          image.src = vectorImageUrl;
          await image.decode();
          if (version !== vectorImageVersion) return;
          image.hidden = false;
          setVectorStatus('');
        } catch (error) {
          if (version === vectorImageVersion) setVectorStatus(error.message, true);
        } finally {
          if (version === vectorImageVersion) button.disabled = false;
        }
      }

      function renderVectorSetup() {
        clearVectorPreview();
        const choices = vectorChoices();
        const nameplate = node('vector-map-name');
        if (nameplate) {
          const title = choices.style === 'sea-chart' ? 'Sea chart poster' : 'Vector map';
          nameplate.dataset.i18n = title;
          nameplate.textContent = t(title);
        }
        const lookNote = node('vector-map-style-note');
        if (lookNote) lookNote.textContent = choices.style === 'wall'
          ? t('Height tints, strong hill shading, ranked names, numbered graticule, an elevation scale and globes. Change any layer afterwards.')
          : choices.style === 'sea-chart'
            ? t('A butterfly chart with depth bands, soundings, harbours and sea lanes. Change any layer afterwards.')
            : '';
        const routeLabel = node('vector-map-routes-label');
        if (routeLabel) routeLabel.textContent = choices.style === 'sea-chart'
          ? t('Sea lanes') : t('Roads and sea lanes');
        const lens = vectorLens();
        const name = lens?.describe?.(choices.projection)?.short || choices.projection;
        // The sheet's own central meridian and any turn on top of it.
        const sum = (Number(lens?.meridianOf?.(choices.projection)) || 0) + choices.centre;
        const middle = ((sum + 180) % 360 + 360) % 360 - 180;
        const degrees = Math.abs(Math.round(middle));
        const turn = middle
          ? `, ${middle > 0 ? t('centred {degrees}°E', { degrees }) : t('centred {degrees}°W', { degrees })}`
          : '';
        const output = node('vector-map-projection');
        if (output) output.textContent = `${t(name)}${turn}`;
        // Only a consequence the author could not guess stands here.
        const note = node('vector-map-note');
        if (note) note.textContent = choices.format === 'pdf' && !choices.starPoster
          ? t('PDF has no layers, and curved names are set straight.') : '';
        const season = node('vector-map-wind-season');
        if (season) season.disabled = !choices.layers?.includes('winds');
        const edges = node('vector-map-edges');
        if (edges) edges.disabled = choices.format !== 'pdf';
        const colour = node('vector-map-colour');
        if (colour) colour.disabled = choices.format !== 'pdf';
        // A choice that waits on another says which, under it, not only
        // in a tip a disabled control may never raise.
        for (const control of [season, edges, colour]) {
          const why = control && node(`${control.id}-wait`);
          if (why) why.hidden = !control.disabled;
        }
        const exact = VECTOR_EXACT_SIZES.has(choices.size);
        const custom = node('vector-map-custom');
        if (custom) custom.hidden = choices.size !== 'custom';
        const sizeNote = node('vector-map-size-note');
        if (sizeNote) sizeNote.textContent = choices.starPoster ? t('The poster uses the exact sheet size.') : exact
          ? t('The page is exactly this size, turned to hold the largest map.')
          : t('The sheet is this wide; its height follows the map.');
        const button = node('btn-vector-map-export');
        const empty = Array.isArray(choices.layers) && !choices.layers.length;
        const problem = empty ? t('Choose at least one layer.') : customSizeProblem(choices) || starPosterColourProblem(choices);
        if (button) {
          button.textContent = t('Download {format}', { format: choices.format.toUpperCase() });
          button.disabled = Boolean(problem) || vectorExporting;
        }
        setVectorStatus(problem, Boolean(problem));
        if (!vectorExporting) predictVectorPreflight(choices, problem);
        return choices;
      }

      /* The preflight line: what the PDF will be, from the sheet laid out
         on the server, and once written, what the file itself measured
         (world/pdf_preflight.py). Every fact comes from the server. */
      let vectorExporting = false;
      let starPoster = null;
      // The PDF download under way, for a caller (or a test) to wait on.
      let vectorDownload = null;
      let vectorPreflightVersion = 0;
      let vectorPreflightTimer = null;
      function starPosterColourProblem(choices) {
        if (choices.starPoster && choices.colour === 'cmyk'
          && node('vector-map-colour')?.querySelector('option[value="cmyk"]')?.disabled) {
          return t('Print (CMYK) needs the coated-paper colour profile, which is not installed with this copy of CartoVox. Export in screen colour (sRGB) instead.');
        }
        return '';
      }

      function setVectorPreflight(text, measured = false) {
        const line = node('vector-map-preflight');
        if (!line) return;
        line.textContent = text || '';
        line.hidden = !text;
        line.classList?.toggle('is-measured', Boolean(measured));
      }
      function sideText(inches, unit) {
        return unit === 'mm' ? String(Math.round(inches * 25.4))
          : decimalText(String(Math.round(inches * 10) / 10));
      }
      function sheetText(width, height, unit, orientation) {
        const values = { width: sideText(width, unit), height: sideText(height, unit) };
        const key = {
          'in:landscape': '{width} x {height} in landscape', 'in:portrait': '{width} x {height} in portrait',
          'mm:landscape': '{width} x {height} mm landscape', 'mm:portrait': '{width} x {height} mm portrait',
        }[`${unit}:${orientation}`] || (unit === 'mm' ? '{width} x {height} mm' : '{width} x {height} in');
        return t(key, values);
      }
      function predictedLine(predicted) {
        const parts = [];
        if (predicted.exact) {
          parts.push(sheetText(predicted.width_in, predicted.height_in, predicted.unit, predicted.orientation));
        } else {
          parts.push(t(predicted.unit === 'mm' ? '{width} mm wide, height set by the map'
            : '{width} in wide, height set by the map', { width: sideText(predicted.width_in, predicted.unit) }));
        }
        if (predicted.relief_dpi) parts.push(t('shaded relief {dpi} dpi', { dpi: Math.floor(predicted.relief_dpi) }));
        if (predicted.vector_artwork) parts.push(t('vector artwork'));
        parts.push(predicted.colour === 'cmyk' ? t('CMYK') : t('screen colour (sRGB)'));
        return t('Will be: {facts}', { facts: parts.join(', ') });
      }
      function measuredLine(facts) {
        const [width, height] = facts.trim_in || facts.page_in || [0, 0];
        const orientation = Math.abs(width - height) < 0.01 ? 'square' : (width > height ? 'landscape' : 'portrait');
        const parts = [sheetText(width, height, facts.unit === 'mm' ? 'mm' : 'in', orientation)];
        if (facts.min_image_dpi) {
          parts.push(t(facts.relief ? 'shaded relief {dpi} dpi' : 'pictures {dpi} dpi',
            { dpi: Math.floor(facts.min_image_dpi) }));
        }
        if (facts.vector_artwork && !facts.images?.length) parts.push(t('vector artwork'));
        parts.push(facts.colour === 'cmyk' ? t('CMYK')
          : facts.colour === 'rgb' ? t('screen colour (sRGB)') : t('mixed colour'));
        parts.push(facts.fonts_embedded ? t('fonts embedded') : t('fonts not embedded'));
        parts.push(facts.pages === 1 && !facts.optional_content ? t('one flat page')
          : facts.optional_content ? t('has layers') : t('{count} pages', { count: facts.pages }));
        return t('Checked in the file: {facts}', { facts: parts.join(', ') });
      }
      async function readVectorPlan(choices) {
        const worldId = node('vector-map-modal')?.dataset?.worldId || state.activeWorldId;
        if (!worldId || typeof request !== 'function') return null;
        const response = choices.starPoster
          ? await request(`/api/worlds/${worldId}/export/star-poster/plan?${starPosterQuery(choices)}`)
          : await request(`/api/worlds/${worldId}/export/vector-map/plan?format=${choices.format}&${vectorQuery(choices)}`);
        const plan = await response.json();
        if (!response.ok) throw new Error(plan.error || t('The PDF plan could not be read'));
        Helpers.tellUndrawableScripts?.(plan, doc);
        return plan;
      }
      function predictVectorPreflight(choices, problem) {
        const version = ++vectorPreflightVersion;
        if (vectorPreflightTimer) clearTimeout(vectorPreflightTimer);
        vectorPreflightTimer = null;
        if (choices.format !== 'pdf' || problem) {
          setVectorPreflight('');
          return;
        }
        vectorPreflightTimer = setTimeout(async () => {
          vectorPreflightTimer = null;
          try {
            const plan = await readVectorPlan(choices);
            if (!plan || version !== vectorPreflightVersion || !initialized) return;
            const cmyk = node('vector-map-colour')?.querySelector?.('option[value="cmyk"]');
            if (cmyk) cmyk.disabled = plan.cmyk_available === false;
            const colourProblem = starPosterColourProblem(choices);
            if (colourProblem) {
              node('btn-vector-map-export').disabled = true;
              setVectorStatus(colourProblem, true);
              setVectorPreflight('');
              return;
            }
            if (plan.measured) setVectorPreflight(measuredLine(plan.measured), true);
            else setVectorPreflight(predictedLine(plan.predicted));
          } catch (_error) {
            if (version === vectorPreflightVersion) setVectorPreflight('');
          }
        }, 250);
      }
      async function reportVectorPreflight(choices) {
        const version = ++vectorPreflightVersion;
        try {
          const plan = await readVectorPlan(choices);
          if (!plan || version !== vectorPreflightVersion || !initialized) return;
          if (plan.measured) setVectorPreflight(measuredLine(plan.measured), true);
        } catch (_error) {
          /* The file is saved either way; only the check's line is missing. */
        }
      }

      function showSeaChartSetup(event) {
        event?.preventDefault?.();
        if (!state.activeWorldId || state.activeWorldData?.flat_world
            || globalThis.AtlasContinentMaps?.instance?.disc?.()) {
          announce('unavailable', t('Sea chart poster'), t('Open a saved globe to make a butterfly chart.'));
          return null;
        }
        return showVectorSetup(event, 'sea-chart');
      }

      function showVectorSetup(event, preset) {
        event?.preventDefault?.();
        const worldId = requireWorld(t('A vector map needs a saved world'),
          t('Open or generate a committed world before exporting a vector map.'));
        if (!worldId) return null;
        const modal = mountSheet('vector-map-modal');
        if (!modal) return null;
        modal.dataset.worldId = worldId;
        modal.classList.remove('hidden');
        closeMenu();
        restoreVectorChoices();
        const defaultsStatus = node('vector-map-defaults-status');
        if (defaultsStatus) defaultsStatus.textContent = '';
        populateVectorRealmPalettes(worldId);
        followViewInVectorSetup();
        if (preset) {
          node('vector-map-style').value = preset;
          node('vector-map-size').value = 'poster-24x36';
        }
        const choices = preset ? applyVectorLook() : renderVectorSetup();
        node('vector-map-format')?.focus?.();
        return choices;
      }

      function populateVectorRealmPalettes(worldId) {
        const select = node('vector-map-realm-palette');
        if (!select || !worldId) return;
        const current = select.value || '';
        const fill = ramps => {
          const realms = (Array.isArray(ramps) ? ramps : []).filter(row => row.kind === 'realms');
          select.innerHTML = `<option value="">${escapeHtml(t('World default'))}</option>`
            + `<option value="default">${escapeHtml(t('Built-in palette'))}</option>`
            + realms.map(row => `<option value="${escapeHtml(row.id)}">${escapeHtml(row.name)}</option>`).join('');
          select.value = ['', 'default', ...realms.map(r => r.id)].includes(current) ? current : '';
        };
        const studio = globalThis.AtlasColourRampStudio?.instance;
        if (studio?.load) {
          studio.load().then(fill).catch(() => {});
        } else if (typeof request === 'function') {
          request(`/api/worlds/${encodeURIComponent(worldId)}/colour-ramps`)
            .then(r => (r.ok ? r.json() : { ramps: [] }))
            .then(body => fill(body.ramps)).catch(() => {});
        }
      }

      function showStarPosterSetup({ day, allowInset }) {
        const worldId = state.activeWorldId;
        const modal = mountSheet('vector-map-modal');
        if (!worldId || !modal || vectorExporting || starPoster) return false;
        restoreVectorChoices();
        const size = node('vector-map-size');
        const colour = node('vector-map-colour');
        const close = node('btn-vector-map-close');
        const hiddenSizes = [...size.options].filter(option => !VECTOR_EXACT_SIZES.has(option.value));
        const outer = doc.createElement('dialog');
        outer.className = 'star-poster-host';
        outer.setAttribute('aria-labelledby', 'vector-map-title');
        starPoster = { outer, day, allowInset, hiddenSizes, size: size.value, colour: colour.value };
        for (const option of hiddenSizes) option.disabled = option.hidden = true;
        size.value = 'poster-24x36';
        colour.value = 'cmyk';
        close.setAttribute('aria-label', t('Close star poster setup'));
        const inset = node('vector-map-poster-inset');
        inset.checked = false;
        node('vector-map-poster-inset-option').hidden = !allowInset;
        modal.dataset.worldId = worldId;
        modal.dataset.printSubject = 'stars';
        modal.before(outer);
        outer.append(modal);
        outer.addEventListener('cancel', event => {
          event.preventDefault();
          closeVectorSetup();
        });
        modal.classList.remove('hidden');
        outer.showModal();
        renderVectorSetup();
        size.focus();
        return true;
      }

      function closeVectorSetup() {
        clearVectorPreview();
        const modal = node('vector-map-modal');
        if (starPoster && vectorExporting) return;
        modal?.classList?.add('hidden');
        if (!starPoster) return;
        vectorPreflightVersion += 1;
        if (vectorPreflightTimer) clearTimeout(vectorPreflightTimer);
        vectorPreflightTimer = null;
        const { outer, hiddenSizes, size, colour } = starPoster;
        starPoster = null;
        for (const option of hiddenSizes) option.disabled = option.hidden = false;
        node('vector-map-size').value = size;
        node('vector-map-colour').value = colour;
        node('btn-vector-map-close').setAttribute('aria-label', t('Close vector map setup'));
        delete modal.dataset.printSubject;
        outer.before(modal);
        outer.close();
        outer.remove();
      }

      /* The vector map's last choices (format, land, paper, edges and layers) come
         back the next time, in this session or the next: an author who makes
         an A1 PDF of the realms each week sets it once. */
      const VECTOR_CHOICES_KEY = 'cartovox.vectorMapChoices.v1';
      const storage = context.storage === undefined ? globalThis.localStorage : context.storage;
      let vectorChoicesRestored = false;
      function rememberVectorChoices(choices) {
        try {
          storage?.setItem(VECTOR_CHOICES_KEY, JSON.stringify({
            style: choices.style,
            format: choices.format, land: choices.land, size: choices.size, layers: choices.layers,
            edges: choices.edges, colour: choices.colour, pageWidth: choices.pageWidth,
            pageHeight: choices.pageHeight, pageUnit: choices.pageUnit,
          }));
        } catch (_error) { /* a full or blocked store just forgets */ }
      }
      /* Your defaults (M3): "Make these my defaults" keeps the setup's sheet
         look, format, land, paper, colour and edges in the app's preferences
         (app-settings.js `defaults.vectorMap`), never in a world. The first
         setup of a session starts from them; without any, from the last
         download's choices as before. Choices made since in the session
         stand: this runs once. */
      const preferences = () => context.preferences || globalThis.atlasAppSettings || null;
      function savedVectorDefaults() {
        const saved = preferences()?.get?.()?.defaults?.vectorMap;
        return saved && typeof saved === 'object' && Object.keys(saved).length ? saved : null;
      }
      function applyVectorDefaults(saved) {
        const offer = (id, value) => {
          const select = node(id);
          if (!select || ![...(select.options || [])].some(option => option.value === value)) return false;
          select.value = value;
          return true;
        };
        // A print look ticks its own layers; the saved choices then win.
        if (offer('vector-map-style', saved.style)) tickLookLayers(saved.style);
        for (const [id, key] of [['vector-map-format', 'format'], ['vector-map-land', 'land'],
          ['vector-map-size', 'size'], ['vector-map-edges', 'edges'], ['vector-map-colour', 'colour'],
          ['vector-map-page-unit', 'pageUnit']]) offer(id, saved[key]);
        for (const [id, key] of [['vector-map-page-width', 'pageWidth'], ['vector-map-page-height', 'pageHeight']]) {
          const input = node(id);
          const value = saved[key];
          if (input && typeof value === 'string' && value.trim() && Number.isFinite(Number(value))) input.value = value;
        }
      }
      function saveVectorDefaults(event) {
        event?.preventDefault?.();
        const settings = preferences();
        const status = node('vector-map-defaults-status');
        if (!settings?.set || starPoster) return false;
        const choices = vectorChoices();
        const saved = { style: choices.style, format: choices.format, land: choices.land,
          size: choices.size, colour: choices.colour, edges: choices.edges };
        if (choices.size === 'custom') {
          Object.assign(saved, { pageWidth: choices.pageWidth, pageHeight: choices.pageHeight,
            pageUnit: choices.pageUnit });
        }
        if (choices.style === 'sea-chart') saved.seaChartProjection = choices.projection;
        settings.set({ defaults: { vectorMap: saved } });
        if (status) status.textContent = t('Saved. New vector maps start from these choices.');
        return true;
      }
      function restoreVectorChoices() {
        if (vectorChoicesRestored) return;
        vectorChoicesRestored = true;
        const defaults = savedVectorDefaults();
        if (defaults) {
          applyVectorDefaults(defaults);
          return;
        }
        let saved = null;
        try { saved = JSON.parse(storage?.getItem(VECTOR_CHOICES_KEY) || 'null'); } catch (_error) { saved = null; }
        if (!saved || typeof saved !== 'object') return;
        for (const [id, value] of [['vector-map-style', saved.style],
          ['vector-map-format', saved.format], ['vector-map-land', saved.land],
          ['vector-map-size', saved.size], ['vector-map-edges', saved.edges],
          ['vector-map-colour', saved.colour], ['vector-map-page-unit', saved.pageUnit]]) {
          const select = node(id);
          // Only a value the select still offers.
          if (select && [...(select.options || [])].some(option => option.value === value)) select.value = value;
        }
        for (const [id, value] of [['vector-map-page-width', saved.pageWidth],
          ['vector-map-page-height', saved.pageHeight]]) {
          const input = node(id);
          if (input && typeof value === 'string' && value.trim() && Number.isFinite(Number(value))) input.value = value;
        }
        if (Array.isArray(saved.layers) && saved.layers.length) {
          const chosen = new Set(saved.layers);
          doc.querySelectorAll?.('input[name="vector-map-layer"]')?.forEach?.(box => {
            box.checked = chosen.has(box.value);
          });
        }
      }

      /* The polyhedral map's and the hexcrawl's last choices come back the
         same way: each control by id, a box by its tick, a list only to a
         value it still offers. The region is the world's, not a habit, and
         the hexcrawl's players' copy is never ticked behind a GM's back. */
      const POLYHEDRAL_CHOICES_KEY = 'cartovox.polyhedralMapChoices.v1';
      const POLYHEDRAL_CHOICE_IDS = ['polyhedral-map-format', 'polyhedral-map-pixels', 'polyhedral-map-paper',
        'polyhedral-map-land', 'polyhedral-map-hexes', 'polyhedral-map-orientation', 'polyhedral-map-hex-numbers',
        'polyhedral-map-bands', 'polyhedral-map-names', 'polyhedral-map-tabs', 'polyhedral-map-folds'];
      const HEX_CHOICES_KEY = 'cartovox.hexcrawlChoices.v1';
      const HEX_CHOICE_IDS = ['hexcrawl-size', 'hexcrawl-format', 'hexcrawl-poster-paper',
        'hexcrawl-poster-orientation', 'hexcrawl-poster-scale', 'hexcrawl-poster-across', 'hexcrawl-poster-down',
        'hexcrawl-grid', 'hexcrawl-numbering', 'hexcrawl-nest', 'hexcrawl-vtt-map', 'hexcrawl-vtt-pins',
        'hexcrawl-pixels', 'hexcrawl-stamps', 'hexcrawl-names', 'hexcrawl-numbers', 'hexcrawl-borders',
        'hexcrawl-compass', 'hexcrawl-pins', 'hexcrawl-pin-names', 'hexcrawl-world-material'];
      function choicesOf(ids) {
        const saved = {};
        for (const id of ids) {
          const control = node(id);
          if (!control) continue;
          saved[id] = control.type === 'checkbox' ? Boolean(control.checked) : String(control.value ?? '');
        }
        return JSON.stringify(saved);
      }
      function applyChoices(text, ids) {
        let saved = null;
        try { saved = JSON.parse(text || 'null'); } catch (_error) { saved = null; }
        if (!saved || typeof saved !== 'object') return;
        for (const id of ids) {
          const control = node(id);
          const value = saved[id];
          if (!control || value === undefined) continue;
          if (control.type === 'checkbox') {
            if (typeof value === 'boolean') control.checked = value;
          } else if (control.options) {
            if ([...control.options].some(option => option.value === value)) control.value = value;
          } else if (typeof value === 'string' && value.trim() && Number.isFinite(Number(value))) {
            control.value = value;
          }
        }
      }
      let polyhedralChoicesRestored = false;
      let hexChoicesRestored = false;
      function restorePolyhedralChoices() {
        if (polyhedralChoicesRestored) return;
        polyhedralChoicesRestored = true;
        try { applyChoices(storage?.getItem(POLYHEDRAL_CHOICES_KEY), POLYHEDRAL_CHOICE_IDS); } catch (_error) { /* a blocked store */ }
      }
      function rememberPolyhedralChoices() {
        try { storage?.setItem(POLYHEDRAL_CHOICES_KEY, choicesOf(POLYHEDRAL_CHOICE_IDS)); } catch (_error) { /* a full or blocked store just forgets */ }
      }
      function restoreHexChoices() {
        if (hexChoicesRestored) return;
        hexChoicesRestored = true;
        try { applyChoices(storage?.getItem(HEX_CHOICES_KEY), HEX_CHOICE_IDS); } catch (_error) { /* a blocked store */ }
      }
      function rememberHexChoices() {
        try { storage?.setItem(HEX_CHOICES_KEY, choicesOf(HEX_CHOICE_IDS)); } catch (_error) { /* a full or blocked store just forgets */ }
      }

      /* The vector map starts from the view: its rivers ticked only while
         the map shows them, its graticule only while the Grid is on. Asked
         again only when the view changes, so the author's own ticks stand. */
      let vectorDefaultsFor = '';
      function followViewInVectorSetup() {
        const rivers = state.mapPresentation?.rivers !== false;
        const grid = Boolean(context.extras?.()?.gridDrawing?.());
        const signature = `${state.activeWorldId || ''}|${rivers}|${grid}`;
        if (signature === vectorDefaultsFor) return;
        vectorDefaultsFor = signature;
        // Print presets keep their own graticule and rivers.
        if ((node('vector-map-style')?.value || 'standard') !== 'standard') return;
        const box = value => doc.querySelector?.(`input[name="vector-map-layer"][value="${value}"]`);
        const riversBox = box('rivers');
        if (riversBox) riversBox.checked = rivers;
        const graticuleBox = box('graticule');
        if (graticuleBox) graticuleBox.checked = grid;
      }

      function startVectorDownload(event) {
        event?.preventDefault?.();
        const worldId = node('vector-map-modal')?.dataset?.worldId || state.activeWorldId;
        const choices = renderVectorSetup();
        if (!worldId || vectorExporting || (Array.isArray(choices.layers) && !choices.layers.length)
          || customSizeProblem(choices) || starPosterColourProblem(choices)) return false;
        if (!choices.starPoster) rememberVectorChoices(choices);
        const query = choices.starPoster ? starPosterQuery(choices) : vectorQuery(choices);
        Helpers.warnUndrawableScripts?.(worldId, {}, request, doc);
        if (choices.format === 'pdf') {
          // The setup stays open while the PDF is drawn, to say what the
          // saved file measured: the print shop's checks, read from it.
          vectorExporting = true;
          const button = node('btn-vector-map-export');
          if (button) button.disabled = true;
          vectorPreflightVersion += 1;
          if (vectorPreflightTimer) clearTimeout(vectorPreflightTimer);
          vectorPreflightTimer = null;
          setVectorPreflight(t('Drawing the PDF, then checking the file.'));
          const locked = choices.starPoster ? ['vector-map-size', 'vector-map-colour', 'vector-map-page-width',
            'vector-map-page-height', 'vector-map-page-unit', 'vector-map-poster-inset',
            'btn-vector-map-close', 'btn-vector-map-cancel'].map(node) : [];
          for (const control of locked) control.disabled = true;
          vectorDownload = Promise.resolve(exportWork(
            choices.starPoster ? 'the star poster' : 'the vector map', () => choices.starPoster
              ? openExternal(`/api/worlds/${worldId}/export/star-poster/pdf?${query}`, '_blank')
              : openExternal(`/api/worlds/${worldId}/export/vector-map/pdf?${query}`, '_blank')))
            .then(saved => {
              vectorExporting = false;
              if (saved === false) return setVectorPreflight('');
              return reportVectorPreflight(choices);
            })
            .catch(() => setVectorPreflight(''))
            .finally(() => {
              vectorExporting = false;
              for (const control of locked) control.disabled = false;
              const again = node('btn-vector-map-export');
              if (again) again.disabled = Boolean(customSizeProblem(vectorChoices()));
            });
          return true;
        } else {
          exportWork('the vector map', () => openExternal(
            `/api/worlds/${worldId}/export/vector-map/svg?${query}`, '_blank'));
        }
        closeVectorSetup();
        return true;
      }

      /* The polyhedral world map (world/polyhedral_map.py): the icosahedron's
         twenty faces with a hex grid, climate bands, names and glue tabs. The
         land is the look on screen warped onto the faces, or the vector map's
         own fills. */
      function polyhedralChoices() {
        const value = id => node(id)?.value;
        const ticked = id => Boolean(node(id)?.checked);
        const format = ['svg', 'pdf'].includes(value('polyhedral-map-format')) ? value('polyhedral-map-format') : 'png';
        return {
          format,
          size: value(format === 'png' ? 'polyhedral-map-pixels' : 'polyhedral-map-paper') || (format === 'png' ? '4k' : 'a3'),
          land: value('polyhedral-map-land') || 'picture',
          hexes: value('polyhedral-map-hexes') || '10',
          orientation: value('polyhedral-map-orientation') || 'pole',
          hexNumbers: ticked('polyhedral-map-hex-numbers'),
          bands: ticked('polyhedral-map-bands'),
          names: ticked('polyhedral-map-names'),
          tabs: ticked('polyhedral-map-tabs'),
          folds: ticked('polyhedral-map-folds'),
        };
      }

      function renderPolyhedralSetup() {
        const choices = polyhedralChoices();
        const show = (id, on) => {
          const label = node(id)?.closest?.('label');
          if (label) label.hidden = !on;
        };
        show('polyhedral-map-pixels', choices.format === 'png');
        show('polyhedral-map-paper', choices.format !== 'png');
        show('polyhedral-map-folds', choices.orientation === 'dymaxion');
        const numbers = node('polyhedral-map-hex-numbers');
        if (numbers) numbers.disabled = choices.hexes === '0';
        const source = choices.land === 'picture' ? exportSource() : { selected: '' };
        const note = node('polyhedral-map-note');
        if (note) {
          note.textContent = !source
            ? t('This map view cannot be drawn on the faces; choose a land fill instead.')
            : choices.orientation === 'fewest-cuts' && choices.bands
              ? t('Turned for the fewest cuts, the climate bands curve across the faces and are not named down the side.')
              : '';
        }
        const button = node('btn-polyhedral-map-export');
        if (button) {
          button.textContent = t('Download {format}', { format: choices.format.toUpperCase() });
          button.disabled = !source;
        }
        return { ...choices, source };
      }

      /* Export › Large map… for the whole world (world/world_large_map.py):
         the continent viewer's panel (large-map-export.js), over the World
         map, offering the World map's projections and opening on the one
         on screen -- the polyhedral sheet turned for the fewest cuts too. */
      let largeMap = null;
      let turntable = null;
      let worldExportRequest = 0;
      async function largeMapJson(url, options) {
        const response = await request(url, options);
        let body = {};
        try { body = await response.json(); } catch (_error) { body = {}; }
        return { ok: response.ok, status: response.status, body };
      }

      async function openWorldLargeMap(event, pixels) {
        event?.preventDefault?.();
        const worldId = requireWorld(t('A large map needs a saved world'),
          t('Open or generate a committed world before exporting a large map.'));
        const host = node('map-viewport');
        const exporter = globalThis.AtlasLargeMapExport;
        if (!worldId || !host || !exporter) return null;
        const requestId = ++worldExportRequest;
        closeMenu();
        // The panel stands where the Map layers drawer opens over it: the
        // drawer goes, as it does for Render Studio.
        context.closeMapLibrary?.();
        if (!largeMap) {
          largeMap = exporter.createPanel({
            doc, win: globalThis, host, getJson: largeMapJson, id: 'world-large-map',
            poll: (id, options) => context.pollGenerationLogs?.(id, options),
            onLayout: () => {
              const panel = largeMap?.element?.();
              if (!panel) return;
              // Docked (map-panel-move.js, 1.2), the dock places it below
              // the task rail; an inline top beats the dock's box and held
              // its heading, and the close button, under the rail.
              if (panel.dataset.panelDock || globalThis.AtlasMapPanelMove) {
                for (const name of ['top', 'max-height']) panel.style.removeProperty(name);
              } else {
                Object.assign(panel.style, { top: '56px', maxHeight: 'calc(100% - 72px)' });
              }
            },
          });
        }
        const lens = context.projection || globalThis.AtlasMapProjection;
        const shown = lens?.activeId?.() || 'equirectangular';
        const projections = (lens?.IDS || ['equirectangular']).map(id => ({
          value: id, label: lens?.PROJECTIONS?.[id]?.short || id }));
        if (lens?.isTurned?.(shown)) {
          projections.push({ value: shown, label: t('Polyhedral, fewest cuts') });
        }
        const meridian = Number(lens?.meridianOf?.(shown)) || 0;
        if (meridian) {
          // The flat map about the world's own meridian: the plain names
          // are drawn about it too, and this one says so.
          const values = { projection: lens?.describe?.(shown)?.short || shown, degrees: Math.abs(meridian) };
          projections.push({ value: shown, label: meridian > 0 ? t('{projection}, centred {degrees}°E', values)
            : t('{projection}, centred {degrees}°W', values) });
        }
        // Views and layers come from the plan; the relief opens first.
        const { ok, body } = await largeMapJson(
          `/api/worlds/${encodeURIComponent(worldId)}/large-map/plan?scope=world&projection=${encodeURIComponent(shown)}&size=4k&view=relief&layers=none`);
        if (requestId !== worldExportRequest || state.activeWorldId !== worldId) return null;
        if (!ok) {
          context.announce?.(body.error || t('The large map could not be planned.'));
          return null;
        }
        turntable?.close();
        largeMap.open({
          worldId, subject: { kind: 'world', projection: shown }, name: t('The whole world'),
          views: (body.views || []).map(view => ({ ...view, title: t(view.title) })),
          seasons: body.seasons || [], view: 'relief', projections, layers: body.layers,
        });
        if (pixels) {
          node('large-map-size').value = 'custom';
          node('large-map-custom').value = String(pixels);
          node('large-map-size').dispatchEvent(new Event('change', {bubbles:true}));
        }
        return largeMap;
      }

      /* Export › Spinning globe (globe-turntable.js): the Planet card's
         globe turned once round, its panel over the map as Large map's. */
      function openTurntable(event) {
        event?.preventDefault?.();
        if (sheetWorld() || globalThis.AtlasContinentMaps?.instance?.disc?.()) {
          announce('unavailable', t('Spinning globe'), t('Open a globe world to export a spinning globe.'));
          return null;
        }
        const worldId = requireWorld(t('A spinning globe needs a saved world'),
          t('Open or generate a committed world before exporting a spinning globe.'));
        const host = node('map-viewport');
        const maker = globalThis.AtlasGlobeTurntable;
        if (!worldId || !host || !maker) return null;
        worldExportRequest += 1;
        largeMap?.close();
        closeMenu();
        context.closeMapLibrary?.();
        if (!turntable) {
          turntable = maker.createPanel({
            doc, win: globalThis, host, globe: () => globalThis.planetGlobe,
            worldId: () => state.activeWorldId, worldName: () => state.activeWorldData?.name, request,
          });
        }
        // The dock places this panel below the measured task rail.
        turntable.open();
        return turntable;
      }

      function showPolyhedralSetup(event) {
        event?.preventDefault?.();
        if (hasNoGlobe(t('Polyhedral world map'))) return null;
        const worldId = requireWorld(t('A polyhedral map needs a saved world'),
          t('Open or generate a committed world before exporting a polyhedral map.'));
        if (!worldId) return null;
        const modal = mountSheet('polyhedral-map-modal');
        if (!modal) return null;
        modal.dataset.worldId = worldId;
        restorePolyhedralChoices();
        if (state.mapPresentation?.projection === 'dymaxion') node('polyhedral-map-orientation').value = 'dymaxion';
        modal.classList.remove('hidden');
        closeMenu();
        const choices = renderPolyhedralSetup();
        node('polyhedral-map-format')?.focus?.();
        return choices;
      }

      function closePolyhedralSetup() {
        node('polyhedral-map-modal')?.classList?.add('hidden');
      }

      function polyhedralQuery(choices) {
        const flag = on => (on ? '1' : '0');
        let query = `format=${choices.format}&size=${encodeURIComponent(choices.size)}`
          + `&land=${encodeURIComponent(choices.land)}&hexes=${encodeURIComponent(choices.hexes)}`
          + `&orientation=${choices.orientation}&hex_numbers=${flag(choices.hexNumbers)}`
          + `&bands=${flag(choices.bands)}&names=${flag(choices.names)}&tabs=${flag(choices.tabs)}`
          + (choices.orientation === 'dymaxion' ? `&folds=${flag(choices.folds)}&lang=${encodeURIComponent(doc.documentElement?.lang || 'en')}` : '');
        if (choices.land === 'picture' && choices.source) {
          query += `&source=${encodeURIComponent(choices.source.selected)}${choices.source.choices}`;
        }
        return query;
      }

      function startPolyhedralDownload(event) {
        event?.preventDefault?.();
        const worldId = node('polyhedral-map-modal')?.dataset?.worldId || state.activeWorldId;
        const choices = renderPolyhedralSetup();
        if (!worldId || !choices.source) return false;
        rememberPolyhedralChoices();
        Helpers.warnUndrawableScripts?.(worldId, {}, request, doc);
        exportWork('the polyhedral map', () => openExternal(
          `/api/worlds/${worldId}/export/polyhedral?${polyhedralQuery(choices)}`, '_blank'));
        closePolyhedralSetup();
        return true;
      }

      /* Paper globe gores (world/globe_gores.py): 12 or 24 orange-peel
         strips with glue tabs, laid out on the paper chosen. The server says
         how large the globe comes out before anything is drawn. */
      const GORE_PAPERS = Object.freeze({ a4: 'A4', a3: 'A3', letter: 'US Letter', tabloid: 'US Tabloid' });
      let gorePlanAsked = 0;

      function goreChoices() {
        const value = id => node(id)?.value;
        const paper = value('globe-gores-paper');
        const orientation = value('globe-gores-orientation');
        const picked = value('globe-gores-source') || 'screen';
        return {
          format: value('globe-gores-format') === 'svg' ? 'svg' : 'pdf',
          gores: value('globe-gores-count') === '24' ? '24' : '12',
          caps: Boolean(node('globe-gores-caps')?.checked),
          paper: Object.hasOwn(GORE_PAPERS, paper) ? paper : 'a4',
          orientation: ['portrait', 'landscape'].includes(orientation) ? orientation : 'auto',
          fit: value('globe-gores-fit') === 'one-page' ? 'one-page' : 'largest',
          source: picked === 'screen' ? exportSource() : { selected: picked, choices: '' },
        };
      }

      function goreQuery(choices) {
        let query = `format=${choices.format}&gores=${choices.gores}&caps=${choices.caps ? '1' : '0'}`
          + `&paper=${choices.paper}&orientation=${choices.orientation}&fit=${choices.fit}`;
        if (choices.source) {
          query += `&source=${encodeURIComponent(choices.source.selected)}${choices.source.choices}`;
        }
        return query;
      }

      function drawSeams(plan) {
        const canvas = node('globe-gores-seams');
        if (!canvas) return;
        canvas.hidden = !plan;
        if (!plan) return;
        const pen = canvas.getContext('2d');
        const width = canvas.width / plan.gores;
        pen.clearRect(0, 0, canvas.width, canvas.height);
        pen.strokeStyle = getComputedStyle(canvas).color;
        pen.lineWidth = 2;
        for (let index = 0; index < plan.gores; index += 1) {
          const centre = width * (index + 0.5);
          pen.beginPath();
          for (const side of [1, -1]) {
            const pole = plan.caps ? 70 : 90;
            for (let i = -pole; i <= pole; i += 2) {
              const lat = i * side;
              pen.lineTo(centre + side * (width / 2 - 2) * Math.cos(lat * Math.PI / 180),
                canvas.height / 2 + lat / 90 * (canvas.height / 2 - 2));
            }
          }
          pen.closePath();
          pen.stroke();
        }
      }

      function goreNote(plan, choices) {
        if (!choices.source) return t('This map view cannot be drawn on the gores; choose another map.');
        if (!plan) return '';
        const values = {
          diameter: localeNumber(plan.diameter_mm),
          inches: decimalText(Number(plan.diameter_in).toFixed(1)),
          sheets: localeNumber(plan.sheets),
          paper: t(GORE_PAPERS[plan.paper] || 'A4'),
          turn: plan.orientation === 'landscape' ? t('in landscape') : t('in portrait'),
        };
        return plan.sheets === 1
          ? t('A globe {diameter} mm across ({inches} in), on one sheet of {paper} {turn}.', values)
          : t('A globe {diameter} mm across ({inches} in), on {sheets} sheets of {paper} {turn}.', values);
      }

      async function renderGoreSetup() {
        const choices = goreChoices();
        const button = node('btn-globe-gores-export');
        if (button) {
          button.textContent = t('Download {format}', { format: choices.format.toUpperCase() });
          button.disabled = !choices.source;
        }
        drawSeams(null);
        const note = node('globe-gores-note');
        if (note) note.textContent = goreNote(null, choices);
        const worldId = node('globe-gores-modal')?.dataset?.worldId || state.activeWorldId;
        if (!worldId || !choices.source || typeof request !== 'function') return choices;
        const asked = ++gorePlanAsked;
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/export/globe-gores/plan?${goreQuery(choices)}`);
          const plan = response.ok ? await response.json() : null;
          // A later change asked again; its answer is the one to show.
          if (asked !== gorePlanAsked) return choices;
          drawSeams(plan);
          if (plan?.gores && plan?.circumference_mm && note) {
            const width = decimalText((plan.circumference_mm / plan.gores).toFixed(1));
            note.textContent = goreNote(plan, choices) + ' ' + t('Width at the equator: {width} mm per gore.', {width});
            return { ...choices, plan };
          }
          if (note) note.textContent = goreNote(plan, choices);
          return { ...choices, plan };
        } catch (_error) {
          return choices;
        }
      }

      function showGoreSetup(event) {
        event?.preventDefault?.();
        if (hasNoGlobe(t('Paper globe gores'))) return null;
        const worldId = requireWorld(t('Paper globe gores need a saved world'),
          t('Open or generate a committed world before exporting paper globe gores.'));
        if (!worldId) return null;
        const modal = mountSheet('globe-gores-modal');
        if (!modal) return null;
        modal.dataset.worldId = worldId;
        modal.classList.remove('hidden');
        closeMenu();
        node('globe-gores-format')?.focus?.();
        return renderGoreSetup();
      }

      function closeGoreSetup() {
        node('globe-gores-modal')?.classList?.add('hidden');
      }

      function startGoreDownload(event) {
        event?.preventDefault?.();
        const worldId = node('globe-gores-modal')?.dataset?.worldId || state.activeWorldId;
        const choices = goreChoices();
        if (!worldId || !choices.source) return false;
        Helpers.warnUndrawableScripts?.(worldId, {}, request, doc);
        exportWork('the paper globe gores', () => openExternal(
          `/api/worlds/${worldId}/export/globe-gores?${goreQuery(choices)}`, '_blank'));
        closeGoreSetup();
        return true;
      }

      /* The schematic network map (world/schematic_map.py): the routes as a
         transit diagram, every line at 0, 45 or 90 degrees. The server says
         how many stations and lines the choices hold, and which landmasses
         the Area list offers, before anything is drawn. */
      const SCHEMATIC_NETWORKS = Object.freeze(['all', 'roads', 'railways', 'sea_lanes', 'trade', 'ley', 'city_streets']);
      const SCHEMATIC_PACES = Object.freeze(['foot', 'horse', 'wagon', 'courier']);
      let schematicPlanAsked = 0;

      function schematicChoices() {
        const value = id => node(id)?.value;
        const network = value('schematic-map-network');
        const pace = value('schematic-map-pace');
        const scope = String(value('schematic-map-scope') || 'world');
        const validScope = /^L\d+$/.test(scope) || /^city:[A-Za-z0-9_.-]{1,80}$/.test(scope);
        return {
          format: value('schematic-map-format') === 'pdf' ? 'pdf' : 'svg',
          network: SCHEMATIC_NETWORKS.includes(network) ? network : 'all',
          scope: validScope ? scope : 'world',
          stations: value('schematic-map-stations') === 'all' ? 'all' : 'hubs',
          pace: SCHEMATIC_PACES.includes(pace) ? pace : 'horse',
          size: ['a4', 'a2'].includes(value('schematic-map-size')) ? value('schematic-map-size') : 'a3',
        };
      }

      function schematicQuery(choices) {
        return `format=${choices.format}&network=${choices.network}&scope=${encodeURIComponent(choices.scope)}`
          + `&stations=${choices.stations}&pace=${choices.pace}&size=${choices.size}`;
      }

      function schematicNote(plan) {
        if (!plan) return '';
        if (!plan.lines) return t('There are no routes of that kind to draw here; choose another network or area.');
        return t('{stations} stations, {interchanges} of them interchanges, on {lines} lines.', {
          stations: localeNumber(plan.stations),
          interchanges: localeNumber(plan.interchanges),
          lines: localeNumber(plan.lines),
        });
      }

      /* The Area list: the whole world, each landmass with places on it, and
         any saved world cities (their arterial streets). */
      function fillSchematicScopes(scopes, worldId, cities = []) {
        const select = node('schematic-map-scope');
        if (!select || !Array.isArray(scopes) || select.dataset?.worldId === worldId) return;
        const picked = select.value;
        if (!doc.createElement) return;
        select.replaceChildren?.();
        const whole = doc.createElement('option');
        whole.value = 'world';
        whole.textContent = t('The whole world');
        select.appendChild(whole);
        for (const row of scopes) {
          const option = doc.createElement('option');
          option.value = String(row.id);
          option.textContent = String(row.name);
          select.appendChild(option);
        }
        const cityList = Array.isArray(cities) ? cities : [];
        if (cityList.length) {
          const group = doc.createElement('optgroup');
          group.label = t('Saved cities (arterial streets)');
          for (const row of cityList) {
            const option = doc.createElement('option');
            option.value = String(row.id);
            option.textContent = String(row.name);
            group.appendChild(option);
          }
          select.appendChild(group);
        }
        const allIds = [...scopes, ...cityList].map(row => row.id);
        select.value = allIds.includes(picked) ? picked : 'world';
        if (select.dataset) select.dataset.worldId = worldId;
      }

      function compareNetwork(preview) {
        const pair = node('network-comparison');
        if (!pair) return;
        pair.hidden = !preview;
        node('network-sample').hidden = !preview?.sample;
        if (!preview) return;
        pair.querySelectorAll('canvas').forEach((canvas, i) => {
          const paths = i ? preview.diagram : preview.source;
          const points = paths.flat();
          const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
          const w = Math.max(...xs) - Math.min(...xs), h = Math.max(...ys) - Math.min(...ys);
          const scale = Math.min((canvas.width - 20) / (w || 1), (canvas.height - 20) / (h || 1));
          const x = (canvas.width - w * scale) / 2 - Math.min(...xs) * scale;
          const y = (canvas.height - h * scale) / 2 - Math.min(...ys) * scale;
          const ctx = canvas.getContext('2d');
          ctx.clearRect(0, 0, canvas.width, canvas.height);
          ctx.strokeStyle = ctx.fillStyle = getComputedStyle(canvas).color;
          ctx.lineWidth = 3;
          for (const path of paths) {
            ctx.beginPath();
            for (const [a, b] of path) ctx.lineTo(x + a * scale, y + b * scale);
            ctx.stroke();
            for (const [a, b] of [path[0], path.at(-1)]) {
              ctx.beginPath(); ctx.arc(x + a * scale, y + b * scale, 5, 0, 2 * Math.PI); ctx.fill();
            }
          }
        });
      }

      async function renderSchematicSetup() {
        const choices = schematicChoices();
        const button = node('btn-schematic-map-export');
        if (button) button.textContent = t('Download {format}', { format: choices.format.toUpperCase() });
        const pace = node('schematic-map-pace');
        if (pace) pace.disabled = choices.network === 'ley' && !choices.scope.startsWith('city:');
        const networkSelect = node('schematic-map-network');
        if (networkSelect) networkSelect.disabled = choices.scope.startsWith('city:');
        const note = node('schematic-map-note');
        const worldId = node('schematic-map-modal')?.dataset?.worldId || state.activeWorldId;
        if (!worldId || typeof request !== 'function') return choices;
        const asked = ++schematicPlanAsked;
        compareNetwork(null);
        if (button) button.disabled = true;
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/export/schematic-map/plan?${schematicQuery(choices)}`);
          const plan = response.ok ? await response.json() : null;
          // A later change asked again; its answer is the one to show.
          if (asked !== schematicPlanAsked) return choices;
          if (!plan) throw new Error();
          compareNetwork(plan.preview);
          fillSchematicScopes(plan.scopes, worldId, plan.cities);
          if (note) note.textContent = schematicNote(plan);
          if (button) button.disabled = Boolean(plan) && !plan.lines;
          return { ...choices, plan };
        } catch (_error) {
          if (asked === schematicPlanAsked && note) note.textContent = t('The preview could not be drawn.');
          return choices;
        }
      }

      function showSchematicSetup(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(t('A schematic map needs a saved world'),
          t('Open or generate a committed world before exporting a schematic map.'));
        if (!worldId) return null;
        const modal = mountSheet('schematic-map-modal');
        if (!modal) return null;
        modal.dataset.worldId = worldId;
        modal.classList.remove('hidden');
        closeMenu();
        node('schematic-map-network')?.focus?.();
        return renderSchematicSetup();
      }

      function closeSchematicSetup() {
        node('schematic-map-modal')?.classList?.add('hidden');
      }

      function startSchematicDownload(event) {
        event?.preventDefault?.();
        const worldId = node('schematic-map-modal')?.dataset?.worldId || state.activeWorldId;
        if (!worldId) return false;
        const choices = schematicChoices();
        exportWork('the schematic map', () => openExternal(
          `/api/worlds/${worldId}/export/schematic-map?${schematicQuery(choices)}`, '_blank'));
        closeSchematicSetup();
        return true;
      }

      function exportTerrainMesh(event, kind) {
        event?.preventDefault?.();
        const worldId = requireWorld(t('Terrain export needs a saved world'),
          t('Open or generate a committed world before exporting terrain.'));
        if (worldId) {
          const query = ringQuery('?');
          if (kind === 'stl') {
            exportWork('the STL terrain', () => openExternal(`/api/worlds/${worldId}/export/stl${query}`, '_blank'));
          } else if (kind === 'glb') {
            exportWork('the glTF terrain', () => openExternal(`/api/worlds/${worldId}/export/glb${query}`, '_blank'));
          } else {
            exportWork('the OBJ terrain', () => openExternal(`/api/worlds/${worldId}/export/obj${query}`, '_blank'));
          }
        }
      }

      function printOptions() {
        const world = state.activeWorldData || {};
        const planet = world.summary?.planet || {};
        const resolution = world.resolution || {};
        return {
          grid: [resolution.width, resolution.height],
          radiusKm: world.planet_radius_km || planet.radius_km,
          highest: planet.highest_point_m, deepest: planet.deepest_point_m,
          width_mm: node('print-stl-width')?.value ?? '',
          relief_mm: node('print-stl-relief')?.value ?? '',
          base_mm: node('print-stl-base')?.value ?? '',
          sea: node('print-stl-sea')?.value || 'flat',
          detail: node('print-stl-detail')?.value || 'half',
          shape: node('print-stl-shape')?.value || 'flat',
          format: node('print-stl-format')?.value || 'stl',
          diameter_mm: node('print-stl-diameter')?.value ?? '',
          exaggeration: node('print-stl-exaggeration')?.value ?? '',
          body: node('print-stl-body')?.value || 'hollow',
          wall_mm: node('print-stl-wall')?.value ?? '',
          stand: node('print-stl-stand')?.value || 'flat',
          drain: node('print-stl-drain')?.value || '0',
          split: node('print-stl-split')?.value || 'whole',
        };
      }

      /* What the globe will be, in the words a printer thinks in. */
      function globeSummary(plan) {
        const mm = value => (value < 10 ? decimalText(value.toFixed(1)) : String(Math.round(value)));
        const shape = { diameter: decimalText(String(plan.diameter_mm)), wall: decimalText(String(plan.wall_mm)) };
        const globe = plan.hollow
          ? (plan.halves ? t('A {diameter} mm globe, hollow with a {wall} mm wall, in two halves with a joiner', shape)
            : t('A {diameter} mm globe, hollow with a {wall} mm wall', shape))
          : (plan.halves ? t('A {diameter} mm globe, solid, in two halves with a joiner', shape)
            : t('A {diameter} mm globe, solid', shape));
        const size = plan.triangles
          ? ` · ${t('about {count} triangles', { count: localeNumber((Math.round(plan.triangles / 1000) * 1000)) })} · `
            + formatBytes(plan.bytes)
          : '';
        const relief = { exaggeration: decimalText(String(plan.exaggeration)), peak: mm(plan.peak_mm),
          height: localeNumber(Math.round(plan.peak_m || 0)), floor: mm(plan.floor_mm || 0) };
        const rise = plan.peak_m
          ? (plan.floor_mm ? t('At {exaggeration}× the highest peak ({height} m) rises {peak} mm; the deepest sea floor sinks {floor} mm.', relief)
            : t('At {exaggeration}× the highest peak ({height} m) rises {peak} mm from a smooth sea.', relief))
          : (plan.floor_mm ? t('At {exaggeration}× an Everest-high peak rises {peak} mm; the deepest sea floor sinks {floor} mm.', relief)
            : t('At {exaggeration}× an Everest-high peak rises {peak} mm from a smooth sea.', relief));
        return `${globe}${size}. ${rise}`;
      }

      function renderPrintPlan() {
        const options = printOptions();
        const globe = options.shape === 'globe';
        node('print-stl-flat-fields')?.classList?.[globe ? 'add' : 'remove']('hidden');
        node('print-stl-globe-fields')?.classList?.[globe ? 'remove' : 'add']('hidden');
        // Only a hollow shell has a wall or anything to drain.
        const solid = options.body === 'solid';
        if (node('print-stl-wall')) node('print-stl-wall').disabled = solid;
        if (node('print-stl-drain')) node('print-stl-drain').disabled = solid;
        const plan = globe ? globePlan(options) : printPlan(options);
        const summary = node('print-stl-plan');
        const button = node('btn-print-stl-export');
        const ok = !plan.error && plan.within_limit;
        if (summary && globe) {
          summary.textContent = plan.error || globeSummary(plan);
          summary.classList?.toggle('is-error', !ok);
        } else if (summary) {
          summary.textContent = plan.error
            ? plan.error
            : !plan.within_limit
              ? t('{triangles} triangles is more than a printer file may hold here. Choose a lower detail.', { triangles: localeNumber(plan.triangles) })
              : t('About {size} mm', { size: plan.size_mm.join(' × ') })
                + (plan.samples ? ' · ' + t('{samples} samples · {triangles} triangles · {bytes}', {
                  samples: plan.samples.join(' × '), triangles: localeNumber(plan.triangles), bytes: formatBytes(plan.bytes) }) : '')
                + '.'
                + (plan.exaggeration ? ' ' + t('Heights exaggerated about {times}×.', { times: localeNumber(plan.exaggeration) }) : '');
          summary.classList?.toggle('is-error', !ok);
        }
        if (button) {
          button.disabled = !ok;
          button.textContent = t('Download {format}', { format: options.format === 'obj' ? 'OBJ' : 'STL' });
        }
        return plan;
      }

      function showPrintSetup(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(t('A printable terrain needs a saved world'),
          t('Open or generate a committed world before exporting terrain.'));
        if (!worldId) return null;
        const modal = mountSheet('print-stl-modal');
        if (!modal) return null;
        modal.dataset.worldId = worldId;
        modal.classList.remove('hidden');
        closeMenu();
        return renderPrintPlan();
      }

      function closePrintSetup() {
        node('print-stl-modal')?.classList?.add('hidden');
      }

      function startPrintDownload(event) {
        event?.preventDefault?.();
        const modal = node('print-stl-modal');
        const worldId = modal?.dataset?.worldId || state.activeWorldId;
        const plan = renderPrintPlan();
        if (!worldId || plan.error || !plan.within_limit) return false;
        const options = printOptions();
        const globe = options.shape === 'globe';
        const keys = globe
          ? ['shape', 'diameter_mm', 'exaggeration', 'sea', 'body', 'wall_mm', 'stand', 'drain', 'split', 'detail']
          : ['width_mm', 'relief_mm', 'base_mm', 'sea', 'detail'];
        const query = keys.map(key => `${key}=${encodeURIComponent(options[key])}`).join('&');
        const kind = options.format === 'obj' ? 'obj' : 'stl';
        if (globe) {
          exportWork('the printable globe',
            () => openExternal(`/api/worlds/${worldId}/export/${kind}?print=solid&${query}`, '_blank'));
          announce('completed', t('Printable globe requested'), globeSummary(plan));
        } else {
          exportWork('the printable terrain',
            () => openExternal(`/api/worlds/${worldId}/export/${kind}?print=solid&${query}`, '_blank'));
          announce('completed', 'Printable terrain requested',
            plan.exaggeration
              ? t('A closed solid of about {size} mm, heights exaggerated about {times}×.', { size: plan.size_mm.join(' × '), times: localeNumber(plan.exaggeration) })
              : t('A closed solid of about {size} mm.', { size: plan.size_mm.join(' × ') }));
        }
        closePrintSetup();
        return true;
      }

      let closerHexBounds = null;

      /* The region: what is on screen when the map is zoomed in, one of the
         world's child maps, or the whole world. */
      function hexRegion() {
        const choice = node('hexcrawl-region')?.value || 'view';
        const round = value => Math.round(value * 100) / 100;
        if (choice.startsWith('child:')) {
          const project = (state.regionalProjectData?.projects || []).find(row => `child:${row.id}` === choice);
          const [south, north, west, east] = project?.bounds || [];
          if (![south, north, west, east].every(Number.isFinite)) return null;
          const start = ((west + 180) % 360 + 360) % 360 - 180;
          return { north: round(Math.min(90, north)), south: round(Math.max(-90, south)),
                   west: round(start), east: round(start + east - west) };
        }
        if (choice !== 'view') return null;
        if (closerHexBounds) return closerHexBounds;
        const bounds = context.visibleBounds?.();
        if (!bounds || ![bounds.north, bounds.south, bounds.west, bounds.east].every(Number.isFinite)
          || !(bounds.south < bounds.north)) return null;
        const span = bounds.east > bounds.west ? bounds.east - bounds.west : bounds.east + 360 - bounds.west;
        if (!(span > 0 && span <= 360)) return null;
        const start = ((bounds.west + 180) % 360 + 360) % 360 - 180;
        return { north: round(Math.min(90, bounds.north)), south: round(Math.max(-90, bounds.south)),
                 west: round(start), east: round(start + span) };
      }

      /* The world's child maps join the region choices while the setup is open. */
      function listChildMaps() {
        const select = node('hexcrawl-region');
        if (!select?.querySelectorAll) return;
        const chosen = select.value;
        for (const option of [...select.querySelectorAll('option[value^="child:"]')]) option.remove();
        for (const project of state.regionalProjectData?.projects || []) {
          const option = doc.createElement('option');
          option.value = `child:${project.id}`;
          option.textContent = t('Working map: {title}', { title: project.title || t('Untitled') });
          select.appendChild(option);
        }
        if ([...select.options].some(option => option.value === chosen)) select.value = chosen;
      }

      function hexIllustrated() {
        return ['png', 'poster'].includes(node('hexcrawl-format')?.value) || (hexVtt() && !hexReference());
      }

      function hexVtt() { return ['dd2vtt', 'foundry', 'atlas'].includes(node('hexcrawl-format')?.value); }
      function hexReference() { return hexVtt() && node('hexcrawl-vtt-map')?.value === 'reference'; }

      function renderHexPlan() {
        const world = state.activeWorldData || {};
        const region = hexRegion();
        const sheet = node('hexcrawl-format')?.value === 'sheet';
        if (node('hexcrawl-sheet-options')) node('hexcrawl-sheet-options').hidden = !sheet;
        // The grid and numbering lay every hexcrawl download but a gridless reference.
        if (node('hexcrawl-grid-options')) node('hexcrawl-grid-options').hidden = hexReference();
        const grid = node('hexcrawl-grid')?.value || 'pointy';
        if (node('hexcrawl-poster-options')) {
          node('hexcrawl-poster-options').hidden = node('hexcrawl-format')?.value !== 'poster';
          const fit = node('hexcrawl-poster-scale')?.value === 'fit';
          for (const id of ['hexcrawl-poster-across', 'hexcrawl-poster-down']) node(id).disabled = !fit;
        }
        const plan = hexPlan(world.planet_radius_km || world.summary?.planet?.radius_km,
          node('hexcrawl-size')?.value, region, grid, world.summary?.planet?.sheet_km || world.flat_world?.sheet_km);
        // A nested sheet reads every hex again, nest × nest finer.
        const nest = sheet ? Number(node('hexcrawl-nest')?.value || 0) : 0;
        if (nest && !plan.error) plan.within_limit = plan.within_limit && plan.hexes * nest * nest <= MAX_HEXES;
        const illustrated = hexIllustrated();
        const picture = illustrated && !plan.error
          ? hexMapPlan(plan.columns, plan.rows, node('hexcrawl-pixels')?.value || 4096,
            node('hexcrawl-format')?.value === 'foundry' ? 50 : HEX_MAP_MIN_PX, grid) : null;
        if (picture && hexVtt()) {
          picture.width -= 2 * picture.margin;
          picture.height -= 2 * picture.margin;
        }
        if (hexVtt() && picture && (Number(node('hexcrawl-pixels')?.value || 4096) > 8192 || picture.width * picture.height > 32000000)) {
          picture.ok = false; picture.reason = t('VTT bundles support at most 8K and 32 million pixels; choose a smaller picture.');
        }
        const reference = hexReference();
        const child = node('hexcrawl-region')?.value?.startsWith('child:');
        const summary = node('hexcrawl-plan');
        const ok = reference ? Boolean(child && region) : !plan.error && plan.within_limit && (!picture || picture.ok);
        const options = node('hexcrawl-illustrated');
        if (options) options.hidden = !illustrated;
        if (node('hexcrawl-player-option')) node('hexcrawl-player-option').hidden = !(illustrated || reference);
        // Pin names follow the pins: without pins there is nothing to name.
        if (node('hexcrawl-pin-names')) node('hexcrawl-pin-names').disabled = !node('hexcrawl-pins')?.checked;
        if (node('hexcrawl-vtt-source')) node('hexcrawl-vtt-source').hidden = !hexVtt();
        if (node('hexcrawl-world-material-option')) node('hexcrawl-world-material-option').hidden = node('hexcrawl-format')?.value !== 'atlas';
        if (node('hexcrawl-world-material')) node('hexcrawl-world-material').disabled = Boolean(node('hexcrawl-players')?.checked);
        if (summary) {
          // A refused size has no count to write (and localeNumber would
          // throw on it, leaving the old count standing beside the error).
          const counted = plan.error ? {}
            : { hexes: localeNumber(plan.hexes), columns: plan.columns, rows: plan.rows };
          let text = plan.error ? plan.error
            : (region
              ? t('{hexes} hexes, {columns} × {rows}, over {north}° to {south}° latitude and {west}° to {east}° longitude.', {
                ...counted, north: decimalText(String(region.north)), south: decimalText(String(region.south)),
                west: decimalText(String(region.west)), east: decimalText(String(region.east)) })
              : t('{hexes} hexes, {columns} × {rows}, over the whole world.', counted))
              + (plan.within_limit ? '' : ` ${t('Over the {limit} limit: use larger hexes or zoom in.', { limit: localeNumber(MAX_HEXES) })}`)
              + (plan.within_limit && node('hexcrawl-region')?.value === 'view' && !region ? ` ${t('Zoom in for a smaller region.')}` : '');
          if (picture && plan.within_limit) {
            const size = { width: localeNumber(picture.width), height: localeNumber(picture.height), hex: picture.hex_px };
            text += ' ' + (!picture.ok ? picture.reason
              : grid === 'square' ? t("Picture {width} × {height} px; set a VTT's square grid to {hex} px (squares).", size)
                : grid === 'flat' ? t("Picture {width} × {height} px; set a VTT's hex grid to {hex} px (flat-top, odd columns shifted south).", size)
                  : t("Picture {width} × {height} px; set a VTT's hex grid to {hex} px (pointy-top, odd rows shifted east).", size));
          }
          if (['foundry', 'atlas'].includes(node('hexcrawl-format')?.value) && !reference) {
            const pins = node('hexcrawl-vtt-pins')?.value || 'sparse';
            text += ` ${t('Hex reference notes are grouped on large maps.')} ${pins === 'none' ? t('Map pins are hidden.') : pins === 'all' ? t('All map pins are included.') : t('Map pins are sparse.')} ${t('All hex references remain in the notes.')}`;
          }
          // Say what a players' copy leaves out while it is chosen.
          if (reference) text = child && region ? t('Saved working map reference: gridless, with geographic positions. No metric distances, walls or lights are assigned.') : t('Choose a saved working map under Region for its reference export.');
          if ((illustrated || reference) && node('hexcrawl-players')?.checked) text += ` ${t("Players' copy: pins marked GM only, hotspots, and story pins and places of power your active campaign has not revealed are left out.")}`;
          else if (node('hexcrawl-format')?.value === 'atlas' && node('hexcrawl-world-material')?.checked) text += ` ${t('Includes saved world maps, city plans, linked lore and structured records, plus the original project for restoring in CartoVox. Atlas edits remain separate from that snapshot.')}`;
          summary.textContent = text;
          summary.classList?.toggle('is-error', !ok);
        }
        const button = node('btn-hexcrawl-export');
        if (button) {
          button.disabled = !ok || hexDownloading;
          button.textContent = hexVtt() ? t('Download VTT bundle') : illustrated ? t('Download hex map') : t('Download hexcrawl');
        }
        if (illustrated && ok) scheduleHexPreview();
        return { plan, region, picture };
      }

      /* The query both downloads and the preview send. */
      function hexQuery(region, preview = false) {
        const size = encodeURIComponent(node('hexcrawl-size').value);
        let query = `size_km=${size}`
          + (region ? `&north=${region.north}&south=${region.south}&west=${region.west}&east=${region.east}` : '');
        // Every download and the preview are laid in the sheet's grid and numbers.
        query += `&grid=${encodeURIComponent(node('hexcrawl-grid')?.value || 'pointy')}`
          + `&numbering=${encodeURIComponent(node('hexcrawl-numbering')?.value || 'ccrr')}`;
        if (node('hexcrawl-format')?.value === 'sheet' && !preview) {
          query += `&nest=${encodeURIComponent(node('hexcrawl-nest')?.value || '0')}`;
        }
        if (hexIllustrated()) {
          const flag = id => (node(id)?.checked ? '1' : '0');
          query += `&format=${preview ? 'png' : node('hexcrawl-format')?.value || 'png'}&px=${encodeURIComponent(node('hexcrawl-pixels')?.value || '4096')}`
            + `&stamps=${encodeURIComponent(node('hexcrawl-stamps')?.value || 'drawn')}`
            + `&names=${flag('hexcrawl-names')}&numbers=${flag('hexcrawl-numbers')}`
            + `&borders=${flag('hexcrawl-borders')}&compass=${flag('hexcrawl-compass')}`
            + `&pins=${flag('hexcrawl-pins')}&pin_names=${flag('hexcrawl-pin-names')}`
            + `&players=${flag('hexcrawl-players')}`;
          if (!preview && node('hexcrawl-format')?.value === 'poster') {
            // world/poster_print.py: one hex to the inch, or fill the pages.
            query += `&paper=${encodeURIComponent(node('hexcrawl-poster-paper').value)}`
              + `&orientation=${encodeURIComponent(node('hexcrawl-poster-orientation').value)}`
              + (node('hexcrawl-poster-scale').value === 'fit'
                ? `&across=${encodeURIComponent(node('hexcrawl-poster-across').value)}&down=${encodeURIComponent(node('hexcrawl-poster-down').value)}`
                : '&scale=hex_inch');
          }
        }
        const choice = node('hexcrawl-region')?.value || '';
        if (hexReference() && !preview) query += `&format=${node('hexcrawl-format').value}&reference=1&project=${encodeURIComponent(choice.slice(6))}&players=${node('hexcrawl-players')?.checked ? '1' : '0'}`;
        // A child map is read as its own map in every format: its refined
        // ground, lakes and rivers, and its pins.
        else if (choice.startsWith('child:')) query += `&project=${encodeURIComponent(choice.slice(6))}`;
        if (hexVtt() && !preview) query += `&pin_mode=${encodeURIComponent(node('hexcrawl-vtt-pins')?.value || 'sparse')}`;
        if (node('hexcrawl-format')?.value === 'atlas' && !preview) query += `&world_material=${node('hexcrawl-world-material')?.checked && !node('hexcrawl-players')?.checked ? '1' : '0'}`;
        return query;
      }

      /* A small painting of the same choices, redrawn a moment after the
         last change; a later change supersedes a preview still on its way. */
      let hexPreviewTimer = null;
      let hexPreviewVersion = 0;
      let hexPreviewUrl = '';
      let hexPreviewMeta = null;
      const setTimeoutFn = context.setTimeout || setTimeout;
      const clearTimeoutFn = context.clearTimeout || clearTimeout;
      function scheduleHexPreview() {
        if (hexPreviewTimer) clearTimeoutFn(hexPreviewTimer);
        hexPreviewTimer = setTimeoutFn(() => { hexPreviewTimer = null; loadHexPreview(); }, 600);
      }

      /* Read the cartovox:hexmap JSON embedded in a preview PNG's tEXt chunk so
         clicking any hex on the preview resolves its exact column and row. */
      function readPngHexMeta(buffer) {
        try {
          const bytes = new Uint8Array(buffer);
          const view = new DataView(buffer);
          let pos = 8;
          const dec = new TextDecoder('latin1');
          const utf8 = new TextDecoder('utf-8');
          while (pos + 12 <= bytes.length) {
            const len = view.getUint32(pos);
            const type = dec.decode(bytes.subarray(pos + 4, pos + 8));
            const start = pos + 8;
            if (type === 'tEXt' && start + len <= bytes.length) {
              const chunk = bytes.subarray(start, start + len);
              const nul = chunk.indexOf(0);
              if (nul > 0 && dec.decode(chunk.subarray(0, nul)) === 'cartovox:hexmap') {
                return JSON.parse(utf8.decode(chunk.subarray(nul + 1)));
              }
            }
            if (type === 'IEND') break;
            pos += 12 + len;
          }
        } catch (_err) { /* ignore */ }
        return null;
      }

      function hexLabelFor(column, row, columns, rows, numbering) {
        const digits = Math.max(2, String(Math.max(columns || 1, rows || 1)).length);
        const pad = n => String(n).padStart(digits, '0');
        if (numbering === 'letters') {
          let letters = '';
          let n = column + 1;
          while (n > 0) {
            const rest = (n - 1) % 26;
            letters = String.fromCharCode(65 + rest) + letters;
            n = Math.floor((n - 1) / 26);
          }
          return `${letters}${pad(row + 1)}`;
        }
        return `${pad(column + 1)}${pad(row + 1)}`;
      }

      function hexCellAtPixel(meta, px, py) {
        if (!meta || !meta.hex_width_px || !meta.first_hex_centre_px) return null;
        const hexW = Number(meta.hex_width_px);
        const radius = hexW / Math.sqrt(3);
        const [x0, y0] = meta.first_hex_centre_px;
        const grid = meta.grid || 'pointy';
        const cols = Number(meta.columns) || 0;
        const rows = Number(meta.rows) || 0;
        let best = null;
        let bestDist = Infinity;
        for (let r = 0; r < rows; r++) {
          for (let c = 0; c < cols; c++) {
            let cx, cy;
            if (grid === 'square') {
              cx = x0 + hexW * c;
              cy = y0 + hexW * r;
            } else if (grid === 'flat') {
              cx = x0 + 1.5 * radius * c;
              cy = y0 + hexW * (r + 0.5 * (c & 1));
            } else {
              cx = x0 + hexW * (c + 0.5 * (r & 1));
              cy = y0 + 1.5 * radius * r;
            }
            const dist = Math.hypot(px - cx, py - cy);
            if (dist < bestDist) {
              bestDist = dist;
              best = { column: c, row: r };
            }
          }
        }
        return best && bestDist <= hexW * 0.8 ? best : null;
      }

      async function loadHexPreview() {
        const modal = node('hexcrawl-modal');
        const worldId = modal?.dataset?.worldId || state.activeWorldId;
        if (!worldId || modal?.classList?.contains('hidden') || !hexIllustrated() || !request) return false;
        const version = ++hexPreviewVersion;
        const image = node('hexcrawl-preview');
        const note = node('hexcrawl-preview-note');
        const figure = image?.parentElement;
        figure?.classList?.add('is-working');
        if (note) note.textContent = t('Painting a preview…');
        try {
          const response = await request(`/api/worlds/${worldId}/export/hexcrawl?${hexQuery(hexRegion(), true)}&preview=1`);
          if (!response.ok) {
            let reason = '';
            try { reason = (await response.json())?.error || ''; } catch (_error) { reason = ''; }
            throw new Error(reason || t('The server answered {status}.', { status: response.status }));
          }
          const blob = await response.blob();
          if (version !== hexPreviewVersion) return false;
          hexPreviewMeta = typeof blob.arrayBuffer === 'function' ? readPngHexMeta(await blob.arrayBuffer()) : null;
          if (hexPreviewUrl) urlApi.revokeObjectURL?.(hexPreviewUrl);
          hexPreviewUrl = urlApi.createObjectURL?.(blob) || '';
          if (image) { image.src = hexPreviewUrl; image.hidden = false; }
          if (note) note.textContent = hexPreviewMeta
            ? t('Click any hex on the preview to select or stamp it.') : '';
          return true;
        } catch (error) {
          if (version === hexPreviewVersion && note) note.textContent = t('No preview: {error}', { error: error.message });
          return false;
        } finally {
          if (version === hexPreviewVersion) figure?.classList?.remove('is-working');
        }
      }

      function showHexSetup(event, options = {}) {
        event?.preventDefault?.();
        const worldId = requireWorld(t('A hexcrawl needs a saved world'),
          t('Open or generate a committed world before exporting a hexcrawl.'));
        if (!worldId) return null;
        const modal = mountSheet('hexcrawl-modal');
        if (!modal) return null;
        modal.dataset.worldId = worldId;
        restoreHexChoices();
        if (options.plan) {
          const {format, grid, km, players} = options.plan;
          node('hexcrawl-format').value = format;
          node('hexcrawl-grid').value = grid;
          node('hexcrawl-size').value = String(km);
          node('hexcrawl-players').checked = players;
          node('hexcrawl-region').selectedIndex = 0;
          node('hexcrawl-vtt-map').value = 'hex';
        }
        listChildMaps();
        closerHexBounds = options.bounds || null;
        if (closerHexBounds) {
          node('hexcrawl-region').value = 'view';
          node('hexcrawl-grid').value = 'pointy';
          if (Number.isFinite(options.km)) node('hexcrawl-size').value = String(options.km);
          if (node('hexcrawl-vtt-map').value === 'reference') node('hexcrawl-vtt-map').value = 'hex';
        }
        if (options.projectId) {
          const select = node('hexcrawl-region');
          const choice = `child:${options.projectId}`;
          if ([...select.options].some(option => option.value === choice)) select.value = choice;
        }
        modal.classList.remove('hidden');
        closeMenu();
        return renderHexPlan();
      }

      function closeHexSetup() {
        node('hexcrawl-modal')?.classList?.add('hidden');
        closerHexBounds = null;
        hexPreviewVersion += 1;
        if (hexPreviewTimer) { clearTimeoutFn(hexPreviewTimer); hexPreviewTimer = null; }
      }

      /* The game master's key, POI stamp and terrain/colour overrides for one
         hex (world/hex_key.py), keyed by the sheet's grid and size and the
         hex's column and row, so it survives rebuilds and renumbering. */
      let hexKeys = null;
      const hexUndoStack = [];
      const EMPTY_HEX_ROW = {title: '', notes: '', gm_only: false, poi: '', terrain: '', colour: ''};
      const keyText = (key, values) => globalThis.AtlasInterfaceLanguage?.t?.(key, values) ?? key;
      function syncHexColourControl() {
        const on = Boolean(node('hexcrawl-key-colour-on')?.checked);
        const picker = node('hexcrawl-key-colour');
        if (picker) picker.disabled = !on;
      }
      function syncHexUndoButton() {
        const undoBtn = node('btn-hexcrawl-key-undo');
        if (undoBtn) undoBtn.disabled = hexUndoStack.length === 0;
      }
      function fillHexKeyForm(row) {
        const current = {...EMPTY_HEX_ROW, ...(row || {})};
        if (node('hexcrawl-key-title')) node('hexcrawl-key-title').value = current.title;
        if (node('hexcrawl-key-notes')) node('hexcrawl-key-notes').value = current.notes;
        if (node('hexcrawl-key-gm')) node('hexcrawl-key-gm').checked = Boolean(current.gm_only);
        if (node('hexcrawl-key-poi')) node('hexcrawl-key-poi').value = current.poi || '';
        if (node('hexcrawl-key-terrain')) node('hexcrawl-key-terrain').value = current.terrain || '';
        if (node('hexcrawl-key-colour-on')) node('hexcrawl-key-colour-on').checked = Boolean(current.colour);
        if (node('hexcrawl-key-colour') && current.colour) node('hexcrawl-key-colour').value = current.colour;
        syncHexColourControl();
      }
      function readHexKeyForm() {
        return {
          title: node('hexcrawl-key-title')?.value || '',
          notes: node('hexcrawl-key-notes')?.value || '',
          gm_only: Boolean(node('hexcrawl-key-gm')?.checked),
          poi: node('hexcrawl-key-poi')?.value || '',
          terrain: node('hexcrawl-key-terrain')?.value || '',
          colour: node('hexcrawl-key-colour-on')?.checked ? (node('hexcrawl-key-colour')?.value || '') : '',
        };
      }
      function hexKeyAddress() {
        const text = String(node('hexcrawl-key-hex')?.value || '').trim().toUpperCase();
        const lettered = /^([A-Z]{1,3})(\d{1,5})$/.exec(text);
        let column, row;
        if (lettered) {
          column = [...lettered[1]].reduce((sum, letter) => sum * 26 + letter.charCodeAt(0) - 64, 0);
          row = Number(lettered[2]);
        } else if (/^\d{4,10}$/.test(text) && text.length % 2 === 0) {
          column = Number(text.slice(0, text.length / 2)); row = Number(text.slice(text.length / 2));
        } else return null;
        if (!(column >= 1 && row >= 1)) return null;
        const grid = node('hexcrawl-grid')?.value || 'pointy';
        return `${grid}:${String(Number(node('hexcrawl-size')?.value))}:${column}:${row}`;
      }
      async function loadHexKey(force = false) {
        const worldId = node('hexcrawl-modal')?.dataset?.worldId || state.activeWorldId;
        if (!worldId || (!force && !node('hexcrawl-key')?.open)) return;
        try {
          const response = await request(`/api/worlds/${worldId}/hex-keys`);
          hexKeys = await response.json();
          if (!response.ok) throw Error(hexKeys.error || t('The hex key could not be read.'));
          const row = hexKeys.keys[hexKeyAddress()] || EMPTY_HEX_ROW;
          fillHexKeyForm(row);
          syncHexUndoButton();
          node('hexcrawl-key-status').textContent = keyText('{count} hexes have a key in this world.', {count: Object.keys(hexKeys.keys).length});
        } catch (error) { node('hexcrawl-key-status').textContent = error.message; }
      }
      async function commitHexRow(worldId, key, label, nextRow, {recordUndo = true} = {}) {
        if (!hexKeys) await loadHexKey(true);
        const before = {...EMPTY_HEX_ROW, ...(hexKeys?.keys?.[key] || {})};
        const response = await request(`/api/worlds/${worldId}/hex-keys`, {method: 'PATCH', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({revision: hexKeys?.revision ?? 0, key, ...nextRow})});
        const value = await response.json();
        if (!response.ok) throw Error(value.error || t('The hex key could not be saved.'));
        hexKeys = value;
        if (recordUndo) {
          hexUndoStack.push({worldId, key, label, before});
          if (hexUndoStack.length > 50) hexUndoStack.shift();
        }
        syncHexUndoButton();
        if (hexIllustrated()) loadHexPreview();
        return value;
      }
      async function saveHexKey() {
        const worldId = node('hexcrawl-modal')?.dataset?.worldId || state.activeWorldId;
        const key = hexKeyAddress();
        const label = String(node('hexcrawl-key-hex')?.value || '').trim().toUpperCase();
        if (!key) { node('hexcrawl-key-status').textContent = keyText('Type a hex number as the sheet numbers it, such as 0712 or G12.'); return; }
        try {
          await commitHexRow(worldId, key, label, readHexKeyForm(), {recordUndo: true});
          node('hexcrawl-key-status').textContent = keyText('Saved hex {hex}. The preview and exports carry it.', {hex: label});
        } catch (error) { node('hexcrawl-key-status').textContent = error.message; }
      }
      async function clearHexKey() {
        const worldId = node('hexcrawl-modal')?.dataset?.worldId || state.activeWorldId;
        const key = hexKeyAddress();
        const label = String(node('hexcrawl-key-hex')?.value || '').trim().toUpperCase();
        if (!key) { node('hexcrawl-key-status').textContent = keyText('Type a hex number as the sheet numbers it, such as 0712 or G12.'); return; }
        try {
          await commitHexRow(worldId, key, label, {...EMPTY_HEX_ROW}, {recordUndo: true});
          fillHexKeyForm(EMPTY_HEX_ROW);
          node('hexcrawl-key-status').textContent = keyText('Cleared hex {hex}.', {hex: label});
        } catch (error) { node('hexcrawl-key-status').textContent = error.message; }
      }
      async function undoHexKey() {
        const step = hexUndoStack.pop();
        syncHexUndoButton();
        if (!step) return;
        try {
          await commitHexRow(step.worldId, step.key, step.label, step.before, {recordUndo: false});
          if (node('hexcrawl-key-hex')) node('hexcrawl-key-hex').value = step.label;
          fillHexKeyForm(step.before);
          node('hexcrawl-key-status').textContent = keyText('Undid last change to hex {hex}.', {hex: step.label});
        } catch (error) {
          hexUndoStack.push(step);
          syncHexUndoButton();
          node('hexcrawl-key-status').textContent = error.message;
        }
      }
      async function onHexPreviewClick(event) {
        const img = node('hexcrawl-preview');
        const worldId = node('hexcrawl-modal')?.dataset?.worldId || state.activeWorldId;
        if (!img || !hexPreviewMeta || !worldId) return;
        const rect = img.getBoundingClientRect();
        const natW = img.naturalWidth || hexPreviewMeta.width_px || 1;
        const natH = img.naturalHeight || hexPreviewMeta.height_px || 1;
        const scale = Math.min(rect.width / natW, rect.height / natH);
        const drawnW = natW * scale;
        const drawnH = natH * scale;
        const offX = (rect.width - drawnW) / 2;
        const offY = (rect.height - drawnH) / 2;
        const px = (event.clientX - rect.left - offX) / scale;
        const py = (event.clientY - rect.top - offY) / scale;
        const hit = hexCellAtPixel(hexPreviewMeta, px, py);
        if (!hit) return;
        const numbering = node('hexcrawl-numbering')?.value || 'ccrr';
        const label = hexLabelFor(hit.column, hit.row, hexPreviewMeta.columns, hexPreviewMeta.rows, numbering);
        if (node('hexcrawl-key')) node('hexcrawl-key').open = true;
        if (node('hexcrawl-key-hex')) node('hexcrawl-key-hex').value = label;
        const key = `${hexPreviewMeta.grid || 'pointy'}:${String(Number(hexPreviewMeta.size_km))}:${hit.column + 1}:${hit.row + 1}`;
        if (!hexKeys) await loadHexKey(true);
        if (node('hexcrawl-click-stamp')?.checked) {
          const existing = {...EMPTY_HEX_ROW, ...(hexKeys?.keys?.[key] || {})};
          const chosen = readHexKeyForm();
          const nextRow = {...existing, poi: chosen.poi, terrain: chosen.terrain, colour: chosen.colour};
          try {
            await commitHexRow(worldId, key, label, nextRow, {recordUndo: true});
            node('hexcrawl-key-status').textContent = keyText('Stamped hex {hex}.', {hex: label});
          } catch (error) { node('hexcrawl-key-status').textContent = error.message; }
          return;
        }
        fillHexKeyForm(hexKeys?.keys?.[key] || EMPTY_HEX_ROW);
        node('hexcrawl-key-status').textContent = keyText('Selected hex {hex}.', {hex: label});
      }

      /* The keyed booklet alone as a PDF, the GM's or the players', laid on
         the sheet the setup describes (world/hex_key.py booklet_pdf). */
      function printHexKey(event, players) {
        event?.preventDefault?.();
        const worldId = node('hexcrawl-modal')?.dataset?.worldId || state.activeWorldId;
        const region = hexRegion();
        const { plan } = renderHexPlan();
        if (!worldId || plan.error || !plan.within_limit) return false;
        const choice = node('hexcrawl-region')?.value || '';
        const query = `size_km=${encodeURIComponent(node('hexcrawl-size').value)}`
          + (region ? `&north=${region.north}&south=${region.south}&west=${region.west}&east=${region.east}` : '')
          + `&grid=${encodeURIComponent(node('hexcrawl-grid')?.value || 'pointy')}`
          + `&numbering=${encodeURIComponent(node('hexcrawl-numbering')?.value || 'ccrr')}`
          + (choice.startsWith('child:') ? `&project=${encodeURIComponent(choice.slice(6))}` : '')
          + `&format=key&players=${players ? '1' : '0'}`;
        exportWork('the hex key booklet', () => openExternal(`/api/worlds/${worldId}/export/hexcrawl?${query}`, '_blank'));
        return true;
      }

      function startHexDownload(event) {
        event?.preventDefault?.();
        const worldId = node('hexcrawl-modal')?.dataset?.worldId || state.activeWorldId;
        const { plan, region, picture } = renderHexPlan();
        if (!worldId || (!hexReference() && (plan.error || !plan.within_limit || (picture && !picture.ok)))) return false;
        rememberHexChoices();
        if (hexVtt()) return downloadVttMap(worldId, hexQuery(region));
        const url = `/api/worlds/${worldId}/export/hexcrawl?${hexQuery(region)}`;
        if (picture) {
          exportWork('the hex map', () => openExternal(url, '_blank'));
          announce('completed', 'Hex map requested',
            t('{hexes} hexes painted as a {width} × {height} px picture, each hex {size} px across.', {
              hexes: localeNumber(plan.hexes), width: localeNumber(picture.width),
              height: localeNumber(picture.height), size: picture.hex_px }));
        } else {
          exportWork('the hexcrawl sheet', () => openExternal(url, '_blank'));
          announce('completed', 'Hexcrawl requested', t('{hexes} hexes as a table, a hex map and a note on how they were read.', { hexes: localeNumber(plan.hexes) }));
        }
        closeHexSetup();
        return true;
      }

      let hexDownloading = false;
      async function downloadVttMap(worldId, query) {
        if (hexDownloading || !request || (hexReference() && !node('hexcrawl-region')?.value?.startsWith('child:'))) return false;
        hexDownloading = true;
        const button = node('btn-hexcrawl-export');
        if (button) button.disabled = true;
        const format = node('hexcrawl-format').value;
        let failure = '';
        try {
          return await exportWork('the VTT map', async () => {
            if (context.flushDocuments && await context.flushDocuments() === false) {
              announce('failed', 'VTT export paused', 'Save the pending map edits before exporting.'); return false;
            }
            const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/export/vtt-map?${query}`);
            const blob = await Helpers.binaryExport(response, t('The server answered {status}.', { status: response.status }));
            const url = urlApi.createObjectURL(blob);
            const served = attachmentName(response, format === 'atlas' ? `${worldId}.atlas-collection.zip` : `${worldId}_${format}_map.zip`);
            try { const link = doc.createElement('a'); link.href = url; link.download = served; link.click(); }
            finally { urlApi.revokeObjectURL(url); }
            announce('completed', 'VTT map downloaded', 'Read the included installation and grid-calibration notes before using the map.');
            if (node('hexcrawl-modal')?.dataset?.worldId === worldId) closeHexSetup();
            return true;
          });
        } catch (error) {
          failure = error.message;
          announce('unavailable', 'VTT export could not finish', failure);
          return false;
        } finally {
          hexDownloading = false; if (button) renderHexPlan();
          if (failure && node('hexcrawl-modal')?.dataset?.worldId === worldId && node('hexcrawl-plan')) {
            node('hexcrawl-plan').textContent = failure;
            node('hexcrawl-plan').classList?.add('is-error');
          }
        }
      }

      function exportKml(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('KML export needs a saved world'),
          t('Open or generate a committed world before exporting it.'));
        if (worldId) {
          exportWork('the KML places, roads and deposits', () => openExternal(`/api/worlds/${worldId}/export/kml`, '_blank'));
        }
      }

      /* One file of layers (land, capitals, roads, rivers, …) in the world's
         own spherical CRS, for QGIS and ArcGIS. */
      function exportGeoPackage(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('GeoPackage export needs a saved world'),
          t('Open or generate a committed world before exporting it.'));
        if (worldId) {
          const query = ringQuery();
          return exportWork('the GeoPackage', async () => {
            const response = await request(`/api/worlds/${worldId}/export/gpkg${query}`);
            const blob = await Helpers.binaryExport(response, t('Could not export {name}', { name: t('GeoPackage') }));
            const served = attachmentName(response, `${exportStem(worldId)}_features.gpkg`);
            Helpers.saveBlob(blob, served, { document: doc, URL: urlApi });
          });
        }
      }

      /* A treasure map handout (world/treasure_map.py): a hoard or a named
         place, a trail from the nearest landmark, clues from what is really
         there. Built here on first use, so the page carries no markup for it. */
      let treasureDialog = null;
      function treasureControl(label, control) {
        const wrap = doc.createElement('label');
        const caption = doc.createElement('span');
        caption.textContent = label;
        wrap.append(caption, control);
        return wrap;
      }
      function treasureSelect(id, rows) {
        const select = doc.createElement('select');
        select.id = id;
        for (const [value, label] of rows) {
          const option = doc.createElement('option');
          option.value = value;
          option.textContent = label;
          select.append(option);
        }
        return select;
      }
      function treasureCheck(id, label, checked) {
        const input = doc.createElement('input');
        input.type = 'checkbox';
        input.id = id;
        input.checked = checked;
        const wrap = doc.createElement('label');
        const caption = doc.createElement('span');
        caption.textContent = label;
        wrap.append(input, caption);
        return wrap;
      }
      function buildTreasureDialog() {
        const dialog = doc.createElement('dialog');
        dialog.id = 'treasure-map-dialog';
        dialog.className = 'treasure-map-dialog';
        dialog.setAttribute('aria-labelledby', 'treasure-map-title');
        const heading = doc.createElement('h2');
        heading.id = 'treasure-map-title';
        heading.textContent = t('Treasure map');
        const intro = doc.createElement('p');
        intro.className = 'side-note';
        intro.textContent = t('A small torn map with a trail from the nearest named place to an X, and clues written from what is really there. The players\' copy leaves out the spot\'s coordinates and what is buried there.');
        const spot = doc.createElement('select');
        spot.id = 'treasure-map-spot';
        const variation = doc.createElement('input');
        variation.type = 'number';
        variation.id = 'treasure-map-seed';
        variation.min = '1';
        variation.max = '9999';
        variation.value = '1';
        const status = doc.createElement('p');
        status.id = 'treasure-map-status';
        status.setAttribute('role', 'status');
        const download = doc.createElement('button');
        download.type = 'button';
        download.className = 'btn btn-primary btn-sm';
        download.id = 'treasure-map-download';
        download.textContent = t('Download treasure map');
        /* The app's dialog shape, as the game engine pack's beside it: a
           head with its × in the corner, a body and a foot. Appended to the
           body with no head, the dialog drew in the browser's own white
           frame and native controls (fresh-eyes walk, Delta V16). */
        const close = doc.createElement('button');
        close.type = 'button';
        close.className = 'close-modal';
        close.textContent = '×';
        close.setAttribute('data-panel-close', '');
        close.setAttribute('aria-label', t('Close Treasure map'));
        const head = doc.createElement('div');
        head.className = 'modal-head';
        const titles = doc.createElement('div');
        const eyebrow = doc.createElement('span');
        eyebrow.className = 'eyebrow';
        eyebrow.textContent = t('Export');
        titles.append(eyebrow, heading);
        head.append(titles, close);
        const row = doc.createElement('div');
        row.className = 'modal-foot treasure-map-foot';
        row.append(download, status);
        const fields = doc.createElement('div');
        fields.className = 'treasure-map-fields';
        fields.append(
          treasureControl(t('Mark'), spot),
          treasureControl(t('Look'), treasureSelect('treasure-map-style', [['paper', t('Old paper')], ['ink', t('Clean ink')]])),
          treasureControl(t('Edges'), treasureSelect('treasure-map-edges', [['torn', t('Torn')], ['burnt', t('Burnt')], ['clean', t('Clean')]])),
          treasureControl(t('File'), treasureSelect('treasure-map-format', [['png', 'PNG'], ['pdf', 'PDF']])),
          treasureControl(t('Variation'), variation),
          treasureCheck('treasure-map-stains', t('Stains'), true),
          treasureCheck('treasure-map-script', t('Title in a tongue\'s script'), true),
          treasureCheck('treasure-map-players', t('Players\' copy'), false));
        const body = doc.createElement('div');
        body.className = 'modal-body treasure-map-body';
        body.append(intro, fields);
        dialog.append(head, body, row);
        close.addEventListener('click', () => dialog.close());
        // The Export menu item that opened it went with the menu: the focus
        // goes back to the Export button.
        dialog.addEventListener('close', () => {
          if (!doc.activeElement || doc.activeElement === doc.body || !doc.activeElement.getClientRects?.().length) {
            node('btn-export-dropdown')?.focus?.();
          }
        });
        download.addEventListener('click', downloadTreasureMap);
        (doc.getElementById?.('app') || doc.body).append(dialog);
        return dialog;
      }
      /* The Props Studio (web/props-studio.js), opened on the kind the
         Export chip names. */
      function showPropsStudio(event, kind) {
        event?.preventDefault?.();
        const worldId = requireWorld(t('Props need a saved world'),
          t('Open or generate a committed world before printing props from it.'));
        if (!worldId) return;
        closeMenu();
        globalThis.AtlasPropsStudio?.open({document: doc, worldId, kind, fetch: request});
      }
      async function showTreasureSetup(event) {
        event?.preventDefault?.();
        const worldId = requireWorld('A treasure map needs a saved world',
          'Open or generate a committed world before drawing a treasure map.');
        if (!worldId) return;
        closeMenu();
        treasureDialog ||= buildTreasureDialog();
        treasureDialog.dataset.worldId = worldId;
        const spot = node('treasure-map-spot'), status = node('treasure-map-status');
        spot.replaceChildren();
        status.textContent = t('Reading the hoards and places…');
        // Until the marks arrive the Mark list is empty: a Download pressed
        // then asked the server for no spot and came back with an error.
        node('treasure-map-download').disabled = true;
        if (!treasureDialog.open) treasureDialog.showModal?.();
        try {
          const response = await request(`/api/worlds/${worldId}/treasure-map?spots=1`);
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || t('The treasure map could not be drawn.'));
          if (treasureDialog.dataset.worldId !== worldId) return;
          for (const [label, rows] of [[t('Hoards'), data.hoards], [t('Places'), data.places]]) {
            if (!rows.length) continue;
            const group = doc.createElement('optgroup');
            group.label = label;
            for (const row of rows) {
              const option = doc.createElement('option');
              option.value = row.id;
              option.textContent = row.name;
              group.append(option);
            }
            spot.append(group);
          }
          const script = node('treasure-map-script');
          script.disabled = !data.script;
          if (!data.script) script.checked = false;
          status.textContent = data.hoards.length
            ? t('{count} hoards from the landmarks overlay, then every named place.', {count: data.hoards.length})
            : t('This world has no hoards yet; mark a named place instead.');
          node('treasure-map-download').disabled = !spot.options.length;
        } catch (error) { status.textContent = error.message; }
      }
      async function downloadTreasureMap() {
        const worldId = treasureDialog.dataset.worldId;
        const value = id => node(id).value;
        const flag = id => (node(id).checked ? '1' : '0');
        const query = new URLSearchParams({site: value('treasure-map-spot'), style: value('treasure-map-style'),
          edges: value('treasure-map-edges'), format: value('treasure-map-format'), seed: value('treasure-map-seed') || '1',
          stains: flag('treasure-map-stains'), script: flag('treasure-map-script'), players: flag('treasure-map-players')});
        const status = node('treasure-map-status');
        status.textContent = t('Drawing the treasure map…');
        try {
          await trackWork(async () => {
            const response = await request(`/api/worlds/${worldId}/treasure-map?${query}`);
            const blob = await Helpers.binaryExport(response, t('The treasure map could not be drawn.'));
            const href = urlApi.createObjectURL(blob);
            try {
              const link = doc.createElement('a');
              link.href = href;
              link.download = `treasure-map${query.get('players') === '1' ? '-players' : ''}.${query.get('format')}`;
              link.click?.();
            } finally { urlApi.revokeObjectURL?.(href); }
          }, {control: node('treasure-map-download'), working: t('Drawing…')});
          status.textContent = t('Treasure map downloaded.');
        } catch (error) { status.textContent = error.message; }
      }

      async function exportFoundryModule(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(t('Foundry export needs a saved world'),
          t('Open a committed world before exporting its saved maps and gazetteer.'));
        const query = ringQuery('?');
        if (worldId) await exportWork('the Foundry world module', async () => {
          if (context.flushDocuments && !await context.flushDocuments()) {
            announce('unavailable', 'Map changes could not be saved',
              'Return to Render Studio to retry saving before exporting the Foundry module.');
            return;
          }
          const response = await request(`/api/worlds/${worldId}/export/foundry-module${query}`);
          const blob = await Helpers.binaryExport(response, t('The Foundry module could not be created'));
          const href = urlApi.createObjectURL(blob);
          const served = attachmentName(response, `${worldId}_foundry_module.zip`);
          try {
            const link = doc.createElement?.('a');
            if (!link) throw new Error(t('The browser could not create the download'));
            link.href = href;
            link.download = served;
            link.click?.();
            announce('completed', 'Foundry module downloaded',
              'Extract the module into Foundry Data/modules, enable it and import as the active GM.');
          } finally { urlApi.revokeObjectURL?.(href); }
        }).catch(error => {
          announce('failed', t('The Foundry module could not be created'), error.message);
        });
      }

      let bibleRequest = 0;
      async function previewBible() {
        const requestId = ++bibleRequest;
        const details = node('world-bible-contents');
        if (!details?.open) return;
        const host = details.querySelector('[role="status"]');
        const world = state.activeWorldId;
        const players = node('world-bible-players').checked;
        const exclusions = node('world-bible-private');
        exclusions.hidden = !players;
        exclusions.textContent = t('Private notes, unrevealed places and unpublished events are excluded.');
        host.textContent = t('Loading…');
        const query = new URLSearchParams({preview: '1', players: players ? '1' : '0',
          language: doc.documentElement.lang || 'en'});
        try {
          const response = await request(`/api/worlds/${encodeURIComponent(world)}/export/world-bible?${query}`);
          const data = await response.json();
          if (requestId !== bibleRequest || world !== state.activeWorldId) return;
          host.textContent = data.error ? globalThis.AtlasInterfaceLanguage?.say?.(data.i18n?.error, data.error) || data.error : t('Atlas');
          for (const section of data.sections || []) {
            const line = doc.createElement('p');
            line.textContent = [t(section.name) + ' (' + localeNumber(section.count) + ')', ...section.sample].join(' · ');
            host.append(line);
          }
        } catch (error) {
          if (requestId === bibleRequest) host.textContent = error.message;
        }
      }

      function openWorldBible(event) {
        event?.preventDefault?.();
        if (!requireWorld(t('The bound atlas needs a saved world'),
          t('Open or generate a committed world before exporting it.'))) return;
        const dialog = node('world-bible-dialog');
        const details = node('world-bible-contents');
        if (details) details.open = false;
        if (!dialog.open) dialog.showModal();
      }

      async function exportWorldBible(event) {
        event.preventDefault();
        const worldId = state.activeWorldId;
        if (!worldId) return;
        const format = node('world-bible-format').value;
        const query = new URLSearchParams({format, players: node('world-bible-players').checked ? '1' : '0',
          language: doc.documentElement.lang || 'en'});
        node('world-bible-dialog').close();
        await Helpers.warnUndrawableScripts?.(worldId, {}, request, doc);
        try {
          await exportWork('the World Bible', async () => {
            const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/export/world-bible?${query}`);
            const blob = await Helpers.binaryExport(response, t('Could not bind the World Bible.'));
            const href = urlApi.createObjectURL(blob);
            try {
              const link = doc.createElement('a');
              link.href = href;
              link.download = attachmentName(response, `world-bible.${format}`);
              link.click();
              announce('completed', t('World Bible downloaded.'), '');
            } finally {
              urlApi.revokeObjectURL?.(href);
            }
          });
        } catch (error) {
          announce('failed', t('Could not bind the World Bible.'), error.message);
        }
      }

      /* The offline web map, for the author or the open campaign's players:
         what it holds, how big and how long, then made in the background
         (web-exports.js). One at a time; opening the dialog again while one
         is made shows how far it is. */
      let webMap = null;
      let webMapAsked = 0;

      async function exportOfflineMap(event, players) {
        event?.preventDefault?.();
        const worldId = requireWorld(t('The interactive map needs a saved world'),
          t('Open or generate a committed world before exporting it.'));
        const dialog = node('web-map-dialog');
        const maker = globalThis.AtlasWebExports;
        if (!worldId || !dialog || !maker) return;
        if (!webMap) {
          webMap = maker.createExport({
            nodes: { bar: node('web-map-progress'), status: node('web-map-status'), start: node('web-map-start'),
              stop: node('web-map-stop'), link: node('web-map-file') },
            finished: (state, detail) => {
              if (dialog.open) return;
              if (state === 'completed') announce('completed', t('Web map downloaded.'), detail);
              else if (state === 'failed') announce('failed', t('Could not export the web map.'), detail);
            },
          });
          listen(node('web-map-close'), 'click', () => dialog.close());
          listen(node('web-map-start'), 'click', () => webMap.start(dialog.dataset.world, JSON.parse(dialog.dataset.request)));
        }
        if (!dialog.open) dialog.showModal();
        if (webMap.running()) return;
        const ticket = ++webMapAsked;
        const start = node('web-map-start');
        node('web-map-title').textContent = players ? t('Web map for players') : t('Share as a web map');
        node('web-map-sharing').textContent = players
          ? t('This copy uses the active campaign’s player view and fog.')
          : t('This copy includes the author’s gazetteer and timeline.');
        node('web-map-status').textContent = '';
        node('web-map-time').textContent = '';
        node('web-map-file').hidden = true;
        node('web-map-estimate').textContent = t('Estimating…');
        start.disabled = true;
        const query = new URLSearchParams({players: players ? '1' : '0', estimate: '1'});
        try {
          const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/export/offline-web-map?${query}`);
          const size = await response.json().catch(() => ({}));
          if (ticket !== webMapAsked || webMap.running()) return;
          if (!response.ok) {
            throw Error(globalThis.AtlasInterfaceLanguage?.say(size.i18n?.error, size.error)
              || t('Could not export the web map.'));
          }
          dialog.dataset.world = worldId;
          dialog.dataset.request = JSON.stringify({kind: 'web-map', players: Boolean(players),
            campaign: size.campaign || '', language: doc.documentElement.lang || 'en'});
          node('web-map-estimate').textContent = t('Estimated ZIP size: {low}–{high} MB for {layers} map layers.', {
            low: size.low_mib, high: size.high_mib, layers: size.layers,
          });
          node('web-map-time').textContent = maker.timeText(size);
          start.disabled = false;
        } catch (error) {
          if (ticket !== webMapAsked) return;
          node('web-map-estimate').textContent = error.message || t('Could not export the web map.');
        }
      }

      function exportInteractive(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('The interactive map needs a saved world'),
          t('Open or generate a committed world before exporting it.'));
        if (worldId) {
          const body = ringQuery('&');
          exportWork('the interactive map',
            () => openExternal(`/api/worlds/${worldId}/export/interactive?source=relief${body}`, '_blank'));
        }
      }

      function exportTiles(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('Map tiles need a saved world'),
          t('Open or generate a committed world before exporting it.'));
        if (worldId) {
          const body = ringQuery('&');
          exportWork('the map tiles',
            () => openExternal(`/api/worlds/${worldId}/export/mbtiles?source=relief${body}`, '_blank'));
        }
      }

      /* The same tiles as {z}/{x}/{y}.jpg folders in a zip, for a web map
         or a static host (world/mbtiles.py build_xyz). */
      function exportTileFolders(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('Map tiles need a saved world'),
          t('Open or generate a committed world before exporting it.'));
        if (worldId) {
          const body = ringQuery('&');
          exportWork('the map tiles',
            () => openExternal(`/api/worlds/${worldId}/export/xyz-tiles?source=relief${body}`, '_blank'));
        }
      }

      /* The everyday deliverables in one zip (studio_routes/world_exports.py
         MAP_PACK): relief and biome pictures, the vector map as SVG and PDF,
         GeoJSON, GeoPackage, KML, map tiles and a 16-bit heightmap. */
      function exportMapPack(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('A map pack needs a saved world'),
          t('Open or generate a committed world before exporting it.'));
        if (worldId) {
          exportWork('the map pack',
            () => openExternal(`/api/worlds/${worldId}/export/map-pack`, '_blank'));
        }
      }

      function exportGeoJson(event, selection = 'all') {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('GeoJSON export needs a saved world'),
          t('Open or generate a committed world before exporting it.'));
        if (worldId) {
          const params = new URLSearchParams();
          if (['rivers', 'outline'].includes(selection)) params.set('features', selection);
          // A two-sided disc exports the face open on its map.
          const face = globalThis.AtlasContinentMaps?.instance?.disc?.()?.face;
          if (face) params.set('face', face);
          const ringId = exportRingId();
          if (ringId) params.set('ring', ringId);
          const query = params.toString() ? `?${params}` : '';
          exportWork('the GeoJSON features',
            () => openExternal(`/api/worlds/${worldId}/export/geojson${query}`, '_blank'));
        }
      }

      function pdfOptions() {
        return {
          page: node('atlas-pdf-page')?.value || 'a4',
          labelled: node('atlas-pdf-labels')?.value !== 'unlabelled',
          edges: node('atlas-pdf-edges')?.value === 'bleed' ? 'bleed' : 'margins',
          colour: node('atlas-pdf-colour')?.value === 'cmyk' ? 'cmyk' : 'srgb',
          allowOlder: Boolean(node('atlas-pdf-older')?.checked),
        };
      }

      /* What tells two bindings of one paper apart, as the server names them. */
      function pdfSuffix(options) {
        return `${options.labelled ? '' : '-unlabelled'}${options.edges === 'bleed' ? '-print' : ''}`
          + `${options.colour === 'cmyk' ? '-cmyk' : ''}`;
      }

      function showPdfSetup(worldId) {
        const modal = mountSheet('atlas-pdf-modal');
        if (!modal) return;
        modal.dataset.worldId = worldId;
        modal.dataset.interactionState = 'idle';
        modal.classList.remove('hidden');
        closeMenu();
      }

      function closePdfSetup() {
        node('atlas-pdf-modal')?.classList?.add('hidden');
      }

      function setPdfStatus(message, error = false) {
        const status = node('atlas-pdf-status');
        if (!status) return;
        status.textContent = message || '';
        status.classList?.toggle('is-error', Boolean(error));
      }

      function clearPdfTimer() {
        if (pdfTimer !== null) clearIntervalFn(pdfTimer);
        pdfTimer = null;
      }

      function drawPdfPage() {
        const select = node('atlas-pdf-example-page');
        const figure = node('atlas-pdf-example');
        if (!select || !figure) return;
        const plate = pdfPlan?.density?.plates?.[select.selectedIndex];
        const worldId = node('atlas-pdf-modal')?.dataset?.worldId || state.activeWorldId;
        figure.hidden = !plate || !worldId;
        if (figure.hidden) return;
        const image = node('atlas-pdf-example-image');
        const [w, h] = pdfPlan.page_mm;
        image.style.aspectRatio = plate.pixels[0] >= plate.pixels[1] ? h / w : w / h;
        const path = [pdfPlan.region_book ? 'region-book' : 'plates', plate.file].map(encodeURIComponent).join('/');
        const rev = encodeURIComponent(pdfPlan.source_fingerprint || '');
        image.src = `/api/worlds/${encodeURIComponent(worldId)}/plate-preview/${path}?w=360&rev=${rev}`;
      }

      function renderPdfPlan(plan) {
        pdfPlan = plan;
        const pages = node('atlas-pdf-example-page');
        if (pages) {
          const previous = pages.selectedIndex;
          const numbers = new Map(plan.plate_numerals?.map(row => [row.file, row.page]));
          pages.replaceChildren(...(plan.density?.plates || []).map(row => {
            const option = doc.createElement('option');
            option.textContent = [numbers.get(row.file), row.title || row.file].filter(Boolean).join(' · ');
            return option;
          }));
          if (previous >= 0 && previous < pages.options.length) pages.selectedIndex = previous;
          drawPdfPage();
        }
        const hasPlates = plan.available ?? Boolean(plan.plates);
        const fresh = node('atlas-pdf-freshness');
        // A region's book is always drawn from its map as it is.
        const book = plan.region_book;
        if (fresh) fresh.textContent = book ? say(book.i18n?.message, book.message) : plan.freshness?.message || '';
        for (const id of ['atlas-pdf-older', 'atlas-pdf-older-help']) {
          const row = node(id);
          if (row) (row.closest?.('label') || row).hidden = Boolean(book);
        }
        const provenance = node('atlas-pdf-provenance');
        if (provenance) provenance.textContent = [
          ...(plan.freshness?.plates || []).map(row => `${row.title || row.file}: ${row.status.replace('_', ' ')}. ${row.reason}${row.saved_at ? ` Saved ${row.saved_at}.` : ''}`),
          ...(plan.saved_editions || []).map(row => `${row.file}: ${row.status} edition (${row.edition}).`),
        ].join('\n');
        node('btn-atlas-pdf-refresh')?.classList?.toggle('hidden', !plan.freshness?.can_refresh || plan.ready);
        const pageName = String(plan.page || '').toUpperCase();
        const dimensions = Array.isArray(plan.page_mm)
          ? ' · ' + (plan.edges === 'bleed'
            ? t('{size} mm trim, {bleed} mm bleed and crop marks', { size: plan.page_mm.join(' × '), bleed: plan.bleed_mm })
            : `${plan.page_mm.join(' × ')} mm`)
          : '';
        const title = node('atlas-pdf-plan-title');
        if (title) title.textContent = hasPlates
          ? `${plan.world} · ${pageName}${dimensions}`
          : plan.world ? t('{world} has no illustrated plates to bind', { world: plan.world })
            : t('This world has no illustrated plates to bind');
        const summary = node('atlas-pdf-plan-summary');
        const contents = { pages: plan.pages, plates: plan.plates,
          places: localeNumber(Number(plan.gazetteer?.entries)) };
        if (summary) summary.textContent = hasPlates
          ? (plan.gazetteer?.pages
            ? (plan.plates === 1
              ? t('{pages} pages: 1 map plate, title, contents, a gazetteer of {places} places, and production notes.', contents)
              : t('{pages} pages: {plates} map plates, title, contents, a gazetteer of {places} places, and production notes.', contents))
            : (plan.plates === 1
              ? t('{pages} pages: 1 map plate, title, contents, and production notes.', contents)
              : t('{pages} pages: {plates} map plates, title, contents, and production notes.', contents)))
          // A world built without its plates keeps their framing, and
          // Refresh draws them; telling the author to make an atlas first
          // sent them away from the button that does it.
          : plan.freshness?.can_refresh
            ? t('Its plates are framed but not drawn yet. Refresh sheets and export draws them, then binds the PDF.')
            : t('Create the illustrated atlas first.');
        if (summary && book?.to_draw) summary.textContent += ' ' + say(book.i18n?.message, book.message);
        const counts = plan.counts || {};
        const sheets = node('atlas-pdf-plan-sheets');
        if (sheets) sheets.textContent = hasPlates
          ? (book ? say(book.i18n?.sheets, book.sheets) : t('{world} world · {continent} continent · {region} regional', {
            world: Number(counts.world || 0), continent: Number(counts.continent || 0), region: Number(counts.region || 0) }))
            + ` · ${plan.labelled ? t('named') : t('without labels')}`
          : t('None');
        const size = node('atlas-pdf-plan-size');
        if (size) size.textContent = hasPlates
          ? t('About {size}', { size: formatBytes(plan.estimated_bytes) }) : t('No file yet');
        const density = plan.density || {};
        const densityNode = node('atlas-pdf-plan-density');
        if (densityNode) {
          densityNode.textContent = hasPlates
            ? density.minimum_dpi
              ? (density.reduced_plates
                ? t('Lowest plate {minimum} DPI; highest {maximum} DPI; {count} capped at {ceiling} DPI', {
                  minimum: density.minimum_dpi, maximum: density.maximum_dpi, count: density.reduced_plates, ceiling: density.ceiling_dpi })
                : t('Lowest plate {minimum} DPI; highest {maximum} DPI', { minimum: density.minimum_dpi, maximum: density.maximum_dpi }))
              : t('Density could not be read from the saved plates')
            : '—';
        }
        const limitations = node('atlas-pdf-limitations');
        if (limitations) limitations.textContent = (plan.limitations || []).join(' ');
        /* A copy without the coated-paper profile cannot separate for print,
           and says so beside the choice rather than at the end of a wait. */
        const colour = node('atlas-pdf-colour');
        const cmyk = colour?.querySelector?.('option[value="cmyk"]');
        if (cmyk) cmyk.disabled = plan.cmyk_available === false;
        const unavailable = plan.colour === 'cmyk' && plan.cmyk_available === false;
        if (unavailable) setPdfStatus(t('Print (CMYK) needs the coated-paper colour profile, which is not installed with this copy of CartoVox. Export in screen colour (sRGB) instead.'), true);
        const button = node('btn-atlas-pdf-export');
        if (button) button.disabled = !plan.ready || unavailable;
      }

      async function loadPdfPlan() {
        if (pdfJobWorld) return null;
        const modal = node('atlas-pdf-modal');
        const worldId = modal?.dataset?.worldId || state.activeWorldId;
        if (!worldId) return null;
        const version = ++pdfPlanVersion;
        const example = node('atlas-pdf-example');
        if (example) example.hidden = true;
        const { page, labelled, edges, colour, allowOlder } = pdfOptions();
        if (modal) modal.dataset.interactionState = 'loading';
        const button = node('btn-atlas-pdf-export');
        if (button) button.disabled = true;
        setPdfStatus(t('Reading the saved plates…'));
        try {
          const response = await request(
            `/api/worlds/${worldId}/export/atlas_pdf/plan?page=${encodeURIComponent(page)}`
              + `&labels=${labelled ? 'named' : 'unlabelled'}&edges=${edges}&colour=${colour}${allowOlder ? '&allow_older=1' : ''}`);
          const plan = await response.json();
          if (!initialized || version !== pdfPlanVersion) return null;
          if (!response.ok) throw new Error(plan.error || t('The PDF plan could not be read'));
          renderPdfPlan(plan);
          Helpers.tellUndrawableScripts?.(plan, doc);
          modal.dataset.interactionState = plan.ready ? 'ready' : 'unavailable';
          setPdfStatus('');
          return plan;
        } catch (error) {
          if (!initialized || version !== pdfPlanVersion) return null;
          modal.dataset.interactionState = 'failed';
          setPdfStatus(error.message || t('The PDF plan could not be read.'), true);
          return null;
        }
      }

      /* The reviewed route: plan first, then one explicit download. */
      async function exportPdfAtlas(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('The bound atlas needs a saved world'),
          t('Open or generate a committed world with illustrated plates first.'));
        if (!worldId) return false;
        showPdfSetup(worldId);
        return loadPdfPlan();
      }

      /* The no-setup route retains the prior one-click A4/named behaviour,
         but it now owns visible progress and a real download completion. */
      async function exportPdfAtlasQuick(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('The bound atlas needs a saved world'),
          t('Open or generate a committed world with illustrated plates first.'));
        if (!worldId) return false;
        const page = node('atlas-pdf-page');
        const labels = node('atlas-pdf-labels');
        const edges = node('atlas-pdf-edges');
        if (page) page.value = globalThis.AtlasFormatting?.paperSize?.() || 'a4';
        if (labels) labels.value = 'named';
        if (edges) edges.value = 'margins';
        if (node('atlas-pdf-colour')) node('atlas-pdf-colour').value = 'srgb';
        if (node('atlas-pdf-older')) node('atlas-pdf-older').checked = false;
        showPdfSetup(worldId);
        const plan = await loadPdfPlan();
        if (!plan?.ready) return false;
        return startPdfDownload(worldId, { page: 'a4', labelled: true, edges: 'margins', colour: 'srgb' });
      }

      async function startConfiguredPdf(event, refresh = false) {
        event?.preventDefault?.();
        const modal = node('atlas-pdf-modal');
        const worldId = modal?.dataset?.worldId || state.activeWorldId;
        if (!worldId) return false;
        return startPdfDownload(worldId, {...pdfOptions(), refresh, allowOlder: refresh ? false : pdfOptions().allowOlder});
      }

      async function stopPdfExport() {
        if (!pdfJobWorld) return;
        try {
        const response = await request('/api/generate/cancel', {method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({world_id:pdfJobWorld})});
        if (!response.ok) { const body = await response.json(); setPdfStatus(body.error || t('Could not stop the export.'), true); }
        else setPdfStatus(t('Stopping at the next safe boundary; the previous PDF is kept.'));
        } catch (error) { setPdfStatus(error.message || t('Could not request cancellation. Review Jobs.'), true); }
      }

      async function bindPdfJob(worldId, options, version) {
        const response = await request(`/api/worlds/${worldId}/export/atlas_pdf`, {
          method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({
            page:options.page, labels:options.labelled ? 'named' : 'unlabelled', edges:options.edges,
            colour:options.colour === 'cmyk' ? 'cmyk' : 'srgb', refresh:Boolean(options.refresh), allow_older:Boolean(options.allowOlder),
            source_fingerprint:pdfPlan.source_fingerprint,
          })});
        const started = await response.json();
        if (!response.ok) throw new Error(started.error || t('The export could not start.'));
        pdfJobWorld = started.world_id;
        node('btn-atlas-pdf-stop')?.classList?.remove('hidden');
        for (;;) {
          if (!initialized || version !== pdfExportVersion) throw new Error(t('The export view was closed. The job can be reviewed in Jobs.'));
          const status = await request(`/api/generate/status?world_id=${encodeURIComponent(pdfJobWorld)}`);
          const job = await status.json();
          if (!status.ok) throw new Error(job.error || t('The export progress could not be read. Review Jobs before retrying.'));
          setPdfStatus(t('{step} · {percent}% · {seconds}s elapsed.', { step: job.current_step ? (globalThis.AtlasInterfaceLanguage?.say?.(job.i18n?.current_step, job.current_step) ?? job.current_step) : t('Preparing atlas…'),
            percent: Math.round(Number(job.progress || 0)), seconds: Math.round(Number(job.elapsed || 0)) }));
          if (job.status === 'completed') {
            if (!job.outputs?.atlas_pdf) throw new Error((job.current_step && (globalThis.AtlasInterfaceLanguage?.say?.(job.i18n?.current_step, job.current_step) ?? job.current_step)) || t('The export did not produce a PDF.'));
            return job.outputs.atlas_pdf;
          }
          if (job.status === 'failed' || job.status === 'cancelled') throw new Error(job.error || (job.current_step && (globalThis.AtlasInterfaceLanguage?.say?.(job.i18n?.current_step, job.current_step) ?? job.current_step)) || t('The export stopped; the previous PDF was kept.'));
          await new Promise(resolve => setTimeoutFn(resolve, 700));
        }
      }

      async function startPdfDownload(worldId, options) {
        if (pdfJobWorld || (!options.refresh && pdfPlan && !pdfPlan.ready)) return false;
        const version = ++pdfExportVersion;
        const modal = node('atlas-pdf-modal');
        const button = node('btn-atlas-pdf-export');
        const page = String(options.page || 'a4');
        const labels = options.labelled ? 'named' : 'unlabelled';
        const edges = options.edges === 'bleed' ? 'bleed' : 'margins';
        const colour = options.colour === 'cmyk' ? 'cmyk' : 'srgb';
        const edition = `${options.labelled ? t('named plates') : t('plates without labels')}`
          + (edges === 'bleed' ? ` · ${t('full bleed and crop marks')}` : '')
          + (colour === 'cmyk' ? ` · ${t('print colour (CMYK)')}` : '');
        if (modal) modal.dataset.interactionState = 'loading';
        if (button) {
          button.disabled = true;
          button.textContent = t('Building PDF…');
        }
        const started = now();
        const updateElapsed = () => {
          const elapsed = Math.max(0, Math.floor((now() - started) / 1000));
          setPdfStatus(t('Binding the saved plates… {seconds}s elapsed. You can close this dialog; the download will still finish.', { seconds: elapsed }));
        };
        clearPdfTimer();
        updateElapsed();
        if (!pdfPlan?.source_fingerprint) pdfTimer = setIntervalFn(updateElapsed, 1000);
        for (const id of ['atlas-pdf-page','atlas-pdf-labels','atlas-pdf-edges','atlas-pdf-colour','atlas-pdf-older','btn-atlas-pdf-refresh','btn-atlas-pdf-review']) {
          if (node(id)) node(id).disabled = true;
        }
        announce('progress', 'Binding the atlas',
          `${page.toUpperCase()} · ${edition}`,
          'The download starts when the PDF is complete.');
        try {
          const completed = pdfPlan?.source_fingerprint ? await bindPdfJob(worldId, {...options, page, edges, colour}, version) : null;
          const response = await request(
            `/api/worlds/${worldId}/export/atlas_pdf?page=${encodeURIComponent(page)}`
              + `&labels=${labels}&edges=${edges}&colour=${colour}${completed ? `&saved=1&source_fingerprint=${encodeURIComponent(completed.source_fingerprint)}` : ''}${options.allowOlder ? '&allow_older=1' : ''}`);
          const blob = await Helpers.binaryExport(response, t('The PDF could not be created.'));
          if (!initialized || version !== pdfExportVersion) return false;
          const href = urlApi.createObjectURL(blob);
          const link = doc.createElement?.('a');
          if (!link) throw new Error(t('The browser could not create the download'));
          link.href = href;
          const served = attachmentName(response, `${worldId}_atlas_${page}${pdfSuffix({ ...options, edges, colour })}.pdf`);
          link.download = served;
          link.click?.();
          urlApi.revokeObjectURL?.(href);
          if (modal) modal.dataset.interactionState = 'completed';
          setPdfStatus(t('Downloaded {name} · {size}.', { name: link.download, size: formatBytes(blob.size) }));
          announce('completed', 'Atlas PDF downloaded',
            `${page.toUpperCase()} · ${edition} · ${formatBytes(blob.size)}.`);
          return true;
        } catch (error) {
          if (!initialized || version !== pdfExportVersion) return false;
          if (modal) modal.dataset.interactionState = 'failed';
          setPdfStatus(error.message || t('The PDF could not be created.'), true);
          announce('failed', 'Atlas PDF was not created',
            error.message || 'The export failed.',
            'The saved plates were not changed. Review the plan and try again.');
          return false;
        } finally {
          if (version === pdfExportVersion) {
            pdfJobWorld = null;
            node('btn-atlas-pdf-stop')?.classList?.add('hidden');
            for (const id of ['atlas-pdf-page','atlas-pdf-labels','atlas-pdf-edges','atlas-pdf-colour','atlas-pdf-older','btn-atlas-pdf-refresh','btn-atlas-pdf-review']) {
              if (node(id)) node(id).disabled = false;
            }
            clearPdfTimer();
            if (button) {
              button.disabled = !pdfPlan?.ready;
              button.textContent = t('Download PDF');
            }
            pdfPlan = null;
          }
        }
      }

      function exportVectorBundle(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('Vector bundle export needs a saved world'),
          t('Open or generate a committed world before exporting its vector data.'));
        if (worldId) {
          exportWork('the vector bundle',
            () => openExternal(`/api/worlds/${worldId}/export/vector_zip`, '_blank'));
        }
      }

      function exportScientificBundle(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('Scientific bundle export needs a saved world'),
          t('Open or generate a committed world before exporting its measured data.'));
        if (worldId) {
          exportWork('the scientific bundle', () => openExternal(
            `/api/worlds/${worldId}/export/scientific_zip`, '_blank'));
        }
      }

      function exportTerrainKit(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('Terrain kit needs a saved world'),
          t('Open or generate a saved world before exporting its terrain.'));
        if (worldId) {
          return exportWork('the Terrain kit', () => openExternal(
            `/api/worlds/${worldId}/export/terrain-kit`, '_blank'));
        }
      }

      async function exportProjectBackup(event) {
        event?.preventDefault?.();
        const worldId = requireWorld(
          t('Project backup needs a saved world'),
          t('Open a committed world before exporting its project backup.'));
        if (worldId) {
          await exportWork('the project backup', async () => {
            if (context.flushDocuments && !await context.flushDocuments()) {
              announce('unavailable', 'Map changes could not be saved',
                'The backup was not started.', 'Return to Render Studio to retry saving or export your recipe.');
              return;
            }
            await openExternal(
              `/api/worlds/${worldId}/export/project_backup?include_cache=1`, context.flushDocuments ? '_self' : '_blank');
          });
        }
      }

      function resetImportControl() {
        const input = node('project-backup-file');
        const button = node('btn-import-project');
        if (input) input.value = '';
        if (button) {
          button.disabled = false;
          Helpers.setControlLabel(button, 'Import project backup', t('Import project backup'));
        }
      }

      /* `opened` is a project file the desktop app was asked to open
         (desktop-shell.js): the server imports it by its token, with the
         same busy label, opening and failure as a chosen file. */
      async function importProjectBackup(opened = null) {
        const input = node('project-backup-file');
        const button = node('btn-import-project');
        const file = opened ? null : input?.files?.[0];
        if (!file && !opened?.token) return;
        const version = ++operationVersion;
        if (button) {
          button.disabled = true;
          Helpers.setControlLabel(button, 'Importing project…', t('Importing project…'));
        }
        try {
          // The label above stays while the imported world then opens; the
          // spinner and clock cover the upload and unpacking.
          const { response, result } = await trackWork(async () => {
            const answer = opened
              ? await request('/api/project-backup/import-opened', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ token: opened.token }),
              })
              : await request('/api/project-backup/import', {
                method: 'POST',
                headers: { 'Content-Type': 'application/zip' },
                body: file,
              });
            return { response: answer, result: await answer.json() };
          }, {
            control: button, working: t('Importing project…'),
            notice: { title: 'Still importing the project backup',
                      detail: 'A large backup takes a while to unpack. Existing worlds are not changed.' },
          });
          if (version !== operationVersion || !initialized) return;
          if (!response.ok) {
            throw new Error(result.error || t('Project import failed'));
          }
          await context.loadArchive?.();
          if (version !== operationVersion || !initialized) return;
          await context.loadWorld?.(result.world_id);
        } catch (error) {
          if (version !== operationVersion || !initialized) return;
          announce(
            'failed', t('Project backup was not imported'), error.message,
            t('No existing world was changed. Check the backup file and try again.'));
        } finally {
          if (version !== operationVersion || !initialized) return;
          resetImportControl();
        }
      }

      const controller = Object.freeze({
        init,
        dispose,
        toggleMenu,
        closeMenu,
        exportMercator,
        exportProjection,
        markCurrentProjection,
        saveOnScreen,
        saveOnScreenIfAvailable: () => onScreen() ? saveOnScreen() : null,
        toggleGreyscale,
        exportViewSvg,
        exportHeightmap,
        downloadTectonics,
        downloadOrbit,
        downloadHealth,
        downloadMapProvenance,
        exportSvg,
        showVectorSetup,
        showSeaChartSetup,
        showStarPosterSetup,
        renderVectorSetup,
        startVectorDownload,
        saveVectorDefaults,
        vectorDownload: () => vectorDownload,
        showPolyhedralSetup,
        showGoreSetup,
        startGoreDownload,
        showSchematicSetup,
        startSchematicDownload,
        renderPolyhedralSetup,
        startPolyhedralDownload,
        exportGeoJson,
        exportKml,
        exportGeoPackage,
        showHexSetup,
        showTreasureSetup,
        renderHexPlan,
        startHexDownload,
        showPrintSetup,
        renderPrintPlan,
        startPrintDownload,
        exportPdfAtlas,
        exportPdfAtlasQuick,
        loadPdfPlan,
        startConfiguredPdf,
        exportVectorBundle,
        exportScientificBundle,
        exportTerrainKit,
        exportProjectBackup,
        importProjectBackup,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, printPlan, PRINT_LIMITS, globePlan, GLOBE_LIMITS, hexPlan, hexMapPlan };
  }));
