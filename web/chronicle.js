(function attachAtlasChronicle(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasChronicle = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function chronicleModule() {
  'use strict';

  function create(context = {}) {
    const document = context.document || {};
    const state = context.state || {};
    const request = context.fetch;
    const escapeHtml = context.escapeHtml || (value => String(value ?? ''));
    const mapViewUrl = context.mapViewUrl || (view => view?.url || '');
    const travelSvgGeometry = context.travelSvgGeometry || (() => []);
    const annotations = context.annotations
      || (typeof globalThis !== 'undefined' ? globalThis.AtlasMapAnnotations : null)
      || (typeof require === 'function' ? require('./map-annotations.js') : null);
    const planetRadiusKm = () => Number(state.activeWorldData?.summary?.planet?.radius_km) || 6371;
    const formatKm = km => (typeof context.displayUnit === 'function'
      ? context.displayUnit('distance-km', km, 0) : `${Math.round(km).toLocaleString()} km`);
    const formatKm2 = km2 => (typeof context.displayUnit === 'function'
      ? context.displayUnit('area-km2', km2, 0) : `${Math.round(km2).toLocaleString()} km²`);
    /* What an event covers, from the same measurement every mark shares. */
    function eventMeasure(event) {
      const geometry = event.geometry || {};
      const measured = annotations.measure(
        { kind: geometry.type, points: geometry.type === 'point' ? [] : (geometry.coordinates || []) },
        planetRadiusKm());
      if (measured.area_km2) return ` · ${formatKm2(measured.area_km2)}`;
      if (measured.length_km) return ` · ${formatKm(measured.length_km)}`;
      return '';
    }
    const requestTextInput = context.requestTextInput || (async () => null);
    const requestConfirmation = context.requestConfirmation || (async () => false);
    const skippedRecordNote = context.skippedRecordNote || (() => '');
    const setIntervalTimer = context.setInterval
      || ((...args) => globalThis.setInterval(...args));
    const clearIntervalTimer = context.clearInterval
      || (timer => globalThis.clearInterval(timer));
    let initialized = false;
    const ownedListeners = [];

    function listen(target, type, handler, options) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, handler, options);
      ownedListeners.push({ target, type, handler, options });
    }

function chronicleElements() {
  return {
    initialize: document.getElementById('chronicle-initialize'),
    addEra: document.getElementById('chronicle-add-era'),
    sync: document.getElementById('chronicle-sync'),
    editor: document.getElementById('chronicle-editor'),
    eraSelect: document.getElementById('chronicle-era-select'),
    eraTitle: document.getElementById('chronicle-era-title'),
    eraYear: document.getElementById('chronicle-era-year'),
    eraSummary: document.getElementById('chronicle-era-summary'),
    baseMap: document.getElementById('chronicle-base-map'),
    status: document.getElementById('chronicle-status'),
    heading: document.getElementById('chronicle-heading'),
    summary: document.getElementById('chronicle-summary'),
    play: document.getElementById('chronicle-play'),
    cumulative: document.getElementById('chronicle-cumulative'),
    image: document.getElementById('chronicle-map-image'),
    overlay: document.getElementById('chronicle-map-overlay'),
    empty: document.getElementById('chronicle-map-empty'),
    emptyTitle: document.getElementById('chronicle-empty-title'),
    emptyDetail: document.getElementById('chronicle-empty-detail'),
    emptyActions: document.getElementById('chronicle-empty-actions'),
    emptyInitialize: document.getElementById('chronicle-empty-initialize'),
    emptyAddEra: document.getElementById('chronicle-empty-add-era'),
    position: document.getElementById('chronicle-position'),
    year: document.getElementById('chronicle-year'),
    timeline: document.getElementById('chronicle-timeline'),
    events: document.getElementById('chronicle-events'),
    legend: document.getElementById('chronicle-legend'),
    eventType: document.getElementById('chronicle-event-type'),
    eventTitle: document.getElementById('chronicle-event-title'),
    eventDescription: document.getElementById('chronicle-event-description'),
    eventParticipants: document.getElementById('chronicle-event-participants'),
    eventGeometry: document.getElementById('chronicle-event-geometry'),
    eventPersistent: document.getElementById('chronicle-event-persistent'),
    startDrawing: document.getElementById('chronicle-start-drawing'),
    saveEvent: document.getElementById('chronicle-save-event'),
    drawStatus: document.getElementById('chronicle-draw-status'),
  };
}

function activeHistoricalEra() {
  const eras = state.historicalMapData?.eras || [];
  if (!eras.length) return null;
  state.historicalEraIndex = Math.max(0, Math.min(eras.length - 1, state.historicalEraIndex));
  return eras[state.historicalEraIndex];
}

function setChronicleStatus(message, isError = false) {
  const target = chronicleElements().status;
  if (!target) return;
  target.textContent = message || '';
  target.classList.toggle('is-error', Boolean(isError));
}

async function historicalMapCommand(command, options = {}) {
  if (!state.activeWorldId) throw new Error('Open a generated world first');
  const response = await request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/historical-map`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(command),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'Could not update the historical map');
  result.worldId = state.activeWorldId;
  state.historicalMapData = result;
  const activeIndex = result.eras.findIndex(row => row.id === result.active_era_id);
  if (activeIndex >= 0) state.historicalEraIndex = activeIndex;
  if (options.render !== false) renderChronicle();
  return result;
}

async function loadHistoricalMap(options = {}) {
  if (!document.getElementById('tab-chronicle')) return;
  if (!state.activeWorldId) {
    state.historicalMapData = null;
    renderChronicle();
    return;
  }
  if (state.historicalMapData?.worldId === state.activeWorldId && !options.force) {
    renderChronicle();
    return;
  }
  setChronicleStatus('Reading authored historical eras…');
  try {
    const response = await request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/historical-map`);
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Could not load historical map');
    result.worldId = state.activeWorldId;
    state.historicalMapData = result;
    const activeIndex = result.eras.findIndex(row => row.id === result.active_era_id);
    state.historicalEraIndex = activeIndex >= 0 ? activeIndex : Math.max(0, result.eras.length - 1);
    renderChronicle();
  } catch (error) {
    state.historicalMapData = null;
    renderChronicle();
    setChronicleStatus(error.message, true);
  }
}

