/* The cultures' calendars (world/calendar_designer.py): a dialog to name a
   culture's months, weekdays and era, choose what becomes of the days the
   months leave over, and keep its festivals; with a printable year sheet
   and a Foundry Simple Calendar file. Opened from the campaign clock and the
   Chronicle. The dialog is built here on first use. */
(function attachAtlasCalendarDesigner(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCalendarDesigner = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function calendarDesignerModule() {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const say = (sidecar, english) => globalThis.AtlasInterfaceLanguage?.say(sidecar, english) ?? english;
  const language = () => globalThis.__atlasInterfaceLanguage?.language?.() || 'en';
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  const KINDS = [['solstice', 'Solstice'], ['equinox', 'Equinox'], ['full_moon', 'Full moon'], ['new_year', 'New year'],
    ['sowing', 'Sowing'], ['harvest', 'Harvest'], ['faith', 'Faith'], ['founding', 'Founding'],
    ['rising', 'A constellation rises'], ['custom', 'Other']];
  const SEASONS = {spring: 'spring', summer: 'summer', autumn: 'autumn', winter: 'winter'};
  // Quarters told by light, in a world that keeps one warmth all year (world/author_seasons.py).
  const LIGHT_SEASONS = {spring: 'lengthening days', summer: 'light season', autumn: 'shortening days', winter: 'dark season'};
  const MAX_FESTIVALS = 80;

  let host = null;
  let session = null;   // {document, fetch, worldId, list, chosen, draft, dirty}

  const clone = value => JSON.parse(JSON.stringify(value));
  const url = (path, query = '') => `/api/worlds/${encodeURIComponent(session.worldId)}/${path}${query}`;

  function status(text) {
    const line = host?.querySelector('#calendar-designer-status');
    if (line) line.textContent = text || '';
  }

  function build(doc) {
    if (host?.isConnected) return host;
    host = doc.createElement('dialog');
    host.id = 'calendar-designer';
    host.className = 'calendar-designer';
    host.setAttribute('aria-labelledby', 'calendar-designer-title');
    host.innerHTML = `<div class="modal-head"><div><span class="eyebrow" data-i18n="Calendars">${escape(t('Calendars'))}</span>
        <h2 id="calendar-designer-title"></h2></div>
        <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close Calendars'))}" data-i18n-attrs="aria-label">&times;</button></div>
      <div class="calendar-designer-pick">
        <label><span data-i18n="Culture">${escape(t('Culture'))}</span><select id="calendar-designer-choice"></select></label>
        <p id="calendar-designer-facts" class="side-note" data-keep-note></p>
      </div>
      <div class="modal-body calendar-designer-body" id="calendar-designer-body" tabindex="-1"></div>
      <div class="modal-foot calendar-designer-foot">
        <button type="button" class="btn btn-primary btn-sm" data-calendar-action="save" data-i18n="Save calendar">${escape(t('Save calendar'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-calendar-action="reset" data-i18n="Make it again from the tongue">${escape(t('Make it again from the tongue'))}</button>
        <span class="calendar-designer-files">
          <label><span data-i18n="Year">${escape(t('Year'))}</span><input id="calendar-designer-year" type="number" step="1"></label>
          <button type="button" class="btn btn-ghost btn-sm" data-calendar-file="pdf" data-i18n="Year sheet (PDF)">${escape(t('Year sheet (PDF)'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-calendar-file="svg" data-i18n="Year sheet (SVG)">${escape(t('Year sheet (SVG)'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-calendar-file="foundry" data-i18n="Simple Calendar (Foundry)">${escape(t('Simple Calendar (Foundry)'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-calendar-file="calendarium" data-i18n="Calendarium (Obsidian)">${escape(t('Calendarium (Obsidian)'))}</button>
        </span>
        <button type="button" class="btn btn-ghost btn-sm" data-sky-dates="convert" data-i18n="Convert a date">${escape(t('Convert a date'))}</button>
        <p id="calendar-designer-status" role="status" aria-live="polite"></p>
      </div>`;
    (doc.getElementById('app') || doc.body).append(host);
    host.querySelector('[data-panel-close]').addEventListener('click', () => close());
    host.addEventListener('cancel', event => { event.preventDefault(); close(); });
    host.querySelector('#calendar-designer-choice').addEventListener('change', event => choose(event.target.value));
    host.addEventListener('click', event => {
      const action = event.target.closest?.('[data-calendar-action]');
      if (action) { (action.dataset.calendarAction === 'save' ? save : reset)(); return; }
      const file = event.target.closest?.('[data-calendar-file]');
      if (file) { download(file.dataset.calendarFile); return; }
      const add = event.target.closest?.('[data-festival-add]');
      if (add) { addFestival(); return; }
      if (event.target.closest?.('[data-festival-foundings]')) { addFoundings(); return; }
      const remove = event.target.closest?.('[data-festival-remove]');
      if (remove) {
        session.draft.festivals.splice(Number(remove.dataset.festivalRemove), 1);
        session.dirty = true;
        render();
      }
    });
    host.querySelector('#calendar-designer-body').addEventListener('change', edit);
    return host;
  }

  /* One field of the draft changed: names, era, rule or a festival. */
  function edit(event) {
    const input = event.target;
    const draft = session?.draft;
    if (!draft) return;
    const value = input.type === 'number' ? input.value : String(input.value || '').trim();
    if (input.dataset.month != null) draft.months[Number(input.dataset.month)].name = value;
    else if (input.dataset.weekday != null) draft.weekdays[Number(input.dataset.weekday)].name = value;
    else if (input.dataset.calendarField === 'name') { draft.name = value; delete draft.i18n; }
    else if (input.dataset.era) {
      draft.era[input.dataset.era] = input.dataset.era === 'start_year' ? Math.round(Number(value) || 1) : value;
    } else if (input.dataset.leftover) draft.intercalation[input.dataset.leftover] = value;
    else if (input.dataset.leap) {
      // The leap month: on with its first field, its numbers whole.
      const leap = draft.intercalation.leap_month = draft.intercalation.leap_month
        || {every: 4, days: suggestedLeapDays(draft, 4), after: Math.max(0, draft.months.length - 1), name: t('Leap month')};
      if (input.dataset.leap === 'on') {
        if (!input.checked) delete draft.intercalation.leap_month;
      } else leap[input.dataset.leap] = input.dataset.leap === 'name' ? value : Math.round(Number(value) || 0);
      session.dirty = true;
      status(t('Not saved yet.'));
      render();
      return;
    }
    else if (input.dataset.festival != null) {
      const feast = draft.festivals[Number(input.dataset.festival)];
      const field = input.dataset.festivalField;
      if (field === 'month' || field === 'day') {
        feast.month = Number(field === 'month' ? value : monthOf(feast, draft));
        feast.day = Math.max(1, Math.round(Number(field === 'day' ? value : feast.day ?? feast.day_of_month ?? 1)));
      } else if (field === 'constellation') {
        keepRising(feast, value, draft);
        session.dirty = true;
        status(t('Not saved yet.'));
        render();
        return;
      } else {
        feast[field] = value;
        if (field === 'notes') delete feast.i18n;
      }
      delete feast.generated;
    } else return;
    session.dirty = true;
    status(t('Not saved yet.'));
  }

  /* A festival kept for a constellation's rising (world/sky_lore.py
     risings): it is linked to the figure and moved to its first dawn of the
     year at the culture's hearth, which the author may still change. */
  function keepRising(feast, id, draft) {
    delete feast.generated;
    if (!id) { delete feast.constellation; return; }
    feast.constellation = id;
    feast.kind = 'rising';
    const rising = (session.risings || []).find(row => row.id === id);
    const length = Number(draft.layout?.month_days) || 0;
    if (rising?.day_of_year == null || !length) return;
    const months = Number(draft.layout?.months) || draft.months.length;
    const doy = Math.floor(Number(rising.day_of_year));
    const month = Math.min(months, Math.floor(doy / length));
    feast.month = month;
    feast.day = Math.max(1, doy - Math.ceil(month * length - 1e-9) + 1);
  }

  /* The figures a festival may keep the rising of, by the culture's names. */
  async function loadRisings(culture) {
    session.risings = [];
    try {
      const response = await session.fetch(url('observatory/constellations/lore', `?risings=1&culture=${encodeURIComponent(culture || '')}`));
      const data = await response.json();
      if (response.ok) session.risings = data.risings || [];
    } catch (error) { session.risings = []; }
  }

  function constellationOptions(feast) {
    const rows = session.risings || [];
    if (!rows.length && !feast.constellation) return '';
    const known = rows.some(row => row.id === feast.constellation);
    return `<select data-festival="${feast.__index}" data-festival-field="constellation" aria-label="${escape(t('Constellation {name} keeps', {name: feast.name}))}">
      <option value=""${feast.constellation ? '' : ' selected'}>${escape(t('No constellation'))}</option>
      ${rows.map(row => `<option value="${escape(row.id)}"${row.id === feast.constellation ? ' selected' : ''}>${escape(row.day_of_year == null
        ? row.name : t('{name}, rising about day {day}', {name: row.name, day: Math.floor(row.day_of_year) + 1}))}</option>`).join('')}
      ${feast.constellation && !known ? `<option value="${escape(feast.constellation)}" selected>${escape(t('A constellation no longer in the sky'))}</option>` : ''}</select>`;
  }

  /* A festival's month: the days outside the months count as the month
     after the last. */
  function monthOf(feast, draft) {
    return feast.month ?? feast.month_index ?? (draft.layout?.months ?? draft.months.length);
  }

  function monthOptions(draft, chosen) {
    const months = draft.months.map((row, index) => [index, row.name || t('Month {number}', {number: index + 1})]);
    if (draft.layout?.outside_days || draft.intercalation?.rule === 'outside_days') {
      months.push([draft.layout?.months ?? draft.months.length, draft.intercalation?.name || t('Days outside')]);
    }
    return months.map(([value, label]) => `<option value="${value}"${Number(chosen) === value ? ' selected' : ''}>${escape(label)}</option>`).join('');
  }

  function festivalRow(feast, index, draft) {
    const month = monthOf(feast, draft);
    const day = feast.day ?? feast.day_of_month ?? 1;
    const note = feast.i18n?.notes ? say(feast.i18n.notes, feast.notes) : feast.notes;
    return `<li class="calendar-designer-festival">
      <input maxlength="80" value="${escape(feast.name)}" data-festival="${index}" data-festival-field="name" aria-label="${escape(t('Festival name'))}">
      <select data-festival="${index}" data-festival-field="month" aria-label="${escape(t('Month of {name}', {name: feast.name}))}">${monthOptions(draft, month)}</select>
      <input type="number" min="1" max="60" step="1" value="${escape(day)}" data-festival="${index}" data-festival-field="day" aria-label="${escape(t('Day of {name}', {name: feast.name}))}">
      <select data-festival="${index}" data-festival-field="kind" aria-label="${escape(t('Kind of festival'))}">${KINDS.map(([value, label]) =>
        `<option value="${value}"${feast.kind === value ? ' selected' : ''}>${escape(t(label))}</option>`).join('')}</select>
      <select data-festival="${index}" data-festival-field="recurrence" aria-label="${escape(t('How often {name} is kept', {name: feast.name}))}">
        <option value="yearly"${feast.recurrence !== 'monthly' ? ' selected' : ''}>${escape(t('Every year'))}</option>
        <option value="monthly"${feast.recurrence === 'monthly' ? ' selected' : ''}>${escape(t('Every month'))}</option></select>
      ${constellationOptions({...feast, __index: index})}
      <button type="button" class="btn btn-danger btn-sm" data-festival-remove="${index}" aria-label="${escape(t('Remove {name}', {name: feast.name}))}" data-i18n="Remove">${escape(t('Remove'))}</button>
      <input class="calendar-designer-festival-notes" maxlength="600" value="${escape(note || '')}" data-festival="${index}" data-festival-field="notes"
        aria-label="${escape(t('Notes on {name}', {name: feast.name}))}" placeholder="${escape(t('What is done on this day'))}">
      ${feast.meaning ? `<small>${escape(t('Means “{meaning}”', {meaning: feast.meaning}))}</small>` : ''}
    </li>`;
  }

  /* The leap month's length that keeps a calendar on the sun when it
     comes every `every` years (the server works it out for a few). */
  function suggestedLeapDays(draft, every) {
    const known = draft.layout?.suggested_leap_days?.[String(every)];
    if (known) return known;
    const year = Number(draft.layout?.year_days) || 0;
    const common = (Number(draft.layout?.months) || 0) * (Number(draft.layout?.month_days) || 0);
    return Math.max(1, Math.min(60, Math.round(every * (year - common)))) || 30;
  }

  function leapSection(draft) {
    const leap = draft.intercalation?.leap_month;
    const facts = draft.layout?.leap_month;
    const months = draft.months.map((row, index) =>
      `<option value="${index}"${leap && Number(leap.after) === index ? ' selected' : ''}>${escape(row.name || t('Month {number}', {number: index + 1}))}</option>`).join('');
    let drift = '';
    if (leap && facts && Number(facts.every) === Number(leap.every)) {
      const days = Math.abs(Number(facts.drift_days));
      drift = days < 0.5 ? t('Over {years} {years|one:year|other:years} the calendar keeps to the sun.', {years: leap.every})
        : Number(facts.drift_days) > 0
          ? t('Over {years} {years|one:year|other:years} the calendar runs {days} {days|one:day|other:days} behind the sun; a leap month of {suggested} {suggested|one:day|other:days} keeps it there.', {years: leap.every, days: decimalText(days.toFixed(1)), suggested: suggestedLeapDays(draft, leap.every)})
          : t('Over {years} {years|one:year|other:years} the calendar runs {days} {days|one:day|other:days} ahead of the sun; a leap month of {suggested} {suggested|one:day|other:days} keeps it there.', {years: leap.every, days: decimalText(days.toFixed(1)), suggested: suggestedLeapDays(draft, leap.every)});
    } else if (leap) drift = t('Save the calendar to see how it keeps to the sun.');
    return `<section class="calendar-designer-grid"><h3 data-i18n="Leap month">${escape(t('Leap month'))}</h3>
        <label class="calendar-designer-check"><input type="checkbox" data-leap="on"${leap ? ' checked' : ''}>
          <span data-i18n="Insert a month every so many years">${escape(t('Insert a month every so many years'))}</span></label>
        ${leap ? `<label><span data-i18n="Every (years)">${escape(t('Every (years)'))}</span><input type="number" min="2" max="100" step="1" value="${escape(leap.every)}" data-leap="every"></label>
        <label><span data-i18n="Days long">${escape(t('Days long'))}</span><input type="number" min="1" max="60" step="1" value="${escape(leap.days)}" data-leap="days"></label>
        <label><span data-i18n="After">${escape(t('After'))}</span><select data-leap="after">${months}</select></label>
        <label><span data-i18n="Its name">${escape(t('Its name'))}</span><input maxlength="60" value="${escape(leap.name)}" data-leap="name"></label>
        <p class="side-note" data-keep-note>${escape(t('In a year whose number divides by it, the month is added; the year is then its months alone, with no days outside them.'))} ${escape(drift)}</p>` : ''}
      </section>`;
  }

  /* The Chronicle's dated foundings this saved calendar does not keep yet. */
  function foundingOffers(draft) {
    const kept = new Set(draft.festivals.map(row => row.id));
    const offers = (draft.founding_offers || []).filter(row => !kept.has(row.id));
    if (!offers.length) return '';
    return `<div class="calendar-designer-offers" role="group" aria-label="${escape(t('Foundings in the Chronicle'))}">
        <p class="side-note" data-keep-note>${escape(offers.length === 1
          ? t('The Chronicle dates 1 founding this calendar does not keep yet.')
          : t('The Chronicle dates {count} foundings this calendar does not keep yet.', {count: offers.length}))}</p>
        <button type="button" class="btn btn-ghost btn-sm" data-festival-foundings data-i18n="Keep them as festivals">${escape(t('Keep them as festivals'))}</button></div>`;
  }

  function addFoundings() {
    const draft = session.draft;
    const kept = new Set(draft.festivals.map(row => row.id));
    for (const row of draft.founding_offers || []) {
      if (kept.has(row.id) || draft.festivals.length >= MAX_FESTIVALS) continue;
      const feast = clone(row);
      if (feast.i18n?.notes) feast.notes = say(feast.i18n.notes, feast.notes);
      delete feast.i18n;
      delete feast.generated;
      draft.festivals.push(feast);
    }
    session.dirty = true;
    status(t('Not saved yet.'));
    render();
  }

  function factsText(draft) {
    const layout = draft.layout || {};
    const parts = [layout.lunar
      ? t('{count} {count|one:month|other:months}, each the moon’s {days} {days|one:day|other:days}', {count: layout.months, days: decimalText(Number(layout.month_days).toFixed(1))})
      : t('{count} {count|one:month|other:months} of {days} {days|one:day|other:days}, by agreement', {count: layout.months, days: decimalText(Number(layout.month_days).toFixed(1))})];
    if (layout.turn_hours) parts.push(t('days of 24 hours (one turn of this world takes {hours} hours)', {hours: Math.round(layout.turn_hours)}));
    if (layout.outside_days) parts.push(t('{count} {count|one:day|other:days} outside the months', {count: layout.outside_days}));
    const leap = draft.intercalation?.leap_month;
    if (leap) parts.push(t('a leap month every {years} years', {years: leap.every}));
    else if (layout.leap_fraction > 2 / 3) parts.push(t('a leap day in most years'));
    else if (layout.leap_fraction >= 0.01) parts.push(t('a leap day about every {years} years', {years: Math.round(1 / layout.leap_fraction)}));
    return parts.join(' · ');
  }

  function render() {
    const draft = session?.draft;
    const body = host.querySelector('#calendar-designer-body');
    if (!draft) { body.innerHTML = `<p class="side-note">${escape(t('Reading the calendars…'))}</p>`; return; }
    const title = draft.i18n?.name ? say(draft.i18n.name, draft.name) : draft.name;
    host.querySelector('#calendar-designer-title').textContent = title;
    host.querySelector('#calendar-designer-facts').textContent = factsText(draft);
    host.querySelector('#calendar-designer-year').value = String(draft.era?.start_year ?? 1);
    host.querySelector('[data-calendar-action="reset"]').disabled = draft.status !== 'authored';
    body.innerHTML = `
      <p class="side-note" data-keep-note>${escape(draft.status === 'authored'
        ? t('Your calendar, kept with the world through rebuilds.')
        : t('Made from the {tongue} tongue and the year at the culture’s hearth. Change anything and save it to keep it.', {tongue: draft.tongue || draft.language || ''}))}</p>
      <label class="calendar-designer-name"><span data-i18n="Name">${escape(t('Name'))}</span>
        <input maxlength="120" value="${escape(title)}" data-calendar-field="name"></label>
      <section><h3 data-i18n="Months">${escape(t('Months'))}</h3>
        <ol class="calendar-designer-months">${draft.months.map((row, index) => `<li>
          <input maxlength="60" value="${escape(row.name)}" data-month="${index}" aria-label="${escape(t('Month {number}', {number: index + 1}))}">
          <small>${escape([row.season ? t((session.list?.world?.by_light ? LIGHT_SEASONS : SEASONS)[row.season] || row.season) : '', row.meaning ? t('Means “{meaning}”', {meaning: row.meaning}) : ''].filter(Boolean).join(' · '))}</small>
        </li>`).join('')}</ol></section>
      <section><h3 data-i18n="Weekdays">${escape(t('Weekdays'))}</h3>
        <ol class="calendar-designer-weekdays">${draft.weekdays.map((row, index) => `<li>
          <input maxlength="60" value="${escape(row.name)}" data-weekday="${index}" aria-label="${escape(t('Weekday {number}', {number: index + 1}))}"
            title="${escape(row.meaning ? t('Means “{meaning}”', {meaning: row.meaning}) : '')}"></li>`).join('')}</ol></section>
      <section class="calendar-designer-grid"><h3 data-i18n="Era">${escape(t('Era'))}</h3>
        <label><span data-i18n="Era name">${escape(t('Era name'))}</span><input maxlength="80" value="${escape(draft.era?.name)}" data-era="name"></label>
        <label><span data-i18n="Short form">${escape(t('Short form'))}</span><input maxlength="12" value="${escape(draft.era?.short)}" data-era="short"></label>
        <label><span data-i18n="First year">${escape(t('First year'))}</span><input type="number" step="1" value="${escape(draft.era?.start_year ?? 1)}" data-era="start_year"></label>
      </section>
      <section class="calendar-designer-grid"><h3 data-i18n="Days the months leave over">${escape(t('Days the months leave over'))}</h3>
        <label><span data-i18n="Keep them">${escape(t('Keep them'))}</span><select data-leftover="rule">
          <option value="outside_days"${draft.intercalation?.rule !== 'last_month' ? ' selected' : ''}>${escape(t('As days outside the months'))}</option>
          <option value="last_month"${draft.intercalation?.rule === 'last_month' ? ' selected' : ''}>${escape(t('In the last month'))}</option></select></label>
        <label><span data-i18n="Their name">${escape(t('Their name'))}</span><input maxlength="60" value="${escape(draft.intercalation?.name)}" data-leftover="name"></label>
        <p class="side-note" data-keep-note>${escape(t('A change here takes effect when the calendar is saved.'))}</p>
      </section>
      ${leapSection(draft)}
      <section><h3 data-i18n="Festivals">${escape(t('Festivals'))}</h3>
        ${foundingOffers(draft)}
        <ul class="calendar-designer-festivals">${draft.festivals.map((feast, index) => festivalRow(feast, index, draft)).join('')}</ul>
        <button type="button" class="btn btn-ghost btn-sm" data-festival-add${draft.festivals.length >= MAX_FESTIVALS ? ' disabled' : ''} data-i18n="Add a festival">${escape(t('Add a festival'))}</button>
      </section>`;
  }

  function addFestival() {
    session.draft.festivals.push({id: `festival_${Date.now().toString(36)}`, name: t('New festival'), kind: 'custom',
      month: 0, day: 1, recurrence: 'yearly', notes: ''});
    session.dirty = true;
    render();
    host.querySelector('.calendar-designer-festival:last-child input')?.focus();
  }

  /* The draft as the server saves it: festivals by month and day. */
  function payload(draft) {
    const out = clone(draft);
    for (const key of ['layout', 'culture_name', 'tongue', 'i18n', 'status', 'updated_at', 'founding_offers']) delete out[key];
    if (draft.i18n?.name && out.name === draft.name) out.name = say(draft.i18n.name, draft.name);
    out.festivals = out.festivals.map(feast => {
      const row = {...feast, month: monthOf(feast, draft), day: feast.day ?? feast.day_of_month ?? 1};
      if (feast.i18n?.notes) row.notes = say(feast.i18n.notes, feast.notes);
      for (const key of ['month_index', 'day_of_month', 'date', 'day_of_year', 'i18n']) delete row[key];
      return row;
    });
    return out;
  }

  function choose(id) {
    const row = session.list.calendars.find(item => item.id === id) || session.list.calendars[0];
    if (!row) return;
    session.chosen = row.id;
    session.draft = clone(row);
    session.dirty = false;
    host.querySelector('#calendar-designer-choice').value = row.id;
    // Convert a date starts in the calendar being designed.
    const convert = host.querySelector('[data-sky-dates="convert"]');
    if (convert) convert.dataset.skyDatesCalendar = row.id;
    render();
    status('');
    // The constellations' risings at this culture's hearth, for its festivals.
    const culture = row.culture || row.id;
    loadRisings(culture).then(() => { if (session?.chosen === row.id) render(); });
  }

  async function load(chosen) {
    const response = await session.fetch(url('calendars'));
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || t('The calendars could not be read.'));
    session.list = data;
    host.querySelector('#calendar-designer-choice').innerHTML = data.calendars.map(row =>
      `<option value="${escape(row.id)}">${escape(row.culture_name ? `${row.culture_name} · ${say(row.i18n?.name, row.name)}` : say(row.i18n?.name, row.name))}</option>`).join('');
    choose(chosen || session.chosen);
  }

  function changed() {
    host.ownerDocument.dispatchEvent(new (host.ownerDocument.defaultView?.CustomEvent || CustomEvent)(
      'atlas:calendars-changed', {detail: {worldId: session.worldId}}));
  }

  async function save() {
    if (!session?.draft) return;
    status(t('Saving…'));
    try {
      const response = await session.fetch(url('calendars'), {method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({calendar: payload(session.draft),
                              // The copy this draft began from, so a newer save elsewhere is not lost.
                              base_updated_at: session.draft.status === 'authored' ? session.draft.updated_at ?? null : null})});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || t('The calendar could not be saved.'));
      await load(session.chosen);
      status(t('Saved. The campaign clock and the year sheet read it now.'));
      changed();
    } catch (error) { status(error.message); }
  }

  async function reset() {
    if (!session?.draft || session.draft.status !== 'authored') return;
    const ask = session.requestConfirmation;
    if (ask && !await ask({eyebrow: t('Calendars'), title: t('Make {name} again from the tongue?', {name: session.draft.name}),
      description: t('Your names, era and festivals for this calendar are forgotten, and it is made again from the culture’s tongue and hearth.'),
      confirmLabel: t('Make it again')})) return;
    try {
      const response = await session.fetch(url('calendars'), {method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({action: 'reset', calendar_id: session.chosen})});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || t('The calendar could not be reset.'));
      await load(session.chosen);
      status(t('Made again from the tongue.'));
      changed();
    } catch (error) { status(error.message); }
  }

  async function download(kind) {
    if (!session?.chosen) return;
    if (session.dirty) status(t('Downloading the saved calendar; save first to include your changes.'));
    else status(t('Preparing the download…'));
    const year = Math.round(Number(host.querySelector('#calendar-designer-year').value));
    const file = kind === 'foundry' || kind === 'calendarium';
    const query = file
      ? `?calendar=${encodeURIComponent(session.chosen)}`
      : `?calendar=${encodeURIComponent(session.chosen)}&format=${kind}&lang=${encodeURIComponent(language())}${Number.isFinite(year) ? `&year=${year}` : ''}`;
    try {
      const response = await session.fetch(url(file ? `calendars/${kind}` : 'calendars/sheet', query));
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.error || t('The download could not be made'));
      }
      const Helpers = globalThis.AtlasHelpers;
      const stem = Helpers.safeFilename(session.draft?.name || 'Calendar');
      const name = kind === 'foundry' ? `${stem}.simple-calendar.json`
        : kind === 'calendarium' ? `${stem}.fantasy-calendar.json` : `${stem}-${year}.${kind}`;
      Helpers.saveBlob(await response.blob(), name, {document: host.ownerDocument});
      if (!session.dirty) status(t('Downloaded.'));
    } catch (error) { status(error.message); }
  }

  async function close() {
    if (session?.dirty && session.requestConfirmation && !await session.requestConfirmation({
      eyebrow: t('Calendars'), title: t('Close without saving?'),
      description: t('Your changes to this calendar are not saved.'), confirmLabel: t('Close without saving')})) return;
    host?.close();
    session?.opener?.focus?.();
  }

  /* Opens the dialog: {document, fetch, worldId, calendarId?, requestConfirmation?}. */
  async function open(options = {}) {
    const doc = options.document || globalThis.document;
    if (!doc || !options.worldId) return null;
    build(doc);
    session = {document: doc, fetch: options.fetch || globalThis.fetch?.bind(globalThis), worldId: options.worldId,
      requestConfirmation: options.requestConfirmation, chosen: options.calendarId || '', draft: null, dirty: false,
      opener: doc.activeElement, list: {calendars: []}};
    render();
    if (!host.open) host.showModal?.();
    try { await load(options.calendarId); } catch (error) { status(error.message); }
    host.querySelector('#calendar-designer-body')?.focus?.();
    return host;
  }

  return {open, close, payload, factsText, leapSection, suggestedLeapDays};
}));
