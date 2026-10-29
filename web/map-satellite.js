/* The Satellite look's clouds: a translucent layer over the World map.

   The Satellite look itself is a Map look (world/satellite.py paints the
   relief sheet and its deep-zoom tiles); this lays the season's clouds
   over it (world/satellite_clouds.py). The cloud picture is turned and
   projected by the server exactly as the map's sheet is, so it is placed
   on the sheet's own box and moves with every pan and zoom.

   Clouds show only over the relief sheet in the Satellite look. They fade
   as the map is zoomed in, as an orbital picture's do: up close the ground
   is the subject. Nothing moves unless the author turns on Drift, which
   cross-fades the season's drift frames (the cloud texture carried by the
   saved wind, three hours of the world's day apart). */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapSatellite = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const STORAGE_KEY = 'cartovox.satellite.clouds';
  const SEASONS = Object.freeze(['midwinter', 'spring', 'midsummer', 'autumn']);
  const DRIFT_FRAMES = 8;
  const DRIFT_STEP_MS = 2600;
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* How opaque the clouds are at a zoom: whole at the world's own size,
     gone by eight times, where the ground is the subject. Exported for
     tests. */
  function cloudOpacity(zoom) {
    const z = Math.max(1, Number(zoom) || 1);
    return Math.max(0, Math.min(1, 1 - Math.log2(z / 1.5) / 2.4));
  }

  /* The cloud picture for a world and season, turned and projected as the
     map's own sheet (`sheetUrl`) is. Exported for tests. */
  function cloudUrl(worldId, season, frame, sheetUrl) {
    const params = new URLSearchParams({ season, frame: String(frame || 0) });
    try {
      const sheet = new URL(sheetUrl, 'http://atlas.local');
      for (const key of ['projection', 'centre_lon', 'world_revision', 'appearance_revision']) {
        const value = sheet.searchParams.get(key);
        if (value) params.set(key, value);
      }
    } catch (_error) { /* a missing sheet is the plain projection */ }
    return `/api/worlds/${encodeURIComponent(worldId)}/satellite-clouds?${params}`;
  }

  /* A download of the sheet with the clouds the author is looking at drawn
     into it. Exported for tests. */
  function withClouds(href, season) {
    if (!href || href === '#') return href;
    const url = new URL(href, 'http://atlas.local');
    url.searchParams.set('clouds', season);
    return `${url.pathname}${url.search}`;
  }

  function create({ document: doc, window: win }) {
    const node = id => doc.getElementById(id);
    const appState = () => globalThis.AtlasHelpers?.appState?.() || {};
    let settings = { clouds: true, season: 'midsummer' };
    let drift = false;
    let frame = 0;
    let timer = null;
    let observers = [];
    let shown = '';
    let infoKey = '';
    let initialized = false;

    try {
      const saved = JSON.parse(win.localStorage?.getItem(STORAGE_KEY) || 'null');
      if (saved && typeof saved === 'object') {
        settings = { clouds: saved.clouds !== false,
          season: SEASONS.includes(saved.season) ? saved.season : 'midsummer' };
      }
    } catch (_error) { /* a private window keeps the defaults */ }

    function save() {
      try { win.localStorage?.setItem(STORAGE_KEY, JSON.stringify(settings)); } catch (_error) { /* not kept */ }
    }

    function satelliteLook() {
      return appState().mapPresentation?.map_style === 'satellite';
    }

    function onRelief() {
      const st = appState();
      if (st.activeLayer !== 'relief') return false;
      const view = Array.isArray(st.mapCatalog) ? st.mapCatalog.find(row => row.id === 'relief') : null;
      return !view || !view.layout || view.layout === 'world-map';
    }

    function layers() {
      let holder = node('map-cloud-layer');
      if (!holder) {
        holder = doc.createElement('div');
        holder.id = 'map-cloud-layer';
        holder.className = 'map-cloud-layer hidden';
        holder.setAttribute('aria-hidden', 'true');
        for (let index = 0; index < 2; index += 1) {
          const image = doc.createElement('img');
          image.className = 'map-cloud-frame';
          image.alt = '';
          image.decoding = 'async';
          holder.appendChild(image);
        }
        node('map-container')?.appendChild(holder);
      }
      return holder;
    }

    function place() {
      const holder = node('map-cloud-layer');
      const image = node('active-map-img');
      if (!holder || !image) return;
      const view = appState().mapCatalog?.find?.(row => row.id === 'relief');
      const plate = win.AtlasMapGeometry?.geoRectInLayout?.(image, view?.geo_frame || null);
      if (!plate || !(plate.width > 0) || !(plate.height > 0)) return;
      Object.assign(holder.style, { left: `${plate.left}px`, top: `${plate.top}px`,
        width: `${plate.width}px`, height: `${plate.height}px` });
    }

    function fade() {
      const holder = node('map-cloud-layer');
      if (holder) holder.style.opacity = String(cloudOpacity(appState().mapZoom));
    }

    function status(text) {
      const line = node('map-satellite-status');
      if (line && line.textContent !== text) line.textContent = text;
    }

    async function describe(worldId) {
      const key = `${worldId}:${settings.season}`;
      if (infoKey === key) return;
      infoKey = key;
      try {
        const response = await win.fetch(
          `/api/worlds/${encodeURIComponent(worldId)}/satellite-clouds/info?season=${settings.season}`);
        const info = await response.json();
        if (infoKey !== key) return;
        if (!response.ok || !info.available) {
          status(info.note || info.error || t('Clouds are unavailable for this world.'));
          return;
        }
        const storms = (info.storms || []).length;
        status(storms
          ? t('{cover}% cloud from this season’s rain and air; {storms} storms from the weather year.',
            { cover: Math.round(info.cover * 100), storms })
          : t('{cover}% cloud from this season’s rain and air.', { cover: Math.round(info.cover * 100) }));
      } catch (_error) {
        if (infoKey === key) status(t('Clouds are unavailable for this world.'));
      }
    }

    /* Show `next` in the hidden frame, then fade it over the shown one. */
    function show(url) {
      const holder = layers();
      const [first, second] = holder.querySelectorAll('img');
      const current = first.classList.contains('is-shown') ? first : second;
      const incoming = current === first ? second : first;
      if (current.getAttribute('src') === url && current.classList.contains('is-shown')) return;
      holder.dataset.state = 'loading';
      incoming.onload = () => {
        if (incoming.getAttribute('src') !== url) return;
        incoming.classList.add('is-shown');
        current.classList.remove('is-shown');
        holder.dataset.state = 'ready';
        holder.dataset.frame = String(frame);
      };
      incoming.onerror = () => {
        if (incoming.getAttribute('src') !== url) return;
        holder.dataset.state = 'error';
        status(t('Clouds are unavailable for this world.'));
      };
      incoming.src = url;
    }

    function stopDrift() {
      if (timer) win.clearTimeout(timer);
      timer = null;
    }

    function scheduleDrift() {
      stopDrift();
      if (!drift || !shown) return;
      timer = win.setTimeout(() => {
        timer = null;
        const holder = node('map-cloud-layer');
        // The next step waits for the picture before it, however slow.
        if (holder?.dataset.state === 'loading') { scheduleDrift(); return; }
        frame = (frame + 1) % DRIFT_FRAMES;
        sync();
        scheduleDrift();
      }, DRIFT_STEP_MS);
    }

    function syncControls() {
      const satellite = satelliteLook();
      const group = node('map-satellite-controls');
      if (group) group.hidden = !satellite;
      const clouds = node('map-satellite-clouds');
      if (clouds) clouds.checked = settings.clouds;
      const season = node('map-satellite-season');
      if (season) {
        season.value = settings.season;
        season.disabled = !settings.clouds;
      }
      const driftBox = node('map-satellite-drift');
      if (driftBox) {
        driftBox.checked = drift;
        driftBox.disabled = !settings.clouds;
      }
      node('map-viewport')?.setAttribute('data-map-look', satellite ? 'satellite' : '');
    }

    function syncDownload() {
      const link = node('btn-download-current-map');
      if (!link) return;
      const href = link.getAttribute('href');
      const wanted = shown && href && href !== '#' && !href.includes('clouds=')
        ? withClouds(href, settings.season) : null;
      if (wanted) link.setAttribute('href', wanted);
    }

    function sync() {
      syncControls();
      const st = appState();
      const image = node('active-map-img');
      const visible = Boolean(settings.clouds && satelliteLook() && onRelief()
        && st.activeWorldId && image?.getAttribute('src'));
      const holder = layers();
      holder.classList.toggle('hidden', !visible);
      if (!visible) {
        shown = '';
        stopDrift();
        return;
      }
      const url = cloudUrl(st.activeWorldId, settings.season, drift ? frame : 0, image.getAttribute('src'));
      shown = url;
      place();
      fade();
      show(url);
      describe(st.activeWorldId);
      syncDownload();
    }

    function watch(target, options, callback) {
      if (!target || !win.MutationObserver) return;
      const observer = new win.MutationObserver(callback);
      observer.observe(target, options);
      observers.push(observer);
    }

    function init() {
      if (initialized) return;
      initialized = true;
      const image = node('active-map-img');
      image?.addEventListener('load', sync);
      // A new look, projection or view arrives as a new sheet address.
      watch(image, { attributes: true, attributeFilter: ['src'] }, sync);
      // Pan and zoom are the stage's transform.
      watch(node('map-container'), { attributes: true, attributeFilter: ['style'] }, fade);
      watch(node('btn-download-current-map'), { attributes: true, attributeFilter: ['href'] }, syncDownload);
      win.addEventListener('resize', place);
      // The sheet is laid out late (a hidden tab has no box): place the
      // clouds whenever its box changes.
      if (image && win.ResizeObserver) {
        const resized = new win.ResizeObserver(() => place());
        resized.observe(image);
        observers.push(resized);
      }
      node('map-style-select')?.addEventListener('change', syncControls);
      node('map-satellite-clouds')?.addEventListener('change', event => {
        settings.clouds = Boolean(event.target.checked);
        if (!settings.clouds) { drift = false; frame = 0; }
        save();
        sync();
        // A download address drawn with clouds drops them again.
        const link = node('btn-download-current-map');
        if (!settings.clouds && link?.getAttribute('href')?.includes('clouds=')) {
          const url = new URL(link.getAttribute('href'), 'http://atlas.local');
          url.searchParams.delete('clouds');
          link.setAttribute('href', `${url.pathname}${url.search}`);
        }
      });
      node('map-satellite-season')?.addEventListener('change', event => {
        settings.season = SEASONS.includes(event.target.value) ? event.target.value : 'midsummer';
        frame = 0;
        save();
        const link = node('btn-download-current-map');
        if (link?.getAttribute('href')?.includes('clouds=')) {
          link.setAttribute('href', withClouds(link.getAttribute('href'), settings.season));
        }
        sync();
      });
      node('map-satellite-drift')?.addEventListener('change', event => {
        drift = Boolean(event.target.checked);
        if (!drift) frame = 0;
        sync();
        scheduleDrift();
      });
      sync();
    }

    function dispose() {
      stopDrift();
      for (const observer of observers) observer.disconnect();
      observers = [];
      initialized = false;
    }

    return Object.freeze({ init, dispose, sync, settings: () => ({ ...settings, drift, frame }) });
  }

  const api = { create, cloudOpacity, cloudUrl, withClouds, SEASONS, DRIFT_FRAMES };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = create({ document, window });
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return api;
}));