function chronicleMapViews() {
  return (state.mapCatalog || []).filter(view =>
    view.available && view.layout === 'world-map' && view.url);
}

function chronicleEventGeometry(event, historical = false) {
  const geometry = event.geometry || {};
  const classes = `chronicle-event chronicle-${escapeHtml(event.type || 'other')}${historical ? ' is-persistent' : ''}`;
  // One renderer for every mark on a map: the same projection and seam
  // handling as a campaign track or a regional route.
  if (geometry.type === 'point' && geometry.coordinates?.length >= 2) {
    const [lon, lat] = geometry.coordinates;
    const label = event.title.length > 38 ? `${event.title.slice(0, 35)}…` : event.title;
    return annotations.pointMarkup(lon, lat, {
      className: classes, colourVar: annotations.COLOUR_VARIABLES.event, colour: event.colour,
      radius: 7, labelOffset: 11, label, title: event.description || event.title,
    });
  }
  if ((geometry.type === 'line' || geometry.type === 'area') && geometry.coordinates?.length >= 2) {
    return annotations.pathMarkup(geometry.coordinates, {
      line: classes, colourVar: annotations.COLOUR_VARIABLES.event, colour: event.colour,
      title: event.title, closed: geometry.type === 'area',
    });
  }
  return '';
}

function visibleChronicleEvents() {
  const eras = state.historicalMapData?.eras || [];
  const current = state.historicalEraIndex;
  const cumulative = chronicleElements().cumulative?.checked;
  const rows = [];
  eras.forEach((era, eraIndex) => {
    (era.events || []).forEach(event => {
      const acceptedHistory = event.canon_status !== 'generated_proposal';
      if (eraIndex === current || (cumulative && eraIndex < current
          && event.persistent && acceptedHistory)) {
        rows.push({ event, historical: eraIndex < current, era });
      }
    });
  });
  return rows;
}

function chronicleDraftMarkup() {
  const el = chronicleElements();
  const points = state.historicalDrawPoints;
  if (!points.length) return '';
  const geometry = el.eventGeometry?.value || 'point';
  const event = { title: 'Draft event', type: el.eventType?.value || 'other',
    colour: '#ffffff', geometry: { type: geometry,
      coordinates: geometry === 'point' ? points[0] : points } };
  const handles = points.map(point => {
    const { x, y } = annotations.projectWorld(point[0], point[1]);
    return `<circle class="chronicle-draft-point" cx="${x.toFixed(2)}" cy="${y.toFixed(2)}" r="4"></circle>`;
  }).join('');
  return chronicleEventGeometry(event) + handles;
}


