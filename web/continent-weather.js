/* CartoVox: the living world on a continent or region map.

   The World map plays the weather year (weather-year.js) and draws the
   Satellite look's clouds and night side (map-satellite.js). On a continent
   or region map (continent-maps.js) this draws them on the map's own frame,
   from GET …/continent-weather and …/region-weather
   (world/frame_weather.py):

   * While the Weather panel is open, its layer and step play over the map:
     the world's weather resampled into the map's frame, with the map's own
     coast and rivers drawn over it by the viewer, and the year's storms
     drawn through the frame's projection. The panel's step slider and Play
     drive it, as they drive the World map's loop. A frame stays on screen
     until the next has arrived, so the loop never shows a blank map.
   * In the Satellite look, on the Relief view, the Satellite controls'
     clouds (and their drift) and night side are drawn over the map: the
     World map's clouds, resampled; the night at the slider's hour, read as
     local time at the map's centre, with the map's own places lit.
   * A fine cell's reading and a place's card gain the weather year's day
     there: its date, the season as the people there name it, and the
     temperature, rain, wind and any storm near.

   Loads with the World workspace, after continent-maps.js. */
(function attachAtlasContinentWeather(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasContinentWeather = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function continentWeatherModule() {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  const measure = (kind, value, digits, options = {}) => Units.format(kind, value, { digits, ...options });
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* How the server draws these pictures (world/frame_weather.py VERSION): the
     browser keeps them for a year, so one drawn another way has its own
     address. */
  const DRAWN = '2';

  /* Pictures kept in the page (radar steps, cloud drift frames, nights). */
  const KEPT = 48;
  const DRIFT_FRAMES = 8;
  const DRIFT_STEP_MS = 2600;
  const CLOUD_OPACITY = 0.82;
  // A world whose author keeps one warmth all year tells its quarters by light.
  const LIGHT_NAMES = Object.freeze({ spring: 'lengthening days', summer: 'light season', autumn: 'shortening days', winter: 'dark season' });
  const SEASON_NAMES = Object.freeze({ spring: 'Spring', summer: 'Summer', autumn: 'Autumn', winter: 'Winter' });
  // A sentence the server wrote, from the message it sent beside its
  // English (world/ui_text.py); that English without one.
  const say = (message, english) => globalThis.AtlasInterfaceLanguage?.say?.(message, english)
    ?? String(english ?? '');
  // A compass point the server sends, as the Weather panel says it (weather-year.js).
  const compassWord = value => globalThis.AtlasWeatherYear?.compassWord?.(value) ?? String(value ?? '');

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[ch]);
  }

  /* The address of a picture or reading over an open map (`current` as
     continent-maps.js holds it). Exported for tests. */
  function weatherUrl(current, params) {
    const kind = current.region ? 'region' : 'continent';
    const subject = current.region
      ? { region: current.region, level: current.level || 'standard' } : { number: String(current.number) };
    const query = new URLSearchParams({ ...subject, ...params, drawn: DRAWN });
    return `/api/worlds/${encodeURIComponent(current.worldId)}/${kind}-weather?${query}`;
  }

  /* A path in latitude and longitude as runs of frame cells, broken where
     the projection cannot reach. Exported for tests. */
  function framePath(laea, frame, points) {
    const runs = [];
    let run = [];
    for (const point of points || []) {
      const at = laea?.toFraction(frame, Number(point.lat), Number(point.lon));
      if (!at || !Number.isFinite(at.fx) || !Number.isFinite(at.fy)) {
        if (run.length) runs.push(run);
        run = [];
        continue;
      }
      run.push([at.fx * frame.width, at.fy * frame.height]);
    }
    if (run.length) runs.push(run);
    return runs;
  }

  function create({ document: doc, window: win, redraw, current }) {
    const appState = () => globalThis.AtlasHelpers?.appState?.() || win.state || {};
    const satellite = () => win.AtlasMapSatellite;
    const pictures = new Map();
    // The Weather panel's year as it last said (weather-year.js).
    let weather = null;
    // What is on screen, kept while the next picture loads.
    const held = { radar: null, clouds: null, night: null };
    let sky = null;
    let skyKey = '';
    let driftFrame = 0;
    let driftTimer = 0;
    let cloudsWaiting = false;

    doc.addEventListener?.('cartovox:weather-year', event => {
      const before = weather;
      weather = event.detail || null;
      // A year that shut, or was read again, has no use for its frames still
      // on their way: a rebuild that rewrites the year's inputs as it starts
      // would have the server refuse them (region-wind.js).
      if (before?.open && (!weather?.open || weather.revision !== before.revision)) dropRadar();
      redraw();
    });

    function dropRadar() {
      for (const [url, entry] of pictures) {
        if (entry.ready || entry.failed || !url.includes('kind=radar')) continue;
        entry.image.onload = null;
        entry.image.onerror = null;
        entry.image.src = '';
        pictures.delete(url);
      }
    }
    for (const id of ['map-satellite-controls', 'map-style-select']) {
      const control = doc.getElementById(id);
      control?.addEventListener('change', () => redraw());
      control?.addEventListener('input', () => redraw());
    }
    // A new look is saved, then the World map's sheet arrives in it: the
    // map is drawn again in that look.
    doc.getElementById('active-map-img')?.addEventListener('load', () => redraw());

    function picture(url) {
      let entry = pictures.get(url);
      if (!entry) {
        const image = new win.Image();
        entry = { image, url, ready: false, failed: false };
        image.decoding = 'async';
        image.onload = () => { entry.ready = true; redraw(); };
        image.onerror = () => { entry.failed = true; redraw(); };
        image.src = url;
        pictures.set(url, entry);
        while (pictures.size > KEPT) pictures.delete(pictures.keys().next().value);
      }
      return entry;
    }

    function subjectKey(open) {
      return `${open.worldId}|${open.region || open.number}|${open.level || ''}|${open.info?.revision || ''}`;
    }

    /* The picture to show for `url`: it when it has arrived, else the one
       this slot last showed for the same map, so nothing goes blank. */
    function showing(slot, url, key) {
      const entry = picture(url);
      if (entry.ready) held[slot] = { key, entry };
      const kept = held[slot] && held[slot].key === key ? held[slot].entry : null;
      return { entry: entry.ready ? entry : kept, waiting: !entry.ready && !entry.failed };
    }

    function radarActive(open) {
      return Boolean(weather?.open && weather.worldId === open.worldId && open.projection === 'laea');
    }

    function satelliteActive(open) {
      return appState().mapPresentation?.map_style === 'satellite'
        && open.view === 'relief' && open.projection === 'laea';
    }

    function sheetBox(open, width, height) {
      const camera = open.camera;
      const frame = open.info.frame;
      return {
        x: (0 - camera.cx) * camera.scale + width / 2,
        y: (0 - camera.cy) * camera.scale + height / 2,
        width: frame.width * camera.scale,
        height: frame.height * camera.scale,
      };
    }

    function radarUrl(open, step) {
      return weatherUrl(open, {
        kind: 'radar', layer: weather.layer, step: String(step), steps: String(weather.steps),
        ice: weather.ice ? '1' : '0', ...(weather.revision ? { revision: weather.revision } : {}),
        rev: open.info.revision || '',
      });
    }

    /* The weather year's frame, under the map's coast and rivers. Draws in
       CSS pixels; returns whether a picture is still on its way. */
    function paintUnder(ctx, width, height) {
      const open = current();
      const stage = doc.getElementById('continent-stage');
      if (!open || !radarActive(open)) {
        stage?.removeAttribute('data-weather');
        return false;
      }
      const key = `${subjectKey(open)}|${weather.layer}|${weather.steps}|${weather.ice}`;
      const { entry, waiting } = showing('radar', radarUrl(open, weather.step), key);
      // The next step is asked for now, so Play finds it waiting.
      picture(radarUrl(open, (weather.step + 1) % Math.max(1, weather.steps)));
      if (entry) {
        const box = sheetBox(open, width, height);
        ctx.drawImage(entry.image, box.x, box.y, box.width, box.height);
      }
      stage?.setAttribute('data-weather', entry?.url === radarUrl(open, weather.step)
        ? `step-${weather.step}` : 'loading');
      return waiting;
    }

    /* A disc's weather stops at its rim: nothing storms in the dark past it. */
    function paintStorms(ctx, open, toScreen) {
      const frame = open.info.frame;
      const disc = open.info.disc;
      if (!disc || !ctx.clip) { drawStorms(ctx, open, toScreen); return; }
      const hub = [-frame.x_min_km / frame.cell_km, frame.y_max_km / frame.cell_km];
      const [x, y] = toScreen(hub[0], hub[1]);
      const [edge] = toScreen(hub[0] + Number(disc.rim_km) / frame.cell_km, hub[1]);
      ctx.save();
      ctx.beginPath();
      ctx.arc(x, y, edge - x, 0, Math.PI * 2);
      ctx.clip();
      drawStorms(ctx, open, toScreen);
      ctx.restore();
    }

    function drawStorms(ctx, open, toScreen) {
      const frame = open.info.frame;
      const laea = win.AtlasLaea;
      // Heatwaves and cold snaps of the step: a ring at each one's heart.
      for (const spell of weather?.spells || []) {
        const [centre] = framePath(laea, frame, [spell]);
        if (!centre) continue;
        const [sx, sy] = toScreen(centre[0][0], centre[0][1]);
        ctx.strokeStyle = spell.colour;
        ctx.lineWidth = 2;
        ctx.globalAlpha = 0.85;
        ctx.setLineDash?.([4, 3]);
        ctx.beginPath();
        ctx.arc(sx, sy, 9, 0, Math.PI * 2);
        ctx.stroke();
        ctx.setLineDash?.([]);
        ctx.globalAlpha = 1;
      }
      for (const mark of weather?.storms || []) {
        const cyclone = mark.kind === 'cyclone';
        ctx.strokeStyle = mark.colour;
        ctx.lineWidth = cyclone ? 2 : 1.4;
        ctx.globalAlpha = cyclone ? 0.9 : 0.65;
        for (const run of framePath(laea, frame, mark.path)) {
          ctx.beginPath();
          run.forEach(([x, y], index) => {
            const [sx, sy] = toScreen(x, y);
            if (index) ctx.lineTo(sx, sy); else ctx.moveTo(sx, sy);
          });
          ctx.stroke();
        }
        ctx.globalAlpha = 1;
        const [head] = framePath(laea, frame, mark.head ? [mark.head] : []);
        if (head) {
          const [hx, hy] = toScreen(head[0][0], head[0][1]);
          const radius = cyclone ? 4 + Math.max(0, Number(mark.head.wind) - 15) / 5 : 3;
          ctx.fillStyle = mark.colour;
          ctx.beginPath();
          ctx.arc(hx, hy, radius, 0, Math.PI * 2);
          ctx.fill();
          if (cyclone) {
            ctx.strokeStyle = 'rgba(255, 255, 255, 0.9)';
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.arc(hx, hy, radius + 2, 0, Math.PI * 2);
            ctx.stroke();
          }
        }
        for (const run of framePath(laea, frame, mark.landfalls)) {
          for (const [x, y] of run) {
            const [lx, ly] = toScreen(x, y);
            ctx.strokeStyle = mark.colour;
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            ctx.arc(lx, ly, 6, 0, Math.PI * 2);
            ctx.stroke();
          }
        }
      }
    }

    async function loadSky(open, season) {
      const key = `${subjectKey(open)}|${season}`;
      if (skyKey === key) return;
      skyKey = key;
      sky = null;
      try {
        const response = await win.fetch(weatherUrl(open, { kind: 'sky', season }));
        const body = await response.json();
        if (skyKey !== key) return;
        sky = response.ok ? body : { available: false, night: { available: false } };
      } catch (_error) {
        if (skyKey === key) sky = { available: false, night: { available: false } };
      }
      redraw();
    }

    function dayHours() {
      return Number(sky?.night?.day_length_hours) > 0 ? Number(sky.night.day_length_hours) : 24;
    }

    function scheduleDrift(on) {
      if (!on) {
        if (driftTimer) win.clearTimeout(driftTimer);
        driftTimer = 0;
        driftFrame = 0;
        return;
      }
      if (driftTimer) return;
      driftTimer = win.setTimeout(() => {
        driftTimer = 0;
        // The next drift step waits for the picture before it.
        if (!cloudsWaiting) driftFrame = (driftFrame + 1) % DRIFT_FRAMES;
        redraw();
      }, DRIFT_STEP_MS);
    }

    /* Clouds, the night side and the year's storms, over the coast and
       rivers and under the names. Draws in CSS pixels. */
    function paintOver(ctx, width, height, toScreen) {
      const open = current();
      const stage = doc.getElementById('continent-stage');
      if (!open) return false;
      let waiting = false;
      const settings = satellite()?.instance?.settings?.() || null;
      const look = settings && satelliteActive(open);
      const box = sheetBox(open, width, height);
      if (look && settings.clouds) {
        scheduleDrift(Boolean(settings.drift));
        const url = weatherUrl(open, { kind: 'clouds', season: settings.season,
          frame: String(settings.drift ? driftFrame : 0) });
        const shown = showing('clouds', url, `${subjectKey(open)}|${settings.season}`);
        cloudsWaiting = shown.waiting;
        if (shown.entry) {
          const zoom = open.camera.scale / Math.max(open.camera.fit, 1e-9);
          // A map of a part of the world is already close in: its ground
          // shows a little through the cloud, more as it is zoomed.
          ctx.globalAlpha = CLOUD_OPACITY * (satellite()?.cloudOpacity?.(zoom) ?? 1);
          ctx.drawImage(shown.entry.image, box.x, box.y, box.width, box.height);
          ctx.globalAlpha = 1;
        }
        stage?.setAttribute('data-clouds', shown.entry ? 'ready' : 'loading');
        waiting = waiting || shown.waiting;
      } else {
        scheduleDrift(false);
        stage?.removeAttribute('data-clouds');
      }
      if (look && (settings.clouds || settings.night)) loadSky(open, settings.season);
      // A sun standing over a disc's hub never sets: its night layer is the
      // light lower toward the rim, the same at every hour.
      if (look && settings.night && sky) {
        const hour = sky.night?.permanent_day ? 0 : satellite().stepHour(settings.hourStep, dayHours());
        const url = weatherUrl(open, { kind: 'night', season: settings.season, hour: hour.toFixed(3) });
        const shown = showing('night', url, `${subjectKey(open)}|night`);
        if (shown.entry) ctx.drawImage(shown.entry.image, box.x, box.y, box.width, box.height);
        stage?.setAttribute('data-night', shown.entry ? 'ready' : 'loading');
        waiting = waiting || shown.waiting;
      } else {
        stage?.removeAttribute('data-night');
      }
      if (radarActive(open)) paintStorms(ctx, open, toScreen);
      status(open, look ? settings : null);
      return waiting;
    }

    function statusLine() {
      const stage = doc.getElementById('continent-stage');
      if (!stage) return null;
      let line = doc.getElementById('continent-living');
      if (!line) {
        line = doc.createElement('p');
        line.id = 'continent-living';
        line.className = 'continent-living';
        line.setAttribute('role', 'status');
        line.setAttribute('aria-live', 'polite');
        stage.appendChild(line);
      }
      return line;
    }

    function status(open, settings) {
      const parts = [];
      if (radarActive(open) && weather.date?.label) {
        parts.push(t('Weather year on this map: {date}', { date: say(weather.date.i18n?.label, weather.date.label) }));
      }
      if (settings?.night && sky?.night?.permanent_day) {
        parts.push(t('The sun stands over the hub: always day here, the light lower toward the rim.'));
      } else if (settings?.night && sky?.night?.available) {
        const clock = satellite()?.clockText?.(satellite().stepHour(settings.hourStep, dayHours())) || '';
        parts.push(t('Night at {time} local time; {towns} places lit.', { time: clock, towns: sky.night.towns }));
      }
      const line = parts.length ? statusLine() : doc.getElementById('continent-living');
      if (!line) return;
      const text = parts.join(' ');
      if (line.textContent !== text) line.textContent = text;
      line.hidden = !text;
      // Above the zoom corner, whatever its height: a fixed 32px put the
      // date across Fit and Fullscreen. The locator then stands above this.
      const corner = doc.getElementById('map-dock-corner');
      const stage = line.parentElement;
      if (text && corner?.offsetParent && stage) {
        const gap = stage.getBoundingClientRect().bottom - corner.getBoundingClientRect().top;
        line.style.bottom = `${Math.max(8, Math.round(gap + 8))}px`;
      }
    }

    // -- the weather year's day at a point --------------------------------

    function today() {
      return { step: Number(weather?.step) || 0, steps: Number(weather?.steps) || 12 };
    }

    function weatherHtml(reading) {
      if (!reading?.available) return '';
      // A disc's year is its globe's, seen from above its pole; under a sun
      // standing over the hub it has no seasons (world/frame_weather.py).
      const hubSun = reading.disc?.sun === 'hub';
      const season = hubSun ? t('None: the sun stands over the hub')
        : reading.by_light && LIGHT_NAMES[reading.season] ? t(LIGHT_NAMES[reading.season])
          : SEASON_NAMES[reading.season] ? t(SEASON_NAMES[reading.season]) : (reading.season || '');
      const note = hubSun
        ? t('The weather year’s day here, under a sun that never moves: no seasons and no night. Never a forecast.')
        : reading.disc ? t('The weather year’s day here, from the disc’s seasons on this map’s ground; never a forecast.')
          : t('The weather year’s day here, from the planet’s seasons on this map’s ground; never a forecast.');
      const rows = [
        [t('Date'), say(reading.i18n?.date, reading.date)],
        [t('Season'), season],
        [t('Temperature'), `${measure('temperature-c', reading.temperature_c, 1, { fixed: true })}`],
        [t('Rain'), reading.wet ? t('Wet') : t('Dry')],
        [t('Wind'), t('{speed} toward {compass}', { speed: measure('wind-ms', reading.wind_ms, 1), compass: compassWord(reading.wind_toward) })],
      ];
      for (const storm of reading.storms || []) {
        const kind = storm.kind === 'frontal' ? t('winter front') : storm.kind === 'cyclone' ? t('cyclone') : storm.kind;
        rows.push([t('Storm'), t('{name}, {km} away', { name: storm.name || kind, km: measure('distance-km', storm.distance_km) })]);
        if (storm.gust) rows.push([t('Gusts'), measure('wind-ms', storm.gust)]);
      }
      for (const spell of reading.spells || []) {
        rows.push(spell.kind === 'heatwave'
          ? [t('Heatwave'), t('up to {temperature}', { temperature: measure('temperature-c', spell.temperature_c) })]
          : [t('Cold snap'), t('down to {temperature}', { temperature: measure('temperature-c', spell.temperature_c) })]);
      }
      const extremes = reading.extremes || {};
      if (extremes.heatwave_days != null) {
        rows.push([t('Heatwaves'), t('{days} days a year, peak {temperature}', {
          days: extremes.heatwave_days, temperature: measure('temperature-c', extremes.heatwave_peak_c) })]);
      }
      if (extremes.gust_1yr_ms != null) {
        rows.push([t('Strongest gusts'), t('{yearly} a year, {decade} a decade', {
          yearly: measure('wind-ms', extremes.gust_1yr_ms), decade: measure('wind-ms', extremes.gust_10yr_ms) })]);
      }
      // A plain block: the cell inspector makes its own <section>s tabs.
      return `<div class="continent-weather-today" data-weather-today="${escapeHtml(reading.step)}">
        <h4 class="continent-reading-head">${escapeHtml(t('Weather today'))}</h4>
        <dl class="continent-reading">${rows.map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`).join('')}</dl>
        <p class="continent-reading-note">${escapeHtml(reading.day_note ? `${note} ${say(reading.i18n?.day_note, reading.day_note)}` : note)}</p>
      </div>`;
    }

    async function append(host, open, fx, fy) {
      if (!host || !(fx >= 0 && fx <= 1 && fy >= 0 && fy <= 1)) return;
      const { step, steps } = today();
      try {
        const response = await win.fetch(weatherUrl(open, {
          kind: 'at', fx: fx.toFixed(6), fy: fy.toFixed(6), step: String(step), steps: String(steps) }));
        const body = await response.json();
        if (!response.ok || current() !== open || !host.isConnected) return;
        host.querySelector('.continent-weather-today')?.remove();
        host.insertAdjacentHTML('beforeend', weatherHtml(body));
      } catch (_error) { /* the reading stands without it */ }
    }

    /* A fine cell's reading gains the weather year's day there. */
    function annotateReading(host, cell) {
      const open = current();
      if (!open || !cell) return;
      const at = win.AtlasLaea?.toFraction(open.info.frame, Number(cell.latitude), Number(cell.longitude));
      if (at) append(host, open, at.fx, at.fy);
    }

    /* A place's card gains the weather year's day at the place. */
    function annotateCard(card, body) {
      const open = current();
      const place = body?.place;
      if (!open || !card || body?.type !== 'place' || !place) return;
      let at = Array.isArray(place.at) ? { fx: Number(place.at[0]), fy: Number(place.at[1]) } : null;
      if (!at && Number.isFinite(Number(place.lat))) {
        at = win.AtlasLaea?.toFraction(open.info.frame, Number(place.lat), Number(place.lon));
      }
      if (at) append(card, open, at.fx, at.fy);
    }

    function reset() {
      held.radar = held.clouds = held.night = null;
      sky = null;
      skyKey = '';
      scheduleDrift(false);
      const line = doc.getElementById('continent-living');
      if (line) { line.textContent = ''; line.hidden = true; }
    }

    return Object.freeze({
      paintUnder, paintOver, annotateReading, annotateCard, reset,
      state: () => ({ weather: weather ? { ...weather } : null, sky, driftFrame }),
    });
  }

  return { create, weatherUrl, framePath };
}));
