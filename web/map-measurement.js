/* CartoVox great-circle measurement ownership.

   One measurement is drawn at a time: the draft, kept in
   state.mapMeasurePoints exactly as it always was. Finishing it (Finish
   path, Enter, or Close shape) keeps it on the map as a saved measurement
   with its own colour and a label of its total, and the next click starts a
   new draft. Saved measurements are stored in latitude and longitude, so
   they follow every pan, zoom, projection and turn of the globe, and they
   are kept in the world folder, with browser migration/recovery copies, at most
   MAX_MEASUREMENTS of them. */
(function attachAtlasMapMeasurement(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapMeasurement = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function mapMeasurementModule() {
    'use strict';

    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    const Stores = typeof module !== 'undefined' && module.exports
      ? require('./map-measurement-store.js') : globalThis.AtlasMapMeasurementStore;

    const STORAGE_PREFIX = 'cartovox.mapMeasurements.v1.';
    const MAX_MEASUREMENTS = 50;
    const MAX_POINTS = 400;
    /* Readable over sea and land alike behind the route's dark shadow. The
       first is the tool's original brass, so a single measurement looks as
       it always did. */
    const PALETTE = Object.freeze([
      '#f2c86d', '#6cc4ff', '#ff8a96', '#74e3a6', '#c9a7ff', '#ffa25c',
    ]);

    /* The map HUD's resting line, saying where the world is centred when it
       has been turned away from its own meridian. It does not advertise a
       gesture: turning is a tool now, and a drag pans unless it is on. */
    function turnHint(text) {
      const projection = typeof globalThis !== 'undefined'
        ? globalThis.AtlasMapProjection : null;
      return projection?.turnHint ? projection.turnHint(text) : text;
    }

    function storageKey(worldId) {
      return `${STORAGE_PREFIX}${worldId}`;
    }

    function cleanPoint(point) {
      const lat = Number(point?.lat);
      const lon = Number(point?.lon);
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
      if (Math.abs(lat) > 90 || Math.abs(lon) > 540) return null;
      const wrapped = Math.abs(lon) > 180 ? ((lon + 180) % 360 + 360) % 360 - 180 : lon;
      return { lat, lon: wrapped };
    }

    /* A saved record read back from storage, or null when it is not one. A
       stored list is the author's data only in shape: anything that does
       not parse is dropped rather than trusted. */
    /* A pasted tab or line break, or half of a broken emoji pair, is not a
       printable name: the world file refuses it, and a refused save held
       every later measurement back. They become spaces (or go). */
    function cleanName(text) {
      if (typeof text !== 'string') return '';
      const printable = text.replace(/[\u0000-\u001f\u007f]+/g, ' ')
        .replace(/[\ud800-\udfff]/gu, '').replace(/ {2,}/g, ' ').trim();
      return Array.from(printable).slice(0, 60).join('').trim();
    }

    function cleanMeasurement(raw) {
      if (!raw || typeof raw !== 'object') return null;
      const id = typeof raw.id === 'string' && /^[\w-]{1,40}$/.test(raw.id)
        ? raw.id : null;
      const points = Array.isArray(raw.points)
        ? raw.points.slice(0, MAX_POINTS).map(cleanPoint).filter(Boolean) : [];
      const closed = raw.closed === true && points.length > 2;
      if (!id || points.length < 2) return null;
      const colour = Number.isInteger(raw.colour)
        && raw.colour >= 0 && raw.colour < PALETTE.length ? raw.colour : 0;
      const number = Number.isInteger(raw.number) && raw.number > 0
        ? raw.number : 1;
      const name = cleanName(raw.name);
      return { id, number, name, colour, closed, hidden: raw.hidden === true, points };
    }

    function cleanSaved(raw) {
      const items = [];
      const seen = new Set();
      for (const entry of Array.isArray(raw?.items) ? raw.items : []) {
        const item = cleanMeasurement(entry);
        if (!item || seen.has(item.id)) continue;
        seen.add(item.id);
        items.push(item);
      }
      const kept = items.slice(-MAX_MEASUREMENTS);
      const highest = kept.reduce((top, item) => Math.max(top, item.number), 0);
      const sequence = Number.isInteger(raw?.sequence) && raw.sequence >= highest
        ? raw.sequence : highest;
      return { sequence, items: kept };
    }

    /* The least-used colour, earliest first, so a new measurement never
       shares a colour while one is free. */
    function nextColour(items) {
      const counts = PALETTE.map(() => 0);
      for (const item of items || []) {
        if (counts[item.colour] != null) counts[item.colour] += 1;
      }
      const fewest = Math.min(...counts);
      return counts.indexOf(fewest);
    }

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const geometry = context.mapGeometry || {};
      const storage = context.storage || null;
      const displayUnit = context.displayUnit || (() => '—');
      const currentMapView = context.currentMapView || (() => null);
      const currentGeoFrame = context.currentGeoFrame || (() => null);
      const listeners = [];
      let initialized = false;
      let notice = '';
      let pausedDraft = null;
      // The saved measurements' markup, kept while only the draft's pointer
      // moves, and the list's, kept until something in it changes.
      let savedLayers = null;
      let listMarkup = null;
      let listNode = null;
      // The profile, viewshed and beacon readings (measure-tools.js), made
      // when that workspace script has loaded.
      let tools = null;
      const projectStore = context.fetch ? Stores.create({
        request: context.fetch, storage, key: storageKey, clean: cleanSaved,
        snapshot: () => ({ sequence: state.mapMeasureSequence || 0, items: state.mapMeasurements }),
        apply: saved => {
          state.mapMeasurements = saved.items;
          state.mapMeasureSequence = saved.sequence;
          savedLayers = null; listMarkup = null;
        },
        changed: () => render(),
      }) : null;

      if (!Array.isArray(state.mapMeasurements)) state.mapMeasurements = [];
      if (state.mapMeasureSelectedId === undefined) state.mapMeasureSelectedId = null;

      function listen(target, type, handler, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler, options);
        listeners.push({ target, type, handler, options });
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        // The HUD participates in layout rediscovery and may be rehomed.
        // Delegate its actions so the controls keep working even when
        // their node identity changes after a layout refresh.
        listen(doc, 'click', handleDocumentClick);
        listen(doc, 'keydown', handleKeydown);
        // A saved measurement's label is the one part of the overlay that
        // takes the pointer: pressing it selects, and must not start a pan.
        listen(elements.measureMapOverlay, 'mousedown', handleOverlayPress);
        listen(elements.measureMapOverlay, 'pointerdown', handleOverlayPress);
        listen(elements.measureMapOverlay, 'click', handleOverlayClick);
        // Stored in degrees, redrawn wherever the lens or the turn puts them.
        listen(doc, 'cartovox:projection-changed', handleLensChange);
        listen(doc, 'cartovox:map-turned', handleLensChange);
        listen(doc, 'cartovox:map-moved', handleMapMoved);
        listen(doc.defaultView, 'atlas:interface-language-changed', renderPausedDraft);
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
        if (pausedDraft) setPausedDraft(null);
        projectStore?.dispose();
      }

      // --- saved measurements ---------------------------------------------

      /* The saved list belongs to one world. Read it the first time that
         world is measured in, and again whenever the open world changes. */
      function ensureWorld() {
        const worldId = state.activeWorldId || null;
        if (state.mapMeasurementsWorldId === worldId) return;
        if (pausedDraft) setPausedDraft(null);
        state.mapMeasurementsWorldId = worldId;
        state.mapMeasureSelectedId = null;
        tools?.clear();
        state.mapMeasureSequence = 0;
        state.mapMeasureReopenable = null;
        state.mapMeasureDraftMeta = null;
        let saved = { sequence: 0, items: [] };
        if (worldId) {
          try {
            saved = cleanSaved(JSON.parse(storage?.getItem(storageKey(worldId)) || 'null'));
          } catch (_error) { saved = { sequence: 0, items: [] }; }
        }
        state.mapMeasurements = saved.items;
        state.mapMeasureSequence = saved.sequence;
        projectStore?.ensure(worldId);
      }

      function persist() {
        const worldId = state.mapMeasurementsWorldId;
        if (projectStore) { projectStore.save(worldId); return; }
        if (!worldId || !storage) return;
        try {
          if (!state.mapMeasurements.length) {
            storage.removeItem?.(storageKey(worldId));
            return;
          }
          storage.setItem(storageKey(worldId), JSON.stringify({
            sequence: state.mapMeasureSequence || 0,
            items: state.mapMeasurements.map(item => ({
              id: item.id, number: item.number, name: item.name,
              colour: item.colour, closed: item.closed, hidden: item.hidden,
              points: item.points,
            })),
          }));
        } catch (_error) { /* local persistence may be unavailable or full */ }
      }

      function measureTools() {
        if (!tools && globalThis.AtlasMeasureTools && context.fetch) {
          tools = globalThis.AtlasMeasureTools.create({
            document: doc, fetch: context.fetch,
            worldId: () => state.activeWorldId,
            redraw: () => {
              savedLayers = null;
              syncOverlay();
              syncInstruments(selectedMeasurement());
            },
            formatDistance: formatMapDistance, formatArea: formatMapArea,
            formatHeight: metres => displayUnit('length-m', metres, 0),
          });
        }
        return tools;
      }

      /* The instruments row. A viewshed can be read at any clicked point,
         so that one button always stands; what reads a measurement shows
         once one is selected, the tower's height while something will read
         with it, and Hide sight lines while there are lines to hide. Shown
         before any measurement, the whole row covered all but a strip of a
         phone's map. */
      function syncInstruments(selected) {
        const instruments = doc.getElementById?.('map-measure-instruments');
        if (instruments) {
          instruments.hidden = false;
          instruments.closest?.('.map-measure-panel')?.classList.add('has-instruments');
        }
        const armed = Boolean(state.mapMeasureSightArmed);
        doc.querySelectorAll?.('[data-measure-instrument]')?.forEach?.(button => {
          const kind = button.dataset.measureInstrument;
          if (kind === 'sight-here') {
            button.setAttribute?.('aria-pressed', armed ? 'true' : 'false');
          } else if (kind === 'hide') {
            button.hidden = !tools?.hasReadings?.();
          } else {
            button.disabled = !selected;
            button.hidden = !selected;
          }
        });
        const options = instruments?.querySelector?.('.map-measure-instrument-options');
        if (options) options.hidden = !selected && !armed;
      }

      function measurements() {
        ensureWorld();
        return state.mapMeasurements;
      }

      function findMeasurement(id) {
        return measurements().find(item => item.id === id) || null;
      }

      function editable() {
        ensureWorld();
        return !projectStore || Boolean(projectStore.status()?.ready);
      }

      function selectedMeasurement() {
        return state.mapMeasureSelectedId
          ? findMeasurement(state.mapMeasureSelectedId) : null;
      }

      function measurementName(item) {
        if (item.name) return item.name;
        return `${item.closed ? 'Shape' : 'Route'} ${item.number}`;
      }

      function draftColour() {
        const meta = state.mapMeasureDraftMeta;
        return meta ? meta.colour : nextColour(measurements());
      }

      /* Move the draft into the saved list and start an empty one. */
      function commitDraft(closed) {
        const list = measurements();
        if (projectStore && !projectStore.status()?.ready) return null;
        const points = (state.mapMeasurePoints || []).map(cleanPoint).filter(Boolean);
        const meta = state.mapMeasureDraftMeta;
        let number = meta?.number;
        let id = meta?.id;
        if (!id) {
          state.mapMeasureSequence = (state.mapMeasureSequence || 0) + 1;
          number = state.mapMeasureSequence;
          id = `m${number}`;
        }
        const item = {
          id, number, name: meta?.name || '', colour: draftColour(),
          closed: Boolean(closed), hidden: false, points,
        };
        list.push(item);
        notice = '';
        if (list.length > MAX_MEASUREMENTS) {
          const dropped = list.splice(0, list.length - MAX_MEASUREMENTS);
          notice = t('{name} removed · {count} are kept', { name: measurementName(dropped[0]), count: MAX_MEASUREMENTS });
        }
        state.mapMeasurePoints = [];
        state.mapMeasureHover = null;
        state.mapMeasureDraftMeta = null;
        state.mapMeasureSelectedId = item.id;
        state.mapMeasureReopenable = item.id;
        persist();
        return item;
      }

      function selectMeasurement(id) {
        const item = id ? findMeasurement(id) : null;
        state.mapMeasureSelectedId = item ? item.id : null;
        if (item?.hidden && editable()) { item.hidden = false; persist(); }
        render();
        return Boolean(item);
      }

      function deleteMeasurement(id) {
        if (!editable()) return false;
        const list = measurements();
        const index = list.findIndex(item => item.id === id);
        if (index < 0) return false;
        list.splice(index, 1);
        if (state.mapMeasureSelectedId === id) state.mapMeasureSelectedId = null;
        if (state.mapMeasureReopenable === id) state.mapMeasureReopenable = null;
        notice = '';
        persist();
        render();
        return true;
      }

      function setMeasurementHidden(id, hidden) {
        if (!editable()) return false;
        const item = findMeasurement(id);
        if (!item) return false;
        item.hidden = Boolean(hidden);
        if (item.hidden && state.mapMeasureSelectedId === id) {
          state.mapMeasureSelectedId = null;
        }
        persist();
        render();
        return true;
      }

      function renameMeasurement(id, name) {
        if (!editable()) return false;
        const item = findMeasurement(id);
        if (!item || typeof name !== 'string') return false;
        item.name = cleanName(name);
        persist();
        render();
        return true;
      }

      function requestRename(id) {
        const item = findMeasurement(id);
        const ask = context.requestTextInput
          || (typeof globalThis !== 'undefined' ? globalThis.requestTextInput : null);
        if (!item || typeof ask !== 'function') return;
        Promise.resolve(ask({
          title: 'Rename measurement',
          description: 'The name appears in the measurement list and on the map label.',
          initial: measurementName(item),
          confirmLabel: 'Rename',
        })).then(value => {
          if (value === null || value === undefined) return;
          renameMeasurement(id, String(value));
        });
      }

      function clearAll() {
        if (!editable()) return;
        const list = measurements();
        list.splice(0);
        state.mapMeasureSelectedId = null;
        state.mapMeasureReopenable = null;
        notice = '';
        persist();
        render();
      }

      /* No map undo reaches this tool, so wiping every saved measurement is
         asked first. */
      function requestClearAll() {
        const count = measurements().length;
        if (!count) return;
        Helpers.confirmThen(context.requestConfirmation, {
          eyebrow: 'Measure',
          title: count === 1
            ? 'Clear the measurement on this map?'
            : t('Clear all {count} measurements on this map?', { count }),
          description: 'They are removed from the measurements saved with this world.',
          confirmLabel: 'Clear all',
        }, clearAll);
      }

      // --- measuring ------------------------------------------------------

      function currentMapCanMeasure() {
        const view = currentMapView();
        return Boolean(
          state.activeWorldId && view && view.layout === 'world-map');
      }

      /* A globe's Measure follows a great circle. A flat sheet measures
         straight km; a disc measures on its own plane. */
      function measureShape() {
        const sheet = globalThis.AtlasFlatSheet;
        if (sheet && Number(sheet.width_km) > 0 && Number(sheet.height_km) > 0) return 'flat';
        const disc = state.activeWorldData?.region_world?.disc;
        if (disc && Number(disc.globe_radius_km) > 0) return 'disc';
        return 'globe';
      }

      function measureButtonTitle() {
        const shape = measureShape();
        if (shape === 'flat') return t('Measure straight distances');
        if (shape === 'disc') return t('Measure distances on the disc');
        return t('Measure great-circle distances');
      }

      function emptyRouteLabel() {
        const shape = measureShape();
        if (shape === 'flat') return t('Measured straight route');
        if (shape === 'disc') return t('Measured route on the disc');
        return t('Measured great-circle route');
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

      function measurementTotalText(item, radius) {
        if (!radius) return '—';
        if (item.closed) {
          return formatMapArea(geometry.sphericalPolygonAreaKm2?.(item.points, radius));
        }
        return formatMapDistance(geometry.pathDistanceKm?.(item.points, radius));
      }

      function defaultMapMouseHint() {
        const view = currentMapView();
        if (!state.activeWorldId) {
          return 'Preview only · generate this world for cell inspection';
        }
        if (view?.inspectable === false) {
          return 'No cell readings on this sheet';
        }
        return turnHint('Hover for coordinates');
      }

      function localPlate(plate) {
        return { left: 0, top: 0, width: plate.width, height: plate.height };
      }

      function measurementPointMarkup(point, plate, className) {
        const projected = geometry.latLonToPoint?.(
          localPlate(plate), point.lat, point.lon);
        if (!projected) return '';
        return `<circle class="measure-point ${className}" cx="${projected.x.toFixed(3)}" `
          + `cy="${projected.y.toFixed(3)}" r="4.2"></circle>`;
      }

      function measurementSegmentsMarkup(
        points, plate, className, withShadow = false,
      ) {
        const local = localPlate(plate);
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
      function measurementAreaMarkup(points, plate, closed) {
        if (!closed || points.length < 3) return '';
        const local = localPlate(plate);
        const ring = [];
        for (let index = 0; index < points.length; index += 1) {
          const from = points[index];
          const to = points[(index + 1) % points.length];
          const samples = geometry.sampleGreatCircle?.(from, to, 2) || [from];
          samples.forEach(sample => ring.push(sample));
        }
        // On a butterfly or the icosahedron the fill is clipped to each face
        // it reaches, up to the lobes' edges, never one ring over a gap.
        const lens = globalThis.AtlasMapProjection;
        const pieces = lens?.isActive?.() ? lens.activeRingPieces?.(ring.map(sample => [sample.lon, sample.lat])) : null;
        if (pieces) {
          return pieces.filter(piece => piece.length >= 3).map(piece => '<polygon class="measure-area-fill" points="'
            + piece.map(([x, y]) => `${(x * local.width).toFixed(3)},${(y * local.height).toFixed(3)}`).join(' ')
            + '"></polygon>').join('');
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

      function closedPath(points, closed) {
        return closed && points.length > 2 ? [...points, points[0]] : points;
      }

      function escapeText(value) {
        return String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;')
          .replace(/"/g, '&quot;');
      }

      /* One distance label per fixed leg, at the leg's midpoint. */
      function measurementLegLabelsMarkup(points, plate, radius) {
        if (!radius || points.length < 2) return '';
        const local = localPlate(plate);
        return points.slice(1).map((to, index) => {
          const from = points[index];
          const distance = geometry.greatCircleDistanceKm?.(from, to, radius);
          const samples = geometry.sampleGreatCircle?.(from, to, 2) || [];
          const middle = samples[Math.floor(samples.length / 2)];
          const projected = middle
            ? geometry.latLonToPoint?.(local, middle.lat, middle.lon) : null;
          if (distance == null || !projected) return '';
          return `<g transform="translate(${projected.x.toFixed(3)} ${projected.y.toFixed(3)})">`
            + '<g class="plate-mark"><text class="measure-leg-label" text-anchor="middle" y="-7">'
            + `${escapeText(formatMapDistance(distance))}</text></g></g>`;
        }).join('');
      }

      /* Where a shape's total sits: the mean of its corners on the sphere. */
      function sphericalCentre(points) {
        const radians = Math.PI / 180;
        let x = 0; let y = 0; let z = 0;
        for (const point of points) {
          const lat = Number(point.lat) * radians;
          const lon = Number(point.lon) * radians;
          x += Math.cos(lat) * Math.cos(lon);
          y += Math.cos(lat) * Math.sin(lon);
          z += Math.sin(lat);
        }
        const length = Math.hypot(x, y, z);
        if (!(length > 1e-9)) return points[0];
        return {
          lat: Math.asin(z / length) / radians,
          lon: Math.atan2(y, x) / radians,
        };
      }

      /* A saved measurement's label: its total in a small tag of its own
         colour, at the end of a route or in the middle of a shape. */
      function measurementTagMarkup(item, plate, radius, selected) {
        const anchor = item.closed
          ? sphericalCentre(item.points) : item.points[item.points.length - 1];
        const projected = anchor
          ? geometry.latLonToPoint?.(localPlate(plate), anchor.lat, anchor.lon) : null;
        if (!projected) return '';
        const total = measurementTotalText(item, radius);
        const text = item.name ? `${item.name} · ${total}` : total;
        const width = Math.round(text.length * 6.7 + 24);
        // Nine screen pixels off its anchor, at its size on screen.
        const lift = item.closed ? 9 : -9;
        return `<g class="measure-tag${selected ? ' is-selected' : ''}" `
          + `data-measure-id="${escapeText(item.id)}" `
          + `transform="translate(${projected.x.toFixed(3)} ${projected.y.toFixed(3)})" `
          + `style="--measure-colour:${PALETTE[item.colour]}">`
          + `<title>${escapeText(measurementName(item))}: ${escapeText(total)}</title>`
          + `<g class="plate-mark"><g transform="translate(0 ${lift})">`
          + `<rect class="measure-tag-box" x="${(-width / 2).toFixed(1)}" y="-17" `
          + `width="${width}" height="17" rx="3"></rect>`
          + `<circle class="measure-tag-swatch" cx="${(-width / 2 + 9).toFixed(1)}" `
          + `cy="-8.5" r="3.5"></circle>`
          + `<text class="measure-tag-text" x="${(-width / 2 + 17).toFixed(1)}" y="-4.6">`
          + `${escapeText(text)}</text></g></g></g>`;
      }

      function savedMeasurementMarkup(item, plate, radius) {
        const selected = item.id === state.mapMeasureSelectedId;
        const path = closedPath(item.points, item.closed);
        const points = item.points.map((point, index) => measurementPointMarkup(
          point, plate, index === 0 ? 'is-start' : '')).join('');
        return `<g class="measure-saved${selected ? ' is-selected' : ''}" `
          + `data-measure-id="${escapeText(item.id)}" `
          + `style="--measure-colour:${PALETTE[item.colour]}">`
          + measurementAreaMarkup(item.points, plate, item.closed)
          + measurementSegmentsMarkup(path, plate, 'measure-route-line', true)
          // A one-leg route's only leg is its total, already on its tag.
          + (selected && path.length > 2
            ? measurementLegLabelsMarkup(path, plate, radius) : '')
          + points + '</g>';
      }

      function renderOverlay(plate, options = {}) {
        const svg = elements.measureMapOverlay;
        if (!svg || !plate) return;
        const saved = measurements().filter(item => !item.hidden);
        const fixed = state.mapMeasurePoints || [];
        const closed = Boolean(state.mapMeasureClosed);
        const preview = fixed.length && state.mapMeasureHover && !closed
          ? [fixed[fixed.length - 1], state.mapMeasureHover] : [];
        const radius = activePlanetRadiusKm();
        // The selected measurement is drawn last, so it sits on top.
        const ordered = [
          ...saved.filter(item => item.id !== state.mapMeasureSelectedId),
          ...saved.filter(item => item.id === state.mapMeasureSelectedId),
        ];
        if (!options.reuseSaved || !savedLayers) {
          savedLayers = {
            routes: ordered.map(item => savedMeasurementMarkup(
              item, plate, radius)).join(''),
            tags: ordered.map(item => measurementTagMarkup(
              item, plate, radius, item.id === state.mapMeasureSelectedId)).join(''),
          };
        }
        if (!options.reuseSaved || savedLayers.tools === undefined) {
          const local = localPlate(plate);
          savedLayers.tools = measureTools()?.overlayMarkup(
            (lat, lon) => geometry.latLonToPoint?.(local, lat, lon)) || '';
        }
        const { routes: savedMarkup, tags } = savedLayers;
        const area = measurementAreaMarkup(fixed, plate, closed);
        const route = measurementSegmentsMarkup(
          closedPath(fixed, closed), plate, 'measure-route-line', true);
        const live = measurementSegmentsMarkup(
          preview, plate, 'measure-route-preview');
        const labels = measurementLegLabelsMarkup(closedPath(fixed, closed), plate, radius);
        const points = fixed.map((point, index) => measurementPointMarkup(
          point, plate, index === 0 ? 'is-start' : '')).join('');
        const hover = state.mapMeasureHover
          ? measurementPointMarkup(
            state.mapMeasureHover, plate, 'is-hover') : '';
        const draft = `<g class="measure-draft" `
          + `style="--measure-colour:${PALETTE[draftColour()]}">`
          + area + route + live + labels + points + hover + '</g>';
        svg.innerHTML = savedLayers.tools + savedMarkup + draft + tags;
        const total = radius
          ? geometry.pathDistanceKm?.(closedPath(fixed, closed), radius) : null;
        const areaKm2 = radius && closed
          ? geometry.sphericalPolygonAreaKm2?.(fixed, radius) : null;
        const others = saved.length
          ? ` · ${saved.length} saved ${saved.length === 1 ? 'measurement' : 'measurements'}`
          : '';
        svg.setAttribute?.(
          'aria-label', (areaKm2 != null
            ? `Measured shape, ${formatMapArea(areaKm2)} inside ${fixed.length} points`
            : fixed.length > 1 && total != null
              ? `Measured route, ${formatMapDistance(total)} across ${fixed.length} points`
              : emptyRouteLabel()) + others);
      }

      /* Laid out at its size on screen, so the line and its labels are
         drawn as sharp as the map at any zoom (map-geometry.js
         fitPlateOverlay); a zoom refits it without drawing it again. */
      function fitOverlay(plate) {
        geometry.fitPlateOverlay?.(elements.measureMapOverlay, plate, state.mapZoom);
      }

      function handleMapMoved() {
        const image = elements.activeMapImg;
        if (!image || (!state.mapMeasureEnabled && !measurements().length)) return;
        if (elements.measureMapOverlay?.classList?.contains('hidden')) return;
        const plate = geometry.geoRectInLayout?.(image, currentGeoFrame());
        if (plate && plate.width > 0 && plate.height > 0) fitOverlay(plate);
      }

      function syncOverlay(options) {
        const svg = elements.measureMapOverlay;
        const image = elements.activeMapImg;
        if (!svg || !image) return;
        // Hidden while the tool is off (refreshVisibility), which draws it
        // afresh when it shows it: reading the plate's box for a hidden
        // layer laid the whole page out five times as a world opened.
        if (svg.classList?.contains('hidden')) return;
        const plate = geometry.geoRectInLayout?.(image, currentGeoFrame());
        if (!plate || !(plate.width > 0) || !(plate.height > 0)) return;
        fitOverlay(plate);
        svg.setAttribute?.(
          'viewBox', `0 0 ${plate.width.toFixed(3)} ${plate.height.toFixed(3)}`);
        renderOverlay(plate, options?.reuseSaved ? { reuseSaved: true } : {});
      }

      function setCopy(total, detail) {
        if (elements.mapMeasureTotal) elements.mapMeasureTotal.textContent = total;
        const status = projectStore?.status();
        const saved = status ? status.error ? `${t('Not saved: {error}', { error: status.error })}${status.durable ? '' : ` · ${t('Copy kept in this tab only; keep it open.')}`}`
          : !status.ready ? t('Loading world measurements…') : status.saving || status.pending
            ? t('Saving to world…') : status.exists ? t('Saved in world folder') : t('World measurements ready') : '';
        if (elements.mapMeasureDetail) elements.mapMeasureDetail.textContent = detail + (saved ? ` · ${saved}` : '');
      }

      /* The selected saved measurement, read the way a finished path or a
         closed shape always was. */
      function selectedCopy(item, radius) {
        const points = item.points;
        const tail = `${state.mapMeasureReopenable === item.id ? ` · ${t('Undo reopens')}` : ''}`
          + ` · ${t('Delete removes · Esc exits')}`;
        if (item.closed) {
          const perimeter = geometry.pathDistanceKm?.([...points, points[0]], radius);
          const area = geometry.sphericalPolygonAreaKm2?.(points, radius);
          setCopy(area != null ? t('{area} inside the shape', { area: formatMapArea(area) }) : t('Shape closed'),
            t('{name} · {distance} around · {count} corners', {
              name: measurementName(item), distance: formatMapDistance(perimeter), count: points.length })
            + tail);
          return;
        }
        const total = geometry.pathDistanceKm?.(points, radius);
        const legs = points.slice(1).map((to, index) => Number(
          geometry.greatCircleDistanceKm?.(points[index], to, radius) || 0));
        const longest = legs.length > 1
          ? ` · ${t('longest leg {distance}', { distance: formatMapDistance(Math.max(...legs)) })}` : '';
        const legValues = { name: measurementName(item), points: points.length, count: legs.length };
        setCopy(t('{distance} total', { distance: formatMapDistance(total) }),
          (legs.length === 1 ? t('{name} · {points} points · {count} leg', legValues)
            : t('{name} · {points} points · {count} legs', legValues)) + `${longest}${tail}`);
      }

      function updateUI() {
        const radius = activePlanetRadiusKm();
        // A flat world has no radius: its plan measures say its size instead.
        const sheet = globalThis.AtlasFlatSheet || null;
        const points = state.mapMeasurePoints || [];
        const selected = selectedMeasurement();
        const saved = measurements();
        const fixedTotal = radius
          ? geometry.pathDistanceKm?.(points, radius) : null;
        const liveDistance = radius && points.length && state.mapMeasureHover
          ? geometry.greatCircleDistanceKm?.(
            points[points.length - 1], state.mapMeasureHover, radius)
          : 0;
        if (!radius) {
          setCopy(t('Saved planet radius unavailable'),
            t('This world cannot be measured without its saved radius.'));
        } else if (selected) {
          selectedCopy(selected, radius);
        } else if (!points.length) {
          setCopy(saved.length
            ? t('Click the map to start another measurement')
            : t('Click the map to set the start'),
          notice || (sheet ? t('World {width} × {height} · Esc exits', {
            width: displayUnit('distance-km', sheet.width_km, 0), height: displayUnit('distance-km', sheet.height_km, 0) })
            : t('{radius} planet radius · Esc exits', { radius: displayUnit('distance-km', radius, 0) })));
        } else {
          const previewTotal = Number(fixedTotal || 0)
            + Number(liveDistance || 0);
          setCopy(liveDistance
            ? t('{distance} to pointer', { distance: formatMapDistance(previewTotal) })
            : points.length === 1
              ? t('Start point set') : t('{distance} total', { distance: formatMapDistance(fixedTotal) }),
          (() => {
            const pointLabel = points.length === 1 ? t('1 fixed point')
              : t('{count} fixed points', { count: points.length });
            const liveLabel = liveDistance
              ? ` · ${t('+{distance} live', { distance: formatMapDistance(liveDistance) })}` : '';
            const closeHint = points.length > 2
              ? ` · ${t('Finish path, or Close shape for its area')}`
              : points.length === 2 ? ` · ${t('Finish path keeps the route')}` : '';
            return `${pointLabel}${liveLabel}${closeHint} · ${t('{radius} radius · Esc exits', {
              radius: displayUnit('distance-km', radius, 0) })}`;
          })());
        }
        const reopenable = !points.length && state.mapMeasureReopenable
          && findMeasurement(state.mapMeasureReopenable);
        if (elements.btnMeasureUndo) {
          elements.btnMeasureUndo.disabled = !points.length && !reopenable;
        }
        if (elements.btnMeasureClear) {
          elements.btnMeasureClear.disabled = !points.length;
        }
        const finish = elements.btnMeasureFinish
          || doc.getElementById?.('btn-measure-finish');
        if (finish) {
          finish.disabled = points.length < 2 || Boolean(projectStore && !projectStore.status()?.ready);
          finish.textContent = t('Finish path');
        }
        const close = elements.btnMeasureClose
          || doc.getElementById?.('btn-measure-close');
        if (close) {
          close.disabled = points.length < 3 || Boolean(projectStore && !projectStore.status()?.ready);
          close.textContent = t('Close shape');
        }
        renderList(radius);
        measureTools()?.select(selected);
        syncInstruments(selected);
        const status = projectStore?.status();
        const recovery = doc.getElementById?.('map-measure-recovery');
        if (recovery) recovery.hidden = !status || (!status.error && !status.recovery);
        const restore = doc.getElementById?.('btn-measure-recover');
        if (restore) restore.hidden = !status?.recovery || !status?.ready;
      }

      function renderList(radius) {
        const box = elements.mapMeasureSaved
          || doc.getElementById?.('map-measure-saved');
        const list = elements.mapMeasureList
          || doc.getElementById?.('map-measure-list');
        const clear = elements.btnMeasureClearAll
          || doc.getElementById?.('btn-measure-clear-all');
        const saved = measurements();
        if (box) {
          box.hidden = !saved.length;
          box.closest?.('.map-measure-panel')?.classList.toggle('has-saved', !box.hidden);
        }
        if (clear) clear.disabled = !saved.length || !editable();
        const count = elements.mapMeasureSavedCount
          || doc.getElementById?.('map-measure-saved-count');
        if (count) {
          count.textContent = saved.length === 1
            ? t('1 measurement on this map')
            : t('{count} measurements on this map', { count: saved.length });
        }
        if (!list) return;
        const markup = saved.map(item => {
          const name = escapeText(measurementName(item));
          const legs = item.closed ? item.points.length : item.points.length - 1;
          const selected = item.id === state.mapMeasureSelectedId;
          const total = escapeText(measurementTotalText(item, radius));
          return `<li class="map-measure-item${selected ? ' is-selected' : ''}${
            item.hidden ? ' is-hidden' : ''}" data-measure-id="${escapeText(item.id)}" `
            + `style="--measure-colour:${PALETTE[item.colour]}">`
            + `<button class="map-measure-pick" type="button" data-measure-action="select" `
            + `aria-pressed="${selected}" title="${escapeText(t('Select {name} and read its legs', { name: measurementName(item) }))}">`
            + '<span class="map-measure-swatch" aria-hidden="true"></span>'
            + `<span class="map-measure-name">${name}</span>`
            + `<span class="map-measure-sum">${total}</span>`
            + `<span class="map-measure-legs">${escapeText(legs === 1 ? t('1 leg') : t('{count} legs', { count: legs }))}</span>`
            + '</button>'
            + `<button class="map-measure-row-btn" type="button" data-measure-action="toggle" `
            + `aria-pressed="${!item.hidden}" aria-label="${escapeText(item.hidden ? t('Show {name}', { name: measurementName(item) }) : t('Hide {name}', { name: measurementName(item) }))}">`
            + `${escapeText(item.hidden ? t('Show') : t('Hide'))}</button>`
            + `<button class="map-measure-row-btn" type="button" data-measure-action="rename" aria-label="${escapeText(t('Rename {name}', { name: measurementName(item) }))}" data-i18n="Rename">Rename</button>`
            + `<button class="map-measure-row-btn is-delete" type="button" data-measure-action="delete" aria-label="${escapeText(t('Delete {name}', { name: measurementName(item) }))}" data-i18n="Delete">Delete</button></li>`;
        }).join('');
        // Rebuilt only when it reads differently, so a focused row button
        // survives the pointer moving over the map.
        if (markup !== listMarkup || list !== listNode) {
          list.innerHTML = markup;
          listMarkup = markup;
          listNode = list;
        }
      }

      function render() {
        updateUI();
        syncOverlay();
      }

      function refreshVisibility() {
        ensureWorld();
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
            ? t('Measuring…') : t('Measure');
          elements.btnMapMeasure.setAttribute?.('title', measureButtonTitle());
        }
        elements.mapMeasurePanel?.classList?.toggle('hidden', !enabled);
        elements.measureMapOverlay?.classList?.toggle(
          'hidden', !enabled || !canPlace);
        doc.getElementById?.('map-viewport')?.classList?.toggle(
          'is-measuring', enabled && canPlace);
        if (enabled) {
          updateUI();
          if (!canPlace) {
            setCopy(t('Choose a whole-world map'),
              t('Measurement pauses on composite and illustrated sheets · Esc exits'));
            if (elements.mapMouseCoords) {
              elements.mapMouseCoords.textContent =
                t('Choose a whole-world map to continue measuring');
            }
          }
        }
        syncOverlay();
      }

      function resetDraft() {
        state.mapMeasurePoints = [];
        state.mapMeasureHover = null;
        state.mapMeasureClosed = false;
        state.mapMeasureFinished = false;
        state.mapMeasureDraftMeta = null;
      }

      // Back leaves an unfinished route in memory on this sheet only.
      // Keep it out of both the live pointer state and the saved list.
      function setPausedDraft(draft) {
        if (draft === pausedDraft) return;
        pausedDraft = draft;
        renderPausedDraft();
      }

      function renderPausedDraft() {
        const strip = doc.querySelector?.('.map-measure-paused');
        if (!strip) return;
        strip.hidden = !pausedDraft;
        if (!pausedDraft) return;
        const count = pausedDraft.points.length;
        strip.querySelector('[data-paused-count]').textContent =
          t(count === 1 ? '{count} point' : '{count} points', { count });
      }

      function setEnabled(enabled, { pause = false } = {}) {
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
        // The draft is the only thing putting the tool away discards; saved
        // measurements stay with their world for the next time it is open.
        if (!next || !state.mapMeasureEnabled) {
          const resume = next && pausedDraft?.world === state.activeWorldId ? pausedDraft : null;
          // Other tools also release Measure while arming. A second release
          // must not erase the draft that the first one just put aside.
          if (next || state.mapMeasureEnabled) {
            setPausedDraft(pause && !next && state.mapMeasurePoints?.length
              ? { world: state.activeWorldId, points: state.mapMeasurePoints, meta: state.mapMeasureDraftMeta }
              : null);
          }
          resetDraft();
          if (resume) {
            state.mapMeasurePoints = resume.points;
            state.mapMeasureDraftMeta = resume.meta;
          }
          state.mapMeasureSelectedId = null;
          state.mapMeasureReopenable = null;
          state.mapMeasureSightArmed = false;
          notice = '';
        }
        state.mapMeasureEnabled = next;
        if (next && !currentMapCanMeasure()) context.selectMapView?.('relief');
        if (elements.mapMouseCoords) {
          elements.mapMouseCoords.textContent = next && !state.mapMeasurePoints?.length
            ? t('Click the map to set the measurement start')
            : defaultMapMouseHint();
        }
        refreshVisibility();
      }

      function setHover(point) {
        state.mapMeasureHover = point && state.mapMeasureEnabled
          ? point : null;
        updateUI();
        syncOverlay({ reuseSaved: true });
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

      /* Join the last corner to the first, keep the shape on the map with
         its area, and start a new draft. */
      function closeShape() {
        if (!state.mapMeasureEnabled || (state.mapMeasurePoints || []).length < 3) return false;
        if (!commitDraft(true)) return false;
        elements.cellInspector?.classList?.add('hidden');
        render();
        return true;
      }

      /* Keep an open route at its current points, with no closing edge and
         no area, and start a new draft. Undo reopens it. */
      function finishPath() {
        if (!state.mapMeasureEnabled
            || (state.mapMeasurePoints || []).length < 2) return false;
        if (!commitDraft(false)) return false;
        render();
        return true;
      }

      function addPoint(point) {
        if (!state.mapMeasureEnabled || !point) return;
        ensureWorld();
        // Armed by Viewshed at a click: this click is where the tower
        // stands, not a point of a measurement.
        if (state.mapMeasureSightArmed) {
          state.mapMeasureSightArmed = false;
          state.mapMeasureSelectedId = null;
          measureTools()?.sightAt({ lat: point.lat, lon: point.lon });
          render();
          return;
        }
        // A click on the map is about the draft again, not the selection.
        state.mapMeasureSelectedId = null;
        if (!(state.mapMeasurePoints || []).length) state.mapMeasureReopenable = null;
        if (nearFirstPoint(point)) { closeShape(); return; }
        if (!Array.isArray(state.mapMeasurePoints)) state.mapMeasurePoints = [];
        if (state.mapMeasurePoints.length >= MAX_POINTS) return;
        state.mapMeasurePoints.push({
          lat: Number(point.lat.toFixed(5)),
          lon: Number(point.lon.toFixed(5)),
        });
        state.mapMeasureHover =
          state.mapMeasurePoints[state.mapMeasurePoints.length - 1];
        elements.cellInspector?.classList?.add('hidden');
        render();
      }

      function handleToggle() {
        setEnabled(!state.mapMeasureEnabled);
      }

      function handleDocumentClick(event) {
        const button = event.target?.closest?.('button');
        if (!button) return;
        if (button.id === 'btn-map-measure') handleToggle();
        else if (button.dataset?.measureDraft === 'resume' && pausedDraft) {
          setEnabled(true);
          elements.btnMeasureUndo?.focus?.({ preventScroll: true });
        } else if (button.dataset?.measureDraft === 'discard') {
          setPausedDraft(null);
          doc.querySelector?.('#map-tools-menu > summary')?.focus?.({ preventScroll: true });
        } else if (button.id === 'btn-measure-undo') undoLastPoint();
        else if (button.id === 'btn-measure-clear') clearPoints();
        else if (button.id === 'btn-measure-close') closeShape();
        else if (button.id === 'btn-measure-finish') finishPath();
        else if (button.id === 'btn-measure-clear-all') requestClearAll();
        else if (button.id === 'btn-measure-retry') projectStore?.retry();
        else if (button.id === 'btn-measure-reload') Helpers.confirmThen(context.requestConfirmation, {
          eyebrow: 'Measure', title: 'Reload the world measurements?',
          description: 'Your unconfirmed browser copy is retained. Reload before resolving a save conflict.',
          confirmLabel: 'Reload',
        }, () => projectStore?.reload(state.activeWorldId));
        else if (button.id === 'btn-measure-recover') Helpers.confirmThen(context.requestConfirmation, {
          eyebrow: 'Measure', title: 'Use the browser measurement copy?',
          description: 'Replace this world’s measurement list with the recoverable copy kept in this browser.',
          confirmLabel: 'Use browser copy',
        }, () => projectStore?.recover());
        // The measure panel's own way off the map. The Tools button that
        // opened it is the same switch, but nothing on the panel said so.
        else if (button.id === 'btn-measure-done') setEnabled(false);
        else if (button.id === 'btn-measure-instruments') {
          const open = button.getAttribute('aria-expanded') !== 'true';
          button.setAttribute('aria-expanded', String(open));
          doc.getElementById?.('map-measure-panel')?.classList?.toggle('is-instruments-open', open);
        }
        else if (button.dataset?.measureInstrument) {
          const item = selectedMeasurement();
          const kind = button.dataset.measureInstrument;
          if (kind === 'sight-here') {
            state.mapMeasureSightArmed = !state.mapMeasureSightArmed;
            measureTools()?.prompt(state.mapMeasureSightArmed
              ? t('Click the map where the tower stands.') : '');
            render();
          } else if (kind === 'hide') measureTools()?.hideReadings();
          else if (item) {
            measureTools()?.run(kind, { ...item, name: measurementName(item) });
          }
        }
        else if (button.dataset?.measureAction) {
          const id = button.closest?.('[data-measure-id]')?.dataset?.measureId;
          const action = button.dataset.measureAction;
          if (!id) return;
          if (action === 'select') {
            selectMeasurement(state.mapMeasureSelectedId === id ? null : id);
          } else if (action === 'toggle') {
            setMeasurementHidden(id, !findMeasurement(id)?.hidden);
          } else if (action === 'rename') {
            requestRename(id);
          } else if (action === 'delete') {
            deleteMeasurement(id);
          }
        }
      }

      function handleLensChange() {
        if (state.mapMeasureEnabled) syncOverlay();
      }

      function overlayTag(event) {
        return event.target?.closest?.('.measure-tag[data-measure-id]') || null;
      }

      function handleOverlayPress(event) {
        if (overlayTag(event)) event.stopPropagation?.();
      }

      function handleOverlayClick(event) {
        const tag = overlayTag(event);
        if (!tag) return;
        event.stopPropagation?.();
        const id = tag.dataset?.measureId || tag.getAttribute?.('data-measure-id');
        selectMeasurement(state.mapMeasureSelectedId === id ? null : id);
      }

      /* Undo takes back the draft's last point. With no draft, it reopens
         the measurement finished last, as Undo always reopened a finished
         path or a closed shape. */
      function undoLastPoint() {
        const points = state.mapMeasurePoints || [];
        if (points.length) {
          points.pop();
        } else {
          if (!editable()) return;
          const item = state.mapMeasureReopenable
            && findMeasurement(state.mapMeasureReopenable);
          if (!item) return;
          const list = measurements();
          list.splice(list.indexOf(item), 1);
          state.mapMeasurePoints = item.points.map(point => ({ ...point }));
          state.mapMeasureDraftMeta = {
            id: item.id, number: item.number, name: item.name, colour: item.colour,
          };
          state.mapMeasureSelectedId = null;
          state.mapMeasureReopenable = null;
          persist();
        }
        state.mapMeasureHover = null;
        render();
      }

      function clearPoints() {
        resetDraft();
        render();
        if (elements.mapMouseCoords) {
          elements.mapMouseCoords.textContent =
            t('Click the map to set the measurement start');
        }
      }

      function typingTarget(event) {
        return event.target?.closest?.(
          'button, input, select, textarea, [contenteditable]');
      }

      function handleKeydown(event) {
        if (!state.mapMeasureEnabled || event.defaultPrevented) return;
        if (doc.querySelector?.('.modal-overlay:not(.hidden)')) return;
        if (event.target?.closest?.('.map-panel-menu, .map-panel-grip, .map-panel-resize')) return;
        if (event.key === 'Enter') {
          if (!typingTarget(event)) finishPath();
          return;
        }
        if (event.key === 'Delete' || event.key === 'Backspace') {
          const text = event.target?.closest?.(
            'input, select, textarea, [contenteditable]');
          if (text || !state.mapMeasureSelectedId) return;
          event.preventDefault?.();
          deleteMeasurement(state.mapMeasureSelectedId);
          return;
        }
        if (event.key !== 'Escape') return;
        setEnabled(false);
      }

      const controller = Object.freeze({
        init,
        dispose,
        flush: () => projectStore?.flush() || Promise.resolve(),
        reload: () => projectStore?.reload(state.activeWorldId) || Promise.resolve(),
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
        undoLastPoint,
        formatMapArea,
        measurements: () => measurements().map(item => ({
          ...item, name: measurementName(item), colour: PALETTE[item.colour],
          points: item.points.map(point => ({ ...point })),
        })),
        selectMeasurement,
        deleteMeasurement,
        setMeasurementHidden,
        renameMeasurement,
        clearAll: requestClearAll,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return {
      create,
      STORAGE_PREFIX,
      MAX_MEASUREMENTS,
      PALETTE,
      storageKey,
      cleanSaved,
      nextColour,
    };
  }));
