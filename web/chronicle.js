(function attachAtlasChronicle(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasChronicle = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function chronicleModule() {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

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
    eraStart: document.getElementById('chronicle-era-start'),
    eraEnd: document.getElementById('chronicle-era-end'),
    eventYear: document.getElementById('chronicle-event-year'),
    eventEnds: document.getElementById('chronicle-event-ends'),
    eventRenames: document.getElementById('chronicle-event-renames'),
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
  };
}

/* An input's whole year, or null when it is empty. */
function yearInput(input) {
  const text = String(input?.value ?? '').trim();
  if (!text) return null;
  const number = Math.round(Number(text));
  return Number.isFinite(number) ? number : null;
}

const byYear = () => state.chronicleScale === 'year' && Boolean(yearRange(state.historicalMapData?.eras));

function chronicleYearNow() {
  const range = yearRange(state.historicalMapData?.eras);
  if (!range) return null;
  const year = Number.isFinite(state.chronicleYear) ? state.chronicleYear : range.min;
  state.chronicleYear = Math.max(range.min, Math.min(range.max, year));
  return state.chronicleYear;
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

/* `options.control` is the button that asked (with `options.working` as its
   label meanwhile); a select or switch passes `options.region` instead,
   since the map it redraws is what dims. */
async function historicalMapCommand(command, options = {}) {
  if (!state.activeWorldId) throw new Error('Open a generated world first');
  const { response, result } = await trackWork(async () => {
    const answer = await request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/historical-map`, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(command),
    });
    return { response: answer, result: await answer.json() };
  }, {
    control: options.control, working: options.working, region: options.region,
    notice: { title: 'Still updating the chronicle',
              detail: 'The historical map is being redrawn; it comes back when it finishes.' },
  });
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
  forgetGrowth();
  try {
    const response = await request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/historical-map`);
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Could not load historical map');
    result.worldId = state.activeWorldId;
    state.historicalMapData = result;
    const activeIndex = result.eras.findIndex(row => row.id === result.active_era_id);
    state.historicalEraIndex = activeIndex >= 0 ? activeIndex : Math.max(0, result.eras.length - 1);
    renderChronicle();
    history?.load({force: Boolean(options.force)});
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

function chronicleEventGeometry(event, historical = false, change = '') {
  const geometry = event.geometry || {};
  const classes = `chronicle-event chronicle-${escapeHtml(event.type || 'other')}${historical ? ' is-persistent' : ''}${change ? ` is-${change}` : ''}`;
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
  const shownYear = byYear() ? chronicleYearNow() : null;
  // The present-day realms sheet would draw today's borders under the run's
  // borders of the year; the relief sheet carries the run instead.
  const wanted = historyShown(shownYear) && data.base_map_view === 'style_realms' ? 'relief' : data.base_map_view;
  const view = views.find(row => row.id === wanted)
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
  const year = byYear() ? chronicleYearNow() : null;
  const political = historyShown(year) ? history.markup(year) : '';
  // The run's political map replaces the realms-growing shading: both are
  // the realms in a year, and the run's is what happened.
  el.overlay.innerHTML = (political || growthMarkup()) + events.map(row =>
    chronicleEventGeometry(row.event, row.historical, row.change)).join('') + chronicleDraftMarkup();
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
  await loadHistoricalMap({force: true});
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
  return (rings || []).map(ring => annotations.segments(densify(ring), annotations.projectWorld)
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
    ? `<path class="chronicle-unheld" fill-rule="evenodd" d="${ringsPath(shapes.unheld)}"><title>No realm's yet</title></path>` : '';
  const held = (shapes.realms || []).map(realm =>
    `<path class="chronicle-held" fill-rule="evenodd" d="${ringsPath(realm.rings)}"><title>${escapeHtml(realm.name)}</title></path>`).join('');
  return `<g class="chronicle-growth" data-reach-km="${now.reach}">${unheld}${held}</g>`;
}

function renderGrowthNote() {
  const el = chronicleElements();
  if (!el.growthNote) return;
  const now = currentGrowth();
  let text = '';
  if (now.missing) text = 'This world was built before its realms’ growth was recorded. Rebuild it to watch them grow.';
  else if (now.setting && now.reach !== null && now.reach !== undefined) {
    text = `Each realm holds the ground within ${formatKm(now.reach)} of its seat, in the order the simulation’s realms took it. The shaded ground is nobody’s yet.`;
  } else if (now.setting && !now.pending) text = 'The realms stand at their borders.';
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
          ? `The realms grow from year ${realm_growth.start_year} to year ${realm_growth.end_year}.`
          : 'The realms stand at their borders in every year.');
      }
    } catch (error) { setChronicleStatus(error.message, true); }
    finally { growthPending -= 1; }
  });
  return growthSaves;
}

