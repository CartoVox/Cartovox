/* Atlas Studio flat-map viewport interaction ownership. */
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
      '.lore-overlay-panel',
      '.lore-feature-card',
      '.region-explorer',
      '.climate-lab-panel',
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
      const requestFrame = context.requestAnimationFrame
        || (callback => callback());
      const listeners = [];
      let initialized = false;
      let resizeObserver = null;
      let focusVersion = 0;
      let pendingFocus = null;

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
          surface.style.aspectRatio =
            `${image.naturalWidth} / ${image.naturalHeight}`;
        } else {
          surface.style.removeProperty?.('aspect-ratio');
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
        context.syncMapOverlays?.();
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
        state.mapPan.x = event.clientX - state.panStart.x;
        state.mapPan.y = event.clientY - state.panStart.y;
        clampPan();
        updateTransform();
      }

      function handleWheel(event) {
        if (mapEventTargetsInterface(event)) return;
        event.preventDefault();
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
        clampPan,
        updateTransform,
        focusCoordinate,
        cancelPendingFocus,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, MAP_INTERFACE_SELECTOR };
  }));
