/* Manuscript split: a second chapter open beside the one being written.

   Two panes, each a whole editor with its own chapter, browser draft, idle
   save and conflict answer. The pane with focus is the active pane, and the
   active pane is what `view`, the tools, the status line and the chapter
   list describe; its head is marked so the author can see which one that
   is. The same chapter is never open twice: asking for a chapter the other
   pane holds goes to that pane instead. The split is remembered per world
   and comes back on reload; it closes with the book. */
(function attachAtlasManuscriptSplit(root, factory) {
  const text = typeof module === 'object' && module.exports ? require('./manuscript-text.js') : root.AtlasManuscriptText;
  const api = factory(text);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptSplit = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptSplitModule(Text) {
  'use strict';

  const { wordCount, formatWords, saveStatusLabel } = Text;
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function create(ctx) {
    const { view, panes, ids, hub, deps, el, listen, setHtml } = ctx;
    const { escapeHtml, announceInteraction } = deps;

    const render = (...args) => hub.render(...args);
    const currentBook = (...args) => hub.currentBook(...args);
    const openChapter = (...args) => hub.openChapter(...args);

    const activePane = () => ctx.activePane();
    const otherPane = () => ctx.otherPane();

    function paneHolding(bookId, chapterId) {
      if (bookId !== view.bookId) return null;
      return Object.values(panes).find(pane => pane.slot.chapter?.chapter === chapterId) || null;
    }

    function isSplit() {
      return Boolean(panes.beside.slot.chapter);
    }

    /* The chapter file open in the pane the author is not writing in. */
    function otherChapterFile() {
      return otherPane().slot.chapter?.chapter || null;
    }

    /* The words on screen for a chapter open in either pane, or null when
       the binder should show the saved count. */
    function liveWordCount(chapterId) {
      const pane = paneHolding(view.bookId, chapterId);
      if (!pane || pane.slot.saving) return null;
      return wordCount(pane.slot.text);
    }

    /* The suggestions on screen for a chapter open in either pane, or null
       when the binder should show the saved count. */
    function liveSuggestionCount(chapterId) {
      const pane = paneHolding(view.bookId, chapterId);
      const Suggest = globalThis.AtlasManuscriptSuggest;
      if (!pane || pane.slot.saving || !Suggest) return null;
      return Suggest.count(pane.slot.text);
    }

    // ------------------------------------------------------------------
    // Which pane is active
    // ------------------------------------------------------------------

    /* The bookkeeping of a change of active pane, once nothing is pending
       for the pane being left: the `[[` menu, the selected scene and the
       plan revision belong to that chapter; the word tracking, insights
       and remembered selection start again from this one. */
    function setActive(pane, { remember = true } = {}) {
      if (pane === activePane()) return;
      hub.closeLinkMenu?.();
      hub.cancelSceneDetails?.();
      hub.cancelDetails?.();
      hub.settleCounts?.();
      ctx.setActivePane(pane);
      if (remember) {
        hub.rememberSelection?.();
        rememberSplit();
      }
      hub.resetTracking?.();
      hub.scheduleChapterInsights?.();
      // Each pane's lens reads its own chapter; the pane just left now
      // draws as the one beside.
      hub.refreshLenses?.();
    }

    /* Make a pane the active one. Plan and scene edits typed for the pane
       being left are saved first, because they are saved against the
       active chapter; with nothing pending this resolves at once. */
    let activation = 0;
    async function activatePane(pane, { focus = false } = {}) {
      if (typeof pane === 'string') pane = panes[pane];
      if (!pane || !pane.slot.chapter) return false;
      // The pane asked for last wins: a click back into the other pane while
      // this one's pending edits were saving must not be undone when the
      // save resolves.
      const ticket = ++activation;
      if (pane !== activePane()) {
        await hub.flushChapterDetails?.();
        if (hub.flushSceneDetails) await hub.flushSceneDetails();
        if (ticket !== activation || !pane.slot.chapter) return false;
        setActive(pane);
        render();
      }
      if (focus) pane.surface?.focus?.();
      return true;
    }

    // ------------------------------------------------------------------
    // Opening and closing the second pane
    // ------------------------------------------------------------------

    /* Open a chapter beside the one being written: into the pane the author
       is not in, without moving the caret. A chapter already open in either
       pane is that pane. */
    async function openChapterBeside(bookId, chapterId) {
      if (!view.worldId || !bookId || !chapterId) return null;
      const holder = paneHolding(bookId, chapterId);
      if (holder) {
        await activatePane(holder, { focus: true });
        return holder.slot.chapter;
      }
      if (bookId !== view.bookId || !activePane().slot.chapter) return openChapter(bookId, chapterId);
      hub.closeResearch?.();
      const target = otherPane();
      const slot = target.slot;
      if (slot.chapter && !await hub.flushSlot(slot)) return null;
      const result = await hub.fetchChapter(bookId, chapterId);
      if (view.bookId !== bookId || target !== otherPane()) return null;
      if (!result.ok) {
        announceInteraction('failed', t('Chapter not opened beside'),
          result.body?.error || t('The chapter could not be opened.'));
        return null;
      }
      hub.closeChapter(slot);
      hub.installChapter(slot, result.body);
      await hub.restoreDraft(slot, bookId, chapterId);
      if (slot.text === slot.savedText) hub.setStatus('saved', '', slot);
      rememberSplit();
      render();
      hub.scrollEditorToTop?.(target);
      return slot.chapter;
    }

    /* Drop the second pane without asking: its chapter has already been
       saved, or the book it belonged to is gone. The left pane becomes the
       active one if it was not. A world being left keeps its record, so the
       split is there again when the author comes back; anything else
       forgets it. */
    function dropSplit({ forget = true } = {}) {
      const beside = panes.beside;
      if (!beside.slot.chapter) return;
      if (activePane() === beside) setActive(panes.main, { remember: false });
      hub.closeChapter(beside.slot);
      if (forget) hub.rememberBeside(null);
      renderPaneHeads();
    }

    /* Close the chapter beside: saved first, and kept open when it cannot be. */
    async function closeBeside() {
      if (!isSplit()) return true;
      if (!await hub.flushSlot(panes.beside.slot)) {
        announceInteraction('failed', t('Chapter beside not closed'),
          t('Its text has not saved yet. Resolve the notice in that pane, then close it.'));
        return false;
      }
      dropSplit();
      render();
      panes.main.surface?.focus?.();
      return true;
    }

    /* A reload brings back the chapter that was open beside, if it is still
       in this book and is not the one the main pane opened, on the side it
       was on. The main pane opens the chapter last written in; when that
       was the right-hand pane's, the other chapter goes back on the left,
       this one beside it, and the right-hand pane is active again. */
    async function restoreBeside() {
      const remembered = hub.recallBeside(view.worldId);
      if (!remembered || remembered.book !== view.bookId || !view.chapter) return null;
      const written = view.chapter.chapter;
      if (remembered.chapter === written) return null;
      const book = currentBook();
      if (!book?.chapters?.some(row => row.file === remembered.chapter)) return null;
      if (remembered.active !== 'beside') return openChapterBeside(view.bookId, remembered.chapter);
      const left = await openChapter(view.bookId, remembered.chapter);
      if (!left || view.chapter?.chapter !== remembered.chapter) return null;
      const right = await openChapterBeside(view.bookId, written);
      if (right) await activatePane(panes.beside);
      return right;
    }

    /* The store keeps the record; this says which chapter it is today and
       which side the author is writing on. */
    function rememberSplit() {
      hub.rememberBeside(otherChapterFile(), { active: activePane() === panes.beside ? 'beside' : 'main' });
    }

    // ------------------------------------------------------------------
    // The pane heads
    // ------------------------------------------------------------------

    /* Each pane says which chapter it holds, how long it is and whether it
       is saved, and the active one is marked. The chapter picker offers
       every chapter but the other pane's, which is how the same chapter
       never opens twice. */
    /* ``counts: false`` (a keystroke's status) leaves the word counts and
       the chapter pickers as they are: the next full redraw brings them. */
    function renderPaneHeads(options = {}) {
      const full = options.counts !== false;
      // A research item open beside the chapter splits the desk too
      // (manuscript-research.js); the beside pane stays for a chapter.
      const split = isSplit() || Boolean(hub.researchOpen?.());
      const beside = el(panes.beside.ids.pane);
      if (beside) beside.classList?.toggle?.('hidden', !isSplit());
      const mainPane = el(panes.main.ids.pane);
      mainPane?.parentNode?.classList?.toggle?.('is-split', split);
      el(ids.main)?.classList?.toggle?.('manuscript-split', split);
      const book = currentBook();
      for (const pane of Object.values(panes)) {
        const slot = pane.slot;
        const active = pane === activePane() && Boolean(slot.chapter);
        el(pane.ids.pane)?.classList?.toggle?.('write-focused-pane', active);
        const head = el(pane.ids.head);
        if (head) {
          head.classList?.toggle?.('is-active', active);
          head.setAttribute?.('aria-current', active ? 'true' : 'false');
        }
        const pick = full ? el(pane.ids.pick) : null;
        if (pick) {
          const taken = pane === panes.main ? panes.beside.slot.chapter?.chapter : panes.main.slot.chapter?.chapter;
          const rows = (book?.chapters || []).filter(row => row.file !== taken);
          setHtml(pick, rows.map(row =>
            `<option value="${escapeHtml(row.file)}"${row.file === slot.chapter?.chapter ? ' selected' : ''}>${escapeHtml(row.title)}</option>`).join(''));
          if (slot.chapter && pick.value !== slot.chapter.chapter) pick.value = slot.chapter.chapter;
          pick.disabled = !slot.chapter;
        }
        const words = full ? el(pane.ids.words) : null;
        if (words) words.textContent = slot.chapter ? formatWords(wordCount(slot.text)) : '';
        const status = el(pane.ids.status);
        if (status) {
          status.textContent = saveStatusLabel(slot.status, slot.statusDetail, { draftKept: slot.draftKept });
          status.dataset.state = slot.status;
        }
      }
      const slot = panes.beside.slot;
      const conflict = el(panes.beside.ids.conflict);
      if (conflict) {
        conflict.classList?.toggle?.('hidden', !slot.conflict);
        const text = el(panes.beside.ids.conflictText);
        if (text && slot.conflict) {
          text.textContent = t('The saved chapter now has {saved}; this pane holds {mine}. Keep yours to overwrite the saved copy (it is kept in history), or take the saved copy and discard yours.',
            { saved: formatWords(slot.conflict.words), mine: formatWords(wordCount(slot.text)) });
        }
      }
    }

    function bind() {
      for (const pane of Object.values(panes)) {
        // Focus anywhere in a pane — its text, its picker, its notice — makes it the active one.
        listen(el(pane.ids.pane), 'focusin', () => { activatePane(pane); });
        listen(el(pane.ids.pick), 'change', event => {
          const file = event?.target?.value;
          if (!file || !view.bookId || file === pane.slot.chapter?.chapter) return;
          if (pane === activePane()) openChapter(view.bookId, file);
          else openChapterBeside(view.bookId, file);
        });
      }
      listen(el(panes.beside.ids.close), 'click', () => { closeBeside(); });
      listen(el(panes.beside.ids.keepMine), 'click', () => { hub.keepMine(panes.beside.slot); });
      listen(el(panes.beside.ids.takeTheirs), 'click', () => { hub.takeTheirs(panes.beside.slot); });
    }

    const splitApi = {
      activatePane, openChapterBeside, closeBeside, dropSplit, restoreBeside,
      isSplit, paneHolding, otherChapterFile, liveWordCount, liveSuggestionCount, rememberSplit,
      renderPaneHeads,
      bindSplit: bind,
    };
    Object.assign(hub, splitApi);
    return splitApi;
  }

  return Object.freeze({ create });
}));