/* A whole-world base sheet in the projection its catalogue view declares,
   without the data sheet's title band. The lens is set to match so tracks,
   events and pins land on the ground they name. */
function presentedSheet(url, view) {
  if (!url) return url;
  const projection = String(view?.projection?.id || 'equirectangular');
  (typeof window !== 'undefined' ? window : globalThis).AtlasMapProjection?.setActive?.(projection);
  return `${url}${url.includes('?') ? '&' : '?'}caption=0`;
}

function renderChronicleMap() {
  const data = state.historicalMapData;
  const era = activeHistoricalEra();
  const el = chronicleElements();
  if (!era || !state.activeWorldId) {
    el.image?.removeAttribute('src');
    if (el.overlay) el.overlay.innerHTML = '';
    if (el.emptyTitle) el.emptyTitle.textContent = state.activeWorldId
      ? 'Start this world’s Chronicle' : 'Open a generated world first';
    if (el.emptyDetail) el.emptyDetail.textContent = state.activeWorldId
      ? 'Initialize from Lore to preserve its timeline identities, or add an authored era from scratch. Either choice adds history without changing the simulation.'
      : 'Chronicle adds authored history above a committed world; it never changes the simulation.';
    el.emptyActions?.classList.toggle('hidden', !state.activeWorldId);
    el.empty?.classList.remove('hidden');
    return;
  }
  const views = chronicleMapViews();
  const view = views.find(row => row.id === data.base_map_view)
    || views.find(row => row.id === 'style_realms')
    || views.find(row => row.id === 'relief') || views[0];
  if (view) {
    const url = presentedSheet(mapViewUrl(view), view);
    if (el.image?.getAttribute('src') !== url) el.image.src = url;
    el.empty?.classList.add('hidden');
  } else {
    if (el.emptyTitle) el.emptyTitle.textContent = 'No whole-world base map is available';
    if (el.emptyDetail) el.emptyDetail.textContent = 'The era is preserved. Add or restore a whole-world map before presenting it.';
    el.emptyActions?.classList.add('hidden');
    el.empty?.classList.remove('hidden');
  }
  const events = visibleChronicleEvents();
  el.overlay.innerHTML = events.map(row =>
    chronicleEventGeometry(row.event, row.historical)).join('') + chronicleDraftMarkup();
}

