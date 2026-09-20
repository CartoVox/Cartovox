/* CartoVox transient great-circle measurement ownership. */
(function attachAtlasMapMeasurement(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapMeasurement = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function mapMeasurementModule() {
    'use strict';

    /* The map HUD's resting line, saying where the world is centred when it
       has been turned away from its own meridian. It does not advertise a
       gesture: turning is a tool now, and a drag pans unless it is on. */
    function turnHint(text) {
      const projection = typeof globalThis !== 'undefined'
        ? globalThis.AtlasMapProjection : null;
      return projection?.turnHint ? projection.turnHint(text) : text;
    }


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

      function formatMapArea(areaKm2) {
        const value = Number(areaKm2);
        if (!Number.isFinite(value)) return '—';
        return displayUnit('area-km2', value, value < 100 ? 1 : 0, {
          fixed: value < 100,
        });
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
        return turnHint('Hover for coordinates');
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

      /* A closed shape's fill, in plate units: every edge sampled along
         its great circle. A shape that crosses the antimeridian is drawn
         as lines only; the fill would wrap the wrong way round. */
      function measurementAreaMarkup(points, plate) {
        if (!state.mapMeasureClosed || points.length < 3) return '';
        const local = { left: 0, top: 0, width: plate.width, height: plate.height };
        const ring = [];
        for (let index = 0; index < points.length; index += 1) {
          const from = points[index];
          const to = points[(index + 1) % points.length];
          const samples = geometry.sampleGreatCircle?.(from, to, 2) || [from];
          samples.forEach(sample => ring.push(sample));
        }
        for (let index = 1; index < ring.length; index += 1) {
          if (Math.abs(Number(ring[index].lon) - Number(ring[index - 1].lon)) > 180) return '';
        }
        const value = ring.map(sample => {
          const projected = geometry.latLonToPoint?.(local, sample.lat, sample.lon);
          return projected ? `${projected.x.toFixed(3)},${projected.y.toFixed(3)}` : null;
        }).filter(Boolean).join(' ');
        return value ? `<polygon class="measure-area-fill" points="${value}"></polygon>` : '';
      }

      function closedPath(points) {
        return state.mapMeasureClosed && points.length > 2
          ? [...points, points[0]] : points;
      }

      function escapeText(value) {
        return String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;');
      }

      /* One distance label per fixed leg, at the leg's midpoint. */
      function measurementLegLabelsMarkup(points, plate, radius) {
        if (!radius || points.length < 2) return '';
        const local = { left: 0, top: 0, width: plate.width, height: plate.height };
        return points.slice(1).map((to, index) => {
          const from = points[index];
          const distance = geometry.greatCircleDistanceKm?.(from, to, radius);
          const samples = geometry.sampleGreatCircle?.(from, to, 2) || [];
          const middle = samples[Math.floor(samples.length / 2)];
          const projected = middle
            ? geometry.latLonToPoint?.(local, middle.lat, middle.lon) : null;
          if (distance == null || !projected) return '';
          return `<text class="measure-leg-label" text-anchor="middle" `
            + `x="${projected.x.toFixed(3)}" y="${(projected.y - 7).toFixed(3)}">`
            + `${escapeText(formatMapDistance(distance))}</text>`;
        }).join('');
      }

      function renderOverlay(plate) {
        const svg = elements.measureMapOverlay;
        if (!svg || !plate) return;
        const fixed = state.mapMeasurePoints || [];
        const settled = state.mapMeasureClosed || state.mapMeasureFinished;
        const preview = fixed.length && state.mapMeasureHover && !settled
          ? [fixed[fixed.length - 1], state.mapMeasureHover] : [];
        const radius = activePlanetRadiusKm();
        const area = measurementAreaMarkup(fixed, plate);
        const route = measurementSegmentsMarkup(
          closedPath(fixed), plate, 'measure-route-line', true);
        const live = measurementSegmentsMarkup(
          preview, plate, 'measure-route-preview');
        const labels = measurementLegLabelsMarkup(closedPath(fixed), plate, radius);
        const points = fixed.map((point, index) => measurementPointMarkup(
          point, plate, index === 0 ? 'is-start' : '')).join('');
        const hover = state.mapMeasureHover
          ? measurementPointMarkup(
            state.mapMeasureHover, plate, 'is-hover') : '';
        svg.innerHTML = area + route + live + labels + points + hover;
        const total = radius
          ? geometry.pathDistanceKm?.(closedPath(fixed), radius) : null;
        const areaKm2 = radius && state.mapMeasureClosed
          ? geometry.sphericalPolygonAreaKm2?.(fixed, radius) : null;
        svg.setAttribute?.(
          'aria-label', areaKm2 != null
            ? `Measured shape, ${formatMapArea(areaKm2)} inside ${fixed.length} points`
            : fixed.length > 1 && total != null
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
        } else if (state.mapMeasureClosed && points.length > 2) {
          const perimeter = geometry.pathDistanceKm?.(
            [...points, points[0]], radius);
          const area = geometry.sphericalPolygonAreaKm2?.(points, radius);
          if (elements.mapMeasureTotal) {
            elements.mapMeasureTotal.textContent = area != null
              ? `${formatMapArea(area)} inside the shape` : 'Shape closed';
          }
          if (elements.mapMeasureDetail) {
            elements.mapMeasureDetail.textContent =
              `${formatMapDistance(perimeter)} around · ${points.length} corners · Undo reopens · Esc exits`;
          }
        } else if (state.mapMeasureFinished && points.length > 1) {
          const legs = points.slice(1).map((to, index) => Number(
            geometry.greatCircleDistanceKm?.(points[index], to, radius) || 0));
          if (elements.mapMeasureTotal) {
            elements.mapMeasureTotal.textContent =
              `${formatMapDistance(fixedTotal)} total`;
          }
          if (elements.mapMeasureDetail) {
            const longest = legs.length > 1
              ? ` · longest leg ${formatMapDistance(Math.max(...legs))}` : '';
            elements.mapMeasureDetail.textContent =
              `${points.length} points · ${legs.length} ${
                legs.length === 1 ? 'leg' : 'legs'}${longest} · Undo reopens · Esc exits`;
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
            const closeHint = points.length > 2
              ? ' · Finish path, or Close shape for its area'
              : points.length === 2 ? ' · Finish path locks the route' : '';
            elements.mapMeasureDetail.textContent =
              `${pointLabel}${liveLabel}${closeHint} · ${displayUnit(
                'distance-km', radius, 0)} radius · Esc exits`;
          }
        }
        if (elements.btnMeasureUndo) {
          elements.btnMeasureUndo.disabled = !points.length;
        }
        if (elements.btnMeasureClear) {
          elements.btnMeasureClear.disabled = !points.length;
        }
        const settled = Boolean(state.mapMeasureClosed || state.mapMeasureFinished);
        const finish = elements.btnMeasureFinish
          || doc.getElementById?.('btn-measure-finish');
        if (finish) {
          finish.disabled = points.length < 2 || settled;
          finish.textContent = state.mapMeasureFinished ? 'Path finished' : 'Finish path';
        }
        const close = elements.btnMeasureClose
          || doc.getElementById?.('btn-measure-close');
        if (close) {
          close.disabled = points.length < 3 || settled;
          close.textContent = state.mapMeasureClosed ? 'Shape closed' : 'Close shape';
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
          state.mapMeasureClosed = false;
          state.mapMeasureFinished = false;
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
        state.mapMeasureHover = point && state.mapMeasureEnabled
          && !state.mapMeasureClosed && !state.mapMeasureFinished
          ? point : null;
        updateUI();
        syncOverlay();
      }

      /* Clicking back on the first corner closes the shape. */
      function nearFirstPoint(point) {
        const first = state.mapMeasurePoints?.[0];
        if (!first || state.mapMeasurePoints.length < 3) return false;
        const radius = activePlanetRadiusKm();
        const distance = radius
          ? geometry.greatCircleDistanceKm?.(first, point, radius) : null;
        if (distance == null) return false;
        return distance <= Math.max(60, radius * 0.006);
      }

      function closeShape() {
        if (!state.mapMeasureEnabled || (state.mapMeasurePoints || []).length < 3) return false;
        state.mapMeasureClosed = true;
        state.mapMeasureFinished = false;
        state.mapMeasureHover = null;
        elements.cellInspector?.classList?.add('hidden');
        updateUI();
        syncOverlay();
        return true;
      }

      /* Lock an open route at its current points: no closing edge, no area,
         and the pointer stops extending it. Undo reopens it. */
      function finishPath() {
        if (!state.mapMeasureEnabled || state.mapMeasureClosed
            || (state.mapMeasurePoints || []).length < 2) return false;
        state.mapMeasureFinished = true;
        state.mapMeasureHover = null;
        updateUI();
        syncOverlay();
        return true;
      }

      function addPoint(point) {
        if (!state.mapMeasureEnabled || !point) return;
        if (state.mapMeasureClosed || state.mapMeasureFinished) return;
        if (nearFirstPoint(point)) { closeShape(); return; }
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
        else if (button.id === 'btn-measure-close') closeShape();
        else if (button.id === 'btn-measure-finish') finishPath();
        // The measure panel's own way off the map. The Tools button that
        // opened it is the same switch, but nothing on the panel said so.
        else if (button.id === 'btn-measure-done') setEnabled(false);
      }

      function undoLastPoint() {
        if (state.mapMeasureFinished) {
          state.mapMeasureFinished = false;
        } else if (state.mapMeasureClosed) {
          state.mapMeasureClosed = false;
        } else {
          state.mapMeasurePoints.pop();
        }
        state.mapMeasureHover = null;
        updateUI();
        syncOverlay();
      }

      function clearPoints() {
        state.mapMeasurePoints = [];
        state.mapMeasureHover = null;
        state.mapMeasureClosed = false;
        state.mapMeasureFinished = false;
        updateUI();
        syncOverlay();
        if (elements.mapMouseCoords) {
          elements.mapMouseCoords.textContent =
            'Click the map to set the measurement start';
        }
      }

      function handleKeydown(event) {
        if (!state.mapMeasureEnabled) return;
        if (doc.querySelector?.('.modal-overlay:not(.hidden)')) return;
        if (event.key === 'Enter') {
          const typing = event.target?.closest?.(
            'button, input, select, textarea, [contenteditable]');
          if (!typing) finishPath();
          return;
        }
        if (event.key !== 'Escape') return;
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
        closeShape,
        finishPath,
        formatMapArea,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));
