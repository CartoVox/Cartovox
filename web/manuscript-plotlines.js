/* Plotlines reuse the book's real scene metadata; they never invent prose or dates. */
(function attach(root, factory) {
  const api = factory(typeof module === 'object' && module.exports
    ? require('./manuscript-text.js') : root.AtlasManuscriptText);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptPlotlines = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (Text) {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const PAGE_COLUMNS = 12, PAGE_ROWS = 20;
  // A corkboard card and the gaps of the board's own first layout.
  const CARD_W = 210, CARD_H = 150, GAP_X = 22, GAP_Y = 16;
  const FIELDS = ['character', 'place', 'yearFrom', 'yearTo', 'dayFrom', 'dayTo'];
  const key = value => String(value || '').trim().toLowerCase();
  const number = value => value === null || value === undefined || value === '' ? null : Number(value);

  function filterError(filters) {
    for (const family of ['year', 'day']) {
      const from = number(filters[`${family}From`]), to = number(filters[`${family}To`]);
      if ([from, to].some(value => value !== null && !Number.isFinite(value))) return 'Enter a valid year or day.';
      if (from !== null && to !== null && from > to) return 'The beginning of a date range must precede its end.';
      if (family === 'day' && [from, to].some(value => value !== null && value < 1)) return 'Days of the year begin at 1.';
    }
    return '';
  }

  function matches(scene, filters) {
    if (filters.character && ![scene.pov, ...(scene.characters || [])].some(name => key(name).includes(key(filters.character)))) return false;
    if (filters.place && ![scene.location, scene.location_id].some(name => key(name).includes(key(filters.place)))) return false;
    for (const family of ['year', 'day']) {
      const from = number(filters[`${family}From`]), to = number(filters[`${family}To`]);
      const value = number(scene[family]);
      if ((from !== null || to !== null) && (value === null || !Number.isFinite(value))) return false;
      if (from !== null && value < from || to !== null && value > to) return false;
    }
    return true;
  }

  /* `keep(scene, chapter)`, when given, is the Outline's own filter or
     saved collection (manuscript-planning.js): a scene it leaves out is
     left out here too, and keeps its index in its chapter. */
  function model(chapters, filters = {}, keep = null) {
    const rows = new Map();
    let total = 0, visible = 0;
    const error = filterError(filters);
    const columns = (chapters || []).map(chapter => {
      const scenes = (chapter.scenes || []).map((scene, index) => ({...scene, index}));
      total += scenes.length;
      const shown = error ? [] : scenes.filter(scene => matches(scene, filters) && (!keep || keep(scene, chapter)));
      visible += shown.length;
      for (const scene of shown) {
        const tags = scene.plotlines?.length ? scene.plotlines : [''];
        for (const name of tags) {
          const id = name ? `plot:${key(name)}` : '';
          if (!rows.has(id)) rows.set(id, {id, title: name || t('Unassigned'), cells: new Map()});
          const row = rows.get(id);
          if (!row.cells.has(chapter.file)) row.cells.set(chapter.file, []);
          row.cells.get(chapter.file).push(scene);
        }
      }
      return {...chapter, scenes: shown};
    });
    return {columns, rows: [...rows.values()].sort((a, b) => a.title.localeCompare(b.title)), total, visible, error};
  }

  /* The book in story time rather than reading order, the way Plottr and
     Campfire lay out a timeline: scenes with a year, by year, day and hour;
     then scenes with only a day; then the undated ones in reading order.
     `early` marks a dated scene the reader meets after one that happens
     later -- a flashback, whether or not the scene card says so. */
  function timeline(chapters, keep = null) {
    const scenes = [];
    (chapters || []).forEach((chapter, chapterIndex) => {
      (chapter.scenes || []).forEach((scene, index) => {
        if (keep && !keep(scene, chapter)) return;
        scenes.push({ ...scene, index, chapter, chapterIndex, order: scenes.length,
          yearValue: number(scene.year), dayValue: number(scene.day), hourValue: number(scene.hour) });
      });
    });
    const finite = value => value !== null && Number.isFinite(value);
    const byTime = (a, b) => (a.yearValue ?? 0) - (b.yearValue ?? 0) || (a.dayValue ?? 0) - (b.dayValue ?? 0)
      || (a.hourValue ?? 0) - (b.hourValue ?? 0) || a.order - b.order;
    const withYear = scenes.filter(scene => finite(scene.yearValue)).sort(byTime);
    const dayOnly = scenes.filter(scene => !finite(scene.yearValue) && finite(scene.dayValue)).sort(byTime);
    const undated = scenes.filter(scene => !finite(scene.yearValue) && !finite(scene.dayValue));
    // Told later: a scene the reader meets after one that happens after it.
    for (const run of [withYear, dayOnly]) {
      let firstToldAfter = Infinity;
      for (let index = run.length - 1; index >= 0; index -= 1) {
        run[index].early = run[index].order > firstToldAfter;
        firstToldAfter = Math.min(firstToldAfter, run[index].order);
      }
    }
    const groups = [];
    for (const scene of withYear) {
      const last = groups[groups.length - 1];
      if (last && last.year === scene.yearValue) last.scenes.push(scene);
      else groups.push({ year: scene.yearValue, scenes: [scene] });
    }
    if (dayOnly.length) groups.push({ year: null, kind: 'day', scenes: dayOnly });
    if (undated.length) groups.push({ year: null, kind: 'undated', scenes: undated });
    return { groups, dated: withYear.length + dayOnly.length, total: scenes.length };
  }

  function povColor(pov) {
    let hash = 0;
    for (const letter of key(pov)) hash = (hash * 31 + letter.codePointAt(0)) >>> 0;
    return hash % 8;
  }

  function create(ctx) {
    const {view, ids, hub, deps, el, listen} = ctx;
    const {escapeHtml: escape, announceInteraction} = deps;
    let owner = '', columnPage = 0, rowPage = 0;
    const filters = Object.fromEntries(FIELDS.map(field => [field, '']));
    const control = field => el(ids[`plotline${field[0].toUpperCase()}${field.slice(1)}`]);

    function card(scene, chapter) {
      const label = Text.sceneLabel(scene, scene.index);
      const year = number(scene.year), day = number(scene.day);
      const date = [year !== null ? t('Year {year}', { year }) : '', day !== null ? t('day {day}', { day }) : ''].filter(Boolean).join(' · ');
      return `<article class="ms-plotline-card" data-pov-color="${povColor(scene.pov)}">
        <button type="button" class="ms-plotline-open" data-outline-chapter="${escape(chapter.file)}" data-outline-scene="${scene.index}"><strong>${escape(label)}</strong><span>${escape(scene.pov || t('No point of view'))} · ${escape(Text.formatWords(scene.words))}</span>${scene.summary ? `<p>${escape(scene.summary)}</p>` : ''}</button>
        ${scene.location_id ? `<button type="button" class="ms-plotline-link" data-plotline-place="${escape(scene.location_id)}">${escape(t('Place: {place}', { place: scene.location || scene.location_id }))}</button>` : `<span class="ms-plotline-fact">${escape(scene.location || t('No world place'))}</span>`}
        ${year !== null ? `<button type="button" class="ms-plotline-link" data-plotline-year="${year}" data-plotline-branch="${escape(scene.history_branch || 'canon')}">${escape(t('{date} · Chronicle', { date }))}</button>` : `<span class="ms-plotline-fact">${escape(date || scene.when || t('No world date'))}</span>`}
      </article>`;
    }

    // The pager's words for its chapters or its plotlines, each said whole.
    const PAGER_WORDS = {
      columns: () => ({ label: t('Chapters'), previous: t('Previous chapters'), next: t('Next chapters') }),
      rows: () => ({ label: t('Plotlines'), previous: t('Previous plotlines'), next: t('Next plotlines') }),
    };

    function pager(name, page, count, size) {
      if (count <= size) return '';
      const words = PAGER_WORDS[name]();
      const range = t('{first}–{last} of {count}', { first: page * size + 1, last: Math.min(count, (page + 1) * size), count });
      return `<div class="ms-plotline-pager" role="group" aria-label="${escape(words.label)}"><button type="button" class="btn btn-ghost btn-sm" data-plotline-page="${name}" data-step="-1"${page === 0 ? ' disabled' : ''}>${escape(words.previous)}</button><span>${escape(range)}</span><button type="button" class="btn btn-ghost btn-sm" data-plotline-page="${name}" data-step="1"${(page + 1) * size >= count ? ' disabled' : ''}>${escape(words.next)}</button></div>`;
    }

    // The Outline's filter and collections apply in every mode.
    function collectionFilter() {
      return hub.outlineFiltering?.() ? (scene, chapter) => hub.outlineMatches(scene, chapter) : null;
    }

    function resetFilters() {
      for (const field of FIELDS) { filters[field] = ''; const input = control(field); if (input) input.value = ''; }
      columnPage = rowPage = 0;
    }

    function render() {
      const body = el(ids.outlineBody), info = el(ids.outlineInfo);
      const book = hub.currentBook();
      if (!body) return;
      const nextOwner = `${view.worldId || ''}/${view.bookId || ''}`;
      if (owner !== nextOwner) { owner = nextOwner; resetFilters(); }
      if (!book) { body.innerHTML = '<p class="ms-outline-empty" data-i18n="Open a book to plan its plotlines.">Open a book to plan its plotlines.</p>'; return; }
      const chapters = book.chapters.map(chapter => view.chapter?.chapter === chapter.file
        ? {...chapter, scenes: hub.scenes()} : chapter);
      const grid = model(chapters, filters, collectionFilter());
      columnPage = Math.min(columnPage, Math.max(0, Math.ceil(grid.columns.length / PAGE_COLUMNS) - 1));
      rowPage = Math.min(rowPage, Math.max(0, Math.ceil(grid.rows.length / PAGE_ROWS) - 1));
      const columns = grid.columns.slice(columnPage * PAGE_COLUMNS, (columnPage + 1) * PAGE_COLUMNS);
      const rows = grid.rows.slice(rowPage * PAGE_ROWS, (rowPage + 1) * PAGE_ROWS);
      if (info) info.textContent = grid.error || `${book.title} · ${t('{visible} of {total} scenes', { visible: grid.visible, total: grid.total })} · ${t('{count} plotlines', { count: grid.rows.length })}`;
      if (!grid.visible) {
        body.innerHTML = `<p class="ms-outline-empty">${escape(grid.error || (grid.total ? t('No scenes match these filters. Clear the filters to see the book.') : t('Add text and scene breaks, then assign plotlines in the Chapter panel.')))}</p>`;
        return;
      }
      body.innerHTML = pager('columns', columnPage, grid.columns.length, PAGE_COLUMNS)
        + pager('rows', rowPage, grid.rows.length, PAGE_ROWS)
        + `<table class="ms-plotline-grid"><caption data-i18n="Plotlines across chapters. Cards show point of view; a scene can belong to several plotlines.">Plotlines across chapters. Cards show point of view; a scene can belong to several plotlines.</caption><thead><tr><th scope="col">${escape(t('Plotline'))}</th>${columns.map(chapter => `<th scope="col"><button type="button" class="ms-plotline-link" data-outline-chapter="${escape(chapter.file)}">${escape(chapter.title || chapter.file)}</button></th>`).join('')}</tr></thead><tbody>${rows.map(row => `<tr><th scope="row">${escape(row.title)}</th>${columns.map(chapter => `<td>${(row.cells.get(chapter.file) || []).map(scene => card(scene, chapter)).join('') || '<span class="ms-plotline-fact" data-i18n="No scenes">No scenes</span>'}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
    }

    async function openPlace(id) {
      const worldId = view.worldId;
      if (!await hub.flush() || view.worldId !== worldId) return;
      await hub.setOutlineOpen(false);
      await hub.openGazetteerEntry(id, {reveal: true});
    }

    async function openDate(year, branch) {
      const worldId = view.worldId;
      if (!await hub.flush() || view.worldId !== worldId || typeof deps.openChronicleYear !== 'function') return;
      try { await deps.openChronicleYear(Number(year), branch); }
      catch (error) { announceInteraction('unavailable', t('Scene date needs review'), error.message); }
    }

    function bind() {
      for (const field of FIELDS) listen(control(field), 'input', event => {
        filters[field] = String(event.target.value || ''); columnPage = rowPage = 0; render();
      });
      listen(el(ids.plotlineClear), 'click', () => { resetFilters(); render(); });
      listen(el(ids.outlineBody), 'click', event => {
        if (event.target?.closest?.('[data-cork-tidy]')) { tidyCorkboard(); return; }
        const place = event.target?.closest?.('[data-plotline-place]');
        if (place) { openPlace(place.dataset.plotlinePlace); return; }
        const date = event.target?.closest?.('[data-plotline-year]');
        if (date) { openDate(date.dataset.plotlineYear, date.dataset.plotlineBranch); return; }
        const next = event.target?.closest?.('[data-plotline-page]');
        if (!next || next.disabled) return;
        if (next.dataset.plotlinePage === 'columns') columnPage += Number(next.dataset.step);
        else rowPage += Number(next.dataset.step);
        render();
      });
    }

    /* The Timeline mode of the Outline: one band per year, its scenes in
       story order, each card naming where the reader meets it. */
    function renderTimeline() {
      const body = el(ids.outlineBody), info = el(ids.outlineInfo);
      const book = hub.currentBook();
      if (!body) return;
      if (!book) { body.innerHTML = '<p class="ms-outline-empty" data-i18n="Open a book to outline it.">Open a book to outline it.</p>'; return; }
      const chapters = book.chapters.map(chapter => view.chapter?.chapter === chapter.file
        ? {...chapter, scenes: hub.scenes()} : chapter);
      const keep = collectionFilter();
      const line = timeline(chapters, keep);
      if (info) info.textContent = `${book.title} · ${t('{dated} of {total} scenes dated', { dated: line.dated, total: line.total })}`;
      if (!line.total && keep) {
        body.innerHTML = '<p class="ms-outline-empty" data-i18n="No scenes match these filters. Clear the filters to see the book.">No scenes match these filters. Clear the filters to see the book.</p>';
        return;
      }
      if (!line.total) {
        body.innerHTML = '<p class="ms-outline-empty" data-i18n="Add text and scene breaks, then give scenes a year or day in the Plan tab.">Add text and scene breaks, then give scenes a year or day in the Plan tab.</p>';
        return;
      }
      const heading = group => group.year !== null ? t('Year {year}', { year: group.year })
        : group.kind === 'day' ? t('Day only, no year') : t('Not dated yet');
      const when = scene => [scene.dayValue !== null ? t('Day {day}', { day: scene.dayValue }) : '',
        scene.hourValue !== null ? t('hour {hour}', { hour: scene.hourValue }) : ''].filter(Boolean).join(', ') || scene.when || '';
      const tell = scene => `${t('Ch {number}', { number: scene.chapterIndex + 1 })} · ${Text.sceneLabel(scene, scene.index)}`;
      body.innerHTML = (line.dated ? '' : '<p class="ms-timeline-lead" data-i18n="No scene has a year or day yet. Set them in the Plan tab and the scenes line up here in story time.">No scene has a year or day yet. Set them in the Plan tab and the scenes line up here in story time.</p>')
        + line.groups.map(group => `<section class="ms-timeline-year${group.year === null ? ' undated' : ''}">
          <h3>${escape(heading(group))}</h3>
          <ol class="ms-timeline-scenes">${group.scenes.map(scene => `<li>
            <article class="ms-plotline-card ms-timeline-card" data-pov-color="${povColor(scene.pov)}">
              <button type="button" class="ms-plotline-open" data-outline-chapter="${escape(scene.chapter.file)}" data-outline-scene="${scene.index}">
                ${when(scene) ? `<span class="ms-timeline-when">${escape(when(scene))}</span>` : ''}
                <strong>${escape(scene.chapter.title || scene.chapter.file)}</strong>
                <span>${escape(tell(scene))} · ${escape(scene.pov || t('No point of view'))}${scene.location ? ` · ${escape(scene.location)}` : ''}</span>
                ${scene.summary ? `<p>${escape(scene.summary)}</p>` : ''}
              </button>
              ${scene.early || scene.chronology === 'flashback' ? '<span class="ms-timeline-flag" data-i18n="Told later">Told later</span>' : ''}
              ${scene.chronology === 'parallel' ? '<span class="ms-timeline-flag" data-i18n="Parallel">Parallel</span>' : ''}
            </article></li>`).join('')}</ol>
        </section>`).join('');
    }

    /* The Corkboard mode of the Outline: every scene an index card the
       author puts anywhere on the board by its top strip. A card never
       moved stands in its chapter's column, scenes in order; a moved one
       keeps its place in the book (manuscript.json `corkboard`). Only the
       card being dragged moves while it is dragged. */
    function placedCards(book) {
      const saved = book?.corkboard;
      return saved && typeof saved === 'object' && !Array.isArray(saved) ? saved : {};
    }

    function renderCorkboard() {
      const body = el(ids.outlineBody), info = el(ids.outlineInfo);
      const book = hub.currentBook();
      if (!body) return;
      if (!book) { body.innerHTML = '<p class="ms-outline-empty" data-i18n="Open a book to outline it.">Open a book to outline it.</p>'; return; }
      const placed = placedCards(book);
      const keep = collectionFilter();
      let width = 0, height = 0, shown = 0;
      const cards = book.chapters.flatMap((chapter, chapterIndex) => {
        const scenes = view.chapter?.chapter === chapter.file ? hub.scenes() : (chapter.scenes || []);
        return scenes.map((scene, index) => {
          if (keep && !keep(scene, chapter)) return '';
          // Keyed by the chapter's own id, so a renamed chapter's cards
          // stay where the author put them.
          const cardKey = `${chapter.uid || chapter.file}/${scene.id}`;
          const place = placed[cardKey];
          const [x, y] = place || [chapterIndex * (CARD_W + GAP_X), index * (CARD_H + GAP_Y)];
          width = Math.max(width, x + CARD_W);
          height = Math.max(height, y + CARD_H);
          shown += 1;
          const column = place ? '' : ` data-cork-column="${chapterIndex}"`;
          return `<article class="ms-cork-card" data-cork-card="${escape(cardKey)}" data-cork-chapter="${escape(chapter.file)}" data-cork-scene="${escape(scene.id)}"${column} data-colour="${escape(hub.colourOf?.(scene.colour) || '')}" style="left:${x}px;top:${y}px">
            <div class="ms-cork-grip" tabindex="0" role="button" aria-keyshortcuts="ArrowUp ArrowDown ArrowLeft ArrowRight" title="Drag to place the card, or move it with the arrow keys" data-i18n-attrs="title">${escape(`${chapterIndex + 1} · ${Text.sceneLabel(scene, index)}`)}</div>
            <button type="button" class="ms-cork-open" data-outline-chapter="${escape(chapter.file)}" data-outline-scene="${index}">
              <strong>${escape(chapter.title || chapter.file)}</strong>
              ${scene.summary ? `<span>${escape(scene.summary)}</span>` : `<span class="ms-cork-empty" data-i18n="No summary yet">No summary yet</span>`}
            </button>
          </article>`;
        });
      }).join('');
      if (info) info.textContent = `${book.title} · ${shown === 1 ? t('1 scene') : t('{count} scenes', { count: shown })}`;
      if (!shown) {
        body.innerHTML = '<p class="ms-outline-empty" data-i18n="No scenes match this filter.">No scenes match this filter.</p>';
        return;
      }
      body.innerHTML = `<div class="ms-cork-bar"><button type="button" class="btn btn-ghost btn-sm" data-cork-tidy title="Put every card back in its chapter's column" data-i18n="Tidy the board" data-i18n-attrs="title">Tidy the board</button></div>
        <div class="ms-cork" style="width:${width + GAP_X}px;height:${height + GAP_Y}px">${cards}</div>`;
      stackColumns(body.querySelector?.('.ms-cork'));
    }

    /* A card grows with its summary, so the board's own columns are laid
       out by the cards' measured heights: a long summary pushes the next
       card down instead of running under it. Placed cards stay put. */
    function stackColumns(board) {
      if (!board?.querySelectorAll) return;
      const tops = new Map();
      let bottom = 0;
      for (const card of board.querySelectorAll('.ms-cork-card')) {
        const tall = card.offsetHeight || CARD_H;
        if (card.dataset.corkColumn !== undefined) {
          const top = tops.get(card.dataset.corkColumn) || 0;
          card.style.top = `${top}px`;
          tops.set(card.dataset.corkColumn, top + tall + GAP_Y);
        }
        bottom = Math.max(bottom, (parseFloat(card.style.top) || 0) + tall);
      }
      board.style.height = `${bottom + GAP_Y}px`;
    }

    let drag = null;
    let corkSave = Promise.resolve();

    function saveCorkboard(next) {
      const bookId = view.bookId;
      corkSave = corkSave.then(() => hub.runCommand({
        action: 'set_planning', book: bookId, planning: { corkboard: next },
      })).catch(() => null);
      globalThis.CartoVoxClose?.follow('corkboard', 'Corkboard in Write', corkSave);
      return corkSave;
    }

    function onCorkDown(event) {
      const grip = event.target?.closest?.('.ms-cork-grip');
      const card = grip?.closest?.('[data-cork-card]');
      if (!card || view.outlineMode !== 'corkboard' || event.button > 0) return;
      event.preventDefault();
      grip.setPointerCapture?.(event.pointerId);
      drag = { card, grip, x: event.clientX, y: event.clientY,
               left: parseFloat(card.style.left) || 0, top: parseFloat(card.style.top) || 0 };
      card.classList.add('is-dragging');
    }

    function onCorkMove(event) {
      if (!drag) return;
      drag.card.style.left = `${Math.max(0, Math.round(drag.left + event.clientX - drag.x))}px`;
      drag.card.style.top = `${Math.max(0, Math.round(drag.top + event.clientY - drag.y))}px`;
    }

    function onCorkUp() {
      if (!drag) return;
      const { card } = drag;
      drag = null;
      card.classList.remove('is-dragging');
      const place = [parseFloat(card.style.left) || 0, parseFloat(card.style.top) || 0];
      const book = hub.currentBook();
      if (!book) return;
      const next = { ...placedCards(book), [card.dataset.corkCard]: place };
      book.corkboard = next;
      saveCorkboard(next);
    }

    /* The keyboard's way to place a card: its focused strip moves with the
       arrow keys (Shift for a card's width at a time), saved once the keys
       stop. */
    const CORK_KEYS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    let corkKeyTimer = null, moved = null;
    function saveMovedCard() {
      if (!moved) return;
      clearTimeout(corkKeyTimer);
      corkKeyTimer = null;
      drag = { card: moved };
      moved = null;
      onCorkUp();
      return corkSave;
    }
    globalThis.CartoVoxClose?.watch('cork-move', () => moved && 'Corkboard in Write', saveMovedCard);


    function onCorkKey(event) {
      const grip = event.target?.closest?.('.ms-cork-grip');
      const card = grip?.closest?.('[data-cork-card]');
      const step = CORK_KEYS[event.key];
      if (!card || !step || view.outlineMode !== 'corkboard' || event.altKey || event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      const size = event.shiftKey ? CARD_W + GAP_X : GAP_Y;
      card.style.left = `${Math.max(0, (parseFloat(card.style.left) || 0) + step[0] * size)}px`;
      card.style.top = `${Math.max(0, (parseFloat(card.style.top) || 0) + step[1] * size)}px`;
      // A card moved from its chapter's column keeps its own place now.
      delete card.dataset.corkColumn;
      clearTimeout(corkKeyTimer);
      moved = card;
      corkKeyTimer = setTimeout(saveMovedCard, 400);
    }

    function bindCorkboard() {
      const body = el(ids.outlineBody);
      listen(body, 'pointerdown', onCorkDown);
      listen(body, 'pointermove', onCorkMove);
      listen(body, 'pointerup', onCorkUp);
      listen(body, 'pointercancel', onCorkUp);
      listen(body, 'keydown', onCorkKey);
    }

    function tidyCorkboard() {
      const book = hub.currentBook();
      if (book) book.corkboard = {};
      return saveCorkboard({}).then(() => { if (view.outlineMode === 'corkboard') renderCorkboard(); });
    }

    Object.assign(hub, {renderPlotlines: render, renderTimeline, renderCorkboard});
    return Object.freeze({render, renderTimeline, renderCorkboard, bind: () => { bind(); bindCorkboard(); }});
  }
  return Object.freeze({create, model, matches, filterError, povColor, timeline});
}));
