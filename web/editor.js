/**
 * CartoVox — Map Editor & Story-Seeding Controller
 */

// app.js loads after this controller. Resolve its deliberately small
// compatibility surface at interaction time, once both scripts are ready.
function editorAppBridge() {
  return window.AtlasEditorBridge || {};
}

function editorDisplayUnit(kind, value, digits = 0, options = {}) {
  return window.AtlasUnits?.format(kind, value, { ...options, digits }) || '—';
}

/* Direct placement on the map. A click still places the brush exactly as the
   panel describes it; pressing and holding hands the same numbers to the
   pointer, because "how wide is 250 km here" is a question the map answers
   and a slider cannot. */
const GESTURE_MOVE_PX = 4;      // a click is not a drag until it travels
const GESTURE_HOLD_MS = 180;    // ...or is held still for this long
const GESTURE_METRES_PER_PX = 10;
const GESTURE_FINISH_PX = 13;   // clicking the last peak again ends the trail

class MapEditor {
  constructor() {
    this.activeTool = 'view';
    this.brushRadiusKm = 250;
    this.brushIntensityM = 1800;
    this.brushBearingDeg = 45;
    this.brushStrength = 0.8;
    this.brushAspect = 1;
    this.brushIrregularity = 0.35;
    this.brushRoughness = 0.45;
    this.gesture = null;
    /* Off by default: clicking stays exactly what it was, and painting is
       something an author turns on when they want to draw. */
    this.paintMode = false;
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
    this.featureActionOverlay = null;
    this.featurePreviewOverlays = new Map();
    this._feedbackTimer = null;
    this._feedbackRestoreText = null;
    this._feedbackRestoreBorder = null;
    this.appliedEdits = [];
    this.appliedBaseline = [];
    this.appliedOverrideTemplate = {};
    this.appliedRevision = 'legacy';
    this.selectedAppliedEditId = null;
    this._savedAppliedDraft = null;
    this._savedAppliedRevision = null;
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
    this.bindEvents();
    this.refreshUnitLabels();
    this.updateToolControls();
  }

  /* Closing the Sculptor puts the brush down.

     It did not before, and that was a trap with no way out: Prepare repair
     arms a terrain brush and opens the Sculptor, the author closes the panel
     from its header — and the brush stays armed with a crosshair over the
     map, so every later click sculpts the world. The one control that
     disarms it, Explore map, is inside the panel that was just closed. */
  standDown() {
    if (this.activeTool === 'view') return false;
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
    toolbar?.addEventListener('toggle', () => {
      if (!toolbar.open) this.standDown();
    });
    document.getElementById('btn-minimize-sculptor')?.addEventListener(
      'click', event => {
        event.preventDefault();
        event.stopPropagation();
        toolbar?.classList.toggle('is-minimized');
        this.updateToolControls();
      });

    // Tool buttons
    const toolButtons = document.querySelectorAll(
      '#editor-toolbar .editor-tool-btn[data-tool]');
    toolButtons.forEach(btn => {
      btn.addEventListener('click', () => {
        // A prepared diagnostic recipe belongs to exactly one deliberate
        // stroke. Choosing a tool manually cancels that association; the
        // recipe itself selects its tool before guidedRepair is populated.
        this.guidedRepair = null;
        // A half-drawn trail belongs to the tool that was drawing it.
        if (this.gesture) this.endGesture();
        document.getElementById('editor-impact-preview')?.classList.remove(
          'guided-repair');
        toolButtons.forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        this.activeTool = btn.dataset.tool;
        if (this.activeTool !== 'view') {
          editorAppBridge().setMapMeasureEnabled?.(false);
        }
        
        const container = document.getElementById('map-container');
        if (container) {
          container.style.cursor = this.activeTool === 'view' ? 'grab' : 'crosshair';
        }
        this.updateToolControls();
        this.refreshImmediatePreview();
      });
    });

    // Brush Sliders. Each one is a view of the same brush the map gesture
    // drives, so a dragged footprint and a dragged slider cannot disagree.
    document.getElementById('editor-paint-toggle')?.addEventListener(
      'change', event => {
        this.paintMode = Boolean(event.target.checked);
        // A half-drawn press belongs to the mode it started in.
        if (this.gesture) this.endGesture();
        this.updateToolControls();
      });

    document.getElementById('editor-radius-slider')?.addEventListener(
      'input', event => this.setBrushRadiusKm(event.target.value));

    document.getElementById('editor-intensity-slider')?.addEventListener(
      'input', event => this.setBrushIntensityM(event.target.value));

    document.getElementById('editor-bearing-slider')?.addEventListener(
      'input', event => this.setBrushBearingDeg(event.target.value));

    document.getElementById('editor-roughness-slider')?.addEventListener(
      'input', event => this.setBrushRoughness(event.target.value));

    const aspectSlider = document.getElementById('editor-aspect-slider');
    const aspectVal = document.getElementById('editor-aspect-val');
    if (aspectSlider) {
      aspectSlider.addEventListener('input', (e) => {
        this.brushAspect = Number(e.target.value);
        if (aspectVal) aspectVal.textContent = `${this.brushAspect.toFixed(2)}×`;
        this.refreshImmediatePreview();
        this.scheduleCumulativePreview();
      });
    }

    const irregularitySlider = document.getElementById(
      'editor-irregularity-slider');
    const irregularityVal = document.getElementById('editor-irregularity-val');
    if (irregularitySlider) {
      irregularitySlider.addEventListener('input', (e) => {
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
      strengthSlider.addEventListener('input', (e) => {
        this.brushStrength = Number(e.target.value);
        if (strengthVal) strengthVal.textContent = `${Math.round(this.brushStrength * 100)}%`;
        this.refreshImmediatePreview();
        this.scheduleCumulativePreview();
      });
    }

    window.addEventListener('atlas:preferences-changed', event => {
      if (event.detail?.preferences?.appearance?.units) this.refreshUnitLabels();
    });

    // Map Click Handler for Sculpting and Pin Dropping
    const img = document.getElementById('active-map-img');
    if (img) {
      img.addEventListener('mousemove', (e) => {
        if (this.gesture) return;  // the window handler owns a live gesture
        const point = this.mapCoordinate(e, false);
        this.pointerCoordinate = point;
        this.hoverOperationIndex = this.operationIndexNearPointer(e, point);
        this.refreshImmediatePreview();
      });
      img.addEventListener('mouseleave', () => {
        if (this.gesture) return;
        this.pointerCoordinate = null;
        this.hoverOperationIndex = null;
        this.refreshImmediatePreview();
      });
      // A press on the map belongs to the brush, not to the panning surface.
      img.addEventListener('mousedown', e => this.handleMapPointerDown(e));
      window.addEventListener('mousemove', e => this.handleGestureMove(e));
      window.addEventListener('mouseup', e => this.handleGestureRelease(e));
      window.addEventListener('keydown', e => {
        this.handleGestureKey(e);
        this.handleSculptShortcut(e);
      });
      img.addEventListener('click', (e) => {
        if (this._suppressMapClick && Date.now() < this._suppressMapClick) {
          this._suppressMapClick = 0;
          e.stopImmediatePropagation();
          return;
        }
        this._suppressMapClick = 0;
        if (this.activeTool === 'view') return;
        if (editorAppBridge().state?.mapWasDragged) return;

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
          this.selectFeatureAt(lat, lon);
          return;
        }

        if (this.activeTool === 'settlement') {
          this.stageNewSettlement(lat, lon);
          return;
        }

        const operation = this.operationForActiveTool();
        if (operation) {
          this.addTerrainOperation(lat, lon, operation);
        } else if (this.activeTool === 'pin') {
          this.promptStoryPin(lat, lon);
        } else if (this.activeTool === 'region') {
          this.promptRegionBrief(lat, lon);
        }
      });
    }

    // Re-simulate Button
    const btnResim = document.getElementById('btn-apply-resimulate');
    if (btnResim) {
      btnResim.addEventListener('click', () => this.applyAndResimulate());
    }

    // Clear Edits Button
    const btnClear = document.getElementById('btn-clear-edits');
    if (btnClear) {
      btnClear.addEventListener('click', async () => {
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
          eyebrow: 'Discard terrain draft',
          title: `Discard ${changed} unsaved terrain change${changed === 1 ? '' : 's'}?`,
          description: 'Pending edits will be removed and applied-edit changes will return to the last saved baseline. The committed world and its saved history stay untouched.',
          confirmLabel: 'Discard terrain draft',
        });
        if (!confirmed) return;
        this.pendingEdits = {
          elevation_nudges: [], feature_removals: [], custom_pois: [],
          region_briefs: [],
        };
        this.appliedEdits = structuredClone(this.appliedBaseline);
        this.selectedAppliedEditId = null;
        this.featureActionOverlay = null;
        this.featurePreviewOverlays.clear();
        this.relocatingFeature = null;
        this.history = [];
        this.redoStack = [];
        this.clearPersisted();
        this.renderAppliedEdits();
        this.updateEditsBadge();
        this.renderFeatureSelection();
      });
    }

