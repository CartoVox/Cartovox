(function attachAtlasChronicle(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasChronicle = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function chronicleModule() {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // A history year as the world's calendar writes it (web/world-calendar.js,
  // FK-12); with none set, the year itself.
  const calendarYear = year => globalThis.AtlasWorldCalendar?.year?.(year) ?? year;
  const calendarSpan = (first, last) => globalThis.AtlasWorldCalendar?.span?.(first, last) ?? `${first}–${last}`;
  const calendarEra = label => globalThis.AtlasWorldCalendar?.eraLabel?.(label) ?? label;
  const calendarTitle = title => globalThis.AtlasWorldCalendar?.eraTitle?.(title) ?? title;
  // A form's input shown in the world's calendar and read back as the
  // history keeps it; without the calendar module, the value itself.
  const show = (input, kind, value) => {
    if (!input) return;
    const calendar = globalThis.AtlasWorldCalendar;
    if (calendar?.show) calendar.show(input, kind, value);
    else input.value = kind === 'prose' ? value.row?.[value.field] ?? '' : value ?? '';
  };
  const readShown = (input, kind) => {
    const calendar = globalThis.AtlasWorldCalendar;
    return calendar?.read ? calendar.read(input, kind) : String(input?.value ?? '');
  };
  // A sentence of a history record, its years in the world's calendar.
  const told = (row, field) => globalThis.AtlasWorldCalendar?.told?.(row, field) ?? String(row?.[field] ?? '');
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
  const InteractionState = typeof module !== 'undefined' && module.exports
    ? require('./interaction-state.js') : globalThis.AtlasInteractionState;

  /* ---- The chronicle in years (world/historical_maps.py dates eras and
     events). Every event holds from its year until its end year; one with
     no end holds for the rest of its era, or for good if its consequences
     persist; an event with no year happens when its era begins. ---- */
  const finite = value => typeof value === 'number' && Number.isFinite(value);

  function eraStarts(eras) {
    return (eras || []).map(era => {
      if (finite(era.start_year)) return era.start_year;
      const years = (era.events || []).map(event => event.year).filter(finite);
      return years.length ? Math.min(...years) : null;
    });
  }

  function spans(eras) {
    const list = eras || [];
    const starts = eraStarts(list);
    const rows = [];
    list.forEach((era, index) => {
      const start = starts[index];
      const next = starts.slice(index + 1).find(finite);
      const years = (era.events || []).flatMap(event => [event.year, event.end_year]).filter(finite);
      let eraEnd = finite(era.end_year) ? era.end_year : finite(next) ? next
        : years.length ? Math.max(...years) + 1 : finite(start) ? start + 1 : null;
      if (finite(start) && finite(eraEnd) && eraEnd <= start) eraEnd = start + 1;
      (era.events || []).forEach(event => {
        const from = finite(event.year) ? event.year : start;
        if (!finite(from)) return;
        let until = finite(event.end_year) ? event.end_year
          : event.persistent ? Infinity : finite(eraEnd) && eraEnd > from ? eraEnd : from + 1;
        if (until <= from) until = from + 1;
        rows.push({event, era, eraIndex: index, start: from, end: until, eraStart: start, eraEnd});
      });
    });
    return rows;
  }

  /* The first and last year the chronicle knows, or null when it is undated. */
  function yearRange(eras) {
    const rows = spans(eras);
    const starts = rows.map(row => row.start).concat((eras || []).map(era => era.start_year).filter(finite));
    if (!starts.length) return null;
    // To the last year anything is known to hold, an era's own end included.
    const ends = rows.map(row => row.end).concat((eras || []).map(era => era.end_year)).filter(finite);
    const min = Math.min(...starts);
    const max = Math.max(...starts, ...ends.map(end => end - 1));
    return {min, max: Math.max(min, max)};
  }

  /* What holds in a year. Without persistent consequences, a lasting event
     shows only within its own era. */
  function atYear(eras, year, {cumulative = true} = {}) {
    return spans(eras).filter(row => {
      // A proposal nobody has accepted is not history yet: it shows in its
      // own era only, as it does when the chronicle is read by era.
      const confined = row.end === Infinity
        && (!cumulative || row.event.canon_status === 'generated_proposal') && finite(row.eraEnd);
      const end = confined ? Math.max(row.eraEnd, row.start + 1) : row.end;
      return row.start <= year && year < end;
    });
  }

  /* What began and what ended between two years, of one history or two
     (a branch keeps the ids of the events it was copied with). */
  function compareLines(erasFrom, from, erasTo, to, options = {}) {
    const before = new Map(atYear(erasFrom, from, options).map(row => [row.event.id, row]));
    const after = new Map(atYear(erasTo, to, options).map(row => [row.event.id, row]));
    return {
      began: [...after.values()].filter(row => !before.has(row.event.id)),
      ended: [...before.values()].filter(row => !after.has(row.event.id)),
      held: [...after.values()].filter(row => before.has(row.event.id)),
    };
  }

  function compareYears(eras, from, to, options = {}) {
    return compareLines(eras, from, eras, to, options);
  }

  /* How far every realm had grown from its seat in a year, in km, when the
     Chronicle spreads the realms' growth over `growth`'s years; null when
     it does not (not asked, undated, or the realms already stand at their
     borders). Stepped, so a playing timeline asks for few shapes. */
  function growthReach(growth, year, maxReach, steps = 40) {
    if (!growth?.enabled || !finite(maxReach) || maxReach <= 0 || !finite(year)) return null;
    const {start_year: start, end_year: end} = growth;
    if (!finite(start) || !finite(end) || end <= start || year >= end) return null;
    const share = Math.max(0, (year - start) / (end - start));
    return Math.round(Math.floor(share * steps) / steps * maxReach);
  }

  /* The era a year falls in (the last that has begun by then). */
  function eraAt(eras, year) {
    let found = -1;
    eraStarts(eras).forEach((start, index) => { if (finite(start) && start <= year) found = index; });
    return found;
  }

  /* Where an event came from, in the same words wherever the Chronicle says
     it: the list read beside the map, the editor's heading, and the
     confirmation before one is deleted. An event the author saves is theirs,
     whatever it began as, which is why an edited run event reads "Your event"
     too; the editor says what it was edited from. */
  const PROVENANCE = Object.freeze({
    run: 'From your history run',
    yours: 'Your event',
    lore: 'From the lore',
  });

  function editedStatus(event) {
    return ['generated_proposal', 'generated_suggestion'].includes(event?.canon_status)
      ? event.canon_status : 'author_canon';
  }

  function provenance(event) {
    const status = event?.canon_status;
    if (status === 'living_history') return {kind: 'run', label: t(PROVENANCE.run)};
    if (status === 'generated_proposal') {
      return {kind: 'proposal', label: t('From the lore · not yet accepted')};
    }
    if (!status || status === 'author_canon') {
      return {kind: 'yours', label: t(PROVENANCE.yours), fromRun: String(event?.id || '').startsWith('lh_')};
    }
    return {kind: 'lore', label: t(PROVENANCE.lore)};
  }

  /* What the editor says about the event it holds: where it came from, and
     what saving or deleting it does. */
  function provenanceNote(event) {
    if (!event) return t('A new event of your own.');
    const from = provenance(event);
    if (from.kind === 'run') {
      return t('From your history run. Saving a change makes it yours; reruns keep it.');
    }
    if (from.kind === 'proposal') {
      return t('From the lore, not in the history until accepted.');
    }
    if (from.kind === 'lore') return t('From the lore. Saving a change makes it your event.');
    return from.fromRun
      ? t('Your event, edited from a run; reruns keep it.')
      : t('Your event.');
  }

  /* The panel's three contexts, Read first. */
  const CONTEXTS = Object.freeze(['read', 'edit', 'run']);

  function create(context = {}) {
    const document = context.document || {};
    const state = context.state || {};
    const request = context.fetch;
    const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
    const mapViewUrl = context.mapViewUrl || (view => view?.url || '');
    const travelSvgGeometry = context.travelSvgGeometry || (() => []);
    const annotations = context.annotations
      || (typeof globalThis !== 'undefined' ? globalThis.AtlasMapAnnotations : null)
      || (typeof require === 'function' ? require('./map-annotations.js') : null);
    const projection = globalThis.AtlasMapProjection
      || (typeof require === 'function' ? require('./map-projection.js') : null);
    let plate = {id: 'equirectangular', project: annotations.projectWorld,
      width: annotations.PLATE_WIDTH, height: annotations.PLATE_HEIGHT};
    /* The sheet the map is drawn on. A globe's is two by one; a flat world's
       has its own proportions, a ring its true length; a disc shows one of
       its faces, round, never the globe it is cut from. */
    const DISC_PLATE = 720;
    const LONG_PLATE = 185;
    const DISC_VIEWS = [
      {id: 'style_realms', title: 'Realms', view: 'realms'}, {id: 'relief', title: 'Physical relief', view: 'relief'},
      {id: 'natural_colour', title: 'Natural colour', view: 'natural_colour'}, {id: 'biomes', title: 'Biomes', view: 'biomes'}];
    const chosenFace = {worldId: null, face: null};
    function openDisc() {
      const sheet = globalThis.AtlasContinentMaps?.discSheet;
      const world = state.activeWorldData?.id === state.activeWorldId ? state.activeWorldData : null;
      const found = world ? sheet?.of(world) : null;
      if (!found) return null;
      const face = found.two && chosenFace.worldId === found.worldId ? chosenFace.face : null;
      return {...found, sheet, disc: face ? sheet.facing(found.disc, face) : found.disc};
    }
    const faceShown = () => { const open = openDisc(); return open?.two ? {face: open.disc.face} : {}; };
    function chooseFace(face) {
      Object.assign(chosenFace, {worldId: state.activeWorldId, face});
      renderChronicleMap();
    }
    /* A disc's place is on one of its faces; an event picked elsewhere turns
       the map to the face that holds it. */
    function showEventFace(event) {
      const open = openDisc();
      if (!open?.two) return;
      const geometry = event?.geometry || {};
      const [lon, lat] = (geometry.type === 'point' ? geometry.coordinates : geometry.coordinates?.[0]) || [];
      const face = Number.isFinite(lat) ? open.sheet.faceOf(open.disc, lat, lon) : null;
      if (face && face !== open.disc.face) chooseFace(face);
    }
    /* Whether an event is on the map shown, as its row in Read says it. */
    function eventPlaceText(event) {
      const geometry = event?.geometry || {};
      if (!geometry.coordinates?.length) return t('not on the map');
      const open = openDisc();
      if (!open) return t('on the map');
      const points = geometry.type === 'point' ? [geometry.coordinates] : geometry.coordinates;
      const faces = new Set(points.map(([lon, lat]) => open.sheet.faceOf(open.disc, lat, lon)).filter(Boolean));
      if (!faces.size) return t('past the rim, off the map');
      if (!open.two) return t('on the map');
      return faces.size > 1 ? t('on both faces') : faces.has('back') ? t('on the back') : t('on the front');
    }
    const planetRadiusKm = () => Number(state.activeWorldData?.summary?.planet?.radius_km) || 6371;
    const formatKm = km => (typeof context.displayUnit === 'function'
      ? context.displayUnit('distance-km', km, 0) : `${deviceNumber(Math.round(km))} km`);
    const formatKm2 = km2 => (typeof context.displayUnit === 'function'
      ? context.displayUnit('area-km2', km2, 0) : `${deviceNumber(Math.round(km2))} km²`);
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
    let highlightedEvent = null;
    const Animations = typeof module !== 'undefined' && module.exports
      ? require('./animation-exports.js') : globalThis.AtlasAnimationExports;
    const animation = Animations.create({document, fetch: request,
      id: 'realm-animation-export', source: () => ({
        kind: document.getElementById('realm-animation-export-kind')?.value === 'chronicle-borders' ? 'chronicle-borders' : 'realm-growth',
        world_id: state.activeWorldId || '', branch: state.historicalMapData?.branch_id || 'canon',
        ...faceShown()})});
    const DateViews = typeof module !== 'undefined' && module.exports
      ? require('./chronicle-views.js') : globalThis.AtlasChronicleViews;
    const dateViews = DateViews?.create({document, state, fetch: request,
      onConnections: id => connections.open(id),
      onSelect: id => chooseEvent(id, eventRow(id, () => document.getElementById('chronicle-date-content'))),
      onMove: (id, year) => moveEventToYear(id, year)});
    const Connections = typeof module !== 'undefined' && module.exports
      ? require('./chronicle-connections.js') : globalThis.AtlasChronicleConnections;
    const connections = Connections?.create({document, state, fetch: request, escapeHtml, provenance,
      onEdit: async id => {
        const era = state.historicalMapData?.eras.find(row => row.events.some(event => event.id === id));
        const event = era?.events.find(row => row.id === id);
        // Escape from the editor comes back to the event's row in Read.
        if (event && await mayDiscardEvent(id)) { editChronicleEvent(event, era); openEditor('event', {opener: eventRow(id)}); }
      },
      onMap: event => {
        highlightedEvent = {id: event.id, world: state.activeWorldId, branch: state.historicalMapData.branch_id};
        const index = state.historicalMapData.eras.findIndex(era => era.events.some(row => row.id === event.id));
        if (index >= 0) { state.historicalEraIndex = index; state.chronicleScale = 'era'; renderChronicle(); }
        document.getElementById('chronicle-map')?.scrollIntoView?.({block: 'center'});
      },
      // A cause or consequence: the Chronicle moves to its year (or era)
      // and reads that event's connections.
      onFollow: async id => {
        const index = (state.historicalMapData?.eras || []).findIndex(era => era.events.some(row => row.id === id));
        if (index < 0) return false;
        const event = state.historicalMapData.eras[index].events.find(row => row.id === id);
        stopChroniclePlayback();
        if (byYear() && Number.isFinite(event.year)) state.chronicleYear = event.year;
        else state.historicalEraIndex = index;
        renderChronicle();
        return connections.open(id);
      },
      onPlace: context.openPlace || (() => {}), onWrite: context.writeScene || (() => {}),
      onScene: context.openScene || (() => {}),
    });
    const ownedListeners = [];
    const trackWork = (task, options) => Helpers.trackWork(task, options, document);
    /* Living History (web/chronicle-history.js): the run panel, the political
       map of the scrubbed year, and the border tracer. */
    const HistoryModule = context.historyModule
      || (typeof globalThis !== 'undefined' ? globalThis.AtlasChronicleHistory : null)
      || (typeof require === 'function' ? require('./chronicle-history.js') : null);
    const history = context.history || (HistoryModule ? HistoryModule.create({
      document, state, fetch: request, annotations, escapeHtml, requestConfirmation,
      setTimeout: context.setTimeout,
      onRun: () => afterHistoryRun(),
      onLoad: () => openOnTheRun(),
      redraw: () => renderChronicleMap(),
    }) : null);

    let trade;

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
    emptyRetry: document.getElementById('chronicle-empty-retry'),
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
    eraStart: document.getElementById('chronicle-era-start'),
    eraEnd: document.getElementById('chronicle-era-end'),
    eventYear: document.getElementById('chronicle-event-year'),
    eventDay: document.getElementById('chronicle-event-day'),
    eventEnds: document.getElementById('chronicle-event-ends'),
    eventRenames: document.getElementById('chronicle-event-renames'),
    stateChanges: document.getElementById('chronicle-state-changes'),
    addStateChange: document.getElementById('chronicle-add-state-change'),
    growthToggle: document.getElementById('chronicle-realm-growth'),
    growthStart: document.getElementById('chronicle-growth-start'),
    growthEnd: document.getElementById('chronicle-growth-end'),
    growthNote: document.getElementById('chronicle-growth-note'),
    eventEnd: document.getElementById('chronicle-event-end'),
    scale: document.getElementById('chronicle-scale'),
    compare: document.getElementById('chronicle-compare'),
    changesPanel: document.getElementById('chronicle-changes-panel'),
    changes: document.getElementById('chronicle-changes'),
    changesHeading: document.getElementById('chronicle-changes-heading'),
    eventsHeading: document.getElementById('chronicle-events-heading'),
    branch: document.getElementById('chronicle-branch'),
    branchAdd: document.getElementById('chronicle-branch-add'),
    branchAdopt: document.getElementById('chronicle-branch-adopt'),
    branchDelete: document.getElementById('chronicle-branch-delete'),
    compareBranch: document.getElementById('chronicle-compare-branch'),
    panel: document.getElementById('chronicle-panel'),
    contextTabs: Object.fromEntries(CONTEXTS.map(name =>
      [name, document.getElementById(`chronicle-context-${name}`)])),
    contexts: Object.fromEntries(CONTEXTS.map(name =>
      [name, document.getElementById(`chronicle-${name}`)])),
    contextTabList: document.getElementById('chronicle-context-tabs'),
    draftDot: document.getElementById('chronicle-draft-dot'),
    draftNote: document.getElementById('chronicle-draft-note'),
    draftText: document.getElementById('chronicle-draft-text'),
    draftResume: document.getElementById('chronicle-draft-resume'),
    readLine: document.getElementById('chronicle-read-line'),
    editEra: document.getElementById('chronicle-edit-era'),
    focusEvent: document.getElementById('chronicle-edit-focus-event'),
    focusEra: document.getElementById('chronicle-edit-focus-era'),
    eventBlock: document.getElementById('chronicle-event-block'),
    eraBlock: document.getElementById('chronicle-era-block'),
    eventHeading: document.getElementById('chronicle-event-heading'),
    eventProvenance: document.getElementById('chronicle-event-provenance'),
    eraHeading: document.getElementById('chronicle-era-heading'),
    acceptEvent: document.getElementById('chronicle-accept-event'),
    deleteEvent: document.getElementById('chronicle-delete-event'),
    branchNote: document.getElementById('chronicle-branch-note'),
    editLead: document.getElementById('chronicle-edit-lead'),
    loreDraft: document.getElementById('chronicle-draft-banner'),
    loreDraftDetail: document.getElementById('chronicle-draft-banner-detail'),
    keepLoreDraft: document.getElementById('chronicle-keep-draft'),
    setAsideLoreDraft: document.getElementById('chronicle-set-aside-draft'),
  };
}

/* ---- Three contexts: Read (the default), Edit and Run history. Reading
   holds no editing control; editing follows what is selected; a run is
   reached from its own entry. A context never discards a draft: what was
   being written stays in the editor, and Read says so. ---- */
function chronicleContext() {
  return CONTEXTS.includes(state.chronicleContext) ? state.chronicleContext : 'read';
}

/* Where focus goes back to when Escape returns to Read: the event row or
   the button that opened the context, found again after any re-render. */
let contextOpener = null;

function setChronicleContext(name, {focus = null, opener = null, reveal = true} = {}) {
  const el = chronicleElements();
  const next = CONTEXTS.includes(name) ? name : 'read';
  state.chronicleContext = next;
  if (next !== 'read' && opener) contextOpener = opener;
  // Drawing belongs to the editor: outside it a click on the map reads it.
  if (next !== 'edit' && state.historicalDrawing) {
    state.historicalDrawing = false;
    if (el.drawStatus) el.drawStatus.textContent = stoppedDrawingText();
  }
  if (el.panel) {
    el.panel.dataset.chronicleContext = next;
    // A collapsed panel opens for the context it was asked to show.
    if (reveal && el.panel.classList?.contains('is-panel-collapsed')) {
      el.panel.querySelector?.(':scope > .panel-collapse-bar button')?.click();
    }
  }
  CONTEXTS.forEach(key => {
    const tab = el.contextTabs[key];
    if (tab) {
      tab.setAttribute('aria-selected', String(key === next));
      tab.tabIndex = key === next ? 0 : -1;
    }
    el.contexts[key]?.classList?.toggle('hidden', key !== next);
  });
  if (next === 'run') trade?.enter();
  // The list marks the event read in Read and the one edited in Edit.
  markSelectedEvent();
  if (focus === 'tab') el.contextTabs[next]?.focus?.();
  else if (focus) focus.focus?.();
  return next;
}

function returnToReading() {
  const el = chronicleElements();
  const opener = typeof contextOpener === 'function' ? contextOpener() : null;
  contextOpener = null;
  setChronicleContext('read', {focus: opener || el.contextTabs.read});
}

const eventRow = (id, host = () => chronicleElements().events) => () => host()?.querySelector?.(
  `[data-chronicle-edit-event="${String(id).replace(/["\\]/g, '\\$&')}"]`);

/* What Edit shows: the event being written, or the era. */
function setEditFocus(focus) {
  const el = chronicleElements();
  state.chronicleEditFocus = focus === 'era' ? 'era' : 'event';
  const era = state.chronicleEditFocus === 'era';
  el.eventBlock?.classList?.toggle('hidden', era);
  el.eraBlock?.classList?.toggle('hidden', !era);
  el.focusEvent?.setAttribute('aria-pressed', String(!era));
  el.focusEra?.setAttribute('aria-pressed', String(era));
}

/* Open an editor: the event's, or the era's. */
function openEditor(focus, {opener = null, field = null} = {}) {
  const el = chronicleElements();
  setEditFocus(focus);
  setChronicleContext('edit', {opener,
    focus: field || (focus === 'era' ? el.eraTitle : el.eventTitle)});
}

/* The era the era editor holds: the one with unsaved changes, else the one
   chosen for editing, else the era being read. */
function editingEra() {
  const eras = state.historicalMapData?.eras || [];
  const draft = eras.find(row => row.id === state.chronicleEraDraftId);
  if (!draft) state.chronicleEraDraftId = null;
  const chosen = eras.find(row => row.id === state.chronicleEraEditId);
  if (!chosen) state.chronicleEraEditId = null;
  return draft || chosen || activeHistoricalEra();
}

function editingEvent() {
  if (!state.historicalEditingEventId) return null;
  for (const era of state.historicalMapData?.eras || []) {
    const found = (era.events || []).find(row => row.id === state.historicalEditingEventId);
    if (found) return {event: found, era};
  }
  return null;
}

/* A drawing stopped part-way, and the points it kept. */
function stoppedDrawingText() {
  const count = state.historicalDrawPoints.length;
  return count === 1 ? t('Stopped drawing · 1 point kept.') : t('Stopped drawing · {count} points kept.', {count});
}

/* Unsaved work, said where it can be seen: a dot on Edit, a line in Read. */
function renderDrafts() {
  const el = chronicleElements();
  const title = state.chronicleEventDirty ? String(el.eventTitle?.value || '').trim() : '';
  const era = state.chronicleEraDraftId ? editingEra() : null;
  const eraTitle = era && state.chronicleEraDraftId ? era.title : null;
  let text = '';
  if (state.chronicleEventDirty && eraTitle !== null) {
    text = title ? t('Unsaved changes to the event “{title}” and the era “{era}”.', {title, era: eraTitle})
      : t('Unsaved changes to a new event and the era “{era}”.', {era: eraTitle});
  } else if (state.chronicleEventDirty) {
    text = title ? t('Unsaved changes to the event “{title}”.', {title}) : t('Unsaved changes to a new event.');
  } else if (eraTitle !== null) text = t('Unsaved changes to the era “{era}”.', {era: eraTitle});
  el.draftDot?.classList?.toggle('hidden', !text);
  el.contextTabs.edit?.setAttribute('aria-label', text ? t('Edit · unsaved changes') : t('Edit'));
  if (el.draftText) el.draftText.textContent = text;
  el.draftNote?.classList?.toggle('hidden', !text);
  keepDrafts();
}

/* What is written in the editor and not saved is kept on this device, by
   world and history, so closing CartoVox or opening another world does not
   take it; the Chronicle opens on it again. */
const UNSAVED = 'cartovox:chronicle-unsaved';
function unsavedDrafts() {
  try { return JSON.parse(globalThis.localStorage?.getItem(UNSAVED) || '{}') || {}; } catch { return {}; }
}
function draftKey() {
  const data = state.historicalMapData;
  return data && data.worldId === state.activeWorldId ? `${data.worldId} ${data.branch_id || 'canon'}` : '';
}
function keepDrafts() {
  const key = draftKey();
  if (!key) return;
  const el = chronicleElements();
  const kept = unsavedDrafts(), before = JSON.stringify(kept);
  const row = {
    event: state.chronicleEventDirty ? {...writtenEvent(), dated: editingEvent()?.event?.dated} : undefined,
    editing: state.historicalEditingEventId, event_era: state.historicalEditingEraId,
    era: state.chronicleEraDraftId ? {id: state.chronicleEraDraftId, ...writtenEra()} : undefined,
  };
  if (row.event || row.era) kept[key] = row; else delete kept[key];
  if (JSON.stringify(kept) === before) return;
  try { localStorage.setItem(UNSAVED, JSON.stringify(kept)); } catch { /* full or blocked: kept for this session */ }
}
function restoreDrafts(row) {
  const eras = state.historicalMapData?.eras || [];
  if (row?.era && eras.some(era => era.id === row.era.id)) {
    const el = chronicleElements();
    state.chronicleEraDraftId = row.era.id;
    renderChronicle();
    showEra({...eras.find(era => era.id === row.era.id), title: row.era.title || '', year_label: row.era.year || '',
      start_year: storedYear(row.era.start), end_year: storedYear(row.era.end), summary: row.era.summary || ''});
  }
  if (row?.event) {
    editChronicleEvent({...row.event, id: row.editing}, eras.find(era => era.id === row.event_era));
    // Deleted elsewhere since: what was written is a new event.
    if (!editingEvent()) state.historicalEditingEventId = null;
    markEventDraft();
    renderEventHeading();
  } else renderDrafts();
}

/* The era editor's fields: an era's words and years in the world's
   calendar, and what they say now, as the history keeps it. */
function showEra(era) {
  const el = chronicleElements();
  show(el.eraTitle, 'title', era.title);
  show(el.eraYear, 'label', era.year_label);
  show(el.eraStart, 'year', era.start_year);
  show(el.eraEnd, 'year', era.end_year);
  show(el.eraSummary, 'prose', {row: era, field: 'summary'});
}
function writtenEra() {
  const el = chronicleElements();
  return {title: readShown(el.eraTitle, 'title'), year: readShown(el.eraYear, 'label'),
    start: yearInput(el.eraStart), end: yearInput(el.eraEnd), summary: readShown(el.eraSummary, 'prose')};
}

/* The event as the form reads now. */
function writtenEvent() {
  const el = chronicleElements();
  const geometryType = el.eventGeometry.value;
  const coordinates = !state.historicalDrawPoints.length ? [] : geometryType === 'point'
    ? state.historicalDrawPoints[0] : state.historicalDrawPoints;
  return {
    type: el.eventType.value, title: readShown(el.eventTitle, 'prose'),
    description: readShown(el.eventDescription, 'prose'),
    participants: el.eventParticipants.value.split(',').map(value => value.trim()).filter(Boolean),
    geometry: { type: geometryType, coordinates },
    persistent: el.eventPersistent.checked,
    year: yearInput(el.eventYear), end_year: yearInput(el.eventEnd),
    day_of_year: el.eventDay?.value.trim() ? Number(el.eventDay.value) : null,
    ends: String(el.eventEnds?.value || '').split(',').map(value => value.trim()).filter(Boolean),
    renames: String(el.eventRenames?.value || '').split(',').map(value => value.trim()).filter(Boolean),
    state_changes: readStateChanges(),
  };
}

/* The event editor's heading and what it says about the event's source. */
function renderEventHeading() {
  const el = chronicleElements();
  const found = editingEvent();
  const event = found?.event || null;
  const target = found?.era || (state.historicalMapData?.eras || []).find(row => row.id === state.historicalEditingEraId)
    || activeHistoricalEra();
  if (el.eventHeading) el.eventHeading.textContent = event ? told(event, 'title') : t('New event');
  if (el.eventProvenance) {
    const from = event ? provenance(event) : {kind: 'new'};
    el.eventProvenance.textContent = `${provenanceNote(event)}${target ? ` ${t('In {era}.', {era: calendarTitle(target.title)})}` : ''}`;
    el.eventProvenance.dataset.provenance = from.kind;
  }
  el.deleteEvent?.classList?.toggle('hidden', !event);
  el.acceptEvent?.classList?.toggle('hidden', event?.canon_status !== 'generated_proposal');
}

/* An input's whole year, or null when it is empty or no year. */
function yearInput(input) {
  const year = storedYear(readShown(input, 'year'));
  return Number.isFinite(year) ? year : null;
}
function storedYear(value) {
  const text = String(value ?? '').trim();
  return text && Number.isFinite(Number(text)) ? Math.round(Number(text)) : null;
}
/* Saved words must be years: "5208 XY" is asked about, not dropped. */
function requireYears(...inputs) {
  const wrong = inputs.find(input => String(input?.value ?? '').trim() && yearInput(input) === null);
  if (!wrong) return;
  wrong.focus?.();
  throw new Error(t('“{text}” is not a year of this world’s calendar. Write it like {example}.',
    {text: wrong.value.trim(), example: globalThis.AtlasWorldCalendar?.example?.() ?? '0'}));
}

function displayRange(eras) {
  return trade?.range() || yearRange(eras);
}
const byYear = () => state.chronicleScale === 'year' && Boolean(displayRange(state.historicalMapData?.eras));

function chronicleYearNow() {
  const range = displayRange(state.historicalMapData?.eras);
  if (!range) return null;
  const year = Number.isFinite(state.chronicleYear) ? state.chronicleYear : range.min;
  state.chronicleYear = Math.max(range.min, Math.min(range.max, year));
  return state.chronicleYear;
}

async function openYear(year, branch = 'canon') {
  if (!Number.isFinite(year)) throw new Error(t('This scene has no valid Chronicle year.'));
  const worldId = state.activeWorldId;
  await loadHistoricalMap();
  if (!worldId || state.activeWorldId !== worldId) return false;
  const line = state.historicalMapData?.branches?.find(row => row.id === branch);
  if (!line) throw new Error(t('The scene’s history branch is unavailable. Its date is kept.'));
  const range = yearRange(line.eras);
  if (!range || year < range.min || year > range.max) {
    throw new Error(t('Year {year} is outside this history’s dated eras. Add the date in Chronicle before linking it.', { year: calendarYear(year) }));
  }
  if (state.historicalMapData.branch_id !== branch) {
    if (!await mayDiscardEvent() || !await mayDiscardEra()) return false;
    if (state.activeWorldId !== worldId) return false;
    await historicalMapCommand({action: 'activate_branch', branch_id: branch});
  }
  if (state.activeWorldId !== worldId) return false;
  stopChroniclePlayback();
  state.chronicleScale = 'year';
  state.chronicleScaleChosen = true;
  state.chronicleYear = year;
  setChronicleContext('read');
  renderChronicle();
  return true;
}

/* What the chronicle is compared with, when anything is: another year of
   this history, or a year (this one, unless another is given) of another. */
function comparison() {
  if (!byYear()) return null;
  const el = chronicleElements();
  const year = yearInput(el.compare);
  const other = (state.historicalMapData?.branches || []).find(row => row.id === el.compareBranch?.value);
  if (year === null && !other) return null;
  const line = other || (state.historicalMapData?.branches || []).find(row => row.id === state.historicalMapData?.branch_id);
  return {year: year ?? chronicleYearNow(), eras: other ? other.eras : state.historicalMapData.eras,
          title: other ? other.title : line?.title || 'this history', other: Boolean(other)};
}
const comparedYear = () => comparison()?.year ?? null;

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

/* Each read of the Chronicle and each change made here takes the next
   number; a read answered after a later one, or after a change, is of the
   history as it was and is dropped. Opening a world reads it while its tab
   reads it too, and the slower answer redrew the old order over a move
   (and under a drag). */
let chronicleTurn = 0;

/* `options.control` is the button that asked (with `options.working` as its
   label meanwhile); a select or switch passes `options.region` instead,
   since the map it redraws is what dims. */
async function historicalMapCommand(command, options = {}) {
  if (!state.activeWorldId) throw new Error(t('Open a generated world first'));
  const worldId = state.activeWorldId;
  // An edit made while the history drafted from the lore is on screen is
  // an edit to that history, and keeps it (world/historical_maps.py).
  const sent = state.historicalMapData?.draft ? {...command, draft: true} : command;
  const { response, result } = await trackWork(async () => {
    const answer = await request(`/api/worlds/${encodeURIComponent(worldId)}/historical-map`, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(sent),
    });
    return { response: answer, result: await answer.json() };
  }, {
    control: options.control, working: options.working, region: options.region,
    notice: { title: t('Still updating the chronicle'),
              detail: t('The historical map is being redrawn; it comes back when it finishes.') },
  });
  if (!response.ok) throw new Error(globalThis.AtlasInterfaceLanguage?.say(result.i18n?.error, result.error)
    || result.error || t('Could not update the historical map'));
  result.worldId = worldId;
  if (state.activeWorldId !== worldId) return result;
  chronicleTurn += 1;
  const reading = activeHistoricalEra()?.id;
  const keepEra = ['save_event', 'delete_event', 'accept_proposal', 'update_era', 'order_events'].includes(command.action);
  state.historicalMapData = result;
  const activeIndex = result.eras.findIndex(row => row.id === (keepEra ? reading : result.active_era_id));
  if (activeIndex >= 0) state.historicalEraIndex = activeIndex;
  if (options.render !== false) renderChronicle();
  context.historyChanged?.();
  return result;
}

/* Both reading surfaces keep their place in this same list. */
async function selectEra(id, {readByEra = false} = {}) {
  const data = state.historicalMapData;
  const index = data?.eras.findIndex(row => row.id === id) ?? -1;
  if (index < 0) return;
  if (!await mayDiscardEra(id) || data !== state.historicalMapData) {
    renderChronicle();
    return;
  }
  stopChroniclePlayback();
  if (readByEra) state.chronicleScale = 'era';
  state.historicalEraIndex = index;
  state.chronicleEraEditId = id;
  const start = eraStarts([data.eras[index]])[0];
  if (byYear() && Number.isFinite(start)) state.chronicleYear = start;
  if (!state.chronicleEventDirty) clearChronicleEventForm();
  renderChronicle();
  context.historyChanged?.();
}

/* An edit from the History page may affect a form left open on the map. */
async function editFromHistory(command, data) {
  const step = command.action === 'undo' || command.action === 'redo';
  const eraDeleted = command.action === 'delete_era';
  const eventId = command.event_id || command.event?.id;
  const replacesEvent = step || (eraDeleted && state.historicalEditingEraId === command.era_id)
    || Boolean(eventId && state.historicalEditingEventId === eventId);
  if (replacesEvent && !await mayDiscardEvent()) return;
  if ((step || (command.era_id && state.chronicleEraDraftId === command.era_id
    && (eraDeleted || command.action === 'update_era'))) && !await mayDiscardEra()) return;
  if (state.activeWorldId !== data.worldId || state.historicalMapData !== data) {
    throw new Error(t('History changed. Reopen the entry to edit its current version.'));
  }
  const result = await historicalMapCommand(command);
  if (state.activeWorldId !== data.worldId) return;
  if (replacesEvent) {
    const found = editingEvent();
    if (found) editChronicleEvent(found.event, found.era);
    else clearChronicleEventForm();
  }
  return result;
}

async function loadHistoricalMap(options = {}) {
  const { signal } = options;
  if (signal?.aborted || !document.getElementById('tab-chronicle')) return;
  if (!state.activeWorldId) {
    state.historicalMapData = null;
    renderChronicle();
    return;
  }
  // The world's calendar (FK-12), read once per world; a change redraws.
  globalThis.AtlasWorldCalendar?.load?.(state.activeWorldId);
  if (state.historicalMapData?.worldId === state.activeWorldId && !options.force) {
    renderChronicle();
    connections?.refresh();
    return;
  }
  const worldId = state.activeWorldId;
  // A history already on screen stays readable, and its line says what it
  // shows, while it is read again.
  if (state.historicalMapData?.worldId !== worldId) setChronicleStatus(t('Reading authored historical eras…'));
  forgetGrowth();
  // Another world: its Chronicle opens on Read with nothing half-written.
  if (state.historicalMapData?.worldId !== state.activeWorldId) {
    state.chronicleEraDraftId = null;
    state.chronicleEraEditId = null;
    clearChronicleEventForm();
    contextOpener = null;
    setChronicleContext('read', {reveal: false});
  }
  const turn = ++chronicleTurn;
  state.chronicleStall = null;
  // Until this world's history arrives the Chronicle says it is reading,
  // rather than "No historical eras yet" with Write the first era live.
  if (state.historicalMapData?.worldId !== worldId) {
    state.chronicleReadingWorld = worldId;
    renderChronicle();
  }
  // A read that never answers is not an endless "Reading…": after a while
  // the Chronicle says why it is waiting and offers to read again (the
  // answer is still taken if it comes).
  const patience = setTimeout(() => {
    if (turn === chronicleTurn && chronicleReading()) {
      stallChronicle(worldId, t('The server has not answered for {seconds} seconds; a large world may still be opening.',
        {seconds: CHRONICLE_READ_PATIENCE_MS / 1000}));
    }
  }, CHRONICLE_READ_PATIENCE_MS);
  try {
    const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/historical-map`, { signal });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || t('Could not load historical map'));
    if (signal?.aborted || state.activeWorldId !== worldId || turn !== chronicleTurn) return false;
    result.worldId = worldId;
    // Read again as it is on screen (opening a world reads it as the tab
    // opens): drawn again, it took the focus from the event row a person
    // was moving with Alt+Up, or the row they were dragging.
    if (JSON.stringify(result) !== JSON.stringify(state.historicalMapData)) {
      state.historicalMapData = result;
      const activeIndex = result.eras.findIndex(row => row.id === result.active_era_id);
      state.historicalEraIndex = activeIndex >= 0 ? activeIndex : Math.max(0, result.eras.length - 1);
      const unsaved = state.chronicleEventDirty || state.chronicleEraDraftId ? null : unsavedDrafts()[draftKey()];
      renderChronicle();
      if (unsaved) restoreDrafts(unsaved);
      context.historyChanged?.();
    }
    connections?.refresh();
    history?.load({force: Boolean(options.force)});
  } catch (error) {
    if (state.activeWorldId !== worldId || turn !== chronicleTurn) return false;
    if (signal?.aborted) {
      // Stopped with this world still open and nothing read: say so, rather
      // than leave "Reading…" on the status line.
      if (state.historicalMapData?.worldId !== worldId) stallChronicle(worldId, t('The read was stopped before the history arrived.'));
      return false;
    }
    state.chronicleReadingWorld = null;
    state.historicalMapData = null;
    stallChronicle(worldId, error.message || t('Could not load historical map'));
  } finally {
    clearTimeout(patience);
    if (turn === chronicleTurn && state.chronicleReadingWorld === worldId) {
      state.chronicleReadingWorld = null;
      if (state.activeWorldId === worldId) renderChronicle();
    }
  }
}

/* How long a read of the history may take before the Chronicle says why it
   is waiting and offers to read again. */
const CHRONICLE_READ_PATIENCE_MS = 20000;

function stallChronicle(worldId, reason) {
  state.chronicleStall = {worldId, reason};
  renderChronicle();
  setChronicleStatus(reason, true);
}

/* The read of this world's history failed or has not answered: the reason,
   or '' while it is on its way or read. */
function chronicleStalled() {
  const stall = state.chronicleStall;
  return stall && stall.worldId === state.activeWorldId && state.historicalMapData?.worldId !== state.activeWorldId
    ? stall.reason : '';
}

/* The world's history is on its way (loadHistoricalMap). */
function chronicleReading() {
  return Boolean(state.activeWorldId) && state.chronicleReadingWorld === state.activeWorldId
    && state.historicalMapData?.worldId !== state.activeWorldId;
}

async function openEvent(id, branch = 'canon') {
  const worldId = state.activeWorldId;
  await loadHistoricalMap();
  if (!worldId || state.activeWorldId !== worldId) return false;
  const line = state.historicalMapData?.branches?.find(row => row.id === branch);
  if (!line || !line.eras.some(era => era.events.some(event => event.id === id))) {
    throw new Error(t('This Chronicle event or history is unavailable. Its scene reference is kept.'));
  }
  if (state.historicalMapData.branch_id !== branch) {
    if (!await mayDiscardEvent() || !await mayDiscardEra()) return false;
    if (state.activeWorldId !== worldId) return false;
    await historicalMapCommand({action: 'activate_branch', branch_id: branch});
  }
  if (state.activeWorldId !== worldId) return false;
  stopChroniclePlayback();
  setChronicleContext('read');
  const opened = await connections?.open(id);
  if (!opened && state.activeWorldId === worldId) {
    throw new Error(t('This Chronicle event could not be read. Its scene reference is kept; open Chronicle to retry.'));
  }
  return opened;
}

/* An event's kind by its name in the reader's language ("Border change"),
   not the id it is saved under ("border"). */
function eventKindName(type) {
  const row = (state.historicalMapData?.event_types || []).find(item => item.id === type);
  return row ? t(row.label) : String(type || '');
}

function chronicleMapViews() {
  if (openDisc()) return DISC_VIEWS;
  return (state.mapCatalog || []).filter(view =>
    view.available && view.layout === 'world-map' && view.url);
}

/* An event's title where its provenance is already said beside it (the
   Read list's small print, the map's colour key): a proposal without its
   "Proposal:" prefix, so twelve rows do not open with the same word. */
function shownTitle(event) {
  const title = told(event, 'title');
  if (event?.canon_status !== 'generated_proposal' || !/^Proposal:\s*/i.test(title)) return title;
  const rest = title.replace(/^Proposal:\s*/i, '');
  return rest.charAt(0).toLocaleUpperCase() + rest.slice(1);
}

/* `labelled` false leaves a point's title off its mark: the map's labels
   are placed together (chronicleLabels) so they never overlap or run off
   the sheet. A draft's short "Draft event" stays on its mark. */
function chronicleEventGeometry(event, historical = false, change = '', labelled = true, number = null) {
  const geometry = event.geometry || {};
  const classes = `chronicle-event chronicle-${escapeHtml(event.type || 'other')}${historical ? ' is-persistent' : ''}${change ? ` is-${change}` : ''}${event.id && event.id === highlightedEvent?.id && state.activeWorldId === highlightedEvent.world && state.historicalMapData?.branch_id === highlightedEvent.branch ? ' is-linked' : ''}`;
  // One renderer for every mark on a map: the same projection and seam
  // handling as a campaign track or a regional route.
  if (geometry.type === 'point' && geometry.coordinates?.length >= 2) {
    const [lon, lat] = geometry.coordinates;
    // Hovering a dot reads its whole title, then what it says.
    const said = [number ? `${number}. ${shownTitle(event)}` : shownTitle(event), told(event, 'description')]
      .filter(Boolean).join(' — ');
    return annotations.pointMarkup(lon, lat, {
      className: classes, colourVar: annotations.COLOUR_VARIABLES.event, colour: event.colour,
      // A shared spot's "1·2" needs a wider dot than one number does.
      radius: 7 + Math.max(0, String(number ?? '').length - 2) * 2.5,
      labelOffset: 11, label: labelled ? shownTitle(event) : '', badge: number ?? '',
      title: said, attributes: event.id ? {
        'data-chronicle-marker': event.id, role: 'button', tabindex: '0', 'aria-label': said,
        'aria-keyshortcuts': 'ArrowLeft ArrowRight',
      } : {},
    }, plate.project);
  }
  if ((geometry.type === 'line' || geometry.type === 'area') && geometry.coordinates?.length >= 2) {
    return annotations.pathMarkup(geometry.coordinates, {
      line: classes, colourVar: annotations.COLOUR_VARIABLES.event, colour: event.colour,
      title: told(event, 'title'), closed: geometry.type === 'area',
    }, plate.project);
  }
  return '';
}

/* Every point event on the map carries a number, the same one its row in
   the Read list shows, so a crowded continent reads as numbered dots
   rather than sentences on top of each other (UI audit 3.8). This era's
   events are numbered first, then the lasting events of earlier eras. */
const SHORT_LABEL_CHARS = 28;
function chronicleMarkerNumbers(rows = visibleChronicleEvents()) {
  const numbers = new Map();
  for (const row of [...rows].sort((a, b) => Number(a.historical) - Number(b.historical))) {
    const geometry = row.event.geometry || {};
    if (geometry.type !== 'point' || !(geometry.coordinates?.length >= 2) || !row.event.id) continue;
    if (!numbers.has(row.event.id)) numbers.set(row.event.id, numbers.size + 1);
  }
  return numbers;
}

/* Events placed on the same spot (a hearth founded, then a road opened
   from it) draw one dot over another, and only the top number showed: the
   Read list's event 1 had no dot to find. Each dot at a shared spot carries
   every number there, "1·2", so the list's numbers can all be found. */
function chronicleSharedBadges(rows, numbers) {
  const at = new Map();
  for (const row of rows) {
    const number = numbers.get(row.event.id);
    const [lon, lat] = row.event.geometry?.coordinates || [];
    if (!number || !Number.isFinite(Number(lon)) || !Number.isFinite(Number(lat))) continue;
    const spot = `${Number(lon).toFixed(2)},${Number(lat).toFixed(2)}`;
    if (!at.has(spot)) at.set(spot, []);
    at.get(spot).push(row.event.id);
  }
  const badges = new Map(numbers);
  for (const ids of at.values()) {
    if (ids.length < 2) continue;
    const shared = ids.map(id => numbers.get(id)).sort((a, b) => a - b).join('·');
    for (const id of ids) badges.set(id, shared);
  }
  return badges;
}

/* The selected event's whole title, and a short title on one line where
   it fits clear of the others (chronicle-views.js placeLabels); a longer
   title is the dot's number alone, read in full on hover, in the Read
   list, or by selecting it. The selected event is placed first, then
   this era's events, so an earlier era's lasting events give way. */
function chronicleLabels(rows, overlay, numbers = chronicleMarkerNumbers(rows)) {
  if (!DateViews?.placeLabels) return '';
  const points = [];
  const chosen = row => row.event.id && row.event.id === state.historicalEditingEventId;
  const order = (a, b) => Number(chosen(b)) - Number(chosen(a)) || Number(a.historical) - Number(b.historical);
  for (const row of [...rows].sort(order)) {
    const geometry = row.event.geometry || {};
    if (geometry.type !== 'point' || !(geometry.coordinates?.length >= 2)) continue;
    const projected = plate.project(Number(geometry.coordinates[0]), Number(geometry.coordinates[1]));
    if (!projected) continue;
    const title = shownTitle(row.event);
    const point = {x: projected.x, y: projected.y, radius: 7, historical: row.historical};
    if (chosen(row)) Object.assign(point, {text: title, selected: true});
    else if (title.length <= SHORT_LABEL_CHARS) Object.assign(point, {text: title, maxChars: SHORT_LABEL_CHARS, maxLines: 1});
    else point.text = '';
    points.push(point);
  }
  if (!points.length) return '';
  const placed = DateViews.labelMetrics(overlay, points, metrics => DateViews.placeLabels(points, {
    width: plate.width, height: plate.height, ...metrics,
  }));
  const markup = placed.map((label, at) => DateViews.labelMarkup(label,
    `chronicle-event-label${points[at].historical ? ' is-persistent' : ''}${points[at].selected ? ' is-selected' : ''}`)).join('');
  return markup ? `<g class="chronicle-labels" aria-hidden="true">${markup}</g>` : '';
}

function visibleChronicleEvents() {
  const eras = state.historicalMapData?.eras || [];
  const current = state.historicalEraIndex;
  const cumulative = chronicleElements().cumulative?.checked;
  if (byYear()) {
    // Read by year: what holds in the chosen year; with a second year, what
    // began and ended between them as well.
    const year = chronicleYearNow();
    const against = comparison();
    const options = {cumulative};
    if (!against) {
      return atYear(eras, year, options).map(row => ({event: row.event, historical: row.eraIndex < current, era: row.era}));
    }
    const changes = compareLines(against.eras, against.year, eras, year, options);
    return [
      ...changes.held.map(row => ({event: row.event, historical: row.eraIndex < current, era: row.era})),
      ...changes.began.map(row => ({event: row.event, historical: false, era: row.era, change: 'began'})),
      ...changes.ended.map(row => ({event: row.event, historical: false, era: row.era, change: 'ended'})),
    ];
  }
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
  // An event being edited already carries its name on the map; only a new
  // one is labelled a draft.
  const event = { title: state.historicalEditingEventId ? '' : t('Draft event'), type: el.eventType?.value || 'other',
    colour: '#ffffff', geometry: { type: geometry,
      coordinates: geometry === 'point' ? points[0] : points } };
  const handles = points.map(point => {
    const at = plate.project(point[0], point[1]);
    if (!at) return '';
    const { x, y } = at;
    return `<circle class="chronicle-draft-point" cx="${x.toFixed(2)}" cy="${y.toFixed(2)}" r="4"></circle>`;
  }).join('');
  // The draft can sit directly over its saved event while it is selected.
  // Only the saved mark owns the hit target; the drawing surface gets input.
  return `<g class="chronicle-draft">${chronicleEventGeometry(event)}${handles}</g>`;
}


/* The base sheet and the marks above it use the same stationary lens. */
function presentedSheet(view) {
  const open = openDisc();
  if (open) {
    const project = annotations.discProjector(open.sheet, open.disc, DISC_PLATE);
    plate = {id: `disc-${open.disc.face || 'front'}`, project, width: DISC_PLATE, height: DISC_PLATE,
      place: (fx, fy) => open.sheet.fromFraction(open.disc, fx, fy)};
    fitPlate(open);
    return view ? open.sheet.url(open.worldId, open.disc, view.view || 'relief') : '';
  }
  const id = view?.projection?.id || 'equirectangular';
  const [around, across] = (state.activeWorldData?.summary?.planet?.sheet_km || []).map(Number);
  if (around > 0 && across > 0) {
    // A belt too long for its height to be read is scrolled, never squashed.
    const width = Math.max(annotations.PLATE_WIDTH, LONG_PLATE * around / across);
    const height = width * across / around;
    plate = {id: `sheet-${around}-${across}`, project: annotations.sheetProjector(width, height), width, height};
  } else {
    plate = {id, project: annotations.plateProjector?.(id, projection) || annotations.projectWorld,
      width: annotations.PLATE_WIDTH, height: annotations.PLATE_HEIGHT};
  }
  fitPlate(null);
  const url = view ? mapViewUrl(view) : '';
  return url ? `${url}${url.includes('?') ? '&' : '?'}caption=0` : '';
}

/* The map's box takes the sheet's own shape, and a two-sided disc offers its
   other face. */
function fitPlate(open) {
  const {overlay} = chronicleElements();
  overlay?.setAttribute?.('viewBox', `0 0 ${Number(plate.width.toFixed(2))} ${Number(plate.height.toFixed(2))}`);
  const box = document.getElementById('chronicle-map');
  if (!box?.style) return;
  box.style.setProperty?.('--chronicle-aspect', String(Number((plate.width / plate.height).toFixed(4))));
  box.classList?.toggle('is-disc', Boolean(open));
  const faces = document.getElementById('chronicle-disc-faces');
  if (!faces) return;
  faces.hidden = !open?.two;
  faces.querySelectorAll?.('[data-chronicle-face]').forEach(button =>
    button.setAttribute('aria-pressed', String(button.dataset.chronicleFace === open?.disc.face)));
}

/* clientX/Y and the SVG screen matrix both use CSS pixels. Inverting that
   matrix takes the browser's current layout and transforms back to plate
   units, before undoing the sheet's geographic projection. */
function chroniclePointer(overlay, event) {
  const matrix = overlay.getScreenCTM();
  if (!matrix) return null;
  const client = overlay.createSVGPoint();
  client.x = event.clientX;
  client.y = event.clientY;
  const point = client.matrixTransform(matrix.inverse());
  const {x, y, width, height} = overlay.viewBox.baseVal;
  const fx = (point.x - x) / width, fy = (point.y - y) / height;
  if (fx < 0 || fx > 1 || fy < 0 || fy > 1) return null;
  if (plate.place) return plate.place(fx, fy);
  return projection?.fromFraction(plate.id.startsWith('sheet-') ? 'equirectangular' : plate.id, fx, fy);
}

function renderChronicleMap() {
  // Reading the world's panels may load history in the background. The
  // active Chronicle paints on entry, so only it should request the map.
  if (!document.getElementById('tab-chronicle')?.classList?.contains('active')) return;
  const data = state.historicalMapData?.worldId === state.activeWorldId
    ? state.historicalMapData : null;
  const era = data && activeHistoricalEra();
  const running = history?.running?.() || trade?.active();
  const el = chronicleElements();
  if (!era || !state.activeWorldId) {
    // Only an empty Chronicle needs the first-page backdrop. While the
    // saved history loads, its era may still choose a different sheet.
    const views = data ? chronicleMapViews() : [];
    const relief = views.find(row => row.id === 'relief');
    const ground = (running && relief) || views.find(row => row.id === 'style_realms') || relief;
    const groundUrl = presentedSheet(ground);
    if (groundUrl) {
      if (el.image?.getAttribute('src') !== groundUrl) el.image.src = groundUrl;
    } else el.image?.removeAttribute('src');
    el.image?.closest?.('.chronicle-map')?.classList.toggle('map-loaded', el.image.hasAttribute('src'));
    document.getElementById('chronicle-map')?.classList?.toggle('is-first-page', Boolean(state.activeWorldId));
    if (el.overlay) el.overlay.innerHTML = trade?.markup(plate.project) || '';
    if (trade?.active() && groundUrl) { el.empty?.classList.add('hidden'); return; }
    const begins = Boolean(data?.lore_history);
    const stalled = chronicleStalled();
    const reading = chronicleReading() || Boolean(stalled);
    if (el.emptyTitle) el.emptyTitle.textContent = stalled ? t('The history has not been read')
      : reading ? t('Reading authored historical eras…')
        : state.activeWorldId ? t('Start this world’s Chronicle') : t('Open a generated world first');
    if (el.emptyRetry) el.emptyRetry.hidden = !stalled;
    if (el.emptyDetail) {
      el.emptyDetail.textContent = !state.activeWorldId ? '' : stalled ? stalled
        : data?.lore_draft === 'set_aside'
          ? t('You set the drafted history aside. Begin again from what the world’s lore tells, write the first era yourself, or let centuries of history run.')
          : begins ? t('Begin from what the world’s lore tells, write the first era yourself, or let centuries of history run.')
            : t('This world’s lore tells no history yet. Write the first era yourself, or let centuries of history run.');
      el.emptyDetail.hidden = !state.activeWorldId || (reading && !stalled);
    }
    el.emptyInitialize?.classList.toggle('hidden', !begins);
    el.emptyActions?.classList.toggle('hidden', !state.activeWorldId || reading);
    el.empty?.classList.remove('hidden');
    return;
  }
  document.getElementById('chronicle-map')?.classList?.remove('is-first-page');
  const views = chronicleMapViews();
  const shownYear = byYear() ? chronicleYearNow() : null;
  // The present-day realms sheet would draw today's borders under the run's
  // borders of the year; the relief sheet carries the run instead.
  const wanted = (running || historyShown(shownYear)) && data.base_map_view === 'style_realms'
    ? 'relief' : data.base_map_view;
  const view = views.find(row => row.id === wanted)
    || views.find(row => row.id === 'style_realms')
    || views.find(row => row.id === 'relief') || views[0];
  const url = presentedSheet(view);
  if (url) {
    if (el.image?.getAttribute('src') !== url) el.image.src = url;
    el.image?.closest?.('.chronicle-map')?.classList.add('map-loaded');
    el.empty?.classList.add('hidden');
  } else {
    if (el.emptyTitle) el.emptyTitle.textContent = t('No whole-world base map is available');
    if (el.emptyDetail) { el.emptyDetail.textContent = t('The era is kept.'); el.emptyDetail.hidden = false; }
    el.emptyActions?.classList.add('hidden');
    el.empty?.classList.remove('hidden');
  }
  const events = visibleChronicleEvents();
  const year = byYear() ? chronicleYearNow() : null;
  if (year != null) trade?.sync(year);
  const political = trade?.markup(plate.project) || (historyShown(year) ? history.markup(year, plate) : '');
  // The run's political map replaces the realms-growing shading: both are
  // the realms in a year, and the run's is what happened.
  const numbers = chronicleMarkerNumbers(events);
  const badges = chronicleSharedBadges(events, numbers);
  // The labels go under the marks: a label never covers a dot, and a
  // leader line from a label to its dot passes under the dots between.
  el.overlay.innerHTML = (political || growthMarkup()) + chronicleLabels(events, el.overlay, numbers)
    + events.map(row => chronicleEventGeometry(row.event, row.historical, row.change, false,
      badges.get(row.event.id))).join('') + chronicleDraftMarkup();
  el.overlay.classList?.toggle('is-history', Boolean(political));
  renderGrowthNote();
}

/* The run's political map is shown for a year the run covers, read by year. */
function historyShown(year) {
  return Boolean(history) && byYear() && Number.isFinite(year) && history.active(year);
}

/* A world with a history run opens its Chronicle by year, at the run's first
   year, unless the author has chosen how to read it this session. */
function openOnTheRun() {
  const range = history?.range();
  if (!range || state.chronicleScaleChosen || state.chronicleScale === 'year') return;
  state.chronicleScale = 'year';
  state.chronicleYear = range.min;
  renderChronicle();
}

/* After a run: read the Chronicle it wrote, by year, from the run's first year. */
async function afterHistoryRun() {
  const worldId = state.activeWorldId;
  await loadHistoricalMap({force: true});
  if (state.activeWorldId !== worldId) return;
  const range = history?.range();
  if (range) {
    state.chronicleScale = 'year';
    state.chronicleYear = range.min;
  }
  renderChronicle();
}

/* ---- The realms grow: the simulation drew each realm by flooding out
   from its seat, nearest ground first (world_data's realm_growth_km); read
   by year, the Chronicle spreads that order over the author's years. ---- */
const growth = {worldId: null, available: null, max: 0, byReach: new Map(), loading: new Set()};

function loadGrowth(reach) {
  const worldId = state.activeWorldId;
  const key = reach === null ? 'base' : reach;
  if (!worldId || typeof request !== 'function' || growth.loading.has(key)) return;
  growth.loading.add(key);
  const suffix = reach === null ? '' : `?reach_km=${reach}`;
  request(`/api/worlds/${encodeURIComponent(worldId)}/realm-shapes` + suffix)
    .then(response => response.json().then(body => ({ok: response.ok, body})))
    .then(({ok, body}) => {
      if (!ok || state.activeWorldId !== worldId) return;
      if (growth.worldId !== worldId) Object.assign(growth, {worldId, byReach: new Map()});
      growth.available = Boolean(body.growth);
      growth.max = Number(body.max_reach_km) || 0;
      if (reach !== null) growth.byReach.set(reach, body);
      renderChronicleMap();
    })
    .catch(() => {})
    .finally(() => growth.loading.delete(key));
}

function forgetGrowth() {
  Object.assign(growth, {worldId: null, available: null, max: 0, byReach: new Map()});
}

function currentGrowth() {
  const setting = state.historicalMapData?.realm_growth;
  if (!byYear() || !setting?.enabled) return {setting: null};
  if (growth.worldId !== state.activeWorldId || growth.available === null) {
    loadGrowth(null);
    return {setting, pending: true};
  }
  if (!growth.available) return {setting, missing: true};
  return {setting, reach: growthReach(setting, chronicleYearNow(), growth.max)};
}

function ringsPath(rings) {
  return (rings || []).map(ring => (annotations.ringRuns || annotations.segments)(densify(ring), plate.project)
    .map(points => `M${annotations.pointsAttribute(points).split(' ').join(' L')}Z`).join('')).join('');
}

/* A traced ring closed and walked in steps of a few degrees: its straight
   runs are long, and a projection bends them (and a run longer than half the
   world would read as a crossing of the seam). */
function densify(ring, step = 4) {
  const out = [];
  const points = ring.length ? [...ring, ring[0]] : [];
  points.forEach((point, index) => {
    if (index === 0) { out.push(point); return; }
    const [lon0, lat0] = points[index - 1];
    const [lon1, lat1] = point;
    const parts = Math.max(1, Math.ceil(Math.max(Math.abs(lon1 - lon0), Math.abs(lat1 - lat0)) / step));
    for (let part = 1; part <= parts; part += 1) {
      out.push([lon0 + (lon1 - lon0) * part / parts, lat0 + (lat1 - lat0) * part / parts]);
    }
  });
  return out;
}

function growthMarkup() {
  const now = currentGrowth();
  if (!now.setting || now.reach === null || now.reach === undefined) return '';
  const shapes = growth.byReach.get(now.reach);
  if (!shapes) { loadGrowth(now.reach); return ''; }
  const unheld = (shapes.unheld || []).length
    ? `<path class="chronicle-unheld" fill-rule="evenodd" d="${ringsPath(shapes.unheld)}"><title>${escapeHtml(t("No realm's yet"))}</title></path>` : '';
  const held = (shapes.realms || []).map(realm =>
    `<path class="chronicle-held" fill-rule="evenodd" d="${ringsPath(realm.rings)}"><title>${escapeHtml(realm.name)}</title></path>`).join('');
  return `<g class="chronicle-growth" data-reach-km="${now.reach}">${unheld}${held}</g>`;
}

function renderGrowthNote() {
  const el = chronicleElements();
  if (!el.growthNote) return;
  const now = currentGrowth();
  let text = '';
  if (now.missing) text = t('Rebuild this world to watch its realms grow.');
  else if (now.setting && now.reach !== null && now.reach !== undefined) {
    text = t('Inferred borders. Realms hold ground within {distance} of their seats.', {distance: formatKm(now.reach)});
  } else if (now.setting && !now.pending) text = t('The realms stand at their borders.');
  el.growthNote.textContent = text;
  el.growthNote.classList.toggle('hidden', !text);
}

/* Saved one at a time, each reading the controls as they are when it goes,
   so a year typed and the switch clicked straight after cannot undo it. */
let growthSaves = Promise.resolve();
let growthPending = 0;

function saveRealmGrowth() {
  growthPending += 1;
  growthSaves = growthSaves.then(async () => {
    const el = chronicleElements();
    const range = yearRange(state.historicalMapData?.eras);
    try { requireYears(el.growthStart, el.growthEnd); } catch (error) {
      growthPending -= 1;
      setChronicleStatus(error.message, true);
      return;
    }
    const start = yearInput(el.growthStart);
    const end = yearInput(el.growthEnd);
    const realm_growth = {
      enabled: Boolean(el.growthToggle?.checked),
      start_year: start ?? range?.min ?? null,
      end_year: end ?? range?.max ?? null,
    };
    try {
      await historicalMapCommand({action: 'set_realm_growth', realm_growth},
        {render: growthPending === 1, region: el.image});
      if (growthPending === 1) {
        setChronicleStatus(realm_growth.enabled
          ? t('The realms grow from year {start} to year {end}.', {start: calendarYear(realm_growth.start_year), end: calendarYear(realm_growth.end_year)})
          : t('The realms stand at their borders in every year.'));
      }
    } catch (error) { setChronicleStatus(error.message, true); }
    finally { growthPending -= 1; }
  });
  globalThis.CartoVoxClose?.follow('growth', 'Realm growth in Chronicle', growthSaves);
  return growthSaves;
}

/* The era scrubber and its legend, shown only once there is an era to scrub. */
function showEraControls(el, shown) {
  el.position?.parentElement?.classList.toggle('hidden', !shown);
  el.timeline?.classList.toggle('hidden', !shown);
  el.legend?.closest('section')?.classList.toggle('hidden', !shown);
  // Playing, persisting and reading by year need eras to act on; Undo stays,
  // since it may be what brings the eras back. "Edit this era" waits too.
  for (const node of [el.play, el.cumulative?.closest('label'), el.scale?.closest('label'), el.editEra]) {
    if (node) node.hidden = !shown;
  }
}

function renderChronicle() {
  connections?.reconcile();
  dateViews?.render();
  history?.render();
  renderChronicleUndo();
  fillParticipantPicker();
  const data = state.historicalMapData;
  const fateLine = document.getElementById('chronicle-home-fate');
  if (fateLine) {
    const fate = data?.home_fate;
    fateLine.hidden = !fate;
    fateLine.textContent = fate ? t(fate.i18n.chronicle_line.key, fate.i18n.chronicle_line.values) : '';
  }
  // Read by year, the era shown is the one the year falls in.
  if (byYear()) {
    const index = eraAt(data.eras, chronicleYearNow());
    if (index >= 0) state.historicalEraIndex = index;
  }
  const era = activeHistoricalEra();
  const el = chronicleElements();
  const hasWorld = Boolean(state.activeWorldId);
  renderLoreDraft();
  if (!era) {
    // Beginning from the lore's history is offered only while it can.
    el.initialize.classList.toggle('hidden', !data?.lore_history);
    el.sync.classList.add('hidden');
    el.editor?.classList.add('hidden');
    const reading = chronicleReading();
    el.initialize.disabled = !hasWorld || reading;
    el.addEra.disabled = !hasWorld || reading;
    el.sync.disabled = !hasWorld || reading;
    el.heading.textContent = chronicleStalled() ? t('The history has not been read')
      : reading ? t('Reading authored historical eras…') : t('No historical eras yet');
    el.summary.textContent = '';
    el.play.disabled = true;
    el.timeline.min = '0'; el.timeline.max = '0'; el.timeline.value = '0';
    syncChronicleSteps();
    if (el.scale) {
      el.scale.value = 'era';
      InteractionState.setDisabled(el.scale, true);
    }
    el.compare?.closest('.chronicle-compare')?.classList.add('hidden');
    el.changesPanel?.classList.add('hidden');
    el.position.textContent = t('Era {index} of {count}', {index: 0, count: 0}); el.year.textContent = t('Undated');
    // With no era there is nothing to read along: no "Era 0 of 0" over an
    // empty slider, no empty legend, and "Edit this era" says why it waits.
    showEraControls(el, false);
    if (el.editEra) el.editEra.disabled = true;
    el.events.innerHTML = '';
    if (el.eventsHeading) el.eventsHeading.textContent = t('Events in this era');
    renderReadLine(null);
    renderDrafts();
    el.legend.innerHTML = '';
    renderChronicleMap();
    setChronicleStatus('');
    return;
  }
  el.editor?.classList.remove('hidden');
  el.addEra.disabled = false;
  el.sync.disabled = !hasWorld;
  showEraControls(el, true);
  renderChronicleBranches();
  el.initialize.classList.add('hidden');
  // A drafted history is the lore's own: there is nothing new to bring in.
  el.sync.classList.toggle('hidden', Boolean(data.draft));
  // The era editor holds the era with unsaved changes, if there is one, so
  // reading on to another year does not throw the changes away.
  const editing = editingEra();
  el.eraSelect.innerHTML = data.eras.map(row =>
    `<option value="${escapeHtml(row.id)}" ${row.id === editing.id ? 'selected' : ''}>${escapeHtml(calendarTitle(row.title))}</option>`).join('');
  if (state.chronicleEraDraftId !== editing.id) {
    showEra(editing);
  }
  if (el.eraHeading) el.eraHeading.textContent = calendarTitle(editing.title);
  const views = chronicleMapViews();
  el.baseMap.innerHTML = views.map(view =>
    `<option value="${escapeHtml(view.id)}" ${view.id === data.base_map_view ? 'selected' : ''}>${escapeHtml(t(view.title))}</option>`).join('');
  // Refilled on every render; a kind already chosen for a draft survives it.
  const kind = el.eventType.value;
  el.eventType.innerHTML = (data.event_types || []).map(row =>
    `<option value="${escapeHtml(row.id)}">${escapeHtml(t(row.label))}</option>`).join('');
  if (kind && (data.event_types || []).some(row => row.id === kind)) el.eventType.value = kind;
  renderEventHeading();
  el.heading.textContent = calendarTitle(era.title);
  el.summary.textContent = told(era, 'summary') || t('An authored era of the world.');
  const range = displayRange(data.eras);
  if (!range) state.chronicleScale = 'era';
  if (el.scale) {
    InteractionState.setDisabled(el.scale, !range);
    el.scale.value = byYear() ? 'year' : 'era';
  }
  el.compare?.closest('.chronicle-compare')?.classList.toggle('hidden', !byYear());
  // A history run draws the realms of each year itself; growing them from
  // their seats would be a second, contradicting answer.
  el.growthToggle?.closest('.chronicle-growth-controls')?.classList.toggle('hidden',
    !byYear() || historyShown(chronicleYearNow()));
  if (el.growthToggle && !growthPending) {
    const setting = data.realm_growth || {};
    el.growthToggle.checked = Boolean(setting.enabled);
    if (document.activeElement !== el.growthStart) show(el.growthStart, 'year', setting.start_year);
    if (document.activeElement !== el.growthEnd) show(el.growthEnd, 'year', setting.end_year);
  }
  let listed = era.events || [];
  if (byYear()) {
    const year = chronicleYearNow();
    el.timeline.min = String(range.min);
    el.timeline.max = String(range.max);
    el.timeline.value = String(year);
    el.timeline.setAttribute('aria-label', t('Chronicle year'));
    el.position.textContent = t('Year {year}', {year: calendarYear(year)});
    el.year.textContent = `${calendarTitle(era.title)} · ${calendarEra(era.year_label)}`;
    el.play.disabled = range.max <= range.min;
    listed = atYear(data.eras, year, {cumulative: el.cumulative?.checked}).map(row => row.event);
    if (el.eventsHeading) el.eventsHeading.textContent = t('Events in year {year}', {year: calendarYear(year)});
  } else {
    el.timeline.min = '0';
    el.timeline.max = String(Math.max(0, data.eras.length - 1));
    el.timeline.value = String(state.historicalEraIndex);
    el.timeline.setAttribute('aria-label', t('Chronicle era of people and realms'));
    el.position.textContent = t('Era {index} of {count}', {index: state.historicalEraIndex + 1, count: data.eras.length});
    el.year.textContent = calendarEra(era.year_label);
    el.play.disabled = data.eras.length < 2;
    if (el.eventsHeading) el.eventsHeading.textContent = t('Events in this era');
  }
  syncChronicleSteps();
  renderChronicleChanges();
  // An event's end_year is exclusive (the first year it no longer holds),
  // so a one-year event reads "105", not "105–106".
  const yearText = event => Number.isFinite(event.year)
    ? ` · ${Number.isFinite(event.end_year) && event.end_year - 1 > event.year
      ? calendarSpan(event.year, event.end_year - 1) : calendarYear(event.year)}` : '';
  // Read holds no editing control: an event is a row to select, and
  // selecting it opens its editor. Every row says where the event came from.
  // Read by era, the rows are the era's own order, so they can be dragged
  // into another (or moved with Alt+Up and Alt+Down); read by year they
  // follow the years.
  const orderable = !byYear() && listed.length > 1;
  el.events.classList.toggle('is-orderable', orderable);
  if (orderable) el.events.title = t('Drag an event into its place, or select it and press Alt+Up or Alt+Down');
  else el.events.removeAttribute?.('title');
  const numbers = chronicleMarkerNumbers();
  el.events.innerHTML = listed.length ? listed.map(event => {
    const from = provenance(event);
    // The number its dot carries on the map.
    const number = numbers.get(event.id);
    const marker = number ? `<b class="chronicle-marker-number" aria-hidden="true">${number}</b>` : '';
    const chosen = chronicleContext() === 'read' && state.chronicleReadEventId
      ? state.chronicleReadEventId : state.historicalEditingEventId;
    const selected = event.id === chosen;
    const drag = orderable ? ` draggable="true" data-chronicle-order="${escapeHtml(event.id)}"` : '';
    const keys = orderable ? ' aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown"' : '';
    return `
    <article role="listitem"${selected ? ' class="is-selected"' : ''}${drag}><button type="button" data-tip="Read this event, or edit it while Edit is open." data-chronicle-edit-event="${escapeHtml(event.id)}"${selected ? ' aria-current="true"' : ''}${keys}><i style="--event-colour:${escapeHtml(event.colour)}"></i>${marker}<span><strong>${escapeHtml(shownTitle(event))}</strong><small><em class="chronicle-provenance" data-provenance="${from.kind}">${escapeHtml(from.label)}</em> · ${escapeHtml(eventKindName(event.type))}${escapeHtml(yearText(event))} · ${escapeHtml(eventPlaceText(event))}${eventMeasure(event)}${event.persistent ? ` · ${escapeHtml(t('lasts into later eras'))}` : ''}</small></span></button><button type="button" class="text-btn chronicle-connect-event" data-tip="Read the places and writing linked to this event." data-chronicle-connect-event="${escapeHtml(event.id)}" aria-label="${escapeHtml(t('Places and writing for {title}', {title: told(event, 'title')}))}" data-i18n="Places &amp; writing ↗">Places &amp; writing ↗</button></article>`;
  }).join('')
    : `<p class="side-note" data-keep-note>${escapeHtml(byYear() ? t('Nothing recorded in this year.') : t('No events in this era.'))}</p>`;
  renderReadLine(era);
  renderDrafts();
  el.legend.innerHTML = (data.event_types || []).map(row =>
    `<span><i style="--event-colour:${escapeHtml(row.colour)}"></i>${escapeHtml(t(row.label))}</span>`).join('');
  renderChronicleMap();
  const eventCount = data.eras.reduce((sum, row) => sum + row.events.length, 0);
  const eraText = data.eras.length === 1 ? t('1 era') : t('{count} eras', {count: data.eras.length});
  const eventText = eventCount === 1 ? t('1 mapped or recorded event')
    : t('{count} mapped or recorded events', {count: eventCount});
  setChronicleStatus(`${eraText} · ${eventText}${skippedRecordNote(data)}`);
}

/* The era's events in a new order: `id` moved to `index` among them. The
   server keeps the order and Undo names it; a list read before another
   edit added or removed an event is refused and read again. */
async function moveChronicleEvent(id, index) {
  const era = activeHistoricalEra();
  const ids = (era?.events || []).map(row => row.id);
  const from = ids.indexOf(id);
  const to = Math.max(0, Math.min(ids.length - 1, index));
  if (!era || from < 0 || from === to) return false;
  ids.splice(from, 1);
  ids.splice(to, 0, id);
  try {
    await historicalMapCommand({ action: 'order_events', era_id: era.id, order: ids },
      { region: chronicleElements().events });
  } catch (error) {
    setChronicleStatus(error.message, true);
    await loadHistoricalMap();
    return false;
  }
  const title = told(era.events.find(row => row.id === id), 'title');
  setChronicleStatus(t('Moved “{title}” to place {place} of {count}', { title, place: to + 1, count: ids.length }));
  // The moved row keeps the focus, so Alt+Up can be pressed again.
  [...(chronicleElements().events.querySelectorAll?.('[data-chronicle-edit-event]') || [])]
    .find(button => button.dataset.chronicleEditEvent === id)?.focus?.();
  return true;
}

/* The world's realms, peoples, rulers and named faiths, offered for the
   participants box so a war is between the realms the Compendium knows
   rather than a typo of one. Filled again only when the lore changes. */
let participantLore = null;
function fillParticipantPicker() {
  const picker = document.getElementById('chronicle-event-add-participant');
  const lore = state.activeWorldData?.lore || null;
  if (!picker || lore === participantLore) return;
  participantLore = lore;
  const names = rows => [...new Set(rows.map(name => String(name || '').trim()).filter(Boolean))]
    .sort((a, b) => a.localeCompare(b));
  const groups = [
    ['Realms', names((lore?.realms || []).map(row => row.name))],
    ['Peoples', names((lore?.cultures || []).map(row => row.name))],
    ['Rulers', names((lore?.realms || []).map(row => row.ruler?.name))],
    // An unnamed faith is a question the world asks, not a party to a war.
    ['Faiths', names((lore?.religions || []).filter(row => row.name_status !== 'unset'
      && !/^Faith question for /.test(String(row.name || ''))).map(row => row.name))],
  ].filter(([, rows]) => rows.length);
  const first = picker.options[0]?.outerHTML || '<option value=""></option>';
  // Group labels are attributes the page translator does not reach.
  const say = key => globalThis.AtlasInterfaceLanguage?.t?.(key) || key;
  picker.innerHTML = first + groups.map(([label, rows]) => `<optgroup label="${escapeHtml(say(label))}">${
    rows.map(name => `<option value="${escapeHtml(name)}">${escapeHtml(name)}</option>`).join('')}</optgroup>`).join('');
  picker.disabled = !groups.length;
}

/* A chosen name joins the participants once, at the end of the list. */
function addParticipant() {
  const el = chronicleElements();
  const picker = document.getElementById('chronicle-event-add-participant');
  const name = String(picker?.value || '').trim();
  if (!name || !el.eventParticipants) return;
  const current = el.eventParticipants.value.split(',').map(value => value.trim()).filter(Boolean);
  if (!current.some(value => value.toLocaleLowerCase() === name.toLocaleLowerCase())) current.push(name);
  el.eventParticipants.value = current.join(', ');
  picker.value = '';
  markEventDraft();
}

/* Undo and Redo name the Chronicle edit they would take back or put again
   (world/historical_maps.py keeps the steps beside the Chronicle). */
function renderChronicleUndo() {
  const steps = state.historicalMapData?.undo || {};
  const name = (button, verb, label) => {
    if (!button) return;
    button.disabled = !label || !state.activeWorldId;
    const text = label ? (verb === 'Undo' ? t('Undo {label}', {label}) : t('Redo {label}', {label}))
      : (verb === 'Undo' ? t('Nothing to undo') : t('Nothing to redo'));
    button.title = text;
    button.setAttribute('aria-description', text);
  };
  name(document.getElementById('chronicle-undo'), 'Undo', told(steps, 'undo'));
  name(document.getElementById('chronicle-redo'), 'Redo', told(steps, 'redo'));
}

/* Unsaved work in the editor is asked about first: the step replaces the
   era or event it was being written against. */
async function stepChronicle(direction) {
  if (!await mayDiscardEvent() || !await mayDiscardEra()) return;
  state.chronicleEraDraftId = null;
  const control = document.getElementById(direction === 'undo' ? 'chronicle-undo' : 'chronicle-redo');
  try {
    const result = await historicalMapCommand({ action: direction },
      { control, working: direction === 'undo' ? t('Undoing…') : t('Redoing…') });
    clearChronicleEventForm();
    const label = told(result?.stepped, 'label') || t('the last Chronicle edit');
    setChronicleStatus(direction === 'undo' ? t('Undid {label}.', {label}) : t('Redid {label}.', {label}));
  } catch (error) { setChronicleStatus(error.message, true); }
}

/* Which history is being read, and which era of it. */
function renderReadLine(era) {
  const el = chronicleElements();
  if (el.editEra) el.editEra.disabled = !era;
  if (!el.readLine) return;
  if (!era) {
    el.readLine.textContent = !state.activeWorldId ? t('No world open.')
      : chronicleStalled() ? t('The history has not been read.')
        : chronicleReading() ? t('Reading authored historical eras…') : t('No history yet.');
    return;
  }
  const data = state.historicalMapData;
  const line = (data?.branches || []).find(row => row.id === data.branch_id);
  const which = data?.draft ? t('Drafted history')
    : !data?.branch_id || data.branch_id === 'canon'
      ? t('Canon history') : t('The branch “{title}”', {title: line?.title || data.branch_id});
  el.readLine.textContent = `${which} · ${calendarTitle(era.title)}`;
}

/* A Chronicle nobody has started shows the history its world's lore tells
   (world/historical_maps.py): the banner says where it came from, what
   keeping it does, and offers the blank page instead. */
function renderLoreDraft() {
  const el = chronicleElements();
  const draft = state.activeWorldId ? state.historicalMapData?.draft : null;
  if (!el.loreDraft) return;
  el.loreDraft.hidden = !draft;
  if (!draft || !el.loreDraftDetail) return;
  el.loreDraftDetail.textContent = t('{events} {events|one:event|other:events} across {eras} {eras|one:era|other:eras}, from what the build recorded: the realms’ seats and borders, faith questions and places of power. {proposals} are proposals for you to accept, change or delete. Nothing is saved until you keep it, and editing any entry keeps it.',
    {events: draft.events, eras: draft.eras, proposals: draft.proposals});
}

async function setAsideLoreDraft() {
  const el = chronicleElements();
  try {
    await historicalMapCommand({ action: 'set_aside_draft' },
      { control: el.setAsideLoreDraft, working: t('Clearing…') });
  } catch (error) { setChronicleStatus(error.message, true); }
}

/* The lines of history: canon and the author's branches. */
function renderChronicleBranches() {
  const el = chronicleElements();
  const data = state.historicalMapData;
  const lines = data?.branches || [];
  if (el.branchNote) {
    const line = lines.find(row => row.id === data?.branch_id);
    el.branchNote.textContent = !data || data.branch_id === 'canon'
      ? t('Edits change the canon history.')
      : t('Edits change only “{title}”; canon is not touched.', {title: line?.title || t('this branch')});
  }
  if (el.branch) {
    el.branch.innerHTML = lines.map(row => `<option value="${escapeHtml(row.id)}"${row.id === data.branch_id ? ' selected' : ''}>${escapeHtml(row.id === 'canon' ? t(row.title) : row.title)}${row.id === 'canon' ? '' : ` · ${escapeHtml(t('{count} {count|one:event|other:events}', {count: row.event_count}))}`}</option>`).join('');
  }
  const canon = !data || data.branch_id === 'canon';
  if (el.branchAdopt) el.branchAdopt.disabled = canon;
  if (el.branchDelete) el.branchDelete.disabled = canon;
  if (el.compareBranch) {
    const chosen = el.compareBranch.value;
    el.compareBranch.innerHTML = '<option value="" data-i18n="this history">this history</option>' + lines.filter(row => row.id !== data?.branch_id)
      .map(row => `<option value="${escapeHtml(row.id)}"${row.id === chosen ? ' selected' : ''}>${escapeHtml(calendarTitle(row.title))}</option>`).join('');
  }
}

/* What began and ended between the compared year and the chosen one. */
/* Previous and Next step along the timeline; at its first or last stop
   (and with one era, at both) the way that goes nowhere is disabled
   rather than a click that does nothing. */
function syncChronicleSteps() {
  const el = chronicleElements();
  if (!el.timeline) return;
  const value = Number(el.timeline.value);
  document.querySelectorAll?.('[data-chronicle-step]').forEach(button => {
    const back = Number(button.dataset.chronicleStep) < 0;
    const disabled = el.timeline.disabled
      || (back ? value <= Number(el.timeline.min) : value >= Number(el.timeline.max));
    InteractionState.setDisabled(button, disabled, back
      ? 'There is no earlier point on this timeline.' : 'There is no later point on this timeline.');
  });
}

function renderChronicleChanges() {
  const el = chronicleElements();
  const against = comparison();
  if (!el.changesPanel) return;
  el.changesPanel.classList.toggle('hidden', !against);
  if (!against) return;
  const year = chronicleYearNow();
  const changes = compareLines(against.eras, against.year, state.historicalMapData.eras, year,
    {cumulative: el.cumulative?.checked});
  const names = rows => rows.map(row => escapeHtml(told(row.event, 'title'))).join(', ') || escapeHtml(t('nothing'));
  el.changesHeading.textContent = against.other
    ? t('{title} in year {from}, against this history in year {year}', {title: against.title, from: calendarYear(against.year), year: calendarYear(year)})
    : t('Between year {from} and year {year}', {from: calendarYear(against.year), year: calendarYear(year)});
  // Across two histories the question is what each has that the other has not.
  const [began, ended, held] = (against.other
    ? [t('Only in this history'), t('Only in {title}', {title: against.title}), t('In both')]
    : [t('Began'), t('Ended'), t('Held throughout')]).map(escapeHtml);
  el.changes.innerHTML = `<p><strong>${began}:</strong> ${names(changes.began)}</p>
    <p><strong>${ended}:</strong> ${names(changes.ended)}</p>
    <p><strong>${held}:</strong> ${names(changes.held)}</p>`;
}

function stopChroniclePlayback() {
  if (state.chroniclePlaybackTimer) clearIntervalTimer(state.chroniclePlaybackTimer);
  state.chroniclePlaybackTimer = null;
  const play = chronicleElements().play;
  if (play) { play.textContent = t('▶ Play'); play.setAttribute('aria-pressed', 'false'); }
}

function toggleChroniclePlayback() {
  if (state.chroniclePlaybackTimer) return stopChroniclePlayback();
  const eras = state.historicalMapData?.eras || [];
  if (byYear()) {
    // By year, a playback crosses the whole chronicle in about sixty steps.
    const range = displayRange(eras);
    if (!range || range.max <= range.min) return;
    const step = Math.max(1, Math.round((range.max - range.min) / 60));
    if (chronicleYearNow() >= range.max) state.chronicleYear = range.min;
    renderChronicle();
    const el = chronicleElements();
    el.play.textContent = t('❚❚ Pause'); el.play.setAttribute('aria-pressed', 'true');
    state.chroniclePlaybackTimer = setIntervalTimer(() => {
      if (chronicleYearNow() >= range.max) { stopChroniclePlayback(); return; }
      state.chronicleYear = Math.min(range.max, chronicleYearNow() + step);
      renderChronicle();
    }, 400);
    return;
  }
  if (eras.length < 2) return;
  const el = chronicleElements();
  if (state.historicalEraIndex >= eras.length - 1) {
    state.historicalEraIndex = 0;
    renderChronicle();
  }
  el.play.textContent = t('❚❚ Pause'); el.play.setAttribute('aria-pressed', 'true');
  state.chroniclePlaybackTimer = setIntervalTimer(() => {
    if (state.historicalEraIndex >= eras.length - 1) {
      stopChroniclePlayback();
      return;
    }
    state.historicalEraIndex += 1;
    renderChronicle();
  }, 1500);
}

function readStateChanges() {
  return [...(chronicleElements().stateChanges?.querySelectorAll('[data-state-change]') || [])].map((row,index) =>
    ({...(state.chronicleMapChanges?.[index] || {}), ...Object.fromEntries(['action','target_id','name','realm_id','route_kind'].map(key =>
      [key, row.querySelector(`[data-state-field="${key}"]`)?.value || '']))}));
}

function renderStateChanges(rows) {
  const el = chronicleElements();
  if (!el.stateChanges) return;
  const choices = state.historicalMapData?.state_targets || {};
  const actions = state.historicalMapData?.state_actions || [];
  state.chronicleMapChanges = rows;
  const options = (values, selected, empty) => {
    const all = [...values];
    if (selected && !all.some(row => row.id === selected)) all.push({id:selected,title:t('Saved target ({id})', {id: selected})});
    return `<option value="">${escapeHtml(empty)}</option>` + all.map(row =>
      `<option value="${escapeHtml(row.id)}"${row.id === selected ? ' selected' : ''}>${escapeHtml(row.title || row.label)}</option>`).join('');
  };
  const targetError = state.historicalMapData?.state_target_error;
  el.stateChanges.innerHTML = (targetError
    ? `<p role="status">${escapeHtml(targetError)}</p>` : '') + rows.map((row, index) => {
    const settlement = ['found','end','rename'].includes(row.action);
    const route = ['open','close'].includes(row.action);
    return `<fieldset data-state-change><legend>${escapeHtml(t('Map change {number}', {number: index + 1}))}</legend>
      <label class="travel-field"><span data-i18n="Change">Change</span><select data-state-field="action">${actions.map(action => `<option value="${escapeHtml(action.id)}"${row.action === action.id ? ' selected' : ''}>${escapeHtml(action.label)}</option>`).join('')}</select></label>
      <label class="travel-field"${settlement || route ? '' : ' hidden'}><span>${escapeHtml(settlement ? t('Settlement') : t('Route'))}</span><select data-state-field="target_id">${options(settlement ? choices.settlements || [] : choices.routes || [], row.target_id, ['found','open'].includes(row.action) ? t('New feature at the drawn geometry') : t('Choose the saved feature'))}</select></label>
      <label class="travel-field"${['found','rename','open'].includes(row.action) ? '' : ' hidden'}><span data-i18n="Name">Name</span><input data-state-field="name" maxlength="180" value="${escapeHtml(row.name || '')}"></label>
      <label class="travel-field"${row.action === 'owner' ? '' : ' hidden'}><span data-i18n="Territory owner">Territory owner</span><select data-state-field="realm_id">${options([{id:'unclaimed',title:t('Unclaimed territory')}, ...(choices.realms || [])], row.realm_id, t('Choose the owner of the drawn area'))}</select></label>
      <label class="travel-field"${row.action === 'open' ? '' : ' hidden'}><span data-i18n="New route kind">New route kind</span><select data-state-field="route_kind">${options([{id:'track',title:t('Track')},{id:'road',title:t('Road')},{id:'highway',title:t('Highway')},{id:'steam',title:t('Steam railway')},{id:'electric',title:t('Electric railway')},{id:'maglev',title:t('Maglev railway')}], row.route_kind || 'track', t('Choose a kind'))}</select></label>
      <button type="button" class="btn btn-ghost btn-sm" data-remove-state-change="${index}">${escapeHtml(t('Remove map change {number}', {number: index + 1}))}</button>
    </fieldset>`;
  }).join('');
  if (el.addStateChange) el.addStateChange.disabled = rows.length >= 20;
}

function clearChronicleEventForm() {
  const el = chronicleElements();
  state.historicalDrawPoints = [];
  state.historicalDrawing = false;
  state.historicalEditingEventId = null;
  state.historicalEditingEraId = null;
  show(el.eventTitle, 'prose', {row: {}, field: 'title'});
  show(el.eventDescription, 'prose', {row: {}, field: 'description'});
  if (el.eventParticipants) el.eventParticipants.value = '';
  if (el.eventPersistent) el.eventPersistent.checked = false;
  show(el.eventYear, 'year', null);
  if (el.eventDay) el.eventDay.value = '';
  show(el.eventEnd, 'year', null);
  if (el.eventEnds) el.eventEnds.value = '';
  if (el.eventRenames) el.eventRenames.value = '';
  renderStateChanges([]);
  if (el.saveEvent) el.saveEvent.disabled = true;
  if (el.drawStatus) el.drawStatus.textContent = t('Needs a title. Draw it on the map, or save it unplaced.');
  state.chronicleEventDirty = false;
  markSelectedEvent();
  renderEventHeading();
  renderDrafts();
  renderChronicleMap();
}

/* The row of the event in the editor reads as selected. */
function markSelectedEvent() {
  const list = chronicleElements().events;
  (list?.querySelectorAll?.('article') || []).forEach(row => {
    const button = row.querySelector('[data-chronicle-edit-event]');
    // The event being read in Read, the one being edited elsewhere.
    const chosen = chronicleContext() === 'read' && state.chronicleReadEventId
      ? state.chronicleReadEventId : state.historicalEditingEventId;
    const selected = Boolean(chosen) && button?.dataset.chronicleEditEvent === chosen;
    row.classList.toggle('is-selected', selected);
    if (selected) button.setAttribute('aria-current', 'true');
    else button?.removeAttribute('aria-current');
  });
}

/* An event can be saved once it has a title: drawn on the map, or with no
   drawing at all (unplaced), but not half drawn. */
function syncSaveEvent() {
  const el = chronicleElements();
  if (!el.saveEvent) return;
  const shape = el.eventGeometry?.value;
  const required = shape === 'point' ? 1 : shape === 'line' ? 2 : 3;
  const placed = state.historicalDrawPoints?.length || 0;
  el.saveEvent.disabled = !String(el.eventTitle?.value || '').trim()
    || (placed > 0 && placed < required);
}

/* A new event's draft belongs to the era it was begun in, so reading on to
   another year before saving it does not move it. */
function markEventDraft() {
  if (!state.chronicleEventDirty && !state.historicalEditingEventId && !state.historicalEditingEraId) {
    state.historicalEditingEraId = activeHistoricalEra()?.id || null;
  }
  state.chronicleEventDirty = true;
  syncSaveEvent();
  renderDrafts();
}

async function mayDiscardEra(nextId = null) {
  const draft = state.chronicleEraDraftId;
  if (!draft || nextId === draft) return true;
  const ok = Boolean(await requestConfirmation({
    eyebrow: 'Chronicle',
    title: t('Discard your changes to the era “{title}”?', {title: editingEra()?.title || t('this era')}),
    description: 'They have not been saved.',
    confirmLabel: 'Discard changes',
  }));
  if (ok) state.chronicleEraDraftId = null;
  return ok;
}

/* Discarding unsaved work is asked, never assumed. */
async function mayDiscardEvent(nextId = null) {
  // Selecting the event already being written keeps it, and asks nothing.
  if (!state.chronicleEventDirty || (nextId !== null && nextId === state.historicalEditingEventId)) return true;
  const title = String(chronicleElements().eventTitle?.value || '').trim();
  return Boolean(await requestConfirmation({
    eyebrow: 'Chronicle',
    title: title ? t('Discard your changes to “{title}”?', {title}) : t('Discard the new event?'),
    description: 'They have not been saved.',
    confirmLabel: 'Discard changes',
  }));
}

function editChronicleEvent(event, era = null) {
  const el = chronicleElements();
  state.historicalEditingEventId = event.id;
  // The era it belongs to, which read by year need not be the one shown.
  state.historicalEditingEraId = era?.id || null;
  el.eventType.value = event.type;
  show(el.eventTitle, 'prose', {row: event, field: 'title'});
  show(el.eventDescription, 'prose', {row: event, field: 'description'});
  el.eventParticipants.value = (event.participants || []).join(', ');
  el.eventGeometry.value = event.geometry?.type || 'point';
  el.eventPersistent.checked = Boolean(event.persistent);
  show(el.eventYear, 'year', event.year);
  if (el.eventDay) el.eventDay.value = Number.isFinite(event.day_of_year) ? String(event.day_of_year) : '';
  show(el.eventEnd, 'year', event.end_year);
  if (el.eventEnds) el.eventEnds.value = (event.ends || []).join(', ');
  if (el.eventRenames) el.eventRenames.value = (event.renames || []).map(row => (row.from ? `${row.from} → ${row.to}` : row)).join(', ');
  renderStateChanges(event.state_changes || []);
  state.historicalDrawPoints = event.geometry?.type === 'point'
    ? (event.geometry.coordinates?.length ? [event.geometry.coordinates] : [])
    : [...(event.geometry?.coordinates || [])];
  state.historicalDrawing = false;
  syncSaveEvent();
  el.drawStatus.textContent = state.historicalDrawPoints.length
    ? (state.historicalDrawPoints.length === 1 ? t('1 existing point · draw again to replace geometry')
      : t('{count} {count|one:existing point|other:existing points} · draw again to replace geometry', {count: state.historicalDrawPoints.length}))
    : t('Not on the map yet · it can be saved unplaced.');
  state.chronicleEventDirty = false;
  markSelectedEvent();
  renderEventHeading();
  renderDrafts();
  renderChronicleMap();
}

async function editEventById(id, opener) {
  const era = state.historicalMapData?.eras.find(row => row.events.some(event => event.id === id));
  const event = era?.events.find(row => row.id === id);
  if (!event || !await mayDiscardEvent(id)) return;
  if (id !== state.historicalEditingEventId || !state.chronicleEventDirty) editChronicleEvent(event, era);
  openEditor('event', {opener});
}

/* Choosing an event (its row, its point on the map, its entry in a date
   view). In Read its account opens first: what it says, what it came of
   (Because of) and what it led to, with Edit event one click away. It used
   to open straight into the editor, a form where a reader wanted the story.
   In Edit, editing follows what is chosen, as before. */
async function chooseEvent(id, opener) {
  if (chronicleContext() === 'edit') { await editEventById(id, opener); return; }
  const found = (state.historicalMapData?.eras || []).some(era => (era.events || []).some(event => event.id === id));
  if (!found) return;
  if (chronicleContext() !== 'read') setChronicleContext('read', {reveal: false});
  state.chronicleReadEventId = id;
  showEventFace((state.historicalMapData?.eras || []).flatMap(era => era.events || []).find(event => event.id === id));
  markSelectedEvent();
  await connections?.open(id);
}

/* An event moved in time (dragged along the Gantt's years, or nudged with
   the arrows on a focused event): saved as the editor's date edit saves it,
   so it keeps its place, kind and provenance, and Undo names and takes it
   back like any other edit. */
async function moveEventToYear(id, year) {
  const era = (state.historicalMapData?.eras || []).find(row => (row.events || []).some(event => event.id === id));
  const original = era?.events.find(event => event.id === id);
  if (!original || !Number.isFinite(Number(year))) return false;
  const start = Number.isFinite(original.year) ? original.year : era.start_year;
  if (!Number.isFinite(start)) return false;
  const moved = DateViews.movedYears(original, start, Number(year));
  if (moved.year === start) return false;
  try {
    await historicalMapCommand({ action: 'save_event', era_id: era.id, event: {
      id: original.id,
      type: original.type, title: original.title,
      description: original.description || '',
      participants: original.participants || [],
      geometry: original.geometry,
      colour: original.colour, persistent: Boolean(original.persistent),
      year: moved.year, end_year: moved.end_year,
      day_of_year: original.day_of_year ?? null,
      ends: original.ends || [],
      renames: original.renames || [],
      state_changes: original.state_changes || [],
      canon_status: editedStatus(original),
      source_event_id: original.source_event_id,
      author_question: original.author_question,
      measured_evidence: original.measured_evidence || [],
    }});
    setChronicleStatus(t('Moved “{title}” to year {year}', {title: told(original, 'title'), year: calendarYear(moved.year)}));
    return true;
  } catch (error) {
    setChronicleStatus(error.message, true);
    return false;
  }
}

/* Keep the drafted history, or begin again from the lore's history after
   setting it aside: either way the eras become the author's to edit. */
async function initializeChronicle() {
  const el = chronicleElements();
  try {
    await historicalMapCommand({ action: 'initialize' },
      { control: [el.keepLoreDraft, el.initialize, el.emptyInitialize], working: t('Keeping…') });
    setChronicleStatus(t('The history is yours now. Accept, change or delete any entry; Undo takes it back.'));
  } catch (error) { setChronicleStatus(error.message, true); }
}

async function addChronicleEra() {
  if (!state.activeWorldId) return;
  const title = await requestTextInput({ title: 'Add historical era',
    description: 'Era title',
    initial: 'New era', confirmLabel: 'Add era' });
  if (!title) return;
  const year = await requestTextInput({ title,
    description: 'Date or age',
    initial: 'Undated', confirmLabel: 'Create era' });
  if (year === null) return;
  const el = chronicleElements();
  try {
    if (!await mayDiscardEra()) return;
    await historicalMapCommand({
      action: 'add_era', era: { title, year_label: globalThis.AtlasWorldCalendar?.parseLabel?.(year) ?? year },
    }, { control: [el.addEra, el.emptyAddEra], working: 'Adding…' });
    // A new era is selected, and selecting an era opens its editor.
    state.chronicleEraEditId = state.historicalMapData?.active_era_id || null;
    renderChronicle();
    openEditor('era', {opener: () => chronicleElements().editEra});
  } catch (error) { setChronicleStatus(error.message, true); }
}

function setupChronicle() {
  if (initialized) return controller;
  initialized = true;
  animation.init();
  dateViews?.init();
  connections?.init();
  const el = chronicleElements();
  listen(document.getElementById('chronicle-player-chronicle'), 'click', event => {
    const worldId = state.activeWorldId;
    if (!worldId) {
      event.preventDefault();
      setChronicleStatus(t('Open a world before printing its player chronicle.'));
      return;
    }
    const target = event.currentTarget;
    target.href = `/api/worlds/${encodeURIComponent(worldId)}/export/player-chronicle?format=pdf`;
    target.download = `${t('player-chronicle')}.pdf`;
  });
  // The lore wiki (world/lore_wiki.py): Markdown pages in the reader's language.
  listen(document.getElementById('chronicle-lore-wiki'), 'click', event => {
    const worldId = state.activeWorldId;
    if (!worldId) {
      event.preventDefault();
      setChronicleStatus(t('Open a world before downloading its lore wiki.'));
      return;
    }
    const lang = globalThis.AtlasInterfaceLanguage?.language?.() || document.documentElement.lang || 'en';
    const target = event.currentTarget;
    target.href = `/api/worlds/${encodeURIComponent(worldId)}/export/lore-wiki?lang=${encodeURIComponent(lang)}`;
    target.download = `${t('lore-wiki')}.zip`;
  });
  listen(el.initialize, 'click', initializeChronicle);
  listen(el.emptyInitialize, 'click', initializeChronicle);
  listen(el.keepLoreDraft, 'click', initializeChronicle);
  listen(el.setAsideLoreDraft, 'click', setAsideLoreDraft);
  listen(el.sync, 'click', async () => {
    try {
      await historicalMapCommand({ action: 'sync_lore' }, { control: el.sync, working: t('Syncing…') });
      setChronicleStatus(t('Lore timeline events synchronised without replacing authored geometry.'));
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.eraSelect, 'change', () => selectEra(el.eraSelect.value));
  listen(el.addEra, 'click', addChronicleEra);
  listen(document.getElementById('chronicle-undo'), 'click', () => stepChronicle('undo'));
  listen(document.getElementById('chronicle-redo'), 'click', () => stepChronicle('redo'));
  listen(document.getElementById('chronicle-event-add-participant'), 'change', addParticipant);
  listen(el.emptyAddEra, 'click', addChronicleEra);
  listen(el.emptyRetry, 'click', () => { state.chronicleStall = null; setChronicleStatus(''); loadHistoricalMap({force: true}); });
  listen(document.getElementById('chronicle-empty-run-history'), 'click', () => {
    setChronicleContext('run', {focus: document.getElementById('chronicle-history-title'),
      opener: () => document.getElementById('chronicle-empty-run-history')});
    history?.run(0);
  });
  listen(document.getElementById('chronicle-save-era'), 'click', async () => {
    const era = editingEra();
    if (!era) return;
    const draft = state.chronicleEraDraftId;
    // Cleared first, so the render that follows the save shows the era as saved.
    state.chronicleEraDraftId = null;
    try {
      requireYears(el.eraStart, el.eraEnd);
      const said = writtenEra();
      await historicalMapCommand({ action: 'update_era', era_id: era.id, updates: {
        title: said.title, year_label: said.year, start_year: said.start, end_year: said.end, summary: said.summary,
      }}, { control: document.getElementById('chronicle-save-era'), working: 'Saving…' });
      setChronicleStatus(t('Historical era saved.'));
    } catch (error) {
      state.chronicleEraDraftId = draft;
      renderDrafts();
      setChronicleStatus(error.message, true);
    }
  });
  listen(document.getElementById('chronicle-delete-era'), 'click', async () => {
    const era = editingEra();
    if (!era) return;
    if (!await requestConfirmation({
      title: t('Delete the “{title}” historical era?', {title: calendarTitle(era.title)}),
      description: 'Its events go with it.',
      confirmLabel: 'Delete era',
    })) return;
    try {
      if (state.chronicleEraDraftId === era.id) state.chronicleEraDraftId = null;
      await historicalMapCommand({ action: 'delete_era', era_id: era.id },
        { control: document.getElementById('chronicle-delete-era'), working: 'Deleting…' });
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  /* The panel switch: Read, Edit, Run history. Arrow keys move along it. */
  listen(el.contextTabList, 'click', event => {
    const tab = event.target?.closest?.('[data-chronicle-context]');
    if (!tab) return;
    contextOpener = null;
    setChronicleContext(tab.dataset.chronicleContext);
  });
  listen(el.contextTabList, 'keydown', event => {
    const steps = {ArrowRight: 1, ArrowLeft: -1, Home: 'first', End: 'last'};
    if (!(event.key in steps)) return;
    event.preventDefault();
    const index = CONTEXTS.indexOf(chronicleContext());
    const step = steps[event.key];
    const next = step === 'first' ? 0 : step === 'last' ? CONTEXTS.length - 1
      : (index + step + CONTEXTS.length) % CONTEXTS.length;
    contextOpener = null;
    setChronicleContext(CONTEXTS[next], {focus: 'tab'});
  });
  listen(el.editEra, 'click', () => {
    // "This era" is the one being read, unless another has unsaved changes.
    state.chronicleEraEditId = activeHistoricalEra()?.id || null;
    renderChronicle();
    openEditor('era', {opener: () => chronicleElements().editEra});
  });
  listen(el.draftResume, 'click', () => openEditor(state.chronicleEventDirty ? 'event' : 'era',
    {opener: () => chronicleElements().contextTabs.read}));
  listen(el.focusEvent, 'click', () => setEditFocus('event'));
  listen(el.focusEra, 'click', () => setEditFocus('era'));
  // Unsaved work is noticed as it is typed, so Read can say it is there.
  listen(el.eventBlock, 'input', markEventDraft);
  listen(el.addStateChange, 'click', () => {
    const rows = readStateChanges();
    if (rows.length >= 20) return;
    renderStateChanges([...rows, {action:'found'}]);
    markEventDraft();
  });
  listen(el.stateChanges, 'change', event => {
    if (['action','target_id','route_kind'].includes(event.target?.dataset.stateField)) {
      const index = [...el.stateChanges.querySelectorAll('[data-state-change]')].indexOf(event.target.closest('[data-state-change]'));
      if (state.chronicleMapChanges?.[index]) delete state.chronicleMapChanges[index].route;
    }
    if (event.target?.dataset.stateField === 'action') renderStateChanges(readStateChanges());
    markEventDraft();
  });
  listen(el.stateChanges, 'click', event => {
    const button = event.target.closest('[data-remove-state-change]');
    if (!button) return;
    renderStateChanges(readStateChanges().filter((_row,index) => index !== Number(button.dataset.removeStateChange)));
    markEventDraft();
  });
  listen(el.eraBlock, 'input', event => {
    if (event.target === el.eraSelect) return;
    state.chronicleEraDraftId = editingEra()?.id || null;
    renderDrafts();
  });
  listen(el.acceptEvent, 'click', async () => {
    const found = editingEvent();
    if (!found) return;
    try {
      await historicalMapCommand({ action: 'accept_proposal', era_id: found.era.id, event_id: found.event.id },
        { control: el.acceptEvent, working: t('Accepting…') });
      setChronicleStatus(t('Proposal accepted into Chronicle author canon.'));
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.deleteEvent, 'click', async () => {
    const found = editingEvent();
    if (!found) return;
    const from = provenance(found.event);
    if (!await requestConfirmation({
      eyebrow: 'Chronicle',
      title: t('Delete the event “{title}”?', {title: told(found.event, 'title')}),
      description: from.kind === 'run' || from.fromRun
        ? 'It leaves this era of the chronicle, and stays deleted when history is run again.'
        : 'It leaves this era of the chronicle.',
      confirmLabel: 'Delete event',
    })) return;
    try {
      await historicalMapCommand({ action: 'delete_event', era_id: found.era.id, event_id: found.event.id },
        { control: el.deleteEvent, working: 'Deleting…' });
      clearChronicleEventForm();
      contextOpener = null;
      setChronicleContext('read', {focus: el.contextTabs.read});
      setChronicleStatus(t('“{title}” is deleted.', {title: told(found.event, 'title')}));
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.baseMap, 'change', async () => {
    if (!state.historicalMapData) return;
    try { await historicalMapCommand({ action: 'set_base_map', base_map_view: el.baseMap.value }, { region: el.image }); }
    catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.eventType, 'change', () => {
    if (state.historicalEditingEventId) return;
    const row = state.historicalMapData?.event_types?.find(item => item.id === el.eventType.value);
    if (row) el.eventGeometry.value = row.geometry;
  });
  listen(el.startDrawing, 'click', () => {
    if (!el.eventTitle.value.trim()) { el.drawStatus.textContent = t('Give the event a title first.'); return; }
    state.historicalDrawPoints = [];
    state.historicalDrawing = true;
    el.saveEvent.disabled = true;
    const shape = el.eventGeometry.value;
    el.drawStatus.textContent = shape === 'area' ? t('Click the map to draw an area. Escape stops drawing.')
      : shape === 'line' ? t('Click the map to draw a line. Escape stops drawing.')
        : t('Click the map to draw a point. Escape stops drawing.');
    markEventDraft();
    renderChronicleMap();
  });
  listen(document.getElementById('chronicle-cancel-event'), 'click', async () => {
    if (await mayDiscardEvent()) clearChronicleEventForm();
  });
  listen(el.saveEvent, 'click', async () => {
    const era = (state.historicalMapData?.eras || []).find(row => row.id === state.historicalEditingEraId)
      || activeHistoricalEra();
    if (!era || !el.eventTitle.value.trim()) return;
    const geometryType = el.eventGeometry.value;
    const required = geometryType === 'point' ? 1 : geometryType === 'line' ? 2 : 3;
    // No points at all is an unplaced event (world/historical_maps.py
    // keeps it, off the map); a drawing begun must be finished.
    const placed = state.historicalDrawPoints.length;
    if (placed && placed < required) {
      el.drawStatus.textContent = geometryType === 'line' ? t('line events need at least 2 map points.')
        : t('area events need at least 3 map points.');
      return;
    }
    const type = el.eventType.value;
    const typeRow = state.historicalMapData.event_types.find(row => row.id === type);
    const saved = state.historicalEditingEventId || `event_${Date.now().toString(36)}`;
    const original = editingEvent()?.event;
    try {
      requireYears(el.eventYear, el.eventEnd);
      await historicalMapCommand({ action: 'save_event', era_id: era.id, event: {
        id: saved, ...writtenEvent(), colour: typeRow?.colour,
        canon_status: editedStatus(original),
        source_event_id: original?.source_event_id, author_question:original?.author_question,
        measured_evidence:original?.measured_evidence || [],
      }}, { control: el.saveEvent, working: 'Saving…' });
      clearChronicleEventForm();
      // Back to reading, on the event just saved when this year shows it.
      contextOpener = null;
      setChronicleContext('read', {focus: eventRow(saved)() || el.contextTabs.read});
      setChronicleStatus(t('Historical event saved to this era.'));
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(document.getElementById('chronicle-disc-faces'), 'click', event => {
    const face = event.target?.closest?.('[data-chronicle-face]')?.dataset.chronicleFace;
    if (face) chooseFace(face);
  });
  listen(el.overlay, 'pointerdown', event => {
    if (!state.historicalDrawing) {
      const year = byYear() ? chronicleYearNow() : null;
      if (!historyShown(year) || event.target?.closest?.('[data-chronicle-marker]')) return;
      const point = chroniclePointer(el.overlay, event);
      if (point) {
        // A border's story is read, so it is told in Read.
        if (chronicleContext() !== 'read') setChronicleContext('read');
        history.trace(point.lon, point.lat, year);
      }
      return;
    }
    if (!activeHistoricalEra()) return;
    const point = chroniclePointer(el.overlay, event);
    if (!point) return;
    state.historicalDrawPoints.push([point.lon, point.lat]);
    if (el.eventGeometry.value === 'point') state.historicalDrawing = false;
    const required = el.eventGeometry.value === 'point' ? 1 : el.eventGeometry.value === 'line' ? 2 : 3;
    syncSaveEvent();
    const count = state.historicalDrawPoints.length;
    const placed = count === 1 ? t('1 point placed') : t('{count} points placed', {count});
    el.drawStatus.textContent = `${placed} · ${el.saveEvent.disabled ? t('{count} required', {count: required}) : t('ready to save or keep drawing')}`;
    markEventDraft();
    renderChronicleMap();
  });
  function openMarker(event) {
    const marker = event.target?.closest?.('[data-chronicle-marker]');
    if (!marker || state.historicalDrawing) return;
    const id = marker.dataset.chronicleMarker;
    // A focused point moves a year either way, the keyboard's way to do
    // what a drag along the Gantt does.
    if (event.type === 'keydown' && ['ArrowLeft', 'ArrowRight'].includes(event.key)) {
      const era = (state.historicalMapData?.eras || []).find(row => (row.events || []).some(event => event.id === id));
      const found = era?.events.find(event => event.id === id);
      const start = found && (Number.isFinite(found.year) ? found.year : era.start_year);
      if (!Number.isFinite(start)) return;
      event.preventDefault();
      moveEventToYear(id, start + (event.key === 'ArrowLeft' ? -1 : 1)).then(moved => {
        if (moved) el.overlay.querySelector(`[data-chronicle-marker="${globalThis.CSS.escape(id)}"]`)?.focus?.();
      });
      return;
    }
    if (event.type === 'keydown' && !['Enter', ' '].includes(event.key)) return;
    event.preventDefault();
    chooseEvent(id, () => el.overlay.querySelector(
      `[data-chronicle-marker="${globalThis.CSS.escape(id)}"]`));
  }
  listen(el.overlay, 'click', openMarker);
  listen(el.overlay, 'keydown', openMarker);
  document.querySelectorAll?.('[data-chronicle-step]').forEach(button => listen(button, 'click', () => {
    if (!el.timeline || el.timeline.disabled) return;
    const current = Number(el.timeline.value);
    const next = Math.max(Number(el.timeline.min), Math.min(Number(el.timeline.max),
      current + Number(button.dataset.chronicleStep)));
    if (current === next) return;
    el.timeline.value = String(next);
    el.timeline.dispatchEvent(new Event('input'));
  }));
  listen(document.getElementById('mt-selection'), 'click', async event => {
    const jump = event.target.closest('[data-mt-year]');
    if (!jump) return;
    const dialog = jump.closest('dialog');
    const year = Number(jump.dataset.mtYear);
    const branch = state.historicalMapData?.branch_id || 'canon';
    jump.disabled = true;
    try {
      if (await openYear(year, branch)) {
        dialog.close();
        el.timeline.focus();
      }
    } catch (error) {
      // Books can have dates beyond the mapped eras. Never quietly clamp
      // such a date to a different year on the map.
      document.getElementById('mt-status').textContent = error.message;
    } finally {
      jump.disabled = false;
    }
  });
  listen(el.timeline, 'input', () => {
    stopChroniclePlayback();
    syncChronicleSteps();
    if (byYear()) state.chronicleYear = Number(el.timeline.value);
    else state.historicalEraIndex = Number(el.timeline.value);
    // Reading on lets go of a selected event or era, never of unsaved work.
    if (!state.chronicleEventDirty) clearChronicleEventForm();
    state.chronicleEraEditId = null;
    renderChronicle();
  });
  listen(el.scale, 'change', () => {
    stopChroniclePlayback();
    state.chronicleScale = el.scale.value;
    state.chronicleScaleChosen = true;
    // Reading by year starts where the chosen era begins.
    const era = activeHistoricalEra();
    if (byYear()) state.chronicleYear = spans([era]).map(row => row.start).concat(era?.start_year ?? []).filter(Number.isFinite)[0] ?? null;
    renderChronicle();
  });
  listen(el.compare, 'input', renderChronicle);
  listen(el.compareBranch, 'change', renderChronicle);
  listen(el.branch, 'change', async () => {
    stopChroniclePlayback();
    // Another history has other eras: unsaved work does not carry across.
    if (!await mayDiscardEvent() || !await mayDiscardEra()) {
      el.branch.value = state.historicalMapData?.branch_id || 'canon';
      return;
    }
    state.chronicleEraDraftId = null;
    const branch_id = el.branch.value;
    clearChronicleEventForm();
    try {
      await historicalMapCommand({ action: 'activate_branch', branch_id }, { region: el.image });
      setChronicleStatus(t('Reading {title}.', {title: el.branch.selectedOptions[0]?.textContent || t('the chosen history')}));
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.branchAdd, 'click', async () => {
    if (!state.historicalMapData) return;
    const year = byYear() ? chronicleYearNow() : null;
    const title = await requestTextInput({ title: t('Branch the history here'),
      description: year !== null ? t('Branch name · from year {year}', {year}) : t('Branch name'),
      initial: t('What if…'), confirmLabel: t('Make the branch') });
    if (!title) return;
    try {
      await historicalMapCommand({ action: 'create_branch', title, fork_year: year },
        { control: el.branchAdd, working: t('Branching…') });
      setChronicleStatus(t('Editing the branch “{title}”.', {title}));
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.branchAdopt, 'click', async () => {
    const data = state.historicalMapData;
    const line = data?.branches?.find(row => row.id === data.branch_id);
    if (!line || line.id === 'canon') return;
    if (!await requestConfirmation({ eyebrow: 'Chronicle', title: t('Make “{title}” the canon history?', {title: line.title}),
      description: 'The canon it replaces is kept as a branch, so you can change your mind.',
      confirmLabel: 'Make it canon' })) return;
    try {
      await historicalMapCommand({ action: 'adopt_branch', branch_id: line.id },
        { control: el.branchAdopt, working: t('Adopting…') });
      setChronicleStatus(t('“{title}” is the canon history now.', {title: line.title}));
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.branchDelete, 'click', async () => {
    const data = state.historicalMapData;
    const line = data?.branches?.find(row => row.id === data.branch_id);
    if (!line || line.id === 'canon') return;
    if (!await requestConfirmation({ eyebrow: 'Chronicle', title: t('Delete the branch “{title}”?', {title: line.title}),
      description: 'Its eras and events go; the canon history is not touched.', confirmLabel: 'Delete branch' })) return;
    try {
      await historicalMapCommand({ action: 'delete_branch', branch_id: line.id },
        { control: el.branchDelete, working: t('Deleting…') });
      setChronicleStatus(t('The branch “{title}” is gone; reading the canon history.', {title: line.title}));
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.cumulative, 'change', renderChronicle);
  listen(el.growthToggle, 'change', saveRealmGrowth);
  listen(el.growthStart, 'change', saveRealmGrowth);
  listen(el.growthEnd, 'change', saveRealmGrowth);
  listen(el.play, 'click', toggleChroniclePlayback);
  // The cultures' calendars (web/calendar-designer.js), months and festivals.
  listen(document.getElementById('chronicle-calendars'), 'click', () => {
    if (!state.activeWorldId) return;
    globalThis.AtlasCalendarDesigner?.open({document, fetch: request, worldId: state.activeWorldId, requestConfirmation});
  });
  listen(el.events, 'click', async event => {
    const connect = event.target?.closest?.('[data-chronicle-connect-event]');
    if (connect) { await connections?.open(connect.dataset.chronicleConnectEvent); return; }
    // Choosing an event reads it in Read and edits it in Edit
    // (chooseEvent). Read by year, the list holds events of earlier eras
    // too, so its era is looked up.
    const edit = event.target?.closest?.('[data-chronicle-edit-event]');
    if (!edit) return;
    const id = edit.dataset.chronicleEditEvent;
    await chooseEvent(id, eventRow(id));
  });
  // Dragging an event row into its place in the era, and the keyboard's
  // way to do the same.
  let draggedEvent = null;
  listen(el.events, 'dragstart', event => {
    const row = event.target?.closest?.('[data-chronicle-order]');
    if (!row) return;
    draggedEvent = row.dataset.chronicleOrder;
    row.classList.add('is-dragging');
    if (event.dataTransfer) {
      event.dataTransfer.effectAllowed = 'move';
      event.dataTransfer.setData('text/plain', draggedEvent);
    }
  });
  listen(el.events, 'dragover', event => {
    if (!draggedEvent || !event.target?.closest?.('[data-chronicle-order]')) return;
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
  });
  listen(el.events, 'drop', event => {
    const row = event.target?.closest?.('[data-chronicle-order]');
    const id = draggedEvent;
    draggedEvent = null;
    if (!row || !id) return;
    event.preventDefault();
    const ids = (activeHistoricalEra()?.events || []).map(item => item.id);
    // Dropped on the lower half of a row, the event goes after it.
    const box = row.getBoundingClientRect?.();
    const after = box ? event.clientY > box.top + box.height / 2 : false;
    let index = ids.indexOf(row.dataset.chronicleOrder) + (after ? 1 : 0);
    if (ids.indexOf(id) < index) index -= 1;
    moveChronicleEvent(id, index);
  });
  listen(el.events, 'dragend', () => {
    draggedEvent = null;
    el.events.querySelectorAll?.('.is-dragging').forEach(row => row.classList.remove('is-dragging'));
  });
  listen(el.events, 'keydown', event => {
    if (!event.altKey || !['ArrowUp', 'ArrowDown'].includes(event.key)) return;
    const row = event.target?.closest?.('[data-chronicle-order]');
    if (!row) return;
    event.preventDefault();
    const ids = (activeHistoricalEra()?.events || []).map(item => item.id);
    const at = ids.indexOf(row.dataset.chronicleOrder);
    moveChronicleEvent(row.dataset.chronicleOrder, at + (event.key === 'ArrowUp' ? -1 : 1));
  });
  /* Escape stops a drawing, and otherwise returns to Read. */
  listen(document, 'keydown', event => {
    if (event.key !== 'Escape' || event.defaultPrevented) return;
    if (!document.getElementById('tab-chronicle')?.classList?.contains('active')) return;
    if (event.target?.closest?.('dialog, [role="dialog"], [aria-modal="true"]')) return;
    if (state.historicalDrawing) {
      event.preventDefault();
      state.historicalDrawing = false;
      el.drawStatus.textContent = stoppedDrawingText();
      return;
    }
    if (chronicleContext() === 'read') return;
    event.preventDefault();
    returnToReading();
  });
  // The world calendar (FK-12): its fold, and every year redrawn when it changes.
  globalThis.AtlasWorldCalendar?.mountEditor?.(document);
  show(el.compare, 'year', null);
  // A year typed without its era is written with it, so the author sees
  // which one was understood.
  for (const input of [el.eventYear, el.eventEnd, el.eraStart, el.eraEnd, el.compare, el.growthStart, el.growthEnd]) {
    if (input) listen(input, 'change', () => {
      const year = yearInput(input);
      if (year !== null) show(input, 'year', year);
    });
  }
  listen(globalThis, 'cartovox:world-calendar-changed', () => {
    globalThis.AtlasWorldCalendar?.reshow?.();
    history?.render?.();
    if (state.historicalMapData) renderChronicle();
  });
  // A language switch puts the page's own starting words back ("No historical
  // eras yet"), so the open era is written again, in the new language.
  listen(globalThis, 'atlas:interface-language-changed', () => {
    if (state.historicalMapData) renderChronicle();
  });
  // Last, so disposing (which removes the history's listeners first) undoes
  // the setup in exactly the reverse order.
  trade = globalThis.AtlasTradeHistory?.create({document, state, fetch: request, annotations, escapeHtml,
    listen, requestConfirmation, filed: () => loadHistoricalMap({force: true}),
    switchTab: context.switchTab, redraw: year => {
      if (Number.isFinite(year)) {
        state.chronicleScale = 'year';
        state.chronicleYear = year;
      }
      renderChronicle();
    }});
  history?.init();
  return controller;
}


    function dispose() {
      animation.dispose();
      dateViews?.dispose();
      connections?.dispose();
      stopChroniclePlayback();
      trade?.dispose();
      history?.dispose();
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
      editFromHistory,
      selectEra,
      openYear,
      openEvent,
      stopPlayback: stopChroniclePlayback,
      eventGeometry: chronicleEventGeometry,
      visibleEvents: visibleChronicleEvents,
      draftMarkup: chronicleDraftMarkup,
      clearEventForm: clearChronicleEventForm,
      editEvent: editChronicleEvent,
      context: chronicleContext,
      setContext: setChronicleContext,
      history: () => history,
    });
    return controller;
  }

  return { create, spans, yearRange, atYear, compareYears, compareLines, eraAt, growthReach,
           provenance, provenanceNote, editedStatus, PROVENANCE, CONTEXTS };
}));
