/* Manuscript: books and chapters written inside CartoVox.

   The chapter text lives in the world's Compendium vault as plain Markdown; the
   controller only reads and writes it through the manuscript routes.
   Saving is the trust boundary: every keystroke mirrors into a browser
   draft, an idle pause or Ctrl/Cmd+S saves against the version the author
   loaded, and a stale version answers with both texts rather than
   overwriting either.

   This file composes the editor from its parts and owns the shared state
   they act on:

     manuscript-text.js     pure helpers and constants (also re-exported here)
     manuscript-store.js    view state, drafts, transport, loading, saving
     manuscript-surface.js  the ProseMirror/textarea surface, links, figures
     manuscript-binder.js   the books/chapters rail and structure commands
     manuscript-world.js    the World panel (gazetteer dossiers, vault pages)
     manuscript-panels.js   Plan, Find, Style, Checks and Trash panels
     manuscript-read.js     the paged Read view and printing
     manuscript-split.js    a second chapter open beside the first

   Each part registers its functions on one shared hub, so a part calls a
   neighbour by name without caring which file it lives in. The public
   controller surface (init/dispose/load/openChapter/…) is unchanged. */
(function attachAtlasManuscript(root, factory) {
  const isNode = typeof module === 'object' && module.exports;
  const parts = isNode ? {
    Text: require('./manuscript-text.js'),
    Store: require('./manuscript-store.js'),
    Surface: require('./manuscript-surface.js'),
    Binder: require('./manuscript-binder.js'),
    World: require('./manuscript-world.js'),
    Panels: require('./manuscript-panels.js'),
    Read: require('./manuscript-read.js'),
    Insights: require('./manuscript-insights.js'),
    Scenes: require('./manuscript-scenes.js'),
    Tools: require('./manuscript-tools.js'),
    Split: require('./manuscript-split.js'),
    Drafting: require('./manuscript-drafting.js'),
    Plotlines: require('./manuscript-plotlines.js'),
    Brew: require('./manuscript-brew.js'),
    Planning: require('./manuscript-planning.js'),
    Research: require('./manuscript-research.js'),
  } : {
    Text: root.AtlasManuscriptText,
    Store: root.AtlasManuscriptStore,
    Surface: root.AtlasManuscriptSurface,
    Binder: root.AtlasManuscriptBinder,
    World: root.AtlasManuscriptWorld,
    Panels: root.AtlasManuscriptPanels,
    Read: root.AtlasManuscriptRead,
    Insights: root.AtlasManuscriptInsights,
    Scenes: root.AtlasManuscriptScenes,
    Tools: root.AtlasManuscriptTools,
    Split: root.AtlasManuscriptSplit,
    Drafting: root.AtlasManuscriptDrafting,
    Plotlines: root.AtlasManuscriptPlotlines,
    Brew: root.AtlasManuscriptBrew,
    Planning: root.AtlasManuscriptPlanning,
    Research: root.AtlasManuscriptResearch,
  };
  const api = factory(parts);
  if (isNode) module.exports = api;
  if (root) root.AtlasManuscript = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptModule(parts) {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);

  const { Text, Store, Surface, Binder, World, Panels, Read, Insights, Scenes, Tools, Split, Drafting, Plotlines, Brew, Planning, Research } = parts;

  const { wordCount, formatWords, formatStamp, saveStatusLabel, AUTOSAVE_DELAY_MS } = Text;

  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function create(context = {}) {
    const deps = {
      document: context.document || {},
      window: context.window || null,
      state: context.state || {},
      request: context.fetch,
      storage: context.storage || null,
      escapeHtml: context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c]))),
      requestTextInput: context.requestTextInput || (async () => null),
      requestConfirmation: context.requestConfirmation || (async () => false),
      announceInteraction: context.announceInteraction || (() => {}),
      renderMarkdown: context.renderMarkdown || null,
      openCodexArticle: context.openCodexArticle || null,
      openGazetteerInCodex: context.openGazetteerInCodex || null,
      authorTags: context.authorTags || (() => null),
      ensureTags: context.ensureTags || (() => Promise.resolve()),
      openTag: context.openTag || null,
      openExternal: context.openExternal || (() => {}),
      switchTab: context.switchTab || (() => {}),
      focusMap: context.focusMap || null,
      showRoute: context.showRoute || null,
      assumedLines: context.assumedLines || null,
      openContinuityReview: context.openContinuityReview || null,
      openChronicleYear: context.openChronicleYear || null,
      openChronicleEvent: context.openChronicleEvent || null,
      copyText: context.copyText || null,
      FileReaderClass: context.FileReader
        || (typeof globalThis !== 'undefined' ? globalThis.FileReader : null),
      printPage: context.print || (() => {}),
      editorKit: context.editorKit === undefined
        ? (typeof globalThis !== 'undefined' ? globalThis.AtlasEditorKit : null)
        : context.editorKit,
      schedule: context.setTimeout
        || ((callback, delay) => globalThis.setTimeout(callback, delay)),
      cancel: context.clearTimeout
        || (timer => globalThis.clearTimeout(timer)),
      now: context.now || (() => Date.now()),
      // Settings › Performance, "Save your writing": read at each save, so a
      // change applies to the next one. A test passes a fixed number.
      autosaveDelay: Number.isFinite(context.autosaveDelay)
        ? context.autosaveDelay
        : () => ({ pause: 10000, minute: 60000 })[
          globalThis.atlasAppSettings?.get?.()?.workspace?.writingSave] ?? AUTOSAVE_DELAY_MS,
    };
    const { document, escapeHtml } = deps;

    let initialized = false;
    // A keystroke's counts wait for typing to pause (scheduleCounts).
    const COUNTS_SETTLE_MS = 200;
    const COUNTS_MAX_WAIT_MS = 1000;
    let typing = false, countsTimer = null, countsSince = 0;
    const ownedListeners = [];

    /* What the author is looking at. The chapter itself — its text, the
       last copy the server acknowledged and that copy's version, its save
       state — lives in the active pane's slot (below) and is read through
       here, so a part asking for view.text gets the chapter under the caret
       without knowing there are two panes. */
    const view = {
      worldId: null,
      manuscript: null,
      bookId: null,
      linkTargets: null,
      linkTargetsWorld: null,
      figures: null,
      figuresWorld: null,
      sideOpen: false,
      sideTab: 'world',
      sidePage: null,
      sideQuery: '',
      sideGroup: '',
      sideDossier: null,
      gazetteer: null,
      gazetteerWorld: null,
      gazetteerRevision: null,
      checks: null,
      checksBusy: false,
      // Low-confidence findings stay folded until asked for; the last
      // "Add travel days" can be taken back.
      checksShowLow: false,
      checksUndo: null,
      reading: false,
      // Suggest mode (manuscript-suggest.js): edits are kept as tracked changes.
      suggesting: false,
      sessionStartWords: 0,
      zoom: 100,
      detailsSaving: false,
      detailsStatus: '',
      bookSearch: '',
      searchResults: null,
      searchBusy: false,
    };

    /* The two panes. `main` is the left page, `beside` the right one; either
       can be the active pane, the one every tool follows. Each holds a slot
       (a chapter and its save state), the writing surface mounted in it and
       the text that surface was last given. */
    const SLOT_FIELDS = Object.freeze([
      'chapter', 'text', 'savedText', 'version', 'saving', 'conflict',
      'status', 'statusDetail', 'sessionStartWords', 'draftKept',
    ]);
    function makeSlot(pane) {
      return { pane, chapter: null, text: '', savedText: '', version: null, saving: false,
               conflict: null, status: 'idle', statusDetail: '', sessionStartWords: 0, draftKept: false };
    }
    const panes = {
      main: { id: 'main', slot: makeSlot('main'), surface: null, text: '', ids: {
        pane: 'manuscript-editor-pane', mount: 'manuscript-editor-mount', editor: 'manuscript-editor',
        linkMenu: 'manuscript-link-menu', head: 'manuscript-main-head', pick: 'manuscript-main-pick',
        words: 'manuscript-main-words', status: 'manuscript-main-status',
      } },
      beside: { id: 'beside', slot: makeSlot('beside'), surface: null, text: '', ids: {
        pane: 'manuscript-beside-pane', mount: 'manuscript-beside-mount', editor: 'manuscript-beside-editor',
        linkMenu: 'manuscript-beside-link-menu', head: 'manuscript-beside-head', pick: 'manuscript-beside-pick',
        words: 'manuscript-beside-words', status: 'manuscript-beside-status', close: 'manuscript-beside-close',
        conflict: 'manuscript-beside-conflict', conflictText: 'manuscript-beside-conflict-text',
        keepMine: 'manuscript-beside-keep-mine', takeTheirs: 'manuscript-beside-take-theirs',
      } },
    };
    let activePane = panes.main;
    for (const field of SLOT_FIELDS) {
      Object.defineProperty(view, field, {
        enumerable: true,
        get: () => activePane.slot[field],
        set: value => { activePane.slot[field] = value; },
      });
    }

    /* The `[[` completion menu. `from` is the document position of `[[`. */
    const linkMenu = { open: false, query: '', from: 0, items: [], index: 0 };

    /* The active pane's writing surface and the text it was last given. */
    const editor = {
      get surface() { return activePane.surface; },
      set surface(value) { activePane.surface = value; },
      get text() { return activePane.text; },
      set text(value) { activePane.text = value; },
    };

    function listen(target, type, handler, options) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, handler, options);
      ownedListeners.push({ target, type, handler, options });
    }

    function el(id) {
      return typeof document.getElementById === 'function'
        ? document.getElementById(id) : null;
    }

    /* Setting innerHTML replaces every node inside it, which throws away
       the caret in a field, the row under the pointer, whatever had focus
       and the choice in a select. A save or a keystroke redraws these lists
       whether or not anything in them moved, and most of the time the
       markup is exactly what is already on screen — so write it only when
       it differs from what this editor last wrote there. */
    const lastHtml = typeof WeakMap === 'function' ? new WeakMap() : null;
    function setHtml(node, html) {
      if (!node) return false;
      if (lastHtml && lastHtml.get(node) === html) return false;
      if (lastHtml) lastHtml.set(node, html);
      node.innerHTML = html;
      return true;
    }

    const ids = Object.freeze({
      tab: 'tab-manuscript',
      bookSelect: 'manuscript-book-select',
      newBook: 'manuscript-new-book',
      importWriting: 'manuscript-import-writing',
      importBook: 'manuscript-import-book',
      importFile: 'manuscript-import-file',
      importScrivener: 'manuscript-import-scrivener',
      importFolder: 'manuscript-import-folder',
      importStatus: 'manuscript-import-status',
      renameBook: 'manuscript-rename-book',
      deleteBook: 'manuscript-delete-book',
      bookWords: 'manuscript-book-words',
      chapterList: 'manuscript-chapter-list',
      chapterFilter: 'manuscript-chapter-filter',
      filterSuggestions: 'manuscript-filter-suggestions',
      filterSuggestionsCount: 'manuscript-filter-suggestions-count',
      filterComments: 'manuscript-filter-comments',
      filterCommentsCount: 'manuscript-filter-comments-count',
      newChapter: 'manuscript-new-chapter',
      empty: 'manuscript-empty',
      workspace: 'manuscript-workspace',
      title: 'manuscript-title',
      editor: 'manuscript-editor',
      mount: 'manuscript-editor-mount',
      pane: 'manuscript-editor-pane',
      body: 'manuscript-body',
      status: 'manuscript-status',
      words: 'manuscript-words',
      chapterStatus: 'manuscript-chapter-status',
      target: 'manuscript-target',
      session: 'manuscript-session',
      sideClose: 'manuscript-side-close',
      sideHeading: 'manuscript-side-heading',
      sidePlan: 'manuscript-side-plan',
      sideDraft: 'manuscript-side-draft',
      darlingKeep: 'manuscript-darling-keep',
      darlingKeepToolbar: 'manuscript-darling-keep-toolbar',
      darlingsList: 'manuscript-darlings-list',
      placeholderAdd: 'manuscript-placeholder-add',
      placeholderToolbar: 'manuscript-placeholder-toolbar',
      placeholderCount: 'manuscript-placeholder-count',
      placeholdersList: 'manuscript-placeholders-list',
      sideSearchPanel: 'manuscript-side-find',
      sideTrash: 'manuscript-side-trash',
      planPov: 'manuscript-plan-pov',
      planSetting: 'manuscript-plan-setting',
      planLabels: 'manuscript-plan-labels',
      planPart: 'manuscript-plan-part',
      planSynopsis: 'manuscript-plan-synopsis',
      planNotes: 'manuscript-plan-notes',
      planSave: 'manuscript-plan-save',
      newScene: 'manuscript-new-scene',
      journeyFigure: 'manuscript-figure-journey',
      calendarFigure: 'manuscript-figure-calendar',
      weatherFigure: 'manuscript-figure-weather',
      scenesList: 'manuscript-scenes-list',
      duplicateChapter: 'manuscript-duplicate-chapter',
      trashOpen: 'manuscript-trash-open',
      trashCount: 'manuscript-trash-count',
      trashList: 'manuscript-trash-list',
      trashEmpty: 'manuscript-trash-empty',
      bookSearch: 'manuscript-book-search',
      searchSummary: 'manuscript-search-summary',
      searchResults: 'manuscript-search-results',
      replaceFind: 'manuscript-replace-find',
      replaceWith: 'manuscript-replace-with',
      replaceAll: 'manuscript-replace-all',
      moveUp: 'manuscript-move-up',
      moveDown: 'manuscript-move-down',
      renameChapter: 'manuscript-rename-chapter',
      deleteChapter: 'manuscript-delete-chapter',
      save: 'manuscript-save',
      history: 'manuscript-history',
      conflict: 'manuscript-conflict',
      conflictText: 'manuscript-conflict-text',
      keepMine: 'manuscript-conflict-keep-mine',
      takeTheirs: 'manuscript-conflict-take-theirs',
      format: 'manuscript-format',
      figure: 'manuscript-figure',
      export: 'manuscript-export',
      readToggle: 'manuscript-read-toggle',
      renameReview: 'manuscript-rename-review',
      refreshMaps: 'manuscript-refresh-maps',
      read: 'manuscript-read',
      readClose: 'manuscript-read-close',
      readPrint: 'manuscript-read-print',
      readInfo: 'manuscript-read-info',
      readPages: 'manuscript-read-pages',
      readDevice: 'manuscript-read-device',
      readLens: 'manuscript-read-lens',
      readAloud: 'manuscript-read-aloud',
      readVoice: 'manuscript-read-voice',
      readRate: 'manuscript-read-rate',
      readSuggestions: 'manuscript-read-suggestions',
      linkMenu: 'manuscript-link-menu',
      side: 'manuscript-side',
      sideTabs: 'manuscript-side-tabs',
      sideWorld: 'manuscript-side-world',
      sideStyle: 'manuscript-side-style',
      sideChecks: 'manuscript-side-checks',
      sideInsights: 'manuscript-side-insights',
      insightsScope: 'manuscript-insights-scope',
      insightsBody: 'manuscript-insights-body',
      insights: 'manuscript-insights',
      insightsToggle: 'manuscript-insights-toggle',
      insightsClose: 'manuscript-insights-close',
      insightsScope2: 'manuscript-insights-scope-view',
      insightsInfo: 'manuscript-insights-info',
      insightsSave: 'manuscript-insights-save',
      insightsXlsx: 'manuscript-insights-xlsx',
      insightsBody2: 'manuscript-insights-view',
      lensMenu: 'manuscript-lens-menu',
      sceneForm: 'manuscript-scene-form',
      sceneHeading: 'manuscript-scene-heading',
      sceneTitle: 'manuscript-scene-title',
      scenePov: 'manuscript-scene-pov',
      sceneLocation: 'manuscript-scene-location',
      sceneWhen: 'manuscript-scene-when',
      sceneSummary: 'manuscript-scene-summary',
      sceneDay: 'manuscript-scene-day',
      sceneHour: 'manuscript-scene-hour',
      sceneYear: 'manuscript-scene-year',
      sceneHistoryBranch: 'manuscript-scene-history-branch',
      sceneTravelMode: 'manuscript-scene-travel-mode',
      sceneTravelProfile: 'manuscript-scene-travel-profile',
      sceneTravelPartySize: 'manuscript-scene-travel-party-size',
      sceneTravelSeason: 'manuscript-scene-travel-season',
      sceneChronology: 'manuscript-scene-chronology',
      sceneJourneyException: 'manuscript-scene-journey-exception',
      sceneJourneyFromId: 'manuscript-scene-journey-from',
      scenePlaceResults: 'manuscript-scene-place-results',
      sceneWorld: 'manuscript-scene-world',
      sceneSave: 'manuscript-scene-save',
      scenePosition: 'manuscript-scene-position',
      outline: 'manuscript-outline',
      outlineToggle: 'manuscript-outline-toggle',
      outlineClose: 'manuscript-outline-close',
      outlineInfo: 'manuscript-outline-info',
      outlineBody: 'manuscript-outline-body',
      outlineChapters: 'manuscript-outline-chapters',
      outlinePlotlines: 'manuscript-outline-plotlines',
      outlineTimeline: 'manuscript-outline-timeline',
      outlineCorkboard: 'manuscript-outline-corkboard',
      outlineThreads: 'manuscript-outline-threads',
      outlineRatings: 'manuscript-outline-ratings',
      outlineArcs: 'manuscript-outline-arcs',
      plotlineFilters: 'manuscript-plotline-filters',
      plotlineCharacter: 'manuscript-plotline-character',
      plotlinePlace: 'manuscript-plotline-place',
      plotlineYearFrom: 'manuscript-plotline-year-from',
      plotlineYearTo: 'manuscript-plotline-year-to',
      plotlineDayFrom: 'manuscript-plotline-day-from',
      plotlineDayTo: 'manuscript-plotline-day-to',
      plotlineClear: 'manuscript-plotline-clear',
      scenePlotlines: 'manuscript-scene-plotlines',
      sceneCharacters: 'manuscript-scene-characters',
      findCase: 'manuscript-find-case',
      findWhole: 'manuscript-find-whole',
      findRegex: 'manuscript-find-regex',
      findNext: 'manuscript-find-next',
      replaceOne: 'manuscript-replace-one',
      replaceBook: 'manuscript-replace-book',
      replacePreview: 'manuscript-replace-preview',
      replacePreviewList: 'manuscript-replace-preview-list',
      replacePreviewSummary: 'manuscript-replace-preview-summary',
      replaceAccepted: 'manuscript-replace-accepted',
      replaceEvery: 'manuscript-replace-every',
      replaceCancel: 'manuscript-replace-cancel',
      replaceUndo: 'manuscript-replace-undo',
      noteAdd: 'manuscript-note-add',
      notesList: 'manuscript-notes-list',
      versionsList: 'manuscript-versions-list',
      goalWords: 'manuscript-goal-words',
      ideaText: 'manuscript-idea-text',
      ideaAdd: 'manuscript-idea-add',
      ideasList: 'manuscript-ideas-list',
      goalProgress: 'manuscript-goal-progress',
      bookTarget: 'manuscript-book-target',
      bookDeadline: 'manuscript-book-deadline',
      bookDays: 'manuscript-book-days',
      bookDaysList: 'manuscript-book-days-list',
      alsoBy: 'manuscript-also-by',
      alsoByFill: 'manuscript-also-by-fill',
      bookProgress: 'manuscript-book-progress',
      goalHistory: 'manuscript-goal-history',
      focusToggle: 'manuscript-focus-toggle',
      fullScreenToggle: 'manuscript-fullscreen-toggle',
      fullScreenExit: 'manuscript-fullscreen-exit',
      sessionOpen: 'manuscript-session-open',
      sessionDialog: 'manuscript-session-dialog',
      sessionBody: 'manuscript-session-body',
      sessionClose: 'manuscript-session-close',
      sprintToggle: 'manuscript-sprint-toggle',
      sprintStatus: 'manuscript-sprint-status',
      shortcutsOpen: 'manuscript-shortcuts-open',
      shortcutsDialog: 'manuscript-shortcuts-dialog',
      shortcutsClose: 'manuscript-shortcuts-close',
      diff: 'manuscript-diff',
      diffClose: 'manuscript-diff-close',
      diffInfo: 'manuscript-diff-info',
      diffBody: 'manuscript-diff-body',
      diffFrom: 'manuscript-diff-from',
      diffTo: 'manuscript-diff-to',
      diffSide: 'manuscript-diff-side',
      sideSearch: 'manuscript-side-search',
      sideResults: 'manuscript-side-results',
      sideArticle: 'manuscript-side-article',
      sideTitle: 'manuscript-side-title',
      sideKind: 'manuscript-side-kind',
      sideOpen: 'manuscript-side-open',
      sideInsert: 'manuscript-side-insert',
      sideBody: 'manuscript-side-body',
      sideEmpty: 'manuscript-side-empty',
      sideGroups: 'manuscript-side-groups',
      sideSubtitle: 'manuscript-side-subtitle',
      sideDossier: 'manuscript-side-dossier',
      sideBrief: 'manuscript-side-brief',
      sidePin: 'manuscript-side-pin',
      sideMap: 'manuscript-side-map',
      styleSizeValue: 'manuscript-style-size-value',
      zoomOut: 'manuscript-zoom-out',
      zoomValue: 'manuscript-zoom-value',
      zoomIn: 'manuscript-zoom-in',
      zoomReset: 'manuscript-zoom-reset',
      screenFont: 'manuscript-screen-font',
      checksRun: 'manuscript-checks-run',
      checksBody: 'manuscript-checks-body',
      main: 'manuscript-main',
      mainHead: 'manuscript-main-head',
      mainPick: 'manuscript-main-pick',
      mainPaneWords: 'manuscript-main-words',
      mainPaneStatus: 'manuscript-main-status',
      besidePane: 'manuscript-beside-pane',
      besideMount: 'manuscript-beside-mount',
      besideEditor: 'manuscript-beside-editor',
      besideLinkMenu: 'manuscript-beside-link-menu',
      besideHead: 'manuscript-beside-head',
      besidePick: 'manuscript-beside-pick',
      besideWords: 'manuscript-beside-words',
      besideStatus: 'manuscript-beside-status',
      besideClose: 'manuscript-beside-close',
      besideConflict: 'manuscript-beside-conflict',
      besideConflictText: 'manuscript-beside-conflict-text',
      besideKeepMine: 'manuscript-beside-keep-mine',
      besideTakeTheirs: 'manuscript-beside-take-theirs',
    });

    /* Every part registers its functions here and calls its neighbours
       through it; the controller adds render and the text-change entry. */
    const hub = {};
    const ctx = {
      view, linkMenu, editor, ids, hub, deps, el, listen, setHtml, panes,
      activePane: () => activePane,
      otherPane: () => (activePane === panes.main ? panes.beside : panes.main),
      setActivePane: pane => { activePane = pane; },
    };

    const store = Store.create(ctx);
    const surface = Surface.create(ctx);
    const binder = Binder.create(ctx);
    const world = World.create(ctx);
    const panels = Panels.create(ctx);
    const read = Read.create(ctx);
    const insights = Insights.create(ctx);
    const scenes = Scenes.create(ctx);
    const tools = Tools.create(ctx);
    const split = Split.create(ctx);
    const drafting = Drafting.create(ctx);
    const plotlines = Plotlines.create(ctx);
    const brew = Brew.create(ctx);
    const planning = Planning ? Planning.create(ctx) : null;
    const research = Research ? Research.create(ctx) : null;

    async function startLinkedScene(command, {worldId, source, isCurrent = () => true} = {}) {
      if (deps.state.activeWorldId !== worldId || !await store.flush()) return null;
      if (!isCurrent()) return null;
      if (!await store.load() || view.worldId !== worldId) return null;
      const reviewed = await hub.api(hub.manuscriptUrl(worldId, '/scene-start', {place:command.place_id,
        year:command.details?.year ?? '', history_branch:command.details?.history_branch || 'canon'}));
      if (!reviewed.ok || reviewed.body.place_fingerprint !== command.place_fingerprint) {
        deps.announceInteraction('failed', 'Scene handoff needs review', reviewed.body.error || 'The place changed after review. Choose it again before starting the scene.');
        return null;
      }
      const book = reviewed.body.books.find(row => row.id === command.book);
      const chapter = book?.chapters.find(row => row.file === command.chapter);
      if (deps.state.activeWorldId !== worldId || !isCurrent()) return null;
      const result = await hub.runCommand({...command, action:'start_scene',
        manifest_version:book?.manifest_version, base_version:chapter?.version});
      if (!result?.handoff) return null;
      const destination = result.handoff;
      if (deps.state.activeWorldId !== worldId || view.worldId !== worldId || !isCurrent()) return {...destination, opened:false};
      hub.structureChanged();
      const opened = await store.openChapter(destination.book, destination.chapter);
      if (opened && deps.state.activeWorldId === worldId && view.worldId === worldId && isCurrent()) {
        view.returnSource = source || null;
        scenes.selectScene(destination.scene, {reveal:true});
        store.rememberSelection();
        world.openGazetteerEntry(destination.place.id, {reveal:false});
        render();
      }
      return {...destination, opened:Boolean(opened) && deps.state.activeWorldId === worldId && view.worldId === worldId && isCurrent()};
    }

    // ------------------------------------------------------------------
    // Rendering owned by the controller: status, counts, the editor frame
    // ------------------------------------------------------------------

    function renderStatus() {
      // A keystroke's "unsaved" redraws the heads' status, not their counts
      // and chapter pickers (scheduleCounts does those once typing pauses).
      split.renderPaneHeads(typing ? { counts: false } : undefined);
      const status = el(ids.status);
      if (!status) return;
      const book = store.currentBook();
      const retry = view.status === 'error' && store.isDirty() && !view.conflict;
      const retryButton = el('manuscript-retry');
      if (retryButton) retryButton.hidden = !retry;
      const saved = saveStatusLabel(view.status, view.statusDetail, {
        draftKept: view.draftKept, book: book?.title || book?.id, retry,
      });
      const active = panes.beside.slot.chapter && (view.chapter?.title || view.chapter?.chapter);
      status.textContent = [active, saved].filter(Boolean).join(' · ');
      status.dataset.state = view.status;
      if (book && view.chapter) {
        const scope = [book.title || book.id, view.chapter.title || view.chapter.chapter].filter(Boolean).join(' · ');
        status.setAttribute?.('data-tip', [scope, saved, view.statusDetail].filter(Boolean).join(' · '));
        status.setAttribute?.('aria-label', [scope, status.textContent].filter(Boolean).join(' · '));
      }
      const save_ = el(ids.save);
      if (save_) save_.disabled = !store.isDirty() || view.saving || Boolean(view.conflict);
    }

    /* The words in the selection join the status line's count while there
       is one, as in a word processor. Read after the caret settles. */
    function renderSelectionWords() {
      const selected = editor.surface?.selectionText?.() || '';
      const next = selected.trim() ? Text.passageWordCount(selected) : 0;
      if (next === (view.selectionWords || 0)) return;
      view.selectionWords = next;
      renderWords();
    }

    // A chapter opened since the count was taken has no selection yet.
    function selectionShown() {
      if (view.selectionWords && !(editor.surface?.selectionText?.() || '').trim()) view.selectionWords = 0;
      return Boolean(view.selectionWords);
    }

    function renderWords() {
      split.renderPaneHeads();
      const words = el(ids.words);
      if (!words || !view.chapter) return;
      const count = wordCount(view.text);
      const target = Number(view.chapter.target_words || 0);
      // Pending suggestions count on neither side; proposed words show apart.
      const proposed = globalThis.AtlasProseAnalysis?.suggestedWordCount?.(view.text) || 0;
      const say = (key, values) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
      words.textContent = (target
        ? say('{words} of {target}', { words: formatWords(count), target: deviceNumber(target) })
        : formatWords(count))
        + (proposed ? ` · ${say('{count} suggested', { count: deviceNumber(proposed) })}` : '')
        + (selectionShown() ? ` · ${say('{count} selected', { count: deviceNumber(view.selectionWords) })}` : '');
      // An empty title, not a removed one: the hint layer already took the
      // attribute away when it made the tooltip, so removing it again would
      // leave the previous chapter's figures on screen.
      words.title = insights.chapterStatusLine() || '';
      const session = el(ids.session);
      if (session) {
        const change = count - Number(view.sessionStartWords || 0);
        session.textContent = change ? say('Session {change}', { change: `${change > 0 ? '+' : ''}${deviceNumber(change)}` }) : '';
      }
    }

    /* Where the author is, in the order the desk fills: no world, no book,
       a book with no chapter open, or writing. The one primary (brass)
       action follows it -- Open the Library, New book, Add chapter or
       Resume, all on the empty desk -- and while a chapter is open nothing
       in the column or the strip is brass: the page is the work, and Save
       shows its state rather than asking to be pressed. The Write shell
       reads the same word from `data-write-state` to decide what the
       column shows. */
    function writeState() {
      if (!view.worldId) return 'no-world';
      if (!store.currentBook()) return 'no-book';
      if (!view.chapter) return 'no-chapter';
      return 'writing';
    }

    /* The chapter to pick up: the one this world last had open in this
       book, else the book's first. */
    function resumeTarget() {
      const book = store.currentBook();
      if (!book?.chapters?.length) return null;
      const remembered = store.recallSelection?.(view.worldId);
      const wanted = remembered?.book === book.id ? remembered.chapter : null;
      return book.chapters.find(row => row.file === wanted) || book.chapters[0];
    }

    /* The empty desk says what is missing and offers the one step that
       fills it; that step is the same button the column already carries,
       pressed for the author, so it cannot behave differently. */
    function emptyStep() {
      const state = writeState();
      if (state === 'no-world') {
        return { title: t('Write inside your world'), action: 'library',
          label: t('Open the Library'),
          message: '' };
      }
      if (state === 'no-book') {
        return { title: t('Start a book'), action: 'new-book', label: t('New book'),
          message: '' };
      }
      const resume = resumeTarget();
      if (resume) {
        return { title: t('Pick up where you left off'), action: 'resume',
          label: resume.title ? t('Resume “{title}”', { title: resume.title }) : t('Resume the chapter'),
          message: '' };
      }
      // Only a book without chapters gets here (any chapter is resumable),
      // so there is nothing to choose: the step is writing the first one.
      return { title: t('Begin the first chapter'), action: 'new-chapter',
        label: t('Add chapter'),
        message: '' };
    }

    function onEmptyAction(event) {
      const button = event?.target?.closest?.('[data-manuscript-empty-action]');
      if (!button) return;
      const action = button.getAttribute?.('data-manuscript-empty-action');
      if (action === 'library') deps.switchTab('archive');
      else if (action === 'new-book') el(ids.newBook)?.click?.();
      else if (action === 'new-chapter') el(ids.newChapter)?.click?.();
      else if (action === 'resume') {
        const book = store.currentBook();
        const target = resumeTarget();
        if (book && target) store.openChapter(book.id, target.file);
      }
    }

    function renderEditor() {
      const tab = el(ids.tab);
      if (tab?.dataset) tab.dataset.writeState = writeState();
      const empty = el(ids.empty);
      const workspace = el(ids.workspace);
      const open = Boolean(view.chapter);
      // Trash and the world reference are useful before any chapter is open
      // (the Compendium hands a dossier over with "Write with it"); the side panel
      // then is the workspace.
      const panelOnly = !open && view.sideOpen && ['trash', 'world'].includes(view.sideTab);
      const workspaceVisible = open || panelOnly;
      el(ids.main)?.classList?.toggle?.('manuscript-panel-only', panelOnly);
      if (empty) {
        empty.classList.toggle('hidden', workspaceVisible);
        const step = emptyStep();
        const title = empty.querySelector?.('.manuscript-empty-title');
        if (title) title.textContent = step.title;
        const message = empty.querySelector?.('.manuscript-empty-message')
          || empty.querySelector?.('p');
        if (message) {
          message.textContent = step.message;
          message.hidden = !step.message;
        }
        const action = empty.querySelector?.('[data-manuscript-empty-action]');
        if (action) {
          action.textContent = step.label;
          action.setAttribute?.('data-manuscript-empty-action', step.action);
        }
      }
      if (workspace) workspace.classList.toggle('hidden', !workspaceVisible);
      panels.applyStyle();
      if (!open) {
        const title = el(ids.title);
        if (title) title.textContent = panelOnly ? (view.sideTab === 'world' ? t('World reference') : t('Manuscript trash')) : '';
        return;
      }
      for (const pane of Object.values(panes)) {
        if (!pane.slot.chapter && pane !== panes.main) continue;
        surface.mountSurface(pane);
        surface.pushTextToSurface(pane);
        pane.surface.setReadOnly(Boolean(pane.slot.conflict || pane.slot.draftBusy));
      }
      const title = el(ids.title);
      if (title) title.textContent = view.chapter.title;
      renderWords();
      const status = el(ids.chapterStatus);
      if (status && status.value !== view.chapter.status) status.value = view.chapter.status;
      const target = el(ids.target);
      if (target && String(target.value) !== String(view.chapter.target_words || '')) {
        target.value = view.chapter.target_words || '';
      }
      const book = store.currentBook();
      const index = book ? book.chapters.findIndex(row => row.file === view.chapter.chapter) : -1;
      const up = el(ids.moveUp);
      const down = el(ids.moveDown);
      if (up) up.disabled = index <= 0;
      if (down) down.disabled = index < 0 || !book || index >= book.chapters.length - 1;
      const history = el(ids.history);
      if (history) {
        const copies = view.chapter.history || [];
        history.innerHTML = '<option value="" data-i18n="Earlier copies">Earlier copies</option>' + copies.map(row =>
          `<option value="${escapeHtml(row.stamp)}">${escapeHtml(formatStamp(row.stamp))} · ${escapeHtml(t('{count} bytes', { count: deviceNumber(Number(row.bytes)) }))}</option>`).join('');
        history.disabled = copies.length === 0;
      }
      // This notice is the left pane's; the pane beside carries its own.
      const mainSlot = panes.main.slot;
      const conflict = el(ids.conflict);
      if (conflict) {
        conflict.classList.toggle('hidden', !mainSlot.conflict);
        const text = el(ids.conflictText);
        if (text && mainSlot.conflict) {
          text.textContent = t('The saved chapter now has {saved}; your editor holds {yours}. Keep yours to overwrite the saved copy (it is kept in history), or take the saved copy and discard yours.',
            { saved: formatWords(mainSlot.conflict.words), yours: formatWords(wordCount(mainSlot.text)) });
        }
      }
      surface.renderFigures();
      insights.renderInsightsState();
      scenes.renderOutlineState();
      scenes.renderPosition();
      tools.renderDiffState();
      tools.renderTools();
      drafting.renderDrafting();
      research?.renderResearch();
    }

    /* The word counts, the day's tally and the binder follow the text once
       typing pauses, at least every COUNTS_MAX_WAIT_MS while it goes on. On
       a 40,000-word chapter they cost 5 ms a keystroke (17 ms in all, 85 at
       a slow laptop's speed; perf review, Dec 2026): a keystroke now does
       the editor's own work and says "unsaved". */
    function scheduleCounts() {
      const now = deps.now();
      if (!countsSince) countsSince = now;
      if (countsTimer) deps.cancel(countsTimer);
      countsTimer = deps.schedule(flushCounts,
        Math.max(0, Math.min(COUNTS_SETTLE_MS, countsSince + COUNTS_MAX_WAIT_MS - now)));
    }

    function flushCounts() {
      if (countsTimer) deps.cancel(countsTimer);
      countsTimer = null; countsSince = 0;
      renderWords();
      tools.trackWords();
      binder.renderChapters();
    }

    /* What was typed since the last count, counted before its chapter goes. */
    function settleCounts() {
      if (countsTimer) flushCounts();
    }

    function render() {
      const back = document.getElementById?.('manuscript-source-return');
      if (back) {
        const source = view.returnSource?.tab;
        const destination = {travel: t('Travel'), chronicle: t('Chronicle'), studio: t('Map'),
          'region-project': t('Working map'), dossier: t('Compendium')}[source];
        back.classList?.toggle('hidden', !view.returnSource);
        back.textContent = destination ? t('Back to {name}', {name: destination}) : t('Return to source view');
      }
      binder.renderBooks();
      binder.renderChapters();
      renderEditor();
      renderStatus();
      binder.renderTrash();
      panels.renderSide();
      surface.renderLinkMenu();
      surface.renderSuggestBar();
      brew.renderBrew();
    }

    // ------------------------------------------------------------------
    // Lifecycle
    // ------------------------------------------------------------------

    /* Every path that changes a chapter's text ends here: the textarea's
       input event and the rich editor's transactions alike. The pane says
       whose chapter changed; the active pane's is what the tools measure. */
    function handleTextChange(text, pane = activePane) {
      const slot = pane.slot;
      if (!slot.chapter) return;
      // The surface still shows the chapter it was last given while the
      // pane's next one loads or asks about a draft. A change it reports
      // then is that chapter's text, never this one's.
      if (pane.surfaceChapter !== undefined && pane.surfaceChapter !== slot.chapter) return;
      let next = String(text ?? '');
      // The rich editor renumbers a pasted scene as it arrives; the plain
      // textarea has no such hook, so the text is put right after the fact.
      if (pane.surface?.kind === 'textarea') {
        const fixed = Text.renumberDuplicateScenes(next, (slot.chapter.scenes || []).map(row => row.id));
        if (fixed !== next) {
          next = fixed;
          pane.text = fixed;
          pane.surface.setText(fixed);
        }
      }
      slot.text = next;
      // Emptied by the author's own edit: the one empty save the server takes
      // over a written chapter (world/manuscript/books.py save_chapter).
      slot.authorCleared = !next.trim();
      store.writeDraft(slot);
      typing = true;
      try {
        store.setStatus(store.isDirty(slot) ? 'unsaved' : 'saved', '', slot);
      } finally {
        typing = false;
      }
      if (pane === activePane) {
        if (view.sideOpen && view.sideTab === 'plan') panels.renderPlan();
        if (view.sideOpen && view.sideTab === 'search' && view.bookSearch
            && el('manuscript-find-scope')?.value === 'chapter') panels.scheduleBookSearch(view.bookSearch);
        insights.scheduleChapterInsights();
      }
      if (view.sideOpen && view.sideTab === 'draft') drafting.renderDrafting();
      // Counts, the day's tally and the binder: once typing pauses.
      scheduleCounts();
      brew.scheduleBrew();
      if (store.isDirty(slot)) store.scheduleAutosave(slot);
    }

    /* The pane a textarea event came from; anything else means the active one. */
    function paneFor(target) {
      return Object.values(panes).find(pane => target && target === el(pane.ids.editor)) || activePane;
    }

    function onInput(event) {
      const pane = paneFor(event?.target);
      if (!pane.slot.chapter) return;
      const text = String(event?.target?.value ?? el(pane.ids.editor)?.value ?? '');
      pane.text = text;
      handleTextChange(text, pane);
    }

    function onKeydown(event) {
      if (event?.defaultPrevented) return;
      const key = String(event?.key || '').toLowerCase();
      if (key === 's' && (event.metaKey || event.ctrlKey)) {
        event.preventDefault?.();
        store.flush();
      }
    }

    function makeRoomForBeside() {
      const chapters = el('write-chapters-toggle');
      if (deps.window?.matchMedia?.('(max-width: 760px)').matches
          && chapters?.getAttribute('aria-expanded') === 'true') chapters.click();
    }

    Object.assign(hub, { render, renderStatus, renderWords, renderSelectionWords, renderEditor, handleTextChange, onInput, makeRoomForBeside, settleCounts });

    function init() {
      if (initialized) return controller;
      initialized = true;
      const side = store.recallSide();
      view.sideOpen = side.open;
      view.sideTab = side.tab;
      view.zoom = store.recallZoom();
      view.screenFont = store.recallScreenFont();
      surface.bindSurface();
      listen(el('manuscript-retry'), 'click', () => { store.flush(); });
      listen(el(ids.save), 'click', () => { store.flush(); });
      listen(el(ids.empty), 'click', onEmptyAction);
      binder.bindBinder();
      panels.bindPanels();
      listen(el(ids.keepMine), 'click', () => { store.keepMine(panes.main.slot); });
      listen(el(ids.takeTheirs), 'click', () => { store.takeTheirs(panes.main.slot); });
      read.bindRead();
      world.bindWorld();
      insights.bindInsights();
      scenes.bindScenes();
      plotlines.bind();
      tools.bindTools();
      drafting.bindDrafting();
      brew.bindBrew();
      planning?.bindPlanning();
      research?.renderResearch();
      split.bindSplit();
      listen(document, 'visibilitychange', () => {
        if (document.visibilityState === 'hidden') store.flush({ keepalive: true });
      });
      listen(document, 'keydown', onKeydown);
      listen(deps.window, 'beforeunload', () => { store.flush({ keepalive: true }); });
      return controller;
    }

    function dispose() {
      brew.disposeBrew();
      read.disposeRead();
      insights.disposeInsights();
      scenes.disposeScenes();
      tools.disposeTools();
      store.disposeStore();
      panels.disposePanels();
      while (ownedListeners.length) {
        const listener = ownedListeners.pop();
        listener.target.removeEventListener?.(
          listener.type, listener.handler, listener.options);
      }
      surface.disposeSurface();
      initialized = false;
    }

    const controller = Object.freeze({
      init,
      dispose,
      load: store.load,
      render,
      flush: store.flush,
      startLinkedScene,
      save: store.save,
      openChapter: store.openChapter,
      openChapterBeside: split.openChapterBeside,
      closeBeside: split.closeBeside,
      activatePane: split.activatePane,
      activePane: () => activePane.id,
      pane: id => panes[id]?.slot || null,
      newBook: binder.newBook,
      newChapter: binder.newChapter,
      keepMine: pane => store.keepMine(panes[pane]?.slot),
      takeTheirs: pane => store.takeTheirs(panes[pane]?.slot),
      onInput,
      openLinkTarget: world.openLinkTarget,
      openGazetteerEntry: world.openGazetteerEntry,
      loadGazetteer: store.loadGazetteer,
      copyBrief: world.copyBrief,
      pinBriefToNotes: world.pinBriefToNotes,
      showDossierOnMap: world.showDossierOnMap,
      setSideOpen: panels.setSideOpen,
      setSideTab: panels.setSideTab,
      setBookStyle: panels.setBookStyle,
      setBrewing: brew.setBrewing,
      setReading: read.setReading,
      setInsightsOpen: insights.setInsightsOpen,
      setInsightsScope: insights.setInsightsScope,
      saveInsightsReport: insights.saveInsightsReport,
      setLens: insights.setLens,
      lensContext: id => insights.lensContext(id ? panes[id] : undefined),
      chapterInsights: insights.chapterInsights,
      buildReadView: read.buildReadView,
      printBook: read.printBook,
      runChecks: panels.runChecks,
      openReview: panels.openReview,
      searchBook: panels.searchBook,
      replaceAllInChapter: panels.replaceAllInChapter,
      saveChapterDetails: panels.saveChapterDetails,
      restoreTrashItem: binder.restoreTrashItem,
      duplicateChapter: binder.duplicateChapter,
      importChapter: binder.importChapter,
      newScene: scenes.newScene,
      moveScene: scenes.moveScene,
      selectScene: scenes.selectScene,
      jumpToScene: scenes.jumpToScene,
      scenes: scenes.scenes,
      setOutlineOpen: scenes.setOutlineOpen,
      loadSceneContext: scenes.loadSceneContext,
      sceneContext: scenes.sceneContext,
      pickPlace: scenes.pickPlace,
      createCharacter: insights.createCharacter,
      findNext: tools.findNext,
      replaceInBook: tools.replaceInBook,
      applyReplace: tools.applyReplace,
      skipMatch: tools.skipMatch,
      undoReplace: tools.undoReplace,
      adoptChapters: tools.adoptBookChapters,
      addNote: tools.addNote,
      deleteNote: tools.deleteNote,
      resolveNote: tools.resolveNote,
      replyToNote: tools.replyToNote,
      openDiff: tools.openDiff,
      compareVersions: tools.compareVersions,
      setFocus: tools.setFocus,
      startSprint: tools.startSprint,
      setDailyGoal: tools.setDailyGoal,
      openShortcuts: tools.openShortcuts,
      setEditorZoom: panels.setEditorZoom,
      exportBook: binder.exportBook,
      insertFigure: surface.insertFigure,
      loadLinkTargets: store.loadLinkTargets,
      loadFigures: store.loadFigures,
      surface: () => editor.surface,
      writeState,
      view,
      linkMenu,
      isDirty: store.isDirty,
      ids,
    });
    return controller;
  }

  return Object.freeze({
    create,
    ...Text,
    SIDE_KEY: Store.SIDE_KEY,
    ZOOM_KEY: Store.ZOOM_KEY,
    searchWorld: World.searchWorld,
    gazetteerIdFor: World.gazetteerIdFor,
  });
}));
