/* Per-editor controls actions for the blank canvas. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasControls = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function controlsModule() {
    'use strict';
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    const { fieldSummary } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-paint.js') : globalThis.AtlasWorldCanvasPaint;
    const {
      CANVAS_SIZES, COVER_TOOL_IDS, LAND_LEVEL, MAX_LAND_SHARE, MIN_LAND_SHARE, PAINT_TOOLS,
      RAIL_GROUPS, RELIEF_STEP, RELIEF_TOOLS, SEA_LEVEL, TOOLS, TOOL_IDS,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;
    const {
      canvasToGeo, radiusFromSlider, sliderFromRadius,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
    const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    // `count` things, one or many, in the reader's language.
    const counted = (count, one, many) => (count === 1 ? t(one) : t(many, { count }));
    /* What the brush bar's Overwrite box does for each brush that has one. */
    const OVERWRITE_TIPS = Object.freeze({
      land: 'Replace the ground instead of building on it: the brush sets it to lowland, higher ground included. One step, one Undo.',
      water: 'Replace the ground instead of building on it: the brush sets it to open sea, deep water included. One step, one Undo.',
      islands: 'Replace the ground instead of building on it: the islets stand alone, and old coast under the brush goes under the sea. One step, one Undo.',
    });
    function create(environment) {
      const { actions, node, state } = environment;


      function syncDesk() {
        const control = name => node('world-canvas-' + name);
        const show = (id, text) => {
          const target = node(id);
          if (target && target.textContent !== text) target.textContent = text;
        };
        control('land-pan')?.setAttribute?.('aria-pressed', String(state.tool === 'pan'));
        const steps = state.activeOutline?.points?.length || 0;
        const editing = state.tool === 'outline' && steps > 0;
        const points = node('wc-points');
        if (points) points.hidden = !editing;
        control('strip-land')?.classList?.toggle('wc-outlining', editing);
        if (control('finish-outline')) control('finish-outline').disabled = steps < 3;
        if (control('finish-river')) {
          control('finish-river').hidden = !state.activeRiver;
          control('finish-river').disabled = !(state.activeRiver?.points.length > 1);
        }
        const label = key => t(TOOLS[key]?.label || 'Pan');
        show('wc-tool', label(state.tool));
        const effect = state.tool === 'raise' || state.tool === 'lower'
          ? 'Δh ' + (state.tool === 'raise' ? '+' : '−') + decimalText((RELIEF_STEP * state.strength).toFixed(4))
          : state.tool === 'biome' ? t('Fixed biome')
          : TOOLS[state.tool]?.cover ? t('Guide') : '';
        show('wc-effect', effect);
        const flags = [state.overwrite?.[state.tool] && t('Overwrite'),
          state.mirror && state.mirror !== 'off' && t('Mirror'), state.wrapEdges && t('Wrap east-west')];
        show('wc-flags', flags.filter(Boolean).join(' · '));
        for (const [name, key, stack] of [['undo','Undo', state.history], ['redo','Redo', state.future]]) {
          const tool = stack.at(-1)?.tool;
          show('world-canvas-' + name, tool ? t(key) + ' · ' + label(tool) : t(key));
        }
        const preview = node('coast-detect-panel');
        if (state.group === 'reference' || !state.trace) state.dismissedPreview = false;
        preview?.classList?.toggle('wc-preview-hidden', Boolean(state.dismissedPreview || state.traceHidden));
        const locked = Boolean(state.trace && state.traceLocked);
        for (const key of ['trace-file', 'trace-opacity']) {
          if (control(key)) control(key).disabled = locked;
        }
        for (const [key, pressed] of [['lock-reference', locked], ['show-reference', !state.traceHidden]]) {
          const btn = control(key);
          if (btn) {
            btn.disabled = !state.trace;
            btn.setAttribute?.('aria-pressed', String(Boolean(state.trace && pressed)));
          }
        }
      }

      function syncControls() {
        actions.scheduleGeography();
        const zoomLabel = node('world-canvas-zoom-label');
        if (zoomLabel) zoomLabel.textContent = `${Math.round(state.view.zoom * 100)}%`;
        const riversSelect = node('world-canvas-rivers-mode');
        if (riversSelect) riversSelect.value = actions.riversMode();
        const sourceKind = node('world-canvas-source-kind');
        const sourceRegime = node('world-canvas-source-regime');
        const sourceActive = state.tool === 'source';
        if (sourceKind) {
          sourceKind.hidden = !sourceActive;
          sourceKind.value = state.sourceKind || 'spring';
        }
        if (sourceRegime) {
          sourceRegime.hidden = !sourceActive;
          sourceRegime.value = state.sourceRegime || 'perennial';
        }
        const sourceCount = node('world-canvas-source-count');
        if (sourceCount) {
          const n = state.riverSources?.length || 0;
          sourceCount.textContent = n ? String(n) : '';
          sourceCount.hidden = !n;
        }
        for (const tool of [...TOOL_IDS, 'pan']) {
          const button = node(`world-canvas-tool-${tool}`);
          if (!button) continue;
          button.classList?.toggle('active', state.tool === tool);
          button.setAttribute?.('aria-pressed', String(state.tool === tool));
        }
        for (const group of RAIL_GROUPS) {
          const active = state.group === group;
          const rail = node(`world-canvas-rail-${group}`);
          rail?.classList?.toggle('is-active', active);
          rail?.setAttribute?.('aria-pressed', String(active));
          node(`world-canvas-strip-${group}`)?.classList?.toggle('is-active', active);
        }
        const brushed = PAINT_TOOLS.includes(state.tool) || COVER_TOOL_IDS.includes(state.tool)
          || state.tool === 'islands' || state.tool === 'range';
        // The options bar under the strip speaks for the tool in hand: a
        // brush's settings, or the tool's own line on how it is used (its
        // tooltip, which ui-hints keeps as data-tip once it drops the title).
        node('world-canvas-options')?.classList?.toggle('has-brush', brushed);
        const note = node('world-canvas-options-note');
        if (note) {
          const button = node(`world-canvas-tool-${state.tool}`);
          let line = brushed ? '' : (button?.getAttribute?.('data-tip')
            || button?.getAttribute?.('title') || '');
          if (state.tool === 'source') {
            const current = state.activeSource
              || (state.selected?.kind === 'source' ? state.riverSources?.[state.selected.index] : null);
            const summary = current?.trace
              ? globalThis.AtlasRiverSourceTrace?.consequencesText?.(current.trace) : '';
            if (summary) line = summary;
          }
          if (note.textContent !== line) note.textContent = line;
          note.hidden = !line;
        }
        const brush = node('world-canvas-brush');
        if (brush) {
          brush.classList?.toggle('is-active', brushed);
          brush.classList?.toggle('is-relief', RELIEF_TOOLS.includes(state.tool));
          // Islands fray their coasts with the same Rough edge as the brushes.
          // Flatten levels to one height and keeps its edge smooth; its Level
          // takes the rough edge's place on the bar.
          brush.classList?.toggle('is-paint', (PAINT_TOOLS.includes(state.tool) && state.tool !== 'flatten')
            || state.tool === 'islands');
          brush.classList?.toggle('is-flatten', state.tool === 'flatten');
          brush.classList?.toggle('is-overwrite', Boolean(OVERWRITE_TIPS[state.tool]));
        }
        syncShapeOptions();
        const level = node('world-canvas-flatten-level');
        if (level) {
          const wanted = state.flattenFromStart ? 'start' : state.flattenLevel.toFixed(2);
          if (level.value !== wanted) level.value = wanted;
        }
        const bake = node('world-canvas-bake-ranges');
        if (bake) bake.disabled = !state.ranges.length;
        const radiusLabel = node('world-canvas-radius-label');
        if (radiusLabel) radiusLabel.textContent = Math.round(state.radius) + ' px';
        const radius = node('world-canvas-radius');
        if (radius) {
          // Leave the thumb exactly where the hand put it as long as it still
          // means this radius: several positions round to the same small
          // brush, and snapping to the canonical one mid-drag is a stutter.
          const wanted = String(sliderFromRadius(state.radius, state.height));
          if (radius.value !== wanted
              && radiusFromSlider(radius.value, state.height) !== state.radius) {
            radius.value = wanted;
          }
          // The slider's own value is a position on a ratio scale, so it is
          // not the number to read out. The radius is.
          radius.setAttribute?.('aria-valuetext', `${Math.round(state.radius)} px`);
        }
        syncDesk();
        const undoButton = node('world-canvas-undo');
        if (undoButton) undoButton.disabled = !state.history.length;
        const redoButton = node('world-canvas-redo');
        if (redoButton) redoButton.disabled = !state.future.length;
        const shown = state.field ? fieldSummary(actions.shownField()) : { land_share: 0 };
        // In Sculpt finer the canvas is the patch, but Use this drawing folds
        // it back and takes the whole world: a patch of interior read "Leave
        // some ocean first" and refused a world a sixth land.
        const hd = state.hd;
        const summary = hd && Number.isFinite(hd.outsideLand) && hd.parent?.width
          ? { land_share: (hd.outsideLand + shown.land_share * hd.w * hd.h)
              / (hd.parent.width * hd.parent.height) }
          : shown;
        const usable = summary.land_share >= MIN_LAND_SHARE
          && summary.land_share <= MAX_LAND_SHARE;
        const apply = node('world-canvas-apply');
        if (apply) {
          apply.disabled = !usable;
          const label = usable
            ? t('Use this land ({percent}% land)', { percent: decimalText((summary.land_share * 100).toFixed(1)) })
            : summary.land_share < MIN_LAND_SHARE
              ? t('Raise some land first') : t('Leave some ocean first');
          // Focus can refresh controls between pointerdown and pointerup.
          // Replacing the pressed text node cancels the click in WebKit.
          if (apply.textContent !== label) apply.textContent = label;
        }
        const download = node('world-canvas-download');
        if (download) download.disabled = !state.field;
        if (state.notice && Date.now() > state.notice.until) state.notice = null;
        const hdButton = node('world-canvas-hd');
        if (hdButton) {
          hdButton.setAttribute?.('aria-pressed', String(Boolean(state.hd)));
          hdButton.textContent = state.hd ? t('Fold back') : t('Sculpt finer');
          hdButton.classList?.toggle('active', Boolean(state.hd));
        }
        const banner = node('world-canvas-hd-banner');
        if (banner) banner.hidden = !state.hd;
        const bannerText = node('world-canvas-hd-text');
        if (bannerText && state.hd) {
          bannerText.textContent = t('{factor}× · {cellsWide} × {cellsHigh} cells of the world, now {width} × {height}. Sculpt as normal; fold back when done.', {
            factor: state.hd.factor, cellsWide: state.hd.w, cellsHigh: state.hd.h, width: state.width, height: state.height });
        }
        const status = node('world-canvas-status');
        if (status && state.notice) {
          status.textContent = t(state.notice.text);
        } else if (status) {
          status.textContent = [
            t('{percent}% of the picture is land', { percent: decimalText((summary.land_share * 100).toFixed(1)) }),
            counted(state.strokes, '1 stroke', '{count} strokes'),
            state.rivers.length ? counted(state.rivers.length, '1 river', '{count} rivers') : null,
            state.labels.length ? counted(state.labels.length, '1 label', '{count} labels') : null,
            state.realms.length ? counted(state.realms.length, '1 realm', '{count} realms') : null,
            state.cities.length ? counted(state.cities.length, '1 city', '{count} cities') : null,
            `${state.width}×${state.height}`,
          ].filter(Boolean).join(' · ');
        }
        const hint = node('world-canvas-hint');
        if (hint) {
          const paused = state.activeOutline ? ['outline', 'Outline'] : state.activeRiver ? ['river', 'River']
            : state.activeRange ? ['range', 'Range'] : state.activeRealm ? ['realm border', 'Realm border']
              : state.activeRoad ? ['road', 'Road'] : state.activeRegion ? ['region', 'Region'] : null;
          const editing = actions.editableSelection();
          hint.textContent = editing
            ? t('{count} points · Delete removes it', { count: editing.row.points.length })
            : state.tool === 'pan'
            ? (paused
              ? t('{shape} paused · Esc discards', { shape: t(paused[1]) })
              : '')
            : PAINT_TOOLS.includes(state.tool) || COVER_TOOL_IDS.includes(state.tool) || state.tool === 'islands' || state.tool === 'range'
              ? t(TOOLS[state.tool].hint || '[ ] brush size')
              : t(TOOLS[state.tool].hint || '');
        }
        const sizeSelect = node('world-canvas-size');
        if (sizeSelect) {
          const key = state.hd ? `${state.hd.parent.width}x${state.hd.parent.height}` : `${state.width}x${state.height}`;
          if (CANVAS_SIZES[key] && sizeSelect.value !== key) sizeSelect.value = key;
          sizeSelect.disabled = Boolean(state.hd);
        }
        const readout = node('world-canvas-readout');
        if (readout) {
          if (state.pointer && state.field) {
            const [lon, lat] = state.hd
              ? canvasToGeo(state.pointer[0] / state.hd.factor + state.hd.x0,
                state.pointer[1] / state.hd.factor + state.hd.y0,
                state.hd.parent.width, state.hd.parent.height)
              : canvasToGeo(state.pointer[0], state.pointer[1], state.width, state.height);
            const h = actions.sampleHeight(state.pointer[0], state.pointer[1]);
            const kind = h < SEA_LEVEL - 0.12 ? 'deep sea' : h < SEA_LEVEL ? 'shelf'
              : h < LAND_LEVEL + 0.04 ? 'lowland' : h < LAND_LEVEL + 0.16 ? 'hills'
              : h < LAND_LEVEL + 0.3 ? 'mountains' : 'high peaks';
            readout.textContent = `${decimalText(Math.abs(lat).toFixed(1))}°${lat < 0 ? 'S' : 'N'} ${decimalText(Math.abs(lon).toFixed(1))}°${lon < 0 ? 'W' : 'E'} · ${kind} · h\u00a0${decimalText(unsignedZero(h.toFixed(2)))}`;
          } else {
            readout.textContent = '';
          }
        }
        const grid = node('world-canvas-grid');
        if (grid) grid.checked = state.showGrid;
      }


      /* ---- HD region ------------------------------------------------------ */

      function notice(text, ms = 7000) {
        state.notice = { text, until: Date.now() + ms };
        actions.requestDraw();
      }


      /** The height Flatten levels to, on the readout's h scale, or
          'start' for the height where each stroke begins. A height picked
          off the drawing that is none of the named levels gets its own
          entry in the list, so the list always says what Flatten will do. */
      function setFlattenLevel(value) {
        if (value === 'start') {
          state.flattenFromStart = true;
          syncControls();
          return;
        }
        const number = Number(value);
        if (!Number.isFinite(number)) return;
        state.flattenLevel = Math.round(Math.min(1, Math.max(0, number)) * 100) / 100;
        state.flattenFromStart = false;
        const level = node('world-canvas-flatten-level');
        const wanted = state.flattenLevel.toFixed(2);
        const options = [...(level?.options || [])];
        if (level && !options.some(option => option.value === wanted)) {
          let picked = options.find(option => option.dataset?.picked);
          if (!picked && globalThis.document?.createElement) {
            picked = globalThis.document.createElement('option');
            picked.dataset.picked = 'true';
            level.insertBefore(picked, options.find(option => option.value === 'start') || null);
          }
          if (picked) {
            picked.value = wanted;
            picked.textContent = t('Picked: h {height}', { height: wanted });
          }
        }
        syncControls();
      }


      /* The shape boxes: the brush bar's Overwrite for Land, Water and
         Islands, with the tool's own tooltip, and the Outline tool's Exact
         shape and Overwrite in the options bar beside its line. */
      function syncShapeOptions() {
        const tip = OVERWRITE_TIPS[state.tool];
        const box = node('world-canvas-overwrite');
        if (box && tip) box.checked = Boolean(state.overwrite?.[state.tool]);
        const field = node('world-canvas-overwrite-field');
        if (field && tip) {
          // ui-hints reads the tooltip from data-tip once it drops the title.
          const text = t(tip);
          if (field.getAttribute?.('data-tip') !== text) {
            field.title = text;
            field.setAttribute?.('data-tip', text);
          }
        }
        const outline = state.tool === 'outline';
        node('world-canvas-options')?.classList?.toggle('has-shape-options', outline);
        const group = node('world-canvas-outline-options');
        if (group) group.hidden = !outline;
        const exact = node('world-canvas-outline-exact');
        if (exact) exact.checked = Boolean(state.exactOutline);
        const overwrite = node('world-canvas-outline-overwrite');
        if (overwrite) overwrite.checked = Boolean(state.overwrite?.outline);
      }


      function syncOutlineControls() {
        const count = state.outlines.length + (state.activeOutline ? 1 : 0);
        const fillLand = node('world-canvas-fill-land');
        const fillWater = node('world-canvas-fill-water');
        const clearButton = node('world-canvas-outline-clear');
        const badge = node('world-canvas-outline-count');
        if (fillLand) fillLand.disabled = count === 0;
        if (fillWater) fillWater.disabled = count === 0;
        if (clearButton) clearButton.disabled = count === 0;
        if (badge) {
          badge.textContent = count ? String(count) : '';
          badge.hidden = count === 0;
        }
        const traceClear = node('world-canvas-trace-clear');
        if (traceClear) {
          // Tracing always starts on a fresh canvas beside the drawing it set aside.
          traceClear.disabled = state.traceLocked || !state.trace || !state.drawingBeforeTrace;
          traceClear.title = t('Remove the trace image and return to your previous drawing');
          traceClear.setAttribute('data-tip', traceClear.title);
        }
        const regionBadge = node('world-canvas-region-count');
        if (regionBadge) {
          regionBadge.textContent = state.regions.length ? String(state.regions.length) : '';
          regionBadge.hidden = state.regions.length === 0;
        }
        const rangeBadge = node('world-canvas-range-count');
        if (rangeBadge) {
          rangeBadge.textContent = state.ranges.length ? String(state.ranges.length) : '';
          rangeBadge.hidden = state.ranges.length === 0;
        }
        const regionCover = node('world-canvas-region-cover');
        if (regionCover && regionCover.value !== state.regionCover) regionCover.value = state.regionCover;
      }
      return { syncControls, notice, setFlattenLevel, syncOutlineControls };
    }
    return { create };
}));
