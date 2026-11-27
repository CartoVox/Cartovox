/* Review across all chapters (world/manuscript/rename_batch.py and
   world/manuscript/figure_refresh.py).

   One dialog with two pages. Renamed places: every occurrence of every
   name the world has changed, in every chapter of every book, each with
   its words around it and what it would become, to tick or untick; Change
   writes the ticked ones in one step that one Undo takes back. Embedded
   maps: every map a chapter embeds that is older than the world, and why;
   Refresh draws them again from how they were made, also undoable.

   It is opened from the Compendium's "Old names in your books", from an
   Old name finding in Checks and from the Manuscript's Book tools, so it
   loads on its own (group "continuity") and builds its dialog in the body,
   where it shows whichever workspace is open. Before it writes it asks the
   Manuscript to save the open chapter (`beforeWrite`), and afterwards hands
   it the chapters rewritten (`afterWrite`) so the editor takes them up. */
(function attachAtlasContinuityReview(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasContinuityReview = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function continuityReviewModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  // Why an occurrence starts unticked (rename_batch.review's `hold`).
  const HOLDS = Object.freeze({
    year: 'Set in a past year: the place may still have had its old name then.',
    accepted: 'You kept the old name in this chapter in Checks.',
    shared: 'Another place is still called {old}.',
    lower: 'Written in other capitals: it may be an ordinary word.',
  });
  // Why a map is older than the world (figure_refresh.review's `reasons`).
  const REASONS = Object.freeze({
    missing: 'Its picture is missing.',
    world: 'The world has been rebuilt since.',
    look: 'The map it was cut from has been redrawn or restyled.',
    names: 'Names have changed since.',
    chapter: 'The chapter’s scene places or days have changed.',
    plate: 'An atlas plate: refresh it from the Atlas.',
    recipe: 'Made before maps kept how they were drawn: insert it again once to keep it current.',
  });

  const keyOf = row => `${row.book}\u0000${row.chapter}\u0000${row.start}`;

  /* Occurrences grouped by changed name, then by chapter, in book order. */
  function groupOccurrences(rows) {
    const names = new Map();
    for (const row of rows || []) {
      const name = `${row.old}\u0000${row.new}`;
      if (!names.has(name)) names.set(name, {old: row.old, new: row.new, chapters: new Map(), count: 0});
      const group = names.get(name);
      const chapter = `${row.book}\u0000${row.chapter}`;
      if (!group.chapters.has(chapter)) {
        group.chapters.set(chapter, {book: row.book, book_title: row.book_title, chapter: row.chapter,
          chapter_title: row.chapter_title, rows: []});
      }
      group.chapters.get(chapter).rows.push(row);
      group.count += 1;
    }
    return [...names.values()].map(group => ({...group, chapters: [...group.chapters.values()]}))
      .sort((a, b) => b.count - a.count || a.old.localeCompare(b.old));
  }

  /* The ticked occurrences as the server wants them: {book: {chapter: [start]}}. */
  function acceptedStarts(rows, ticked) {
    const accept = {};
    for (const row of rows || []) {
      if (!ticked.get(keyOf(row))) continue;
      const book = accept[row.book] || (accept[row.book] = {});
      (book[row.chapter] || (book[row.chapter] = [])).push(row.start);
    }
    return accept;
  }

  function create(context) {
    const {document: doc, state, escapeHtml} = context;
    const request = context.fetch;
    const beforeWrite = context.beforeWrite || (async () => true);
    const afterWrite = context.afterWrite || (() => {});
    const announce = context.announceInteraction || (() => {});
    let dialog = null, page = 'names', names = null, maps = null, busy = false, status = '';
    let ticked = new Map();
    let onClose = null;
    const url = () => `/api/worlds/${encodeURIComponent(state.activeWorldId)}/manuscript`;

    async function command(body) {
      const response = await request(url(), {method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)});
      const result = await response.json().catch(() => ({}));
      if (!response.ok) {
        const error = Error(result.error || t('The books could not be read.'));
        error.conflict = response.status === 409;
        throw error;
      }
      return result;
    }

    function build() {
      if (dialog?.isConnected) return dialog;
      dialog = doc.createElement('dialog');
      dialog.className = 'continuity-review';
      dialog.setAttribute('aria-labelledby', 'continuity-review-title');
      dialog.innerHTML = `
        <header class="panel-title-row">
          <h2 id="continuity-review-title">${escapeHtml(t('Review across all chapters'))}</h2>
          <button type="button" class="icon-btn" data-panel-close aria-label="${escapeHtml(t('Close Review across all chapters'))}">&times;</button>
        </header>
        <div class="continuity-review-pages" role="tablist">
          <button type="button" role="tab" data-continuity-page="names">${escapeHtml(t('Renamed places'))}</button>
          <button type="button" role="tab" data-continuity-page="maps">${escapeHtml(t('Embedded maps'))}</button>
        </div>
        <div class="continuity-review-body" data-continuity-body></div>
        <p class="side-note continuity-review-status" role="status" aria-live="polite" data-continuity-status></p>
        <footer class="continuity-review-actions" data-continuity-actions></footer>`;
      dialog.querySelector('[data-panel-close]').addEventListener('click', () => dialog.close());
      dialog.addEventListener('close', () => {
        const callback = onClose;
        onClose = null;
        callback?.();
      });
      dialog.addEventListener('click', onClick);
      dialog.addEventListener('change', onChange);
      doc.body.appendChild(dialog);
      return dialog;
    }

    /* `options.onClose` is called once when the dialog closes, so the view
       that opened it can read the books again. */
    async function open(which = 'names', options = {}) {
      if (!state.activeWorldId) return false;
      page = which === 'maps' ? 'maps' : 'names';
      onClose = typeof options.onClose === 'function' ? options.onClose : null;
      names = null;
      maps = null;
      status = '';
      build();
      if (!dialog.open) dialog.showModal();
      await load();
      return true;
    }

    async function load() {
      const world = state.activeWorldId;
      busy = true;
      render();
      try {
        // The open chapter is saved first, so the review reads its words.
        if (!await beforeWrite()) throw Error(t('Save the open chapter first.'));
        if (page === 'names') {
          const result = await command({action: 'rename_review'});
          if (state.activeWorldId !== world) return;
          names = result.review;
          ticked = new Map((names.occurrences || []).map(row => [keyOf(row), Boolean(row.checked)]));
        } else {
          const result = await command({action: 'figures_review'});
          if (state.activeWorldId !== world) return;
          maps = result.figures;
        }
      } catch (error) { status = error.message; }
      busy = false;
      render();
    }

    function namesSummary() {
      const rows = names?.occurrences || [];
      const chosen = rows.filter(row => ticked.get(keyOf(row))).length;
      return `${rows.length === 1 ? t('1 occurrence') : t('{count} occurrences', {count: rows.length})}`
        + ` · ${names.chapters === 1 ? t('1 chapter') : t('{count} chapters', {count: names.chapters})}`
        + ` · ${t('{count} to change', {count: chosen})}`
        + (names.truncated ? ` · ${t('The first {count} are listed.', {count: rows.length})}` : '');
    }

    function namesHtml() {
      if (!names) return `<p class="side-note">${escapeHtml(t('Reading every chapter of every book…'))}</p>`;
      const rows = names.occurrences || [];
      if (!rows.length) {
        return `<p class="side-note">${escapeHtml(names.pairs?.length
          ? t('Your books use none of the names this world has changed.')
          : t('This world has changed none of its names.'))}</p>`;
      }
      return `<p class="continuity-review-summary"><span data-continuity-count>${escapeHtml(namesSummary())}</span>
          <button type="button" class="btn btn-ghost btn-sm" data-continuity-all="1">${escapeHtml(t('Tick all'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-continuity-all="0">${escapeHtml(t('Untick all'))}</button></p>
        ${groupOccurrences(rows).map(group => `
          <section class="continuity-name">
            <h3>${escapeHtml(group.old)} → ${escapeHtml(group.new)}</h3>
            ${group.chapters.map(chapter => `
              <h4>${escapeHtml(chapter.book_title)} · ${escapeHtml(chapter.chapter_title || chapter.chapter)}</h4>
              <ul class="continuity-hits">${chapter.rows.map(row => {
                const on = Boolean(ticked.get(keyOf(row)));
                const tags = [row.dialogue ? t('In dialogue') : '', row.possessive ? t('Possessive') : '',
                  row.hold ? t(HOLDS[row.hold] || '', {old: row.old}) : ''].filter(Boolean);
                return `<li class="continuity-hit${on ? '' : ' is-skipped'}"><label>
                  <input type="checkbox" data-continuity-hit="${escapeHtml(keyOf(row))}"${on ? ' checked' : ''}
                    aria-label="${escapeHtml(t('Change this occurrence'))}">
                  <span class="continuity-context">${escapeHtml(row.before)}<del>${escapeHtml(row.text)}</del><ins>${escapeHtml(row.replacement)}</ins>${escapeHtml(row.after)}</span></label>
                  ${tags.length ? `<p class="continuity-tags">${tags.map(tag => `<span>${escapeHtml(tag)}</span>`).join('')}</p>` : ''}</li>`;
              }).join('')}</ul>`).join('')}
          </section>`).join('')}`;
    }

    function mapsHtml() {
      if (!maps) return `<p class="side-note">${escapeHtml(t('Reading every chapter of every book…'))}</p>`;
      const rows = maps.figures || [];
      if (!rows.length) {
        return `<p class="side-note">${escapeHtml(maps.embedded
          ? t('Every map your chapters embed is as current as the world.')
          : t('No chapter embeds a map yet.'))}</p>`;
      }
      return `<p class="continuity-review-summary">${escapeHtml(maps.outdated === 1
          ? t('1 map can be drawn again from how it was made.')
          : t('{count} maps can be drawn again from how they were made.', {count: maps.outdated}))}</p>
        <ul class="continuity-maps">${rows.map(row => `
          <li class="continuity-map" data-status="${escapeHtml(row.status)}">
            <h3>${escapeHtml(row.label)}</h3>
            <p class="continuity-path">${escapeHtml(row.path)}</p>
            <ul class="continuity-reasons">${(row.reasons || []).map(reason => `<li>${escapeHtml(t(REASONS[reason] || reason))}</li>`).join('')}</ul>
            <p class="side-note">${escapeHtml(t('In {chapters}', {chapters: row.chapters.map(chapter =>
              `${chapter.book_title} · ${chapter.chapter_title || chapter.chapter}`).join(', ')}))}</p>
          </li>`).join('')}</ul>`;
    }

    function actionsHtml() {
      const off = busy ? ' disabled' : '';
      if (page === 'names') {
        const chosen = (names?.occurrences || []).filter(row => ticked.get(keyOf(row))).length;
        return `${names?.undo ? `<button type="button" class="btn btn-ghost btn-sm" data-continuity-do="undo-names"${off}>${escapeHtml(t('Undo the last change of names'))}</button>` : ''}
          <button type="button" class="btn btn-primary btn-sm" data-continuity-do="apply"${off || (chosen ? '' : ' disabled')}>${escapeHtml(
            chosen === 1 ? t('Change 1 occurrence') : t('Change {count} occurrences', {count: chosen}))}</button>`;
      }
      return `${maps?.undo ? `<button type="button" class="btn btn-ghost btn-sm" data-continuity-do="undo-maps"${off}>${escapeHtml(t('Undo the last refresh'))}</button>` : ''}
        <button type="button" class="btn btn-primary btn-sm" data-continuity-do="refresh"${off || (maps?.outdated ? '' : ' disabled')}>${escapeHtml(
          t('Refresh outdated embedded maps'))}</button>`;
    }

    function render() {
      if (!dialog) return;
      dialog.querySelectorAll('[data-continuity-page]').forEach(button => {
        button.setAttribute('aria-selected', String(button.dataset.continuityPage === page));
      });
      dialog.querySelector('[data-continuity-body]').innerHTML = page === 'names' ? namesHtml() : mapsHtml();
      dialog.querySelector('[data-continuity-status]').textContent = status;
      dialog.querySelector('[data-continuity-actions]').innerHTML = actionsHtml();
    }

    function onChange(event) {
      const box = event.target.closest?.('[data-continuity-hit]');
      if (!box) return;
      ticked.set(box.dataset.continuityHit, box.checked);
      box.closest('.continuity-hit')?.classList.toggle('is-skipped', !box.checked);
      // Only the count and the button change: the list keeps its scroll.
      dialog.querySelector('[data-continuity-actions]').innerHTML = actionsHtml();
      const count = dialog.querySelector('[data-continuity-count]');
      if (count) count.textContent = namesSummary();
    }

    async function onClick(event) {
      const target = event.target;
      const tab = target.closest?.('[data-continuity-page]');
      if (tab && !busy) {
        page = tab.dataset.continuityPage;
        status = '';
        if (page === 'names' ? !names : !maps) await load();
        else render();
        return;
      }
      const all = target.closest?.('[data-continuity-all]');
      if (all) {
        for (const key of ticked.keys()) ticked.set(key, all.dataset.continuityAll === '1');
        render();
        return;
      }
      const action = target.closest?.('[data-continuity-do]')?.dataset.continuityDo;
      if (!action || busy) return;
      if (action === 'apply') await applyNames();
      else if (action === 'undo-names') await undoNames();
      else if (action === 'refresh') await refreshMaps();
      else if (action === 'undo-maps') await undoMaps();
    }

    /* One write: the open chapter saved first, then the command; a chapter
       changed in between (409) is said and the review read again. */
    async function write(body, key, isMaps = false) {
      busy = true;
      status = t('Working…');
      render();
      let result = null;
      try {
        if (!await beforeWrite()) throw Error(t('Save the open chapter first.'));
        result = (await command(body))[key];
      } catch (error) {
        status = error.conflict ? `${error.message} ${t('The review was read again.')}` : error.message;
      }
      busy = false;
      if (result) status = '';
      if (result && !isMaps) afterWrite(result.chapters || []);
      if (isMaps) maps = null; else names = null;
      const said = status;
      await load();
      if (!result) status = said;
      return result;
    }

    async function applyNames() {
      const accept = acceptedStarts(names?.occurrences, ticked);
      const result = await write({action: 'rename_apply', accept, versions: names?.versions || {}}, 'renamed');
      if (!result) { render(); return; }
      const chapters = (result.chapters || []).length;
      status = t('Changed {count} occurrences in {chapters} chapters. Each keeps its previous text in history, and Undo puts them all back.',
        {count: result.replaced, chapters});
      render();
      announce('completed', t('Names changed'), status);
    }

    async function undoNames() {
      const result = await write({action: 'rename_undo'}, 'undone');
      if (!result) { render(); return; }
      status = t('The last change of names is undone in {count} chapters.', {count: (result.chapters || []).length});
      render();
      announce('completed', t('Names put back'), status);
    }

    async function undoMaps() {
      const result = await write({action: 'figures_undo'}, 'undone', true);
      if (!result) { render(); return; }
      status = t('The {count} maps the last refresh drew are put back.', {count: (result.restored || []).length});
      render();
      announce('completed', t('Maps put back'), status);
    }

    async function refreshMaps() {
      const result = await write({action: 'figures_refresh'}, 'refreshed', true);
      if (!result) { render(); return; }
      const failed = (result.failed || []).map(row => `${row.label}: ${row.reason}`).join(' · ');
      status = t('Drew {count} maps again; every chapter embedding them shows the new picture.', {count: result.refreshed.length})
        + (failed ? ` ${t('Not drawn: {list}', {list: failed})}` : '');
      render();
      announce('completed', t('Maps refreshed'), status);
    }

    return Object.freeze({open, close: () => dialog?.close()});
  }

  return {create, groupOccurrences, acceptedStarts};
}));
