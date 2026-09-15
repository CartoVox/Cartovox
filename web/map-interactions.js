/* CartoVox flat-map viewport interaction ownership. */
(function attachAtlasMapInteractions(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapInteractions = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function mapInteractionsModule() {
    'use strict';

    const MAP_INTERFACE_SELECTOR = [
      '.map-fullscreen-toggle',
      '.cell-inspector',
      '.lore-marker',
      '.map-point-marker',
      '.lore-overlay-panel',
      '.lore-feature-card',
      '.region-explorer',
      '.climate-lab-panel',
      '.weather-year-panel',
      '.director-audit-panel',
      '.erosion-lab-panel',
      '.map-measure-panel',
      '.map-hud',
    ].join(', ');

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const geometry = context.mapGeometry || {};
      const workspace = context.mapWorkspace || {};
      const wrap = context.mapWrap || null;
      const escape = context.escapeHtml || (value => String(value ?? ''));
      const requestFrame = context.requestAnimationFrame
        || (callback => callback());
      const listeners = [];
      let initialized = false;
      let resizeObserver = null;
      let focusVersion = 0;
      let pendingFocus = null;
      let lastPlateWidth = 0;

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

      function init() {
        if (initialized) return controller;
        initialized = true;
        const image = elements.activeMapImg;
        const surface = viewport();
        if (image) image.draggable = false;
        listen(image, 'dragstart', preventNativeDrag);
        listen(image, 'load', syncMobileMapAspect);
        listen(image, 'load', handleResolutionRefresh);
        listen(win, 'resize', syncMobileMapAspect, { passive: true });
        listen(win, 'resize', handleDetailResize, { passive: true });
        listen(image, 'load', handleOverlaySync);
        listen(win, 'resize', handleOverlaySync, { passive: true });
        listen(doc, 'visibilitychange', handleOverlaySync);
        listen(surface, 'mousedown', handleMouseDown);
        listen(win, 'mouseup', handleMouseUp);
        listen(win, 'mousemove', handleWindowMouseMove);
        listen(surface, 'wheel', handleWheel, { passive: false });
        listen(elements.btnZoomIn, 'click', zoomIn);
        listen(elements.btnZoomOut, 'click', zoomOut);
        listen(elements.btnZoomReset, 'click', resetZoom);
        listen(image, 'mousemove', handleImageMouseMove);
        listen(image, 'mouseleave', handleImageMouseLeave);
        listen(image, 'click', handleImageClick);
        listen(elements.mapPointOverlay, 'pointerdown', event =>
          event.stopPropagation?.());
        listen(elements.mapPointOverlay, 'click', activateMapPoint);
        listen(elements.mapPointOverlay, 'keydown', event => {
          if (event.key !== 'Enter' && event.key !== ' ') return;
          event.preventDefault();
          activateMapPoint(event);
        });
        listen(elements.btnCloseCellInspector, 'click', closeCellInspector);
        const ResizeObserverClass = context.ResizeObserver;
        if (ResizeObserverClass && image) {
          resizeObserver = new ResizeObserverClass(handleOverlaySync);
          resizeObserver.observe(image);
        }
        syncMobileMapAspect();
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        cancelPendingFocus();
        for (const entry of listeners.splice(0).reverse()) {
          entry.target.removeEventListener?.(
            entry.type, entry.handler, entry.options);
        }
        resizeObserver?.disconnect?.();
        resizeObserver = null;
        state.isPanning = false;
        viewport()?.classList?.remove('is-panning');
      }

      function currentMapView() {
        return state.mapCatalog?.find(
          view => view.id === state.activeLayer) || null;
      }

      function currentMapIsInspectable() {
        const view = currentMapView();
        return Boolean(
          state.activeWorldId && view && view.inspectable !== false);
      }

      function currentGeoFrame() {
        return currentMapView()?.geo_frame || null;
      }

      function currentGeoRect() {
        return geometry.geoRectForImage?.(
          elements.activeMapImg, currentGeoFrame()) || null;
      }

      function mapEventTargetsInterface(event) {
        return Boolean(event.target?.closest?.(MAP_INTERFACE_SELECTOR));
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
        context.updateMapResolutionBadge?.();
      }

      function handleDetailResize() {
        context.scheduleAutoMapDetail?.();
      }

      function handleOverlaySync() {
        // The turned sheet is a background sized to the plate, so it has to
        // be re-laid whenever the plate moves -- a new map, a resize, a
        // return from a hidden tab.
        wrap?.adopt?.();
        context.syncMapOverlays?.();
        syncMapPointOverlay();
      }

      function renderMapInteractionPoints(view) {
        const overlay = elements.mapPointOverlay;
        if (!overlay) return;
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
             aria-label="${escape(point.label)}. ${escape(point.detail || '')}. Open details">
            <circle class="map-point-hit" r="20"></circle>
            <circle class="map-point-affordance" r="12"></circle>
            <text class="map-point-label" aria-hidden="true">${escape(
              point.number == null ? '' : point.number)}</text>
            <title>${escape(point.label)} — ${escape(point.detail || 'Open details')}</title>
          </g>`).join('') : '';
        if (visible) syncMapPointOverlay();
      }

      function syncMapPointOverlay() {
        const overlay = elements.mapPointOverlay;
        const image = elements.activeMapImg;
        if (!overlay || overlay.classList?.contains('hidden') || !image) return;
        const plate = geometry.geoRectInLayout?.(image, currentGeoFrame());
        if (!plate || !(plate.width > 0) || !(plate.height > 0)) return;
        overlay.style.left = `${plate.left}px`;
        overlay.style.top = `${plate.top}px`;
        overlay.style.width = `${plate.width}px`;
        overlay.style.height = `${plate.height}px`;
        overlay.setAttribute?.(
          'viewBox', `0 0 ${plate.width.toFixed(3)} ${plate.height.toFixed(3)}`);
        overlay.querySelectorAll?.('.map-point-marker').forEach(marker => {
          const fraction = geometry.latLonToFraction?.(
            Number(marker.dataset.lat), Number(marker.dataset.lon));
          if (!fraction) return;
          marker.setAttribute?.(
            'transform', `translate(${(fraction.x * plate.width).toFixed(3)} `
              + `${(fraction.y * plate.height).toFixed(3)})`);
        });
      }

      function activateMapPoint(event) {
        const marker = event.target?.closest?.('[data-map-point]');
        if (!marker) return;
        event.preventDefault?.();
        event.stopPropagation?.();
        elements.mapPointOverlay?.querySelectorAll?.('.map-point-marker')
          .forEach(candidate => {
            const active = candidate === marker;
            candidate.classList?.toggle?.('is-active', active);
            candidate.setAttribute?.('aria-pressed', String(active));
          });
        context.inspectMapCell?.(
          Number(marker.dataset.lat), Number(marker.dataset.lon), {
            focusSection: marker.dataset.inspectorSection || '',
            selectionLabel: marker.dataset.mapPointLabel || '',
            selectionDetail: marker.dataset.mapPointDetail || '',
          });
      }

      function handleMouseDown(event) {
        if (event.button !== 0 || mapEventTargetsInterface(event)) return;
        event.preventDefault();
        state.isPanning = true;
        state.mapWasDragged = false;
        state.panPointerStart = { x: event.clientX, y: event.clientY };
        state.panStart = {
          x: event.clientX - state.mapPan.x,
          y: event.clientY - state.mapPan.y,
        };
        viewport()?.classList?.add('is-panning');
      }

      function handleMouseUp() {
        state.isPanning = false;
        viewport()?.classList?.remove('is-panning');
      }

      function handleWindowMouseMove(event) {
        if (!state.isPanning) return;
        if (Math.hypot(
          event.clientX - state.panPointerStart.x,
          event.clientY - state.panPointerStart.y,
        ) > 5) {
          state.mapWasDragged = true;
        }
        // Sideways on a whole-world sheet turns the cylinder rather than
        // shoving the picture off the side of the viewport: the map runs on
        // for ever in both directions and every continent can be centred.
        if (wrap?.available?.() && state.mapZoom <= 1.001) {
          const moved = event.clientX - state.panPointerStart.x;
          state.panPointerStart.x = event.clientX;
          turnSheet(moved);
        } else {
          state.mapPan.x = event.clientX - state.panStart.x;
        }
        state.mapPan.y = event.clientY - state.panStart.y;
        clampPan();
        updateTransform();
      }

      /* Turn the sheet by a drag in screen pixels, then keep every overlay
         registered with where the degrees now are. */
      function turnSheet(pixels) {
        if (!wrap?.available?.()) return;
        const width = turnScaleWidth();
        if (!width) return;
        wrap.turnByPixels(pixels, width, state.mapZoom);
        context.syncMapOverlays?.();
        context.renderMapInteractionPoints?.(currentMapView());
        announceTurn();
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

      function announceTurn() {
        const readout = elements.mapMouseCoords;
        if (!readout || !wrap?.turned?.()) return;
        const centre = Math.round(wrap.centre());
        readout.textContent = centre
          ? `${Math.abs(centre)}°${centre > 0 ? 'E' : 'W'} at the centre · drag or scroll sideways to turn`
          : 'drag or scroll sideways to turn the world';
      }

      function handleWheel(event) {
        if (mapEventTargetsInterface(event)) return;
        event.preventDefault();
        // A sideways scroll -- two fingers on a trackpad, or shift and a
        // wheel -- turns the world. Plain vertical scroll still zooms, which
        // is the gesture this map has always had.
        const sideways = event.shiftKey
          ? event.deltaY : (event.deltaX || 0);
        if (wrap?.available?.() && Math.abs(sideways)
            > Math.abs(event.shiftKey ? 0 : event.deltaY)) {
          turnSheet(-sideways);
          return;
        }
        const rect = viewport()?.getBoundingClientRect?.();
        if (!rect) return;
        const point = {
          x: event.clientX - rect.left - rect.width / 2,
          y: event.clientY - rect.top - rect.height / 2,
        };
        const next = workspace.zoomAround?.({
          zoom: state.mapZoom,
          pan: state.mapPan,
          point,
          factor: event.deltaY < 0 ? 1.15 : 0.87,
        });
        applyView(next, true);
      }

      function zoomIn() {
        applyView(workspace.zoomBy?.({
          zoom: state.mapZoom, pan: state.mapPan, factor: 1.25,
        }));
      }

      function zoomOut() {
        applyView(workspace.zoomBy?.({
          zoom: state.mapZoom, pan: state.mapPan, factor: 0.8,
        }));
      }

      function resetZoom() {
        applyView(workspace.resetView?.());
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

      function applyView(next, shouldClamp = false) {
        if (!next) return;
        state.mapZoom = next.zoom;
        state.mapPan = next.pan;
        if (shouldClamp) clampPan();
        updateTransform();
      }

      function mapPoint(event) {
        return geometry.pointToLatLon?.(
          currentGeoRect(), event.clientX, event.clientY, { slack: 1 }) || null;
      }

      function coordinateText(point, action) {
        const lon = Number(point.lon).toFixed(1);
        const lat = Number(point.lat).toFixed(1);
        const ns = Number(lat) >= 0 ? 'N' : 'S';
        const ew = Number(lon) >= 0 ? 'E' : 'W';
        return `${Math.abs(Number(lat))}°${ns} ${
          Math.abs(Number(lon))}°${ew} · ${action}`;
      }

      function handleImageMouseMove(event) {
        if (state.mapMeasureEnabled) {
          const point = context.currentMapCanMeasure?.()
            ? mapPoint(event) : null;
          context.setMapMeasureHover?.(point);
          if (!elements.mapMouseCoords) return;
          if (!point) {
            elements.mapMouseCoords.textContent = context.currentMapCanMeasure?.()
              ? 'Move onto the map · click to add a measurement point'
              : 'Choose a whole-world map to continue measuring';
            return;
          }
          elements.mapMouseCoords.textContent =
            coordinateText(point, 'click to add point');
          return;
        }
        if (!elements.mapMouseCoords) return;
        if (state.climateExplainArmed) {
          elements.mapMouseCoords.textContent =
            'Choose a map cell to explain its climate';
          return;
        }
        if (state.regionLensArmed) {
          elements.mapMouseCoords.textContent =
            'Choose the centre of the regional lens';
          return;
        }
        if (!currentMapIsInspectable()) {
          elements.mapMouseCoords.textContent = state.activeWorldId
            ? 'Composite or illustrated sheet · cell inspection is unavailable'
            : 'Preview only · generate this world for cell inspection';
          return;
        }
        const point = mapPoint(event);
        elements.mapMouseCoords.textContent = point
          ? coordinateText(point, 'click to inspect')
          : 'Move onto the map · click to inspect';
      }

      function handleImageMouseLeave() {
        if (!state.mapMeasureEnabled) return;
        context.setMapMeasureHover?.(null);
        if (elements.mapMouseCoords) {
          elements.mapMouseCoords.textContent = context.currentMapCanMeasure?.()
            ? 'Move onto the map · click to add a measurement point'
            : 'Choose a whole-world map to continue measuring';
        }
      }

      function handleImageClick(event) {
        if (state.mapWasDragged || !state.activeWorldId) return;
        const editor = context.mapEditor?.();
        if (editor && editor.activeTool !== 'view') return;
        const point = mapPoint(event);
        if (state.mapMeasureEnabled) {
          if (context.currentMapCanMeasure?.() && point) {
            context.addMapMeasurePoint?.(point);
          }
          return;
        }
        if (!currentMapIsInspectable() || !point) return;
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
        if (state.activeLayer === 'natural_regions') {
          context.inspectMapCell?.(
            point.lat, point.lon, { openNaturalRegion: true });
          return;
        }
        context.inspectMapCell?.(point.lat, point.lon);
      }

      function closeCellInspector() {
        elements.cellInspector?.classList?.add('hidden');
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

      function updateTransform() {
        const transform = `translate(${state.mapPan.x}px, ${
          state.mapPan.y}px) scale(${state.mapZoom})`;
        const stage = elements.mapContainer || node('map-container');
        if (stage) stage.style.transform = transform;
        wrap?.render?.();
        if (elements.activeMapImg) elements.activeMapImg.style.transform = '';
        if (elements.measureMapOverlay) {
          elements.measureMapOverlay.style.transform = '';
        }
        if (elements.loreMapOverlay) {
          elements.loreMapOverlay.style.transform = '';
        }
        context.scheduleAutoMapDetail?.();
      }

      function cancelPendingFocus() {
        focusVersion += 1;
        if (pendingFocus && elements.activeMapImg?.removeEventListener) {
          elements.activeMapImg.removeEventListener('load', pendingFocus);
        }
        pendingFocus = null;
      }

      function focusCoordinate(
        latitude, longitude, layer = 'relief', inspectCell = true,
      ) {
        if (!state.activeWorldId) return;
        const requestedView = state.mapCatalog?.find(view =>
          view.id === layer && view.available && view.inspectable !== false);
        const targetLayer = requestedView?.id || 'relief';
        const worldId = state.activeWorldId;
        cancelPendingFocus();
        const version = focusVersion;
        context.switchTab?.('studio');
        context.selectMapView?.(targetLayer);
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
          state.mapPan = next.pan;
          clampPan();
          updateTransform();
          if (inspectCell) {
            context.inspectMapCell?.(
              Number(latitude), Number(longitude));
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

      const controller = Object.freeze({
        init,
        dispose,
        currentMapView,
        currentMapIsInspectable,
        currentGeoFrame,
        currentGeoRect,
        mapEventTargetsInterface,
        renderMapInteractionPoints,
        syncMapPointOverlay,
        activateMapPoint,
        clampPan,
        updateTransform,
        focusCoordinate,
        cancelPendingFocus,
        turnSheet,
        turnTo,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, MAP_INTERFACE_SELECTOR };
  }));
