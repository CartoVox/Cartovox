/* CartoVox saved-map drawing density, preload, and honesty ownership. */
(function attachAtlasMapDetail(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapDetail = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function mapDetailModule() {
    'use strict';
    function create(context = {}) {
      const doc = context.document || {};
      const body = context.body || doc.body || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const storage = context.storage;
      const interactionState = context.interactionState;
      const density = context.mapDensity;
      const workspace = context.mapWorkspace;
      const units = context.units;
      const ImageConstructor = context.Image;
      const setTimeoutFn = context.setTimeout || setTimeout;
      const clearTimeoutFn = context.clearTimeout || clearTimeout;
      const bestDrawingKeyPrefix = context.bestDrawingKeyPrefix
        || 'cartovox.bestMapDrawing.';
      let initialized = false;
      let baseImageWaitCleanup = null;
      let drawingPauses = 0;
      // When the map first moved since the tiles were last asked for, and
      // at which zoom (scheduleAuto).
      let autoSince = 0, autoZoom = null, movedAt = 0;
      const PAN_REFRESH_MS = 450;
      // A zoom waits this long for the gesture to rest before its tiles
      // are asked for (180 ms before Dec 2026: the tiles asked for while
      // the zoom moves are a quarter of a Retina screen's, map-tiles.js
      // QUICK_DPR, so a passing level costs little).
      const ZOOM_REST_MS = 80;
      // The screen's own level is asked for once the map has not moved
      // for this long (map-tiles.js refineWanted).
      const REFINE_REST_MS = 250;
      const tiles = context.mapTiles?.create?.({
        ...context, selection, originalScale, setStatus, hideStatusSoon,
        updateResolutionBadge, updateDrawingActions,
      });

      const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function setMapFiltering(filtering) {
        const image = elements.activeMapImg;
        if (!image) return;
        image.classList.toggle('is-filtering', Boolean(filtering));
        if (filtering) image.setAttribute('aria-busy', 'true');
        else image.removeAttribute('aria-busy');
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        elements.mapDetailSelect?.addEventListener?.(
          'change', handleDetailSelection);
        const toggle = node('map-resolution-toggle');
        elements.mapResolutionBadge?.addEventListener?.(
          'click', handleBadgeClick);
        toggle?.addEventListener?.('click', handleExplanationToggle);
        node('map-download-key')?.addEventListener?.('change', handleKeyToggle);
        doc.addEventListener?.('cartovox:map-turned', scheduleAuto);
        doc.addEventListener?.('cartovox:town-plans', handleTownPlans);
        setExplanationExpanded(false);
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        elements.mapDetailSelect?.removeEventListener?.(
          'change', handleDetailSelection);
        const toggle = node('map-resolution-toggle');
        elements.mapResolutionBadge?.removeEventListener?.(
          'click', handleBadgeClick);
        toggle?.removeEventListener?.('click', handleExplanationToggle);
        node('map-download-key')?.removeEventListener?.('change', handleKeyToggle);
        doc.removeEventListener?.('cartovox:map-turned', scheduleAuto);
        doc.removeEventListener?.('cartovox:town-plans', handleTownPlans);
        tiles?.dispose();
        cancel();
        if (state.mapDetailStatusTimer) {
          clearTimeoutFn(state.mapDetailStatusTimer);
          state.mapDetailStatusTimer = null;
        }
      }

      function handleDetailSelection(event) {
        const view = context.currentMapView?.();
        if (!view) return;
        state.mapDetailSelections[detailKey(view)] = event.target.value;
        state.mapDetailFailedUrl = null;
        request(view, { force: true });
      }

      /* A town plan came on screen or went: the honesty line says so. */
      function handleTownPlans() {
        updateResolutionBadge();
      }

      function setExplanationExpanded(expanded) {
        const toggle = node('map-resolution-toggle');
        const explanation = elements.mapResolutionExplanation;
        if (!toggle || !explanation) return;
        toggle.setAttribute('aria-expanded', String(expanded));
        toggle.textContent = expanded ? t('Hide explanation') : t('What this means');
        explanation.hidden = !expanded;
        elements.mapResolutionBadge?.classList?.toggle(
          'is-expanded', expanded);
      }

      function handleBadgeClick(event) {
        event.preventDefault();
      }

      function handleExplanationToggle(event) {
        event.preventDefault();
        event.stopPropagation();
        const toggle = node('map-resolution-toggle');
        setExplanationExpanded(toggle?.getAttribute('aria-expanded') !== 'true');
      }

      function detailKey(view) {
        return `${state.activeWorldId || 'preview'}:${view?.id || 'none'}${view?.key_mode ? ':key' : ''}`;
      }

      function bestPreferenceKey(worldId = state.activeWorldId) {
        return worldId ? `${bestDrawingKeyPrefix}${worldId}` : null;
      }

      /* Settings › Performance, "Map detail when a map opens": the
         author's default for a map that has none of its own. A world the
         author asked to see at its best still opens at 4x. */
      function defaultDetail() {
        if (bestPreferred()) return '4';
        const choice = globalThis.atlasAppSettings?.get?.()?.workspace?.mapDetail;
        return choice === 'original' ? 'original' : choice === 'sharpest' ? '4' : 'auto';
      }

      function bestPreferred(worldId = state.activeWorldId) {
        const key = bestPreferenceKey(worldId);
        if (!key) return false;
        try {
          return storage?.getItem?.(key) === '4';
        } catch (_error) {
          return false;
        }
      }

      function saveBestPreference(enabled, worldId = state.activeWorldId) {
        const key = bestPreferenceKey(worldId);
        if (!key) return;
        try {
          if (enabled) storage?.setItem?.(key, '4');
          else storage?.removeItem?.(key);
        } catch (_error) {
          // Private browsing can reject persistence; session state still works.
        }
      }

      /* Two kinds of denser drawing: a data map redrawn at a multiple of the
         saved simulation grid, and a saved sheet (a figure, the globes, a
         derived style) drawn again at a multiple of its own size. */
      const DENSITY_MODES = new Set(['saved_field_rerender', 'sheet_redraw']);
      /* Screen pixels a cell from which the tiles add relief finer than a
         cell (world/relief_detail.py: its coarsest octave, a cell,
         shows past 2 pixels). */
      const DETAIL_CELL_PX = 4;

      function capability(view) {
        const resolution = view?.resolution;
        return resolution?.selector && DENSITY_MODES.has(resolution?.mode)
          ? resolution : null;
      }

      function selection(view) {
        const key = detailKey(view);
        if (!state.mapDetailSelections[key]) {
          const mapCapability = capability(view);
          // A sheet opens as the world saved it; drawing it denser takes a
          // few seconds, so that is asked for, not assumed. A sheet drawn
          // as viewport tiles (the winds and currents) is drawn for the
          // screen at once, as cheaply as the sheet.
          const tiledSheet = view?.resolution?.tiles
            && mapCapability?.mode !== 'saved_field_rerender';
          state.mapDetailSelections[key] = tiledSheet ? 'auto'
            : !mapCapability ? 'original'
            // A map style's sheet narrower than the screen's own pixels (a
            // 1,440 sheet on a Retina laptop or a 2560 screen) is drawn for
            // the screen, never stretched over it.
            : styleOutgrown(view, mapCapability) ? 'auto'
            : mapCapability.default_selection
              || defaultDetail();
        }
        return state.mapDetailSelections[key];
      }

      /* Whether a map style's saved sheet is narrower than the map's width in
         the screen's device pixels (by more than a rounding's worth). */
      function styleOutgrown(view, mapCapability) {
        if (mapCapability?.mode !== 'sheet_redraw' || !String(view?.id || '').startsWith('style_')) return false;
        const natural = Number(view?.resolution?.source_dimensions?.width) || 0;
        const screen = (node('map-viewport')?.clientWidth || 0) * (context.devicePixelRatio?.() || 1);
        return natural > 0 && screen > natural * 1.02;
      }

      function originalScale(view) {
        const scale = Number(view?.resolution?.current_scale);
        return Number.isInteger(scale) && scale > 0 ? scale : 1;
      }

      function activeDrawingDimensions(view) {
        const image = elements.activeMapImg;
        const imageSource = image?.getAttribute?.('src');
        const expectedSource = state.activeWorldId
          ? state.mapDetailActiveUrl
          : (body.dataset?.worldState === 'preview'
            ? state.activeWorldData?.thumbnail : null);
        const sourceMatches = Boolean(
          image?.naturalWidth && image?.naturalHeight
          && expectedSource && imageSource === expectedSource);
        if (sourceMatches) {
          return { width: image.naturalWidth, height: image.naturalHeight };
        }
        return view?.resolution?.source_dimensions || null;
      }

      /* Screen pixels a saved cell is drawn at on the tiles shown: past the
         tiles' finest level the same tiles are only zoomed, so the cell is
         measured at the zoom on screen, not at the drawing's. */
      function drawnCellPixels(drawn) {
        return drawn.cellPixels * (drawn.zoom > 0 ? (state.mapZoom || 1) / drawn.zoom : 1);
      }

      function updateResolutionBadge(view = context.currentMapView?.()) {
        const summary = elements.mapResolutionSummary;
        const explanation = elements.mapResolutionExplanation;
        if (!summary || !explanation) return;
        if (!state.activeWorldId) {
          const preview = activeDrawingDimensions(null);
          summary.textContent = preview
            ? t('{width} × {height} preview drawing · simulation not committed', { width: preview.width, height: preview.height })
            : t('Drawing resolution unavailable · no simulation open');
          explanation.textContent = preview
            ? t('Preview only; generate the world before treating it as simulation resolution.')
            : t('Open a saved world to compare drawing and simulation resolution.');
          return;
        }
        const resolution = view?.resolution || {};
        const drawing = activeDrawingDimensions(view);
        const simulation = resolution.simulation_dimensions
          || (resolution.honesty?.simulation ? {
            width: resolution.honesty.simulation.columns,
            height: resolution.honesty.simulation.rows,
          } : null);
        summary.textContent = density?.honestySummary?.({
          drawingWidth: drawing?.width,
          drawingHeight: drawing?.height,
          simulationWidth: simulation?.width,
          simulationHeight: simulation?.height,
          kmPerCell: resolution.km_per_cell
            ?? resolution.honesty?.simulation?.km_per_cell,
          distancePerCell: units?.convert?.(
            'distance-km',
            resolution.km_per_cell
              ?? resolution.honesty?.simulation?.km_per_cell),
          distanceUnit: units?.unit?.('distance-km'),
          vector: resolution.mode === 'vector',
        }) || t('Drawing and simulation resolution unavailable');
        const drawn = view && state.mapViewportDrawing?.view === view.id
          ? state.mapViewportDrawing : null;
        if (drawn) {
          // Past a couple of pixels a cell, the honest measure is how far
          // the saved grid is magnified, not how wide the tiles are.
          // Class edges drawn smooth between cells are said so on the line.
          // That clause replaces the drawn width so the line stays one line.
          // Past the tiles' finest level the same tiles are only zoomed, so
          // the cell is measured at the zoom on screen, not at the drawing's.
          const cellPixels = drawnCellPixels(drawn);
          // Sharpen as I zoom (map-sharpen.js) has laid finer ground over
          // the view: the line names where it came from instead.
          const sharpened = state.mapSharpened;
          const values = { pixels: Math.round(cellPixels), scale: sharpened?.scale };
          const scale = cellPixels >= 2 && sharpened
            ? t(sharpened.source === 'continent' ? 'One cell = {pixels} px, continent map ground'
              : sharpened.source === 'region' ? 'One cell = {pixels} px, region map ground'
                : 'One cell = {pixels} px, sharpened {scale}×', values)
            : cellPixels >= 2 && state.mapSharpening
              ? t('One cell = {pixels} px, sharpening…', values)
            // From a few pixels a cell the tiles draw relief finer than a
            // cell (world/relief_detail.py), and the line says so.
            : cellPixels >= DETAIL_CELL_PX
              ? t(drawn.classEdges ? 'One cell = {pixels} px, relief detail added, edges smoothed'
                : 'One cell = {pixels} px, relief detail added', values)
            : cellPixels >= 2
              ? t(drawn.classEdges ? 'One cell = {pixels} px, magnified, edges smoothed'
                : 'One cell = {pixels} px, magnified', values)
              // Drawn at the screen's own pixels, the sheet's width is no
              // longer news: the line says it was drawn for the screen.
              : t('Redrawn for your screen');
          // A town plan on screen is designed, not simulated, and the line
          // says so in place of the grid's size. Tiles Sharpen as I zoom or
          // Auto could not draw after their tries are said so in its place:
          // the view stays as sharp as what came, not silently coarse.
          summary.textContent = lostDetail()
            ? `${scale} · ${lostDetail()}`
            : state.mapTownPlansShown > 0
            ? `${scale} · ${t('town plans generated, not simulated')}`
            : `${scale} · `
              + t('{width} × {height} simulation', { width: simulation?.width, height: simulation?.height });
        } else if (view && (state.mapSharpened || state.mapSharpening)) {
          // A saved sheet Sharpen as I zoom lays finer ground over (the
          // Settlement view) says so, as a tiled map's line does.
          // A style's sheet is drawn again, not re-simulated.
          const scale = state.mapSharpened?.source === 'style' ? t('Redrawn for your screen')
            : state.mapSharpened
              ? t('Sharpened {scale}×', { scale: state.mapSharpened.scale }) : t('Sharpening…');
          summary.textContent = `${scale} · ${lostDetail()
            || t('{width} × {height} simulation', { width: simulation?.width, height: simulation?.height })}`;
        } else if (view && lostDetail()) {
          summary.textContent = `${t('{width} × {height} simulation', { width: simulation?.width, height: simulation?.height })} · ${lostDetail()}`;
        }
        explanation.textContent = sayNotice(resolution.honesty?.notice)
          || t('This product does not claim detail below the saved simulation grid.');
        sayDetailOnDemand();
        if (drawn) {
          explanation.textContent += ' ' + t('Auto redraws the visible terrain for your screen; coastlines and rivers are vector ink. Whole-map downloads use the selected saved sheet. For new terrain, use detail preview or a refined working map.');
          if (state.mapSharpened) {
            explanation.textContent += ' ' + t('Sharpen as I zoom lays finer ground over the view: a generated continent or region map’s own where one holds it, otherwise re-simulated from the saved cells like a detail preview. The saved world is unchanged.');
          }
          if (drawnCellPixels(drawn) >= DETAIL_CELL_PX) {
            explanation.textContent += ' ' + t('Zoomed in, ridges, valleys and sea-floor features finer than a cell are drawn for appearance, within the saved heights and depths round each point.');
          }
          if (drawn.classEdges) {
            explanation.textContent += ' ' + t('Class edges are drawn smooth between cell centres for appearance; every cell keeps its saved class, and readings use the saved cells.');
          }
          if (state.mapTownPlansShown > 0) {
            explanation.textContent += ' ' + t('Town plans are generated, not simulated terrain: their streets and buildings are designed on the world’s site at their true size.');
          }
        } else if (view && state.mapSharpened?.source === 'style') {
          explanation.textContent += ' ' + t('Zoomed in, the style is drawn again over the view at your screen’s pixels from the saved cells, with the names lettered over it. The saved world is unchanged.');
        } else if (view && state.mapSharpened) {
          explanation.textContent += ' ' + t('Sharpen as I zoom lays finer ground over the view: a generated continent or region map’s own where one holds it, otherwise re-simulated from the saved cells like a detail preview. The saved world is unchanged.');
        }
        sayDetailOnDemand();
      }

      /* The resolution line is no longer drawn on the map (map-dock.css):
         what it says, and why, is the tooltip of the readout at the map's
         bottom left (scale and coordinates), there for whoever asks. */
      function sayDetailOnDemand() {
        const readout = node('world-readout-line');
        const summary = elements.mapResolutionSummary?.textContent?.trim() || '';
        const explanation = elements.mapResolutionExplanation?.textContent?.trim() || '';
        const said = [summary, explanation].filter(Boolean).join('\n');
        // ui-hints takes the title into its own tooltip and removes it, so
        // the last words given are remembered here rather than read back.
        if (!readout || readout.cartovoxDetailSaid === said) return;
        readout.cartovoxDetailSaid = said;
        readout.setAttribute?.('title', said);
      }

      /* The clause for ground that could not be drawn: part of the view
         Sharpen as I zoom (map-sharpen.js) or Auto's tiles (map-tiles.js)
         asked the server for twice and did not get. */
      function lostDetail() {
        return state.mapSharpenLost > 0 || state.mapTilesLost
          ? t('part of the view could not be sharpened') : '';
      }

      /* The server's notice is English (world/map_catalog.py): a sheet's
         is its general sentence and then its own note, so each sentence is
         said from the catalogue, and one it does not hold stays as sent. */
      function sayNotice(notice) {
        if (!notice) return '';
        return String(notice).split(/(?<=\.)\s+(?=[A-Z])/).map(sentence => t(sentence)).join(' ');
      }

      function unavailableCopy(view) {
        if (view?.source_issue) return t('{issue} The saved picture remains available; redraw is disabled.', { issue: view.source_issue });
        if (view?.resolution?.note) return sayNotice(view.resolution.note);
        const reasons = {
          dynamic_view_not_yet_supported: 'This filterable view is currently available only at its original drawing density.',
          composite_sheet: 'This composite sheet is available only at its authored resolution.',
          illustrated_product: 'This illustrated plate is painted at its authored size. For a larger illustrated sheet, render one in Render Studio.',
          alternate_projection: 'This alternate projection is available only at its rendered resolution.',
          cartographic_style_not_yet_supported: 'This cartographic style is currently available only at its original drawing density.',
          imported_product_not_rerenderable: 'This imported product cannot be redrawn from saved simulation fields.',
          seasonal_fields_saved_coarse: 'The seasonal fields are saved at half the grid, so a denser drawing would be coarser than this sheet. It is available at its original size.',
          traced_rivers_not_saved: 'This sheet draws its major rivers from the channel network the simulation traced, which the saved world does not keep. It is available at its original size.',
          authored_picture: 'This is the picture you imported; it has only the pixels it came with.',
          required_saved_fields_missing: 'This world did not save what this sheet is drawn from. It is available at its original size.',
          static_product_not_rerenderable: 'This saved sheet is available only at its original resolution.',
          not_rerenderable: 'This saved product is available only at its original resolution.',
        };
        return t(reasons[view?.resolution?.reason]
          || 'This saved product is available only at its original resolution.');
      }

      function setStatus(message = '', kind = '') {
        if (!elements.mapDetailStatus) return;
        if (state.mapDetailStatusTimer) {
          clearTimeoutFn(state.mapDetailStatusTimer);
          state.mapDetailStatusTimer = null;
        }
        elements.mapDetailStatus.textContent = message;
        elements.mapDetailStatus.classList.toggle('hidden', !message);
        elements.mapDetailStatus.classList.toggle('is-error', kind === 'error');
      }

      function hideStatusSoon() {
        if (!elements.mapDetailStatus) return;
        if (state.mapDetailStatusTimer) {
          clearTimeoutFn(state.mapDetailStatusTimer);
        }
        state.mapDetailStatusTimer = setTimeoutFn(() => {
          state.mapDetailStatusTimer = null;
          if (!state.mapDetailPending) setStatus('');
        }, 1600);
      }

      function cancel(clearStatus = true) {
        baseImageWaitCleanup?.();
        state.mapDetailRequestToken += 1;
        state.mapDetailPending = false;
        state.mapDetailPendingUrl = null;
        tiles?.clear();
        if (state.mapDetailDebounceTimer) {
          clearTimeoutFn(state.mapDetailDebounceTimer);
          state.mapDetailDebounceTimer = null;
        }
        setMapFiltering(false);
        if (clearStatus) setStatus('');
      }

      function pause() {
        const pausedWorld = state.activeWorldId;
        drawingPauses += 1;
        cancel();
        let released = false;
        return () => {
          if (released) return;
          released = true;
          drawingPauses -= 1;
          if (!drawingPauses && initialized && state.activeWorldId === pausedWorld) request();
        };
      }

      function updateControl(view) {
        const select = elements.mapDetailSelect;
        if (!select) return;
        const mapCapability = capability(view);
        // A view drawn as tiles can always be drawn for the screen.
        const tiled = Boolean(view?.resolution?.tiles);
        const supported = new Set(
          density?.normaliseScales?.(
            mapCapability?.supported_scales || []) || []);
        for (const option of select.options) {
          if (option.value === 'original') option.disabled = false;
          else if (option.value === 'auto') option.disabled = !mapCapability && !tiled;
          else {
            option.disabled = !mapCapability
              || !supported.has(Number(option.value));
          }
        }
        select.value = selection(view);
        interactionState?.setDisabled?.(
          select, !mapCapability && !tiled, unavailableCopy(view));
        if (elements.mapDetailControl) {
          const hint = view?.resolution?.tiles?.terrain
            ? t('Auto sharpens the visible map for your screen. Original and 2x–4x choose a whole-map drawing. Detail preview adds new terrain explicitly.')
            : tiled
              ? t('Auto draws the visible map for your screen at every zoom. Original shows the saved drawing.')
              : !mapCapability
                ? unavailableCopy(view)
                : mapCapability.mode === 'sheet_redraw'
                  ? t('2x to 4x redraw this sheet from the saved world')
                  : t('Drawing density; filters stay as they are');
          /* Written once and only when it changes: ui-hints moves a title
             into data-tip, and writing two titles in a row on every sync
             flipped the tip back and forth about 45 times a second. */
          const control = elements.mapDetailControl;
          if (control.getAttribute?.('data-tip') !== hint && control.title !== hint) control.title = hint;
        }
        if (!state.mapDetailPending && !mapCapability && !tiled) setStatus('');
      }

      function target(view) {
        const viewport = node('map-viewport');
        return workspace?.detailTarget?.({
          viewId: view?.id,
          capability: capability(view),
          originalUrl: context.mapViewUrl?.(view),
          originalScale: originalScale(view),
          selection: selection(view),
          viewportWidth: viewport?.clientWidth,
          mapZoom: state.mapZoom,
          devicePixelRatio: context.devicePixelRatio?.() || 1,
          currentScale: state.mapDetailActiveScale,
          variant: context.dynamicMapFilter?.(view)?.variant || null,
        });
      }

      function finishSwap(view, drawingTarget, token) {
        if (token !== state.mapDetailRequestToken
            || state.activeLayer !== view.id
            || state.activeWorldId !== view._mapDetailWorldId) return;
        state.mapDetailActiveScale = drawingTarget.scale;
        state.mapDetailActiveUrl = drawingTarget.url;
        state.mapDetailPending = false;
        state.mapDetailPendingUrl = null;
        setMapFiltering(false);
        updateDrawingActions(view, drawingTarget);
        updateResolutionBadge(view);
        if (!drawingTarget.preserveStatus) {
          setStatus(drawingTarget.original
            ? t('Original drawing ready')
            : t('{scale}x drawing ready', { scale: drawingTarget.scale }));
          hideStatusSoon();
        }
      }

      function swapToPreloadedSource(view, drawingTarget, token) {
        const image = elements.activeMapImg;
        if (!image || token !== state.mapDetailRequestToken
            || state.activeLayer !== view.id
            || state.activeWorldId !== view._mapDetailWorldId) return;
        if (image.getAttribute('src') === drawingTarget.url) {
          finishSwap(view, drawingTarget, token);
          return;
        }
        // Let the current raster settle before replacing its source. A ready
        // detail preload can otherwise abort the original map's download.
        if ('complete' in image && !image.complete) {
          const baseSource = image.getAttribute('src');
          baseImageWaitCleanup?.();
          const cleanup = () => {
            image.removeEventListener('load', resume);
            image.removeEventListener('error', resume);
            if (baseImageWaitCleanup === cleanup) baseImageWaitCleanup = null;
          };
          const resume = () => {
            cleanup();
            if (image.getAttribute('src') === baseSource) {
              swapToPreloadedSource(view, drawingTarget, token);
            }
          };
          baseImageWaitCleanup = cleanup;
          image.addEventListener('load', resume, { once: true });
          image.addEventListener('error', resume, { once: true });
          return;
        }
        image.addEventListener('load', () => {
          if (image.getAttribute('src') === drawingTarget.url) {
            finishSwap(view, drawingTarget, token);
          }
        }, { once: true });
        image.src = drawingTarget.url;
      }

      function fallbackToOriginal(view, token) {
        const original = {
          url: context.mapViewUrl?.(view),
          scale: originalScale(view),
          original: true,
          preserveStatus: true,
        };
        if (elements.activeMapImg?.getAttribute?.('src') === original.url) return;
        const preload = new ImageConstructor();
        preload.onload = () => swapToPreloadedSource(view, original, token);
        preload.src = original.url;
      }

      function request(view = context.currentMapView?.(), options = {}) {
        if (drawingPauses) return;
        if (!view || state.activeLayer !== view.id || !state.activeWorldId) return;
        const currentView = context.currentMapView?.();
        if (currentView && Boolean(currentView.key_mode) !== Boolean(view.key_mode)) return;
        updateControl(view);
        if (!options.skipTiles && tiles?.eligible(view)) {
          if (state.mapDetailPendingUrl) cancel(false);
          const ownerWorld = state.activeWorldId;
          const ownerToken = state.mapDetailRequestToken;
          const stillCurrent = () => state.activeWorldId === ownerWorld
            && state.activeLayer === view.id && state.mapDetailRequestToken === ownerToken
            && Boolean(context.currentMapView?.()?.key_mode) === Boolean(view.key_mode);
          tiles.render(view).then(handled => {
            if (!stillCurrent()) return;
            if (handled === true && tiles.refineWanted?.()) {
              // Drawn for fewer device pixels while it moved: the screen's
              // own level once it rests. A move first cancels this
              // (scheduleAuto shares the timer).
              if (state.mapDetailDebounceTimer) clearTimeoutFn(state.mapDetailDebounceTimer);
              state.mapDetailDebounceTimer = setTimeoutFn(() => {
                state.mapDetailDebounceTimer = null;
                if (!stillCurrent()) return;
                tiles.settle?.();
                request(view, options);
              }, Math.max(0, movedAt + REFINE_REST_MS - Date.now()));
              return;
            }
            // Opened while the page was still laying the map out, the tiles
            // found no map to cover and the unsharpened map stayed until the
            // author zoomed or panned. Wait for the layout (up to 5 s) first.
            if (handled === 'unplaced' && state.activeLayer === view.id) {
              const since = options.unplacedSince ?? Date.now();
              if (Date.now() - since < 5000) {
                setTimeoutFn(() => { if (stillCurrent()) request(view, { ...options, unplacedSince: since }); }, 50);
                return;
              }
            }
            if (!handled || handled === 'unplaced') {
              if (state.activeLayer === view.id) request(view, { ...options, skipTiles: true });
            }
          }).catch(() => {
            if (stillCurrent()) request(view, { ...options, skipTiles: true });
          });
          return;
        }
        tiles?.clear();
        let drawingTarget = target(view);
        if (!drawingTarget?.url) return;
        if (options.refresh) {
          const base = drawingTarget.url;
          drawingTarget = {
            ...drawingTarget,
            url: `${base}${base.includes('?') ? '&' : '?'}_refresh=${Date.now()}`,
          };
        }
        if (!options.force && drawingTarget.url === state.mapDetailFailedUrl) return;
        if (!options.force && state.mapDetailPendingUrl === drawingTarget.url) return;
        if (!options.refresh && drawingTarget.url === state.mapDetailActiveUrl
            && elements.activeMapImg?.getAttribute?.('src')
              === drawingTarget.url) return;

        cancel(false);
        const token = state.mapDetailRequestToken;
        view._mapDetailWorldId = state.activeWorldId;
        state.mapDetailPending = true;
        state.mapDetailPendingUrl = drawingTarget.url;
        setMapFiltering(true);
        setStatus(drawingTarget.original
          ? t('Loading the original drawing…')
          : t('Drawing {scale}x view from the saved world…', { scale: drawingTarget.scale }));

        const preload = new ImageConstructor();
        preload.onload = () => swapToPreloadedSource(
          view, drawingTarget, token);
        preload.onerror = () => {
          if (token !== state.mapDetailRequestToken
              || state.activeLayer !== view.id
              || state.activeWorldId !== view._mapDetailWorldId) return;
          state.mapDetailPending = false;
          state.mapDetailPendingUrl = null;
          setMapFiltering(false);
          state.mapDetailFailedUrl = drawingTarget.url;
          if (drawingTarget.original) {
            setStatus(
              t('The original map could not be reached; keeping the current view'),
              'error');
          } else {
            setStatus(
              t('Could not draw {scale}x; keeping the original map', { scale: drawingTarget.scale }),
              'error');
            fallbackToOriginal(view, token);
          }
        };
        preload.src = drawingTarget.url;
      }

      function scheduleAuto() {
        if (drawingPauses) return;
        const view = context.currentMapView?.();
        // A sheet drawn only as tiles (the winds) has no denser drawing but
        // is drawn again for every zoom and pan.
        if (!view || selection(view) !== 'auto' || !(capability(view) || view.resolution?.tiles)) return;
        if (state.mapDetailDebounceTimer) {
          clearTimeoutFn(state.mapDetailDebounceTimer);
        }
        // A zoom waits for the gesture to rest (ZOOM_REST_MS) so its passing
        // levels are not fetched. A pan at one zoom asks at least every
        // PAN_REFRESH_MS: waiting for the hand to stop left the ground a
        // steady drag brought on screen as the saved map's blur for as long
        // as the drag went on.
        const now = Date.now();
        movedAt = now;
        if (!autoSince || autoZoom !== state.mapZoom) { autoSince = now; autoZoom = state.mapZoom; }
        const wait = Math.max(0, Math.min(tiles?.resident?.() ? 44 : ZOOM_REST_MS, autoSince + PAN_REFRESH_MS - now));
        state.mapDetailDebounceTimer = setTimeoutFn(() => {
          state.mapDetailDebounceTimer = null;
          autoSince = 0;
          request(view);
        }, wait);
      }

      function globeTextureUrl(view) {
        // A globe wraps the sheet as saved; only a data map's 1x redraw
        // stands in for it.
        const mapCapability = capability(view);
        return workspace?.globeTextureUrl?.({
          viewId: view?.id,
          capability: mapCapability?.mode === 'saved_field_rerender'
            ? mapCapability : null,
          originalUrl: context.mapViewUrl?.(view, { key: false }),
          variant: context.dynamicMapFilter?.(view)?.variant || null,
        });
      }

      /* The choices a dynamic map was drawn with, for its file name: a coffee
         map saves as species_ranges_coffee.png, not as one more
         species_ranges_filtered.png. */
      function choiceSuffix(view) {
        if (!view?.dynamic || view.original_url) return '';
        const filter = context.dynamicMapFilter?.(view) || {};
        const values = (view.dynamic.parameters || [])
          .map(parameter => filter.parameters?.[parameter.key] || parameter.default || '')
          .filter(Boolean);
        return values.map(value => String(value).replace(/[^a-z0-9-]+/gi, '-')).join('_');
      }

      function downloadName(view, scale, keyed = false) {
        let original = view.original_download_name
          || view.download_name || `${view.id}.png`;
        const choices = choiceSuffix(view);
        if (choices) original = original.replace(/(_filtered)?\.png$/i, `_${choices}.png`);
        if (keyed) original = original.replace(/\.(png|svg)$/i, '_key.$1');
        if (!Number.isInteger(Number(scale)) || Number(scale) <= 1) {
          return original;
        }
        const suffix = `@${Number(scale)}x`;
        const dot = original.lastIndexOf('.');
        return dot > 0
          ? `${original.slice(0, dot)}${suffix}${original.slice(dot)}`
          : `${original}${suffix}.png`;
      }

      /* A key can be drawn under any picture the server renders on request
         (the dynamic views); a saved sheet is downloaded as it was made. */
      let lastDrawing = null;
      function handleKeyToggle() {
        if (lastDrawing) updateDrawingActions(lastDrawing.view, lastDrawing.target);
      }

      function updateDrawingActions(view, drawingTarget) {
        if (!view || !drawingTarget?.url) return;
        lastDrawing = { view, target: drawingTarget };
        const original = drawingTarget.original !== false;
        const href = view.key_mode ? drawingTarget.url : original
          ? (view.original_url || drawingTarget.url) : drawingTarget.url;
        const scale = Number(drawingTarget.scale) || originalScale(view);
        const keyable = !view.key_mode && Boolean(view.dynamic) && !(original && view.original_url);
        node('map-download-key-field')?.classList?.toggle?.('hidden', !keyable);
        const keyed = keyable && Boolean(node('map-download-key')?.checked);
        const downloadHref = keyed ? `${href}${href.includes('?') ? '&' : '?'}key=1` : href;
        context.setMapActionLink?.(elements.btnOpenCurrentMap, href);
        context.setMapActionLink?.(
          elements.btnDownloadCurrentMap, downloadHref, downloadName(view, scale, keyed || view.key_mode));
        const openCopy = elements.btnOpenCurrentMap?.querySelector?.('span');
        const downloadCopy = elements.btnDownloadCurrentMap
          ?.querySelector?.('span');
        if (openCopy) {
          openCopy.textContent = original ? t('Original') : t('{scale}x drawing', { scale });
        }
        if (downloadCopy) {
          // The vector sheet is a file of paths, not a picture; its button
          // said PNG and downloaded an SVG.
          const vector = /\.svg$/i.test(String(view.download_name || ''));
          downloadCopy.textContent = original
            ? (vector ? t('Original SVG')
              : view.original_url ? t('Original PNG')
              : view.dynamic ? t('Filtered PNG') : t('Original PNG'))
            : `${scale}x PNG`;
          if (state.mapViewportDrawing?.view === view.id) downloadCopy.textContent = t('Whole map PNG');
        }
      }

      const controller = Object.freeze({
        init,
        dispose,
        detailKey,
        bestPreferenceKey,
        bestPreferred,
        saveBestPreference,
        capability,
        selection,
        originalScale,
        activeDrawingDimensions,
        updateResolutionBadge,
        unavailableCopy,
        setStatus,
        hideStatusSoon,
        cancel,
        pause,
        updateControl,
        target,
        finishSwap,
        swapToPreloadedSource,
        fallbackToOriginal,
        request,
        scheduleAuto,
        globeTextureUrl,
        downloadName,
        updateDrawingActions,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));
