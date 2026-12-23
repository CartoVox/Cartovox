/* CartoVox bring-your-own-map inspection and confirmation lifecycle. */
(function attachAtlasImportWorkshop(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasImportWorkshop = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function importWorkshopModule() {
    'use strict';
    const Units = typeof module !== 'undefined' && module.exports
      ? require('./units.js') : globalThis.AtlasUnits;
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    // A figure as the reader's language writes it (web/formatting.js): an
    // English interface keeps the device's own, as toLocaleString() wrote it.
    const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
      ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
    // A figure as the reader's language writes it (web/formatting.js): an
    // English interface keeps en-US's own "2,000".
    const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
      ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    // The workshop's words in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    const MAX_SOURCE_BYTES = 24 * 1024 * 1024;
    const OUTCOME_IDS = ['reconstruct', 'as_supplied', 'picture', 'project'];
    // Guide layers an import may carry beside its main map (world/import_guides.py).
    const GUIDE_KINDS = Object.freeze(['height', 'biome', 'koppen', 'tectonic', 'rivers', 'mountains']);

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const fetch = context.fetch || (async () => ({
        ok: false,
        json: async () => ({}),
      }));
      const escapeHtml = context.escapeHtml || (value => String(value));
      const updateOverrideCount = context.updateOverrideCount || (() => {});
      const viewer = context.viewer || null;
      const openCanvas = typeof context.openCanvas === 'function'
        ? context.openCanvas : (() => false);
      const FileReaderClass = context.FileReader;
      let exampleVersion = 0;
      const EARTH_REFERENCE_NOTE = 'NOAA ETOPO 2022 ice-surface elevations, sampled at 1° (CC0). Metres and sea level zero are preserved. Small islands and peaks can be missed. Your planet settings control the generated climate; it is not observed Earth weather.';
      const trackWork = (task, options) => Helpers.trackWork(task, options);
      const schedule = context.setTimeout || setTimeout;
      const cancel = context.clearTimeout || clearTimeout;
      const importShapes = Object.freeze({
        flat: 'Flat world', disc: 'Disc world', 'disc-two': 'Two-sided disc',
        ringworld: 'Ringworld', torus: 'Doughnut planet',
      });
      const cleanup = {
        // `{id: {value, unit}}` for the interview's typed measurements, the
        // numbers an author already has about their own map.
        measurements: {},
        kind: 'auto',
        crop_frame: true,
        invert: false,
        // The reader found the map's sea is white (world/import_white_sea.py).
        white_sea: false,
        remove_ink: false,
        // The map-style preset the reading options were set from, or none.
        style: '',
        despeckle: true,
        sea_level: null,
        ocean_sensitivity: 0.22,
        shape: null,
        complete_world: false,
        completion_fill: 'generated',
        coverage_fraction: 0.68,
        centre_latitude: 0,
        ocean_margin: 1,
        import_rivers: 'auto',
        // Set when the author picks what happens to the map's rivers, so an
        // accepted trace does not overrule them.
        rivers_chosen: false,
        // What the author wants from the map (world/import_outcomes.py):
        // reconstruct, as_supplied, picture or project.
        outcome: 'reconstruct',
        preserve_world: false,
        // Transient: set when the author types a share of the planet, and
        // cleared as soon as the server answers with the width that reaches
        // it. The width, not the target, is what a world is generated from.
        target_land_fraction: null,
        target_out_of_reach: null,
        coverage_ceiling: 0.90,
        extent_chosen: false,
        // The map is a region world at its true size (region-import.js):
        // `{size, width, height, unit, latitude_band}`, or null.
        region_world: null,
        // The sheet's width over its height, which the presets follow.
        region_ratio: 1,
        request_id: 0,
      };
      const removeListeners = [];
      // Colour picking and legend undo (openColourPick, setLegendClass).
      let pickSets = [];
      // Undo on the coastline page: what each reading was read from
      // (readingSnapshot), newest last; the top is the reading on screen.
      const readingHistory = [];
      const pickCanvases = new WeakMap();
      let initialized = false;
      // The region Create › A region › Draw it opened the canvas for.
      let regionStart = null;
      let traceApplySequence = 0;
      let inspectTimer = null;
      // Work the trace window was closed on without using it, and the upload
      // it belongs to. Closing pauses a trace; only its own button uses it.
      let pendingTrace = null;
      let maxSourceBytes = MAX_SOURCE_BYTES;
      let maxSourceMegabytes = 24;
      // The last /api/import-workshop/limits answer: what a refusal says the
      // limit comes from (world/import_limits.py limit_advice).
      let limitReport = null;
      let maxRebuildBytes = MAX_SOURCE_BYTES;
      let activeUploadAbort = null;
      const uploadStreamApi = () => context.uploadStream || globalThis.AtlasUploadStream || null;
      const hasSource = entry => Boolean(entry && (entry.upload_id || entry.data_url));
      const sourceRef = entry => (entry?.upload_id ? { upload_id: entry.upload_id } : { data_url: entry?.data_url || '' });
      const sourceImageUrl = entry => (
        entry?.url
        || (entry?.upload_id ? `/api/uploads/${encodeURIComponent(entry.upload_id)}/file` : '')
        || entry?.data_url
        || ''
      );
      function canStreamFile(file) {
        const api = uploadStreamApi();
        return Boolean(api?.uploadFile && typeof file?.slice === 'function' && Number(file?.size) > 0);
      }
      function abortActiveUpload() {
        if (activeUploadAbort) {
          try { activeUploadAbort.abort(); } catch (_error) { /* already aborted */ }
          activeUploadAbort = null;
        }
      }
      // The plate region chosen on the Plate motion sheet, and the arrow
      // being dragged out of it.
      let plateMotionSelected = null;
      let plateMotionDrag = null;

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function listen(target, name, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(name, handler);
        removeListeners.push(() => target.removeEventListener?.(name, handler));
      }

      const interviewApi = context.interview
        || (typeof AtlasImportInterview !== 'undefined' ? AtlasImportInterview : null);

      function resetImportCleanup() {
        cleanup.answers = {};
        cleanup.measurements = {};
        cleanup.kind = 'auto';
        cleanup.crop_frame = true;
        cleanup.invert = false;
        cleanup.white_sea = false;
        cleanup.remove_ink = false;
        cleanup.style = '';
        cleanup.despeckle = true;
        cleanup.speck_cells = 8;
        cleanup.sea_level = null;
        cleanup.ocean_sensitivity = 0.22;
        cleanup.shape = null;
        cleanup.complete_world = false;
        cleanup.completion_fill = 'generated';
        cleanup.coverage_fraction = 0.68;
        cleanup.centre_latitude = 0;
        cleanup.ocean_margin = 1;
        cleanup.import_rivers = 'auto';
        cleanup.rivers_chosen = false;
        cleanup.outcome = 'reconstruct';
        cleanup.preserve_world = false;
        cleanup.target_land_fraction = null;
        cleanup.target_out_of_reach = null;
        cleanup.coverage_ceiling = 0.90;
        cleanup.extent_chosen = false;
        cleanup.region_world = null;
        cleanup.legend = {};
        readingHistory.length = 0;
        cleanup.request_id += 1;
        // Opened from Create › A region › Draw it: the map is that region
        // at its true size, already chosen.
        if (regionStart) {
          cleanup.region_world = { ...regionStart };
          cleanup.complete_world = false;
          cleanup.extent_chosen = true;
        }
      }

      /* Create › A region › Draw it (region-create.js) names the region the
         next map shows: `{size, width, height, unit, latitude_band}`, or null
         once the author leaves for another route. */
      function startRegion(detail) {
        if (!detail || typeof detail !== 'object') {
          regionStart = null;
          return;
        }
        const latitude_band = detail.latitude_band || 'auto';
        regionStart = detail.size === 'custom'
          ? { size: 'custom', width: Number(detail.width) || 50, height: Number(detail.height) || 50,
            unit: detail.unit === 'km' ? 'km' : 'mi', latitude_band }
          : { ...regionPreset(detail.size || '50mi', cleanup.region_ratio), latitude_band };
      }

      /* The author's legend: one row per colour named, `{cluster, class,
         hex, sea}`. Sent with every inspection so the overlay, the shares
         and the coastline reflect it, and carried in the confirmed
         interpretation so generation honours it. A row is the colour, not
         the cluster number: naming a colour Water moves the coastline, the
         land's palette is cut again and its clusters renumber, so the
         server matches rows by colour. A row from a recipe saved before
         rows carried colours has its number only, and keeps it. */
      function legendKey(row) {
        if (row.sea) return 'sea';
        return row.hex ? String(row.hex).toLowerCase() : String(row.cluster);
      }

      function legendRow(cluster, klass, hex, sea) {
        const row = { cluster: Number(cluster), class: String(klass || '') };
        if (/^#[0-9a-f]{6}$/i.test(String(hex || ''))) row.hex = String(hex).toLowerCase();
        if (sea === true || sea === 'true') row.sea = true;
        return row;
      }

      function importLegend() {
        return Object.entries(cleanup.legend || {})
          .map(([key, entry]) => (entry && typeof entry === 'object'
            ? legendRow(entry.cluster, entry.class, entry.hex, entry.sea)
            : legendRow(key, entry)))
          .filter(row => Number.isInteger(row.cluster) && row.class);
      }

      /* Why a file over limitBytes is refused, and what the author can do:
         the same sentences as world/import_limits.py limit_advice. */
      function limitAdvice(limitBytes) {
        if (!limitReport) return '';
        const largest = Number(limitReport.maximum_source_bytes);
        const ceiling = limitBytes > largest
          ? Number(limitReport.maximum_rebuild_source_bytes) : largest;
        if (Number.isFinite(ceiling) && limitBytes >= ceiling) {
          return t('That is the largest map file CartoVox takes. Save the map at a smaller size and try again.');
        }
        const free = (Number(limitReport.free_disk_bytes) || 0) / 1024 ** 3;
        return t('The limit is 0.5% of the free space on the drive that holds your worlds, which has {free} GB free. To import a bigger map, free some space on that drive, or move your worlds to a larger drive with Change save folder in App settings.', {
          free: free.toFixed(1) });
      }

      function tooLarge(refusal, limitBytes) {
        const advice = limitAdvice(limitBytes);
        return advice ? `${refusal} ${advice}` : refusal;
      }

      async function loadImportLimits() {
        try {
          const response = await fetch('/api/import-workshop/limits');
          const data = await response.json();
          if (!response.ok || !Number.isFinite(Number(data.source_bytes))) {
            return false;
          }
          limitReport = data;
          maxSourceBytes = Math.max(
            MAX_SOURCE_BYTES, Number(data.source_bytes));
          maxSourceMegabytes = Math.round(
            Number(data.source_mb) || maxSourceBytes / 1024 / 1024);
          maxRebuildBytes = Math.max(maxSourceBytes,
            Number(data.rebuild_source_bytes) || maxSourceBytes);
          const input = node('terrain-heightfield-file');
          if (input) input.dataset.maxSourceMb = String(maxSourceMegabytes);
          return true;
        } catch (_error) {
          return false;
        }
      }

      function syncImportGenerateAvailability() {
        // Create owns the Generate button an author actually presses, and it
        // has to say which map that button will build from. Every arrival,
        // adjustment, confirmation and removal passes through here.
        context.renderCreateContract?.();
      }

      function formatLatitude(value) {
        const degrees = Math.round(Number(value) || 0);
        if (!degrees) return t('equator');
        return degrees > 0 ? t('{degrees}°N', { degrees: Math.abs(degrees) })
          : t('{degrees}°S', { degrees: Math.abs(degrees) });
      }

      /* How far along its range a slider sits, for the filled part of the
         rail. A rail with no fill reads as decoration; a filled one reads
         as a value. */
      function rangeFill(value, min, max) {
        const span = Number(max) - Number(min);
        if (!span) return '0%';
        const at = (Number(value) - Number(min)) / span;
        return `${(Math.min(1, Math.max(0, at)) * 100).toFixed(1)}%`;
      }

      /* A drawing's three readings of its heights: generated inside the
         coastline, followed as a guide (world/relief_guide.py), or kept.
         The guide is the interview's own answer on both sides of the coast,
         so the Create sheet, the recipe and the build record all carry it. */
      const GUIDE_FIELDS = Object.freeze({
        land_heights: 'terrain_land_heights', sea_floor: 'terrain_sea_floor',
      });
      function reliefChoice() {
        if (cleanup.kind === 'land-water') return 'land-water';
        return String(state.settingsValues?.terrain_land_heights || '') === 'guide'
          ? 'guide' : 'heightfield';
      }

      /** Whether this reading's land heights are followed as a guide. */
      function guidedHeights(data) {
        return !data?.guides?.layers?.height
          && ['heightfield', 'hypsometric-map'].includes(data?.using_kind)
          && String(state.settingsValues?.terrain_land_heights || '') === 'guide';
      }

      function setDrawingGuide(on) {
        if (!state.settingsValues) state.settingsValues = {};
        if (!cleanup.answers) cleanup.answers = {};
        Object.entries(GUIDE_FIELDS).forEach(([question, field]) => {
          if (on) {
            state.settingsValues[field] = 'guide';
            cleanup.answers[question] = 'guide';
          } else if (state.settingsValues[field] === 'guide') {
            state.settingsValues[field] = state.settingsBaseline?.[field] ?? 'auto';
            if (cleanup.answers[question] === 'guide') delete cleanup.answers[question];
          } else {
            return;
          }
          syncSettingControl(field, state.settingsValues[field]);
        });
        updateOverrideCount();
      }

      function guideStrength() {
        const value = Number(state.settingsValues?.terrain_guide_strength
          ?? state.settingsBaseline?.terrain_guide_strength ?? 0.5);
        return Number.isFinite(value) ? Math.min(1, Math.max(0, value)) : 0.5;
      }

      function guideWords(value) {
        if (value <= 0.3) return 'Loosely';
        if (value >= 0.7) return 'Closely';
        return 'Balanced';
      }

      /* How closely a guide is followed. Only the build reads it, so moving
         it never re-reads the drawing or costs the confirmation. */
      function renderGuideStrength() {
        const value = guideStrength();
        return `<label class="composer-field import-range-field${
          reliefChoice() === 'guide' ? '' : ' hidden'}" data-import-guide-field>
            <span data-i18n="How closely to follow it">How closely to follow it <b data-import-guide-label>${escapeHtml(t(guideWords(value)))}</b></span>
            <input type="range" class="import-range" min="0" max="1" step="0.05"
                   style="--range-fill:${rangeFill(value, 0, 1)}"
                   data-import-guide-strength value="${value}">
            <span class="import-guide-ends" aria-hidden="true"><small data-i18n="Loosely">Loosely</small><small data-i18n="Closely">Closely</small></span>
            <small data-i18n="Your coastline stays, and so does where your map is high and low; the ridges, valleys and peak heights are CartoVox&#x27;s own.">Your coastline stays, and so does where your map is high and low;
              the ridges, valleys and peak heights are CartoVox's own.</small>
          </label>`;
      }

      function setGuideStrength(control, panel) {
        const value = Math.min(1, Math.max(0, Number(control.value) || 0));
        if (!state.settingsValues) state.settingsValues = {};
        state.settingsValues.terrain_guide_strength = value;
        syncSettingControl('terrain_guide_strength', value);
        control.style?.setProperty?.('--range-fill', rangeFill(value, 0, 1));
        const label = panel?.querySelector?.('[data-import-guide-label]');
        if (label) label.textContent = t(guideWords(value));
        updateOverrideCount();
        return value;
      }

      /* A share of the planet, at the precision that share deserves: a
         continent reads as 19%, an island as 0.42%, and neither is rounded
         into "0%". */
      function formatShare(fraction) {
        const percent = Math.max(0, Number(fraction) || 0) * 100;
        if (percent >= 10) return percent.toFixed(1);
        if (percent >= 1) return percent.toFixed(2);
        return percent.toFixed(3);
      }

      /* The widest this sheet can be placed. A tall map runs out of canvas
         height first, and the server reports where; without that the width
         control has a dead top end that silently changes nothing. */
      function coverageCeiling() {
        const ceiling = Number(cleanup.coverage_ceiling);
        return Number.isFinite(ceiling) && ceiling > 0.05 ? ceiling : 0.90;
      }

      function formatOceanMargin(value) {
        const keep = Math.min(1, Math.max(0, Number(value)));
        if (keep >= 0.999) return t('the whole sheet');
        if (keep <= 0.001) return t('trimmed to the coast');
        return t('{percent}% kept', { percent: Math.round(keep * 100) });
      }

      /* The author's own question — "how big is my continent on this
         planet?" — asked as a number they can type. The width slider below
         answers the same question in the world's units; whichever one is
         moved, the server resolves the other and both are re-rendered from
         the measured placement, so the two can never drift apart. */
      function renderLandShareTarget(placement) {
        const share = Number(placement?.imported_land_fraction || 0);
        const reach = Array.isArray(placement?.land_fraction_reach)
          ? placement.land_fraction_reach : null;
        const missed = cleanup.target_out_of_reach;
        const roomToTrim = (placement?.ocean_trim?.water_share || 0) > 0.45
          && !placement?.ocean_trim?.applied;
        return `<label class="composer-field import-share-field">
          <span data-i18n="Your land on the planet">Your land on the planet</span>
          <span class="import-share-target">
            <input type="number" min="0.001" max="100" step="0.001"
                   data-import-land-target value="${formatShare(share)}"
                   aria-label="Share of the planet your imported land covers" data-i18n-attrs="aria-label">
            <span class="import-share-unit" data-i18n="% of the planet">% of the planet</span>
          </span>
          ${reach ? `<p class="import-share-reach ${missed ? 'is-clamped' : ''}"
             data-import-share-reach>${missed
              ? t("{missed}% is out of this map's reach: it can cover {low}% to {high}% of the planet.",
                { missed: decimalText(formatShare(missed)), low: decimalText(formatShare(reach[0])),
                  high: decimalText(formatShare(reach[1])) })
              : t('Anything from {low}% to {high}% is within reach.',
                { low: decimalText(formatShare(reach[0])), high: decimalText(formatShare(reach[1])) })}
            ${roomToTrim ? t('Trimming the ocean below raises that ceiling.') : ''}</p>` : ''}
          <small data-i18n="Land only, measured on the sphere.">Land only, measured on the sphere.</small>
        </label>`;
      }

      /* A region world's size and latitude (region-import.js builds it):
         the miles of Create's own region presets across the map's longer
         side, the other side following the map's own shape, or the
         author's width and height. The coastline does not change with
         them, so the map is not read again. */
      const REGION_MILES = Object.freeze([50, 100, 300, 1000]);
      const REGION_BANDS = Object.freeze([['auto', 'Let the description decide'],
        ['tropical', 'Tropical (0–23°)'], ['subtropical', 'Subtropical (23–35°)'],
        ['temperate', 'Temperate (35–55°)'], ['subpolar', 'Subpolar (55–66°)'],
        ['polar', 'Polar (66–85°)']]);

      function regionPreset(size, ratio) {
        const miles = Number(String(size).replace('mi', '')) || 50;
        const shape = Number(ratio) > 0 ? Number(ratio) : 1;
        return shape >= 1
          ? { size, width: miles, height: Math.max(1, Math.round(miles / shape)), unit: 'mi' }
          : { size, width: Math.max(1, Math.round(miles * shape)), height: miles, unit: 'mi' };
      }

      function regionLabel(region) {
        const number = value => localeNumber(Number(value));
        return `${number(region.width)} × ${number(region.height)} ${region.unit === 'km' ? 'km' : 'mi'}`;
      }

      function renderRegionWorld(ratio) {
        cleanup.region_ratio = Number(ratio) > 0 ? Number(ratio) : 1;
        const region = cleanup.region_world;
        const size = region?.size || '50mi';
        const custom = size === 'custom';
        const presets = REGION_MILES.map(miles => regionPreset(`${miles}mi`, cleanup.region_ratio));
        return `<div class="import-region-world ${region ? '' : 'hidden'}" data-import-region-field>
          <fieldset class="import-region-sizes">
            <legend data-i18n="This map shows">This map shows</legend>
            ${presets.map(preset => `<label class="import-region-size">
              <input type="radio" name="import-region-size" value="${preset.size}" data-import-region="size"
                ${size === preset.size ? 'checked' : ''}><span>${escapeHtml(regionLabel(preset))}</span></label>`).join('')}
            <label class="import-region-size">
              <input type="radio" name="import-region-size" value="custom" data-import-region="size"
                ${custom ? 'checked' : ''}><span data-i18n="Custom">Custom</span></label>
          </fieldset>
          <div class="import-region-custom ${custom ? '' : 'hidden'}" data-import-region-custom>
            <label class="composer-field"><span data-i18n="Width">Width</span>
              <input type="number" min="1" step="0.001" value="${Number(region?.width) || 50}" data-import-region="width"></label>
            <label class="composer-field"><span data-i18n="Height">Height</span>
              <input type="number" min="1" step="0.001" value="${Number(region?.height) || 50}" data-import-region="height"></label>
            <label class="composer-field"><span data-i18n="Unit|measure">Unit</span>
              <select data-import-region="unit">
                <option value="mi" ${region?.unit === 'km' ? '' : 'selected'} data-i18n="miles">miles</option>
                <option value="km" ${region?.unit === 'km' ? 'selected' : ''} data-i18n="km">km</option>
              </select></label>
          </div>
          <label class="composer-field"><span data-i18n="Latitude">Latitude</span>
            <select data-import-region="latitude">
              ${REGION_BANDS.map(([value, label]) => `<option value="${value}"
                ${(region?.latitude_band || 'auto') === value ? 'selected' : ''}>${escapeHtml(t(label))}</option>`).join('')}
            </select></label>
          <small data-i18n="Candidates then offer versions of it on different planets, each keeping your coastline, towns and rivers.">Candidates then offer versions of it on different planets, each keeping your coastline, towns and rivers.</small>
        </div>`;
      }

      function readRegionWorld(panel) {
        const field = panel.querySelector?.('[data-import-region-field]');
        if (!field || !cleanup.region_world) return;
        const value = name => field.querySelector(`[data-import-region="${name}"]`);
        const size = field.querySelector('[data-import-region="size"]:checked')?.value || '50mi';
        const region = size === 'custom'
          ? { size, width: Number(value('width')?.value) || 50,
            height: Number(value('height')?.value) || 50,
            unit: value('unit')?.value === 'km' ? 'km' : 'mi' }
          : regionPreset(size, cleanup.region_ratio);
        region.latitude_band = value('latitude')?.value || 'auto';
        cleanup.region_world = region;
        field.querySelector('[data-import-region-custom]')?.classList
          .toggle('hidden', size !== 'custom');
        const interpretation = state.terrainImportUpload?.interpretation;
        if (interpretation) interpretation.region_world = { ...region };
      }

      /* While a placement rail is being dragged: keep its readout, its filled
         portion and the pending interpretation in step, without a request per
         pixel. The world is re-placed on `change`, when the drag ends. */
      function trackPlacement(panel, control, field, value, labelSelector,
                              labelText, min, max) {
        cleanup.extent_chosen = true;
        // The coastline does not move when it is placed, so its
        // confirmation stands.
        const interpretation = state.terrainImportUpload?.interpretation;
        if (interpretation) interpretation[field] = value;
        const label = panel.querySelector?.(labelSelector);
        if (label) label.textContent = labelText;
        control.style?.setProperty?.('--range-fill', rangeFill(value, min, max));
        syncImportGenerateAvailability();
      }

      /* The rivers CartoVox found drawn on the map, and the choice to use
         them. This one rewrites the author's coastline -- every line here
         was water on their sheet and becomes ground on the world -- so it
         is shown with a count, an overlay and an off switch rather than
         happening quietly. */

      /* Whose rivers this map's world gets: the author's, the simulation's,
         or neither because the blue was never a river. See RIVER_MODES.
         Until the author answers, the reading's own recommendation stands
         ('auto'), and on thin evidence that keeps the water as water. */
      const RIVER_MODES = ['author', 'generated', 'water'];
      function requestedRivers() {
        const value = cleanup.import_rivers;
        if (value === true) return 'author';
        if (value === false) return 'water';
        return RIVER_MODES.includes(String(value)) ? String(value) : 'auto';
      }

      /* The answer in force: the author's, or the last reading's. */
      function riverMode() {
        const asked = requestedRivers();
        if (asked !== 'auto') return asked;
        const read = state.terrainImportUpload?.river_reading?.mode;
        return RIVER_MODES.includes(read) ? read : 'water';
      }

      const RIVER_CONFIDENCE = {
        high: ['Very likely drawn rivers',
          'The lines are drawn in a colour of their own, apart from the sea’s.'],
        medium: ['Probably drawn rivers',
          'Long lines of one even width run inland, as a pen draws a river.'],
        low: ['Unsure these are rivers',
          'Nothing marks this narrow water as rivers someone drew, so it stays water unless you say otherwise.'],
      };

      /* What keeping the rivers would change, in the numbers the review
         already shows: land share and separate landmasses. */
      // A count as the rest of the app writes it ("1 532"): the review
      // printed "1532" beside a note that said "1,532".
      const count = value => globalThis.AtlasFormatting?.number?.(Number(value)) ?? String(value);

      function riverChange(reading) {
        const change = reading?.change;
        if (!change) return '';
        const share = Number(change.land_share_points || 0);
        const before = Number(change.landmasses_as_drawn || 0);
        const after = Number(change.landmasses_with_rivers || 0);
        const values = { share: share < 0.01 && change.filled_cells ? '<0.01' : decimalText(share.toFixed(2)),
          pixels: count(change.filled_cells || 0), before: count(before), after: count(after) };
        return before === after
          ? t('Keeping them turns {share}% of the sheet ({pixels} pixels) from water to land; the separate landmasses stay at {before}.', values)
          : t('Keeping them turns {share}% of the sheet ({pixels} pixels) from water to land and changes the separate landmasses from {before} to {after}.', values);
      }

      function renderMapRivers(reading) {
        if (!reading) return '';
        const mode = riverMode();
        const found = Number(reading.found ?? reading.count ?? 0);
        const channels = Number(reading.channels_left || 0);
        const left = channels
          ? ` ${channels === 1 ? t('1 narrow channel that does not read as a drawn line stays water either way.')
            : t('{count} narrow channels that do not read as drawn lines stay water either way.', { count: channels })}`
          : '';
        if (!found) {
          return `<p class="side-note import-river-none" data-keep-note>${t('No rivers were found on this map.')}${left}</p>`;
        }
        const drawn = found === 1 ? t('1 river read from your sheet') : t('{count} rivers read from your sheet', { count: found });
        const recommended = reading.recommended_mode === 'author' ? 'author' : 'water';
        const confidence = RIVER_CONFIDENCE[reading.confidence] ? reading.confidence : 'low';
        const [verdict, why] = RIVER_CONFIDENCE[confidence];
        const choice = (value, title, detail) =>
          `<label class="import-extent-choice ${mode === value ? 'is-selected' : ''}">
            <input type="radio" name="import-rivers" value="${value}"
                   data-import-rivers ${mode === value ? 'checked' : ''}>
            <span class="import-extent-copy"><strong>${t(title)}${value === recommended
              ? ` <small class="import-river-recommended" data-import-river-recommended>${t('Recommended')}</small>` : ''}</strong>
              <em data-control-help>${t(detail)}</em></span>
          </label>`;
        return `<fieldset class="import-world-extent import-river-field"
                          data-import-rivers-field>
          <legend data-i18n="The rivers on this map">The rivers on this map</legend>
          <p class="import-river-confidence is-${confidence}"
             data-import-river-confidence="${confidence}">
            <strong>${t(verdict)}.</strong> ${t(why)}${left}</p>
          <p class="side-note import-river-change" data-keep-note data-import-river-change>${riverChange(reading)}
            ${t('On your map, blue lines are what was read as rivers and amber is the water keeping them turns to land.')}</p>
          ${choice('water', 'Keep all water as water',
            'Nothing is filled in: straits, fjords, inlets and channels stay exactly as drawn.')}
          ${choice('author', 'Keep the rivers I drew',
            t('{rivers}; each is cut in as a channel the water follows.', { rivers: drawn }))}
          ${choice('generated', 'Let CartoVox put the rivers',
            'Your lines are a record; the terrain decides where water runs.')}
        </fieldset>`;
      }


      /* ---- names written on the map (world/map_text.py) -----------------
         The picture's lettering, read on this computer and reviewed name by
         name in the viewer. Only accepted names reach the world: settlements
         as towns at their dots, the rest as the author's labels. */
      function acceptedNames(labels) {
        return (labels || []).filter(label => label.status === 'accepted'
          && String(label.text || '').trim())
          .map(label => ({ text: String(label.text).trim(), kind: label.kind,
            x: Number(label.x), y: Number(label.y) }));
      }

      function renderMapNames(reading) {
        const upload = state.terrainImportUpload;
        if (!reading || !upload || upload.drawn) return '';
        if (!reading.available) {
          return `<details class="import-names" data-import-names>
            <summary><strong data-i18n="Names on the map">Names on the map</strong><small data-i18n="not available on this computer">not available on this computer</small></summary>
            <p class="side-note">${escapeHtml(reading.note || '')}</p>
          </details>`;
        }
        const read = upload.map_text;
        const labels = read?.labels || [];
        const accepted = acceptedNames(labels).length;
        // The lettering the reader can be asked for (world/map_text.py
        // LANGUAGES); kept on the upload, as a re-render passes only the reader.
        if (Array.isArray(reading.languages)) upload.label_languages = reading.languages;
        const languages = upload.label_languages || [];
        const language = upload.names_language || 'en';
        const waiting = labels.filter(label => label.status !== 'accepted'
          && label.status !== 'rejected').length;
        return `<details class="import-names" data-import-names ${read ? 'open' : ''}>
          <summary><strong data-i18n="Names on the map">Names on the map</strong><small>${read
            ? escapeHtml(t('{accepted} accepted of {count}', { accepted, count: labels.length })) : escapeHtml(t('optional'))}</small></summary>
          <p class="side-note" data-i18n="Read on this computer, never sent; no name is used until you accept it.">Read on this computer, never sent; no name is used until you accept it.</p>
          ${read ? `<p class="side-note" data-import-names-status>${escapeHtml(read.note || '')}${
            waiting ? ` ${escapeHtml(t('{count} still to review.', { count: waiting }))}` : ''}</p>` : ''}
          ${languages.length > 1 ? `<label class="import-names-language" data-i18n="Lettering">Lettering
            <select data-import-names-language>
              ${languages.map(row => `<option value="${escapeHtml(row.id)}"${row.id === language ? ' selected' : ''}${
                row.available ? '' : ' disabled'}>${escapeHtml(row.available ? row.label : t('{language} (not on this computer)', { language: row.label }))}</option>`).join('')}
            </select></label>` : ''}
          <div class="import-generation-buttons">
            <button type="button" class="btn btn-ghost btn-sm" data-import-read-names>${
              escapeHtml(read ? t('Read the names again') : t('Read the names on this map'))}</button>
            ${read ? `<button type="button" class="btn btn-ghost btn-sm" data-import-review-names ${
              labels.length ? '' : 'disabled'}>${escapeHtml(labels.length === 1 ? t('Review 1 name')
                : t('Review {count} names', { count: labels.length }))}</button>` : ''}
          </div>
        </details>`;
      }

      /* The picture the names are read from and reviewed on. A traced
         coastline is a mask of the picture it was traced over, so that
         picture, as shown for tracing, is the one to read. */
      function namesPicture() {
        const upload = state.terrainImportUpload;
        if (!upload) return null;
        if (upload.traced && state.terrainImportOriginal) {
          const original = state.terrainImportOriginal;
          // A framed picture was traced over its crop (source_data_url),
          // not over the whole upload: read the names from that crop.
          if (original.source_data_url) {
            return { data_url: original.source_data_url, name: original.name, traced: true };
          }
          return {
            ...(original.upload_id ? { upload_id: original.upload_id, url: sourceImageUrl(original) } : {}),
            data_url: original.data_url || '',
            name: original.name, traced: true,
          };
        }
        return {
          ...(upload.upload_id ? { upload_id: upload.upload_id, url: sourceImageUrl(upload) } : {}),
          data_url: upload.data_url || '', name: upload.name, traced: false,
        };
      }

      async function readMapNames(button) {
        const upload = state.terrainImportUpload;
        const picture = namesPicture();
        if (!upload || !hasSource(picture)) return false;
        const status = node('terrain-heightfield-status');
        try {
          return await trackWork(async () => {
            const response = await fetch('/api/import-workshop/labels', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(picture.traced
                ? { ...sourceRef(picture), filename: picture.name, crop_frame: false,
                  language: upload.names_language || 'en' }
                : { ...sourceRef(picture), filename: picture.name,
                  crop_frame: cleanup.crop_frame, operations: importOperations(),
                  kind: cleanup.kind === 'auto' ? '' : cleanup.kind,
                  sea_level: chosenSeaLevel(), ocean_sensitivity: cleanup.ocean_sensitivity,
                  language: upload.names_language || 'en' }),
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || t('the names could not be read'));
            if (upload !== state.terrainImportUpload) return false;
            if (!data.available) {
              if (status) status.textContent = data.note || t('No text reader is available on this computer.');
              return false;
            }
            upload.map_text = { engine_label: data.engine_label, note: data.note,
              picture_data_url: sourceImageUrl(picture) || upload.source_data_url || '',
              labels: data.labels || [] };
            syncAcceptedNames();
            if (status && Number(data.dropped) > 0) {
              status.textContent = t('The clearest {count} names are listed. {dropped} more were too unsure to list; add any you need by hand in the review.', {
                count: upload.map_text.labels.length, dropped: Number(data.dropped) });
            }
            reviewMapNames();
            return true;
          }, { control: button, working: 'Reading names…',
            region: button?.closest?.('[data-import-names]'),
            notice: { title: 'Reading the names on your map',
              detail: 'A large map takes a minute.' } });
        } catch (error) {
          if (status) status.textContent = t('Could not read the names: {message}', { message: error.message });
          return false;
        }
      }

      /* The accepted names into the interpretation generation receives, and
         the section's count, without reading the map again. */
      function syncAcceptedNames() {
        const upload = state.terrainImportUpload;
        if (!upload?.map_text) return;
        if (upload.interpretation) upload.interpretation.map_labels = acceptedNames(upload.map_text.labels);
        const panel = node('import-workshop');
        const section = panel?.querySelector?.('[data-import-names]');
        if (section) {
          section.outerHTML = renderMapNames({ available: true,
            engine_label: upload.map_text.engine_label });
        }
      }

      function reviewMapNames() {
        const upload = state.terrainImportUpload;
        const read = upload?.map_text;
        if (!viewer || !read) return false;
        return viewer.open({
          mode: 'labels',
          name: namesPicture()?.name || upload.name,
          sourceDataUrl: read.picture_data_url,
          labels: read.labels,
          onLabels: (labels) => {
            if (state.terrainImportUpload !== upload) return;
            read.labels = labels;
            syncAcceptedNames();
          },
        });
      }

      /* What the author wants from this map, offered as the outcomes this
         file can have (world/import_outcomes.py). One the file cannot have is
         shown switched off with the reason, so the choice is learnt rather
         than hidden. */
      function renderOutcomes(options) {
        const rows = Array.isArray(options) ? options : [];
        if (!rows.length) return '';
        const choice = row => {
          const selected = cleanup.outcome === row.id;
          return `<label class="import-extent-choice import-outcome-choice ${selected ? 'is-selected' : ''} ${row.available ? '' : 'is-unavailable'}">
            <input type="radio" name="import-outcome" value="${escapeHtml(row.id)}"
                   data-import-outcome ${selected ? 'checked' : ''} ${row.available ? '' : 'disabled'}>
            <span class="import-extent-copy"><strong>${escapeHtml(row.label)}</strong>
              <em data-control-help>${escapeHtml(row.available ? row.note : row.reason || row.note)}</em></span>
          </label>`;
        };
        return `<fieldset class="import-world-extent import-outcome-field" data-import-outcome-field>
          <legend data-i18n="What do you want from this map?">What do you want from this map?</legend>
          ${rows.map(choice).join('')}
        </fieldset>`;
      }

      function chooseOutcome(value, panel = node('import-workshop')) {
        const upload = state.terrainImportUpload;
        const row = (upload?.outcomes || []).find(item => item.id === value && item.available);
        cleanup.outcome = row ? row.id : 'reconstruct';
        if (upload?.interpretation) upload.interpretation.outcome = cleanup.outcome;
        panel?.querySelectorAll?.('[data-import-outcome-field] .import-outcome-choice')
          ?.forEach?.(choice => choice.classList.toggle(
            'is-selected', choice.querySelector('input')?.value === cleanup.outcome));
        return cleanup.outcome;
      }

      /* An imported sheet is usually a continent adrift in the author's own
         painted ocean, and the width control resizes both. This spends the
         width on the land instead. */
      function renderOceanMargin(placement) {
        const trim = placement?.ocean_trim || null;
        const water = Number(trim?.water_share || 0);
        const removed = Number(trim?.water_removed || 0);
        return `<label class="composer-field import-range-field">
          <span data-i18n="Ocean kept around your land">Ocean kept around your land <b data-import-margin-label>${
            escapeHtml(formatOceanMargin(cleanup.ocean_margin))}</b></span>
          <input type="range" class="import-range" min="0" max="1" step="0.01"
                 style="--range-fill:${rangeFill(cleanup.ocean_margin, 0, 1)}"
                 data-import-ocean-margin value="${cleanup.ocean_margin}">
          <small data-import-margin-note>${water
            ? (removed
              ? t('Your sheet is {water}% water; {trimmed}% of it is trimmed.', { water: Math.round(water * 100), trimmed: Math.round(removed * 100) })
              : t('Your sheet is {water}% water.', { water: Math.round(water * 100) }))
            : ''}</small>
        </label>`;
      }

      function importOperations() {
        const operations = [];
        if (cleanup.white_sea && ['auto', 'heightfield'].includes(cleanup.kind)) {
          operations.push({ op: 'white_sea' });
        }
        if (cleanup.invert) operations.push({ op: 'invert' });
        if (cleanup.remove_ink) operations.push({ op: 'remove_ink' });
        if (cleanup.despeckle) {
          operations.push({ op: 'despeckle', min_cells: cleanup.speck_cells || 8 });
        }
        return operations;
      }

      // How large a piece of land or water Remove small artifacts clears,
      // in cells of the working sheet (at most 2048 x 1024).
      const SPECK_SIZES = Object.freeze([
        Object.freeze({ cells: 8, label: 'Specks only' }),
        Object.freeze({ cells: 64, label: 'Tiny islands' }),
        Object.freeze({ cells: 256, label: 'Small islands' }),
        Object.freeze({ cells: 1024, label: 'Islets and small islands' }),
      ]);

      /* A preset for a common map style sets the reading options below it;
         each can still be changed afterwards (world/import_presets.py). */
      function applyImportStyle(id) {
        const preset = (state.terrainImportUpload?.styles || []).find(row => row.id === id);
        cleanup.style = preset ? id : '';
        if (!preset) return false;
        const options = preset.options || {};
        if (options.kind) cleanup.kind = options.kind;
        cleanup.remove_ink = options.remove_ink === true;
        cleanup.despeckle = options.despeckle !== false;
        if (Number(options.speck_cells)) cleanup.speck_cells = Number(options.speck_cells);
        if (options.import_rivers) {
          cleanup.import_rivers = options.import_rivers;
          cleanup.rivers_chosen = true;
        }
        return true;
      }

      function renderStyleChoice(data) {
        const styles = Array.isArray(data?.styles) ? data.styles : [];
        if (!styles.length || data?.source?.vector) return '';
        const chosen = styles.find(row => row.id === cleanup.style);
        const suggested = !chosen && styles.find(row => row.id === data.style_suggestion);
        return `<label class="composer-field import-style"><span data-i18n="Map style">Map style</span>
            <select data-import-style>
              <option value="" ${chosen ? '' : 'selected'} data-i18n="No preset">No preset</option>
              ${styles.map(row => `<option value="${escapeHtml(row.id)}" ${row === chosen ? 'selected' : ''}>${escapeHtml(t(row.label))}</option>`).join('')}
            </select>
            <small>${escapeHtml(chosen ? t(chosen.hint) : t('Sets how the map below is read, for a common style of map.'))}</small></label>
          ${suggested ? `<p class="side-note" data-keep-note data-import-style-suggestion>${escapeHtml(t('This looks like: {style}.', { style: t(suggested.label) }))}
            <button type="button" class="text-btn" data-tip="Sets how the map below is read, for a common style of map." data-import-style-use="${escapeHtml(suggested.id)}" data-i18n="Use its settings">Use its settings</button></p>` : ''}`;
      }

      function importSourceControls() {
        return `<div class="import-source-actions">
          <span class="import-source-name">${escapeHtml(state.terrainImportUpload?.name || t('Imported map'))}${
            state.terrainImportUpload?.mosaic?.sections?.length
              ? ` <small>${escapeHtml(t('· combined from {count} files', {
                count: state.terrainImportUpload.mosaic.sections.filter(s => s.include !== false).length }))}</small>` : ''}</span>
          ${state.terrainImportUpload?.mosaic?.sections?.some(s => hasSource(s))
            ? '<button type="button" class="btn btn-ghost btn-sm" data-import-arrange data-i18n="Arrange sections">Arrange sections</button>' : ''}
          <button type="button" class="btn btn-ghost btn-sm" data-tip="Choose another map file to read instead of this one." data-import-replace data-i18n="Change map">Change map</button>
          <!-- The way out. Generate sends an author here whenever an
               unchecked map is attached, and until this button existed the
               only control that could drop it was a text link on the other
               panel of this workspace -- hidden behind the view switch at
               exactly the moment they were told to look here. -->
          <button type="button" class="btn btn-ghost btn-sm" data-tip="Detach this map from the build and return to the map choices." data-import-remove data-i18n="Remove map">Remove map</button>
        </div>`;
      }

      /* The water line to read this sheet at, or null for "work it out".
         A number here is a choice somebody made -- this panel's slider, a
         recipe, or the sea-level setting moved away from its default -- and a
         choice is never overruled by the reader. Left alone, the reader takes
         the water line from the sheet's own tones, which is the only way a
         terrain export with its sea clipped flat at black comes back as a
         coastline rather than as its highest peaks. */
      function chosenSeaLevel() {
        if (cleanup.sea_level != null) return cleanup.sea_level;
        const setting = state.settingsValues?.terrain_sea_level_fraction;
        const baseline = state.settingsBaseline?.terrain_sea_level_fraction;
        if (setting !== undefined && baseline !== undefined
            && String(setting) !== String(baseline)) return Number(setting);
        return null;
      }

      /* What the coastline was confirmed from. A change to any of these
         reads land and sea again, so the confirmation is asked for again;
         where the map sits on the planet, its guide layers and its details
         leave the coastline as it was, and the confirmation stands through
         them. Each input is named for the line that says what changed. */
      const COASTLINE_INPUTS = Object.freeze({
        source: 'the map itself', kind: 'how the map is read', crop_frame: 'the frame',
        operations: 'the clean-up', sea_level: 'the water line',
        ocean_sensitivity: 'the ocean colour tolerance', rivers: 'the rivers on the map',
        legend: 'what the colours mean',
      });

      function coastlineInputs(upload = state.terrainImportUpload) {
        const cover = COVER_GUIDES.some(kind => hasSource(upload?.guides?.[kind]));
        return {
          source: upload?.upload_id || upload?.data_url || upload?.source_world || '',
          kind: cleanup.kind,
          crop_frame: Boolean(cleanup.crop_frame),
          operations: JSON.stringify(importOperations()),
          sea_level: chosenSeaLevel(),
          ocean_sensitivity: cleanup.ocean_sensitivity,
          rivers: requestedRivers(),
          // While a Köppen or biome guide is attached the legend is about
          // that guide, so a change to it leaves the coastline alone.
          legend: JSON.stringify(importLegend()),
          cover,
        };
      }

      /* The last inspection, so a build can wait for the reading it is
         about to use rather than race it. */
      let settling = Promise.resolve(true);
      // Set by a map arriving (a file, a drawing, a recipe): its review
      // opens on the coastline whichever page was on screen.
      let freshReading = false;

      function inspectImportSource() {
        const run = inspectOnce();
        settling = run.catch(() => false);
        return run;
      }

      function whenSettled() {
        return settling;
      }

      // The clock under "Reading your map…" (inspectOnce).
      let readingClock = null;

      async function inspectOnce() {
        const panel = node('import-workshop');
        const upload = state.terrainImportUpload;
        if (!panel) return false;
        if (!upload) {
          panel.classList.add('hidden');
          panel.innerHTML = '';
          context.hideMapReview?.();
          syncImportGenerateAvailability();
          return false;
        }

        panel.classList.remove('hidden');
        // Every caller below is a map arriving or one of this panel's own
        // controls, so the review is always what the author wants in front
        // of them here. A new map opens on its coastline; a control keeps
        // the page it is on.
        const fresh = freshReading;
        freshReading = false;
        context.showMapReview?.(fresh ? { page: 'review' } : undefined);
        panel.setAttribute?.('aria-busy', 'true');
        const readingStatus = panel.querySelector('.import-uncommitted');
        if (readingStatus) readingStatus.textContent = t('Updating preview…');
        const confirmation = panel.querySelector('[data-confirm-import]');
        if (confirmation) confirmation.disabled = true;
        if (!panel.querySelector('.import-controls')) {
          // The picture itself while it is read, so the wait shows the map
          // that was chosen; and a clock once it is long enough to wonder.
          const previewSrc = upload.upload_id
            ? (/(\.png|\.jpe?g|\.webp|\.gif|\.bmp)$/i.test(upload.name || '') ? sourceImageUrl(upload) : '')
            : (/^data:image\/(png|jpe?g|webp|gif|bmp|svg\+xml)/i.test(upload.data_url || '') ? upload.data_url : '');
          const picture = previewSrc
            ? `<img class="import-reading-picture" src="${escapeHtml(previewSrc)}" alt="">` : '';
          panel.innerHTML = importSourceControls() + `<div class="import-reading is-loading">${picture}`
            + '<div class="import-reading-words"><span class="spinner"></span>'
            + '<div><h5 data-i18n="Reading your map…">Reading your map…</h5><p data-i18n="Preparing the coastline preview.">Preparing the coastline preview.</p>'
            + '<p class="side-note" data-import-reading-clock aria-hidden="true"></p></div></div></div>';
        }
        const previousNames = upload.interpretation?.map_labels;
        // A confirmed coastline stays confirmed through this reading unless
        // something it was read from has changed; it is held as pending, so
        // the step bar does not lose Build while the reading is made.
        const inputs = coastlineInputs(upload);
        const wasConfirmed = Boolean(upload.interpretation?.confirmed || upload.confirm_pending);
        const changed = wasConfirmed && upload.confirmed_inputs
          ? Object.keys(COASTLINE_INPUTS).find(key => upload.confirmed_inputs[key] !== inputs[key]
            && !(key === 'legend' && (upload.confirmed_inputs.cover || inputs.cover))) || null
          : null;
        const carry = wasConfirmed && Boolean(upload.confirmed_inputs) && !changed;
        if (wasConfirmed && !carry) {
          upload.confirmation_lost = COASTLINE_INPUTS[changed] || 'the coastline';
          upload.confirmed_inputs = null;
        }
        upload.confirm_pending = carry;
        upload.interpretation = null;
        syncImportGenerateAvailability();
        const requestId = ++cleanup.request_id;
        const started = Date.now();
        const tick = () => {
          readingClock = null;
          const clock = panel.querySelector?.('[data-import-reading-clock]');
          if (!clock || requestId !== cleanup.request_id
              || panel.getAttribute?.('aria-busy') !== 'true') return;
          const seconds = Math.round((Date.now() - started) / 1000);
          if (seconds >= 3) {
            clock.textContent = t('{seconds} s · large or detailed maps take longer to read', { seconds });
          }
          readingClock = schedule(tick, 1000);
        };
        if (readingClock) cancel(readingClock);
        readingClock = schedule(tick, 1000);
        try {
          const seaLevel = chosenSeaLevel();
          const response = await fetch('/api/import-workshop/inspect', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: (Helpers?.jsonRequestBody || JSON.stringify)({
              ...(upload.upload_id ? { upload_id: upload.upload_id } : { data_url: upload.data_url }),
              ...(upload.source_world
                ? { source_world: upload.source_world, preserve_world: cleanup.preserve_world === true } : {}),
              filename: upload.name,
              crop_frame: cleanup.crop_frame,
              operations: importOperations(),
              kind: cleanup.kind === 'auto' ? '' : cleanup.kind,
              sea_level: seaLevel,
              ocean_sensitivity: cleanup.ocean_sensitivity,
              intents: ['coastline', 'elevation'],
              legend: importLegend(),
              // A drawing's painted cover counts like a colour map's classes
              // when the interview decides which questions to ask.
              drawn: Boolean(upload.drawn),
              ...(upload.drawn?.rivers?.length && upload.drawn.rivers_mode !== 'generated'
                ? { drawn_rivers: upload.drawn.rivers } : {}),
              ...(cleanup.shape ? { shape: cleanup.shape } : {}),
              complete_world: cleanup.extent_chosen ? cleanup.complete_world : null,
              completion_fill: cleanup.completion_fill,
              coverage_fraction: cleanup.coverage_fraction,
              centre_latitude: cleanup.centre_latitude,
              ocean_margin: cleanup.ocean_margin,
              import_rivers: requestedRivers(),
              target_land_fraction: cleanup.target_land_fraction,
              painted_classes: Array.isArray(upload.drawn?.cover?.classes)
                ? upload.drawn.cover.classes.filter(c => typeof c === 'string') : [],
              // Guide layers ride along only when there are any.
              ...(guidePayload(upload) ? { guides: guidePayload(upload) } : {}),
            }),
          });
          const data = await response.json();
          if (!response.ok) {
            throw new Error(data.error || t('could not read that file'));
          }
          if (requestId !== cleanup.request_id
              || upload !== state.terrainImportUpload) return false;
          // The build must read the map the way this review did.
          if (data.white_sea) cleanup.white_sea = true;
          // Whole planet or one region of it: the reader suggests, the
          // author decides, and a decision is never overturned by a redraw.
          upload.world_extent = upload.drawn
            ? { suggested: 'planet', reason: 'Drawn on the blank canvas, which is a whole world that wraps east to west.' }
            : (data.world_extent || null);
          if (!cleanup.extent_chosen && data.world_extent?.suggested) {
            cleanup.complete_world = data.world_extent.suggested === 'region';
            const known = data.world_extent.region_world;
            if (!cleanup.region_world && known) cleanup.region_world = { ...known };
          }
          if (!cleanup.extent_chosen && !cleanup.shape && !upload.drawn
              && Object.hasOwn(importShapes, data.world_extent?.shape)) {
            // A heightmap of a flat world or a ringworld says so: read it
            // again on that surface, which places it.
            cleanup.shape = data.world_extent.shape;
            cleanup.extent_chosen = true;
            void inspectImportSource();
            return true;
          }
          // A preset region follows the sheet's own shape, known only now
          // when it was chosen before the map (Create › A region › Draw it).
          const sheetRatio = Number(data.world_extent?.aspect?.ratio);
          if (cleanup.region_world && cleanup.region_world.size !== 'custom' && sheetRatio > 0) {
            cleanup.region_world = { ...regionPreset(cleanup.region_world.size, sheetRatio),
              latitude_band: cleanup.region_world.latitude_band || 'auto' };
          }
          // The placement reports the width it actually used: the one that
          // reaches a typed share of the planet, or the author's own width
          // capped by how tall their sheet is. Adopt it either way, so the
          // control can never show a width the world was not built at.
          const asked = cleanup.target_land_fraction;
          if (Number.isFinite(data.placement?.requested_longitude_fraction)
              && data.placement.enabled) {
            cleanup.coverage_fraction = data.placement.requested_longitude_fraction;
          }
          cleanup.coverage_ceiling =
            Number(data.placement?.max_coverage_fraction) || 0.90;
          cleanup.target_land_fraction = null;
          const reached = Number(data.placement?.imported_land_fraction || 0);
          cleanup.target_out_of_reach = asked != null
            && Math.abs(reached - asked) > Math.max(asked * 0.02, 1e-5)
            ? asked : null;
          upload.source_data_url = data.source_data_url || '';
          upload.preview_data_url = data.preview_data_url || '';
          upload.placement_data_url = data.placement?.preview_data_url || '';
          upload.shape_placement = data.shape_placement || null;
          upload.placement_land_fraction = reached;
          upload.coastline_shape = data.source?.working_shape;
          upload.coastline_placement = data.placement?.enabled ? {
            canvas: data.placement.canvas_shape,
            placed: data.placement.placed_shape,
            crop: data.placement.source_trim_box,
          } : null;
          upload.land_mask_data_url = data.land_mask_data_url || '';
          upload.sheet_land_share = Number(data.after?.land_share);
          // The regions the reading was decided on, for Swap regions.
          upload.regions_data_url = data.regions_data_url || '';
          upload.reading_label = data.reading_label || '';
          upload.reading_method = data.interpretation?.method || '';
          upload.interview = data.interview || null;
          // Whose rivers the reading recommends, which stands until the
          // author answers (riverMode).
          upload.river_reading = data.map_rivers || null;
          // The reading presets for common map styles (world/import_presets.py).
          upload.styles = Array.isArray(data.styles) ? data.styles : [];
          upload.guide_errors = data.guides?.errors || {};
          // What each guide layer read, for the Build sheet's summary.
          upload.guide_layers = data.guides?.layers || {};
          // A plate map's regions become the Tectonic Director's plates.
          context.onPlateGuide?.(plateGuide(data));
          const blocked = Object.keys(upload.guide_errors).length > 0;
          if (carry && blocked) {
            // A guide that cannot be read stops a build; say so where the
            // confirmation was.
            upload.confirmation_lost = 'a guide layer';
            upload.confirmed_inputs = null;
          }
          const keeps = carry && !blocked;
          upload.confirm_pending = false;
          if (keeps) upload.confirmation_lost = null;
          // An outcome this reading no longer offers falls back to a rebuild.
          upload.outcomes = Array.isArray(data.outcomes) ? data.outcomes : [];
          upload.preserved_world = Boolean(data.preserved_world);
          if (data.rebuild_snapshot) upload.rebuild_snapshot = true;
          if (data.recommended_outcome && !carry) {
            cleanup.outcome = data.recommended_outcome;
            if (data.rebuild_snapshot || data.world_extent?.suggested !== 'region') cleanup.complete_world = false;
            if (data.rebuild_snapshot) {
              cleanup.despeckle = false;
              cleanup.crop_frame = false;
              cleanup.extent_chosen = true;
              cleanup.import_rivers = 'generated';
              cleanup.rivers_chosen = true;
              if (Number.isInteger(data.rebuild_seed)) {
                const seed = node('header-seed-input');
                if (seed) { seed.value = String(data.rebuild_seed); seed.dispatchEvent(new Event('input', {bubbles:true})); }
              }
            }
          }
          if (!upload.outcomes.some(row => row.id === cleanup.outcome && row.available)) {
            cleanup.outcome = 'reconstruct';
          }
          // Answers only count for questions this reading still asks.
          cleanup.answers = Object.fromEntries(Object.entries(cleanup.answers || {})
            .filter(([question, option]) => interviewApi?.option(upload.interview, question, option)));
          upload.interpretation = {
            kind: data.using_kind,
            crop_frame: cleanup.crop_frame,
            requested_kind: cleanup.kind,
            // What the preview was actually read at, which is what the world
            // must be built at -- not the "work it out" the request carried.
            sea_level: Number.isFinite(Number(data.sea_level))
              ? Number(data.sea_level) : seaLevel,
            ocean_sensitivity: cleanup.ocean_sensitivity,
            ...(cleanup.shape ? { shape: cleanup.shape } : {}),
            complete_world: cleanup.complete_world,
            completion_fill: cleanup.completion_fill,
            coverage_fraction: cleanup.coverage_fraction,
            centre_latitude: cleanup.centre_latitude,
            ocean_margin: cleanup.ocean_margin,
            region_world: cleanup.region_world ? { ...cleanup.region_world } : null,
            import_rivers: riverMode(),
            outcome: cleanup.outcome,
            preserve_world: cleanup.preserve_world,
            operations: importOperations(),
            legend: importLegend(),
            reading: data.reading ? {
              readable: !!data.reading.readable,
              classes: data.reading.classes || {},
              summary: data.reading.summary || '',
            } : null,
            answers: { ...cleanup.answers },
            measurements: { ...cleanup.measurements },
            // Names read off the picture and accepted in the review; a
            // recipe's own list stands until the picture is read again.
            map_labels: upload.map_text
              ? acceptedNames(upload.map_text.labels)
              : (Array.isArray(previousNames) ? previousNames : (upload.restored_names || [])),
            confirmed: keeps,
          };
          // Each page's columns scroll on their own; keep where each was.
          const scrolled = Array.from(panel.querySelectorAll?.('.import-visuals, .import-controls') || [])
            .map(column => column.scrollTop || 0);
          const panelScroll = panel.scrollTop || 0;
          const openSections = Array.from(panel.querySelectorAll?.('details[open]') || [])
            .map(section => section.className);
          recordReading();
          renderImportWorkshop(panel, data);
          panel.removeAttribute?.('aria-busy');
          Array.from(panel.querySelectorAll?.('details') || []).forEach(section => {
            if (openSections.includes(section.className)) section.open = true;
          });
          panel.scrollTop = panelScroll;
          Array.from(panel.querySelectorAll?.('.import-visuals, .import-controls') || [])
            .forEach((column, index) => { column.scrollTop = scrolled[index] || 0; });
          const status = node('terrain-heightfield-status');
          if (status) {
            status.textContent = t('{name} · preview ready · not generated yet', { name: upload.name });
          }
          syncImportGenerateAvailability();
          return true;
        } catch (error) {
          if (requestId !== cleanup.request_id || upload !== state.terrainImportUpload) return false;
          upload.confirm_pending = false;
          panel.removeAttribute?.('aria-busy');
          if (!panel.querySelector('.import-controls')) {
            panel.innerHTML = importSourceControls() + '<h5 data-i18n="Reading your map">Reading your map</h5>'
              + `<p class="cell-error">${escapeHtml(error.message)}</p>`;
          }
          const status = node('terrain-heightfield-status');
          if (status) status.textContent = t('Could not update the preview: {error}', { error: error.message });
          syncImportGenerateAvailability();
          return false;
        }
      }

      /* ---- guide layers ------------------------------------------------
         Extra maps of the same area as the main one: a heightmap sets the
         heights inside its coastline, a Köppen climate map or a biome or
         colour map says what grows where, a tectonic map draws the plates.
         The main map keeps the coastline. See world/import_guides.py.

         Each one has a card on the review's Guide layers page that says,
         before anything is uploaded, exactly how its file is read, and
         afterwards what was read: the file, its size and pixels, what it was
         read as, the classes or zones it carries and a picture of the
         reading -- or the reason it could not be used. */
      const GUIDE_CARDS = Object.freeze([
        Object.freeze({ kind: 'height', title: 'Heightmap', action: 'Add a heightmap',
          changes: 'Sets the heights inside your coastline instead of simulating them.',
          accept: '.png,.jpg,.jpeg,.tif,.tiff,.webp,.bmp,.gif,.npy,.npz,.csv,.tsv,.txt,.asc',
          formats: 'PNG, JPEG, TIFF or GeoTIFF, WebP, BMP or GIF pictures; .npy, .npz, .asc, .csv, .tsv or .txt grids of numbers.' }),
        Object.freeze({ kind: 'koppen', title: 'Köppen climate map', action: 'Add a Köppen map',
          changes: 'Says which Köppen climate zone each place is in: it sets what grows there and leans the warmth and rainfall toward that zone.',
          accept: '.png,.gif,.bmp,.webp,.tif,.tiff,.jpg,.jpeg',
          formats: 'A PNG, GIF or BMP keeps its colours exact; a JPEG or WebP works, but its blurred edges read less cleanly.' }),
        Object.freeze({ kind: 'biome', title: 'Biome or colour map', action: 'Add a biome map',
          changes: 'Says where forest, grassland, desert, wetland, tundra and ice go, in your own colours.',
          accept: '.png,.jpg,.jpeg,.tif,.tiff,.webp,.bmp,.gif',
          formats: 'Any colour picture: PNG, JPEG, TIFF, WebP, BMP or GIF.' }),
        Object.freeze({ kind: 'tectonic', title: 'Tectonic plate map', action: 'Add a plate map',
          changes: 'Draws the plates whose edges shape the generated mountains and coasts.',
          accept: '.png,.jpg,.jpeg,.webp,.tif,.tiff,.bmp',
          formats: 'An opaque PNG of 2 to 16 plates, at most 4 megapixels; or rough lines painted over any picture of your map, a JPEG up to 32,768 pixels wide.' }),
        Object.freeze({ kind: 'rivers', title: 'Rivers and lakes', action: 'Add a river map',
          changes: 'Draws your rivers, lakes and drainage basins: they become the world\'s rivers, and the ground is shaped so the water runs along them.',
          accept: '.png,.jpg,.jpeg,.webp,.tif,.tiff,.bmp,.gif',
          formats: 'A transparent PNG, or lines on white, showing the same area as your main map: rivers in one colour, lakes filled in another or drawn wide, and drainage-basin outlines in a third if you have them.' }),
        Object.freeze({ kind: 'mountains', title: 'Mountain guide', action: 'Add a mountain guide',
          changes: 'Marks where mountains go: CartoVox builds its own ranges there, with ridges, foothills and valleys, and keeps its other ranges low.',
          accept: '.png,.jpg,.jpeg,.webp,.tif,.tiff,.bmp,.gif',
          formats: 'A transparent PNG with the mountains painted in, or dark marks on a light picture, showing the same area as your main map. Or paint them here, over your coastline.' }),
      ]);
      const cardFor = kind => GUIDE_CARDS.find(card => card.kind === kind) || GUIDE_CARDS[0];
      // Guides that say what grows where: one at a time.
      const COVER_GUIDES = Object.freeze(['koppen', 'biome']);
      // What the readers' own tables say (GET /api/import-workshop/guide-keys).
      let guideKeys = null;
      let guideKeysRequest = null;
      // A line each card keeps after its file is removed, until it changes.
      const guideNotes = {};

      /* How a plate map is read: its format and, for painted lines, the
         line colour, colour tolerance, gap bridging and placement the
         author chose (world/tectonic_painted.py). Absent ones are the
         reader's own: the detected colour, the defaults, the fitted place. */
      const PAINTED_KEYS = Object.freeze(['line_colour', 'tolerance', 'gap', 'placement']);
      function tectonicSettings(entry) {
        const format = entry?.format || 'boundary-lines';
        const settings = { format };
        if (format === 'painted-lines') {
          PAINTED_KEYS.forEach(key => {
            if (entry[key] !== undefined && entry[key] !== null) settings[key] = entry[key];
          });
        }
        return settings;
      }

      /* How a river map is read (world/river_guide.py): the river, lake and
         basin colours the author chose ("none" for no lakes or basins), the
         colour tolerance, the gap joined, and whose rivers the world gets.
         Absent ones are the reader's own. */
      const RIVER_COLOUR_KEYS = Object.freeze(['river_colour', 'lake_colour', 'basin_colour', 'legend']);
      const RIVER_KEYS = Object.freeze([...RIVER_COLOUR_KEYS, 'colour_count', 'tolerance', 'gap', 'mode']);
      function riverSettings(entry) {
        const settings = {};
        RIVER_KEYS.forEach(key => {
          if (entry?.[key] !== undefined && entry?.[key] !== null) settings[key] = entry[key];
        });
        return settings;
      }

      /* How a mountain guide is read (world/mountain_guide.py): one strength
         for every mark, or darker marks higher; whether CartoVox may raise
         its own ranges too; and whether it was painted here, on the sheet
         itself, so the main map's crop and turns are not applied twice. */
      function mountainSettings(entry) {
        return { strength: entry?.strength || 'mountains', own_ranges: Boolean(entry?.own_ranges),
          ...(entry?.on_sheet ? { on_sheet: true } : {}) };
      }

      function guideSettings(kind, entry) {
        if (kind === 'tectonic') return tectonicSettings(entry);
        if (kind === 'rivers') return riverSettings(entry);
        if (kind === 'mountains') return mountainSettings(entry);
        return {};
      }

      /* Painting the mountain guide over the coastline, on this page. The
         strokes are kept as shares of the sheet so a re-render redraws them
         at any size; Use this painting turns them into a transparent PNG
         whose greys say the strength (world/mountain_guide.py PAINT_GREY). */
      const MOUNTAIN_GREY = Object.freeze({ hills: 175, mountains: 95, high: 15 });
      const mountainPaint = { open: false, strength: 'mountains', size: 3, strokes: [], drawing: null };

      function drawMountainStrokes(canvas, strokes) {
        const pen = canvas?.getContext?.('2d');
        if (!pen) return;
        pen.clearRect(0, 0, canvas.width, canvas.height);
        pen.lineCap = 'round';
        pen.lineJoin = 'round';
        for (const stroke of strokes) {
          const grey = MOUNTAIN_GREY[stroke.strength] ?? MOUNTAIN_GREY.mountains;
          pen.strokeStyle = `rgb(${grey}, ${grey}, ${grey})`;
          pen.fillStyle = pen.strokeStyle;
          pen.lineWidth = Math.max(1, stroke.size / 100 * canvas.width);
          const [first, ...rest] = stroke.points;
          pen.beginPath();
          pen.moveTo(first[0] * canvas.width, first[1] * canvas.height);
          if (!rest.length) pen.lineTo(first[0] * canvas.width + 0.01, first[1] * canvas.height);
          rest.forEach(([x, y]) => pen.lineTo(x * canvas.width, y * canvas.height));
          pen.stroke();
        }
      }

      function refreshMountainPaint() {
        const host = node('import-workshop');
        const canvas = host?.querySelector?.('[data-import-mountain-canvas]');
        const base = host?.querySelector?.('[data-import-mountain-base]');
        if (!canvas) return;
        if (base?.naturalWidth) {
          const height = Math.max(1, Math.round(canvas.width * base.naturalHeight / base.naturalWidth));
          if (canvas.height !== height) canvas.height = height;
        }
        const strokes = mountainPaint.drawing
          ? [...mountainPaint.strokes, mountainPaint.drawing] : mountainPaint.strokes;
        drawMountainStrokes(canvas, strokes);
        host.querySelectorAll?.('[data-import-mountain-brush]').forEach(button => {
          button.setAttribute('aria-pressed', String(button.dataset.importMountainBrush === mountainPaint.strength));
        });
        const use = host.querySelector?.('[data-import-mountain-use]');
        if (use) use.disabled = !mountainPaint.strokes.length;
      }

      function renderMountainPaint() {
        const preview = state.terrainImportUpload?.preview_data_url || '';
        const brush = (name, label) => `<button type="button" class="btn btn-ghost btn-sm" data-import-mountain-brush="${name}" aria-pressed="${mountainPaint.strength === name}">${escapeHtml(t(label))}</button>`;
        return `<div class="import-mountain-paint" data-import-mountain-paint>
            <div class="import-mountain-paint-sheet">
              <img src="${escapeHtml(preview)}" alt="${escapeHtml(t('Your coastline, to paint the mountains on'))}" data-import-mountain-base>
              <canvas width="960" height="480" data-import-mountain-canvas aria-label="${escapeHtml(t('Paint the mountains here'))}"></canvas>
            </div>
            <div class="import-mountain-paint-tools">
              <div class="plate-motion-speeds" role="group" aria-label="${escapeHtml(t('Mountain strength'))}">
                ${brush('hills', 'Hills')}${brush('mountains', 'Mountains')}${brush('high', 'High peaks')}
              </div>
              <label class="import-mountain-size"><span data-i18n="Brush">Brush</span>
                <input type="range" min="0.5" max="12" step="0.5" value="${mountainPaint.size}" data-import-mountain-size></label>
              <button type="button" class="btn btn-ghost btn-sm" data-import-mountain-clear data-i18n="Clear">Clear</button>
              <button type="button" class="btn btn-primary btn-sm" data-import-mountain-use ${mountainPaint.strokes.length ? '' : 'disabled'} data-i18n="Use this painting">Use this painting</button>
              <button type="button" class="btn btn-ghost btn-sm" data-import-mountain-close data-i18n="Close">Close</button>
            </div>
            <p class="side-note" data-keep-note data-i18n="Paint where the mountains go, over your land. Light strokes are hills, mid strokes mountains, dark strokes high peaks. Paint over the sea raises nothing.">Paint where the mountains go, over your land. Light strokes are hills, mid strokes mountains, dark strokes high peaks. Paint over the sea raises nothing.</p>
          </div>`;
      }

      function useMountainPainting() {
        const upload = state.terrainImportUpload;
        const base = node('import-workshop')?.querySelector?.('[data-import-mountain-base]');
        if (!upload || !mountainPaint.strokes.length) return;
        const canvas = document.createElement('canvas');
        canvas.width = base?.naturalWidth || 960;
        canvas.height = base?.naturalHeight || 480;
        drawMountainStrokes(canvas, mountainPaint.strokes);
        const dataUrl = canvas.toDataURL('image/png');
        upload.guides = { follow_biomes: true, ...(upload.guides || {}),
          mountains: { name: 'painted mountain guide.png', size: Math.round(dataUrl.length * 0.75),
            data_url: dataUrl, strength: 'by-tone', on_sheet: true,
            own_ranges: Boolean(upload.guides?.mountains?.own_ranges) } };
        mountainPaint.open = false;
        delete guideNotes.mountains;
        updateOverrideCount();
        inspectImportSource();
      }

      function guidePayload(upload) {
        const guides = upload?.guides;
        if (!guides || !GUIDE_KINDS.some(kind => hasSource(guides[kind]))) return null;
        const payload = { follow_biomes: guides.follow_biomes !== false };
        GUIDE_KINDS.forEach(kind => {
          if (hasSource(guides[kind])) {
            payload[kind] = { name: guides[kind].name, ...sourceRef(guides[kind]),
              ...guideSettings(kind, guides[kind]) };
          }
        });
        return payload;
      }

      /* How many guide layers the map carries now, for the step bar. */
      function guideCount(upload = state.terrainImportUpload) {
        return GUIDE_KINDS.filter(kind => hasSource(upload?.guides?.[kind])).length;
      }

      async function loadGuideKeys() {
        if (guideKeys) return guideKeys;
        if (!guideKeysRequest) {
          guideKeysRequest = (async () => {
            try {
              const response = await fetch('/api/import-workshop/guide-keys');
              const data = await response.json();
              if (!response.ok || !data?.koppen) return null;
              guideKeys = data;
              // The cards were drawn without the tables; draw them again.
              const host = node('import-workshop');
              if (host?.querySelector?.('[data-import-guide-cards]') && state.terrainImportUpload) {
                for (const card of GUIDE_CARDS) {
                  const how = host.querySelector?.(`[data-import-guide-how="${card.kind}"] .import-guide-rules`);
                  if (how) how.innerHTML = guideRules(card.kind);
                }
              }
              return data;
            } catch (_error) {
              return null;
            } finally {
              guideKeysRequest = null;
            }
          })();
        }
        return guideKeysRequest;
      }

      function formatBytes(bytes) {
        const value = Number(bytes) || 0;
        if (value >= 1024 * 1024) return `${decimalText((value / 1024 / 1024).toFixed(1))} MB`;
        if (value >= 1024) return `${Math.round(value / 1024)} KB`;
        return `${value} bytes`;
      }

      function formatPixels(shape) {
        return Array.isArray(shape) && shape.length === 2
          ? `${localeNumber(Number(shape[1]))} × ${localeNumber(Number(shape[0]))} px` : '';
      }

      function percent(share) {
        const value = Math.max(0, Number(share) || 0) * 100;
        return value > 0 && value < 1 ? '<1%' : `${Math.round(value)}%`;
      }

      // A swatch is the data's own colour, set inline: no stylesheet colour.
      function swatch(hex, label = '') {
        return `<span class="import-key-swatch" style="background:${escapeHtml(hex)}"${
          label ? ` title="${escapeHtml(label)}"` : ' aria-hidden="true"'}></span>`;
      }

      /* Exactly how each kind is read, from the readers' own tables where
         they have one. Shown before a file is chosen, and kept a click away
         afterwards. */
      function guideRules(kind) {
        const keys = guideKeys;
        const limit = `${maxSourceMegabytes} MB`;
        if (kind === 'height') {
          return `<ul class="import-guide-rule-list">
            <li><strong data-i18n="Grey tones:">Grey tones:</strong> ${escapeHtml(t('white is high, black is low; 8- or 16-bit PNG and TIFF keep the most steps. Over your land the tones are stretched between their 1st and 99.5th percentile, so a heightmap drawn with a black sea still spends its whole range on the land. Their order is kept and they are scaled like any heightmap import.'))}</li>
            <li><strong data-i18n="Hypsometric colours:">Hypsometric colours:</strong> ${escapeHtml(t('a physical map\'s green lowlands, tan, brown and white peaks are read by that colour ramp.'))}</li>
            <li><strong data-i18n="Metres:">Metres:</strong> ${escapeHtml(t('a GeoTIFF with elevations, or a grid of numbers, stays in metres; land under 2 m is lifted to 2 m.'))}</li>
            <li><strong data-i18n="The sea floor:">The sea floor:</strong> ${escapeHtml(t('a sea drawn darker than the land and shaped keeps its shape below the water; one flat tone gets a generated sea floor. In metres, depths below sea level are kept and anything else becomes a shallow shelf.'))}</li>
            <li><strong data-i18n="Not used:">Not used:</strong> ${escapeHtml(t('the guide\'s own coastline. Your main map decides land and sea, and no ranges are raised from its colours once heights are given.'))}</li>
            <li>${escapeHtml(t('Up to {limit}.', { limit }))}</li>
          </ul>`;
        }
        if (kind === 'koppen') {
          const rows = keys?.koppen?.codes || [];
          const tolerance = Number(keys?.koppen?.tolerance) || 32;
          const table = rows.length ? `<div class="import-key-table" role="list" aria-label="Köppen colours and what each becomes" data-i18n-attrs="aria-label">${rows.map(row => `
            <div class="import-key-row" role="listitem">
              ${swatch(row.hex)}<span class="import-key-code">${escapeHtml(row.code)}</span>
              <span class="import-key-name">${escapeHtml(row.name)}${row.shares_colour_with
                ? ` <em>${escapeHtml(t('(shares {code}\'s colour)', { code: row.shares_colour_with }))}</em>` : ''}</span>
              <span class="import-key-hex">${escapeHtml(row.hex)}</span>
              <span class="import-key-cover">→ ${escapeHtml(row.cover_label)} · ${escapeHtml(Units.format('temperature-c', row.typical_c))}, ${escapeHtml(Units.format('precipitation-mm', row.typical_mm))}</span>
            </div>`).join('')}</div>` : '<p class="side-note" data-keep-note data-i18n="The colour table is loading.">The colour table is loading.</p>';
          return `<ul class="import-guide-rule-list">
            <li><strong data-i18n="Matched, not guessed:">Matched, not guessed:</strong> ${escapeHtml(t('every pixel is matched to the nearest colour of the standard Köppen–Geiger palette (Beck et al. 2018, the colours most published Köppen maps use). Within {tolerance} of that colour (straight-line RGB distance, about {perChannel} per channel) it counts as that zone.', {
              tolerance: String(tolerance), perChannel: Math.round(tolerance / Math.sqrt(3)) }))}</li>
            <li><strong data-i18n="Not recognised:">Not recognised:</strong> ${escapeHtml(t('thin seams between two zones and thin lettering take their neighbours\' zone first. Any other colour (borders, labels, a legend box, a colour outside the palette) is left to the simulation, and its share is reported. If most of your land matches no zone, the map is refused.'))}</li>
            <li><strong data-i18n="What a zone does:">What a zone does:</strong> ${escapeHtml(t('its cover (the table) becomes the biome while "Follow" is on, the kind chosen by the simulated climate; and the yearly warmth and rainfall are pulled part of the way toward the zone\'s typical values: by default rainfall 60% of the way and warmth half of it, never more than {limit}. "How closely should the climate follow your colours?" on Details sets how far.', { limit: Units.format('temperature-delta-c', 10) }))}</li>
            <li><strong data-i18n="What it does not do:">What it does not do:</strong> ${escapeHtml(t('it does not set monthly temperatures or the season the rain falls in, so the world\'s own Köppen map, read from its simulated climate, can differ in places.'))}</li>
            <li>${escapeHtml(t('Best drawn at the same size and over the same area as your main map.'))}</li>
          </ul>
          ${table}
          <div class="import-guide-keys">
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Save a labelled picture of the colours recognised in this guide." data-import-key-download="koppen" data-key-format="png" data-i18n="Download colour key">Download colour key</button>
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Save the guide colours as a palette for your painting program." data-import-key-download="koppen" data-key-format="gpl" data-i18n="Palette for GIMP or Krita">Palette for GIMP or Krita</button>
          </div>`;
        }
        if (kind === 'biome') {
          const steps = keys?.biome?.steps || [];
          const classes = keys?.biome?.classes || [];
          return `<ol class="import-guide-rule-list">${steps.map(step => `<li>${escapeHtml(step)}</li>`).join('')
            || `<li>${escapeHtml(t('Your land\'s colours are grouped and each group is given a class by its hue, saturation and lightness.'))}</li>`}</ol>
          ${classes.length ? `<div class="import-key-table is-classes" role="list" aria-label="Colours and the class each reads as" data-i18n-attrs="aria-label">${classes.map(row => `
            <div class="import-key-row" role="listitem">
              ${swatch(row.hex)}<span class="import-key-code">${escapeHtml(row.label)}</span>
              <span class="import-key-name">${escapeHtml(row.rule)}</span>
            </div>`).join('')}</div>` : ''}
          <p class="side-note" data-keep-note>${escapeHtml(keys?.biome?.plain || '')} ${escapeHtml(t('Every colour group can be corrected in "What the colours mean" once the map is added; the swatches above are colours each rule reads safely.'))}</p>
          <div class="import-guide-keys">
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Save a labelled picture of the colours recognised in this guide." data-import-key-download="biome" data-key-format="png" data-i18n="Download colour key">Download colour key</button>
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Save the guide colours as a palette for your painting program." data-import-key-download="biome" data-key-format="gpl" data-i18n="Palette for GIMP or Krita">Palette for GIMP or Krita</button>
          </div>`;
        }
        if (kind === 'mountains') {
          return `<ul class="import-guide-rule-list">
            <li><strong data-i18n="Marks, not mountains:">Marks, not mountains:</strong> ${escapeHtml(t('the opaque pixels of a transparent picture, or dark marks on a light one, say where mountains go. Strokes become ranges along their length; a round patch becomes a massif whose ridges follow the nearest plate edge.'))}</li>
            <li><strong data-i18n="Strength:">Strength:</strong> ${escapeHtml(t('Hills, Mountains or High peaks for every mark, or Darker is higher, where light grey is hills, mid grey mountains and black high peaks. Paint the mountains here does the same.'))}</li>
            <li><strong data-i18n="Built, not stamped:">Built, not stamped:</strong> ${escapeHtml(t('the plates raise the ranges the way they raise their own, with parallel ridges, foothills and valleys, and the rivers, ice and weather then wear them and cast their rain shadows.'))}</li>
            <li><strong data-i18n="Your other ground stays low:">Your other ground stays low:</strong> ${escapeHtml(t('outside the marks CartoVox keeps its own ranges down so they do not compete with yours, unless you let it raise them too.'))}</li>
            <li>${escapeHtml(t('Marks over the sea raise nothing: your main map keeps the coastline. A heightmap\'s own heights are kept; the guide then adds nothing.'))}</li>
          </ul>`;
        }
        if (kind === 'rivers') {
          return `<ul class="import-guide-rule-list">
            <li><strong data-i18n="Rivers:">Rivers:</strong> ${escapeHtml(t('lines in one colour, found by themselves (a watery blue first, or black lines on a light picture) or picked by you. Thick strokes are thinned to their middles; an end that stops just short of another river, a lake or the coast is joined to it.'))}</li>
            <li><strong data-i18n="Lakes:">Lakes:</strong> ${escapeHtml(t('areas filled in a second colour, or the river colour drawn wide. Each becomes a lake at the size you drew it, overflowing down the river that leaves it.'))}</li>
            <li><strong data-i18n="Drainage basins:">Drainage basins:</strong> ${escapeHtml(t('outlines in a third colour, if you have them. The ground rises toward them, so the divides between your rivers lie where you drew them.'))}</li>
            <li><strong data-i18n="The ground follows your rivers:">The ground follows your rivers:</strong> ${escapeHtml(t('each river runs to the coast it climbs least to reach, and the ground under it is cut so the water need not climb. On a heightmap your heights win: nothing beside a river is touched, and a river that would need a cut through a ridge ends before it. Your coastline does not move.'))}</li>
            <li><strong data-i18n="Whose rivers:">Whose rivers:</strong> ${escapeHtml(t('with Only my rivers, no other river is drawn on your map. Mine plus generated tributaries lets generated streams join your rivers.'))}</li>
            <li>${escapeHtml(t('A river network that reaches neither the coast nor a lake is ringed in red: its water runs to its lowest end and on by the ground.'))}</li>
          </ul>`;
        }
        return `<ul class="import-guide-rule-list">
          <li><strong data-i18n="Boundary lines:">Boundary lines:</strong> ${escapeHtml(t('thin black or grey lines on white, as a PNG or JPEG; each closed interior is a plate. Specks, lettering, gaps up to 1% of the width and lines that stop at the left or right edge are forgiven; an open end left over is ringed in red on the picture.'))}</li>
          <li><strong data-i18n="Plate colours:">Plate colours:</strong> ${escapeHtml(t('exact solid colours, one per plate, with no outlines, labels or blended edges.'))}</li>
          <li><strong data-i18n="Painted lines:">Painted lines:</strong> ${escapeHtml(t('lines in one bright colour, or black lines on a light picture, painted over any picture of your map, such as a render of your GeoJSON files. Thick strokes, small gaps and loose ends are fine; you pick or confirm the colour, and place the picture on your land.'))}</li>
          <li>${escapeHtml(t('2 to 16 connected plates, each at least 1% of the sheet. The left and right edges join, as on a globe.'))}</li>
          <li>${escapeHtml(t('Geometry guides the generated relief. Speed, direction and boundary types remain simulated, and a heightmap keeps priority over generated relief.'))}</li>
        </ul>`;
      }

      /* What each detail's grid can hold of the drawn rivers and lakes
         (world/author_drainage.py grid_fit), so none is lost unsaid. */
      function riverFit(read) {
        const names = { sketch: 'Sketch', quick: 'Quick', full: 'Full' };
        const whole = row => row.rivers_apart === row.rivers && row.lakes_held === row.lakes;
        const all = read.fit[0] || {};
        // A region's own map is finer than any drawing read (region_drawing.py).
        const region = Boolean(cleanup.region_world);
        const lines = region ? `<li data-river-fit="region">${escapeHtml(t(
          'Your map is a region: its own map is fine enough to hold all {rivers} rivers and {lakes} lakes.',
          { rivers: all.rivers || 0, lakes: all.lakes || 0 }))}</li>` : read.fit.map(row => `<li data-river-fit="${row.detail}">${escapeHtml(t(
          '{detail} detail: {rivers} of {allRivers} rivers and {lakes} of {allLakes} lakes keep a place of their own.',
          { detail: t(names[row.detail]), rivers: row.rivers_apart, allRivers: row.rivers,
            lakes: row.lakes_held, allLakes: row.lakes }))}</li>`).join('');
        const left = (read.left_out?.rivers || 0) + (read.left_out?.lakes || 0);
        return `</p><ul class="import-guide-notes" data-river-fits>${lines}${left ? `<li>${escapeHtml(t(
          '{count} more marks than CartoVox can hold were left out. No drawing has that many: check the colour tolerance.', { count: left }))}</li>` : ''}</ul><p>${
          region || read.fit.every(whole) ? '' : escapeHtml(t('The rest are finer than one cell of the world map: a river that close to a longer one runs along it, and a lake under half a cell is left out. A finer detail keeps more of them.'))}`;
      }

      /* The same count for rivers brought any other way: in a map file, on
         the drawing canvas, or read off the picture and kept. */
      function renderRiverFit(fit) {
        if (!fit?.length) return '';
        const whole = fit.every(row => row.rivers_apart === row.rivers);
        const region = Boolean(cleanup.region_world);
        const lines = region ? `<li data-river-fit="region">${escapeHtml(t(
          'Your map is a region: its own map is fine enough to hold all {rivers} rivers.',
          { rivers: count(fit[0].rivers) }))}</li>` : fit.map(row => `<li data-river-fit="${row.detail}">${escapeHtml(t(
          '{detail} detail: {rivers} of {allRivers} rivers keep a course of their own.',
          { detail: t({ sketch: 'Sketch', quick: 'Quick', full: 'Full' }[row.detail]),
            rivers: count(row.rivers_apart), allRivers: count(row.rivers) }))}</li>`).join('');
        return `<ul class="import-guide-notes" data-river-fits="map">${lines}</ul>${region || whole ? ''
          : `<p class="side-note" data-keep-note>${escapeHtml(t('The rest are finer than one cell of the world map: a river that close to a longer one runs along it. A finer detail keeps more of them.'))}</p>`}`;
      }

      function guideStatus(kind, chosen, read, error) {
        if (error) {
          return `<p class="workshop-warn import-guide-status is-error" data-import-guide-status role="status">${
            escapeHtml(error)}</p>`;
        }
        if (chosen && !read) {
          return `<p class="import-guide-status is-reading" data-import-guide-status role="status"><span class="spinner"></span>${
            escapeHtml(t('Reading {name}…', { name: chosen.name }))}</p>`;
        }
        if (!read) {
          const note = guideNotes[kind];
          return `<p class="import-guide-status${note ? ' is-removed' : ''}" data-import-guide-status role="status">${
            escapeHtml(t(note || 'Not added. Nothing changes until you add one or drop a file on this card.'))}</p>`;
        }
        const facts = [chosen?.name || read.filename, formatBytes(read.file_bytes || chosen?.size),
          formatPixels(read.shape)].filter(Boolean).join(' · ');
        let detail = '';
        if (kind === 'height') {
          const readAs = read.read_as || t('heights');
          detail = read.sea ? t('Read as {kind}; sea floor: {sea}.', { kind: readAs, sea: read.sea })
            : t('Read as {kind}.', { kind: readAs });
        } else if (kind === 'koppen') {
          const zones = (read.codes || []).slice(0, 10).map(row =>
            `<span class="import-zone-chip">${swatch(row.hex)}${escapeHtml(row.code)} ${percent(row.share_of_land)}</span>`).join('');
          detail = `${escapeHtml(read.summary || '')}${zones ? `</p><p class="import-zone-chips">${zones}` : ''}`;
        } else if (kind === 'biome') {
          detail = escapeHtml(read.summary || t('Classes read.'));
        } else if (kind === 'rivers' || kind === 'mountains') {
          detail = escapeHtml(read.summary || '') + (read.fit ? riverFit(read) : '');
        } else {
          const plates = { count: read.plate_count || 0 };
          detail = escapeHtml(`${{
            'plate-colors': t('{count} plate regions, read as plate colours.', plates),
            'painted-lines': t('{count} plate regions, read as painted lines.', plates),
          }[read.format] || t('{count} plate regions, read as boundary lines.', plates)} ${t('Each region is one plate. Draw an arrow on it under Plate motion to set where it drifts and how fast; until you do, its speed and direction are simulated.')}`);
        }
        const notes = (read.notes || []).map(note => `<li>${escapeHtml(note)}</li>`).join('');
        return `<div class="import-guide-status is-read" data-import-guide-status role="status">
            <p><b data-i18n="Added">Added</b> ${escapeHtml(facts)}</p>
            <p>${detail}</p>
            ${notes ? `<ul class="import-guide-notes">${notes}</ul>` : ''}
          </div>`;
      }

      function renderGuideCard(card, report) {
        const upload = state.terrainImportUpload;
        const guides = upload?.guides || {};
        const kind = card.kind;
        const chosen = hasSource(guides[kind]) ? guides[kind] : null;
        const read = chosen ? (report?.layers || {})[kind] : null;
        const error = chosen ? (report?.errors || {})[kind] : null;
        // Boundary lines refused for open ends come with the lines drawn
        // and each open end ringed, so the author can find them.
        const refused = error ? (report?.error_previews || {})[kind] : null;
        const picture = refused
          ? `<figure class="import-guide-picture"><img src="${escapeHtml(refused)}" alt="${escapeHtml(t('The open ends in {name}', { name: chosen.name }))}" data-import-guide-picture="${kind}" data-import-guide-open-ends><figcaption data-i18n="White is your line, amber a bridged gap; a red ring marks an open end that closes nothing.">White is your line, amber a bridged gap; a red ring marks an open end that closes nothing.</figcaption></figure>`
          : read?.preview_data_url
          ? `<figure class="import-guide-picture"><img src="${escapeHtml(read.preview_data_url)}" alt="${escapeHtml(t('How CartoVox read {name}', { name: chosen.name }))}" data-import-guide-picture="${kind}"><figcaption>${escapeHtml(t({
            height: 'As read: grey land, white highest; blue sea',
            koppen: 'As read: each zone in its colour; checkered grey is not recognised',
            biome: 'As read: each class in its colour; checkered grey is plain land',
            tectonic: 'Plate regions · coastline in white · boundaries in dark ink',
            rivers: 'As read: rivers pale blue, lakes blue, joined gaps amber, basin outlines violet; a red ring marks a river that reaches no coast or lake',
            mountains: 'As read: hills tan, mountains brown, high peaks white; marks over the sea dimmed',
          }[kind]))}</figcaption></figure>`
          : `<div class="import-guide-picture is-empty" aria-hidden="true"><span>${escapeHtml(chosen && !error ? t('Reading') : t('No file yet'))}</span></div>`;
        const compare = read?.preview_data_url;
        const conflicts = error ? 1 : kind === 'tectonic' && read?.world?.regions?.length
          ? plateMotionsApi()?.review(read.world, currentPlateMotions()).conflicts.length || 0
          : (read?.notes || []).length;
        const extent = read?.fitted_to || report?.reading_shape;
        const stateName = error ? 'error' : read ? 'read' : chosen ? 'reading' : 'empty';
        return `<article class="import-guide-card" data-import-guide-row="${kind}" data-guide-state="${stateName}">
            ${picture}
            <div class="import-guide-body">
              <header class="import-guide-copy">
                <h6>${escapeHtml(t(card.title))}</h6>
                <p>${escapeHtml(t(card.changes))}</p>
              </header>
              ${guideStatus(kind, chosen, read, error)}
              ${chosen ? `<p class="side-note" data-keep-note data-guide-facts>${escapeHtml([
                chosen.name.split('.').at(-1).toUpperCase(), t('Same area, same sheet.'),
                extent && formatPixels(extent), t('Conflicts') + ' · ' + conflicts,
              ].filter(Boolean).join(' · '))}</p>` : ''}
              <div class="import-guide-buttons">
                <button type="button" class="btn btn-ghost btn-sm" data-tip="${escapeHtml(t(card.changes))}" data-import-guide-choose="${kind}">${
                  chosen ? escapeHtml(t('Replace')) : escapeHtml(t(card.action))}</button>
                ${compare ? `<button type="button" class="btn btn-ghost btn-sm" data-compare-guide="${kind}" title="Compare original and reading" data-i18n-attrs="title" data-i18n="Compare">Compare</button>` : ''}
                ${chosen ? `<button type="button" class="btn btn-ghost btn-sm" data-tip="Stop using this file as a guide for the world." data-import-guide-remove="${kind}" data-i18n="Remove">Remove</button>` : ''}
                ${kind === 'tectonic' ? `<label class="import-tectonic-format" data-i18n="Read tectonic map as">Read tectonic map as
                  <select data-tip="Choose whether colours identify plates or mark their boundaries." data-import-tectonic-format>
                    <option value="boundary-lines" ${!['plate-colors', 'painted-lines'].includes(guides.tectonic?.format) ? 'selected' : ''} data-i18n="Boundary lines">Boundary lines</option>
                    <option value="plate-colors" ${guides.tectonic?.format === 'plate-colors' ? 'selected' : ''} data-i18n="Plate colours">Plate colours</option>
                    <option value="painted-lines" ${guides.tectonic?.format === 'painted-lines' ? 'selected' : ''} data-i18n="Painted lines">Painted lines</option>
                  </select></label>
                  <button type="button" class="btn btn-ghost btn-sm" data-tip="Save a sample plate map to use as a drawing template." data-import-tectonic-example data-i18n="Download example PNG">Download example PNG</button>
                  ${read?.world?.regions?.length ? `<button type="button" class="btn btn-ghost btn-sm" data-import-plate-motions data-i18n="Give the plates motions">Give the plates motions</button>` : ''}` : ''}
                ${kind === 'mountains' ? `<button type="button" class="btn btn-ghost btn-sm" data-tip="Draw the ranges the world builder should raise on this coastline." data-import-mountain-paint-open data-i18n="Paint the mountains">Paint the mountains</button>
                  ${chosen ? `<label class="import-tectonic-format"><span data-i18n="Strength">Strength</span>
                  <select data-import-mountain-strength>
                    ${[['mountains', 'Mountains'], ['hills', 'Hills'], ['high', 'High peaks'], ['by-tone', 'Darker is higher']]
                      .map(([value, label]) => `<option value="${value}" ${(chosen.strength || 'mountains') === value ? 'selected' : ''}>${escapeHtml(t(label))}</option>`).join('')}
                  </select></label>` : ''}
                  <label class="import-mountain-own"><input type="checkbox" data-tip="Allow the terrain simulation to add ranges outside your mountain marks." data-import-mountain-own ${guides.mountains?.own_ranges ? 'checked' : ''}> <span data-i18n="Let CartoVox raise its own ranges elsewhere too">Let CartoVox raise its own ranges elsewhere too</span></label>` : ''}
                <button type="button" class="text-btn" data-tip="See which colours and marks CartoVox recognises in this guide." data-import-guide-explain="${kind}" data-i18n="How it is read">How it is read</button>
              </div>
            </div>
            ${kind === 'mountains' && mountainPaint.open ? renderMountainPaint() : ''}
            ${kind === 'tectonic' && chosen && chosen.format === 'painted-lines' ? renderPainted(chosen, read) : ''}
            ${kind === 'tectonic' && read?.world?.regions?.length ? renderPlateMotions(read.world) : ''}
            ${kind === 'rivers' && chosen ? renderRivers(chosen, read, report?.river_palette) : ''}
          </article>`;
      }

      /* Painted lines (world/tectonic_painted.py): the line colour --
         detected, sampled from the picture or the author's own -- how near
         a colour counts, how wide a gap is bridged, and where the picture
         lies on the map, with the two pictures that show each. The last
         reading's placement is what a typed edge changes. */
      let paintedRead = null;
      function renderPainted(chosen, read) {
        const painted = read?.painted || {};
        paintedRead = read?.painted || paintedRead;
        const colour = String(chosen.line_colour || painted.line_colour || '#e02020');
        const tolerance = Number(chosen.tolerance ?? painted.tolerance ?? 90);
        const tenths = value => Math.round(Number(value) * 1000) / 10;
        const gap = tenths(chosen.gap ?? painted.gap ?? 0.04);
        const box = chosen.placement || painted.placement || { left: 0, top: 0, width: 1, height: 1 };
        const source = chosen.line_colour ? t('Your colour') : painted.colour_source === 'detected' ? t('Detected') : '';
        const placed = t({ chosen: 'Placed by you', fitted: 'Fitted to your land',
          land: 'Over the box your land fills', sheet: 'Over the whole map' }[painted.placement_source] || '');
        const deg = painted.placement_degrees;
        const lon = value => `${decimalText(Math.abs(value).toFixed(1))}°${value < 0 ? 'W' : 'E'}`;
        const lat = value => `${decimalText(Math.abs(value).toFixed(1))}°${value < 0 ? 'S' : 'N'}`;
        const where = deg ? t('{west} to {east}, {north} to {south}', { west: lon(deg.west), east: lon(deg.east),
          north: lat(deg.north), south: lat(deg.south) }) : '';
        // The picture's vivid colours that lie in strokes; every vivid one
        // when none does, so there is still something to pick from.
        const candidates = painted.candidates || [];
        const strokes = candidates.filter(row => Number(row.line_like) >= 0.6);
        const samples = (strokes.length ? strokes : candidates).slice(0, 4).map(row => `<button type="button" class="import-painted-sample" data-import-painted-sample="${escapeHtml(row.hex)}" aria-pressed="${row.hex === colour}" title="${escapeHtml(t('{percent}% of it lies in narrow strokes', { percent: Math.round((row.line_like || 0) * 100) }))}">${swatch(row.hex)}<span>${escapeHtml(row.hex)}</span></button>`).join('');
        const edge = (key, label, value, low) => `<label class="import-painted-field"><span>${escapeHtml(t(label))}</span>
            <input type="number" data-import-painted-place="${key}" value="${value}" min="${low}" max="100" step="0.001"></label>`;
        const pictures = read?.lines_preview_data_url ? `<div class="import-painted-pictures">
            <figure class="import-guide-picture"><img src="${escapeHtml(read.lines_preview_data_url)}" alt="${escapeHtml(t('The lines read from {name}', { name: chosen.name }))}" data-import-painted-picture="lines"><figcaption data-i18n="White is your paint, amber a bridged gap; a red ring marks a loose end, which divides nothing.">White is your paint, amber a bridged gap; a red ring marks a loose end, which divides nothing.</figcaption></figure>
            <figure class="import-guide-picture"><img src="${escapeHtml(read.align_preview_data_url)}" alt="${escapeHtml(t('{name} placed over your land', { name: chosen.name }))}" data-import-painted-picture="align"><figcaption data-i18n="Your coastline in blue under the picture. Move and size the picture until the two agree.">Your coastline in blue under the picture. Move and size the picture until the two agree.</figcaption></figure>
          </div>` : '';
        return `<section class="import-painted" data-import-painted>
            <fieldset class="import-painted-controls">
              <legend data-i18n="Read the painted lines">Read the painted lines</legend>
              <div class="import-painted-colour">
                <label class="import-painted-field"><span data-i18n="Line colour">Line colour</span>
                  <input type="color" data-import-painted-colour value="${escapeHtml(colour)}"></label>
                ${source ? `<small class="import-painted-source">${escapeHtml(source)}</small>` : ''}
                ${chosen.line_colour ? '<button type="button" class="text-btn" data-import-painted-detect data-i18n="Detect again">Detect again</button>' : ''}
              </div>
              ${samples ? `<div class="import-painted-samples" role="group" aria-label="Colours sampled from the picture" data-i18n-attrs="aria-label">${samples}</div>` : ''}
              <label class="import-painted-field"><span data-i18n="Colour tolerance">Colour tolerance</span>
                <input type="range" data-import-painted-tolerance min="10" max="220" step="5" value="${Math.round(tolerance)}">
                <output>${Math.round(tolerance)}</output></label>
              <label class="import-painted-field"><span data-i18n="Bridge gaps up to">Bridge gaps up to</span>
                <input type="range" data-import-painted-gap min="0" max="10" step="0.5" value="${gap}">
                <output>${escapeHtml(t('{gap}% of the width', { gap }))}</output></label>
            </fieldset>
            <fieldset class="import-painted-controls">
              <legend data-i18n="Place it on your map">Place it on your map</legend>
              ${placed ? `<p class="import-painted-placed">${escapeHtml(placed)}${where ? ` · ${escapeHtml(where)}` : ''}</p>` : ''}
              <div class="import-painted-place">
                ${edge('left', 'Left edge, % across', tenths(box.left), -100)}
                ${edge('top', 'Top edge, % down', tenths(box.top), -100)}
                ${edge('width', 'Width, % of the map', tenths(box.width), 2)}
                ${edge('height', 'Height, % of the map', tenths(box.height), 2)}
              </div>
              <div class="import-guide-buttons">
                <button type="button" class="btn btn-ghost btn-sm" data-import-painted-fit data-i18n="Fit to my land">Fit to my land</button>
                <button type="button" class="btn btn-ghost btn-sm" data-import-painted-whole data-i18n="Whole map">Whole map</button>
              </div>
            </fieldset>
            ${pictures}
          </section>`;
      }

      function renderRivers(chosen, read, failedPalette) {
        const palette = read?.palette || failedPalette;
        const roles = [
          ['river', t('River')], ['lake', t('Lake')], ['basin', t('Drainage-basin outline')],
          ['land', t('Coast or land')], ['sea', t('Sea')], ['ignore', t('Ignore')],
        ];
        const figure = (key, src, caption) => `<figure>
          <img src="${escapeHtml(src)}" data-import-river-palette-picture="${key}" alt="${escapeHtml(caption)}">
          <figcaption>${escapeHtml(caption)}</figcaption>
        </figure>`;
        const pictures = palette?.posterised_data_url ? `
          <p class="side-note" data-keep-note>${escapeHtml(t('Click either picture to find its colour in the legend.'))}</p>
          <div class="import-river-palette-pictures">
            ${figure('source', palette.source_data_url, t('Original river map'))}
            ${figure('posterised', palette.posterised_data_url, t('Posterised river map'))}
          </div>` : '';
        const rows = (palette?.rows || []).map(row => `<div class="import-river-palette-row">
          <img src="${escapeHtml(row.crop_data_url)}" alt="">
          <span class="import-river-palette-colour">${swatch(row.hex)} <strong>${escapeHtml(row.hex)}</strong>
            <span>${percent(row.share)}</span></span>
          <label class="import-painted-field">
            <span>${escapeHtml(t('This is…'))}</span>
            <select data-import-river-role="${escapeHtml(row.hex)}"
                    aria-label="${escapeHtml(t('Meaning of {colour}', { colour: row.hex }))}">${roles.map(([role, label]) =>
              `<option value="${role}" ${row.role === role ? 'selected' : ''}>${escapeHtml(label)}</option>`).join('')}</select>
            ${row.detected ? `<small>${escapeHtml(t('Detected'))}</small>` : ''}
          </label>
        </div>`).join('');
        const tolerance = Math.round(Number(chosen.tolerance ?? read?.tolerance ?? 90));
        const mode = chosen.mode || read?.mode || 'only-mine';
        return `<section class="import-painted" data-import-rivers>
            <fieldset class="import-painted-controls import-river-palette">
              <legend data-i18n="Read the river map">Read the river map</legend>
              <label class="import-painted-field">
                <span>${escapeHtml(t('Colours to find'))}</span>
                <select data-import-river-count aria-label="${escapeHtml(t('Colours to find'))}">
                  <option value="auto">${escapeHtml(t('Auto'))}</option>
                  ${Array.from({ length: 11 }, (_, index) => index + 2).map(count =>
                    `<option value="${count}" ${Number(chosen.colour_count) === count ? 'selected' : ''}>${count}</option>`).join('')}
                </select>
              </label>
              <button type="button" class="text-btn" data-import-rivers-detect data-i18n="Detect again">Detect again</button>
              <label class="import-painted-field"><span data-i18n="Colour tolerance">Colour tolerance</span>
                <input type="range" data-import-rivers-tolerance min="10" max="220" step="5" value="${tolerance}">
                <output>${tolerance}</output></label>
              ${pictures}
              ${rows ? `<div class="import-river-palette-rows">${rows}</div>` : ''}
            </fieldset>
            <fieldset class="import-painted-controls">
              <legend data-i18n="Whose rivers">Whose rivers</legend>
              <label class="import-painted-field"><span data-i18n="Rivers in the world">Rivers in the world</span>
                <select data-import-rivers-mode>
                  <option value="only-mine" ${mode === 'only-mine' ? 'selected' : ''} data-i18n="Only my rivers">Only my rivers</option>
                  <option value="with-tributaries" ${mode === 'with-tributaries' ? 'selected' : ''} data-i18n="Mine plus generated tributaries">Mine plus generated tributaries</option>
                </select></label>
              <p class="side-note" data-keep-note data-i18n="Only my rivers draws no other river on your map, and no other lake if you drew any. Land CartoVox adds around a smaller map keeps its own.">Only my rivers draws no other river on your map, and no other lake if you drew any. Land CartoVox adds around a smaller map keeps its own.</p>
            </fieldset>
          </section>`;
      }

      function findRiverPaint(event, image) {
        const palette = image.closest('[data-import-rivers]');
        const poster = palette?.querySelector('[data-import-river-palette-picture="posterised"]');
        if (!poster?.naturalWidth) return;
        const rect = image.getBoundingClientRect();
        const sample = doc.createElement('canvas');
        sample.width = sample.height = 1;
        const context = sample.getContext('2d');
        const column = Math.min(poster.naturalWidth - 1,
          Math.max(0, Math.floor(poster.naturalWidth * (event.clientX - rect.left) / rect.width)));
        const row = Math.min(poster.naturalHeight - 1,
          Math.max(0, Math.floor(poster.naturalHeight * (event.clientY - rect.top) / rect.height)));
        context.drawImage(poster, column, row, 1, 1, 0, 0, 1, 1);
        const colour = '#' + Array.from(context.getImageData(0, 0, 1, 1).data.slice(0, 3),
          value => value.toString(16).padStart(2, '0')).join('');
        palette.querySelector(`[data-import-river-role="${colour}"]`)?.focus();
      }

      /* How each kind is read, in full, below the cards: visible before any
         file is chosen, and each section one click from its card. */
      function renderGuideExplanations() {
        return `<section class="import-guide-explain" aria-labelledby="import-guide-explain-title">
            <h6 id="import-guide-explain-title" data-i18n="How each guide is read">How each guide is read</h6>
            ${GUIDE_CARDS.map(card => `<details class="import-guide-how import-guide-how-${card.kind}" data-import-guide-how="${card.kind}" open>
                <summary>${escapeHtml(t(card.title))}</summary>
                <p class="import-guide-formats">${escapeHtml(t(card.formats))}</p>
                <div class="import-guide-rules">${guideRules(card.kind)}</div>
                ${card.kind === 'tectonic' ? `<p class="import-tectonic-scope" data-i18n="Geometry guides generated relief. Speed, direction and boundary types remain simulated. A height guide keeps priority over generated relief.">Geometry guides generated relief. Speed, direction and boundary types remain simulated. A height guide keeps priority over generated relief.</p>
                  <p class="side-note" data-keep-note data-i18n="Opaque PNG, 2–16 connected plates. Thin closed black lines on white, or exact solid colours without outlines or labels. Every plate covers at least 1% of the sheet. Left and right edges join; maps cover the same area. The example uses the selected format: redraw its two plate regions to match your map.">Opaque PNG, 2–16 connected plates. Thin closed black lines on white, or exact solid colours without outlines or labels. Every plate covers at least 1% of the sheet. Left and right edges join; maps cover the same area. The example uses the selected format: redraw its two plate regions to match your map.</p>
                  <p class="side-note" data-keep-note data-i18n="Painted lines: any picture of your map, a JPEG as large as 32,768 pixels wide, with the plate edges painted in one bright colour. Thick strokes, small gaps and loose ends are fine. Over GeoJSON files or shapefiles the picture is fitted to your land; check the placement picture and move it if the coastlines disagree.">Painted lines: any picture of your map, a JPEG as large as 32,768 pixels wide, with the plate edges painted in one bright colour. Thick strokes, small gaps and loose ends are fine. Over GeoJSON files or shapefiles the picture is fitted to your land; check the placement picture and move it if the coastlines disagree.</p>` : ''}
              </details>`).join('')}
          </section>`;
      }

      /* The Guide layers page: a card per kind in the main area, and beside
         it what every guide shares -- the same area, fitted to the main
         map's sheet, the coastline staying the main map's -- with the one
         switch that decides how closely the cover is followed. */
      /* Plate motion: an arrow per region of the plate map, drawn on the
         regions as the world will hold them (import-plate-motions.js). */
      function plateMotionsApi() {
        return globalThis.AtlasImportPlateMotions && context.plateMotions && context.setPlateMotion
          ? globalThis.AtlasImportPlateMotions : null;
      }

      function plateMotionWorld() {
        return state.terrainImportUpload?.guide_layers?.tectonic?.world || null;
      }

      /* The arrows as the build will take them, with the one being dragged. */
      function currentPlateMotions() {
        const motions = new Map(context.plateMotions?.() || []);
        if (plateMotionDrag?.motion) motions.set(plateMotionDrag.region, plateMotionDrag.motion);
        return motions;
      }

      const PLATE_EDGE_WORDS = {
        converge: 'Plates {first} and {second} converge along {share}% of their {km} km edge.',
        diverge: 'Plates {first} and {second} pull apart along {share}% of their {km} km edge.',
        transform: 'Plates {first} and {second} slide past each other along {share}% of their {km} km edge.',
      };

      function renderPlateMotions(world) {
        const api = plateMotionsApi();
        if (!api) return '';
        const motions = currentPlateMotions();
        const chosen = (world.regions || []).find(row => Number(row.id) === plateMotionSelected) || null;
        const motion = chosen ? motions.get(Number(chosen.id)) : null;
        const { edges, conflicts } = api.review(world, motions);
        const read = edges.filter(row => row.main);
        const line = !chosen
          ? t('Drag out of a plate\'s numbered dot to draw where it drifts; the arrow\'s length is its speed. A plate without an arrow keeps a simulated motion.')
          : motion
            ? t('Plate {plate} drifts {bearing}° at {speed} cm/yr.', { plate: Number(chosen.id) + 1,
              bearing: Math.round(motion.bearing_deg), speed: motion.speed_cm_yr })
            : t('Plate {plate} keeps a simulated motion. Drag out of its dot, or pick a speed, to give it one.',
              { plate: Number(chosen.id) + 1 });
        const presets = Object.keys(api.PRESETS).map(name => `<button type="button" class="btn btn-ghost btn-sm" `
          + `data-import-plate-preset="${name}" aria-pressed="${String(Boolean(motion
            && Math.abs(motion.speed_cm_yr - api.PRESETS[name]) < 0.05))}"${chosen ? '' : ' disabled'}>${escapeHtml(t({
            slow: 'Slow · 2 cm/yr', typical: 'Typical · 5 cm/yr', fast: 'Fast · 10 cm/yr' }[name]))}</button>`).join('');
        return `<section class="import-plate-motions" data-import-plate-motions-panel>
            <h6 data-i18n="Plate motion">Plate motion</h6>
            <svg class="import-plate-canvas" data-import-plate-canvas viewBox="0 0 ${api.SHEET.width} ${api.SHEET.height}"
                 role="img" aria-label="${escapeHtml(t('Your plate regions with their motion arrows'))}">${api.markup(world, motions, plateMotionSelected, escapeHtml)}</svg>
            <p class="import-plate-status" data-import-plate-status aria-live="polite">${escapeHtml(line)}</p>
            <div class="import-plate-buttons">${presets}
              <button type="button" class="btn btn-ghost btn-sm" data-import-plate-reverse${motion ? '' : ' disabled'} data-i18n="Reverse">Reverse</button>
              <button type="button" class="btn btn-ghost btn-sm" data-import-plate-clear${motion ? '' : ' disabled'} data-i18n="Leave it simulated">Leave it simulated</button>
            </div>
            ${conflicts.map(row => `<p class="workshop-warn" data-import-plate-conflict>${escapeHtml(t(
              'Plates {first} and {second} pull apart where your map draws mountains between them. The plates will open a rift there, not raise that range; turn an arrow toward the other plate to make them collide.',
              { first: row.between[0] + 1, second: row.between[1] + 1 }))}</p>`).join('')}
            ${read.length ? `<ul class="import-plate-edges">${read.map(row => `<li class="is-${row.main}">${escapeHtml(t(
              PLATE_EDGE_WORDS[row.main], { first: row.between[0] + 1, second: row.between[1] + 1,
                share: Math.round(row.share * 100), km: deviceNumber(Number(row.length_km || 0)) }))}</li>`).join('')}</ul>` : ''}
          </section>`;
      }

      function refreshPlateMotions({ canvasOnly = false } = {}) {
        const world = plateMotionWorld();
        const panel = node('import-workshop')?.querySelector?.('[data-import-plate-motions-panel]');
        if (!world || !panel) return;
        if (canvasOnly) {
          const canvas = panel.querySelector('[data-import-plate-canvas]');
          if (canvas) canvas.innerHTML = plateMotionsApi().markup(
            world, currentPlateMotions(), plateMotionSelected, escapeHtml);
          return;
        }
        panel.outerHTML = renderPlateMotions(world);
      }

      function sheetPoint(canvas, event) {
        const box = canvas.getBoundingClientRect();
        if (!(box.width > 0) || !(box.height > 0)) return null;
        const api = plateMotionsApi();
        return { x: (event.clientX - box.left) / box.width * api.SHEET.width,
          y: (event.clientY - box.top) / box.height * api.SHEET.height };
      }

      function setPlateMotion(region, motion) {
        context.setPlateMotion?.(region, motion);
        refreshPlateMotions();
      }

      function renderGuides(report, data = {}) {
        const upload = state.terrainImportUpload;
        const guides = upload?.guides || {};
        const cover = COVER_GUIDES.find(kind => hasSource(guides[kind])) || null;
        const warning = Math.round(((Number(guideKeys?.proportion_warning) || 1.08) - 1) * 100);
        const cards = GUIDE_CARDS.map(card => renderGuideCard(card, report)).join('');
        const reading = cover && data.reading
          ? renderReading(data.reading, { base: sourceImageUrl(guides[cover]), title: cover === 'koppen'
            ? t('What the colours mean on your Köppen map') : t('What the colours mean on your biome map') }) : '';
        const main = `<div class="import-guide-cards" data-import-guide-cards>${cards}</div>${reading}
          ${renderGuideExplanations()}
          <input type="file" class="hidden" data-import-guide-file
                 accept="${escapeHtml(GUIDE_CARDS[0].accept)}"
                 aria-label="Choose a guide layer file" data-i18n-attrs="aria-label">`;
        const side = `<fieldset class="import-guides" data-import-guides>
            <legend data-tip="${escapeHtml(t('Guide layers are extra maps of the same area. Each is stretched to cover your main map\'s whole sheet and given the same crop, turns and flips; if its proportions differ from the main map\'s by more than {warning}% it is still stretched, and its card says so. The main map keeps the coastline: outside it everything is water, and a guide never moves land or sea. A colour a guide cannot read is left to the simulation.', { warning }))}" data-i18n="Guide layers">Guide layers <small data-i18n="optional">optional</small></legend>
            <p class="import-guide-intro" data-keep-note data-i18n="Add separate height, climate, biome, plate and river maps to combine them with your main map. Every guide must show the same area as the main map.">Add separate height, climate, biome, plate and river maps to combine them with your main map. Every guide must show the same area as the main map.</p>
            <ul class="import-guide-shared">
              <li><strong data-i18n="Same area, same sheet.">Same area, same sheet.</strong> ${escapeHtml(t('Each guide is stretched to cover your main map\'s whole sheet, then given the same crop, turns and flips. If its proportions differ by more than {warning}% it is still stretched, and its card says so.', { warning }))}</li>
              <li><strong data-i18n="Your main map keeps the coastline.">Your main map keeps the coastline.</strong> ${escapeHtml(t('Outside it everything is water; a guide never moves land or sea.'))}</li>
              <li><strong data-i18n="Unreadable colours are left to the simulation,">Unreadable colours are left to the simulation,</strong> ${escapeHtml(t('and each card says how much of your land that was.'))}</li>
              <li><strong data-i18n="One map says what grows where:">One map says what grows where:</strong> ${escapeHtml(t('a Köppen map or a biome map, not both. Adding one replaces the other.'))}</li>
              <li data-i18n="Each guide is read as soon as you add it. Nothing is simulated until Build.">Each guide is read as soon as you add it. Nothing is simulated until Build.</li>
            </ul>
            <label class="switch import-guide-follow ${cover ? '' : 'hidden'}">
              <input type="checkbox" data-import-guide-follow ${guides.follow_biomes !== false ? 'checked' : ''}>
              <span class="switch-track"><span class="switch-thumb"></span></span>
              <span class="switch-text"><strong>${escapeHtml(cover === 'koppen' ? t('Follow the Köppen map') : t('Follow the biome map'))}</strong> <small data-i18n="On, its cover becomes the biomes, the kind chosen by the simulated climate. Off, it only leans rainfall and warmth.">On, its cover becomes the biomes, the kind chosen by the simulated climate. Off, it only leans rainfall and warmth.</small></span>
            </label>
            ${report?.summary ? `<p class="import-guide-summary" data-keep-note>${escapeHtml(report.summary)}</p>` : ''}
          </fieldset>`;
        return { main, side };
      }

      /* The card's own status line, written while the file is read. The
         review's step-1 status sits on a page that is not on screen here. */
      function setGuideStatus(kind, html) {
        const card = node('import-workshop')?.querySelector?.(`[data-import-guide-row="${kind}"]`);
        const status = card?.querySelector?.('[data-import-guide-status]');
        if (status) status.outerHTML = html;
        if (card?.dataset) card.dataset.guideState = 'reading';
        return Boolean(status);
      }

      function readGuideFile(kind, file) {
        const upload = state.terrainImportUpload;
        if (!file || !upload || !GUIDE_KINDS.includes(kind)) return false;
        const status = node('terrain-heightfield-status');
        const say = text => {
          if (status) status.textContent = text;
          setGuideStatus(kind, `<p class="import-guide-status is-reading" data-import-guide-status role="status"><span class="spinner"></span>${escapeHtml(text)}</p>`);
        };
        const refuse = text => {
          if (status) status.textContent = text;
          setGuideStatus(kind, `<p class="workshop-warn import-guide-status is-error" data-import-guide-status role="status">${escapeHtml(text)}</p>`);
        };
        if (file.size > maxSourceBytes) {
          refuse(tooLarge(t('{name} is larger than the current {size} MB limit, so it was not added.', { name: file.name, size: maxSourceMegabytes }), maxSourceBytes));
          return false;
        }
        if (!FileReaderClass) return false;
        delete guideNotes[kind];
        const commitGuide = (sourceFields) => {
          if (upload !== state.terrainImportUpload) return;
          const replaced = COVER_GUIDES.includes(kind)
            ? COVER_GUIDES.find(other => other !== kind && hasSource(upload.guides?.[other])) : null;
          upload.guides = { follow_biomes: true, ...(upload.guides || {}),
            [kind]: { name: file.name, size: file.size, ...sourceFields,
              // A plate map that is not a PNG is a picture with lines
              // painted over it; the strict formats read only exact PNGs.
              ...(kind === 'tectonic' ? { format: /\.png$/i.test(file.name)
                ? (upload.guides?.tectonic?.format || 'boundary-lines') : 'painted-lines' } : {}) } };
          if (replaced) {
            // One map says what grows where; the newer one is the answer.
            guideNotes[replaced] = `Removed ${upload.guides[replaced].name}: the ${
              kind === 'koppen' ? 'Köppen map' : 'biome map'} you added says what grows where now.`;
            delete upload.guides[replaced];
          }
          say(t('Reading {name}…', { name: file.name }));
          updateOverrideCount();
          inspectImportSource();
        };
        if (canStreamFile(file)) {
          say(t('Uploading {name}…', { name: file.name }));
          uploadStreamApi().uploadFile(file, {
            fetch,
            purpose: 'import_guide',
            onProgress: info => { if (upload === state.terrainImportUpload) say(info.text); },
          }).then(uploaded => {
            commitGuide({ upload_id: uploaded.upload_id, url: uploaded.url });
          }).catch(error => {
            if (upload === state.terrainImportUpload) {
              refuse(error?.message || t('The browser could not read {name}.', { name: file.name }));
            }
          });
          return true;
        }
        const reader = new FileReaderClass();
        reader.onload = () => commitGuide({ data_url: reader.result });
        reader.onerror = () => refuse(t('The browser could not read {name}.', { name: file.name }));
        say(`Reading ${file.name}…`);
        reader.readAsDataURL(file);
        return true;
      }

      function removeGuide(kind) {
        const upload = state.terrainImportUpload;
        if (!upload?.guides?.[kind]) return false;
        const name = upload.guides[kind].name || 'the guide';
        guideNotes[kind] = `Removed ${name}. The world no longer uses it.`;
        delete upload.guides[kind];
        if (!GUIDE_KINDS.some(other => upload.guides[other])) delete upload.guides;
        const status = node('terrain-heightfield-status');
        if (status) status.textContent = guideNotes[kind];
        updateOverrideCount();
        inspectImportSource();
        return true;
      }

      /* A key an author can prepare their file against: every colour, its
         exact hex and RGB, its name and what CartoVox makes of it, as a PNG
         sheet, or as a palette file a paint program loads into its swatches.
         Saved through a blob, which the desktop app keeps (a window.open of
         a data URL would leave for the system browser). */
      function keyRows(kind) {
        if (kind === 'koppen') {
          return (guideKeys?.koppen?.codes || []).filter(row => !row.shares_colour_with)
            .map(row => ({ hex: row.hex, rgb: row.rgb, name: `${row.code} · ${row.name}`,
              becomes: `${row.cover_label} · ${Units.format('temperature-c', row.typical_c)}, ${Units.format('precipitation-mm', row.typical_mm)}` }));
        }
        return (guideKeys?.biome?.classes || []).map(row => ({ hex: row.hex, rgb: row.rgb,
          name: row.label, becomes: row.rule }));
      }

      async function downloadKey(kind, format) {
        await loadGuideKeys();
        const rows = keyRows(kind);
        if (!rows.length) return false;
        const stem = kind === 'koppen' ? 'cartovox-koppen-colour-key' : 'cartovox-biome-colour-key';
        const title = kind === 'koppen' ? 'Köppen-Geiger colours (Beck et al. 2018)' : 'CartoVox biome map colours';
        if (format === 'gpl') {
          const lines = ['GIMP Palette', `Name: ${title}`, 'Columns: 6', '#',
            ...rows.map(row => `${row.rgb.map(v => String(v).padStart(3, ' ')).join(' ')}\t${row.name}`)];
          Helpers.saveBlob(new Blob([`${lines.join('\n')}\n`], { type: 'text/plain' }), `${stem}.gpl`, { document: doc });
          return true;
        }
        const canvas = doc.createElement?.('canvas');
        const drawing = canvas?.getContext?.('2d');
        if (!drawing) return false;
        const rowHeight = kind === 'koppen' ? 34 : 52;
        canvas.width = 1240;
        canvas.height = 96 + rows.length * rowHeight + 40;
        const wrap = (text, width) => {
          const lines = [''];
          String(text).split(/\s+/).forEach(word => {
            const line = lines[lines.length - 1];
            const next = line ? `${line} ${word}` : word;
            if (line && drawing.measureText(next).width > width) lines.push(word);
            else lines[lines.length - 1] = next;
          });
          return lines;
        };
        drawing.fillStyle = '#ffffff';
        drawing.fillRect(0, 0, canvas.width, canvas.height);
        drawing.fillStyle = '#1b1b1f';
        drawing.font = '600 22px sans-serif';
        drawing.fillText(title, 32, 44);
        drawing.font = '400 14px sans-serif';
        drawing.fillText(kind === 'koppen'
          ? 'Paint each zone in exactly this colour. CartoVox matches every pixel to the nearest one; As shares Aw\'s colour.'
          : 'Colours each rule reads safely. Any colour is grouped and classed; correct a group in "What the colours mean".', 32, 72);
        rows.forEach((row, index) => {
          const y = 96 + index * rowHeight;
          drawing.fillStyle = row.hex;
          drawing.fillRect(32, y, 56, rowHeight - 8);
          drawing.strokeStyle = '#1b1b1f';
          drawing.strokeRect(32.5, y + 0.5, 55, rowHeight - 9);
          drawing.fillStyle = '#1b1b1f';
          drawing.font = '600 15px sans-serif';
          drawing.fillText(row.name, 104, y + 18);
          drawing.font = '400 13px monospace';
          drawing.fillText(`${row.hex}  rgb(${row.rgb.join(', ')})`, 500, y + 18);
          drawing.font = '400 13px sans-serif';
          wrap(row.becomes, 480).slice(0, 3).forEach((line, index_) =>
            drawing.fillText(line, 720, y + 18 + index_ * 16));
        });
        drawing.font = '400 12px sans-serif';
        drawing.fillText('CartoVox · Create · Import or draw · Guide layers', 32, canvas.height - 16);
        const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
        if (!blob) return false;
        Helpers.saveBlob(blob, `${stem}.png`, { document: doc });
        return true;
      }

      /* ---- the review's pages ------------------------------------------
         One review, four pages, each a step of the Import/Draw path that
         create-workspace.js shows by name (data-import-page): the
         coastline, where the map sits on the planet, guide layers, and the
         map's details. Every page says what is decided on it and what comes
         next; nothing is simulated until Build. */
      const PAGES = Object.freeze(['review', 'placement', 'guides', 'details']);
      const PAGE_HEADS = Object.freeze({
        review: Object.freeze({ title: 'Check the coastline',
          purpose: 'Decide what is land and what is sea. Everything after this is built on the coastline you confirm here.',
          flow: 'Nothing is simulated yet. Next you place it on the planet; guide layers and details are optional; the world is simulated at Build.' }),
        placement: Object.freeze({ title: 'Place it on the planet',
          purpose: 'Say whether your map is the whole planet or one region of it, how much of the globe it covers and where it sits.',
          flow: 'This moves your land on the globe; it never changes the coastline you confirmed. Nothing is simulated until Build.' }),
        guides: Object.freeze({ title: 'Add guide layers',
          purpose: 'Optional maps of the same area that set the heights, the climate zones, what grows where or the plates.',
          flow: 'Each is read as soon as you add it and shown on its card. Your main map keeps the coastline; nothing is simulated until Build.' }),
        details: Object.freeze({ title: "Your map's details",
          purpose: "Optional: what you want from this map, the names written on it, and what it doesn't say.",
          flow: 'Every answer is an ordinary Advanced setting you can change later. Build is next: that is where the world is simulated.' }),
      });

      function renderPageHeads() {
        return PAGES.map(page => `<div class="import-page-head" data-import-page="${page}">
            <h5 data-import-page-title="${page}" tabindex="-1">${escapeHtml(t(PAGE_HEADS[page].title))}</h5>
            <p class="import-page-purpose">${escapeHtml(t(PAGE_HEADS[page].purpose))}</p>
            <p class="import-page-flow">${escapeHtml(t(PAGE_HEADS[page].flow))}</p>
          </div>`).join('');
      }

      /* On the later pages, while the coastline waits for its confirmation:
         why, and the one click that gives it. */
      function renderReconfirm() {
        const upload = state.terrainImportUpload;
        const confirmed = Boolean(upload?.interpretation?.confirmed);
        if (!upload || confirmed) {
          return '<div class="import-reconfirm" data-import-reconfirm-note hidden></div>';
        }
        const lost = upload.confirmation_lost || '';
        const blocked = Object.keys(upload.guide_errors || {}).length;
        return `<div class="import-reconfirm" data-import-reconfirm-note role="status">
            <p>${escapeHtml(lost
              ? t('Your change to {change} re-read the coastline, so it needs confirming again before Build.', { change: t(lost) })
              : t('The coastline is not confirmed yet. Build waits for it.'))}${blocked
              ? ` ${escapeHtml(t('A guide layer could not be read: remove or replace it first.'))}` : ''}</p>
            <div class="import-reconfirm-actions">
              ${blocked ? '' : '<button type="button" class="btn btn-ghost btn-sm" data-tip="Accept this reading of the coastline as the foundation for the world." data-import-reconfirm data-i18n="Confirm the coastline">Confirm the coastline</button>'}
              <button type="button" class="text-btn" data-tip="Return to the coastline preview to check how the map was read." data-create-go="review" data-i18n="Look at the coastline">Look at the coastline</button>
            </div>
          </div>`;
      }

      /* Land shares the build refuses: the same bounds as
         world/import_workshop.prepare_generation. */
      function unbuildableShare(share) {
        return Number.isFinite(share) && (share < 0.005 || share > 0.995);
      }

      function readinessText() {
        const upload = state.terrainImportUpload;
        if (upload?.interpretation?.confirmed) return t('Ready to generate');
        if (upload?.interpretation && unbuildableShare(Number(upload.sheet_land_share)))
          return t('Needs both land and sea');
        if (upload?.confirmation_lost) return t('Changed: {change} · confirm again', { change: t(upload.confirmation_lost) });
        return t('Coastline not confirmed yet');
      }

      function renderShapeOptions(placement) {
        const entry = (value, label) =>
          `<option value="${value}" ${cleanup.shape === value ? 'selected' : ''}>${escapeHtml(t(label))}</option>`;
        let summary = '';
        if (placement) {
          const {shape, fit, width_km: width, height_km: height} = placement;
          const distance = km => globalThis.AtlasUnits.format('distance-km', km);
          const facts = [];
          if (shape === 'disc' || shape === 'disc-two') {
            facts.push(fit === 'exact'
              ? t('This is the whole map of a disc {width} across. It comes back at that size.', { width: distance(width) })
              : t('Each face is {width} across. Seawater fills the space around your map.', { width: distance(width) }));
            if (shape === 'disc-two') {
              facts.push(t('The left half of the image goes on the front and the right half goes on the back.'));
            }
          } else {
            facts.push(t('The surface opens out to {width} × {height}.', {
              width: distance(width), height: distance(height),
            }));
            if (shape === 'ringworld') facts.push(t('Left and right edges meet around the belt.'));
            if (shape === 'torus') facts.push(t('Left meets right around the hole. Top meets bottom around the tube.'));
            if (fit === 'pad') facts.push(t('The map keeps its proportions. Seawater fills the spare space.'));
            if (fit === 'stretch') facts.push(t('The map stretches to fit the supported proportions of this shape.'));
          }
          summary = `<p class="side-note" data-import-shape-fit>${escapeHtml(facts.join(' '))}</p>`;
        }
        return `<label class="composer-field"><span>${escapeHtml(t('World shape'))}</span>
            <select data-tip="Choose the surface on which to build the imported coastline." data-import-world-shape><option value="">${escapeHtml(t('Globe'))}</option>
              ${Object.entries(importShapes).map(([value, label]) => entry(value, label)).join('')}
            </select>
          </label>${summary}`;
      }

      function renderImportWorkshop(panel, data) {
        const upload = state.terrainImportUpload;
        pickSets = [];
        const placed = data.placement || {};
        globeReading = {
          picture: placed.globe_data_url || '',
          latitude: Array.isArray(placed.placed_latitudes)
            ? (placed.placed_latitudes[0] + placed.placed_latitudes[1]) / 2 : 0,
        };
        const after = data.after || {};
        const reading = (label, value) =>
          `<div class="cell-reading"><span>${escapeHtml(t(label))}</span>`
          + `<strong>${escapeHtml(String(value))}</strong></div>`;
        const share = Number(after.land_share || 0);
        const drawnWholePlanet = Boolean(upload?.drawn && !cleanup.complete_world && !cleanup.region_world);
        const coastPreview = data.preview_data_url || '';
        const extreme = share < 0.02 || share > 0.95;
        // The build refuses a sheet that is all one side of the coast
        // (prepare_generation), so say so here, where it can still be fixed,
        // rather than after the planet, guide and detail pages.
        const oneSided = unbuildableShare(share);
        const seaLevel = Number.isFinite(Number(data.sea_level))
          ? Number(data.sea_level) : (chosenSeaLevel() ?? 0.5);
        const seaSource = data.sea_level_source || null;
        // A heightmap whose sea floor runs straight up onto its land has no
        // shore to read: the water line is the reading's one real choice,
        // so its control is opened rather than left folded.
        const guessedWaterLine = data.using_kind === 'heightfield' && seaSource?.method === 'stated'
          && chosenSeaLevel() == null;
        const usesOceanPalette = [
          'colour-map', 'hypsometric-map', 'contour-map',
        ].includes(data.using_kind);
        const kindLabels = {
          'colour-map': 'Finished colour / political map',
          'land-water': 'Simple land and water mask',
          heightfield: 'Greyscale elevation heightmap',
          'elevation-metres': 'Numeric elevation in metres',
          'transparent-mask': 'Transparent land silhouette',
          'hypsometric-map': 'Hypsometric / physical relief map',
          'contour-map': 'Scanned contour / topographic map',
        };
        const confirmed = Boolean(upload?.interpretation?.confirmed);
        const guided = data.guides || {};
        const coverGuide = guided.layers?.koppen ? 'koppen' : guided.layers?.biome ? 'biome' : null;
        const guidePage = renderGuides(data.guides, data);
        const interview = interviewApi ? interviewApi.render(upload?.interview, cleanup.answers,
          { open: true, measured: cleanup.measurements }) : '';
        panel.innerHTML = `
          <!-- One band, not three. The page's title, the file it is about
               and the two things you can do to that file were stacked in
               separate rows saying nearly the same thing, which cost 90px
               above the previews on every screen. Each page has its own
               title and its own line on what happens there and next. -->
          <div class="import-workshop-head">
            <div class="import-workshop-title">
              <span class="eyebrow" data-i18n="Before any simulation">Before any simulation</span>
              ${renderPageHeads()}
            </div>
            ${importSourceControls()}
          </div>
          ${renderReconfirm()}
          ${upload?.bundled_reference === 'earth-etopo2022-1deg' ? `<p class="side-note" data-keep-note data-earth-reference>${escapeHtml(t(EARTH_REFERENCE_NOTE))}</p>` : ''}
          <!-- Page 1, the coastline: what is land and what is sea, and every
               control that changes it. Confirming here is what Build needs. -->
          <div class="import-review-layout import-page" data-import-page="review">
          <div class="import-visuals">
          <!-- On Create the main area shows one preview large, or both side
               by side. -->
          <div class="import-preview-switch" role="group" aria-label="Preview" data-i18n-attrs="aria-label">
            <button type="button" class="pill-btn" data-tip="Inspect the boundary CartoVox found between land and water." data-import-preview-show="placed" data-i18n="Coastline">Coastline</button>
            <button type="button" class="pill-btn" data-tip="Inspect the original map before any coastline processing." data-import-preview-show="source">${
              escapeHtml(upload?.drawn ? t('Your drawing') : t('Your map'))}</button>
            <button type="button" class="pill-btn" data-tip="Compare your original map with the detected coastline." data-import-preview-show="both" data-i18n="Side by side">Side by side</button>
            ${globePicture() ? '<button type="button" class="pill-btn" data-tip="Turn the land and sea CartoVox read on a globe, placed where a build would put them." data-import-preview-show="globe" data-i18n="Globe">Globe</button>' : ''}
          </div>
          <div class="import-preview-pair">
            <figure><img data-import-original data-import-zoom alt="${
              escapeHtml(upload?.drawn ? t('Your drawing') : t('The uploaded map'))}" title="Zoom in" data-i18n-attrs="title">${
              data.map_rivers?.overlay_data_url
                ? `<img class="import-river-overlay" data-import-river-overlay alt=""
                       aria-hidden="true" src="${data.map_rivers.overlay_data_url}">` : ''}<figcaption>${escapeHtml(
              state.terrainImportTrace ? t('Uploaded map (under your trace)')
                : upload?.drawn ? (cleanup.kind === 'land-water' ? t('Your coastline drawing') : t('Your drawing (heights as grey)')) : t('Uploaded map'))}</figcaption></figure>
            <!-- Both previews open the inspector. This one carried the
                 zoom-in cursor without the handle to go with it, so it
                 offered a zoom it could not do; the inspector shows the
                 source with this interpretation over it either way. -->
            <figure><img src="${coastPreview}" alt="${escapeHtml(t('Interpreted coastline'))}" title="Zoom in" data-world-placement data-import-zoom data-i18n-attrs="title"${upload?.drawn ? ' data-drawn-coast-preview' : ''}><figcaption>${escapeHtml(t('Interpreted coastline'))}</figcaption></figure>
            ${globePicture() ? `<figure data-import-globe hidden><figcaption>${escapeHtml(placedCaption())}<span class="import-globe-note" data-i18n="Nothing is simulated yet: you can still change the land.">Nothing is simulated yet: you can still change the land.</span></figcaption></figure>` : ''}
          </div>
          ${upload?.drawn
            ? `<p class="import-trace-note"><strong data-i18n="Drawn on the blank canvas">Drawn on the blank canvas</strong> · ${escapeHtml(
              upload.drawn.starter_seed !== null && upload.drawn.starter_seed !== undefined
                ? (upload.drawn.strokes === 1
                  ? t('1 stroke over starter seed {seed}', { seed: upload.drawn.starter_seed })
                  : t('{count} strokes over starter seed {seed}', { count: upload.drawn.strokes, seed: upload.drawn.starter_seed }))
                : (upload.drawn.strokes === 1 ? t('1 stroke') : t('{count} strokes', { count: upload.drawn.strokes })))}${
              upload.drawn.rivers?.length
                ? ` · ${escapeHtml(upload.drawn.rivers.length === 1 ? t('1 hand-drawn river')
                  : t('{count} hand-drawn rivers', { count: upload.drawn.rivers.length }))}` : ''}${
              upload.drawn.labels?.length
                ? ` · ${escapeHtml(upload.drawn.labels.length === 1 ? t('1 label')
                  : t('{count} labels', { count: upload.drawn.labels.length }))}` : ''}.
              ${upload.drawn.rivers?.length || upload.drawn.labels?.length
                ? `<em>${upload.drawn.rivers?.length
                  ? (upload.drawn.rivers_mode === 'generated'
                    ? `${t('Rivers kept as a record.')} `
                    : `${t('Rivers held as river lines.')} `)
                  : ''}${upload.drawn.labels?.length ? t('Labels return as an overlay.') : ''}</em> `
                : ''}
              ${upload.drawn.restored
                ? '<em data-i18n="Carried by a recipe; the canvas is not here.">Carried by a recipe; the canvas is not here.</em>'
                : '<button type="button" class="text-btn" data-import-draw data-i18n="Edit the drawing">Edit the drawing</button>'}</p>`
            : ''}
          ${upload?.drawn ? '' : pendingTraceNote()}
          ${state.terrainImportTrace
            ? `<p class="import-trace-note">${state.terrainImportTrace.swapped
              ? `<strong data-i18n="Corrected reading in use">Corrected reading in use</strong> · ${escapeHtml(
                state.terrainImportTrace.swapped === 1 ? t('1 region swapped between land and sea.')
                  : t('{count} regions swapped between land and sea.', { count: state.terrainImportTrace.swapped }))}`
              : `<strong data-i18n="Hand-traced coastline in use">Hand-traced coastline in use</strong> · ${escapeHtml(
                state.terrainImportTrace.counts.water === 1
                  ? t('{land} land, 1 water outline.', { land: state.terrainImportTrace.counts.land })
                  : t('{land} land, {water} water outlines.', { land: state.terrainImportTrace.counts.land,
                    water: state.terrainImportTrace.counts.water }))}`}
              <button type="button" class="text-btn" data-tip="Draw or correct the boundary between land and water on this image." data-import-trace data-i18n="Edit trace">Edit trace</button>
              <button type="button" class="text-btn" data-import-untrace data-i18n="Discard trace">Discard trace</button></p>`
            : ''}
          <div class="import-preview-actions">
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Enlarge the image to inspect the detected coastline." data-import-zoom data-i18n="Zoom &amp; inspect">Zoom &amp; inspect</button>
            ${upload?.drawn
              ? (upload.drawn.restored ? ''
                : '<button type="button" class="btn btn-ghost btn-sm" data-import-draw data-i18n="Back to the canvas">Back to the canvas</button>')
              : `<button type="button" class="btn btn-ghost btn-sm" data-tip="Draw or correct the boundary between land and water on this image." data-import-trace>${
                escapeHtml(traceActionLabel())}</button>`}
          </div>
          ${coverGuide
            ? `<p class="import-reading-moved side-note" data-keep-note>${escapeHtml(coverGuide === 'koppen'
              ? t('What grows where is read from your Köppen map on {guides}, not from this map\'s colours.')
              : t('What grows where is read from your biome map on {guides}, not from this map\'s colours.')).replace('{guides}',
              '<button type="button" class="text-btn" data-create-go="guides" data-i18n="Guide layers">Guide layers</button>')}</p>`
            : renderReading(data.reading)}
          </div>
          <div class="import-controls" role="region" aria-label="Coastline options" tabindex="0" data-i18n-attrs="aria-label">
          ${upload?.drawn ? `<label class="composer-field"><span data-i18n="Terrain inside your coastline">Terrain inside your coastline</span>
            <select data-import-relief>
              <option value="land-water" ${reliefChoice() === 'land-water' ? 'selected' : ''} data-i18n="Generate mountains, valleys and sea depths">Generate mountains, valleys and sea depths</option>
              <option value="guide" ${reliefChoice() === 'guide' ? 'selected' : ''} data-i18n="Use my drawing as a guide">Use my drawing as a guide</option>
              <option value="heightfield" ${reliefChoice() === 'heightfield' ? 'selected' : ''} data-i18n="Keep my elevations">Keep my elevations</option>
            </select>
          </label>
          ${renderGuideStrength()}` : `${renderStyleChoice(data)}<label class="composer-field import-kind"><span data-i18n="How should CartoVox read it?">How should CartoVox read it?</span>
            <select data-tip="Choose how CartoVox separates land, sea and elevation in this image." data-import-kind>
              <option value="auto" ${cleanup.kind === 'auto' ? 'selected' : ''} data-i18n="Auto-detect (recommended)">Auto-detect (recommended)</option>
              <option value="colour-map" ${cleanup.kind === 'colour-map' ? 'selected' : ''} data-i18n="Finished colour / political map">Finished colour / political map</option>
              <option value="land-water" ${cleanup.kind === 'land-water' ? 'selected' : ''} data-i18n="Simple land and water mask">Simple land and water mask</option>
              <option value="heightfield" ${cleanup.kind === 'heightfield' ? 'selected' : ''} data-i18n="Greyscale elevation heightmap">Greyscale elevation heightmap</option>
              <option value="transparent-mask" ${cleanup.kind === 'transparent-mask' ? 'selected' : ''} data-i18n="Transparent land silhouette">Transparent land silhouette</option>
              <option value="hypsometric-map" ${cleanup.kind === 'hypsometric-map' ? 'selected' : ''} data-i18n="Hypsometric / physical relief map">Hypsometric / physical relief map</option>
              <option value="contour-map" ${cleanup.kind === 'contour-map' ? 'selected' : ''} data-i18n="Scanned contour / topographic map (coastline)">Scanned contour / topographic map (coastline)</option>
            </select>
          </label>
          ${['heightfield', 'hypsometric-map'].includes(data.using_kind) && !data.guides?.layers?.height
            ? renderGuideStrength() : ''}`}
          ${upload?.drawn
            ? reading('read as', t({
              'land-water': 'Your coastline with generated relief',
              guide: 'Your drawing as a guide: its shape kept, the ground generated',
              heightfield: 'Your drawing, heights as grey, sea level 0.50',
            }[reliefChoice()] || ''))
            : reading('detected as', t('{reading} (suggested reading)', { reading: t(data.detected?.reading_label
              || kindLabels[data.detected?.kind] || data.detected?.kind || 'Unknown map type') }))}
          ${upload?.drawn ? '' : `<p class="side-note">${escapeHtml(data.detected?.reason || '')}</p>`}
          ${reading('land within source image', `${decimalText((share * 100).toFixed(1))}%`)}
          ${reading('separate landmasses', after.landmasses == null ? '—' : count(after.landmasses))}
          ${Number(after.landmasses) > 150 && !data.source?.vector && (cleanup.speck_cells || 8) < 256
            ? `<p class="side-note" data-keep-note data-import-scatter>${escapeHtml(t('{count} pieces of land: many are specks. Clear small islands to merge the scatter into cleaner coasts; Adjust coastline detection sets how small.', { count: count(after.landmasses) }))}
              <button type="button" class="text-btn" data-import-clear-scatter data-i18n="Clear small islands">Clear small islands</button></p>` : ''}
          ${oneSided ? `<div class="workshop-warn import-one-sided" role="alert">
              <p>${escapeHtml(share > 0.5
                ? t('All of this map reads as land, and a world needs both land and sea.')
                : t('None of this map reads as land, and a world needs both land and sea.'))}</p>
              <p>${escapeHtml(t('Swap land and sea, or choose another reading above.'))}</p>
              <button type="button" class="btn btn-ghost btn-sm" data-import-swap-sides data-i18n="Swap land and sea">Swap land and sea</button>
            </div>`
            : extreme ? `<p class="workshop-warn">${escapeHtml(share > 0.5
              ? t('Almost all of this file reads as land. Check the sea level, and whether the image needs inverting.')
              : t('Almost all of this file reads as water. Check the sea level, and whether the image needs inverting.'))}</p>` : ''}
          ${(data.interpretation?.warnings || []).map(note =>
            `<p class="workshop-warn">${escapeHtml(t(note))}</p>`).join('')}
          ${data.source?.frame ? `<label class="import-frame-choice">
            <input type="checkbox" data-import-crop-frame ${cleanup.crop_frame ? 'checked' : ''}>
            <span>${escapeHtml(data.source.frame.kind === 'sheet'
              ? t('Use the sheet of paper')
              : t('Use detected map area'))}</span>
          </label>` : ''}
          ${/* A drawing's rivers are its own lines (the strip under the
               preview counts them); reading the picture for blue lines said
               "No rivers were found" beside "1 hand-drawn river". */
            upload?.drawn ? '' : renderMapRivers(data.map_rivers)}
          ${renderRiverFit(data.river_fit)}
          <p class="workshop-boundary" data-import-boundary><strong data-i18n="Kept:">Kept:</strong> ${escapeHtml(t('the coastline shown above{heights}{cover}.', {
            heights: data.guides?.layers?.height ? t(', the heights from your heightmap guide')
              : guidedHeights(data) ? t(' and the shape of your heights')
              : ['heightfield', 'elevation-metres', 'hypsometric-map']
                .includes(data.using_kind) ? t(' and supplied or inferred heights') : '',
            cover: coverGuide
              ? (data.guides.follow_biomes
                ? (coverGuide === 'koppen' ? t(', and the cover painted on your Köppen map') : t(', and the cover painted on your biome map'))
                : (coverGuide === 'koppen' ? t(', and the classes read from your Köppen map') : t(', and the classes read from your biome map')))
              : data.reading?.readable ? t(', and the classes read from its colours') : '' }))}
            <strong data-i18n="Simulated:">Simulated:</strong> ${escapeHtml(t('{relief}climate, rivers, lakes, {biomes}, settlements, realms, names and lore{steered}.', {
              relief: guidedHeights(data) ? t('the ground inside that shape, ')
                : data.guides?.layers?.height
                || ['heightfield', 'elevation-metres', 'hypsometric-map']
                  .includes(data.using_kind) ? '' : t('terrain relief, '),
              biomes: coverGuide && data.guides.follow_biomes ? t('the biomes you did not paint') : t('biomes'),
              steered: data.reading?.readable ? t(', steered toward the classes you confirm') : '' }))}</p>
          ${guessedWaterLine ? `<p class="workshop-warn" data-import-water-guess>${escapeHtml(t('Nothing in this heightmap marks its shore, so the water line is a guess. Move Sea level until the coastline is the one you meant.'))}</p>` : ''}
          <details class="import-corrections" ${guessedWaterLine ? 'open' : ''}><summary data-i18n="Adjust coastline detection">Adjust coastline detection</summary>
          <h5 data-i18n="Correct the reading">Correct the reading</h5>
          <label class="switch"><input type="checkbox" data-tip="Swap land and sea" data-import-op="invert"
            ${cleanup.invert ? 'checked' : ''}>
            <span class="switch-track"><span class="switch-thumb"></span></span>
            <span class="switch-text"><strong data-i18n="Invert">Invert</strong></span></label>
          ${data.source?.vector
            /* A GeoJSON or shapefile has no stray marks: the cleanup took a
               thin continent for a pen stroke, so the server never runs it
               on one (world/import_workshop.py VECTOR_OUTLINES_KEPT). */
            ? `<p class="side-note" data-keep-note data-import-vector-kept data-i18n="Every polygon in the file is kept as drawn, however thin or small.">Every polygon in the file is kept as drawn, however thin or small.</p>`
            : `<label class="switch"><input type="checkbox" data-tip="Clear islands and lakes below the selected size." data-import-op="despeckle"
            ${cleanup.despeckle ? 'checked' : ''}>
            <span class="switch-track"><span class="switch-thumb"></span></span>
            <span class="switch-text"><strong data-i18n="Remove small artifacts">Remove small artifacts</strong></span></label>
            ${cleanup.despeckle ? `<label class="composer-field import-speck-size"><span data-i18n="Clear islands and lakes smaller than">Clear islands and lakes smaller than</span>
              <select data-import-speck-size>${SPECK_SIZES.map(row =>
                `<option value="${row.cells}" ${row.cells === (cleanup.speck_cells || 8) ? 'selected' : ''}>${escapeHtml(t(row.label))}</option>`).join('')}</select>
              <small data-i18n="For a map of many small islands: a larger size merges the scatter into fewer, cleaner coasts.">For a map of many small islands: a larger size merges the scatter into fewer, cleaner coasts.</small></label>` : ''}`}
          ${usesOceanPalette
            ? `<label class="composer-field"><span>${escapeHtml(t('Ocean colour tolerance · {percent}%', {
              percent: Math.round(cleanup.ocean_sensitivity * 100) }))}</span>
                <input type="range" min="0.08" max="0.45" step="0.01"
                       data-import-ocean value="${cleanup.ocean_sensitivity}">
                <small data-i18n="Raise if water is missing; lower if land turns to sea.">Raise if water is missing; lower if land turns to sea.</small></label>`
            : `<label class="composer-field"><span>${escapeHtml(seaSource && seaSource.method !== 'author'
              ? t('Sea level · {percent}% · read from your map', { percent: Math.round(seaLevel * 100) })
              : t('Sea level · {percent}%', { percent: Math.round(seaLevel * 100) }))}</span>
                <input type="range" min="0.05" max="0.95" step="0.01"
                       data-import-sea value="${seaLevel}">
                ${seaSource ? `<small>${escapeHtml(String(seaSource.detail || ''))}.</small>` : ''}</label>`}
          ${(data.applied || []).length
            ? `<p class="side-note">${escapeHtml(t('Applied: {steps}.', { steps: data.applied.map(step =>
              step.op).join(', ') }))}</p>` : ''}
          </details>
          ${renderImportReport(data.report, data.source)}
          <details class="import-guidance"><summary data-i18n="Which files work best?">Which files work best?</summary>
            <ul>
              <li><strong data-i18n="Colour maps:">Colour maps:</strong> ${escapeHtml(t('labels, borders and decorative relief are mostly ignored.'))}</li>
              <li><strong data-i18n="Land/water masks:">Land/water masks:</strong> ${escapeHtml(t('one clear colour for each.'))}</li>
              <li><strong data-i18n="Heightmaps:">Heightmaps:</strong> ${escapeHtml(t('dark low, bright high; a sea clipped flat is fine.'))}</li>
              <li><strong data-i18n="GeoJSON and shapefiles:">GeoJSON and shapefiles:</strong> ${escapeHtml(t('land polygons in longitude/latitude, Web Mercator or UTM; holes become lakes.'))}</li>
              <li><strong>STL / OBJ:</strong> ${escapeHtml(t('Z up in metres, sea level at zero.'))}</li>
              <li data-i18n="Best: an edge-to-edge world map near 2:1, without legends or frames.">Best: an edge-to-edge world map near 2:1, without legends or frames.</li>
              <li data-i18n="Heights, a Köppen or biome map and plates can come as separate guide layers, two pages on.">Heights, a Köppen or biome map and plates can come as separate guide layers, two pages on.</li>
            </ul>
          </details>
          </div>
          </div>
          <!-- Page 2, the planet: the same coastline, placed. The placement
               preview takes the whole main area. -->
          <div class="import-review-layout import-page" data-import-page="placement">
          <div class="import-visuals import-placement-visuals">
            <figure class="import-placement-figure"><img src="${(cleanup.shape ? data.land_mask_data_url : data.placement?.preview_data_url) || data.preview_data_url || ''}" alt="Your coastline placed on the world" title="Zoom in" data-import-zoom data-import-placement-preview data-i18n-attrs="title alt"><figcaption>${escapeHtml(cleanup.shape ? t('Coastline confirmed') : placedCaption())}</figcaption></figure>
          </div>
          <div class="import-controls" role="region" aria-label="Placement options" tabindex="0" data-i18n-attrs="aria-label">
          ${data.rebuild_snapshot ? '' : renderShapeOptions(data.shape_placement)}
          <div class="import-globe-placement" ${cleanup.shape ? 'hidden' : ''}>
          <!-- Where the globe stands now, before what changes it. -->
          <div class="import-placement-facts">
            ${data.placement ? `<p class="import-placement-summary" data-import-world-share>
              ${upload?.drawn
                ? escapeHtml(t('Land covers {picture}% of the picture and {globe}% of the globe.', {
                  picture: decimalText((share * 100).toFixed(1)),
                  globe: decimalText((data.placement.imported_land_fraction * 100).toFixed(1)),
                }))
                : escapeHtml(t('Imported land: {share}.', { share: '\u0001' })).replace('\u0001',
                  `<strong>${escapeHtml(t('{percent}% of the planet', { percent: decimalText((data.placement.imported_land_fraction * 100).toFixed(2)) }))}</strong>`)}
              ${cleanup.complete_world && cleanup.completion_fill === 'generated'
                ? escapeHtml(t('Purple: land CartoVox will generate, not counted here.')) : ''}
              ${cleanup.complete_world && data.placement.ocean_trim?.applied
                ? escapeHtml(t('{percent}% of your sheet\'s water was trimmed.', { percent: Math.round(data.placement.ocean_trim.water_removed * 100) }))
                : ''}
            </p>` : ''}
            ${Number(data.world_extent?.aspect?.ratio) > 0 ? `<p class="import-placement-summary">${escapeHtml(t(
              'Your sheet is {ratio} : 1; a whole planet is drawn 2 : 1.', { ratio: decimalText(Number(data.world_extent.aspect.ratio).toFixed(2)) }))}</p>` : ''}
          </div>
          <fieldset class="import-world-extent" data-import-extent-field>
            <legend data-i18n="What does this map show?">What does this map show?</legend>
            <label class="import-extent-choice ${cleanup.complete_world ? 'is-selected' : ''}">
              <input type="radio" name="import-extent" value="region" data-import-extent
                ${cleanup.complete_world ? 'checked' : ''}>
              <span class="import-extent-copy"><strong data-i18n="A region of a larger planet">A region of a larger planet</strong>
                <em data-control-help data-i18n="CartoVox places it on a globe and builds the rest of the world around it.">CartoVox places it on a globe and builds the rest of the world around it.</em></span>
            </label>
            <label class="import-extent-choice ${cleanup.complete_world || cleanup.region_world ? '' : 'is-selected'}">
              <input type="radio" name="import-extent" value="planet" data-import-extent
                ${cleanup.complete_world || cleanup.region_world ? '' : 'checked'}>
              <span class="import-extent-copy"><strong data-i18n="The whole planet">The whole planet</strong>
                <em data-control-help data-i18n="Left and right edges meet; top and bottom are the poles.">Left and right edges meet; top and bottom are the poles.</em></span>
            </label>
            <label class="import-extent-choice ${cleanup.region_world ? 'is-selected' : ''}">
              <input type="radio" name="import-extent" value="region-world" data-import-extent
                ${cleanup.region_world ? 'checked' : ''}>
              <span class="import-extent-copy"><strong data-i18n="A region at its true size">A region at its true size</strong>
                <em data-control-help data-i18n="Your map is the whole world: a county or a kingdom, built at its own scale on a planet CartoVox makes round it.">Your map is the whole world: a county or a kingdom, built at its own scale on a planet CartoVox makes round it.</em></span>
            </label>
            ${renderRegionWorld(data.world_extent?.aspect?.ratio)}
            ${drawnWholePlanet
              ? `<p class="side-note import-extent-reason" data-keep-note>${escapeHtml(t('The drawing canvas spans the whole planet, from pole to pole.'))}</p>`
              : !upload?.drawn && data.world_extent?.reason
                ? `<p class="side-note import-extent-reason" data-keep-note>${escapeHtml(t(data.world_extent.reason))}</p>` : ''}
            <div class="import-extent-placement ${cleanup.complete_world ? '' : 'hidden'}"
                 data-import-coverage-field>
              ${renderLandShareTarget(data.placement)}
              <label class="composer-field import-range-field">
                <span data-i18n="Map width in the world">Map width in the world <b data-import-coverage-label>${
                  escapeHtml(t('{percent}% of the world', { percent: Math.round(cleanup.coverage_fraction * 100) }))}</b></span>
                <input type="range" class="import-range" min="0.05" step="0.01"
                       max="${coverageCeiling()}"
                       style="--range-fill:${rangeFill(cleanup.coverage_fraction, 0.05, coverageCeiling())}"
                       data-import-coverage value="${cleanup.coverage_fraction}">
                ${coverageCeiling() < 0.895
                  ? `<small>${escapeHtml(t('A sheet this tall stops at {percent}%: any wider would reach the poles.', { percent: Math.round(coverageCeiling() * 100) }))}</small>`
                  : ''}
              </label>
              ${renderOceanMargin(data.placement)}
              <label class="composer-field"><span data-i18n="Outside your map">Outside your map</span>
                <select data-import-fill data-i18n-attrs="data-tip" data-tip="Choose what surrounds the imported coastline.">
                  <option value="generated" ${cleanup.completion_fill === 'generated' ? 'selected' : ''} title="Generate land and sea beyond the edges of your map." data-i18n-attrs="title" data-i18n="Generate more continents and oceans">Generate more continents and oceans</option>
                  <option value="ocean" ${cleanup.completion_fill === 'ocean' ? 'selected' : ''} title="Fill the area beyond your map with ocean." data-i18n-attrs="title" data-i18n="Ocean only">Ocean only</option>
                </select>
              </label>
              <label class="composer-field import-range-field">
                <span data-i18n="Centre latitude">Centre latitude <b data-import-latitude-label>${
                  formatLatitude(cleanup.centre_latitude)}</b></span>
                <input type="range" class="import-range" min="-60" max="60" step="1"
                       style="--range-fill:${rangeFill(cleanup.centre_latitude, -60, 60)}"
                       data-import-latitude value="${cleanup.centre_latitude}">
              </label>
              <small data-i18n="Very small islands can vanish when the map is shrunk.">Very small islands can vanish when the map is shrunk.</small>
            </div>
          </fieldset>
          </div>
          </div>
          </div>
          <small data-coast-reminder data-keep-note class="side-note" ${confirmed ? '' : 'hidden'} data-i18n="Changing the map or its coastline requires confirmation again.">Changing the map or its coastline requires confirmation again.</small>
          <!-- Page 3, guide layers: a card per kind, each saying how its
               file is read before it is chosen and what was read after. -->
          <div class="import-review-layout import-page" data-import-page="guides">
          <div class="import-visuals" role="region" aria-label="Guide layer files" tabindex="0" data-i18n-attrs="aria-label">${guidePage.main}</div>
          <div class="import-controls" role="region" aria-label="How guide layers fit" tabindex="0" data-i18n-attrs="aria-label">${guidePage.side}</div>
          </div>
          <!-- Page 4, the map's details: the questions the map leaves open in
               the main area, what the author wants from it and its names
               beside them. -->
          <div class="import-review-layout import-page" data-import-page="details">
          <div class="import-visuals import-details-main" role="region" aria-label="What your map doesn't say" tabindex="0" data-i18n-attrs="aria-label">
          ${interview || '<p class="side-note" data-keep-note data-i18n="This map leaves nothing open to ask about: everything it does not say is left to CartoVox.">This map leaves nothing open to ask about: everything it does not say is left to CartoVox.</p>'}
          </div>
          <div class="import-controls" role="region" aria-label="Map details" tabindex="0" data-i18n-attrs="aria-label">
          ${data.preserved_world ? `<fieldset class="import-world-extent" data-preserved-world-choice>
            <legend data-i18n="Recreate this saved world">Recreate this saved world</legend>
            <label class="import-extent-choice"><input type="checkbox" data-import-preserve-world ${cleanup.preserve_world ? 'checked' : ''}>
              <span class="import-extent-copy"><strong data-i18n="Keep rivers, settlements, names and lore">Keep rivers, settlements, names and lore</strong>
              <em data-control-help data-i18n="Uses the saved world’s settings and records to rebuild maps and books. Uncheck to simulate new features on the same terrain. To change simulation settings or Sculpt after recreating it, choose World overview → Rebuild settings → Keep terrain only.">Uses the saved world’s settings and records to rebuild maps and books. Uncheck to simulate new features on the same terrain. To change simulation settings or Sculpt after recreating it, choose World overview → Rebuild settings → Keep terrain only.</em></span></label>
          </fieldset>` : ''}
          ${renderOutcomes(data.outcomes)}
          ${renderMapNames(data.label_reading)}
          </div>
          </div>
          <!-- The step's action bar. On the coastline, confirming is the
               answer and opens the next page; once it is given, every page
               has the way on to Build beside its own Next. -->
          <div class="import-generation-actions" aria-label="Confirm this coastline" data-i18n-attrs="aria-label">
            <button type="button" class="text-btn create-stage-back" data-create-back data-i18n="← Import or draw">← Import or draw</button>
            ${readingHistory.length > 1 ? `<button type="button" class="btn btn-ghost btn-sm import-undo" data-import-undo data-import-page="review" title="${escapeHtml(t('Step back to the reading before your last change'))}" data-i18n="Undo">Undo</button>` : ''}
            <div class="import-generation-copy">
              <strong data-i18n="Your coastline → a simulated world">Your coastline → a simulated world</strong>
            </div>
            <span class="import-uncommitted" role="status">${escapeHtml(readinessText())}</span>
            <div class="import-generation-buttons">
              <button type="button" class="btn btn-ghost" data-tip="Accept this reading of the coastline as the foundation for the world." data-confirm-import data-import-page="review" ${
                confirmed || oneSided || Object.keys(data.guides?.errors || {}).length ? 'disabled' : ''}>${
                escapeHtml(confirmed ? (hasSource(upload?.guides?.tectonic) ? t('Coastline and plate map confirmed')
                  : upload.interpretation.reading?.readable ? t('Coastline and legend confirmed') : t('Coastline confirmed'))
                  : t('Use this coastline'))}</button>
              <button type="button" class="text-btn" data-tip="Skip candidate comparison and review the build settings for this map." data-import-continue ${confirmed ? '' : 'hidden disabled'} data-i18n="Continue to Build →">Continue to Build →</button>
              <button type="button" class="btn btn-primary" data-import-next data-create-go="placement" hidden data-i18n="Next: On the planet →">Next: On the planet →</button>
            </div>
          </div>`;
        showPreview(panel);
        const original = panel.querySelector('[data-import-original]');
        if (original && upload) {
          const source = state.terrainImportOriginal?.source_data_url
            || sourceImageUrl(state.terrainImportOriginal)
            || upload.source_data_url || sourceImageUrl(upload);
          original.src = (/^(data:image\/|\/api\/uploads\/)/i.test(source) ? source : (upload.preview_data_url || ''));
        }
        if (!guideKeys) loadGuideKeys();
      }

      /* Everything the import will do, in the four lists the server sorted
         it into. The same page downloads as Markdown to keep beside the
         source file. */
      function renderImportReport(report, source) {
        if (!report) return '';
        const sections = [
          ['preserved', 'Preserved'], ['transformed', 'Transformed'],
          ['uncertain', 'Uncertain: check these'], ['not_carried', 'Not carried'],
        ];
        const uncertain = (report.uncertain || []).length;
        const stem = String(source?.filename || 'import').replace(/\.[^.]+$/, '') || 'import';
        const href = `data:text/markdown;charset=utf-8,${encodeURIComponent(report.markdown || '')}`;
        return `<details class="import-report" data-import-report>
          <summary data-i18n="Import report">Import report <small>${escapeHtml(uncertain
            ? (uncertain === 1 ? t('1 thing to check') : t('{count} things to check', { count: uncertain })) : t('nothing uncertain'))}</small></summary>
          ${sections.map(([key, title]) => {
            const rows = report[key] || [];
            return `<h6>${escapeHtml(t(title))}</h6>${rows.length ? `<ul>${rows.map(row =>
              `<li><strong>${escapeHtml(row.what)}.</strong> ${escapeHtml(row.detail)}</li>`).join('')}</ul>`
              : '<p class="side-note" data-i18n="Nothing.">Nothing.</p>'}`;
          }).join('')}
          <a class="btn btn-ghost btn-sm" data-import-report-download
             download="${escapeHtml(stem)}-import-report.md" href="${href}" data-i18n="Download report">Download report</a>
        </details>`;
      }

      const CLASS_LABELS = {
        water: 'Water', ice: 'Ice and snow', mountains: 'Mountains', forest: 'Forest',
        grassland: 'Grassland and farmland', desert: 'Desert and steppe',
        wetland: 'Wetland: bog, marsh or swamp', tundra: 'Tundra and cold steppe',
        unknown: 'Plain land (no class)',
      };

      /* Colour picking. Each reading figure on screen keeps the colours it
         can name (pickSets, indexed by its data-import-pick-figure); a click
         samples the picture under the pointer and offers the nearest of
         them a class, which is the same answer as its legend menu. Every
         legend change can be undone, one at a time. */
      function setLegendClass(cluster, klass, hex, sea) {
        const row = legendRow(cluster, klass, hex, sea);
        cleanup.legend = { ...(cleanup.legend || {}), [legendKey(row)]: row };
        if (state.terrainImportUpload?.interpretation) {
          state.terrainImportUpload.interpretation.legend = importLegend();
        }
      }

      /* The choices a coastline is read from. Each finished reading
         records them; Undo steps back to the reading before, whatever
         changed it -- the reading, the water line, the clean-up, the
         rivers or a colour's meaning. */
      const UNDO_FIELDS = Object.freeze(['kind', 'style', 'crop_frame', 'invert', 'white_sea', 'remove_ink',
        'despeckle', 'speck_cells', 'sea_level', 'ocean_sensitivity', 'import_rivers',
        'rivers_chosen', 'legend']);

      function readingSnapshot() {
        return JSON.stringify(Object.fromEntries(UNDO_FIELDS.map(field => [field, cleanup[field] ?? null])));
      }

      function recordReading() {
        const snapshot = readingSnapshot();
        if (readingHistory.at(-1) === snapshot) return;
        readingHistory.push(snapshot);
        if (readingHistory.length > 40) readingHistory.shift();
      }

      function undoReading() {
        if (readingHistory.length < 2) return false;
        readingHistory.pop();
        const previous = JSON.parse(readingHistory.at(-1));
        UNDO_FIELDS.forEach(field => {
          cleanup[field] = field === 'legend' ? { ...(previous.legend || {}) } : previous[field];
        });
        if (state.terrainImportUpload?.interpretation) {
          state.terrainImportUpload.interpretation.legend = importLegend();
        }
        return true;
      }

      function sampleColour(image, fx, fy) {
        let canvas = pickCanvases.get(image);
        if (!canvas || canvas.dataset.src !== image.src) {
          canvas = doc.createElement('canvas');
          const scale = Math.min(1, 1024 / Math.max(image.naturalWidth || 1, image.naturalHeight || 1));
          canvas.width = Math.max(1, Math.round((image.naturalWidth || 1) * scale));
          canvas.height = Math.max(1, Math.round((image.naturalHeight || 1) * scale));
          canvas.dataset.src = image.src;
          canvas.getContext('2d', { willReadFrequently: true })
            .drawImage(image, 0, 0, canvas.width, canvas.height);
          pickCanvases.set(image, canvas);
        }
        const x = Math.min(canvas.width - 1, Math.max(0, Math.floor(fx * canvas.width)));
        const y = Math.min(canvas.height - 1, Math.max(0, Math.floor(fy * canvas.height)));
        // A 3 x 3 average, so one speck of paper grain does not decide.
        const data = canvas.getContext('2d', { willReadFrequently: true })
          .getImageData(Math.max(0, x - 1), Math.max(0, y - 1), 3, 3).data;
        const sum = [0, 0, 0];
        let count = 0;
        for (let i = 0; i < data.length; i += 4) {
          if (data[i + 3] < 8) continue;
          sum[0] += data[i];
          sum[1] += data[i + 1];
          sum[2] += data[i + 2];
          count += 1;
        }
        return count ? sum.map(value => value / count) : null;
      }

      function nearestColour(rows, rgb) {
        let best = null;
        rows.forEach(row => {
          const hex = row.hex.slice(1);
          const colour = [0, 2, 4].map(i => parseInt(hex.slice(i, i + 2), 16));
          const distance = colour.reduce((total, value, i) => total + (value - rgb[i]) ** 2, 0);
          if (!best || distance < best.distance) best = { ...row, distance };
        });
        return best;
      }

      function openColourPick(figure, event) {
        const rows = pickSets[Number(figure.dataset.importPickFigure)] || [];
        const base = figure.querySelector('[data-import-pick-base]');
        const popover = figure.parentElement?.querySelector('[data-import-colour-pick]');
        if (!rows.length || !base || !popover) return false;
        const box = figure.getBoundingClientRect();
        const fx = (event.clientX - box.left) / Math.max(box.width, 1);
        const fy = (event.clientY - box.top) / Math.max(box.height, 1);
        let rgb = null;
        try {
          rgb = sampleColour(base, fx, fy);
        } catch (error) {
          rgb = null;
        }
        const row = rgb && nearestColour(rows, rgb);
        if (!row) return false;
        const choices = Object.entries(CLASS_LABELS).map(([id, label]) =>
          `<button type="button" class="import-colour-pick-choice ${id === row.class ? 'is-current' : ''}"
            data-import-pick-class="${id}" data-import-pick-cluster="${row.cluster}"
            data-import-pick-hex="${escapeHtml(row.hex || '')}"${row.sea ? ' data-import-pick-sea="true"' : ''}
            aria-pressed="${id === row.class ? 'true' : 'false'}">${escapeHtml(t(label))}</button>`).join('');
        popover.innerHTML = `<div class="import-colour-pick-head">${swatch(row.hex)}
            <strong>${escapeHtml(t('This colour means'))}</strong>
            <button type="button" class="text-btn" data-import-pick-close aria-label="${escapeHtml(t('Close colour picker'))}">×</button></div>
          <div class="import-colour-pick-choices">${choices}</div>`;
        // Under the picture, where it is never cut off by the column.
        popover.hidden = false;
        popover.scrollIntoView?.({ block: 'nearest' });
        const block = figure.closest('.import-reading-block');
        block?.querySelectorAll('.import-legend-row.is-picked')
          .forEach(other => other.classList.remove('is-picked'));
        block?.querySelector(`[data-import-legend-row="${row.cluster}"]`)?.classList.add('is-picked');
        popover.querySelector('.import-colour-pick-choice.is-current')?.focus?.();
        return true;
      }

      /* What the colours mean, one row per palette cluster, each with the
         class CartoVox guessed and a select to correct it. For a Köppen map
         a row is a zone, read exactly, and the select gives it another
         cover. ``options.base`` is the picture the reading lies over: the
         main map, or the guide the reading came from. */
      function renderReading(reading, options = {}) {
        if (!reading) return '';
        const title = options.title || t('What the colours mean');
        if (!reading.readable && !(reading.clusters || []).length) {
          return `<div class="import-reading-block"><h5>${escapeHtml(title)}</h5>
            <p class="side-note">${escapeHtml(reading.reason || reading.summary || '')}</p></div>`;
        }
        const upload = state.terrainImportUpload;
        const koppen = reading.guide === 'koppen';
        const overlayOn = cleanup.show_reading !== false;
        const rows = (reading.clusters || []).filter(row =>
          (koppen ? row.share_of_land : row.share) >= 0.002).slice(0, koppen ? 32 : 18);
        // What a click on the picture can name: the colours with a menu.
        const pickable = rows.filter(row => !row.locked && /^#[0-9a-f]{6}$/i.test(row.hex || ''))
          .map(row => ({ cluster: row.cluster, hex: row.hex, class: row.class, sea: row.sea === true }));
        const options_ = klass => Object.entries(CLASS_LABELS).map(([id, label]) =>
          `<option value="${id}" ${id === klass ? 'selected' : ''}>${escapeHtml(t(label))}</option>`).join('');
        const legendRows = rows.map(row => `
          <div class="import-legend-row ${row.from_legend ? 'is-set' : ''}" data-import-legend-row="${row.cluster}">
            <span class="import-legend-swatch" style="background:${escapeHtml(row.hex)}"></span>
            <span class="import-legend-share">${decimalText(((koppen ? row.share_of_land : row.share) * 100).toFixed(1))}%</span>
            ${row.locked
              ? `<span class="import-legend-fixed">${escapeHtml(row.name || t(CLASS_LABELS[row.class] || ''))}</span>`
              : `<select data-tip="Choose how the world builder interprets this map colour." data-import-class="${row.cluster}" data-import-hex="${escapeHtml(row.hex || '')}"${row.sea ? ' data-import-sea="true"' : ''} aria-label="${escapeHtml(koppen
                ? t('Cover for Köppen zone {code}', { code: row.code }) : t('Class for colour {hex}', { hex: row.hex }))}">${options_(row.class)}</select>`}
            <span class="import-legend-why" title="${escapeHtml(row.reason)}">${
              row.from_legend ? escapeHtml(t('you')) : koppen ? escapeHtml(row.code || '—') : `${Math.round(row.confidence * 100)}%`}</span>
          </div>`).join('');
        const classChips = koppen
          ? (reading.codes || []).slice(0, 12).map(row => `<span class="import-class-chip import-zone-chip" data-zone="${escapeHtml(row.code)}">${
            swatch(row.hex)}${escapeHtml(row.code)} · ${percent(row.share_of_land)}</span>`).join('')
          : Object.entries(reading.classes || {})
            .filter(([id, share]) => id !== 'water' && id !== 'unknown' && share >= 0.005)
            .sort((a, b) => b[1] - a[1])
            .map(([id, share]) => `<span class="import-class-chip" data-class="${id}">${
              escapeHtml(CLASS_LABELS[id] ? t(CLASS_LABELS[id]) : id)} · ${(share * 100).toFixed(0)}%</span>`).join('');
        return `
          <div class="import-reading-block">
            <div class="import-reading-head">
              <h5>${escapeHtml(title)}</h5>
              <label class="switch import-reading-toggle"><input type="checkbox" data-tip="Overlay the detected classes on your original map for comparison." data-import-show-reading ${overlayOn ? 'checked' : ''}>
                <span class="switch-track"><span class="switch-thumb"></span></span>
                <span class="switch-text"><strong data-i18n="Show on the map">Show on the map</strong></span></label>
            </div>
            <div class="import-reading-figure" data-import-pick-figure="${pickSets.push(pickable) - 1}">
              <img src="${escapeHtml(options.base || sourceImageUrl(upload))}" alt="" data-import-pick-base>
              <img class="import-reading-overlay ${overlayOn ? '' : 'hidden'}" data-import-reading-overlay
                   src="${reading.overlay_data_url || ''}" alt="Classes CartoVox read from the colours" data-i18n-attrs="alt">
            </div>
            <div class="import-colour-pick" data-import-colour-pick role="group" aria-label="${escapeHtml(t('What this colour means'))}" hidden></div>
            ${pickable.length ? `<p class="side-note import-pick-hint" data-keep-note data-i18n="Click a colour on the picture to say what it means.">Click a colour on the picture to say what it means.</p>` : ''}
            ${classChips && !koppen && reading.steers !== false ? '' : `<p class="import-reading-summary">${escapeHtml(reading.summary || '')}</p>`}
            ${reading.readable || reading.steers === false ? '' : '<p class="import-reading-summary"><em data-i18n="Fewer than two land classes read.">Fewer than two land classes read.</em></p>'}
            <div class="import-class-chips">${reading.steers === false ? '' : classChips}</div>
            <details class="import-legend" data-import-legend ${cleanup.legend_open || rows.some(row => row.from_legend) ? 'open' : ''}>
              <summary><strong data-i18n="Legend">Legend</strong><span class="side-note" data-keep-note>${escapeHtml(koppen
                ? t('{count} zones · give any zone another cover', { count: rows.length })
                : t('{count} colours · correct any guess', { count: rows.length }))}</span></summary>
              <div class="import-legend-rows">${legendRows}</div>
              <button type="button" class="text-btn" data-tip="Restore the original land cover for every colour in the legend." data-import-legend-reset>${escapeHtml(koppen
                ? t('Reset to CartoVox\'s covers') : t('Reset to CartoVox\'s guesses'))}</button>
            </details>
          </div>`;
      }

      /* Said beside the previews when the trace window was closed with
         outlines or corrections it never handed over: Save now keeps them as
         a draft, it does not read them, so the preview here is unchanged. */
      function pendingWork() {
        return pendingTrace?.upload === state.terrainImportUpload ? pendingTrace.work : null;
      }

      // The one way back into the trace window, named for what it does now.
      function traceActionLabel() {
        return pendingWork() ? t('Continue tracing')
          : state.terrainImportTrace ? t('Edit the trace') : t('Trace the coastline yourself');
      }

      function pendingTraceNote() {
        const work = pendingWork();
        if (!work) return '<p class="import-trace-note" data-import-trace-pending hidden></p>';
        const outlines = work.land + work.water;
        const counts = { land: work.land, water: work.water };
        const what = outlines
          ? (outlines === 1
            ? (work.open ? t('{land} land and {water} water outline and an unfinished one', counts)
              : t('{land} land and {water} water outline', counts))
            : (work.open ? t('{land} land and {water} water outlines and an unfinished one', counts)
              : t('{land} land and {water} water outlines', counts)))
          : work.open ? t('An unfinished outline') : t('Your painted corrections');
        const single = outlines ? outlines === 1 && !work.open : work.open;
        const next = outlines ? (single ? t('press Use traced coastline to use it') : t('press Use traced coastline to use them'))
          : work.open ? t('close it, then press Use traced coastline')
            : t('press Use corrected coastline to use them');
        return `<p class="import-trace-note" data-import-trace-pending role="status">
          <strong data-i18n="Trace not used yet">Trace not used yet</strong>
          <span>${escapeHtml(single
            ? t('{what} is kept as a draft; this preview still shows the coastline CartoVox read. Continue tracing, then {next}.', { what, next })
            : t('{what} are kept as a draft; this preview still shows the coastline CartoVox read. Continue tracing, then {next}.', { what, next }))}</span></p>`;
      }

      function notePendingTrace(work) {
        pendingTrace = work ? { upload: state.terrainImportUpload, work } : null;
        const panel = node('import-workshop');
        const slot = panel?.querySelector?.('[data-import-trace-pending]');
        if (slot) slot.outerHTML = pendingTraceNote();
        const action = panel?.querySelector?.('.import-preview-actions [data-import-trace]');
        if (action) action.textContent = traceActionLabel();
      }

      function traceBaseName(name) {
        return String(name || 'source-map').replace(/\.[^.]+$/, '');
      }

      function openViewer(mode, emphasis = 'source') {
        const upload = state.terrainImportUpload;
        if (!viewer || !upload) return false;
        const original = state.terrainImportOriginal || upload;
        // A picture whose frame was applied is traced over the crop the
        // review showed (source_data_url), as before 956c1dcf5: the whole
        // upload and its tiles reach past that frame.
        const cropped = String(original.source_data_url || '');
        return viewer.open({
          mode,
          name: original.name || upload.name,
          // Only a picture has tiles to ask for: a GeoJSON or grid upload's
          // describe answered 400 (956c1dcf5).
          sourceUploadId: !cropped && /(\.png|\.jpe?g|\.webp|\.gif|\.bmp|\.tiff?)$/i.test(original.name || '')
            ? (original.upload_id || '') : '',
          sourceDataUrl: cropped
            || ((original.upload_id && /(\.png|\.jpe?g|\.webp|\.gif|\.bmp)$/i.test(original.name || ''))
              ? sourceImageUrl(original)
              : (/^data:image\//i.test(original.data_url || '') ? original.data_url
                : (original.preview_data_url || upload.preview_data_url || ''))),
          previewDataUrl: mode === 'trace' ? '' : (upload.preview_data_url || ''),
          // The coastline CartoVox read from the original upload, for Auto trace.
          landMaskDataUrl: original.land_mask_data_url || upload.land_mask_data_url || '',
          polygons: state.terrainImportTrace?.polygons || [],
          // The current reading, region by region, so a wrongly read region
          // can be swapped between land and sea with a click.
          regionsDataUrl: mode === 'inspect' ? (upload.regions_data_url || '') : '',
          readingMaskDataUrl: upload.land_mask_data_url || '',
          readingLabel: upload.reading_label || '',
          startSwapping: upload.reading_method === 'drawn-outline',
          // Combined from several files: its transparency is where no file
          // reached, so the trace window's coastline panel reads each sheet.
          gaps: Boolean(upload.mosaic),
          // Which layer the author clicked, so the window opens on it.
          emphasis,
          onTrace: applyTrace,
          onClose: mode === 'trace' ? notePendingTrace : null,
        });
      }

      async function applyTrace(result, lifecycle = {}) {
        const upload = state.terrainImportUpload;
        if (!upload || !result?.data_url || !result.counts?.land) return false;
        const sequence = ++traceApplySequence;
        const sourceId = upload.upload_id || upload.data_url;
        const current = () => sequence === traceApplySequence
          && state.terrainImportUpload === upload && (upload.upload_id || upload.data_url) === sourceId
          && (typeof lifecycle.isCurrent !== 'function' || lifecycle.isCurrent());
        if (upload.mosaic) {
          const original = state.terrainImportOriginal || upload;
          const response = await fetch('/api/import-workshop/mosaic', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ step: 'trace', sections: [
              { name: original.name, ...sourceRef(original) },
              { name: 'traced.png', data_url: result.data_url },
            ] }),
          });
          const preserved = await response.json();
          if (!current()) return false;
          if (!response.ok) throw new Error(preserved.error || t('Could not preserve the combined map gaps'));
          result = { ...result,
            ...(preserved.upload_id ? { upload_id: preserved.upload_id, url: preserved.url } : {}),
            ...(preserved.data_url ? { data_url: preserved.data_url } : {}) };
        }
        if (!current()) return false;
        if (!state.terrainImportOriginal) {
          state.terrainImportOriginal = {
            name: upload.name, size: upload.size,
            ...(upload.upload_id ? { upload_id: upload.upload_id, url: sourceImageUrl(upload) } : {}),
            ...(upload.data_url ? { data_url: upload.data_url } : {}),
            source_data_url: upload.source_data_url || '',
            land_mask_data_url: upload.land_mask_data_url || '',
          };
        }
        state.terrainImportTrace = {
          polygons: result.polygons, width: result.width, height: result.height,
          counts: result.counts, land_share: result.land_share,
          swapped: Number(result.swapped) || 0,
        };
        upload.name = `${traceBaseName(state.terrainImportOriginal.name)}-traced.png`;
        if (result.upload_id) {
          upload.upload_id = result.upload_id;
          upload.url = result.url || `/api/uploads/${encodeURIComponent(result.upload_id)}/file`;
          upload.size = Number(result.size) || (result.data_url || '').length;
          delete upload.data_url;
        } else {
          delete upload.upload_id;
          delete upload.url;
          upload.size = result.data_url.length;
          upload.data_url = result.data_url;
        }
        upload.traced = {
          land_outlines: result.counts.land, water_outlines: result.counts.water,
          width: result.width, height: result.height,
          source: state.terrainImportOriginal.name,
        };
        upload.interpretation = null;
        // Names were placed on the picture before it became a traced mask.
        upload.map_text = null;
        cleanup.kind = 'land-water';
        // A trace is now white land / black water, independent of the
        // source's elevations. Read its resized edges at the midpoint.
        cleanup.sea_level = 0.5;
        cleanup.invert = false;
        cleanup.white_sea = false;
        cleanup.despeckle = false;
        // The accepted mask is coastline truth; narrow water is not a new
        // raster river guess -- unless the author chose what happens to the
        // map's rivers, here or in the recipe they restored, which stands.
        // Carried river geometry stays intact.
        if (!cleanup.rivers_chosen && requestedRivers() === 'auto') {
          cleanup.import_rivers = 'water';
        }
        cleanup.request_id += 1;
        const status = node('terrain-heightfield-status');
        if (status) status.textContent = t('{name} · reading your traced coastline…', { name: upload.name });
        updateOverrideCount();
        inspectImportSource();
        return true;
      }

      async function resumeTraceDraft(draft) {
        const sourceSrc = draft.source_upload_id
          ? (draft.source_url || `/api/uploads/${encodeURIComponent(draft.source_upload_id)}/file`)
          : draft.source_data_url;
        const opened = await viewer.open({ mode: 'trace', name: draft.name,
          sourceUploadId: draft.source_upload_id || '',
          sourceDataUrl: sourceSrc, landMaskDataUrl: draft.land_mask_data_url,
          draft, onTrace: applyTrace, onClose: notePendingTrace });
        if (!opened) return false;
        resetImportCleanup();
        state.terrainImportOriginal = null;
        state.terrainImportTrace = null;
        state.terrainImportUpload = {
          name: draft.name,
          size: draft.source_data_url ? draft.source_data_url.length : 0,
          ...(draft.source_upload_id
            ? { upload_id: draft.source_upload_id, url: sourceSrc }
            : { data_url: draft.source_data_url }),
          land_mask_data_url: draft.land_mask_data_url,
          interpretation: null,
        };
        context.openAdvanced?.();
        return true;
      }

      /* A drawing from the blank canvas arrives as a grayscale heightfield
         with its sea level at exactly 0.5, so the workshop is told both
         rather than left to detect them. */
      function applyDrawing(result) {
        if (!result?.data_url || !(Number(result.land_share) > 0)) return false;
        resetImportCleanup();
        // The canvas is an equirectangular sheet that wraps east to west: a
        // drawing is the whole planet by construction. The decision is made
        // here, so the reader's later guess from its pixels cannot overturn it.
        cleanup.complete_world = false;
        cleanup.extent_chosen = true;
        state.terrainImportOriginal = null;
        state.terrainImportTrace = null;
        state.terrainImportUpload = {
          name: String(result.name || 'drawn-world.png'),
          size: result.data_url.length,
          data_url: result.data_url,
          interpretation: null,
          drawn: {
            width: Number(result.width) || 0,
            height: Number(result.height) || 0,
            strokes: Number(result.strokes) || 0,
            tools: Array.isArray(result.tools) ? result.tools.slice(0, 12) : [],
            starter_seed: Number.isInteger(result.starter_seed)
              ? result.starter_seed : null,
            land_share: Number(result.land_share) || 0,
            // Rivers travel as longitude/latitude polylines and labels as
            // named points, so the server can keep them beside the world
            // without knowing the canvas size. How many there may be is the
            // canvas's business (world-canvas-settings.js) and the server's
            // (world/drawn_rivers.py): a third count here only cut rivers and
            // towns off a drawing that both of them take.
            rivers: (Array.isArray(result.rivers) ? result.rivers : [])
              .map(river => ({
                points: (river.geo || river.points || [])
                  .map(point => [Number(point[0]), Number(point[1])])
                  .filter(point => Number.isFinite(point[0]) && Number.isFinite(point[1])),
              }))
              .filter(river => river.points.length >= 2),
            // Whose rivers the world gets, and the springs and inflows placed.
            rivers_mode: result.rivers_mode === 'generated' ? 'generated' : 'author',
            ...(Array.isArray(result.river_sources) && result.river_sources.length
              ? { river_sources: result.river_sources } : {}),
            labels: (Array.isArray(result.labels) ? result.labels : [])
              .map(label => ({
                text: String(label.text || '').trim().slice(0, 80),
                kind: String(label.kind || 'place'),
                lat: Number(label.lat), lon: Number(label.lon),
              }))
              .filter(label => label.text && Number.isFinite(label.lat)
                && Number.isFinite(label.lon)),
            // Borders, cities and roads travel the same way; the painted
            // cover travels as a small class raster beside the heightfield.
            realms: (Array.isArray(result.realms) ? result.realms : [])
              .map(realm => ({
                name: String(realm.name || '').trim().slice(0, 80),
                colour: String(realm.colour || ''),
                points: (realm.geo || [])
                  .map(point => [Number(point[0]), Number(point[1])])
                  .filter(point => Number.isFinite(point[0]) && Number.isFinite(point[1])),
              }))
              .filter(realm => realm.name && realm.points.length >= 3),
            cities: (Array.isArray(result.cities) ? result.cities : [])
              .map(city => ({
                name: String(city.name || '').trim().slice(0, 80),
                kind: String(city.kind || 'town'),
                realm: String(city.realm || '').trim().slice(0, 80),
                lat: Number(city.lat), lon: Number(city.lon),
              }))
              .filter(city => city.name && Number.isFinite(city.lat) && Number.isFinite(city.lon)),
            // Roads and sea lanes keep the name and rank the author gave
            // them; the first build makes them the world's own
            // (world/recipe_roads.py).
            ...Object.fromEntries(['roads', 'sea_lanes'].map(key => [key,
              (Array.isArray(result[key]) ? result[key] : [])
                .map(road => ({
                  points: (road.geo || [])
                    .map(point => [Number(point[0]), Number(point[1])])
                    .filter(point => Number.isFinite(point[0]) && Number.isFinite(point[1])),
                  ...(String(road.name || '').trim() ? { name: String(road.name).trim().slice(0, 120) } : {}),
                  // Any road or railway kind; the server knows which there are.
                  ...(key === 'roads' && road.road_class ? { road_class: String(road.road_class) } : {}),
                }))
                .filter(road => road.points.length >= 2)])),
            cover: result.cover && typeof result.cover.data_url === 'string'
              ? { data_url: result.cover.data_url, classes: result.cover.classes || [] } : null,
            // The biomes painted on the canvas, as their own raster.
            ...(typeof result.biome_paint?.data_url === 'string'
              ? { biome_paint: { data_url: result.biome_paint.data_url } } : {}),
            // Keep the traced coasts and their fill directions with the drawing.
            exact_coasts: (Array.isArray(result.exact_coasts) ? result.exact_coasts : []).slice(0, 64)
              .map(coast => ({
                points: (coast.points || []).slice(0, 600)
                  .map(point => [Number(point[0]), Number(point[1])])
                  .filter(point => Number.isFinite(point[0]) && Number.isFinite(point[1])),
                overwrite: coast.overwrite === true,
                ...(Number.isSafeInteger(coast.coast_id) ? { coast_id: coast.coast_id } : {}),
                ...(coast.water === true ? { water: true,
                  ...(coast.surrounding_land === true ? { surrounding_land: true } : {}) }
                  : coast.open_sea === true ? { open_sea: true } : {}),
              }))
              .filter(coast => coast.points.length >= 3),
          },
        };
        const coastOnly = result.tools?.includes('detect-coast') === true
          && Number(result.highest || 0) <= 0.581
          && !result.tools.some(tool => ['raise', 'lower', 'smooth', 'flatten', 'range', 'river'].includes(tool));
        cleanup.kind = coastOnly ? 'land-water' : 'heightfield';
        cleanup.complete_world = coastOnly;
        cleanup.sea_level = 0.5;
        cleanup.despeckle = false;
        cleanup.invert = false;
        cleanup.white_sea = false;
        freshReading = true;
        const status = node('terrain-heightfield-status');
        if (status) status.textContent = t('Your drawing · reading the coastline…');
        node('btn-clear-heightfield')?.classList.remove('hidden');
        const input = node('terrain-heightfield-file');
        if (input) input.value = '';
        updateOverrideCount();
        inspectImportSource();
        return true;
      }

      /* A foundation map carried by a world recipe. It returns exactly as it
         was confirmed elsewhere, minus the confirmation: the coastline check
         runs again here, on the machine that will simulate it. */
      function restoreUpload(upload, options = {}) {
        // A recreated world is named, not carried: the studio reads its
        // ground for the coastline check and the build.
        const sourceWorld = !hasSource(upload) && typeof upload?.source_world === 'string'
          ? upload.source_world : '';
        if (!hasSource(upload) && !sourceWorld) return false;
        exampleVersion += 1;
        const interpretation = upload.interpretation || {};
        resetImportCleanup();
        state.terrainImportOriginal = null;
        state.terrainImportTrace = null;
        state.terrainImportUpload = {
          name: String(upload.name || 'recipe-foundation.png'),
          size: Number(upload.size) || String(upload.data_url || '').length,
          ...(upload.upload_id ? { upload_id: upload.upload_id, url: sourceImageUrl(upload) } : {}),
          data_url: (sourceWorld || upload.upload_id) ? '' : upload.data_url,
          ...(sourceWorld ? { source_world: sourceWorld } : {}),
          interpretation: null,
          ...(options.reference === 'earth-etopo2022-1deg'
            ? {bundled_reference: options.reference} : {}),
          // Only the accepted names travel in a recipe; every reading keeps
          // them until the picture's names are read again.
          ...(Array.isArray(interpretation.map_labels) && interpretation.map_labels.length
            ? { restored_names: interpretation.map_labels } : {}),
        };
        if (upload.drawn && typeof upload.drawn === 'object') {
          state.terrainImportUpload.drawn = { ...upload.drawn, restored: true };
        }
        if (upload.traced && typeof upload.traced === 'object') {
          state.terrainImportUpload.traced = { ...upload.traced };
        }
        // Several map files combined: the arrangement returns with them.
        if (upload.mosaic && typeof upload.mosaic === 'object') {
          state.terrainImportUpload.mosaic = { ...upload.mosaic };
        }
        const guides = upload.guides && typeof upload.guides === 'object' ? upload.guides : null;
        if (guides) {
          const kept = { follow_biomes: guides.follow_biomes !== false };
          GUIDE_KINDS.forEach(kind => {
            const entry = guides[kind];
            if (hasSource(entry)) {
              kept[kind] = { name: String(entry.name || `${kind}-guide.png`),
                size: Number(entry.size) || (entry.data_url || '').length,
                ...(entry.upload_id ? { upload_id: entry.upload_id, url: sourceImageUrl(entry) } : { data_url: entry.data_url }),
                // A plate map is read in the format it was confirmed in.
                ...guideSettings(kind, entry) };
            }
          });
          if (GUIDE_KINDS.some(kind => kept[kind])) state.terrainImportUpload.guides = kept;
        }
        cleanup.kind = interpretation.requested_kind || interpretation.kind || 'auto';
        cleanup.crop_frame = interpretation.crop_frame !== false;
        // None recorded is none, not a water line at zero.
        cleanup.sea_level = interpretation.sea_level != null && Number.isFinite(Number(interpretation.sea_level))
          ? Number(interpretation.sea_level) : null;
        cleanup.ocean_sensitivity = Number.isFinite(Number(interpretation.ocean_sensitivity))
          ? Number(interpretation.ocean_sensitivity) : 0.22;
        cleanup.complete_world = Boolean(interpretation.complete_world);
        cleanup.completion_fill = interpretation.completion_fill === 'ocean' ? 'ocean' : 'generated';
        cleanup.coverage_fraction = Number.isFinite(Number(interpretation.coverage_fraction))
          ? Number(interpretation.coverage_fraction) : 0.68;
        cleanup.centre_latitude = Number.isFinite(Number(interpretation.centre_latitude))
          ? Number(interpretation.centre_latitude) : 0;
        cleanup.ocean_margin = Number.isFinite(Number(interpretation.ocean_margin))
          ? Math.min(1, Math.max(0, Number(interpretation.ocean_margin))) : 1;
        cleanup.import_rivers = interpretation.import_rivers ?? 'auto';
        cleanup.preserve_world = interpretation.preserve_world === true;
        cleanup.outcome = OUTCOME_IDS.includes(interpretation.outcome)
          ? interpretation.outcome : 'reconstruct';
        cleanup.shape = Object.hasOwn(importShapes, interpretation.shape) ? interpretation.shape : null;
        cleanup.extent_chosen = true;
        // A map of a region at its true size comes back as that region.
        const region = interpretation.region_world;
        if (Number(region?.width) > 0 && Number(region?.height) > 0) {
          cleanup.region_world = { size: String(region.size || 'custom'),
            width: Number(region.width), height: Number(region.height),
            unit: region.unit === 'km' ? 'km' : 'mi',
            latitude_band: String(region.latitude_band || 'auto') };
          cleanup.complete_world = false;
        }
        const operations = new Set((interpretation.operations || [])
          .map(step => String(step?.op || '')));
        cleanup.invert = operations.has('invert');
        cleanup.white_sea = operations.has('white_sea');
        cleanup.remove_ink = operations.has('remove_ink');
        cleanup.despeckle = operations.has('despeckle');
        const speck = (interpretation.operations || []).find(step => step?.op === 'despeckle');
        cleanup.speck_cells = SPECK_SIZES.some(row => row.cells === Number(speck?.min_cells))
          ? Number(speck.min_cells) : 8;
        cleanup.legend = {};
        (Array.isArray(interpretation.legend) ? interpretation.legend : []).forEach(row => {
          if (Number.isInteger(Number(row?.cluster)) && row?.class) {
            const entry = legendRow(row.cluster, row.class, row.hex, row.sea);
            cleanup.legend[legendKey(entry)] = entry;
          }
        });
        // The interview answers the recipe recorded; their settings arrive
        // as the recipe's overrides, so here only the pressed buttons return.
        cleanup.answers = {};
        Object.entries(interpretation.answers && typeof interpretation.answers === 'object'
          ? interpretation.answers : {}).forEach(([question, option]) => {
          if (typeof question === 'string' && typeof option === 'string') {
            cleanup.answers[question] = option;
          }
        });
        cleanup.measurements = {};
        Object.entries(interpretation.measurements && typeof interpretation.measurements === 'object'
          ? interpretation.measurements : {}).forEach(([id, entry]) => {
          if (typeof id !== 'string' || !entry || typeof entry !== 'object') return;
          cleanup.measurements[id] = {
            value: entry.value, unit: typeof entry.unit === 'string' ? entry.unit : null,
          };
        });
        freshReading = true;
        const status = node('terrain-heightfield-status');
        if (status) {
          status.textContent = t('{name} · from {origin} · reading the coastline…', {
            name: state.terrainImportUpload.name, origin: t(options.origin || 'a world recipe') });
        }
        node('btn-clear-heightfield')?.classList.remove('hidden');
        const input = node('terrain-heightfield-file');
        if (input) input.value = '';
        updateOverrideCount();
        inspectImportSource();
        return true;
      }

      function discardTrace() {
        const upload = state.terrainImportUpload;
        const original = state.terrainImportOriginal;
        if (!upload || !original) return false;
        upload.name = original.name;
        upload.size = original.size;
        if (original.upload_id) {
          upload.upload_id = original.upload_id;
          upload.url = sourceImageUrl(original);
          delete upload.data_url;
        } else {
          delete upload.upload_id;
          delete upload.url;
          upload.data_url = original.data_url;
        }
        delete upload.traced;
        upload.interpretation = null;
        state.terrainImportOriginal = null;
        state.terrainImportTrace = null;
        cleanup.kind = 'auto';
        cleanup.despeckle = true;
        cleanup.request_id += 1;
        freshReading = true;
        updateOverrideCount();
        inspectImportSource();
        return true;
      }

      /* One setting written by an interview answer, mirrored onto the
         Advanced settings control when that control is on the page, so the
         sheet, its dirty marks and the override count agree. */
      function syncSettingControl(field, value) {
        const escaped = typeof CSS !== 'undefined' && CSS.escape
          ? CSS.escape(field) : String(field).replace(/"/g, '\\"');
        const control = doc.querySelector?.(`[data-setting="${escaped}"]`);
        if (!control) return false;
        if (control.dataset?.type === 'bool') control.checked = Boolean(value);
        else control.value = String(value);
        const row = control.closest?.('.setting-row');
        if (row?.classList) {
          row.classList.toggle('dirty',
            String(value) !== String(state.settingsBaseline?.[field]));
        }
        return true;
      }

      function answerQuestion(questionId, optionId, panel = node('import-workshop')) {
        const upload = state.terrainImportUpload;
        if (!interviewApi || !upload?.interview) return false;
        const question = interviewApi.question(upload.interview, questionId);
        const option = interviewApi.option(upload.interview, questionId, optionId);
        if (!question || !option) return false;
        if (!state.settingsValues) state.settingsValues = {};
        const written = interviewApi.apply(upload.interview, questionId, optionId, {
          settingsValues: state.settingsValues,
          settingsBaseline: state.settingsBaseline || {},
        });
        written.forEach(([field, value]) => syncSettingControl(field, value));
        if (optionId === (question.default || 'keep')) delete cleanup.answers[questionId];
        else cleanup.answers[questionId] = optionId;
        if (upload.interpretation) upload.interpretation.answers = { ...cleanup.answers };
        const block = panel?.querySelector?.(`[data-import-question="${questionId}"]`);
        block?.querySelectorAll?.('[data-import-answer]')?.forEach?.(button => {
          const pressed = button.dataset.option === optionId;
          button.classList.toggle('is-selected', pressed);
          button.setAttribute?.('aria-pressed', pressed ? 'true' : 'false');
        });
        const summary = panel?.querySelector?.('[data-import-interview-summary]');
        if (summary) {
          summary.textContent = interviewApi.summary(
            upload.interview, cleanup.answers, cleanup.measurements);
        }
        if (questionId === 'land_heights') {
          // A drawing's terrain choice says the same thing; keep the two in step.
          const relief = panel?.querySelector?.('[data-import-relief]');
          if (relief) relief.value = reliefChoice();
          panel?.querySelector?.('[data-import-guide-field]')?.classList
            ?.toggle('hidden', reliefChoice() !== 'guide');
        }
        updateOverrideCount();
        return written;
      }

      /* One typed measurement. Same path as an answered question: write the
         field on the Create sheet, remember it on the interpretation so a
         recipe carries it, and refresh the one summary line. An empty box
         restores the baseline, so clearing it undoes the number. */
      function recordMeasurement(measureId, raw, unitId, panel = node('import-workshop')) {
        const upload = state.terrainImportUpload;
        if (!interviewApi || !upload?.interview) return false;
        const row = interviewApi.measurement(upload.interview, measureId);
        if (!row) return false;
        if (!state.settingsValues) state.settingsValues = {};
        const unit = unitId || interviewApi.unitFor(row, null)?.id || null;
        const value = interviewApi.measuredValue(upload.interview, measureId, raw, unit);
        const written = interviewApi.applyMeasurement(
          upload.interview, measureId, raw, unit, {
            settingsValues: state.settingsValues,
            settingsBaseline: state.settingsBaseline || {},
          });
        written.forEach(([field, fieldValue]) => syncSettingControl(field, fieldValue));
        if (value === null) delete cleanup.measurements[measureId];
        else cleanup.measurements[measureId] = { value: Number(raw), unit };
        if (upload.interpretation) {
          upload.interpretation.measurements = { ...cleanup.measurements };
        }
        const box = panel?.querySelector?.(`[data-import-measure="${measureId}"]`);
        // A number the field cannot take is left in the box and marked, not
        // erased: the author typed it, and they need to see what was refused.
        const input = box?.querySelector?.('[data-measure-value]');
        const typed = typeof raw === 'string' ? raw.trim() : raw;
        const refused = Boolean(typed !== '' && typed !== null
                                && typed !== undefined && value === null);
        box?.classList?.toggle?.('is-refused', refused);
        input?.setAttribute?.('aria-invalid', refused ? 'true' : 'false');
        const summary = panel?.querySelector?.('[data-import-interview-summary]');
        if (summary) {
          summary.textContent = interviewApi.summary(
            upload.interview, cleanup.answers, cleanup.measurements);
        }
        updateOverrideCount();
        return written;
      }

      /* The placed reading for the review's globe (import-globe.js): the
         whole 2:1 world the server drew it on, and the latitude its middle
         sits at. */
      let globeReading = { picture: '', latitude: 0 };

      /* Empty where a planet would be the wrong picture: a disc, a flat
         world, a ringworld or a doughnut, a region at its true size, or a
         device that draws no globe. */
      function globePicture() {
        const shape = cleanup.shape || state.settingsValues?.world_shape || 'globe';
        return shape === 'globe' && !cleanup.region_world && context.globe?.supported?.()
          ? globeReading.picture : '';
      }

      function placedCaption() {
        return !cleanup.complete_world
          ? t('Your map as the whole planet · left and right edges meet, top and bottom are the poles')
          : cleanup.completion_fill === 'generated'
            ? t('Your map within the world · purple: land CartoVox will generate around it')
            : t('Your map within the world · ocean all around it');
      }

      /* Which preview Create's step 2 shows large: the coastline CartoVox
         read, the author's own map, both, or the reading on a globe. Kept
         across re-readings. */
      let previewShow = 'placed';

      function showPreview(panel, show = previewShow) {
        const views = ['placed', 'source', 'both', ...(globePicture() ? ['globe'] : [])];
        previewShow = views.includes(show) ? show : 'placed';
        const pair = panel?.querySelector?.('.import-preview-pair');
        if (pair?.dataset) pair.dataset.show = previewShow;
        const slot = panel?.querySelector?.('[data-import-globe]');
        if (slot) slot.hidden = previewShow !== 'globe';
        if (slot && previewShow === 'globe') {
          context.globe.show(slot, globeReading.picture, globeReading.latitude).then(drawn => {
            if (drawn || !slot.isConnected) return;
            // No globe after all: the coastline says the same, flat.
            panel.querySelector('[data-import-preview-show="globe"]')?.remove();
            showPreview(panel, 'placed');
          });
        }
        for (const button of panel?.querySelectorAll?.('[data-import-preview-show]') || []) {
          button.setAttribute('aria-pressed', String(button.dataset.importPreviewShow === previewShow));
        }
        return previewShow;
      }

      function confirmImport(button, panel = node('import-workshop')) {
        if (!button || button.disabled || !state.terrainImportUpload?.interpretation
            || unbuildableShare(Number(state.terrainImportUpload.sheet_land_share))
            || Object.keys(state.terrainImportUpload.guide_errors || {}).length) return false;
        state.terrainImportUpload.interpretation.confirmed = true;
        // What it was confirmed from, so a later reading knows whether the
        // confirmation still stands.
        state.terrainImportUpload.confirmed_inputs = coastlineInputs();
        state.terrainImportUpload.confirmation_lost = null;
        const lost = panel?.querySelector?.('[data-import-reconfirm-note]');
        if (lost) lost.hidden = true;
        const reminder = panel?.querySelector?.('[data-coast-reminder]');
        if (reminder) reminder.hidden = false;
        button.textContent = hasSource(state.terrainImportUpload.guides?.tectonic)
          ? t('Coastline and plate map confirmed') : state.terrainImportUpload.interpretation.reading?.readable
          ? t('Coastline and legend confirmed') : t('Coastline confirmed');
        button.disabled = true;
        const next = panel?.querySelector('[data-import-continue]');
        if (next) {
          next.disabled = false;
          next.hidden = false;
        }
        const readiness = panel?.querySelector('.import-uncommitted');
        if (readiness) readiness.textContent = t('Ready to generate');
        const status = node('terrain-heightfield-status');
        if (status) {
          status.textContent = t('{name} · coastline confirmed', { name: state.terrainImportUpload.name });
        }
        syncImportGenerateAvailability();
        updateOverrideCount();
        return true;
      }

      /* A picture combined from several map files (import-mosaic.js). It is
         read like any other upload; the files and their placements ride along
         so the arrangement can be opened again, and a box of latitude and
         longitude, when the files gave one, places the map on the world. */
      function applyMosaic(result) {
        if (!hasSource(result)) return false;
        resetImportCleanup();
        state.terrainImportOriginal = null;
        state.terrainImportTrace = null;
        const mosaic = result.mosaic && typeof result.mosaic === 'object' ? result.mosaic : null;
        state.terrainImportUpload = {
          name: String(result.name || 'combined-map.png'),
          size: Number(result.size) || (result.data_url || '').length,
          ...(result.upload_id ? { upload_id: result.upload_id, url: sourceImageUrl(result) } : {}),
          ...(result.data_url ? { data_url: result.data_url } : {}),
          interpretation: null,
          ...(mosaic ? { mosaic } : {}),
        };
        const extent = mosaic?.extent;
        const span = extent ? Number(extent.east) - Number(extent.west) : NaN;
        if (Number.isFinite(span) && span > 0) {
          cleanup.complete_world = span < 359.5;
          cleanup.coverage_fraction = Math.min(0.9, Math.max(0.05, span / 360));
          cleanup.centre_latitude = Math.min(60, Math.max(-60,
            (Number(extent.north) + Number(extent.south)) / 2));
          cleanup.extent_chosen = true;
        } else if (mosaic && (mosaic.options?.gaps || mosaic.gaps) !== 'sea'
            && Number(mosaic.known_share) < 0.999) {
          // Parts no file covers are only generated around a map placed
          // within a larger world, which is what a map with holes is.
          cleanup.complete_world = true;
          cleanup.extent_chosen = true;
        }
        const count = mosaic?.sections?.filter(s => s?.include !== false).length || 0;
        freshReading = true;
        const status = node('terrain-heightfield-status');
        if (status) {
          status.textContent = count
            ? t('{name} · combined from {count} files · reading the coastline…', { name: state.terrainImportUpload.name, count })
            : t('{name} · reading the coastline…', { name: state.terrainImportUpload.name });
        }
        node('btn-clear-heightfield')?.classList.remove('hidden');
        const input = node('terrain-heightfield-file');
        if (input) input.value = '';
        const panel = node('import-workshop');
        if (panel) panel.innerHTML = '';
        updateOverrideCount();
        inspectImportSource();
        return true;
      }

      /* Several files chosen or dropped at once are sections of one map:
         pictures go to the mosaic, GeoJSON files and shapefiles are merged
         into one GeoJSON (world/vector_merge.py). */
      const VECTOR_FILE = /\.(geojson|json|shp|zip)$/i;
      // A shapefile's names, place and text encoding travel in files beside it;
      // its indexes are not needed.
      const SHAPEFILE_COMPANION = /\.(dbf|prj|cpg)$/i;
      const SHAPEFILE_INDEX = /\.(shx|sbn|sbx|qix|qpj|qmd|shp\.xml)$/i;
      function readImportFiles(files) {
        let list = Array.from(files || []).filter(Boolean);
        const named = (file, pattern) => pattern.test(String(file.name || ''));
        if (list.some(file => named(file, /\.shp$/i))) list = list.filter(file => !named(file, SHAPEFILE_INDEX));
        const vectors = list.filter(file => named(file, VECTOR_FILE)
          || (list.length > 1 && named(file, SHAPEFILE_COMPANION)));
        if (list.length > 1 && vectors.length) {
          const input = node('terrain-heightfield-file');
          if (input) input.value = '';
          if (vectors.length !== list.length) {
            const status = node('terrain-heightfield-status');
            if (status) {
              status.textContent = t('Choose either map pictures or GeoJSON files and shapefiles: pictures are combined as a mosaic, vector files are merged into one world.');
            }
            return false;
          }
          mergeVectorFiles(list);
          return true;
        }
        if (list.length > 1 && typeof context.openMosaic === 'function') {
          context.openMosaic({ files: list });
          const input = node('terrain-heightfield-file');
          if (input) input.value = '';
          return true;
        }
        return readImportFile(list[0]);
      }

      const readAsDataUrl = file => new Promise((resolve, reject) => {
        const reader = new FileReaderClass();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(new Error(t('The browser could not read {name}.', { name: file.name })));
        reader.readAsDataURL(file);
      });

      /* Every file is read, sent together, and the one GeoJSON that comes
         back is imported like a single file. Each file's own coordinate
         system is read on the server; one that cannot be placed with the
         others refuses the whole set, by name. */
      async function mergeVectorFiles(list) {
        const status = node('terrain-heightfield-status');
        const say = text => { if (status) status.textContent = text; };
        const large = list.find(file => file.size > maxSourceBytes);
        if (large) {
          say(tooLarge(t('{name} is larger than the current {size} MB limit.', { name: large.name, size: maxSourceMegabytes }), maxSourceBytes));
          return false;
        }
        if (!FileReaderClass) return false;
        say(`Combining ${list.length} vector files…`);
        try {
          const files = [];
          for (const file of list) {
            if (canStreamFile(file)) {
              const uploaded = await uploadStreamApi().uploadFile(file, {
                fetch, purpose: 'import_vector',
                onProgress: info => say(info.text),
              });
              files.push({ name: file.name, upload_id: uploaded.upload_id });
            } else {
              files.push({ name: file.name, data_url: await readAsDataUrl(file) });
            }
          }
          const response = await fetch('/api/import-workshop/merge-vectors', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ files }),
          });
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || t('the files could not be combined'));
          resetImportCleanup();
          state.terrainImportOriginal = null;
          state.terrainImportTrace = null;
          state.terrainImportUpload = {
            name: String(data.name || 'combined-map.geojson'),
            size: Number(data.size) || data.data_url.length,
            data_url: data.data_url,
            // The combined file lists what it was made from; the review's
            // report reads it from there.
            interpretation: null,
          };
          say(`${data.summary || `${list.length} files combined.`} Reading the coastline…`);
          node('btn-clear-heightfield')?.classList.remove('hidden');
          freshReading = true;
          const panel = node('import-workshop');
          if (panel) panel.innerHTML = '';
          updateOverrideCount();
          inspectImportSource();
          return true;
        } catch (error) {
          say(`Could not combine the files: ${error.message}`);
          return false;
        }
      }

      /* ---- Photoshop files ---------------------------------------------
         A .psd's layers each play a part (world/import_psd.py). The server
         lists them, each with a small picture and a part suggested by its
         name; the author settles the parts here; the chosen layers come back
         as PNGs the size of the whole sheet, each at its own place on it.
         From then on the import is exactly the one a main map and its guide
         files make, so a saved world, its rebuilds and its backups keep
         those PNGs rather than the .psd. */
      const PSD_FILE = /\.psd$/i;
      const SVG_FILE = /\.svg$/i;
      // The longest side an SVG map is drawn at before it is read; the
      // reader works below this anyway (MAX_WORKING_WIDTH on the server).
      const SVG_RASTER_SIDE = 4096;

      /* An SVG map (Inkscape, Illustrator, Affinity, a vector export) is
         drawn here, at up to SVG_RASTER_SIDE pixels on its longest side,
         and read as the PNG that drawing makes: the server reads pictures.
         Shapes on a transparent page become a land silhouette, as any
         transparent PNG does. */
      function rasteriseSvg(file) {
        return new Promise((resolve, reject) => {
          const reader = new FileReaderClass();
          reader.onerror = () => reject(new Error(t('The browser could not read that SVG.')));
          reader.onload = () => {
            const image = doc.createElement('img');
            image.onerror = () => reject(new Error(
              t('That SVG could not be drawn. Save it again as a plain SVG, or export the map as a PNG.')));
            image.onload = () => {
              let width = image.naturalWidth || 0;
              let height = image.naturalHeight || 0;
              if (!width || !height) {
                width = 2048;
                height = 1024;
              }
              const scale = SVG_RASTER_SIDE / Math.max(width, height);
              const canvas = doc.createElement('canvas');
              canvas.width = Math.max(1, Math.round(width * scale));
              canvas.height = Math.max(1, Math.round(height * scale));
              canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height);
              resolve(canvas.toDataURL('image/png'));
            };
            image.src = reader.result;
          };
          reader.readAsDataURL(file.type ? file : new File([file], file.name, { type: 'image/svg+xml' }));
        });
      }

      async function readSvgFile(file) {
        const status = node('terrain-heightfield-status');
        if (status) status.textContent = t('Drawing {name}…', { name: file.name });
        let dataUrl;
        try {
          dataUrl = await rasteriseSvg(file);
        } catch (error) {
          if (status) status.textContent = error.message;
          return false;
        }
        const stem = String(file.name || 'map').replace(SVG_FILE, '') || 'map';
        const picture = await (await globalThis.fetch(dataUrl)).blob();
        return readImportFile(new File([picture], `${stem}.png`, { type: 'image/png' }));
      }
      const PSD_ROLES = Object.freeze(['ignore', 'main', 'height', 'mountains', 'rivers', 'biome', 'koppen', 'tectonic']);
      const psdRoleLabel = role => (role === 'ignore' ? 'Ignore'
        : role === 'main' ? 'Main map' : cardFor(role).title);
      // The server's refusals, by code, in words the reader's language has.
      const PSD_REFUSALS = Object.freeze({
        deep: 'This Photoshop file uses 16 or 32 bits per channel. Save a copy as 8 bits per channel, or export the heightmap as a 16-bit PNG.',
        psb: 'This is a Photoshop Large Document (.psb). Save a copy as a .psd, or export its layers as PNG files.',
        too_large: 'This Photoshop file is too large to read safely; resize it below 80 megapixels first.',
        damaged: 'This Photoshop file could not be read; save it again with Maximize Compatibility on.',
        not_psd: 'That is not a Photoshop .psd file.',
        unsupported: 'This Photoshop file cannot be read in its colour mode or bit depth; convert it to 8-bit RGB first.',
        too_many_layers: 'This Photoshop file has too many layers; merge some first.',
      });
      const PSD_NOTES = Object.freeze({
        cmyk: 'Converted from CMYK to RGB.',
        lab: 'Converted from Lab colour to RGB.',
        no_composite: 'Saved without Maximize Compatibility, so the whole picture is put together from the visible layers.',
      });
      // The file whose layers are on screen: its name, its data and the
      // part each row plays.
      let psdSession = null;

      async function psdRequest(body) {
        const response = await fetch('/api/import-workshop/psd', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: (Helpers?.jsonRequestBody || JSON.stringify)(body),
        });
        const data = await response.json();
        if (!response.ok) {
          throw new Error(PSD_REFUSALS[data.code] ? t(PSD_REFUSALS[data.code])
            : (data.error || t('That Photoshop file could not be read.')));
        }
        return data;
      }

      async function readPsdFile(file) {
        const status = node('terrain-heightfield-status');
        const say = text => { if (status) status.textContent = text; };
        const input = node('terrain-heightfield-file');
        if (input) input.value = '';
        if (file.size > maxSourceBytes) {
          say(tooLarge(t('That file is larger than the current {size} MB limit.', { size: maxSourceMegabytes }), maxSourceBytes));
          return false;
        }
        if (!FileReaderClass) {
          say(t('The browser could not read that file.'));
          return false;
        }
        const version = exampleVersion;
        say(t('Reading the layers of {name}…', { name: file.name }));
        try {
          let psdSource;
          if (canStreamFile(file)) {
            const uploaded = await uploadStreamApi().uploadFile(file, {
              fetch, purpose: 'import_psd',
              onProgress: info => { if (version === exampleVersion) say(info.text); },
            });
            psdSource = { upload_id: uploaded.upload_id };
          } else {
            psdSource = { data_url: await readAsDataUrl(file) };
          }
          const data = await psdRequest({ step: 'layers', filename: file.name, ...psdSource });
          if (version !== exampleVersion) return false;
          if (data.flat) {
            // No layers to choose between: the one picture, like a PNG.
            adoptPsd(file.name, data.main, {});
            return true;
          }
          psdSession = {
            name: file.name, ...psdSource, version, width: data.psd?.width, height: data.psd?.height,
            rows: data.rows || [], notes: data.notes || [],
            roles: Object.fromEntries((data.rows || []).map(row => [row.id, row.suggested || 'ignore'])),
          };
          openPsdLayers();
          say(t('{name} · choose what each layer is', { name: file.name }));
          return true;
        } catch (error) {
          if (version === exampleVersion) say(error.message);
          return false;
        }
      }

      /* The chosen layers as the import's own main map and guide files. */
      function adoptPsd(psdName, main, guides) {
        resetImportCleanup();
        state.terrainImportOriginal = null;
        state.terrainImportTrace = null;
        const kinds = GUIDE_KINDS.filter(kind => guides?.[kind]?.data_url);
        const entry = file => ({ name: file.name, size: Number(file.size) || file.data_url.length,
          data_url: file.data_url });
        state.terrainImportUpload = {
          ...entry(main),
          interpretation: null,
          ...(kinds.length ? { guides: { follow_biomes: true, ...Object.fromEntries(kinds.map(kind => [kind, {
            ...entry(guides[kind]),
            // An extracted plate layer is a PNG, read as a PNG would be.
            ...(kind === 'tectonic' ? { format: 'boundary-lines' } : {}),
          }])) } } : {}),
        };
        const status = node('terrain-heightfield-status');
        if (status) {
          status.textContent = !kinds.length ? t('{name} · reading the coastline…', { name: psdName })
            : kinds.length === 1 ? t('{name} · main map and one guide layer · reading the coastline…', { name: psdName })
              : t('{name} · main map and {count} guide layers · reading the coastline…', { name: psdName, count: kinds.length });
        }
        node('btn-clear-heightfield')?.classList.remove('hidden');
        freshReading = true;
        const panel = node('import-workshop');
        if (panel) panel.innerHTML = '';
        updateOverrideCount();
        inspectImportSource();
        return true;
      }

      function psdRowName(row) {
        return row.kind === 'composite' ? t('Whole picture (flattened)') : (row.name || t('Unnamed layer'));
      }

      function psdRowsHtml(session) {
        return session.rows.map(row => {
          const name = psdRowName(row);
          const tags = [row.kind === 'group' ? t('Group') : '', row.visible ? '' : t('Hidden')].filter(Boolean);
          const options = PSD_ROLES.map(role => `<option value="${role}"${
            session.roles[row.id] === role ? ' selected' : ''}>${escapeHtml(t(psdRoleLabel(role)))}</option>`).join('');
          return `<li class="import-psd-row import-psd-depth-${Math.min(3, Number(row.depth) || 0)}" data-psd-row="${escapeHtml(row.id)}">
              ${row.thumbnail ? `<img class="import-psd-thumb" src="${escapeHtml(row.thumbnail)}" alt="">`
                : '<span class="import-psd-thumb" aria-hidden="true"></span>'}
              <span class="import-psd-name"><strong>${escapeHtml(name)}</strong>${
                tags.length ? `<small>${escapeHtml(tags.join(' · '))}</small>` : ''}</span>
              <select class="import-psd-role" data-psd-role="${escapeHtml(row.id)}"
                      aria-label="${escapeHtml(t('What {name} is', { name }))}">${options}</select>
            </li>`;
        }).join('');
      }

      function psdStatus(text) {
        const status = node('import-psd-status');
        if (status) status.textContent = text || '';
        const use = node('import-psd-use');
        if (use) use.disabled = !Object.values(psdSession?.roles || {}).includes('main');
      }

      function openPsdLayers() {
        const modal = node('import-psd-modal');
        const session = psdSession;
        if (!modal || !session) return false;
        const stamp = node('import-psd-meta');
        if (stamp) stamp.textContent = [session.name, session.width && session.height
          ? formatPixels([session.height, session.width]) : '', t('Preview')].filter(Boolean).join(' · ');
        const summary = node('import-psd-summary');
        if (summary) {
          summary.textContent = t('{name}: {count} layers. Give each one a part; the main map sets the coastline.',
            { name: session.name, count: session.rows.filter(row => row.kind === 'layer').length });
        }
        const notes = node('import-psd-notes');
        if (notes) {
          notes.innerHTML = session.notes.filter(code => PSD_NOTES[code])
            .map(code => `<li>${escapeHtml(t(PSD_NOTES[code]))}</li>`).join('');
        }
        const list = node('import-psd-layers');
        if (list) list.innerHTML = psdRowsHtml(session);
        modal.classList.remove('hidden');
        psdStatus(Object.values(session.roles).includes('main') ? '' : t('Choose one layer as the main map.'));
        list?.querySelector?.('select')?.focus?.();
        return true;
      }

      function closePsdLayers() {
        const modal = node('import-psd-modal');
        if (modal) modal.classList.add('hidden');
        if (psdSession && !state.terrainImportUpload) {
          const status = node('terrain-heightfield-status');
          if (status) status.textContent = '';
        }
        psdSession = null;
        return true;
      }

      /* One layer per part, and one of the two maps that say what grows
         where: a part given to a second layer leaves the first. */
      function choosePsdRole(rowId, role) {
        const session = psdSession;
        if (!session || !(rowId in session.roles) || !PSD_ROLES.includes(role)) return false;
        const rival = role === 'biome' ? 'koppen' : role === 'koppen' ? 'biome' : null;
        const freed = [];
        if (role !== 'ignore') {
          for (const [other, current] of Object.entries(session.roles)) {
            if (other !== rowId && (current === role || current === rival)) {
              session.roles[other] = 'ignore';
              freed.push(session.rows.find(row => row.id === other));
            }
          }
        }
        session.roles[rowId] = role;
        const stamp = node('import-psd-meta');
        if (stamp) stamp.textContent = [session.name, session.width && session.height
          ? formatPixels([session.height, session.width]) : '', t('Changes not saved yet')].filter(Boolean).join(' · ');
        const list = node('import-psd-layers');
        for (const row of freed) {
          const select = list?.querySelector?.(`[data-psd-role="${row.id}"]`);
          if (select) select.value = 'ignore';
        }
        const main = Object.values(session.roles).includes('main');
        psdStatus(!main ? t('Choose one layer as the main map.')
          : freed.length ? t('{name} is ignored now: each part comes from one layer.', { name: psdRowName(freed[0]) }) : '');
        return true;
      }

      async function usePsdLayers() {
        const session = psdSession;
        if (!session) return false;
        if (!Object.values(session.roles).includes('main')) {
          psdStatus(t('Choose one layer as the main map.'));
          return false;
        }
        const use = node('import-psd-use');
        psdStatus(t('Placing the chosen layers…'));
        if (use) use.disabled = true;
        try {
          const data = await psdRequest({ step: 'extract', filename: session.name,
            ...sourceRef(session), roles: session.roles });
          if (psdSession !== session || session.version !== exampleVersion) return false;
          exampleVersion += 1;
          adoptPsd(session.name, data.main, data.guides || {});
          closePsdLayers();
          return true;
        } catch (error) {
          if (psdSession === session) psdStatus(error.message);
          return false;
        } finally {
          if (use && psdSession === session) use.disabled = false;
        }
      }

      function readImportFile(file) {
        if (!file) return false;
        exampleVersion += 1;
        if (PSD_FILE.test(String(file.name || '')) || file.type === 'image/vnd.adobe.photoshop') {
          return readPsdFile(file);
        }
        if ((SVG_FILE.test(String(file.name || '')) || file.type === 'image/svg+xml') && doc.createElement) {
          readSvgFile(file);
          return true;
        }
        const input = node('terrain-heightfield-file');
        const status = node('terrain-heightfield-status');
        const clearButton = node('btn-clear-heightfield');
        // NPZ candidates get the rebuild allowance; the server reads bounded
        // CartoVox metadata before granting it to the actual file.
        const fileLimit = /\.npz$/i.test(file.name) ? maxRebuildBytes : maxSourceBytes;
        if (file.size > fileLimit) {
          if (status) {
            status.textContent = tooLarge(t('That file is larger than the current {size} MB limit.', {
              size: Math.round(fileLimit / 1024 / 1024) }), fileLimit);
          }
          if (input) input.value = '';
          return false;
        }
        const version = exampleVersion;
        const acceptSource = (sourceFields) => {
          if (version !== exampleVersion) return;
          resetImportCleanup();
          state.terrainImportOriginal = null;
          state.terrainImportTrace = null;
          state.terrainImportUpload = {
            name: file.name,
            size: file.size,
            ...sourceFields,
            interpretation: null,
          };
          if (status) {
            status.textContent = t('{name} · {size} MB · reading the coastline…', {
              name: file.name, size: decimalText((file.size / 1024 / 1024).toFixed(1)) });
          }
          clearButton?.classList.remove('hidden');
          // A new source starts a fresh review; only adjustments to the same
          // source preserve the previous preview and open controls.
          freshReading = true;
          const panel = node('import-workshop');
          if (panel) panel.innerHTML = '';
          updateOverrideCount();
          inspectImportSource();
        };
        if (canStreamFile(file)) {
          abortActiveUpload();
          const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
          activeUploadAbort = controller;
          const purpose = /\.npz$/i.test(file.name) ? 'rebuild_source' : 'import_source';
          if (status) status.textContent = t('Uploading {name}…', { name: file.name });
          uploadStreamApi().uploadFile(file, {
            fetch,
            purpose,
            ...(controller ? { signal: controller.signal } : {}),
            onProgress: info => {
              if (version === exampleVersion && status) status.textContent = info.text;
            },
          }).then(uploaded => {
            if (activeUploadAbort === controller) activeUploadAbort = null;
            acceptSource({ upload_id: uploaded.upload_id, url: uploaded.url });
          }).catch(error => {
            if (activeUploadAbort === controller) activeUploadAbort = null;
            if (error?.name === 'AbortError' || version !== exampleVersion) return;
            if (status) status.textContent = error?.message || t('The browser could not read that image.');
          });
          return true;
        }
        if (!FileReaderClass) {
          if (status) status.textContent = t('The browser could not read that image.');
          return false;
        }
        const reader = new FileReaderClass();
        reader.onload = () => acceptSource({ data_url: reader.result });
        reader.onerror = () => {
          if (status) status.textContent = t('The browser could not read that image.');
        };
        // A large file takes a moment to read before anything else shows.
        if (status) status.textContent = t('Reading {name}…', { name: file.name });
        reader.readAsDataURL(file);
        return true;
      }

      async function loadEarthExample() {
        const button = node('btn-import-earth-example');
        if (button?.disabled) return false;
        const version = ++exampleVersion;
        const before = state.terrainImportUpload;
        if (button) button.disabled = true;
        const note = node('earth-example-note');
        if (note) note.textContent = t('Reading the bundled Earth elevations…');
        try {
          const [response, source] = await Promise.all([
            fetch('/assets/reference/earth-etopo2022-1deg.npz'),
            fetch('/assets/reference/earth-etopo2022-1deg.json'),
          ]);
          if (!response.ok || !source.ok) throw new Error(t('The bundled Earth example could not be read.'));
          const [blob, metadata] = await Promise.all([response.blob(), source.json()]);
          if (metadata.schema_version !== 1 || metadata.width !== 360 || metadata.height !== 180) {
            throw new Error(t('The bundled Earth example metadata is unsupported.'));
          }
          const dataUrl = await readAsDataUrl(blob);
          if (!initialized || version !== exampleVersion || state.terrainImportUpload !== before) {
            if (initialized && note) note.textContent = t('Kept your newer selected map. The Earth example was not loaded.');
            return false;
          }
          restoreUpload({name: 'Earth-NOAA-ETOPO-2022-1deg.npz', size: blob.size,
            data_url: dataUrl, interpretation: {kind: 'auto', outcome: 'as_supplied',
              crop_frame: false, complete_world: false, sea_level: 0, operations: []}},
            {origin: 'the bundled Earth example', reference: 'earth-etopo2022-1deg'});
          if (note) note.textContent = t(EARTH_REFERENCE_NOTE);
          return true;
        } catch (error) {
          if (initialized && version === exampleVersion && note) note.textContent = error.message;
          return false;
        } finally {
          if (button) button.disabled = false;
        }
      }

      /* Ask before throwing work away. Without a dialog to ask through (a
         headless test), the action simply runs. */
      function confirmThen(options, action) {
        Helpers.confirmThen(context.requestConfirmation, options, action);
      }

      /* Drop the attached map, asked in the same words wherever it is asked
         from: the review panel, the Advanced sidebar, and the offer Create
         makes when Generate finds a map still waiting to be checked. */
      function requestRemoveMap(options = {}) {
        const upload = state.terrainImportUpload;
        if (!upload) return false;
        confirmThen({
          eyebrow: upload.drawn ? 'Drawn map' : 'Existing map',
          title: upload.drawn ? 'Remove your drawing?' : 'Remove the imported map?',
          description: `${state.terrainImportTrace
            ? t('{name}, its reading and your traced coastline leave the Create sheet. CartoVox generates terrain for the next world instead.', { name: upload.name || t('The map') })
            : t('{name}, its reading leave the Create sheet. CartoVox generates terrain for the next world instead.', { name: upload.name || t('The map') })} ${
            upload.drawn
              // A drawing from this machine's canvas is still there; one
              // carried in by a world recipe never was.
              ? (upload.drawn.restored
                ? t('It arrived with a world recipe, so load that recipe again to bring it back.')
                : t('Your drawing stays on the blank canvas; open it again to bring it back.'))
              : t('Choose the file again to bring it back.')}`,
          confirmLabel: upload.drawn ? 'Remove drawing' : 'Remove map',
        }, () => {
          clearTerrainImport();
          // This workspace existed to review that map. With the map gone the
          // author wanted Create, not an empty settings sheet -- but only
          // when they left from here; a removal from the Advanced sidebar is
          // someone working in the sheet on purpose.
          if (options.returnToCreate) context.continueToCreate?.();
        });
        return true;
      }

      /* Put the map review in front of the author, from anywhere. Create's
         own foundation row and its blocked Generate both land here. */
      /* "Review map", from the foundation card in the Create strip.

         It used to switch to the bench and scroll the panel into view, which
         is right from the Library or the settings sheet and does nothing at
         all from the Create sheet -- where the review is already on screen,
         a few hundred pixels below the button. The press read as dead
         because it was: both steps were already true.

         So it lands on what the card is actually asking for. "Not confirmed"
         means the coastline confirmation has not been pressed, so that is
         the target, and the panel flashes on arrival so the click always
         says something happened. */
      function reviewMap() {
        if (!state.terrainImportUpload) return false;
        context.openAdvanced?.();
        context.showMapReview?.();
        const panel = node('import-workshop');
        const confirm = panel?.querySelector?.('[data-confirm-import]:not([disabled])');
        const target = confirm || panel;
        target?.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
        if (confirm) confirm.focus?.({ preventScroll: true });
        if (panel) {
          panel.classList.remove('route-highlight');
          panel.classList.add('route-highlight');
          schedule(() => panel.classList.remove('route-highlight'), 2200);
        }
        return true;
      }

      /* The plate map as the Tectonic Director takes it, or null. */
      function plateGuide(data) {
        const layer = data?.guides?.layers?.tectonic;
        const world = layer?.world;
        if (!world?.regions?.length) return null;
        return { key: layer.source_sha256 || layer.filename || '', filename: layer.filename || '',
          regions: world.regions, edges: world.edges || [], picture: world.picture_data_url || '' };
      }

      function clearTerrainImport() {
        abortActiveUpload();
        exampleVersion += 1;
        context.onPlateGuide?.(null);
        state.terrainImportUpload = null;
        state.terrainImportOriginal = null;
        state.terrainImportTrace = null;
        resetImportCleanup();
        const input = node('terrain-heightfield-file');
        const status = node('terrain-heightfield-status');
        const button = node('btn-clear-heightfield');
        if (input) input.value = '';
        // Nothing attached says nothing: the card's own button is the state.
        if (status) status.textContent = '';
        button?.classList.add('hidden');
        const panel = node('import-workshop');
        if (panel) {
          panel.classList.add('hidden');
          panel.innerHTML = '';
        }
        context.hideMapReview?.();
        syncImportGenerateAvailability();
        updateOverrideCount();
      }

      function scheduleInspection() {
        if (inspectTimer) cancel(inspectTimer);
        inspectTimer = schedule(inspectImportSource, 250);
      }

      function init() {
        if (initialized) return true;
        const drop = node('heightfield-drop');
        const input = node('terrain-heightfield-file');
        const panel = node('import-workshop');
        if (!drop || !input) return false;
        initialized = true;
        loadImportLimits();
        listen(input, 'change', () => readImportFiles(input.files));
        listen(node('btn-clear-heightfield'), 'click', requestRemoveMap);
        listen(node('btn-draw-world'), 'click', () => openCanvas());
        listen(doc, 'atlas:region-draw', event => startRegion(event.detail));
        listen(node('btn-import-earth-example'), 'click', loadEarthExample);
        ['dragenter', 'dragover'].forEach(name => listen(drop, name, event => {
          event.preventDefault();
          drop.classList.add('dropping');
        }));
        ['dragleave', 'drop'].forEach(name => listen(drop, name, event => {
          event.preventDefault();
          drop.classList.remove('dropping');
        }));
        listen(drop, 'drop', event => readImportFiles(
          event.dataTransfer?.files));
        // A file dropped on a guide card is that guide, as Add would choose.
        if (panel) {
          const cardUnder = event => event.target?.closest?.('[data-import-guide-row]');
          ['dragenter', 'dragover'].forEach(name => listen(panel, name, event => {
            const card = cardUnder(event);
            if (!card) return;
            event.preventDefault();
            card.classList.add('is-dropping');
          }));
          listen(panel, 'dragleave', event => {
            cardUnder(event)?.classList.remove('is-dropping');
          });
          listen(panel, 'drop', event => {
            const card = cardUnder(event);
            if (!card) return;
            event.preventDefault();
            card.classList.remove('is-dropping');
            const file = event.dataTransfer?.files?.[0];
            if (file) readGuideFile(card.dataset.importGuideRow, file);
          });
        }
        listen(node('import-psd-close'), 'click', closePsdLayers);
        listen(node('import-psd-cancel'), 'click', closePsdLayers);
        listen(node('import-psd-use'), 'click', usePsdLayers);
        listen(node('import-psd-layers'), 'change', event => {
          const rowId = event.target?.dataset?.psdRole;
          if (rowId) choosePsdRole(rowId, event.target.value);
        });
        listen(panel, 'change', event => {
          const riverEntry = event.target.closest?.('[data-import-rivers]')
            ? state.terrainImportUpload?.guides?.rivers : null;
          if (riverEntry) {
            const data = event.target.dataset;
            if (data.importRiverRole !== undefined) {
              const fields = event.target.closest('[data-import-rivers]').querySelectorAll('[data-import-river-role]');
              riverEntry.legend = Object.fromEntries(Array.from(fields, field => [field.dataset.importRiverRole, field.value]));
            } else if (data.importRiverCount !== undefined) {
              RIVER_COLOUR_KEYS.forEach(key => delete riverEntry[key]);
              if (event.target.value === 'auto') delete riverEntry.colour_count;
              else riverEntry.colour_count = Number(event.target.value);
            } else if (data.importRiversTolerance !== undefined) riverEntry.tolerance = Number(event.target.value);
            else if (data.importRiversMode !== undefined) riverEntry.mode = event.target.value;
            else return;
            inspectImportSource();
            return;
          }
          const paintedEntry = event.target.closest?.('[data-import-painted]')
            ? state.terrainImportUpload?.guides?.tectonic : null;
          if (paintedEntry) {
            const data = event.target.dataset;
            const value = Number(event.target.value);
            if (data.importPaintedColour !== undefined) paintedEntry.line_colour = event.target.value;
            else if (data.importPaintedTolerance !== undefined) paintedEntry.tolerance = value;
            else if (data.importPaintedGap !== undefined) paintedEntry.gap = value / 100;
            else if (data.importPaintedPlace !== undefined && Number.isFinite(value)) {
              paintedEntry.placement = { ...(paintedEntry.placement || paintedRead?.placement
                || { left: 0, top: 0, width: 1, height: 1 }), [data.importPaintedPlace]: value / 100 };
            } else return;
            inspectImportSource();
            return;
          }
          if (event.target.dataset.importMountainStrength !== undefined
              || event.target.dataset.importMountainOwn !== undefined) {
            const upload = state.terrainImportUpload;
            if (!upload) return;
            const entry = { ...(upload.guides?.mountains || {}) };
            if (event.target.dataset.importMountainStrength !== undefined) entry.strength = event.target.value;
            else entry.own_ranges = Boolean(event.target.checked);
            upload.guides = { ...(upload.guides || {}), mountains: entry };
            // Only a guide that has a file is read again.
            if (hasSource(entry)) inspectImportSource();
            return;
          }
          if (event.target.dataset.importMountainSize !== undefined) {
            mountainPaint.size = Number(event.target.value) || mountainPaint.size;
            return;
          }
          if (event.target.dataset.importTectonicFormat !== undefined) {
            const upload = state.terrainImportUpload;
            if (!upload) return;
            upload.guides = { ...(upload.guides || {}), tectonic: {
              ...(upload.guides?.tectonic || {}), format: event.target.value } };
            inspectImportSource();
            return;
          }
          // A typed measurement, or the unit it is typed in. Both re-read
          // the box beside them, so switching km to miles re-converts the
          // number already there rather than leaving it meaning something
          // else.
          const measureId = event.target.dataset.measureValue
            || event.target.dataset.measureUnit;
          if (measureId !== undefined && measureId !== null && measureId !== '') {
            const box = panel.querySelector?.(`[data-import-measure="${measureId}"]`);
            const input = box?.querySelector?.('[data-measure-value]');
            const unit = box?.querySelector?.('[data-measure-unit]');
            recordMeasurement(measureId, input?.value, unit ? unit.value : null, panel);
            return;
          }
          if (event.target.dataset.importPreserveWorld !== undefined) {
            cleanup.preserve_world = Boolean(event.target.checked);
            if (state.terrainImportUpload?.interpretation) state.terrainImportUpload.interpretation.preserve_world = cleanup.preserve_world;
            return;
          }
          if (event.target.dataset.importNamesLanguage !== undefined) {
            // Read with the new lettering the next time the names are read.
            if (state.terrainImportUpload) state.terrainImportUpload.names_language = event.target.value;
            return;
          }
          if (event.target.dataset.importGuideFile !== undefined) {
            const kind = event.target.dataset.guideKind;
            const file = event.target.files?.[0];
            event.target.value = '';
            readGuideFile(kind, file);
            return;
          }
          if (event.target.dataset.importGuideFollow !== undefined) {
            const upload = state.terrainImportUpload;
            if (upload?.guides) {
              upload.guides.follow_biomes = Boolean(event.target.checked);
              inspectImportSource();
            }
            return;
          }
          if (event.target.dataset.importCropFrame !== undefined) {
            cleanup.crop_frame = !!event.target.checked;
            inspectImportSource();
            return;
          }
          if (event.target.dataset.importRelief !== undefined) {
            cleanup.kind = event.target.value === 'land-water' ? 'land-water' : 'heightfield';
            setDrawingGuide(event.target.value === 'guide');
            inspectImportSource();
            return;
          }
          if (event.target.dataset.importGuideStrength !== undefined) {
            setGuideStrength(event.target, panel);
            return;
          }
          if (event.target.dataset.importRivers !== undefined) {
            cleanup.import_rivers = String(event.target.value || 'auto');
            cleanup.rivers_chosen = true;
            panel.querySelectorAll?.('[data-import-rivers-field] .import-extent-choice')
              ?.forEach?.(choice => choice.classList.toggle(
                'is-selected', choice.querySelector('input')?.checked === true));
            inspectImportSource();
            return;
          }
          if (event.target.dataset.importOutcome !== undefined) {
            // Nothing in the preview changes, so the confirmation stands.
            chooseOutcome(String(event.target.value || 'reconstruct'), panel);
            return;
          }
          if (event.target.dataset.importFill !== undefined) {
            cleanup.completion_fill = event.target.value === 'ocean' ? 'ocean' : 'generated';
            inspectImportSource();
            return;
          }
          if (event.target.dataset.importCoverage !== undefined
              || event.target.dataset.importLatitude !== undefined
              || event.target.dataset.importOceanMargin !== undefined) {
            if (event.target.dataset.importCoverage !== undefined) cleanup.coverage_fraction = Number(event.target.value);
            else if (event.target.dataset.importOceanMargin !== undefined) cleanup.ocean_margin = Number(event.target.value);
            else cleanup.centre_latitude = Number(event.target.value);
            cleanup.extent_chosen = true;
            inspectImportSource();
            return;
          }
          // A share of the planet, typed. The server resolves the map width
          // that reaches it; the author never has to work it out themselves.
          if (event.target.dataset.importLandTarget !== undefined) {
            const percent = Number(event.target.value);
            if (!Number.isFinite(percent) || percent <= 0) {
              event.target.value = formatShare(
                state.terrainImportUpload?.placement_land_fraction || 0);
              return;
            }
            cleanup.target_land_fraction = Math.min(1, percent / 100);
            cleanup.extent_chosen = true;
            inspectImportSource();
            return;
          }
          if (event.target.dataset.importRegion !== undefined) {
            readRegionWorld(panel);
            return;
          }
          if (event.target.dataset.importWorldShape !== undefined) {
            cleanup.shape = Object.hasOwn(importShapes, event.target.value) ? event.target.value : null;
            cleanup.extent_chosen = Boolean(cleanup.shape);
            cleanup.complete_world = false;
            cleanup.region_world = null;
            cleanup.preserve_world = false;
            regionStart = null;
            void inspectImportSource();
            return;
          }
          if (event.target.dataset.importExtent !== undefined) {
            // The author's own answer outlasts the one A region brought.
            regionStart = null;
            cleanup.complete_world = event.target.value === 'region';
            cleanup.region_world = event.target.value === 'region-world'
              ? (cleanup.region_world || { ...regionPreset('50mi', cleanup.region_ratio),
                latitude_band: 'auto' }) : null;
            cleanup.extent_chosen = true;
            if (state.terrainImportUpload?.interpretation) {
              state.terrainImportUpload.interpretation.complete_world =
                cleanup.complete_world;
            }
            panel.querySelector?.('[data-import-coverage-field]')?.classList
              .toggle('hidden', !cleanup.complete_world);
            panel.querySelector?.('[data-import-region-field]')?.classList
              .toggle('hidden', !cleanup.region_world);
            if (state.terrainImportUpload?.interpretation) {
              state.terrainImportUpload.interpretation.region_world =
                cleanup.region_world ? { ...cleanup.region_world } : null;
            }
            panel.querySelectorAll?.('.import-extent-choice')?.forEach?.(choice => {
              choice.classList.toggle(
                'is-selected', choice.querySelector('input')?.checked === true);
            });
            updateOverrideCount();
            inspectImportSource();
            return;
          }
          if (event.target.dataset.importKind !== undefined) {
            cleanup.kind = event.target.value;
            inspectImportSource();
            return;
          }
          if (event.target.dataset.importStyle !== undefined) {
            applyImportStyle(String(event.target.value || ''));
            inspectImportSource();
            return;
          }
          if (event.target.dataset.importClass !== undefined) {
            setLegendClass(event.target.dataset.importClass, event.target.value,
              event.target.dataset.importHex, event.target.dataset.importSea);
            scheduleInspection();
            return;
          }
          if (event.target.dataset.importShowReading !== undefined) {
            cleanup.show_reading = !!event.target.checked;
            panel.querySelector?.('[data-import-reading-overlay]')?.classList
              .toggle('hidden', !cleanup.show_reading);
            return;
          }
          if (event.target.dataset.importSpeckSize !== undefined) {
            cleanup.speck_cells = Number(event.target.value) || 8;
            inspectImportSource();
            return;
          }
          const operation = event.target.dataset.importOp;
          if (operation) {
            cleanup[operation] = event.target.checked;
            inspectImportSource();
          }
        });
        listen(panel, 'input', event => {
          if (event.target.dataset.importGuideStrength !== undefined) {
            setGuideStrength(event.target, panel);
            return;
          }
          if (event.target.dataset.importSea !== undefined) {
            cleanup.sea_level = Number(event.target.value);
          } else if (event.target.dataset.importOcean !== undefined) {
            cleanup.ocean_sensitivity = Number(event.target.value);
          } else if (event.target.dataset.importLatitude !== undefined) {
            cleanup.centre_latitude = Number(event.target.value) || 0;
            trackPlacement(panel, event.target, 'centre_latitude',
                           cleanup.centre_latitude,
                           '[data-import-latitude-label]',
                           formatLatitude(cleanup.centre_latitude), -60, 60);
            return;
          } else if (event.target.dataset.importCoverage !== undefined) {
            cleanup.coverage_fraction = Number(event.target.value);
            trackPlacement(panel, event.target, 'coverage_fraction',
                           cleanup.coverage_fraction,
                           '[data-import-coverage-label]',
                           t('{percent}% of the world', { percent: Math.round(cleanup.coverage_fraction * 100) }),
                           0.05, coverageCeiling());
            return;
          } else if (event.target.dataset.importOceanMargin !== undefined) {
            cleanup.ocean_margin = Number(event.target.value);
            trackPlacement(panel, event.target, 'ocean_margin',
                           cleanup.ocean_margin,
                           '[data-import-margin-label]',
                           formatOceanMargin(cleanup.ocean_margin), 0, 1);
            return;
          } else return;
          scheduleInspection();
        });
        listen(panel, 'toggle', event => {
          if (event.target?.dataset?.importLegend !== undefined) {
            cleanup.legend_open = !!event.target.open;
          }
        }, true);
        // The mountain guide painted here: press and drag over the coastline.
        const mountainPoint = (canvas, event) => {
          const box = canvas.getBoundingClientRect();
          if (!box.width || !box.height) return null;
          return [Math.min(1, Math.max(0, (event.clientX - box.left) / box.width)),
            Math.min(1, Math.max(0, (event.clientY - box.top) / box.height))];
        };
        listen(panel, 'pointerdown', event => {
          const canvas = event.target.closest?.('[data-import-mountain-canvas]');
          if (!canvas) return;
          const point = mountainPoint(canvas, event);
          if (!point) return;
          event.preventDefault();
          canvas.setPointerCapture?.(event.pointerId);
          mountainPaint.drawing = { strength: mountainPaint.strength, size: mountainPaint.size,
            points: [point], canvas };
          refreshMountainPaint();
        });
        listen(panel, 'pointermove', event => {
          const drawing = mountainPaint.drawing;
          if (!drawing) return;
          const point = mountainPoint(drawing.canvas, event);
          const last = drawing.points[drawing.points.length - 1];
          if (!point || Math.hypot(point[0] - last[0], point[1] - last[1]) < 0.002) return;
          drawing.points.push(point);
          refreshMountainPaint();
        });
        const finishMountainStroke = event => {
          const drawing = mountainPaint.drawing;
          if (!drawing) return;
          mountainPaint.drawing = null;
          drawing.canvas.releasePointerCapture?.(event.pointerId);
          if (event.type !== 'pointercancel') {
            mountainPaint.strokes.push({ strength: drawing.strength, size: drawing.size,
              points: drawing.points });
          }
          refreshMountainPaint();
        };
        listen(panel, 'pointerup', finishMountainStroke);
        listen(panel, 'pointercancel', finishMountainStroke);
        // The coastline under the painting decides the canvas's proportions.
        listen(panel, 'load', event => {
          if (event.target?.dataset?.importMountainBase !== undefined) refreshMountainPaint();
        }, true);
        // Plate motion: press on a region's dot (or its arrow's head) and
        // drag out the arrow; release to keep it.
        listen(panel, 'pointerdown', event => {
          const canvas = event.target.closest?.('[data-import-plate-canvas]');
          const api = plateMotionsApi();
          const world = plateMotionWorld();
          if (!canvas || !api || !world) return;
          const point = sheetPoint(canvas, event);
          const region = point ? api.regionAt(world, currentPlateMotions(), point.x, point.y) : null;
          plateMotionSelected = region;
          if (region === null) {
            refreshPlateMotions();
            return;
          }
          event.preventDefault();
          canvas.setPointerCapture?.(event.pointerId);
          plateMotionDrag = { region, canvas, start: { x: event.clientX, y: event.clientY },
            moved: false, motion: null };
          refreshPlateMotions({ canvasOnly: true });
        });
        listen(panel, 'pointermove', event => {
          const drag = plateMotionDrag;
          const api = plateMotionsApi();
          if (!drag || !api) return;
          if (Math.hypot(event.clientX - drag.start.x, event.clientY - drag.start.y) > 4) drag.moved = true;
          if (!drag.moved) return;
          const point = sheetPoint(drag.canvas, event);
          const region = (plateMotionWorld()?.regions || []).find(row => Number(row.id) === drag.region);
          if (!point || !region) return;
          drag.motion = api.motionFromDrag(region, api.unproject(point.x, point.y));
          refreshPlateMotions({ canvasOnly: true });
        });
        const finishPlateDrag = event => {
          const drag = plateMotionDrag;
          if (!drag) return;
          plateMotionDrag = null;
          drag.canvas.releasePointerCapture?.(event.pointerId);
          if (event.type !== 'pointercancel' && drag.moved && drag.motion) {
            setPlateMotion(drag.region, drag.motion);
          } else {
            refreshPlateMotions();
          }
        };
        listen(panel, 'pointerup', finishPlateDrag);
        listen(panel, 'pointercancel', finishPlateDrag);
        listen(panel, 'click', event => {
          const target = event.target;
          if (target.closest?.('[data-import-replace]')) {
            // Reset only the picker, so reselecting the same file works and
            // cancelling leaves the current map and its confirmation intact.
            input.value = '';
            input.click?.();
            return;
          }
          if (target.closest?.('[data-import-remove]')) {
            requestRemoveMap({ returnToCreate: true });
            return;
          }
          if (target.closest?.('[data-import-arrange]')) {
            const arrangement = state.terrainImportUpload?.mosaic;
            if (arrangement) context.openMosaic?.({ arrangement });
            return;
          }
          const riverEntry = state.terrainImportUpload?.guides?.rivers;
          if (riverEntry && target.closest?.('[data-import-rivers-detect]')) {
            RIVER_COLOUR_KEYS.forEach(key => delete riverEntry[key]);
            inspectImportSource();
            return;
          }
          const riverPicture = target.closest?.('[data-import-river-palette-picture]');
          if (riverPicture) {
            findRiverPaint(event, riverPicture);
            return;
          }
          const paintedEntry = state.terrainImportUpload?.guides?.tectonic;
          const sample = target.closest?.('[data-import-painted-sample]');
          if (paintedEntry && (sample || target.closest?.('[data-import-painted-detect], [data-import-painted-fit], [data-import-painted-whole]'))) {
            if (sample) paintedEntry.line_colour = sample.dataset.importPaintedSample;
            else if (target.closest('[data-import-painted-detect]')) delete paintedEntry.line_colour;
            else if (target.closest('[data-import-painted-fit]')) delete paintedEntry.placement;
            else paintedEntry.placement = { left: 0, top: 0, width: 1, height: 1 };
            inspectImportSource();
            return;
          }
          if (target.closest?.('[data-import-plate-motions]')) {
            context.openTectonicDirector?.();
            return;
          }
          const platePreset = target.closest?.('[data-import-plate-preset]');
          if (platePreset || target.closest?.('[data-import-plate-reverse]')
              || target.closest?.('[data-import-plate-clear]')) {
            const api = plateMotionsApi();
            const world = plateMotionWorld();
            const region = (world?.regions || []).find(row => Number(row.id) === plateMotionSelected);
            if (!api || !region) return;
            const motion = currentPlateMotions().get(plateMotionSelected);
            if (platePreset) {
              // A speed for a region without an arrow points it away from
              // the sheet's middle, the way a fresh drag would start.
              setPlateMotion(plateMotionSelected, { bearing_deg: motion?.bearing_deg ?? 90,
                speed_cm_yr: api.PRESETS[platePreset.dataset.importPlatePreset] });
            } else if (target.closest('[data-import-plate-reverse]') && motion) {
              setPlateMotion(plateMotionSelected, { bearing_deg: (motion.bearing_deg + 180) % 360,
                speed_cm_yr: motion.speed_cm_yr });
            } else {
              setPlateMotion(plateMotionSelected, null);
            }
            return;
          }
          if (target.closest?.('[data-import-tectonic-example]')) {
            const format = state.terrainImportUpload?.guides?.tectonic?.format || 'boundary-lines';
            if (format === 'painted-lines') {
              // A map picture with one plate edge painted across it in red.
              const canvas = document.createElement('canvas');
              canvas.width = 384; canvas.height = 192;
              const drawing = canvas.getContext('2d');
              drawing.fillStyle = '#5f8cbe';
              drawing.fillRect(0, 0, 384, 192);
              drawing.fillStyle = '#9cb46c';
              drawing.fillRect(60, 40, 260, 110);
              drawing.strokeStyle = '#e02028';
              drawing.lineWidth = 7;
              drawing.beginPath();
              drawing.moveTo(0, 100); drawing.lineTo(150, 90); drawing.lineTo(260, 104); drawing.lineTo(384, 96);
              drawing.stroke();
              const link = document.createElement('a');
              link.href = canvas.toDataURL('image/png');
              link.download = 'tectonic-painted-lines-example.png';
              link.click();
              return;
            }
            const canvas = document.createElement('canvas');
            canvas.width = 192; canvas.height = 96;
            const drawing = canvas.getContext('2d');
            drawing.fillStyle = format === 'plate-colors' ? '#d47755' : '#ffffff';
            drawing.fillRect(0, 0, 192, 96);
            drawing.fillStyle = format === 'plate-colors' ? '#5592c4' : '#000000';
            drawing.fillRect(0, 48, 192, format === 'plate-colors' ? 48 : 1);
            const link = document.createElement('a');
            link.href = canvas.toDataURL('image/png');
            link.download = `tectonic-${format}-example.png`;
            link.click();
            return;
          }
          if (target.closest?.('[data-import-mountain-paint-open]')) {
            mountainPaint.open = true;
            inspectImportSource();
            return;
          }
          const mountainBrush = target.closest?.('[data-import-mountain-brush]');
          if (mountainBrush) {
            mountainPaint.strength = mountainBrush.dataset.importMountainBrush;
            refreshMountainPaint();
            return;
          }
          if (target.closest?.('[data-import-mountain-clear]')) {
            mountainPaint.strokes = [];
            refreshMountainPaint();
            return;
          }
          if (target.closest?.('[data-import-mountain-use]')) {
            useMountainPainting();
            return;
          }
          if (target.closest?.('[data-import-mountain-close]')) {
            mountainPaint.open = false;
            inspectImportSource();
            return;
          }
          const compare = target.closest?.('[data-compare-guide]');
          if (compare) {
            const image = state.terrainImportUpload?.guide_layers?.[compare.dataset.compareGuide]?.comparison_data_url;
            const entry = state.terrainImportUpload?.guides?.[compare.dataset.compareGuide];
            const figure = compare.closest('article').querySelector('figure');
            if (!entry || !figure || !viewer) return;
            trackWork(() => viewer.open({
              mode: 'inspect', name: entry.name,
              sourceDataUrl: image || sourceImageUrl(entry), sourceUploadId: entry.upload_id || '',
              previewDataUrl: figure.querySelector('img').src, guideLegend: figure.querySelector('figcaption').textContent,
            }), {control: compare, working: 'Opening…', notice: false});
            return;
          }
          const chooseGuide = target.closest?.('[data-import-guide-choose]');
          if (chooseGuide) {
            const picker = panel.querySelector?.('[data-import-guide-file]');
            if (picker) {
              picker.dataset.guideKind = chooseGuide.dataset.importGuideChoose;
              picker.accept = cardFor(chooseGuide.dataset.importGuideChoose).accept;
              picker.value = '';
              picker.click?.();
            }
            return;
          }
          const explain = target.closest?.('[data-import-guide-explain]');
          if (explain) {
            const section = panel.querySelector?.(
              `[data-import-guide-how="${explain.dataset.importGuideExplain}"]`);
            if (section) {
              section.open = true;
              section.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
              section.querySelector?.('summary')?.focus?.({ preventScroll: true });
            }
            return;
          }
          const dropGuide = target.closest?.('[data-import-guide-remove]');
          if (dropGuide) {
            removeGuide(dropGuide.dataset.importGuideRemove);
            return;
          }
          const readNames = target.closest?.('[data-import-read-names]');
          if (readNames) {
            readMapNames(readNames);
            return;
          }
          if (target.closest?.('[data-import-review-names]')) {
            reviewMapNames();
            return;
          }
          const show = target.closest?.('[data-import-preview-show]');
          if (show) {
            showPreview(panel, show.dataset.importPreviewShow);
            return;
          }
          if (target.closest?.('[data-import-continue]')) {
            if (state.terrainImportUpload?.interpretation?.confirmed) context.continueToCreate?.();
            return;
          }
          const answer = target.closest?.('[data-import-answer]');
          if (answer) {
            answerQuestion(answer.dataset.importAnswer, answer.dataset.option, panel);
            return;
          }
          // The measurement boxes answer on `change`, not on this click.
          if (target.closest?.('[data-import-measure]')) return;
          if (target.closest?.('[data-import-draw]')) { openCanvas(); return; }
          const trace = target.closest?.('[data-import-trace]');
          if (trace) {
            // The window opens once both images have decoded; the button
            // that asked for it shows the wait.
            trackWork(() => openViewer('trace'),
              { control: trace, working: 'Opening…', notice: false });
            return;
          }
          if (target.closest?.('[data-import-untrace]')) {
            confirmThen({
              eyebrow: 'Existing map',
              title: 'Discard the traced coastline?',
              description: 'Your outlines go and the original upload returns with the coastline CartoVox read from it.',
              confirmLabel: 'Discard trace',
            }, discardTrace);
            return;
          }
          const zoom = target.closest?.('[data-import-zoom]');
          if (zoom) {
            // The two thumbnails show different things and open one window.
            // It opens showing whichever of them was pressed.
            const emphasis = zoom.hasAttribute?.('data-world-placement') ? 'preview' : 'source';
            // A thumbnail dims while the window it opens is prepared; the
            // Zoom button carries a spinner instead.
            trackWork(() => openViewer('inspect', emphasis), zoom.tagName === 'IMG'
              ? { region: zoom, notice: false }
              : { control: zoom, working: 'Opening…', notice: false });
            return;
          }
          const picked = target.closest?.('[data-import-pick-class]');
          if (picked) {
            const popover = picked.closest('[data-import-colour-pick]');
            if (popover) popover.hidden = true;
            if (picked.getAttribute('aria-pressed') !== 'true') {
              setLegendClass(picked.dataset.importPickCluster, picked.dataset.importPickClass,
                picked.dataset.importPickHex, picked.dataset.importPickSea);
              inspectImportSource();
            }
            return;
          }
          if (target.closest?.('[data-import-pick-close]')) {
            const popover = target.closest('[data-import-colour-pick]');
            if (popover) popover.hidden = true;
            return;
          }
          const pickFigure = target.closest?.('[data-import-pick-figure]');
          if (pickFigure) {
            openColourPick(pickFigure, event);
            return;
          }
          if (target.closest?.('[data-import-undo]')) {
            if (undoReading()) inspectImportSource();
            return;
          }
          if (target.closest?.('[data-import-clear-scatter]')) {
            cleanup.despeckle = true;
            cleanup.speck_cells = 256;
            inspectImportSource();
            return;
          }
          const useStyle = target.closest?.('[data-import-style-use]');
          if (useStyle) {
            if (applyImportStyle(useStyle.dataset.importStyleUse)) inspectImportSource();
            return;
          }
          if (target.closest?.('[data-import-swap-sides]')) {
            cleanup.invert = !cleanup.invert;
            inspectImportSource();
            return;
          }
          if (target.closest?.('[data-import-legend-reset]')) {
            cleanup.legend = {};
            if (state.terrainImportUpload?.interpretation) {
              state.terrainImportUpload.interpretation.legend = [];
            }
            inspectImportSource();
            return;
          }
          if (target.closest?.('[data-import-reconfirm]')) {
            // Given again from a later page: the author stays where they are.
            confirmImport(panel.querySelector?.('[data-confirm-import]'), panel);
            return;
          }
          const key = target.closest?.('[data-import-key-download]');
          if (key) {
            trackWork(() => downloadKey(key.dataset.importKeyDownload, key.dataset.keyFormat),
              { control: key, working: 'Preparing…', notice: false });
            return;
          }
          const button = target.closest?.('[data-confirm-import]');
          // Confirming the coastline is its page's answer: the next page.
          if (confirmImport(button, panel)) context.onCoastlineConfirmed?.();
        });
        syncImportGenerateAvailability();
        return true;
      }

      function dispose() {
        exampleVersion += 1;
        removeListeners.splice(0).forEach(remove => remove());
        if (inspectTimer) cancel(inspectTimer);
        if (readingClock) cancel(readingClock);
        readingClock = null;
        inspectTimer = null;
        cleanup.request_id += 1;
        context.globe?.dispose?.();
        initialized = false;
      }

      return Object.freeze({
        answerQuestion,
        guideCount,
        readGuideFile,
        removeGuide,
        loadGuideKeys,
        downloadKey,
        whenSettled,
        get maxSourceBytes() { return maxSourceBytes; },
        loadImportLimits,
        init,
        dispose,
        resetImportCleanup,
        syncImportGenerateAvailability,
        importOperations,
        importLegend,
        inspectImportSource,
        renderImportWorkshop,
        confirmImport,
        readImportFile,
        loadEarthExample,
        clearTerrainImport,
        requestRemoveMap,
        reviewMap,
        scheduleInspection,
        openViewer,
        resumeTraceDraft,
        readMapNames,
        applyTrace,
        applyDrawing,
        applyMosaic,
        readImportFiles,
        readPsdFile,
        choosePsdRole,
        usePsdLayers,
        closePsdLayers,
        restoreUpload,
        discardTrace,
      });
    }

    return { create };
  }));
