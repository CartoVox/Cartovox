/*
 * CartoVox Travel domain.
 *
 * Route mathematics and server contracts stay in world.travel. This module
 * owns browser catalog state, journey rendering, solving, and listeners.
 */
(function (root, factory) {
  'use strict';
  const formatting = typeof module !== 'undefined' && module.exports
    ? require('./formatting.js') : root?.AtlasFormatting;
  const api = Object.freeze(factory(formatting));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTravel = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (formatting) {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-US's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
  const TravelDraw = typeof module !== 'undefined' && module.exports
    ? require('./travel-draw.js') : globalThis.AtlasTravelDraw;
  // The result card's words in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // A history year as the world's calendar writes it (web/world-calendar.js,
  // FK-12): "1204 TA"; with no eras set, the year as it is.
  const calendarYear = year => globalThis.AtlasWorldCalendar?.year?.(year) ?? year;
  // A sentence the server wrote, from the message it sent beside its
  // English (world/ui_text.py); that English without one.
  const say = (message, english) => globalThis.AtlasInterfaceLanguage?.say?.(message, english)
    ?? String(english ?? '');

  /* Fixed English values the server sends (a verdict, a storm's category, a
     compass point, a tide, the ground underfoot), said through literal
     messages so tools/update_interface_languages.py can check each one. A
     value not listed stays as it came. */
  function known(words, value) {
    return Object.hasOwn(words, value) ? words[value] : String(value ?? '');
  }
  // A place's tier (world/region_travel.py, world/travel_inputs.py).
  const tierWord = value => (value ? known({
    Capital: t('Capital'), City: t('City'), Town: t('Town'), Village: t('Village'), Hamlet: t('Hamlet'),
    Castle: t('Castle'), 'Regional centre': t('Regional centre'),
  }, value) : '');
  const verdictWord = value => known({
    fair: t('fair'), unsettled: t('unsettled'), dangerous: t('dangerous'),
  }, value);
  const categoryWord = value => known({
    'tropical storm': t('tropical storm'), 'category 1': t('category 1'), 'category 2': t('category 2'),
    'category 3': t('category 3'), 'category 4': t('category 4'), 'category 5': t('category 5'),
    gale: t('gale'),
  }, value);
  const compassWord = value => known({
    N: t('N'), NE: t('NE'), E: t('E'), SE: t('SE'), S: t('S'), SW: t('SW'), W: t('W'), NW: t('NW'),
  }, value);
  const tideWord = value => known({
    'spring tide': t('spring tide'), 'neap tide': t('neap tide'),
    'between springs and neaps': t('between springs and neaps'),
    'no spring or neap tides': t('no spring or neap tides'),
  }, value);
  // The departure day's tide table from the tide solved on the sea floor
  // (world/tide_year.py harbour_day): high waters by the world's own clock.
  const tideClock = hour => {
    const minutes = Math.round(Number(hour || 0) * 60);
    return `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`;
  };
  const solvedTideLine = table => {
    const highs = (table?.high_waters || []).map(row => tideClock(row.hour));
    if (!highs.length) return '';
    return `<span data-travel-solved-tide>${escapeHtml(t('high water {times} · {range} m today', {
      times: highs.join(', '), range: table.range_today_m }))}</span>`;
  };
  // world/desert_ground.py underfoot_words, at midday and under a fixed star.
  const underfootWords = value => known({
    'too hot to walk on at midday; burns bare skin in seconds': t('too hot to walk on at midday; burns bare skin in seconds'),
    'punishing at midday; boots and rest in the shade': t('punishing at midday; boots and rest in the shade'),
    'hot underfoot at midday': t('hot underfoot at midday'),
    'walkable at midday, even barefoot': t('walkable at midday, even barefoot'),
    'too hot to walk on at every hour; burns bare skin in seconds': t('too hot to walk on at every hour; burns bare skin in seconds'),
    'punishing at every hour; boots and rest in the shade': t('punishing at every hour; boots and rest in the shade'),
    'hot underfoot at every hour': t('hot underfoot at every hour'),
    'walkable at every hour, even barefoot': t('walkable at every hour, even barefoot'),
  }, value);
  // world/desert_ground.py MATERIALS labels; English reads them in lower case.
  function groundWord(value) {
    const said = known({
      'White gypsum sand': t('White gypsum sand'), 'Pale quartz sand': t('Pale quartz sand'),
      'Golden sand': t('Golden sand'), 'Red iron-stained sand': t('Red iron-stained sand'),
      'Black volcanic sand': t('Black volcanic sand'), 'Salt flat': t('Salt flat'),
      'Stony desert': t('Stony desert'), 'Desert ground': t('Desert ground'),
    }, value);
    return said === String(value ?? '') ? said.toLowerCase() : said;
  }
  // world/ground_forcing.py GROUND_STATUS_NOTES, by reason.
  function groundStatusNote(status) {
    const notes = {
      missing_climate: t('Ground temperature is unavailable because saved seasonal air temperatures are missing.'),
      missing_biome: t('Ground temperature is unavailable because the saved surface classification is missing.'),
      invalid_inputs: t('Ground temperature is unavailable because its saved inputs are invalid.'),
      nonconverged: t('Ground temperature is unavailable because the daily heat cycle did not settle within the solver limit.'),
    };
    return Object.hasOwn(notes, status?.reason) ? notes[status.reason] : String(status?.note || '');
  }

  /* One row per journal entry, in the order travelled: the days it covers,
     its ground, where the traveller is at its middle, the distance it covers
     and the journal's own sentence. A spreadsheet or a campaign tool can
     read it; the first rows say which journey it is. */
  function csvField(value) {
    const text = value === null || value === undefined ? '' : String(value);
    return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  }
  const ASSUMED_GROUND = Object.freeze({ sea: 'open sea', lake: 'lake water', land: 'dry land',
    peaks: 'peaks above the flight ceiling' });
  function journeyCsv(result) {
    const rows = [
      ['From', 'To', 'Mode', 'Season', 'Route', 'Party size', 'Year', 'Calendar year', 'History branch', 'History basis', 'Distance (km)', 'Days'],
      [result.start?.name, result.end?.name, result.mode_label, result.season_label,
        result.drawn ? 'Drawn by hand' : result.profile_label || 'Balanced', result.party_size || 4, result.year,
        result.year === null || result.year === undefined ? '' : calendarYear(result.year),
        result.history_branch || 'canon', result.history?.basis || 'current_world', result.distance_km, result.travel_days],
      // Where a drawn line crosses what the party cannot, and how it was counted.
      ...(result.drawn?.crossings?.length ? [[], ['Assumed for', 'Taken by', 'Distance (km)', 'Days'],
        ...result.drawn.crossings.map(row => [ASSUMED_GROUND[row.kind] || row.kind, row.by, row.km, row.days ?? ''])] : []),
      [],
      ['First day', 'Last day', 'Entry', 'Ground', 'Latitude', 'Longitude', 'Distance (km)', 'Journal'],
      ...(result.journal || []).map(row => [row.day, row.until, row.title, row.ground,
        row.lat, row.lon, row.distance_km, row.text]),
    ];
    return rows.map(row => row.map(csvField).join(',')).join('\r\n') + '\r\n';
  }

  function xmlText(value) {
    return String(value ?? '').replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, '')
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function arcKm(a, b, radiusKm) {
    const rad = Math.PI / 180;
    const dLat = (b[1] - a[1]) * rad;
    const dLon = (b[0] - a[0]) * rad;
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(a[1] * rad) * Math.cos(b[1] * rad) * Math.sin(dLon / 2) ** 2;
    return 2 * radiusKm * Math.asin(Math.min(1, Math.sqrt(h)));
  }

  /* The route as GPX 1.1: the solved path as a track, and the start, the
     end and each journal entry as waypoints, so a campaign or hiking tool
     can replay it. A land route carries its heights, read from the
     route's own elevation profile by the share of the way travelled; a
     ship's track is at sea level and carries none. */
  function journeyGpx(result, radiusKm = 6371) {
    const coordinates = (result?.route?.coordinates || [])
      .filter(point => Array.isArray(point) && Number.isFinite(point[0]) && Number.isFinite(point[1]));
    if (coordinates.length < 2) return null;
    const radius = Number(radiusKm) > 0 ? Number(radiusKm) : 6371;
    const along = [0];
    for (let index = 1; index < coordinates.length; index += 1) {
      along.push(along[index - 1] + arcKm(coordinates[index - 1], coordinates[index], radius));
    }
    const total = along[along.length - 1] || 1;
    const samples = result.mode === 'ship' ? [] : (result.elevation_profile?.samples || [])
      .filter(row => Number.isFinite(row.distance_km) && Number.isFinite(row.elevation_m));
    const profileTotal = samples.length ? samples[samples.length - 1].distance_km || 1 : 1;
    function height(share) {
      if (!samples.length) return null;
      const target = share * profileTotal;
      let index = samples.findIndex(row => row.distance_km >= target);
      if (index <= 0) return samples[Math.max(0, index)].elevation_m;
      const a = samples[index - 1];
      const b = samples[index];
      const t = (target - a.distance_km) / Math.max(1e-9, b.distance_km - a.distance_km);
      return a.elevation_m + (b.elevation_m - a.elevation_m) * t;
    }
    const point = (tag, lon, lat, inner) => `  <${tag} lat="${Number(lat).toFixed(5)}" lon="${Number(lon).toFixed(5)}">${inner}</${tag}>\n`;
    const title = `${result.start?.name || 'Start'} → ${result.end?.name || 'End'}`;
    const dated = result.year !== null && result.year !== undefined;
    const assumed = (result.drawn?.crossings || [])
      .map(row => `${ASSUMED_GROUND[row.kind] || row.kind} ${row.km} km by ${row.by}`).join(', ');
    const summary = [result.mode_label, result.season_label, result.drawn ? 'Drawn by hand' : result.profile_label || 'Balanced',
      `${result.party_size || 4} travellers`, dated ? `Year ${calendarYear(result.year)} · ${result.history?.branch_title || result.history_branch || 'Canon'} (${result.history_branch || 'canon'}) · ${result.history?.basis || 'canon'} · ${result.history?.status || 'unknown'}` : 'Current saved world']
      .filter(Boolean).join(' · ');
    const note = `${summary}; ${result.distance_km} km in ${result.travel_days} days. Coordinates are this world's own `
      + `degrees; its radius is ${localeNumber(Math.round(radius))} km, so a tool that assumes Earth `
      + 'measures distances off by the ratio of the two radii.'
      + (assumed ? ` Assumed along the line: ${assumed}.` : '')
      + (dated ? ` ${result.history?.note || ''} ${result.history?.physical_basis || ''}` : '');
    const first = coordinates[0];
    const last = coordinates[coordinates.length - 1];
    let body = point('wpt', first[0], first[1], `<name>${xmlText(result.start?.name || 'Start')}</name><type>start</type>`);
    for (const row of result.journal || []) {
      if (!Number.isFinite(row.lat) || !Number.isFinite(row.lon)) continue;
      body += point('wpt', row.lon, row.lat,
        `<name>${xmlText(row.title)}</name><desc>${xmlText(row.text)}</desc><type>${xmlText(row.ground || 'journal')}</type>`);
    }
    body += point('wpt', last[0], last[1], `<name>${xmlText(result.end?.name || 'End')}</name><type>end</type>`);
    const track = coordinates.map((coordinate, index) => {
      const ele = height(along[index] / total);
      return `    <trkpt lat="${coordinate[1].toFixed(5)}" lon="${coordinate[0].toFixed(5)}">`
        + (ele === null ? '' : `<ele>${Math.round(ele)}</ele>`) + '</trkpt>\n';
    }).join('');
    return '<?xml version="1.0" encoding="UTF-8"?>\n'
      + '<gpx version="1.1" creator="CartoVox" xmlns="http://www.topografix.com/GPX/1/1">\n'
      + `  <metadata><name>${xmlText(title)}</name><desc>${xmlText(note)}</desc></metadata>\n`
      + body
      + `  <trk><name>${xmlText(title)}</name><type>${xmlText(result.mode_label || result.mode || '')}</type>\n`
      + `   <trkseg>\n${track}   </trkseg>\n  </trk>\n</gpx>\n`;
  }

  const trackWork = (task, options) => Helpers.trackWork(task, options);

  /* Travel opens on a journey rather than an empty planner: from the
     capital to its nearest port, the first road a party out of the seat
     of power takes to the sea. A capital that is itself a port goes to
     the next port along; a world (or region) without ports goes to the
     capital's nearest neighbour. */
  function suggestedEndpoints(places) {
    if (!places || places.length < 2) return null;
    const origin = places.find(place => place.tier === 'Capital') || places[0];
    const others = places.filter(place => place.id !== origin.id);
    const ports = others.filter(place => place.port);
    const nearest = (ports.length ? ports : others).reduce((best, place) => {
      const dlon = Math.min(Math.abs(place.lon - origin.lon), 360 - Math.abs(place.lon - origin.lon));
      const score = (place.lat - origin.lat) ** 2 + (dlon * Math.cos(origin.lat * Math.PI / 180)) ** 2;
      return !best || score < best.score ? { id: place.id, score } : best;
    }, null);
    return nearest ? { start: origin.id, end: nearest.id, port: ports.length > 0 } : null;
  }

  /* A phrase the world sends in lower case ("ore, tools and worked iron")
     opening a row, as every other row's name opens. */
  function sentence(text) {
    const value = String(text || '');
    return value ? value.charAt(0).toLocaleUpperCase() + value.slice(1) : value;
  }

  function create(context = {}) {
    const doc = context.document;
    const win = context.window || (typeof window !== 'undefined' ? window : null);
    const state = context.state || {};
    const request = context.fetch;
    const escapeHtml = formatting.escapeHtml;
    const displayUnit = context.displayUnit;
    let initialized = false;
    let solveVersion = 0;
    let solving = false;
    let solvedInputs = null;
    let suggestion = null;

    function travelElements() {
      return {
        start: doc.getElementById('travel-start'),
        end: doc.getElementById('travel-end'),
        startName: doc.getElementById('travel-start-name'),
        endName: doc.getElementById('travel-end-name'),
        pickStart: doc.getElementById('travel-pick-start'),
        pickEnd: doc.getElementById('travel-pick-end'),
        assumptionsSummary: doc.getElementById('travel-assumptions-summary'),
        mode: doc.getElementById('travel-mode'),
        rimSpeedField: doc.getElementById('travel-rim-speed-field'),
        rimSpeed: doc.getElementById('travel-rim-speed'),
        season: doc.getElementById('travel-season'),
        profile: doc.getElementById('travel-profile'),
        partySize: doc.getElementById('travel-party-size'),
        year: doc.getElementById('travel-year'),
        setOut: doc.getElementById('travel-set-out-day'),
        historyBranch: doc.getElementById('travel-history-branch'),
        historyNote: doc.getElementById('travel-history-note'),
        solve: doc.getElementById('travel-solve'),
        saveCampaign: doc.getElementById('travel-save-campaign'),
        swap: doc.getElementById('travel-swap'),
        note: doc.getElementById('travel-note'),
        regionNote: doc.getElementById('travel-region-note'),
        title: doc.getElementById('travel-title'),
        subtitle: doc.getElementById('travel-subtitle'),
        image: doc.getElementById('travel-map-image'),
        tiles: doc.getElementById('travel-map-tiles'),
        overlay: doc.getElementById('travel-route-overlay'),
        empty: doc.getElementById('travel-map-empty'),
        results: doc.getElementById('travel-results'),
        overview: doc.getElementById('travel-overview'),
        summary: doc.getElementById('travel-summary'),
        report: doc.getElementById('travel-report'),
        foot: doc.getElementById('travel-map-foot'),
        resultState: doc.getElementById('travel-result-state'),
        writeScene: doc.getElementById('travel-write-scene'),
        downloadCsv: doc.getElementById('travel-download-csv'),
        downloadGpx: doc.getElementById('travel-download-gpx'),
        journalLink: doc.getElementById('travel-open-journal'),
        map: doc.getElementById('travel-map-canvas') || doc.getElementById('travel-map'),
        stage: doc.getElementById('travel-map-stage'),
        mapView: doc.getElementById('travel-map-view'),
        zoomIn: doc.getElementById('travel-zoom-in'),
        zoomOut: doc.getElementById('travel-zoom-out'),
        zoomFit: doc.getElementById('travel-zoom-fit'),
        weather: doc.getElementById('travel-weather'),
        departure: doc.getElementById('travel-departure-day'),
        departureDate: doc.getElementById('travel-departure-date'),
        weatherSeed: doc.getElementById('travel-weather-seed'),
        weatherRandomize: doc.getElementById('btn-travel-weather-randomize'),
        weatherSummary: doc.getElementById('travel-weather-summary'),
        weatherSweep: doc.getElementById('travel-weather-sweep'),
        weatherTides: doc.getElementById('travel-weather-tides'),
        weatherTimeline: doc.getElementById('travel-weather-timeline'),
        weatherNote: doc.getElementById('travel-weather-note'),
        scope: doc.getElementById('travel-scope'),
        itinerary: doc.getElementById('travel-itinerary'),
        stops: doc.getElementById('travel-stops'),
        addStop: doc.getElementById('travel-add-stop'),
        scopeRegion: doc.getElementById('travel-scope-region'),
        scopePlanet: doc.getElementById('travel-scope-planet'),
        wayFind: doc.getElementById('travel-way-find'),
        wayDraw: doc.getElementById('travel-way-draw'),
        face: doc.getElementById('travel-face'),
        faceFront: doc.getElementById('travel-face-front'),
        faceBack: doc.getElementById('travel-face-back'),
        drawHelp: doc.getElementById('travel-draw-help'),
        drawTools: doc.getElementById('travel-draw-tools'),
        drawCount: doc.getElementById('travel-draw-count'),
        drawUndo: doc.getElementById('travel-draw-undo'),
        drawClear: doc.getElementById('travel-draw-clear'),
        drawFinish: doc.getElementById('travel-draw-finish'),
        drawOverlay: doc.getElementById('travel-draw-overlay'),
        setup: doc.getElementById('travel-setup'),
      };
    }

    /* --- weather for this journey ------------------------------------------
       The route is solved once; only the day it leaves changes here. The
       storms are the same seeded year the Weather panel shows. */
    const WEATHER_DEBOUNCE_MS = 320;
    let weatherVersion = 0;
    let weatherTimer = null;

    function resetRouteWeather() {
      const el = travelElements();
      weatherVersion += 1;
      state.travelWeather = null;
      state.travelWeatherRoute = null;
      if (weatherTimer !== null) {
        (win?.clearTimeout || clearTimeout)(weatherTimer);
        weatherTimer = null;
      }
      el.weather?.classList.add('hidden');
      [el.departure, el.weatherSeed, el.weatherRandomize]
        .forEach(control => { if (control) control.disabled = true; });
      if (el.weatherSummary) el.weatherSummary.innerHTML = '';
      if (el.weatherSweep) el.weatherSweep.innerHTML = '';
      if (el.weatherTides) el.weatherTides.innerHTML = '';
      if (el.weatherTimeline) el.weatherTimeline.innerHTML = '';
      if (el.weatherNote) el.weatherNote.textContent = '';
      doc.querySelector?.('#travel-route-overlay .travel-weather-marks')?.remove();
    }

    function weatherBody() {
      const el = travelElements();
      const result = state.travelResult;
      if (!result?.route?.coordinates) return null;
      const seed = el.weatherSeed?.value ?? '';
      // A region journey reads the planet's year with the region's own
      // temperatures (world/region_travel.py route_weather).
      const region = result.scope === 'region';
      return {
        ...(region ? { scope: 'region' } : {}), ...(result.across_edge ? { face: 'edge' } : result.face ? { face: result.face } : {}),
        // Over the Edge a leg's days are not its km: the route says each one's share.
        route: { coordinates: result.route.coordinates, ...(result.route.stages ? { stages: result.route.stages } : {}) },
        travel_days: result.travel_days,
        mode: region && result.mode !== 'ship' ? 'foot' : result.mode,
        departure_day: Number(el.departure?.value || 0),
        seed: seed === '' ? '' : String(Math.max(0, Math.floor(Number(seed) || 0))),
        start_name: result.start?.name || '',
        end_name: result.end?.name || '',
      };
    }

    async function loadRouteWeather() {
      const el = travelElements();
      const body = weatherBody();
      if (!body || !el.weather || !state.activeWorldId) return;
      const worldId = state.activeWorldId;
      const version = ++weatherVersion;
      const routeResult = state.travelResult;
      state.travelWeather = null;
      state.travelWeatherRoute = null;
      [el.weatherSummary, el.weatherSweep, el.weatherTides, el.weatherTimeline]
        .forEach(host => { if (host) host.innerHTML = ""; });
      doc.querySelector?.("#travel-route-overlay .travel-weather-marks")?.remove();
      el.weather.classList.remove('hidden');
      [el.departure, el.weatherSeed, el.weatherRandomize]
        .forEach(control => { if (control) control.disabled = false; });
      if (el.weatherNote) el.weatherNote.textContent = t('Reading the weather along the way…');
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/weather-year/route`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || t('Could not read the weather for this journey'));
        if (version !== weatherVersion || state.activeWorldId !== worldId || state.travelResult !== routeResult) return;
        if (!data.available) {
          state.travelWeather = null;
          state.travelWeatherRoute = null;
          // No arrival to name: the line above would be the last journey's.
          if (el.departureDate) el.departureDate.textContent = '';
          if (el.weatherNote) el.weatherNote.textContent = data.note ? say(data.i18n?.note, data.note) : t('This world has no year to read.');
          return;
        }
        state.travelWeather = data;
        state.travelWeatherRoute = routeResult;
        if (el.departure) el.departure.max = String(Math.max(1, Math.ceil(data.year_days) - 1));
        if (el.weatherSeed && el.weatherSeed.value === '') el.weatherSeed.value = String(data.seed);
        // A region journey's temperatures are the region's own (world/region_travel.py).
        if (el.weatherNote) el.weatherNote.textContent = data.region ? t('Temperatures are read on the region’s own ground; the seasons and storms are the planet’s.') : '';
        renderRouteWeather(data);
        // A rolled road takes the day's weather from this reading.
        if (state.travelRoadOn && state.travelResult === routeResult) rollRoad();
      } catch (error) {
        if (version === weatherVersion && el.weatherNote) el.weatherNote.textContent = error.message;
      }
    }

    function scheduleRouteWeather() {
      weatherVersion += 1;
      state.travelWeather = null;
      state.travelWeatherRoute = null;
      const el = travelElements();
      if (el.departureDate && el.departure) {
        el.departureDate.textContent = t('Day {day} · reading…', { day: Number(el.departure.value) + 1 });
      }
      if (weatherTimer !== null) (win?.clearTimeout || clearTimeout)(weatherTimer);
      weatherTimer = (win?.setTimeout || setTimeout)(() => {
        weatherTimer = null;
        loadRouteWeather();
      }, WEATHER_DEBOUNCE_MS);
    }

    function randomizeRouteWeather() {
      const el = travelElements();
      if (el.weatherSeed) el.weatherSeed.value = String(Math.floor(Math.random() * 2147483647));
      loadRouteWeather();
    }

    function chooseDeparture(day) {
      const el = travelElements();
      if (!el.departure) return;
      el.departure.value = String(Math.round(Number(day) || 0));
      loadRouteWeather();
    }

    function verdictClass(verdict) {
      return verdict === 'fair' ? 'is-fair' : verdict === 'dangerous' ? 'is-dangerous' : 'is-unsettled';
    }

    /* "2 cyclones, 1 front within reach", each count in its own number. */
    function stormsWithin(cyclones, fronts) {
      if (!cyclones && !fronts) return t('no storm of this year within reach');
      return t('{cyclones}, {fronts} within reach', {
        cyclones: cyclones === 1 ? t('1 cyclone') : t('{count} cyclones', { count: cyclones }),
        fronts: fronts === 1 ? t('1 front') : t('{count} fronts', { count: fronts }),
      });
    }

    function renderRouteWeather(data) {
      const el = travelElements();
      const summary = data.chosen?.summary || {};
      const isShip = data.mode === 'ship';
      if (el.departureDate) {
        el.departureDate.textContent = t('Leaves {departure} · arrives {arrival}', {
          departure: say(summary.i18n?.departure_date, summary.departure_date),
          arrival: say(summary.i18n?.arrival_date, summary.arrival_date),
        });
      }
      const gustLine = summary.worst_gust_ms ? t('gusts to {gust} m/s', { gust: summary.worst_gust_ms }) : '';
      const stormsLine = [stormsWithin(summary.cyclones, summary.fronts), gustLine].filter(Boolean).join(' · ');
      const spellsLine = [
        summary.heatwave_days ? t('{days} heatwave days', { days: summary.heatwave_days }) : '',
        summary.cold_snap_days ? t('{days} cold-snap days', { days: summary.cold_snap_days }) : '',
      ].filter(Boolean).join(' · ');
      const percent = value => Math.round(Number(value || 0) * 100);
      const seaAndSky = [
        t('{share}% wet days', { share: percent(summary.wet_share) }),
        t('storm-prone sea {share}%', { share: percent(summary.storm_index_mean) }),
        isShip ? t('headwinds {share}%', { share: percent(summary.headwind_share) }) : '',
        // Icebergs drifting within sight of the course (world/sea_ice_year.py).
        summary.icebergs === 1 ? t('1 iceberg sighted')
          : summary.icebergs ? t('{count} icebergs sighted', { count: summary.icebergs }) : '',
        spellsLine,
      ].filter(Boolean).join(' · ');
      const windEffect = isShip ? t('{change}% from the wind along the course', {
        change: `${summary.wind_effect_pct > 0 ? '+' : ''}${summary.wind_effect_pct}`,
      }) : '';
      const scorching = summary.scorching_ground_days === 1 ? t('1 scorching day')
        : t('{count} scorching days', { count: summary.scorching_ground_days });
      const hottest = summary.ground_light === 'fixed'
        ? t('hottest under the fixed star about {temperature} on {ground}', {
          temperature: Units.format('temperature-c', summary.hottest_ground_c), ground: groundWord(summary.hottest_ground) })
        : t('hottest at midday about {temperature} on {ground}', {
          temperature: Units.format('temperature-c', summary.hottest_ground_c), ground: groundWord(summary.hottest_ground) });
      if (el.weatherSummary) {
        el.weatherSummary.innerHTML = `
        <div class="travel-metrics">
          <article><span data-i18n="Verdict">Verdict</span><strong class="travel-weather-verdict ${verdictClass(summary.verdict)}">${escapeHtml(verdictWord(summary.verdict))}</strong><small>${escapeHtml(t('risk {risk} of 100', { risk: percent(summary.risk) }))}</small></article>
          <article><span>${escapeHtml(isShip ? t('Passage') : t('Journey'))}</span><strong>${escapeHtml(t('{days} days', { days: deviceNumber(Number(summary.adjusted_days || 0)) }))}</strong><small>${escapeHtml(windEffect)}</small></article>
          <article><span data-i18n="Storms">Storms</span><strong>${summary.worst_category ? escapeHtml(categoryWord(summary.worst_category)) : '—'}</strong><small>${escapeHtml(stormsLine)}</small></article>
          <article><span data-i18n="Sea and sky">Sea and sky</span><strong>${escapeHtml(t('{days} ice days', { days: summary.ice_days }))}</strong><small>${escapeHtml(seaAndSky)}</small></article>
          ${summary.hottest_ground_c != null ? `<article data-travel-ground><span data-i18n="Ground underfoot">Ground underfoot</span><strong>${escapeHtml(scorching)}</strong><small>${escapeHtml(hottest)} · ${escapeHtml(underfootWords(summary.underfoot))}</small></article>` : ''}
          ${summary.ground_status?.status === 'unavailable' ? `<article data-travel-ground-unavailable><span data-i18n="Ground underfoot">Ground underfoot</span><strong data-i18n="Estimate unavailable">Estimate unavailable</strong><small>${escapeHtml(groundStatusNote(summary.ground_status))}</small></article>` : ''}
        </div>`;
      }
      if (el.weatherSweep) el.weatherSweep.innerHTML = sweepChart(data);
      if (el.weatherTides) {
        // A port with no name of its own is the server's "Departure port"
        // or "Arrival port" (world/weather_route.py).
        const portName = name => known({ 'Departure port': t('Departure port'), 'Arrival port': t('Arrival port') }, name);
        el.weatherTides.innerHTML = (data.tides || []).map(row => {
          const next = row.days_to_next_spring_tide !== null && row.days_to_next_spring_tide !== undefined
            ? ` · ${t('next spring tide in {days} days', { days: row.days_to_next_spring_tide })}` : '';
          return `
          <article><span class="eyebrow">${escapeHtml(portName(row.name))}</span>
            <strong>${escapeHtml(t('{state} · {range} m range', { state: tideWord(row.state), range: row.expected_range_m }))}</strong>
            <span>${escapeHtml(t('typical {range} m', { range: row.typical_range_m }) + next)}</span>
            ${solvedTideLine(row.solved_tide)}
          </article>`;
        }).join('');
      }
      if (el.weatherTimeline) {
        const rows = data.chosen?.timeline || [];
        el.weatherTimeline.innerHTML = rows.map(row => {
          const flags = [];
          if (row.storms?.length) {
            row.storms.forEach(storm => flags.push(`<span class="travel-weather-flag">${escapeHtml(storm.name || t('front'))} · ${escapeHtml(categoryWord(storm.category))} · ${escapeHtml(Units.format('distance-km', storm.distance_km))}</span>`));
          }
          if (row.gust_ms) flags.push(`<span class="travel-weather-flag">${escapeHtml(t('gusts {gust} m/s', { gust: row.gust_ms }))}</span>`);
          (row.extremes || []).forEach(spell => flags.push(`<span class="travel-weather-flag">${escapeHtml(spell.kind === 'heatwave'
            ? t('heatwave, up to {temperature}', { temperature: Units.format('temperature-c', spell.temperature_c) })
            : t('cold snap, down to {temperature}', { temperature: Units.format('temperature-c', spell.temperature_c) }))}</span>`));
          if (row.ice) flags.push('<span class="travel-weather-flag" data-i18n="sea ice">sea ice</span>');
          if (row.rain >= 0.45) flags.push('<span class="travel-weather-flag" data-i18n="rain">rain</span>');
          if (row.ground_midday_c >= 45) flags.push(`<span class="travel-weather-flag">${escapeHtml(t('ground {temperature} at midday', { temperature: Units.format('temperature-c', row.ground_midday_c) }))}</span>`);
          if (row.ground_c >= 45) flags.push(`<span class="travel-weather-flag">${escapeHtml(t('ground {temperature} day and night', { temperature: Units.format('temperature-c', row.ground_c) }))}</span>`);
          if (isShip && row.alignment < -0.2) flags.push('<span class="travel-weather-flag" data-i18n="headwind">headwind</span>');
          const classes = [row.storms?.length || row.extremes?.length ? 'is-storm' : '', row.ice ? 'is-ice' : ''].filter(Boolean).join(' ');
          const line = [
            say(row.i18n?.date, row.date), row.at_sea ? t('at sea') : t('ashore'),
            t('wind {speed} m/s toward {compass}', { speed: row.wind_ms, compass: compassWord(row.wind_toward) }),
            Units.format('temperature-c', row.temperature_c),
          ].join(' · ');
          return `<li class="${classes}"><strong>${row.day}</strong><span>${escapeHtml(line)}${flags.length ? ' ' : ''}${flags.join(' ')}</span></li>`;
        }).join('');
      }
      renderWeatherMarks(data.chosen?.encounters || []);
    }

    function sweepChart(data) {
      const rows = data.sweep || [];
      if (!rows.length) return '';
      const chosenDay = Number(data.chosen?.summary?.departure_day || 0);
      const yearDays = Number(data.year_days) || 1;
      const width = 960;
      const height = 80;
      const slot = width / rows.length;
      const bars = rows.map(row => {
        const barHeight = Math.max(3, Math.round(row.risk * (height - 14)));
        const next = ((row.departure_day + yearDays / rows.length) % yearDays);
        const chosen = chosenDay >= row.departure_day && (chosenDay < next || next < row.departure_day);
        const title = [say(row.i18n?.departure_date, row.departure_date), verdictWord(row.verdict),
          t('{days} days', { days: row.adjusted_days }),
          t('{cyclones}, {fronts}', { cyclones: t('{count} cyclones', { count: row.cyclones }), fronts: t('{count} fronts', { count: row.fronts }) })].join(' · ');
        return `<rect class="travel-weather-bar ${verdictClass(row.verdict)}${chosen ? ' is-chosen' : ''}" data-travel-departure="${row.departure_day}" x="${(row.index * slot + 1).toFixed(1)}" y="${height - barHeight}" width="${(slot - 2).toFixed(1)}" height="${barHeight}"><title>${escapeHtml(title)}</title></rect>`;
      }).join('');
      const best = (data.best_departures || []).map(row =>
        `<button type="button" class="travel-chip" data-travel-departure="${row.departure_day}">${escapeHtml(say(row.i18n?.departure_date, row.departure_date))} · ${escapeHtml(verdictWord(row.verdict))}</button>`).join('');
      return `<span class="eyebrow" data-i18n="Across the year">Across the year</span>
        <svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" role="img" aria-label="Risk of each departure day across the year" data-i18n-attrs="aria-label">${bars}</svg>
        <div class="travel-weather-best"><span data-i18n="Kindest departures:">Kindest departures:</span> <span class="travel-chips">${best}</span></div>`;
    }

    function renderWeatherMarks(encounters) {
      const el = travelElements();
      if (!el.overlay) return;
      doc.querySelector?.('#travel-route-overlay .travel-weather-marks')?.remove();
      if (!encounters.length) return;
      const marks = encounters.map(row => {
        // A journey over the Edge is on both sides: this map shows its own.
        if (state.travelResult?.across_edge && (row.lat < 0) !== (mapFace() === 'back')) return '';
        const at = sheetFraction(row);
        if (!at) return '';
        const r = row.kind === 'cyclone' ? 5 : 3.5;
        const title = t('day {day}: {name} · {category} · {distance}', {
          day: row.day, name: row.name || t('winter front'), category: categoryWord(row.category), distance: Units.format('distance-km', row.distance_km),
        });
        return `<circle class="travel-weather-mark${row.kind === 'frontal' ? ' is-frontal' : ''}" cx="${(at.x * 1000).toFixed(2)}" cy="${(at.y * 500).toFixed(2)}" r="${r}"><title>${escapeHtml(title)}</title></circle>`;
      }).join('');
      el.overlay.insertAdjacentHTML('beforeend', `<g class="travel-weather-marks">${marks}</g>`);
    }

    /* --- roll the road ---------------------------------------------------------
       An encounter check on each day of the journal (world/travel_reading.py
       roll_road): the day's chance comes from its country, its road and the
       towns it passes; a hit draws from the encounters table made for where
       the party stands that day. The rolls are seeded by the world, the road
       seed and the day, so the same journey rolls the same road, and one day
       can be rolled again. The day's weather is this journey's own reading. */
    let roadVersion = 0;

    function roadToolsMarkup() {
      const on = Boolean(state.travelRoadOn);
      return `<div class="travel-road-tools">
          <label class="travel-road-switch" title="${escapeHtml(t('An encounter check on each day of the journey, drawn from your Encounters roll table for where the party is that day'))}"><input type="checkbox" data-travel-roll-road ${on ? 'checked' : ''}>
            <span data-i18n="Roll the road">Roll the road</span></label>
          <label class="travel-road-seed" title="${escapeHtml(t('The same journey and road seed always roll the same road; change it for other encounters'))}"><span data-i18n="Road seed">Road seed</span>
            <input type="number" min="0" max="2147483647" step="1" data-travel-road-seed
              data-disabled-hint="${escapeHtml(t('Turn on Roll the road to change the road seed.'))}" ${on ? '' : 'disabled'}></label>
          <button type="button" class="btn btn-ghost btn-sm" data-travel-road-md disabled
            data-disabled-hint="${escapeHtml(t('Roll encounters for this journey before downloading them.'))}"
            data-i18n="Download the rolled road (Markdown)">Download the rolled road (Markdown)</button>
        </div>
        <p class="side-note travel-road-note" data-travel-road-note role="status"></p>`;
    }

    function roadNode(selector) {
      return doc.querySelector?.(`#travel-journal ${selector}`) || null;
    }

    function roadWeather(result) {
      if (state.travelWeatherRoute !== result) return [];
      return (state.travelWeather?.chosen?.timeline || []).map(row => ({
        day: row.day, date: row.date, temperature_c: row.temperature_c, wind_ms: row.wind_ms,
        rain: row.rain, storm: Boolean(row.storms?.length), ice: Boolean(row.ice),
      }));
    }

    function clearRoad() {
      roadVersion += 1;
      state.travelRoad = null;
      doc.querySelectorAll?.('#travel-journal [data-travel-road-slot]').forEach(slot => { slot.innerHTML = ''; });
      const download = roadNode('[data-travel-road-md]');
      if (download) download.disabled = true;
      const note = roadNode('[data-travel-road-note]');
      if (note) note.textContent = '';
    }

    async function rollRoad(options = {}) {
      const result = state.travelResult;
      if (!result?.journal?.length || !state.activeWorldId || result.scope === 'region') return;
      const seedInput = roadNode('[data-travel-road-seed]');
      const previous = state.travelRoad?.route === result ? state.travelRoad : null;
      const typed = seedInput?.value ?? '';
      const seed = options.newSeed ? typed : previous ? previous.data.seed : typed;
      const rerolls = options.newSeed || !previous ? {} : { ...previous.rerolls };
      if (options.day !== undefined) rerolls[String(options.day)] = (rerolls[String(options.day)] || 0) + 1;
      const worldId = state.activeWorldId;
      const version = ++roadVersion;
      const note = roadNode('[data-travel-road-note]');
      if (note) note.textContent = t('Rolling the road…');
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/travel/roll`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            journal: result.journal.map(row => ({ day: row.day, until: row.until, lat: row.lat, lon: row.lon,
              encounter_chance: row.encounter_chance, encounter_why: row.encounter_why })),
            seed: seed === '' ? '' : String(Math.max(0, Math.floor(Number(seed) || 0))),
            journey: [result.start?.id, result.end?.id, result.mode, result.season, result.profile,
              ...(result.drawn ? [result.distance_km, ...result.route.coordinates[0], ...result.route.coordinates.at(-1)] : []),
            ].join('|'),
            rerolls, weather: roadWeather(result),
            start_name: result.start?.name || '', end_name: result.end?.name || '',
          }),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(say(data.i18n?.error, data.error) || t('The road could not be rolled'));
        if (version !== roadVersion || state.travelResult !== result || state.activeWorldId !== worldId) return;
        state.travelRoad = { route: result, data, rerolls };
        // Roll again redraws its own day: the focus stays on that day's button.
        const held = doc.activeElement?.dataset?.travelRoadReroll;
        renderRoad(data);
        if (held !== undefined && (!doc.activeElement || doc.activeElement === doc.body)) {
          roadNode(`[data-travel-road-reroll="${Number(held)}"]`)?.focus?.();
        }
      } catch (error) {
        if (version === roadVersion && note) note.textContent = error.message;
      }
    }

    function renderRoad(data) {
      const seedInput = roadNode('[data-travel-road-seed]');
      if (seedInput) seedInput.value = String(data.seed);
      const download = roadNode('[data-travel-road-md]');
      if (download) download.disabled = false;
      const note = roadNode('[data-travel-road-note]');
      if (note) {
        note.textContent = `${data.encounters === 1 ? t('1 encounter on the road') : t('{count} encounters on the road', { count: data.encounters })} · ${say(data.i18n?.notice, data.notice)}`;
      }
      for (const row of data.rolls || []) {
        const slot = doc.querySelector?.(`#travel-journal [data-travel-journal-day="${Number(row.day)}"] [data-travel-road-slot]`);
        if (!slot) continue;
        const several = (row.checks || []).length > 1;
        const met = (row.checks || []).filter(check => check.encounter).map(check => `
          <p class="travel-road-encounter"><strong>${escapeHtml(several ? t('Day {day}', { day: check.day }) : t('Encounter'))}</strong>
            <span data-i18n-ignore>${escapeHtml(check.encounter.text)}</span>
            <small>${escapeHtml(check.encounter.table ? t('from {table}', { table: check.encounter.table }) : t('a suggestion for this ground'))}</small></p>`).join('');
        const weather = row.weather ? `<small class="travel-road-weather">${escapeHtml([row.weather.date, say(row.weather.i18n?.line, row.weather.line)].filter(Boolean).join(': '))}</small>` : '';
        // Where the party restocks its rations and water, or finds little water.
        const supplies = row.supplies ? `<small class="travel-road-weather">${escapeHtml(say(row.i18n?.supplies, row.supplies))}</small>` : '';
        slot.innerHTML = `<div class="travel-road-roll${met ? ' is-hit' : ''}">
            <span class="travel-road-chance">${escapeHtml(t('Encounter chance {chance} in 100', { chance: row.chance }))}</span>
            <span>${escapeHtml(say(row.i18n?.verdict, row.verdict))}</span>${weather}${supplies}${met}
            <button type="button" class="btn btn-ghost btn-sm" data-travel-road-reroll="${Number(row.day)}" aria-describedby="travel-journal-day-${Number(row.day)}" title="${escapeHtml(t('Roll these days again; the other days keep their rolls'))}">${escapeHtml(t('Roll again'))}</button>
          </div>`;
      }
    }

    function downloadRoad() {
      const road = state.travelRoad;
      if (!road?.data?.markdown || road.route !== state.travelResult) return;
      const result = road.route;
      Helpers.saveBlob(new win.Blob([road.data.markdown], { type: 'text/markdown' }),
        `${Helpers.safeFilename(`${result.start?.name || 'start'} to ${result.end?.name || 'end'}, the rolled road`)}.md`,
        { document: doc });
    }

    function chooseRoad(on) {
      state.travelRoadOn = Boolean(on);
      const seedInput = roadNode('[data-travel-road-seed]');
      if (seedInput) seedInput.disabled = !on;
      if (on) rollRoad();
      else clearRoad();
    }

    /* --- a region world's region --------------------------------------------
       A region world plans journeys on its region (world/region_travel.py):
       its own places, roads and ground, timed in hours and days, drawn on the
       region's sheet. "Planet" in the scope switch keeps the planet's Travel. */
    function regionWorld() {
      const record = state.activeWorldData?.region_world;
      return record?.built && record.region && state.activeWorldData?.id === state.activeWorldId ? record : null;
    }

    function travelScope() {
      if (!regionWorld()) return 'planet';
      // A disc world is its disc: its hidden globe is never travelled.
      if (regionWorld().disc) return 'region';
      const choice = state.travelScopeChoice;
      return choice?.world === state.activeWorldId ? choice.scope : 'region';
    }

    function regionCatalog() {
      return state.travelCatalog?.scope === 'region' ? state.travelCatalog : null;
    }

    /* A two-sided disc's map shows one side at a time (world/disc_faces.py):
       the side shown is the one picked and drawn on. Each side keeps the line
       drawn there while the other is looked at. */
    const mapFace = () => (regionCatalog()?.faces && state.travelFace?.world === state.activeWorldId
      && state.travelFace.face === 'back' ? 'back' : 'front');
    const regionFrame = () => regionCatalog()?.faces?.[mapFace()] || regionCatalog()?.frame;
    const faceLines = {};

    function syncFace() {
      const el = travelElements();
      if (el.face) el.face.hidden = !regionCatalog()?.faces;
      el.faceFront?.setAttribute('aria-pressed', String(mapFace() === 'front'));
      el.faceBack?.setAttribute('aria-pressed', String(mapFace() === 'back'));
    }

    function chooseFace(face) {
      if (!regionCatalog()?.faces || mapFace() === face) return;
      const el = travelElements();
      const result = state.travelResult;
      faceLines[drawPlace()] = draw.points();
      state.travelFace = { world: state.activeWorldId, face };
      draw.set(faceLines[drawPlace()] || []);
      drawnFor = drawPlace();
      syncFace();
      applyTravelMapView(regionMapView);
      if (el.overlay) el.overlay.innerHTML = '';
      if (result?.drawn) dropDrawnRoute();
      else if (result) {
        renderTravelRouteGeometry(shownRoute(result));
        if (state.travelWeatherRoute === result) renderWeatherMarks(state.travelWeather?.chosen?.encounters || []);
      }
      if (picking) setPicking(picking);
      syncWay();
      refreshTravelModes();
      paintDraft();
      if (drawsWay() && draw.points().length > 1 && !draw.drawing()) solveDrawn();
    }

    /* What of a journey lies on the side shown: over the Edge, its legs
       there by land and by sea, out to the rim or in from it. */
    function shownRoute(result) {
      if (!regionCatalog()?.faces) return result.route;
      if (result.across_edge) return edgeRoute(result.route);
      return (result.face || 'front') === mapFace() ? result.route : { coordinates: [] };
    }

    function edgeRoute(route) {
      const back = mapFace() === 'back';
      const here = point => Boolean(point) && (Number(point[1]) < 0) === back;
      const all = route?.coordinates || [];
      const parts = [];
      let from = 0;
      for (const stage of route?.stages || []) {
        // A stage begins where the one before it ended.
        const points = all.slice(from, stage.last + 1).filter(here);
        if (points.length > 1) parts.push({ sea: Boolean(stage.sea), points });
        from = stage.last;
      }
      return { coordinates: all.filter(here), parts,
        start: here(all[0]) ? all[0] : null, end: here(all.at(-1)) ? all.at(-1) : null };
    }

    function syncScope() {
      syncFace();
      const el = travelElements();
      const shown = Boolean(regionWorld()) && !regionWorld().disc;
      if (el.scope) el.scope.hidden = !shown;
      const scope = travelScope();
      el.scopeRegion?.setAttribute('aria-pressed', String(scope === 'region'));
      el.scopePlanet?.setAttribute('aria-pressed', String(scope === 'planet'));
      // Dated journeys are the planet's: a region's places have no history yet.
      const region = scope === 'region';
      [el.year, el.historyBranch, el.setOut].forEach(control => {
        if (control && region) control.disabled = true;
      });
      // An itinerary is the planet's too: a region plans one leg at a time.
      if (el.itinerary) el.itinerary.hidden = region || drawsWay();
      syncWay();
    }

    function chooseScope(scope) {
      if (!regionWorld() || travelScope() === scope) return;
      state.travelScopeChoice = { world: state.activeWorldId, scope };
      clearTravelResult();
      resetRouteWeather();
      const el = travelElements();
      if (el.overlay) el.overlay.innerHTML = '';
      syncScope();
      loadTravelLab({ force: true });
    }

    /* Where the region's sheet sits in the 2:1 journey map: its own shape,
       centred, so a cell is square. */
    function regionBox() {
      const frame = regionFrame();
      if (!frame) return { left: 0, top: 0, width: 1, height: 1 };
      const aspect = (frame.width / frame.height) / 2;
      return aspect <= 1 ? { left: (1 - aspect) / 2, top: 0, width: aspect, height: 1 }
        : { left: 0, top: (1 - 1 / aspect) / 2, width: 1, height: 1 / aspect };
    }

    function regionFraction(place) {
      const frame = regionFrame();
      let at = Array.isArray(place.at) ? { fx: Number(place.at[0]), fy: Number(place.at[1]) } : null;
      const laea = win?.AtlasLaea || globalThis.AtlasLaea;
      if (!at && laea && frame && Number.isFinite(Number(place.lat))) {
        at = laea.toFraction(frame, Number(place.lat), Number(place.lon));
      }
      if (!at || !Number.isFinite(at.fx) || !Number.isFinite(at.fy)) return null;
      const box = regionBox();
      return { x: box.left + at.fx * box.width, y: box.top + at.fy * box.height };
    }

    /* --- the sheet's picture ---------------------------------------------
       Projecting the world's sheet is real work on the server, so it is
       asked for only while Travel is on screen: a world that opens with
       Travel hidden asks when Travel is next shown (loadTravelLab). A read
       is cancelled through its AbortController when its world closes or
       another takes its place; one the same world's next sheet overtakes
       (a zoom, another view) finishes unseen. The picture on screen
       changes only once the new one has arrived; data-sheet names it. */
    let sheetWanted = '';
    let sheetShown = '';
    let sheetRead = null;
    let sheetBlob = '';
    const sheetReads = new Set();

    const travelShown = () => Boolean(doc.getElementById?.('tab-travel')?.classList?.contains?.('active'));

    /* Asked for again even when it is the one shown: a rebuilt world keeps
       its addresses. */
    function requestSheet(url) {
      sheetWanted = url;
      sheetShown = '';
      syncSheet();
    }

    function syncSheet() {
      const el = travelElements();
      if (travelShown() && !el.tiles?.childElementCount) scheduleTravelTiles(0);
      if (!el.image || !sheetWanted || sheetWanted === sheetShown || !travelShown()) return;
      if (sheetRead?.url === sheetWanted) return;
      const world = state.activeWorldId;
      for (const earlier of sheetReads) {
        if (earlier.world !== world) earlier.controller.abort();
      }
      const url = sheetWanted;
      const controller = new AbortController();
      const read = { url, world, controller };
      sheetRead = read;
      sheetReads.add(read);
      request(url, { signal: controller.signal })
        .then(response => (response.ok ? response.blob() : null))
        .then(blob => {
          if (sheetRead !== read || !blob) return;
          const URLs = win?.URL || globalThis.URL;
          if (sheetBlob) URLs.revokeObjectURL(sheetBlob);
          sheetBlob = URLs.createObjectURL(blob);
          sheetShown = url;
          el.image.dataset.sheet = url;
          el.image.src = sheetBlob;
          el.image.closest?.('.travel-map')?.classList.add('map-loaded');
        })
        .catch(() => { /* cancelled, or unreadable: the empty stage stays */ })
        .finally(() => {
          sheetReads.delete(read);
          if (sheetRead === read) sheetRead = null;
        });
    }

    function clearSheet() {
      for (const read of sheetReads) read.controller.abort();
      sheetReads.clear();
      sheetRead = null;
      sheetWanted = '';
      sheetShown = '';
      const el = travelElements();
      el.image?.removeAttribute?.('src');
      el.image?.closest?.('.travel-map')?.classList.remove('map-loaded');
      if (el.image?.dataset) delete el.image.dataset.sheet;
      win?.AtlasTilePicture?.clear?.(el.tiles);
      if (sheetBlob) (win?.URL || globalThis.URL).revokeObjectURL(sheetBlob);
      sheetBlob = '';
    }

    const REGION_MAP_VIEWS = Object.freeze([
      ['natural_colour', 'Natural colour'],
      ['relief', 'Physical relief'],
      ['biomes', 'Biomes'],
      ['vegetation_types', 'Vegetation types'],
    ]);
    let regionMapView = 'natural_colour';

    function applyRegionMapView(id) {
      const el = travelElements();
      if (!el.image || !state.activeWorldId) return;
      regionMapView = REGION_MAP_VIEWS.some(([key]) => key === id) ? id : 'natural_colour';
      const box = regionBox();
      Object.assign(el.image.style, {
        left: `${box.left * 100}%`, top: `${box.top * 100}%`,
        width: `${box.width * 100}%`, height: `${box.height * 100}%`,
      });
      requestSheet(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/region-world/sheet?view=${encodeURIComponent(regionMapView)}&size=2048${mapFace() === 'back' ? '&face=back' : ''}`);
    }

    function clearRegionMapBox() {
      const el = travelElements();
      ['left', 'top', 'width', 'height'].forEach(key => el.image?.style?.removeProperty?.(key));
    }

    /* --- the map beneath the route ----------------------------------------
       The journey is solved from the saved simulation whichever drawing is
       shown, so the choice is purely what the author wants to read the road
       against: relief, biomes, rivers, realms, roads. */
    /* [file, label, scaled view]. The third entry names the view the
       scaled-map endpoint can redraw from the saved fields; when the author
       zooms past the drawing's own pixels the stage swaps to it. */
    const TRAVEL_MAP_VIEWS = Object.freeze([
      ['01_relief', 'Physical relief', 'relief'],
      ['02_biomes', 'Biomes', 'biomes'],
      ['10_drainage', 'Rivers and drainage', 'drainage'],
      ['12_civilisation', 'Realms and roads', 'realms'],
      ['06_temperature_annual', 'Annual temperature', 'temperature'],
      ['07_precipitation_annual', 'Annual rainfall', 'precipitation'],
      ['11_ocean_currents', 'Ocean currents', null],
      ['17_soils', 'Soils', 'soils'],
      ['19_resources', 'Resources', 'resources'],
      ['04_tectonics', 'Tectonic plates', null],
    ]);
    const TRAVEL_MAP_VIEW_KEY = 'cartovox.travelMapView';
    const storage = context.storage || (typeof localStorage !== 'undefined' ? localStorage : null);

    function readTravelMapView() {
      try {
        const saved = storage?.getItem?.(TRAVEL_MAP_VIEW_KEY);
        return TRAVEL_MAP_VIEWS.some(([id]) => id === saved) ? saved : '01_relief';
      } catch (_error) { return '01_relief'; }
    }

    let travelMapFile = '01_relief';
    let travelMapDetail = 1;


    function applyTravelMapView(id) {
      const el = travelElements();
      if (!el.image || !state.activeWorldId) return;
      if (regionCatalog()) {
        win?.AtlasTilePicture?.clear?.(el.tiles);
        applyRegionMapView(id);
        return;
      }
      clearRegionMapBox();
      // Keep a solved route and every resolution of its background on the
      // same projection, even if the World map finishes opening meanwhile.
      if (!state.travelResult) travelProjection = String(state.mapPresentation?.projection || 'equal-earth');
      const chosen = TRAVEL_MAP_VIEWS.some(([key]) => key === id) ? id : '01_relief';
      travelMapFile = chosen;
      // The detail the frame's zoom wants, asked for once (syncTravelMapDetail).
      travelMapDetail = 0;
      try { storage?.setItem?.(TRAVEL_MAP_VIEW_KEY, chosen); } catch (_error) { /* private mode */ }
      syncTravelMapDetail();
      scheduleTravelTiles(0);
      paintDraft();
    }

    /* The journey map is the world's own sheet in the world's projection,
       without the title band the data sheets carry: the route and its
       markers are the furniture here. The lens is set so the route lands
       where the sheet puts the ground. */
    let travelProjection = 'equirectangular';

    function presentedQuery(joiner = '?') {
      return `${joiner}projection=${encodeURIComponent(travelProjection)}&caption=0`;
    }

    /* Where a place sits on the journey sheet, as a share of its width and
       height, in the projection the sheet was asked for (presentedQuery).
       Not the active lens: the World map may have changed it since. */
    function sheetFraction(place) {
      if (regionCatalog()) return regionFraction(place);
      const lens = win?.AtlasMapProjection || globalThis.AtlasMapProjection;
      const lon = Number(place.lon);
      const lat = Number(place.lat);
      if (!Number.isFinite(lon) || !Number.isFinite(lat)) return null;
      if (lens?.toFraction) {
        const point = lens.toFraction(travelProjection, lon, lat);
        return point && Number.isFinite(point.x) && Number.isFinite(point.y) ? point : null;
      }
      return { x: (lon + 180) / 360, y: (90 - lat) / 180 };
    }

    /* Past 2x the drawing is just bigger pixels; a redrawn map is not. The
       swap keeps the same frame, so the route does not move. */
    function syncTravelMapDetail() {
      const el = travelElements();
      if (!el.image || !state.activeWorldId || regionCatalog()) return;
      const row = TRAVEL_MAP_VIEWS.find(([key]) => key === travelMapFile);
      // A view the scaled-map endpoint cannot redraw stays the drawing, and
      // one the World map's tiles draw needs no denser picture under them.
      const wanted = !row?.[2] || travelTileView() ? 1 : view.scale >= 4 ? 3 : view.scale >= 2 ? 2 : 1;
      if (wanted === travelMapDetail) return;
      travelMapDetail = wanted;
      const world = encodeURIComponent(state.activeWorldId);
      if (wanted > 1) {
        const query = presentedQuery('&');
        requestSheet(`/api/worlds/${world}/scaled-map?view=${encodeURIComponent(row[2])}&scale=${wanted}${query}`);
      } else {
        const query = presentedQuery();
        requestSheet(`/api/worlds/${world}/file/${travelMapFile}.png${query}`);
      }
    }

    /* The World map's tiles over the sheet (tile-picture.js), for the
       part of the plate on screen at the screen's pixels: the views the
       World map draws as tiles with the same ground. Realms and roads is
       not one: the realm tiles carry no roads. */
    const TILED_TRAVEL_VIEWS = new Set(['relief', 'biomes', 'soils']);
    let tileTimer = 0;

    function travelTileView() {
      if (regionCatalog()) return null;
      const id = TRAVEL_MAP_VIEWS.find(([key]) => key === travelMapFile)?.[2];
      if (!TILED_TRAVEL_VIEWS.has(id)) return null;
      return win?.AtlasTilePicture?.catalogueView?.(state, id) || null;
    }

    /* Asked for once a pan, zoom or resize has settled: during a gesture
       the tiles already drawn move with the stage. */
    function scheduleTravelTiles(delay = 140) {
      win?.clearTimeout?.(tileTimer);
      tileTimer = win?.setTimeout?.(paintTravelTiles, delay) || 0;
    }

    function paintTravelTiles() {
      const el = travelElements();
      const pictures = win?.AtlasTilePicture;
      if (!el.tiles || !pictures || !travelShown()) return;
      const tileView = state.activeWorldId ? travelTileView() : null;
      const box = el.map?.getBoundingClientRect?.();
      if (!tileView || !box?.width) { pictures.clear(el.tiles); return; }
      // From the view, not the stage's box: a fit's transition is still
      // under way when this runs.
      const plate = { left: box.left + view.x, top: box.top + view.y,
        width: box.width * view.scale, height: box.height * view.scale };
      pictures.paintPlate(el.tiles, { view: tileView, projection: travelProjection, plate,
        viewport: box, zoom: view.scale });
    }

    function fillTravelMapViews() {
      const el = travelElements();
      if (!el.mapView) return;
      if (regionCatalog()) {
        el.mapView.innerHTML = REGION_MAP_VIEWS.map(([id, label]) =>
          `<option value="${id}"${id === regionMapView ? ' selected' : ''}>${escapeHtml(t(label))}</option>`).join('');
        el.mapView.disabled = false;
        return;
      }
      const current = readTravelMapView();
      el.mapView.innerHTML = TRAVEL_MAP_VIEWS.map(([id, label]) =>
        `<option value="${id}"${id === current ? ' selected' : ''}>${escapeHtml(t(label))}</option>`).join('');
      el.mapView.disabled = false;
    }

    /* --- pan and zoom --------------------------------------------------------
       One transform on the stage. Coordinates are kept in stage pixels at
       scale 1, which is the map's own box, so a fit is a bounding-box sum. */
    const view = { scale: 1, x: 0, y: 0, min: 1, max: 6, drag: null };
    const ROUTE_MAX_ZOOM = 24;
    // A line is drawn on the ground itself, so the map comes as close as a
    // short route's does.
    const widestZoom = () => (drawsWay() ? ROUTE_MAX_ZOOM : 6);
    let pendingFit = null;

    function applyTravelView(settle) {
      const el = travelElements();
      if (!el.stage) return;
      el.stage.classList.toggle('is-settling', !!settle);
      el.stage.style.transform = `translate(${view.x}px, ${view.y}px) scale(${view.scale})`;
      el.stage.style.setProperty('--travel-zoom', String(view.scale));
      syncTravelMapDetail();
      scheduleTravelTiles(settle ? 360 : 140);
      if (draftScale !== view.scale) paintDraft();
    }

    function clampTravelView() {
      const el = travelElements();
      const box = el.map?.getBoundingClientRect();
      if (!box) return;
      view.scale = Math.min(view.max, Math.max(view.min, view.scale));
      const width = box.width * view.scale;
      const height = box.height * view.scale;
      view.x = Math.min(0, Math.max(box.width - width, view.x));
      view.y = Math.min(0, Math.max(box.height - height, view.y));
    }

    function zoomTravelAt(factor, clientX, clientY, settle) {
      const el = travelElements();
      const box = el.map?.getBoundingClientRect();
      if (!box) return;
      const px = clientX == null ? box.width / 2 : clientX - box.left;
      const py = clientY == null ? box.height / 2 : clientY - box.top;
      const next = Math.min(view.max, Math.max(view.min, view.scale * factor));
      const ratio = next / view.scale;
      view.x = px - (px - view.x) * ratio;
      view.y = py - (py - view.y) * ratio;
      view.scale = next;
      clampTravelView();
      applyTravelView(settle);
    }

    function resetTravelView(settle) {
      view.max = widestZoom();
      pendingFit = null;
      view.scale = 1; view.x = 0; view.y = 0;
      applyTravelView(settle);
    }

    function fitTravelRoute(coordinates, settle = true) {
      const el = travelElements();
      const box = el.map?.getBoundingClientRect();
      const points = (coordinates || [])
        .map(point => sheetFraction({ lon: point[0], lat: point[1] })).filter(Boolean);
      if (points.length < 2) { resetTravelView(settle); return; }
      if (!box?.width || !box.height) {
        pendingFit = coordinates;
        return;
      }
      pendingFit = null;
      let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
      for (const point of points) {
        const x = point.x * box.width, y = point.y * box.height;
        minX = Math.min(minX, x);
        minY = Math.min(minY, y);
        maxX = Math.max(maxX, x);
        maxY = Math.max(maxY, y);
      }
      const pad = 0.18;
      const spanX = Math.max(maxX - minX, 1);
      const spanY = Math.max(maxY - minY, 1);
      const scale = Math.min(ROUTE_MAX_ZOOM, Math.max(view.min,
        Math.min(box.width / (spanX * (1 + pad * 2)), box.height / (spanY * (1 + pad * 2)))));
      view.max = Math.max(widestZoom(), scale);
      view.scale = scale;
      view.x = box.width / 2 - ((minX + maxX) / 2) * scale;
      view.y = box.height / 2 - ((minY + maxY) / 2) * scale;
      clampTravelView();
      applyTravelView(settle);
    }

    const viewHandlers = {
      wheel(event) {
        if (!state.activeWorldId) return;
        event.preventDefault();
        const factor = Math.exp(-event.deltaY * 0.0015);
        zoomTravelAt(factor, event.clientX, event.clientY, false);
      },
      pointerDown(event) {
        if (event.button !== 0 || !state.activeWorldId) return;
        const el = travelElements();
        if (drawsWay() && state.travelCatalog && draw.down(event)) {
          event.preventDefault?.();
          el.stage?.setPointerCapture?.(event.pointerId);
          // Enter and Backspace are the line's now, not the last button's.
          if (doc.activeElement !== doc.body) doc.activeElement?.blur?.();
          return;
        }
        view.drag = { x: event.clientX, y: event.clientY, vx: view.x, vy: view.y };
        view.press = { x: event.clientX, y: event.clientY };
        el.stage?.classList.add('is-panning');
        el.stage?.setPointerCapture?.(event.pointerId);
      },
      pointerMove(event) {
        if (!view.drag && drawsWay()) {
          holdCursor(event);
          if (draw.move(event)) return;
        }
        if (!view.drag) return;
        view.x = view.drag.vx + (event.clientX - view.drag.x);
        view.y = view.drag.vy + (event.clientY - view.drag.y);
        clampTravelView();
        applyTravelView(false);
      },
      pointerLeave() {
        if (!drawsWay() || draw.busy()) return;
        draw.leave();
        paintDraft();
      },
      pointerUp(event) {
        if (draw.up(event)) return;
        view.drag = null;
        travelElements().stage?.classList.remove('is-panning');
        // A press that did not travel is a click: while an endpoint is
        // being picked, it chooses the settlement under it.
        const press = view.press;
        view.press = null;
        if (picking && press && event && Number.isFinite(event.clientX)
            && Math.hypot(event.clientX - press.x, event.clientY - press.y) < 5) {
          pickAt(event.clientX, event.clientY);
        }
      },
      zoomIn() { zoomTravelAt(1.6, null, null, true); },
      zoomOut() { zoomTravelAt(1 / 1.6, null, null, true); },
      fit() {
        // With fewer than two points it is the whole map.
        if (drawsWay()) { fitTravelRoute(draw.points(), true); return; }
        const route = state.travelResult && shownRoute(state.travelResult);
        if (route?.coordinates?.length > 1) fitTravelRoute(route.coordinates, true);
        else resetTravelView(true);
      },
      mapView(event) { applyTravelMapView(event.target.value); },
    };

    /* --- endpoints -----------------------------------------------------------
       The lists give a place's name and tier; useful kind/port context
       is written under each; and an endpoint can be chosen on
       the journey map, where the settlements are drawn while it is armed. */
    function placeById(id) {
      return (state.travelCatalog?.places || []).find(place => place.id === id) || null;
    }

    function endpointLine(place) {
      if (!place) return '';
      // Its coast as the dossier and Find places say it (world/coast_reading.py).
      // A region's town is tier "Town" and kind "town": said once.
      const kind = String(place.kind || '').toLowerCase() === String(place.tier || '').toLowerCase() ? null : place.kind;
      const flags = [tierWord(place.tier), kind, place.coast?.summary || (place.port ? t('port') : null)]
        .filter(Boolean).join(' · ');
      return flags ? `<span${place.coast?.basis ? ` title="${escapeHtml(place.coast.basis)}"` : ''}>${escapeHtml(flags)}</span>` : '';
    }

    function syncEndpointNames() {
      const el = travelElements();
      if (el.startName) el.startName.innerHTML = endpointLine(placeById(el.start?.value));
      if (el.endName) el.endName.innerHTML = endpointLine(placeById(el.end?.value));
    }

    function optionLabel(select) {
      const option = select?.options?.[select.selectedIndex];
      return option ? String(option.textContent || option.label || '').trim() : '';
    }

    /* The folded assumptions say what they hold. */
    function syncAssumptions() {
      const el = travelElements();
      if (!el.assumptionsSummary) return;
      if (!state.travelCatalog) { el.assumptionsSummary.textContent = ''; return; }
      const size = Math.max(1, Math.floor(Number(el.partySize?.value || 4)) || 4);
      el.assumptionsSummary.textContent = [
        optionLabel(el.season), drawsWay() ? '' : optionLabel(el.profile),
        t('party of {size}', { size }),
        el.year?.value ? t('year {year} · {branch}', { year: calendarYear(el.year.value), branch: optionLabel(el.historyBranch) })
          : t('Current world'),
        el.setOut?.value ? t('sets out on day {day}', { day: el.setOut.value }) : '',
      ].filter(Boolean).join(' · ');
    }

    function routeInputs() {
      const el = travelElements();
      const drawn = drawsWay();
      return {
        ...(drawn ? { drawn: draw.points(), ...(mapFace() === 'back' ? { face: 'back' } : {}) } : { start_id: el.start?.value || '', end_id: el.end?.value || '' }),
        mode: el.mode?.value || '', season: el.season?.value || '',
        // A drawn line is followed as it is: there is no objective to weigh.
        profile: drawn ? 'balanced' : el.profile?.value || 'balanced', party_size: Number(el.partySize?.value || 4),
        year: el.year?.value || '', history_branch: el.historyBranch?.value || 'canon',
        departure_day: el.setOut?.value || '', stops: routeStops(),
        ...(ridesRim() && el.rimSpeed?.value ? { rim_kmh: Number(el.rimSpeed.value) } : {}),
      };
    }

    /* Whether any leg rides the rim transit: the last by the Mode, the
       others by their stop rows' Getting there. */
    function ridesRim() {
      return travelElements().mode?.value === 'rim' || routeStops().some(stop => stop.mode === 'rim');
    }

    /* A ring's rim transit runs at the world's own pace unless this journey
       sets another (world/travel.py rim_transit_pace, every leg of an
       itinerary that rides it). The field shows only while a leg rides the
       rim transit and starts from the world's pace. */
    function syncRimSpeed() {
      const el = travelElements();
      if (!el.rimSpeedField || !el.rimSpeed) return;
      const pace = state.travelCatalog?.rim_kmh;
      el.rimSpeedField.hidden = !ridesRim() || !pace;
      if (pace && el.rimSpeed.dataset.worldPace !== String(pace)) {
        el.rimSpeed.dataset.worldPace = String(pace);
        el.rimSpeed.value = String(Math.round(pace));
      }
    }

    /* --- stops on the way --------------------------------------------------------
       An itinerary (world/travel.py solve_itinerary): From, each stop reached
       by its own way of travel and rested at for so many days, then To by
       the Mode above. A region's Travel plans one leg at a time. */
    function routeStops() {
      if (regionCatalog() || drawsWay()) return [];
      return [...(travelElements().stops?.querySelectorAll?.('[data-travel-stop]') || [])].map(row => ({
        id: row.querySelector('[data-travel-stop-place]')?.value || '',
        mode: row.querySelector('[data-travel-stop-mode]')?.value || 'foot',
        rest_days: Math.max(0, Math.min(60, Math.floor(Number(row.querySelector('[data-travel-stop-rest]')?.value) || 0))),
      }));
    }

    let stopSerial = 0;
    function stopRow(stop) {
      const places = state.travelCatalog?.places || [];
      // Each Remove is described by its own stop's place, the select's choice.
      const placeId = `travel-stop-place-${++stopSerial}`;
      const modes = state.travelCatalog?.modes || [];
      const place = places.map(row => `<option value="${escapeHtml(row.id)}" ${row.id === stop.id ? 'selected' : ''}>${escapeHtml(row.name)}</option>`).join('');
      const mode = modes.map(row => `<option value="${escapeHtml(row.id)}" ${row.id === stop.mode ? 'selected' : ''}>${escapeHtml(t(row.label))}</option>`).join('');
      return `<li class="travel-stop" data-travel-stop>
          <label class="travel-field"><span data-i18n="Stop">Stop</span><select id="${placeId}" data-travel-stop-place>${place}</select></label>
          <div class="travel-pair">
            <label class="travel-field"><span data-i18n="Getting there">Getting there</span><select data-travel-stop-mode>${mode}</select></label>
            <label class="travel-field"><span data-i18n="Rest days">Rest days</span><input type="number" min="0" max="60" step="1" value="${Number(stop.rest_days) || 0}" data-travel-stop-rest></label>
          </div>
          <button type="button" class="text-btn" data-travel-stop-remove aria-label="${escapeHtml(t('Remove this stop'))}" aria-describedby="${placeId}">${escapeHtml(t('Remove'))}</button>
        </li>`;
    }

    function addStop() {
      const el = travelElements();
      const places = state.travelCatalog?.places || [];
      if (!el.stops || !places.length || el.stops.children.length >= 6) return;
      const used = new Set([el.start?.value, el.end?.value, ...routeStops().map(row => row.id)]);
      const next = places.find(row => !used.has(row.id)) || places[0];
      el.stops.insertAdjacentHTML('beforeend', stopRow({ id: next.id, mode: el.mode?.value || 'foot', rest_days: 1 }));
      if (el.itinerary) el.itinerary.open = true;
      if (el.addStop) el.addStop.disabled = el.stops.children.length >= 6;
      refreshTravelModes();
      // The new stop's place is the next thing to choose (and Add is
      // disabled under the focus once the sixth is in).
      el.stops.lastElementChild?.querySelector?.('[data-travel-stop-place]')?.focus?.();
    }

    function clearStops() {
      const el = travelElements();
      if (el.stops) el.stops.innerHTML = '';
      if (el.addStop) el.addStop.disabled = !state.travelCatalog || Boolean(regionCatalog());
      syncRimSpeed();
    }

    function routeInputKey() {
      return JSON.stringify([state.activeWorldId, routeInputs()]);
    }

    function selectReport(id) {
      const tabs = doc.querySelectorAll?.('.travel-report-nav [data-travel-report]') || [];
      for (const tab of tabs) {
        const panel = doc.getElementById(tab.dataset.travelReport);
        // Region and multi-leg results don't have a supplies report.
        tab.hidden = !panel;
        if (!panel) continue;
        const active = panel.id === id;
        tab.setAttribute('role', 'tab');
        tab.setAttribute('aria-controls', panel.id);
        tab.setAttribute('aria-selected', String(active));
        tab.tabIndex = active ? 0 : -1;
        panel.setAttribute('role', 'tabpanel');
        panel.setAttribute('aria-labelledby', tab.id);
        panel.hidden = !active;
      }
    }

    function reportKeys(event) {
      const tab = event.target.closest('[data-travel-report]');
      if (!tab) return;
      const tabs = [...tab.parentNode.querySelectorAll('button:not([hidden]):enabled')];
      const i = tabs.indexOf(tab);
      const index = {ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: tabs.length - 1}[event.key];
      if (index === undefined || !tabs.length) return;
      event.preventDefault();
      const next = tabs[(index + tabs.length) % tabs.length];
      selectReport(next.dataset.travelReport);
      next.focus();
    }

    function syncResultState() {
      const el = travelElements();
      const result = state.travelResult;
      const changed = Boolean(result && solvedInputs && solvedInputs !== routeInputKey());
      const ready = Boolean(result && !solving && !changed);
      const heading = doc.getElementById('travel-result-heading');
      if (heading) heading.textContent = result && suggestion === result ? t('Suggested route') : t('Journey result');
      const edit = doc.getElementById('travel-edit-route');
      if (edit) edit.hidden = !result;
      const itinerary = doc.getElementById('travel-export-itinerary');
      if (itinerary) {
        itinerary.hidden = !result?.itinerary || !result.markdown;
        itinerary.disabled = !ready;
      }
      if (el.saveCampaign) el.saveCampaign.disabled = !ready;
      // A scene is set at a place: a drawn line's are the ones nearest its ends.
      if (el.writeScene) {
        const placeless = Boolean(result?.drawn && !result.end?.nearest);
        el.writeScene.disabled = !ready || placeless;
        el.writeScene.hidden = placeless;
      }
      [el.downloadCsv, el.downloadGpx].forEach(control => {
        if (control) control.disabled = !ready || !result?.journal?.length;
      });
      if (el.journalLink) el.journalLink.disabled = !result?.journal?.length;
      if (el.resultState) {
        el.resultState.textContent = solving ? t('Calculating the new journey. The previous result remains visible.')
          : changed ? t('Inputs changed. Calculate journey again to update this result and use it.') : '';
        el.resultState.hidden = !result || (!solving && !changed);
      }
      return ready;
    }

    function showOverview(overview, show) {
      if (!overview) return;
      overview.hidden = !show;
      overview.closest?.('.travel-desk')?.classList.toggle('overview-hidden', !show);
    }

    function clearTravelResult() {
      solveVersion += 1;
      solving = false;
      solvedInputs = null;
      suggestion = null;
      state.travelResult = null;
      pendingFit = null;
      const el = travelElements();
      showOverview(el.overview, false);
      if (el.summary) el.summary.innerHTML = '';
      if (el.report) el.report.innerHTML = '';
      setMapFoot('');
      if (el.title) el.title.textContent = t('No journey selected');
      if (el.subtitle) el.subtitle.textContent = '';
      syncResultState();
    }

    /* --- the route drawn by hand -----------------------------------------------
       travel-draw.js holds the line and its gestures; here it is put on the
       journey map, and worked out as soon as it is finished or changed: it
       needs no search, so there is nothing to wait for. */
    let way = 'find';
    let drawnFor = '';
    let draftScale = 0;
    let holdView = false;
    let drawnShown = false;
    const drawsWay = () => way === 'draw';
    const drawPlace = () => `${state.activeWorldId || ''}|${travelScope()}|${mapFace()}`;

    /* Between degrees and the window, by the view itself and not the
       stage's box, which is still moving while a fit settles. */
    function plateBox() {
      const box = travelElements().map?.getBoundingClientRect?.();
      return box?.width ? { left: box.left + view.x, top: box.top + view.y,
        width: box.width * view.scale, height: box.height * view.scale } : null;
    }

    function groundAt(clientX, clientY) {
      const plate = plateBox();
      if (!plate) return null;
      const fx = (clientX - plate.left) / plate.width;
      const fy = (clientY - plate.top) / plate.height;
      const catalog = regionCatalog();
      const laea = win?.AtlasLaea || globalThis.AtlasLaea;
      const lens = win?.AtlasMapProjection || globalThis.AtlasMapProjection;
      let at = null;
      if (catalog) {
        const box = regionBox();
        const x = (fx - box.left) / box.width;
        const y = (fy - box.top) / box.height;
        if (x >= 0 && x <= 1 && y >= 0 && y <= 1) at = laea?.fromFraction?.(regionFrame(), x, y);
      } else if (lens?.fromFraction) {
        at = lens.fromFraction(travelProjection, fx, fy);
      }
      if (!at || !Number.isFinite(at.lon) || !Number.isFinite(at.lat)) return null;
      const round = value => Math.round(value * 1e6) / 1e6;
      return [round(at.lon), round(at.lat)];
    }

    const draw = TravelDraw.create({
      toScreen(point) {
        const plate = plateBox();
        const at = plate && sheetFraction({ lon: point[0], lat: point[1] });
        return at ? [plate.left + at.x * plate.width, plate.top + at.y * plate.height] : null;
      },
      fromScreen: groundAt,
      changed(what) {
        paintDraft();
        if (what !== 'line') return;
        syncWay();
        refreshTravelModes();
        if (!draw.points().length) dropDrawnRoute();
        else if (!draw.drawing()) solveDrawn();
      },
    });

    /* How the map carries on past its own edges (world/travel_drawn.py). */
    function lineWraps() {
      if (regionCatalog()) return { wraps: false, wrapsY: false };
      const edge = state.activeWorldData?.flat_world ? state.activeWorldData.flat_world.edge : 'globe';
      return { wraps: edge !== 'sea', wrapsY: edge === 'wrap' };
    }

    const polyline = (cls, points) =>
      `<polyline class="${cls}" points="${points.map(p => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(' ')}"></polyline>`;
    const drawnLine = (cls, coordinates) => travelSvgGeometry(coordinates).map(points => polyline(cls, points)).join('');

    function paintDraft() {
      const el = travelElements();
      draftScale = view.scale;
      if (!el.drawOverlay) return;
      if (!drawsWay() || !state.travelCatalog) { el.drawOverlay.innerHTML = ''; return; }
      const { line, lead, handles } = draw.draft();
      const wraps = lineWraps();
      const spread = points => (regionCatalog() ? points : TravelDraw.linePoints(points, wraps));
      // The finished line is the route itself, drawn from the journey.
      const settled = !draw.drawing() && !draw.busy() && state.travelResult?.drawn && solvedInputs === routeInputKey();
      const path = settled || line.length < 2 ? '' : drawnLine('travel-draw-shadow', spread(line)) + drawnLine('travel-draw-line', spread(line));
      const reach = lead ? drawnLine('travel-draw-lead', spread(lead)) : '';
      const last = line.length - 1;
      // A settled route has its own marks at its two ends.
      const dots = handles.filter(({ index }) => !settled || (index && index !== last)).map(({ index }) => {
        const at = sheetFraction({ lon: line[index][0], lat: line[index][1] });
        return `<circle class="travel-draw-point" cx="${(at.x * 1000).toFixed(2)}" cy="${(at.y * 500).toFixed(2)}" r="5"></circle>`;
      }).join('');
      el.drawOverlay.innerHTML = path + reach + dots;
      el.map?.classList?.toggle('is-drawing-way', draw.drawing() || draw.busy());
    }

    function holdCursor(event) {
      if (draw.busy()) return;
      travelElements().map?.classList?.toggle('is-over-point', Boolean(draw.handleAt(event.clientX, event.clientY)));
    }

    function syncWay() {
      const el = travelElements();
      const drawn = drawsWay();
      const ready = Boolean(state.travelCatalog);
      const points = draw.points();
      el.wayFind?.setAttribute('aria-pressed', String(!drawn));
      el.wayDraw?.setAttribute('aria-pressed', String(drawn));
      [el.wayFind, el.wayDraw].forEach(control => { if (control) control.disabled = !ready; });
      el.setup?.classList?.toggle('draws-way', drawn);
      state.travelDrawn = drawn && points.length > 1 && travelScope() === 'planet'
        ? { worldId: state.activeWorldId, points } : null;
      if (el.drawHelp) el.drawHelp.hidden = !drawn;
      if (el.drawTools) el.drawTools.hidden = !drawn;
      if (el.itinerary) el.itinerary.hidden = drawn || travelScope() === 'region';
      el.map?.classList?.toggle('draws-way', drawn);
      el.map?.classList?.toggle('is-drawing-way', drawn && draw.drawing());
      el.foot?.classList?.toggle('is-put-by', drawn && draw.drawing());
      el.foot?.parentElement?.classList.toggle('profile-shown', !el.foot.hidden && !(drawn && draw.drawing()));
      if (el.drawCount) {
        el.drawCount.textContent = draw.full() ? t('{count} points, the most a line can have', { count: points.length })
          : points.length === 1 ? t('1 point') : t('{count} points', { count: points.length });
      }
      if (el.drawUndo) el.drawUndo.disabled = !draw.canUndo();
      if (el.drawClear) el.drawClear.disabled = !points.length;
      if (el.drawFinish) {
        el.drawFinish.disabled = points.length < 2;
        if (el.drawFinish.dataset) el.drawFinish.dataset.i18n = draw.drawing() ? 'Finish line' : 'Continue line';
        el.drawFinish.textContent = draw.drawing() ? t('Finish line') : t('Continue line');
      }
    }

    function chooseWay(next) {
      if (way === next) return;
      way = next;
      setPicking(null);
      if (drawsWay()) {
        if (drawnFor !== drawPlace()) draw.set([]);
        drawnFor = drawPlace();
        view.max = Math.max(view.max, widestZoom());
      }
      const el = travelElements();
      if (el.note) el.note.textContent = '';
      syncWay();
      refreshTravelModes();
      paintDraft();
    }

    function dropDrawnRoute() {
      drawnShown = false;
      if (!state.travelResult?.drawn) return;
      clearTravelResult();
      resetRouteWeather();
      const el = travelElements();
      if (el.overlay) el.overlay.innerHTML = '';
    }

    /* The author is looking at the line they drew, so the map stays put. */
    async function solveDrawn() {
      holdView = true;
      try { await solveTravelRoute(); } finally { holdView = false; paintDraft(); }
    }

    /* The drawn line another world or scope left behind goes with it. */
    function forgetLine() {
      draw.set([]);
      drawnFor = drawPlace();
    }

    function drawKey(event) {
      if (!drawsWay() || !travelShown() || event.altKey || event.defaultPrevented) return;
      const target = event.target;
      if (target?.closest?.('input, select, textarea, [contenteditable="true"], [role="slider"], dialog')
        || (event.key === 'Enter' && target?.closest?.('button, summary, a')) || doc.querySelector?.('dialog[open]')) return;
      const command = event.metaKey || event.ctrlKey;
      let done = false;
      if (command) done = event.key.toLowerCase() === 'z' && !event.shiftKey && draw.undo();
      else if (event.key === 'Backspace' || event.key === 'Delete') done = draw.undo();
      else if (event.key === 'Enter') done = draw.drawing() && draw.finish();
      else if (event.key === 'Escape' && draw.busy()) done = draw.up({ type: 'pointercancel' });
      if (done) event.preventDefault?.();
    }

    let picking = null;

    function pickLayer() {
      const places = state.travelCatalog?.places || [];
      const dots = places.map(place => {
        // The other side's places are in the list, and on its own map.
        if (place.face && place.face !== mapFace()) return '';
        const at = sheetFraction(place);
        if (!at) return '';
        return `<circle class="travel-pick-dot${place.tier === 'Capital' ? ' is-capital' : ''}" cx="${(at.x * 1000).toFixed(2)}" cy="${(at.y * 500).toFixed(2)}" r="3"><title>${escapeHtml(place.name)}</title></circle>`;
      }).join('');
      return `<g class="travel-pick-layer">${dots}</g>`;
    }

    function setPicking(which) {
      const el = travelElements();
      picking = which === 'start' || which === 'end' ? which : null;
      el.pickStart?.setAttribute('aria-pressed', String(picking === 'start'));
      el.pickEnd?.setAttribute('aria-pressed', String(picking === 'end'));
      if (el.pickStart) el.pickStart.textContent = picking === 'start' ? t('Cancel') : t('Pick on map');
      if (el.pickEnd) el.pickEnd.textContent = picking === 'end' ? t('Cancel') : t('Pick on map');
      el.map?.classList?.toggle('is-picking', Boolean(picking));
      doc.querySelector?.('#travel-route-overlay .travel-pick-layer')?.remove();
      if (picking && el.overlay) el.overlay.insertAdjacentHTML?.('beforeend', pickLayer());
      if (picking && el.note) {
        el.note.textContent = picking === 'start' ? t('Click a settlement on the map for the start. Esc cancels.')
          : t('Click a settlement on the map for the destination. Esc cancels.');
      }
    }

    function chooseEndpoint(which, id) {
      const el = travelElements();
      const target = which === 'end' ? el.end : el.start;
      if (!target || !placeById(id)) return false;
      target.value = id;
      refreshTravelModes();
      return true;
    }

    /* The settlement nearest a click, if one is drawn close enough to it
       on screen to have been meant. */
    function pickAt(clientX, clientY) {
      const el = travelElements();
      const rect = el.stage?.getBoundingClientRect?.();
      const which = picking;
      if (!rect || !rect.width || !rect.height || !which) return null;
      let best = null;
      for (const place of state.travelCatalog?.places || []) {
        const at = sheetFraction(place);
        if (!at) continue;
        const x = rect.left + at.x * rect.width;
        const y = rect.top + at.y * rect.height;
        const distance = Math.hypot(x - clientX, y - clientY);
        if (!best || distance < best.distance) best = { place, distance };
      }
      if (!best || best.distance > 24) {
        if (el.note) el.note.textContent = t('No settlement there. Click on or near one of the dots, or press Esc.');
        return null;
      }
      chooseEndpoint(which, best.place.id);
      setPicking(null);
      if (el.note) {
        el.note.textContent = which === 'start' ? t('Starting from {place}.', { place: best.place.name })
          : t('Going to {place}.', { place: best.place.name });
      }
      return best.place;
    }

    /* A journey asked for from a place elsewhere in the app (the place
       actions): this place becomes one end, and the other end is left as it
       was unless it is the same place. The journey is not solved; the
       author chooses where it goes. */
    async function planJourney(placeId, which = 'from') {
      const id = String(placeId || '');
      if (!id || !state.activeWorldId) return false;
      chooseWay('find');
      state.travelInclude = [...new Set([...(state.travelInclude || []), id])];
      await loadTravelLab();
      const el = travelElements();
      const place = placeById(id);
      if (!place || !el.start || !el.end) {
        if (el.note) el.note.textContent = t('That place is not a travel endpoint in this world.');
        return false;
      }
      const end = which === 'to' ? 'end' : 'start';
      const other = end === 'end' ? el.start : el.end;
      chooseEndpoint(end, id);
      if (other.value === id) {
        const fallback = (state.travelCatalog?.places || []).find(row => row.id !== id);
        if (fallback) other.value = fallback.id;
        refreshTravelModes();
      }
      if (el.note) {
        el.note.textContent = end === 'start'
          ? t('From {place}.', { place: place.name })
          : t('To {place}.', { place: place.name });
      }
      return true;
    }

    function resetTravelLab() {
      setPicking(null);
      state.travelCatalog = null;
      way = 'find';
      draw.set([]);
      paintDraft();
      clearTravelResult();
      state.travelDisplayedAlternative = null;
      const el = travelElements();
      if (el.start) el.start.innerHTML = '<option value="" data-i18n="Open a world first">Open a world first</option>';
      if (el.end) el.end.innerHTML = '<option value="" data-i18n="Open a world first">Open a world first</option>';
      if (el.mode) el.mode.innerHTML = '<option value="" data-i18n="Open a world first">Open a world first</option>';
      if (el.season) el.season.innerHTML = '<option value="" data-i18n="Open a world first">Open a world first</option>';
      if (el.profile) el.profile.innerHTML = '<option value="" data-i18n="Open a world first">Open a world first</option>';
      if (el.year) el.year.value = '';
      if (el.setOut) el.setOut.value = '';
      if (el.historyBranch) el.historyBranch.innerHTML = '<option value="canon" data-i18n="Canon">Canon</option>';
      [el.start, el.end, el.mode, el.season, el.profile, el.partySize, el.year, el.setOut, el.historyBranch, el.swap, el.mapView,
        el.pickStart, el.pickEnd]
        .forEach(control => { if (control) control.disabled = true; });
      if (el.startName) el.startName.innerHTML = '';
      if (el.endName) el.endName.innerHTML = '';
      if (el.assumptionsSummary) el.assumptionsSummary.textContent = '';
      clearStops();
      resetTravelView(false);
      if (el.solve) el.solve.disabled = true;
      if (el.saveCampaign) el.saveCampaign.disabled = true;
      if (el.note) el.note.textContent = t('Commit or open a generated world to begin.');
      if (el.regionNote) el.regionNote.textContent = '';
      if (el.title) el.title.textContent = t('Open a world to plan a journey');
      if (el.subtitle) el.subtitle.textContent = '';
      clearSheet();
      if (el.overlay) el.overlay.innerHTML = '';
      if (el.empty) {
        el.empty.textContent = t('Open a world to plan a journey.');
        el.empty.classList.remove('hidden');
      }
      resetRouteWeather();
      if (el.weatherSeed) el.weatherSeed.value = '';
      clearRegionMapBox();
      syncScope();
    }

    /* Drawn once per world and scope, the first time Travel is shown with
       nothing planned: a journey asked for from elsewhere (a Manuscript
       scene, a campaign track, a place's Plan a journey) names its own
       places and is not overwritten. */
    let suggestedFor = null;

    async function suggestJourney() {
      const catalog = state.travelCatalog;
      if (!catalog || state.travelResult || solving || drawsWay() || (state.travelInclude || []).length) return;
      const key = `${catalog.worldId}|${travelScope()}`;
      if (suggestedFor === key) return;
      suggestedFor = key;
      const el = travelElements();
      const suggested = suggestedEndpoints(catalog.places);
      if (!suggested || el.start?.value !== suggested.start || el.end?.value !== suggested.end
        || !el.solve || el.solve.disabled) return;
      await solveTravelRoute({ suggested: suggested.port ? 'port' : 'neighbour' });
    }

    /* The list names a place and its tier; its kind ("rain-fed agrarian
       heartland") is in the line under the list, so the chosen entry fits
       the list rather than being cut off in it. */
    function placeOption(place) {
      // A two-sided disc's places say which face they are on: a journey
      // from one face to the other crosses the Edge.
      const face = place.face === 'back' ? t('the back') : place.face === 'front' ? t('the front') : null;
      const flags = [tierWord(place.tier), place.port ? t('port') : null, face].filter(Boolean).join(' · ');
      return `<option value="${escapeHtml(place.id)}">${escapeHtml(place.name)} — ${escapeHtml(flags)}</option>`;
    }

    function refreshTravelModes() {
      const el = travelElements();
      const places = state.travelCatalog?.places || [];
      const byId = new Map(places.map(place => [place.id, place]));
      const start = byId.get(el.start?.value);
      const end = byId.get(el.end?.value);
      const prior = el.mode?.value || 'foot';
      const drawn = drawsWay();
      if (!el.mode) return;
      el.mode.innerHTML = (state.travelCatalog?.modes || []).map(mode => {
        // A drawn line is taken by any mode: it has no towns to be fit for one.
        const allowed = drawn || Boolean(start?.modes?.includes(mode.id) && end?.modes?.includes(mode.id));
        const label = allowed ? t(mode.label) : t('{mode} — endpoints unavailable', { mode: t(mode.label) });
        return `<option value="${escapeHtml(mode.id)}" ${allowed ? '' : 'disabled'}>${escapeHtml(label)}</option>`;
      }).join('');
      const keep = [...el.mode.options].find(option => option.value === prior && !option.disabled);
      el.mode.value = keep ? prior : ([...el.mode.options].find(option => !option.disabled)?.value || '');
      syncRimSpeed();
      // A round trip comes back to where it began by way of its stops.
      if (el.solve) el.solve.disabled = solving || !el.mode.value || (drawn ? draw.points().length < 2
        : !start || !end || (start.id === end.id && !routeStops().length));
      syncEndpointNames();
      syncAssumptions();
      syncResultState();
    }

    /* One catalog load at a time per world and set of included places: a
       journey opened from the Manuscript asks for its two towns while the
       tab switch asks for the catalog, and both must get the same one. */
    let catalogLoad = null;

    function catalogKey() {
      const include = [...new Set((state.travelInclude || []).filter(Boolean).map(String))].sort();
      const el = travelElements();
      const revision = state.activeWorldData?.active_revision;
      const subject = `${state.activeWorldId}|${travelScope()}|${include.join(',')}|${el.year?.value || ''}|${el.historyBranch?.value || 'canon'}`;
      return { include, key: revision ? `${subject}|${revision}` : subject };
    }

    /* `suggest`: Travel is being shown (web/workspace-navigation.js), so a
       world with nothing planned opens on its suggested journey. */
    async function loadTravelLab(options = {}) {
      const worldId = state.activeWorldId;
      await readTravelLab(options);
      if (options.suggest && !options.signal?.aborted && worldId && state.activeWorldId === worldId) await suggestJourney();
    }

    // Opening a world primes Travel in the background with an abort signal.
    // Its catalogue for this exact revision and selection cannot supersede
    // a journey the author has already requested against that catalogue.
    function ownsJourney(key, signal) {
      return Boolean(signal && state.travelCatalog?.includeKey === key
        && (solving || state.travelResult));
    }

    async function readTravelLab(options = {}) {
      const { signal } = options;
      if (signal?.aborted || !doc.getElementById('tab-travel')) return;
      if (!state.activeWorldId) {
        resetTravelLab();
        return;
      }
      const { include, key } = catalogKey();
      if (state.travelCatalog?.worldId === state.activeWorldId
        && (state.travelCatalog.includeKey || `${state.activeWorldId}|`) === key
        && (!options.force || ownsJourney(key, signal))) {
        // Travel shown again: its sheet, if it was asked for while hidden.
        syncSheet();
        return;
      }
      if (catalogLoad?.key === key && !catalogLoad.signal?.aborted) return catalogLoad.promise;
      const promise = readTravelCatalog(include, key, signal);
      catalogLoad = { key, promise, signal };
      try {
        await promise;
      } finally {
        if (catalogLoad?.promise === promise) catalogLoad = null;
      }
    }

    async function readTravelCatalog(include, key, signal) {
      const el = travelElements();
      const selected = {start:el.start?.value, end:el.end?.value, mode:el.mode?.value, season:el.season?.value, profile:el.profile?.value};
      const worldId = state.activeWorldId;
      const branch = el.historyBranch?.value || 'canon';
      if (el.note) el.note.textContent = t('Reading named places and route surfaces…');
      if (el.regionNote) el.regionNote.textContent = '';
      try {
        const fields = [];
        const region = travelScope() === 'region';
        if (region) fields.push('scope=region');
        else if (include.length) fields.push(`include=${encodeURIComponent(include.join(','))}`);
        if (el.year?.value && !region) fields.push(`year=${encodeURIComponent(el.year.value)}`, `history_branch=${encodeURIComponent(branch)}`);
        const query = fields.length ? `?${fields.join('&')}` : '';
        const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/travel/places${query}`, { signal });
        const catalog = await response.json();
        if (!response.ok) throw new Error(catalog.error || t('Could not load travel places'));
        // A newer load (another world, other places) has the last word.
        if (signal?.aborted || catalogKey().key !== key || ownsJourney(key, signal)) return;
        catalog.worldId = state.activeWorldId;
        catalog.includeKey = key;
        state.travelCatalog = catalog;
        if (drawnFor !== drawPlace()) forgetLine();
        clearTravelResult();
        clearStops();
        setPicking(null);
        [el.start, el.end, el.mode, el.season, el.profile, el.partySize, el.year, el.setOut, el.historyBranch, el.swap,
          el.pickStart, el.pickEnd]
          .forEach(control => { if (control) control.disabled = false; });
        const optionsHtml = catalog.places.map(placeOption).join('');
        el.start.innerHTML = optionsHtml;
        el.end.innerHTML = optionsHtml;
        const suggested = suggestedEndpoints(catalog.places);
        if (suggested) {
          el.start.value = suggested.start;
          el.end.value = suggested.end;
        }
        // Seasons and route options are the catalogue's own words (world/travel_settings.py,
        // world/region_travel.py); t() says them in the reader's language.
        el.season.innerHTML = catalog.seasons.map(row =>
          `<option value="${escapeHtml(row.id)}">${escapeHtml(t(row.label))}</option>`).join('');
        el.profile.innerHTML = (catalog.profiles || [{ id: 'balanced', label: 'Balanced' }]).map(row =>
          `<option value="${escapeHtml(row.id)}">${escapeHtml(t(row.label))}</option>`).join('');
        if (el.historyBranch) {
          const branches = [...(catalog.history_branches || [{id:'canon',title:'Canon'}])];
          if (!branches.some(row => row.id === branch)) branches.push({id:branch,title:t('Unavailable history')});
          // The canon is the app's word; another branch's title is the author's.
          el.historyBranch.innerHTML = branches.map(row => `<option value="${escapeHtml(row.id)}">${escapeHtml(row.id === 'canon' && row.title === 'Canon' ? t('Canon') : row.title)}</option>`).join('');
          el.historyBranch.value = branch;
        }
        for (const name of ['start','end','season','profile']) {
          if (selected[name] && [...(el[name]?.options || [])].some(row => row.value === selected[name])) el[name].value = selected[name];
        }
        if (el.historyNote) el.historyNote.textContent = catalog.history?.note || t('Leave the year blank for the current world.');
        fillTravelMapViews();
        applyTravelMapView(readTravelMapView());
        resetTravelView(false);
        el.empty?.classList.add('hidden');
        el.overlay.innerHTML = '';
        const note = say(catalog.i18n?.note, catalog.note);
        const wildRegion = catalog.scope === 'region' && catalog.wild;
        if (el.regionNote) el.regionNote.textContent = wildRegion ? note : '';
        if (el.note) el.note.textContent = wildRegion ? '' : note;
        syncScope();
        refreshTravelModes();
        paintDraft();
      } catch (error) {
        if (signal?.aborted || catalogKey().key !== key || ownsJourney(key, signal)) return;
        resetTravelLab();
        if (el.note) el.note.textContent = error.message;
      }
    }

    /* A step tears where the sheet puts its two ends far further apart than
       the ground between them: the dateline on the stretched and oval
       sheets, the equator between the two Gott disks, a butterfly's cuts.
       A route step is a few cells, so the margin is generous. */
    function travelStepTears(a, b) {
      // A region's sheet is one plane: nothing tears.
      if (regionCatalog()) return false;
      // A butterfly's or the icosahedron's cut, however narrow the gap.
      const lens = win?.AtlasMapProjection || globalThis.AtlasMapProjection;
      if (lens?.tears?.(travelProjection, a.lon, a.lat, b.lon, b.lat)) return true;
      // A doughnut's top joins its bottom, where no globe's pole does.
      if (lineWraps().wrapsY && Math.abs(b.lat - a.lat) > 90) return true;
      const rad = Math.PI / 180;
      const h = Math.sin((b.lat - a.lat) * rad / 2) ** 2
        + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin((b.lon - a.lon) * rad / 2) ** 2;
      const groundDeg = 2 * Math.asin(Math.min(1, Math.sqrt(h))) / rad;
      const jump = Math.hypot(b.x - a.x, b.y - a.y);
      return jump > 24 && jump > 6 * groundDeg * 1000 / 360;
    }

    function travelSvgGeometry(coordinates) {
      const segments = [];
      let current = [];
      for (const point of coordinates || []) {
        const lon = Number(point[0]);
        const lat = Number(point[1]);
        const at = sheetFraction({ lon, lat });
        const next = at ? { lon, lat, x: at.x * 1000, y: at.y * 500 } : null;
        if (!next || (current.length && travelStepTears(current[current.length - 1], next))) {
          if (current.length > 1) segments.push(current);
          current = [];
        }
        if (next) current.push(next);
      }
      if (current.length > 1) segments.push(current);
      return segments;
    }

    function renderTravelRouteGeometry(route, colour = null) {
      const el = travelElements();
      const polylines = (route?.parts || [{ points: route?.coordinates }]).flatMap(part => travelSvgGeometry(part.points).map(points => {
        const value = points.map(p => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(' ');
        return `<polyline class="travel-route-shadow" points="${value}"></polyline><polyline class="travel-route-line${part.sea ? ' is-sea' : ''}" ${colour ? `style="--travel-route-colour:${escapeHtml(colour)}"` : ''} points="${value}"></polyline>`;
      })).join('');
      const first = route.coordinates[0];
      const last = route.coordinates[route.coordinates.length - 1];
      const marker = (point, cls) => {
        const at = point && sheetFraction({ lon: point[0], lat: point[1] });
        return at ? `<circle class="${cls}" cx="${(at.x * 1000).toFixed(2)}" cy="${(at.y * 500).toFixed(2)}" r="6"></circle>` : '';
      };
      // Where a drawn line crosses what the party cannot, broken.
      const assumed = (route === state.travelResult?.route ? state.travelResult.drawn?.crossings || [] : [])
        .flatMap(row => row.stretches || []).map(points => drawnLine('travel-route-assumed', points)).join('');
      el.overlay.innerHTML = polylines + assumed + marker(route.parts ? route.start : first, 'travel-route-start')
        + marker(route.parts ? route.end : last, 'travel-route-end');
      if (picking) el.overlay.insertAdjacentHTML?.('beforeend', pickLayer());
      /* A world is huge and a journey is not: bring the road into view. */
      if (!holdView && first) fitTravelRoute(route.coordinates, true);
    }

    function travelElevationChart(profile) {
      const samples = profile?.samples || [];
      if (samples.length < 2) return '<p class="side-note" data-i18n="Elevation samples are unavailable.">Elevation samples are unavailable.</p>';
      const maxDistance = Math.max(1, Number(samples.at(-1).distance_km));
      const values = samples.map(row => Number(row.elevation_m));
      const low = Math.min(...values);
      const high = Math.max(...values);
      const span = Math.max(1, high - low);
      const points = samples.map(row => {
        const x = Number(row.distance_km) / maxDistance * 700;
        const y = 122 - (Number(row.elevation_m) - low) / span * 104;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      }).join(' ');
      // The heights stand beside the drawing, in the page's own text: as SVG
      // text in a viewBox stretched to the panel (preserveAspectRatio none)
      // they were squeezed to half their width and could not be read.
      return `<div class="travel-elevation-figure">
        <svg class="travel-elevation-chart" viewBox="0 0 700 140" preserveAspectRatio="none" role="img" aria-label="${escapeHtml(t('Elevation profile from {low} to {high}', { low: displayUnit('length-m', low, 0), high: displayUnit('length-m', high, 0) }))}">
        <line x1="0" y1="122" x2="700" y2="122"></line>
        <polygon points="0,122 ${points} 700,122"></polygon>
        <polyline points="${points}"></polyline>
      </svg>
        <span class="travel-elevation-high" aria-hidden="true">${escapeHtml(displayUnit('length-m', high, 0))}</span>
        <span class="travel-elevation-low" aria-hidden="true">${escapeHtml(displayUnit('length-m', low, 0))}</span>
      </div>`;
    }

    /* The elevation profile: its climb and fall beside the drawing. */
    function elevationPanel(elevation) {
      return `<div class="travel-elevation-panel">
          <div><span class="eyebrow" data-i18n="Elevation profile">Elevation profile</span><strong>${escapeHtml(t('{ascent} up · {descent} down', { ascent: displayUnit('length-m', elevation.ascent_m || 0, 0), descent: displayUnit('length-m', elevation.descent_m || 0, 0) }))}</strong></div>
          ${travelElevationChart(elevation)}
        </div>`;
    }

    /* The strip under the map (index.html #travel-map-foot): the journey's
       elevation profile, or nothing, when the journey has none to show. */
    let releaseProfile;
    // Match distances along the route, as in journeyGpx. Elevation samples
    // are decimated independently of the track. Never bridge a projection cut.
    function connectProfile(foot, route, samples) {
      const chart = foot.querySelector?.('.travel-elevation-chart');
      const {map, overlay} = travelElements();
      if (!chart || !map || !overlay || !route?.coordinates || !samples?.length) return;
      const points = route.coordinates, along = [0];
      for (let i = 1; i < points.length; i++) along.push(along[i-1] + arcKm(points[i-1], points[i], 1));
      const distance = samples.at(-1).distance_km || 1;
      let segment = 1;
      const projected = points.map(([lon, lat]) => {
        const at = sheetFraction({lon, lat});
        return at && {lon, lat, x: at.x * 1000, y: at.y * 500};
      });
      const positions = samples.map(row => {
        const target = row.distance_km / distance * along.at(-1);
        while (segment < points.length - 1 && along[segment] < target) segment++;
        const a = projected[segment-1], b = projected[segment];
        const k = (target - along[segment-1]) / (along[segment] - along[segment-1] || 1);
        if (!a || !b || travelStepTears(a, b)) return k < .5 ? a : b;
        return {x: a.x + k * (b.x - a.x), y: a.y + k * (b.y - a.y)};
      });
      const label = foot.querySelector('.travel-elevation-panel strong');
      const chartPoints = chart.querySelector('polyline').points;
      const marker = doc.createElementNS('http://www.w3.org/2000/svg', 'circle');
      marker.setAttribute('class', 'travel-position');
      const dot = marker.cloneNode();
      let current = 0;
      const select = index => {
        current = Math.max(0, Math.min(index, samples.length - 1));
        const row = samples[current], at = positions[current];
        label.textContent = displayUnit('distance-km', row.distance_km, 1) + ' · ' + displayUnit('length-m', row.elevation_m, 0);
        chart.setAttribute('aria-valuenow', current);
        chart.setAttribute('aria-valuetext', label.textContent);
        if (at) {
          marker.setAttribute('cx', at.x); marker.setAttribute('cy', at.y);
          marker.setAttribute('r', 6000 / Math.max(1, overlay.getBoundingClientRect().width));
          overlay.append(marker);
        } else marker.remove();
        const point = chartPoints.getItem(current);
        dot.setAttribute('cx', point.x); dot.setAttribute('cy', point.y); dot.setAttribute('r', '6');
        chart.append(dot);
      };
      const summary = label.textContent;
      const clear = () => {
        if (doc.activeElement === chart) return;
        marker.remove(); dot.remove(); label.textContent = summary;
      };
      chart.setAttribute('role', 'slider');
      chart.setAttribute('data-tip', t('Hover or use the arrow keys to follow the route on the map and read the elevation.'));
      chart.setAttribute('tabindex', '0');
      chart.setAttribute('aria-valuemin', '0');
      chart.setAttribute('aria-valuemax', samples.length - 1);
      chart.setAttribute('aria-valuenow', '0');
      chart.addEventListener('focus', () => select(current));
      chart.addEventListener('blur', clear);
      chart.addEventListener('keydown', event => {
        const steps = {Home: 0, End: samples.length - 1, ArrowRight: current + 1, ArrowLeft: current - 1,
          ArrowUp: current + 1, ArrowDown: current - 1};
        if (Object.hasOwn(steps, event.key)) { event.preventDefault(); select(steps[event.key]); }
      });
      const hover = event => {
        if (event.buttons || picking || (drawsWay() && draw.drawing())) return;
        const onMap = event.currentTarget === map;
        const box = (onMap ? overlay : chart).getBoundingClientRect();
        let best = Infinity, found = 0;
        positions.forEach((at, i) => {
          if (!at && onMap) return;
          const delta = onMap ? Math.hypot(event.clientX - box.left - at.x * box.width / 1000,
            event.clientY - box.top - at.y * box.height / 500)
            : Math.abs((event.clientX - box.left) / box.width * distance - samples[i].distance_km);
          if (delta < best) { best = delta; found = i; }
        });
        if (onMap && best > 32) clear();
        else select(found);
      };
      for (const target of [map, chart]) {
        target.addEventListener('pointermove', hover);
        target.addEventListener('pointerleave', clear);
      }
      return () => {
        map.removeEventListener('pointermove', hover);
        map.removeEventListener('pointerleave', clear);
        marker.remove();
      };
    }

    function setMapFoot(markup, result) {
      releaseProfile?.();
      releaseProfile = null;
      const foot = travelElements().foot;
      if (!foot) return;
      foot.innerHTML = markup;
      if (markup) releaseProfile = connectProfile(foot, result?.route, result?.elevation_profile?.samples);
      foot.hidden = !markup;
      foot.parentElement?.classList.toggle('profile-shown', !foot.hidden);
    }

    // Keep only the inputs and camera in the manuscript bookmark. In the
    // same session leave the solved journey, weather and journal untouched.
    function journeyBookmark() {
      if (!state.travelResult || solvedInputs !== routeInputKey()) return null;
      const {start_id: from, end_id: to, ...inputs} = routeInputs();
      const box = travelElements().map?.getBoundingClientRect();
      const camera = box?.width && box.height
        ? { scale: view.scale, x: view.x / box.width, y: view.y / box.height } : null;
      return {from, to, ...inputs, scope: travelScope(), camera};
    }

    async function resumeJourney(bookmark) {
      const world = state.activeWorldId;
      const current = journeyBookmark();
      const {camera, ...route} = bookmark;
      if (!current || Object.keys(route).some(key => JSON.stringify(route[key]) !== JSON.stringify(current[key]))) {
        if (!await showTravelJourney(route)) return false;
      }
      if (world !== state.activeWorldId || !state.travelResult) return false;
      desk?.shown();
      const box = travelElements().map?.getBoundingClientRect();
      if (camera && box?.width && box.height && [camera.scale, camera.x, camera.y].every(Number.isFinite)) {
        pendingFit = null;
        // This camera already uses the post-layout width. Do not apply
        // the result column's pending ResizeObserver ratio a second time.
        desk?.measure(box.width);
        view.scale = camera.scale;
        view.x = camera.x * box.width;
        view.y = camera.y * box.height;
        clampTravelView();
        applyTravelView(false);
      }
      return true;
    }

    /* A journey another workspace asks to see -- the Manuscript's "Show the
       route" -- solved between two settlements by their ids. */
    async function showTravelJourney(route = {}) {
      const line = Array.isArray(route.drawn) && route.drawn.length > 1 ? route.drawn : null;
      const from = line ? '' : String(route.from || '');
      const to = line ? '' : String(route.to || '');
      const stops = !line && Array.isArray(route.stops) ? route.stops.slice(0, 6) : [];
      const world = state.activeWorldId;
      if (!world || (!line && (!from || !to || (from === to && !stops.length)))) return false;
      const named = line ? [] : [from, to, ...stops.map(stop => stop.id)];
      if (!line) state.travelInclude = named;
      const initial = travelElements();
      if (initial.year) initial.year.value = route.year ?? '';
      if (initial.setOut) initial.setOut.value = route.departure_day ?? '';
      if (initial.historyBranch) {
        const branch = route.history_branch || 'canon';
        if (![...initial.historyBranch.options].some(row => row.value === branch)) initial.historyBranch.add(new win.Option(branch, branch));
        initial.historyBranch.value = branch;
      }
      // A scene's journey between a region's places opens Travel on the
      // region; one between the planet's settlements on the planet.
      const scope = route.scope === 'region' ? 'region' : 'planet';
      if (regionWorld() && travelScope() !== scope) {
        state.travelScopeChoice = { world: state.activeWorldId, scope };
        clearTravelResult();
        resetRouteWeather();
        if (initial.overlay) initial.overlay.innerHTML = '';
        syncScope();
        await loadTravelLab({ force: true });
      } else {
        await loadTravelLab();
      }
      if (world !== state.activeWorldId || state.travelCatalog?.worldId !== world) return false;
      const el = travelElements();
      const places = state.travelCatalog?.places || [];
      if (!el.start || !el.end || !named.every(id => places.some(place => place.id === id))) {
        if (el.note) el.note.textContent = t('These two places are not travel endpoints in this world.');
        return false;
      }
      clearStops();
      if (line) chooseFace(route.face === 'back' ? 'back' : 'front');
      chooseWay(line ? 'draw' : 'find');
      if (line) {
        draw.set(line);
        syncWay();
      } else {
        el.start.value = from;
        el.end.value = to;
      }
      if (stops.length && el.stops && !regionCatalog()) {
        el.stops.innerHTML = stops.map(stopRow).join('');
        if (el.addStop) el.addStop.disabled = stops.length >= 6;
      }
      refreshTravelModes();
      const wanted = [...(el.mode?.options || [])].find(option => option.value === route.mode && !option.disabled);
      if (route.mode && !wanted) {
        if (el.note) el.note.textContent = t('This journey’s travel mode is unavailable for these endpoints. Choose a mode to solve another journey.');
        return false;
      }
      if (wanted) el.mode.value = wanted.value;
      for (const key of ['season', 'profile']) if (route[key] && el[key]) el[key].value = route[key];
      if (route.party_size && el.partySize) el.partySize.value = route.party_size;
      syncRimSpeed();
      if (el.rimSpeed && route.rim_kmh) el.rimSpeed.value = route.rim_kmh;
      const previous = state.travelResult;
      await solveTravelRoute();
      paintDraft();
      return Boolean(state.travelResult && previous !== state.travelResult && world === state.activeWorldId);
    }

    async function showTravelRouteChoice(index) {
      const result = state.travelResult;
      if (!result) return;
      const choice = index < 0 ? result : result.alternatives?.[index];
      if (!choice?.route) return;
      if (index >= 0) {
        const el = travelElements();
        if (el.profile) el.profile.value = choice.profile;
        if (el.note) el.note.textContent = t('Recalculating {profile} as the active journey…', { profile: t(choice.profile_label) });
        await solveTravelRoute();
        return;
      }
      state.travelDisplayedAlternative = index;
      const colours = ['#71bfd0', '#db8a73', '#a7c86f'];
      renderTravelRouteGeometry(choice.route, index < 0 ? null : colours[index % colours.length]);
      const el = travelElements();
      el.subtitle.textContent = index < 0
        ? planetSubtitle(result)
        : `${t('Map showing {profile} alternative', { profile: t(choice.profile_label) })} · ${
          displayUnit('distance-km', choice.distance_km, 0)} · ${daysText(choice.travel_days)}`;
      doc.querySelectorAll('[data-travel-choice]').forEach(button =>
        button.classList.toggle('active', Number(button.dataset.travelChoice) === index));
    }

    function downloadJourney(kind = 'csv') {
      const result = state.travelResult;
      if (!result?.journal?.length || !win?.URL?.createObjectURL) return;
      const radius = state.activeWorldData?.planet_radius_km || state.activeWorldData?.summary?.planet?.radius_km;
      const text = kind === 'gpx' ? journeyGpx(result, radius) : journeyCsv(result);
      if (!text) return;
      const url = win.URL.createObjectURL(new win.Blob([text], { type: kind === 'gpx' ? 'application/gpx+xml' : 'text/csv' }));
      const link = doc.createElement('a');
      const slug = value => String(value || '').replace(/[^A-Za-z0-9_-]+/g, '-').replace(/^-|-$/g, '').slice(0, 40);
      link.href = url;
      link.download = `journey-${slug(result.start?.name) || 'start'}-to-${slug(result.end?.name) || 'end'}.${kind}`;
      doc.body.append(link); link.click(); link.remove();
      win.setTimeout?.(() => win.URL.revokeObjectURL(url), 1000);
    }

    /* A sea journey from town to town: the harbour approaches the sailing
       time leaves out, walked by the land travel model, either side of the
       passage. Folded, so the sailing estimate stays the headline; its legs
       add up to the whole (world/travel.py _door_to_door). */
    function doorToDoorMarkup(whole) {
      if (!whole?.legs?.length) return '';
      const figure = (km, days) => `${displayUnit('distance-km', km, 1)} · ${
        t('{days} days', { days: deviceNumber(Number(days || 0)) })}`;
      const where = leg => leg.kind === 'sea' ? t('The water passage')
        : leg.from ? t('{place} to the quay', { place: leg.from })
          : t('The quay to {place}', { place: leg.to || '' });
      const legs = whole.legs.map(leg => `<li data-travel-leg="${escapeHtml(leg.kind)}"><strong>${
        escapeHtml(t(leg.mode_label || ''))}</strong><span>${escapeHtml(where(leg))} · ${
        escapeHtml(figure(leg.distance_km, leg.travel_days))}</span></li>`).join('');
      return `<details class="travel-door-to-door" data-travel-door-to-door>
          <summary><span data-i18n="Door to door">Door to door</span><strong>${
            escapeHtml(figure(whole.distance_km, whole.travel_days))}</strong></summary>
          <ol class="travel-door-legs">${legs}</ol>
          <p class="travel-estimate-note" data-i18n="The harbour approaches are walked by the world's roads and ground, in the same season and with the same objective as the voyage.">The harbour approaches are walked by the world's roads and ground, in the same season and with the same objective as the voyage.</p>
        </details>`;
    }

    /* A scene at a region journey's destination: the region's place, the
       journey from the place it left, by the manuscript's nearest way of
       travelling (a cart is its wagon; a river boat has none, so the scene
       keeps no mode). Region journeys have no dated history. */
    const SCENE_MODES = Object.freeze({ foot: 'foot', horse: 'horse', cart: 'wagon', ship: 'ship' });
    function writeRegionScene(result) {
      if (!result?.end) return;
      const { start, end, line } = sceneEnds(result);
      context.writeScene?.({ id: end.id, gazetteerId: `regionplaces:${end.id}`, name: end.name },
        { from: `regionplaces:${start.id}`, mode: SCENE_MODES[result.mode] || '', profile: result.profile,
          party_size: result.party_size, season: result.season, year: null, history_branch: 'canon', ...line });
    }

    /* The two places a journey's scene lies between. A drawn line's are the
       ones nearest its ends; the scene keeps the line and says how far off
       they are. */
    function sceneEnds(result) {
      if (!result.drawn) return { start: result.start, end: result.end, line: {} };
      const start = result.start.nearest, end = result.end.nearest;
      const away = row => displayUnit('distance-km', row.km, row.km < 100 ? 1 : 0);
      const note = [t('The scene’s journey follows the route you drew.')];
      if (!start.at) note.push(t('It starts {distance} from {place}, the nearest place.', { distance: away(start), place: start.name }));
      if (!end.at) note.push(t('It ends {distance} from {place}, the nearest place, so the scene is set there.', { distance: away(end), place: end.name }));
      return { start, end, line: { drawn: result.drawn.points, note: note.join(' ') } };
    }

    /* Hours of travel as a reader says them: minutes under an hour. */
    function hoursText(hours) {
      const value = Number(hours) || 0;
      if (value < 1) return t('{minutes} minutes', { minutes: Math.max(1, Math.round(value * 60)) });
      return t('{hours} hours', { hours: deviceNumber((Math.round(value * 10) / 10)) });
    }

    const objectiveWord = result => (result.drawn ? t('drawn by hand') : t(result.profile_label || 'Balanced'));

    /* A planet journey's line under its title: how, when, to what end, and how many. */
    function planetSubtitle(result) {
      return `${t(result.mode_label)} · ${t('Route assumptions')} · ${t(result.season_label)} · ${objectiveWord(result)} · ${
        t('party of {count}', { count: Number(result.party_size || 4) })}`;
    }

    // world/travel.py's named hazards and toll pressures.
    const hazardWord = value => known({
      'high mountain ground': t('high mountain ground'), 'permanent ice': t('permanent ice'),
      'marsh crossings': t('marsh crossings'), 'flooded swamp forest': t('flooded swamp forest'),
      'bog and fen underfoot': t('bog and fen underfoot'), 'tidal salt-marsh creeks': t('tidal salt-marsh creeks'),
      'tidal mangrove': t('tidal mangrove'), 'supernatural exposure': t('supernatural exposure'),
      'portages, the boat carried': t('portages, the boat carried'),
      'thin air near the ceiling': t('thin air near the ceiling'), 'bitter cold aloft': t('bitter cold aloft'),
      'long flights over open water': t('long flights over open water'), 'wild magic in the air': t('wild magic in the air'),
      'lightless passages': t('lightless passages'), 'geothermal heat': t('geothermal heat'),
      'dead air': t('dead air'), 'underground rivers to wade': t('underground rivers to wade'),
    }, value);

    /* How a flight or a river-boat journey went (world/travel.py): the hours
       aloft and the ceiling with what the season's winds made of it, or the
       river's current with it and against it and the carries between. */
    function wayMarkup(result) {
      const flight = result.flight;
      if (flight) {
        const effect = Number(result.wind_advantage?.estimated_speed_effect_pct || 0);
        const winds = effect > 0 ? t('the season’s winds made it {share}% quicker', { share: effect })
          : effect < 0 ? t('the season’s winds made it {share}% slower', { share: -effect })
            : t('the season’s winds made little difference');
        return `<p class="travel-estimate-note" data-travel-way="flight">${escapeHtml(t('Up to {hours} hours aloft a day, turning aside from ground above {ceiling}; {winds}.', {
          hours: flight.hours_aloft, ceiling: displayUnit('length-m', flight.ceiling_m, 0), winds }))}</p>`;
      }
      const below = result.underworld;
      if (below) {
        // The named caverns, seas and portals an Underworld journey passes
        // (world/underworld.py journey_reading); the names are the world's.
        const names = (below.passes || []).map(row => row.name).filter(Boolean);
        return `<p class="travel-estimate-note" data-travel-way="underworld">${escapeHtml(names.length
          ? t('Down a portal and through the dark by {places}.', { places: names.join(' · ') })
          : t('Down a portal and through the dark tunnels of the Underworld.'))}</p>`;
      }
      const way = result.water_way;
      if (!way) return '';
      const km = value => displayUnit('distance-km', value || 0, 0);
      return `<p class="travel-estimate-note" data-travel-way="river">${escapeHtml(t('Downstream {down} · upstream {up} · still water {still} · carried {carried} at {carried_pace} a day ({count} portages).', {
        down: km(way.downstream_km), up: km(way.upstream_km), still: km(way.still_km), carried: km(way.portage_km),
        carried_pace: km(way.portage_km_day), count: way.portages }))}</p>`;
    }
    const pressureWord = value => known({
      none: t('none'), light: t('light'), material: t('material'), heavy: t('heavy'),
    }, value);
    // world/travel_reading.py's fixed readings of the sea and the supplies.
    const readingWords = value => known({
      'currents reduce the estimated sailing time': t('currents reduce the estimated sailing time'),
      'currents increase the estimated sailing time': t('currents increase the estimated sailing time'),
      'currents are mixed along this passage': t('currents are mixed along this passage'),
      'prevailing winds generally assist this passage': t('prevailing winds generally assist this passage'),
      'prevailing winds generally oppose this passage': t('prevailing winds generally oppose this passage'),
      'prevailing winds are mixed or mostly cross-route': t('prevailing winds are mixed or mostly cross-route'),
      'This dry leg exceeds a practical seven-day reserve; plan caches, wells, guides or a different route.':
        t('This dry leg exceeds a practical seven-day reserve; plan caches, wells, guides or a different route.'),
    }, value);

    function daysText(days) {
      const value = Math.round((Number(days) || 0) * 10) / 10;
      return value === 1 ? t('1 day') : t('{days} days', { days: deviceNumber(value) });
    }

    /* An itinerary's days and borders in words: "1 days resting · 0 realm
       borders" read as a template (fresh-eyes walk, Delta V16). */
    function itineraryFacts(result) {
      const borders = Number(result.border_crossings) || 0;
      return [
        t('{days} on the move', { days: daysText(result.moving_days) }),
        Number(result.rest_days) > 0 ? t('{days} resting', { days: daysText(result.rest_days) }) : '',
        borders === 0 ? t('No realm borders') : borders === 1 ? t('1 realm border')
          : t('{count} realm borders', { count: borders }),
      ].filter(Boolean).join(' · ');
    }

    /* Where a drawn line crosses what the party cannot (world/travel_drawn.py,
       world/region_travel_drawn.py): what was assumed there, in words. */
    function assumedLines(result) {
      return (result?.drawn?.crossings || []).map(row => {
        const region = row.hours !== undefined;
        const km = region ? row.km_hour : row.km_day;
        const pace = displayUnit('distance-km', km || 0, km < 10 ? 1 : 0);
        const said = { distance: displayUnit('distance-km', row.km, row.km < 100 ? 1 : 0),
          pace: region ? t('{distance} an hour', { distance: pace }) : t('{distance} a day', { distance: pace }),
          time: region ? hoursText(row.hours) : daysText(row.days) };
        if (row.kind === 'sea') {
          return row.by === 'ship' ? t('Open sea, {distance}: taken by ship at about {pace}, {time}.', said)
            : t('Open sea, {distance}: kept to in the same boat at about {pace}, {time}.', said);
        }
        if (row.kind === 'lake') return t('Lake water, {distance}: taken by boat at about {pace}, {time}.', said);
        if (row.kind === 'peaks') return t('Peaks above the flight ceiling, {distance}: flown round at twice the way, {time}.', said);
        if (row.kind === 'river') return t('Broad river without a crossing, {distance}: taken by ferry with half an hour’s wait, {time}.', said);
        if (row.kind === 'steep') return t('Slopes too steep for the party, {distance}: climbed slowly at about {pace}, {time}.', said);
        return result.mode === 'underworld'
          ? t('Away from the underground passages, {distance}: covered on foot above ground at about {pace}, {time}.', said)
          : t('Dry land, {distance}: covered on foot at about {pace}, {time}.', said);
      });
    }

    function assumedMarkup(result) {
      const lines = assumedLines(result);
      if (!lines.length) return '';
      return `<article class="travel-assumed" data-travel-assumed><strong data-i18n="Assumed along your line">Assumed along your line</strong>
          <p data-i18n="Your line crosses ground this party cannot. It is kept as you drew it, broken on the map there, and counted like this:">Your line crosses ground this party cannot. It is kept as you drew it, broken on the map there, and counted like this:</p>
          <ul>${lines.map(line => `<li>${escapeHtml(line)}</li>`).join('')}</ul></article>`;
    }

    /* A journey on a region world's region (world/region_travel.py): hours
       and the travelling days they make, the roads it keeps to, the rivers
       it crosses and how, and, by water, each leg door to door. */
    function renderRegionRoute(result) {
      const el = travelElements();
      state.travelResult = result;
      solvedInputs = routeInputKey();
      state.travelDisplayedAlternative = -1;
      el.title.textContent = `${result.start.name} → ${result.end.name}`;
      el.subtitle.textContent = `${t(result.mode_label)} · ${t(result.season_label)} · ${objectiveWord(result)} · ${
        t('{hours}-hour travelling days', { hours: deviceNumber(Number(result.hours_per_day)) })}`;
      // A journey on one side of a disc turns the map to that side.
      if (!result.across_edge && regionCatalog()?.faces && (result.face || 'front') !== mapFace()) {
        state.travelFace = { world: state.activeWorldId, face: result.face || 'front' };
        syncFace();
        applyTravelMapView(regionMapView);
      }
      renderTravelRouteGeometry(shownRoute(result));
      const counts = result.crossing_counts || {};
      const crossing = (count, one, many) => (!count ? '' : count === 1 ? t(one) : t(many, { count }));
      const crossingWords = [
        crossing(counts.bridge, '1 bridge', '{count} bridges'),
        crossing(counts.ford, '1 ford', '{count} fords'),
        crossing(counts.ferry, '1 ferry', '{count} ferries'),
      ].filter(Boolean).join(' · ') || t('No river to cross');
      const legList = (result.legs || []).length > 1 ? `<ol class="travel-door-legs" data-travel-region-legs>${
        result.legs.map(leg => `<li data-travel-leg="${escapeHtml(leg.kind)}"><strong>${escapeHtml(t(leg.mode_label))}</strong><span>${
          escapeHtml([[leg.from, leg.to].filter(Boolean).join(' → '), displayUnit('distance-km', leg.distance_km, 1),
            hoursText(leg.travel_hours)].filter(Boolean).join(' · '))}</span></li>`).join('')}</ol>` : '';
      // A drawn line may take to the water and back many times: folded then.
      const legs = result.drawn && result.legs.length > 4 ? `<details class="travel-door-to-door"><summary data-i18n="Legs of the journey">Legs of the journey</summary>${legList}</details>` : legList;
      if (el.summary) el.summary.innerHTML = `
        <div class="travel-metrics travel-summary-metrics" data-travel-region-result>
          <article><span data-i18n="Travel time">Travel time</span><strong data-travel-hours>${escapeHtml(hoursText(result.travel_hours))}</strong><small data-travel-days>${escapeHtml(daysText(result.travel_days))}</small></article>
          <article><span data-i18n="Distance">Distance</span><strong>${escapeHtml(displayUnit('distance-km', result.distance_km, 1))}</strong><small>${escapeHtml(t('{distance} as the crow flies', { distance: displayUnit('distance-km', result.straight_km, 1) }))}</small></article>
        </div>
        <p class="travel-key-facts">${result.road_share === null || result.road_share === undefined ? '' : `${escapeHtml(t('{share}% on roads and tracks', { share: Math.round(Number(result.road_share) * 100) }))} · `}${escapeHtml(crossingWords)}</p>
        ${assumedMarkup(result)}
        ${legs}
        <p class="travel-estimate-note">${escapeHtml(say(result.i18n?.grid_note, result.grid_note || ''))}</p>`;
      showOverview(el.overview, true);
      desk?.shown();
      const kinds = (result.ground_kinds || []).map(row =>
        `<li><strong>${escapeHtml(t(row.label))}</strong><span>${escapeHtml(displayUnit('distance-km', row.distance_km, 1))} · ${Math.round(row.share * 100)}%</span></li>`).join('');
      const crossings = (result.crossings || []).map(row =>
        `<li><strong>${escapeHtml(t(row.kind === 'bridge' ? 'Bridge' : row.kind === 'ferry' ? 'Ferry' : 'Ford'))}</strong><span>${escapeHtml(t('a river {width} m wide', { width: Math.round(row.river_width_m) }))}${row.on_road ? '' : ` · ${escapeHtml(t('off the road'))}`}</span></li>`).join('');
      const elevation = result.elevation_profile;
      if (el.report) el.report.innerHTML = `
        <section id="travel-route-details" class="travel-report-section" tabindex="-1" aria-label="Route details and options" data-i18n-attrs="aria-label">
        <div class="travel-analysis">
          ${kinds ? `<article><span class="eyebrow" data-i18n="The way">The way</span><ul>${kinds}</ul></article>` : ''}
          <article><span class="eyebrow" data-i18n="River crossings">River crossings</span><ul>${crossings || `<li><strong>${escapeHtml(t('No river to cross'))}</strong></li>`}</ul></article>
        </div>
        </section>`;
      setMapFoot(elevation ? elevationPanel(elevation) : '', result);
      syncResultState();
      selectReport('travel-weather');
      el.overview?.closest?.('.travel-result-column')?.scrollTo?.({ top: 0 });
      loadRouteWeather();
    }

    /* A dated journey given a departure day: each year's leg when it is
       still under way at New Year (world/travel.py year_legs), each on that
       year's roads and borders, or why the whole way is one year's. */
    function yearLegsMarkup(result, dated) {
      if (!dated || result.scope === 'region' || !(Number(result.departure_day) >= 1)) return '';
      const legs = Array.isArray(result.year_legs) ? result.year_legs : [];
      if (legs.length > 1) {
        const rows = legs.map(leg => `<li><strong>${escapeHtml(t('Year {year}', { year: calendarYear(leg.year) }))}</strong><span>${escapeHtml(t('{days} days', { days: deviceNumber(Number(leg.travel_days)) }))} · ${escapeHtml(displayUnit('distance-km', leg.distance_km, 0))}</span></li>`).join('');
        return `<article class="travel-history-summary travel-year-legs" data-travel-year-legs><strong data-i18n="By year">By year</strong><ul>${rows}</ul>
          <p data-i18n="The journey is still under way when the year turns, so from where the party stands then it goes on by the new year’s roads and borders.">The journey is still under way when the year turns, so from where the party stands then it goes on by the new year’s roads and borders.</p></article>`;
      }
      const note = result.mode === 'ship'
        ? t('At sea there are no roads or borders, so a sailing keeps its departure year throughout.')
        : t('The journey arrives before the year turns, so it is read in year {year} throughout.', { year: calendarYear(result.year) });
      return `<p class="travel-estimate-note" data-travel-year-legs>${escapeHtml(note)}</p>`;
    }

    /* The day-by-day journal, with Roll the road above it; an itinerary's
       days are marked with their leg's colour. */
    function journalMarkup(rows) {
      const journal = Array.isArray(rows) ? rows : [];
      if (!journal.length) return '';
      const colours = state.travelResult?.legs?.map(leg => leg.colour) || [];
      const dates = state.travelResult?.campaign_dates;
      // The campaign's date for a day of the journal, the journey's own
      // count beside it ("1 Holtenatt · Day 1").
      const dayTitle = row => {
        const own = say(row.i18n?.title, row.title);
        if (!row.campaign_date) return escapeHtml(own);
        const first = say(row.i18n?.campaign_date, row.campaign_date);
        const date = row.campaign_until
          ? t('{first} to {last}', { first, last: say(row.i18n?.campaign_until, row.campaign_until) }) : first;
        return `${escapeHtml(date)} <small class="travel-journal-count">${escapeHtml(own)}</small>`;
      };
      return `
        <div id="travel-journal" class="travel-journal" tabindex="-1" aria-label="Travel journal" data-i18n-attrs="aria-label">
          <span class="eyebrow" data-i18n="Travel journal">Travel journal</span>
          ${dates ? `<p class="side-note" data-travel-campaign-dates>${escapeHtml(t('On the campaign’s calendar: sets out {departure}, arrives {arrival}.', {
            departure: say(dates.i18n?.departure, dates.departure), arrival: say(dates.i18n?.arrival, dates.arrival) }))}</p>` : ''}
          ${roadToolsMarkup()}
          <ol class="travel-journal-days">${journal.map(row => `<li class="travel-journal-day${row.rest ? ' is-rest' : ''}" data-travel-journal-day="${Number(row.day)}" ${Number.isFinite(row.lat) ? `data-travel-journal-lat="${Number(row.lat)}" data-travel-journal-lon="${Number(row.lon)}"` : ''}${Number.isInteger(row.leg) && colours[row.leg] ? ` style="--travel-leg-colour:${escapeHtml(colours[row.leg])}"` : ''}>
            <strong id="travel-journal-day-${Number(row.day)}">${dayTitle(row)}</strong><span>${escapeHtml(say(row.i18n?.text, row.text))}</span>
            <div class="travel-road-slot" data-travel-road-slot></div></li>`).join('')}</ol>
        </div>`;
    }

    /* An itinerary's result (world/travel.py solve_itinerary): its legs in
       their colours on the map, one row each with its way of travel, days
       and rest, and the one journal across them. */
    function renderItinerary(result) {
      const el = travelElements();
      roadVersion += 1;
      state.travelRoad = null;
      state.travelResult = result;
      solvedInputs = routeInputKey();
      state.travelDisplayedAlternative = -1;
      el.title.textContent = (result.stops || []).map(stop => stop.name).join(' → ');
      el.subtitle.textContent = `${t('{count} legs', { count: result.legs.length })} · ${t(result.season_label)} · ${
        t(result.profile_label || 'Balanced')} · ${t('party of {count}', { count: Number(result.party_size || 4) })}`;
      const lines = result.legs.map(leg => travelSvgGeometry(leg.route.coordinates).map(points => {
        const value = points.map(p => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(' ');
        return `<polyline class="travel-route-shadow" points="${value}"></polyline><polyline class="travel-route-line" style="--travel-route-colour:${escapeHtml(leg.colour)}" points="${value}"></polyline>`;
      }).join('')).join('');
      const marks = (result.stops || []).map((stop, index) => {
        const leg = result.legs[Math.min(index, result.legs.length - 1)];
        const point = index === 0 ? leg.route.coordinates[0] : result.legs[index - 1].route.coordinates.at(-1);
        const at = point ? sheetFraction({ lon: point[0], lat: point[1] }) : null;
        const cls = index === 0 ? 'travel-route-start' : index === result.stops.length - 1 ? 'travel-route-end' : 'travel-route-stop';
        return at ? `<circle class="${cls}" cx="${(at.x * 1000).toFixed(2)}" cy="${(at.y * 500).toFixed(2)}" r="${index && index < result.stops.length - 1 ? 4.5 : 6}"><title>${escapeHtml(stop.name)}</title></circle>` : '';
      }).join('');
      el.overlay.innerHTML = lines + marks;
      if (picking) el.overlay.insertAdjacentHTML?.('beforeend', pickLayer());
      fitTravelRoute(result.route?.coordinates, true);
      if (el.summary) el.summary.innerHTML = `
        <div class="travel-metrics travel-summary-metrics">
          <article><span data-i18n="Estimated time">Estimated time</span><strong>${escapeHtml(t('{days} days', { days: deviceNumber(result.travel_days) }))}</strong></article>
          <article><span data-i18n="Distance">Distance</span><strong>${escapeHtml(displayUnit('distance-km', result.distance_km, 0))}</strong></article>
        </div>
        <p class="travel-key-facts">${escapeHtml(itineraryFacts(result))}</p>
        <p class="travel-estimate-note">${escapeHtml(t('Each leg is solved as its own journey and sets out the day the last rest ends. Explore departure weather for conditions along the way.'))}</p>`;
      showOverview(el.overview, true);
      desk?.shown();
      // Two columns, the leg's figures on a line under its stops: six
      // columns in the report's width broke "Leg 1" over three lines
      // (fresh-eyes walk, Delta V16).
      const legRows = result.legs.map(leg => {
        const figures = [t(leg.mode_label), displayUnit('distance-km', leg.distance_km, 0), daysText(leg.travel_days),
          ...(leg.rest_days ? [t('rest {days}', { days: leg.rest_days })] : [])];
        return `<tr>
          <td class="travel-leg-name"><span class="travel-leg-swatch" style="--travel-leg-colour:${escapeHtml(leg.colour)}"></span>${escapeHtml(t('Leg {leg}', { leg: leg.index + 1 }))}</td>
          <td><span class="travel-leg-stops">${escapeHtml(leg.start.name)} → ${escapeHtml(leg.end.name)}</span>
            <span class="travel-leg-figures">${figures.map(escapeHtml).join(' · ')}</span></td></tr>`;
      }).join('');
      if (el.report) el.report.innerHTML = `
        <section id="travel-route-details" class="travel-report-section travel-itinerary-legs" tabindex="-1" aria-label="Route details and options" data-i18n-attrs="aria-label">
          <span class="eyebrow" data-i18n="Legs of the journey">Legs of the journey</span>
          <div class="society-table"><table><caption class="sr-only" data-i18n="Legs of the journey">Legs of the journey</caption><tbody>${legRows}</tbody></table></div>
          <button type="button" class="btn btn-ghost btn-sm" data-travel-itinerary-md data-i18n="Download the itinerary (Markdown)">Download the itinerary (Markdown)</button>
        </section>
        ${journalMarkup(result.journal)}`;
      setMapFoot('');
      syncResultState();
      selectReport('travel-route-details');
      el.overview?.closest?.('.travel-result-column')?.scrollTo?.({ top: 0 });
      if (el.departure && Number(result.departure_day) >= 1) el.departure.value = String(Math.round(Number(result.departure_day) - 1));
      loadRouteWeather();
      if (state.travelRoadOn) rollRoad();
    }

    function downloadItinerary() {
      const result = state.travelResult;
      if (!result?.itinerary || !result.markdown) return;
      Helpers.saveBlob(new win.Blob([result.markdown], { type: 'text/markdown' }),
        `${Helpers.safeFilename((result.stops || []).map(stop => stop.name).join(' to ') || 'itinerary')}.md`,
        { document: doc });
    }

    function renderTravelRoute(result) {
      if (result?.scope === 'region') { renderRegionRoute(result); return; }
      const el = travelElements();
      roadVersion += 1;
      state.travelRoad = null;
      state.travelResult = result;
      solvedInputs = routeInputKey();
      state.travelDisplayedAlternative = -1;
      el.title.textContent = `${result.start.name} → ${result.end.name}`;
      el.subtitle.textContent = planetSubtitle(result);
      renderTravelRouteGeometry(result.route);

      const hazardHtml = result.hazards?.length
        ? result.hazards.map(row => `<li><strong>${escapeHtml(hazardWord(row.label))}</strong><span>${
          escapeHtml(t('{share}% of route', { share: Math.round(row.share * 100) }))}</span></li>`).join('')
        : '<li><strong data-i18n="No dominant mapped hazard">No dominant mapped hazard</strong></li>';
      const resourceHtml = result.resources_encountered?.length
        ? result.resources_encountered.map(value => `<span class="travel-chip">${escapeHtml(t(value))}</span>`).join('')
        : '<span class="travel-chip muted" data-i18n="None crossed">None crossed</span>';
      const elevation = result.elevation_profile || {};
      const current = result.current_advantage;
      const wind = result.wind_advantage;
      const nautical = result.nautical || {};
      const isShip = result.mode === 'ship';
      const supplies = result.supplies || {};
      const tolls = result.tolls || {};
      const dated = result.year !== null && result.year !== undefined;
      const markets = result.market_opportunities || [];
      const stops = result.market_stops || [];
      const marketHtml = markets.length ? markets.map(row => `
        <li><strong>${escapeHtml(sentence(t(row.goods)))}</strong><span>${escapeHtml(t(row.source))} · ${Math.round(row.route_share * 100)}%</span></li>`).join('')
        : dated ? '<li><strong data-i18n="Markets are unknown in this year">Markets are unknown in this year</strong><span data-i18n="Current market and trade records are undated.">Current market and trade records are undated.</span></li>'
          : '<li><strong data-i18n="No dominant trade good inferred">No dominant trade good inferred</strong></li>';
      const journalHtml = journalMarkup(result.journal);
      const stopHtml = stops.length ? stops.map(row =>
        `<span class="travel-chip">${escapeHtml(row.name)}${row.port ? ` · ${escapeHtml(t('port'))}` : ''}</span>`).join('')
        : dated ? '<span class="travel-chip muted" data-i18n="Dated market stops are not established">Dated market stops are not established</span>'
          : `<span class="travel-chip muted">${escapeHtml(result.drawn
            ? t('No named market lies within {distance} of your line', { distance: displayUnit('distance-km', 180, 0) })
            : t('No named market lies within {distance} of the solved path', { distance: displayUnit('distance-km', 180, 0) }))}</span>`;
      const borders = result.border_legs || tolls.border_legs || [];
      const borderHtml = borders.length ? borders.map(row =>
        `<li><strong>${escapeHtml(row.from)} → ${escapeHtml(row.to)}</strong></li>`).join('')
        : `<li><strong>${escapeHtml(dated && result.history?.politics !== 'known'
          ? t('No known frontier on this route; unrecorded borders remain unknown') : t('No mapped realm frontier'))}</strong></li>`;
      const profileWord = t(result.profile_label || 'Balanced');
      const different = row => t('{share}% different', { share: row.route_difference_pct });
      const alternativesHtml = [
        `<button type="button" class="travel-alternative active" data-tip="Show this route on the map and inspect its travel times." data-travel-choice="-1"><strong>${escapeHtml(profileWord)}</strong><span>${
          escapeHtml(t('{days} days', { days: result.travel_days }))}</span></button>`,
        ...(result.alternatives || []).map((row, index) => `<button type="button" class="travel-alternative" data-tip="Show this route on the map and inspect its travel times." data-travel-choice="${index}"><strong>${
          escapeHtml(t(row.profile_label))}</strong><span>${escapeHtml(t('{days} days', { days: row.travel_days }))} · ${escapeHtml(isShip
          ? different(row) : `${t('{share}% road', { share: Math.round(row.road_share * 100) })} · ${different(row)}`)}</span></button>`),
      ].join('');
      // Which roads and railways the route runs on (world/route_kinds.py).
      const routeKinds = (result.route_kinds || []).slice(0, 2)
        .map(row => `${t(row.label)} ${Math.round(Number(row.share || 0) * 100)}%`).join(' · ');
      const windWord = !wind ? '—' : wind.mean_alignment > .12 ? t('Following')
        : wind.mean_alignment < -.12 ? t('Opposing') : t('Mixed');
      const routeMetrics = isShip ? `
          <article><span data-i18n="Open water">Open water</span><strong>${escapeHtml(displayUnit('distance-km', nautical.open_water_distance_km || 0, 0))}</strong><small>${escapeHtml(t('{share}% beyond coastal cells', { share: Math.round(Number(nautical.open_water_share || 0) * 100) }))}</small></article>
          <article><span data-i18n="Longest sea leg">Longest sea leg</span><strong>${escapeHtml(displayUnit('distance-km', nautical.longest_open_water_leg_km || 0, 0))}</strong><small>${escapeHtml(t('{days} days outside the coastal zone', { days: deviceNumber(Number(nautical.longest_open_water_leg_days || 0)) }))}</small></article>
          <article><span data-i18n="Port interval">Port interval</span><strong>${escapeHtml(displayUnit('distance-km', nautical.longest_port_interval_km || 0, 0))}</strong></article>
          <article><span data-i18n="Current effect">Current effect</span><strong>${current ? `${current.estimated_speed_effect_pct > 0 ? '+' : ''}${current.estimated_speed_effect_pct}%` : '—'}</strong><small>${escapeHtml(current?.interpretation ? readingWords(current.interpretation) : t('No current field saved'))}</small></article>
          <article><span data-i18n="Wind direction">Wind direction</span><strong>${escapeHtml(windWord)}</strong><small>${escapeHtml(wind?.interpretation ? readingWords(wind.interpretation) : t('No wind field saved'))} · ${escapeHtml(t('not included in sailing time'))}</small></article>` : `
          <article><span data-i18n="Total ascent">Total ascent</span><strong>${escapeHtml(displayUnit('length-m', elevation.ascent_m || 0, 0))}</strong><small>${escapeHtml(t('{height} highest route point', { height: displayUnit('length-m', elevation.highest_m || 0, 0) }))}</small></article>
          <article><span>${escapeHtml(dated ? t('Known realm borders') : t('Realm borders'))}</span><strong>${result.border_crossings}</strong></article>
          <article><span data-i18n="River crossings">River crossings</span><strong>${result.river_crossings}</strong></article>
          ${result.mode === 'rail' ? `<article><span data-i18n="On the railway">On the railway</span><strong>${Math.round(Number(result.rail_share || 0) * 100)}%</strong></article>` : ''}
          <article><span>${escapeHtml(dated ? t('Recorded road') : t('Established road'))}</span><strong>${Math.round(result.road_share * 100)}%</strong>${routeKinds ? `<small>${escapeHtml(routeKinds)}</small>` : ''}</article>
          ${result.drawn ? '' : `<article><span data-i18n="Objective">Objective</span><strong>${escapeHtml(profileWord)}</strong></article>`}`;
      const profilePanel = isShip ? `
        <div class="travel-elevation-panel">
          <div><span class="eyebrow" data-i18n="Nautical exposure">Nautical exposure</span><strong>${escapeHtml(t('{calls} plausible port calls · {days} days longest interval', {
            calls: Number(nautical.port_calls?.length || 0), days: Number(nautical.longest_port_interval_days || 0) }))}</strong></div>
        </div>` : '';
      const logisticsPanel = isShip ? `
        <div class="travel-analysis travel-logistics">
          <article><span class="eyebrow" data-tip="Assumes a modest sailing vessel; an authoring estimate">${escapeHtml(t('Vessel capacity · {count} travellers', { count: Number(result.party_size || 4) }))}</span><ul>
            <li><strong data-i18n="Estimated displacement">Estimated displacement</strong><span>${escapeHtml(displayUnit('mass-tonnes', nautical.estimated_displacement_tonnes || 0, 1))}</span></li>
            <li><strong data-i18n="Working cargo">Working cargo</strong><span>${escapeHtml(displayUnit('mass-tonnes', nautical.estimated_cargo_capacity_tonnes || 0, 1))}</span></li>
            <li><strong data-i18n="Potable-water capacity">Potable-water capacity</strong><span>${escapeHtml(displayUnit('volume-l', nautical.potable_water_capacity_l || 0, 0))}</span></li>
            <li><strong data-i18n="Voyage food">Voyage food</strong><span>${escapeHtml(displayUnit('mass-kg', nautical.food_kg || 0, 0))}</span></li>
          </ul></article>
          <article><span class="eyebrow" data-i18n="Ports and sea room">Ports and sea room</span><div class="travel-chips">${nautical.port_calls?.length ? nautical.port_calls.map(row => `<span class="travel-chip">${escapeHtml(row.name)} · ${escapeHtml(displayUnit('distance-km', row.distance_along_route_km, 0))}</span>`).join('') : '<span class="travel-chip muted" data-i18n="No intermediate named port near the route">No intermediate named port near the route</span>'}</div></article>
        </div>` : `
        <div class="travel-analysis travel-logistics">
          <article><span class="eyebrow">${escapeHtml(t('Provisioning · party of {count}', { count: Number(supplies.party_size || result.party_size || 4) }))}</span><ul>
            <li><strong data-tip="Whole-route estimate; water is a reserve between resupplies" data-i18n="Food plan">Food plan</strong><span>${escapeHtml(displayUnit('mass-kg', supplies.food_kg || 0, 0))}</span></li>
            <li><strong data-i18n="Daily water">Daily water</strong><span>${escapeHtml(displayUnit('volume-l', supplies.water_l_per_day || 0, 0))}</span></li>
            <li><strong data-i18n="Water reserve">Water reserve</strong><span>${escapeHtml(displayUnit('volume-l', supplies.recommended_water_reserve_l || 0, 0))} · ${escapeHtml(t('{days} dry days', { days: Number(supplies.longest_dry_stretch_days || 0) }))}</span></li>
            ${supplies.resupply_warning ? `<li class="travel-warning"><strong data-i18n="Dry-gap demand">Dry-gap demand</strong><span>${escapeHtml(t('{volume} before resupply', { volume: displayUnit('volume-l', supplies.water_required_for_dry_stretch_l || 0, 0) }))}</span></li>` : ''}
            ${supplies.pack_animals ? `<li><strong data-i18n="Pack animals">Pack animals</strong><span>${supplies.pack_animals} · ${escapeHtml(t('{mass} fodder/day', { mass: displayUnit('mass-kg', supplies.fodder_kg_per_day, 0) }))}</span></li>` : ''}
          </ul>${supplies.resupply_warning ? `<p class="travel-warning-copy">${escapeHtml(readingWords(supplies.resupply_warning))}</p>` : ''}</article>
          <article><span class="eyebrow" data-i18n="Markets and resupply">Markets and resupply</span><ul>${marketHtml}</ul><div class="travel-chips">${stopHtml}</div></article>
        </div>`;
      const crossings = { crossings: Number(result.river_crossings || 0), borders: Number(result.border_crossings || 0),
        share: Math.round(Number(result.road_share || 0) * 100) };
      const keyFacts = isShip
        ? t('{days} days on the longest open-water leg · {calls} plausible port calls', {
          days: Number(nautical.longest_open_water_leg_days || 0), calls: Number(nautical.port_calls?.length || 0) })
        : dated ? t('{share}% recorded road · river crossings: {crossings} · known realm borders: {borders}', crossings)
          : t('{share}% established road · river crossings: {crossings} · mapped realm borders: {borders}', crossings);
      if (el.summary) el.summary.innerHTML = `
        <div class="travel-metrics travel-summary-metrics">
          <article><span data-i18n="Estimated time">Estimated time</span><strong>${escapeHtml(t('{days} days', { days: deviceNumber(result.travel_days) }))}</strong></article>
          <article><span data-i18n="Distance">Distance</span><strong>${escapeHtml(displayUnit('distance-km', result.distance_km, 0))}</strong></article>
        </div>
        <p class="travel-key-facts">${escapeHtml(keyFacts)}</p>
        ${assumedMarkup(result)}
        <p class="travel-estimate-note">${escapeHtml(result.drawn ? say(result.i18n?.grid_note, result.grid_note || '') : isShip
          ? t('Sailing time covers the water passage. Explore departure weather for conditions along this journey.')
          : t('Saved-world estimate. Explore departure weather for conditions along this journey.'))}</p>
        ${isShip && result.endpoint_access?.length ? `<p class="travel-estimate-note">${escapeHtml(t('Harbour approaches, overland from each town’s map cell to where the sea lane begins and measured between cell centres, excluded from sailing time: {places}.', {
          places: result.endpoint_access.map(row => `${row.name} ${displayUnit('distance-km', row.distance_km, 1)}${row.coast?.summary ? ` (${row.coast.summary})` : ''}`).join(' · ') }))}</p>` : ''}
        ${isShip ? doorToDoorMarkup(result.door_to_door) : ''}
        ${wayMarkup(result)}
        ${supplies.resupply_warning ? `<p class="travel-summary-warning">${escapeHtml(readingWords(supplies.resupply_warning))}</p>` : ''}
        ${dated && result.history ? `<article class="travel-history-summary" data-travel-history><strong>${escapeHtml(t('Year {year}', { year: calendarYear(result.history.year) }))} · ${escapeHtml(result.history.branch_title)} · ${escapeHtml(result.history.status)}</strong><p>${escapeHtml(result.history.note)}</p><p>${escapeHtml(result.history.physical_basis)}</p></article>` : ''}
        ${yearLegsMarkup(result, dated)}`;
      showOverview(el.overview, true);
      desk?.shown();
      if (el.report) el.report.innerHTML = `
        <section id="travel-route-details" class="travel-report-section" tabindex="-1" aria-label="Route details and options" data-i18n-attrs="aria-label">
        ${result.drawn ? '' : `<div class="travel-route-choices"><span class="eyebrow" data-i18n="Map route">Map route</span><div>${alternativesHtml}</div></div>`}
        <div class="travel-metrics">${routeMetrics}</div>
        ${profilePanel}
        <div class="travel-analysis">
          <article><span class="eyebrow" data-i18n="Journey pressures">Journey pressures</span><ul>${hazardHtml}</ul></article>
          <article><span class="eyebrow" data-i18n="Trade and extraction">Trade and extraction</span><div class="travel-chips">${resourceHtml}</div></article>
        </div>
        </section>
        <section id="travel-logistics-details" class="travel-report-section" tabindex="-1" aria-label="Supplies and trade" data-i18n-attrs="aria-label">
        ${logisticsPanel}
        ${isShip ? '' : `<div class="travel-analysis travel-logistics">
          <article><span class="eyebrow" data-i18n="Borders and toll pressure">Borders and toll pressure</span><ul>${borderHtml}</ul></article>
          ${dated ? '<article><span class="eyebrow" data-i18n="Tolls and border delay">Tolls and border delay</span><p data-i18n="Unknown in this year. Current economic records do not establish past tolls or waiting times.">Unknown in this year. Current economic records do not establish past tolls or waiting times.</p></article>' : `<article><span class="eyebrow" data-i18n="Authoring budget">Authoring budget</span><ul>
            <li><strong data-tip="An authoring budget, not a currency or a set tariff" data-i18n="Suggested toll burden">Suggested toll burden</strong><span>${escapeHtml(t('{units} trade units', { units: deviceNumber(Number(tolls.suggested_trade_units || 0)) }))} · ${escapeHtml(pressureWord(tolls.pressure || 'none'))}</span></li>
            <li><strong data-i18n="Likely border delay">Likely border delay</strong><span>${escapeHtml(t('{days} days', { days: deviceNumber(Number(tolls.estimated_delay_days || 0)) }))}</span></li>
          </ul></article>`}
        </div>`}
        </section>
        ${journalHtml}`;
      setMapFoot(isShip ? '' : elevationPanel(elevation), result);
      syncResultState();
      selectReport('travel-route-details');
      // The result column, beside the map, and the page below it, start at the top.
      el.overview?.closest?.('.travel-result-column')?.scrollTo?.({ top: 0 });
      el.overview?.closest?.('.travel-stage')?.scrollTo?.({ top: 0 });
      if (!holdView && win?.matchMedia?.('(max-width: 899px)').matches) {
        el.title?.closest?.('.page-head')?.scrollIntoView?.({ block: 'start' });
      }
      // The weather reads the day the journey set out (its slider counts from 0).
      if (el.departure && Number(result.departure_day) >= 1) el.departure.value = String(Math.round(Number(result.departure_day) - 1));
      loadRouteWeather();
      if (state.travelRoadOn) rollRoad();
    }

    async function solveTravelRoute(options = {}) {
      if (!state.activeWorldId) return;
      const el = travelElements();
      const solvedCatalogKey = catalogKey().key;
      const inputKey = routeInputKey();
      const inputs = routeInputs();
      const version = ++solveVersion;
      solving = true;
      syncResultState();
      // A suggested hamlet journey adds a route to the wild-land note.
      // Keep that note while the route loads and once it arrives.
      const wildSuggestion = options.suggested && regionCatalog()?.wild;
      if (el.note && !wildSuggestion) {
        el.note.textContent = regionCatalog() ? t('Solving across the region’s roads and ground…')
          : t('Solving across the saved world grid…');
        if (inputs.drawn) el.note.textContent = t('Reading the ground under your line…');
      }
      try {
        // The solver walks the whole saved grid, so the button keeps a clock
        // while it works and a notice holds if a long sea route runs on.
        const itinerary = inputs.stops.length > 0 && !regionCatalog();
        const { stops, ...rest } = inputs;
        // With a campaign open, the journal reads the campaign's own dates
        // (world/campaign.py date_journey): it sets out on the clock's today.
        const campaignId = !regionCatalog() && state.campaignData?.worldId === state.activeWorldId
          ? state.campaignData.active_id || '' : '';
        const single = campaignId ? { ...rest, campaign_id: campaignId } : rest;
        const world = encodeURIComponent(state.activeWorldId);
        // The result card writes its years in the world's calendar, so the
        // calendar is read (once per world) alongside the route.
        const calendarRead = Promise.resolve(globalThis.AtlasWorldCalendar?.load?.(state.activeWorldId)).catch(() => null);
        const { response, result } = await trackWork(async () => {
          const answer = itinerary
            ? await request(`/api/worlds/${world}/travel/itinerary`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                ...single,
                stops: [inputs.start_id, ...stops.map(row => row.id), inputs.end_id],
                legs: [...stops.map(row => ({ mode: row.mode, rest_days: row.rest_days })), { mode: inputs.mode }],
              }),
            })
            : await request(`/api/worlds/${world}/travel/route`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                ...single, ...(regionCatalog() ? { scope: 'region' } : {}),
                ...(options.suggested ? { suggested: true } : {}),
              }),
            });
          return { response: answer, result: await answer.json() };
        }, {
          control: el.solve, working: t('Calculating…'), region: [el.results, el.report, el.foot],
          notice: { title: t('Still calculating the journey'),
            detail: t('Long routes take a while to solve across the saved grid. The journey is still being worked out.') },
        });
        if (version !== solveVersion || catalogKey().key !== solvedCatalogKey) return;
        if (routeInputKey() !== inputKey) {
          // The author chose other places while the suggestion was drawn:
          // theirs is the journey that counts, and nothing needs saying.
          if (el.note && !options.suggested) el.note.textContent = t('Inputs changed during calculation. Calculate journey again.');
          return;
        }
        if (!response.ok) throw new Error(say(result.i18n?.error, result.error) || t('Could not solve that journey'));
        if (options.suggested && result.suggestion_unavailable) {
          if (el.note && !wildSuggestion) {
            el.note.textContent = say(state.travelCatalog?.i18n?.note, state.travelCatalog?.note) || '';
          }
          return;
        }
        await calendarRead;
        if (version !== solveVersion) return;
        // A drawn line's ends are named in the reader's language, once, for
        // everything that writes them after (the sheets, exports, campaign).
        for (const end of [result.start, result.end]) {
          if (!end?.drawn) continue;
          const name = say(end.i18n?.name, end.name);
          for (const leg of result.legs || []) {
            if (leg.from === end.name) leg.from = name;
            if (leg.to === end.name) leg.to = name;
          }
          end.name = name;
        }
        suggestion = options.suggested ? result : null;
        if (result.itinerary) renderItinerary(result);
        else renderTravelRoute(result);
        if (el.note && !wildSuggestion) {
          el.note.textContent = options.suggested === 'port'
            ? t('A first journey, from the capital to its nearest port. Choose any two places to plan your own.')
            : options.suggested ? t('A first journey, from the capital to its nearest neighbour. Choose any two places to plan your own.')
              : '';
        }
      } catch (error) {
        // A suggestion the ground will not carry is simply not drawn.
        if (options.suggested) {
          if (version === solveVersion && el.note && !wildSuggestion) {
            el.note.textContent = say(state.travelCatalog?.i18n?.note, state.travelCatalog?.note) || '';
          }
          return;
        }
        if (version === solveVersion && catalogKey().key === solvedCatalogKey && el.note) {
          el.note.textContent = error.message;
          const other = !inputs.drawn && Array.from(el.mode?.options || []).find(option => !option.disabled && option.value !== inputs.mode);
          if (other && doc.createElement) {
            const retry = doc.createElement('button');
            retry.type = 'button'; retry.className = 'btn btn-secondary btn-sm';
            retry.textContent = t('Try a different mode: {mode}', {mode: other.textContent});
            retry.addEventListener('click', () => {
              if (inputKey !== routeInputKey()) { el.mode.focus(); return; }
              el.mode.value = other.value;
              refreshTravelModes();
              solveTravelRoute();
            });
            el.note.append(' ', retry);
          }
          /* The note sits under the town tools: with stops open it was
             below the fold, and a failed journey looked like nothing
             happening (fresh-eyes walk, Delta V16). */
          el.note.scrollIntoView?.({ block: 'nearest' });
        }
      } finally {
        if (version === solveVersion) {
          solving = false;
          refreshTravelModes();
        }
      }
    }

    const handlers = {
      start: () => refreshTravelModes(),
      end: () => refreshTravelModes(),
      solve: () => solveTravelRoute(),
      saveCampaign: () => { if (syncResultState()) context.saveToCampaign(); },
      results: event => {
        const report = event.target.closest('[data-travel-report]');
        if (report) {
          selectReport(report.dataset.travelReport);
          const target = doc.getElementById(report.dataset.travelReport);
          target?.scrollIntoView?.({ block: 'start' });
          target?.focus?.({ preventScroll: true });
          return;
        }
        if (event.target.closest('[data-travel-write-scene]')) {
          if (!syncResultState()) return;
          const result = state.travelResult;
          if (result?.scope === 'region') { writeRegionScene(result); return; }
          if (result?.end) {
            const { start, end, line } = sceneEnds(result);
            context.writeScene?.({id:end.id, gazetteerId:`cities:${end.id}`, name:end.name},
                                 {from:start.id, mode:result.mode, profile:result.profile,
                                  party_size:result.party_size, season:result.season,
                                  year:result.year, history_branch:result.history_branch || 'canon', ...line});
          }
          return;
        }
        if (event.target.closest('[data-travel-journal-csv]')) { if (syncResultState()) downloadJourney('csv'); return; }
        if (event.target.closest('[data-travel-journal-gpx]')) { if (syncResultState()) downloadJourney('gpx'); return; }
        const reroll = event.target.closest('[data-travel-road-reroll]');
        if (reroll) { rollRoad({ day: Number(reroll.dataset.travelRoadReroll) }); return; }
        if (event.target.closest('[data-travel-road-md]')) { downloadRoad(); return; }
        if (event.target.closest('[data-travel-itinerary-md], #travel-export-itinerary')) { if (syncResultState()) downloadItinerary(); return; }
        const button = event.target.closest('[data-travel-choice]');
        if (button && !solving) showTravelRouteChoice(Number(button.dataset.travelChoice));
      },
      reportChange: event => {
        if (event.target?.matches?.('[data-travel-roll-road]')) chooseRoad(event.target.checked);
        else if (event.target?.matches?.('[data-travel-road-seed]')) rollRoad({ newSeed: true });
      },
      departure: () => scheduleRouteWeather(),
      weatherSeed: () => loadRouteWeather(),
      weatherRandomize: () => randomizeRouteWeather(),
      weatherSweep: event => {
        const target = event.target?.closest?.('[data-travel-departure]');
        if (target) chooseDeparture(target.getAttribute('data-travel-departure'));
      },
      addStop: () => addStop(),
      stops: event => {
        const remove = event.target?.closest?.('[data-travel-stop-remove]');
        if (remove && event.type === 'click') {
          const row = remove.closest('[data-travel-stop]');
          // The focus goes to the next stop's Remove, else the one before, else Add.
          const after = row?.nextElementSibling || row?.previousElementSibling;
          row?.remove();
          const el = travelElements();
          if (el.addStop) el.addStop.disabled = false;
          (after?.querySelector?.('[data-travel-stop-remove]') || el.addStop)?.focus?.();
        }
        refreshTravelModes();
      },
      swap: () => {
        const el = travelElements();
        const start = el.start.value;
        el.start.value = el.end.value;
        el.end.value = start;
        refreshTravelModes();
      },
      scopeRegion: () => chooseScope('region'),
      scopePlanet: () => chooseScope('planet'),
      faceFront: () => chooseFace('front'),
      faceBack: () => chooseFace('back'),
      pickStart: () => setPicking(picking === 'start' ? null : 'start'),
      pickEnd: () => setPicking(picking === 'end' ? null : 'end'),
      assumptions: () => { syncAssumptions(); syncResultState(); },
      // An era renamed in the Chronicle rewrites the assumptions' year.
      calendar: () => syncAssumptions(),
      mode: () => { syncRimSpeed(); syncResultState(); },
      history: () => {
        // A repeated change event for the same year must not discard a route
        // being solved against the catalog that is already loaded or loading.
        const key = catalogKey().key;
        if (state.travelCatalog?.includeKey === key || catalogLoad?.key === key) return;
        clearTravelResult();
        const el = travelElements();
        if (el.overlay) el.overlay.innerHTML = '';
        resetRouteWeather();
        if (el.saveCampaign) el.saveCampaign.disabled = true;
        loadTravelLab();
      },
      wayFind: () => chooseWay('find'),
      wayDraw: () => {
        chooseWay('draw');
        // On a narrow window the setup stands over the map to draw on.
        travelElements().drawTools?.scrollIntoView?.({ block: 'nearest' });
      },
      drawUndo: () => draw.undo(),
      drawClear: () => draw.clear(),
      drawFinish: () => { if (draw.drawing()) draw.finish(); else { draw.begin(); syncWay(); } },
      drawKey,
      key: event => {
        if (event.key !== 'Escape' || !picking) return;
        event.preventDefault?.();
        const which = picking;
        setPicking(null);
        const el = travelElements();
        if (el.note) el.note.textContent = t('Picking cancelled.');
        (which === 'start' ? el.pickStart : el.pickEnd)?.focus?.();
      },
    };

    /* The journey desk (travel.css): the route map is the page and the
       result a column beside it, as Settlement Studio reviews a plan.
       Between 900 and 1520 px there is room for one column beside the
       map, so a journey shown folds the journey setup to its rail -- not
       remembered: the author's own fold is the one kept -- and opening the
       setup from the map's bar puts the result away until the next journey
       is calculated. The map keeps the window it shows as the desk changes
       size. */
    let desk = null;
    function setupDesk() {
      const layout = doc.querySelector?.('#tab-travel .travel-layout');
      const overview = doc.getElementById('travel-overview');
      const setup = doc.getElementById('travel-setup');
      const setupToggle = doc.getElementById('travel-setup-toggle');
      const edit = doc.getElementById('travel-edit-route');
      const resultToggle = doc.getElementById('travel-result-toggle');
      const resultClose = doc.getElementById('travel-result-close');
      const canvas = doc.getElementById('travel-map-canvas');
      if (!layout || !overview || !win?.matchMedia || !win.MutationObserver) return null;
      const narrow = win.matchMedia('(min-width: 900px) and (max-width: 1520px)');
      const setupOpen = () => !setup?.classList.contains('is-panel-collapsed');
      const openSetup = open => win.atlasLayout?.setCollapsedPanel?.(
        'travel-setup', !open, { persist: false });
      let resultOpen = true;
      const sync = () => {
        layout.classList.toggle('is-result-closed', !resultOpen);
        setupToggle?.setAttribute('aria-expanded', String(setupOpen()));
        if (setupToggle && setupToggle.dataset) {
          const key = !setupOpen() && state.travelResult ? 'Back to setup' : 'Journey setup';
          setupToggle.dataset.i18n = key;
          setupToggle.textContent = t(key);
        }
        resultToggle?.setAttribute('aria-expanded', String(resultOpen));
      };
      const onSetup = () => {
        const open = !setupOpen();
        openSetup(open);
        if (open && narrow.matches) resultOpen = false;
        sync();
      };
      const onEdit = () => {
        if (!setupOpen()) onSetup();
        const start = drawsWay() ? travelElements().wayDraw : travelElements().start;
        start?.scrollIntoView?.({block: 'nearest'});
        start?.focus?.({preventScroll: true});
      };
      const onResult = () => {
        resultOpen = !resultOpen;
        if (resultOpen && narrow.matches) openSetup(false);
        sync();
      };
      const onClose = () => {
        resultOpen = false;
        sync();
        resultToggle?.focus?.();
      };
      // Each journey shown opens its result beside the map; there being room
      // for one column, the setup folds to its rail until it is asked for.
      const shownJourney = () => {
        // A drawn line is worked out again at every change to it: the first
        // time opens the result, and after that the author's own layout holds.
        const again = holdView && drawnShown;
        drawnShown = holdView;
        if (again) return;
        resultOpen = true;
        if (narrow.matches && setupOpen()) openSetup(false);
        sync();
      };
      edit?.addEventListener('click', onEdit);
      setupToggle?.addEventListener('click', onSetup);
      resultToggle?.addEventListener('click', onResult);
      resultClose?.addEventListener('click', onClose);
      // The setup's own chevron folds it too.
      const folded = setup ? new win.MutationObserver(sync) : null;
      folded?.observe(setup, { attributes: true, attributeFilter: ['class'] });
      let width = canvas?.getBoundingClientRect?.().width || 0;
      const resized = canvas && win.ResizeObserver ? new win.ResizeObserver(() => {
        const next = canvas.getBoundingClientRect().width;
        if (pendingFit && next && canvas.getBoundingClientRect().height) {
          fitTravelRoute(pendingFit, false);
        } else if (width && next && Math.abs(next - width) > 0.5) {
          const ratio = next / width;
          view.x *= ratio;
          view.y *= ratio;
          clampTravelView();
          applyTravelView(false);
        } else if (next) {
          // Shown for the first time, or back from hidden: its tiles.
          scheduleTravelTiles();
        }
        width = next;
      }) : null;
      resized?.observe(canvas);
      // The bar's height, so the drawing under it ends at the desk's foot
      // however its controls wrap (travel.css --travel-bar-h).
      const bar = doc.querySelector?.('#travel-map > .map-view-controls');
      const barSized = bar && win.ResizeObserver ? new win.ResizeObserver(() => {
        const barHeight = Math.ceil(bar.getBoundingClientRect().height);
        layout.style.setProperty('--travel-bar-h', `${barHeight}px`);
        // In a low window with a bar of several rows the map comes before
        // the elevation profile, or there is none left to draw on.
        const rem = parseFloat(win.getComputedStyle?.(doc.documentElement).fontSize) || 16;
        const room = layout.querySelector?.('.travel-desk')?.clientHeight || 0;
        layout.classList.toggle('is-map-tight', room > 0 && room - barHeight - 9 * rem < 150);
      }) : null;
      [bar, layout.querySelector?.('.travel-desk')].forEach(part => { if (part) barSized?.observe(part); });
      sync();
      return {
        shown: shownJourney,
        measure(next) { width = next; },
        dispose() {
          edit?.removeEventListener('click', onEdit);
          setupToggle?.removeEventListener('click', onSetup);
          resultToggle?.removeEventListener('click', onResult);
          resultClose?.removeEventListener('click', onClose);
          folded?.disconnect();
          resized?.disconnect();
          barSized?.disconnect();
          layout.classList.remove('is-result-closed');
        },
      };
    }

    function init() {
      if (initialized) return controller;
      const el = travelElements();
      desk = setupDesk();
      el.start?.addEventListener('change', handlers.start);
      el.end?.addEventListener('change', handlers.end);
      el.mode?.addEventListener('change', handlers.mode);
      el.solve?.addEventListener('click', handlers.solve);
      el.saveCampaign?.addEventListener('click', handlers.saveCampaign);
      el.results?.addEventListener('click', handlers.results);
      el.results?.addEventListener('keydown', reportKeys);
      el.report?.addEventListener('click', handlers.results);
      el.report?.addEventListener('change', handlers.reportChange);
      el.swap?.addEventListener('click', handlers.swap);
      el.addStop?.addEventListener('click', handlers.addStop);
      el.stops?.addEventListener('click', handlers.stops);
      el.stops?.addEventListener('change', handlers.stops);
      el.pickStart?.addEventListener('click', handlers.pickStart);
      el.pickEnd?.addEventListener('click', handlers.pickEnd);
      el.season?.addEventListener('change', handlers.assumptions);
      el.profile?.addEventListener('change', handlers.assumptions);
      el.partySize?.addEventListener('input', handlers.assumptions);
      el.rimSpeed?.addEventListener('input', handlers.assumptions);
      el.year?.addEventListener('change', handlers.history);
      el.setOut?.addEventListener('input', handlers.assumptions);
      el.historyBranch?.addEventListener('change', handlers.history);
      doc.addEventListener?.('keydown', handlers.key);
      globalThis.addEventListener?.('cartovox:world-calendar-changed', handlers.calendar);
      el.map?.addEventListener('wheel', viewHandlers.wheel, { passive: false });
      el.stage?.addEventListener('pointerdown', viewHandlers.pointerDown);
      el.stage?.addEventListener('pointermove', viewHandlers.pointerMove);
      el.stage?.addEventListener('pointerup', viewHandlers.pointerUp);
      el.stage?.addEventListener('pointercancel', viewHandlers.pointerUp);
      el.zoomIn?.addEventListener('click', viewHandlers.zoomIn);
      el.zoomOut?.addEventListener('click', viewHandlers.zoomOut);
      el.zoomFit?.addEventListener('click', viewHandlers.fit);
      el.mapView?.addEventListener('change', viewHandlers.mapView);
      el.departure?.addEventListener('input', handlers.departure);
      el.weatherSeed?.addEventListener('change', handlers.weatherSeed);
      el.weatherRandomize?.addEventListener('click', handlers.weatherRandomize);
      el.weatherSweep?.addEventListener('click', handlers.weatherSweep);
      el.scopeRegion?.addEventListener('click', handlers.scopeRegion);
      el.scopePlanet?.addEventListener('click', handlers.scopePlanet);
      el.wayFind?.addEventListener('click', handlers.wayFind);
      el.wayDraw?.addEventListener('click', handlers.wayDraw);
      el.faceFront?.addEventListener('click', handlers.faceFront);
      el.faceBack?.addEventListener('click', handlers.faceBack);
      el.drawUndo?.addEventListener('click', handlers.drawUndo);
      el.drawClear?.addEventListener('click', handlers.drawClear);
      el.drawFinish?.addEventListener('click', handlers.drawFinish);
      el.stage?.addEventListener('pointerleave', viewHandlers.pointerLeave);
      doc.addEventListener?.('keydown', handlers.drawKey);
      initialized = true;
      return controller;
    }

    function dispose() {
      if (!initialized) return;
      const el = travelElements();
      el.start?.removeEventListener('change', handlers.start);
      el.end?.removeEventListener('change', handlers.end);
      el.mode?.removeEventListener('change', handlers.mode);
      el.solve?.removeEventListener('click', handlers.solve);
      el.saveCampaign?.removeEventListener('click', handlers.saveCampaign);
      el.results?.removeEventListener('click', handlers.results);
      el.results?.removeEventListener('keydown', reportKeys);
      el.report?.removeEventListener('click', handlers.results);
      el.report?.removeEventListener('change', handlers.reportChange);
      el.swap?.removeEventListener('click', handlers.swap);
      el.addStop?.removeEventListener('click', handlers.addStop);
      el.stops?.removeEventListener('click', handlers.stops);
      el.stops?.removeEventListener('change', handlers.stops);
      el.pickStart?.removeEventListener('click', handlers.pickStart);
      el.pickEnd?.removeEventListener('click', handlers.pickEnd);
      el.season?.removeEventListener('change', handlers.assumptions);
      el.profile?.removeEventListener('change', handlers.assumptions);
      el.partySize?.removeEventListener('input', handlers.assumptions);
      el.rimSpeed?.removeEventListener('input', handlers.assumptions);
      el.year?.removeEventListener('change', handlers.history);
      el.setOut?.removeEventListener('input', handlers.assumptions);
      el.historyBranch?.removeEventListener('change', handlers.history);
      doc.removeEventListener?.('keydown', handlers.key);
      globalThis.removeEventListener?.('cartovox:world-calendar-changed', handlers.calendar);
      setPicking(null);
      el.map?.removeEventListener('wheel', viewHandlers.wheel);
      el.stage?.removeEventListener('pointerdown', viewHandlers.pointerDown);
      el.stage?.removeEventListener('pointermove', viewHandlers.pointerMove);
      el.stage?.removeEventListener('pointerup', viewHandlers.pointerUp);
      el.stage?.removeEventListener('pointercancel', viewHandlers.pointerUp);
      el.zoomIn?.removeEventListener('click', viewHandlers.zoomIn);
      el.zoomOut?.removeEventListener('click', viewHandlers.zoomOut);
      el.zoomFit?.removeEventListener('click', viewHandlers.fit);
      el.mapView?.removeEventListener('change', viewHandlers.mapView);
      el.departure?.removeEventListener('input', handlers.departure);
      el.weatherSeed?.removeEventListener('change', handlers.weatherSeed);
      el.weatherRandomize?.removeEventListener('click', handlers.weatherRandomize);
      el.weatherSweep?.removeEventListener('click', handlers.weatherSweep);
      el.scopeRegion?.removeEventListener('click', handlers.scopeRegion);
      el.scopePlanet?.removeEventListener('click', handlers.scopePlanet);
      el.wayFind?.removeEventListener('click', handlers.wayFind);
      el.wayDraw?.removeEventListener('click', handlers.wayDraw);
      el.faceFront?.removeEventListener('click', handlers.faceFront);
      el.faceBack?.removeEventListener('click', handlers.faceBack);
      el.drawUndo?.removeEventListener('click', handlers.drawUndo);
      el.drawClear?.removeEventListener('click', handlers.drawClear);
      el.drawFinish?.removeEventListener('click', handlers.drawFinish);
      el.stage?.removeEventListener('pointerleave', viewHandlers.pointerLeave);
      doc.removeEventListener?.('keydown', handlers.drawKey);
      desk?.dispose();
      desk = null;
      initialized = false;
    }

    const controller = Object.freeze({
      init,
      render: renderTravelRoute,
      dispose,
      elements: travelElements,
      reset: resetTravelLab,
      placeOption,
      refreshModes: refreshTravelModes,
      load: loadTravelLab,
      svgGeometry: travelSvgGeometry,
      renderGeometry: renderTravelRouteGeometry,
      fitRoute: fitTravelRoute,
      setMapView: applyTravelMapView,
      mapViews: TRAVEL_MAP_VIEWS,
      elevationChart: travelElevationChart,
      showRouteChoice: showTravelRouteChoice,
      showJourney: showTravelJourney,
      journeyBookmark, resumeJourney,
      acceptJourney(result) {
        if (suggestion && suggestion === result) {
          suggestion = null;
          syncResultState();
        }
      },
      planJourney,
      setPicking,
      pickAt,
      picking: () => picking,
      chooseWay,
      way: () => way,
      drawnPoints: () => draw.points(),
      assumedLines,
      solve: solveTravelRoute,
      rollRoad,
      addStop,
      routeStops,
      loadWeather: loadRouteWeather,
      renderWeather: renderRouteWeather,
      chooseDeparture,
      randomizeWeather: randomizeRouteWeather,
      sweepChart,
      weatherBody,
      scope: travelScope,
      chooseScope,
    });
    return controller;
  }

  return { create, journeyCsv, journeyGpx, suggestedEndpoints };
}));
