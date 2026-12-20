/* Per-editor lifecycle actions for the blank canvas. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasLifecycle = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function lifecycleModule() {
    'use strict';
    const { BRUSH_SLIDER_STEPS, RAIL_GROUPS, TOOL_IDS } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;
    const { clamp01, radiusFromSlider } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    function create(environment) {
      const { actions, cancel, doc, listen, node, removeListeners, session, state, win } = environment;


      /* ---- lifecycle ----------------------------------------------------- */

      function open() {
        const modal = node('world-canvas');
        if (!modal) return false;
        init();
        const hadLocal = actions.restoreDraft();
        actions.ensureField();
        modal.classList.remove('hidden');
        state.open = true;
        state.drag = null;
        state.selected = null;
        actions.closeLabelEditor();
        actions.rebuildSurface();
        const seedInput = node('world-canvas-seed');
        if (seedInput && state.starterSeed !== null) {
          seedInput.value = String(state.starterSeed);
        }
        actions.setTool(state.tool);
        // Lay the strip, the options bar and the foot out for this tool
        // first: fitted before them, the drawing was sized to a stage that
        // the next frame made shorter, and its southern edge fell off it.
        actions.syncControls();
        actions.fit();
        node('world-canvas-stage')?.focus?.();
        actions.recoverDrawing?.(hadLocal);
        return true;
      }


      function hideCanvas() {
        retryAction = null;
        const warning = node('wc-recovery');
        if (warning) warning.hidden = true;
        node('world-canvas')?.classList.add('hidden');
        state.open = false;
        state.drag = null;
        state.pointer = null;
        actions.closeLabelEditor();
        return true;
      }

      let closing = false, retryAction = null;
      function close(reason) {
        if (closing) return false;
        if (!actions.needsWrite) {
          if (state.field) actions.saveDraft();
          return hideCanvas();
        }
        if (actions.hasPendingLabelEdits()) {
          actions.notice(t('Save or cancel the open name before closing CartoVox.'));
          return false;
        }
        if (!actions.needsWrite()) return hideCanvas();
        retryAction = reason === 'apply' ? actions.apply : close;
        return saveAndClose();
      }

      async function saveAndClose() {
        closing = true;
        const desk = node('world-canvas');
        desk.setAttribute('inert', '');
        try {
          if (await actions.flushBeforeClose()) return hideCanvas();
          if (!actions.hasPendingLabelEdits()) node('wc-recovery').hidden = false;
          return false;
        } finally {
          desk.removeAttribute('inert');
          closing = false;
          if (state.open) node('world-canvas-retry')?.focus?.();
        }
      }

      function init() {
        if (session.initialized) return true;
        const modal = node('world-canvas');
        const stage = node('world-canvas-stage');
        if (!modal || !stage) return false;
        session.initialized = true;
        removeListeners.push(actions.listenForHistoryClears());
        listen(stage, 'pointerdown', actions.onPointerDown);
        listen(stage, 'pointermove', actions.onPointerMove);
        listen(stage, 'pointerup', actions.onPointerUp);
        listen(stage, 'pointercancel', actions.onPointerUp);
        listen(stage, 'pointerleave', actions.onPointerLeave);
        listen(stage, 'wheel', actions.onWheel, { passive: false });
        listen(stage, 'dblclick', actions.onDoubleClick);
        listen(stage, 'contextmenu', event => event.preventDefault?.());
        const minimap = node('world-canvas-minimap');
        listen(minimap, 'pointerdown', actions.onMinimapPointerDown);
        listen(minimap, 'pointermove', actions.onMinimapPointerMove);
        listen(minimap, 'pointerup', actions.onMinimapPointerUp);
        listen(minimap, 'pointercancel', actions.onMinimapPointerUp);
        listen(minimap, 'wheel', event => event.stopPropagation?.());
        listen(minimap, 'dblclick', event => event.stopPropagation?.());
        listen(doc, 'keydown', actions.onKeyDown);
        listen(doc, 'keyup', actions.onKeyUp);
        // A window that loses focus never hears its held keys come up.
        listen(win, 'blur', () => {
          if (!state.altHeld && !state.spaceHeld) return;
          state.altHeld = false;
          state.spaceHeld = false;
          actions.requestDraw();
        });
        listen(node('world-canvas-close'), 'click', close);
        listen(node('world-canvas-zoom-in'), 'click', () => actions.setZoom(1.25));
        listen(node('world-canvas-zoom-out'), 'click', () => actions.setZoom(1 / 1.25));
        listen(node('world-canvas-zoom-fit'), 'click', actions.fit);
        listen(node('world-canvas-hd'), 'click', actions.toggleHd);
        listen(node('world-canvas-hd-leave'), 'click', actions.leaveHd);
        listen(node('world-canvas-undo'), 'click', actions.undo);
        listen(node('world-canvas-redo'), 'click', actions.redo);
        listen(node('world-canvas-clear'), 'click', () => {
          const counted = (count, one, many) => (count === 1 ? t(one) : t(many, { count }));
          const kept = [
            state.strokes ? counted(state.strokes, '1 stroke', '{count} strokes') : '',
            state.rivers.length ? counted(state.rivers.length, '1 river', '{count} rivers') : '',
            state.ranges.length ? counted(state.ranges.length, '1 range', '{count} ranges') : '',
            state.labels.length ? counted(state.labels.length, '1 label', '{count} labels') : '',
            state.realms.length ? counted(state.realms.length, '1 realm', '{count} realms') : '',
            state.cities.length ? counted(state.cities.length, '1 city', '{count} cities') : '',
            state.regions.length ? counted(state.regions.length, '1 cover region', '{count} cover regions') : '',
          ].filter(Boolean);
          actions.confirmThen({
            eyebrow: 'Draw your world',
            title: 'Return the whole canvas to open ocean?',
            description: kept.length ? t('{things} go. Undo brings the drawing back.', { things: kept.join(', ') })
              : t('Everything drawn goes. Undo brings the drawing back.'),
            confirmLabel: 'Clear the canvas',
          }, async () => {
            if (actions.saveDrawingCopy && !await actions.saveDrawingCopy('Before clearing canvas')) return;
            actions.clear();
          });
        });
        listen(node('world-canvas-apply'), 'click', actions.apply);
        listen(node('world-canvas-download'), 'click', actions.download);
        listen(node('world-canvas-export-close'), 'click', () => {
          const message = node('world-canvas-export-message');
          if (message) message.hidden = true;
          node('world-canvas-download')?.focus?.();
        });
        listen(node('world-canvas-save-png'), 'click', () => {
          node('world-canvas-save-format').value = 'png';
          actions.download();
        });
        listen(node('world-canvas-starter'), 'click', () => {
          const raw = String(node('world-canvas-seed')?.value ?? '').trim();
          actions.scatterContinents(/^-?\d+$/.test(raw) ? Number(raw) : null);
        });
        listen(node('world-canvas-open'), 'click', () => {
          if (actions.openDrawingLibrary) actions.openDrawingLibrary();
          else node('world-canvas-file')?.click?.();
        });
        listen(node('world-canvas-check'), 'click', () => actions.toggleGeography());
        listen(node('world-canvas-checks'), 'click', event => {
          const show = event.target?.closest?.('[data-geo-show]');
          if (show) actions.showGeographyNote(show.dataset.geoShow);
          if (event.target?.closest?.('[data-geo-close]')) actions.toggleGeography(false);
        });
        listen(node('world-canvas-file'), 'change', (event) => {
          const file = event.target?.files?.[0];
          actions.openDrawingFile(file);
          if (event.target) event.target.value = '';
        });
        for (const tool of [...TOOL_IDS, 'pan']) {
          listen(node(`world-canvas-tool-${tool}`), 'click', () => actions.setTool(tool));
        }
        listen(node('world-canvas-biome'), 'change', event => {
          const index = Number(event.target?.value);
          if (Number.isInteger(index) && index >= 5 && index <= 30) state.biomeId = index;
        });
        for (const group of RAIL_GROUPS) {
          listen(node(`world-canvas-rail-${group}`), 'click', () => actions.setGroup(group));
        }
        const command = (name, handler) => listen(node('world-canvas-' + name), 'click', handler);
        command('retry', () => {
          if (retryAction) return retryAction();
          return actions.flushDraft();
        });
        command('copy', async () => {
          if (await actions.saveDrawingCopy()) {
            retryAction = null;
            node('wc-recovery').hidden = true;
          }
        });
        command('stay', () => {
          retryAction = null;
          node('wc-recovery').hidden = true;
          node('world-canvas-stage').focus();
        });
        command('land-pan', () => {
          actions.setTool('pan');
          state.group = 'land';
          actions.requestDraw();
        });
        command('finish-river', () => actions.finishRiver());
        command('finish-outline', () => actions.finishOutline());
        command('cancel-outline', () => { actions.cancelOutline(); actions.scheduleDraft(); });
        command('undo-point', () => {
          const points = state.activeOutline?.points;
          if (points?.length) points.pop();
          if (!points?.length) actions.cancelOutline();
          actions.scheduleDraft(); actions.requestDraw();
        });
        command('brush-toggle', () => {
          const toggle = node('world-canvas-brush-toggle');
          toggle.setAttribute('aria-expanded', String(toggle.getAttribute('aria-expanded') !== 'true'));
          actions.followStage();
        });
        for (const key of ['return', 'return-world', 'return-annotate']) command(key, () => {
          state.dismissedPreview = true;
          actions.setTool(state.lastDrawingTool || 'land');
        });
        command('show-reference', () => {
          state.traceHidden = !state.traceHidden;
          actions.scheduleDraft(); actions.requestDraw();
        });
        command('lock-reference', () => {
          state.traceLocked = !state.traceLocked;
          actions.scheduleDraft(); actions.requestDraw();
        });
        listen(node('world-canvas-close-head'), 'click', close);
        listen(node('world-canvas-fill-land'), 'click', () => actions.applyOutlines('land'));
        listen(node('world-canvas-fill-water'), 'click', () => actions.applyOutlines('water'));
        listen(node('world-canvas-outline-clear'), 'click', () => {
          const count = state.outlines.length + (state.activeOutline ? 1 : 0);
          if (!count) return;
          actions.confirmThen({
            eyebrow: 'Draw your world',
            title: count === 1 ? t('Discard 1 outline?') : t('Discard {count} outlines?', { count }),
            description: 'The outlines go without filling anything. Undo brings them back.',
            confirmLabel: 'Discard outlines',
          }, actions.clearOutlines);
        });
        listen(node('world-canvas-roughen'), 'click', actions.roughen);
        listen(node('world-canvas-weather'), 'click', actions.weather);
        listen(node('world-canvas-size'), 'change', event => actions.resizeCanvas(event.target?.value));
        listen(node('world-canvas-rivers-mode'), 'change', event => {
          state.riversMode = event.target?.value === 'generated'
            ? 'generated' : 'author';
          // The valleys are part of the surface, so the answer changes what
          // is on the canvas, not only what is sent: redraw it all and let
          // the author see the ground they are actually exporting.
          actions.rebuildSurface(null);
          actions.requestDraw();
          actions.scheduleDraft();
          actions.syncControls();
        });
        listen(node('world-canvas-source-kind'), 'change', event => {
          state.sourceKind = event.target?.value || 'spring';
          const sel = state.selected?.kind === 'source' ? state.riverSources?.[state.selected.index] : null;
          if (sel) {
            sel.kind = state.sourceKind;
            sel.radius_km = sel.kind === 'spring' ? 0 : (sel.radius_km || 160);
            actions.traceCanvasSource?.(sel);
            actions.scheduleDraft();
          }
          actions.syncControls();
          actions.requestDraw();
        });
        listen(node('world-canvas-source-regime'), 'change', event => {
          state.sourceRegime = event.target?.value || 'perennial';
          const sel = state.selected?.kind === 'source' ? state.riverSources?.[state.selected.index] : null;
          if (sel) {
            sel.regime = state.sourceRegime;
            actions.traceCanvasSource?.(sel);
            actions.scheduleDraft();
          }
          actions.syncControls();
          actions.requestDraw();
        });
        listen(node('world-canvas-trace-file'), 'change', event => {
          const file = event.target?.files?.[0];
          if (file) actions.openTraceFile(file);
          if (event.target) event.target.value = '';
        });
        listen(node('world-canvas-trace-opacity'), 'input', event => {
          state.traceOpacity = clamp01(Number(event.target?.value) || 0);
          actions.requestDraw();
        });
        listen(node('world-canvas-trace-clear'), 'click', () => actions.confirmThen({
          eyebrow: 'Draw your world',
          title: 'Remove the reference picture?',
          description: 'Your traced drawing will be kept in Drawings & drafts, and your previous drawing will return.',
          confirmLabel: 'Remove picture',
        }, actions.removeTrace));
        // A picture dropped on the canvas becomes the reference to trace over.
        listen(node('world-canvas-stage'), 'dragover', event => {
          if ([...(event.dataTransfer?.types || [])].includes('Files')) event.preventDefault?.();
        });
        listen(node('world-canvas-stage'), 'drop', event => {
          const file = event.dataTransfer?.files?.[0];
          if (!file || !String(file.type || '').startsWith('image/')) return;
          event.preventDefault?.();
          actions.openTraceFile(file);
        });
        listen(node('world-canvas-label-editor'), 'submit', (event) => {
          event.preventDefault?.();
          actions.saveLabel();
        });
        listen(node('world-canvas-label-save'), 'click', actions.saveLabel);
        listen(node('world-canvas-label-cancel'), 'click', () => {
          actions.closeLabelEditor();
          actions.requestDraw();
        });
        listen(node('world-canvas-label-delete'), 'click', () => {
          if (state.labelEditor?.index === undefined) return;
          const kind = state.labelEditor.kind || 'label';
          const rows = kind === 'city' ? state.cities : kind === 'realm' ? state.realms
            : kind === 'road' ? state.roads : state.labels;
          const row = rows[state.labelEditor.index];
          const name = row?.text || row?.name || '';
          const titles = name
            ? { city: 'Delete this city “{name}”?', realm: 'Delete this realm “{name}”?', road: 'Delete this road “{name}”?' }
            : { city: 'Delete this city?', realm: 'Delete this realm?', road: 'Delete this road?' };
          actions.confirmThen({
            eyebrow: 'Draw your world',
            title: t(titles[kind] || (name ? 'Delete this label “{name}”?' : 'Delete this label?'), { name }),
            description: 'Undo brings it back.',
            confirmLabel: 'Delete',
          }, () => {
            if (state.labelEditor?.index === undefined) return;
            state.selected = { kind, index: state.labelEditor.index };
            actions.deleteSelected();
          });
        });
        const radiusSlider = node('world-canvas-radius');
        if (radiusSlider) {
          // The mapping lives here, so the element carries the position range
          // rather than a radius range that would have to be kept in step.
          radiusSlider.min = '0';
          radiusSlider.max = String(BRUSH_SLIDER_STEPS);
          radiusSlider.step = '1';
        }
        listen(radiusSlider, 'input', event => actions.setRadius(
          radiusFromSlider(event.target.value, state.height)));
        listen(node('world-canvas-strength'), 'input', (event) => {
          state.strength = clamp01(Number(event.target.value) || 0.05);
          actions.syncControls();
          actions.reshapeSelectedRange();
        });
        listen(node('world-canvas-region-cover'), 'change', (event) => {
          actions.setRegionCover(event.target?.value);
        });
        listen(node('world-canvas-hardness'), 'input', (event) => {
          state.hardness = clamp01(Number(event.target.value) || 0);
        });
        listen(node('world-canvas-rough'), 'input', (event) => {
          state.rough = clamp01(Number(event.target.value) || 0);
          actions.requestDraw();
        });
        listen(node('world-canvas-affect'), 'change', (event) => {
          const value = event.target?.value;
          state.affect = ['land', 'water'].includes(value) ? value : 'all';
          actions.requestDraw();
        });
        listen(node('world-canvas-flatten-level'), 'change', (event) => {
          actions.setFlattenLevel(event.target?.value);
        });
        listen(node('world-canvas-mirror'), 'change', (event) => {
          const value = event.target?.value;
          state.mirror = ['x', 'y', 'xy'].includes(value) ? value : 'off';
          actions.requestDraw();
        });
        listen(node('world-canvas-keep-coast'), 'change', (event) => {
          state.keepCoast = Boolean(event.target?.checked);
        });
        // Overwrite belongs to the tool in hand; the Outline tool has its own
        // box beside Exact shape. Both are kept with the drawing.
        listen(node('world-canvas-overwrite'), 'change', (event) => {
          if (!['land', 'water', 'islands'].includes(state.tool)) return;
          state.overwrite = { ...state.overwrite, [state.tool]: Boolean(event.target?.checked) };
          actions.scheduleDraft();
        });
        listen(node('world-canvas-outline-overwrite'), 'change', (event) => {
          state.overwrite = { ...state.overwrite, outline: Boolean(event.target?.checked) };
          actions.scheduleDraft();
        });
        listen(node('world-canvas-outline-exact'), 'change', (event) => {
          state.exactOutline = Boolean(event.target?.checked);
          actions.scheduleDraft();
        });
        listen(node('world-canvas-wrap'), 'change', (event) => {
          state.wrapEdges = Boolean(event.target?.checked);
          actions.requestDraw();
        });
        listen(node('world-canvas-bake-ranges'), 'click', actions.bakeRanges);
        listen(node('world-canvas-grid'), 'change', (event) => {
          state.showGrid = Boolean(event.target.checked);
          actions.requestDraw();
        });
        listen(win, 'resize', () => { if (state.open) actions.requestDraw(); });
        // The bars above the stage, and the stage itself: when one changes
        // size the stage may have moved, and the drawing follows it half way.
        const Observer = win?.ResizeObserver;
        if (typeof Observer === 'function') {
          const observer = new Observer(() => actions.followStage());
          for (const target of [stage, node('world-canvas-options'), modal.querySelector?.('.wc-strip')]) {
            if (target) observer.observe(target);
          }
          removeListeners.push(() => observer.disconnect());
        }
        return true;
      }


      function dispose() {
        actions.cancelHistoryRestore?.();
        session.traceLoadId += 1;
        session.coastline?.dispose();
        removeListeners.splice(0).forEach(remove => remove());
        if (state.draftTimer) cancel(state.draftTimer);
        state.draftTimer = null;
        state.open = false;
        session.initialized = false;
      }
      return { open, close, init, dispose };
    }
    return { create };
}));
