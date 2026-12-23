(function attachAtlasRegionalProjects(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasRegionalProjects = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function regionalProjectsModule() {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  const trackWork = (task, options) => Helpers.trackWork(task, options);

  // Saved data may contain an unavailable parent or an old cycle. Keep every
  // map reachable exactly once, without treating broken ancestry as deletion.
  function projectTree(projects = []) {
    const byId = new Map(projects.map(project => [project.id, project]));
    const seen = new Set(), rows = [];
    function visit(project, depth) {
      if (seen.has(project.id)) return;
      seen.add(project.id);
      rows.push({project, depth, orphan: Boolean(project.parent_project_id && !byId.has(project.parent_project_id))});
      for (const child of projects) if (child.parent_project_id === project.id) visit(child, depth + 1);
    }
    for (const project of projects) if (!byId.has(project.parent_project_id)) visit(project, 0);
    for (const project of projects) visit(project, 0);
    return rows;
  }

  function create(context = {}) {
    const document = context.document || {};
    const annotations = context.annotations
      || (typeof globalThis !== 'undefined' ? globalThis.AtlasMapAnnotations : null)
      || (typeof require === 'function' ? require('./map-annotations.js') : null);
    const planetRadiusKm = () => Number(state.activeWorldData?.summary?.planet?.radius_km) || 6371;
    const geometry = context.geometry
      || (typeof globalThis !== 'undefined' ? globalThis.AtlasMapGeometry : null)
      || (typeof require === 'function' ? require('./map-geometry.js') : null);
    const degreeKm = lat => geometry.degreeKm(lat, planetRadiusKm());
    const formatKm = km => (typeof context.displayUnit === 'function'
      ? context.displayUnit('distance-km', km, 0) : `${deviceNumber(Math.round(km))} km`);
    // A refinement's cell: one decimal below ten (1.7 km, not 2 km).
    const formatCellKm = km => (typeof context.displayUnit === 'function'
      ? context.displayUnit('distance-km', km, km < 10 ? 1 : 0) : `${decimalText(Number(km).toFixed(km < 10 ? 1 : 0))} km`);
    const state = context.state || {};
    const request = context.fetch;
    const localStorage = context.storage || {
      getItem: () => null,
      setItem: () => {},
      removeItem: () => {},
    };
    const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
    const skippedRecordNote = context.skippedRecordNote || (() => '');
    const requestTextInput = context.requestTextInput || (async () => null);
    const requestConfirmation = context.requestConfirmation || (async () => false);
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const switchTab = context.switchTab || (() => {});
    const openLoreFeature = context.openLoreFeature || (() => {});
    // The World map's hotspot module (world-hotspots.js), shared so a
    // regional map's hotspots are edited by the same form and rules.
    const hotspots = () => (typeof context.hotspots === 'function' ? context.hotspots() : null);
    let initialized = false;
    let selectedRegionalHotspot = '';
    let regionalHotspotPress = null;
    let dataEpoch = 0;
    let sceneReadEpoch = 0;
    let sceneContextKey = '';
    let artPicker = null;
    let artPickerSignature = '';
    let levelPalette = null;
    const ownedListeners = [];

    function listen(target, type, handler, options) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, handler, options);
      ownedListeners.push({ target, type, handler, options });
    }

const REGIONAL_PROJECT_DRAFT_PREFIX = 'cartovox.regionalProjectDraft.';
const REGIONAL_ROUTE_DRAFT_PREFIX = 'cartovox.regionalRouteDraft.';

function regionalProjectElements() {
  return {
    select: document.getElementById('region-project-select'),
    editor: document.getElementById('region-project-editor'),
    title: document.getElementById('region-project-title'),
    description: document.getElementById('region-project-description'),
    notes: document.getElementById('region-project-notes'),
    view: document.getElementById('region-project-view'),
    save: document.getElementById('region-project-save'),
    refresh: document.getElementById('region-project-refresh'),
    remove: document.getElementById('region-project-delete'),
    status: document.getElementById('region-project-status'),
    heading: document.getElementById('region-project-heading'),
    subtitle: document.getElementById('region-project-subtitle'),
    parent: document.getElementById('region-project-parent'),
    openBase: document.getElementById('region-project-open-base'),
    image: document.getElementById('region-project-image'),
    overlay: document.getElementById('region-project-overlay'),
    empty: document.getElementById('region-project-empty'),
    inherited: document.getElementById('region-project-inherited'),
    pins: document.getElementById('region-project-pins'),
    routes: document.getElementById('region-project-routes'),
    routeActions: document.getElementById('region-route-actions'),
    routeCount: document.getElementById('region-route-count'),
    routeFinish: document.getElementById('region-route-finish'),
    hotspots: document.getElementById('region-project-hotspots'),
    hotspotEditor: document.getElementById('region-hotspot-editor'),
    map: document.getElementById('region-project-map'),
    refineFactor: document.getElementById('region-project-refine-factor'),
    refine: document.getElementById('region-project-refine'),
    refineClear: document.getElementById('region-project-refine-clear'),
    refineNote: document.getElementById('region-project-refine-note'),
    sculptTool: document.querySelector?.('[data-region-project-tool="sculpt"]'),
    sculptActions: document.getElementById('region-sculpt-actions'),
    sculptBrush: document.getElementById('region-sculpt-brush'),
    sculptSize: document.getElementById('region-sculpt-size'),
    sculptHeight: document.getElementById('region-sculpt-height'),
    sculptStrength: document.getElementById('region-sculpt-strength'),
    sculptUndo: document.getElementById('region-sculpt-undo'),
    sculptClear: document.getElementById('region-sculpt-clear'),
    sculptNote: document.getElementById('region-sculpt-note'),
  };
}

// The child map views drawn from a refinement (world/regional_refinement.py
// REFINED_VIEWS): every view, realm territories included.
const REFINED_VIEWS = ['relief', 'biomes', 'precipitation', 'realms'];

// A child map this small (km of radius) is refined as soon as it is made.
const COUNTY_AUTO_REFINE_KM = 250;

function freshRefinement(project) {
  const refinement = project?.refinement;
  return refinement && !refinement.stale ? refinement : null;
}

/* What makes one refinement's pictures differ from another's: when it was
   made (to the second), its factor and the strokes sculpted into it. */
function refinementStamp(refinement) {
  return [refinement?.created_at || '', refinement?.factor || '', refinement?.edits_digest || '', refinement?.input_digest || ''].join('.');
}

/* What the refinement added, in a line an author can read. */
function refinementSummary(refinement) {
  const m = refinement.measurements || {};
  const parts = [t('{factor}× finer than the world: cells of {size} km', { factor: refinement.factor, size: decimalText(Number(refinement.fine_cell_km).toFixed(1)) })];
  if (refinement.source_project_id) parts.push(refinement.relative_factor === 1
    ? t('keeps the parent’s existing cells') : t('{factor}× finer than its immediate parent', { factor: refinement.relative_factor }));
  if (m.drainage_density_gain) parts.push(t('{gain}× the river length per area', { gain: m.drainage_density_gain }));
  if (m.rivers?.reproduced_share != null) parts.push(t('{share}% of the parent’s rivers kept', { share: Math.round(m.rivers.reproduced_share * 100) }));
  if (m.coast?.parent_cells_agreeing_share != null) parts.push(t('coast agrees in {share}% of cells', { share: Math.round(m.coast.parent_cells_agreeing_share * 100) }));
  if (m.settlements?.count) parts.push(m.settlements.count === 1 ? t('1 town placed on the refined ground')
    : t('{count} towns placed on the refined ground', { count: m.settlements.count }));
  if (m.roads?.pieces) parts.push(m.roads.pieces === 1 ? t('1 road routed on it') : t('{count} roads routed on it', { count: m.roads.pieces }));
  return parts.join(' · ');
}

/* Sculpted strokes, said plainly with what a world rebuild does to them. */
function sculptSummary(project) {
  const count = project?.refined_edits?.length || 0;
  if (!count) return '';
  return count === 1 ? t('1 sculpted stroke shapes this refined ground')
    : t('{count} sculpted strokes shape this refined ground', { count });
}

function renderRegionalRefinement(project) {
  const el = regionalProjectElements();
  if (!el.refine) return;
  const refinement = project?.refinement;
  el.refineClear?.classList.toggle('hidden', !refinement);
  // The factors this child map fits (world/regional_refinement.py
  // factor_options), each with its cell size; the finest is the default,
  // so the smaller the map the finer it is refined.
  const options = project?.refine_options;
  if (el.refineFactor && Array.isArray(options)) {
    const chosen = Number(el.refineFactor.dataset.project === project.id ? el.refineFactor.value : 0);
    el.refineFactor.innerHTML = options.map(row =>
      `<option value="${row.factor}">${row.factor}× · ${escapeHtml(formatCellKm(row.fine_cell_km))}</option>`).join('');
    const keep = [chosen, refinement?.requested_factor, options[options.length - 1]?.factor]
      .find(value => options.some(row => row.factor === value));
    if (keep) el.refineFactor.value = String(keep);
    el.refineFactor.dataset.project = project.id;
  }
  el.refine.disabled = Array.isArray(options) && !options.length;
  el.refine.textContent = refinement ? t('Refine again') : t('Refine this region');
  renderRegionalSculpt(project);
  if (!el.refineNote) return;
  const strokes = sculptSummary(project);
  const inheritance = project?.inheritance;
  if (inheritance && !inheritance.ready) {
    el.refineNote.textContent = t('{message} The map currently shows a world preview. Your own strokes are kept.', { message: inheritance.message });
  } else if (inheritance?.legacy) {
    el.refineNote.textContent = t('This older child was refined directly from the world. Refine again to inherit {parent} and retain your own strokes.', { parent: inheritance.parent_title });
  } else if (Array.isArray(options) && !options.length) {
    el.refineNote.textContent = t('Too large to refine. Make a smaller working map.');
  } else if (!refinement) {
    el.refineNote.textContent = inheritance
      ? t('{message} Refine this child to use those cells. The map currently shows a world preview.', { message: inheritance.message })
      : strokes
      ? t('Drawn from the world’s own cells. {strokes} once it is refined again.', { strokes })
      : t('Drawn from the world’s own cells. Refine it to simulate this region on a finer grid.');
  } else if (refinement.stale) {
    el.refineNote.textContent = !strokes
      ? t('The parent has changed since this region was refined, so the map shows the world’s own cells. Refine again to follow it.')
      : project.refined_edits.length === 1
        ? t('The parent has changed since this region was refined, so the map shows the world’s own cells. Refine again to follow it; your 1 sculpted stroke is kept and laid on the new ground.')
        : t('The parent has changed since this region was refined, so the map shows the world’s own cells. Refine again to follow it; your {count} sculpted strokes are kept and laid on the new ground.', { count: project.refined_edits.length });
  } else {
    const served = refinement.factor !== refinement.requested_factor
      ? ` ${t('({requested}× would not fit, so {factor}×)', { requested: refinement.requested_factor, factor: refinement.factor })}` : '';
    el.refineNote.textContent = `${refinementSummary(refinement)}${served}. ${t('Realm borders, roads and city plans follow the refined ground.')}`
      + (inheritance ? ` ${t('Inherited from {parent}; the effective limit remains 16× the world resolution.', { parent: inheritance.parent_title })}` : '')
      + (strokes ? ` ${strokes}.` : '');
  }
}

/* The Sculpt tool works on a fresh refinement only: it shapes the refined
   ground, and the world is never changed. */
function renderRegionalSculpt(project, localize = false) {
  const el = regionalProjectElements();
  const fresh = Boolean(freshRefinement(project));
  if (el.sculptTool) {
    el.sculptTool.disabled = !fresh;
    el.sculptTool.title = fresh
      ? t('Shape this working map’s refined ground with a brush; its rivers, climate, realms, roads and towns follow. The world is not changed.')
      : t('Refine this region first: sculpting shapes its refined ground.');
  }
  if (!fresh && state.activeRegionalProjectTool === 'sculpt') state.activeRegionalProjectTool = 'inspect';
  const count = project?.refined_edits?.length || 0;
  if (el.sculptUndo) el.sculptUndo.disabled = !fresh || !count;
  if (el.sculptClear) el.sculptClear.disabled = !fresh || !count;
  const preview = globalThis.AtlasSculptPreview;
  const mode = document.getElementById('region-sculpt-height-mode');
  const target = document.getElementById('region-sculpt-target');
  const paletteHost = document.getElementById('region-sculpt-levels');
  const heightTool = ['raise', 'lower'].includes(el.sculptBrush?.value);
  if (preview && mode) {
    if (!mode.options.length || localize) {
      const value = mode.value || 'relative';
      mode.innerHTML = preview.heightModeOptions(t);
      mode.value = value;
    }
    const relative = mode.value === 'relative';
    mode.closest('label').classList.toggle('hidden', !heightTool);
    el.sculptHeight.closest('label').classList.toggle('hidden', !heightTool || !relative);
    target.closest('label').classList.toggle('hidden', !heightTool || relative);
    paletteHost.hidden = !fresh || !heightTool || relative || state.activeRegionalProjectTool !== 'sculpt';
    levelPalette ||= preview.createLevelPalette(paletteHost, {
      t, worldId: () => state.activeWorldId, target: () => preview.readMeasure(target, 200),
      choose: height => preview.measureInput(target, 'length-m', height, -12000, 12000),
      say: message => setRegionalProjectStatus(message, true),
    });
    for (const [input, kind, fallback, min, max] of [
      [el.sculptSize, 'distance-km', 25, 0.5, 400],
      [el.sculptHeight, 'length-m', 300, 1, 3000],
      [target, 'length-m', 200, -12000, 12000],
    ]) {
      preview.measureInput(input, kind, preview.readMeasure(input, fallback), min, max);
    }
    levelPalette.sync();
  }
  if (el.sculptNote) {
    el.sculptNote.textContent = (count ? `${sculptSummary(project)}. ` : `${t('Press and drag on the map to paint a stroke.')} `)
      + (heightTool ? `${t('Alt-click picks a height from the map.')} ` : '')
      + t('Only this working map changes. A world rebuild makes the refinement stale; the strokes are kept and laid on the ground again when you refine again.');
  }
}

/* A brush stroke's width on the 1000 x 500 sheet, from its radius in km. */
function sculptStrokeWidth(project, radiusKm) {
  const [south, north, west, east] = project.bounds || [];
  const lat = (Number(south) + Number(north)) / 2;
  const { north: northKm, east: eastKm } = degreeKm(lat);
  return Math.max(2, 2 * radiusKm / Math.max(0.05 * northKm, eastKm) / Math.max(0.001, east - west) * 1000);
}

function sculptBrush() {
  const el = regionalProjectElements();
  const preview = globalThis.AtlasSculptPreview;
  const number = (input, fallback) => {
    const value = Number(input?.value);
    return Number.isFinite(value) && value > 0 ? value : fallback;
  };
  const tool = el.sculptBrush?.value || 'raise';
  return {
    tool,
    radius_km: preview.readMeasure(el.sculptSize, 25),
    delta_m: preview.readMeasure(el.sculptHeight, 300),
    strength: Math.min(1, number(el.sculptStrength, 60) / 100),
    ...(['raise', 'lower'].includes(tool) ? preview.heightTargetFields(
      document.getElementById('region-sculpt-height-mode').value,
      preview.readMeasure(document.getElementById('region-sculpt-target'), 200)) : {}),
  };
}

async function sendRegionalSculpt(command, control = null) {
  const project = activeRegionalProject();
  if (!project) return;
  const el = regionalProjectElements();
  try {
    await regionalProjectCommand({ ...command, project_id: project.id }, {
      busy: { control, region: el.map, working: 'Sculpting…',
        notice: { title: 'Sculpting the refined ground', detail: 'Laying the stroke on this working map and simulating its refinement again. The world itself is not changed.' } },
    });
    const refined = activeRegionalProject()?.refinement;
    setRegionalProjectStatus(refined ? t('Refined ground sculpted in {seconds} s: {summary}.', { seconds: refined.seconds ?? '?', summary: sculptSummary(activeRegionalProject()) || t('no strokes left') }) : 'Sculpted.');
  } catch (error) { setRegionalProjectStatus(error.message, true); }
}

/* Refine the open child map at the chosen factor, or ('auto') the finest
   it fits. */
async function refineRegionalProject(asked = null) {
  const project = activeRegionalProject();
  if (!project) return;
  const el = regionalProjectElements();
  const factor = asked === 'auto' ? 'auto' : Number(el.refineFactor?.value || 4);
  try {
    if (asked === 'auto' && Array.isArray(project.refine_options) && !project.refine_options.length) {
      throw new Error(project.inheritance?.message || t('This working map is too large to refine. Choose a smaller radius.'));
    }
    await regionalProjectCommand({ action: 'refine', project_id: project.id, factor }, {
      busy: { control: el.refine, working: 'Refining…', region: el.map,
        notice: { title: 'Refining this region', detail: 'Eroding the finer ground, routing its rivers and downscaling its climate. The world itself is not changed.' } },
    });
    const refined = activeRegionalProject()?.refinement;
    setRegionalProjectStatus(refined ? t('Refined in {seconds} s: {summary}.', { seconds: refined.seconds ?? '?', summary: refinementSummary(refined) }) : 'Refined.');
  } catch (error) { renderRegionalProjectStudio(); setRegionalProjectStatus(error.message, true); }
}

function activeRegionalProject() {
  const data = state.regionalProjectData;
  if (data?.worldId && data.worldId !== state.activeWorldId) return null;
  return data?.projects?.find(row => row.id === data.active_id) || null;
}

function regionalProjectDraftKey(project = activeRegionalProject()) {
  return state.activeWorldId && project?.id
    ? `${REGIONAL_PROJECT_DRAFT_PREFIX}${state.activeWorldId}.${project.id}`
    : null;
}

function regionalRouteDraftKey(project = activeRegionalProject()) {
  return state.activeWorldId && project?.id
    ? `${REGIONAL_ROUTE_DRAFT_PREFIX}${state.activeWorldId}.${project.id}`
    : null;
}

function saveRegionalProjectDraft() {
  const key = regionalProjectDraftKey();
  if (!key) return;
  const el = regionalProjectElements();
  const draft = {
    title: el.title?.value || '',
    description: el.description?.value || '',
    notes: el.notes?.value || '',
    view: el.view?.value || '',
  };
  if (regionalProjectDraftMatches(activeRegionalProject(), draft)) {
    clearRegionalProjectDraft();
    projectDraftStatus(false);
    return;
  }
  projectDraftStatus(true);
  try {
    localStorage.setItem(key, JSON.stringify(draft));
  } catch (_) { /* private mode: retain the in-memory form */ }
}

function readRegionalProjectDraft(project = activeRegionalProject()) {
  const key = regionalProjectDraftKey(project);
  if (!key) return null;
  try {
    const draft = JSON.parse(localStorage.getItem(key) || 'null');
    return draft && typeof draft === 'object' && !Array.isArray(draft)
      ? draft : null;
  } catch (_) { return null; }
}

function clearRegionalProjectDraft(project = activeRegionalProject()) {
  const key = regionalProjectDraftKey(project);
  if (!key) return;
  try { localStorage.removeItem(key); }
  catch (_) { /* the server save still succeeded */ }
}

function regionalProjectDraftMatches(project, draft) {
  return Boolean(project && draft
    && String(draft.title || '') === String(project.title || '')
    && String(draft.description || '') === String(project.description || '')
    && String(draft.notes || '') === String(project.notes || '')
    && String(draft.view || '') === String(project.view || ''));
}

function restoreRegionalProjectDraft(project) {
  const draft = readRegionalProjectDraft(project);
  if (!draft) return false;
  if (regionalProjectDraftMatches(project, draft)) {
    clearRegionalProjectDraft(project);
    return false;
  }
  const el = regionalProjectElements();
  if (typeof draft.title === 'string') el.title.value = draft.title;
  if (typeof draft.description === 'string') {
    el.description.value = draft.description;
  }
  if (typeof draft.notes === 'string') el.notes.value = draft.notes;
  if (typeof draft.view === 'string'
      && [...el.view.options].some(row => row.value === draft.view)) {
    el.view.value = draft.view;
  }
  return true;
}

function validRegionalRouteDraft(value) {
  return Array.isArray(value) && value.every(coordinate =>
    Array.isArray(coordinate) && coordinate.length === 2
    && coordinate.every(part => Number.isFinite(Number(part))));
}

function restoreRegionalRouteDraft() {
  state.regionalRouteDraft = [];
  const key = regionalRouteDraftKey();
  if (!key) return false;
  try {
    const saved = JSON.parse(localStorage.getItem(key) || 'null');
    if (!validRegionalRouteDraft(saved) || !saved.length) return false;
    state.regionalRouteDraft = saved.map(coordinate => coordinate.map(Number));
    state.activeRegionalProjectTool = 'route';
    return true;
  } catch (_) { return false; }
}

function saveRegionalRouteDraft() {
  const key = regionalRouteDraftKey();
  if (!key) return;
  try {
    if (state.regionalRouteDraft.length) {
      localStorage.setItem(key, JSON.stringify(state.regionalRouteDraft));
    } else {
      localStorage.removeItem(key);
    }
  } catch (_) { /* private mode: the route remains available this session */ }
}

function clearRegionalRouteDraft(project = activeRegionalProject()) {
  const key = regionalRouteDraftKey(project);
  if (!project || project.id === activeRegionalProject()?.id) {
    state.regionalRouteDraft = [];
  }
  if (!key) return;
  try { localStorage.removeItem(key); }
  catch (_) { /* the in-memory draft is still explicitly cancelled */ }
}

function updateRegionalRouteDraftControls() {
  const el = regionalProjectElements();
  const count = state.regionalRouteDraft.length;
  if (el.routeCount) {
    el.routeCount.textContent = count === 1 ? t('1 point chosen') : t('{count} points chosen', { count });
  }
  if (el.routeFinish) el.routeFinish.disabled = count < 2;
  document.querySelectorAll('[data-region-project-tool]').forEach(button =>
    button.classList.toggle(
      'active', button.dataset.regionProjectTool === state.activeRegionalProjectTool));
  el.routeActions?.classList.toggle(
    'hidden', state.activeRegionalProjectTool !== 'route');
  el.sculptActions?.classList.toggle('hidden', state.activeRegionalProjectTool !== 'sculpt');
  if (el.overlay) {
    el.overlay.style.cursor = ['pin', 'hotspot', 'sculpt', 'county'].includes(state.activeRegionalProjectTool)
      || regionalHotspotDrawing() ? 'crosshair' : state.activeRegionalProjectTool === 'route'
        ? 'cell' : 'default';
  }
}

function setRegionalProjectStatus(message, isError = false) {
  const target = regionalProjectElements().status;
  if (!target) return;
  target.textContent = message ? t(message) : '';
  target.classList.toggle('is-error', Boolean(isError));
}

// options.busy names the control (or region) that started the command, so
// it shows the work until the answer is back (interaction-state.js track).
async function regionalProjectCommand(command, options = {}) {
  if (!state.activeWorldId) throw new Error(t('Open a generated world first'));
  const worldId = state.activeWorldId, epoch = ++dataEpoch;
  const costs = globalThis.AtlasJobCosts;
  const send = async () => {
    const patch = (asked, fetch = request) => fetch(`/api/worlds/${encodeURIComponent(worldId)}/regional-projects`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(asked),
    });
    const answer = await (command.action === 'refine' && costs ? costs.send(request, patch, command,
      said => costs.display(document.getElementById('region-project-cost'), said)) : patch(command));
    return { response: answer, result: await answer.json() };
  };
  const { response, result } = options.busy ? await trackWork(send, options.busy) : await send();
  if (!response.ok) throw new Error(costs?.text(result.cost, 'error') || result.error || t('Could not update the regional project'));
  result.worldId = worldId;
  if (worldId !== state.activeWorldId || epoch !== dataEpoch) return result;
  state.regionalProjectData = result;
  restoreRegionalRouteDraft();
  if (options.render !== false) renderRegionalProjectStudio();
  return result;
}

async function loadRegionalProjects(options = {}) {
  const { signal } = options;
  if (signal?.aborted || !document.getElementById('tab-region-project')) return;
  if (!state.activeWorldId) {
    state.regionalProjectData = null;
    state.regionalRouteDraft = [];
    renderRegionalProjectStudio();
    return;
  }
  if (state.regionalProjectData?.worldId === state.activeWorldId && !options.force) {
    sceneContextKey = '';
    renderRegionalProjectStudio();
    return;
  }
  const worldId = state.activeWorldId, epoch = ++dataEpoch;
  const ownsView = () => !signal?.aborted && worldId === state.activeWorldId && epoch === dataEpoch;
  setRegionalProjectStatus('Reading parent-linked working maps…');
  try {
    const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/regional-projects`, { signal });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || t('Could not load working maps'));
    if (!ownsView()) return;
    result.worldId = worldId;
    state.regionalProjectData = result;
    restoreRegionalRouteDraft();
    renderRegionalProjectStudio();
    // Hotspots are read after the map so a slow read never holds it back.
    hotspots()?.load?.().then(() => {
      if (ownsView()) { renderRegionalProjectMap(); renderRegionalHotspotList(); }
    }).catch(error => { if (ownsView()) setRegionalProjectStatus(error.message, true); });
  } catch (error) {
    if (!ownsView()) return;
    state.regionalProjectData = null;
    state.regionalRouteDraft = [];
    renderRegionalProjectStudio();
    setRegionalProjectStatus(error.message, true);
  }
}

function regionalProjectImageUrl(project) {
  if (!project || !state.activeWorldId) return '';
  const params = new URLSearchParams({
    lat: project.center.lat,
    lon: project.center.lon,
    radius_km: project.radius_km,
    view: project.view || 'relief',
  });
  const refinement = freshRefinement(project);
  if (refinement && (REFINED_VIEWS.includes(project.view || 'relief')
      || (state.regionalProjectData?.art_directions || []).some(item => `art_${item.id}` === project.view))) {
    // The server draws this child map from its refinement; the stamp keeps
    // a refinement made again from showing the one before it.
    params.set('project_id', project.id);
    params.set('refined', refinementStamp(refinement));
  }
  return `/api/worlds/${encodeURIComponent(state.activeWorldId)}/region/image?${params}`;
}

function regionalCityPlanUrl(project, key) {
  const refinement = freshRefinement(project);
  const params = new URLSearchParams({ project_id: project.id, city_plan: key,
    refined: refinementStamp(refinement) });
  return `/api/worlds/${encodeURIComponent(state.activeWorldId)}/region/image?${params}`;
}

function regionalProjectPoint(project, lon, lat) {
  const [south, north, west, east] = project.bounds || [];
  if (![south, north, west, east].every(Number.isFinite)) return null;
  let adjusted = Number(lon);
  while (adjusted < west) adjusted += 360;
  while (adjusted > east) adjusted -= 360;
  if (adjusted < west - 1e-6 || adjusted > east + 1e-6 || lat < south || lat > north) return null;
  return {
    x: (adjusted - west) / Math.max(.001, east - west) * 1000,
    y: (north - Number(lat)) / Math.max(.001, north - south) * 500,
  };
}

function regionalProjectCoordinate(event, project, svg) {
  const rect = svg.getBoundingClientRect();
  const fractionX = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
  const fractionY = Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height));
  const [south, north, west, east] = project.bounds;
  const lon = ((west + (east - west) * fractionX + 180) % 360) - 180;
  return [lon, north - (north - south) * fractionY];
}

/* Whether a hotspot outline is being drawn on this regional map. */
function regionalHotspotDrawing(project = activeRegionalProject()) {
  const module = hotspots();
  return Boolean(project && module?.isDrawing?.() && module.armedFor() === project.id);
}

/* A point on the regional sheet without clipping to it, so an area running
   off the edge keeps its shape and the sheet cuts it. */
function regionalSheetPoint(project, lon, lat) {
  const [south, north, west, east] = project.bounds || [];
  let adjusted = Number(lon);
  const middle = (west + east) / 2;
  while (adjusted < middle - 180) adjusted += 360;
  while (adjusted > middle + 180) adjusted -= 360;
  return {
    x: (adjusted - west) / Math.max(.001, east - west) * 1000,
    y: (north - Number(lat)) / Math.max(.001, north - south) * 500,
  };
}

function regionalAreaPoints(project, area) {
  return area.map(([lon, lat]) => regionalSheetPoint(project, lon, lat))
    .map(point => `${point.x.toFixed(2)},${point.y.toFixed(2)}`).join(' ');
}

/* This map's hotspots and the World map's that fall on it, with the outline
   being drawn here, if any. */
function paintRegionalHotspotSelection() {
  const overlay = regionalProjectElements().overlay;
  overlay?.querySelectorAll?.('[data-regional-hotspot]').forEach(node => {
    const on = node.getAttribute('data-regional-hotspot') === selectedRegionalHotspot;
    node.classList.toggle('is-selected', on);
    node.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
}

function selectRegionalHotspot(id) {
  selectedRegionalHotspot = id || '';
  paintRegionalHotspotSelection();
  const project = activeRegionalProject();
  const pin = (hotspots()?.pinsFor?.(project?.id) || []).find(row => row.id === selectedRegionalHotspot);
  if (pin) {
    setRegionalProjectStatus(t('{name} · Double-click to open', { name: pin.label }));
  }
  const overlay = regionalProjectElements().overlay;
  const shape = [...(overlay?.querySelectorAll?.('[data-regional-hotspot]') || [])]
    .find(node => node.getAttribute('data-regional-hotspot') === selectedRegionalHotspot);
  shape?.focus?.({ preventScroll: true });
}

function openRegionalHotspot(id) {
  const host = regionalProjectElements().hotspotEditor;
  if (id) hotspots()?.show(id, host);
}

function regionalHotspotFromEvent(event) {
  return event.target?.closest?.('[data-regional-hotspot]') || null;
}

function regionalHotspotMarkup(project, project_) {
  const pins = hotspots()?.pinsFor?.(project.id) || [];
  const hotspotName = pin => t('{name} · Double-click to open', { name: pin.label });
  const areas = pins.filter(pin => Array.isArray(pin.area)).map(pin =>
    `<polygon class="regional-hotspot-area" data-regional-hotspot="${escapeHtml(pin.id)}"
              tabindex="0" role="button" aria-pressed="${pin.id === selectedRegionalHotspot ? 'true' : 'false'}"
              aria-label="${escapeHtml(hotspotName(pin))}"
              points="${regionalAreaPoints(project, pin.area)}"><title>${escapeHtml(pin.label)}</title></polygon>`).join('');
  const marks = pins.map(pin => annotations.pointMarkup(pin.lon, pin.lat, {
    className: 'regional-hotspot-pin', radius: 5.5, labelOffset: 8, label: pin.label, title: pin.label,
    attributes: {
      'data-regional-hotspot': pin.id, tabindex: '0', role: 'button',
      'aria-pressed': pin.id === selectedRegionalHotspot ? 'true' : 'false',
      'aria-label': hotspotName(pin),
    },
  }, project_)).join('');
  const draft = state.hotspotAreaDraft;
  const points = draft && draft.map === project.id ? draft.points : [];
  const draftMarkup = points.length ? `<g class="lore-hotspot-draft">
      <${points.length > 2 ? 'polygon' : 'polyline'} points="${regionalAreaPoints(project, points)}"></${points.length > 2 ? 'polygon' : 'polyline'}>
      ${points.map(([lon, lat]) => { const at = regionalSheetPoint(project, lon, lat); return `<circle r="4" cx="${at.x.toFixed(2)}" cy="${at.y.toFixed(2)}"></circle>`; }).join('')}
    </g>` : '';
  return areas + marks + draftMarkup;
}

function renderRegionalHotspotList(project = activeRegionalProject()) {
  const el = regionalProjectElements();
  if (!el.hotspots) return;
  if (!project) { el.hotspots.innerHTML = '<p class="side-note" data-i18n="Nothing mapped yet.">Nothing mapped yet.</p>'; return; }
  const pins = hotspots()?.pinsFor?.(project.id) || [];
  const kinds = { scene: 'scene', article: 'article', chapter: 'chapter' };
  el.hotspots.innerHTML = pins.length
    ? pins.map(pin => `<button type="button" data-regional-hotspot-show="${escapeHtml(pin.id)}"><strong>${escapeHtml(pin.label)}</strong><span>${escapeHtml(pin.area ? t('Area') : t('Pin'))}${pin.map ? '' : ` · ${escapeHtml(t('World map'))}`} · ${escapeHtml(t('opens a {kind}', { kind: t(kinds[pin.target?.kind] || 'page') }))}${pin.available === false ? ` · ${escapeHtml(t('destination gone'))}` : ''}</span></button>`).join('')
    : '<p class="side-note" data-i18n="Choose Add hotspot, then click the map.">Choose Add hotspot, then click the map.</p>';
}

function regionalProjectRouteMarkup(project, route, editable = true) {
  const project_ = annotations.windowProjector(project.bounds);
  const paths = annotations.pathMarkup(route.coordinates, {
    line: 'regional-route-line', shadow: 'regional-route-shadow',
    colourVar: annotations.COLOUR_VARIABLES.route, colour: route.colour || '#e4b85f',
  }, project_);
  if (!editable || route.draft) return paths;
  const handles = annotations.handleMarkup(route.coordinates, {
    className: 'regional-route-handle', target: 12,
    attributes: { 'data-regional-route': route.id }, indexAttribute: 'data-route-index',
  }, project_);
  return paths + handles;
}

function renderRegionalArtChoices() {
  const host = document.getElementById('region-project-art-cards');
  const tools = globalThis.AtlasRenderArtDirections;
  if (!host || !document.createElement || !tools) return;
  const definitions = state.regionalProjectData?.art_directions || [];
  const signature = JSON.stringify(definitions);
  if (signature !== artPickerSignature) {
    host.replaceChildren(); artPicker = null; artPickerSignature = signature;
    if (definitions.length) {
      artPicker = tools.mountPicker(host, tools.validateCatalog(definitions), id => {
        regionalProjectElements().view.value = `art_${id}`;
        saveRegionalProjectDraft();
        renderRegionalProjectMap();
        renderRegionalArtChoices();
      });
    }
  }
  const view = regionalProjectElements().view?.value || '';
  artPicker?.select(view.startsWith('art_') ? view.slice(4) : '');
  const note = document.getElementById('region-project-art-note');
  if (note) note.textContent = definitions.length
    ? t('Matching terrain, water and ink for your map series. Pins and routes keep their colours. Save working map to keep the choice.')
    : t('Shared art directions need the saved terrain grid. Original base layers remain available.');
}

function renderRegionalProjectMap(project = activeRegionalProject()) {
  const el = regionalProjectElements();
  if (!project) {
    el.image?.removeAttribute('src');
    if (el.overlay) el.overlay.innerHTML = '';
    if (el.openBase) {
      el.openBase.href = '#';
      el.openBase.classList.add('disabled');
      el.openBase.setAttribute('aria-disabled', 'true');
    }
    el.empty?.classList.remove('hidden');
    return;
  }
  // A selected base layer is a recoverable draft until Save. Do not mutate
  // the saved project snapshot or its dirty check when previewing a choice.
  const selected = el.view?.value;
  if (project.id === activeRegionalProject()?.id
      && (state.regionalProjectData?.views || []).some(row => row.id === selected)) {
    project = {...project, view: selected};
  }
  const url = regionalProjectImageUrl(project);
  if (el.image?.getAttribute('src') !== url) el.image.src = url;
  if (el.openBase) {
    el.openBase.href = url;
    el.openBase.classList.remove('disabled');
    el.openBase.setAttribute('aria-disabled', 'false');
  }
  el.empty?.classList.add('hidden');
  const project_ = annotations.windowProjector(project.bounds);
  const inherited = (project.inherited_features || []).map(feature =>
    annotations.pointMarkup(feature.lon, feature.lat, {
      className: 'regional-parent-pin', radius: 4.5, title: feature.name,
      attributes: { 'data-regional-parent-feature': feature.id },
    }, project_)).join('');
  const parentPins = (project.parent_pins || []).map(pin =>
    annotations.pointMarkup(pin.lon, pin.lat, {
      className: 'regional-parent-pin', radius: 5, label: pin.title,
      title: t('{title} · inherited from a parent map', { title: pin.title }),
      attributes: { 'data-regional-inherited-pin': pin.id, 'data-source-project': pin.source_project_id },
    }, project_)).join('');
  const pins = (project.pins || []).map(pin =>
    annotations.pointMarkup(pin.lon, pin.lat, {
      className: 'regional-author-pin', colourVar: annotations.COLOUR_VARIABLES.pin, colour: pin.colour,
      icon: pin.icon, radius: 6, labelOffset: 9, label: pin.title, title: pin.summary || pin.title,
      attributes: { 'data-regional-pin': pin.id },
    }, project_)).join('');
  const routes = (project.routes || []).map(route =>
    `<g><title>${escapeHtml(route.title)}</title>${regionalProjectRouteMarkup(project, route)}</g>`).join('');
  const parentRoutes = (project.parent_routes || []).map(route =>
    `<g data-regional-inherited-route="${escapeHtml(route.id)}" data-source-project="${escapeHtml(route.source_project_id)}"><title>${escapeHtml(t('{title} · inherited from a parent map', { title: route.title }))}</title>${regionalProjectRouteMarkup(project, route, false)}</g>`).join('');
  const draft = state.regionalRouteDraft.length > 1
    ? regionalProjectRouteMarkup(project, { coordinates: state.regionalRouteDraft, colour: '#f4d489', draft: true }) : '';
  const draftPoints = state.regionalRouteDraft.map(coordinate => {
    const point = regionalProjectPoint(project, coordinate[0], coordinate[1]);
    return point ? `<circle class="regional-route-draft-point" cx="${point.x.toFixed(2)}" cy="${point.y.toFixed(2)}" r="4"></circle>` : '';
  }).join('');
  // A map opened on a realm or division has its outline and its own parts'
  // borders drawn in, under everything the author adds.
  const outline = project.region_outline;
  const region = outline ? (outline.inner || []).map(line => annotations.pathMarkup(line, {
    line: 'regional-region-inner', colour: '#f3e2b3' }, project_)).join('')
    + (outline.rings || []).map(ring => annotations.pathMarkup([...ring, ring[0]], {
      line: 'regional-region-border', colour: '#f2d488', title: outline.name }, project_)).join('') : '';
  el.overlay.innerHTML = region + regionalRoadMarkup(project) + parentRoutes + routes + draft + draftPoints
    + inherited + parentPins + pins + regionalHotspotMarkup(project, project_) + regionalSculptMarkup(project);
  el.overlay.classList.toggle('is-placing',
    state.activeRegionalProjectTool !== 'inspect' || regionalHotspotDrawing(project));
  paintRegionalHotspotSelection();
}

/* The world's roads across this map, or on a fresh refinement the same
   roads routed again on its ground (world/regional_refinement_places.py).
   Drawn whole, not split at the sheet's edge: a road's ends often lie off
   the sheet (where it meets the world outside), and the sheet cuts it. */
function regionalRoadMarkup(project) {
  const refined = freshRefinement(project)?.roads;
  const roads = Array.isArray(refined)
    ? refined.map(road => ({ ...road, title: road.name, lines: [road.coordinates], refined: true }))
    : (project.world_roads || []).map(road => ({ ...road, title: road.name, lines: road.lines || [] }));
  const className = road => (road.refined ? 'regional-world-road is-refined' : 'regional-world-road');
  return roads.map(road => road.lines.filter(line => Array.isArray(line) && line.length > 1).map(line => {
    const points = line.map(([lon, lat]) => regionalSheetPoint(project, lon, lat))
      .map(point => `${point.x.toFixed(2)},${point.y.toFixed(2)}`).join(' ');
    const meta = `data-route-id="${escapeHtml(road.id)}" data-route-kind="${escapeHtml(road.kind)}"`;
    const title = `${road.title || road.id} · ${road.kind}`;
    if (road.category === 'railways') {
      return `<g ${meta}><polyline class="regional-railway" points="${points}"><title>${escapeHtml(title)}</title></polyline><polyline class="regional-railway-ties${road.kind === 'branch' ? ' is-branch' : ''}" points="${points}"></polyline></g>`;
    }
    const style = { royal: 'stroke:#ebc684;stroke-width:3', cart: 'stroke:#b69268;stroke-width:1.8',
      pass: 'stroke:#be9476;stroke-dasharray:7 3 1 3', causeway: 'stroke:#ced2d1;stroke-width:2.8',
      footpath: 'stroke:#d9b990;stroke-width:1.4;stroke-dasharray:1 4', old: 'stroke:#a49a8e;stroke-dasharray:8 5' }[road.kind] || '';
    return `<g ${meta}><polyline class="regional-world-road-casing" points="${points}"></polyline>`
      + `<polyline class="${className(road)}" points="${points}" style="${style}"><title>${escapeHtml(title)}</title></polyline></g>`;
  }).join('')).join('');
}

/* The stroke being painted, as wide on the sheet as the brush on the ground. */
function regionalSculptMarkup(project) {
  const stroke = state.regionalSculptStroke;
  if (!stroke || stroke.project !== project.id || !stroke.path.length) return '';
  const points = stroke.path.map(([lon, lat]) => regionalSheetPoint(project, lon, lat));
  const width = sculptStrokeWidth(project, stroke.brush.radius_km);
  const value = points.map(point => `${point.x.toFixed(2)},${point.y.toFixed(2)}`).join(' ');
  return points.length > 1
    ? `<polyline class="regional-sculpt-stroke is-${escapeHtml(stroke.brush.tool)}" points="${value}" style="stroke-width:${width.toFixed(1)}px"></polyline>`
    : `<circle class="regional-sculpt-stroke is-${escapeHtml(stroke.brush.tool)}" cx="${points[0].x.toFixed(2)}" cy="${points[0].y.toFixed(2)}" r="${(width / 2).toFixed(1)}"></circle>`;
}

/* A town on this child map opens as its city in the city builder; on a fresh
   refinement it is planned on its refined site and ground (world/city_site.py,
   region=). */
function townPlanLink(project, feature) {
  const actions = globalThis.AtlasPlaceActions;
  const id = String(feature.id || '');
  if (!actions?.cityHref || !actions.SETTLEMENT_ID?.test(id)) return '';
  const refined = Boolean(freshRefinement(project) && feature.refined_site);
  const city = actions.cityHref({ id, name: feature.name }, state.activeWorldId, refined ? project.id : null);
  return `<a class="btn btn-ghost btn-sm regional-town-city" data-regional-town-city="${escapeHtml(id)}" href="${escapeHtml(city)}" title="${escapeHtml(refined ? t('Open this town as a city on its refined ground') : t('Open this town as a city at its true site'))}" data-i18n="Open city">Open city</a>`;
}

function renderRegionalProjectLedger(project) {
  const el = regionalProjectElements();
  if (!project) {
    el.inherited.innerHTML = el.pins.innerHTML = el.routes.innerHTML = '<p class="side-note" data-i18n="Nothing mapped yet.">Nothing mapped yet.</p>';
    return;
  }
  // A capital or seat on a fresh refinement has a city plan drawn on its
  // refined site; the link saves it. A new tab could not show it in the
  // installed app: its page lives only in the app's own window.
  const refinement = freshRefinement(project);
  const plans = new Map((refinement?.city_plans || []).map(plan => [plan.key, plan]));
  el.inherited.innerHTML = project.inherited_features?.length
    ? project.inherited_features.map(feature => {
      const plan = plans.get(feature.id);
      const link = plan ? `<a class="btn btn-ghost btn-sm regional-city-plan" data-regional-city-plan="${escapeHtml(feature.id)}" href="${escapeHtml(regionalCityPlanUrl(project, feature.id))}" download="${escapeHtml(`${plan.name} plan.png`)}" title="${escapeHtml(t('The plan of {name} on its refined site: {why}', { name: plan.name, why: plan.why }))}" data-i18n="City plan">City plan</a>` : '';
      const sceneAction = globalThis.AtlasPlaceActions?.rowHtml(feature, {
        worldId:state.activeWorldId, omit:['inspect','journey-from','journey-to','write','plan','city']}) || '';
      return `<div><button type="button" data-regional-open-parent="${escapeHtml(feature.id)}"><strong>${escapeHtml(feature.name)}</strong><span>${escapeHtml(feature.kind || feature.category)}${feature.refined_site ? ` · ${escapeHtml(t('on its refined site'))}` : ''}</span></button>${link}${townPlanLink(project, feature)}${sceneAction}</div>`;
    }).join('')
    : '<p class="side-note" data-i18n="No parent-world features fall inside this lens.">No parent-world features fall inside this lens.</p>';
  if (project.missing_feature_ids?.length) {
    el.inherited.innerHTML += `<p class="regional-missing-note">${escapeHtml(project.missing_feature_ids.length === 1
      ? t('1 parent link need refreshing.') : t('{count} parent links need refreshing.', { count: project.missing_feature_ids.length }))}</p>`;
  }
  // What the last rebuild that changed this stretch of the world changed
  // (world/rebuild_follow.py), until the author dismisses it.
  const changes = project.rebuild_changes;
  if (changes?.lines?.length) {
    const when = changes.at ? new Date(changes.at * 1000).toLocaleDateString(globalThis.AtlasInterfaceLanguage?.locale?.()) : '';
    el.inherited.insertAdjacentHTML('afterbegin', `<div class="regional-missing-note regional-rebuild-note">
<strong>${escapeHtml(when ? t('Changed by the rebuild on {date}', { date: when }) : t('Changed by the rebuild'))}</strong>
${changes.lines.map(line => `<p>${escapeHtml(line)}</p>`).join('')}
<button type="button" class="btn btn-ghost btn-sm" data-regional-dismiss-changes data-i18n="Dismiss">Dismiss</button></div>`);
  }
  el.pins.innerHTML = project.pins?.length
    // A pin is for players unless marked GM only: a players' copy of the
    // hex map leaves GM-only pins out.
    ? project.pins.map(pin => `<div><button type="button" data-regional-edit-pin="${escapeHtml(pin.id)}"><strong>${escapeHtml(pin.title)}</strong><span>${escapeHtml(pin.summary || t('Local author pin'))}</span></button><label data-tip="Visible to players. Untick to keep this pin GM only: a players' copy of the hex map leaves it out."><input type="checkbox" data-regional-pin-visible="${escapeHtml(pin.id)}" ${pin.player_visible !== false ? 'checked' : ''}> ${escapeHtml(t('Players'))}</label><button type="button" class="icon-btn regional-pin-symbol" data-regional-style-pin="${escapeHtml(pin.id)}" aria-label="${escapeHtml(t('Choose the symbol for {name}', { name: pin.title }))}" style="--pin-colour:${escapeHtml(pin.colour || '#ef886f')}"><svg viewBox="-6 -6 12 12" aria-hidden="true"><circle r="5.6"></circle>${globalThis.AtlasPinIcons?.glyph?.(pin.icon) || ''}</svg></button><button type="button" class="icon-btn" data-regional-delete-pin="${escapeHtml(pin.id)}" aria-label="${escapeHtml(t('Delete {name}', { name: pin.title }))}">×</button></div>`).join('')
    : '<p class="side-note" data-i18n="Choose Add pin, then click the map.">Choose Add pin, then click the map.</p>';
  el.routes.innerHTML = project.routes?.length
    ? project.routes.map(route => `<div><button type="button" data-regional-edit-route="${escapeHtml(route.id)}"><strong>${escapeHtml(route.title)}</strong><span>${escapeHtml(t('{count} control points · {length}', { count: route.coordinates.length, length: formatKm(annotations.lengthKm(route.coordinates, planetRadiusKm())) }))}</span></button><label><input type="checkbox" data-regional-route-visible="${escapeHtml(route.id)}" ${route.player_visible ? 'checked' : ''}> ${escapeHtml(t('Players'))}</label><button type="button" class="icon-btn" data-regional-delete-route="${escapeHtml(route.id)}" aria-label="${escapeHtml(t('Delete {name}', { name: route.title }))}">×</button></div>`).join('')
    : '<p class="side-note" data-i18n="Choose Draw route to author a local path.">Choose Draw route to author a local path.</p>';
}

function composeProjectLibrary() {
  if (!document.createElement || document.getElementById('region-project-library')) return;
  const controls = document.querySelector('.regional-project-controls');
  const header = document.querySelector('.regional-project-head');
  if (!controls || !header) return;
  const library = document.createElement('details');
  library.id = 'region-project-library';
  library.className = 'regional-project-library';
  library.open = true;
  library.innerHTML = '<summary data-i18n="Saved working maps">Saved working maps <span id="region-project-library-count"></span></summary><div id="region-project-library-list"></div><button type="button" data-tip="Choose a close-up of the world to turn into a working map." id="region-project-new" class="btn btn-ghost btn-sm" data-i18n="Create from area">Create from area</button>';
  controls.querySelector('#region-project-select').closest('label').after(library);
  const trail = document.createElement('nav');
  trail.id = 'region-project-breadcrumbs';
  trail.className = 'regional-project-breadcrumbs';
  trail.setAttribute('aria-label', t('Working map ancestry'));
  header.before(trail);
  listen(library, 'click', navigateProjectLibrary);
  listen(trail, 'click', navigateProjectLibrary);
  // The empty map's own way in: the same as the saved list's button.
  listen(document.getElementById('region-project-empty'), 'click', navigateProjectLibrary);
}

async function navigateProjectLibrary(event) {
  const control = event.target.closest('[data-open-child-map], [data-child-map-world], #region-project-new, [data-region-project-start]');
  if (!control) return;
  const start = control.id === 'region-project-new' || control.hasAttribute('data-region-project-start');
  if (control.hasAttribute('data-child-map-world') || start) {
    await switchTab('studio');
    if (start) {
      const lens = document.getElementById('btn-region-lens');
      if (lens?.getAttribute('aria-pressed') !== 'true') lens?.click();
    }
    return;
  }
  try {
    await regionalProjectCommand({action: 'activate', project_id: control.dataset.openChildMap},
      {busy: {control, working: 'Opening…'}});
    setRegionalProjectTool('inspect');
    if (control.closest('#region-project-library')) {
      document.getElementById('region-project-library').open = false;
      regionalProjectElements().map?.scrollIntoView?.({block: 'nearest'});
    }
  } catch (error) { setRegionalProjectStatus(error.message, true); }
}

function selectProjectSection(name, focus = false) {
  const tabs = document.getElementById('region-project-sections');
  if (!tabs?.querySelectorAll) return;
  for (const tab of tabs.querySelectorAll('[data-project-section]')) {
    const selected = tab.dataset.projectSection === name;
    tab.setAttribute('aria-selected', String(selected));
    tab.tabIndex = selected ? 0 : -1;
    const pane = document.getElementById(tab.getAttribute('aria-controls'));
    pane.hidden = !selected;
    pane.classList.toggle('hidden', !selected);
    if (selected && focus) tab.focus();
  }
  if (name === 'connections') renderProjectConnections(activeRegionalProject(), true);
}

function composeProjectSections() {
  if (!document.createElement) return;
  const editor = document.getElementById('region-project-editor');
  if (!editor) return;
  let tabs = document.getElementById('region-project-sections');
  if (!tabs) {
    tabs = document.createElement('div');
    tabs.id = 'region-project-sections';
    tabs.className = 'regional-project-sections';
    tabs.setAttribute('role', 'tablist');
    tabs.setAttribute('aria-label', t('Working map editing sections'));
    const fields = {
      map: ['.regional-project-tools', 'region-route-actions', 'region-sculpt-actions', 'region-project-view', 'region-project-art-direction', '.regional-refine'],
      notes: ['region-project-description', 'region-project-notes'],
      connections: ['region-project-refresh', 'region-project-delete'],
    };
    editor.querySelector('#region-project-title').closest('label').after(tabs);
    for (const [name, label] of [['map', 'Map'], ['notes', 'Notes'], ['connections', 'Connections']]) {
      const tab = document.createElement('button');
      tab.type = 'button'; tab.className = 'btn btn-ghost btn-sm';
      tab.id = `region-project-section-${name}`;
      tab.dataset.projectSection = name;
      tab.textContent = label;
      tab.setAttribute('role', 'tab');
      tab.setAttribute('aria-controls', `region-project-pane-${name}`);
      tabs.appendChild(tab);
      const pane = document.createElement('section');
      pane.id = `region-project-pane-${name}`;
      pane.setAttribute('role', 'tabpanel');
      pane.setAttribute('aria-labelledby', tab.id);
      pane.className = 'regional-project-pane';
      for (const id of fields[name]) {
        let control = id.startsWith('.') ? editor.querySelector(id) : document.getElementById(id);
        if (!control) continue;
        if (['INPUT', 'TEXTAREA', 'SELECT'].includes(control.tagName)) control = control.closest('label');
        pane.appendChild(control);
      }
      if (name === 'connections') {
        const note = document.createElement('p'); note.className = 'side-note';
        note.textContent = t('Parent places keep their world identities. Use the lists below the map to inspect inherited places, edit local pins and routes, or connect hotspots to scenes, Compendium articles and manuscript chapters.');
        pane.prepend(note);
      }
      editor.appendChild(pane);
    }
    const save = document.getElementById('region-project-save');
    const actions = document.createElement('div');
    actions.className = 'regional-project-save-row';
    actions.appendChild(save);
    const note = document.createElement('p'); note.id = 'region-project-draft-status';
    note.className = 'side-note'; note.setAttribute('role', 'status');
    actions.appendChild(note);
    editor.querySelector('.regional-project-buttons')?.remove();
    editor.appendChild(actions);
    const head = document.querySelector('.regional-project-controls .side-head');
    if (head) {
      head.querySelector('h2').textContent = t('Working maps');
      head.querySelector('p').textContent = t('Saved working maps, anchored to this world.');
    }
    selectProjectSection('map');
  }
  listen(tabs, 'click', event => {
    const tab = event.target.closest('[data-project-section]');
    if (tab) selectProjectSection(tab.dataset.projectSection);
  });
  listen(tabs, 'keydown', event => {
    const names = ['map', 'notes', 'connections'];
    const index = names.indexOf(event.target.dataset.projectSection);
    if (index < 0 || !['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
    event.preventDefault();
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? 2 : (index + (event.key === 'ArrowRight' ? 1 : 2)) % 3;
    selectProjectSection(names[next], true);
  });
}

function composeProjectConnections() {
  if (!document.createElement) return;
  const pane = document.getElementById('region-project-pane-connections');
  if (!pane) return;
  if (!document.getElementById('region-project-children')) {
    const contents = document.createElement('div');
    contents.className = 'regional-project-connections';
    contents.innerHTML = '<h3 data-i18n="Inside this map">Inside this map</h3><div id="region-project-children" class="regional-project-list"></div><h3 data-i18n="Linked scenes">Linked scenes</h3><a id="region-project-import-map" class="btn btn-secondary btn-sm regional-scene-link" data-i18n="Add your map image">Add your map image</a><p class="side-note" data-i18n="Keep an existing city, cave or encounter map as a scene linked here.">Keep an existing city, cave or encounter map as a scene linked here.</p><div id="region-project-linked-scenes" class="regional-project-list" aria-live="polite"></div><button type="button" id="region-project-scenes-refresh" class="btn btn-ghost btn-sm" data-i18n="Refresh linked scenes">Refresh linked scenes</button>';
    pane.insertBefore(contents, document.getElementById('region-project-refresh'));
  }
  listen(document.getElementById('region-project-children'), 'click', navigateProjectLibrary);
  listen(document.getElementById('region-project-scenes-refresh'), 'click', () => renderProjectConnections(activeRegionalProject(), true));
}

function renderProjectConnections(project, force = false) {
  const children = document.getElementById('region-project-children');
  const scenes = document.getElementById('region-project-linked-scenes');
  if (!children || !scenes) return;
  const projects = state.regionalProjectData?.worldId === state.activeWorldId ? state.regionalProjectData.projects || [] : [];
  const nested = project ? projects.filter(row => row.parent_project_id === project.id) : [];
  children.innerHTML = nested.length ? nested.map(row => `<button type="button" class="btn btn-ghost btn-sm" data-tip="Open a saved working map cut from this world." data-open-child-map="${escapeHtml(row.id)}">${escapeHtml(row.title)}<span>${escapeHtml(t('{radius} radius', { radius: formatKm(row.radius_km) }))}</span></button>`).join('')
    : '<p class="side-note" data-i18n="Smaller maps created with County lens appear here. All saved maps remain available in the directory above.">Smaller maps created with County lens appear here. All saved maps remain available in the directory above.</p>';
  if (!project) { sceneReadEpoch += 1; sceneContextKey = ''; scenes.textContent = t('Choose a working map first.'); return; }
  if (document.getElementById('region-project-section-connections')?.getAttribute('aria-selected') !== 'true') return;
  const worldId = state.activeWorldId, projectId = project.id;
  const importMap = document.getElementById('region-project-import-map');
  if (importMap) importMap.href = '/scene-studio.html?' + new URLSearchParams({world_id: worldId, region_id: projectId, import: 'image'});
  const key = `${worldId}:${projectId}`;
  if (!force && sceneContextKey === key) return;
  sceneContextKey = key;
  const epoch = ++sceneReadEpoch;
  const current = () => initialized && epoch === sceneReadEpoch && state.activeWorldId === worldId && activeRegionalProject()?.id === projectId;
  scenes.textContent = t('Reading linked scenes…');
  const params = new URLSearchParams({world_id: worldId, region_id: projectId});
  request(`/api/scenes?${params}`).then(async response => {
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || t('Could not read linked scenes'));
    if (!current()) return;
    const rows = (data.scenes || []).filter(row => row.link?.world_id === worldId && row.link?.region_id === projectId);
    scenes.innerHTML = rows.length ? rows.map(row => {
      const target = new URLSearchParams({world_id: worldId, region_id: projectId, scene: row.id});
      return `<div class="btn-row"><a class="btn btn-ghost btn-sm regional-scene-link" href="/scene-studio.html?${escapeHtml(target.toString())}">${escapeHtml(row.name)}</a><button type="button" class="btn btn-ghost btn-sm" data-open-tabletop="${escapeHtml(row.id)}" data-tabletop-world="${escapeHtml(worldId)}" data-i18n="Play scene">Play scene</button></div>`;
    }).join('') : '<p class="side-note" data-i18n="No linked scenes yet. Open Linked scenes to create an interior, cave, dungeon or other scene for this map.">No linked scenes yet. Open Linked scenes to create an interior, cave, dungeon or other scene for this map.</p>';
  }).catch(error => {
    if (!current()) return;
    sceneContextKey = '';
    scenes.textContent = t('{error}. Use Refresh linked scenes to retry, or open Linked scenes in Scene Studio.', { error: error.message });
  });
}

function projectDraftStatus(dirty) {
  const target = document.getElementById('region-project-draft-status');
  if (target) target.textContent = dirty ? t('Unsaved edits · draft kept on this device. Save to keep them with the world.') : t('Saved with this world. Pins, routes and hotspots save as you finish them.');
}

function renderProjectLibrary(project) {
  const list = document.getElementById('region-project-library-list');
  if (!list) return;
  const projects = state.regionalProjectData?.worldId === state.activeWorldId ? state.regionalProjectData.projects || [] : [];
  document.getElementById('region-project-library-count').textContent = `(${projects.length})`;
  const link = (row, current = false) => `<button type="button" class="btn btn-ghost btn-sm" data-tip="Open a saved working map cut from this world." data-open-child-map="${escapeHtml(row.id)}"${current ? ' aria-current="page"' : ''}>${escapeHtml(row.title)}</button>`;
  list.innerHTML = projects.length ? projectTree(projects).map(({project: row, depth, orphan}) =>
    `<div class="regional-project-library-row" style="--map-depth:${Math.min(depth, 4)}">${link(row, row.id === project?.id)}<span>${escapeHtml(t('{radius} radius', { radius: formatKm(row.radius_km) }))}${orphan ? ` · ${escapeHtml(t('Parent map unavailable'))}` : ''}</span></div>`).join('')
    : '<p class="side-note" data-i18n="No working maps saved in this world yet. Choose a region on the World map to create one.">No working maps saved in this world yet. Choose a region on the World map to create one.</p>';
  const ancestors = [], seen = new Set(project ? [project.id] : []);
  let parent = projects.find(row => row.id === project?.parent_project_id);
  while (parent && !seen.has(parent.id)) {
    seen.add(parent.id); ancestors.unshift(parent);
    parent = projects.find(row => row.id === parent.parent_project_id);
  }
  document.getElementById('region-project-breadcrumbs').innerHTML = '<button type="button" class="btn btn-ghost btn-sm" data-tip="Return to the world map." data-child-map-world data-i18n="World">World</button>'
    + ancestors.map(row => link(row)).join('') + (project ? link(project, true) : '<span data-i18n="Working maps">Working maps</span>');
}

function renderRegionalProjectStudio() {
  renderProjectLibrary(activeRegionalProject());
  renderProjectConnections(activeRegionalProject());
  const sceneLink = document.getElementById('region-project-scenes');
  if (sceneLink) sceneLink.href = '/scene-studio.html?world_id=' + encodeURIComponent(state.activeWorldId || '')
    + '&region_id=' + encodeURIComponent(activeRegionalProject()?.id || '');
  const el = regionalProjectElements();
  const project = activeRegionalProject();
  if (!project) {
    el.select.innerHTML = '<option value="" data-i18n="Create one from a close-up">Create one from a close-up</option>';
    el.editor?.classList.add('hidden');
    el.heading.textContent = t('No working map open');
    el.subtitle.textContent = t('A working map is a close-up of this world to pin, route and annotate; everything on it stays tied to the world.');
    el.parent.textContent = '';
    renderRegionalProjectMap(null);
    renderRegionalProjectLedger(null);
    renderRegionalHotspotList(null);
    renderBackButton(null);
    // The map's own empty state and the saved-maps list already say how to
    // start; a third line here, and four "Nothing mapped yet." cards under
    // a map that is not there, said it again.
    setRegionalProjectStatus('');
    document.querySelector('#tab-region-project .regional-project-ledger')?.classList.add('hidden');
    updateRegionalRouteDraftControls();
    return;
  }
  document.querySelector('#tab-region-project .regional-project-ledger')?.classList.remove('hidden');
  el.editor?.classList.remove('hidden');
  el.select.innerHTML = state.regionalProjectData.projects.map(row =>
    `<option value="${escapeHtml(row.id)}" ${row.id === project.id ? 'selected' : ''}>${escapeHtml(row.title)}</option>`).join('');
  el.title.value = project.title || '';
  el.description.value = project.description || '';
  el.notes.value = project.notes || '';
  el.view.innerHTML = (state.regionalProjectData.views || []).map(row =>
    `<option value="${escapeHtml(row.id)}" ${row.id === project.view ? 'selected' : ''}>${escapeHtml(row.label)}</option>`).join('');
  const recoveredProjectDraft = restoreRegionalProjectDraft(project);
  projectDraftStatus(recoveredProjectDraft);
  renderRegionalArtChoices();
  el.heading.textContent = project.title;
  el.subtitle.textContent = project.description || t('An independently authored child of the global simulation.');
  el.parent.textContent = project.parent_revision
    ? t('Linked to saved parent world') : t('Parent legacy world');
  renderRegionalProjectMap(project);
  renderRegionalProjectLedger(project);
  renderRegionalHotspotList(project);
  renderRegionalRefinement(project);
  renderCountyTool(project);
  renderBackButton(project);
  updateRegionalRouteDraftControls();
  const missing = project.missing_feature_ids?.length || 0;
  const recoveredParts = [
    recoveredProjectDraft ? t('unsaved project edits') : '',
    state.regionalRouteDraft.length
      ? t('{count}-point route draft', { count: state.regionalRouteDraft.length }) : '',
  ].filter(Boolean);
  const recovered = recoveredParts.length > 1
    ? t('{first} and {second}', { first: recoveredParts[0], second: recoveredParts[1] }) : recoveredParts[0] || '';
  setRegionalProjectStatus(t('{features} parent features · {pins} local pins · {routes} routes', {
    features: project.inherited_features?.length || 0, pins: project.pins?.length || 0, routes: project.routes?.length || 0 })
    + (missing ? ` · ${t('{count} stale links', { count: missing })}` : '') + skippedRecordNote(state.regionalProjectData)
    + (recovered ? ` · ${t('{what} recovered', { what: recovered })}` : ''));
}

function setRegionalProjectTool(tool) {
  state.activeRegionalProjectTool = tool;
  // Choosing Inspect or Add pin only pauses a route draft. The dedicated
  // Cancel control is the action that discards it, so tool exploration does
  // not carry a hidden cost.
  updateRegionalRouteDraftControls();
  if (tool === 'sculpt') renderRegionalSculpt(activeRegionalProject());
  renderRegionalProjectMap();
}

async function createRegionalProjectFromLens() {
  const region = state.activeRegion, worldId = state.activeWorldId;
  if (!region?.center || !worldId || state.pendingRegion) return;
  const title = await requestTextInput({
    title: 'Create working map',
    description: 'The child keeps this lens scale, parent feature IDs and world coordinates, while gaining its own notes, pins and routes.',
    initial: region.title || 'Working map', confirmLabel: 'Create working map',
  });
  if (!title) return;
  if (state.activeWorldId !== worldId || state.activeRegion !== region || state.pendingRegion) {
    setRegionalProjectStatus('The close-up changed. Review its location and create the working map again.', true); return;
  }
  try {
    await regionalProjectCommand({
      action: 'create', title,
      lat: region.center.lat, lon: region.center.lon,
      radius_km: region.radius_km,
      view: document.getElementById('region-view')?.value || 'relief',
    }, { busy: { control: document.getElementById('btn-promote-region-project'), working: 'Creating…' } });
    setRegionalProjectTool('inspect');
    switchTab('region-project');
    setRegionalProjectStatus('Working map created from the committed parent world.');
    // A county-sized child map is a handful of the world's cells until it
    // is refined, so it is refined straight away, as finely as it fits.
    if (Number(region.radius_km) <= COUNTY_AUTO_REFINE_KM) await refineRegionalProject('auto');
  } catch (error) { setRegionalProjectStatus(error.message, true); }
}

/* A child map centred on a spot the Sculptor names, refined as finely as it
   fits: where a drawn shape is finer than the world's cells can hold, its
   refined ground can be sculpted instead. */
async function createRegionalProjectAt({ lat, lon, radiusKm } = {}) {
  const worldId = state.activeWorldId;
  if (!worldId || state.pendingRegion || ![lat, lon, radiusKm].every(Number.isFinite)) return null;
  const title = await requestTextInput({
    title: 'Create working map',
    description: 'The child keeps this lens scale, parent feature IDs and world coordinates, while gaining its own notes, pins and routes.',
    initial: 'Working map', confirmLabel: 'Create working map',
  });
  if (!title || state.activeWorldId !== worldId) return null;
  try {
    await regionalProjectCommand({
      action: 'create', title, lat, lon, radius_km: Math.round(radiusKm), view: 'relief',
    }, { busy: { control: document.getElementById('btn-sculpt-refine-here'), working: 'Creating…' } });
    setRegionalProjectTool('inspect');
    switchTab('region-project');
    setRegionalProjectStatus('Working map created from the committed parent world.');
    await refineRegionalProject('auto');
    return activeRegionalProject();
  } catch (error) {
    setRegionalProjectStatus(error.message, true);
    return null;
  }
}

/* The county lens: a child map of the smallest lens this world shows
   honestly, centred where the author clicked on this one, refined as finely
   as it fits. It remembers this map, so Back leads here. */
async function openCountyLens(project, lon, lat) {
  const radius = Number(state.regionalProjectData?.county_radius_km);
  if (!radius) return;
  const km = degreeKm(lat);
  const kmTo = feature => Math.hypot((Number(feature.lat) - lat) * km.north,
    (Number(feature.lon) - lon) * km.east);
  const town = (project.inherited_features || [])
    .filter(feature => globalThis.AtlasPlaceActions?.SETTLEMENT_ID?.test(String(feature.id)) && kmTo(feature) <= radius)
    .sort((a, b) => kmTo(a) - kmTo(b))[0];
  try {
    await regionalProjectCommand({
      // The author's to rename, so it is named in the language they read.
      action: 'create', title: town ? town.name : t('{name} · county', { name: project.title }),
      lat, lon, radius_km: radius, view: project.view || 'relief', parent_project_id: project.id,
    }, { render: false, busy: { region: regionalProjectElements().map, working: 'Opening…' } });
    // Keep the parent visible while the child inherits it. Rendering a world
    // preview here flashes the wrong ground and immediately cancels its image.
    await refineRegionalProject('auto');
    setRegionalProjectTool('inspect');
  } catch (error) { setRegionalProjectStatus(error.message, true); }
}

/* The County lens tool: offered on a child map larger than a county, on a
   world whose cells are small enough to show one. */
function renderCountyTool(project) {
  const button = document.querySelector?.('[data-region-project-tool="county"]');
  if (!button) return;
  const radius = Number(state.regionalProjectData?.county_radius_km);
  const ready = Boolean(project && radius && Number(project.radius_km) > radius && freshRefinement(project));
  const tip = !radius ? t('This world’s cells are too coarse for a county lens')
    : project && Number(project.radius_km) <= radius ? t('Already county scale')
      : !freshRefinement(project) ? t('Refine this map first so the county inherits its ground')
        : t('Click the map to open a {size} lens there', { size: formatKm(radius) });
  // Through the disabled-control layer (interaction-state.js), so its reason
  // is this one and enabling clears it; the tip is set after it.
  const layer = globalThis.AtlasInteractionState;
  if (layer?.setDisabled) layer.setDisabled(button, !ready, tip);
  else button.disabled = !ready;
  button.title = tip;
  if (!ready && state.activeRegionalProjectTool === 'county') state.activeRegionalProjectTool = 'inspect';
}

function renderBackButton(project) {
  const back = document.getElementById('region-project-back');
  const parent = parentRegionalProject(project);
  const name = parent && parent.title.length > 24 ? `${parent.title.slice(0, 23)}…` : parent?.title;
  if (back) back.textContent = parent ? t('← Back to {name}', { name }) : t('← Back to World');
}

/* Up one level: the child map a county lens was opened from, else World. */
function parentRegionalProject(project = activeRegionalProject()) {
  const id = project?.parent_project_id;
  return id ? state.regionalProjectData?.projects?.find(row => row.id === id) || null : null;
}

/* A child map of one realm or division (world/divisions.py), framed on its
   ground with its borders drawn in; the one already made for it reopens. */
async function openRegionChildMap(regionId, name = '', control = null) {
  if (!regionId || !state.activeWorldId) return null;
  try {
    const result = await regionalProjectCommand({ action: 'open_region', region_id: regionId },
      { busy: { control, working: 'Opening…', notice: {
        title: 'Opening the region map',
        detail: name ? t('Framing a working map of {name} on its ground, its borders drawn in.', { name })
          : t('Framing a working map of the region on its ground, its borders drawn in.'),
      } } });
    setRegionalProjectTool('inspect');
    switchTab('region-project');
    const project = activeRegionalProject();
    setRegionalProjectStatus(t('{name}: a working map framed on its ground, its borders drawn in.', { name: project?.title || name }));
    return result;
  } catch (error) {
    setRegionalProjectStatus(error.message, true);
    context.announce?.('error', error.message);
    return null;
  }
}

async function saveRegionalProject() {
  const project = activeRegionalProject();
  if (!project) return;
  const el = regionalProjectElements();
  try {
    await regionalProjectCommand({ action: 'update', project_id: project.id, updates: {
      title: el.title.value, description: el.description.value,
      notes: el.notes.value, view: el.view.value,
    }}, { busy: { control: el.save, working: 'Saving…' } });
    clearRegionalProjectDraft(project);
    renderRegionalProjectStudio();
    setRegionalProjectStatus('Working map saved.');
  } catch (error) { setRegionalProjectStatus(error.message, true); }
}

async function finishRegionalRoute() {
  const project = activeRegionalProject();
  if (!project || state.regionalRouteDraft.length < 2) return;
  const title = await requestTextInput({
    title: 'Name this regional route',
    description: 'Its points remain in parent-world coordinates and can be dragged later.',
    initial: 'New regional route', confirmLabel: 'Save route',
  });
  if (!title) return;
  try {
    await regionalProjectCommand({ action: 'save_route', project_id: project.id, route: {
      id: `route_${Date.now().toString(36)}`, title,
      coordinates: state.regionalRouteDraft, player_visible: true,
    }}, { busy: { control: regionalProjectElements().routeFinish, working: 'Saving…' } });
    clearRegionalRouteDraft(project);
    setRegionalProjectTool('inspect');
    setRegionalProjectStatus('Regional route saved. Drag its gold handles to refine it.');
  } catch (error) { setRegionalProjectStatus(error.message, true); }
}

async function editRegionalPin(pin, control = null) {
  const project = activeRegionalProject();
  const title = await requestTextInput({
    title: 'Edit local pin', description: 'Rename this working-map location.',
    initial: pin.title, confirmLabel: 'Continue',
  });
  if (!title) return;
  const summary = await requestTextInput({
    title: title, description: 'Add the local information an author or player should see.',
    initial: pin.summary || '', confirmLabel: 'Save pin', multiline: true,
  });
  if (summary === null) return;
  await regionalProjectCommand({ action: 'save_pin', project_id: project.id,
    pin: { ...pin, title, summary } }, { busy: { control, working: 'Saving…' } });
}

async function editRegionalRoute(route, control = null) {
  const project = activeRegionalProject();
  const title = await requestTextInput({
    title: 'Edit regional route', description: 'Rename this authored path.',
    initial: route.title, confirmLabel: 'Continue',
  });
  if (!title) return;
  const notes = await requestTextInput({
    title: title, description: 'Record hazards, ownership or travel context.',
    initial: route.notes || '', confirmLabel: 'Save route', multiline: true,
  });
  if (notes === null) return;
  await regionalProjectCommand({ action: 'save_route', project_id: project.id,
    route: { ...route, title, notes } }, { busy: { control, working: 'Saving…' } });
}

function setupRegionalProjects() {
  if (initialized) return controller;
  initialized = true;
  composeProjectLibrary();
  composeProjectSections();
  composeProjectConnections();
  const el = regionalProjectElements();
  listen(el.editor, 'input', saveRegionalProjectDraft);
  listen(el.editor, 'change', saveRegionalProjectDraft);
  listen(document.getElementById('region-project-back'), 'click', async () => {
    const parent = parentRegionalProject();
    if (!parent) { switchTab('studio'); return; }
    try { await regionalProjectCommand({ action: 'activate', project_id: parent.id }, { busy: { region: el.editor } }); }
    catch (error) { setRegionalProjectStatus(error.message, true); }
  });
  listen(el.select, 'change', async () => {
    // A select cannot carry a spinner; the editor it is about to refill dims.
    try { await regionalProjectCommand({ action: 'activate', project_id: el.select.value }, { busy: { region: el.editor } }); }
    catch (error) { setRegionalProjectStatus(error.message, true); }
  });
  listen(el.save, 'click', saveRegionalProject);
  listen(el.refine, 'click', refineRegionalProject);
  listen(el.refineClear, 'click', async () => {
    const project = activeRegionalProject();
    if (!project) return;
    try {
      await regionalProjectCommand({ action: 'clear_refinement', project_id: project.id },
        { busy: { control: el.refineClear, working: 'Clearing…' } });
      setRegionalProjectStatus('This working map is drawn from the world’s own cells again.');
    } catch (error) { setRegionalProjectStatus(error.message, true); }
  });
  listen(el.sculptUndo, 'click', () => sendRegionalSculpt({ action: 'undo_sculpt' }, el.sculptUndo));
  listen(el.sculptClear, 'click', async () => {
    const project = activeRegionalProject();
    const count = project?.refined_edits?.length || 0;
    if (!count || !await requestConfirmation({
      eyebrow: 'Working map',
      title: count === 1 ? t('Clear the 1 sculpted stroke?') : t('Clear the {count} sculpted strokes?', { count }),
      description: 'The refined ground goes back to what the refinement makes of the world. The world is not changed.',
      confirmLabel: 'Clear sculpting',
    })) return;
    await sendRegionalSculpt({ action: 'clear_sculpt' }, el.sculptClear);
  });
  listen(el.sculptBrush, 'change', () => renderRegionalSculpt(activeRegionalProject()));
  listen(document.getElementById('region-sculpt-height-mode'), 'change', () => renderRegionalSculpt(activeRegionalProject()));
  listen(document.defaultView, 'atlas:preferences-changed', () => renderRegionalSculpt(activeRegionalProject()));
  listen(document.defaultView, 'atlas:interface-language-changed', () => renderRegionalSculpt(activeRegionalProject(), true));
  listen(el.view, 'change', () => {
    const project = activeRegionalProject();
    if (project) { renderRegionalProjectMap(project); renderRegionalArtChoices(); }
  });
  listen(el.refresh, 'click', async () => {
    const project = activeRegionalProject();
    if (!project) return;
    try {
      await regionalProjectCommand({ action: 'refresh_inherited_features', project_id: project.id },
        { busy: { control: el.refresh, working: 'Refreshing…' } });
      setRegionalProjectStatus('Parent-world feature links refreshed.');
    } catch (error) { setRegionalProjectStatus(error.message, true); }
  });
  listen(el.remove, 'click', async () => {
    const project = activeRegionalProject();
    if (!project) return;
    if (!await requestConfirmation({
      title: t('Delete the “{name}” working map?', { name: project.title }),
      description: 'The parent world is not changed. Hotspots drawn on this map go with it. Any maps nested inside it stay saved and can be opened from Working maps.',
      confirmLabel: 'Delete working map',
    })) return;
    try {
      await regionalProjectCommand({ action: 'delete', project_id: project.id },
        { busy: { control: el.remove, working: 'Deleting…' } });
      clearRegionalProjectDraft(project);
      clearRegionalRouteDraft(project);
    }
    catch (error) { setRegionalProjectStatus(error.message, true); }
  });
  document.querySelectorAll('[data-region-project-tool]').forEach(button =>
    listen(button, 'click', () => {
      setRegionalProjectTool(button.dataset.regionProjectTool);
      // Compact controls follow the map. Bring the canvas back into view
      // when a tool is chosen, so the next click can act on visible ground.
      if (document.defaultView?.matchMedia?.('(max-width: 760px)')?.matches) {
        el.map?.scrollIntoView?.({block: 'center'});
      }
    }));
  listen(document.getElementById('region-route-cancel'), 'click', () => {
    const count = state.regionalRouteDraft.length;
    clearRegionalRouteDraft();
    setRegionalProjectTool('inspect');
    if (count) {
      setRegionalProjectStatus(
        t('Discarded the unsaved {count}-point regional route draft.', { count }));
    }
  });
  listen(el.routeFinish, 'click', finishRegionalRoute);

  listen(el.overlay, 'pointerdown', async event => {
    const project = activeRegionalProject();
    if (!project) return;
    // The next point of a hotspot outline, before any other tool reads the click.
    if (regionalHotspotDrawing(project)) {
      const [lon, lat] = regionalProjectCoordinate(event, project, el.overlay);
      hotspots().placeAt(lat, lon, { map: project.id, host: el.hotspotEditor });
      return;
    }
    const handle = event.target.closest('[data-regional-route]');
    if (handle) {
      const route = project.routes.find(row => row.id === handle.dataset.regionalRoute);
      const index = Number(handle.dataset.routeIndex);
      if (route && Number.isInteger(index) && route.coordinates[index]) {
        event.preventDefault();
        el.overlay.setPointerCapture?.(event.pointerId);
        state.regionalRouteDrag = { pointerId: event.pointerId, route, index };
      }
      return;
    }
    if (state.activeRegionalProjectTool === 'inspect') {
      const spot = event.target.closest('[data-regional-hotspot]');
      if (spot) {
        regionalHotspotPress = {
          id: spot.dataset.regionalHotspot, x: event.clientX, y: event.clientY, dragged: false,
        };
        return;
      }
      const parentFeature = event.target.closest('[data-regional-parent-feature]');
      if (parentFeature) {
        switchTab('studio');
        openLoreFeature(parentFeature.dataset.regionalParentFeature);
      }
      return;
    }
    if (state.activeRegionalProjectTool === 'sculpt') {
      if (!freshRefinement(project)) return;
      // Press and drag paints one stroke; it is sent when the press ends.
      event.preventDefault();
      const point = regionalProjectCoordinate(event, project, el.overlay);
      if (event.altKey && ['raise', 'lower'].includes(el.sculptBrush.value)) {
        const world = state.activeWorldId;
        try {
          const response = await fetch(`/api/worlds/${encodeURIComponent(world)}/refined-sculpt-height`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ project_id: project.id, lon: point[0], lat: point[1] }),
          });
          const data = await response.json();
          if (world !== state.activeWorldId || activeRegionalProject()?.id !== project.id) return;
          if (!response.ok || !Number.isFinite(data.height_m)) throw new Error();
          const mode = document.getElementById('region-sculpt-height-mode');
          if (mode.value === 'relative') mode.value = 'set';
          globalThis.AtlasSculptPreview.measureInput(document.getElementById('region-sculpt-target'),
            'length-m', Math.round(data.height_m * 100) / 100, -12000, 12000);
          renderRegionalSculpt(project);
          setRegionalProjectStatus(t('Target height {height}', {
            height: globalThis.AtlasUnits.format('length-m', data.height_m) }));
        } catch (_) {
          if (world === state.activeWorldId && activeRegionalProject()?.id === project.id) {
            setRegionalProjectStatus(t('The ground under the brush could not be read.'), true);
          }
        }
        return;
      }
      el.overlay.setPointerCapture?.(event.pointerId);
      state.regionalSculptStroke = { pointerId: event.pointerId, project: project.id,
        brush: sculptBrush(), path: [point] };
      renderRegionalProjectMap(project);
      return;
    }
    const coordinate = regionalProjectCoordinate(event, project, el.overlay);
    if (state.activeRegionalProjectTool === 'county') {
      await openCountyLens(project, coordinate[0], coordinate[1]);
      return;
    }
    if (state.activeRegionalProjectTool === 'hotspot') {
      setRegionalProjectTool('inspect');
      await hotspots()?.placeAt(coordinate[1], coordinate[0], { map: project.id, host: el.hotspotEditor });
      el.hotspotEditor?.scrollIntoView?.({ block: 'nearest' });
      return;
    }
    if (state.activeRegionalProjectTool === 'route') {
      state.regionalRouteDraft.push(coordinate);
      saveRegionalRouteDraft();
      updateRegionalRouteDraftControls();
      renderRegionalProjectMap(project);
      return;
    }
    if (state.activeRegionalProjectTool === 'pin') {
      const title = await requestTextInput({
        title: 'Add local pin', description: 'Name this place in the working map.',
        initial: 'New place', confirmLabel: 'Add pin',
      });
      if (!title) return;
      try {
        // The click was on the map; the pin list it lands in is what dims.
        await regionalProjectCommand({ action: 'save_pin', project_id: project.id, pin: {
          id: `pin_${Date.now().toString(36)}`, title,
          lon: coordinate[0], lat: coordinate[1], player_visible: true,
        }}, { busy: { region: el.pins } });
        setRegionalProjectTool('inspect');
      } catch (error) { setRegionalProjectStatus(error.message, true); }
    }
  });
  listen(el.overlay, 'pointermove', event => {
    if (regionalHotspotPress && !regionalHotspotPress.dragged
        && Math.hypot(event.clientX - regionalHotspotPress.x, event.clientY - regionalHotspotPress.y) >= 4) {
      regionalHotspotPress.dragged = true;
    }
    const stroke = state.regionalSculptStroke;
    if (stroke && stroke.pointerId === event.pointerId) {
      const project = activeRegionalProject();
      if (!project) return;
      const next = regionalProjectCoordinate(event, project, el.overlay);
      const last = stroke.path[stroke.path.length - 1];
      // A point every quarter brush width on the ground, at most.
      const degree = degreeKm(next[1]);
      const km = Math.hypot((next[1] - last[1]) * degree.north, (next[0] - last[0]) * degree.east);
      if (km >= stroke.brush.radius_km / 4 && stroke.path.length < 400) {
        stroke.path.push(next);
        renderRegionalProjectMap(project);
      }
      return;
    }
    const drag = state.regionalRouteDrag;
    const project = activeRegionalProject();
    if (!drag || !project || drag.pointerId !== event.pointerId) return;
    drag.route.coordinates[drag.index] = regionalProjectCoordinate(event, project, el.overlay);
    renderRegionalProjectMap(project);
  });
  const finishDrag = async event => {
    const stroke = state.regionalSculptStroke;
    if (stroke && stroke.pointerId === event.pointerId) {
      state.regionalSculptStroke = null;
      if (event.type === 'pointercancel') { renderRegionalProjectMap(); return; }
      await sendRegionalSculpt({ action: 'sculpt', edit: { ...stroke.brush, path: stroke.path } });
      return;
    }
    const drag = state.regionalRouteDrag;
    const project = activeRegionalProject();
    if (!drag || !project || drag.pointerId !== event.pointerId) return;
    state.regionalRouteDrag = null;
    try {
      setRegionalProjectStatus('Saving the route geometry…');
      await regionalProjectCommand({ action: 'save_route', project_id: project.id, route: drag.route });
      setRegionalProjectStatus('Regional route geometry updated.');
    } catch (error) { setRegionalProjectStatus(error.message, true); }
  };
  listen(el.overlay, 'pointerup', finishDrag);
  listen(el.overlay, 'pointercancel', finishDrag);
  listen(el.overlay, 'click', event => {
    if (state.activeRegionalProjectTool !== 'inspect') return;
    const spot = regionalHotspotFromEvent(event);
    if (!spot || regionalHotspotPress?.dragged) return;
    selectRegionalHotspot(spot.dataset.regionalHotspot);
  });
  listen(el.overlay, 'dblclick', event => {
    if (state.activeRegionalProjectTool !== 'inspect') return;
    const spot = regionalHotspotFromEvent(event);
    if (!spot || regionalHotspotPress?.dragged) return;
    event.preventDefault();
    openRegionalHotspot(spot.dataset.regionalHotspot);
  });
  listen(el.overlay, 'keydown', event => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    if (state.activeRegionalProjectTool !== 'inspect') return;
    const spot = regionalHotspotFromEvent(event);
    if (!spot) return;
    event.preventDefault();
    openRegionalHotspot(spot.dataset.regionalHotspot);
  });

  listen(el.hotspots, 'click', event => {
    const target = event.target.closest('[data-regional-hotspot-show]');
    if (target) hotspots()?.show(target.dataset.regionalHotspotShow, el.hotspotEditor);
  });
  listen(el.inherited, 'click', async event => {
    const dismiss = event.target.closest('[data-regional-dismiss-changes]');
    const project = activeRegionalProject();
    if (dismiss && project) {
      try {
        await regionalProjectCommand({ action: 'dismiss_rebuild_changes', project_id: project.id },
          { busy: { control: dismiss, working: 'Dismissing…' } });
      } catch (error) { setRegionalProjectStatus(error.message, true); }
      return;
    }
    const target = event.target.closest('[data-regional-open-parent]');
    if (!target) return;
    switchTab('studio');
    openLoreFeature(target.dataset.regionalOpenParent);
  });
  listen(el.pins, 'click', async event => {
    const project = activeRegionalProject();
    const edit = event.target.closest('[data-regional-edit-pin]');
    const remove = event.target.closest('[data-regional-delete-pin]');
    if (edit) {
      const pin = project?.pins.find(row => row.id === edit.dataset.regionalEditPin);
      if (pin) await editRegionalPin(pin, edit);
    }
    const symbol = event.target.closest('[data-regional-style-pin]');
    const icons = globalThis.AtlasPinIcons;
    if (symbol && project && icons) {
      const pin = project.pins?.find(row => row.id === symbol.dataset.regionalStylePin);
      if (!pin) return;
      // The pin's symbol and colour, chosen from the shared set (web/pin-icons.js).
      const picker = document.createElement('div');
      picker.className = 'pin-style-form';
      picker.innerHTML = icons.pickerMarkup('regional-pin-icon', pin.icon || '', pin.colour || '');
      if (!await requestConfirmation({
        eyebrow: 'Working map', title: t('Pin symbol for {name}', { name: pin.title }),
        description: t('The symbol and colour this pin is drawn with on the map.'),
        confirmLabel: 'Save pin', content: picker, wide: true,
      })) return;
      const chosen = icons.readPicker(picker, 'regional-pin-icon');
      await regionalProjectCommand({ action: 'save_pin', project_id: project.id,
        pin: { ...pin, icon: chosen.icon, colour: chosen.colour || pin.colour } },
      { busy: { control: symbol } });
    }
    if (remove && project) {
      const pin = project.pins?.find(row => row.id === remove.dataset.regionalDeletePin);
      if (!await requestConfirmation({
        eyebrow: 'Working map',
        title: pin?.title ? t('Delete the pin “{name}”?', { name: pin.title }) : t('Delete the pin?'),
        description: 'It leaves this working map.',
        confirmLabel: 'Delete pin',
      })) return;
      await regionalProjectCommand({ action: 'delete_pin', project_id: project.id, pin_id: remove.dataset.regionalDeletePin },
        { busy: { control: remove } });
    }
  });
  listen(el.routes, 'click', async event => {
    const project = activeRegionalProject();
    const edit = event.target.closest('[data-regional-edit-route]');
    const remove = event.target.closest('[data-regional-delete-route]');
    if (edit) {
      const route = project?.routes.find(row => row.id === edit.dataset.regionalEditRoute);
      if (route) await editRegionalRoute(route, edit);
    }
    if (remove && project) {
      const route = project.routes?.find(row => row.id === remove.dataset.regionalDeleteRoute);
      if (!await requestConfirmation({
        eyebrow: 'Working map',
        title: route?.title ? t('Delete the route “{name}”?', { name: route.title }) : t('Delete the route?'),
        description: 'It leaves this working map.',
        confirmLabel: 'Delete route',
      })) return;
      await regionalProjectCommand({ action: 'delete_route', project_id: project.id, route_id: remove.dataset.regionalDeleteRoute },
        { busy: { control: remove } });
    }
  });
  listen(el.pins, 'change', async event => {
    const project = activeRegionalProject();
    const toggle = event.target.closest('[data-regional-pin-visible]');
    const pin = project?.pins?.find(row => row.id === toggle?.dataset.regionalPinVisible);
    if (pin) await regionalProjectCommand({ action: 'save_pin', project_id: project.id,
      pin: { ...pin, player_visible: toggle.checked } },
    { busy: { region: toggle.closest('div'), notice: false } });
  });
  listen(el.routes, 'change', async event => {
    const project = activeRegionalProject();
    const toggle = event.target.closest('[data-regional-route-visible]');
    const route = project?.routes.find(row => row.id === toggle?.dataset.regionalRouteVisible);
    if (route) await regionalProjectCommand({ action: 'save_route', project_id: project.id,
      route: { ...route, player_visible: toggle.checked } },
    { busy: { region: toggle.closest('div'), notice: false } });
  });
  return controller;
}

// ==========================================================================

    let workingMapsDialog = null;

    function workingMapsPicker() {
      if (workingMapsDialog) return workingMapsDialog;
      const dialog = document.createElement('dialog');
      dialog.id = 'map-working-maps';
      dialog.className = 'map-working-maps';
      dialog.setAttribute('aria-labelledby', 'map-working-maps-title');
      dialog.innerHTML = `
        <div class="modal-head">
          <h2 id="map-working-maps-title"></h2>
          <button type="button" class="icon-btn modal-close" data-working-maps-close>×</button>
        </div>
        <div class="modal-body map-working-maps-results" aria-live="polite"></div>
        <button type="button" class="btn btn-ghost" data-working-maps-all></button>`;
      const close = dialog.querySelector('[data-working-maps-close]');
      const all = dialog.querySelector('[data-working-maps-all]');
      listen(close, 'click', () => dialog.close());
      listen(all, 'click', async () => {
        dialog.close();
        await switchTab('region-project', { refresh: true });
        const library = document.getElementById('region-project-library');
        if (library) {
          library.open = true;
          library.scrollIntoView?.({ block: 'nearest' });
        }
      });
      document.body.appendChild(dialog);
      listen(document, 'cartovox:own-map', () => dialog.close());
      workingMapsDialog = { dialog, title: dialog.querySelector('h2'), close, all,
        results: dialog.querySelector('.map-working-maps-results') };
      return workingMapsDialog;
    }

    async function showWorkingMaps(maps) {
      const { dialog, title, close, results, all } = workingMapsPicker();
      const world = state.activeWorldId;
      const subject = maps.subjectKey();
      const viewport = document.getElementById('continent-canvas').getBoundingClientRect();
      const kmPerPixel = maps.kmPerPixel() || 1;
      title.textContent = t('Working maps in this view');
      close.setAttribute('aria-label', t('Close'));
      all.textContent = t('All working maps');
      results.textContent = t('Reading parent-linked working maps…');
      if (!dialog.open) dialog.showModal();
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(world)}/regional-projects`);
        if (!response.ok) throw Error();
        const data = await response.json();
        if (!dialog.open || state.activeWorldId !== world || maps.subjectKey() !== subject) return;
        const near = (data.projects || []).filter(({ center, radius_km }) => {
          const point = center && maps.screenAt(center.lat, center.lon);
          if (!point) return false;
          const reach = radius_km / kmPerPixel;
          return point.x + reach >= viewport.left && point.x - reach <= viewport.right
            && point.y + reach >= viewport.top && point.y - reach <= viewport.bottom;
        });
        results.replaceChildren();
        if (!near.length) results.textContent = t('No saved working maps overlap this view.');
        for (const project of near) {
          const item = document.createElement('button');
          item.textContent = project.title;
          item.className = 'btn btn-ghost';
          item.type = 'button';
          item.addEventListener('click', async () => {
            try {
              await regionalProjectCommand({ action: 'activate', project_id: project.id },
                { busy: { control: item, working: 'Opening…' } });
              if (dialog.open && world === state.activeWorldId && maps.subjectKey() === subject) {
                dialog.close();
                switchTab('region-project');
              }
            } catch (_error) {
              if (dialog.open) results.textContent = t('Could not open the working map.');
            }
          });
          results.appendChild(item);
        }
      } catch (_error) {
        if (dialog.open) results.textContent = t('Could not load working maps');
      }
    }

    function dispose() {
      while (ownedListeners.length) {
        const listener = ownedListeners.pop();
        listener.target.removeEventListener?.(
          listener.type, listener.handler, listener.options);
      }
      workingMapsDialog?.dialog.remove();
      workingMapsDialog = null;
      state.regionalRouteDrag = null;
      state.regionalSculptStroke = null;
      dataEpoch += 1;
      sceneReadEpoch += 1;
      sceneContextKey = '';
      artPicker = null; artPickerSignature = '';
      document.getElementById?.('region-project-art-cards')?.replaceChildren?.();
      document.getElementById?.('region-project-library')?.remove?.();
      document.getElementById?.('region-project-breadcrumbs')?.remove?.();
      initialized = false;
    }

    const controller = Object.freeze({
      init: setupRegionalProjects,
      render: renderRegionalProjectStudio,
      renderMap: () => {
        if (!document.getElementById?.('tab-region-project')) return;
        renderRegionalProjectMap();
        renderRegionalHotspotList();
        updateRegionalRouteDraftControls();
      },
      dispose,
      active: activeRegionalProject,
      load: loadRegionalProjects,
      showInView: showWorkingMaps,
      createFromLens: createRegionalProjectFromLens,
      createAt: createRegionalProjectAt,
      openRegion: openRegionChildMap,
      elements: regionalProjectElements,
      command: regionalProjectCommand,
      point: regionalProjectPoint,
      coordinate: regionalProjectCoordinate,
      routeMarkup: regionalProjectRouteMarkup,
      validRouteDraft: validRegionalRouteDraft,
      saveRouteDraft: saveRegionalRouteDraft,
      restoreRouteDraft: restoreRegionalRouteDraft,
      clearRouteDraft: clearRegionalRouteDraft,
      saveProjectDraft: saveRegionalProjectDraft,
      restoreProjectDraft: restoreRegionalProjectDraft,
      clearProjectDraft: clearRegionalProjectDraft,
    });
    return controller;
  }

  return { create, projectTree };
}));
