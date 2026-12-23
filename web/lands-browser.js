/*
 * CartoVox Lands browser.
 *
 * Physiography is simulation-owned. This module presents the saved natural
 * region gazetteer, loads measured region details, and owns Lands navigation.
 */
(function attachAtlasLandsBrowser(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasLandsBrowser = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function landsBrowserModule() {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const Formatting = typeof module !== 'undefined' && module.exports
    ? require('./formatting.js') : globalThis.AtlasFormatting;

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const elements = context.elements || {};
    const request = context.fetch;
    const displayUnit = context.displayUnit || (() => '—');
    const displayUnitRange = context.displayUnitRange || (() => '—');
    const renderProductState = context.renderProductState || (() => null);
    const switchTab = context.switchTab || (() => {});
    /* Renaming goes through the lore editor's durable override path, so a
       hill renamed here survives regeneration like a realm renamed there. */
    const renameRegion = context.renameRegion || null;
    const ownedListeners = [];
    let initialized = false;

    function listen(target, type, handler, options) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, handler, options);
      ownedListeners.push({ target, type, handler, options });
    }

    const LAND_FORM_ORDER = Object.freeze([
      'mountains', 'hills', 'plateau', 'basin', 'plain', 'coastal_plain',
      'river_corridor',
    ]);
    const LAND_FORM_LABELS = Object.freeze({
      mountains: 'Mountains',
      hills: 'Hills',
      plateau: 'Plateaux',
      basin: 'Basins',
      plain: 'Plains',
      coastal_plain: 'Coastal plains',
      river_corridor: 'River corridors',
    });

    function landformLabel(key) {
      return LAND_FORM_LABELS[key] || humanizeLandValue(key);
    }

    function humanizeLandValue(value) {
      const text = String(value || '').trim().replaceAll('_', ' ');
      return text ? text.charAt(0).toUpperCase() + text.slice(1) : 'Not recorded';
    }

    function landRegionName(region) {
      return String(region?.name || region?.label || region?.id || 'Unnamed region');
    }

    function groupLandRegions(regions, query = '') {
      const needle = String(query || '').trim().toLowerCase();
      const candidates = (Array.isArray(regions) ? regions : [])
        .filter(region => region && typeof region === 'object' && region.id != null)
        .filter(region => !needle || [
          region.name, region.label, region.landform, region.character,
        ].some(value => String(value || '').toLowerCase().includes(needle)))
        .sort((left, right) => {
          const areaDifference = Number(right.area_km2 || 0) - Number(left.area_km2 || 0);
          return areaDifference || landRegionName(left).localeCompare(landRegionName(right));
        });
      const grouped = new Map();
      candidates.forEach(region => {
        const key = String(region.landform || 'unclassified');
        if (!grouped.has(key)) grouped.set(key, []);
        grouped.get(key).push(region);
      });
      const order = new Map(LAND_FORM_ORDER.map((key, index) => [key, index]));
      return [...grouped.entries()]
        .sort(([left], [right]) => {
          const leftOrder = order.has(left) ? order.get(left) : LAND_FORM_ORDER.length;
          const rightOrder = order.has(right) ? order.get(right) : LAND_FORM_ORDER.length;
          return leftOrder - rightOrder || left.localeCompare(right);
        })
        .map(([key, groupedRegions]) => ({ key, regions: groupedRegions }));
    }

    function createLandElement(tag, className = '', text = null) {
      const node = doc.createElement(tag);
      if (className) node.className = className;
      if (text !== null) node.textContent = String(text);
      return node;
    }

    function formatLandNumber(value, digits = 0) {
      const shown = Formatting.number(value, {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      });
      return shown === '—' ? null : shown;
    }

    function formatLandCoordinate(value, positive, negative) {
      const number = Number(value);
      if (!Number.isFinite(number)) return null;
      return `${decimalText(Math.abs(number).toFixed(3))}° ${number >= 0 ? positive : negative}`;
    }

    /* A land's centre: km from the hub on a disc, km from the middle on a
       flat sheet, degrees on a globe. */
    function landCentroidText(lat, lon) {
      const point = { lat: Number(lat), lon: Number(lon) };
      if (!Number.isFinite(point.lat) || !Number.isFinite(point.lon)) return null;
      const onDisc = globalThis.AtlasMapGeometry?.discPointText?.(point);
      if (onDisc) return onDisc;
      const sheet = globalThis.AtlasFlatSheet;
      if (sheet && Number(sheet.width_km) > 0 && Number(sheet.height_km) > 0) {
        const east = (point.lon + 180) / 360 * Number(sheet.width_km) - Number(sheet.width_km) / 2;
        const north = point.lat / 90 * (Number(sheet.height_km) / 2);
        const values = { east: Math.round(Math.abs(east)), north: Math.round(Math.abs(north)) };
        if (east >= 0) {
          return north >= 0
            ? t('{east} km east and {north} km north of the middle', values)
            : t('{east} km east and {north} km south of the middle', values);
        }
        return north >= 0
          ? t('{east} km west and {north} km north of the middle', values)
          : t('{east} km west and {north} km south of the middle', values);
      }
      const latitudeText = formatLandCoordinate(point.lat, 'N', 'S');
      const longitudeText = formatLandCoordinate(point.lon, 'E', 'W');
      return latitudeText && longitudeText ? `${latitudeText}, ${longitudeText}` : null;
    }

    function currentLandResolutionKm() {
      const view = state.mapCatalog.find(row => row.id === 'natural_regions');
      const value = view?.resolution?.km_per_cell
        ?? view?.resolution?.honesty?.simulation?.km_per_cell;
      return Number.isFinite(Number(value)) ? Number(value) : null;
    }

    function addLandFact(grid, label, value) {
      const fact = createLandElement('div', 'land-fact');
      fact.append(
        createLandElement('dt', 'land-fact-label', t(label)),
        createLandElement('dd', 'land-fact-value', value == null ? t('Not recorded') : value),
      );
      grid.append(fact);
    }

    function createRenameButton(region, label) {
      const button = createLandElement('button', 'land-rename-button', label);
      button.type = 'button';
      button.setAttribute('data-land-rename', String(region.id));
      button.setAttribute('data-land-name', landRegionName(region));
      button.setAttribute('aria-label', t('Rename {name}', { name: landRegionName(region) }));
      return button;
    }

    /* The name is edited in place: the chip gives way to a field with Save
       and Cancel, and the whole page re-renders from the saved report once
       the rename has been applied, so nothing here guesses at the result. */
    function openRenameForm(trigger) {
      const regionId = trigger.getAttribute('data-land-rename');
      const host = trigger.parentElement;
      if (!regionId || !host || host.querySelector?.('.land-rename-form')) return;
      const form = createLandElement('div', 'land-rename-form');
      form.setAttribute('role', 'group');
      form.setAttribute('aria-label', t('Rename this natural region'));
      const input = createLandElement('input');
      input.type = 'text';
      input.value = trigger.getAttribute('data-land-name') || '';
      input.maxLength = 80;
      input.setAttribute('aria-label', t('New region name'));
      const save = createLandElement('button', 'btn btn-primary btn-sm', t('Save'));
      save.type = 'button';
      save.setAttribute('data-land-rename-save', regionId);
      const cancel = createLandElement('button', 'btn btn-ghost btn-sm', t('Cancel'));
      cancel.type = 'button';
      cancel.setAttribute('data-land-rename-cancel', 'true');
      const status = createLandElement('span', 'land-rename-status', '');
      status.setAttribute('role', 'status');
      form.append(input, save, cancel, status);
      input.defaultValue = input.value;
      globalThis.CartovoxRecords?.preview(form, state, input, true);
      if (context.suggestNames) {
        const suggest = createLandElement('button', 'btn btn-ghost btn-sm', t('Suggest names'));
        suggest.type = 'button';
        suggest.addEventListener('click', () => context.suggestNames({bucket: 'regions', target: regionId, name: input.value}, candidate => {
          if (!form.isConnected || form.dataset.saving === 'true') return;
          input.value = candidate.name;
          status.textContent = t('Save to keep this name.');
          input.focus?.();
        }));
        form.append(suggest);
      }
      input.addEventListener('keydown', event => {
        if (event.key === 'Enter') { event.preventDefault(); submitRenameForm(form); }
        if (event.key === 'Escape') { event.preventDefault(); closeRenameForm(form); }
      });
      trigger.hidden = true;
      host.append(form);
      input.focus?.();
      input.select?.();
    }

    function closeRenameForm(form) {
      const host = form?.parentElement;
      form?.remove?.();
      host?.querySelectorAll?.('[data-land-rename]').forEach(button => { button.hidden = false; });
    }

    async function submitRenameForm(form) {
      const input = form.querySelector('input');
      const save = form.querySelector('[data-land-rename-save]');
      const status = form.querySelector('.land-rename-status');
      const regionId = save?.getAttribute('data-land-rename-save');
      const name = String(input?.value || '').trim();
      if (!regionId || !name || !renameRegion) return;
      if (form.dataset.saving === 'true') return;
      form.dataset.saving = 'true';
      form.querySelectorAll('input, button').forEach(node => { node.disabled = true; });
      if (status) status.textContent = t('Saving…');
      let saved = false;
      try {
        saved = await renameRegion(regionId, name);
      } catch (_error) {
        saved = false;
      }
      if (saved) {
        globalThis.CartovoxRecords?.renamed(state, input.defaultValue, name);
        return;
      }
      form.dataset.saving = 'false';
      form.querySelectorAll('input, button').forEach(node => { node.disabled = false; });
      if (status) status.textContent = t('The name could not be saved. The world is unchanged.');
    }

    function renderLandMessage(title, message, options = {}) {
      const lower = String(title || '').toLowerCase();
      const kind = options.kind || (lower.startsWith('reading') ? 'loading'
        : lower.includes('unavailable') ? 'failed' : 'empty');
      const action = options.retry
        ? { label: 'Retry Lands', className: 'btn btn-primary',
            dataset: { uiAction: 'retry-lands' } }
        : options.back
          ? { label: 'Back to all lands', className: 'btn btn-ghost land-back-button',
              dataset: { landIndex: 'true' } }
          : null;
      const root = renderProductState(elements.dossierContent, {
        kind,
        title,
        detail: message,
        recovery: options.recovery || '',
        action,
      });
      root?.classList.add('lands-browser', 'land-message');
    }

    function renderLandGazetteer(report) {
      const regions = Array.isArray(report?.regions) ? report.regions : [];
      const groups = groupLandRegions(regions, state.codexSearchQuery);
      const visibleCount = groups.reduce((total, group) => total + group.regions.length, 0);
      const root = createLandElement('article', 'lands-browser');
      const header = createLandElement('header', 'lands-index-head');
      header.append(
        createLandElement('p', 'eyebrow', t('Measured natural regions')),
        createLandElement('h1', '', t('Lands')),
        createLandElement(
          'p', 'lands-count',
          state.codexSearchQuery
            ? t('{count} of {total} regions match this search.', {
              count: Formatting.number(visibleCount), total: Formatting.number(regions.length) })
            : t('{count} named regions, grouped by landform and ordered by area.', {
              count: Formatting.number(regions.length) }),
        ),
      );
      root.append(header);

      if (!visibleCount) {
        root.append(createLandElement(
          'p', 'lands-empty',
          t('No natural region matches this search. Try a name, landform, or character such as arid or frozen.'),
        ));
        elements.dossierContent.replaceChildren(root);
        return;
      }

      groups.forEach(group => {
        const section = createLandElement('section', 'landform-group');
        const heading = createLandElement(
          'h2', '', LAND_FORM_LABELS[group.key] || humanizeLandValue(group.key));
        const count = createLandElement(
          'span', 'landform-count', Formatting.number(group.regions.length));
        heading.append(count);
        section.append(heading);
        const list = createLandElement('ul', 'land-region-list');
        group.regions.forEach(region => {
          const item = createLandElement('li');
          const button = createLandElement('button', 'land-region-button');
          button.type = 'button';
          button.setAttribute('data-land-region', String(region.id));
          button.append(
            createLandElement('span', 'land-region-name', landRegionName(region)),
            createLandElement(
              'span', 'land-region-meta',
              `${humanizeLandValue(region.label)} · ${region.area_km2 == null ? t('unknown') : displayUnit('area-km2', region.area_km2, 0)}`,
            ),
          );
          item.append(button);
          if (renameRegion) item.append(createRenameButton(region, t('Rename')));
          list.append(item);
        });
        section.append(list);
        root.append(section);
      });
      elements.dossierContent.replaceChildren(root);
    }

    function renderLandRegionDetail(detail) {
      const root = createLandElement('article', 'lands-browser land-detail');
      const back = createLandElement('button', 'land-back-button', t('Back to all lands'));
      back.type = 'button';
      back.setAttribute('data-land-index', 'true');
      root.append(back);

      const header = createLandElement('header', 'land-detail-head');
      header.append(
        createLandElement('p', 'eyebrow', humanizeLandValue(detail.label)),
        createLandElement('h1', '', landRegionName(detail)),
      );
      if (renameRegion) header.append(createRenameButton(detail, t('Rename this region')));
      root.append(header);

      const regionLatitude = Number(detail.centroid?.latitude_deg ?? NaN);
      const regionLongitude = Number(detail.centroid?.longitude_deg ?? NaN);
      if (Number.isFinite(regionLatitude) && Number.isFinite(regionLongitude)) {
        const actions = createLandElement('div', 'land-detail-actions');
        [
          ['land-show-map', t('Show on natural-regions map')],
          ['land-open-lens', t('Open area preview')],
        ].forEach(([action, label]) => {
          const button = createLandElement('button', 'land-detail-action', label);
          button.type = 'button';
          button.setAttribute('data-ui-action', action);
          button.setAttribute('data-latitude', String(regionLatitude));
          button.setAttribute('data-longitude', String(regionLongitude));
          button.setAttribute('data-region-name', landRegionName(detail));
          actions.append(button);
        });
        root.append(actions);
      }

      const identity = createLandElement('section', 'land-detail-section');
      identity.append(createLandElement('h2', '', t('What it is made of')));
      const identityFacts = createLandElement('dl', 'land-fact-grid');
      addLandFact(identityFacts, 'Landform', humanizeLandValue(detail.landform));
      addLandFact(identityFacts, 'Dominant biome', detail.dominant_biome?.name);
      addLandFact(identityFacts, 'Dominant bedrock', detail.dominant_bedrock?.name);
      addLandFact(identityFacts, 'Isolated landmass', detail.isolated == null
        ? null : detail.isolated ? t('Yes') : t('No'));
      identity.append(identityFacts);
      root.append(identity);

      const measured = createLandElement('section', 'land-detail-section');
      measured.append(createLandElement('h2', '', t('What happens there')));
      const measuredFacts = createLandElement('dl', 'land-fact-grid');
      addLandFact(measuredFacts, 'Character', humanizeLandValue(detail.character));
      addLandFact(measuredFacts, 'Area', formatLandNumber(detail.area_km2, 1) == null
        ? null : displayUnit('area-km2', detail.area_km2, 1, { fixed: true }));
      addLandFact(measuredFacts, 'Share of land', formatLandNumber(
        Number(detail.area_share) * 100, 2) == null
        ? null : `${formatLandNumber(Number(detail.area_share) * 100, 2)}%`);
      addLandFact(measuredFacts, 'Elevation range',
        formatLandNumber(detail.elevation_m?.min, 1) == null
          || formatLandNumber(detail.elevation_m?.max, 1) == null
          ? null
          : displayUnitRange('length-m', [detail.elevation_m.min, detail.elevation_m.max], 1, { fixed: true }));
      addLandFact(measuredFacts, 'Median elevation',
        formatLandNumber(detail.elevation_m?.median, 1) == null
          ? null : displayUnit('length-m', detail.elevation_m.median, 1, { fixed: true }));
      addLandFact(measuredFacts, 'Regional relief',
        formatLandNumber(detail.relief_m, 1) == null
          ? null : displayUnit('length-m', detail.relief_m, 1, { fixed: true }));
      addLandFact(measuredFacts, 'Mean temperature',
        formatLandNumber(detail.temperature_c, 2) == null
          ? null : displayUnit('temperature-c', detail.temperature_c, 2, { fixed: true }));
      addLandFact(measuredFacts, 'Moisture index',
        formatLandNumber(detail.moisture_index, 3) == null
          ? null : t('{value} · unitless index', { value: formatLandNumber(detail.moisture_index, 3) }));
      addLandFact(measuredFacts, 'Distance to coast',
        formatLandNumber(detail.coast_distance_km, 1) == null
          ? null : displayUnit('distance-km', detail.coast_distance_km, 1, { fixed: true }));
      addLandFact(measuredFacts, 'Centroid', landCentroidText(
        detail.centroid?.latitude_deg, detail.centroid?.longitude_deg));
      measured.append(measuredFacts);
      root.append(measured);

      const neighbours = createLandElement('section', 'land-detail-section');
      neighbours.append(createLandElement('h2', '', t('Neighbours')));
      const neighbourList = createLandElement('div', 'land-neighbour-list');
      (Array.isArray(detail.neighbours) ? detail.neighbours : []).forEach(neighbour => {
        if (!neighbour?.id) return;
        const button = createLandElement(
          'button', 'land-neighbour-button',
          neighbour.name || neighbour.label || neighbour.id);
        button.type = 'button';
        button.setAttribute('data-land-region', String(neighbour.id));
        neighbourList.append(button);
      });
      if (!neighbourList.childElementCount) {
        neighbourList.append(createLandElement(
          'p', 'lands-empty', t('No neighbouring natural region is recorded.')));
      }
      neighbours.append(neighbourList);
      root.append(neighbours);
      globalThis.CartovoxRecords?.land(header, detail, neighbours);

      const record = createLandElement('section', 'land-detail-section land-record');
      record.append(createLandElement('h2', '', t('Record')));
      const recordFacts = createLandElement('dl', 'land-fact-grid');
      addLandFact(recordFacts, 'Stable region ID', detail.id);
      addLandFact(recordFacts, 'Naming vocabulary', humanizeLandValue(detail.naming_kind));
      addLandFact(recordFacts, 'Saved cells', formatLandNumber(detail.cells));
      record.append(recordFacts);
      root.append(record);

      const resolution = currentLandResolutionKm();
      const cells = formatLandNumber(detail.cells);
      const honesty = createLandElement('p', 'land-honesty');
      honesty.textContent = resolution == null
        ? (cells ? t('Statistics are measured over {cells} saved simulation cells at this world’s saved resolution. The simulation did not create features below one saved cell.', { cells })
          : t('Statistics are measured over the region’s saved simulation cells at this world’s saved resolution. The simulation did not create features below one saved cell.'))
        : (cells ? t('Statistics are measured over {cells} saved simulation cells at this world’s resolution of about {size} per cell. The simulation did not create features below one saved cell.', { cells, size: displayUnit('distance-km', resolution, 1) })
          : t('Statistics are measured over the region’s saved simulation cells at this world’s resolution of about {size} per cell. The simulation did not create features below one saved cell.', { size: displayUnit('distance-km', resolution, 1) }));
      root.append(honesty);
      elements.dossierContent.replaceChildren(root);
    }

    async function loadLandGazetteer(force = false) {
      if (!state.activeWorldId) return;
      const worldId = state.activeWorldId;
      if (!force && state.landGazetteer?.worldId === worldId) return;
      if (state.landGazetteerLoadingWorldId === worldId) return;
      state.landGazetteerLoadingWorldId = worldId;
      try {
        const response = await request(
          `/api/worlds/${encodeURIComponent(worldId)}/physiography`,
          { cache: 'no-store' });
        const payload = await response.json();
        if (state.activeWorldId !== worldId) return;
        state.landGazetteer = response.ok
          ? { worldId, available: true, report: payload }
          : { worldId, available: false,
              error: payload.error || 'Natural regions are unavailable.' };
      } catch (error) {
        if (state.activeWorldId !== worldId) return;
        state.landGazetteer = {
          worldId, available: false,
          error: `Could not read the natural-region gazetteer: ${error.message}`,
        };
      } finally {
        if (state.landGazetteerLoadingWorldId === worldId) {
          state.landGazetteerLoadingWorldId = null;
        }
        if (state.activeWorldId === worldId && state.activeCodexView === 'lands') {
          renderLandsView();
        }
      }
    }

    async function loadLandRegionDetail(regionId) {
      if (!state.activeWorldId || !regionId) return;
      const worldId = state.activeWorldId;
      const key = `${worldId}:${regionId}`;
      if (state.landRegionDetails.has(key) || state.landRegionLoading.has(key)) return;
      state.landRegionLoading.add(key);
      try {
        const response = await request(
          `/api/worlds/${encodeURIComponent(worldId)}/physiography/${encodeURIComponent(regionId)}`,
          { cache: 'no-cache' });
        const payload = await response.json();
        if (state.activeWorldId !== worldId) return;
        state.landRegionDetails.set(key, response.ok
          ? { detail: payload }
          : { error: payload.error || 'Natural region not found.' });
      } catch (error) {
        if (state.activeWorldId !== worldId) return;
        state.landRegionDetails.set(key, {
          error: `Could not read this natural region: ${error.message}`,
        });
      } finally {
        state.landRegionLoading.delete(key);
        if (state.activeWorldId === worldId
            && state.activeCodexView === 'lands'
            && state.activeLandRegionId === regionId) {
          renderLandsView();
        }
      }
    }

    function openLandRegion(regionId) {
      if (!regionId) return;
      state.activeCodexView = 'lands';
      state.activeLandRegionId = String(regionId);
      doc.querySelectorAll('.codex-nav-link')
        .forEach(link => link.classList.toggle('active', link.dataset.view === 'lands'));
      renderLandsView();
    }

    function showLandRegionPage(regionId) {
      if (!regionId) return;
      switchTab('dossier');
      openLandRegion(regionId);
    }

    function renderLandsView() {
      if (!state.activeWorldId) {
        renderLandMessage(
          'Lands need a saved world',
          'Open a saved world to read its measured natural regions.',
          { kind: 'unavailable' });
        return;
      }
      const gazetteer = state.landGazetteer;
      if (!gazetteer || gazetteer.worldId !== state.activeWorldId) {
        renderLandMessage(
          'Reading Lands',
          'Loading the saved natural-region gazetteer and its measured regions.',
          { kind: 'loading' });
        loadLandGazetteer();
        return;
      }
      if (!gazetteer.available) {
        renderLandMessage('Lands could not be opened', gazetteer.error, {
          kind: 'failed',
          retry: true,
          recovery: 'The world and its Compendium remain unchanged. Retry the saved gazetteer request.',
        });
        return;
      }
      if (!state.activeLandRegionId) {
        renderLandGazetteer(gazetteer.report);
        return;
      }
      const key = `${state.activeWorldId}:${state.activeLandRegionId}`;
      const cached = state.landRegionDetails.get(key);
      if (cached?.detail) {
        renderLandRegionDetail(cached.detail);
        return;
      }
      if (cached?.error) {
        renderLandMessage('Region could not be opened', cached.error, {
          kind: 'failed', back: true,
          recovery: 'Return to the Lands index and choose another measured region.',
        });
        return;
      }
      renderLandMessage(
        'Reading region',
        'Resolving its measured ground and neighbours…',
        { kind: 'loading', back: true });
      loadLandRegionDetail(state.activeLandRegionId);
    }

    function retryLandGazetteer() {
      state.landGazetteer = null;
      renderLandsView();
    }

    function setupLandsBrowser() {
      if (initialized) return controller;
      initialized = true;
      listen(elements.dossierContent, 'click', event => {
        const renameTrigger = event.target?.closest?.('[data-land-rename]');
        if (renameTrigger && elements.dossierContent?.contains?.(renameTrigger)) {
          event.preventDefault();
          openRenameForm(renameTrigger);
          return;
        }
        const renameSave = event.target?.closest?.('[data-land-rename-save]');
        if (renameSave && elements.dossierContent?.contains?.(renameSave)) {
          event.preventDefault();
          submitRenameForm(renameSave.closest('.land-rename-form'));
          return;
        }
        const renameCancel = event.target?.closest?.('[data-land-rename-cancel]');
        if (renameCancel && elements.dossierContent?.contains?.(renameCancel)) {
          event.preventDefault();
          closeRenameForm(renameCancel.closest('.land-rename-form'));
          return;
        }
        const landIndex = event.target?.closest?.('[data-land-index]');
        if (landIndex && elements.dossierContent?.contains?.(landIndex)) {
          event.preventDefault();
          state.activeLandRegionId = null;
          renderLandsView();
          return;
        }
        const landRegion = event.target?.closest?.('[data-land-region]');
        if (landRegion && elements.dossierContent?.contains?.(landRegion)) {
          event.preventDefault();
          openLandRegion(landRegion.getAttribute('data-land-region'));
        }
      });
      return controller;
    }

    function dispose() {
      while (ownedListeners.length) {
        const listener = ownedListeners.pop();
        listener.target.removeEventListener?.(
          listener.type, listener.handler, listener.options);
      }
      initialized = false;
    }

    const controller = Object.freeze({
      init: setupLandsBrowser,
      render: renderLandsView,
      dispose,
      retry: retryLandGazetteer,
      load: loadLandGazetteer,
      loadRegion: loadLandRegionDetail,
      openRegion: openLandRegion,
      showRegionPage: showLandRegionPage,
      groupRegions: groupLandRegions,
      landformLabel,
      humanizeValue: humanizeLandValue,
      formatNumber: formatLandNumber,
    });
    return controller;
  }

  return { create };
}));
