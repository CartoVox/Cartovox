/* CartoVox Cataclysm Lab: an eruption, an asteroid, a great quake or a
   rising sea played over the saved world (world/cataclysm.py).

   The author chooses what happens and clicks where; the server plays it and
   draws each frame in the map's projection, and the panel lays the frames
   over the World map under a time scrubber. Nothing changes the world until
   the author keeps the event: a dated disaster in the Chronicle (with the
   Chronicle's own Undo) and, for an impact crater or a caldera, an ordinary
   Crater edit waiting in Sculpt terrain, applied with a rebuild like any
   other. The frames export as a GIF, WebP, MP4 or WebM through the shared
   animation exporter (web/animation-exports.js).

   An eruption of any size, from a lava fountain to a supervolcano, is
   woken from a volcano the world placed (its Compendium page, the cell
   inspector's landforms, or a click on it here) and played live over the
   World map (web/cataclysm-scene.js): its ash drifting on the season's
   winds, the ground it buried, and what befalls each town nearby. */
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
    const Units = typeof module !== 'undefined' && module.exports
      ? require('./units.js') : globalThis.AtlasUnits;

    /* The four events and their controls; ranges match world/cataclysm.py
       CONTROLS (the server clamps whatever it is sent). A log slider moves
       through orders of magnitude. */
    const KINDS = Object.freeze([
      Object.freeze({ id: 'eruption', label: 'Eruption', place: true, controls: Object.freeze([
        Object.freeze({ id: 'volume_km3', label: 'Erupted volume', min: 0.001, max: 5000, value: 1, log: true, unit: 'volume-km3', significant: 3 }),
      ]) }),
      Object.freeze({ id: 'impact', label: 'Asteroid', place: true, controls: Object.freeze([
        Object.freeze({ id: 'diameter_m', label: 'Asteroid diameter', min: 10, max: 20000, value: 1000, log: true, unit: 'length-m', digits: 0 }),
        Object.freeze({ id: 'velocity_kms', label: 'Speed', min: 11, max: 72, value: 20, step: 1, unit: 'speed-kms', digits: 1 }),
        Object.freeze({ id: 'angle_deg', label: 'Angle from the ground (°)', min: 15, max: 90, value: 45, step: 1, digits: 0 }),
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
    /* An eruption's scrubber steps and the seconds it takes to play through
       (the website's replay runs ten days in about eight). */
    const SCENE_STEPS = 240;
    const SCENE_SECONDS = 18;
    const MAGMA_WORDS = Object.freeze({ basalt: 'runny basalt', andesite: 'sticky andesite', rhyolite: 'gas-rich rhyolite' });
    const STYLES = Object.freeze([
      ['auto', 'As the volcano would'], ['effusive', 'Lava pours out (effusive)'], ['explosive', 'It blows apart (explosive)']]);
    /* The Volcanic Explosivity Index's own words (Newhall and Self 1982). */
    const VEI_WORDS = Object.freeze(['non-explosive', 'gentle', 'explosive', 'severe', 'cataclysmic',
      'paroxysmal', 'colossal', 'super-colossal', 'mega-colossal']);
    /* What a woken volcano of each kind does unless the author says
       otherwise: a stratovolcano a Mount St Helens, a caldera a
       super-eruption, a shield or a fissure a season of lava. */
    const WAKE_VOLUME = Object.freeze({
      stratovolcano: 1, caldera: 1000, crater_lake: 10, shield: 0.1, fissure: 0.5, cinder: 0.01,
      maar: 0.01, seamount: 0.05, guyot: 0.05,
    });
    const WAKE_KINDS = Object.freeze(Object.keys(WAKE_VOLUME));

    /* The Volcanic Explosivity Index of a bulk volume, as world/eruption.py
       reads it. Exported for tests. */
    function veiFor(volume) {
      if (!(volume > 0)) return 0;
      return Math.min(8, Math.max(0, 5 + Math.floor(Math.log10(volume) + 1e-9)));
    }

    /* A log slider's fine position and the value it stands for. Four
       thousand steps give a typed value room to land, and the arrow keys
       nudge one of those steps rather than one of a thousand. */
    const SLIDER_STEPS = 4000;
    const COARSE_STEPS = 40;
    function fromSlider(control, position) {
      if (!control.log) return Number(position);
      const low = Math.log10(control.min);
      const high = Math.log10(control.max);
      return 10 ** (low + (high - low) * Number(position) / SLIDER_STEPS);
    }
    function toSlider(control, value) {
      if (!control.log) return Number(value);
      const low = Math.log10(control.min);
      const high = Math.log10(control.max);
      return Math.round((Math.log10(value) - low) / (high - low) * SLIDER_STEPS);
    }
    /* A log slider's value rounded to significant figures, as an author
       would say it ("1,190 km³", not "1,187.4"). */
    function roundValue(control, value) {
      if (!control.log) return Number(value);
      if (control.significant) return Number(Number(value).toPrecision(control.significant));
      const scale = 10 ** Math.max(0, Math.floor(Math.log10(value)) - 1);
      return Math.round(value / scale) * scale;
    }
    /* A typed value is in the unit the panel shows. Turn it back into the
       canonical value the server and a saved cataclysm keep. */
    function valueFromShown(control, shown, system = 'metric') {
      const amount = Number(String(shown ?? '').replace(',', '.'));
      if (!Number.isFinite(amount)) return null;
      const factor = control.unit ? Number(Units?.convert?.(control.unit, 1, system)) : 1;
      return amount / (Number.isFinite(factor) && factor ? factor : 1);
    }
    /* Clamp a canonical value to the control's range and the precision the
       slider and the server both use. Returns null for a non-number. */
    function clampControlValue(control, value) {
      const amount = Number(value);
      if (!Number.isFinite(amount)) return null;
      const clamped = Math.min(control.max, Math.max(control.min, amount));
      return control.log ? roundValue(control, clamped)
        : Number(clamped.toFixed(control.digits ?? 0));
    }

    /* The time a frame shows, in words. Exported for tests. */
    function timeLabel(unit, value) {
      const number = Number(value) || 0;
      if (unit === 'metres') return t('The sea {metres} m higher', { metres: decimal(number, 0) });
      if (unit === 'days') return t('Day {day}', { day: decimal(number, 1) });
      if (unit === 'eruption-hours') {
        const whole = Math.floor(number);
        return whole < 48 ? t('Hour {hour}', { hour: whole })
          : t('Day {day}, hour {hour}', { day: Math.floor(whole / 24), hour: whole % 24 });
      }
      if (unit === 'minutes') return t('{minutes} min after the impact', { minutes: decimal(number, 0) });
      const hours = Math.floor(number);
      const minutes = Math.round((number - hours) * 60);
      return t('{hours} h {minutes} min after', { hours, minutes: String(minutes).padStart(2, '0') });
    }

    /* The way from one place to another in degrees from north (one steady
       heading, the short way round), and the heading's word. */
    function headingTo(from, to) {
      const north = to.lat - from.lat;
      const east = (((to.lon - from.lon + 540) % 360) - 180) * Math.cos((from.lat + to.lat) * Math.PI / 360);
      if (Math.hypot(north, east) < 1e-6) return null;
      return Math.round((Math.atan2(east, north) * 180 / Math.PI + 360) % 360) % 360;
    }
    function headingWord(degrees) {
      return [t('north'), t('north-east'), t('east'), t('south-east'), t('south'), t('south-west'),
        t('west'), t('north-west')][Math.round((((degrees % 360) + 360) % 360) / 45) % 8];
    }

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const state = context.state || {};
      const request = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      const displayUnit = context.displayUnit || ((_kind, value) => String(value ?? ''));
      const unitSystem = () => Units?.current?.() || 'metric';
      const setTimer = context.setInterval || win.setInterval?.bind(win) || setInterval;
      const clearTimer = context.clearInterval || win.clearInterval?.bind(win) || clearInterval;
      const lab = {
        kind: 'eruption',
        values: {},
        place: null,
        season: 'midsummer',
        impactor: 'rock',
        collapse: true,
        style: 'auto',
        // Whether the author sends the ash one way, that way in degrees from
        // north, and the place pointed at for it, if it was pointed.
        ashSent: false,
        ashToward: 90,
        ashPoint: null,
        // The placed volcano the vent is ({id, name, kind}), if one is.
        volcano: null,
        volcanoes: { worldId: null, rows: [], loading: null },
        // An eruption's scrubber position (0..SCENE_STEPS) and whether its
        // scene sheet is loaded and drawn over the World map.
        position: 0,
        sceneReady: false,
        reading: null,
        event: null,
        worldId: null,
        frame: 0,
        layer: 'event',
        // Choosing the place on the map (true) or the way the ash blows ('ash').
        picking: false,
        playing: null,
        // Whether the camera follows the spreading cloud (until the
        // author moves the map), and the half-width it last framed.
        followCamera: false,
        framedHalf: 0,
      };
      KINDS.forEach(kind => kind.controls.forEach((control) => { lab.values[control.id] = control.value; }));
      const ownedListeners = [];
      let initialized = false;
      let runVersion = 0;
      let resizeObserver = null;
      let unitObserver = null;
      const Animations = typeof module !== 'undefined' && module.exports
        ? require('./animation-exports.js') : globalThis.AtlasAnimationExports;
      const SceneModule = typeof module !== 'undefined' && module.exports
        ? require('./cataclysm-scene.js') : globalThis.AtlasCataclysmScene;
      const scene = SceneModule?.create({ document: doc, window: win }) || null;
      // The app's own reading of the setting and the system's (app-settings.js).
      const reducedMotion = () => doc.documentElement?.getAttribute?.('data-motion') === 'reduced';
      const animation = Animations?.create({ document: doc, window: win, fetch: request,
        id: 'cataclysm-animation-export',
        source: () => ({ kind: 'cataclysm', world_id: state.activeWorldId || '', event: lab.event || {},
          ...(win?.AtlasContinentMaps || globalThis.AtlasContinentMaps)?.discSheet?.named() }) });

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
          event.style = lab.style;
          if (lab.volcano?.id) event.volcano = lab.volcano.id;
          if (lab.ashSent) event.ash_toward = lab.ashToward;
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

      function controlShownValue(control, value, system = unitSystem()) {
        return control.unit ? (Units?.convert?.(control.unit, value, system) ?? value) : value;
      }

      function controlDigits(control, value, system = unitSystem()) {
        const shown = controlShownValue(control, value, system);
        return control.significant
          ? Math.max(0, control.significant - 1 - Math.floor(Math.log10(Math.max(shown, 1e-9))))
          : control.digits ?? 0;
      }

      function controlUnitText(control) {
        return control.unit ? (Units?.unit?.(control.unit, unitSystem()) || '') : '';
      }

      /* A number input needs a plain dot decimal, whatever the reader's
         locale writes in the readout beside it. */
      function plainNumber(value, digits) {
        const text = Number(value).toFixed(Math.max(0, Number(digits) || 0));
        return text.includes('.') ? text.replace(/0+$/, '').replace(/\.$/, '') : text;
      }

      function valueBoxText(control, value) {
        return plainNumber(controlShownValue(control, value),
          controlDigits(control, value));
      }

      function controlValueText(control, value) {
        const digits = controlDigits(control, value);
        const text = control.unit ? displayUnit(control.unit, value, digits, { fixed: true }) : decimal(value, digits);
        if (control.id !== 'volume_km3') return text;
        const index = veiFor(value);
        return `${text} · ${t('VEI {vei}', { vei: index })} ${t(VEI_WORDS[index])}`;
      }

      /* ---- the world's volcanoes ---------------------------------------- */

      function volcanoOptions() {
        const rows = lab.volcanoes.worldId === state.activeWorldId ? lab.volcanoes.rows : [];
        const chosen = lab.volcano?.id || '';
        const known = rows.some(row => row.id === chosen);
        const own = `<option value=""${chosen && known ? '' : ' selected'}>${escapeHtml(t('A vent of my own, chosen on the map'))}</option>`;
        const extra = chosen && !known
          ? `<option value="${escapeHtml(chosen)}" selected>${escapeHtml(lab.volcano.name || chosen)}</option>` : '';
        return own + extra + rows.map(row => `<option value="${escapeHtml(row.id)}"${row.id === chosen ? ' selected' : ''}>${escapeHtml(
          `${row.name} · ${row.kind_label || ''}${row.status ? ` · ${t(row.status)}` : ''}`)}</option>`).join('');
      }

      /* The named volcanoes that can be woken, the live ones first. */
      function loadVolcanoes() {
        const worldId = state.activeWorldId;
        if (!worldId || typeof request !== 'function') return Promise.resolve();
        if (lab.volcanoes.worldId === worldId) return lab.volcanoes.loading || Promise.resolve();
        const loading = (async () => {
          try {
            const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/geosites?family=volcano`);
            const body = await response.json();
            if (!response.ok || worldId !== state.activeWorldId) return;
            const order = { active: 0, dormant: 1, extinct: 2 };
            const rows = (body.sites || []).filter(site => site.name && WAKE_KINDS.includes(site.kind)
              && Number(site.elevation_m) > -200)
              .map(site => ({ id: String(site.id), name: site.name, kind: site.kind, kind_label: site.kind_label,
                status: site.status || '', lat: Number(site.lat), lon: Number(site.lon) }))
              .sort((a, b) => (order[a.status] ?? 3) - (order[b.status] ?? 3) || a.name.localeCompare(b.name));
            if (lab.volcanoes.worldId !== worldId) return;
            lab.volcanoes.rows = rows;
            const select = node('cataclysm-controls')?.querySelector?.('[data-cataclysm-choice="volcano"]');
            if (select) select.innerHTML = volcanoOptions();
          } catch (_) {
            // The list is a convenience: a vent chosen on the map still plays.
          } finally {
            if (lab.volcanoes.worldId === worldId) lab.volcanoes.loading = null;
          }
        })();
        lab.volcanoes = { worldId, rows: [], loading };
        return loading;
      }

      /* The vent at a placed volcano: its place, its name and the size an
         eruption of its kind has unless the author says otherwise. */
      function chooseVolcano(site, { keepVolume = false } = {}) {
        if (!site) {
          lab.volcano = null;
          return;
        }
        lab.ashPoint = null;
        lab.volcano = { id: String(site.id), name: site.name || site.label || '', kind: site.kind || '' };
        lab.place = { lat: Number(site.lat), lon: Number(site.lon) };
        if (!keepVolume) lab.values.volume_km3 = WAKE_VOLUME[site.kind] ?? 1;
        lab.style = 'auto';
      }

      function renderControls() {
        const spec = kindSpec();
        const host = node('cataclysm-controls');
        if (!host) return;
        const rows = spec.controls.map((control) => {
          const value = lab.values[control.id];
          const position = toSlider(control, value);
          const range = control.log ? `min="0" max="${SLIDER_STEPS}" step="1"`
            : `min="${control.min}" max="${control.max}" step="${control.step || 1}"`;
          const unit = controlUnitText(control);
          const controlId = `cataclysm-control-${control.id}`;
          const boxId = `${controlId}-value`;
          const readoutId = `${controlId}-readout`;
          const tip = t('Type an exact value. Enter or leaving the box applies it; Escape restores it.');
          const boxLabel = unit ? `${t(control.label)} (${unit})` : t(control.label);
          return `<div class="cataclysm-control">
            <label class="cataclysm-control-label" for="${controlId}">${escapeHtml(t(control.label))}</label>
            <div class="cataclysm-control-row">
              <input id="${controlId}" type="range" ${range} value="${position}"
                     data-cataclysm-control="${control.id}" aria-describedby="${readoutId}">
              <span class="cataclysm-value-box">
                <input id="${boxId}" type="number" inputmode="decimal" step="any"
                       value="${escapeHtml(valueBoxText(control, value))}"
                       data-cataclysm-value-box="${control.id}"
                       aria-label="${escapeHtml(boxLabel)}"
                       data-tip="${escapeHtml(tip)}" title="${escapeHtml(tip)}">
                <span class="cataclysm-value-unit" aria-hidden="true">${escapeHtml(unit)}</span>
              </span>
            </div>
            <output id="${readoutId}" for="${controlId} ${boxId}"
                    data-cataclysm-value="${control.id}">${escapeHtml(controlValueText(control, value))}</output>
          </div>`;
        });
        if (spec.id === 'eruption') {
          rows.unshift(`<label class="cataclysm-control cataclysm-volcano"><span>${escapeHtml(t('Volcano'))}</span>
            <select data-cataclysm-choice="volcano">${volcanoOptions()}</select></label>`);
          rows.push(`<label class="cataclysm-control"><span>${escapeHtml(t('How it erupts'))}</span>
            <select data-cataclysm-choice="style">${STYLES.map(([id, label]) => `<option value="${id}"${id === lab.style ? ' selected' : ''}>${escapeHtml(t(label))}</option>`).join('')}</select></label>`);
          rows.push(`<label class="cataclysm-control"><span>${escapeHtml(t('Season'))}</span>
            <select data-cataclysm-choice="season">${SEASONS.map(([id, label]) => `<option value="${id}"${id === lab.season ? ' selected' : ''}>${escapeHtml(t(label))}</option>`).join('')}</select></label>`);
          const ashTip = t('Click the map from the volcano toward where the ash should fall.');
          rows.push(`<div class="cataclysm-control"><label class="cataclysm-control-label" for="cataclysm-ash">${escapeHtml(t('Ash blows'))}</label>
            <select id="cataclysm-ash" data-cataclysm-choice="ash">
              <option value="wind"${lab.ashSent ? '' : ' selected'}>${escapeHtml(t('With the season’s winds'))}</option>
              <option value="sent"${lab.ashSent ? ' selected' : ''}>${escapeHtml(t('The way I point it'))}</option></select>
            ${lab.ashSent ? `<div class="cataclysm-ash-way">
              <button type="button" id="btn-cataclysm-ash" class="btn btn-ghost btn-sm" aria-pressed="false"
                      data-tip="${escapeHtml(ashTip)}" title="${escapeHtml(ashTip)}">${escapeHtml(t('Point on the map'))}</button>
              <span class="cataclysm-value-box"><input id="cataclysm-ash-toward" type="number" min="0" max="359" step="1"
                value="${lab.ashToward}" data-cataclysm-choice="ash-toward" aria-label="${escapeHtml(t('Degrees from north'))}">
                <span class="cataclysm-value-unit" aria-hidden="true">°</span></span></div>
              <output for="cataclysm-ash-toward" data-cataclysm-ash-word>${escapeHtml(ashText())}</output>` : ''}</div>`);
          rows.push(`<label class="cataclysm-check" data-cataclysm-collapse${lab.values.volume_km3 >= 10 ? '' : ' hidden'}><input type="checkbox" data-cataclysm-choice="collapse"${lab.collapse ? ' checked' : ''}>
            <span>${escapeHtml(t('The summit collapses into a caldera'))}</span></label>`);
          loadVolcanoes();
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

      function ashText() {
        return t('Toward the {direction}, at the season’s wind speed', { direction: headingWord(lab.ashToward) });
      }

      function syncPlace() {
        const lat = node('cataclysm-lat');
        const lon = node('cataclysm-lon');
        if (lat && lab.place && doc.activeElement !== lat) lat.value = decimal(lab.place.lat, 2).replace(',', '.');
        if (lon && lab.place && doc.activeElement !== lon) lon.value = decimal(lab.place.lon, 2).replace(',', '.');
        const pick = node('btn-cataclysm-pick');
        if (pick) {
          pick.setAttribute('aria-pressed', String(lab.picking === true));
          pick.textContent = lab.picking === true ? t('Click the map…') : t('Choose on the map');
        }
        const point = node('btn-cataclysm-ash');
        if (point) {
          point.disabled = !lab.place;
          point.setAttribute('aria-pressed', String(lab.picking === 'ash'));
        }
        const run = node('btn-cataclysm-run');
        if (run) run.disabled = kindSpec().place && !lab.place;
      }

      function controlHost() {
        return node('cataclysm-controls');
      }

      function controlNode(control, kind = 'control') {
        const selector = kind === 'box'
          ? `[data-cataclysm-value-box="${control.id}"]`
          : kind === 'output' ? `[data-cataclysm-value="${control.id}"]`
            : `[data-cataclysm-control="${control.id}"]`;
        return controlHost()?.querySelector?.(selector) || null;
      }

      function setControlValue(control, value, { slider = true, forceBox = false } = {}) {
        const next = clampControlValue(control, value);
        if (next === null) return false;
        lab.values[control.id] = next;
        const range = controlNode(control);
        if (range && slider) range.value = String(control.log ? toSlider(control, next) : next);
        const box = controlNode(control, 'box');
        if (box && (forceBox || doc.activeElement !== box)) box.value = valueBoxText(control, next);
        const output = controlNode(control, 'output');
        if (output) output.textContent = controlValueText(control, next);
        const collapse = controlHost()?.querySelector?.('[data-cataclysm-collapse]');
        if (collapse && control.id === 'volume_km3') collapse.hidden = next < 10;
        return true;
      }

      let clampTimer = null;
      function flashClamped(control, value) {
        const said = t('Value clamped to {value}.', { value: controlValueText(control, value) });
        status(said);
        const later = win.setTimeout?.bind(win);
        if (!later) return;
        if (clampTimer !== null) win.clearTimeout?.(clampTimer);
        clampTimer = later(() => {
          clampTimer = null;
          if (node('cataclysm-status')?.textContent === said) status('');
        }, 3500);
      }

      function commitControlBox(control, box) {
        const raw = String(box.value ?? '').trim();
        if (!raw) {
          setControlValue(control, lab.values[control.id], { forceBox: true });
          return;
        }
        const canonical = valueFromShown(control, raw, unitSystem());
        const next = clampControlValue(control, canonical);
        if (next === null) {
          setControlValue(control, lab.values[control.id], { forceBox: true });
          return;
        }
        setControlValue(control, next, { forceBox: true });
        if (canonical < control.min || canonical > control.max) flashClamped(control, next);
      }

      function restoreControlBox(control, box) {
        setControlValue(control, lab.values[control.id], { forceBox: true });
        box.select?.();
      }

      function nudgeControl(control, range, step) {
        if (!range) return;
        let next;
        if (control.log) {
          const position = Math.min(SLIDER_STEPS, Math.max(0, Number(range.value) + step));
          range.value = String(position);
          next = clampControlValue(control, fromSlider(control, position));
        } else {
          next = clampControlValue(control, Number(range.value) + step);
          range.value = String(next);
        }
        if (next !== null) setControlValue(control, next, { slider: false });
      }

      function handleControlKey(event) {
        const box = event.target?.closest?.('[data-cataclysm-value-box]');
        if (box) {
          const control = kindSpec().controls.find(row => row.id === box.dataset.cataclysmValueBox);
          if (!control) return;
          if (event.key === 'Enter') {
            event.preventDefault();
            commitControlBox(control, box);
          } else if (event.key === 'Escape') {
            event.preventDefault();
            restoreControlBox(control, box);
          }
          return;
        }
        const id = event.target?.dataset?.cataclysmControl;
        if (!id || event.target?.type !== 'range' || !event.key.startsWith('Arrow')) return;
        if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
        const control = kindSpec().controls.find(row => row.id === id);
        if (!control) return;
        event.preventDefault();
        const direction = event.key === 'ArrowLeft' || event.key === 'ArrowUp' ? -1 : 1;
        const coarse = event.shiftKey;
        nudgeControl(control, event.target,
          direction * (control.log ? (coarse ? COARSE_STEPS : 1)
            : (control.step || 1) * (coarse ? 10 : 1)));
      }

      function handleControl(event) {
        const target = event.target;
        const boxId = target?.dataset?.cataclysmValueBox;
        if (boxId) {
          if (event.type !== 'change') return;
          const control = kindSpec().controls.find(row => row.id === boxId);
          if (control) commitControlBox(control, target);
          return;
        }
        const id = target?.dataset?.cataclysmControl;
        if (id) {
          const control = kindSpec().controls.find(row => row.id === id);
          if (!control) return;
          setControlValue(control, fromSlider(control, target.value), { slider: false });
          return;
        }
        const choice = target?.dataset?.cataclysmChoice;
        if (choice === 'volcano') {
          if (event.type !== 'change') return;
          const site = lab.volcanoes.rows.find(row => row.id === target.value);
          if (site) chooseVolcano(site);
          else lab.volcano = null;
          renderControls();
          drawMarker();
          return;
        }
        if (choice === 'style') lab.style = target.value;
        if (choice === 'season') lab.season = target.value;
        if (choice === 'ash') {
          if (event.type !== 'change') return;
          lab.ashSent = target.value === 'sent';
          if (lab.picking === 'ash') stopPicking();
          renderControls();
          node('cataclysm-ash')?.focus?.();
          drawMarker();
          return;
        }
        if (choice === 'ash-toward') {
          const degrees = Number(target.value);
          if (target.value === '' || !Number.isFinite(degrees)) return;
          lab.ashToward = ((Math.round(degrees) % 360) + 360) % 360;
          lab.ashPoint = null;
          if (event.type === 'change') target.value = String(lab.ashToward);
          showAsh();
          return;
        }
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
        lab.ashPoint = null;
        lab.volcano = null;
        syncPlace();
        drawMarker();
      }

      /* ---- choosing the place on the map ------------------------------- */

      function togglePicking(event, what = true) {
        lab.picking = lab.picking === what ? false : what;
        node('map-viewport')?.classList.toggle('is-cataclysm-picking', Boolean(lab.picking));
        syncPlace();
        syncCloserLayer();
        if (lab.picking === 'ash') {
          status(t('Click the way the ash should blow. Esc cancels.'));
        } else if (lab.picking) {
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
        choosePlace(lat, lon);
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
        choosePlace(point.lat, point.lon);
      }

      /* The way the ash blows, clicked from the vent. */
      function pointAsh(lat, lon) {
        const heading = headingTo(lab.place, { lat, lon });
        if (heading === null) return;
        lab.ashToward = heading;
        lab.ashPoint = { lat, lon };
        const box = node('cataclysm-ash-toward');
        if (box) box.value = String(heading);
        stopPicking();
        showAsh();
        status(t('Ash will blow toward the {direction}. Play it to see where it falls.', { direction: headingWord(heading) }));
      }

      function showAsh() {
        const word = controlHost()?.querySelector?.('[data-cataclysm-ash-word]');
        if (word) word.textContent = ashText();
        drawMarker();
      }

      /* A clicked place: for an eruption, the placed volcano within reach
         of the click (a few of the world's cells) is the vent, named. */
      function choosePlace(lat, lon) {
        if (lab.picking === 'ash' && lab.place) {
          pointAsh(Number(lat), Number(lon));
          return;
        }
        lab.ashPoint = null;
        lab.place = { lat: Number(lat), lon: Number(lon) };
        lab.volcano = null;
        stopPicking();
        drawMarker();
        status(t('Chosen: {lat}°, {lon}°. Play it to see what happens.', {
          lat: decimal(lab.place.lat, 2), lon: decimal(lab.place.lon, 2) }));
        if (lab.kind !== 'eruption') return;
        const rows = lab.volcanoes.worldId === state.activeWorldId ? lab.volcanoes.rows : [];
        const radius = 6371;
        const reach = Math.max(60, 2 * 2 * Math.PI * radius / 1440);
        let best = null;
        for (const row of rows) {
          const dlat = (row.lat - lab.place.lat) * Math.PI / 180;
          const dlon = (((row.lon - lab.place.lon + 540) % 360) - 180) * Math.PI / 180;
          const km = radius * Math.hypot(dlat, dlon * Math.cos(lab.place.lat * Math.PI / 180));
          if (km <= reach && (!best || km < best.km)) best = { row, km };
        }
        if (!best) return;
        chooseVolcano(best.row, { keepVolume: true });
        renderControls();
        drawMarker();
        status(t('{name} chosen. Play it to wake it.', { name: best.row.name }));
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
            // A picture asked for before an eruption's scene took over stays
            // hidden when it arrives.
            if (sceneMode() && lab.layer === 'event' && !lab.reading.tsunami) return;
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
          dot.innerHTML = '<i class="cataclysm-ash-arrow" hidden></i>';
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
        const arrow = points.length ? ashArrow() : null;
        if (arrow) spec.lines = [{ points: arrow, colour: '#e04f3e', width: 2.4 }];
        if (lab.picking) spec.onPlace = handleCloserPlace;
        maps.setToolLayer?.('cataclysm', Object.keys(spec).length ? spec : null);
      }

      const sendsAsh = () => lab.kind === 'eruption' && lab.ashSent && Boolean(lab.place);

      /* The arrow on a closer map, as ground points: from the vent to the
         place pointed at, or a little way along a typed heading. */
      function ashArrow() {
        if (!sendsAsh()) return null;
        const { lat, lon } = lab.place;
        const across = Math.max(0.05, Math.cos(lat * Math.PI / 180));
        const step = (from, degrees, length) => [from[0] + Math.sin(degrees * Math.PI / 180) * length / across,
          from[1] + Math.cos(degrees * Math.PI / 180) * length];
        const away = lab.ashPoint ? Math.hypot(lab.ashPoint.lat - lat,
          (((lab.ashPoint.lon - lon + 540) % 360) - 180) * across) : 3;
        const tip = step([lon, lat], lab.ashToward, away);
        return [[lon, lat], tip, step(tip, lab.ashToward + 150, away * 0.12), tip,
          step(tip, lab.ashToward - 150, away * 0.12)];
      }

      /* The arrow on the World map, turned as the projection turns the ground
         at the vent. */
      function turnArrow(dot, at, rect) {
        const arrow = dot.querySelector?.('.cataclysm-ash-arrow');
        if (!arrow) return;
        arrow.hidden = !sendsAsh();
        if (arrow.hidden) return;
        const [lon, lat] = [lab.place.lon + Math.sin(lab.ashToward * Math.PI / 180) * 0.5
          / Math.max(0.05, Math.cos(lab.place.lat * Math.PI / 180)),
        lab.place.lat + Math.cos(lab.ashToward * Math.PI / 180) * 0.5];
        const ahead = win.AtlasMapProjection?.activeToFraction?.(lon, lat)
          || { x: (lon + 180) / 360, y: (90 - lat) / 180 };
        const turn = Math.atan2((ahead.y - at.y) * rect.height, (ahead.x - at.x) * rect.width);
        if (Number.isFinite(turn)) arrow.style.transform = `rotate(${turn}rad)`;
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
        // Laid out inside the zoomed sheet: kept its size on screen. An
        // eruption's glowing vent marks its own place.
        dot.style.transform = `scale(${1 / Math.max(0.05, Number(state.mapZoom) || 1)})`;
        turnArrow(dot, at, rect);
        dot.classList.toggle('hidden', Boolean(scene?.isShown()));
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
        if (scene?.isShown()) scene.draw();
      }

      function frameUrl(index, forCloser = false) {
        const lens = win.AtlasMapProjection;
        const subject = lab.subject || activeSubject();
        const parameters = eventParameters(lab.event, {
          frame: index, layer: lab.layer,
          // The scene draws the ash itself; the picture carries the rest.
          ...(!forCloser && sceneMode() ? { ash: 0 } : {}),
          projection: forCloser ? 'equirectangular' : (lens?.activeId?.() || 'equirectangular'),
          centre_lon: forCloser ? 0 : (lens?.centreLongitude?.() || 0),
          ...(subject ? { subject } : {}),
        });
        return `/api/worlds/${encodeURIComponent(lab.worldId)}/cataclysm/frame?${parameters}`;
      }

      /* An eruption played live over the World map (web/cataclysm-scene.js):
         its scrubber runs in fine steps of the eruption's own clock. */
      function sceneMode() {
        return Boolean(lab.reading?.scene && lab.sceneReady && scene && !ownMap()
          && lab.worldId === state.activeWorldId);
      }

      /* An explosive eruption's clock runs slowly through its climax and
         quickens after, so the column, the flows and the spreading cloud
         are seen and the days of ash after them still pass: the
         scrubber's steps are spread over the hours exponentially. Lava's
         clock runs evenly. */
      /* An explosive eruption's clock: the first quarter of the run is
         spent on its opening hours, to a little past its climax, so the
         column, the ring of flows and the cloud's first spread are seen;
         the rest quickens through the days of ash after. Lava's clock runs
         evenly. Mirrored by eruption_film.scene_hours. */
      const OPENING_SHARE = 0.25;
      function sceneClock(scene) {
        if (!scene || scene.style !== 'explosive') return null;
        const end = Number(scene.end_h) || 1;
        const climax = Number(scene.climax_h) || 0.25 * (Number(scene.duration_h) || end);
        const opening = Math.min(1.6 * climax, 0.5 * end);
        const k = Math.max(0.5, Math.min(4.5, 1.2 * Math.log(end / Math.max(opening, 1e-3))));
        return { end, opening, k };
      }

      function sceneHours(position = lab.position, scene = lab.reading.scene) {
        const share = position / SCENE_STEPS;
        const clock = sceneClock(scene);
        if (!clock) return scene.end_h * share;
        if (share <= OPENING_SHARE) return clock.opening * share / OPENING_SHARE;
        const rest = (share - OPENING_SHARE) / (1 - OPENING_SHARE);
        return clock.opening + (clock.end - clock.opening) * Math.expm1(clock.k * rest) / Math.expm1(clock.k);
      }

      function scenePosition(hours, scene = lab.reading.scene) {
        const share = Math.max(0, Math.min(1, hours / (Number(scene.end_h) || 1)));
        const clock = sceneClock(scene);
        if (!clock) return SCENE_STEPS * share;
        const at = Math.max(0, Math.min(clock.end, hours));
        if (at <= clock.opening) return SCENE_STEPS * OPENING_SHARE * at / clock.opening;
        const rest = Math.log1p((at - clock.opening) / (clock.end - clock.opening) * Math.expm1(clock.k)) / clock.k;
        return SCENE_STEPS * (OPENING_SHARE + (1 - OPENING_SHARE) * rest);
      }

      function sceneTimeText(hours) {
        return lab.reading.unit === 'days' ? timeLabel('days', hours / 24) : timeLabel('eruption-hours', hours);
      }

      function showPosition(position) {
        if (!sceneMode()) {
          showFrame(position);
          return;
        }
        lab.position = Math.max(0, Math.min(SCENE_STEPS, Number(position) || 0));
        const hours = sceneHours();
        const scrub = node('cataclysm-frame');
        if (scrub) {
          if (scrub.max !== String(SCENE_STEPS)) scrub.max = String(SCENE_STEPS);
          if (Number(scrub.value) !== Math.round(lab.position)) scrub.value = String(Math.round(lab.position));
        }
        const text = lab.layer === 'event' ? sceneTimeText(hours)
          : lab.layer === 'winter' ? t('The coldest year') : t('The year of the worst harvest');
        const label = node('cataclysm-time');
        if (label && label.textContent !== text) label.textContent = text;
        scrub?.setAttribute('aria-valuetext', text);
        scene.setHours(hours);
        followCamera(hours);
        const was = scene.isShown();
        scene.show(lab.layer === 'event' && isOpen());
        if (was !== scene.isShown()) drawMarker();
        // The caldera's wave, the winter and the harvest are the server's
        // pictures; an eruption with none of them needs no picture.
        const index = Math.round(hours / lab.reading.scene.end_h * (lab.reading.frames - 1));
        const picture = lab.layer !== 'event' || Boolean(lab.reading.tsunami);
        if (!picture) {
          node('cataclysm-overlay-img')?.classList.add('hidden');
          return;
        }
        if (index === lab.frame && node('cataclysm-overlay-img')?.getAttribute('src')) return;
        lab.frame = index;
        const layer = overlay();
        const url = frameUrl(index, false);
        if (layer.getAttribute('src') !== url) layer.setAttribute('src', url);
      }

      function showFrame(index) {
        if (!lab.reading || lab.worldId !== state.activeWorldId) return;
        if (sceneMode()) {
          showPosition(Number(index) / (lab.reading.frames - 1) * SCENE_STEPS);
          return;
        }
        scene?.show(false);
        lab.frame = Math.max(0, Math.min(lab.reading.frames - 1, Number(index) || 0));
        const scrub = node('cataclysm-frame');
        if (scrub && scrub.max !== String(lab.reading.frames - 1)) scrub.max = String(lab.reading.frames - 1);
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
        scene?.show(false);
        node('cataclysm-overlay-img')?.classList.add('hidden');
        node('cataclysm-marker')?.classList.add('hidden');
        const maps = win.AtlasContinentMaps?.instance || globalThis.AtlasContinentMaps?.instance;
        maps?.setToolLayer?.('cataclysm', null);
      }

      function refreshOverlay() {
        if (!isOpen()) return;
        if (lab.reading && lab.worldId === state.activeWorldId) {
          if (sceneMode()) showPosition(lab.position);
          else showFrame(lab.frame);
        } else hideOverlay();
        drawMarker();
      }

      /* ---- playing ------------------------------------------------------ */

      function pause() {
        if (lab.playing !== null && lab.playing !== 'scene') clearTimer(lab.playing);
        lab.playing = null;
        // On a small window a paused eruption keeps the map's room: the
        // panel stays folded to its scrubber until the author asks for the
        // details.
        if (!(smallWindow() && sceneMode() && !lab.detailsWanted)) setCompact(false);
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
        const button = node('btn-cataclysm-play');
        if (sceneMode()) {
          if (lab.position >= SCENE_STEPS) showPosition(0);
          if (button) {
            button.textContent = t('Pause');
            button.setAttribute('aria-pressed', 'true');
          }
          if (lab.layer !== 'event') {
            lab.layer = 'event';
            const layers = node('cataclysm-layer');
            if (layers) layers.value = 'event';
          }
          scene.setMotion(!reducedMotion());
          if (smallWindow() && !lab.detailsWanted) setCompact(true);
          if (!reducedMotion()) {
            // The scene's own frames carry the clock (sceneTick).
            lab.playing = 'scene';
            showPosition(lab.position);
            return;
          }
          lab.playing = setTimer(() => {
            if (lab.position >= SCENE_STEPS) {
              pause();
              return;
            }
            showPosition(Math.min(SCENE_STEPS, lab.position + SCENE_STEPS / (lab.reading.frames - 1)));
          }, PLAY_MS);
          return;
        }
        if (lab.frame >= lab.reading.frames - 1) showFrame(0);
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

      /* Each of the scene's drawn frames moves a playing eruption on. */
      function sceneTick(seconds) {
        if (lab.playing !== 'scene' || !sceneMode()) return;
        // A great eruption's run is longer, so its climax can be watched.
        const span = (lab.reading.scene.vei || 0) >= 6 ? 1.5 * SCENE_SECONDS : SCENE_SECONDS;
        const next = lab.position + seconds / span * SCENE_STEPS;
        if (next >= SCENE_STEPS) {
          showPosition(SCENE_STEPS);
          pause();
          status(endSummary());
          return;
        }
        showPosition(next);
      }

      /* What an eruption left, in a sentence, once it has played through. */
      function endSummary() {
        const reading = lab.reading;
        if (!reading?.scene) return '';
        const worst = reading.places?.[0];
        const when = sceneTimeText(reading.scene.end_h);
        if (!worst) return t('{when}: no named town lies within its reach.', { when });
        return t('{when}: {place}, {fate}.', { when, place: worst.name, fate: fateText(worst).toLowerCase() });
      }

      /* The scene's sheet, loaded and decoded before the eruption plays. */
      async function loadScene(worldId, event, subject) {
        lab.sceneReady = false;
        if (!scene || !lab.reading?.scene || ownMap() || typeof win.Image !== 'function') return false;
        const image = new win.Image();
        image.src = `/api/worlds/${encodeURIComponent(worldId)}/cataclysm/scene?${eventParameters(event, subject ? { subject } : {})}`;
        await image.decode();
        if (lab.worldId !== worldId || lab.event !== event) return false;
        scene.load(lab.reading.scene, image);
        scene.setPlaces(sceneMarks(lab.reading));
        scene.setMotion(!reducedMotion());
        lab.sceneReady = true;
        lab.position = 0;
        return true;
      }

      /* The towns the scene rings, with their ash. */
      function sceneMarks(reading) {
        return (reading.places || []).slice(0, 8).map(place => ({
          name: place.name, lat: place.lat, lon: place.lon, fate: place.fate,
          from_h: place.fate === 'safe' ? null : place.buried_at_h ?? place.ash_from_h ?? null,
          // The map already names the town: the scene adds only what befell it.
          text: place.fate === 'safe' ? t('safe')
            : place.fate === 'buried' && place.buried_by ? t('buried')
              : depthText(place.ash_m),
        }));
      }

      /* Frame the woken volcano's reach on the World map. */
      function frameScene(hours = sceneMode() ? sceneHours() : 0) {
        const scene = lab.reading?.scene;
        const local = scene?.local;
        if (!local || ownMap()) return;
        const half = sceneHalf(scene, hours);
        lab.framedHalf = half;
        context.frameMap?.(local.lat, local.lon, 2 * half / local.km_per_degree);
      }

      /* How far the umbrella's edge has run from the column by an hour
         (eruption.umbrella_at): out as the two-thirds power of time. */
      function umbrellaKm(scene, hours) {
        const share = Math.max(0, Math.min(1, hours / Math.max(Number(scene.spread_h) || 1, 1e-6)));
        return (Number(scene.umbrella_km) || 0) * Math.max(share ** (2 / 3), 0.04);
      }

      /* Half the side of the view an hour of the scene wants. Lava fills
         the view. A small explosive eruption takes in its flows two and a
         half times over and its cloud up to 150 km out. A great one opens
         on its climax, close enough for the ring of flows, and eases out
         as the umbrella spreads over the land, to take in its whole reach
         with room about it. */
      function sceneHalf(scene, hours) {
        const local = scene.local;
        const near = scene.near?.half_km || local.half_km;
        if (scene.style === 'effusive') return 0.95 * near;
        if ((scene.vei || 0) < 5) {
          return Math.min(local.half_km, Math.max(2.5 * near, Math.min(0.9 * (scene.umbrella_km || 0), 150), 30));
        }
        // A great one opens close on its ring of flows.
        const flows = Math.max(((scene.vei || 0) >= 6 ? 1.6 : 2.2) * (Number(scene.pdc_km) || 0), 30);
        const far = Math.min(local.half_km, Math.max(1.3 * (scene.umbrella_km || 0), flows));
        const climax = Number(scene.climax_h) || 0;
        const open = Math.min(far, Math.max(flows, 1.1 * umbrellaKm(scene, climax)));
        const [east, north] = scene.drift_kmh || [0, 0];
        const drifted = Math.hypot(east, north) * 0.5 * Math.min(hours, Number(scene.spread_h) || 0);
        const wanted = Math.max(flows, 1.15 * umbrellaKm(scene, hours) + drifted);
        const spreading = Math.max(open, Math.min(far, wanted));
        if ((scene.vei || 0) < 6) return spreading;
        // Once its cloud has gone, a great one's camera comes back in on
        // what it left: the ignimbrite sheet, the caldera and the thick
        // ash about them.
        const duration = Number(scene.duration_h) || 0;
        const settled = 1.5 * duration;
        const end = Number(scene.end_h) || settled;
        const back = smoothstepOf(settled, settled + 0.35 * (end - settled), hours);
        const deposit = Math.min(far, Math.max(3 * (Number(scene.pdc_km) || 0), 0.45 * (scene.umbrella_km || 0)));
        return spreading + (deposit - spreading) * back;
      }

      function smoothstepOf(low, high, value) {
        const k = Math.max(0, Math.min(1, (value - low) / Math.max(high - low, 1e-9)));
        return k * k * (3 - 2 * k);
      }

      /* While the eruption plays the camera follows the umbrella out,
         until the author moves the map. */
      function followCamera(hours) {
        if (!lab.followCamera || !lab.sceneReady || !lab.framedHalf) return;
        const scene = lab.reading?.scene;
        if (!scene || scene.style !== 'explosive') return;
        const half = sceneHalf(scene, hours);
        if (Math.abs(half - lab.framedHalf) / lab.framedHalf > 0.015) frameScene(hours);
      }

      /* Where a played eruption first opens: an explosive one at its
         climax, its column standing and its first flows pouring out; lava
         as it runs. */
      function dramaticHours(scene) {
        const duration = Number(scene?.duration_h) || 0;
        if (scene?.style !== 'explosive') return 0.12 * duration;
        return scene.climax_h !== null && Number.isFinite(Number(scene.climax_h))
          ? Number(scene.climax_h) : 0.25 * duration;
      }

      function dramaticPosition(scene) {
        return Math.max(0, Math.min(SCENE_STEPS, scenePosition(dramaticHours(scene), scene)));
      }

      /* On a small window the panel folds to its playing strip while the
         eruption plays, and the map takes the room; it opens again when the
         eruption stops or the author asks for the details. */
      function smallWindow() {
        const width = win.innerWidth || 0;
        const height = win.innerHeight || 0;
        return width > 0 && (width < 1200 || height < 800);
      }

      function setCompact(on) {
        const panel = node('cataclysm-lab-panel');
        if (!panel) return;
        const was = panel.classList.contains('is-compact');
        panel.classList.toggle('is-compact', Boolean(on));
        const details = node('btn-cataclysm-details');
        if (details) details.hidden = !on;
        if (Boolean(on) !== was && lab.sceneReady) {
          // Framed again once the map has its new size.
          const later = win.setTimeout?.bind(win);
          if (later) later(() => frameScene(), 160);
          else frameScene();
        }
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
        lab.detailsWanted = false;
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
          lab.sceneReady = false;
          lab.frame = 0;
          scene?.show(false);
          renderResult();
          if (data.scene) {
            try {
              await loadScene(worldId, data.event, lab.subject);
            } catch (_) {
              lab.sceneReady = false;
            }
            if (version !== runVersion || worldId !== state.activeWorldId || !initialized) return;
            lab.followCamera = true;
            if (lab.sceneReady) frameScene(dramaticHours(lab.reading.scene));
          }
          status(data.finer_ground
            ? t('Played using this map’s finer ground and sea depths. Scrub or play it through; nothing has changed in the world.')
            : t('Played. Scrub or play it through; nothing has changed in the world.'));
          // With reduced motion the frames do not run by themselves; Play
          // is still there. An eruption opens where it is at its most striking and plays
          // on from there.
          if (reducedMotion()) {
            if (sceneMode()) showPosition(dramaticPosition(lab.reading.scene));
            else showFrame(lab.reading.frames - 1);
          } else {
            if (sceneMode()) showPosition(dramaticPosition(lab.reading.scene));
            else showFrame(0);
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
          if (facts.volcano) add(t('Volcano'), facts.volcano);
          add(t('Explosivity'), `${t('VEI {vei}', { vei: facts.vei })} · ${t(VEI_WORDS[facts.vei] || '')}`);
          if (facts.style) {
            add(t('How it erupted'), facts.style === 'effusive'
              ? t('Lava poured out: {magma}', { magma: t(MAGMA_WORDS[facts.magma] || facts.magma) })
              : t('It blew apart: {magma}', { magma: t(MAGMA_WORDS[facts.magma] || facts.magma) }));
          }
          const volumeDigits = Math.max(0, 2 - Math.floor(Math.log10(Math.max(facts.volume_km3, 1e-9))));
          if (reading.event?.ash_toward != null && facts.style !== 'effusive') {
            add(t('Ash was sent'), t('Toward the {direction}, at the season’s wind speed',
              { direction: headingWord(reading.event.ash_toward) }));
          }
          add(t('Erupted volume'), displayUnit('volume-km3', facts.volume_km3, volumeDigits, { fixed: true }));
          if (facts.plume_km != null) add(t('Column of ash and gas'), displayUnit('distance-km', facts.plume_km, 0));
          if (facts.duration_h != null) add(t('It erupted for'), durationText(facts.duration_h));
          if (facts.style !== 'effusive') add(t('Ash cloud across'), displayUnit('distance-km', facts.umbrella_km * 2, 0));
          const reach = km => t('{distance} from the vent', { distance: displayUnit('distance-km', km, km < 10 ? 1 : 0) });
          if (facts.lava_km > 0) add(t('Lava ran'), `${reach(facts.lava_km)} · ${displayUnit('area-km2', facts.lava_km2, 0)}`);
          if (facts.pdc_km > 0) add(t('Pyroclastic flows ran'), `${reach(facts.pdc_km)} · ${displayUnit('area-km2', facts.pdc_km2, 0)}`);
          if (facts.lahar_km > 0) add(t('Lahars ran down the rivers'), displayUnit('distance-km', facts.lahar_km, facts.lahar_km < 10 ? 1 : 0));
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

      function durationText(hours) {
        if (hours < 1.5) return t('{minutes} minutes', { minutes: Math.round(hours * 60) });
        if (hours < 48) return t('{hours} hours', { hours: Math.round(hours) });
        return t('{days} days', { days: Math.round(hours / 24) });
      }

      /* An ash depth as an author would read it: millimetres, then
         centimetres' worth of metres. */
      function depthText(metres) {
        const value = Number(metres) || 0;
        if (value < 0.1) return displayUnit('precipitation-mm', Math.max(value * 1000, 0.1), value * 1000 < 1 ? 1 : 0);
        return displayUnit('length-m', value, value < 10 ? 1 : 0);
      }

      /* A town's fate in plain words. */
      function fateText(place) {
        const depth = depthText(place.ash_m);
        if (place.fate === 'buried') {
          if (place.buried_by === 'lava') return t('Buried under lava');
          if (place.buried_by === 'ignimbrite') return t('Buried under a pyroclastic flow');
          if (place.buried_by === 'lahar') return t('Buried under lahar mud');
          return t('Buried under {depth} of ash', { depth });
        }
        if (place.fate === 'cut_off') return t('Cut off: {depth} of ash closes the roads and brings roofs down', { depth });
        if (place.fate === 'spoiled') return t('{depth} of ash spoils the harvest and fouls the wells', { depth });
        if (place.fate === 'dusted') return t('A dusting of ash ({depth})', { depth });
        return t('Safe: the wind carries the ash away');
      }

      function eruptionPlace(place, unit) {
        const parts = [t('{distance} {bearing} of the vent', {
          distance: displayUnit('distance-km', place.distance_km, place.distance_km < 10 ? 1 : 0), bearing: t(place.bearing) })];
        if (place.buried_at_h != null) {
          parts.push(t('reached at {when}', { when: unit === 'days' ? timeLabel('days', place.buried_at_h / 24)
            : timeLabel('eruption-hours', place.buried_at_h) }));
        } else if (place.ash_from_h != null && place.fate !== 'safe') {
          parts.push(t('ash from {when}', { when: unit === 'days' ? timeLabel('days', place.ash_from_h / 24)
            : timeLabel('eruption-hours', place.ash_from_h) }));
        }
        if (place.runup_m != null) parts.push(t('wave {height}', { height: displayUnit('length-m', place.runup_m, 1) }));
        return `<li class="cataclysm-fate" data-fate="${escapeHtml(place.fate)}"><span class="cataclysm-fate-mark" aria-hidden="true"></span>
          <span><strong>${escapeHtml(place.name)}</strong> <b>${escapeHtml(fateText(place))}</b>
          <span>${escapeHtml(parts.join(' · '))}</span></span></li>`;
      }

      /* An eruption exports as the map plays it, square about the vent and
         at up to 96 frames between its saved ones; the others as the
         scrubber's frames over a relief map. */
      function exportFits(eruption) {
        const box = node('cataclysm-animation-export');
        const note = box?.querySelector?.('.side-note');
        const frames = node('cataclysm-animation-export-frames');
        if (note) {
          const text = eruption
            ? 'The eruption as the map plays it, framed on the vent: ground, flows, ash and towns, with the time beneath.'
            : 'The frames as the scrubber shows them, over a plain relief map with the time beneath.';
          note.setAttribute('data-i18n', text);
          note.textContent = t(text);
        }
        if (frames) {
          frames.max = eruption ? '96' : '24';
          if (eruption && Number(frames.value) === 24) frames.value = '48';
          if (!eruption && Number(frames.value) > 24) frames.value = '24';
        }
      }

      function renderResult() {
        const reading = lab.reading;
        const host = node('cataclysm-result');
        if (!host || !reading) return;
        host.hidden = false;
        exportFits(reading.kind === 'eruption');
        const layers = node('cataclysm-layer');
        if (layers) {
          layers.innerHTML = reading.layers.map(id => `<option value="${id}">${escapeHtml(t(reading.kind === 'impact' && id === 'winter' ? 'Impact winter' : LAYERS[id]))}</option>`).join('');
          layers.value = lab.layer;
          layers.closest('label').hidden = reading.layers.length < 2;
        }
        const scrub = node('cataclysm-frame');
        if (scrub) {
          scrub.max = String(reading.scene ? SCENE_STEPS : reading.frames - 1);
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
          places.innerHTML = reading.kind === 'eruption' && reading.places.length
            ? reading.places.map(place => eruptionPlace(place, reading.unit)).join('')
            : reading.places.length ? reading.places.map((place) => {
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
            const key = reading.kind === 'eruption'
              ? 'Also stage what it left (lava, flow deposits, a caldera) in Sculpt terrain, to apply with a rebuild'
              : reading.world_edits?.length ? 'Also stage the change on the World map for review and rebuilding'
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
        // The server names a volcano it knows; one the panel was handed
        // keeps the name it came with.
        const volcano = reading.facts?.volcano
          || (lab.volcano?.name && lab.volcano.id === reading.event?.volcano ? lab.volcano.name : '');
        const names = {
          eruption: volcano ? t('The waking of {volcano}', { volcano })
            : nearest ? t('The great eruption near {place}', { place: nearest }) : t('The great eruption'),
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
        setCompact(false);
        scene?.clear();
        lab.sceneReady = false;
        lab.volcano = null;
        lab.reading = null;
        lab.event = null;
        lab.place = null;
        lab.worldId = null;
        const host = node('cataclysm-result');
        if (host) host.hidden = true;
        hideOverlay();
        syncPlace();
      }

      /* Wake a placed volcano (its Compendium page, the cell inspector or a
         click): the lab opens on it and plays the eruption its kind has. */
      async function wake(site) {
        if (!site || !Number.isFinite(Number(site.lat)) || !Number.isFinite(Number(site.lon))) return;
        if (!initialized) init();
        const panel = node('cataclysm-lab-panel');
        if (panel?.classList.contains('hidden')) node('btn-cataclysm-lab')?.click?.();
        if (lab.reading && lab.worldId !== state.activeWorldId) clearResult();
        lab.kind = 'eruption';
        if (!site.kind) {
          // A page names the volcano; the world's list says what kind it is.
          await loadVolcanoes();
          const known = lab.volcanoes.rows.find(row => row.id === String(site.id));
          if (known) site = { ...known, ...site, kind: known.kind };
        }
        chooseVolcano(site);
        renderKinds();
        renderControls();
        drawMarker();
        status(t('Waking {name}…', { name: lab.volcano?.name || t('the volcano') }));
        await run();
      }

      function close() {
        pause();
        setCompact(false);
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
        listen(node('cataclysm-controls'), 'keydown', handleControlKey);
        listen(node('cataclysm-controls'), 'click', (event) => {
          if (event.target?.closest?.('#btn-cataclysm-ash')) togglePicking(event, 'ash');
        });
        listen(node('btn-cataclysm-pick'), 'click', event => togglePicking(event));
        listen(node('cataclysm-lat'), 'change', typedPlace);
        listen(node('cataclysm-lon'), 'change', typedPlace);
        listen(node('btn-cataclysm-run'), 'click', run);
        listen(node('btn-cataclysm-play'), 'click', play);
        listen(node('btn-cataclysm-details'), 'click', () => {
          lab.detailsWanted = true;
          setCompact(false);
          node('btn-cataclysm-play')?.focus?.();
        });
        listen(win, 'resize', () => { if (!smallWindow()) setCompact(false); });
        listen(node('cataclysm-frame'), 'input', (event) => {
          pause();
          if (sceneMode()) showPosition(Number(event.target.value));
          else showFrame(Number(event.target.value));
        });
        listen(node('cataclysm-layer'), 'change', (event) => {
          pause();
          lab.layer = event.target.value;
          if (sceneMode()) {
            lab.frame = -1;
            showPosition(lab.position);
          } else showFrame(lab.frame);
        });
        scene?.onTick(sceneTick);
        listen(node('btn-cataclysm-keep'), 'click', keep);
        listen(node('map-viewport'), 'click', pickOnMap, true);
        // The author taking the map stops the camera following the cloud.
        const holdCamera = () => { lab.followCamera = false; };
        listen(node('map-container'), 'wheel', holdCamera, { passive: true });
        listen(node('map-container'), 'pointerdown', holdCamera);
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
        if (win.MutationObserver && doc.documentElement) {
          unitObserver = new win.MutationObserver(() => { if (isOpen()) renderControls(); });
          unitObserver.observe(doc.documentElement, {
            attributes: true, attributeFilter: ['data-unit-system'] });
        }
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        runVersion += 1;
        close();
        animation?.dispose?.();
        scene?.dispose();
        resizeObserver?.disconnect();
        unitObserver?.disconnect();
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
        wake,
        showFrame,
        eventQuery,
        sceneHours: () => (lab.reading?.scene ? sceneHours() : null),
        sceneLayout: () => (scene?.isShown() ? scene.layout() : null),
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

    return { create, timeLabel, fromSlider, toSlider, roundValue, valueFromShown,
      clampControlValue, veiFor, headingTo, headingWord, KINDS, WAKE_VOLUME, SLIDER_STEPS, COARSE_STEPS };
  }));
