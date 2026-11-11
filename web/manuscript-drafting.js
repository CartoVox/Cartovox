/* Momentum tools inspired by NEO: keep cut passages and defer details.
   Uses the existing save/version/history contract. No external service. */
(function attachManuscriptDrafting(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptDrafting = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function draftingModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function placeholderPattern() {
    return /\\?\[TODO:[ \t]*(?![ \t]*\\?\])([^\]\r\n]{1,240}?)(?:\\)?\]/gi;
  }

  function placeholders(text) {
    const masked = String(text || '').replace(/^(`{3,}|~{3,})[^\n]*\n[\s\S]*?^\1[^\n]*(?:\n|$)|<!--[\s\S]*?-->|`[^`\n]*`/gm,
      hit => ' '.repeat(hit.length));
    return [...masked.matchAll(placeholderPattern())]
      .filter(hit => hit[1].trim()).map(hit => ({ text: hit[1].trim(), marker: hit[0], offset: hit.index }));
  }

  function create(ctx) {
    const { view, editor, ids, hub, deps, el, listen, setHtml, panes } = ctx;
    const { escapeHtml, announceInteraction } = deps;
    let draftWork = null;
    view.draftBusy = false;

    function revealProse() {
      if (deps.window?.matchMedia?.('(max-width: 1099px)').matches) hub.setSideOpen(false);
    }

    function chapterPlaceholders(chapter) {
      const pane = Object.values(panes).find(pane => pane.slot.chapter?.chapter === chapter.file);
      return pane ? placeholders(pane.slot.text) : chapter.placeholders || [];
    }

    function renderDrafting() {
      const book = hub.currentBook();
      const busy = view.draftBusy;
      for (const id of [ids.darlingKeep, ids.placeholderAdd, ids.darlingKeepToolbar, ids.placeholderToolbar]) {
        const control = el(id);
        if (control) control.disabled = !view.chapter || busy || Boolean(view.conflict);
      }
      const ideaAdd = el(ids.ideaAdd);
      if (ideaAdd) ideaAdd.disabled = !book;
      const ideas = book?.ideas || [];
      const list = el(ids.ideasList);
      // A field being typed in keeps its words until it is left.
      const focused = deps.document?.activeElement;
      const typing = focused?.tagName === 'TEXTAREA' && list?.contains?.(focused);
      if (list && !typing) setHtml(list, ideas.length ? ideas.map(row => `<li class="ms-idea">
        <textarea rows="2" maxlength="4000" data-idea-text="${escapeHtml(row.id)}" aria-label="Idea" data-i18n-attrs="aria-label">${escapeHtml(row.text)}</textarea>
        <div class="ms-draft-actions">
          <button type="button" class="btn btn-ghost btn-sm" data-idea-insert="${escapeHtml(row.id)}" ${!view.chapter || view.conflict ? 'disabled' : ''} data-i18n="Insert at cursor">Insert at cursor</button>
          <button type="button" class="btn btn-ghost btn-sm" data-idea-chapter="${escapeHtml(row.id)}" data-i18n="Make a chapter">Make a chapter</button>
          <button type="button" class="btn btn-ghost btn-sm" data-idea-delete="${escapeHtml(row.id)}" data-i18n="Remove">Remove</button>
        </div></li>`).join('') : '<li class="manuscript-scene-empty" data-i18n="No ideas yet. Write one above and keep drafting.">No ideas yet. Write one above and keep drafting.</li>');
      const darlings = book?.darlings || [];
      setHtml(el(ids.darlingsList), darlings.length ? darlings.map(row => `<li class="ms-darling">
        <span class="ms-draft-source">${escapeHtml(row.chapter)}</span>
        <p>${escapeHtml(row.preview)}</p>
        <div class="ms-draft-actions">
          <button type="button" class="btn btn-ghost btn-sm" data-darling-restore="${escapeHtml(row.id)}" ${busy ? 'disabled' : ''} data-i18n="Restore original">Restore original</button>
          <button type="button" class="btn btn-ghost btn-sm" data-darling-insert="${escapeHtml(row.id)}" ${busy || !view.chapter ? 'disabled' : ''} data-i18n="Insert at cursor">Insert at cursor</button>
        </div></li>`).join('') : '<li class="manuscript-scene-empty" data-i18n="No cut passages. Select prose and choose Keep passage.">No cut passages. Select prose and choose Keep passage.</li>');
      const chapters = book?.chapters || [];
      const rows = chapters.flatMap(chapter => chapterPlaceholders(chapter).map((row, index) => ({ ...row, chapter, index })));
      const count = el(ids.placeholderCount);
      if (count) count.textContent = rows.length === 1 ? t('1 unfinished detail') : t('{count} unfinished details', { count: rows.length });
      setHtml(el(ids.placeholdersList), rows.length ? rows.map(row => `<li class="ms-placeholder">
        <span class="ms-draft-source">${escapeHtml(row.chapter.title)}</span>
        <button type="button" data-placeholder-chapter="${escapeHtml(row.chapter.file)}" data-placeholder-index="${row.index}" ${busy ? 'disabled' : ''}>${escapeHtml(row.text)}</button>
        </li>`).join('') : '<li class="manuscript-scene-empty" data-i18n="No unfinished details. Add a placeholder and keep writing.">No unfinished details. Add a placeholder and keep writing.</li>');
    }

    /* Exports and chapter switches wait for this operation through flush.
       The captured pane remains read-only until its disk result is applied. */
    async function mutate(body, prepared = null) {
      if (view.draftBusy || !view.chapter || view.conflict) return null;
      const pane = ctx.activePane(), slot = pane.slot;
      const worldId = view.worldId, bookId = view.bookId, chapter = slot.chapter.chapter;
      if (!await hub.flush()) return null;
      if (view.draftBusy || ctx.activePane() !== pane || view.worldId !== worldId || view.bookId !== bookId
          || slot.chapter?.chapter !== chapter || (prepared && slot.text !== prepared.before)) {
        announceInteraction('unavailable', t('Select the passage again'), t('The chapter changed while saving.'));
        return null;
      }
      view.draftBusy = true;
      slot.draftBusy = true;
      pane.surface?.setReadOnly(true);
      renderDrafting();
      draftWork = (async () => {
        try {
          const result = await hub.runCommand({ ...body, book: bookId, chapter, base_version: slot.version });
          if (!result?.saved || view.worldId !== worldId || view.bookId !== bookId || slot.chapter?.chapter !== chapter) return null;
          const saved = result.saved;
          slot.text = saved.markdown;
          slot.savedText = saved.markdown;
          slot.version = saved.version;
          slot.chapter.history = saved.history || slot.chapter.history;
          slot.chapter.updated_at = saved.updated_at;
          if (saved.annotations) slot.chapter.annotations = saved.annotations;
          if (saved.scenes) slot.chapter.scenes = saved.scenes;
          // Applying the prepared transaction retains rich-editor undo.
          if (prepared?.markdown === saved.markdown) prepared.apply?.();
          pane.text = saved.markdown;
          pane.surface?.setText(saved.markdown);
          hub.writeDraft(slot);
          hub.setStatus('saved', '', slot);
          hub.resetTracking?.();
          hub.scheduleChapterInsights?.();
          announceInteraction('completed', body.action === 'keep_darling' ? 'Passage kept' : 'Passage restored',
            body.action === 'keep_darling' ? 'Its recovery copy is in Draft → Darlings.' : 'The earlier chapter text stays in Versions.');
          if (body.action === 'restore_darling') revealProse();
          return result;
        } catch (error) {
          announceInteraction('failed', t('Draft change not completed'), error.message);
          return null;
        } finally {
          view.draftBusy = false;
          slot.draftBusy = false;
          pane.surface?.setReadOnly(Boolean(slot.conflict));
          hub.render();
        }
      })();
      const result = await draftWork;
      draftWork = null;
      return result;
    }

    async function keepPassage() {
      if (!view.chapter || view.draftBusy) return null;
      const prepared = editor.surface?.prepareCut?.();
      if (!prepared?.excerpt?.trim()) {
        announceInteraction('unavailable', t('Select a passage first'), t('Select the prose you want to keep for later.'));
        return null;
      }
      const result = await mutate({ action: 'keep_darling', markdown: prepared.markdown, excerpt: prepared.excerpt }, prepared);
      if (result) hub.setSideTab('draft');
      return result;
    }

    async function restorePassage(id, atCursor = false) {
      if (view.draftBusy) return null;
      const book = hub.currentBook();
      const row = book?.darlings?.find(row => row.id === id);
      if (!row) return null;
      if (!atCursor) {
        if (!book.chapters.some(chapter => chapter.file === row.chapter)) {
          announceInteraction('unavailable', t('Original chapter is in trash'), t('Restore that chapter from Trash, or insert this passage at the cursor in another chapter.'));
          return null;
        }
        if (view.chapter?.chapter !== row.chapter && !await hub.openChapter(book.id, row.chapter)) return null;
        return mutate({ action: 'restore_darling', darling: id });
      }
      const pane = ctx.activePane(), before = view.text;
      const worldId = view.worldId, bookId = view.bookId, chapter = view.chapter?.chapter;
      const result = await hub.runCommand({ action: 'read_darling', book: bookId, darling: id });
      if (!result?.darling || ctx.activePane() !== pane || view.worldId !== worldId || view.bookId !== bookId
          || view.chapter?.chapter !== chapter || view.text !== before) return null;
      // Give cross-chapter notes their own IDs before parsing the fragment:
      // otherwise adjacent equal note marks merge in the rich editor before
      // the server can distinguish the inserted note from the existing one.
      const anchor_map = { annotations: {}, scenes: {} };
      let markdown = result.darling.markdown;
      for (const [field, pattern, prefix] of [
        ['annotations', /<!-- atlas:note id=([A-Za-z0-9_-]{1,40}) -->/g, 'n'],
        ['scenes', /<!-- atlas:scene id=([A-Za-z0-9_-]{1,40}) -->/g, 's'],
      ]) {
        markdown = markdown.replace(pattern, (marker, id) => {
          const sameChapter = chapter === result.darling.chapter;
          if (sameChapter && (field === 'annotations' || !before.includes(`<!-- atlas:scene id=${id} -->`))) return marker;
          const newId = anchor_map[field][id] || `${prefix}D${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`;
          anchor_map[field][id] = newId;
          return marker.replace(`id=${id}`, `id=${newId}`);
        });
      }
      const prepared = editor.surface?.prepareInsertMarkdown?.(markdown);
      if (!prepared) return null;
      return mutate({ action: 'restore_darling', darling: id, markdown: prepared.markdown, anchor_map }, prepared);
    }

    function addPlaceholder() {
      if (!view.chapter || view.draftBusy || view.conflict) return;
      editor.surface?.insertPlaceholder?.();
      renderDrafting();
      revealProse();
      const rows = placeholders(view.text);
      return rows.length;
    }

    async function goPlaceholder(chapter, index) {
      if (view.draftBusy) return null;
      const bookId = view.bookId;
      if (view.chapter?.chapter !== chapter && !await hub.openChapter(bookId, chapter)) return null;
      const row = placeholders(view.text)[index];
      if (!row) return null;
      const pattern = placeholderPattern();
      let hit;
      for (let i = 0; i <= index; i += 1) hit = editor.surface?.findNext(pattern, { fromStart: i === 0, proseOnly: true });
      revealProse();
      return hit;
    }

    // ------------------------------------------------------------------
    // Ideas: the book's inbox, kept in its manifest
    // ------------------------------------------------------------------

    function ideaText(id) {
      return (hub.currentBook()?.ideas || []).find(row => row.id === id)?.text || '';
    }

    async function addIdea() {
      const field = el(ids.ideaText);
      const text = String(field?.value || '').trim();
      const book = hub.currentBook();
      if (!text || !book) { field?.focus?.(); return null; }
      const result = await hub.runCommand({ action: 'add_idea', book: book.id, text });
      if (result && field) field.value = '';
      renderDrafting();
      return result;
    }

    async function saveIdea(field) {
      const book = hub.currentBook();
      const id = field?.dataset?.ideaText;
      const text = String(field?.value || '').trim();
      if (!book || !id || text === ideaText(id)) return null;
      if (!text) return removeIdea(id);
      return hub.runCommand({ action: 'set_idea', book: book.id, idea: id, text });
    }

    async function removeIdea(id) {
      const book = hub.currentBook();
      if (!book) return null;
      const result = await hub.runCommand({ action: 'delete_idea', book: book.id, idea: id });
      renderDrafting();
      return result;
    }

    /* The idea joins the prose at the caret as one run of text; it stays
       in the list until it is removed. */
    function insertIdea(id) {
      const text = ideaText(id).replace(/\s*\n\s*/g, ' ');
      if (!text || !view.chapter || view.conflict) return false;
      editor.surface?.insertText?.(text);
      return true;
    }

    /* A new chapter after the open one (or at the end), its title the
       idea's first line and its text the whole idea; the idea leaves the
       inbox once the chapter exists. */
    async function ideaToChapter(id) {
      const book = hub.currentBook();
      const text = ideaText(id);
      if (!book || !text || !await hub.flush()) return null;
      const title = text.split('\n')[0].replace(/[\\/:*?"<>|]+/g, ' ').trim().slice(0, 80) || 'New chapter';
      const before = new Set(book.chapters.map(row => row.file));
      const made = await hub.runCommand({ action: 'create_chapter', book: book.id, title,
        markdown: text + '\n', after: view.chapter?.chapter || null });
      if (!made) return null;
      await hub.runCommand({ action: 'delete_idea', book: book.id, idea: id }, { announceError: false });
      const row = (made.book?.chapters || []).find(chapter => !before.has(chapter.file));
      if (row) await hub.openChapter?.(book.id, row.file);
      renderDrafting();
      return row || null;
    }

    function bindDrafting() {
      listen(el(ids.ideaAdd), 'click', () => { addIdea(); });
      listen(el(ids.ideaText), 'keydown', event => {
        if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') { event.preventDefault(); addIdea(); }
      });
      listen(el(ids.ideasList), 'focusout', event => {
        if (event.target?.dataset?.ideaText) saveIdea(event.target);
      });
      listen(el(ids.ideasList), 'click', event => {
        const insert = event.target?.closest?.('[data-idea-insert]');
        const chapter = event.target?.closest?.('[data-idea-chapter]');
        const remove = event.target?.closest?.('[data-idea-delete]');
        if (insert) insertIdea(insert.dataset.ideaInsert);
        else if (chapter) ideaToChapter(chapter.dataset.ideaChapter);
        else if (remove) removeIdea(remove.dataset.ideaDelete);
      });
      for (const id of [ids.darlingKeep, ids.darlingKeepToolbar]) listen(el(id), 'click', keepPassage);
      for (const id of [ids.placeholderAdd, ids.placeholderToolbar]) listen(el(id), 'click', addPlaceholder);
      listen(el(ids.darlingsList), 'click', event => {
        const restore = event.target?.closest?.('[data-darling-restore]');
        const insert = event.target?.closest?.('[data-darling-insert]');
        if (restore) restorePassage(restore.dataset.darlingRestore);
        else if (insert) restorePassage(insert.dataset.darlingInsert, true);
      });
      listen(el(ids.placeholdersList), 'click', event => {
        const go = event.target?.closest?.('[data-placeholder-chapter]');
        if (go) goPlaceholder(go.dataset.placeholderChapter, Number(go.dataset.placeholderIndex));
      });
      listen(deps.document, 'keydown', event => {
        if (event.defaultPrevented || !view.chapter || !(event.ctrlKey || event.metaKey) || !event.shiftKey || event.altKey) return;
        if (event.target?.matches?.('input, textarea, select') && event.target !== el(ctx.activePane().ids.editor)) return;
        const key = String(event.key || '').toLowerCase();
        if (key === 'd') { event.preventDefault(); keepPassage(); }
        if (key === 'x') { event.preventDefault(); addPlaceholder(); }
      });
    }

    const drafting = { renderDrafting, chapterPlaceholders, placeholderRows: placeholders, keepPassage, restorePassage, addPlaceholder, goPlaceholder,
      addIdea, saveIdea, removeIdea, insertIdea, ideaToChapter,
      bindDrafting, waitDraftWork: async () => { if (draftWork) await draftWork; } };
    Object.assign(hub, drafting);
    return drafting;
  }
  return Object.freeze({ create, placeholders, placeholderPattern });
}));
