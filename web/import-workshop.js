/* CartoVox bring-your-own-map inspection and confirmation lifecycle. */
(function attachAtlasImportWorkshop(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasImportWorkshop = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function importWorkshopModule() {
    'use strict';

    const MAX_SOURCE_BYTES = 24 * 1024 * 1024;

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
      const schedule = context.setTimeout || setTimeout;
      const cancel = context.clearTimeout || clearTimeout;
      const cleanup = {
        kind: 'auto',
        crop_frame: true,
        invert: false,
        remove_ink: false,
        despeckle: true,
        sea_level: null,
        ocean_sensitivity: 0.22,
        complete_world: false,
        completion_fill: 'generated',
        coverage_fraction: 0.68,
        centre_latitude: 0,
        extent_chosen: false,
        request_id: 0,
      };
      const removeListeners = [];
      let initialized = false;
      let inspectTimer = null;
      let maxSourceBytes = MAX_SOURCE_BYTES;
      let maxSourceMegabytes = 24;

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
        cleanup.kind = 'auto';
        cleanup.crop_frame = true;
        cleanup.invert = false;
        cleanup.remove_ink = false;
        cleanup.despeckle = true;
        cleanup.sea_level = null;
        cleanup.ocean_sensitivity = 0.22;
        cleanup.complete_world = false;
        cleanup.completion_fill = 'generated';
        cleanup.coverage_fraction = 0.68;
        cleanup.centre_latitude = 0;
        cleanup.extent_chosen = false;
        cleanup.legend = {};
        cleanup.request_id += 1;
      }

      /* The author's legend: cluster index -> class id. Sent with every
         inspection so the overlay and the shares reflect it, and carried in
         the confirmed interpretation so generation honours it. */
      function importLegend() {
        return Object.entries(cleanup.legend || {})
          .map(([cluster, klass]) => ({ cluster: Number(cluster), class: String(klass) }))
          .filter(row => Number.isInteger(row.cluster) && row.class);
      }

      async function loadImportLimits() {
        try {
          const response = await fetch('/api/import-workshop/limits');
          const data = await response.json();
          if (!response.ok || !Number.isFinite(Number(data.source_bytes))) {
            return false;
          }
          maxSourceBytes = Math.max(
            MAX_SOURCE_BYTES, Number(data.source_bytes));
          maxSourceMegabytes = Math.round(
            Number(data.source_mb) || maxSourceBytes / 1024 / 1024);
          const input = node('terrain-heightfield-file');
          if (input) input.dataset.maxSourceMb = String(maxSourceMegabytes);
          return true;
        } catch (_error) {
          return false;
        }
      }

      function syncImportGenerateAvailability() {
        const button = node('btn-settings-generate');
        const waiting = !!state.terrainImportUpload
          && !state.terrainImportUpload.interpretation?.confirmed;
        for (const control of [button, node('btn-import-generate')]) {
          if (!control) continue;
          control.disabled = waiting || control.classList.contains('is-blocked-by-job');
          control.title = waiting ? 'Confirm the interpreted coastline first' : '';
        }
      }

      function formatLatitude(value) {
        const degrees = Math.round(Number(value) || 0);
        if (!degrees) return 'equator';
        return `${Math.abs(degrees)}°${degrees > 0 ? 'N' : 'S'}`;
      }

      function importOperations() {
        const operations = [];
        if (cleanup.invert) operations.push({ op: 'invert' });
        if (cleanup.remove_ink) operations.push({ op: 'remove_ink' });
        if (cleanup.despeckle) {
          operations.push({ op: 'despeckle', min_cells: 8 });
        }
        return operations;
      }

      function importSourceControls() {
        return `<div class="import-source-actions">
          <span class="import-source-name">${escapeHtml(state.terrainImportUpload?.name || 'Imported map')}</span>
          <button type="button" class="btn btn-ghost btn-sm" data-import-replace>Change map</button>
        </div>`;
      }

      async function inspectImportSource() {
        const panel = node('import-workshop');
        const upload = state.terrainImportUpload;
        if (!panel) return false;
        if (!upload) {
          panel.classList.add('hidden');
          panel.innerHTML = '';
          syncImportGenerateAvailability();
          return false;
        }

        panel.classList.remove('hidden');
        panel.setAttribute?.('aria-busy', 'true');
        const readingStatus = panel.querySelector('.import-uncommitted');
        if (readingStatus) readingStatus.textContent = 'Updating preview…';
        const confirmation = panel.querySelector('[data-confirm-import]');
        if (confirmation) confirmation.disabled = true;
        if (!panel.querySelector('.import-controls')) {
          panel.innerHTML = importSourceControls() + '<div class="import-reading"><span class="spinner"></span>'
            + '<div><h5>Reading your map…</h5><p>Preparing the coastline preview.</p></div></div>';
        }
        upload.interpretation = null;
        syncImportGenerateAvailability();
        const requestId = ++cleanup.request_id;
        try {
          const seaLevel = cleanup.sea_level != null
            ? cleanup.sea_level
            : Number(state.settingsValues?.terrain_sea_level_fraction ?? 0.5);
          const response = await fetch('/api/import-workshop/inspect', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              data_url: upload.data_url,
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
              complete_world: cleanup.extent_chosen ? cleanup.complete_world : null,
              completion_fill: cleanup.completion_fill,
              coverage_fraction: cleanup.coverage_fraction,
              centre_latitude: cleanup.centre_latitude,
              painted_classes: Array.isArray(upload.drawn?.cover?.classes)
                ? upload.drawn.cover.classes.filter(c => typeof c === 'string') : [],
            }),
          });
          const data = await response.json();
          if (!response.ok) {
            throw new Error(data.error || 'could not read that file');
          }
          if (requestId !== cleanup.request_id
              || upload !== state.terrainImportUpload) return false;
          // Whole planet or one region of it: the reader suggests, the
          // author decides, and a decision is never overturned by a redraw.
          upload.world_extent = upload.drawn
            ? { suggested: 'planet', reason: 'Drawn on the blank canvas, which is a whole world that wraps east to west.' }
            : (data.world_extent || null);
          if (!cleanup.extent_chosen && data.world_extent?.suggested) {
            cleanup.complete_world = data.world_extent.suggested === 'region';
          }
          upload.source_data_url = data.source_data_url || '';
          upload.preview_data_url = data.preview_data_url || '';
          upload.placement_data_url = data.placement?.preview_data_url || '';
          upload.land_mask_data_url = data.land_mask_data_url || '';
          upload.interview = data.interview || null;
          // Answers only count for questions this reading still asks.
          cleanup.answers = Object.fromEntries(Object.entries(cleanup.answers || {})
            .filter(([question, option]) => interviewApi?.option(upload.interview, question, option)));
          upload.interpretation = {
            kind: data.using_kind,
            crop_frame: cleanup.crop_frame,
            requested_kind: cleanup.kind,
            sea_level: seaLevel,
            ocean_sensitivity: cleanup.ocean_sensitivity,
            complete_world: cleanup.complete_world,
            completion_fill: cleanup.completion_fill,
            coverage_fraction: cleanup.coverage_fraction,
            centre_latitude: cleanup.centre_latitude,
            operations: importOperations(),
            legend: importLegend(),
            reading: data.reading ? {
              readable: !!data.reading.readable,
              classes: data.reading.classes || {},
              summary: data.reading.summary || '',
            } : null,
            answers: { ...cleanup.answers },
            confirmed: false,
          };
          const controlsScroll = panel.querySelector('.import-controls')?.scrollTop || 0;
          const panelScroll = panel.scrollTop || 0;
          const openSections = Array.from(panel.querySelectorAll?.('details[open]') || [])
            .map(section => section.className);
          renderImportWorkshop(panel, data);
          panel.removeAttribute?.('aria-busy');
          Array.from(panel.querySelectorAll?.('details') || []).forEach(section => {
            if (openSections.includes(section.className)) section.open = true;
          });
          panel.scrollTop = panelScroll;
          const controls = panel.querySelector('.import-controls');
          if (controls) controls.scrollTop = controlsScroll;
          const status = node('terrain-heightfield-status');
          if (status) {
            status.textContent = `${upload.name} · preview ready · not generated yet`;
          }
          syncImportGenerateAvailability();
          return true;
        } catch (error) {
          if (requestId !== cleanup.request_id || upload !== state.terrainImportUpload) return false;
          panel.removeAttribute?.('aria-busy');
          if (!panel.querySelector('.import-controls')) {
            panel.innerHTML = importSourceControls() + '<h5>Reading your map</h5>'
              + `<p class="cell-error">${escapeHtml(error.message)}</p>`;
          }
          const status = node('terrain-heightfield-status');
          if (status) status.textContent = `Could not update the preview: ${error.message}`;
          syncImportGenerateAvailability();
          return false;
        }
      }

      function renderImportWorkshop(panel, data) {
        const upload = state.terrainImportUpload;
        const after = data.after || {};
        const reading = (label, value) =>
          `<div class="cell-reading"><span>${escapeHtml(label)}</span>`
          + `<strong>${escapeHtml(String(value))}</strong></div>`;
        const share = Number(after.land_share || 0);
        const extreme = share < 0.02 || share > 0.95;
        const seaLevel = cleanup.sea_level != null
          ? cleanup.sea_level
          : Number(state.settingsValues?.terrain_sea_level_fraction ?? 0.5);
        const usesOceanPalette = [
          'colour-map', 'hypsometric-map', 'contour-map',
        ].includes(data.using_kind);
        const kindLabels = {
          'colour-map': 'Finished colour / political map',
          'land-water': 'Simple land and water mask',
          heightfield: 'Grayscale elevation heightmap',
          'elevation-metres': 'Numeric elevation in metres',
          'transparent-mask': 'Transparent land silhouette',
          'hypsometric-map': 'Hypsometric / physical relief map',
          'contour-map': 'Scanned contour / topographic map',
        };
        panel.innerHTML = `
          <div class="import-workshop-head">
            <div><span class="eyebrow">Before any simulation</span>
              <h5>Check what CartoVox will use</h5></div>
            <span class="import-uncommitted">Not generated</span>
          </div>
          ${importSourceControls()}
          ${data.source?.frame ? `<label class="import-frame-choice">
            <input type="checkbox" data-import-crop-frame ${cleanup.crop_frame ? 'checked' : ''}>
            <span>Use detected map area <small>Exclude the surrounding border. Uncheck to use the full image.</small></span>
          </label>` : ''}
          <div class="import-generation-actions" aria-label="Generate from this coastline">
            <div class="import-generation-copy">
              <strong>Your coastline → a simulated world</strong>
              <p class="side-note import-confirm-note">Confirm the preview, then generate with your current Create settings. The questions below are optional.</p>
            </div>
            <div class="import-generation-buttons">
              <button type="button" class="btn btn-ghost" data-confirm-import>Use this coastline</button>
              <button type="button" class="btn btn-primary" id="btn-import-generate" data-import-generate disabled>Generate world</button>
              <button type="button" class="btn btn-ghost btn-sm" data-import-continue disabled>Change generation settings</button>
            </div>
          </div>
          <div class="import-review-layout">
          <div class="import-visuals">
          <div class="import-preview-pair">
            <figure><img data-import-original data-import-zoom alt="${
              upload?.drawn ? 'Your drawing' : 'The uploaded map'}" title="Zoom in"><figcaption>${
              state.terrainImportTrace ? 'Uploaded map (under your trace)'
                : upload?.drawn ? (cleanup.kind === 'land-water' ? 'Your coastline drawing' : 'Your drawing (heights as grey)') : 'Uploaded map'}</figcaption></figure>
            <figure><img src="${data.placement?.preview_data_url || data.preview_data_url || ''}" alt="Coastline positioned on the world" data-world-placement><figcaption>${cleanup.complete_world ? 'Your map within the world' : 'Interpreted whole-world coastline'}</figcaption></figure>
          </div>
          ${data.placement ? `<p class="import-placement-summary" data-import-world-share>
            Imported land: <strong>${(data.placement.imported_land_fraction * 100).toFixed(2)}% of the planet</strong>.
            ${cleanup.complete_world && cleanup.completion_fill === 'generated'
              ? 'Purple shows the area CartoVox will generate. Its additional land is not included in this percentage.'
              : 'Blue shows ocean.'}
            ${cleanup.complete_world ? 'Reduce map width to make the world larger around your coastline.' : ''}
          </p>` : ''}
          ${upload?.drawn
            ? `<p class="import-trace-note"><strong>Drawn on the blank canvas</strong> · ${
              upload.drawn.strokes} stroke${upload.drawn.strokes === 1 ? '' : 's'}${
              upload.drawn.starter_seed !== null && upload.drawn.starter_seed !== undefined
                ? ` over starter seed ${upload.drawn.starter_seed}` : ''}${
              upload.drawn.rivers?.length
                ? ` · ${upload.drawn.rivers.length} hand-drawn river${upload.drawn.rivers.length === 1 ? '' : 's'}` : ''}${
              upload.drawn.labels?.length
                ? ` · ${upload.drawn.labels.length} label${upload.drawn.labels.length === 1 ? '' : 's'}` : ''}.
              ${upload.drawn.rivers?.length || upload.drawn.labels?.length
                ? '<em>Drawn rivers are carved valleys the hydrology follows where it can; the finished world reports how much of each it kept. Labels return as an overlay on the map.</em> '
                : ''}
              ${upload.drawn.restored
                ? '<em>Carried by a world recipe; the canvas it was drawn on is not here.</em>'
                : '<button type="button" class="text-btn" data-import-draw>Edit the drawing</button>'}</p>`
            : ''}
          ${state.terrainImportTrace
            ? `<p class="import-trace-note"><strong>Hand-traced coastline in use</strong> · ${
              state.terrainImportTrace.counts.land} land, ${
              state.terrainImportTrace.counts.water} water outline${
              state.terrainImportTrace.counts.water === 1 ? '' : 's'}.
              <button type="button" class="text-btn" data-import-trace>Edit trace</button>
              <button type="button" class="text-btn" data-import-untrace>Discard trace</button></p>`
            : ''}
          <div class="import-preview-actions">
            <button type="button" class="btn btn-ghost btn-sm" data-import-zoom>Zoom &amp; inspect</button>
            ${upload?.drawn
              ? (upload.drawn.restored ? ''
                : '<button type="button" class="btn btn-ghost btn-sm" data-import-draw>Back to the canvas</button>')
              : `<button type="button" class="btn btn-ghost btn-sm" data-import-trace>${
                state.terrainImportTrace ? 'Edit the trace' : 'Trace the coastline yourself'}</button>`}
          </div>
          ${renderReading(data.reading)}
          </div>
          <div class="import-controls" role="region" aria-label="Coastline options" tabindex="0">
          ${upload?.drawn ? `<label class="composer-field"><span>Terrain inside your coastline</span>
            <select data-import-relief>
              <option value="land-water" ${cleanup.kind === 'land-water' ? 'selected' : ''}>Generate mountains, valleys and sea depths</option>
              <option value="heightfield" ${cleanup.kind !== 'land-water' ? 'selected' : ''}>Keep my elevations</option>
            </select>
            <small>Generated relief keeps your land and water outline. Keep elevations preserves the heights you sculpted.</small>
          </label>` : `<label class="composer-field import-kind"><span>How should CartoVox read it?</span>
            <select data-import-kind>
              <option value="auto" ${cleanup.kind === 'auto' ? 'selected' : ''}>Auto-detect (recommended)</option>
              <option value="colour-map" ${cleanup.kind === 'colour-map' ? 'selected' : ''}>Finished colour / political map</option>
              <option value="land-water" ${cleanup.kind === 'land-water' ? 'selected' : ''}>Simple land and water mask</option>
              <option value="heightfield" ${cleanup.kind === 'heightfield' ? 'selected' : ''}>Grayscale elevation heightmap</option>
              <option value="transparent-mask" ${cleanup.kind === 'transparent-mask' ? 'selected' : ''}>Transparent land silhouette</option>
              <option value="hypsometric-map" ${cleanup.kind === 'hypsometric-map' ? 'selected' : ''}>Hypsometric / physical relief map</option>
              <option value="contour-map" ${cleanup.kind === 'contour-map' ? 'selected' : ''}>Scanned contour / topographic map (coastline)</option>
            </select>
          </label>`}
          ${upload?.drawn
            ? reading('read as', cleanup.kind === 'land-water' ? 'Your coastline with generated relief' : 'Your drawing, heights as grey, sea level 0.50')
            : reading('detected as', `${
              kindLabels[data.detected?.kind] || data.detected?.kind || 'Unknown map type'} (suggested reading)`)}
          ${upload?.drawn ? '' : `<p class="side-note">${escapeHtml(data.detected?.reason || '')}</p>`}
          ${reading('land within source image', `${(share * 100).toFixed(1)}%`)}
          ${reading('separate landmasses', after.landmasses ?? '—')}
          ${extreme ? `<p class="workshop-warn">Almost all of this file reads as
              ${share > 0.5 ? 'land' : 'water'}. Check the sea level, and whether the
              image needs inverting.</p>` : ''}
          <p class="workshop-boundary"><strong>Kept:</strong> the coastline shown above${
            ['heightfield', 'elevation-metres', 'hypsometric-map']
              .includes(data.using_kind) ? ' and supplied or inferred heights' : ''}${
            data.reading?.readable ? ', and the classes read from its colours' : ''}.
            <strong>Simulated:</strong> ${['heightfield', 'elevation-metres', 'hypsometric-map']
              .includes(data.using_kind) ? '' : 'terrain relief, '}climate, rivers, lakes, biomes,
            settlements, realms, names and lore${
            data.reading?.readable ? ', steered toward the classes you confirm' : ''}. Text, borders, roads and icons in a
            picture are not imported as editable data.</p>
          <fieldset class="import-world-extent" data-import-extent-field>
            <legend>What does this map show?</legend>
            <label class="import-extent-choice ${cleanup.complete_world ? 'is-selected' : ''}">
              <input type="radio" name="import-extent" value="region" data-import-extent
                ${cleanup.complete_world ? 'checked' : ''}>
              <span class="import-extent-copy"><strong>A region of a larger planet</strong>
                <em>Resize your map within the world and choose what surrounds it.</em></span>
            </label>
            <label class="import-extent-choice ${cleanup.complete_world ? '' : 'is-selected'}">
              <input type="radio" name="import-extent" value="planet" data-import-extent
                ${cleanup.complete_world ? '' : 'checked'}>
              <span class="import-extent-copy"><strong>The whole planet</strong>
                <em>The sheet wraps the globe: its left and right edges meet, its top and bottom are the poles.</em></span>
            </label>
            ${data.world_extent?.reason
              ? `<p class="side-note import-extent-reason">${escapeHtml(data.world_extent.reason)}</p>` : ''}
            <div class="import-extent-placement ${cleanup.complete_world ? '' : 'hidden'}"
                 data-import-coverage-field>
              <label class="composer-field">
                <span>Map width in the world · <b data-import-coverage-label>${
                  Math.round(cleanup.coverage_fraction * 100)}%</b> of the world</span>
                <input type="range" min="0.05" max="0.90" step="0.01"
                       data-import-coverage value="${cleanup.coverage_fraction}">
              </label>
              <label class="composer-field"><span>Outside your map</span>
                <select data-import-fill>
                  <option value="generated" ${cleanup.completion_fill === 'generated' ? 'selected' : ''}>Generate more continents and oceans</option>
                  <option value="ocean" ${cleanup.completion_fill === 'ocean' ? 'selected' : ''}>Ocean only</option>
                </select>
              </label>
              <label class="composer-field">
                <span>Centre latitude · <b data-import-latitude-label>${
                  formatLatitude(cleanup.centre_latitude)}</b></span>
                <input type="range" min="-60" max="60" step="1"
                       data-import-latitude value="${cleanup.centre_latitude}">
                <small>Where the map sits between the equator and the poles: a temperate north at 45°N, a tropical realm near 0°.</small>
              </label>
              <small>The confirmed coastline is protected. Surrounding terrain joins it through a gradual transition. Very small islands can disappear when the map is shrunk below the simulation's resolution.</small>
            </div>
          </fieldset>
          ${interviewApi ? interviewApi.render(upload?.interview, cleanup.answers, { open: true }) : ''}
          ${(data.applied || []).length
            ? `<p class="side-note">Applied: ${data.applied.map(step =>
              escapeHtml(step.op)).join(', ')}.</p>` : ''}
          <details class="import-corrections"><summary>Adjust coastline detection</summary>
          <h5>Correct the reading</h5>
          <label class="switch"><input type="checkbox" data-import-op="invert"
            ${cleanup.invert ? 'checked' : ''}>
            <span class="switch-text"><strong>Invert</strong>
              <em>If your land came out as sea.</em></span></label>
          <label class="switch"><input type="checkbox" data-import-op="despeckle"
            ${cleanup.despeckle ? 'checked' : ''}>
            <span class="switch-text"><strong>Remove small artifacts</strong>
              <em>Drop stray marks and pinholes, while keeping major islands.</em></span></label>
          ${usesOceanPalette
            ? `<label class="composer-field"><span>Ocean colour tolerance · ${
              Math.round(cleanup.ocean_sensitivity * 100)}%</span>
                <input type="range" min="0.08" max="0.45" step="0.01"
                       data-import-ocean value="${cleanup.ocean_sensitivity}">
                <small>Raise this if coastal water is missing; lower it if coloured land becomes sea.</small></label>`
            : `<label class="composer-field"><span>Sea level · ${
              Math.round(seaLevel * 100)}%</span>
                <input type="range" min="0.05" max="0.95" step="0.01"
                       data-import-sea value="${seaLevel}"></label>`}
          </details>
          <details class="import-guidance"><summary>Which files work best?</summary>
            <ul>
              <li><strong>Finished colour maps:</strong> CartoVox follows the dominant ocean around the edges and ignores most labels, borders and decorative relief.</li>
              <li><strong>Land/water masks:</strong> use one clear land colour and one clear water colour.</li>
              <li><strong>Heightmaps:</strong> grayscale only, with dark low ground and bright high ground.</li>
              <li><strong>GeoJSON:</strong> longitude/latitude land polygons; holes become lakes. Points and lines do not define terrain.</li>
              <li><strong>STL / OBJ:</strong> terrain with Z up in metres and sea level at zero. Rotate or rescale other meshes first; materials are not imported.</li>
              <li>Use an edge-to-edge world map near a 2:1 ratio. Crop legends, frames and blank margins first.</li>
            </ul>
          </details>
          </div>
          </div>`;
        const original = panel.querySelector('[data-import-original]');
        if (original && upload) {
          const source = state.terrainImportOriginal?.source_data_url
            || state.terrainImportOriginal?.data_url || upload.source_data_url || upload.data_url;
          original.src = /^data:image\//i.test(source) ? source : (upload.preview_data_url || '');
        }
      }

      const CLASS_LABELS = {
        water: 'Water', ice: 'Ice and snow', mountains: 'Mountains', forest: 'Forest',
        grassland: 'Grassland and farmland', desert: 'Desert and steppe',
        wetland: 'Wetland and marsh', tundra: 'Tundra and cold steppe',
        unknown: 'Plain land (no class)',
      };

      /* What the colours mean, one row per palette cluster, each with the
         class CartoVox guessed and a select to correct it. */
      function renderReading(reading) {
        if (!reading) return '';
        if (!reading.readable && !(reading.clusters || []).length) {
          return `<div class="import-reading-block"><h5>What the colours mean</h5>
            <p class="side-note">${escapeHtml(reading.reason || reading.summary || '')}</p></div>`;
        }
        const upload = state.terrainImportUpload;
        const overlayOn = cleanup.show_reading !== false;
        const rows = (reading.clusters || []).filter(row => row.share >= 0.002).slice(0, 18);
        const options = klass => Object.entries(CLASS_LABELS).map(([id, label]) =>
          `<option value="${id}" ${id === klass ? 'selected' : ''}>${escapeHtml(label)}</option>`).join('');
        const legendRows = rows.map(row => `
          <div class="import-legend-row ${row.from_legend ? 'is-set' : ''}" data-import-legend-row="${row.cluster}">
            <span class="import-legend-swatch" style="background:${escapeHtml(row.hex)}"></span>
            <span class="import-legend-share">${(row.share * 100).toFixed(1)}%</span>
            <select data-import-class="${row.cluster}" aria-label="Class for colour ${escapeHtml(row.hex)}">${options(row.class)}</select>
            <span class="import-legend-why" title="${escapeHtml(row.reason)}">${
              row.from_legend ? 'you' : `${Math.round(row.confidence * 100)}%`}</span>
          </div>`).join('');
        const classChips = Object.entries(reading.classes || {})
          .filter(([id, share]) => id !== 'water' && id !== 'unknown' && share >= 0.005)
          .sort((a, b) => b[1] - a[1])
          .map(([id, share]) => `<span class="import-class-chip" data-class="${id}">${
            escapeHtml(CLASS_LABELS[id] || id)} · ${(share * 100).toFixed(0)}%</span>`).join('');
        return `
          <div class="import-reading-block">
            <div class="import-reading-head">
              <h5>What the colours mean</h5>
              <label class="switch import-reading-toggle"><input type="checkbox" data-import-show-reading ${overlayOn ? 'checked' : ''}>
                <span class="switch-track"><span class="switch-thumb"></span></span>
                <span class="switch-text"><strong>Show on the map</strong></span></label>
            </div>
            <div class="import-reading-figure">
              <img src="${escapeHtml(upload?.data_url || '')}" alt="">
              <img class="import-reading-overlay ${overlayOn ? '' : 'hidden'}" data-import-reading-overlay
                   src="${reading.overlay_data_url || ''}" alt="Classes CartoVox read from the colours">
            </div>
            <p class="import-reading-summary">${escapeHtml(reading.summary || '')}
              ${reading.readable ? '' : ' <em>Fewer than two land classes: correct the legend below if the map does carry them.</em>'}</p>
            <div class="import-class-chips">${classChips}</div>
            <details class="import-legend" data-import-legend ${cleanup.legend_open || rows.some(row => row.from_legend) ? 'open' : ''}>
              <summary><strong>Legend</strong><span class="side-note" data-keep-note>${rows.length} colours · correct any guess</span></summary>
              <p class="side-note">Each row is one colour in your map. CartoVox guessed its meaning from hue and lightness; pick the right class where it is wrong. Your choices travel with the import.</p>
              <div class="import-legend-rows">${legendRows}</div>
              <button type="button" class="text-btn" data-import-legend-reset>Reset to CartoVox's guesses</button>
            </details>
          </div>`;
      }

      function traceBaseName(name) {
        return String(name || 'source-map').replace(/\.[^.]+$/, '');
      }

      function openViewer(mode) {
        const upload = state.terrainImportUpload;
        if (!viewer || !upload) return false;
        const original = state.terrainImportOriginal || upload;
        return viewer.open({
          mode,
          name: original.name || upload.name,
          sourceDataUrl: original.source_data_url || (/^data:image\//i.test(original.data_url) ? original.data_url
            : (original.preview_data_url || upload.preview_data_url || '')),
          previewDataUrl: mode === 'trace' ? '' : (upload.preview_data_url || ''),
          // The coastline CartoVox read from the original upload, for Auto trace.
          landMaskDataUrl: original.land_mask_data_url || upload.land_mask_data_url || '',
          polygons: state.terrainImportTrace?.polygons || [],
          onTrace: applyTrace,
        });
      }

      function applyTrace(result) {
        const upload = state.terrainImportUpload;
        if (!upload || !result?.data_url || !result.counts?.land) return false;
        if (!state.terrainImportOriginal) {
          state.terrainImportOriginal = {
            name: upload.name, size: upload.size, data_url: upload.data_url,
            source_data_url: upload.source_data_url || '',
            land_mask_data_url: upload.land_mask_data_url || '',
          };
        }
        state.terrainImportTrace = {
          polygons: result.polygons, width: result.width, height: result.height,
          counts: result.counts, land_share: result.land_share,
        };
        upload.name = `${traceBaseName(state.terrainImportOriginal.name)}-traced.png`;
        upload.size = result.data_url.length;
        upload.data_url = result.data_url;
        upload.traced = {
          land_outlines: result.counts.land, water_outlines: result.counts.water,
          width: result.width, height: result.height,
          source: state.terrainImportOriginal.name,
        };
        upload.interpretation = null;
        cleanup.kind = 'land-water';
        cleanup.invert = false;
        cleanup.despeckle = false;
        cleanup.request_id += 1;
        const status = node('terrain-heightfield-status');
        if (status) status.textContent = `${upload.name} · reading your traced coastline…`;
        updateOverrideCount();
        inspectImportSource();
        return true;
      }

      async function resumeTraceDraft(draft) {
        const opened = await viewer.open({ mode: 'trace', name: draft.name,
          sourceDataUrl: draft.source_data_url, landMaskDataUrl: draft.land_mask_data_url,
          draft, onTrace: applyTrace });
        if (!opened) return false;
        resetImportCleanup();
        state.terrainImportOriginal = null;
        state.terrainImportTrace = null;
        state.terrainImportUpload = { name: draft.name, size: draft.source_data_url.length,
          data_url: draft.source_data_url, land_mask_data_url: draft.land_mask_data_url,
          interpretation: null };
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
            // without knowing the canvas size.
            rivers: (Array.isArray(result.rivers) ? result.rivers : []).slice(0, 64)
              .map(river => ({
                points: (river.geo || river.points || []).slice(0, 500)
                  .map(point => [Number(point[0]), Number(point[1])])
                  .filter(point => Number.isFinite(point[0]) && Number.isFinite(point[1])),
              }))
              .filter(river => river.points.length >= 2),
            labels: (Array.isArray(result.labels) ? result.labels : []).slice(0, 200)
              .map(label => ({
                text: String(label.text || '').trim().slice(0, 80),
                kind: String(label.kind || 'place'),
                lat: Number(label.lat), lon: Number(label.lon),
              }))
              .filter(label => label.text && Number.isFinite(label.lat)
                && Number.isFinite(label.lon)),
            // Borders, cities and roads travel the same way; the painted
            // cover travels as a small class raster beside the heightfield.
            realms: (Array.isArray(result.realms) ? result.realms : []).slice(0, 24)
              .map(realm => ({
                name: String(realm.name || '').trim().slice(0, 80),
                colour: String(realm.colour || ''),
                points: (realm.geo || []).slice(0, 400)
                  .map(point => [Number(point[0]), Number(point[1])])
                  .filter(point => Number.isFinite(point[0]) && Number.isFinite(point[1])),
              }))
              .filter(realm => realm.name && realm.points.length >= 3),
            cities: (Array.isArray(result.cities) ? result.cities : []).slice(0, 160)
              .map(city => ({
                name: String(city.name || '').trim().slice(0, 80),
                kind: String(city.kind || 'town'),
                realm: String(city.realm || '').trim().slice(0, 80),
                lat: Number(city.lat), lon: Number(city.lon),
              }))
              .filter(city => city.name && Number.isFinite(city.lat) && Number.isFinite(city.lon)),
            roads: (Array.isArray(result.roads) ? result.roads : []).slice(0, 64)
              .map(road => ({
                points: (road.geo || []).slice(0, 500)
                  .map(point => [Number(point[0]), Number(point[1])])
                  .filter(point => Number.isFinite(point[0]) && Number.isFinite(point[1])),
              }))
              .filter(road => road.points.length >= 2),
            cover: result.cover && typeof result.cover.data_url === 'string'
              ? { data_url: result.cover.data_url, classes: result.cover.classes || [] } : null,
          },
        };
        const coastOnly = result.tools?.includes('detect-coast')
          && Number(result.highest || 0) <= 0.581
          && !result.tools.some(tool => ['raise', 'lower', 'smooth', 'flatten', 'range', 'river'].includes(tool));
        cleanup.kind = coastOnly ? 'land-water' : 'heightfield';
        cleanup.complete_world = coastOnly;
        cleanup.sea_level = 0.5;
        cleanup.despeckle = false;
        cleanup.invert = false;
        const status = node('terrain-heightfield-status');
        if (status) status.textContent = 'Your drawing · reading the coastline…';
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
      function restoreUpload(upload) {
        if (!upload?.data_url) return false;
        const interpretation = upload.interpretation || {};
        resetImportCleanup();
        state.terrainImportOriginal = null;
        state.terrainImportTrace = null;
        state.terrainImportUpload = {
          name: String(upload.name || 'recipe-foundation.png'),
          size: Number(upload.size) || upload.data_url.length,
          data_url: upload.data_url,
          interpretation: null,
        };
        if (upload.drawn && typeof upload.drawn === 'object') {
          state.terrainImportUpload.drawn = { ...upload.drawn, restored: true };
        }
        if (upload.traced && typeof upload.traced === 'object') {
          state.terrainImportUpload.traced = { ...upload.traced };
        }
        cleanup.kind = interpretation.requested_kind || interpretation.kind || 'auto';
        cleanup.crop_frame = interpretation.crop_frame !== false;
        cleanup.sea_level = Number.isFinite(Number(interpretation.sea_level))
          ? Number(interpretation.sea_level) : null;
        cleanup.ocean_sensitivity = Number.isFinite(Number(interpretation.ocean_sensitivity))
          ? Number(interpretation.ocean_sensitivity) : 0.22;
        cleanup.complete_world = Boolean(interpretation.complete_world);
        cleanup.completion_fill = interpretation.completion_fill === 'ocean' ? 'ocean' : 'generated';
        cleanup.coverage_fraction = Number.isFinite(Number(interpretation.coverage_fraction))
          ? Number(interpretation.coverage_fraction) : 0.68;
        cleanup.centre_latitude = Number.isFinite(Number(interpretation.centre_latitude))
          ? Number(interpretation.centre_latitude) : 0;
        cleanup.extent_chosen = true;
        const operations = new Set((interpretation.operations || [])
          .map(step => String(step?.op || '')));
        cleanup.invert = operations.has('invert');
        cleanup.remove_ink = operations.has('remove_ink');
        cleanup.despeckle = operations.has('despeckle');
        cleanup.legend = {};
        (Array.isArray(interpretation.legend) ? interpretation.legend : []).forEach(row => {
          if (Number.isInteger(Number(row?.cluster)) && row?.class) {
            cleanup.legend[String(row.cluster)] = String(row.class);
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
        const status = node('terrain-heightfield-status');
        if (status) {
          status.textContent = `${state.terrainImportUpload.name} · from a world recipe · reading the coastline…`;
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
        upload.data_url = original.data_url;
        delete upload.traced;
        upload.interpretation = null;
        state.terrainImportOriginal = null;
        state.terrainImportTrace = null;
        cleanup.kind = 'auto';
        cleanup.despeckle = true;
        cleanup.request_id += 1;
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
        if (summary) summary.textContent = interviewApi.summary(upload.interview, cleanup.answers);
        updateOverrideCount();
        return written;
      }

      function confirmImport(button, panel = node('import-workshop')) {
        if (!button || !state.terrainImportUpload?.interpretation) return false;
        state.terrainImportUpload.interpretation.confirmed = true;
        button.textContent = state.terrainImportUpload.interpretation.reading?.readable
          ? 'Coastline and legend confirmed' : 'Coastline confirmed';
        button.disabled = true;
        const next = panel?.querySelector('[data-import-continue]');
        if (next) next.disabled = false;
        const readiness = panel?.querySelector('.import-uncommitted');
        if (readiness) readiness.textContent = 'Ready to generate';
        const note = panel?.querySelector('.import-confirm-note');
        if (note) {
          note.textContent = 'Ready. Generate world uses this interpreted coastline and your current Create settings.';
        }
        const status = node('terrain-heightfield-status');
        if (status) {
          status.textContent = `${state.terrainImportUpload.name} · coastline confirmed`;
        }
        syncImportGenerateAvailability();
        updateOverrideCount();
        return true;
      }

      function readImportFile(file) {
        if (!file) return false;
        const input = node('terrain-heightfield-file');
        const status = node('terrain-heightfield-status');
        const clearButton = node('btn-clear-heightfield');
        if (file.size > maxSourceBytes) {
          if (status) {
            status.textContent = `That file is larger than the current ${
              maxSourceMegabytes} MB limit.`;
          }
          if (input) input.value = '';
          return false;
        }
        if (!FileReaderClass) {
          if (status) status.textContent = 'The browser could not read that image.';
          return false;
        }
        const reader = new FileReaderClass();
        reader.onload = () => {
          resetImportCleanup();
          state.terrainImportOriginal = null;
          state.terrainImportTrace = null;
          state.terrainImportUpload = {
            name: file.name,
            size: file.size,
            data_url: reader.result,
            interpretation: null,
          };
          if (status) {
            status.textContent = `${file.name} · ${
              (file.size / 1024 / 1024).toFixed(1)} MB · reading the coastline…`;
          }
          clearButton?.classList.remove('hidden');
          // A new source starts a fresh review; only adjustments to the same
          // source preserve the previous preview and open controls.
          const panel = node('import-workshop');
          if (panel) panel.innerHTML = '';
          updateOverrideCount();
          inspectImportSource();
        };
        reader.onerror = () => {
          if (status) status.textContent = 'The browser could not read that image.';
        };
        reader.readAsDataURL(file);
        return true;
      }

      /* Ask before throwing work away. Without a dialog to ask through (a
         headless test), the action simply runs. */
      function confirmThen(options, action) {
        const ask = context.requestConfirmation
          || (typeof globalThis !== 'undefined' ? globalThis.requestConfirmation : null);
        if (typeof ask !== 'function') { action(); return; }
        Promise.resolve(ask(options)).then((ok) => { if (ok) action(); });
      }

      function clearTerrainImport() {
        state.terrainImportUpload = null;
        state.terrainImportOriginal = null;
        state.terrainImportTrace = null;
        resetImportCleanup();
        const input = node('terrain-heightfield-file');
        const status = node('terrain-heightfield-status');
        const button = node('btn-clear-heightfield');
        if (input) input.value = '';
        if (status) status.textContent = 'Generated terrain will be used.';
        button?.classList.add('hidden');
        const panel = node('import-workshop');
        if (panel) {
          panel.classList.add('hidden');
          panel.innerHTML = '';
        }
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
        listen(input, 'change', () => readImportFile(input.files?.[0]));
        listen(node('btn-clear-heightfield'), 'click', () => {
          const upload = state.terrainImportUpload;
          if (!upload) return;
          confirmThen({
            eyebrow: 'Existing map',
            title: 'Remove the imported map?',
            description: `${upload.name || 'The map'}, its reading${state.terrainImportTrace ? ' and your traced coastline' : ''} leave the Create sheet. Generated terrain is used instead. Choose the file again to bring it back.`,
            confirmLabel: 'Remove map',
          }, clearTerrainImport);
        });
        listen(node('btn-draw-world'), 'click', () => openCanvas());
        ['dragenter', 'dragover'].forEach(name => listen(drop, name, event => {
          event.preventDefault();
          drop.classList.add('dropping');
        }));
        ['dragleave', 'drop'].forEach(name => listen(drop, name, event => {
          event.preventDefault();
          drop.classList.remove('dropping');
        }));
        listen(drop, 'drop', event => readImportFile(
          event.dataTransfer?.files?.[0]));
        listen(panel, 'change', event => {
          if (event.target.dataset.importCropFrame !== undefined) {
            cleanup.crop_frame = !!event.target.checked;
            inspectImportSource();
            return;
          }
          if (event.target.dataset.importRelief !== undefined) {
            cleanup.kind = event.target.value === 'land-water' ? 'land-water' : 'heightfield';
            inspectImportSource();
            return;
          }
          if (event.target.dataset.importFill !== undefined) {
            cleanup.completion_fill = event.target.value === 'ocean' ? 'ocean' : 'generated';
            inspectImportSource();
            return;
          }
          if (event.target.dataset.importCoverage !== undefined || event.target.dataset.importLatitude !== undefined) {
            if (event.target.dataset.importCoverage !== undefined) cleanup.coverage_fraction = Number(event.target.value);
            else cleanup.centre_latitude = Number(event.target.value);
            cleanup.extent_chosen = true;
            inspectImportSource();
            return;
          }
          if (event.target.dataset.importExtent !== undefined) {
            cleanup.complete_world = event.target.value === 'region';
            cleanup.extent_chosen = true;
            if (state.terrainImportUpload?.interpretation) {
              state.terrainImportUpload.interpretation.complete_world =
                cleanup.complete_world;
            }
            panel.querySelector?.('[data-import-coverage-field]')?.classList
              .toggle('hidden', !cleanup.complete_world);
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
          if (event.target.dataset.importClass !== undefined) {
            cleanup.legend = { ...(cleanup.legend || {}),
              [event.target.dataset.importClass]: event.target.value };
            if (state.terrainImportUpload?.interpretation) {
              state.terrainImportUpload.interpretation.legend = importLegend();
            }
            scheduleInspection();
            return;
          }
          if (event.target.dataset.importShowReading !== undefined) {
            cleanup.show_reading = !!event.target.checked;
            panel.querySelector?.('[data-import-reading-overlay]')?.classList
              .toggle('hidden', !cleanup.show_reading);
            return;
          }
          const operation = event.target.dataset.importOp;
          if (operation) {
            cleanup[operation] = event.target.checked;
            inspectImportSource();
          }
        });
        listen(panel, 'input', event => {
          if (event.target.dataset.importSea !== undefined) {
            cleanup.sea_level = Number(event.target.value);
          } else if (event.target.dataset.importOcean !== undefined) {
            cleanup.ocean_sensitivity = Number(event.target.value);
          } else if (event.target.dataset.importLatitude !== undefined) {
            cleanup.centre_latitude = Number(event.target.value) || 0;
            cleanup.extent_chosen = true;
            if (state.terrainImportUpload?.interpretation) {
              state.terrainImportUpload.interpretation.confirmed = false;
              state.terrainImportUpload.interpretation.centre_latitude =
                cleanup.centre_latitude;
            }
            const label = panel.querySelector?.('[data-import-latitude-label]');
            if (label) label.textContent = formatLatitude(cleanup.centre_latitude);
            syncImportGenerateAvailability();
            return;
          } else if (event.target.dataset.importCoverage !== undefined) {
            cleanup.coverage_fraction = Number(event.target.value);
            if (state.terrainImportUpload?.interpretation) {
              state.terrainImportUpload.interpretation.confirmed = false;
              state.terrainImportUpload.interpretation.coverage_fraction =
                cleanup.coverage_fraction;
            }
            const label = panel.querySelector?.('[data-import-coverage-label]');
            if (label) {
              label.textContent = `${Math.round(
                cleanup.coverage_fraction * 100)}%`;
            }
            syncImportGenerateAvailability();
            return;
          } else return;
          scheduleInspection();
        });
        listen(panel, 'toggle', event => {
          if (event.target?.dataset?.importLegend !== undefined) {
            cleanup.legend_open = !!event.target.open;
          }
        }, true);
        listen(panel, 'click', event => {
          const target = event.target;
          if (target.closest?.('[data-import-replace]')) {
            // Reset only the picker, so reselecting the same file works and
            // cancelling leaves the current map and its confirmation intact.
            input.value = '';
            input.click?.();
            return;
          }
          if (target.closest?.('[data-import-generate]')) {
            if (state.terrainImportUpload?.interpretation?.confirmed
                && !node('btn-import-generate')?.disabled) context.generateWorld?.();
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
          if (target.closest?.('[data-import-draw]')) { openCanvas(); return; }
          if (target.closest?.('[data-import-trace]')) { openViewer('trace'); return; }
          if (target.closest?.('[data-import-untrace]')) {
            confirmThen({
              eyebrow: 'Existing map',
              title: 'Discard the traced coastline?',
              description: 'Your outlines go and the original upload returns with the coastline CartoVox read from it.',
              confirmLabel: 'Discard trace',
            }, discardTrace);
            return;
          }
          if (target.closest?.('[data-import-zoom]')) { openViewer('inspect'); return; }
          if (target.closest?.('[data-import-legend-reset]')) {
            cleanup.legend = {};
            if (state.terrainImportUpload?.interpretation) {
              state.terrainImportUpload.interpretation.legend = [];
            }
            inspectImportSource();
            return;
          }
          const button = target.closest?.('[data-confirm-import]');
          confirmImport(button, panel);
        });
        syncImportGenerateAvailability();
        return true;
      }

      function dispose() {
        removeListeners.splice(0).forEach(remove => remove());
        if (inspectTimer) cancel(inspectTimer);
        inspectTimer = null;
        cleanup.request_id += 1;
        initialized = false;
      }

      return Object.freeze({
        answerQuestion,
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
        clearTerrainImport,
        scheduleInspection,
        openViewer,
        resumeTraceDraft,
        applyTrace,
        applyDrawing,
        restoreUpload,
        discardTrace,
      });
    }

    return { create };
  }));
