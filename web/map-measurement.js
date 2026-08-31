/* Atlas Studio transient great-circle measurement ownership. */
(function attachAtlasMapMeasurement(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapMeasurement = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function mapMeasurementModule() {
    'use strict';

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const geometry = context.mapGeometry || {};
      const displayUnit = context.displayUnit || (() => '—');
      const currentMapView = context.currentMapView || (() => null);
      const currentGeoFrame = context.currentGeoFrame || (() => null);
      const listeners = [];
      let initialized = false;

      function listen(target, type, handler, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler, options);
        listeners.push({ target, type, handler, options });
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        // The HUD participates in layout rediscovery and may be rehomed.
        // Delegate its three actions so the controls keep working even when
        // their node identity changes after a layout refresh.
        listen(doc, 'click', handleDocumentClick);
        listen(doc, 'keydown', handleKeydown);
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        for (const entry of listeners.splice(0)) {
          entry.target.removeEventListener?.(
            entry.type, entry.handler, entry.options);
        }
        if (state.mapMeasureEnabled) setEnabled(false);
      }

      function currentMapCanMeasure() {
        const view = currentMapView();
        return Boolean(
          state.activeWorldId && view && view.layout === 'world-map');
      }

      function activePlanetRadiusKm() {
        const world = state.activeWorldData || {};
        const candidates = [
          world.planet_radius_km,
          world.manifest?.resolved_config?.radius_km,
          world.summary?.planet?.radius_km,
        ];
        const radius = candidates.map(Number).find(
          value => Number.isFinite(value) && value > 0);
        return radius || null;
      }

      function formatMapDistance(distanceKm) {
        const value = Number(distanceKm);
        if (!Number.isFinite(value)) return '—';
        return displayUnit('distance-km', value, value < 10 ? 1 : 0, {
          fixed: value < 10,
        });
      }

      function defaultMapMouseHint() {
        const view = currentMapView();
        if (!state.activeWorldId) {
          return 'Preview only · generate this world for cell inspection';
        }
        if (view?.inspectable === false) {
          return 'Composite or illustrated sheet · cell inspection is unavailable';
        }
        return 'Hover for coordinates · click to inspect';
      }

      function measurementPointMarkup(point, plate, className) {
        const projected = geometry.latLonToPoint?.(
          { left: 0, top: 0, width: plate.width, height: plate.height },
          point.lat, point.lon);
        if (!projected) return '';
        return `<circle class="measure-point ${className}" cx="${projected.x.toFixed(3)}" `
          + `cy="${projected.y.toFixed(3)}" r="4.2"></circle>`;
      }

      function measurementSegmentsMarkup(
        points, plate, className, withShadow = false,
      ) {
        const local = {
          left: 0, top: 0, width: plate.width, height: plate.height,
        };
        return (geometry.greatCircleSegments?.(points) || []).map(segment => {
          const value = segment.map(point => {
            const projected = geometry.latLonToPoint?.(
              local, point.lat, point.lon);
            return projected
              ? `${projected.x.toFixed(3)},${projected.y.toFixed(3)}` : null;
          }).filter(Boolean).join(' ');
          if (!value) return '';
          const shadow = withShadow
            ? `<polyline class="measure-route-shadow" points="${value}"></polyline>`
            : '';
          return `${shadow}<polyline class="${className}" points="${value}"></polyline>`;
        }).join('');
      }

      function renderOverlay(plate) {
        const svg = elements.measureMapOverlay;
        if (!svg || !plate) return;
        const fixed = state.mapMeasurePoints || [];
        const preview = fixed.length && state.mapMeasureHover
          ? [fixed[fixed.length - 1], state.mapMeasureHover] : [];
        const route = measurementSegmentsMarkup(
          fixed, plate, 'measure-route-line', true);
        const live = measurementSegmentsMarkup(
          preview, plate, 'measure-route-preview');
        const points = fixed.map((point, index) => measurementPointMarkup(
          point, plate, index === 0 ? 'is-start' : '')).join('');
        const hover = state.mapMeasureHover
          ? measurementPointMarkup(
            state.mapMeasureHover, plate, 'is-hover') : '';
        svg.innerHTML = route + live + points + hover;
        const radius = activePlanetRadiusKm();
        const total = radius
          ? geometry.pathDistanceKm?.(fixed, radius) : null;
        svg.setAttribute?.(
          'aria-label', fixed.length > 1 && total != null
            ? `Measured route, ${formatMapDistance(total)} across ${fixed.length} points`
            : 'Measured great-circle route');
      }

      function syncOverlay() {
        const svg = elements.measureMapOverlay;
        const image = elements.activeMapImg;
        if (!svg || !image) return;
        const plate = geometry.geoRectInLayout?.(image, currentGeoFrame());
        if (!plate || !(plate.width > 0) || !(plate.height > 0)) return;
        svg.style.left = `${plate.left}px`;
        svg.style.top = `${plate.top}px`;
        svg.style.width = `${plate.width}px`;
        svg.style.height = `${plate.height}px`;
        svg.setAttribute?.(
          'viewBox', `0 0 ${plate.width.toFixed(3)} ${plate.height.toFixed(3)}`);
        renderOverlay(plate);
      }

      function updateUI() {
        const radius = activePlanetRadiusKm();
        const points = state.mapMeasurePoints || [];
        const fixedTotal = radius
          ? geometry.pathDistanceKm?.(points, radius) : null;
        const liveDistance = radius && points.length && state.mapMeasureHover
          ? geometry.greatCircleDistanceKm?.(
            points[points.length - 1], state.mapMeasureHover, radius)
          : 0;
        if (!radius) {
          if (elements.mapMeasureTotal) {
            elements.mapMeasureTotal.textContent =
              'Saved planet radius unavailable';
          }
          if (elements.mapMeasureDetail) {
            elements.mapMeasureDetail.textContent =
              'This world cannot be measured without its saved radius.';
          }
        } else if (!points.length) {
          if (elements.mapMeasureTotal) {
            elements.mapMeasureTotal.textContent =
              'Click the map to set the start';
          }
          if (elements.mapMeasureDetail) {
            elements.mapMeasureDetail.textContent =
              `${displayUnit('distance-km', radius, 0)} planet radius · Esc exits`;
          }
        } else {
          const previewTotal = Number(fixedTotal || 0)
            + Number(liveDistance || 0);
          if (elements.mapMeasureTotal) {
            elements.mapMeasureTotal.textContent = liveDistance
              ? `${formatMapDistance(previewTotal)} to pointer`
              : points.length === 1
                ? 'Start point set' : `${formatMapDistance(fixedTotal)} total`;
          }
          if (elements.mapMeasureDetail) {
            const pointLabel = `${points.length} fixed ${
              points.length === 1 ? 'point' : 'points'}`;
            const liveLabel = liveDistance
              ? ` · +${formatMapDistance(liveDistance)} live` : '';
            elements.mapMeasureDetail.textContent =
              `${pointLabel}${liveLabel} · ${displayUnit(
                'distance-km', radius, 0)} radius · Esc exits`;
          }
        }
        if (elements.btnMeasureUndo) {
          elements.btnMeasureUndo.disabled = !points.length;
        }
        if (elements.btnMeasureClear) {
          elements.btnMeasureClear.disabled = !points.length;
        }
      }

      function refreshVisibility() {
        const radius = activePlanetRadiusKm();
        const canPlace = currentMapCanMeasure();
        const enabled = Boolean(state.mapMeasureEnabled && radius);
        if (elements.btnMapMeasure) {
          elements.btnMapMeasure.disabled = !state.activeWorldId || !radius;
          elements.btnMapMeasure.setAttribute?.(
            'aria-disabled', String(elements.btnMapMeasure.disabled));
          elements.btnMapMeasure.setAttribute?.(
            'aria-pressed', String(enabled));
          elements.btnMapMeasure.textContent = enabled
            ? 'Measuring…' : 'Measure';
        }
        elements.mapMeasurePanel?.classList?.toggle('hidden', !enabled);
        elements.measureMapOverlay?.classList?.toggle(
          'hidden', !enabled || !canPlace);
        doc.getElementById?.('map-viewport')?.classList?.toggle(
          'is-measuring', enabled && canPlace);
        if (enabled) {
          updateUI();
          if (!canPlace) {
            if (elements.mapMeasureTotal) {
              elements.mapMeasureTotal.textContent =
                'Choose a whole-world map';
            }
            if (elements.mapMeasureDetail) {
              elements.mapMeasureDetail.textContent =
                'Measurement pauses on composite and illustrated sheets · Esc exits';
            }
            if (elements.mapMouseCoords) {
              elements.mapMouseCoords.textContent =
                'Choose a whole-world map to continue measuring';
            }
          }
        }
        syncOverlay();
      }

      function setEnabled(enabled) {
        const next = Boolean(
          enabled && state.activeWorldId && activePlanetRadiusKm());
        if (next && state.regionLensArmed) {
          context.setRegionLensArmed?.(false);
        }
        if (next && state.climateExplainArmed) {
          context.setClimateExplainArmed?.(false);
        }
        const editor = context.mapEditor?.();
        if (next && editor?.activeTool !== 'view') {
          doc.querySelector?.('.editor-tool-btn[data-tool="view"]')?.click?.();
        }
        if (!next || !state.mapMeasureEnabled) {
          state.mapMeasurePoints = [];
          state.mapMeasureHover = null;
        }
        state.mapMeasureEnabled = next;
        if (next && !currentMapCanMeasure()) context.selectMapView?.('relief');
        if (elements.mapMouseCoords) {
          elements.mapMouseCoords.textContent = next
            ? 'Click the map to set the measurement start'
            : defaultMapMouseHint();
        }
        refreshVisibility();
      }

      function setHover(point) {
        state.mapMeasureHover = point && state.mapMeasureEnabled ? point : null;
        updateUI();
        syncOverlay();
      }

      function addPoint(point) {
        if (!state.mapMeasureEnabled || !point) return;
        state.mapMeasurePoints.push({
          lat: Number(point.lat.toFixed(5)),
          lon: Number(point.lon.toFixed(5)),
        });
        state.mapMeasureHover =
          state.mapMeasurePoints[state.mapMeasurePoints.length - 1];
        elements.cellInspector?.classList?.add('hidden');
        updateUI();
        syncOverlay();
      }

      function handleToggle() {
        setEnabled(!state.mapMeasureEnabled);
      }

      function handleDocumentClick(event) {
        const button = event.target?.closest?.('button');
        if (!button) return;
        if (button.id === 'btn-map-measure') handleToggle();
        else if (button.id === 'btn-measure-undo') undoLastPoint();
        else if (button.id === 'btn-measure-clear') clearPoints();
      }

      function undoLastPoint() {
        state.mapMeasurePoints.pop();
        state.mapMeasureHover = null;
        updateUI();
        syncOverlay();
      }

      function clearPoints() {
        state.mapMeasurePoints = [];
        state.mapMeasureHover = null;
        updateUI();
        syncOverlay();
        if (elements.mapMouseCoords) {
          elements.mapMouseCoords.textContent =
            'Click the map to set the measurement start';
        }
      }

      function handleKeydown(event) {
        if (event.key !== 'Escape' || !state.mapMeasureEnabled) return;
        if (doc.querySelector?.('.modal-overlay:not(.hidden)')) return;
        setEnabled(false);
      }

      const controller = Object.freeze({
        init,
        dispose,
        currentMapCanMeasure,
        activePlanetRadiusKm,
        formatMapDistance,
        defaultMapMouseHint,
        measurementPointMarkup,
        measurementSegmentsMarkup,
        renderOverlay,
        syncOverlay,
        updateUI,
        refreshVisibility,
        setEnabled,
        setHover,
        addPoint,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));