function renderChronicle() {
  const data = state.historicalMapData;
  const era = activeHistoricalEra();
  const el = chronicleElements();
  const hasWorld = Boolean(state.activeWorldId);
  if (!era) {
    el.initialize.classList.remove('hidden');
    el.sync.classList.remove('hidden');
    el.editor?.classList.add('hidden');
    el.initialize.disabled = !hasWorld;
    el.addEra.disabled = !hasWorld;
    el.sync.disabled = !hasWorld;
    el.heading.textContent = 'No historical eras yet';
    el.summary.textContent = hasWorld
      ? 'Initialize from Lore to keep its timeline identities, or add a first authored era without changing the simulation.'
      : 'Open a generated world to create historical-map playback.';
    el.play.disabled = true;
    el.timeline.max = '0'; el.timeline.value = '0';
    el.position.textContent = 'Era 0 of 0'; el.year.textContent = 'Undated';
    el.events.innerHTML = '<p class="side-note">No events mapped yet.</p>';
    el.legend.innerHTML = '';
    renderChronicleMap();
    setChronicleStatus(hasWorld ? 'Initialize from Lore to preserve its eras and event IDs.' : 'Open a world to build its historical map.');
    return;
  }
  el.editor?.classList.remove('hidden');
  el.addEra.disabled = false;
  el.initialize.classList.add('hidden');
  el.sync.classList.remove('hidden');
  el.eraSelect.innerHTML = data.eras.map((row, index) =>
    `<option value="${escapeHtml(row.id)}" ${index === state.historicalEraIndex ? 'selected' : ''}>${escapeHtml(row.title)}</option>`).join('');
  el.eraTitle.value = era.title;
  el.eraYear.value = era.year_label;
  el.eraSummary.value = era.summary || '';
  const views = chronicleMapViews();
  el.baseMap.innerHTML = views.map(view =>
    `<option value="${escapeHtml(view.id)}" ${view.id === data.base_map_view ? 'selected' : ''}>${escapeHtml(view.title)}</option>`).join('');
  el.eventType.innerHTML = (data.event_types || []).map(row =>
    `<option value="${escapeHtml(row.id)}">${escapeHtml(row.label)}</option>`).join('');
  el.heading.textContent = era.title;
  el.summary.textContent = era.summary || 'An authored era of the world.';
  el.timeline.max = String(Math.max(0, data.eras.length - 1));
  el.timeline.value = String(state.historicalEraIndex);
  el.position.textContent = `Era ${state.historicalEraIndex + 1} of ${data.eras.length}`;
  el.year.textContent = era.year_label;
  el.play.disabled = data.eras.length < 2;
  el.events.innerHTML = era.events?.length ? era.events.map(event => {
    const pending = event.canon_status === 'generated_proposal';
    const status = pending ? ' · awaiting acceptance'
      : event.canon_status === 'author_canon' ? ' · author canon' : '';
    return `
    <article><button type="button" data-chronicle-edit-event="${escapeHtml(event.id)}"><i style="--event-colour:${escapeHtml(event.colour)}"></i><span><strong>${escapeHtml(event.title)}</strong><small>${escapeHtml(event.type)} · ${event.geometry?.coordinates?.length ? 'mapped' : 'unplaced'}${eventMeasure(event)}${event.persistent ? ' · persists' : ''}${status}</small></span></button>${pending ? `<button type="button" class="chronicle-accept" data-chronicle-accept-event="${escapeHtml(event.id)}">Accept</button>` : ''}<button type="button" class="icon-btn" data-chronicle-delete-event="${escapeHtml(event.id)}" aria-label="Delete ${escapeHtml(event.title)}">×</button></article>`;
  }).join('')
    : '<p class="side-note">No events in this era. Add one from the author panel.</p>';
  el.legend.innerHTML = (data.event_types || []).map(row =>
    `<span><i style="--event-colour:${escapeHtml(row.colour)}"></i>${escapeHtml(row.label)}</span>`).join('');
  renderChronicleMap();
  setChronicleStatus(`${data.eras.length} eras · ${data.eras.reduce((sum, row) => sum + row.events.length, 0)} mapped or recorded events${skippedRecordNote(data)}`);
}

function stopChroniclePlayback() {
  if (state.chroniclePlaybackTimer) clearIntervalTimer(state.chroniclePlaybackTimer);
  state.chroniclePlaybackTimer = null;
  const play = chronicleElements().play;
  if (play) { play.textContent = '▶ Play'; play.setAttribute('aria-pressed', 'false'); }
}

function toggleChroniclePlayback() {
  if (state.chroniclePlaybackTimer) return stopChroniclePlayback();
  const eras = state.historicalMapData?.eras || [];
  if (eras.length < 2) return;
  const el = chronicleElements();
  if (state.historicalEraIndex >= eras.length - 1) {
    state.historicalEraIndex = 0;
    renderChronicle();
  }
  el.play.textContent = '❚❚ Pause'; el.play.setAttribute('aria-pressed', 'true');
  state.chroniclePlaybackTimer = setIntervalTimer(() => {
    if (state.historicalEraIndex >= eras.length - 1) {
      stopChroniclePlayback();
      return;
    }
    state.historicalEraIndex += 1;
    renderChronicle();
  }, 1500);
}

function clearChronicleEventForm() {
  const el = chronicleElements();
  state.historicalDrawPoints = [];
  state.historicalDrawing = false;
  state.historicalEditingEventId = null;
  if (el.eventTitle) el.eventTitle.value = '';
  if (el.eventDescription) el.eventDescription.value = '';
  if (el.eventParticipants) el.eventParticipants.value = '';
  if (el.eventPersistent) el.eventPersistent.checked = false;
  if (el.saveEvent) el.saveEvent.disabled = true;
  if (el.drawStatus) el.drawStatus.textContent = 'Add a title, then draw its location or path.';
  renderChronicleMap();
}

