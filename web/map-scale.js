/* CartoVox distance scale: how far a stretch of the World map is on the ground.

   The bar leads the coordinate line. It is measured, not
   assumed: two points either side of the middle of what is on screen are
   read back to degrees through the same geometry the pointer uses, so the
   projection, the zoom and the pan are all in it, and the great-circle
   distance between them on this world's own radius gives kilometres per
   pixel. No flat map keeps one scale everywhere, so the figure is true along
   the parallel through the middle of the view, and the bar names that
   parallel. Nothing here is clickable. An open continent or region map
   measures its own frame instead (useMeasurer). Imperial reads mi or ft. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapScale = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  const MAX_PIXELS = 120;
  const PROBE_PIXELS = 40;
  const STEPS = [5, 2, 1];

  const UNIT_KM = { km: 1, mi: 1.609344, ft: 0.0003048 };

  /* The longest round distance whose bar fits in `maxPixels`, a round
     number of `unit`; `km` is its length in km. */
  function niceLength(kmPerPixel, maxPixels = MAX_PIXELS, unit = 'km') {
    const perPixel = Number(kmPerPixel) / UNIT_KM[unit];
    const room = Number(maxPixels);
    if (!(perPixel > 0) || !Number.isFinite(perPixel) || !(room > 0)) return null;
    const most = perPixel * room;
    let exponent = Math.floor(Math.log10(most));
    for (let tries = 0; tries < 4; tries += 1, exponent -= 1) {
      for (const step of STEPS) {
        const length = Number((step * 10 ** exponent).toPrecision(12));
        if (length <= most + 1e-9) {
          // One segment per unit of the leading digit, two for a 1, so the
          // alternating bar always reads as a ruler and never a single block.
          const segments = step === 1 ? 2 : step;
          return { km: length * UNIT_KM[unit], length, unit, pixels: length / perPixel, segments };
        }
      }
    }
    return null;
  }

  /* Miles in imperial, or feet once a mile no longer fits. */
  function barFor(kmPerPixel, system) {
    const miles = system === 'imperial' && niceLength(kmPerPixel, MAX_PIXELS, 'mi');
    if (!miles) return niceLength(kmPerPixel);
    return miles.length < 1 ? niceLength(kmPerPixel, MAX_PIXELS, 'ft') : miles;
  }

  function formatDistance(km, unit, length) {
    const value = Number(km);
    if (!(value > 0)) return '';
    if (unit === 'mi' || unit === 'ft') {
      const amount = Number(length ?? value / UNIT_KM[unit]);
      return `${Number(amount.toPrecision(6)).toLocaleString('en-US')} ${unit}`;
    }
    if (value < 1) return `${Math.round(value * 1000).toLocaleString('en-US')} m`;
    return `${Number(value.toPrecision(6)).toLocaleString('en-US')} km`;
  }

  // The scale's words in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function formatParallel(lat) {
    const value = Number(lat);
    if (!Number.isFinite(value)) return '';
    const rounded = Math.round(Math.abs(value));
    if (rounded === 0) return t('at the equator');
    return value > 0 ? t('at {degrees}° N', { degrees: rounded }) : t('at {degrees}° S', { degrees: rounded });
  }

  /* Kilometres per screen pixel along the parallel through (x, y), read
     through `rect` (the world's rectangle on screen) with the active
     projection. Null when either probe falls off the world. */
  function measure(geometry, rect, x, y, radiusKm, probe = PROBE_PIXELS) {
    if (!geometry || !rect || !(radiusKm > 0)) return null;
    const centre = geometry.pointToLatLon(rect, x, y);
    if (!centre || !Number.isFinite(centre.lat)) return null;
    for (let reach = probe; reach >= 4; reach /= 2) {
      const west = geometry.pointToLatLon(rect, x - reach, y);
      const east = geometry.pointToLatLon(rect, x + reach, y);
      if (!west || !east) continue;
      const km = geometry.greatCircleDistanceKm(west, east, radiusKm);
      if (km > 0) return { kmPerPixel: km / (2 * reach), lat: centre.lat };
    }
    return null;
  }

  function createApi(doc, win) {
    let active = false;
    let measurer = null;
    let frame = 0;
    let observer = null;
    let resizer = null;
    const el = id => doc.getElementById(id);
    const appState = Helpers.appState;

    function planetRadiusKm() {
      const world = appState().activeWorldData || {};
      const candidates = [world.planet_radius_km, world.manifest?.resolved_config?.radius_km,
        world.summary?.planet?.radius_km];
      return candidates.map(Number).find(value => Number.isFinite(value) && value > 0) || null;
    }

    function currentView() {
      const st = appState();
      return Array.isArray(st.mapCatalog) ? st.mapCatalog.find(row => row.id === st.activeLayer) : null;
    }

    function node() {
      let scale = el('map-distance-scale');
      if (scale) return scale;
      const line = el('world-readout-line');
      if (!line) return null;
      scale = doc.createElement('div');
      scale.id = 'map-distance-scale';
      scale.className = 'map-distance-scale';
      scale.setAttribute('role', 'img');
      scale.hidden = true;
      scale.innerHTML = '<span class="map-distance-bar" aria-hidden="true"></span>'
        + '<span class="map-distance-label" aria-hidden="true"></span>'
        + '<span class="map-distance-at" aria-hidden="true"></span>';
      line.appendChild(scale);
      return scale;
    }

    function hide() {
      const scale = el('map-distance-scale');
      if (scale && !scale.hidden) scale.hidden = true;
    }

    /* The reading for what is on screen now, or null. Exported for tests. */
    function reading() {
      const measured = measurer ? measurer() : worldReading();
      const bar = measured && barFor(measured.kmPerPixel, win.AtlasUnits?.current?.());
      return bar ? { ...bar, lat: measured.lat, kmPerPixel: measured.kmPerPixel } : null;
    }

    function worldReading() {
      const geometry = win.AtlasMapGeometry;
      const image = el('active-map-img');
      const viewport = el('map-viewport');
      const radius = planetRadiusKm();
      if (!geometry || !image?.naturalWidth || !viewport || !radius || !appState().activeWorldId) return null;
      const view = currentView();
      if (win.AtlasMapKeyView?.enabled(appState(), view)) return null;
      if (view && view.layout && view.layout !== 'world-map') return null;
      const rect = geometry.geoRectForImage(image, view?.geo_frame || null);
      if (!rect || !(rect.width > 0)) return null;
      const box = viewport.getBoundingClientRect();
      const left = Math.max(box.left, rect.left);
      const right = Math.min(box.right, rect.left + rect.width);
      const top = Math.max(box.top, rect.top);
      const bottom = Math.min(box.bottom, rect.top + rect.height);
      if (right - left < 8 || bottom - top < 8) return null;
      const probe = Math.min(PROBE_PIXELS, (right - left) / 4);
      return measure(geometry, rect, (left + right) / 2, (top + bottom) / 2, radius, probe);
    }

    /* fn() gives { kmPerPixel, lat } or null; null gives the bar back. */
    function useMeasurer(fn) {
      measurer = fn || null;
      schedule();
    }

    function render() {
      frame = 0;
      const scale = node();
      if (!scale) return;
      const now = reading();
      if (!now) { hide(); return; }
      const bar = scale.querySelector('.map-distance-bar');
      const width = `${now.pixels.toFixed(1)}px`;
      if (bar.style.width !== width) bar.style.width = width;
      if (bar.childElementCount !== now.segments) {
        bar.replaceChildren(...Array.from({ length: now.segments }, () => doc.createElement('i')));
      }
      const distance = formatDistance(now.km, now.unit, now.length);
      const parallel = formatParallel(now.lat);
      // This runs on every frame the map moves. Rewriting an unchanged label
      // still mutates the page, which restyles it and wakes every observer
      // watching text and labels, so only what changed is written.
      writeText(scale.querySelector('.map-distance-label'), distance);
      writeText(scale.querySelector('.map-distance-at'), parallel);
      if (scale.dataset.km !== String(now.km)) scale.dataset.km = String(now.km);
      const label = t('Scale: the bar is {distance} on the ground, measured along the parallel {parallel}', { distance, parallel });
      if (scale.getAttribute('aria-label') !== label) scale.setAttribute('aria-label', label);
      if (scale.hidden) scale.hidden = false;
    }

    function writeText(target, text) {
      if (target && target.textContent !== text) target.textContent = text;
    }

    function schedule() {
      if (!active || frame) return;
      frame = typeof win.requestAnimationFrame === 'function'
        ? win.requestAnimationFrame(render) : win.setTimeout(render, 16);
    }

    function init() {
      if (active) return;
      const stage = el('map-container');
      const viewport = el('map-viewport');
      if (!stage || !viewport) return;
      active = true;
      if (typeof win.MutationObserver === 'function') {
        observer = new win.MutationObserver(schedule);
        observer.observe(stage, { attributes: true, attributeFilter: ['style'] });
      }
      if (typeof win.ResizeObserver === 'function') {
        resizer = new win.ResizeObserver(schedule);
        resizer.observe(viewport);
      }
      el('active-map-img')?.addEventListener('load', schedule);
      win.addEventListener('resize', schedule);
      // The "at the equator" line is written in the interface language, so a
      // change of language redraws it without waiting for the map to move.
      win.addEventListener('atlas:interface-language-changed', schedule);
      schedule();
    }

    function dispose() {
      if (!active) return;
      active = false;
      observer?.disconnect();
      resizer?.disconnect();
      el('active-map-img')?.removeEventListener('load', schedule);
      win.removeEventListener('resize', schedule);
      win.removeEventListener('atlas:interface-language-changed', schedule);
    }

    return Object.freeze({ init, dispose, reading, refresh: render, schedule, useMeasurer });
  }

  const api = { create: createApi, niceLength, barFor, formatDistance, formatParallel, measure };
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
