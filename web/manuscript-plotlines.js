/* Plotlines reuse the book's real scene metadata; they never invent prose or dates. */
(function attach(root, factory) {
  const api = factory(typeof module === 'object' && module.exports
    ? require('./manuscript-text.js') : root.AtlasManuscriptText);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptPlotlines = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (Text) {
  'use strict';
  const PAGE_COLUMNS = 12, PAGE_ROWS = 20;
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

  function model(chapters, filters = {}) {
    const rows = new Map();
    let total = 0, visible = 0;
    const error = filterError(filters);
    const columns = (chapters || []).map(chapter => {
      const scenes = (chapter.scenes || []).map((scene, index) => ({...scene, index}));
      total += scenes.length;
      const shown = error ? [] : scenes.filter(scene => matches(scene, filters));
      visible += shown.length;
      for (const scene of shown) {
        const tags = scene.plotlines?.length ? scene.plotlines : [''];
        for (const name of tags) {
          const id = name ? `plot:${key(name)}` : '';
          if (!rows.has(id)) rows.set(id, {id, title: name || 'Unassigned', cells: new Map()});
          const row = rows.get(id);
          if (!row.cells.has(chapter.file)) row.cells.set(chapter.file, []);
          row.cells.get(chapter.file).push(scene);
        }
      }
      return {...chapter, scenes: shown};
    });
    return {columns, rows: [...rows.values()].sort((a, b) => a.title.localeCompare(b.title)), total, visible, error};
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
      const date = [year !== null ? `Year ${year}` : '', day !== null ? `day ${day}` : ''].filter(Boolean).join(' · ');
      return `<article class="ms-plotline-card" data-pov-color="${povColor(scene.pov)}">
        <button type="button" class="ms-plotline-open" data-outline-chapter="${escape(chapter.file)}" data-outline-scene="${scene.index}"><strong>${escape(label)}</strong><span>${escape(scene.pov || 'No point of view')} · ${escape(Text.formatWords(scene.words))}</span>${scene.summary ? `<p>${escape(scene.summary)}</p>` : ''}</button>
        ${scene.location_id ? `<button type="button" class="ms-plotline-link" data-plotline-place="${escape(scene.location_id)}">Place: ${escape(scene.location || scene.location_id)}</button>` : `<span class="ms-plotline-fact">${escape(scene.location || 'No world place')}</span>`}
        ${year !== null ? `<button type="button" class="ms-plotline-link" data-plotline-year="${year}" data-plotline-branch="${escape(scene.history_branch || 'canon')}">${escape(date)} · Chronicle</button>` : `<span class="ms-plotline-fact">${escape(date || scene.when || 'No world date')}</span>`}
      </article>`;
    }

    function pager(name, page, count, size, label) {
      if (count <= size) return '';
      return `<div class="ms-plotline-pager" role="group" aria-label="${label}"><button type="button" class="btn btn-ghost btn-sm" data-plotline-page="${name}" data-step="-1"${page === 0 ? ' disabled' : ''}>Previous ${label.toLowerCase()}</button><span>${page * size + 1}–${Math.min(count, (page + 1) * size)} of ${count}</span><button type="button" class="btn btn-ghost btn-sm" data-plotline-page="${name}" data-step="1"${(page + 1) * size >= count ? ' disabled' : ''}>Next ${label.toLowerCase()}</button></div>`;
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
      const grid = model(chapters, filters);
      columnPage = Math.min(columnPage, Math.max(0, Math.ceil(grid.columns.length / PAGE_COLUMNS) - 1));
      rowPage = Math.min(rowPage, Math.max(0, Math.ceil(grid.rows.length / PAGE_ROWS) - 1));
      const columns = grid.columns.slice(columnPage * PAGE_COLUMNS, (columnPage + 1) * PAGE_COLUMNS);
      const rows = grid.rows.slice(rowPage * PAGE_ROWS, (rowPage + 1) * PAGE_ROWS);
      if (info) info.textContent = grid.error || `${book.title} · ${grid.visible} of ${grid.total} scenes · ${grid.rows.length} plotlines`;
      if (!grid.visible) {
        body.innerHTML = `<p class="ms-outline-empty">${escape(grid.error || (grid.total ? 'No scenes match these filters. Clear the filters to see the book.' : 'Add text and scene breaks, then assign plotlines in the Chapter panel.'))}</p>`;
        return;
      }
      body.innerHTML = pager('columns', columnPage, grid.columns.length, PAGE_COLUMNS, 'Chapters')
        + pager('rows', rowPage, grid.rows.length, PAGE_ROWS, 'Plotlines')
        + `<table class="ms-plotline-grid"><caption>Plotlines across chapters. Cards show point of view; a scene can belong to several plotlines.</caption><thead><tr><th scope="col">Plotline</th>${columns.map(chapter => `<th scope="col"><button type="button" class="ms-plotline-link" data-outline-chapter="${escape(chapter.file)}">${escape(chapter.title || chapter.file)}</button></th>`).join('')}</tr></thead><tbody>${rows.map(row => `<tr><th scope="row">${escape(row.title)}</th>${columns.map(chapter => `<td>${(row.cells.get(chapter.file) || []).map(scene => card(scene, chapter)).join('') || '<span class="ms-plotline-fact" data-i18n="No scenes">No scenes</span>'}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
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
      catch (error) { announceInteraction('unavailable', 'Scene date needs review', error.message); }
    }

    function bind() {
      for (const field of FIELDS) listen(control(field), 'input', event => {
        filters[field] = String(event.target.value || ''); columnPage = rowPage = 0; render();
      });
      listen(el(ids.plotlineClear), 'click', () => { resetFilters(); render(); });
      listen(el(ids.outlineBody), 'click', event => {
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

    Object.assign(hub, {renderPlotlines: render});
    return Object.freeze({render, bind});
  }
  return Object.freeze({create, model, matches, filterError, povColor});
}));