    document.getElementById('btn-undo-edit')?.addEventListener('click', () => this.undo());
    document.getElementById('btn-redo-edit')?.addEventListener('click', () => this.redo());
    document.getElementById('sculpt-preview-toggle')?.addEventListener(
      'change', event => {
        this.previewVisible = !!event.target.checked;
        this.renderPreviewOverlays();
        if (this.previewVisible) this.scheduleCumulativePreview(0);
      });
    document.getElementById('sculpt-preview-current')?.addEventListener(
      'click', () => this.setPreviewMode('current'));
    document.getElementById('sculpt-preview-result')?.addEventListener(
      'click', () => this.setPreviewMode('result'));
    const pendingList = document.getElementById('sculpt-pending-list');
    pendingList?.addEventListener('click', event => {
      const button = event.target.closest('[data-sculpt-operation]');
      if (!button) return;
      const index = Number(button.dataset.sculptOperation);
      this.selectedOperationIndex = this.selectedOperationIndex === index
        ? null : index;
      this.renderPendingList();
      this.refreshImmediatePreview();
    });
    pendingList?.addEventListener('mouseover', event => {
      const button = event.target.closest('[data-sculpt-operation]');
      if (!button) return;
      this.hoverOperationIndex = Number(button.dataset.sculptOperation);
      this.refreshImmediatePreview();
    });
    pendingList?.addEventListener('mouseleave', () => {
      this.hoverOperationIndex = null;
      this.refreshImmediatePreview();
    });
    document.getElementById('feature-selection-clear')?.addEventListener(
      'click', () => this.clearFeatureSelection());
    document.getElementById('feature-selection-choices')?.addEventListener(
      'click', event => {
        const button = event.target.closest('[data-feature-target]');
        if (!button) return;
        this.chooseFeature(String(button.dataset.featureTarget || ''));
      });
    document.getElementById('feature-selection-remove')?.addEventListener(
      'click', () => this.removeSelectedFeature());
    for (const action of ['raise', 'lower', 'smooth']) {
      document.getElementById(`feature-selection-${action}`)?.addEventListener(
        'click', () => this.stageTerrainFeatureAction(action));
    }
    for (const action of ['expand', 'shrink']) {
      document.getElementById(`feature-selection-${action}`)?.addEventListener(
        'click', () => this.stageBiomeFeatureAction(action));
    }
    document.getElementById('feature-selection-reroute')?.addEventListener(
      'click', () => this.stageRouteFeatureAction('reroute'));
    document.getElementById('feature-selection-move')?.addEventListener(
      'click', () => this.beginSettlementRelocation());
    document.getElementById('feature-selection-rename')?.addEventListener(
      'click', () => this.renameSelectedFeature());
    document.getElementById('applied-edits-list')?.addEventListener(
      'click', event => {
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
  }

  refreshUnitLabels() {
    const radius = document.getElementById('editor-radius-val');
    const intensity = document.getElementById('editor-intensity-val');
    if (radius) radius.textContent = editorDisplayUnit(
      'distance-km', this.brushRadiusKm, 0);
    if (intensity) intensity.textContent = editorDisplayUnit(
      'length-m', this.brushIntensityM, 0);
    this.renderPendingList();
    this.renderPreviewSummary();
  }

  updateToolControls() {
    let profile = window.AtlasSculptPreview?.toolProfile(this.activeTool) || {
      name: 'Explore map', controls: [],
      description: 'Pan and inspect without adding terrain edits.',
      instruction: 'Choose a build, carve, or refine tool to begin.',
    };
    if (this.activeTool === 'select' && this.relocatingFeature) {
      profile = {
        ...profile,
        name: `Move ${this.relocatingFeature.name || 'settlement'}`,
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
    // A trail states its own direction. The direction control only shapes the
    // single-peak case, so it stops asking once a second peak is down.
    if (profile.path && (this.gesture?.nodes?.length || 0) >= 2) {
      controls.delete('bearing');
    }
    // Anything with a brush can be painted with. A trail tool builds one
    // record out of several clicked peaks and keeps its own gesture, so it
    // is the one shape a stroke would fight.
    if (!profile.path && window.AtlasSculptPreview?.operationForTool?.(
      this.activeTool, this.brushRadiusKm, this.brushIntensityM,
      this.brushBearingDeg, this.brushStrength, this.brushAspect)) {
      controls.add('paint');
    }
    document.querySelectorAll('#sculpt-control-grid [data-sculpt-control]')
      .forEach(control => {
        control.hidden = !controls.has(control.dataset.sculptControl);
      });
    const name = document.getElementById('sculpt-tool-name');
    const description = document.getElementById('sculpt-tool-description');
    const instruction = document.getElementById('sculpt-tool-instruction');
    const intensityLabel = document.getElementById('editor-intensity-label');
    if (name) name.textContent = profile.name;
    if (description) description.textContent = profile.description;
    if (instruction) instruction.textContent = profile.instruction;
    const minimize = document.getElementById('btn-minimize-sculptor');
    if (minimize) {
      const minimized = document.getElementById('editor-toolbar')?.classList
        .contains('is-minimized');
      minimize.textContent = minimized ? `Show controls · ${profile.name}` : 'Hide controls';
      minimize.setAttribute('aria-pressed', String(Boolean(minimized)));
    }
    if (intensityLabel) intensityLabel.textContent = profile.intensityLabel || 'Height';
    // One line that is either the tool's pointer grammar or, mid-gesture,
    // the numbers the pointer is currently stating.
    const hint = document.getElementById('sculpt-gesture-hint');
    if (hint) {
      const narration = this.gestureNarration();
      hint.textContent = narration
        || window.AtlasSculptPreview?.gestureHint(this.activeTool) || '';
      hint.classList.toggle('is-live', Boolean(narration));
      hint.hidden = !hint.textContent;
    }
    this.updateWorkflow();
  }

  updateWorkflow() {
    const steps = [...document.querySelectorAll('.sculpt-workflow li')];
    if (steps.length !== 4) return;
    const terrainCount = (this.pendingEdits.elevation_nudges || []).length;
    let current = this.activeTool === 'view' && !terrainCount ? 0 : 1;
    if (terrainCount) current = this.previewStatus === 'ready' ? 3 : 2;
    steps.forEach((step, index) => {
      step.classList.toggle('is-complete', index < current);
      step.classList.toggle('is-current', index === current);
    });
  }

  setPreviewMode(mode) {
    if (mode === 'result' && !this.cumulativePreview?.terrain_preview) return;
    this.previewMode = mode === 'current' ? 'current' : 'result';
    this.renderPreviewOverlays();
  }

  mapCoordinate(event, clamp) {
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
      this.brushIrregularity) || null;
  }

  /* ----- one brush, two ways to set it --------------------------------- */

  /** Clamp and snap to a slider's own range, then show it there. */
  syncSlider(id, value, fallback) {
    const number = Number(value);
    if (!Number.isFinite(number)) return fallback;
    const input = document.getElementById(id);
    if (!input) return number;
    const minimum = Number(input.min);
    const maximum = Number(input.max);
    const step = Number(input.step) || 0;
    let next = Math.min(maximum, Math.max(minimum, number));
    if (step > 0) next = minimum + Math.round((next - minimum) / step) * step;
    next = Number(Math.min(maximum, Math.max(minimum, next)).toFixed(6));
    input.value = String(next);
    return next;
  }

  brushChanged() {
    this.refreshImmediatePreview();
    // A brush setting does not change the pending batch, so a gesture that is
    // still being drawn has nothing new for the server to measure.
    if (!this.gesture) this.scheduleCumulativePreview();
  }

  setBrushRadiusKm(value) {
    this.brushRadiusKm = this.syncSlider('editor-radius-slider', value, this.brushRadiusKm);
    const readout = document.getElementById('editor-radius-val');
    if (readout) readout.textContent = editorDisplayUnit(
      'distance-km', this.brushRadiusKm, 0);
    this.brushChanged();
    return this.brushRadiusKm;
  }

  setBrushIntensityM(value) {
    this.brushIntensityM = this.syncSlider('editor-intensity-slider', value, this.brushIntensityM);
    const readout = document.getElementById('editor-intensity-val');
    if (readout) readout.textContent = editorDisplayUnit(
      'length-m', this.brushIntensityM, 0);
    this.brushChanged();
    return this.brushIntensityM;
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

  /* ----- placing a feature on the map ---------------------------------- */

  activeGesture() {
    return window.AtlasSculptPreview?.toolGesture(this.activeTool)
      || { size: false, height: false, direction: false, path: false };
  }

  /** Metres the brush should change, in the direction this tool works. */
  gestureChangeSign() {
    return Number(this.operationForActiveTool()?.delta_m || 0) < 0 ? -1 : 1;
  }

  /** Author coordinates carry the same two decimals a click has always used. */
  authoredNode(point) {
    return {
      lat: parseFloat(Number(point.lat).toFixed(2)),
      lon: parseFloat(Number(point.lon).toFixed(2)),
      height_m: null,
    };
  }

  suppressNextMapClick() {
    // A click always follows its own mousedown within a few milliseconds; a
    // press that never produces one must not silence a later, unrelated click.
    this._suppressMapClick = Date.now() + 700;
  }

  /* Painting is the same operations the click already makes, laid along the
     path the pointer takes. A trail tool builds one record out of several
     clicked peaks, so it keeps its own gesture and is not painted over. */
  canPaintActiveTool() {
    if (!this.paintMode) return false;
    if (this.activeGesture().path) return false;
    return Boolean(this.operationForActiveTool());
  }

  beginPaintStroke(point) {
    this.gesture = {
      tool: this.activeTool,
      phase: 'paint',
      anchor: { lat: point.lat, lon: point.lon },
      last: null,
      historyStart: this.history.length,
      painted: 0,
      truncated: false,
    };
    this.paintAt(point);
  }

  paintAt(point) {
    const gesture = this.gesture;
    const stroke = window.AtlasSculptStroke;
    if (!gesture || gesture.phase !== 'paint' || !stroke) return;
    const planet = this.currentPlanetRadiusKm();
    if (!stroke.shouldStamp(gesture.last, point, {
      radiusKm: this.brushRadiusKm, planetRadiusKm: planet })) return;
    if (gesture.painted >= stroke.MAX_STAMPS) { gesture.truncated = true; return; }
    const operation = this.operationForActiveTool();
    if (!operation) return;
    // Quietly: a per-stamp flash forty times over is not feedback, it is a
    // strobe. The stroke says what it did when the hand comes off the mouse.
    this.recordOperation('elevation_nudges', Object.assign({
      lat: parseFloat(Number(point.lat).toFixed(2)),
      lon: parseFloat(Number(point.lon).toFixed(2)),
      painted: true,
    }, operation));
    gesture.last = { lat: point.lat, lon: point.lon };
    gesture.painted += 1;
  }

  finishPaintStroke() {
    const gesture = this.gesture;
    const stroke = window.AtlasSculptStroke;
    this.gesture = null;
    this.suppressNextMapClick();
    if (!gesture || !stroke) return;
    // One hand movement is one undo step, even when spacing required many
    // stamps. Keep every saved operation intact for preview and rebuild.
    const stamps = this.history.splice(gesture.historyStart);
    if (stamps.length) {
      this.history.push({ type: 'paint-stroke', bucket: 'elevation_nudges',
        values: stamps.map(item => item.value) });
      this.updateEditsBadge();
    }
    this.flashFeedback(stroke.summarise(gesture.painted,
                                        { truncated: gesture.truncated }));
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  handleMapPointerDown(event) {
    if (event.button !== 0) return;
    if (this.activeTool === 'select') {
      // Selection belongs to the Sculptor. A drag must not move the sheet
      // underneath the feature being chosen, and an earlier pan must not
      // leave mapWasDragged set for this click.
      event.stopPropagation();
      const state = editorAppBridge().state;
      if (state) state.mapWasDragged = false;
      this._selectionPointerStart = { x: event.clientX, y: event.clientY,
        moved: false };
      return;
    }
    if (this.canPaintActiveTool()) {
      if (editorAppBridge().state?.mapMeasureEnabled) return;
      const start = this.mapCoordinate(event, true);
      if (!start) return;
      event.preventDefault();
      event.stopPropagation();
      this.pointerCoordinate = start;
      this._pointerClient = { x: event.clientX, y: event.clientY };
      this.beginPaintStroke(start);
      return;
    }
    const gesture = this.activeGesture();
    if (!gesture.size && !gesture.height && !gesture.path) return;
    if (!this.operationForActiveTool()) return;
    if (editorAppBridge().state?.mapMeasureEnabled) return;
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
      nodes.push(this.authoredNode(point));
      this.beginNodeHold(event, nodes.length - 1);
      return;
    }

    if (gesture.path) this.suppressNextMapClick();
    this.gesture = {
      tool: this.activeTool,
      phase: 'press',
      anchor: { lat: point.lat, lon: point.lon },
      anchorClient: { x: event.clientX, y: event.clientY },
      baseRadiusKm: this.brushRadiusKm,
      baseIntensityM: this.brushIntensityM,
      nodes: gesture.path ? [this.authoredNode(point)] : [],
      nodeIndex: gesture.path ? 0 : null,
      promoted: false,
    };
    if (gesture.path) {
      // A trail starts the moment the first peak is clicked; holding that
      // peak gives it a height of its own.
      this.gesture.phase = 'node';
    } else {
      this._gestureHoldTimer = window.setTimeout(() => {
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
    if (this._selectionPointerStart && Math.hypot(
        event.clientX - this._selectionPointerStart.x,
        event.clientY - this._selectionPointerStart.y) > GESTURE_MOVE_PX) {
      this._selectionPointerStart.moved = true;
    }
    const gesture = this.gesture;
    if (!gesture) return;
    this._pointerClient = { x: event.clientX, y: event.clientY };
    if (gesture.phase === 'paint') {
      const point = this.mapCoordinate(event, true);
      if (point) { this.pointerCoordinate = point; this.paintAt(point); }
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
        if (reach != null) {
          this.setBrushRadiusKm(preview.brushRadiusForFootprint(
            this.activeTool, reach));
        }
        if (this.activeGesture().direction && travelled > GESTURE_MOVE_PX) {
          const bearing = geometry.initialBearingDegrees(gesture.anchor, point);
          // The brushes describe an axis, so a drag south-west and a drag
          // north-east mean the same range.
          if (bearing != null) this.setBrushBearingDeg(((bearing % 180) + 180) % 180);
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
    if (this._selectionPointerStart && (!event || event.button === 0)) {
      if (this._selectionPointerStart.moved) this.suppressNextMapClick();
      this._selectionPointerStart = null;
    }
    const gesture = this.gesture;
    if (!gesture || (event && event.button !== 0)) return;
    if (gesture.phase === 'paint') {
      this.finishPaintStroke();
      return;
    }
    if (this._gestureHoldTimer) {
      window.clearTimeout(this._gestureHoldTimer);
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
    if (!this.gesture) return;
    const target = event.target;
    if (target?.closest?.('input, textarea, select, [contenteditable="true"]')) {
      return;
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      this.cancelGesture('Cancelled the placement');
    } else if (event.key === 'Enter') {
      event.preventDefault();
      if (this.gesture.phase === 'path') this.finishGesturePath();
      else if (this.gesture.phase === 'height') this.commitGesture();
    } else if (event.key === 'Backspace' && this.gesture.phase === 'path') {
      event.preventDefault();
      this.gesture.nodes.pop();
      if (!this.gesture.nodes.length) this.cancelGesture('Cancelled the range');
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

  cancelGesture(message) {
    const had = Boolean(this.gesture);
    this.endGesture();
    if (had && message) this.flashFeedback(message);
  }

  endGesture() {
    if (this._gestureHoldTimer) {
      window.clearTimeout(this._gestureHoldTimer);
      this._gestureHoldTimer = null;
    }
    this.gesture = null;
    const container = document.getElementById('map-container');
    if (container && this.activeTool !== 'view') {
      container.style.cursor = 'crosshair';
    }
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

  /** A raised trail is a run of peaks; a carved one is a run of points. */
  trailNodeWord(deltaM = null) {
    const sign = deltaM === null ? this.gestureChangeSign()
      : (Number(deltaM) < 0 ? -1 : 1);
    return sign < 0 ? 'point' : 'peak';
  }

  /** What the pointer is doing right now, in words. */
  gestureNarration() {
    const gesture = this.gesture;
    const preview = window.AtlasSculptPreview;
    if (!gesture || !preview) return '';
    // Read the numbers off the record that is about to be made. Two tools
    // derive a narrower or shallower edit from the shared brush, and the
    // figure beside the pointer has to be the one the terrain will get.
    const operation = this.prospectiveOperation();
    const radius = editorDisplayUnit('distance-km',
      Number(operation?.radius_km ?? this.brushRadiusKm), 0);
    const change = editorDisplayUnit('length-m', Math.abs(
      Number(operation?.delta_m ?? this.brushIntensityM)), 0);
    const carving = this.gestureChangeSign() < 0;
    const word = this.trailNodeWord();
    if (gesture.phase === 'sizing') {
      return `${radius} across${this.activeGesture().direction
        ? ` · ${Math.round(this.brushBearingDeg)}°` : ''} — release to `
        + (this.activeGesture().height
          ? `set the ${carving ? 'depth' : 'height'}` : 'place it');
    }
    if (gesture.phase === 'node') {
      const index = (gesture.nodeIndex ?? 0) + 1;
      const named = `${word[0].toUpperCase()}${word.slice(1)} ${index}`;
      return gesture.promoted
        ? `${named} · ${change} — release to keep it`
        : `${named} placed — hold and drag to give it its own `
          + `${carving ? 'depth' : 'height'}`;
    }
    if (gesture.phase === 'path') {
      const planet = this.currentPlanetRadiusKm();
      const length = operation && planet
        ? preview.rangeLengthKm(operation, planet) : 0;
      const count = gesture.nodes.length;
      return `${count} ${word}${count === 1 ? '' : 's'}`
        + `${length >= 1 ? ` · ${editorDisplayUnit(
          'distance-km', length, 0)}` : ''}`
        + ` — click the next ${word}, or click the last one again to finish`;
    }
    if (gesture.phase === 'height') {
      return `${carving ? 'Depth' : 'Height'} ${change}`
        + ' — move to adjust, click to place';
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

  storageKey(worldId = this.currentWorldId) {
    return worldId ? `fantasymap.pendingEdits.${worldId}` : null;
  }

  activateWorld(worldId) {
    if (this.currentWorldId === worldId) return;
    this.clearCumulativePreview();
    this.currentWorldId = worldId || null;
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
    this.featureActionOverlay = null;
    this._featureSelectionSequence += 1;
    this._featureTerrainSequence += 1;
    this._featureClassSequence += 1;
    this._featureCivilizationSequence += 1;
    this.featureTerrainPending = false;
    this.featureClassPending = false;
    this.featureCivilizationPending = false;
    this.relocatingFeature = null;
    this.featureActionOverlay = null;
    this.featurePreviewOverlays.clear();
    this.appliedEdits = [];
    this.appliedBaseline = [];
    this.appliedOverrideTemplate = {};
    this.appliedRevision = 'legacy';
    this.selectedAppliedEditId = null;
    this._savedAppliedDraft = null;
    this._savedAppliedRevision = null;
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
        for (const bucket of [
          'elevation_nudges', 'feature_removals', 'custom_pois']) {
          this.pendingEdits[bucket] = (this.pendingEdits[bucket] || []).map(
            operation => window.AtlasSculptPreview?.prepareOperation(
              bucket, operation) || operation);
        }
        const restoreHistoryRecord = operation => {
          if (operation?.type === 'applied-change') return operation;
          return {
            ...operation,
            type: 'pending-add',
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
  }

  async selectFeatureAt(lat, lon) {
    if (!this.currentWorldId) return;
    const clickedCell = window.AtlasMapGeometry?.latLonToGridCell(
      lat, lon, this.featureSelectionGrid?.width,
      this.featureSelectionGrid?.height);
    if (this.selectedFeature && clickedCell && this.featureSelectionCell
        && clickedCell.row === this.featureSelectionCell.row
        && clickedCell.column === this.featureSelectionCell.column) {
      this.clearFeatureSelection();
      return;
    }
    const worldId = this.currentWorldId;
    const sequence = ++this._featureSelectionSequence;
    this.selectedFeatureOverlay = null;
    this.featureActionOverlay = null;
    this.syncPreviewOverlay();
    const panel = document.getElementById('feature-selection-panel');
    const name = document.getElementById('feature-selection-name');
    const detail = document.getElementById('feature-selection-detail');
    if (panel) panel.hidden = false;
    if (name) name.textContent = 'Reading saved world…';
    if (detail) detail.textContent = `${lat.toFixed(2)}°, ${lon.toFixed(2)}°`;
    try {
      const response = await fetch(
        `/api/worlds/${encodeURIComponent(worldId)}/cell?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}`);
      const data = await response.json();
      if (sequence !== this._featureSelectionSequence
          || worldId !== this.currentWorldId) return;
      if (!response.ok) throw new Error(data.error || 'feature query failed');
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
      this.selectedFeature = this.featureCandidates[0] || null;
      this.renderFeatureSelection();
      this.updateToolControls();
      this.refreshImmediatePreview();
      this.loadFeatureHighlight();
      if (!this.selectedFeature) {
        this.flashFeedback('No editable feature was found at that location');
      }
    } catch (error) {
      if (sequence !== this._featureSelectionSequence
          || worldId !== this.currentWorldId) return;
      this.featureCandidates = [];
      this.selectedFeature = null;
      this.featureSelectionCell = null;
      this.featureSelectionGrid = null;
      this.selectedFeatureOverlay = null;
      this.featureActionOverlay = null;
      this._featureSelectionSequence += 1;
      this.syncPreviewOverlay();
      this.updateToolControls();
      if (name) name.textContent = 'Selection unavailable';
      if (detail) detail.textContent = error.message;
    }
  }

  chooseFeature(featureId) {
    this.relocatingFeature = null;
    this.selectedFeature = this.featureCandidates.find(
      feature => String(feature.id) === featureId) || null;
    this.featureActionOverlay = null;
    this.renderFeatureSelection();
    this.updateToolControls();
    this.refreshImmediatePreview();
    this.loadFeatureHighlight();
  }

  async loadFeatureHighlight() {
    const feature = this.selectedFeature;
    const worldId = this.currentWorldId;
    const sequence = ++this._featureSelectionSequence;
    this.selectedFeatureOverlay = null;
    this.syncPreviewOverlay();
    if (!feature?.id || !worldId) return;
    try {
      const projection = window.AtlasMapProjection?.activeId?.() || 'equirectangular';
      const response = await fetch(
        `/api/worlds/${encodeURIComponent(worldId)}/feature-selection?feature_id=${encodeURIComponent(feature.id)}&projection=${encodeURIComponent(projection)}`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'feature highlight failed');
      if (sequence !== this._featureSelectionSequence
          || worldId !== this.currentWorldId
          || projection !== (window.AtlasMapProjection?.activeId?.() || 'equirectangular')
          || feature.id !== this.selectedFeature?.id) return;
      this.selectedFeatureOverlay = data.overlay || null;
      this.syncPreviewOverlay();
    } catch (_) {
      if (sequence === this._featureSelectionSequence) {
        this.selectedFeatureOverlay = null;
        this.syncPreviewOverlay();
      }
    }
  }

  clearFeatureSelection() {
    this.featureCandidates = [];
    this.selectedFeature = null;
    this.featureSelectionCell = null;
    this.featureSelectionGrid = null;
    this.selectedFeatureOverlay = null;
    this.featureActionOverlay = null;
    this.relocatingFeature = null;
    this._featureSelectionSequence += 1;
    this._featureCivilizationSequence += 1;
    this.featureCivilizationPending = false;
    this.renderFeatureSelection();
    this.updateToolControls();
    this.refreshImmediatePreview();
  }

  renderFeatureSelection() {
    const panel = document.getElementById('feature-selection-panel');
    const name = document.getElementById('feature-selection-name');
    const detail = document.getElementById('feature-selection-detail');
    const choices = document.getElementById('feature-selection-choices');
    const action = document.getElementById('feature-selection-remove');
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
        && ['road', 'sea_lane'].includes(operation.feature_type));
    const stagedPreviewOperation = stagedClassOperation
      || stagedCivilizationOperation || stagedRouteOperation;
    this.featureActionOverlay = stagedPreviewOperation
      ? (this.featurePreviewOverlays.get(stagedPreviewOperation.id) || null)
      : null;
    panel.hidden = !this.selectedFeature && !this.featureCandidates.length;
    if (!this.selectedFeature) {
      name.textContent = 'Choose a feature';
      detail.textContent = 'Click the map to inspect editable targets.';
      choices.replaceChildren();
      if (action) action.hidden = true;
      if (reshape) reshape.hidden = true;
      if (biomeActions) biomeActions.hidden = true;
      if (routeActions) routeActions.hidden = true;
      if (civilizationActions) civilizationActions.hidden = true;
      if (namingActions) namingActions.hidden = true;
      if (next) next.textContent = 'Choose a generated feature to see the actions available for it.';
      return;
    }
    name.textContent = this.selectedFeature.name || 'Selected feature';
    detail.textContent = `${this.selectedFeature.detail || this.selectedFeature.type || ''} · ${this.selectedFeature.domain || 'world'}`;
    choices.replaceChildren(...this.featureCandidates.map(feature => {
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.featureTarget = String(feature.id || '');
      button.className = 'feature-selection-choice';
      button.classList.toggle(
        'is-selected', feature.id === this.selectedFeature.id);
      button.setAttribute(
        'aria-pressed', String(feature.id === this.selectedFeature.id));
      button.textContent = feature.name || feature.type || 'Feature';
      button.title = feature.detail || '';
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
      && ['road', 'sea_lane'].includes(this.selectedFeature.type);
    const canReshapeSettlement = canReshape
      && this.selectedFeature.domain === 'civilization'
      && this.selectedFeature.type === 'settlement';
    const canRename = (this.selectedFeature.actions || []).includes('rename')
      && Boolean(this.selectedFeature.name_entity_id);
    const canReshapeElevation = canReshape
      && ['terrain', 'hydrology'].includes(this.selectedFeature.domain);
    const stagedRemoval = (this.pendingEdits.feature_removals || []).some(
      operation => operation.feature_id === this.selectedFeature.id);
    const stagedTerrain = (this.pendingEdits.elevation_nudges || []).some(
      operation => operation.source_feature_id === this.selectedFeature.id);
    const staged = stagedRemoval || stagedTerrain;
    if (action) {
      action.hidden = !canRemove;
      action.disabled = staged || this.featureTerrainPending
        || this.featureClassPending || this.featureCivilizationPending
        || Boolean(this.relocatingFeature);
      action.textContent = staged ? 'Change staged' : (
        this.selectedFeature.type === 'biome'
          ? 'Replace with surrounding biome'
          : this.selectedFeature.type === 'island'
            ? 'Remove island'
            : ['mountains', 'hills'].includes(this.selectedFeature.type)
              ? `Flatten ${this.selectedFeature.name}`
              : `Remove ${this.selectedFeature.name}`);
    }
    if (reshape) reshape.hidden = !canReshapeElevation;
    if (biomeActions) biomeActions.hidden = !canReshapeBiome;
    if (boundaryLabel) boundaryLabel.textContent =
      this.selectedFeature.type === 'realm'
        ? 'Move realm frontier one band'
        : this.selectedFeature.type === 'magical_region'
          ? 'Resize magical footprint one band'
          : 'Reshape classification boundary';
    if (routeActions) routeActions.hidden = !canReshapeRoute;
    if (civilizationActions) {
      civilizationActions.hidden = !canReshapeSettlement;
    }
    if (namingActions) namingActions.hidden = !canRename;
    reshapeButtons.forEach(button => {
      button.disabled = staged || this.featureTerrainPending
        || this.featureClassPending || this.featureCivilizationPending;
      if (this.selectedFeature.type === 'river') {
        button.textContent = button.id.endsWith('raise') ? 'Raise bed'
          : button.id.endsWith('lower') ? 'Deepen course' : 'Smooth valley';
      } else if (this.selectedFeature.type === 'lake') {
        button.textContent = button.id.endsWith('raise') ? 'Raise basin'
          : button.id.endsWith('lower') ? 'Deepen basin' : 'Smooth basin';
      } else {
        button.textContent = button.id.endsWith('raise') ? 'Raise'
          : button.id.endsWith('lower') ? 'Lower' : 'Smooth';
      }
    });
    biomeButtons.forEach(button => {
      button.disabled = staged || this.featureTerrainPending
        || this.featureClassPending || this.featureCivilizationPending;
    });
    routeButtons.forEach(button => {
      button.disabled = staged || this.featureTerrainPending
        || this.featureClassPending || this.featureCivilizationPending;
    });
    civilizationButtons.forEach(button => {
      button.disabled = staged || this.featureCivilizationPending;
      button.textContent = this.relocatingFeature
        ? 'Cancel move' : 'Choose new location';
    });
    const renameButton = document.getElementById('feature-selection-rename');
    if (renameButton) {
      renameButton.disabled = !canRename || this.featureCivilizationPending;
    }
    if ((this.featureTerrainPending || this.featureClassPending
         || this.featureCivilizationPending) && next) {
      next.textContent = this.featureCivilizationPending
        ? 'Checking the new settlement location…'
        : this.featureClassPending
        ? 'Preparing the exact generated-feature boundary preview…'
        : 'Preparing the exact selected terrain footprint…';
      return;
    }
    if (next) {
      if (staged) {
        next.textContent = stagedCivilizationOperation?.action === 'move'
          ? 'The old location is coral and the new location is green. Roads, realms, names, lore and maps rebuild only after Apply & re-simulate.'
          : stagedRouteOperation?.action === 'reroute'
          ? `The coral area is a ${stagedRouteOperation.avoid_radius_km || 180} km avoid zone for this route only. Apply re-solves the same endpoints by least travel cost; no freehand replacement is implied.`
          : stagedClassOperation
          ? `${stagedClassOperation.feature_action_label}: ${stagedClassOperation.feature_changed_cells || 0} changed cells are highlighted ${stagedClassOperation.action === 'expand' ? 'green' : 'coral'}. Nothing changes until Apply & re-simulate.`
          : 'This change is pending. Nothing changes until Apply & re-simulate.';
      } else if (this.relocatingFeature && canReshapeSettlement) {
        next.textContent = 'Click the destination on the map. It must be land and cannot already contain another settlement.';
      } else if (this.selectedFeature.type === 'settlement') {
        next.textContent = 'Remove deletes this generated settlement. Move chooses a new land cell before roads and realms are rebuilt; terrain and climate stay unchanged.';
      } else if (this.selectedFeature.type === 'lake' && canRemove) {
        next.textContent = canReshape
          ? 'Remove suppresses the solved lake without changing terrain. Raise, deepen, or smooth instead changes the basin before hydrology rebuilds its shoreline.'
          : 'Removes the solved standing water; the basin terrain remains for later reshaping.';
      } else if (this.selectedFeature.type === 'river' && canRemove) {
        next.textContent = canReshape
          ? 'Remove excludes the current network. Deepening reinforces its terrain; raising encourages hydrology to reroute it, without guaranteeing a replacement line.'
          : 'Excludes this connected channel network before downstream maps and world systems rebuild.';
      } else if (this.selectedFeature.type === 'biome' && canRemove) {
        next.textContent = canReshapeBiome
          ? 'Expand or shrink this classification by one cell band, or replace the whole connected patch. Terrain and climate stay unchanged.'
          : 'Reclassifies this connected patch as its dominant neighboring land biome.';
      } else if (this.selectedFeature.type === 'realm') {
        next.textContent = 'Expand or shrink this realm by one border band. Settlement cells remain protected; names, lore and political maps rebuild on Apply & re-simulate.';
      } else if (this.selectedFeature.type === 'magical_region') {
        next.textContent = 'Remove clears this whole generated magical footprint. Expand or shrink moves its boundary one band; leylines, routes, names, lore and maps rebuild on Apply & re-simulate.';
      } else if (canReshapeRoute) {
        next.textContent = 'Remove excludes this endpoint pair. Reroute makes the coral avoid zone expensive and lets least-cost pathfinding find another course; it does not draw a freehand line.';
      } else if (this.selectedFeature.type === 'island') {
        next.textContent = 'Raise, lower, smooth, or sink this exact connected landmass. The terrain preview appears before re-simulation.';
      } else if (canReshape) {
        next.textContent = 'Raise, lower, or smooth this exact natural-region footprint. Flatten is available for hills and mountains.';
      } else {
        next.textContent = 'This feature can be inspected, but it has no physical terrain action yet.';
      }
    }
  }

  removeSelectedFeature() {
    const feature = this.selectedFeature;
    if (!feature || !(feature.actions || []).includes('remove')) return;
    if (feature.domain === 'terrain') {
      this.stageTerrainFeatureAction('remove');
      return;
    }
    if (feature.domain === 'fantasy'
        && feature.type === 'magical_region') {
      this.stageBiomeFeatureAction('remove');
      return;
    }
    if ((this.pendingEdits.feature_removals || []).some(
      operation => operation.feature_id === feature.id)) return;
    const anchor = feature.anchor || {};
    const latitude = Number(anchor.latitude);
    const longitude = Number(anchor.longitude);
    if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) {
      this.flashFeedback('This feature has no durable geographic anchor');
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
      ...(Number.isInteger(sourceBiomeId)
        ? { source_biome_id: sourceBiomeId } : {}),
      lat: latitude,
      lon: longitude,
    });
    this.renderFeatureSelection();
    this.flashFeedback(replacingBiome
      ? `Staged replacement of ${feature.name}`
      : `Staged removal of ${feature.name}`);
  }

  async stageTerrainFeatureAction(action) {
    const feature = this.selectedFeature;
    const worldId = this.currentWorldId;
    const permitted = action === 'remove' ? 'remove' : 'reshape';
    if (!worldId || !['terrain', 'hydrology'].includes(feature?.domain)
        || !(feature.actions || []).includes(permitted)) return;
    if ((this.pendingEdits.elevation_nudges || []).some(
      operation => operation.source_feature_id === feature.id)) return;
    const revision = String(
      editorAppBridge().state?.activeWorldData?.active_revision || 'legacy');
    const sequence = ++this._featureTerrainSequence;
    this.featureTerrainPending = true;
    this.renderFeatureSelection();
    try {
      const response = await fetch(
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
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'terrain feature edit failed');
      if (sequence !== this._featureTerrainSequence
          || worldId !== this.currentWorldId
          || feature.id !== this.selectedFeature?.id
          || String(data.active_revision || 'legacy') !== String(revision)) return;
      this.recordOperation('elevation_nudges', data.operation);
      this.selectedOperationIndex = this.pendingEdits.elevation_nudges.length - 1;
      this.flashFeedback(`Staged ${data.operation.feature_action_label}`);
    } catch (error) {
      if (sequence === this._featureTerrainSequence) {
        this.flashFeedback(error.message || 'Could not prepare that terrain edit');
      }
    } finally {
      if (sequence === this._featureTerrainSequence) {
        this.featureTerrainPending = false;
        this.renderFeatureSelection();
      }
    }
  }

  async stageBiomeFeatureAction(action) {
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
      const response = await fetch(requestPath, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            feature_id: feature.id,
            action,
            active_revision: revision,
          }),
        });
      const data = await response.json();
      if (!response.ok) throw new Error(
        data.error || `${isRealm ? 'realm' : isFantasy ? 'magical region' : 'biome'} edit failed`);
      if (sequence !== this._featureClassSequence
          || worldId !== this.currentWorldId
          || feature.id !== this.selectedFeature?.id
          || String(data.active_revision || 'legacy') !== String(revision)) return;
      const operation = this.recordOperation(
        'feature_removals', data.operation);
      if (operation?.id && data.preview_overlay) {
        this.featurePreviewOverlays.set(operation.id, data.preview_overlay);
        this.featureActionOverlay = data.preview_overlay;
        this.syncPreviewOverlay();
      }
      this.flashFeedback(
        `Staged ${data.operation.feature_action_label} across ${data.summary.changed_cells} cells`);
    } catch (error) {
      if (sequence === this._featureClassSequence) {
        this.flashFeedback(error.message
          || `Could not prepare that ${isRealm ? 'realm' : isFantasy ? 'magical-region' : 'biome'} edit`);
      }
    } finally {
      if (sequence === this._featureClassSequence) {
        this.featureClassPending = false;
        this.renderFeatureSelection();
      }
    }
  }

  async stageRouteFeatureAction(action) {
    const feature = this.selectedFeature;
    const worldId = this.currentWorldId;
    if (!worldId || feature?.domain !== 'settlement'
        || !['road', 'sea_lane'].includes(feature.type)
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
      const response = await fetch(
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
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'route edit failed');
      if (sequence !== this._featureClassSequence
          || worldId !== this.currentWorldId
          || feature.id !== this.selectedFeature?.id
          || String(data.active_revision || 'legacy') !== revision) return;
      const operation = this.recordOperation('feature_removals', data.operation);
      if (operation?.id && data.preview_overlay) {
        this.featurePreviewOverlays.set(operation.id, data.preview_overlay);
        this.featureActionOverlay = data.preview_overlay;
        this.syncPreviewOverlay();
      }
      this.flashFeedback(`Staged ${data.operation.feature_action_label}`);
    } catch (error) {
      if (sequence === this._featureClassSequence) {
        this.flashFeedback(error.message || 'Could not prepare that route edit');
      }
    } finally {
      if (sequence === this._featureClassSequence) {
        this.featureClassPending = false;
        this.renderFeatureSelection();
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
      ? 'Choose the new settlement location on land'
      : 'Settlement move cancelled');
  }

  async stageSettlementFeatureAction(action, targetLatitude, targetLongitude) {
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
      const response = await fetch(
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
      const data = await response.json();
      if (!response.ok) throw new Error(
        data.error || 'settlement relocation failed');
      if (sequence !== this._featureCivilizationSequence
          || worldId !== this.currentWorldId
          || feature.id !== this.selectedFeature?.id
          || String(data.active_revision || 'legacy') !== String(revision)) return;
      const operation = this.recordOperation(
        'feature_removals', data.operation);
      if (operation?.id && data.preview_overlay) {
        this.featurePreviewOverlays.set(operation.id, data.preview_overlay);
        this.featureActionOverlay = data.preview_overlay;
        this.syncPreviewOverlay();
      }
      this.relocatingFeature = null;
      this.flashFeedback(`Staged ${data.operation.feature_action_label}`);
    } catch (error) {
      if (sequence === this._featureCivilizationSequence) {
        this.flashFeedback(
          error.message || 'Could not move that settlement there');
      }
    } finally {
      if (sequence === this._featureCivilizationSequence) {
        this.featureCivilizationPending = false;
        this.renderFeatureSelection();
        this.updateToolControls();
      }
    }
  }

  async stageNewSettlement(targetLatitude, targetLongitude) {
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
      const response = await fetch(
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
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'settlement placement failed');
      if (sequence !== this._featureCivilizationSequence
          || worldId !== this.currentWorldId
          || String(data.active_revision || 'legacy') !== revision) return;
      const operation = this.recordOperation('feature_removals', data.operation);
      if (operation?.id && data.preview_overlay) {
        this.featurePreviewOverlays.set(operation.id, data.preview_overlay);
        this.featureActionOverlay = data.preview_overlay;
        this.syncPreviewOverlay();
      }
      const score = Math.round(Number(data.summary?.target_suitability || 0) * 100);
      this.flashFeedback(`Staged ${data.operation.feature_action_label} · ${score}% suitability`);
    } catch (error) {
      if (sequence === this._featureCivilizationSequence) {
        this.flashFeedback(error.message || 'Could not place a settlement there');
      }
    } finally {
      if (sequence === this._featureCivilizationSequence) {
        this.featureCivilizationPending = false;
        this.updateToolControls();
      }
    }
  }

  async renameSelectedFeature() {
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
      if (!selected || selected === feature.name) return;
      const renamed = { ...feature, name: selected };
      this.selectedFeature = renamed;
      this.featureCandidates = this.featureCandidates.map(candidate =>
        candidate.id === feature.id ? renamed : candidate);
      this.flashFeedback(`Renamed ${feature.name} to ${selected} everywhere`);
    } catch (error) {
      this.flashFeedback(error.message || 'Could not rename that feature');
    } finally {
      this.featureCivilizationPending = false;
      this.renderFeatureSelection();
    }
  }

  async loadAppliedEdits() {
    const worldId = this.currentWorldId;
    if (!worldId) return;
    try {
      const response = await fetch(
        `/api/worlds/${encodeURIComponent(worldId)}/edits`);
      const data = await response.json();
      if (!response.ok || this.currentWorldId !== worldId) return;
      this.appliedBaseline = structuredClone(
        Array.isArray(data.operations) ? data.operations : []);
      this.appliedOverrideTemplate = structuredClone(data.overrides || {});
      this.appliedRevision = String(data.active_revision || 'legacy');
      const canRestoreDraft = this._savedAppliedDraft
        && this._savedAppliedRevision === this.appliedRevision;
      this.appliedEdits = structuredClone(
        canRestoreDraft ? this._savedAppliedDraft : this.appliedBaseline);
      if (!canRestoreDraft) {
        this.history = this.history.filter(
          operation => operation?.type !== 'applied-change');
        this.redoStack = this.redoStack.filter(
          operation => operation?.type !== 'applied-change');
      }
    } catch (_) {
      this.appliedEdits = [];
      this.appliedBaseline = [];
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
  }

  appliedEditsChanged() {
    return window.AtlasSculptPreview?.appliedEditsChanged(
      this.appliedBaseline, this.appliedEdits) || false;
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
      next, operation.enabled === false ? 'Disabled applied edit' : 'Enabled applied edit');
  }

  removeAppliedEdit(id) {
    const operation = this.appliedEdits.find(row => String(row.id) === id);
    if (!operation) return;
    const label = operation.bucket === 'custom_pois'
      ? (operation.name || 'story pin')
      : operation.bucket === 'feature_removals'
        ? (operation.feature_name || 'generated feature')
        : (operation.feature_action_label || (operation.mode === 'protect'
          ? 'protected sculpt area' : 'terrain edit'));
    this.updateAppliedDraft(
      this.appliedEdits.filter(row => String(row.id) !== id),
      `Marked ${label} for removal`);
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
      ? `${changes} change${changes === 1 ? '' : 's'} pending. Nothing changes until Apply & re-simulate.`
      : 'These durable operations are replayed whenever this world is rebuilt. Select one to see its footprint.';
    list.replaceChildren(...this.appliedEdits.map(operation => {
      const item = document.createElement('li');
      item.classList.toggle('is-disabled', operation.enabled === false);
      item.classList.toggle(
        'is-selected', String(operation.id) === this.selectedAppliedEditId);
      const label = operation.bucket === 'custom_pois'
        ? (operation.name || 'Story pin')
        : operation.bucket === 'feature_removals'
          ? (operation.feature_action_label || (operation.action === 'replace'
            ? `Replace ${operation.feature_name || 'biome patch'}`
            : `Remove ${operation.feature_name || 'generated feature'}`))
        : (operation.feature_action_label
          || (operation.mode === 'protect' ? (operation.protection_scope === 'terrain'
            ? 'Preserved terrain' : 'Protected sculpt area')
            : operation.mode === 'island' ? 'Island' : 'Terrain edit'));
      const state = operation.enabled === false ? 'disabled' : 'active';
      const title = document.createElement('button');
      title.type = 'button';
      title.className = 'applied-edit-select';
      title.dataset.appliedAction = 'select';
      title.dataset.appliedId = String(operation.id || '');
      title.setAttribute('aria-pressed', String(
        String(operation.id) === this.selectedAppliedEditId));
      const description = document.createElement('span');
      const identifier = document.createElement('code');
      const actions = document.createElement('div');
      actions.className = 'applied-edit-actions';
      const toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.dataset.appliedAction = 'toggle';
      toggle.dataset.appliedId = String(operation.id || '');
      toggle.textContent = operation.enabled === false ? 'Enable' : 'Disable';
      toggle.title = `${toggle.textContent} this edit on the next rebuild`;
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.dataset.appliedAction = 'remove';
      remove.dataset.appliedId = String(operation.id || '');
      remove.textContent = 'Remove';
      remove.title = 'Remove this edit on the next rebuild';
      actions.append(toggle, remove);
      title.textContent = label;
      description.textContent = `${operation.domain || 'world'} · ${state}`;
      identifier.textContent = operation.id || 'legacy';
      item.append(title, description, identifier, actions);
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
    setSlider('editor-radius-slider', repair.radius_km);
    setSlider('editor-intensity-slider', repair.intensity_m);
    setSlider('editor-bearing-slider', repair.bearing_deg);
    setSlider('editor-strength-slider', repair.strength);
    this.guidedRepair = {
      checkId: finding.id || null,
      title: repair.title || 'Guided repair',
      tool: repair.tool,
    };

    const preview = document.getElementById('editor-impact-preview');
    if (preview) {
      preview.textContent = `${repair.title || 'Guided repair'} prepared. ` +
        `${repair.guidance || 'Click once on the inspected area, then review the pending edit.'} ` +
        'Nothing has been changed yet.';
      preview.classList.add('guided-repair');
    }
    this.flashFeedback(
      `${repair.title || 'Repair brush'} ready — click once to place it`);
    return true;
  }

  persistPending() {
    const key = this.storageKey();
    if (!key) return;
    const count = (this.pendingEdits.elevation_nudges || []).length +
      (this.pendingEdits.feature_removals || []).length +
      (this.pendingEdits.custom_pois || []).length;
    const appliedChanged = this.appliedEditsChanged();
    const appliedDraft = appliedChanged
      ? this.appliedEdits : this._savedAppliedDraft;
    const appliedRevision = appliedChanged
      ? this.appliedRevision : this._savedAppliedRevision;
    if (!count && !appliedDraft
        && !this.history.length && !this.redoStack.length) {
      localStorage.removeItem(key);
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
    localStorage.setItem(key, JSON.stringify(saved));
  }

  clearPersisted() {
    const key = this.storageKey();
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
    } else if (operation.type === 'paint-stroke') {
      const ids = new Set(operation.values.map(value => value.id));
      this.pendingEdits[operation.bucket] = this.pendingEdits[operation.bucket]
        .filter(value => !ids.has(value.id));
    } else {
      const bucket = this.pendingEdits[operation.bucket] || [];
      const id = operation.value?.id;
      const index = id == null ? bucket.length - 1
        : bucket.findIndex(row => row.id === id);
      if (index >= 0) bucket.splice(index, 1);
    }
    this.redoStack.push(operation);
    this.updateEditsBadge();
    this.renderFeatureSelection();
    this.syncPreviewOverlay();
    this.flashFeedback('Undid the last pending edit');
  }

  redo() {
    const operation = this.redoStack.pop();
    if (!operation) return;
    if (operation.type === 'applied-change') {
      this.appliedEdits = structuredClone(operation.after);
      this.renderAppliedEdits();
    } else if (operation.type === 'paint-stroke') {
      this.pendingEdits[operation.bucket].push(
        ...structuredClone(operation.values));
    } else {
      this.pendingEdits[operation.bucket].push(structuredClone(operation.value));
    }
    this.history.push(operation);
    this.updateEditsBadge();
    this.renderFeatureSelection();
    this.syncPreviewOverlay();
    this.flashFeedback('Restored the last pending edit');
  }

  addElevationNudge(lat, lon, radiusKm, deltaM) {
    this.addTerrainOperation(lat, lon, {
      mode: 'delta',
      label: deltaM > 0 ? 'peak' : 'depression',
      radius_km: radiusKm,
      delta_m: deltaM,
    });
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
    const label = operation.label || operation.mode || 'terrain edit';
    delete operation.label;
    this.recordOperation('elevation_nudges', operation);
    this.flashFeedback(`Added pending ${label} at ${lat}°, ${lon}°`);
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
    (this.pendingEdits.elevation_nudges || []).forEach((operation, index) => {
      const item = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.sculptOperation = String(index);
      button.dataset.sculptGlyph = window.AtlasSculptPreview.operationGlyph(operation);
      button.classList.toggle('is-selected', this.selectedOperationIndex === index);
      if (operation.source_feature_id) {
        button.textContent = `${index + 1} · ${operation.feature_action_label || 'Reshape feature'} · exact ${operation.feature_type || 'terrain'} footprint`;
        button.title = 'Highlight this feature-shaped terrain edit';
        button.setAttribute(
          'aria-pressed', String(this.selectedOperationIndex === index));
        item.appendChild(button);
        list.appendChild(item);
        return;
      }
      const kind = operation.protection_scope === 'terrain' ? 'preserve saved terrain'
        : window.AtlasSculptPreview.operationKind(operation);
      if (window.AtlasSculptPreview.isRange(operation)) {
        const nodes = window.AtlasSculptPreview.rangeNodes(operation);
        const planet = this.currentPlanetRadiusKm();
        const run = planet
          ? window.AtlasSculptPreview.rangeLengthKm(operation, planet) : 0;
        const word = this.trailNodeWord(operation.delta_m);
        button.textContent = `${index + 1} · ${kind} · `
          + `${nodes.length} ${word}s`
          + `${run ? ` · ${editorDisplayUnit('distance-km', run, 0)} long` : ''}`
          + ` · ${editorDisplayUnit('distance-km', operation.radius_km || 0, 0)} wide`
          + ` · ${editorDisplayUnit('length-m', Number(operation.delta_m || 0), 0,
            { sign: true })}`;
        button.title = `Highlight drawn range ${index + 1}`;
        button.setAttribute(
          'aria-pressed', String(this.selectedOperationIndex === index));
        item.appendChild(button);
        list.appendChild(item);
        return;
      }
      const aspect = Number(operation.aspect || 1);
      const delta = Number(operation.delta_m || 0);
      const bearing = Number(operation.bearing_deg || 0);
      const strength = Number(operation.strength || 0);
      const irregularity = Number(operation.irregularity || 0);
      const elevationText = operation.mode === 'island'
        ? ` · summit ${editorDisplayUnit('length-m', delta, 0)}`
        : delta ? ` · ${editorDisplayUnit(
          'length-m', delta, 0, { sign: true })}` : '';
      button.textContent = `${index + 1} · ${kind} · `
        + editorDisplayUnit('distance-km', operation.radius_km || 0, 0)
        + `${aspect > 1 || irregularity > 0
          ? ` · ${aspect.toFixed(2)}× @ ${Math.round(bearing)}°` : ''}`
        + `${irregularity > 0
          ? ` · coast ${Math.round(irregularity * 100)}%` : ''}`
        + elevationText;
      button.title = `Highlight pending terrain edit ${index + 1}`
        + `${strength ? ` · ${Math.round(strength * 100)}% strength` : ''}`;
      button.setAttribute('aria-pressed', String(this.selectedOperationIndex === index));
      item.appendChild(button);
      list.appendChild(item);
    });
    (this.pendingEdits.feature_removals || []).forEach(operation => {
      const item = document.createElement('li');
      item.className = 'feature-removal-pending';
      const label = operation.feature_action_label || (
        operation.action === 'replace'
          ? `Replace ${operation.feature_name || 'biome patch'}`
          : `Remove ${operation.feature_name || 'generated feature'}`);
      const description = document.createElement('span');
      const detail = document.createElement('small');
      description.textContent = label;
      detail.textContent = operation.domain === 'ecology'
        ? `${operation.feature_changed_cells || 0} cells · classification boundary · terrain and climate unchanged`
        : operation.domain === 'civilization'
          ? 'settlement change · roads, realms, names and maps rebuild'
        : `${operation.domain || 'world'} · applied during re-simulation`;
      item.append(description, detail);
      list.appendChild(item);
    });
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
      return `<circle class="sculpt-node${authored ? ' is-authored' : ''}" `
        + `cx="${point.x.toFixed(2)}" cy="${point.y.toFixed(2)}" r="6"></circle>`
        + `<text class="sculpt-marker-label" x="${point.x.toFixed(2)}" `
        + `y="${point.y.toFixed(2)}">${label}</text>`;
    }).join('');
    return `<g class="${classes.join(' ')}">`
      + this.pathMarkup(preview.rangeSegments(operation, planet, 2), plate,
        'sculpt-footprint is-affected')
      + this.pathMarkup(preview.rangeSegments(operation, planet, 1), plate,
        'sculpt-footprint is-nominal')
      + this.pathMarkup(preview.crestSegments(operation), plate, 'sculpt-crest')
      + `${markers}</g>`;
  }

  operationMarkup(operation, index, plate, options = {}) {
    const preview = window.AtlasSculptPreview;
    const radius = this.currentPlanetRadiusKm();
    if (!preview || !radius) return '';
    if (preview.isRange(operation)) {
      return this.rangeMarkup(operation, index, plate, options);
    }
    const kind = preview.operationKind(operation);
    const isExactFeature = String(operation.mode || '').startsWith('footprint_');
    const nominal = isExactFeature ? '' : this.pathMarkup(
      preview.footprintSegments(operation, radius, 1), plate,
      'sculpt-footprint is-nominal');
    const affected = isExactFeature || operation.mode === 'protect' ? '' : this.pathMarkup(
      preview.footprintSegments(operation, radius, 2), plate,
      'sculpt-footprint is-affected');
    const axis = !isExactFeature && Number(operation.aspect || 1) > 1
      ? this.pathMarkup(preview.axisSegments(operation, radius), plate,
        'sculpt-axis') : '';
    const centre = window.AtlasMapGeometry.latLonToPoint(
      { left: 0, top: 0, width: plate.width, height: plate.height },
      Number(operation.lat), Number(operation.lon));
    const label = options.prospective || operation.mode === 'protect'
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
      + `<circle class="sculpt-marker" cx="${centre.x.toFixed(2)}" `
      + `cy="${centre.y.toFixed(2)}" r="7"></circle>`
      + `<text class="sculpt-marker-label" x="${centre.x.toFixed(2)}" `
      + `y="${centre.y.toFixed(2)}">${label}</text></g>`;
  }

  /** The numbers the gesture is stating, written next to the pointer. */
  gestureReadoutMarkup(plate) {
    if (!this.gesture || !this.pointerCoordinate) return '';
    const text = this.gestureNarration().split(' — ')[0];
    if (!text) return '';
    const point = window.AtlasMapGeometry.latLonToPoint(
      { left: 0, top: 0, width: plate.width, height: plate.height },
      this.pointerCoordinate.lat, this.pointerCoordinate.lon);
    const x = Math.min(Math.max(14, point.x + 14), plate.width - 14);
    const y = Math.min(Math.max(16, point.y - 14), plate.height - 8);
    const escaped = text.replace(/&/g, '&amp;').replace(/</g, '&lt;');
    return `<text class="sculpt-gesture-readout" x="${x.toFixed(2)}" `
      + `y="${y.toFixed(2)}">${escaped}</text>`;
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
    return `<g class="feature-selection-marker" aria-label="Selected feature">`
      + `<circle cx="${point.x.toFixed(2)}" cy="${point.y.toFixed(2)}" r="12"></circle>`
      + `<path d="M ${(point.x - 18).toFixed(2)} ${point.y.toFixed(2)} H ${(point.x + 18).toFixed(2)} `
      + `M ${point.x.toFixed(2)} ${(point.y - 18).toFixed(2)} V ${(point.y + 18).toFixed(2)}"></path>`
      + `<circle class="feature-selection-core" cx="${point.x.toFixed(2)}" `
      + `cy="${point.y.toFixed(2)}" r="3"></circle></g>`;
  }

  syncPreviewOverlay() {
    const svg = document.getElementById('sculpt-map-overlay');
    const delta = document.getElementById('sculpt-delta-overlay');
    const result = document.getElementById('sculpt-result-overlay');
    const featureOverlay = document.getElementById('feature-selection-overlay');
    const img = document.getElementById('active-map-img');
    if (!svg || !delta || !result || !featureOverlay || !img
        || !window.AtlasMapGeometry) return;
    const frame = editorAppBridge().currentGeoFrame?.() || null;
    const plate = window.AtlasMapGeometry.geoRectInLayout(img, frame);
    if (!plate || !(plate.width > 0) || !(plate.height > 0)) return;
    [svg, delta, result, featureOverlay].forEach(overlay => {
      overlay.style.left = `${plate.left}px`;
      overlay.style.top = `${plate.top}px`;
      overlay.style.width = `${plate.width}px`;
      overlay.style.height = `${plate.height}px`;
    });
    svg.setAttribute('viewBox', `0 0 ${plate.width.toFixed(3)} ${plate.height.toFixed(3)}`);

    const placed = this.previewVisible
      ? (this.pendingEdits.elevation_nudges || []).map((operation, index) =>
        this.operationMarkup(operation, index, plate)).join('') : '';
    const proposed = this.prospectiveOperation();
    const prospective = proposed
      ? this.operationMarkup(proposed, -1, plate, { prospective: true })
        + this.gestureReadoutMarkup(plate) : '';
    const selectedFeature = this.featureSelectionMarkup(plate);
    const featureRaster = this.featureActionOverlay || this.selectedFeatureOverlay;
    if (featureRaster) {
      if (featureOverlay.src !== featureRaster) {
        featureOverlay.src = featureRaster;
      }
      featureOverlay.classList.remove('hidden');
    } else {
      featureOverlay.removeAttribute('src');
      featureOverlay.classList.add('hidden');
    }
    const selectedApplied = this.appliedEdits.find(operation =>
      String(operation.id) === this.selectedAppliedEditId);
    const applied = this.previewVisible ? this.appliedEdits.filter(operation =>
      operation.bucket === 'elevation_nudges' && (operation === selectedApplied
        || (operation.mode === 'protect' && operation.enabled !== false)))
      .map(operation => this.operationMarkup(operation, -1, plate, { applied: true }))
      .join('') : '';
    svg.innerHTML = placed + prospective + applied + selectedFeature;
    svg.classList.toggle(
      'hidden', !(placed || prospective || applied || selectedFeature));
    const showResult = this.previewVisible
      && this.previewMode === 'result'
      && Boolean(this.cumulativePreview?.terrain_preview)
      && (this.pendingEdits.elevation_nudges || []).length > 0;
    const showDelta = this.previewVisible
      && this.previewMode === 'current'
      && Boolean(this.cumulativePreview?.overlay)
      && (this.pendingEdits.elevation_nudges || []).length > 0;
    result.classList.toggle('hidden', !showResult);
    delta.classList.toggle('hidden', !showDelta);
  }

  refreshImmediatePreview() {
    this.syncPreviewOverlay();
    this.renderPreviewSummary();
  }

  renderPreviewSummary() {
    const panel = document.getElementById('sculpt-preview-panel');
    const summary = document.getElementById('sculpt-preview-summary');
    const statement = document.getElementById('sculpt-preview-statement');
    if (!panel || !summary || !statement) return;
    const terrainCount = (this.pendingEdits.elevation_nudges || []).length;
    const regionCount = (this.pendingEdits.region_briefs || []).length;
    const previewCount = terrainCount + regionCount;
    const prospective = Boolean(this.operationForActiveTool() && this.pointerCoordinate);
    const currentButton = document.getElementById('sculpt-preview-current');
    const resultButton = document.getElementById('sculpt-preview-result');
    const legend = panel.querySelector('.sculpt-preview-legend');
    const hasResult = Boolean(this.cumulativePreview?.terrain_preview);
    if (currentButton) currentButton.setAttribute(
      'aria-pressed', String(this.previewMode === 'current'));
    if (resultButton) {
      resultButton.disabled = !hasResult;
      resultButton.setAttribute(
        'aria-pressed', String(this.previewMode === 'result'));
    }
    if (legend) legend.classList.toggle(
      'is-terrain-result', this.previewMode === 'result' && hasResult);
    panel.classList.toggle('hidden', !previewCount && !prospective
      && this.previewStatus !== 'protection-draft');
    panel.classList.toggle('is-applying', this.previewApplying);
    statement.textContent = this.cumulativePreview?.statement
      || 'Terrain-only preview; dependent world systems update after re-simulation.';
    if (this.previewApplying) {
      summary.textContent = `Applying ${previewCount} reviewed change${previewCount === 1 ? '' : 's'}… preview retained until success.`;
      return;
    }
    if (!this.previewVisible && previewCount) {
      summary.textContent = `${previewCount} pending preview${previewCount === 1 ? '' : 's'} hidden.`;
      return;
    }
    if (this.previewStatus === 'protection-draft') {
      summary.textContent = 'Applied protection changed. Re-simulate to rebuild its edit history; terrain preview is paused.';
      return;
    }
    if (this.previewStatus === 'loading') {
      summary.textContent = `Calculating the terrain effect of ${previewCount} pending change${previewCount === 1 ? '' : 's'}…`;
      return;
    }
    if (this.previewStatus === 'error') {
      summary.textContent = 'The exact terrain preview is temporarily unavailable; brush footprints remain accurate.';
      return;
    }
    const measured = this.cumulativePreview?.summary;
    if (measured && regionCount
        && Number(this.cumulativePreview?.operation_count || 0) === 0) {
      summary.textContent = 'This description does not move terrain. Its region, lore, and map effects appear after the full rebuild.';
      return;
    }
    if (measured && Number(this.cumulativePreview?.operation_count || 0) > 0) {
      const crossings = Number(measured.sea_to_land_cells || 0)
        + Number(measured.land_to_sea_cells || 0);
      const signed = value => editorDisplayUnit(
        'length-m', value, 0, { sign: true });
      const mode = this.previewMode === 'result'
        ? 'Terrain result' : 'Exact pending change';
      summary.textContent = `${mode} · ${editorDisplayUnit('area-km2', measured.affected_area_km2, 0)} affected · `
        + `${signed(measured.minimum_change_m)} to `
        + `${signed(measured.maximum_change_m)} · `
        + `${Number(measured.raised_cells).toLocaleString()} raised / `
        + `${Number(measured.lowered_cells).toLocaleString()} lowered · `
        + `${crossings.toLocaleString()} provisional coast crossing${crossings === 1 ? '' : 's'}`;
      return;
    }
    summary.textContent = prospective
      ? this.activeTool === 'preserve'
        ? 'Preserved terrain boundary · saved elevation stays fixed through the rebuild.'
        : this.activeTool === 'protect'
        ? 'Protected terrain boundary · later brushes skip cells inside the solid line.'
        : 'Prospective footprint · solid nominal radius, dotted outer falloff.'
      : 'No pending terrain edits.';
    this.updateWorkflow();
  }

  clearCumulativePreview() {
    clearTimeout(this._previewTimer);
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
    this.selectedFeatureOverlay = null;
    this.featureActionOverlay = null;
    this.syncPreviewOverlay();
    this.scheduleCumulativePreview(0);
    if (this.selectedFeature) this.loadFeatureHighlight();
  }

  scheduleCumulativePreview(delay = 260) {
    clearTimeout(this._previewTimer);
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
    this._previewTimer = setTimeout(async () => {
      const controller = new AbortController();
      this._previewAbort = controller;
      try {
        const response = await fetch(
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
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'preview failed');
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
        if (error.name === 'AbortError' || sequence !== this._previewSequence) return;
        this.previewStatus = 'error';
        this.renderPreviewOverlays();
      } finally {
        if (sequence === this._previewSequence) this._previewAbort = null;
      }
    }, Math.max(0, Number(delay) || 0));
  }

  renderPreviewOverlays() {
    this.renderPendingList();
    this.syncPreviewOverlay();
    this.renderPreviewSummary();
    this.updateWorkflow();
  }

  setPreviewApplying(applying) {
    this.previewApplying = !!applying;
    this.renderPreviewOverlays();
  }

  async promptStoryPin(lat, lon) {
    const app = editorAppBridge();
    if (typeof app.requestTextInput !== 'function') {
      this.flashFeedback('Story-pin editor is not ready yet. Try again in a moment.');
      return;
    }
    const name = await app.requestTextInput({
      title: 'Name this story pin',
      description: `Landmark at ${lat}°, ${lon}°`,
      initial: 'The Citadel of the Sun',
      confirmLabel: 'Continue',
    });
    if (!name) return;
    const kind = await app.requestTextInput({
      title: 'Choose a landmark kind',
      description: 'Examples: fortress, ancient ruins, dungeon, holy shrine.',
      initial: 'Fortress',
      confirmLabel: 'Continue',
    });
    if (kind === null) return;
    const desc = await app.requestTextInput({
      title: 'Add story-pin lore',
      description: 'Optional public or private context for this landmark.',
      initial: 'An ancient pre-Cataclysm stronghold guarded by celestial stone sentinels.',
      confirmLabel: 'Add story pin',
      multiline: true,
    });
    if (desc === null) return;

    this.recordOperation('custom_pois', {
      name: name,
      lat: lat,
      lon: lon,
      kind: kind || 'Landmark',
      description: desc
    });
    this.flashFeedback(`Added Story Pin: "${name}"`);
  }

  /* A shape on the map with a sentence attached.

     The reading is fetched and shown before anything is saved, because the
     whole bargain here is that some of what an author writes takes effect
     and some of it is only kept. Applying it silently and leaving them to
     work out which half was which is the one outcome worth avoiding. */
  async promptRegionBrief(lat, lon) {
    const app = editorAppBridge();
    if (typeof app.requestTextInput !== 'function') {
      this.flashFeedback('The region editor is not ready yet. Try again in a moment.');
      return;
    }
    const shape = document.getElementById('editor-region-shape')?.value === 'rect'
      ? 'rect' : 'circle';
    const radiusKm = Math.max(10, Number(this.brushRadiusKm) || 250);

    const text = await app.requestTextInput({
      title: 'What is here?',
      description: `A ${shape === 'rect' ? 'square' : 'circle'} about `
        + `${Math.round(radiusKm)} km across the middle, at ${lat}°, ${lon}°.`,
      initial: '',
      confirmLabel: 'Read it',
      multiline: true,
    });
    if (!text || !String(text).trim()) return;

    const reading = await this.readRegionBrief(text);
    if (reading === null) return;
    const name = await app.requestTextInput({
      title: 'Name this region',
      description: reading.reading
        || 'Leave this blank to use what CartoVox read it as.',
      initial: reading.kind || '',
      confirmLabel: 'Add region',
    });
    if (name === null) return;

    const brief = {
      shape, lat, lon, text: String(text).trim(), name: String(name || '').trim(),
    };
    if (shape === 'circle') {
      brief.radius_km = radiusKm;
    } else {
      // A square on an equirectangular sheet is a square in degrees. Its
      // width in degrees has to grow away from the equator or a square drawn
      // at 60° north would cover half the ground a square drawn on the
      // equator does.
      const latSpan = (radiusKm * 2) / 111.0;
      const shrink = Math.max(0.08, Math.cos(lat * Math.PI / 180));
      brief.lat_span_deg = latSpan;
      brief.lon_span_deg = latSpan / shrink;
    }
    this.recordOperation('region_briefs', brief);
    this.flashFeedback(
      `Added region "${brief.name || reading.kind || 'unnamed'}" — `
      + (reading.understood?.length
        ? `${reading.understood.length} thing${reading.understood.length === 1 ? '' : 's'} CartoVox will place`
        : 'kept as written'));
  }

  /* Read by the server, not by a copy of the word list kept here: two
     vocabularies drift, and the half that drifts is the half nobody tested. */
  async readRegionBrief(text) {
    try {
      const response = await editorAppBridge().fetch('/api/region-brief/reading', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: String(text) }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.error || 'the description could not be read');
      return body;
    } catch (error) {
      this.flashFeedback(`Could not read that description: ${error.message}`);
      return null;
    }
  }

  updateEditsBadge() {
    const badge = document.getElementById('pending-edits-count');
    const terrainCount = this.pendingEdits.elevation_nudges.length;
    const removalCount = this.pendingEdits.feature_removals.length;
    const pinCount = this.pendingEdits.custom_pois.length;
    const regionCount = (this.pendingEdits.region_briefs || []).length;
    const pendingCount = terrainCount + removalCount + pinCount + regionCount;
    const appliedChanges = this.appliedChangeCount();
    const count = pendingCount + appliedChanges;
    if (badge) {
      badge.textContent = count > 0
        ? `${count} Pending Change${count === 1 ? '' : 's'}` : '';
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
      if (!count) {
        preview.textContent = 'Nothing is changed until you apply. Terrain edits then rebuild climate, rivers, biomes, settlements, routes, names, lore, and maps.';
        preview.classList.remove('has-edits');
      } else {
        const parts = [];
        if (terrainCount) parts.push(
          `${terrainCount} terrain change${terrainCount === 1 ? '' : 's'}`);
        if (removalCount) parts.push(
          `${removalCount} generated-feature change${removalCount === 1 ? '' : 's'}`);
        if (pinCount) parts.push(`${pinCount} story pin${pinCount === 1 ? '' : 's'}`);
        if (regionCount) parts.push(
          `${regionCount} described region${regionCount === 1 ? '' : 's'}`);
        if (appliedChanges) parts.push(
          `${appliedChanges} applied edit change${appliedChanges === 1 ? '' : 's'}`);
        preview.textContent = `${parts.join(' and ')} pending.`
          + (appliedChanges
            ? ' Applied-edit results require re-simulation; the selected saved footprint is shown for reference.'
            : '');
        preview.classList.add('has-edits');
      }
    }
    // What that actually costs is a question about the pipeline, so it is
    // answered by the server rather than by a sentence written here. The old
    // one said a story pin "will enter the fantasy atlas and Codex", which is
    // true and left out that applying it re-solves the whole planet first.
    this.refreshEditPlan();
    this.renderPreviewOverlays();
    this.scheduleCumulativePreview();
  }

  async refreshEditPlan() {
    const host = document.getElementById('editor-edit-plan');
    if (!host) return;
    clearTimeout(this._planTimer);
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
        ? 'Applied edits changed. Review the rebuild to inspect released areas and downstream scope.' : '';
      return;
    }
    clearTimeout(this._planTimer);
    this._planTimer = setTimeout(async () => {
      try {
        const response = await fetch('/api/edit-plan', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            edits,
            tier: (() => {
              const chosen = document.querySelector(
                'input[name="header-tier"]:checked');
              return ['sketch', 'quick', 'full'].includes(chosen?.value)
                ? chosen.value : 'full';
            })(),
            atlas: !!document.getElementById('header-atlas')?.checked,
          }),
        });
        if (!response.ok) return;
        const plan = await response.json();
        if (sequence !== this._planSequence) return;
        host.innerHTML = this.renderEditPlan(plan);
      } catch (error) {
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
        <em>Reaches ${esc(edit.needs_name || 'nothing in the pipeline')}.</em></li>`
    ).join('');
    const untouched = (plan.needs?.untouched || []).length;
    return `
      <div class="edit-plan-card cost-${esc(plan.cost.id)}">
        <div class="edit-plan-head">
          <strong>Applying this rebuilds: ${esc(plan.cost.label)}</strong>
          <span>${esc(plan.estimate?.text || '')}</span>
        </div>
        <ul class="edit-plan-list">${rows}</ul>
        ${plan.waste ? `<p class="edit-plan-waste">${esc(plan.waste.text)}</p>` : ''}
        ${untouched ? `<p class="edit-plan-safe">${untouched} earlier stage${untouched === 1 ? '' : 's'} come out identical.</p>` : ''}
        <p class="edit-plan-checkpoint">${esc(plan.checkpoint?.text || '')}</p>
        <p class="edit-plan-browse">${esc(plan.browsing || '')}</p>
      </div>`;
  }

  flashFeedback(msg) {
    const coordsHUD = document.getElementById('map-mouse-coords');
    if (coordsHUD) {
      if (this._feedbackRestoreText == null) {
        this._feedbackRestoreText = coordsHUD.textContent;
        this._feedbackRestoreBorder = coordsHUD.style.borderColor;
      }
      clearTimeout(this._feedbackTimer);
      coordsHUD.textContent = `✨ ${msg}`;
      coordsHUD.style.borderColor = 'var(--accent-gold)';
      this._feedbackTimer = setTimeout(() => {
        coordsHUD.textContent = this._feedbackRestoreText || '';
        coordsHUD.style.borderColor = this._feedbackRestoreBorder || '';
        this._feedbackTimer = null;
        this._feedbackRestoreText = null;
        this._feedbackRestoreBorder = null;
      }, 2000);
    }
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

  rebuildReviewText(review) {
    const area = value => editorDisplayUnit('area-km2', value, 0);
    const change = value => editorDisplayUnit('length-m', value, 0, { sign: true });
    const counts = review.changes;
    const lines = [
      `Saved world · ${counts.added} added, ${counts.changed} changed, ${counts.removed} removed edits.`,
    ];
    if (review.terrain.measured) {
      const value = review.terrain.summary;
      lines.push(`Measured sculpt change: ${area(value.affected_area_km2)} (${value.affected_cells} cells), ${change(value.minimum_change_m)} to ${change(value.maximum_change_m)}. ${value.sea_to_land_cells + value.land_to_sea_cells} provisional coast crossings.`);
    }
    lines.push(review.terrain.note);
    lines.push(`Saved elevation preserved: ${area(review.preserved.area_km2)} (${review.preserved.cells} cells). Released by this batch: ${area(review.released.area_km2)} (${review.released.cells} cells).`);
    if (review.sculpt_only.cells) lines.push(`Sculpt-only protection: ${area(review.sculpt_only.area_km2)}. This blocks later brushes, not erosion.`);
    const local = review.local_regeneration;
    if (local) {
      const footprint = local.requested_footprint || {};
      const bounds = footprint.bounds;
      const boundary = bounds
        ? `Bounds ${bounds.south.toFixed(1)}° to ${bounds.north.toFixed(1)}° latitude and ${bounds.west.toFixed(1)}° to ${bounds.east.toFixed(1)}° longitude${bounds.crosses_antimeridian ? ', crossing the date line' : ''}.`
        : 'One or more changed edits have no recoverable saved-grid geometry.';
      const dependency = local.dependency_boundary || {};
      lines.push(`Selective rebuild boundary: ${area(footprint.area_km2 || 0)} (${footprint.cells || 0} saved cells). ${boundary} Dependency edge: ${dependency.earliest_stage_name || 'derived outputs'}${(dependency.systems || []).length ? ` through ${(dependency.systems || []).length} dependent systems` : ''}; full-world rebuild required. Boundary evidence ${local.review_id} remains below for blockers, protection overlap, provenance and download.`);
    }
    lines.push(review.scope, review.plan.estimate.text, review.recovery);
    return lines.join('\n\n');
  }

  renderLocalRegenerationReview(local) {
    const details = document.createElement('details');
    details.className = 'local-regeneration-review';
    const summary = document.createElement('summary');
    summary.textContent = local.execution?.selective_available
      ? 'Local rebuild boundary · ready'
      : 'Local rebuild boundary · full-world rebuild required';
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
    addText(details, 'local-regeneration-footprint', bounds
      ? `Authored footprint · ${area} across ${(footprint.cells || 0).toLocaleString()} saved cells · ${bounds.south.toFixed(1)}° to ${bounds.north.toFixed(1)}° latitude · ${bounds.west.toFixed(1)}° to ${bounds.east.toFixed(1)}° longitude${bounds.crosses_antimeridian ? ' across the date line' : ''}.`
      : `Authored footprint · ${area}. Some changed edits have no recoverable saved-grid geometry.`);
    addText(details, 'local-regeneration-note', footprint.statement || '');

    const dependency = local.dependency_boundary || {};
    const dependencyDetails = document.createElement('details');
    const dependencySummary = document.createElement('summary');
    dependencySummary.textContent = `Affected systems · ${(dependency.systems || []).length}`;
    dependencyDetails.appendChild(dependencySummary);
    addText(dependencyDetails, 'local-regeneration-note',
      dependency.statement || '');
    const systems = document.createElement('ol');
    systems.className = 'local-regeneration-systems';
    for (const system of dependency.systems || []) {
      const item = document.createElement('li');
      const name = document.createElement('strong'); name.textContent = system.name;
      const kind = document.createElement('span'); kind.textContent = system.kind || '';
      item.append(name, kind); systems.appendChild(item);
    }
    dependencyDetails.appendChild(systems); details.appendChild(dependencyDetails);

    const blockers = document.createElement('details');
    const blockerTitle = document.createElement('summary');
    blockerTitle.textContent = `What still blocks a safe local solve · ${(local.execution?.blockers || []).length}`;
    blockers.appendChild(blockerTitle);
    const blockerList = document.createElement('ul');
    for (const blocker of local.execution?.blockers || []) {
      const item = document.createElement('li');
      const name = document.createElement('strong'); name.textContent = blocker.title;
      const detail = document.createElement('span'); detail.textContent = blocker.detail;
      item.append(name, detail); blockerList.appendChild(item);
    }
    blockers.appendChild(blockerList); details.appendChild(blockers);

    const protection = local.protections || {};
    addText(details, 'local-regeneration-protection',
      `Protected elevation overlaps ${(protection.terrain?.overlap_cells || 0).toLocaleString()} changed-footprint cells. ${protection.statement || ''}`);
    const provenance = addText(details, 'local-regeneration-provenance',
      `Evidence ${local.review_id} · ${local.provenance?.algorithm || 'boundary contract'}.`);
    provenance.title = `Edit SHA-256 ${local.provenance?.edit_digest_sha256 || 'unavailable'}`;

    const download = document.createElement('button');
    download.type = 'button'; download.className = 'btn btn-ghost btn-sm';
    download.textContent = 'Download boundary evidence';
    download.dataset.tip = 'Save the exact footprint, dependency list, protection overlap, blockers, saved-world provenance and edit digest as JSON.';
    download.addEventListener('click', () => {
      const url = URL.createObjectURL(new Blob([
        JSON.stringify(local, null, 2)], { type: 'application/json' }));
      const link = document.createElement('a'); link.href = url;
      link.download = `${local.review_id || 'local-regeneration-boundary'}.json`;
      link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    details.appendChild(download);
    return details;
  }

  async applyAndResimulate() {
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
    const seed = appState.activeSeed;
    const preset = appState.activePreset;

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
    const nEdits = pendingCount + appliedChanges;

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
    this._reviewInFlight = true;
    if (applyButton) applyButton.disabled = true;
    clearTimeout(this._planTimer);
    this._planSequence = (this._planSequence || 0) + 1;
    if (host) host.textContent = 'Reviewing the current saved world and edit batch… No rebuild has started.';
    const reviewController = new AbortController();
    const reviewTimeout = setTimeout(() => reviewController.abort(), 30000);
    try {
      const response = await fetch(`/api/worlds/${worldId}/sculpt-review`, {
        signal: reviewController.signal,
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(submission),
      });
      const review = await response.json();
      if (!response.ok) throw new Error(review.error || 'Rebuild review failed');
      if (!stillCurrent()) throw new Error('The world or edits changed during review. Review again.');
      const description = `${this.rebuildReviewText(review)}\n\nA new restore point will be recorded before downstream outputs are replaced, so the current committed world remains recoverable.`;
      if (host) {
        host.replaceChildren();
        const summary = document.createElement('p');
        summary.className = 'sculpt-rebuild-review';
        summary.textContent = description;
        host.appendChild(summary);
        if (review.local_regeneration) {
          host.appendChild(this.renderLocalRegenerationReview(
            review.local_regeneration));
        }
      }
      if (!await app.requestConfirmation?.({
        eyebrow: 'Rebuild review', title: 'Review and re-simulate this world?',
        description, confirmLabel: 'Apply and re-simulate',
      })) return;
      if (!stillCurrent()) throw new Error('The world or edits changed after review. Review again.');
    } catch (error) {
      const detail = error.name === 'AbortError'
        ? 'The review timed out. Try reviewing again.' : error.message;
      if (host && this.currentWorldId === worldId) host.textContent = `Review unavailable: ${detail} No rebuild started.`;
      app.notify?.('error', 'Rebuild review needs attention', detail);
      return;
    } finally {
      clearTimeout(reviewTimeout);
      this._reviewInFlight = false;
      if (applyButton) applyButton.disabled = this.appliedChangeCount()
        + Object.values(this.pendingEdits).reduce((sum, rows) => sum + rows.length, 0) === 0;
    }
    appState.isGenerating = true;
    this.setPreviewApplying(true);

    if (modal) modal.classList.remove('hidden');
    if (progressBar) {
      progressBar.style.width = '0%';
      progressBar.classList.add('working');
      progressBar.classList.remove('failed');
    }
    if (stepText) stepText.textContent = 'Cascading your edits through the whole world…';
    if (subtitle) {
      subtitle.textContent = `${worldId} · seed ${seed} · ${preset} · ` +
        `${nEdits} author edit${nEdits === 1 ? '' : 's'}`;
    }
    if (clock) clock.textContent = 'elapsed 0s';
    if (logTerminal) logTerminal.innerHTML = '';
    document.getElementById('btn-cancel-generation')?.classList.add('hidden');

    try {
      const res = await fetch(`/api/worlds/${worldId}/resimulate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          seed: seed,
          preset: preset,
          active_revision: submission.active_revision,
          override_strategy: submission.override_strategy,
          overrides: submission.overrides
        })
      });
      if (!res.ok) throw new Error((await res.json()).error || 're-simulation request failed');

      // One poller serves both pipelines: it reports the phase the server
      // declares, ticks a clock between phases, and streams only new log lines.
      app.pollGenerationLogs(worldId, {
        doneText: 'Re-simulation complete — every layer rebuilt from your edits.',
        onComplete: () => {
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
            window.mapEditor.updateEditsBadge();
            window.mapEditor.loadAppliedEdits();
          }
        },
        onFailure: () => window.mapEditor?.setPreviewApplying(false),
        onCancel: () => window.mapEditor?.setPreviewApplying(false),
      });
    } catch (err) {
      console.error('Re-simulation failed:', err);
      appState.isGenerating = false;
      this.setPreviewApplying(false);
      if (stepText) stepText.textContent = `Could not start re-simulation: ${err.message}`;
      if (progressBar) {
        progressBar.classList.remove('working');
        progressBar.classList.add('failed');
      }
    }
  }
}

// Instantiate on load
window.mapEditor = null;
document.addEventListener('DOMContentLoaded', () => {
  window.mapEditor = new MapEditor();
});
