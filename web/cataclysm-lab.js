/* CartoVox Cataclysm Lab: a supervolcano, an asteroid, a great quake or a
   rising sea played over the saved world (world/cataclysm.py).

   The author chooses what happens and clicks where; the server plays it and
   draws each frame in the map's projection, and the panel lays the frames
   over the World map under a time scrubber. Nothing changes the world until
   the author keeps the event: a dated disaster in the Chronicle (with the
   Chronicle's own Undo) and, for an impact crater or a caldera, an ordinary
   Crater edit waiting in Sculpt terrain, applied with a rebuild like any
   other. The frames export as a GIF, WebP, MP4 or WebM through the shared
   animation exporter (web/animation-exports.js). */
(function attachAtlasCataclysmLab(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCataclysmLab = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function cataclysmLabModule() {
    'use strict';
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const decimal = (value, digits) => {
      const text = Number(value).toFixed(digits);
      return globalThis.AtlasFormatting?.localDecimal?.(text) ?? text;
    };

    /* The four events and their controls; ranges match world/cataclysm.py
       CONTROLS (the server clamps whatever it is sent). A log slider moves
       through orders of magnitude. */
    const KINDS = Object.freeze([
      Object.freeze({ id: 'eruption', label: 'Supervolcano', place: true, controls: Object.freeze([
        Object.freeze({ id: 'volume_km3', label: 'Erupted volume', min: 1, max: 5000, value: 1000, log: true, unit: 'volume-km3', digits: 0 }),
      ]) }),
      Object.freeze({ id: 'impact', label: 'Asteroid', place: true, controls: Object.freeze([
        Object.freeze({ id: 'diameter_m', label: 'Asteroid diameter', min: 10, max: 20000, value: 1000, log: true, unit: 'length-m', digits: 0 }),
        Object.freeze({ id: 'velocity_kms', label: 'Speed (km/s)', min: 11, max: 72, value: 20, step: 1 }),
        Object.freeze({ id: 'angle_deg', label: 'Angle from the ground (°)', min: 15, max: 90, value: 45, step: 1 }),
      ]) }),
      Object.freeze({ id: 'megathrust', label: 'Great quake', place: true, controls: Object.freeze([
        Object.freeze({ id: 'magnitude', label: 'Magnitude', min: 7.5, max: 9.6, value: 9, step: 0.1, digits: 1 }),
      ]) }),
      Object.freeze({ id: 'flood', label: 'Rising sea', place: false, controls: Object.freeze([
        Object.freeze({ id: 'rise_m', label: 'Sea rises by', min: 1, max: 300, value: 60, step: 1, unit: 'length-m', digits: 0 }),
      ]) }),
    ]);
    const SEASONS = Object.freeze([
      ['midwinter', 'Midwinter'], ['spring', 'Spring'], ['midsummer', 'Midsummer'], ['autumn', 'Autumn']]);
    const IMPACTORS = Object.freeze([['rock', 'Stone'], ['iron', 'Iron'], ['ice', 'Ice (a comet)']]);
    const LAYERS = Object.freeze({ event: 'The event', winter: 'Volcanic winter', harvest: 'Harvest lost' });
    const PLAY_MS = 450;

    /* A log slider's 0..1000 position and the value it stands for. */
    function fromSlider(control, position) {
      if (!control.log) return Number(position);
      const low = Math.log10(control.min);
      const high = Math.log10(control.max);
      return 10 ** (low + (high - low) * Number(position) / 1000);
    }
    function toSlider(control, value) {
      if (!control.log) return Number(value);
      const low = Math.log10(control.min);
      const high = Math.log10(control.max);
      return Math.round((Math.log10(value) - low) / (high - low) * 1000);
    }
    /* A log slider's value rounded to two significant figures, as an author
       would say it ("1,200 km³", not "1,187.4"). */
    function roundValue(control, value) {
      if (!control.log) return Number(value);
      const scale = 10 ** Math.max(0, Math.floor(Math.log10(value)) - 1);
      return Math.round(value / scale) * scale;
    }

    /* The time a frame shows, in words. Exported for tests. */
    function timeLabel(unit, value) {
      const number = Number(value) || 0;
      if (unit === 'metres') return t('The sea {metres} m higher', { metres: decimal(number, 0) });
      if (unit === 'days') return t('Day {day}', { day: decimal(number, 1) });
      if (unit === 'minutes') return t('{minutes} min after the impact', { minutes: decimal(number, 0) });
      const hours = Math.floor(number);
      const minutes = Math.round((number - hours) * 60);
      return t('{hours} h {minutes} min after', { hours, minutes: String(minutes).padStart(2, '0') });
    }

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const request = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      const displayUnit = context.displayUnit || ((_kind, value) => String(value ?? ''));
      const setTimer = context.setInterval || win.setInterval?.bind(win) || setInterval;
      const clearTimer = context.clearInterval || win.clearInterval?.bind(win) || clearInterval;
      const lab = {
        kind: 'eruption',
        values: {},
        place: null,
        season: 'midsummer',
        impactor: 'rock',
        collapse: true,
        reading: null,
        event: null,
        worldId: null,
        frame: 0,
        layer: 'event',
        picking: false,
        playing: null,
      };
      KINDS.forEach(kind => kind.controls.forEach((control) => { lab.values[control.id] = control.value; }));
      const ownedListeners = [];
      let initialized = false;
      let runVersion = 0;
      let resizeObserver = null;
      const Animations = typeof module !== 'undefined' && module.exports
        ? require('./animation-exports.js') : globalThis.AtlasAnimationExports;
      const animation = Animations?.create({ document: doc, window: win, fetch: request,
        id: 'cataclysm-animation-export',
        source: () => ({ kind: 'cataclysm', world_id: state.activeWorldId || '', event: lab.event || {} }) });

      const node = id => doc.getElementById?.(id) || null;
      const kindSpec = () => KINDS.find(kind => kind.id === lab.kind) || KINDS[0];
      const ownMap = () => {
        const maps = win.AtlasContinentMaps?.instance || globalThis.AtlasContinentMaps?.instance;
        return maps?.isOpen?.() ? maps : null;
      };
      const activeSubject = () => ownMap()?.subjectKey?.() || '';

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      function status(text) {
        const host = node('cataclysm-status');
        if (host) host.textContent = text || '';
      }

      function isOpen() {
        const panel = node('cataclysm-lab-panel');
        return Boolean(panel && !panel.classList.contains('hidden'));
      }

      /* ---- the event the controls describe ---------------------------- */

      function eventQuery() {
        const spec = kindSpec();
        const event = { kind: spec.id };
        if (spec.place && lab.place) {
          event.lat = Math.round(lab.place.lat * 100) / 100;
          event.lon = Math.round(lab.place.lon * 100) / 100;
        }
        spec.controls.forEach((control) => { event[control.id] = lab.values[control.id]; });
        if (spec.id === 'eruption') {
          event.season = lab.season;
          event.collapse = lab.collapse;
        }
        if (spec.id === 'impact') event.impactor = lab.impactor;
        return event;
      }

      function eventParameters(event, extra = {}) {
        const parameters = new URLSearchParams();
        Object.entries({ ...event, ...extra }).forEach(([key, value]) => {
          parameters.set(key, typeof value === 'boolean' ? (value ? '1' : '0') : String(value));
        });
        return parameters;
      }

      /* ---- controls ---------------------------------------------------- */

      function renderKinds() {
        const host = node('cataclysm-kinds');
        if (!host) return;
        host.innerHTML = KINDS.map(kind => `<button type="button" class="cataclysm-kind" data-tip="${escapeHtml(t('Set up a {name} scenario to preview its effects on this world.', {name: t(kind.label)}))}" data-cataclysm-kind="${kind.id}"
          aria-pressed="${kind.id === lab.kind}">${escapeHtml(t(kind.label))}</button>`).join('');
      }

      function controlValueText(control, value) {
        if (control.unit) return displayUnit(control.unit, value, control.digits ?? 0);
        return decimal(value, control.digits ?? 0);
      }

      function renderControls() {
        const spec = kindSpec();
        const host = node('cataclysm-controls');
        if (!host) return;
        const rows = spec.controls.map((control) => {
          const value = lab.values[control.id];
          const position = toSlider(control, value);
          const range = control.log ? 'min="0" max="1000" step="1"'
            : `min="${control.min}" max="${control.max}" step="${control.step || 1}"`;
          return `<label class="cataclysm-control"><span>${escapeHtml(t(control.label))}</span>
            <input type="range" ${range} value="${position}" data-cataclysm-control="${control.id}">
            <output data-cataclysm-value="${control.id}">${escapeHtml(controlValueText(control, value))}</output></label>`;
        });
        if (spec.id === 'eruption') {
          rows.push(`<label class="cataclysm-control"><span>${escapeHtml(t('Season'))}</span>
            <select data-cataclysm-choice="season">${SEASONS.map(([id, label]) => `<option value="${id}"${id === lab.season ? ' selected' : ''}>${escapeHtml(t(label))}</option>`).join('')}</select></label>`);
          rows.push(`<label class="cataclysm-check"><input type="checkbox" data-cataclysm-choice="collapse"${lab.collapse ? ' checked' : ''}>
            <span>${escapeHtml(t('The summit collapses into a caldera'))}</span></label>`);
        }
        if (spec.id === 'impact') {
          rows.push(`<label class="cataclysm-control"><span>${escapeHtml(t('Made of'))}</span>
            <select data-cataclysm-choice="impactor">${IMPACTORS.map(([id, label]) => `<option value="${id}"${id === lab.impactor ? ' selected' : ''}>${escapeHtml(t(label))}</option>`).join('')}</select></label>`);
        }
        host.innerHTML = rows.join('');
        const place = node('cataclysm-place');
        if (place) place.hidden = !spec.place;
        syncPlace();
      }

      function syncPlace() {
        const lat = node('cataclysm-lat');
        const lon = node('cataclysm-lon');
        if (lat && lab.place && doc.activeElement !== lat) lat.value = decimal(lab.place.lat, 2).replace(',', '.');
        if (lon && lab.place && doc.activeElement !== lon) lon.value = decimal(lab.place.lon, 2).replace(',', '.');
        const pick = node('btn-cataclysm-pick');
        if (pick) {
          pick.setAttribute('aria-pressed', String(lab.picking));
          pick.textContent = lab.picking ? t('Click the map…') : t('Choose on the map');
        }
        const run = node('btn-cataclysm-run');
        if (run) run.disabled = kindSpec().place && !lab.place;
      }

      function handleControl(event) {
        const target = event.target;
        const id = target?.dataset?.cataclysmControl;
        if (id) {
          const control = kindSpec().controls.find(row => row.id === id);
          if (!control) return;
          const value = roundValue(control, fromSlider(control, target.value));
          lab.values[id] = value;
          const output = node('cataclysm-controls')?.querySelector?.(`[data-cataclysm-value="${id}"]`);
          if (output) output.textContent = controlValueText(control, value);
          return;
        }
        const choice = target?.dataset?.cataclysmChoice;
        if (choice === 'season') lab.season = target.value;
        if (choice === 'impactor') lab.impactor = target.value;
        if (choice === 'collapse') lab.collapse = Boolean(target.checked);
      }

      function chooseKind(event) {
        const button = event.target?.closest?.('[data-cataclysm-kind]');
        if (!button) return;
        lab.kind = button.dataset.cataclysmKind;
        renderKinds();
        renderControls();
      }

      function typedPlace() {
        const lat = Number(String(node('cataclysm-lat')?.value || '').replace(',', '.'));
        const lon = Number(String(node('cataclysm-lon')?.value || '').replace(',', '.'));
        if (!Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90) return;
        lab.place = { lat, lon: ((lon + 540) % 360) - 180 };
        syncPlace();
        drawMarker();
      }

      /* ---- choosing the place on the map ------------------------------- */

      function togglePicking() {
        lab.picking = !lab.picking;
        node('map-viewport')?.classList.toggle('is-cataclysm-picking', lab.picking);
        syncPlace();
        syncCloserLayer();
        if (lab.picking) {
          status(ownMap()
            ? t('Click where it happens on this map. Esc cancels.')
            : t('Click where it happens on the World map. Esc cancels.'));
        }
      }

      function stopPicking() {
        if (!lab.picking) return;
        lab.picking = false;
        node('map-viewport')?.classList.remove('is-cataclysm-picking');
        syncPlace();
        syncCloserLayer();
      }

      function handleCloserPlace(lat, lon) {
        if (!lab.picking || !isOpen()) return;
        lab.place = { lat: Number(lat), lon: Number(lon) };
        stopPicking();
        drawMarker();
        status(t('Chosen: {lat}°, {lon}°. Play it to see what happens.', {
          lat: decimal(lab.place.lat, 2), lon: decimal(lab.place.lon, 2) }));
      }

      function pickOnMap(event) {
        if (!lab.picking || !isOpen()) return;
        const image = node('active-map-img');
        const geometry = win.AtlasMapGeometry;
        if (!image || !geometry) return;
        if (!event.target?.closest?.('#map-container')) return;
        const frame = win.AtlasEditorBridge?.currentGeoFrame?.() || null;
        const point = geometry.pointToLatLon(geometry.geoRectForImage(image, frame),
          event.clientX, event.clientY, { slack: 1 });
        if (!point) return;
        event.preventDefault();
        event.stopPropagation();
        lab.place = { lat: point.lat, lon: point.lon };
        stopPicking();
        drawMarker();
        status(t('Chosen: {lat}°, {lon}°. Play it to see what happens.', {
          lat: decimal(point.lat, 2), lon: decimal(point.lon, 2) }));
      }

      function handleKey(event) {
        if (event.key === 'Escape' && lab.picking) {
          stopPicking();
          status('');
        }
      }

      /* ---- the overlay ------------------------------------------------- */

      function plate() {
        const image = node('active-map-img');
        const frame = win.AtlasEditorBridge?.currentGeoFrame?.() || null;
        const rect = win.AtlasMapGeometry?.geoRectInLayout?.(image, frame);
        return rect && rect.width > 0 && rect.height > 0 ? rect : null;
      }

      function overlay() {
        let layer = node('cataclysm-overlay-img');
        if (!layer) {
          layer = doc.createElement('img');
          layer.id = 'cataclysm-overlay-img';
          layer.className = 'cataclysm-overlay-img hidden';
          layer.alt = '';
          layer.decoding = 'async';
          node('map-container')?.appendChild(layer);
          listen(layer, 'load', () => {
            if (!lab.reading || lab.worldId !== state.activeWorldId) return;
            fit();
            layer.classList.remove('hidden');
          });
          listen(layer, 'error', () => {
            layer.classList.add('hidden');
            status(t('This frame could not be drawn. Play the event again to retry.'));
          });
        }
        return layer;
      }

      function marker() {
        let dot = node('cataclysm-marker');
        if (!dot) {
          dot = doc.createElement('span');
          dot.id = 'cataclysm-marker';
          dot.className = 'cataclysm-marker hidden';
          dot.setAttribute('aria-hidden', 'true');
          node('map-container')?.appendChild(dot);
        }
        return dot;
      }

      function syncCloserLayer(url = '') {
        const maps = ownMap();
        if (!maps) return;
        if (!isOpen()) {
          maps.setToolLayer?.('cataclysm', null);
          return;
        }
        const points = lab.place && kindSpec().place
          ? [{ id: 'cataclysm-origin', lat: lab.place.lat, lon: lab.place.lon, colour: '#e04f3e', radius: 6 }]
          : [];
        const activeUrl = url || (lab.reading && lab.worldId === state.activeWorldId ? frameUrl(lab.frame, true) : '');
        const spec = {};
        if (activeUrl) spec.picture = { url: activeUrl, opacity: 1 };
        if (points.length) spec.points = points;
        if (lab.picking) spec.onPlace = handleCloserPlace;
        maps.setToolLayer?.('cataclysm', Object.keys(spec).length ? spec : null);
      }

      function drawMarker() {
        if (ownMap()) {
          node('cataclysm-marker')?.classList.add('hidden');
          syncCloserLayer();
          return;
        }
        const dot = marker();
        // The plate's box last: read for a closed lab, it laid the whole
        // page out as a world opened.
        const rect = dot && lab.place && kindSpec().place && isOpen() ? plate() : null;
        const lens = win.AtlasMapProjection;
        if (!rect) {
          dot?.classList.add('hidden');
          return;
        }
        const at = lens?.activeToFraction?.(lab.place.lon, lab.place.lat)
          || { x: (lab.place.lon + 180) / 360, y: (90 - lab.place.lat) / 180 };
        if (!at || !Number.isFinite(at.x) || !Number.isFinite(at.y)) {
          dot.classList.add('hidden');
          return;
        }
        dot.style.left = `${rect.left + at.x * rect.width}px`;
        dot.style.top = `${rect.top + at.y * rect.height}px`;
        dot.classList.remove('hidden');
      }

      function fit() {
        if (ownMap()) {
          syncCloserLayer();
          return;
        }
        const layer = node('cataclysm-overlay-img');
        const rect = plate();
        if (layer && rect) {
          Object.assign(layer.style, { inset: 'auto', left: `${rect.left}px`, top: `${rect.top}px`,
            width: `${rect.width}px`, height: `${rect.height}px` });
        }
        drawMarker();
      }

      function frameUrl(index, forCloser = false) {
        const lens = win.AtlasMapProjection;
        const subject = lab.subject || activeSubject();
        const parameters = eventParameters(lab.event, {
          frame: index, layer: lab.layer,
          projection: forCloser ? 'equirectangular' : (lens?.activeId?.() || 'equirectangular'),
          centre_lon: forCloser ? 0 : (lens?.centreLongitude?.() || 0),
          ...(subject ? { subject } : {}),
        });
        return `/api/worlds/${encodeURIComponent(lab.worldId)}/cataclysm/frame?${parameters}`;
      }

      function showFrame(index) {
        if (!lab.reading || lab.worldId !== state.activeWorldId) return;
        lab.frame = Math.max(0, Math.min(lab.reading.frames - 1, Number(index) || 0));
        const scrub = node('cataclysm-frame');
        if (scrub && Number(scrub.value) !== lab.frame) scrub.value = String(lab.frame);
        const label = node('cataclysm-time');
        const text = lab.layer === 'event'
          ? timeLabel(lab.reading.unit, lab.reading.times[lab.frame])
          : lab.layer === 'winter'
            ? t('The coldest year')
            : t('The year of the worst harvest');
        if (label) label.textContent = text;
        // The scrubber says the time, not the frame's number. The label
        // beside it is not a live region: playing, it changed every fifth
        // of a second and a screen reader read every one.
        scrub?.setAttribute('aria-valuetext', text);
        if (ownMap()) {
          node('cataclysm-overlay-img')?.classList.add('hidden');
          syncCloserLayer(frameUrl(lab.frame, true));
          return;
        }
        const layer = overlay();
        const url = frameUrl(lab.frame, false);
        if (layer.getAttribute('src') !== url) layer.setAttribute('src', url);
      }

      function hideOverlay() {
        node('cataclysm-overlay-img')?.classList.add('hidden');
        node('cataclysm-marker')?.classList.add('hidden');
        const maps = win.AtlasContinentMaps?.instance || globalThis.AtlasContinentMaps?.instance;
        maps?.setToolLayer?.('cataclysm', null);
      }

      function refreshOverlay() {
        if (!isOpen()) return;
        if (lab.reading && lab.worldId === state.activeWorldId) showFrame(lab.frame);
        else hideOverlay();
        drawMarker();
      }

      /* ---- playing ------------------------------------------------------ */

      function pause() {
        if (lab.playing !== null) clearTimer(lab.playing);
        lab.playing = null;
        const button = node('btn-cataclysm-play');
        if (button) {
          button.textContent = t('Play');
          button.setAttribute('aria-pressed', 'false');
        }
      }

      function play() {
        if (!lab.reading) return;
        if (lab.playing !== null) {
          pause();
          return;
        }
        if (lab.frame >= lab.reading.frames - 1) showFrame(0);
        const button = node('btn-cataclysm-play');
        if (button) {
          button.textContent = t('Pause');
          button.setAttribute('aria-pressed', 'true');
        }
        lab.playing = setTimer(() => {
          const layer = node('cataclysm-overlay-img');
          // The next frame waits for this one to arrive.
          if (layer && !layer.complete) return;
          if (lab.frame >= lab.reading.frames - 1) {
            pause();
            return;
          }
          showFrame(lab.frame + 1);
        }, PLAY_MS);
      }

      /* ---- running the event ------------------------------------------- */

      async function run() {
        const worldId = state.activeWorldId;
        if (!worldId) return;
        const event = eventQuery();
        if (kindSpec().place && !lab.place) {
          status(t('Choose a place on the map first.'));
          return;
        }
        const subject = activeSubject();
        const version = ++runVersion;
        pause();
        stopPicking();
        status(t('Playing the event over the saved world…'));
        const button = node('btn-cataclysm-run');
        if (button) button.disabled = true;
        try {
          const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/cataclysm?${eventParameters(event, subject ? { subject } : {})}`);
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || t('The event could not be played.'));
          if (version !== runVersion || worldId !== state.activeWorldId || !initialized) return;
          lab.reading = data;
          lab.event = data.event;
          lab.worldId = worldId;
          lab.subject = data.subject || subject;
          lab.layer = 'event';
          renderResult();
          status(data.finer_ground
            ? t('Played using this map’s finer ground and sea depths. Scrub or play it through; nothing has changed in the world.')
            : t('Played. Scrub or play it through; nothing has changed in the world.'));
          // With reduced motion the frames do not run by themselves: the
          // last one, the outcome, is shown and Play is still there.
          if (doc.documentElement?.getAttribute('data-motion') === 'reduced') {
            showFrame(lab.reading.frames - 1);
          } else {
            showFrame(0);
            play();
          }
        } catch (error) {
          if (version === runVersion) status(error.message);
        } finally {
          if (button && version === runVersion) button.disabled = false;
          syncPlace();
        }
      }

      /* ---- the reading --------------------------------------------------- */

      function factRows(reading) {
        const facts = reading.facts || {};
        const rows = [];
        const add = (label, value) => rows.push([label, value]);
        if (reading.kind === 'eruption') {
          add(t('Explosivity'), t('VEI {vei}', { vei: facts.vei }));
          add(t('Erupted volume'), displayUnit('volume-km3', facts.volume_km3, 0));
          add(t('Ash cloud across'), displayUnit('distance-km', facts.umbrella_km * 2, 0));
          add(t('Under 1 cm of ash or more'), displayUnit('area-km2', facts.ash_km2_1cm, 0));
          add(t('Under 10 cm of ash or more'), displayUnit('area-km2', facts.ash_km2_10cm, 0));
          if (facts.caldera_km > 0) add(t('Caldera'), displayUnit('distance-km', facts.caldera_km, 0));
        } else if (reading.kind === 'impact') {
          if (facts.airburst) {
            add(t('Impact'), t('Atmospheric airburst above the surface. The sound front spreads from the skyfall.'));
            add(t('Sound front after four minutes'), displayUnit('distance-km', facts.sound_front_km, 1));
          } else {
            add(t('Energy'), t('{megatons} megatons of TNT', { megatons: Math.round(facts.energy_mt).toLocaleString() }));
            if (facts.crater_km > 0) add(t('Crater'), displayUnit('distance-km', facts.crater_km, 1));
            else add(t('Crater'), t('None: the sea is too deep for it to reach the floor'));
            if (facts.ejecta_reach_km > 0) add(t('Ejecta reach'), displayUnit('distance-km', facts.ejecta_reach_km, 0));
            add(t('Shakes like a quake of'), t('magnitude {magnitude}', { magnitude: decimal(facts.magnitude, 1) }));
            if (facts.at_sea) add(t('Sea depth there'), displayUnit('length-m', facts.water_depth_m, 0));
          }
        } else if (reading.kind === 'megathrust') {
          add(t('Rupture'), t('{length} long, {width} wide', {
            length: displayUnit('distance-km', facts.length_km, 0),
            width: displayUnit('distance-km', facts.width_km, 0) }));
          add(t('Slip'), displayUnit('length-m', facts.slip_m, 1));
          add(t('Sea floor raised'), displayUnit('length-m', facts.uplift_m, 1));
          add(t('Plate seam'), facts.on_seam ? t('On a subduction seam')
            : facts.seam_km != null ? t('{distance} from the nearest subduction seam: a quake this great is unlikely here', {
              distance: displayUnit('distance-km', facts.seam_km, 0) })
              : t('This world has no subduction seam'));
        } else if (reading.kind === 'flood') {
          add(t('Land lost'), displayUnit('area-km2', facts.land_lost_km2, 0));
          add(t('Share of the land'), `${decimal(facts.land_lost_share * 100, 1)}%`);
        }
        const tsunami = reading.tsunami;
        if (tsunami) {
          add(t('Highest run-up'), displayUnit('length-m', tsunami.max_runup_m, 1));
          add(t('Coast struck by over 1 m'), displayUnit('distance-km', tsunami.coast_km_over_1m, 0));
          if (tsunami.first_landfall_h != null) add(t('First landfall'), timeLabel('hours', tsunami.first_landfall_h));
          add(t('Land flooded'), displayUnit('area-km2', tsunami.flooded_km2, 0));
        } else if (!facts.airburst && ['impact', 'megathrust'].includes(reading.kind) && (reading.facts?.at_sea || reading.kind === 'megathrust')) {
          add(t('Tsunami'), t('None: no sea over the source'));
        }
        return rows;
      }

      function renderResult() {
        const reading = lab.reading;
        const host = node('cataclysm-result');
        if (!host || !reading) return;
        host.hidden = false;
        const layers = node('cataclysm-layer');
        if (layers) {
          layers.innerHTML = reading.layers.map(id => `<option value="${id}">${escapeHtml(t(reading.kind === 'impact' && id === 'winter' ? 'Impact winter' : LAYERS[id]))}</option>`).join('');
          layers.value = lab.layer;
          layers.closest('label').hidden = reading.layers.length < 2;
        }
        const scrub = node('cataclysm-frame');
        if (scrub) {
          scrub.max = String(reading.frames - 1);
          scrub.value = '0';
        }
        const facts = node('cataclysm-facts');
        if (facts) {
          facts.innerHTML = factRows(reading).map(([label, value]) => `<dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd>`).join('');
        }
        const winter = node('cataclysm-winter');
        if (winter) {
          winter.hidden = !reading.winter;
          if (reading.winter) {
            const most = Math.max(0.01, ...reading.winter.years.map(row => row.harvest_lost));
            winter.innerHTML = `<caption>${escapeHtml(t(reading.kind === 'impact' ? 'Impact winter, year by year' : 'Volcanic winter, year by year'))}</caption>
              <thead><tr><th scope="col">${escapeHtml(t('Year'))}</th><th scope="col">${escapeHtml(t('Colder by'))}</th><th scope="col">${escapeHtml(t('Harvest lost'))}</th></tr></thead>
              <tbody>${reading.winter.years.map(row => `<tr><th scope="row">${row.year + 1}</th>
                <td>${escapeHtml(displayUnit('temperature-delta-c', row.cooling_c, 1))}</td>
                <td><span class="cataclysm-bar" style="--share:${Math.round(row.harvest_lost / most * 100)}%"></span>${escapeHtml(`${Math.round(row.harvest_lost * 100)}%`)}</td></tr>`).join('')}</tbody>`;
          }
        }
        const places = node('cataclysm-places');
        if (places) {
          places.innerHTML = reading.places.length ? reading.places.map((place) => {
            const parts = [];
            if (place.runup_m != null) {
              parts.push(t('wave {height}', { height: displayUnit('length-m', place.runup_m, 1) }));
              if (place.arrival_h != null) parts.push(timeLabel('hours', place.arrival_h));
              if (place.flooded) parts.push(t('flooded'));
            }
            if (place.ash_m != null) parts.push(t('ash {depth}', { depth: displayUnit('precipitation-mm', place.ash_m * 1000, 0) }));
            if (place.drowned_at_m != null) parts.push(t('drowned once the sea is {metres} m higher', { metres: decimal(place.drowned_at_m, 0) }));
            return `<li><strong>${escapeHtml(place.name)}</strong> <span>${escapeHtml(parts.join(' · '))}</span></li>`;
          }).join('') : `<li>${escapeHtml(t('No named place is struck.'))}</li>`;
        }
        const terrain = node('cataclysm-terrain-row');
        if (terrain) {
          terrain.hidden = !reading.terrain && !reading.world_edits?.length;
          const label = terrain.querySelector?.('span');
          if (label) {
            const key = reading.world_edits?.length ? 'Also stage the change on the World map for review and rebuilding'
              : 'Also add its crater to Sculpt terrain, to apply with a rebuild';
            label.dataset.i18n = key;
            label.textContent = t(key);
          }
        }
        const crater = node('cataclysm-keep-terrain');
        if (crater) crater.checked = Boolean(reading.terrain);
        const title = node('cataclysm-title');
        if (title) title.value = defaultTitle(reading);
      }

      function defaultTitle(reading) {
        const nearest = reading.places?.[0]?.name;
        const names = {
          eruption: nearest ? t('The great eruption near {place}', { place: nearest }) : t('The great eruption'),
          impact: nearest ? t('The skyfall near {place}', { place: nearest }) : t('The skyfall'),
          megathrust: nearest ? t('The great quake and wave at {place}', { place: nearest }) : t('The great quake'),
          flood: t('The rising of the sea'),
        };
        return names[reading.kind] || t('The cataclysm');
      }

      function description(reading) {
        return factRows(reading).map(([label, value]) => `${label}: ${value}`).join('. ');
      }

      /* ---- keeping it ----------------------------------------------------- */

      async function keep() {
        const reading = lab.reading;
        const worldId = lab.worldId;
        if (!reading || worldId !== state.activeWorldId) return;
        const title = String(node('cataclysm-title')?.value || '').trim();
        const year = String(node('cataclysm-year')?.value || '').trim();
        if (!/^[+-]?\d+$/.test(year)) {
          status(t('Give the year it happened as a whole number.'));
          node('cataclysm-year')?.focus();
          return;
        }
        const button = node('btn-cataclysm-keep');
        if (button) button.disabled = true;
        status(t('Writing it into the Chronicle…'));
        try {
          const stageWorld = reading.world_edits?.length && node('cataclysm-keep-terrain')?.checked;
          if (stageWorld && !win.mapEditor?.addCataclysmEdits) throw new Error(t('Open the World map to stage this change.'));
          const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/cataclysm/chronicle`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              event: reading.event, title, year, description: description(reading),
              subject: lab.subject || activeSubject(),
              era_title: t('Cataclysms'),
              evidence: factRows(reading).slice(0, 12).map(([label, value]) => ({ label, value })),
            }),
          });
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || t('The event could not be kept.'));
          if (worldId !== state.activeWorldId) return;
          const said = [t('Kept in the Chronicle under {era}, year {year}. Undo in the Chronicle takes it back.', {
            era: data.era_title || t('Cataclysms'), year: data.year })];
          if (stageWorld) {
            win.mapEditor.addCataclysmEdits(reading.world_edits);
            said.push(t('The change is waiting in World map Sculpt. Review and rebuild to apply it.'));
          }
          if (reading.terrain && node('cataclysm-keep-terrain')?.checked) {
            const maps = ownMap();
            if (maps) {
              const staged = await maps.sculpt?.()?.addCrater?.(reading.terrain);
              if (staged) {
                said.push(t('The crater is staged on this map’s Sculpt panel: apply it there to rebuild the ground.'));
              } else {
                said.push(t('Keep the crater on the World map.'));
              }
            } else if (addCrater(reading.terrain)) {
              said.push(t('The crater is waiting in Sculpt terrain: apply it there to rebuild the ground.'));
            }
          }
          status(said.join(' '));
        } catch (error) {
          status(error.message);
        } finally {
          if (button) button.disabled = false;
        }
      }

      /* The crater as an ordinary pending Crater edit (web/editor.js): it is
         reviewed, undone or applied like one the author placed. */
      function addCrater(terrain) {
        const editor = win.mapEditor;
        if (!editor?.addTerrainOperation) return false;
        const { lat, lon, ...rest } = terrain;
        editor.addTerrainOperation(lat, lon, { ...rest, label: terrain.crater_kind === 'caldera' ? 'caldera' : 'impact crater' });
        const sculptor = node('editor-toolbar');
        if (sculptor && !sculptor.open) node('btn-open-sculptor')?.click?.();
        return true;
      }

      /* ---- the panel ----------------------------------------------------- */

      function open() {
        renderKinds();
        renderControls();
        if (lab.reading && lab.worldId !== state.activeWorldId) clearResult();
        refreshOverlay();
        animation?.restore?.();
      }

      function clearResult() {
        pause();
        lab.reading = null;
        lab.event = null;
        lab.place = null;
        lab.worldId = null;
        const host = node('cataclysm-result');
        if (host) host.hidden = true;
        hideOverlay();
        syncPlace();
      }

      function close() {
        pause();
        stopPicking();
        node('cataclysm-lab-panel')?.classList.add('hidden');
        node('btn-cataclysm-lab')?.setAttribute('aria-pressed', 'false');
        hideOverlay();
      }

      function init() {
        if (initialized) return controller;
        const toggle = node('btn-cataclysm-lab');
        const panel = node('cataclysm-lab-panel');
        if (!toggle || !panel) return controller;
        initialized = true;
        animation?.init?.();
        listen(toggle, 'click', () => {
          const opening = panel.classList.contains('hidden');
          panel.classList.toggle('hidden', !opening);
          toggle.setAttribute('aria-pressed', String(opening));
          if (opening) open();
          else close();
        });
        listen(node('btn-close-cataclysm-lab'), 'click', close);
        listen(node('cataclysm-kinds'), 'click', chooseKind);
        listen(node('cataclysm-controls'), 'input', handleControl);
        listen(node('cataclysm-controls'), 'change', handleControl);
        listen(node('btn-cataclysm-pick'), 'click', togglePicking);
        listen(node('cataclysm-lat'), 'change', typedPlace);
        listen(node('cataclysm-lon'), 'change', typedPlace);
        listen(node('btn-cataclysm-run'), 'click', run);
        listen(node('btn-cataclysm-play'), 'click', play);
        listen(node('cataclysm-frame'), 'input', (event) => {
          pause();
          showFrame(Number(event.target.value));
        });
        listen(node('cataclysm-layer'), 'change', (event) => {
          pause();
          lab.layer = event.target.value;
          showFrame(lab.frame);
        });
        listen(node('btn-cataclysm-keep'), 'click', keep);
        listen(node('map-viewport'), 'click', pickOnMap, true);
        listen(doc, 'keydown', handleKey);
        listen(node('active-map-img'), 'load', refreshOverlay);
        listen(doc, 'cartovox:projection-changed', hideOverlay);
        listen(doc, 'cartovox:map-turned', hideOverlay);
        listen(doc, 'cartovox:map-moved', fit);
        listen(doc, 'cartovox:own-map', () => {
          const maps = win.AtlasContinentMaps?.instance || globalThis.AtlasContinentMaps?.instance;
          maps?.setToolLayer?.('cataclysm', null);
          refreshOverlay();
        });
        listen(win, 'resize', fit);
        if (win.ResizeObserver) {
          resizeObserver = new win.ResizeObserver(fit);
          const image = node('active-map-img');
          if (image) resizeObserver.observe(image);
        }
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        runVersion += 1;
        close();
        animation?.dispose?.();
        resizeObserver?.disconnect();
        while (ownedListeners.length) {
          const listener = ownedListeners.pop();
          listener.target.removeEventListener?.(listener.type, listener.handler, listener.options);
        }
      }

      const controller = Object.freeze({
        init,
        dispose,
        close,
        run,
        keep,
        showFrame,
        eventQuery,
        isInitialized: () => initialized,
        reading: () => lab.reading,
        setPlace: (lat, lon) => {
          lab.place = { lat: Number(lat), lon: Number(lon) };
          syncPlace();
          drawMarker();
        },
        setKind: (kind) => {
          if (!KINDS.some(row => row.id === kind)) return;
          lab.kind = kind;
          renderKinds();
          renderControls();
        },
      });
      return controller;
    }

    return { create, timeLabel, fromSlider, toSlider, roundValue, KINDS };
  }));
