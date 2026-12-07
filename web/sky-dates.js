/* One day across every calendar, and the sky at a character's birth
   (world/sky_dates.py).

   The date converter: pick a day in one culture's calendar (or the world's
   own reckoning) and read it in every other, with the season, each moon's
   phase, the day's eclipses and what the Orrery's planets are doing. It
   opens from the Calendars dialog and from a Manuscript scene, where it
   reads the scene's day, hour and year.

   The natal sky: a character page's Born date and birthplace (or home), drawn as an
   engraved wheel of the sky at the birth (GET natal-sky), to download as
   SVG or PDF. It opens from the character's dossier, and the day, hour and
   place can be changed here without touching the page.

   Buttons anywhere open it: data-sky-dates="convert", "scene" or "natal"
   (with data-sky-dates-character). The dialog is built on first use. */
(function attachAtlasSkyDates(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSkyDates = api;
  if (root?.document?.addEventListener) api.install(root);
}(typeof globalThis !== 'undefined' ? globalThis : this, function skyDatesModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
  const language = () => globalThis.__atlasInterfaceLanguage?.language?.() || 'en';
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));

  let host = null;
  let session = null;   // {doc, fetch, worldId, mode, list, character, opener}

  const url = (path, query) => `/api/worlds/${encodeURIComponent(session.worldId)}/${path}${query ? `?${query}` : ''}`;
  const node = id => host?.querySelector(`#${id}`);

  function status(text) {
    const line = node('sky-dates-status');
    if (line) line.textContent = text || '';
  }

  function build(doc) {
    if (host?.isConnected) return host;
    host = doc.createElement('dialog');
    host.id = 'sky-dates';
    host.className = 'calendar-designer sky-dates';
    host.setAttribute('aria-labelledby', 'sky-dates-title');
    host.innerHTML = `<div class="modal-head"><div><span class="eyebrow" data-i18n="Calendars">${escape(t('Calendars'))}</span>
        <h2 id="sky-dates-title"></h2></div>
        <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close Dates and skies'))}" data-i18n-attrs="aria-label">&times;</button></div>
      <form class="calendar-designer-pick sky-dates-pick" id="sky-dates-form">
        <label><span data-i18n="Calendar">${escape(t('Calendar'))}</span><select id="sky-dates-calendar"></select></label>
        <label><span data-i18n="Year">${escape(t('Year'))}</span><input id="sky-dates-year" type="number" step="1" required></label>
        <label><span data-i18n="Month">${escape(t('Month'))}</span><select id="sky-dates-month"></select></label>
        <label><span data-i18n="Day">${escape(t('Day'))}</span><input id="sky-dates-day" type="number" min="1" step="1" required></label>
        <label class="sky-dates-natal-only"><span data-i18n="Hour">${escape(t('Hour'))}</span><input id="sky-dates-hour" type="number" min="0" step="0.001" placeholder="${escape(t('from the page'))}"></label>
        <label class="sky-dates-natal-only"><span data-i18n="Birthplace">${escape(t('Birthplace'))}</span><input id="sky-dates-place" type="text" maxlength="160" placeholder="${escape(t('from the page'))}"></label>
        <button type="submit" class="btn btn-primary btn-sm" id="sky-dates-go"></button>
        <button type="button" class="btn btn-ghost btn-sm sky-dates-natal-only" id="sky-dates-page" data-i18n="Use the page">${escape(t('Use the page'))}</button>
      </form>
      <div class="modal-body calendar-designer-body sky-dates-body" id="sky-dates-body" tabindex="-1" aria-live="polite"></div>
      <div class="modal-foot calendar-designer-foot">
        <span class="calendar-designer-files sky-dates-natal-only">
          <button type="button" class="btn btn-ghost btn-sm" data-sky-dates-file="svg" data-i18n="Natal wheel (SVG)">${escape(t('Natal wheel (SVG)'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-sky-dates-file="pdf" data-i18n="Natal wheel (PDF)">${escape(t('Natal wheel (PDF)'))}</button>
        </span>
        <p id="sky-dates-status" role="status" aria-live="polite"></p>
      </div>`;
    (doc.getElementById('app') || doc.body).append(host);
    host.querySelector('[data-panel-close]').addEventListener('click', () => close());
    host.addEventListener('cancel', event => { event.preventDefault(); close(); });
    node('sky-dates-calendar').addEventListener('change', () => months());
    node('sky-dates-form').addEventListener('submit', event => { event.preventDefault(); go(); });
    node('sky-dates-page').addEventListener('click', () => { clearChoice(); go(); });
    host.addEventListener('click', event => {
      const file = event.target.closest?.('[data-sky-dates-file]');
      if (file) download(file.dataset.skyDatesFile);
    });
    return host;
  }

  function chosenCalendar() {
    const id = node('sky-dates-calendar')?.value;
    return (session?.list?.calendars || []).find(row => row.id === id) || null;
  }

  /* The month picker for the chosen calendar, and its year's first. */
  function months() {
    const calendar = chosenCalendar();
    const select = node('sky-dates-month');
    if (!select || !calendar) return;
    const kept = select.value;
    const rows = (calendar.months || []).map(row => sayAll(row));
    select.innerHTML = rows.map(row => `<option value="${escape(row.value)}">${escape(row.name)}</option>`).join('');
    if (rows.some(row => row.value === kept)) select.value = kept;
    select.closest('label').hidden = calendar.id === 'world';
    const year = node('sky-dates-year');
    if (year && !year.value) year.value = String(calendar.first_year ?? 1);
    const day = node('sky-dates-day');
    const month = rows.find(row => row.value === select.value) || rows[0];
    if (day && month) day.max = String(month.days || 400);
    // The day is required: opened on the first, as the year is, so Convert
    // answers at once rather than being stopped by an empty field.
    if (day && !day.value) day.value = '1';
  }

  function clearChoice() {
    for (const id of ['sky-dates-year', 'sky-dates-day', 'sky-dates-hour', 'sky-dates-place']) {
      const input = node(id);
      if (input) input.value = '';
    }
  }

  async function fetchJson(path, query) {
    const response = await session.fetch(url(path, query));
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(sayAll(body).error || t('The sky could not be read.'));
    return sayAll(body);
  }

  function dateQuery() {
    const query = new URLSearchParams();
    const calendar = chosenCalendar();
    query.set('calendar', calendar?.id || 'world');
    query.set('year', node('sky-dates-year')?.value || '');
    query.set('month', calendar?.id === 'world' ? 'day' : (node('sky-dates-month')?.value || '0'));
    query.set('day', node('sky-dates-day')?.value || '');
    return query;
  }

  function natalQuery() {
    const query = new URLSearchParams({character: session.character || ''});
    if (node('sky-dates-year')?.value && node('sky-dates-day')?.value) {
      for (const [key, value] of dateQuery()) query.set(key, value);
    }
    for (const [key, id] of [['hour', 'sky-dates-hour'], ['place', 'sky-dates-place']]) {
      const value = node(id)?.value?.trim();
      if (value) query.set(key, value);
    }
    return query;
  }

  function datesHtml(dates) {
    return `<table class="sky-dates-table"><thead><tr><th>${escape(t('Calendar'))}</th><th>${escape(t('Date'))}</th><th>${escape(t('Festivals'))}</th></tr></thead><tbody>${
      (dates || []).map(row => {
        const said = sayAll(row);
        return `<tr><th scope="row">${escape(said.culture || '')}</th><td>${escape(said.long || said.text || '')}</td><td>${escape((said.festivals || []).join(', '))}</td></tr>`;
      }).join('')}</tbody></table>`;
  }

  function moonGlyph(lit, waxing) {
    // The lit part of a small disc, the right side lit as it waxes.
    const r = 9, side = waxing ? 1 : -1, squash = 1 - 2 * lit;
    const limb = `M 10 1 A ${r} ${r} 0 0 ${side > 0 ? 1 : 0} 10 19`;
    const terminator = `A ${Math.abs(squash * r).toFixed(2)} ${r} 0 0 ${(squash > 0) === (side > 0) ? 0 : 1} 10 1`;
    return `<svg class="sky-dates-moon" viewBox="0 0 20 20" width="20" height="20" aria-hidden="true"><circle cx="10" cy="10" r="${r}" class="sky-dates-moon-dark"/><path d="${limb} ${terminator} Z" class="sky-dates-moon-lit"/></svg>`;
  }

  function skyHtml(body) {
    const sky = body.sky;
    const parts = [];
    if (body.season) parts.push(`<p>${escape(t('Season: {north} in the north, {south} in the south', {north: t(body.season.north), south: t(body.season.south)}))}</p>`);
    if (!sky) {
      if (body.note) parts.push(`<p class="side-note">${escape(body.note)}</p>`);
      return parts.join('');
    }
    const moons = (sky.moons || []).map(row => sayAll(row));
    if (moons.length) {
      parts.push(`<h3>${escape(t('Moons'))}</h3><ul class="sky-dates-list">${moons.map(row =>
        `<li>${moonGlyph(Number(row.lit) || 0, Boolean(row.waxing))}<span>${escape(t('{moon}: {phase}, {share}% lit', {moon: row.name, phase: row.phase, share: Math.round((Number(row.lit) || 0) * 100)}))}</span></li>`).join('')}</ul>`);
    }
    const eclipses = (sky.eclipses || []).map(row => sayAll(row));
    parts.push(`<h3>${escape(t('Eclipses'))}</h3>${eclipses.length
      ? `<ul class="sky-dates-list">${eclipses.map(row => `<li>${escape(row.label)}</li>`).join('')}</ul>`
      : `<p class="side-note">${escape(t('No eclipse on this day.'))}</p>`}`);
    const planets = sky.planets || [];
    if (planets.length) {
      const events = (sky.events || []).map(row => sayAll(row));
      parts.push(`<h3>${escape(t('Planets'))}</h3><ul class="sky-dates-list">${planets.map(row =>
        `<li><span class="sky-dates-planet" style="--planet:${escape(row.colour || '')}" aria-hidden="true"></span><span>${escape(t('{name}: {degrees}° from the sun', {name: row.name, degrees: Math.round(Number(row.elongation_deg) || 0)}))}</span></li>`).join('')}</ul>${
        events.length ? `<ul class="sky-dates-list">${events.map(row => `<li>${escape(row.label)}</li>`).join('')}</ul>` : ''}`);
    }
    if (body.note) parts.push(`<p class="side-note">${escape(body.note)}</p>`);
    return parts.join('');
  }

  function seriesDatesHtml(rows) {
    if (!rows || !rows.length) return '';
    return `<h3>${escape(t('Same moment in the series’ other worlds'))}</h3>`
      + `<table class="sky-dates-table"><thead><tr><th>${escape(t('World'))}</th><th>${escape(t('Date'))}</th><th>${escape(t('Series'))}</th></tr></thead><tbody>${
        rows.map(row => `<tr><th scope="row">${escape(row.world_name || row.world_id || '')}</th><td>${escape(row.text || '')}</td><td>${escape(row.series_name || '')}</td></tr>`).join('')
      }</tbody></table>`;
  }

  function renderDay(body) {
    const box = node('sky-dates-body');
    if (box) box.innerHTML = `${datesHtml(body.dates)}${seriesDatesHtml(body.series_dates)}${skyHtml(body)}`;
  }

  function natalSrc(format) {
    const query = natalQuery();
    query.set('format', format);
    query.set('lang', language());
    return url('natal-sky', query.toString());
  }

  function renderNatal(body) {
    const box = node('sky-dates-body');
    if (!box) return;
    const bodies = (body.bodies || []).map(row => sayAll(row));
    const rows = bodies.map(row => {
      const where = row.in ? t('in {figure}', {figure: row.in}) : '';
      const height = Number(row.altitude_deg) >= 0
        ? t('{degrees}° above the horizon', {degrees: Math.round(Number(row.altitude_deg))})
        : t('{degrees}° below the horizon', {degrees: Math.round(-Number(row.altitude_deg))});
      return `<li><strong>${escape(row.name)}</strong> ${escape([row.phase, where, height].filter(Boolean).join(', '))}</li>`;
    }).join('');
    const notes = (sayAll(body).notes || []).map(text => `<p class="side-note">${escape(text)}</p>`).join('');
    box.innerHTML = `<figure class="sky-dates-wheel"><img src="${escape(natalSrc('svg'))}" alt="${escape(t('The sky at the birth of {name}', {name: body.character?.name || ''}))}"></figure>
      <div class="sky-dates-natal-facts">${body.rising ? `<p>${escape(t('Rising: {figure}', {figure: body.rising}))}</p>` : ''}
        <p>${escape(t('Born at {place}', {place: body.place?.name || ''}))}</p>
        ${datesHtml(body.dates)}<ul class="sky-dates-list">${rows}</ul>${notes}</div>`;
  }

  async function go() {
    if (!session) return null;
    status(t('Reading the sky…'));
    try {
      if (session.mode === 'natal') {
        const body = await fetchJson('natal-sky', natalQuery().toString());
        renderNatal(body);
      } else {
        const body = await fetchJson('sky-dates/day', dateQuery().toString());
        renderDay(body);
      }
      status('');
      return true;
    } catch (error) {
      const box = node('sky-dates-body');
      if (box) box.innerHTML = `<p class="side-note is-error">${escape(error.message)}</p>`;
      status('');
      return null;
    }
  }

  function download(format) {
    if (!session || session.mode !== 'natal') return;
    const link = session.doc.createElement('a');
    link.href = natalSrc(format);
    link.download = `natal-sky-${String(session.character || 'character').replace(/[^A-Za-z0-9_-]+/g, '-')}.${format}`;
    session.doc.body.append(link);
    link.click();
    link.remove();
  }

  function close() {
    host?.close();
    session?.opener?.focus?.();
  }

  /* Opens the dialog: {document, fetch, worldId, mode: 'convert' | 'natal',
     character?, characterName?, calendar?, scene?: {year, day, hour}}. */
  async function open(options = {}) {
    const doc = options.document || globalThis.document;
    if (!doc || !options.worldId) return null;
    build(doc);
    session = {doc, fetch: options.fetch || globalThis.fetch?.bind(globalThis), worldId: options.worldId,
      mode: options.mode === 'natal' ? 'natal' : 'convert', character: options.character || '',
      opener: doc.activeElement, list: {calendars: []}};
    host.classList.toggle('is-natal', session.mode === 'natal');
    node('sky-dates-title').textContent = session.mode === 'natal'
      ? t('Natal sky of {name}', {name: options.characterName || options.character || ''}) : t('Dates and skies');
    node('sky-dates-go').textContent = session.mode === 'natal' ? t('Draw the sky') : t('Convert');
    clearChoice();
    node('sky-dates-body').innerHTML = '';
    if (!host.open) host.showModal?.();
    try {
      session.list = await fetchJson('sky-dates');
      const select = node('sky-dates-calendar');
      select.innerHTML = session.list.calendars.map(row => `<option value="${escape(row.id)}">${escape(sayAll(row).name)}</option>`).join('');
      // Opened from a calendar (the Calendars dialog), it starts there.
      if (options.calendar && session.list.calendars.some(row => row.id === options.calendar)) {
        select.value = options.calendar;
      }
      months();
      if (options.scene) {
        // A scene's day and year are the world's own reckoning.
        select.value = 'world';
        months();
        node('sky-dates-year').value = String(options.scene.year || 1);
        node('sky-dates-day').value = String(options.scene.day || 1);
        if (options.scene.hour !== '' && options.scene.hour != null) node('sky-dates-hour').value = String(options.scene.hour);
      }
      if (session.mode === 'natal' || options.scene) await go();
    } catch (error) {
      status(error.message);
    }
    node('sky-dates-body')?.focus?.();
    return host;
  }

  /* The buttons that open it, wherever they are drawn. */
  function install(win) {
    if (win.__atlasSkyDates) return;
    win.__atlasSkyDates = true;
    win.document.addEventListener('click', event => {
      const button = event.target?.closest?.('[data-sky-dates]');
      if (!button) return;
      const worldId = button.dataset.skyDatesWorld || win.AtlasHelpers?.appState?.()?.activeWorldId || '';
      const mode = button.dataset.skyDates;
      const options = {document: win.document, worldId, mode: mode === 'natal' ? 'natal' : 'convert',
        calendar: button.dataset.skyDatesCalendar || ''};
      if (mode === 'natal') {
        options.character = button.dataset.skyDatesCharacter || '';
        options.characterName = button.dataset.skyDatesName || '';
      } else if (mode === 'scene') {
        // A scene without a day opens the converter to choose one.
        const value = id => win.document.getElementById(id)?.value || '';
        if (value('manuscript-scene-day')) {
          options.scene = {year: value('manuscript-scene-year'), day: value('manuscript-scene-day'), hour: value('manuscript-scene-hour')};
        }
      }
      open(options);
    });
  }

  return {open, close, install, moonGlyph};
}));
