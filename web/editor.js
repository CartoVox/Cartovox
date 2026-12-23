/**
 * CartoVox — Map Editor & Story-Seeding Controller
 */

// app.js loads after this controller. Resolve its deliberately small
// compatibility surface at interaction time, once both scripts are ready.
// What "Keep through every rebuild" is offered for: a generated settlement,
// road, river valley or lake basin (a sea lane follows the sea).
function keepableFeature(feature) {
  return Boolean(feature && (feature.actions || []).includes('keep')
    && ((feature.domain === 'civilization' && feature.type === 'settlement')
      || (feature.domain === 'settlement' && feature.type === 'road')
      || (feature.domain === 'hydrology' && ['river', 'lake'].includes(feature.type))));
}

function keepButtonText(feature) {
  return feature?.type === 'road' ? editorText('Keep on its line')
    : feature?.type === 'river' ? editorText('Keep its valley')
    : feature?.type === 'lake' ? editorText('Keep its basin') : editorText('Keep in place');
}

function lakeFillLabel(operation) {
  if (operation?.domain === 'hydrology' && operation.feature_type === 'lake' && operation.action === 'fill') {
    return editorText('Fill lake to {level}', { level: editorDisplayUnit('length-m', operation.level_m, 2) });
  }
  return '';
}

/* The stamp's blends in the Edits list (world/sculpt_stamp.py); its shapes'
   names are web/sculpt-preview.js STAMP_SHAPE_INFO's. */
const STAMP_BLEND_NAMES = Object.freeze({
  add: 'Add', raise: 'Raise to', lower: 'Lower to', replace: 'Replace',
  max: 'Max (raise only)', min: 'Min (cut only)',
});
/* How many of the impact history's craters the Crater tool offers. */
const CRATER_HISTORY_ROWS = 30;
/* Describe a region: the phrases its reading understands, each with what it
   does, offered as chips under the answer. */
const REGION_BRIEF_PHRASES = Object.freeze([
  ['a walled stone city', 'Built ground that no river runs over.'],
  ['a desert', 'Dries the region.'],
  ['white gypsum sand', 'Says what the ground is made of.'],
  ['black volcanic sand', 'Says what the ground is made of.'],
  ['hills', 'Adds modest relief.'],
  ['a deep lake', 'Digs a basin whose water the climate settles.'],
  ['delta', 'Makes low, marshy ground.'],
  ['mountains', 'Raises the ground.'],
  ['a built island 6 m', 'Makes a paved stone platform behind a sea wall.'],
  ['a great wall', 'Draws a wall round the region, or along a long shape.'],
  ['amethyst deposit', 'Pins a deposit you place at the centre, on land.'],
  ['metal-rich mountains', 'Raises the ground and places rich metal deposits inside it.'],
  ['do not change this', 'Keeps the ground as it is.'],
]);
/* The Region place offers the same chips. One list: a second copy drifts. */
globalThis.AtlasRegionBriefPhrases = REGION_BRIEF_PHRASES;

function editorAppBridge() {
  return window.AtlasEditorBridge || {};
}

function editorDisplayUnit(kind, value, digits = 0, options = {}) {
  return window.AtlasUnits?.format(kind, value, { ...options, digits }) || '—';
}

// A figure as the reader's language writes it (web/formatting.js): an
// English interface keeps the device's own, as toLocaleString() wrote it.
function editorDeviceNumber(value, options) {
  return (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
}

function editorEscapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[char]);
}

/* Show that a wait the author started is working (spinner and clock on the
   button, dimmed answer region, a held notice if it runs long); without the
   tracker the work simply runs (shared-helpers.js). */
function editorTrackWork(task, options) {
  return window.AtlasHelpers.trackWork(task, options);
}

/* From 900px the Sculptor is a column docked in the World stage, and Hide
   controls folds it to its rail of tool icons. Whether it was left folded is
   remembered there; below 900px it is a sheet and starts with its controls. */
const SCULPT_FOLDED_KEY = 'cartovox.sculptFolded';
const SCULPT_DOCK_QUERY = '(min-width: 900px)';

function sculptDocks() {
  return Boolean(window.matchMedia?.(SCULPT_DOCK_QUERY)?.matches);
}

/* Direct placement on the map. A click still places the brush exactly as the
   panel describes it; pressing and holding hands the same numbers to the
   pointer, because "how wide is 250 km here" is a question the map answers
   and a slider cannot. */
const GESTURE_MOVE_PX = 4;      // a click is not a drag until it travels
const GESTURE_HOLD_MS = 180;    // ...or is held still for this long
const GESTURE_METRES_PER_PX = 10;
const ISLAND_HANDLE_PX = 14;   // a press this near the Move island handle turns it
const SELECT_REACH_PX = 12;     // a Select click reaches a marker this far away
// The pointer's readout sets its facts at most this many characters to a
// line, the lines this far apart.
const GESTURE_READOUT_LINE_CHARS = 40;
const GESTURE_READOUT_LINE_EM = 1.3;
// A rebuild review measures the pending batch before anything starts: it says
// it is still working after REVIEW_NOTICE_AFTER_S and gives up after this.
const REVIEW_TIMEOUT_MS = 180000;
// The live terrain sharpens this long after the map stops moving, as the
// base map's tiles do (map-detail.js scheduleAuto).
const LIVE_DETAIL_SETTLE_MS = 180;
// The finest shape a world's ground holds, in its own cells: a drawn shape
// is laid on the simulation grid, and the rebuild works on that grid.
// Narrower than this many cells across, a shape comes back as a rounded
// blob; with its corners standing out less than this many cells beyond its
// side midpoints, its sides round off (docs/scientific-evidence/
// sculpt-shape-limit-2026-10-23).
const GROUND_MIN_ACROSS_CELLS = 3.5;
const GROUND_MIN_CORNER_CELLS = 1;
const REVIEW_NOTICE_AFTER_S = 8;
const GESTURE_FINISH_PX = 13;   // clicking the last peak again ends the trail
// A built island drawn freehand: a corner every few pixels of the outline,
// and no more than a kept area holds (world/terrain_protection.py).
const OUTLINE_STEP_PX = 8;
const OUTLINE_MAX_CORNERS = 120;
// The Road tool: an end joins a town by the rebuild's own rule
// (AtlasSculptLandmarks.roadJoin), and a road holds as many points as a
// blank-canvas road (world/drawn_rivers.py).
const ROAD_MAX_POINTS = 500;
// A route's kind: the Kind select's railway lines are railways, its Sea lane
// a sea lane, the rest roads (world/route_kinds.py).
// A wall (the Wall tool, world/walls.py) is drawn and kept as a route is,
// but it is not one: it joins no town and nothing travels it.
// A canal (world/canals.py) and a dam (world/dams.py) are drawn with the Road
// tool's Waterworks kinds and kept as a drawn road is: a canal is sea to the
// lanes, a dam holds back a reservoir behind it.
const ROUTE_TYPES = Object.freeze(['road', 'sea_lane', 'railway', 'river_service', 'wall', 'canal', 'dam']);
const WATERWORKS = Object.freeze(['canal', 'dam']);
const ROUTE_KIND_LABELS = Object.freeze({
  royal: 'Royal road', trunk: 'Trunk road', spur: 'Road', cart: 'Cart road',
  pass: 'Pass road', causeway: 'Causeway', track: 'Track', footpath: 'Footpath',
  old: 'Old road', mainline: 'Main line', branch: 'Branch line', sea_lane: 'Sea lane',
  river_service: 'River service',
  great_wall: 'Great wall', sea_wall: 'Sea wall', earthwork: 'Earthwork',
  canal: 'Canal', dam: 'Dam',
});
const RIVER_SERVICE_REASONS = Object.freeze({
  same_landing: 'Choose two different towns.',
  unknown_landing: 'Click a town that stands on a navigable river.',
  origin_not_on_navigable_river: 'That town is not on a navigable river.',
  destination_not_on_navigable_river: 'That town is not on a navigable river.',
  no_connected_navigable_path: 'No navigable river joins those towns.',
  wrong_flow_direction: 'Boats on this service do not run that way.',
  invalid_direction: 'Choose both ways, downstream only, or upstream only.',
});
const RAIL_KINDS = Object.freeze(['mainline', 'branch']);
const WALL_KINDS = Object.freeze(['great_wall', 'sea_wall', 'earthwork']);
/** The feature type a Kind select value draws. */
function routeTypeOf(kind) {
  return kind === 'sea_lane' ? 'sea_lane' : kind === 'river_service' ? 'river_service'
    : RAIL_KINDS.includes(kind) ? 'railway'
    : WALL_KINDS.includes(kind) ? 'wall' : WATERWORKS.includes(kind) ? kind : 'road';
}
/** What a route is called in the editor's words: "sea lane", "railway", "road", "wall". */
function routeNoun(type) {
  return type === 'sea_lane' ? 'sea lane' : type === 'river_service' ? 'river service'
    : type === 'railway' ? 'railway'
    : type === 'wall' ? 'wall' : WATERWORKS.includes(type) ? type : 'road';
}
const ROAD_SNAP_CATEGORIES = Object.freeze(['capitals', 'settlements', 'ports', 'drawn_cities']);

/* One key per tool, matching the Draw canvas where the two share a tool
   (1 land, 2 sea, 3 raise, 4 lower, 5 smooth, 6 flatten, 7 valley, M range). */
const SCULPT_TOOL_KEYS = Object.freeze({
  v: 'view', q: 'select',
  1: 'paint-land', 2: 'paint-sea', 3: 'raise', 4: 'lower', 5: 'smooth',
  6: 'flatten', 7: 'river', h: 'mountains', r: 'roughen', t: 'terrace',
  c: 'coast', p: 'mountain', i: 'land', m: 'ridge',
  k: 'cliff', e: 'weather',
  f: 'forest', x: 'clearing', j: 'biome',
  // R is Roughen here, so a road is W, for way.
  w: 'road',
  // G for the gullies water cuts, O for the shore; U is the map's rivers
  // key, and River carve sends a river down its line.
  g: 'erode', o: 'smooth-coast', u: 'river-carve',
});

// Saved brushes (editor.js saveBrushPreset): kept for every world.
const BRUSH_PRESETS_KEY = 'cartovox.sculptBrushPresets.v1';
// The edits Mirror reflects (editor.js mirroredRecord): strokes, peaks,
// ridges, plateaus, basins, ranges, drawn islands and kept areas.
const MIRRORED_MODES = Object.freeze(['stroke', 'delta', 'plateau', 'basin', 'range',
  'island', 'protect']);
const BRUSH_PRESET_LIMIT = 12;

class MapEditor {
  constructor() {
    this._unsavedSculpt = new Map();
    globalThis.CartoVoxClose?.watch('sculpt', () =>
      this._unsavedSculpt.size && 'Terrain edits in Sculpt', () => {
      for (const [key, text] of this._unsavedSculpt) {
        localStorage.setItem(key, text);
        this._unsavedSculpt.delete(key);
      }
    });
    this._initialized = false;
    this._disposed = false;
    this._lifecycleEpoch = 0;
    this._listeners = [];
    this._transientListeners = new Map();
    this._timers = new Set();
    this._frames = new Set();
    this._requests = new Set();
    this.activeTool = 'view';
    this.brushRadiusKm = 250;
    this.brushHeightMode = 'relative';
    this.brushIntensityM = 1800;
    this.brushBearingDeg = 45;
    this.brushStrength = 0.8;
    this.brushAspect = 1;
    this.brushIrregularity = 0.35;
    this.brushRoughness = 0.45;
    /* The brush every paint tool shares, and what each tool remembers of
       its own: a Raise brush at 400 m and a Peak at 1,800 m are both sane,
       and switching between them must not carry one into the other. */
    this.brushHardness = 0.35;
    this.brushTargetM = 0;
    this.brushTargetAuto = true;
    this.brushStepM = 300;
    this.terraceStepM = 300;
    this.terraceSoftness = 0.2;
    this.brushScaleKm = 0;
    // Preserve's soft edge: 0 keeps a hard edge.
    this.brushBlendKm = 0;
    this.brushAffect = 'all';
    this.brushKeepCoast = false;
    // Overwrite: Paint land, Paint sea and Add island replace the ground
    // instead of building on it (world/sculpt_stroke.OVERWRITE_TOOLS,
    // world/crisp_coasts.overwrites). The active tool's; each tool keeps
    // its own (rememberTool), and every one starts off.
    this.brushOverwrite = false;
    this.brushCliffFlip = false;   // a cliff raises its right-hand side
    this.brushPressure = 'strength';
    // Mirror: each finished stroke painted again, reflected across the
    // equator or a meridian, kept with it as one undo step.
    this.brushMirror = 'off';
    // Steady hand (Photoshop's stroke smoothing): the share of the way the
    // painted point stays behind the pointer at each sample; 0 is off.
    this.brushSteady = 0;
    this.mirrorMeridian = 0;
    // How a brush is drawn: freehand, a straight line, or a filled polygon.
    this.strokeShape = 'freehand';
    this.toolMemory = {};
    this.gesture = null;
    this.archipelagoLastId = null;
    this._archipelagoFrame = 0;
    this.live = null;
    // What the pending edits change, drawn crisp over the map (sculpt-changes.js).
    this.changes = null;
    this.liveView = 'terrain';
    this.regionTerrain = new Map();
    // Erode strokes' changes as the server measured them (measureStroke).
    this.strokeMeasures = new Map();
    /* Realms traced with the Realm tool: saved on the world's realm roster,
       founded by a rebuild that starts at the peoples. */
    this.drawnRealms = [];
    this.realmAwaitingCapital = null;
    this.spaceHeld = false;
    /* River lines (sculpt-river-lines.js): the one shown, the last build's
       report on each, and the check of the line being drawn. */
    this.selectedRiverLineId = null;
    this.riverLineOutcomes = new Map();
    this._riverLineOutcomeRevision = null;
    this.riverSourceOutcomes = new Map();
    this.riverSourceField = null;
    this._riverSourceFieldRevision = null;
    this.worldRivers = [];
    this._worldRiversRevision = null;
    // What the last build made of each canal and dam (studio_routes waterworks).
    this.waterworks = new Map();
    this._waterworksRevision = null;
    this._riverLineCheckSequence = 0;
    this._riverLineCheckTimer = null;
    this.altHeld = false;
    this.eyedropperArmed = false;
    this._cursorFrame = 0;
    this._gestureHoldTimer = null;
    this._suppressMapClick = 0;
    this._pointerClient = null;
    this.pendingEdits = {
      elevation_nudges: [],
      feature_removals: [],
      custom_pois: [],
      region_briefs: []
    };
    this.history = [];
    this.redoStack = [];
    this.currentWorldId = null;
    this.guidedRepair = null;
    this.isMouseDown = false;
    this.pointerCoordinate = null;
    this.selectedOperationIndex = null;
    this.hoverOperationIndex = null;
    this.featureCandidates = [];
    this.selectedFeature = null;
    this.featureSelectionCell = null;
    this.featureSelectionGrid = null;
    this.selectedFeatureOverlay = null;
    this._featureSelectionSequence = 0;
    this._featureTerrainSequence = 0;
    this._featureClassSequence = 0;
    this._featureCivilizationSequence = 0;
    this.featureTerrainPending = false;
    this.featureClassPending = false;
    this.featureCivilizationPending = false;
    this.relocatingFeature = null;
    // The staged edit whose server picture is shown (its id, not the picture:
    // the picture goes when the edit does), and the pictures by edit id.
    this.featureActionId = null;
    this.featurePreviewOverlays = new Map();
    // The town a marker drag selected, and the move it staged.
    this.dragSelection = null;
    // The Landmarks overlay as the Sculptor's targets (sculpt-landmarks.js):
    // the marker under the pointer, and a settlement being dragged.
    this.landmarkHover = null;
    this.markerDrag = null;
    this.settlementFitPixels = null;
    this._feedbackTimer = null;
    this.appliedEdits = [];
    this.appliedBaseline = [];
    this.appliedOverrideTemplate = {};
    this.appliedRevision = 'legacy';
    // Story pins saved since the last rebuild: in the world's saved edits,
    // not in its maps until the next rebuild (world/override.py).
    this.unbuiltStoryPins = new Set();
    this.selectedAppliedEditId = null;
    this._savedAppliedDraft = null;
    this._savedAppliedRevision = null;
    // The applied revision the kept undo steps were taken against, kept
    // even when no applied draft is (an applied change undone again).
    this._savedHistoryRevision = null;
    this._appliedLoaded = false;
    this.previewVisible = true;
    this.previewMode = 'result';
    this.previewApplying = false;
    this.cumulativePreview = null;
    this.previewStatus = 'idle';
    this._previewSequence = 0;
    this._previewTimer = null;
    this._previewAbort = null;

    this.init();
  }

  init() {
    if (this._initialized) return this;
    this._initialized = true;
    this._disposed = false;
    if (!this.live && window.AtlasSculptLive) {
      const epoch = this._lifecycleEpoch;
      this.live = new window.AtlasSculptLive.LiveSculpt({
        canvas: document.getElementById('sculpt-live-canvas'),
        detailCanvas: document.getElementById('sculpt-live-detail'),
        fetch: (...args) => this.request(...args),
        onChange: state => { if (this.isCurrent(epoch)) this.liveChanged(state); },
        onPaint: () => { if (this.isCurrent(epoch)) this.changes?.sync(); },
      });
    }
    if (!this.changes && window.AtlasSculptChanges) {
      this.changes = new window.AtlasSculptChanges.SculptChanges({ editor: this });
    }
    this.bindEvents();
    this.workspace = window.AtlasSculptWorkspace?.mount();
    this.refreshUnitLabels();
    this.updateToolControls();
    return this;
  }

  isCurrent(epoch) {
    return !this._disposed && epoch === this._lifecycleEpoch;
  }

  listen(target, type, callback, options, transientKey = null) {
    // Mounted controls live until dispose. Rebuilt review/feedback controls
    // replace a named owner so detached targets do not accumulate here.
    if (transientKey) this.releaseTransientListener(transientKey);
    if (!target || this._disposed) return;
    const epoch = this._lifecycleEpoch;
    const listener = event => {
      if (this.isCurrent(epoch)) return callback(event);
    };
    target.addEventListener(type, listener, options);
    const remove = () => target.removeEventListener(type, listener, options);
    if (transientKey) (this._transientListeners ||= new Map()).set(transientKey, remove);
    else (this._listeners ||= []).push(remove);
  }

  releaseTransientListener(key) {
    this._transientListeners?.get(key)?.();
    this._transientListeners?.delete(key);
  }

  later(callback, delay) {
    if (this._disposed) return null;
    const epoch = this._lifecycleEpoch;
    const timer = setTimeout(() => {
      this._timers.delete(timer);
      if (this.isCurrent(epoch)) callback();
    }, delay);
    (this._timers ||= new Set()).add(timer);
    return timer;
  }

  nextFrame(callback) {
    if (this._disposed) return 0;
    const epoch = this._lifecycleEpoch;
    const frame = window.requestAnimationFrame(time => {
      this._frames.delete(frame);
      if (this.isCurrent(epoch)) callback(time);
    });
    (this._frames ||= new Set()).add(frame);
    return frame;
  }

  cancelLater(timer) {
    clearTimeout(timer);
    this._timers?.delete(timer);
  }

  async request(url, options = {}) {
    // Cancellation owns the browser request and its continuation. A save or
    // rebuild already accepted by the server remains a server operation.
    const epoch = this._lifecycleEpoch;
    const cancelled = () => new DOMException('The Sculptor was closed', 'AbortError');
    if (this._disposed) throw cancelled();
    const controller = new AbortController();
    const abort = () => controller.abort();
    if (options.signal?.aborted) abort();
    else options.signal?.addEventListener('abort', abort, { once: true });
    (this._requests ||= new Set()).add(controller);
    const finish = () => {
      options.signal?.removeEventListener('abort', abort);
      this._requests.delete(controller);
    };
    try {
      const response = await fetch(url, { ...options, signal: controller.signal });
      if (!this.isCurrent(epoch)) throw cancelled();
      // A fetch can finish before disposal while its body is still loading.
      // Check both boundaries, even when a transport ignores cancellation.
      for (const method of ['json', 'arrayBuffer']) {
        if (!response[method]) continue;
        const read = response[method].bind(response);
        response[method] = async (...args) => {
          try {
            const body = await read(...args);
            if (!this.isCurrent(epoch)) throw cancelled();
            return body;
          } finally { finish(); }
        };
      }
      return response;
    } catch (error) {
      finish();
      throw error;
    }
  }

  dispose() {
    if (this._disposed) return this;
    this._disposed = true;
    this._initialized = false;
    this._lifecycleEpoch += 1;
    for (const remove of this._listeners.splice(0)) remove();
    for (const remove of this._transientListeners.values()) remove();
    this._transientListeners.clear();
    for (const timer of this._timers) clearTimeout(timer);
    for (const frame of this._frames) window.cancelAnimationFrame(frame);
    this._timers.clear();
    this._frames.clear();
    for (const controller of this._requests) controller.abort();
    this._requests.clear();
    this._previewAbort?.abort();
    this._previewAbort = null;
    this.workspace?.dispose?.();
    if (this._capturedPointer) {
      const { target, id } = this._capturedPointer;
      try { target?.releasePointerCapture?.(id); } catch (_) { /* already released */ }
      this._capturedPointer = null;
    }
    if (this.live?.frame) window.cancelAnimationFrame(this.live.frame);
    this.live?.unload();
    this.live = null;
    this.changes?.dispose();
    this.changes = null;
    // Cancel the unfinished pointer gesture, retaining all staged edits and
    // history. Disposing must never turn half a stroke into a saved edit.
    this.gesture = null;
    this._heightPickPress = null;
    this.markerDrag = null;
    this.isMouseDown = false;
    this.spaceHeld = false;
    this.altHeld = false;
    this._cursorFrame = 0;
    this._landmarkFrame = 0;
    this._reviewInFlight = false;
    this.featureTerrainPending = false;
    this.featureClassPending = false;
    this.featureCivilizationPending = false;
    this.previewApplying = false;
    this._liveHeld = false;
    if (this.previewStatus === 'loading') this.previewStatus = 'idle';
    this._previewTimer = this._planTimer = this._feedbackTimer = null;
    this._gestureHoldTimer = null;
    return this;
  }

  /* Closing the Sculptor puts the brush down.

     It did not before, and that was a trap with no way out: Prepare repair
     arms a terrain brush and opens the Sculptor, the author closes the panel
     from its header — and the brush stays armed with a crosshair over the
     map, so every later click sculpts the world. The one control that
     disarms it, Explore map, is inside the panel that was just closed. */
  standDown() {
    if (this.activeTool === 'view') return false;
    // The Region panel shares this slot. Opening it closes the Sculptor
    // while Describe a region is still the tool that draws the shape.
    if (this.regionPlaceOpen()) return false;
    const view = document.querySelector(
      '#editor-toolbar .editor-tool-btn[data-tool="view"]');
    if (view) {
      // Go through the button so the toolbar's own bookkeeping runs: the
      // active class, the guided-repair association and any half-drawn trail.
      view.click();
      return true;
    }
    this.guidedRepair = null;
    if (this.gesture) this.endGesture();
    this.activeTool = 'view';
    const container = document.getElementById('map-container');
    if (container) container.style.cursor = 'grab';
    this.updateToolControls();
    return true;
  }

  bindEvents() {
    // Every close path — the header button, the summary, a panel manager
    // hiding it — ends in the same attribute change, so listen for that
    // rather than for one of the buttons that causes it.
    const toolbar = document.getElementById('editor-toolbar');
    this.listen(toolbar, 'toggle', () => {
      if (toolbar.open && sculptDocks()) {
        let folded = false;
        try { folded = localStorage.getItem(SCULPT_FOLDED_KEY) === 'true'; }
        catch (_error) { /* without storage it opens with its controls */ }
        toolbar.classList.toggle('is-minimized', folded);
        this.updateToolControls();
      }
      if (!toolbar.open) {
        this.markerDrag = null;
        this.landmarkHover = null;
        this.standDown();
      }
      // Opening the Sculptor starts loading the saved terrain, so the first
      // brush stroke finds it ready rather than waiting on the network.
      else if (this.currentWorldId) this.ensureLive();
      this.layoutLive();
      this.scheduleBrushCursor();
      // The landmarks come with the Sculptor and go when it closes, and so
      // do the pending edits' footprints.
      this.refreshLandmarks();
      this.syncPreviewOverlay();
    });
    this.listen(document.getElementById('editor-show-landmarks'),
      'change', event => this.setLandmarksShown(event.target.checked));
    this.listen(document.getElementById('editor-road-class'), 'change', () => {
      const river = document.getElementById('editor-road-class')?.value === 'river_service';
      if (!river) this._riverLanding = null;
      else if (this.gesture?.phase === 'road' && this.gesture.tool === 'road') this.gesture = null;
      this.syncRiverServiceControls();
      this.refreshImmediatePreview();
    });
    this.listen(document.getElementById('sculpt-landmark-categories'),
      'change', event => {
        const input = event.target.closest?.('[data-sculpt-landmark-category]');
        if (input) this.setLandmarkCategory(
          input.dataset.sculptLandmarkCategory, input.checked);
      });
    this.listen(document.getElementById('sculpt-landmark-kinds'),
      'toggle', () => this.renderLandmarkCategories());
    this.listen(document.getElementById('btn-minimize-sculptor'),
      'click', event => {
        event.preventDefault();
        event.stopPropagation();
        const folded = toolbar?.classList.toggle('is-minimized');
        if (sculptDocks()) {
          try { localStorage.setItem(SCULPT_FOLDED_KEY, String(Boolean(folded))); }
          catch (_error) { /* private browsing: it folds, it just will not last */ }
        }
        this.updateToolControls();
      });

    // Tool buttons
    const toolButtons = document.querySelectorAll(
      '#editor-toolbar .editor-tool-btn[data-tool]');
    toolButtons.forEach(btn => {
      this.listen(btn, 'click', () => {
        // A prepared diagnostic recipe belongs to exactly one deliberate
        // stroke. Choosing a tool manually cancels that association; the
        // recipe itself selects its tool before guidedRepair is populated.
        this.guidedRepair = null;
        // A half-drawn trail belongs to the tool that was drawing it.
        if (this.gesture) this.endGesture();
        document.getElementById('editor-impact-preview')?.classList.remove(
          'guided-repair');
        this.selectTool(btn.dataset.tool);
      });
    });

    // The region's shape says how it is drawn.
    const regionShape = document.getElementById('editor-region-shape');
    const regionHint = () => {
      const hint = document.getElementById('editor-region-hint');
      if (hint) hint.textContent = regionShape?.value === 'polygon'
        ? editorText('Click each corner; click the first again or press Enter to close')
        : regionShape?.value === 'sided'
          ? editorText('Drag out from the centre to size it')
          : editorText('Drag on the map to size it');
    };
    this.listen(regionShape, 'change', () => {
      if (['polygon', 'shape'].includes(this.gesture?.phase)) this.cancelGesture(editorText('Cancelled the region'));
      regionHint();
      this.updateToolControls();
    });
    regionHint();

    // A brush is drawn freehand, as a straight line, or as a filled polygon.
    this.listen(document.getElementById('editor-stroke-shape'), 'change', event => {
      if (['polygon', 'line', 'shape'].includes(this.gesture?.phase)) this.cancelGesture(editorText('Cancelled the shape'));
      this.strokeShape = ['line', 'polygon', 'sided'].includes(event.target.value)
        ? event.target.value : 'freehand';
      this.updateToolControls();
    });
    for (const input of document.querySelectorAll('#sculpt-control-grid [data-coast-lasso]')) {
      this.listen(input, 'input', () => this.coastLassoSettings());
    }

    // An island's shape and whether its coast is the shape exactly
    // (world/crisp_coasts.py).
    this.listen(document.getElementById('editor-island-shape'), 'change', () => {
      if (['polygon', 'shape', 'svg'].includes(this.gesture?.phase)) this.cancelGesture(editorText('Cancelled the shape'));
      this.followIslandShape();
      this.updateToolControls();
      this.refreshImmediatePreview();
    });
    this.listen(document.getElementById('editor-island-crisp'), 'change', () => {
      this.islandCrispChosen = true;
      this.updateToolControls();
      this.refreshImmediatePreview();
    });
    this.listen(document.getElementById('editor-chain-scope'), 'change', () => this.changeChainScope());
    // Archipelago controls: the next stroke (or the last archipelago still
    // waiting in the pending list) changes with them, as the phase-1 record
    // is the same one the rebuild replays.
    this.listen(document.getElementById('editor-archipelago-look'), 'change', () => {
      this.applyArchipelagoLookDefaults();
      this.archipelagoControlsChanged();
    });
    for (const id of ['editor-archipelago-count', 'editor-archipelago-density',
      'editor-archipelago-min', 'editor-archipelago-max',
      'editor-archipelago-spacing', 'editor-archipelago-shelf',
      'editor-archipelago-seed']) {
      this.listen(document.getElementById(id), 'input', () => {
        this.archipelagoControlsChanged(id);
      });
    }
    for (const id of ['editor-archipelago-follow', 'editor-archipelago-seed']) {
      this.listen(document.getElementById(id), 'change', () => this.archipelagoControlsChanged());
    }
    this.listen(document.getElementById('editor-archipelago-reroll'), 'click', () => {
      const input = document.getElementById('editor-archipelago-seed');
      if (input) input.value = String(1 + Math.floor(Math.random() * 2147483646));
      this.archipelagoControlsChanged();
    });
    // Islands from an SVG drawing: the file is read once, here.
    this.listen(document.getElementById('editor-island-svg-file'), 'change', event => {
      const file = event.target.files?.[0];
      if (file) this.readSvgIslands(file);
      event.target.value = '';
    });
    this.listen(document.getElementById('editor-island-svg-choose'), 'click', () => {
      document.getElementById('editor-island-svg-file')?.click();
    });

    // A polygon dragged out from its centre: how many sides, and whether
    // they are all the same length.
    const sides = document.getElementById('editor-polygon-sides');
    this.listen(sides, 'change', () => {
      sides.value = String(this.polygonSides());
      this.updateToolControls();
    });
    this.listen(document.getElementById('editor-polygon-equilateral'),
      'change', () => this.updateToolControls());

    // A crater's kind, a caldera's depth and the kept lake.
    const craterDepth = document.getElementById('editor-crater-depth');
    const craterChanged = () => {
      const output = document.getElementById('editor-crater-depth-value');
      if (output && craterDepth) output.textContent = `${Math.round(Number(craterDepth.value))}%`;
      this.updateToolControls();
      this.refreshImmediatePreview();
    };
    ['editor-crater-kind', 'editor-crater-keep-lake'].forEach(id =>
      this.listen(document.getElementById(id), 'change', craterChanged));
    this.listen(craterDepth, 'input', craterChanged);
    // A crater of the world's impact history, stamped where it struck.
    this.listen(document.getElementById('editor-crater-history'), 'change',
      () => this.updateCraterHistorySelection());
    this.listen(document.getElementById('editor-crater-history-stamp'), 'click',
      () => this.stampHistoryCrater());
    this.listen(document.getElementById('editor-biome-kind'), 'change', () => {
      this.updateToolControls();
      this.refreshImmediatePreview();
    });
    this.listen(document.getElementById('editor-biome-rename'), 'click',
      () => this.renameBiome());
    this.listen(document.getElementById('editor-lake-basin'), 'change', event => {
      const survey = this.lakeSurvey;
      if (!survey) return;
      survey.selected = survey.basins.find(row => String(row.id) === event.target.value);
      survey.level = survey.selected?.max_m;
      survey.status = '';
      this.renderLakeSuggestions();
      this.refreshImmediatePreview();
    });
    this.listen(document.getElementById('editor-lake-level'), 'input', event => {
      const survey = this.lakeSurvey;
      if (!survey?.selected) return;
      const factor = window.AtlasUnits.convert('length-m', 1);
      const level = event.target.valueAsNumber;
      survey.level = level >= survey.selected.max_m * factor ? survey.selected.max_m : level / factor;
      document.getElementById('editor-lake-fill').disabled =
        !(survey.level > survey.selected.floor_m);
    });
    this.listen(document.getElementById('editor-lake-fill'), 'click', () => this.stageLakeFill());
    for (const event of ['atlas:preferences-changed', 'atlas:interface-language-changed']) {
      this.listen(window, event, () => {
        if (this.activeTool === 'lake-suggestions') this.renderLakeSuggestions();
      });
    }
    // A heightmap stamp's shape, blend, turn and image (world/sculpt_stamp.py).
    this.renderStampShapes();
    this.listen(window, 'atlas:interface-language-changed', () => this.renderStampShapes());
    const stampTurn = document.getElementById('editor-stamp-turn');
    const stampChanged = () => {
      this.setStampTurnDeg(stampTurn?.value);
      this.updateToolControls();
      this.refreshImmediatePreview();
    };
    // A landform chosen brings the Height into its usual range; the World
    // map's Size stays the author's, its cells being too coarse for most
    // landforms' true size.
    this.listen(document.getElementById('editor-stamp-shape'), 'change', event => {
      const usual = window.AtlasSculptPreview?.stampUsualSettings?.(
        event.target.value, this.brushIntensityM, this.brushRadiusKm, false);
      if (usual) this.setBrushIntensityM(usual.heightM, { quiet: true });
      stampChanged();
    });
    ['editor-stamp-blend', 'editor-stamp-invert'].forEach(id =>
      this.listen(document.getElementById(id), 'change', stampChanged));
    this.listen(stampTurn, 'input', stampChanged);
    const landformChanged = () => {
      this.setLandformTurnDeg(document.getElementById('editor-landform-turn')?.value);
      this.renderLandformNote();
      this.renderLandformReadouts();
      this.updateToolControls();
      this.refreshImmediatePreview();
    };
    ['editor-landform', 'editor-landform-blend', 'editor-island-outline'].forEach(id =>
      this.listen(document.getElementById(id), 'change', landformChanged));
    ['editor-landform-turn', 'editor-landform-opacity', 'editor-landform-jitter',
      'editor-island-scale'].forEach(id =>
      this.listen(document.getElementById(id), 'input', landformChanged));
    this.listen(window, 'atlas:interface-language-changed', () => this.fillLandformLists());
    globalThis.AtlasLandformLibraryReady?.then(() => {
      if (this._disposed) return;
      this.fillLandformLists();
    });
    this.listen(document.getElementById('editor-stamp-image-choose'), 'click', () => {
      document.getElementById('editor-stamp-image-file')?.click();
    });
    this.listen(document.getElementById('editor-stamp-image-file'), 'change', event => {
      const file = event.target.files?.[0];
      if (file) this.readStampImage(file);
      event.target.value = '';
    });

    // Brush Sliders. Each one is a view of the same brush the map gesture
    // drives, so a dragged footprint and a dragged slider cannot disagree.
    this.listen(document.getElementById('editor-radius-slider'),
      'input', event => this.setBrushRadiusKm(
        this.sliderValue(event.target), { fromSlider: true }));

    this.listen(document.getElementById('editor-intensity-slider'),
      'input', event => this.setBrushIntensityM(
        this.sliderValue(event.target), { fromSlider: true }));

    this.listen(document.getElementById('editor-hardness-slider'),
      'input', event => this.setBrushHardness(event.target.value));
    this.listen(document.getElementById('editor-step-slider'),
      'input', event => this.setBrushStepM(event.target.value));
    this.listen(document.getElementById('editor-terrace-step'), 'change', event => {
      if (event.target.value) {
        this.terraceStepM = window.AtlasSculptPreview.terraceStepMetres(event.target.value);
      }
      this.renderTerraceSettings();
    });
    this.listen(document.getElementById('editor-terrace-softness'), 'input', event => {
      this.terraceSoftness = Number(event.target.value) / 100;
      this.renderTerraceSettings();
    });
    this.listen(document.getElementById('btn-sculpt-terrace-pass'), 'click',
      () => this.stageTerracePass());
    this.listen(document.getElementById('editor-blend-slider'),
      'input', event => this.setBrushBlendKm(this.sliderValue(event.target), { fromSlider: true }));
    this.listen(document.getElementById('editor-scale-slider'),
      'input', event => this.setBrushScaleKm(
        this.sliderValue(event.target), { fromSlider: true }));
    const sculpt = window.AtlasSculptPreview;
    this.listen(document.getElementById('editor-target-input'),
      'change', event => this.setBrushTargetM(sculpt?.readMeasure
        ? sculpt.readMeasure(event.target, this.brushTargetM) : Number(event.target.value), { manual: true }));
    const heightMode = document.getElementById('editor-height-mode');
    // Like every other control here, the height tools are optional: a page
    // without them (or without the sculpt preview script) still opens.
    const localizeModes = () => {
      if (!heightMode || !sculpt?.heightModeOptions) return;
      heightMode.innerHTML = sculpt.heightModeOptions(editorText);
      heightMode.value = this.brushHeightMode;
    };
    localizeModes();
    this.listen(heightMode, 'change', () => {
      this.brushHeightMode = heightMode.value;
      this.updateToolControls();
      this.brushChanged();
    });
    this.levelPalette ||= sculpt?.createLevelPalette?.(document.getElementById('editor-sculpt-levels'), {
      t: editorText, worldId: () => this.currentWorldId, target: () => this.brushTargetM,
      choose: height => this.setBrushTargetM(height, { manual: true }),
      say: message => this.flashProblem(message),
    });
    this.listen(window, 'atlas:interface-language-changed', () => {
      localizeModes();
      this.refreshUnitLabels();
    });
    this.listen(document.getElementById('editor-settlement-fit'),
      'change', () => this.refreshSettlementFit());
    this.listen(document.getElementById('editor-realm-found'),
      'click', () => this.foundDrawnRealms());
    this.listen(document.getElementById('editor-realm-list'), 'click', event => {
      const button = event.target?.closest?.('[data-remove-realm]');
      if (button) this.removeDrawnRealm(button.dataset.removeRealm);
    });
    // Overlays drawn in degrees follow a turned sheet (overlay-projection.js).
    this.listen(document, 'cartovox:map-turned', () => this.placePreviewOverlay());
    // A zoom or pan that comes to rest sharpens the live terrain for where
    // the map now is (app-world-maps.js scheduleAutoMapDetail).
    this.listen(document.getElementById('btn-sculpt-refine-here'), 'click', () => this.refineChildMapHere());
    this.listen(document, 'cartovox:map-moved', () => {
      this.fitOverlays();
      if (this.liveVisible()) this.scheduleLiveDetail();
    });
    this.listen(document.getElementById('editor-target-auto'),
      'change', event => {
        this.brushTargetAuto = Boolean(event.target.checked);
        this.rememberTool();
        this.updateToolControls();
      });
    this.listen(document.getElementById('btn-sculpt-eyedropper'),
      'click', () => this.setEyedropper(!this.eyedropperArmed));
    this.listen(document.getElementById('btn-sculpt-level'),
      'click', () => this.levelAllLand());
    document.querySelectorAll('[data-plate-motion-preset]').forEach(button => {
      this.listen(button, 'click', () => this.presetPlateMotion(button.dataset.plateMotionPreset));
    });
    this.listen(document.getElementById('btn-plate-motion-reverse'),
      'click', () => this.reversePlateMotion());
    document.querySelectorAll('[data-mountain-guide-strength]').forEach(button => {
      this.listen(button, 'click', () => this.setMountainGuideStrength(button.dataset.mountainGuideStrength));
    });
    this.listen(document.getElementById('editor-mountain-guide-width'),
      'input', event => this.setMountainGuideWidth(event.target.value));
    this.listen(document.getElementById('editor-mountain-guide-own'),
      'change', event => this.setMountainGuideOwnRanges(event.target.checked));
    this.listen(document.getElementById('btn-mountain-guide-clear'),
      'click', () => this.clearMountainGuide());
    this.listen(document.getElementById('editor-plate-motion-speed'),
      'change', event => this.speedPlateMotion(event.target.value));
    document.querySelectorAll('input[name="sculpt-affect"]').forEach(input => {
      this.listen(input, 'change', () => {
        if (input.checked) this.setBrushAffect(input.value);
      });
    });
    this.listen(document.getElementById('editor-keep-coast'),
      'change', event => {
        this.brushKeepCoast = Boolean(event.target.checked);
        this.brushChanged();
      });
    this.listen(document.getElementById('editor-overwrite'),
      'change', event => this.setBrushOverwrite(event.target.checked));
    this.listen(document.getElementById('editor-cliff-flip'),
      'change', event => {
        this.brushCliffFlip = Boolean(event.target.checked);
        this.brushChanged();
      });
    this.listen(document.getElementById('btn-sculpt-save-brush'),
      'click', () => this.saveBrushPreset());
    this.listen(document.getElementById('sculpt-brush-presets'), 'click', event => {
      const remove = event.target?.closest?.('[data-preset-remove]');
      if (remove) {
        this.removeBrushPreset(Number(remove.dataset.presetRemove));
        return;
      }
      const chip = event.target?.closest?.('[data-preset]');
      if (chip) this.applyBrushPreset(Number(chip.dataset.preset));
    });
    this.listen(document.getElementById('editor-steady-select'), 'change',
      event => this.setBrushSteady(Number(event.target.value)));
    this.listen(document.getElementById('editor-mirror-select'),
      'change', event => this.setBrushMirror(String(event.target.value || 'off')));
    this.listen(document.getElementById('editor-pressure-select'),
      'change', event => {
        this.brushPressure = String(event.target.value || 'strength');
      });
    document.querySelectorAll('[data-sculpt-view]').forEach(button => {
      this.listen(button, 'click', () => this.setLiveView(button.dataset.sculptView));
    });
    this.listen(document.getElementById('btn-sculpt-quick-look'),
      'click', () => this.runQuickLook());
    this.listen(document.getElementById('sculpt-quick-look-result'),
      'click', event => {
        const side = event.target?.closest?.('[data-quick-look-side]');
        if (side) this.showQuickLookSide(side.dataset.quickLookSide);
      });
    this.listen(document.getElementById('sculpt-health-repair'),
      'click', event => {
        const control = event.target?.closest?.('[data-health-repair]');
        if (control) this.healthRepairAction(control.dataset.healthRepair);
      });

    this.listen(document.getElementById('editor-bearing-slider'),
      'input', event => this.setBrushBearingDeg(event.target.value));

    this.listen(document.getElementById('editor-roughness-slider'),
      'input', event => this.setBrushRoughness(event.target.value));

    const aspectSlider = document.getElementById('editor-aspect-slider');
    const aspectVal = document.getElementById('editor-aspect-val');
    if (aspectSlider) {
      this.listen(aspectSlider, 'input', (e) => {
        this.brushAspect = Number(e.target.value);
        if (aspectVal) aspectVal.textContent = `${editorDecimal(this.brushAspect.toFixed(2))}×`;
        this.refreshImmediatePreview();
        this.scheduleCumulativePreview();
      });
    }

    const irregularitySlider = document.getElementById(
      'editor-irregularity-slider');
    const irregularityVal = document.getElementById('editor-irregularity-val');
    if (irregularitySlider) {
      this.listen(irregularitySlider, 'input', (e) => {
        this.brushIrregularity = Number(e.target.value);
        if (irregularityVal) {
          irregularityVal.textContent = `${Math.round(
            this.brushIrregularity * 100)}%`;
        }
        this.refreshImmediatePreview();
        this.scheduleCumulativePreview();
      });
    }

    const strengthSlider = document.getElementById('editor-strength-slider');
    const strengthVal = document.getElementById('editor-strength-val');
    if (strengthSlider) {
      this.listen(strengthSlider, 'input', (e) => {
        this.setBrushStrength(e.target.value);
      });
    }

    this.listen(window, 'atlas:preferences-changed', event => {
      if (event.detail?.preferences?.appearance?.units) this.refreshUnitLabels();
    });

    // Map Click Handler for Sculpting and Pin Dropping
    const img = document.getElementById('active-map-img');
    if (img) {
      // Pointer events, not mouse events: a pen reports its pressure only
      // through these, and a brush that ignores a tablet's pressure is the
      // first thing anyone who paints in Krita notices.
      this.listen(img, 'pointermove', (e) => {
        this.syncAltFromPointer(e);
        // The window handler owns a live gesture or a dragged marker.
        if (this.gesture || this.markerDrag) return;
        // A hand dragging the map is not hovering it. Re-reading the plate
        // and redrawing the preview on every move of a pan cost a restyle
        // each; the first move after the pan finds the hover again. A brush
        // ring still follows the pointer (once a frame) so it is where the
        // next dab will land.
        if (editorAppBridge().state?.isPanning && !this.isBrushTool()) return;
        const point = this.mapCoordinate(e, false);
        this.pointerCoordinate = point;
        this._pointerClient = { x: e.clientX, y: e.clientY };
        if (this.isBrushTool()) {
          this.scheduleBrushCursor();
          return;
        }
        const index = this.operationIndexNearPointer(e, point);
        const landmark = this.landmarkHoverAt(e);
        // With nothing to place under the pointer and no edit or marker
        // near it, before or now, a move changes nothing the preview draws.
        // Redrawing it anyway rewrote two dozen elements on every move,
        // which restyled the page for the next reading of the map's box.
        const unchanged = index === this.hoverOperationIndex
          && !landmark && !this.landmarkHover && !this.operationForActiveTool();
        this.hoverOperationIndex = index;
        this.landmarkHover = landmark;
        if (unchanged) return;
        this.refreshImmediatePreview();
      });
      this.listen(img, 'pointerleave', () => {
        if (this.gesture || this.markerDrag) return;
        this.pointerCoordinate = null;
        this.hoverOperationIndex = null;
        this.landmarkHover = null;
        this.scheduleBrushCursor();
        if (!this.isBrushTool()) this.refreshImmediatePreview();
      });
      // A press on the map belongs to the brush, not to the panning surface.
      this.listen(img, 'pointerdown', e => this.handleMapPointerDown(e));
      this.listen(window, 'pointermove', e => this.handleGestureMove(e));
      this.listen(window, 'pointerup', e => this.handleGestureRelease(e));
      this.listen(window, 'pointercancel', e => this.handleGestureRelease(e));
      this.listen(window, 'keydown', e => {
        this.handleModifierKey(e, true);
        this.handleGestureKey(e);
        this.handleSculptShortcut(e);
        this.handleBrushKey(e);
      });
      this.listen(window, 'keyup', e => this.handleModifierKey(e, false));
      this.listen(window, 'blur', () => {
        this.spaceHeld = false;
        this.altHeld = false;
        this._heightPickPress = null;
        this.scheduleBrushCursor();
      });
      this.listen(img, 'click', (e) => {
        if (this._suppressMapClick && Date.now() < this._suppressMapClick) {
          this._suppressMapClick = 0;
          e.stopImmediatePropagation();
          return;
        }
        this._suppressMapClick = 0;
        if (this.activeTool === 'view') return;
        // A brush owns the map while it is up: the click that ends a dab is
        // not also a request to open the cell inspector underneath it.
        if (this.isBrushTool() || this.isShapeTool()) {
          e.stopImmediatePropagation();
          return;
        }
        if (editorAppBridge().state?.mapWasDragged) return;
        if (this.previewApplying) return;

        // The same rectangle the cell inspector and the lore overlay use:
        // object-fit letterboxing inside the element, then the plate inside
        // the sheet. Reading the raw element box put every sculpted stroke
        // off the place that was clicked.
        const point = this.mapCoordinate(e, true);
        if (!point) return;
        const lon = parseFloat(point.lon.toFixed(2));
        const lat = parseFloat(point.lat.toFixed(2));

        if (this.activeTool === 'select') {
          e.stopImmediatePropagation();
          if (this.relocatingFeature) {
            this.stageSettlementFeatureAction('move', lat, lon);
            return;
          }
          // A drawn marker means the place it names, not whatever else
          // shares its cell.
          const landmark = this.landmarkAt(e);
          if (landmark) {
            this.selectLandmark(landmark);
            return;
          }
          this.selectFeatureAt(lat, lon);
          return;
        }

        if (this.activeTool === 'settlement') {
          this.stageNewSettlement(lat, lon);
          return;
        }

        const operation = this.operationForActiveTool();
        if (operation) {
          e.stopImmediatePropagation();
          this.addTerrainOperation(lat, lon, operation);
        } else if (this.activeTool === 'pin') {
          e.stopImmediatePropagation();
          this.promptStoryPin(lat, lon);
        }
      });
    }

    // Re-simulate Button
    const btnResim = document.getElementById('btn-apply-resimulate');
    if (btnResim) {
      this.listen(btnResim, 'click', () => this.applyAndResimulate());
    }

    // Clear Edits Button
    const btnClear = document.getElementById('btn-clear-edits');
    if (btnClear) {
      this.listen(btnClear, 'click', async () => {
        const lifecycle = this._lifecycleEpoch;
        if (this._disposed) return;
        const pending = (this.pendingEdits.elevation_nudges || []).length
          + (this.pendingEdits.feature_removals || []).length
          + (this.pendingEdits.custom_pois || []).length
          + (this.pendingEdits.region_briefs || []).length;
        const changed = pending + this.appliedChangeCount();
        if (!changed) {
          editorAppBridge().notify?.(
            'empty', 'No terrain draft to discard',
            'Make or remove an author edit before clearing the draft.');
          return;
        }
        const confirmed = await editorAppBridge().requestConfirmation?.({
          eyebrow: editorText('Discard terrain draft'),
          title: changed === 1 ? editorText('Discard 1 unsaved terrain change?')
            : editorText('Discard {count} unsaved terrain changes?', { count: changed }),
          description: editorText('Everything you changed since the last rebuild is put back as it was. The world as last built, and its saved versions, stay as they are.'),
          confirmLabel: editorText('Discard terrain draft'),
        });
        if (!this.isCurrent(lifecycle)) return;
        if (!confirmed) return;
        this.pendingEdits = {
          elevation_nudges: [], feature_removals: [], custom_pois: [],
          region_briefs: [],
        };
        this.appliedEdits = structuredClone(this.appliedBaseline);
        this.selectedAppliedEditId = null;
        this.featureActionId = null;
        this.featurePreviewOverlays.clear();
        this.relocatingFeature = null;
        this.markerDrag = null;
        this.landmarkHover = null;
        this.history = [];
        this.redoStack = [];
        this.clearPersisted();
        this.renderAppliedEdits();
        this.updateEditsBadge();
        // Back to the saved world's picture: the town a drag or a Move
        // picked up is let go with its move, so no selection cross or
        // highlight stays where it stands (a V16.1 tester).
        this.clearFeatureSelection();
        this.refreshLandmarks();
      });
    }

    this.listen(document.getElementById('btn-undo-edit'), 'click', () => this.undo());
    this.listen(document.getElementById('btn-redo-edit'), 'click', () => this.redo());
    // Clear undo history (Settings) takes the steps kept with this world's
    // draft too; the pending edits themselves stay.
    const epoch = this._lifecycleEpoch;
    const stopUndo = window.AtlasPersistentUndo?.store?.().onCleared(detail => {
      if (!this.isCurrent(epoch)) return;
      if (!this.currentWorldId
          || (detail.world && detail.world !== this.currentWorldId)) return;
      this.history = [];
      this.redoStack = [];
      this.persistPending();
      this.updateEditsBadge();
    });
    if (typeof stopUndo === 'function') this._listeners.push(stopUndo);
    // The map belongs to the brush while one is up: a right-drag pans, and
    // must not end in the browser's context menu.
    this.listen(document.getElementById('map-container'),
      'contextmenu', event => {
        if (this.activeTool !== 'view'
            && document.getElementById('editor-toolbar')?.open) {
          event.preventDefault();
        }
      });
    const pendingList = document.getElementById('sculpt-pending-list');
    this.listen(pendingList, 'click', event => {
      const built = event.target.closest('[data-built-action]');
      if (built) {
        this.handleBuiltIslandButton(built);
        return;
      }
      const moved = event.target.closest('[data-island-move-action]');
      if (moved) {
        this.adjustIslandMove({ bucket: moved.dataset.islandMoveBucket, id: moved.dataset.islandMoveId });
        return;
      }
      const remove = event.target.closest('[data-sculpt-remove]');
      if (remove) {
        this.removePendingOperation(
          remove.dataset.sculptBucket || 'elevation_nudges',
          Number(remove.dataset.sculptRemove));
        return;
      }
      const toggle = event.target.closest('[data-sculpt-toggle]');
      if (toggle) {
        this.togglePendingOperation(Number(toggle.dataset.sculptToggle));
        return;
      }
      const button = event.target.closest('[data-sculpt-operation]');
      if (!button) return;
      const index = Number(button.dataset.sculptOperation);
      this.selectedOperationIndex = this.selectedOperationIndex === index
        ? null : index;
      this.renderPendingList();
      this.syncLiveCompare();
      this.renderPreviewSummary();
      this.refreshImmediatePreview();
    });
    this.listen(pendingList, 'mouseover', event => {
      const button = event.target.closest('[data-sculpt-operation]');
      if (!button) return;
      this.hoverOperationIndex = Number(button.dataset.sculptOperation);
      this.refreshImmediatePreview();
    });
    this.listen(pendingList, 'mouseleave', () => {
      this.hoverOperationIndex = null;
      this.refreshImmediatePreview();
    });
    /* The selected feature is a shared object panel (object-panel.js):
       its close, or Escape inside it, lets go of the feature, and focus
       goes back to where it came from, else to the Select tool. */
    const featurePanel = document.getElementById('feature-selection-panel');
    if (featurePanel && window.AtlasObjectPanel) {
      this.featurePanel = window.AtlasObjectPanel.bind(featurePanel, {
        close: document.getElementById('feature-selection-clear'),
        name: document.getElementById('feature-selection-name'),
        onClose: () => this.clearFeatureSelection(),
        returnFocus: () => document.querySelector('#editor-toolbar [data-tool="select"]'),
      });
      this._listeners.push(() => this.featurePanel?.dispose());
    }
    this.listen(document.getElementById('feature-selection-choices'),
      'click', event => {
        const button = event.target.closest('[data-feature-target]');
        if (!button) return;
        this.chooseFeature(String(button.dataset.featureTarget || ''));
      });
    this.listen(document.getElementById('feature-selection-remove'),
      'click', () => this.removeSelectedFeature());
    /* Every generated realm at once is Realms & settlements' "Clear
       generated realms" (realms-control.js), asked from the realm itself. */
    this.listen(document.getElementById('feature-selection-clear-realms'),
      'click', async () => {
        const lifecycle = this._lifecycleEpoch;
        if (this._disposed) return;
        const started = await window.AtlasEditorBridge?.realms?.clear();
        if (!this.isCurrent(lifecycle)) return;
        if (started) this.flashFeedback(editorText('{label}: the peoples are rebuilt, the terrain stays as it is', { label: started.label }));
        this.renderFeatureSelection();
      });
    for (const action of ['raise', 'lower', 'smooth']) {
      this.listen(document.getElementById(`feature-selection-${action}`),
        'click', () => this.stageTerrainFeatureAction(action));
    }
    for (const action of ['expand', 'shrink']) {
      this.listen(document.getElementById(`feature-selection-${action}`),
        'click', () => this.stageBiomeFeatureAction(action));
    }
    this.listen(document.getElementById('feature-selection-reroute'),
      'click', () => (this.selectedFeature?.drawn
        ? this.redrawDrawnRoad(this.selectedFeature)
        : this.stageRouteFeatureAction('reroute')));
    this.listen(document.getElementById('feature-selection-move'),
      'click', () => this.beginSettlementRelocation());
    this.listen(document.getElementById('feature-selection-keep'),
      'click', () => this.stageKeepFeatureAction());
    this.listen(document.getElementById('feature-selection-rename'),
      'click', () => this.renameSelectedFeature());
    this.listen(document.getElementById('feature-selection-players'),
      'change', event => this.setStoryPinPlayers(event.target.checked));
    this.listen(document.getElementById('feature-selection-pin-symbol'),
      'click', () => this.chooseStoryPinSymbol());
    // A proposed site on the landmarks overlay, kept as a story pin
    // (web/world-exploration.js).
    this.listen(document, 'cartovox:keep-as-story-pin', event => this.keepSiteAsStoryPin(event.detail));
    this.listen(document.getElementById('feature-selection-nature-actions'),
      'change', event => {
        if (event.target.name !== 'feature-selection-nature') return;
        this.setStoryPinMagic(event.target.value === 'magic');
      });
    this.listen(document.getElementById('applied-edits-list'),
      'click', event => {
        const built = event.target.closest('[data-built-action]');
        if (built) {
          this.handleBuiltIslandButton(built);
          return;
        }
        const moved = event.target.closest('[data-island-move-action]');
        if (moved) {
          this.adjustIslandMove({ bucket: moved.dataset.islandMoveBucket, id: moved.dataset.islandMoveId });
          return;
        }
        const button = event.target.closest('[data-applied-action]');
        if (!button) return;
        const id = String(button.dataset.appliedId || '');
        if (button.dataset.appliedAction === 'select') {
          this.selectAppliedEdit(id);
        } else if (button.dataset.appliedAction === 'toggle') {
          this.toggleAppliedEdit(id);
        } else if (button.dataset.appliedAction === 'remove') {
          this.removeAppliedEdit(id);
        }
      });
    this.listen(document.getElementById('editor-river-line-list'), 'click', event => {
      const button = event.target.closest('[data-river-action]');
      const id = button?.closest('[data-river-line]')?.dataset.riverLine;
      if (!id) return;
      if (button.dataset.riverAction === 'edit') this.editRiverLine(id);
      else if (button.dataset.riverAction === 'delete') this.deleteRiverLine(id);
      else {
        this.selectedRiverLineId = this.selectedRiverLineId === id ? null : id;
        this.renderRiverLines();
        this.refreshImmediatePreview();
      }
    });
    // Replace the old course: the stretch that would go dry is drawn dashed
    // while it is ticked.
    this.listen(document.getElementById('editor-river-line-replace'), 'change', () => {
      this.renderRiverLineHint();
      this.refreshImmediatePreview();
    });
    // Draw a river line, add a branch, or take one away: a line being drawn
    // is dropped when the action changes.
    for (const id of ['river-meander', 'river-valley-width', 'river-cut-depth']) {
      this.listen(document.getElementById(id), 'input', () => this.renderRiverDimensions());
    }
    this.listen(document.getElementById('river-draw-valley'), 'change', () => this.renderRiverLineMode());
    this.listen(document.getElementById('river-meander'), 'change', () => {
      if (this.gesture?.source) this.suggestRiverAt(this.gesture.source);
    });
    this.listen(document.getElementById('river-route-parent'), 'change', () => {
      if (this.gesture?.source) this.suggestRiverAt(this.gesture.source);
    });
    this.listen(document.getElementById('river-route-options'), 'change', event => {
      this.previewRiverRoute(Number(event.target.value));
    });
    this.listen(document.getElementById('river-route-stage'), 'click', () => this.finishRiverLine());
    this.listen(document.getElementById('river-spline-select'), 'change', event => {
      const rank = Number(event.target.value);
      if (Number.isFinite(rank) && rank > 0) this.pickRiverByRank(rank);
    });
    this.listen(document.getElementById('river-spline-prev'), 'click', () => {
      if (this.gesture?.spline) this.selectSplineNode((this.gesture.activeIndex ?? 0) - 1);
    });
    this.listen(document.getElementById('river-spline-next'), 'click', () => {
      if (this.gesture?.spline) this.selectSplineNode((this.gesture.activeIndex ?? 0) + 1);
    });
    this.listen(document.getElementById('river-spline-add-bend'), 'click', () => this.addSplineBend());
    this.listen(document.getElementById('river-spline-remove-node'), 'click', () => this.removeSplineNode());
    this.listen(document.getElementById('river-spline-smooth'), 'click', () => this.smoothSpline());
    this.listen(document.getElementById('river-spline-stretch'), 'change', event => {
      if (this.gesture?.spline) {
        this.gesture.stretch = Boolean(event.target.checked);
        this.renderRiverSplineControls();
        this.refreshImmediatePreview();
      }
    });
    this.listen(document.getElementById('river-spline-undo'), 'click', () => this.undoSplineStep());
    this.listen(document.getElementById('river-spline-apply'), 'click', () => this.finishRiverLine());
    this.listen(document.getElementById('river-spline-cancel'), 'click', () => {
      if (this.gesture?.tool === 'river-line') this.cancelGesture(editorText('Cancelled the river line'));
    });
    for (const id of ['river-source-kind', 'river-source-regime']) {
      this.listen(document.getElementById(id), 'change', () => {
        this.renderRiverSourceControls();
        this.retraceActiveRiverSource();
      });
    }
    for (const id of ['river-source-strength', 'river-source-radius']) {
      this.listen(document.getElementById(id), 'input', () => {
        this.renderRiverSourceControls();
        this.retraceActiveRiverSource();
      });
    }
    this.listen(document.getElementById('river-source-show-all'), 'change', () => {
      this.refreshImmediatePreview();
    });
    this.listen(document.getElementById('river-source-place-center'), 'click', () => {
      this.placeRiverSourceAtCenter();
    });
    this.listen(document.getElementById('river-source-commit'), 'click', () => {
      this.commitRiverSource();
    });
    this.listen(document.getElementById('river-source-cancel'), 'click', () => {
      if (this.gesture?.riverSource) this.cancelGesture(editorText('Cancelled the river source'));
    });
    this.listen(window, 'atlas:interface-language-changed', () => {
      if (this.activeTool === 'river-line') {
        this.renderRiverDimensions();
        this.renderRiverChoices();
        this.renderRiverSplineControls();
        this.renderRiverSourceControls();
        this.renderRiverLineHint();
      }
    });
    this.listen(document.getElementById('editor-river-line-mode'), 'change', () => {
      if (this.gesture?.tool === 'river-line') this.endGesture();
      this.riverBranchCheck = null;
      this.renderRiverLineMode();
      this.renderRiverLineHint();
      if (this.reshapingRiver()) this.loadRiverLineOutcomes({ includeRivers: true });
      if (this.placingRiverSource()) this.loadRiverSourceField();
      this.refreshImmediatePreview();
    });
  }

  refreshUnitLabels() {
    this.renderRiverDimensions();
    const intensity = document.getElementById('editor-intensity-val');
    this.renderBrushRadius();
    if (intensity) intensity.textContent = editorDisplayUnit(
      'length-m', this.brushIntensityM, 0);
    const blend = document.getElementById('editor-blend-val');
    if (blend) blend.textContent = this.brushBlendKm
      ? editorDisplayUnit('distance-km', this.brushBlendKm) : editorText('Hard edge');
    const grain = document.getElementById('editor-scale-val');
    if (grain) grain.textContent = this.brushScaleKm
      ? editorDisplayUnit('distance-km', this.brushScaleKm) : editorText('Follows brush');
    if (this.activeTool === 'mountain-guide') this.renderMountainGuidePanel();
    if (this.activeTool === 'move-island') this.renderChainOptions();
    if (this.activeTool === 'archipelago') this.renderArchipelagoControls();
    this.renderTerraceSettings();
    this.renderBrushTarget();
    const svgSize = document.getElementById('editor-island-svg-size');
    if (svgSize) window.AtlasSculptPreview?.measureInput(svgSize, 'distance-km', this.svgIslandAcrossKm(), 1, 20000);
    this.levelPalette?.sync();
    if (this.activeTool === 'coast-lasso') this.coastLassoSettings();
    this.renderPendingList();
    this.renderPreviewSummary();
  }

  /* ----- tools --------------------------------------------------------- */

  isBrushTool(tool = this.activeTool) {
    return Boolean(window.AtlasSculptPreview?.isPaintTool?.(tool));
  }

  isTerrainTool(tool = this.activeTool) {
    const kind = window.AtlasSculptPreview?.toolKind?.(tool);
    return kind === 'paint' || kind === 'shape' || kind === 'path'
      || kind === 'region' || kind === 'world' || kind === 'move' || kind === 'lasso'
      || kind === 'archipelago';
  }

  coastLassoSettings() {
    return window.AtlasSculptPreview?.coastLassoSettings(
      document.getElementById('sculpt-control-grid'));
  }

  /** One record that levels every piece of land to a plain
      (world/flat_land.py); edits after it build on the plain. */
  levelAllLand() {
    const height = Math.max(20, Math.min(3000, Math.round(Number(this.brushTargetM) || 200)));
    if (height !== this.brushTargetM) this.setBrushTargetM(height, { quiet: true });
    this.ensureLive();
    this.recordOperation('elevation_nudges', { mode: 'level', target_m: height });
    this.flashFeedback(editorText('Levelled all land to a plain rising to {height} inland — raise your own ranges on it, or Undo',
      { height: editorDisplayUnit('length-m', height, 0) }));
  }

  renderTerraceSettings() {
    const step = document.getElementById('editor-terrace-step');
    if (step) window.AtlasSculptPreview?.terraceStepInput(step, this.terraceStepM, editorText);
    const softness = document.getElementById('editor-terrace-softness');
    if (softness) softness.value = String(Math.round(this.terraceSoftness * 100));
    const value = document.getElementById('editor-terrace-softness-val');
    if (value) value.textContent = `${Math.round(this.terraceSoftness * 100)}%`;
  }

  stageTerracePass() {
    if (!['deterrace', 'reterrace'].includes(this.activeTool)) return;
    if (this.gesture) this.endGesture();
    this.ensureLive();
    const record = this.brushStrokeTemplate(this.activeTool);
    delete record.pressure;
    this.recordOperation('elevation_nudges', { ...record, fill: 'whole' });
  }

  /** Choose a tool: the one place the toolbar, the keys and guided repairs
      all go through, so each of them leaves the same state behind. */
  selectTool(tool) {
    const buttons = [...document.querySelectorAll(
      '#editor-toolbar .editor-tool-btn[data-tool]')];
    if (!buttons.some(button => button.dataset.tool === tool)) return false;
    this.rememberTool();
    if (this.gesture) this.endGesture();
    this.setEyedropper(false);
    buttons.forEach(button => {
      const on = button.dataset.tool === tool;
      button.classList.toggle('active', on);
      button.setAttribute('aria-pressed', String(on));
    });
    this.activeTool = tool;
    if (tool !== 'archipelago') this.archipelagoLastId = null;
    if (tool !== 'move-island' && this.islandMove) {
      this.islandMove = null;
      this.syncLive();
    }
    if (tool !== 'realm' && this.realmAwaitingCapital) this.finishRealmCapital(null);
    // Whose realms the world has heads the Realm tool (realms-control.js).
    // Whose roads it has heads the Road tool.
    if (tool === 'realm' || tool === 'road') window.AtlasEditorBridge?.realms?.render?.();
    if (tool === 'river-line') {
      this.renderRiverLineMode();
      this.renderRiverLines();
      this.renderRiverLineHint();
      this.loadRiverLineOutcomes({ includeRivers: true });
      if (this.placingRiverSource()) this.loadRiverSourceField();
    }
    if (tool === 'lake-suggestions') this.loadLakeSuggestions();
    if (tool === 'plate-motion') this.loadPlateMotions();
    if (tool === 'mountain-guide') this.loadMountainGuide();
    else if (this.plateMotion) this.plateMotion.draft = null;
    this.landmarkHover = null;
    if (tool !== 'view') editorAppBridge().setMapMeasureEnabled?.(false);
    this.recallTool(tool);
    this.updateCursor();
    if (this.isTerrainTool(tool)) this.ensureLive();
    this.updateToolControls();
    this.refreshImmediatePreview();
    this.refreshSettlementFit();
    this.layoutLive();
    this.scheduleBrushCursor();
    document.dispatchEvent(new CustomEvent('cartovox:sculpt-tool', { detail: { tool } }));
    return true;
  }

  /* Each tool keeps its own height, strength and target, so a 400 m Raise
     brush and a 1,800 m Peak never inherit each other's numbers. */
  rememberTool(tool = this.activeTool) {
    if (!tool || tool === 'view' || tool === 'select') return;
    this.toolMemory[tool] = {
      intensity: this.brushIntensityM,
      strength: this.brushStrength,
      hardness: this.brushHardness,
      target: this.brushTargetM,
      targetAuto: this.brushTargetAuto,
      // One tool's Overwrite is not another's: left on after an island it
      // flattened every Paint land stroke after it, and a stroke that
      // rebuilt the area round it rebuilt the whole world.
      overwrite: this.brushOverwrite,
    };
  }

  recallTool(tool) {
    const profile = window.AtlasSculptPreview?.toolProfile(tool) || {};
    const defaults = profile.defaults || {};
    const memory = this.toolMemory[tool] || {};
    const intensity = memory.intensity ?? defaults.intensity;
    const strength = memory.strength ?? defaults.strength;
    const target = memory.target ?? defaults.target;
    if (intensity !== undefined) this.setBrushIntensityM(intensity, { quiet: true });
    if (strength !== undefined) this.setBrushStrength(strength, { quiet: true });
    if (target !== undefined) this.setBrushTargetM(target, { quiet: true });
    // A stamp's edge starts nearly hard, so its shape is not faded away;
    // the other brushes share the Hardness they always have.
    if (defaults.hardness !== undefined) {
      this.setBrushHardness(memory.hardness ?? defaults.hardness);
    }
    // Flatten levels to the Target height unless the author asks for the
    // height where each stroke starts. Defaulting to the start height meant
    // a stroke begun on a range flattened the range to its own height -- a
    // tester's "I flatten a raised area and nothing changes".
    this.brushTargetAuto = tool === 'flatten' ? (memory.targetAuto ?? false) : false;
    const auto = document.getElementById('editor-target-auto');
    if (auto) auto.checked = this.brushTargetAuto;
    this.setBrushOverwrite(memory.overwrite === true, { quiet: true });
  }

  updateCursor() {
    const container = document.getElementById('map-container');
    if (!container) return;
    let cursor = this.activeTool === 'view' ? 'grab'
      : this.activeTool === 'move-island' ? 'move' : 'crosshair';
    if (this.spaceHeld && this.activeTool !== 'view') cursor = 'grab';
    else if (this.eyedropperArmed) cursor = 'copy';
    container.style.cursor = cursor;
    container.classList.toggle('is-sculpt-brush',
      this.isBrushTool() && !this.spaceHeld);
  }

  /** The tool a stroke actually uses: Alt inverts the ones that invert. */
  effectiveBrushTool() {
    const profile = window.AtlasSculptPreview?.toolProfile(this.activeTool);
    return this.altHeld && profile?.invert
      && !(this.hasRelativeHeightTool() && this.brushHeightMode !== 'relative') ? profile.invert : this.activeTool;
  }

  /** How the active brush is drawn. A cliff rises beside a line, so it has
      no filled polygon. */
  brushShape(tool = this.activeTool) {
    if (['polygon', 'sided'].includes(this.strokeShape)
        && (tool === 'cliff' || tool === 'river-carve')) return 'freehand';
    // A built island is a shape: a straight line has no inside to build.
    if (this.strokeShape === 'line' && tool === 'built-island') return 'polygon';
    return this.strokeShape;
  }

  brushState(tool = this.activeTool) {
    const inverted = tool !== this.activeTool;
    const profile = window.AtlasSculptPreview?.toolProfile(tool) || {};
    // An inverted Land brush paints sea: its target is the sea brush's own.
    const target = inverted
      ? (this.toolMemory[tool]?.target ?? profile.defaults?.target ?? this.brushTargetM)
      : this.brushTargetM;
    return {
      radiusKm: this.brushRadiusKm,
      intensityM: this.brushIntensityM,
      strength: this.brushStrength,
      hardness: this.brushHardness,
      targetM: target,
      heightMode: this.hasRelativeHeightTool(tool) ? this.brushHeightMode : 'relative',
      stepM: this.brushStepM,
      terraceStepM: this.terraceStepM,
      terraceSoftness: this.terraceSoftness,
      scaleKm: this.brushScaleKm,
      affect: this.brushAffect,
      keepCoast: this.brushKeepCoast,
      overwrite: this.brushOverwrite,
      // Alt flips a cliff's side for one stroke, as it inverts Raise.
      cliffFlip: this.brushCliffFlip !== Boolean(this.altHeld),
      pressure: this.penSeen ? this.brushPressure : 'none',
      biome: document.getElementById('editor-biome-kind')?.value || 'temperate_forest',
    };
  }

  hasRelativeHeightTool(tool = this.activeTool) {
    return tool === 'raise' || tool === 'lower';
  }

  toolHasTarget(tool = this.activeTool) {
    if (this.hasRelativeHeightTool(tool)) return this.brushHeightMode !== 'relative';
    return Boolean(window.AtlasSculptPreview?.toolProfile(tool)
      ?.controls?.includes('target'));
  }

  notePen() {
    if (this.penSeen) return;
    this.penSeen = true;
    this.updateToolControls();
  }

  updateToolControls() {
    this.syncMirrorChoices();
    this.workspace?.sync(this.activeTool);
    let profile = window.AtlasSculptPreview?.toolProfile(this.activeTool) || {
      name: 'Explore map', controls: [],
      description: 'Pan and inspect without adding terrain edits.',
      instruction: '',
    };
    if (this.activeTool === 'select' && this.relocatingFeature) {
      profile = {
        ...profile,
        name: editorText('Move {name}', { name: this.relocatingFeature.name || editorText('settlement') }),
        controls: [],
        description: 'Relocates the generated settlement before roads and realms are rebuilt.',
        instruction: 'Click a new land location, or use Cancel move below.',
      };
    } else if (this.activeTool === 'select'
        && ['terrain', 'hydrology'].includes(this.selectedFeature?.domain)
        && (this.selectedFeature?.actions || []).includes('reshape')) {
      const water = this.selectedFeature?.domain === 'hydrology';
      profile = {
        ...profile,
        controls: ['intensity', 'strength'],
        description: water
          ? 'Changes elevation beneath the exact saved river or lake footprint before hydrology reruns.'
          : 'Edits the exact saved footprint of the selected island or natural region.',
        instruction: 'Set the change and blend, then choose Raise, Lower, or Smooth below.',
        intensityLabel: 'Change',
      };
    }
    const controls = new Set(profile.controls || []);
    if (this.hasRelativeHeightTool()) {
      controls.add('height-mode');
      if (this.brushHeightMode !== 'relative') {
        controls.delete('intensity');
        controls.add('strength');
        controls.add('target');
      }
    }
    if ((this.hasRelativeHeightTool() || this.activeTool === 'flatten') && controls.has('target')) {
      controls.add('height-palette');
    }
    // A trail states its own direction. The direction control only shapes the
    // single-peak case, so it stops asking once a second peak is down.
    if (profile.path && (this.gesture?.nodes?.length || 0) >= 2) {
      controls.delete('bearing');
    }
    // A pen's pressure is a setting only once a pen has touched the map;
    // until then it is a control that does nothing, which is the kind of
    // control a tester reports as broken.
    if (!this.penSeen) controls.delete('pressure');
    if (profile.kind === 'paint') {
      controls.add('stroke-shape');
      controls.add('mirror');
      controls.add('steady');
      controls.add('presets');
      this.renderBrushPresets();
    }
    // Mirror reflects the shaped edits too: a peak, a range, a plateau, a
    // drawn island, a kept area, a described region. A built island keeps
    // its one name, so it has no mirror.
    if (['shape', 'path', 'region'].includes(profile.kind)) controls.add('mirror');
    if (profile.built) controls.delete('mirror');
    if (this.islandDrawsOutline()) {
      // A drawn outline has no stretch, turn or coast detail of its own.
      ['aspect', 'bearing', 'irregularity'].forEach(name => controls.delete(name));
      if (this.islandShape() === 'sided') controls.add('polygon-sides');
    }
    if (this.activeTool === 'land' && this.islandShape() === 'svg') {
      // A drawing's islands keep the drawing's outlines: no brush shape.
      ['aspect', 'bearing', 'irregularity', 'size'].forEach(name => controls.delete(name));
      controls.add('island-svg');
    }
    if ((profile.kind === 'paint' && this.brushShape() === 'sided')
        || (controls.has('region')
          && document.getElementById('editor-region-shape')?.value === 'sided')) {
      controls.add('polygon-sides');
    }
    const strokeShape = document.getElementById('editor-stroke-shape');
    if (controls.has('terrace-step')) this.renderTerraceSettings();
    if (strokeShape) {
      strokeShape.querySelectorAll('option[value="polygon"], option[value="sided"]')
        .forEach(option => { option.disabled = this.activeTool === 'cliff'; });
      const lineOption = strokeShape.querySelector('option[value="line"]');
      if (lineOption) lineOption.disabled = this.activeTool === 'built-island';
      strokeShape.value = this.brushShape();
      // The gesture line under the tool's name already says how each
      // stroke shape is drawn.
      const hint = document.getElementById('editor-stroke-shape-hint');
      const polygon = ['polygon', 'sided'].includes(this.brushShape());
      if (hint) hint.textContent = this.activeTool === 'built-island'
        ? editorText('Freehand draws round its outline; the edge is a sheer wall either way.')
        : polygon
          ? editorText('New polygons feather inward. Size sets the maximum transition; Hardness narrows it. Saved older polygons keep their hard edge.') : '';
      const sizeLabel = document.getElementById('editor-radius-slider')?.closest('label')?.querySelector('span');
      if (sizeLabel) sizeLabel.title = polygon && this.activeTool !== 'built-island'
        ? editorText('On a polygon, Size is how far in from its edge the change fades in, at most, and the reach of a polygon placed with one click. Drag out from the centre to size the polygon itself.')
        : editorText('Brush radius on the ground. [ and ] resize; Shift-drag on the map resizes too.');
      const hardnessLabel = document.getElementById('editor-hardness-slider')?.closest('label')?.querySelector('span');
      if (hardnessLabel) hardnessLabel.title = polygon
        ? editorText('Softens only inside new polygons: 0% uses the full Size; 100% keeps a thin 5% inner rim. Saved older polygons keep their hard edge.')
        : editorText('0% fades from the centre; 100% is a flat disc with a thin soft rim');
    }
    for (const area of document.querySelectorAll('#editor-toolbar .sculpt-workarea, #editor-toolbar .sculpt-scroll-content')) {
      area.classList.toggle('biome-controls', controls.has('biome'));
    }
    document.querySelectorAll('#sculpt-control-grid [data-sculpt-control]')
      .forEach(control => {
        const names = (control.dataset.sculptControl || '').split(/\s+/);
        control.hidden = !names.some(name => controls.has(name));
      });
    if (controls.has('measured') || controls.has('outline') || controls.has('placed')) {
      this.renderLandformNote();
      this.renderLandformReadouts();
    }
    this.levelPalette?.sync();
    if (this.activeTool === 'move-island') this.renderChainOptions();
    if (controls.has('coast-lasso')) this.coastLassoSettings();
    // A caldera's depth is a share of its summit; the other craters' depths
    // follow their size.
    const craterDepth = document.getElementById('editor-crater-depth-row');
    if (craterDepth) craterDepth.hidden = !controls.has('crater') || this.craterSettings().kind !== 'caldera';
    if (controls.has('crater')) this.loadCraterHistory();
    const imageOption = document.querySelector('#editor-stamp-shape option[value="image"]');
    if (imageOption) imageOption.disabled = !this.stampImage;
    if (controls.has('stamp')) this.renderStampNote();
    const autoTarget = document.getElementById('editor-target-auto')
      ?.closest('.sculpt-inline-check');
    if (autoTarget) autoTarget.hidden = this.activeTool !== 'flatten';
    const targetInput = document.getElementById('editor-target-input');
    if (targetInput) {
      targetInput.disabled = this.activeTool === 'flatten' && this.brushTargetAuto;
    }
    const name = document.getElementById('sculpt-tool-name');
    const description = document.getElementById('sculpt-tool-description');
    const instruction = document.getElementById('sculpt-tool-instruction');
    const intensityLabel = document.getElementById('editor-intensity-label');
    // The tool's name, description and instruction are catalog messages
    // (web/sculpt-preview.js TOOL_PROFILES), said in the reader's language.
    if (name) name.textContent = editorText(profile.name);
    // The tool's buttons already say what it does (their tips); the card
    // names the tool and gives its pointer grammar in one line. The longer
    // description stays in the node for readers that ask for it.
    if (description) {
      description.textContent = editorText(profile.description);
      description.hidden = true;
    }
    if (instruction) instruction.textContent = profile.instruction ? editorText(profile.instruction) : '';
    const minimize = document.getElementById('btn-minimize-sculptor');
    if (minimize) {
      const minimized = document.getElementById('editor-toolbar')?.classList
        .contains('is-minimized');
      const label = minimized ? 'Show controls' : 'Hide controls';
      const words = minimize.querySelector('.sculpt-fold-label') || minimize;
      // Only when it changes: a control committed by this very press (a
      // typed target blurring) lands here between mousedown and mouseup, and
      // WebKit drops the click when the text node it pressed is replaced.
      const text = editorText(label);
      if (words.textContent !== text) words.textContent = text;
      if (words.dataset.i18n !== label) words.dataset.i18n = label;
      minimize.setAttribute('aria-pressed', String(Boolean(minimized)));
      // Folded to the rail at desktop widths the button is an icon, so
      // its tooltip carries the name.
      if (minimized && sculptDocks()) minimize.dataset.tipName = label;
      else delete minimize.dataset.tipName;
    }
    if (intensityLabel) intensityLabel.textContent = editorText(profile.intensityLabel || 'Height');
    // One line that is either the tool's pointer grammar or, mid-gesture,
    // the numbers the pointer is currently stating.
    const hint = document.getElementById('sculpt-gesture-hint');
    if (hint) {
      const narration = this.gestureNarration();
      const shaped = this.isBrushTool() ? ({
        freehand: () => (this.activeTool === 'built-island'
          ? editorText('Drag round the outline · release to close it · Esc cancels') : ''),
        line: () => editorText('Drag a straight line · Shift snaps bearing to 15° · Space-drag pans'),
        polygon: () => editorText('Click each corner · click the first or press Enter to fill it · Shift snaps bearing to 15° · Backspace takes one back'),
        sided: () => (this.polygonEquilateral()
          ? editorText('Drag out from the centre · release to fill it · Shift snaps the angle')
          : editorText('Drag out from the centre · release to fill it · Shift keeps it in proportion')),
      })[this.brushShape()]?.() || '' : '';
      const island = this.islandDrawsOutline() ? ({
        polygon: () => editorText('Click each corner · click the first or press Enter to fill it · Shift snaps bearing to 15° · Backspace takes one back'),
        sided: () => (this.polygonEquilateral()
          ? editorText('Drag out from the centre · release to fill it · Shift snaps the angle')
          : editorText('Drag out from the centre · release to fill it · Shift keeps it in proportion')),
      })[this.islandShape()]() : '';
      const fromSvg = this.activeTool === 'land' && this.islandShape() === 'svg'
        ? (this.svgIslands?.rings?.length
          ? editorText('Click to place the drawing at the size typed above · drag from its centre to size and turn it')
          : editorText('Choose an SVG drawing: every closed shape in it becomes an island'))
        : '';
      hint.textContent = narration || shaped || island || fromSvg
        || window.AtlasSculptPreview?.gestureHint(this.activeTool) || '';
      hint.classList.toggle('is-live', Boolean(narration));
      hint.hidden = !hint.textContent;
    }
    this.renderGroundLimit();
    // One line of how-to, not two: the gesture line when the tool has one,
    // its instruction otherwise. Explore needs neither.
    if (instruction) {
      instruction.hidden = this.activeTool === 'view'
        || Boolean(hint && !hint.hidden) || !instruction.textContent;
    }
    if (!this.settlementFitShown()) {
      document.getElementById('settlement-fit-overlay')?.classList.add('hidden');
    }
    this.syncRiverServiceControls();
    this.updateWorkflow();
  }

  /** One status line in place of the old four-step strip: what is happening
      now, in a sentence. */
  updateWorkflow() {
    const status = document.getElementById('sculpt-status');
    if (!status) return;
    const terrain = (this.pendingEdits.elevation_nudges || []).length;
    const regions = (this.pendingEdits.region_briefs || []).length;
    const profile = window.AtlasSculptPreview?.toolProfile(this.activeTool);
    let text;
    let countOnly = false;
    // Said in the reader's language: the line sat in English under a
    // German Sculptor (screen-size and language pass, Delta V16).
    if (this.live?.loading && this.isTerrainTool()) {
      text = editorText('Loading the saved terrain…');
    } else if (this.live?.error && this.isTerrainTool()) {
      text = editorText('The live terrain is unavailable ({error}); edits still apply.',
        { error: this.live.error.message });
    } else if (this.gesture?.phase === 'paint') {
      const name = window.AtlasSculptPreview?.toolProfile(this.gesture.tool)?.name
        || profile?.name || 'brush';
      const land = (this.isWoodlandTool(this.gesture.tool) || this.isBiomeTool(this.gesture.tool))
        ? this.live?.summary?.()?.stroke_land_km2 : null;
      text = editorText('Painting · {tool}', { tool: editorText(name) })
        + (land !== null && land !== undefined
          ? ` · ${editorText('{area} of land so far', { area: editorDisplayUnit('area-km2', land, 0) })}` : '');
    } else if (terrain + regions) {
      const nudges = this.pendingEdits.elevation_nudges || [];
      const woodland = nudges.filter(op => op.enabled !== false && op.mode === 'stroke'
          && this.isWoodlandTool(op.tool)).length;
      const biomes = nudges.filter(op => op.enabled !== false && op.mode === 'stroke'
          && this.isBiomeTool(op.tool)).length;
      countOnly = !woodland && !biomes;
      const count = terrain + regions === 1 ? editorText('1 pending edit')
        : editorText('{count} pending edits', { count: editorDeviceNumber((terrain + regions)) });
      const biomeNote = editorText('the tint marks the biome you painted');
      text = biomes && !woodland
        ? `${count} — ${biomeNote}`
        : !woodland
          ? count
          : woodland === terrain + regions
            ? `${count} — ${editorText('the hatching marks where you asked for forest (green) or clearing (brown)')}`
            : `${count} — ${editorText('hatching marks painted forest (green) and clearings (brown)')}`;
    } else if (this.unbuiltPinCount()) {
      // Saved with the author's words; what the rebuild that takes it in does.
      const count = this.unbuiltPinCount();
      text = (count === 1 ? editorText('1 story pin is saved and not in the maps yet.')
        : editorText('{count} story pins are saved and not in the maps yet.', { count }))
        + ` ${editorText('{review} starts at the names: the ground, climate and peoples are kept, and the names, lore, dossiers and maps are made again with it.', editorButtonNames())}`;
    } else {
      // At rest the line is silent: the active tool card says how to use
      // the tool, and the header says nothing is pending.
      text = '';
    }
    // The header already shows the count. Keep the live announcement without
    // taking a second row away from the scrollable tools and settings.
    status.classList.toggle('sr-only', countOnly);
    status.textContent = text;
    status.hidden = !text;
  }

  mapCoordinate(event, clamp) {
    if (document.getElementById('map-viewport')?.classList?.contains('is-key-view')) return null;
    const img = document.getElementById('active-map-img');
    if (!img || !window.AtlasMapGeometry) return null;
    const frame = editorAppBridge().currentGeoFrame?.() || null;
    return window.AtlasMapGeometry.pointToLatLon(
      window.AtlasMapGeometry.geoRectForImage(img, frame),
      event.clientX, event.clientY, clamp ? { clamp: true } : { slack: 1 });
  }

  operationForActiveTool() {
    return window.AtlasSculptPreview?.operationForTool(
      this.activeTool, this.brushRadiusKm, this.brushIntensityM,
      this.brushBearingDeg, this.brushStrength, this.brushAspect,
      this.brushIrregularity, { blend_km: this.brushBlendKm,
        crater: this.craterSettings(),
        stamp: this.stampSettings(),
        landform: this.landformSettings(),
        island: { shape: this.islandShape(), crisp: this.islandCrisp(),
          overwrite: this.brushOverwrite } }) || null;
  }

  /** The Add island tool's shape: round, ring, a polygon dragged out from
      its centre ('sided'), one clicked corner by corner ('polygon') or the
      shapes of an SVG drawing ('svg', web/svg-islands.js). */
  islandShape() {
    const value = document.getElementById('editor-island-shape')?.value;
    return ['ring', 'sided', 'polygon', 'svg'].includes(value) ? value : 'round';
  }

  /** A drawn shape -- a polygon, clicked corners, an SVG drawing -- is
      built to its exact outline unless the author has said otherwise; a
      round island or a ring keeps the natural coast. A tester drew a
      twelve-sided island and got a round blob. */
  followIslandShape() {
    if (this.islandCrispChosen) return;
    const box = document.getElementById('editor-island-crisp');
    if (box) box.checked = ['sided', 'polygon', 'svg'].includes(this.islandShape());
  }

  /** True when the island's coast is to be the drawn shape exactly. */
  islandCrisp() {
    return document.getElementById('editor-island-crisp')?.checked === true;
  }

  /** True when the Add island tool draws its outline, as a brush polygon is. */
  islandDrawsOutline() {
    return this.activeTool === 'land' && ['sided', 'polygon'].includes(this.islandShape());
  }

  /** The Crater tool's kind, a caldera's depth and whether it keeps a lake,
      as its controls stand. */
  craterSettings() {
    const share = Number(document.getElementById('editor-crater-depth')?.value);
    return {
      kind: document.getElementById('editor-crater-kind')?.value || 'caldera',
      depthShare: Number.isFinite(share) ? share / 100 : 0.3,
      keepLake: document.getElementById('editor-crater-keep-lake')?.checked !== false,
    };
  }

  renderLakeSuggestions() {
    const survey = this.lakeSurvey;
    const picker = document.getElementById('editor-lake-basin');
    const input = document.getElementById('editor-lake-level');
    const fill = document.getElementById('editor-lake-fill');
    const selected = survey?.selected;
    const units = window.AtlasUnits;
    picker.replaceChildren(...(survey?.basins || []).map(basin => {
      const kind = basin.overflowing ? editorText('Overflowing basin') : editorText('Closed basin');
      const area = editorDisplayUnit('area-km2', basin.area_km2, 1);
      return new Option(`${kind} · ${area}`, String(basin.id));
    }));
    if (selected) picker.value = selected.id;
    picker.disabled = !selected || survey.busy;
    document.getElementById('editor-lake-level-label').textContent =
      `${editorText('Lake level')} (${editorText(units.unit('length-m'))})`;
    input.disabled = !selected || survey.busy;
    fill.disabled = input.disabled || !(survey.level > selected.floor_m);
    const amount = units.convert('length-m', survey?.level);
    input.value = Number.isFinite(amount) ? String(amount) : '';
    const limit = document.getElementById('editor-lake-limit');
    limit.textContent = selected
      ? editorText('Maximum lake level: {level}', { level: editorDisplayUnit('length-m', selected.max_m, 2) })
      : '';
    document.getElementById('editor-lake-status').textContent = survey?.status || '';
  }

  async loadLakeSuggestions() {
    const world = this.currentWorldId;
    const survey = { world, status: editorText('Looking for lake basins…') };
    this.lakeSurvey = survey;
    if (!world) {
      survey.status = editorText('Lake suggestions need saved terrain and water.');
      this.renderLakeSuggestions();
      return;
    }
    this.renderLakeSuggestions();
    try {
      const data = await this.requestLakeSuggestions(survey, {});
      if (this.lakeSurvey !== survey) return;
      survey.revision = data.active_revision;
      survey.basins = data.basins;
      survey.selected = data.basins[0];
      survey.level = survey.selected?.max_m;
      survey.status = survey.selected ? '' : editorText('No basins available to fill.');
    } catch (error) {
      survey.status = error.message;
    }
    if (this.lakeSurvey !== survey) return;
    this.renderLakeSuggestions();
    this.refreshImmediatePreview();
  }

  async requestLakeSuggestions(survey, body) {
    let response, answer;
    try {
      response = await this.request(`/api/worlds/${encodeURIComponent(survey.world)}/lake-suggestions`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      answer = await response.json();
    } catch (_) {
      throw new Error(editorText('Lake suggestions are unavailable.'));
    }
    if (!response.ok) throw new Error(editorSaid(answer, 'error') || editorText('Lake suggestions are unavailable.'));
    return answer;
  }

  async stageLakeFill() {
    const survey = this.lakeSurvey;
    if (!survey?.selected || survey.busy || !(survey.level > survey.selected.floor_m)) return;
    survey.busy = true;
    this.renderLakeSuggestions();
    try {
      const { operation } = await this.requestLakeSuggestions(survey, {
        active_revision: survey.revision, basin: survey.selected.id, level_m: survey.level,
      });
      if (this.lakeSurvey !== survey || this.currentRevision() !== survey.revision) return;
      const bucket = 'feature_removals';
      const sameBasin = row => row.domain === 'hydrology' && row.feature_type === 'lake'
        && row.action === 'fill' && row.lat === operation.lat && row.lon === operation.lon;
      const pending = this.pendingEdits[bucket];
      const index = pending.findIndex(sameBasin);
      const applied = this.appliedEdits.find(sameBasin);
      if (index >= 0) {
        const before = pending[index];
        const after = { ...operation, id: before.id };
        if (after.level_m !== before.level_m || before.enabled === false) {
          pending[index] = after;
          this.history.push({ type: 'pending-replace', bucket, id: before.id, before, after });
          this.redoStack = [];
          this.updateEditsBadge();
        }
      } else if (applied) {
        this.updateAppliedDraft(this.appliedEdits.map(row => row === applied
          ? { ...operation, bucket, id: applied.id } : row), editorText('Lake fill staged.'));
      } else {
        this.recordOperation(bucket, operation);
      }
      survey.status = editorText('Lake fill staged.');
    } catch (error) {
      survey.status = error.message;
    } finally {
      survey.busy = false;
      if (this.lakeSurvey === survey) this.renderLakeSuggestions();
    }
  }

  /** The stamp's landforms, grouped, written into its list in the reader's
      language before the author's own image (web/sculpt-preview.js
      STAMP_GROUPS); the choice is kept. */
  renderStampShapes() {
    const select = document.getElementById('editor-stamp-shape');
    const preview = window.AtlasSculptPreview;
    if (!select || !preview?.stampOptionsMarkup) return;
    const chosen = select.value || 'volcano';
    select.querySelectorAll('optgroup').forEach(group => group.remove());
    const markup = preview.stampOptionsMarkup(key => editorText(key), editorEscapeHtml);
    const image = document.getElementById('editor-stamp-shape-image');
    if (image) image.insertAdjacentHTML('beforebegin', markup);
    else select.insertAdjacentHTML('beforeend', markup);
    select.value = chosen;
    if (!select.value) select.value = 'volcano';
    this.renderStampNote();
  }

  /** The chosen landform's note and the size it usually has, under the list. */
  renderStampNote() {
    const note = document.getElementById('editor-stamp-shape-note');
    const shape = document.getElementById('editor-stamp-shape')?.value;
    const info = window.AtlasSculptPreview?.STAMP_SHAPE_INFO?.[shape];
    if (!note) return;
    if (!info) {
      note.textContent = '';
      return;
    }
    const across = km => editorDisplayUnit('distance-km', 2 * km, 2 * km < 1 ? 2 : 2 * km < 10 ? 1 : 0);
    note.textContent = `${editorText(info.note)} ${editorText('Usually {low} to {high} across.', {
      low: across(info.sizeKm[0]), high: across(info.sizeKm[1]) })}`;
  }

  /** The Stamp tool's shape, blend, turn, whether it digs, its image and
      its edge, as its controls stand. */
  stampSettings() {
    const turn = Number(document.getElementById('editor-stamp-turn')?.value);
    return {
      shape: document.getElementById('editor-stamp-shape')?.value || 'volcano',
      blend: document.getElementById('editor-stamp-blend')?.value || 'add',
      turnDeg: Number.isFinite(turn) ? turn : 0,
      invert: document.getElementById('editor-stamp-invert')?.checked === true,
      image: this.stampImage || null,
      hardness: this.brushHardness,
    };
  }

  /** The stamp's turn, clockwise from north, a whole turn round. */
  setStampTurnDeg(value) {
    const input = document.getElementById('editor-stamp-turn');
    const number = Number(value);
    const step = Number(input?.step) || 5;
    const turn = Number.isFinite(number) ? ((Math.round(number / step) * step) % 360 + 360) % 360 : 0;
    if (input) input.value = String(turn);
    const output = document.getElementById('editor-stamp-turn-val');
    if (output) output.textContent = `${turn}°`;
    return turn;
  }

  /** The measured landform or island outline, as its controls stand. */
  landformSettings() {
    const library = globalThis.AtlasLandformLibrary;
    const island = this.activeTool === 'island-outline';
    const select = document.getElementById(island ? 'editor-island-outline' : 'editor-landform');
    const list = island ? library?.islands : library?.landforms;
    const entry = list?.find(item => item.id === select?.value) || null;
    const turn = Number(document.getElementById('editor-landform-turn')?.value);
    const opacity = Number(document.getElementById('editor-landform-opacity')?.value);
    const jitter = Number(document.getElementById('editor-landform-jitter')?.value);
    const scale = Number(document.getElementById('editor-island-scale')?.value);
    return {
      entry, blend: document.getElementById('editor-landform-blend')?.value || 'replace',
      turnDeg: Number.isFinite(turn) ? turn : 0,
      opacity: Number.isFinite(opacity) ? opacity : 1,
      jitter: Number.isFinite(jitter) ? jitter : 0,
      scale: Number.isFinite(scale) ? scale : 1,
      seed: this.landformSeed(),
    };
  }

  landformSeed() {
    if (!Number.isFinite(this._landformSeed)) this._landformSeed = (Date.now() & 0x7fffffff) || 1;
    return this._landformSeed;
  }

  /** The landform's turn, clockwise from north. Its size stays the measurement. */
  setLandformTurnDeg(value) {
    const input = document.getElementById('editor-landform-turn');
    const number = Number(value);
    const step = Number(input?.step) || 5;
    const turn = Number.isFinite(number) ? ((Math.round(number / step) * step) % 360 + 360) % 360 : 0;
    if (input) input.value = String(turn);
    const output = document.getElementById('editor-landform-turn-val');
    if (output) output.textContent = `${turn}°`;
    return turn;
  }

  landformKindName(kind) {
    if (kind === 'crater') return editorText('Crater');
    if (kind === 'caldera') return editorText('Caldera');
    if (kind === 'fjord') return editorText('Fjord');
    if (kind === 'delta') return editorText('Delta');
    if (kind === 'atoll') return editorText('Atoll');
    if (kind === 'mesa') return editorText('Mesa');
    if (kind === 'canyon') return editorText('Canyon');
    if (kind === 'volcano') return editorText('Volcano');
    if (kind === 'ice') return editorText('Ice sheet');
    if (kind === 'rift') return editorText('Rift');
    if (kind === 'range') return editorText('Range');
    if (kind === 'plateau') return editorText('Plateau');
    return editorText('Landform');
  }

  /** The landform and island lists, grouped by kind. Place names stay as recorded. */
  fillLandformLists() {
    const library = globalThis.AtlasLandformLibrary;
    const landforms = document.getElementById('editor-landform');
    const islands = document.getElementById('editor-island-outline');
    if (!library || !landforms || !islands) return;
    const chosenLand = landforms.value;
    const chosenIsland = islands.value;
    landforms.replaceChildren();
    const order = ['crater', 'caldera', 'fjord', 'delta', 'atoll', 'mesa', 'canyon',
      'volcano', 'ice', 'rift', 'range', 'plateau'];
    const groups = new Map();
    for (const item of library.landforms || []) {
      const kind = order.includes(item.kind) ? item.kind : 'other';
      if (!groups.has(kind)) groups.set(kind, []);
      groups.get(kind).push(item);
    }
    for (const kind of [...order, 'other']) {
      const items = groups.get(kind);
      if (!items?.length) continue;
      const group = document.createElement('optgroup');
      group.label = this.landformKindName(kind);
      for (const item of items) {
        const option = document.createElement('option');
        option.value = item.id;
        option.textContent = item.name;
        group.append(option);
      }
      landforms.append(group);
    }
    if (chosenLand) landforms.value = chosenLand;
    islands.replaceChildren();
    for (const item of library.islands || []) {
      const option = document.createElement('option');
      option.value = item.id;
      option.textContent = item.name;
      islands.append(option);
    }
    if (chosenIsland) islands.value = chosenIsland;
    this.renderLandformNote();
    this.renderLandformReadouts();
  }

  renderLandformNote() {
    const note = document.getElementById('editor-landform-note');
    const entry = this.landformSettings().entry;
    if (!note) return;
    if (!entry || this.activeTool !== 'measured') {
      note.textContent = '';
      return;
    }
    const across = Math.max(Number(entry.width_km) || 0, Number(entry.height_km) || 0);
    note.textContent = [entry.place, editorText('{size} across', {
      size: editorDisplayUnit('distance-km', across, across < 10 ? 1 : 0) })].filter(Boolean).join(' · ');
  }

  renderLandformReadouts() {
    const opacity = Number(document.getElementById('editor-landform-opacity')?.value);
    const jitter = Number(document.getElementById('editor-landform-jitter')?.value);
    const scale = Number(document.getElementById('editor-island-scale')?.value);
    const opacityOut = document.getElementById('editor-landform-opacity-val');
    const jitterOut = document.getElementById('editor-landform-jitter-val');
    const scaleOut = document.getElementById('editor-island-scale-val');
    if (opacityOut) opacityOut.textContent = `${Math.round((Number.isFinite(opacity) ? opacity : 1) * 100)}%`;
    if (jitterOut) jitterOut.textContent = `${Math.round((Number.isFinite(jitter) ? jitter : 0) * 100)}%`;
    if (scaleOut) scaleOut.textContent = `${(Number.isFinite(scale) ? scale : 1).toFixed(1)}×`;
  }

  /** The author's own image for the Stamp tool (AtlasSculptPreview
      readStampImageFile): kept as gray in the record, so the edit stands
      on its own. */
  async readStampImage(file) {
    const status = document.getElementById('editor-stamp-image-name');
    const say = text => { if (status) status.textContent = text; };
    try {
      this.stampImage = await window.AtlasSculptPreview.readStampImageFile(file, document);
      this.updateToolControls();
      const shape = document.getElementById('editor-stamp-shape');
      if (shape) shape.value = 'image';
      say(editorText('{name} · {width} × {height} pixels', { name: file.name,
        width: this.stampImage.width, height: this.stampImage.height }));
      this.flashFeedback(editorText('Click the map where the image goes'));
    } catch (error) {
      say(error.message);
      this.flashProblem(error.message);
    }
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  /** The world's impact history (world/impact_history.py), read once per
      world for the Crater tool's list: its largest craters, each with its
      size, age and how worn it is. */
  async loadCraterHistory() {
    const worldId = editorAppBridge().state?.activeWorldId;
    const select = document.getElementById('editor-crater-history');
    if (!worldId || !select || this._craterHistoryWorld === worldId) return;
    this._craterHistoryWorld = worldId;
    this._craterHistory = [];
    try {
      const response = await this.request(`/api/worlds/${encodeURIComponent(worldId)}/impact-history`);
      if (!response.ok) throw new Error('unavailable');
      const body = await response.json();
      if (editorAppBridge().state?.activeWorldId !== worldId) return;
      this._craterHistory = (body.craters || []).slice(0, CRATER_HISTORY_ROWS);
    } catch (error) {
      if (error?.name === 'AbortError') this._craterHistoryWorld = null;
    }
    const states = { fresh: 'fresh', worn: 'worn', eroded: 'eroded' };
    select.innerHTML = '';
    const first = document.createElement('option');
    first.value = '';
    first.textContent = editorText(this._craterHistory.length ? 'Choose a crater' : 'No crater to stamp');
    select.append(first);
    this._craterHistory.forEach((crater, index) => {
      const option = document.createElement('option');
      option.value = String(index);
      const size = editorDisplayUnit('distance-km', crater.diameter_km, 0);
      const age = crater.age_myr;
      const state = editorText(states[crater.state] || crater.state);
      // Native selects cannot wrap in the Sculpt desk's narrow column.
      option.textContent = `${size} · ${editorText('{age} Myr', { age })}`;
      option.dataset.description = editorText(crater.sea
        ? '{size} · {age} million years · {state} · under the sea'
        : '{size} · {age} million years · {state}', { size, age, state });
      select.append(option);
    });
    this.updateCraterHistorySelection();
  }

  updateCraterHistorySelection() {
    const select = document.getElementById('editor-crater-history');
    const stamp = document.getElementById('editor-crater-history-stamp');
    const description = document.getElementById('editor-crater-history-description');
    if (stamp) stamp.disabled = !select?.value;
    if (description) description.textContent = select?.selectedOptions[0]?.dataset.description || '';
  }

  /** Stamps the chosen crater of the impact history as an impact crater of
      its size at its place: an ordinary Crater edit, reviewed and applied
      like any other. */
  stampHistoryCrater() {
    const index = Number(document.getElementById('editor-crater-history')?.value);
    const crater = Number.isInteger(index) ? this._craterHistory?.[index] : null;
    if (!crater) return;
    const kind = document.getElementById('editor-crater-kind');
    if (kind) kind.value = 'impact';
    this.setBrushRadiusKm(crater.diameter_km / 2);
    this.updateToolControls();
    const operation = this.operationForActiveTool();
    if (!operation) return;
    const { lat: _lat, lon: _lon, ...rest } = operation;
    this.addTerrainOperation(parseFloat(Number(crater.lat).toFixed(2)),
      parseFloat(Number(crater.lon).toFixed(2)), rest);
  }

  /* ----- one brush, several ways to set it ------------------------------ */

  /** A slider's value in the brush's own units (log sliders map back). */
  sliderValue(input) {
    const raw = Number(input.value);
    const scale = input.dataset.scale;
    if (scale !== 'log' && scale !== 'log0') return raw;
    const low = Number(input.min);
    const high = Number(input.max);
    if (scale === 'log0' && raw <= low) return 0;
    const min = Number(input.dataset.min);
    const max = Number(input.dataset.max);
    return min * Math.pow(max / min, (raw - low) / (high - low));
  }

  /** Clamp and snap to a slider's own range, then show it there. */
  syncSlider(id, value, fallback) {
    const number = Number(value);
    if (!Number.isFinite(number)) return fallback;
    const input = document.getElementById(id);
    if (!input) return number;
    const scale = input.dataset.scale;
    if (scale === 'log' || scale === 'log0') {
      const low = Number(input.min);
      const high = Number(input.max);
      if (scale === 'log0' && number <= 0) {
        input.value = String(low);
        return 0;
      }
      const min = Number(input.dataset.min);
      const max = Number(input.dataset.max);
      const clamped = Math.min(max, Math.max(min, number));
      const t = Math.log(clamped / min) / Math.log(max / min);
      input.value = String(Math.round(low + t * (high - low)));
      return clamped;
    }
    const minimum = Number(input.min);
    const maximum = Number(input.max);
    const step = Number(input.step) || 0;
    let next = Math.min(maximum, Math.max(minimum, number));
    if (step > 0) next = minimum + Math.round((next - minimum) / step) * step;
    next = Number(Math.min(maximum, Math.max(minimum, next)).toFixed(6));
    input.value = String(next);
    return next;
  }

  /** Round to what a person would type: 1 km under 100, then 5, then 10. */
  static niceNumber(value, fine = 1, medium = 5, coarse = 10) {
    const magnitude = Math.abs(value);
    const step = magnitude < 100 ? fine : magnitude < 1000 ? medium : coarse;
    return Math.round(value / step) * step;
  }

  /** Overwrite on or off for the land-making tools, the box kept in step. */
  setBrushOverwrite(value, options = {}) {
    this.brushOverwrite = Boolean(value);
    const box = document.getElementById('editor-overwrite');
    if (box && box.checked !== this.brushOverwrite) box.checked = this.brushOverwrite;
    if (!options.quiet) this.brushChanged();
  }

  brushChanged() {
    this.refreshImmediatePreview();
    this.scheduleBrushCursor();
    this.renderGroundLimit();
    // A brush setting does not change the pending batch, so a gesture that is
    // still being drawn has nothing new for the server to measure.
    if (!this.gesture) this.scheduleCumulativePreview();
  }

  setBrushRadiusKm(value, options = {}) {
    const nice = MapEditor.niceNumber(Number(value));
    this.brushRadiusKm = this.syncSlider('editor-radius-slider', nice, this.brushRadiusKm);
    this.renderBrushRadius();
    if (!options.quiet) this.brushChanged();
    return this.brushRadiusKm;
  }

  renderBrushRadius() {
    const text = editorDisplayUnit('distance-km', this.brushRadiusKm, 0);
    const readout = document.getElementById('editor-radius-val');
    if (readout) readout.textContent = text;
    document.getElementById('editor-radius-slider')?.setAttribute('aria-valuetext', text);
  }

  setBrushIntensityM(value, options = {}) {
    const nice = MapEditor.niceNumber(Number(value), 1, 10, 50);
    this.brushIntensityM = this.syncSlider('editor-intensity-slider', nice, this.brushIntensityM);
    const readout = document.getElementById('editor-intensity-val');
    if (readout) readout.textContent = editorDisplayUnit(
      'length-m', this.brushIntensityM, 0);
    if (!options.quiet) this.brushChanged();
    return this.brushIntensityM;
  }

  setBrushStrength(value, options = {}) {
    this.brushStrength = this.syncSlider('editor-strength-slider', value, this.brushStrength);
    const readout = document.getElementById('editor-strength-val');
    if (readout) readout.textContent = `${Math.round(this.brushStrength * 100)}%`;
    if (!options.quiet) this.brushChanged();
    return this.brushStrength;
  }

  setBrushHardness(value) {
    this.brushHardness = this.syncSlider('editor-hardness-slider', value, this.brushHardness);
    const readout = document.getElementById('editor-hardness-val');
    if (readout) readout.textContent = `${Math.round(this.brushHardness * 100)}%`;
    this.brushChanged();
    return this.brushHardness;
  }

  setBrushStepM(value) {
    this.brushStepM = this.syncSlider('editor-step-slider', value, this.brushStepM);
    const readout = document.getElementById('editor-step-val');
    if (readout) readout.textContent = editorDisplayUnit('length-m', this.brushStepM, 0);
    this.brushChanged();
    return this.brushStepM;
  }

  setBrushBlendKm(value, options = {}) {
    const number = Math.max(0, Math.min(500, Number(value) || 0));
    this.brushBlendKm = number >= 10 ? Math.round(number / 10) * 10 : 0;
    if (!options.fromSlider) this.syncSlider('editor-blend-slider', this.brushBlendKm, 0);
    const readout = document.getElementById('editor-blend-val');
    if (readout) {
      readout.textContent = this.brushBlendKm > 0
        ? editorDisplayUnit('distance-km', this.brushBlendKm, 0) : editorText('Hard edge');
    }
    this.brushChanged();
    return this.brushBlendKm;
  }

  setBrushScaleKm(value) {
    const number = Number(value);
    this.brushScaleKm = number > 0
      ? this.syncSlider('editor-scale-slider', MapEditor.niceNumber(number), this.brushScaleKm)
      : this.syncSlider('editor-scale-slider', 0, 0);
    const readout = document.getElementById('editor-scale-val');
    if (readout) {
      readout.textContent = this.brushScaleKm > 0
        ? editorDisplayUnit('distance-km', this.brushScaleKm, 0) : editorText('Follows brush');
    }
    this.brushChanged();
    return this.brushScaleKm;
  }

  renderBrushTarget() {
    const input = document.getElementById('editor-target-input');
    if (input) window.AtlasSculptPreview?.measureInput(input, 'length-m', this.brushTargetM, -12000, 12000);
  }

  setBrushTargetM(value, options = {}) {
    const number = Number(value);
    if (!Number.isFinite(number)) return this.brushTargetM;
    this.brushTargetM = Math.max(-12000, Math.min(12000, Math.round(number * 100) / 100));
    this.renderBrushTarget();
    if (options.manual && this.activeTool === 'flatten') {
      // Typing a height means "this height", not "wherever I start".
      this.brushTargetAuto = false;
      const auto = document.getElementById('editor-target-auto');
      if (auto) auto.checked = false;
      this.updateToolControls();
    }
    if (!options.quiet) {
      this.rememberTool();
      this.brushChanged();
    }
    return this.brushTargetM;
  }

  setBrushAffect(value) {
    this.brushAffect = ['land', 'sea'].includes(value) ? value : 'all';
    document.querySelectorAll('input[name="sculpt-affect"]').forEach(input => {
      input.checked = input.value === this.brushAffect;
    });
    this.brushChanged();
  }

  setBrushBearingDeg(value) {
    this.brushBearingDeg = this.syncSlider('editor-bearing-slider', value, this.brushBearingDeg);
    const readout = document.getElementById('editor-bearing-val');
    if (readout) readout.textContent = `${Math.round(this.brushBearingDeg)}°`;
    this.brushChanged();
    return this.brushBearingDeg;
  }

  setBrushRoughness(value) {
    this.brushRoughness = this.syncSlider('editor-roughness-slider', value, this.brushRoughness);
    const readout = document.getElementById('editor-roughness-val');
    if (readout) {
      readout.textContent = `${Math.round(this.brushRoughness * 100)}%`;
    }
    this.brushChanged();
    return this.brushRoughness;
  }

  /* ----- the eyedropper --------------------------------------------------- */

  setEyedropper(armed) {
    const next = Boolean(armed) && this.toolHasTarget();
    if (next === this.eyedropperArmed) return;
    this.eyedropperArmed = next;
    const button = document.getElementById('btn-sculpt-eyedropper');
    if (button) {
      button.setAttribute('aria-pressed', String(next));
      button.classList.toggle('active', next);
    }
    this.updateCursor();
  }

  sampleTargetAt(point) {
    const height = this.live?.ready
      ? this.live.heightAt(point.lat, point.lon)
      : null;
    this.setEyedropper(false);
    if (!Number.isFinite(height)) {
      this.flashFeedback(editorText('The terrain under the pointer is still loading'));
      return;
    }
    if (this.hasRelativeHeightTool() && this.brushHeightMode === 'relative') {
      this.brushHeightMode = 'set';
      document.getElementById('editor-height-mode').value = 'set';
    }
    this.setBrushTargetM(height, { manual: true });
    this.updateToolControls();
    this.flashFeedback(editorText('Target height {height}', { height: editorDisplayUnit('length-m', height, 0) }));
  }

  /* ----- placing a feature on the map ---------------------------------- */

  activeGesture() {
    return window.AtlasSculptPreview?.toolGesture(this.activeTool)
      || { size: false, height: false, direction: false, path: false };
  }

  /** Metres the brush should change, in the direction this tool works. */
  gestureChangeSign() {
    return Number(this.operationForActiveTool()?.delta_m || 0) < 0 ? -1 : 1;
  }

  /** Author coordinates carry the same two decimals a click has always used,
      unless the point snapped onto an existing range's peak. */
  authoredNode(point, event = null) {
    const snapped = event ? this.snapRangeNode(event) : null;
    if (snapped) {
      return { lat: snapped.lat, lon: snapped.lon, height_m: null, snapped: true };
    }
    return {
      lat: parseFloat(Number(point.lat).toFixed(2)),
      lon: parseFloat(Number(point.lon).toFixed(2)),
      height_m: null,
    };
  }

  /** Every peak of every range already drawn, pending or applied. */
  rangePeaks() {
    const preview = window.AtlasSculptPreview;
    if (!preview) return [];
    const ranges = [
      ...(this.pendingEdits.elevation_nudges || []),
      ...this.appliedEdits.filter(op => op.bucket === 'elevation_nudges'
        && op.enabled !== false),
    ].filter(op => preview.isRange(op));
    const peaks = [];
    for (const range of ranges) {
      for (const node of preview.rangeNodes(range)) peaks.push(node);
    }
    for (const node of this.gesture?.nodes || []) {
      if (node !== this.gesture.nodes[this.gesture.nodes.length - 1]) peaks.push(node);
    }
    return peaks;
  }

  /* Joining a new range onto an existing one: a press within a few pixels of
     a drawn peak lands exactly on it, so the two crests share the point and
     meet at the higher of the two instead of leaving a notch between. */
  snapRangeNode(event) {
    if (!this.activeGesture().path) return null;
    let best = null;
    let distance = 14;
    for (const peak of this.rangePeaks()) {
      if (!this.pointerNearCoordinate(event, peak, distance)) continue;
      const img = document.getElementById('active-map-img');
      const frame = editorAppBridge().currentGeoFrame?.() || null;
      const rect = window.AtlasMapGeometry.geoRectForImage(img, frame);
      const point = window.AtlasMapGeometry.latLonToPoint(rect, peak.lat, peak.lon);
      const gap = Math.hypot(event.clientX - point.x, event.clientY - point.y);
      if (gap <= distance) { best = peak; distance = gap; }
    }
    return best ? { lat: Number(best.lat), lon: Number(best.lon) } : null;
  }

  suppressNextMapClick() {
    // A click always follows its own mousedown within a few milliseconds; a
    // press that never produces one must not silence a later, unrelated click.
    this._suppressMapClick = Date.now() + 700;
  }

  capturePointer(event) {
    try {
      event.target?.setPointerCapture?.(event.pointerId);
      this._capturedPointer = { target: event.target, id: event.pointerId };
    } catch (_) { /* a synthetic event has no live pointer */ }
  }

  /* ----- painting --------------------------------------------------------

     A painted stroke is one record for one movement of the hand. The live
     layer applies it as the pointer travels, so the ground changes under
     the brush; when the hand comes off, the record it produced is exactly
     what the rebuild will apply (tests/test_sculpt_engine_parity.py). */

  pressureOf(event) {
    if (event?.pointerType !== 'pen') return 1;
    const pressure = Number(event.pressure);
    if (!Number.isFinite(pressure) || pressure <= 0) return 0.5;
    return Math.round(Math.max(0.05, Math.min(1, pressure)) * 100) / 100;
  }

  paintSpacingKm() {
    const grid = this.live?.grid;
    const cellKm = grid ? grid.dlatKm : 10;
    return Math.max(this.brushRadiusKm * 0.12, cellKm * 0.35, 1);
  }

  /** True when the live terrain can take a stroke; otherwise it starts
      loading and says so. */
  liveReadyForBrush() {
    if (this.live?.ready) return true;
    this.ensureLive();
    this.flashFeedback(this.live?.error
      ? editorText('The live terrain is unavailable: {error}', { error: this.live.error.message })
      : editorText('Loading the saved terrain — paint again in a moment'));
    return false;
  }

  /** The record a stroke of `tool` starts from, begun at `point`. */
  brushStrokeTemplate(tool, point) {
    const template = window.AtlasSculptPreview.strokeTemplate(
      tool, this.brushState(tool));
    if (!template) return null;
    delete template.label;
    if (window.AtlasSculptPreview.toolProfile(tool)?.riverCarve) {
      // The valley is cut in the land; the coast stays where it is, and the
      // river reaches the sea through it.
      template.affect = 'land';
      template.keep_coast = true;
    }
    if (tool === 'flatten' && this.brushTargetAuto && point) {
      const height = this.live.heightAt(point.lat, point.lon);
      if (Number.isFinite(height)) template.target_m = Math.round(height);
    }
    if (this.guidedRepair) {
      template.guided_repair = structuredClone(this.guidedRepair);
      this.guidedRepair = null;
    }
    return template;
  }

  beginPaintStroke(event, point) {
    if (!this.liveReadyForBrush()) return;
    const tool = this.effectiveBrushTool();
    const template = this.brushStrokeTemplate(tool, point);
    if (!template) return;
    this.live.beginStroke(template);
    this.gesture = {
      tool, phase: 'paint', last: null, count: 0, truncated: false,
      lastPoint: point, lastEvent: event,
      steady: { lat: point.lat, lon: point.lon },
    };
    this.addPaintNode(event, point, true);
    this.layoutLive();
    this.updateToolControls();
  }

  addPaintNode(event, point, force = false) {
    const gesture = this.gesture;
    if (!gesture || gesture.phase !== 'paint' || !point) return;
    const node = {
      lat: Math.round(Number(point.lat) * 1000) / 1000,
      lon: Math.round(Number(point.lon) * 1000) / 1000,
      p: this.pressureOf(event),
    };
    gesture.lastPoint = point;
    gesture.lastEvent = event;
    if (!force && gesture.last) {
      const planet = this.live.grid.radiusKm;
      const distance = window.AtlasMapGeometry.greatCircleDistanceKm(
        gesture.last, node, planet);
      if (!(distance >= this.paintSpacingKm())) return;
    }
    const limit = (window.AtlasSculptEngine?.MAX_STROKE_NODES || 1500) - 1;
    if (gesture.count >= limit) { gesture.truncated = true; return; }
    this.live.addNode(node);
    gesture.last = node;
    gesture.count += 1;
  }

  finishPaintStroke() {
    const gesture = this.gesture;
    this.gesture = null;
    this.suppressNextMapClick();
    if (!gesture || !this.live) return;
    // The stroke ends where the hand stopped, not at the last spaced point.
    if (gesture.lastPoint && gesture.last) {
      const planet = this.live.grid.radiusKm;
      const tail = window.AtlasMapGeometry.greatCircleDistanceKm(
        gesture.last, gesture.lastPoint, planet);
      if (tail > this.paintSpacingKm() * 0.25) {
        this.addPaintNodeForce(gesture, gesture.lastEvent, gesture.lastPoint);
      }
    }
    this.keepStroke(gesture.tool, this.live.endStroke(),
      gesture.truncated ? ` · ${editorText('stopped at the stroke limit; lift and carry on')}` : '');
  }

  /* ----- saved brushes ---------------------------------------------- */

  /* A painter's favourites, as Photoshop's brush presets: a tool with its
     size, height and settings, kept in this browser for every world. */
  readBrushPresets() {
    try {
      const rows = JSON.parse(localStorage.getItem(BRUSH_PRESETS_KEY) || '[]');
      return Array.isArray(rows) ? rows.filter(row => row && typeof row.tool === 'string'
        && window.AtlasSculptPreview?.toolProfile(row.tool)?.kind === 'paint')
        .slice(0, BRUSH_PRESET_LIMIT) : [];
    } catch (_) {
      return [];
    }
  }

  writeBrushPresets(rows) {
    try {
      localStorage.setItem(BRUSH_PRESETS_KEY, JSON.stringify(rows.slice(0, BRUSH_PRESET_LIMIT)));
    } catch (_) { /* private mode: the session keeps nothing, said by the empty list */ }
    this.renderBrushPresets();
  }

  brushPresetName(preset) {
    const sculpt = window.AtlasSculptPreview;
    const profile = sculpt.toolProfile(preset.tool);
    const parts = [editorText(profile.name), editorDisplayUnit('distance-km', Number(preset.radiusKm), 0)];
    const controls = profile.controls || [];
    if (preset.heightMode) parts.push(sculpt.heightModeLabel(preset.heightMode, editorText),
      editorDisplayUnit('length-m', Number(preset.targetM), 2));
    else if (controls.includes('intensity')) parts.push(editorDisplayUnit('length-m', Number(preset.intensityM), 0));
    else if (controls.includes('target')) parts.push(editorText('to {height}', {
      height: editorDisplayUnit('length-m', Number(preset.targetM), 0) }));
    if (preset.mirror === 'equator' || preset.mirror === 'meridian') parts.push(editorText('mirrored'));
    if (preset.overwrite === true) parts.push(editorText('overwrites'));
    if (Number(preset.steady) > 0) parts.push(editorText('steady'));
    return parts.join(' · ');
  }

  saveBrushPreset() {
    const tool = this.activeTool;
    if (window.AtlasSculptPreview?.toolProfile(tool)?.kind !== 'paint') return;
    const state = this.brushState(tool);
    const preset = { tool, radiusKm: state.radiusKm, intensityM: state.intensityM,
      strength: state.strength, hardness: state.hardness, targetM: state.targetM,
      stepM: state.stepM, scaleKm: state.scaleKm, affect: state.affect,
      keepCoast: Boolean(state.keepCoast), mirror: this.brushMirror,
      steady: this.brushSteady };
    if (state.heightMode !== 'relative') preset.heightMode = state.heightMode;
    if (state.overwrite && window.AtlasSculptPreview.toolProfile(tool)?.controls?.includes('overwrite')) {
      preset.overwrite = true;
    }
    if (tool === 'reterrace') {
      preset.terraceStepM = state.terraceStepM;
      preset.terraceSoftness = state.terraceSoftness;
    }
    // A meridian mirror keeps its own line: the brush paints back across
    // the meridian it was saved with, wherever the map is framed then.
    if (this.brushMirror === 'meridian') preset.mirrorLon = this.mirrorMeridian;
    const same = row => JSON.stringify(row) === JSON.stringify(preset);
    const rows = this.readBrushPresets().filter(row => !same(row));
    this.writeBrushPresets([preset, ...rows]);
    this.flashFeedback(editorText('Saved the brush {name}', { name: this.brushPresetName(preset) }));
  }

  removeBrushPreset(index) {
    const rows = this.readBrushPresets();
    const [gone] = rows.splice(index, 1);
    if (!gone) return;
    this.writeBrushPresets(rows);
    this.flashFeedback(editorText('Removed the saved brush {name}', { name: this.brushPresetName(gone) }));
  }

  applyBrushPreset(index) {
    const preset = this.readBrushPresets()[index];
    if (!preset) return;
    if (this.activeTool !== preset.tool && !this.selectTool(preset.tool)) return;
    if (this.hasRelativeHeightTool()) {
      this.brushHeightMode = ['set', 'raise-to', 'lower-to'].includes(preset.heightMode)
        ? preset.heightMode : 'relative';
      document.getElementById('editor-height-mode').value = this.brushHeightMode;
    }
    const number = (value, set) => { if (Number.isFinite(Number(value))) set(Number(value)); };
    number(preset.radiusKm, value => this.setBrushRadiusKm(value, { quiet: true }));
    number(preset.intensityM, value => this.setBrushIntensityM(value, { quiet: true }));
    number(preset.strength, value => this.setBrushStrength(value, { quiet: true }));
    number(preset.hardness, value => this.setBrushHardness(value));
    number(preset.targetM, value => this.setBrushTargetM(value, { quiet: true }));
    number(preset.stepM, value => this.setBrushStepM(value));
    number(preset.terraceStepM, value => { this.terraceStepM = Math.max(10, Math.min(5000, value)); });
    number(preset.terraceSoftness, value => { this.terraceSoftness = Math.max(0, Math.min(1, value)); });
    if (preset.tool === 'reterrace') this.renderTerraceSettings();
    number(preset.scaleKm, value => this.setBrushScaleKm(value));
    if (preset.affect) this.setBrushAffect(preset.affect);
    this.brushKeepCoast = Boolean(preset.keepCoast);
    const keep = document.getElementById('editor-keep-coast');
    if (keep) keep.checked = this.brushKeepCoast;
    // A brush saved before mirror and steady hand were kept leaves them as
    // they are; one saved with them sets both.
    if (typeof preset.mirror === 'string') {
      this.setBrushMirror(preset.mirror, { meridian: preset.mirrorLon, quiet: true });
    }
    if (Number.isFinite(Number(preset.steady))) this.setBrushSteady(Number(preset.steady));
    this.setBrushOverwrite(preset.overwrite === true, { quiet: true });
    this.brushChanged();
    this.updateToolControls();
    this.flashFeedback(editorText('Painting with {name}', { name: this.brushPresetName(preset) }));
  }

  renderBrushPresets() {
    const host = document.getElementById('sculpt-brush-presets');
    if (!host || !window.AtlasSculptPreview) return;
    const rows = this.readBrushPresets();
    const key = JSON.stringify([rows, this.activeTool]);
    if (host.dataset.drawn === key) return;
    host.dataset.drawn = key;
    host.replaceChildren(...rows.map((preset, index) => {
      const chip = document.createElement('span');
      chip.className = 'sculpt-brush-preset';
      chip.classList.toggle('is-current-tool', preset.tool === this.activeTool);
      const use = document.createElement('button');
      use.type = 'button';
      use.dataset.preset = String(index);
      use.textContent = this.brushPresetName(preset);
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'sculpt-brush-preset-remove';
      remove.dataset.presetRemove = String(index);
      remove.textContent = '×';
      remove.setAttribute('aria-label', editorText('Remove the saved brush {name}', {
        name: use.textContent }));
      chip.append(use, remove);
      return chip;
    }));
    host.hidden = !rows.length;
  }

  /* ----- mirror ----------------------------------------------------- */

  /* A disc has no equator; a flat sheet mirrors across its middle. */
  syncMirrorChoices() {
    const select = document.getElementById('editor-mirror-select');
    if (!select) return;
    const disc = editorOpenDisc(), sheet = editorFlatSheet();
    const equator = select.querySelector('[value="equator"]');
    const meridian = select.querySelector('[value="meridian"]');
    if (equator) {
      equator.hidden = Boolean(disc);
      const key = sheet ? 'Across the middle' : 'Across the equator';
      equator.dataset.i18n = key;
      equator.textContent = editorText(key);
    }
    if (meridian) {
      const key = disc ? 'Across a line through the hub' : "Across the map's middle meridian";
      meridian.dataset.i18n = key;
      meridian.textContent = editorText(key);
    }
    if (disc && this.brushMirror === 'equator') this.brushMirror = 'off';
    if (select.value !== this.brushMirror) select.value = this.brushMirror;
  }

  /* ``options.meridian``: the line a saved brush mirrors across, instead of
     the middle of the map as it is framed now; ``options.quiet`` says
     nothing (the saved brush's own message names it). */
  setBrushMirror(mode, options = {}) {
    this.syncMirrorChoices();
    this.brushMirror = ['equator', 'meridian'].includes(mode) ? mode : 'off';
    if (editorOpenDisc() && this.brushMirror === 'equator') this.brushMirror = 'off';
    const select = document.getElementById('editor-mirror-select');
    if (select && select.value !== this.brushMirror) select.value = this.brushMirror;
    if (this.brushMirror === 'meridian') {
      const saved = Number(options.meridian);
      if (options.meridian != null && Number.isFinite(saved)) {
        this.mirrorMeridian = Math.max(-180, Math.min(180, saved));
      } else {
        // The meridian through the middle of the map as it is framed now:
        // the line the author is looking at when they ask for it.
        const box = document.getElementById('map-container')?.getBoundingClientRect?.();
        const centre = box && this.mapCoordinate(
          { clientX: box.left + box.width / 2, clientY: box.top + box.height / 2 }, true);
        this.mirrorMeridian = Math.round(Number(centre?.lon || 0) * 2) / 2;
      }
      const lon = this.mirrorMeridian;
      if (!options.quiet) {
        this.flashFeedback(editorOpenDisc()
          ? editorText('Mirroring each stroke across a line through the hub')
          : editorText('Mirroring each stroke across {meridian}', {
            meridian: lon === 0 ? '0°' : `${Math.abs(lon)}° ${lon < 0 ? 'W' : 'E'}` }));
      }
    } else if (this.brushMirror === 'equator' && !options.quiet) {
      this.flashFeedback(editorText(editorFlatSheet()
        ? 'Mirroring each stroke across the middle'
        : 'Mirroring each stroke across the equator'));
    }
    this.scheduleBrushCursor();
  }

  setBrushSteady(value) {
    this.brushSteady = Number.isFinite(value) ? Math.max(0, Math.min(0.9, value)) : 0;
    const select = document.getElementById('editor-steady-select');
    if (!select) return;
    // The nearest of the offered settings shows; the saved share is kept.
    const options = Array.from(select.options || []);
    const nearest = options.reduce((best, option) => (
      Math.abs(Number(option.value) - this.brushSteady)
        < Math.abs(Number(best?.value) - this.brushSteady) ? option : best), options[0]);
    if (nearest && select.value !== nearest.value) select.value = nearest.value;
  }

  /** ``point`` reflected across the mirror line, or null with no mirror. */
  mirrorPoint(point) {
    if (!point) return null;
    if (this.brushMirror === 'equator') return { lat: -Number(point.lat), lon: Number(point.lon) };
    if (this.brushMirror === 'meridian') {
      const lon = 2 * this.mirrorMeridian - Number(point.lon);
      return { lat: Number(point.lat), lon: ((lon + 180) % 360 + 360) % 360 - 180 };
    }
    return null;
  }

  /* The edit reflected, as a new edit: its centre, its path, its corners
     and its direction, whatever the tool drew. A stroke's path runs
     backwards, so a cliff's raised side, which reflection swaps, is the
     mirror image's own. None when there is no mirror, the tool has nothing
     to reflect (a built island keeps its name, a moved island its one
     landmass), or the edit lies on the line. */
  mirroredRecord(bucket, record) {
    if (this.brushMirror === 'off' || !record) return null;
    if (bucket !== 'elevation_nudges' && bucket !== 'region_briefs') return null;
    if (bucket === 'elevation_nudges'
        && !MIRRORED_MODES.includes(record.mode)) return null;
    const round = value => Math.round(value * 10000) / 10000;
    const reflect = node => {
      const point = this.mirrorPoint(node);
      return { ...node, lat: round(point.lat), lon: round(point.lon) };
    };
    const copy = structuredClone(record);
    delete copy.id;
    const moved = [];
    if (Number.isFinite(Number(record.lat)) && Number.isFinite(Number(record.lon))) {
      Object.assign(copy, reflect({ lat: Number(record.lat), lon: Number(record.lon) }));
      moved.push([record, copy]);
    }
    for (const key of ['path', 'polygon', 'points']) {
      if (!Array.isArray(record[key]) || !record[key].length) continue;
      const rows = record[key].map(reflect);
      const backwards = key === 'path' && record.mode === 'stroke';
      if (backwards) rows.reverse();
      copy[key] = rows;
      const reflected = backwards ? [...rows].reverse() : rows;
      record[key].forEach((node, index) => moved.push([node, reflected[index]]));
    }
    // A range is anchored on its first peak.
    if (record.mode === 'range' && copy.path?.length) Object.assign(copy, {
      lat: copy.path[0].lat, lon: copy.path[0].lon });
    if (Number.isFinite(Number(record.bearing_deg))) {
      // Across the equator north and south swap; across a meridian east and west.
      const bearing = this.brushMirror === 'equator'
        ? 180 - Number(record.bearing_deg) : -Number(record.bearing_deg);
      copy.bearing_deg = Math.round((((bearing % 360) + 360) % 360) * 100) / 100;
    }
    // A described region's name is the author's own for the one they drew;
    // its twin is named by what CartoVox reads it as. The twin is not the
    // same drawn region, so it does not keep that link.
    if (bucket === 'region_briefs') {
      copy.name = '';
      delete copy.own_region;
    }
    const planet = this.live?.grid?.radiusKm || this.currentPlanetRadiusKm() || 6371;
    const reach = Math.max(25, Number(record.radius_km || 0) * 0.5);
    const apart = moved.some(([a, b]) => window.AtlasMapGeometry.greatCircleDistanceKm(
      a, b, planet) > reach);
    if (!apart) return null;
    return window.AtlasSculptPreview.prepareOperation(bucket, copy);
  }

  /* The edit just recorded, made again in the mirror when one is set:
     both halves are one step, so Undo takes the pair back together. */
  keepMirrored(bucket, prepared) {
    const mirrored = this.mirroredRecord(bucket, prepared);
    if (!mirrored) return null;
    const kept = this.history.pop();
    this.pendingEdits[bucket].push(mirrored);
    this.history.push({ type: 'pending-group', bucket,
      values: [kept.value, structuredClone(mirrored)] });
    this.updateEditsBadge();
    return mirrored;
  }

  /** A finished live stroke becomes a pending edit. */
  keepStroke(tool, record, note = '') {
    if (!record) {
      this.updateToolControls();
      return;
    }
    const prepared = window.AtlasSculptPreview.prepareOperation(
      'elevation_nudges', record);
    this.live.adoptId(prepared);
    this.recordOperation('elevation_nudges', prepared);
    if (window.AtlasSculptPreview.toolProfile(tool)?.riverCarve) {
      this.addCarvedRiver(prepared, this.mirroredRecord('elevation_nudges', prepared));
    } else this.keepMirrored('elevation_nudges', prepared);
    const profile = window.AtlasSculptPreview.toolProfile(tool);
    const planet = this.live.grid.radiusKm;
    const length = window.AtlasMapGeometry.pathDistanceKm?.(
      prepared.path, planet) || 0;
    const tail = note === 'line' ? '' : note;
    const values = { name: editorText(profile.name), length: editorDisplayUnit('distance-km', length, 0), tail };
    if (this.isWoodlandTool(prepared.tool)) {
      this.flashWoodland(prepared, editorText(profile.name), tail);
    } else if (prepared.path.length <= 1) {
      this.flashFeedback(editorText('{name} · one dab{tail}', values));
    } else if (note === 'line') {
      this.flashFeedback(editorText('{name} · {length} straight line', values));
    } else {
      this.flashFeedback(editorText('{name} · {length} stroke{tail}', values));
    }
    this.updateToolControls();
    this.scheduleBrushCursor();
  }

  /* A river carve's river: the River line tool's own record along the
     stroke just kept, so every rebuild holds a river to the valley it
     lowered and cuts its channel there (world/river_inclusion.py). The
     stroke names its line (source_line_id), so removing the line takes the
     valley with it, and the two are one undo step. With Mirror set, the
     stroke's reflection (``mirrored``, mirroredRecord's) carves its own
     valley with its own river, and all four are the one step. */
  addCarvedRiver(stroke, mirrored = null) {
    const api = this.riverLineApi();
    if (!api || (stroke?.path || []).length < 2) return null;
    const limit = api.MAX_POINTS || ROAD_MAX_POINTS;
    const carve = nodes => {
      if (nodes.length > limit) {
        const step = (nodes.length - 1) / (limit - 1);
        nodes = Array.from({ length: limit }, (_, k) => nodes[Math.round(k * step)]);
      }
      const label = api.label('', this.riverLines().length + 1);
      const middle = nodes[Math.floor((nodes.length - 1) / 2)];
      const line = this.recordOperation('feature_removals', {
        domain: 'hydrology', action: 'draw', feature_type: 'river',
        feature_name: label, feature_action_label: `Draw ${label}`,
        points: nodes.map(node => [node.lon, node.lat]), lat: middle.lat, lon: middle.lon,
        geometry: { type: 'Point', coordinates: [middle.lon, middle.lat] },
      });
      this.history.pop();
      return line;
    };
    // The stroke's own entry: the group below takes its place.
    this.history.pop();
    const rows = this.pendingEdits.elevation_nudges;
    const strokes = [rows.find(row => row.id === stroke.id) || stroke];
    if (mirrored && (mirrored.path || []).length >= 2) {
      // Reflected backwards (mirroredRecord), so the twin's river runs
      // forwards again, from the same end as the one drawn.
      delete mirrored.source_line_id;
      rows.push(mirrored);
      strokes.push(mirrored);
    }
    const lines = strokes.map(row => {
      const nodes = row === stroke || row.id === stroke.id ? row.path : [...row.path].reverse();
      const line = carve(nodes);
      row.source_line_id = String(line.id);
      return line;
    });
    this.history.push({ type: 'pending-group', bucket: 'elevation_nudges',
      values: strokes.map(row => structuredClone(row)),
      also: { bucket: 'feature_removals', values: lines.map(line => structuredClone(line)) } });
    this.selectedRiverLineId = String(lines[0].id);
    this.renderPendingList?.();
    this.updateEditsBadge();
    return lines[0];
  }

  isWoodlandTool(tool) {
    return tool === 'forest' || tool === 'clearing';
  }

  isBiomeTool(tool) {
    return tool === 'biome';
  }

  async renameBiome() {
    const worldId = this.currentWorldId;
    if (!worldId) return;
    const biome = document.getElementById('editor-biome-kind')?.value || 'temperate_forest';
    const name = document.getElementById('editor-biome-name')?.value || '';
    let response;
    let answer;
    try {
      response = await this.request(`/api/worlds/${encodeURIComponent(worldId)}/biome-names`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'rename', biome, name }),
      });
      answer = await response.json();
    } catch (_) {
      this.flashProblem(editorText('The name could not be saved.'));
      return;
    }
    if (!response.ok) {
      this.flashProblem(editorSaid(answer, 'error') || editorText('The name could not be saved.'));
      return;
    }
    const given = name.trim();
    this.flashFeedback(given
      ? editorText('This world calls it {name}.', { name: given })
      : editorText('The simulated name is restored.'));
  }

  /** A forest or clearing moves no ground, so its message says what it did
      to the land and where that will show -- or that it fell on the sea,
      where it asks for nothing. */
  flashWoodland(operation, name, tail = '') {
    if (operation.affect === 'sea') {
      this.flashProblem(editorText('{name} set to affect the sea changes nothing — trees grow on land. Undo takes the stroke back.', { name }));
      return;
    }
    const area = this.live?.woodlandAreaKm2?.(operation);
    if (area === undefined || area === null) {
      this.flashFeedback(editorText('{name} painted{tail} · the woodland grows after {review}; {look} previews it.',
        { name, tail, ...editorButtonNames() }));
      return;
    }
    if (!(area > 0)) {
      this.flashProblem(editorText('{name} over the sea changes nothing — trees grow on land. Undo takes the stroke back.', { name }));
      return;
    }
    const values = { name, area: editorDisplayUnit('area-km2', area, 0), tail, ...editorButtonNames() };
    this.flashFeedback(operation.tool === 'forest'
      ? editorText('{name} painted on {area} of land, hatched green on the map{tail}. The woodland grows after {review}; {look} previews it.', values)
      : editorText('{name} painted on {area} of land, hatched brown on the map{tail}. The forest opens after {review}; {look} previews it.', values));
  }

  /* ----- straight lines and filled polygons ------------------------------

     A tester building a floating city needed walls that were straight and
     platforms with corners, which a hand on a trackpad cannot draw. Both are
     ordinary stroke records. A straight line is a stroke whose points run
     evenly along a line straight on the sheet the author is drawing on
     (whatever its projection), so the brush sweeps it exactly as a steady
     hand would. A polygon is a stroke that fills the shape its corners
     outline (fill: "polygon", world/sculpt_stroke.py), feathered inward using
     radius and hardness for new edits, with the
     same brush: Raise lifts it, Flatten levels it, Forest plants it. */

  /** The map sheet on screen, for turning points into places and back. */
  sheetRect() {
    const img = document.getElementById('active-map-img');
    if (!img || !window.AtlasMapGeometry) return null;
    return window.AtlasMapGeometry.geoRectForImage(
      img, editorAppBridge().currentGeoFrame?.() || null);
  }

  /** Snap the endpoint's compass bearing to the nearest 15 degrees and hold
      it: due east and west stay on the anchor's parallel, due north and
      south on its meridian, on any projection. The bearing is the rhumb
      line's, the one a drag along a parallel actually has; a great circle's
      starting bearing turned a line at 45 deg N into one ending at 46.5 deg N.
      The stroke still follows a straight line on the displayed sheet. */
  snapAngle(anchor, point) {
    const geometry = window.AtlasMapGeometry;
    const rect = this.sheetRect();
    if (!rect || !geometry || Math.abs(anchor.lat) >= 90) return point;
    const separation = geometry.centralAngleRadians(anchor, point);
    const line = geometry.rhumbLine(anchor, point);
    // Coincident and antipodal endpoints have no unique bearing.
    if (!(separation > 1e-10) || Math.PI - separation < 1e-10 || !line) return point;
    const snappedBearing = Math.round(line.bearing / 15) * 15;
    const distance = line.distance;
    const at = length => geometry.rhumbDestination(anchor, snappedBearing, length);
    const visible = candidate => {
      const projected = geometry.latLonToPoint(rect, candidate.lat, candidate.lon);
      const back = projected && geometry.pointToLatLon(rect, projected.x, projected.y);
      return back && geometry.centralAngleRadians(candidate, back) < 1e-7;
    };
    let snapped = at(distance);
    // A capped projection can hide the requested endpoint. Shorten along
    // the same bearing instead of clamping its latitude and changing the turn.
    if (!visible(snapped)) {
      let low = 0, high = distance;
      for (let k = 0; k < 40; k += 1) {
        const mid = (low + high) / 2;
        if (visible(at(mid))) low = mid; else high = mid;
      }
      snapped = at(low);
    }
    return snapped;
  }

  /** Points from `a` to `b`, straight on the sheet as drawn, no further
      apart on the ground than the brush's paint spacing. */
  straightLineNodes(a, b) {
    const rect = this.sheetRect();
    const geometry = window.AtlasMapGeometry;
    const start = rect && geometry.latLonToPoint(rect, a.lat, a.lon);
    const end = rect && geometry.latLonToPoint(rect, b.lat, b.lon);
    const round = point => ({ lat: Math.round(point.lat * 1000) / 1000,
      lon: Math.round(point.lon * 1000) / 1000, p: 1 });
    if (!start || !end) return [round(a)];
    const at = t => geometry.pointToLatLon(rect, start.x + (end.x - start.x) * t,
      start.y + (end.y - start.y) * t, { clamp: true });
    const planet = this.live?.grid?.radiusKm || this.currentPlanetRadiusKm() || 6371;
    // The ground the line covers, measured along it on the sheet.
    const probe = [];
    for (let k = 0; k <= 64; k += 1) { const point = at(k / 64); if (point) probe.push(point); }
    const km = probe.length > 1 ? geometry.pathDistanceKm(probe, planet) : 0;
    const spacing = this.paintSpacingKm();
    if (km < spacing * 0.25) return [round(a)];
    const limit = (window.AtlasSculptEngine?.MAX_STROKE_NODES || 1500) - 1;
    const count = Math.max(1, Math.min(limit, Math.ceil(km / spacing)));
    const nodes = [];
    for (let k = 0; k <= count; k += 1) {
      const point = k === 0 ? a : k === count ? b : at(k / count);
      if (!point) continue;
      const node = round(point);
      const last = nodes[nodes.length - 1];
      if (!last || last.lat !== node.lat || last.lon !== node.lon) nodes.push(node);
    }
    return nodes;
  }

  beginStraightLine(event, point) {
    if (!this.liveReadyForBrush()) return;
    const tool = this.effectiveBrushTool();
    const template = this.brushStrokeTemplate(tool, point);
    if (!template) return;
    const anchor = { lat: point.lat, lon: point.lon };
    this.gesture = { tool, phase: 'line', template, anchor, current: anchor,
      anchorClient: { x: event.clientX, y: event.clientY } };
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  finishStraightLine() {
    const gesture = this.gesture;
    this.gesture = null;
    this.suppressNextMapClick();
    if (!gesture || !this.live?.ready) return;
    this.live.beginStroke(gesture.template);
    for (const node of this.straightLineNodes(gesture.anchor, gesture.current)) {
      this.live.addNode(node);
    }
    this.refreshImmediatePreview();
    this.keepStroke(gesture.tool, this.live.endStroke(), 'line');
  }

  /** Close a brush polygon: one filled stroke of the tool it was begun with. */
  fillPolygon(gesture) {
    const corners = gesture.points.map(point => ({ lat: point.lat, lon: point.lon }));
    if (gesture.tool === 'land') {
      this.addDrawnIsland(corners);
      return;
    }
    if (!this.live?.ready) return;
    if (!window.AtlasSculptEngine?.polygonCorners?.(corners)) {
      this.flashFeedback(editorText(editorOpenDisc()
        ? 'A filled polygon cannot go all the way round the hub'
        : editorFlatSheet()
          ? 'A filled polygon cannot go all the way round the sheet'
          : 'A filled polygon cannot go all the way round a pole'));
      return;
    }
    if (gesture.tool === 'built-island') {
      this.addBuiltIsland(corners);
      return;
    }
    if (gesture.tool === 'coast-lasso') {
      const record = window.AtlasSculptPreview.coastLassoRecord(corners, this.coastLassoSettings());
      this.recordOperation('elevation_nudges', record);
      this.flashFeedback(editorText('Coast lasso'));
      this.updateToolControls();
      return;
    }
    const template = this.brushStrokeTemplate(gesture.tool, corners[0]);
    if (!template) return;
    delete template.pressure;
    const record = { ...template, fill: 'polygon', polygon_falloff: 'inward-v1', path: corners };
    this._lastFill = { tool: gesture.tool, record: this.recordOperation('elevation_nudges', record) };
    this.keepMirrored('elevation_nudges', this._lastFill.record);
    const profile = window.AtlasSculptPreview.toolProfile(gesture.tool);
    // The limit, if any, was beside the pointer while the shape was drawn
    // and stays in the panel; the message over the map keeps to the record.
    this.flashFeedback(editorText('{name} · filled polygon, {count} corners', { name: editorText(profile.name), count: corners.length }));
    this.updateToolControls();
    this.scheduleBrushCursor();
  }

  /* ----- archipelago (world/archipelago.py) -----------------------------

     One press-drag over the sea samples a line or arc (or a painted cluster)
     and stages one mode-'archipelago' record. The live terrain draws the
     same geometric islands the JS engine (web/sculpt-engine.js) will send to
     the rebuild, and the controls update that staged record and its preview
     in place so changing the look or seed never adds another edit. */

  archipelagoLookLabel(look) {
    return editorText(({ volcanic: 'Volcanic', skerries: 'Skerries',
      atolls: 'Atolls', fragments: 'Fragments' })[look] || 'Volcanic');
  }

  archipelagoDefaults() {
    return ({
      volcanic: { count: 7, min: 60, max: 180, shelf: 55 },
      skerries: { count: 20, min: 24, max: 60, shelf: 70 },
      atolls: { count: 10, min: 32, max: 80, shelf: 70 },
      fragments: { count: 6, min: 70, max: 200, shelf: 45 },
    });
  }

  archipelagoSettings() {
    const value = id => Number(document.getElementById(id)?.value);
    const integer = (number, low, high, fallback) => Number.isFinite(number)
      ? Math.max(low, Math.min(high, Math.round(number))) : fallback;
    const look = document.getElementById('editor-archipelago-look')?.value || 'volcanic';
    const follow = document.getElementById('editor-archipelago-follow')?.value || 'arc';
    const count = integer(value('editor-archipelago-count'), 1, 80, 7);
    let min = Number.isFinite(value('editor-archipelago-min'))
      ? Math.round(value('editor-archipelago-min')) : 60;
    let max = Number.isFinite(value('editor-archipelago-max'))
      ? Math.round(value('editor-archipelago-max')) : 180;
    min = Math.max(4, Math.min(800, min));
    max = Math.max(min, Math.min(800, max));
    const spacing = Number.isFinite(value('editor-archipelago-spacing'))
      ? Math.max(0.3, Math.min(2.5, Math.round(value('editor-archipelago-spacing') * 10) / 10)) : 1;
    const shelfPct = Number.isFinite(value('editor-archipelago-shelf'))
      ? Math.max(0, Math.min(100, Math.round(value('editor-archipelago-shelf')))) : 55;
    const seedRaw = value('editor-archipelago-seed');
    const seed = Number.isFinite(seedRaw)
      ? Math.max(0, Math.min(4294967295, Math.trunc(seedRaw))) : 1;
    return { look: ['volcanic', 'skerries', 'atolls', 'fragments'].includes(look) ? look : 'volcanic',
      follow: ['arc', 'line', 'cluster'].includes(follow) ? follow : 'arc',
      count, min_size_km: min, max_size_km: max, spacing,
      shelf_amount: shelfPct / 100, seed };
  }

  renderArchipelagoControls() {
    const settings = this.archipelagoSettings();
    const set = (id, text) => {
      const node = document.getElementById(id);
      if (node) node.textContent = text;
    };
    const count = document.getElementById('editor-archipelago-count');
    if (count && document.activeElement !== count) count.value = String(settings.count);
    set('editor-archipelago-count-val', String(settings.count));
    set('editor-archipelago-density-val', `${Math.max(0, Math.min(100,
      Math.round((settings.count - 4) / 12 * 100)))}%`);
    const min = document.getElementById('editor-archipelago-min');
    if (min && document.activeElement !== min) min.value = String(settings.min_size_km);
    const max = document.getElementById('editor-archipelago-max');
    if (max && document.activeElement !== max) max.value = String(settings.max_size_km);
    set('editor-archipelago-min-val', editorDisplayUnit('distance-km', settings.min_size_km, 0));
    set('editor-archipelago-max-val', editorDisplayUnit('distance-km', settings.max_size_km, 0));
    set('editor-archipelago-spacing-val', `${settings.spacing.toFixed(1)}×`);
    set('editor-archipelago-shelf-val', `${Math.round(settings.shelf_amount * 100)}%`);
    const density = document.getElementById('editor-archipelago-density');
    if (density && document.activeElement !== density) {
      density.value = String(Math.max(0, Math.min(100,
        Math.round((settings.count - 4) / 12 * 100))));
    }
  }

  applyArchipelagoLookDefaults() {
    const look = document.getElementById('editor-archipelago-look')?.value || 'volcanic';
    const d = this.archipelagoDefaults()[look] || this.archipelagoDefaults().volcanic;
    const put = (id, value) => {
      const node = document.getElementById(id);
      if (node && document.activeElement !== node) node.value = String(value);
    };
    put('editor-archipelago-count', d.count);
    put('editor-archipelago-min', d.min);
    put('editor-archipelago-max', d.max);
    put('editor-archipelago-shelf', d.shelf);
    const density = document.getElementById('editor-archipelago-density');
    if (density) density.value = String(Math.max(0, Math.min(100, Math.round((d.count - 4) / 12 * 100))));
  }

  archipelagoOperation(points) {
    const settings = this.archipelagoSettings();
    const path = (points || []).map(point => ({
      lat: Math.round(Number(point.lat) * 10000) / 10000,
      lon: Math.round(Number(point.lon) * 10000) / 10000,
    })).filter(point => Number.isFinite(point.lat) && Number.isFinite(point.lon));
    if (!path.length) return null;
    // A single click grows a cluster; a dragged stroke follows the chosen
    // arc, straight line or cluster around its middle.
    const follow = path.length < 2 ? 'cluster' : settings.follow;
    return { mode: 'archipelago', path, look: settings.look, follow,
      count: settings.count, min_size_km: settings.min_size_km,
      max_size_km: settings.max_size_km, spacing: settings.spacing,
      shelf_amount: settings.shelf_amount, seed: settings.seed,
      label: 'archipelago' };
  }

  archipelagoControlsChanged(changed = '') {
    const density = document.getElementById('editor-archipelago-density');
    const count = document.getElementById('editor-archipelago-count');
    if (changed === 'editor-archipelago-density' && density) {
      const value = Math.max(0, Math.min(100, Number(density.value) || 0));
      const next = Math.max(1, Math.min(80, Math.round(4 + 12 * value / 100)));
      if (count) count.value = String(next);
    } else if (changed === 'editor-archipelago-count' && count && density) {
      const value = Math.max(1, Math.min(80, Number(count.value) || 1));
      density.value = String(Math.max(0, Math.min(100, Math.round((value - 4) / 12 * 100))));
    }
    const min = document.getElementById('editor-archipelago-min');
    const max = document.getElementById('editor-archipelago-max');
    if (min && max) {
      let low = Number(min.value), high = Number(max.value);
      if (changed === 'editor-archipelago-min' && low > high) { high = low; max.value = String(high); }
      if (changed === 'editor-archipelago-max' && high < low) { low = high; min.value = String(low); }
    }
    this.renderArchipelagoControls();
    if (this.gesture?.tool === 'archipelago') {
      this.refreshArchipelagoDraft();
      return;
    }
    if (this.activeTool === 'archipelago' && this.archipelagoLastId) {
      const row = (this.pendingEdits.elevation_nudges || []).find(operation =>
        operation.id === this.archipelagoLastId && operation.mode === 'archipelago');
      if (row) {
        const settings = this.archipelagoSettings();
        const follow = (row.path?.length || 0) < 2 ? 'cluster' : settings.follow;
        Object.assign(row, { look: settings.look, follow, count: settings.count,
          min_size_km: settings.min_size_km, max_size_km: settings.max_size_km,
          spacing: settings.spacing, shelf_amount: settings.shelf_amount, seed: settings.seed });
        // Keep Undo/Redo's saved copy in step with the record changed in
        // place, so Redo restores the look and seed the author last saw.
        for (const step of this.history) {
          if (step.type === 'pending-add' && step.value?.id === row.id) {
            step.value = structuredClone(row);
          }
        }
        this.syncLive();
        this.renderPendingList();
        this.refreshImmediatePreview();
      } else {
        this.archipelagoLastId = null;
      }
    }
  }

  beginArchipelagoDrag(event, point) {
    if (!this.liveReadyForBrush()) return;
    const first = { lat: Math.round(Number(point.lat) * 10000) / 10000,
      lon: Math.round(Number(point.lon) * 10000) / 10000 };
    this.gesture = { tool: 'archipelago', phase: 'archipelago',
      points: [first], anchor: first, current: first,
      anchorClient: { x: event.clientX, y: event.clientY },
      lastClient: { x: event.clientX, y: event.clientY } };
    this.archipelagoLastId = null;
    this.pointerCoordinate = point;
    this.suppressNextMapClick();
    this.updateToolControls();
    this.refreshArchipelagoDraft();
  }

  dragArchipelagoStroke(event) {
    const gesture = this.gesture;
    if (!gesture || gesture.tool !== 'archipelago') return;
    const point = this.mapCoordinate(event, true);
    if (!point) return;
    this.pointerCoordinate = point;
    const lastClient = gesture.lastClient;
    if (!lastClient || Math.hypot(event.clientX - lastClient.x, event.clientY - lastClient.y) >= 4) {
      const last = gesture.points[gesture.points.length - 1];
      const next = { lat: Math.round(Number(point.lat) * 10000) / 10000,
        lon: Math.round(Number(point.lon) * 10000) / 10000 };
      if (!last || Math.abs(last.lat - next.lat) > 1e-7 || Math.abs(last.lon - next.lon) > 1e-7) {
        if (gesture.points.length < 240) gesture.points.push(next);
      }
      gesture.lastClient = { x: event.clientX, y: event.clientY };
    }
    gesture.current = { lat: point.lat, lon: point.lon };
    this.refreshArchipelagoDraft();
  }

  refreshArchipelagoDraft() {
    if (this._archipelagoFrame) return;
    this._archipelagoFrame = requestAnimationFrame(() => {
      this._archipelagoFrame = 0;
      if (!this.live?.ready || this.gesture?.tool !== 'archipelago') return;
      const operation = this.archipelagoOperation(this.gesture.points);
      if (!operation) return;
      this.live.showDraft(operation);
      this.renderPreviewSummary();
      this.updateWorkflow();
    });
  }

  finishArchipelagoStroke() {
    const gesture = this.gesture;
    this.gesture = null;
    this.suppressNextMapClick();
    this.live?.dropDraft?.();
    if (!gesture?.points?.length) { this.updateToolControls(); return; }
    const operation = this.archipelagoOperation(gesture.points);
    if (!operation) { this.updateToolControls(); return; }
    const prepared = this.recordOperation('elevation_nudges', operation);
    this.archipelagoLastId = prepared.id;
    this.syncLive();
    const settings = this.archipelagoSettings();
    this.flashFeedback(editorText('{look} archipelago · {count} islands · change the look, controls or Reroll to redraw it',
      { look: this.archipelagoLookLabel(settings.look), count: settings.count }));
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  cancelArchipelagoStroke() {
    this.gesture = null;
    this.suppressNextMapClick();
    this.live?.dropDraft?.();
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  /* ----- islands from an SVG drawing (web/svg-islands.js) -------------- */

  /** Read the drawing the author chose; its islands wait to be placed. */
  async readSvgIslands(file) {
    const status = document.getElementById('editor-island-svg-status');
    const say = text => { if (status) status.textContent = text; };
    try {
      if (file.size > (window.AtlasSvgIslands?.MAX_BYTES || 8 * 1024 * 1024)) {
        throw new Error(editorText('This SVG is too large to read as islands (over 8 MB).'));
      }
      const reading = window.AtlasSvgIslands.readSvg(await file.text(), document);
      this.svgIslands = { ...reading, name: file.name };
      const left = reading.skipped || {};
      const out = [
        left.holes ? (left.holes === 1 ? editorText('1 shape inside another')
          : editorText('{count} shapes inside another', { count: left.holes })) : '',
        left.open ? (left.open === 1 ? editorText('1 open line')
          : editorText('{count} open lines', { count: left.open })) : '',
        left.specks ? (left.specks === 1 ? editorText('1 speck')
          : editorText('{count} specks', { count: left.specks })) : '',
        left.over ? editorText('{count} past the first {limit}', { count: left.over, limit: window.AtlasSvgIslands.MAX_ISLANDS }) : '',
      ].filter(Boolean);
      const count = reading.rings.length;
      say((count === 1 ? editorText('{name}: 1 island', { name: file.name })
        : editorText('{name}: {count} islands', { name: file.name, count }))
        + (out.length ? ` · ${editorText('left out: {what}', { what: out.join(', ') })}` : ''));
      this.flashFeedback(editorText('Click the map where the drawing goes'));
    } catch (error) {
      this.svgIslands = null;
      say(editorText(error?.message || 'This file is not an SVG drawing CartoVox can read.'));
      this.flashFeedback(editorText(error?.message || 'This file is not an SVG drawing CartoVox can read.'));
    }
    this.updateToolControls();
  }

  /** The size the drawing is placed at with a plain click, in km across. */
  svgIslandAcrossKm() {
    const value = window.AtlasSculptPreview.readMeasure(document.getElementById('editor-island-svg-size'), 400);
    return Number.isFinite(value) && value > 0 ? Math.min(20000, Math.max(1, value)) : 400;
  }

  svgIslandTurnDeg() {
    const value = Number(document.getElementById('editor-island-svg-turn')?.value);
    return Number.isFinite(value) ? ((value % 360) + 360) % 360 : 0;
  }

  beginSvgPlacement(event, point) {
    const focused = document.activeElement;
    if (focused?.closest?.('input, textarea, select')) focused.blur();
    this.gesture = {
      tool: 'land', phase: 'svg',
      anchor: { lat: point.lat, lon: point.lon },
      anchorClient: { x: event.clientX, y: event.clientY },
      currentClient: { x: event.clientX, y: event.clientY },
      dragged: false, snap: false, islands: [],
    };
    this.gesture.islands = this.svgPlacement(this.gesture);
    this.pointerCoordinate = point;
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  /** Each island's corners where the press puts them: the typed size and
      turn for a click; for a drag, the pointer is a corner of the drawing's
      longer side away from its centre, and the drag's bearing its turn. */
  svgPlacement(gesture) {
    const planet = this.live?.grid?.radiusKm || this.currentPlanetRadiusKm() || 6371;
    let across = this.svgIslandAcrossKm();
    let turn = this.svgIslandTurnDeg();
    if (gesture.dragged) {
      const rect = this.sheetRect();
      const geometry = window.AtlasMapGeometry;
      const place = rect && geometry.pointToLatLon(rect, gesture.currentClient.x, gesture.currentClient.y, { clamp: true });
      if (place) {
        across = Math.max(1, 2 * (geometry.greatCircleDistanceKm(gesture.anchor, place, planet) || 0));
        const dx = gesture.currentClient.x - gesture.anchorClient.x;
        const dy = gesture.currentClient.y - gesture.anchorClient.y;
        turn = ((Math.atan2(dx, -dy) * 180 / Math.PI) + 360) % 360;
        if (gesture.snap) turn = (Math.round(turn / 15) * 15) % 360;
      }
    }
    gesture.acrossKm = across;
    gesture.turnDeg = turn;
    return window.AtlasSvgIslands.place(this.svgIslands, {
      lat: gesture.anchor.lat, lon: gesture.anchor.lon, acrossKm: across, turnDeg: turn, radiusKm: planet,
    });
  }

  /** Raise the drawing's islands where the press left them: one drawn
      island each, so Exact shape, Undo and the Edits list treat them alike. */
  finishSvgPlacement() {
    const gesture = this.gesture;
    if (gesture?.phase !== 'svg') return;
    const islands = this.svgPlacement(gesture);
    this.gesture = null;
    this.suppressNextMapClick();
    this.refreshImmediatePreview();
    let raised = 0;
    let refused = 0;
    // Overwriting, the drawing's islands share a group so that none clears
    // its neighbour (world/crisp_coasts.overwrite_group).
    const group = `svg_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
    for (const corners of islands) {
      if (this.addDrawnIsland(corners, { group })) raised += 1; else refused += 1;
    }
    if (gesture.dragged) {
      const size = document.getElementById('editor-island-svg-size');
      const turn = document.getElementById('editor-island-svg-turn');
      if (size) window.AtlasSculptPreview.measureInput(size, 'distance-km', Math.round(gesture.acrossKm), 1, 20000);
      if (turn) turn.value = String(Math.round(gesture.turnDeg));
    }
    this.flashFeedback(refused
      ? editorText('{count} islands from {name}; {refused} could not be raised there', { count: raised, name: this.svgIslands?.name || 'SVG', refused })
      : (raised === 1 ? editorText('1 island from {name}', { name: this.svgIslands?.name || 'SVG' })
        : editorText('{count} islands from {name}', { count: raised, name: this.svgIslands?.name || 'SVG' })));
    this.updateToolControls();
  }

  /** An island raised inside the corners the author drew, with its edge
      exact when Exact shape is ticked (world/crisp_coasts.py). */
  addDrawnIsland(corners, options = {}) {
    if (!window.AtlasSculptEngine?.polygonCorners?.(corners)) {
      this.flashFeedback(editorText(editorOpenDisc()
        ? 'A drawn island cannot go all the way round the hub'
        : editorFlatSheet()
          ? 'A drawn island cannot go all the way round the sheet'
          : 'A drawn island cannot go all the way round a pole'));
      return null;
    }
    const record = window.AtlasSculptPreview.drawnIslandRecord(corners, {
      summitM: this.brushIntensityM, crisp: this.islandCrisp(),
      overwrite: this.brushOverwrite, group: options.group,
      planetRadiusKm: this.live?.grid?.radiusKm || this.currentPlanetRadiusKm() || 6371,
    });
    if (!record) {
      this.flashFeedback(editorText('A drawn polygon needs at least three corners'));
      return null;
    }
    const prepared = this.recordOperation('elevation_nudges', record);
    this.keepMirrored('elevation_nudges', prepared);
    this.flashFeedback(record.crisp
      ? editorText('Island · {count} corners · exact shape', { count: record.polygon.length })
      : editorText('Island · {count} corners', { count: record.polygon.length }));
    this.updateToolControls();
    return prepared;
  }

  /* ----- built islands (world/built_islands.py) ------------------------

     One record per island: the outline the author drew, its height and its
     name. Freehand draws round the outline; the polygon shapes give circles,
     rectangles and clicked corners. The Edits list moves and resizes one by
     replacing the record, so Undo and the rebuild review see one change. */

  /** The height and name typed in the Built island controls. */
  builtIslandOptions() {
    return {
      heightM: document.getElementById('editor-built-height')?.value,
      name: document.getElementById('editor-built-name')?.value || '',
      crisp: document.getElementById('editor-built-straight')?.checked !== false,
    };
  }

  /* The Built island tool's own record, whether drawn with the tool or
     described as a region ("a built island of stone"): the described one
     brings its height and name, and leaves the tool's controls alone. */
  addBuiltIsland(corners, options = null) {
    const preview = window.AtlasSculptPreview;
    const record = preview.builtIslandRecord(corners, options || this.builtIslandOptions());
    if (!record) {
      this.flashFeedback(editorText('A drawn polygon needs at least three corners'));
      return null;
    }
    const prepared = this.recordOperation('elevation_nudges', record);
    this.live?.adoptId?.(prepared);
    if (options) return prepared;
    const name = document.getElementById('editor-built-name');
    if (name) name.value = '';
    this.flashFeedback(editorText('Built island · {count} corners · {height} above the sea', {
      count: record.polygon.length,
      height: editorDisplayUnit('length-m', record.height_m, 0),
    }));
    this.updateToolControls();
    this.scheduleBrushCursor();
    return prepared;
  }

  /** Draw round an outline: corners follow the pointer, a few
      pixels apart, and releasing closes the shape. */
  beginOutline(event, point) {
    if (!this.liveReadyForBrush()) return;
    const digits = this.activeTool === 'coast-lasso' ? 6 : 4;
    const corner = { lat: Number(point.lat.toFixed(digits)), lon: Number(point.lon.toFixed(digits)) };
    this.gesture = { tool: this.activeTool, phase: 'outline', points: [corner], digits,
      current: corner, lastClient: { x: event.clientX, y: event.clientY } };
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  addOutlineCorner(event, point) {
    const gesture = this.gesture;
    if (gesture?.phase !== 'outline') return;
    if (Math.hypot(event.clientX - gesture.lastClient.x,
      event.clientY - gesture.lastClient.y) < OUTLINE_STEP_PX) return;
    gesture.lastClient = { x: event.clientX, y: event.clientY };
    gesture.points.push({ lat: Number(point.lat.toFixed(gesture.digits)),
      lon: Number(point.lon.toFixed(gesture.digits)) });
    this.updateToolControls();
  }

  finishOutline() {
    const gesture = this.gesture;
    this.gesture = null;
    this.suppressNextMapClick();
    this.refreshImmediatePreview();
    let points = gesture?.points || [];
    if (points.length < 3) {
      this.flashFeedback(gesture?.tool === 'coast-lasso'
        ? editorText('Drag around the coast to draw a loop. Release to stage it.')
        : editorText('Drag round the outline of the island to draw it'));
      this.updateToolControls();
      return;
    }
    // A kept area holds at most 200 corners (world/terrain_protection.py);
    // a long outline keeps evenly spaced ones.
    if (points.length > OUTLINE_MAX_CORNERS) {
      const step = points.length / OUTLINE_MAX_CORNERS;
      points = Array.from({ length: OUTLINE_MAX_CORNERS },
        (_, k) => points[Math.floor(k * step)]);
    }
    this.fillPolygon({ tool: gesture.tool, points });
  }

  /** Where the record lives: a pending edit, or an applied one. */
  builtIslandAt(target) {
    if (target?.bucket === 'pending') {
      return (this.pendingEdits.elevation_nudges || []).find(row => row.id === target.id) || null;
    }
    return this.appliedEdits.find(row => String(row.id) === String(target?.id)) || null;
  }

  replaceBuiltIsland(target, next, message) {
    if (!next) {
      this.flashProblem(editorText(editorOpenDisc()
        ? 'That would take the island over the hub or the rim'
        : editorFlatSheet()
          ? 'That would take the island over an edge of the sheet'
          : 'That would take the island over a pole'));
      return;
    }
    if (target.bucket === 'pending') {
      const rows = this.pendingEdits.elevation_nudges || [];
      const index = rows.findIndex(row => row.id === target.id);
      if (index < 0) return;
      const before = structuredClone(rows[index]);
      rows[index] = next;
      this.history.push({ type: 'pending-replace', bucket: 'elevation_nudges',
        id: target.id, before, after: structuredClone(next) });
      this.redoStack = [];
      this.updateEditsBadge();
      this.syncLive();
      this.flashFeedback(message);
      return;
    }
    this.updateAppliedDraft(this.appliedEdits.map(row =>
      (String(row.id) === String(target.id) ? next : row)), message);
    this.refreshImmediatePreview();
  }

  /** Arm a move: the next click on the map is the island's new middle. */
  beginBuiltIslandMove(target) {
    if (!this.builtIslandAt(target)) return;
    this.movingBuiltIsland = target;
    this.flashFeedback(editorText('Click the map where the middle of the island should go (Esc cancels)'));
    const container = document.getElementById('map-container');
    if (container) container.style.cursor = 'move';
  }

  placeMovedBuiltIsland(point) {
    const target = this.movingBuiltIsland;
    this.movingBuiltIsland = null;
    this.updateCursor();
    const operation = this.builtIslandAt(target);
    if (!operation) return;
    this.replaceBuiltIsland(target,
      window.AtlasSculptPreview.moveBuiltIsland(operation, point),
      editorText('Moved the built island'));
  }

  resizeBuiltIsland(target, factor) {
    const operation = this.builtIslandAt(target);
    if (!operation) return;
    this.replaceBuiltIsland(target,
      window.AtlasSculptPreview.scaleBuiltIsland(operation, factor),
      factor > 1 ? editorText('Made the built island larger')
        : editorText('Made the built island smaller'));
  }

  /** Move, Larger and Smaller for one built-island row. */
  builtIslandButtons(target) {
    return [['move', 'Move', 'Click the map to move this island'],
      ['grow', 'Larger', 'Make this island a quarter larger'],
      ['shrink', 'Smaller', 'Make this island a fifth smaller']].map(([action, label, tip]) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'sculpt-pending-action';
      button.dataset.builtAction = action;
      button.dataset.builtBucket = target.bucket;
      button.dataset.builtId = String(target.id);
      button.textContent = editorText(label);
      button.title = editorText(tip);
      return button;
    });
  }

  handleBuiltIslandButton(button) {
    const target = { bucket: button.dataset.builtBucket, id: button.dataset.builtId };
    const action = button.dataset.builtAction;
    if (action === 'move') this.beginBuiltIslandMove(target);
    else this.resizeBuiltIsland(target, action === 'grow' ? 1.25 : 0.8);
  }

  /* ----- moved islands (world/island_moves.py) -------------------------

     Click a landmass to pick it up: its outline is traced from the saved
     ground, one cell out from the coast. Drag it and the live terrain
     shows it where the rebuild will set it down -- carried along a great
     circle, so it keeps its shape and its true size -- and the round
     handle turns it. Releasing adds one record, or replaces the one being
     adjusted, so Undo and the rebuild review see one change. */

  /** Each outline where the record sets it down. */
  movedOutlines(record) {
    const engine = window.AtlasSculptEngine;
    const matrix = engine.moveOf(record);
    return this.moveOutlines(record)
      .map(outline => outline.map(point => engine.movePoint(matrix, point.lat, point.lon)));
  }

  /** Whether a move carries its whole chain rather than one island of it. */
  isChainMove(record) {
    const id = record?.family_selection?.id;
    return Boolean(id) && !String(id).includes(':');
  }

  /** Every outline a move carries, where the islands stood: the gripped
      one, or each island of the chain. */
  moveOutlines(record) {
    const selection = record.family_selection;
    if (!selection || !this.live?.grid) return [record.polygon || []];
    const { grid } = this.live;
    const key = [selection.id, grid.w, grid.h, selection.runs.length,
      selection.runs[0], selection.runs.at(-1)].join('|');
    if (this._chainOutlines?.key !== key) {
      this._chainOutlines = { key,
        outlines: window.AtlasSculptEngine.selectionOutlines(grid, selection) };
    }
    const { outlines } = this._chainOutlines;
    return outlines.length ? outlines : [record.polygon || []];
  }

  /** The turning handle: out beyond the island's farthest corner, north of
      where it now stands (south near the north pole), turned with it. */
  islandTurnHandle(record) {
    // A landmass round the world moves north, south, east or west only.
    if (record.wraps) return null;
    const engine = window.AtlasSculptEngine;
    const geometry = window.AtlasMapGeometry;
    let reach = 0;
    for (const corner of this.moveOutlines(record).flat()) {
      reach = Math.max(reach, geometry.greatCircleDistanceKm(record.source, corner, 180 / Math.PI) || 0);
    }
    const out = Math.min(60, reach * 1.2 + 1);
    const { lat, lon } = record.target;
    const ahead = lat + out <= 89.5 ? lat + out : lat - out;
    const turn = engine.moveRotation(record.target, record.target, record.rotation_deg || 0);
    return engine.movePoint(turn, ahead, lon);
  }

  /** The pending move whose island stands under a point, if any. */
  pendingIslandMoveAt(point) {
    return (this.pendingEdits.elevation_nudges || []).find(operation => {
      if (operation.mode !== 'island_move' || operation.enabled === false) return false;
      return this.insideMovedIsland(operation, point);
    }) || null;
  }

  renderChainOptions() {
    const options = document.getElementById('editor-chain-options');
    if (options) {
      options.hidden = !(this.live?.families?.some(member => member.runs.length)
        || (this.pendingEdits?.elevation_nudges || []).some(op => op.mode === 'archipelago' && op.enabled !== false));
    }
  }

  /** An island picked up but not moved yet is picked up again at the new
      scope, so choosing Whole chain takes its chain without another click. */
  changeChainScope() {
    const held = this.islandMove;
    const at = held && !held.target ? held.at : null;
    this.releaseIslandMove();
    if (at) this.pickIslandAt(at);
    this.refreshImmediatePreview();
  }

  /** The polygon is the grip. Only the saved member cells travel. */
  pickChain(record, point, members) {
    const grid = this.live.grid;
    const cell = window.AtlasSculptEngine.cellIndexAt(grid, point.lat, point.lon);
    const picked = members.find(member => member.runs.some(([a, n]) => a <= cell && cell < a + n));
    const scope = document.getElementById('editor-chain-scope')?.value || 'one';
    if (!picked) {
      if (scope === 'one' || !members.some(m => m.runs.length)) return true;
      this.flashProblem(editorText('Pick an island in a chain.'));
      return false;
    }
    // Drawn before chains were kept, and one of them carried off since: the
    // others cannot be told apart, so this one goes alone.
    if (picked.status === 'unknown') return true;
    const chain = scope === 'group';
    const selected = chain ? members.filter(m => m.group === picked.group) : [picked];
    if (selected.some(m => m.status === 'joined')) {
      this.flashProblem(editorText('This chain touches other land. Separate it with Paint sea and rebuild first.'));
      return false;
    }
    const runs = selected.flatMap(m => m.runs).sort((a, b) => a[0] - b[0]);
    record.family_selection = { id: chain ? picked.group : picked.id, detach: scope === 'detach',
      width: grid.w, height: grid.h, runs };
    let area = 0;
    for (const [start, count] of runs) {
      for (let i = start; i < start + count; ++i) area += grid.cellAreaKm2[Math.floor(i / grid.w)];
    }
    record.area_km2 = Math.round(area);
    return true;
  }

  /** Whether the island under a point is of a chain that cannot be told from
      its stroke any more (world/island_families.py from_strokes). */
  unknownChainAt(point, members) {
    const cell = window.AtlasSculptEngine.cellIndexAt(this.live.grid, point.lat, point.lon);
    return members.some(member => member.status === 'unknown'
      && member.runs.some(([start, count]) => start <= cell && cell < start + count));
  }

  /** Pick up the landmass under a point from the ground the edits make. */
  pickIslandAt(point) {
    if (!this.liveReadyForBrush()) return false;
    const engine = window.AtlasSculptEngine;
    const { field, families } = this.live.islandGround();
    const trace = engine.traceLandmass(this.live.grid, field, point.lat, point.lon);
    if (trace.error === 'sea') {
      this.flashFeedback(editorText('Click on land to pick up an island'));
      return false;
    }
    if (trace.error === 'wraps') {
      this.flashProblem(editorText('This coastline has no single move outline. Use Paint sea to separate the land, then move each part.'));
      return false;
    }
    const record = window.AtlasSculptPreview.islandMoveRecord(trace);
    if (!record || !this.pickChain(record, point, families)) return false;
    this.islandMove = { record, target: null, at: { lat: point.lat, lon: point.lon } };
    const area = editorDisplayUnit('area-km2', record.area_km2, 0);
    const chain = record.family_selection;
    if (chain && !chain.detach) {
      const group = chain.id.split(':')[0];
      const count = families.filter(m => m.group === group && m.runs.length).length;
      if (count > 1) {
        this.flashFeedback(this.isChainMove(record)
          ? editorText('Picked up a chain of {count} islands, {area} · drag it to move them together', { count, area })
          : editorText('Picked up one island of a chain of {count} · set Move together to Whole chain to move them all', { count }));
        return true;
      }
    }
    if (!chain && this.unknownChainAt(point, families)) {
      this.flashFeedback(editorText('Picked up one island of {area}, by itself. This chain was drawn before CartoVox kept chains together and one of its islands has moved since. Rebuild the world and the whole chain can move.', { area }));
      return true;
    }
    // Round the world it has no middle to turn about: say so, not just hide the handle.
    this.flashFeedback(record.wraps
      ? editorText('Picked up {area} of land that reaches all the way round the world · drag it north, south, east or west; it cannot be turned', { area })
      : editorText('Picked up an island of {area} · drag it to move it', { area }));
    return true;
  }

  /** Hold one existing move to drag it again: a pending or an applied one. */
  adjustIslandMove(target) {
    const operation = this.builtIslandAt(target);
    if (!operation || operation.mode !== 'island_move') return;
    if (this.activeTool !== 'move-island') this.selectTool('move-island');
    this.islandMove = { record: structuredClone(operation), target };
    if (operation.wraps) {
      this.flashFeedback(editorText('Drag this landmass north, south, east or west to move it again; reaching round the world, it cannot be turned'));
    } else {
      this.flashFeedback(target.bucket === 'applied'
        ? editorText('Drag the island to move it again, or its handle to turn it · the ground follows after the rebuild')
        : editorText('Drag the island to move it again, or its handle to turn it'));
    }
    this.refreshImmediatePreview();
  }

  releaseIslandMove(message = '') {
    if (!this.islandMove) return;
    this.islandMove = null;
    this.syncLive();
    this.refreshImmediatePreview();
    if (message) this.flashFeedback(message);
  }

  beginIslandMove(event, point) {
    const move = this.islandMove;
    let phase = 'island-move';
    const handle = move ? this.islandTurnHandle(move.record) : null;
    if (handle && this.pointerNearCoordinate(event, handle, ISLAND_HANDLE_PX)) {
      phase = 'island-turn';
    } else if (!move || !this.insideMovedIsland(move.record, point)) {
      const pending = this.pendingIslandMoveAt(point);
      if (pending) {
        this.islandMove = { record: structuredClone(pending), target: { bucket: 'pending', id: pending.id } };
      } else if (!this.pickIslandAt(point)) {
        this.releaseIslandMove();
        return;
      }
    }
    const record = this.islandMove.record;
    this.capturePointer(event);
    this.gesture = { tool: 'move-island', phase, anchor: { lat: point.lat, lon: point.lon },
      anchorClient: { x: event.clientX, y: event.clientY },
      startTarget: { ...record.target }, startTurn: Number(record.rotation_deg || 0), moved: false };
    this.refreshImmediatePreview();
  }

  insideMovedIsland(record, point) {
    const engine = window.AtlasSculptEngine;
    const matrix = engine.moveOf(record);
    const home = engine.movePoint(matrix, point.lat, point.lon, true);
    // Any island of a held chain is a grip, not just the one first clicked.
    return engine.moveHolds(record, home.lat, home.lon)
      || engine.insideOutline(record.polygon, home.lat, home.lon);
  }

  dragIslandMove(event) {
    const gesture = this.gesture;
    const record = this.islandMove?.record;
    const point = this.mapCoordinate(event, true);
    if (!record || !point) return;
    this.pointerCoordinate = point;
    if (Math.hypot(event.clientX - gesture.anchorClient.x,
      event.clientY - gesture.anchorClient.y) > GESTURE_MOVE_PX) gesture.moved = true;
    if (!gesture.moved) return;
    const engine = window.AtlasSculptEngine;
    const round = value => Math.round(value * 10000) / 10000;
    if (gesture.phase === 'island-turn') {
      const geometry = window.AtlasMapGeometry;
      const from = geometry.initialBearingDegrees(record.target, gesture.anchor);
      const to = geometry.initialBearingDegrees(record.target, point);
      if (from === null || to === null) return;
      let turn = gesture.startTurn + (to - from);
      if (event.shiftKey) turn = Math.round(turn / 15) * 15;
      turn = ((turn + 180) % 360 + 360) % 360 - 180;
      record.rotation_deg = Math.round(turn * 10) / 10;
    } else {
      // The grip carries the island: the rotation that takes the point
      // pressed to the point under the pointer now takes its middle too (a
      // landmass round the world, the same shift north, south, east or west).
      const drag = record.wraps
        ? { shiftDeg: [point.lat - gesture.anchor.lat, point.lon - gesture.anchor.lon] }
        : engine.moveRotation(gesture.anchor, point, 0);
      const next = engine.movePoint(drag, gesture.startTarget.lat, gesture.startTarget.lon);
      record.target = { lat: round(next.lat), lon: round(next.lon) };
      record.lat = record.target.lat;
      record.lon = record.target.lon;
    }
    this.scheduleIslandPreview();
  }

  scheduleIslandPreview() {
    if (this._islandFrame) return;
    this._islandFrame = requestAnimationFrame(() => {
      this._islandFrame = 0;
      if (this.live?.ready) this.live.setOperations(this.islandMoveLiveOperations());
      this.refreshImmediatePreview();
    });
  }

  /** The pending edits with the island being dragged in place of its record
      (or after them, for a new move). An applied move is in the saved
      ground already, so it is drawn as an outline only. */
  islandMoveLiveOperations() {
    const move = this.islandMove;
    const operations = this.liveOperations();
    if (!move || move.target?.bucket === 'applied') return operations;
    this._islandDraft = (this._islandDraft || 0) + 1;
    const draft = { ...move.record, id: `edit_islanddraft${this._islandDraft}` };
    const index = move.target ? operations.findIndex(row => row.id === move.target.id) : -1;
    if (index >= 0) operations[index] = draft;
    else operations.push(draft);
    return operations;
  }

  finishIslandMove(cancelled = false) {
    const gesture = this.gesture;
    this.gesture = null;
    this.suppressNextMapClick();
    if (this._islandFrame) {
      cancelAnimationFrame(this._islandFrame);
      this._islandFrame = 0;
    }
    const move = this.islandMove;
    if (!move) return;
    if (cancelled || !gesture?.moved) {
      if (gesture) {
        move.record.target = { ...gesture.startTarget };
        move.record.lat = gesture.startTarget.lat;
        move.record.lon = gesture.startTarget.lon;
        move.record.rotation_deg = gesture.startTurn;
      }
      this.syncLive();
      this.refreshImmediatePreview();
      return;
    }
    // A held move whose row was undone or removed meanwhile is a new one.
    if (move.target && !this.builtIslandAt(move.target)) {
      move.target = null;
      delete move.record.id;
    }
    const record = structuredClone(move.record);
    const message = [this.islandMoveSummary(record), ...this.islandMoveWarnings(move)].join(' · ');
    if (!move.target) {
      const prepared = this.recordOperation('elevation_nudges', record);
      move.target = { bucket: 'pending', id: prepared.id };
      move.record = structuredClone(prepared);
      this.syncLive();
      this.flashFeedback(message);
    } else {
      this.replaceBuiltIsland(move.target, record, message);
    }
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  islandMoveName(record) {
    return this.isChainMove(record) ? editorText('Moved island chain') : editorText('Moved island');
  }

  /** "Moved 1,240 km, turned 30°". */
  islandMoveSummary(record) {
    const planet = this.live?.grid?.radiusKm || this.currentPlanetRadiusKm() || 6371;
    const km = window.AtlasMapGeometry.greatCircleDistanceKm(record.source, record.target, planet) || 0;
    const turn = Number(record.rotation_deg || 0);
    const distance = editorDisplayUnit('distance-km', km, 0);
    return turn ? editorText('Moved {distance}, turned {turn}°', { distance, turn: Math.round(turn) })
      : editorText('Moved {distance}', { distance });
  }

  /** What the author should know about where it now stands. */
  islandMoveWarnings(move) {
    const engine = window.AtlasSculptEngine;
    const record = move.record;
    const notes = [];
    const outlines = this.movedOutlines(record);
    const matrix = engine.moveOf(record);
    const live = this.live;
    if (live?.ready && move.target?.bucket !== 'applied') {
      const { grid, saved } = live;
      const chosen = record.family_selection;
      const home = (chosen?.width === grid.w && chosen.height === grid.h
        ? chosen.runs.flatMap(([start, count]) => Array.from({ length: count }, (_, k) => start + k))
        : engine.polygonCells(grid, record.polygon, engine.MOVE_MAX_CORNERS))
        .filter(i => saved[i] > 0);
      const own = new Set(home);
      const step = Math.max(1, Math.ceil(home.length / 4000));
      let hits = 0;
      for (let k = 0; k < home.length; k += step) {
        const i = home[k];
        const row = Math.floor(i / grid.w);
        const there = engine.movePoint(matrix, grid.latDeg[row], grid.lonDeg[i - row * grid.w]);
        const j = engine.cellIndexAt(grid, there.lat, there.lon);
        if (saved[j] > 0 && !own.has(j)) hits += 1;
      }
      if (hits) notes.push(editorText('It overlaps other land there; the two will merge'));
    }
    if (!record.wraps
      && outlines.some(outline => outline.some((point, k) =>
        Math.abs(point.lon - outline[(k + 1) % outline.length].lon) > 180))) {
      notes.push(editorText('It now crosses the date line'));
    }
    const covered = [90, -90].filter(pole => {
      const back = engine.movePoint(matrix, pole, 0, true);
      return engine.moveHolds(record, back.lat, back.lon);
    });
    if (covered.length) {
      const disc = editorOpenDisc();
      if (disc) {
        const hubLat = disc.face === 'back' ? -90 : 90;
        if (covered.includes(hubLat)) notes.push(editorText('It now covers the hub'));
        if (covered.includes(-hubLat)) notes.push(editorText('It now covers the rim'));
      } else if (editorFlatSheet()) notes.push(editorText('It now covers an edge of the sheet'));
      else notes.push(editorText('It now covers a pole'));
    }
    return notes;
  }

  /** Adjust for one moved-island row, pending or applied. */
  islandMoveButtons(target) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'sculpt-pending-action';
    button.dataset.islandMoveAction = 'adjust';
    button.dataset.islandMoveBucket = target.bucket;
    button.dataset.islandMoveId = String(target.id);
    button.textContent = editorText('Adjust');
    button.title = editorText('Drag this island again or turn it');
    return [button];
  }

  /** A moved island's outline and turning handle while it is held, or a
      pending move's outline where it now stands. */
  islandMoveMarkup(operation, plate, options = {}) {
    const geometry = window.AtlasMapGeometry;
    const ring = outlines => outlines.filter(points => points.length)
      .flatMap(points => geometry.splitAtAntimeridian([...points, points[0]]))
      .filter(segment => segment.length > 1);
    const moved = this.movedOutlines(operation);
    if (!moved.some(points => points.length)) return '';
    const local = { left: 0, top: 0, width: plate.width, height: plate.height };
    const centre = geometry.latLonToPoint(local, operation.target.lat, operation.target.lon);
    if (!options.held) {
      return `<g class="sculpt-operation is-move${operation.enabled === false ? ' is-disabled' : ''}">`
        + this.pathMarkup(ring(moved), plate, 'sculpt-footprint is-nominal')
        + this.markerMarkup(centre, 'M') + '</g>';
    }
    const still = operation.target.lat === operation.source.lat
      && operation.target.lon === operation.source.lon && !Number(operation.rotation_deg);
    const home = still ? '' : this.pathMarkup(ring(this.moveOutlines(operation)), plate, 'sculpt-island-home');
    const handle = this.islandTurnHandle(operation);
    const outline = '<g class="sculpt-operation is-move is-selected">'
      + home + this.pathMarkup(ring(moved), plate, 'sculpt-island-outline');
    if (!handle) return outline + '</g>';
    const knob = geometry.latLonToPoint(local, handle.lat, handle.lon);
    return outline
      + `<line class="sculpt-turn-arm" x1="${centre.x.toFixed(2)}" y1="${centre.y.toFixed(2)}" `
      + `x2="${knob.x.toFixed(2)}" y2="${knob.y.toFixed(2)}"></line>`
      + `<circle class="sculpt-turn-handle" cx="${knob.x.toFixed(2)}" cy="${knob.y.toFixed(2)}" r="8"></circle>`
      + '</g>';
  }

  /* ----- the Plate motion tool (sculpt-plate-motion.js) --------------- */

  plateMotionApi() {
    return window.AtlasSculptPlateMotion || null;
  }

  /** Each plate of the open world, with the motion it was built with. */
  async loadPlateMotions() {
    const worldId = this.currentWorldId;
    if (!worldId || !this.plateMotionApi()) return;
    const revision = this.currentRevision();
    const held = this.plateMotion;
    if (held?.worldId === worldId && held.revision === revision
        && (held.plates || held.loading)) {
      this.renderPlateMotionPanel();
      return;
    }
    this.plateMotion = { worldId, revision, plates: null, loading: true, error: '',
      selected: held?.worldId === worldId ? held.selected : null, draft: null };
    this.renderPlateMotionPanel();
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/plate-motions`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || editorText('The plates could not be read'));
      if (this.plateMotion?.worldId !== worldId) return;
      this.plateMotion.plates = Array.isArray(data.plates) ? data.plates : [];
    } catch (error) {
      if (error?.name === 'AbortError' || this.plateMotion?.worldId !== worldId) return;
      this.plateMotion.error = String(error?.message || error);
    }
    this.plateMotion.loading = false;
    this.renderPlateMotionPanel();
    this.refreshImmediatePreview();
  }

  /** The motion each plate has now: staged, applied, or as built. */
  plateMotions() {
    const api = this.plateMotionApi();
    const held = this.plateMotion;
    if (!api || !held?.plates) return new Map();
    const motions = api.effectiveMotions(held.plates, this.pendingEdits.elevation_nudges,
      this.appliedEdits.filter(operation => operation.bucket === 'elevation_nudges'));
    if (held.draft) motions.set(held.draft.plate, { ...held.draft.motion, source: 'pending' });
    return motions;
  }

  selectedPlate() {
    const held = this.plateMotion;
    if (held?.selected === null || held?.selected === undefined) return null;
    return held.plates?.find(row => Number(row.id) === Number(held.selected)) || null;
  }

  plateMotionMarkup(sheet) {
    const api = this.plateMotionApi();
    const held = this.plateMotion;
    if (!api || this.activeTool !== 'plate-motion' || !held?.plates?.length) return '';
    const local = { left: 0, top: 0, width: sheet.width, height: sheet.height };
    const project = point => window.AtlasMapGeometry.latLonToPoint(
      local, Number(point.lat), Number(point.lon));
    project.width = sheet.width;
    return `<g class="plate-motion-layer">${api.markup(held.plates, this.plateMotions(),
      held.selected, project)}</g>`;
  }

  /** Press on an arrow's head (or its plate's dot) to choose the plate and
      drag a new motion out of it. */
  beginPlateMotion(event) {
    const api = this.plateMotionApi();
    const held = this.plateMotion;
    if (!api || !held?.plates?.length) return;
    const motions = this.plateMotions();
    const nearHead = row => {
      const motion = motions.get(Number(row.id));
      return motion && this.pointerNearCoordinate(
        event, api.arrowEnd(row, motion.bearing_deg, motion.speed_cm_yr), 14);
    };
    const plate = held.plates.find(nearHead)
      || held.plates.find(row => this.pointerNearCoordinate(event, row, 18));
    if (!plate) {
      held.selected = null;
      this.renderPlateMotionPanel();
      this.refreshImmediatePreview();
      return;
    }
    held.selected = Number(plate.id);
    this.capturePointer(event);
    this.gesture = { tool: 'plate-motion', plate: Number(plate.id),
      anchorClient: { x: event.clientX, y: event.clientY }, moved: false };
    this.renderPlateMotionPanel();
    this.refreshImmediatePreview();
  }

  dragPlateMotion(event) {
    const gesture = this.gesture;
    const held = this.plateMotion;
    const point = this.mapCoordinate(event, true);
    const plate = this.selectedPlate();
    if (!held || !point || !plate) return;
    if (Math.hypot(event.clientX - gesture.anchorClient.x,
      event.clientY - gesture.anchorClient.y) > GESTURE_MOVE_PX) gesture.moved = true;
    if (!gesture.moved) return;
    held.draft = { plate: Number(plate.id),
      motion: this.plateMotionApi().motionFromDrag(plate, point) };
    this.renderPlateMotionPanel();
    this.refreshImmediatePreview();
  }

  finishPlateMotion(cancelled = false) {
    const gesture = this.gesture;
    this.gesture = null;
    this.suppressNextMapClick();
    const draft = this.plateMotion?.draft;
    if (this.plateMotion) this.plateMotion.draft = null;
    if (!cancelled && gesture?.moved && draft) this.setPlateMotion(draft.plate, draft.motion);
    else {
      this.renderPlateMotionPanel();
      this.refreshImmediatePreview();
    }
  }

  /** Stage a plate's new motion: one record per plate, replaced while it
      is still pending, so Undo steps back through each change. */
  setPlateMotion(plateId, motion) {
    const api = this.plateMotionApi();
    const plate = this.plateMotion?.plates?.find(row => Number(row.id) === Number(plateId));
    if (!api || !plate) return;
    const record = api.record(plate, motion);
    const rows = this.pendingEdits.elevation_nudges || [];
    const index = rows.findIndex(row => api.isMotion(row) && Number(row.plate) === Number(plateId));
    if (index >= 0) {
      const before = structuredClone(rows[index]);
      const next = { ...before, ...record };
      rows[index] = next;
      this.history.push({ type: 'pending-replace', bucket: 'elevation_nudges',
        id: before.id, before, after: structuredClone(next) });
      this.redoStack = [];
      this.updateEditsBadge();
    } else {
      this.recordOperation('elevation_nudges', record);
    }
    this.flashFeedback(editorText('Plate {plate} now drifts {bearing}° at {speed} cm/yr · Apply rebuilds every boundary it shares', {
      plate: Number(plate.id) + 1, bearing: Math.round(record.bearing_deg), speed: record.speed_cm_yr }));
    this.renderPlateMotionPanel();
    this.refreshImmediatePreview();
  }

  presetPlateMotion(name) {
    const api = this.plateMotionApi();
    const plate = this.selectedPlate();
    const motion = plate ? this.plateMotions().get(Number(plate.id)) : null;
    if (!api || !plate || !(name in api.PRESETS)) return;
    this.setPlateMotion(plate.id, { bearing_deg: motion?.bearing_deg ?? 90,
      speed_cm_yr: api.PRESETS[name] });
  }

  speedPlateMotion(value) {
    const api = this.plateMotionApi();
    const plate = this.selectedPlate();
    const motion = plate ? this.plateMotions().get(Number(plate.id)) : null;
    if (!api || !plate || value === '') return;
    this.setPlateMotion(plate.id, { bearing_deg: motion?.bearing_deg ?? 90,
      speed_cm_yr: api.clampSpeed(value) });
  }

  reversePlateMotion() {
    const api = this.plateMotionApi();
    const plate = this.selectedPlate();
    const motion = plate ? this.plateMotions().get(Number(plate.id)) : null;
    if (!api || !plate || !motion) return;
    this.setPlateMotion(plate.id, api.reversed(motion));
  }

  /** The panel's words: which plate is chosen, how it moves, and how its
      boundaries divide now. */
  renderPlateMotionPanel() {
    const status = document.getElementById('editor-plate-motion-status');
    if (!status) return;
    const api = this.plateMotionApi();
    const held = this.plateMotion;
    const plate = this.selectedPlate();
    const motion = plate ? this.plateMotions().get(Number(plate.id)) : null;
    let text;
    if (held?.loading) text = editorText('Reading the tectonic plates…');
    else if (held?.error) text = held.error;
    else if (held?.plates?.length === 0) text = editorText('This world has no saved tectonic records.');
    else if (!plate) {
      // The gesture line above already says how to choose one.
      text = editorText('{count} plates; none chosen yet. Its speed and direction show here.',
        { count: held?.plates?.length || 0 });
    } else {
      const shares = api.boundaryShares(plate);
      const how = motion ? editorText('drifts {bearing}° at {speed} cm/yr', {
        bearing: Math.round(motion.bearing_deg), speed: motion.speed_cm_yr }) : '';
      const state = motion?.source === 'pending' ? editorText('waiting for Apply')
        : motion?.source === 'applied' ? editorText('set by you') : editorText('as built');
      text = editorText('Plate {plate}, {share}% of the world, {how} ({state}).', {
        plate: Number(plate.id) + 1, share: Math.round(Number(plate.share || 0) * 1000) / 10,
        how, state });
      if (shares) {
        text += ` ${editorText('As built, its {km} km of boundary converge along {converge}%, pull apart along {diverge}% and slide past along {transform}%.', {
          km: editorDeviceNumber(shares.km), converge: shares.converge, diverge: shares.diverge,
          transform: shares.transform })}`;
      }
    }
    status.textContent = text;
    const ready = Boolean(plate && motion);
    document.querySelectorAll('[data-plate-motion-preset]').forEach(button => {
      button.disabled = !ready;
      button.setAttribute('aria-pressed', String(ready
        && Math.abs(Number(motion.speed_cm_yr) - api.PRESETS[button.dataset.plateMotionPreset]) < 0.05));
    });
    const reverse = document.getElementById('btn-plate-motion-reverse');
    if (reverse) reverse.disabled = !ready;
    const speed = document.getElementById('editor-plate-motion-speed');
    if (speed) {
      speed.disabled = !ready;
      if (ready && document.activeElement !== speed) speed.value = String(motion.speed_cm_yr);
    }
  }

  /* ----- the Mountain guide tool (sculpt-mountain-guide.js) ----------- */

  mountainGuideApi() {
    return window.AtlasSculptMountainGuide || null;
  }

  /** The tool's settings, kept for the session. */
  mountainGuideSettings() {
    if (!this.mountainGuide) {
      this.mountainGuide = { strength: 'mountains', widthKm: 160, own: false, draft: null,
        worldId: null, revision: null, review: null, loading: false, error: '' };
    }
    return this.mountainGuide;
  }

  /** How the last build answered the guide, from the saved review. */
  async loadMountainGuide() {
    const worldId = this.currentWorldId;
    const held = this.mountainGuideSettings();
    if (!worldId) return;
    const revision = this.currentRevision();
    if (held.worldId === worldId && held.revision === revision && (held.loaded || held.loading)) {
      this.renderMountainGuidePanel();
      return;
    }
    Object.assign(held, { worldId, revision, review: null, imported: null, loading: true,
      loaded: false, error: '' });
    this.renderMountainGuidePanel();
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/mountain-guide`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || editorText('The mountain guide could not be read'));
      if (held.worldId !== worldId) return;
      held.review = data.review || null;
      held.imported = data.imported || null;
      held.loaded = true;
    } catch (error) {
      if (error?.name === 'AbortError' || held.worldId !== worldId) return;
      held.error = String(error?.message || error);
    }
    held.loading = false;
    this.renderMountainGuidePanel();
    this.refreshImmediatePreview();
  }

  setMountainGuideStrength(value) {
    const api = this.mountainGuideApi();
    if (!api) return;
    this.mountainGuideSettings().strength = api.strengthOf(value);
    this.renderMountainGuidePanel();
  }

  setMountainGuideWidth(value) {
    const api = this.mountainGuideApi();
    if (!api) return;
    this.mountainGuideSettings().widthKm = api.clampWidth(value);
    this.renderMountainGuidePanel();
  }

  setMountainGuideOwnRanges(checked) {
    const held = this.mountainGuideSettings();
    held.own = Boolean(checked);
    const index = this.pendingMountainGuideIndex();
    if (index >= 0) {
      const rows = this.pendingEdits.elevation_nudges;
      const before = structuredClone(rows[index]);
      const next = { ...before, own_ranges: held.own };
      rows[index] = next;
      this.history.push({ type: 'pending-replace', bucket: 'elevation_nudges',
        id: before.id, before, after: structuredClone(next) });
      this.redoStack = [];
      this.updateEditsBadge();
    }
    this.renderMountainGuidePanel();
  }

  pendingMountainGuideIndex() {
    const api = this.mountainGuideApi();
    return api ? (this.pendingEdits.elevation_nudges || []).findIndex(row => api.isGuide(row)) : -1;
  }

  /** Every stroke the guide holds now: applied and switched on, then pending. */
  mountainGuideStrokes() {
    const api = this.mountainGuideApi();
    if (!api) return [];
    return api.strokesOf([
      ...this.appliedEdits.filter(operation => operation.bucket === 'elevation_nudges'),
      ...(this.pendingEdits.elevation_nudges || []),
    ]);
  }

  mountainGuideMarkup(sheet) {
    const api = this.mountainGuideApi();
    if (!api || this.activeTool !== 'mountain-guide') return '';
    const strokes = this.mountainGuideStrokes();
    const draft = this.mountainGuide?.draft;
    if (!strokes.length && !draft) return '';
    const local = { left: 0, top: 0, width: sheet.width, height: sheet.height };
    const project = point => window.AtlasMapGeometry.latLonToPoint(
      local, Number(point.lat), Number(point.lon));
    project.width = sheet.width;
    const planet = this.live?.grid?.radiusKm || this.currentPlanetRadiusKm() || 6371;
    const kmPerPx = (2 * Math.PI * planet) / Math.max(sheet.width, 1);
    return `<g class="mountain-guide-layer">${api.markup(strokes, project, kmPerPx, draft)}</g>`;
  }

  beginMountainGuideStroke(event, point) {
    const held = this.mountainGuideSettings();
    this.capturePointer(event);
    held.draft = { points: [{ lat: point.lat, lon: point.lon }], width_km: held.widthKm,
      strength: held.strength };
    this.gesture = { tool: 'mountain-guide', last: point };
    this.refreshImmediatePreview();
  }

  dragMountainGuideStroke(event) {
    const held = this.mountainGuide;
    const point = this.mapCoordinate(event, true);
    if (!held?.draft || !point) return;
    const planet = this.live?.grid?.radiusKm || this.currentPlanetRadiusKm() || 6371;
    const distance = window.AtlasMapGeometry.greatCircleDistanceKm(this.gesture.last, point, planet);
    if (!(distance >= this.mountainGuideApi().spacingKm(held.draft.width_km))) return;
    if (held.draft.points.length >= this.mountainGuideApi().MAX_POINTS) return;
    held.draft.points.push({ lat: point.lat, lon: point.lon });
    this.gesture.last = point;
    this.refreshImmediatePreview();
  }

  /** A finished stroke joins the pending guide record: the whole layer is
      one edit, replaced while pending so Undo steps back a stroke at a time. */
  finishMountainGuideStroke(cancelled = false, event = null) {
    const api = this.mountainGuideApi();
    const held = this.mountainGuide;
    this.gesture = null;
    this.suppressNextMapClick();
    const draft = held?.draft;
    if (held) held.draft = null;
    if (cancelled || !draft || !api) {
      this.refreshImmediatePreview();
      return;
    }
    const tail = event ? this.mapCoordinate(event, true) : null;
    const last = draft.points[draft.points.length - 1];
    if (tail && (Math.abs(tail.lat - last.lat) > 1e-3 || Math.abs(tail.lon - last.lon) > 1e-3)
        && draft.points.length < api.MAX_POINTS) {
      draft.points.push({ lat: tail.lat, lon: tail.lon });
    }
    const rows = this.pendingEdits.elevation_nudges || [];
    const index = this.pendingMountainGuideIndex();
    if (index >= 0) {
      const before = structuredClone(rows[index]);
      const next = api.withStroke(before, draft, held.own);
      rows[index] = next;
      this.history.push({ type: 'pending-replace', bucket: 'elevation_nudges',
        id: before.id, before, after: structuredClone(next) });
      this.redoStack = [];
      this.updateEditsBadge();
    } else {
      this.recordOperation('elevation_nudges', api.withStroke(null, draft, held.own));
    }
    const count = this.mountainGuideStrokes().length;
    this.flashFeedback(editorText('Mountain guide · {count} strokes · Apply rebuilds the world with ranges built there', { count }));
    this.renderMountainGuidePanel();
    this.refreshImmediatePreview();
  }

  /** Takes the strokes not yet applied off the guide. */
  clearMountainGuide() {
    const index = this.pendingMountainGuideIndex();
    if (index < 0) return;
    this.removePendingOperation('elevation_nudges', index);
    this.renderMountainGuidePanel();
    this.refreshImmediatePreview();
  }

  /** The panel's words: the brush, the strokes, and what the last build did. */
  renderMountainGuidePanel() {
    const status = document.getElementById('editor-mountain-guide-status');
    const api = this.mountainGuideApi();
    if (!status || !api) return;
    const held = this.mountainGuideSettings();
    document.querySelectorAll('[data-mountain-guide-strength]').forEach(button => {
      button.setAttribute('aria-pressed', String(button.dataset.mountainGuideStrength === held.strength));
    });
    const width = document.getElementById('editor-mountain-guide-width');
    if (width && document.activeElement !== width) width.value = String(held.widthKm);
    const widthValue = document.getElementById('editor-mountain-guide-width-value');
    const displayedWidth = editorDisplayUnit('distance-km', held.widthKm, 0);
    if (widthValue) widthValue.textContent = displayedWidth;
    width?.setAttribute('aria-valuetext', displayedWidth);
    const own = document.getElementById('editor-mountain-guide-own');
    if (own) own.checked = held.own;
    const clear = document.getElementById('btn-mountain-guide-clear');
    if (clear) clear.disabled = this.pendingMountainGuideIndex() < 0;
    const strokes = this.mountainGuideStrokes().length;
    let text = strokes
      ? editorText('{count} strokes in the guide.', { count: strokes })
      : editorText('Nothing marked yet. Paint over the land where the mountains go.');
    const facts = api.reviewFacts(held.review);
    if (held.loading) text += ` ${editorText('Reading how the last build answered…')}`;
    else if (held.error) text += ` ${held.error}`;
    else if (facts) {
      text += ` ${editorText('Last build: {honoured}% of the marked mountains stand above 1,500 m; {outside}% of the other land does.', {
        honoured: facts.honoured ?? 0, outside: facts.outside ?? 0 })}`;
      // world/mountain_guide.py REVIEW_REASONS, in the reader's language.
      const reasons = {
        sea: editorText('most of it lies over the sea: a mountain guide raises ranges on land and does not move the coast'),
        worn: editorText('the hills were worn below 400 m by erosion and ice'),
        narrow: editorText('too narrow to stand at height here: widen the stroke, or build the world at a finer grid'),
      };
      for (const missed of (held.review.unhonoured || []).slice(0, 3)) {
        text += ` ${editorText('Not honoured near {place}: {reason}.', {
          place: editorPlaceWords(missed.lat, missed.lon, 0),
          reason: reasons[missed.reason_code] || missed.reason })}`;
      }
    } else if (held.imported) {
      text += ` ${editorText('This world was imported with the mountain guide {name}.', { name: held.imported.filename })}`;
    }
    status.textContent = text;
  }

  /* Steady hand: the painted point follows the pointer on a leash, a
     share of the way behind at each sample, so a tremor is smoothed out of
     the line; the release paints on to where the hand stopped
     (finishPaintStroke), as Photoshop's catch-up does. */
  steadyPoint(gesture, point) {
    const keep = this.brushSteady;
    const held = gesture.steady;
    if (!(keep > 0) || !held) {
      gesture.steady = { lat: point.lat, lon: point.lon };
      return point;
    }
    // The short way round the seam.
    const dlon = ((point.lon - held.lon + 540) % 360) - 180;
    const lon = held.lon + dlon * (1 - keep);
    gesture.steady = {
      lat: held.lat + (point.lat - held.lat) * (1 - keep),
      lon: ((lon + 540) % 360) - 180,
    };
    return gesture.steady;
  }

  addPaintNodeForce(gesture, event, point) {
    this.gesture = gesture;
    this.addPaintNode(event, point, true);
    this.gesture = null;
  }

  cancelPaintStroke() {
    this.live?.cancelStroke();
    this.gesture = null;
    this.suppressNextMapClick();
    this.updateToolControls();
  }

  /* ----- resizing on the map (Shift-drag), as in Krita ---------------- */

  beginResize(event, point) {
    this.gesture = {
      tool: this.activeTool, phase: 'resize',
      anchor: { lat: point.lat, lon: point.lon },
      anchorClient: { x: event.clientX, y: event.clientY },
      baseRadiusKm: this.brushRadiusKm,
    };
    this.pointerCoordinate = point;
    this.updateToolControls();
    this.scheduleBrushCursor();
  }

  /* ----- describing a region: press, drag out its extent, say what it is */

  /* A polygon is drawn corner by corner: click each corner, then click the
     first corner again or press Enter to close it. Backspace takes back the
     last corner; Escape abandons the shape. */
  addPolygonCorner(event, point) {
    const corner = { lat: Number(point.lat.toFixed(4)), lon: Number(point.lon.toFixed(4)) };
    // Enter and Backspace belong to the shape now, not the control last used.
    const focused = document.activeElement;
    if (focused?.closest?.('input, textarea, select')) focused.blur();
    const gesture = this.gesture;
    const brush = this.isBrushTool();
    if (gesture?.phase !== 'polygon') {
      if (brush && !this.liveReadyForBrush()) return;
      // A brush polygon keeps the tool it was begun with (Alt inverts it).
      this.gesture = { tool: brush ? this.effectiveBrushTool()
        : ['realm', 'land'].includes(this.activeTool) ? this.activeTool : 'region',
        phase: 'polygon', shape: 'polygon',
        points: [corner], current: corner, firstClient: { x: event.clientX, y: event.clientY } };
    } else {
      const near = Math.hypot(event.clientX - gesture.firstClient.x, event.clientY - gesture.firstClient.y) <= 12;
      if (near && gesture.points.length >= 3) { this.finishPolygon(); return; }
      if (gesture.points.length >= 64) {
        this.flashFeedback(brush ? editorText('A drawn polygon holds at most 64 corners — press Enter to close it')
          : gesture.tool === 'realm' ? editorText('A drawn border holds at most 64 corners — press Enter to close it')
            : editorText('A drawn region holds at most 64 corners — press Enter to close it'));
        return;
      }
      const placed = event.shiftKey
        ? this.snapAngle(gesture.points[gesture.points.length - 1], corner) : corner;
      gesture.points.push(placed);
      gesture.current = placed;
    }
    this.pointerCoordinate = point;
    this.flashFeedback(this.gestureNarration());
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  finishPolygon() {
    const gesture = this.gesture;
    if (gesture?.phase !== 'polygon') return;
    if (gesture.points.length < 3) {
      this.flashFeedback(gesture.tool === 'region' ? editorText('A drawn region needs at least three corners')
        : gesture.tool === 'realm' ? editorText('A drawn border needs at least three corners')
          : editorText('A drawn polygon needs at least three corners'));
      return;
    }
    this.gesture = null;
    this.refreshImmediatePreview();
    if (gesture.tool === 'realm') { this.promptRealm(gesture.points); return; }
    if (gesture.tool !== 'region') { this.fillPolygon(gesture); return; }
    const region = { shape: 'polygon', points: gesture.points.map(p => ({ ...p })), ...this.polygonCentre(gesture.points) };
    this.promptDescribedRegion(region);
  }

  /** The middle of a polygon's bounding box and its spans, longitudes unwrapped. */
  polygonCentre(points) {
    if (!points?.length) return { lat: 0, lon: 0, lat_span_deg: 0, lon_span_deg: 0 };
    const lons = [points[0].lon];
    for (const point of points.slice(1)) {
      let lon = point.lon;
      const previous = lons[lons.length - 1];
      while (lon - previous > 180) lon -= 360;
      while (lon - previous < -180) lon += 360;
      lons.push(lon);
    }
    const lats = points.map(p => p.lat);
    const lon = (Math.min(...lons) + Math.max(...lons)) / 2;
    return { lat: (Math.min(...lats) + Math.max(...lats)) / 2,
      lon: ((lon + 180) % 360 + 360) % 360 - 180,
      lat_span_deg: Math.max(...lats) - Math.min(...lats),
      lon_span_deg: Math.max(...lons) - Math.min(...lons) };
  }

  /** Sides for a polygon dragged out from its centre, 3 to 64. */
  polygonSides() {
    const value = Math.round(Number(document.getElementById('editor-polygon-sides')?.value));
    return Number.isFinite(value) ? Math.min(64, Math.max(3, value)) : 6;
  }

  polygonEquilateral() {
    return document.getElementById('editor-polygon-equilateral')?.checked !== false;
  }

  /* A polygon dragged out from its centre, the way a described circle is:
     press at the middle, drag, release. Equilateral, the drag reaches a
     corner, so it sets both the size and the turn (Shift snaps the turn to
     15 degrees). Otherwise the shape stretches to fill the box the drag
     reaches the corner of (Shift keeps that box square). A click without a
     drag uses the brush size. Corners are laid out on the sheet as drawn,
     so the shape is regular on screen under any projection. */
  beginShapeDrag(event, point) {
    const brush = this.isBrushTool();
    if (brush && !this.liveReadyForBrush()) return;
    const focused = document.activeElement;
    if (focused?.closest?.('input, textarea, select')) focused.blur();
    this.gesture = {
      tool: brush ? this.effectiveBrushTool() : this.activeTool === 'land' ? 'land' : 'region',
      phase: 'shape', shape: 'polygon',
      sides: this.polygonSides(), equilateral: this.polygonEquilateral(),
      anchor: { lat: point.lat, lon: point.lon },
      anchorClient: { x: event.clientX, y: event.clientY },
      currentClient: { x: event.clientX, y: event.clientY },
      dragged: false, snap: false, points: [],
    };
    this.gesture.points = this.shapeDragCorners(this.gesture);
    this.pointerCoordinate = point;
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  /** One degree of latitude on this world's own globe, in km. */
  kmPerDegree() { return Math.PI * (this.currentPlanetRadiusKm() || 6371) / 180; }

  /** The corners the drag describes, as places on the ground. */
  shapeDragCorners(gesture) {
    const rect = this.sheetRect();
    const geometry = window.AtlasMapGeometry;
    const centre = rect && geometry.latLonToPoint(rect, gesture.anchor.lat, gesture.anchor.lon);
    if (!centre) return [];
    const sides = gesture.sides;
    const step = 2 * Math.PI / sides;
    let screen;
    let dx = gesture.currentClient.x - centre.x;
    let dy = gesture.currentClient.y - centre.y;
    if (!gesture.dragged) {
      // A plain click: the brush's size, a corner straight up.
      const reachKm = Math.max(10, Number(this.brushRadiusKm) || 250);
      const north = geometry.latLonToPoint(rect,
        Math.min(89.9, gesture.anchor.lat + reachKm / this.kmPerDegree()), gesture.anchor.lon);
      const r = north ? Math.hypot(north.x - centre.x, north.y - centre.y) : 0;
      dx = gesture.equilateral ? 0 : r;
      dy = -r;
    }
    if (gesture.equilateral) {
      const radius = Math.hypot(dx, dy);
      if (!(radius >= 2)) return [];
      let turn = Math.atan2(dy, dx);
      if (gesture.snap) turn = Math.round(turn / (Math.PI / 12)) * (Math.PI / 12);
      screen = Array.from({ length: sides }, (_, k) => ({
        x: centre.x + radius * Math.cos(turn + k * step),
        y: centre.y + radius * Math.sin(turn + k * step) }));
    } else {
      let a = Math.abs(dx);
      let b = Math.abs(dy);
      if (gesture.snap) a = b = Math.max(a, b);
      if (!(a >= 2 && b >= 2)) return [];
      // A flat bottom edge, then stretched so the shape fills its box.
      const unit = Array.from({ length: sides }, (_, k) => {
        const angle = Math.PI / 2 + Math.PI / sides + k * step;
        return { x: Math.cos(angle), y: Math.sin(angle) };
      });
      const xs = unit.map(p => p.x);
      const ys = unit.map(p => p.y);
      const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
      screen = unit.map(p => ({
        x: centre.x - a + (p.x - x0) / (x1 - x0) * 2 * a,
        y: centre.y - b + (p.y - y0) / (y1 - y0) * 2 * b }));
    }
    const corners = [];
    for (const spot of screen) {
      const place = geometry.pointToLatLon(rect, spot.x, spot.y, { clamp: true });
      if (!place) continue;
      const corner = { lat: Number(place.lat.toFixed(4)), lon: Number(place.lon.toFixed(4)) };
      const last = corners[corners.length - 1];
      if (!last || last.lat !== corner.lat || last.lon !== corner.lon) corners.push(corner);
    }
    const first = corners[0];
    const last = corners[corners.length - 1];
    if (corners.length > 1 && first.lat === last.lat && first.lon === last.lon) corners.pop();
    return corners.length >= 3 ? corners : [];
  }

  finishShapeDrag() {
    const gesture = this.gesture;
    if (gesture?.phase !== 'shape') return;
    this.gesture = null;
    this.suppressNextMapClick();
    const points = gesture.points?.length >= 3 ? gesture.points : this.shapeDragCorners(gesture);
    this.refreshImmediatePreview();
    if (points.length < 3) {
      this.flashFeedback(editorText('Drag out further from the centre to draw the polygon'));
      this.updateToolControls();
      return;
    }
    if (gesture.tool === 'region') {
      this.updateToolControls();
      this.promptDescribedRegion({ shape: 'polygon', points, ...this.polygonCentre(points) });
      return;
    }
    this.fillPolygon({ tool: gesture.tool, points });
  }

  beginRegionDrag(event, point) {
    const shape = document.getElementById('editor-region-shape')?.value === 'rect'
      ? 'rect' : 'circle';
    this.gesture = {
      tool: 'region', phase: 'region', shape,
      anchor: { lat: point.lat, lon: point.lon },
      anchorClient: { x: event.clientX, y: event.clientY },
      current: { lat: point.lat, lon: point.lon },
      dragged: false,
    };
    this.pointerCoordinate = point;
    this.refreshImmediatePreview();
  }

  /** The region the drag describes, as a described region records it. */
  regionFromGesture(gesture = this.gesture) {
    if (!gesture) return null;
    if (gesture.phase === 'polygon') {
      const points = [...gesture.points, ...(gesture.current ? [gesture.current] : [])];
      return { shape: 'polygon', points, ...this.polygonCentre(gesture.points) };
    }
    if (gesture.phase === 'shape') {
      const points = gesture.points || [];
      return points.length >= 3
        ? { shape: 'polygon', points, ...this.polygonCentre(points) } : null;
    }
    if (gesture.phase === 'outline') {
      return { shape: 'polygon', points: gesture.points, ...this.polygonCentre(gesture.points) };
    }
    const planet = this.currentPlanetRadiusKm() || 6371;
    if (!gesture.dragged) {
      const radiusKm = Math.max(10, Number(this.brushRadiusKm) || 250);
      if (gesture.shape === 'circle') {
        return { shape: 'circle', lat: gesture.anchor.lat,
          lon: gesture.anchor.lon, radius_km: radiusKm };
      }
      const sheet = this.live?.grid?.sheet;
      if (sheet) {
        return { shape: 'rect', lat: gesture.anchor.lat, lon: gesture.anchor.lon,
          lat_span_deg: 360 * radiusKm / sheet.height_km, lon_span_deg: 720 * radiusKm / sheet.width_km };
      }
      const latSpan = (radiusKm * 2) / this.kmPerDegree();
      const shrink = Math.max(0.08, Math.cos(gesture.anchor.lat * Math.PI / 180));
      return { shape: 'rect', lat: gesture.anchor.lat, lon: gesture.anchor.lon,
        lat_span_deg: latSpan, lon_span_deg: latSpan / shrink };
    }
    if (gesture.shape === 'circle') {
      const radius = window.AtlasMapGeometry.greatCircleDistanceKm(
        gesture.anchor, gesture.current, planet) || 10;
      return { shape: 'circle', lat: gesture.anchor.lat, lon: gesture.anchor.lon,
        radius_km: Math.max(10, Math.round(radius)) };
    }
    // Corner to corner, the way a rectangle is drawn everywhere else.
    let east = gesture.current.lon;
    let west = gesture.anchor.lon;
    if (Math.abs(east - west) > 180) east += east < west ? 360 : -360;
    const lat = (gesture.anchor.lat + gesture.current.lat) / 2;
    let lon = (east + west) / 2;
    lon = ((lon + 180) % 360 + 360) % 360 - 180;
    return {
      shape: 'rect', lat, lon,
      lat_span_deg: Math.max(0.2, Math.abs(gesture.current.lat - gesture.anchor.lat)),
      lon_span_deg: Math.max(0.2, Math.abs(east - west)),
    };
  }

  handleMapPointerDown(event, fromHeightDrag = false) {
    if (document.getElementById('map-viewport')?.classList?.contains('is-key-view')) return;
    this.syncAltFromPointer(event);
    if (event.pointerType === 'pen') this.notePen();
    // Middle and right drags pan the map; Space turns the left button into a
    // hand. Neither is the brush's business.
    if (event.button !== 0 || this.spaceHeld) return;
    // While a rebuild applies the batch, the map is to look at.
    if (this.previewApplying) return;
    if (this.movingBuiltIsland) {
      const point = this.mapCoordinate(event, true);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      this.suppressNextMapClick();
      this.placeMovedBuiltIsland(point);
      return;
    }
    if (this.activeTool === 'view') return;
    if (editorAppBridge().state?.mapMeasureEnabled) return;
    // Drawing takes keyboard focus from a tool selector or brush field;
    // preventDefault below would otherwise leave that field owning the keys.
    this.workspace?.focusMap();
    if (this.activeTool === 'select') {
      // Selection belongs to the Sculptor. A drag must not move the sheet
      // underneath the feature being chosen, and an earlier pan must not
      // leave mapWasDragged set for this click.
      event.preventDefault();
      event.stopPropagation();
      const state = editorAppBridge().state;
      if (state) state.mapWasDragged = false;
      this._selectionPointerStart = { x: event.clientX, y: event.clientY,
        moved: false };
      // A settlement's marker is picked up; it only moves once dragged, so
      // a plain click on it still selects it.
      const landmark = this.relocatingFeature ? null : this.landmarkAt(event);
      if (landmark?.draggable) this.beginMarkerDrag(event, landmark);
      return;
    }
    if (this.eyedropperArmed
        || (event.altKey && (this.hasRelativeHeightTool() || this.activeTool === 'flatten')
          && (!this.hasRelativeHeightTool() || this.brushHeightMode !== 'relative'))
        || ((event.ctrlKey || event.metaKey) && this.toolHasTarget())) {
      const point = this.mapCoordinate(event, true);
      event.preventDefault();
      event.stopPropagation();
      this.suppressNextMapClick();
      if (point) this.sampleTargetAt(point);
      return;
    }
    if (event.altKey && this.hasRelativeHeightTool() && !this.gesture && !fromHeightDrag) {
      const point = this.mapCoordinate(event, true);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      this.capturePointer(event);
      this._heightPickPress = { event, point, tool: this.activeTool };
      return;
    }
    if (this.activeTool === 'move-island') {
      const point = this.mapCoordinate(event, true);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      this.beginIslandMove(event, point);
      return;
    }
    if (this.activeTool === 'plate-motion') {
      const point = this.mapCoordinate(event, true);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      this.beginPlateMotion(event);
      return;
    }
    if (this.activeTool === 'mountain-guide') {
      const point = this.mapCoordinate(event, true);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      this.beginMountainGuideStroke(event, point);
      return;
    }
    if (this.activeTool === 'coast-lasso') {
      const point = this.mapCoordinate(event, true);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      this.capturePointer(event);
      this.beginOutline(event, point);
      return;
    }
    if (this.activeTool === 'archipelago') {
      const point = this.mapCoordinate(event, true);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      this.capturePointer(event);
      this.beginArchipelagoDrag(event, point);
      return;
    }
    if (this.isBrushTool()) {
      const point = this.mapCoordinate(event, true);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      this.capturePointer(event);
      this.pointerCoordinate = point;
      this._pointerClient = { x: event.clientX, y: event.clientY };
      const shape = this.brushShape();
      // In a polygon Shift squares the next edge or snaps the drag; everywhere
      // else it resizes.
      if (shape === 'polygon') this.addPolygonCorner(event, point);
      else if (shape === 'sided') this.beginShapeDrag(event, point);
      else if (this.activeTool === 'built-island') this.beginOutline(event, point);
      else if (event.shiftKey) this.beginResize(event, point);
      else if (shape === 'line') this.beginStraightLine(event, point);
      else this.beginPaintStroke(event, point);
      return;
    }
    if (this.activeTool === 'road') {
      const point = this.mapCoordinate(event, true);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      this.capturePointer(event);
      this.addRoadPoint(event, point);
      return;
    }
    if (this.activeTool === 'wall') {
      const point = this.mapCoordinate(event, true);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      this.capturePointer(event);
      this.addWallPoint(event, point);
      return;
    }
    if (this.activeTool === 'river-line') {
      const point = this.mapCoordinate(event, true);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      if (this.suggestingRiver()) {
        this.suggestRiverAt(point);
        return;
      }
      if (this.riverLineMode() === 'remove-branch') {
        this.removeRiverBranchAt(point);
        return;
      }
      if (this.placingRiverSource()) {
        this.capturePointer(event);
        this.startRiverSourceDrag(point);
        return;
      }
      if (this.gesture?.tool === 'river-line' && this.gesture.spline) {
        this.capturePointer(event);
        this.pressRiverSpline(event, point);
        return;
      }
      if (this.reshapingRiver()) {
        this.pickRiverAt(point);
        return;
      }
      this.capturePointer(event);
      this.addRiverLinePoint(event, point);
      return;
    }
    if (this.activeTool === 'realm') {
      const point = this.mapCoordinate(event, true);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      if (this.realmAwaitingCapital) {
        this.placeRealmCapital(point);
        return;
      }
      this.capturePointer(event);
      this.addPolygonCorner(event, point);
      return;
    }
    if (this.activeTool === 'region') {
      const point = this.mapCoordinate(event, true);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      if (document.getElementById('editor-region-shape')?.value === 'polygon') {
        this.capturePointer(event);
        this.addPolygonCorner(event, point);
        return;
      }
      if (document.getElementById('editor-region-shape')?.value === 'sided') {
        this.capturePointer(event);
        this.beginShapeDrag(event, point);
        return;
      }
      this.capturePointer(event);
      this.beginRegionDrag(event, point);
      return;
    }
    if (this.activeTool === 'land' && this.islandShape() === 'svg') {
      // A drawing's islands: a click places them at the typed size, a drag
      // sizes them to the pointer and turns them.
      const point = this.mapCoordinate(event, true);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      if (!this.svgIslands?.rings?.length) {
        this.flashFeedback(editorText('Choose an SVG drawing first'));
        document.getElementById('editor-island-svg-file')?.click();
        return;
      }
      this.capturePointer(event);
      this.beginSvgPlacement(event, point);
      return;
    }
    if (this.islandDrawsOutline()) {
      // An island drawn as a polygon, as a brush polygon is drawn.
      const point = this.mapCoordinate(event, true);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      this.capturePointer(event);
      if (this.islandShape() === 'polygon') this.addPolygonCorner(event, point);
      else this.beginShapeDrag(event, point);
      return;
    }
    const gesture = this.activeGesture();
    if (!gesture.size && !gesture.height && !gesture.path) return;
    if (!this.operationForActiveTool()) return;
    const point = this.mapCoordinate(event, true);
    if (!point) return;
    // Panning starts on mousedown over the whole viewport; a brush press has
    // to claim the pointer before the map decides it is being dragged.
    event.preventDefault();
    event.stopPropagation();
    this.pointerCoordinate = point;
    this._pointerClient = { x: event.clientX, y: event.clientY };
    this.hoverOperationIndex = null;

    if (this.gesture?.phase === 'height') {
      this.commitGesture();
      this.suppressNextMapClick();
      return;
    }
    if (this.gesture?.phase === 'path') {
      this.suppressNextMapClick();
      const nodes = this.gesture.nodes;
      const last = nodes[nodes.length - 1];
      const preview = window.AtlasSculptPreview;
      if (this.pointerNearCoordinate(event, last, GESTURE_FINISH_PX)
          || nodes.length >= (preview?.RANGE_MAX_NODES || 24)) {
        this.finishGesturePath();
        return;
      }
      const node = this.authoredNode(point, event);
      nodes.push(node);
      this.beginNodeHold(event, nodes.length - 1);
      // Ending on another range's peak joins them; the trail is complete.
      if (node.snapped && nodes.length >= 2) {
        this.flashFeedback(editorText('Joined to the existing range — click it again or press Enter to finish'));
      }
      return;
    }

    if (gesture.path) this.suppressNextMapClick();
    const first = gesture.path ? this.authoredNode(point, event) : null;
    this.gesture = {
      tool: this.activeTool,
      phase: 'press',
      anchor: { lat: point.lat, lon: point.lon },
      anchorClient: { x: event.clientX, y: event.clientY },
      baseRadiusKm: this.brushRadiusKm,
      baseIntensityM: this.brushIntensityM,
      nodes: first ? [first] : [],
      nodeIndex: gesture.path ? 0 : null,
      promoted: false,
    };
    if (first?.snapped) {
      this.flashFeedback(editorText('Starting from an existing range peak — the two will join'));
    }
    if (gesture.path) {
      // A trail starts the moment the first peak is clicked; holding that
      // peak gives it a height of its own.
      this.gesture.phase = 'node';
    } else {
      this._gestureHoldTimer = this.later(() => {
        this._gestureHoldTimer = null;
        if (this.gesture?.phase === 'press') this.promoteGestureToSizing();
      }, GESTURE_HOLD_MS);
    }
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  beginNodeHold(event, index) {
    this.gesture.phase = 'node';
    this.gesture.nodeIndex = index;
    this.gesture.anchorClient = { x: event.clientX, y: event.clientY };
    this.gesture.baseIntensityM = this.brushIntensityM;
    this.gesture.promoted = false;
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  pointerNearCoordinate(event, coordinate, pixels) {
    const img = document.getElementById('active-map-img');
    if (!img || !coordinate || !window.AtlasMapGeometry) return false;
    const frame = editorAppBridge().currentGeoFrame?.() || null;
    const rect = window.AtlasMapGeometry.geoRectForImage(img, frame);
    if (!rect) return false;
    const point = window.AtlasMapGeometry.latLonToPoint(
      rect, Number(coordinate.lat), Number(coordinate.lon));
    const rawX = Math.abs(event.clientX - point.x);
    const dx = Math.min(rawX, Math.abs(rawX - rect.width));
    return Math.hypot(dx, event.clientY - point.y) <= pixels;
  }

  promoteGestureToSizing() {
    if (!this.gesture) return;
    this.gesture.phase = 'sizing';
    this.gesture.promoted = true;
    this.suppressNextMapClick();
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  /** True while the pointer is still over the drawn sheet. */
  pointerOverPlate(event) {
    const img = document.getElementById('active-map-img');
    if (!img || !window.AtlasMapGeometry) return false;
    const frame = editorAppBridge().currentGeoFrame?.() || null;
    const rect = window.AtlasMapGeometry.geoRectForImage(img, frame);
    if (!rect) return false;
    return event.clientX >= rect.left && event.clientX <= rect.left + rect.width
      && event.clientY >= rect.top && event.clientY <= rect.top + rect.height;
  }

  handleGestureMove(event) {
    if (event.pointerType === 'pen') this.notePen();
    const press = this._heightPickPress;
    if (press?.event.pointerId === event.pointerId) {
      if (Math.hypot(event.clientX - press.event.clientX, event.clientY - press.event.clientY) <= GESTURE_MOVE_PX) return;
      this._heightPickPress = null;
      if (press.tool !== this.activeTool) return;
      this.handleMapPointerDown(press.event, true);
    }
    if (this._selectionPointerStart && Math.hypot(
        event.clientX - this._selectionPointerStart.x,
        event.clientY - this._selectionPointerStart.y) > GESTURE_MOVE_PX) {
      this._selectionPointerStart.moved = true;
    }
    if (this.markerDrag) {
      this.moveMarkerDrag(event);
      return;
    }
    const gesture = this.gesture;
    if (!gesture) return;
    this._pointerClient = { x: event.clientX, y: event.clientY };
    if (gesture.tool === 'move-island') {
      this.dragIslandMove(event);
      return;
    }
    if (gesture.tool === 'plate-motion') {
      this.dragPlateMotion(event);
      return;
    }
    if (gesture.tool === 'mountain-guide') {
      this.dragMountainGuideStroke(event);
      return;
    }
    if (gesture.tool === 'archipelago') {
      this.dragArchipelagoStroke(event);
      return;
    }
    if (gesture.phase === 'paint') {
      // Every sample the pointer reported since the last frame, so a quick
      // flick is a curve and not a straight line between two frames.
      const samples = typeof event.getCoalescedEvents === 'function'
        ? event.getCoalescedEvents() : [];
      for (const sample of samples.length ? samples : [event]) {
        const point = this.mapCoordinate(sample, true);
        if (point) {
          this.pointerCoordinate = point;
          this.addPaintNode(sample, this.steadyPoint(gesture, point));
          // The hand's own last place, where the stroke ends on release.
          gesture.lastPoint = point;
        }
      }
      this.scheduleBrushCursor();
      this.schedulePaintSummary();
      return;
    }
    if (gesture.phase === 'outline') {
      const point = this.mapCoordinate(event, true);
      if (point) {
        this.pointerCoordinate = point;
        this.addOutlineCorner(event, point);
        this.refreshImmediatePreview();
      }
      return;
    }
    if (gesture.phase === 'resize') {
      const dx = event.clientX - gesture.anchorClient.x;
      this.setBrushRadiusKm(gesture.baseRadiusKm * Math.pow(2, dx / 140));
      return;
    }
    if (gesture.phase === 'road') {
      if (gesture.source) return;
      const point = this.mapCoordinate(event, true);
      // A river line and a wall take a held press: a point dragged, or a
      // course sketched.
      if (point && ['river-line', 'wall'].includes(gesture.tool)
          && this.moveRiverLinePress(event, point)) return;
      if (point) {
        gesture.current = { lat: point.lat, lon: point.lon };
        this.pointerCoordinate = point;
        this.refreshImmediatePreview();
      }
      return;
    }
    if (gesture.phase === 'polygon') {
      const point = this.mapCoordinate(event, true);
      if (point) {
        const last = gesture.points[gesture.points.length - 1];
        gesture.current = event.shiftKey && gesture.tool !== 'region'
          ? this.snapAngle(last, point) : { lat: point.lat, lon: point.lon };
        this.pointerCoordinate = point;
        this.refreshImmediatePreview();
      }
      return;
    }
    if (gesture.phase === 'svg') {
      const point = this.mapCoordinate(event, true);
      if (point) this.pointerCoordinate = point;
      gesture.currentClient = { x: event.clientX, y: event.clientY };
      gesture.snap = event.shiftKey;
      if (Math.hypot(event.clientX - gesture.anchorClient.x,
        event.clientY - gesture.anchorClient.y) > GESTURE_MOVE_PX) {
        gesture.dragged = true;
      }
      gesture.islands = this.svgPlacement(gesture);
      this.updateToolControls();
      this.refreshImmediatePreview();
      return;
    }
    if (gesture.phase === 'shape') {
      const point = this.mapCoordinate(event, true);
      if (point) this.pointerCoordinate = point;
      gesture.currentClient = { x: event.clientX, y: event.clientY };
      gesture.snap = event.shiftKey;
      if (Math.hypot(event.clientX - gesture.anchorClient.x,
        event.clientY - gesture.anchorClient.y) > GESTURE_MOVE_PX) {
        gesture.dragged = true;
      }
      gesture.points = this.shapeDragCorners(gesture);
      this.updateToolControls();
      this.refreshImmediatePreview();
      return;
    }
    if (gesture.phase === 'line') {
      const point = this.mapCoordinate(event, true);
      if (point) {
        gesture.current = event.shiftKey ? this.snapAngle(gesture.anchor, point)
          : { lat: point.lat, lon: point.lon };
        this.pointerCoordinate = gesture.current;
        this.updateToolControls();
        this.refreshImmediatePreview();
      }
      return;
    }
    if (gesture.phase === 'region') {
      const point = this.mapCoordinate(event, true);
      if (point) {
        gesture.current = { lat: point.lat, lon: point.lon };
        this.pointerCoordinate = point;
      }
      if (Math.hypot(event.clientX - gesture.anchorClient.x,
        event.clientY - gesture.anchorClient.y) > GESTURE_MOVE_PX) {
        gesture.dragged = true;
      }
      this.refreshImmediatePreview();
      return;
    }
    const travelled = Math.hypot(event.clientX - gesture.anchorClient.x,
      event.clientY - gesture.anchorClient.y);
    if (gesture.phase === 'press' && travelled > GESTURE_MOVE_PX) {
      this.promoteGestureToSizing();
    }
    // A height is stated in pixels and stays readable anywhere on screen; a
    // place is stated in degrees, so it only follows the pointer over the map.
    const point = gesture.phase === 'path' && !this.pointerOverPlate(event)
      ? null : this.mapCoordinate(event, true);
    if (point) this.pointerCoordinate = point;

    if (this.gesture.phase === 'sizing' && point) {
      const geometry = window.AtlasMapGeometry;
      const planet = this.currentPlanetRadiusKm();
      const preview = window.AtlasSculptPreview;
      if (geometry && planet && preview) {
        const reach = geometry.greatCircleDistanceKm(
          gesture.anchor, point, planet);
        if (reach != null && this.activeGesture().size) {
          this.setBrushRadiusKm(preview.brushRadiusForFootprint(
            this.activeTool, reach));
        }
        if (this.activeGesture().direction && travelled > GESTURE_MOVE_PX) {
          const bearing = geometry.initialBearingDegrees(gesture.anchor, point);
          // The brushes describe an axis, so a drag south-west and a drag
          // north-east mean the same range. A stamp or a measured landform
          // turns through a whole circle and keeps its size.
          if (bearing != null && this.activeTool === 'stamp') this.setStampTurnDeg(bearing);
          else if (bearing != null && (this.activeTool === 'measured'
            || this.activeTool === 'island-outline')) this.setLandformTurnDeg(bearing);
          else if (bearing != null) this.setBrushBearingDeg(((bearing % 180) + 180) % 180);
        }
      }
    } else if (this.gesture.phase === 'node' || this.gesture.phase === 'height') {
      if (travelled > GESTURE_MOVE_PX) this.gesture.promoted = true;
      const lifted = (gesture.anchorClient.y - event.clientY)
        * GESTURE_METRES_PER_PX;
      const metres = this.setBrushIntensityM(gesture.baseIntensityM + lifted);
      if (this.gesture.phase === 'node' && this.gesture.promoted) {
        const node = gesture.nodes[gesture.nodeIndex];
        if (node) node.height_m = this.gestureChangeSign() * metres;
      }
    }
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  handleGestureRelease(event) {
    const press = this._heightPickPress;
    if (press && press.event.pointerId === event?.pointerId) {
      this._heightPickPress = null;
      this.suppressNextMapClick();
      if (event.type !== 'pointercancel' && press.tool === this.activeTool) this.sampleTargetAt(press.point);
      return;
    }
    if (this._selectionPointerStart && (!event || event.button === 0)) {
      if (this._selectionPointerStart.moved) this.suppressNextMapClick();
      this._selectionPointerStart = null;
    }
    if (this.markerDrag && (!event || event.button === 0
        || event.type === 'pointercancel')) {
      this.releaseMarkerDrag(event);
      return;
    }
    const gesture = this.gesture;
    if (!gesture || (event && event.button !== 0 && event.type !== 'pointercancel')) return;
    if (gesture.tool === 'move-island') {
      this.finishIslandMove(event?.type === 'pointercancel');
      return;
    }
    if (gesture.tool === 'plate-motion') {
      this.finishPlateMotion(event?.type === 'pointercancel');
      return;
    }
    if (gesture.tool === 'mountain-guide') {
      this.finishMountainGuideStroke(event?.type === 'pointercancel', event);
      return;
    }
    if (gesture.tool === 'archipelago') {
      if (event?.type === 'pointercancel') this.cancelArchipelagoStroke();
      else this.finishArchipelagoStroke();
      return;
    }
    if (gesture.phase === 'paint') {
      if (event?.type === 'pointercancel') this.cancelPaintStroke();
      else this.finishPaintStroke();
      return;
    }
    if (gesture.phase === 'line') {
      if (event?.type === 'pointercancel') this.cancelGesture(editorText('Cancelled the line'));
      else this.finishStraightLine();
      return;
    }
    if (gesture.phase === 'outline') {
      if (event?.type === 'pointercancel') this.cancelGesture(editorText('Cancelled the outline'));
      else this.finishOutline();
      return;
    }
    if (gesture.phase === 'resize') {
      this.gesture = null;
      this.suppressNextMapClick();
      this.flashFeedback(editorText('Brush {radius}', { radius: editorDisplayUnit('distance-km', this.brushRadiusKm, 0) }));
      this.updateToolControls();
      this.scheduleBrushCursor();
      return;
    }
    if (gesture.phase === 'svg') {
      if (event?.type === 'pointercancel') this.cancelGesture(editorText('Cancelled the drawing'));
      else this.finishSvgPlacement();
      return;
    }
    if (gesture.phase === 'shape') {
      if (event?.type === 'pointercancel') {
        this.cancelGesture(gesture.tool === 'region' ? editorText('Cancelled the region') : editorText('Cancelled the polygon'));
      } else this.finishShapeDrag();
      return;
    }
    if (gesture.phase === 'polygon' || gesture.phase === 'road') {
      // Each corner is its own click; the shape stays open until it is closed.
      this.suppressNextMapClick();
      if (gesture.tool === 'river-line') this.endRiverLinePress();
      else if (gesture.tool === 'wall') this.endWallPress();
      return;
    }
    if (gesture.phase === 'region') {
      const region = this.regionFromGesture(gesture);
      this.gesture = null;
      this.suppressNextMapClick();
      this.refreshImmediatePreview();
      if (region && event?.type !== 'pointercancel') this.promptDescribedRegion(region);
      return;
    }
    if (this._gestureHoldTimer) {
      this.cancelLater(this._gestureHoldTimer);
      this._gestureHoldTimer = null;
    }
    if (gesture.phase === 'press') {
      // A plain click: the panel's numbers, placed where it was clicked.
      this.gesture = null;
      this.updateToolControls();
      return;
    }
    if (gesture.phase === 'node') {
      gesture.phase = 'path';
      gesture.nodeIndex = null;
      // A peak given no height of its own follows the range's height.
      if (!gesture.promoted) {
        const node = gesture.nodes[gesture.nodes.length - 1];
        if (node) node.height_m = null;
        this.setBrushIntensityM(gesture.baseIntensityM);
      }
      this.updateToolControls();
      this.refreshImmediatePreview();
      return;
    }
    if (gesture.phase === 'sizing') {
      if (this.activeGesture().height) {
        this.enterHeightPhase();
      } else {
        this.commitGesture();
      }
    }
  }

  enterHeightPhase() {
    const gesture = this.gesture;
    if (!gesture) return;
    gesture.phase = 'height';
    gesture.promoted = false;
    gesture.baseIntensityM = this.brushIntensityM;
    // Height is measured from wherever the pointer is now, so entering this
    // step never jumps the number the author was just looking at.
    gesture.anchorClient = this._pointerClient
      ? { ...this._pointerClient } : { ...gesture.anchorClient };
    const container = document.getElementById('map-container');
    if (container) container.style.cursor = 'ns-resize';
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  /** End the trail: two peaks or more make a range, one makes a single brush. */
  finishGesturePath() {
    const gesture = this.gesture;
    if (!gesture?.nodes?.length) return;
    gesture.phase = 'path-done';
    if (this.activeGesture().height) this.enterHeightPhase();
    else this.commitGesture();
  }

  handleGestureKey(event) {
    if (this.islandMove && event.key === 'Escape') {
      event.preventDefault();
      if (this.gesture?.tool === 'move-island') this.finishIslandMove(true);
      else this.releaseIslandMove(editorText('Let go of the island'));
      return;
    }
    if (this.gesture?.tool === 'plate-motion' && event.key === 'Escape') {
      event.preventDefault();
      this.finishPlateMotion(true);
      return;
    }
    if (this.gesture?.tool === 'mountain-guide' && event.key === 'Escape') {
      event.preventDefault();
      this.finishMountainGuideStroke(true);
      return;
    }
    if (this.movingBuiltIsland && event.key === 'Escape') {
      event.preventDefault();
      this.movingBuiltIsland = null;
      this.flashFeedback(editorText('Move cancelled'));
      this.updateCursor();
      return;
    }
    if (this.markerDrag && event.key === 'Escape') {
      event.preventDefault();
      this.markerDrag = null;
      this.flashFeedback(editorText('Move cancelled'));
      this.updateCursor();
      this.syncPreviewOverlay();
      return;
    }
    if (!this.gesture && this.realmAwaitingCapital
        && (event.key === 'Enter' || event.key === 'Escape')
        && !event.target?.closest?.('input, textarea, select, [contenteditable="true"]')) {
      event.preventDefault();
      if (event.key === 'Escape') {
        this.realmAwaitingCapital = null;
        this.pendingRegion = null;
        this.refreshImmediatePreview();
        const hint = document.getElementById('editor-realm-hint');
        if (hint) hint.textContent = editorText('Realms traced on this world. Founding them rebuilds only the peoples.');
        this.flashFeedback(editorText('Cancelled the realm'));
        return;
      }
      this.finishRealmCapital(null);
      return;
    }
    if (!this.gesture) return;
    const target = event.target;
    if (target?.closest?.('input, textarea, select, [contenteditable="true"]')) {
      return;
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      if (this.gesture.phase === 'paint') {
        this.cancelPaintStroke();
        this.flashFeedback(editorText('Cancelled the stroke'));
        return;
      }
      if (this.gesture.tool === 'archipelago') {
        this.cancelArchipelagoStroke();
        this.flashFeedback(editorText('Cancelled the archipelago'));
        return;
      }
      if (this.gesture.phase === 'road') {
        this.cancelGesture(this.gesture.tool === 'river-line'
          ? editorText('Cancelled the river line')
          : this.gesture.tool === 'wall' ? editorText('Cancelled the wall')
            : editorText('Cancelled the road'));
        return;
      }
      if (this.gesture.phase === 'outline') {
        this.cancelGesture(editorText('Cancelled the outline'));
        return;
      }
      const drawn = ['polygon', 'shape'].includes(this.gesture.phase)
        && !['region', 'realm'].includes(this.gesture.tool);
      this.cancelGesture(drawn ? editorText('Cancelled the polygon')
        : this.gesture.phase === 'line' ? editorText('Cancelled the line')
          : ['region', 'polygon', 'shape'].includes(this.gesture.phase)
            ? editorText('Cancelled the region') : editorText('Cancelled the placement'));
    } else if (event.key === 'Enter') {
      event.preventDefault();
      if (this.gesture.phase === 'polygon') this.finishPolygon();
      else if (this.gesture.phase === 'road') this.finishRoad();
      else if (this.gesture.phase === 'path') this.finishGesturePath();
      else if (this.gesture.phase === 'height') this.commitGesture();
    } else if (event.key === 'Backspace' && this.gesture.phase === 'polygon') {
      event.preventDefault();
      this.gesture.points.pop();
      if (!this.gesture.points.length) {
        this.cancelGesture(this.gesture.tool === 'region' ? editorText('Cancelled the region')
          : this.gesture.tool === 'realm' ? editorText('Cancelled the border') : editorText('Cancelled the polygon'));
      }
      else { this.flashFeedback(this.gestureNarration()); this.refreshImmediatePreview(); }
    } else if (this.gesture.tool === 'river-line' && this.gesture.riverSource
        && ['[', ']', 'ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) {
      event.preventDefault();
      if (event.key === '[' || event.key === ']') {
        const input = document.getElementById('river-source-strength');
        if (input) {
          const delta = (event.key === ']' ? 1 : -1) * (event.shiftKey ? 200 : 50);
          const next = Math.max(Number(input.min || 20), Math.min(Number(input.max || 2500), Number(input.value) + delta));
          input.value = String(next);
          this.renderRiverSourceControls();
          this.retraceActiveRiverSource();
        }
      } else {
        const step = event.shiftKey ? 2.0 : event.altKey ? 0.1 : 0.5;
        const dLon = event.key === 'ArrowLeft' ? -step : event.key === 'ArrowRight' ? step : 0;
        const dLat = event.key === 'ArrowUp' ? step : event.key === 'ArrowDown' ? -step : 0;
        this.nudgeRiverSource(dLon, dLat);
      }
    } else if (this.gesture.tool === 'river-line' && this.gesture.spline && !event.altKey
        && (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'z') {
      event.preventDefault();
      this.undoSplineStep();
    } else if (this.gesture.tool === 'river-line' && this.gesture.spline
        && ['[', ']', '+', '=', 'Delete', 's', 'S', 'w', 'W',
          'ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) {
      event.preventDefault();
      if (event.key === '[') this.selectSplineNode((this.gesture.activeIndex ?? 0) - 1);
      else if (event.key === ']') this.selectSplineNode((this.gesture.activeIndex ?? 0) + 1);
      else if (event.key === '+' || event.key === '=') this.addSplineBend();
      else if (event.key === 'Delete') this.removeSplineNode();
      else if (event.key === 's' || event.key === 'S') this.smoothSpline();
      else if (event.key === 'w' || event.key === 'W') {
        this.gesture.stretch = !this.gesture.stretch;
        this.renderRiverSplineControls();
        this.refreshImmediatePreview();
      } else {
        const step = event.shiftKey ? 2.0 : event.altKey ? 0.1 : 0.5;
        const dLon = event.key === 'ArrowLeft' ? -step : event.key === 'ArrowRight' ? step : 0;
        const dLat = event.key === 'ArrowUp' ? step : event.key === 'ArrowDown' ? -step : 0;
        this.nudgeSplineNode(dLon, dLat);
      }
    } else if (event.key === 'Backspace' && this.gesture.phase === 'road') {
      event.preventDefault();
      if (this.gesture.source) return;
      if (this.gesture.tool === 'river-line' && this.gesture.spline) {
        this.removeSplineNode();
        return;
      }
      const river = this.gesture.tool === 'river-line';
      const wall = this.gesture.tool === 'wall';
      this.gesture.points.pop();
      if (!this.gesture.points.length) {
        this.cancelGesture(river ? editorText('Cancelled the river line')
          : wall ? editorText('Cancelled the wall') : editorText('Cancelled the road'));
      } else {
        this.flashFeedback(this.gestureNarration());
        this.refreshImmediatePreview();
        if (river) this.scheduleRiverLineCheck();
      }
    } else if (event.key === 'Backspace' && this.gesture.phase === 'path') {
      event.preventDefault();
      this.gesture.nodes.pop();
      if (!this.gesture.nodes.length) this.cancelGesture(editorText('Cancelled the range'));
      else this.refreshImmediatePreview();
    }
  }

  handleSculptShortcut(event) {
    if (!(event.metaKey || event.ctrlKey) || event.altKey
        || !['z', 'y'].includes(event.key.toLowerCase())
        || event.defaultPrevented || this.gesture) return;
    if (!document.getElementById('editor-toolbar')?.open
        || !document.getElementById('tab-studio')?.classList.contains('active')
        || document.querySelector('.modal:not(.hidden), .cmdk:not([hidden])')) return;
    if (event.target?.closest?.('input, textarea, select, [contenteditable="true"]')) return;
    const redo = event.key.toLowerCase() === 'y' || event.shiftKey;
    if (!(redo ? this.redoStack.length : this.history.length)) return;
    event.preventDefault();
    if (redo) this.redo(); else this.undo();
  }

  /** True while the Sculptor is open on the World map. */
  sculptorOpen() {
    return Boolean(document.getElementById('editor-toolbar')?.open
      && document.getElementById('tab-studio')?.classList.contains('active'));
  }

  /* The Region panel is open and Describe a region is the tool. The panel
     took the Sculptor's slot; the outline and the live ground stay. */
  regionPlaceOpen() {
    const panel = document.getElementById('regions-panel');
    return this.activeTool === 'region' && Boolean(panel)
      && !panel.classList.contains('hidden');
  }

  /* Space turns the brush into a hand and Alt inverts it, for as long as
     they are held -- the grammar Krita and Photoshop taught everyone. */
  handleModifierKey(event, down) {
    const typing = event.target?.closest?.(
      'input, textarea, select, [contenteditable="true"]');
    if (event.code === 'Space' || event.key === ' ') {
      if (down && (typing || event.target?.closest?.('button, a, summary'))) return;
      if (!this.sculptorOpen() || this.activeTool === 'view') {
        if (!down && this.spaceHeld) { this.spaceHeld = false; this.updateCursor(); }
        return;
      }
      if (down) event.preventDefault();
      if (this.spaceHeld !== down) {
        this.spaceHeld = down;
        this.updateCursor();
        this.scheduleBrushCursor();
      }
      return;
    }
    if (event.key === 'Alt') {
      if (down && this.sculptorOpen() && this.isBrushTool()) event.preventDefault();
      if (this.altHeld !== down) {
        this.altHeld = down;
        this.scheduleBrushCursor();
        this.updateToolControls();
      }
    }
  }

  /* Alt as the pointer sees it. A key-up the page never receives (Alt+Tab,
     or Windows giving a lone Alt to the window menu) left Alt "held", so
     Paint land painted sea and Paint sea painted land until Alt was pressed
     again. Every pointer event carries the real state. */
  syncAltFromPointer(event) {
    if (typeof event?.altKey !== 'boolean' || event.altKey === this.altHeld) return;
    this.altHeld = event.altKey;
    this.scheduleBrushCursor();
    this.updateToolControls();
  }

  /** True for a plain key the open Sculptor answers: L, B and the tool
      letters. The map's own one-letter shortcuts (atlas-command.js) hear a
      key on the document before the Sculptor hears it on the window, so
      they ask this first and leave such a key alone. */
  ownsKey(event) {
    if (!this.sculptorOpen() || event.metaKey || event.ctrlKey || event.altKey) return false;
    const key = String(event.key || '').toLowerCase();
    if (this.gesture?.tool === 'river-line' && this.gesture.spline
        && ['s', 'w', '+', '=', '[', ']'].includes(key)) {
      return true;
    }
    if (this.gesture?.tool === 'river-line' && this.gesture.riverSource
        && ['[', ']'].includes(key)) {
      return true;
    }
    return key === 'b' || (key === 'l' && !event.shiftKey)
      || (key.length === 1 && Boolean(SCULPT_TOOL_KEYS[key]));
  }

  /** [ ] resize, Shift+[ ] strength, L cycles the view, letters pick tools. */
  handleBrushKey(event) {
    if (event.defaultPrevented || event.metaKey || event.ctrlKey) return;
    if (!this.sculptorOpen()) return;
    if (event.target?.closest?.('input, textarea, select, [contenteditable="true"]')) return;
    if (document.querySelector('.modal:not(.hidden), .cmdk:not([hidden])')) return;
    const key = event.key;
    if (['[', ']', '{', '}'].includes(key)) {
      event.preventDefault();
      const grow = key === ']' || key === '}';
      if (event.shiftKey || key === '{' || key === '}') {
        this.setBrushStrength(this.brushStrength + (grow ? 0.1 : -0.1));
        this.flashFeedback(editorText('Strength {percent}%', { percent: Math.round(this.brushStrength * 100) }));
      } else {
        this.setBrushRadiusKm(this.brushRadiusKm * (grow ? 1.25 : 0.8));
        this.flashFeedback(editorText('Brush {radius}', { radius: editorDisplayUnit('distance-km', this.brushRadiusKm, 0) }));
      }
      return;
    }
    if (this.gesture || event.altKey) return;
    if (key === 'Escape') {
      // Handled: the next Escape, not this one, closes the Sculptor.
      if (this.eyedropperArmed) { event.preventDefault(); this.setEyedropper(false); return; }
      if (this.activeTool !== 'view') { event.preventDefault(); this.selectTool('view'); }
      return;
    }
    if (key.toLowerCase() === 'l' && !event.shiftKey) {
      event.preventDefault();
      const order = ['terrain', 'change', 'off'];
      this.setLiveView(order[(order.indexOf(this.liveView) + 1) % order.length]);
      return;
    }
    if (key.length !== 1) return;
    const tool = SCULPT_TOOL_KEYS[key.toLowerCase()];
    if (!tool) return;
    event.preventDefault();
    this.selectTool(tool);
  }

  cancelGesture(message) {
    const had = Boolean(this.gesture);
    this.endGesture();
    if (had && message) this.flashFeedback(message);
  }

  endGesture() {
    if (this._gestureHoldTimer) {
      this.cancelLater(this._gestureHoldTimer);
      this._gestureHoldTimer = null;
    }
    if (this.gesture?.phase === 'paint') this.live?.cancelStroke();
    if (this.gesture?.tool === 'archipelago') this.live?.dropDraft?.();
    const river = this.gesture?.tool === 'river-line';
    this.gesture = null;
    if (river) {
      this.renderRiverLineMode();
      this.renderRiverLineHint();
    }
    this.updateCursor();
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  commitGesture() {
    const gesture = this.gesture;
    const operation = this.prospectiveOperation({ provisional: false });
    this.endGesture();
    if (!gesture || !operation) return;
    const { lat, lon, ...rest } = operation;
    this.addTerrainOperation(
      parseFloat(Number(lat).toFixed(2)),
      parseFloat(Number(lon).toFixed(2)), rest);
  }

  /** The operation the map is currently describing, gesture or hover. */
  prospectiveOperation(options = {}) {
    const preview = window.AtlasSculptPreview;
    if (this.isBrushTool() || this.isShapeTool()) return null;
    const template = this.operationForActiveTool();
    if (!preview || !template) return null;
    const gesture = this.gesture;
    const nodes = gesture?.nodes || [];
    if (nodes.length) {
      const provisional = options.provisional !== false
        && gesture.phase === 'path' && this.pointerCoordinate;
      const trail = provisional
        ? [...nodes, {
          lat: this.pointerCoordinate.lat, lon: this.pointerCoordinate.lon,
          height_m: null,
        }] : nodes;
      if (trail.length >= (preview.RANGE_MIN_NODES || 2)) {
        return preview.rangeOperationFromPath(template, trail,
          { roughness: this.brushRoughness });
      }
      return { ...template, lat: trail[0].lat, lon: trail[0].lon };
    }
    const centre = gesture?.anchor || this.pointerCoordinate;
    if (!centre) return null;
    return { ...template, lat: centre.lat, lon: centre.lon };
  }

  /* "Size" on a polygon is not its size: it is how far in from the edge the
     change fades in (polygon_falloff inward-v1), and only a polygon placed
     with one click takes its reach from it. A tester read "1,548 km centre
     to corner" beside "Size 225 km" as two sizes that disagreed, so the
     line names what each one measures. */
  polygonFadeFact() {
    return editorText('edge fades over {distance} (Size)', {
      distance: editorDisplayUnit('distance-km', this.brushRadiusKm, 0) });
  }

  /** The limit, in the few words the pointer's readout has room for. */
  groundLimitFact() {
    const limit = this.groundLimit();
    if (!limit) return '';
    return limit.blob ? editorText('finer than this world’s cells') : editorText('sides will round off');
  }

  /** A raised trail is a run of peaks; a carved one is a run of points. */
  trailNodeWord(deltaM = null) {
    const sign = deltaM === null ? this.gestureChangeSign()
      : (Number(deltaM) < 0 ? -1 : 1);
    return sign < 0 ? 'point' : 'peak';
  }

  /** What the pointer is doing right now, in words: the facts, joined by
      " · ", then " — " and what the pointer can do next. The readout beside
      the pointer keeps what comes before the " — ". */
  gestureNarration() {
    const gesture = this.gesture;
    const preview = window.AtlasSculptPreview;
    if (!preview) return '';
    const said = (facts, next) => `${facts.filter(Boolean).join(' · ')} — ${next}`;
    if (!gesture) {
      if (this.isBrushTool() && this.altHeld
          && preview.toolProfile(this.activeTool).invert) {
        // English names the tool in lower case; a translated name keeps its own capitals.
        const tool = preview.toolProfile(this.effectiveBrushTool()).name;
        return editorText('Alt held — painting {tool} instead', {
          tool: editorText(tool) === tool ? tool.toLowerCase() : editorText(tool) });
      }
      if (this.isBrushTool() && this.altHeld && this.activeTool === 'cliff') {
        return editorText('Alt held — the other side of the line rises');
      }
      if (this.eyedropperArmed) return editorText('Click the map to take its height');
      return '';
    }
    if (gesture.phase === 'paint') {
      const summary = this.live?.summary?.();
      const planet = this.live?.grid?.radiusKm;
      const woodland = this.isWoodlandTool(gesture.tool);
      const biome = this.isBiomeTool(gesture.tool);
      return said([
        editorText(preview.toolProfile(gesture.tool).name),
        editorText('{radius} brush', { radius: editorDisplayUnit('distance-km', this.brushRadiusKm, 0) }),
        summary && planet ? (woodland
          ? editorText('{area} of land hatched so far', {
            area: editorDisplayUnit('area-km2', summary.stroke_land_km2 || 0, 0) })
          : biome
            ? editorText('{area} of land so far', {
              area: editorDisplayUnit('area-km2', summary.stroke_land_km2 || 0, 0) })
            : editorText('{area} changed so far', {
              area: editorDisplayUnit('area-km2', summary.affected_area_km2, 0) })) : '',
      ], editorText('release to keep it, Esc to cancel'));
    }
    if (gesture.phase === 'resize') {
      return said([
        editorText('Brush {radius}', { radius: editorDisplayUnit('distance-km', this.brushRadiusKm, 0) }),
      ], editorText('drag left or right, release to keep it'));
    }
    const pointCount = count => (count === 1
      ? editorText('{count} point', { count }) : editorText('{count} points', { count }));
    if (gesture.source && gesture.tool === 'river-line') return this.riverRouteHint();
    if (gesture.phase === 'road' && gesture.tool === 'river-line') {
      if (gesture.riverSource) {
        const summary = this.riverSourceConsequences(gesture.trace);
        return summary
          ? `${summary} — ${editorText('drag or use arrow keys to move, [ / ] for strength, Enter to stage')}`
          : editorText('Click or drag on land to place a river source.');
      }
      const count = gesture.points.length;
      const planet = this.currentPlanetRadiusKm() || 6371;
      const evaluated = gesture.spline ? this.riverLineApi()?.evaluateSpline?.(gesture.points) || gesture.points : gesture.points;
      const length = evaluated.length > 1
        ? window.AtlasMapGeometry?.pathDistanceKm?.(evaluated, planet) || 0 : 0;
      if (gesture.spline) {
        const active = (gesture.activeIndex ?? 0) + 1;
        return said([
          gesture.pickedRiver || editorText('River spline'),
          editorText('Node {index} of {count}', { index: active, count }),
          length >= 1 ? editorDisplayUnit('distance-km', length, 0) : '',
        ], editorText('drag a node or use arrows to move, [ / ] to switch nodes, + to add a bend, S to smooth, Enter to stage'));
      }
      return said([
        editorText('River line'), pointCount(count),
        length >= 1 ? editorDisplayUnit('distance-km', length, 0) : '',
      ], count >= 2
        ? editorText('drag a point to move it; click the last point again or press Enter to save')
        : editorText('click the next point, or drag to sketch the course'));
    }
    if (gesture.phase === 'road' && gesture.tool === 'wall') {
      const count = gesture.points.length;
      const planet = this.currentPlanetRadiusKm() || 6371;
      const length = count > 1
        ? window.AtlasMapGeometry?.pathDistanceKm?.(gesture.points, planet) || 0 : 0;
      const kind = document.getElementById('editor-wall-class')?.value || 'great_wall';
      return said([
        editorText(ROUTE_KIND_LABELS[kind] || 'Wall'), pointCount(count),
        length >= 1 ? editorDisplayUnit('distance-km', length, 0) : '',
      ], count >= 2
        ? editorText('drag a point to move it; click the last point again or press Enter to finish')
        : editorText('click the next point, or drag to sketch the wall'));
    }
    if (gesture.phase === 'road') {
      const count = gesture.points.length;
      const planet = this.currentPlanetRadiusKm() || 6371;
      const length = count > 1
        ? window.AtlasMapGeometry?.pathDistanceKm?.(gesture.points, planet) || 0 : 0;
      const joined = gesture.points.filter(point => point.town).map(point => point.town);
      const kind = document.getElementById('editor-road-class')?.value || 'spur';
      return said([
        ROUTE_KIND_LABELS[kind] || editorText('Road'), pointCount(count),
        length >= 1 ? editorDisplayUnit('distance-km', length, 0) : '',
        joined.length ? editorText('joins {towns}', {
          towns: joined.reduce((first, second) => editorText('{first} and {second}', { first, second })) }) : '',
      ], count >= 2 ? editorText('click the last point again or press Enter to finish')
        : editorText('click the next point; an end within {distance} of a town joins it', {
          distance: editorDisplayUnit('distance-km', this.roadJoinKm(), 0) }));
    }
    if (gesture.phase === 'polygon') {
      const count = gesture.points.length;
      const brush = !['region', 'realm'].includes(gesture.tool);
      return said([
        brush ? editorText('{tool} polygon', { tool: editorText(preview.toolProfile(gesture.tool).name) })
          : gesture.tool === 'realm' ? editorText('Realm border') : '',
        count === 1 ? editorText('{count} corner', { count }) : editorText('{count} corners', { count }),
      ], brush
        ? (count >= 3 ? editorText('click the first corner or press Enter to fill the shape; Shift snaps bearing to 15°')
          : editorText('click the next corner; Shift snaps bearing to 15°'))
        : (count >= 3 ? editorText('click the first corner or press Enter to close the shape')
          : editorText('click the next corner')));
    }
    if (gesture.phase === 'outline') {
      const count = gesture.points.length;
      return said([
        editorText(gesture.tool === 'coast-lasso' ? 'Coast lasso' : 'Built island outline'),
        count === 1 ? editorText('{count} corner', { count }) : editorText('{count} corners', { count }),
      ], editorText('release to close it, Esc cancels'));
    }
    if (gesture.phase === 'svg') {
      const count = gesture.islands?.length || 0;
      return said([
        editorText('Islands from {name}', { name: this.svgIslands?.name || 'SVG' }),
        count === 1 ? editorText('{count} island', { count }) : editorText('{count} islands', { count }),
        editorText('{distance} across', { distance: editorDisplayUnit('distance-km', gesture.acrossKm || 0, 0) }),
        editorText('turned {degrees}°', { degrees: Math.round(gesture.turnDeg || 0) }),
      ], gesture.dragged
        ? editorText('release to raise them, Shift snaps the turn to 15°, Esc cancels')
        : editorText('drag to size and turn them, or release to use the size typed in the panel'));
    }
    if (gesture.phase === 'shape') {
      const brush = gesture.tool !== 'region';
      const planet = this.live?.grid?.radiusKm || this.currentPlanetRadiusKm() || 6371;
      const corner = gesture.points?.[0];
      const reach = corner
        ? window.AtlasMapGeometry?.greatCircleDistanceKm?.(gesture.anchor, corner, planet) || 0 : 0;
      const next = brush
        ? (gesture.equilateral ? editorText('release to fill it, Shift snaps the angle, Esc cancels')
          : editorText('release to fill it, Shift keeps it in proportion, Esc cancels'))
        : (gesture.equilateral ? editorText('release to describe it, Shift snaps the angle, Esc cancels')
          : editorText('release to describe it, Shift keeps it in proportion, Esc cancels'));
      return said([
        brush ? editorText(preview.toolProfile(gesture.tool).name) : '',
        gesture.equilateral
          ? editorText('{sides}-sided equilateral polygon', { sides: gesture.sides })
          : editorText('{sides}-sided polygon', { sides: gesture.sides }),
        reach >= 1 ? editorText('{distance} centre to corner', {
          distance: editorDisplayUnit('distance-km', reach, 0) }) : '',
        brush && !['built-island', 'land'].includes(gesture.tool) ? this.polygonFadeFact() : '',
        brush ? this.groundLimitFact() : '',
      ], next);
    }
    if (gesture.phase === 'line') {
      const planet = this.live?.grid?.radiusKm || this.currentPlanetRadiusKm() || 6371;
      const nodes = this.straightLineNodes(gesture.anchor, gesture.current);
      const length = nodes.length > 1
        ? window.AtlasMapGeometry.pathDistanceKm?.(nodes, planet) || 0 : 0;
      return said([
        editorText(preview.toolProfile(gesture.tool).name), editorText('straight line'),
        length >= 1 ? editorDisplayUnit('distance-km', length, 0) : '',
      ], editorText('release to paint it, Shift snaps bearing to 15°, Esc cancels'));
    }
    if (gesture.phase === 'region') {
      const region = this.regionFromGesture(gesture);
      if (!region) return '';
      return said([region.shape === 'circle'
        ? editorText('{radius} radius', { radius: editorDisplayUnit('distance-km', region.radius_km, 0) })
        : editorFlatSheet()
          ? editorText('{height} km by {width} km', {
            height: Math.round(Number(region.lat_span_deg) / 180 * editorFlatSheet().height_km),
            width: Math.round(Number(region.lon_span_deg) / 360 * editorFlatSheet().width_km) })
          : `${editorDecimal(region.lat_span_deg.toFixed(1))}° × ${editorDecimal(region.lon_span_deg.toFixed(1))}°`,
      ], editorText('release to describe it'));
    }
    // Read the numbers off the record that is about to be made. Two tools
    // derive a narrower or shallower edit from the shared brush, and the
    // figure beside the pointer has to be the one the terrain will get.
    const operation = this.prospectiveOperation();
    const radius = editorDisplayUnit('distance-km',
      Number(operation?.radius_km ?? this.brushRadiusKm), 0);
    const change = editorDisplayUnit('length-m', Math.abs(
      Number(operation?.delta_m ?? this.brushIntensityM)), 0);
    const carving = this.gestureChangeSign() < 0;
    const peaks = this.trailNodeWord() === 'peak';
    if (gesture.phase === 'sizing') {
      return said([
        editorText('{radius} across', { radius }),
        this.activeGesture().direction ? `${Math.round(this.brushBearingDeg)}°` : '',
      ], this.activeGesture().height
        ? (carving ? editorText('release to set the depth') : editorText('release to set the height'))
        : editorText('release to place it'));
    }
    if (gesture.phase === 'node') {
      const index = (gesture.nodeIndex ?? 0) + 1;
      if (gesture.promoted) {
        return said([
          peaks ? editorText('Peak {index}', { index }) : editorText('Point {index}', { index }), change,
        ], editorText('release to keep it'));
      }
      return said([
        peaks ? editorText('Peak {index} placed', { index }) : editorText('Point {index} placed', { index }),
      ], carving ? editorText('hold and drag to give it its own depth')
        : editorText('hold and drag to give it its own height'));
    }
    if (gesture.phase === 'path') {
      const planet = this.currentPlanetRadiusKm();
      const length = operation && planet
        ? preview.rangeLengthKm(operation, planet) : 0;
      const count = gesture.nodes.length;
      return said([
        peaks
          ? (count === 1 ? editorText('{count} peak', { count }) : editorText('{count} peaks', { count }))
          : pointCount(count),
        length >= 1 ? editorDisplayUnit('distance-km', length, 0) : '',
      ], peaks ? editorText('click the next peak, or click the last one again to finish')
        : editorText('click the next point, or click the last one again to finish'));
    }
    if (gesture.phase === 'height') {
      return said([
        carving ? editorText('Depth {change}', { change }) : editorText('Height {change}', { change }),
      ], editorText('move to adjust, click to place'));
    }
    return '';
  }

  recordOperation(bucket, value) {
    const prepared = window.AtlasSculptPreview?.prepareOperation(bucket, value)
      || structuredClone(value);
    this.pendingEdits[bucket].push(prepared);
    this.history.push({
      type: 'pending-add', bucket, value: structuredClone(prepared),
    });
    this.redoStack = [];
    this.updateEditsBadge();
    return prepared;
  }

  /** Remove one pending edit from the middle of the list (undoable). */
  removePendingOperation(bucket, index) {
    const rows = this.pendingEdits[bucket] || [];
    if (!(index >= 0 && index < rows.length)) return;
    const [value] = rows.splice(index, 1);
    this.history.push({ type: 'pending-remove', bucket, index,
      value: structuredClone(value) });
    this.redoStack = [];
    if (bucket === 'region_briefs') this.regionTerrain.delete(value.id);
    if (this.selectedOperationIndex === index) this.selectedOperationIndex = null;
    // A river line's valley keep goes with it.
    if (this.riverLineApi()?.isLine(value)) this.removeRiverLineKeep(value.id);
    this.releaseDragSelection();
    this.renderFeatureSelection();
    this.updateEditsBadge();
    this.flashFeedback(editorText('Removed the edit — Undo brings it back'));
  }

  /** Switch a pending edit off and on without losing it (undoable). */
  togglePendingOperation(index, bucket = 'elevation_nudges') {
    const row = (this.pendingEdits[bucket] || [])[index];
    if (!row) return;
    const before = row.enabled !== false;
    row.enabled = !before;
    this.history.push({ type: 'pending-toggle', bucket, id: row.id, before });
    this.redoStack = [];
    this.updateEditsBadge();
  }

  /* ----- the live terrain ------------------------------------------------ */

  /** Start (or reuse) loading the saved field for the open world. */
  ensureLive() {
    if (!this.live || !this.currentWorldId) return null;
    const promise = this.live.load(this.currentWorldId, this.currentRevision());
    promise?.catch?.(() => {});
    this.syncLive();
    this.updateWorkflow();
    return promise;
  }

  /** A rebuild has folded the pending edits into the saved world. The live
      ground used to be let go at once, and the map showed the world as it
      was before the edit until the rebuilt one had loaded, a few seconds
      later. It stays now, as drawn, until the world has reopened and its
      new map picture is on screen (or the world is closed, or a minute has
      passed); then the next brush starts from the new revision. */
  holdLiveUntilRebuilt(worldId) {
    if (!this.live) return;
    this._liveHeld = true;
    const image = document.getElementById('active-map-img');
    const shown = image?.currentSrc || image?.src || '';
    const started = Date.now();
    const settled = () => {
      const state = editorAppBridge().state || {};
      if (state.activeWorldId !== worldId || Date.now() - started > 60000) return true;
      if (state.isGenerating || state.mapDetailPending) return false;
      const now = image?.currentSrc || image?.src || '';
      return Boolean(image?.complete && image.naturalWidth > 0 && now && now !== shown
        && image.getAttribute('aria-busy') !== 'true');
    };
    const check = () => {
      if (!this._liveHeld) return;
      if (!settled()) { this.later(check, 100); return; }
      this._liveHeld = false;
      this.live?.unload();
      if (this.sculptorOpen()) this.ensureLive();
      this.layoutLive();
    };
    this.later(check, 100);
  }

  /** Pending brushes, then the ground edits described regions make -- the
      order the rebuild applies them in. */
  liveOperations() {
    const rows = this.pendingEdits.elevation_nudges || [];
    const operations = rows.map((op, index) => this.withMeasure(op, index, rows));
    for (const described of this.pendingEdits.region_briefs || []) {
      if (described.enabled === false) continue;
      const terrain = this.regionTerrain.get(described.id);
      if (terrain?.length) operations.push(...terrain);
    }
    return operations;
  }

  /* ----- measured strokes (Erode) --------------------------------------

     Erode runs the world's own erosion over the whole planet
     (world/sculpt_stroke.eroded_ground), which the browser does not. The
     server measures each Erode stroke after the pending edits before it
     (POST /sculpt-measure) and the live layer adds that change in the
     stroke's place, so what shows is what the rebuild applies there. An
     edit added, undone or changed before it measures it again. */

  isMeasuredStroke(op) {
    return op?.mode === 'stroke' && (window.AtlasSculptEngine?.MEASURED_TOOLS || []).includes(op.tool)
      && op.enabled !== false;
  }

  withMeasure(op, index, rows) {
    if (!this.isMeasuredStroke(op) || !op.id) return op;
    const key = `${this.currentRevision()}:${window.AtlasSculptPreview?.pendingDigest?.(
      rows.slice(0, index + 1).filter(row => row.enabled !== false)) || index}`;
    const held = this.strokeMeasures.get(op.id);
    if (held?.key === key) return held.measured ? { ...op, measured: held.measured } : op;
    if (held?.asking !== key) this.measureStroke(op.id, key);
    return op;
  }

  async measureStroke(id, key) {
    const worldId = this.currentWorldId;
    if (!worldId) return;
    this.strokeMeasures.set(id, { ...(this.strokeMeasures.get(id) || {}), asking: key });
    const lifecycle = this._lifecycleEpoch;
    const rows = this.pendingEdits.elevation_nudges || [];
    const upTo = rows.findIndex(row => row.id === id);
    if (upTo < 0) return;
    this.flashFeedback(editorText('Running the water over the stroke…'));
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/sculpt-measure`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ active_revision: this.currentRevision(), id,
            elevation_nudges: rows.slice(0, upTo + 1).filter(row => row.enabled !== false) }),
        });
      if (!this.isCurrent(lifecycle)) return;
      const body = await response.json();
      if (!this.isCurrent(lifecycle) || this.strokeMeasures.get(id)?.asking !== key) return;
      if (!response.ok) throw new Error(body.error || editorText('the stroke could not be measured'));
      this.strokeMeasures.set(id, { key, measured: { grid: body.grid, cells: body.cells,
        delta_m: body.delta_m, pending_digest: key } });
      this.syncLive();
      this.renderPreviewOverlays();
      const lowered = (body.delta_m || []).reduce((most, value) => Math.min(most, value), 0);
      this.flashFeedback(editorText('Erode · the water wore up to {depth} off {count} cells', {
        depth: editorDisplayUnit('length-m', -lowered, 0), count: (body.cells || []).length }));
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      this.strokeMeasures.set(id, { key, measured: null });
      this.flashProblem(editorText('Could not run the water over the stroke: {error}', {
        error: error.message }));
    }
  }

  syncLive() {
    if (!this.live) return;
    // A rebuild just folded the edits in: the ground stays as drawn until
    // the rebuilt map is (holdLiveUntilRebuilt).
    if (this._liveHeld) return;
    this.live.setOperations(this.liveOperations());
    // An Archipelago just drawn, undone or switched off is a chain more or less.
    if (this.activeTool === 'move-island') this.renderChainOptions();
    this.syncLiveCompare();
    this.layoutLive();
  }

  /* The Change view with an edit selected in the Edits list shades that
     edit's own change, before against after (sculpt-live compareEdit). */
  syncLiveCompare() {
    const index = this.liveView === 'change' && Number.isInteger(this.selectedOperationIndex)
      ? this.selectedOperationIndex : null;
    this.live?.compareEdit?.(index);
  }

  liveChanged(state) {
    if (state === 'loaded') {
      this.renderChainOptions();
      // A restored draft can be waiting for the field with no further
      // interaction to update its preview status or measured area.
      this.scheduleCumulativePreview(0);
      return;
    }
    this.renderPreviewSummary();
    this.updateWorkflow();
  }

  liveVisible() {
    if (!this.live?.ready || this.liveView === 'off' || !this.previewVisible) return false;
    if (!document.getElementById('editor-toolbar')?.open && !this.regionPlaceOpen()) return false;
    if (this._liveHeld) return true;
    const pending = this.liveOperations().length > 0 || Boolean(this.live.stroke);
    return pending || this.isTerrainTool();
  }

  plateRect() {
    const img = document.getElementById('active-map-img');
    if (!img || !window.AtlasMapGeometry) return null;
    const frame = editorAppBridge().currentGeoFrame?.() || null;
    const plate = window.AtlasMapGeometry.geoRectInLayout(img, frame);
    return plate && plate.width > 0 && plate.height > 0 ? plate : null;
  }

  layoutLive() {
    const canvas = document.getElementById('sculpt-live-canvas');
    const detail = document.getElementById('sculpt-live-detail');
    if (!canvas || !this.live) return;
    this.changes?.sync();
    const visible = this.liveVisible();
    canvas.classList.toggle('hidden', !visible);
    canvas.classList.toggle('is-change', this.liveView === 'change');
    detail?.classList.toggle('is-change', this.liveView === 'change');
    if (!visible) {
      this.showLiveDetail(null);
      return;
    }
    const plate = this.plateRect();
    if (!plate) return;
    canvas.style.left = `${plate.left}px`;
    canvas.style.top = `${plate.top}px`;
    canvas.style.width = `${plate.width}px`;
    canvas.style.height = `${plate.height}px`;
    this.live.layout(plate);
    // A window sampled for another sheet (a turn, a new projection) would
    // show the wrong ground until it is laid out again; one sampled for
    // another zoom shows the right ground, only softer, until then.
    if (!this.live.detail) this.showLiveDetail(null);
    this.scheduleLiveDetail();
  }

  /* The screen-resolution window over the visible part of the plate is
     laid out again once the map comes to rest, as the base map asks for its
     sharper tiles: never on every frame of a zoom, a pan or a turn. */
  scheduleLiveDetail() {
    if (this._liveDetailTimer) this.cancelLater(this._liveDetailTimer);
    this._liveDetailTimer = this.later(() => {
      this._liveDetailTimer = null;
      this.layoutLiveDetail();
    }, LIVE_DETAIL_SETTLE_MS);
  }

  layoutLiveDetail() {
    if (!this.live?.ready || !this.liveVisible()) { this.showLiveDetail(null); return; }
    const image = document.getElementById('active-map-img');
    const viewport = document.getElementById('map-viewport');
    const plate = this.plateRect();
    const frame = editorAppBridge().currentGeoFrame?.() || null;
    const screen = image && window.AtlasMapGeometry?.geoRectForImage?.(image, frame);
    if (!plate || !viewport || !screen || !(screen.width > 0 && screen.height > 0)) {
      this.showLiveDetail(null);
      return;
    }
    const seen = viewport.getBoundingClientRect();
    const x0 = Math.max(0, (seen.left - screen.left) / screen.width);
    const x1 = Math.min(1, (seen.right - screen.left) / screen.width);
    const y0 = Math.max(0, (seen.top - screen.top) / screen.height);
    const y1 = Math.min(1, (seen.bottom - screen.top) / screen.height);
    if (!(x1 > x0 && y1 > y0)) { this.showLiveDetail(null); return; }
    const ratio = window.devicePixelRatio || 1;
    const view = {
      x0, y0, x1, y1, pixelRatio: ratio,
      width: Math.round((x1 - x0) * screen.width * ratio),
      height: Math.round((y1 - y0) * screen.height * ratio),
    };
    this.showLiveDetail(this.live.layoutDetail(view) ? { plate, view } : null);
  }

  /** Show the window where `placed` says (in the plate's layout space), or
      hide it; the whole-plate canvas under it is clipped to the rest, so a
      translucent Change view is not drawn twice where they overlap. */
  showLiveDetail(placed) {
    const canvas = document.getElementById('sculpt-live-canvas');
    const detail = document.getElementById('sculpt-live-detail');
    if (!detail) return;
    detail.classList.toggle('hidden', !placed);
    if (!placed) {
      if (canvas) canvas.style.clipPath = '';
      return;
    }
    const { plate, view } = placed;
    detail.style.left = `${plate.left + view.x0 * plate.width}px`;
    detail.style.top = `${plate.top + view.y0 * plate.height}px`;
    detail.style.width = `${(view.x1 - view.x0) * plate.width}px`;
    detail.style.height = `${(view.y1 - view.y0) * plate.height}px`;
    const [left, top, right, bottom] = [view.x0, view.y0, view.x1, view.y1]
      .map(value => `${(value * 100).toFixed(4)}%`);
    if (canvas) {
      canvas.style.clipPath = `polygon(evenodd, 0 0, 100% 0, 100% 100%, 0 100%, 0 0, `
        + `${left} ${top}, ${right} ${top}, ${right} ${bottom}, ${left} ${bottom}, ${left} ${top})`;
    }
  }

  /* ----- the finest shape the ground holds ----------------------------- */

  /* A sharper preview cannot make the ground finer: an edit is laid on the
     world's cells and the rebuild works on them. A tester drew a 12-sided
     polygon a few cells across and watched its sides vanish, so the
     Sculptor says, in plain words, when what is being drawn is finer than
     this world can hold, and where finer work can be done instead. */

  /** What is about to be made, as a shape on the ground: the corners of a
      polygon being drawn or just filled, or the brush's disc. */
  groundSubject() {
    const gesture = this.gesture;
    if (gesture && ['shape', 'polygon'].includes(gesture.phase)) {
      const brush = !['region', 'realm'].includes(gesture.tool);
      return brush && gesture.points?.length >= 3 ? { kind: 'shape', corners: gesture.points } : null;
    }
    const filled = this._lastFill;
    if (!gesture && filled && filled.tool === this.activeTool
        && (this.pendingEdits.elevation_nudges || []).at(-1) === filled.record) {
      return { kind: 'shape', corners: filled.record.path };
    }
    // A built island is drawn round, not painted: it has no brush width.
    if (!this.isBrushTool() || this.activeTool === 'built-island'
        || ['polygon', 'sided'].includes(this.brushShape())) return null;
    if (gesture && !['paint', 'sizing', 'line', 'press', 'resize'].includes(gesture.phase)) return null;
    const radius = Number(this.prospectiveOperation()?.radius_km ?? this.brushRadiusKm);
    return radius > 0 ? { kind: 'brush', acrossKm: 2 * radius, centre: this.pointerCoordinate } : null;
  }

  /** A polygon on the ground: the width of a disc of its area, how far its
      corners stand out of a smooth outline, and its centre. A
      corner's standing is half its distance from the chord between the
      middles of its two sides: for a regular polygon about R(1 - cos(180°/n)),
      how far a corner reaches past the circle through the side middles, and
      it holds for a polygon stretched by the projection it was drawn on. */
  shapeMeasure(corners, planetKm) {
    const kmPerDegree = Math.PI * planetKm / 180;
    const lat0 = corners.reduce((sum, corner) => sum + Number(corner.lat), 0) / corners.length;
    const lon0 = Number(corners[0].lon);
    const sheet = this.live?.grid?.sheet;
    const across = sheet ? sheet.width_km / 360 : kmPerDegree * Math.cos(lat0 * Math.PI / 180);
    const points = corners.map(corner => ({
      x: (sheet && !sheet.wraps ? Number(corner.lon) - lon0
        : (Number(corner.lon) - lon0 + 540) % 360 - 180) * across,
      y: (Number(corner.lat) - lat0) * kmPerDegree,
    }));
    let area = 0;
    let cx = 0;
    let cy = 0;
    points.forEach((a, k) => {
      const b = points[(k + 1) % points.length];
      const cross = a.x * b.y - b.x * a.y;
      area += cross / 2;
      cx += (a.x + b.x) * cross;
      cy += (a.y + b.y) * cross;
    });
    if (Math.abs(area) > 1e-9) { cx /= 6 * area; cy /= 6 * area; }
    else {
      cx = points.reduce((sum, p) => sum + p.x, 0) / points.length;
      cy = points.reduce((sum, p) => sum + p.y, 0) / points.length;
    }
    const count = points.length;
    const standing = points.map((v, k) => {
      const before = points[(k + count - 1) % count];
      const after = points[(k + 1) % count];
      const m1 = { x: (before.x + v.x) / 2, y: (before.y + v.y) / 2 };
      const m2 = { x: (after.x + v.x) / 2, y: (after.y + v.y) / 2 };
      const chord = Math.hypot(m2.x - m1.x, m2.y - m1.y);
      if (!(chord > 0)) return 0;
      return Math.abs((m2.x - m1.x) * (m1.y - v.y) - (m1.x - v.x) * (m2.y - m1.y)) / chord / 2;
    }).sort((a, b) => a - b);
    return {
      acrossKm: 2 * Math.sqrt(Math.abs(area) / Math.PI),
      // The middle corner: most of the shape's corners stand out this far.
      cornerKm: standing[Math.floor(count / 2)],
      corners: count,
      lat: lat0 + cy / kmPerDegree,
      lon: ((lon0 + cx / across + 540) % 360) - 180,
    };
  }

  /** The plain-words limit for what is about to be made, or null when the
      world's cells hold it. */
  groundLimit() {
    const grid = this.live?.grid;
    const subject = grid ? this.groundSubject() : null;
    if (!subject) return null;
    const cellKm = grid.dlatKm;
    const measure = subject.kind === 'shape'
      ? this.shapeMeasure(subject.corners, grid.radiusKm)
      : { acrossKm: subject.acrossKm, cornerKm: Infinity, lat: subject.centre?.lat, lon: subject.centre?.lon };
    const cells = measure.acrossKm / cellKm;
    const blob = cells < GROUND_MIN_ACROSS_CELLS;
    if (!blob && measure.cornerKm / cellKm >= GROUND_MIN_CORNER_CELLS) return null;
    const size = editorDisplayUnit('distance-km', cellKm, 0);
    const count = cells < 3 ? editorDeviceNumber((Math.round(cells * 10) / 10)) : editorDeviceNumber(Math.round(cells));
    let text;
    if (!blob) {
      text = editorText('This shape is about {cells} map cells across, too few for its {corners} corners; this world’s cells are about {size}, so its sides will round off.', {
        cells: count, corners: measure.corners, size });
    } else if (subject.kind === 'brush') {
      text = editorText('This brush is about {cells} map cells across; this world’s cells are about {size}, so what it paints will come out as a rounded blob.', { cells: count, size });
    } else {
      text = editorText('This shape is about {cells} map cells across; this world’s cells are about {size}, so it will come out as a rounded blob.', { cells: count, size });
    }
    const placed = Number.isFinite(measure.lat) && Number.isFinite(measure.lon);
    return {
      blob, text,
      advice: editorText('For finer work, refine a working map here and sculpt it there.'),
      // A child map a few times the shape's width, never under a county.
      place: placed ? { lat: measure.lat, lon: measure.lon,
        radiusKm: Math.min(5000, Math.max(250, measure.acrossKm * 1.5)) } : null,
    };
  }

  /** The limit line under the gesture hint, with its way to finer ground. */
  renderGroundLimit() {
    const host = document.getElementById('sculpt-ground-limit');
    if (!host) return;
    const limit = this.groundLimit();
    host.hidden = !limit;
    // A brush's spot is where the pointer last was on the map: the panel
    // redrawn while the pointer is over it (reaching for this button, or
    // restoring the Sculptor) kept the line and lost its button.
    this._groundLimitPlace = limit ? limit.place || this._groundLimitPlace || null : null;
    if (!limit) return;
    const text = host.querySelector('.sculpt-ground-limit-text');
    if (text) text.textContent = `${limit.text} ${limit.advice}`;
    const button = document.getElementById('btn-sculpt-refine-here');
    if (button) button.hidden = !this._groundLimitPlace || !editorAppBridge().refineChildMapAt;
  }

  refineChildMapHere() {
    // A brush's spot is where the pointer last was on the map.
    const place = this.groundLimit()?.place || this._groundLimitPlace;
    if (!place) return;
    editorAppBridge().refineChildMapAt?.(place);
  }

  /* "Even a super quick simulation of what it's going to do would be
     better." Climate, rivers and biomes solved coarsely over the pending
     edits (world/quick_look.py), before and after, in a few seconds. */
  async runQuickLook() {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const worldId = this.currentWorldId;
    const host = document.getElementById('sculpt-quick-look-result');
    const button = document.getElementById('btn-sculpt-quick-look');
    if (!worldId || !host) return null;
    const operations = {
      elevation_nudges: this.pendingEdits.elevation_nudges || [],
      region_briefs: this.pendingEdits.region_briefs || [],
    };
    if (!operations.elevation_nudges.length && !operations.region_briefs.length) {
      host.innerHTML = `<p class="side-note">${editorEscapeHtml(editorText('Paint or place an edit first; a quick look compares the world with and without your pending edits.'))}</p>`;
      return null;
    }
    const sequence = (this._quickLookSequence || 0) + 1;
    this._quickLookSequence = sequence;
    try {
      const { response, data } = await editorTrackWork(async () => {
        const lifecycle = this._lifecycleEpoch;
        if (this._disposed) return;
        const answer = await this.request(
          `/api/worlds/${encodeURIComponent(worldId)}/sculpt-quick-look`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ active_revision: this.currentRevision(), ...operations }),
          });
        if (!this.isCurrent(lifecycle)) return;
        return { response: answer, data: await answer.json() };
      }, {
        control: button, working: editorText('Solving climate, rivers and biomes…'), region: host,
        notice: { title: editorText('Still solving the quick look'),
          detail: editorText('Climate, rivers and biomes are solved coarsely twice, with and without your pending edits.') },
      });
      if (!this.isCurrent(lifecycle)) return;
      if (!response.ok) throw new Error(data.error || editorText('The quick look failed'));
      if (sequence !== this._quickLookSequence || worldId !== this.currentWorldId) return null;
      this._quickLook = data;
      this.renderQuickLook(data);
      return data;
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      if (sequence === this._quickLookSequence) {
        host.innerHTML = `<p class="side-note">${editorEscapeHtml(editorText('Quick look unavailable: {error}', { error: error.message }))}</p>`;
      }
      return null;
    } finally {
      if (this.isCurrent(lifecycle)) {
        if (button && sequence === this._quickLookSequence) {
          button.disabled = false;
          button.textContent = editorText('Run the quick look again');
        }
      }
    }
  }

  renderQuickLook(data) {
    const host = document.getElementById('sculpt-quick-look-result');
    if (!host || !data) return;
    const changes = data.changes || {};
    const km2 = value => editorText('{count} thousand km²',
      { count: editorDeviceNumber(Math.round(Math.abs(value) / 1000)) });
    const lines = [];
    if (changes.land_km2_change) {
      const area = km2(changes.land_km2_change);
      lines.push(changes.land_km2_change > 0 ? editorText('Land gained: {area}', { area })
        : editorText('Land lost: {area}', { area }));
    }
    if (changes.drier_km2) lines.push(editorText('Drier by 60 mm a year or more: {area}', { area: km2(changes.drier_km2) }));
    if (changes.wetter_km2) lines.push(editorText('Wetter by 60 mm a year or more: {area}', { area: km2(changes.wetter_km2) }));
    const rivers = changes.river_cells || {};
    if (rivers.before !== rivers.after) {
      lines.push(editorText('River cells: {before} → {after}', { before: rivers.before, after: rivers.after }));
    }
    // Biome names are catalog messages (world/biomes.py BIOMES).
    (changes.biomes || []).slice(0, 5).forEach(row => {
      const sign = Math.round(Math.abs(row.change_km2) / 1000) ? (row.change_km2 > 0 ? '+' : '−') : '';
      lines.push(`${editorText(String(row.biome))}: ${sign}${km2(row.change_km2)}`);
    });
    const side = this._quickLookSide || 'after';
    const statement = globalThis.AtlasInterfaceLanguage?.say(data.i18n?.statement, data.statement) ?? data.statement;
    host.innerHTML = `
      <div class="sculpt-quick-look-switch" role="group" aria-label="${editorEscapeHtml(editorText('Which world the quick look shows'))}">
        <button type="button" class="pill-btn" data-quick-look-side="before" aria-pressed="${side === 'before'}">${editorEscapeHtml(editorText('Now'))}</button>
        <button type="button" class="pill-btn" data-quick-look-side="after" aria-pressed="${side === 'after'}">${editorEscapeHtml(editorText('With your edits'))}</button>
      </div>
      <img class="sculpt-quick-look-map" alt="${editorEscapeHtml(side === 'after' ? editorText('Biomes and rivers, with the pending edits') : editorText('Biomes and rivers, without the pending edits'))}"
           src="${side === 'after' ? data.after : data.before}" width="${data.width}" height="${data.height}">
      <ul class="sculpt-quick-look-changes">${lines.length
        ? lines.map(line => `<li>${editorEscapeHtml(line)}</li>`).join('')
        : `<li>${editorEscapeHtml(editorText('No visible change to rain, rivers or biomes at this scale.'))}</li>`}</ul>
      <small class="side-note">${editorEscapeHtml(statement || '')} (${data.seconds}s)</small>`;
  }

  showQuickLookSide(side) {
    this._quickLookSide = side === 'before' ? 'before' : 'after';
    this.renderQuickLook(this._quickLook);
  }

  setLiveView(view) {
    this.liveView = ['terrain', 'change', 'off'].includes(view) ? view : 'terrain';
    this.live?.setView(this.liveView === 'off' ? 'terrain' : this.liveView);
    document.querySelectorAll('[data-sculpt-view]').forEach(button => {
      button.setAttribute('aria-pressed',
        String(button.dataset.sculptView === this.liveView));
    });
    this.syncLiveCompare();
    this.layoutLive();
    this.renderPreviewSummary();
    this.flashFeedback(({
      terrain: editorText('Showing the live terrain'), change: editorText('Showing where the ground changes'),
      off: editorText('Showing the map; brush outlines stay'),
    })[this.liveView]);
  }

  /* The numbers under the panel follow a stroke at most every 120 ms: they
     sweep the whole grid, and the brush must not wait for them. */
  schedulePaintSummary() {
    if (this._paintSummaryTimer) return;
    this._paintSummaryTimer = this.later(() => {
      this._paintSummaryTimer = null;
      this.renderPreviewSummary();
      this.updateToolControls();
    }, 120);
  }

  /* ----- the brush on the map ------------------------------------------ */

  scheduleBrushCursor() {
    if (this._cursorFrame) return;
    this._cursorFrame = this.nextFrame(() => {
      this._cursorFrame = 0;
      this.renderBrushCursor();
    });
  }

  renderBrushCursor() {
    const svg = document.getElementById('sculpt-brush-cursor');
    if (!svg) return;
    const preview = window.AtlasSculptPreview;
    const planet = this.live?.grid?.radiusKm || this.currentPlanetRadiusKm();
    const centre = this.gesture?.phase === 'resize'
      ? this.gesture.anchor : this.pointerCoordinate;
    const show = this.isBrushTool() && centre && planet && !this.spaceHeld
      && document.getElementById('editor-toolbar')?.open && preview;
    const plate = show ? this.plateRect() : null;
    if (!plate) {
      // Asked on every frame of a zoom with no brush in hand: a class that
      // is already there, or an empty ring emptied again, is not rewritten.
      svg.classList.toggle('hidden', true);
      if (svg.firstChild) svg.innerHTML = '';
      return;
    }
    this.fitOverlay(svg, plate);
    svg.setAttribute('viewBox', `0 0 ${plate.width.toFixed(3)} ${plate.height.toFixed(3)}`);
    const tool = this.effectiveBrushTool();
    const kind = preview.toolProfile(tool).stroke || 'raise';
    const ring = { lat: centre.lat, lon: centre.lon, radius_km: this.brushRadiusKm };
    const outer = preview.footprintSegments(ring, planet, 1);
    const hardRadius = this.brushRadiusKm * Math.min(0.95, this.brushHardness * 0.95);
    const inner = hardRadius > this.brushRadiusKm * 0.03
      ? preview.footprintSegments({ ...ring, radius_km: hardRadius }, planet, 1) : [];
    const local = { left: 0, top: 0, width: plate.width, height: plate.height };
    const point = window.AtlasMapGeometry.latLonToPoint(local, centre.lat, centre.lon);
    const label = this.gesture?.phase === 'resize'
      ? editorDisplayUnit('distance-km', this.brushRadiusKm, 0)
      : (tool !== this.activeTool ? editorText(preview.toolProfile(tool).name) : '');
    const escaped = String(label).replace(/&/g, '&amp;').replace(/</g, '&lt;');
    // The mirror's half: a dashed ring where the reflected stroke lands.
    const twin = this.mirrorPoint(centre);
    const ghost = twin ? this.pathMarkup(preview.footprintSegments(
      { ...ring, lat: twin.lat, lon: twin.lon }, planet, 1), plate, 'sculpt-brush-ring is-mirror') : '';
    svg.innerHTML = `<g class="sculpt-brush is-${kind}">`
      + ghost
      + this.pathMarkup(outer, plate, 'sculpt-brush-ring')
      + this.pathMarkup(inner, plate, 'sculpt-brush-core')
      + this.pointMark(point, '<circle class="sculpt-brush-dot" r="1.6"></circle>'
        + (label ? `<text class="sculpt-gesture-readout" x="12" y="-12">${escaped}</text>` : ''))
      + '</g>';
    svg.classList.remove('hidden');
  }

  storageKey(worldId = this.currentWorldId) {
    return worldId ? `fantasymap.pendingEdits.${worldId}` : null;
  }

  activateWorld(worldId) {
    if (this.currentWorldId === worldId) return;
    this._heightPickPress = null;
    this.clearCumulativePreview();
    if (this.gesture) this.endGesture();
    this.live?.unload();
    this.regionTerrain.clear();
    this.strokeMeasures.clear();
    this.currentWorldId = worldId || null;
    this._riverLanding = null;
    this._navigable = null;
    this._navigableWorld = null;
    this.lakeSurvey = null;
    this.drawnRealms = [];
    this.realmAwaitingCapital = null;
    this.loadDrawnRealms();
    window.AtlasRebuildDrafts?.worldChanged();
    this.pendingEdits = {
      elevation_nudges: [], feature_removals: [], custom_pois: [],
          region_briefs: [],
    };
    this.history = [];
    this.redoStack = [];
    this.guidedRepair = null;
    this.pointerCoordinate = null;
    this.selectedOperationIndex = null;
    this.hoverOperationIndex = null;
    this.featureCandidates = [];
    this.selectedFeature = null;
    this.featureSelectionCell = null;
    this.featureSelectionGrid = null;
    this.selectedFeatureOverlay = null;
    this.featureActionId = null;
    this._featureSelectionSequence += 1;
    this._featureTerrainSequence += 1;
    this._featureClassSequence += 1;
    this._featureCivilizationSequence += 1;
    this.featureTerrainPending = false;
    this.featureClassPending = false;
    this.featureCivilizationPending = false;
    this.relocatingFeature = null;
    this.featureActionId = null;
    this.featurePreviewOverlays.clear();
    this.landmarkHover = null;
    this.markerDrag = null;
    this.dragSelection = null;
    this.appliedEdits = [];
    this.appliedBaseline = [];
    this.appliedOverrideTemplate = {};
    this.appliedRevision = 'legacy';
    this.selectedAppliedEditId = null;
    this._savedAppliedDraft = null;
    this._savedAppliedRevision = null;
    this._savedHistoryRevision = null;
    this._appliedLoaded = false;
    this.previewMode = 'result';
    const key = this.storageKey();
    if (key) {
      try {
        const saved = JSON.parse(localStorage.getItem(key) || '{}');
        this.pendingEdits = Object.assign(this.pendingEdits, saved.pendingEdits || {});
        this.history = Array.isArray(saved.history) ? saved.history : [];
        this.redoStack = Array.isArray(saved.redoStack) ? saved.redoStack : [];
        this._savedAppliedDraft = Array.isArray(saved.appliedDraft)
          ? saved.appliedDraft : null;
        this._savedAppliedRevision = saved.appliedRevision == null
          ? null : String(saved.appliedRevision);
        this._savedHistoryRevision = saved.historyRevision == null
          ? this._savedAppliedRevision : String(saved.historyRevision);
        for (const bucket of [
          'elevation_nudges', 'feature_removals', 'custom_pois']) {
          this.pendingEdits[bucket] = (this.pendingEdits[bucket] || []).map(
            operation => window.AtlasSculptPreview?.prepareOperation(
              bucket, operation) || operation);
        }
        const prepare = (bucket, value) => window.AtlasSculptPreview?.prepareOperation(
          bucket, value) || value;
        const restoreHistoryRecord = operation => {
          if (operation?.type === 'applied-change'
              || operation?.type === 'pending-toggle') return operation;
          // A reshaped or moved edit keeps both its shapes, and a mirrored
          // stroke both its halves, across a reload: read as a plain add,
          // its undo took the last edit off the list instead.
          if (operation?.type === 'pending-replace') {
            return { ...operation, before: prepare(operation.bucket, operation.before),
              after: prepare(operation.bucket, operation.after) };
          }
          if (operation?.type === 'pending-group') {
            const part = group => ({ ...group,
              values: (group.values || []).map(value => prepare(group.bucket, value)) });
            return { ...part(operation), ...(operation.also ? { also: part(operation.also) } : {}) };
          }
          return {
            ...operation,
            type: operation?.type === 'pending-remove'
              ? 'pending-remove' : 'pending-add',
            value: window.AtlasSculptPreview?.prepareOperation(
              operation.bucket, operation.value) || operation.value,
          };
        };
        this.history = this.history.map(restoreHistoryRecord);
        this.redoStack = this.redoStack.map(restoreHistoryRecord);
      } catch (_) {
        localStorage.removeItem(key);
      }
    }
    this.updateEditsBadge();
    this.renderFeatureSelection();
    this.updateToolControls();
    this.loadAppliedEdits();
    this.hydrateRegionTerrain();
    if (document.getElementById('editor-toolbar')?.open) this.ensureLive();
  }

  /* `options.prefer` is a drawn marker (sculpt-landmarks.js): the feature it
     names is chosen among the candidates, and a second click on it keeps it
     selected rather than clearing it. Answers the selected feature. */
  async selectFeatureAt(lat, lon, options = {}) {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    if (!this.currentWorldId) return null;
    const clickedCell = window.AtlasMapGeometry?.latLonToGridCell(
      lat, lon, this.featureSelectionGrid?.width,
      this.featureSelectionGrid?.height);
    if (!options.prefer && this.selectedFeature && clickedCell && this.featureSelectionCell
        && clickedCell.row === this.featureSelectionCell.row
        && clickedCell.column === this.featureSelectionCell.column) {
      this.clearFeatureSelection();
      return null;
    }
    this.workspace?.showSettings?.();
    // A selection the author makes is theirs (stageLandmarkMove claims its
    // own again once the move is staged).
    this.dragSelection = null;
    const worldId = this.currentWorldId;
    const sequence = ++this._featureSelectionSequence;
    this.selectedFeatureOverlay = null;
    this.featureActionId = null;
    this.syncPreviewOverlay();
    const panel = document.getElementById('feature-selection-panel');
    const name = document.getElementById('feature-selection-name');
    const detail = document.getElementById('feature-selection-detail');
    if (panel) panel.hidden = false;
    if (name) name.textContent = editorText('Reading saved world…');
    if (detail) detail.textContent = editorPlaceWords(lat, lon, 2);
    try {
      const reach = this.pickReachKm();
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/cell?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}${
          reach ? `&pick_km=${encodeURIComponent(reach.toFixed(1))}` : ''}`);
      if (!this.isCurrent(lifecycle)) return;
      const data = await response.json();
      if (!this.isCurrent(lifecycle)) return;
      if (sequence !== this._featureSelectionSequence
          || worldId !== this.currentWorldId) return null;
      if (!response.ok) throw new Error(data.error || editorText('feature query failed'));
      const coordinates = data.coordinates || {};
      const width = Number(coordinates.grid_width);
      const height = Number(coordinates.grid_height);
      const row = Number(coordinates.row);
      const column = Number(coordinates.column);
      this.featureSelectionGrid = (
        Number.isInteger(width) && width > 0
        && Number.isInteger(height) && height > 0)
        ? { width, height } : null;
      this.featureSelectionCell = (
        Number.isInteger(row) && Number.isInteger(column))
        ? { row, column } : null;
      this.featureCandidates = Array.isArray(data.editable_features)
        ? data.editable_features : [];
      this.selectedFeature = (options.prefer && window.AtlasSculptLandmarks
        ? window.AtlasSculptLandmarks.matchCandidate(
          options.prefer, this.featureCandidates)
        : this.featureCandidates[0]) || null;
      this.renderFeatureSelection();
      this.updateToolControls();
      this.refreshImmediatePreview();
      this.loadFeatureHighlight();
      if (!this.selectedFeature) {
        this.flashProblem(editorText('No editable feature was found at that location'));
      }
      return this.selectedFeature;
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      if (sequence !== this._featureSelectionSequence
          || worldId !== this.currentWorldId) return null;
      this.featureCandidates = [];
      this.selectedFeature = null;
      this.featureSelectionCell = null;
      this.featureSelectionGrid = null;
      this.selectedFeatureOverlay = null;
      this.featureActionId = null;
      this._featureSelectionSequence += 1;
      this.syncPreviewOverlay();
      this.updateToolControls();
      if (name) name.textContent = editorText('Selection unavailable');
      if (detail) detail.textContent = error.message;
      return null;
    }
  }

  /* How far a Select click reaches on the ground: what the pointer covers
     on screen at this zoom. A town's marker spans several saved cells, and a
     click on it landed in a neighbour as often as in the town's own cell, so
     the town was not offered (a tester: "I select exactly where a town is
     and it does not bring it up"). The server offers every settlement
     within this reach, nearest first. */
  pickReachKm() {
    const img = document.getElementById('active-map-img');
    const rect = img && window.AtlasMapGeometry?.geoRectForImage?.(
      img, editorAppBridge().currentGeoFrame?.() || null);
    if (!rect || !(rect.width > 0)) return null;
    const frame = editorAppBridge().currentGeoFrame?.() || null;
    const raw = frame ? Number(frame.x1) - Number(frame.x0) : 1;
    const span = Number.isFinite(raw) && raw > 0 && raw <= 1 ? raw : 1;
    const worldPx = rect.width / span;
    const circumference = 2 * Math.PI * (this.currentPlanetRadiusKm() || 6371);
    return Math.min(600, Math.max(5, SELECT_REACH_PX * circumference / worldPx));
  }

  chooseFeature(featureId) {
    this.dragSelection = null;
    this.relocatingFeature = null;
    this.selectedFeature = this.featureCandidates.find(
      feature => String(feature.id) === featureId) || null;
    this.featureActionId = null;
    this.renderFeatureSelection();
    this.updateToolControls();
    this.refreshImmediatePreview();
    this.loadFeatureHighlight();
  }

  async loadFeatureHighlight() {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const feature = this.selectedFeature;
    const worldId = this.currentWorldId;
    const sequence = ++this._featureSelectionSequence;
    this.selectedFeatureOverlay = null;
    this.syncPreviewOverlay();
    if (!feature?.id || !worldId) return;
    try {
      // Asked for in degrees, like every editing overlay, and drawn on the
      // sheet's projection and turn in the browser (overlay-projection.js).
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/feature-selection?feature_id=${encodeURIComponent(feature.id)}`);
      if (!this.isCurrent(lifecycle)) return;
      const data = await response.json();
      if (!this.isCurrent(lifecycle)) return;
      if (!response.ok) throw new Error(data.error || editorText('feature highlight failed'));
      if (sequence !== this._featureSelectionSequence
          || worldId !== this.currentWorldId
          || feature.id !== this.selectedFeature?.id) return;
      this.selectedFeatureOverlay = data.overlay || null;
      this.syncPreviewOverlay();
    } catch (_) {
      if (!this.isCurrent(lifecycle)) return;
      if (sequence === this._featureSelectionSequence) {
        this.selectedFeatureOverlay = null;
        this.syncPreviewOverlay();
      }
    }
  }

  clearFeatureSelection() {
    this.dragSelection = null;
    this.featureCandidates = [];
    this.selectedFeature = null;
    this.featureSelectionCell = null;
    this.featureSelectionGrid = null;
    this.selectedFeatureOverlay = null;
    this.featureActionId = null;
    this.relocatingFeature = null;
    this._featureSelectionSequence += 1;
    this._featureCivilizationSequence += 1;
    this.featureCivilizationPending = false;
    this.renderFeatureSelection();
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  /* A redraw keeps the author's place in the panel: picking among the
     features at a spot by keyboard redraws the choices under the key. */
  renderFeatureSelection() {
    if (this.featurePanel) this.featurePanel.keepFocus(() => this.drawFeatureSelection());
    else this.drawFeatureSelection();
  }

  drawFeatureSelection() {
    const panel = document.getElementById('feature-selection-panel');
    const name = document.getElementById('feature-selection-name');
    const detail = document.getElementById('feature-selection-detail');
    const choices = document.getElementById('feature-selection-choices');
    const action = document.getElementById('feature-selection-remove');
    const clearRealms = document.getElementById('feature-selection-clear-realms');
    const reshape = document.getElementById('feature-selection-reshape-actions');
    const biomeActions = document.getElementById('feature-selection-biome-actions');
    const boundaryLabel = document.getElementById('feature-selection-boundary-label');
    const routeActions = document.getElementById('feature-selection-route-actions');
    const civilizationActions = document.getElementById(
      'feature-selection-civilization-actions');
    const namingActions = document.getElementById(
      'feature-selection-naming-actions');
    const reshapeButtons = [...document.querySelectorAll(
      '#feature-selection-reshape-actions button')];
    const biomeButtons = [...document.querySelectorAll(
      '#feature-selection-biome-actions button')];
    const civilizationButtons = [...document.querySelectorAll(
      '#feature-selection-civilization-actions button')];
    const routeButtons = [...document.querySelectorAll(
      '#feature-selection-route-actions button')];
    const next = document.getElementById('feature-selection-next');
    if (!panel || !name || !detail || !choices) return;
    const stagedClassOperation = (this.pendingEdits.feature_removals || []).find(
      operation => operation.feature_id === this.selectedFeature?.id
        && (['expand', 'shrink'].includes(operation.action)
          || (operation.domain === 'fantasy'
            && operation.feature_type === 'magical_region')));
    const stagedCivilizationOperation = (
      this.pendingEdits.feature_removals || []).find(
      operation => operation.feature_id === this.selectedFeature?.id
        && operation.domain === 'civilization');
    const stagedRouteOperation = (this.pendingEdits.feature_removals || []).find(
      operation => operation.feature_id === this.selectedFeature?.id
        && operation.domain === 'settlement'
        && ROUTE_TYPES.includes(operation.feature_type));
    const stagedKeptValley = (this.pendingEdits.elevation_nudges || []).find(
      operation => operation.source_feature_id === this.selectedFeature?.id
        && operation.mode === 'protect');
    const stagedPreviewOperation = stagedClassOperation
      || stagedCivilizationOperation || stagedRouteOperation || stagedKeptValley;
    this.featureActionId = stagedPreviewOperation?.id ?? null;
    panel.hidden = !this.selectedFeature && !this.featureCandidates.length;
    if (!this.selectedFeature) {
      name.textContent = editorText('Choose a feature');
      detail.textContent = editorText('Click the map to inspect editable targets.');
      choices.replaceChildren();
      if (action) action.hidden = true;
      if (clearRealms) clearRealms.hidden = true;
      if (reshape) reshape.hidden = true;
      if (biomeActions) biomeActions.hidden = true;
      if (routeActions) routeActions.hidden = true;
      if (civilizationActions) civilizationActions.hidden = true;
      const keepActions = document.getElementById('feature-selection-keep-actions');
      if (keepActions) keepActions.hidden = true;
      const playersActions = document.getElementById('feature-selection-players-actions');
      if (playersActions) playersActions.hidden = true;
      const natureActions = document.getElementById('feature-selection-nature-actions');
      if (natureActions) natureActions.hidden = true;
      if (namingActions) namingActions.hidden = true;
      if (next) next.textContent = '';
      return;
    }
    // The cell route's names and details in the reader's language
    // (world/cell_inspector.py); the recorded edit keeps their English.
    name.textContent = editorSaid(this.selectedFeature, 'name') || editorText('Selected feature');
    detail.textContent = `${editorSaid(this.selectedFeature, 'detail') || this.selectedFeature.type || ''} · ${this.selectedFeature.domain || editorText('world')}`;
    choices.replaceChildren(...this.featureCandidates.map(feature => {
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.featureTarget = String(feature.id || '');
      button.dataset.focusKey = `feature:${feature.id || ''}`;
      button.className = 'feature-selection-choice';
      button.classList.toggle(
        'is-selected', feature.id === this.selectedFeature.id);
      button.setAttribute(
        'aria-pressed', String(feature.id === this.selectedFeature.id));
      button.textContent = editorSaid(feature, 'name') || feature.type || editorText('Feature');
      button.title = editorSaid(feature, 'detail');
      return button;
    }));
    const canRemove = (this.selectedFeature.actions || []).includes('remove');
    const canReshape = (this.selectedFeature.actions || []).includes('reshape');
    const canReshapeBiome = canReshape
      && ((this.selectedFeature.domain === 'ecology'
           && this.selectedFeature.type === 'biome')
        || (this.selectedFeature.domain === 'settlement'
            && this.selectedFeature.type === 'realm')
        || (this.selectedFeature.domain === 'fantasy'
            && this.selectedFeature.type === 'magical_region'));
    const canReshapeRoute = canReshape
      && this.selectedFeature.domain === 'settlement'
      && ROUTE_TYPES.includes(this.selectedFeature.type);
    const canReshapeSettlement = canReshape
      && this.selectedFeature.domain === 'civilization'
      && this.selectedFeature.type === 'settlement';
    const canRename = (this.selectedFeature.actions || []).includes('rename')
      && Boolean(this.selectedFeature.name_entity_id);
    const canReshapeElevation = canReshape
      && ['terrain', 'hydrology'].includes(this.selectedFeature.domain);
    const stagedRemoval = (this.pendingEdits.feature_removals || []).some(
      operation => operation.feature_id === this.selectedFeature.id)
      || ((['story_pin', 'built_island'].includes(this.selectedFeature.type) || this.selectedFeature.drawn)
        && !this.appliedEdits.some(operation =>
          String(operation.id) === String(this.selectedFeature.applied_edit_id || '')));
    const stagedTerrain = (this.pendingEdits.elevation_nudges || []).some(
      operation => operation.source_feature_id === this.selectedFeature.id);
    const staged = stagedRemoval || stagedTerrain;
    if (action) {
      action.hidden = !canRemove;
      action.disabled = staged || this.featureTerrainPending
        || this.featureClassPending || this.featureCivilizationPending
        || Boolean(this.relocatingFeature);
      action.textContent = staged ? editorText('Change staged') : (
        this.selectedFeature.type === 'biome'
          ? editorText('Replace with surrounding biome')
          : this.selectedFeature.type === 'island'
            ? editorText('Remove island')
            : ['mountains', 'hills'].includes(this.selectedFeature.type)
              ? editorText('Flatten {name}', { name: this.selectedFeature.name })
              : editorText('Remove {name}', { name: this.selectedFeature.name }));
    }
    if (clearRealms) {
      const realms = window.AtlasEditorBridge?.realms?.current?.();
      clearRealms.hidden = this.selectedFeature.type !== 'realm' || !realms;
      clearRealms.disabled = !realms || Boolean(realms.rebuilding)
        || realms.realm_source === 'authored';
      clearRealms.textContent = realms?.realm_source === 'authored'
        ? editorText('Generated realms are cleared') : editorText('Remove all generated realms');
    }
    if (reshape) reshape.hidden = !canReshapeElevation;
    if (biomeActions) biomeActions.hidden = !canReshapeBiome;
    if (boundaryLabel) boundaryLabel.textContent =
      this.selectedFeature.type === 'realm'
        ? editorText('Move realm frontier one band')
        : this.selectedFeature.type === 'magical_region'
          ? editorText('Resize magical footprint one band')
          : editorText('Reshape classification boundary');
    if (routeActions) {
      routeActions.hidden = !canReshapeRoute;
      const heading = routeActions.querySelector(':scope > span');
      if (heading) heading.textContent = this.selectedFeature.drawn
        ? ({ 'sea lane': editorText('Reshape the sea lane you drew'),
          railway: editorText('Reshape the railway you drew'),
          wall: editorText('Reshape the wall you drew') })[routeNoun(this.selectedFeature.type)]
          || editorText('Reshape the road you drew')
        : editorText('Re-solve generated route');
    }
    if (civilizationActions) {
      civilizationActions.hidden = !canReshapeSettlement;
    }
    const keepActions = document.getElementById('feature-selection-keep-actions');
    const keepButton = document.getElementById('feature-selection-keep');
    const canKeep = keepableFeature(this.selectedFeature);
    if (keepActions) {
      keepActions.hidden = !canKeep;
      const keepNote = keepActions.querySelector("span");
      if (keepNote) keepNote.textContent = this.selectedFeature.type === 'lake'
        ? editorText('Basin heights kept; water supply still rebuilds') : editorText('Through every rebuild');
    }
    if (keepButton) {
      keepButton.disabled = staged || this.featureCivilizationPending
        || Boolean(this.relocatingFeature);
      keepButton.textContent = staged ? editorText('Change staged') : keepButtonText(this.selectedFeature);
    }
    // A story pin's Players box is saved at once: it changes what players
    // are shown, never the world, so it waits for no rebuild.
    const playersActions = document.getElementById('feature-selection-players-actions');
    const playersBox = document.getElementById('feature-selection-players');
    const storyPin = this.selectedFeature.type === 'story_pin' && !stagedRemoval
      ? this.appliedEdits.find(operation =>
        String(operation.id) === String(this.selectedFeature.applied_edit_id || ''))
      : null;
    if (playersActions) playersActions.hidden = !storyPin;
    if (playersBox) {
      // While a save is on its way the box shows what was asked for.
      const pending = this.storyPinPlayersPending;
      playersBox.checked = pending ? pending.shown : Boolean(storyPin?.show_players);
      playersBox.disabled = Boolean(pending);
    }
    // Landmark or place of magic, as the draft has it: a change waits for
    // Apply like any change to an applied edit.
    const natureActions = document.getElementById('feature-selection-nature-actions');
    if (natureActions) natureActions.hidden = !storyPin;
    const magicChoice = document.getElementById('feature-selection-magic');
    const landmarkChoice = document.getElementById('feature-selection-landmark');
    if (magicChoice) magicChoice.checked = Boolean(storyPin?.magical);
    if (landmarkChoice) landmarkChoice.checked = Boolean(storyPin) && !storyPin.magical;
    const savedPin = storyPin && this.appliedBaseline.find(
      operation => String(operation.id) === String(storyPin.id));
    const natureStaged = Boolean(storyPin)
      && Boolean(savedPin?.magical) !== Boolean(storyPin.magical);
    if (namingActions) namingActions.hidden = !canRename;
    reshapeButtons.forEach(button => {
      button.disabled = staged || this.featureTerrainPending
        || this.featureClassPending || this.featureCivilizationPending;
      if (this.selectedFeature.type === 'river') {
        button.textContent = button.id.endsWith('raise') ? editorText('Raise bed')
          : button.id.endsWith('lower') ? editorText('Deepen course') : editorText('Smooth valley');
      } else if (this.selectedFeature.type === 'lake') {
        button.textContent = button.id.endsWith('raise') ? editorText('Raise basin')
          : button.id.endsWith('lower') ? editorText('Deepen basin') : editorText('Smooth basin');
      } else {
        button.textContent = button.id.endsWith('raise') ? editorText('Raise')
          : button.id.endsWith('lower') ? editorText('Lower') : editorText('Smooth');
      }
    });
    biomeButtons.forEach(button => {
      button.disabled = staged || this.featureTerrainPending
        || this.featureClassPending || this.featureCivilizationPending;
    });
    routeButtons.forEach(button => {
      button.disabled = staged || this.featureTerrainPending
        || this.featureClassPending || this.featureCivilizationPending;
      // A road the author drew is reshaped by drawing it again.
      // The label names its message, so a later language change says it too.
      if (button.id === 'feature-selection-reroute') {
        const words = this.selectedFeature.type === 'wall' ? 'Redraw with the Wall tool'
          : this.selectedFeature.drawn ? 'Redraw with the Road tool' : 'Reroute around here';
        button.dataset.i18n = words;
        button.dataset.tip = this.selectedFeature.drawn
          ? 'Draw replacement points on the map and apply the new line when ready.'
          : 'Preview a new path around the selected part of this generated route.';
        button.textContent = editorText(words);
      }
    });
    civilizationButtons.forEach(button => {
      button.disabled = staged || this.featureCivilizationPending;
      button.dataset.i18n = this.relocatingFeature ? 'Cancel move' : 'Choose new location';
      button.dataset.tip = this.relocatingFeature
        ? 'Stop choosing a new site and leave this settlement where it is.'
        : 'Choose the new settlement location on land';
      button.textContent = this.relocatingFeature
        ? editorText('Cancel move') : editorText('Choose new location');
    });
    const renameButton = document.getElementById('feature-selection-rename');
    if (renameButton) {
      renameButton.disabled = !canRename || this.featureCivilizationPending;
    }
    if ((this.featureTerrainPending || this.featureClassPending
         || this.featureCivilizationPending) && next) {
      next.textContent = this.featureCivilizationPending
        ? editorText('Checking the new settlement location…')
        : this.featureClassPending
        ? editorText('Preparing the exact generated-feature boundary preview…')
        : editorText('Preparing the exact selected terrain footprint…');
      return;
    }
    if (next) {
      if (staged) {
        const classValues = { action: stagedClassOperation?.feature_action_label,
          count: stagedClassOperation?.feature_changed_cells || 0 };
        next.textContent = stagedCivilizationOperation?.action === 'move'
          ? editorText('The old location is coral and the new location is green. Roads, realms, names, lore and maps rebuild only after {review}.', { review: editorText('Review & re-simulate') })
          : stagedRouteOperation?.action === 'reroute'
          ? editorText('The coral area is a {radius} km avoid zone for this route only. Apply re-solves the same endpoints by least travel cost; no freehand replacement is implied.',
            { radius: stagedRouteOperation.avoid_radius_km || 180 })
          : stagedClassOperation
          ? (stagedClassOperation.action === 'expand'
            ? editorText('{action}: {count} changed cells are highlighted green. Nothing changes until {review}.', { ...classValues, review: editorText('Review & re-simulate') })
            : editorText('{action}: {count} changed cells are highlighted coral. Nothing changes until {review}.', { ...classValues, review: editorText('Review & re-simulate') }))
          : editorText('This change is pending. Nothing changes until {review}.', { review: editorText('Review & re-simulate') });
      } else if (this.relocatingFeature && canReshapeSettlement) {
        next.textContent = editorText('Click the destination on the map. It must be land and cannot already contain another settlement.');
      } else if (natureStaged) {
        next.textContent = editorText('This change is pending. Nothing changes until {review}.', { review: editorText('Review & re-simulate') });
      } else if (this.selectedFeature.type === 'story_pin') {
        next.textContent = editorText('Remove marks this story pin for removal, as the Applied edits list does; it goes, with its place of power and lore, on {review}.', { review: editorText('Review & re-simulate') });
      } else if (this.selectedFeature.type === 'pass') {
        next.textContent = editorText('A held pass is where a road crosses a range, so it follows them: reroute the road or reshape the range to move it.');
      } else if (this.selectedFeature.type === 'settlement') {
        next.textContent = editorText('Remove deletes this generated settlement. Move chooses a new land cell before roads and realms are rebuilt; terrain and climate stay unchanged.');
      } else if (this.selectedFeature.type === 'lake' && canRemove) {
        next.textContent = canReshape
          ? editorText('Remove suppresses the solved lake without changing terrain. Raise, deepen, or smooth instead changes the basin before hydrology rebuilds its shoreline.')
          : editorText('Removes the solved standing water; the basin terrain remains for later reshaping.');
      } else if (this.selectedFeature.type === 'river' && canRemove) {
        next.textContent = canReshape
          ? editorText('Remove excludes the current network. Deepening reinforces its terrain; raising encourages hydrology to reroute it, without guaranteeing a replacement line.')
          : editorText('Excludes this connected channel network before downstream maps and world systems rebuild.');
      } else if (this.selectedFeature.type === 'biome' && canRemove) {
        next.textContent = canReshapeBiome
          ? editorText('Expand or shrink this classification by one cell band, or replace the whole connected patch. Terrain and climate stay unchanged.')
          : editorText('Reclassifies this connected patch as its dominant neighbouring land biome.');
      } else if (this.selectedFeature.type === 'realm') {
        next.textContent = editorText('Expand or shrink this realm by one border band, or remove it: its capital and towns stay as places, its ground goes to the neighbours that reach it or becomes wilderness. Terrain stays as it is; the rebuild starts at the peoples.');
      } else if (this.selectedFeature.type === 'magical_region'
                 && !(this.selectedFeature.actions || []).includes('reshape')) {
        next.textContent = editorText('This place of power no longer has a generated footprint to reshape; Rename still changes its name everywhere.');
      } else if (this.selectedFeature.type === 'magical_region') {
        next.textContent = editorText('Remove clears this whole generated magical footprint. Expand or shrink moves its boundary one band; leylines, routes, names, lore and maps rebuild on {review}.', { review: editorText('Review & re-simulate') });
      } else if (this.selectedFeature.drawn) {
        const noun = routeNoun(this.selectedFeature.type);
        next.textContent = noun === 'wall'
          ? editorText('A wall you drew is author canon. Remove takes it off on the next Apply; Redraw takes it off and lets you draw it again, or rename it, with the Wall tool. Only the peoples are rebuilt.')
          : noun === 'sea lane'
          ? editorText('A sea lane you drew, or one your drawing or imported map brought, is author canon. Remove takes it off on the next Apply; Redraw takes it off and lets you draw it again with the Road tool. Only the peoples are rebuilt.')
          : noun === 'railway'
          ? editorText('A railway you drew, or one your drawing or imported map brought, is author canon. Remove takes it off on the next Apply; Redraw takes it off and lets you draw it again with the Road tool. Only the peoples are rebuilt.')
          : editorText('A road you drew, or one your drawing or imported map brought, is author canon. Remove takes it off on the next Apply; Redraw takes it off and lets you draw it again with the Road tool. Only the peoples are rebuilt.');
      } else if (canReshapeRoute) {
        next.textContent = editorText('Remove excludes this endpoint pair. Reroute makes the coral avoid zone expensive and lets least-cost pathfinding find another course; it does not draw a freehand line.');
      } else if (this.selectedFeature.type === 'island') {
        next.textContent = editorText('Raise, lower, smooth, or sink this exact connected landmass. The terrain preview appears before re-simulation.');
      } else if (canReshape) {
        next.textContent = editorText('Raise, lower, or smooth this exact natural-region footprint. Flatten is available for hills and mountains.');
      } else {
        next.textContent = editorText('This feature can be inspected, but it has no physical terrain action yet.');
      }
    }
  }

  async keepSiteAsStoryPin(site) {
    const lat = Number(site?.lat);
    const lon = Number(site?.lon);
    if (!site?.name || !Number.isFinite(lat) || !Number.isFinite(lon)) return;
    const pin = window.AtlasSculptPreview?.prepareOperation('custom_pois', {
      name: String(site.name).slice(0, 120), lat, lon,
      kind: String(site.kind || 'Landmark').slice(0, 80), magical: false,
      description: String(site.description || ''),
      ...(globalThis.AtlasPinIcons?.clean?.(site.icon) ? { icon: site.icon } : {}),
    });
    if (!pin) return;
    await this.saveStoryPin(pin);
  }

  /* A story pin's symbol and colour, saved at once like its Players box:
     they change how the maps draw it, never the world. */
  async chooseStoryPinSymbol() {
    const id = String(this.selectedFeature?.applied_edit_id || '');
    const worldId = this.currentWorldId;
    const icons = globalThis.AtlasPinIcons;
    const app = editorAppBridge();
    if (!id || !worldId || !icons || typeof app.requestConfirmation !== 'function') return;
    const pin = this.appliedEdits.find(operation => String(operation.id) === id);
    const lifecycle = this._lifecycleEpoch;
    const picker = document.createElement('div');
    picker.className = 'pin-style-form';
    picker.innerHTML = icons.pickerMarkup('story-pin-restyle', pin?.icon || '', pin?.colour || '');
    const answer = await app.requestConfirmation({
      eyebrow: editorText('Story pin'),
      title: editorText('Pin symbol for {name}', { name: pin?.name || editorText('Story pin') }),
      description: editorText('The symbol and colour this pin is drawn with on the map.'),
      confirmLabel: editorText('Save pin symbol'),
      content: picker,
      wide: true,
    });
    if (!answer || !this.isCurrent(lifecycle) || this.currentWorldId !== worldId) return;
    const chosen = icons.readPicker(picker, 'story-pin-restyle');
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/story-pins/style`, {
          method: 'PATCH', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id, icon: chosen.icon, colour: chosen.icon ? chosen.colour : '' }),
        });
      const data = await response.json().catch(() => ({}));
      if (!this.isCurrent(lifecycle) || this.currentWorldId !== worldId) return;
      if (!response.ok) {
        this.flashProblem(data.error || editorText('The pin symbol could not be saved'));
        return;
      }
      // The saved edit and the draft carry the same symbol, so it is not a
      // change waiting for Apply.
      const mark = operation => {
        if (String(operation.id) !== id) return operation;
        const next = { ...operation };
        for (const key of ['icon', 'colour']) {
          if (data[key]) next[key] = data[key];
          else delete next[key];
        }
        return next;
      };
      this.appliedBaseline = this.appliedBaseline.map(mark);
      this.appliedEdits = this.appliedEdits.map(mark);
      this.flashFeedback(editorText('Saved the pin symbol'));
      document.dispatchEvent(new CustomEvent('cartovox:lore-overlay-stale'));
    } catch (error) {
      if (error?.name !== 'AbortError') this.flashProblem(editorText('The pin symbol could not be saved'));
    }
  }

  async setStoryPinPlayers(shown) {
    const id = String(this.selectedFeature?.applied_edit_id || '');
    const worldId = this.currentWorldId;
    if (!id || !worldId || this.storyPinPlayersPending) return;
    const lifecycle = this._lifecycleEpoch;
    this.storyPinPlayersPending = { shown: Boolean(shown) };
    this.renderFeatureSelection();
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/story-pins/players`, {
          method: 'PATCH', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id, show_players: Boolean(shown) }),
        });
      const data = await response.json().catch(() => ({}));
      if (!this.isCurrent(lifecycle) || this.currentWorldId !== worldId) return;
      if (!response.ok) {
        this.flashProblem(data.error || editorText('The Players box could not be saved'));
        return;
      }
      // The saved edit and the draft carry the same box, so it is not a
      // change waiting for Apply.
      const mark = operation => {
        if (String(operation.id) !== id) return operation;
        const next = { ...operation };
        if (data.show_players) next.show_players = true;
        else delete next.show_players;
        return next;
      };
      this.appliedBaseline = this.appliedBaseline.map(mark);
      this.appliedEdits = this.appliedEdits.map(mark);
      this.flashFeedback(data.show_players
        ? editorText("Players' copies show this story pin")
        : editorText("Your campaign's reveals decide whether players see this story pin"));
    } catch (error) {
      if (error?.name !== 'AbortError') this.flashProblem(editorText('The Players box could not be saved'));
    } finally {
      this.storyPinPlayersPending = null;
      if (!this._disposed) this.renderFeatureSelection();
    }
  }

  /* A story pin is a landmark or a place of magic. The choice is part of
     the pin's applied edit, so changing it is an ordinary change to that
     edit: listed with the applied edits, undoable, and made on the next
     rebuild, which starts at the names when the world kept its simulation. */
  setStoryPinMagic(magical) {
    const id = String(this.selectedFeature?.applied_edit_id || '');
    const pin = this.appliedEdits.find(operation => String(operation.id) === id);
    if (!pin || Boolean(pin.magical) === Boolean(magical)) return;
    // Back to what was saved is the saved record, so it is no change at all.
    const saved = this.appliedBaseline.find(operation => String(operation.id) === id);
    const next = this.appliedEdits.map(operation => {
      if (String(operation.id) !== id) return operation;
      const changed = { ...operation };
      if (saved && Boolean(saved.magical) === Boolean(magical)) {
        if ('magical' in saved) changed.magical = saved.magical;
        else delete changed.magical;
      } else {
        changed.magical = Boolean(magical);
      }
      return changed;
    });
    const name = pin.name || editorText('Story pin');
    this.updateAppliedDraft(next, magical
      ? editorText('{name} becomes a place of magic on the next rebuild', { name })
      : editorText('{name} becomes a landmark on the next rebuild', { name }));
    this.renderFeatureSelection();
  }

  removeSelectedFeature() {
    const feature = this.selectedFeature;
    if (!feature || !(feature.actions || []).includes('remove')) return;
    if (feature.type === 'story_pin' || feature.type === 'built_island' || feature.drawn) {
      // An author's pin, a built island, or a road they drew, is an applied
      // edit: withdraw it as the Applied edits list does, and it goes on Apply.
      const id = String(feature.applied_edit_id || '');
      if (!this.appliedEdits.some(operation => String(operation.id) === id)) {
        this.flashProblem(feature.type === 'wall' ? editorText('This wall is already marked for removal')
          : feature.drawn ? editorText('This road is already marked for removal')
          : feature.type === 'built_island' ? editorText('This built island is already marked for removal')
            : editorText('This story pin is already marked for removal'));
        return;
      }
      this.removeAppliedEdit(id);
      this.renderFeatureSelection();
      return;
    }
    if (feature.domain === 'terrain') {
      this.stageTerrainFeatureAction('remove');
      return;
    }
    if ((feature.domain === 'fantasy' && feature.type === 'magical_region')
        || (feature.domain === 'settlement' && feature.type === 'realm')) {
      // A realm is found again by its capital, which only the server knows.
      this.stageBiomeFeatureAction('remove');
      return;
    }
    if ((this.pendingEdits.feature_removals || []).some(
      operation => operation.feature_id === feature.id)
        || (this.pendingEdits.elevation_nudges || []).some(
          operation => operation.source_feature_id === feature.id)) return;
    const anchor = feature.anchor || {};
    const latitude = Number(anchor.latitude);
    const longitude = Number(anchor.longitude);
    if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) {
      this.flashProblem(editorText('This feature has no durable geographic anchor'));
      return;
    }
    const replacingBiome = feature.type === 'biome';
    const sourceBiomeId = replacingBiome
      ? Number(String(feature.id || '').split(':')[2]) : null;
    this.recordOperation('feature_removals', {
      action: replacingBiome ? 'replace' : 'remove',
      domain: feature.domain,
      feature_type: feature.type,
      feature_id: feature.id,
      feature_name: feature.name,
      feature_detail: feature.detail,
      feature_action_label: replacingBiome
        ? `Replace ${feature.name} patch` : `Remove ${feature.name}`,
      ...(feature.role ? { feature_role: feature.role } : {}),
      ...(Array.isArray(feature.roles) ? { feature_roles: feature.roles } : {}),
      // Where the route's line ended, so a rebuild that renumbers the places
      // still removes the road between the same two (world/settlement.py).
      ...(Array.isArray(feature.ends) && feature.ends.length === 2
        ? { feature_ends: feature.ends } : {}),
      ...(Number.isInteger(sourceBiomeId)
        ? { source_biome_id: sourceBiomeId } : {}),
      lat: latitude,
      lon: longitude,
    });
    this.renderFeatureSelection();
    this.flashFeedback(replacingBiome
      ? editorText('Staged replacement of {name}', { name: feature.name })
      : editorText('Staged removal of {name}', { name: feature.name }));
  }

  async stageTerrainFeatureAction(action) {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const feature = this.selectedFeature;
    const worldId = this.currentWorldId;
    const permitted = action === 'remove' ? 'remove' : 'reshape';
    if (!worldId || !['terrain', 'hydrology'].includes(feature?.domain)
        || !(feature.actions || []).includes(permitted)) return;
    if ((this.pendingEdits.elevation_nudges || []).some(
      operation => operation.source_feature_id === feature.id)
        || (this.pendingEdits.feature_removals || []).some(
          operation => operation.feature_id === feature.id)) return;
    const revision = String(
      editorAppBridge().state?.activeWorldData?.active_revision || 'legacy');
    const sequence = ++this._featureTerrainSequence;
    this.featureTerrainPending = true;
    this.renderFeatureSelection();
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/feature-terrain-operation`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            feature_id: feature.id,
            action,
            amount_m: this.brushIntensityM,
            strength: this.brushStrength,
            active_revision: revision,
          }),
        });
      if (!this.isCurrent(lifecycle)) return;
      const data = await response.json();
      if (!this.isCurrent(lifecycle)) return;
      if (!response.ok) throw new Error(data.error || editorText('terrain feature edit failed'));
      if (sequence !== this._featureTerrainSequence
          || worldId !== this.currentWorldId
          || feature.id !== this.selectedFeature?.id
          || String(data.active_revision || 'legacy') !== String(revision)) return;
      this.recordOperation('elevation_nudges', data.operation);
      this.selectedOperationIndex = this.pendingEdits.elevation_nudges.length - 1;
      this.flashFeedback(editorText('Staged {action}', { action: data.operation.feature_action_label }));
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      if (sequence === this._featureTerrainSequence) {
        this.flashProblem(error.message || editorText('Could not prepare that terrain edit'));
      }
    } finally {
      if (this.isCurrent(lifecycle)) {
        if (sequence === this._featureTerrainSequence) {
          this.featureTerrainPending = false;
          this.renderFeatureSelection();
        }
      }
    }
  }

  async stageBiomeFeatureAction(action) {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const feature = this.selectedFeature;
    const worldId = this.currentWorldId;
    const isBiome = feature?.domain === 'ecology' && feature.type === 'biome';
    const isRealm = feature?.domain === 'settlement' && feature.type === 'realm';
    const isFantasy = feature?.domain === 'fantasy'
      && feature.type === 'magical_region';
    const permitted = action === 'remove' ? 'remove' : 'reshape';
    if (!worldId || (!isBiome && !isRealm && !isFantasy)
        || !(feature.actions || []).includes(permitted)) return;
    if ((this.pendingEdits.feature_removals || []).some(
      operation => operation.feature_id === feature.id)) return;
    const revision = String(
      editorAppBridge().state?.activeWorldData?.active_revision || 'legacy');
    const sequence = ++this._featureClassSequence;
    this.featureClassPending = true;
    this.renderFeatureSelection();
    try {
      const requestPath = isRealm
        ? `/api/worlds/${encodeURIComponent(worldId)}/feature-realm-operation`
        : isFantasy
          ? `/api/worlds/${encodeURIComponent(worldId)}/feature-fantasy-operation`
          : `/api/worlds/${encodeURIComponent(worldId)}/feature-class-operation`;
      const response = await this.request(requestPath, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            feature_id: feature.id,
            action,
            active_revision: revision,
          }),
        });
      if (!this.isCurrent(lifecycle)) return;
      const data = await response.json();
      if (!this.isCurrent(lifecycle)) return;
      if (!response.ok) throw new Error(
        data.error || editorText(isRealm ? 'realm edit failed' : isFantasy ? 'magical region edit failed' : 'biome edit failed'));
      if (sequence !== this._featureClassSequence
          || worldId !== this.currentWorldId
          || feature.id !== this.selectedFeature?.id
          || String(data.active_revision || 'legacy') !== String(revision)) return;
      const operation = this.recordOperation(
        'feature_removals', data.operation);
      if (operation?.id && data.preview_overlay) {
        this.featurePreviewOverlays.set(operation.id, data.preview_overlay);
        this.featureActionId = operation.id;
        this.syncPreviewOverlay();
      }
      this.flashFeedback(editorText('Staged {action} across {cells} cells', {
        action: data.operation.feature_action_label, cells: data.summary.changed_cells }));
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      if (sequence === this._featureClassSequence) {
        this.flashProblem(error.message
          || (isRealm ? editorText('Could not prepare that realm edit')
            : isFantasy ? editorText('Could not prepare that magical-region edit')
              : editorText('Could not prepare that biome edit')));
      }
    } finally {
      if (this.isCurrent(lifecycle)) {
        if (sequence === this._featureClassSequence) {
          this.featureClassPending = false;
          this.renderFeatureSelection();
        }
      }
    }
  }

  async stageRouteFeatureAction(action) {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const feature = this.selectedFeature;
    const worldId = this.currentWorldId;
    if (!worldId || feature?.domain !== 'settlement'
        || !ROUTE_TYPES.includes(feature.type)
        || !(feature.actions || []).includes('reshape') || action !== 'reroute') return;
    if ((this.pendingEdits.feature_removals || []).some(
      operation => operation.feature_id === feature.id)) return;
    const anchor = feature.anchor || {};
    const revision = String(
      editorAppBridge().state?.activeWorldData?.active_revision || 'legacy');
    const sequence = ++this._featureClassSequence;
    this.featureClassPending = true;
    this.renderFeatureSelection();
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/feature-route-operation`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            feature_id: feature.id,
            action,
            latitude: anchor.latitude,
            longitude: anchor.longitude,
            active_revision: revision,
          }),
        });
      if (!this.isCurrent(lifecycle)) return;
      const data = await response.json();
      if (!this.isCurrent(lifecycle)) return;
      if (!response.ok) throw new Error(data.error || editorText('route edit failed'));
      if (sequence !== this._featureClassSequence
          || worldId !== this.currentWorldId
          || feature.id !== this.selectedFeature?.id
          || String(data.active_revision || 'legacy') !== revision) return;
      const operation = this.recordOperation('feature_removals', data.operation);
      if (operation?.id && data.preview_overlay) {
        this.featurePreviewOverlays.set(operation.id, data.preview_overlay);
        this.featureActionId = operation.id;
        this.syncPreviewOverlay();
      }
      this.flashFeedback(editorText('Staged {action}', { action: data.operation.feature_action_label }));
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      if (sequence === this._featureClassSequence) {
        this.flashProblem(error.message || editorText('Could not prepare that route edit'));
      }
    } finally {
      if (this.isCurrent(lifecycle)) {
        if (sequence === this._featureClassSequence) {
          this.featureClassPending = false;
          this.renderFeatureSelection();
        }
      }
    }
  }

  async stageKeepFeatureAction() {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    // A kept settlement stands on its cell through every rebuild (the same
    // kind nearby is moved back, or it is founded again); a kept road joins
    // the same two places along its old line; a kept river's valley keeps
    // its saved heights, which is a terrain edit rather than a feature one.
    const feature = this.selectedFeature;
    const worldId = this.currentWorldId;
    if (this.featureCivilizationPending || !worldId || !keepableFeature(feature)) return;
    if ((this.pendingEdits.feature_removals || []).some(
      operation => operation.feature_id === feature.id)
      || (this.pendingEdits.elevation_nudges || []).some(
        operation => operation.source_feature_id === feature.id)) return;
    const revision = String(
      editorAppBridge().state?.activeWorldData?.active_revision || 'legacy');
    const sequence = ++this._featureCivilizationSequence;
    this.featureCivilizationPending = true;
    this.renderFeatureSelection();
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/feature-keep-operation`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ feature_id: feature.id, active_revision: revision }),
        });
      if (!this.isCurrent(lifecycle)) return;
      const data = await response.json();
      if (!this.isCurrent(lifecycle)) return;
      if (!response.ok) throw new Error(data.error || editorText('keep failed'));
      if (sequence !== this._featureCivilizationSequence
          || worldId !== this.currentWorldId
          || feature.id !== this.selectedFeature?.id
          || String(data.active_revision || 'legacy') !== revision) return;
      const bucket = data.bucket === 'elevation_nudges' ? 'elevation_nudges' : 'feature_removals';
      const operation = this.recordOperation(bucket, data.operation);
      if (bucket === 'elevation_nudges') {
        this.selectedOperationIndex = this.pendingEdits.elevation_nudges.length - 1;
      }
      if (operation?.id && data.preview_overlay) {
        this.featurePreviewOverlays.set(operation.id, data.preview_overlay);
        this.featureActionId = operation.id;
        this.syncPreviewOverlay();
      }
      this.flashFeedback(editorText('Staged {action}', { action: data.operation.feature_action_label }));
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      if (sequence === this._featureCivilizationSequence) {
        this.flashProblem(error.message || editorText('Could not keep that feature'));
      }
    } finally {
      if (this.isCurrent(lifecycle)) {
        if (sequence === this._featureCivilizationSequence) {
          this.featureCivilizationPending = false;
          this.renderFeatureSelection();
        }
      }
    }
  }

  beginSettlementRelocation() {
    const feature = this.selectedFeature;
    if (feature?.domain !== 'civilization'
        || feature.type !== 'settlement'
        || !(feature.actions || []).includes('reshape')) return;
    if ((this.pendingEdits.feature_removals || []).some(
      operation => operation.feature_id === feature.id)) return;
    this.relocatingFeature = this.relocatingFeature?.id === feature.id
      ? null : { ...feature };
    this.renderFeatureSelection();
    this.updateToolControls();
    this.flashFeedback(this.relocatingFeature
      ? editorText('Choose the new settlement location on land')
      : editorText('Settlement move cancelled'));
  }

  async stageSettlementFeatureAction(action, targetLatitude, targetLongitude) {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const feature = this.relocatingFeature;
    const worldId = this.currentWorldId;
    if (this.featureCivilizationPending || !worldId
        || feature?.domain !== 'civilization'
        || feature.type !== 'settlement' || action !== 'move') return;
    if ((this.pendingEdits.feature_removals || []).some(
      operation => operation.feature_id === feature.id)) return;
    const revision = String(
      editorAppBridge().state?.activeWorldData?.active_revision || 'legacy');
    const sequence = ++this._featureCivilizationSequence;
    this.featureCivilizationPending = true;
    this.renderFeatureSelection();
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/feature-civilization-operation`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            feature_id: feature.id,
            action,
            target_latitude: targetLatitude,
            target_longitude: targetLongitude,
            active_revision: revision,
          }),
        });
      if (!this.isCurrent(lifecycle)) return;
      const data = await response.json();
      if (!this.isCurrent(lifecycle)) return;
      if (!response.ok) throw new Error(
        data.error || editorText('settlement relocation failed'));
      if (sequence !== this._featureCivilizationSequence
          || worldId !== this.currentWorldId
          || feature.id !== this.selectedFeature?.id
          || String(data.active_revision || 'legacy') !== String(revision)) return;
      const operation = this.recordOperation(
        'feature_removals', data.operation);
      if (operation?.id && data.preview_overlay) {
        this.featurePreviewOverlays.set(operation.id, data.preview_overlay);
        this.featureActionId = operation.id;
        this.syncPreviewOverlay();
      }
      this.relocatingFeature = null;
      this.flashFeedback(editorText('Staged {action}', { action: data.operation.feature_action_label }));
      return operation;
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      if (sequence === this._featureCivilizationSequence) {
        this.flashProblem(
          error.message || editorText('Could not move that settlement there'));
      }
      return null;
    } finally {
      if (this.isCurrent(lifecycle)) {
        if (sequence === this._featureCivilizationSequence) {
          this.featureCivilizationPending = false;
          this.renderFeatureSelection();
          this.updateToolControls();
        }
      }
    }
  }

  /* "Show where settlements fit": the land a placement would be accepted
     on, fetched once per world revision while the Settlement tool is out. */
  settlementFitShown() {
    // Dragging a settlement shows the same land a placement would take.
    return (this.activeTool === 'settlement' || this.markerDrag?.phase === 'drag')
      && document.getElementById('editor-settlement-fit')?.checked !== false;
  }

  settlementFitKey() {
    const revision = String(
      editorAppBridge().state?.activeWorldData?.active_revision || 'legacy');
    return `${this.currentWorldId}@${revision}`;
  }

  async refreshSettlementFit() {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    if (!this.settlementFitShown()) { this.syncPreviewOverlay(); return; }
    const worldId = this.currentWorldId;
    const key = this.settlementFitKey();
    if (!worldId || this.settlementFit?.key === key || this._settlementFitKey === key) {
      this.loadSettlementFitPixels();
      this.syncPreviewOverlay();
      return;
    }
    this._settlementFitKey = key;
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/feature-civilization-operation`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ action: 'fit' }),
        });
      if (!this.isCurrent(lifecycle)) return;
      const data = await response.json();
      if (!this.isCurrent(lifecycle)) return;
      if (!response.ok) throw new Error(data.error || editorText('could not read settlement suitability'));
      if (this._settlementFitKey !== key) return;
      this.settlementFit = { key, overlay: data.overlay, share: data.land_share };
      this.loadSettlementFitPixels();
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      if (this._settlementFitKey === key) {
        this.settlementFit = null;
        this.flashProblem(editorText('Could not show where settlements fit: {error}', { error: error.message }));
      }
    } finally {
      if (this.isCurrent(lifecycle)) {
        if (this._settlementFitKey === key) this._settlementFitKey = null;
        this.syncPreviewOverlay();
      }
    }
  }

  async stageNewSettlement(targetLatitude, targetLongitude) {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const worldId = this.currentWorldId;
    if (this.featureCivilizationPending || !worldId) return;
    const tier = String(
      document.getElementById('editor-settlement-tier')?.value || 'auto');
    const settlementName = String(
      document.getElementById('editor-settlement-name')?.value || '').trim();
    const revision = String(
      editorAppBridge().state?.activeWorldData?.active_revision || 'legacy');
    const sequence = ++this._featureCivilizationSequence;
    this.featureCivilizationPending = true;
    this.updateToolControls();
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/feature-civilization-operation`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            action: 'add',
            settlement_tier: tier,
            settlement_name: settlementName,
            target_latitude: targetLatitude,
            target_longitude: targetLongitude,
            active_revision: revision,
          }),
        });
      if (!this.isCurrent(lifecycle)) return;
      const data = await response.json();
      if (!this.isCurrent(lifecycle)) return;
      if (!response.ok) throw new Error(data.error || editorText('settlement placement failed'));
      if (sequence !== this._featureCivilizationSequence
          || worldId !== this.currentWorldId
          || String(data.active_revision || 'legacy') !== revision) return;
      const operation = this.recordOperation('feature_removals', data.operation);
      if (operation?.id && data.preview_overlay) {
        this.featurePreviewOverlays.set(operation.id, data.preview_overlay);
        this.featureActionId = operation.id;
        this.syncPreviewOverlay();
      }
      const score = Math.round(Number(data.summary?.target_suitability || 0) * 100);
      this.flashFeedback(editorText('Staged {action} · {score}% suitability', {
        action: data.operation.feature_action_label, score }));
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      if (sequence === this._featureCivilizationSequence) {
        this.flashProblem(error.message || editorText('Could not place a settlement there'));
      }
    } finally {
      if (this.isCurrent(lifecycle)) {
        if (sequence === this._featureCivilizationSequence) {
          this.featureCivilizationPending = false;
          this.updateToolControls();
        }
      }
    }
  }

  async renameSelectedFeature() {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const feature = this.selectedFeature;
    const worldId = this.currentWorldId;
    const entityId = String(feature?.name_entity_id || '');
    const app = editorAppBridge();
    if (!worldId || !entityId
        || !(feature?.actions || []).includes('rename')
        || typeof app.renameCanonicalName !== 'function') return;
    this.featureCivilizationPending = true;
    this.renderFeatureSelection();
    try {
      const selected = String(await app.renameCanonicalName(
        entityId, feature.name || '') || '').trim();
      if (!this.isCurrent(lifecycle)) return;
      if (!selected || selected === feature.name) return;
      const renamed = { ...feature, name: selected };
      this.selectedFeature = renamed;
      this.featureCandidates = this.featureCandidates.map(candidate =>
        candidate.id === feature.id ? renamed : candidate);
      this.flashFeedback(editorText('Renamed {old} to {new} everywhere', { old: feature.name, new: selected }));
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      this.flashProblem(error.message || editorText('Could not rename that feature'));
    } finally {
      if (this.isCurrent(lifecycle)) {
        this.featureCivilizationPending = false;
        this.renderFeatureSelection();
      }
    }
  }

  /* ----- the landmarks, as targets --------------------------------------

     The Landmarks overlay stays on the map while the Sculptor is out, in the
     author's own categories, and its markers become targets in Select: hover
     names one, a click selects it, and a settlement's marker drags to stage
     a move. Brushes keep the map to themselves; a town under a stroke is
     painted over, not picked up. What the markers stand for, and how a
     pointer reaches one, is sculpt-landmarks.js. */

  /** Whether the landmarks are on the map as the Sculptor's layer. */
  landmarksVisible() {
    return Boolean(this.currentWorldId
      && document.getElementById('editor-toolbar')?.open
      && editorAppBridge().state?.sculptLandmarks === true);
  }

  setLandmarksShown(shown) {
    const state = editorAppBridge().state;
    if (state) state.sculptLandmarks = Boolean(shown);
    editorAppBridge().saveLandmarkChoices?.();
    if (!shown) {
      this.landmarkHover = null;
      this.markerDrag = null;
    }
    this.refreshLandmarks();
  }

  /** The same categories the Landmarks panel ticks: a change here is a
      change there, and it is remembered with the world. */
  setLandmarkCategory(category, on) {
    const state = editorAppBridge().state;
    if (!state || !category) return;
    if (!(state.loreOverlayCategories instanceof Set)) {
      state.loreOverlayCategories = new Set(state.loreOverlayCategories || []);
    }
    if (on) state.loreOverlayCategories.add(category);
    else state.loreOverlayCategories.delete(category);
    editorAppBridge().saveLandmarkChoices?.();
    this.landmarkHover = null;
    this.refreshLandmarks();
  }

  refreshLandmarks() {
    const toggle = document.getElementById('editor-show-landmarks');
    if (toggle) toggle.checked = editorAppBridge().state?.sculptLandmarks === true;
    editorAppBridge().renderLandmarks?.();
    this.renderLandmarkCategories();
    this.syncPreviewOverlay();
  }

  renderLandmarkCategories() {
    const host = document.getElementById('sculpt-landmark-categories');
    const details = document.getElementById('sculpt-landmark-kinds');
    if (!host) return;
    const state = editorAppBridge().state || {};
    const rows = (state.loreMapData?.categories || [])
      .filter(row => !row.always && Number(row.count) > 0);
    if (details) details.hidden = !rows.length;
    if (!details?.open) return;
    const chosen = state.loreOverlayCategories || new Set();
    host.innerHTML = rows.map(row => `<label>
        <input type="checkbox" data-sculpt-landmark-category="${editorEscapeHtml(row.id)}"
               ${chosen.has?.(row.id) ? 'checked' : ''}>
        <i class="${row.geometry === 'line' ? 'is-route' : ''}"
           style="--marker-colour:${editorEscapeHtml(row.colour)}"></i>
        <span>${editorEscapeHtml(row.label)}</span>
      </label>`).join('');
  }

  /** Screen pixels per unit of the map's own layout: the zoom. */
  mapScale() {
    const rect = this.sheetRect();
    const plate = this.plateRect();
    return rect && plate ? rect.width / plate.width : 1;
  }

  /* The Sculptor's overlays over the plate are laid out at their size on
     screen, so they are drawn as sharp as the map under them at any zoom
     and over an HD region (map-geometry.js fitPlateOverlay). */
  fitOverlay(element, plate = this.plateRect()) {
    if (!element || !plate) return;
    const zoom = Number(editorAppBridge().state?.mapZoom) || this.mapScale();
    window.AtlasMapGeometry?.fitPlateOverlay?.(element, plate, zoom);
  }

  /** Refit every overlay for a new zoom, without drawing it again. */
  fitOverlays() {
    // Each overlay fits itself when shown. Most map moves have no Sculpt
    // picture at all, so defer the layout read until the first visible one.
    let plate;
    for (const id of ['sculpt-map-overlay', 'sculpt-delta-overlay', 'sculpt-result-overlay',
      'feature-selection-overlay', 'settlement-fit-overlay', 'sculpt-landmark-overlay']) {
      const overlay = document.getElementById(id);
      if (!overlay || overlay.classList.contains('hidden')) continue;
      plate ??= this.plateRect();
      if (!plate) return;
      this.fitOverlay(overlay, plate);
    }
    this.scheduleBrushCursor();
  }

  /** A mark drawn at a point, its size on screen at any zoom. */
  pointMark(point, inner, className = '') {
    return window.AtlasMapGeometry.plateMarkMarkup(point, inner, className);
  }

  /** An edit's numbered (or lettered) disc. */
  markerMarkup(point, label, { node = '', radius = 7 } = {}) {
    const disc = node
      ? `<circle class="sculpt-node${node === 'authored' ? ' is-authored' : ''}" r="${radius}"></circle>`
      : `<circle class="sculpt-marker" r="${radius}"></circle>`;
    return this.pointMark(point, `${disc}<text class="sculpt-marker-label">${label}</text>`);
  }

  /** The drawn markers that stand for something to edit, and the staged
      moves (a moved town can be dragged again). */
  landmarkTargets() {
    const api = window.AtlasSculptLandmarks;
    const state = editorAppBridge().state;
    if (!api || !this.landmarksVisible()) return [];
    const drawn = api.targets(state?.loreMapData, state?.loreOverlayCategories);
    const staged = api.pendingMarks(this.pendingEdits)
      .filter(mark => mark.kind === 'move')
      .map(mark => ({
        id: `staged:${mark.id}`, name: mark.name, category: 'settlements',
        lat: mark.to.lat, lon: mark.to.lon, radius: 7, draggable: true,
        featureId: mark.featureId, staged: mark,
      }));
    return [...staged, ...drawn];
  }

  /** The target under a pointer event, or null. */
  landmarkAt(event) {
    const api = window.AtlasSculptLandmarks;
    const geometry = window.AtlasMapGeometry;
    const rect = this.sheetRect();
    if (!api || !geometry || !rect || !event) return null;
    const points = this.landmarkTargets().map(target => {
      const point = geometry.latLonToPoint(rect, target.lat, target.lon);
      return point && { x: point.x, y: point.y, target,
        reach: api.reachPx(target) };
    }).filter(Boolean);
    // Only a plain sheet repeats past its edge (map-wrap.js); on any other
    // projection the far edge is somewhere else entirely.
    const plain = (window.AtlasMapProjection?.activeId?.() || 'equirectangular')
      === 'equirectangular';
    const hit = api.hitTest(points, { x: event.clientX, y: event.clientY },
      plain ? rect.width : 0);
    return hit?.target || null;
  }

  /** What the pointer names in Select (and, so a new town is not dropped on
      an old one unseen, in the Settlement tool). */
  landmarkHoverAt(event) {
    if (!['select', 'settlement'].includes(this.activeTool) || this.spaceHeld) {
      return null;
    }
    const target = this.landmarkAt(event);
    if (!target) return null;
    const hint = this.activeTool !== 'select' ? ''
      : target.staged ? 'staged move · drag to move again'
        : target.draggable ? 'click to select · drag to move' : 'click to select';
    return { ...target, hint };
  }

  /** Select the feature a marker stands for. */
  selectLandmark(target) {
    if (!target) return Promise.resolve(null);
    const origin = target.staged ? {
      ...target, lat: target.staged.from.lat, lon: target.staged.from.lon,
    } : target;
    return this.selectFeatureAt(origin.lat, origin.lon, { prefer: origin });
  }

  /** Enter on a focused marker while sculpting: select it, never open the
      lore card over the Sculptor. */
  activateLandmark(markerId) {
    if (!this.landmarksVisible()) return false;
    const state = editorAppBridge().state;
    const feature = (state?.loreMapData?.features || [])
      .find(row => String(row.id) === String(markerId));
    if (!feature) return true;
    const target = window.AtlasSculptLandmarks?.targets(
      { features: [feature] }, [feature.category])[0]
      || { id: String(feature.id), name: feature.name, category: feature.category,
        lat: Number(feature.lat), lon: Number(feature.lon) };
    if (this.activeTool !== 'select') this.selectTool('select');
    this.selectLandmark(target);
    return true;
  }

  beginMarkerDrag(event, target) {
    this.markerDrag = {
      target, name: target.name, phase: 'press',
      from: { lat: target.lat, lon: target.lon }, to: null, fit: null,
      anchorClient: { x: event.clientX, y: event.clientY },
    };
    this.capturePointer(event);
  }

  moveMarkerDrag(event) {
    const drag = this.markerDrag;
    if (!drag) return;
    if (drag.phase === 'press') {
      if (Math.hypot(event.clientX - drag.anchorClient.x,
        event.clientY - drag.anchorClient.y) <= GESTURE_MOVE_PX) return;
      drag.phase = 'drag';
      this.landmarkHover = null;
      // The land a settlement may stand on, under the marker as it goes.
      this.refreshSettlementFit();
    }
    const point = this.mapCoordinate(event, true);
    if (point) drag.to = { lat: point.lat, lon: point.lon };
    drag.fit = this.dragFit();
    this.scheduleLandmarkFrame();
  }

  dragFit() {
    const drag = this.markerDrag;
    const pixels = this.settlementFitPixels?.key === this.settlementFitKey()
      ? this.settlementFitPixels : null;
    return drag?.to ? window.AtlasSculptLandmarks?.fitAt(
      pixels, drag.to.lat, drag.to.lon, drag.from) ?? null : null;
  }

  scheduleLandmarkFrame() {
    if (this._landmarkFrame) return;
    this._landmarkFrame = this.nextFrame(() => {
      this._landmarkFrame = 0;
      this.syncPreviewOverlay();
    });
  }

  async releaseMarkerDrag(event) {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const drag = this.markerDrag;
    this.markerDrag = null;
    this.updateCursor();
    // A press that never travelled is a click; the click selects it.
    if (!drag || drag.phase !== 'drag' || !drag.to
        || event?.type === 'pointercancel') {
      this.syncPreviewOverlay();
      return null;
    }
    this.suppressNextMapClick();
    if (event && !this.pointerOverPlate(event)) {
      this.flashFeedback(editorText('Move cancelled: released off the map'));
      this.syncPreviewOverlay();
      return null;
    }
    if (drag.fit === 'here') {
      this.flashFeedback(editorText('{name} stays where it is', { name: drag.name }));
      this.syncPreviewOverlay();
      return null;
    }
    // A staged move carried back to where the town stands is taken back.
    const staged = drag.target.staged;
    if (staged && window.AtlasSculptLandmarks?.fitAt(
      this.settlementFitPixels, drag.to.lat, drag.to.lon, staged.from) === 'here') {
      const index = (this.pendingEdits.feature_removals || [])
        .findIndex(row => row.id === staged.id);
      if (index >= 0) this.removePendingOperation('feature_removals', index);
      this.flashFeedback(editorText('{name} stays where it is — Undo brings the move back', { name: drag.name }));
      this.renderFeatureSelection();
      this.syncPreviewOverlay();
      return null;
    }
    return this.stageLandmarkMove(drag.target, drag.to);
  }

  /** Stage a dragged settlement's move through the panel's own path: the
      feature is selected, the move is checked by the server exactly as a
      Move click is, and it lands in the same pending list, Undo and review.
      Refused, nothing is staged and the marker stays where it was. */
  async stageLandmarkMove(target, to) {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    // Whether the author had this town selected before the drag: if not,
    // the selection is the drag's and goes when its move does.
    const claimed = this.dragSelection;
    const authorSelected = !claimed && Boolean(this.selectedFeature?.id)
      && String(this.selectedFeature.id) === String(target.featureId || '');
    this.dragSelection = null;
    let restore = null;
    if (target.staged) {
      // Moving a staged move again replaces it.
      const rows = this.pendingEdits.feature_removals || [];
      const index = rows.findIndex(row => row.id === target.staged.id);
      if (index >= 0) {
        restore = { index, value: structuredClone(rows[index]) };
        this.removePendingOperation('feature_removals', index);
      }
    }
    const feature = await this.selectLandmark(target);
    if (!this.isCurrent(lifecycle)) return;
    let staged = null;
    if (feature?.domain === 'civilization' && feature.type === 'settlement') {
      this.relocatingFeature = { ...feature };
      staged = await this.stageSettlementFeatureAction('move', to.lat, to.lon);
      if (!this.isCurrent(lifecycle)) return;
      if (staged?.id && !authorSelected) {
        this.dragSelection = { featureId: feature.id, operationId: staged.id };
      }
    } else {
      this.flashProblem(editorText('Could not find {name} to move', { name: target.name }));
    }
    if (!staged) {
      this.relocatingFeature = null;
      if (restore) {
        this.restorePendingOperation('feature_removals', restore.index, restore.value);
        // The move kept is still the drag's.
        if (claimed?.operationId === restore.value.id) this.dragSelection = claimed;
      }
      this.renderFeatureSelection();
      this.updateToolControls();
    }
    this.syncPreviewOverlay();
    return staged;
  }

  /** Let go of the town a drag selected once its move is undone, removed
      or discarded (sculpt-landmarks.js dragSelectionLapsed). */
  releaseDragSelection() {
    if (!window.AtlasSculptLandmarks?.dragSelectionLapsed?.(
      this.dragSelection, this.pendingEdits, this.selectedFeature?.id)) {
      // A selection the drag no longer holds is the author's now.
      if (this.dragSelection
          && String(this.selectedFeature?.id ?? '') !== String(this.dragSelection.featureId)) {
        this.dragSelection = null;
      }
      return false;
    }
    this.clearFeatureSelection();
    return true;
  }

  /** Put back a pending edit this code removed a moment ago, as though it
      had never gone (its removal leaves no step in Undo). */
  restorePendingOperation(bucket, index, value) {
    const last = this.history[this.history.length - 1];
    if (last?.type === 'pending-remove' && last.value?.id === value.id) {
      this.history.pop();
    }
    const rows = this.pendingEdits[bucket] || [];
    rows.splice(Math.min(index, rows.length), 0, value);
    this.updateEditsBadge();
  }

  /** The fit picture as pixels, so a dragged marker can say whether it
      would be accepted before it is let go. */
  loadSettlementFitPixels() {
    const fit = this.settlementFit;
    if (!fit?.overlay || this.settlementFitPixels?.key === fit.key
        || this._fitPixelsKey === fit.key) return;
    this._fitPixelsKey = fit.key;
    const image = new Image();
    image.onload = () => {
      if (this._fitPixelsKey !== fit.key) return;
      this._fitPixelsKey = null;
      const canvas = document.createElement('canvas');
      canvas.width = image.naturalWidth;
      canvas.height = image.naturalHeight;
      const context = canvas.getContext('2d');
      if (!context || !canvas.width || !canvas.height) return;
      context.drawImage(image, 0, 0);
      const pixels = context.getImageData(0, 0, canvas.width, canvas.height);
      this.settlementFitPixels = {
        key: fit.key, data: pixels.data, width: pixels.width, height: pixels.height,
      };
      if (this.markerDrag) {
        this.markerDrag.fit = this.dragFit();
        this.scheduleLandmarkFrame();
      }
    };
    image.onerror = () => {
      if (this._fitPixelsKey === fit.key) this._fitPixelsKey = null;
    };
    image.src = fit.overlay;
  }

  /** Fade the markers a staged edit takes away. Called from the Landmarks
      overlay's own layout too, so a redraw of it keeps them faded. */
  decorateLandmarks(svg, marks = null) {
    const overlay = svg || document.getElementById('lore-map-overlay');
    const api = window.AtlasSculptLandmarks;
    if (!overlay || !api) return;
    const shown = this.landmarksVisible();
    const state = editorAppBridge().state;
    const away = shown ? api.ghostedTargets(
      marks || api.pendingMarks(this.pendingEdits),
      api.targets(state?.loreMapData, state?.loreOverlayCategories)) : new Set();
    const hovered = shown && !this.markerDrag ? this.landmarkHover?.id : null;
    overlay.querySelectorAll('.lore-marker[data-lore-feature]').forEach(marker => {
      const id = marker.dataset.loreFeature;
      marker.classList.toggle('is-staged-away', away.has(id));
      marker.classList.toggle('is-sculpt-hover', id === hovered);
    });
  }

  /** The editing layer over the landmarks: staged places, the marker under
      the pointer and a settlement being dragged. */
  syncLandmarkOverlay(plate = this.plateRect()) {
    const svg = document.getElementById('sculpt-landmark-overlay');
    const api = window.AtlasSculptLandmarks;
    const geometry = window.AtlasMapGeometry;
    if (!svg || !api || !geometry) return;
    const open = Boolean(this.currentWorldId
      && document.getElementById('editor-toolbar')?.open);
    // Staged places are the Sculptor's own, drawn whenever it is out; the
    // marker under the pointer only while the landmarks are.
    const marks = open && this.previewVisible ? api.pendingMarks(this.stagedEdits()) : [];
    this.decorateLandmarks(null, marks);
    const shown = this.landmarksVisible();
    const hover = shown ? this.landmarkHover : null;
    const drag = shown && this.markerDrag?.phase === 'drag' ? this.markerDrag : null;
    if (this.activeTool === 'select' && open) {
      const container = document.getElementById('map-container');
      if (container && !this.spaceHeld) {
        container.style.cursor = drag ? 'grabbing'
          : hover ? (hover.draggable ? 'grab' : 'pointer') : 'crosshair';
      }
    }
    if (!plate || (!marks.length && !hover && !drag)) {
      svg.classList.add('hidden');
      svg.innerHTML = '';
      return;
    }
    this.fitOverlay(svg, plate);
    svg.setAttribute('viewBox', `0 0 ${plate.width.toFixed(3)} ${plate.height.toFixed(3)}`);
    const project = (lat, lon) => {
      const fraction = geometry.latLonToFraction(lat, lon);
      return fraction && Number.isFinite(fraction.x) && Number.isFinite(fraction.y)
        ? { x: fraction.x * plate.width, y: fraction.y * plate.height } : null;
    };
    svg.innerHTML = api.markup({ project, width: plate.width, marks, hover, drag });
    svg.classList.remove('hidden');
  }

  async loadAppliedEdits() {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const worldId = this.currentWorldId;
    if (!worldId) return;
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/edits`);
      if (!this.isCurrent(lifecycle)) return;
      const data = await response.json();
      if (!this.isCurrent(lifecycle)) return;
      if (!response.ok || this.currentWorldId !== worldId) return;
      this.appliedBaseline = structuredClone(
        Array.isArray(data.operations) ? data.operations : []);
      this.appliedOverrideTemplate = structuredClone(data.overrides || {});
      this.appliedRevision = String(data.active_revision || 'legacy');
      this.unbuiltStoryPins = new Set((data.unbuilt_story_pins || []).map(String));
      const canRestoreDraft = this._savedAppliedDraft
        && this._savedAppliedRevision === this.appliedRevision;
      this.appliedEdits = structuredClone(
        canRestoreDraft ? this._savedAppliedDraft : this.appliedBaseline);
      // Undo steps over applied edits belong to the revision they were
      // taken against; a rebuild or an edit from elsewhere since then
      // leaves them nothing to act on.
      const historyFits = this._savedHistoryRevision == null
        ? canRestoreDraft : this._savedHistoryRevision === this.appliedRevision;
      if (!historyFits) {
        const kept = this.history.length + this.redoStack.length;
        this.history = this.history.filter(
          operation => operation?.type !== 'applied-change');
        this.redoStack = this.redoStack.filter(
          operation => operation?.type !== 'applied-change');
        if (kept !== this.history.length + this.redoStack.length) {
          this.flashFeedback(editorText('Undo steps for applied edits were set aside: the world changed since they were kept'));
        }
      }
      this._appliedLoaded = true;
    } catch (_) {
      if (!this.isCurrent(lifecycle)) return;
      this.appliedEdits = [];
      this.appliedBaseline = [];
      this.unbuiltStoryPins = new Set();
      // Keep a revision-keyed local draft intact across a transient request
      // failure.  It will be restored or discarded only after a later
      // successful response tells us which revision is active.
      this.renderAppliedEdits();
      return;
    }
    this._savedAppliedDraft = null;
    this._savedAppliedRevision = null;
    this.renderAppliedEdits();
    this.updateEditsBadge();
    this.loadRiverLineOutcomes();
    this.loadWaterworks();
    if (this.activeTool === 'lake-suggestions' && this.lakeSurvey?.revision !== this.appliedRevision) {
      this.loadLakeSuggestions();
    }
  }

  appliedEditsChanged() {
    return window.AtlasSculptPreview?.appliedEditsChanged(
      this.appliedBaseline, this.appliedEdits) || false;
  }

  /** Story pins saved since the last rebuild that the next one will add. */
  unbuiltPinCount() {
    if (!this.unbuiltStoryPins?.size) return 0;
    return this.appliedEdits.filter(operation => operation.bucket === 'custom_pois'
      && operation.enabled !== false
      && this.unbuiltStoryPins.has(String(operation.id))).length;
  }

  /** The pending edits with the story pins saved since the last rebuild:
      both are drawn as staged until a rebuild puts them in the maps. */
  stagedEdits() {
    const saved = this.appliedEdits.filter(operation => operation.bucket === 'custom_pois'
      && operation.enabled !== false
      && this.unbuiltStoryPins.has(String(operation.id)));
    if (!saved.length) return this.pendingEdits;
    return { ...this.pendingEdits,
      custom_pois: [...(this.pendingEdits.custom_pois || []), ...saved] };
  }

  appliedChangeCount() {
    const stable = window.AtlasSculptPreview?.stableStringify || JSON.stringify;
    const baseline = new Map(this.appliedBaseline.map(
      operation => [String(operation.id), stable(operation)]));
    const draft = new Map(this.appliedEdits.map(
      operation => [String(operation.id), stable(operation)]));
    return new Set([...baseline.keys(), ...draft.keys()]).size
      ? [...new Set([...baseline.keys(), ...draft.keys()])].filter(
        id => baseline.get(id) !== draft.get(id)).length : 0;
  }

  updateAppliedDraft(next, message) {
    const before = structuredClone(this.appliedEdits);
    const after = structuredClone(next);
    if (!window.AtlasSculptPreview?.appliedEditsChanged(before, after)) return;
    this.appliedEdits = after;
    this.history.push({ type: 'applied-change', before, after });
    this.redoStack = [];
    if (!this.appliedEdits.some(
      operation => operation.id === this.selectedAppliedEditId)) {
      this.selectedAppliedEditId = null;
    }
    this.renderAppliedEdits();
    this.updateEditsBadge();
    this.flashFeedback(message);
  }

  selectAppliedEdit(id) {
    this.selectedAppliedEditId = this.selectedAppliedEditId === id ? null : id;
    this.renderAppliedEdits();
    this.refreshImmediatePreview();
  }

  toggleAppliedEdit(id) {
    const next = this.appliedEdits.map(operation => String(operation.id) === id
      ? { ...operation, enabled: operation.enabled === false }
      : operation);
    const operation = next.find(row => String(row.id) === id);
    if (!operation) return;
    this.updateAppliedDraft(
      next, operation.enabled === false ? editorText('Disabled applied edit') : editorText('Enabled applied edit'));
  }

  removeAppliedEdit(id) {
    const operation = this.appliedEdits.find(row => String(row.id) === id);
    if (!operation) return;
    const name = operation.bucket === 'custom_pois' ? operation.name
      : operation.bucket === 'feature_removals' ? lakeFillLabel(operation) || operation.feature_name
        : operation.feature_action_label;
    const message = name ? editorText('Marked {name} for removal', { name })
      : operation.bucket === 'custom_pois' ? editorText('Marked story pin for removal')
        : operation.bucket === 'feature_removals' ? editorText('Marked generated feature for removal')
          : operation.mode === 'protect' ? editorText('Marked protected sculpt area for removal')
            : editorText('Marked terrain edit for removal');
    // A river line's valley keep goes with it, staged or applied.
    const line = this.riverLineApi()?.isLine(operation);
    if (line) this.removeRiverLineKeep(id);
    this.updateAppliedDraft(
      this.appliedEdits.filter(row => String(row.id) !== id
        && !(line && String(row.source_line_id || '') === id)),
      message);
  }

  renderAppliedEdits() {
    const panel = document.getElementById('applied-edits-panel');
    const count = document.getElementById('applied-edits-count');
    const list = document.getElementById('applied-edits-list');
    const status = document.getElementById('applied-edits-status');
    if (!panel || !count || !list) return;
    panel.hidden = this.appliedEdits.length === 0
      && this.appliedBaseline.length === 0;
    count.textContent = String(this.appliedEdits.length);
    const changes = this.appliedChangeCount();
    if (status) status.textContent = changes
      ? (changes === 1 ? editorText('1 change pending') : editorText('{count} changes pending', { count: changes }))
      : this.appliedEdits.some(row => row.baked_terrain)
        ? editorText('Saved terrain includes baked edits. Disabling or removing them keeps their heights; restore the revision before keeping terrain to undo them.')
        : editorText('Replayed on every rebuild.');
    list.replaceChildren(...this.appliedEdits.map(operation => {
      const item = document.createElement('li');
      item.classList.toggle('is-disabled', operation.enabled === false);
      item.classList.toggle(
        'is-selected', String(operation.id) === this.selectedAppliedEditId);
      const label = operation.bucket === 'custom_pois'
        ? [operation.name || editorText('Story pin'), operation.magical ? editorText('Place of magic') : '']
          .filter(Boolean).join(' · ')
        : operation.bucket === 'feature_removals'
          ? (capitalEditLabel(operation) || lakeFillLabel(operation) || operation.feature_action_label || (operation.action === 'replace'
            ? editorText('Replace {name}', { name: operation.feature_name || editorText('biome patch') })
            : editorText('Remove {name}', { name: operation.feature_name || editorText('generated feature') })))
        : (operation.feature_action_label
          || (operation.mode === 'protect' ? (operation.protection_scope === 'terrain'
            ? editorText('Preserved terrain') : editorText('Protected sculpt area'))
            : operation.mode === 'cut_water' ? editorText('Cut water')
            : operation.mode === 'island' ? (operation.ground_drawn === true
              // An Exact shape fill from the Draw canvas (world/recipe_coasts.py).
              ? editorText('Exact coast from your drawing') : editorText('Island'))
              : operation.mode === 'archipelago'
                ? editorText('Archipelago')
              : operation.mode === 'built_island'
                ? [editorText('Built island'), operation.name].filter(Boolean).join(' · ')
              : operation.mode === 'island_move'
                ? `${this.islandMoveName(operation)} · ${this.islandMoveSummary(operation)}`
              : window.AtlasSculptPreview?.isCrater?.(operation) ? this.craterLabel(operation)
              : window.AtlasSculptPreview?.isStamp?.(operation) ? this.stampLabel(operation)
              : window.AtlasSculptPreview?.isMeasured?.(operation) ? this.landformLabel(operation)
                : operation.mode === 'level' ? editorText('Level all land') : editorText('Terrain edit')));
      const state = operation.enabled === false ? 'disabled' : 'active';
      const title = document.createElement('button');
      title.type = 'button';
      title.className = 'applied-edit-select';
      title.dataset.appliedAction = 'select';
      title.dataset.appliedId = String(operation.id || '');
      title.setAttribute('aria-pressed', String(
        String(operation.id) === this.selectedAppliedEditId));
      const description = document.createElement('span');
      const actions = document.createElement('div');
      actions.className = 'applied-edit-actions';
      const toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.dataset.appliedAction = 'toggle';
      toggle.dataset.appliedId = String(operation.id || '');
      toggle.textContent = operation.enabled === false ? editorText('Enable') : editorText('Disable');
      toggle.title = operation.enabled === false ? editorText('Enable this edit on the next rebuild')
        : editorText('Disable this edit on the next rebuild');
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.dataset.appliedAction = 'remove';
      remove.dataset.appliedId = String(operation.id || '');
      remove.textContent = editorText('Remove');
      remove.title = editorText('Remove this edit on the next rebuild');
      if (operation.mode === 'built_island') {
        item.classList.add('is-built-island');
        actions.append(...this.builtIslandButtons({ bucket: 'applied', id: operation.id }));
      }
      if (operation.mode === 'island_move') {
        actions.append(...this.islandMoveButtons({ bucket: 'applied', id: operation.id }));
      }
      actions.append(toggle, remove);
      title.textContent = label;
      description.textContent = `${operation.domain || editorText('world')} · ${state === 'disabled' ? editorText('disabled') : editorText('active')}${operation.baked_terrain ? ` · ${editorText('heights baked into saved terrain')}` : ''}`;
      const result = this.riverLineApi()?.isLine(operation) ? this.riverLineOutcome(operation) : null;
      if (result) {
        description.textContent += ` · ${({ river: editorText('kept as a river'), partial: editorText('partly dry'),
          dry: editorText('dry'), sea: editorText('no land under it') })[this.riverLineApi().outcome(result)] || ''}`;
      }
      const works = this.waterworksOutcome(operation);
      if (works) description.textContent += ` · ${works}`;
      // Saved with the author's words; in the maps after the next rebuild.
      if (operation.bucket === 'custom_pois' && this.unbuiltStoryPins.has(String(operation.id))) {
        description.textContent += ` · ${editorText('saved, not in the maps yet')}`;
        item.classList.add('is-unbuilt');
      }
      // The edit's id stays on the row for support, not in its text: a
      // 40-character code was the row's longest line and ran off its end.
      if (operation.id) item.dataset.editId = String(operation.id);
      item.append(title, description, actions);
      return item;
    }));
  }

  prepareGuidedRepair(repair, finding = {}) {
    if (!this.currentWorldId || !repair || repair.kind !== 'guided_sculpt') return false;
    const allowedTools = new Set([
      'ridge', 'roughen', 'smooth', 'coast', 'flatten', 'basin', 'river',
    ]);
    if (!allowedTools.has(repair.tool)) return false;
    const toolButton = document.querySelector(
      `#editor-toolbar .editor-tool-btn[data-tool="${repair.tool}"]`);
    if (!toolButton) return false;

    const setSlider = (id, value) => {
      const slider = document.getElementById(id);
      if (!slider || value == null || !Number.isFinite(Number(value))) return;
      const minimum = Number(slider.min || value);
      const maximum = Number(slider.max || value);
      const step = Math.max(Number(slider.step || 1), 1);
      const bounded = Math.max(minimum, Math.min(maximum, Number(value)));
      slider.value = String(Math.round(bounded / step) * step);
      slider.dispatchEvent(new Event('input', { bubbles: true }));
    };

    const toolbar = document.getElementById('editor-toolbar');
    if (toolbar) toolbar.open = true;
    toolButton.click();
    if (Number.isFinite(Number(repair.radius_km))) this.setBrushRadiusKm(repair.radius_km);
    if (Number.isFinite(Number(repair.intensity_m))) this.setBrushIntensityM(repair.intensity_m);
    setSlider('editor-bearing-slider', repair.bearing_deg);
    if (Number.isFinite(Number(repair.strength))) this.setBrushStrength(repair.strength);
    this.guidedRepair = {
      checkId: finding.id || null,
      title: repair.title || 'Guided repair',
      tool: repair.tool,
    };

    // The health check's words for its repair, in the reader's language
    // from the message saved beside them (world/ui_text.py).
    const said = field => globalThis.AtlasInterfaceLanguage?.say(repair.i18n?.[field], repair[field]) ?? repair[field];
    const preview = document.getElementById('editor-impact-preview');
    if (preview) {
      preview.hidden = false;
      preview.textContent = editorText('{title} prepared. {guidance} Nothing has been changed yet.', {
        title: said('title') || editorText('Guided repair'),
        guidance: said('guidance') || editorText('Click once on the inspected area, then review the pending edit.'),
      });
      preview.classList.add('guided-repair');
    }
    this.flashFeedback(repair.title
      ? editorText('{title} ready — click once to place it', { title: said('title') })
      : editorText('Repair brush ready — click once to place it'));
    return true;
  }

  /* A health finding's prepared repair (world/health.py "prepared_sculpt"):
     the stroke the finding drew for its place, added as an ordinary pending
     edit. The live terrain shows it, Quick look reads it, Undo takes it
     back, and Apply is the Sculptor's own rebuild review; until then nothing
     is written. Asking again for the same finding shows the stroke already
     pending rather than drawing a second. */
  previewHealthRepair(repair, finding = {}) {
    if (!this.currentWorldId || repair?.kind !== 'prepared_sculpt'
        || !repair.edit || typeof repair.edit !== 'object') return false;
    const checkId = finding.id || null;
    const toolbar = document.getElementById('editor-toolbar');
    if (toolbar && !toolbar.open) {
      const door = document.getElementById('btn-open-sculptor');
      if (door) door.click(); else toolbar.open = true;
    }
    // The stroke is drawn already; a click on the map should not add another.
    this.standDown();
    const pending = this.pendingRepair(checkId);
    if (!pending) {
      const edit = structuredClone(repair.edit);
      edit.guided_repair = {
        checkId, title: String(repair.title || ''), tool: repair.tool || edit.tool, prepared: true,
      };
      this.recordOperation('elevation_nudges', edit);
    }
    // The stroke arrives without a brush, so the saved terrain may still be
    // loading: the preview is worked out again once it is there.
    if (!this.live?.ready) {
      this.ensureLive()?.then?.(() => {
        if (this.healthRepair?.checkId === checkId) this.scheduleCumulativePreview();
      }, () => {});
    }
    this.healthRepair = { checkId, repair, worldId: this.currentWorldId };
    this.renderHealthRepair();
    return true;
  }

  /** The pending stroke a health finding prepared, if it is still pending. */
  pendingRepair(checkId) {
    return (this.pendingEdits.elevation_nudges || []).find(row =>
      row?.guided_repair?.prepared && row.guided_repair.checkId === checkId) || null;
  }

  renderHealthRepair() {
    const host = document.getElementById('sculpt-health-repair');
    if (!host) return;
    // A repair belongs to the world it was asked for in.
    if (this.healthRepair && this.healthRepair.worldId !== this.currentWorldId) this.healthRepair = null;
    const shown = this.healthRepair;
    const pending = shown ? this.pendingRepair(shown.checkId) : null;
    // Undo after Discard brings the stroke, and so the repair, back.
    if (shown?.discarded && pending) shown.discarded = false;
    const open = Boolean(shown && (pending || shown.discarded));
    // The sheet scrolls whole while the card is open (world-workspace.css).
    document.getElementById('editor-toolbar')?.classList.toggle('sculpt-repair-open', open);
    if (!open) {
      host.hidden = true;
      host.replaceChildren();
      if (shown && !pending) this.healthRepair = null;
      return;
    }
    const repair = shown.repair || {};
    const said = field => globalThis.AtlasInterfaceLanguage?.say(repair.i18n?.[field], repair[field]) ?? repair[field];
    const title = document.createElement('strong');
    title.textContent = said('title') || editorText('Repair');
    const body = document.createElement('p');
    body.textContent = shown.discarded
      ? editorText('Discarded. Nothing was changed; Undo brings the stroke back.')
      : `${said('guidance') || ''} ${editorText('It is a pending edit: nothing has been changed yet.')}`.trim();
    host.replaceChildren(title, body);
    if (!shown.discarded) {
      const actions = document.createElement('div');
      actions.className = 'sculpt-health-repair-actions';
      const button = (action, label) => {
        const control = document.createElement('button');
        control.type = 'button';
        control.className = action === 'apply' ? 'btn btn-secondary btn-sm' : 'btn btn-ghost btn-sm';
        control.dataset.healthRepair = action;
        control.textContent = label;
        return control;
      };
      actions.append(button('apply', editorText('Apply')),
        button('quick-look', editorText('Quick look')),
        button('discard', editorText('Discard')));
      host.append(actions);
    }
    host.hidden = false;
  }

  healthRepairAction(action) {
    const shown = this.healthRepair;
    if (!shown) return;
    if (action === 'discard') {
      const rows = this.pendingEdits.elevation_nudges || [];
      const index = rows.indexOf(this.pendingRepair(shown.checkId));
      if (index >= 0) this.removePendingOperation('elevation_nudges', index);
      this.healthRepair = { ...shown, discarded: true };
      this.renderHealthRepair();
      return;
    }
    if (action === 'quick-look') {
      const look = document.getElementById('sculpt-quick-look');
      if (look) look.open = true;
      document.getElementById('sculpt-open-preview')?.click();
      document.getElementById('btn-sculpt-quick-look')?.click();
      return;
    }
    if (action === 'apply') document.getElementById('btn-apply-resimulate')?.click();
  }

  persistPending() {
    const key = this.storageKey();
    if (!key) return;
    const count = (this.pendingEdits.elevation_nudges || []).length +
      (this.pendingEdits.feature_removals || []).length +
      (this.pendingEdits.custom_pois || []).length +
      (this.pendingEdits.region_briefs || []).length;
    const appliedChanged = this.appliedEditsChanged();
    const appliedDraft = appliedChanged
      ? this.appliedEdits : this._savedAppliedDraft;
    const appliedRevision = appliedChanged
      ? this.appliedRevision : this._savedAppliedRevision;
    if (!count && !appliedDraft
        && !this.history.length && !this.redoStack.length) {
      this.clearPersisted();
      return;
    }
    const saved = {
      pendingEdits: this.pendingEdits,
      history: this.history,
      redoStack: this.redoStack,
    };
    if (appliedDraft) {
      saved.appliedDraft = appliedDraft;
      saved.appliedRevision = appliedRevision;
    }
    const historyRevision = this._appliedLoaded
      ? this.appliedRevision : this._savedHistoryRevision;
    if (historyRevision != null) saved.historyRevision = historyRevision;
    // The undo steps travel with the draft so the two can never disagree,
    // and localStorage holds about five megabytes for the whole app: the
    // steps kept are bounded, oldest first. The session keeps them all.
    const HISTORY_STEPS = 100;
    const HISTORY_CHARS = 1500000;
    const keep = (globalThis.AtlasUndoDepth?.steps?.(HISTORY_STEPS) ?? HISTORY_STEPS);
    if (saved.history.length > keep) {
      saved.history = saved.history.slice(-keep);
    }
    let text = JSON.stringify(saved);
    if (text.length > HISTORY_CHARS && saved.history.length) {
      let over = text.length - HISTORY_CHARS;
      let drop = 0;
      while (over > 0 && drop < saved.history.length) {
        over -= JSON.stringify(saved.history[drop]).length + 1;
        drop += 1;
      }
      saved.history = saved.history.slice(drop);
      text = JSON.stringify(saved);
    }
    try {
      localStorage.setItem(key, text);
    } catch (_) {
      // Full: the pending edits matter more than their undo steps.
      try {
        text = JSON.stringify({ ...saved, history: [], redoStack: [] });
        localStorage.setItem(key, text);
      } catch (_error) {
        // A pending resimulation is safe once its draft is stored. Do not
        // resimulate on quit, or mistake lost undo history for lost work.
        if (count || appliedDraft) this._unsavedSculpt.set(key, text);
        else this._unsavedSculpt.delete(key);
        return;
      }
    }
    this._unsavedSculpt.delete(key);
  }

  clearPersisted() {
    const key = this.storageKey();
    this._unsavedSculpt.delete(key);
    if (key) localStorage.removeItem(key);
  }

  undo() {
    const operation = this.history.pop();
    if (!operation) return;
    if (operation.type === 'applied-change') {
      this.appliedEdits = structuredClone(operation.before);
      if (!this.appliedEdits.some(
        row => row.id === this.selectedAppliedEditId)) {
        this.selectedAppliedEditId = null;
      }
      this.renderAppliedEdits();
    } else if (operation.type === 'pending-remove') {
      const bucket = this.pendingEdits[operation.bucket] || [];
      bucket.splice(Math.min(operation.index, bucket.length), 0,
        structuredClone(operation.value));
    } else if (operation.type === 'pending-toggle') {
      const row = (this.pendingEdits[operation.bucket] || [])
        .find(item => item.id === operation.id);
      if (row) row.enabled = operation.before;
    } else if (operation.type === 'pending-replace') {
      const rows = this.pendingEdits[operation.bucket] || [];
      const index = rows.findIndex(item => item.id === operation.id);
      if (index >= 0) rows[index] = structuredClone(operation.before);
    } else if (operation.type === 'pending-group') {
      for (const part of [operation, operation.also].filter(Boolean)) {
        const ids = new Set((part.values || []).map(value => value.id));
        this.pendingEdits[part.bucket] = (this.pendingEdits[part.bucket] || [])
          .filter(row => !ids.has(row.id));
      }
    } else {
      const bucket = this.pendingEdits[operation.bucket] || [];
      const id = operation.value?.id;
      const index = id == null ? bucket.length - 1
        : bucket.findIndex(row => row.id === id);
      if (index >= 0) bucket.splice(index, 1);
    }
    this.redoStack.push(operation);
    this.releaseDragSelection();
    this.updateEditsBadge();
    this.renderFeatureSelection();
    this.syncPreviewOverlay();
    this.flashFeedback(this.historyFeedback(operation, 'undo'));
  }

  /* What an undo or redo step did, named: "Undid Raise · 3 more to undo"
     reads as the edit an author remembers making, where "the last pending
     edit" left them counting clicks. */
  historyFeedback(operation, direction) {
    const value = operation?.value || operation?.values?.[0] || operation?.after
      || operation?.before;
    const kind = operation?.type;
    let name = '';
    if (kind === 'applied-change') name = editorText('applied edits');
    else if (operation?.also?.bucket === 'feature_removals') name = editorText('River carve');
    else if (value?.mode === 'stroke') name = editorText(this.strokeToolName(value.tool));
    else if (value?.action === 'make_capital') name = capitalEditLabel(value);
    else if (value?.feature_action_label) name = value.feature_action_label;
    else if (value?.mode === 'island_move') name = this.islandMoveName(value);
    else if (value?.mode === 'archipelago') name = editorText('Archipelago');
    else if (value?.mode === 'protect') name = editorText(value.protection_scope === 'terrain' ? 'Preserve' : 'Protect');
    else if (operation?.bucket === 'region_briefs') name = editorText('Described region');
    const what = kind === 'pending-toggle'
      ? (direction === 'undo' ? editorText('Undid hiding or showing an edit') : editorText('Redid hiding or showing an edit'))
      : '';
    if (what) return what;
    if (!name) {
      return direction === 'undo' ? editorText('Undid the last pending edit')
        : editorText('Restored the last pending edit');
    }
    const steps = direction === 'undo' ? this.history.length : this.redoStack.length;
    const key = direction === 'undo'
      ? (kind === 'pending-remove' ? 'Brought back {name}' : 'Undid {name}')
      : (kind === 'pending-remove' ? 'Removed {name} again' : 'Redid {name}');
    const tail = steps
      ? ` · ${editorText(direction === 'undo' ? '{count} more to undo' : '{count} more to redo', { count: steps })}`
      : '';
    return editorText(key, { name }) + tail;
  }

  redo() {
    const operation = this.redoStack.pop();
    if (!operation) return;
    if (operation.type === 'applied-change') {
      this.appliedEdits = structuredClone(operation.after);
      this.renderAppliedEdits();
    } else if (operation.type === 'pending-remove') {
      const bucket = this.pendingEdits[operation.bucket] || [];
      const index = bucket.findIndex(row => row.id === operation.value?.id);
      if (index >= 0) bucket.splice(index, 1);
    } else if (operation.type === 'pending-toggle') {
      const row = (this.pendingEdits[operation.bucket] || [])
        .find(item => item.id === operation.id);
      if (row) row.enabled = !operation.before;
    } else if (operation.type === 'pending-replace') {
      const rows = this.pendingEdits[operation.bucket] || [];
      const index = rows.findIndex(item => item.id === operation.id);
      if (index >= 0) rows[index] = structuredClone(operation.after);
    } else if (operation.type === 'pending-group') {
      for (const part of [operation, operation.also].filter(Boolean)) {
        this.pendingEdits[part.bucket].push(...structuredClone(part.values || []));
      }
    } else {
      this.pendingEdits[operation.bucket].push(structuredClone(operation.value));
    }
    this.history.push(operation);
    this.releaseDragSelection();
    this.updateEditsBadge();
    this.renderFeatureSelection();
    this.syncPreviewOverlay();
    this.flashFeedback(this.historyFeedback(operation, 'redo'));
  }

  addElevationNudge(lat, lon, radiusKm, deltaM) {
    this.addTerrainOperation(lat, lon, {
      mode: 'delta',
      label: deltaM > 0 ? 'peak' : 'depression',
      radius_km: radiusKm,
      delta_m: deltaM,
    });
  }

  addCataclysmEdits(operations) {
    // One physical event and one undo, even when the ordinary brush mirrors strokes.
    const bucket = 'elevation_nudges';
    const values = operations.map(operation => window.AtlasSculptPreview.prepareOperation(bucket, operation));
    this.pendingEdits[bucket].push(...values);
    this.history.push({type: 'pending-group', bucket, values: structuredClone(values)});
    this.redoStack = [];
    this.updateEditsBadge();
    this.renderPendingList();
  }

  addTerrainOperation(lat, lon, options) {
    const operation = Object.assign({
      lat: lat,
      lon: lon,
    }, options);
    if (this.guidedRepair) {
      operation.guided_repair = structuredClone(this.guidedRepair);
      this.guidedRepair = null;
    }
    if (window.AtlasSculptPreview?.isCrater?.(operation)) {
      // A crater is a stroke of one centre; a caldera moves onto the
      // highest ground within its rim, as the terrain now stands.
      let centre = { lat: operation.lat, lon: operation.lon };
      if (operation.crater_kind === 'caldera') {
        const peak = this.live?.summitNear?.(centre.lat, centre.lon,
          window.AtlasSculptPreview.craterRimKm(operation));
        if (peak) {
          centre = { lat: Math.round(peak.lat * 10000) / 10000,
            lon: Math.round(peak.lon * 10000) / 10000 };
        }
      }
      operation.lat = centre.lat;
      operation.lon = centre.lon;
      operation.path = [{ lat: centre.lat, lon: centre.lon }];
    }
    if (window.AtlasSculptPreview?.isStamp?.(operation)
        || window.AtlasSculptPreview?.isMeasured?.(operation)) {
      // A stamp is a stroke of one centre too. Its draft gives way to the
      // edit, and stays away until the pointer moves on.
      operation.path = [{ lat: operation.lat, lon: operation.lon }];
      this._stampHeldAt = this._pointerClient ? { ...this._pointerClient } : null;
      this.live?.dropDraft?.();
      if (window.AtlasSculptPreview?.isMeasured?.(operation)) this._landformSeed = null;
    }
    const label = operation.label || operation.mode || 'terrain edit';
    delete operation.label;
    const prepared = this.recordOperation('elevation_nudges', operation);
    const mirrored = this.keepMirrored('elevation_nudges', prepared);
    const place = editorPlaceWords(lat, lon, 1);
    this.flashFeedback(mirrored
      ? editorText('Added pending {label} at {place} and its mirror image', { label, place })
      : editorText('Added pending {label} at {place}', { label, place }));
  }

  currentPlanetRadiusKm() {
    const world = editorAppBridge().state?.activeWorldData || {};
    const candidates = [
      world.planet_radius_km,
      world.resolved_config?.radius_km,
      world.manifest?.resolved_config?.radius_km,
      world.summary?.planet?.radius_km,
    ];
    return candidates.map(Number).find(value => Number.isFinite(value) && value > 0)
      || null;
  }

  currentRevision() {
    return String(editorAppBridge().state?.activeWorldData?.active_revision || 'legacy');
  }

  operationIndexNearPointer(event, coordinate) {
    const operations = this.pendingEdits.elevation_nudges || [];
    const img = document.getElementById('active-map-img');
    if (!coordinate || !img || !operations.length || !window.AtlasMapGeometry) {
      return null;
    }
    const frame = editorAppBridge().currentGeoFrame?.() || null;
    const rect = window.AtlasMapGeometry.geoRectForImage(img, frame);
    if (!rect) return null;
    let closest = null;
    let distance = 15;
    operations.forEach((operation, index) => {
      const point = window.AtlasMapGeometry.latLonToPoint(
        rect, Number(operation.lat), Number(operation.lon));
      const rawX = Math.abs(event.clientX - point.x);
      const dx = Math.min(rawX, Math.abs(rawX - rect.width));
      const candidate = Math.hypot(dx, event.clientY - point.y);
      if (candidate < distance) {
        distance = candidate;
        closest = index;
      }
    });
    return closest;
  }

  renderPendingList() {
    const list = document.getElementById('sculpt-pending-list');
    if (!list || !window.AtlasSculptPreview) return;
    list.replaceChildren();
    const preview = window.AtlasSculptPreview;
    const planet = this.live?.grid?.radiusKm || this.currentPlanetRadiusKm();
    /* Every row gets the same two small controls: hide it (keeps it, shows
       the terrain without it) and remove it. Both are undoable. */
    const actions = (item, index, bucket, enabled) => {
      const toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.className = 'sculpt-pending-action';
      if (bucket === 'elevation_nudges') {
        toggle.dataset.sculptToggle = String(index);
        toggle.textContent = enabled ? editorText('Hide') : editorText('Show');
        toggle.setAttribute('aria-pressed', String(!enabled));
        toggle.title = enabled
          ? editorText('Leave this edit out without deleting it')
          : editorText('Put this edit back');
        item.appendChild(toggle);
      }
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'sculpt-pending-action is-remove';
      remove.dataset.sculptRemove = String(index);
      remove.dataset.sculptBucket = bucket;
      remove.textContent = '×';
      remove.setAttribute('aria-label', editorText('Remove this pending edit'));
      remove.title = editorText('Remove this pending edit (Undo brings it back)');
      item.appendChild(remove);
    };
    // Each row's words in the reader's language: the pieces between the
    // " · " are messages of their own, so English reads as it always did.
    // The kinds (operationKind) and tool names are catalog messages too.
    (this.pendingEdits.elevation_nudges || []).forEach((operation, index) => {
      const item = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.sculptOperation = String(index);
      button.dataset.sculptGlyph = preview.operationGlyph(operation);
      button.classList.toggle('is-selected', this.selectedOperationIndex === index);
      const enabled = operation.enabled !== false;
      item.classList.toggle('is-disabled', !enabled);
      button.setAttribute('aria-pressed', String(this.selectedOperationIndex === index));
      if (operation.source_feature_id) {
        button.textContent = `${index + 1} · ${operation.feature_action_label || editorText('Reshape feature')} · `
          + editorText('exact {type} footprint', { type: editorText(operation.feature_type || 'terrain') });
        button.title = editorText('Highlight this feature-shaped terrain edit');
      } else if (operation.mode === 'built_island') {
        button.textContent = `${index + 1} · ${editorText('Built island')}`
          + (operation.name ? ` · ${operation.name}` : '')
          + ` · ${editorText('{count} corners', { count: operation.polygon?.length || 0 })}`
          + ` · ${editorText('{height} above the sea', {
            height: editorDisplayUnit('length-m', Number(operation.height_m ?? 4), 0) })}`;
        button.title = editorText('Show the built island');
      } else if (operation.mode === 'mountain_guide') {
        button.textContent = `${index + 1} · ${editorText('Mountain guide · {count} strokes', {
          count: (operation.strokes || []).length })}`;
        button.title = editorText('The plates build their own ranges where you marked mountains');
      } else if (operation.mode === 'plate_motion') {
        button.textContent = `${index + 1} · ${editorText('Plate {plate} drifts {bearing}° at {speed} cm/yr', {
          plate: Number(operation.plate) + 1, bearing: Math.round(Number(operation.bearing_deg)),
          speed: operation.speed_cm_yr })}`;
        button.title = editorText('Every boundary this plate shares is rebuilt from its new motion');
      } else if (operation.mode === 'island_move') {
        button.textContent = `${index + 1} · ${this.islandMoveName(operation)}`
          + ` · ${editorDisplayUnit('area-km2', Number(operation.area_km2 || 0), 0)}`
          + ` · ${this.islandMoveSummary(operation)}`;
        button.title = editorText('Show where the island goes');
      } else if (operation.mode === 'fold') {
        // Painted on a continent or region map: one edit, folded into the
        // world's cells.
        const where = operation.made_on || {};
        const onRegion = where.map === 'region';
        const detailKm = Number(where.detail_km || 0);
        const detail = onRegion && detailKm < 1
          ? editorDisplayUnit('length-m', detailKm * 1000, 0)
          : editorDisplayUnit('distance-km', detailKm, 1);
        button.textContent = `${index + 1} · ${onRegion
          ? editorText('{tool} on the region map at {detail}', {
            tool: editorText(this.strokeToolName(operation.tool)), detail })
          : editorText('{tool} on continent {number} at {detail}', {
            tool: editorText(this.strokeToolName(operation.tool)), number: where.number, detail })}`
          + ` · ${editorText('{count} world cells', { count: (operation.fold?.cells || []).length })}`;
        button.title = onRegion
          ? editorText('Painted on a region map; its mean over each world cell is the world’s edit')
          : editorText('Painted on a continent map; its mean over each world cell is the world’s edit');
      } else if (operation.mode === 'level') {
        button.textContent = `${index + 1} · `
          + editorText('Level all land · plain rising to {height}',
            { height: editorDisplayUnit('length-m', Number(operation.target_m || 200), 0) });
        button.title = editorText('Every piece of land levelled; the coast and the sea stay');
      } else if (preview.isCrater?.(operation)) {
        button.textContent = `${index + 1} · ${this.craterLabel(operation)}`;
        button.title = editorText('Show the crater');
      } else if (preview.isStamp?.(operation)) {
        button.textContent = `${index + 1} · ${this.stampLabel(operation)}`;
        button.title = editorText('Show the stamp');
      } else if (preview.isMeasured?.(operation)) {
        button.textContent = `${index + 1} · ${this.landformLabel(operation)}`;
        button.title = editorText('Show the landform');
      } else if (operation.mode === 'stroke') {
        const modeName = preview.heightModeLabel(operation.height_mode, editorText);
        const toolName = modeName || editorText(this.strokeToolName(operation.tool));
        const length = planet && operation.path?.length > 1
          ? window.AtlasMapGeometry.pathDistanceKm(operation.path, planet) : 0;
        const change = modeName ? ` · ${editorDisplayUnit('length-m', operation.target_m, 2)}`
          : ['raise', 'lower', 'mountains', 'noise'].includes(operation.tool)
          ? ` · ${editorDisplayUnit('length-m',
            (operation.tool === 'lower' ? -1 : 1) * Number(operation.delta_m || 0), 0,
            { sign: operation.tool !== 'noise' })}`
          : ['flatten', 'land', 'sea'].includes(operation.tool)
            ? ` · ${editorText('to {height}', { height: editorDisplayUnit('length-m', Number(operation.target_m || 0), 0) })}`
            : operation.tool === 'reterrace'
              ? ` · ${editorDisplayUnit('length-m', operation.step_m, 1)}` : '';
        const filter = !operation.affect || operation.affect === 'all' ? ''
          : ` · ${operation.affect === 'land' ? editorText('land only')
            : operation.affect === 'sea' ? editorText('sea only') : `${operation.affect} only`}`;
        const filled = operation.fill === 'polygon';
        const woodland = this.isWoodlandTool(operation.tool)
          ? this.live?.woodlandAreaKm2?.(operation) : null;
        const painted = woodland === null || woodland === undefined ? ''
          : woodland > 0 ? ` · ${editorText('{area} of land', { area: editorDisplayUnit('area-km2', woodland, 0) })}`
            : ` · ${editorText('over the sea, changes nothing')}`;
        button.textContent = `${index + 1} · ${toolName} · `
          + (operation.fill === 'whole' ? editorText('Whole map')
            : filled ? editorText('filled polygon, {count} corners', { count: operation.path?.length || 0 })
            + ` · ${operation.polygon_falloff === 'inward-v1' ? editorText('inward feather') : editorText('hard edge')}`
            : (length >= 1 ? editorText('{length} stroke', { length: editorDisplayUnit('distance-km', length, 0) })
              : editorText('one dab'))
              + ` · ${editorText('{size} brush', { size: editorDisplayUnit('distance-km', operation.radius_km || 0, 0) })}`)
          + change + painted + filter + (operation.keep_coast ? ` · ${editorText('coast kept')}` : '');
        button.title = operation.fill === 'whole' ? editorText('Whole map')
          : filled ? editorText('Show the polygon it fills') : editorText('Show where this stroke ran');
        if (woodland !== null && woodland !== undefined) {
          item.classList.add('is-woodland', `is-${operation.tool}`);
          item.dataset.woodlandKm2 = String(Math.round(woodland));
          const values = { title: button.title, ...editorButtonNames() };
          button.title = operation.tool === 'forest'
            ? editorText('{title}. The hatching on the map is this forest; the woodland itself grows after {review}.', values)
            : editorText('{title}. The hatching on the map is this clearing; the woodland itself grows after {review}.', values);
        }
      } else if (preview.isRange(operation)) {
        const nodes = preview.rangeNodes(operation);
        const run = planet ? preview.rangeLengthKm(operation, planet) : 0;
        const word = this.trailNodeWord(operation.delta_m);
        button.textContent = `${index + 1} · ${editorText(preview.operationKind(operation))} · `
          + (word === 'peak' ? editorText('{count} peaks', { count: nodes.length })
            : editorText('{count} points', { count: nodes.length }))
          + `${run ? ` · ${editorText('{length} long', { length: editorDisplayUnit('distance-km', run, 0) })}` : ''}`
          + ` · ${editorText('{width} wide', { width: editorDisplayUnit('distance-km', operation.radius_km || 0, 0) })}`
          + ` · ${editorDisplayUnit('length-m', Number(operation.delta_m || 0), 0,
            { sign: true })}`;
        button.title = editorText('Highlight drawn range {number}', { number: index + 1 });
      } else if (operation.mode === 'archipelago') {
        button.textContent = `${index + 1} · ${editorText('Archipelago')} · `
          + editorText('{count} islands', { count: Number(operation.count || 0) })
          + ` · ${this.archipelagoLookLabel(operation.look)}`;
        button.title = editorText('Show the archipelago on the map');
      } else {
        const kind = operation.protection_scope === 'terrain' ? editorText('preserve saved terrain')
          : editorText(preview.operationKind(operation));
        const aspect = Number(operation.aspect || 1);
        const delta = Number(operation.delta_m || 0);
        const bearing = Number(operation.bearing_deg || 0);
        const strength = Number(operation.strength || 0);
        const irregularity = Number(operation.irregularity || 0);
        const elevationText = operation.mode === 'island'
          ? ` · ${editorText('summit {height}', { height: editorDisplayUnit('length-m', delta, 0) })}`
            + (operation.shape === 'ring' ? ` · ${editorText('ring')}` : '')
            + (operation.crisp === true ? ` · ${editorText('exact shape')}` : '')
            + (operation.overwrite === true ? ` · ${editorText('overwrites')}` : '')
          : operation.mode === 'built_island'
            ? (operation.crisp === true ? ` · ${editorText('straight edges')}` : '')
          : delta ? ` · ${editorDisplayUnit(
            'length-m', delta, 0, { sign: true })}` : '';
        const blend = Number(operation.blend_km || 0);
        button.textContent = `${index + 1} · ${kind} · `
          + (Array.isArray(operation.polygon) ? editorText('{count}-corner shape', { count: operation.polygon.length })
            : editorDisplayUnit('distance-km', operation.radius_km || 0, 0))
          + (blend > 0 ? ` · ${editorText('soft edge {size}', { size: editorDisplayUnit('distance-km', blend, 0) })}` : '')
          + `${aspect > 1 || irregularity > 0
            ? ` · ${editorDecimal(aspect.toFixed(2))}× @ ${Math.round(bearing)}°` : ''}`
          + `${irregularity > 0
            ? ` · ${editorText('coast {percent}%', { percent: Math.round(irregularity * 100) })}` : ''}`
          + elevationText;
        button.title = editorText('Highlight pending terrain edit {number}', { number: index + 1 })
          + `${strength ? ` · ${editorText('{percent}% strength', { percent: Math.round(strength * 100) })}` : ''}`;
      }
      item.appendChild(button);
      if (operation.mode === 'built_island') {
        item.classList.add('is-built-island');
        item.append(...this.builtIslandButtons({ bucket: 'pending', id: operation.id }));
      }
      if (operation.mode === 'island_move') {
        item.append(...this.islandMoveButtons({ bucket: 'pending', id: operation.id }));
      }
      actions(item, index, 'elevation_nudges', enabled);
      list.appendChild(item);
    });
    (this.pendingEdits.region_briefs || []).forEach((described, index) => {
      const item = document.createElement('li');
      item.className = 'region-brief-pending';
      const description = document.createElement('span');
      const detail = document.createElement('small');
      description.textContent = editorText('Described region · {name}', { name: described.name || editorText('unnamed') });
      const terrain = this.regionTerrain.get(described.id)?.length;
      detail.textContent = `“${String(described.text || '')}”`
        + ` · ${terrain ? editorText('moves the ground (shown live)') : editorText('kept as written')}`;
      item.append(description, detail);
      actions(item, index, 'region_briefs', true);
      list.appendChild(item);
    });
    (this.pendingEdits.feature_removals || []).forEach((operation, index) => {
      const item = document.createElement('li');
      item.className = 'feature-removal-pending';
      const label = capitalEditLabel(operation) || lakeFillLabel(operation) || this.riverLineActionLabel(operation) || (
        operation.action === 'replace'
          ? editorText('Replace {name}', { name: operation.feature_name || editorText('biome patch') })
          : editorText('Remove {name}', { name: operation.feature_name || editorText('generated feature') }));
      const description = document.createElement('span');
      const detail = document.createElement('small');
      description.textContent = label;
      // A drawn route names its kind in lower case in English; a translated
      // kind keeps its own capitals (German nouns).
      const routeKind = label => (editorText(label) === label ? label.toLowerCase() : editorText(label));
      const origin = { blank_canvas: 'from your drawing', geojson: 'from your imported GeoJSON',
        azgaar: 'from your imported Azgaar map' }[operation.origin];
      detail.textContent = operation.domain === 'ecology'
        ? editorText('{count} cells · classification boundary · terrain and climate unchanged', { count: operation.feature_changed_cells || 0 })
        : operation.domain === 'civilization'
          ? editorText('settlement change · roads, realms, names and maps rebuild')
        : this.riverLineApi()?.isLine(operation)
          ? editorText('{count} points · river line · the water re-runs, the terrain stays', { count: operation.points?.length || 0 })
        : operation.feature_type === 'realm' && operation.action === 'assign'
          ? editorText('{count} cells of ground · from the Nations panel · the peoples rebuild', { count: operation.feature_changed_cells || 0 })
        : operation.action === 'draw' && ROUTE_TYPES.includes(operation.feature_type)
          ? `${editorText('{count} points', { count: operation.points?.length || 0 })} · ${routeKind(operation.feature_type === 'sea_lane'
            ? 'Sea lane' : WATERWORKS.includes(operation.feature_type) ? ROUTE_KIND_LABELS[operation.feature_type]
              : ROUTE_KIND_LABELS[operation.road_class]
              || (operation.feature_type === 'railway' ? 'Railway' : 'Road'))}`
            + (origin ? ` · ${editorText(origin)}` : '')
            + ` · ${editorText('author canon, the peoples rebuild')}`
        : `${operation.domain || editorText('world')} · ${editorText('applied during re-simulation')}`;
      item.append(description, detail);
      actions(item, index, 'feature_removals', true);
      list.appendChild(item);
    });
    // With nothing pending, the review says so rather than show a bare list.
    const empty = document.getElementById('sculpt-pending-empty');
    if (empty) empty.hidden = list.children.length > 0 || this.unbuiltPinCount() > 0;
  }

  strokeToolName(stroke) {
    return ({
      raise: 'Raise', lower: 'Lower', smooth: 'Smooth', weather: 'Wear', erode: 'Erode', shore: 'Smooth coast', flatten: 'Flatten',
      noise: 'Roughen', mountains: 'Mountains', coast: 'Coast',
      land: 'Paint land', sea: 'Paint sea', terrace: 'Terrace',
      deterrace: 'Deterrace', reterrace: 'Re-terrace',
      cliff: 'Cliff', canyon: 'Canyon', mesa: 'Mesa',
      forest: 'Forest', clearing: 'Clearing', move_island: 'Move island',
      crater: 'Crater', stamp: 'Stamp', coast_lasso: 'Coast lasso',
      landform: 'Landform', island_outline: 'Island outline',
    })[stroke] || 'Stroke';
  }

  pathMarkup(segments, plate, className) {
    const local = { left: 0, top: 0, width: plate.width, height: plate.height };
    return segments.map(segment => {
      const points = segment.map(point => {
        const projected = window.AtlasMapGeometry.latLonToPoint(
          local, point.lat, point.lon);
        return `${projected.x.toFixed(2)},${projected.y.toFixed(2)}`;
      }).join(' ');
      return `<polyline class="${className}" points="${points}"></polyline>`;
    }).join('');
  }

  /** Markers on every clicked peak; the crest line between them. */
  rangeMarkup(operation, index, plate, options = {}) {
    const preview = window.AtlasSculptPreview;
    const planet = this.currentPlanetRadiusKm();
    const local = { left: 0, top: 0, width: plate.width, height: plate.height };
    const nodes = preview.rangeNodes(operation);
    const kind = preview.operationKind(operation);
    const classes = ['sculpt-operation', 'is-range', `is-${kind}`];
    if (options.prospective) classes.push('is-prospective');
    if (options.applied) classes.push('is-applied', 'is-selected');
    if (operation.enabled === false) classes.push('is-disabled');
    if (!options.prospective && (this.selectedOperationIndex === index
        || this.hoverOperationIndex === index)) classes.push('is-selected');
    const markers = nodes.map((node, order) => {
      const point = window.AtlasMapGeometry.latLonToPoint(
        local, Number(node.lat), Number(node.lon));
      const authored = preview.nodeHeight(node.height_m) !== null;
      const label = order === 0 && !options.prospective && index >= 0
        ? String(index + 1) : String(order + 1);
      return this.markerMarkup(point, label, { node: authored ? 'authored' : 'plain', radius: 6 });
    }).join('');
    return `<g class="${classes.join(' ')}">`
      + this.pathMarkup(preview.rangeSegments(operation, planet, 2), plate,
        'sculpt-footprint is-affected')
      + this.pathMarkup(preview.rangeSegments(operation, planet, 1), plate,
        'sculpt-footprint is-nominal')
      + this.pathMarkup(preview.crestSegments(operation), plate, 'sculpt-crest')
      + `${markers}</g>`;
  }

  /** A painted stroke: its line, and its reach at both ends, drawn only
      while it is hovered or selected -- the live terrain already shows it. */
  strokeMarkup(operation, index, plate) {
    // A forest or clearing moves no ground, so the live terrain cannot show
    // it; its footprint stays drawn until it is applied.
    if ((operation.tool === 'forest' || operation.tool === 'clearing')
        && !(this.selectedOperationIndex === index || this.hoverOperationIndex === index)) {
      return this.woodlandMarkup(operation, plate);
    }
    if (!(this.selectedOperationIndex === index || this.hoverOperationIndex === index)) {
      return '';
    }
    const preview = window.AtlasSculptPreview;
    const planet = this.live?.grid?.radiusKm || this.currentPlanetRadiusKm();
    const path = (operation.path || []).map(node => ({
      lat: Number(node.lat), lon: Number(node.lon) }));
    if (!path.length || !planet) return '';
    const kind = ({ raise: 'raise', mountains: 'raise', land: 'raise',
      lower: 'lower', sea: 'lower' })[operation.tool] || 'smooth';
    return `<g class="sculpt-operation is-stroke is-${kind} is-selected">`
      + `${this.strokeOutlineMarkup(operation, path, planet, plate)}</g>`;
  }

  /** A crater: its rim, how far its apron reaches, and its centre. */
  craterMarkup(operation, index, plate, options = {}) {
    const preview = window.AtlasSculptPreview;
    const planet = this.live?.grid?.radiusKm || this.currentPlanetRadiusKm();
    const lat = Number(operation.path?.[0]?.lat ?? operation.lat);
    const lon = Number(operation.path?.[0]?.lon ?? operation.lon);
    if (!planet || !Number.isFinite(lat) || !Number.isFinite(lon)) return '';
    const rim = { lat, lon, radius_km: preview.craterRimKm(operation) };
    const classes = ['sculpt-operation', 'is-lower', 'is-crater'];
    if (options.prospective) classes.push('is-prospective');
    if (options.applied) classes.push('is-applied', 'is-selected');
    if (operation.enabled === false) classes.push('is-disabled');
    if (!options.prospective && (this.selectedOperationIndex === index
        || this.hoverOperationIndex === index)) classes.push('is-selected');
    const centre = window.AtlasMapGeometry.latLonToPoint(
      { left: 0, top: 0, width: plate.width, height: plate.height }, lat, lon);
    const label = options.prospective ? 'C' : options.applied ? 'A' : String(index + 1);
    return `<g class="${classes.join(' ')}">`
      + this.pathMarkup(preview.footprintSegments(rim, planet, preview.CRATER_REACH), plate,
        'sculpt-footprint is-affected')
      + this.pathMarkup(preview.footprintSegments(rim, planet, 1), plate,
        'sculpt-footprint is-nominal')
      + this.markerMarkup(centre, label) + '</g>';
  }

  /** A stamp's shape, size, blend and height, in the Edits list's words. */
  stampLabel(operation) {
    const shape = operation.stamp_shape === 'image'
      ? (operation.stamp_image?.name || editorText('Your image'))
      : editorText(window.AtlasSculptPreview?.STAMP_SHAPE_INFO?.[operation.stamp_shape]?.label
        || 'Volcano');
    const across = editorDisplayUnit('distance-km', 2 * Number(operation.radius_km || 0), 0);
    return [editorText('Stamp'), shape, editorText('{size} across', { size: across }),
      editorText(STAMP_BLEND_NAMES[operation.stamp_blend] || 'Add'),
      editorDisplayUnit('length-m', Number(operation.delta_m || 0), 0, { sign: true })].join(' · ');
  }

  /** A stamp: the square it is laid on, turned as it is, and its centre. */
  stampMarkup(operation, index, plate, options = {}) {
    const preview = window.AtlasSculptPreview;
    const geometry = window.AtlasMapGeometry;
    const planet = this.live?.grid?.radiusKm || this.currentPlanetRadiusKm();
    const lat = Number(operation.path?.[0]?.lat ?? operation.lat);
    const lon = Number(operation.path?.[0]?.lon ?? operation.lon);
    if (!planet || !Number.isFinite(lat) || !Number.isFinite(lon)) return '';
    const image = operation.stamp_shape === 'image' ? operation.stamp_image : null;
    const longer = image ? Math.max(image.width, image.height) : 1;
    const ex = image ? image.width / longer : 1;
    const ey = image ? image.height / longer : 1;
    const reach = Number(operation.radius_km || 0) * Math.hypot(ex, ey) / planet * 180 / Math.PI;
    const corner = Math.atan2(ex, ey) * 180 / Math.PI;
    const turn = Number(operation.bearing_deg || 0);
    const corners = [corner, 180 - corner, 180 + corner, 360 - corner].map(angle => {
      const point = geometry.destinationPoint({ lat, lon }, turn + angle, reach, planet);
      return { lat: point.lat, lon: point.lon };
    });
    const classes = ['sculpt-operation', Number(operation.delta_m || 0) >= 0 ? 'is-raise' : 'is-lower',
      'is-stamp'];
    if (options.prospective) classes.push('is-prospective');
    if (operation.enabled === false) classes.push('is-disabled');
    if (!options.prospective && (this.selectedOperationIndex === index
        || this.hoverOperationIndex === index)) classes.push('is-selected');
    const centre = geometry.latLonToPoint(
      { left: 0, top: 0, width: plate.width, height: plate.height }, lat, lon);
    const label = options.prospective ? 'S' : String(index + 1);
    return `<g class="${classes.join(' ')}">`
      + this.pathMarkup(preview.footprintSegments({ polygon: corners }, planet, 1), plate,
        'sculpt-footprint is-nominal')
      + this.markerMarkup(centre, label) + '</g>';
  }

  /** A measured landform or island outline, in the Edits list's words. */
  landformLabel(operation) {
    const library = globalThis.AtlasLandformLibrary;
    const island = operation.tool === 'island_outline';
    const entry = (island ? library?.islands : library?.landforms)
      ?.find(item => item.id === (island ? operation.island : operation.landform));
    const across = editorDisplayUnit('distance-km',
      Math.max(Number(operation.width_km) || 0, Number(operation.height_km) || 0), 0);
    const blend = operation.stamp_blend === 'raise' ? editorText('Raise')
      : operation.stamp_blend === 'lower' ? editorText('Lower')
        : operation.stamp_blend === 'max' ? editorText('Max (raise only)')
          : operation.stamp_blend === 'min' ? editorText('Min (cut only)')
            : editorText('Replace');
    return [editorText(island ? 'Island outline' : 'Landform'), entry?.name || '',
      editorText('{size} across', { size: across }), island ? '' : blend].filter(Boolean).join(' · ');
  }

  /** The rectangle a measured landform or island occupies, turned as it is. */
  landformMarkup(operation, index, plate, options = {}) {
    const preview = window.AtlasSculptPreview;
    const geometry = window.AtlasMapGeometry;
    const planet = this.live?.grid?.radiusKm || this.currentPlanetRadiusKm();
    const lat = Number(operation.path?.[0]?.lat ?? operation.lat);
    const lon = Number(operation.path?.[0]?.lon ?? operation.lon);
    const halfW = Number(operation.width_km) / 2;
    const halfH = Number(operation.height_km) / 2;
    if (!planet || !Number.isFinite(lat) || !Number.isFinite(lon) || !(halfW > 0) || !(halfH > 0)) return '';
    const reach = Math.hypot(halfW, halfH) / planet * 180 / Math.PI;
    const corner = Math.atan2(halfW, halfH) * 180 / Math.PI;
    const turn = Number(operation.bearing_deg || 0);
    const corners = [corner, 180 - corner, 180 + corner, 360 - corner].map(angle => {
      const point = geometry.destinationPoint({ lat, lon }, turn + angle, reach, planet);
      return { lat: point.lat, lon: point.lon };
    });
    const kind = ['lower', 'min'].includes(operation.stamp_blend) ? 'is-lower' : 'is-raise';
    const classes = ['sculpt-operation', kind, 'is-stamp'];
    if (options.prospective) classes.push('is-prospective');
    if (operation.enabled === false) classes.push('is-disabled');
    if (!options.prospective && (this.selectedOperationIndex === index
        || this.hoverOperationIndex === index)) classes.push('is-selected');
    const centre = geometry.latLonToPoint(
      { left: 0, top: 0, width: plate.width, height: plate.height }, lat, lon);
    const label = options.prospective ? 'L' : String(index + 1);
    return `<g class="${classes.join(' ')}">`
      + this.pathMarkup(preview.footprintSegments({ polygon: corners }, planet, 1), plate,
        'sculpt-footprint is-nominal')
      + this.markerMarkup(centre, label) + '</g>';
  }

  /** A crater's kind and size, in the Edits list's words. */
  craterLabel(operation) {
    const kind = ({ caldera: 'Caldera', impact: 'Impact crater', maar: 'Maar' })[operation.crater_kind]
      || 'Crater';
    const across = editorDisplayUnit('distance-km',
      2 * window.AtlasSculptPreview.craterRimKm(operation), 0);
    return `${editorText(kind)} · ${editorText('{size} across', { size: across })}`
      + (operation.keep_lake ? ` · ${editorText('keeps a lake when rain allows')}` : '');
  }

  /** A stroke's line and its reach at both ends, or a filled polygon's edge. */
  strokeOutlineMarkup(operation, path, planet, plate) {
    const preview = window.AtlasSculptPreview;
    if (operation.fill === 'polygon') {
      return this.pathMarkup(preview.footprintSegments({ polygon: path }, planet, 1),
        plate, 'sculpt-footprint is-nominal');
    }
    const line = path.length > 1
      ? this.pathMarkup(window.AtlasMapGeometry.greatCircleSegments(path, 1.5),
        plate, 'sculpt-crest') : '';
    const ends = [path[0], path[path.length - 1]].map(node =>
      this.pathMarkup(preview.footprintSegments(
        { lat: node.lat, lon: node.lon, radius_km: operation.radius_km }, planet, 1),
      plate, 'sculpt-footprint is-nominal')).join('');
    return line + ends;
  }

  /** A straight line being dragged out: the line and the brush at each end. */
  lineGestureMarkup(plate) {
    const gesture = this.gesture;
    const planet = this.live?.grid?.radiusKm || this.currentPlanetRadiusKm();
    if (!gesture?.anchor || !planet) return '';
    const path = this.straightLineNodes(gesture.anchor, gesture.current);
    const segments = window.AtlasMapGeometry.splitAtAntimeridian(path)
      .filter(segment => segment.length > 1);
    const kind = ({ raise: 'raise', mountains: 'raise', land: 'raise',
      lower: 'lower', sea: 'lower' })[gesture.template?.tool] || 'smooth';
    const ends = [path[0], path[path.length - 1]].map(node =>
      this.pathMarkup(window.AtlasSculptPreview.footprintSegments(
        { lat: node.lat, lon: node.lon, radius_km: gesture.template?.radius_km }, planet, 1),
      plate, 'sculpt-footprint is-nominal')).join('');
    return `<g class="sculpt-operation is-stroke is-${kind} is-prospective">`
      + `${this.pathMarkup(segments, plate, 'sculpt-crest')}${ends}</g>`;
  }

  /** A pending forest or clearing: its line and end caps, always on. */
  woodlandMarkup(operation, plate) {
    const planet = this.live?.grid?.radiusKm || this.currentPlanetRadiusKm();
    const path = (operation.path || []).map(node => ({
      lat: Number(node.lat), lon: Number(node.lon) }));
    if (!path.length || !planet) return '';
    return `<g class="sculpt-operation is-stroke is-${operation.tool}">`
      + `${this.strokeOutlineMarkup(operation, path, planet, plate)}</g>`;
  }

  /** A described region's outline, pending or being dragged out. */
  regionMarkup(region, plate, options = {}) {
    const preview = window.AtlasSculptPreview;
    const planet = this.currentPlanetRadiusKm() || this.live?.grid?.radiusKm;
    if (!region || !preview || !planet) return '';
    let segments;
    if (region.shape === 'polygon') {
      segments = preview.footprintSegments({ polygon: region.points || [] }, planet, 1);
      if (options.open && (region.points || []).length < 3) {
        segments = window.AtlasMapGeometry.splitAtAntimeridian(region.points || [])
          .filter(segment => segment.length > 1);
      }
    } else if (region.shape === 'circle') {
      segments = preview.footprintSegments(
        { lat: region.lat, lon: region.lon, radius_km: region.radius_km }, planet, 1);
    } else {
      const north = region.lat + region.lat_span_deg / 2;
      const south = region.lat - region.lat_span_deg / 2;
      const west = region.lon - region.lon_span_deg / 2;
      const east = region.lon + region.lon_span_deg / 2;
      const ring = [];
      const steps = 24;
      for (let k = 0; k <= steps; k += 1) ring.push({ lat: north, lon: west + (east - west) * k / steps });
      for (let k = 0; k <= steps; k += 1) ring.push({ lat: north + (south - north) * k / steps, lon: east });
      for (let k = 0; k <= steps; k += 1) ring.push({ lat: south, lon: east - (east - west) * k / steps });
      for (let k = 0; k <= steps; k += 1) ring.push({ lat: south - (south - north) * k / steps, lon: west });
      const wrapped = ring.map(point => ({
        lat: Math.max(-90, Math.min(90, point.lat)),
        lon: ((point.lon + 180) % 360 + 360) % 360 - 180,
      }));
      segments = window.AtlasMapGeometry.splitAtAntimeridian(wrapped)
        .filter(segment => segment.length > 1);
    }
    const centre = window.AtlasMapGeometry.latLonToPoint(
      { left: 0, top: 0, width: plate.width, height: plate.height },
      region.lat, region.lon);
    const label = String(options.label || '').replace(/&/g, '&amp;').replace(/</g, '&lt;');
    return `<g class="sculpt-region${options.prospective ? ' is-prospective' : ''}">`
      + this.pathMarkup(segments, plate, 'sculpt-region-outline')
      + (label ? this.pointMark(centre,
        `<text class="sculpt-marker-label sculpt-region-label">${label}</text>`) : '')
      + '</g>';
  }

  /** A kept area drawn where it now stands: carried, as the rebuild carries
      the ground it holds (island_moves._ride), by every enabled island move
      after it in the list whose island it lies on. */
  keptAreaWhereItStands(operation) {
    const engine = window.AtlasSculptEngine;
    if (operation?.mode !== 'protect' || !engine?.moveOf || operation.footprint != null) {
      return operation;
    }
    const list = [
      ...this.appliedEdits.filter(op => op.bucket === 'elevation_nudges'),
      ...(this.pendingEdits.elevation_nudges || []),
    ];
    const at = list.findIndex(op => op === operation
      || (op.id != null && String(op.id) === String(operation.id)));
    if (at < 0) return operation;
    let drawn = operation;
    for (const move of list.slice(at + 1)) {
      if (move.mode !== 'island_move' || move.enabled === false) continue;
      const middle = Number.isFinite(Number(drawn.lat)) ? drawn
        : window.AtlasSculptPreview?.shapeCentre?.(drawn.polygon) || {};
      const lat = Number(middle.lat);
      const lon = Number(middle.lon);
      if (!Number.isFinite(lat) || !Number.isFinite(lon)
          || !engine.moveHolds(move, lat, lon)) continue;
      const matrix = engine.moveOf(move);
      const carried = engine.movePoint(matrix, lat, lon);
      drawn = { ...drawn, lat: carried.lat, lon: carried.lon };
      if (Array.isArray(drawn.polygon)) {
        drawn.polygon = drawn.polygon.map(point => engine.movePoint(matrix, point.lat, point.lon));
      }
    }
    return drawn;
  }

  operationMarkup(operation, index, plate, options = {}) {
    const preview = window.AtlasSculptPreview;
    const radius = this.currentPlanetRadiusKm();
    if (!preview || !radius) return '';
    // A kept area on a moved island is drawn where the island took it.
    operation = this.keptAreaWhereItStands(operation);
    if (preview.isCrater?.(operation)) {
      return this.craterMarkup(operation, index, plate, options);
    }
    if (preview.isStamp?.(operation)) {
      return options.applied ? '' : this.stampMarkup(operation, index, plate, options);
    }
    if (preview.isMeasured?.(operation)) {
      return options.applied ? '' : this.landformMarkup(operation, index, plate, options);
    }
    if (operation.mode === 'stroke') {
      return options.prospective || options.applied ? ''
        : this.strokeMarkup(operation, index, plate);
    }
    // A stroke painted on a continent map is drawn there, at its detail.
    if (operation.mode === 'fold') return '';
    // Levelling has no place on the map: it is all of the land.
    if (operation.mode === 'level') return '';
    // A plate's motion is drawn by the Plate motion tool, as its arrow.
    if (operation.mode === 'plate_motion') return '';
    // A mountain guide is drawn by its own tool, stroke by stroke.
    if (operation.mode === 'mountain_guide') return '';
    if (operation.mode === 'island_move') {
      // The one being held is drawn with its handle instead.
      const held = this.islandMove?.target && String(this.islandMove.target.id) === String(operation.id);
      return held ? '' : this.islandMoveMarkup(operation, plate);
    }
    if (preview.isRange(operation)) {
      return this.rangeMarkup(operation, index, plate, options);
    }
    const kind = preview.operationKind(operation);
    // An exact footprint (a reshaped feature, or a kept river's valley) has
    // no nominal disc to draw: its equivalent radius is not where it reaches.
    const isExactFeature = String(operation.mode || '').startsWith('footprint_')
      || Boolean(operation.footprint);
    const nominal = isExactFeature ? '' : this.pathMarkup(
      preview.footprintSegments(operation, radius, 1), plate,
      'sculpt-footprint is-nominal');
    // A preserved disc with a soft edge shows where its blend band ends.
    const band = operation.mode === 'protect' && Number(operation.blend_km) > 0
      && !Array.isArray(operation.polygon)
      ? this.pathMarkup(preview.footprintSegments({ ...operation,
        radius_km: Number(operation.radius_km) + Number(operation.blend_km) }, radius, 1),
      plate, 'sculpt-footprint is-affected') : '';
    const affected = isExactFeature || operation.mode === 'protect'
      || operation.mode === 'built_island' ? band : this.pathMarkup(
      preview.footprintSegments(operation, radius, 2), plate,
      'sculpt-footprint is-affected');
    const axis = !isExactFeature && Number(operation.aspect || 1) > 1
      ? this.pathMarkup(preview.axisSegments(operation, radius), plate,
        'sculpt-axis') : '';
    const centre = window.AtlasMapGeometry.latLonToPoint(
      { left: 0, top: 0, width: plate.width, height: plate.height },
      Number(operation.lat), Number(operation.lon));
    const label = options.prospective || operation.mode === 'protect'
      || operation.mode === 'built_island'
      ? preview.operationGlyph(operation)
      : options.applied ? 'A' : String(index + 1);
    const classes = ['sculpt-operation', `is-${kind}`];
    if (options.prospective) classes.push('is-prospective');
    if (options.applied) classes.push('is-applied', 'is-selected');
    if (operation.enabled === false) classes.push('is-disabled');
    if (!options.prospective && (this.selectedOperationIndex === index
        || this.hoverOperationIndex === index)) classes.push('is-selected');
    const strength = Math.max(0.05, Math.min(1, Number(operation.strength ?? 1)));
    const opacity = (0.45 + strength * 0.55).toFixed(3);
    return `<g class="${classes.join(' ')}" style="--sculpt-opacity:${opacity}">`
      + `${affected}${nominal}${axis}`
      + this.markerMarkup(centre, label) + '</g>';
  }

  /** The numbers the gesture is stating, written next to the pointer. */
  gestureReadoutMarkup(plate) {
    if (!this.gesture || !this.pointerCoordinate) return '';
    const text = this.gestureNarration().split(' — ')[0];
    if (!text) return '';
    const point = window.AtlasMapGeometry.latLonToPoint(
      { left: 0, top: 0, width: plate.width, height: plate.height },
      this.pointerCoordinate.lat, this.pointerCoordinate.lon);
    // Written in screen pixels from the pointer, at the size it is read.
    const x = 14;
    const y = -14;
    // A polygon states its tool, its sides, its reach and its edge fade: on
    // one line that ran off the map and under the Planet card. The facts
    // are set a few to a line, the lines rising from the pointer.
    const lines = [];
    text.split(' · ').forEach(fact => {
      const last = lines.length - 1;
      if (last >= 0 && `${lines[last]} · ${fact}`.length <= GESTURE_READOUT_LINE_CHARS) {
        lines[last] += ` · ${fact}`;
      } else {
        lines.push(fact);
      }
    });
    const escape = value => value.replace(/&/g, '&amp;').replace(/</g, '&lt;');
    const spans = lines.map((line, index) => `<tspan x="${x}" dy="${index
      ? GESTURE_READOUT_LINE_EM : -(lines.length - 1) * GESTURE_READOUT_LINE_EM}em">${escape(line)}</tspan>`).join('');
    return this.pointMark(point,
      `<text class="sculpt-gesture-readout" x="${x}" y="${y}">${spans}</text>`, 'sculpt-gesture-at');
  }

  /* The readout is written on the pointer's right. Where that runs past the
     map's edge or under a card standing on the map, it goes on the left. */
  fitGestureReadout(svg) {
    const readout = svg.querySelector('.sculpt-gesture-at > .sculpt-gesture-readout');
    const view = document.getElementById('map-viewport')?.getBoundingClientRect();
    if (!readout || !view) return;
    const drawn = readout.getBoundingClientRect();
    const covers = rect => rect.width > 0 && rect.left < drawn.right && rect.right > drawn.left
      && rect.top < drawn.bottom && rect.bottom > drawn.top;
    const cards = [...document.querySelectorAll('#world-planet, .map-hd-card, .map-real-detail')]
      .filter(card => !card.hidden && card.offsetParent)
      .map(card => card.getBoundingClientRect());
    if (drawn.right <= view.right && !cards.some(covers)) return;
    const x = '-14';
    readout.setAttribute('text-anchor', 'end');
    readout.setAttribute('x', x);
    readout.querySelectorAll('tspan').forEach(span => span.setAttribute('x', x));
  }

  featureSelectionMarkup(plate) {
    const anchor = this.selectedFeature?.anchor;
    if (!anchor || !window.AtlasMapGeometry) return '';
    const latitude = Number(anchor.latitude);
    const longitude = Number(anchor.longitude);
    if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return '';
    const point = window.AtlasMapGeometry.latLonToPoint(
      { left: 0, top: 0, width: plate.width, height: plate.height },
      latitude, longitude);
    return `<g class="feature-selection-marker" aria-label="Selected feature" data-i18n-attrs="aria-label">`
      + this.pointMark(point, '<circle r="12"></circle><path d="M -18 0 H 18 M 0 -18 V 18"></path>'
        + '<circle class="feature-selection-core" r="3"></circle>') + '</g>';
  }

  /* The overlays placed at once while the Sculptor is open, where they
     must follow a gesture; closed, at the next frame, once however often
     they are asked for. A world's opening asked eleven times in one task,
     each a layout of the whole page forced between other writes. */
  placePreviewOverlay() {
    if (this.currentWorldId && document.getElementById('editor-toolbar')?.open) {
      this.syncPreviewOverlay();
      return;
    }
    if (this._placeOverlayFrame) return;
    this._placeOverlayFrame = this.nextFrame(() => {
      this._placeOverlayFrame = 0;
      this.syncPreviewOverlay();
    });
  }

  syncPreviewOverlay() {
    if (this._placeOverlayFrame) {
      // Placed now: the frame asked for would place them again.
      window.cancelAnimationFrame(this._placeOverlayFrame);
      this._frames?.delete(this._placeOverlayFrame);
      this._placeOverlayFrame = 0;
    }
    const svg = document.getElementById('sculpt-map-overlay');
    const delta = document.getElementById('sculpt-delta-overlay');
    const result = document.getElementById('sculpt-result-overlay');
    const featureOverlay = document.getElementById('feature-selection-overlay');
    const fitOverlay = document.getElementById('settlement-fit-overlay');
    const img = document.getElementById('active-map-img');
    if (!svg || !delta || !result || !featureOverlay || !img
        || !window.AtlasMapGeometry) return;
    const frame = editorAppBridge().currentGeoFrame?.() || null;
    const plate = window.AtlasMapGeometry.geoRectInLayout(img, frame);
    if (!plate || !(plate.width > 0) || !(plate.height > 0)) return;
    [svg, delta, result, featureOverlay, fitOverlay].filter(Boolean)
      .forEach(overlay => this.fitOverlay(overlay, plate));
    svg.setAttribute('viewBox', `0 0 ${plate.width.toFixed(3)} ${plate.height.toFixed(3)}`);

    // The selected feature's cross and pictures are the Sculptor's: they go
    // when it closes, as the live terrain and the staged places do. So do
    // the footprints of the edits waiting to be applied: they stay in the
    // pending list and come back when Sculpt opens again. Describe a region
    // keeps them while that tool is the one drawing, including after its
    // panel is closed so the clicks can reach the map.
    const open = Boolean(this.currentWorldId && (
      document.getElementById('editor-toolbar')?.open
      || this.regionPlaceOpen()
      || this.activeTool === 'region'));
    const footprints = open && this.previewVisible;
    const placed = footprints
      ? (this.pendingEdits.elevation_nudges || []).map((operation, index) =>
        this.operationMarkup(operation, index, plate)).join('') : '';
    const proposed = this.prospectiveOperation();
    const prospective = proposed
      ? this.operationMarkup(proposed, -1, plate, { prospective: true })
        + this.gestureReadoutMarkup(plate) : '';
    const selectedFeature = open ? this.featureSelectionMarkup(plate) : '';
    // These rasters come in degrees (equirectangular). Laid over the sheet
    // as they came they matched only the Stretched view; on any other
    // projection, or a turned sheet, the settlements' "fits here" land sat
    // away from the land it described. They are warped to the sheet first.
    const overlays = window.AtlasOverlayProjection;
    const showRaster = (image, src) => {
      if (overlays) { overlays.show(image, src, plate); return; }
      if (image.getAttribute('src') !== src) image.src = src;
      image.classList.remove('hidden');
    };
    if (fitOverlay) {
      const fit = this.settlementFitShown()
        && this.settlementFit?.key === this.settlementFitKey() ? this.settlementFit : null;
      if (fit?.overlay) {
        showRaster(fitOverlay, fit.overlay);
      } else {
        fitOverlay.classList.add('hidden');
      }
    }
    const staged = window.AtlasSculptLandmarks?.stagedPreview?.(
      this.pendingEdits, this.featurePreviewOverlays, this.featureActionId, { open });
    const suggestedLake = open && this.activeTool === 'lake-suggestions'
      && this.lakeSurvey?.revision === this.currentRevision() ? this.lakeSurvey.selected : null;
    const featureRaster = suggestedLake?.overlay || staged || (open ? this.selectedFeatureOverlay : null);
    if (featureRaster) {
      showRaster(featureOverlay, featureRaster);
    } else if (overlays) {
      overlays.clear(featureOverlay);
    } else {
      featureOverlay.removeAttribute('src');
      featureOverlay.classList.add('hidden');
    }
    const selectedApplied = this.appliedEdits.find(operation =>
      String(operation.id) === this.selectedAppliedEditId);
    const applied = footprints ? this.appliedEdits.filter(operation =>
      operation.bucket === 'elevation_nudges' && (operation === selectedApplied
        || (operation.mode === 'protect' && operation.enabled !== false)))
      .map(operation => this.operationMarkup(operation, -1, plate, { applied: true }))
      .join('') : '';
    // Described regions have always been saved and never drawn; an author
    // could not see where the words they wrote were meant to apply.
    const regions = footprints
      ? (this.pendingEdits.region_briefs || []).map(described =>
        this.regionMarkup(described, plate, { label: described.name || '' })).join('')
        + (this.drawnRealms || []).filter(realm => !realm.founded).map(realm =>
          this.regionMarkup(this.realmRegion(realm), plate, { label: realm.name })).join('')
      : '';
    const dragging = this.gesture?.phase === 'line'
      ? this.lineGestureMarkup(plate) + this.gestureReadoutMarkup(plate)
      : this.gesture?.phase === 'svg'
      ? (this.gesture.islands || []).map(points => (points.length >= 3
        ? this.regionMarkup({ shape: 'polygon', points, ...this.polygonCentre(points) }, plate, { prospective: true })
        : '')).join('') + this.gestureReadoutMarkup(plate)
      : this.gesture?.phase === 'shape'
      ? (this.regionFromGesture()
        ? this.regionMarkup(this.regionFromGesture(), plate, { prospective: true }) : '')
        + this.gestureReadoutMarkup(plate)
      : ['region', 'polygon', 'outline'].includes(this.gesture?.phase)
      ? this.regionMarkup(this.regionFromGesture(), plate, { prospective: true, open: true })
        + this.gestureReadoutMarkup(plate)
      : this.pendingRegion
        ? this.regionMarkup(this.pendingRegion, plate, { prospective: true })
        : '';
    // Roads waiting to be applied, and the one being drawn: drawn whatever
    // the projection, since the rebuild is what lays them on the map.
    const roads = footprints || (open && this.gesture?.phase === 'road')
      ? this.roadsMarkup(plate) : '';
    // The island the Move island tool holds, with its turning handle.
    const held = this.islandMove && this.activeTool === 'move-island'
      ? this.islandMoveMarkup(this.islandMove.record, plate, { held: true }) : '';
    // Every plate's arrow, while the Plate motion tool is in hand.
    const plates = this.plateMotionMarkup(plate);
    // The mountain guide's strokes, while its tool is in hand.
    const guides = this.mountainGuideMarkup(plate);
    svg.innerHTML = placed + regions + roads + prospective + dragging + applied + held
      + plates + guides + selectedFeature;
    svg.classList.toggle('hidden', !(placed || regions || roads || prospective || dragging
      || applied || held || plates || guides || selectedFeature));
    this.fitGestureReadout(svg);
    // The live layer replaces the server's pictures; they remain only as the
    // fallback for a world whose saved terrain could not be loaded.
    const live = Boolean(this.live?.ready);
    const showResult = !live && footprints
      && this.previewMode === 'result'
      && Boolean(this.cumulativePreview?.terrain_preview)
      && (this.pendingEdits.elevation_nudges || []).length > 0;
    const showDelta = !live && footprints
      && this.previewMode === 'current'
      && Boolean(this.cumulativePreview?.overlay)
      && (this.pendingEdits.elevation_nudges || []).length > 0;
    result.classList.toggle('hidden', !showResult);
    delta.classList.toggle('hidden', !showDelta);
    this.syncLandmarkOverlay(plate);
    this.layoutLive();
    this.scheduleBrushCursor();
  }

  refreshImmediatePreview() {
    this.syncPreviewOverlay();
    this.renderPreviewSummary();
    this.scheduleStampDraft();
  }

  /* A stamp shows on the live ground where it would land, under the
     pointer and while it is dragged out, before it is set down: the same
     record the click adds (sculpt-live showDraft). */
  scheduleStampDraft() {
    const drafting = this.activeTool === 'stamp' || this.activeTool === 'measured'
      || this.activeTool === 'island-outline';
    if (this._stampDraftFrame || (!this.live?.draft && !drafting)) return;
    this._stampDraftFrame = requestAnimationFrame(() => {
      this._stampDraftFrame = 0;
      this.syncStampDraft();
    });
  }

  syncStampDraft() {
    if (!this.live?.ready) return;
    // A stamp just set down: no draft over it until the pointer moves on.
    const held = this._stampHeldAt;
    const client = this._pointerClient;
    if (held && client && Math.hypot(client.x - held.x, client.y - held.y) > GESTURE_MOVE_PX) {
      this._stampHeldAt = null;
    }
    const placing = (this.activeTool === 'stamp' || this.activeTool === 'measured'
      || this.activeTool === 'island-outline') && !this._liveHeld
      && (this.gesture ? ['press', 'sizing', 'height'].includes(this.gesture.phase)
        : Boolean(this.pointerCoordinate) && !this._stampHeldAt);
    const draft = placing ? this.prospectiveOperation() : null;
    if (!draft) {
      this.live.dropDraft?.();
      return;
    }
    this.live.showDraft?.({ ...draft, path: [{ lat: draft.lat, lon: draft.lon }] });
  }

  renderPreviewSummary() {
    const panel = document.getElementById('sculpt-preview-panel');
    const summary = document.getElementById('sculpt-preview-summary');
    const statement = document.getElementById('sculpt-preview-statement');
    if (!panel || !summary || !statement) return;
    const terrainCount = (this.pendingEdits.elevation_nudges || []).length;
    const regionCount = (this.pendingEdits.region_briefs || []).length;
    const previewCount = terrainCount + regionCount;
    const legend = panel.querySelector('.sculpt-preview-legend');
    if (legend) legend.classList.toggle('is-terrain-result', this.liveView === 'terrain');
    document.querySelectorAll('[data-sculpt-view]').forEach(button => {
      button.setAttribute('aria-pressed',
        String(button.dataset.sculptView === this.liveView));
    });
    panel.classList.toggle('hidden', !this.isTerrainTool() && !previewCount
      && this.previewStatus !== 'protection-draft');
    panel.classList.toggle('is-applying', this.previewApplying);
    // The live terrain is painted on the saved map, but applying does not
    // start from it: the rebuild re-simulates from the seed and replays the
    // edits. With the generator that made the world that is the same ground;
    // with another one it is not (world/build_stamp.py).
    const generator = editorAppBridge().state?.activeWorldData?.generator;
    statement.textContent = generator?.title
      ? editorText('Drawn on the saved map, terrain only. {generator}, so applying re-simulates different ground from its seed and replays your edits onto it.',
        { generator: editorSaid(generator, 'title') })
      : editorText('Drawn on the saved map, terrain only.');
    if (this.live?.compare) {
      // The Change view is showing one edit, before against after.
      statement.textContent = `${editorText('Change shows the selected edit alone: its ground before it against after it. Select it again to see every edit.')} ${statement.textContent}`;
    }
    if (this.previewApplying) {
      summary.textContent = previewCount === 1
        ? editorText('Applying {count} reviewed change… the live terrain stays until it finishes.', { count: previewCount })
        : editorText('Applying {count} reviewed changes… the live terrain stays until it finishes.', { count: previewCount });
      return;
    }
    if (this.previewStatus === 'protection-draft') {
      summary.textContent = editorText('Applied protection changed. Re-simulate to rebuild its edit history; the live terrain shows pending brushes only.');
      return;
    }
    if (this.live?.loading) {
      summary.textContent = editorText('Loading the saved terrain…');
      return;
    }
    const measured = this.live?.ready ? this.live.summary()
      : this.cumulativePreview?.summary;
    if (this.live?.error && !measured) {
      summary.textContent = this.previewStatus === 'loading'
        ? (previewCount === 1
          ? editorText('Calculating the terrain effect of {count} pending change…', { count: previewCount })
          : editorText('Calculating the terrain effect of {count} pending changes…', { count: previewCount }))
        : editorText('The live terrain could not load; brush footprints remain accurate.');
      return;
    }
    const woodland = this.woodlandSummaryText(measured);
    if (measured && Number(measured.affected_cells || 0) > 0) {
      const crossings = Number(measured.sea_to_land_cells || 0)
        + Number(measured.land_to_sea_cells || 0);
      const signed = value => editorDisplayUnit(
        'length-m', value, 0, { sign: true });
      const values = { area: editorDisplayUnit('area-km2', measured.affected_area_km2, 0),
        low: signed(measured.minimum_change_m), high: signed(measured.maximum_change_m),
        land: editorDeviceNumber(Number(measured.sea_to_land_cells || 0)),
        sea: editorDeviceNumber(Number(measured.land_to_sea_cells || 0)) };
      summary.textContent = (crossings
        ? editorText('{area} changed · {low} to {high} · {land} cells become land, {sea} become sea', values)
        : editorText('{area} changed · {low} to {high} · {land} cells become land, {sea} become sea (coastline unchanged)', values))
        + (woodland ? ` · ${woodland}` : '');
      return;
    }
    if (woodland) {
      summary.textContent = editorText('{woodland}. The ground does not move; {look} shows the biomes it makes, and {review} grows them.',
        { woodland, ...editorButtonNames() });
      return;
    }
    if (regionCount && !terrainCount) {
      summary.textContent = editorText('This description does not move terrain. Its region, lore, and map effects appear after the full rebuild.');
      return;
    }
    summary.textContent = this.isBrushTool()
      ? editorText('Drag on the map to paint. The ground changes under the brush.')
      : this.activeTool === 'preserve'
        ? editorText('Preserved terrain boundary · saved elevation stays fixed through the rebuild.')
        : this.activeTool === 'protect'
          ? editorText('Protected terrain boundary · later brushes skip cells inside the solid line.')
          : window.AtlasSculptPreview?.toolProfile(this.activeTool)?.path
            ? window.AtlasSculptPreview.gestureHint(this.activeTool)
            : this.isTerrainTool()
              ? editorText('Click to place, or hold and drag to size it. The ground appears as you place it.')
              : editorText('No pending terrain edits.');
    this.updateWorkflow();
  }

  /** "Forest on 12,400 km² of land, hatched green", or '' with none. */
  woodlandSummaryText(measured) {
    if (!measured) return '';
    const forest = Number(measured.forest_area_km2) > 0
      ? editorDisplayUnit('area-km2', measured.forest_area_km2, 0) : '';
    const clearing = Number(measured.clearing_area_km2) > 0
      ? editorDisplayUnit('area-km2', measured.clearing_area_km2, 0) : '';
    // Whole sentences, so each language can start and join them its own way.
    if (forest && clearing) {
      return editorText('Forest on {forest} of land (hatched green), clearing on {clearing} of land (hatched brown)',
        { forest, clearing });
    }
    if (forest) return editorText('Forest on {area} of land (hatched green)', { area: forest });
    if (clearing) return editorText('Clearing on {area} of land (hatched brown)', { area: clearing });
    return '';
  }

  clearCumulativePreview() {
    this.cancelLater(this._previewTimer);
    this._previewAbort?.abort();
    this._previewAbort = null;
    this._previewSequence += 1;
    this.cumulativePreview = null;
    this.previewStatus = 'idle';
    this.previewApplying = false;
    const delta = document.getElementById('sculpt-delta-overlay');
    const result = document.getElementById('sculpt-result-overlay');
    if (delta) {
      delta.removeAttribute('src');
      delta.classList.add('hidden');
    }
    if (result) {
      result.removeAttribute('src');
      result.classList.add('hidden');
    }
    this.updateWorkflow();
  }

  projectionChanged() {
    if (!this.currentWorldId) return;
    const projection = window.AtlasMapProjection?.activeId?.() || 'equirectangular';
    const identity = `${this.currentWorldId}:${projection}`;
    if (identity === this._previewProjectionIdentity) return;
    this._previewProjectionIdentity = identity;
    // The raster returned for another lens must disappear before the new
    // sheet loads. The pending operations themselves stay in world degrees.
    this.cumulativePreview = null;
    this._lastPreviewKey = null;
    for (const id of ['sculpt-delta-overlay', 'sculpt-result-overlay']) {
      const image = document.getElementById(id);
      image?.removeAttribute('src');
      image?.classList.add('hidden');
    }
    // The settlement and feature overlays are held in degrees and re-warped
    // for the new lens by syncPreviewOverlay; nothing about them is lost.
    this.placePreviewOverlay();
    this.scheduleCumulativePreview(0);
  }

  scheduleCumulativePreview(delay = 260) {
    this.cancelLater(this._previewTimer);
    this._previewAbort?.abort();
    this._previewAbort = null;
    const sequence = ++this._previewSequence;
    const operations = {
      elevation_nudges: structuredClone(
        this.pendingEdits.elevation_nudges || []),
      region_briefs: structuredClone(this.pendingEdits.region_briefs || []),
    };
    const worldId = this.currentWorldId;
    const revision = this.currentRevision();
    const projection = window.AtlasMapProjection?.activeId?.() || 'equirectangular';
    const protectionDraftChanged = window.AtlasSculptPreview?.appliedEditsChanged(
      this.appliedBaseline.filter(op => op.mode === 'protect'),
      this.appliedEdits.filter(op => op.mode === 'protect'));
    if (protectionDraftChanged) {
      this.clearCumulativePreview();
      this.previewStatus = 'protection-draft';
      this.renderPreviewOverlays();
      return;
    }
    // The live layer answers in the browser. The server preview below is
    // only the fallback for a world whose saved terrain could not load.
    if (this.live && !this.live.error) {
      this.cumulativePreview = null;
      // Nothing pending is nothing to preview: idle, as the server preview
      // always said, rather than a ready result of no change.
      const pending = operations.elevation_nudges.length
        + operations.region_briefs.length;
      this.previewStatus = !pending ? 'idle'
        : this.live.ready ? 'ready' : 'loading';
      // A described region reached by undo, redo or a restored draft has
      // not had its words read into ground edits yet; read them once.
      if (operations.region_briefs.some(described =>
        described?.id && !this.regionTerrain.has(described.id))) {
        this.hydrateRegionTerrain();
      }
      if (this.currentWorldId && (this.live.ready || this.live.loading
          || operations.elevation_nudges.length || operations.region_briefs.length
          || this.isTerrainTool())) {
        this.ensureLive();
      }
      this.syncLive();
      this.renderPreviewOverlays();
      return;
    }
    if (!worldId || (!operations.elevation_nudges.length
        && !operations.region_briefs.length)) {
      this.cumulativePreview = null;
      this.previewStatus = 'idle';
      const delta = document.getElementById('sculpt-delta-overlay');
      const result = document.getElementById('sculpt-result-overlay');
      if (delta) {
        delta.removeAttribute('src');
        delta.classList.add('hidden');
      }
      if (result) {
        result.removeAttribute('src');
        result.classList.add('hidden');
      }
      this.renderPreviewOverlays();
      return;
    }
    if (!this.previewVisible || !window.AtlasSculptPreview) {
      this.renderPreviewOverlays();
      return;
    }
    const key = window.AtlasSculptPreview.previewKey(
      worldId, revision, operations, projection);
    if (this.cumulativePreview && this._lastPreviewKey === key) {
      this.renderPreviewOverlays();
      return;
    }
    this.previewStatus = 'loading';
    this.renderPreviewSummary();
    this._previewTimer = this.later(async () => {
      const lifecycle = this._lifecycleEpoch;
      if (this._disposed) return;
      const controller = new AbortController();
      this._previewAbort = controller;
      try {
        const response = await this.request(
          `/api/worlds/${encodeURIComponent(worldId)}/sculpt-preview`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            signal: controller.signal,
            body: JSON.stringify({
              active_revision: revision,
              projection,
              ...operations,
            }),
          });
        if (!this.isCurrent(lifecycle)) return;
        const data = await response.json();
        if (!this.isCurrent(lifecycle)) return;
        if (!response.ok) throw new Error(data.error || editorText('preview failed'));
        const currentOperations = {
          elevation_nudges: this.pendingEdits.elevation_nudges || [],
          region_briefs: this.pendingEdits.region_briefs || [],
        };
        const currentRevision = this.currentRevision();
        if (sequence !== this._previewSequence
            || !window.AtlasSculptPreview.responseMatches(
              data, this.currentWorldId, currentRevision, currentOperations,
              window.AtlasMapProjection?.activeId?.() || 'equirectangular')) return;
        this.cumulativePreview = data;
        this._lastPreviewKey = key;
        this.previewStatus = 'ready';
        const delta = document.getElementById('sculpt-delta-overlay');
        const result = document.getElementById('sculpt-result-overlay');
        if (delta) delta.src = data.overlay;
        if (result) result.src = data.terrain_preview;
        this.renderPreviewOverlays();
      } catch (error) {
        if (!this.isCurrent(lifecycle)) return;
        if (error.name === 'AbortError' || sequence !== this._previewSequence) return;
        this.previewStatus = 'error';
        this.renderPreviewOverlays();
      } finally {
        if (this.isCurrent(lifecycle)) {
          if (sequence === this._previewSequence) this._previewAbort = null;
        }
      }
    }, Math.max(0, Number(delay) || 0));
  }

  renderPreviewOverlays() {
    this.renderPendingList();
    this.placePreviewOverlay();
    this.renderPreviewSummary();
    this.updateWorkflow();
  }

  setPreviewApplying(applying) {
    this.previewApplying = !!applying;
    // The map stays in view while a local rebuild runs; the Sculptor's
    // controls rest until it ends, as the edits they would make would be
    // folded away with the batch being applied.
    const toolbar = document.getElementById('editor-toolbar');
    if (toolbar) toolbar.inert = this.previewApplying;
    this.renderPreviewOverlays();
  }

  /* A story pin in one form: its name, what it is, a landmark or a place
     of magic, and its lore in the author's words. It is saved the moment
     it is added (world/override.py add_story_pin), as an edited lore page
     is; the names, lore, dossiers and maps take it in at the next rebuild,
     which starts at the names and which the author starts when ready. */
  async promptStoryPin(lat, lon) {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const app = editorAppBridge();
    if (typeof app.requestConfirmation !== 'function') {
      this.flashFeedback(editorText('Story-pin editor is not ready yet. Try again in a moment.'));
      return;
    }
    const form = storyPinForm();
    const pending = app.requestConfirmation({
      eyebrow: editorText('Story pin'),
      title: editorText('Add a story pin'),
      description: editorText('At {lat}°, {lon}°.', { lat, lon }),
      confirmLabel: editorText('Save story pin'),
      content: form.box,
      wide: true,
    });
    // The name is what the form asks for first.
    form.name.focus?.();
    const answer = await pending;
    if (!this.isCurrent(lifecycle) || !answer) return;
    const pin = window.AtlasSculptPreview?.prepareOperation('custom_pois', {
      name: form.name.value.trim().slice(0, 120) || editorText('Story pin'),
      lat,
      lon,
      kind: form.kind.value.trim().slice(0, 80) || 'Landmark',
      magical: Boolean(form.magic.checked),
      description: form.lore.value.trim(),
      ...form.symbol(),
    });
    if (!pin) return;
    await this.saveStoryPin(pin, lifecycle);
  }

  /* Save a new pin to the world straight away. A world that cannot take it
     now (rebuilding, changed since it was opened, held as it is) keeps it as
     a pending edit instead, words and all, and says why. */
  async saveStoryPin(pin, lifecycle = this._lifecycleEpoch) {
    const worldId = this.currentWorldId;
    const keepPending = reason => {
      this.recordOperation('custom_pois', pin);
      this.flashFeedback(editorText('{name} is kept as a pending edit: {reason}',
        { name: pin.name, reason }));
    };
    if (!worldId || !this._appliedLoaded) {
      keepPending(editorText('the saved edits are still loading'));
      return;
    }
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/story-pins`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            active_revision: this.appliedRevision,
            pin: {
              id: pin.id, name: pin.name, lat: pin.lat, lon: pin.lon,
              kind: pin.kind, magical: pin.magical, description: pin.description,
              icon: pin.icon || '', colour: pin.colour || '',
            },
          }),
        });
      if (!this.isCurrent(lifecycle) || this.currentWorldId !== worldId) return;
      const data = await response.json();
      if (!response.ok) throw new Error(editorSaid(data, 'error') || editorText('The story pin was not saved'));
      // Into the saved edits and the draft alike, so a change to another
      // applied edit still carries it.
      this.acceptSavedPin(data);
      this.flashFeedback(editorText('Saved {name} with your words. Tools › Landmarks shows it on the map.', { name: data.pin.name }));
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      keepPending(error.message);
    }
  }

  acceptSavedPin(data) {
    const saved = { bucket: 'custom_pois', ...data.pin };
    this.appliedBaseline.push(structuredClone(saved));
    this.appliedEdits.push(structuredClone(saved));
    this.unbuiltStoryPins = new Set((data.unbuilt_story_pins || [saved.id]).map(String));
    this.renderAppliedEdits();
    this.updateEditsBadge();
    // Its mark joins the landmarks at once; only its lore waits for names.
    document.dispatchEvent(new CustomEvent('cartovox:lore-overlay-stale'));
  }

  /* A shape on the map with a sentence attached.

     The shape is dragged out on the map (a plain click falls back to the
     Size slider), stays drawn while the author writes, and whatever ground
     the words move is shown live before the region is saved. The reading
     is fetched and shown before anything is saved, because the whole
     bargain here is that some of what an author writes takes effect and
     some of it is only kept. */
  isShapeTool(tool = this.activeTool) {
    return tool === 'region' || tool === 'realm';
  }

  /* ----- drawing a realm: trace its border, name it, place its capital */

  realmRegion(realm) {
    const points = (realm.border || []).map(([lon, lat]) => ({ lat, lon }));
    return { shape: 'polygon', points, ...this.polygonCentre(points) };
  }

  async loadDrawnRealms() {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const worldId = this.currentWorldId;
    if (!worldId) return;
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/nation-brief`);
      if (!this.isCurrent(lifecycle)) return;
      const data = await response.json();
      if (!this.isCurrent(lifecycle)) return;
      if (!response.ok || worldId !== this.currentWorldId) return;
      // The last build's reconciliation says which realms a hearth carries:
      // an unfounded one leads its findings with the "founded" request.
      const report = new Map(((data.report || {}).realms || [])
        .map(row => [String(row.realm || '').toLowerCase(), row]));
      this.drawnRealms = ((data.brief || {}).realms || [])
        .filter(realm => Array.isArray(realm.border) && realm.border.length >= 3)
        .map(realm => {
          const row = report.get(String(realm.name || '').toLowerCase());
          return { ...realm, founded: Boolean(row) && !(row.findings || [])
            .some(finding => finding.request === 'founded') };
        });
    } catch (_error) {
      if (!this.isCurrent(lifecycle)) return;
      this.drawnRealms = [];
    }
    this.renderDrawnRealms();
    this.renderPreviewOverlays?.();
  }

  renderDrawnRealms() {
    const list = document.getElementById('editor-realm-list');
    const found = document.getElementById('editor-realm-found');
    const realms = this.drawnRealms || [];
    if (list) {
      list.replaceChildren(...realms.map(realm => {
        const row = document.createElement('li');
        const label = document.createElement('span');
        label.textContent = `${realm.name}${realm.capital ? ` · ${realm.capital}` : ''}`
          + (realm.founded ? '' : ` · ${editorText('not founded yet')}`);
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'btn btn-ghost btn-sm';
        remove.dataset.removeRealm = realm.name;
        remove.textContent = editorText('Remove');
        remove.setAttribute('aria-label', editorText('Remove {name}', { name: realm.name }));
        row.append(label, remove);
        return row;
      }));
    }
    if (found) {
      const waiting = realms.filter(realm => !realm.founded).length;
      found.disabled = !waiting || Boolean(this._realmsFounding);
      found.textContent = waiting
        ? (waiting === 1 ? editorText('Found the realm you drew')
          : editorText('Found the {count} realms you drew', { count: waiting }))
        : editorText('Found the realms you drew');
    }
  }

  async promptRealm(points) {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const app = editorAppBridge();
    if (!this.currentWorldId || typeof app.requestTextInput !== 'function') {
      this.flashFeedback(editorText('Open a saved world to draw its realms.'));
      return;
    }
    const region = { shape: 'polygon', points: points.map(p => ({ ...p })), ...this.polygonCentre(points) };
    this.pendingRegion = region;
    this.refreshImmediatePreview();
    let keep = false;
    try {
      const name = await app.requestTextInput({
        title: editorText('Name this realm'),
        description: editorText("A border with {count} corners. The land inside it is this realm's own; its neighbours and the wilderness take the rest.", { count: points.length }),
        initial: '',
        confirmLabel: editorText('Next'),
      });
      if (!this.isCurrent(lifecycle)) return;
      if (!name || !String(name).trim()) return;
      const capital = await app.requestTextInput({
        title: editorText('Name its capital'),
        description: editorText('Leave this blank to let the realm\'s tongue name it. Next, click inside the border where the capital stands, or press Enter to let CartoVox choose the best ground.'),
        initial: '',
        confirmLabel: editorText('Place the capital'),
      });
      if (!this.isCurrent(lifecycle)) return;
      if (capital === null) return;
      keep = true;
      this.realmAwaitingCapital = {
        name: String(name).trim(), capital: String(capital || '').trim(),
        border: points.map(p => [Number(p.lon.toFixed(4)), Number(p.lat.toFixed(4))]),
        region,
      };
      const hint = document.getElementById('editor-realm-hint');
      if (hint) hint.textContent = editorText('Click inside {realm} where its capital stands, or press Enter to let CartoVox choose.',
        { realm: this.realmAwaitingCapital.name });
      this.workspace?.focusMap();
      this.flashFeedback(this.realmAwaitingCapital.capital
        ? editorText('Click where {capital} stands, or press Enter', { capital: this.realmAwaitingCapital.capital })
        : editorText('Click where its capital stands, or press Enter'));
    } finally {
      if (this.isCurrent(lifecycle)) {
        if (!keep) {
          this.pendingRegion = null;
          this.refreshImmediatePreview();
        }
      }
    }
  }

  placeRealmCapital(point) {
    const waiting = this.realmAwaitingCapital;
    if (!waiting) return;
    const inside = window.AtlasMapGeometry?.pointInPolygon
      ? window.AtlasMapGeometry.pointInPolygon(point, waiting.region.points)
      : this.pointInside(point, waiting.region.points);
    if (!inside) {
      this.flashProblem(editorText('The capital has to stand inside the border you drew'));
      return;
    }
    this.finishRealmCapital({ lat: Number(point.lat.toFixed(4)), lon: Number(point.lon.toFixed(4)) });
  }

  /** Even-odd test in degrees, longitudes unwrapped around the point. */
  pointInside(point, polygon) {
    const unwrap = lon => {
      let value = lon;
      while (value - point.lon > 180) value -= 360;
      while (value - point.lon < -180) value += 360;
      return value;
    };
    let inside = false;
    for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i, i += 1) {
      const a = { lat: polygon[i].lat, lon: unwrap(polygon[i].lon) };
      const b = { lat: polygon[j].lat, lon: unwrap(polygon[j].lon) };
      if ((a.lat > point.lat) !== (b.lat > point.lat)
          && point.lon < (b.lon - a.lon) * (point.lat - a.lat) / ((b.lat - a.lat) || 1e-12) + a.lon) {
        inside = !inside;
      }
    }
    return inside;
  }

  async finishRealmCapital(site) {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const waiting = this.realmAwaitingCapital;
    this.realmAwaitingCapital = null;
    this.pendingRegion = null;
    this.refreshImmediatePreview();
    const hint = document.getElementById('editor-realm-hint');
    if (hint) hint.textContent = editorText('Realms traced on this world. Founding them rebuilds only the peoples.');
    if (!waiting) return;
    const realm = { name: waiting.name, capital: waiting.capital, border: waiting.border };
    if (site) {
      realm.homeland = { lat: site.lat, lon: site.lon, pinned: true,
        radius_km: window.AtlasMapGeometry.borderReachKm(waiting.region.lat_span_deg || 0,
          waiting.region.lon_span_deg || 0, this.currentPlanetRadiusKm()) };
    }
    await this.saveDrawnRealm(realm);
    if (!this.isCurrent(lifecycle)) return;
  }

  async saveRoster(mutate) {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const worldId = this.currentWorldId;
    const app = editorAppBridge();
    const current = await this.request(`/api/worlds/${encodeURIComponent(worldId)}/nation-brief`);
    if (!this.isCurrent(lifecycle)) return;
    let held = await current.json();
    if (!this.isCurrent(lifecycle)) return;
    // A flat world has no realm roster yet: say so before writing anything.
    const unavailable = globalThis.AtlasHelpers?.notOnFlatWorld?.(held);
    if (unavailable) throw new Error(unavailable);
    if (!current.ok) throw new Error(held.error || editorText('the realm roster could not be read'));
    // Saved whole, naming the revision it was read at; when another window
    // saved the roster first, this one realm is put into that roster instead.
    for (let tries = 0; tries < 3; tries += 1) {
      const roster = { ...(held.brief || {}), realms: [...((held.brief || {}).realms || [])] };
      mutate(roster);
      const response = await this.request(`/api/worlds/${encodeURIComponent(worldId)}/nation-brief`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ brief: roster, revision: held.revision }),
      });
      if (!this.isCurrent(lifecycle)) return;
      const saved = await response.json();
      if (!this.isCurrent(lifecycle)) return;
      if (response.status === 409 && saved.conflict) { held = saved.conflict; continue; }
      if (!response.ok) throw new Error(saved.error || editorText('the realm could not be saved'));
      return saved;
    }
    throw new Error(editorText('the realm roster kept changing in another window; try again'));
  }

  async saveDrawnRealm(realm) {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const status = document.getElementById('editor-realm-status');
    try {
      await this.saveRoster(roster => {
        const key = realm.name.toLowerCase();
        roster.realms = roster.realms.filter(row => String(row.name || '').toLowerCase() !== key);
        roster.realms.push(realm);
      });
      if (!this.isCurrent(lifecycle)) return;
      this.drawnRealms = [...this.drawnRealms.filter(row => row.name.toLowerCase() !== realm.name.toLowerCase()),
        { ...realm, founded: false }];
      this.renderDrawnRealms();
      this.renderPreviewOverlays();
      const message = editorText('Saved {name}. Found it now, or with your next {review}.', { name: realm.name, review: editorText('Review & re-simulate') });
      if (status) status.textContent = message;
      this.flashFeedback(message);
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      this.flashProblem(editorText('Could not save the realm: {error}', { error: error.message }));
    }
  }

  async removeDrawnRealm(name) {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const key = String(name || '').toLowerCase();
    if (!key) return;
    const status = document.getElementById('editor-realm-status');
    try {
      await this.saveRoster(roster => {
        roster.realms = roster.realms.filter(row => String(row.name || '').toLowerCase() !== key);
      });
      if (!this.isCurrent(lifecycle)) return;
      const was = this.drawnRealms.find(row => row.name.toLowerCase() === key);
      this.drawnRealms = this.drawnRealms.filter(row => row.name.toLowerCase() !== key);
      if (was?.founded) {
        this.drawnRealms.forEach(row => { row.founded = false; });
      }
      this.renderDrawnRealms();
      this.renderPreviewOverlays();
      if (status) status.textContent = editorText('{name} taken off the realm roster. It goes when the peoples are rebuilt.', { name });
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      this.flashProblem(editorText('Could not remove the realm: {error}', { error: error.message }));
    }
  }

  /* Founding the drawn realms rebuilds only the peoples (the saved ground is
     kept, world/stage_checkpoint.py), through the same job as the Realms &
     settlements choice. */
  async foundDrawnRealms() {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const worldId = this.currentWorldId;
    const app = editorAppBridge();
    const status = document.getElementById('editor-realm-status');
    if (!worldId || this._realmsFounding) return;
    this._realmsFounding = true;
    this.renderDrawnRealms();
    const releaseDrawing = app.holdWorldDrawing?.(worldId);
    let followed = false;
    try {
      const response = await this.request(`/api/worlds/${encodeURIComponent(worldId)}/civilisation`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ found_drawn: true }),
      });
      if (!this.isCurrent(lifecycle)) return;
      const data = await response.json();
      if (!this.isCurrent(lifecycle)) return;
      if (!response.ok) throw new Error(data.error || editorText('the rebuild could not start'));
      const seconds = Number(data.price?.seconds);
      const message = data.price?.starts_at !== 'peoples'
        ? editorText('Founding the realms you drew. This world kept no saved ground, so the whole world is simulated again.')
        : Number.isFinite(seconds)
          ? editorText('Founding the realms you drew: the peoples are rebuilt, about {seconds} s; the terrain stays as it is.', { seconds })
          : editorText('Founding the realms you drew: the peoples are rebuilt; the terrain stays as it is.');
      if (status) status.textContent = message;
      this.drawnRealms.forEach(row => { row.founded = true; });
      followed = await app.pollGenerationLogs(worldId, { kind: 'civilisation' }) === true;
      if (!this.isCurrent(lifecycle)) return;
      app.notify?.('loading', editorText('Founding your realms'), message);
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      if (status) status.textContent = error.message;
      this.flashProblem(editorText('Could not found the realms: {error}', { error: error.message }));
    } finally {
      if (this.isCurrent(lifecycle)) {
        if (!followed) releaseDrawing?.();
        this._realmsFounding = false;
        this.renderDrawnRealms();
        this.renderPreviewOverlays();
      }
    }
  }

  /* ----- drawing a road: click its points, its ends join towns ---------- */

  /** How far from a town an end joins it on this world: the number the
      rebuild uses (studio_routes/jobs.road_join_km, read with the world's
      Realms & settlements), else the same rule from the grid in hand. */
  roadJoinKm() {
    const saved = Number(window.AtlasEditorBridge?.realms?.current?.()?.road_join_km);
    if (saved > 0) return saved;
    const api = window.AtlasSculptLandmarks;
    const world = editorAppBridge().state?.activeWorldData || {};
    const grid = this.live?.grid;
    const height = Number(grid?.h || world.resolved_config?.height
      || world.manifest?.resolved_config?.height);
    const radius = Number(grid?.radiusKm) || this.currentPlanetRadiusKm() || 6371;
    const cellKm = height > 0 ? Math.PI * radius / height : 0;
    return api?.roadJoinKm ? api.roadJoinKm(cellKm) : Math.max(30, cellKm);
  }

  /** The town a road's end joins, if any: the rebuild's own rule (a town
      within roadJoinKm on the ground), or a town's dot aimed at on screen,
      in which case the end is put on the town and the rebuild joins it too. */
  roadTown(event, point) {
    const api = window.AtlasSculptLandmarks;
    const geometry = window.AtlasMapGeometry;
    const rect = this.sheetRect();
    const lore = editorAppBridge().state?.loreMapData;
    if (!api?.roadJoin || !point) return null;
    // A town placed or moved in this session is a town to the road too: the
    // same Apply seats it, and the rebuild takes the road's end to it.
    const staged = (this.pendingEdits.feature_removals || [])
      .filter(operation => operation.domain === 'civilization'
        && ['add', 'move'].includes(operation.action)
        && Number.isFinite(Number(operation.target_lat))
        && Number.isFinite(Number(operation.target_lon)))
      .map(operation => ({ name: String(operation.feature_name || 'New town'),
        lat: Number(operation.target_lat), lon: Number(operation.target_lon) }));
    const places = [...(lore ? api.targets(lore, ROAD_SNAP_CATEGORIES) : []), ...staged];
    const joined = api.roadJoin(places, point, {
      joinKm: this.roadJoinKm(),
      radiusKm: this.currentPlanetRadiusKm() || this.live?.grid?.radiusKm || 6371,
      screenPx: place => {
        const at = geometry && rect && event ? geometry.latLonToPoint(rect, place.lat, place.lon) : null;
        return at ? Math.hypot(at.x - event.clientX, at.y - event.clientY) : null;
      },
    });
    return joined?.place || null;
  }

  addRoadPoint(event, point) {
    // Enter and Backspace belong to the road now, not the control last used.
    const focused = document.activeElement;
    if (focused?.closest?.('input, textarea, select')) focused.blur();
    const riverService = document.getElementById('editor-road-class')?.value === 'river_service';
    if (!this.currentWorldId) {
      this.flashFeedback(editorText(riverService
        ? 'Open a saved world to draw a river service.'
        : 'Open a saved world to draw its roads.'));
      return;
    }
    // A river service is two landings on navigable water, not a freehand line.
    if (riverService) {
      void this.addRiverServiceLanding(event, point);
      return;
    }
    // A canal or a dam is drawn where it is clicked: its ends are the water
    // and the valley sides, never a town.
    const waterworks = WATERWORKS.includes(document.getElementById('editor-road-class')?.value);
    const town = waterworks ? null : this.roadTown(event, point);
    const node = town
      ? { lat: Number(town.lat.toFixed(4)), lon: Number(town.lon.toFixed(4)), town: town.name }
      : { lat: Number(point.lat.toFixed(4)), lon: Number(point.lon.toFixed(4)) };
    const gesture = this.gesture;
    if (gesture?.phase !== 'road') {
      this.gesture = { tool: 'road', phase: 'road', points: [node], current: node };
    } else {
      const last = gesture.points[gesture.points.length - 1];
      if (gesture.points.length >= 2 && this.pointerNearCoordinate(event, last, GESTURE_FINISH_PX)) {
        this.finishRoad();
        return;
      }
      if (gesture.points.length >= ROAD_MAX_POINTS) {
        this.flashFeedback(editorText('A road holds at most {count} points — press Enter to finish it', { count: ROAD_MAX_POINTS }));
        return;
      }
      gesture.points.push(node);
      gesture.current = node;
    }
    this.pointerCoordinate = point;
    this.flashFeedback(node.town && this.gesture.points.length >= 2
      ? editorText('Joined to {town} — click it again or press Enter to finish', { town: node.town })
      : this.gestureNarration());
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  /** Show the direction control and the navigable-reach hint only for a river service. */
  syncRiverServiceControls() {
    const river = this.activeTool === 'road'
      && document.getElementById('editor-road-class')?.value === 'river_service';
    const row = document.getElementById('editor-river-service-direction-row');
    if (row) row.hidden = !river;
    const hint = document.getElementById('editor-road-hint');
    if (hint) {
      hint.textContent = river
        ? editorText('Click two towns on a navigable river. Only reaches a boat can use are shown.')
        : '';
    }
    if (river && this.currentWorldId) void this.ensureNavigableReaches();
  }

  /** Navigable reaches and landings for the open world (GET river-services/navigable). */
  async ensureNavigableReaches() {
    const worldId = this.currentWorldId;
    if (!worldId) return null;
    if (this._navigableWorld === worldId && this._navigable) return this._navigable;
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/river-services/navigable`);
      const body = response.ok ? await response.json() : { features: [], landings: [] };
      if (this.currentWorldId !== worldId) return null;
      this._navigable = body && Array.isArray(body.features) ? body : { features: [], landings: [] };
      this._navigableWorld = worldId;
      this.refreshImmediatePreview();
      return this._navigable;
    } catch (error) {
      if (error?.name === 'AbortError') throw error;
      if (this.currentWorldId !== worldId) return null;
      this._navigable = { features: [], landings: [] };
      this._navigableWorld = worldId;
      return this._navigable;
    }
  }

  /** The landing under the pointer, if the click is on a town beside navigable water. */
  nearestRiverLanding(event, landings) {
    const geometry = window.AtlasMapGeometry;
    const rect = this.sheetRect();
    if (!geometry || !rect) return null;
    let best = null;
    let bestPx = 18;
    for (const landing of landings || []) {
      const at = geometry.latLonToPoint(rect, Number(landing.lat), Number(landing.lon));
      if (!at) continue;
      const px = Math.hypot(at.x - event.clientX, at.y - event.clientY);
      if (px < bestPx) {
        bestPx = px;
        best = landing;
      }
    }
    return best;
  }

  /** Two clicks: landings only, then the preview path, staged as a river service. */
  async addRiverServiceLanding(event, point) {
    let data;
    try {
      data = await this.ensureNavigableReaches();
    } catch (error) {
      if (error?.name === 'AbortError') return;
      data = null;
    }
    if (!data) {
      this.flashFeedback(editorText('The river service could not be drawn.'));
      return;
    }
    const landing = this.nearestRiverLanding(event, data.landings);
    if (!landing?.role) {
      this.flashFeedback(editorText('Click a town that stands on a navigable river.'));
      return;
    }
    const first = this._riverLanding;
    if (!first) {
      this._riverLanding = landing;
      this.flashFeedback(editorText('Click the other town on that river.'));
      this.refreshImmediatePreview();
      return;
    }
    if (first.role === landing.role) {
      this.flashFeedback(editorText('Choose two different towns.'));
      return;
    }
    const direction = document.getElementById('editor-river-service-direction')?.value || 'both';
    let preview;
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(this.currentWorldId)}/river-services/preview`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ origin: first.role, destination: landing.role, direction }),
        });
      preview = await response.json();
    } catch (error) {
      if (error?.name === 'AbortError') return;
      this.flashFeedback(editorText('The river service could not be drawn.'));
      return;
    }
    if (!preview?.ok || !Array.isArray(preview.coordinates) || preview.coordinates.length < 2) {
      this.flashFeedback(editorText(
        RIVER_SERVICE_REASONS[preview?.reason] || 'No navigable river joins those towns.'));
      return;
    }
    const nameInput = document.getElementById('editor-road-name');
    const name = String(nameInput?.value || '').trim();
    const label = this.roadLabel(name, [
      { town: preview.landing_names?.[0] || first.name },
      { town: preview.landing_names?.[1] || landing.name },
    ], 'river_service');
    const middle = preview.coordinates[Math.floor((preview.coordinates.length - 1) / 2)];
    const ends = Array.isArray(preview.landings) && preview.landings[0] && preview.landings[1]
      ? preview.landings : [first.role, landing.role];
    this.recordOperation('feature_removals', {
      domain: 'settlement', action: 'draw', feature_type: 'river_service',
      feature_name: label, feature_action_label: `Draw ${label}`,
      ...(name ? { name } : {}),
      road_class: 'river_service',
      direction: preview.direction || direction,
      reaches: preview.reaches || [],
      points: preview.coordinates,
      ends,
      lat: middle[1], lon: middle[0],
    });
    this._riverLanding = null;
    if (nameInput) nameInput.value = '';
    this.updateCursor();
    this.updateToolControls();
    this.refreshImmediatePreview();
    this.renderPendingList?.();
    this.flashFeedback(editorText(
      'Staged {label}. Apply rebuilds only the peoples; the river itself stays as it is.',
      { label }));
  }

  /** Navigable reaches only, while the Road tool is drawing a river service. */
  navigableGuideMarkup(plate) {
    const data = this._navigableWorld === this.currentWorldId ? this._navigable : null;
    if (!data || !plate) return '';
    const geometry = window.AtlasMapGeometry;
    const lines = (data.features || []).flatMap(feature => {
      const geom = feature.geometry || {};
      if (geom.type === 'LineString') return [geom.coordinates];
      if (geom.type === 'MultiLineString') return geom.coordinates || [];
      return [];
    });
    const drawn = lines.map(coords => this.roadMarkup(coords, plate, {
      kind: 'river_service', guide: true, nodes: false,
    })).join('');
    if (!geometry) return drawn;
    const local = { left: 0, top: 0, width: plate.width, height: plate.height };
    const chosen = this._riverLanding?.role;
    const dots = (data.landings || []).map(landing => {
      const at = geometry.latLonToPoint(local, Number(landing.lat), Number(landing.lon));
      if (!at) return '';
      const chosenClass = landing.role === chosen ? ' is-chosen' : '';
      return `<circle class="sculpt-river-landing${chosenClass}" cx="${at.x.toFixed(2)}" cy="${at.y.toFixed(2)}" r="4"></circle>`;
    }).join('');
    return drawn + dots;
  }

  /** What a drawn road or sea lane is called until the rebuild names its
      towns (world/feature_routes.drawn_road_name). */
  roadLabel(name, points, kind = 'road') {
    const text = String(name || '').trim();
    if (text) return text;
    const noun = routeNoun(kind);
    const ends = [points[0]?.town, points[points.length - 1]?.town].filter(Boolean);
    if (ends.length === 2 && ends[0] !== ends[1]) return `${ends[0]}–${ends[1]} ${noun}`;
    if (ends.length) return `${noun[0].toUpperCase()}${noun.slice(1)} from ${ends[0]}`;
    return `Drawn ${noun}`;
  }

  /* A finished road is a pending edit like any other: listed, undoable,
     drawn on the sheet in any projection, and applied by a rebuild that
     starts at the peoples (world/feature_edits.configure_author_roads). The
     line is the blank canvas's road record, [[lon, lat], ...]. */
  finishRoad() {
    const gesture = this.gesture;
    if (gesture?.phase !== 'road') return;
    if (gesture.tool === 'river-line') {
      this.finishRiverLine();
      return;
    }
    if (gesture.tool === 'wall') {
      this.finishWall();
      return;
    }
    if (gesture.points.length < 2) {
      this.flashFeedback(editorText('A road needs at least two points'));
      return;
    }
    this.gesture = null;
    const nameInput = document.getElementById('editor-road-name');
    const name = String(nameInput?.value || '').trim();
    const roadClass = document.getElementById('editor-road-class')?.value || 'spur';
    const kind = routeTypeOf(roadClass);
    const label = this.roadLabel(name, gesture.points, kind);
    const middle = gesture.points[Math.floor((gesture.points.length - 1) / 2)];
    this.recordOperation('feature_removals', {
      domain: 'settlement', action: 'draw', feature_type: kind,
      feature_name: label, feature_action_label: `Draw ${label}`,
      ...(name ? { name } : {}),
      // A road's kind or a railway's line (world/route_kinds.py).
      ...(['road', 'railway'].includes(kind)
        ? { road_class: ROUTE_KIND_LABELS[roadClass] ? roadClass : 'spur' } : {}),
      points: gesture.points.map(point => [point.lon, point.lat]),
      ends: [gesture.points[0].town || '', gesture.points[gesture.points.length - 1].town || ''],
      lat: middle.lat, lon: middle.lon,
    });
    if (nameInput) nameInput.value = '';
    this.updateCursor();
    this.updateToolControls();
    this.refreshImmediatePreview();
    this.renderPendingList?.();
    const roads = window.AtlasEditorBridge?.realms?.current?.();
    // A railway is laid whatever the Roads setting says.
    const off = kind === 'sea_lane' ? roads?.sea_lanes === 'none'
      : kind === 'road' && roads?.roads === 'none';
    if (WATERWORKS.includes(kind)) {
      this.flashFeedback(kind === 'canal'
        ? editorText('Staged {label}. Apply rebuilds only the peoples: the sea lanes and the trade on them find their way through it.', { label })
        : editorText('Staged {label}. Apply rebuilds only the peoples: the valley behind it floods to the dam\'s crest and the towns under the water move away.', { label }));
      return;
    }
    this.flashFeedback(off
      ? (kind === 'sea_lane'
        ? editorText('Staged {label}. This world is set to No sea lanes: switch Sea lanes to Only my sea lanes, or it will not be laid.', { label })
        : editorText('Staged {label}. This world is set to No roads: switch Roads to Only the roads I draw, or it will not be built.', { label }))
      : editorText('Staged {label}. Apply rebuilds only the peoples; the terrain stays as it is.', { label }));
  }

  /* ----- drawing a wall: a built line over land and sea ---------------- */

  /* A wall is drawn as a river line is -- click its points, or press and
     drag to sketch it, a point dragged moves -- and kept as a drawn road is:
     a pending edit (`feature_type: wall`) that the rebuild lays exactly as
     drawn (world/walls.py). No end joins a town, and nothing travels it. */
  addWallPoint(event, point) {
    const focused = document.activeElement;
    if (focused?.closest?.('input, textarea, select')) focused.blur();
    if (!this.currentWorldId) {
      this.flashFeedback(editorText('Open a saved world to draw its walls.'));
      return;
    }
    const node = { lat: Number(point.lat.toFixed(4)), lon: Number(point.lon.toFixed(4)) };
    let gesture = this.gesture;
    const press = { x: event.clientX, y: event.clientY, lastX: event.clientX,
      lastY: event.clientY, moved: false };
    if (gesture?.phase === 'road' && gesture.tool === 'wall') {
      // A point already down is picked up: dragged, it moves; the last one
      // clicked again finishes the wall.
      for (let index = gesture.points.length - 1; index >= 0; index -= 1) {
        if (this.pointerNearCoordinate(event, gesture.points[index], GESTURE_FINISH_PX)) {
          gesture.press = { ...press, mode: 'point', index, node };
          return;
        }
      }
      if (gesture.points.length >= ROAD_MAX_POINTS) {
        this.flashFeedback(editorText('A wall holds at most {count} points — press Enter to finish it', { count: ROAD_MAX_POINTS }));
        return;
      }
      gesture.points.push(node);
    } else {
      gesture = { tool: 'wall', phase: 'road', points: [node] };
      this.gesture = gesture;
    }
    gesture.current = node;
    gesture.press = { ...press, mode: 'sketch' };
    this.pointerCoordinate = point;
    this.flashFeedback(this.gestureNarration());
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  endWallPress() {
    const gesture = this.gesture;
    const press = gesture?.press;
    if (!press) return;
    gesture.press = null;
    if (press.mode !== 'point' || press.moved) return;
    if (press.index === gesture.points.length - 1 && gesture.points.length >= 2) {
      this.finishWall();
      return;
    }
    // A click beside an earlier point, not a drag, adds the next point there.
    if (gesture.points.length < ROAD_MAX_POINTS) {
      gesture.points.push(press.node);
      gesture.current = press.node;
      this.flashFeedback(this.gestureNarration());
      this.refreshImmediatePreview();
    }
  }

  /** A finished wall is a pending edit: listed, undoable, drawn on the sheet
      and applied by a rebuild that starts at the peoples. Left unnamed, the
      rebuild names it in the old tongue of the world. */
  finishWall() {
    const gesture = this.gesture;
    if (gesture?.phase !== 'road' || gesture.tool !== 'wall') return;
    if (gesture.points.length < 2) {
      this.flashFeedback(editorText('A wall needs at least two points'));
      return;
    }
    this.gesture = null;
    const nameInput = document.getElementById('editor-wall-name');
    const name = String(nameInput?.value || '').trim();
    const select = document.getElementById('editor-wall-class')?.value;
    const kind = WALL_KINDS.includes(select) ? select : 'great_wall';
    const label = this.stageWall(gesture.points.map(point => [point.lon, point.lat]), { name, kind });
    if (nameInput) nameInput.value = '';
    this.updateCursor();
    this.updateToolControls();
    this.refreshImmediatePreview();
    this.renderPendingList?.();
    this.flashFeedback(name
      ? editorText('Staged {label}. Apply rebuilds only the peoples; the terrain stays as it is.', { label })
      : editorText('Staged {label}. Apply rebuilds only the peoples and names it in the old tongue of the world.',
        { label }));
  }

  /** The Wall tool's record for a line of [lon, lat] points, drawn with
      the tool or described as a region ("a great wall"). Returns its label. */
  stageWall(points, { name = '', kind = 'great_wall' } = {}) {
    const label = name || editorText(ROUTE_KIND_LABELS[kind]);
    const [lon, lat] = points[Math.floor((points.length - 1) / 2)];
    this.recordOperation('feature_removals', {
      domain: 'settlement', action: 'draw', feature_type: 'wall',
      feature_name: label, feature_action_label: `Draw ${label}`,
      ...(name ? { name } : {}),
      // The wall's kind, kept where a road keeps its kind (world/route_kinds.py).
      road_class: kind,
      points: points.map(point => [point[0], point[1]]),
      lat, lon,
    });
    return label;
  }

  /** A road on the sheet: its line, drawn as the rebuild lays it (straight in
      longitude and latitude, so it bends correctly on every projection). */
  roadMarkup(points, plate, options = {}) {
    const geometry = window.AtlasMapGeometry;
    const path = this.routePath(points);
    if (!path.length || !geometry) return '';
    const segments = this.routeSegments(path);
    const local = { left: 0, top: 0, width: plate.width, height: plate.height };
    const nodes = options.nodes === false ? '' : path.map(point => {
      const at = geometry.latLonToPoint(local, point.lat, point.lon);
      return at ? `<circle class="sculpt-road-node" cx="${at.x.toFixed(2)}" cy="${at.y.toFixed(2)}" r="3.5"></circle>` : '';
    }).join('');
    const middle = path[Math.floor((path.length - 1) / 2)];
    const centre = options.label ? geometry.latLonToPoint(local, middle.lat, middle.lon) : null;
    const label = centre ? this.pointMark(centre, '<text class="sculpt-marker-label sculpt-road-label" y="-8">'
      + `${String(options.label).replace(/&/g, '&amp;').replace(/</g, '&lt;')}</text>`) : '';
    const classes = ['sculpt-road'];
    if (options.prospective) classes.push('is-prospective');
    if (options.disabled) classes.push('is-disabled');
    if (options.sea) classes.push('is-sea-lane');
    const rail = RAIL_KINDS.includes(options.kind);
    const wall = WALL_KINDS.includes(options.kind);
    if (rail) classes.push('is-railway');
    if (wall) classes.push('is-wall');
    // A canal is drawn in the sea lanes' blue, as a solid waterway.
    if (WATERWORKS.includes(options.kind)) classes.push(`is-${options.kind}`);
    if (options.kind === 'canal') classes.push('is-sea-lane');
    if (options.kind === 'river_service') classes.push('is-river-service');
    if (options.guide) classes.push('is-navigable');
    if (options.kind && ROUTE_KIND_LABELS[options.kind]) classes.push(`is-kind-${options.kind}`);
    return `<g class="${classes.join(' ')}">`
      + this.pathMarkup(segments, plate, 'sculpt-road-casing')
      + this.pathMarkup(segments, plate, 'sculpt-road-line')
      + (rail ? this.pathMarkup(segments, plate, 'sculpt-road-line sculpt-road-ties') : '')
      + (wall ? this.wallTeethMarkup(segments, plate, options.kind) : '')
      + `${nodes}${label}</g>`;
  }

  /** A wall's teeth on the sheet, to the left of the way it was drawn, as
      every map draws them (AtlasMapGeometry.wallTeethPath). */
  wallTeethMarkup(segments, plate, kind) {
    const geometry = window.AtlasMapGeometry;
    if (!geometry?.wallTeethPath) return '';
    const local = { left: 0, top: 0, width: plate.width, height: plate.height };
    const unit = Math.max(1.6, plate.width / 900);
    const d = segments.map(segment => geometry.wallTeethPath(
      segment.map(point => geometry.latLonToPoint(local, point.lat, point.lon)).filter(Boolean),
      kind, unit)).join('');
    return d ? `<path class="sculpt-road-line sculpt-road-teeth" d="${d}"></path>` : '';
  }

  /** A drawn line's points as {lat, lon}, from [lon, lat] pairs or points. */
  routePath(points) {
    return (points || []).map(point => Array.isArray(point)
      ? { lat: Number(point[1]), lon: Number(point[0]) }
      : { lat: Number(point.lat), lon: Number(point.lon) })
      .filter(point => Number.isFinite(point.lat) && Number.isFinite(point.lon));
  }

  /** A drawn line as the rebuild lays it: straight in longitude and
      latitude, a degree at a time, split at the seam. */
  routeSegments(path) {
    const geometry = window.AtlasMapGeometry;
    if (!path.length || !geometry) return [];
    const dense = [path[0]];
    for (let index = 1; index < path.length; index += 1) {
      const start = path[index - 1];
      let dlon = path[index].lon - start.lon;
      if (dlon > 180) dlon -= 360;
      if (dlon < -180) dlon += 360;
      const dlat = path[index].lat - start.lat;
      const steps = Math.max(1, Math.ceil(Math.max(Math.abs(dlon), Math.abs(dlat))));
      for (let step = 1; step <= steps; step += 1) {
        dense.push({ lat: start.lat + dlat * step / steps,
          lon: ((start.lon + dlon * step / steps + 180) % 360 + 360) % 360 - 180 });
      }
    }
    return dense.length > 1
      ? geometry.splitAtAntimeridian(dense).filter(segment => segment.length > 1) : [];
  }

  /** Every road waiting to be applied, and the one being drawn. */
  roadsMarkup(plate) {
    const pending = (this.pendingEdits.feature_removals || [])
      .filter(operation => operation.action === 'draw' && ROUTE_TYPES.includes(operation.feature_type))
      .map(operation => this.roadMarkup(operation.points, plate, {
        label: operation.feature_name, disabled: operation.enabled === false,
        sea: operation.feature_type === 'sea_lane', kind: this.drawnRouteKind(operation) }))
      .join('');
    // A road you drew, selected in Applied edits, shows where you drew it.
    const selected = this.appliedEdits.find(operation =>
      String(operation.id) === this.selectedAppliedEditId
      && operation.action === 'draw' && ROUTE_TYPES.includes(operation.feature_type));
    const applied = selected
      ? this.roadMarkup(selected.points, plate, { label: selected.feature_name,
        sea: selected.feature_type === 'sea_lane', kind: this.drawnRouteKind(selected) }) : '';
    const gesture = this.gesture?.phase === 'road' && this.gesture.tool !== 'river-line'
      ? this.gesture : null;
    const drawingKind = gesture?.tool === 'wall'
      ? document.getElementById('editor-wall-class')?.value
      : document.getElementById('editor-road-class')?.value;
    const drawing = gesture
      ? this.roadMarkup([...gesture.points, ...(gesture.current ? [gesture.current] : [])],
        plate, { prospective: true, sea: drawingKind === 'sea_lane', kind: drawingKind })
        + this.gestureReadoutMarkup(plate)
      : '';
    const guide = this.activeTool === 'road' && drawingKind === 'river_service'
      ? this.navigableGuideMarkup(plate) : '';
    return guide + pending + applied + drawing + this.riverLinesMarkup(plate);
  }

  /** The kind a drawn route is drawn by on the sheet: a canal or a dam is
      its own; a road's or a railway's is its class. */
  drawnRouteKind(operation) {
    if (operation?.feature_type === 'river_service') return 'river_service';
    return WATERWORKS.includes(operation?.feature_type) ? operation.feature_type : operation?.road_class;
  }

  /** Reshape a road you drew: it is drawn again with the Road tool, under
      the same name and rank, and the old line goes on the next Apply. */
  redrawDrawnRoad(feature) {
    const id = String(feature?.applied_edit_id || '');
    const applied = this.appliedEdits.find(operation => String(operation.id) === id);
    if (!applied) {
      this.flashProblem(feature?.type === 'wall' ? editorText('This wall is already marked for removal')
        : editorText('This road is already marked for removal'));
      return;
    }
    this.removeAppliedEdit(id);
    if (applied.feature_type === 'wall') {
      // A wall is drawn again with the Wall tool, under the same name (the
      // one the rebuild gave it, if the author gave none) and kind: renaming
      // it is drawing it again with a new name.
      this.selectTool('wall');
      const wallName = document.getElementById('editor-wall-name');
      if (wallName) wallName.value = applied.name || feature.name || '';
      const wallKind = document.getElementById('editor-wall-class');
      if (wallKind) wallKind.value = WALL_KINDS.includes(applied.road_class) ? applied.road_class : 'great_wall';
      const title = applied.name || feature.name;
      this.flashFeedback(title
        ? editorText('Draw {name} again: click its points, Enter finishes. The old line goes when you apply.', { name: title })
        : editorText('Draw the wall again: click its points, Enter finishes. The old line goes when you apply.'));
      return;
    }
    this.selectTool('road');
    const nameInput = document.getElementById('editor-road-name');
    if (nameInput) nameInput.value = applied.name || '';
    const rank = document.getElementById('editor-road-class');
    if (rank) {
      rank.value = applied.feature_type === 'river_service' ? 'river_service'
        : ['sea_lane', ...WATERWORKS].includes(applied.feature_type) ? applied.feature_type
        : (applied.road_class || (applied.feature_type === 'railway' ? 'mainline' : 'spur'));
    }
    if (applied.feature_type === 'river_service') {
      const direction = document.getElementById('editor-river-service-direction');
      if (direction && ['both', 'downstream', 'upstream'].includes(applied.direction)) {
        direction.value = applied.direction;
      }
      this.syncRiverServiceControls();
      const title = applied.name || feature.name;
      this.flashFeedback(title
        ? editorText('Draw {name} again: click two towns on a navigable river. The old line goes when you apply.', { name: title })
        : editorText('Click two towns on a navigable river. Only reaches a boat can use are shown.'));
      return;
    }
    const roadName = applied.name || feature.name;
    this.flashFeedback(roadName
      ? editorText('Draw {name} again: click its points, Enter finishes. The old line goes when you apply.', { name: roadName })
      : editorText('Draw the road again: click its points, Enter finishes. The old line goes when you apply.'));
  }

  /* ----- drawing a river line: the water follows it where it can -------- */

  /* A river line is an applied edit stored as a drawn road is
     (world/river_inclusion.py): drawn with the same clicks, Enter and
     Backspace, staged in the same pending list and replayed by every
     rebuild. Before it is staged, the saved basins say whether it crosses a
     divide (world/river_lines.py); after a rebuild, the build's report says
     what became of it (sculpt-river-lines.js words it). */

  riverLineApi() {
    return window.AtlasSculptRiverLines || null;
  }

  /** Every river line, staged and applied, in list order. */
  riverLines() {
    const api = this.riverLineApi();
    if (!api) return [];
    const shown = operation => api.isLine(operation) || api.isBranchRemoval(operation) || api.isSource(operation);
    const pending = (this.pendingEdits.feature_removals || [])
      .map((operation, index) => ({ operation, index, applied: false }))
      .filter(row => shown(row.operation));
    const applied = this.appliedEdits
      .filter(operation => shown(operation))
      .map(operation => ({ operation, index: -1, applied: true }));
    return [...applied, ...pending];
  }

  /** The River line tool's action: `line`, `add-branch` or `remove-branch`. */
  riverLineMode() {
    const value = document.getElementById('editor-river-line-mode')?.value;
    return this.riverLineApi()?.MODES.includes(value) ? value : 'line';
  }

  suggestingRiver() {
    return ['suggest', 'suggest-branch'].includes(this.riverLineMode());
  }

  reshapingRiver() {
    return this.riverLineMode() === 'reshape';
  }

  placingRiverSource() {
    return this.riverLineMode() === 'source';
  }

  riverSourceApi() {
    return window.AtlasRiverSourceTrace || null;
  }

  riverSourceSpec(lon, lat, extra = {}) {
    const kind = document.getElementById('river-source-kind')?.value || 'spring';
    const regime = document.getElementById('river-source-regime')?.value || 'perennial';
    const strength = Number(document.getElementById('river-source-strength')?.value || 300);
    const radius = kind === 'spring' ? 0 : Number(document.getElementById('river-source-radius')?.value || 160);
    return {
      lon: Number(Number(lon).toFixed(4)),
      lat: Number(Number(lat).toFixed(4)),
      kind,
      regime,
      strength_m3s: strength,
      radius_km: radius,
      ...extra,
    };
  }

  riverSourceConsequences(trace) {
    const api = this.riverSourceApi();
    if (!api || !trace) return '';
    return api.consequencesText(trace, {
      distance: v => editorDisplayUnit('distance-km', Number(v) || 0, 0),
      area: v => editorDisplayUnit('area-km2', Number(v) || 0, 0),
      flow: v => editorDisplayUnit('flow-m3s', Number(v) || 0, 0),
    });
  }

  async loadRiverSourceField() {
    const worldId = this.currentWorldId;
    if (!worldId) return null;
    const revision = String(this.appliedRevision || 'legacy');
    const key = `${worldId}:${revision}`;
    if (this.riverSourceField && this._riverSourceFieldRevision === key) return this.riverSourceField;
    const lifecycle = this._lifecycleEpoch;
    try {
      const response = await this.request(`/api/worlds/${encodeURIComponent(worldId)}/river-source-field`);
      const data = await response.json();
      if (!this.isCurrent(lifecycle) || worldId !== this.currentWorldId || !response.ok) return null;
      this.riverSourceField = data;
      this._riverSourceFieldRevision = key;
      if (this.gesture?.riverSource) this.retraceActiveRiverSource();
      return data;
    } catch (_) {
      return null;
    }
  }

  async startRiverSourceDrag(point) {
    if (!this.currentWorldId) {
      this.flashFeedback(editorText('Open a saved world to place a river source.'));
      return;
    }
    const focused = document.activeElement;
    if (focused?.closest?.('input, textarea, select')) focused.blur();
    const field = await this.loadRiverSourceField();
    if (!field) {
      this.flashProblem(editorText('Could not read the saved terrain to trace a river source.'));
      return;
    }
    const lon = Number(point.lon.toFixed(4));
    const lat = Number(point.lat.toFixed(4));
    const spec = this.riverSourceSpec(lon, lat);
    const trace = this.riverSourceApi()?.traceRiverSource(field, spec) || null;
    const replaces = this.gesture?.riverSource ? this.gesture.replaces : null;
    this.gesture = {
      tool: 'river-line', phase: 'road', riverSource: true, replaces,
      lon, lat, spec, trace, points: [{ lon, lat }],
      press: { mode: 'river-source', moved: false },
      revision: this.currentRevision(),
    };
    this.renderRiverSourceControls();
    this.refreshImmediatePreview();
    this.flashFeedback(this.gestureNarration());
  }

  updateRiverSourceDrag(point) {
    const gesture = this.gesture;
    if (!gesture?.riverSource || !this.riverSourceField) return;
    gesture.lon = Number(point.lon.toFixed(4));
    gesture.lat = Number(point.lat.toFixed(4));
    gesture.points = [{ lon: gesture.lon, lat: gesture.lat }];
    gesture.spec = this.riverSourceSpec(gesture.lon, gesture.lat);
    gesture.trace = this.riverSourceApi()?.traceRiverSource(this.riverSourceField, gesture.spec) || null;
    this.pointerCoordinate = point;
    this.renderRiverSourceControls();
    this.refreshImmediatePreview();
    this.flashFeedback(this.gestureNarration());
  }

  async placeRiverSourceAtCenter() {
    const field = await this.loadRiverSourceField();
    if (!field) return;
    // Find the land cell nearest the centre of the grid so keyboard users always land on solid ground.
    const w = field.width, h = field.height;
    let bestLon = 0, bestLat = 0, bestDist = Infinity;
    for (let r = 0; r < h; r += 1) {
      for (let c = 0; c < w; c += 1) {
        if (!field.land[r * w + c]) continue;
        const d = Math.hypot(r - h * 0.5, c - w * 0.5);
        if (d < bestDist) {
          bestDist = d;
          bestLon = -180 + (c + 0.5) * 360 / w;
          bestLat = 90 - (r + 0.5) * 180 / h;
        }
      }
    }
    const lon = this.gesture?.riverSource ? this.gesture.lon : Number(bestLon.toFixed(4));
    const lat = this.gesture?.riverSource ? this.gesture.lat : Number(bestLat.toFixed(4));
    const spec = this.riverSourceSpec(lon, lat);
    const trace = this.riverSourceApi()?.traceRiverSource(field, spec) || null;
    this.gesture = {
      tool: 'river-line', phase: 'road', riverSource: true,
      replaces: this.gesture?.riverSource ? this.gesture.replaces : null,
      lon, lat, spec, trace, points: [{ lon, lat }],
      revision: this.currentRevision(),
    };
    this.renderRiverSourceControls();
    this.refreshImmediatePreview();
    this.flashFeedback(this.gestureNarration());
  }

  nudgeRiverSource(dLon, dLat) {
    const gesture = this.gesture;
    if (!gesture?.riverSource || !this.riverSourceField) return;
    let lon = ((gesture.lon + dLon + 180) % 360 + 360) % 360 - 180;
    const lat = Math.max(-89.5, Math.min(89.5, gesture.lat + dLat));
    gesture.lon = Number(lon.toFixed(4));
    gesture.lat = Number(lat.toFixed(4));
    gesture.points = [{ lon: gesture.lon, lat: gesture.lat }];
    this.retraceActiveRiverSource();
  }

  retraceActiveRiverSource() {
    const gesture = this.gesture;
    if (!gesture?.riverSource || !this.riverSourceField) return;
    gesture.spec = this.riverSourceSpec(gesture.lon, gesture.lat);
    gesture.trace = this.riverSourceApi()?.traceRiverSource(this.riverSourceField, gesture.spec) || null;
    this.renderRiverSourceControls();
    this.refreshImmediatePreview();
    this.flashFeedback(this.gestureNarration());
  }

  commitRiverSource() {
    const gesture = this.gesture;
    if (!gesture?.riverSource) return;
    if (!gesture.trace?.on_land) {
      this.flashFeedback(editorText('Place the source on land before staging it.'));
      return;
    }
    const spec = this.riverSourceSpec(gesture.lon, gesture.lat);
    const nameInput = document.getElementById('editor-river-line-name');
    const customName = String(nameInput?.value || '').trim();
    const rows = this.riverLines();
    const replaced = gesture.replaces
      ? rows.find(row => String(row.operation.id) === gesture.replaces) : null;
    const kindWord = spec.kind === 'rain_area' ? editorText('Rain area')
      : spec.kind === 'glacier_melt' ? editorText('Glacier melt') : editorText('Spring');
    const label = customName || `${kindWord} ${replaced ? rows.indexOf(replaced) + 1 : rows.length + 1}`;
    const record = {
      domain: 'hydrology',
      feature_type: 'river_source',
      action: 'source',
      feature_name: label,
      feature_action_label: `Add river source ${label}`,
      kind: spec.kind,
      regime: spec.regime,
      strength_m3s: spec.strength_m3s,
      radius_km: spec.radius_km,
      lon: spec.lon,
      lat: spec.lat,
      points: [[spec.lon, spec.lat]],
      traced_points: (gesture.trace.course_points || []).slice(0, 200),
      spline_points: (gesture.trace.spline_points || []).slice(0, 300),
      geometry: { type: 'Point', coordinates: [spec.lon, spec.lat] },
    };
    if (customName) record.name = customName;
    this.gesture = null;
    let id;
    if (replaced?.applied) {
      id = String(replaced.operation.id);
      this.updateAppliedDraft(this.appliedEdits.map(op => (String(op.id) === id ? { ...op, ...record } : op)),
        editorText('Changed {label}', { label }));
    } else {
      if (replaced) {
        record.id = replaced.operation.id;
        this.removePendingOperation('feature_removals', replaced.index);
      }
      id = String(this.recordOperation('feature_removals', record).id);
    }
    this.selectedRiverLineId = id;
    if (nameInput) nameInput.value = '';
    this.updateCursor();
    this.updateToolControls();
    this.renderPendingList?.();
    this.updateEditsBadge();
    this.renderRiverSourceControls();
    this.renderRiverLines();
    this.refreshImmediatePreview();
    this.flashFeedback(editorText('Staged {label}. Apply adds its water to hydrology and reports how much of the traced course formed.', { label }));
  }

  async editRiverSource(id) {
    const row = this.riverLines().find(item => String(item.operation.id) === String(id));
    if (!row || !this.riverLineApi()?.isSource(row.operation)) return;
    if (this.activeTool !== 'river-line') this.selectTool('river-line');
    else if (this.gesture) this.endGesture();
    const op = row.operation;
    const mode = document.getElementById('editor-river-line-mode');
    if (mode) mode.value = 'source';
    const setVal = (elId, val) => { const el = document.getElementById(elId); if (el && val != null) el.value = String(val); };
    setVal('river-source-kind', op.kind || 'spring');
    setVal('river-source-regime', op.regime || 'perennial');
    setVal('river-source-strength', op.strength_m3s || 300);
    setVal('river-source-radius', op.radius_km || 160);
    setVal('editor-river-line-name', op.name || '');
    this.renderRiverLineMode();
    const field = await this.loadRiverSourceField();
    const lon = Number(op.lon ?? op.points?.[0]?.[0] ?? 0);
    const lat = Number(op.lat ?? op.points?.[0]?.[1] ?? 0);
    const spec = this.riverSourceSpec(lon, lat);
    const trace = field ? (this.riverSourceApi()?.traceRiverSource(field, spec) || null) : null;
    this.gesture = {
      tool: 'river-line', phase: 'road', riverSource: true,
      replaces: String(op.id), lon, lat, spec, trace, points: [{ lon, lat }],
      revision: this.currentRevision(),
    };
    this.selectedRiverLineId = String(op.id);
    this.renderRiverSourceControls();
    this.refreshImmediatePreview();
    this.flashFeedback(this.gestureNarration());
  }

  renderRiverSourceControls() {
    const panel = document.getElementById('river-source-controls');
    if (!panel) return;
    const activeMode = this.placingRiverSource() || Boolean(this.gesture?.riverSource);
    panel.hidden = !activeMode;
    if (!activeMode) return;
    const kind = document.getElementById('river-source-kind')?.value || 'spring';
    const radiusWrap = document.getElementById('river-source-radius-wrap');
    if (radiusWrap) radiusWrap.hidden = kind === 'spring';
    const strengthEl = document.getElementById('river-source-strength');
    const strengthOut = document.getElementById('river-source-strength-value');
    if (strengthEl && strengthOut) {
      strengthOut.textContent = editorDisplayUnit('flow-m3s', Number(strengthEl.value), 0);
      strengthEl.setAttribute('aria-valuetext', strengthOut.textContent);
    }
    const radiusEl = document.getElementById('river-source-radius');
    const radiusOut = document.getElementById('river-source-radius-value');
    if (radiusEl && radiusOut) {
      radiusOut.textContent = editorDisplayUnit('distance-km', Number(radiusEl.value), 0);
      radiusEl.setAttribute('aria-valuetext', radiusOut.textContent);
    }
    const readout = document.getElementById('river-source-consequences');
    const trace = this.gesture?.riverSource ? this.gesture.trace : null;
    if (readout) {
      readout.textContent = trace ? this.riverSourceConsequences(trace) : '';
    }
    const commitBtn = document.getElementById('river-source-commit');
    const cancelBtn = document.getElementById('river-source-cancel');
    if (commitBtn) commitBtn.disabled = !trace?.on_land;
    if (cancelBtn) cancelBtn.disabled = !this.gesture?.riverSource;
  }

  splineStretchRange(index, length) {
    const span = Math.max(1, Math.min(2, Math.floor((length - 1) / 3)));
    return [Math.max(0, index - span), Math.min(length - 1, index + span)];
  }

  pushSplineUndo() {
    const gesture = this.gesture;
    if (!gesture?.spline) return;
    const snap = {
      points: gesture.points.map(p => ({ lon: p.lon, lat: p.lat })),
      activeIndex: gesture.activeIndex ?? 0,
    };
    gesture.history = [...(gesture.history || []).slice(-39), snap];
  }

  undoSplineStep() {
    const gesture = this.gesture;
    if (!gesture?.spline || !gesture.history?.length) return;
    const prev = gesture.history.pop();
    gesture.points = prev.points;
    gesture.activeIndex = Math.max(0, Math.min(gesture.points.length - 1, prev.activeIndex));
    this.renderRiverSplineControls();
    this.refreshImmediatePreview();
    this.scheduleRiverLineCheck();
    this.flashFeedback(this.gestureNarration());
  }

  selectSplineNode(index) {
    const gesture = this.gesture;
    if (!gesture?.spline || !gesture.points.length) return;
    const len = gesture.points.length;
    gesture.activeIndex = ((index % len) + len) % len;
    this.renderRiverSplineControls();
    this.refreshImmediatePreview();
    this.flashFeedback(this.gestureNarration());
  }

  addSplineBend() {
    const gesture = this.gesture;
    const api = this.riverLineApi();
    if (!gesture?.spline || !api || gesture.points.length < 2) return;
    const idx = Math.min(gesture.points.length - 2, gesture.activeIndex ?? 0);
    const side = (gesture.bendSide = -(gesture.bendSide || -1));
    const res = api.addBend(gesture.points, idx, { side });
    if (res.insertedIndex < 0) return;
    this.pushSplineUndo();
    gesture.points = res.nodes;
    gesture.activeIndex = res.insertedIndex;
    this.renderRiverSplineControls();
    this.refreshImmediatePreview();
    this.scheduleRiverLineCheck();
    this.flashFeedback(this.gestureNarration());
  }

  removeSplineNode() {
    const gesture = this.gesture;
    const api = this.riverLineApi();
    if (!gesture?.spline || !api) return;
    const res = api.removeNode(gesture.points, gesture.activeIndex ?? 0);
    if (!res.removed) {
      this.flashFeedback(editorText('Select an interior bend node to remove it.'));
      return;
    }
    this.pushSplineUndo();
    gesture.points = res.nodes;
    gesture.activeIndex = res.activeIndex;
    this.renderRiverSplineControls();
    this.refreshImmediatePreview();
    this.scheduleRiverLineCheck();
    this.flashFeedback(this.gestureNarration());
  }

  smoothSpline() {
    const gesture = this.gesture;
    const api = this.riverLineApi();
    if (!gesture?.spline || !api || gesture.points.length < 3) return;
    this.pushSplineUndo();
    const range = gesture.stretch
      ? this.splineStretchRange(gesture.activeIndex ?? 0, gesture.points.length) : null;
    gesture.points = api.smoothNodes(gesture.points, { passes: 1, strength: 0.55, range });
    this.renderRiverSplineControls();
    this.refreshImmediatePreview();
    this.scheduleRiverLineCheck();
    this.flashFeedback(this.gestureNarration());
  }

  nudgeSplineNode(dLon, dLat) {
    const gesture = this.gesture;
    const api = this.riverLineApi();
    if (!gesture?.spline || !api || !gesture.points.length) return;
    this.pushSplineUndo();
    const idx = gesture.activeIndex ?? 0;
    if (gesture.stretch) {
      const [lo, hi] = this.splineStretchRange(idx, gesture.points.length);
      gesture.points = api.shiftStretch(gesture.points, lo, hi, dLon, dLat);
    } else {
      gesture.points = api.nudgeNode(gesture.points, idx, dLon, dLat);
    }
    this.renderRiverSplineControls();
    this.refreshImmediatePreview();
    this.scheduleRiverLineCheck();
    this.flashFeedback(this.gestureNarration());
  }

  openRiverSpline(data) {
    const nodes = (data.nodes || []).map(([lon, lat]) => ({
      lon: Number(Number(lon).toFixed(4)), lat: Number(Number(lat).toFixed(4)),
    }));
    if (nodes.length < 2) return;
    this.gesture = {
      tool: 'river-line', phase: 'road', spline: true,
      points: nodes, activeIndex: Math.floor(nodes.length / 2),
      stretch: false, history: [], course: data.course || null,
      pickedRiver: data.river || '', pickedRank: data.rank || null,
      revision: this.currentRevision(),
    };
    const nameInput = document.getElementById('editor-river-line-name');
    if (nameInput) nameInput.value = data.river || '';
    const replace = document.getElementById('editor-river-line-replace');
    if (replace) replace.checked = Boolean(data.course);
    this.renderRiverLineMode();
    this.renderRiverSplineControls();
    this.renderRiverLineHint();
    this.updateToolControls();
    this.refreshImmediatePreview();
    this.scheduleRiverLineCheck();
    this.flashFeedback(this.gestureNarration());
  }

  async pickRiverAt(point) {
    const worldId = this.currentWorldId;
    if (!worldId) return this.flashFeedback(editorText('Open a saved world to edit its rivers.'));
    const lifecycle = this._lifecycleEpoch;
    try {
      const response = await this.request(`/api/worlds/${encodeURIComponent(worldId)}/river-pick`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          lon: Number(point.lon.toFixed(4)), lat: Number(point.lat.toFixed(4)),
          active_revision: this.currentRevision(),
        }),
      });
      const data = await response.json();
      if (!this.isCurrent(lifecycle) || worldId !== this.currentWorldId) return;
      if (!response.ok) throw new Error(data.error || editorText('The river could not be read'));
      if (!data.found) {
        this.flashFeedback(editorSaid(data, 'message') || editorText('No river runs near that click.'));
        return;
      }
      this.openRiverSpline(data);
    } catch (error) {
      if (!this.isCurrent(lifecycle) || error?.name === 'AbortError') return;
      this.flashProblem(error.message || editorText('The river could not be read'));
    }
  }

  async pickRiverByRank(rank) {
    const worldId = this.currentWorldId;
    if (!worldId) return;
    const lifecycle = this._lifecycleEpoch;
    try {
      const response = await this.request(`/api/worlds/${encodeURIComponent(worldId)}/river-pick`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ rank: Number(rank), active_revision: this.currentRevision() }),
      });
      const data = await response.json();
      if (!this.isCurrent(lifecycle) || worldId !== this.currentWorldId) return;
      if (!response.ok) throw new Error(data.error || editorText('The river could not be read'));
      if (!data.found) {
        this.flashFeedback(editorSaid(data, 'message') || editorText('That river could not be found.'));
        return;
      }
      this.openRiverSpline(data);
    } catch (error) {
      if (!this.isCurrent(lifecycle) || error?.name === 'AbortError') return;
      this.flashProblem(error.message || editorText('The river could not be read'));
    }
  }

  pressRiverSpline(event, point) {
    const gesture = this.gesture;
    const api = this.riverLineApi();
    if (!gesture?.spline || !api) return;
    const focused = document.activeElement;
    if (focused?.closest?.('input, textarea, select')) focused.blur();
    const press = {
      x: event.clientX, y: event.clientY, lastX: event.clientX, lastY: event.clientY,
      moved: false, startLon: Number(point.lon.toFixed(4)), startLat: Number(point.lat.toFixed(4)),
    };
    for (let index = gesture.points.length - 1; index >= 0; index -= 1) {
      if (this.pointerNearCoordinate(event, gesture.points[index], GESTURE_FINISH_PX + 2)) {
        gesture.activeIndex = index;
        const [lo, hi] = this.splineStretchRange(index, gesture.points.length);
        gesture.press = {
          ...press, mode: gesture.stretch ? 'stretch' : 'spline-node', index,
          stretchLo: lo, stretchHi: hi,
          startPoints: gesture.points.map(p => ({ lon: p.lon, lat: p.lat })),
        };
        this.renderRiverSplineControls();
        this.refreshImmediatePreview();
        this.flashFeedback(this.gestureNarration());
        return;
      }
    }
    // Click near the spline curve inserts a new bend node right there and drags it.
    const geometry = window.AtlasMapGeometry;
    const img = document.getElementById('active-map-img');
    const frame = editorAppBridge().currentGeoFrame?.() || null;
    const rect = img && geometry ? geometry.geoRectForImage(img, frame) : null;
    let nearCurve = false;
    if (geometry && rect) {
      const curve = api.evaluateSpline(gesture.points);
      const screen = curve.map(p => geometry.latLonToPoint(rect, p.lat, p.lon)).filter(Boolean);
      for (let i = 0; i < screen.length - 1; i += 1) {
        const a = screen[i], b = screen[i + 1];
        const dx = b.x - a.x, dy = b.y - a.y;
        const len2 = dx * dx + dy * dy;
        const t = len2 > 1e-6 ? Math.max(0, Math.min(1, ((event.clientX - a.x) * dx + (event.clientY - a.y) * dy) / len2)) : 0;
        if (Math.hypot(event.clientX - (a.x + t * dx), event.clientY - (a.y + t * dy)) <= 22) {
          nearCurve = true;
          break;
        }
      }
    }
    if (nearCurve) {
      const res = api.insertNodeOnSegment(gesture.points, point.lon, point.lat);
      if (res.insertedIndex >= 0) {
        this.pushSplineUndo();
        gesture.points = res.nodes;
        gesture.activeIndex = res.insertedIndex;
        const [lo, hi] = this.splineStretchRange(res.insertedIndex, gesture.points.length);
        gesture.press = {
          ...press, mode: gesture.stretch ? 'stretch' : 'spline-node', index: res.insertedIndex,
          stretchLo: lo, stretchHi: hi,
          startPoints: gesture.points.map(p => ({ lon: p.lon, lat: p.lat })),
        };
        this.renderRiverSplineControls();
        this.refreshImmediatePreview();
        this.scheduleRiverLineCheck();
        this.flashFeedback(this.gestureNarration());
        return;
      }
    }
    this.flashFeedback(editorText('Drag a node, click along the spline to add a bend, or press Enter to stage.'));
  }

  renderRiverSplineControls() {
    const panel = document.getElementById('river-spline-controls');
    if (!panel) return;
    const reshaping = this.reshapingRiver();
    const spline = Boolean(this.gesture?.tool === 'river-line' && this.gesture.spline);
    panel.hidden = !reshaping && !spline;
    const select = document.getElementById('river-spline-select');
    const selectLabel = document.getElementById('river-spline-select-label');
    if (select && selectLabel) {
      select.hidden = !reshaping;
      selectLabel.hidden = !reshaping;
      if (reshaping) {
        const chosen = spline && this.gesture.pickedRank ? String(this.gesture.pickedRank) : '';
        const options = [new Option(editorText('Choose a river…'), '')];
        for (const river of this.worldRivers || []) {
          const flow = river.discharge_m3s ? ` · ${editorDisplayUnit('flow-m3s', river.discharge_m3s, 0)}` : '';
          options.push(new Option(`${river.name}${flow}`, String(river.rank)));
        }
        select.replaceChildren(...options);
        select.value = chosen;
      }
    }
    const nodeBar = document.getElementById('river-spline-node-bar');
    const editBar = document.getElementById('river-spline-edit-bar');
    if (nodeBar) nodeBar.hidden = !spline;
    if (editBar) editBar.hidden = !spline;
    if (!spline) return;
    const count = this.gesture.points.length;
    const idx = Math.max(0, Math.min(count - 1, this.gesture.activeIndex ?? 0));
    this.gesture.activeIndex = idx;
    const status = document.getElementById('river-spline-node-status');
    if (status) {
      status.textContent = editorText('Node {index} / {count}', { index: idx + 1, count });
    }
    const removeBtn = document.getElementById('river-spline-remove-node');
    if (removeBtn) removeBtn.disabled = count <= 2 || idx === 0 || idx === count - 1;
    const smoothBtn = document.getElementById('river-spline-smooth');
    if (smoothBtn) smoothBtn.disabled = count < 3;
    const stretch = document.getElementById('river-spline-stretch');
    if (stretch) stretch.checked = Boolean(this.gesture.stretch);
    const undoBtn = document.getElementById('river-spline-undo');
    if (undoBtn) undoBtn.disabled = !(this.gesture.history?.length);
  }

  renderRiverDimensions() {
    for (const [id, kind] of [['river-valley-width', 'distance-km'], ['river-cut-depth', 'length-m'],
      ['river-meander', null]]) {
      const input = document.getElementById(id);
      const output = document.getElementById(id + '-value');
      if (!input || !output) continue;
      output.textContent = kind ? editorDisplayUnit(kind, Number(input.value))
        : editorDeviceNumber(input.value / 100, { style: 'percent' });
      input.setAttribute('aria-valuetext', output.textContent);
    }
  }

  riverParent(id) {
    if (!id) return null;
    return this.riverLines().find(({ operation }) => operation.id === id
      && operation.enabled !== false && this.riverLineApi().isLine(operation))?.operation;
  }

  riverRouteHint() {
    if (!this.gesture?.source) return '';
    if (!this.gesture.routes) return editorText('Finding downhill routes…');
    if (this.gesture.routes.length) return editorText('Choose a route in the Sculptor to preview and stage it.');
    return this.gesture.parentId ? editorText('No downhill route reaches that river from here.')
      : editorText('No downhill route reaches the sea or a lake from here.');
  }

  renderRiverChoices() {
    const select = document.getElementById('river-route-options');
    const group = document.getElementById('river-route-choice');
    if (!select || !group) return;
    const gesture = this.gesture;
    const routes = gesture?.routes || [];
    group.hidden = !routes.length;
    select.replaceChildren(...routes.map((route, index) => {
      const end = route.end === 'join' ? this.riverParent(gesture.parentId)?.feature_name
        : route.end === 'lake' ? editorText('Lake') : editorText('Sea');
      return new Option(editorText('Route {number} · {end}', { number: index + 1, end }), String(index));
    }));
    if (routes.length) select.value = String(gesture.routeIndex);
  }

  previewRiverRoute(index) {
    const route = this.gesture?.routes?.[index];
    if (!route) return;
    // A new selection also invalidates a final check still in flight.
    this.gesture = { ...this.gesture, routeIndex: index, check: null, saving: false,
      points: route.points.map(([lon, lat]) => ({ lon, lat })) };
    this.renderRiverChoices();
    this.renderRiverLineHint();
    this.refreshImmediatePreview();
  }

  async suggestRiverAt(source) {
    const world = this.currentWorldId;
    if (!world) return this.flashFeedback(editorText('Open a saved world to draw its rivers.'));
    const parentId = this.riverLineMode() === 'suggest-branch'
      ? document.getElementById('river-route-parent').value : null;
    const parent = this.riverParent(parentId);
    if (this.riverLineMode() === 'suggest-branch' && !parent) {
      return this.flashFeedback(editorText('Stage a river line first, then choose it here.'));
    }
    const lifecycle = this._lifecycleEpoch;
    const gesture = { tool: 'river-line', phase: 'road', points: [], source, parentId,
      revision: this.currentRevision() };
    this.gesture = gesture;
    this.renderRiverChoices();
    this.renderRiverLineHint();
    this.refreshImmediatePreview();
    try {
      const response = await this.request(`/api/worlds/${encodeURIComponent(world)}/river-suggestions`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source: [source.lon, source.lat], parent: parent?.points,
          meander: Number(document.getElementById('river-meander').value), active_revision: gesture.revision }),
      });
      const data = await response.json();
      if (this.gesture !== gesture || !this.isCurrent(lifecycle)) return;
      if (!response.ok) throw new Error(editorText(data.error || 'The line could not be checked'));
      gesture.routes = data.routes;
      this.previewRiverRoute(0);
      this.renderRiverLineHint();
      this.flashFeedback(this.riverRouteHint());
    } catch (error) {
      if (this.gesture !== gesture || !this.isCurrent(lifecycle) || error?.name === 'AbortError') return;
      this.endGesture();
      this.flashProblem(error.message);
    }
  }

  /** Taking a branch away needs no name, valley or old course. */
  renderRiverLineMode() {
    const removing = this.riverLineMode() === 'remove-branch';
    const suggest = this.suggestingRiver();
    const reshape = this.reshapingRiver();
    const source = this.placingRiverSource();
    document.getElementById('river-route-source').hidden = !suggest;
    document.getElementById('river-route-parent-label').hidden = this.riverLineMode() !== 'suggest-branch';
    const carve = document.getElementById('river-draw-valley');
    document.getElementById('river-draw-valley-label').hidden = removing || suggest || source;
    document.getElementById('river-valley-controls').hidden = removing || source || (!suggest && !carve.checked);
    this.renderRiverChoices();
    this.renderRiverSplineControls();
    this.renderRiverSourceControls();
    this.renderRiverDimensions();
    for (const id of ['editor-river-line-name']) {
      const input = document.getElementById(id);
      if (input) input.hidden = removing;
      const label = document.querySelector(`label[for="${id}"]`);
      if (label) label.hidden = removing;
    }
    const keep = document.querySelector('label[for="editor-river-line-keep"]');
    if (keep) keep.hidden = removing || suggest || carve.checked || reshape || source;
  }

  /** Take one branch of a river away (world/river_branches.py): the saved
      world says which branch the click is on, and it is staged with its
      channels drawn dashed. The main stem is not a branch. */
  async removeRiverBranchAt(point) {
    if (!this.currentWorldId) {
      this.flashFeedback(editorText('Open a saved world to edit its rivers.'));
      return;
    }
    const lifecycle = this._lifecycleEpoch;
    const worldId = this.currentWorldId;
    let check;
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/river-branch-check`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lon: Number(point.lon.toFixed(4)), lat: Number(point.lat.toFixed(4)) }),
        });
      check = await response.json();
      if (!this.isCurrent(lifecycle) || worldId !== this.currentWorldId) return;
      if (!response.ok) throw new Error(check.error || editorText('The branch could not be read'));
    } catch (error) {
      if (!this.isCurrent(lifecycle) || error?.name === 'AbortError') return;
      this.flashProblem(error.message || 'The branch could not be read');
      return;
    }
    this.riverBranchCheck = check;
    this.renderRiverLineHint();
    if (!check.found) {
      this.flashFeedback(editorSaid(check, 'message'));
      return;
    }
    const api = this.riverLineApi();
    const twice = this.riverLines().find(row => api.isBranchRemoval(row.operation)
      && row.operation.lon === check.lon && row.operation.lat === check.lat);
    if (twice) {
      this.flashFeedback(editorText('{name} is already taken away.', { name: this.riverLineName(twice.operation) }));
      return;
    }
    const label = `Branch of ${check.river}`;
    const id = String(this.recordOperation('feature_removals', {
      domain: 'hydrology', feature_type: 'river', action: 'remove_branch',
      feature_name: label, feature_action_label: `Remove a branch of ${check.river}`,
      lon: check.lon, lat: check.lat, river: check.river, paths: check.paths,
      geometry: { type: 'Point', coordinates: [check.lon, check.lat] },
    }).id);
    this.selectedRiverLineId = id;
    this.updateToolControls();
    this.renderPendingList?.();
    this.updateEditsBadge();
    this.renderRiverLines();
    this.refreshImmediatePreview();
    this.flashFeedback(editorText('Staged: {message} Apply re-runs the water and everything after it.', { message: editorSaid(check, 'message') }));
  }

  /** A river line's name as the reader sees it. "Branch of X" is saved in
      English, which every export and rebuild reads, and is said here in the
      reader's language; any other name is the author's, said as written. */
  riverLineName(operation, fallback = '') {
    const river = operation?.river || operation?.branch?.river;
    const name = operation?.feature_name || fallback;
    return river && name === `Branch of ${river}` ? editorText('Branch of {river}', { river }) : name;
  }

  /** A river line's saved action label ("Draw …", "Remove a branch of …",
      "Keep the valley of …"), as the reader sees it. */
  riverLineActionLabel(operation) {
    const label = operation?.feature_action_label || '';
    const name = operation?.feature_name;
    const river = operation?.river || operation?.branch?.river;
    if (river && label === `Remove a branch of ${river}`) return editorText('Remove a branch of {river}', { river });
    if (name && label === `Draw ${name}`) return editorText('Draw {name}', { name: this.riverLineName(operation) });
    if (name && label === `Keep the valley of ${name}`) {
      return editorText('Keep the valley of {name}', { name: this.riverLineName(operation) });
    }
    return label;
  }

  /** The Keep its valley edit that goes with a line, staged or applied. */
  riverLineKeep(id) {
    const api = this.riverLineApi();
    return api?.keepOf(this.pendingEdits.elevation_nudges, id)
      || api?.keepOf(this.appliedEdits, id) || null;
  }

  addRiverLinePoint(event, point) {
    const focused = document.activeElement;
    if (focused?.closest?.('input, textarea, select')) focused.blur();
    if (!this.currentWorldId) {
      this.flashFeedback(editorText('Open a saved world to draw its rivers.'));
      return;
    }
    const api = this.riverLineApi();
    const node = { lat: Number(point.lat.toFixed(4)), lon: Number(point.lon.toFixed(4)) };
    let gesture = this.gesture;
    const press = { x: event.clientX, y: event.clientY, lastX: event.clientX,
      lastY: event.clientY, moved: false };
    if (gesture?.phase === 'road' && gesture.tool === 'river-line') {
      // A point already down is picked up: dragged, it moves; the last one
      // clicked again finishes the line, as the Road tool's does.
      for (let index = gesture.points.length - 1; index >= 0; index -= 1) {
        if (this.pointerNearCoordinate(event, gesture.points[index], GESTURE_FINISH_PX)) {
          gesture.press = { ...press, mode: 'point', index, node };
          return;
        }
      }
      if (gesture.points.length >= (api?.MAX_POINTS || ROAD_MAX_POINTS)) {
        this.flashFeedback(editorText('A river line holds at most {count} points — press Enter to save it', { count: api?.MAX_POINTS || ROAD_MAX_POINTS }));
        return;
      }
      gesture.points.push(node);
    } else {
      gesture = { tool: 'river-line', phase: 'road', points: [node] };
      this.gesture = gesture;
    }
    gesture.current = node;
    gesture.press = { ...press, mode: 'sketch' };
    this.pointerCoordinate = point;
    this.flashFeedback(this.gestureNarration());
    this.updateToolControls();
    this.refreshImmediatePreview();
    this.scheduleRiverLineCheck();
  }

  /** A held press on the line: a point being dragged, or a course sketched
      a point every few pixels. True when it took the move. */
  moveRiverLinePress(event, point) {
    const gesture = this.gesture;
    if (gesture?.riverSource) {
      if (gesture.press && (event.buttons & 1)) {
        gesture.press.moved = true;
        this.updateRiverSourceDrag(point);
      }
      return true;
    }
    const press = gesture?.press;
    if (!press || !(event.buttons & 1)) return false;
    if (!press.moved && Math.hypot(event.clientX - press.x, event.clientY - press.y) < GESTURE_MOVE_PX) {
      return true;
    }
    if (!press.moved && (press.mode === 'spline-node' || press.mode === 'stretch')) {
      this.pushSplineUndo();
    }
    press.moved = true;
    const node = { lat: Number(point.lat.toFixed(4)), lon: Number(point.lon.toFixed(4)) };
    const api = this.riverLineApi();
    if (press.mode === 'stretch' && api) {
      let dLon = node.lon - press.startLon;
      if (dLon > 180) dLon -= 360;
      if (dLon < -180) dLon += 360;
      const dLat = node.lat - press.startLat;
      gesture.points = api.shiftStretch(press.startPoints, press.stretchLo, press.stretchHi, dLon, dLat);
      gesture.current = null;
    } else if (press.mode === 'spline-node' || press.mode === 'point') {
      gesture.points[press.index] = node;
      gesture.current = null;
    } else {
      gesture.current = node;
      if (Math.hypot(event.clientX - press.lastX, event.clientY - press.lastY)
          >= (api?.SKETCH_STEP_PX || 14)
          && gesture.points.length < (api?.MAX_POINTS || ROAD_MAX_POINTS)) {
        gesture.points.push(node);
        press.lastX = event.clientX;
        press.lastY = event.clientY;
      }
    }
    this.pointerCoordinate = point;
    this.flashFeedback(this.gestureNarration());
    this.refreshImmediatePreview();
    return true;
  }

  endRiverLinePress() {
    const gesture = this.gesture;
    const press = gesture?.press;
    if (!press) return;
    gesture.press = null;
    if (gesture.riverSource) {
      this.renderRiverSourceControls();
      return;
    }
    if (press.mode === 'spline-node' || press.mode === 'stretch') {
      this.renderRiverSplineControls();
      if (press.moved) this.scheduleRiverLineCheck();
      return;
    }
    if (press.mode === 'point' && !press.moved) {
      if (press.index === gesture.points.length - 1 && gesture.points.length >= 2) {
        this.finishRiverLine();
        return;
      }
      // A click beside an earlier point, not a drag, still adds the next
      // point there, as a click anywhere else does.
      if (gesture.points.length < (this.riverLineApi()?.MAX_POINTS || ROAD_MAX_POINTS)) {
        gesture.points.push(press.node);
        gesture.current = press.node;
        this.flashFeedback(this.gestureNarration());
        this.refreshImmediatePreview();
        this.scheduleRiverLineCheck();
      }
      return;
    }
    if (press.moved) this.scheduleRiverLineCheck();
  }

  /** Ask which basins the line crosses once the pointer has rested. */
  scheduleRiverLineCheck() {
    if (this._riverLineCheckTimer) this.cancelLater(this._riverLineCheckTimer);
    this._riverLineCheckTimer = this.later(() => {
      this._riverLineCheckTimer = null;
      const gesture = this.gesture;
      if (gesture?.tool !== 'river-line' || gesture.points.length < 2) {
        this.renderRiverLineHint();
        return;
      }
      this.checkRiverLine(gesture.points).then(check => {
        if (!check || this.gesture !== gesture) return;
        gesture.check = check;
        this.renderRiverLineHint();
        this.refreshImmediatePreview();
      });
    }, 350);
  }

  /** The saved world's reading of a line (studio_routes river-line-check):
      its basins, any divide it crosses, and with keepValley the valley keep.
      Null when it could not be read; the problem is shown. */
  async checkRiverLine(points, { keepValley = false, final = false } = {}) {
    const lifecycle = this._lifecycleEpoch;
    const worldId = this.currentWorldId;
    if (!worldId) return null;
    const sequence = ++this._riverLineCheckSequence;
    const parent = this.riverParent(this.gesture?.parentId);
    const checkPoints = this.gesture?.spline
      ? (this.riverLineApi()?.evaluateSpline?.(points) || points) : points;
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/river-line-check`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            points: checkPoints.map(point => [point.lon, point.lat]),
            keep_valley: keepValley,
            branch: this.riverLineMode() === 'add-branch' || Boolean(this.gesture?.parentId),
            parent: parent && { points: parent.points, feature_name: parent.feature_name },
            active_revision: this.gesture?.revision || this.currentRevision(),
          }),
        });
      const data = await response.json();
      if (!this.isCurrent(lifecycle) || worldId !== this.currentWorldId) return null;
      if (!response.ok) throw new Error(data.error || editorText('The line could not be checked'));
      return sequence === this._riverLineCheckSequence || keepValley || final ? data : null;
    } catch (error) {
      if (!this.isCurrent(lifecycle) || error?.name === 'AbortError') return null;
      this.flashProblem(error.message || editorText('The line could not be checked'));
      return null;
    }
  }

  /* A finished line is checked against the saved basins once more, with
     its valley keep when asked for; a line across a divide is saved only
     when the author says so, and otherwise stays open to adjust. */
  async finishRiverLine() {
    const gesture = this.gesture;
    if (gesture?.phase !== 'road' || gesture.tool !== 'river-line') return;
    if (gesture.riverSource) {
      this.commitRiverSource();
      return;
    }
    if (gesture.source && !gesture.routes?.length) return;
    if (gesture.parentId && !this.riverParent(gesture.parentId)) {
      this.endGesture();
      this.flashFeedback(editorText('Stage a river line first, then choose it here.'));
      return;
    }
    if (gesture.points.length < 2) {
      this.flashFeedback(editorText('A river line needs at least two points'));
      return;
    }
    if (gesture.saving) return;
    const lifecycle = this._lifecycleEpoch;
    const shaped = Boolean(gesture.source || document.getElementById('river-draw-valley').checked);
    const keep = !shaped && Boolean(document.getElementById('editor-river-line-keep')?.checked);
    gesture.saving = true;
    this.flashFeedback(editorText('Checking the line against the river systems…'));
    // The check a pause would have asked for is this one; a pause timer
    // still running would start a newer check and make this one stale, so
    // Enter pressed soon after the last click did nothing on a slow machine.
    if (this._riverLineCheckTimer) {
      this.cancelLater(this._riverLineCheckTimer);
      this._riverLineCheckTimer = null;
    }
    let check;
    try {
      check = await this.checkRiverLine(gesture.points, { keepValley: keep, final: true });
    } finally {
      gesture.saving = false;
    }
    if (!this.isCurrent(lifecycle) || this.gesture !== gesture || !check) return;
    gesture.check = check;
    this.renderRiverLineHint();
    this.refreshImmediatePreview();
    if (this.riverLineMode() === 'add-branch' || gesture.parentId) {
      const join = check.join?.joins;
      if (!join) {
        this.flashFeedback(editorSaid(check.join, 'message') || editorText('A branch has to end on a river'));
        return;
      }
      gesture.points[check.join.end === 'first' ? 0 : gesture.points.length - 1] = {
        lat: Number(join.lat), lon: Number(join.lon) };
      gesture.branch = { joins: join, river: check.join.river };
      if (gesture.parentId) gesture.branch.parent_id = gesture.parentId;
    }
    if (check.crosses_divide && !gesture.source) {
      const replacing = this.riverLineReplacement(check)
        ? ` ${editorText("Replacing the old course hands {river}'s water to the other side.",
          { river: editorSaid(check.course, 'label') || editorText('the river') })}` : '';
      const save = await editorAppBridge().requestConfirmation?.({
        eyebrow: editorText('River line'),
        title: editorText('This line crosses a divide'),
        description: `${editorSaid(check, 'message')}${replacing} `
          + editorText('Save it anyway, or cancel to adjust the line: drag a point to move it, or Backspace takes the last one back.'),
        confirmLabel: editorText('Save anyway'),
      });
      if (!this.isCurrent(lifecycle) || this.gesture !== gesture) return;
      if (!save) {
        this.flashFeedback(editorText('Adjust the line: drag a point to move it, or Backspace takes the last one back'));
        return;
      }
    }
    this.saveRiverLine(gesture, check, keep, shaped);
  }

  saveRiverLine(gesture, check, keep, shaped = Boolean(gesture.source)) {
    const api = this.riverLineApi();
    const nameInput = document.getElementById('editor-river-line-name');
    const name = String(nameInput?.value || '').trim();
    // One reading of the list: each call builds new rows, so a row found in
    // one is not in another (an edited line was relabelled "River line 0").
    const rows = this.riverLines();
    const replaced = gesture.replaces
      ? rows.find(row => String(row.operation.id) === gesture.replaces) : null;
    const label = name || (gesture.branch ? `Branch of ${gesture.branch.river}`
      : api.label(name, replaced ? rows.indexOf(replaced) + 1 : rows.length + 1));
    const evaluated = gesture.spline ? (api.evaluateSpline?.(gesture.points) || gesture.points) : gesture.points;
    const points = evaluated.map(point => [point.lon, point.lat]);
    const middle = evaluated[Math.floor((evaluated.length - 1) / 2)];
    const record = {
      domain: 'hydrology', action: 'draw', feature_type: 'river',
      feature_name: label, feature_action_label: `Draw ${label}`,
      points, lat: middle.lat, lon: middle.lon,
      geometry: { type: 'Point', coordinates: [middle.lon, middle.lat] },
    };
    if (gesture.spline) {
      record.spline_nodes = gesture.points.map(point => [point.lon, point.lat]);
    }
    if (shaped) {
      record.valley_width_km = Number(document.getElementById('river-valley-width').value);
      record.cut_depth_m = Number(document.getElementById('river-cut-depth').value);
    }
    if (name) record.name = name;
    if (gesture.branch) record.branch = gesture.branch;
    // The old course it replaces, as the check read it for these points.
    const course = gesture.branch ? null : this.riverLineReplacement(check);
    if (course) record.replaces = course;
    this.gesture = null;
    let id;
    if (replaced?.applied) {
      // An applied line keeps its identity: its points change in place, and
      // its old valley keep and old course go with the old points.
      id = String(replaced.operation.id);
      const { name: _old, replaces: _course, branch: _branch, ...kept } = replaced.operation;
      this.updateAppliedDraft(this.appliedEdits
        .filter(operation => String(operation.source_line_id || '') !== id)
        .map(operation => (String(operation.id) === id
          ? { ...kept, ...record } : operation)), editorText('Changed {label}', { label }));
      this.removeRiverLineKeep(id);
    } else {
      if (replaced) {
        record.id = replaced.operation.id;
        this.removePendingOperation('feature_removals', replaced.index);
      }
      id = String(this.recordOperation('feature_removals', record).id);
    }
    if (keep && check?.keep_operation) {
      this.recordOperation('elevation_nudges', {
        ...check.keep_operation, source_line_id: id,
        feature_name: label, feature_action_label: `Keep the valley of ${label}`,
      });
    }
    this.selectedRiverLineId = id;
    if (nameInput) nameInput.value = '';
    // Replacing is a choice about one course, never carried to the next line.
    const replace = document.getElementById('editor-river-line-replace');
    if (replace) replace.checked = false;
    this.updateCursor();
    this.updateToolControls();
    this.renderPendingList?.();
    this.updateEditsBadge();
    this.renderRiverLineHint();
    this.renderRiverLineMode();
    this.flashFeedback(record.cut_depth_m !== undefined
      ? editorText('Staged {label}. Apply carves its valley and re-runs the water.', { label })
      : keep
      ? (course
        ? editorText('Staged {label}. Apply re-runs the water and everything after it; its valley keeps its saved heights, and its old course goes dry.', { label })
        : editorText('Staged {label}. Apply re-runs the water and everything after it; its valley keeps its saved heights.', { label }))
      : (course
        ? editorText('Staged {label}. Apply re-runs the water and everything after it; the terrain stays as it is, and its old course goes dry.', { label })
        : editorText('Staged {label}. Apply re-runs the water and everything after it; the terrain stays as it is.', { label })));
  }

  /** Withdraw a staged valley keep that went with a line. */
  removeRiverLineKeep(id) {
    const index = (this.pendingEdits.elevation_nudges || []).findIndex(
      operation => String(operation.source_line_id || '') === String(id));
    if (index >= 0) this.removePendingOperation('elevation_nudges', index);
  }

  /** Draw a saved line again: its points are the line being drawn, to move,
      extend or take back; Enter saves it in place of the old one. */
  editRiverLine(id) {
    const row = this.riverLines().find(item => String(item.operation.id) === String(id));
    if (!row) return;
    if (this.riverLineApi()?.isSource(row.operation)) {
      this.editRiverSource(id);
      return;
    }
    if (!this.riverLineApi().isLine(row.operation)) return;
    if (this.activeTool !== 'river-line') this.selectTool('river-line');
    else if (this.gesture) this.endGesture();
    const operation = row.operation;
    const mode = document.getElementById('editor-river-line-mode');
    const isSpline = Array.isArray(operation.spline_nodes) && operation.spline_nodes.length >= 2;
    if (mode) mode.value = operation.branch ? 'add-branch' : isSpline ? 'reshape' : 'line';
    const rawPoints = isSpline ? operation.spline_nodes : operation.points;
    const editPoints = this.routePath(rawPoints).map(point => ({
      lat: Number(point.lat.toFixed(4)), lon: Number(point.lon.toFixed(4)) }));
    this.gesture = {
      parentId: this.riverParent(operation.branch?.parent_id)?.id,
      tool: 'river-line', phase: 'road', replaces: String(operation.id), current: null,
      spline: isSpline, activeIndex: Math.floor(editPoints.length / 2),
      stretch: false, history: [], course: operation.replaces || null,
      pickedRiver: operation.feature_name || operation.name || '',
      points: editPoints,
    };
    const carve = document.getElementById('river-draw-valley');
    carve.checked = operation.valley_width_km !== undefined;
    if (carve.checked) {
      document.getElementById('river-valley-width').value = operation.valley_width_km;
      document.getElementById('river-cut-depth').value = operation.cut_depth_m;
    }
    this.renderRiverLineMode();
    const nameInput = document.getElementById('editor-river-line-name');
    if (nameInput) nameInput.value = operation.name || '';
    const keep = document.getElementById('editor-river-line-keep');
    if (keep) keep.checked = Boolean(this.riverLineKeep(operation.id));
    // Still replacing its old course unless the author unticks it, which
    // gives the old course back on the next rebuild.
    const replace = document.getElementById('editor-river-line-replace');
    if (replace) replace.checked = Boolean(operation.replaces);
    this.selectedRiverLineId = String(operation.id);
    this.updateToolControls();
    this.refreshImmediatePreview();
    this.renderRiverLines();
    this.scheduleRiverLineCheck();
    this.flashFeedback(operation.feature_name
      ? editorText('Editing {name}: drag a point to move it, click to add one at the end, Backspace takes the last back, Enter saves', { name: operation.feature_name })
      : editorText('Editing the river line: drag a point to move it, click to add one at the end, Backspace takes the last back, Enter saves'));
  }

  deleteRiverLine(id) {
    const row = this.riverLines().find(item => String(item.operation.id) === String(id));
    if (!row) return;
    if (this.gesture?.replaces === String(id)) this.endGesture();
    if (row.applied) this.removeAppliedEdit(String(id));
    else this.removePendingOperation('feature_removals', row.index);
    if (this.selectedRiverLineId === String(id)) this.selectedRiverLineId = null;
    this.renderPendingList?.();
    this.updateEditsBadge();
  }

  /** What the last build made of each line (studio_routes river-lines).
      After a rebuild the lines' outcomes are said once. */
  async loadRiverLineOutcomes({ includeRivers = false } = {}) {
    const lifecycle = this._lifecycleEpoch;
    const worldId = this.currentWorldId;
    const revision = String(this.appliedRevision || 'legacy');
    const key = `${worldId}:${revision}`;
    if (!worldId || (this._riverLineOutcomeRevision === key && (!includeRivers || this._worldRiversRevision === key))) return;
    const hasApplied = this.appliedBaseline.some(operation => this.riverLineApi()?.isLine(operation)
      || this.riverLineApi()?.isBranchRemoval(operation)
      || this.riverLineApi()?.isSource(operation));
    if (!hasApplied && !includeRivers) {
      this.riverLineOutcomes = new Map();
      this.riverSourceOutcomes = new Map();
      this._riverLineOutcomeRevision = key;
      this.renderRiverLines();
      return;
    }
    try {
      const response = await this.request(
        `/api/worlds/${encodeURIComponent(worldId)}/river-lines`);
      const data = await response.json();
      if (!this.isCurrent(lifecycle) || worldId !== this.currentWorldId || !response.ok) return;
      const before = this._riverLineOutcomeRevision;
      this.riverLineOutcomes = new Map((data.lines || []).map(row => [String(row.id), row]));
      this.riverSourceOutcomes = new Map((data.sources || []).map(row => [String(row.id), row]));
      this.worldRivers = Array.isArray(data.rivers) ? data.rivers : [];
      this._riverLineOutcomeRevision = key;
      this._worldRiversRevision = key;
      this.renderRiverLines();
      this.renderRiverSplineControls();
      this.renderAppliedEdits();
      this.refreshImmediatePreview();
      // A rebuild just applied them: say what became of each, once.
      if (before && before.startsWith(`${worldId}:`) && this.riverLineOutcomes.size) {
        const api = this.riverLineApi();
        const counts = {};
        for (const row of this.riverLineOutcomes.values()) {
          const kind = api.outcome(row);
          counts[kind] = (counts[kind] || 0) + 1;
        }
        const said = (kind, count) => ({
          river: () => editorText('{count} kept as a river', { count }),
          partial: () => editorText('{count} partly dry', { count }),
          dry: () => editorText('{count} dry', { count }),
          sea: () => editorText('{count} with no land under it', { count }),
          removed: () => editorText('{count} branch taken away', { count }),
          unmatched: () => editorText('{count} branch removal with nothing to take', { count }),
        })[kind]?.() ?? `${count} ${kind}`;
        this.flashFeedback(editorText('River lines after the rebuild: {outcomes}. The River line tool lists each.', {
          outcomes: Object.entries(counts).map(([kind, count]) => said(kind, count)).join(', ') }));
      }
    } catch (_) {
      // The outcomes are a reading; the lines themselves are unaffected.
    }
  }

  /** What the last build made of each canal and dam the author drew
      (world/canals.py, world/dams.py), read once per saved revision. After a
      rebuild that laid them, their outcomes are said once. */
  async loadWaterworks() {
    const lifecycle = this._lifecycleEpoch;
    const worldId = this.currentWorldId;
    const revision = `${worldId}:${String(this.appliedRevision || 'legacy')}`;
    if (!worldId || this._waterworksRevision === revision) return;
    if (!this.appliedBaseline.some(operation => operation.action === 'draw'
        && WATERWORKS.includes(operation.feature_type))) {
      this.waterworks = new Map();
      this._waterworksRevision = revision;
      return;
    }
    try {
      const response = await this.request(`/api/worlds/${encodeURIComponent(worldId)}/waterworks`);
      const data = await response.json();
      if (!this.isCurrent(lifecycle) || worldId !== this.currentWorldId || !response.ok) return;
      const before = this._waterworksRevision;
      this.waterworks = new Map([...(data.canals || []).map(row => [String(row.id), { ...row, kind: 'canal' }]),
        ...(data.dams || []).map(row => [String(row.id), { ...row, kind: 'dam' }])]);
      this._waterworksRevision = revision;
      this.renderAppliedEdits();
      if (before && before.startsWith(`${worldId}:`) && this.waterworks.size) {
        const said = [...this.waterworks.values()].map(row => this.waterworksText(row)).filter(Boolean);
        if (said.length) this.flashFeedback(said.join(' '));
      }
    } catch (_) {
      // The outcomes are a reading; the canals and dams themselves are unaffected.
    }
  }

  /** The Applied edits line for a canal or a dam the last build laid, when
      the edit is the one it laid. */
  waterworksOutcome(operation) {
    if (operation?.action !== 'draw' || !WATERWORKS.includes(operation.feature_type)) return '';
    const row = this.waterworks?.get(String(operation.id));
    const saved = this.appliedBaseline.find(item => String(item.id) === String(operation.id));
    const stable = window.AtlasSculptPreview?.stableStringify || JSON.stringify;
    if (!row || !saved || stable(saved.points) !== stable(operation.points) || saved.enabled === false) return '';
    return this.waterworksText(row, { short: true });
  }

  /** A canal's or a dam's outcome in the author's words. */
  waterworksText(row, { short = false } = {}) {
    const number = value => editorDisplayUnit('distance-km', Number(value) || 0, 0);
    if (row.kind === 'canal') {
      if (row.status === 'dry') return editorText('{name} does not reach the sea at both ends, so no ship can use it', { name: row.name });
      if (!row.lanes) return editorText('{name}: no sea lane sails through it yet', { name: row.name });
      const lanes = row.lanes === 1 ? editorText('1 sea lane') : editorText('{count} sea lanes', { count: row.lanes });
      return row.km_saved > 0
        ? editorText('{name}: {lanes} sail through it, the longest saving {distance} ({days} days under sail)', {
          name: row.name, lanes, distance: number(row.km_saved), days: row.days_saved })
        : editorText('{name}: {lanes} sail through it, between harbours that had no way by sea before', { name: row.name, lanes });
    }
    if (row.status !== 'applied') {
      return ({
        leaks: editorText('{name} does not close its valley: the water runs round an end, so nothing floods. Draw it wider, side to side.', { name: row.name }),
        low: editorText('{name} stands too low over its river to hold a reservoir', { name: row.name }),
        too_large: editorText('{name} would flood more land than a dam can: draw it across a narrower valley', { name: row.name }),
        no_river: editorText('{name} crosses no river', { name: row.name }),
      })[row.status] || '';
    }
    const area = editorDisplayUnit('area-km2', Number(row.area_km2) || 0, 0);
    const drowned = (row.submerged || []).length
      ? editorText('{places} lie under the water and moved away', { places: row.submerged.join(', ') }) : '';
    const change = value => (value >= 0
      ? editorText('rises {percent}%', { percent: Math.round(value * 100) })
      : editorText('falls {percent}%', { percent: Math.round(-value * 100) }));
    const flow = row.flow && Number.isFinite(row.flow.low_change) && Number.isFinite(row.flow.high_change)
      ? editorText('below it the dry season\'s flow {low} and the wet season\'s {high}', {
        low: change(row.flow.low_change), high: change(row.flow.high_change) })
      : '';
    const parts = [editorText('{reservoir}, {area}', { reservoir: row.reservoir || row.name, area }), drowned, flow].filter(Boolean);
    return short ? parts.join(' · ') : `${parts.join('; ')}.`;
  }

  /** The line's report row, when the last build applied this very line. */
  riverLineOutcome(operation) {
    const row = this.riverLineOutcomes?.get(String(operation?.id));
    if (!row) return null;
    const stable = window.AtlasSculptPreview?.stableStringify || JSON.stringify;
    const saved = this.appliedBaseline.find(item => String(item.id) === String(operation.id));
    return saved && stable(saved.points) === stable(operation.points)
      && saved.valley_width_km === operation.valley_width_km && saved.cut_depth_m === operation.cut_depth_m
      && stable(saved.replaces || null) === stable(operation.replaces || null)
      && saved.enabled !== false ? row : null;
  }

  renderRiverLineHint() {
    const hint = document.getElementById('editor-river-line-hint');
    if (!hint) return;
    const api = this.riverLineApi();
    const check = this.gesture?.tool === 'river-line' ? this.gesture.check : null;
    const warning = api?.divideText(check) || '';
    // A line that leaves a river and rejoins it (or takes it to the sea)
    // may replace the old course; the offer shows only then, or while a line
    // saved replacing one is edited (the rebuilt world reads none for it).
    const course = api?.courseText(check) || '';
    const kept = !course && Boolean(this.editedRiverLineCourse() || this.gesture?.course);
    const offer = document.getElementById('editor-river-line-replace-label');
    if (offer) offer.hidden = !course && !kept;
    const replacing = Boolean((course || kept) && document.getElementById('editor-river-line-replace')?.checked);
    const parts = [
      (course || kept) && `${course} ${replacing
        ? editorText('The dashed stretch goes dry on the next rebuild.')
        : editorText('Tick {option} to let that stretch go dry.', { option: editorText('Replace the old course') })}`.trim(),
      warning && replacing
        ? `${warning} ${editorText('Replacing the old course hands its water across the divide.')}` : warning,
    ].filter(Boolean);
    const mode = this.riverLineMode();
    if (mode === 'add-branch' && check) parts.unshift(api.joinText(check));
    if (offer && mode !== 'line' && mode !== 'reshape') offer.hidden = true;
    const removal = mode === 'remove-branch' && this.riverBranchCheck ? editorSaid(this.riverBranchCheck, 'message') : '';
    hint.textContent = this.riverRouteHint() || removal || parts.filter(Boolean).join(' ') || api?.basinText(check)
      || (check && !check.land_cells ? editorSaid(check, 'message') : '') || api?.modeText(mode) || '';
    hint.classList.toggle('is-warning', Boolean(warning));
  }

  /** The old course a line being drawn would replace, when it is ticked.
      A line being edited after the rebuild that applied it reads no course
      off the saved world any more (its river now runs along the line), so
      it keeps the course it was saved replacing. */
  riverLineReplacement(check) {
    const mode = this.riverLineMode();
    if ((mode !== 'line' && mode !== 'reshape')
        || !document.getElementById('editor-river-line-replace')?.checked) return null;
    if (this.gesture?.spline && this.gesture.course) return this.gesture.course;
    return this.riverLineApi()?.replacesOf(check) || this.editedRiverLineCourse();
  }

  /** The old course the line being edited was saved replacing, or null. */
  editedRiverLineCourse() {
    const editing = this.gesture?.tool === 'river-line' ? this.gesture.replaces : null;
    const saved = editing ? this.riverLines().find(row => String(row.operation.id) === editing) : null;
    return saved?.operation?.replaces || null;
  }

  renderRiverLines() {
    const list = document.getElementById('editor-river-line-list');
    const empty = document.getElementById('editor-river-line-empty');
    const api = this.riverLineApi();
    if (!list || !api) return;
    const discharge = value => editorDisplayUnit('flow-m3s', value, 0);
    const rows = this.riverLines();
    const parents = document.getElementById('river-route-parent');
    if (parents) {
      const previous = parents.value;
      const choices = rows.filter(({ operation }) => api.isLine(operation) && operation.enabled !== false);
      parents.replaceChildren(...choices.map(({ operation }) => new Option(this.riverLineName(operation), operation.id)));
      if (choices.some(({ operation }) => operation.id === previous)) parents.value = previous;
      else if (choices.some(({ operation }) => operation.id === this.selectedRiverLineId)) parents.value = this.selectedRiverLineId;
    }
    if (empty) empty.hidden = rows.length > 0;
    list.replaceChildren(...rows.map((row, position) => {
      const operation = row.operation;
      const id = String(operation.id);
      const name = this.riverLineName(operation, api.label(operation.name, position + 1));
      const item = document.createElement('li');
      item.className = 'river-line-item';
      item.dataset.riverLine = id;
      const result = row.applied ? this.riverLineOutcome(operation) : null;
      if (result) item.dataset.outcome = api.outcome(result);
      item.classList.toggle('is-selected', this.selectedRiverLineId === id);
      item.classList.toggle('is-disabled', operation.enabled === false);
      const select = document.createElement('button');
      select.type = 'button';
      select.className = 'river-line-name';
      select.dataset.riverAction = 'select';
      select.setAttribute('aria-pressed', String(this.selectedRiverLineId === id));
      select.textContent = name;
      select.title = editorText('Show this line on the map');
      const state = document.createElement('small');
      state.className = 'river-line-state';
      const removal = api.isBranchRemoval(operation);
      const sourceOp = api.isSource(operation);
      const sourceResult = sourceOp && row.applied ? this.riverSourceOutcomes?.get(id) : null;
      const keep = this.riverLineKeep(id) ? ` ${editorText('Its valley keeps its saved heights.')}` : '';
      const old = result ? api.replacedText(result, discharge)
        : operation.replaces ? editorText('It replaces the old course of {river}, dashed on the map.',
          { river: api.riverName(operation.replaces.label) }) : '';
      const course = old ? ` ${old}` : '';
      const river = operation.river || 'the river';
      state.textContent = sourceOp
        ? (!row.applied ? editorText('Waiting to be applied: adds {flow} to hydrology.', { flow: discharge(Number(operation.strength_m3s) || 250) })
          : operation.enabled === false ? editorText('Switched off: the next rebuild leaves it out.')
            : sourceResult ? (this.riverSourceApi()?.sourceOutcomeText(sourceResult, discharge) || editorText('Applied.'))
              : editorText('Changed: the next rebuild applies it.'))
        : removal
        ? (!row.applied ? editorText('Waiting to be applied: takes this branch of {river} away, dashed on the map.',
          { river: api.riverName(river) })
          : operation.enabled === false ? editorText('Switched off: the next rebuild leaves it out.')
            : result ? api.removalText(result, river) : editorText('Changed: the next rebuild applies it.'))
        : !row.applied ? `${editorText('Waiting to be applied.')}${course}${keep}`
          : operation.enabled === false ? editorText('Switched off: the next rebuild leaves it out.')
            : result ? `${api.outcomeText(result, discharge)}${course}${keep}`
              : `${editorText('Changed: the next rebuild applies it.')}${course}${keep}`;
      const actions = document.createElement('div');
      actions.className = 'river-line-actions';
      const edit = document.createElement('button');
      edit.type = 'button';
      edit.className = 'btn btn-ghost btn-sm';
      edit.dataset.riverAction = 'edit';
      edit.dataset.tip = sourceOp ? editorText('Move or adjust this river source on the map.') : 'Reshape this river by moving its points on the map.';
      edit.textContent = sourceOp ? editorText('Move') : editorText('Edit points');
      edit.dataset.i18n = sourceOp ? 'Move' : 'Edit points';
      edit.setAttribute('aria-label', sourceOp ? editorText('Move {name}', { name }) : editorText('Edit the points of {name}', { name }));
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn btn-ghost btn-sm';
      remove.dataset.riverAction = 'delete';
      remove.dataset.tip = 'Remove this river edit from the list of changes used when rebuilding the world.';
      remove.textContent = editorText('Delete');
      remove.dataset.i18n = 'Delete';
      remove.setAttribute('aria-label', editorText('Delete {name}', { name }));
      // A removal has no points to edit: delete it to give the branch back.
      if (removal) actions.append(remove);
      else actions.append(edit, remove);
      item.append(select, state, actions);
      return item;
    }));
  }

  /** River lines on the sheet: all of them while the tool is out, else the
      staged ones and the one selected; the one being drawn, the divide it
      crosses, and where the last build's water could not follow a line. */
  riverLinesMarkup(plate) {
    const api = this.riverLineApi();
    const geometry = window.AtlasMapGeometry;
    if (!api || !geometry || !plate) return '';
    const local = { left: 0, top: 0, width: plate.width, height: plate.height };
    const tool = this.activeTool === 'river-line';
    const gesture = this.gesture?.tool === 'river-line' ? this.gesture : null;
    const dot = (point, className, radius) => {
      const at = geometry.latLonToPoint(local, Number(point.lat), Number(point.lon));
      return at ? `<circle class="${className}" cx="${at.x.toFixed(2)}" cy="${at.y.toFixed(2)}" r="${radius}"></circle>` : '';
    };
    const line = (points, options = {}) => {
      const path = this.routePath(points);
      const segments = this.routeSegments(path);
      if (!path.length) return '';
      const classes = ['sculpt-river-line'];
      if (options.prospective) classes.push('is-prospective');
      if (options.disabled) classes.push('is-disabled');
      if (options.selected) classes.push('is-selected');
      if (options.outcome) classes.push(`is-${options.outcome}`);
      const middle = path[Math.floor((path.length - 1) / 2)];
      const centre = options.label ? geometry.latLonToPoint(local, middle.lat, middle.lon) : null;
      const label = centre ? this.pointMark(centre, '<text class="sculpt-marker-label sculpt-river-line-label" y="-8">'
        + `${editorEscapeHtml(options.label)}</text>`) : '';
      return `<g class="${classes.join(' ')}">`
        + this.pathMarkup(segments, plate, 'sculpt-river-line-casing')
        + this.pathMarkup(segments, plate, 'sculpt-river-line-path')
        + path.map(point => dot(point, 'sculpt-river-line-node', 3.5)).join('')
        + label + (options.extra || '') + '</g>';
    };
    // The old course a line replaces, dashed: the stretch that goes dry.
    const oldCourse = replaces => {
      const segments = this.routeSegments(this.routePath(replaces?.points));
      return segments.length
        ? `<g class="sculpt-river-old-course">${this.pathMarkup(segments, plate, 'sculpt-river-old-course-path')}</g>`
        : '';
    };
    const showAllSources = Boolean(document.getElementById('river-source-show-all')?.checked ?? true);
    const renderSourceTrace = (lon, lat, radiusKm, splinePts, widths, lakes, labelText) => {
      const parts = [];
      const pinAt = geometry.latLonToPoint(local, Number(lat), Number(lon));
      if (pinAt && radiusKm > 0) {
        const pxPerKm = local.width / Math.max(2 * Math.PI * (this.currentPlanetRadiusKm() || 6371), 100);
        const rPx = Math.max(6, Math.min(80, radiusKm * pxPerKm));
        parts.push(`<circle class="sculpt-river-source-ring" cx="${pinAt.x.toFixed(2)}" cy="${pinAt.y.toFixed(2)}" r="${rPx.toFixed(1)}"></circle>`);
      }
      if (Array.isArray(lakes)) {
        for (const lake of lakes) {
          for (const pt of (lake.points || [])) {
            const p = geometry.latLonToPoint(local, Number(pt[1]), Number(pt[0]));
            if (p) parts.push(`<circle class="sculpt-river-source-lake" cx="${p.x.toFixed(2)}" cy="${p.y.toFixed(2)}" r="3.2"></circle>`);
          }
        }
      }
      if (Array.isArray(splinePts) && splinePts.length >= 2) {
        const path = this.routePath(splinePts);
        // Chunk into 5 growing-width bands from headwater to mouth so width visibly grows downstream.
        const bands = Math.min(5, Math.max(1, Math.floor(path.length / 2)));
        for (let b = 0; b < bands; b += 1) {
          const i0 = Math.floor((b * (path.length - 1)) / bands);
          const i1 = Math.min(path.length - 1, Math.ceil(((b + 1) * (path.length - 1)) / bands));
          const slice = path.slice(i0, i1 + 1);
          const segs = this.routeSegments(slice);
          if (!segs.length) continue;
          const wIdx = Math.min((widths?.length || 1) - 1, Math.floor(((b + 0.5) / bands) * (widths?.length || 1)));
          const wPx = widths?.length ? Number(widths[wIdx]) : (1.6 + b * 0.7);
          parts.push(
            this.pathMarkup(segs, plate, 'sculpt-river-source-casing').replace('class="sculpt-river-source-casing"', `class="sculpt-river-source-casing" style="stroke-width:${(wPx + 2.2).toFixed(1)}"`)
            + this.pathMarkup(segs, plate, 'sculpt-river-source-trace').replace('class="sculpt-river-source-trace"', `class="sculpt-river-source-trace" style="stroke-width:${wPx.toFixed(1)}"`)
          );
        }
      }
      if (pinAt) {
        parts.push(`<circle class="sculpt-river-source-pin" cx="${pinAt.x.toFixed(2)}" cy="${pinAt.y.toFixed(2)}" r="5"></circle>`);
        if (labelText) {
          parts.push(this.pointMark(pinAt, `<text class="sculpt-marker-label sculpt-river-line-label" y="-9">${editorEscapeHtml(labelText)}</text>`));
        }
      }
      return `<g class="sculpt-river-source">${parts.join('')}</g>`;
    };
    const shown = this.riverLines().filter(row => {
      const id = String(row.operation.id);
      if (gesture?.replaces === id) return false;
      if (api.isSource(row.operation)) {
        return showAllSources && (tool || !row.applied || this.selectedRiverLineId === id || this.selectedAppliedEditId === id);
      }
      return tool || !row.applied || this.selectedRiverLineId === id
        || this.selectedAppliedEditId === id;
    }).map(row => {
      const id = String(row.operation.id);
      const result = row.applied ? this.riverLineOutcome(row.operation) : null;
      if (api.isSource(row.operation)) {
        const op = row.operation;
        return renderSourceTrace(op.lon, op.lat, Number(op.radius_km) || 0,
          op.spline_points || op.traced_points || [], [], [], this.riverLineName(op));
      }
      if (api.isBranchRemoval(row.operation)) {
        // The branch taken away, dashed: as the last rebuild read it, or as
        // the saved world showed it when it was staged.
        return (result?.paths || row.operation.paths || [])
          .map(points => oldCourse({ points })).join('');
      }
      const blocked = result && (tool || this.selectedRiverLineId === id)
        ? (result.blocked_cells || []).map(cell => dot(cell, 'sculpt-river-blocked', 4.5)).join('') : '';
      // The old course as the last rebuild read it again, where it has one.
      const replaced = result?.replaced?.points ? { points: result.replaced.points } : row.operation.replaces;
      return oldCourse(replaced) + line(row.operation.points, {
        label: this.riverLineName(row.operation), disabled: row.operation.enabled === false,
        selected: this.selectedRiverLineId === id,
        outcome: result ? api.outcome(result) : '', extra: blocked });
    }).join('');
    const drawing = gesture
      ? (() => {
        if (gesture.riverSource) {
          const t = gesture.trace;
          return renderSourceTrace(
            gesture.lon, gesture.lat, gesture.spec?.radius_km || 0,
            t?.spline_points || [], t?.widths || [], t?.lakes || [],
            editorText('River source')
          ) + this.gestureReadoutMarkup(plate);
        }
        const rawPoints = [...gesture.points, ...(gesture.current ? [gesture.current] : [])];
        if (gesture.spline) {
          const curve = api.evaluateSpline(gesture.points);
          const segments = this.routeSegments(this.routePath(curve));
          const active = gesture.activeIndex ?? 0;
          const [lo, hi] = gesture.stretch
            ? this.splineStretchRange(active, gesture.points.length) : [-1, -1];
          const nodesMarkup = gesture.points.map((pt, idx) => {
            const cls = idx === active ? 'sculpt-river-line-node is-active'
              : (idx >= lo && idx <= hi ? 'sculpt-river-line-node is-stretch' : 'sculpt-river-line-node');
            const r = idx === active ? 5.5 : (idx >= lo && idx <= hi ? 4.5 : 3.8);
            return dot(pt, cls, r);
          }).join('');
          const divide = (gesture.check?.crossings || []).map(cell => dot(cell, 'sculpt-river-divide', 5)).join('');
          return oldCourse(this.riverLineReplacement(gesture.check))
            + `<g class="sculpt-river-line is-prospective">`
            + this.pathMarkup(segments, plate, 'sculpt-river-line-casing')
            + this.pathMarkup(segments, plate, 'sculpt-river-line-path')
            + nodesMarkup + divide + '</g>'
            + this.gestureReadoutMarkup(plate);
        }
        return oldCourse(this.riverLineReplacement(gesture.check))
          + line(rawPoints, {
            prospective: true,
            extra: (gesture.check?.crossings || []).map(cell => dot(cell, 'sculpt-river-divide', 5)).join(''),
          }) + this.gestureReadoutMarkup(plate);
      })()
      : '';
    return shown + drawing;
  }

  async promptDescribedRegion(region) {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const app = editorAppBridge();
    if (typeof app.requestTextInput !== 'function') {
      this.flashFeedback(editorText('The region editor is not ready yet. Try again in a moment.'));
      return;
    }
    if (!region) return;
    const lat = parseFloat(Number(region.lat).toFixed(6));
    const lon = parseFloat(Number(region.lon).toFixed(6));
    const latSpan = editorDecimal(Number(region.lat_span_deg).toFixed(1));
    const lonSpan = editorDecimal(Number(region.lon_span_deg).toFixed(1));
    const shapeText = region.shape === 'circle'
      ? editorText('A circle {width} across', { width: editorDisplayUnit('distance-km', region.radius_km * 2, 0) })
      : region.shape === 'polygon'
        ? editorText('A shape with {count} corners, {lat}° by {lon}° across', { count: region.points.length, lat: latSpan, lon: lonSpan })
        : editorText('A rectangle {lat}° by {lon}°', { lat: latSpan, lon: lonSpan });
    this.pendingRegion = { ...region, lat, lon };
    this.refreshImmediatePreview();
    try {
      const text = await app.requestTextInput({
        title: editorText('What is here?'),
        // The phrases were a paragraph of thirteen quotations; they are
        // chips now, each saying what it does when pointed at.
        description: editorText('{shape}, centred at {lat}°, {lon}°. Say what is here in plain words, or add phrases below; point at one to see what it does. After rebuilding, turn on Deposits to see the mineral pins.',
          // The question shows the centre to 0.01° (about a kilometre); the
          // shape keeps six places.
          { shape: shapeText, lat: editorDecimal(editorUnsignedZero(lat.toFixed(2))), lon: editorDecimal(editorUnsignedZero(lon.toFixed(2))) }),
        initial: '',
        confirmLabel: editorText('Read it'),
        multiline: true,
        // The phrases are the English ones the reading understands
        // (world/region_briefs.py), so they stay English in every language.
        suggestions: REGION_BRIEF_PHRASES.map(([phrase, hint]) => ({ phrase, hint: editorText(hint) })),
      });
      if (!this.isCurrent(lifecycle)) return;
      if (!text || !String(text).trim()) return;

      // Its degrees are this world's: a region says the planet it was drawn
      // on (world/region_briefs.py on_planet).
      const planetRadius = this.currentPlanetRadiusKm();
      const onPlanet = planetRadius ? { planet_radius_km: planetRadius } : {};
      const shape = { ...region, lat, lon, ...onPlanet };
      // The question has closed and the next one waits on the server; say
      // so, or the pause between the two dialogs reads as nothing happening.
      this.flashFeedback(editorText('Reading the description…'));
      const reading = await this.readRegionDescription(text, shape);
      if (!this.isCurrent(lifecycle)) return;
      if (reading === null) return;
      // "A built island" and "a great wall" are edits of their own, added
      // through those tools' records (world/region_briefs.additions); a
      // blank name is drawn in the local tongue, as the tools' are.
      const island = reading.built_island_edit || null;
      const wall = reading.wall_edit && this.currentWorldId ? reading.wall_edit : null;
      const name = await app.requestTextInput({
        title: island ? editorText('Name this built island')
          : wall ? editorText('Name this wall') : editorText('Name this region'),
        description: reading.reading
          || editorText('Leave this blank to use what CartoVox read it as.'),
        initial: island || wall ? '' : (reading.kind || ''),
        confirmLabel: island ? editorText('Add built island')
          : wall ? editorText('Add wall') : editorText('Add region'),
      });
      if (!this.isCurrent(lifecycle)) return;
      if (name === null) return;
      const given = String(name || '').trim();
      const added = [];
      if (island && this.addBuiltIsland(island.corners, { heightM: island.height_m ?? '', name: given })) {
        added.push(given || editorText('Built island'));
      }
      if (wall) {
        added.push(this.stageWall(wall.points, { name: island ? '' : given, kind: wall.road_class }));
        this.renderPendingList?.();
      }
      if (added.length) {
        this.updateToolControls();
        this.refreshImmediatePreview();
      }
      if (added.length && reading.keeps_region === false) {
        this.flashFeedback(editorText('Added {names} to your edits',
          { names: added.join(' · ') }));
        return;
      }

      const described = {
        shape: region.shape, lat, lon, text: String(text).trim(),
        name: String(name || '').trim(), ...onPlanet,
      };
      // The Region place had a drawn region selected: this brief is that
      // region's description. No selection, and the brief stands alone,
      // as every brief saved before the link did.
      const place = window.AtlasRegionPlace?.id;
      if (typeof place === 'string' && /^own_\d{4,6}$/.test(place)) {
        described.own_region = place;
      }
      if (region.shape === 'circle') {
        described.radius_km = Math.round(region.radius_km);
      } else if (region.shape === 'polygon') {
        described.points = region.points.map(p => ({ lat: p.lat, lon: p.lon }));
      } else {
        described.lat_span_deg = Number(Number(region.lat_span_deg).toFixed(3));
        described.lon_span_deg = Number(Number(region.lon_span_deg).toFixed(3));
      }
      const prepared = window.AtlasSculptPreview?.prepareOperation('region_briefs', described)
        || described;
      if (reading.terrain_operations?.length) {
        this.regionTerrain.set(prepared.id, reading.terrain_operations);
      }
      this.recordOperation('region_briefs', prepared);
      document.dispatchEvent(new CustomEvent('cartovox:region-described', {
        detail: {
          id: described.own_region || prepared.id,
          ownRegion: described.own_region || null,
          text: described.text,
          name: described.name,
          briefId: prepared.id,
        },
      }));
      const twin = this.keepMirrored('region_briefs', prepared);
      if (twin && reading.terrain_operations?.length) {
        // The ground the twin moves is read for its own place: a desert
        // mirrored across the equator dries the latitudes it lands in.
        const mirrored = await this.readRegionDescription(text, twin);
        if (!this.isCurrent(lifecycle)) return;
        if (mirrored?.terrain_operations?.length) {
          this.regionTerrain.set(twin.id, mirrored.terrain_operations);
        }
      }
      const regionName = described.name || reading.kind || editorText('unnamed');
      const understood = reading.understood?.length || 0;
      this.flashFeedback(reading.terrain_operations?.length
        ? editorText('Added the described region "{name}" — the ground it moves is shown on the map', { name: regionName })
        : understood === 1
          ? editorText('Added the described region "{name}" — {count} thing CartoVox will place', { name: regionName, count: understood })
          : understood
            ? editorText('Added the described region "{name}" — {count} things CartoVox will place', { name: regionName, count: understood })
            : editorText('Added the described region "{name}" — kept as written', { name: regionName }));
    } finally {
      if (this.isCurrent(lifecycle)) {
        this.pendingRegion = null;
        this.refreshImmediatePreview();
      }
    }
  }

  /* Read by the server, not by a copy of the word list kept here: two
     vocabularies drift, and the half that drifts is the half nobody tested.
     With the shape attached, the answer includes the ground edits it makes. */
  async readRegionDescription(text, region = null) {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    try {
      const response = await this.request('/api/region-brief/reading', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(region
          ? { text: String(text), region } : { text: String(text) }),
      });
      if (!this.isCurrent(lifecycle)) return;
      const body = await response.json();
      if (!this.isCurrent(lifecycle)) return;
      if (!response.ok) throw new Error(body.error || editorText('the description could not be read'));
      return body;
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      this.flashProblem(editorText('Could not read that description: {error}', { error: error.message }));
      return null;
    }
  }

  /* Described regions restored from a saved draft have no cached ground edits
     yet; ask the server once for each, so the live terrain includes them. */
  async hydrateRegionTerrain() {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    for (const described of this.pendingEdits.region_briefs || []) {
      if (!described?.id || this.regionTerrain.has(described.id)) continue;
      this.regionTerrain.set(described.id, []);
      const reading = await this.readRegionDescription(described.text || '', described);
      if (!this.isCurrent(lifecycle)) return;
      if (reading?.terrain_operations?.length) {
        this.regionTerrain.set(described.id, reading.terrain_operations);
        this.syncLive();
        this.renderPreviewSummary();
      }
    }
  }

  updateEditsBadge() {
    // Undo, redo and the edit list change the guide's strokes too.
    if (this.activeTool === 'mountain-guide') this.renderMountainGuidePanel();
    const badge = document.getElementById('pending-edits-count');
    const terrainCount = this.pendingEdits.elevation_nudges.length;
    const removalCount = this.pendingEdits.feature_removals.length;
    const pinCount = this.pendingEdits.custom_pois.length;
    const regionCount = (this.pendingEdits.region_briefs || []).length;
    const pendingCount = terrainCount + removalCount + pinCount + regionCount;
    const appliedChanges = this.appliedChangeCount();
    const savedPins = this.unbuiltPinCount();
    const count = pendingCount + appliedChanges + savedPins;
    this.workspace?.syncCount?.(count);
    this.changes?.sync();
    // A saved pin waits for its names: the list says so above, so it must
    // not also say that nothing is pending.
    const empty = document.getElementById('sculpt-pending-empty');
    if (empty) empty.hidden = pendingCount + savedPins > 0;
    if (badge) {
      // The count as data too: the tool's header reads it, not the words
      // (web/world-workspace.js sculptScopeState).
      badge.dataset.count = String(count);
      badge.textContent = count > 1 ? editorText('{count} Pending Changes', { count })
        : count === 1 ? editorText('1 Pending Change') : '';
      badge.style.display = count > 0 ? 'inline-block' : 'none';
    }
    const undo = document.getElementById('btn-undo-edit');
    const redo = document.getElementById('btn-redo-edit');
    const apply = document.getElementById('btn-apply-resimulate');
    if (undo) undo.disabled = this.history.length === 0;
    if (redo) redo.disabled = this.redoStack.length === 0;
    if (apply) apply.disabled = count === 0 || Boolean(this._reviewInFlight);
    if (this.selectedOperationIndex != null
        && this.selectedOperationIndex >= terrainCount) {
      this.selectedOperationIndex = terrainCount ? terrainCount - 1 : null;
    }
    this.persistPending();
    const preview = document.getElementById('editor-impact-preview');
    if (preview) {
      preview.classList.remove('guided-repair');
      // With nothing pending the header already says so.
      preview.hidden = !count;
      if (!count) {
        preview.textContent = '';
        preview.classList.remove('has-edits');
      } else {
        const parts = [];
        if (terrainCount) parts.push(terrainCount === 1 ? editorText('{count} terrain change', { count: terrainCount })
          : editorText('{count} terrain changes', { count: terrainCount }));
        if (removalCount) parts.push(removalCount === 1 ? editorText('{count} generated-feature change', { count: removalCount })
          : editorText('{count} generated-feature changes', { count: removalCount }));
        if (pinCount) parts.push(pinCount === 1 ? editorText('{count} story pin', { count: pinCount })
          : editorText('{count} story pins', { count: pinCount }));
        if (regionCount) parts.push(regionCount === 1 ? editorText('{count} described region', { count: regionCount })
          : editorText('{count} described regions', { count: regionCount }));
        if (appliedChanges) parts.push(appliedChanges === 1 ? editorText('{count} applied edit change', { count: appliedChanges })
          : editorText('{count} applied edit changes', { count: appliedChanges }));
        if (savedPins) parts.push(savedPins === 1 ? editorText('{count} saved story pin', { count: savedPins })
          : editorText('{count} saved story pins', { count: savedPins }));
        const changes = parts.length
          ? parts.reduce((first, second) => editorText('{first} and {second}', { first, second })) : '';
        preview.textContent = editorText('{changes} pending.', { changes })
          + (appliedChanges
            ? ` ${editorText('Applied-edit results require re-simulation; the selected saved footprint is shown for reference.')}`
            : '');
        preview.classList.add('has-edits');
      }
    }
    // What that actually costs is a question about the pipeline, so it is
    // answered by the server rather than by a sentence written here. The old
    // one said a story pin "will enter the fantasy atlas and Compendium", which is
    // true and left out that applying it re-solves the whole planet first.
    this.refreshEditPlan();
    this.renderPreviewOverlays();
    this.renderRiverLines();
    this.renderHealthRepair();
    this.scheduleCumulativePreview();
    // The Nations panel lists the realm edits waiting here (nations.js).
    document.dispatchEvent(new CustomEvent('cartovox:pending-edits',
      { detail: { worldId: this.currentWorldId, pending: pendingCount + appliedChanges, waiting: count } }));
  }

  async refreshEditPlan() {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const host = document.getElementById('editor-edit-plan');
    if (!host) return;
    this.cancelLater(this._planTimer);
    const sequence = this._planSequence = (this._planSequence || 0) + 1;
    const edits = {
      elevation_nudges: this.pendingEdits.elevation_nudges || [],
      feature_removals: this.pendingEdits.feature_removals || [],
      custom_pois: this.pendingEdits.custom_pois || [],
      region_briefs: this.pendingEdits.region_briefs || [],
    };
    if (!edits.elevation_nudges.length && !edits.feature_removals.length
        && !edits.custom_pois.length && !edits.region_briefs.length) {
      host.textContent = this.appliedChangeCount()
        ? editorText('Applied edits changed. Review the rebuild to inspect released areas and downstream scope.')
        : this.unbuiltPinCount()
          ? editorText('Saved story pins wait for a rebuild that starts at the names. Review it to see the time it takes.') : '';
      return;
    }
    this.cancelLater(this._planTimer);
    this._planTimer = this.later(async () => {
      const lifecycle = this._lifecycleEpoch;
      if (this._disposed) return;
      try {
        const response = await this.request('/api/edit-plan', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            edits,
            // Priced against this world, a story-only batch can start at the
            // names when the world kept its simulation from the last rebuild.
            world_id: this.currentWorldId || undefined,
            tier: (() => {
              const chosen = document.querySelector(
                'input[name="header-tier"]:checked');
              return ['sketch', 'quick', 'full'].includes(chosen?.value)
                ? chosen.value : 'full';
            })(),
            atlas: !!document.getElementById('header-atlas')?.checked,
          }),
        });
        if (!this.isCurrent(lifecycle)) return;
        if (!response.ok) return;
        const plan = await response.json();
        if (!this.isCurrent(lifecycle)) return;
        if (sequence !== this._planSequence) return;
        this._lastEditPlan = plan;
        host.innerHTML = this.renderEditPlan(plan);
      } catch (error) {
        if (!this.isCurrent(lifecycle)) return;
        if (sequence === this._planSequence) host.innerHTML = '';
      }
    }, 200);
  }

  renderEditPlan(plan) {
    const esc = (value) => String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    const rows = (plan.edits || []).map(edit => `
      <li><strong>${esc(edit.count)} × ${esc(edit.name)}</strong>
        <span>${esc(edit.summary)}</span>
        <em>${esc(editorText('Reaches {stage}.', { stage: edit.needs_name || editorText('nothing in the pipeline') }))}</em></li>`
    ).join('');
    const untouched = (plan.needs?.untouched || []).length;
    return `
      <div class="edit-plan-card cost-${esc(plan.cost.id)}">
        <div class="edit-plan-head">
          <strong>${esc(editorText('Applying this rebuilds: {cost}', { cost: plan.cost.label }))}</strong>
          <span>${esc(editorSaid(plan.estimate, 'text'))}</span>
        </div>
        ${plan.whole_reason ? `<p class="edit-plan-why">${esc(editorText(
          'Not only the area around it, because {reason}.',
          { reason: editorSaid(plan, 'whole_reason') }))}</p>` : ''}
        <ul class="edit-plan-list">${rows}</ul>
        ${plan.waste && !plan.whole_reason ?`<p class="edit-plan-waste">${esc(plan.waste.text)}</p>` : ''}
        ${untouched ? `<p class="edit-plan-safe">${esc(untouched === 1 ? editorText('1 earlier stage come out identical.')
          : editorText('{count} earlier stages come out identical.', { count: untouched }))}</p>` : ''}
        ${plan.generator?.title ? `<p class="edit-plan-generator"><strong>${esc(editorSaid(plan.generator, 'title'))}.</strong> ${esc(editorSaid(plan.generator, 'detail'))}</p>` : ''}
        <p class="edit-plan-checkpoint">${esc(plan.checkpoint?.text || '')}</p>
        <p class="edit-plan-browse">${esc(plan.browsing || '')}</p>
      </div>`;
  }

  /* Editor messages have their own line over the map. They used to borrow
     the coordinate chip, which every pointer movement rewrites and which is
     one clipped line wide, so a refusal vanished before it could be read.
     A problem stays until it is read: eight seconds or more for a long one,
     held while the pointer rests on it, and closed with its own button. */
  flashFeedback(msg, { problem = false } = {}) {
    const box = document.getElementById('map-editor-feedback');
    if (!box) return;
    const text = box.querySelector('.map-editor-feedback-text') || box;
    this.cancelLater(this._feedbackTimer);
    text.textContent = String(msg || '');
    box.classList.toggle('is-problem', Boolean(problem));
    box.setAttribute('role', problem ? 'alert' : 'status');
    box.hidden = false;
    this.placeFeedback(box);
    const words = String(msg || '').split(/\s+/).length;
    const hold = problem
      ? Math.max(8000, words * 400)
      : Math.max(2500, words * 250);
    const close = () => {
      if (box.matches(':hover')) {
        this._feedbackTimer = this.later(close, 1000);
        return;
      }
      box.hidden = true;
      this._feedbackTimer = null;
    };
    // Feedback may be replaced along with a panel; replace its listener
    // owner rather than retaining every detached close button until dispose.
    this.listen(box.querySelector('.map-editor-feedback-close'), 'click', () => {
      this.cancelLater(this._feedbackTimer);
      this._feedbackTimer = null;
      box.hidden = true;
    }, undefined, 'feedback-close');
    this._feedbackTimer = this.later(close, hold);
  }

  /** Beside the open Sculptor, on its wider side, where the message would
      otherwise lie over the panel's own buttons for its few seconds. */
  placeFeedback(box) {
    box.style.left = box.style.maxWidth = '';
    const panel = document.getElementById('editor-toolbar')?.getBoundingClientRect();
    const map = box.offsetParent?.getBoundingClientRect();
    const own = box.getBoundingClientRect();
    if (!panel?.width || !map || own.left >= panel.right || own.right <= panel.left
        || own.top >= panel.bottom || own.bottom <= panel.top) return;
    const gap = 12;
    const before = panel.left - map.left;
    const after = map.right - panel.right;
    const room = Math.max(before, after) - 2 * gap;
    if (room < 180) return;
    box.style.maxWidth = `${Math.min(room, own.width)}px`;
    box.style.left = `${after >= before ? panel.right - map.left + after / 2 : before / 2}px`;
  }

  flashProblem(msg) {
    this.flashFeedback(msg, { problem: true });
  }

  rebuildSubmission() {
    const replacingApplied = this.appliedEditsChanged();
    return {
      world_id: this.currentWorldId,
      active_revision: replacingApplied ? this.appliedRevision : this.currentRevision(),
      override_strategy: replacingApplied ? 'replace' : 'append',
      overrides: structuredClone(replacingApplied
        ? window.AtlasSculptPreview.replacementOverrides(
          this.appliedOverrideTemplate, this.appliedEdits, this.pendingEdits)
        : this.pendingEdits),
    };
  }

  /* The rebuild review as an author reads it: one sentence of what happens
     and how long, then the few facts that size the change. What a reviewer
     of the machinery wants -- cells, bounds, the dependency edge, the
     evidence id -- is folded under Technical details. */
  rebuildReviewText(review) {
    const lines = [];
    // Made by another generator, the same seed gives different ground, and
    // that outweighs everything measured below (world/build_stamp.py).
    if (review.generator?.title) {
      lines.push(`${editorSaid(review.generator, 'title')}. ${editorSaid(review.generator, 'detail')}`);
    }
    const via = review.plan?.applied_via;
    let lead;
    if (review.local_rebuild?.decision === 'local') {
      // A terrain, river or built-ground edit that reaches a small part of
      // the world rebuilds only that part (world/edit_influence.py).
      lead = localRebuildText('Rebuilds the area around your edit: {share} of the world.', {
        share: localRebuildShare(review.local_rebuild.share_of_world),
      });
    } else if (via === 'resume_stage') {
      lead = editorSaid(review.plan.restart, 'text');
    } else if (via === 'resume') {
      lead = editorText('Starts at the names: the ground, climate and peoples are kept, and the names, lore and maps are made again.');
    } else if (via === 'resume_peoples') {
      lead = editorText('Starts at the peoples: the ground, climate and rivers are kept, and the settlements, roads, realms, names, lore and maps are made again.');
    } else {
      lead = editorText('Rebuilds the whole world from your edits.');
      // A turned plate is never rebuilt locally (world/edit_influence.py);
      // the author is told why rather than left to guess.
      if ((review.local_rebuild?.blockers || []).some(row => row.code === 'plate_motion')) {
        lead += ` ${editorText('A plate\'s new motion reshapes the land along every boundary of that plate, so the world is rebuilt from its plates up.')}`;
      }
      if ((review.local_rebuild?.blockers || []).some(row => row.code === 'mountain_guide')) {
        lead += ` ${editorText('A mountain guide moves where the plates raise their ranges, so the world is rebuilt from its plates up.')}`;
      }
      // Any other reason a local rebuild cannot hold: the first one said
      // (world/edit_influence.py). An edit that rebuilt locally a moment
      // ago and now costs a quarter of an hour read as a fault otherwise.
      // Overwrite alone made it whole (world/sculpt_review.py): said
      // plainly, so the author can untick it.
      const overwrote = (review.local_rebuild?.blockers || []).some(row => row.code === 'overwrite');
      if (overwrote) {
        lead += ` ${editorText('Overwrite replaces the ground under this edit instead of building on it, so the whole world rebuilds. Untick Overwrite to rebuild only the area around it.')}`;
      }
      const why = overwrote ? null : (review.local_rebuild?.blockers || [])
        .find(row => row.reason && row.code !== 'plate_motion' && row.code !== 'mountain_guide');
      if (why) lead += ` ${editorText('Not only the area around it, because {reason}.', { reason: why.reason })}`;
    }
    const time = rebuildTimeText(review.plan?.estimate?.band);
    if (time) lead += ` ${editorText('About {time}.', { time })}`;
    lines.push(lead);
    const alternative = via === 'local' && review.plan?.restart;
    if (alternative) {
      const duration = rebuildTimeText(alternative.band);
      const scope = editorText('Whole world.');
      lines.push([scope, editorSaid(alternative, 'text'),
        duration && editorText('About {time}.', { time: duration })].filter(Boolean).join(' '));
    }
    return lines.join('\n\n');
  }

  /* The facts that size the change, as [label, value] rows. */
  rebuildReviewFacts(review) {
    const area = value => editorDisplayUnit('area-km2', value, 0);
    const change = value => editorDisplayUnit('length-m', value, 0, { sign: true });
    // Only the kinds this batch has: "2 added · 1 removed".
    const counts = review.changes || {};
    const said = [['added', '{count} added'], ['changed', '{count} changed'], ['removed', '{count} removed']]
      .filter(([kind]) => counts[kind]).map(([kind, key]) => editorText(key, { count: counts[kind] }));
    const rows = [[editorText('Edits'), said.join(' · ') || '—']];
    // A turned plate moves ground the sculpt preview cannot measure: its
    // change is made by the tectonics, so no area or height is claimed.
    const plateTurned = (review.local_rebuild?.blockers || [])
      .some(row => row.code === 'plate_motion' || row.code === 'mountain_guide');
    const value = review.terrain?.measured && !plateTurned ? review.terrain.summary : null;
    if (value) {
      rows.push([editorText('Area changed'), area(value.affected_area_km2)]);
      rows.push([editorText('Height change'), editorText('{low} to {high}', {
        low: change(value.minimum_change_m), high: change(value.maximum_change_m),
      })]);
      // A moved coast decides whether the rebuild can stay local, so the
      // review names it rather than leaving it to Technical details.
      const raised = Number(value.sea_to_land_cells || 0);
      const sunk = Number(value.land_to_sea_cells || 0);
      if (raised || sunk) {
        // Measured in cells; said as ground, at the batch's mean cell size.
        const cell = Number(value.affected_area_km2 || 0) / Math.max(1, Number(value.affected_cells || 0));
        rows.push([editorText('Coast'), [
          raised ? editorText('{area} raised out of the sea', { area: area(raised * cell) }) : '',
          sunk ? editorText('{area} sunk under the sea', { area: area(sunk * cell) }) : '',
        ].filter(Boolean).join(' · ')]);
      }
    }
    if (review.preserved?.cells) rows.push([editorText('Held ground'), area(review.preserved.area_km2)]);
    if (review.released?.cells) rows.push([editorText('Released ground'), area(review.released.area_km2)]);
    // One edit whichever map it was made on: where it was made, and every
    // map the rebuild brings up to date (world/continent_sculpt.py).
    const made = (review.made_on || []).filter(row => row.map === 'continent' || row.map === 'region');
    if (made.length) {
      const places = [...new Set(made.map(row => row.name || (row.map === 'region'
        ? editorText('Region') : editorText('Continent {number}', { number: row.number }))))];
      rows.push([editorText('Made on'), places.map(name => editorText('the {name} map', { name })).join(' · ')]);
    }
    const maps = review.maps || [];
    if (maps.length > 1) {
      rows.push([editorText('Maps updated'), maps.map(row => (row.map === 'world'
        ? editorText('The world') : editorText('the {name} map', { name: row.name }))).join(' · ')]);
    }
    return rows;
  }

  rebuildReviewFactList(review) {
    const list = document.createElement('dl');
    list.className = 'rebuild-review-facts';
    for (const [label, value] of this.rebuildReviewFacts(review)) {
      const row = document.createElement('div');
      const term = document.createElement('dt'); term.textContent = label;
      const detail = document.createElement('dd'); detail.textContent = value;
      row.append(term, detail); list.appendChild(row);
    }
    return list;
  }

  /* What the review measured and how the rebuild is bounded, as the review
     has always said it, for anyone checking the machinery. */
  rebuildReviewTechnicalText(review) {
    const area = value => editorDisplayUnit('area-km2', value, 0);
    const change = value => editorDisplayUnit('length-m', value, 0, { sign: true });
    const lines = [];
    if (review.terrain.measured) {
      const value = review.terrain.summary;
      lines.push(editorText('Measured sculpt change: {area} ({cells} cells), {lowest} to {highest}. {crossings} provisional coast crossings.', {
        area: area(value.affected_area_km2), cells: value.affected_cells, lowest: change(value.minimum_change_m),
        highest: change(value.maximum_change_m), crossings: value.sea_to_land_cells + value.land_to_sea_cells }));
    }
    lines.push(review.terrain.note);
    lines.push(editorText('Saved elevation preserved: {area} ({cells} cells). Released by this batch: {released} ({releasedCells} cells).', {
      area: area(review.preserved.area_km2), cells: review.preserved.cells,
      released: area(review.released.area_km2), releasedCells: review.released.cells }));
    if (review.sculpt_only.cells) lines.push(editorText('Sculpt-only protection: {area}. This blocks later brushes, not erosion.', { area: area(review.sculpt_only.area_km2) }));
    const local = review.local_regeneration;
    if (local) {
      const footprint = local.requested_footprint || {};
      const bounds = footprint.bounds;
      const degrees = value => editorDecimal(editorUnsignedZero(value.toFixed(1)));
      const corners = bounds && { south: degrees(bounds.south), north: degrees(bounds.north),
        west: degrees(bounds.west), east: degrees(bounds.east) };
      const shapedBounds = editorBoundPlaces(bounds);
      const boundary = !bounds ? editorText('One or more changed edits have no recoverable saved-grid geometry.')
        : shapedBounds
          ? editorText(bounds.crosses_antimeridian
            ? 'Bounds from {from} to {to}, crossing the date line.'
            : 'Bounds from {from} to {to}.', shapedBounds)
          : bounds.crosses_antimeridian
          ? editorText('Bounds {south}° to {north}° latitude and {west}° to {east}° longitude, crossing the date line.', corners)
          : editorText('Bounds {south}° to {north}° latitude and {west}° to {east}° longitude.', corners);
      const dependency = local.dependency_boundary || {};
      const execution = local.execution?.current_mode === 'local_rebuild'
        ? editorText('the rebuild solves the area around the edit again')
        : local.execution?.current_mode === 'resume_at_stage' ? editorText('the rebuild uses a save point')
        : local.execution?.current_mode === 'resume_at_peoples' ? editorText('the rebuild starts at the peoples')
        : local.execution?.selective_available ? editorText('the rebuild starts at the names') : editorText('full-world rebuild required');
      const systems = (dependency.systems || []).length;
      const edge = { stage: dependency.earliest_stage_name || editorText('derived outputs'), count: systems };
      lines.push(editorText('Selective rebuild boundary: {area} ({cells} saved cells). {boundary} Dependency edge: {edge}; {execution}. Boundary evidence {review}.', {
        area: area(footprint.area_km2 || 0), cells: footprint.cells || 0, boundary,
        edge: systems ? editorText('{stage} through {count} dependent systems', edge) : edge.stage,
        execution, review: local.review_id }));
    }
    if (review.plan.applied_via === 'resume_stage') {
      lines.push(editorSaid(review.plan.estimate, 'text'));
    } else {
      lines.push(review.scope, review.plan.estimate.text);
    }
    lines.push(review.recovery,
      editorText('A new restore point will be recorded before downstream outputs are replaced, so the current committed world remains recoverable.'));
    return lines.filter(Boolean);
  }

  rebuildReviewTechnical(review) {
    this.releaseTransientListener('rebuild-review-download');
    const details = document.createElement('details');
    details.className = 'rebuild-review-technical';
    const summary = document.createElement('summary');
    summary.textContent = editorText('Technical details');
    details.appendChild(summary);
    for (const line of this.rebuildReviewTechnicalText(review)) {
      const paragraph = document.createElement('p');
      paragraph.textContent = line;
      details.appendChild(paragraph);
    }
    const local = review.local_regeneration;
    if (local) {
      const download = document.createElement('button');
      download.type = 'button'; download.className = 'btn btn-ghost btn-sm';
      download.textContent = editorText('Download boundary evidence');
      download.dataset.tip = 'Save the exact footprint, dependency list, protection overlap, blockers, saved-world provenance and edit digest as JSON.';
      this.listen(download, 'click', () => {
        window.AtlasHelpers.saveBlob(new Blob([JSON.stringify(local, null, 2)], { type: 'application/json' }),
          `${local.review_id || 'local-regeneration-boundary'}.json`, { attach: false });
      }, undefined, 'rebuild-review-download');
      details.appendChild(download);
    }
    return details;
  }

  /* The review's body under its lead: the facts, then the folded details. */
  rebuildReviewContent(review) {
    const content = document.createElement('div');
    content.className = 'rebuild-review-content';
    content.append(this.rebuildReviewFactList(review), this.rebuildReviewTechnical(review));
    return content;
  }

  /* The way to see a world another generator made come out on the new
     ground without replacing it: a comparison draft rebuilds a copy
     (web/rebuild-drafts.js). There is no plain "duplicate world"; the draft
     is the copy, and it can be saved as a new world or discarded. */
  renderComparisonDraftOffer() {
    this.releaseTransientListener('comparison-offer');
    const row = document.createElement('p');
    row.className = 'sculpt-generator-offer';
    const draft = document.getElementById('btn-build-draft');
    if (!draft) return row;
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn btn-ghost btn-sm';
    button.textContent = editorText('Build a comparison draft first');
    this.listen(button, 'click', () => {
      const panel = document.getElementById('rebuild-drafts-panel');
      if (panel) panel.open = true;
      draft.scrollIntoView?.({ block: 'nearest' });
      draft.click();
    }, undefined, 'comparison-offer');
    row.appendChild(button);
    return row;
  }

  renderLocalRegenerationReview(local) {
    this.releaseTransientListener('local-review-download');
    const details = document.createElement('details');
    details.className = 'local-regeneration-review';
    const summary = document.createElement('summary');
    summary.textContent = local.execution?.current_mode === 'local_rebuild'
      ? editorText('Local rebuild boundary · solves the area around the edit')
      : local.execution?.current_mode === 'resume_at_stage'
        ? editorSaid(local.execution, 'statement')
      : local.execution?.current_mode === 'resume_at_peoples'
        ? editorText('Local rebuild boundary · starts at the peoples')
        : local.execution?.selective_available
        ? editorText('Local rebuild boundary · starts at the names')
        : editorText('Local rebuild boundary · full-world rebuild required');
    details.appendChild(summary);
    const addText = (host, className, value) => {
      const paragraph = document.createElement('p');
      paragraph.className = className;
      paragraph.textContent = value;
      host.appendChild(paragraph);
      return paragraph;
    };
    const footprint = local.requested_footprint || {};
    const area = editorDisplayUnit('area-km2', footprint.area_km2 || 0, 0);
    const bounds = footprint.bounds;
    const shapedBounds = editorBoundPlaces(bounds);
    addText(details, 'local-regeneration-footprint', bounds
      ? shapedBounds
        ? editorText(bounds.crosses_antimeridian
          ? 'Authored footprint · {area} across {cells} saved cells · from {from} to {to} across the date line.'
          : 'Authored footprint · {area} across {cells} saved cells · from {from} to {to}.', {
          area, cells: editorDeviceNumber((footprint.cells || 0)), ...shapedBounds })
        : editorText(bounds.crosses_antimeridian
        ? 'Authored footprint · {area} across {cells} saved cells · {south}° to {north}° latitude · {west}° to {east}° longitude across the date line.'
        : 'Authored footprint · {area} across {cells} saved cells · {south}° to {north}° latitude · {west}° to {east}° longitude.', {
        area, cells: editorDeviceNumber((footprint.cells || 0)), south: editorDecimal(editorUnsignedZero(bounds.south.toFixed(1))),
        north: editorDecimal(editorUnsignedZero(bounds.north.toFixed(1))), west: editorDecimal(editorUnsignedZero(bounds.west.toFixed(1))),
        east: editorDecimal(editorUnsignedZero(bounds.east.toFixed(1))) })
      : editorText('Authored footprint · {area}. Some changed edits have no recoverable saved-grid geometry.', { area }));
    addText(details, 'local-regeneration-note', editorSaid(footprint, 'statement'));

    const dependency = local.dependency_boundary || {};
    const dependencyDetails = document.createElement('details');
    const dependencySummary = document.createElement('summary');
    dependencySummary.textContent = editorText('Affected systems · {count}', { count: (dependency.systems || []).length });
    dependencyDetails.appendChild(dependencySummary);
    addText(dependencyDetails, 'local-regeneration-note',
      editorSaid(dependency, 'statement'));
    const systems = document.createElement('ol');
    systems.className = 'local-regeneration-systems';
    for (const system of dependency.systems || []) {
      const item = document.createElement('li');
      const name = document.createElement('strong'); name.textContent = system.name;
      const kind = document.createElement('span'); kind.textContent = system.kind || '';
      item.append(name, kind); systems.appendChild(item);
    }
    dependencyDetails.appendChild(systems); details.appendChild(dependencyDetails);

    // How Apply carries this batch, from the same decision the local
    // rebuild makes (world/edit_influence.analyse), and how to hold places.
    const execution = local.execution || {};
    addText(details, 'local-regeneration-decision', editorSaid(execution, 'statement'));
    const reasons = execution.blockers || [];
    if (reasons.length) {
      const blockers = document.createElement('details');
      const blockerTitle = document.createElement('summary');
      blockerTitle.textContent = editorText('Why this edit rebuilds the whole world · {count}', { count: reasons.length });
      blockers.appendChild(blockerTitle);
      const blockerList = document.createElement('ul');
      for (const blocker of reasons) {
        const item = document.createElement('li');
        const name = document.createElement('strong'); name.textContent = editorSaid(blocker, 'title');
        const detail = document.createElement('span'); detail.textContent = editorSaid(blocker, 'detail');
        item.append(name, detail); blockerList.appendChild(item);
      }
      blockers.appendChild(blockerList); details.appendChild(blockers);
    }
    if (execution.fallback) addText(details, 'local-regeneration-note', editorSaid(execution, 'fallback'));
    if (local.keeps?.statement) addText(details, 'local-regeneration-keeps', editorSaid(local.keeps, 'statement'));

    const protection = local.protections || {};
    addText(details, 'local-regeneration-protection',
      `${editorText('Protected elevation overlaps {count} changed-footprint cells.', { count: editorDeviceNumber((protection.terrain?.overlap_cells || 0)) })} ${editorSaid(protection, 'statement')}`);
    const provenance = addText(details, 'local-regeneration-provenance',
      editorText('Evidence {id} · {algorithm}.', { id: local.review_id, algorithm: local.provenance?.algorithm || editorText('boundary contract') }));
    provenance.title = editorText('Edit SHA-256 {digest}', { digest: local.provenance?.edit_digest_sha256 || editorText('unavailable') });

    const download = document.createElement('button');
    download.type = 'button'; download.className = 'btn btn-ghost btn-sm';
    download.textContent = editorText('Download boundary evidence');
    download.dataset.tip = 'Save the exact footprint, dependency list, protection overlap, blockers, saved-world provenance and edit digest as JSON.';
    this.listen(download, 'click', () => {
      window.AtlasHelpers.saveBlob(new Blob([JSON.stringify(local, null, 2)], { type: 'application/json' }),
        `${local.review_id || 'local-regeneration-boundary'}.json`, { attach: false });
    }, undefined, 'local-review-download');
    details.appendChild(download);
    return details;
  }

  async applyAndResimulate() {
    const lifecycle = this._lifecycleEpoch;
    if (this._disposed) return;
    const app = editorAppBridge();
    const appState = app.state;
    if (this._reviewInFlight || appState?.isGenerating) return;
    if (!appState?.activeWorldId) {
      app.notify?.(
        'unavailable', 'Terrain edits need a saved world',
        'Open or generate a committed world before applying sculpt edits.');
      return;
    }

    const worldId = appState.activeWorldId;
    // The open world's own seed and preset. Create keeps activeSeed and
    // activePreset on the candidate it has chosen, which after a build in
    // Create is another world, and the server refuses a seed not its own.
    const opened = appState.activeWorldData?.id === worldId ? appState.activeWorldData : null;
    const seed = opened?.seed ?? appState.activeSeed;
    const preset = opened?.preset ?? appState.activePreset;

    const modal = document.getElementById('generation-modal');
    const progressBar = document.getElementById('generation-progress-bar');
    const stepText = document.getElementById('generation-step-text');
    const logTerminal = document.getElementById('generation-log-terminal');
    const subtitle = document.getElementById('generation-subtitle');
    const clock = document.getElementById('generation-clock');
    const pendingCount = (this.pendingEdits.elevation_nudges || []).length +
                         (this.pendingEdits.feature_removals || []).length +
                         (this.pendingEdits.custom_pois || []).length +
                         (this.pendingEdits.region_briefs || []).length;
    const appliedChanges = this.appliedChangeCount();
    const nEdits = pendingCount + appliedChanges + this.unbuiltPinCount();

    if (!nEdits) {
      app.notify?.(
        'empty', 'No terrain changes to apply',
        'Make a terrain, feature, or settlement edit before re-simulating.');
      return;
    }
    const submission = this.rebuildSubmission();
    const submissionKey = window.AtlasSculptPreview.stableStringify(submission);
    const stillCurrent = () => app.state.activeWorldId === worldId
      && submissionKey === window.AtlasSculptPreview.stableStringify(this.rebuildSubmission());
    const host = document.getElementById('editor-edit-plan');
    const applyButton = document.getElementById('btn-apply-resimulate');
    let rebuildScope = 'whole';
    this._reviewInFlight = true;
    if (applyButton) applyButton.disabled = true;
    this.cancelLater(this._planTimer);
    this._planSequence = (this._planSequence || 0) + 1;
    // A big batch of long strokes can take a while to measure, so the wait
    // shows its clock on the button and in the plan and, past a few
    // seconds, says it is still working; it gives up after REVIEW_TIMEOUT_MS.
    const showReviewProgress = elapsed => {
      if (!this.isCurrent(lifecycle) || !host || this.currentWorldId !== worldId) return;
      const seconds = Math.floor(elapsed / 1000);
      host.textContent = seconds
        ? editorText('Reviewing the current saved world and edit batch… {seconds} s so far. No rebuild has started.', { seconds })
        : editorText('Reviewing the current saved world and edit batch… No rebuild has started.');
    };
    showReviewProgress(0);
    const reviewController = new AbortController();
    const reviewTimeout = this.later(() => reviewController.abort(), REVIEW_TIMEOUT_MS);
    try {
      const { response, review } = await window.AtlasInteractionState.track(document, async () => {
        const lifecycle = this._lifecycleEpoch;
        if (this._disposed) return;
        const answer = await this.request(`/api/worlds/${worldId}/sculpt-review`, {
          signal: reviewController.signal,
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(submission),
        });
        if (!this.isCurrent(lifecycle)) return;
        return { response: answer, review: await answer.json() };
      }, {
        control: applyButton, working: editorText('Reviewing…'), onTick: showReviewProgress,
        notice: {
          after: REVIEW_NOTICE_AFTER_S * 1000,
          title: nEdits === 1 ? editorText('Still reviewing 1 edit')
            : editorText('Still reviewing {count} edits', { count: nEdits }),
          detail: editorText('Long strokes take a while to measure. The review is working; no rebuild has started yet.'),
        },
      });
      if (!this.isCurrent(lifecycle)) return;
      if (!response.ok) throw new Error(review.error || editorText('Rebuild review failed'));
      if (!stillCurrent()) throw new Error(editorText('The world or edits changed during review. Review again.'));
      const description = this.rebuildReviewText(review);
      if (host) {
        host.replaceChildren();
        const summary = document.createElement('p');
        summary.className = 'sculpt-rebuild-review';
        summary.textContent = description;
        host.append(summary, this.rebuildReviewFactList(review));
        if (review.local_regeneration) {
          host.appendChild(this.renderLocalRegenerationReview(
            review.local_regeneration));
        }
        if (review.generator?.title) {
          host.appendChild(this.renderComparisonDraftOffer());
        }
      }
      const canRebuildLocally = review.local_rebuild?.decision === 'local';
      const answer = await app.requestConfirmation?.({
        eyebrow: editorText('Rebuild review'),
        title: review.generator?.title
          ? editorText('Re-simulate this world with the current generator?')
          : editorText('Review and re-simulate this world?'),
        description, content: this.rebuildReviewContent(review),
        confirmLabel: editorText('Apply and re-simulate'),
        // The whole world stays one choice away from a local rebuild; at a
        // size where it takes no longer (Sketch), the choice says so.
        alternativeLabel: canRebuildLocally
          ? localRebuildText(review.plan?.estimate?.whole_as_fast
            ? 'Rebuild the whole world, just as fast here'
            : 'Rebuild the whole world instead') : '',
      });
      if (!answer) return;
      rebuildScope = canRebuildLocally && answer !== 'alternative' ? 'local' : 'whole';
      this._lastEditPlan = review.plan;
      if (!this.isCurrent(lifecycle)) return;
      if (!stillCurrent()) throw new Error(editorText('The world or edits changed after review. Review again.'));
    } catch (error) {
      if (!this.isCurrent(lifecycle)) return;
      const detail = error.name === 'AbortError'
        ? editorText('The review was still working after {minutes} minutes, so it stopped. Apply fewer edits at a time, or split very long strokes, and review again.',
          { minutes: REVIEW_TIMEOUT_MS / 60000 })
        : error.message;
      if (host && this.currentWorldId === worldId) host.textContent = editorText('Review unavailable: {detail} No rebuild started.', { detail });
      app.notify?.('failed', editorText('Rebuild review needs attention'), detail);
      return;
    } finally {
      if (this.isCurrent(lifecycle)) {
        this.cancelLater(reviewTimeout);
        this._reviewInFlight = false;
        if (applyButton) applyButton.disabled = this.appliedChangeCount() + this.unbuiltPinCount()
          + Object.values(this.pendingEdits).reduce((sum, rows) => sum + rows.length, 0) === 0;
      }
    }
    const releaseDrawing = app.holdWorldDrawing?.(worldId);
    appState.isGenerating = true;
    this.setPreviewApplying(true);

    if (modal) {
      modal.classList.remove('hidden');
      // A local rebuild is short and changes only the ground round the
      // edit: its progress sits beside the map, which keeps the edited
      // ground on it until the rebuilt map replaces it.
      setBesideMap(modal, rebuildScope === 'local');
    }
    if (progressBar) {
      progressBar.style.width = '0%';
      progressBar.classList.add('working');
      progressBar.classList.remove('failed');
    }
    if (stepText) {
      stepText.textContent = rebuildScope === 'whole' && this._lastEditPlan?.restart
        ? editorSaid(this._lastEditPlan.restart, 'text')
        : this._lastEditPlan?.applied_via === 'resume'
        ? editorText('Drawing names, lore and maps again from the kept simulation…')
        : this._lastEditPlan?.applied_via === 'resume_peoples'
          ? editorText('Rebuilding the peoples on the kept ground…')
          : rebuildScope === 'local'
            ? localRebuildText('Rebuilding the area around your edit…')
            : editorText('Cascading your edits through the whole world…');
    }
    if (subtitle) {
      subtitle.textContent = `${worldId} · ${editorText('seed {seed}', { seed })} · ${preset} · ` +
        (nEdits === 1 ? editorText('1 author edit') : editorText('{count} author edits', { count: nEdits }));
    }
    if (clock) clock.textContent = editorText('elapsed 0s');
    if (logTerminal) logTerminal.innerHTML = '';
    document.getElementById('btn-cancel-generation')?.classList.add('hidden');

    try {
      const res = await this.request(`/api/worlds/${worldId}/resimulate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          seed: seed,
          preset: preset,
          active_revision: submission.active_revision,
          override_strategy: submission.override_strategy,
          overrides: submission.overrides,
          rebuild_scope: rebuildScope,
        })
      });
      if (!this.isCurrent(lifecycle)) return;
      if (!res.ok) throw new Error((await res.json()).error || editorText('re-simulation request failed'));

      // One poller serves both pipelines: it reports the phase the server
      // declares, ticks a clock between phases, and streams only new log lines.
      const followed = await app.pollGenerationLogs(worldId, {
        // Said from what the job did: a local rebuild that was not possible
        // rebuilds the whole world.
        doneText: job => (job?.outputs?.rebuilt === 'local'
          ? localRebuildDone(job.outputs.rebuilt_area)
          : editorText('Re-simulation complete — every layer rebuilt from your edits.')),
        onComplete: () => {
          if (!this.isCurrent(lifecycle)) return;
          // The server has folded this batch into the world's stored overrides,
          // so the client must drop it — otherwise the next apply would send it
          // again and the same peak would be raised twice.
          if (window.mapEditor) {
            window.mapEditor.setPreviewApplying(false);
            window.mapEditor.pendingEdits = {
              elevation_nudges: [], feature_removals: [], custom_pois: [],
          region_briefs: [],
            };
            window.mapEditor.appliedBaseline = structuredClone(
              window.mapEditor.appliedEdits);
            window.mapEditor.history = [];
            window.mapEditor.redoStack = [];
            window.mapEditor.clearPersisted();
            // The saved terrain is now the sculpted one; the next brush
            // starts from the new revision, not from the field it replaced.
            // Until the rebuilt map is drawn the edited ground stays on it.
            window.mapEditor.holdLiveUntilRebuilt(worldId);
            window.mapEditor.regionTerrain.clear();
            window.mapEditor.strokeMeasures.clear();
            window.mapEditor.updateEditsBadge();
            window.mapEditor.loadAppliedEdits();
          }
        },
        onFailure: () => {
          setBesideMap(modal, false);
          if (this.isCurrent(lifecycle)) this.setPreviewApplying(false);
        },
        onCancel: () => {
          setBesideMap(modal, false);
          if (this.isCurrent(lifecycle)) this.setPreviewApplying(false);
        },
      });
      if (!this.isCurrent(lifecycle)) return;
      if (!followed) releaseDrawing?.();
    } catch (err) {
      if (!this.isCurrent(lifecycle)) return;
      releaseDrawing?.();
      setBesideMap(modal, false);
      console.error('Re-simulation failed:', err);
      appState.isGenerating = false;
      this.setPreviewApplying(false);
      if (stepText) stepText.textContent = editorText('Could not start re-simulation: {error}', { error: err.message });
      if (progressBar) {
        progressBar.classList.remove('working');
        progressBar.classList.add('failed');
      }
    }
  }
}

/* The story pin's form: every field named, in the order an author fills
   it, with what saving it does said under it. Built for the dialog that
   asks (dialogs.js requestConfirmation), which owns its focus and Escape. */
function storyPinForm() {
  const box = document.createElement('div');
  box.id = 'story-pin-form';
  box.className = 'story-pin-form';
  const field = (label, control) => {
    const row = document.createElement('label');
    row.className = 'field story-pin-field';
    const caption = document.createElement('span');
    caption.textContent = editorText(label);
    row.append(caption, control);
    box.append(row);
    return control;
  };
  const input = (id, placeholder, limit) => {
    const control = document.createElement('input');
    control.id = id;
    control.type = 'text';
    control.maxLength = limit;
    control.autocomplete = 'off';
    control.placeholder = editorText(placeholder);
    return control;
  };
  const name = field('Name', input('story-pin-name', 'The Citadel of the Sun', 120));
  name.required = true;
  const kind = field('What it is', input('story-pin-kind', 'Fortress, ruins, shrine or observatory', 80));
  const nature = document.createElement('fieldset');
  nature.className = 'story-pin-nature';
  const legend = document.createElement('legend');
  legend.textContent = editorText('Landmark or magic');
  nature.append(legend);
  const choice = (value, label, checked) => {
    const row = document.createElement('label');
    const radio = document.createElement('input');
    radio.type = 'radio';
    radio.name = 'story-pin-nature';
    radio.id = `story-pin-${value}`;
    radio.value = value;
    radio.checked = checked;
    const words = document.createElement('span');
    words.textContent = editorText(label);
    row.append(radio, words);
    nature.append(row);
    return radio;
  };
  choice('landmark', 'A landmark', true);
  const magic = choice('magic', 'A place of magic', false);
  const hint = document.createElement('small');
  hint.textContent = editorText('A landmark is written as an ordinary place. A place of magic also takes this world’s magic: its source, cost and limits are suggested for it.');
  nature.append(hint);
  box.append(nature);
  // The symbol and colour it is drawn with (web/pin-icons.js); the first
  // choice keeps the Author landmarks symbol.
  const icons = globalThis.AtlasPinIcons;
  const symbolBox = document.createElement('fieldset');
  symbolBox.className = 'story-pin-symbol';
  if (icons) {
    const symbolLegend = document.createElement('legend');
    symbolLegend.textContent = editorText('Pin symbol');
    symbolBox.append(symbolLegend);
    symbolBox.insertAdjacentHTML('beforeend', icons.pickerMarkup('story-pin-icon'));
    box.append(symbolBox);
  }
  const symbol = () => {
    const chosen = icons ? icons.readPicker(symbolBox, 'story-pin-icon') : {};
    return chosen.icon ? { icon: chosen.icon, colour: chosen.colour } : {};
  };
  const lore = document.createElement('textarea');
  lore.id = 'story-pin-lore';
  lore.rows = 4;
  lore.maxLength = 20000;
  lore.placeholder = editorText('What happens here, who keeps it, what it hides');
  field('Lore in your words', lore);
  const note = document.createElement('small');
  note.className = 'story-pin-saving';
  note.textContent = editorText('Saved as soon as you add it, with your words. The names, lore, dossiers and maps take it in at the next rebuild, which starts at the names: the ground, climate and peoples are kept. Start it from {review} when you are ready.', editorButtonNames());
  box.append(note);
  return { box, name, kind, magic, lore, symbol };
}

// The editor's own words -- its flashes and notes -- in the reader's
// language (web/interface-language.js). Its keys are literal strings, which
// tools/update_interface_languages.py checks as it checks t()'s.
function capitalEditLabel(operation) {
  return operation?.action === 'make_capital'
    ? editorText('Make {name} the capital', { name: operation.feature_name }) : '';
}

function editorText(key, values = {}) {
  return globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
}

function editorOpenDisc() {
  return globalThis.AtlasMapGeometry?.openDisc?.() || null;
}

function editorFlatSheet() {
  return globalThis.AtlasMapGeometry?.flatSheet?.() || null;
}

function editorShapedPoint(lat, lon) {
  return globalThis.AtlasMapGeometry?.shapedPointText?.({ lat: Number(lat), lon: Number(lon) }) || null;
}

function editorPlaceWords(lat, lon, digits = 1) {
  const shaped = editorShapedPoint(lat, lon);
  if (shaped) return shaped;
  const figure = value => editorDecimal(editorUnsignedZero(Number(value).toFixed(digits)));
  return `${figure(lat)}°, ${figure(lon)}°`;
}

function editorBoundPlaces(bounds) {
  if (!bounds) return null;
  const from = editorShapedPoint(bounds.south, bounds.west);
  const to = editorShapedPoint(bounds.north, bounds.east);
  return from && to ? { from, to } : null;
}

// A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
function editorUnsignedZero(text) {
  return /^-[0.]+$/.test(text) ? text.slice(1) : text;
}

// A figure from toFixed in the reader's decimal mark (web/formatting.js).
function editorDecimal(text) {
  return globalThis.AtlasFormatting?.localDecimal?.(text) ?? text;
}

// A field the server wrote, in the reader's language from the message it
// sent beside its English (world/ui_text.py), or that English.
function editorSaid(record, field) {
  const english = record?.[field] ?? '';
  return globalThis.AtlasInterfaceLanguage?.say(record?.i18n?.[field], english) ?? english;
}

// The Sculptor's buttons as the prose names them, {review} and {look}: the
// labels the reader sees on them, so a sentence and its button agree.
function editorButtonNames() {
  return { review: editorText('Review & re-simulate'), look: editorText('Quick look') };
}

// Interface text for the local rebuild in the reader's language
// (web/interface-language.js), as the Sculptor's river lines speak it.
/* The build progress card beside the map rather than over it, with the map
   still in view (a local sculpt rebuild), until it is closed: the next
   build that opens it opens it over the map again. */
function setBesideMap(modal, beside) {
  if (!modal) return;
  modal.classList.toggle('is-beside-map', beside);
  modal.setAttribute('aria-modal', beside ? 'false' : 'true');
  // The map shows the edited ground, so the build's own small picture of
  // the whole world (generation-jobs.js) is not laid over it as well.
  document.body.classList.toggle('has-beside-build', beside);
  if (!beside) return;
  const watch = new MutationObserver(() => {
    if (!modal.classList.contains('hidden')) return;
    watch.disconnect();
    modal.classList.remove('is-beside-map');
    modal.setAttribute('aria-modal', 'true');
    document.body.classList.remove('has-beside-build');
  });
  watch.observe(modal, { attributes: true, attributeFilter: ['class'] });
}

function localRebuildText(key, values = {}) {
  return editorText(key, values);
}

// The band the rebuild's window will open with (world/build_estimate.quote),
// "2–5 min" rather than "2 min–5 min" when both ends share a unit.
function rebuildTimeText(band) {
  const text = String(editorSaid(band, 'range_text'));
  const shared = text.match(/^(\S+) (\S+)–(\S+) \2$/);
  // The surrounding sentence supplies the final stop, even after “Sek.”
  return (shared ? `${shared[1]}–${shared[3]} ${shared[2]}` : text).replace(/\.$/, '');
}

// "about 3%" of the world, never "about 0%" (world/edit_plan.local_share_text).
function localRebuildShare(share) {
  const percent = 100 * Number(share || 0);
  return percent < 1
    ? localRebuildText('less than 1%')
    : localRebuildText('about {percent}%', { percent: Math.round(percent) });
}

// The finish of a local rebuild, with the area it solved. The review
// estimates that area before the water is routed, so a river the edit turns
// widens it afterwards (world/local_rebuild.rebuild_ground); then the finish
// says so beside the review's figure.
function localRebuildDone(area) {
  if (!Number.isFinite(Number(area?.share_of_world))) {
    return localRebuildText('Re-simulation complete — the area around your edit was rebuilt; the rest of the world is as it was.');
  }
  const share = localRebuildShare(area.share_of_world);
  const estimate = Number.isFinite(Number(area.estimated_share_of_world))
    ? localRebuildShare(area.estimated_share_of_world) : share;
  return Number(area.share_of_world) > Number(area.estimated_share_of_world) && share !== estimate
    ? localRebuildText('Re-simulation complete — a river your edit turned widened the rebuilt area to {share} of the world (the review estimated {estimate}); the rest of the world is as it was.', { share, estimate })
    : localRebuildText('Re-simulation complete — the area around your edit was rebuilt ({share} of the world); the rest of the world is as it was.', { share });
}

// Instantiate on load
// The workspace loader creates the editor after its ordered assets are ready.
window.mapEditor = null;
