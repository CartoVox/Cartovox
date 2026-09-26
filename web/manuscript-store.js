/* Manuscript store: what the author is looking at, and how it reaches disk.

   Owns the view state, the browser draft buffer and remembered selection,
   every request to the manuscript routes (in the order the author made
   them), chapter loading, and the save loop with its conflict answer. It
   renders nothing itself: every visible change goes through the hub so the
   controller and the panels stay the only places that touch the DOM. */
(function attachAtlasManuscriptStore(root, factory) {
  const text = typeof module === 'object' && module.exports ? require('./manuscript-text.js') : root.AtlasManuscriptText;
  const api = factory(text);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptStore = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptStoreModule(Text) {
  'use strict';

  const { wordCount, formatWords, draftKey, SELECTION_PREFIX, ZOOM_LEVELS, SIDE_TABS, STYLE_DEFAULTS } = Text;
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

    let autosaveTimer = null;
    let savePromise = null;
    let loadSequence = 0;
    let gazetteerPromise = null;
    let mutationQueue = Promise.resolve();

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

    function writeDraft() {
      if (!storage || !view.worldId || !view.chapter) return;
      const key = draftKey(view.worldId, view.bookId, view.chapter.chapter);
      try {
        if (view.text === view.savedText) {
          storage.removeItem(key);
        } else {
          storage.setItem(key, JSON.stringify({
            text: view.text, version: view.version, at: now(),
          }));
        }
      } catch (error) {
        if (!draftCopyWarned && view.text !== view.savedText) {
          draftCopyWarned = true;
          announceInteraction?.('unavailable', 'Recovery copy not kept',
            'This browser has no room to keep a copy of unsaved text in case '
            + 'CartoVox closes unexpectedly. Saving to the world still works, '
            + 'and the copy resumes once the browser has room again.');
        }
      }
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
      if (typeof request !== 'function') throw new Error('No transport');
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
      return pending;
    }

    async function loadLinkTargets({ force = false } = {}) {
      const worldId = view.worldId;
      if (!worldId) return [];
      if (!force && view.linkTargets && view.linkTargetsWorld === worldId) return view.linkTargets;
      let result;
      try {
        result = await api(manuscriptUrl(worldId, '/links'));
      } catch (error) {
        result = { ok: false, status: 0, body: null };
      }
      if (!result.ok || view.worldId !== worldId) return view.linkTargets || [];
      view.linkTargets = Array.isArray(result.body?.targets) ? result.body.targets : [];
      view.linkTargetsWorld = worldId;
      return view.linkTargets;
    }

    function forgetLinkTargets() {
      view.linkTargets = null;
      view.linkTargetsWorld = null;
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
      if (!force && view.gazetteer && view.gazetteerWorld === worldId) return view.gazetteer;
      if (gazetteerPromise && !force) return gazetteerPromise;
      gazetteerPromise = (async () => {
        let result;
        try {
          result = await api(gazetteerUrl(worldId));
        } catch (error) {
          result = { ok: false, status: 0, body: null };
        }
        if (!result.ok || view.worldId !== worldId || !Array.isArray(result.body?.entries)) {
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

    function currentStyle() {
      return { ...STYLE_DEFAULTS, ...(currentBook()?.style || {}) };
    }

    function isDirty() {
      return Boolean(view.chapter) && view.text !== view.savedText;
    }

    function setStatus(status, detail = '') {
      view.status = status;
      view.statusDetail = detail;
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
      const sequence = ++loadSequence;
      if (view.chapter && (view.worldId !== worldId || options.force) && !await flush()) return null;
      if (view.worldId !== worldId) {
        forgetLinkTargets();
        view.gazetteer = null;
        view.gazetteerWorld = null;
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
        closeChapter();
        render();
        return null;
      }
      if (view.worldId === worldId && view.manuscript && !options.force) {
        render();
        return view.manuscript;
      }
      view.worldId = worldId;
      view.manuscript = null;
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
        setStatus('error', result.body?.error || 'The manuscript could not be loaded');
        render();
        return null;
      }
      applyManuscript(result.body);
      const remembered = recallSelection(worldId);
      if (remembered?.book && view.manuscript.books.some(row => row.id === remembered.book)) {
        view.bookId = remembered.book;
      }
      render();
      const book = currentBook();
      const wanted = remembered?.book === view.bookId ? remembered.chapter : null;
      const first = book?.chapters?.find(row => row.file === wanted)
        || book?.chapters?.[0] || null;
      if (first) await openChapter(book.id, first.file);
      loadLinkTargets();
      loadFigures();
      return view.manuscript;
    }

    function closeChapter() {
      if (autosaveTimer) { cancel(autosaveTimer); autosaveTimer = null; }
      cancelDetails();
      hub.cancelSceneDetails?.();
      closeLinkMenu();
      view.chapter = null;
      view.text = '';
      view.savedText = '';
      view.version = null;
      view.conflict = null;
      view.status = 'idle';
      view.statusDetail = '';
      view.detailsStatus = '';
      view.sessionStartWords = 0;
    }

    async function openChapter(bookId, chapterId) {
      if (view.chapter && (view.chapter.chapter !== chapterId || view.bookId !== bookId)) {
        if (!await flush()) return null;
      }
      if (view.reading) {
        scrollReadToChapter(chapterId);
      }
      const sequence = ++loadSequence;
      let result;
      try {
        result = await api(manuscriptUrl(view.worldId, '/chapter', {
          book: bookId, chapter: chapterId,
        }));
      } catch (error) {
        result = { ok: false, status: 0, body: { error: error.message } };
      }
      if (sequence !== loadSequence) return null;
      if (!result.ok) {
        setStatus('error', result.body?.error || 'The chapter could not be opened');
        render();
        return null;
      }
      closeChapter();
      view.bookId = bookId;
      view.chapter = result.body;
      view.savedText = result.body.markdown || '';
      view.text = view.savedText;
      view.version = result.body.version || null;
      view.sessionStartWords = wordCount(view.text);
      rememberSelection();
      const draft = readDraft(view.worldId, bookId, chapterId);
      if (draft && draft.text !== view.savedText) {
        const restore = await requestConfirmation({
          eyebrow: 'Unsaved draft',
          title: `Restore unsaved writing in “${result.body.title}”?`,
          description: `A draft with ${formatWords(wordCount(draft.text))} was never saved. `
            + `The saved chapter has ${formatWords(wordCount(view.savedText))}. `
            + 'Restoring keeps the draft in the editor and saves it; declining discards the draft.',
          confirmLabel: 'Restore draft',
        });
        if (restore) {
          view.text = draft.text;
          setStatus('unsaved');
          scheduleAutosave();
        } else {
          clearDraft(view.worldId, bookId, chapterId);
        }
      }
      if (view.text === view.savedText) setStatus('saved');
      render();
      hub.scrollEditorToTop?.();
      hub.resetTracking?.();
      hub.scheduleChapterInsights?.();
      return view.chapter;
    }

    // ------------------------------------------------------------------
    // Saving
    // ------------------------------------------------------------------

    function scheduleAutosave() {
      if (autosaveTimer) cancel(autosaveTimer);
      autosaveTimer = schedule(() => {
        autosaveTimer = null;
        return save({ reason: 'idle' });
      }, autosaveDelay);
    }

    function save({ reason = 'manual', force = false, keepalive = false } = {}) {
      // Every caller joins the same operation, including typing that arrives
      // while a request is in flight. Navigation/export wait for its result.
      if (savePromise) return savePromise;
      if (!view.chapter || !view.worldId) return Promise.resolve(null);
      if (!isDirty() && !force) {
        if (view.status !== 'conflict') setStatus('saved');
        return Promise.resolve(null);
      }
      if (view.conflict && !force) return Promise.resolve(null);
      const worldId = view.worldId;
      const bookId = view.bookId;
      const chapter = view.chapter;
      const chapterId = chapter.chapter;
      const stillOpen = () => view.worldId === worldId && view.bookId === bookId
        && view.chapter === chapter;
      view.saving = true;
      savePromise = (async () => {
        let saved = null;
        do {
          const text = view.text;
          const baseVersion = force ? (view.conflict?.version || view.version) : view.version;
          force = false;
          setStatus('saving');
          let result;
          try {
            result = await command({
              action: 'save_chapter', book: bookId, chapter: chapterId,
              markdown: text, base_version: baseVersion,
            }, { keepalive });
          } catch (error) {
            result = { ok: false, status: 0, body: { error: error.message } };
          }
          if (!result.ok) {
            if (stillOpen()) {
              if (result.status === 409) {
                view.conflict = result.body.conflict || null;
                setStatus('conflict');
                announceInteraction('failed', 'Chapter changed elsewhere',
                  'The saved copy differs from the one you opened. Choose which to keep.');
              } else {
                setStatus('error', result.body?.error || 'The chapter could not be saved');
                if (reason !== 'idle') {
                  announceInteraction('failed', 'Chapter not saved',
                    view.statusDetail, 'Your text is kept in this browser until it saves.');
                }
              }
              writeDraft();
              render();
            }
            return null;
          }
          saved = result.body.saved || {};
          // Only remove the exact draft acknowledged by this request. A
          // different world, reopened chapter, or newer draft is independent.
          const draft = readDraft(worldId, bookId, chapterId);
          if (draft?.text === text) clearDraft(worldId, bookId, chapterId);
          if (!stillOpen()) return saved;
          view.savedText = text;
          view.version = saved.version || view.version;
          view.conflict = null;
          view.chapter.updated_at = saved.updated_at || view.chapter.updated_at;
          if (Array.isArray(saved.history)) view.chapter.history = saved.history;
          applyManuscript(result.body.manuscript);
          writeDraft();
          setStatus(isDirty() ? 'unsaved' : 'saved');
          render();
        } while (stillOpen() && isDirty());
        return saved;
      })().finally(() => {
        savePromise = null;
        view.saving = false;
        render();
      });
      return savePromise;
    }

    async function flush(options = {}) {
      await mutationQueue;
      if (autosaveTimer) { cancel(autosaveTimer); autosaveTimer = null; }
      await flushChapterDetails();
      if (detailsPending()) return false;
      if (hub.flushSceneDetails && !await hub.flushSceneDetails()) return false;
      if (savePromise) {
        const saved = await savePromise;
        if (!saved) return false;
      }
      if (view.conflict) return false;
      if (isDirty()) await save({ reason: 'flush', keepalive: Boolean(options.keepalive) });
      return !isDirty() && !view.conflict;
    }

    function keepMine() {
      if (!view.conflict) return Promise.resolve(null);
      return save({ reason: 'conflict', force: true });
    }

    function takeTheirs() {
      if (!view.conflict || !view.chapter) return;
      view.text = view.conflict.markdown || '';
      view.savedText = view.text;
      view.version = view.conflict.version || view.version;
      view.conflict = null;
      clearDraft(view.worldId, view.bookId, view.chapter.chapter);
      setStatus('saved');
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
          announceInteraction('failed', 'Manuscript change not applied',
            result.body?.error || 'The change could not be saved.');
        }
        return null;
      }
      if (view.worldId !== worldId) return null;
      applyManuscript(result.body.manuscript);
      return result.body;
    }

    function structureChanged() {
      forgetLinkTargets();
      loadLinkTargets();
      view.checks = null;
    }

    function dispose() {
      if (autosaveTimer) { cancel(autosaveTimer); autosaveTimer = null; }
    }

    const store = {
      readDraft, writeDraft, clearDraft, rememberSelection, recallSelection,
      recallSide, rememberSide, recallZoom, rememberZoom, recallScreenFont, rememberScreenFont,
      api, manuscriptUrl, gazetteerUrl, command,
      loadLinkTargets, forgetLinkTargets, loadFigures, loadGazetteer,
      currentBook, currentStyle, isDirty, setStatus, applyManuscript,
      load, closeChapter, openChapter,
      scheduleAutosave, save, flush, keepMine, takeTheirs,
      runCommand, structureChanged,
      disposeStore: dispose,
    };
    Object.assign(hub, store);
    return store;
  }

  return Object.freeze({ create, SIDE_KEY, ZOOM_KEY });
}));
