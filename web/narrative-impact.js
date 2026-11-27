/* Old names in your books (world/manuscript/impact.py): where a chapter
   still uses a name the world has since changed, and a way to change it,
   book by book, through the book's own Replace (history kept). */
(function attachAtlasNarrativeImpact(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasNarrativeImpact = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function narrativeImpactModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* One row per changed name and book: the chapters it is in, and how often. */
  function group(found) {
    const rows = new Map();
    for (const hit of found || []) {
      const key = `${hit.old}\u0000${hit.book}`;
      if (!rows.has(key)) rows.set(key, {old: hit.old, new: hit.new, type: hit.type, book: hit.book,
        book_title: hit.book_title, chapters: [], count: 0, snippets: []});
      const row = rows.get(key);
      row.chapters.push({file: hit.chapter, title: hit.chapter_title, count: hit.count});
      row.count += hit.count;
      if (row.snippets.length < 2) row.snippets.push(...hit.snippets.slice(0, 2 - row.snippets.length));
    }
    return [...rows.values()].sort((a, b) => b.count - a.count || a.old.localeCompare(b.old));
  }

  function create(context) {
    const {document: doc, state, escapeHtml, host} = context;
    const openReview = context.openReview || null;
    const request = context.fetch;
    let review = null, loadedFor = null, busy = false, status = '';
    const url = () => `/api/worlds/${encodeURIComponent(state.activeWorldId)}/manuscript`;

    async function command(body) {
      const response = await request(url(), {method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)});
      const result = await response.json();
      if (!response.ok) throw Error(result.error || t('The books could not be read.'));
      return result;
    }

    async function load() {
      const world = state.activeWorldId;
      try {
        const result = await command({action: 'impact_review'});
        if (state.activeWorldId !== world) return;
        review = result.impact;
      } catch (error) { review = {found: [], renamed: 0, error: error.message}; }
      loadedFor = world;
      render();
    }

    async function change(row) {
      if (busy) return;
      busy = true;
      status = t('Changing “{old}” to “{new}” in {book}…', { old: row.old, new: row.new, book: row.book_title });
      render();
      try {
        const result = await command({action: 'replace_book', book: row.book, find: row.old, replace: row.new,
          case: true, whole: true, chapters: row.chapters.map(chapter => chapter.file)});
        const total = Number(result.replaced?.replaced || 0);
        status = t('Changed {count} “{old}” to “{new}” in {book}. Each chapter keeps its previous text in history.', { count: total, old: row.old, new: row.new, book: row.book_title });
        loadedFor = null;
        busy = false;
        await load();
        return;
      } catch (error) { status = error.message; }
      busy = false;
      render();
    }

    function render() {
      const target = host();
      if (!target) return;
      /* The empty, loading, error and result lines are the view's state, not
         explanations of it: they stand (data-keep-note) when every note
         folds behind its hover mark. */
      if (!state.activeWorldId) { target.innerHTML = '<p class="side-note" data-keep-note data-i18n="Open a world to read its books against its names.">Open a world to read its books against its names.</p>'; return; }
      if (loadedFor !== state.activeWorldId || !review) {
        target.innerHTML = '<p class="side-note" data-keep-note data-i18n="Reading your books for names the world has changed…">Reading your books for names the world has changed…</p>';
        if (loadedFor !== state.activeWorldId) { loadedFor = state.activeWorldId; load(); }
        return;
      }
      const rows = group(review.found);
      target.innerHTML = `
        <section class="impact-view" aria-label="Old names in your books" data-i18n-attrs="aria-label">
          <h2 data-i18n="Old names in your books">Old names in your books</h2>
          <p class="side-note" data-i18n="Renamed places your chapters still call by the old name.">Renamed places your chapters still call by the old name.</p>
          ${openReview ? `<p class="impact-review-actions">
            <button type="button" class="btn btn-ghost btn-sm" data-impact-review="names">${escapeHtml(t('Review and change across all chapters…'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-impact-review="maps">${escapeHtml(t('Refresh embedded maps…'))}</button></p>` : ''}
          ${review.error ? `<p class="side-note" data-keep-note>${escapeHtml(review.error)}</p>` : ''}
          ${rows.length ? rows.map((row, index) => `
            <article class="impact-row">
              <h3>${escapeHtml(row.old)} → ${escapeHtml(row.new)} <small>${escapeHtml(row.count === 1 ? t('1 time in {book}', { book: row.book_title }) : t('{count} times in {book}', { count: row.count, book: row.book_title }))}</small></h3>
              <p class="impact-chapters">${row.chapters.map(chapter => `${escapeHtml(chapter.title || chapter.file)} ×${chapter.count}`).join(' · ')}</p>
              ${row.snippets.map(text => `<blockquote>${escapeHtml(text)}</blockquote>`).join('')}
              <button type="button" class="btn btn-ghost btn-sm" data-impact-change="${index}"${busy ? ' disabled' : ''}>${escapeHtml(t('Change them in {book}', { book: row.book_title }))}</button>
            </article>`).join('')
            : `<p class="side-note" id="impact-none" data-keep-note>${escapeHtml(review.renamed ? t('Your books use none of the names this world has changed.') : t('This world has changed none of its names.'))}</p>`}
          <p id="impact-status" class="side-note" role="status">${escapeHtml(status)}</p>
        </section>`;
      // Every occurrence in every book in one review, and the maps the
      // chapters embed (web/continuity-review.js); the list reads again
      // when it closes, as the review may have changed the books.
      target.querySelectorAll('[data-impact-review]').forEach(button =>
        button.addEventListener('click', () => openReview(button.dataset.impactReview, {
          onClose: () => {
            if (!host()?.querySelector('.impact-view')) return;
            loadedFor = null;
            render();
          },
        })));
      target.querySelectorAll('[data-impact-change]').forEach(button =>
        button.addEventListener('click', () => change(rows[Number(button.dataset.impactChange)])));
    }

    return Object.freeze({render, reset: () => { review = null; loadedFor = null; }});
  }

  return {create, group};
}));
