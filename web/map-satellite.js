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
   saved wind, three hours of the world's day apart).

   Night (world/satellite_overlays.py) darkens the side of the world facing
   away from its sun on the season's date at the hour the author picks, with
   a twilight band and town lights; it stays still unless the hour is moved.
   The edge layer is a faint atmosphere at a curved projection's limb, or a
   vignette on a rectangular one. */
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
  /* The hour slider steps a 48th of the world's day (half an hour of an
     Earth day); the night is drawn for the step's hour. */
  const HOUR_STEPS = 48;
  const DEFAULT_HOUR_STEP = 36;
  /* The edge picture's margin round the sheet's box, a share of its width
     (world/satellite_overlays.py EDGE_MARGIN). */
  const EDGE_MARGIN = 0.04;
  const HOUR_SETTLE_MS = 160;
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

  /* The night picture for a world, season and hour, turned and projected as
     the map's own sheet is. Exported for tests. */
  function nightUrl(worldId, season, hour, sheetUrl) {
    const url = new URL(cloudUrl(worldId, season, 0, sheetUrl), 'http://atlas.local');
    url.pathname = url.pathname.replace(/satellite-clouds$/, 'satellite-night');
    url.searchParams.delete('frame');
    url.searchParams.set('hour', String(Number(hour).toFixed(3)));
    return `${url.pathname}${url.search}`;
  }

  /* The season's snow, turned and projected as the map's own sheet is.
     Exported for tests. */
  function snowUrl(worldId, season, sheetUrl) {
    const url = new URL(cloudUrl(worldId, season, 0, sheetUrl), 'http://atlas.local');
    url.pathname = url.pathname.replace(/satellite-clouds$/, 'satellite-snow');
    url.searchParams.delete('frame');
    return `${url.pathname}${url.search}`;
  }

  /* The edge picture for the projection the sheet is drawn in. Exported
     for tests. */
  function edgeUrl(worldId, sheetUrl) {
    const params = new URLSearchParams();
    try {
      const sheet = new URL(sheetUrl, 'http://atlas.local');
      for (const key of ['projection', 'appearance_revision']) {
        const value = sheet.searchParams.get(key);
        if (value) params.set(key, value);
      }
    } catch (_error) { /* the plain projection */ }
    return `/api/worlds/${encodeURIComponent(worldId)}/satellite-edge?${params}`;
  }

  /* The hour of a slider step in a day of `dayHours`. Exported for tests. */
  function stepHour(step, dayHours) {
    const day = Number(dayHours) > 0 ? Number(dayHours) : 24;
    const index = Math.max(0, Math.min(HOUR_STEPS, Math.round(Number(step) || 0)));
    return (index % HOUR_STEPS) * day / HOUR_STEPS;
  }

  /* A clock reading of `hour` in the world's own day: hours and minutes,
     past 24 on a longer day. Exported for tests. */
  function clockText(hour) {
    const minutes = Math.round(Math.max(0, Number(hour) || 0) * 60);
    return `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`;
  }

  /* A download of the sheet with the layers the author is looking at drawn
     into it: `layers` is { snow: season|null, clouds: season|null,
     night: {season, hour}|null, edge: boolean }. Exported for tests. */
  function withLayers(href, layers = {}) {
    if (!href || href === '#') return href;
    const url = new URL(href, 'http://atlas.local');
    for (const key of ['snow', 'clouds', 'night', 'night_season', 'edge']) url.searchParams.delete(key);
    if (layers.snow) url.searchParams.set('snow', layers.snow);
    if (layers.clouds) url.searchParams.set('clouds', layers.clouds);
    if (layers.night) {
      url.searchParams.set('night', String(Number(layers.night.hour).toFixed(3)));
      url.searchParams.set('night_season', layers.night.season);
    }
    if (layers.edge) url.searchParams.set('edge', '1');
    return `${url.pathname}${url.search}`;
  }

  /* The clouds alone, as the first Satellite downloads were asked for.
     Exported for tests. */
  function withClouds(href, season) {
    return withLayers(href, { clouds: season });
  }

  function create({ document: doc, window: win }) {
    const node = id => doc.getElementById(id);
    const Helpers = globalThis.AtlasHelpers;
    const appState = () => Helpers?.appState?.() || {};
    let settings = { clouds: true, snow: true, season: 'midsummer', night: false, hourStep: DEFAULT_HOUR_STEP };
    let drift = false;
    let frame = 0;
    let timer = null;
    let settle = null;
    let observers = [];
    let shown = '';
    let nightShown = '';
    let snowShown = '';
    let infoKey = '';
    let info = null;
    let initialized = false;

    try {
      const saved = JSON.parse(win.localStorage?.getItem(STORAGE_KEY) || 'null');
      if (saved && typeof saved === 'object') {
        const step = Number(saved.hourStep);
        settings = { clouds: saved.clouds !== false, snow: saved.snow !== false,
          season: SEASONS.includes(saved.season) ? saved.season : 'midsummer',
          night: saved.night === true,
          hourStep: Number.isInteger(step) && step >= 0 && step < HOUR_STEPS ? step : DEFAULT_HOUR_STEP };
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

    function dayHours() {
      return Number(info?.night?.day_length_hours) > 0 ? Number(info.night.day_length_hours) : 24;
    }

    function hour() {
      return stepHour(settings.hourStep, dayHours());
    }

    /* A layer of `count` pictures over the sheet, made once. */
    function layer(id, className, count) {
      let holder = node(id);
      if (!holder) {
        holder = doc.createElement('div');
        holder.id = id;
        holder.className = `${className} hidden`;
        holder.setAttribute('aria-hidden', 'true');
        for (let index = 0; index < count; index += 1) {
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

    function layers() {
      return layer('map-cloud-layer', 'map-cloud-layer', 2);
    }

    function nightLayer() {
      return layer('map-night-layer', 'map-cloud-layer map-night-layer', 2);
    }

    function snowLayer() {
      return layer('map-snow-layer', 'map-cloud-layer map-snow-layer', 2);
    }

    function edgeLayer() {
      return layer('map-edge-layer', 'map-cloud-layer map-edge-layer', 1);
    }

    function place() {
      const image = node('active-map-img');
      if (!image) return;
      const view = appState().mapCatalog?.find?.(row => row.id === 'relief');
      const plate = win.AtlasMapGeometry?.geoRectInLayout?.(image, view?.geo_frame || null);
      if (!plate || !(plate.width > 0) || !(plate.height > 0)) return;
      for (const id of ['map-snow-layer', 'map-cloud-layer', 'map-night-layer']) {
        const holder = node(id);
        if (holder) {
          Object.assign(holder.style, { left: `${plate.left}px`, top: `${plate.top}px`,
            width: `${plate.width}px`, height: `${plate.height}px` });
        }
      }
      const edge = node('map-edge-layer');
      if (edge) {
        // The glow spreads beyond the sheet's box by the picture's margin.
        const margin = plate.width * EDGE_MARGIN;
        Object.assign(edge.style, { left: `${plate.left - margin}px`, top: `${plate.top - margin}px`,
          width: `${plate.width + 2 * margin}px`, height: `${plate.height + 2 * margin}px` });
      }
    }

    /* Up close the ground is the subject, and the sheet's own sharp tiles
       outdraw a world-wide picture: clouds and the season's snow fade. */
    function fade() {
      const opacity = String(cloudOpacity(appState().mapZoom));
      for (const id of ['map-cloud-layer', 'map-snow-layer']) {
        const holder = node(id);
        if (holder) holder.style.opacity = opacity;
      }
    }

    function status(text) {
      const line = node('map-satellite-status');
      if (line && line.textContent !== text) line.textContent = text;
    }

    function cloudText() {
      if (!info) return '';
      if (!info.available) return info.note || info.error || t('Clouds are unavailable for this world.');
      const storms = (info.storms || []).length;
      const whole = storms
        ? t('{cover}% cloud from this season’s rain and air; {storms} storms from the weather year.',
          { cover: Math.round(info.cover * 100), storms })
        : t('{cover}% cloud from this season’s rain and air.', { cover: Math.round(info.cover * 100) });
      return [whole, kindsText()].filter(Boolean).join(' ');
    }

    /* The season's kinds of cloud (world/satellite_clouds.py KINDS), most
       first: each kind's own share of the sky. */
    const CLOUD_KINDS = {
      cumulus: () => t('Cumulus'), thunderstorm: () => t('Cumulonimbus'), layer: () => t('Layer cloud'),
      cirrus: () => t('Cirrus'), low: () => t('Low cloud and fog'),
    };
    function kindsText() {
      const kinds = Object.entries(info?.kinds || {})
        .filter(([name, share]) => CLOUD_KINDS[name] && Math.round(Number(share) * 100) >= 1)
        .sort((a, b) => b[1] - a[1]);
      if (!kinds.length) return '';
      return t('Kinds: {kinds}.', {
        kinds: kinds.map(([name, share]) => `${CLOUD_KINDS[name]()} ${Math.round(Number(share) * 100)}%`).join(', '),
      });
    }

    function nightText() {
      const night = info?.night;
      if (!night) return '';
      if (!night.available) return t('The night side is unavailable for this world.');
      if (night.fixed_sun) return t('This world’s sun stands still: its night side does not move with the hour.');
      return t('Night on day {day} at {time}; {towns} towns lit.',
        { day: Math.floor(Number(night.day_of_year) || 0) + 1, time: clockText(hour()), towns: night.towns });
    }

    function snowText() {
      const snow = info?.snow;
      if (!snow?.available) return '';
      return t("{share}% of the land under this season's snow.",
        { share: Math.round(Number(snow.land_share || 0) * 100) });
    }

    function describeNow() {
      const parts = [];
      if (settings.snow) parts.push(snowText());
      if (settings.clouds) parts.push(cloudText());
      if (settings.night) parts.push(nightText());
      status(parts.filter(Boolean).join(' '));
    }

    async function describe(worldId) {
      const key = `${worldId}:${settings.season}`;
      if (infoKey === key) { describeNow(); return; }
      infoKey = key;
      info = null;
      try {
        const response = await win.fetch(
          `/api/worlds/${encodeURIComponent(worldId)}/satellite-clouds/info?season=${settings.season}`);
        const body = await response.json();
        if (infoKey !== key) return;
        info = response.ok ? body : { available: false, error: body.error, night: { available: false } };
      } catch (_error) {
        if (infoKey !== key) return;
        info = { available: false, night: { available: false } };
      }
      syncHour();
      describeNow();
      // The day's length has arrived: the night is drawn for this hour.
      if (settings.night) sync();
    }

    /* Show `url` in the hidden frame of `holder`, then fade it over the
       shown one. */
    function show(holder, url, onError) {
      const [first, second] = holder.querySelectorAll('img');
      const current = !second || first.classList.contains('is-shown') ? first : second;
      const incoming = second && current === first ? second : first;
      if (current.getAttribute('src') === url && current.classList.contains('is-shown')) return;
      holder.dataset.state = 'loading';
      incoming.onload = () => {
        if (incoming.getAttribute('src') !== url) return;
        incoming.classList.add('is-shown');
        if (current !== incoming) current.classList.remove('is-shown');
        holder.dataset.state = 'ready';
      };
      incoming.onerror = () => {
        if (incoming.getAttribute('src') !== url) return;
        holder.dataset.state = 'error';
        onError?.();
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

    function syncHour() {
      const slider = node('map-satellite-hour');
      if (!slider) return;
      slider.value = String(settings.hourStep);
      slider.disabled = !settings.night || Boolean(info?.night?.fixed_sun);
      const text = clockText(hour());
      const label = node('map-satellite-hour-label');
      if (label && label.textContent !== text) label.textContent = text;
      slider.setAttribute('aria-valuetext', text);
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
        season.disabled = !settings.clouds && !settings.night && !settings.snow;
      }
      const driftBox = node('map-satellite-drift');
      if (driftBox) {
        driftBox.checked = drift;
        driftBox.disabled = !settings.clouds;
      }
      const nightBox = node('map-satellite-night');
      if (nightBox) nightBox.checked = settings.night;
      const snowBox = node('map-satellite-snow');
      if (snowBox) snowBox.checked = settings.snow;
      syncHour();
      node('map-viewport')?.setAttribute('data-map-look', satellite ? 'satellite' : '');
    }

    function syncDownload() {
      const link = node('btn-download-current-map');
      if (!link) return;
      const href = link.getAttribute('href');
      if (!href || href === '#') return;
      const edge = node('map-edge-layer');
      const wanted = withLayers(href, {
        snow: snowShown ? settings.season : null,
        clouds: shown ? settings.season : null,
        night: nightShown ? { season: settings.season, hour: hour() } : null,
        edge: Boolean(edge && !edge.classList.contains('hidden')),
      });
      if (wanted !== href) link.setAttribute('href', wanted);
    }

    /* The printed maps: every cartographic style (Tolkien sepia, the
       political base, black-and-white print...) and the relief in a paper
       look. On the planet they are a printed globe. */
    const PAPER_LOOKS = new Set(['parchment', 'paper', 'vintage', 'ink_wash', 'woodcut', 'portolan']);
    function printedMap() {
      const st = appState();
      const view = Array.isArray(st.mapCatalog) ? st.mapCatalog.find(row => row.id === st.activeLayer) : null;
      if (view?.group === 'cartography') return true;
      return onRelief() && PAPER_LOOKS.has(st.mapPresentation?.map_style);
    }

    /* What the World map's planet should show (globe.js setSky): lit as a
       photograph whenever the Satellite sheet is the map, a printed globe
       when the map is a printed one. */
    function sky() {
      const st = appState();
      const image = node('active-map-img');
      const sheet = Boolean(satelliteLook() && onRelief() && st.activeWorldId && image?.getAttribute('src'));
      const atmosphere = st.mapPresentation?.planet_sky || null;
      if (!sheet) return { realistic: false, printed: printedMap(), atmosphere };
      // The planet wears the plain (equirectangular) pictures: it is its
      // own projection. The night needs the day's length, so it waits for
      // the season's description, as the map's does.
      const described = info && infoKey === `${st.activeWorldId}:${settings.season}`;
      const subsolar = described ? info.night?.subsolar?.[settings.hourStep] : null;
      return {
        realistic: true,
        atmosphere,
        snow: settings.snow ? snowUrl(st.activeWorldId, settings.season, '') : null,
        clouds: settings.clouds ? cloudUrl(st.activeWorldId, settings.season, drift ? frame : 0, '') : null,
        night: settings.night && described && info.night?.available
          ? { url: nightUrl(st.activeWorldId, settings.season, hour(), ''), subsolar: subsolar || null }
          : null,
      };
    }

    function syncGlobe() {
      win.planetGlobe?.setSky?.(sky());
    }

    function sync() {
      syncControls();
      syncGlobe();
      const st = appState();
      const image = node('active-map-img');
      const sheet = Boolean(satelliteLook() && onRelief() && st.activeWorldId && image?.getAttribute('src'));
      // Made in drawing order: the snow lies on the ground under the clouds.
      const snowHolder = snowLayer();
      const cloudHolder = layers();
      const nightHolder = nightLayer();
      const edgeHolder = edgeLayer();
      const cloudy = sheet && settings.clouds;
      const dark = sheet && settings.night;
      const snowy = sheet && settings.snow;
      snowHolder.classList.toggle('hidden', !snowy);
      if (!snowy) snowShown = '';
      cloudHolder.classList.toggle('hidden', !cloudy);
      nightHolder.classList.toggle('hidden', !dark);
      edgeHolder.classList.toggle('hidden', !sheet);
      if (!cloudy) {
        shown = '';
        stopDrift();
      }
      if (!dark) nightShown = '';
      if (!sheet) {
        syncDownload();
        return;
      }
      const src = image.getAttribute('src');
      place();
      show(edgeHolder, edgeUrl(st.activeWorldId, src));
      if (snowy) {
        snowShown = snowUrl(st.activeWorldId, settings.season, src);
        show(snowHolder, snowShown);
      }
      if (cloudy) {
        shown = cloudUrl(st.activeWorldId, settings.season, drift ? frame : 0, src);
        fade();
        show(cloudHolder, shown, () => status(t('Clouds are unavailable for this world.')));
        cloudHolder.dataset.frame = String(frame);
      }
      // The night waits for the world's day length, so the hour is its own.
      if (dark && info && infoKey === `${st.activeWorldId}:${settings.season}`) {
        nightShown = nightUrl(st.activeWorldId, settings.season, hour(), src);
        show(nightHolder, nightShown, () => status(t('The night side is unavailable for this world.')));
      }
      fade();
      if (cloudy || dark || snowy) describe(st.activeWorldId);
      else status('');
      syncDownload();
    }

    function watch(target, options, callback) {
      if (!target || !win.MutationObserver) return;
      const observer = new win.MutationObserver(callback);
      observer.observe(target, options);
      observers.push(observer);
    }

    function settleHour() {
      if (settle !== null) win.clearTimeout(settle);
      settle = win.setTimeout(() => { settle = null; sync(); }, HOUR_SETTLE_MS);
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
      // layers whenever its box changes.
      if (image && win.ResizeObserver) {
        const resized = new win.ResizeObserver(() => place());
        resized.observe(image);
        observers.push(resized);
      }
      node('map-style-select')?.addEventListener('change', syncControls);
      doc.addEventListener('cartovox:map-look-changed', syncGlobe);
      node('map-satellite-clouds')?.addEventListener('change', event => {
        settings.clouds = Boolean(event.target.checked);
        if (!settings.clouds) { drift = false; frame = 0; }
        save();
        sync();
      });
      node('map-satellite-season')?.addEventListener('change', event => {
        settings.season = SEASONS.includes(event.target.value) ? event.target.value : 'midsummer';
        frame = 0;
        save();
        sync();
        // One date with the Weather year and the Sky window: the season's day.
        const day = info?.season_days?.[settings.season];
        if (day != null) Helpers?.shareWorldDate?.(doc, appState().activeWorldId, day, 'satellite');
      });
      // A date moved there takes the saved season nearest it.
      doc.addEventListener?.(Helpers?.WORLD_DATE_EVENT || 'cartovox:world-date', event => {
        const detail = event.detail || {};
        const days = info?.season_days;
        if (detail.source === 'satellite' || !days || detail.worldId !== appState().activeWorldId) return;
        const index = Helpers?.nearestDay?.(SEASONS.map(season => days[season]), Number(detail.day), info.year_days) ?? -1;
        const season = SEASONS[index];
        if (!season || season === settings.season) return;
        settings.season = season;
        frame = 0;
        save();
        syncControls();
        sync();
      });
      node('map-satellite-snow')?.addEventListener('change', event => {
        settings.snow = Boolean(event.target.checked);
        save();
        sync();
      });
      node('map-satellite-drift')?.addEventListener('change', event => {
        drift = Boolean(event.target.checked);
        if (!drift) frame = 0;
        sync();
        scheduleDrift();
      });
      node('map-satellite-night')?.addEventListener('change', event => {
        settings.night = Boolean(event.target.checked);
        save();
        sync();
      });
      const slider = node('map-satellite-hour');
      // The night moves only when the author moves the hour; a dragged
      // slider asks once it rests.
      slider?.addEventListener('input', event => {
        settings.hourStep = Math.max(0, Math.min(HOUR_STEPS - 1, Math.round(Number(event.target.value) || 0)));
        syncHour();
        describeNow();
        settleHour();
      });
      slider?.addEventListener('change', () => {
        save();
        if (settle !== null) win.clearTimeout(settle);
        settle = null;
        sync();
      });
      sync();
    }

    function dispose() {
      doc.removeEventListener('cartovox:map-look-changed', syncGlobe);
      stopDrift();
      if (settle !== null) win.clearTimeout(settle);
      settle = null;
      for (const observer of observers) observer.disconnect();
      observers = [];
      initialized = false;
    }

    return Object.freeze({ init, dispose, sync, sky,
      settings: () => ({ ...settings, drift, frame, hour: hour() }) });
  }

  const api = { create, cloudOpacity, cloudUrl, nightUrl, snowUrl, edgeUrl, stepHour, clockText, withLayers,
    withClouds, SEASONS, DRIFT_FRAMES, HOUR_STEPS, EDGE_MARGIN };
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
