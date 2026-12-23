/* CartoVox hover readings: what is under the pointer, and why.

   On the Köppen, wind, biome, temperature, rainfall and relief maps the
   coordinate chip gains a reading of the cell the pointer is over -- the
   class and the cause of it, the wind and its belt, the biome, the value.
   The reading comes from one light endpoint that looks the cell up in the
   saved fields; it is cached per cell, so sweeping the map costs one
   request per cell touched, not per movement. Nothing here changes what
   a click does. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapHoverReading = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  const measure = (kind, value, digits, options = {}) => Units.format(kind, value, { digits, ...options });
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  const THROTTLE_MS = 90;
  const CACHE_LIMIT = 600;

  /* Which maps get a reading, and which part of the reading they show. */
  const LAYERS = Object.freeze({
    koppen: 'koppen', species_ranges: 'species',
    wind_midwinter: 'wind', wind_spring: 'wind', wind_midsummer: 'wind', wind_autumn: 'wind',
    biomes: 'biome', biome_key: 'biome',
    temperature: 'temperature', precipitation: 'precipitation', aridity: 'aridity',
    relief: 'relief', drainage: 'drainage',
    seismic_hazard: 'hazard', tsunami_exposure: 'hazard', snow_depth: 'hazard',
    snow_season: 'hazard', monsoon: 'hazard', tropical_cyclones: 'hazard',
    storm_climate: 'hazard',
  });
  const WIND_SEASON = Object.freeze({
    wind_midwinter: 'midwinter', wind_spring: 'spring', wind_midsummer: 'midsummer', wind_autumn: 'autumn',
  });

  function formatCoordinate(lat, lon) {
    // A flat world's sheet is read in km from its middle (map-geometry.js).
    const onSheet = globalThis.AtlasMapGeometry?.sheetPointText?.({ lat, lon });
    if (onSheet) return onSheet;
    // A disc is read as km from the hub, on a bearing.
    const onDisc = globalThis.AtlasMapGeometry?.discPointText?.({ lat, lon });
    if (onDisc) return onDisc;
    const ns = lat >= 0 ? 'N' : 'S';
    const ew = lon >= 0 ? 'E' : 'W';
    // In the reader's decimal mark (web/formatting.js); compass letters stay.
    const decimal = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    return `${decimal(Math.abs(lat).toFixed(1))}°${ns} ${decimal(Math.abs(lon).toFixed(1))}°${ew}`;
  }

  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* The line for a layer, from a reading. Exported for tests. The server's
     names and causes arrive in English with their messages beside them
     (world/ui_text.py); Köppen codes and compass points stay as they are. */
  function readingText(kind, source) {
    if (!source) return '';
    const reading = globalThis.AtlasInterfaceLanguage?.sayAll?.(source) ?? source;
    if (kind === 'layer') {
      const scalar = reading.layer_reading;
      const unit = Units.kindForMetricUnit(scalar?.unit);
      if (unit && scalar.label && scalar.value != null) {
        return t('{label}: {value}', { label: scalar.label, value: measure(unit, scalar.value, 2) });
      }
      return scalar?.line || t('No saved reading at this cell');
    }
    if (kind === 'species') {
      const line = source.species?.line || '';
      return globalThis.AtlasInterfaceLanguage?.say?.(source.species?.i18n?.line, line) ?? line;
    }
    if (kind === 'hazard') return reading.hazard ? reading.hazard.line : '';
    if (kind === 'koppen') {
      if (!reading.land) return reading.biome ? reading.biome.name : t('Sea');
      const k = reading.koppen;
      return k ? `${k.code} ${k.name} — ${k.why}` : t('Unclassified');
    }
    if (kind === 'wind') {
      const w = reading.wind;
      if (!w) return '';
      const from = w.from ? t('from the {direction}', { direction: w.from }) : t('calm');
      return t('{belt}: {from}, {speed} — {why}', {
        belt: w.belt, from, speed: measure('wind-ms', w.speed, 1, { fixed: true }), why: w.why });
    }
    if (kind === 'biome') {
      const parts = [];
      if (reading.biome) parts.push(reading.biome.name);
      if (reading.koppen) parts.push(`${reading.koppen.code} ${reading.koppen.name}`);
      if (reading.temperature_c != null) parts.push(measure('temperature-c', reading.temperature_c));
      if (reading.precipitation_mm != null) parts.push(measure('precipitation-mm', reading.precipitation_mm));
      return parts.join(' · ');
    }
    if (kind === 'temperature') {
      return reading.temperature_c != null ? t('{value} annual mean', { value: measure('temperature-c', reading.temperature_c) })
        + (reading.koppen ? ` · ${reading.koppen.code}` : '') : '';
    }
    if (kind === 'precipitation') {
      return reading.precipitation_mm != null ? t('{value} a year', { value: measure('precipitation-mm', reading.precipitation_mm) })
        + (reading.koppen ? ` · ${reading.koppen.code}` : '') : '';
    }
    if (kind === 'aridity') {
      return reading.aridity != null ? t('aridity {value}', { value: reading.aridity })
        + (reading.koppen ? ` · ${reading.koppen.code} ${reading.koppen.name}` : '') : '';
    }
    if (kind === 'relief') {
      const parts = [];
      if (reading.elevation_m != null) {
        const height = measure('length-m', reading.elevation_m);
        parts.push(reading.land && reading.elevation_m < 0
          ? t('{value} below sea level', { value: measure('length-m', -reading.elevation_m) })
          : reading.land ? height : t('sea floor {value}', { value: height }));
      }
      if (reading.biome) parts.push(reading.biome.name);
      return parts.join(' · ');
    }
    if (kind === 'drainage') {
      const parts = [];
      if (reading.drainage_km2 != null && reading.land) {
        parts.push(t('{value} drains through here', { value: measure('area-km2', reading.drainage_km2) }));
      }
      if (reading.biome) parts.push(reading.biome.name);
      return parts.join(' · ');
    }
    return '';
  }

  function createApi(doc, win) {
    let active = false;
    let last = 0;
    let pending = null;
    let current = null;          // { key, base }
    const cache = new Map();
    const appState = Helpers.appState;
    const el = id => doc.getElementById(id);
    const image = () => el('active-map-img');
    const chip = () => el('map-mouse-coords');

    function layerKind() {
      const st = appState();
      const layer = st.activeLayer;
      if (!layer) return null;
      const view = Array.isArray(st.mapCatalog) ? st.mapCatalog.find(row => row.id === layer) : null;
      if (globalThis.AtlasMapKeyView?.enabled(st, view)) return null;
      if (view && view.layout && view.layout !== 'world-map') return null;
      return LAYERS[layer] || (view?.dynamic?.mode==='natural' ? 'biome' : layer==='tectonics' || view?.dynamic ? 'layer' : null);
    }

    function busy() {
      const st = appState();
      return Boolean(st.mapMeasureEnabled || st.climateExplainArmed || st.regionLensArmed || st.atlasRectangleArmed);
    }

    function pointFrom(event) {
      const img = image();
      if (!img?.naturalWidth) return null;
      // The coordinate readout read the same box for this move.
      const box = win.AtlasMapGeometry?.boxDuring?.(img, event) || img.getBoundingClientRect();
      if (!box.width) return null;
      const plateBox = win.AtlasMapExtras?.plateBox;
      const plate = plateBox ? plateBox(box.width, box.height, img.naturalWidth, img.naturalHeight)
        : { left: 0, top: 0, width: box.width, height: box.height };
      const fx = (event.clientX - box.left - plate.left) / plate.width;
      const fy = (event.clientY - box.top - plate.top) / plate.height;
      if (fx < 0 || fx > 1 || fy < 0 || fy > 1) return null;
      const projection = win.AtlasMapProjection;
      if (projection?.isActive?.()) return projection.activeFromFraction(fx, fy);
      return { lon: fx * 360 - 180, lat: 90 - fy * 180 };
    }

    function remember(key, value) {
      if (cache.size >= CACHE_LIMIT) cache.delete(cache.keys().next().value);
      cache.set(key, value);
    }

    /* The workspace presents this reading and the coordinates as one stable
       readout. They remain separate nodes so the coordinate and saved-cell
       controllers can update independently without rebuilding the HUD. */
    function readingChip() {
      let node = el('map-hover-reading');
      if (node) return node;
      const host = el('map-viewport');
      if (!host) return null;
      node = doc.createElement('div');
      node.id = 'map-hover-reading';
      node.className = 'map-reading-chip';
      node.setAttribute('role', 'status');
      node.setAttribute('aria-live', 'off');
      node.hidden = true;
      const readout = el('map-dock-readout');
      if (readout) readout.prepend(node); else host.appendChild(node);
      return node;
    }

    /* The reading key shares the bottom-left corner and grows with its
       classes, so the chip measures it and sits just above whatever the
       key is showing. When nothing occupies the corner the stylesheet's
       own offset stands. */
    function clearance() {
      const host = el('map-viewport');
      const key = el('map-layer-legend');
      if (!host || !key || key.closest('.map-dock-readout') || key.classList.contains('hidden')) return '';
      const keyBox = key.getBoundingClientRect();
      const hostBox = host.getBoundingClientRect();
      if (!keyBox.height || !hostBox.height) return '';
      const overlaps = keyBox.right > hostBox.left && keyBox.left < hostBox.right
        && keyBox.bottom > hostBox.top && keyBox.top < hostBox.bottom;
      if (!overlaps) return '';
      return `${Math.round(hostBox.bottom - keyBox.top) + 8}px`;
    }

    /* Every move over the map arrives here, mostly with the reading it
       already shows. Only what differs is written: a rewrite of the same
       words still restyles the page, and the map's box read by the next
       move then waits for the whole layout. */
    function show(base, text, overrideBase = false) {
      const node = chip();
      if (node && overrideBase && node.textContent !== base) node.textContent = base;
      const reading = readingChip();
      if (!reading) return;
      const words = text || '';
      if (reading.textContent !== words) reading.textContent = words;
      /* The dock keeps a stable reading slot so moving between an
         ellipsis and a long saved value cannot resize the World panel. Keep
         the unclipped value available to pointer and assistive-tech users.
         The tooltip layer turns the title into the tip (ui-hints.js); a tip
         it already made from these words needs no second title. */
      if (!(words && !reading.hasAttribute?.('title') && reading.getAttribute?.('data-tip') === words)) {
        reading.title = words;
      }
      if (reading.hidden !== !text) reading.hidden = !text;
      if (!text) return;
      const bottom = clearance();
      if (reading.style.bottom !== bottom) reading.style.bottom = bottom;
    }

    function clearReading() {
      current = null;
      const reading = el('map-hover-reading');
      if (!reading) return;
      reading.hidden = true;
      reading.textContent = '';
      reading.title = ''; // Also clears the shared tooltip converted from title.
    }

    async function fetchReading(worldId, key, lat, lon, season, layer, speciesQuery = '') {
      try {
        const response = await win.fetch(`/api/worlds/${encodeURIComponent(worldId)}/reading?lat=${lat.toFixed(3)}&lon=${lon.toFixed(3)}${season ? `&season=${season}` : ''}${layer ? `&layer=${encodeURIComponent(layer)}` : ''}${speciesQuery}`);
        const data = await response.json();
        const value = response.ok ? data : null;
        remember(key, value);
        return value;
      } catch (_error) {
        remember(key, null);
        return null;
      }
    }

    function onMove(event) {
      // Nothing is read while the map is being dragged: a reading per pause
      // of a pan was a request for a cell the hand had already left.
      if (!active || busy() || appState().isPanning) return;
      const kind = layerKind();
      const st = appState();
      if (!kind || !st.activeWorldId) { clearReading(); return; }
      const point = pointFrom(event);
      const node = chip();
      if (!point || !node) { clearReading(); return; }
      const layer = st.activeLayer;
      const season = WIND_SEASON[layer] || '';
      /* Cells are a quarter degree on the finest saved grids; key at that. */
      const filter = st.dynamicMapFilters?.[`${st.activeWorldId}:${layer}`] || {};
      const speciesQuery = kind === 'layer' ? '&'+new URLSearchParams({...filter.parameters,variant:filter.variant || ''}).toString() : kind === 'species' ? '&' + new URLSearchParams({
        species: filter.parameters?.species || 'cattle',
        compare_species: filter.parameters?.compare_species || 'none',
        variant: filter.variant || 'suitability',
      }).toString() : '';
      const view = Array.isArray(st.mapCatalog) ? st.mapCatalog.find(row => row.id === layer) : null;
      // A refreshed catalogue carries a new source revision in its URL.
      // Do not reuse a pre-edit reading after the saved world is rebuilt.
      const key = `${st.activeWorldId}:${view?.url || ''}:${speciesQuery}:${layer}:${(Math.round(point.lat * 4) / 4).toFixed(2)},${(Math.round(point.lon * 4) / 4).toFixed(2)}`;
      /* Maps that cannot be inspected get their coordinates here; the
         inspectable ones already show them. */
      const overrideBase = Boolean(view && view.inspectable === false);
      const baseText = formatCoordinate(point.lat, point.lon);
      current = { key, base: baseText, overrideBase };
      if (cache.has(key)) {
        show(baseText, readingText(kind, cache.get(key)), overrideBase);
        return;
      }
      const now = Date.now();
      if (now - last < THROTTLE_MS) {
        if (!pending) {
          pending = win.setTimeout(() => { pending = null; onMove(event); }, THROTTLE_MS);
        }
        return;
      }
      last = now;
      show(baseText, '…', overrideBase);
      fetchReading(st.activeWorldId, key, point.lat, point.lon, season,
        ['hazard','species','layer'].includes(kind) ? layer : '', speciesQuery).then(reading => {
        if (current?.key !== key) return;
        show(current.base, readingText(kind, reading), current.overrideBase);
      });
    }

    function onLeave(event) {
      // The legend now lives in the Maps workbench instead of the readout.
      // Both remain part of the reading workflow: preserve the last cell
      // while the author changes a class or overlay, then clear it on the
      // first unrelated target.
      if (event?.relatedTarget?.closest?.(
          '#map-dock-readout, #generated-map-library')) return;
      clearReading();
    }

    function onDocumentMouseOver(event) {
      if (!current) return;
      const target = event?.target;
      if (target === image() || target?.closest?.(
          '#map-dock-readout, #generated-map-library')) return;
      clearReading();
    }

    function init() {
      if (active) return;
      const img = image();
      if (!img) return;
      active = true;
      img.addEventListener('load', clearReading);
      img.addEventListener('mousemove', onMove);
      img.addEventListener('mouseleave', onLeave);
      doc.addEventListener('mouseover', onDocumentMouseOver);
    }

    function dispose() {
      if (!active) return;
      active = false;
      image()?.removeEventListener('load', clearReading);
      image()?.removeEventListener('mousemove', onMove);
      image()?.removeEventListener('mouseleave', onLeave);
      doc.removeEventListener('mouseover', onDocumentMouseOver);
      cache.clear();
    }

    return Object.freeze({ init, dispose, readingText, layerKind, cacheSize: () => cache.size });
  }

  const api = { create: createApi, readingText, LAYERS, formatCoordinate };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = createApi(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return Object.freeze(api);
}));
