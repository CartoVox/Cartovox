/* CartoVox flat-map viewport interaction ownership. */
(function attachAtlasMapInteractions(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapInteractions = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function mapInteractionsModule() {
    'use strict';

    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    const KeyView = typeof module !== 'undefined' && module.exports
      ? require('./map-key-view.js') : globalThis.AtlasMapKeyView;

    const MAP_INTERFACE_SELECTOR = [
      '.continent-panel',
      '.map-fullscreen-toggle',
      '.cell-inspector',
      '.lore-marker',
      '.map-point-marker',
      '.map-focus-status',
      '.lore-overlay-panel',
      '.lore-feature-card',
      '.deposits-panel',
      '.deposit-pin',
      '.region-explorer',
      '.climate-lab-panel',
      '.weather-year-panel',
      '.director-audit-panel',
      '.erosion-lab-panel',
      '.coast-lab-panel',
      '.slope-detail-panel',
      '.cataclysm-lab-panel',
      '.home-fate-panel',
      '.map-measure-panel',
      '.map-hud',
      '#keyboard-map-control',
      '.map-dock-resolution',
    ].join(', ');

    function mapEventTargetsInterface(event) {
      return Boolean(event.target?.closest?.(MAP_INTERFACE_SELECTOR));
    }

    /* How much one wheel event zooms, in proportion to how far it scrolled.
       A mouse notch (100 pixels, or 3 lines) is the 1.15x step it always
       was; a trackpad sends the same distance as dozens of small events, so
       a fixed step per event made a two-finger scroll or a pinch leap.
       A pinch arrives as a ctrl+wheel with deltas a tenth the size.
       Settlement Studio's viewer zooms by the same rule. */
    /* The zoom from which the plate draws no drop shadow
       (web/styles.css #map-viewport.is-close-zoom). */
    const CLOSE_ZOOM = 2;

    function wheelZoomFactor(event) {
      const unit = event.deltaMode === 1 ? 0.05 : event.deltaMode === 2 ? 1 : 0.002;
      const exponent = -Number(event.deltaY || 0) * unit * (event.ctrlKey ? 10 : 1);
      return 2 ** Math.max(-1, Math.min(1, exponent));
    }

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const geometry = context.mapGeometry || {};
      const workspace = context.mapWorkspace || {};
      const wrap = context.mapWrap || null;
      const escape = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      const requestFrame = context.requestAnimationFrame
        || (callback => callback());
      const listeners = [];
      let initialized = false;
      let resizeObserver = null;
      // The picture's laid-out box when the resize observer last saw it.
      let laidOut = null;
      let focusVersion = 0;
      let pendingFocus = null;
      /* The health finding's place outlined on the map (showFocusArea). */
      let shownArea = null;
      let lastPlateWidth = 0;
      let letteringZoom = null;
      let repaintKeyboardCursor;
      let closeMarked = false;
      let turnSyncPending = false;
      /* A gesture moves the picture at most once a frame. Pointer and wheel
         events arrive faster than that (a trackpad sends two or three a
         frame), and each one used to re-measure the plate, rewrite the
         transform and ask for sharper tiles; now an event only records where
         the hand is, and one frame callback applies the newest of them. */
      let loopEnabled = false;
      let lastTurnX = 0;
      let lastTurnY = 0;
      let viewFrame = false;
      let pendingPointer = null;
      let pendingWheel = null;

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function listen(target, type, handler, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler, options);
        listeners.push({ target, type, handler, options });
      }

      function viewport() {
        return node('map-viewport') || elements.mapContainer || null;
      }

      let locationMenu;
      function init() {
        if (initialized) return controller;
        initialized = true;
        const image = elements.activeMapImg;
        const surface = viewport();
        state.tradePoint = (lat, lon) => geometry.latLonToPoint(currentGeoRect(), lat, lon);
        locationMenu = win.AtlasMapLocationMenu?.mount({ doc, win, state, listen, viewport: surface,
          mapPoint, currentMapIsInspectable, openCity: context.openCity, switchTab: context.switchTab });
        if (image) image.draggable = false;
        if (context.displayUnit) {
          repaintKeyboardCursor = win.AtlasMapKeyboard?.mount({
            document: doc, state, currentGeoRect, openLocationMenu: (...args) => locationMenu?.show(...args), displayUnit: context.displayUnit, listen,
            request: (...args) => win.fetch(...args),
            openPlace: (lat, lon, name) => context.inspectMapCell?.(lat, lon, { selectionLabel: name }),
            center: (lat, lon) => {
              const rect = currentGeoRect();
              const point = geometry.latLonToPoint(rect, lat, lon);
              const box = surface.getBoundingClientRect();
              if (!point || (point.x >= box.left + 16 && point.x <= box.right - 16
                  && point.y >= box.top + 16 && point.y <= box.bottom - 16)) return;
              state.mapPan = {x: state.mapPan.x + box.left + box.width / 2 - point.x,
                y: state.mapPan.y + box.top + box.height / 2 - point.y};
              clampPan();
              updateTransform();
            },
          });
        }
        listen(image, 'dragstart', preventNativeDrag);
        listen(image, 'load', syncMobileMapAspect);
        listen(image, 'load', handleResolutionRefresh);
        listen(win, 'resize', syncMobileMapAspect, { passive: true });
        listen(win, 'resize', handleDetailResize, { passive: true });
        listen(image, 'load', handleOverlaySync);
        listen(node('map-turn-reset'), 'click', () => turnTo(0));
        loopEnabled = Boolean(win.atlasAppSettings?.get?.().appearance.ringworldLoop);
        listen(node('ringworld-loop-toggle'), 'change', event => {
          win.atlasAppSettings?.set({appearance: {ringworldLoop: event.target.checked}});
        });
        listen(win, 'atlas:preferences-changed', event => {
          loopEnabled = Boolean(event.detail?.preferences?.appearance?.ringworldLoop);
          if (ringView() && !ringLoop() && (wrap?.centre?.() || wrap?.latitude?.())) {
            wrap?.turnLatitude?.(0);
            turnTo(0);
          }
          syncRingFrame();
        });
        listen(surface, 'keydown', event => {
          if (event.target !== surface || !ringLoop() || event.altKey || event.ctrlKey || event.metaKey) return;
          const step = event.shiftKey ? 45 : 5;
          // A doughnut loops north to south too: Up and Down move round the tube.
          if (torusView() && ['ArrowUp', 'ArrowDown'].includes(event.key)) {
            event.preventDefault();
            turnLatitudeTo(wrap.latitude() + (event.key === 'ArrowUp' ? 1 : -1) * step);
            return;
          }
          if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
          event.preventDefault();
          turnTo(wrap.centre() + (event.key === 'ArrowRight' ? 1 : -1) * step);
        });
        listen(win, 'resize', handleOverlaySync, { passive: true });
        listen(doc, 'visibilitychange', handleOverlaySync);
        listen(surface, 'mousedown', handleMouseDown);
        listen(surface, 'contextmenu', handleContextMenu);
        listen(win, 'keydown', event => {
          trackSpace(event, true);
          // Escape puts Turn view down, as it does every other map tool.
          if (event.key === 'Escape' && state.mapTurnArmed && !event.defaultPrevented) {
            event.preventDefault?.();
            setTurnArmed(false);
          }
        });
        listen(win, 'keyup', event => trackSpace(event, false));
        listen(win, 'blur', () => {
          spaceDown = false;
          nativePinch = 0;
          // WebKit can hand the release to another window when this one
          // loses focus. Flush the last movement and sharpen here too.
          if (state.isPanning || state.zoomDrag) handleMouseUp();
        });
        listen(win, 'mouseup', handleMouseUp);
        listen(win, 'mousemove', handleWindowMouseMove);
        listen(surface, 'wheel', handleWheel, { passive: false });
        if (typeof win.GestureEvent === 'function') {
          listen(surface, 'gesturestart', startNativePinch, { passive: false });
          listen(surface, 'gesturechange', changeNativePinch, { passive: false });
          listen(surface, 'gestureend', endNativePinch, { passive: false });
        }
        listen(elements.btnZoomIn, 'click', zoomIn);
        listen(elements.btnZoomOut, 'click', zoomOut);
        listen(elements.btnZoomReset, 'click', resetZoom);
        listen(node('btn-turn-world'), 'click', toggleTurnArmed);
        listen(image, 'mousemove', handleImageMouseMove);
        listen(image, 'mouseleave', handleImageMouseLeave);
        listen(image, 'click', handleImageClick);
        listen(image, 'dblclick', handleImageDblClick);
        listen(surface, 'keydown', event => {
          if (event.target !== surface || event.defaultPrevented || !state.mapSelection
              || event.altKey || event.ctrlKey || event.metaKey) return;
          if (event.key === 'Enter') {
            event.preventDefault();
            const { lat, lon, mark } = state.mapSelection;
            openMapSelection({ lat, lon }, mark);
          } else if (event.key === 'Escape') {
            clearMapSelection();
          }
        });
        listen(elements.mapPointOverlay, 'pointerdown', event => {
          event.stopPropagation?.();
          mapPointPress = {
            x: event.clientX, y: event.clientY, dragged: false,
          };
        });
        listen(elements.mapPointOverlay, 'pointermove', event => {
          if (!mapPointPress || mapPointPress.dragged) return;
          if (Math.hypot(event.clientX - mapPointPress.x, event.clientY - mapPointPress.y) >= 4) {
            mapPointPress.dragged = true;
          }
        });
        listen(elements.mapPointOverlay, 'click', activateMapPoint);
        listen(elements.mapPointOverlay, 'dblclick', activateMapPoint);
        listen(elements.mapPointOverlay, 'keydown', event => {
          if (event.key !== 'Enter' && event.key !== ' ') return;
          event.preventDefault();
          activateMapPoint(event);
        });
        listen(elements.btnCloseCellInspector, 'click', closeCellInspector);
        listen(node('btn-clear-map-focus'), 'click', () => {
          closeCellInspector();
          elements.btnZoomReset?.focus?.({ preventScroll: true });
        });
        const ResizeObserverClass = context.ResizeObserver;
        if (ResizeObserverClass && image) {
          resizeObserver = new ResizeObserverClass(() => {
            keepCentreOnResize();
            handleOverlaySync();
            // A layout change can resize the plate without a window resize
            // or zoom gesture. Sharp tiles share that plate with the overlays.
            handleDetailResize();
          });
          resizeObserver.observe(image);
          // The bottom dock can resize just the stage while the sheet
          // keeps its aspect ratio, especially as a hidden tab returns.
          const stage = elements.mapContainer || node('map-container');
          if (stage) resizeObserver.observe(stage);
        }
        syncMobileMapAspect();
        return controller;
      }

      function dispose() {
        state.tradePoint = null;
        locationMenu?.close();
        if (!initialized) return;
        initialized = false;
        clearFocusMarker();
        for (const entry of listeners.splice(0).reverse()) {
          entry.target.removeEventListener?.(
            entry.type, entry.handler, entry.options);
        }
        resizeObserver?.disconnect?.();
        resizeObserver = null;
        state.isPanning = false;
        nativePinch = 0;
        pendingPointer = null;
        pendingWheel = null;
        viewport()?.classList?.remove('is-panning');
      }

      function currentMapView() {
        const view = state.mapCatalog?.find(
          row => row.id === state.activeLayer) || null;
        return KeyView?.display(state, view) || view;
      }

      function maxZoom() {
        const view = currentMapView();
        return workspace.maxZoomFor?.(view, state.mapStreetZoom,
          globalThis.AtlasMapSharpen?.instance?.deepens?.(view)) ?? workspace.MAX_ZOOM;
      }

      function currentMapIsInspectable() {
        const view = currentMapView();
        return Boolean(
          state.activeWorldId && view && view.inspectable !== false);
      }

      function compactKeySheet() {
        return Boolean(currentMapView()?.key_mode
          && win.matchMedia?.('(max-width: 899px)')?.matches);
      }

      function currentGeoFrame() {
        return currentMapView()?.geo_frame || null;
      }

      function currentGeoRect(event = null) {
        return geometry.geoRectForImage?.(
          elements.activeMapImg, currentGeoFrame(), event) || null;
      }

      function syncMobileMapAspect() {
        const surface = viewport();
        const image = elements.activeMapImg;
        if (!surface || !image) return;
        if (win.matchMedia?.('(max-width: 760px)').matches
            && image.naturalWidth && image.naturalHeight) {
          /* The stylesheet decides which box takes the map's shape: the
             viewport itself, or the map stage that sits above the phone HUD. */
          surface.style.setProperty?.('--map-aspect',
            `${image.naturalWidth} / ${image.naturalHeight}`);
        } else {
          surface.style.removeProperty?.('--map-aspect');
        }
      }

      function preventNativeDrag(event) {
        event.preventDefault();
      }

      function handleResolutionRefresh() {
        // The observer can see an empty image before its first load. A new
        // projection can also change the fitted plate without resizing the
        // image element. Remember the loaded plate for the next dock change,
        // leaving any pending stage resize for the observer to handle.
        const now = currentLayout();
        if (now && (!laidOut || (laidOut.stageWidth === now.stageWidth
            && laidOut.stageHeight === now.stageHeight))) {
          laidOut = { ...now, exactPan: laidOut?.exactPan };
        }
        context.updateMapResolutionBadge?.();
      }

      function currentLayout() {
        const stage = elements.mapContainer || node('map-container');
        const plate = geometry.geoRectInLayout?.(elements.activeMapImg, null);
        if (!stage || !plate?.width || !plate.height) return null;
        return { ...plate, stageWidth: stage.clientWidth, stageHeight: stage.clientHeight };
      }

      /* A zoomed-in map keeps the place in the middle of it, at the same
         size on screen, when the stage changes size under it. Docking the
         Sculptor narrows the stage: the pan stayed put while the sheet
         shrank, so the view jumped -- often off the world, past a pole. A
         fitted map stays fitted. */
      function keepCentreOnResize() {
        const now = currentLayout();
        if (!now) return;
        const before = laidOut;
        if (before && ['left', 'top', 'width', 'height', 'stageWidth', 'stageHeight']
          .every(key => before[key] === now[key])) return;
        laidOut = now;
        if (!before || !(state.mapZoom > 1)) return;
        // A ground pick may be right on the seam. Keep its exact centre
        // across reflows until the author chooses a different camera.
        const exact = before.exactPan === state.mapPan;
        const fx = (before.stageWidth / 2 - state.mapPan.x / state.mapZoom - before.left) / before.width;
        const fy = (before.stageHeight / 2 - state.mapPan.y / state.mapZoom - before.top) / before.height;
        const zoom = Math.max(1, Math.min(maxZoom(), state.mapZoom * before.width / now.width));
        applyView({ zoom, pan: {
          x: (now.stageWidth / 2 - now.left - fx * now.width) * zoom,
          y: (now.stageHeight / 2 - now.top - fy * now.height) * zoom,
        } }, !exact);
        if (exact) now.exactPan = state.mapPan;
      }

      function handleDetailResize() {
        // Hidden with its tab, the plate has no box and nothing to sharpen.
        // Asked anyway, the tiles waited five seconds for a layout at 50 ms
        // (and the map's names six at 160 ms), then dropped the sharp tiles
        // the map came back to. The observer fires again when it is shown.
        const image = elements.activeMapImg;
        if (image?.getClientRects && image.getClientRects().length === 0) return;
        context.scheduleAutoMapDetail?.();
      }

      function handleOverlaySync() {
        // The first resize can precede the picture. Loading it gives us
        // the fitted size without another resize, before any panel docks.
        if (!laidOut) laidOut = currentLayout();
        // The turned sheet is a background sized to the plate, so it has to
        // be re-laid whenever the plate moves -- a new map, a resize, a
        // return from a hidden tab.
        wrap?.adopt?.();
        syncRingFrame();
        setTurnArmed(state.mapTurnArmed);
        context.syncMapOverlays?.();
        syncMapPointOverlay();
      }

      function renderMapInteractionPoints(view) {
        const overlay = elements.mapPointOverlay;
        if (!overlay) return;
        state.mapSelection = null;
        showFocusMarker(null);
        shownArea = null;
        const points = (view?.interaction_points || []).filter(point =>
          Number.isFinite(Number(point.latitude))
          && Number.isFinite(Number(point.longitude)));
        const visible = Boolean(
          points.length && view?.layout === 'world-map'
          && view.inspectable !== false);
        overlay.classList?.toggle('hidden', !visible);
        overlay.innerHTML = visible ? points.map(point => `
          <g class="map-point-marker" tabindex="0" role="button"
             data-map-point="${escape(point.id)}"
             data-lat="${Number(point.latitude)}"
             data-lon="${Number(point.longitude)}"
             data-map-point-label="${escape(point.label || '')}"
             data-map-point-detail="${escape(point.detail || '')}"
             data-inspector-section="${escape(point.inspector_section || '')}"
             aria-pressed="false"
             aria-label="${escape(t('{label}. {detail}. Open details', { label: point.label, detail: point.detail || '' }))}">
            <g class="plate-mark">
              <circle class="map-point-hit" r="20"></circle>
              <circle class="map-point-affordance" r="12"></circle>
              <text class="map-point-label" aria-hidden="true">${escape(
                point.number == null ? '' : point.number)}</text></g>
            <title>${escape(point.label)} — ${escape(point.detail || t('Open details'))}</title>
          </g>`).join('') : '';
        if (visible) syncMapPointOverlay();
      }

      /* One marker for a point the author asked to be taken to (the world's
         highest or deepest point): a pin standing on it, so neither its dot
         nor the name lettered beside it is covered. It shares the numbered
         markers' layer and look, and goes when the map view is redrawn or another point is
         located. */
      function showFocusMarker(marker) {
        const status = node('map-focus-status');
        const label = node('map-focus-label');
        if (status) status.hidden = true;
        if (label) label.textContent = '';
        const overlay = elements.mapPointOverlay;
        if (!overlay) return;
        overlay.querySelector?.('.map-focus-marker')?.remove?.();
        if (!marker) {
          if (!overlay.querySelector?.('.map-point-marker')) overlay.classList?.add('hidden');
          return;
        }
        const latitude = Number(marker.latitude);
        const longitude = Number(marker.longitude);
        if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return;
        if (label) label.textContent = marker.label || t('Located point');
        if (status) status.hidden = false;
        overlay.insertAdjacentHTML?.('beforeend', `
          <g class="map-point-marker map-focus-marker is-active" tabindex="0" role="button"
             data-map-point="focus"
             data-lat="${latitude}" data-lon="${longitude}"
             data-map-point-label="${escape(marker.label || '')}"
             data-map-point-detail="${escape(marker.detail || '')}"
             data-inspector-section=""
             aria-pressed="true"
             aria-label="${escape(t('{label}. {detail}. Open details', { label: marker.label || t('Located point'), detail: marker.detail || '' }))}">
            <g class="plate-mark">
              <circle class="map-point-hit" cy="-16" r="20"></circle>
              <path class="map-point-affordance" d="M0-4 -7.2-15.4A9.5 9.5 0 1 1 7.2-15.4Z"></path>
              <text class="map-point-label" y="-21" aria-hidden="true">${escape(marker.glyph || '')}</text></g>
            <title>${escape(marker.label || t('Located point'))}${marker.detail ? ` — ${escape(marker.detail)}` : ''}</title>
          </g>`);
        overlay.classList?.remove('hidden');
        syncMapPointOverlay();
      }

      function clearFocusMarker() {
        cancelPendingFocus();
        showFocusMarker(null);
        showFocusArea(null);
      }

      /* The place a health finding is about (web/health-repairs.js draws
         it): on the markers' layer in the plate's own units, so a pan or
         zoom carries it; it goes when another place is shown or the view is
         redrawn. */
      function showFocusArea(area) {
        const overlay = elements.mapPointOverlay;
        shownArea = area && Array.isArray(area.place?.cells) && area.place.cells.length ? area : null;
        if (!overlay) return;
        overlay.querySelector?.('.map-focus-area')?.remove?.();
        if (!shownArea) {
          if (!overlay.querySelector?.('.map-point-marker')) overlay.classList?.add('hidden');
          return;
        }
        const status = node('map-focus-status');
        const label = node('map-focus-label');
        if (label) label.textContent = shownArea.label || '';
        if (status) status.hidden = !shownArea.label;
        overlay.classList?.remove('hidden');
        syncMapPointOverlay();
      }

      function syncMapPointOverlay() {
        state.tradeMapPaint?.();
        const overlay = elements.mapPointOverlay;
        const image = elements.activeMapImg;
        if (!overlay || overlay.classList?.contains('hidden') || !image) return;
        const plate = geometry.geoRectInLayout?.(image, currentGeoFrame());
        if (!plate || !(plate.width > 0) || !(plate.height > 0)) return;
        // Laid out at its size on screen, as the landmarks overlay, so it is
        // as sharp as the map at any zoom; a marker keeps its size on screen
        // (.plate-mark). Placed by a translation: a rounded layout offset
        // moves a pin off its place deep in the zoom.
        geometry.fitPlateOverlay?.(overlay, plate, state.mapZoom || 1);
        overlay.setAttribute?.(
          'viewBox', `0 0 ${plate.width.toFixed(3)} ${plate.height.toFixed(3)}`);
        const area = globalThis.AtlasHealthRepairs?.areaMarkup;
        if (shownArea && area) {
          // Below the markers, so a numbered point stays clickable over it.
          overlay.querySelector?.('.map-focus-area')?.remove?.();
          overlay.insertAdjacentHTML?.('afterbegin', area(shownArea.place, plate, geometry));
        }
        overlay.querySelectorAll?.('.map-point-marker').forEach(marker => {
          const fraction = geometry.latLonToFraction?.(
            Number(marker.dataset.lat), Number(marker.dataset.lon));
          if (!fraction) return;
          marker.setAttribute?.(
            'transform', `translate(${(fraction.x * plate.width).toFixed(3)} `
              + `${(fraction.y * plate.height).toFixed(3)})`);
          // At the map's top edge the pin hangs below its place.
          marker.classList?.toggle?.('is-at-top', fraction.y * plate.height < 34);
        });
      }

      /* A numbered point, like a place on the map: a click selects it (ring
         and "Double-click to open"); a double-click, Enter or Space opens
         it. A drag never opens. */
      let mapPointPress = null;
      function mapPointInspectOptions(marker) {
        return {
          focusSection: marker.dataset.inspectorSection || '',
          selectionLabel: marker.dataset.mapPointLabel || '',
          selectionDetail: marker.dataset.mapPointDetail || '',
        };
      }
      function selectNumberedMapPoint(marker) {
        elements.mapPointOverlay?.querySelectorAll?.('.map-point-marker')
          .forEach(candidate => {
            const active = candidate === marker;
            candidate.classList?.toggle?.('is-active', active);
            candidate.setAttribute?.('aria-pressed', String(active));
          });
        const lat = Number(marker.dataset.lat);
        const lon = Number(marker.dataset.lon);
        const label = marker.dataset.mapPointLabel || '';
        state.mapSelection = {
          lat, lon, mark: null, mapPoint: mapPointInspectOptions(marker),
        };
        showSelectionRing(state.mapSelection);
        if (elements.mapMouseCoords) {
          const hint = label
            ? t('{name} · Double-click to open', { name: label })
            : t('Double-click to open');
          elements.mapMouseCoords.textContent = coordinateText({ lat, lon }, hint);
          elements.mapMouseCoords.setAttribute?.('data-selection-hint', '');
          elements.mapMouseCoords.parentElement?.classList?.add('has-selection-hint');
        }
        marker.focus?.({ preventScroll: true });
      }
      function openNumberedMapPoint(marker) {
        context.inspectMapCell?.(
          Number(marker.dataset.lat), Number(marker.dataset.lon),
          mapPointInspectOptions(marker));
      }
      function activateMapPoint(event) {
        const marker = event.target?.closest?.('[data-map-point]');
        if (!marker) return;
        event.preventDefault?.();
        event.stopPropagation?.();
        if (mapPointPress?.dragged) return;
        if (event.type === 'click') {
          selectNumberedMapPoint(marker);
          return;
        }
        openNumberedMapPoint(marker);
      }

      /* Space held turns any press into a hand, and Ctrl (or Cmd) with it
         into a zoom -- the navigation Krita and Photoshop users reach for
         without thinking. Tracked here so it works with every tool, not
         only the Sculptor's. */
      let spaceDown = false;
      let nativePinch = 0;
      function trackSpace(event, down) {
        if (event.code !== 'Space' && event.key !== ' ') return;
        if (down && event.target?.closest?.(
          'input, textarea, select, button, a, summary, [contenteditable="true"]')) return;
        spaceDown = down;
      }

      function handleMouseDown(event) {
        if (event.button === 0 && compactKeySheet()) return;
        // Left, middle and right all pan: a brush owns the left button while
        // it is up, and a hand has to be one press away whatever is chosen.
        if (![0, 1, 2].includes(event.button) || mapEventTargetsInterface(event)) return;
        event.preventDefault();
        state.mapWasDragged = false;
        state.panButton = event.button;
        state.suppressContextMenu = false;
        if (event.button === 0 && spaceDown && (event.ctrlKey || event.metaKey)) {
          const rect = viewport()?.getBoundingClientRect?.();
          if (!rect) return;
          state.zoomDrag = {
            y: event.clientY,
            zoom: state.mapZoom,
            point: {
              x: event.clientX - rect.left - rect.width / 2,
              y: event.clientY - rect.top - rect.height / 2,
            },
          };
          viewport()?.classList?.add('is-zooming');
          return;
        }
        state.isPanning = true;
        lastTurnX = event.clientX;
        lastTurnY = event.clientY;
        state.panPointerStart = { x: event.clientX, y: event.clientY };
        state.panStart = {
          x: event.clientX - state.mapPan.x,
          y: event.clientY - state.mapPan.y,
        };
        viewport()?.classList?.add('is-panning');
      }

      function handleMouseUp(event) {
        const wasPanning = state.isPanning || Boolean(state.zoomDrag);
        // WebKit can coalesce the last movement into the release. Use that
        // position before testing the drag threshold or sharpening the view.
        const start = state.zoomDrag || state.panPointerStart;
        if (wasPanning && Number.isFinite(event?.clientX) && Number.isFinite(event?.clientY)
            && (state.mapWasDragged || event.clientY !== start.y
                || (!state.zoomDrag && event.clientX !== start.x))) {
          handleWindowMouseMove(event);
        }
        if (pendingPointer) flushViewFrame();
        const wasTurning = state.isPanning && turnArmed();
        // A right-drag that moved the map is a pan, not a request for the
        // browser's context menu.
        state.suppressContextMenu = state.panButton === 2 && state.mapWasDragged;
        state.isPanning = false;
        locationMenu?.released(state.mapWasDragged);
        state.zoomDrag = null;
        viewport()?.classList?.remove('is-panning', 'is-zooming');
        // The sheet only asks the server to redraw it once the hand is off.
        if (wasTurning) turnSheet(0, { settled: true });
        // Sharper tiles are chosen for where the map came to rest, not for
        // every place it passed through on the way.
        else if (wasPanning && state.mapWasDragged) context.scheduleAutoMapDetail?.();
      }

      function handleContextMenu(event) {
        if (state.suppressContextMenu) {
          state.suppressContextMenu = false;
          event.preventDefault();
        } else if (!mapEventTargetsInterface(event) || event.target?.closest?.('#continent-canvas,.lore-marker')) {
          locationMenu?.pointer(event);
        }
      }

      function handleWindowMouseMove(event) {
        if (state.zoomDrag) {
          state.mapWasDragged = true;
        } else if (!state.isPanning) {
          return;
        } else if (Math.hypot(
          event.clientX - state.panPointerStart.x,
          event.clientY - state.panPointerStart.y,
        ) > 5) {
          // Decided at once, not at the frame: the click that ends a press
          // asks this before any frame has run.
          state.mapWasDragged = true;
        }
        pendingPointer = { x: event.clientX, y: event.clientY };
        scheduleViewFrame();
      }

      function scheduleViewFrame() {
        if (viewFrame) return;
        viewFrame = true;
        requestFrame(flushViewFrame);
      }

      function flushViewFrame() {
        viewFrame = false;
        const pointer = pendingPointer;
        const wheel = pendingWheel;
        pendingPointer = null;
        pendingWheel = null;
        if (pointer) applyPointer(pointer);
        if (wheel) {
          applyView(workspace.zoomAround?.({
            zoom: state.mapZoom,
            pan: state.mapPan,
            point: wheel.point,
            factor: wheel.factor, maxZoom: maxZoom(),
          }), true);
        }
      }

      function applyPointer(pointer) {
        if (state.zoomDrag) {
          // Drag up to zoom in, down to zoom out, about the press point.
          const target = state.zoomDrag.zoom
            * Math.exp(-(pointer.y - state.zoomDrag.y) / 160);
          applyView(workspace.zoomAround?.({
            zoom: state.mapZoom,
            pan: state.mapPan,
            point: state.zoomDrag.point,
            factor: target / (state.mapZoom || 1), maxZoom: maxZoom(),
          }), true, { detail: false });
          return;
        }
        if (!state.isPanning) return;
        // Turning the world is a tool, not what a drag does. Off -- which is
        // how the map opens -- a drag pans and nothing else, because a drag
        // that quietly reprojected every overlay on the map made panning
        // feel like the map was fighting back.
        if (turnArmed()) {
          const moved = pointer.x - lastTurnX;
          lastTurnX = pointer.x;
          turnSheet(moved, { settled: false });
        } else {
          state.mapPan.x = pointer.x - state.panStart.x;
        }
        if (turnArmed() && torusView()) {
          // A doughnut's sheet turns north to south under the drag too.
          const rect = plateRect();
          const movedY = pointer.y - lastTurnY;
          lastTurnY = pointer.y;
          if (rect?.height > 0) {
            wrap.turnByPixelsY(movedY, rect.height, state.mapZoom);
            scheduleTurnSync(false);
          }
        } else {
          state.mapPan.y = pointer.y - state.panStart.y;
        }
        clampPan();
        // Neither a pan nor a turn asks for sharper tiles while the hand is
        // down; the release does, once (handleMouseUp).
        updateTransform({ detail: false });
      }

      /* A sheet that loops: a ringworld's belt round its length, a doughnut
         planet's both ways (the same Loop preference, appearance.ringworldLoop). */
      function ringView() {
        return currentMapView()?.flat === true
          && ['ring', 'torus'].includes(state.activeWorldData?.flat_world?.edge);
      }

      function torusView() {
        return ringView() && state.activeWorldData?.flat_world?.edge === 'torus';
      }

      function turnLatitudeTo(latitude) {
        if (!wrap?.turnLatitude) return 0;
        const applied = wrap.turnLatitude(latitude);
        context.syncMapOverlays?.();
        context.renderMapInteractionPoints?.(currentMapView());
        announceTurn();
        return applied;
      }

      function ringLoop() {
        return ringView() && loopEnabled;
      }

      function syncRingFrame() {
        const ring = ringView();
        const control = node('ringworld-loop-control');
        if (control) control.hidden = !ring;
        const toggle = node('ringworld-loop-toggle');
        if (toggle) toggle.checked = ringLoop();
        const stage = elements.mapContainer;
        if (!stage?.style) return;
        const rect = ring && plateRect();
        // Clip all map ink in the stage's layout coordinates, before pan and zoom.
        const edges = rect ? [rect.top, stage.clientWidth - rect.left - rect.width,
          stage.clientHeight - rect.top - rect.height, rect.left]
          .map(n => Math.max(0, n) + 'px').join(' ') : '';
        stage.style.clipPath = edges ? `inset(${edges})` : '';
        if (edges) stage.style.setProperty('--ring-frame', edges);
        else stage.style.removeProperty?.('--ring-frame');
        stage.classList?.toggle('has-ring-frame', Boolean(edges));
        stage.classList?.toggle('is-torus-frame', Boolean(edges) && torusView());
        const label = node('ringworld-loop-label');
        if (label) {
          const words = torusView() ? 'Loop the doughnut map both ways' : 'Loop the ringworld map';
          label.dataset.i18n = words;
          label.textContent = t(words);
        }
      }

      function turnArmed() {
        return Boolean(
          (ringView() ? ringLoop() : state.mapTurnArmed && turnableView()) && wrap?.available?.());
      }

      /* Turn the sheet by a drag in screen pixels, then keep every overlay
         registered with where the degrees now are.

         `settled` says the gesture has ended. Mid-gesture the sheet moves and
         the overlays are re-projected at most once a frame; a sheet the
         browser cannot tile is left alone until the drag stops, because
         asking the server to redraw a warped projection costs about half a
         second and doing that on a timer while somebody is still dragging is
         what made this feel stuck. */
      function turnSheet(pixels, { settled = true } = {}) {
        if (!wrap?.available?.()) return;
        const width = turnScaleWidth();
        if (!width) return;
        wrap.turnByPixels(pixels, width, state.mapZoom, { settled });
        scheduleTurnSync(settled);
      }

      /* One overlay re-projection per frame at most. Each one re-renders
         every marker, route and graticule on the map; running that per
         pointer event, as this first did, is several times the work a frame
         has room for. */
      function scheduleTurnSync(settled) {
        announceTurn();
        if (settled) {
          turnSyncPending = false;
          syncTurnedOverlays();
          return;
        }
        if (turnSyncPending) return;
        turnSyncPending = true;
        requestFrame(() => {
          turnSyncPending = false;
          syncTurnedOverlays();
        });
      }

      function syncTurnedOverlays() {
        context.syncMapOverlays?.();
        context.renderMapInteractionPoints?.(currentMapView());
      }

      /* Which sheets may be turned. The catalogue decides, because it is
         the thing that knows what a sheet is: an atlas plate carries a
         frame, a border and lettering laid out for the meridian it was drawn
         on, and re-drawing it about another tears all of that off. Only a
         plain drawing of the simulated grid is offered the tool. */
      function turnableView() {
        return currentMapView()?.turnable === true;
      }

      const TURN_UNAVAILABLE = 'This sheet cannot be turned. Its frame, '
        + 'borders and lettering were drawn for the meridian it opens at. '
        + 'Terrain, climate, water and life maps can be turned.';

      /* The tool itself: armed, the map turns under a drag; disarmed, it
         pans. Disarming keeps whatever orientation was chosen -- putting a
         continent in the middle and then having it snap back would make the
         tool pointless. `1:1` is the way home. */
      function setTurnArmed(armed) {
        const button = node('btn-turn-world');
        // A continent or region owns the disabled button and its explanation.
        // The hidden World sheet can still finish loading or resize behind it.
        if (button?.dataset?.closerDisabled !== undefined) return false;
        const allowed = turnableView() && Boolean(wrap?.available?.());
        const next = Boolean(armed) && allowed;
        state.mapTurnArmed = next;
        if (button) {
          button.setAttribute?.('aria-pressed', String(next));
          button.classList?.toggle('active', next);
          const interaction = context.interactionState;
          if (interaction?.setDisabled) {
            interaction.setDisabled(button, !allowed, TURN_UNAVAILABLE);
          } else if ('disabled' in button) {
            button.disabled = !allowed;
          }
        }
        viewport()?.classList?.toggle('is-turning', next);
        if (next) wrap?.render?.();
        announceTurn();
        return next;
      }

      /* Put the world back at its own meridian, without the overlay churn
         `turnTo` does: the caller here is a view render, which renders the
         overlays itself immediately afterwards. */
      function resetTurn() {
        // A sheet that cannot be turned takes the tool away with it, rather
        // than leaving an armed control over a map it must not touch.
        setTurnArmed(state.mapTurnArmed && turnableView());
        if (!wrap?.available?.()) return 0;
        wrap.turnLatitude?.(0);
        const applied = wrap.turn(0);
        announceTurn();
        return applied;
      }

      function toggleTurnArmed() {
        return setTurnArmed(!state.mapTurnArmed);
      }

      function plateRect() {
        const image = elements.activeMapImg;
        if (!image?.naturalWidth) return null;
        const rect = geometry.geoRectInLayout?.(image, currentGeoFrame()) || null;
        if (rect?.width > 0) lastPlateWidth = rect.width;
        return rect;
      }

      /* How wide the plate is in layout pixels. While a turned sheet is
         being fetched the picture has no natural size, and a gesture made in
         that moment is still a gesture: it is measured against the last
         width the plate had rather than thrown away. */
      function turnScaleWidth() {
        const rect = plateRect();
        if (rect?.width > 0) return rect.width;
        if (lastPlateWidth > 0) return lastPlateWidth;
        const bounds = viewport()?.getBoundingClientRect?.();
        return bounds?.width > 0 ? bounds.width : 0;
      }

      function showAtlasRectangleHint() {
        if (!state.atlasRectangleArmed || !state.atlasRectangleHint) return false;
        if (elements.mapMouseCoords) elements.mapMouseCoords.textContent =
          globalThis.AtlasInterfaceLanguage?.t(state.atlasRectangleHint) || state.atlasRectangleHint;
        return true;
      }

      function announceTurn() {
        const readout = elements.mapMouseCoords;
        if (!readout) return;
        // An armed Area preview or climate explain says its own instruction
        // there; a World render (resetTurn) must not put the resting hint back.
        if (showAtlasRectangleHint() || context.hotspotsArmed?.() || state.mapMeasureEnabled
          || state.regionLensArmed || state.climateExplainArmed) return;
        const centre = Math.round(wrap?.centre?.() || 0);
        let at = centre
          ? t(centre > 0 ? '{degrees}°E at the centre' : '{degrees}°W at the centre', { degrees: Math.abs(centre) })
          : '';
        const across = torusView() ? Math.round(wrap?.latitude?.() || 0) : 0;
        if (across) {
          // Round the tube: the frame's 180 degrees are the tube's 360.
          const round = t('{degrees}° round the tube at the centre', { degrees: across * 2 });
          at = at ? `${at} · ${round}` : round;
        }
        if (state.mapTurnArmed) {
          readout.textContent = at
            ? t('{at} · drag sideways to turn the world', { at })
            : t('Drag sideways to turn the world');
        } else if (at) {
          readout.textContent = t('{at} · 1:1 puts it back', { at });
        } else {
          // Back at its own meridian with the tool off: the map's resting
          // line, not the last thing the turn had to say about itself.
          readout.textContent = context.defaultMapMouseHint?.()
            || t('Hover for coordinates');
        }
      }

      function handleWheel(event) {
        if (compactKeySheet() && !event.ctrlKey) return;
        if (mapEventTargetsInterface(event)) return;
        event.preventDefault();
        if (nativePinch && event.ctrlKey) return;
        // Only while the Turn world tool is on. Otherwise every scroll
        // zooms, as it always did -- a trackpad's sideways drift is not a
        // request to reproject the world.
        if (turnArmed()) {
          const sideways = event.shiftKey ? event.deltaY : (event.deltaX || 0);
          if (Math.abs(sideways) > Math.abs(event.shiftKey ? 0 : event.deltaY)) {
            turnSheet(-sideways);
            return;
          }
        }
        queueZoom(event, wheelZoomFactor(event));
      }

      function startNativePinch(event) {
        if (mapEventTargetsInterface(event)) return;
        event.preventDefault();
        nativePinch = 1;
      }

      function changeNativePinch(event) {
        if (!nativePinch) return;
        event.preventDefault();
        if (!Number.isFinite(event.scale) || event.scale <= 0) return;
        queueZoom(event, event.scale / nativePinch);
        nativePinch = event.scale;
      }

      function endNativePinch(event) {
        changeNativePinch(event);
        nativePinch = 0;
      }

      function queueZoom(event, factor) {
        const rect = viewport()?.getBoundingClientRect?.();
        if (!rect || factor === 1) return;
        const point = {
          x: Number.isFinite(event.clientX) ? event.clientX - rect.left - rect.width / 2 : 0,
          y: Number.isFinite(event.clientY) ? event.clientY - rect.top - rect.height / 2 : 0,
        };
        // Several events can land in one frame; their zooms multiply, about
        // the newest pointer position.
        pendingWheel = {
          point,
          factor: (pendingWheel?.factor || 1) * factor,
        };
        scheduleViewFrame();
      }

      function zoomIn() {
        applyView(workspace.zoomBy?.({
          zoom: state.mapZoom, pan: state.mapPan, factor: 1.25, maxZoom: maxZoom(),
        }));
      }

      function zoomOut() {
        applyView(workspace.zoomBy?.({
          zoom: state.mapZoom, pan: state.mapPan, factor: 0.8, maxZoom: maxZoom(),
        }));
      }

      function resetZoom() {
        applyView(workspace.resetView?.());
        wrap?.turnLatitude?.(0);
        turnTo(0);
      }

      /* Put a given longitude at the middle of the sheet. Recentre uses it to
         put the world back the way it was generated. */
      function turnTo(longitude) {
        if (!wrap?.available?.()) return 0;
        const applied = wrap.turn(longitude);
        context.syncMapOverlays?.();
        context.renderMapInteractionPoints?.(currentMapView());
        announceTurn();
        return applied;
      }

      function applyView(next, shouldClamp = false, options = undefined) {
        if (!next) return;
        // The first ResizeObserver notification can precede image decode.
        // A zoom needs the current plate as its reference before a dock
        // changes its width, even if loading never resized the element.
        if (next.zoom > 1 && state.mapZoom <= 1) laidOut = currentLayout();
        state.mapZoom = next.zoom;
        state.mapPan = next.pan;
        if (shouldClamp) clampPan();
        updateTransform(options);
      }

      function mapPoint(event) {
        return geometry.pointToLatLon?.(
          currentGeoRect(event), event.clientX, event.clientY, { slack: 1 }) || null;
      }

      function coordinateText(point, action = '') {
        // A flat world's sheet is read in km from its middle (map-geometry.js).
        const onSheet = globalThis.AtlasMapGeometry?.sheetPointText?.(point);
        if (onSheet) return action ? `${onSheet} · ${action}` : onSheet;
        const onDisc = globalThis.AtlasMapGeometry?.discPointText?.(point);
        if (onDisc) return action ? `${onDisc} · ${action}` : onDisc;
        const lon = Number(point.lon).toFixed(1);
        const lat = Number(point.lat).toFixed(1);
        const ns = Number(lat) >= 0 ? 'N' : 'S';
        const ew = Number(lon) >= 0 ? 'E' : 'W';
        // In the reader's decimal mark (web/formatting.js); compass letters stay.
        const decimal = figure => globalThis.AtlasFormatting?.localDecimal?.(String(figure)) ?? figure;
        const coordinate = `${decimal(Math.abs(Number(lat)))}°${ns} ${
          decimal(Math.abs(Number(lon)))}°${ew}`;
        return action ? `${coordinate} · ${action}` : coordinate;
      }

      function mapMark(event) {
        const editor = context.mapEditor?.();
        if (editor && editor.activeTool !== 'view') return null;
        if (state.mapPickHandler || context.hotspotsArmed?.() || context.depositPlacing?.()) return null;
        return context.mapMarkAt?.(event.clientX, event.clientY, currentGeoRect(event));
      }

      function handleImageMouseMove(event) {
        // The readout follows a hovering hand; one that is dragging the map
        // reads nothing, and writing the coordinates on every move of a drag
        // restyled the page each time. The next hover move catches up.
        if (state.isPanning || state.zoomDrag) return;
        if (state.mapMeasureEnabled) {
          const point = context.currentMapCanMeasure?.()
            ? mapPoint(event) : null;
          context.setMapMeasureHover?.(point);
          if (!elements.mapMouseCoords) return;
          if (!point) {
            elements.mapMouseCoords.textContent = context.currentMapCanMeasure?.()
              ? t('Click the map to add a measurement point')
              : t('Choose a whole-world map to continue measuring');
            return;
          }
          elements.mapMouseCoords.textContent =
            coordinateText(point, 'click to add point');
          return;
        }
        if (!elements.mapMouseCoords) return;
        // Hotspot placement and outline drawing each own a different prompt.
        // Keep it, and Turn's current meridian, when the pointer moves.
        const live = node('map-mode-position');
        if (live && (state.atlasRectangleArmed || state.climateExplainArmed
            || state.regionLensArmed || context.hotspotsArmed?.())) {
          const point = mapPoint(event);
          live.textContent = point ? coordinateText(point) : '';
        }
        if (showAtlasRectangleHint() || context.hotspotsArmed?.() || state.mapTurnArmed) return;
        if (state.climateExplainArmed) {
          elements.mapMouseCoords.textContent =
            t('Choose a map cell to explain its climate');
          return;
        }
        if (state.regionLensArmed) {
          elements.mapMouseCoords.textContent =
            t('Click the map to preview an area');
          return;
        }
        if (!currentMapIsInspectable()) {
          elements.mapMouseCoords.textContent = state.activeWorldId
            ? t('No cell readings on this sheet')
            : t('Preview only · generate this world for cell inspection');
          return;
        }
        const point = mapPoint(event);
        const mark = point && mapMark(event);
        const text = point ? coordinateText(point, win.AtlasMapMarkReading?.text(mark)) : t('Move onto the map');
        // Written only when it changes: the same words rewritten restyle the
        // page, and the next move's reading of the map's box pays for it.
        if (elements.mapMouseCoords.textContent !== text) elements.mapMouseCoords.textContent = text;
        if (elements.mapMouseCoords.hasAttribute?.('data-selection-hint')) {
          elements.mapMouseCoords.removeAttribute('data-selection-hint');
          elements.mapMouseCoords.parentElement?.classList?.remove('has-selection-hint');
        }
      }

      function handleImageMouseLeave() {
        if (!state.mapMeasureEnabled) return;
        context.setMapMeasureHover?.(null);
        if (elements.mapMouseCoords) {
          elements.mapMouseCoords.textContent = context.currentMapCanMeasure?.()
            ? t('Click the map to add a measurement point')
            : t('Choose a whole-world map to continue measuring');
        }
      }

      /* A click selects; a double-click, or Enter on a selected place,
         opens it (owner, 19 Dec: replaces FK-6's "a click opens"). A press
         that panned the map, or a click a tool took, is never the half of a
         double-click that opens anything. */
      const DOUBLE_CLICK_MS = 700;
      let pressNotOpening = -Infinity;
      function handleImageClick(event) {
        if (state.mapWasDragged) pressNotOpening = event.timeStamp ?? Date.now();
        if (state.mapWasDragged || !state.activeWorldId) return;
        const editor = context.mapEditor?.();
        if (editor && editor.activeTool !== 'view') {
          pressNotOpening = event.timeStamp ?? Date.now();
          return;
        }
        if (toolTakesClick()) pressNotOpening = event.timeStamp ?? Date.now();
        const point = mapPoint(event);
        if(state.atlasRectangleArmed && (state.mapMeasureEnabled || state.regionLensArmed || state.climateExplainArmed || context.hotspotsArmed?.()))context.cancelAtlasRectangle?.();
        if (state.atlasRectangleArmed && point) {
          context.atlasRectanglePoint?.({...point, screenX:event.clientX, screenY:event.clientY});
          return;
        }
        if (state.mapMeasureEnabled) {
          if (context.currentMapCanMeasure?.() && point) {
            context.addMapMeasurePoint?.(point);
          }
          return;
        }
        if (!currentMapIsInspectable() || !point) return;
        // A tool picking places on the map (the Lore editor's faiths, say)
        // takes the click instead of the cell inspector.
        if (typeof state.mapPickHandler === 'function') {
          state.mapPickHandler(point);
          return;
        }
        if (context.hotspotsArmed?.()) {
          context.placeHotspot?.(point.lat, point.lon);
          return;
        }
        if (context.depositPlacing?.()) {
          context.placeDeposit?.(point.lat, point.lon);
          return;
        }
        if (state.regionLensArmed) {
          context.setRegionLensArmed?.(false);
          context.loadRegionAt?.(point.lat, point.lon);
          return;
        }
        if (state.climateExplainArmed) {
          context.setClimateExplainArmed?.(false);
          context.inspectMapCell?.(
            point.lat, point.lon, { explainClimate: true });
          return;
        }
        // Passive inspection opens on double-click so single clicks never pop open cards.
        selectMapPlace(point, mapMark(event));
      }

      function toolTakesClick() {
        return Boolean(state.atlasRectangleArmed || state.mapMeasureEnabled
            || typeof state.mapPickHandler === 'function'
            || context.hotspotsArmed?.() || context.depositPlacing?.()
            || state.regionLensArmed || state.climateExplainArmed);
      }

      function handleImageDblClick(event) {
        if (!state.activeWorldId || state.mapWasDragged) return;
        if ((event.timeStamp ?? Date.now()) - pressNotOpening < DOUBLE_CLICK_MS) return;
        const editor = context.mapEditor?.();
        if (editor && editor.activeTool !== 'view') return;
        if (toolTakesClick()) return;
        const point = mapPoint(event);
        if (!currentMapIsInspectable() || !point) return;
        openMapSelection(point, mapMark(event));
      }

      /* The selected place: a ring on the markers' layer (it takes no
         pointer, so the second click of a double-click reaches the map) and
         the readout's line saying how to open it. Focus moves to the map so
         Enter opens it. */
      function selectMapPlace(point, mark) {
        state.mapSelection = { lat: point.lat, lon: point.lon, mark: mark || null };
        showSelectionRing(state.mapSelection);
        const name = mark ? win.AtlasMapMarkReading?.text(mark) : '';
        if (elements.mapMouseCoords) {
          elements.mapMouseCoords.textContent = coordinateText(point,
            name ? t('{name} · Double-click to open', { name })
              : t('Double-click to open'));
          elements.mapMouseCoords.setAttribute?.('data-selection-hint', '');
          elements.mapMouseCoords.parentElement?.classList?.add('has-selection-hint');
        }
        const surface = viewport();
        if (surface && doc.activeElement !== surface
            && !doc.activeElement?.closest?.('input, textarea, select, [contenteditable="true"]')) {
          surface.focus?.({ preventScroll: true });
        }
      }

      function clearMapSelection() {
        state.mapSelection = null;
        showSelectionRing(null);
        elements.mapMouseCoords?.removeAttribute?.('data-selection-hint');
        elements.mapMouseCoords?.parentElement?.classList?.remove('has-selection-hint');
      }

      function showSelectionRing(selection) {
        const overlay = elements.mapPointOverlay;
        if (!overlay) return;
        overlay.querySelector?.('.map-selection-marker')?.remove?.();
        if (!selection) {
          if (!overlay.querySelector?.('.map-point-marker')) overlay.classList?.add('hidden');
          return;
        }
        overlay.insertAdjacentHTML?.('beforeend', `
          <g class="map-point-marker map-selection-marker" aria-hidden="true"
             data-lat="${Number(selection.lat)}" data-lon="${Number(selection.lon)}">
            <g class="plate-mark"><circle class="map-selection-ring" r="11"></circle></g>
          </g>`);
        overlay.classList?.remove('hidden');
        syncMapPointOverlay();
      }

      function openMapSelection(point, mark) {
        if (!point) return;
        const { lat, lon } = point;
        const selected = state.mapSelection;
        if (selected?.mapPoint && selected.lat === lat && selected.lon === lon) {
          context.inspectMapCell?.(lat, lon, selected.mapPoint);
          return;
        }
        if (!mark && state.activeLayer === 'natural_regions') {
          context.inspectMapCell?.(lat, lon, { openNaturalRegion: true });
          return;
        }
        if (mark?.place) {
          context.openMapPlace?.(mark.id);
          return;
        }
        if (mark) context.inspectMapCell?.(lat, lon, { selectionLabel: win.AtlasMapMarkReading.text(mark) });
        else context.inspectMapCell?.(lat, lon);
      }

      function closeCellInspector() {
        elements.cellInspector?.classList?.add('hidden');
        clearFocusMarker();
      }

      function clampPan() {
        const surface = viewport();
        const image = elements.activeMapImg;
        if (!surface || !image?.naturalWidth) return;
        const bounds = surface.getBoundingClientRect?.();
        const plate = geometry.geoRectInLayout?.(
          image, currentGeoFrame());
        if (!bounds || !plate) return;
        const next = workspace.clampPan?.({
          pan: state.mapPan,
          zoom: state.mapZoom,
          plateWidth: plate.width,
          plateHeight: plate.height,
          viewportWidth: bounds.width,
          viewportHeight: bounds.height,
        });
        if (next) state.mapPan = next;
      }

      /* `detail` asks the auto-detail scheduler to reconsider. A turn is not
         a reason to: it changes neither the zoom nor the size of the
         viewport, which are the only two things map detail is chosen from,
         so re-requesting a denser sheet on every move of a turn is a
         download bought for nothing. */
      function updateTransform({ detail = true, exactCentre = false, clearMarker = false } = {}) {
        if (clearMarker) clearFocusMarker();
        if (exactCentre) {
          laidOut = currentLayout();
          if (laidOut) laidOut.exactPan = state.mapPan;
        }
        const zoom = node('map-zoom-level');
        const level = Math.round(state.mapZoom * 100) + '%';
        if (zoom && zoom.textContent !== level) zoom.textContent = level;
        const transform = `translate(${state.mapPan.x}px, ${
          state.mapPan.y}px) scale(${state.mapZoom})`;
        const stage = elements.mapContainer || node('map-container');
        if (stage) stage.style.transform = transform;
        // Zoomed in, the plate's edges are mostly off screen and its drop
        // shadow is a blur as large as the zoomed plate, redrawn on every
        // frame of a zoom or pan: at 8x on a Retina screen it held a zoom
        // to some fifteen frames a second. The stylesheet drops it there.
        const close = state.mapZoom >= CLOSE_ZOOM;
        if (close !== closeMarked) {
          closeMarked = close;
          node('map-viewport')?.classList?.toggle('is-close-zoom', close);
        }
        wrap?.render?.();
        // The measuring overlay keeps its own transform: it is laid out at
        // its size on screen (map-measurement.js fitOverlay).
        if (elements.activeMapImg) elements.activeMapImg.style.transform = '';
        // The landmarks and numbered points are laid out at their size on
        // screen, and refitted when the zoom changes (deposits-layer.js
        // refits on cartovox:map-moved).
        if (letteringZoom !== state.mapZoom) {
          letteringZoom = state.mapZoom;
          context.syncMapLettering?.();
          syncMapPointOverlay();
        }
        repaintKeyboardCursor?.();
        if (detail) context.scheduleAutoMapDetail?.();
      }

      function cancelPendingFocus() {
        focusVersion += 1;
        if (pendingFocus && elements.activeMapImg?.removeEventListener) {
          elements.activeMapImg.removeEventListener('load', pendingFocus);
        }
        pendingFocus = null;
      }

      // Store the centre as a fraction of the fitted sheet so a saved view
      // survives a different window size or a higher-resolution drawing.
      function captureCamera() {
        const stage = elements.mapContainer;
        const image = elements.activeMapImg;
        const plate = image?.complete && geometry.geoRectInLayout?.(image, null);
        if (!stage || !plate?.width || !plate.height) return null;
        return {zoom: state.mapZoom,
          x: (stage.clientWidth / 2 - state.mapPan.x / state.mapZoom - plate.left) / plate.width,
          y: (stage.clientHeight / 2 - state.mapPan.y / state.mapZoom - plate.top) / plate.height};
      }

      function restoreCamera(camera) {
        const stage = elements.mapContainer;
        const image = elements.activeMapImg;
        const plate = image?.complete && geometry.geoRectInLayout?.(image, null);
        if (!stage || !plate?.width || !plate.height || !camera
            || ![camera.zoom, camera.x, camera.y].every(Number.isFinite)) return false;
        cancelPendingFocus();
        applyView({zoom: camera.zoom, pan: {
          x: (stage.clientWidth / 2 - plate.left - camera.x * plate.width) * camera.zoom,
          y: (stage.clientHeight / 2 - plate.top - camera.y * plate.height) * camera.zoom,
        }}, true);
        return true;
      }

      /* How far from the stage's centre a focused place must sit to be in
         the middle of the map that open side panels leave uncovered: a
         row's Show on map from a wide tool drawer (World facts) otherwise
         put the place, and its marker, under the drawer that asked for it,
         or under the World overview card on the other side. A bottom sheet
         (compact layout) covers no column, so nothing moves. */
      function drawerClearance(stage) {
        // The viewport, not the stage: the stage is the zoomed sheet.
        const doc = stage.ownerDocument;
        const view = doc?.getElementById?.('map-viewport');
        const whole = view?.getBoundingClientRect?.();
        if (!whole?.width) return 0;
        // A workbench docked beside the map (the Sculptor) narrows the stage
        // itself; a panel left of that narrower stage covers none of it. The
        // stage's laid-out box, not its zoomed one.
        const holder = stage.offsetParent?.getBoundingClientRect?.();
        const own = holder && stage.offsetWidth
          ? { left: holder.left + stage.offsetLeft, right: holder.left + stage.offsetLeft + stage.offsetWidth }
          : null;
        const from = own ? Math.max(whole.left, own.left) : whole.left;
        const to = own ? Math.min(whole.right, own.right) : whole.right;
        const box = to - from > 0
          ? { left: from, right: to, width: to - from, top: whole.top, height: whole.height } : whole;
        let left = 0;
        let right = 0;
        const panels = [...view.querySelectorAll(':scope > .world-tool-drawer:not(.hidden)'),
          doc.getElementById('world-context-panel'), doc.getElementById('world-planet')]
          .filter(Boolean);
        for (const panel of panels) {
          const rect = panel.getBoundingClientRect();
          if (!rect.width || rect.width > box.width * 0.7 || rect.height < box.height * 0.4
              || rect.right <= box.left || rect.left >= box.right
              || panel.ownerDocument.defaultView?.getComputedStyle?.(panel).display === 'none') continue;
          if (rect.left + rect.width / 2 < box.left + box.width / 2) {
            left = Math.max(left, rect.right - box.left);
          } else {
            right = Math.max(right, box.right - rect.left);
          }
        }
        // Too little left uncovered to aim at: centre on the whole map.
        if (box.width - left - right < 160) return 0;
        return (left - right) / 2;
      }

      function focusCoordinate(
        latitude, longitude, layer = 'relief', inspectCell = true, marker = null,
        inspectorOptions = undefined,
      ) {
        if (!state.activeWorldId) return;
        // A continent, region or disc map open: the place is shown on it
        // when it lies there, never on the World map hidden behind it
        // (continent-maps.js). A place off a continent or region map is
        // shown on the World map, the closer map closed first; a disc
        // world's disc is its map, so it is never left for its globe.
        const maps = globalThis.AtlasContinentMaps?.instance;
        const closer = maps?.isOpen?.() ? maps.current?.() : null;
        if (closer) {
          if (maps.focusPlace?.(latitude, longitude)) return;
          if (closer.disc) return;
          maps.close?.();
        }
        showFocusMarker(null);
        showFocusArea(null);
        const requestedView = state.mapCatalog?.find(view =>
          view.id === layer && view.available && view.inspectable !== false);
        const targetLayer = requestedView?.id || 'relief';
        const worldId = state.activeWorldId;
        cancelPendingFocus();
        const version = focusVersion;
        context.switchTab?.('studio');
        context.selectMapView?.(targetLayer, {preserveCamera: false});
        const focus = () => {
          pendingFocus = null;
          if (version !== focusVersion || state.activeWorldId !== worldId
              || state.activeLayer !== targetLayer) return;
          const stage = elements.mapContainer || node('map-container');
          const image = elements.activeMapImg;
          if (!stage || !image?.naturalWidth || !image.naturalHeight) return;
          const plate = geometry.geoRectInLayout?.(
            image, currentGeoFrame());
          const point = geometry.latLonToPoint?.(
            plate, latitude, longitude);
          if (!point) return;
          const next = workspace.focusPoint?.({
            zoom: state.mapZoom,
            point,
            stageWidth: stage.clientWidth,
            stageHeight: stage.clientHeight,
          });
          if (!next) return;
          state.mapZoom = next.zoom;
          state.mapPan = { x: next.pan.x + drawerClearance(stage), y: next.pan.y };
          clampPan();
          updateTransform();
          if (marker) showFocusMarker({ ...marker, latitude, longitude });
          if (inspectCell) {
            context.inspectMapCell?.(
              Number(latitude), Number(longitude), marker ? {
                ...inspectorOptions,
                selectionLabel: marker.label || '',
                selectionDetail: marker.detail || '',
              } : inspectorOptions);
          }
        };
        const image = elements.activeMapImg;
        if (image?.complete && image.naturalWidth) {
          requestFrame(focus);
        } else if (image?.addEventListener) {
          pendingFocus = focus;
          image.addEventListener('load', focus, { once: true });
        }
      }

      /* Frame a health finding's place and outline it (web/health-repairs.js
         says where and how close), in the map side panels leave clear. */
      function focusArea(place, layer = 'relief', options = {}) {
        const frameFor = globalThis.AtlasHealthRepairs?.frame;
        if (!state.activeWorldId || !frameFor || !place?.cells?.length || !place.bounds) return false;
        showFocusMarker(null);
        showFocusArea(null);
        const targetLayer = state.mapCatalog?.find(view => view.id === layer && view.available
          && view.inspectable !== false)?.id || 'relief';
        const worldId = state.activeWorldId;
        cancelPendingFocus();
        const version = focusVersion;
        context.switchTab?.('studio');
        context.selectMapView?.(targetLayer, {preserveCamera: false});
        const frame = () => {
          pendingFocus = null;
          if (version !== focusVersion || state.activeWorldId !== worldId
              || state.activeLayer !== targetLayer) return;
          const stage = elements.mapContainer || node('map-container');
          const image = elements.activeMapImg;
          if (!stage || !image?.naturalWidth) return;
          const plate = geometry.geoRectInLayout?.(image, currentGeoFrame());
          const aim = plate && frameFor(place, plate, stage, geometry);
          const next = aim && workspace.focusPoint?.({
            zoom: aim.zoom, minimumZoom: 1, maxZoom: 6, point: aim.point,
            stageWidth: stage.clientWidth, stageHeight: stage.clientHeight,
          });
          if (!next) return;
          state.mapZoom = next.zoom;
          state.mapPan = { x: next.pan.x + drawerClearance(stage), y: next.pan.y };
          clampPan();
          updateTransform();
          showFocusArea({place, label: options.label || ''});
          if (options.inspect) {
            const center = place.center || {latitude: aim.middle.lat, longitude: aim.middle.lon};
            context.inspectMapCell?.(Number(center.latitude), Number(center.longitude),
              options.inspectorOptions);
          }
        };
        const image = elements.activeMapImg;
        if (image?.complete && image.naturalWidth) {
          requestFrame(frame);
        } else if (image?.addEventListener) {
          pendingFocus = frame;
          image.addEventListener('load', frame, { once: true });
        }
        return true;
      }

      /* Frame a place on the World map as it is, a span of `spanDegrees`
         of latitude filling about two thirds of the stage's height (the
         Cataclysm Lab frames a woken volcano's reach). No layer change and
         no inspector: the tool that asks draws over the map itself. */
      function frameCoordinate(latitude, longitude, spanDegrees) {
        const stage = elements.mapContainer || node('map-container');
        const image = elements.activeMapImg;
        if (!stage || !image?.naturalWidth || !image.naturalHeight) return false;
        const plate = geometry.geoRectInLayout?.(image, currentGeoFrame());
        const point = plate && geometry.latLonToPoint?.(plate, latitude, longitude);
        if (!point || !(plate.height > 0)) return false;
        const span = Math.max(0.01, Math.min(180, Number(spanDegrees) || 10));
        const wanted = (stage.clientHeight * 0.66) / (plate.height * span / 180);
        const next = workspace.focusPoint?.({
          zoom: wanted, minimumZoom: 1, maxZoom: maxZoom(), point,
          stageWidth: stage.clientWidth, stageHeight: stage.clientHeight,
        });
        if (!next) return false;
        state.mapZoom = next.zoom;
        state.mapPan = { x: next.pan.x + drawerClearance(stage), y: next.pan.y };
        clampPan();
        updateTransform();
        return true;
      }

      const controller = Object.freeze({
        init,
        dispose,
        currentMapView,
        currentMapIsInspectable,
        currentGeoFrame,
        currentGeoRect,
        mapEventTargetsInterface,
        renderMapInteractionPoints,
        showFocusMarker,
        clearFocusMarker,
        syncMapPointOverlay,
        activateMapPoint,
        clampPan,
        updateTransform,
        focusCoordinate,
        focusArea,
        frameCoordinate,
        showFocusArea,
        cancelPendingFocus,
        captureCamera,
        restoreCamera,
        turnSheet,
        turnTo,
        setTurnArmed,
        toggleTurnArmed,
        turnArmed,
        turnableView,
        resetTurn,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, MAP_INTERFACE_SELECTOR, mapEventTargetsInterface, wheelZoomFactor };
  }));