function renderChronicle() {
  history?.render();
  const data = state.historicalMapData;
  // Read by year, the era shown is the one the year falls in.
  if (byYear()) {
    const index = eraAt(data.eras, chronicleYearNow());
    if (index >= 0) state.historicalEraIndex = index;
  }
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
    el.timeline.min = '0'; el.timeline.max = '0'; el.timeline.value = '0';
    if (el.scale) { el.scale.value = 'era'; el.scale.disabled = true; }
    el.compare?.closest('.chronicle-compare')?.classList.add('hidden');
    el.changesPanel?.classList.add('hidden');
    el.position.textContent = 'Era 0 of 0'; el.year.textContent = 'Undated';
    el.events.innerHTML = '<p class="side-note">No events mapped yet.</p>';
    el.legend.innerHTML = '';
    renderChronicleMap();
    setChronicleStatus(hasWorld ? 'Initialize from Lore to preserve its eras and event IDs.' : 'Open a world to build its historical map.');
    return;
  }
  el.editor?.classList.remove('hidden');
  el.addEra.disabled = false;
  renderChronicleBranches();
  el.initialize.classList.add('hidden');
  el.sync.classList.remove('hidden');
  el.eraSelect.innerHTML = data.eras.map((row, index) =>
    `<option value="${escapeHtml(row.id)}" ${index === state.historicalEraIndex ? 'selected' : ''}>${escapeHtml(row.title)}</option>`).join('');
  el.eraTitle.value = era.title;
  el.eraYear.value = era.year_label;
  if (el.eraStart) el.eraStart.value = Number.isFinite(era.start_year) ? String(era.start_year) : '';
  if (el.eraEnd) el.eraEnd.value = Number.isFinite(era.end_year) ? String(era.end_year) : '';
  el.eraSummary.value = era.summary || '';
  const views = chronicleMapViews();
  el.baseMap.innerHTML = views.map(view =>
    `<option value="${escapeHtml(view.id)}" ${view.id === data.base_map_view ? 'selected' : ''}>${escapeHtml(view.title)}</option>`).join('');
  el.eventType.innerHTML = (data.event_types || []).map(row =>
    `<option value="${escapeHtml(row.id)}">${escapeHtml(row.label)}</option>`).join('');
  el.heading.textContent = era.title;
  el.summary.textContent = era.summary || 'An authored era of the world.';
  const range = yearRange(data.eras);
  if (!range) state.chronicleScale = 'era';
  if (el.scale) {
    el.scale.disabled = !range;
    el.scale.value = byYear() ? 'year' : 'era';
    if (!range) el.scale.dataset.disabledReason = 'Give an era or an event a year to read the chronicle by year.';
    else delete el.scale.dataset.disabledReason;
  }
  el.compare?.closest('.chronicle-compare')?.classList.toggle('hidden', !byYear());
  // A history run draws the realms of each year itself; growing them from
  // their seats would be a second, contradicting answer.
  el.growthToggle?.closest('.chronicle-growth-controls')?.classList.toggle('hidden',
    !byYear() || historyShown(chronicleYearNow()));
  if (el.growthToggle && !growthPending) {
    const setting = data.realm_growth || {};
    el.growthToggle.checked = Boolean(setting.enabled);
    if (document.activeElement !== el.growthStart && el.growthStart) {
      el.growthStart.value = Number.isFinite(setting.start_year) ? String(setting.start_year) : '';
    }
    if (document.activeElement !== el.growthEnd && el.growthEnd) {
      el.growthEnd.value = Number.isFinite(setting.end_year) ? String(setting.end_year) : '';
    }
  }
  let listed = era.events || [];
  if (byYear()) {
    const year = chronicleYearNow();
    el.timeline.min = String(range.min);
    el.timeline.max = String(range.max);
    el.timeline.value = String(year);
    el.timeline.setAttribute('aria-label', 'Chronicle year');
    el.position.textContent = `Year ${year}`;
    el.year.textContent = `${era.title} · ${era.year_label}`;
    el.play.disabled = range.max <= range.min;
    listed = atYear(data.eras, year, {cumulative: el.cumulative?.checked}).map(row => row.event);
    if (el.eventsHeading) el.eventsHeading.textContent = `Events in year ${year}`;
  } else {
    el.timeline.min = '0';
    el.timeline.max = String(Math.max(0, data.eras.length - 1));
    el.timeline.value = String(state.historicalEraIndex);
    el.timeline.setAttribute('aria-label', 'Chronicle era of people and realms');
    el.position.textContent = `Era ${state.historicalEraIndex + 1} of ${data.eras.length}`;
    el.year.textContent = era.year_label;
    el.play.disabled = data.eras.length < 2;
    if (el.eventsHeading) el.eventsHeading.textContent = 'Events in this era';
  }
  renderChronicleChanges();
  const yearText = event => Number.isFinite(event.year)
    ? ` · ${event.year}${Number.isFinite(event.end_year) ? `–${event.end_year}` : ''}` : '';
  el.events.innerHTML = listed.length ? listed.map(event => {
    const pending = event.canon_status === 'generated_proposal';
    const status = pending ? ' · awaiting acceptance'
      : event.canon_status === 'author_canon' ? ' · author canon'
      : event.canon_status === 'living_history' ? ' · from the history run' : '';
    return `
    <article><button type="button" data-chronicle-edit-event="${escapeHtml(event.id)}"><i style="--event-colour:${escapeHtml(event.colour)}"></i><span><strong>${escapeHtml(event.title)}</strong><small>${escapeHtml(event.type)}${escapeHtml(yearText(event))} · ${event.geometry?.coordinates?.length ? 'mapped' : 'unplaced'}${eventMeasure(event)}${event.persistent ? ' · persists' : ''}${status}</small></span></button>${pending ? `<button type="button" class="chronicle-accept" data-chronicle-accept-event="${escapeHtml(event.id)}">Accept</button>` : ''}<button type="button" class="icon-btn" data-chronicle-delete-event="${escapeHtml(event.id)}" aria-label="Delete ${escapeHtml(event.title)}">×</button></article>`;
  }).join('')
    : `<p class="side-note">${byYear() ? 'Nothing recorded holds in this year.' : 'No events in this era. Add one from the author panel.'}</p>`;
  el.legend.innerHTML = (data.event_types || []).map(row =>
    `<span><i style="--event-colour:${escapeHtml(row.colour)}"></i>${escapeHtml(row.label)}</span>`).join('');
  renderChronicleMap();
  setChronicleStatus(`${data.eras.length} eras · ${data.eras.reduce((sum, row) => sum + row.events.length, 0)} mapped or recorded events${skippedRecordNote(data)}`);
}

