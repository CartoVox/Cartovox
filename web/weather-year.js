/* CartoVox weather year: a radar loop for a planet, read from the saved
   climate. Frames come from the server as painted half-resolution PNGs; wind
   and current particles ride thinned vector fields drawn here. */
(function attachAtlasWeatherYear(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWeatherYear = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function weatherYearModule() {
    'use strict';
    const Units = typeof module !== 'undefined' && module.exports
      ? require('./units.js') : globalThis.AtlasUnits;
    const measure = (kind, value, digits, options = {}) => Units.format(kind, value, { digits, ...options });
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
    const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
    // The panel's words in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    // A sentence the server wrote, from the message it sent beside its
    // English (world/ui_text.py); that English without one.
    const say = (message, english) => globalThis.AtlasInterfaceLanguage?.say?.(message, english)
      ?? String(english ?? '');

    /* Fixed English values the server sends, said through literal messages
       so tools/update_interface_languages.py can check each one; a value not
       listed stays as it came. Continent and region maps say theirs with
       these too (continent-weather.js). */
    function known(words, value) {
      return Object.hasOwn(words, value) ? words[value] : String(value ?? '');
    }
    const stormCategoryWord = value => known({
      'tropical storm': t('tropical storm'), 'category 1': t('category 1'), 'category 2': t('category 2'),
      'category 3': t('category 3'), 'category 4': t('category 4'), 'category 5': t('category 5'),
      gale: t('gale'),
    }, value);
    const compassWord = value => known({
      N: t('N'), NE: t('NE'), E: t('E'), SE: t('SE'), S: t('S'), SW: t('SW'), W: t('W'), NW: t('NW'),
    }, value);
    // The climate's solved seasons (world/climate.py), as the date line names them.
    const solvedSeasonWord = value => known({
      midwinter: t('midwinter'), spring: t('spring'), midsummer: t('midsummer'), autumn: t('autumn'),
    }, value);
    const LIGHT_SEASONS = Object.freeze({ spring: 'lengthening days', summer: 'light season', autumn: 'shortening days', winter: 'dark season' });
    const southernSeasonWord = (value, byLight) => byLight ? known({
      spring: t('southern lengthening days'), summer: t('southern light season'),
      autumn: t('southern shortening days'), winter: t('southern dark season'),
    }, value) : known({
      spring: t('southern spring'), summer: t('southern summer'),
      autumn: t('southern autumn'), winter: t('southern winter'),
    }, value);

    const CANVAS_WIDTH = 720;
    const CANVAS_HEIGHT = 360;

    /* Particle recipes. Speed is in grid cells per animation tick at the
       field's reference speed, so a gale and a strong current both read as
       "fast" on their own scale. */
    const PARTICLES = Object.freeze({
      cloud: Object.freeze({count:240,maxAge:100,speed:.22,width:1,colour:'rgba(240,245,255,.6)',fade:.2,seaOnly:false}),
      ice_drift: Object.freeze({count:400,maxAge:100,speed:.2,width:2,colour:'rgba(190,235,255,.9)',fade:.12,seaOnly:true}),
      wind: Object.freeze({
        count: 1800, maxAge: 70, speed: 0.32, width: 1.1,
        colour: 'rgba(255, 255, 255, 0.82)', fade: 0.10, seaOnly: false,
      }),
      current: Object.freeze({
        count: 1100, maxAge: 110, speed: 0.22, width: 1.4,
        colour: 'rgba(120, 232, 255, 0.9)', fade: 0.07, seaOnly: true,
      }),
    });

    /* The moon as the sky shows it, in plain words: "first quarter" read
       as the year's first quarter on a date line. */
    function moonPhaseName(phase) {
      if (phase === null || phase === undefined || Number.isNaN(Number(phase))) return '';
      const value = ((Number(phase) % 1) + 1) % 1;
      if (value < 0.04 || value > 0.96) return t('new moon');
      if (value < 0.21) return t('thin moon, growing');
      if (value < 0.29) return t('half moon, growing');
      if (value < 0.46) return t('moon nearly full');
      if (value < 0.54) return t('full moon');
      if (value < 0.71) return t('moon just past full');
      if (value < 0.79) return t('half moon, shrinking');
      return t('thin moon, shrinking');
    }

    /* Bilinear sample of a rows x cols field at fractional grid coordinates.
       Longitude wraps; latitude clamps. Row 0 is the north edge. */
    function sampleField(field, rows, cols, x, y) {
      const fx = ((x % cols) + cols) % cols;
      const fy = Math.min(Math.max(y, 0), rows - 1);
      const x0 = Math.floor(fx);
      const y0 = Math.floor(fy);
      const x1 = (x0 + 1) % cols;
      const y1 = Math.min(y0 + 1, rows - 1);
      const tx = fx - x0;
      const ty = fy - y0;
      const top = field[y0][x0] * (1 - tx) + field[y0][x1] * tx;
      const bottom = field[y1][x0] * (1 - tx) + field[y1][x1] * tx;
      return top * (1 - ty) + bottom * ty;
    }

    function gridToLatLon(x, y, rows, cols) {
      const lon = (x / cols) * 360 - 180;
      const lat = 90 - (y / rows) * 180;
      return { lat, lon };
    }

    function compassFrom(u, v) {
      // Direction the air or water moves toward, as a compass point.
      const angle = (Math.atan2(u, v) * 180) / Math.PI; // 0 = north, 90 = east
      const points = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
      return points[Math.round((((angle % 360) + 360) % 360) / 45) % 8];
    }

    function legendGradient(stops) {
      return `linear-gradient(90deg, ${(stops || []).join(', ')})`;
    }

    function nextStep(step, steps) {
      if (!steps) return 0;
      return (Number(step) + 1) % Number(steps);
    }

    /* Storm colours by category: tropical storm through category five, and
       the pale blue of a winter front. */
    const STORM_COLOURS = Object.freeze({
      'tropical storm': '#9ad0ff',
      'category 1': '#ffe066',
      'category 2': '#ffb347',
      'category 3': '#ff7f11',
      'category 4': '#ff3d3d',
      'category 5': '#e0409a',
      gale: 'rgba(190, 225, 255, 0.85)',
    });

    /* Heatwaves and cold snaps: a warm and a cold ring; plankton blooms a
       green one, a bloom with a toxic risk a rust one. */
    const SPELL_COLOURS = Object.freeze({
      heatwave: '#ff7b39', cold_snap: '#8fe3ff', bloom: '#7fd65b', toxic_bloom: '#d9643a',
    });
    /* An iceberg's drift (world/sea_ice.py). */
    const ICEBERG_COLOUR = '#e8f7ff';

    /* The extremes layers and which of the pointer's readings they show. */
    const EXTREME_READINGS = Object.freeze({
      heatwave_days: 'heat', heatwave_peak: 'heat', gust_1yr: 'gust', gust_10yr: 'gust',
    });

    /* This step's heatwaves and cold snaps, from the year's extremes. */
    function activeSpells(extremes, step) {
      return (extremes?.events || []).filter(event => (event.steps || []).includes(step));
    }

    /* The polar vortex line of one step: each hemisphere with a winter
       vortex, its strength and state. A disc has a hub vortex; a flat
       sheet has a winter vortex. Neither has a pole. */
    function vortexLine(row, shape = 'globe') {
      if (!row) return '';
      const state = value => known({
        strong: t('strong'), weak: t('weak'), reversed: t('reversed'), none: t('none'),
      }, value);
      if (shape === 'disc' || shape === 'flat') {
        const parts = ['north', 'south']
          .filter(key => row[key] && row[key].state !== 'none')
          .map(key => t('{strength} m/s, {state}', {
            strength: row[key].strength_ms, state: state(row[key].state) }));
        if (!parts.length) return '';
        return shape === 'disc'
          ? t('Hub vortex: {parts}', { parts: parts.join(' · ') })
          : t('Winter vortex: {parts}', { parts: parts.join(' · ') });
      }
      const parts = [['north', t('north')], ['south', t('south')]]
        .filter(([key]) => row[key] && row[key].state !== 'none')
        .map(([key, word]) => t('{hemisphere} {strength} m/s, {state}', {
          hemisphere: word, strength: row[key].strength_ms, state: state(row[key].state) }));
      return parts.length ? t('Polar vortex: {parts}', { parts: parts.join(' · ') }) : '';
    }

    function stormColour(event) {
      return STORM_COLOURS[event?.category] || STORM_COLOURS['tropical storm'];
    }

    /* How many days of a storm have passed by the end of a scrubber window.
       Returns null when the storm is not alive in that window. */
    function elapsedInWindow(event, windowStart, windowEnd, yearDays) {
      const days = Number(event.days) || (event.track || []).length;
      if (!days || !yearDays) return null;
      const window = ((windowEnd - windowStart) % yearDays + yearDays) % yearDays || yearDays;
      const offset = ((event.start_day - windowStart) % yearDays + yearDays) % yearDays;
      const alive = offset < window || offset + days > yearDays;
      if (!alive) return null;
      const elapsed = ((windowEnd - event.start_day) % yearDays + yearDays) % yearDays;
      return Math.min(days, elapsed);
    }

    function activeEvents(events, step, dates, yearDays) {
      const count = (dates || []).length;
      if (!count) return [];
      const start = dates[step]?.day_of_year;
      const end = dates[(step + 1) % count]?.day_of_year;
      return (events || []).filter(event =>
        elapsedInWindow(event, start, end, yearDays) !== null);
    }

    /* Saffir-Simpson-shaped bands on wind, metres a second, as the storms
       were sampled with (world/weather_events.py CATEGORIES). */
    const CATEGORY_WINDS = Object.freeze([
      [33, 'tropical storm'], [43, 'category 1'], [50, 'category 2'],
      [58, 'category 3'], [70, 'category 4'], [Infinity, 'category 5'],
    ]);

    function categoryForWind(wind) {
      const value = Number(wind) || 0;
      return CATEGORY_WINDS.find(([limit]) => value < limit)[1];
    }

    /* The whole year's storms at once, as a hurricane season's summary map
       draws them: every cyclone's full track, each stretch in the colour of
       its wind there, and the fronts as faint lines under them. */
    function seasonTracks(events) {
      const rows = (events || []).filter(event => (event.track || []).length);
      // Fronts first so the cyclones draw over them.
      rows.sort((a, b) => (a.kind === 'cyclone') - (b.kind === 'cyclone')
        || (Number(a.peak_wind) || 0) - (Number(b.peak_wind) || 0));
      return rows.map(event => {
        const track = event.track.map(point => ({
          lat: point.lat, lon: point.lon, wind: Number(point.wind) || 0 }));
        const peak = track.reduce((best, point) => (point.wind > best.wind ? point : best), track[0]);
        return {
          kind: event.kind, season: true, colour: stormColour(event), name: event.name || '',
          category: event.category, path: track, peak, head: null,
          landfalls: (event.landfalls || []).map(landfall => ({ lat: landfall.lat, lon: landfall.lon })),
        };
      });
    }

    /* The video a window can film a canvas into: WebM where it can
       (Chromium, Firefox), MP4 where only that is offered (Safari and the
       macOS app's WebKit), or none. Exported for tests. */
    const RECORD_TYPES = Object.freeze([
      'video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm', 'video/mp4',
    ]);
    function recordingType(Recorder) {
      if (!Recorder || typeof Recorder.isTypeSupported !== 'function') return null;
      return RECORD_TYPES.find(type => Recorder.isTypeSupported(type)) || null;
    }

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const request = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      // Forgetting a saved sheet is irreversible; without a dialog the answer
      // is "no", never a silent "yes".
      const requestConfirmation = context.requestConfirmation || (async () => false);
      const win = context.window || doc.defaultView || (typeof window !== 'undefined' ? window : null);
      const createImage = context.createImage || (() => {
        const Ctor = win?.Image || (typeof Image !== 'undefined' ? Image : null);
        return Ctor ? new Ctor() : null;
      });

      const year = {
        worldId: null,
        index: null,
        steps: 12,
        step: 0,
        hour: 0,
        layer: 'rain',
        frames: new Map(),
        vectors: new Map(),
        particles: { wind: [], current: [], ice_drift: [], cloud: [] },
        events: null,
        sheet: null,
        playing: false,
        playTimer: null,
        animation: null,
        recording: null,
        values: new Map(),
        // The cultures' calendars the dates may be written in, and the
        // chosen one's dates for this year's steps (world/calendar_designer.py).
        calendars: null,
        civil: null,
      };
      const ownedListeners = [];
      const ownedObservers = [];
      let initialized = false;
      const Animations = typeof module !== 'undefined' && module.exports
        ? require('./animation-exports.js') : globalThis.AtlasAnimationExports;
      const animation = Animations.create({document: doc, window: win, fetch: request,
        id: 'weather-animation-export', source: () => ({kind: 'weather-year', world_id: state.activeWorldId || '', layer: year.layer, ice: iceEnabled(),
          ...discSheet()?.named()})});
      const Sky = typeof module !== 'undefined' && module.exports
        ? require('./sky-observatory.js') : globalThis.AtlasSkyObservatory;
      const observatory = Sky?.create({document:doc, window:win, state, fetch:request,
        openStarPoster: context.openStarPoster,
        requestConfirmation: context.requestConfirmation, startJob: context.startJob,
        // The shared date when one was told, else this step's.
        getDay:()=>Helpers?.sharedWorldDate?.(state.activeWorldId) ?? (year.index?.dates?.[year.step]?.day_of_year || 0),
        onClose:()=>{if(isOpen())startAnimation();}});
      let loadVersion = 0;
      let eventsVersion = 0;

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      const trackWork = (task, options) => Helpers.trackWork(task, options);

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      function isOpen() {
        const panel = node('weather-year-panel');
        return Boolean(panel && !panel.classList?.contains('hidden'));
      }

      function currentWorld(version, worldId) {
        return initialized && version === loadVersion
          && state.activeWorldId === worldId;
      }

      function worldPath(suffix) {
        return `/api/worlds/${encodeURIComponent(year.worldId)}/weather-year${suffix}`;
      }

      // ---- loading -------------------------------------------------------

      function clearYear() {
        finishRecording(true);
        hideMapLayer();
        observatory?.invalidate();
        pause();
        stopAnimation();
        year.frames.clear();
        year.vectors.clear();
        year.values.clear();
        year.particles = { wind: [], current: [], ice_drift: [], cloud: [] };
        year.adrift = {};
        year.index = null;
        year.events = null;
        clearFrame();
        drawStorms();
        renderSummary();
        renderLog();
        node('weather-year-reading')?.classList.add('hidden');
        const legend = node('weather-year-legend');
        if (legend) legend.innerHTML = '';
        setControlsEnabled(false);
      }

      async function load() {
        const worldId = state.activeWorldId;
        const dateHost = node('weather-year-date');
        if (!worldId || !dateHost) return;
        const version = ++loadVersion;
        eventsVersion += 1;
        clearYear();
        const enteringWorld = year.worldId !== worldId;
        if (enteringWorld) {
          // A fresh world must not inherit the last world's weather seed.
          const seedInput = node('weather-year-seed');
          if (seedInput) seedInput.value = '';
          applySheet({ saved: false, frequency: 1, intensity: 1, variability: 0.5, steps: 12 }, true);
        }
        year.worldId = worldId;
        year.steps = Number(node('weather-year-steps')?.value || 12) || 12;
        dateHost.textContent = t('Reading the year…');
        try {
          if (enteringWorld) await loadSheet(version, worldId);
          if (!currentWorld(version, worldId)) return;
          year.steps = Number(node('weather-year-steps')?.value || 12) || 12;
          const response = await request(worldPath(`?steps=${year.steps}`));
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || t('could not read the year'));
          if (!currentWorld(version, worldId)) return;
          if (!data.available) {
            dateHost.textContent = data.note ? say(data.i18n?.note, data.note) : t('This world has no year to play.');
            setControlsEnabled(false);
            return;
          }
          year.index = data;
          sizeRadar();
          setControlsEnabled(true);
          fillLayerSelect(data.layers || []);
          fillOverlayAvailability(data.overlays || []);
          const slider = node('weather-year-step');
          if (slider) {
            slider.max = String(Math.max(0, data.steps - 1));
            if (Number(slider.value) >= data.steps) slider.value = '0';
            // The date the Sky window or the Satellite look last stood at.
            const shared = stepNearDay(Helpers?.sharedWorldDate?.(worldId));
            if (shared >= 0) slider.value = String(shared);
            year.step = Number(slider.value || 0);
          }
          const note = node('weather-year-note');
          if (note) note.textContent = say(data.i18n?.note, data.note || '');
          syncHour();
          renderLegend();
          renderDate();
          preloadFrames();
          showFrame();
          ensureVectors();
          startAnimation();
          broadcast();
          loadEvents();
          loadCalendars(version, worldId, enteringWorld);
        } catch (error) {
          if (currentWorld(version, worldId)) {
            dateHost.textContent = error.message;
          }
        }
      }

      // ---- the date in a culture's calendar -------------------------------

      /* The cultures' calendars, offered beside the world's own; a world
         without them, or one whose calendars cannot be read, offers only
         the world calendar. Each new world starts at the world calendar. */
      async function loadCalendars(version, worldId, enteringWorld) {
        const select = node('weather-year-calendar');
        if (!select) return;
        if (enteringWorld || !year.calendars) {
          year.calendars = null;
          year.civil = null;
          select.innerHTML = `<option value="">${escapeHtml(t('World calendar'))}</option>`;
          showCalendarYear();
          try {
            const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/calendars`);
            const data = await response.json();
            if (!response.ok || !currentWorld(version, worldId)) return;
            year.calendars = data.calendars || [];
          } catch (_error) {
            return;
          }
          select.innerHTML = `<option value="">${escapeHtml(t('World calendar'))}</option>`
            + year.calendars.map(row => {
              const name = say(row.i18n?.name, row.name);
              return `<option value="${escapeHtml(row.id)}">${escapeHtml(row.culture_name ? `${row.culture_name} · ${name}` : name)}</option>`;
            }).join('');
        }
        loadCivilDates();
      }

      function chosenCalendar() {
        const id = node('weather-year-calendar')?.value || '';
        return id ? (year.calendars || []).find(row => String(row.id) === id) || null : null;
      }

      // The year field shows with a culture's calendar, at its era's first year.
      function showCalendarYear() {
        const field = node('weather-year-calendar-year-field');
        const input = node('weather-year-calendar-year');
        const design = chosenCalendar();
        if (field) field.hidden = !design;
        if (input && design && !input.value) input.value = String(design.era?.start_year ?? 1);
      }

      /* This year's steps as the chosen calendar writes them, in the solar
         year nearest its chosen year: a leap year of a calendar with a leap
         month shows that month (world/calendar_designer.py solar_year_dates). */
      async function loadCivilDates() {
        const design = chosenCalendar();
        const dates = year.index?.dates || [];
        year.civil = null;
        year.civilEvents = null;
        showCalendarYear();
        if (!design || !dates.length) { renderDate(); renderLog(); return; }
        const worldId = year.worldId;
        const wanted = Number(node('weather-year-calendar-year')?.value);
        const params = new URLSearchParams({ calendar: String(design.id),
          days: dates.map(date => String(date.day_of_year)).join(',') });
        if (Number.isInteger(wanted)) params.set('year', String(wanted));
        const ticket = (year.civilTicket || 0) + 1;
        year.civilTicket = ticket;
        try {
          const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/calendars/dates?${params}`);
          const data = await response.json();
          if (ticket !== year.civilTicket || worldId !== year.worldId) return;
          if (!response.ok) throw new Error(data.error || t('could not read that calendar'));
          year.civil = data;
        } catch (error) {
          if (ticket !== year.civilTicket) return;
          year.civil = { error: error.message };
        }
        renderDate();
        loadEventDates();
      }

      /* Every storm's, spell's, berg's and bloom's first day, as the chosen
         calendar writes it in the same year as the steps, for the log. */
      function eventStarts() {
        const data = year.events;
        if (!data) return [];
        const rows = [...(data.events || []), ...(data.extremes?.events || []), ...(data.extremes?.weakenings || []),
          ...(data.ice?.icebergs || []), ...(data.blooms?.events || [])];
        return [...new Set(rows.map(row => Number(row.start_day)).filter(Number.isFinite))].slice(0, 400);
      }

      async function loadEventDates() {
        const design = chosenCalendar();
        const days = eventStarts();
        year.civilEvents = null;
        if (!design || !days.length || !year.civil?.dates) { renderLog(); return; }
        const worldId = year.worldId;
        const params = new URLSearchParams({ calendar: String(design.id), year: String(year.civil.year),
          days: days.map(String).join(',') });
        const ticket = (year.civilEventsTicket || 0) + 1;
        year.civilEventsTicket = ticket;
        try {
          const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/calendars/dates?${params}`);
          const data = await response.json();
          if (ticket !== year.civilEventsTicket || worldId !== year.worldId || !response.ok) return;
          year.civilEvents = new Map(days.map((day, index) => [day, data.dates?.[index]]));
        } catch (_error) {
          return;
        } finally {
          if (ticket === year.civilEventsTicket) renderLog();
        }
      }

      /* An event's first day: in the chosen calendar when it has one,
         else the world's own date. */
      function eventDate(event) {
        const civil = year.civilEvents?.get(Number(event.start_day));
        return civil ? say(civil.i18n?.text, civil.text) : say(event.i18n?.date, event.date);
      }

      // ---- the saved weather sheet ----------------------------------------

      function setSelect(id, value) {
        const select = node(id);
        if (!select || value === null || value === undefined) return;
        const wanted = String(value);
        const options = Array.from(select.options || []);
        const match = options.find(option => Number(option.value) === Number(wanted));
        if (match) select.value = match.value;
        else if (options.length) {
          // A saved value the menu does not offer still has to be honoured.
          select.innerHTML += `<option value="${escapeHtml(wanted)}">${escapeHtml(wanted)}</option>`;
          select.value = wanted;
        } else select.value = wanted;
      }

      /* A saved sheet sets the controls; an unsaved one leaves whatever the
         player has chosen this session alone, unless they just asked to
         forget the sheet, when the world's own defaults come back. */
      function applySheet(sheet, force = false) {
        year.sheet = sheet || null;
        if (sheet && (sheet.saved || force)) {
          const seedInput = node('weather-year-seed');
          if (seedInput) seedInput.value = sheet.saved ? String(sheet.seed) : '';
          setSelect('weather-year-frequency', sheet.frequency);
          setSelect('weather-year-intensity', sheet.intensity);
          setSelect('weather-year-variability', sheet.variability);
          setSelect('weather-year-steps', sheet.steps);
        }
        renderSheetStatus();
      }

      function renderSheetStatus(message) {
        const host = node('weather-year-sheet-status');
        if (!host) return;
        if (message) { host.textContent = message; return; }
        const sheet = year.sheet;
        host.textContent = sheet?.saved
          ? `${t('Saved sheet: seed {seed}', { seed: sheet.seed })}${sheet.label ? ` · ${sheet.label}` : ''}`
          : t('Not saved');
        const forget = node('btn-weather-year-forget');
        if (forget) forget.disabled = !sheet?.saved;
      }

      async function loadSheet(version, worldId) {
        try {
          const response = await request(worldPath('/sheet'));
          const sheet = await response.json();
          if (!response.ok) throw new Error(sheet.error || t('could not read the weather sheet'));
          if (!currentWorld(version, worldId)) return;
          applySheet(sheet);
        } catch (error) {
          if (currentWorld(version, worldId)) {
            applySheet(null);
            renderSheetStatus(error.message);
          }
        }
      }

      async function forgetSheet() {
        if (!year.worldId) return;
        const worldId = year.worldId;
        const confirmed = await requestConfirmation({
          eyebrow: t('Weather year'),
          title: t('Forget the saved weather sheet?'),
          description: t('The saved storm seed, frequency, intensity, variability and step count are removed from this world. The controls return to the world\'s own weather, and nothing else about the world changes.'),
          confirmLabel: t('Forget the sheet'),
        });
        if (!confirmed || year.worldId !== worldId) return;
        await saveSheet(true);
      }

      async function saveSheet(clear = false) {
        if (!year.worldId) return;
        const worldId = year.worldId;
        const version = loadVersion;
        const options = eventOptions();
        const body = clear ? { clear: true } : {
          seed: options.seed, frequency: options.frequency,
          intensity: options.intensity, variability: options.variability,
          steps: String(year.steps),
        };
        renderSheetStatus(clear ? t('Forgetting the sheet…') : t('Saving the sheet beside the world…'));
        try {
          const { response, sheet } = await trackWork(async () => {
            const answer = await request(worldPath('/sheet'), {
              method: 'PATCH', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(body),
            });
            return { response: answer, sheet: await answer.json() };
          }, { control: node(clear ? 'btn-weather-year-forget' : 'btn-weather-year-save'),
            notice: false });
          if (!response.ok) throw new Error(sheet.error || t('could not save the weather sheet'));
          if (!currentWorld(version, worldId)) return;
          applySheet(sheet, clear);
          if (clear) {
            year.steps = Number(node('weather-year-steps')?.value || 12) || 12;
            load();
          }
        } catch (error) {
          if (currentWorld(version, worldId)) renderSheetStatus(error.message);
        }
      }

      // ---- this year's storms ---------------------------------------------

      function eventOptions() {
        const seed = node('weather-year-seed')?.value ?? '';
        return {
          seed: seed === '' ? '' : String(Math.max(0, Math.floor(Number(seed) || 0))),
          frequency: node('weather-year-frequency')?.value || '1',
          intensity: node('weather-year-intensity')?.value || '1',
          variability: node('weather-year-variability')?.value ?? '0.5',
        };
      }

      async function loadEvents() {
        const summary = node('weather-year-summary');
        if (!year.index || !summary) return;
        const worldId = year.worldId;
        const version = ++eventsVersion;
        const options = eventOptions();
        summary.textContent = t('Drawing this year’s storms…');
        try {
          const query = new URLSearchParams({ steps: String(year.steps), ...options });
          if (year.index.source_revision) query.set('revision', year.index.source_revision);
          const response = await request(worldPath(`/events?${query.toString()}`));
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || t('could not draw the storms'));
          if (!initialized || version !== eventsVersion || state.activeWorldId !== worldId) return;
          year.events = data.available ? onThisDisc(data) : null;
          const seedInput = node('weather-year-seed');
          if (seedInput && data.available && seedInput.value === '') {
            seedInput.value = String(data.seed);
          }
          const note = node('weather-year-note');
          if (note && data.note) note.textContent = say(data.i18n?.note, data.note);
        } catch (error) {
          if (initialized && version === eventsVersion) {
            year.events = null;
            summary.textContent = error.message;
          }
        }
        // Drawing sits outside the fetch guard: a painting fault must not
        // read as "could not draw the storms" and throw the data away.
        if (initialized && version === eventsVersion) {
          renderSummary();
          renderLog();
          drawStorms();
          // The new events' first days in the chosen calendar, if one is chosen.
          if (year.civil?.dates) loadEventDates();
        }
      }

      /* A disc's year is its hidden globe's, storms and all: what passes only
         over the ground past the rim never happens there, and is neither
         drawn, listed nor counted. */
      function onFace(events, disc) {
        if (!disc) return events || [];
        const sheet = discSheet();
        const seen = point => Boolean(sheet.toFraction(disc, Number(point?.lat), Number(point?.lon)));
        return (events || []).filter(event => (event.track?.length ? event.track.some(seen) : seen(event)))
          .map(event => (event.landfalls ? { ...event, landfalls: event.landfalls.filter(seen) } : event));
      }

      function stormCounts(storms) {
        const cyclones = storms.filter(event => event.kind === 'cyclone');
        return {
          cyclones: cyclones.length, frontal: storms.length - cyclones.length,
          landfalls: storms.reduce((sum, event) => sum + (event.landfalls || []).length, 0),
          strongest: cyclones.reduce((best, event) => (!best || event.peak_wind > best.peak_wind ? event : best), null),
        };
      }

      function onThisDisc(data) {
        const disc = openDisc();
        if (!disc) return data;
        const faces = disc.faces === 'two' ? ['front', 'back'].map(face => discSheet().facing(disc, face)) : [disc];
        const kept = rows => {
          const held = new Map();
          faces.forEach(face => onFace(rows, face).forEach(event => {
            const before = held.get(event.id);
            held.set(event.id, before?.landfalls ? { ...event, landfalls: [...before.landfalls, ...event.landfalls] } : event);
          }));
          return (rows || []).filter(event => held.has(event.id)).map(event => held.get(event.id));
        };
        const events = kept(data.events);
        const out = { ...data, events, summary: { ...data.summary, ...stormCounts(events) } };
        if (data.extremes) {
          const spells = kept(data.extremes.events);
          const heat = spells.filter(event => event.kind === 'heatwave');
          const cold = spells.filter(event => event.kind === 'cold_snap');
          out.extremes = { ...data.extremes, events: spells, summary: data.extremes.summary && {
            ...data.extremes.summary, heatwaves: heat.length, cold_snaps: cold.length,
            hottest: heat.reduce((best, event) => (!best || event.peak_c > best.peak_c ? event : best), null),
            coldest: cold.reduce((best, event) => (!best || event.low_c < best.low_c ? event : best), null) } };
        }
        if (data.ice) {
          const icebergs = kept(data.ice.icebergs);
          // The sea ice of the globe's halves is not a disc's.
          out.ice = { ...data.ice, icebergs, extent: null, summary: { ...data.ice.summary, icebergs: icebergs.length } };
        }
        if (data.blooms) {
          const blooms = kept(data.blooms.events);
          out.blooms = { ...data.blooms, events: blooms, summary: { ...data.blooms.summary,
            blooms: blooms.length, toxic: blooms.filter(event => event.toxic).length } };
        }
        return out;
      }

      function randomize() {
        const seedInput = node('weather-year-seed');
        if (seedInput) seedInput.value = String(Math.floor(Math.random() * 2147483647));
        loadEvents();
      }

      function stormsShown() {
        return Boolean(node('weather-year-storms-toggle')?.checked);
      }

      function stepWindow(step) {
        const dates = year.index?.dates || [];
        const count = dates.length;
        if (!count) return null;
        return {
          start: dates[step]?.day_of_year,
          end: dates[(step + 1) % count]?.day_of_year,
          yearDays: Number(year.index?.calendar?.year_days) || 0,
        };
      }

      function currentEvents() {
        if (!year.events || !year.index) return [];
        return activeEvents(year.events.events, year.step, year.index.dates,
          Number(year.index.calendar?.year_days) || 0);
      }

      const discSheet = () => (win?.AtlasContinentMaps || globalThis.AtlasContinentMaps)?.discSheet;

      /* The disc the open world is, its face as the map shows it, or null.
         A disc's year is drawn on its own round face: the globe it is cut
         from is never a picture of it. */
      function openDisc() {
        const world = state.activeWorldData;
        const found = world && world.id === state.activeWorldId ? discSheet()?.of?.(world) : null;
        return found ? found.disc : null;
      }

      /* A canvas that shows one face of a disc: its square, the rim inside
         it. Places past the rim fall outside the round, where nothing is
         drawn (inRim). */
      function layOnDisc(canvas, disc) {
        canvas.disc = disc || null;
        canvas.project = disc ? (lat, lon) => {
          const at = discSheet().spot(disc, lat, lon);
          return [at.x * canvas.width, at.y * canvas.height];
        } : null;
        canvas.kmPx = disc ? canvas.width / discSheet().sideKm(disc) : null;
        return canvas;
      }

      function inRim(ctx, canvas, paint) {
        const disc = canvas.disc;
        if (!disc || !ctx.clip) { paint(); return; }
        ctx.save();
        ctx.beginPath();
        ctx.arc(canvas.width / 2, canvas.height / 2, Number(disc.rim_km) * canvas.kmPx, 0, 2 * Math.PI);
        ctx.clip();
        paint();
        ctx.restore();
      }

      function toCanvas(canvas, lat, lon) {
        // The World map's layer draws through the map's own lens.
        if (canvas.project) return canvas.project(lat, lon);
        return [((lon + 180) / 360) * canvas.width, ((90 - lat) / 180) * canvas.height];
      }

      /* Where a path must lift its pen: across the date line, or where a
         projected map tears it apart. */
      function seam(canvas, previous, point, from, to) {
        if (canvas.disc) {
          // A disc's plane has no date line; between two places past its rim
          // there is no way across it.
          const past = at => Math.hypot(at[0] - canvas.width / 2, at[1] - canvas.height / 2)
            > Number(canvas.disc.rim_km) * canvas.kmPx;
          return !previous || (past(from) && past(to));
        }
        if (!previous || Math.abs(point.lon - previous.lon) > 180) return true;
        if (!canvas.project) return false;
        // A butterfly's or the icosahedron's cut, however narrow the gap.
        if (win?.AtlasMapProjection?.activeTears?.(previous.lon, previous.lat, point.lon, point.lat)) return true;
        return Math.abs(to[0] - from[0]) > (canvas.fullWidth || canvas.width) / 3;
      }

      /* The storms of the step shown: each one's path so far, where it is
         now and the landfalls it has made, in latitude and longitude. The
         panel draws them on its world; a continent or region map draws
         them through its own frame (continent-weather.js). */
      function seasonShown() {
        return Boolean(node('weather-year-season-tracks')?.checked);
      }

      function stormMarks() {
        if (!stormsShown() || !year.events) return [];
        if (seasonShown()) return seasonTracks(year.events.events);
        const window = stepWindow(year.step);
        if (!window) return [];
        const marks = [];
        // Icebergs adrift this step: each one's drift so far and where it is.
        activeEvents(year.events.ice?.icebergs, year.step, year.index.dates, window.yearDays).forEach(berg => {
          const elapsed = elapsedInWindow(berg, window.start, window.end, window.yearDays);
          if (elapsed === null) return;
          const track = berg.track || [];
          const shown = Math.max(1, Math.min(track.length, Math.floor(elapsed) + 1));
          const head = track[shown - 1];
          marks.push({
            kind: 'iceberg', colour: ICEBERG_COLOUR, name: '',
            path: track.slice(0, shown).map(point => ({ lat: point.lat, lon: point.lon })),
            head: head ? { lat: head.lat, lon: head.lon, length: head.length_m } : null,
            landfalls: [],
          });
        });
        currentEvents().forEach(event => {
          const elapsed = elapsedInWindow(event, window.start, window.end, window.yearDays);
          if (elapsed === null) return;
          const track = event.track || [];
          const shown = Math.max(1, Math.min(track.length, Math.floor(elapsed) + 1));
          const head = track[shown - 1];
          marks.push({
            kind: event.kind, colour: stormColour(event), name: event.name || '',
            path: track.slice(0, shown).map(point => ({ lat: point.lat, lon: point.lon })),
            head: head ? { lat: head.lat, lon: head.lon, wind: head.wind } : null,
            landfalls: (event.landfalls || []).filter(landfall => {
              const at = ((landfall.day - event.start_day) % window.yearDays + window.yearDays) % window.yearDays;
              return at <= elapsed;
            }).map(landfall => ({ lat: landfall.lat, lon: landfall.lon })),
          });
        });
        return marks;
      }

      /* This step's heatwaves and cold snaps, for drawing as rings. */
      function spellMarks() {
        if (!stormsShown() || !year.events || seasonShown()) return [];
        const blooms = (year.events.blooms?.events || []).filter(event => (event.steps || []).includes(year.step));
        return [...activeSpells(year.events.extremes, year.step), ...blooms].map(event => ({
          kind: event.kind, lat: event.lat, lon: event.lon, radius_deg: event.radius_deg,
          colour: SPELL_COLOURS[event.toxic ? 'toxic_bloom' : event.kind],
        }));
      }

      /* The year as it stands, for the other maps of this world: a
         continent or region map plays the same step over its own frame
         (continent-weather.js listens for "cartovox:weather-year"). */
      function snapshot(marks = stormMarks()) {
        return {
          open: isOpen() && Boolean(year.index), worldId: year.worldId,
          layer: year.layer, step: displayStep(), steps: year.steps, ice: iceEnabled(),
          revision: year.index?.source_revision || null,
          date: year.index?.dates?.[year.step] || null,
          storms: marks,
          spells: spellMarks(),
        };
      }

      function broadcast(marks) {
        const Event = win?.CustomEvent;
        if (!Event || typeof doc.dispatchEvent !== 'function') return;
        doc.dispatchEvent(new Event('cartovox:weather-year', { detail: snapshot(marks) }));
      }

      function drawStorms() {
        const canvas = node('weather-year-storms');
        const ctx = canvas?.getContext?.('2d');
        const marks = stormMarks();
        broadcast(marks);
        if (!ctx) return;
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        inRim(ctx, canvas, () => paintStorms(ctx, canvas, marks, spellMarks()));
        drawMapStorms(marks);
      }

      // ---- the weather on the World map ---------------------------------

      /* With On the map ticked, the layer shown, its particles and its
         storms are laid over the World map itself, as Windy and Ventusky
         put the weather on the map rather than beside it. The colours come
         from the server turned and projected as the map's sheet is (frame
         ?overlay=1); the particles and storms are drawn through the map's
         own lens (map-projection.js), on the sheet's box, so they move with
         every pan and zoom. Only the World map: a continent or region map
         plays the year on its own frame (continent-weather.js). */
      function onMapWanted() {
        return Boolean(node('weather-year-on-map')?.checked) && isOpen() && Boolean(year.index);
      }

      function mapHolder() {
        let holder = node('map-weather-layer');
        if (holder || !onMapWanted()) return holder;
        const container = node('map-container');
        if (!container || typeof doc.createElement !== 'function') return null;
        holder = doc.createElement('div');
        holder.id = 'map-weather-layer';
        holder.className = 'map-cloud-layer map-weather-layer hidden';
        holder.setAttribute('aria-hidden', 'true');
        const image = doc.createElement('img');
        image.className = 'map-weather-frame';
        image.alt = '';
        image.decoding = 'async';
        holder.appendChild(image);
        for (const name of ['particles', 'storms']) {
          const canvas = doc.createElement('canvas');
          canvas.className = `map-weather-${name}`;
          holder.appendChild(canvas);
        }
        container.appendChild(holder);
        return holder;
      }

      /* The sheet's box on the stage, or null when no whole World map shows. */
      function mapPlate() {
        const image = node('active-map-img');
        const view = state.mapCatalog?.find?.(row => row.id === 'relief');
        const plate = win?.AtlasMapGeometry?.geoRectInLayout?.(image, view?.geo_frame || null);
        return plate && plate.width > 0 && plate.height > 0 ? plate : null;
      }

      function mapOverlayUrl() {
        const params = new URLSearchParams({
          layer: year.layer, step: String(displayStep()), steps: String(year.steps),
          ice: iceEnabled() ? '1' : '0', overlay: '1' });
        if (layerHourly()) params.set('hour', String(layerHour()));
        if (year.index?.source_revision) params.set('revision', year.index.source_revision);
        try {
          const sheet = new URL(node('active-map-img')?.getAttribute('src') || '', 'http://atlas.local');
          for (const key of ['projection', 'centre_lon']) {
            const value = sheet.searchParams.get(key);
            if (value) params.set(key, value);
          }
        } catch (_error) { /* a plain sheet is the plain projection */ }
        return worldPath(`/frame?${params}`);
      }

      /* A map canvas drawn at the screen's own resolution (at most twice,
         for a sharp line on a dense display), drawing points in degrees
         through the map's lens. The layer sits inside the zoomed stage, so a
         canvas the size of the sheet's layout box was stretched by the zoom
         and blurred at depth; one the size of the whole sheet on screen
         would not fit in memory at 16x. So the canvas covers only the part
         of the sheet in the viewport, with a quarter-screen margin for a
         pan, and is refitted at each pan end and zoom (cartovox:map-moved).
         `fullWidth`/`fullHeight` are the whole sheet in canvas pixels, for
         what is measured against the world rather than the canvas. */
      const PAN_MARGIN = 0.25;
      function fitMapCanvas(canvas, plate, holder) {
        const ratio = Math.min(2, Number(win?.devicePixelRatio) || 1);
        const shown = holder?.getBoundingClientRect?.();
        const zoom = shown && shown.width > 0 && plate.width > 0 ? shown.width / plate.width : 1;
        const viewport = node('map-viewport')?.getBoundingClientRect?.() || null;
        let [left, top, right, bottom] = [0, 0, plate.width, plate.height];
        if (shown && viewport && viewport.width > 0 && viewport.height > 0) {
          const clamp = (value, most) => Math.max(0, Math.min(most, value));
          const mx = viewport.width * PAN_MARGIN;
          const my = viewport.height * PAN_MARGIN;
          left = clamp((viewport.left - mx - shown.left) / zoom, plate.width);
          right = clamp((viewport.right + mx - shown.left) / zoom, plate.width);
          top = clamp((viewport.top - my - shown.top) / zoom, plate.height);
          bottom = clamp((viewport.bottom + my - shown.top) / zoom, plate.height);
        }
        const scale = zoom * ratio;
        const width = Math.max(1, Math.round((right - left) * scale));
        const height = Math.max(1, Math.round((bottom - top) * scale));
        Object.assign(canvas.style, { left: `${left}px`, top: `${top}px`, right: 'auto', bottom: 'auto',
          width: `${Math.max(0, right - left)}px`, height: `${Math.max(0, bottom - top)}px` });
        if (canvas.width !== width || canvas.height !== height) {
          canvas.width = width;
          canvas.height = height;
        }
        canvas.fullWidth = plate.width * scale;
        canvas.fullHeight = plate.height * scale;
        const originX = left * scale;
        const originY = top * scale;
        const lens = win?.AtlasMapProjection;
        canvas.project = (lat, lon) => {
          const at = lens?.activeToFraction?.(lon, lat) || { x: (lon + 180) / 360, y: (90 - lat) / 180 };
          return [at.x * canvas.fullWidth - originX, at.y * canvas.fullHeight - originY];
        };
      }
      const fullWidth = canvas => canvas.fullWidth || canvas.width;
      const fullHeight = canvas => canvas.fullHeight || canvas.height;
      /* So many degrees of the globe as pixels up and down the canvas. */
      const degreesPx = (canvas, degrees) => (canvas.disc
        ? degrees * Math.PI / 180 * Number(canvas.disc.globe_radius_km) * canvas.kmPx
        : (degrees / 180) * fullHeight(canvas));

      function syncMapLayer() {
        const holder = mapHolder();
        if (!holder) return;
        const plate = onMapWanted() ? mapPlate() : null;
        holder.classList.toggle('hidden', !plate);
        if (!plate) return;
        Object.assign(holder.style, { left: `${plate.left}px`, top: `${plate.top}px`,
          width: `${plate.width}px`, height: `${plate.height}px` });
        holder.querySelectorAll('canvas').forEach(canvas => fitMapCanvas(canvas, plate, holder));
        const image = holder.querySelector('img');
        const url = mapOverlayUrl();
        if (image && image.getAttribute('src') !== url) image.setAttribute('src', url);
        drawMapStorms();
      }

      function mapCanvas(name) {
        const holder = node('map-weather-layer');
        if (!holder || holder.classList.contains('hidden')) return null;
        return holder.querySelector(`.map-weather-${name}`);
      }

      function drawMapStorms(marks = stormMarks()) {
        const canvas = mapCanvas('storms');
        const ctx = canvas?.getContext?.('2d');
        if (!ctx) return;
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        paintStorms(ctx, canvas, marks, spellMarks());
      }

      function hideMapLayer() {
        node('map-weather-layer')?.classList.add('hidden');
        const chip = node('map-weather-reading');
        if (chip) chip.hidden = true;
      }

      /* A whole-year track: each stretch in the colour of its wind, the
         fronts faint; the strongest cyclones named at their peak. */
      function paintSeasonTrack(ctx, canvas, mark, scale, labels) {
        const cyclone = mark.kind === 'cyclone';
        ctx.lineWidth = (cyclone ? 1.8 : 0.8) * scale;
        ctx.globalAlpha = cyclone ? 0.95 : 0.35;
        for (let index = 1; index < mark.path.length; index += 1) {
          const from = mark.path[index - 1];
          const to = mark.path[index];
          const start = toCanvas(canvas, from.lat, from.lon);
          const end = toCanvas(canvas, to.lat, to.lon);
          if (seam(canvas, from, to, start, end)) continue;
          ctx.strokeStyle = cyclone ? STORM_COLOURS[categoryForWind(from.wind)] : mark.colour;
          ctx.beginPath();
          ctx.moveTo(start[0], start[1]);
          ctx.lineTo(end[0], end[1]);
          ctx.stroke();
        }
        if (!cyclone) return;
        // Where it was born, a small open ring, as season maps mark genesis.
        const [gx, gy] = toCanvas(canvas, mark.path[0].lat, mark.path[0].lon);
        ctx.globalAlpha = 0.9;
        ctx.strokeStyle = STORM_COLOURS[categoryForWind(mark.path[0].wind)];
        ctx.lineWidth = scale;
        ctx.beginPath();
        ctx.arc?.(gx, gy, 2 * scale, 0, Math.PI * 2);
        ctx.stroke();
        const strong = mark.peak && mark.peak.wind >= 58;
        if (!labels || !strong || !mark.name || typeof ctx.fillText !== 'function') return;
        const [px, py] = toCanvas(canvas, mark.peak.lat, mark.peak.lon);
        if (labels.some(([x, y]) => Math.abs(x - px) < 60 * scale && Math.abs(y - py) < 12 * scale)) return;
        labels.push([px, py]);
        ctx.globalAlpha = 1;
        ctx.font = `${Math.round(10 * scale)}px sans-serif`;
        ctx.lineWidth = 3 * scale;
        ctx.strokeStyle = 'rgba(8, 10, 14, 0.85)';
        ctx.strokeText?.(mark.name, px + 4 * scale, py - 4 * scale);
        ctx.fillStyle = '#ffffff';
        ctx.fillText(mark.name, px + 4 * scale, py - 4 * scale);
      }

      /* The sky scenario's auroral oval (world/sky_observatory.py
         aurora_oval): a ring round each magnetic pole at the oval's magnetic
         latitude, as wide as its glow, where auroras are seen on a dark
         night. The Sky window paints the same ring on its aurora layer. */
      const AURORA_COLOUR = 'rgb(65, 220, 170)';
      function auroraRings(oval, count = 144) {
        const rad = Math.PI / 180;
        const colatitude = (90 - oval.magnetic_latitude_deg) * rad;
        return [[oval.magnetic_lat, oval.magnetic_lon], [-oval.magnetic_lat, oval.magnetic_lon + 180]]
          .map(([poleLat, poleLon]) => {
            const lat0 = poleLat * rad;
            const ring = [];
            for (let index = 0; index <= count; index += 1) {
              const bearing = (index / count) * 2 * Math.PI;
              const lat = Math.asin(Math.sin(lat0) * Math.cos(colatitude)
                + Math.cos(lat0) * Math.sin(colatitude) * Math.cos(bearing));
              const lon = poleLon * rad + Math.atan2(Math.sin(bearing) * Math.sin(colatitude) * Math.cos(lat0),
                Math.cos(colatitude) - Math.sin(lat0) * Math.sin(lat));
              ring.push({ lat: lat / rad, lon: ((lon / rad + 540) % 360) - 180 });
            }
            return ring;
          });
      }
      function paintAurora(ctx, canvas, scale) {
        const oval = year.index?.aurora;
        if (!oval || !node('weather-year-aurora')?.checked) return;
        const band = Math.max(2 * scale, degreesPx(canvas, 2 * oval.half_width_deg));
        auroraRings(oval).forEach(ring => {
          for (const [width, alpha] of [[band, 0.28], [1.2 * scale, 0.85]]) {
            ctx.lineWidth = width;
            ctx.globalAlpha = alpha;
            ctx.strokeStyle = AURORA_COLOUR;
            ctx.beginPath();
            let previous = null;
            let last = null;
            for (const point of ring) {
              const at = toCanvas(canvas, point.lat, point.lon);
              if (seam(canvas, previous, point, last || at, at)) ctx.moveTo(at[0], at[1]);
              else ctx.lineTo(at[0], at[1]);
              previous = point;
              last = at;
            }
            ctx.stroke();
          }
        });
        ctx.globalAlpha = 1;
      }

      function paintStorms(ctx, canvas, marks, spells) {
        const scale = Math.max(1, canvas.width / CANVAS_WIDTH);
        paintAurora(ctx, canvas, scale);
        const labels = canvas.width > CANVAS_WIDTH ? [] : null;
        marks.filter(mark => mark.season).forEach(mark => paintSeasonTrack(ctx, canvas, mark, scale, labels));
        ctx.globalAlpha = 1;
        marks = marks.filter(mark => !mark.season);
        // Heatwaves and cold snaps under the storms: dashed footprints.
        spells.forEach(spell => {
          const [x, y] = toCanvas(canvas, spell.lat, spell.lon);
          const ry = Math.max(3, degreesPx(canvas, spell.radius_deg));
          // Round on a disc's own plane; a degree of longitude narrows on a sheet.
          const rx = canvas.disc ? ry
            : Math.min(fullWidth(canvas) / 4, ry / Math.max(0.2, Math.cos(spell.lat * Math.PI / 180)));
          ctx.strokeStyle = spell.colour;
          ctx.lineWidth = 1.4;
          ctx.globalAlpha = 0.85;
          ctx.setLineDash?.([4, 3]);
          ctx.beginPath();
          ctx.ellipse?.(x, y, rx, ry, 0, 0, Math.PI * 2);
          ctx.stroke();
          ctx.setLineDash?.([]);
        });
        ctx.globalAlpha = 1;
        marks.forEach(mark => {
          const colour = mark.colour;
          if (mark.kind === 'iceberg') {
            drawIceberg(ctx, canvas, mark);
            return;
          }
          const cyclone = mark.kind === 'cyclone';
          // The path so far, broken at the seam.
          ctx.lineWidth = cyclone ? 1.6 : 1.1;
          ctx.strokeStyle = colour;
          ctx.globalAlpha = cyclone ? 0.9 : 0.6;
          ctx.beginPath();
          let previous = null;
          let last = null;
          for (const point of mark.path) {
            const at = toCanvas(canvas, point.lat, point.lon);
            if (seam(canvas, previous, point, last || at, at)) ctx.moveTo(at[0], at[1]);
            else ctx.lineTo(at[0], at[1]);
            previous = point;
            last = at;
          }
          ctx.stroke();
          // Where it is now, sized by its wind.
          const head = mark.head;
          if (!head) return;
          const [hx, hy] = toCanvas(canvas, head.lat, head.lon);
          const radius = cyclone ? 3 + Math.max(0, head.wind - 15) / 6 : 2.5;
          ctx.globalAlpha = 1;
          ctx.fillStyle = colour;
          ctx.beginPath();
          ctx.arc(hx, hy, radius, 0, Math.PI * 2);
          ctx.fill();
          if (cyclone) {
            ctx.strokeStyle = 'rgba(255,255,255,0.9)';
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.arc(hx, hy, radius + 2, 0, Math.PI * 2);
            ctx.stroke();
          }
          // Landfalls already made, as rings on the coast.
          mark.landfalls.forEach(landfall => {
            const [lx, ly] = toCanvas(canvas, landfall.lat, landfall.lon);
            ctx.strokeStyle = colour;
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            ctx.arc(lx, ly, 5, 0, Math.PI * 2);
            ctx.stroke();
          });
        });
        ctx.globalAlpha = 1;
      }

      /* An iceberg: its drift so far, faint, and a small pale diamond where
         it is now, larger for a larger berg. */
      function drawIceberg(ctx, canvas, mark) {
        ctx.lineWidth = 1;
        ctx.strokeStyle = mark.colour;
        ctx.globalAlpha = 0.55;
        ctx.beginPath();
        let previous = null;
        let last = null;
        for (const point of mark.path) {
          const at = toCanvas(canvas, point.lat, point.lon);
          if (seam(canvas, previous, point, last || at, at)) ctx.moveTo(at[0], at[1]);
          else ctx.lineTo(at[0], at[1]);
          previous = point;
          last = at;
        }
        ctx.stroke();
        if (!mark.head) return;
        const [x, y] = toCanvas(canvas, mark.head.lat, mark.head.lon);
        const size = 2 + Math.min(3, (Number(mark.head.length) || 0) / 400);
        ctx.globalAlpha = 1;
        ctx.fillStyle = mark.colour;
        ctx.beginPath();
        ctx.moveTo(x, y - size);
        ctx.lineTo(x + size, y);
        ctx.lineTo(x, y + size);
        ctx.lineTo(x - size, y);
        ctx.closePath();
        ctx.fill();
      }

      /* The year's storms as one picture: the layer shown at twice the
         radar's size, every track over it in the colours of its wind, the
         strongest named, and a key with the year's counts beneath. */
      async function downloadSeasonMap() {
        if (!year.events || !year.index) return;
        const canvas = doc.createElement?.('canvas');
        const ctx = canvas?.getContext?.('2d');
        if (!ctx) return;
        const disc = openDisc();
        const worldId = year.worldId;
        const events = year.events;
        // A flat world's sheet, and a disc's round, at their own proportions.
        const [wide, high] = disc ? [1, 1] : year.index.sheet_km || [2, 1];
        const map = layOnDisc({ width: CANVAS_WIDTH * 2, height: Math.max(120, Math.round(CANVAS_WIDTH * 2 * high / wide)) }, disc);
        const entry = frameImage(year.layer, displayStep());
        if (disc) await entry?.loaded;
        if (year.worldId !== worldId) return;
        canvas.width = map.width;
        canvas.height = map.height + 72;
        ctx.fillStyle = '#0d1118';
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        if (entry?.ready) ctx.drawImage(entry.image, 0, 0, map.width, map.height);
        const storms = onFace(events.events, disc);
        inRim(ctx, map, () => paintStorms(ctx, map, seasonTracks(storms), []));
        ctx.globalAlpha = 1;
        // The key: each band's colour, then the year's counts.
        const top = map.height + 22;
        ctx.font = '15px sans-serif';
        ctx.textBaseline = 'middle';
        let x = 16;
        const swatch = (colour, word, thin) => {
          ctx.fillStyle = colour;
          ctx.fillRect(x, top - (thin ? 1 : 3), 22, thin ? 2 : 6);
          x += 28;
          ctx.fillStyle = '#e6e9ee';
          ctx.fillText(word, x, top);
          x += ctx.measureText(word).width + 18;
        };
        CATEGORY_WINDS.forEach(([, category]) => swatch(STORM_COLOURS[category], stormCategoryWord(category), false));
        swatch(STORM_COLOURS.gale, stormCategoryWord('gale'), true);
        const total = disc ? stormCounts(storms) : events.summary || {};
        ctx.fillStyle = '#aab3c0';
        ctx.fillText([
          ...(disc?.face ? [disc.face === 'back' ? t('The back') : t('The front')] : []),
          t('Seed {seed}', { seed: events.seed }),
          t('{count} {count|one:cyclone|other:cyclones}', { count: total.cyclones }),
          t('{count} {count|one:front|other:fronts}', { count: total.frontal }),
          t('{count} {count|one:landfall|other:landfalls}', { count: total.landfalls }),
        ].join(' · '), 16, top + 28);
        const blob = await new Promise(resolve => canvas.toBlob?.(resolve, 'image/png'));
        if (!blob) return;
        const url = win.URL.createObjectURL(blob);
        const link = doc.createElement('a');
        link.href = url;
        link.download = `${t('storm-season')}${disc?.face ? `-${disc.face}` : ''}-${events.seed}.png`;
        link.click();
        win.setTimeout(() => win.URL.revokeObjectURL(url), 1000);
      }

      function recordStatus(text) {
        const line = node('weather-year-record-status');
        if (line) line.textContent = text;
      }

      /* Films the radar as it plays: each animation frame lays the layer,
         the particles and the storms on one canvas with the date beneath,
         and a MediaRecorder turns it into a video. The year plays once from
         its first step; Stop, closing the panel or another world ends it. */
      function recordLoop() {
        if (year.recording) { finishRecording(false); return; }
        const Recorder = win?.MediaRecorder;
        const type = recordingType(Recorder);
        const frame = node('weather-year-canvas');
        const out = doc.createElement?.('canvas');
        if (!type || !year.index || !frame || typeof out?.captureStream !== 'function') {
          recordStatus(t('This window cannot film the loop. Export saved frames makes a GIF or MP4 instead.'));
          return;
        }
        if (openDisc() && !framesHeld()) { holdFrames(); return; }
        const band = Math.round(frame.width / 18);
        out.width = frame.width;
        out.height = frame.height + band;
        const ctx = out.getContext('2d');
        let recorder;
        try {
          recorder = new Recorder(out.captureStream(30), { mimeType: type, videoBitsPerSecond: 8000000 });
        } catch (_error) {
          recordStatus(t('This window cannot film the loop. Export saved frames makes a GIF or MP4 instead.'));
          return;
        }
        const chunks = [];
        const session = { recorder, chunks, type, worldId: year.worldId, frame: null, seen: 0, last: -1,
          cancelled: false, failed: false };
        year.recording = session;
        startAnimation();
        recorder.ondataavailable = event => { if (event.data?.size) chunks.push(event.data); };
        recorder.onstop = () => saveRecording(session);
        // A web view that offers the recorder but cannot run it (an older
        // WebKit) says so instead of filming nothing.
        recorder.onerror = () => {
          session.failed = true;
          if (year.recording === session) finishRecording(true);
          // A recorder that stopped itself sends no stop event.
          if (recorder.state === 'inactive') saveRecording(session);
        };
        const button = node('btn-weather-year-record');
        if (button) { button.textContent = t('Stop recording'); button.setAttribute('aria-pressed', 'true'); }
        recordStatus(t('Recording the year…'));
        pause();
        setStep(0);
        try {
          recorder.start(1000);
        } catch (_error) {
          session.failed = true;
          year.recording = null;
          if (button) { button.textContent = t('Record the live loop'); button.setAttribute('aria-pressed', 'false'); }
          recordStatus(t('This window cannot film the loop. Export saved frames makes a GIF or MP4 instead.'));
          return;
        }
        const paint = () => {
          if (year.recording !== session) return;
          ctx.fillStyle = '#0d1118';
          ctx.fillRect(0, 0, out.width, out.height);
          for (const id of ['weather-year-canvas', 'weather-year-particles', 'weather-year-storms']) {
            const layer = node(id);
            if (layer?.width) ctx.drawImage(layer, 0, 0, out.width, frame.height);
          }
          ctx.fillStyle = '#e6e9ee';
          ctx.font = `${Math.round(band * 0.42)}px sans-serif`;
          ctx.textBaseline = 'middle';
          ctx.fillText(node('weather-year-date')?.textContent || '', band * 0.4, frame.height + band / 2, out.width - band * 0.8);
          // The year is done once every step has been shown and it wraps.
          if (year.step !== session.last) {
            session.seen += 1;
            session.last = year.step;
            if (session.seen > year.steps) { finishRecording(false); return; }
          }
          session.frame = win.requestAnimationFrame(paint);
        };
        session.frame = win.requestAnimationFrame(paint);
        play();
      }

      /* A disc's year is not played in the panel, so its frames are drawn
         when it is filmed: all of them first, then the film. */
      const yearFrames = () => Array.from({ length: layerMoves() ? year.steps : 1 }, (_row, step) => frameImage(year.layer, step));

      function framesHeld() {
        sizeRadar();
        return Array.from({ length: layerMoves() ? year.steps : 1 }, (_row, step) =>
          year.frames.get(frameKey(year.layer, step))?.ready).every(Boolean);
      }

      async function holdFrames() {
        if (year.holding) return;
        const [worldId, layer, face] = [year.worldId, year.layer, openDisc()?.face];
        const still = () => isOpen() && year.worldId === worldId && year.layer === layer && openDisc()?.face === face;
        year.holding = true;
        try {
          for (const [step, frame] of yearFrames().entries()) {
            recordStatus(t('Drawing the disc’s year: {step} of {steps}', { step: step + 1, steps: layerMoves() ? year.steps : 1 }));
            if (!await frame?.loaded || !still()) {
              recordStatus(t('Recording stopped.'));
              return;
            }
          }
        } finally { year.holding = false; }
        if (framesHeld()) recordLoop();
      }

      /* Stop keeps what was filmed; closing the panel or leaving the world
         (`discard`) throws it away. */
      function finishRecording(discard) {
        const session = year.recording;
        if (!session) return;
        year.recording = null;
        session.cancelled = discard || session.seen <= 1;
        if (session.frame !== null) win?.cancelAnimationFrame?.(session.frame);
        pause();
        const button = node('btn-weather-year-record');
        if (button) { button.textContent = t('Record the live loop'); button.setAttribute('aria-pressed', 'false'); }
        if (session.recorder.state !== 'inactive') session.recorder.stop();
      }

      function saveRecording(session) {
        // Filmed a whole year and got nothing back: the recorder is there but
        // does not work in this window.
        if (session.failed || (!session.cancelled && !session.chunks.length)) {
          recordStatus(t('This window cannot film the loop. Export saved frames makes a GIF or MP4 instead.'));
          return;
        }
        if (session.cancelled || session.worldId !== year.worldId) {
          recordStatus(t('Recording stopped.'));
          return;
        }
        const extension = session.type.startsWith('video/mp4') ? 'mp4' : 'webm';
        const blob = new win.Blob(session.chunks, { type: session.type.split(';')[0] });
        const url = win.URL.createObjectURL(blob);
        const link = doc.createElement('a');
        link.href = url;
        const layer = year.index.layers.find(row => row.id === year.layer);
        const label = say(layer?.i18n?.label, layer?.label || year.layer);
        link.download = `${t('weather-year')}-${Helpers.safeFilename(label)}.${extension}`;
        link.click();
        win.setTimeout(() => win.URL.revokeObjectURL(url), 1000);
        recordStatus(t('The year’s video is downloaded ({format}).', { format: extension.toUpperCase() }));
      }

      function renderSummary() {
        const host = node('weather-year-summary');
        if (!host) return;
        const data = year.events;
        const note = node('weather-year-extremes-note');
        if (note) {
          note.textContent = say(data?.extremes?.i18n?.note, data?.extremes?.note || '');
          note.hidden = !note.textContent;
        }
        if (!data) { host.textContent = ''; return; }
        const total = data.summary || {};
        const character = data.character || {};
        const parts = [
          `<strong>${escapeHtml(t('Seed {seed}', { seed: data.seed }))}</strong>`,
          escapeHtml(t('{count} {count|one:cyclone|other:cyclones}', { count: total.cyclones })),
          escapeHtml(t('{count} {count|one:front|other:fronts}', { count: total.frontal })),
          escapeHtml(t('{count} {count|one:landfall|other:landfalls}', { count: total.landfalls })),
        ];
        if (total.strongest) {
          parts.push(escapeHtml(t('strongest {name} ({category}, {wind})', {
            name: total.strongest.name, category: stormCategoryWord(total.strongest.category),
            wind: measure('wind-ms', total.strongest.peak_wind),
          })));
        }
        // The world turns too slowly for its turn to be a day: which day the
        // dates and the storms' lengths count (world/calendar.py).
        const turn = Number(year.index?.calendar?.turn_hours);
        if (turn) parts.push(escapeHtml(t('days of 24 hours (one turn of this world takes {hours} hours)', { hours: Math.round(turn) })));
        const extremes = data.extremes?.summary;
        if (extremes) {
          const hottest = extremes.hottest?.peak_c;
          parts.push(escapeHtml(!extremes.hottest ? t('{count} {count|one:heatwave|other:heatwaves}', { count: extremes.heatwaves })
            : extremes.heatwaves === 1 ? t('1 heatwave, hottest {temperature}', { temperature: measure('temperature-c', hottest) })
              : t('{count} heatwaves, hottest {temperature}', { count: extremes.heatwaves, temperature: measure('temperature-c', hottest) })));
          if (extremes.cold_snaps) {
            const coldest = extremes.coldest?.low_c;
            parts.push(escapeHtml(extremes.cold_snaps === 1 ? t('1 cold snap, coldest {temperature}', { temperature: measure('temperature-c', coldest) })
              : t('{count} cold snaps, coldest {temperature}', { count: extremes.cold_snaps, temperature: measure('temperature-c', coldest) })));
          }
        }
        const ice = data.ice?.summary;
        if (ice?.icebergs) {
          parts.push(escapeHtml(ice.icebergs === 1 ? t('1 iceberg')
            : t('{count} icebergs', { count: ice.icebergs })));
        }
        const blooms = data.blooms?.summary;
        if (blooms?.blooms) {
          parts.push(escapeHtml(blooms.toxic
            ? t('{count} {count|one:plankton bloom|other:plankton blooms}, {toxic} with a toxic risk', { count: blooms.blooms, toxic: blooms.toxic })
            : t('{count} {count|one:plankton bloom|other:plankton blooms}', { count: blooms.blooms })));
        }
        const offset = Number(character.sea_offset_c || 0);
        if (offset) {
          parts.push(escapeHtml(t('sea {offset} against the climatology', {
            offset: measure('temperature-delta-c', offset, 1, { sign: true }),
          })));
        }
        host.innerHTML = parts.join(' · ');
      }

      function yearShape() {
        const disc = state.activeWorldData?.region_world?.disc;
        if (disc && Number(disc.globe_radius_km) > 0) return 'disc';
        if (year.index?.sheet_km || state.activeWorldData?.flat_world) return 'flat';
        return 'globe';
      }

      function renderLog() {
        const host = node('weather-year-log');
        if (!host) return;
        if (!year.events) { host.innerHTML = ''; return; }
        const active = currentEvents();
        const cyclones = active.filter(event => event.kind === 'cyclone');
        const fronts = active.filter(event => event.kind === 'frontal');
        const shape = yearShape();
        const rows = cyclones.slice(0, 24).map(event => {
          const landfalls = (event.landfalls || []).length;
          const tide = landfalls && event.landfalls[0].tide_range_m
            ? ` ${t('on a {range} tide', { range: measure('length-m', event.landfalls[0].tide_range_m, 1) })}` : '';
          // The worst surge of its landfalls (world/storm_surge.py), and the
          // sea it stands on at that day's high water where the tide is solved.
          const worst = (event.landfalls || []).filter(row => row.surge_m != null)
            .sort((a, b) => b.surge_m - a.surge_m)[0];
          const surge = worst
            ? `, ${t('surge {surge}', { surge: measure('length-m', worst.surge_m, 1) })}`
              + (worst.storm_tide_m != null ? ` ${t('({height} at high water)', { height: measure('length-m', worst.storm_tide_m, 1) })}` : '')
            : '';
          const where = landfalls
            ? (landfalls === 1 ? t('1 landfall') : t('{count} {count|one:landfall|other:landfalls}', { count: landfalls })) + tide + surge
            : t('stays at sea');
          const gust = event.peak_gust ? `, ${t('gusts {gust}', { gust: measure('wind-ms', event.peak_gust) })}` : '';
          const line = [stormCategoryWord(event.category), eventDate(event),
            `${t('{days} {days|one:day|other:days}, peak {wind}', { days: event.days, wind: measure('wind-ms', event.peak_wind) })}${gust}, ${where}`].join(' · ');
          return `<li><span class="weather-year-swatch" style="background:${escapeHtml(stormColour(event))}"></span>`
            + `<button type="button" data-tip="Go to the first date of this event." data-event-id="${escapeHtml(event.id)}">${escapeHtml(event.name)}</button>`
            + `<span class="side-note">${escapeHtml(line)}</span></li>`;
        });
        if (fronts.length) {
          const crossing = shape === 'disc'
            ? (fronts.length === 1 ? t('1 winter front crossing the seas of the disc')
              : t('{count} winter fronts crossing the seas of the disc', { count: fronts.length }))
            : shape === 'flat'
              ? (fronts.length === 1 ? t('1 winter front crossing the seas of the sheet')
                : t('{count} winter fronts crossing the seas of the sheet', { count: fronts.length }))
              : (fronts.length === 1 ? t('1 winter front crossing the mid-latitude seas')
                : t('{count} winter fronts crossing the mid-latitude seas', { count: fronts.length }));
          rows.push(`<li><span class="weather-year-swatch" style="background:${escapeHtml(STORM_COLOURS.gale)}"></span>`
            + `<span class="side-note">${escapeHtml(crossing)}</span></li>`);
        }
        rows.push(...extremeRows());
        rows.push(...seaRows());
        if (!rows.length) rows.push(`<li><span class="side-note">${escapeHtml(t('A quiet stretch of the year.'))}</span></li>`);
        host.innerHTML = rows.join('');
      }

      /* This step's heatwaves, cold snaps and polar vortex, for the log. */
      function extremeRows() {
        const extremes = year.events?.extremes;
        if (!extremes) return [];
        const rows = [];
        const swatch = colour => `<span class="weather-year-swatch" style="background:${escapeHtml(colour)}"></span>`;
        const spells = activeSpells(extremes, year.step);
        const shape = yearShape();
        const heat = spells.filter(event => event.kind === 'heatwave');
        if (heat.length) {
          const hottest = heat.reduce((best, event) => (event.peak_c > best.peak_c ? event : best));
          const line = heat.length === 1 ? t('1 heatwave, up to {temperature}', { temperature: measure('temperature-c', hottest.peak_c) })
            : t('{count} heatwaves, the hottest up to {temperature}', { count: heat.length, temperature: measure('temperature-c', hottest.peak_c) });
          rows.push(`<li>${swatch(SPELL_COLOURS.heatwave)}`
            + `<button type="button" data-tip="Go to the first date of this event." data-event-id="${escapeHtml(hottest.id)}">${escapeHtml(t('Heatwave'))}</button>`
            + `<span class="side-note">${escapeHtml([eventDate(hottest), line].join(' · '))}</span></li>`);
        }
        spells.filter(event => event.kind === 'cold_snap').slice(0, 6).forEach(event => {
          const line = [eventDate(event),
            t('{days} {days|one:day|other:days}, down to {temperature}', { days: event.days, temperature: measure('temperature-c', event.low_c) })].join(' · ');
          rows.push(`<li>${swatch(SPELL_COLOURS.cold_snap)}`
            + `<button type="button" data-tip="Go to the first date of this event." data-event-id="${escapeHtml(event.id)}">${escapeHtml(t('Cold snap'))}</button>`
            + `<span class="side-note">${escapeHtml(line)}</span></li>`);
        });
        (extremes.weakenings || []).filter(event => (event.steps || []).includes(year.step)).forEach(event => {
          const what = shape === 'disc'
            ? (event.major ? t('Hub vortex breaks down (sudden warming)') : t('Hub vortex weakens'))
            : shape === 'flat'
              ? (event.major ? t('Winter vortex breaks down (sudden warming)') : t('Winter vortex weakens'))
              : (event.major ? t('Polar vortex breaks down (sudden warming)') : t('Polar vortex weakens'));
          rows.push(`<li>${swatch(SPELL_COLOURS.cold_snap)}<span class="side-note">`
            + `${escapeHtml([eventDate(event), what].join(' · '))}</span></li>`);
        });
        const vortex = vortexLine((extremes.vortex || [])[year.step], shape);
        if (vortex) rows.push(`<li><span class="side-note">${escapeHtml(vortex)}</span></li>`);
        return rows;
      }

      /* This step's sea ice, icebergs and plankton blooms, for the log. */
      function seaRows() {
        const data = year.events;
        if (!data) return [];
        const rows = [];
        const swatch = colour => `<span class="weather-year-swatch" style="background:${escapeHtml(colour)}"></span>`;
        const extent = (data.ice?.extent || [])[year.step];
        if (extent && (extent.north_km2 || extent.south_km2)) {
          const million = value => measure('million-area-km2', Number(value) / 1e6, 1, { fixed: true });
          const shape = yearShape();
          const ice = shape === 'disc'
            ? t('Sea ice: {near} on this disc, {far} on the hidden globe past the rim',
              { near: million(extent.north_km2), far: million(extent.south_km2) })
            : shape === 'flat'
              ? t('Sea ice: {north} on the north of the sheet, {south} on the south of the sheet',
                { north: million(extent.north_km2), south: million(extent.south_km2) })
              : t('Sea ice: {north} in the north, {south} in the south',
                { north: million(extent.north_km2), south: million(extent.south_km2) });
          rows.push(`<li>${swatch(ICEBERG_COLOUR)}<span class="side-note">${escapeHtml(ice)}</span></li>`);
        }
        const window = stepWindow(year.step);
        const bergs = window ? activeEvents(data.ice?.icebergs, year.step, year.index?.dates, window.yearDays) : [];
        if (bergs.length) {
          const largest = bergs.reduce((best, berg) => (berg.length_m > best.length_m ? berg : best));
          rows.push(`<li>${swatch(ICEBERG_COLOUR)}`
            + `<button type="button" data-tip="Go to the first date of this event." data-event-id="${escapeHtml(largest.id)}">${escapeHtml(t('Icebergs'))}</button>`
            + `<span class="side-note">${escapeHtml(bergs.length === 1
              ? t('1 adrift, calved {length} long', { length: measure('length-m', largest.length_m) })
              : t('{count} adrift, the largest calved {length} long', { count: bergs.length, length: measure('length-m', largest.length_m) }))}</span></li>`);
        }
        (data.blooms?.events || []).filter(event => (event.steps || []).includes(year.step)).slice(0, 6).forEach(event => {
          const line = [eventDate(event),
            t('{days} {days|one:day|other:days}', { days: Math.round(event.days) })].join(' · ');
          rows.push(`<li>${swatch(SPELL_COLOURS[event.toxic ? 'toxic_bloom' : 'bloom'])}`
            + `<button type="button" data-tip="Go to the first date of this event." data-event-id="${escapeHtml(event.id)}">${escapeHtml(event.toxic ? t('Bloom with a toxic risk') : t('Plankton bloom'))}</button>`
            + `<span class="side-note">${escapeHtml(line)}</span></li>`);
        });
        return rows;
      }

      function jumpToEvent(eventId) {
        const event = [...(year.events?.events || []), ...(year.events?.extremes?.events || []),
          ...(year.events?.ice?.icebergs || []), ...(year.events?.blooms?.events || [])]
          .find(row => row.id === eventId);
        if (!event || !event.steps?.length) return;
        pause();
        setStep(event.steps[0]);
        shareStep();
      }

      function setControlsEnabled(enabled) {
        ['weather-year-layer', 'weather-year-step', 'btn-weather-year-play',
          'weather-year-speed', 'weather-year-wind', 'weather-year-currents',
          'weather-year-ice', 'weather-year-cloud', 'weather-year-drift', 'weather-year-seed', 'btn-weather-year-randomize',
          'weather-year-frequency', 'weather-year-intensity',
          'weather-year-variability', 'weather-year-storms-toggle', 'weather-year-season-tracks',
          'btn-weather-year-season-map', 'btn-weather-year-record', 'btn-weather-year-save',
          'weather-year-on-map', 'weather-year-aurora'].forEach(id => {
          const control = node(id);
          if (control) control.disabled = !enabled;
        });
      }

      function fillLayerSelect(layers) {
        const select = node('weather-year-layer');
        if (!select) return;
        const previous = select.value || year.layer;
        // The seasons' layers, then the day's (world/weather_synoptic.py),
        // each under its own heading.
        const option = row => `<option value="${escapeHtml(row.id)}">${escapeHtml(say(row.i18n?.label, row.label))}</option>`;
        const shown = layers.filter(row => row.available !== false);
        const groups = [['year', t('Through the year')], ['day', t('By the day')]]
          .map(([id, label]) => [label, shown.filter(row => (row.group || 'year') === id)])
          .filter(([, rows]) => rows.length);
        select.innerHTML = groups.length > 1
          ? groups.map(([label, rows]) => `<optgroup label="${escapeHtml(label)}">${rows.map(option).join('')}</optgroup>`).join('')
          : shown.map(option).join('');
        const ids = layers.filter(row => row.available !== false).map(row => row.id);
        year.layer = ids.includes(previous) ? previous : (ids[0] || 'rain');
        select.value = year.layer;
      }

      function fillOverlayAvailability(overlays) {
        const currents = node('weather-year-currents');
        const available = overlays.find(row => row.id === 'current')?.available !== false;
        if (currents) {
          currents.disabled = !available;
          if (!available) currents.checked = false;
        }
      }

      function frameKey(layer, step) {
        const disc = openDisc();
        return `${layer}:${year.steps}:${step}:${iceEnabled() ? 1 : 0}:${layerHour(layer)}${disc ? `:${disc.face || 'front'}` : ''}`;
      }

      /* An hourly layer (the tide's sea level) is read at an hour of the
         step's day; every other layer at none. */
      function layerHourly(layer = year.layer) {
        return Boolean((year.index?.layers || []).find(row => row.id === layer)?.hourly);
      }

      function layerHour(layer = year.layer) {
        return layerHourly(layer) ? Number(year.hour || 0) : 0;
      }

      function hourQuery(layer = year.layer) {
        return layerHourly(layer) ? `&hour=${layerHour(layer)}` : '';
      }

      function dayHours() {
        return Number(year.index?.calendar?.day_hours) || 24;
      }

      function clockWords(hour) {
        const minutes = Math.round(Number(hour || 0) * 60);
        return `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`;
      }

      function syncHour() {
        const row = node('weather-year-hour-row');
        const slider = node('weather-year-hour');
        const shown = layerHourly();
        if (row) row.hidden = !shown;
        if (slider) {
          slider.max = String(dayHours());
          if (Number(year.hour || 0) > dayHours()) year.hour = 0;
          slider.value = String(year.hour || 0);
        }
        const output = node('weather-year-hour-value');
        if (output) output.textContent = clockWords(year.hour || 0);
      }

      function changeHour(event) {
        year.hour = Math.max(0, Math.min(dayHours(), Number(event?.target?.value ?? node('weather-year-hour')?.value) || 0));
        syncHour();
        showFrame();
        broadcast();
      }

      function iceEnabled() {
        return Boolean(node('weather-year-ice')?.checked);
      }

      function frameUrl(layer, step) {
        return worldPath(`/frame?layer=${encodeURIComponent(layer)}`
          + `&step=${step}&steps=${year.steps}&ice=${iceEnabled() ? 1 : 0}` + faceQuery() + hourQuery(layer) + revisionQuery());
      }

      /* The face of a disc the frame is drawn on (world/disc_sheet.py). */
      function faceQuery() {
        const disc = openDisc();
        return disc ? `&disc=${disc.face || 'front'}` : '';
      }

      function revisionQuery() {
        return year.index?.source_revision ? `&revision=${encodeURIComponent(year.index.source_revision)}` : '';
      }

      function frameImage(layer, step) {
        const key = frameKey(layer, step);
        let entry = year.frames.get(key);
        if (entry) return entry;
        const image = createImage();
        if (!image) return null;
        entry = { image, ready: false, layer, step, hour: layerHour(layer), key };
        entry.loaded = new Promise(resolve => { entry.settle = resolve; });
        const version = loadVersion, worldId = year.worldId;
        year.frames.set(key, entry);
        // Retain at most one 48-frame season cycle; visiting new diagnostic
        // layers must not retain every decoded frame of every old layer.
        while (year.frames.size > 48) year.frames.delete(year.frames.keys().next().value);
        image.onload = () => {
          entry.settle(true);
          if (!currentWorld(version, worldId) || year.frames.get(key) !== entry) return;
          entry.ready = true;
          if (entry.layer === year.layer && entry.step === displayStep()
            && entry.hour === layerHour() && entry.key === frameKey(layer, step)) drawFrame(entry);
        };
        image.onerror = () => {
          entry.settle(false);
          if (!currentWorld(version, worldId) || year.frames.get(key) !== entry) return;
          loadVersion += 1;
          eventsVersion += 1;
          clearYear();
          const date = node('weather-year-date');
          if (date) date.textContent = t('Weather playback unavailable.');
          const note = node('weather-year-note');
          if (note) note.textContent = t('Weather frame unavailable. Reopen Weather Year to refresh its saved inputs.');
        };
        image.src = frameUrl(layer, step);
        return entry;
      }

      function layerMoves() {
        const spec = (year.index?.layers || []).find(row => row.id === year.layer);
        return !(spec && spec.moves === false);
      }

      /* A still layer (tidal range) has one frame, whatever the slider says. */
      function displayStep() {
        return layerMoves() ? year.step : 0;
      }

      function preloadFrames() {
        // A disc's own map plays its year; its frames are drawn for a film
        // or a season map (holdFrames), not while the map plays.
        if (!year.index || openDisc()) return;
        const count = layerMoves() ? year.steps : 1;
        for (let step = 0; step < count; step += 1) frameImage(year.layer, step);
      }

      function showFrame() {
        if (!year.index) return;
        syncMapLayer();
        if (openDisc()) {
          sizeRadar();
          const held = year.frames.get(frameKey(year.layer, displayStep()));
          if (held?.ready) drawFrame(held); else clearFrame();
          return;
        }
        const entry = frameImage(year.layer, displayStep());
        if (entry?.ready) drawFrame(entry);
        else clearFrame();
      }

      function clearFrame() {
        const canvas = node('weather-year-canvas');
        const ctx = canvas?.getContext?.('2d');
        if (ctx) ctx.clearRect(0, 0, canvas.width, canvas.height);
      }

      function drawFrame(entry) {
        const canvas = node('weather-year-canvas');
        const ctx = canvas?.getContext?.('2d');
        if (!ctx) return;
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(entry.image, 0, 0, canvas.width, canvas.height);
      }

      // ---- vectors and particles ----------------------------------------

      function vectorKey(kind, step) {
        return kind === 'current' ? 'current' : `${kind === 'cloud' ? 'wind' : kind}:${year.steps}:${step}`;
      }

      async function fetchVectors(kind, step) {
        const key = vectorKey(kind, step);
        if (year.vectors.has(key)) return year.vectors.get(key);
        const worldId = year.worldId;
        const version = loadVersion;
        const pending = (async () => {
          const response = await request(worldPath(
            `/vectors?kind=${kind}&step=${step}&steps=${year.steps}` + revisionQuery()));
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || `could not read ${kind}`);
          return data;
        })();
        year.vectors.set(key, pending);
        try {
          const data = await pending;
          if (currentWorld(version, worldId)) year.vectors.set(key, data);
          return data;
        } catch (error) {
          if (currentWorld(version, worldId) && year.vectors.get(key) === pending) year.vectors.delete(key);
          throw error;
        }
      }

      function loadedVectors(kind, step) {
        const value = year.vectors.get(vectorKey(kind, step));
        return value && typeof value.then !== 'function' ? value : null;
      }

      function ensureVectors() {
        if (!year.index) return;
        if (node('weather-year-wind')?.checked || node('weather-year-cloud')?.checked) {
          fetchVectors('wind', year.step).catch(() => {});
          fetchVectors('wind', nextStep(year.step, year.steps)).catch(() => {});
        }
        if (node('weather-year-currents')?.checked) {
          fetchVectors('current', 0).catch(() => {});
        }
        if (node('weather-year-drift')?.checked) fetchVectors('ice_drift', year.step).catch(() => {});
      }

      function seedParticle(kind, field) {
        const recipe = PARTICLES[kind];
        for (let attempt = 0; attempt < 12; attempt += 1) {
          const x = Math.random() * field.cols;
          const y = Math.random() * field.rows;
          if (recipe.seaOnly && field.sea) {
            const row = Math.min(field.rows - 1, Math.floor(y));
            const col = Math.min(field.cols - 1, Math.floor(x));
            if (!field.sea[row][col]) continue;
          }
          return { x, y, px: x, py: y, age: Math.floor(Math.random() * recipe.maxAge) };
        }
        return { x: 0, y: 0, px: 0, py: 0, age: recipe.maxAge };
      }

      function particlesFor(kind, field) {
        const recipe = PARTICLES[kind];
        let list = year.particles[kind];
        if (list.length !== recipe.count) {
          list = Array.from({ length: recipe.count }, () => seedParticle(kind, field));
          year.particles[kind] = list;
        }
        return list;
      }

      function advanceParticle(particle, kind, field) {
        const recipe = PARTICLES[kind];
        const reference = field.speed_reference || 1;
        const u = sampleField(field.u, field.rows, field.cols, particle.x, particle.y);
        const v = sampleField(field.v, field.rows, field.cols, particle.x, particle.y);
        const scale = (recipe.speed * field.cols) / 144;
        particle.px = particle.x;
        particle.py = particle.y;
        particle.x += (u / reference) * scale;
        particle.y -= (v / reference) * scale;
        particle.age += 1;
        const offGrid = particle.y < 0 || particle.y >= field.rows;
        let onLand = false;
        if (recipe.seaOnly && field.sea) {
          const row = Math.min(field.rows - 1, Math.max(0, Math.floor(particle.y)));
          const col = ((Math.floor(particle.x) % field.cols) + field.cols) % field.cols;
          onLand = !field.sea[row][col];
        }
        if (particle.age >= recipe.maxAge || offGrid || onLand) {
          Object.assign(particle, seedParticle(kind, field), { age: 0 });
          particle.px = particle.x;
          particle.py = particle.y;
          return false;
        }
        if (particle.x < 0) { particle.x += field.cols; particle.px += field.cols; }
        if (particle.x >= field.cols) { particle.x -= field.cols; particle.px -= field.cols; }
        return true;
      }

      function drawParticles(ctx, kind, field, canvas, map = null) {
        const recipe = PARTICLES[kind];
        const list = particlesFor(kind, field);
        const sx = canvas.width / field.cols;
        const sy = canvas.height / field.rows;
        ctx.strokeStyle = recipe.colour;
        ctx.lineWidth = recipe.width * Math.max(1, canvas.width / 720);
        ctx.beginPath();
        // The same particles on the World map, through its lens.
        const mapCtx = kind === 'cloud' ? null : map?.getContext?.('2d');
        if (mapCtx) {
          mapCtx.strokeStyle = recipe.colour;
          mapCtx.lineWidth = recipe.width * Math.max(1, map.width / 1440);
          mapCtx.beginPath();
        }
        list.forEach(particle => {
          if (!advanceParticle(particle, kind, field)) return;
          if (Math.abs(particle.x - particle.px) > field.cols / 2) return; // wrapped
          if (kind === 'cloud') {
            const density=field.cloud ? sampleField(field.cloud,field.rows,field.cols,particle.x,particle.y):0;
            if(density>.1){ctx.fillStyle=`rgba(240,245,255,${Math.min(.4,density*.4)})`;ctx.beginPath();ctx.arc?.(particle.x*sx,particle.y*sy,4+8*density,0,2*Math.PI);ctx.fill();}
            return;
          }
          ctx.moveTo(particle.px * sx, particle.py * sy);
          ctx.lineTo(particle.x * sx, particle.y * sy);
          if (mapCtx) {
            const from = map.project(90 - particle.py * 180 / field.rows, particle.px * 360 / field.cols - 180);
            const to = map.project(90 - particle.y * 180 / field.rows, particle.x * 360 / field.cols - 180);
            // Not over a butterfly's or the icosahedron's cut, however narrow.
            const torn = win?.AtlasMapProjection?.activeTears?.(particle.px * 360 / field.cols - 180,
              90 - particle.py * 180 / field.rows, particle.x * 360 / field.cols - 180, 90 - particle.y * 180 / field.rows);
            if (Math.abs(to[0] - from[0]) < fullWidth(map) / 8 && !torn) {
              mapCtx.moveTo(from[0], from[1]);
              mapCtx.lineTo(to[0], to[1]);
            }
          }
        });
        if (kind !== 'cloud') ctx.stroke();
        if (mapCtx) mapCtx.stroke();
      }

      /* A disc's particles live on its own plane, km from the hub, and drift
         by the wind or current under them turned from the hidden globe's
         north and east onto it. */
      function setAdrift(kind, field, canvas) {
        const recipe = PARTICLES[kind];
        const rim = Number(canvas.disc.rim_km);
        const particle = { x: 0, y: 0, age: Math.floor(Math.random() * recipe.maxAge) };
        for (let attempt = 0; attempt < 12; attempt += 1) {
          const reach = rim * Math.sqrt(Math.random());
          const turn = 2 * Math.PI * Math.random();
          particle.x = reach * Math.cos(turn);
          particle.y = reach * Math.sin(turn);
          if (!recipe.seaOnly || !field.sea || overSea(field, canvas.disc, particle)) return particle;
        }
        return particle;
      }

      function gridAt(field, disc, particle) {
        const at = discSheet().placeAt(disc, particle.x, particle.y);
        return { x: (at.lon + 180) / 360 * field.cols, y: (90 - at.lat) / 180 * field.rows };
      }

      function overSea(field, disc, particle) {
        const at = gridAt(field, disc, particle);
        const row = Math.min(field.rows - 1, Math.max(0, Math.floor(at.y)));
        return Boolean(field.sea[row][Math.min(field.cols - 1, Math.max(0, Math.floor(at.x)))]);
      }

      function drawAdrift(ctx, kind, field, canvas) {
        const recipe = PARTICLES[kind];
        const disc = canvas.disc;
        const rim = Number(disc.rim_km);
        const [hub, scale] = [canvas.width / 2, canvas.kmPx];
        year.adrift ||= {};
        const list = year.adrift[kind] ||= Array.from({ length: recipe.count }, () => setAdrift(kind, field, canvas));
        // Five of the panel's pixels for each step of a cell, as on a sheet.
        const pace = recipe.speed * 5 * (canvas.width / CANVAS_WIDTH) / scale / (field.speed_reference || 1);
        ctx.strokeStyle = recipe.colour;
        ctx.lineWidth = recipe.width * Math.max(1, canvas.width / 720);
        ctx.beginPath();
        list.forEach(particle => {
          const at = gridAt(field, disc, particle);
          const u = sampleField(field.u, field.rows, field.cols, at.x, at.y);
          const v = sampleField(field.v, field.rows, field.cols, at.x, at.y);
          // North is toward the front's hub and away from the back's; east is
          // a quarter turn clockwise of it.
          const reach = Math.hypot(particle.x, particle.y) || 1;
          const inward = disc.face === 'back' ? 1 : -1;
          const north = [inward * particle.x / reach, inward * particle.y / reach];
          const from = [particle.x, particle.y];
          particle.x += (v * north[0] + u * north[1]) * pace;
          particle.y += (v * north[1] - u * north[0]) * pace;
          particle.age += 1;
          if (particle.age >= recipe.maxAge || Math.hypot(particle.x, particle.y) > rim
            || (recipe.seaOnly && field.sea && !overSea(field, disc, particle))) {
            Object.assign(particle, setAdrift(kind, field, canvas), { age: 0 });
            return;
          }
          const [x, y] = [hub + particle.x * scale, hub - particle.y * scale];
          if (kind === 'cloud') {
            const density = field.cloud ? sampleField(field.cloud, field.rows, field.cols, at.x, at.y) : 0;
            if (density > 0.1) {
              ctx.fillStyle = `rgba(240,245,255,${Math.min(0.4, density * 0.4)})`;
              ctx.beginPath();
              ctx.arc?.(x, y, 4 + 8 * density, 0, 2 * Math.PI);
              ctx.fill();
            }
            return;
          }
          ctx.moveTo(hub + from[0] * scale, hub - from[1] * scale);
          ctx.lineTo(x, y);
        });
        if (kind !== 'cloud') ctx.stroke();
      }

      function activeOverlays() {
        const kinds = [];
        if (node('weather-year-wind')?.checked) kinds.push('wind');
        if (node('weather-year-cloud')?.checked) kinds.push('cloud');
        if (node('weather-year-drift')?.checked) kinds.push('ice_drift');
        if (node('weather-year-currents')?.checked) kinds.push('current');
        return kinds;
      }

      function tick() {
        year.animation = null;
        if (!initialized || !isOpen() || doc.hidden) return;
        const canvas = node('weather-year-particles');
        const ctx = canvas?.getContext?.('2d');
        const kinds = activeOverlays();
        // A disc's map plays the year itself; the panel's picture is filmed only.
        if (!ctx || !kinds.length || (canvas.disc && !year.recording)) {
          if (ctx) ctx.clearRect(0, 0, canvas.width, canvas.height);
          return;
        }
        const fade = Math.max(...kinds.map(kind => PARTICLES[kind].fade));
        const map = mapCanvas('particles');
        for (const [target, surface] of [[ctx, canvas], [map?.getContext?.('2d'), map]]) {
          if (!target) continue;
          target.globalCompositeOperation = 'destination-out';
          target.fillStyle = `rgba(0, 0, 0, ${fade})`;
          target.fillRect(0, 0, surface.width, surface.height);
          target.globalCompositeOperation = 'source-over';
        }
        kinds.forEach(kind => {
          const field = loadedVectors(kind, year.step);
          if (!field) return;
          if (canvas.disc) inRim(ctx, canvas, () => drawAdrift(ctx, kind, field, canvas));
          else drawParticles(ctx, kind, field, canvas, map);
        });
        startAnimation();
      }

      function startAnimation() {
        if (year.animation !== null || !isOpen() || doc.hidden) return;
        const raf = win?.requestAnimationFrame;
        if (typeof raf !== 'function') return;
        year.animation = raf.call(win, tick);
      }

      function stopAnimation() {
        if (year.animation !== null && typeof win?.cancelAnimationFrame === 'function') {
          win.cancelAnimationFrame(year.animation);
        }
        year.animation = null;
        const canvas = node('weather-year-particles');
        canvas?.getContext?.('2d')?.clearRect(0, 0, canvas.width, canvas.height);
        const map = mapCanvas('particles');
        map?.getContext?.('2d')?.clearRect(0, 0, map.width, map.height);
      }

      // ---- readouts --------------------------------------------------------

      function renderDate() {
        const host = node('weather-year-date');
        const date = year.index?.dates?.[year.step];
        if (!host || !date) return;
        if (year.index.stale) {
          host.textContent = t('The climate has changed. Reopen Weather year to update playback.');
          return;
        }
        const civil = year.civil?.dates?.[year.step];
        // In a culture's calendar its date leads, with its festivals and
        // the world's own day after it.
        const parts = civil
          ? [`<strong>${escapeHtml(civil.long ? say(civil.i18n?.long, civil.long) : say(civil.i18n?.text, civil.text))}</strong>`,
            ...(civil.leap_month ? [escapeHtml(t('leap month'))] : []),
            ...(civil.festivals || []).map(name => escapeHtml(name)),
            escapeHtml(say(date.i18n?.label, date.label))]
          : [`<strong>${escapeHtml(say(date.i18n?.label, date.label))}</strong>`];
        if (!civil) parts.unshift(escapeHtml(t('Model climate year')));
        else if (year.civil.year != null) parts.push(escapeHtml(t('Year {year}', {year: year.civil.year})));
        if (year.civil?.error) parts.push(escapeHtml(year.civil.error));
        // A disc has no southern half: its other face, when it has one.
        if (date.southern_season && date.seasons_at) {
          if (date.seasons_at === 'front') {
            parts.push(escapeHtml(t('{season} on the back', { season: t((date.by_light ? LIGHT_SEASONS : {})[date.southern_season] || date.southern_season) })));
          }
        } else if (date.southern_season) parts.push(escapeHtml(southernSeasonWord(date.southern_season, date.by_light)));
        const moon = moonPhaseName(date.moon_phase);
        if (moon) parts.push(escapeHtml(moon));
        // Which of the climate's four worked-out moments the weather is
        // read from, said as the season, not as the solver's word.
        const [first, second] = (date.solved_seasons || []).map(solvedSeasonWord);
        if (first) parts.push(`<em>${escapeHtml(date.solved
          ? t('the weather of {season}', { season: first || '' })
          : t('weather between {first} and {second}', { first: first || '', second: second || '' }))}</em>`);
        host.innerHTML = parts.join(' · ');
      }

      async function downloadWindMap(button) {
        const worldId = year.worldId;
        if (year.layer !== 'wind_map' || !year.index) return;
        const format = button.dataset.windExport;
        const params = new URLSearchParams({
          layer: year.layer, step: String(displayStep()), steps: String(year.steps),
          ice: iceEnabled() ? '1' : '0', format,
          lang: globalThis.__atlasInterfaceLanguage?.language?.() || 'en',
        });
        if (year.index.source_revision) params.set('revision', year.index.source_revision);
        const disc = openDisc();
        if (disc) {
          // The face shown, as a picture; the other form is a whole globe's sheet.
          params.delete('format');
          params.set('disc', disc.face || 'front');
        }
        const status = node('weather-year-wind-export-status');
        button.disabled = true;
        status.textContent = t('Drawing the wind map');
        try {
          const response = await request(worldPath(`/frame?${params}`));
          if (!response.ok) {
            const problem = await response.json().catch(() => ({}));
            throw Error(say(problem.i18n?.error, problem.error) || t('The wind map could not be drawn.'));
          }
          const blob = await response.blob();
          if (worldId !== year.worldId || !status.isConnected) return;
          const url = win.URL.createObjectURL(blob);
          const link = doc.createElement('a');
          link.href = url;
          link.download = `${t('wind-map')}${disc?.face ? `-${disc.face}` : ''}.${format}`;
          link.click();
          win.setTimeout(() => win.URL.revokeObjectURL(url), 1000);
          status.textContent = t('Wind map downloaded.');
        } catch (error) {
          status.textContent = error.message || t('The wind map could not be drawn.');
        } finally {
          button.disabled = false;
        }
      }

      function layerValue(value, symbol) {
        const kind = Units.kindForMetricUnit(symbol);
        const digits = Math.abs(value) >= 100 ? 0 : 1;
        if (kind) return measure(kind, value, digits);
        const unit = symbol && symbol !== 'rel' && symbol !== 'index' ? ` ${t(symbol)}` : '';
        return `${decimalText(unsignedZero(Number(value).toFixed(digits)))}${unit}`;
      }

      function renderLegend() {
        const host = node('weather-year-legend');
        const spec = (year.index?.layers || []).find(row => row.id === year.layer);
        if (!host || !spec) return;
        if (spec.id === 'wind_map') {
          host.innerHTML = `<ul class="weather-wind-legend">${spec.key.map(row => {
            const symbol = row.id === 'pressure' ? 'H / L' : row.id === 'itcz' ? '– –' : '→';
            return `<li><span aria-hidden="true" style="--wind-key:${escapeHtml(row.colour)}">${symbol}</span>
              ${escapeHtml(say(row.i18n?.label, row.label))}</li>`;
          }).join('')}</ul>
          <p class="side-note weather-wind-note">${escapeHtml(say(spec.i18n?.note, spec.note))}</p>
          <div class="weather-year-row weather-wind-export">
            <button type="button" class="btn btn-ghost btn-sm" data-tip="The wind map downloads as PNG or SVG." data-wind-export="png">${escapeHtml(t('Export PNG'))}</button>
            ${openDisc() ? `<span class="side-note">${escapeHtml(t('A disc’s wind map is a picture; the SVG draws a whole globe.'))}</span>`
              : `<button type="button" class="btn btn-ghost btn-sm" data-tip="The wind map downloads as PNG or SVG." data-wind-export="svg">${escapeHtml(t('Export SVG'))}</button>`}
            <span id="weather-year-wind-export-status" class="side-note" role="status"></span>
          </div>`;
          return;
        }
        host.innerHTML = `<span>${escapeHtml(layerValue(spec.min, spec.unit))}</span>`
          + `<span class="weather-year-ramp" style="background:${escapeHtml(legendGradient(spec.stops))}"></span>`
          + `<span>${escapeHtml(layerValue(spec.max, spec.unit))}</span>`
          + `<span class="side-note" style="grid-column: 1 / -1">${escapeHtml(say(spec.i18n?.note, spec.note || ''))}</span>`;
      }

      /* The shown layer's numbers for a step (frame?values=1), for the
         reading at the pointer; read once a step is hovered. */
      function layerValues() {
        const key = `${year.layer}:${year.steps}:${displayStep()}:${layerHour()}`;
        const kept = year.values.get(key);
        if (kept) return kept.data;
        const entry = { data: null };
        year.values.set(key, entry);
        const worldId = year.worldId;
        const params = new URLSearchParams({ layer: year.layer, step: String(displayStep()),
          steps: String(year.steps), values: '1' });
        if (layerHourly()) params.set('hour', String(layerHour()));
        if (year.index?.source_revision) params.set('revision', year.index.source_revision);
        Promise.resolve(request?.(worldPath(`/frame?${params}`)))
          .then(response => (response?.ok ? response.json() : null))
          .then(data => { if (year.worldId === worldId) entry.data = data; })
          .catch(() => { year.values.delete(key); });
        return null;
      }

      /* The layer's value at a point in the key's own unit, or ''. */
      function layerReading(lat, lon) {
        const data = layerValues();
        if (!data?.rows) return '';
        const row = Math.min(data.rows - 1, Math.max(0, Math.floor((90 - lat) / 180 * data.rows)));
        const col = Math.min(data.cols - 1, Math.max(0, Math.floor(((lon + 180) % 360 + 360) % 360 / 360 * data.cols)));
        const value = data.values[row * data.cols + col];
        if (value === null || value === undefined) return '';
        const spec = (year.index?.layers || []).find(row => row.id === year.layer);
        const label = say(spec?.i18n?.label, spec?.label || year.layer);
        let reading = `${label} ${layerValue(value, data.unit)}`;
        if (Array.isArray(data.anomaly)) {
          const anomaly = data.anomaly[row * data.cols + col];
          if (anomaly !== null && anomaly !== undefined) {
            reading += ` · ${t('anomaly {value}', { value: layerValue(anomaly, data.anomaly_unit || 'C') })}`;
          }
        }
        return reading;
      }

      /* With the weather on the World map, the pointer reads it there, as
         Windy's picker does: the layer's value and the wind at that place. */
      function mapReading(event) {
        const chip = mapReadingChip();
        const plate = onMapWanted() ? mapPlate() : null;
        const image = node('active-map-img');
        if (!chip) return;
        if (!plate || !image || node('map-weather-layer')?.classList.contains('hidden')) { chip.hidden = true; return; }
        const box = node('map-weather-layer').getBoundingClientRect();
        const fx = (event.clientX - box.left) / box.width;
        const fy = (event.clientY - box.top) / box.height;
        const lens = win?.AtlasMapProjection;
        const at = fx >= 0 && fx <= 1 && fy >= 0 && fy <= 1
          ? (lens?.activeFromFraction?.(fx, fy) || { lat: 90 - fy * 180, lon: fx * 360 - 180 }) : null;
        if (!at) { chip.hidden = true; return; }
        const parts = [layerReading(at.lat, at.lon)];
        const wind = loadedVectors('wind', year.step);
        if (wind && node('weather-year-wind')?.checked) {
          const x = ((at.lon + 180) / 360) * wind.cols;
          const y = ((90 - at.lat) / 180) * wind.rows;
          const u = sampleField(wind.u, wind.rows, wind.cols, x, y);
          const v = sampleField(wind.v, wind.rows, wind.cols, x, y);
          parts.push(t('wind {speed} toward {compass}', {
            speed: measure('wind-ms', Math.hypot(u, v), 1, { fixed: true }), compass: compassWord(compassFrom(u, v)) }));
        }
        const text = parts.filter(Boolean).join(' · ');
        if (!text) { chip.hidden = true; return; }
        const stage = node('map-viewport').getBoundingClientRect();
        chip.textContent = text;
        chip.style.left = `${event.clientX - stage.left + 14}px`;
        chip.style.top = `${event.clientY - stage.top + 14}px`;
        chip.hidden = false;
      }

      function mapReadingChip() {
        let chip = node('map-weather-reading');
        const viewport = node('map-viewport');
        if (chip || !viewport || typeof doc.createElement !== 'function') return chip;
        chip = doc.createElement('div');
        chip.id = 'map-weather-reading';
        chip.className = 'map-weather-reading';
        chip.setAttribute('role', 'status');
        chip.hidden = true;
        viewport.appendChild(chip);
        return chip;
      }

      function renderReading(event) {
        const host = node('weather-year-reading');
        const canvas = node('weather-year-canvas');
        if (!host || !canvas || !year.index) return;
        const rect = canvas.getBoundingClientRect?.();
        if (!rect || !rect.width || !rect.height) return;
        const fx = (event.clientX - rect.left) / rect.width;
        const fy = (event.clientY - rect.top) / rect.height;
        if (fx < 0 || fx > 1 || fy < 0 || fy > 1) { host.classList.add('hidden'); return; }
        const lat = 90 - fy * 180;
        const lon = fx * 360 - 180;
        const parts = [`${decimalText(Math.abs(lat).toFixed(1))}°${compassWord(lat >= 0 ? 'N' : 'S')} `
          + `${decimalText(Math.abs(lon).toFixed(1))}°${compassWord(lon >= 0 ? 'E' : 'W')}`];
        const value = layerReading(lat, lon);
        if (value) parts.push(value);
        const wind = loadedVectors('wind', year.step);
        if (wind && node('weather-year-wind')?.checked) {
          const x = fx * wind.cols;
          const y = fy * wind.rows;
          const u = sampleField(wind.u, wind.rows, wind.cols, x, y);
          const v = sampleField(wind.v, wind.rows, wind.cols, x, y);
          parts.push(t('wind {speed} toward {compass}', {
            speed: measure('wind-ms', Math.hypot(u, v), 1, { fixed: true }), compass: compassWord(compassFrom(u, v)) }));
        }
        const current = loadedVectors('current', 0);
        if (current && node('weather-year-currents')?.checked) {
          const x = fx * current.cols;
          const y = fy * current.rows;
          const row = Math.min(current.rows - 1, Math.floor(y));
          const col = Math.min(current.cols - 1, Math.floor(x));
          if (!current.sea || current.sea[row][col]) {
            const u = sampleField(current.u, current.rows, current.cols, x, y);
            const v = sampleField(current.v, current.rows, current.cols, x, y);
            parts.push(t('current strength {strength} relative toward {compass}', {
              strength: decimalText(Math.hypot(u, v).toFixed(2)), compass: compassWord(compassFrom(u, v)) }));
          }
        }
        const extremes = extremeReading(fx, fy);
        if (extremes) parts.push(extremes);
        host.textContent = parts.join(' · ');
        host.classList.remove('hidden');
      }

      /* The extremes layer's own reading at the pointer, from the year's
         thinned grid of per-place extremes. */
      function extremeReading(fx, fy) {
        const which = EXTREME_READINGS[year.layer];
        const grid = year.events?.extremes?.grid;
        if (!which || !grid?.rows) return '';
        const row = Math.min(grid.rows - 1, Math.floor(fy * grid.rows));
        const col = Math.min(grid.cols - 1, Math.floor(fx * grid.cols));
        if (which === 'heat') {
          const days = grid.heatwave_days?.[row]?.[col];
          if (days === null || days === undefined) return '';
          return t('heatwaves {days} {days|one:day|other:days} a year, peak {temperature}', {
            days, temperature: measure('temperature-c', grid.heatwave_peak_c?.[row]?.[col]) });
        }
        const yearly = grid.gust_1yr_ms?.[row]?.[col];
        if (yearly === null || yearly === undefined) return '';
        return t('gusts {yearly} a year, {decade} a decade', {
          yearly: measure('wind-ms', yearly), decade: measure('wind-ms', grid.gust_10yr_ms?.[row]?.[col]) });
      }

      // ---- transport -------------------------------------------------------

      /* The shared date (shared-helpers.js shareWorldDate): the step nearest
         a day of the year, and this step's day told to the Sky window and
         the Satellite look when the author moves it. */
      function stepNearDay(day) {
        if (day == null || !year.index?.dates?.length) return -1;
        return Helpers?.nearestDay?.(year.index.dates.map(date => date.day_of_year), Number(day),
          Number(year.index.calendar?.year_days) || 0) ?? -1;
      }
      function shareStep() {
        const day = year.index?.dates?.[year.step]?.day_of_year;
        if (day != null) Helpers?.shareWorldDate?.(doc, year.worldId, day, 'weather');
      }
      function followSharedDate(event) {
        const detail = event?.detail || {};
        if (detail.source === 'weather' || detail.worldId !== year.worldId || !isOpen()
          || year.playing || year.recording) return;
        const step = stepNearDay(detail.day);
        if (step >= 0 && step !== year.step) setStep(step);
      }

      function setStep(step) {
        if (!year.index) return;
        year.step = ((Number(step) % year.steps) + year.steps) % year.steps;
        const slider = node('weather-year-step');
        if (slider && Number(slider.value) !== year.step) slider.value = String(year.step);
        renderDate();
        showFrame();
        ensureVectors();
        drawStorms();
        renderLog();
      }

      async function checkPlaybackSource() {
        // Cached frames never revisit the server, even after a rebuild.
        const index = year.index;
        if (!index?.source_revision) return;
        try {
          const response = await request(worldPath(`?steps=${year.steps}`));
          if (!response.ok) return;
          const current = await response.json();
          if (!isOpen() || index !== year.index || current.source_revision === index.source_revision) return;
          pause();
          index.stale = true;
          renderDate();
        } catch (_) { /* A failed check alone does not establish staleness. */ }
      }

      function play() {
        if (!year.index || year.playing) return;
        if (year.index.stale) return;
        checkPlaybackSource();
        year.playing = true;
        node('btn-weather-year-play')?.setAttribute('aria-pressed', 'true');
        const button = node('btn-weather-year-play');
        if (button) button.textContent = t('Pause');
        schedulePlay();
      }

      function schedulePlay() {
        const delay = Number(node('weather-year-speed')?.value || 800) || 800;
        const timer = win?.setTimeout || (typeof setTimeout === 'function' ? setTimeout : null);
        if (!timer) return;
        year.playTimer = timer(() => {
          year.playTimer = null;
          if (!year.playing || !isOpen()) { pause(); return; }
          if (layerHourly()) {
            // An hourly layer plays through the day half an hour at a time
            // (the day model's own step), then on into the next day.
            const next = Number(year.hour || 0) + 0.5;
            year.hour = next >= dayHours() ? 0 : next;
            syncHour();
            if (next >= dayHours()) setStep(nextStep(year.step, year.steps));
            else { showFrame(); broadcast(); }
          } else {
            setStep(nextStep(year.step, year.steps));
          }
          schedulePlay();
        }, delay);
      }

      function pause() {
        year.playing = false;
        if (year.playTimer !== null) {
          const clear = win?.clearTimeout || (typeof clearTimeout === 'function' ? clearTimeout : null);
          if (clear) clear(year.playTimer);
          year.playTimer = null;
        }
        const button = node('btn-weather-year-play');
        button?.setAttribute('aria-pressed', 'false');
        if (button) button.textContent = t('Play');
      }

      function togglePlay() {
        if (year.playing) pause(); else play();
      }

      function changeLayer() {
        year.layer = node('weather-year-layer')?.value || year.layer;
        syncHour();
        renderLegend();
        preloadFrames();
        showFrame();
        broadcast();
      }

      function changeIce() {
        preloadFrames();
        showFrame();
        broadcast();
      }

      function changeOverlays() {
        year.particles.wind = [];
        year.particles.current = [];
        year.particles.ice_drift = []; year.particles.cloud = [];
        year.adrift = {};
        ensureVectors();
        startAnimation();
      }

      // ---- lifecycle ---------------------------------------------------------

      function open() {
        const panel = node('weather-year-panel');
        const toggle = node('btn-weather-year');
        panel?.classList.remove('hidden');
        toggle?.setAttribute('aria-pressed', 'true');
        load();
      }

      /* The radar was a strip a third of a drawer wide; a tester asked to
         "make it larger / pop-out so I can get a better look". Enlarged, the
         panel floats over the map with its controls, and the three canvases
         draw at twice the resolution so the bigger picture stays sharp. */
      const RADAR_WIDTH = 720;
      /* The panel's picture has the world's own proportions: a globe's sheet
         is two by one, a flat world's as wide as it is (a ring is long). */
      function sizeRadar() {
        const disc = openDisc();
        const [wide, high] = disc ? [1, 1] : year.index?.sheet_km || [2, 1];
        const scale = node('weather-year-panel')?.classList.contains('is-enlarged') ? 2 : 1;
        const width = RADAR_WIDTH * scale;
        const height = Math.max(60 * scale, Math.round(width * high / wide));
        const stage = node('weather-year-stage');
        if (stage?.style) stage.style.aspectRatio = `${width} / ${height}`;
        // A disc's own map plays the year; the whole of the globe it is drawn
        // from is not a picture of the disc.
        for (const id of ['weather-year-stage', 'btn-weather-year-enlarge']) {
          if (node(id)) node(id).hidden = Boolean(disc);
        }
        for (const id of ['weather-year-canvas', 'weather-year-particles', 'weather-year-storms']) {
          const canvas = node(id);
          if (!canvas) continue;
          if (canvas.width !== width || canvas.height !== height) {
            canvas.width = width;
            canvas.height = height;
          }
          if ((canvas.disc?.face || '') !== (disc?.face || '')) year.adrift = {};
          layOnDisc(canvas, disc);
        }
      }
      function setEnlarged(on) {
        const panel = node('weather-year-panel');
        const button = node('btn-weather-year-enlarge');
        if (!panel) return;
        const enlarged = Boolean(on);
        if (panel.classList.contains('is-enlarged') === enlarged) return;
        panel.classList.toggle('is-enlarged', enlarged);
        button?.setAttribute('aria-pressed', String(enlarged));
        if (button) {
          button.textContent = enlarged ? t('Shrink') : t('Enlarge');
          button.setAttribute('aria-label', enlarged
            ? t('Return the weather map to the panel') : t('Enlarge the weather map'));
        }
        sizeRadar();
        showFrame();
        drawStorms();
        startAnimation();
      }

      function close() {
        finishRecording(true);
        hideMapLayer();
        observatory?.close();
        const panel = node('weather-year-panel');
        const toggle = node('btn-weather-year');
        pause();
        stopAnimation();
        setEnlarged(false);
        panel?.classList.add('hidden');
        toggle?.setAttribute('aria-pressed', 'false');
        broadcast();
      }

      function init() {
        if (initialized) return controller;
        const panel = node('weather-year-panel');
        const toggle = node('btn-weather-year');
        if (!panel || !toggle) return controller;
        initialized = true;
        animation.init();
        observatory?.init();
        listen(doc, 'visibilitychange', () => {
          if (doc.hidden) { pause(); stopAnimation(); } else startAnimation();
        });
        const refreshReadings = () => {
          if (panel.classList.contains('hidden')) return;
          renderLegend();
          renderSummary();
          renderLog();
          node('weather-year-reading')?.classList.add('hidden');
          const chip = node('map-weather-reading');
          if (chip) chip.hidden = true;
        };
        let displaySystem = Units.current();
        listen(win, 'atlas:preferences-changed', () => {
          if (displaySystem === Units.current()) return;
          displaySystem = Units.current();
          refreshReadings();
        });
        listen(win, 'atlas:interface-language-changed', refreshReadings);
        listen(node('btn-sky-observatory'), 'click', () => {pause();stopAnimation();observatory?.open();});
        // Day and night has its own Tools button: people looked for it there,
        // not behind the Weather drawer.
        listen(node('btn-day-night'), 'click', () => {
          pause();
          stopAnimation();
          const point = globalThis.AtlasContinentMaps?.instance?.viewCentre?.();
          observatory?.open({ layer: 'daylight', lat: point?.lat, lon: point?.lon });
        });
        // A cell's Night sky here opens the sky over that place (cell-inspector.js).
        listen(doc, 'cartovox:open-sky', event => {
          pause();
          stopAnimation();
          observatory?.open(event.detail || {});
        });
        // The Planet card's last figure opens the sky on this world beside Earth.
        listen(doc, 'click', event => {
          if (!event.target?.closest?.('[data-open-planet-earth]')) return;
          pause();
          stopAnimation();
          observatory?.open({section: 'earth'});
        });
        listen(toggle, 'click', () => {
          if (panel.classList.contains('hidden')) open(); else close();
        });
        listen(node('btn-close-weather-year'), 'click', close);
        listen(node('btn-weather-year-enlarge'), 'click', () => {
          setEnlarged(!node('weather-year-panel')?.classList.contains('is-enlarged'));
        });
        listen(panel, 'keydown', event => {
          if (event.key !== 'Escape'
              || !panel.classList.contains('is-enlarged')) return;
          event.preventDefault?.();
          event.stopPropagation?.();
          setEnlarged(false);
        });
        listen(node('weather-year-layer'), 'change', changeLayer);
        listen(node('weather-year-hour'), 'input', changeHour);
        listen(node('weather-year-legend'), 'click', event => {
          const button = event.target.closest?.('[data-wind-export]');
          if (button) downloadWindMap(button);
        });
        listen(node('weather-year-steps'), 'change', () => { pause(); load(); });
        listen(node('weather-year-calendar'), 'change', () => {
          const input = node('weather-year-calendar-year');
          if (input) input.value = '';
          loadCivilDates();
        });
        listen(node('weather-year-calendar-year'), 'change', loadCivilDates);
        listen(node('weather-year-step'), 'input', event => {
          pause();
          setStep(event.target?.value ?? node('weather-year-step')?.value);
          shareStep();
        });
        listen(doc, Helpers?.WORLD_DATE_EVENT || 'cartovox:world-date', followSharedDate);
        listen(node('btn-weather-year-play'), 'click', togglePlay);
        listen(node('weather-year-wind'), 'change', changeOverlays);
        listen(node('weather-year-currents'), 'change', changeOverlays);
        listen(node('weather-year-ice'), 'change', changeIce);
        listen(node('weather-year-cloud'), 'change', changeOverlays);
        listen(node('weather-year-drift'), 'change', changeOverlays);
        listen(node('weather-year-aurora'), 'change', drawStorms);
        listen(node('btn-weather-year-randomize'), 'click', randomize);
        listen(node('btn-weather-year-save'), 'click', () => saveSheet(false));
        listen(node('btn-weather-year-forget'), 'click', () => { forgetSheet(); });
        listen(node('weather-year-seed'), 'change', loadEvents);
        listen(node('weather-year-frequency'), 'change', loadEvents);
        listen(node('weather-year-intensity'), 'change', loadEvents);
        listen(node('weather-year-variability'), 'change', loadEvents);
        listen(node('weather-year-storms-toggle'), 'change', () => { drawStorms(); renderLog(); });
        listen(node('weather-year-season-tracks'), 'change', () => {
          // The whole year is a storm picture: turning it on shows the storms.
          const shown = node('weather-year-storms-toggle');
          if (seasonShown() && shown && !shown.checked) shown.checked = true;
          drawStorms();
          renderLog();
        });
        listen(node('btn-weather-year-season-map'), 'click', downloadSeasonMap);
        listen(node('btn-weather-year-record'), 'click', recordLoop);
        listen(node('weather-year-on-map'), 'change', () => {
          if (!node('weather-year-on-map')?.checked) hideMapLayer();
          syncMapLayer();
          startAnimation();
        });
        // A new look, projection, turn or view arrives as a new sheet
        // address; a resized stage moves the sheet's box.
        const sheet = node('active-map-img');
        listen(sheet, 'load', syncMapLayer);
        if (sheet && win?.ResizeObserver) {
          const resized = new win.ResizeObserver(() => syncMapLayer());
          resized.observe(sheet);
          ownedObservers.push(resized);
        }
        listen(win, 'resize', syncMapLayer);
        // Each pan end and zoom: the canvases are redrawn at the new scale
        // over the part of the sheet now in view.
        listen(doc, 'cartovox:map-moved', () => {
          if (node('map-weather-layer') && onMapWanted()) syncMapLayer();
        });
        listen(node('map-viewport'), 'mousemove', mapReading);
        listen(node('map-viewport'), 'mouseleave', () => { const chip = node('map-weather-reading'); if (chip) chip.hidden = true; });
        listen(node('weather-year-log'), 'click', event => {
          const button = event.target?.closest?.('button[data-event-id]');
          if (button) jumpToEvent(button.getAttribute('data-event-id'));
        });
        listen(node('weather-year-canvas'), 'mousemove', renderReading);
        listen(node('weather-year-canvas'), 'mouseleave', () => {
          node('weather-year-reading')?.classList.add('hidden');
        });
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        finishRecording(true);
        pause();
        stopAnimation();
        while (ownedObservers.length) ownedObservers.pop().disconnect();
        node('map-weather-layer')?.remove?.();
        initialized = false;
        animation.dispose();
        observatory?.dispose();
        loadVersion += 1;
        year.index = null;
        year.events = null;
        year.sheet = null;
        eventsVersion += 1;
        year.frames.clear();
        year.vectors.clear();
        while (ownedListeners.length) {
          const listener = ownedListeners.pop();
          listener.target.removeEventListener?.(
            listener.type, listener.handler, listener.options);
        }
      }

      const controller = Object.freeze({
        init,
        dispose,
        load,
        open,
        close,
        play,
        pause,
        setStep,
        loadEvents,
        randomize,
        jumpToEvent,
        saveSheet: () => saveSheet(false),
        forgetSheet: () => saveSheet(true),
        sheet: () => year.sheet,
        activeEvents: currentEvents,
        events: () => year.events,
        step: () => year.step,
        steps: () => year.steps,
        layer: () => year.layer,
        isPlaying: () => year.playing,
        isInitialized: () => initialized,
        hasYear: () => Boolean(year.index),
        snapshot: () => snapshot(),
        // Sky & planet from elsewhere: Create's moon settings open it at
        // the Sky setup's added moons.
        openSky: (options = {}) => observatory?.open(options),
      });
      return controller;
    }

    return {
      create,
      sampleField,
      moonPhaseName,
      compassFrom,
      compassWord,
      stormCategoryWord,
      nextStep,
      gridToLatLon,
      legendGradient,
      stormColour,
      categoryForWind,
      seasonTracks,
      recordingType,
      activeSpells,
      vortexLine,
      SPELL_COLOURS,
      elapsedInWindow,
      activeEvents,
      STORM_COLOURS,
      CANVAS_WIDTH,
      CANVAS_HEIGHT,
      PARTICLES,
    };
  }));
