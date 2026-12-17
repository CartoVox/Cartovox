/* The Climate place's "Change the planet" section: another tilt, day, star
   or orbit for a built world, previewed before anything is rebuilt.

   The sliders start from the world's own settings and move within the
   bounds the config allows (world/config.py LIMITS, sent by
   GET /planet-whatif). Letting go of one asks the server for a coarse
   preview (POST /planet-whatif, world/planet_whatif.py): the world's own
   ground solved as it is and with the changed planet, its Köppen classes,
   biomes, temperature and rain side by side or under a swipe, and a few
   lines on what changed. Nothing is written. "Review and rebuild" sends the
   previewed settings to the Climate Lab's rebuild (POST /climate-apply),
   which says what it will do and asks first; the finished job's review of
   what changed shows here. Created by the Climate controller
   (web/climate-lab.js), which shares its plumbing. */
(function attachAtlasPlanetWhatif(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPlanetWhatif = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function planetWhatifModule() {
    'use strict';
    const Units = typeof module !== 'undefined' && module.exports
      ? require('./units.js') : globalThis.AtlasUnits;
    const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
      ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
    const changeName = data => globalThis.AtlasInterfaceLanguage?.say?.(data.i18n?.label, data.label) ?? data.label;
    const generatorLine = notice => {
      const said = globalThis.AtlasInterfaceLanguage?.sayAll?.(notice) ?? notice;
      return `${said.title}. ${said.detail || ''}`;
    };

    // Each slider: the setting it moves, whether it slides on a log scale
    // (a day of 1 hour to 2,000; a star of 0.0001 Suns to 1,000) and how
    // its value is written.
    const CONTROLS = Object.freeze([
      Object.freeze({ field: 'axial_tilt_deg', id: 'planet-whatif-tilt', log: false, digits: 1, unit: '°' }),
      Object.freeze({ field: 'day_length_hours', id: 'planet-whatif-day', log: true, unit: ' h' }),
      Object.freeze({ field: 'star_luminosity_solar', id: 'planet-whatif-light', log: true, unit: ' L☉' }),
      Object.freeze({ field: 'orbital_distance_au', id: 'planet-whatif-orbit', log: true, unit: ' AU' }),
      Object.freeze({ field: 'orbital_eccentricity', id: 'planet-whatif-eccentricity', log: false, digits: 3, unit: '' }),
    ]);
    const VIEWS = Object.freeze([
      ['koppen', 'Köppen'], ['biomes', 'Biomes'], ['temperature', 'Temperature'], ['rain', 'Rain'],
    ]);
    //: How long after the last slider moves the preview is asked for.
    const SETTLE_MS = 350;

    /* A setting as the panel writes it: three significant figures, fewer
       trailing zeros. */
    function written(value, unit = '') {
      const number = Number(value);
      if (!Number.isFinite(number)) return '—';
      const digits = Math.abs(number) >= 100 ? 0 : Math.abs(number) >= 1 ? 2 : 4;
      return `${deviceNumber(Number(number.toPrecision(3)), { maximumFractionDigits: digits })}${unit}`;
    }

    /* A slider position as the setting's value, and back. The sliders
       move freely (step "any"), so a world's own 23.44° sits where it is
       rather than on the nearest step; a moved value is rounded. */
    function fromSlider(control, raw) {
      const number = Number(raw);
      return control.log ? Number((10 ** number).toPrecision(3)) : Number(number.toFixed(control.digits));
    }
    function toSlider(control, value) {
      return control.log ? Math.log10(Math.max(Number(value), 1e-12)) : Number(value);
    }

    /* The year in local days under the draft, from the world's own year by
       Kepler's law: P ~ sqrt(a^3 / M), counted in the draft's days. Mirrors
       world/planet_whatif.py resolve(year_follows_orbit=True). */
    function keplerYear(settings, draft) {
      const scale = Math.sqrt((draft.orbital_distance_au / settings.orbital_distance_au) ** 3
        / (draft.star_mass_solar / settings.star_mass_solar))
        * settings.day_length_hours / draft.day_length_hours;
      return settings.year_length_days * scale;
    }

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const request = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      const requestConfirmation = context.requestConfirmation || (async () => false);
      const startJob = context.startJob || (() => false);
      const schedule = context.setTimeout || ((fn, ms) => globalThis.setTimeout(fn, ms));
      const unschedule = context.clearTimeout || (id => globalThis.clearTimeout(id));
      const el = id => doc.getElementById?.(id) || null;
      const ownedListeners = [];
      let initialized = false;
      let describedRaw = null;    // GET /planet-whatif for the open world
      let described = null;       // the same, said in the reader's language
      let draft = null;           // the settings the sliders ask for
      let shown = null;           // the last preview, for the world it was made on
      let review = null;          // the last rebuild's review, likewise
      let view = 'koppen';
      let mode = 'swipe';
      let swipe = 50;
      let loadVersion = 0;
      let previewVersion = 0;
      let applyVersion = 0;
      let timer = null;
      let warmed = null;          // the world whose own look was asked to warm

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      function status(text) {
        const line = el('planet-whatif-status');
        if (line) line.textContent = text || '';
      }

      /* What differs from the world: only these are sent. */
      function changes() {
        if (!described || !draft) return {};
        const out = {};
        for (const [field, value] of Object.entries(draft)) {
          if (field === 'year_length_days') continue;
          if (value !== described.settings[field]) out[field] = value;
        }
        return out;
      }

      function followsOrbit() {
        return Boolean(el('planet-whatif-kepler')?.checked) && !described?.spin_locked;
      }

      /* The readouts beside each slider, the star menu and the year line. */
      function sync() {
        if (!described || !draft) return;
        for (const control of CONTROLS) {
          const output = el(`${control.id}-value`);
          if (output) output.textContent = written(draft[control.field], control.unit);
        }
        const year = el('planet-whatif-year');
        if (year) {
          const own = described.settings.year_length_days;
          const next = followsOrbit() ? keplerYear(described.settings, draft) : own;
          year.textContent = described.spin_locked
            ? t('This world’s spin is locked to its orbit, which sets its day and year.')
            : Math.abs(next - own) / own < 1e-6
              ? t('Year: {days} local days', { days: written(own) })
              : t('Year: {from} → {to} local days', { from: written(own), to: written(next) });
        }
        const day = el('planet-whatif-day');
        if (day) day.disabled = Boolean(described.spin_locked);
        const reset = el('btn-planet-whatif-reset');
        if (reset) reset.disabled = !Object.keys(changes()).length;
      }

      /* The sliders at the world's own settings, within the config's bounds. */
      function fillControls() {
        if (!described) return;
        draft = { ...described.settings };
        for (const control of CONTROLS) {
          const input = el(control.id);
          if (!input) continue;
          const [low, high] = described.limits[control.field];
          input.min = String(toSlider(control, low));
          input.max = String(toSlider(control, high));
          input.step = 'any';
          input.value = String(toSlider(control, draft[control.field]));
        }
        fillStars('own');
        sync();
      }

      /* The star menu in the reader's language, keeping its choice. */
      function fillStars(chosen) {
        const star = el('planet-whatif-star');
        if (!star || !described) return;
        star.innerHTML = [`<option value="own">${escapeHtml(t('This world’s star'))}</option>`,
          ...described.star_types.map(row => `<option value="${escapeHtml(row.id)}">${escapeHtml(row.name)}</option>`),
          `<option value="custom" hidden>${escapeHtml(t('A star of your own'))}</option>`].join('');
        star.value = chosen || 'own';
      }

      /* The first touch on a world starts its own coarse look solving on
         the server, so the first preview waits only for the changed planet. */
      function warm() {
        const worldId = state.activeWorldId;
        if (!worldId || warmed === worldId || typeof request !== 'function') return;
        warmed = worldId;
        Promise.resolve(request(`/api/worlds/${encodeURIComponent(worldId)}/planet-whatif?warm=1`))
          .catch(() => {});
      }

      function sliderMoved(event) {
        const control = CONTROLS.find(row => row.id === event?.target?.id);
        if (!control || !draft) return;
        warm();
        draft[control.field] = fromSlider(control, event.target.value);
        if (control.field === 'star_luminosity_solar') {
          const star = el('planet-whatif-star');
          if (star) star.value = 'custom';
        }
        sync();
        stale();
      }

      /* A kind of star sets its light and mass; keeping the sunlight moves
         the orbit so the planet gets what it gets now (flux ~ L / d^2). */
      function starChosen() {
        const star = el('planet-whatif-star');
        if (!star || !described || !draft) return;
        warm();
        const own = described.settings;
        const kind = described.star_types.find(row => row.id === star.value);
        if (star.value === 'own') {
          draft.star_luminosity_solar = own.star_luminosity_solar;
          draft.star_mass_solar = own.star_mass_solar;
          draft.orbital_distance_au = own.orbital_distance_au;
        } else if (kind) {
          draft.star_luminosity_solar = kind.luminosity_solar;
          draft.star_mass_solar = kind.mass_solar;
          if (el('planet-whatif-keep-light')?.checked) {
            const [low, high] = described.limits.orbital_distance_au;
            const distance = own.orbital_distance_au
              * Math.sqrt(kind.luminosity_solar / own.star_luminosity_solar);
            draft.orbital_distance_au = Number(Math.min(high, Math.max(low, distance)).toPrecision(4));
          }
        }
        for (const control of CONTROLS) {
          const input = el(control.id);
          if (input) input.value = String(toSlider(control, draft[control.field]));
        }
        sync();
        settle();
      }

      function stale() {
        const host = el('planet-whatif-result');
        if (host && shown) host.setAttribute('aria-busy', 'true');
      }

      /* Ask for the preview once the sliders are let go. */
      function settle() {
        if (timer !== null) unschedule(timer);
        timer = schedule(() => { timer = null; run(); }, SETTLE_MS);
      }

      async function run() {
        const worldId = state.activeWorldId;
        const asked = changes();
        const host = el('planet-whatif-result');
        if (!worldId || !described?.available || typeof request !== 'function') return;
        const version = ++previewVersion;
        if (!Object.keys(asked).length) {
          shown = null;
          render();
          status('');
          return;
        }
        stale();
        status(t('Solving this world’s climate with the planet you set…'));
        try {
          const answer = await request(`/api/worlds/${encodeURIComponent(worldId)}/planet-whatif`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ changes: asked, year_follows_orbit: followsOrbit() }) });
          const data = await answer.json();
          if (version !== previewVersion || state.activeWorldId !== worldId || !initialized) return;
          if (answer.status === 409 && data.superseded) return;
          if (!answer.ok) throw new Error(sayAll(data).error || t('The preview could not be made.'));
          shown = { worldId, data, asked };
          review = null;
          status(t('Preview solved in {seconds} s. Nothing is saved.', { seconds: deviceNumber(data.seconds, { maximumFractionDigits: 1 }) }));
          render();
        } catch (error) {
          if (version !== previewVersion || !initialized) return;
          host?.removeAttribute?.('aria-busy');
          status(error.message);
        }
      }

      /* One reading's two pictures: under a swipe, or side by side. */
      function pictures(data) {
        const maps = data.maps?.[view] || {};
        const before = maps.before || maps.before_png;
        const after = maps.after || maps.after_png;
        const valid = url => typeof url === 'string' && /^data:image\/png;base64,[a-z0-9+/]+=*$/i.test(url);
        if (!valid(before) || !valid(after)) {
          return `<p class="side-note">${escapeHtml(t('This reading has no pictures for this world.'))}</p>`;
        }
        const size = `width="${data.width}" height="${data.height}"`;
        const label = t(VIEWS.find(row => row[0] === view)?.[1] || view);
        if (mode === 'side') {
          return `<div class="climate-comparison-pair planet-whatif-pair">
            <figure><figcaption>${escapeHtml(t('Now'))}</figcaption><img src="${before}" ${size} alt="${escapeHtml(t('{label}: this world now', { label }))}"></figure>
            <figure><figcaption>${escapeHtml(t('What if'))}</figcaption><img src="${after}" ${size} alt="${escapeHtml(t('{label}: with the planet you set', { label }))}"></figure>
          </div>`;
        }
        return `<figure class="planet-whatif-swipe" data-swipe="${swipe}">
            <img class="planet-whatif-now" src="${before}" ${size} alt="${escapeHtml(t('{label}: this world now', { label }))}">
            <img class="planet-whatif-then" src="${after}" ${size} alt="${escapeHtml(t('{label}: with the planet you set', { label }))}" style="clip-path:inset(0 0 0 ${swipe}%)">
            <span class="planet-whatif-tag planet-whatif-tag-now" aria-hidden="true">${escapeHtml(t('Now'))}</span>
            <span class="planet-whatif-tag planet-whatif-tag-then" aria-hidden="true">${escapeHtml(t('What if'))}</span>
          </figure>
          <input type="range" id="planet-whatif-swipe" class="planet-whatif-swipe-range" min="0" max="100" step="1" value="${swipe}"
                 aria-label="${escapeHtml(t('Swipe between this world now and the what-if'))}">`;
      }

      /* The key under the pictures: the Köppen classes on either map, or
         the shared scale of a temperature or rain picture. */
      function key(data) {
        if (view === 'koppen') {
          const rows = sayAll(data.maps?.koppen?.legend || [])
            .filter(row => Math.max(row.before_share, row.after_share) >= 0.01)
            .sort((a, b) => b.after_share - a.after_share);
          return `<ul class="planet-whatif-key" aria-label="${escapeHtml(t('Köppen classes on the two maps'))}">${rows.map(row => `
            <li title="${escapeHtml(`${row.name}: ${written(row.before_share * 100)}% → ${written(row.after_share * 100)}%`)}">
              <i class="planet-whatif-swatch" style="background:${escapeHtml(row.colour)}"></i>${escapeHtml(row.code)}</li>`).join('')}</ul>`;
        }
        if (view === 'temperature' || view === 'rain') {
          const scale = data.maps?.[view]?.scale;
          if (!scale || !Array.isArray(scale.colours)) return '';
          const kind = view === 'temperature' ? 'temperature-c' : 'precipitation-mm-year';
          return `<div class="climate-comparison-legend">
            <span class="climate-comparison-ramp" aria-hidden="true" style="background:linear-gradient(to right,${scale.colours.map(escapeHtml).join(',')})"></span>
            <div><span>${escapeHtml(Units.format(kind, scale.min, { digits: 0 }))}</span><span>${escapeHtml(Units.format(kind, scale.max, { digits: 0 }))}</span></div>
          </div>`;
        }
        return '';
      }

      /* One line of the account, in the reader's language and units. The
         temperature and rain lines are written here from their figures, so
         they follow the unit setting; the others are the server's own. */
      function line(row, said) {
        const way = row.change > 0;
        if (row.kind === 'land_temperature') {
          return t(way ? 'Land averages {after}, {change} warmer than now.' : 'Land averages {after}, {change} colder than now.', {
            after: Units.format('temperature-c', row.after),
            change: Units.format('temperature-delta-c', Math.abs(row.change)) });
        }
        if (row.kind === 'seasonal_swing') {
          return t(way ? 'Summer and winter lie {change} further apart.' : 'Summer and winter lie {change} closer together.', {
            change: Units.format('temperature-delta-c', Math.abs(row.change)) });
        }
        if (row.kind === 'land_rain') {
          return t(row.change_pct > 0 ? 'Rain over land rises by {change}%, to {after} a year.' : 'Rain over land falls by {change}%, to {after} a year.', {
            change: deviceNumber(Math.abs(row.change_pct), { maximumFractionDigits: 1 }),
            after: Units.format('precipitation-mm', row.after, { digits: 0 }) });
        }
        return said?.text || row.text || '';
      }

      function renderReview(host) {
        const made = review && review.worldId === state.activeWorldId ? review.data : null;
        if (!made || !Array.isArray(made.rows)) return '';
        const reading = (value, unit) => {
          if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
          if (unit === 'share of land') return `${deviceNumber(value * 100, { maximumFractionDigits: 1 })}%`;
          return `${deviceNumber(value, { maximumFractionDigits: unit === 'mm/year' ? 0 : 1 })}${unit === 'cells' ? '' : ` ${unit === 'mm/year' ? t('mm a year') : unit}`}`;
        };
        return `<h5>${escapeHtml(t('What changed'))}</h5><p class="side-note">${escapeHtml(made.label || '')}</p>`
          + made.rows.map(row => `<div class="cell-reading"><span>${escapeHtml(t(row.label))}</span>
            <strong>${escapeHtml(reading(row.before, row.unit))} → ${escapeHtml(reading(row.after, row.unit))}</strong></div>`).join('');
      }

      function render() {
        const host = el('planet-whatif-result');
        const rebuild = el('btn-planet-whatif-rebuild');
        if (!host) return;
        host.removeAttribute?.('aria-busy');
        const data = shown && shown.worldId === state.activeWorldId ? shown.data : null;
        if (rebuild) rebuild.hidden = !data;
        if (!data) {
          host.innerHTML = renderReview(host);
          return;
        }
        const said = sayAll(data);
        const pressed = (value, current) => `aria-pressed="${value === current}"`;
        host.innerHTML = `<div class="planet-whatif-switch" role="group" aria-label="${escapeHtml(t('Which reading the preview shows'))}">
            ${VIEWS.map(([id, name]) => `<button type="button" class="pill-btn" data-whatif-view="${id}" ${pressed(id, view)}>${escapeHtml(t(name))}</button>`).join('')}
          </div>
          <div class="planet-whatif-switch" role="group" aria-label="${escapeHtml(t('How the two worlds are shown'))}">
            <button type="button" class="pill-btn" data-whatif-mode="swipe" ${pressed('swipe', mode)}>${escapeHtml(t('Swipe'))}</button>
            <button type="button" class="pill-btn" data-whatif-mode="side" ${pressed('side', mode)}>${escapeHtml(t('Side by side'))}</button>
          </div>
          <div class="planet-whatif-pictures">${pictures(data)}</div>
          ${key(data)}
          <h5>${escapeHtml(t('What changes'))}</h5>
          <ul class="planet-whatif-summary">${(data.summary || []).map((row, index) =>
            `<li data-kind="${escapeHtml(row.kind)}">${escapeHtml(line(row, said.summary?.[index]))}</li>`).join('')}</ul>
          <p class="side-note">${escapeHtml(said.statement || '')}</p>`;
      }

      /* A click in the result: another reading, another way to show it. */
      function resultClicked(event) {
        const button = event?.target?.closest?.('[data-whatif-view],[data-whatif-mode]');
        if (!button) return;
        if (button.dataset.whatifView) view = button.dataset.whatifView;
        if (button.dataset.whatifMode) mode = button.dataset.whatifMode;
        render();
      }

      /* The swipe moves the clip on the what-if picture, nothing else. */
      function resultInput(event) {
        if (event?.target?.id !== 'planet-whatif-swipe') return;
        swipe = Number(event.target.value) || 0;
        const then = el('planet-whatif-result')?.querySelector?.('.planet-whatif-then');
        if (then) then.style.clipPath = `inset(0 0 0 ${swipe}%)`;
        const figure = el('planet-whatif-result')?.querySelector?.('.planet-whatif-swipe');
        if (figure?.dataset) figure.dataset.swipe = String(swipe);
      }

      function reset() {
        if (!described) return;
        previewVersion += 1;
        if (timer !== null) { unschedule(timer); timer = null; }
        shown = null;
        fillControls();
        render();
        status('');
      }

      /* Send the previewed settings to the Climate Lab's rebuild: it says
         what it will do and how long it takes, and asks first. */
      async function rebuild() {
        const worldId = state.activeWorldId;
        const previewed = shown && shown.worldId === worldId ? shown : null;
        if (!worldId || !previewed) return;
        const fields = { ...previewed.data.fields };
        const version = ++applyVersion;
        const current = () => initialized && version === applyVersion && state.activeWorldId === worldId;
        const url = `/api/worlds/${encodeURIComponent(worldId)}/climate-apply`;
        const post = body => request(url, { method: 'POST',
          headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        const button = el('btn-planet-whatif-rebuild');
        if (button) button.disabled = true;
        try {
          const answer = await post({ changes: fields, preview: true });
          const data = await answer.json();
          if (!answer.ok) throw new Error(sayAll(data).error || t('the rebuild could not be planned'));
          if (!current()) return;
          const description = [
            `${changeName(data)}.`,
            t('The whole world is simulated again with this planet: the same seed and ground, worn again under the new climate. Places keep their names where they are still there, your edits are kept, and the world as it is now stays in its history as a restore point.'),
            globalThis.AtlasInterfaceLanguage?.say?.(data.estimate?.i18n?.text, data.estimate?.text || '')
              ?? (data.estimate?.text || ''),
            data.generator?.title ? generatorLine(data.generator) : '',
          ].filter(Boolean).join(' ');
          if (!await requestConfirmation({
            eyebrow: t('Climate'),
            title: t('Rebuild this world with the planet you previewed?'),
            description,
            confirmLabel: t('Apply and rebuild'),
          })) return;
          if (!current()) return;
          const started = await post({ changes: fields });
          const result = await started.json();
          if (!started.ok) throw new Error(sayAll(result).error || t('the rebuild could not start'));
          if (!current()) return;
          status(t('Rebuilding: {label}.', { label: changeName(result) }));
          startJob(worldId, { kind: 'climate', startText: changeName(result),
            subtitle: t('Climate · whole rebuild'),
            doneText: t('{label}. A restore point is in this world’s history.', { label: changeName(result) }),
            onComplete: job => {
              const made = job?.outputs?.climate_review;
              if (made) review = { worldId, data: made };
              if (state.activeWorldId === worldId) status('');
              render();
            },
            onFailure: job => {
              if (current()) status(job?.error || t('The rebuild failed. Check the build window for details.'));
            },
            onCancel: () => {
              if (current()) status(t('The rebuild was cancelled.'));
            } });
        } catch (error) {
          if (current()) status(error.message);
        } finally {
          if (button) button.disabled = false;
        }
      }

      /* The world's settings and bounds; the section hides on a world the
         what-if cannot read (a flat sheet, a ring) and says why on a moon. */
      async function load() {
        const worldId = state.activeWorldId;
        const section = el('planet-whatif');
        if (!worldId || typeof request !== 'function' || !section) return;
        const version = ++loadVersion;
        try {
          const answer = await request(`/api/worlds/${encodeURIComponent(worldId)}/planet-whatif`);
          const raw = await answer.json();
          const data = sayAll(raw);
          if (version !== loadVersion || state.activeWorldId !== worldId || !initialized) return;
          if (!answer.ok) {
            describedRaw = null;
            described = null;
            section.hidden = true;
            return;
          }
          describedRaw = raw;
          described = data;
          section.hidden = false;
          const body = el('planet-whatif-body');
          if (body) body.hidden = !data.available;
          const note = el('planet-whatif-unavailable');
          if (note) note.textContent = data.available ? '' : (data.reason || '');
          fillControls();
          render();
        } catch (_error) {
          if (version === loadVersion) section.hidden = true;
        }
      }

      function open() {
        if (!initialized) return null;
        if (described) { sync(); render(); return null; }
        return load();
      }

      /* Another world, or this one rebuilt: start again from the world as
         it now is; a review stays on its own world. */
      async function worldChanged(worldId) {
        if (!initialized || worldId !== state.activeWorldId) return;
        loadVersion += 1;
        previewVersion += 1;
        applyVersion += 1;
        if (timer !== null) { unschedule(timer); timer = null; }
        describedRaw = null;
        described = null;
        draft = null;
        shown = null;
        warmed = null;
        status('');
        render();
        const panel = el('climate-lab-panel');
        if (panel && !panel.classList?.contains?.('hidden')) await load();
      }

      function onLanguage() {
        if (!describedRaw) return;
        described = sayAll(describedRaw);
        const note = el('planet-whatif-unavailable');
        if (note) note.textContent = described.available ? '' : (described.reason || '');
        fillStars(el('planet-whatif-star')?.value);
        sync();
        render();
      }

      function init() {
        if (initialized) return controller;
        if (!el('planet-whatif')) return controller;
        initialized = true;
        for (const control of CONTROLS) {
          listen(el(control.id), 'input', sliderMoved);
          listen(el(control.id), 'change', settle);
        }
        listen(el('planet-whatif-star'), 'change', starChosen);
        listen(el('planet-whatif-keep-light'), 'change', () => { if (el('planet-whatif-star')?.value !== 'own') starChosen(); });
        listen(el('planet-whatif-kepler'), 'change', () => { sync(); settle(); });
        listen(el('btn-planet-whatif-reset'), 'click', reset);
        listen(el('btn-planet-whatif-rebuild'), 'click', rebuild);
        listen(el('planet-whatif-result'), 'click', resultClicked);
        listen(el('planet-whatif-result'), 'input', resultInput);
        listen(doc.defaultView, 'atlas:interface-language-changed', onLanguage);
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        loadVersion += 1;
        previewVersion += 1;
        applyVersion += 1;
        if (timer !== null) { unschedule(timer); timer = null; }
        while (ownedListeners.length) {
          const listener = ownedListeners.pop();
          listener.target.removeEventListener?.(listener.type, listener.handler, listener.options);
        }
      }

      const controller = Object.freeze({
        init, dispose, open, load, run, reset, rebuild, worldChanged,
        changes, draft: () => (draft ? { ...draft } : null),
        shown: () => (shown ? { ...shown } : null),
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, keplerYear, written, CONTROLS };
  }));
