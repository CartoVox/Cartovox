/* Manuscript binder: the books and chapters rail and what changes them.

   Book and chapter lists, the structure commands (new, rename, move,
   duplicate, trash, restore), writing import, chapter history and the
   ordered exports. Every mutation flushes the open chapter first so a
   rename or move never races a save. */
(function attachAtlasManuscriptBinder(root, factory) {
  const text = typeof module === 'object' && module.exports ? require('./manuscript-text.js') : root.AtlasManuscriptText;
  const api = factory(text);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptBinder = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptBinderModule(Text) {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);

  const { wordCount, formatWords, STATUS_LABELS, bookParts, partLine } = Text;
  // The interface's words where a catalogue is loaded: a Part divider's
  // "Part II", the binder's dialogs and notices read in the app's language.
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* A chapter's comments still open: written, and not resolved. */
  const openComments = rows => (Array.isArray(rows)
    ? rows.filter(row => !row.resolved && String(row.text || '').trim()).length : 0);

  function create(ctx) {
    const { view, ids, hub, deps, el, listen, setHtml, editor } = ctx;
    const { escapeHtml, announceInteraction, requestConfirmation, requestTextInput, openExternal, FileReaderClass } = deps;

    const api = (...args) => hub.api(...args);
    const manuscriptUrl = (...args) => hub.manuscriptUrl(...args);
    const runCommand = (...args) => hub.runCommand(...args);
    const structureChanged = (...args) => hub.structureChanged(...args);
    const currentBook = (...args) => hub.currentBook(...args);
    const flush = (...args) => hub.flush(...args);
    const save = (...args) => hub.save(...args);
    const openChapter = (...args) => hub.openChapter(...args);
    const closeChapter = (...args) => hub.closeChapter(...args);
    const rememberSelection = (...args) => hub.rememberSelection(...args);
    const applyManuscript = (...args) => hub.applyManuscript(...args);
    const clearDraft = (...args) => hub.clearDraft(...args);
    const writeDraft = (...args) => hub.writeDraft(...args);
    const setStatus = (...args) => hub.setStatus(...args);
    const render = (...args) => hub.render(...args);
    const buildReadView = (...args) => hub.buildReadView(...args);
    // The interface language an export is made from: a book whose language
    // is "the app's language" prints its own words in it.
    const uiLanguage = () => globalThis.__atlasInterfaceLanguage?.language?.() || 'en';

    // ------------------------------------------------------------------
    // Books
    // ------------------------------------------------------------------

    async function newBook() {
      if (!view.worldId) return null;
      // A title is required, so the field starts with one: an empty
      // Create book used to close the dialog and make nothing.
      const title = await requestTextInput({
        title: t('New book'), description: t('Title'),
        initial: t('Untitled book'),
        confirmLabel: t('Create book'),
      });
      if (!title) return null;
      if (!await flush()) return null;
      // Its page follows the reader's region, as the atlas's paper does.
      const paper = globalThis.AtlasFormatting?.paperSize?.() || 'a4';
      const result = await runCommand({ action: 'create_book', title, page_size: paper });
      if (!result) return null;
      hub.dropSplit?.();
      closeChapter();
      view.bookId = result.book.id;
      view.checks = null;
      rememberSelection();
      render();
      return result.book;
    }

    async function renameBook() {
      const book = currentBook();
      if (!book) return null;
      const title = await requestTextInput({
        title: t('Rename book'), initial: book.title, confirmLabel: t('Rename'),
        description: t('Title'),
      });
      if (!title || title === book.title) return null;
      if (!await flush()) return null;
      const openChapterId = view.chapter?.chapter || null;
      const result = await runCommand({ action: 'rename_book', book: book.id, title });
      if (!result) return null;
      view.bookId = result.book.id;
      structureChanged();
      if (view.chapter) {
        view.chapter.book = result.book.id;
        rememberSelection();
        hub.rememberSplit?.();
      }
      render();
      if (openChapterId && !view.chapter) await openChapter(result.book.id, openChapterId);
      return result.book;
    }

    async function deleteBook() {
      const book = currentBook();
      if (!book) return null;
      const confirmed = await requestConfirmation({
        eyebrow: t('Move to trash'),
        title: t('Move “{title}” to the manuscript trash?', { title: book.title }),
        description: `${book.chapters.length === 1 ? t('1 chapter goes with it.')
          : t('{count} chapters go with it.', { count: book.chapters.length })} ${t('Manage › Trash brings it back.')}`,
        confirmLabel: t('Move to trash'),
      });
      if (!confirmed) return null;
      if (!await flush()) return null;
      const result = await runCommand({ action: 'delete_book', book: book.id });
      if (!result) return null;
      structureChanged();
      hub.dropSplit?.();
      closeChapter();
      view.bookId = view.manuscript.books[0]?.id || null;
      rememberSelection();
      render();
      const next = currentBook();
      if (next?.chapters?.[0]) await openChapter(next.id, next.chapters[0].file);
      landFocus();
      return result;
    }

    /* The control the keyboard stood on went with what was removed or
       closed: it goes on to the open chapter, or to the button that makes
       the next one. */
    function landFocus() {
      const tab = el(ids.tab);
      const focused = tab?.ownerDocument?.activeElement;
      if (focused && focused !== tab.ownerDocument.body && focused.checkVisibility?.()) return;
      const next = [...(tab?.querySelectorAll?.('[data-chapter][aria-current="true"], #manuscript-new-chapter, #manuscript-new-book') || [])]
        .find(node => node.checkVisibility?.());
      next?.focus?.();
    }

    async function selectBook(bookId) {
      if (!bookId || bookId === view.bookId) return null;
      if (!await flush()) return null;
      hub.dropSplit?.();
      closeChapter();
      view.bookId = bookId;
      view.checks = null;
      view.bookSearch = '';
      view.searchResults = null;
      rememberSelection();
      render();
      const first = currentBook()?.chapters?.[0];
      if (first) openChapter(bookId, first.file);
      if (view.reading) buildReadView();
      return currentBook();
    }

    // ------------------------------------------------------------------
    // Chapters
    // ------------------------------------------------------------------

    async function newChapter() {
      const book = currentBook();
      if (!book) return null;
      const title = await requestTextInput({
        title: t('New chapter'), description: t('Title'),
        initial: t('Chapter {number}', { number: (book.chapters?.length || 0) + 1 }),
        confirmLabel: t('Create chapter'),
      });
      if (!title) return null;
      if (!await flush()) return null;
      const result = await runCommand({
        action: 'create_chapter', book: book.id, title,
        after: view.chapter?.chapter || null,
      });
      if (!result) return null;
      structureChanged();
      const created = result.book.chapters.find(row => row.title === title)
        || result.book.chapters.find(row => row.file.toLowerCase() === title.trim().toLowerCase());
      render();
      if (created) {
        await openChapter(result.book.id, created.file);
        // A chapter made to be written in takes the caret: after Create
        // chapter the writer's first keys went nowhere.
        editor?.surface?.focus?.();
      }
      return created || null;
    }

    function writingFileData(file) {
      return new Promise((resolve, reject) => {
        if (!FileReaderClass) {
          reject(new Error(t('This browser cannot read local writing files.')));
          return;
        }
        const reader = new FileReaderClass();
        reader.onload = () => resolve(String(reader.result || ''));
        reader.onerror = () => reject(new Error(t('The selected writing file could not be read.')));
        reader.readAsDataURL(file);
      });
    }

    /* The files of a Scrivener project the import reads: its binder, each
       document's text, synopsis and notes in either layout, and pictures and
       PDFs for the research shelf (the same list as world/scrivener_project.py).
       Other media, snapshots and search indexes stay on the author's disk. */
    const SCRIVENER_PART = /(?:^|\/)(?:[^/]+\.scrivx|Files\/Data\/[^/]+\/(?:content\.rtf|synopsis\.txt|notes\.rtf)|Files\/Docs\/\d+(?:\.rtf|_synopsis\.txt|_notes\.rtf)|Files\/Data\/[^/]+\/content\.(?:png|jpe?g|gif|webp|pdf)|Files\/Docs\/\d+\.(?:png|jpe?g|gif|webp|pdf))$/i;

    function scrivenerProject(files) {
      const all = Array.from(files || []);
      const binder = all.find(part => /\.scrivx$/i.test(part.name));
      if (!binder) return null;
      const path = String(binder.webkitRelativePath || binder.name);
      const folder = path.includes('/') ? path.split('/').slice(0, -1).join('/') : '';
      const name = (folder.split('/').pop() || binder.name.replace(/\.scrivx$/i, '')).replace(/\.scriv$/i, '');
      return {
        name: `${name}.scriv`,
        projectFiles: all.filter(part => SCRIVENER_PART.test(String(part.webkitRelativePath || part.name))),
      };
    }

    function setImportStatus(message, isError = false) {
      const status = el(ids.importStatus);
      if (!status) return;
      status.textContent = message;
      status.classList?.toggle?.('is-error', isError);
    }

    /* What the import found, before it writes anything. The chapter list is
       the part that matters: a book that came apart wrongly is obvious in it
       at a glance, where after the fact it is an editor full of the wrong
       chapters and a long walk back. */
    function confirmImport(file, plan, intoBook, mode = 'chapter') {
      const chapters = Array.isArray(plan.chapters) ? plan.chapters : [];
      const count = Number(plan.chapter_count) || chapters.length;
      const words = Number(plan.word_count) || 0;
      const shown = chapters.slice(0, 8).map(
        row => `  ${row.title} · ${t('{count} words', { count: deviceNumber(Number(row.words)) })}`);
      if (count > shown.length) shown.push(`  ${t('… and {count} more', { count: count - shown.length })}`);
      const destination = intoBook
        ? t('It is added to “{title}”, after the chapter you have open.', { title: intoBook.title })
        : t('They go into a new book of their own.');
      // A whole book that came back in one piece is the one case worth
      // saying out loud: the chapters are still in there, the file just does
      // not mark them in any way this can read.
      const unsplit = mode === 'book' && count === 1
        ? '\n\n' + t('No chapter breaks found. Headings or “Chapter 3” lines would split it.')
        : '';
      const warnings = Array.isArray(plan.warnings) ? '\n\n' + plan.warnings.join('\n') : '';
      return requestConfirmation({
        eyebrow: mode === 'book' ? t('Import book') : t('Import writing'),
        title: count === 1
          ? t('One chapter from {file}', { file: file.name })
          : t('{count} chapters from {file}', { count, file: file.name }),
        description: `${shown.join('\n')}\n\n${t('{count} words in all.', { count: deviceNumber(words) })} `
          + `${destination} ${t('The original is kept.')}${unsplit}${warnings}`,
        actionHelp: {
          confirm: 'Import the chapters listed here into the manuscript.',
          cancel: 'Return to the manuscript without importing this file.',
        },
        confirmLabel: count === 1 ? t('Add chapter') : t('Import {count} chapters', { count }),
      });
    }

    /* `mode` is which button was pressed. "book" means the file is a whole
       manuscript: it always makes a book of its own and keeps whatever
       chapters the reader finds in it. "chapter" is one piece of writing for
       the book already open — unless it turns out to hold several chapters,
       which is a book too, and says so before writing anything. */
    async function importChapter(file, mode = 'chapter') {
      const book = currentBook();
      if (!view.worldId || !file) return null;
      const buttons = [el(ids.importWriting), el(ids.importBook), el(ids.importScrivener)];
      const input = el(ids.importFile);
      for (const button of buttons) { if (button) button.disabled = true; }
      setImportStatus(t('Importing {file}…', { file: file.name }));
      try {
        if (!await flush()) return null;
        // A Scrivener project picked as a folder travels as its binder and
        // document files; anything else (a zipped .scriv included) as itself.
        const upload = file.projectFiles
          ? { files: await Promise.all(file.projectFiles.map(async part => ({
            path: part.webkitRelativePath || part.name, data_url: await writingFileData(part),
          }))) }
          : { filename: file.name, data_url: await writingFileData(file) };
        const title = String(file.name || 'Imported writing')
          .replace(/\.(?:pdf|docx|markdown|md|opml|rtf|txt|zip)$/i, '').replace(/\.scriv$/i, '');
        const endpoint = `/api/worlds/${encodeURIComponent(view.worldId)}/writing/import`;
        const send = extra => api(endpoint, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            source: 'scrivener', ...upload,
            chapter_title: title, book_title: title, ...extra,
          }),
        });

        setImportStatus(t('Reading {file}…', { file: file.name }));
        const looked = await send({ preview: true });
        if (!looked.ok) throw new Error(looked.body?.error || t('Writing import failed.'));
        const plan = looked.body?.preview || {};
        // A file that comes apart into chapters is a book, and goes into one
        // of its own. Only a single chapter joins whatever is already open —
        // otherwise importing a sequel poured it into its predecessor, and
        // said nothing about having done so.
        const wholeBook = mode === 'book' || !book || (plan.chapter_count || 1) > 1;
        if (!await confirmImport(file, plan, wholeBook ? null : book, mode)) {
          setImportStatus(t('Import cancelled; nothing was changed.'));
          return null;
        }
        setImportStatus(t('Importing {file}…', { file: file.name }));
        const result = await send({
          book: wholeBook ? null : book.id,
          create_book: wholeBook,
          after: wholeBook ? null : (view.chapter?.chapter || null),
        });
        if (!result.ok) throw new Error(result.body?.error || t('Writing import failed.'));
        applyManuscript(result.body.manuscript);
        if (result.body.book && result.body.book !== view.bookId) {
          hub.dropSplit?.();
          view.bookId = result.body.book;
        }
        structureChanged();
        const imported = Array.isArray(result.body.chapters) ? result.body.chapters : [];
        const first = imported[0];
        if (!first) throw new Error(t('The import finished without creating a chapter.'));
        setImportStatus(imported.length === 1
          ? t('Imported {title}; the original file is preserved.', { title: first.title })
          : t('Imported {count} chapters; the original file is preserved.', { count: imported.length }));
        render();
        if (first?.file) await openChapter(result.body.book || book?.id, first.file);
        announceInteraction('completed',
          imported.length === 1 ? 'Chapter imported' : `${imported.length} chapters imported`,
          `${file.name} is now editable in this manuscript; CartoVox kept the original in the world.`);
        return first;
      } catch (error) {
        setImportStatus(error?.message || t('Writing import failed.'), true);
        announceInteraction('failed', t('Writing not imported'),
          error?.message || t('The selected file could not be added to this book.'));
        return null;
      } finally {
        if (input) { input.value = ''; delete input.dataset.importMode; }
        const folder = el(ids.importFolder);
        if (folder) folder.value = '';
        for (const button of buttons) {
          if (button) button.disabled = !view.worldId;
        }
      }
    }

    async function renameChapter() {
      if (!view.chapter) return null;
      const title = await requestTextInput({
        title: t('Rename chapter'), initial: view.chapter.title, confirmLabel: t('Rename'),
        description: t('Title'),
      });
      if (!title || title === view.chapter.title) return null;
      if (!await flush()) return null;
      const result = await runCommand({
        action: 'rename_chapter', book: view.bookId, chapter: view.chapter.chapter, title,
      });
      if (!result) return null;
      structureChanged();
      const renamed = result.book.chapters.find(row => row.title === title)
        || result.book.chapters.find(row => row.file.toLowerCase() === title.trim().toLowerCase());
      if (renamed) {
        clearDraft(view.worldId, view.bookId, view.chapter.chapter);
        view.chapter.chapter = renamed.file;
        view.chapter.title = renamed.title;
        rememberSelection();
        writeDraft();
      }
      render();
      return renamed || null;
    }

    async function deleteChapter() {
      if (!view.chapter) return null;
      const confirmed = await requestConfirmation({
        eyebrow: t('Move to trash'),
        title: t('Move “{title}” to the manuscript trash?', { title: view.chapter.title }),
        description: t('Manage › Trash brings it back.'),
        confirmLabel: t('Move to trash'),
      });
      if (!confirmed) return null;
      if (!await flush()) return null;
      const chapterId = view.chapter.chapter;
      const result = await runCommand({
        action: 'delete_chapter', book: view.bookId, chapter: chapterId,
      });
      if (!result) return null;
      structureChanged();
      clearDraft(view.worldId, view.bookId, chapterId);
      // Trashing the chapter beside closes its pane; the one being written
      // stays. Trashing the main chapter opens the next one that is not
      // already open beside — or, when only that one is left, brings it over.
      if (hub.isSplit?.() && ctx.activePane?.() === ctx.panes?.beside) {
        hub.dropSplit();
        render();
        return result;
      }
      closeChapter();
      render();
      const beside = hub.otherChapterFile ? hub.otherChapterFile() : null;
      const next = currentBook()?.chapters?.find(row => row.file !== beside);
      if (next) await openChapter(view.bookId, next.file);
      else if (beside) { hub.dropSplit?.(); await openChapter(view.bookId, beside); }
      landFocus();
      return result;
    }

    async function moveChapter(direction, file = view.chapter?.chapter) {
      const book = currentBook();
      if (!book || !file) return null;
      const order = book.chapters.map(row => row.file);
      const index = order.indexOf(file);
      const target = index + direction;
      if (index < 0 || target < 0 || target >= order.length) return null;
      if (!await flush()) return null;
      [order[index], order[target]] = [order[target], order[index]];
      const result = await runCommand({ action: 'reorder', book: book.id, order });
      render();
      return result;
    }

    /* A chapter dragged in the binder lands just before or after the row it
       is dropped on. The open chapter's words are saved first, as for the
       Move up/down buttons, so a pending conflict stops the move. */
    async function moveChapterTo(file, target, place = 'before') {
      const book = currentBook();
      if (!book) return null;
      const order = Text.moveInOrder(book.chapters.map(row => row.file), file, target, place);
      if (!order) return null;
      if (!await flush()) return null;
      const result = await runCommand({ action: 'reorder', book: book.id, order });
      render();
      if (result) announceInteraction?.('completed', t('Chapter moved'), t('{title} is now chapter {number}.', { title: book.chapters.find(row => row.file === file)?.title || file, number: order.indexOf(file) + 1 }));
      return result;
    }

    /* ---- dragging chapters ---------------------------------------------- */

    /* Its own type, never text/plain: a chapter dropped on the page must not
       paste its file name into the prose. */
    const CHAPTER_DRAG_TYPE = 'application/x-cartovox-chapter';
    let draggedChapter = null;

    function clearChapterDrop() {
      const list = el(ids.chapterList);
      list?.querySelectorAll?.('[data-chapter-drop]').forEach(row => { delete row.dataset.chapterDrop; });
      list?.querySelectorAll?.('.is-dragging').forEach(row => row.classList.remove('is-dragging'));
    }

    function chapterDropAt(event) {
      const row = event?.target?.closest?.('[data-chapter-row]');
      if (!row || !draggedChapter) return null;
      const box = row.getBoundingClientRect?.();
      const place = box && event.clientY > box.top + box.height / 2 ? 'after' : 'before';
      return { row, target: row.dataset.chapterRow, place };
    }

    function onChapterDragStart(event) {
      const button = event?.target?.closest?.('[data-chapter]');
      if (!button || !event.dataTransfer) return;
      draggedChapter = button.dataset.chapter;
      event.dataTransfer.effectAllowed = 'move';
      event.dataTransfer.setData(CHAPTER_DRAG_TYPE, draggedChapter);
      button.closest?.('[data-chapter-row]')?.classList.add('is-dragging');
    }

    function onChapterDragOver(event) {
      const drop = chapterDropAt(event);
      if (!drop) return;
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
      if (drop.row.dataset.chapterDrop === drop.place) return;
      el(ids.chapterList)?.querySelectorAll?.('[data-chapter-drop]').forEach(row => {
        if (row !== drop.row) delete row.dataset.chapterDrop;
      });
      drop.row.dataset.chapterDrop = drop.target === draggedChapter ? 'self' : drop.place;
    }

    async function onChapterDrop(event) {
      const drop = chapterDropAt(event);
      const file = draggedChapter;
      clearChapterDrop();
      draggedChapter = null;
      if (!drop || !file) return null;
      event.preventDefault();
      return moveChapterTo(file, drop.target, drop.place);
    }

    function onChapterDragEnd() {
      clearChapterDrop();
      draggedChapter = null;
    }

    /* Alt+Up / Alt+Down moves the focused chapter: the same reorder without
       a mouse. Focus follows the chapter to its new place. */
    async function onChapterKey(event) {
      if (!event?.altKey || (event.key !== 'ArrowUp' && event.key !== 'ArrowDown')) return null;
      const button = event.target?.closest?.('[data-chapter]');
      if (!button) return null;
      event.preventDefault();
      const file = button.dataset.chapter;
      const result = await moveChapter(event.key === 'ArrowUp' ? -1 : 1, file);
      if (result) {
        [...(el(ids.chapterList)?.querySelectorAll?.('[data-chapter]') || [])]
          .find(row => row.dataset.chapter === file)?.focus?.();
      }
      return result;
    }

    async function duplicateChapter() {
      if (!view.chapter) return null;
      const title = await requestTextInput({
        title: t('Duplicate chapter'), initial: t('{title} copy', { title: view.chapter.title }),
        description: t('Title'),
        confirmLabel: t('Duplicate'),
      });
      if (!title) return null;
      if (!await flush()) return null;
      const result = await runCommand({
        action: 'duplicate_chapter', book: view.bookId,
        chapter: view.chapter.chapter, title,
      });
      if (!result) return null;
      structureChanged();
      const created = result.book.chapters.find(row => row.title === title)
        || result.book.chapters.find(row => row.file.toLowerCase() === title.trim().toLowerCase());
      render();
      if (created) await openChapter(result.book.id, created.file);
      return created || null;
    }

    async function restoreTrashItem(item) {
      if (!item) return null;
      const result = await runCommand({ action: 'restore_trash', item });
      if (!result) return null;
      structureChanged();
      const restored = result.restored || {};
      if (restored.kind === 'book') {
        hub.dropSplit?.();
        closeChapter();
        view.bookId = restored.book;
        const first = currentBook()?.chapters?.[0];
        render();
        if (first) await openChapter(restored.book, first.file);
      } else if (restored.kind === 'chapter') {
        if (restored.book !== view.bookId) hub.dropSplit?.();
        view.bookId = restored.book;
        render();
        await openChapter(restored.book, restored.chapter);
      }
      announceInteraction('completed', t('Writing restored'),
        restored.kind === 'book' ? t('The book is back in the manuscript.') : t('The chapter is back in its book.'));
      landFocus();
      return restored;
    }

    /* The one manuscript operation that cannot be undone, so it says what it
       is about to destroy and counts it. `item` empties a single row; no
       item empties the bin. */
    async function purgeTrash(item = null) {
      const rows = view.manuscript?.trash || [];
      const row = item ? rows.find(entry => entry.id === item) : null;
      if (item && !row) return null;
      if (!item && !rows.length) return null;
      const confirmed = await requestConfirmation({
        eyebrow: t('Delete for good'),
        title: item
          ? t('Delete “{title}” for good?', { title: row.title })
          : rows.length === 1 ? t('Delete 1 trashed item for good?')
            : t('Delete {count} trashed items for good?', { count: rows.length }),
        description: item
          ? t('It cannot be restored.')
          : t('Every book and chapter in the trash, with its history. It cannot be restored.'),
        confirmLabel: item ? t('Delete for good') : t('Empty trash'),
      });
      if (!confirmed) return null;
      const result = await runCommand(
        item ? { action: 'purge_trash', item } : { action: 'purge_trash' });
      if (!result) return null;
      structureChanged();
      render();
      const emptied = Number(result.emptied) || 0;
      announceInteraction('completed', t('Trash emptied'),
        item
          ? t('“{title}” is gone from the world folder.', { title: row.title })
          : emptied === 1 ? t('1 item removed from the world folder.')
            : t('{count} items removed from the world folder.', { count: emptied }));
      return result;
    }

    async function restoreHistory(stamp) {
      if (!view.chapter || !stamp) return null;
      let result;
      try {
        result = await api(manuscriptUrl(view.worldId, '/history', {
          book: view.bookId, chapter: view.chapter.chapter, stamp,
        }));
      } catch (error) {
        result = { ok: false, status: 0, body: { error: error.message } };
      }
      if (!result.ok) {
        announceInteraction('failed', t('History copy not available'),
          result.body?.error || t('The copy could not be read.'));
        return null;
      }
      const confirmed = await requestConfirmation({
        eyebrow: t('Restore history'),
        title: t('Replace the editor text with this earlier copy?'),
        description: t('The earlier copy has {earlier}; the editor holds {current}. The current text is kept in history when the restore saves.',
          { earlier: formatWords(result.body.words), current: formatWords(wordCount(view.text)) }),
        confirmLabel: t('Restore copy'),
      });
      if (!confirmed) return null;
      view.text = result.body.markdown || '';
      setStatus('unsaved');
      render();
      writeDraft();
      return save({ reason: 'restore' });
    }

    async function exportBook(format) {
      const worldId = view.worldId;
      const book = currentBook();
      if (!book || !format) return null;
      if (format.startsWith('omnibus-')) {
        const books = view.manuscript?.books || [];
        const order = await requestTextInput({
          title: t('Omnibus books and order'), initial: books.map((_, index) => index + 1).join(', '),
          description: books.map((row, index) => `${index + 1}: ${row.title}`).join(' · ') +
            '. ' + t('Enter book numbers separated by commas, in export order. Typography uses the first selected book; original styles remain in metadata. Markdown images keep world-relative links.'),
          confirmLabel: t('Choose books'),
        });
        if (!order) return null;
        const numbers = order.split(',').map(value => Number(value.trim()));
        if (numbers.some(number => !Number.isInteger(number) || number < 1 || number > books.length) ||
            new Set(numbers).size !== numbers.length) {
          announceInteraction('failed', t('Invalid book selection'), t('Use distinct book numbers separated by commas.'));
          return null;
        }
        const title = await requestTextInput({ title: t('Omnibus title'), initial: t('Omnibus'), confirmLabel: t('Export') });
        if (!title || !await flush() || view.worldId !== worldId) return null;
        const url = manuscriptUrl(worldId, '/export', {
          books: JSON.stringify(numbers.map(number => books[number - 1].id)), format: format.slice(8), title,
          lang: uiLanguage(),
        });
        openExternal(url, '_blank');
        return url;
      }
      // The appendix is the latest saved report; without one the download
      // would be an error page, so say what to do instead.
      if (format === 'docx-insights' && !book.insights_report) {
        announceInteraction?.('unavailable', t('No Insights report saved yet'),
          t('Save a Book report in Insights first.'));
        return null;
      }
      if (format.startsWith('preset:')) return exportWithPreset(format.slice(7));
      if (!await flush() || view.worldId !== worldId || currentBook()?.id !== book.id) return null;
      if ((format === 'epub' || format === 'kindle') && !await ebookChecked(worldId, { book: book.id, format })) return null;
      const url = manuscriptUrl(worldId, '/export', { book: book.id, format, lang: uiLanguage() });
      // Fetched like every other export, so the wait shows a held notice
      // and ends with "Saved …" rather than a silent navigation.
      openExternal(url, '_blank');
      return url;
    }

    /* An export preset (world/manuscript/presets.py): a Word, EPUB, web
       page or Markdown file set by the preset, or Print / PDF from Read
       with the preset's style for that print. The book's style is kept. */
    async function exportWithPreset(id) {
      const worldId = view.worldId;
      const book = currentBook();
      const preset = (book?.export_presets || []).find(row => row.id === id);
      if (!book || !preset || !await flush() || view.worldId !== worldId) return null;
      if (preset.format === 'pdf') return hub.printWithStyle?.(preset.style);
      if ((preset.format === 'epub' || preset.format === 'kindle')
          && !await ebookChecked(worldId, { book: book.id, preset: preset.id })) return null;
      const url = manuscriptUrl(worldId, '/export', { book: book.id, preset: preset.id, lang: uiLanguage() });
      openExternal(url, '_blank');
      return url;
    }

    /* An e-book is built and checked (world/manuscript/ebook_check.py)
       before it downloads: a clean one goes straight on with a note of
       what was checked, and one with problems lists them and asks. */
    async function ebookChecked(worldId, query) {
      let result;
      try {
        result = await api(manuscriptUrl(worldId, '/ebook-check', { ...query, lang: uiLanguage() }));
      } catch (error) {
        result = { ok: false, body: { error: error.message } };
      }
      if (!result.ok) {
        announceInteraction('failed', t('E-book not checked'), result.body?.error || t('The e-book could not be built.'));
        return false;
      }
      const report = result.body || {};
      const problems = report.problems || [];
      if (!problems.length) {
        announceInteraction('completed', t('E-book checked'), `${t('No problems found.')} ${report.epubcheck_note || ''}`.trim());
        return true;
      }
      const counts = t('{errors} errors, {warnings} warnings', { errors: report.errors || 0, warnings: report.warnings || 0 });
      const listed = problems.slice(0, 12).map(row => `${row.level === 'error' ? t('Error') : t('Warning')}: ${row.message}`);
      if (problems.length > listed.length) listed.push(t('and {count} more', { count: problems.length - listed.length }));
      return Boolean(await requestConfirmation({
        eyebrow: t('E-book check'),
        title: t('The e-book has problems: {counts}', { counts }),
        description: `${listed.join('\n')}\n\n${report.epubcheck_note || ''}`.trim(),
        confirmLabel: t('Download anyway'),
        wide: true,
      }));
    }

    const PRESET_FORMAT_LABELS = Object.freeze({
      docx: 'Word', pdf: 'Print / PDF', epub: 'EPUB', kindle: 'Kindle', html: 'Web page', markdown: 'Markdown',
    });

    /* Style › Export presets: the author's own presets, each deletable. */
    function renderPresetList(rows, say) {
      const list = el('manuscript-preset-list');
      if (!list) return;
      setHtml(list, rows.filter(row => !row.built_in).map(row => `<li><span>${escapeHtml(row.name)} (${escapeHtml(say(PRESET_FORMAT_LABELS[row.format] || row.format))})</span>
        <button type="button" class="btn btn-ghost btn-sm" data-preset-delete="${escapeHtml(row.id)}" aria-label="${escapeHtml(say('Delete preset'))}">×</button></li>`).join(''));
    }

    async function savePreset() {
      const book = currentBook();
      const name = String(el('manuscript-preset-name')?.value || '').trim();
      const format = el('manuscript-preset-format')?.value || 'docx';
      if (!book) return null;
      if (!name) { announceInteraction?.('unavailable', t('Preset not kept'), t('Name the preset first.')); return null; }
      const result = await runCommand({ action: 'save_export_preset', book: book.id, name, format });
      if (result) {
        const input = el('manuscript-preset-name');
        if (input) input.value = '';
        announceInteraction?.('completed', t('Preset kept'), t('{name} is in Export › Presets.', { name }));
        render();
      }
      return result;
    }

    async function deletePreset(id) {
      const book = currentBook();
      if (!book || !id) return null;
      const result = await runCommand({ action: 'delete_export_preset', book: book.id, preset: id });
      if (result) render();
      return result;
    }

    /* The Export menu's presets, after the plain formats. */
    function renderExportPresets() {
      const select = el(ids.export);
      if (!select?.querySelector) return;
      const rows = currentBook()?.export_presets || [];
      const say = key => globalThis.AtlasInterfaceLanguage?.t?.(key) ?? key;
      let group = select.querySelector('optgroup[data-export-presets]');
      if (!rows.length) { group?.remove?.(); return; }
      if (!group) {
        group = deps.document?.createElement?.('optgroup');
        if (!group) return;
        group.dataset.exportPresets = '';
        select.appendChild(group);
      }
      renderPresetList(rows, say);
      group.label = say('Presets');
      // The format is told once: "Kindle", not "Kindle (Kindle)".
      const labelled = row => {
        const name = row.built_in ? say(row.name) : row.name;
        const format = say(PRESET_FORMAT_LABELS[row.format] || row.format);
        return name.toLowerCase().includes(format.toLowerCase()) ? name : `${name} (${format})`;
      };
      setHtml(group, rows.map(row => `<option value="preset:${escapeHtml(row.id)}">${escapeHtml(labelled(row))}</option>`).join(''));
    }

    // ------------------------------------------------------------------
    // Rendering
    // ------------------------------------------------------------------

    function renderBooks() {
      const select = el(ids.bookSelect);
      const books = view.manuscript?.books || [];
      if (select) {
        // An empty list read as a broken control; it says why it is empty.
        setHtml(select, books.length ? books.map(row =>
          `<option value="${escapeHtml(row.id)}"${row.id === view.bookId ? ' selected' : ''}>${escapeHtml(row.title)}</option>`).join('')
          : `<option value="">${escapeHtml(t('No books yet'))}</option>`);
        select.disabled = books.length === 0;
      }
      const book = currentBook();
      const bookWords = el(ids.bookWords);
      if (bookWords) {
        // The book's own target (Plan → Book target) wins over the sum of
        // its chapters' targets.
        const target = Number(book?.goals?.book_words || book?.target_words || 0);
        bookWords.textContent = book
          ? (target ? t('{words} of {target}', { words: formatWords(book.words), target: deviceNumber(target) }) : formatWords(book.words))
          : '';
      }
      renderExportPresets();
      for (const id of [ids.renameBook, ids.deleteBook, ids.newChapter, ids.export]) {
        const control = el(id);
        if (control) control.disabled = !book;
      }
      const newBook_ = el(ids.newBook);
      if (newBook_) newBook_.disabled = !view.worldId;
      for (const id of [ids.importWriting, ids.importBook, ids.importScrivener]) {
        const control = el(id);
        if (control) control.disabled = !view.worldId;
      }
    }

    function renderChapters() {
      const list = el(ids.chapterList);
      if (!list) return;
      const book = currentBook();
      const rows = book?.chapters || [];
      if (!book) {
        setHtml(list, '');
        return;
      }
      if (!rows.length) {
        renderChapterFilter(0);
        setHtml(list, '<li class="manuscript-chapter-empty" data-i18n="No chapters yet. Add the first one.">No chapters yet. Add the first one.</li>');
        return;
      }
      // The active row is the pane being written in; the chapter open in
      // the other pane is marked too, and offers no second copy of itself.
      const beside = hub.otherChapterFile ? hub.otherChapterFile() : null;
      const parts = bookParts(rows, t);
      // Suggestions to review and open comments, on screen for an open
      // chapter, else saved.
      const pending = row => hub.liveSuggestionCount?.(row.file) ?? Number(row.suggestions || 0);
      const commented = row => hub.liveCommentCount?.(row.file) ?? openComments(row.annotations);
      const reviewing = rows.filter(row => pending(row) > 0).length;
      const discussing = rows.filter(row => commented(row) > 0).length;
      renderChapterFilter(reviewing, discussing);
      const filtering = Boolean(view.chapterFilter);
      const kept = view.chapterFilter === 'comments' ? commented : pending;
      const html = rows.map((row, index) => {
        const active = view.chapter && view.chapter.chapter === row.file;
        // A filter keeps the chapters with suggestions (or open comments),
        // and the one open.
        if (filtering && !active && !(kept(row) > 0)) return '';
        // A chapter that opens a Part has the Part's divider above it.
        const divider = parts[index] && !filtering
          ? `<li class="manuscript-part-divider" role="presentation">${escapeHtml(partLine(parts[index]))}</li>` : '';
        const suggestions = pending(row);
        const comments = commented(row);
        const inOther = beside === row.file;
        const live = hub.liveWordCount ? hub.liveWordCount(row.file) : null;
        const words = live ?? row.words;
        const target = Number(row.target_words || 0);
        const progress = target ? Math.min(100, Math.round(words / target * 100)) : 0;
        const labels = (row.labels || []).slice(0, 3);
        return `${divider}<li data-chapter-row="${escapeHtml(row.file)}" data-colour="${escapeHtml(hub.colourOf?.(row.colour) || '')}"><button type="button" class="manuscript-chapter${active ? ' active' : ''}${inOther ? ' beside' : ''}"
            data-chapter="${escapeHtml(row.file)}" aria-current="${active ? 'true' : 'false'}" draggable="true"
            title="${escapeHtml(inOther ? t('Open beside the chapter you are writing; click to write in it') : t('Drag to reorder, or Alt+Up / Alt+Down'))}">
          <span class="manuscript-chapter-index">${index + 1}</span>
          <span class="manuscript-chapter-title">${escapeHtml(row.title)}</span>
          <span class="manuscript-chapter-meta" data-status="${escapeHtml(row.status)}">${escapeHtml(t(STATUS_LABELS[row.status] || row.status || ''))} · ${formatWords(words)}${inOther ? ` · ${escapeHtml(t('beside'))}` : ''}</span>
          ${(hub.chapterPlaceholders?.(row) || []).length ? `<span class="ms-placeholder-badge" title="Unfinished details in this chapter" data-i18n-attrs="title">${escapeHtml(t('{count} to revisit', { count: hub.chapterPlaceholders(row).length }))}</span>` : ''}
          ${suggestions ? `<span class="ms-suggest-badge">${escapeHtml(suggestions === 1 ? t('1 suggestion') : t('{count} suggestions', { count: suggestions }))}</span>` : ''}
          ${comments ? `<span class="ms-comment-badge">${escapeHtml(comments === 1 ? t('1 comment') : t('{count} comments', { count: comments }))}</span>` : ''}
          ${labels.length ? `<span class="manuscript-labels">${labels.map(label => `<span class="manuscript-label">${escapeHtml(label)}</span>`).join('')}</span>` : ''}
          ${target ? `<span class="manuscript-progress" aria-label="${escapeHtml(t('{progress}% of target', { progress }))}"><span style="width:${progress}%"></span></span>` : ''}
        </button>${hub.chapterScenesHtml ? hub.chapterScenesHtml(row, Boolean(active)) : ''}${
          !active && !inOther && view.chapter ? `<button type="button" class="btn btn-ghost btn-sm manuscript-chapter-beside" data-chapter-beside="${escapeHtml(row.file)}" aria-label="Open beside" title="Open beside the chapter you are writing" data-i18n-attrs="aria-label title"><svg class="icon" aria-hidden="true"><use href="#i-split"/></svg><span class="manuscript-chapter-beside-label" data-i18n="Open beside">Open beside</span></button>` : ''}</li>`;
      }).join('');
      const empty = view.chapterFilter === 'comments' ? 'No chapter has open comments.' : 'No chapter has suggestions to review.';
      setHtml(list, html || `<li class="manuscript-chapter-empty">${escapeHtml(t(empty))}</li>`);
    }

    /* The Suggestions and Comments filters each show while any chapter has
       suggestions to review (or open comments), or while it is on. */
    function renderChapterFilter(reviewing, discussing = 0) {
      const counts = { suggestions: reviewing, comments: discussing };
      if (view.chapterFilter && !counts[view.chapterFilter] && !view.chapter) view.chapterFilter = '';
      const filters = [['suggestions', ids.filterSuggestions, ids.filterSuggestionsCount],
        ['comments', ids.filterComments, ids.filterCommentsCount]];
      for (const [name, buttonId, countId] of filters) {
        const on = view.chapterFilter === name;
        const button = el(buttonId);
        button?.classList?.toggle?.('hidden', !counts[name] && !on);
        button?.setAttribute?.('aria-pressed', on ? 'true' : 'false');
        button?.classList?.toggle?.('active', on);
        const count = el(countId);
        if (count) count.textContent = counts[name] ? `(${counts[name]})` : '';
      }
      el(ids.chapterFilter)?.classList?.toggle?.('hidden', !reviewing && !discussing && !view.chapterFilter);
    }

    function renderTrash() {
      const rows = view.manuscript?.trash || [];
      const count = el(ids.trashCount);
      if (count) count.textContent = rows.length ? `(${rows.length})` : '';
      const list = el(ids.trashList);
      if (!list) return;
      setHtml(list, rows.length ? rows.map(row => {
        const detail = row.kind === 'book'
          ? `${row.chapters === 1 ? t('1 chapter') : t('{count} chapters', { count: row.chapters || 0 })} · ${formatWords(row.words)}`
          : `${row.book_title || row.book || t('Unknown book')} · ${formatWords(row.words)}`;
        return `<li class="manuscript-trash-item"><strong>${escapeHtml(row.title)}</strong><span>${escapeHtml(detail)}</span><div class="manuscript-trash-item-actions"><button type="button" class="btn btn-ghost btn-sm" data-restore-trash="${escapeHtml(row.id)}"${row.can_restore ? '' : ' disabled'} data-i18n="Restore">Restore</button><button type="button" class="btn btn-ghost btn-sm danger" data-purge-trash="${escapeHtml(row.id)}" title="Delete this for good" data-i18n="Delete" data-i18n-attrs="title">Delete</button></div></li>`;
      }).join('') : '<li class="manuscript-trash-empty" data-i18n="Trash is empty.">Trash is empty.</li>');
      const empty = el(ids.trashEmpty);
      if (empty) empty.disabled = !rows.length;
    }

    function bind() {
      listen(el(ids.bookSelect), 'change', event => { selectBook(event?.target?.value); });
      listen(el(ids.newBook), 'click', () => { newBook(); });
      // One file input serves both doors; it carries which one opened it.
      const chooseFile = mode => {
        const input = el(ids.importFile);
        if (!input) return;
        input.dataset.importMode = mode;
        input.click?.();
      };
      listen(el(ids.importWriting), 'click', () => { chooseFile('chapter'); });
      listen(el(ids.importBook), 'click', () => { chooseFile('book'); });
      listen(el(ids.importFile), 'change', event => {
        const file = event?.target?.files?.[0];
        if (!file) return;
        // A zipped .scriv (what macOS uploads when the package is picked) is
        // a whole book whichever door opened the dialog.
        const project = /\.zip$/i.test(file.name);
        importChapter(file, project ? 'book' : (event.target.dataset.importMode || 'chapter'));
      });
      listen(el(ids.importScrivener), 'click', () => { el(ids.importFolder)?.click?.(); });
      listen(el(ids.importFolder), 'change', event => {
        const files = event?.target?.files;
        if (!files?.length) return;
        const project = scrivenerProject(files);
        if (!project) {
          setImportStatus(t('That folder is not a Scrivener project. Choose the .scriv folder itself.'), true);
          event.target.value = '';
          return;
        }
        importChapter(project, 'book');
      });
      listen(el(ids.renameBook), 'click', () => { renameBook(); });
      listen(el(ids.deleteBook), 'click', () => { deleteBook(); });
      listen(el(ids.newChapter), 'click', () => { newChapter(); });
      listen(el(ids.filterSuggestions), 'click', () => {
        view.chapterFilter = view.chapterFilter === 'suggestions' ? '' : 'suggestions';
        renderChapters();
      });
      listen(el(ids.filterComments), 'click', () => {
        view.chapterFilter = view.chapterFilter === 'comments' ? '' : 'comments';
        renderChapters();
      });
      listen(el(ids.renameChapter), 'click', () => { renameChapter(); });
      listen(el(ids.duplicateChapter), 'click', () => { duplicateChapter(); });
      listen(el(ids.deleteChapter), 'click', () => { deleteChapter(); });
      listen(el(ids.moveUp), 'click', () => { moveChapter(-1); });
      listen(el(ids.moveDown), 'click', () => { moveChapter(1); });
      listen(el(ids.chapterList), 'click', async event => {
        const beside = event?.target?.closest?.('[data-chapter-beside]');
        if (beside && view.bookId) {
          const opened = await hub.openChapterBeside?.(view.bookId, beside.dataset.chapterBeside);
          if (opened) hub.makeRoomForBeside?.();
          return;
        }
        const scene = event?.target?.closest?.('[data-scene-jump]');
        if (scene && view.bookId) {
          const file = scene.dataset.sceneChapter;
          if (file && view.chapter?.chapter !== file && !await openChapter(view.bookId, file)) return;
          hub.jumpToScene?.(Number(scene.dataset.sceneJump));
          return;
        }
        const button = event?.target?.closest?.('[data-chapter]');
        if (!button || !view.bookId) return;
        openChapter(view.bookId, button.dataset.chapter);
      });
      listen(el(ids.chapterList), 'dragstart', onChapterDragStart);
      listen(el(ids.chapterList), 'dragover', onChapterDragOver);
      listen(el(ids.chapterList), 'drop', onChapterDrop);
      listen(el(ids.chapterList), 'dragend', onChapterDragEnd);
      listen(el(ids.chapterList), 'keydown', onChapterKey);
      listen(el(ids.history), 'change', event => {
        const stamp = event?.target?.value;
        if (event?.target) event.target.value = '';
        if (stamp) restoreHistory(stamp);
      });
      listen(el('manuscript-preset-save'), 'click', () => { savePreset(); });
      listen(el('manuscript-preset-list'), 'click', event => {
        const remove = event?.target?.closest?.('[data-preset-delete]');
        if (remove) deletePreset(remove.dataset.presetDelete);
      });
      listen(el(ids.export), 'change', event => {
        const format = event?.target?.value;
        if (event?.target) event.target.value = '';
        if (format) exportBook(format);
      });
      listen(el(ids.trashList), 'click', event => {
        const restore = event?.target?.closest?.('[data-restore-trash]');
        if (restore && !restore.disabled) { restoreTrashItem(restore.dataset.restoreTrash); return; }
        const purge = event?.target?.closest?.('[data-purge-trash]');
        if (purge && !purge.disabled) purgeTrash(purge.dataset.purgeTrash);
      });
      listen(el(ids.trashEmpty), 'click', () => { purgeTrash(); });
    }

    const binder = {
      newBook, renameBook, deleteBook, selectBook, landFocus,
      newChapter, importChapter, renameChapter, deleteChapter, moveChapter, moveChapterTo, exportWithPreset,
      duplicateChapter, restoreTrashItem, purgeTrash, restoreHistory, exportBook,
      renderBooks, renderChapters, renderTrash,
      bindBinder: bind,
    };
    Object.assign(hub, binder);
    return binder;
  }

  return Object.freeze({ create });
}));
