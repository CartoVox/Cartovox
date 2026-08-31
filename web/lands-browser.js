/*
 * Atlas Studio Lands browser.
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

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const elements = context.elements || {};
    const request = context.fetch;
    const displayUnit = context.displayUnit || (() => '—');
    const displayUnitRange = context.displayUnitRange || (() => '—');
    const renderProductState = context.renderProductState || (() => null);
    const switchTab = context.switchTab || (() => {});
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
      if (value === null || value === undefined || value === '') return null;
      const number = Number(value);
      if (!Number.isFinite(number)) return null;
      return number.toLocaleString(undefined, {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      });
    }

    function formatLandCoordinate(value, positive, negative) {
      const number = Number(value);
      if (!Number.isFinite(number)) return null;
      return `${Math.abs(number).toFixed(3)}° ${number >= 0 ? positive : negative}`;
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
        createLandElement('dt', 'land-fact-label', label),
        createLandElement('dd', 'land-fact-value', value == null ? 'Not recorded' : value),
      );
      grid.append(fact);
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
        createLandElement('p', 'eyebrow', 'Measured natural regions'),
        createLandElement('h1', '', 'Lands'),
        createLandElement(
          'p', 'lands-intro',
          'A gazetteer of contiguous landscapes the saved simulation found. These are physical regions, not political realms or author-drawn child maps.',
        ),
        createLandElement(
          'p', 'lands-count',
          state.codexSearchQuery
            ? `${visibleCount.toLocaleString()} of ${regions.length.toLocaleString()} regions match this search.`
            : `${regions.length.toLocaleString()} named regions, grouped by landform and ordered by area.`,
        ),
      );
      root.append(header);

      if (!visibleCount) {
        root.append(createLandElement(
          'p', 'lands-empty',
          'No natural region matches this search. Try a name, landform, or character such as arid or frozen.',
        ));
        elements.dossierContent.replaceChildren(root);
        return;
      }

      groups.forEach(group => {
        const section = createLandElement('section', 'landform-group');
        const heading = createLandElement(
          'h2', '', LAND_FORM_LABELS[group.key] || humanizeLandValue(group.key));
        const count = createLandElement(
          'span', 'landform-count', group.regions.length.toLocaleString());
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
              `${humanizeLandValue(region.label)} · ${region.area_km2 == null ? 'unknown' : displayUnit('area-km2', region.area_km2, 0)}`,
            ),
          );
          item.append(button);
          list.append(item);
        });
        section.append(list);
        root.append(section);
      });
      elements.dossierContent.replaceChildren(root);
    }

    function renderLandRegionDetail(detail) {
      const root = createLandElement('article', 'lands-browser land-detail');
      const back = createLandElement('button', 'land-back-button', 'Back to all lands');
      back.type = 'button';
      back.setAttribute('data-land-index', 'true');
      root.append(back);

      const header = createLandElement('header', 'land-detail-head');
      header.append(
        createLandElement('p', 'eyebrow', humanizeLandValue(detail.label)),
        createLandElement('h1', '', landRegionName(detail)),
        createLandElement(
          'p', 'lands-intro',
          'A natural region measured from the saved world. Its boundary follows the simulated ground; it is not a realm, a regional lens, or an author annotation.',
        ),
      );
      root.append(header);

      const regionLatitude = Number(detail.centroid?.latitude_deg);
      const regionLongitude = Number(detail.centroid?.longitude_deg);
      if (Number.isFinite(regionLatitude) && Number.isFinite(regionLongitude)) {
        const actions = createLandElement('div', 'land-detail-actions');
        [
          ['land-show-map', 'Show on natural-regions map'],
          ['land-open-lens', 'Open Regional Lens here'],
        ].forEach(([action, label]) => {
          const button = createLandElement('button', 'land-detail-action', label);
          button.type = 'button';
          button.setAttribute('data-ui-action', action);
          button.setAttribute('data-latitude', String(regionLatitude));
          button.setAttribute('data-longitude', String(regionLongitude));
          actions.append(button);
        });
        root.append(actions);
      }

      const identity = createLandElement('section', 'land-detail-section');
      identity.append(createLandElement('h2', '', 'What it is made of'));
      const identityFacts = createLandElement('dl', 'land-fact-grid');
      addLandFact(identityFacts, 'Landform', humanizeLandValue(detail.landform));
      addLandFact(identityFacts, 'Dominant biome', detail.dominant_biome?.name);
      addLandFact(identityFacts, 'Dominant bedrock', detail.dominant_bedrock?.name);
      addLandFact(identityFacts, 'Isolated landmass', detail.isolated == null
        ? null : detail.isolated ? 'Yes' : 'No');
      identity.append(identityFacts);
      root.append(identity);

      const measured = createLandElement('section', 'land-detail-section');
      measured.append(createLandElement('h2', '', 'What happens there'));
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
          ? null : `${formatLandNumber(detail.moisture_index, 3)} · unitless index`);
      addLandFact(measuredFacts, 'Distance to coast',
        formatLandNumber(detail.coast_distance_km, 1) == null
          ? null : displayUnit('distance-km', detail.coast_distance_km, 1, { fixed: true }));
      const latitudeText = formatLandCoordinate(
        detail.centroid?.latitude_deg, 'N', 'S');
      const longitudeText = formatLandCoordinate(
        detail.centroid?.longitude_deg, 'E', 'W');
      addLandFact(measuredFacts, 'Centroid', latitudeText && longitudeText
        ? `${latitudeText}, ${longitudeText}` : null);
      measured.append(measuredFacts);
      root.append(measured);

      const neighbours = createLandElement('section', 'land-detail-section');
      neighbours.append(createLandElement('h2', '', 'Neighbours'));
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
          'p', 'lands-empty', 'No neighbouring natural region is recorded.'));
      }
      neighbours.append(neighbourList);
      root.append(neighbours);

      const record = createLandElement('section', 'land-detail-section land-record');
      record.append(createLandElement('h2', '', 'Record'));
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
        ? `Statistics are measured over ${cells || 'the region’s'} saved simulation cells at this world’s saved resolution. The simulation did not create features below one saved cell.`
        : `Statistics are measured over ${cells || 'the region’s'} saved simulation cells at this world’s resolution of about ${displayUnit('distance-km', resolution, 1)} per cell. The simulation did not create features below one saved cell.`;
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
          recovery: 'The world and its Codex remain unchanged. Retry the saved gazetteer request.',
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
      humanizeValue: humanizeLandValue,
      formatNumber: formatLandNumber,
    });
    return controller;
  }

  return { create };
}));