function editChronicleEvent(event) {
  const el = chronicleElements();
  state.historicalEditingEventId = event.id;
  el.eventType.value = event.type;
  el.eventTitle.value = event.title;
  el.eventDescription.value = event.description || '';
  el.eventParticipants.value = (event.participants || []).join(', ');
  el.eventGeometry.value = event.geometry?.type || 'point';
  el.eventPersistent.checked = Boolean(event.persistent);
  state.historicalDrawPoints = event.geometry?.type === 'point'
    ? (event.geometry.coordinates?.length ? [event.geometry.coordinates] : [])
    : [...(event.geometry?.coordinates || [])];
  state.historicalDrawing = false;
  el.saveEvent.disabled = !state.historicalDrawPoints.length;
  el.drawStatus.textContent = state.historicalDrawPoints.length
    ? `${state.historicalDrawPoints.length} existing point${state.historicalDrawPoints.length === 1 ? '' : 's'} · draw again to replace geometry`
    : 'This event is unplaced. Draw it on the map.';
}

async function initializeChronicle() {
  try { await historicalMapCommand({ action: 'initialize' }); }
  catch (error) { setChronicleStatus(error.message, true); }
}

async function addChronicleEra() {
  if (!state.activeWorldId) return;
  const title = await requestTextInput({ title: 'Add historical era',
    description: 'Name a period whose events and map state belong together.',
    initial: 'New era', confirmLabel: 'Add era' });
  if (!title) return;
  const year = await requestTextInput({ title,
    description: 'Give it a date, range or age label.',
    initial: 'Undated', confirmLabel: 'Create era' });
  if (year === null) return;
  try {
    await historicalMapCommand({
      action: 'add_era', era: { title, year_label: year },
    });
  } catch (error) { setChronicleStatus(error.message, true); }
}