/* The lines of history: canon and the author's branches. */
function renderChronicleBranches() {
  const el = chronicleElements();
  const data = state.historicalMapData;
  const lines = data?.branches || [];
  if (el.branch) {
    el.branch.innerHTML = lines.map(row => `<option value="${escapeHtml(row.id)}"${row.id === data.branch_id ? ' selected' : ''}>${escapeHtml(row.title)}${row.id === 'canon' ? '' : ` · ${row.event_count} events`}</option>`).join('');
  }
  const canon = !data || data.branch_id === 'canon';
  if (el.branchAdopt) el.branchAdopt.disabled = canon;
  if (el.branchDelete) el.branchDelete.disabled = canon;
  if (el.compareBranch) {
    const chosen = el.compareBranch.value;
    el.compareBranch.innerHTML = '<option value="">this history</option>' + lines.filter(row => row.id !== data?.branch_id)
      .map(row => `<option value="${escapeHtml(row.id)}"${row.id === chosen ? ' selected' : ''}>${escapeHtml(row.title)}</option>`).join('');
  }
}

/* What began and ended between the compared year and the chosen one. */
function renderChronicleChanges() {
  const el = chronicleElements();
  const against = comparison();
  if (!el.changesPanel) return;
  el.changesPanel.classList.toggle('hidden', !against);
  if (!against) return;
  const year = chronicleYearNow();
  const changes = compareLines(against.eras, against.year, state.historicalMapData.eras, year,
    {cumulative: el.cumulative?.checked});
  const names = rows => rows.map(row => escapeHtml(row.event.title)).join(', ') || 'nothing';
  el.changesHeading.textContent = against.other
    ? `${against.title} in year ${against.year}, against this history in year ${year}`
    : `Between year ${against.year} and year ${year}`;
  // Across two histories the question is what each has that the other has not.
  const [began, ended, held] = against.other
    ? ['Only in this history', `Only in ${escapeHtml(against.title)}`, 'In both']
    : ['Began', 'Ended', 'Held throughout'];
  el.changes.innerHTML = `<p><strong>${began}:</strong> ${names(changes.began)}</p>
    <p><strong>${ended}:</strong> ${names(changes.ended)}</p>
    <p><strong>${held}:</strong> ${names(changes.held)}</p>`;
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
  if (byYear()) {
    // By year, a playback crosses the whole chronicle in about sixty steps.
    const range = yearRange(eras);
    if (!range || range.max <= range.min) return;
    const step = Math.max(1, Math.round((range.max - range.min) / 60));
    if (chronicleYearNow() >= range.max) state.chronicleYear = range.min;
    renderChronicle();
    const el = chronicleElements();
    el.play.textContent = '❚❚ Pause'; el.play.setAttribute('aria-pressed', 'true');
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
  state.historicalEditingEraId = null;
  if (el.eventTitle) el.eventTitle.value = '';
  if (el.eventDescription) el.eventDescription.value = '';
  if (el.eventParticipants) el.eventParticipants.value = '';
  if (el.eventPersistent) el.eventPersistent.checked = false;
  if (el.eventYear) el.eventYear.value = '';
  if (el.eventEnd) el.eventEnd.value = '';
  if (el.eventEnds) el.eventEnds.value = '';
  if (el.eventRenames) el.eventRenames.value = '';
  if (el.saveEvent) el.saveEvent.disabled = true;
  if (el.drawStatus) el.drawStatus.textContent = 'Add a title, then draw its location or path.';
  renderChronicleMap();
}

function editChronicleEvent(event, era = null) {
  const el = chronicleElements();
  state.historicalEditingEventId = event.id;
  // The era it belongs to, which read by year need not be the one shown.
  state.historicalEditingEraId = era?.id || null;
  el.eventType.value = event.type;
  el.eventTitle.value = event.title;
  el.eventDescription.value = event.description || '';
  el.eventParticipants.value = (event.participants || []).join(', ');
  el.eventGeometry.value = event.geometry?.type || 'point';
  el.eventPersistent.checked = Boolean(event.persistent);
  if (el.eventYear) el.eventYear.value = Number.isFinite(event.year) ? String(event.year) : '';
  if (el.eventEnd) el.eventEnd.value = Number.isFinite(event.end_year) ? String(event.end_year) : '';
  if (el.eventEnds) el.eventEnds.value = (event.ends || []).join(', ');
  if (el.eventRenames) el.eventRenames.value = (event.renames || []).map(row => `${row.from} → ${row.to}`).join(', ');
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
  const el = chronicleElements();
  try {
    await historicalMapCommand({ action: 'initialize' },
      { control: [el.initialize, el.emptyInitialize], working: 'Starting…' });
  } catch (error) { setChronicleStatus(error.message, true); }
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
  const el = chronicleElements();
  try {
    await historicalMapCommand({
      action: 'add_era', era: { title, year_label: year },
    }, { control: [el.addEra, el.emptyAddEra], working: 'Adding…' });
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
      await historicalMapCommand({ action: 'sync_lore' }, { control: el.sync, working: 'Syncing…' });
      setChronicleStatus('Lore timeline events synchronized without replacing authored geometry.');
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.eraSelect, 'change', () => {
    const index = state.historicalMapData?.eras?.findIndex(row => row.id === el.eraSelect.value);
    if (index >= 0) { state.historicalEraIndex = index; clearChronicleEventForm(); renderChronicle(); }
  });
  listen(el.addEra, 'click', addChronicleEra);
  listen(el.emptyAddEra, 'click', addChronicleEra);
  listen(document.getElementById('chronicle-empty-run-history'), 'click', () => history?.run(0));
  listen(document.getElementById('chronicle-save-era'), 'click', async () => {
    const era = activeHistoricalEra();
    if (!era) return;
    try {
      await historicalMapCommand({ action: 'update_era', era_id: era.id, updates: {
        title: el.eraTitle.value, year_label: el.eraYear.value,
        start_year: yearInput(el.eraStart), end_year: yearInput(el.eraEnd),
        summary: el.eraSummary.value,
      }}, { control: document.getElementById('chronicle-save-era'), working: 'Saving…' });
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
    try {
      await historicalMapCommand({ action: 'delete_era', era_id: era.id },
        { control: document.getElementById('chronicle-delete-era'), working: 'Deleting…' });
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
    if (!el.eventTitle.value.trim()) { el.drawStatus.textContent = 'Give the event a title first.'; return; }
    state.historicalDrawPoints = [];
    state.historicalDrawing = true;
    el.saveEvent.disabled = true;
    el.drawStatus.textContent = `Click the map to draw a ${el.eventGeometry.value}.`;
    renderChronicleMap();
  });
  listen(document.getElementById('chronicle-cancel-event'), 'click', clearChronicleEventForm);
  listen(el.saveEvent, 'click', async () => {
    const era = (state.historicalMapData?.eras || []).find(row => row.id === state.historicalEditingEraId)
      || activeHistoricalEra();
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
        year: yearInput(el.eventYear), end_year: yearInput(el.eventEnd),
        ends: String(el.eventEnds?.value || '').split(',').map(value => value.trim()).filter(Boolean),
        renames: String(el.eventRenames?.value || '').split(',').map(value => value.trim()).filter(Boolean),
      }}, { control: el.saveEvent, working: 'Saving…' });
      clearChronicleEventForm();
      setChronicleStatus('Historical event saved to this era.');
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.overlay, 'pointerdown', event => {
    if (!state.historicalDrawing) {
      const year = byYear() ? chronicleYearNow() : null;
      if (!historyShown(year)) return;
      const rect = el.overlay.getBoundingClientRect();
      const fx = (event.clientX - rect.left) / rect.width;
      const fy = (event.clientY - rect.top) / rect.height;
      const projection = typeof globalThis !== 'undefined' ? globalThis.AtlasMapProjection : null;
      const point = projection?.isActive?.() ? projection.activeFromFraction(fx, fy)
        : {lon: fx * 360 - 180, lat: 90 - fy * 180};
      if (point && Number.isFinite(point.lon) && Number.isFinite(point.lat)) history.trace(point.lon, point.lat, year);
      return;
    }
    if (!activeHistoricalEra()) return;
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
    if (byYear()) state.chronicleYear = Number(el.timeline.value);
    else state.historicalEraIndex = Number(el.timeline.value);
    clearChronicleEventForm();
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
    try {
      await historicalMapCommand({ action: 'activate_branch', branch_id: el.branch.value }, { region: el.image });
      clearChronicleEventForm();
      setChronicleStatus(`Reading ${el.branch.selectedOptions[0]?.textContent || 'the chosen history'}.`);
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.branchAdd, 'click', async () => {
    if (!state.historicalMapData) return;
    const year = byYear() ? chronicleYearNow() : null;
    const title = await requestTextInput({ title: 'Branch the history here',
      description: `A copy of this history${year !== null ? ` from year ${year}` : ''}, to change without touching it. Name what differs.`,
      initial: 'What if…', confirmLabel: 'Make the branch' });
    if (!title) return;
    try {
      await historicalMapCommand({ action: 'create_branch', title, fork_year: year },
        { control: el.branchAdd, working: 'Branching…' });
      setChronicleStatus(`“${title}” branches from here; edits now change it, not the history it came from.`);
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.branchAdopt, 'click', async () => {
    const data = state.historicalMapData;
    const line = data?.branches?.find(row => row.id === data.branch_id);
    if (!line || line.id === 'canon') return;
    if (!await requestConfirmation({ eyebrow: 'Chronicle', title: `Make “${line.title}” the canon history?`,
      description: 'The canon it replaces is kept as a branch, so you can change your mind.',
      confirmLabel: 'Make it canon' })) return;
    try {
      await historicalMapCommand({ action: 'adopt_branch', branch_id: line.id },
        { control: el.branchAdopt, working: 'Adopting…' });
      setChronicleStatus(`“${line.title}” is the canon history now.`);
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.branchDelete, 'click', async () => {
    const data = state.historicalMapData;
    const line = data?.branches?.find(row => row.id === data.branch_id);
    if (!line || line.id === 'canon') return;
    if (!await requestConfirmation({ eyebrow: 'Chronicle', title: `Delete the branch “${line.title}”?`,
      description: 'Its eras and events go; the canon history is not touched.', confirmLabel: 'Delete branch' })) return;
    try {
      await historicalMapCommand({ action: 'delete_branch', branch_id: line.id },
        { control: el.branchDelete, working: 'Deleting…' });
      setChronicleStatus(`The branch “${line.title}” is gone; reading the canon history.`);
    } catch (error) { setChronicleStatus(error.message, true); }
  });
  listen(el.cumulative, 'change', renderChronicle);
  listen(el.growthToggle, 'change', saveRealmGrowth);
  listen(el.growthStart, 'change', saveRealmGrowth);
  listen(el.growthEnd, 'change', saveRealmGrowth);
  listen(el.play, 'click', toggleChroniclePlayback);
  listen(el.events, 'click', async event => {
    // Read by year, the list holds events of earlier eras too.
    const id = event.target.closest('[data-chronicle-edit-event],[data-chronicle-accept-event],[data-chronicle-delete-event]');
    const wanted = id && (id.dataset.chronicleEditEvent || id.dataset.chronicleAcceptEvent || id.dataset.chronicleDeleteEvent);
    const era = (state.historicalMapData?.eras || []).find(row => (row.events || []).some(item => item.id === wanted))
      || activeHistoricalEra();
    const edit = event.target.closest('[data-chronicle-edit-event]');
    const accept = event.target.closest('[data-chronicle-accept-event]');
    const remove = event.target.closest('[data-chronicle-delete-event]');
    if (accept && era) {
      try {
        await historicalMapCommand({
          action: 'accept_proposal', era_id: era.id,
          event_id: accept.dataset.chronicleAcceptEvent,
        }, { control: accept, working: 'Accepting…' });
        setChronicleStatus('Proposal accepted into Chronicle author canon.');
      } catch (error) { setChronicleStatus(error.message, true); }
      return;
    }
    if (edit) {
      const row = era?.events.find(item => item.id === edit.dataset.chronicleEditEvent);
      if (row) editChronicleEvent(row, era);
    }
    if (remove && era) {
      const row = (era.events || []).find(event => event.id === remove.dataset.chronicleDeleteEvent);
      if (!await requestConfirmation({
        eyebrow: 'Chronicle',
        title: `Delete the event${row?.title ? ` “${row.title}”` : ''}?`,
        description: 'It leaves this era of the chronicle.',
        confirmLabel: 'Delete event',
      })) return;
      try {
        await historicalMapCommand({ action: 'delete_event', era_id: era.id, event_id: remove.dataset.chronicleDeleteEvent },
          { control: remove, working: 'Deleting…' });
      } catch (error) { setChronicleStatus(error.message, true); }
    }
  });
  // Last, so disposing (which removes the history's listeners first) undoes
  // the setup in exactly the reverse order.
  history?.init();
  return controller;
}


    function dispose() {
      stopChroniclePlayback();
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
      stopPlayback: stopChroniclePlayback,
      eventGeometry: chronicleEventGeometry,
      visibleEvents: visibleChronicleEvents,
      draftMarkup: chronicleDraftMarkup,
      clearEventForm: clearChronicleEventForm,
      editEvent: editChronicleEvent,
      history: () => history,
    });
    return controller;
  }

  return { create, spans, yearRange, atYear, compareYears, compareLines, eraAt, growthReach };
}));
