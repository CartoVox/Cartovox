/* The world's own reckoning of the history's years (FK-12,
   world/calendar_eras.py). The Chronicle, Living History and trade runs
   keep plain history years; this writes them as the author's world does:
   year 0 of the history as "1204 TA", a Fourth Age from year 96 as
   "1 FoA". With nothing set every year is written exactly as before.

   AtlasWorldCalendar.year(n), .span(a, b) and .eraLabel(text) are what the
   panels call; the World calendar fold under Run history edits it. A change
   is announced as `cartovox:world-calendar-changed` so the panels redraw. */
(function attachWorldCalendar(root) {
  'use strict';
  const EVENT = 'cartovox:world-calendar-changed';
  const MAX_ERAS = 24;
  const t = (key, values = {}) => root.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  // The reckoning of the world last read: {worldId, eras, updated_at}.
  let held = { worldId: null, eras: [], updated_at: null };
  let loading = null;

  // app.js keeps the studio's state in a top-level const, which is a global
  // binding but not a property of window.
  function activeWorld() {
    // eslint-disable-next-line no-undef
    const shared = root.state || (typeof state !== 'undefined' ? state : null);
    return shared?.activeWorldId || null;
  }

  function announce() { root.dispatchEvent?.(new root.CustomEvent(EVENT, { detail: { eras: held.eras } })); }

  /* Read the open world's reckoning (once per world; `force` reads again). */
  function load(worldId = activeWorld(), { force = false } = {}) {
    if (!worldId) return Promise.resolve(held);
    if (!force && held.worldId === worldId) return Promise.resolve(held);
    if (!force && loading?.worldId === worldId) return loading.promise;
    const promise = Promise.resolve(root.fetch?.(`/api/worlds/${encodeURIComponent(worldId)}/history/calendar`, { cache: 'no-store' }))
      .then(response => (response?.ok ? response.json() : null))
      .then(value => {
        const before = JSON.stringify(held.eras);
        held = { worldId, eras: Array.isArray(value?.eras) ? value.eras : [], updated_at: value?.updated_at ?? null };
        if (JSON.stringify(held.eras) !== before) announce();
        return held;
      })
      .catch(() => held)
      .finally(() => { if (loading?.promise === promise) loading = null; });
    loading = { worldId, promise };
    return promise;
  }

  /* The eras of the open world, read in the background on first ask. */
  function eras() {
    const world = activeWorld();
    if (world && held.worldId !== world) {
      load(world);
      return [];
    }
    return held.eras;
  }

  function eraFor(list, year) {
    if (!list.length) return null;
    let chosen = list[0];
    for (const era of list) if (era.start <= year) chosen = era;
    return chosen;
  }
  const numberIn = (era, year) => era.first + year - era.start;

  /* A history year as the world writes it; unset, the value itself,
     untouched, so every panel reads exactly as before. */
  function year(value, list = eras()) {
    const n = Number(value);
    if (!list.length || value === null || value === '' || !Number.isInteger(n)) return value;
    const era = eraFor(list, n);
    const mark = era.short || era.name;
    return mark ? `${numberIn(era, n)} ${mark}` : String(numberIn(era, n));
  }

  /* Years a to b (inclusive), one era's mark written once. */
  function span(a, b, list = eras()) {
    if (!list.length) return a === b ? String(a) : `${a}–${b}`;
    const first = Number(a);
    const last = Number(b);
    if (!Number.isInteger(first) || !Number.isInteger(last)) return `${a}–${b}`;
    if (first === last) return year(first, list);
    const one = eraFor(list, first);
    const other = eraFor(list, last);
    if (one === other) {
      const mark = one.short || one.name;
      const text = `${numberIn(one, first)}–${numberIn(one, last)}`;
      return mark ? `${text} ${mark}` : text;
    }
    return `${year(first, list)}–${year(last, list)}`;
  }

  /* A Chronicle era's year label: one made of history years alone ("0–99",
     "12", Living History's) is written in the world's calendar; the
     author's own words ("The Long Winter") are left as they are. */
  const NUMERIC = /^\s*(-?\d+)\s*(?:[–-]\s*(-?\d+))?\s*$/;
  function eraLabel(label, list = eras()) {
    const text = String(label ?? '');
    const match = list.length ? NUMERIC.exec(text) : null;
    if (!match) return text;
    return match[2] === undefined ? year(Number(match[1]), list) : span(Number(match[1]), Number(match[2]), list);
  }

  /* Living History titles its eras "Years 0–99: The Wasting of SeatC";
     the years in such a title are written in the world's calendar too. */
  const TITLED = /^Years (-?\d+)–(-?\d+)(: .*)?$/;
  function eraTitle(title, list = eras()) {
    const text = String(title ?? '');
    const match = list.length ? TITLED.exec(text) : null;
    if (!match) return text;
    return `Years ${span(Number(match[1]), Number(match[2]), list)}${match[3] || ''}`;
  }

  /* The years inside a history's sentences ("the failed harvest of 96").
     The run marks which numbers of a sentence are years as it writes them
     and keeps them beside it (`dated`, world/history_years.py, the same
     rules): {title: {"96": {at: [0], of: 1}}}. A sentence with no marks, or
     read with no calendar, is shown exactly as it was saved. */
  const NUMBERS = /-?[0-9]+(?:[.,][0-9]+)*/g;
  function numbersIn(text) {
    return [...text.matchAll(NUMBERS)].map(match => {
      const joined = match[0][0] === '-' && match.index > 0 && /[\p{L}\p{N})]/u.test(text[match.index - 1]);
      return joined ? {at: match.index + 1, number: match[0].slice(1)} : {at: match.index, number: match[0]};
    });
  }
  function yearsIn(text, marks) {
    const found = numbersIn(text);
    const count = new Map();
    for (const {number} of found) count.set(number, (count.get(number) || 0) + 1);
    const seen = new Map();
    return found.filter(({number}) => {
      const index = seen.get(number) || 0;
      seen.set(number, index + 1);
      const row = Object.hasOwn(marks, number) ? marks[number] : null;
      if (!row || !Array.isArray(row.at) || !/^-?[0-9]{1,9}$/.test(number)) return false;
      const have = count.get(number);
      return have === row.of ? row.at.includes(index) : have < row.of && row.at.length === row.of;
    });
  }
  function prose(value, marks, list = eras()) {
    const text = String(value ?? '');
    if (!list.length || !marks || typeof marks !== 'object') return text;
    const places = yearsIn(text, marks);
    let out = '';
    let last = 0;
    for (let index = 0; index < places.length; index += 1) {
      const {at, number} = places[index];
      let end = at + number.length;
      let said = year(Number(number), list);
      const next = places[index + 1];
      if (next && text.slice(end, next.at) === '–') {
        said = span(Number(number), Number(next.number), list);
        end = next.at + next.number.length;
        index += 1;
      }
      out += text.slice(last, at) + said;
      last = end;
    }
    return out + text.slice(last);
  }
  /* One sentence of a history record (its `title`, `description`, ...). */
  const told = (row, field) => prose(row?.[field], row?.dated?.[field]);

  async function save(worldId, list, base) {
    const response = await root.fetch(`/api/worlds/${encodeURIComponent(worldId)}/history/calendar`, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ eras: list, base_updated_at: base ?? null }) });
    const value = await response.json();
    if (!response.ok) {
      throw new Error(root.AtlasInterfaceLanguage?.say?.(value.i18n?.error, value.error) || value.error || t('The world calendar was not saved'));
    }
    held = { worldId, eras: value.eras || [], updated_at: value.updated_at ?? null };
    announce();
    return held;
  }

  /* -- The World calendar fold (Chronicle › Run history) ----------------- */
  function mountEditor(doc = root.document) {
    const box = doc?.getElementById?.('chronicle-calendar');
    if (!box || box.dataset.bound) return;
    box.dataset.bound = '1';
    const rows = doc.getElementById('chronicle-calendar-eras');
    const status = doc.getElementById('chronicle-calendar-status');
    const preview = doc.getElementById('chronicle-calendar-preview');
    const add = doc.getElementById('chronicle-calendar-add');
    const saveButton = doc.getElementById('chronicle-calendar-save');
    const clear = doc.getElementById('chronicle-calendar-clear');
    let draft = [];
    let base = null;
    let world = null;

    const field = (label, input) => {
      const wrap = doc.createElement('label');
      wrap.className = 'travel-field';
      const words = doc.createElement('span');
      words.textContent = t(label);
      wrap.append(words, input);
      return wrap;
    };
    const input = (kind, value, attrs) => {
      const node = doc.createElement('input');
      node.type = kind;
      node.value = value ?? '';
      Object.entries(attrs || {}).forEach(([key, v]) => node.setAttribute(key, v));
      return node;
    };

    function read() {
      return [...rows.querySelectorAll('.chronicle-calendar-era')].map(row => ({
        name: row.querySelector('[data-era="name"]').value.trim(),
        short: row.querySelector('[data-era="short"]').value.trim(),
        start: Number(row.querySelector('[data-era="start"]').value || 0),
        first: Number(row.querySelector('[data-era="first"]').value || 0),
      }));
    }

    function showPreview() {
      const list = read().filter(era => Number.isInteger(era.start) && Number.isInteger(era.first))
        .sort((a, b) => a.start - b.start);
      preview.textContent = list.length
        ? t('History year {year} is written {written}.', { year: list[0].start, written: year(list[0].start, list) })
          + (list.length > 1 ? ` ${t('History year {year} is written {written}.', { year: list[1].start, written: year(list[1].start, list) })}` : '')
        : t('Years are written as the history counts them.');
    }

    function draw() {
      rows.replaceChildren(...draft.map((era, index) => {
        const row = doc.createElement('fieldset');
        row.className = 'chronicle-calendar-era';
        const legend = doc.createElement('legend');
        legend.textContent = t('Era {index}', { index: index + 1 });
        const name = input('text', era.name, { 'data-era': 'name', maxlength: '60', placeholder: t('the Third Age') });
        const short = input('text', era.short, { 'data-era': 'short', maxlength: '12', placeholder: t('TA') });
        const start = input('number', era.start, { 'data-era': 'start', step: '1', inputmode: 'numeric' });
        const first = input('number', era.first, { 'data-era': 'first', step: '1', inputmode: 'numeric' });
        const remove = doc.createElement('button');
        remove.type = 'button';
        remove.className = 'text-btn';
        remove.dataset.eraRemove = String(index);
        remove.textContent = t('Remove era');
        row.append(legend, field('Era name', name), field('Short form', short),
          field('From history year', start), field('Its first year is written', first), remove);
        return row;
      }));
      add.disabled = draft.length >= MAX_ERAS;
      clear.disabled = !held.eras.length && !draft.length;
      showPreview();
    }

    async function open() {
      world = activeWorld();
      if (!world) return;
      status.textContent = '';
      await load(world, { force: true });
      draft = held.eras.map(era => ({ ...era }));
      base = held.updated_at;
      if (!draft.length) draft = [];
      draw();
    }

    box.addEventListener('toggle', () => { if (box.open) open(); });
    rows.addEventListener('input', showPreview);
    rows.addEventListener('click', event => {
      const button = event.target.closest?.('[data-era-remove]');
      if (!button) return;
      draft = read();
      draft.splice(Number(button.dataset.eraRemove), 1);
      draw();
    });
    add.addEventListener('click', () => {
      draft = read();
      const last = draft[draft.length - 1];
      draft.push(last ? { name: '', short: '', start: last.start + 100, first: 1 } : { name: '', short: '', start: 0, first: 1 });
      draw();
      rows.querySelector('.chronicle-calendar-era:last-child [data-era="name"]')?.focus();
    });
    async function send(list) {
      if (!world) return;
      saveButton.disabled = clear.disabled = true;
      status.textContent = t('Saving…');
      try {
        await save(world, list, base);
        draft = held.eras.map(era => ({ ...era }));
        base = held.updated_at;
        status.textContent = list.length ? t('World calendar saved') : t('World calendar cleared');
      } catch (error) {
        status.textContent = error.message;
      } finally {
        saveButton.disabled = false;
        draw();
      }
    }
    saveButton.addEventListener('click', () => send(read()));
    clear.addEventListener('click', () => send([]));
    root.addEventListener?.('atlas:world-opened', () => { if (box.open) open(); });
  }

  // The panels' language changes; the fold is drawn again in it.
  root.addEventListener?.('atlas:preferences-changed', () => {
    const box = root.document?.getElementById?.('chronicle-calendar');
    if (box?.open) box.dispatchEvent(new root.Event('toggle'));
  });

  const api = { EVENT, load, eras, year, span, eraLabel, eraTitle, prose, told, save, mountEditor, _set(value) { held = { worldId: activeWorld(), updated_at: null, ...value }; } };
  root.AtlasWorldCalendar = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
}(typeof window !== 'undefined' ? window : globalThis));
