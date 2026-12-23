/* Manuscript store: what the author is looking at, and how it reaches disk.

   Owns the view state, the browser draft buffer and remembered selection,
   every request to the manuscript routes (in the order the author made
   them), chapter loading, and the save loop with its conflict answer. It
   renders nothing itself: every visible change goes through the hub so the
   controller and the panels stay the only places that touch the DOM.

   A chapter's state is a "slot": the chapter, its text, the last text the
   server acknowledged and that copy's version, the save state and any
   conflict. There are two, one per pane, and `view` reads through to the
   active one; every function here takes the slot it acts on and means the
   active pane when it is not told. */
(function attachAtlasManuscriptStore(root, factory) {
  const text = typeof module === 'object' && module.exports ? require('./manuscript-text.js') : root.AtlasManuscriptText;
  const api = factory(text);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptStore = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptStoreModule(Text) {
  'use strict';

  const { wordCount, formatWords, draftKey, SELECTION_PREFIX, BESIDE_PREFIX, ZOOM_LEVELS, SIDE_TABS, STYLE_DEFAULTS } = Text;
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // Local preferences this module writes; the app-settings ownership table
  // lists them as clearable (see tests/test_app_settings.py).
  const SIDE_KEY = 'cartovox.manuscriptSide.v1';
  const ZOOM_KEY = 'cartovox.manuscriptZoom.v1';
  const SCREEN_FONT_KEY = 'cartovox.manuscriptScreenFont.v1';

  function create(ctx) {
    const { view, hub, deps } = ctx;
    const { state, request, storage, announceInteraction, requestConfirmation, schedule, cancel, now, autosaveDelay } = deps;

    const render = (...args) => hub.render(...args);
    const renderStatus = (...args) => hub.renderStatus(...args);
    const renderFigures = (...args) => hub.renderFigures(...args);
    const renderReadState = (...args) => hub.renderReadState(...args);
    const scrollReadToChapter = (...args) => hub.scrollReadToChapter(...args);
    const closeLinkMenu = (...args) => hub.closeLinkMenu(...args);
    const flushChapterDetails = (...args) => hub.flushChapterDetails(...args);
    const cancelDetails = (...args) => hub.cancelDetails(...args);
    const detailsPending = (...args) => hub.detailsPending(...args);

    // Which chapter a call means when it does not say: the active pane's.
    const activeSlot = () => ctx.activePane().slot;
    const otherSlot = () => ctx.otherPane().slot;
    const slots = () => [activeSlot(), otherSlot()];

    let loadSequence = 0;
    let gazetteerPromise = null;
    let mutations = 0;
    let mutationQueue = Promise.resolve();

    /* Each pane saves on its own clock: its idle timer and the one save in
       flight for it. Kept beside the slot rather than on it, so a slot stays
       a plain description of a chapter. */
    const loops = typeof WeakMap === 'function' ? new WeakMap() : new Map();
    function loopFor(slot) {
      let loop = loops.get(slot);
      if (!loop) {
        loop = { autosaveTimer: null, savePromise: null };
        loops.set(slot, loop);
      }
      return loop;
    }

    // ------------------------------------------------------------------
    // Browser draft buffer
    // ------------------------------------------------------------------

    function readDraft(worldId, book, chapter) {
      if (!storage) return null;
      try {
        const raw = storage.getItem(draftKey(worldId, book, chapter));
        if (!raw) return null;
        const draft = JSON.parse(raw);
        return draft && typeof draft.text === 'string' ? draft : null;
      } catch (error) {
        return null;
      }
    }

    // Said once per session: a full or blocked browser store must not stop
    // the author writing, but they should know the crash-recovery copy of
    // unsaved text has stopped being kept while the world save still works.
    let draftCopyWarned = false;

    function writeDraft(slot = activeSlot()) {
      if (!storage || !view.worldId || !slot.chapter) return;
      const key = draftKey(view.worldId, slot.chapter.book || view.bookId, slot.chapter.chapter);
      try {
        if (slot.text === slot.savedText) {
          storage.removeItem(key);
          slot.draftKept = false;
        } else {
          storage.setItem(key, JSON.stringify({
            text: slot.text, version: slot.version, at: now(),
          }));
          slot.draftKept = true;
        }
      } catch (error) {
        slot.draftKept = false;
        if (!draftCopyWarned && slot.text !== slot.savedText) {
          draftCopyWarned = true;
          announceInteraction?.('unavailable', t('Recovery copy not kept'),
            t('This browser has no room to keep a copy of unsaved text in case CartoVox closes unexpectedly. Saving to the world still works, and the copy resumes once the browser has room again.'));
        }
      }
    }

    /* "Chapter not saved" stands until it is dismissed, so it goes when that
       chapter is saved after all: it said so beside "Saved". */
    const failures = new Map();
    function sayFailure(chapterKey, ...words) {
      withdrawFailure(chapterKey);
      failures.set(chapterKey, announceInteraction('failed', ...words));
    }
    function withdrawFailure(chapterKey) {
      failures.get(chapterKey)?.remove?.();
      failures.delete(chapterKey);
    }

    function clearDraft(worldId, book, chapter) {
      if (!storage) return;
      try { storage.removeItem(draftKey(worldId, book, chapter)); } catch (error) { /* ignore */ }
    }

    function rememberSelection() {
      if (!storage || !view.worldId) return;
      try {
        storage.setItem(`${SELECTION_PREFIX}${view.worldId}`, JSON.stringify({
          book: view.bookId, chapter: view.chapter ? view.chapter.chapter : null,
          ...(view.sceneId ? {scene:view.sceneId} : {}),
          ...(view.returnSource ? {source:view.returnSource} : {}),
        }));
      } catch (error) { /* ignore */ }
    }

    function recallSelection(worldId) {
      if (!storage) return null;
      try {
        const raw = storage.getItem(`${SELECTION_PREFIX}${worldId}`);
        return raw ? JSON.parse(raw) : null;
      } catch (error) {
        return null;
      }
    }

    /* The chapter open in the other pane, per world, so a reload brings the
       split back, and `active: 'beside'` when the author was writing in the
       right-hand pane, so it comes back on that side and active. No chapter
       forgets it. */
    function rememberBeside(chapterId, { active = 'main' } = {}) {
      if (!storage || !view.worldId) return;
      const key = `${BESIDE_PREFIX}${view.worldId}`;
      try {
        if (chapterId) {
          storage.setItem(key, JSON.stringify({ book: view.bookId, chapter: chapterId,
            ...(active === 'beside' ? { active } : {}) }));
        } else storage.removeItem(key);
      } catch (error) { /* ignore */ }
    }

    function recallBeside(worldId) {
      if (!storage) return null;
      try {
        const raw = storage.getItem(`${BESIDE_PREFIX}${worldId}`);
        const parsed = raw ? JSON.parse(raw) : null;
        return parsed && typeof parsed.chapter === 'string' ? parsed : null;
      } catch (error) {
        return null;
      }
    }

    function recallSide() {
      const fallback = { open: false, tab: 'plan' };
      if (!storage) return fallback;
      try {
        const raw = storage.getItem(SIDE_KEY);
        if (raw === null) return fallback;
        if (raw === 'open' || raw === 'closed') return { open: raw === 'open', tab: 'plan' };
        const parsed = JSON.parse(raw);
        const tab = parsed?.tab === 'checks' ? 'insights' : parsed?.tab;
        return {
          open: parsed?.open !== false,
          tab: SIDE_TABS.includes(tab) ? tab : 'plan',
        };
      } catch (error) {
        return fallback;
      }
    }

    function rememberSide() {
      if (!storage) return;
      try {
        storage.setItem(SIDE_KEY, JSON.stringify({ open: view.sideOpen, tab: view.sideTab }));
      } catch (error) { /* ignore */ }
    }

    function recallZoom() {
      if (!storage) return 100;
      try {
        const value = Number(storage.getItem(ZOOM_KEY));
        return ZOOM_LEVELS.includes(value) ? value : 100;
      } catch (error) {
        return 100;
      }
    }

    function rememberZoom(zoom) {
      if (!storage) return;
      try { storage.setItem(ZOOM_KEY, String(zoom)); } catch (error) { /* ignore */ }
    }

    /* The reading face this computer's writing view uses ('' = the book's). */
    function recallScreenFont() {
      if (!storage) return '';
      try {
        const value = String(storage.getItem(SCREEN_FONT_KEY) || '');
        return Text.SCREEN_FONTS.includes(value) ? value : '';
      } catch (error) {
        return '';
      }
    }

    function rememberScreenFont(font) {
      if (!storage) return;
      try {
        if (font) storage.setItem(SCREEN_FONT_KEY, font);
        else storage.removeItem(SCREEN_FONT_KEY);
      } catch (error) { /* ignore */ }
    }

    // ------------------------------------------------------------------
    // Server
    // ------------------------------------------------------------------

    /* A non-JSON answer is almost always a server that predates this
       route: the page files reload from disk, the Python process does not.
       Name that rather than shrugging. */
    function describeTransportFailure(status) {
      if (status === 404) {
        return 'The running CartoVox server does not know the Manuscript routes. Restart CartoVox and try again.';
      }
      return status
        ? `The server answered ${status} without a readable message.`
        : 'The server could not be reached.';
    }

    async function api(path, options) {
      if (typeof request !== 'function') throw new Error(t('No transport'));
      const response = await request(path, options);
      const status = Number(response.status || 0);
      let body = null;
      try { body = await response.json(); } catch (error) { body = null; }
      if (!response.ok && (!body || typeof body !== 'object' || !body.error)) {
        body = { ...(body && typeof body === 'object' ? body : {}),
                 error: describeTransportFailure(status) };
      }
      return { ok: Boolean(response.ok), status, body };
    }

    function worldUrl(worldId, service, suffix = '', params = null) {
      const base = `/api/worlds/${encodeURIComponent(worldId)}/${service}${suffix}`;
      if (!params) return base;
      const query = Object.entries(params)
        .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`)
        .join('&');
      return `${base}?${query}`;
    }

    function manuscriptUrl(worldId, suffix = '', params = null) {
      return worldUrl(worldId, 'manuscript', suffix, params);
    }

    function gazetteerUrl(worldId, suffix = '', params = null) {
      return worldUrl(worldId, 'gazetteer', suffix, params);
    }

    async function command(body, { keepalive = false } = {}) {
      const url = manuscriptUrl(view.worldId);
      const options = {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      };
      if (keepalive) options.keepalive = true;
      // The desktop server can handle requests on separate threads, while a
      // book manifest is one atomic JSON file. Preserve author intent by
      // sending every manuscript mutation in the order it was made.
      const pending = mutationQueue.then(
        () => api(url, options), () => api(url, options));
      mutationQueue = pending.then(() => undefined, () => undefined);
      mutations++;
      return pending.finally(() => { mutations--; });
    }

    /* The world's names as of one revision: a rebuild adds and renames
       places (a story pin, a built island), so the panel's index and vault
       pages are read again once the world has a new revision, as the
       Compendium's are (gazetteer.js). Searching the index from before the
       rebuild could not find a landmark the rebuild had just placed. */
    function worldRevision() {
      return String(state.activeWorldData?.active_revision || '');
    }

    function worldIndexStale() {
      return Boolean(view.worldId) && (view.gazetteerWorld !== view.worldId
        || view.gazetteerRevision !== worldRevision()
        || view.linkTargetsWorld !== view.worldId
        || view.linkTargetsRevision !== worldRevision());
    }

    async function loadLinkTargets({ force = false } = {}) {
      const worldId = view.worldId;
      if (!worldId) return [];
      const revision = worldRevision();
      if (!force && view.linkTargets && view.linkTargetsWorld === worldId
          && view.linkTargetsRevision === revision) return view.linkTargets;
      let result;
      try {
        result = await api(manuscriptUrl(worldId, '/links'));
      } catch (error) {
        result = { ok: false, status: 0, body: null };
      }
      if (view.worldId !== worldId) return view.linkTargets || [];
      // A failed read is not tried again for the same revision, so a panel
      // that renders on every keystroke does not ask on every keystroke.
      view.linkTargetsRevision = revision;
      if (!result.ok) return view.linkTargets || [];
      view.linkTargets = Array.isArray(result.body?.targets) ? result.body.targets : [];
      view.linkTargetsWorld = worldId;
      return view.linkTargets;
    }

    function forgetLinkTargets() {
      view.linkTargets = null;
      view.linkTargetsWorld = null;
      view.linkTargetsRevision = null;
    }

    async function loadFigures() {
      const worldId = view.worldId;
      if (!worldId) return [];
      if (view.figures && view.figuresWorld === worldId) return view.figures;
      let result;
      try {
        result = await api(manuscriptUrl(worldId, '/figures'));
      } catch (error) {
        result = { ok: false, status: 0, body: null };
      }
      if (!result.ok || view.worldId !== worldId) return view.figures || [];
      view.figures = Array.isArray(result.body?.figures) ? result.body.figures : [];
      view.figuresWorld = worldId;
      renderFigures();
      return view.figures;
    }

    async function loadGazetteer({ force = false } = {}) {
      const worldId = view.worldId;
      if (!worldId) return null;
      const revision = worldRevision();
      if (!force && view.gazetteer && view.gazetteerWorld === worldId
          && view.gazetteerRevision === revision) return view.gazetteer;
      if (gazetteerPromise && !force) return gazetteerPromise;
      gazetteerPromise = (async () => {
        let result;
        try {
          result = await api(gazetteerUrl(worldId));
        } catch (error) {
          result = { ok: false, status: 0, body: null };
        }
        if (view.worldId !== worldId) return view.gazetteer;
        view.gazetteerRevision = revision;
        if (!result.ok || !Array.isArray(result.body?.entries)) {
          return view.gazetteer;
        }
        view.gazetteer = result.body;
        view.gazetteerWorld = worldId;
        return view.gazetteer;
      })();
      try {
        return await gazetteerPromise;
      } finally {
        gazetteerPromise = null;
      }
    }

    // ------------------------------------------------------------------
    // State helpers
    // ------------------------------------------------------------------

    function currentBook() {
      const books = view.manuscript?.books || [];
      return books.find(row => row.id === view.bookId) || null;
    }

    /* The book's style; while an export preset prints (manuscript-read.js
       printWithStyle) its style is laid over the book's for that print. */
    function currentStyle() {
      return { ...STYLE_DEFAULTS, ...(currentBook()?.style || {}), ...(view.styleOverride || {}) };
    }

    function isDirty(slot = activeSlot()) {
      return Boolean(slot.chapter) && slot.text !== slot.savedText;
    }

    function setStatus(status, detail = '', slot = activeSlot()) {
      slot.status = status;
      slot.statusDetail = detail;
      renderStatus();
    }

    function applyManuscript(manuscript) {
      view.manuscript = manuscript || { books: [] };
      if (!currentBook()) {
        view.bookId = view.manuscript.books[0]?.id || null;
      }
    }

    // ------------------------------------------------------------------
    // Loading
    // ------------------------------------------------------------------

    async function load(options = {}) {
      const worldId = state.activeWorldId || null;
      // Reopening the already-loaded workspace must not cancel a chapter
      // request that is restoring its split or answering the author.
      if (view.worldId === worldId && view.manuscript && !options.force) {
        render();
        return view.manuscript;
      }
      const sequence = ++loadSequence;
      if (view.chapter && (view.worldId !== worldId || options.force) && !await flush()) return null;
      if (view.worldId !== worldId) {
        forgetLinkTargets();
        view.gazetteer = null;
        view.gazetteerWorld = null;
        view.gazetteerRevision = null;
        view.sideDossier = null;
        view.figures = null;
        view.figuresWorld = null;
        view.sidePage = null;
        view.sideQuery = '';
        view.checks = null;
        view.bookSearch = '';
        view.searchResults = null;
        if (view.reading) { view.reading = false; renderReadState(); }
      }
      if (!worldId) {
        view.worldId = null;
        view.manuscript = null;
        view.bookId = null;
        hub.dropSplit?.({ forget: false });
        closeChapter();
        render();
        return null;
      }
      view.worldId = worldId;
      view.manuscript = null;
      hub.dropSplit?.({ forget: false });
      closeChapter();
      render();
      let result;
      try {
        result = await api(manuscriptUrl(worldId));
      } catch (error) {
        result = { ok: false, status: 0, body: { error: error.message } };
      }
      if (sequence !== loadSequence) return null;
      if (!result.ok) {
        setStatus('error', result.body?.error || t('The manuscript could not be loaded'));
        render();
        return null;
      }
      applyManuscript(result.body);
      const remembered = recallSelection(worldId);
      view.returnSource = remembered?.source?.worldId === worldId ? remembered.source : null;
      if (remembered?.book && view.manuscript.books.some(row => row.id === remembered.book)) {
        view.bookId = remembered.book;
      }
      render();
      const book = currentBook();
      const wanted = remembered?.book === view.bookId ? remembered.chapter : null;
      const first = book?.chapters?.find(row => row.file === wanted)
        || book?.chapters?.[0] || null;
      if (first) await openChapter(book.id, first.file);
      if (remembered?.scene && view.chapter?.chapter === remembered.chapter) hub.selectScene?.(remembered.scene, {reveal:false});
      // openChapter moved the sequence on; the world still being this one is the guard.
      if (view.worldId === worldId && view.chapter) await hub.restoreBeside?.();
      loadLinkTargets();
      loadFigures();
      return view.manuscript;
    }

    function closeChapter(slot = activeSlot()) {
      const loop = loopFor(slot);
      if (loop.autosaveTimer) { cancel(loop.autosaveTimer); loop.autosaveTimer = null; }
      if (slot === activeSlot()) {
        cancelDetails();
        hub.cancelSceneDetails?.();
        closeLinkMenu();
        view.detailsStatus = '';
      }
      slot.chapter = null;
      slot.text = '';
      slot.savedText = '';
      slot.version = null;
      slot.conflict = null;
      slot.status = 'idle';
      slot.statusDetail = '';
      slot.sessionStartWords = 0;
    }

    async function fetchChapter(bookId, chapterId) {
      try {
        return await api(manuscriptUrl(view.worldId, '/chapter', {
          book: bookId, chapter: chapterId,
        }));
      } catch (error) {
        return { ok: false, status: 0, body: { error: error.message } };
      }
    }

    /* A fetched chapter becomes the slot's saved copy and its text. */
    function installChapter(slot, body) {
      slot.chapter = body;
      slot.savedText = body.markdown || '';
      slot.text = slot.savedText;
      slot.authorCleared = false;
      slot.version = body.version || null;
      slot.sessionStartWords = wordCount(slot.text);
    }

    /* A browser draft newer than the saved copy is offered back; declining
       discards it. */
    async function restoreDraft(slot, bookId, chapterId) {
      const draft = readDraft(view.worldId, bookId, chapterId);
      if (!draft || draft.text === slot.savedText) return;
      // An empty draft over a written chapter is never the author's lost
      // work: offering "0 words" back would only let one click empty it.
      if (!draft.text.trim() && slot.savedText.trim()) {
        clearDraft(view.worldId, bookId, chapterId);
        return;
      }
      const chapter = slot.chapter;
      const restore = await requestConfirmation({
        eyebrow: t('Unsaved draft'),
        title: t('Restore unsaved writing in “{title}”?', { title: slot.chapter?.title || chapterId }),
        description: t('A draft with {draft} was never saved. The saved chapter has {saved}. Restoring keeps the draft in the editor and saves it; declining discards the draft.',
          { draft: formatWords(wordCount(draft.text)), saved: formatWords(wordCount(slot.savedText)) }),
        confirmLabel: t('Restore draft'),
      });
      // The pane may hold another chapter by the time the author answers
      // (a second click, another book): this draft is not its text. It
      // stays kept, and is offered again when its own chapter opens.
      if (slot.chapter !== chapter) return;
      if (restore) {
        slot.text = draft.text;
        setStatus('unsaved', '', slot);
        scheduleAutosave(slot);
      } else {
        clearDraft(view.worldId, bookId, chapterId);
      }
    }

    /* Open a chapter in the active pane. A chapter the other pane already
       holds is one document: the author goes to that pane rather than
       getting a second copy of it. */
    async function openChapter(bookId, chapterId) {
      const other = ctx.otherPane();
      if (other.slot.chapter && view.bookId === bookId && other.slot.chapter.chapter === chapterId) {
        await hub.activatePane(other, { focus: true });
        return other.slot.chapter;
      }
      // Another book: the pane beside belongs to the book it came from.
      if (view.bookId !== bookId && other.slot.chapter) {
        if (!await flushSlot(other.slot)) return null;
        hub.dropSplit?.();
      }
      const slot = activeSlot();
      // The chapter already open is saved first too: fetched while its save
      // was in flight, it came back without the words being saved, and the
      // editor showed them gone.
      if (slot.chapter && !await flushActive()) return null;
      if (view.reading) {
        scrollReadToChapter(chapterId);
      }
      const sequence = ++loadSequence;
      let result = await fetchChapter(bookId, chapterId);
      if (sequence !== loadSequence) return null;
      // Words typed into the chapter being left while the next one loaded
      // are saved to it before it closes, not dropped into a draft. When
      // that chapter is the one being opened, the copy just fetched is from
      // before that save, and is fetched again.
      if (result.ok && slot.chapter && (isDirty(slot) || slot.saving)) {
        if (!await flushActive()) return null;
        if (sequence !== loadSequence) return null;
        if (slot.chapter.chapter === chapterId && (slot.chapter.book || view.bookId) === bookId) {
          result = await fetchChapter(bookId, chapterId);
          if (sequence !== loadSequence) return null;
        }
      }
      if (!result.ok) {
        setStatus('error', result.body?.error || t('The chapter could not be opened'));
        render();
        return null;
      }
      closeChapter(slot);
      view.bookId = bookId;
      installChapter(slot, result.body);
      rememberSelection();
      // The editor shows this chapter before anything is asked: a draft
      // question left open over the last chapter's text let that text be
      // taken for this one's.
      render();
      const installed = slot.chapter;
      await restoreDraft(slot, bookId, chapterId);
      if (slot.chapter !== installed) return null;
      if (slot.text === slot.savedText) setStatus('saved', '', slot);
      render();
      hub.scrollEditorToTop?.();
      hub.resetTracking?.();
      hub.scheduleChapterInsights?.();
      return slot.chapter;
    }

    // ------------------------------------------------------------------
    // Saving
    // ------------------------------------------------------------------

    function scheduleAutosave(slot = activeSlot()) {
      hub.invalidateChecks?.();
      const loop = loopFor(slot);
      if (loop.autosaveTimer) cancel(loop.autosaveTimer);
      loop.autosaveTimer = schedule(() => {
        loop.autosaveTimer = null;
        return save({ reason: 'idle', slot });
      }, typeof autosaveDelay === 'function' ? autosaveDelay() : autosaveDelay);
    }

    function save({ reason = 'manual', force = false, keepalive = false, slot = activeSlot() } = {}) {
      const loop = loopFor(slot);
      // Every caller joins the same operation, including typing that arrives
      // while a request is in flight. Navigation/export wait for its result.
      if (loop.savePromise) return loop.savePromise;
      if (!slot.chapter || !view.worldId) return Promise.resolve(null);
      if (!isDirty(slot) && !force) {
        if (slot.status !== 'conflict') setStatus('saved', '', slot);
        return Promise.resolve(null);
      }
      if (slot.conflict && !force) return Promise.resolve(null);
      const worldId = view.worldId;
      const chapter = slot.chapter;
      // The chapter's own book: a path that has already moved the view to
      // another book must not save this text over a same-named chapter there.
      const bookId = chapter.book || view.bookId;
      const chapterId = chapter.chapter;
      const chapterKey = draftKey(worldId, bookId, chapterId);
      const stillOpen = () => view.worldId === worldId && view.bookId === bookId
        && slot.chapter === chapter;
      slot.saving = true;
      loop.savePromise = (async () => {
        let saved = null;
        do {
          const text = slot.text;
          const baseVersion = force ? (slot.conflict?.version || slot.version) : slot.version;
          // The server keeps a written chapter from being emptied unless the
          // author emptied it: their own edit, or Keep mine on a conflict.
          const clear = !text.trim() && (Boolean(slot.authorCleared) || force);
          force = false;
          setStatus('saving', '', slot);
          let result;
          try {
            result = await command({
              action: 'save_chapter', book: bookId, chapter: chapterId,
              markdown: text, base_version: baseVersion, ...(clear ? { clear: true } : {}),
            }, { keepalive });
          } catch (error) {
            result = { ok: false, status: 0, body: { error: error.message } };
          }
          if (!result.ok) {
            if (stillOpen()) {
              if (result.status === 409) {
                slot.conflict = result.body.conflict || null;
                setStatus('conflict', '', slot);
                // An empty save over a written chapter is held back the same
                // way (world/manuscript/books.py save_chapter).
                if (!text.trim()) {
                  sayFailure(chapterKey, t('Chapter not emptied'),
                    t('Saving would empty this chapter. Choose which text to keep.'));
                } else {
                  sayFailure(chapterKey, t('Chapter changed elsewhere'),
                    t('The saved copy differs from the one you opened. Choose which to keep.'));
                }
              } else {
                setStatus('error', result.body?.error || t('The chapter could not be saved'), slot);
                if (reason !== 'idle') {
                  sayFailure(chapterKey, t('Chapter not saved'),
                    slot.statusDetail, t('Your text is kept in this browser until it saves.'));
                }
              }
              writeDraft(slot);
              render();
            }
            return null;
          }
          saved = result.body.saved || {};
          // Only remove the exact draft acknowledged by this request. A
          // different world, reopened chapter, or newer draft is independent.
          const draft = readDraft(worldId, bookId, chapterId);
          if (draft?.text === text) clearDraft(worldId, bookId, chapterId);
          withdrawFailure(chapterKey);
          if (!stillOpen()) return saved;
          slot.savedText = text;
          slot.version = saved.version || slot.version;
          slot.conflict = null;
          slot.chapter.updated_at = saved.updated_at || slot.chapter.updated_at;
          if (Array.isArray(saved.history)) slot.chapter.history = saved.history;
          applyManuscript(result.body.manuscript);
          // Scene details can be saved before their new break reaches disk.
          // The text save's summary now includes their persisted metadata.
          const summary = currentBook()?.chapters?.find(row => row.file === chapterId);
          if (Array.isArray(summary?.scenes)) {
            slot.chapter.scenes = summary.scenes;
            const pane = ctx.activePane().slot === slot ? ctx.activePane() : ctx.otherPane();
            pane.surface?.refreshScenes?.();
          }
          writeDraft(slot);
          setStatus(isDirty(slot) ? 'unsaved' : 'saved', '', slot);
          render();
        } while (stillOpen() && isDirty(slot));
        return saved;
      })().finally(() => {
        loop.savePromise = null;
        slot.saving = false;
        render();
      });
      return loop.savePromise;
    }

    /* One pane's text on disk, or the reason it is not: a save in flight is
       awaited, a conflict is left for the author, dirty text is saved now. */
    async function flushSlot(slot, options = {}) {
      const loop = loopFor(slot);
      if (loop.autosaveTimer) { cancel(loop.autosaveTimer); loop.autosaveTimer = null; }
      if (loop.savePromise) {
        const saved = await loop.savePromise;
        if (!saved) return false;
      }
      if (slot.conflict) return false;
      if (isDirty(slot)) await save({ reason: 'flush', keepalive: Boolean(options.keepalive), slot });
      return !isDirty(slot) && !slot.conflict;
    }

    /* The plan and scene edits belong to the active chapter; they go first. */
    async function flushDetails() {
      await hub.waitDraftWork?.();
      await mutationQueue;
      for (const slot of slots()) {
        const loop = loopFor(slot);
        if (loop.autosaveTimer) { cancel(loop.autosaveTimer); loop.autosaveTimer = null; }
      }
      await flushChapterDetails();
      if (detailsPending()) return false;
      if (hub.flushSceneDetails && !await hub.flushSceneDetails()) return false;
      return true;
    }

    /* Everything on disk: both panes. Navigation, exports and structure
       commands wait for this and stop when it fails. */
    async function flush(options = {}) {
      if (!await flushDetails()) return false;
      let clean = true;
      for (const slot of slots()) {
        if (!await flushSlot(slot, options)) clean = false;
      }
      await hub.settleWords?.();
      return clean;
    }

    globalThis.CartoVoxClose?.watch('manuscript', () => {
      const count = slots().filter(slot => isDirty(slot) || slot.conflict || loopFor(slot).savePromise).length;
      if (count) return count === 1 ? '1 chapter in Write' : ['{count} chapters in Write', { count }];
      return (mutations || detailsPending() || hub.sceneDetailsPending?.()) && 'Manuscript details in Write';
    }, () => flush());

    /* The active pane alone: what changing its chapter needs. */
    async function flushActive(options = {}) {
      if (!await flushDetails()) return false;
      const clean = await flushSlot(activeSlot(), options);
      await hub.settleWords?.();
      return clean;
    }

    function keepMine(slot = activeSlot()) {
      if (!slot.conflict) return Promise.resolve(null);
      return save({ reason: 'conflict', force: true, slot });
    }

    function takeTheirs(slot = activeSlot()) {
      if (!slot.conflict || !slot.chapter) return;
      slot.text = slot.conflict.markdown || '';
      slot.savedText = slot.text;
      slot.version = slot.conflict.version || slot.version;
      slot.conflict = null;
      clearDraft(view.worldId, view.bookId, slot.chapter.chapter);
      withdrawFailure(draftKey(view.worldId, view.bookId, slot.chapter.chapter));
      setStatus('saved', '', slot);
      render();
    }

    // ------------------------------------------------------------------
    // Structure commands
    // ------------------------------------------------------------------

    async function runCommand(body, { announceError = true } = {}) {
      const worldId = view.worldId;
      let result;
      try {
        result = await command(body);
      } catch (error) {
        result = { ok: false, status: 0, body: { error: error.message } };
      }
      if (!result.ok) {
        if (announceError) {
          announceInteraction('failed', t('Manuscript change not applied'),
            result.body?.error || t('The change could not be saved.'));
        }
        return null;
      }
      if (view.worldId !== worldId) return null;
      applyManuscript(result.body.manuscript);
      if (!['accept_finding', 'restore_finding', 'read_darling'].includes(body.action)) hub.invalidateChecks?.();
      return result.body;
    }

    function structureChanged() {
      forgetLinkTargets();
      loadLinkTargets();
      view.checks = null;
    }

    function dispose() {
      for (const slot of slots()) {
        const loop = loopFor(slot);
        if (loop.autosaveTimer) { cancel(loop.autosaveTimer); loop.autosaveTimer = null; }
      }
    }

    const store = {
      readDraft, writeDraft, clearDraft, rememberSelection, recallSelection,
      rememberBeside, recallBeside,
      recallSide, rememberSide, recallZoom, rememberZoom, recallScreenFont, rememberScreenFont,
      api, manuscriptUrl, gazetteerUrl, command,
      loadLinkTargets, forgetLinkTargets, loadFigures, loadGazetteer, worldIndexStale,
      currentBook, currentStyle, isDirty, setStatus, applyManuscript,
      load, closeChapter, fetchChapter, installChapter, restoreDraft, openChapter,
      scheduleAutosave, save, flushSlot, flush, flushActive, keepMine, takeTheirs,
      runCommand, structureChanged,
      disposeStore: dispose,
    };
    Object.assign(hub, store);
    return store;
  }

  return Object.freeze({ create, SIDE_KEY, ZOOM_KEY });
}));
