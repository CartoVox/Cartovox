/*
 * Atlas illustrated-plate browser.
 *
 * The renderer and saved atlas source remain server-owned. This controller
 * owns plate/catalog presentation, deferred drawing actions, zoom, and the
 * cartographer reading-desk interactions in the browser.
 */
(function attachAtlasPlateBrowser(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPlateBrowser = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function atlasPlateBrowserModule() {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  function create(context = {}) {
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\|[a-z][a-z0-9-]*$/, '').replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const doc = context.document || {};
    const win = context.window || {};
    const state = context.state || {};
    const elements = context.elements || {};
    const request = context.fetch;
    const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
    const pollGenerationLogs = context.pollGenerationLogs || (() => {});
    const presentJob = context.presentJob || (() => {});
    const setGenerationCancellationAvailable =
      context.setGenerationCancellationAvailable || (() => {});
    const refreshWorldData = context.refreshWorldData || (async () => {});
    const loadMapCatalog = context.loadMapCatalog || (async () => {});
    const renderLoreOverlay = context.renderLoreOverlay || (() => {});
    const saveLoreOverlayChoices = context.saveLoreOverlayChoices || (() => {});
    const switchTab = context.switchTab || (() => {});
    const selectMapView = context.selectMapView || (() => {});
    const logError = context.logError || (() => {});
    // A list that is being read says so instead of holding the last world's
    // sheets. Guarded: the unit tests run this module without a window.
    const trackWork = (task, options) => Helpers.trackWork(task, options, doc);
    const ownedListeners = [];
    const renderListeners = [];
    const atlasView = { zoom: 0, naturalW: 0, naturalH: 0, posterUrl: '' };
    let initialized = false;
    let loadVersion = 0;
    let labelRefreshWorld = null;
    let pendingLabelRefresh = null;
    let rectangleWorld = null,rectangleFirst = null;
    // What the rectangle drawn on the World map is for: the generate form's
    // region, or a new plate (atlas-plate-editor.js).
    let rectangleTarget = 'form';
    function syncSubjectControls() {
      const subject = doc.getElementById('atlas-generate-subject')?.value || 'hearths';
      const regional = doc.getElementById('atlas-generate-regions')?.checked;
      const frame = doc.getElementById('atlas-generate-region-frame');
      const outline = doc.getElementById('atlas-generate-region-outline');
      if (frame) frame.disabled = !regional || subject === 'realms' || subject === 'rectangle';
      if (outline) outline.disabled = !regional || subject === 'rectangle';
      const fields = doc.getElementById('atlas-rectangle-fields');
      if (fields) {
        fields.hidden = !regional || subject !== 'rectangle';
        fields.disabled = fields.hidden;
      }
    }
    /* A flat or disc world's world sheet is the sheet itself
       (world/flat_atlas.py, world/disc_worlds.py): no projection, so a
       stretched rectangle (or both) would only draw it twice, and a world
       shape would say a projection the sheet cannot have. Those choices go
       while one is open and come back after. */
    function syncFlatWorldFormats() {
      const format = doc.getElementById('atlas-generate-world-format');
      const projection = doc.getElementById('atlas-generate-projection-field');
      if (!format) return;
      const sheet = Boolean(doc.body?.classList?.contains('flat-world-open')
        || doc.body?.classList?.contains('disc-world-open'));
      if (projection) projection.hidden = sheet;
      for (const option of format.options || []) {
        if (option.value === 'projected') continue;
        option.hidden = sheet;
        option.disabled = sheet;
      }
      if (sheet && format.value !== 'projected') {
        format.dataset.beforeFlat = format.value;
        format.value = 'projected';
      } else if (!sheet && format.dataset.beforeFlat) {
        format.value = format.dataset.beforeFlat;
        delete format.dataset.beforeFlat;
      }
    }
    function rectangleHint(message = '') {
      state.atlasRectangleHint = message;
      doc.getElementById('map-viewport')?.classList?.toggle('is-selecting-atlas', Boolean(state.atlasRectangleArmed));
      const readout = elements.mapMouseCoords || doc.getElementById('map-mouse-coords');
      if (readout) {
        readout.dataset.i18n = message || 'Hover for coordinates';
        readout.textContent = message ? t(message) : context.defaultMapMouseHint?.() || t('Hover for coordinates');
      }
    }
    function rectangleButton(label = 'Atlas plate frame') {
      const button=doc.getElementById('btn-atlas-rectangle');
      button?.setAttribute('aria-pressed',String(Boolean(state.atlasRectangleArmed)));
      if (button) {
        button.dataset.i18n = label;
        button.textContent = t(label);
      }
    }
    let draftFrame, frameControls, opposite;
    function paintRectangle(event) {
      if (!draftFrame || !rectangleFirst || opposite) return;
      const box = draftFrame.parentElement.getBoundingClientRect();
      const {screenX:x, screenY:y} = rectangleFirst;
      const {clientX:x2, clientY:y2} = event;
      Object.assign(draftFrame.style,{
        left: Math.min(x,x2) - box.left + 'px', top:Math.min(y,y2) - box.top + 'px',
        width:Math.abs(x2-x) + 'px', height:Math.abs(y2-y) + 'px',
      });
    }
    function clearFrame() {
      if (draftFrame) draftFrame.parentElement?.removeEventListener('pointermove', paintRectangle);
      draftFrame?.remove();
      frameControls?.remove();
      draftFrame = frameControls = opposite = null;
    }
    function beginFrame(point) {
      const host = doc.getElementById('map-viewport');
      if (!host?.append || !Number.isFinite(point.screenX)) return;
      draftFrame = doc.createElement('div');
      draftFrame.className = 'atlas-frame-outline';
      frameControls = doc.createElement('div');
      frameControls.className = 'atlas-frame-actions';
      const count = doc.createElement('span');
      count.textContent = '1 / 2';
      const undo = doc.createElement('button');
      undo.type = 'button';
      undo.textContent = t('Undo last point');
      const finish = doc.createElement('button');
      finish.type = 'button';
      finish.textContent = t('Finish');
      finish.disabled = true;
      undo.onclick = () => {
        if (opposite) {
          opposite = null;
          finish.disabled = true;
          count.textContent = '1 / 2';
          rectangleHint('Atlas: choose opposite corner · Esc cancels');
        } else {
          rectangleFirst = null;
          clearFrame();
          rectangleButton('Choose first atlas corner');
          rectangleHint('Atlas: choose first corner · Esc cancels');
        }
      };
      finish.onclick = () => { if (opposite) rectanglePoint(opposite,true); };
      frameControls.append(count,undo,finish);
      host.append(draftFrame,frameControls);
      host.addEventListener('pointermove', paintRectangle);
    }
    function cancelRectangle(){
      clearFrame();
      const active = state.atlasRectangleArmed;
      state.atlasRectangleArmed=false;rectangleFirst=null;rectangleWorld=null;rectangleTarget='form';
      if (active) {
        win.AtlasContinentMaps?.instance?.setToolLayer('atlas-frame', null);
        rectangleButton();
        rectangleHint();
      }
    }

    function armRectangle(target = 'form') {
      if (!state.activeWorldId) return;
      if (state.atlasRectangleArmed) { cancelRectangle(); return; }
      context.prepareRectangle?.();
      rectangleTarget = target === 'plate' ? 'plate' : 'form';
      rectangleWorld=state.activeWorldId;rectangleFirst=null;
      const maps = win.AtlasContinentMaps?.instance;
      if (maps?.isOpen()) {
        maps.setToolLayer('atlas-frame', { onPlace: (lat, lon) => rectanglePoint({ lat, lon }) });
      }
      state.atlasRectangleArmed=true;
      state.regionLensArmed=false;state.mapMeasureEnabled=false;state.climateExplainArmed=false;
      rectangleButton('Choose first atlas corner');
      if (!maps?.isOpen()) {
        switchTab('studio');
        selectMapView('relief');
      }
      rectangleHint('Atlas: choose first corner · Esc cancels');
    }

    function rectanglePoint(point, confirmed = false) {
      if (!state.atlasRectangleArmed || rectangleWorld!==state.activeWorldId) {cancelRectangle();return;}
      if(!rectangleFirst){
        rectangleFirst=point;
        beginFrame(point);
        rectangleButton('Choose opposite atlas corner');
        rectangleHint('Atlas: choose opposite corner · Esc cancels');
        return;
      }
      const south=Math.min(rectangleFirst.lat,point.lat),north=Math.max(rectangleFirst.lat,point.lat);
      let west=Math.min(rectangleFirst.lon,point.lon),east=Math.max(rectangleFirst.lon,point.lon);
      if(east-west>180)[west,east]=[east,west];
      if (north.toFixed(4) === south.toFixed(4) || east.toFixed(4) === west.toFixed(4)) {
        rectangleHint('The region needs width and height.');
        return;
      }
      if (frameControls && !confirmed) {
        opposite = null;
        paintRectangle({clientX:point.screenX, clientY:point.screenY});
        opposite = point;
        rectangleHint('Preview plate');
        frameControls.firstElementChild.textContent = '2 / 2 · ' +
          [south,west,north,east].map(n => n.toFixed(1) + '°').join(' ');
        frameControls.lastElementChild.disabled = false;
        frameControls.lastElementChild.focus({preventScroll:true});
        return;
      }
      if (rectangleTarget === 'plate') {
        cancelRectangle();
        switchTab('atlas');
        const Event = doc.defaultView?.CustomEvent;
        if (typeof Event === 'function') {
          doc.dispatchEvent(new Event('atlas-plate-rectangle', { detail: { south, north, west, east } }));
        }
        return;
      }
      for(const [key,value] of Object.entries({south,north,west,east}))doc.getElementById('atlas-region-'+key).value=value.toFixed(4);
      cancelRectangle();
      doc.getElementById('atlas-generate-subject').value='rectangle';
      doc.getElementById('atlas-rectangle-fields').hidden=false;
      doc.getElementById('atlas-generate-regions').checked=true;
      doc.getElementById('atlas-generate-world').checked=false;
      doc.getElementById('atlas-generate-continents').checked=false;
      syncSubjectControls();
      const form=doc.getElementById('atlas-generate-form');form.closest('details').open=true;
      showGenerationCost();
      switchTab('atlas');form.scrollIntoView({block:'center'});
      doc.getElementById('atlas-region-title').focus();
    }

    function listen(target, type, handler, options, bucket = ownedListeners) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, handler, options);
      bucket.push({ target, type, handler, options });
    }

    function removeListeners(bucket) {
      while (bucket.length) {
        const listener = bucket.pop();
        listener.target.removeEventListener?.(
          listener.type, listener.handler, listener.options);
      }
    }

    function listenForRender(target, type, handler, options) {
      const worldId = state.activeWorldId;
      listen(target, type, event => {
        if (state.activeWorldId === worldId) handler(event);
      }, options, renderListeners);
    }

    /* A sheet the gallery asked to see. Read without spending it while the
       plate list is rendering; spent by whichever list finds it. */
    function takePendingPlate(worldId) {
      const pending = state.pendingAtlasPlate;
      if (!pending || pending.worldId !== worldId) return null;
      return pending.url || null;
    }

    function renderMissingAtlasVariantCard(plates) {
      const sheets = new Map();
      // City plans are single sheets by design; only atlas plates pair a
      // named sheet with a clean lettering base.
      (plates || []).filter(plate => plate.kind !== 'city').forEach(plate => {
        const source = plate.source_file || String(plate.file || '')
          .replace(/-unlabelled\.(png|webp)$/i, '.$1');
        if (!sheets.has(source)) sheets.set(source, new Set());
        sheets.get(source).add(plate.variant || 'named');
      });
      const missing = Array.from(sheets.values()).filter(
        variants => variants.has('named') && !variants.has('unlabelled')).length;
      if (!missing) return '';
      return `<div class="atlas-deferred-card atlas-variant-card">
        <strong>${escapeHtml(missing === 1 ? t('1 plate has no clean lettering base') : t('{count} plates have no clean lettering base', { count: missing }))}</strong>
        <p data-i18n="Drawn from the saved atlas; the world is not re-run.">Drawn from the saved atlas; the world is not re-run.</p>
        <button type="button" class="btn btn-ghost btn-sm"
                id="btn-create-missing-unlabelled" data-i18n="Create missing no-label versions">Create missing no-label versions</button>
      </div>`;
    }

    // The reason world/atlas_freshness.py gives a sheet nobody has drawn yet.
    const NOT_DRAWN_REASON = 'This requested sheet has not been drawn.';

    function renderAtlasFreshnessCard(freshness, unlabelled = null) {
      const missing = [freshness, unlabelled].flatMap((report, index) =>
        (report?.plates || []).filter(row => row.status === 'not_drawn')
          .map(row => ({ ...row, lettering: index ? t('No labels') : t('Labelled') })));
      // A sheet that was simply never drawn says so once for the card; only
      // a sheet with its own reason (a missing file, a memory limit) says it
      // on its row. Twenty rows repeating one sentence read as twenty faults.
      const plain = row => !row.reason || row.reason === NOT_DRAWN_REASON;
      // A count and what to do about it; the sheets' names are folded
      // away (a Quick world's list ran to two dozen lines), and a sheet
      // with a reason of its own opens the list so the reason is read.
      const missingCard = missing.length ? `<div class="atlas-deferred-card atlas-missing-card">
        <strong>${escapeHtml(missing.length === 1 ? t('1 sheet version not drawn') : t('{count} sheet versions not drawn', { count: missing.length }))}</strong>
        ${missing.some(plain) ? `<p data-i18n="Framed from the saved world and waiting to be drawn.">Framed from the saved world and waiting to be drawn.</p>` : ''}
        <button type="button" id="atlas-show-generation" class="btn btn-ghost btn-sm" data-i18n="Choose sheets to draw">Choose sheets to draw</button>
        <details class="atlas-missing-sheets" ${missing.every(plain) ? '' : 'open'}>
          <summary data-i18n="Which sheets">Which sheets</summary>
          <ul class="atlas-deferred-list">${missing.map(row => `<li>
            <strong>${escapeHtml(row.title || row.file)} · ${escapeHtml(row.lettering)} · ${escapeHtml(t('Not generated'))}</strong>
            ${plain(row) ? '' : `<span>${escapeHtml(t(row.reason))}</span>`}</li>`).join('')}</ul>
        </details>
      </div>` : '';
      if (!freshness || !['older', 'unknown'].includes(freshness.status)) return missingCard;
      return `<div class="atlas-deferred-card" role="status">
        <strong>${escapeHtml(freshness.status === 'older' ? t('Atlas labels need refreshing') : t('Saved atlas labels need checking'))}</strong>
        <p>${escapeHtml(freshness.message ? t(freshness.message) : t('Refresh these sheets from the saved world.'))}</p>
        ${freshness.can_refresh ? `<button type="button" class="btn btn-primary btn-sm"
          id="btn-refresh-atlas-labels" data-tip="Refresh these sheets from the saved world." data-i18n="Refresh atlas labels">Refresh atlas labels</button>` :
          '<p data-i18n="Rebuild this world once to enable atlas refreshing.">Rebuild this world once to enable atlas refreshing.</p>'}
      </div>` + missingCard;
    }

    /* One drawn sheet per capital and seat. A world that predates them, or
       one drawn without them, can have them drawn from its saved fields. */
    function renderCityPlansCard(cityPlans) {
      if (!cityPlans || !cityPlans.available || cityPlans.count > 0) return '';
      return `
        <div class="atlas-deferred-card">
          <strong data-i18n="City plans">City plans</strong>
          <p data-i18n="A plan for every capital and seat; the world is not changed.">A plan for every capital and seat; the world is not changed.</p>
          <div class="atlas-deferred-actions">
            <button type="button" class="btn btn-primary btn-sm" data-tip="Draw city plans from the saved settlement data of this world." id="btn-render-city-plans" data-i18n="Draw city plans">Draw city plans</button>
          </div>
        </div>`;
    }

    function renderAtlasDeferredCard(render, authorRegions = 0) {
      const deferred = render?.deferred || [];
      if (!deferred.length) return '';
      const availableLater = Boolean(render?.available_later);
      const outOfMemory = deferred.filter(plate => plate.deferred_reason);
      const memory = render.memory || null;
      const plural = deferred.length === 1 ? '' : 's';
      const savedLabelOutput = String(render?.selection?.label_output || 'both');
      const labelOutput = ['named', 'unlabelled', 'both'].includes(savedLabelOutput)
        ? savedLabelOutput : 'both';
      // Offered while regional plates are waiting, so a choice here never
      // redraws regional sheets that are already finished. The world records
      // only the framing that differs from the default.
      const hasRegionPlates = deferred.some(plate => plate.kind === 'region');
      const regionFrame = render?.selection?.region_frame === 'close' ? 'close' : 'whole';
      const regionOutline = render?.selection?.region_outline !== false;
      const customSubject = ['realms', 'rectangle'].includes(render?.selection?.region_plates);
      const rectangleSubject = render?.selection?.region_plates === 'rectangle';

      const budget = memory && memory.peak_gb != null ? `
        <p class="side-note">${escapeHtml(memory.total_bytes
          ? t('Largest remaining sheet needs about {peak} GB · this machine has {free} GB free of {total} GB.', {
            peak: String(memory.peak_gb), free: decimalText((memory.available_bytes / 1e9).toFixed(1)), total: decimalText((memory.total_bytes / 1e9).toFixed(1)) })
          : t('Largest remaining sheet needs about {peak} GB.', { peak: String(memory.peak_gb) }))}</p>` : '';

      const why = availableLater ? `
        <p data-i18n="Drawn from the saved world; the simulation is not re-run.">Drawn from the saved world; the simulation is not re-run.</p>`
        : outOfMemory.length ? `
        <p>${escapeHtml(t('{count} ran out of memory at publication size; the world itself is saved.', { count: outOfMemory.length }))}</p>
        <ul class="atlas-deferred-list">${outOfMemory.slice(0, 6).map(plate =>
          `<li><strong>${escapeHtml(plate.title || plate.file || t('plate'))}</strong>
               <span>${escapeHtml(plate.deferred_reason || '')}</span></li>`).join('')}
        </ul>` : `
        <p data-i18n="Continues from the saved simulation.">Continues from the saved simulation.</p>`;

      const buttons = availableLater ? `
        <button type="button" class="btn btn-primary btn-sm" id="btn-render-deferred-atlas" data-i18n="Create publication atlas">Create publication atlas</button>
        <button type="button" class="btn btn-ghost btn-sm" id="btn-render-deferred-atlas-draft" data-i18n="Create draft plates">Create draft plates</button>`
        : outOfMemory.length ? `
        <button type="button" class="btn btn-primary btn-sm" id="btn-render-deferred-atlas-draft" data-i18n="Render at draft quality">Render at draft quality</button>
        <button type="button" class="btn btn-ghost btn-sm" id="btn-render-deferred-atlas" data-i18n="Try again at full size">Try again at full size</button>` : `
        <button type="button" class="btn btn-primary btn-sm" id="btn-render-deferred-atlas" data-i18n="Render remaining plates">Render remaining plates</button>
        <button type="button" class="btn btn-ghost btn-sm" id="btn-render-deferred-atlas-draft" data-i18n="Draft quality">Draft quality</button>`;

      return `
        <div class="atlas-deferred-card">
          <strong>${escapeHtml(availableLater ? t('Publication atlas not created yet')
            : plural ? t('{count} plates deferred', { count: deferred.length }) : t('1 plate deferred'))}</strong>
          ${why}
          ${budget}
          <label class="atlas-deferred-lettering" for="deferred-atlas-label-output">
            <span data-i18n="Atlas lettering">Atlas lettering</span>
            <select id="deferred-atlas-label-output">
              <option value="named" ${labelOutput === 'named' ? 'selected' : ''} data-i18n="Labelled only">Labelled only</option>
              <option value="unlabelled" ${labelOutput === 'unlabelled' ? 'selected' : ''} data-i18n="No labels">No labels</option>
              <option value="both" ${labelOutput === 'both' ? 'selected' : ''} data-i18n="Both versions">Both versions</option>
            </select>
            <small data-i18n="Both versions is recommended.">Both versions is recommended.</small>
            <small data-i18n="Names and lore stay in the project even when plate labels are omitted.">Names and lore stay in the project even when plate labels are omitted.</small>
          </label>
          ${authorRegions > 0 && !customSubject && render?.selection?.include_regions !== false ? `
          <label class="atlas-deferred-lettering" for="deferred-atlas-follow-regions">
            <span><input type="checkbox" id="deferred-atlas-follow-regions"
              ${render?.selection?.region_plates === 'mine' ? 'checked' : ''}>
              ${escapeHtml(t('Plates follow my regions'))}</span>
            <small>${escapeHtml(t('Frame one plate per drawn realm or working map ({count} {count|one:plate|other:plates} in all). This replaces the plates for founding cities.', { count: Number(authorRegions) }))}</small>
          </label>` : ''}
          ${hasRegionPlates ? `
          <label class="atlas-deferred-lettering" for="deferred-atlas-region-frame"
                 data-tip="Fit each regional plate to all of its region, or keep the closer view around its capital">
            <span data-i18n="Region frame">Region frame</span>
            <select id="deferred-atlas-region-frame" ${customSubject ? 'disabled' : ''}>
              <option value="whole" ${regionFrame === 'whole' ? 'selected' : ''} data-i18n="Whole region">Whole region</option>
              <option value="close" ${regionFrame === 'close' ? 'selected' : ''} data-i18n="Around capital">Around capital</option>
            </select>
          </label>
          <label class="atlas-deferred-lettering" for="deferred-atlas-region-outline"
                 data-tip="Outline each regional plate's own region and fade the land beyond it">
            <span data-i18n="Region border">Region border</span>
            <select id="deferred-atlas-region-outline" ${rectangleSubject ? 'disabled' : ''}>
              <option value="drawn" ${regionOutline ? 'selected' : ''} data-i18n="Drawn">Drawn</option>
              <option value="none" ${regionOutline ? '' : 'selected'} data-i18n="None">None</option>
            </select>
          </label>` : ''}
          ${render.on_demand ? `
            <label class="atlas-deferred-lettering" for="deferred-atlas-plate">
              <span>${escapeHtml(t('Atlas plate'))}</span>
              <select id="deferred-atlas-plate"
                      data-tip="${escapeHtml(t('Choose one saved frame to draw without waiting for the other plates.'))}">${deferred.map(plate =>
                `<option value="${escapeHtml(plate.file)}">${escapeHtml(plate.title || plate.file)}</option>`).join('')}</select>
            </label>
            <button type="button" class="btn btn-primary btn-sm" id="btn-open-deferred-plate"
              data-tip="${escapeHtml(t('Draw this plate at its saved size and open it in the reader.'))}">${escapeHtml(t('Open one plate'))}</button>` : ''}
          <div class="btn-row">${buttons}</div>
        </div>`;
    }

    /* --- the sheet selector -------------------------------------------- */
    /* The Atlas leads with its sheets. They are grouped by scale, can be
       narrowed to one scale or found by name, and every sheet is shown in
       the one lettering chosen beside the plate (Labeled / No labels). */
    const SHEET_ORDER = ['world', 'continent', 'region', 'city'];
    const SHEET_HEADING = Object.freeze({
      world: 'The world', continent: 'Continents', region: 'Regions', city: 'City plans',
    });
    const SHEET_FILTER = Object.freeze({
      world: 'World', continent: 'Continents', region: 'Regions', city: 'Cities',
    });
    /* What the badge beside the plate's title says, never the record key. */
    const KIND_LABEL = Object.freeze({
      world: 'World', continent: 'Continent', region: 'Region', city: 'City plan',
      style: 'Map style', relief: 'World map', 'cartographer pack': 'Reading desk',
    });
    /* Past this many sheets a name search earns its place. */
    const SEARCH_FROM = 12;
    const sheetView = { worldId: null, kind: 'all', query: '', review: false, lettering: 'named', sheets: [], current: null, canRefresh: false, railRefresh: false };
    /* What the reader opened themselves on this world: a sheet's source or a
       style's address. A list read again (the atlas finishing, say) keeps it
       on screen rather than jumping back to the lead sheet. */
    let readerChoice = { worldId: null, sheet: null, style: null };
    /* Before its plates are drawn the Atlas shows the whole world: in one of
       its map styles, the closest to an atlas plate first, or else as the
       World map draws it. */
    const LEAD_STYLES = ['tolkien', 'nautical', 'modern', 'imhof'];
    const REVIEW_STATUS = ['older', 'unknown'];
    const FRESHNESS_LABEL = { older: 'Needs redraw', unknown: 'Needs redraw', current: 'Current' };

    function sheetFreshness(sheet) {
      return sheet.kind === 'city' ? null : sheetPlate(sheet)?.freshness;
    }

    function needsReview(sheet) {
      return REVIEW_STATUS.includes(sheetFreshness(sheet)?.status);
    }

    function sheetBadgeHtml(sheet) {
      const freshness = sheetFreshness(sheet);
      if (!FRESHNESS_LABEL[freshness?.status]) return '';
      return `<small class="atlas-sheet-badge" data-freshness="${freshness.status}" title="${escapeHtml(freshness.reason ? t(freshness.reason) : '')}">${escapeHtml(t(FRESHNESS_LABEL[freshness.status]))}</small>`;
    }

    let sheetCosts;
    function showGenerationCost() {
      const note = doc.getElementById('atlas-generate-cost');
      if (!note) return;
      const field = key => doc.getElementById('atlas-generate-' + key);
      const copies = field('lettering').value === 'both' ? 2 : 1;
      const world = field('world').checked ? (field('world-format').value === 'both' ? 2 : 1) : 0;
      const unit = sheetCosts?.[field('quality').value];
      note.textContent = '';
      if (!unit) return;
      const continents = field('continents').checked ? sheetCosts.continents : 0;
      const regions = !field('regions').checked ? 0 : field('subject').value === 'rectangle' ? 1 : sheetCosts.regions;
      const seconds = world * unit.world + continents * unit.continents + regions * unit.regions;
      const time = seconds < 60 ? t('{count} s', {count: Math.ceil(seconds)}) : t('{count} min', {count: Math.ceil(seconds / 60)});
      if (seconds) note.textContent = t('Up to {count} {count|one:image|other:images} · about {time} on the reference computer.',
        {count: copies * (world + continents + regions), time});
    }

    function showSheetStatus(sheet) {
      const notice = doc.getElementById?.('atlas-sheet-status');
      const text = doc.getElementById?.('atlas-sheet-status-text');
      const refresh = doc.getElementById?.('atlas-sheet-refresh');
      const freshness = sheet && sheetFreshness(sheet);
      const status = FRESHNESS_LABEL[freshness?.status];
      for (const id of ['atlas-print-state', 'atlas-export-state']) {
        const label = doc.getElementById?.(id);
        if (label) label.textContent = status ? t(status) : sheet ? t('Current') : '';
      }
      const redraw = doc.getElementById?.('atlas-sheet-redraw');
      if (redraw) redraw.hidden = !sheetView.canRefresh || !sheet?.source || !needsReview(sheet);
      if (notice) {
        notice.hidden = !status;
        notice.dataset.freshness = freshness?.status || '';
      }
      if (text) text.textContent = status
        ? `${sheetPlate(sheet).variant === 'unlabelled' ? t('No labels') : t('Labelled')} · ${t(status)}. ${freshness.reason ? t(freshness.reason) : ''}` : '';
      if (refresh) {
        // Refresh atlas labels has one place: the rail's card offers it for
        // every labelled sheet when it shows, so the strip offers only the
        // no-label refresh then (renderAtlasFreshnessCard).
        const labelled = sheet && sheetPlate(sheet).variant !== 'unlabelled';
        refresh.hidden = !sheetView.canRefresh || !sheet || !needsReview(sheet)
          || Boolean(labelled && sheetView.railRefresh);
        refresh.textContent = sheet && sheetPlate(sheet).variant === 'unlabelled'
          ? t('Refresh no-label sheets') : t('Refresh atlas labels');
      }
    }

    function buildSheets(plates) {
      const sheets = [];
      const bySource = new Map();
      (plates || []).forEach(plate => {
        const kind = SHEET_ORDER.includes(plate.kind) ? plate.kind : 'region';
        const source = plate.source_file || String(plate.file || '')
          .replace(/-unlabelled\.(png|webp)$/i, '.$1');
        let sheet = bySource.get(source);
        if (!sheet) {
          sheet = {
            source,
            title: String(plate.title || source)
              .replace(/ — (?:named|labeled|no labels)$/i, ''),
            kind,
            variants: {},
          };
          bySource.set(source, sheet);
          sheets.push(sheet);
        }
        sheet.variants[plate.variant === 'unlabelled' ? 'unlabelled' : 'named'] = plate;
      });
      return sheets;
    }

    /* The variant a sheet shows: the chosen lettering when it has it. */
    function sheetPlate(sheet, lettering = sheetView.lettering) {
      return sheet.variants[lettering] || sheet.variants.named || sheet.variants.unlabelled;
    }

    function sheetMatches(sheet) {
      if (sheetView.kind !== 'all' && sheet.kind !== sheetView.kind) return false;
      if (sheetView.review && !needsReview(sheet)) return false;
      const query = sheetView.query.trim().toLowerCase();
      return !query || sheet.title.toLowerCase().includes(query);
    }

    /* The sheet the Atlas opens on: the most important one it has -- the
       world, then a continent, a region, and a town's plan last. It used to
       be whichever came first, so a Quick world opened on a city plan. */
    function leadSheet() {
      const shown = sheetView.sheets.filter(sheetMatches);
      const pool = shown.length ? shown : sheetView.sheets;
      for (const kind of SHEET_ORDER) {
        const sheet = pool.find(row => row.kind === kind);
        if (sheet) return sheet;
      }
      return null;
    }

    function sheetCardHtml(sheet) {
      const plate = sheetPlate(sheet);
      const both = Boolean(sheet.variants.named && sheet.variants.unlabelled);
      return `
        <div class="atlas-sheet-card" data-atlas-sheet="${escapeHtml(sheet.source)}" data-atlas-kind="${escapeHtml(sheet.kind)}">
          <button type="button" class="atlas-thumb" data-url="${escapeHtml(plate.url)}" data-title="${escapeHtml(plate.title)}" data-kind="${escapeHtml(sheet.kind)}" data-tip="Open this sheet in the atlas reader." data-atlas-sheet-open="${escapeHtml(sheet.source)}">
            <img src="${escapeHtml(plate.preview_url || plate.url)}" alt="" loading="lazy">
            <span>${escapeHtml(sheet.title)}</span>
            ${both || sheet.kind === 'city' ? '' : `<em>${escapeHtml(sheet.variants.unlabelled ? t('No labels only') : t('Labelled only'))}</em>`}
            <span class="atlas-sheet-review-badge">${sheetBadgeHtml(sheet)}</span>
          </button>
        </div>`;
    }

    function renderSheetBar() {
      const bar = doc.getElementById?.('atlas-sheet-bar');
      const kinds = doc.getElementById?.('atlas-sheet-kinds');
      const searchLabel = doc.getElementById?.('atlas-sheet-search-label');
      const search = doc.getElementById?.('atlas-sheet-search');
      const review = doc.getElementById?.('atlas-sheet-review');
      if (!bar || !kinds) return;
      const sheets = sheetView.sheets;
      const counts = {};
      sheets.forEach(sheet => { counts[sheet.kind] = (counts[sheet.kind] || 0) + 1; });
      const present = SHEET_ORDER.filter(kind => counts[kind]);
      if (present.length < 2 || (sheetView.kind !== 'all' && !counts[sheetView.kind])) sheetView.kind = 'all';
      // A single scale needs no selector; the bar only appears when it helps.
      const reviews = sheets.filter(needsReview).length;
      if (!reviews) sheetView.review = false;
      bar.hidden = present.length < 2 && sheets.length <= SEARCH_FROM && !reviews;
      if (review) {
        review.hidden = !reviews;
        review.textContent = t('Needs review · {count}', { count: reviews });
        review.title = t('Show sheets needing review in the displayed lettering');
        review.setAttribute('aria-pressed', String(sheetView.review));
      }
      kinds.hidden = present.length < 2;
      kinds.innerHTML = present.length < 2 ? '' : [['all', t('All'), sheets.length],
        ...present.map(kind => [kind, t(SHEET_FILTER[kind]), counts[kind]])]
        .map(([kind, label, count]) => `<button type="button" data-atlas-sheet-kind="${kind}"
            aria-pressed="${sheetView.kind === kind}">${escapeHtml(label)} <span>${count}</span></button>`).join('');
      if (searchLabel) searchLabel.hidden = sheets.length <= SEARCH_FROM;
      if (search && search.value !== sheetView.query) search.value = sheetView.query;
    }

    /* Filtering hides what does not match; it never reorders what does. */
    function applySheetFilter() {
      const list = doc.getElementById?.('atlas-plate-list');
      if (!list) return;
      let shown = 0;
      list.querySelectorAll('.atlas-sheet-card').forEach(card => {
        const sheet = sheetView.sheets.find(row => row.source === card.dataset.atlasSheet);
        const match = Boolean(sheet && sheetMatches(sheet));
        card.hidden = !match;
        if (match) shown += 1;
      });
      list.querySelectorAll('.thumb-group[data-atlas-group]').forEach(heading => {
        const kind = heading.dataset.atlasGroup;
        heading.hidden = !sheetView.sheets.some(sheet => sheet.kind === kind && sheetMatches(sheet));
      });
      const none = list.querySelector('[data-atlas-sheet-none]');
      if (none) none.hidden = shown > 0;
      doc.querySelectorAll?.('[data-atlas-sheet-kind]').forEach(button => {
        button.setAttribute('aria-pressed', String(button.dataset.atlasSheetKind === sheetView.kind));
      });
    }

    function syncLetteringControl() {
      const sheet = sheetView.current
        && sheetView.sheets.find(row => row.source === sheetView.current);
      const both = Boolean(sheet?.variants.named && sheet?.variants.unlabelled);
      const shown = sheet ? (sheetPlate(sheet).variant === 'unlabelled' ? 'unlabelled' : 'named') : sheetView.lettering;
      // Each button says why it waits, as the group does: the stock
      // "required inputs" sentence named neither the plate nor its lettering.
      const reason = both ? ''
        : sheet ? t('This sheet was drawn in one lettering only.')
          : t('Choose a plate to change its lettering.');
      const states = globalThis.AtlasInteractionState;
      doc.querySelectorAll?.('[data-atlas-lettering]').forEach(button => {
        if (states?.setDisabled) states.setDisabled(button, !both, reason);
        else button.disabled = !both;
        button.setAttribute('aria-pressed', String(button.dataset.atlasLettering === shown));
      });
      const group = doc.getElementById?.('atlas-lettering');
      if (group) group.title = reason;
    }

    let plateRequest = 0;
    function showSheet(source) {
      const sheet = sheetView.sheets.find(row => row.source === source);
      if (!sheet) return;
      const plate = sheetPlate(sheet);
      const list = doc.getElementById?.('atlas-plate-list');
      const thumb = list && Array.from(list.querySelectorAll('[data-atlas-sheet-open]'))
        .find(button => button.dataset.atlasSheetOpen === source);
      sheetView.current = source;
      const worldId = state.activeWorldId;
      const request = ++plateRequest;
      const commit = () => {
        if (request !== plateRequest || state.activeWorldId !== worldId) return;
        showAtlasPlate(plate.url, sheet.title, sheet.kind, thumb || null, { keepSheet: true, sketchKey: sheet.source });
        syncLetteringControl();
        showSheetStatus(sheet);
      };
      // Do not replace a readable plate (including its zoom or download)
      // with a broken image. A later choice always wins a slow race.
      const image = doc.getElementById('atlas-plate-img');
      if (image?.naturalWidth && win?.Image && atlasView.worldId === state.activeWorldId
          && image.getAttribute('src') !== plate.url) {
        const probe = new win.Image();
        probe.onload = commit;
        probe.onerror = () => {
          if (request !== plateRequest || state.activeWorldId !== worldId) return;
          const text = doc.getElementById('atlas-sheet-status-text');
          if (text) {
            text.parentElement.hidden = false;
            text.textContent = t('Could not load plates.');
          }
          context.announceInteraction?.('failed', t('Could not load plates.'));
        };
        probe.src = plate.url;
      } else commit();
    }

    function setLettering(lettering) {
      sheetView.lettering = lettering === 'unlabelled' ? 'unlabelled' : 'named';
      const list = doc.getElementById?.('atlas-plate-list');
      list?.querySelectorAll('[data-atlas-sheet-open]').forEach(button => {
        const sheet = sheetView.sheets.find(row => row.source === button.dataset.atlasSheetOpen);
        if (!sheet) return;
        const plate = sheetPlate(sheet);
        button.dataset.url = plate.url;
        button.dataset.title = plate.title;
        const image = button.querySelector('img');
        if (image) image.src = plate.preview_url || plate.url;
        const badge = button.querySelector('.atlas-sheet-review-badge');
        if (badge) badge.innerHTML = sheetBadgeHtml(sheet);
      });
      renderSheetBar();
      applySheetFilter();
      if (sheetView.current) showSheet(sheetView.current);
      else syncLetteringControl();
    }

    /* A region world's own atlas (world/region_atlas.py): the whole region,
       each of its divisions and each major town's surroundings. It leads the
       Atlas for a region world (`lead`), and is hidden for any other. */
    const REGION_GROUPS = Object.freeze([
      ['region', 'The region'], ['division', 'Its divisions'], ['town', 'Its towns'],
    ]);
    function listenToRegionList(list, worldId, language) {
      listenForRender(list, 'click', event => {
        const button = event.target?.closest?.('[data-region-plate]');
        if (button) showAtlasPlate(button.dataset.url, button.dataset.title, 'region', button);
      });
      // Another language letters the plates again: read them in it.
      listenForRender(win, 'atlas:interface-language-changed', () => {
        if ((win.__atlasInterfaceLanguage?.language?.() || 'en') !== language) loadRegionPlates(worldId, loadVersion, false);
      }, { once: true });
    }

    // The region's plates as last listed: the world, revision and language
    // they were read for. Opening the Atlas reads its plates again, and the
    // region's list was emptied to "Reading…" and asked for again each time,
    // behind the thumbnails the first listing was still drawing.
    let regionListing = '';
    async function loadRegionPlates(worldId, version, lead, fresh = false) {
      const tab = doc.getElementById('atlas-collection-region');
      const list = doc.getElementById('atlas-region-plate-list');
      if (!tab || !list) return;
      const home = worldId && state.activeWorldData?.id === worldId ? state.activeWorldData.region_world : null;
      if (!home?.built || !home.region) {
        regionListing = '';
        tab.hidden = true;
        list.innerHTML = '';
        if (tab.getAttribute('aria-selected') === 'true') selectCollection('plates');
        return;
      }
      tab.hidden = false;
      // The plates' own words (subtitle, projection, scale) are lettered in
      // the reader's interface language; author names stay as written.
      const language = win.__atlasInterfaceLanguage?.language?.() || 'en';
      const listing = JSON.stringify([worldId, state.activeWorldData.active_revision || '',
        home.region, home.level || '', language]);
      const listed = list.querySelector('[data-region-plate]');
      if (!fresh && listed && listing === regionListing) {
        // The Atlas's own render let go of the list's listeners: back on.
        listenToRegionList(list, worldId, language);
        if (lead) {
          selectCollection('region');
          // A plate of this list the author chose stays: the world's open
          // finishing behind the Atlas reads it again, and that read put
          // the whole region back over a division being drawn.
          const image = doc.getElementById('atlas-plate-img');
          const shown = image?.getAttribute('src') || '';
          const chosen = [...list.querySelectorAll('[data-region-plate]')]
            .some(button => button.dataset.url === shown);
          if (!chosen) showAtlasPlate(listed.dataset.url, listed.dataset.title, 'region', listed);
        }
        return Boolean(lead);
      }
      regionListing = '';
      list.innerHTML = `<p class="side-note" role="status">${escapeHtml(t('Reading the region’s plates…'))}</p>`;
      let data = null;
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/region-atlas?lang=${encodeURIComponent(language)}`);
        data = await response.json();
        if (!response.ok) throw new Error(data.error || t('The region’s plates could not be read.'));
      } catch (error) {
        if (version !== loadVersion || state.activeWorldId !== worldId) return;
        list.innerHTML = `<div class="empty-state"><p>${escapeHtml(t(error.message || 'The region’s plates could not be read.'))}</p></div>`;
        return;
      }
      if (version !== loadVersion || state.activeWorldId !== worldId) return;
      if (data.updating) {
        // The region is being brought up to date after a world edit
        // (continent-sculpt.js says when it is): its plates follow.
        list.innerHTML = `<p class="side-note" role="status">${escapeHtml(t('The region is being brought up to date; its plates follow.'))}</p>`;
        listenForRender(doc, 'cartovox:region-updated', () => loadRegionPlates(worldId, loadVersion, false, true), { once: true });
        return;
      }
      const plates = data.plates || [];
      regionListing = listing;
      const said = plate => globalThis.AtlasInterfaceLanguage?.say(plate.i18n?.subtitle, plate.subtitle || '') ?? (plate.subtitle || '');
      list.innerHTML = REGION_GROUPS.filter(([kind]) => plates.some(plate => plate.kind === kind))
        .map(([kind, heading]) => `<span class="thumb-group" data-atlas-group="region-${kind}">${escapeHtml(t(heading))}</span>
          ${plates.filter(plate => plate.kind === kind).map(plate => `
          <button type="button" class="atlas-thumb" data-region-plate="${escapeHtml(plate.id)}" data-url="${escapeHtml(plate.url)}" data-title="${escapeHtml(plate.title)}" title="${escapeHtml(said(plate))}">
            <img src="${escapeHtml(plate.thumb_url)}" alt="" loading="lazy">
            <span>${escapeHtml(plate.title)}</span>
          </button>`).join('')}`).join('');
      listenToRegionList(list, worldId, language);
      const first = list.querySelector('[data-region-plate]');
      if (lead && first) {
        selectCollection('region');
        showAtlasPlate(first.dataset.url, first.dataset.title, 'region', first);
        return true;
      }
      return false;
    }

    async function loadAtlasPlates() {
      if (rectangleWorld && rectangleWorld !== state.activeWorldId) cancelRectangle();
      const version = ++loadVersion;
      const list = doc.getElementById('atlas-plate-list');
      const styles = doc.getElementById('atlas-style-list');
      const packs = doc.getElementById('atlas-pack-list');
      if (!list) return;
      const worldId = state.activeWorldId;
      // A sheet asked for by URL wins over a region world's own plates.
      const sheetAsked = Boolean(worldId && state.pendingAtlasPlate?.worldId === worldId);
      // Otherwise the region's own plates lead: the first sheet (a town's
      // city plan) is not opened first, or its title stood over the region
      // picture until the region's plates were read.
      const home = worldId && state.activeWorldData?.id === worldId ? state.activeWorldData.region_world : null;
      const regionLeads = !sheetAsked && Boolean(home?.built && home.region);
      let firstSheet = null;
      let worldLeads = false;
      let worldFallback = null;
      if (!worldId) {
        loadRegionPlates(null, version, false);
        removeListeners(renderListeners);
        const generate = doc.getElementById('atlas-generate-submit');
        if (generate) generate.disabled = true;
        list.innerHTML = '<div class="empty-state"><p data-i18n="Open a world with an illustrated atlas.">Open a world with an illustrated atlas.</p></div>';
        if (styles) styles.innerHTML = '';
        if (packs) packs.innerHTML = '<div class="empty-state"><p data-i18n="Open a world to assemble its reading desks.">Open a world to assemble its reading desks.</p></div>';
        sheetView.sheets = [];
        sheetView.current = null;
        showSheetStatus(null);
        const bar = doc.getElementById('atlas-sheet-bar');
        if (bar) bar.hidden = true;
        syncLetteringControl();
        return;
      }
      try {
        const data = await trackWork(async () => {
          const response = await request(`/api/worlds/${worldId}/plates`);
          if (response.ok === false) throw new Error(t('Could not load plates.'));
          return response.json();
        }, { region: [list, styles, packs], notice: false });
        if (version !== loadVersion || state.activeWorldId !== worldId) return;
        // The displayed controls keep working while the read is pending.
        // Capture late user choices immediately before replacing their nodes.
        const deferredChoices = sheetView.worldId === worldId
          ? ['deferred-atlas-plate', 'deferred-atlas-label-output', 'deferred-atlas-follow-regions',
             'deferred-atlas-region-frame', 'deferred-atlas-region-outline'].flatMap(id => {
            const control = doc.getElementById(id);
            return control ? [{ id, value: control.value, checked: control.checked }] : [];
          }) : [];
        removeListeners(renderListeners);
        const plates = data.plates || [];
        // A flat world has no atlas yet: said plainly, not as an older world
        // that needs a rebuild (web/shared-helpers.js notOnFlatWorld).
        const unavailable = Helpers.notOnFlatWorld?.(data) || '';
        syncFlatWorldFormats();
        const generate = doc.getElementById('atlas-generate-submit');
        if (generate) generate.disabled = !data.atlas_generation_available;
        sheetCosts = data.atlas_sheet_costs;
        showGenerationCost();
        const generateNote = doc.getElementById('atlas-generate-note');
        if (generateNote) generateNote.textContent = unavailable || (data.atlas_generation_available
          ? t('Draw selected sheets from saved geography. Existing sheets of these types will be redrawn; the simulation is kept.')
          : t('This older world needs one rebuild to save the geography used for atlas drawing.'));
        const deferredAction = renderAtlasFreshnessCard(data.atlas_freshness, data.atlas_freshness_by_lettering?.unlabelled)
          + renderAtlasDeferredCard(data.atlas_render, data.author_regions)
          + renderCityPlansCard(data.city_plans);
        const variantAction = renderMissingAtlasVariantCard(plates);
        // Older servers provide the same proof in the named report only.
        const namedProof = new Map((data.atlas_freshness?.plates || []).map(row => [row.file, row]));
        sheetView.sheets = buildSheets(plates.map(plate => ({ ...plate,
          freshness: plate.freshness || (plate.variant !== 'unlabelled' ? namedProof.get(plate.file) : null),
        })));
        sheetView.canRefresh = Boolean(data.atlas_generation_available || data.atlas_freshness?.can_refresh);
        sheetView.railRefresh = Boolean(data.atlas_freshness?.can_refresh
          && ['older', 'unknown'].includes(data.atlas_freshness.status));
        sheetView.current = null;
        showSheetStatus(null);
        // A filter belongs to the world it was typed for; the lettering is
        // a reading preference and carries over.
        if (sheetView.worldId !== worldId) {
          sheetView.worldId = worldId;
          sheetView.kind = 'all';
          sheetView.query = '';
          sheetView.review = false;
        }
        renderSheetBar();
        // Nothing drawn yet: the whole world leads while it is.
        worldLeads = !plates.length && !unavailable;
        if (!plates.length && unavailable) {
          list.innerHTML = `<div class="empty-state"><p>${escapeHtml(unavailable)}</p></div>`;
        } else if (!plates.length) {
          list.innerHTML = deferredAction || '<div class="empty-state"><p data-i18n="No illustrated sheets yet. Choose Generate atlas sheets above to draw them.">No illustrated sheets yet. Choose Generate atlas sheets above to draw them.</p></div>';
        } else {
          list.innerHTML = deferredAction + variantAction
            + SHEET_ORDER.filter(kind => sheetView.sheets.some(sheet => sheet.kind === kind))
              .map(kind => `
              <span class="thumb-group" data-atlas-group="${kind}">${escapeHtml(t(SHEET_HEADING[kind]))}</span>
              ${sheetView.sheets.filter(sheet => sheet.kind === kind).map(sheetCardHtml).join('')}
            `).join('')
            + '<p class="atlas-sheet-empty" role="status" data-atlas-sheet-none hidden data-i18n="No sheet matches. Clear a category, search, or Needs review filter to see more sheets.">No sheet matches. Clear a category, search, or Needs review filter to see more sheets.</p>';
          applySheetFilter();
          // The gallery can ask for one sheet by URL; it wins over the first
          // plate once, then the request is spent. A no-label sheet asked
          // for turns the lettering to No labels.
          const wanted = takePendingPlate(worldId);
          let opened = null;
          if (wanted) {
            for (const sheet of sheetView.sheets) {
              const variant = Object.keys(sheet.variants)
                .find(key => sheet.variants[key].url === wanted);
              if (variant) {
                sheetView.lettering = variant;
                opened = sheet.source;
                break;
              }
            }
          }
          if (opened) setLettering(sheetView.lettering);
          const kept = readerChoice.worldId === worldId
            && sheetView.sheets.some(sheet => sheet.source === readerChoice.sheet)
            ? readerChoice.sheet : null;
          const lead = leadSheet();
          // A style the reader chose stays; and with only city plans so far
          // (a Quick world's atlas is still being drawn) the whole world
          // leads instead of a town.
          const styleKept = !opened && readerChoice.worldId === worldId
            && (data.styles || []).some(style => style.url === readerChoice.style);
          worldLeads = !opened && !kept && !styleKept && lead?.kind === 'city';
          const first = opened || kept || lead?.source;
          if (styleKept || worldLeads) firstSheet = null;
          else if (first && (opened || kept || !regionLeads)) showSheet(first);
          else firstSheet = first;
        }
        // A world with nothing drawn yet (a Quick world, say) shows the
        // "Publication atlas not created yet" card and waits to be asked:
        // visiting the Atlas used to start drawing its plates (a 16 s job of
        // eight plates on a ring world), and navigation starts no heavy work.
        for (const choice of deferredChoices) {
          const control = doc.getElementById(choice.id);
          if (!control || control.disabled) continue;
          if (control.type === 'checkbox') control.checked = choice.checked;
          else if (Array.from(control.options || []).some(option => option.value === choice.value)) {
            control.value = choice.value;
          }
        }
        listenForRender(list, 'click', event => {
          const open = event.target?.closest?.('[data-atlas-sheet-open]');
          if (!open) return;
          readerChoice = { worldId, sheet: open.dataset.atlasSheetOpen, style: null };
          showSheet(open.dataset.atlasSheetOpen);
        });
        listenForRender(doc.getElementById('atlas-sheet-kinds'), 'click', event => {
          const button = event.target?.closest?.('[data-atlas-sheet-kind]');
          if (!button) return;
          sheetView.kind = button.dataset.atlasSheetKind;
          applySheetFilter();
        });
        listenForRender(doc.getElementById('atlas-sheet-search'), 'input', event => {
          sheetView.query = String(event.target?.value || '');
          applySheetFilter();
        });
        listenForRender(doc.getElementById('atlas-sheet-review'), 'click', () => {
          sheetView.review = !sheetView.review;
          renderSheetBar();
          applySheetFilter();
        });
        listenForRender(doc.getElementById('atlas-sheet-redraw'), 'click', () => {
          const sheet = sheetView.sheets.find(row => row.source === sheetView.current);
          if (!sheet?.source || !needsReview(sheet) || !sheetView.canRefresh || worldId !== state.activeWorldId) return;
          redrawAtlasPlates([sheet.source.replace(/\.[a-z0-9]+$/i, '').replace(/-unlabelled$/, '')]);
        });
        listenForRender(doc.getElementById('atlas-sheet-refresh'), 'click', () => {
          const sheet = sheetView.sheets.find(row => row.source === sheetView.current);
          if (!sheet || !needsReview(sheet) || !sheetView.canRefresh) return;
          if (sheetPlate(sheet).variant === 'unlabelled') {
            renderSavedAtlasVariants({ labelOutput: 'unlabelled' });
          } else refreshAtlasLabels();
        });
        listenForRender(doc.getElementById('atlas-show-generation'), 'click', () => {
          const form = doc.getElementById('atlas-generate-form');
          const disclosure = form?.closest('details');
          if (disclosure) disclosure.open = true;
          form?.scrollIntoView({ block: 'nearest' });
          doc.getElementById('atlas-generate-world')?.focus();
        });
        listenForRender(doc.getElementById('atlas-lettering'), 'click', event => {
          const button = event.target?.closest?.('[data-atlas-lettering]');
          if (!button || button.disabled) return;
          setLettering(button.dataset.atlasLettering);
        });
        listenForRender(doc.getElementById('btn-render-city-plans'),
          'click', () => renderCityPlans());
        listenForRender(doc.getElementById('btn-open-deferred-plate'), 'click', () => {
          const plate = doc.getElementById('deferred-atlas-plate')?.value;
          const quality = data.atlas_render.quality === 'draft' ? 'draft' : '';
          if (plate) resumeDeferredAtlas(quality, { plate });
        });
        listenForRender(doc.getElementById('btn-render-deferred-atlas'),
          'click', () => resumeDeferredAtlas());
        listenForRender(doc.getElementById('btn-render-deferred-atlas-draft'),
          'click', () => resumeDeferredAtlas('draft'));
        listenForRender(doc.getElementById('btn-create-missing-unlabelled'),
          'click', () => renderSavedAtlasVariants({
            labelOutput: 'unlabelled', missingOnly: true,
          }));
        listenForRender(doc.getElementById('btn-refresh-atlas-labels'),
          'click', () => refreshAtlasLabels());
        if (styles) {
          // Each style by its own name and its own small preview; the count
          // in the heading is whatever this world actually has.
          const styleRows = data.styles || [];
          const note = doc.getElementById('atlas-style-note');
          if (note) {
            note.textContent = styleRows.length ? '' : t('No style renders were drawn for this world.');
          }
          styles.innerHTML = styleRows.map(style => {
            const title = style.title || style.key;
            return `
            <button type="button" class="atlas-thumb" data-url="${escapeHtml(style.url)}" data-title="${escapeHtml(title)}" data-tip="View this saved rendering of the world in the atlas." data-kind="style">
              <img src="${escapeHtml(style.preview_url || style.url)}" alt="" loading="lazy">
              <span>${escapeHtml(title)}</span>
            </button>`;
          }).join('');
          styles.querySelectorAll('.atlas-thumb').forEach(button => {
            listenForRender(button, 'click', () => {
              readerChoice = { worldId, sheet: null, style: button.dataset.url };
              showAtlasPlate(button.dataset.url, button.dataset.title, 'style', button);
            });
          });
          const buttons = Array.from(styles.querySelectorAll('.atlas-thumb'));
          const wantedStyle = takePendingPlate(worldId);
          const styleButton = wantedStyle && buttons.find(button => button.dataset.url === wantedStyle);
          const keptStyle = !styleButton && !sheetView.current
            && readerChoice.worldId === worldId && readerChoice.style
            && buttons.find(button => button.dataset.url === readerChoice.style);
          if (styleButton) {
            selectCollection('styles');
            showAtlasPlate(styleButton.dataset.url, styleButton.dataset.title, 'style', styleButton);
          } else if (keptStyle) {
            showAtlasPlate(keptStyle.dataset.url, keptStyle.dataset.title, 'style', keptStyle);
          } else if (worldLeads && buttons.length) {
            const keys = styleRows.map(style => style.key);
            const key = LEAD_STYLES.find(name => keys.includes(name)) || keys[0];
            const button = buttons[keys.indexOf(key)] || buttons[0];
            worldFallback = () => showAtlasPlate(button.dataset.url, button.dataset.title, 'style', button);
            worldLeads = false;
          }
        }
        // No style drawn either: the World map's own relief picture, until
        // the world plate is drawn.
        if (worldLeads) {
          const name = state.activeWorldData?.id === worldId ? state.activeWorldData.name : '';
          worldFallback = () => showAtlasPlate(
            `/api/worlds/${encodeURIComponent(worldId)}/file/01_relief.png?caption=0`,
            name || t('World map'), 'relief', null);
        }
        // A built region may already have its own plate. Keep the current
        // picture until that list lands, instead of requesting a world
        // fallback the region's plate would immediately replace.
        if (!regionLeads) worldFallback?.();
        // Spent, whether or not a list held it: a stale request must not
        // steer the next world's Atlas tab.
        if (state.pendingAtlasPlate?.worldId === worldId) state.pendingAtlasPlate = null;
      } catch (error) {
        if (version !== loadVersion || state.activeWorldId !== worldId) return;
        logError('Failed to load plates:', error);
        // A failed re-read must leave this world's previous shelf operable.
        if (sheetView.worldId === worldId && sheetView.sheets.length) {
          context.announceInteraction?.('failed', t('Could not load plates.'), error.message);
          return;
        }
        removeListeners(renderListeners);
        list.innerHTML = '<div class="empty-state"><p data-i18n="Could not load plates.">Could not load plates.</p></div>';
      }
      const regionShown = await loadRegionPlates(worldId, version, !sheetAsked);
      if (!regionShown && version === loadVersion && state.activeWorldId === worldId) {
        if (firstSheet) showSheet(firstSheet);
        else if (regionLeads) worldFallback?.();
      }
      if (packs && version === loadVersion && state.activeWorldId === worldId) {
        try {
          const { response, data } = await trackWork(async () => {
            const answer = await request(
              `/api/worlds/${encodeURIComponent(worldId)}/cartographer-packs`);
            return { response: answer, data: await answer.json() };
          }, { region: packs, notice: false });
          if (!response.ok) {
            throw new Error(data.error || t('Could not assemble the reading desks'));
          }
          if (version !== loadVersion || state.activeWorldId !== worldId) return;
          state.cartographerPacks = data;
          renderCartographerPacks();
        } catch (error) {
          if (version !== loadVersion || state.activeWorldId !== worldId) return;
          packs.innerHTML = `<div class="empty-state"><p>${escapeHtml(error.message)}</p></div>`;
        }
      }
    }

    /* A build that has just finished keeps the app busy while it opens its
       world, and an atlas action clicked then did nothing at all: no plates,
       no word why. It waits (up to two minutes), saying so on the button,
       and goes on with the world that was open when it was asked. */
    async function afterCurrentJob(control) {
      const worldId = state.activeWorldId;
      if (state.isGenerating) {
        const deadline = Date.now() + 120000;
        const wait = win.setTimeout ? (ms => new Promise(resolve => win.setTimeout(resolve, ms)))
          : (ms => new Promise(resolve => setTimeout(resolve, ms)));
        await trackWork(async () => {
          while (state.isGenerating && Date.now() < deadline) await wait(250);
        }, { control, working: 'Waiting…', notice: {
          title: 'Waiting for the current job',
          detail: 'This starts when the world that is being built has finished opening.' } });
      }
      return !state.isGenerating && Boolean(worldId) && state.activeWorldId === worldId;
    }

    async function resumeDeferredAtlas(quality = '', { quiet = false, plate = '' } = {}) {
      if (!(await afterCurrentJob(doc.getElementById(
        plate ? 'btn-open-deferred-plate' : quality === 'draft' ? 'btn-render-deferred-atlas-draft' : 'btn-render-deferred-atlas')))) return;
      const labelOutput = doc.getElementById(
        'deferred-atlas-label-output')?.value || 'both';
      const lettering = t({
        named: 'labeled', unlabelled: 'no labels', both: 'both versions',
      }[labelOutput] || 'both versions');
      const follow = doc.getElementById('deferred-atlas-follow-regions');
      const regionFrame = doc.getElementById('deferred-atlas-region-frame');
      const regionOutline = doc.getElementById('deferred-atlas-region-outline');
      state.isGenerating = true;
      presentJob({ kind: 'atlas_deferred', status: 'running' });
      // Drawn on open, the job's dialog waits behind Show progress.
      if (!quiet) elements.generationModal.classList.remove('hidden');
      elements.generationProgressBar.style.width = '0%';
      elements.generationProgressBar.classList.add('working');
      elements.generationProgressBar.classList.remove('failed');
      elements.generationStepText.textContent = t('Loading the saved atlas source…');
      elements.generationSubtitle.textContent = `${state.activeWorldId} · ${t('saved-world atlas only')} · ${lettering}`
        + (quality === 'draft' ? ` · ${t('draft quality')}` : '');
      elements.generationClock.textContent = t('0%  ·  elapsed 0s');
      elements.generationLogTerminal.innerHTML = '';
      elements.btnViewGeneratedWorld.classList.add('hidden');
      setGenerationCancellationAvailable(true, true);
      try {
        const response = await request(
          `/api/worlds/${encodeURIComponent(state.activeWorldId)}/atlas/render-deferred`,
          { method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              ...(quality ? { quality } : {}), label_output: labelOutput,
              ...(plate ? { only_plate: plate } : {}),
              ...(follow ? { region_plates: follow.checked ? 'mine' : 'hearths' } : {}),
              ...(regionFrame && !regionFrame.disabled ? { region_frame: regionFrame.value } : {}),
              ...(regionOutline && !regionOutline.disabled ? { region_outline: regionOutline.value !== 'none' } : {}),
            }) });
        const result = await response.json();
        if (!response.ok) {
          throw new Error(result.error || t('Could not resume the atlas'));
        }
        state.activeJobId = result.world_id;
        pollGenerationLogs(result.world_id, {
          kind: 'atlas_deferred',
          doneText: 'Deferred atlas rendering finished.',
          onComplete: () => {
            if (plate) readerChoice = { worldId: result.world_id, sheet: plate, style: null };
            return loadAtlasPlates();
          },
        });
      } catch (error) {
        presentJob({ kind: 'atlas_deferred', status: 'failed' });
        // A failure is said where it can be read, drawn on open or not.
        elements.generationModal.classList.remove('hidden');
        state.isGenerating = false;
        state.activeJobId = null;
        setGenerationCancellationAvailable(false);
        elements.generationProgressBar.classList.remove('working');
        elements.generationProgressBar.classList.add('failed');
        elements.generationModal.dataset.interactionState = 'failed';
        elements.generationStepText.textContent =
          t('Could not resume atlas rendering: {error}. Completed plates remain saved and deferred work can be retried.', { error: error.message });
      }
    }

    async function renderCityPlans() {
      if (!(await afterCurrentJob(doc.getElementById('btn-render-city-plans')))) return;
      state.isGenerating = true;
      presentJob({ kind: 'city_plans', status: 'running' });
      elements.generationModal.classList.remove('hidden');
      elements.generationModal.dataset.interactionState = 'working';
      elements.generationProgressBar.classList.remove('failed');
      elements.generationProgressBar.classList.add('working');
      elements.generationProgressBar.style.width = '0%';
      elements.generationStepText.textContent = t('Drawing city plans from the saved fields…');
      elements.generationSubtitle.textContent = t('Saved-world city plans');
      elements.generationClock.textContent = t('0%  ·  elapsed 0s');
      elements.generationLogTerminal.innerHTML = '';
      elements.btnViewGeneratedWorld.classList.add('hidden');
      setGenerationCancellationAvailable(true);
      try {
        const response = await request(
          `/api/worlds/${encodeURIComponent(state.activeWorldId)}/city-plans/render`,
          { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
        const result = await response.json();
        if (!response.ok) {
          throw new Error(result.error || t('Could not draw the city plans'));
        }
        state.activeJobId = result.world_id;
        pollGenerationLogs(result.world_id, {
          kind: 'city_plans',
          doneText: 'City plans drawn.',
          onComplete: () => loadAtlasPlates(),
        });
      } catch (error) {
        presentJob({ kind: 'city_plans', status: 'failed' });
        state.isGenerating = false;
        state.activeJobId = null;
        setGenerationCancellationAvailable(false);
        elements.generationProgressBar.classList.remove('working');
        elements.generationProgressBar.classList.add('failed');
        elements.generationModal.dataset.interactionState = 'failed';
        elements.generationStepText.textContent =
          t('Could not draw the city plans: {error}. The world is unchanged.', { error: error.message });
      }
    }

    async function renderSavedAtlasVariants({
      labelOutput = 'both', missingOnly = false, refreshLabels = false,
      quality = '', background = false, atlasOptions = null, plates = null,
      ownedWorldId, reloadMapCatalog = true,
    } = {}) {
      if (!state.activeWorldId || state.isGenerating) return;
      const worldId = state.activeWorldId;
      if (ownedWorldId && ownedWorldId !== worldId) return;
      if (refreshLabels) labelRefreshWorld = worldId;
      async function finishLabelRefresh(retryPending = true) {
        if (!refreshLabels) return;
        labelRefreshWorld = null;
        const pending = pendingLabelRefresh;
        pendingLabelRefresh = null;
        if (!retryPending || !pending) return;
        // A finished job's onComplete runs while the runner still holds the
        // drawing (generation-runner.js lets go straight after it), and a
        // redraw asked for before then is refused. Ask once it has let go,
        // or the names saved during this redraw stay stale on the sheets.
        await new Promise(resolve => setTimeout(resolve, 0));
        if (pending.worldId === state.activeWorldId) {
          await refreshAtlasLabels({background: true, reloadMapCatalog: pending.reloadMapCatalog});
        }
      }
      state.isGenerating = true;
      presentJob({ kind: 'atlas_variants', status: 'running' });
      if (!background) elements.generationModal.classList.remove('hidden');
      elements.generationProgressBar.style.width = '0%';
      elements.generationProgressBar.classList.add('working');
      elements.generationProgressBar.classList.remove('failed');
      elements.generationStepText.textContent = t('Loading the saved atlas source…');
      elements.generationSubtitle.textContent = `${state.activeWorldId} · ${
        refreshLabels ? t('refreshing current canon labels') : atlasOptions
          ? t('drawing selected atlas sheets') : labelOutput === 'named' ? t('named atlas variants')
            : labelOutput === 'unlabelled' ? t('unlabelled atlas variants')
              : labelOutput === 'both' ? t('both atlas variants') : t('{output} atlas variants', { output: labelOutput })}`;
      elements.generationClock.textContent = t('0%  ·  elapsed 0s');
      elements.generationLogTerminal.innerHTML = '';
      elements.btnViewGeneratedWorld.classList.add('hidden');
      setGenerationCancellationAvailable(true, true);
      try {
        let jobId = ownedWorldId;
        if (!jobId) {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/atlas/render-variants`,
            { method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                label_output: labelOutput, missing_only: missingOnly,
                refresh_labels: refreshLabels, quality,
                ...(atlasOptions ? { atlas_options: atlasOptions } : {}),
                ...(plates ? { plates } : {}),
              }) });
          const result = await response.json();
          if (!response.ok) {
            throw new Error(result.error || t('Could not redraw atlas variants'));
          }
          jobId = result.world_id;
        }
        state.activeJobId = jobId;
        pollGenerationLogs(jobId, {
          kind: 'atlas_variants',
          doneText: refreshLabels
            ? 'Atlas labels now match the current canon.'
            : atlasOptions ? 'Selected atlas sheets are ready.'
              : 'Atlas lettering variants are ready.',
          onComplete: async () => {
            await finishLabelRefresh();
            if (state.activeWorldId !== worldId) return;
            await refreshWorldData({redrawLabels: false, reloadMapCatalog});
            if (reloadMapCatalog) await loadMapCatalog();
            await loadAtlasPlates();
            if (atlasOptions?.include_world && atlasOptions.world_format !== 'projected') {
              showSheet('00-world-rectangular');
            }
          },
          onFailure: async () => {
            await finishLabelRefresh();
            if (state.activeWorldId === worldId) await loadAtlasPlates();
          },
          onCancel: async () => {
            await finishLabelRefresh(false);
            if (state.activeWorldId === worldId) await loadAtlasPlates();
          },
        });
      } catch (error) {
        presentJob({ kind: 'atlas_variants', status: 'failed' });
        state.isGenerating = false;
        state.activeJobId = null;
        await finishLabelRefresh(false);
        setGenerationCancellationAvailable(false);
        elements.generationProgressBar.classList.remove('working');
        elements.generationProgressBar.classList.add('failed');
        elements.generationModal.dataset.interactionState = 'failed';
        elements.generationStepText.textContent =
          t('Could not redraw atlas variants: {error}. Existing maps, simulation fields, and plates remain unchanged.', { error: error.message });
        if (background) {
          context.announceInteraction?.('failed', 'Names saved; atlas labels need refreshing',
            String(error.message), 'Retry Refresh atlas labels in Atlas.');
        }
      }
    }

    /* The plates an author's plate edits changed, both letterings
       (atlas-plate-editor.js). */
    function redrawAtlasPlates(stems) {
      const plates = (stems || []).filter(stem => typeof stem === 'string' && stem);
      if (!plates.length) return undefined;
      return renderSavedAtlasVariants({ labelOutput: 'both', plates });
    }

    function refreshAtlasLabels({ background = false, ownedWorldId, reloadMapCatalog = true } = {}) {
      if (ownedWorldId && (ownedWorldId !== state.activeWorldId
          || labelRefreshWorld === ownedWorldId)) return;
      // Coalesce further saves while a redraw is running. Its source guard
      // keeps old ink safe; the next job picks up the latest saved names.
      if (background && state.isGenerating && labelRefreshWorld === state.activeWorldId) {
        pendingLabelRefresh = {worldId: state.activeWorldId, reloadMapCatalog};
        return;
      }
      return renderSavedAtlasVariants({
        labelOutput: 'named', refreshLabels: true, background, ownedWorldId, reloadMapCatalog,
      });
    }

    function renderCartographerPacks() {
      const target = doc.getElementById('atlas-pack-list');
      if (!target || !state.cartographerPacks) return;
      target.innerHTML = (state.cartographerPacks.packs || []).map(
        pack => `
          <details class="cartographer-pack" style="--pack-accent:${escapeHtml(pack.accent)}">
            <summary><strong>${escapeHtml(pack.name)}</strong>
              ${pack.subtitle ? `<small class="pack-subtitle">${escapeHtml(pack.subtitle)}</small>` : ''}
              <span>${escapeHtml(t('{available}/{count} {count|one:map ready|other:maps ready}', { available: pack.available_count, count: pack.view_count }))}</span></summary>
            <div class="pack-view-list">${(pack.views || []).filter(
              view => view.available).map(view =>
                `<button type="button" data-pack-preview="${escapeHtml(pack.id)}" data-pack-view="${escapeHtml(view.id)}">${escapeHtml(t(view.title))}</button>`
            ).join('')}</div>
            <button type="button" class="btn btn-ghost btn-sm pack-apply" data-pack-apply="${escapeHtml(pack.id)}"
                    ${pack.ready ? '' : 'disabled'} data-i18n="Use this reading desk">Use this reading desk</button>
          </details>`).join('');
    }

    function cartographerPack(packId) {
      return state.cartographerPacks?.packs?.find(
        row => row.id === packId) || null;
    }

    function previewCartographerView(packId, viewId, button) {
      const pack = cartographerPack(packId);
      const view = pack?.views?.find(
        row => row.id === viewId && row.available);
      if (!view) return;
      showAtlasPlate(
        view.url, `${pack.name} · ${view.title}`, 'cartographer pack', null);
      doc.querySelectorAll('[data-pack-view]').forEach(
        item => item.classList.remove('active'));
      button?.classList.add('active');
    }

    function applyCartographerPack(packId) {
      const pack = cartographerPack(packId);
      if (!pack?.ready) return;
      state.activeCartographerPack = pack.id;
      if (state.loreMapData) {
        state.loreOverlayCategories = new Set(pack.lore_categories || []);
        state.loreOverlayEnabled = true;
        renderLoreOverlay();
        saveLoreOverlayChoices();
      }
      switchTab('studio');
      if (pack.resolved_primary_view) {
        selectMapView(pack.resolved_primary_view);
      }
    }

    function showAtlasPlate(url, title, kind, button, options = {}) {
      ++plateRequest;
      atlasView.worldId = state.activeWorldId;
      if (!options.keepSheet && sheetView.current) {
        sheetView.current = null;
        syncLetteringControl();
      }
      if (!options.keepSheet) showSheetStatus(null);
      const image = doc.getElementById('atlas-plate-img');
      const titleNode = doc.getElementById('atlas-plate-title');
      const kindNode = doc.getElementById('atlas-plate-kind');
      const fullLink = doc.getElementById('atlas-open-full');
      if (image) {
        // Re-lettering or redrawing a sheet keeps the reader's position.
        // The same filename in a different world is a different sheet.
        const sheet = options.sketchKey && JSON.stringify([state.activeWorldId, options.sketchKey]);
        const viewport = doc.getElementById('atlas-plate-scroll') || doc.getElementById('atlas-viewport');
        const keep = sheet && sheet === atlasView.sheet && viewport && atlasView.zoom
          ? { left: viewport.scrollLeft, top: viewport.scrollTop, width: atlasView.naturalW * atlasView.zoom } : null;
        atlasView.sheet = sheet;
        detailLayer()?.clear();
        image.onload = () => {
          atlasView.naturalW = image.naturalWidth || 0;
          atlasView.naturalH = image.naturalHeight || 0;
          if (keep && atlasView.naturalW) {
            atlasView.zoom = keep.width / atlasView.naturalW;
            applyAtlasZoom();
            viewport.scrollLeft = keep.left;
            viewport.scrollTop = keep.top;
          } else fitAtlasPlate();
          updatePoster();
          // Its closer levels, read once the plate's own size is known.
          detailLayer()?.show(url, atlasView.naturalW, atlasView.naturalH)
            .then(() => applyAtlasZoom());
        };
        image.src = url;
        image.dataset.sketchPlate = options.sketchKey || url || "";
      }
      if (titleNode) titleNode.textContent = title || t('Plate|atlas');
      if (kindNode) kindNode.textContent = KIND_LABEL[kind] ? t(KIND_LABEL[kind]) : kind || '';
      if (fullLink) {
        fullLink.href = url;
        fullLink.classList.toggle('hidden', !url);
      }
      atlasView.posterUrl = url || '';
      updatePoster();
      doc.querySelectorAll('.atlas-thumb').forEach(
        control => control.classList.remove('active'));
      if (button) button.classList.add('active');
    }

    /* A city plan or plate printed across A4 or Letter pages
       (GET …/plate-poster, world/poster_print.py), turned to the sheet's
       own shape. Only the stored sheets print: a region preview does not. */
    function updatePoster() {
      const group = doc.getElementById?.('atlas-poster-group');
      const link = doc.getElementById?.('atlas-poster');
      if (!group || !link) return;
      const match = /^\/api\/worlds\/([^/]+)\/file\/((?:plates|city_plans)\/[^?]+)/.exec(atlasView.posterUrl || '');
      group.classList.toggle('hidden', !match);
      if (!match) { group.open = false; return; }
      const [across, down] = (doc.getElementById('atlas-poster-pages')?.value || '2x2').split('x');
      const wide = (atlasView.naturalW || 0) > (atlasView.naturalH || 0);
      const query = new URLSearchParams({ path: decodeURIComponent(match[2]),
        paper: doc.getElementById('atlas-poster-paper')?.value || 'a4',
        orientation: wide ? 'landscape' : 'portrait', across, down });
      link.href = `/api/worlds/${match[1]}/plate-poster?${query}`;
      const preview = doc.getElementById('atlas-paper-preview');
      if (!preview || !group.open || !atlasView.naturalW) return;
      // world/poster_print.py plan(): 0.4 inch margins and overlap. The
      // requested grid is a limit; a long narrow map may use fewer pages.
      const paper = query.get('paper') === 'letter' ? [8.5, 11] : [210 / 25.4, 297 / 25.4];
      const [w, h] = wide ? paper.reverse() : paper;
      const scale = Math.max(atlasView.naturalW / (across * (w - 1.2) + .4),
        atlasView.naturalH / (down * (h - 1.2) + .4));
      const count = (px, size) => Math.max(1, Math.ceil((px / scale - .4) / (size - 1.2) - 1e-9));
      const columns = count(atlasView.naturalW, w), rows = count(atlasView.naturalH, h);
      doc.getElementById('atlas-paper-count').textContent = t('{count} {count|one:page|other:pages}', {count: columns * rows});
      preview.style.gridTemplateColumns = 'repeat(' + columns + ', minmax(0, 1fr))';
      preview.replaceChildren();
      const unit = 144 / Math.max(w * columns, h * rows);
      preview.style.width = (w * columns * unit) + 'px';
      const image = doc.getElementById('atlas-plate-img');
      for (let y = 0; y < rows; y++) for (let x = 0; x < columns; x++) {
        const tile = doc.createElement('canvas');
        tile.width = Math.round(w * unit * 2); tile.height = Math.round(h * unit * 2);
        const ctx = tile.getContext('2d');
        ctx.scale(2 * unit, 2 * unit);
        ctx.beginPath(); ctx.rect(.4, .4, w - .8, h - .8); ctx.clip();
        if (image.complete && image.naturalWidth) ctx.drawImage(image, .4 - x * (w - 1.2), .4 - y * (h - 1.2),
          atlasView.naturalW / scale, atlasView.naturalH / scale);
        preview.append(tile);
      }
    }

    function atlasViewportSize() {
      const scroll = doc.getElementById('atlas-plate-scroll');
      const viewport = scroll?.clientWidth > 0 ? scroll : doc.getElementById('atlas-viewport');
      if (!viewport) return { w: 800, h: 600 };
      return {
        w: Math.max(80, viewport.clientWidth - 32),
        h: Math.max(80, viewport.clientHeight - 32),
      };
    }

    /* Fit fills the stage. It used to stop at the plate's own size, so a
       small plate -- a quick or half-resolution world -- sat as a stamp in
       the middle of a dark stage. It may now enlarge, up to 3x; zoomed past
       that a plate without closer looks only gets softer. */
    const MAX_FIT = 3;

    /* The closer looks laid over the plate (atlas-plate-zoom.js); none in
       the unit tests, which run without it. */
    let detail = null;
    function detailLayer() {
      if (!detail && globalThis.AtlasPlateZoom?.create) {
        detail = globalThis.AtlasPlateZoom.create({ document: doc, window: win, fetch: request, t });
      }
      return detail;
    }

    function deviceRatio() {
      return Number(win.devicePixelRatio) > 0 ? Number(win.devicePixelRatio) : 1;
    }

    /* As far in as the plate's deepest closer level, shown at twice its
       pixels; a plate with none stops at 3x. */
    function maxZoom() {
      const levels = detail?.levels?.() || 0;
      return levels ? Math.max(MAX_FIT, 2 ** (levels + 1) / deviceRatio()) : MAX_FIT;
    }

    function fitZoomForPlate() {
      if (!atlasView.naturalW || !atlasView.naturalH) return 1;
      const { w, h } = atlasViewportSize();
      return Math.min(MAX_FIT, w / atlasView.naturalW, h / atlasView.naturalH);
    }

    function applyAtlasZoom() {
      const image = doc.getElementById('atlas-plate-img');
      const label = doc.getElementById('atlas-zoom-label');
      if (!image || !atlasView.naturalW) return;
      const fit = fitZoomForPlate();
      const zoom = atlasView.zoom || fit;
      image.style.width = Math.round(atlasView.naturalW * zoom) + 'px';
      image.style.height = 'auto';
      // The readout is the zoom, fitted or not: "Fit" is the button beside it.
      if (label) label.textContent = `${Math.round(zoom * 100)}%`;
      detail?.layout(zoom, fit);
    }

    /* The Atlas is on screen again (a return from another workspace): the
       stage has its size back. A plate at Fit follows it; a reader's own
       zoom and place on the plate stay, as a redraw keeps them. */
    function relayoutAtlasPlate() {
      applyAtlasZoom();
    }

    function fitAtlasPlate() {
      atlasView.zoom = 0;
      applyAtlasZoom();
      const viewport = doc.getElementById('atlas-plate-scroll') || doc.getElementById('atlas-viewport');
      if (viewport) viewport.scrollTop = 0;
    }

    // Collections share one sidebar. Selection and drawing remain owned by
    // their original lists; switching collections never discards a preview.
    function selectCollection(name, focus = false) {
      const tabs = Array.from(doc.querySelectorAll?.('[data-atlas-collection]') || []);
      if (!tabs.some(tab => tab.dataset.atlasCollection === name)) return;
      tabs.forEach(tab => {
        const selected = tab.dataset.atlasCollection === name;
        tab.setAttribute('aria-selected', String(selected));
        tab.tabIndex = selected ? 0 : -1;
        const panel = doc.getElementById(tab.getAttribute('aria-controls'));
        if (panel) panel.hidden = !selected;
        if (selected && focus) tab.focus();
      });
    }

    /* Zoom to `zoom` css pixels a plate pixel, keeping the plate's point
       under (clientX, clientY) where it is: the middle of the stage unless
       a pointer says otherwise. */
    function zoomAtlasTo(zoom, clientX, clientY) {
      const image = doc.getElementById('atlas-plate-img');
      const scroll = doc.getElementById('atlas-plate-scroll');
      const fit = fitZoomForPlate();
      const current = atlasView.zoom || fit;
      const next = Math.max(Math.min(0.15, fit), Math.min(maxZoom(), zoom));
      const box = scroll?.getBoundingClientRect?.();
      const before = image?.getBoundingClientRect?.();
      const x = clientX ?? (box ? box.left + box.width / 2 : 0);
      const y = clientY ?? (box ? box.top + box.height / 2 : 0);
      // Back at Fit's size, it is Fit: the plate as drawn, following the stage.
      atlasView.zoom = Math.abs(next - fit) < 0.004 ? 0 : next;
      applyAtlasZoom();
      const after = image?.getBoundingClientRect?.();
      if (scroll && before && after && before.width) {
        const across = (x - before.left) / current, down = (y - before.top) / current;
        const zoomed = atlasView.zoom || fit;
        scroll.scrollLeft += after.left + across * zoomed - x;
        scroll.scrollTop += after.top + down * zoomed - y;
      }
    }

    function nudgeAtlasZoom(factor, clientX, clientY) {
      zoomAtlasTo((atlasView.zoom || fitZoomForPlate()) * factor, clientX, clientY);
    }

    /* One plate pixel to each of the screen's own pixels. */
    function actualAtlasSize() {
      zoomAtlasTo(1 / deviceRatio());
    }

    /* The stage's keys, while it has focus: the arrows move the plate an
       eighth of the stage (Shift, half), + and − zoom, 0 fits it and 1
       shows its actual pixels. */
    function atlasStageKey(event) {
      const scroll = doc.getElementById('atlas-plate-scroll');
      // A name being edited on the plate (atlas-label-editor.js) has keys
      // of its own: only the stage's own focus moves the plate.
      if (event.target !== scroll || event.ctrlKey || event.metaKey || event.altKey) return;
      const pan = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
      if (event.key === '+' || event.key === '=') nudgeAtlasZoom(1.5);
      else if (event.key === '-' || event.key === '_') nudgeAtlasZoom(1 / 1.5);
      else if (event.key === '0') fitAtlasPlate();
      else if (event.key === '1') actualAtlasSize();
      else if (pan && scroll) {
        const share = event.shiftKey ? 0.5 : 0.125;
        scroll.scrollLeft += pan[0] * scroll.clientWidth * share;
        scroll.scrollTop += pan[1] * scroll.clientHeight * share;
      } else return;
      event.preventDefault();
      event.stopPropagation();
    }

    /* Drag to move a zoomed plate; two fingers pinch it. */
    const pointers = new Map();
    let pinch = null;
    function atlasPointerDown(event) {
      // A name's box (atlas-label-editor.js) is dragged by its own hand.
      if (event.button !== 0 || event.target?.closest?.(
        '.map-view-controls, .atlas-label-hit, .atlas-label-panel, .atlas-frame-box, .atlas-plate-layer.placing, button, a, select, input')) return;
      const scroll = doc.getElementById('atlas-plate-scroll');
      if (!scroll) return;
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      scroll.setPointerCapture?.(event.pointerId);
      scroll.classList.add('is-panning');
      if (pointers.size === 2) {
        const [a, b] = [...pointers.values()];
        pinch = { distance: Math.hypot(a.x - b.x, a.y - b.y) || 1, zoom: atlasView.zoom || fitZoomForPlate() };
      }
    }
    function atlasPointerMove(event) {
      const last = pointers.get(event.pointerId);
      const scroll = doc.getElementById('atlas-plate-scroll');
      if (!last || !scroll) return;
      const now = { x: event.clientX, y: event.clientY };
      pointers.set(event.pointerId, now);
      if (pinch && pointers.size === 2) {
        const [a, b] = [...pointers.values()];
        const distance = Math.hypot(a.x - b.x, a.y - b.y) || 1;
        zoomAtlasTo(pinch.zoom * distance / pinch.distance, (a.x + b.x) / 2, (a.y + b.y) / 2);
        return;
      }
      scroll.scrollLeft -= now.x - last.x;
      scroll.scrollTop -= now.y - last.y;
    }
    function atlasPointerUp(event) {
      pointers.delete(event.pointerId);
      if (pointers.size < 2) pinch = null;
      if (!pointers.size) doc.getElementById('atlas-plate-scroll')?.classList.remove('is-panning');
    }

    let stageObserver = null;

    function setupAtlasViewer() {
      if (initialized) return controller;
      const viewport = doc.getElementById('atlas-viewport');
      const zoomIn = doc.getElementById('atlas-zoom-in');
      const zoomOut = doc.getElementById('atlas-zoom-out');
      const zoomFit = doc.getElementById('atlas-zoom-fit');
      const packs = doc.getElementById('atlas-pack-list');
      if (!viewport && !zoomIn && !zoomOut && !zoomFit && !packs) {
        return controller;
      }
      initialized = true;
      listen(win, 'atlas:interface-language-changed', () => {
        if (!sheetView.worldId) return;
        const sheet = sheetView.sheets.find(row => row.source === sheetView.current);
        if (sheet) showSheetStatus(sheet);
        showGenerationCost();
        updatePoster();
      });
      listen(doc.getElementById('atlas-poster-group'), 'toggle', updatePoster);
      listen(doc.getElementById('atlas-poster-paper'), 'change', updatePoster);
      listen(doc.getElementById('atlas-poster-pages'), 'change', updatePoster);
      listen(doc, 'cartovox:own-map', () => { if (state.atlasRectangleArmed) cancelRectangle(); });
      listen(doc.getElementById('btn-atlas-rectangle'),'click',armRectangle);
      listen(doc.getElementById('atlas-choose-rectangle'),'click',armRectangle);
      listen(doc.getElementById('atlas-generate-subject'),'change',event=>{
        doc.getElementById('atlas-generate-regions').checked=true;
        syncSubjectControls();
      });
      listen(win, 'keydown', event => {
        if (event.key !== 'Escape' || event.defaultPrevented || !state.atlasRectangleArmed) return;
        event.preventDefault?.();
        cancelRectangle();
      });
      listen(doc.getElementById('atlas-generate-form'), 'submit', event => {
        event.preventDefault();
        const atlasOptions = {
          region_plates:doc.getElementById('atlas-generate-subject')?.value || 'hearths',
          include_world: Boolean(doc.getElementById('atlas-generate-world')?.checked),
          include_continents: Boolean(doc.getElementById('atlas-generate-continents')?.checked),
          include_regions: Boolean(doc.getElementById('atlas-generate-regions')?.checked),
          world_format: doc.getElementById('atlas-generate-world-format')?.value || 'both',
          projection: doc.getElementById('atlas-generate-projection')?.value || 'equal-earth',
          // Whole regions with their border drawn unless either is turned off.
          ...(!doc.getElementById('atlas-generate-region-frame')?.disabled && doc.getElementById('atlas-generate-region-frame')?.value === 'close'
            ? { region_frame: 'close' } : {}),
          ...(!doc.getElementById('atlas-generate-region-outline')?.disabled && doc.getElementById('atlas-generate-region-outline')?.value === 'none'
            ? { region_outline: false } : {}),
        };
        const status = doc.getElementById('atlas-generate-status');
        if (!atlasOptions.include_regions) delete atlasOptions.region_plates;
        if(atlasOptions.include_regions && atlasOptions.region_plates==='rectangle') {
          const values=['south','north','west','east'].map(key=>doc.getElementById('atlas-region-'+key)?.value);
          if(values.some(value=>value==='' || !Number.isFinite(Number(value)))){if(status)status.textContent=t('Choose two corners or enter all four rectangle coordinates.');return;}
          atlasOptions.region_bounds=values.map(Number);
          atlasOptions.region_title=doc.getElementById('atlas-region-title')?.value || 'Selected atlas region';
        }
        if (!atlasOptions.include_world && !atlasOptions.include_continents && !atlasOptions.include_regions) {
          if (status) status.textContent = t('Choose at least one sheet type.');
          return;
        }
        if (status) status.textContent = '';
        renderSavedAtlasVariants({ atlasOptions,
          labelOutput: doc.getElementById('atlas-generate-lettering')?.value || 'both',
          quality: doc.getElementById('atlas-generate-quality')?.value || 'publication',
        });
      });
      listen(doc.getElementById('atlas-generate-form'), 'change', () => {
        showGenerationCost();
        const world = doc.getElementById('atlas-generate-world');
        const format = doc.getElementById('atlas-generate-world-format');
        const projection = doc.getElementById('atlas-generate-projection');
        syncSubjectControls();
        if (format) format.disabled = !world?.checked;
        if (projection) projection.disabled = !world?.checked || format?.value === 'rectangular';
      });
      listen(doc.getElementById('atlas-plates-cue'), 'click', () => {
        doc.querySelector('#tab-atlas .atlas-layout > .side-panel')
          ?.scrollIntoView({ block: 'start', inline: 'nearest' });
      });
      listen(zoomIn, 'click', () => nudgeAtlasZoom(1.25));
      listen(zoomOut, 'click', () => nudgeAtlasZoom(0.8));
      listen(zoomFit, 'click', fitAtlasPlate);
      listen(doc.getElementById('atlas-zoom-actual'), 'click', actualAtlasSize);
      const collections = doc.getElementById('atlas-collections');
      listen(collections, 'click', event => {
        const tab = event.target.closest('[data-atlas-collection]');
        if (tab) selectCollection(tab.dataset.atlasCollection);
      });
      listen(collections, 'keydown', event => {
        if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
        const tabs = Array.from(collections.querySelectorAll('[data-atlas-collection]')).filter(tab => !tab.hidden);
        const current = tabs.indexOf(event.target.closest('[data-atlas-collection]'));
        if (current < 0) return;
        event.preventDefault();
        const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
          : (current + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
        selectCollection(tabs[next].dataset.atlasCollection, true);
      });
      listen(packs, 'click', event => {
        const preview = event.target.closest('[data-pack-view]');
        if (preview) {
          previewCartographerView(
            preview.dataset.packPreview, preview.dataset.packView, preview);
          return;
        }
        const apply = event.target.closest('[data-pack-apply]');
        if (apply) applyCartographerPack(apply.dataset.packApply);
      });
      // The wheel zooms about the pointer, as the World map's does; a
      // trackpad pinch arrives as a wheel with Ctrl held, finer grained.
      listen(viewport, 'wheel', event => {
        if (!atlasView.naturalW) return;
        event.preventDefault();
        const rate = event.ctrlKey ? 0.01 : 0.0022;
        const lines = event.deltaMode === 1 ? 16 : 1;
        nudgeAtlasZoom(Math.exp(-event.deltaY * lines * rate), event.clientX, event.clientY);
      }, { passive: false });
      const stage = doc.getElementById('atlas-plate-scroll');
      listen(stage, 'keydown', atlasStageKey);
      listen(stage, 'pointerdown', atlasPointerDown);
      listen(stage, 'pointermove', atlasPointerMove);
      listen(stage, 'pointerup', atlasPointerUp);
      listen(stage, 'pointercancel', atlasPointerUp);
      // A pan moves the view: its closer look follows once it rests.
      listen(stage, 'scroll', () => {
        if (atlasView.zoom) detail?.layout(atlasView.zoom, fitZoomForPlate());
      }, { passive: true });
      listen(win, 'resize', () => {
        if (doc.getElementById('tab-atlas')?.classList.contains('active')) {
          if (!atlasView.zoom) applyAtlasZoom();
        }
      });
      /* The stage also changes size without the window: hiding the plates
         column, or a plate that loaded while the Atlas was not on screen
         (and measured a zero-width stage). Fit follows the stage itself. */
      if (viewport && typeof win.ResizeObserver === 'function') {
        stageObserver = new win.ResizeObserver(() => {
          if (!atlasView.zoom && viewport.clientWidth) applyAtlasZoom();
        });
        stageObserver.observe(viewport);
      }
      return controller;
    }

    function dispose() {
      cancelRectangle();
      pendingLabelRefresh = null;
      stageObserver?.disconnect?.();
      stageObserver = null;
      loadVersion += 1;
      removeListeners(renderListeners);
      removeListeners(ownedListeners);
      detail?.dispose();
      detail = null;
      pointers.clear();
      pinch = null;
      const image = doc.getElementById?.('atlas-plate-img');
      if (image) image.onload = null;
      initialized = false;
    }

    async function openReview({file, variant, missing}, worldId) {
      await loadAtlasPlates();
      if (state.activeWorldId !== worldId || sheetView.worldId !== worldId) throw new Error(t('The atlas changed. Refresh Project review.'));
      selectCollection('plates');
      if (missing) {
        const form = doc.getElementById('atlas-generate-form');
        const disclosure = form?.closest('details');
        if (disclosure) disclosure.open = true;
        form?.scrollIntoView({block: 'nearest'});
        doc.getElementById('atlas-generate-world')?.focus();
        return;
      }
      const sheet = sheetView.sheets.find(row => row.variants[variant]?.file === file);
      if (!sheet) throw new Error(t('This sheet is no longer available. Refresh Project review.'));
      sheetView.kind = 'all'; sheetView.query = ''; sheetView.review = false;
      setLettering(variant); showSheet(sheet.source);
      const status = doc.getElementById('atlas-sheet-status');
      if (status) { status.tabIndex = -1; status.scrollIntoView({block: 'nearest'}); status.focus(); }
    }

    const controller = Object.freeze({
      rectanglePoint,cancelRectangle,
      init: setupAtlasViewer,
      render: loadAtlasPlates,
      dispose,
      load: loadAtlasPlates,
      openReview,
      refreshLabels: refreshAtlasLabels,
      redrawPlates: redrawAtlasPlates,
      armPlateRectangle: () => armRectangle('plate'),
      fit: fitAtlasPlate,
      relayout: relayoutAtlasPlate,
      show: showAtlasPlate,
      renderDeferredCard: renderAtlasDeferredCard,
      renderMissingVariantCard: renderMissingAtlasVariantCard,
      renderFreshnessCard: renderAtlasFreshnessCard,
    });
    return controller;
  }

  /* Whether opening the Atlas draws a world's plates at draft quality: a
     world with nothing drawn yet, the Atlas on screen, once per world. Not
     a region world: its plates are its region's, and the planet's waiting
     plates are the hidden host's -- opening its Atlas drew twelve of them
     behind the region's own (QA116S turn 3). */
  return { create };
}));