function setupChronicle() {
  if (initialized) return controller;
  initialized = true;
  const el = chronicleElements();
  listen(el.initialize, 'click', initializeChronicle);
  listen(el.emptyInitialize, 'click', initializeChronicle);
  listen(el.sync, 'click', async () => {
    try {
      await historicalMapCommand({ action: 'sync_lore' });
      setChronicleStatus('Lore timeline events synchronized without replacing authored geometry.');
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.eraSelect, 'change', () => {
    const index = state.historicalMapData?.eras?.findIndex(row => row.id === el.eraSelect.value);
    if (index >= 0) { state.historicalEraIndex = index; clearChronicleEventForm(); renderChronicle(); }
  });
  listen(el.addEra, 'click', addChronicleEra);
  listen(el.emptyAddEra, 'click', addChronicleEra);
  listen(document.getElementById('chronicle-save-era'), 'click', async () => {
    const era = activeHistoricalEra();
    if (!era) return;
    try {
      await historicalMapCommand({ action: 'update_era', era_id: era.id, updates: {
        title: el.eraTitle.value, year_label: el.eraYear.value,
        summary: el.eraSummary.value,
      }});
      setChronicleStatus('Historical era saved.');
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(document.getElementById('chronicle-delete-era'), 'click', async () => {
    const era = activeHistoricalEra();
    if (!era) return;
    if (!await requestConfirmation({
      title: `Delete the “${era.title}” historical era?`,
      description: 'The simulated world is not changed.',
      confirmLabel: 'Delete era',
    })) return;
    try { await historicalMapCommand({ action: 'delete_era', era_id: era.id }); }
    catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.baseMap, 'change', async () => {
    if (!state.historicalMapData) return;
    try { await historicalMapCommand({ action: 'set_base_map', base_map_view: el.baseMap.value }); }
    catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.eventType, 'change', () => {
    if (state.historicalEditingEventId) return;
    const row = state.historicalMapData?.event_types?.find(item => item.id === el.eventType.value);
    if (row) el.eventGeometry.value = row.geometry;
  });
  listen(el.startDrawing, 'click', () => {
    if (!el.eventTitle.value.trim()) { el.drawStatus.textContent = 'Give the event a title first.'; return; }
    state.historicalDrawPoints = [];
    state.historicalDrawing = true;
    el.saveEvent.disabled = true;
    el.drawStatus.textContent = `Click the map to draw a ${el.eventGeometry.value}.`;
    renderChronicleMap();
  });
  listen(document.getElementById('chronicle-cancel-event'), 'click', clearChronicleEventForm);
  listen(el.saveEvent, 'click', async () => {
    const era = activeHistoricalEra();
    if (!era || !el.eventTitle.value.trim()) return;
    const geometryType = el.eventGeometry.value;
    const required = geometryType === 'point' ? 1 : geometryType === 'line' ? 2 : 3;
    if (state.historicalDrawPoints.length < required) {
      el.drawStatus.textContent = `${geometryType} events need at least ${required} map point${required === 1 ? '' : 's'}.`;
      return;
    }
    const coordinates = geometryType === 'point'
      ? state.historicalDrawPoints[0] : state.historicalDrawPoints;
    const type = el.eventType.value;
    const typeRow = state.historicalMapData.event_types.find(row => row.id === type);
    try {
      await historicalMapCommand({ action: 'save_event', era_id: era.id, event: {
        id: state.historicalEditingEventId || `event_${Date.now().toString(36)}`,
        type, title: el.eventTitle.value,
        description: el.eventDescription.value,
        participants: el.eventParticipants.value.split(',').map(value => value.trim()).filter(Boolean),
        geometry: { type: geometryType, coordinates },
        colour: typeRow?.colour, persistent: el.eventPersistent.checked,
      }});
      clearChronicleEventForm();
      setChronicleStatus('Historical event saved to this era.');
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.overlay, 'pointerdown', event => {
    if (!state.historicalDrawing || !activeHistoricalEra()) return;
    const rect = el.overlay.getBoundingClientRect();
    const x = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
    const y = Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height));
    state.historicalDrawPoints.push([x * 360 - 180, 90 - y * 180]);
    if (el.eventGeometry.value === 'point') state.historicalDrawing = false;
    const required = el.eventGeometry.value === 'point' ? 1 : el.eventGeometry.value === 'line' ? 2 : 3;
    el.saveEvent.disabled = state.historicalDrawPoints.length < required;
    el.drawStatus.textContent = `${state.historicalDrawPoints.length} point${state.historicalDrawPoints.length === 1 ? '' : 's'} placed${el.saveEvent.disabled ? ` · ${required} required` : ' · ready to save or keep drawing'}`;
    renderChronicleMap();
  });
  listen(el.timeline, 'input', () => {
    stopChroniclePlayback();
    state.historicalEraIndex = Number(el.timeline.value);
    clearChronicleEventForm();
    renderChronicle();
  });
  listen(el.cumulative, 'change', renderChronicleMap);
  listen(el.play, 'click', toggleChroniclePlayback);
  listen(el.events, 'click', async event => {
    const era = activeHistoricalEra();
    const edit = event.target.closest('[data-chronicle-edit-event]');
    const accept = event.target.closest('[data-chronicle-accept-event]');
    const remove = event.target.closest('[data-chronicle-delete-event]');
    if (accept && era) {
      try {
        await historicalMapCommand({
          action: 'accept_proposal', era_id: era.id,
          event_id: accept.dataset.chronicleAcceptEvent,
        });
        setChronicleStatus('Proposal accepted into Chronicle author canon.');
      } catch (error) { setChronicleStatus(error.message, true); }
      return;
    }
    if (edit) {
      const row = era?.events.find(item => item.id === edit.dataset.chronicleEditEvent);
      if (row) editChronicleEvent(row);
    }
    if (remove && era) {
      const row = (era.events || []).find(event => event.id === remove.dataset.chronicleDeleteEvent);
      if (!await requestConfirmation({
        eyebrow: 'Chronicle',
        title: `Delete the event${row?.title ? ` “${row.title}”` : ''}?`,
        description: 'It leaves this era of the chronicle.',
        confirmLabel: 'Delete event',
      })) return;
      try { await historicalMapCommand({ action: 'delete_event', era_id: era.id, event_id: remove.dataset.chronicleDeleteEvent }); }
      catch (error) { setChronicleStatus(error.message, true); }
    }
  });
  return controller;
}


    function dispose() {
      stopChroniclePlayback();
      while (ownedListeners.length) {
        const listener = ownedListeners.pop();
        listener.target.removeEventListener?.(
          listener.type, listener.handler, listener.options);
      }
      initialized = false;
    }

    const controller = Object.freeze({
      init: setupChronicle,
      render: renderChronicle,
      dispose,
      elements: chronicleElements,
      load: loadHistoricalMap,
      stopPlayback: stopChroniclePlayback,
      eventGeometry: chronicleEventGeometry,
      visibleEvents: visibleChronicleEvents,
      draftMarkup: chronicleDraftMarkup,
      clearEventForm: clearChronicleEventForm,
      editEvent: editChronicleEvent,
    });
    return controller;
  }

  return { create };
}));
